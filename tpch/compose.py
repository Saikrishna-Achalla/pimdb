#!/usr/bin/env python3
"""End-to-end TPC-H times for the four configurations of notes/20 D2 (component C10). Phase 1: Q1, Q6, Q12, Q14, Q15, Q19.

  1 sirius      = Sirius alone, the better of its two layouts per timing basis (denormalized as the PIM side, or
                  the original normalized join; rows sirius_denorm and sirius_norm keep both). Wall: median of 12 timed iterations
                  (1 ms resolution of DuckDB's .timer). No-planning: Sirius' execution from an nsys trace of the same
                  script (no idle sleeps), first -> last of {GPU ops, CUDA runtime calls} inside each iteration's
                  QueryBegin(transparent_execution) .. QueryEnd window (sirius/gpu_span.py, exec_median_ms); drops SQL
                  parsing/planning and the CLI's result printing. For Q12 and Q14 the normalized-schema run is kept as a reference (engine sirius_norm).
  2 sirius+pim  = PIM part + 2 gap + Sirius remainder (Sirius running the rest of the query on the read-out partials or
                  the landed stream)
  3 own         = best plan order of the general operator chain (measured, wall, L2 scrubbed, median)
  4 own+pim     = PIM part + 2 gap + own remainder (same operators on the read-out partials / landed stream)
PIM part (simulated, slowest of 24 channels):
  in-bank (Q1, Q6): scan incl. constants and read-out PRDs + read latency of the last PRD (27 tCK) + 2 mode switches (2 x 150 ns)
  streamed (Q12, Q14, Q15, Q19): scan incl. count words and every drain PRD + 25 tCK end-of-scan flush fix (the plan issues the flush
                  2 tCK after its count word; it needs 27, as join/compose_stream.py) + land (stream bytes beyond the
                  32 MB L2 landing region written at 591 GB/s; 0 at SF10)
    compose.py [sf=10]  -> results/tpch_composed.csv, results/tpch_plot_data.csv
"""
import csv, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
RES = os.path.join(HERE, "results")
TCK_MS = 0.571 / 1e6
READ_LAT_MS = 27 * TCK_MS
# Mode switch: the channel enters PIM mode before the scan and leaves it after (Membrane / Samsung HBM-PIM method: a
# mode-register write; in PIM mode a normal column command means a PIM command). JESD239F leaves tMRD / tMOD to the
# vendor, so the cost is Membrane's 150 ns ("RT mode switching", TACO 2025 sec. 4.4), charged per switch (not per
# round trip), two switches per PIM phase. pim_exploration/notes/25_ll_code_interleaving.md.
MODE_SWITCH_MS = 150e-6
MODE_SWITCHES = 2
SWITCH_MS = MODE_SWITCHES * MODE_SWITCH_MS
LAND_MB, WRITE_GBPS = 32.0, 24.617 * 24


def J(*p):
    return json.load(open(os.path.join(RES, *p)))


def sirius(q, case):
    t = J("sirius", f"q{q}_{case}", "timing.json")
    assert t["gpu_equals_cpu"], (q, case)
    return t["median_ms"], J("sirius", f"q{q}_{case}", "gpu_span.json")["exec_median_ms"]


def pim_part(q, sf):
    p = J(f"pim_q{q}_sf{sf}.json")
    assert p["functional_ok"]
    if q in (1, 6):                                                    # in-bank aggregation, read-out PRDs in the scan
        return p["scan_ms"] + READ_LAT_MS + SWITCH_MS, 0.0
    assert p["count_to_drain_min_tck"] >= p["read_latency_tck"]
    fix = max(0, p["read_latency_tck"] - p["final_flush_gap_tck"]) * TCK_MS
    land = max(0.0, p["stream_MB"] - LAND_MB) / WRITE_GBPS
    return p["scan_ms"] + fix + land + SWITCH_MS, p["stream_MB"]


