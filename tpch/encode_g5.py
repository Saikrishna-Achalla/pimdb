#!/usr/bin/env python3
"""Keys group G5 of notes/20 section 4 (l_orderkey, l_suppkey, int32, record order = lineitem parquet row order), the
GPU-format supplier string columns (fixed-width, NUL-padded, indexed by s_suppkey; dense 1..S), and the Q15 reference.
    encode_g5.py [sf=10] -> cache/li_g5_sf<sf>.npz, cache/bin_sf<sf>/{suppkey,orderkey,supp_*}.bin, results/ref_q15_sf<sf>.json
"""
import json, os, sys
import duckdb, numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from encode import PARQ, day                                         # noqa: E402

W = dict(name=25, address=40, phone=15)                              # TPC-H widths (max seen: 18, 40, 15)


def main():
    sf = int(sys.argv[1]) if len(sys.argv) > 1 else 10
    P = PARQ.format(sf=sf)
    li, su = os.path.join(P, "lineitem", "*.parquet"), os.path.join(P, "supplier", "*.parquet")
    con = duckdb.connect()
    t = con.execute(f"select l_orderkey, l_suppkey from read_parquet('{li}')").fetchnumpy()
    g5 = dict(orderkey=t["l_orderkey"].astype(np.int32), suppkey=t["l_suppkey"].astype(np.int32))
    np.savez(os.path.join(HERE, "cache", f"li_g5_sf{sf}.npz"), **g5)
    b = os.path.join(HERE, "cache", f"bin_sf{sf}")
    os.makedirs(b, exist_ok=True)
    for k, v in g5.items():
        v.tofile(os.path.join(b, f"{k}.bin"))
    s = con.execute(f"select s_suppkey, s_name, s_address, s_phone from read_parquet('{su}') order by 1").fetchall()
    S = len(s)
    assert [r[0] for r in s] == list(range(1, S + 1))
    for j, (k, w) in enumerate(W.items()):
        a = np.zeros((S + 1, w), np.uint8)
        for r in s:
            e = r[j + 1].encode()
            assert len(e) <= w
            a[r[0], :len(e)] = np.frombuffer(e, np.uint8)
        a.tofile(os.path.join(b, f"supp_{k}.bin"))
    open(os.path.join(b, "supp_n.txt"), "w").write(str(S + 1))
    rows = con.execute(f"""with revenue as (select l_suppkey as supplier_no,
          sum(l_extendedprice * (1 - l_discount)) as total_revenue from read_parquet('{li}')
          where l_shipdate >= CAST('1996-01-01' AS date) and l_shipdate < CAST('1996-04-01' AS date) group by supplier_no)
        select s_suppkey, s_name, s_address, s_phone, total_revenue from read_parquet('{su}'), revenue
        where s_suppkey = supplier_no and total_revenue = (select max(total_revenue) from revenue) order by s_suppkey"""
                       ).fetchall()
    n_sel = con.execute(f"""select count(*) from read_parquet('{li}') where l_shipdate >= DATE '1996-01-01'
                            and l_shipdate < DATE '1996-04-01'""").fetchone()[0]
    # same from the codes
    g1 = np.load(os.path.join(HERE, "cache", f"li_g1_sf{sf}.npz"))
    m = (g1["ship"] >= day("1996-01-01")) & (g1["ship"] <= day("1996-03-31"))
    rev = g1["price"][m].astype(np.int64) * (100 - g1["disc"][m].astype(np.int64))
    tot = np.zeros(S + 1, np.int64)
    np.add.at(tot, g5["suppkey"][m], rev)
    mx = int(tot.max())
    keys = np.nonzero(tot == mx)[0].tolist()
    assert keys == [r[0] for r in rows] and mx == int(round(rows[0][4] * 10000)) and int(m.sum()) == n_sel
    out = dict(sf=sf, rows=[[r[0], r[1], r[2], r[3], str(r[4])] for r in rows], max_e4=mx, keys=keys,
               n_selected=n_sel, n_supp=S, consts=dict(ship_lo=day("1996-01-01"), ship_hi=day("1996-03-31")))
    json.dump(out, open(os.path.join(HERE, "results", f"ref_q15_sf{sf}.json"), "w"), indent=1)
    print(out)


if __name__ == "__main__":
    main()
