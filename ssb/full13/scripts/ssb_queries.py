"""The 13 standard SSB queries (O'Neil et al.), the columns Sirius pins for each, and the remainder each query
leaves for the GPU after the banks have applied all of its filters.

The bank bitmaps (ssb/pim/cache/sf10/bank_q<q>.bin) mark every lineorder record that passes ALL of the query's
predicates, including the dimension predicates (via hierarchical surrogate keys). The remainder therefore only joins
the dimension tables that supply GROUP BY attributes, and has no WHERE predicates of its own.
"""

J2 = "lo_orderdate = d_datekey and lo_partkey = p_partkey and lo_suppkey = s_suppkey"
J3 = "lo_custkey = c_custkey and lo_suppkey = s_suppkey and lo_orderdate = d_datekey"
J4 = "lo_custkey = c_custkey and lo_suppkey = s_suppkey and lo_partkey = p_partkey and lo_orderdate = d_datekey"

Q = {
    11: """select sum(lo_extendedprice * lo_discount) as revenue
from lineorder, date
where lo_orderdate = d_datekey and d_year = 1993 and lo_discount between 1 and 3 and lo_quantity < 25""",
    12: """select sum(lo_extendedprice * lo_discount) as revenue
from lineorder, date
where lo_orderdate = d_datekey and d_yearmonthnum = 199401 and lo_discount between 4 and 6
  and lo_quantity between 26 and 35""",
    13: """select sum(lo_extendedprice * lo_discount) as revenue
from lineorder, date
where lo_orderdate = d_datekey and d_weeknuminyear = 6 and d_year = 1994 and lo_discount between 5 and 7
  and lo_quantity between 26 and 35""",
    21: f"""select sum(lo_revenue) as revenue, d_year, p_brand1
from lineorder, date, part, supplier
where {J2} and p_category = 'MFGR#12' and s_region = 'AMERICA'
group by d_year, p_brand1 order by d_year, p_brand1""",
    22: f"""select sum(lo_revenue) as revenue, d_year, p_brand1
from lineorder, date, part, supplier
where {J2} and p_brand1 between 'MFGR#2221' and 'MFGR#2228' and s_region = 'ASIA'
group by d_year, p_brand1 order by d_year, p_brand1""",
    23: f"""select sum(lo_revenue) as revenue, d_year, p_brand1
from lineorder, date, part, supplier
where {J2} and p_brand1 = 'MFGR#2239' and s_region = 'EUROPE'
group by d_year, p_brand1 order by d_year, p_brand1""",
    31: f"""select c_nation, s_nation, d_year, sum(lo_revenue) as revenue
from customer, lineorder, supplier, date
where {J3} and c_region = 'ASIA' and s_region = 'ASIA' and d_year >= 1992 and d_year <= 1997
group by c_nation, s_nation, d_year order by d_year asc, revenue desc""",
    32: f"""select c_city, s_city, d_year, sum(lo_revenue) as revenue
from customer, lineorder, supplier, date
where {J3} and c_nation = 'UNITED STATES' and s_nation = 'UNITED STATES' and d_year >= 1992 and d_year <= 1997
group by c_city, s_city, d_year order by d_year asc, revenue desc""",
    33: f"""select c_city, s_city, d_year, sum(lo_revenue) as revenue
from customer, lineorder, supplier, date
where {J3} and (c_city = 'UNITED KI1' or c_city = 'UNITED KI5') and (s_city = 'UNITED KI1' or s_city = 'UNITED KI5')
  and d_year >= 1992 and d_year <= 1997
group by c_city, s_city, d_year order by d_year asc, revenue desc""",
    34: f"""select c_city, s_city, d_year, sum(lo_revenue) as revenue
from customer, lineorder, supplier, date
where {J3} and (c_city = 'UNITED KI1' or c_city = 'UNITED KI5') and (s_city = 'UNITED KI1' or s_city = 'UNITED KI5')
  and d_yearmonth = 'Dec1997'
group by c_city, s_city, d_year order by d_year asc, revenue desc""",
    41: f"""select d_year, c_nation, sum(lo_revenue - lo_supplycost) as profit
from date, customer, supplier, part, lineorder
where {J4} and c_region = 'AMERICA' and s_region = 'AMERICA' and (p_mfgr = 'MFGR#1' or p_mfgr = 'MFGR#2')
group by d_year, c_nation order by d_year, c_nation""",
    42: f"""select d_year, s_nation, p_category, sum(lo_revenue - lo_supplycost) as profit
from date, customer, supplier, part, lineorder
where {J4} and c_region = 'AMERICA' and s_region = 'AMERICA' and (d_year = 1997 or d_year = 1998)
  and (p_mfgr = 'MFGR#1' or p_mfgr = 'MFGR#2')
group by d_year, s_nation, p_category order by d_year, s_nation, p_category""",
    43: f"""select d_year, s_city, p_brand1, sum(lo_revenue - lo_supplycost) as profit
from date, customer, supplier, part, lineorder
where {J4} and c_region = 'AMERICA' and s_nation = 'UNITED STATES' and (d_year = 1997 or d_year = 1998)
  and p_category = 'MFGR#14'
group by d_year, s_city, p_brand1 order by d_year, s_city, p_brand1""",
}

