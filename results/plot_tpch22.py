#!/usr/bin/env python3
"""Generate the two publication-ready 22-query TPC-H SF10 comparison figures:
  1. results/plots/fig_tpch22_sirius_vs_pim.{pdf,png}
  2. results/plots/fig_tpch22_baremetal_vs_pim.{pdf,png}
Also copies both PDFs to project_report/figures/.
"""
import csv
import math
import os
import shutil
import statistics

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Patch
import numpy as np

ROOT = "/home/sai/cs254_project"
RES = os.path.join(ROOT, "results")
OUT = os.path.join(RES, "plots")
REP = os.path.join(ROOT, "project_report", "figures")
os.makedirs(OUT, exist_ok=True)
os.makedirs(REP, exist_ok=True)

plt.rcParams.update({
    "font.family": "DejaVu Sans",
    "font.size": 9.0,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "axes.edgecolor": "#444444",
    "axes.linewidth": 0.8,
})


def geomean(xs):
    return math.exp(statistics.mean(math.log(x) for x in xs))


def plot_tier1():
    rows = list(csv.DictReader(open(os.path.join(RES, "tpch22_sirius_vs_pim.csv"))))
    qs = [r["query"] for r in rows]
    x = np.arange(len(qs))
    w = 0.39

    ae = np.array([float(r["sirius_exec_ms"]) for r in rows])
    aw = np.array([float(r["sirius_wall_ms"]) for r in rows])
    plan = np.array([float(r["original_planning_ms"]) for r in rows])
    pim_ph = np.array([float(r["pim_phase_ms"]) if r["gate_pick"] == "pim" else 0.0 for r in rows])
    gch = np.array([float(r["gpu_charges_ms"]) if r["gate_pick"] == "pim" else 0.0 for r in rows])
    rem = np.array([float(r["remainder_exec_ms"]) if r["gate_pick"] == "pim" else 0.0 for r in rows])
    pe = np.array([float(r["sirius_pim_exec_ms"]) for r in rows])
    pw = np.array([float(r["sirius_pim_wall_ms"]) for r in rows])
    sp_e = [float(r["speedup_exec"]) for r in rows]
    sp_w = [float(r["speedup_wall"]) for r in rows]
    picks = [r["gate_pick"] for r in rows]
    off_e = [s for s, p in zip(sp_e, picks) if p == "pim"]
    off_w = [s for s, p in zip(sp_w, picks) if p == "pim"]

    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(15.2, 8.2), sharex=True)

    # ---- Panel A: GPU Engine Execution Time (without SQL planning)
    ax1.bar(x - w / 2, ae, w, color="#546e7a", label="Sirius Alone (GPU execution)")
    for i in range(len(qs)):
        if picks[i] == "pim":
            ax1.bar(x[i] + w / 2, pim_ph[i], w, color="#1565c0")
            ax1.bar(x[i] + w / 2, gch[i], w, bottom=pim_ph[i], color="#fb8c00")
            ax1.bar(x[i] + w / 2, rem[i], w, bottom=pim_ph[i] + gch[i], color="#26a69a")
        else:
            ax1.bar(x[i] + w / 2, pe[i], w, color="#cfd8dc", edgecolor="#546e7a", hatch="///", linewidth=0.7)
        col = "#546e7a" if picks[i] != "pim" else "#0d47a1"
        lbl = f"{sp_e[i]:.2f}×"
        ax1.text(x[i] + w / 2, pe[i] + 0.65, lbl, ha="center", va="bottom",
                 fontsize=7.6, fontweight="bold", color=col, rotation=0)

    leg1 = [
        Patch(facecolor="#546e7a", label="Sirius Alone [nsys exec]"),
        Patch(facecolor="#1565c0", label="Sieve PIM scan + phase [sim]"),
        Patch(facecolor="#fb8c00", label="GPU helper / survivor gather [meas]"),
        Patch(facecolor="#26a69a", label="Sirius remainder [nsys exec]"),
        Patch(facecolor="#cfd8dc", edgecolor="#546e7a", hatch="///", label="Kept on GPU (ineligible / gated)"),
    ]
    ax1.legend(handles=leg1, loc="upper center", bbox_to_anchor=(0.5, 1.15), ncol=5, fontsize=8.1, frameon=False)
    ax1.set_ylim(0, max(ae) * 1.18)
    ax1.set_ylabel("GPU execution time (ms)")
    ax1.grid(axis="y", alpha=0.25, zorder=0)
    ax1.set_title(
        f"Tier 1A: GPU Engine Execution Time (No Planning) — All-22 Geomean: {geomean(sp_e):.2f}×  "
        f"|  Offloaded ({len(off_e)}/22) Geomean: {geomean(off_e):.2f}×  "
        f"|  Total: {ae.sum():.1f} → {pe.sum():.1f} ms ({ae.sum()/pe.sum():.2f}×)",
        fontsize=10.0, fontweight="bold", pad=26,
    )

    # ---- Panel B: Full End-to-End Wall Time (Execution + SQL Planning)
    ax2.bar(x - w / 2, ae, w, color="#546e7a")
    ax2.bar(x - w / 2, plan, w, bottom=ae, color="#b0bec5", alpha=0.85)
    for i in range(len(qs)):
        if picks[i] == "pim":
            ax2.bar(x[i] + w / 2, pe[i], w, color="#1976d2")
            ax2.bar(x[i] + w / 2, plan[i], w, bottom=pe[i], color="#bbdefb", alpha=0.9)
        else:
            ax2.bar(x[i] + w / 2, pe[i], w, color="#cfd8dc", edgecolor="#546e7a", hatch="///", linewidth=0.7)
            ax2.bar(x[i] + w / 2, plan[i], w, bottom=pe[i], color="#eceff1", edgecolor="#90a4ae", linewidth=0.5)
        col = "#546e7a" if picks[i] != "pim" else "#0d47a1"
        ax2.text(x[i] + w / 2, pw[i] + 0.75, f"{sp_w[i]:.2f}×", ha="center", va="bottom",
                 fontsize=7.6, fontweight="bold", color=col)

    leg2 = [
        Patch(facecolor="#546e7a", label="Sirius Alone: GPU exec"),
        Patch(facecolor="#b0bec5", label="Sirius Alone: SQL planning"),
        Patch(facecolor="#1976d2", label="Sirius + Sieve: PIM + GPU exec"),
        Patch(facecolor="#bbdefb", label="Sirius + Sieve: SQL planning"),
        Patch(facecolor="#cfd8dc", edgecolor="#546e7a", hatch="///", label="Kept on GPU (1.00×)"),
    ]
    ax2.legend(handles=leg2, loc="upper center", bbox_to_anchor=(0.5, 1.15), ncol=5, fontsize=8.1, frameon=False)
    ax2.set_xticks(x, qs)
    ax2.set_ylim(0, max(aw) * 1.18)
    ax2.set_ylabel("End-to-end wall time (ms)")
    ax2.set_xlabel("TPC-H SF10 Query (Q1–Q22, DuckDB-verified 22/22 exact)")
    ax2.grid(axis="y", alpha=0.25, zorder=0)
    ax2.set_title(
        f"Tier 1B: Full End-to-End Wall Time (Incl. SQL Planning) — All-22 Geomean: {geomean(sp_w):.2f}×  "
        f"|  Offloaded ({len(off_w)}/22) Geomean: {geomean(off_w):.2f}×  "
        f"|  Total: {aw.sum():.1f} → {pw.sum():.1f} ms ({aw.sum()/pw.sum():.2f}×)",
        fontsize=10.0, fontweight="bold", pad=26,
    )

    fig.suptitle("TPC-H SF10 Full 22-Query Evaluation — Tier 1: Sirius GPU Engine Alone vs. Sirius + Sieve PIM",
                 fontsize=12.0, fontweight="bold", y=0.995)
    fig.tight_layout(rect=[0, 0, 1, 0.965])
    for ext in ("pdf", "png"):
        p = os.path.join(OUT, f"fig_tpch22_sirius_vs_pim.{ext}")
        fig.savefig(p, dpi=300)
    shutil.copy2(os.path.join(OUT, "fig_tpch22_sirius_vs_pim.pdf"),
                 os.path.join(REP, "fig_tpch22_sirius_vs_pim.pdf"))
    plt.close(fig)
    print("Wrote fig_tpch22_sirius_vs_pim.{pdf,png}")


