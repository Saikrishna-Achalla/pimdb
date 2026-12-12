#!/usr/bin/env python3
"""Build the Sirius + Sieve remainder for each SSB query (same method as tpch/full22/pim/make_rem_tpch22.py).

For every query: take the bank bitmap (ssb/pim/cache/sf10/bank_q<q>.bin, lineorder record order), write the surviving
lineorder records (only the columns the remainder needs, standard keys) to Parquet, check in DuckDB CPU that the
remainder SQL on that table gives exactly the full query's answer, and write the Sirius pin / cpu scripts (15 iters).

Writes ssb/full13/cache/rem/q<q>_r_lineorder.parquet, manifest.json and ssb/full13/sirius_rem/sql/q<q>{,_cpu}.sql
"""
import json, math, os, sys, time
import duckdb
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ssb_queries import Q, REM, QUERIES

ROOT = "/home/sai/cs254_project"
F = os.path.join(ROOT, "ssb", "full13")
PQ = os.path.join(F, "parquet_sf10")
BM = os.path.join(ROOT, "ssb", "pim", "cache", "sf10")
REM_DIR = os.path.join(F, "cache", "rem")
SQL_DIR = os.path.join(F, "sirius_rem", "sql")
N_LO = 59_986_217
RG = 1048576


def rows_match(a, b, tol=1e-9):
    if len(a) != len(b):
        return False, f"row count {len(a)} != {len(b)}"
    for i, (ra, rb) in enumerate(zip(a, b)):
        for j, (va, vb) in enumerate(zip(ra, rb)):
            if va == vb:
                continue
            try:
                if math.isclose(float(va), float(vb), rel_tol=tol, abs_tol=tol):
                    continue
            except (TypeError, ValueError):
                pass
            return False, f"mismatch row {i} col {j}: {va!r} != {vb!r}"
    return True, "exact"


def bitmap(q):
    w = np.fromfile(os.path.join(BM, f"bank_q{q}.bin"), dtype="<u4")
    return np.unpackbits(w.view(np.uint8), bitorder="little")[:N_LO].astype(bool)


def main():
    t0 = time.time()
    os.makedirs(REM_DIR, exist_ok=True); os.makedirs(SQL_DIR, exist_ok=True)
    con = duckdb.connect(); con.execute("set threads=24")
    for t in ("lineorder", "date", "customer", "supplier", "part"):
        con.execute(f"CREATE VIEW {t} AS SELECT * FROM read_parquet(['{PQ}/{t}/part.0.parquet'])")
    manifest = {}
    for q in QUERIES:
        spec = REM[q]
        bm = bitmap(q)
        idx = np.nonzero(bm)[0].astype(np.int64)
        out_pq = os.path.join(REM_DIR, f"q{q}_r_lineorder.parquet")
        cols = ", ".join(spec["lo"])
        con.register("_sel", {"_rid": idx})
        con.execute(f"""COPY (SELECT {cols} FROM read_parquet('{PQ}/lineorder/part.0.parquet', file_row_number=true) t
                        SEMI JOIN _sel s ON t.file_row_number = s._rid ORDER BY t.file_row_number)
                        TO '{out_pq}' (FORMAT PARQUET, COMPRESSION SNAPPY, ROW_GROUP_SIZE {RG})""")
        con.unregister("_sel")
        con.execute(f"CREATE OR REPLACE VIEW r_lineorder AS SELECT * FROM read_parquet('{out_pq}')")
        ref = con.execute(Q[q]).fetchall()
        rem = con.execute(spec["sql"]).fetchall()
        ok, msg = rows_match(rem, ref)
        assert ok, f"q{q}: remainder != full query: {msg}"

        views = [("r_lineorder", out_pq)] + [(t, f"{PQ}/{t}/part.0.parquet") for t in spec["dims"]]
        pins = [("r_lineorder", out_pq, spec["lo"])] + [(t, f"{PQ}/{t}/part.0.parquet", c) for t, c in spec["dims"].items()]
        for mode in ("pin", "cpu"):
            out = [f"CREATE VIEW {v} AS SELECT * FROM read_parquet(['{p}']);" for v, p in views]
            if mode == "pin":
                out.append(".print __PIN_BEGIN__")
                out += [f"CALL pin_table('{p}', tier='gpu', name='{v}', cols=[{','.join(repr(c) for c in c_)}]);"
                        for v, p, c_ in pins]
                out.append(".print __PIN_END__")
            out += [".mode csv", ".timer on"]
            for i in range(1, 16):
                out += [f".print __ITER__ {i}", spec["sql"].strip() + ";"]
            open(os.path.join(SQL_DIR, f"q{q}{'' if mode == 'pin' else '_cpu'}.sql"), "w").write("\n".join(out) + "\n")
        manifest[f"q{q}"] = dict(parquet=out_pq, cols=spec["lo"], n_total=N_LO, n_surv=int(len(idx)), result_rows=len(ref))
        print(f"Q{q}: {len(idx):,} survivors, remainder == full query ({len(ref)} rows)", flush=True)
    json.dump(manifest, open(os.path.join(REM_DIR, "manifest.json"), "w"), indent=1)
    print(f"done in {time.time() - t0:.1f} s")


if __name__ == "__main__":
    main()
