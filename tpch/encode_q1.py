#!/usr/bin/env python3
"""Columns Q1 needs beyond G1: l_returnflag, l_linestatus (G2; int8 lexicographic codes: A 0, N 1, R 2 / F 0, O 1) and
l_tax (G3; int8 x100). Record i = row i of the lineitem parquet. Also the Q1 DuckDB reference with exact integer sums
(units: qty 1, price 1e-2, disc_price 1e-4, charge 1e-6, disc 1e-2).
    encode_q1.py [sf=10] -> cache/li_q1x_sf<sf>.npz, cache/bin_sf<sf>/{rf,ls,tax}.bin, results/ref_q1_sf<sf>.json
"""
import json, os, sys
import duckdb, numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from encode import PARQ, day                                         # noqa: E402


def main():
    sf = int(sys.argv[1]) if len(sys.argv) > 1 else 10
    li = os.path.join(PARQ.format(sf=sf), "lineitem", "*.parquet")
    con = duckdb.connect()
    t = con.execute(f"select l_returnflag rf, l_linestatus ls, (l_tax*100)::TINYINT tx from read_parquet('{li}')").fetchnumpy()
    RF, LS = sorted(set(t["rf"])), sorted(set(t["ls"]))
    rf = np.searchsorted(np.array(RF, dtype=object), t["rf"]).astype(np.int8)
    ls = np.searchsorted(np.array(LS, dtype=object), t["ls"]).astype(np.int8)
    x = dict(rf=rf, ls=ls, tax=t["tx"].astype(np.int8))
    np.savez(os.path.join(HERE, "cache", f"li_q1x_sf{sf}.npz"), **x)
    b = os.path.join(HERE, "cache", f"bin_sf{sf}")
    for k, v in x.items():
        v.tofile(os.path.join(b, f"{k}.bin"))
    ref = con.execute(f"""select l_returnflag, l_linestatus, sum(l_quantity), sum(l_extendedprice),
          sum(l_extendedprice * (1 - l_discount)), sum(l_extendedprice * (1 - l_discount) * (1 + l_tax)),
          avg(l_quantity), avg(l_extendedprice), avg(l_discount), count(*), sum(l_discount)
        from read_parquet('{li}') where l_shipdate <= CAST('1998-09-02' AS date)
        group by l_returnflag, l_linestatus order by l_returnflag, l_linestatus""").fetchall()
    g1 = np.load(os.path.join(HERE, "cache", f"li_g1_sf{sf}.npz"))
    m = g1["ship"] <= day("1998-09-02")
    key = rf.astype(np.int64) * 2 + ls
    p, d, q, tx = (g1["price"].astype(np.int64), g1["disc"].astype(np.int64), g1["qty"].astype(np.int64),
                   x["tax"].astype(np.int64))
    dp = p * (100 - d)
    ch = dp * (100 + tx)
    rows = []
    for r in ref:
        k = RF.index(r[0]) * 2 + LS.index(r[1])
        s = m & (key == k)
        mine = dict(key=k, rf=r[0], ls=r[1], sum_qty=int(q[s].sum()), sum_price=int(p[s].sum()),
                    sum_dp=int(dp[s].sum()), sum_charge=int(ch[s].sum()), sum_disc=int(d[s].sum()), count=int(s.sum()))
        assert (mine["sum_qty"] == int(r[2]) and mine["sum_price"] == int(round(r[3] * 100))
                and mine["sum_dp"] == int(round(r[4] * 10000)) and mine["sum_charge"] == int(round(r[5] * 1000000))
                and mine["count"] == r[9] and mine["sum_disc"] == int(round(r[10] * 100))), (mine, r)
        mine.update(avg_qty=float(r[6]), avg_price=float(r[7]), avg_disc=float(r[8]))
        rows.append(mine)
    out = dict(sf=sf, rows=rows, selected=int(m.sum()), dict_rf=RF, dict_ls=LS, consts=dict(ship_hi=day("1998-09-02")))
    json.dump(out, open(os.path.join(HERE, "results", f"ref_q1_sf{sf}.json"), "w"), indent=1)
    print(out["selected"], [(r["rf"], r["ls"], r["count"]) for r in rows])


if __name__ == "__main__":
    main()
