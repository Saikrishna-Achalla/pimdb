#!/usr/bin/env python3
"""HILL-CLIMB composition of Sirius alone vs Sirius + PIM (bare-bones PU), from runs under results/hc/<run>/.

Same rule as compose_bb.py:
  Sirius alone  = the better of its layouts per timing basis (here: alone, alone_norm, and alone_<tag> = the
                  denormalized table with the hand-off's storage rule, when present).
  Sirius + PIM  = PIM part (bb_q<q>_sf10.json scan + 27 tCK + 2 x 150 ns mode switch) + 2 x measured hand-off gap
                  + extra GPU work charged by the configuration (extra_ms, e.g. a measured gather kernel)
                  + the Sirius remainder (better of the configuration's layouts per timing basis).
Timing bases: with_planning = DuckDB .timer wall median of the 12 timed iterations; no_planning = nsys exec median.
Several runs: each case's value is the median over runs of its per-run median; per-run geomeans are also printed.
    compose_hc.py <config_name> <rem_case,rem_case2,...> <run1,run2,...> [extra_json] [gate_json]
      extra_json: {"<q>" or "<q>:<case>": {"with_planning": ms, "no_planning": ms}} added to Sirius + PIM
      gate_json : {"<q>": {"offload": bool, "cost_ms": ms}}; offload=false -> Sirius + PIM := Sirius alone + cost
  -> results/hc/composed_<config_name>.csv
"""
import csv, json, math, os, statistics, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import compose as C                                                  # noqa: E402

HC = os.path.join(C.RES, "hc")
QS = (1, 6, 12, 14, 15, 19)


def case(run, q, c):
    d = os.path.join(HC, run, f"q{q}_{c}")
    if not os.path.exists(os.path.join(d, "gpu_span.json")):
        return None
    t = json.load(open(os.path.join(d, "timing.json")))
    assert t["gpu_equals_cpu"], (run, q, c)
    return t["median_ms"], json.load(open(os.path.join(d, "gpu_span.json")))["exec_median_ms"]


def pim_part(q):
    b = C.J(f"bb_q{q}_sf10.json")
    assert b["functional_ok"]
    gap = float(next(csv.DictReader(open(os.path.join(C.RES, f"gpu_q{q}_sf10.csv"))))["gap_ms"])
    return b["scan_ms"] + C.READ_LAT_MS + C.SWITCH_MS, 2 * gap


def best(vals, i):
    vals = {k: v for k, v in vals.items() if v is not None}
    k = min(vals, key=lambda k: vals[k][i])
    return k, vals[k][i]


def compose(runs, rems, extra, gate):
    """-> rows, per-basis geomean, using value = median over runs"""
    rows, gm = [], {}
    for i, tb in enumerate(("with_planning", "no_planning")):
        sp = []
        for q in QS:
            def med(c):
                v = [case(r, q, c) for r in runs]
                v = [x for x in v if x is not None]
                return (statistics.median(x[0] for x in v), statistics.median(x[1] for x in v)) if v else None
            base = {c: med(c) for c in ("alone", "alone_norm", "alone_rg", "alone_norm_rg")}
            bl, b = best(base, i)
            pim, gap = pim_part(q)
            g = gate.get(str(q), {"offload": True, "cost_ms": 0.0})
            if g["offload"]:
                exf = lambda c: extra.get(f"{q}:{c}", extra.get(str(q), {})).get(tb, 0.0)
                cand = {c: med(c) for c in rems}
                cand = {c: (v[0] + exf(c), v[1] + exf(c)) if v else None for c, v in cand.items()}
                rl, r = best(cand, i)                        # layouts compared including their extra GPU work
                ex = exf(rl)
                r -= ex
                tot = pim + gap + ex + r + g["cost_ms"]
            else:
                rl, r, ex, tot = "gate: not offloaded", b, 0.0, b + g["cost_ms"]
            sp.append(b / tot)
            rows.append(dict(query=f"Q{q}", timing=tb, sirius_ms=round(b, 3), sirius_layout=bl, sirius_pim_ms=round(tot, 3),
                             pim_ms=round(pim, 4), gap_ms=round(gap, 4), extra_ms=round(ex, 4), remainder_ms=round(r, 3),
                             remainder_case=rl, speedup=round(b / tot, 3)))
        gm[tb] = math.exp(sum(map(math.log, sp)) / len(sp))
    return rows, gm


def main():
    name, rems, runs = sys.argv[1], sys.argv[2].split(","), sys.argv[3].split(",")
    extra = json.load(open(sys.argv[4])) if len(sys.argv) > 4 and sys.argv[4] != "-" else {}
    gate = json.load(open(sys.argv[5])) if len(sys.argv) > 5 else {}
    rows, gm = compose(runs, rems, extra, gate)
    with open(os.path.join(HC, f"composed_{name}.csv"), "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    for r in rows:
        print(f"{r['query']:>4} {r['timing']:>14} alone {r['sirius_ms']:7.3f} ({r['sirius_layout']:>10}) +pim {r['sirius_pim_ms']:7.3f}"
              f" ({r['remainder_case']:>12}) {r['speedup']:6.3f}x")
    print(f"{name}: geomean with planning {gm['with_planning']:.3f}x, no planning {gm['no_planning']:.3f}x (median over runs {runs})")
    for r in runs:
        _, g = compose([r], rems, extra, gate)
        print(f"  run {r}: with planning {g['with_planning']:.3f}x, no planning {g['no_planning']:.3f}x")


if __name__ == "__main__":
    main()
