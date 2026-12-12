#!/usr/bin/env python3
"""Phase 2: Build schema-driven SSB SF10 layout (no copied dimension columns).

- Renumbers customer PK by (c_region, c_nation, c_city, c_custkey)
- Renumbers supplier PK by (s_region, s_nation, s_city, s_suppkey)
- Renumbers part PK by (p_mfgr, p_category, p_brand1, p_partkey)
  (Hierarchical surrogate keys: Karayannidis et al., VLDB 2002; Abadi et al., SIGMOD 2008)
- Encodes lo_orderdate as int16 days-since-1992-01-01; dynamically checks every date
  predicate against date.tbl for contiguity (never assumed).
- Encodes dimension string columns with forward-sorted dictionary codes (Rule 1).
- Packs lineorder into 64-word DRAM tiles via common.pim_compiler.pack_schema().
- Writes DuckDB reference answers for all 13 SSB queries on SF10.

Outputs:
  ssb/pim/cache/sf10/{lo,cust,supp,part,date}.npz + flat .bin files for GPU bench
  ssb/pim/results/layout_sf10.json
  ssb/pim/results/ref_duckdb_sf10.json
"""
import datetime as dt
import json
import os
import sys
import time

import duckdb
import numpy as np

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)

from common import pim_compiler as pc  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, "ssb", "data", "sf10")
CACHE = os.path.join(HERE, "cache", "sf10")
RES = os.path.join(HERE, "results")

EPOCH = dt.date(1991, 12, 31)

# Schema-only lineorder definition (SSB DDL order grouped by SQL type family, no query knowledge)
LO_SCHEMA = [
    ("orderkey", 32, "key"),
    ("custkey", 32, "key"),
    ("partkey", 32, "key"),
    ("suppkey", 32, "key"),
    ("linenumber", 8, "int"),
    ("shippriority", 8, "int"),
    ("quantity", 8, "int"),
    ("orderdate", 16, "date"),
    ("commitdate", 16, "date"),
    ("extendedprice", 32, "dec"),
    ("ordtotalprice", 32, "dec"),
    ("discount", 8, "dec"),
    ("revenue", 32, "dec"),
    ("supplycost", 32, "dec"),
    ("tax", 8, "dec"),
    ("orderpriority", 8, "char"),
    ("shipmode", 8, "char"),
]

COLS = {
    "lineorder": "lo_orderkey lo_linenumber lo_custkey lo_partkey lo_suppkey lo_orderdate lo_orderpriority "
                 "lo_shippriority lo_quantity lo_extendedprice lo_ordtotalprice lo_discount lo_revenue lo_supplycost "
                 "lo_tax lo_commitdate lo_shipmode",
    "date": "d_datekey d_date d_dayofweek d_month d_year d_yearmonthnum d_yearmonth d_daynuminweek d_daynuminmonth "
            "d_daynuminyear d_monthnuminyear d_weeknuminyear d_sellingseason d_lastdayinweekfl d_lastdayinmonthfl "
            "d_holidayfl d_weekdayfl",
    "customer": "c_custkey c_name c_address c_city c_nation c_region c_phone c_mktsegment",
    "supplier": "s_suppkey s_name s_address s_city s_nation s_region s_phone",
    "part": "p_partkey p_name p_mfgr p_category p_brand1 p_color p_type p_size p_container",
}

J = "from lineorder, date, customer, supplier, part where lo_orderdate = d_datekey and lo_custkey = c_custkey " \
    "and lo_suppkey = s_suppkey and lo_partkey = p_partkey"

