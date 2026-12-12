#!/usr/bin/env python3
"""HILL-CLIMB fairness case: Sirius alone (original query) on lineitem projected to the columns the query pins,
written with the same row-group size as the hand-off tables (make_hc_sql.py RG). For the queries whose Sirius-alone
reads the full 16-column lineitem file (Q1, Q6, Q15), so that the baseline gets the same narrow-file treatment.
Also for the normalized layout (base case alone_norm): lineitem narrowed to the columns that case pins.
    make_hc_alone_narrow.py <sql_dir> <q> [tag=rg] [base=alone]   -> q<q>_<base>_<tag>[_cpu].sql
"""
import os, re, sys
import duckdb
out, q = sys.argv[1], int(sys.argv[2]); tag = sys.argv[3] if len(sys.argv) > 3 else "rg"
base = sys.argv[4] if len(sys.argv) > 4 else "alone"
RG = 1071448
T = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
LI = "/home/sai/cs254_project/sirius/test_datasets/tpch_parquet_sf10/lineitem/"
t = open(os.path.join(out, f"q{q}_{base}.sql")).read()
cols = eval("[" + re.search(rf"pin_table\('{LI}\*\.parquet'.*?cols=\[(.*?)\]", t).group(1) + "]")
dst = os.path.join(T, "cache", "sirius_sf10", f"li_q{q}_{base}_narrow_{tag}.parquet")
if not os.path.exists(dst):
    duckdb.connect().execute(f"copy (select {', '.join(cols)} from read_parquet('{LI}part.0.parquet')) to '{dst}' "
                             f"(format parquet, row_group_size {RG})")
for suf in ("", "_cpu"):
    s = open(os.path.join(out, f"q{q}_{base}{suf}.sql")).read()
    s = s.replace(LI + "part.0.parquet", dst).replace(LI + "*.parquet", dst)
    assert LI not in s
    open(os.path.join(out, f"q{q}_{base}_{tag}{suf}.sql"), "w").write(s)
print(dst, cols)
