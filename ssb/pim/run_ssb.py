#!/usr/bin/env python3
"""Phase 2: Compile, verify bit-exact against DuckDB, simulate (24-ch pimdep_es), and RTL-replay
all 13 SSB SF10 queries using common/pim_compiler.py (unchanged PU RTL, zero copied columns).

Outputs:
  ssb/pim/cache/sf10/bank_q<q>.bin   (uint32 little-endian record-order bitmap for GPU remainder)
  ssb/pim/results/ssb_bank_sf10.json
"""
import json
import os
import subprocess
import sys
import time

import numpy as np

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)

from common import pim_compiler as pc  # noqa: E402

sys.path.insert(0, os.path.join(ROOT, "ssb", "pim"))
import build_layout as BL  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = BL.CACHE
RES = BL.RES
RUN_REPLAY = os.path.join(ROOT, "tpch", "sortjoin", "rtl", "run_replay.sh")

SSB_WHERE = {
    11: "d_year = 1993 and lo_discount between 1 and 3 and lo_quantity < 25",
    12: "d_yearmonthnum = 199401 and lo_discount between 4 and 6 and lo_quantity between 26 and 35",
    13: "d_weeknuminyear = 6 and d_year = 1994 and lo_discount between 5 and 7 and lo_quantity between 26 and 35",
    21: "p_category = 'MFGR#12' and s_region = 'AMERICA'",
    22: "p_brand1 between 'MFGR#2221' and 'MFGR#2228' and s_region = 'ASIA'",
    23: "p_brand1 = 'MFGR#2239' and s_region = 'EUROPE'",
    31: "c_region = 'ASIA' and s_region = 'ASIA' and d_year between 1992 and 1997",
    32: "c_nation = 'UNITED STATES' and s_nation = 'UNITED STATES' and d_year between 1992 and 1997",
    33: "c_city in ('UNITED KI1', 'UNITED KI5') and s_city in ('UNITED KI1', 'UNITED KI5') and d_year between 1992 and 1997",
    34: "c_city in ('UNITED KI1', 'UNITED KI5') and s_city in ('UNITED KI1', 'UNITED KI5') and d_yearmonth = 'Dec1997'",
    41: "c_region = 'AMERICA' and s_region = 'AMERICA' and p_mfgr in ('MFGR#1', 'MFGR#2')",
    42: "c_region = 'AMERICA' and s_region = 'AMERICA' and d_year in (1997, 1998) and p_mfgr in ('MFGR#1', 'MFGR#2')",
    43: "c_region = 'AMERICA' and s_nation = 'UNITED STATES' and d_year in (1997, 1998) and p_category = 'MFGR#14'",
}

# Representative RTL replay: 1 query per flight (Q1.1, Q2.1, Q3.3 with 2 OR-groups/M1/PMC, Q4.2)
RTL_QUERIES = {11, 21, 33, 42}


