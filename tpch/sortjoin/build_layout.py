#!/usr/bin/env python3
"""Build the sorted-key layout for SF10 from the parquet files (schema only, no query knowledge):

  - lineitem in l_orderkey order (dbgen order, checked); olow = low byte of the order rank (dense o_orderkey row number)
  - partsupp in ps_partkey order (4 rows per part, checked); plow = low byte of the part rank (p_partkey - 1, dense)
  - supplier and customer keys renumbered nation by nation, region-major: new key = row number in order of
    (n_regionkey, n_nationkey, old key). Nation / region predicates become one key range.
  - tree variant (for the customer -> orders -> lineitem chain): orders sorted by (new customer key, o_orderkey),
    lineitem following its orders; ranks re-numbered in that order.
  - span check of the window rule (512 records must cover at most 256 ranks) on real data, for several block sizes.

    build_layout.py  -> cache/{li,orders,cust,supp,ps,tree}.npz, results/layout_sf10.json
"""
import json, os, sys, time
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sj  # noqa: E402

EPOCH = "date '1970-01-01'"


def codes(con, table, col):
    v = [r[0] for r in con.execute(f"select distinct {col} from {table} order by 1").fetchall()]
    return v


def main():
    t0 = time.time()
    os.makedirs(sj.CACHE, exist_ok=True)
    os.makedirs(sj.RES, exist_ok=True)
    con = sj.duck()
    out = {}

    # ---- supplier / customer renumbering (region-major, then nation, then old key)
    sup = con.execute("""select s_suppkey, s_nationkey, n_regionkey from supplier join nation on s_nationkey = n_nationkey
                         order by n_regionkey, s_nationkey, s_suppkey""").fetchnumpy()
    s_old = sup["s_suppkey"].astype(np.int64)
    s_new = np.zeros(s_old.max() + 1, np.int32)
    s_new[s_old] = np.arange(len(s_old), dtype=np.int32)
    s_nat = sup["s_nationkey"].astype(np.int32)
    s_reg = sup["n_regionkey"].astype(np.int32)
    nat_rng = {int(n): [int(np.nonzero(s_nat == n)[0].min()), int(np.nonzero(s_nat == n)[0].max())] for n in range(25)}
    reg_rng = {int(r): [int(np.nonzero(s_reg == r)[0].min()), int(np.nonzero(s_reg == r)[0].max())] for r in range(5)}
    np.savez(os.path.join(sj.CACHE, "supp.npz"), old=s_old, new_of_old=s_new, nation=s_nat, region=s_reg)
    out["supplier_ranges"] = dict(nation=nat_rng, region=reg_rng)

    cus = con.execute(f"""select c_custkey, c_nationkey, n_regionkey, c_mktsegment from customer join nation
                          on c_nationkey = n_nationkey order by n_regionkey, c_nationkey, c_custkey""").fetchnumpy()
    c_old = cus["c_custkey"].astype(np.int64)
    c_new = np.zeros(c_old.max() + 1, np.int32)
    c_new[c_old] = np.arange(len(c_old), dtype=np.int32)
    segs = codes(con, "customer", "c_mktsegment")
    seg = np.searchsorted(np.array(segs, dtype=object), cus["c_mktsegment"].astype(object)).astype(np.int8)
    c_nat = cus["c_nationkey"].astype(np.int8)
    c_reg = cus["n_regionkey"].astype(np.int8)
    cnat_rng = {int(n): [int(np.nonzero(c_nat == n)[0].min()), int(np.nonzero(c_nat == n)[0].max())] for n in range(25)}
    creg_rng = {int(r): [int(np.nonzero(c_reg == r)[0].min()), int(np.nonzero(c_reg == r)[0].max())] for r in range(5)}
    np.savez(os.path.join(sj.CACHE, "cust.npz"), old=c_old, new_of_old=c_new, nation=c_nat, region=c_reg, segment=seg)
    out["customer_ranges"] = dict(nation=cnat_rng, region=creg_rng)
    out["codes"] = dict(segment=segs)

    # ---- orders (o_orderkey order)
    o = con.execute(f"""select o_orderkey, o_custkey, o_orderstatus, o_orderdate - {EPOCH} as d, o_orderpriority,
                        o_shippriority from orders""").fetchnumpy()
    okey = o["o_orderkey"].astype(np.int64)
    assert (np.diff(okey) > 0).all(), "orders file not in o_orderkey order"
    st = codes(con, "orders", "o_orderstatus")
    pr = codes(con, "orders", "o_orderpriority")
    ocust = c_new[o["o_custkey"].astype(np.int64)]
    np.savez(os.path.join(sj.CACHE, "orders.npz"), orderkey=okey.astype(np.int32), custkey=ocust,
             clow=(ocust & 255).astype(np.uint8),
             status=np.searchsorted(np.array(st, dtype=object), o["o_orderstatus"].astype(object)).astype(np.int8),
             odate=o["d"].astype(np.int16),
             prio=np.searchsorted(np.array(pr, dtype=object), o["o_orderpriority"].astype(object)).astype(np.int8),
             shipprio=o["o_shippriority"].astype(np.int8))
    out["codes"].update(status=st, prio=pr)

    # ---- lineitem (file order)
    li = con.execute(f"""select l_orderkey, l_partkey, l_suppkey, l_linenumber, cast(l_quantity as int) q,
                         cast(round(l_extendedprice * 100) as int) p, cast(round(l_discount * 100) as int) d,
                         cast(round(l_tax * 100) as int) t, l_returnflag, l_linestatus,
                         l_shipdate - {EPOCH} s, l_commitdate - {EPOCH} c, l_receiptdate - {EPOCH} r,
                         l_shipinstruct, l_shipmode from lineitem""").fetchnumpy()
    lok = li["l_orderkey"].astype(np.int64)
    assert (np.diff(lok) >= 0).all(), "lineitem file not in l_orderkey order"
    orank = np.searchsorted(okey, lok).astype(np.int32)
    assert (okey[orank] == lok).all()
    cat = {}
    for name, col in (("rf", "l_returnflag"), ("ls", "l_linestatus"), ("instruct", "l_shipinstruct"),
                      ("mode", "l_shipmode")):
        v = codes(con, "lineitem", col)
        out["codes"][name] = v
        cat[name] = np.searchsorted(np.array(v, dtype=object), li[col].astype(object)).astype(np.int8)
    np.savez(os.path.join(sj.CACHE, "li.npz"), orderkey=lok.astype(np.int32), linenumber=li["l_linenumber"].astype(np.int8),
             orank=orank, olow=(orank & 255).astype(np.uint8), partkey=li["l_partkey"].astype(np.int32),
             suppkey=s_new[li["l_suppkey"].astype(np.int64)], qty=li["q"].astype(np.int8),
             price=li["p"].astype(np.int32), disc=li["d"].astype(np.int8), tax=li["t"].astype(np.int8),
             ship=li["s"].astype(np.int16), commit=li["c"].astype(np.int16), receipt=li["r"].astype(np.int16), **cat)
    print(f"lineitem {len(lok)} rows, {time.time() - t0:.0f} s", flush=True)

    # ---- partsupp (file order)
    ps = con.execute("""select ps_partkey, ps_suppkey, ps_availqty, cast(round(ps_supplycost * 100) as int) c
                        from partsupp""").fetchnumpy()
    pk = ps["ps_partkey"].astype(np.int64)
    assert (np.diff(pk) >= 0).all(), "partsupp file not in ps_partkey order"
    prank = (pk - 1).astype(np.int32)                         # p_partkey is dense 1..2 M
    assert con.execute("select min(p_partkey), max(p_partkey), count(*) from part").fetchone() == (1, 2000000, 2000000)
    np.savez(os.path.join(sj.CACHE, "ps.npz"), partkey=pk.astype(np.int32), prank=prank,
             plow=(prank & 255).astype(np.uint8), suppkey=s_new[ps["ps_suppkey"].astype(np.int64)],
             availqty=ps["ps_availqty"].astype(np.int16), supplycost=ps["c"].astype(np.int32))

    # ---- tree variant: orders by (new custkey, orderkey); lineitem follows
    oord = np.lexsort((okey, ocust))
    trank_of_orank = np.empty(len(okey), np.int64)
    trank_of_orank[oord] = np.arange(len(okey))
    li_trank = trank_of_orank[orank]
    li_ord = np.argsort(li_trank, kind="stable")              # lineitem record order in the tree layout
    np.savez(os.path.join(sj.CACHE, "tree.npz"), orders_order=oord.astype(np.int32),
             li_order=li_ord.astype(np.int32), li_trank=li_trank[li_ord].astype(np.int32),
             o_custrank=ocust[oord].astype(np.int32))

    # ---- span checks [data]
    spans = {}
    spans["lineitem_orders"] = [sj.span_stats(orank.astype(np.int64), b) for b in (128, 256, 512, 1024, 4096)]
    spans["lineitem_orderkey_raw"] = [sj.span_stats(lok, b) for b in (128, 512)]
    spans["partsupp_part"] = [sj.span_stats(prank.astype(np.int64), b) for b in (512, 1024)]
    spans["tree_lineitem_orders"] = [sj.span_stats(li_trank[li_ord].astype(np.int64), 512)]
    spans["tree_orders_customer"] = [sj.span_stats(ocust[oord].astype(np.int64), b) for b in (512, 1024)]
    pos, pads, nb = sj.place(orank.astype(np.int64))
    spans["lineitem_pads"] = int(pads)
    pos, pads2, _ = sj.place(prank.astype(np.int64))
    spans["partsupp_pads"] = int(pads2)
    # the general loader path on a synthetic case (keys with one row each -> pads)
    tst = np.arange(2000, dtype=np.int64)
    p3, pad3, nb3 = sj.place(tst)
    assert pad3 > 0 and (np.diff(p3) > 0).all()
    spans["loader_selftest"] = dict(records=2000, pads=int(pad3), blocks=int(nb3))
    out["spans"] = spans
    out["tiles"] = {t: sj.pack(t)[0] for t in sj.SCHEMA}
    out["n"] = dict(lineitem=int(len(lok)), orders=int(len(okey)), partsupp=int(len(pk)), customer=int(len(c_old)))
    json.dump(out, open(os.path.join(sj.RES, "layout_sf10.json"), "w"), indent=1)
    print(json.dumps(spans, indent=1))
    print(f"done {time.time() - t0:.0f} s")


if __name__ == "__main__":
    main()
