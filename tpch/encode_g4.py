#!/usr/bin/env python3
"""Denormalized part attributes in lineitem (group G4 of notes/20 section 4), phase 1: p_type only.

p_type is dictionary-coded in lexicographic order (so a prefix LIKE is one code range) and stored as int8 biased by
-128, because PCMP compares signed at the column width (notes/20 section 3; 150 codes > 127). Both sides use this.
Record i = row i of the lineitem parquet (l_orderkey order), as in encode.py. Also writes the Q14 DuckDB reference.

    encode_g4.py [sf=10]  -> cache/li_g4_sf<sf>.npz (ptype), results/dict_ptype.json, results/ref_q14_sf<sf>.json
"""
import json, os, sys
import duckdb, numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from encode import PARQ, day                                         # noqa: E402


def main():
    sf = int(sys.argv[1]) if len(sys.argv) > 1 else 10
    P = PARQ.format(sf=sf)
    li, pa = os.path.join(P, "lineitem", "*.parquet"), os.path.join(P, "part", "*.parquet")
    con = duckdb.connect()
    types = [r[0] for r in con.execute(f"select distinct p_type from read_parquet('{pa}') order by p_type").fetchall()]
    code = {t: i for i, t in enumerate(types)}
    con.execute("create table dict(t VARCHAR, c INTEGER)")
    con.executemany("insert into dict values (?, ?)", list(code.items()))
    # part is dense on p_partkey (1..P); code per part, then gather by l_partkey in record order
    pc = con.execute(f"""select p.p_partkey k, d.c from read_parquet('{pa}') p join dict d on p.p_type = d.t
                        order by k""").fetchnumpy()
    assert (pc["k"] == np.arange(1, len(pc["k"]) + 1)).all()
    pk = con.execute(f"select l_partkey from read_parquet('{li}')").fetchnumpy()["l_partkey"]
    ptype = (pc["c"][pk - 1] - 128).astype(np.int8)
    np.savez(os.path.join(HERE, "cache", f"li_g4_sf{sf}.npz"), ptype=ptype)
    promo = [i for t, i in code.items() if t.startswith("PROMO")]
    assert promo == list(range(min(promo), max(promo) + 1))           # lexicographic -> one range
    json.dump(dict(p_type=types, promo_lo=min(promo) - 128, promo_hi=max(promo) - 128, bias=-128),
              open(os.path.join(HERE, "results", "dict_ptype.json"), "w"), indent=0)
    # reference: DuckDB on the original normalized tables
    ref = con.execute(f"""select 100.00 * sum(case when p_type like 'PROMO%' then l_extendedprice * (1 - l_discount)
              else 0 end) / sum(l_extendedprice * (1 - l_discount)),
              sum(case when p_type like 'PROMO%' then l_extendedprice * (1 - l_discount) else 0 end),
              sum(l_extendedprice * (1 - l_discount)), count(*)
        from read_parquet('{li}'), read_parquet('{pa}') where l_partkey = p_partkey
          and l_shipdate >= date '1995-09-01' and l_shipdate < CAST('1995-10-01' AS date)""").fetchone()
    # same from the codes
    z = np.load(os.path.join(HERE, "cache", f"li_g1_sf{sf}.npz"))
    m = (z["ship"] >= day("1995-09-01")) & (z["ship"] <= day("1995-09-30"))
    rev = z["price"][m].astype(np.int64) * (100 - z["disc"][m].astype(np.int64))
    pm = (ptype[m] >= min(promo) - 128) & (ptype[m] <= max(promo) - 128)
    num, den = int(rev[pm].sum()), int(rev.sum())
    assert num == int(round(ref[1] * 10000)) and den == int(round(ref[2] * 10000)) and int(m.sum()) == ref[3]
    out = dict(sf=sf, q14=float(ref[0]), q14_str=str(ref[0]), promo_e4=num, total_e4=den, rows=int(ref[3]),
               consts=dict(ship_lo=day("1995-09-01"), ship_hi=day("1995-09-30"), promo_lo=min(promo) - 128,
                           promo_hi=max(promo) - 128))
    json.dump(out, open(os.path.join(HERE, "results", f"ref_q14_sf{sf}.json"), "w"), indent=1)
    print(out, "codes-based ratio", 100 * num / den)


if __name__ == "__main__":
    main()
