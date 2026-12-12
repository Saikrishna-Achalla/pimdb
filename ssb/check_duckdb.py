#!/usr/bin/env python3
"""Cross-check Crystal's SSB answers against DuckDB on the same SF1 .tbl files.

Crystal encodes strings as integers (convert.py), so group keys differ; the check compares the row count and the
sorted multiset of aggregate values of each query.

    /home/sai/aimdb/.venv/bin/python -I check_duckdb.py          (reads crystal/test/ssb/data/s1, crystal/results)
"""
import os, re, duckdb

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "crystal", "test", "ssb", "data", "s1")
LOGS = os.path.join(HERE, "crystal", "results")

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
Q = {
    11: "select sum(lo_extendedprice*lo_discount) from lineorder, date where lo_orderdate = d_datekey "
        "and d_year = 1993 and lo_discount between 1 and 3 and lo_quantity < 25",
    12: "select sum(lo_extendedprice*lo_discount) from lineorder, date where lo_orderdate = d_datekey "
        "and d_yearmonthnum = 199401 and lo_discount between 4 and 6 and lo_quantity between 26 and 35",
    13: "select sum(lo_extendedprice*lo_discount) from lineorder, date where lo_orderdate = d_datekey "
        "and d_weeknuminyear = 6 and d_year = 1994 and lo_discount between 5 and 7 and lo_quantity between 26 and 35",
    21: f"select sum(lo_revenue) {J} and p_category = 'MFGR#12' and s_region = 'AMERICA' group by d_year, p_brand1",
    22: f"select sum(lo_revenue) {J} and p_brand1 between 'MFGR#2221' and 'MFGR#2228' and s_region = 'ASIA' "
        "group by d_year, p_brand1",
    23: f"select sum(lo_revenue) {J} and p_brand1 = 'MFGR#2239' and s_region = 'EUROPE' group by d_year, p_brand1",
    31: f"select sum(lo_revenue) {J} and c_region = 'ASIA' and s_region = 'ASIA' and d_year between 1992 and 1997 "
        "group by c_nation, s_nation, d_year",
    32: f"select sum(lo_revenue) {J} and c_nation = 'UNITED STATES' and s_nation = 'UNITED STATES' "
        "and d_year between 1992 and 1997 group by c_city, s_city, d_year",
    33: f"select sum(lo_revenue) {J} and c_city in ('UNITED KI1', 'UNITED KI5') and s_city in ('UNITED KI1', "
        "'UNITED KI5') and d_year between 1992 and 1997 group by c_city, s_city, d_year",
    34: f"select sum(lo_revenue) {J} and c_city in ('UNITED KI1', 'UNITED KI5') and s_city in ('UNITED KI1', "
        "'UNITED KI5') and d_yearmonth = 'Dec1997' group by c_city, s_city, d_year",
    41: f"select sum(lo_revenue - lo_supplycost) {J} and c_region = 'AMERICA' and s_region = 'AMERICA' "
        "and p_mfgr in ('MFGR#1', 'MFGR#2') group by d_year, c_nation",
    42: f"select sum(lo_revenue - lo_supplycost) {J} and c_region = 'AMERICA' and s_region = 'AMERICA' "
        "and d_year in (1997, 1998) and p_mfgr in ('MFGR#1', 'MFGR#2') group by d_year, s_nation, p_category",
    43: f"select sum(lo_revenue - lo_supplycost) {J} and c_region = 'AMERICA' and s_nation = 'UNITED STATES' "
        "and d_year in (1997, 1998) and p_category = 'MFGR#14' group by d_year, s_city, p_brand1",
}


def crystal_values(q):
    """Aggregates of the first trial in crystal/results/q<q>.log (last integer of each result row)."""
    vals = []
    for line in open(os.path.join(LOGS, f"q{q}.log")):
        line = line.strip()
        m = re.match(r"Revenue: (-?\d+)", line)
        if m:
            return [int(m.group(1))]
        if line.startswith("Res Count") or line.startswith("Time Taken"):
            return vals
        if re.fullmatch(r"-?\d+( -?\d+)+", line):
            vals.append(int(line.split()[-1]))
    return vals


def main():
    con = duckdb.connect()
    for t, cols in COLS.items():
        names = cols.split() + ["_end"]
        con.execute(f"create table {t} as select * exclude (_end) from read_csv('{DATA}/{t}.tbl', delim='|', "
                    f"header=false, names={names}, auto_detect=true)")
    ok = 0
    for q, sql in Q.items():
        ref = sorted(int(r[0]) for r in con.execute(sql).fetchall() if r[0] is not None)
        got = sorted(crystal_values(q))
        same = ref == got
        ok += same
        print(f"q{q}: duckdb rows {len(ref):4d} sum {sum(ref):>16d} | crystal rows {len(got):4d} sum {sum(got):>16d}"
              f"  {'MATCH' if same else 'DIFF'}")
    print(f"{ok}/13 match")


if __name__ == "__main__":
    main()
