#!/usr/bin/env python3
"""Answers to the reviewer's questions 1 and 2 (pim_exploration/notes/29_bank_share.md), from existing results only.
  Q1: Sirius + GPU-built bitmap = Sirius + PIM (hill-climb final, hc/composed_final_r10_15*.csv) with the bank's time
      (pim_ms) replaced by the measured GPU cmp_mask kernels of the same predicates (own chain plan A, gpu_q*_sf10.log).
  Q2: own chain + current PU = bank (bb_q*_sf10.json scan + 27 tCK read latency + 2 x 150 ns mode switch)
      + 2 hand-off gaps + the own chain's kernels after the filter (base_ms - GPU filter kernels).
    bank_share.py -> prints both tables"""
import csv, json, math, os
R = os.path.join(os.path.dirname(os.path.abspath(__file__)), "results")
TCK, SW = 0.571e-6, 2 * 150e-6
GFIL = {1: [0.2196], 6: [0.2176, 0.1106, 0.1044], 12: [0.1168, 0.1126, 0.2048], 14: [0.2176], 15: [0.2181],
        19: [0.1172, 0.1130, 0.1044, 0.1025, 0.1084]}       # plan A cmp_mask ops, from results/gpu_q*_sf10.log
gm = lambda l: math.exp(sum(map(math.log, l)) / len(l))
n = {r["query"]: r for r in csv.DictReader(open(f"{R}/hc/composed_final_r10_15.csv")) if r["timing"] == "no_planning"}
o = {r["query"]: r for r in csv.DictReader(open(f"{R}/hc/composed_final_r10_15_origplan.csv"))}
g = {"wp": [], "wg": [], "np": [], "ng": []}
print("Q1: Sirius + bank bitmap vs Sirius + GPU-built bitmap")
for q in GFIL:
    Q, gf = f"Q{q}", sum(GFIL[q])
    if "not offloaded" in n[Q]["remainder_case"]:
        print(Q, "not offloaded: 1.00x"); [g[k].append(1.0) for k in g]; continue
    pim, bw, bn = float(n[Q]["pim_ms"]), float(o[Q]["sirius_alone_ms"]), float(n[Q]["sirius_ms"])
    wp, npp = float(o[Q]["sirius_pim_ms"]), float(o[Q]["sirius_pim_no_planning_ms"])
    wg, ng = wp - pim + gf, npp - pim + gf
    for k, v in (("wp", bw / wp), ("wg", bw / wg), ("np", bn / npp), ("ng", bn / ng)): g[k].append(v)
    print(f"{Q} bank {pim:.3f} gpu {gf:.3f} | with planning {bw/wp:.2f}x vs {bw/wg:.2f}x | no planning {bn/npp:.2f}x vs {bn/ng:.2f}x")
print("geomean", {k: round(gm(v), 3) for k, v in g.items()})
print("\nQ2: own chain alone vs own chain + current PU")
l = []
for q in GFIL:
    r = next(csv.DictReader(open(f"{R}/gpu_q{q}_sf10.csv"))); base, gap = float(r["base_ms"]), float(r["gap_ms"])
    b = json.load(open(f"{R}/bb_q{q}_sf10.json")); pim = b["scan_ms"] + 27 * TCK + SW
    rest = base - sum(GFIL[q]); tot = pim + 2 * gap + rest; l.append(base / tot)
    print(f"Q{q} own {base:.3f} filter {sum(GFIL[q]):.3f} rest {rest:.3f} | +PU {tot:.3f} -> {base/tot:.2f}x "
          f"({100*b['selected']/b['n']:.2f}% pass)")
print("geomean", round(gm(l), 3), "without Q1", round(gm(l[1:]), 3))
