#!/usr/bin/env python3
"""Generate publication-quality query timing figures for TPC-H SF10 and SSB SF10.

Outputs:
  results/plots/fig_sf10_query_timings.png     (2-panel: SSB SF10 + TPC-H SF10 fair GPU vs PIM)
  ssb/pim/results/fig_ssb_sf10_timings.png     (SSB SF10 stacked PIM breakdown + Crystal SF10 ref)
"""
import csv
import json
import os
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
OUT_DIR = os.path.join(ROOT, "results", "plots")
os.makedirs(OUT_DIR, exist_ok=True)

plt.rcParams.update({
    "font.family": "DejaVu Sans",
    "font.size": 9.5,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "axes.edgecolor": "#444444",
    "axes.linewidth": 0.8,
})

# ---- Load data
uni = list(csv.DictReader(open(os.path.join(ROOT, "results", "sf10_tpch_ssb_summary.csv"))))
ssb_rows = list(csv.DictReader(open(os.path.join(ROOT, "ssb", "pim", "results", "composed_ssb.csv"))))
ssb_sum = json.load(open(os.path.join(ROOT, "ssb", "pim", "results", "ssb_summary.json")))
crystal = {r["query"]: float(r["median_ms"])
           for r in csv.DictReader(open(os.path.join(ROOT, "ssb", "pim", "results", "crystal_sf10", "crystal_sf10.csv")))}
tpch_rows = [r for r in uni if r["workload"] == "TPC-H"]

# Order TPC-H nicely by group: lineitem joins, partsupp, part-on-GPU
tpch_order = ["Q3", "Q4", "Q5", "Q7", "Q10", "Q21", "Q2", "Q20", "Q8", "Q17", "Q19"]
tpch_map = {r["query"]: r for r in tpch_rows}
tpch_rows = [tpch_map[q] for q in tpch_order]

# ================================================================= Figure 1: Combined SSB + TPC-H SF10
fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(12.5, 7.8), gridspec_kw={"height_ratios": [1.05, 1.0]})

# ---- Panel A: SSB SF10 (all 13 queries)
qs_s = [r["query"] for r in ssb_rows]
x1 = np.arange(len(qs_s))
w = 0.37

base_s = np.array([float(r["base_ms"]) for r in ssb_rows])
bank_s = np.array([float(r["bank_scan_ms"]) for r in ssb_rows])
fix_s = np.array([float(r["pim_phase_ms"]) - float(r["bank_scan_ms"]) + float(r["gate_cost_ms"]) for r in ssb_rows])
rem_s = np.array([float(r["rem_ms"]) for r in ssb_rows])
pim_s = bank_s + fix_s + rem_s
sp_s = [float(r["sp_gated"]) for r in ssb_rows]

ax1.bar(x1 - w / 2, base_s, w, color="#607d8b", label="Fair GPU-only baseline (same renumbered layout) [meas]")
ax1.bar(x1 + w / 2, bank_s, w, color="#1565c0", label="PIM: Bank scan [sim]")
ax1.bar(x1 + w / 2, fix_s, w, bottom=bank_s, color="#90caf9", label="PIM: Phase overhead + gate [est]")
ax1.bar(x1 + w / 2, rem_s, w, bottom=bank_s + fix_s, color="#26a69a", label="PIM: GPU remainder [meas]")

for i, (tot, sp) in enumerate(zip(pim_s, sp_s)):
    col = "#c62828" if sp < 1.0 else "#0d47a1"
    ax1.text(x1[i] + w / 2, tot + 0.035, f"{sp:.2f}×", ha="center", va="bottom",
             fontsize=8.3, fontweight="bold", color=col)

# Flight dividers & labels
for div in (2.5, 5.5, 9.5):
    ax1.axvline(div, color="#cccccc", linestyle="--", linewidth=0.9, zorder=0)
flight_centers = [(1.0, "Flight 1\n(2.11×)"), (4.0, "Flight 2\n(2.30×)"),
                  (7.5, "Flight 3\n(1.75×)"), (11.0, "Flight 4\n(2.52×)")]
for cx, lbl in flight_centers:
    ax1.text(cx, 1.98, lbl, ha="center", va="top", fontsize=8.3, color="#455a64",
             bbox=dict(boxstyle="round,pad=0.22", fc="#f5f7f8", ec="#cfd8dc", lw=0.6))

ax1.set_xticks(x1, qs_s)
ax1.set_ylim(0, 2.08)
ax1.set_ylabel("End-to-end time (ms)")
ax1.set_title(
    f"SSB SF10 — All 13 Queries (Method A Hierarchical Keys): Gated Geomean {ssb_sum['geomean_all13']['sp_gated']:.2f}×  "
    f"|  Total: {ssb_sum['total_base_ms']:.2f} → {ssb_sum['total_gated_ms']:.2f} ms",
    fontsize=10.5, fontweight="bold", pad=26
)
ax1.grid(axis="y", alpha=0.28, zorder=0)
ax1.legend(loc="lower center", bbox_to_anchor=(0.5, 1.01), ncol=4, fontsize=8.0, frameon=False)

# ---- Panel B: TPC-H SF10 (11 join/partsupp queries, with Phase 1 Q2/Q20 fair sorted-code update)
qs_t = [r["query"] for r in tpch_rows]
x2 = np.arange(len(qs_t))
base_t = np.array([float(r["base_ms"]) for r in tpch_rows])
gated_t = np.array([float(r["gated_ms"]) for r in tpch_rows])
sp_t = [float(r["sp_gated"]) for r in tpch_rows]
picks_t = [r["gate_pick"] for r in tpch_rows]