def build_plans(L):
    dp = L["date_preds"]
    cr = L["customer_ranges"]
    sr = L["supplier_ranges"]
    pr = L["part_ranges"]

    def dr(name):
        return (dp[name]["lo"], dp[name]["hi"])

    # Verify brand range MFGR#2221..MFGR#2228 contiguity dynamically
    b_ranges = [tuple(pr["brand1"][f"MFGR#222{i}"]) for i in range(1, 9)]
    b_ops_test = pc.lower_ranges("partkey", b_ranges, 32, sgn=1, mop="SET")
    assert len(b_ops_test) == 1, f"MFGR#2221..2228 not contiguous: {b_ops_test}"

    # Verify p_mfgr IN ('MFGR#1', 'MFGR#2') contiguity dynamically
    mfgr12 = pc.lower_ranges("partkey", [tuple(pr["mfgr"]["MFGR#1"]), tuple(pr["mfgr"]["MFGR#2"])], 32, sgn=1, mop="AND")
    assert len(mfgr12) == 1, f"MFGR#1..2 not contiguous: {mfgr12}"

    Q = {}
    # Flight 1
    Q[11] = [pc.PCMP("orderdate", 16, *dr("y1993"), mop="SET"),
             pc.PCMP("discount", 8, 1, 3, mop="AND"),
             pc.PCMP("quantity", 8, None, 24, mop="AND")]
    Q[12] = [pc.PCMP("orderdate", 16, *dr("ym199401"), mop="SET"),
             pc.PCMP("discount", 8, 4, 6, mop="AND"),
             pc.PCMP("quantity", 8, 26, 35, mop="AND")]
    Q[13] = [pc.PCMP("orderdate", 16, *dr("w6_1994"), mop="SET"),
             pc.PCMP("discount", 8, 5, 7, mop="AND"),
             pc.PCMP("quantity", 8, 26, 35, mop="AND")]
    # Flight 2
    Q[21] = [pc.PCMP("partkey", 32, *pr["category"]["MFGR#12"], mop="SET"),
             pc.PCMP("suppkey", 32, *sr["region"]["AMERICA"], mop="AND")]
    Q[22] = b_ops_test + [pc.PCMP("suppkey", 32, *sr["region"]["ASIA"], mop="AND")]
    Q[23] = [pc.PCMP("partkey", 32, *pr["brand1"]["MFGR#2239"], mop="SET"),
             pc.PCMP("suppkey", 32, *sr["region"]["EUROPE"], mop="AND")]
    # Flight 3
    Q[31] = [pc.PCMP("custkey", 32, *cr["region"]["ASIA"], mop="SET"),
             pc.PCMP("suppkey", 32, *sr["region"]["ASIA"], mop="AND"),
             pc.PCMP("orderdate", 16, *dr("y1992_1997"), mop="AND")]
    Q[32] = [pc.PCMP("custkey", 32, *cr["nation"]["UNITED STATES"], mop="SET"),
             pc.PCMP("suppkey", 32, *sr["nation"]["UNITED STATES"], mop="AND"),
             pc.PCMP("orderdate", 16, *dr("y1992_1997"), mop="AND")]
    # Q3.3 / Q3.4: two OR groups (c_city IN 2 AND s_city IN 2) + date range -> 5 word-0 PWGBs/step
    c_uk = [tuple(cr["city"]["UNITED KI1"]), tuple(cr["city"]["UNITED KI5"])]
    s_uk = [tuple(sr["city"]["UNITED KI1"]), tuple(sr["city"]["UNITED KI5"])]
    Q[33] = pc.lower_ranges("custkey", c_uk, 32, sgn=1, mop="SET") + \
            pc.lower_ranges("suppkey", s_uk, 32, sgn=1, mop="AND") + \
            [pc.PCMP("orderdate", 16, *dr("y1992_1997"), mop="AND")]
    Q[34] = pc.lower_ranges("custkey", c_uk, 32, sgn=1, mop="SET") + \
            pc.lower_ranges("suppkey", s_uk, 32, sgn=1, mop="AND") + \
            [pc.PCMP("orderdate", 16, *dr("dec1997"), mop="AND")]
    # Flight 4
    Q[41] = [pc.PCMP("custkey", 32, *cr["region"]["AMERICA"], mop="SET"),
             pc.PCMP("suppkey", 32, *sr["region"]["AMERICA"], mop="AND")] + mfgr12
    Q[42] = [pc.PCMP("custkey", 32, *cr["region"]["AMERICA"], mop="SET"),
             pc.PCMP("suppkey", 32, *sr["region"]["AMERICA"], mop="AND")] + mfgr12 + \
            [pc.PCMP("orderdate", 16, *dr("y1997_1998"), mop="AND")]
    Q[43] = [pc.PCMP("custkey", 32, *cr["region"]["AMERICA"], mop="SET"),
             pc.PCMP("suppkey", 32, *sr["nation"]["UNITED STATES"], mop="AND"),
             pc.PCMP("partkey", 32, *pr["category"]["MFGR#14"], mop="AND"),
             pc.PCMP("orderdate", 16, *dr("y1997_1998"), mop="AND")]
    return Q


