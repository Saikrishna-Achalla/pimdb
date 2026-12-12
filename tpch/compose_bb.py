#!/usr/bin/env python3
"""End-to-end TPC-H times on the bare-bones, filter-only PU (bare.py, sirius/make_bb_sql.py): Sirius alone and
Sirius + PIM only (the own-chain configurations are not re-measured on this PU).

  sirius      = Sirius alone, unchanged from compose.py: the better of its two layouts per timing basis
  sirius+pim  = PIM part + 2 gap + Sirius remainder on the bitmap flag (the better of bbrem / bbrem_norm per timing
                basis, for Q12, Q14, Q19)
  PIM part    = simulated scan (bare.py: every filter in the bank, one PRD per bank per step for the bitmap, 24
                channels, slowest) + read latency of the last PRD (27 tCK) + 2 mode switches (2 x 150 ns, compose.SWITCH_MS). The bitmap (7.5 MB at SF10) lands in the
                32 MB L2 landing region as it streams, so no landing charge.
  gap         = measured kernel hand-off gap (results/gpu_q<q>_sf<sf>.csv, as compose.py)
    compose_bb.py [sf=10] -> results/tpch_bb_composed.csv
"""
import csv, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import compose as C                                                  # noqa: E402

FIELDS = ["query", "sf", "engine", "pim", "timing", "total_ms", "pim_scan_ms", "gap_ms", "gpu_ms",
          "outside_gpu_window_ms", "speedup_vs_engine_alone", "pcmp_per_step", "tck_per_step", "selected",
          "remainder_layout", "result_ok", "source"]


def has(q, case):
    return os.path.exists(os.path.join(C.RES, "sirius", f"q{q}_{case}", "gpu_span.json"))


def query(q, sf):
    b = C.J(f"bb_q{q}_sf{sf}.json")
    assert b["functional_ok"]
    pim = b["scan_ms"] + C.READ_LAT_MS + C.SWITCH_MS
    gap = float(next(csv.DictReader(open(os.path.join(C.RES, f"gpu_q{q}_sf{sf}.csv"))))["gap_ms"])
    dw, dn = C.sirius(q, "alone")
    nw, nn = C.sirius(q, "alone_norm") if has(q, "alone_norm") else (dw, dn)
    s1 = {"with_planning": min(dw, nw), "no_planning": min(dn, nn)}
    rem = {k: C.sirius(q, k) for k in ("bbrem", "bbrem_norm") if has(q, k)}
    rows = []
    for i, tb in enumerate(("with_planning", "no_planning")):
        lay, (rw, rn) = min(rem.items(), key=lambda kv: kv[1][i])
        r_ms = (rw, rn)[i]
        common = dict(query=f"Q{q}", sf=sf, engine="sirius", timing=tb, pcmp_per_step=b["pcmp_per_step"],
                      tck_per_step=round(b["tck_per_step"], 1), selected=b["selected"], result_ok=1,
                      source=f"sim: bb_q{q}_sf{sf}.json; sirius: sirius/q{q}_{{alone,alone_norm,bbrem,bbrem_norm}}")
        rows.append(dict(common, pim=0, total_ms=round(s1[tb], 4), pim_scan_ms=0, gap_ms=0, gpu_ms=round(min(dn, nn), 4),
                         outside_gpu_window_ms=round(s1[tb] - min(dn, nn), 4), speedup_vs_engine_alone=1.0,
                         remainder_layout=""))
        tot = pim + 2 * gap + r_ms
        rows.append(dict(common, pim=1, total_ms=round(tot, 4), pim_scan_ms=round(pim, 4), gap_ms=round(2 * gap, 4),
                         gpu_ms=round(rem[lay][1], 4), outside_gpu_window_ms=round(r_ms - rem[lay][1], 4),
                         speedup_vs_engine_alone=round(s1[tb] / tot, 3), remainder_layout=lay))
    return rows


def main():
    sf = int(sys.argv[1]) if len(sys.argv) > 1 else 10
    rows = [r for q in (1, 6, 12, 14, 15, 19) for r in query(q, sf)]
    with open(os.path.join(C.RES, "tpch_bb_composed.csv"), "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    print(f"{'q':>4} {'pim':>3} {'timing':>14} {'total_ms':>9} {'pim_ms':>7} {'speedup':>8} {'layout':>11}")
    for r in rows:
        print(f"{r['query']:>4} {r['pim']:>3} {r['timing']:>14} {r['total_ms']:9.4f} {r['pim_scan_ms']:7.4f} "
              f"{r['speedup_vs_engine_alone']:7.2f}x {r['remainder_layout']:>11}")


if __name__ == "__main__":
    main()
