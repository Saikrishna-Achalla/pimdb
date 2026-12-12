#!/usr/bin/env python3
"""Figures for NOTES.md: plots/fig_hillclimb.png (tCK per step per command variant) and plots/fig_scan.png (scan time
per query: sorted-key join without / with the direct-V flag, the same scan without the join word, and the
denormalized plan).   plot.py"""
import csv, os
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
R = os.path.join(HERE, "results")
P = os.path.join(HERE, "plots")
os.makedirs(P, exist_ok=True)

hc = list(csv.DictReader(open(os.path.join(R, "hillclimb.csv"))))
qs = ["Q3", "Q4", "Q5", "Q7", "Q7s", "Q8", "Q10", "Q21", "Q2", "Q20"]
vs = [("base", "as in notes/26"), ("batch_cs", "+ windows first"), ("batch_ones", "+ all-AND step"),
      ("spread", "+ windows spread"), ("spread_lc", "+ low-byte copies"), ("direct_lc", "+ direct-V flag (hw)"),
      ("lanes8", "8 lanes, 32-bit rank (hw)")]
val = {(h["query"], h["variant"]): float(h["tck_per_step"]) for h in hc}
fig, ax = plt.subplots(figsize=(11, 4.2))
w = 0.8 / len(vs)
cols = ["#9e9e9e", "#bdbdbd", "#90caf9", "#42a5f5", "#1565c0", "#2e7d32", "#ef6c00"]
for i, (v, lab) in enumerate(vs):
    x = np.arange(len(qs)) + (i - len(vs) / 2 + 0.5) * w
    ax.bar(x, [val.get((q, v), 0) for q in qs], w, label=lab, color=cols[i])
ax.set_xticks(np.arange(len(qs)), qs)
ax.set_ylabel("tCK per step (slowest channel)")
ax.set_title("Command variants, simulated (Ramulator 2.1 GDDR7_PIM, 24 channels, SF10)")
ax.legend(ncol=4, fontsize=8, loc="upper left")
ax.grid(axis="y", alpha=0.3)
fig.tight_layout()
fig.savefig(os.path.join(P, "fig_hillclimb.png"), dpi=130)

sm = {r["query"]: r for r in csv.DictReader(open(os.path.join(R, "summary.csv")))}
qs2 = ["Q3", "Q4", "Q5", "Q7", "Q7s", "Q8", "Q10", "Q19", "Q21", "Q2", "Q20"]
steps = {"lineitem": 611, "partsupp": 82}


def tck2ms(t, tab):
    return float(t) * steps[tab] * 0.571e-6 if t not in ("", None) else 0


series = [("scan_ms", "sorted-key join (no new hardware)", "#1565c0"),
          ("scan_ms_dv", "+ direct-V flag", "#2e7d32"),
          ("nojoin", "same scan without the join word", "#9e9e9e"),
          ("denorm", "denormalized plan (copied codes)", "#ef6c00")]
fig, ax = plt.subplots(figsize=(11, 4.2))
w = 0.2
for i, (k, lab, c) in enumerate(series):
    ys = []
    for q in qs2:
        r = sm[q]
        if k == "nojoin":
            ys.append(tck2ms(r["nojoin_tck_per_step"], r["table"]))
        elif k == "denorm":
            ys.append(tck2ms(r["denorm_tck_per_step"], r["table"]))
        else:
            ys.append(float(r[k]) if r[k] else 0)
    x = np.arange(len(qs2)) + (i - 1.5) * w
    ax.bar(x, ys, w, label=lab, color=c)
ax.set_xticks(np.arange(len(qs2)), qs2)
ax.set_ylabel("bank scan time, ms (simulated)")
ax.set_title("Bank scan per query, SF10 (Q2 / Q20 scan partsupp; Q19 has no join word)")
ax.legend(fontsize=8)
ax.grid(axis="y", alpha=0.3)
fig.tight_layout()
fig.savefig(os.path.join(P, "fig_scan.png"), dpi=130)
print("plots written")
