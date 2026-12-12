#!/usr/bin/env python3
"""Sirius SQL scripts for Q1 (notes/20 D2), format as make_q6_sql.py.
  alone  : canonical Q1 (DuckDB constants: shipdate <= 1998-09-02) on the standard SF10 lineitem (one table, so the
           denormalized layout is the original one).
  pimrem : the GPU part of GPU + PIM in Sirius: the 24 x 16 per-bank partial sums of the 8 groups (qty, price x100,
           disc_price x1e4, charge x1e6, disc x100, count) combined into Q1's output, averages from the sums.
    make_q1_sql.py <out_dir> [sf=10] [iters=15]
"""
import json, os, sys
import duckdb, numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
out, sf = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 10
iters = int(sys.argv[3]) if len(sys.argv) > 3 else 15
T = os.path.abspath(os.path.join(HERE, ".."))
PQ = os.path.abspath(os.path.join(T, "..", "sirius", "test_datasets", f"tpch_parquet_sf{sf}"))
li = os.path.join(PQ, "lineitem", "part.0.parquet")
ref = json.load(open(os.path.join(T, "results", f"ref_q1_sf{sf}.json")))
part = np.fromfile(os.path.join(T, "cache", f"bin_sf{sf}", "q1_partials.bin"), dtype=np.int64).reshape(384, 8, 6)
pp = os.path.abspath(os.path.join(out, "q1_partials.parquet"))
con = duckdb.connect()
con.execute("create table pt(grp INTEGER, rf VARCHAR, ls VARCHAR, sq BIGINT, sp BIGINT, sdp BIGINT, sch BIGINT, sd BIGINT, cnt BIGINT)")
RF, LS = ref["dict_rf"], ref["dict_ls"]
rows = []
for b in range(384):
    for g in range(8):
        if g // 2 < len(RF) and g % 2 < len(LS):
            v = [int(x) for x in part[b, g]]
            rows.append([g, RF[g // 2], LS[g % 2]] + v)
con.executemany("insert into pt values (?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
con.execute(f"copy pt to '{pp}' (format parquet)")
Q = """select l_returnflag, l_linestatus, sum(l_quantity) as sum_qty, sum(l_extendedprice) as sum_base_price,
  sum(l_extendedprice * (1 - l_discount)) as sum_disc_price, sum(l_extendedprice * (1 - l_discount) * (1 + l_tax)) as sum_charge,
  avg(l_quantity) as avg_qty, avg(l_extendedprice) as avg_price, avg(l_discount) as avg_disc, count(*) as count_order
from lineitem where l_shipdate <= CAST('1998-09-02' AS date)
group by l_returnflag, l_linestatus order by l_returnflag, l_linestatus;"""
REM = """select rf as l_returnflag, ls as l_linestatus, sum(sq) as sum_qty, sum(sp) as sum_base_price_e2,
  sum(sdp) as sum_disc_price_e4, sum(sch) as sum_charge_e6, sum(sq) / sum(cnt) as avg_qty,
  sum(sp) / sum(cnt) / 100 as avg_price, sum(sd) / sum(cnt) / 100 as avg_disc, sum(cnt) as count_order
from partials group by rf, ls having sum(cnt) > 0 order by rf, ls;"""


def script(views, pins, q, use_pin):
    s = list(views)
    if use_pin:
        s += [".print __PIN_BEGIN__"] + pins + [".print __PIN_END__"]
    s += [".mode csv", ".timer on"]
    for i in range(1, iters + 1):
        s += [f".print __ITER__ {i}", q]
    return "\n".join(s) + "\n"


cases = {
    "alone": ([f"CREATE VIEW lineitem AS SELECT * FROM read_parquet(['{li}']);"],
              [f"CALL pin_table('{PQ}/lineitem/*.parquet', tier='gpu', name='lineitem', cols=['l_returnflag',"
               "'l_linestatus','l_quantity','l_extendedprice','l_discount','l_tax','l_shipdate']);"], Q),
    "pimrem": ([f"CREATE VIEW partials AS SELECT * FROM read_parquet(['{pp}']);"],
               [f"CALL pin_table('{pp}', tier='gpu', name='partials', "
                "cols=['rf','ls','sq','sp','sdp','sch','sd','cnt']);"], REM),
}
for k, (v, p, q) in cases.items():
    open(os.path.join(out, f"q1_{k}.sql"), "w").write(script(v, p, q, True))
    open(os.path.join(out, f"q1_{k}_cpu.sql"), "w").write(script(v, p, q, False))
print(out, len(rows))