def plot_tier2():
    rows = list(csv.DictReader(open(os.path.join(RES, "tpch22_baremetal_vs_pim.csv"))))
    qs = [r["query"] for r in rows]
    x = np.arange(len(qs))
    w = 0.39

    base = np.array([float(r["base_ms"]) for r in rows])
    gated = np.array([float(r["gated_ms"]) for r in rows])
    bank = np.array([float(r["bank_scan_ms"]) if r["gate_pick"] != "gpu" else 0.0 for r in rows])
    pim_ph = np.array([float(r["pim_phase_ms"]) if r["gate_pick"] != "gpu" else 0.0 for r in rows])
    oh = np.maximum(0.0, pim_ph - bank)
    rem = np.maximum(0.0, gated - bank - oh)
    sp = [float(r["sp_gated"]) for r in rows]
    picks = [r["gate_pick"] for r in rows]
    off_sp = [s for s, p in zip(sp, picks) if p != "gpu"]

    # Broken Y-axis: top [4.5, 11.2] for Q1 (7.91), Q9 (5.26), Q13 (9.94); bottom [0, 2.30] for all others
    fig, (ax_top, ax_bot) = plt.subplots(
        2, 1, sharex=True, figsize=(15.2, 6.4),
        gridspec_kw={"height_ratios": [1.0, 2.6], "hspace": 0.08},
    )

    for ax in (ax_top, ax_bot):
        ax.bar(x - w / 2, base, w, color="#546e7a")
        for i in range(len(qs)):
            if picks[i] != "gpu":
                ax.bar(x[i] + w / 2, bank[i], w, color="#1565c0")
                ax.bar(x[i] + w / 2, oh[i], w, bottom=bank[i], color="#90caf9")
                ax.bar(x[i] + w / 2, rem[i], w, bottom=bank[i] + oh[i], color="#26a69a")
            else:
                ax.bar(x[i] + w / 2, gated[i], w, color="#cfd8dc", edgecolor="#546e7a", hatch="///", linewidth=0.7)
        ax.grid(axis="y", alpha=0.25, zorder=0)

    ax_top.set_ylim(4.6, 12.2)
    ax_bot.set_ylim(0.0, 2.35)
    ax_top.spines["bottom"].set_visible(False)
    ax_top.tick_params(bottom=False)
    ax_bot.spines["top"].set_visible(False)

    # Diagonal break marks
    d = 0.006
    kwargs = dict(transform=ax_top.transAxes, color="#444444", clip_on=False, linewidth=1.0)
    ax_top.plot((-d, +d), (-d * 2.6, +d * 2.6), **kwargs)
    kwargs.update(transform=ax_bot.transAxes)
    ax_bot.plot((-d, +d), (1 - d, 1 + d), **kwargs)

    # Annotate speedups on the appropriate axis
    for i in range(len(qs)):
        col = "#546e7a" if picks[i] == "gpu" else "#0d47a1"
        lbl = f"{sp[i]:.2f}×"
        if gated[i] > 2.35:
            ax_top.text(x[i] + w / 2, gated[i] + 0.25, f"{lbl}\n({gated[i]:.1f}ms)", ha="center", va="bottom",
                        fontsize=7.4, fontweight="bold", color=col)
        else:
            ax_bot.text(x[i] + w / 2, gated[i] + 0.045, lbl, ha="center", va="bottom",
                        fontsize=7.7, fontweight="bold", color=col)

    leg = [
        Patch(facecolor="#546e7a", label="Bare-Metal C++/CUDA GPU-Only (SieveTile layout) [meas]"),
        Patch(facecolor="#1565c0", label="PIM: Bank scan [sim]"),
        Patch(facecolor="#90caf9", label="PIM: Phase + gate overhead [est]"),
        Patch(facecolor="#26a69a", label="PIM: Bare-metal GPU remainder [meas]"),
        Patch(facecolor="#cfd8dc", edgecolor="#546e7a", hatch="///", label="Kept on GPU by cost gate (8/22)"),
    ]
    ax_top.legend(handles=leg, loc="upper center", bbox_to_anchor=(0.5, 1.24), ncol=5, fontsize=8.0, frameon=False)

    ax_bot.set_xticks(x, qs)
    ax_bot.set_xlabel("TPC-H SF10 Query (Q1–Q22, DuckDB-verified 22/22 exact, 0 denormalized columns)")
    fig.text(0.012, 0.5, "End-to-end query time (ms)", va="center", rotation="vertical", fontsize=9.5)
    ax_top.set_title(
        f"TPC-H SF10 Full 22-Query Evaluation — Tier 2: Bare-Metal C++/CUDA GPU-Only vs. GPU + Sieve PIM\n"
        f"All-22 Gated Geomean: {geomean(sp):.2f}×  |  Offloaded ({len(off_sp)}/22) Geomean: {geomean(off_sp):.2f}×  "
        f"|  Total: {base.sum():.2f} → {gated.sum():.2f} ms ({base.sum()/gated.sum():.2f}×)",
        fontsize=10.5, fontweight="bold", pad=32,
    )

    fig.subplots_adjust(left=0.055, right=0.99, top=0.81, bottom=0.10)
    for ext in ("pdf", "png"):
        p = os.path.join(OUT, f"fig_tpch22_baremetal_vs_pim.{ext}")
        fig.savefig(p, dpi=300)
    shutil.copy2(os.path.join(OUT, "fig_tpch22_baremetal_vs_pim.pdf"),
                 os.path.join(REP, "fig_tpch22_baremetal_vs_pim.pdf"))
    plt.close(fig)
    print("Wrote fig_tpch22_baremetal_vs_pim.{pdf,png}")


if __name__ == "__main__":
    plot_tier1()
    plot_tier2()
