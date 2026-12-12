#!/usr/bin/env python3
"""Generate deck-palette-matched separate TPC-H SF10 and SSB SF10 graphs for tpch/sortjoin/deck/."""
import csv
import json
import math
import os
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Patch
import numpy as np

ROOT = "/home/sai/cs254_project"
ASSETS = os.path.join(ROOT, "tpch", "sortjoin", "deck", "assets")
os.makedirs(ASSETS, exist_ok=True)

# Exact palette from tpch/sortjoin/deck/deck.css
BG = "#fbf7ee"
INK = "#26241f"
MUTED = "#4d4940"
GRID = "#ddd5c4"
CORAL = "#d4573a"
RUST = "#a9412a"
TEAL = "#2e716c"
MUSTARD = "#b38a17"
SAND = "#c9bfa9"

plt.rcParams.update({
    "font.family": "DejaVu Sans",
    "font.size": 11.5,
    "figure.facecolor": BG,
    "axes.facecolor": BG,
    "axes.edgecolor": "#8c8577",
    "axes.linewidth": 1.1,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "text.color": INK,
    "axes.labelcolor": INK,
    "xtick.color": INK,
    "ytick.color": MUTED,
})

plt.rcParams.update({"font.size": 14})
W = 0.38

def draw(qs, base, pim, sp, gpu_keep, out, ylim, lfs=12.5):
    fig, ax = plt.subplots(figsize=(10.5, 5.6))
    x = np.arange(len(qs))
    ax.bar(x - W / 2, base, W, color=TEAL)
    bars = ax.bar(x + W / 2, pim, W, color=[SAND if k else CORAL for k in gpu_keep])
    for b, k in zip(bars, gpu_keep):
        if k:
            b.set_hatch("///"); b.set_edgecolor(MUTED)
    for i in range(len(qs)):
        col = MUTED if gpu_keep[i] else ("#7f1d1d" if sp[i] < 1.0 else RUST)
        ax.text(x[i] + W / 2, pim[i] + 0.03, f"{sp[i]:.2f}×", ha="center", va="bottom",
                fontsize=lfs, fontweight="bold", color=col, zorder=5,
                bbox=dict(boxstyle="round,pad=0.12", fc=BG, ec="none"))
    leg = [Patch(facecolor=TEAL, label="GPU only"), Patch(facecolor=CORAL, label="With Sieve")]
    if any(gpu_keep):
        leg.append(Patch(facecolor=SAND, edgecolor=MUTED, hatch="///", label="Kept on GPU"))
    ax.set_xticks(x, qs, fontsize=14, fontweight="bold")
    ax.set_ylim(0, ylim)
    ax.set_ylabel("Time (ms)", fontsize=15)
    ax.tick_params(axis="y", labelsize=13)
    ax.grid(axis="y", color=GRID, linewidth=0.8, zorder=0)
    ax.set_axisbelow(True)
    ax.legend(handles=leg, loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=len(leg), fontsize=14, frameon=False)
    fig.tight_layout()
    fig.savefig(out, dpi=180, facecolor=BG)
    plt.close(fig)

# TPC-H SF10 (11 join queries)
uni = list(csv.DictReader(open(os.path.join(ROOT, "results", "sf10_tpch_ssb_summary.csv"))))
tm = {r["query"]: r for r in uni if r["workload"] == "TPC-H"}
tq = ["Q2", "Q3", "Q4", "Q5", "Q7", "Q8", "Q10", "Q17", "Q19", "Q20", "Q21"]
tr = [tm[q] for q in tq]
tpch_png = os.path.join(ASSETS, "tpch_sf10_deck.png")
draw(tq, [float(r["base_ms"]) for r in tr], [float(r["gated_ms"]) for r in tr],
     [float(r["sp_gated"]) for r in tr], [r["gate_pick"] == "gpu" for r in tr], tpch_png, 2.05)

# SSB SF10 (13 queries)
sr = list(csv.DictReader(open(os.path.join(ROOT, "ssb", "pim", "results", "composed_ssb.csv"))))
sq = [r["query"][:2] + "." + r["query"][2:] for r in sr]
sb = [float(r["base_ms"]) for r in sr]
sp_ = [float(r["gated_ms"]) for r in sr]
ssb_png = os.path.join(ASSETS, "ssb_sf10_deck.png")
draw(sq, sb, sp_, [float(r["sp_gated"]) for r in sr], [False] * len(sr), ssb_png, 1.9, lfs=11)

print("WROTE:", tpch_png, os.path.getsize(tpch_png))
print("WROTE:", ssb_png, os.path.getsize(ssb_png))
