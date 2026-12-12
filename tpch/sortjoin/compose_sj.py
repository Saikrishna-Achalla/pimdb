#!/usr/bin/env python3
"""End-to-end SF10 times for the sorted-key join (no copied dimension columns), own GPU chains as the engine.
  base     = best GPU-only plan on the same sorted layout [meas, results/gpu/summary_sf10.csv]
  pim      = bank (scan [sim, results/summary.csv] + 27 tCK last read + 2 x 150 ns mode switches)
             + GPU dimension filters + window cut + remainder + 2 hand-off gaps [meas]
  pim_dv   = same with the optional direct-V decoder flag (+200 GE) where simulated
  chain    = customer -> orders -> lineitem all scanned in the bank: pim - (GPU dim + lineitem bank) + chain_total_pim_ms
             (chain_total_pim_ms includes estimated small GPU dimension work; marked estimate)
  gpubm    = same pipeline with the GPU computing the bank's bitmap [meas]
    compose_sj.py -> results/composed_sj.csv"""
import csv, math, os
H = os.path.dirname(os.path.abspath(__file__))
TCK, SW = 0.571e-6, 2 * 150e-6
g = {r["query"]: r for r in csv.DictReader(open(f"{H}/results/gpu/summary_sf10.csv"))}
s = {r["query"]: r for r in csv.DictReader(open(f"{H}/results/summary.csv"))}
f = lambda x: float(x) if x not in ("", None) else None
out = []
for q in ["Q3", "Q4", "Q5", "Q7", "Q7s", "Q10", "Q21", "Q2", "Q20", "Q8", "Q19", "Q17"]:
    G, S = g[q], s[q]; base = f(G["base_best_ms"])
    if q == "Q17":
        out.append(dict(query=q, base_ms=base, pim_ms=base, speedup=1.0, note="no bank step")); continue
    bank = f(S["scan_ms"]) + 27 * TCK + SW
    gpu = f(G["pim_gpu_plus_2gaps_ms"]); pim = bank + gpu
    dv = f(S["scan_ms_dv"]) + 27 * TCK + SW + gpu if f(S["tck_per_step_dv"]) != f(S["tck_per_step"]) else None
    ch = f(S["chain_total_pim_ms"])
    chain = pim - f(G["pim_dim_ms"]) - bank + ch if ch else None
    gb = f(G["gpubm_ms"]) + 2 * f(G["gap_ms"])
    out.append(dict(query=q, base_ms=base, bank_ms=round(bank, 4), gpu_ms=round(gpu, 4), pim_ms=round(pim, 4),
                    speedup=round(base / pim, 3), pim_dv_ms=round(dv, 4) if dv else "", speedup_dv=round(base / dv, 3) if dv else "",
                    chain_ms=round(chain, 4) if chain else "", speedup_chain_est=round(base / chain, 3) if chain else "",
                    gpubm_ms=round(gb, 4), speedup_gpubm=round(base / gb, 3), bank_share=round(gb / pim, 3),
                    survivors=G["survivors"]))
with open(f"{H}/results/composed_sj.csv", "w", newline="") as fh:
    keys = list(out[1].keys()); w = csv.DictWriter(fh, fieldnames=keys, extrasaction="ignore"); w.writeheader(); w.writerows(out)
gm = lambda l: math.exp(sum(map(math.log, l)) / len(l))
for r in out: print(r)
for name, qs in (("join queries Q3 Q4 Q5 Q7 Q10 Q21", ["Q3", "Q4", "Q5", "Q7", "Q10", "Q21"]),
                 ("partsupp Q2 Q20", ["Q2", "Q20"]), ("losses Q8 Q17 Q19", ["Q8", "Q17", "Q19"]),
                 ("all 11 (Q7 exact)", ["Q3", "Q4", "Q5", "Q7", "Q10", "Q21", "Q2", "Q20", "Q8", "Q17", "Q19"])):
    R = [r for r in out if r["query"] in qs]
    print(name, "pim", round(gm([r["speedup"] for r in R]), 3),
          "gpubm", round(gm([r.get("speedup_gpubm", 1.0) for r in R]), 3),
          "bank share", round(gm([r.get("bank_share", 1.0) for r in R]), 3),
          "best of pim/dv/chain", round(gm([max([x for x in (r["speedup"], r.get("speedup_dv") or 0, r.get("speedup_chain_est") or 0)]) for r in R]), 3))
