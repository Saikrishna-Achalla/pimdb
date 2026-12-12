"""Sirius (RTX 5070) wall time per JOB query: results/sirius/summary.csv + plots/sirius_job.png"""
import json, glob, csv, re, statistics, math
import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
J = "/home/sai/cs254_project/job"
def key(q): m = re.match(r"(\d+)(\w)", q); return int(m.group(1)), m.group(2)
rows = []
for f in glob.glob(f"{J}/results/sirius/*/timing.json"):
    q = f.split("/")[-2]; j = json.load(open(f))
    rows.append(dict(q=q, sirius_ms=j["median_ms"], planning_ms=j["log_split_median_ms"]["planning"],
                     engine_ms=j["log_split_median_ms"]["engine"], duckdb_cpu_ms=j["cpu"]["median_ms"],
                     matches_duckdb=j["gpu_equals_cpu"], result_rows=j["result_rows"]))
rows.sort(key=lambda r: key(r["q"]))
with open(f"{J}/results/sirius/summary.csv", "w", newline="") as fh:
    w = csv.DictWriter(fh, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
gm = lambda xs: math.exp(statistics.mean(math.log(x) for x in xs))
s = [r["sirius_ms"] for r in rows]; c = [r["duckdb_cpu_ms"] for r in rows]
print(f"n={len(rows)} all_match={all(r['matches_duckdb'] for r in rows)} sirius total {sum(s):.0f} ms geomean {gm(s):.2f} "
      f"median {statistics.median(s)} max {max(s)} ({rows[s.index(max(s))]['q']}); duckdb-cpu total {sum(c):.0f} geomean {gm(c):.2f}")
INK, PLAN, ENG, CPU = "#26241f", "#ddd5c4", "#2e716c", "#d4573a"
fig, ax = plt.subplots(figsize=(22, 6.5)); x = range(len(rows))
en = [min(r["engine_ms"], r["sirius_ms"]) for r in rows]; rest = [r["sirius_ms"] - e for r, e in zip(rows, en)]
ax.bar(x, en, color=ENG, width=0.8, label="Sirius execution (Sirius log)")
ax.bar(x, rest, bottom=en, color=PLAN, width=0.8, label="SQL parse + planning + hand-off (wall − execution)")
ax.set_ylabel("warm median wall time (ms)")
ax.set_xticks(list(x)); ax.set_xticklabels([r["q"] for r in rows], rotation=90, fontsize=7)
ax.set_xlim(-0.7, len(rows) - 0.3); ax.grid(axis="y", color="#e3dac8", lw=0.8); ax.set_axisbelow(True)
for sp in ("top", "right"): ax.spines[sp].set_visible(False)
ax.set_title(f"JOB (IMDB, 113 queries) on Sirius, RTX 5070, data pinned in GPU memory — geomean {gm(s):.1f} ms, "
             f"total {sum(s):.0f} ms", loc="left", fontsize=13, color=INK)
ax.legend(frameon=False, loc="upper left", ncol=2)
fig.tight_layout(); fig.savefig(f"{J}/plots/sirius_job.png", dpi=150)
