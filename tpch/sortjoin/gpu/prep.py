#!/usr/bin/env python3
"""Data for the GPU side of the sorted-layout join (notes/26 B + A): coded columns, static layout tables, DuckDB
reference results and the exact bank bitmaps.        prep.py [sf=10]  -> tpch/cache/sjgpu_sf<sf>/

Layout (same for the GPU-only baseline and the PIM path):
- lineitem and partsupp keep dbgen order (sorted on orderkey / partkey).
- order rank = dense row number of orders sorted by o_orderkey; part rank = p_partkey - 1.
- li_rank (int32) and li_rank8 (uint8, low byte of the rank); per 512-row block the rank of its first row (li_base).
  partsupp: ps_part (int32), ps_rank8, ps_base the same way.
- supplier and customer keys renumbered region-major, nation by nation (order (r_regionkey, n_nationkey, key)),
  0-based, so nation / region predicates are key ranges. Row j of the supplier / customer arrays is new key j.
- o_off / ps_off: first fact row of each order / part rank (static per-key offsets, n + 1 entries).
Dates are int16 days since 1992-01-01; prices int32 cents; discount int8 x100; codes are dictionary ranks.
Bank bitmaps (bank_q<q>.bin): exact predicate result over fact rows, uint32 words, bit j of word w = row 32w + j.
Reference results (ref_q<q>.txt): flat list of int64 values, layout per query in the bench.
"""
import datetime, json, os, sys
import duckdb, numpy as np

sf = int(sys.argv[1]) if len(sys.argv) > 1 else 10
HERE = os.path.dirname(os.path.abspath(__file__))
D = os.path.join(HERE, "..", "..", "..", "sirius", "test_datasets", f"tpch_parquet_sf{sf}")
OUT = os.path.join(HERE, "..", "..", "cache", f"sjgpu_sf{sf}")
os.makedirs(OUT, exist_ok=True)
EPOCH = datetime.date(1992, 1, 1)
con = duckdb.connect()
con.execute("set preserve_insertion_order = true")
for t in ["lineitem", "orders", "customer", "supplier", "part", "partsupp", "nation", "region"]:
    con.execute(f"create view {t} as select * from read_parquet('{D}/{t}/*.parquet')")


def day(s):
    return (datetime.date.fromisoformat(s) - EPOCH).days


def save(name, a):
    np.ascontiguousarray(a).tofile(os.path.join(OUT, name + ".bin"))


def fixed(strs, w):
    b = np.zeros((len(strs), w), np.uint8)
    for i, s in enumerate(strs):
        e = s.encode()[:w]
        b[i, :len(e)] = np.frombuffer(e, np.uint8)
    return b


def codes(col, vocab):
    m = {v: i for i, v in enumerate(vocab)}
    return np.array([m[v] for v in col], np.uint8)


def bits(m):
    m = np.asarray(m, bool)
    pad = (-len(m)) % 32
    return np.packbits(np.concatenate([m, np.zeros(pad, bool)]), bitorder="little").view(np.uint32)


meta = {}
# ---------------------------------------------------------------- nation / region, renumbering
nat = con.execute("select n_nationkey, n_name, n_regionkey from nation order by 1").fetchall()
reg = {r: n for r, n in con.execute("select r_regionkey, r_name from region").fetchall()}
nname = {k: n for k, n, _ in nat}
nreg = np.array([r for _, _, r in nat], np.int32)
name_rank = {n: i for i, n in enumerate(sorted(nname.values()))}
save("n_name", fixed([nname[k] for k in range(25)], 25))
save("n_namerank", np.array([name_rank[nname[k]] for k in range(25)], np.int8))