# Columns of each table that Sirius pins on the GPU for the full query.
PIN = {
    11: {"lineorder": ["lo_orderdate", "lo_discount", "lo_quantity", "lo_extendedprice"], "date": ["d_datekey", "d_year"]},
    12: {"lineorder": ["lo_orderdate", "lo_discount", "lo_quantity", "lo_extendedprice"], "date": ["d_datekey", "d_yearmonthnum"]},
    13: {"lineorder": ["lo_orderdate", "lo_discount", "lo_quantity", "lo_extendedprice"],
         "date": ["d_datekey", "d_year", "d_weeknuminyear"]},
}
for q in (21, 22, 23):
    PIN[q] = {"lineorder": ["lo_orderdate", "lo_partkey", "lo_suppkey", "lo_revenue"], "date": ["d_datekey", "d_year"],
              "part": ["p_partkey", "p_brand1", "p_category"], "supplier": ["s_suppkey", "s_region"]}
PIN[31] = {"lineorder": ["lo_custkey", "lo_suppkey", "lo_orderdate", "lo_revenue"], "date": ["d_datekey", "d_year"],
           "customer": ["c_custkey", "c_nation", "c_region"], "supplier": ["s_suppkey", "s_nation", "s_region"]}
for q in (32, 33):
    PIN[q] = {"lineorder": ["lo_custkey", "lo_suppkey", "lo_orderdate", "lo_revenue"], "date": ["d_datekey", "d_year"],
              "customer": ["c_custkey", "c_city", "c_nation"], "supplier": ["s_suppkey", "s_city", "s_nation"]}
PIN[34] = {"lineorder": ["lo_custkey", "lo_suppkey", "lo_orderdate", "lo_revenue"],
           "date": ["d_datekey", "d_year", "d_yearmonth"],
           "customer": ["c_custkey", "c_city"], "supplier": ["s_suppkey", "s_city"]}
for q in (41, 42, 43):
    PIN[q] = {"lineorder": ["lo_custkey", "lo_suppkey", "lo_partkey", "lo_orderdate", "lo_revenue", "lo_supplycost"],
              "date": ["d_datekey", "d_year"], "customer": ["c_custkey", "c_nation", "c_region"],
              "supplier": ["s_suppkey", "s_nation", "s_region", "s_city"],
              "part": ["p_partkey", "p_mfgr", "p_category", "p_brand1"]}

# Remainder after the bank scan: survivor lineorder columns, dimension columns still needed, and the SQL.
REM = {}
for q in (11, 12, 13):
    REM[q] = dict(lo=["lo_extendedprice", "lo_discount"], dims={},
                  sql="select sum(lo_extendedprice * lo_discount) as revenue from r_lineorder")
for q in (21, 22, 23):
    REM[q] = dict(lo=["lo_orderdate", "lo_partkey", "lo_revenue"],
                  dims={"date": ["d_datekey", "d_year"], "part": ["p_partkey", "p_brand1"]},
                  sql="""select sum(lo_revenue) as revenue, d_year, p_brand1
from r_lineorder, date, part
where lo_orderdate = d_datekey and lo_partkey = p_partkey
group by d_year, p_brand1 order by d_year, p_brand1""")
REM[31] = dict(lo=["lo_custkey", "lo_suppkey", "lo_orderdate", "lo_revenue"],
               dims={"date": ["d_datekey", "d_year"], "customer": ["c_custkey", "c_nation"],
                     "supplier": ["s_suppkey", "s_nation"]},
               sql=f"""select c_nation, s_nation, d_year, sum(lo_revenue) as revenue
from customer, r_lineorder, supplier, date
where {J3}
group by c_nation, s_nation, d_year order by d_year asc, revenue desc""")
for q in (32, 33, 34):
    REM[q] = dict(lo=["lo_custkey", "lo_suppkey", "lo_orderdate", "lo_revenue"],
                  dims={"date": ["d_datekey", "d_year"], "customer": ["c_custkey", "c_city"],
                        "supplier": ["s_suppkey", "s_city"]},
                  sql=f"""select c_city, s_city, d_year, sum(lo_revenue) as revenue
from customer, r_lineorder, supplier, date
where {J3}
group by c_city, s_city, d_year order by d_year asc, revenue desc""")
REM[41] = dict(lo=["lo_custkey", "lo_orderdate", "lo_revenue", "lo_supplycost"],
               dims={"date": ["d_datekey", "d_year"], "customer": ["c_custkey", "c_nation"]},
               sql="""select d_year, c_nation, sum(lo_revenue - lo_supplycost) as profit
from date, customer, r_lineorder
where lo_custkey = c_custkey and lo_orderdate = d_datekey
group by d_year, c_nation order by d_year, c_nation""")
REM[42] = dict(lo=["lo_suppkey", "lo_partkey", "lo_orderdate", "lo_revenue", "lo_supplycost"],
               dims={"date": ["d_datekey", "d_year"], "supplier": ["s_suppkey", "s_nation"],
                     "part": ["p_partkey", "p_category"]},
               sql="""select d_year, s_nation, p_category, sum(lo_revenue - lo_supplycost) as profit
from date, supplier, part, r_lineorder
where lo_suppkey = s_suppkey and lo_partkey = p_partkey and lo_orderdate = d_datekey
group by d_year, s_nation, p_category order by d_year, s_nation, p_category""")
REM[43] = dict(lo=["lo_suppkey", "lo_partkey", "lo_orderdate", "lo_revenue", "lo_supplycost"],
               dims={"date": ["d_datekey", "d_year"], "supplier": ["s_suppkey", "s_city"],
                     "part": ["p_partkey", "p_brand1"]},
               sql="""select d_year, s_city, p_brand1, sum(lo_revenue - lo_supplycost) as profit
from date, supplier, part, r_lineorder
where lo_suppkey = s_suppkey and lo_partkey = p_partkey and lo_orderdate = d_datekey
group by d_year, s_city, p_brand1 order by d_year, s_city, p_brand1""")

QUERIES = sorted(Q)
