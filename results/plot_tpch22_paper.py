"""Paper versions of the TPC-H and SSB SF10 plots (Sirius, handwritten CUDA kernels).

Each query gets two bars, in milliseconds:
  - GPU only
  - with Sieve, split into the part run in the banks (PIM) and the part run on the GPU.
A plot can cap its y-axis; bars above the cap are cut off and labeled with their time.
Sirius times include SQL planning (the time a user sees).
"""
import csv
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "project_report" / "figures"

GRAY = "#b4b4b4"     # GPU only
BLUE = "#257de0"     # with Sieve: in the banks
ORANGE = "#f47230"   # with Sieve: on the GPU
TEXT = "#191919"
TEXT2 = "#666666"
GRID = "#e6e6e6"

plt.rcParams.update({
    "font.family": "sans-serif",
    "font.sans-serif": ["Helvetica", "Arial", "DejaVu Sans"],
    "font.size": 7,
    "axes.edgecolor": TEXT2,
    "axes.labelcolor": TEXT,
    "xtick.color": TEXT2,
    "ytick.color": TEXT2,
    "pdf.fonttype": 42,
})


def rows(name):
    with open(HERE / name) as f:
        return list(csv.DictReader(f))


def sirius():
    out = []
    for r in rows("tpch22_sirius_vs_pim.csv"):
        base = float(r["sirius_wall_ms"])
        total = float(r["sirius_pim_wall_ms"])
        pim = float(r["pim_phase_ms"]) if r["gate_pick"] != "gpu" else 0.0
        if r["gate_pick"] == "gpu":
            total = base
        out.append((r["query"], base, pim, total - pim))
    return out


def cuda():
    out = []
    for r in rows("tpch22_baremetal_vs_pim.csv"):
        base = float(r["base_ms"])
        total = float(r["gated_ms"])
        pim = float(r["pim_phase_ms"]) if r["gate_pick"] != "gpu" else 0.0
        if r["gate_pick"] == "gpu":
            total = base
        out.append((r["query"], base, pim, total - pim))
    return out


def ssb_sirius():
    out = []
    for r in rows("ssb13_sirius_vs_pim.csv"):
        base = float(r["sirius_wall_ms"])
        if r["gate_pick"] == "gpu":
            out.append((ssb_label(r["query"]), base, 0.0, base)); continue
        pim = float(r["pim_phase_ms"])
        out.append((ssb_label(r["query"]), base, pim, float(r["sirius_pim_wall_ms"]) - pim))
    return out


def ssb_cuda():
    out = []
    with open(HERE.parent / "ssb" / "pim" / "results" / "composed_ssb.csv") as f:
        for r in csv.DictReader(f):
            base = float(r["base_ms"])
            if r["gate_pick"] == "gpu":
                out.append((ssb_label(r["query"]), base, 0.0, base)); continue
            pim = float(r["pim_phase_ms"])
            out.append((ssb_label(r["query"]), base, pim, float(r["gated_ms"]) - pim))
    return out


def ssb_label(q):
    """SSB queries are Q11..Q43 in the CSVs; print them as Q1.1..Q4.3."""
    return f"Q{q[1]}.{q[2]}"


def plot(data, fname, ymax, yticks, cap=None, size=(7.0, 1.4), legend_fs=7):
    fig, ax = plt.subplots(figsize=size)
    w = 0.36
    top = cap if cap else ymax
    for i, (q, base, pim, gpu) in enumerate(data):
        xg, xs = i - w / 2 - 0.02, i + w / 2 + 0.02
        ax.bar(xg, min(base, top), w, color=GRAY, linewidth=0)
        ax.bar(xs, pim, w, color=BLUE, linewidth=0)
        ax.bar(xs, min(gpu, top - pim), w, bottom=pim, color=ORANGE,
               edgecolor="white", linewidth=0.6 if pim > 0 else 0)
        if cap and base > cap:
            ax.text(i, cap * 1.01, f"{base:.1f}", ha="center", va="bottom",
                    fontsize=6, color=TEXT2)
    ax.set_xticks(range(len(data)))
    ax.set_xticklabels([d[0] for d in data], fontsize=legend_fs)
    ax.set_xlim(-0.6, len(data) - 0.4)
    ax.set_ylim(0, ymax)
    ax.set_yticks(yticks)
    ax.set_ylabel("Time (ms)", fontsize=legend_fs)
    ax.tick_params(axis="y", labelsize=legend_fs)
    ax.yaxis.grid(True, color=GRID, linewidth=0.6)
    ax.set_axisbelow(True)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.spines["left"].set_linewidth(0.6)
    ax.spines["bottom"].set_linewidth(0.6)
    ax.tick_params(length=0, pad=3)
    handles = [plt.Rectangle((0, 0), 1, 1, color=c) for c in (GRAY, BLUE, ORANGE)]
    ax.legend(handles, ["GPU only", "With Sieve: in the banks", "With Sieve: on the GPU"],
              loc="lower left", bbox_to_anchor=(0, 1.0), ncol=3, frameon=False,
              handlelength=1.0, handleheight=0.8, columnspacing=1.2, borderaxespad=0.2, fontsize=legend_fs,
              labelcolor=TEXT)
    fig.tight_layout(pad=0.2)
    for ext in ("pdf", "png"):
        fig.savefig(OUT / f"{fname}.{ext}", dpi=300)
    plt.close(fig)


if __name__ == "__main__":
    plot(sirius(), "fig_tpch22_sirius", ymax=45, yticks=[0, 10, 20, 30, 40], size=(7.0, 1.2))
    plot(cuda(), "fig_tpch22_cuda", ymax=2.15, yticks=[0, 0.5, 1.0, 1.5, 2.0], cap=2.0, size=(7.0, 1.2))
    if (HERE / "ssb13_sirius_vs_pim.csv").exists():
        plot(ssb_sirius(), "fig_ssb13_sirius", ymax=18, yticks=[0, 5, 10, 15], size=(3.45, 1.3), legend_fs=5.5)
    plot(ssb_cuda(), "fig_ssb13_cuda", ymax=1.9, yticks=[0, 0.5, 1.0, 1.5], size=(3.45, 1.3), legend_fs=5.5)
