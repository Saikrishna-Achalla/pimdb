#!/usr/bin/env python3
"""End-to-end SF10 times with the early row switch (bare_es.py) in place of the bare.py scan, same methods as
tpch/bank_share.py and tpch/hc_origplan.py; nothing else changes.

PIM part = scan (24 channels, slowest) + 27 tCK read latency of the last PRD + 2 x 150 ns mode switch.
  before: results/bb_q<q>_sf10.json (bare.py);  after: tpch/levels/results/es_q<q>_k14_post_i0_sf10.json

(a) own chain + PU (bank_share.py question 2): PIM part + 2 hand-off gaps + (own chain - its GPU filter kernels).
    a_bitsel: the same, with the chain's select_mask time replaced by select_mask measured on the PIM bitmap itself
    (tpch/levels/results/select_bench_sf10.txt, bit / warm). Q1's chain has no select_mask (masked group-by).
(b) Sirius + PIM (bank_share.py question 1, rows of results/hc/composed_final_r10_15.csv):
    no planning   = Sirius + PIM without planning - old PIM part + new PIM part
    with planning = no planning + the ORIGINAL query's planning time (hc_origplan.py basis)
    GPU-built bitmap = the PIM part replaced by the chain's measured cmp_mask kernels (does not change with the scan)
    Q1 stays "not offloaded" (gate in the hill climb; a faster scan cannot make it worth offloading: 1.00x).

    compose_levels.py -> prints the tables, writes tpch/levels/results/levels_composed.csv
"""
import csv, json, math, os, re

HERE = os.path.dirname(os.path.abspath(__file__))
TP = os.path.dirname(HERE)
R, LR = os.path.join(TP, "results"), os.path.join(HERE, "results")
TCK, SW = 0.571e-6, 2 * 150e-6                                    # ms
QS = (1, 6, 12, 14, 15, 19)
GFIL = {1: [0.2196], 6: [0.2176, 0.1106, 0.1044], 12: [0.1168, 0.1126, 0.2048], 14: [0.2176], 15: [0.2181],
        19: [0.1172, 0.1130, 0.1044, 0.1025, 0.1084]}       # plan A cmp_mask ops, results/gpu_q*_sf10.log (as bank_share)
SEL_CHAIN = {1: None, 6: 0.0410, 12: 0.0614, 14: 0.0410, 15: 0.0632, 19: 0.0348}  # plan A select_mask op, same logs
gm = lambda l: math.exp(sum(map(math.log, l)) / len(l))


def pim_ms(js):
    return js["scan_ms"] + 27 * TCK + SW


def select_meas():
    out, q = {}, None
    for line in open(os.path.join(LR, "select_bench_sf10.txt")):
        m = re.match(r"== Q(\d+)", line)
        if m:
            q = int(m.group(1))
            out[q] = {}
        m = re.match(r"(bit|byte) (warm|cold) median_ms ([\d.]+) .* (OK|MISMATCH)", line)
        if m:
            assert m.group(4) == "OK"
            out[q][f"{m.group(1)}_{m.group(2)}"] = float(m.group(3))
    return out


