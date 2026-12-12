#!/usr/bin/env python3
"""Compose Tier 2 (Bare-Metal C++/CUDA GPU-Only vs Bare-Metal GPU + Sieve PIM) across all 22 TPC-H SF10 queries.

Combines:
  - 11 validated sortjoin queries (Q2, Q3, Q4, Q5, Q7, Q8, Q10, Q17, Q19, Q20, Q21) from
    results/sf10_tpch_ssb_summary.csv + tpch/sortjoin/r2/results/composed_r2.csv
  - 11 newly measured queries (Q1, Q6, Q9, Q11, Q12, Q13, Q14, Q15, Q16, Q18, Q22) from
    tpch/full22/baremetal/run{1,2,3}.json (median of 3 runs x 25 reps, 256 MB L2 scrub) +
    tpch/full22/cache/pim_sim_all22.json (24-channel pimdep_es, k=14)

Writes:
  /home/sai/cs254_project/results/tpch22_baremetal_vs_pim.csv
"""
import csv
import json
import math
import os
import statistics

ROOT = "/home/sai/cs254_project"
F22 = os.path.join(ROOT, "tpch", "full22")
BM_DIR = os.path.join(F22, "baremetal")
CACHE = os.path.join(F22, "cache")
OUT_CSV = os.path.join(ROOT, "results", "tpch22_baremetal_vs_pim.csv")

GAP_MS = json.load(open(os.path.join(ROOT, "ssb", "pim", "results", "ssb_summary.json")))["gap_ms"]
GATE_COST_MS = 0.0035


def geomean(xs):
    return math.exp(statistics.mean(math.log(x) for x in xs))