def renumber(tab, key, natcol):
    t = con.execute(f"select {key}, {natcol} from {tab} order by {key}").fetchnumpy()
    k, n = t[key].astype(np.int64), t[natcol].astype(np.int32)
    order = np.lexsort((k, n, nreg[n]))          # region-major, then nation, then key
    newkey = np.empty(len(k), np.int32)
    newkey[order] = np.arange(len(k), dtype=np.int32)
    lut = np.full(k.max() + 1, -1, np.int32)
    lut[k] = newkey
    n_sorted = n[order]
    rng_nat = {nname[x]: (int(np.searchsorted(n_sorted, x, side="left") if False else np.flatnonzero(n_sorted == x)[0]),
                          int(np.flatnonzero(n_sorted == x)[-1])) for x in range(25)}
    rr = nreg[n_sorted]
    rng_reg = {reg[r]: (int(np.flatnonzero(rr == r)[0]), int(np.flatnonzero(rr == r)[-1])) for r in range(5)}
    return lut, order, rng_nat, rng_reg


s_lut, s_order, s_nat_rng, s_reg_rng = renumber("supplier", "s_suppkey", "s_nationkey")
c_lut, c_order, c_nat_rng, c_reg_rng = renumber("customer", "c_custkey", "c_nationkey")
meta.update(s_nat=s_nat_rng, s_reg=s_reg_rng, c_nat=c_nat_rng, c_reg=c_reg_rng)

sup = con.execute("select s_suppkey, s_name, s_address, s_nationkey, s_phone, (s_acctbal*100)::INTEGER a, s_comment "
                  "from supplier order by s_suppkey").fetchnumpy()
o = s_order
save("s_key", sup["s_suppkey"][o].astype(np.int32))
save("s_nation", sup["s_nationkey"][o].astype(np.int8))
save("s_acctbal", sup["a"][o].astype(np.int32))
for c, w in [("s_name", 25), ("s_address", 40), ("s_phone", 15), ("s_comment", 101)]:
    save(c, fixed(list(sup[c][o]), w))
NS = len(o)

cu = con.execute("select c_custkey, c_name, c_address, c_nationkey, c_phone, (c_acctbal*100)::INTEGER a, c_mktsegment, "
                 "c_comment from customer order by c_custkey").fetchnumpy()
o = c_order
SEG = sorted(set(cu["c_mktsegment"]))
save("c_key", cu["c_custkey"][o].astype(np.int32))
save("c_nation", cu["c_nationkey"][o].astype(np.int8))
save("c_acctbal", cu["a"][o].astype(np.int32))
save("c_seg", codes(cu["c_mktsegment"][o], SEG))
for c, w in [("c_name", 25), ("c_address", 40), ("c_phone", 15), ("c_comment", 117)]:
    save(c, fixed(list(cu[c][o]), w))
NC = len(o)
print("supplier / customer done", NS, NC, flush=True)

# ---------------------------------------------------------------- part
pa = con.execute("select p_partkey, p_mfgr, p_brand, p_type, p_size, p_container from part order by 1").fetchnumpy()
assert (pa["p_partkey"] == np.arange(1, len(pa["p_partkey"]) + 1)).all()
TYPES, BRANDS, CONTS = sorted(set(pa["p_type"])), sorted(set(pa["p_brand"])), sorted(set(pa["p_container"]))
p_type, p_brand, p_cont = codes(pa["p_type"], TYPES), codes(pa["p_brand"], BRANDS), codes(pa["p_container"], CONTS)
p_size = pa["p_size"].astype(np.int8)
save("p_type", p_type); save("p_brand", p_brand); save("p_container", p_cont); save("p_size", p_size)
save("p_mfgr", fixed(list(pa["p_mfgr"]), 25))
p_name = list(con.execute("select p_name from part order by p_partkey").fetchnumpy()["p_name"])
save("p_name", fixed(p_name, 56))
p_forest = np.array([x.startswith("forest") for x in p_name])
NP = len(p_type)

# ---------------------------------------------------------------- orders (rank order)
od = con.execute(f"""select o_orderkey, o_custkey, o_orderstatus, (o_orderdate - DATE '1992-01-01')::SMALLINT d,
                     o_orderpriority, o_shippriority from orders order by o_orderkey""").fetchnumpy()
