#!/usr/bin/env python3
"""Offload gate + end-to-end composer for all 13 SSB SF10 queries.

Uses ONLY:
  - table-level min/max statistics of lineorder columns (no zone maps, no query names)
  - deterministic bank command plan from common/pim_compiler.py
  - GPU calibration rates from tpch/sortjoin/r2/results/gpu/r2_chains.csv (not fitted on SSB!)

Charges per PIM phase:
  bank_scan [sim] + 27 tCK read latency + 2 x 150 ns mode switch + 2 x measured hand-off gap
  + GPU remainder [meas] + gate runtime [meas, Python median of 200].

Outputs:
  ssb/pim/results/composed_ssb.csv
  ssb/pim/results/gate_ssb.json
  ssb/pim/results/ssb_summary.json
"""
import csv
import json
import math
import os
import statistics
import sys
import time

import numpy as np

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tpch", "sortjoin", "r2"))
sys.path.insert(0, os.path.join(ROOT, "ssb", "pim"))

from common import pim_compiler as pc  # noqa: E402
import gate_r2 as G  # noqa: E402
import run_ssb as RS  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(HERE, "cache", "sf10")
RES = os.path.join(HERE, "results")

COL_BYTES = dict(orderdate=2, discount=1, quantity=1, custkey=4, suppkey=4, partkey=4)
REFRESH = 1.115
TCK_MS = pc.TCK_NS * 1e-6
PHASE_MS = pc.READ_LAT * TCK_MS + pc.SWITCH_MS


def load_gpu_medians():
    runs = {}
    gaps = []
    for r in (1, 2, 3):
        p = os.path.join(RES, "gpu", f"ssb_run{r}.csv")
        for row in csv.DictReader(open(p)):
            assert row["result_ok"] == "1" and row["bm_match"] == "1", f"check failed in {p}: {row}"
            if row["query"] == "ALL" and row["variant"] == "gap":
                gaps.append(float(row["total_ms"]))
            else:
                runs.setdefault((row["query"], row["variant"]), []).append(float(row["total_ms"]))
    med = {k: statistics.median(v) for k, v in runs.items()}
    return med, statistics.median(gaps)


def load_table_minmax():
    lo = np.load(os.path.join(CACHE, "lo.npz"))
    mm = {}
    for c in COL_BYTES:
        a = lo[c]
        mm[c] = (int(a.min()), int(a.max()))
    return mm, int(len(lo["orderdate"]))


def extract_predicates(ops):
    """Extract per-column range unions from a compiled op list (no query names)."""
    groups = {}
    for o in ops:
        if o["k"] == "PCMP":
            c = o["col"]
            bits, sgn = o["bits"], o.get("sgn", 1)
            lo = pc.tmin(bits, sgn) if o.get("lo") is None else o["lo"]
            hi = pc.tmax(bits, sgn) if o.get("hi") is None else o["hi"]
            groups.setdefault(c, []).append((lo, hi))
    return groups


