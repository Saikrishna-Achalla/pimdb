#!/usr/bin/env python3
"""End-to-end TPC-H times with plan-level look-ahead (lookahead.py, sirius/make_la_sql.py), Q12, Q14, Q19, next to
Sirius alone and the bare-bones Sirius + PIM of compose_bb.py.

  sirius            = Sirius alone (compose_bb.py: the better of its two layouts per timing basis)
  sirius+pim (bb)   = compose_bb.py, one bitmap (WHERE filters only)
  sirius+pim (la)   = PIM scan of all bitmaps (lookahead.py, 24 channels, slowest) + 27 tCK read latency + 2 mode switches (2 x 150 ns) + 2 gap
                      + Sirius remainder on the flags (the better of larem / laremx)
    compose_la.py [sf=10] -> results/tpch_la_composed.csv
"""
import csv, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import compose as C                                                  # noqa: E402
import compose_bb as CB                                              # noqa: E402

FIELDS = ["query", "sf", "timing", "sirius_ms", "bb_ms", "la_ms", "la_pim_scan_ms", "la_gap_ms", "la_rem_ms",
          "la_rem_gpu_ms", "la_sql", "bitmaps", "pcmp_per_step", "tck_per_step", "bitmap_MB", "speedup_bb", "speedup_la"]


def main():
    sf = int(sys.argv[1]) if len(sys.argv) > 1 else 10
    rows = []
    for q in (12, 14, 19):
        bb = {(r["timing"], r["pim"]): r for r in CB.query(q, sf)}
        L = C.J(f"la_q{q}_sf{sf}.json")
        assert L["functional_ok"]
        pim = L["scan_ms"] + C.READ_LAT_MS + C.SWITCH_MS
        gap = float(next(csv.DictReader(open(os.path.join(C.RES, f"gpu_q{q}_sf{sf}.csv"))))["gap_ms"])
        rem = {k: C.sirius(q, k) for k in ("larem", "laremx") if CB.has(q, k)}
        for i, tb in enumerate(("with_planning", "no_planning")):
            s1 = bb[(tb, 0)]["total_ms"]
            b = bb[(tb, 1)]["total_ms"]
            lay, (rw, rn) = min(rem.items(), key=lambda kv: kv[1][i])
            r_ms = (rw, rn)[i]
            tot = pim + 2 * gap + r_ms
            rows.append(dict(query=f"Q{q}", sf=sf, timing=tb, sirius_ms=s1, bb_ms=b, la_ms=round(tot, 4),
                             la_pim_scan_ms=round(pim, 4), la_gap_ms=round(2 * gap, 4), la_rem_ms=round(r_ms, 4),
                             la_rem_gpu_ms=round(rn, 4), la_sql=lay, bitmaps=len(L["bitmaps"]), pcmp_per_step=L["pcmp_per_step"],
                             tck_per_step=round(L["tck_per_step"], 1), bitmap_MB=round(L["bitmap_MB"], 1),
                             speedup_bb=round(s1 / b, 3), speedup_la=round(s1 / tot, 3)))
    with open(os.path.join(C.RES, "tpch_la_composed.csv"), "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    for r in rows:
        print(r)


if __name__ == "__main__":
    main()