okey = od["o_orderkey"].astype(np.int64)
NO = len(okey)
PRIO = sorted(set(od["o_orderpriority"]))
STAT = sorted(set(od["o_orderstatus"]))
o_cust = c_lut[od["o_custkey"]]
save("o_key", okey.astype(np.int32)); save("o_cust", o_cust); save("o_date", od["d"].astype(np.int16))
save("o_status", codes(od["o_orderstatus"], STAT)); save("o_prio", codes(od["o_orderpriority"], PRIO))
save("o_shippri", od["o_shippriority"].astype(np.int32))
o_date = od["d"].astype(np.int16)
o_status = codes(od["o_orderstatus"], STAT)
o_prio = codes(od["o_orderpriority"], PRIO)
print("orders done", NO, flush=True)

# ---------------------------------------------------------------- lineitem (dbgen order)
RF, MODES, INSTR = [sorted(r[0] for r in con.execute(f"select distinct {c} from lineitem").fetchall())
                    for c in ["l_returnflag", "l_shipmode", "l_shipinstruct"]]
lst = lambda v: "[" + ",".join("'" + x + "'" for x in v) + "]"
li = con.execute(f"""select l_orderkey, l_partkey, l_suppkey, l_quantity::TINYINT q, (l_extendedprice*100)::INTEGER p,
        (l_discount*100)::TINYINT di, (list_position({lst(RF)}, l_returnflag) - 1)::UTINYINT rf,
        (list_position({lst(INSTR)}, l_shipinstruct) - 1)::UTINYINT ins, (list_position({lst(MODES)}, l_shipmode) - 1)::UTINYINT md,
        (l_shipdate - DATE '1992-01-01')::SMALLINT s, (l_commitdate - DATE '1992-01-01')::SMALLINT c,
        (l_receiptdate - DATE '1992-01-01')::SMALLINT r from lineitem""").fetchnumpy()
lok = li["l_orderkey"].astype(np.int64)
assert (np.diff(lok) >= 0).all(), "lineitem not in orderkey order"
N = len(lok)
rank = np.searchsorted(okey, lok).astype(np.int32)
assert (okey[rank] == lok).all()
l_supp = s_lut[li["l_suppkey"]]
l_part = (li["l_partkey"] - 1).astype(np.int32)
l_qty, l_price, l_disc = li["q"].astype(np.int8), li["p"].astype(np.int32), li["di"].astype(np.int8)
l_ship, l_commit, l_rcpt = li["s"].astype(np.int16), li["c"].astype(np.int16), li["r"].astype(np.int16)
l_rf, l_mode, l_instr = li["rf"].astype(np.uint8), li["md"].astype(np.uint8), li["ins"].astype(np.uint8)
save("li_rank", rank); save("li_rank8", (rank & 255).astype(np.uint8))
BLK = 512
base = rank[::BLK].astype(np.int32)
last = rank[np.minimum(np.arange(len(base)) * BLK + BLK - 1, N - 1)]
span = last - base
assert span.max() <= 255, span.max()
save("li_base", base)
off = np.zeros(NO + 1, np.int32)
np.cumsum(np.bincount(rank, minlength=NO), out=off[1:])
save("o_off", off)
for nm, a in [("li_supp", l_supp), ("li_part", l_part), ("li_qty", l_qty), ("li_price", l_price), ("li_disc", l_disc),
              ("li_ship", l_ship), ("li_commit", l_commit), ("li_receipt", l_rcpt), ("li_rf", l_rf),
              ("li_mode", l_mode), ("li_instr", l_instr)]:
    save(nm, a)
meta.update(N=N, NO=NO, NC=NC, NS=NS, NP=NP, li_blocks=len(base), li_span_max=int(span.max()),
            li_orders_per_block_mean=float((span + 1).mean()))
print("lineitem done", N, "span max", span.max(), flush=True)

