#!/usr/bin/env python3
"""Phase C Step 2: Measure real RTX 5070 GPU helper charges under .gpu.lock for all PIM-eligible
TPC-H SF10 queries:
  - dict_like_ms : cudf::strings::like on part.p_name for Q9 ('%yellow%')
  - dim_win_ms   : window-cut / rank gather for every PSEL windowed semi-join (and Q22 has_order)
  - survivor_ms  : tpch/gpu/survivor_gather_str compacting PIM survivor bitmap + needed columns
                   into Arrow/libcudf-compatible buffers handed to Sirius.
Writes:
  tpch/full22/cache/gpu_charges_tpch22.json
"""
import glob
import json
import os
import re
import subprocess
import sys
import time

import duckdb
import numpy as np

ROOT = "/home/sai/cs254_project"
F22 = os.path.join(ROOT, "tpch", "full22")
CACHE = os.path.join(F22, "cache")
GIN = os.path.join(CACHE, "gpu_in")
PQ = os.path.join(ROOT, "sirius", "test_datasets", "tpch_parquet_sf10")
OPS = os.path.join(ROOT, "job", "gpu", "job_gpu_ops")
SGS = os.path.join(ROOT, "tpch", "gpu", "survivor_gather_str")
LOCK = os.path.join(ROOT, "pim_exploration", ".gpu.lock")
IT = "20"


def run_gpu(cmd):
    p = subprocess.run(["flock", LOCK] + cmd, capture_output=True, text=True, check=True)
    m = re.search(r"median_ms[= ]+([\d.]+)", p.stdout)
    if not m:
        raise RuntimeError(f"Could not parse median_ms from: {p.stdout}\n{p.stderr}")
    return float(m.group(1))


def dump_str(d, vals):
    os.makedirs(d, exist_ok=True)
    b = [(x if isinstance(x, str) else "").encode("utf-8") for x in vals]
    off = np.zeros(len(b) + 1, dtype=np.int32)
    off[1:] = np.cumsum([len(x) for x in b], dtype=np.int64)
    off.tofile(os.path.join(d, "x.off"))
    with open(os.path.join(d, "x.chr"), "wb") as fh:
        fh.write(b"".join(b))


def ensure_col_cached(con, tab, col):
    tc = os.path.join(GIN, f"tab_{tab}")
    os.makedirs(tc, exist_ok=True)
    files = sorted(glob.glob(os.path.join(PQ, tab, "*.parquet")))
    src = f"read_parquet([{','.join(repr(f) for f in files)}])"
    typ = con.execute(f"SELECT typeof({col}) FROM {src} LIMIT 1").fetchone()[0].upper()

    if "VARCHAR" in typ or "CHAR" in typ:
        off_p = os.path.join(tc, f"{col}.off")
        chr_p = os.path.join(tc, f"{col}.chr")
        if not (os.path.exists(off_p) and os.path.exists(chr_p)):
            vals = con.execute(f"SELECT {col} FROM {src}").fetchnumpy()[col]
            tmp = os.path.join(tc, "_tmp")
            dump_str(tmp, vals)
            os.replace(os.path.join(tmp, "x.off"), off_p)
            os.replace(os.path.join(tmp, "x.chr"), chr_p)
        return "str", [off_p, chr_p]

    if any(k in typ for k in ("BIGINT", "DOUBLE", "DECIMAL", "HUGEINT")):
        bin_p = os.path.join(tc, f"{col}.bin")
        if not os.path.exists(bin_p):
            v = con.execute(f"SELECT cast({col} as DOUBLE) as v FROM {src}").fetchnumpy()["v"]
            v.astype(np.float64).view(np.int64).tofile(bin_p)
        return "i64", [bin_p]

    # DATE / INTEGER / SMALLINT -> 4-byte i32
    bin_p = os.path.join(tc, f"{col}.bin")
    if not os.path.exists(bin_p):
        if "DATE" in typ:
            v = con.execute(f"SELECT cast({col} - date '1970-01-01' as INTEGER) as v FROM {src}").fetchnumpy()["v"]
        else:
            v = con.execute(f"SELECT cast({col} as INTEGER) as v FROM {src}").fetchnumpy()["v"]
        v.astype(np.int32).tofile(bin_p)
    return "i32", [bin_p]


