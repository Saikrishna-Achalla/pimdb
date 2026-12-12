#!/usr/bin/env python3
"""Compose Tier 1 (Sirius Alone vs Sirius + Sieve PIM) across all 22 TPC-H SF10 queries.

Charges per query:
  - pim_ms         = bank_scan_ms [sim] + n_phases * (27*tCK + 2*150ns + 2*GAP_MS)
  - gpu_charges_ms = dict_like_ms + dim_win_ms + survivor_ms + GAP_MS * n_active_kinds
  - remainder_exec_ms = nsys execution window of Sirius on survivor tables
  - Cost gate (uniform, never hand-picked):
      1. Ineligible if no PIM scan (Q13, Q17, Q18) -> gate_pick="gpu", gate_cost_ms=0.0
      2. Rejects offload if any offloaded large table (>=5M rows) has selectivity > 0.25
         (e.g. Q1 at 52.63%) OR if full unfiltered lineitem (60M rows) still remains in base
         tables of the remainder (e.g. Q9, Q21). Charges gate_cost_ms=0.005 ms.
  - With planning: adds original_planning_ms = max(0, sirius_wall_ms - sirius_exec_ms) to both.

Writes:
  /home/sai/cs254_project/results/tpch22_sirius_vs_pim.csv
"""
import csv
import json
import math
import os
import statistics

ROOT = "/home/sai/cs254_project"
F22 = os.path.join(ROOT, "tpch", "full22")
CACHE = os.path.join(F22, "cache")
OUT_CSV = os.path.join(ROOT, "results", "tpch22_sirius_vs_pim.csv")

GAP_MS = json.load(open(os.path.join(ROOT, "ssb", "pim", "results", "ssb_summary.json")))["gap_ms"]
GATE_COST_MS = 0.005


def geomean(xs):
    return math.exp(statistics.mean(math.log(x) for x in xs))


