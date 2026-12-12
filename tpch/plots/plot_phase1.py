#!/usr/bin/env python3
"""TPC-H phase 1 (SF10, without planning) in the house style of filter/plots/plot_filter.py:
  (a) speedup of GPU + PIM over the same engine alone, per query and geomean: own general operator chains and Sirius
  (b) own chain + PIM, end-to-end time split into PIM scan / hand-off gaps / GPU remainder, normalised to the own chain
      alone (1.0 = baseline time; label = absolute ms of GPU + PIM)
    /home/sai/aimdb/.venv/bin/python -I plot_phase1.py   (reads ../results/tpch_plot_data.csv)
writes ../results/plots/fig_tpch_phase1.{png,svg}
"""
import csv, math, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "filter", "plots"))
import plot_filter as pf                                     # noqa: E402
import matplotlib.pyplot as plt                              # noqa: E402
from matplotlib.patches import Rectangle                     # noqa: E402

RES = os.path.join(HERE, "..", "results")
OUT = os.path.join(RES, "plots")
QUERIES = ["Q1", "Q6", "Q12", "Q14", "Q15", "Q19"]
TB = "no_planning"


def main():
    rows = [r for r in csv.DictReader(open(os.path.join(RES, "tpch_plot_data.csv"))) if r["timing"] == TB]
    R = {(r["query"], r["engine"], int(r["pim"])): r for r in rows}
    f = lambda q, e, p, k: float(R[(q, e, p)][k])
    sp = {e: [f(q, e, 1, "speedup_vs_engine_alone") for q in QUERIES] for e in ("own", "sirius")}
    gm = {e: math.exp(sum(map(math.log, v)) / len(v)) for e, v in sp.items()}

    fig = plt.figure(figsize=(7.4, 8.8), facecolor=pf.SHEET)
    gs = fig.add_gridspec(2, 1, hspace=0.5, left=0.11, right=0.97, top=0.97, bottom=0.12)

    # ---------------- (a) speedups
    ax = fig.add_subplot(gs[0])
    pf.style(ax)
    labels = QUERIES + ["geomean"]
    series = [("own", "Own chain + PIM vs own chain", pf.CORAL), ("sirius", "Sirius + PIM vs Sirius", pf.SEL_RAMP[1])]
    ymax = max(max(v) for v in sp.values())
    ax.set_xlim(-0.6, len(labels) - 0.4)
    ax.set_ylim(0, ymax * 1.15)
    gw, bw = 0.74, 0.74 / 2
    for i, lab in enumerate(labels):
        for j, (e, _, c) in enumerate(series):
            v = gm[e] if lab == "geomean" else sp[e][i]
            x = i - gw / 2 + bw * (j + 0.5)
            pf.rounded_bar(ax, x, v, bw, c, r_px=3)
            ax.text(x, v + ymax * 0.015, f"{v:.1f}×", ha="center", va="bottom", **pf.mono(ax, fontsize=7.5))
    ax.axhline(1.0, color=pf.INK_SOFT, linewidth=0.8, zorder=2)
    ax.axvline(len(QUERIES) - 0.5, color=pf.IDLE, linewidth=0.8, zorder=1)
    ax.set_xticks(range(len(labels)), labels)
    ax.set_ylabel("Speedup over the same engine alone", fontfamily=pf.MONO, fontsize=9)
    pf.legend_below(ax, [Rectangle((0, 0), 1, 1, fc=c) for _, _, c in series], [n for _, n, _ in series], ncol=2,
                    y=-0.13)
    pf.caption(fig, ax, "(a) GPU + PIM speedup, TPC-H SF10, without planning.", dy=0.085)

    # ---------------- (b) own chain + PIM, breakdown normalised to the own chain alone
    ax = fig.add_subplot(gs[1])
    pf.style(ax)
    parts = [("pim_scan_ms", "PIM scan (simulated)", pf.CORAL), ("gap_ms", "Hand-off gaps", pf.PENCIL),
             ("gpu_ms", "GPU remainder (measured)", pf.GPU_C)]
    norm = {q: [f(q, "own", 1, k) / f(q, "own", 0, "total_ms") for k, _, _ in parts] for q in QUERIES}
    ax.set_xlim(-0.6, len(QUERIES) - 0.4)
    ax.set_ylim(0, 1.12)
    w = 0.5
    for i, q in enumerate(QUERIES):
        h = norm[q]
        top = sum(h)
        top_c = next(c for (k, _, c), v in zip(reversed(parts), reversed(h)) if v > 0)
        pf.rounded_bar(ax, i, top, w, top_c, r_px=3)
        y = 0.0
        for (k, _, c), v in zip(parts, h):
            if v > 0 and c != top_c:
                ax.add_patch(Rectangle((i - w / 2 + 0.006, y), w - 0.012, v, facecolor=c, edgecolor="none", zorder=3))
            y += v
        ms = f(q, "own", 1, "total_ms")
        ax.text(i, top + 0.02, f"{ms:.3f} ms", ha="center", va="bottom", **pf.mono(ax, fontsize=7.5))
        ax.text(i, 1.025, f"{f(q, 'own', 0, 'total_ms'):.3f}", ha="center", va="bottom",
                **pf.mono(ax, fontsize=7, color=pf.PENCIL))
    ax.axhline(1.0, color=pf.INK_SOFT, linewidth=0.8, linestyle=(0, (3, 2)), zorder=2)
    ax.set_xticks(range(len(QUERIES)), QUERIES)
    ax.set_ylabel("Time / own chain alone", fontfamily=pf.MONO, fontsize=9)
    pf.legend_below(ax, [Rectangle((0, 0), 1, 1, fc=c) for _, _, c in parts], [n for _, n, _ in parts], ncol=3,
                    y=-0.13)
    pf.caption(fig, ax, "(b) Own chain + PIM, time split (dashed line: own chain alone, ms above it).", dy=0.085)

    os.makedirs(OUT, exist_ok=True)
    for ext in ("png", "svg"):
        fig.savefig(os.path.join(OUT, f"fig_tpch_phase1.{ext}"), dpi=200, facecolor=pf.SHEET)
    print("wrote", os.path.join(OUT, "fig_tpch_phase1.png"))


if __name__ == "__main__":
    main()
