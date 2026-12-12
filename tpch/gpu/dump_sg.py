#!/usr/bin/env python3
"""HILL-CLIMB: inputs for survivor_gather (the PIM bitmap + the lineitem-side payload columns the Sirius remainder
needs), from a hand-off table written by sirius/make_hc_sql.py (its `pim` column is the PIM bitmap, one per row).
Types as Sirius holds them on the GPU: INTEGER/DATE -> i32, DECIMAL(15,2) -> i64 (unscaled), VARCHAR -> str.
    dump_sg.py <hand-off parquet> <out_dir> <col>...  -> prints the survivor_gather column arguments
"""
import os, sys
import duckdb
import numpy as np

src, out, cols = sys.argv[1], sys.argv[2], sys.argv[3:]
os.makedirs(out, exist_ok=True)
con = duckdb.connect()
types = dict(con.execute(f"select column_name, column_type from (describe select * from read_parquet('{src}'))").fetchall())
pim = con.execute(f"select pim::UTINYINT as p from read_parquet('{src}')").fetchnumpy()["p"].astype(bool)
np.packbits(pim, bitorder="little").tofile(os.path.join(out, "bitmap.bin"))
args = []
for c in cols:
    t = types[c]
    if t.startswith("DECIMAL"):
        sc = int(t.split(",")[1].rstrip(")"))
        v = con.execute(f"select ({c} * {10 ** sc})::BIGINT as v from read_parquet('{src}')").fetchnumpy()["v"]
        v.astype(np.int64).tofile(os.path.join(out, c + ".bin")); args.append(f"{c}:i64")
    elif t in ("INTEGER", "DATE"):
        e = f"date_diff('day', DATE '1970-01-01', {c})" if t == "DATE" else c
        v = con.execute(f"select ({e})::INTEGER as v from read_parquet('{src}')").fetchnumpy()["v"]
        v.astype(np.int32).tofile(os.path.join(out, c + ".bin")); args.append(f"{c}:i32")
    elif t == "VARCHAR":
        s = con.execute(f"select {c} from read_parquet('{src}')").fetchnumpy()[c]
        b = [x.encode() for x in s]
        off = np.zeros(len(b) + 1, np.int32)
        np.cumsum([len(x) for x in b], out=off[1:])
        off.tofile(os.path.join(out, c + ".off"))
        open(os.path.join(out, c + ".chr"), "wb").write(b"".join(b)); args.append(f"{c}:str")
    else:
        raise SystemExit(f"type {t} of {c}")
print(len(pim), int(pim.sum()), " ".join(args))
