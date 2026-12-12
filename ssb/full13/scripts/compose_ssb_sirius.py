#!/usr/bin/env python3
"""Compose SSB SF10 Sirius alone vs Sirius + Sieve (same charges and cost-gate rules as
tpch/full22/scripts/compose_tier1_sirius.py).

  pim_phase_ms      = bank scan [sim] + fixed phase overhead (2 x 150 ns mode switch, last read, hand-offs),
                      from ssb/pim/results/composed_ssb.csv
  gpu_charges_ms    = survivor_ms [meas] + GAP_MS
  remainder_exec_ms = nsys execution window of Sirius on the survivor table
  gate: GPU if an offloaded table of >= 5M records keeps > 25 % of them, or if the full lineorder is still scanned by
        the remainder; else PIM (charged GATE_COST_MS either way)
  with planning: the original query's planning time (Sirius alone wall - exec) is added to both sides.

Writes results/ssb13_sirius_vs_pim.csv
"""
import csv, json, math, os, statistics

ROOT = "/home/sai/cs254_project"
F = os.path.join(ROOT, "ssb", "full13")
OUT = os.path.join(ROOT, "results", "ssb13_sirius_vs_pim.csv")
GAP_MS = json.load(open(os.path.join(ROOT, "ssb", "pim", "results", "ssb_summary.json")))["gap_ms"]
GATE_COST_MS = 0.005
N_LO = 59_986_217


def gm(xs):
    return math.exp(statistics.mean(math.log(x) for x in xs))


def main():
    sim = {r["query"]: r for r in csv.DictReader(open(os.path.join(ROOT, "ssb", "pim", "results", "composed_ssb.csv")))}
    gch = json.load(open(os.path.join(F, "cache", "gpu_charges_ssb.json")))
    man = json.load(open(os.path.join(F, "cache", "rem", "manifest.json")))
    rows = []
    for qn in man:
        ql = "Q" + qn[1:]
        at = json.load(open(os.path.join(F, "sirius_alone", qn, "timing.json")))
        ag = json.load(open(os.path.join(F, "sirius_alone", qn, "gpu_span.json")))
        rt = json.load(open(os.path.join(F, "sirius_rem", qn, "timing.json")))
        rg = json.load(open(os.path.join(F, "sirius_rem", qn, "gpu_span.json")))
        wall, exe = float(at["median_ms"]), float(ag["exec_median_ms"])
        plan = max(0.0, wall - exe)
        pim_phase = float(sim[ql]["pim_phase_ms"])
        bank_scan = float(sim[ql]["bank_scan_ms"])
        surv = float(gch[qn]["survivor_ms"])
        gpu_ch = surv + GAP_MS
        rem = float(rg["exec_median_ms"])
        sel = man[qn]["n_surv"] / N_LO
        high_sel = sel > 0.25
        rem_sql = open(os.path.join(F, "sirius_rem", "sql", f"{qn}.sql")).read()
        full_lo = "name='lineorder'" in rem_sql
        if high_sel or full_lo:
            pick, pim_exec = "gpu", exe + GATE_COST_MS
        else:
            pick, pim_exec = "pim", pim_phase + gpu_ch + rem + GATE_COST_MS
        pim_wall = pim_exec + plan
        rows.append(dict(query=ql, gate_pick=pick, selectivity=round(sel, 6), sirius_wall_ms=round(wall, 4),
                         sirius_exec_ms=round(exe, 4), original_planning_ms=round(plan, 4),
                         bank_scan_ms=round(bank_scan, 4), pim_phase_ms=round(pim_phase, 4),
                         survivor_ms=round(surv, 4), gpu_charges_ms=round(gpu_ch, 4), remainder_exec_ms=round(rem, 4),
                         gate_cost_ms=GATE_COST_MS, sirius_pim_exec_ms=round(pim_exec, 4),
                         sirius_pim_wall_ms=round(pim_wall, 4), speedup_exec=round(exe / pim_exec, 4),
                         speedup_wall=round(wall / pim_wall, 4),
                         duckdb_ok=bool(at["gpu_equals_cpu"]) and bool(rt["gpu_equals_cpu"])))
    with open(OUT, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
    off = [r for r in rows if r["gate_pick"] == "pim"]
    print(f"{OUT}: {len(rows)} queries, duckdb_ok={sum(r['duckdb_ok'] for r in rows)}/{len(rows)}, offloaded {len(off)}")
    print(f"  with planning: geomean {gm([r['speedup_wall'] for r in rows]):.3f}x  "
          f"total {sum(r['sirius_wall_ms'] for r in rows):.1f} -> {sum(r['sirius_pim_wall_ms'] for r in rows):.1f} ms")
    print(f"  execution only: geomean {gm([r['speedup_exec'] for r in rows]):.3f}x")


if __name__ == "__main__":
    main()