# ---------------------------------------------------------------- partsupp (dbgen order)
ps = con.execute("select ps_partkey, ps_suppkey, (ps_supplycost*100)::INTEGER c, ps_availqty from partsupp").fetchnumpy()
pp = (ps["ps_partkey"] - 1).astype(np.int32)
assert (np.diff(pp) >= 0).all()
NPS = len(pp)
ps_supp = s_lut[ps["ps_suppkey"]]
ps_cost = ps["c"].astype(np.int32)
save("ps_avail", ps["ps_availqty"].astype(np.int32))
save("ps_part", pp); save("ps_rank8", (pp & 255).astype(np.uint8)); save("ps_supp", ps_supp); save("ps_cost", ps_cost)
pbase = pp[::BLK].astype(np.int32)
plast = pp[np.minimum(np.arange(len(pbase)) * BLK + BLK - 1, NPS - 1)]
assert (plast - pbase).max() <= 255
save("ps_base", pbase)
poff = np.zeros(NP + 1, np.int32)
np.cumsum(np.bincount(pp, minlength=NP), out=poff[1:])
save("ps_off", poff)
meta.update(NPS=NPS, ps_blocks=len(pbase))

# ---------------------------------------------------------------- query constants
def rng(d, k):
    return list(d[k])


Y = [day(f"{y}-01-01") for y in range(1992, 2000)]
save("year_start", np.array(Y, np.int16))
C = dict(
    q2=dict(size=15, brass=[i for i, t in enumerate(TYPES) if t.endswith("BRASS")], supp=rng(s_reg_rng, "EUROPE")),
    q3=dict(seg=SEG.index("BUILDING"), date=day("1995-03-15")),
    q4=dict(lo=day("1993-07-01"), hi=day("1993-10-01") - 1),
    q5=dict(lo=day("1994-01-01"), hi=day("1995-01-01") - 1, cust=rng(c_reg_rng, "ASIA"), supp=rng(s_reg_rng, "ASIA")),
    q7=dict(lo=day("1995-01-01"), hi=day("1996-12-31"), c_fr=rng(c_nat_rng, "FRANCE"), c_de=rng(c_nat_rng, "GERMANY"),
            s_fr=rng(s_nat_rng, "FRANCE"), s_de=rng(s_nat_rng, "GERMANY")),
    q8=dict(lo=day("1995-01-01"), hi=day("1996-12-31"), cust=rng(c_reg_rng, "AMERICA"), supp_br=rng(s_nat_rng, "BRAZIL"),
            ptype=TYPES.index("ECONOMY ANODIZED STEEL")),
    q10=dict(lo=day("1993-10-01"), hi=day("1994-01-01") - 1, rf=RF.index("R")),
    q17=dict(brand=BRANDS.index("Brand#23"), cont=CONTS.index("MED BOX")),
    q19=dict(mode=[MODES.index(m) for m in ["AIR", "AIR REG"] if m in MODES], instr=INSTR.index("DELIVER IN PERSON"),
             qlo=1, qhi=30,
             groups=[[BRANDS.index("Brand#12"), 1, 11, 1, 5] + [CONTS.index(c) for c in ["SM CASE", "SM BOX", "SM PACK", "SM PKG"]],
                     [BRANDS.index("Brand#23"), 10, 20, 1, 10] + [CONTS.index(c) for c in ["MED BAG", "MED BOX", "MED PKG", "MED PACK"]],
                     [BRANDS.index("Brand#34"), 20, 30, 1, 15] + [CONTS.index(c) for c in ["LG CASE", "LG BOX", "LG PACK", "LG PKG"]]]),
    q21=dict(status=STAT.index("F"), supp=rng(s_nat_rng, "SAUDI ARABIA")),
    q20=dict(prefix=list(b"forest"), supp=rng(s_nat_rng, "CANADA"), lo=day("1994-01-01"), hi=day("1995-01-01") - 1),
)
meta["consts"] = C
meta["dicts"] = dict(RF=RF, MODES=MODES, INSTR=INSTR, PRIO=PRIO, STAT=STAT, SEG=SEG)


