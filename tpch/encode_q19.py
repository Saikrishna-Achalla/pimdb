#!/usr/bin/env python3
"""Columns Q19 needs beyond G1/G2: denormalized part attributes in G4 (p_brand, p_container: int8 lexicographic codes;
p_size: int8) and l_shipinstruct in G2 (int8 lexicographic code). Record i = row i of the lineitem parquet. Also the
Q19 DuckDB reference and the predicate constants: the PIM superset (notes/20 section 2: shipmode == AIR ('AIR REG' is
absent from the data and dropped), shipinstruct == DELIVER IN PERSON, quantity 1-30, size 1-15, brand #12..#34) and the
three exact OR groups rechecked on the GPU.
    encode_q19.py [sf=10] -> cache/li_g4b_sf<sf>.npz, cache/li_g2b_sf<sf>.npz, cache/bin_sf<sf>/{brand,container,size,
                             instruct}.bin, results/ref_q19_sf<sf>.json
"""
import json, os, sys
import duckdb, numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from encode import PARQ                                              # noqa: E402

GROUPS = [("Brand#12", ("SM CASE", "SM BOX", "SM PACK", "SM PKG"), 1, 11, 1, 5),
          ("Brand#23", ("MED BAG", "MED BOX", "MED PKG", "MED PACK"), 10, 20, 1, 10),
          ("Brand#34", ("LG CASE", "LG BOX", "LG PACK", "LG PKG"), 20, 30, 1, 15)]


def main():
    sf = int(sys.argv[1]) if len(sys.argv) > 1 else 10
    P = PARQ.format(sf=sf)
    li, pa = os.path.join(P, "lineitem", "*.parquet"), os.path.join(P, "part", "*.parquet")
    con = duckdb.connect()
    D = {c: [r[0] for r in con.execute(f"select distinct {c} from read_parquet('{pa}') order by 1").fetchall()]
         for c in ("p_brand", "p_container")}
    D["l_shipinstruct"] = [r[0] for r in con.execute(f"select distinct l_shipinstruct from read_parquet('{li}') order by 1").fetchall()]
    D["l_shipmode"] = json.load(open(os.path.join(HERE, "results", "dict_g23.json")))["shipmode"]
    p = con.execute(f"select p_partkey, p_brand, p_container, p_size from read_parquet('{pa}') order by 1").fetchall()
    assert [r[0] for r in p] == list(range(1, len(p) + 1))
    cb = {t: i for i, t in enumerate(D["p_brand"])}
    cc = {t: i for i, t in enumerate(D["p_container"])}
    pb = np.array([cb[r[1]] for r in p], np.int8)
    pc = np.array([cc[r[2]] for r in p], np.int8)
    ps = np.array([r[3] for r in p], np.int8)
    t = con.execute(f"select l_partkey, l_shipinstruct from read_parquet('{li}')").fetchnumpy()
    pk = t["l_partkey"].astype(np.int64) - 1
    ci = {s: i for i, s in enumerate(D["l_shipinstruct"])}
    instr = np.vectorize(ci.get, otypes=[np.int8])(t["l_shipinstruct"])
    g4b = dict(brand=pb[pk], container=pc[pk], size=ps[pk])
    np.savez(os.path.join(HERE, "cache", f"li_g4b_sf{sf}.npz"), **g4b)
    np.savez(os.path.join(HERE, "cache", f"li_g2b_sf{sf}.npz"), instruct=instr)
    b = os.path.join(HERE, "cache", f"bin_sf{sf}")
    for k, v in {**g4b, "instruct": instr}.items():
        v.tofile(os.path.join(b, f"{k}.bin"))
    groups = [dict(brand=cb[br], containers=sorted(cc[x] for x in cs), qty_lo=ql, qty_hi=qh, size_lo=sl, size_hi=sh)
              for br, cs, ql, qh, sl, sh in GROUPS]
    sup = dict(mode=D["l_shipmode"].index("AIR"), instruct=ci["DELIVER IN PERSON"], qty_lo=1, qty_hi=30, size_lo=1,
               size_hi=15, brand_lo=min(g["brand"] for g in groups), brand_hi=max(g["brand"] for g in groups))
    assert "AIR REG" not in D["l_shipmode"]
    q = con.execute("select query from tpch_queries() where query_nr=19").fetchone()[0] \
        if con.execute("load tpch") is not None else None
    con.execute(f"create view lineitem as select * from read_parquet('{li}')")
    con.execute(f"create view part as select * from read_parquet('{pa}')")
    rev = con.execute(q).fetchone()[0]
    # same from the codes
    g1 = np.load(os.path.join(HERE, "cache", f"li_g1_sf{sf}.npz"))
    g2 = np.load(os.path.join(HERE, "cache", f"li_g2_sf{sf}.npz"))
    qty = g1["qty"]
    m_sup = ((g2["shipmode"] == sup["mode"]) & (instr == sup["instruct"]) & (qty >= 1) & (qty <= 30)
             & (g4b["size"] >= 1) & (g4b["size"] <= 15) & (g4b["brand"] >= sup["brand_lo"]) & (g4b["brand"] <= sup["brand_hi"]))
    exact = np.zeros(len(qty), bool)
    for g in groups:
        exact |= ((g4b["brand"] == g["brand"]) & np.isin(g4b["container"], g["containers"]) & (qty >= g["qty_lo"])
                  & (qty <= g["qty_hi"]) & (g4b["size"] >= g["size_lo"]) & (g4b["size"] <= g["size_hi"]))
    exact &= m_sup
    r = int((g1["price"][exact].astype(np.int64) * (100 - g1["disc"][exact].astype(np.int64))).sum())
    assert r == int(round(rev * 10000)), (r, rev)
    out = dict(sf=sf, revenue=str(rev), revenue_e4=r, pim_selected=int(m_sup.sum()), final_selected=int(exact.sum()),
               superset=sup, groups=groups, dicts={k: v for k, v in D.items()})
    json.dump(out, open(os.path.join(HERE, "results", f"ref_q19_sf{sf}.json"), "w"), indent=1)
    print({k: v for k, v in out.items() if k != "dicts"})


if __name__ == "__main__":
    main()
