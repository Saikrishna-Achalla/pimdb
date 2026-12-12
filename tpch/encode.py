#!/usr/bin/env python3
"""Coded lineitem columns for the PIM tiles and the GPU-format baseline (notes/20 section 3, component C1).

Phase 1 encodes the measures group G1 only: extendedprice int32 (cents), shipdate int16 (days since 1992-01-01),
discount int8 (x100), quantity int8. Both sides (PIM tiles, GPU arrays) use these exact codes and widths.

    encode.py [sf=10]      -> cache/li_g1_sf<sf>.npz, results/ref_q6_sf<sf>.json (DuckDB reference)
"""
import json, os, sys, datetime
import duckdb, numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
PARQ = os.path.join(HERE, "..", "sirius", "test_datasets", "tpch_parquet_sf{sf}")
EPOCH = datetime.date(1992, 1, 1)


def day(s):
    return (datetime.date.fromisoformat(s) - EPOCH).days


def main():
    sf = int(sys.argv[1]) if len(sys.argv) > 1 else 10
    li = os.path.join(PARQ.format(sf=sf), "lineitem", "*.parquet")
    con = duckdb.connect()
    q = f"""select (l_extendedprice*100)::INTEGER p, (l_shipdate - DATE '1992-01-01')::SMALLINT s,
                   (l_discount*100)::TINYINT d, l_quantity::TINYINT q
            from read_parquet('{li}')"""          # file order = l_orderkey order (record i = row i)
    t = con.execute(q).fetchnumpy()
    cols = dict(price=t["p"].astype(np.int32), ship=t["s"].astype(np.int16), disc=t["d"].astype(np.int8),
                qty=t["q"].astype(np.int8))
    n = len(cols["price"])
    # round trip: codes reproduce the decimals exactly
    chk = con.execute(f"""select count(*) from read_parquet('{li}')
        where l_extendedprice*100 <> round(l_extendedprice*100) or l_discount*100 <> round(l_discount*100)
           or l_quantity <> round(l_quantity)""").fetchone()[0]
    assert chk == 0, chk
    np.savez(os.path.join(HERE, "cache", f"li_g1_sf{sf}.npz"), **cols)
    q6 = con.execute(f"""select sum(l_extendedprice * l_discount), count(*) from read_parquet('{li}')
        where l_shipdate >= DATE '1994-01-01' and l_shipdate < DATE '1995-01-01'
          and l_discount between 0.05 and 0.07 and l_quantity < 24""").fetchone()
    rev = int(round(q6[0] * 10000))                          # revenue in units of 1e-4 = sum(price_cents * disc_x100)
    m = ((cols["ship"] >= day("1994-01-01")) & (cols["ship"] < day("1995-01-01")) & (cols["disc"] >= 5)
         & (cols["disc"] <= 7) & (cols["qty"] < 24))
    rev_np = int((cols["price"][m].astype(np.int64) * cols["disc"][m].astype(np.int64)).sum())
    assert rev_np == rev and int(m.sum()) == q6[1], (rev_np, rev, int(m.sum()), q6[1])
    ref = dict(sf=sf, n=n, q6_revenue=str(q6[0]), q6_revenue_e4=rev, q6_rows=int(q6[1]),
               consts=dict(ship_lo=day("1994-01-01"), ship_hi=day("1995-01-01") - 1, disc_lo=5, disc_hi=7, qty_hi=23))
    json.dump(ref, open(os.path.join(HERE, "results", f"ref_q6_sf{sf}.json"), "w"), indent=1)
    print(ref)


if __name__ == "__main__":
    main()
