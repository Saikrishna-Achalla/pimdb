#!/usr/bin/env python3
"""Sirius + PIM with plan-level look-ahead (tpch/lookahead.py): the bank produced one bitmap per plan predicate; Sirius
gets lineitem's payload columns plus one TINYINT flag per bitmap (1 B per row against the PIM's 1 bit, the same
overcharge as make_bb_sql.py) and combines the flags. No dimension table, no join, no string column.

  larem  Q14: sum(price * (1 - disc)) over a = 1, the promo part where p = 1 (CASE)
  laremx Q14 only: the same with the CASE written as a product with the flag, sum(price * (1 - disc) * p)
         Q12: sel = 1 and commit < receipt and ship < commit (column vs column stays on the GPU), grouped by m;
              high / low counts from h. Output m = 1 / 0 is the shipmode code MAIL / SHIP (a 2-row dictionary decode)
         Q19: c = 1 and (g1 = 1 or g2 = 1 or g3 = 1), sum of revenue
Each case is checked in DuckDB (CPU) against the original query on the original tables before the SQL is written.
    make_la_sql.py <out_dir> <q> [sf=10] [iters=15]
"""
import os, sys
import duckdb

HERE = os.path.dirname(os.path.abspath(__file__))
out, q = sys.argv[1], int(sys.argv[2])
sf = int(sys.argv[3]) if len(sys.argv) > 3 else 10
iters = int(sys.argv[4]) if len(sys.argv) > 4 else 15
T = os.path.abspath(os.path.join(HERE, ".."))
PQ = os.path.abspath(os.path.join(T, "..", "sirius", "test_datasets", f"tpch_parquet_sf{sf}"))
pq = lambda t: os.path.join(PQ, t, "part.0.parquet")
li = pq("lineitem")
DN = os.path.join(T, "cache", f"sirius_sf{sf}")
flag = os.path.join(T, "cache", f"bin_sf{sf}", f"la_q{q}_pim.csv")
FLAGS = {14: ["a", "p"], 12: ["sel", "m", "h"], 19: ["c", "g1", "g2", "g3"]}[q]
con = duckdb.connect()


def with_flags(cols):
    dst = os.path.join(DN, f"li_q{q}_la.parquet")
    if not os.path.exists(dst) or os.path.getmtime(dst) < os.path.getmtime(flag):
        types = ", ".join(f"'{f}': 'TINYINT'" for f in FLAGS)
        con.execute(f"""copy (select {', '.join('s.' + c for c in cols)}, {', '.join('f.' + f for f in FLAGS)}
            from read_parquet('{li}') s positional join read_csv('{flag}', header=true, columns={{{types}}}) f)
            to '{dst}' (format parquet)""")
    print("flags", con.execute(f"select count(*), {', '.join(f'sum({f})' for f in FLAGS)} from read_parquet('{dst}')").fetchone())
    return dst, cols + FLAGS


decode = lambda rows: rows
if q == 14:
    p, c = with_flags(["l_extendedprice", "l_discount"])
    SQL = """select 100.00 * sum(case when p = 1 then l_extendedprice * (1 - l_discount) else 0 end)
  / sum(l_extendedprice * (1 - l_discount)) as promo_revenue from lineitem_la where a = 1;"""
    ORIG = f"""select 100.00 * sum(case when p_type like 'PROMO%' then l_extendedprice * (1 - l_discount) else 0 end)
  / sum(l_extendedprice * (1 - l_discount)) as promo_revenue from read_parquet('{li}'), read_parquet('{pq('part')}')
where l_partkey = p_partkey and l_shipdate >= date '1995-09-01' and l_shipdate < CAST('1995-10-01' AS date);"""
elif q == 12:
    p, c = with_flags(["l_commitdate", "l_receiptdate", "l_shipdate"])
    SQL = """select m, sum(case when h = 1 then 1 else 0 end) as high_line_count,
  sum(case when h = 0 then 1 else 0 end) as low_line_count
from lineitem_la where sel = 1 and l_commitdate < l_receiptdate and l_shipdate < l_commitdate
group by m order by m desc;"""
    ORIG = f"""select l_shipmode,
  sum(case when o_orderpriority = '1-URGENT' or o_orderpriority = '2-HIGH' then 1 else 0 end) as high_line_count,
  sum(case when o_orderpriority <> '1-URGENT' and o_orderpriority <> '2-HIGH' then 1 else 0 end) as low_line_count
from read_parquet('{pq('orders')}'), read_parquet('{li}')
where o_orderkey = l_orderkey and l_shipmode in ('MAIL', 'SHIP') and l_commitdate < l_receiptdate
  and l_shipdate < l_commitdate and l_receiptdate >= CAST('1994-01-01' AS date) and l_receiptdate < CAST('1995-01-01' AS date)
group by l_shipmode order by l_shipmode;"""
    decode = lambda rows: [({1: "MAIL", 0: "SHIP"}[r[0]],) + tuple(r[1:]) for r in rows]
elif q == 19:
    p, c = with_flags(["l_extendedprice", "l_discount"])
    SQL = """select sum(l_extendedprice * (1 - l_discount)) as revenue from lineitem_la
where c = 1 and (g1 = 1 or g2 = 1 or g3 = 1);"""
    G = [("Brand#12", "('SM CASE', 'SM BOX', 'SM PACK', 'SM PKG')", 1, 11, 5),
         ("Brand#23", "('MED BAG', 'MED BOX', 'MED PKG', 'MED PACK')", 10, 20, 10),
         ("Brand#34", "('LG CASE', 'LG BOX', 'LG PACK', 'LG PKG')", 20, 30, 15)]
    ORIG = f"select sum(l_extendedprice * (1 - l_discount)) as revenue from read_parquet('{li}'), read_parquet('{pq('part')}') where " + \
        " or ".join(f"(p_partkey = l_partkey and p_brand = '{br}' and p_container in {cs} and l_quantity >= {ql} and "
                    f"l_quantity <= {qh} and p_size between 1 and {sh} and l_shipmode in ('AIR', 'AIR REG') and "
                    f"l_shipinstruct = 'DELIVER IN PERSON')" for br, cs, ql, qh, sh in G) + ";"
else:
    raise SystemExit(f"unknown query {q}")
CASES = {"larem": SQL}
if q == 14:
    CASES["laremx"] = """select 100.00 * sum(l_extendedprice * (1 - l_discount) * p)
  / sum(l_extendedprice * (1 - l_discount)) as promo_revenue from lineitem_la where a = 1;"""

want = con.execute(ORIG).fetchall()
c2 = duckdb.connect()
c2.execute(f"create view lineitem_la as select * from read_parquet('{p}')")
for k, sql in CASES.items():
    got = decode(c2.execute(sql).fetchall())
    assert got == want, (k, got, want)
    print(k, "matches the original query:", got[:2])

s = [f"CREATE VIEW lineitem_la AS SELECT * FROM read_parquet(['{p}']);"]
pin = [".print __PIN_BEGIN__", f"CALL pin_table('{p}', tier='gpu', name='lineitem_la', cols=[{', '.join(repr(x) for x in c)}]);",
       ".print __PIN_END__"]
for k, sql in CASES.items():
    tail = [".mode csv", ".timer on"]
    for i in range(1, iters + 1):
        tail += [f".print __ITER__ {i}", sql]
    open(os.path.join(out, f"q{q}_{k}.sql"), "w").write("\n".join(s + pin + tail) + "\n")
    open(os.path.join(out, f"q{q}_{k}_cpu.sql"), "w").write("\n".join(s + tail) + "\n")
print(out, list(CASES))
