#!/usr/bin/env python3
"""Per-iteration Sirius execution window from an nsys sqlite export of the ordinary timing script (no idle sleeps:
idle gaps let the GPU drop clocks and inflate short windows, observed for the Q15 remainder: 3.9 -> 7.6 ms over the
iterations with 0.3 s sleeps, against a 3 ms engine time without them).

Iterations are delimited by Sirius' own log: `QueryBegin: transparent_execution` (after SQL parsing/planning) to
`QueryEnd`, 1 ms stamps on the host clock, mapped to the nsys timeline through TARGET_INFO_SESSION_START_TIME (as
pim_exploration/sf10_all/scripts/nsys_breakdown.py). GPU ops (kernel, memcpy, memset) that start inside
[QueryBegin stamp, QueryEnd stamp + 1 ms) belong to the iteration. Reported per iteration:
  exec_ms : first -> last of {GPU ops, CUDA runtime API calls on the host} = Sirius' execution without parsing and
            planning, including its host-side engine work that drives the GPU (allocation, launches, syncs, copies of
            the result). This is the "no planning" time used in compose.py.
  span_ms : first GPU op start -> last GPU op end (GPU-side window only).
  busy_ms : union of GPU op intervals.
Median over the timed iterations (after <warmup>). The GPU op count per timed iteration must be constant (checked).
    gpu_span.py <sqlite> <sirius_log_dir> <iters> <warmup> <out.json>
"""
import json, sqlite3, statistics, sys
sys.path.insert(0, "/home/sai/cs254_project/pim_exploration/sf10_all/scripts")
import siriuslog                                                      # noqa: E402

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
    res.append(dict(exec_ms=ex, span_ms=(max(e for _, e in k) - k[0][0]) / 1e6 if k else 0.0, busy_ms=busy / 1e6, ops=len(k),
                    engine_window_ms=(b - a) / 1e6))
t = res[warm:]
o = [r["ops"] for r in t]  # JOB copy: Sirius varies the GPU op count slightly on some queries; allow <= 2 %
assert max(o) - min(o) <= 0.02 * max(o), o
summ = dict(method="nsys, no idle sleeps; windows from Sirius QueryBegin/QueryEnd stamps", iterations=res,
            exec_median_ms=statistics.median(r["exec_ms"] for r in t),
            span_median_ms=statistics.median(r["span_ms"] for r in t),
            busy_median_ms=statistics.median(r["busy_ms"] for r in t), ops_per_iteration=t[0]["ops"], ops_min=min(o), ops_max=max(o))
json.dump(summ, open(out, "w"), indent=1)
print(out, {k: v for k, v in summ.items() if k != "iterations"})
