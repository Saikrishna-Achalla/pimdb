#!/usr/bin/env python3
"""Sirius SQL scripts for Q15 (notes/20 D2), format as make_q14_sql.py.
  alone  : canonical Q15 (DuckDB constants: 1996-01-01 .. 1996-04-01) on the standard SF10 lineitem + supplier. Q15
           filters lineitem only, so the denormalized layout is the original one.
  pimrem : the rest of Q15 in Sirius on the landed stream (suppkey, price cents, discount x100; zero-padded flush lanes
           land in group 0, which joins no supplier) + supplier.
    make_q15_sql.py <out_dir> [sf=10] [iters=15]
"""
import os, sys
import duckdb, numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
out, sf = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 10
iters = int(sys.argv[3]) if len(sys.argv) > 3 else 15
T = os.path.abspath(os.path.join(HERE, ".."))
PQ = os.path.abspath(os.path.join(T, "..", "sirius", "test_datasets", f"tpch_parquet_sf{sf}"))
li, su = os.path.join(PQ, "lineitem", "part.0.parquet"), os.path.join(PQ, "supplier", "part.0.parquet")
b = os.path.join(T, "cache", f"bin_sf{sf}")
s = {k: np.fromfile(os.path.join(b, f"q15_stream_{k}.bin"), dtype=np.int32) for k in ("suppkey", "price", "disc")}
sp = os.path.abspath(os.path.join(out, "q15_stream.parquet"))
con = duckdb.connect()
con.execute("create table st(suppkey INTEGER, price INTEGER, disc INTEGER)")
con.execute("insert into st select * from (select unnest(?::INTEGER[]), unnest(?::INTEGER[]), unnest(?::INTEGER[]))",
            [s["suppkey"].tolist(), s["price"].tolist(), s["disc"].tolist()])
con.execute(f"copy st to '{sp}' (format parquet)")
Q = """with revenue as (select l_suppkey as supplier_no, sum(l_extendedprice * (1 - l_discount)) as total_revenue
  from lineitem where l_shipdate >= CAST('1996-01-01' AS date) and l_shipdate < CAST('1996-04-01' AS date)
  group by supplier_no)
select s_suppkey, s_name, s_address, s_phone, total_revenue from supplier, revenue
where s_suppkey = supplier_no and total_revenue = (select max(total_revenue) from revenue) order by s_suppkey;"""
REM = """with revenue as (select suppkey as supplier_no, sum(price::BIGINT * (100 - disc)) as total_e4
  from stream group by supplier_no)
select s_suppkey, s_name, s_address, s_phone, total_e4 from supplier, revenue
where s_suppkey = supplier_no and total_e4 = (select max(total_e4) from revenue) order by s_suppkey;"""
SUP = (f"CREATE VIEW supplier AS SELECT * FROM read_parquet(['{su}']);",
       f"CALL pin_table('{PQ}/supplier/*.parquet', tier='gpu', name='supplier', "
       "cols=['s_suppkey','s_name','s_address','s_phone']);")


def script(views, pins, q, use_pin, sleep=0.0):
    s = list(views)
    if use_pin:
        s += [".print __PIN_BEGIN__"] + pins + [".print __PIN_END__"]
    s += [".mode csv", ".timer on"]
    for i in range(1, iters + 1):
        if sleep:
            s.append(f".shell sleep {sleep}")
        s += [f".print __ITER__ {i}", q]
    return "\n".join(s) + "\n"


cases = {
    "alone": ([f"CREATE VIEW lineitem AS SELECT * FROM read_parquet(['{li}']);", SUP[0]],
              [f"CALL pin_table('{PQ}/lineitem/*.parquet', tier='gpu', name='lineitem', "
               "cols=['l_suppkey','l_extendedprice','l_discount','l_shipdate']);", SUP[1]], Q),
    "pimrem": ([f"CREATE VIEW stream AS SELECT * FROM read_parquet(['{sp}']);", SUP[0]],
               [f"CALL pin_table('{sp}', tier='gpu', name='stream', cols=['suppkey','price','disc']);", SUP[1]], REM),
}
for k, (v, p, q) in cases.items():
    open(os.path.join(out, f"q15_{k}.sql"), "w").write(script(v, p, q, True))
    open(os.path.join(out, f"q15_{k}_cpu.sql"), "w").write(script(v, p, q, False))
    open(os.path.join(out, f"q15_{k}_nsys.sql"), "w").write(script(v, p, q, True, sleep=0.3))
print(out)