def query(q, sf):
    g = next(csv.DictReader(open(os.path.join(RES, f"gpu_q{q}_sf{sf}.csv"))))
    assert g["match_base"] == "1" and g["match_pim"] == "1"
    gap, rem, base = float(g["gap_ms"]), float(g["remainder_ms"]), float(g["base_ms"])
    pim, mb = pim_part(q, sf)
    dw, dn = sirius(q, "alone")                                       # denormalized (= original for Q6, Q15)
    s2w, s2n = sirius(q, "pimrem")
    has_norm = os.path.exists(os.path.join(RES, "sirius", f"q{q}_alone_norm", "gpu_span.json"))
    nw_, nn_ = sirius(q, "alone_norm") if has_norm else (dw, dn)
    # Sirius alone = the better of its two layouts, per timing basis (Sirius handles the copied string columns of the
    # denormalized table worse than the join: Q19 38 ms vs 18 ms execution)
    s1w, s1n = min(dw, nw_), min(dn, nn_)
    ref = [("sirius_denorm", dw, dn), ("sirius_norm", nw_, nn_)] if has_norm else []
    src = (f"sim: pim_q{q}_sf{sf}.json; gpu: gpu_q{q}_sf{sf}.csv; sirius: sirius/q{q}_*/{{timing,gpu_span}}.json")
    rows = []

    def add(engine, p, timing, total, scan, gap2, gpu, outside, alone):
        rows.append(dict(query=f"Q{q}", sf=sf, engine=engine, pim=p, timing=timing, total_ms=round(total, 4),
                         pim_scan_ms=round(scan, 4), gap_ms=round(gap2, 4), gpu_ms=round(gpu, 4),
                         outside_gpu_window_ms=round(outside, 4),
                         speedup_vs_engine_alone=round(alone / total, 3), stream_MB=round(mb, 3) if p else 0,
                         result_ok=1, source=src))
    add("sirius", 0, "with_planning", s1w, 0, 0, s1n, s1w - s1n, s1w)
    add("sirius", 1, "with_planning", pim + 2 * gap + s2w, pim, 2 * gap, s2n, s2w - s2n, s1w)
    add("sirius", 0, "no_planning", s1n, 0, 0, s1n, 0, s1n)
    add("sirius", 1, "no_planning", pim + 2 * gap + s2n, pim, 2 * gap, s2n, 0, s1n)
    for eng, nw, nn in ref:
        add(eng, 0, "with_planning", nw, 0, 0, nn, nw - nn, nw)
        add(eng, 0, "no_planning", nn, 0, 0, nn, 0, nn)
    for tb in ("with_planning", "no_planning"):
        add("own", 0, tb, base, 0, 0, base, 0, base)
        add("own", 1, tb, pim + 2 * gap + rem, pim, 2 * gap, rem, 0, base)
    return rows


PLOT_FIELDS = ["query", "sf", "engine", "pim", "timing", "total_ms", "pim_scan_ms", "gap_ms", "gpu_ms",
               "outside_gpu_window_ms", "speedup_vs_engine_alone", "stream_MB", "result_ok", "source"]


def write_plot_data(rows_new, path=os.path.join(RES, "tpch_plot_data.csv")):
    """Long-format, plot-ready table: one row per (query, engine, pim on/off, timing basis). Rows of the queries given
    are replaced, other queries are kept, so the file grows as phases add queries."""
    old = list(csv.DictReader(open(path))) if os.path.exists(path) else []
    keys = {(r["query"], str(r["sf"])) for r in rows_new}
    keep = [{k: r.get(k, "") for k in PLOT_FIELDS} for r in old if (r["query"], str(r["sf"])) not in keys]
    out = sorted(keep + rows_new, key=lambda r: (int(str(r["query"])[1:]), int(r["sf"]), r["engine"], int(r["pim"]),
                                                  r["timing"]))
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=PLOT_FIELDS)
        w.writeheader()
        w.writerows(out)
    return path


def main():
    sf = int(sys.argv[1]) if len(sys.argv) > 1 else 10
    rows = [r for q in (1, 6, 12, 14, 15, 19) for r in query(q, sf)]
    write_plot_data(rows)
    summ = []
    for r in rows:
        if r["engine"] in ("sirius", "own"):
            summ.append(r)
    with open(os.path.join(RES, "tpch_composed.csv"), "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=PLOT_FIELDS[:-1])
        w.writeheader()
        w.writerows({k: r[k] for k in PLOT_FIELDS[:-1]} for r in summ)
    print(f"{'q':>4} {'engine':>11} {'pim':>3} {'timing':>14} {'total_ms':>9} {'speedup':>8}")
    for r in rows:
        print(f"{r['query']:>4} {r['engine']:>11} {r['pim']:>3} {r['timing']:>14} {r['total_ms']:9.4f} "
              f"{r['speedup_vs_engine_alone']:7.2f}x")


if __name__ == "__main__":
    main()