def win(r, lo, hi):
    return (r >= lo) & (r <= hi)


# ---------------------------------------------------------------- exact bank bitmaps (fact rows)
bank = {}
c3 = C["q3"]
S = (o_date < c3["date"]) & (np.fromfile(os.path.join(OUT, "c_seg.bin"), np.uint8)[o_cust] == c3["seg"])
bank[3] = (l_ship > c3["date"]) & S[rank]
c4 = C["q4"]
bank[4] = (l_commit < l_rcpt) & win(o_date, c4["lo"], c4["hi"])[rank]
c5 = C["q5"]
S = win(o_date, c5["lo"], c5["hi"]) & win(o_cust, *c5["cust"])
bank[5] = S[rank] & win(l_supp, *c5["supp"])
c7 = C["q7"]
Sfr, Sde = win(o_cust, *c7["c_fr"]), win(o_cust, *c7["c_de"])
bank[7] = win(l_ship, c7["lo"], c7["hi"]) & ((Sfr[rank] & win(l_supp, *c7["s_de"])) | (Sde[rank] & win(l_supp, *c7["s_fr"])))
c8 = C["q8"]
bank[8] = (win(o_date, c8["lo"], c8["hi"]) & win(o_cust, *c8["cust"]))[rank]
c10 = C["q10"]
bank[10] = (l_rf == c10["rf"]) & win(o_date, c10["lo"], c10["hi"])[rank]
c19 = C["q19"]
bank[19] = np.isin(l_mode, c19["mode"]) & (l_instr == c19["instr"]) & win(l_qty, c19["qlo"], c19["qhi"])
c21 = C["q21"]
bank[21] = (o_status == c21["status"])[rank] & (l_commit < l_rcpt) & win(l_supp, *c21["supp"])
c2 = C["q2"]
Sp = (p_size == c2["size"]) & np.isin(p_type, c2["brass"])
bank[2] = Sp[pp] & win(ps_supp, *c2["supp"])
bank[20] = p_forest[pp] & win(ps_supp, *C["q20"]["supp"])
bank["20li"] = win(l_ship, C["q20"]["lo"], C["q20"]["hi"]) & win(l_supp, *C["q20"]["supp"])   # optional 2nd bank scan
bank["4b"] = l_commit < l_rcpt                                    # variant: late lines only, no window
bank["7s"] = win(l_ship, c7["lo"], c7["hi"]) & (Sfr | Sde)[rank] & win(l_supp, c7["s_fr"][0], c7["s_de"][1])  # superset
surv = {}
for q, m in bank.items():
    save(f"bank_q{q}", bits(m))
    surv[q] = int(m.sum())
meta["bank_survivors"] = surv
print("bank bitmaps", surv, flush=True)

# ---------------------------------------------------------------- DuckDB references (original tables)
E4 = "::HUGEINT"
REF = {}
REF[2] = con.execute("""select (s_acctbal*100)::BIGINT, s_suppkey, n_nationkey, p_partkey
 from part, supplier, partsupp, nation, region
 where p_partkey = ps_partkey and s_suppkey = ps_suppkey and p_size = 15 and p_type like '%BRASS'
   and s_nationkey = n_nationkey and n_regionkey = r_regionkey and r_name = 'EUROPE'
   and ps_supplycost = (select min(ps_supplycost) from partsupp, supplier, nation, region
       where p_partkey = ps_partkey and s_suppkey = ps_suppkey and s_nationkey = n_nationkey
         and n_regionkey = r_regionkey and r_name = 'EUROPE')
 order by s_acctbal desc, n_name, s_name, p_partkey limit 100""").fetchall()