def main():
    sim_all = json.load(open(os.path.join(CACHE, "pim_sim_all22.json")))
    gch_all = json.load(open(os.path.join(CACHE, "gpu_charges_tpch22.json")))
    rem_sql_dir = os.path.join(F22, "sirius_rem", "sql")

    rows = []
    for qnum in range(1, 23):
        qname = f"q{qnum}"
        qlabel = f"Q{qnum}"
        a_dir = os.path.join(F22, "sirius_alone", qname)
        at = json.load(open(os.path.join(a_dir, "timing.json")))
        ag = json.load(open(os.path.join(a_dir, "gpu_span.json")))

        sirius_wall_ms = float(at["median_ms"])
        sirius_exec_ms = float(ag["exec_median_ms"])
        orig_plan_ms = max(0.0, sirius_wall_ms - sirius_exec_ms)
        alone_ok = bool(at["gpu_equals_cpu"])

        qsim = sim_all["queries"][qname]
        eligible = bool(qsim["eligible"])
        n_phases = int(qsim["n_phases"])
        bank_scan_ms = float(qsim["bank_scan_ms"])
        pim_phase_ms = float(qsim["pim_phase_ms"])

        g = gch_all.get(qname, dict(dict_like_ms=0.0, dim_win_ms=0.0, survivor_ms=0.0))
        dict_like_ms = float(g.get("dict_like_ms", 0.0))
        dim_win_ms = float(g.get("dim_win_ms", 0.0))
        survivor_ms = float(g.get("survivor_ms", 0.0))
        active_kinds = sum(1 for v in (dict_like_ms, dim_win_ms, survivor_ms) if v > 0)
        gpu_charges_ms = dict_like_ms + dim_win_ms + survivor_ms + GAP_MS * active_kinds

        if not eligible:
            gate_pick = "gpu"
            gate_cost_ms = 0.0
            rem_exec_ms = sirius_exec_ms
            rem_ok = alone_ok
            pim_exec_ms = sirius_exec_ms
            note = qsim.get("note", "ineligible")
        else:
            r_dir = os.path.join(F22, "sirius_rem", qname)
            rt = json.load(open(os.path.join(r_dir, "timing.json")))
            rg = json.load(open(os.path.join(r_dir, "gpu_span.json")))
            rem_exec_ms = float(rg["exec_median_ms"])
            rem_ok = bool(rt["gpu_equals_cpu"])

            # Uniform 2-rule cost gate:
            # Rule 1: reject if any large offloaded table (>=5M rows) has selectivity > 0.25
            high_sel = any(sc["n_rows"] >= 5_000_000 and sc["sel"] > 0.25 for sc in qsim["scans"])
            # Rule 2: reject if unfiltered full lineitem (60M) still remains in base tables of remainder
            sql_txt = open(os.path.join(rem_sql_dir, f"{qname}.sql")).read()
            full_li_remains = "name='lineitem'" in sql_txt
            gate_cost_ms = GATE_COST_MS
            if high_sel or full_li_remains:
                gate_pick = "gpu"
                pim_exec_ms = sirius_exec_ms + gate_cost_ms
                note = "gate->gpu: " + ("high_sel(>25%)" if high_sel else "full_lineitem_remains")
            else:
                gate_pick = "pim"
                pim_exec_ms = pim_phase_ms + gpu_charges_ms + rem_exec_ms + gate_cost_ms
                note = qsim.get("note", "")

        pim_wall_ms = pim_exec_ms + orig_plan_ms
        sp_exec = sirius_exec_ms / pim_exec_ms
        sp_wall = sirius_wall_ms / pim_wall_ms
        duckdb_ok = alone_ok and rem_ok

        rows.append(dict(
            query=qlabel,
            eligible=eligible,
            gate_pick=gate_pick,
            pim_phases=n_phases,
            sirius_wall_ms=round(sirius_wall_ms, 4),
            sirius_exec_ms=round(sirius_exec_ms, 4),
            original_planning_ms=round(orig_plan_ms, 4),
            bank_scan_ms=round(bank_scan_ms, 4),
            pim_phase_ms=round(pim_phase_ms, 4),
            dict_like_ms=round(dict_like_ms, 4),
            dim_win_ms=round(dim_win_ms, 4),
            survivor_ms=round(survivor_ms, 4),
            gpu_charges_ms=round(gpu_charges_ms, 4),
            remainder_exec_ms=round(rem_exec_ms, 4),
            gate_cost_ms=round(gate_cost_ms, 4),
            sirius_pim_exec_ms=round(pim_exec_ms, 4),
            sirius_pim_wall_ms=round(pim_wall_ms, 4),
            speedup_exec=round(sp_exec, 4),
            speedup_wall=round(sp_wall, 4),
            duckdb_ok=duckdb_ok,
            note=note,
        ))

    os.makedirs(os.path.dirname(OUT_CSV), exist_ok=True)
    with open(OUT_CSV, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    sp_e = [r["speedup_exec"] for r in rows]
    sp_w = [r["speedup_wall"] for r in rows]
    sp_e_off = [r["speedup_exec"] for r in rows if r["gate_pick"] == "pim"]
    sp_w_off = [r["speedup_wall"] for r in rows if r["gate_pick"] == "pim"]
    tot_ae = sum(r["sirius_exec_ms"] for r in rows)
    tot_pe = sum(r["sirius_pim_exec_ms"] for r in rows)
    tot_aw = sum(r["sirius_wall_ms"] for r in rows)
    tot_pw = sum(r["sirius_pim_wall_ms"] for r in rows)
    ok_cnt = sum(1 for r in rows if r["duckdb_ok"])
    print(f"Tier 1 CSV written: {OUT_CSV} ({len(rows)} queries, duckdb_ok={ok_cnt}/22)")
    print(f"  All 22: exec geomean={geomean(sp_e):.3f}x  wall geomean={geomean(sp_w):.3f}x")
    print(f"  Offloaded ({len(sp_e_off)}/22): exec geomean={geomean(sp_e_off):.3f}x  wall geomean={geomean(sp_w_off):.3f}x")
    print(f"  Total exec: {tot_ae:.2f} -> {tot_pe:.2f} ms ({tot_ae/tot_pe:.2f}x) | Total wall: {tot_aw:.2f} -> {tot_pw:.2f} ms ({tot_aw/tot_pw:.2f}x)")


if __name__ == "__main__":
    main()
