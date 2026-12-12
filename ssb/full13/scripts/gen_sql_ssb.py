#!/usr/bin/env python3
"""Write the Sirius-alone scripts for the 13 SSB queries (same format as pim_exploration/sf10_all/scripts/gen_sql.py).

    gen_sql_ssb.py <q> <iters> pin|cpu > out.sql
pin: views + pin_table(tier='gpu') of the query's columns + .timer on + query x iters (Sirius)
cpu: views + .timer on + query x iters (plain DuckDB)
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ssb_queries import Q, PIN

PQ = "/home/sai/cs254_project/ssb/full13/parquet_sf10"


def main(q, iters, mode):
    out = []
    for t in PIN[q]:
        out.append(f"CREATE VIEW {t} AS SELECT * FROM read_parquet(['{PQ}/{t}/part.0.parquet']);")
    if mode == "pin":
        out.append(".print __PIN_BEGIN__")
        for t, cols in PIN[q].items():
            out.append(f"CALL pin_table('{PQ}/{t}/part.0.parquet', tier='gpu', name='{t}', "
                       f"cols=[{','.join(repr(c) for c in cols)}]);")
        out.append(".print __PIN_END__")
    out += [".mode csv", ".timer on"]
    for i in range(1, iters + 1):
        out += [f".print __ITER__ {i}", Q[q].strip() + ";"]
    print("\n".join(out))


if __name__ == "__main__":
    main(int(sys.argv[1]), int(sys.argv[2]), sys.argv[3])