REF[3] = con.execute(f"""select l_orderkey, (sum(l_extendedprice * (1 - l_discount))*10000){E4} as revenue,
   (o_orderdate - DATE '1992-01-01')::INTEGER, o_shippriority
 from customer, orders, lineitem
 where c_mktsegment = 'BUILDING' and c_custkey = o_custkey and l_orderkey = o_orderkey
   and o_orderdate < DATE '1995-03-15' and l_shipdate > DATE '1995-03-15'
 group by l_orderkey, o_orderdate, o_shippriority order by revenue desc, o_orderdate limit 10""").fetchall()
REF[4] = con.execute("""select o_orderpriority, count(*) from orders
 where o_orderdate >= DATE '1993-07-01' and o_orderdate < DATE '1993-10-01'
   and exists (select * from lineitem where l_orderkey = o_orderkey and l_commitdate < l_receiptdate)
 group by o_orderpriority order by o_orderpriority""").fetchall()
REF[4] = [(PRIO.index(p), c) for p, c in REF[4]]
REF[5] = con.execute(f"""select n_nationkey, (sum(l_extendedprice * (1 - l_discount))*10000){E4} as revenue
 from customer, orders, lineitem, supplier, nation, region
 where c_custkey = o_custkey and l_orderkey = o_orderkey and l_suppkey = s_suppkey and c_nationkey = s_nationkey
   and s_nationkey = n_nationkey and n_regionkey = r_regionkey and r_name = 'ASIA'
   and o_orderdate >= DATE '1994-01-01' and o_orderdate < DATE '1995-01-01'
 group by n_nationkey order by revenue desc""").fetchall()
REF[7] = con.execute(f"""select n1.n_nationkey, n2.n_nationkey, extract(year from l_shipdate) y,
   (sum(l_extendedprice * (1 - l_discount))*10000){E4}
 from supplier, lineitem, orders, customer, nation n1, nation n2
 where s_suppkey = l_suppkey and o_orderkey = l_orderkey and c_custkey = o_custkey
   and s_nationkey = n1.n_nationkey and c_nationkey = n2.n_nationkey
   and ((n1.n_name = 'FRANCE' and n2.n_name = 'GERMANY') or (n1.n_name = 'GERMANY' and n2.n_name = 'FRANCE'))
   and l_shipdate between DATE '1995-01-01' and DATE '1996-12-31'
 group by 1, 2, 3 order by n1.n_nationkey, n2.n_nationkey, y""").fetchall()
REF[8] = con.execute(f"""select extract(year from o_orderdate) y,
   (sum(case when n2.n_name = 'BRAZIL' then l_extendedprice * (1 - l_discount) else 0 end)*10000){E4},
   (sum(l_extendedprice * (1 - l_discount))*10000){E4}
 from part, supplier, lineitem, orders, customer, nation n1, nation n2, region
 where p_partkey = l_partkey and s_suppkey = l_suppkey and l_orderkey = o_orderkey and o_custkey = c_custkey
   and c_nationkey = n1.n_nationkey and n1.n_regionkey = r_regionkey and r_name = 'AMERICA'
   and s_nationkey = n2.n_nationkey and o_orderdate between DATE '1995-01-01' and DATE '1996-12-31'
   and p_type = 'ECONOMY ANODIZED STEEL'
 group by y order by y""").fetchall()
REF[10] = con.execute(f"""select c_custkey, (sum(l_extendedprice * (1 - l_discount))*10000){E4} as revenue,
   (c_acctbal*100)::BIGINT, c_nationkey
 from customer, orders, lineitem, nation
 where c_custkey = o_custkey and l_orderkey = o_orderkey and o_orderdate >= DATE '1993-10-01'
   and o_orderdate < DATE '1994-01-01' and l_returnflag = 'R' and c_nationkey = n_nationkey
 group by c_custkey, c_name, c_acctbal, c_phone, n_name, c_address, c_comment, c_nationkey
 order by revenue desc limit 20""").fetchall()
REF[17] = con.execute(f"""select (sum(l_extendedprice)*100){E4} from lineitem, part
 where p_partkey = l_partkey and p_brand = 'Brand#23' and p_container = 'MED BOX'
   and l_quantity < (select 0.2 * avg(l_quantity) from lineitem where l_partkey = p_partkey)""").fetchall()
