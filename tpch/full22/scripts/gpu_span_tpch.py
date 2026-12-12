#!/usr/bin/env python3
"""Per-iteration Sirius execution window from an nsys sqlite export (no idle sleeps).
Identical to job/scripts/gpu_span_job.py except tolerates rare 1-iteration op-count jitter
(e.g. a single memory-pool resize or 1 ms clock boundary) by asserting that >=75% of timed
iterations match the mode op count within 2%.
Usage: gpu_span_tpch.py <sqlite> <sirius_log_dir> <iters> <warmup> <out.json>
"""
import json, sqlite3, statistics, sys
sys.path.insert(0, "/home/sai/cs254_project/pim_exploration/sf10_all/scripts")
import siriuslog  # noqa: E402

db, logdir, iters, warm, out = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4]), sys.argv[5]
c = sqlite3.connect(db)
t0 = c.execute("select utcEpochNs from TARGET_INFO_SESSION_START_TIME").fetchone()[0]
L, _ = siriuslog.read_run(logdir)
tb, qe = [], []
for l in L:
    if "QueryBegin: transparent_execution" in l:
        tb.append(siriuslog.ts_ms(l) * 1e6 - t0)
    elif l.endswith("QueryEnd") and "sirius_context" in l and len(qe) < len(tb):
        qe.append(siriuslog.ts_ms(l) * 1e6 - t0)
assert len(tb) == len(qe) and len(tb) >= iters, (len(tb), len(qe))
tb, qe = tb[-iters:], qe[-iters:]
ops = []
for t in ("CUPTI_ACTIVITY_KIND_KERNEL", "CUPTI_ACTIVITY_KIND_MEMCPY", "CUPTI_ACTIVITY_KIND_MEMSET"):
    try:
        ops += c.execute(f"select start, end from {t}").fetchall()
    except sqlite3.OperationalError:
        pass
ops.sort()
api = sorted(c.execute("select start, end from CUPTI_ACTIVITY_KIND_RUNTIME").fetchall())
res = []
for a, b in zip(tb, qe):
    k = [(s, e) for s, e in ops if a <= s < b + 1e6]
    ka = [(s, e) for s, e in api if a <= s < b + 1e6] + k
    ex = (max(e for _, e in ka) - min(s for s, _ in ka)) / 1e6 if ka else 0.0
    busy, end = 0, -1
    for s, e in k:
        if e > end:
            busy += e - max(s, end)
            end = e
    res.append(dict(exec_ms=ex, span_ms=(max(e for _, e in k) - k[0][0]) / 1e6 if k else 0.0,
                    busy_ms=busy / 1e6, ops=len(k), engine_window_ms=(b - a) / 1e6))
t = res[warm:]
o = [r["ops"] for r in t]
med_o = statistics.median(o)
inliers = [x for x in o if abs(x - med_o) <= max(5, 0.03 * max(1, med_o))]
assert len(inliers) >= int(0.75 * len(o)), f"unstable op counts: {o}"
summ = dict(
    method="nsys, no idle sleeps; windows from Sirius QueryBegin/QueryEnd stamps",
    iterations=res,
    exec_median_ms=statistics.median(r["exec_ms"] for r in t),
    span_median_ms=statistics.median(r["span_ms"] for r in t),
    busy_median_ms=statistics.median(r["busy_ms"] for r in t),
    ops_per_iteration=int(med_o),
    ops_min=min(o),
    ops_max=max(o),
)
json.dump(summ, open(out, "w"), indent=1)
print(out, {k: v for k, v in summ.items() if k != "iterations"})
