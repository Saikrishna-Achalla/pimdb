#!/usr/bin/env python3
"""TPC-H phase 1 (SF10, without planning), one figure per engine, in the house style of filter/plots/plot_filter.py:
  fig_tpch_sirius : Sirius alone vs Sirius + PIM
  fig_tpch_own    : own general operator chain alone vs own chain + PIM
Horizontal bars, two per query: total end-to-end time of the engine alone and of the engine + PIM (ms). Labels: ms,
and the speedup after the PIM bar.
    /home/sai/aimdb/.venv/bin/python -I plot_engines.py   (reads ../results/tpch_plot_data.csv)
writes ../results/plots/fig_tpch_{sirius,own}.{png,svg}
"""
import csv, math, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "filter", "plots"))
import plot_filter as pf                                     # noqa: E402
import matplotlib.pyplot as plt                              # noqa: E402
from matplotlib.patches import FancyBboxPatch, Rectangle     # noqa: E402

RES = os.path.join(HERE, "..", "results")
OUT = os.path.join(RES, "plots")
QUERIES = ["Q1", "Q6", "Q12", "Q14", "Q15", "Q19"]
TB = "no_planning"
ENGINES = {"sirius": ("Sirius", "Sirius", "fig_tpch_sirius"), "own": ("Own chain", "own chain", "fig_tpch_own")}


def rounded_hbar(ax, y, length, h, color, r_px=3.0, gap_px=2.0):
    """Horizontal bar from x = 0 with a rounded data-end (right) and a flat baseline; narrowed by gap_px so adjacent
    bars keep a surface gap (horizontal counterpart of plot_filter.rounded_bar)."""
    if length <= 0:
        return
    bbox = ax.get_window_extent()
    x0, x1 = ax.get_xlim()
    y0, y1 = ax.get_ylim()
    px_per_x, px_per_y = bbox.width / (x1 - x0), bbox.height / abs(y1 - y0)
    h = h - gap_px / px_per_y
    r_y = min(r_px / px_per_y, h / 2)
    aspect = px_per_y / px_per_x                                # data-y units per data-x unit, for round corners
    r_x = r_y * aspect
    ax.add_patch(FancyBboxPatch((0, y - h / 2), length, h, boxstyle=f"round,pad=0,rounding_size={r_x}",
                                mutation_aspect=1 / aspect, facecolor=color, edgecolor="none", zorder=3))
    ax.add_patch(Rectangle((0, y - h / 2), min(length, r_x), h, facecolor=color, edgecolor="none", zorder=3))


def hstyle(ax):
    ax.set_facecolor(pf.SHEET)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.spines["bottom"].set_color(pf.PENCIL)
    ax.spines["left"].set_color(pf.INK_SOFT)
    ax.grid(axis="x", color=pf.IDLE, linewidth=0.7, zorder=0)
    ax.set_axisbelow(True)
    ax.tick_params(length=0, pad=6)


def plot(R, engine, fn=None, cap=None):
    name, lname, fn0 = ENGINES[engine]
    fn = fn or fn0
    f = lambda q, p, k: float(R[(q, engine, p)][k])
    n = len(QUERIES)
    fig = plt.figure(figsize=(7.6, 6.0), facecolor=pf.SHEET)
    ax = fig.add_axes([0.11, 0.21, 0.86, 0.76])
    hstyle(ax)
    tmax = max(max(f(q, 0, "total_ms"), f(q, 1, "total_ms")) for q in QUERIES)
    ax.set_xlim(0, tmax * 1.2)
    ax.set_ylim(n - 0.4, -0.6)                                  # Q1 on top
    gh = 0.76
    bh = gh / 2
    sp = []
    for i, q in enumerate(QUERIES):
        base, pim = f(q, 0, "total_ms"), f(q, 1, "total_ms")
        s = f(q, 1, "speedup_vs_engine_alone")
        sp.append(s)
        y0, y1 = i - gh / 2 + bh * 0.5, i - gh / 2 + bh * 1.5
        rounded_hbar(ax, y0, base, bh, pf.GPU_C)
        rounded_hbar(ax, y1, pim, bh, pf.CORAL)
        ax.text(base + tmax * 0.01, y0, f"{base:.3g} ms", ha="left", va="center", **pf.mono(ax, fontsize=8))
        ax.text(pim + tmax * 0.01, y1, f"{pim:.3g} ms  ({s:.1f}×)", ha="left", va="center",
                **pf.mono(ax, fontsize=8, color=pf.CORAL_INK))
    ax.set_yticks(range(n), QUERIES)
    for t in ax.get_xticklabels() + ax.get_yticklabels():
        t.set_fontfamily(pf.MONO)
    ax.set_xlabel("End-to-end time (ms)", fontfamily=pf.MONO, fontsize=9)
    gm = math.exp(sum(map(math.log, sp)) / len(sp))
    pf.legend_below(ax, [Rectangle((0, 0), 1, 1, fc=pf.GPU_C), Rectangle((0, 0), 1, 1, fc=pf.CORAL)],
                    [f"{name} alone", f"{name} + PIM"], ncol=2, y=-0.09)
    pf.caption(fig, ax, (cap or "{name} vs {lname} + PIM, TPC-H SF10, without planning. Geomean speedup {gm:.1f}×.")
               .format(name=name, lname=lname, gm=gm), dy=0.14)
    os.makedirs(OUT, exist_ok=True)
    for ext in ("png", "svg"):
        fig.savefig(os.path.join(OUT, f"{fn}.{ext}"), dpi=200, facecolor=pf.SHEET)
    print("wrote", os.path.join(OUT, f"{fn}.png"))


def main():
    rows = [r for r in csv.DictReader(open(os.path.join(RES, "tpch_plot_data.csv"))) if r["timing"] == TB]
    R = {(r["query"], r["engine"], int(r["pim"])): r for r in rows}
    for e in ENGINES:
        plot(R, e)


if __name__ == "__main__":
    main()
