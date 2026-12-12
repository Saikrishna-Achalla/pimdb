#!/usr/bin/env python3
"""Sirius SQL scripts for Q6 (configurations 1 and 2 of notes/20 D2), in the format of
pim_exploration/sf10_all/scripts/gen_sql.py (views, pin_table tier='gpu', .timer on, __ITER__ markers).

  alone   : the canonical Q6 (DuckDB tpch_queries() constants: 1994, 0.06 +- 0.01, qty < 24) on the standard SF10
            lineitem parquet (Sirius' own q6.sql uses other substitution constants, so it is not reused).
  pimrem  : the GPU part of GPU + PIM in Sirius: sum of the 384 per-bank partial sums read out of the banks
            (q6_partials.parquet, one BIGINT column, units of 1e-4).
Each also gets a _cpu variant (no pin) for the DuckDB-CPU result check of parse_timing.py, and an _nsys variant\n(0.3 s sleep before every iteration, so iterations separate in the nsys timeline; never used for wall timing).
    make_q6_sql.py <out_dir> [sf=10] [iters=15]
"""
import os, sys
import duckdb, numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
out, sf = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 10
iters = int(sys.argv[3]) if len(sys.argv) > 3 else 15
os.makedirs(out, exist_ok=True)
PQ = os.path.abspath(os.path.join(HERE, "..", "..", "sirius", "test_datasets", f"tpch_parquet_sf{sf}"))
li = os.path.join(PQ, "lineitem", "part.0.parquet")
part = np.fromfile(os.path.join(HERE, "..", "cache", f"bin_sf{sf}", "q6_partials.bin"), dtype=np.int64)
pq = os.path.abspath(os.path.join(out, "q6_partials.parquet"))
con = duckdb.connect()
con.execute("create table t(rev BIGINT)")
con.executemany("insert into t values (?)", [[int(x)] for x in part])
con.execute(f"copy t to '{pq}' (format parquet)")
Q6 = """select sum(l_extendedprice * l_discount) as revenue from lineitem
where l_shipdate >= date '1994-01-01' and l_shipdate < date '1995-01-01'
  and l_discount between 0.05 and 0.07 and l_quantity < 24;"""
REM = "select sum(rev) as revenue_e4 from partials;"


def script(view, pin, q, use_pin, sleep=0.0):
    s = [view]
    if use_pin:
        s += [".print __PIN_BEGIN__", pin, ".print __PIN_END__"]
    s += [".mode csv", ".timer on"]
    for i in range(1, iters + 1):
        if sleep:
            s.append(f".shell sleep {sleep}")
        s += [f".print __ITER__ {i}", q]
    return "\n".join(s) + "\n"


cases = {
    "alone": (f"CREATE VIEW lineitem AS SELECT * FROM read_parquet(['{li}']);",
              f"CALL pin_table('{PQ}/lineitem/*.parquet', tier='gpu', name='lineitem', "
              "cols=['l_extendedprice','l_discount','l_shipdate','l_quantity']);", Q6),
    "pimrem": (f"CREATE VIEW partials AS SELECT * FROM read_parquet(['{pq}']);",
               f"CALL pin_table('{pq}', tier='gpu', name='partials', cols=['rev']);", REM),
}
for k, (v, p, q) in cases.items():
    open(os.path.join(out, f"q6_{k}.sql"), "w").write(script(v, p, q, True))
    open(os.path.join(out, f"q6_{k}_cpu.sql"), "w").write(script(v, p, q, False))
    open(os.path.join(out, f"q6_{k}_nsys.sql"), "w").write(script(v, p, q, True, sleep=0.3))   # idle gaps split iterations
print(out, int(part.sum()))