SSB_SQL = {
    11: "select sum(lo_extendedprice::bigint * lo_discount) as rev from lineorder, date where lo_orderdate = d_datekey "
        "and d_year = 1993 and lo_discount between 1 and 3 and lo_quantity < 25",
    12: "select sum(lo_extendedprice::bigint * lo_discount) as rev from lineorder, date where lo_orderdate = d_datekey "
        "and d_yearmonthnum = 199401 and lo_discount between 4 and 6 and lo_quantity between 26 and 35",
    13: "select sum(lo_extendedprice::bigint * lo_discount) as rev from lineorder, date where lo_orderdate = d_datekey "
        "and d_weeknuminyear = 6 and d_year = 1994 and lo_discount between 5 and 7 and lo_quantity between 26 and 35",
    21: f"select d_year, p_brand1, sum(lo_revenue::bigint) as rev {J} and p_category = 'MFGR#12' and s_region = 'AMERICA' "
        "group by d_year, p_brand1 order by d_year, p_brand1",
    22: f"select d_year, p_brand1, sum(lo_revenue::bigint) as rev {J} and p_brand1 between 'MFGR#2221' and 'MFGR#2228' "
        "and s_region = 'ASIA' group by d_year, p_brand1 order by d_year, p_brand1",
    23: f"select d_year, p_brand1, sum(lo_revenue::bigint) as rev {J} and p_brand1 = 'MFGR#2239' and s_region = 'EUROPE' "
        "group by d_year, p_brand1 order by d_year, p_brand1",
    31: f"select c_nation, s_nation, d_year, sum(lo_revenue::bigint) as rev {J} and c_region = 'ASIA' and s_region = 'ASIA' "
        "and d_year between 1992 and 1997 group by c_nation, s_nation, d_year order by d_year asc, rev desc, c_nation, s_nation",
    32: f"select c_city, s_city, d_year, sum(lo_revenue::bigint) as rev {J} and c_nation = 'UNITED STATES' "
        "and s_nation = 'UNITED STATES' and d_year between 1992 and 1997 group by c_city, s_city, d_year order by d_year asc, rev desc, c_city, s_city",
    33: f"select c_city, s_city, d_year, sum(lo_revenue::bigint) as rev {J} and c_city in ('UNITED KI1', 'UNITED KI5') "
        "and s_city in ('UNITED KI1', 'UNITED KI5') and d_year between 1992 and 1997 group by c_city, s_city, d_year order by d_year asc, rev desc, c_city, s_city",
    34: f"select c_city, s_city, d_year, sum(lo_revenue::bigint) as rev {J} and c_city in ('UNITED KI1', 'UNITED KI5') "
        "and s_city in ('UNITED KI1', 'UNITED KI5') and d_yearmonth = 'Dec1997' group by c_city, s_city, d_year order by d_year asc, rev desc, c_city, s_city",
    41: f"select d_year, c_nation, sum(lo_revenue::bigint - lo_supplycost::bigint) as profit {J} and c_region = 'AMERICA' "
        "and s_region = 'AMERICA' and p_mfgr in ('MFGR#1', 'MFGR#2') group by d_year, c_nation order by d_year, c_nation",
    42: f"select d_year, s_nation, p_category, sum(lo_revenue::bigint - lo_supplycost::bigint) as profit {J} and c_region = 'AMERICA' "
        "and s_region = 'AMERICA' and d_year in (1997, 1998) and p_mfgr in ('MFGR#1', 'MFGR#2') group by d_year, s_nation, p_category order by d_year, s_nation, p_category",
    43: f"select d_year, s_city, p_brand1, sum(lo_revenue::bigint - lo_supplycost::bigint) as profit {J} and c_region = 'AMERICA' "
        "and s_nation = 'UNITED STATES' and d_year in (1997, 1998) and p_category = 'MFGR#14' group by d_year, s_city, p_brand1 order by d_year, s_city, p_brand1",
}


def duck_ssb():
    con = duckdb.connect()
    con.execute("set threads=24")
    for t, cols in COLS.items():
        names = cols.split() + ["_end"]
        con.execute(
            f"create view {t} as select * exclude (_end) from read_csv('{DATA}/{t}.tbl', delim='|', "
            f"header=false, names={names}, auto_detect=true)"
        )
    return con


