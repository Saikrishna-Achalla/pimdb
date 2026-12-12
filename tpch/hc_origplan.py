#!/usr/bin/env python3
"""Headline basis (user, 2026-12-04): Sirius + PIM is charged the ORIGINAL query's planning time, not the remainder's.
  total = Sirius + PIM without planning (PIM + gaps + gather + gate + remainder GPU window)
          + (Sirius alone wall - Sirius alone GPU window)
    hc_origplan.py [in=results/hc/composed_final_r10_15.csv] -> results/hc/composed_final_r10_15_origplan.csv"""
import csv, math, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
src = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "results/hc/composed_final_r10_15.csv")
rs = list(csv.DictReader(open(src)))
w = {r["query"]: r for r in rs if r["timing"] == "with_planning"}
n = {r["query"]: r for r in rs if r["timing"] == "no_planning"}
out, sp = [], []
for q in w:
    base_w, base_n = float(w[q]["sirius_ms"]), float(n[q]["sirius_ms"])
    plan = base_w - base_n
    tot = float(n[q]["sirius_pim_ms"]) + plan
    s = base_w / tot
    sp.append(s)
    out.append(dict(query=q, sirius_alone_ms=base_w, original_planning_ms=round(plan, 3),
                    sirius_pim_no_planning_ms=float(n[q]["sirius_pim_ms"]), sirius_pim_ms=round(tot, 3),
                    speedup=round(s, 3)))
dst = src.replace(".csv", "_origplan.csv")
with open(dst, "w", newline="") as fh:
    wr = csv.DictWriter(fh, fieldnames=list(out[0])); wr.writeheader(); wr.writerows(out)
for r in out: print(r)
print("geomean", round(math.exp(sum(map(math.log, sp)) / len(sp)), 3), "->", dst)
