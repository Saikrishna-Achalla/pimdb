#!/usr/bin/env python3
"""Convert SSB SF10 .tbl files (standard dbgen keys) to Parquet for Sirius.

One file per table under ssb/full13/parquet_sf10/<table>/part.0.parquet, SNAPPY, ~1M-row row groups
(same layout as sirius/test_datasets/tpch_parquet_sf10). lineorder keeps its .tbl record order, which is the
record order of the bank bitmaps in ssb/pim/cache/sf10/bank_q<q>.bin.
"""
import os, time
import duckdb

ROOT = "/home/sai/cs254_project"
TBL = os.path.join(ROOT, "ssb", "data", "sf10")
OUT = os.path.join(ROOT, "ssb", "full13", "parquet_sf10")
RG = 1048576

SCHEMA = {
    "lineorder": [("lo_orderkey", "INTEGER"), ("lo_linenumber", "INTEGER"), ("lo_custkey", "INTEGER"),
                  ("lo_partkey", "INTEGER"), ("lo_suppkey", "INTEGER"), ("lo_orderdate", "INTEGER"),
                  ("lo_orderpriority", "VARCHAR"), ("lo_shippriority", "INTEGER"), ("lo_quantity", "INTEGER"),
                  ("lo_extendedprice", "INTEGER"), ("lo_ordtotalprice", "INTEGER"), ("lo_discount", "INTEGER"),
                  ("lo_revenue", "INTEGER"), ("lo_supplycost", "INTEGER"), ("lo_tax", "INTEGER"),
                  ("lo_commitdate", "INTEGER"), ("lo_shipmode", "VARCHAR")],
    "date": [("d_datekey", "INTEGER"), ("d_date", "VARCHAR"), ("d_dayofweek", "VARCHAR"), ("d_month", "VARCHAR"),
             ("d_year", "INTEGER"), ("d_yearmonthnum", "INTEGER"), ("d_yearmonth", "VARCHAR"),
             ("d_daynuminweek", "INTEGER"), ("d_daynuminmonth", "INTEGER"), ("d_daynuminyear", "INTEGER"),
             ("d_monthnuminyear", "INTEGER"), ("d_weeknuminyear", "INTEGER"), ("d_sellingseason", "VARCHAR"),
             ("d_lastdayinweekfl", "INTEGER"), ("d_lastdayinmonthfl", "INTEGER"), ("d_holidayfl", "INTEGER"),
             ("d_weekdayfl", "INTEGER")],
    "customer": [("c_custkey", "INTEGER"), ("c_name", "VARCHAR"), ("c_address", "VARCHAR"), ("c_city", "VARCHAR"),
                 ("c_nation", "VARCHAR"), ("c_region", "VARCHAR"), ("c_phone", "VARCHAR"), ("c_mktsegment", "VARCHAR")],
    "supplier": [("s_suppkey", "INTEGER"), ("s_name", "VARCHAR"), ("s_address", "VARCHAR"), ("s_city", "VARCHAR"),
                 ("s_nation", "VARCHAR"), ("s_region", "VARCHAR"), ("s_phone", "VARCHAR")],
    "part": [("p_partkey", "INTEGER"), ("p_name", "VARCHAR"), ("p_mfgr", "VARCHAR"), ("p_category", "VARCHAR"),
             ("p_brand1", "VARCHAR"), ("p_color", "VARCHAR"), ("p_type", "VARCHAR"), ("p_size", "INTEGER"),
             ("p_container", "VARCHAR")],
}


def main():
    con = duckdb.connect()
    con.execute("set threads=24")
    con.execute("set preserve_insertion_order=true")
    for t, cols in SCHEMA.items():
        dst = os.path.join(OUT, t, "part.0.parquet")
        if os.path.exists(dst):
            print(f"{t}: exists"); continue
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        t0 = time.time()
        colspec = "{" + ", ".join(f"'{n}': '{ty}'" for n, ty in cols) + ", '_end': 'VARCHAR'}"
        con.execute(f"""COPY (SELECT * EXCLUDE (_end) FROM read_csv('{TBL}/{t}.tbl', delim='|', header=false,
                        columns={colspec}, parallel=false))
                        TO '{dst}' (FORMAT PARQUET, COMPRESSION SNAPPY, ROW_GROUP_SIZE {RG})""")
        n = con.execute(f"select count(*) from '{dst}'").fetchone()[0]
        print(f"{t}: {n:,} rows in {time.time()-t0:.1f} s", flush=True)


if __name__ == "__main__":
    main()