def main():
    t0 = time.time()
    os.makedirs(GIN, exist_ok=True)
    sim_all = json.load(open(os.path.join(CACHE, "pim_sim_all22.json")))
    man = json.load(open(os.path.join(CACHE, "rem", "manifest.json")))
    out_path = os.path.join(CACHE, "gpu_charges_tpch22.json")
    out = json.load(open(out_path)) if os.path.exists(out_path) else {}
    memo = out.setdefault("_memo", {})

    con = duckdb.connect()
    con.execute("set threads=24")

    # Pre-measure window-cut / rank gather costs (one per child->parent pair)
    sj_cache = os.path.join(ROOT, "tpch", "sortjoin", "cache")
    win_specs = {
        ("partsupp", "part"): ("ps_prank", lambda: np.load(os.path.join(sj_cache, "ps.npz"))["prank"], 2000000),
        ("partsupp", "part_gpu_like"): ("ps_prank", lambda: np.load(os.path.join(sj_cache, "ps.npz"))["prank"], 2000000),
        ("lineitem", "orders"): ("li_orank", lambda: np.load(os.path.join(sj_cache, "li.npz"))["orank"], 15000000),
        ("orders", "customer"): ("o_cust", lambda: np.load(os.path.join(sj_cache, "orders.npz"))["custkey"], 1500000),
        ("customer", "orders_has_order"): ("o_cust", lambda: np.load(os.path.join(sj_cache, "orders.npz"))["custkey"], 1500000),
    }

    for qnum in range(1, 23):
        qname = f"q{qnum}"
        if qname in out:
            continue
        qsim = sim_all["queries"][qname]
        ch = dict(dict_like_ms=0.0, dim_win_ms=0.0, survivor_ms=0.0, items=[])

        if not qsim["eligible"]:
            out[qname] = ch
            continue

        # 1. dict_like for Q9 (p_name LIKE '%yellow%' on 2M part rows)
        if qname == "q9":
            k = "like|part|p_name|%yellow%"
            if k not in memo:
                d = os.path.join(GIN, "dict_part_p_name")
                if not os.path.exists(os.path.join(d, "x.off")):
                    files = sorted(glob.glob(os.path.join(PQ, "part", "*.parquet")))
                    src = f"read_parquet([{','.join(repr(f) for f in files)}])"
                    vals = con.execute(f"SELECT p_name FROM {src} ORDER BY p_partkey").fetchnumpy()["p_name"]
                    dump_str(d, vals)
                memo[k] = run_gpu([OPS, "like", d, "2000000", IT, "%yellow%"])
            ch["dict_like_ms"] += memo[k]
            ch["items"].append(("dict_like", k, round(memo[k], 5)))

        # 2. dim_win_ms for each scan with needs_win
        for sc in qsim["scans"]:
            if not sc["needs_win"]:
                continue
            pair = (sc["table"], sc["win_source"])
            wtag, loader, nparent = win_specs[pair]
            k = f"win|{wtag}"
            if k not in memo:
                d = os.path.join(GIN, f"idx_{wtag}")
                os.makedirs(d, exist_ok=True)
                idx_p = os.path.join(d, "idx.bin")
                if not os.path.exists(idx_p):
                    arr = loader()
                    np.maximum(arr, 0).astype(np.int32).tofile(idx_p)
                n_idx = os.path.getsize(idx_p) // 4
                memo[k] = run_gpu([OPS, "gather", d, str(n_idx), str(nparent), IT])
            ch["dim_win_ms"] += memo[k]
            ch["items"].append(("dim_win", k, round(memo[k], 5)))

        # 3. survivor_ms for each materialized survivor table in manifest
        for vname, vinfo in man.get(qname, {}).items():
            btab = vinfo["base_table"]
            cols = vinfo["cols"]
            n_total = vinfo["n_total"]
            d = os.path.join(GIN, f"sv_{qname}_{vname}")
            os.makedirs(d, exist_ok=True)
            bm = np.load(vinfo["bm_file"])
            np.packbits(bm.astype(bool), bitorder="little").tofile(os.path.join(d, "bitmap.bin"))
            args = []
            for c in cols:
                ctype, files = ensure_col_cached(con, btab, c)
                args.append(f"{c}:{ctype}")
                for fp in files:
                    dst = os.path.join(d, os.path.basename(fp))
                    if not os.path.exists(dst):
                        os.symlink(fp, dst)
            ms = run_gpu([SGS, d, str(n_total), IT] + args)
            ch["survivor_ms"] += ms
            ch["items"].append(("survivor", f"{vname}({','.join(cols)})", round(ms, 5)))

        ch["dict_like_ms"] = round(ch["dict_like_ms"], 5)
        ch["dim_win_ms"] = round(ch["dim_win_ms"], 5)
        ch["survivor_ms"] = round(ch["survivor_ms"], 5)
        out[qname] = ch
        print(f"{qname.upper():4s} dict_like={ch['dict_like_ms']:.4f}  dim_win={ch['dim_win_ms']:.4f}  "
              f"survivor={ch['survivor_ms']:.4f} ms", flush=True)
        json.dump(out, open(out_path, "w"), indent=1)

    print(f"Saved {out_path} in {time.time() - t0:.1f} s", flush=True)


if __name__ == "__main__":
    main()
