#!/usr/bin/env python3
"""Line-flag group G2 and order-attribute group G3 of notes/20 section 4, phase 1: the columns Q12 needs.
  G2: l_commitdate, l_receiptdate (int16 days since 1992-01-01), l_shipmode (int8 code, lexicographic: AIR 0 .. TRUCK 6)
  G3: o_orderpriority (int8 code, lexicographic: 1-URGENT 0 .. 5-LOW 4), denormalized from orders by l_orderkey
Record i = row i of the lineitem parquet. Also writes the Q12 DuckDB reference (original normalized query).
    encode_g23.py [sf=10] -> cache/li_g2_sf<sf>.npz, cache/li_g3_sf<sf>.npz, cache/bin_sf<sf>/{commit,receipt,shipmode,
                             prio}.bin, results/dict_g23.json, results/ref_q12_sf<sf>.json
"""
import json, os, sys
import duckdb, numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from encode import PARQ, day                                         # noqa: E402


def main():
    sf = int(sys.argv[1]) if len(sys.argv) > 1 else 10
    P = PARQ.format(sf=sf)
    li, od = os.path.join(P, "lineitem", "*.parquet"), os.path.join(P, "orders", "*.parquet")
    con = duckdb.connect()
    modes = [r[0] for r in con.execute(f"select distinct l_shipmode from read_parquet('{li}') order by 1").fetchall()]
    prios = [r[0] for r in con.execute(f"select distinct o_orderpriority from read_parquet('{od}') order by 1").fetchall()]
    con.execute("create table dm(t VARCHAR, c TINYINT)")
    con.executemany("insert into dm values (?, ?)", [[t, i] for i, t in enumerate(modes)])
    con.execute("create table dp(t VARCHAR, c TINYINT)")
    con.executemany("insert into dp values (?, ?)", [[t, i] for i, t in enumerate(prios)])
    t = con.execute(f"""select (l.l_commitdate - DATE '1992-01-01')::SMALLINT cm, (l.l_receiptdate - DATE '1992-01-01')::SMALLINT rc,
            dm.c sm, dp.c pr
        from read_parquet('{li}', file_row_number=true) l join dm on l.l_shipmode = dm.t
        join read_parquet('{od}') o on o.o_orderkey = l.l_orderkey join dp on o.o_orderpriority = dp.t
        order by l.file_row_number""").fetchnumpy()
    g2 = dict(commit=t["cm"].astype(np.int16), receipt=t["rc"].astype(np.int16), shipmode=t["sm"].astype(np.int8))
    g3 = dict(prio=t["pr"].astype(np.int8))
    np.savez(os.path.join(HERE, "cache", f"li_g2_sf{sf}.npz"), **g2)
    np.savez(os.path.join(HERE, "cache", f"li_g3_sf{sf}.npz"), **g3)
    b = os.path.join(HERE, "cache", f"bin_sf{sf}")
    for k, v in {**g2, **g3}.items():
        v.tofile(os.path.join(b, f"{k}.bin"))
    json.dump(dict(shipmode=modes, orderpriority=prios), open(os.path.join(HERE, "results", "dict_g23.json"), "w"))
    ref = con.execute(f"""select l_shipmode,
          sum(case when o_orderpriority = '1-URGENT' or o_orderpriority = '2-HIGH' then 1 else 0 end),
          sum(case when o_orderpriority <> '1-URGENT' and o_orderpriority <> '2-HIGH' then 1 else 0 end)
        from read_parquet('{od}'), read_parquet('{li}') where o_orderkey = l_orderkey and l_shipmode in ('MAIL', 'SHIP')
          and l_commitdate < l_receiptdate and l_shipdate < l_commitdate
          and l_receiptdate >= CAST('1994-01-01' AS date) and l_receiptdate < CAST('1995-01-01' AS date)
        group by l_shipmode order by l_shipmode""").fetchall()
    c = dict(mode_a=modes.index("MAIL"), mode_b=modes.index("SHIP"), rcpt_lo=day("1994-01-01"),
             rcpt_hi=day("1994-12-31"), high_lo=0, high_hi=1, n_prio=len(prios))
    g1 = np.load(os.path.join(HERE, "cache", f"li_g1_sf{sf}.npz"))
    pim = (((g2["shipmode"] == c["mode_a"]) | (g2["shipmode"] == c["mode_b"])) & (g2["receipt"] >= c["rcpt_lo"])
           & (g2["receipt"] <= c["rcpt_hi"]))
    full = pim & (g2["commit"] < g2["receipt"]) & (g1["ship"] < g2["commit"])
    mine = []
    for m in (c["mode_a"], c["mode_b"]):
        s = full & (g2["shipmode"] == m)
        hi = int((s & (g3["prio"] <= c["high_hi"])).sum())
        mine.append((modes[m], hi, int(s.sum()) - hi))
    assert mine == [tuple(r) for r in ref], (mine, ref)
    out = dict(sf=sf, rows=[list(r) for r in ref], pim_selected=int(pim.sum()), final_selected=int(full.sum()), consts=c)
    json.dump(out, open(os.path.join(HERE, "results", f"ref_q12_sf{sf}.json"), "w"), indent=1)
    print(out)


if __name__ == "__main__":
    main()