ax2.bar(x2 - w / 2, base_t, w, color="#607d8b", label="Best GPU-only baseline (same sorted/tree layout & dict codes) [meas]")
pim_colors = ["#b0bec5" if p == "gpu" else "#1565c0" for p in picks_t]
bars_t = ax2.bar(x2 + w / 2, gated_t, w, color=pim_colors)
for b, p in zip(bars_t, picks_t):
    if p == "gpu":
        b.set_hatch("///")
        b.set_edgecolor("#546e7a")

# Legend proxies for Panel B
from matplotlib.patches import Patch
leg_b = [
    Patch(facecolor="#607d8b", label="Best GPU-only baseline [meas]"),
    Patch(facecolor="#1565c0", label="Gated PIM / chained [sim+meas]"),
    Patch(facecolor="#b0bec5", edgecolor="#546e7a", hatch="///", label="Gate chose GPU-only (Q2, Q8, Q17)"),
]

for i, (gt, sp, pk) in enumerate(zip(gated_t, sp_t, picks_t)):
    col = "#546e7a" if pk == "gpu" else "#0d47a1"
    tag = f"{sp:.2f}×\n(GPU)" if pk == "gpu" else f"{sp:.2f}×"
    ax2.text(x2[i] + w / 2, gt + 0.04, tag, ha="center", va="bottom",
             fontsize=8.2, fontweight="bold", color=col)

for div in (5.5, 7.5):
    ax2.axvline(div, color="#cccccc", linestyle="--", linewidth=0.9, zorder=0)
for cx, lbl in [(2.5, "Lineitem Joins\n(Method B + tree)"), (6.5, "Partsupp\n(Phase 1 dict)"), (9.0, "Part on GPU\n(unsorted FK)")]:
    ax2.text(cx, 2.08, lbl, ha="center", va="top", fontsize=8.3, color="#455a64",
             bbox=dict(boxstyle="round,pad=0.2", fc="#f5f7f8", ec="#cfd8dc", lw=0.6))

import math
gm_t = math.exp(sum(math.log(v) for v in sp_t) / len(sp_t))
ax2.set_xticks(x2, qs_t)
ax2.set_ylim(0, 2.22)
ax2.set_ylabel("End-to-end time (ms)")
ax2.set_title(
    f"TPC-H SF10 — 11 Join/Partsupp Queries (Unchanged PU RTL, Phase 1 Sorted part Codes): "
    f"Gated Geomean {gm_t:.2f}×  |  Total: {base_t.sum():.2f} → {gated_t.sum():.2f} ms",
    fontsize=10.5, fontweight="bold", pad=26
)
ax2.grid(axis="y", alpha=0.28, zorder=0)
ax2.legend(handles=leg_b, loc="lower center", bbox_to_anchor=(0.5, 1.01), ncol=3, fontsize=8.2, frameon=False)

fig.tight_layout(h_pad=2.0)
p1 = os.path.join(OUT_DIR, "fig_sf10_query_timings.png")
fig.savefig(p1, dpi=160)
plt.close(fig)

# ================================================================= Figure 2: SSB Detailed (with Crystal SF10 ref)
fig2, ax = plt.subplots(figsize=(12.5, 4.6))
w3 = 0.26
crys_s = np.array([crystal[q] for q in qs_s])

ax.bar(x1 - w3, crys_s, w3, color="#ef6c00", alpha=0.88, label="Crystal SF10 (fused GPU hash joins, standard keys — external ref) [meas]")
ax.bar(x1, base_s, w3, color="#607d8b", label="Fair GPU-only baseline (generic ops, same renumbered layout) [meas]")
ax.bar(x1 + w3, bank_s, w3, color="#1565c0", label="PIM: Bank scan [sim]")
ax.bar(x1 + w3, fix_s, w3, bottom=bank_s, color="#90caf9", label="PIM: Phase overhead + gate [est]")
ax.bar(x1 + w3, rem_s, w3, bottom=bank_s + fix_s, color="#26a69a", label="PIM: GPU remainder [meas]")

for i, (tot, sp) in enumerate(zip(pim_s, sp_s)):
    col = "#c62828" if sp < 1.0 else "#0d47a1"
    ax.text(x1[i] + w3 + 0.03, tot + 0.08, f"{sp:.2f}×", ha="center", va="bottom",
            fontsize=7.6, fontweight="bold", color=col)

for div in (2.5, 5.5, 9.5):
    ax.axvline(div, color="#cccccc", linestyle="--", linewidth=0.9, zorder=0)
for cx, lbl in [(1.0, "Flight 1"), (4.0, "Flight 2"), (7.5, "Flight 3"), (11.0, "Flight 4")]:
    ax.text(cx, 5.22, lbl, ha="center", va="top", fontsize=8.3, color="#455a64",
            bbox=dict(boxstyle="round,pad=0.2", fc="#f5f7f8", ec="#cfd8dc", lw=0.6))

ax.set_xticks(x1, qs_s)
ax.set_ylim(0, 5.45)
ax.set_ylabel("End-to-end time (ms)")
ax.set_title("SSB SF10 Query Timings: Crystal SF10 (ref) vs. Fair GPU Baseline vs. Per-Bank PIM (RTX 5070 + GDDR7_PIM)",
             fontsize=10.5, fontweight="bold", pad=34)
ax.grid(axis="y", alpha=0.28, zorder=0)
ax.legend(loc="lower center", bbox_to_anchor=(0.5, 1.01), ncol=3, fontsize=7.9, frameon=False)
fig2.tight_layout()
p2 = os.path.join(ROOT, "ssb", "pim", "results", "fig_ssb_sf10_timings.png")
fig2.savefig(p2, dpi=160)
plt.close(fig2)

print("WROTE:", p1)
print("WROTE:", p2)
