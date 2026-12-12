#!/usr/bin/env python3
"""Combine the sj_bench runs (results/gpu/run*/): per chain the median of the runs' medians; per query the summary
(best baseline plan, PIM-path GPU parts, GPU-built-bitmap pipeline).   aggregate.py [results/gpu]
Writes <dir>/chains_sf10.csv and <dir>/summary_sf10.csv and prints the summary table (markdown)."""
import csv, glob, os, statistics, sys

D = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results", "gpu")
runs = sorted(glob.glob(os.path.join(D, "run*")))
chains, summ = {}, {}
for r in runs:
    for f in glob.glob(os.path.join(r, "sj_chains_*.csv")):
        for row in csv.DictReader(open(f)):
            chains.setdefault((row["query"], row["variant"]), []).append(row)
    for f in glob.glob(os.path.join(r, "sj_summary_*.csv")):
        for row in csv.DictReader(open(f)):
            summ.setdefault(row["query"], []).append(row)
order = []
for (q, v) in chains:
    if q not in order:
        order.append(q)

out = []
for (q, v), rows in chains.items():
    t = [float(x["total_ms"]) for x in rows]
    med = statistics.median(t)
    rep = min(rows, key=lambda x: abs(float(x["total_ms"]) - med))     # the run closest to the median, for op times
    out.append(dict(query=q, variant=v, total_ms=f"{med:.4f}", runs=";".join(f"{x:.4f}" for x in t),
                    result_ok=int(all(x["result_ok"] == "1" for x in rows)), n_ops=rep["n_ops"], op_ms=rep["op_ms"],
                    note=rep["note"]))
with open(os.path.join(D, "chains_sf10.csv"), "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(out[0].keys()))
    w.writeheader()
    w.writerows(out)
T = {(o["query"], o["variant"]): float(o["total_ms"]) for o in out}
OK = {(o["query"], o["variant"]): o["result_ok"] for o in out}


def med(rows, k):
    v = [float(r[k]) for r in rows if r[k] != ""]
    return statistics.median(v) if v else None


res = []
for q, rows in summ.items():
    base = {v[5:]: t for (qq, v), t in T.items() if qq == q and v.startswith("base_")}
    if not base:   # variants (Q4b, Q7s, Q20L) share the parent query's baselines
        parent = q.rstrip("bsL")
        base = {v[5:]: t for (qq, v), t in T.items() if qq == parent and v.startswith("base_")}
    best = min(base, key=base.get)
    has_pim = (q, "pim_rem") in T
    gap = med(rows, "gap_ms")
    r = dict(query=q, base_best_ms=round(base[best], 4), base_best_plan=best,
             base_plans=";".join(f"{k}={v:.4f}" for k, v in base.items()))
    if has_pim:
        parent = q.rstrip("bsL")
        dim = T.get((q, "pim_dim"), T.get((parent, "pim_dim"), 0.0))   # Q20L shares Q20's dimension work and windows
        win = T.get((q, "pim_win"), T.get((parent, "pim_win"), 0.0))
        rem = T[(q, "pim_rem")]
        gb = T[(q, "gpubm")]
        # parts of the GPU-built pipeline: scale the median run's split to the median total
        sp = [(float(x["gpubm_dim_ms"]), float(x["gpubm_bank_ms"]), float(x["gpubm_rem_ms"]), float(x["gpubm_ms"]))
              for x in rows]
        d0, b0, r0, t0 = min(sp, key=lambda z: abs(z[3] - gb))
        r.update(pim_dim_ms=round(dim, 4), pim_win_ms=round(win, 4), pim_rem_ms=round(rem, 4),
                 pim_gpu_ms=round(dim + win + rem, 4), gap_ms=round(gap, 4),
                 pim_gpu_plus_2gaps_ms=round(dim + win + rem + 2 * gap, 4),
                 gpubm_ms=round(gb, 4), gpubm_dim_ms=round(d0, 4), gpubm_bank_ms=round(b0, 4), gpubm_rem_ms=round(r0, 4),
                 survivors=rows[0]["survivors"],
                 ok=int(all(OK.get((q, v), 1) for v in ["pim_rem", "gpubm"]) and all(x["ok_base"] == "1" for x in rows)
                        and all(x["bitmap_match"] == "1" for x in rows)))
    else:
        r.update(gap_ms=round(gap, 4), survivors=rows[0]["survivors"], ok=int(all(x["ok_base"] == "1" for x in rows)))
    res.append(r)
keys = ["query", "base_best_ms", "base_best_plan", "base_plans", "pim_dim_ms", "pim_win_ms", "pim_rem_ms", "pim_gpu_ms",
        "gap_ms", "pim_gpu_plus_2gaps_ms", "gpubm_ms", "gpubm_dim_ms", "gpubm_bank_ms", "gpubm_rem_ms", "survivors", "ok"]
with open(os.path.join(D, "summary_sf10.csv"), "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=keys)
    w.writeheader()
    for r in res:
        w.writerow({k: r.get(k, "") for k in keys})
print(f"runs: {len(runs)}")
print("| Query | Baseline best (plan) | Dim filters + S | Windows | Remainder on bank bitmap | PIM-path GPU total | "
      "GPU-built-bitmap pipeline (dim / bitmap / rest) | Bank survivors | Correct |")
print("|---|---|---|---|---|---|---|---|---|")
for r in res:
    if "pim_rem_ms" in r:
        print(f"| {r['query']} | {r['base_best_ms']:.3f} ({r['base_best_plan']}) | {r['pim_dim_ms']:.3f} | "
              f"{r['pim_win_ms']:.3f} | {r['pim_rem_ms']:.3f} | {r['pim_gpu_ms']:.3f} | {r['gpubm_ms']:.3f} "
              f"({r['gpubm_dim_ms']:.3f} / {r['gpubm_bank_ms']:.3f} / {r['gpubm_rem_ms']:.3f}) | {r['survivors']} | "
              f"{'yes' if r['ok'] else 'NO'} |")
    else:
        print(f"| {r['query']} | {r['base_best_ms']:.3f} ({r['base_best_plan']}) | - | - | - | - | - | "
              f"{r['survivors']} (after part) | {'yes' if r['ok'] else 'NO'} |")
print("\nbaseline plans:")
for r in res:
    print(f"  {r['query']}: {r['base_plans']}")
print("gap ms:", [r["gap_ms"] for r in res][:1])
