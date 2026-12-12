#!/usr/bin/env python3
"""Compose Phase 1 TPC-H Q2 & Q20 results (with sorted p_name/p_type dict codes + gate_r2 cost model)."""
import csv
import json
import math
import os
import statistics
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
SJD = os.path.join(ROOT, "tpch", "sortjoin")
R2D = os.path.join(SJD, "r2")
sys.path.insert(0, SJD)
sys.path.insert(0, R2D)

import sj  # noqa: E402
import gate_r2 as G  # noqa: E402


def med3(vals):
    return round(statistics.median(vals), 4)


def main():
    p1 = json.load(open(os.path.join(SJD, "results", "part_dict_phase1.json")))
    r2_rows = {r["query"]: r for r in csv.DictReader(open(os.path.join(R2D, "results", "composed_r2.csv")))}
    # Load 3 runs of q20_dict_bench
    runs = {}
    for r in (1, 2, 3):
        for row in csv.DictReader(open(os.path.join(SJD, "results", "phase1_gpu", f"run{r}", "q20_dict.csv"))):
            k = (row["query"], row["variant"])
            runs.setdefault(k, []).append(float(row["total_ms"]))
            assert row["result_ok"] == "1", row
    m = {k: statistics.median(v) for k, v in runs.items()}

    C = G.cal()
    gap = C["gap"]  # 0.0061 ms
    PHASE_MS = G.PHASE_MS  # 27 tCK + 2*150 ns = 0.000315 ms

    # Existing r2 bank scans for Q2 / Q20 partsupp & Q20L lineitem
    es_q2_ps = json.load(open(os.path.join(R2D, "results", "es_q2_ps.json")))["spread_lc"]["after"]["scan_ms"]
    es_q20_ps = json.load(open(os.path.join(R2D, "results", "es_q20_ps.json")))["spread_lc"]["after"]["scan_ms"]
    es_q20_li = json.load(open(os.path.join(R2D, "results", "es_q20L_li.json")))["spread_lc"]["after"]["scan_ms"]

    q2_part_scan = p1["q2_part"]["sim"]["scan_ms"]
    q20_part_scan = p1["q20_part"]["sim"]["scan_ms"]

    # Gate cost model (same formula as gate_r2.py: compare GPU part dim filter vs PIM part phase)
    L, BW = C["L"], C["BW"]
    NP = 2_000_000
    # Q2: p_size (1 B) + p_type (1 B) on GPU vs part bank scan (1 phase)
    q2_part_gpu_est = (L + NP * 1 / BW) + (L + NP * 1 / BW)
    q2_part_pim_est = q2_part_scan + PHASE_MS + 2 * gap  # note: window cut is needed either way if partsupp is in bank
    # Q20: p_name_code (4 B, sorted dict) on GPU vs part bank scan (1 phase)
    q20_part_gpu_est = L + NP * 4 / BW
    q20_part_pim_est = q20_part_scan + PHASE_MS + 2 * gap

    # Measured GPU dim + end-to-end totals
    q2_r2 = r2_rows["Q2"]
    q2_base = float(q2_r2["base_ms"])         # 0.2481 ms (already uses int8 p_type in_set8)
    q2_pim_gpu_part = float(q2_r2["pim_ms"])  # 0.2404 ms (GPU part dim 0.015 ms + partsupp bank)
    # Replacing GPU part dim (0.015 ms from sjgpu summary) with part bank phase:
    q2_gpu_dim_meas = 0.0150
    q2_pim_bank_part = q2_pim_gpu_part - q2_gpu_dim_meas + (q2_part_scan + PHASE_MS + 2 * gap)

    q20_base_fair = min(m[("Q20D", "base_O")], m[("Q20D", "base_W_suppfirst")], m[("Q20DL", "gpubm")])
    q20_dim_meas = m[("Q20D", "pim_dim")]
    q20_win_meas = m[("Q20D", "pim_win")]
    q20_rem_meas = m[("Q20DL", "pim_rem")]
    q20_gpubm_meas = m[("Q20DL", "gpubm")] + 4 * gap  # 2 bank scans replaced by GPU

    # Q20 PIM (GPU part filter + partsupp bank + lineitem bank)
    q20_pim_2scan = q20_dim_meas + q20_win_meas + (es_q20_ps + PHASE_MS + 2 * gap) + \
        (es_q20_li + PHASE_MS + 2 * gap) + q20_rem_meas
    # Q20 chained (part bank + partsupp bank + lineitem bank)
    q20_pim_3scan = (q20_part_scan + PHASE_MS + 2 * gap) + q20_win_meas + \
        (es_q20_ps + PHASE_MS + 2 * gap) + (es_q20_li + PHASE_MS + 2 * gap) + q20_rem_meas

    out = dict(
        gap_ms=round(gap, 4),
        phase_fixed_ms=round(PHASE_MS + 2 * gap, 4),
        Q2=dict(
            base_ms=round(q2_base, 4),
            gpu_part_dim_meas_ms=q2_gpu_dim_meas,
            bank_part_phase_ms=round(q2_part_scan + PHASE_MS + 2 * gap, 4),
            gate_part_gpu_est_ms=round(q2_part_gpu_est, 4),
            gate_part_pim_est_ms=round(q2_part_pim_est, 4),
            gate_part_pick="gpu" if q2_part_gpu_est <= q2_part_pim_est else "pim",
            pim_gpu_part_ms=round(q2_pim_gpu_part, 4),
            pim_bank_part_ms=round(q2_pim_bank_part, 4),
            r2_overall_gate_pick=q2_r2["gate_pick"],
            sp_pim_gpu_part=round(q2_base / q2_pim_gpu_part, 3),
            sp_pim_bank_part=round(q2_base / q2_pim_bank_part, 3),
        ),
        Q20=dict(
            old_raw_p_name_dim_ms=0.129,
            old_raw_base_ms=float(r2_rows["Q20"]["base_ms"]),
            fair_sorted_dict_base_ms=round(q20_base_fair, 4),
            fair_base_plan="Q20D:base_O",
            gpu_part_dim_meas_ms=round(q20_dim_meas, 4),
            bank_part_phase_ms=round(q20_part_scan + PHASE_MS + 2 * gap, 4),
            gate_part_gpu_est_ms=round(q20_part_gpu_est, 4),
            gate_part_pim_est_ms=round(q20_part_pim_est, 4),
            gate_part_pick="gpu" if q20_part_gpu_est <= q20_part_pim_est else "pim",
            pim_2scan_gpu_part_ms=round(q20_pim_2scan, 4),
            pim_3scan_bank_part_ms=round(q20_pim_3scan, 4),
            gpubm_fair_ms=round(q20_gpubm_meas, 4),
            sp_pim_2scan=round(q20_base_fair / q20_pim_2scan, 3),
            sp_pim_3scan=round(q20_base_fair / q20_pim_3scan, 3),
            bank_share_2scan=round(q20_gpubm_meas / q20_pim_2scan, 3),
        ),
    )
    out_path = os.path.join(SJD, "results", "phase1_composed.json")
    json.dump(out, open(out_path, "w"), indent=1)
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
