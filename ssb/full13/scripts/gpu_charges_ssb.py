#!/usr/bin/env python3
"""Measure the GPU charge of handing each SSB query's bank survivors to Sirius (same method as
tpch/full22/pim/gpu_charges_tpch22.py, survivor_ms): tpch/gpu/survivor_gather_str compacts the bank bitmap and the
remainder's lineorder columns into the buffers Sirius reads. RTX 5070, under .gpu.lock, median of 20.

Writes ssb/full13/cache/gpu_charges_ssb.json
"""
import json, os, re, subprocess
import duckdb
import numpy as np

ROOT = "/home/sai/cs254_project"
F = os.path.join(ROOT, "ssb", "full13")
GIN = os.path.join(F, "cache", "gpu_in")
PQ = os.path.join(F, "parquet_sf10")
BM = os.path.join(ROOT, "ssb", "pim", "cache", "sf10")
SGS = os.path.join(ROOT, "tpch", "gpu", "survivor_gather_str")
LOCK = os.path.join(ROOT, "pim_exploration", ".gpu.lock")
N_LO = 59_986_217


def main():
    man = json.load(open(os.path.join(F, "cache", "rem", "manifest.json")))
    con = duckdb.connect(); con.execute("set threads=24")
    tc = os.path.join(GIN, "tab_lineorder"); os.makedirs(tc, exist_ok=True)
    out = {}
    for qn, m in man.items():
        d = os.path.join(GIN, f"sv_{qn}"); os.makedirs(d, exist_ok=True)
        w = np.fromfile(os.path.join(BM, f"bank_{qn}.bin"), dtype="<u4")
        bits = np.unpackbits(w.view(np.uint8), bitorder="little")[:N_LO]
        np.packbits(bits, bitorder="little").tofile(os.path.join(d, "bitmap.bin"))
        args = []
        for c in m["cols"]:
            p = os.path.join(tc, f"{c}.bin")
            if not os.path.exists(p):
                v = con.execute(f"SELECT cast({c} as INTEGER) v FROM read_parquet('{PQ}/lineorder/part.0.parquet')").fetchnumpy()["v"]
                v.astype(np.int32).tofile(p)
            dst = os.path.join(d, f"{c}.bin")
            if not os.path.exists(dst):
                os.symlink(p, dst)
            args.append(f"{c}:i32")
        r = subprocess.run(["flock", LOCK, SGS, d, str(N_LO), "20"] + args, capture_output=True, text=True, check=True)
        ms = float(re.search(r"median_ms[= ]+([\d.]+)", r.stdout).group(1))
        out[qn] = dict(survivor_ms=round(ms, 5), cols=m["cols"])
        print(f"{qn}: survivor_ms={ms:.4f}", flush=True)
    json.dump(out, open(os.path.join(F, "cache", "gpu_charges_ssb.json"), "w"), indent=1)


if __name__ == "__main__":
    main()