def estimate_query(ops, tiles, ntiles, N, mm, C, gap):
    """Generic cost model comparing GPU-only filter vs PIM bank filter (no query names)."""
    L, BW = C["L"], C["BW"]
    groups = extract_predicates(ops)
    # Per-column selectivity from table-level min/max (uniform assumption)
    sels = {}
    for c, rngs in groups.items():
        a, b = mm[c]
        span = b - a + 1
        frac = 0.0
        for lo, hi in rngs:
            ov = max(0, min(hi, b) - max(lo, a) + 1)
            frac += ov / span
        sels[c] = min(1.0, frac)

    s_all = 1.0
    for f in sels.values():
        s_all *= f
    surv_all = s_all * N

    def g_rate(w):
        return C["g1"] if w == 1 else (C["g2"] if w == 2 else C["g4"])

    # GPU Plan A: full scan of every predicate column (counting multi-range passes) + select_mask
    n_passes = sum(len(rngs) for rngs in groups.values())
    scan_bytes = sum(len(rngs) * N * COL_BYTES[c] for c, rngs in groups.items())
    gpu_A = n_passes * L + scan_bytes / BW + (L + N / 8 / BW + surv_all * C["sel"])

    # GPU Plan B: pick best first column j, select_mask, gather remaining predicate columns & filter
    gpu_B = float("inf")
    cols = list(groups.keys())
    if len(cols) >= 2:
        for j in cols:
            sj = sels[j]
            xj = sj * N
            rem_cols = [c for c in cols if c != j]
            first_scan = len(groups[j]) * (L + N * COL_BYTES[j] / BW) + (L + N / 8 / BW + xj * C["sel"])
            rest = sum(L + xj * g_rate(COL_BYTES[c]) + len(groups[c]) * (L + xj * COL_BYTES[c] / BW) for c in rem_cols)
            rest += L + xj / 8 / BW + surv_all * C["sel"] + L + surv_all * C["g4"]
            gpu_B = min(gpu_B, first_scan + rest)

    gpu_est = min(gpu_A, gpu_B)

    # PIM filter cost: deterministic bank plan formula (same as gate_r2.py) + phase overhead + select_mask on bitmap
    steps_all, _ = pc.sj.steps_per_channel(N)
    base_row = [t * max(steps_all) for t in range(ntiles)]
    comp = pc.compile_channel(ops, tiles, base_row, 2, ones=True, early=True)
    st = comp["per_step"][-1]
    seq = [x[1] for x in st if x[0] in ("PCMP", "PALU")]
    rows = sum(1 for i, r in enumerate(seq) if i == 0 or r != seq[i - 1])
    tck_step = REFRESH * (4 * (len(seq) - rows) + 64 * rows)
    bank_est = max(steps_all) * tck_step * TCK_MS
    pim_est = bank_est + PHASE_MS + 2 * gap + (L + N / 8 / BW + surv_all * C["sel"])

    return dict(
        gpu_est_ms=gpu_est,
        pim_est_ms=pim_est,
        pick="pim" if pim_est < gpu_est else "gpu",
        est_sel=s_all,
        bank_est_ms=bank_est,
        rows_est=rows,
    )


def geomean(vals):
    return math.exp(sum(math.log(v) for v in vals) / len(vals))