def write_bits(path: str, m: np.ndarray):
    b = np.packbits(m, bitorder="little")
    b = np.concatenate([b, np.zeros((-len(b)) % 4, np.uint8)])
    b.view(np.uint32).tofile(path)


def main():
    t0 = time.time()
    L = json.load(open(os.path.join(RES, "layout_sf10.json")))
    N = L["n"]["lineorder"]
    tiles = {k: tuple(v) for k, v in L["tiles"].items()}
    ntiles = L["ntiles"]
    plans = build_plans(L)

    lo = np.load(os.path.join(CACHE, "lo.npz"))
    _, G = pc.sj.steps_per_channel(N)
    n_pad = G * pc.GROUP

    def pad_arr(a):
        return np.concatenate([a, np.zeros(n_pad - len(a), dtype=a.dtype)])

    cols_pad = {c: pad_arr(lo[c]) for c in ("custkey", "partkey", "suppkey", "orderdate", "discount", "quantity")}
    lo_ukey = lo["orderkey"].astype(np.int64) * 8 + lo["linenumber"].astype(np.int64)

    con = BL.duck_ssb()
    results = {}
    rtl_vecs = []
    vec_root = os.path.join(HERE, "rtl_vec")

    for q, ops in plans.items():
        tq = time.time()
        M = pc.eval_ops(ops, cols_pad, n_pad)[:N]
        # Verify bit-exact vs DuckDB
        sql = f"select lo_orderkey::bigint * 8 + lo_linenumber as k {BL.J} and {SSB_WHERE[q]}"
        ref_k = np.sort(con.execute(sql).fetchnumpy()["k"].astype(np.int64))
        got_k = np.sort(lo_ukey[M])
        assert len(got_k) == len(ref_k) and np.array_equal(got_k, ref_k), \
            f"SSB Q{q} bank bitmap mismatch vs DuckDB! got={len(got_k)} ref={len(ref_k)}"

        write_bits(os.path.join(CACHE, f"bank_q{q}.bin"), M)

        # 24-channel Ramulator simulation (pimdep_es, early row switch k=14)
        sim = pc.sim_scan_es(ops, tiles, ntiles, N, ones=True, early=True, k_es=14)
        sim.pop("channels")

        # RTL replay (channel 0, 10 steps = 40,960 real rows = 160 PRD words per query)
        rtl_meta = None
        if q in RTL_QUERIES:
            vdir = os.path.join(vec_root, f"ssb_q{q}_ch0")
            raw_cols = {c: lo[c] for c in ("custkey", "partkey", "suppkey", "orderdate", "discount", "quantity")}
            rtl_meta = pc.gen_rtl_vectors(vdir, ops, tiles, ntiles, raw_cols, N, ch=0, max_steps=10, M_expected=M)
            rtl_vecs.append((q, vdir))

        results[str(q)] = dict(
            survivors=int(M.sum()),
            selectivity=round(float(M.sum()) / N, 6),
            duckdb_exact=True,
            sim=sim,
            rtl=rtl_meta,
        )
        print(f"Q{q:2d}: surv={int(M.sum()):9d} ({100*M.sum()/N:6.3f}%)  "
              f"rows/step={sim['rows_per_step']}  tCK/step={sim['tck_per_step']:6.1f}  "
              f"scan={sim['scan_ms']:.4f} ms  ({time.time()-tq:.1f}s)", flush=True)

    # Run Verilator RTL replay on the 4 flight representatives
    if rtl_vecs:
        res = subprocess.run([RUN_REPLAY, "verilator", "0"] + [v for _, v in rtl_vecs], capture_output=True, text=True)
        print(res.stdout, flush=True)
        assert res.returncode == 0, f"SSB RTL replay failed:\n{res.stderr}"
        for q, _ in rtl_vecs:
            results[str(q)]["rtl_errors"] = 0

    out_path = os.path.join(RES, "ssb_bank_sf10.json")
    with open(out_path, "w") as f:
        json.dump(results, f, indent=1)
    print(f"ALL 13 SSB BANK SCANS + 4 RTL REPLAYS DONE in {time.time()-t0:.1f}s", flush=True)


if __name__ == "__main__":
    main()