def main():
    bb = {q: json.load(open(os.path.join(R, f"bb_q{q}_sf10.json"))) for q in QS}
    es = {q: json.load(open(os.path.join(LR, f"es_q{q}_k14_post_i0_sf10.json"))) for q in QS}
    for q in QS:
        assert es[q]["functional_ok"] and es[q]["selected"] == bb[q]["selected"]
    sel = select_meas()
    rows = []

    print("Scan (24 channels, slowest) [sim]")
    print(f"{'q':>4} {'tCK/step before':>16} {'after':>8} {'scan ms before':>15} {'after':>8} {'PIM part before':>16} {'after':>8}")
    for q in QS:
        print(f"Q{q:<3} {bb[q]['tck_per_step']:16.1f} {es[q]['tck_per_step']:8.1f} {bb[q]['scan_ms']:15.4f} "
              f"{es[q]['scan_ms']:8.4f} {pim_ms(bb[q]):16.4f} {pim_ms(es[q]):8.4f}")

    print("\n(a) own chain alone vs own chain + PU [meas GPU + sim PIM]")
    print(f"{'q':>4} {'own':>7} {'rest':>7} {'+PU before':>11} {'x':>6} {'+PU after':>10} {'x':>6} "
          f"{'sel chain':>9} {'sel bitmap':>10} {'+PU after, bitmap sel':>22} {'x':>6}")
    la, lb, lc = [], [], []
    for q in QS:
        r = next(csv.DictReader(open(os.path.join(R, f"gpu_q{q}_sf10.csv"))))
        base, gap = float(r["base_ms"]), float(r["gap_ms"])
        rest = base - sum(GFIL[q])
        t0 = pim_ms(bb[q]) + 2 * gap + rest
        t1 = pim_ms(es[q]) + 2 * gap + rest
        sc, sm = SEL_CHAIN[q], sel[q]["bit_warm"]
        rest2 = rest if sc is None else rest - sc + sm
        t2 = pim_ms(es[q]) + 2 * gap + rest2
        la.append(base / t0); lb.append(base / t1); lc.append(base / t2)
        print(f"Q{q:<3} {base:7.3f} {rest:7.3f} {t0:11.4f} {base/t0:5.2f}x {t1:10.4f} {base/t1:5.2f}x "
              f"{(sc if sc is not None else float('nan')):9.4f} {sm:10.4f} {t2:22.4f} {base/t2:5.2f}x")
        rows.append(dict(part="a_own_chain", query=f"Q{q}", base_ms=base, before_ms=round(t0, 4), after_ms=round(t1, 4),
                         after_bitsel_ms=round(t2, 4), speedup_before=round(base / t0, 3),
                         speedup_after=round(base / t1, 3), speedup_after_bitsel=round(base / t2, 3)))
    print(f"geomean before {gm(la):.3f}  after {gm(lb):.3f}  after+bitmap select {gm(lc):.3f}   "
          f"(without Q1: {gm(la[1:]):.3f} / {gm(lb[1:]):.3f} / {gm(lc[1:]):.3f})")

    print("\n(b) Sirius alone vs Sirius + PIM [meas Sirius + sim PIM]")
    n = {r["query"]: r for r in csv.DictReader(open(os.path.join(R, "hc", "composed_final_r10_15.csv")))
         if r["timing"] == "no_planning"}
    w = {r["query"]: r for r in csv.DictReader(open(os.path.join(R, "hc", "composed_final_r10_15.csv")))
         if r["timing"] == "with_planning"}
    print(f"{'q':>4} {'alone wp':>8} {'+PIM wp before':>14} {'after':>7} {'x before':>8} {'x after':>7} {'GPU bm':>7} | "
          f"{'alone np':>8} {'+PIM np before':>14} {'after':>7} {'x before':>8} {'x after':>7} {'GPU bm':>7}")
    g = {k: [] for k in ("wp0", "wp1", "wg", "np0", "np1", "ng")}
    for q in QS:
        Q = f"Q{q}"
        bw, bn = float(w[Q]["sirius_ms"]), float(n[Q]["sirius_ms"])
        if "not offloaded" in n[Q]["remainder_case"]:
            for k in g:
                g[k].append(1.0)
            print(f"{Q:>4} not offloaded (gate): 1.00x")
            rows.append(dict(part="b_sirius", query=Q, base_ms=bw, note="not offloaded"))
            continue
        old = float(n[Q]["pim_ms"])
        assert abs(old - pim_ms(bb[q])) < 1e-4, (Q, old, pim_ms(bb[q]))
        new = pim_ms(es[q])
        plan = bw - bn
        np0 = float(n[Q]["sirius_pim_ms"])
        np1 = np0 - old + new
        wp0, wp1 = np0 + plan, np1 + plan
        gf = sum(GFIL[q])
        npg, wpg = np0 - old + gf, np0 - old + gf + plan
        for k, v in (("wp0", bw / wp0), ("wp1", bw / wp1), ("wg", bw / wpg), ("np0", bn / np0), ("np1", bn / np1),
                     ("ng", bn / npg)):
            g[k].append(v)
        print(f"{Q:>4} {bw:8.3f} {wp0:14.4f} {wp1:7.4f} {bw/wp0:7.3f}x {bw/wp1:6.3f}x {bw/wpg:6.3f}x | "
              f"{bn:8.3f} {np0:14.4f} {np1:7.4f} {bn/np0:7.3f}x {bn/np1:6.3f}x {bn/npg:6.3f}x")
        rows.append(dict(part="b_sirius", query=Q, base_ms=bw, before_ms=round(wp0, 4), after_ms=round(wp1, 4),
                         speedup_before=round(bw / wp0, 3), speedup_after=round(bw / wp1, 3),
                         speedup_gpu_bitmap=round(bw / wpg, 3), base_np_ms=bn, before_np_ms=round(np0, 4),
                         after_np_ms=round(np1, 4), speedup_np_before=round(bn / np0, 3),
                         speedup_np_after=round(bn / np1, 3), speedup_np_gpu_bitmap=round(bn / npg, 3)))
    print("geomean", {k: round(gm(v), 3) for k, v in g.items()})
    keys = sorted({k for r in rows for k in r}, key=lambda k: (k not in ("part", "query"), k))
    with open(os.path.join(LR, "levels_composed.csv"), "w", newline="") as fh:
        wr = csv.DictWriter(fh, fieldnames=keys)
        wr.writeheader()
        wr.writerows(rows)


if __name__ == "__main__":
    main()
