#!/usr/bin/env python3
"""HILL-CLIMB offload gate: send a query's scan filters to the banks only if the estimated pass rate is below a fixed
threshold (GATE = 0.5, fixed before looking at any result; any value between 0.05 and 0.95 gives the same decisions
on these six queries).

Estimate (only information available before running): per-block min/max of every filter column (a zone map, one
block = one parquet row group of the base table, 1,071,448 rows; kept at load time, like parquet's own row-group
statistics). Within a block a column's codes are assumed uniform over [min, max]:
  range lo..hi       -> overlap(lo..hi, min..max) / (max - min + 1)
  inverted           -> 1 - that
  SET / AND / OR     -> first estimate / product (independence) / p + q - p q
The block estimates are weighted by block row counts. Filters are the bank's own plan (bare.plan), so the gate sees
exactly what would be offloaded.
Cost: the estimate itself (arithmetic over the zone maps already in memory) is timed here (median of 200, Python,
an upper bound for a compiled planner) and charged to the query whether or not it is offloaded. Building the zone
maps is a load-time cost (like writing parquet statistics) and is not charged.
    gate_hc.py [sf=10] -> results/hc/gate.json  {"<q>": {"est": p, "true": p, "offload": bool, "cost_ms": ms}}
"""
import json, os, statistics, sys, time
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import bare as B                                                     # noqa: E402

GATE, BLOCK = 0.5, 1071448


def zone_maps(filters, sf):
    zm, cache = {}, {}
    for col, *_ in filters:
        npz, _, _, _, bits = B.COL[col]
        if npz not in cache:
            cache[npz] = np.load(os.path.join(HERE, "cache", f"{npz}_sf{sf}.npz"))
        x = cache[npz][col]
        starts = np.arange(0, len(x), BLOCK)
        zm[col] = (np.minimum.reduceat(x, starts).astype(np.int64), np.maximum.reduceat(x, starts).astype(np.int64),
                   np.diff(np.append(starts, len(x))), bits)
    return zm


def estimate(filters, zm):
    p = None
    for col, lo, hi, op, inv in filters:
        mn, mx, n, bits = zm[col]
        lo = B.TMIN[bits] if lo is None else lo
        hi = B.TMAX[bits] if hi is None else hi
        f = np.clip(np.minimum(hi, mx) - np.maximum(lo, mn) + 1, 0, None) / (mx - mn + 1)
        if inv:
            f = 1 - f
        p = f if op == "SET" else (p * f if op == "AND" else p + f - p * f)
    return float((p * n).sum() / n.sum())


def main():
    sf = int(sys.argv[1]) if len(sys.argv) > 1 else 10
    out = {}
    for q in (1, 6, 12, 14, 15, 19):
        filters, _ = B.plan(q, sf)
        zm = zone_maps(filters, sf)
        ts = []
        for _ in range(200):
            t = time.perf_counter()
            est = estimate(filters, zm)
            ts.append((time.perf_counter() - t) * 1e3)
        b = json.load(open(os.path.join(HERE, "results", f"bb_q{q}_sf{sf}.json")))
        out[str(q)] = dict(est=round(est, 5), true=round(b["selected"] / b["n"], 5), offload=est < GATE,
                           cost_ms=round(statistics.median(ts), 4), blocks=int(len(zm[filters[0][0]][0])))
        print(q, out[str(q)])
    json.dump(out, open(os.path.join(HERE, "results", "hc", "gate.json"), "w"), indent=1)


if __name__ == "__main__":
    main()