def yyyymmdd_to_days(arr: np.ndarray) -> np.ndarray:
    """Convert YYYYMMDD int array to int16 days since 1992-01-01."""
    uniq, inv = np.unique(arr, return_inverse=True)
    days = np.array([(dt.date(int(u) // 10000, (int(u) // 100) % 100, int(u) % 100) - EPOCH).days for u in uniq],
                    dtype=np.int16)
    return days[inv]


def date_range_check(con, where_sql: str, d_days_of_key: dict) -> dict:
    """Dynamically resolve a date predicate against date.tbl and check contiguity."""
    rows = con.execute(f"select d_datekey from date where {where_sql} order by d_datekey").fetchnumpy()["d_datekey"]
    ds = np.sort(np.array([d_days_of_key[int(k)] for k in rows], dtype=np.int32))
    assert len(ds) > 0, f"empty date predicate: {where_sql}"
    contiguous = bool(len(ds) == (int(ds[-1]) - int(ds[0]) + 1))
    # Build merged inclusive ranges
    ranges = []
    a = b = int(ds[0])
    for v in ds[1:]:
        v = int(v)
        if v == b + 1:
            b = v
        else:
            ranges.append([a, b])
            a = b = v
    ranges.append([a, b])
    return dict(where=where_sql, n_days=int(len(ds)), contiguous=contiguous, ranges=ranges,
                lo=int(ds[0]), hi=int(ds[-1]))


def main():
    t0 = time.time()
    os.makedirs(CACHE, exist_ok=True)
    os.makedirs(RES, exist_ok=True)
    con = duck_ssb()

    out = dict(scale=10)
    storage = dict(raw={}, code={}, dict_vocab={})

    def track_str(table_col, arr_obj, codes, vocab):
        n = len(arr_obj)
        storage["raw"][table_col] = 4 * (n + 1) + int(sum(len(s) for s in arr_obj))
        storage["code"][table_col] = int(codes.nbytes)
        storage["dict_vocab"][table_col] = 4 * (len(vocab) + 1) + int(sum(len(s) for s in vocab))

    # ---- 1. Date dimension
    d = con.execute("select d_datekey, d_year, d_yearmonthnum, d_yearmonth, d_weeknuminyear from date order by d_datekey").fetchnumpy()
    d_key = d["d_datekey"].astype(np.int32)
    d_days = yyyymmdd_to_days(d_key)
    d_year = d["d_year"].astype(np.int16)
    assert np.array_equal(d_days, np.arange(len(d_days), dtype=np.int16)), "date table not dense daily from 1991-12-31!"
    d_days_of_key = {int(k): int(dy) for k, dy in zip(d_key, d_days)}
    # Verify all date predicates used in SSB dynamically
    date_preds = {
        "y1993": date_range_check(con, "d_year = 1993", d_days_of_key),
        "ym199401": date_range_check(con, "d_yearmonthnum = 199401", d_days_of_key),
        "w6_1994": date_range_check(con, "d_year = 1994 and d_weeknuminyear = 6", d_days_of_key),
        "y1992_1997": date_range_check(con, "d_year between 1992 and 1997", d_days_of_key),
        "dec1997": date_range_check(con, "d_yearmonth = 'Dec1997'", d_days_of_key),
        "y1997_1998": date_range_check(con, "d_year in (1997, 1998)", d_days_of_key),
    }
    for k, v in date_preds.items():
        assert v["contiguous"], f"date predicate {k} not contiguous: {v}"
    out["date_preds"] = date_preds
    # Day -> year_idx (0..7 for 1991..1998)
    year_of_day = (d_year - 1991).astype(np.int8)
    year_of_day.tofile(os.path.join(CACHE, "d_year_idx.bin"))

    # ---- 2. Customer: renumber by (c_region, c_nation, c_city, c_custkey)
    cu = con.execute("select c_custkey, c_region, c_nation, c_city from customer").fetchnumpy()
    c_reg_s = cu["c_region"].astype(object)
    c_nat_s = cu["c_nation"].astype(object)
    c_cit_s = cu["c_city"].astype(object)
    c_new, c_old, c_rng = pc.renumber_hierarchy(
        cu["c_custkey"], dict(region=c_reg_s, nation=c_nat_s, city=c_cit_s), ["region", "nation", "city"]
    )
    c_perm = np.argsort(c_new[cu["c_custkey"].astype(np.int64)])
    c_reg_c, c_reg_v, _, _ = pc.encode_dict(c_reg_s[c_perm])
    c_nat_c, c_nat_v, _, _ = pc.encode_dict(c_nat_s[c_perm])
    c_cit_c, c_cit_v, _, _ = pc.encode_dict(c_cit_s[c_perm])
    track_str("customer.c_region", c_reg_s, c_reg_c, c_reg_v)
    track_str("customer.c_nation", c_nat_s, c_nat_c, c_nat_v)
    track_str("customer.c_city", c_cit_s, c_cit_c, c_cit_v)
    np.savez(os.path.join(CACHE, "cust.npz"), old=c_old, new_of_old=c_new,
             region=c_reg_c, nation=c_nat_c, city=c_cit_c)
    c_nat_c.astype(np.int16).tofile(os.path.join(CACHE, "c_nation.bin"))
    c_cit_c.astype(np.int16).tofile(os.path.join(CACHE, "c_city.bin"))
    out["customer_ranges"] = c_rng
    out["vocabs"] = dict(c_region=c_reg_v, c_nation=c_nat_v, c_city=c_cit_v)

    # ---- 3. Supplier: renumber by (s_region, s_nation, s_city, s_suppkey)
    su = con.execute("select s_suppkey, s_region, s_nation, s_city from supplier").fetchnumpy()
    s_reg_s = su["s_region"].astype(object)
    s_nat_s = su["s_nation"].astype(object)
    s_cit_s = su["s_city"].astype(object)
    s_new, s_old, s_rng = pc.renumber_hierarchy(
        su["s_suppkey"], dict(region=s_reg_s, nation=s_nat_s, city=s_cit_s), ["region", "nation", "city"]
    )
    s_perm = np.argsort(s_new[su["s_suppkey"].astype(np.int64)])
    s_reg_c, s_reg_v, _, _ = pc.encode_dict(s_reg_s[s_perm])
    s_nat_c, s_nat_v, _, _ = pc.encode_dict(s_nat_s[s_perm])
    s_cit_c, s_cit_v, _, _ = pc.encode_dict(s_cit_s[s_perm])
    track_str("supplier.s_region", s_reg_s, s_reg_c, s_reg_v)
    track_str("supplier.s_nation", s_nat_s, s_nat_c, s_nat_v)
    track_str("supplier.s_city", s_cit_s, s_cit_c, s_cit_v)
    np.savez(os.path.join(CACHE, "supp.npz"), old=s_old, new_of_old=s_new,
             region=s_reg_c, nation=s_nat_c, city=s_cit_c)
    s_nat_c.astype(np.int16).tofile(os.path.join(CACHE, "s_nation.bin"))
    s_cit_c.astype(np.int16).tofile(os.path.join(CACHE, "s_city.bin"))
    out["supplier_ranges"] = s_rng
    out["vocabs"].update(s_region=s_reg_v, s_nation=s_nat_v, s_city=s_cit_v)

    # ---- 4. Part: renumber by (p_mfgr, p_category, p_brand1, p_partkey)
    pa = con.execute("select p_partkey, p_mfgr, p_category, p_brand1 from part").fetchnumpy()
    p_mfg_s = pa["p_mfgr"].astype(object)
    p_cat_s = pa["p_category"].astype(object)
    p_br_s = pa["p_brand1"].astype(object)
    p_new, p_old, p_rng = pc.renumber_hierarchy(
        pa["p_partkey"], dict(mfgr=p_mfg_s, category=p_cat_s, brand1=p_br_s), ["mfgr", "category", "brand1"]
    )
    p_perm = np.argsort(p_new[pa["p_partkey"].astype(np.int64)])
    p_mfg_c, p_mfg_v, _, _ = pc.encode_dict(p_mfg_s[p_perm])
    p_cat_c, p_cat_v, _, _ = pc.encode_dict(p_cat_s[p_perm])
    p_br_c, p_br_v, _, _ = pc.encode_dict(p_br_s[p_perm])
    track_str("part.p_mfgr", p_mfg_s, p_mfg_c, p_mfg_v)
    track_str("part.p_category", p_cat_s, p_cat_c, p_cat_v)
    track_str("part.p_brand1", p_br_s, p_br_c, p_br_v)
    np.savez(os.path.join(CACHE, "part.npz"), old=p_old, new_of_old=p_new,
             mfgr=p_mfg_c, category=p_cat_c, brand1=p_br_c)
    p_cat_c.astype(np.int16).tofile(os.path.join(CACHE, "p_category.bin"))
    p_br_c.astype(np.int16).tofile(os.path.join(CACHE, "p_brand1.bin"))
    out["part_ranges"] = p_rng
    out["vocabs"].update(p_mfgr=p_mfg_v, p_category=p_cat_v, p_brand1=p_br_v)
    print(f"dimensions done in {time.time() - t0:.1f}s (C={len(c_old)} S={len(s_old)} P={len(p_old)})", flush=True)

    # ---- 5. Lineorder (keep original dbgen order = lo_orderkey, lo_linenumber; renumber FKs)
    lo = con.execute("""
        select lo_orderkey, lo_linenumber, lo_custkey, lo_partkey, lo_suppkey,
               lo_orderdate, lo_quantity, lo_extendedprice, lo_discount, lo_revenue, lo_supplycost
        from lineorder
    """).fetchnumpy()
    N = len(lo["lo_orderkey"])
    ok = lo["lo_orderkey"].astype(np.int32)
    ln = lo["lo_linenumber"].astype(np.int8)
    ck = c_new[lo["lo_custkey"].astype(np.int64)]
    pk = p_new[lo["lo_partkey"].astype(np.int64)]
    sk = s_new[lo["lo_suppkey"].astype(np.int64)]
    od = yyyymmdd_to_days(lo["lo_orderdate"].astype(np.int32))
    qty = lo["lo_quantity"].astype(np.int8)
    ep = lo["lo_extendedprice"].astype(np.int32)
    disc = lo["lo_discount"].astype(np.int8)
    rev = lo["lo_revenue"].astype(np.int32)
    sc = lo["lo_supplycost"].astype(np.int32)
    assert (ck >= 0).all() and (pk >= 0).all() and (sk >= 0).all()

    np.savez(os.path.join(CACHE, "lo.npz"),
             orderkey=ok, linenumber=ln, custkey=ck, partkey=pk, suppkey=sk,
             orderdate=od, quantity=qty, extendedprice=ep, discount=disc, revenue=rev, supplycost=sc)
    # Flat binary files for CUDA GPU benchmark (same renumbered/encoded layout!)
    ck.tofile(os.path.join(CACHE, "lo_custkey.bin"))
    pk.tofile(os.path.join(CACHE, "lo_partkey.bin"))
    sk.tofile(os.path.join(CACHE, "lo_suppkey.bin"))
    od.tofile(os.path.join(CACHE, "lo_orderdate.bin"))
    qty.tofile(os.path.join(CACHE, "lo_quantity.bin"))
    ep.tofile(os.path.join(CACHE, "lo_extendedprice.bin"))
    disc.tofile(os.path.join(CACHE, "lo_discount.bin"))
    rev.tofile(os.path.join(CACHE, "lo_revenue.bin"))
    sc.tofile(os.path.join(CACHE, "lo_supplycost.bin"))
    print(f"lineorder {N} rows encoded in {time.time() - t0:.1f}s", flush=True)

    # Also measure raw string sizes of lo_orderpriority and lo_shipmode
    lostr = con.execute("select lo_orderpriority, lo_shipmode from lineorder").fetchnumpy()
    for col in ("lo_orderpriority", "lo_shipmode"):
        arr = lostr[col].astype(object)
        codes, vocab, _, _ = pc.encode_dict(arr)
        track_str(f"lineorder.{col}", arr, codes, vocab)

    tiles, ntiles = pc.pack_schema(LO_SCHEMA)
    out["n"] = dict(lineorder=int(N), customer=int(len(c_old)), supplier=int(len(s_old)),
                    part=int(len(p_old)), date=int(len(d_key)))
    out["tiles"] = {k: list(v) for k, v in tiles.items()}
    out["ntiles"] = ntiles
    out["storage_bytes"] = storage

    with open(os.path.join(RES, "layout_sf10.json"), "w") as f:
        json.dump(out, f, indent=1)

    # ---- 6. DuckDB reference answers for all 13 SSB SF10 queries
    refs = {}
    for q, sql in SSB_SQL.items():
        rows = con.execute(sql).fetchall()
        # Store exact rows (and sorted multiset of aggregate values for quick checking)
        refs[str(q)] = dict(
            nrows=len(rows),
            sum_agg=int(sum(r[-1] for r in rows if r[-1] is not None)),
            rows=[[int(x) if isinstance(x, (int, np.integer)) else str(x) for x in r] for r in rows],
        )
        print(f"  DuckDB ref Q{q}: {len(rows)} rows, sum={refs[str(q)]['sum_agg']}", flush=True)
    with open(os.path.join(RES, "ref_duckdb_sf10.json"), "w") as f:
        json.dump(refs, f, indent=1)
    print(f"build_layout done in {time.time() - t0:.1f}s", flush=True)


if __name__ == "__main__":
    main()
