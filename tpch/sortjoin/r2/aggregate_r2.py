#!/usr/bin/env python3
"""Combine the 3 GPU runs (results/gpu/{tree,dbgen}/run1..3, written by gpu/run_all.sh) into
results/gpu/r2_chains.csv: one row per (layout, query, variant) with the median of the three run medians (each run
median = median of 25 reps), the three values, and the per-op times of the run closest to the median."""
import csv, glob, os, statistics

H = os.path.dirname(os.path.abspath(__file__))
G = os.path.join(H, "results", "gpu")


def main():
    rows = {}
    for lay in ("tree", "dbgen"):
        for run in sorted(glob.glob(os.path.join(G, lay, "run*"))):
            for f in glob.glob(os.path.join(run, "*chains*.csv")):
                for r in csv.DictReader(open(f)):
                    k = (lay, r["query"], r["variant"])
                    rows.setdefault(k, []).append(r)
    out = []
    for (lay, q, v), rs in sorted(rows.items()):
        ts = [float(r["total_ms"]) for r in rs]
        med = statistics.median(ts)
        best = min(rs, key=lambda r: abs(float(r["total_ms"]) - med))
        out.append(dict(layout=lay, query=q, variant=v, total_ms=round(med, 4), runs=";".join(f"{t:.4f}" for t in ts),
                        result_ok=int(all(r["result_ok"] == "1" for r in rs)), n_ops=best["n_ops"],
                        op_ms=best["op_ms"], note=best["note"]))
    with open(os.path.join(G, "r2_chains.csv"), "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(out[0]))
        w.writeheader()
        w.writerows(out)
    bad = [r for r in out if not r["result_ok"]]
    print(len(out), "rows;", "all checks ok" if not bad else f"FAILED: {bad}")


if __name__ == "__main__":
    main()