def main():
    L = json.load(open(os.path.join(RES, "layout_sf10.json")))
    bank = json.load(open(os.path.join(RES, "ssb_bank_sf10.json")))
    med, gap_ssb = load_gpu_medians()
    C = G.cal()  # calibrated on TPC-H calib chains (not fitted on SSB)
    gap = max(gap_ssb, C["gap"])  # conservative max of measured gaps
    mm, N = load_table_minmax()
    tiles = {k: tuple(v) for k, v in L["tiles"].items()}
    ntiles = L["ntiles"]
    plans = RS.build_plans(L)

    rows_out = []
    gate_out = {}
    for q in (11, 12, 13, 21, 22, 23, 31, 32, 33, 34, 41, 42, 43):
        qtag = f"Q{q}"
        ops = plans[q]
        # Time the gate (Python, median of 200 calls; pre-compiled plan cached as in gate_r2)
        g_res = estimate_query(ops, tiles, ntiles, N, mm, C, gap)
        # Measure pure arithmetic gate time (excluding compile_channel plan caching, as in gate_r2)
        groups = extract_predicates(ops)
        ts = []
        for _ in range(200):
            t0 = time.perf_counter()
            s_all = 1.0
            for c, rngs in groups.items():
                a, b = mm[c]
                span = b - a + 1
                s_all *= min(1.0, sum(max(0, min(hi, b) - max(lo, a) + 1) / span for lo, hi in rngs))
            _ = s_all * N
            ts.append((time.perf_counter() - t0) * 1e3)
        gate_ms = statistics.median(ts)
        g_res["gate_cost_ms"] = round(gate_ms, 5)
        gate_out[qtag] = g_res

        # Best fair GPU-only baseline across all measured plans for this query
        base_cands = {v: ms for (qq, v), ms in med.items() if qq == qtag and v.startswith("base_")}
        best_base_plan, base_ms = min(base_cands.items(), key=lambda kv: kv[1])
        gpubm_ms = med[(qtag, "base_A")] + 2 * gap  # GPU-built bitmap (bitmask all) + 2 gaps
        rem_ms = med[(qtag, "pim_rem")]
        scan_ms = bank[str(q)]["sim"]["scan_ms"]
        pim_phase_ms = scan_ms + PHASE_MS + 2 * gap
        pim_total_ms = pim_phase_ms + rem_ms

        pick = g_res["pick"]
        gated_ms = (pim_total_ms if pick == "pim" else base_ms) + gate_ms
        oracle_ms = min(pim_total_ms, base_ms)

        rows_out.append(dict(
            query=qtag,
            flight=q // 10,
            survivors=bank[str(q)]["survivors"],
            selectivity=bank[str(q)]["selectivity"],
            rows_per_step=bank[str(q)]["sim"]["rows_per_step"],
            tck_per_step=round(bank[str(q)]["sim"]["tck_per_step"], 1),
            bank_scan_ms=round(scan_ms, 4),
            pim_phase_ms=round(pim_phase_ms, 4),
            rem_ms=round(rem_ms, 4),
            pim_total_ms=round(pim_total_ms, 4),
            base_ms=round(base_ms, 4),
            base_plan=best_base_plan,
            base_A_ms=round(med[(qtag, "base_A")], 4),
            gpubm_ms=round(gpubm_ms, 4),
            gate_pick=pick,
            gate_cost_ms=round(gate_ms, 5),
            gated_ms=round(gated_ms, 4),
            sp_pim=round(base_ms / pim_total_ms, 3),
            sp_gated=round(base_ms / gated_ms, 3),
            sp_oracle=round(base_ms / oracle_ms, 3),
            bank_share=round(gpubm_ms / pim_total_ms, 3),
        ))

    with open(os.path.join(RES, "composed_ssb.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows_out[0].keys()))
        w.writeheader()
        w.writerows(rows_out)
    json.dump(gate_out, open(os.path.join(RES, "gate_ssb.json"), "w"), indent=1)

    summary = dict(
        gap_ms=round(gap, 4),
        phase_fixed_ms=round(PHASE_MS + 2 * gap, 4),
        geomean_all13=dict(
            sp_pim=round(geomean([r["sp_pim"] for r in rows_out]), 3),
            sp_gated=round(geomean([r["sp_gated"] for r in rows_out]), 3),
            sp_oracle=round(geomean([r["sp_oracle"] for r in rows_out]), 3),
            bank_share=round(geomean([r["bank_share"] for r in rows_out]), 3),
        ),
        by_flight={
            f"F{fl}": dict(
                sp_pim=round(geomean([r["sp_pim"] for r in rows_out if r["flight"] == fl]), 3),
                sp_gated=round(geomean([r["sp_gated"] for r in rows_out if r["flight"] == fl]), 3),
                bank_share=round(geomean([r["bank_share"] for r in rows_out if r["flight"] == fl]), 3),
            )
            for fl in (1, 2, 3, 4)
        },
        gate_picks={r["query"]: r["gate_pick"] for r in rows_out},
        total_base_ms=round(sum(r["base_ms"] for r in rows_out), 4),
        total_pim_ms=round(sum(r["pim_total_ms"] for r in rows_out), 4),
        total_gated_ms=round(sum(r["gated_ms"] for r in rows_out), 4),
    )
    json.dump(summary, open(os.path.join(RES, "ssb_summary.json"), "w"), indent=1)

    print(f"{'Q':4s} {'Surv%':>7s} {'Base':>7s} {'Plan':12s} {'Bank':>7s} {'Rem':>7s} {'PIM':>7s} {'SpPIM':>6s} {'Gate':>5s} {'SpGate':>6s} {'BkSh':>6s}")
    for r in rows_out:
        print(f"{r['query']:4s} {100*r['selectivity']:6.3f}% {r['base_ms']:7.4f} {r['base_plan']:12s} "
              f"{r['bank_scan_ms']:7.4f} {r['rem_ms']:7.4f} {r['pim_total_ms']:7.4f} "
              f"{r['sp_pim']:5.2f}x {r['gate_pick']:>5s} {r['sp_gated']:5.2f}x {r['bank_share']:5.2f}x")
    print("\nSummary:", json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