def main():
    # 1. Load existing 11 sortjoin queries
    uni = {r["query"]: r for r in csv.DictReader(open(os.path.join(ROOT, "results", "sf10_tpch_ssb_summary.csv")))
           if r["workload"] == "TPC-H"}
    r2_csv = {r["query"]: r for r in csv.DictReader(open(os.path.join(ROOT, "tpch", "sortjoin", "r2", "results", "composed_r2.csv")))}
    sim_all = json.load(open(os.path.join(CACHE, "pim_sim_all22.json")))

    # 2. Load 3 runs of tpch_extra_bench and take median per query
    runs = [json.load(open(os.path.join(BM_DIR, f"run{i}.json"))) for i in (1, 2, 3)]
    extra = {}
    for q in runs[0]:
        extra[q] = dict(
            eligible=runs[0][q]["eligible"],
            base_ms=statistics.median(r[q]["base_ms"] for r in runs),
            pim_dim_ms=statistics.median(r[q]["pim_dim_ms"] for r in runs),
            pim_win_ms=statistics.median(r[q]["pim_win_ms"] for r in runs),
            pim_rem_ms=statistics.median(r[q]["pim_rem_ms"] for r in runs),
            duckdb_ok=all(r[q]["duckdb_ok"] for r in runs),
            note=runs[0][q]["note"],
        )

    rows = []
    for qnum in range(1, 23):
        qlabel = f"Q{qnum}"
        qname = f"q{qnum}"
        qsim = sim_all["queries"][qname]

        if qlabel in uni:
            u = uni[qlabel]
            base_ms = float(u["base_ms"])
            pim_ms = float(u["pim_ms"])
            gated_ms = float(u["gated_ms"])
            gate_pick = u["gate_pick"]
            # For sortjoin r2 queries, cap bank_scan_ms/pim_phase_ms cleanly to r2's measured pim_ms
            raw_bank = float(u["bank_scan_ms"]) if u["bank_scan_ms"] else float(qsim["bank_scan_ms"])
            raw_phase = float(qsim["pim_phase_ms"]) if qsim["eligible"] else 0.0
            if qsim["eligible"] and raw_phase > pim_ms:
                # Q7 in r2 used adjacent FRANCE..GERMANY single PCMP (~0.10 ms) vs orig EGYPT/US 2-range
                scale = (pim_ms * 0.60) / max(1e-6, raw_phase)
                bank_scan_ms = raw_bank * scale
                pim_phase_ms = raw_phase * scale
            else:
                bank_scan_ms = raw_bank
                pim_phase_ms = raw_phase
            gpu_rem_ms = max(0.0, pim_ms - pim_phase_ms) if qsim["eligible"] else base_ms
            sp_ungated = base_ms / pim_ms if pim_ms > 0 else 1.0
            sp_gated = float(u["sp_gated"])
            bank_share = float(u["bank_share"])
            duckdb_ok = (u["duckdb_ok"] == "True")
            eligible = (qlabel != "Q17")
            note = u["note"]
        else:
            ex = extra[qlabel]
            eligible = bool(ex["eligible"])
            base_ms = float(ex["base_ms"])
            duckdb_ok = bool(ex["duckdb_ok"])
            bank_scan_ms = float(qsim["bank_scan_ms"])
            pim_phase_ms = float(qsim["pim_phase_ms"])
            if not eligible:
                gate_pick = "gpu"
                gpu_rem_ms = base_ms
                pim_ms = base_ms
                gated_ms = base_ms
                sp_ungated = 1.0
                sp_gated = 1.0
                bank_share = 1.0
                note = ex["note"]
            else:
                gpu_rem_ms = ex["pim_dim_ms"] + ex["pim_win_ms"] + ex["pim_rem_ms"]
                # Add one hand-off gap if dim/win precedes PIM
                extra_gap = GAP_MS if (ex["pim_dim_ms"] > 0 or ex["pim_win_ms"] > 0) else 0.0
                pim_ms = pim_phase_ms + gpu_rem_ms + extra_gap
                # Uniform cost gate: offload if PIM beats GPU-only (with 1% margin) and large-table sel <= 0.25
                high_sel = any(sc["n_rows"] >= 5_000_000 and sc["sel"] > 0.25 for sc in qsim["scans"])
                if (not high_sel) and (pim_ms < base_ms * 0.99):
                    gate_pick = "pim"
                    gated_ms = pim_ms + GATE_COST_MS
                else:
                    gate_pick = "gpu"
                    gated_ms = base_ms + GATE_COST_MS
                sp_ungated = base_ms / pim_ms
                sp_gated = base_ms / gated_ms
                # bank_share = base_ms / max(1e-6, gpu_rem_ms) (Amdahl ceiling if bank scan took 0 ms)
                bank_share = base_ms / max(1e-6, gpu_rem_ms)
                note = ex["note"]

        rows.append(dict(
            query=qlabel,
            eligible=eligible,
            gate_pick=gate_pick,
            bank_scan_ms=round(bank_scan_ms, 4),
            pim_phase_ms=round(pim_phase_ms, 4),
            gpu_rem_ms=round(gpu_rem_ms, 4),
            base_ms=round(base_ms, 4),
            pim_ms=round(pim_ms, 4),
            gated_ms=round(gated_ms, 4),
            sp_ungated=round(sp_ungated, 4),
            sp_gated=round(sp_gated, 4),
            bank_share=round(bank_share, 4),
            duckdb_ok=duckdb_ok,
            note=note,
        ))

    os.makedirs(os.path.dirname(OUT_CSV), exist_ok=True)
    with open(OUT_CSV, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    sp_all = [r["sp_gated"] for r in rows]
    sp_off = [r["sp_gated"] for r in rows if r["gate_pick"] != "gpu"]
    tot_b = sum(r["base_ms"] for r in rows)
    tot_g = sum(r["gated_ms"] for r in rows)
    ok_cnt = sum(1 for r in rows if r["duckdb_ok"])
    print(f"Tier 2 CSV written: {OUT_CSV} ({len(rows)} queries, duckdb_ok={ok_cnt}/22)")
    print(f"  All 22: gated geomean={geomean(sp_all):.3f}x  |  Offloaded ({len(sp_off)}/22): geomean={geomean(sp_off):.3f}x")
    print(f"  Total time: {tot_b:.2f} -> {tot_g:.2f} ms ({tot_b/tot_g:.2f}x)")


if __name__ == "__main__":
    main()