REF[19] = con.execute(f"""select (sum(l_extendedprice * (1 - l_discount))*10000){E4} from lineitem, part
 where (p_partkey = l_partkey and p_brand = 'Brand#12' and p_container in ('SM CASE', 'SM BOX', 'SM PACK', 'SM PKG')
        and l_quantity >= 1 and l_quantity <= 1 + 10 and p_size between 1 and 5
        and l_shipmode in ('AIR', 'AIR REG') and l_shipinstruct = 'DELIVER IN PERSON')
    or (p_partkey = l_partkey and p_brand = 'Brand#23' and p_container in ('MED BAG', 'MED BOX', 'MED PKG', 'MED PACK')
        and l_quantity >= 10 and l_quantity <= 10 + 10 and p_size between 1 and 10
        and l_shipmode in ('AIR', 'AIR REG') and l_shipinstruct = 'DELIVER IN PERSON')
    or (p_partkey = l_partkey and p_brand = 'Brand#34' and p_container in ('LG CASE', 'LG BOX', 'LG PACK', 'LG PKG')
        and l_quantity >= 20 and l_quantity <= 20 + 10 and p_size between 1 and 15
        and l_shipmode in ('AIR', 'AIR REG') and l_shipinstruct = 'DELIVER IN PERSON')""").fetchall()
REF[21] = con.execute("""select s_suppkey, count(*) as numwait
 from supplier, lineitem l1, orders, nation
 where s_suppkey = l1.l_suppkey and o_orderkey = l1.l_orderkey and o_orderstatus = 'F'
   and l1.l_receiptdate > l1.l_commitdate
   and exists (select * from lineitem l2 where l2.l_orderkey = l1.l_orderkey and l2.l_suppkey <> l1.l_suppkey)
   and not exists (select * from lineitem l3 where l3.l_orderkey = l1.l_orderkey and l3.l_suppkey <> l1.l_suppkey
                   and l3.l_receiptdate > l3.l_commitdate)
   and s_nationkey = n_nationkey and n_name = 'SAUDI ARABIA'
 group by s_name, s_suppkey order by numwait desc, s_name limit 100""").fetchall()
REF[20] = con.execute("""select s_suppkey from supplier, nation
 where s_suppkey in (select ps_suppkey from partsupp
     where ps_partkey in (select p_partkey from part where p_name like 'forest%')
       and ps_availqty > (select 0.5 * sum(l_quantity) from lineitem where l_partkey = ps_partkey
           and l_suppkey = ps_suppkey and l_shipdate >= DATE '1994-01-01' and l_shipdate < DATE '1995-01-01'))
   and s_nationkey = n_nationkey and n_name = 'CANADA' order by s_name""").fetchall()
for q, rows in REF.items():
    with open(os.path.join(OUT, f"ref_q{q}.txt"), "w") as f:
        flat = [int(v) for r in rows for v in r]
        f.write(f"{len(flat)}\n" + " ".join(str(v) for v in flat) + "\n")
    meta.setdefault("ref_rows", {})[q] = len(rows)
json.dump(meta, open(os.path.join(OUT, "meta.json"), "w"), indent=1)
with open(os.path.join(OUT, "consts.txt"), "w") as f:        # flat "name value" lines for the bench
    def put(k, v):
        if isinstance(v, (list, tuple)):
            f.write(f"{k} {len(v)} " + " ".join(str(int(x)) for x in v) + "\n")
        else:
            f.write(f"{k} 1 {int(v)}\n")
    for k in ["N", "NO", "NC", "NS", "NP", "NPS", "li_blocks", "ps_blocks"]:
        put(k, meta[k])
    for q, d in C.items():
        for k, v in d.items():
            if k == "groups":
                for g, row in enumerate(v):
                    put(f"{q}.g{g}", row)
            else:
                put(f"{q}.{k}", v)
print("done", OUT, json.dumps(meta["ref_rows"]))
