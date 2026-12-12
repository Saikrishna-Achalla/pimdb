"""JOB: Sirius alone vs Sirius + PIM (with planning) per query -> plots/job_sirius_vs_pim.png"""
import csv, math, re, statistics
import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
import numpy as np
J = "/home/sai/cs254_project/job"
rows = list(csv.DictReader(open(f"{J}/results/composed.csv")))
rows.sort(key=lambda r: (int(re.match(r"\d+", r["query"]).group()), r["query"]))
f = lambda k: np.array([float(r[k]) for r in rows])
gm = lambda xs: math.exp(statistics.mean(map(math.log, xs)))
INK, TEAL, CORAL, SAND, MUST = "#26241f", "#2e716c", "#d4573a", "#ddd5c4", "#b38a17"
x = np.arange(len(rows)); w = 0.4
fig, (ax, bx) = plt.subplots(2, 1, figsize=(24, 10), gridspec_kw=dict(height_ratios=[2.2, 1]), sharex=True)
ax.bar(x - w / 2, f("sirius_ms"), w, color=TEAL, label="Sirius alone (wall, with planning)")
parts = [("original_planning_ms", SAND, "planning (original query)"),
         ("pim_ms", CORAL, "PIM bank phases (sim: scans, ACT/PRE, switches, hand-offs)"),
         (None, MUST, "GPU charges (dictionary LIKE, row bitmaps, windows, survivor tables)"),
         ("remainder_exec_ms", INK, "Sirius remainder on survivor tables")]
bot = np.zeros(len(rows))
for k, c, lab in parts:
    v = (f("dict_like_ms") + f("rows_ms") + f("window_map_ms") + f("survivor_ms")) if k is None else f(k)
    ax.bar(x + w / 2, v, w, bottom=bot, color=c, label=lab); bot += v
ax.set_ylabel("time (ms)"); ax.grid(axis="y", color="#e3dac8", lw=0.8); ax.set_axisbelow(True)
ax.legend(frameon=False, loc="upper left", ncol=3, fontsize=10)
s = f("speedup")
ax.set_title(f"JOB (IMDB, {len(rows)} queries), RTX 5070: Sirius alone vs Sirius + PIM — geomean speedup {gm(s):.2f}x "
             f"(no planning {gm(f('speedup_no_planning')):.2f}x), total {f('sirius_ms').sum():.0f} → "
             f"{f('sirius_pim_ms').sum():.0f} ms", loc="left", fontsize=13, color=INK)
bx.bar(x, s, 0.7, color=[CORAL if v >= 1 else "#8c8577" for v in s])
bx.axhline(1, color=INK, lw=0.8); bx.axhline(gm(s), color=CORAL, lw=1, ls="--")
bx.text(len(rows) - 0.5, gm(s), f" geomean {gm(s):.2f}x", va="bottom", ha="right", color=CORAL, fontsize=10)
bx.set_ylabel("speedup (with planning)"); bx.grid(axis="y", color="#e3dac8", lw=0.8); bx.set_axisbelow(True)
bx.set_xticks(x); bx.set_xticklabels([r["query"] for r in rows], rotation=90, fontsize=7); bx.set_xlim(-0.7, len(rows) - 0.3)
for a in (ax, bx):
    for sp in ("top", "right"): a.spines[sp].set_visible(False)
fig.tight_layout(); fig.savefig(f"{J}/plots/job_sirius_vs_pim.png", dpi=150)
print("saved")
