#!/usr/bin/env python3
"""Bare-bones, filter-only PU (NOTES.md, "The PU: bare-bones, filter only"): every filter of a query runs in the bank as
lo <= x <= hi (+ invert) on a dual comparator, combined into one 256-bit mask per bank and row step (SET / AND / OR on
the slot window); the mask is read out as a bitmap, 16 PRDs per step (one 32 B word per bank), streamed to the GPU.
Everything else runs on the GPU (Sirius, on the bitmap expanded to a per-row flag; sirius/make_bb_sql.py).

Commands per step (one DRAM row step of one channel, 16 banks in lockstep):
  for each filter f, in plan order: PWGB 1 (load lo / hi into the bound latch; one PWGB at the start instead when the
  query has one filter), PCMP <row of f's tile> <f's first word> <f's words>
  PRD 16 (the bitmap, one word per bank)
Simulated with join/pim_stream/pimtrace (Ramulator 2.1 GDDR7_PIM), 24 channels, slowest channel. End-to-end PIM time
adds the read latency of the last PRD (27 tCK) in compose_bb.py.

Functional model: per record, R = (lo <= x <= hi) xor invert, M = R | M & R | M | R by the filter's op, record-ordered
(slot placement maps lane r mod n of word slot to mask bit slot * n + r mod n, i.e. the record index, so the vectorised
form is exact). Checked against DuckDB counts (results/ref_q*_sf<sf>.json).

Tiles (T = 256 records per row, bases in rows): G1 0: price 0-31 (32 b), ship 32-47 (16 b), disc 48-55, qty 56-63 (8 b);
G2 611: commit 0-15, receipt 16-31, shipmode 32-39, instruct 40-47; G4 1833: brand 32-39, container 40-47, size 48-55.

    bare.py <q> [sf=10] [jobs=24]  (q in 1 6 12 14 15 19)
      -> results/bb_q<q>_raw_sf<sf>.csv, results/bb_q<q>_sf<sf>.json, cache/bin_sf<sf>/bb_q<q>_pim.csv (0/1 per row)
"""
import csv, json, os, sys
from concurrent.futures import ProcessPoolExecutor
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import stream as S                                                   # noqa: E402

CH, BANKS, T = 24, 16, 256
GROUP = BANKS * T
G1, G2, G4 = 0, 611, 1833
# (column, tile base row, first word, words per row, lane bits); signed lanes (the codes are signed ints)
COL = {"ship": ("li_g1", G1, 32, 16, 16), "disc": ("li_g1", G1, 48, 8, 8), "qty": ("li_g1", G1, 56, 8, 8),
       "receipt": ("li_g2", G2, 16, 16, 16), "shipmode": ("li_g2", G2, 32, 8, 8),
       "instruct": ("li_g2b", G2, 40, 8, 8), "brand": ("li_g4b", G4, 32, 8, 8), "size": ("li_g4b", G4, 48, 8, 8)}
TMIN = {8: -128, 16: -32768, 32: -2 ** 31}
TMAX = {8: 127, 16: 32767, 32: 2 ** 31 - 1}


def ref(q, sf):
    return json.load(open(os.path.join(HERE, "results", f"ref_q{q}_sf{sf}.json")))


def plan(q, sf):
    """Filters in order: (column, lo, hi, op, invert); and the expected number of selected rows."""
    r = ref(q, sf)
    c = r.get("consts", {})
    if q == 1:
        return [("ship", None, c["ship_hi"], "SET", 0)], r["selected"]
    if q == 6:
        return [("ship", c["ship_lo"], c["ship_hi"], "SET", 0), ("disc", c["disc_lo"], c["disc_hi"], "AND", 0),
                ("qty", None, c["qty_hi"], "AND", 0)], r["q6_rows"]
    if q == 14:
        return [("ship", c["ship_lo"], c["ship_hi"], "SET", 0)], r["rows"]
    if q == 15:
        return [("ship", c["ship_lo"], c["ship_hi"], "SET", 0)], r["n_selected"]
    if q == 12:                                     # IN list first, then AND (one mask)
        return [("shipmode", c["mode_a"], c["mode_a"], "SET", 0), ("shipmode", c["mode_b"], c["mode_b"], "OR", 0),
                ("receipt", c["rcpt_lo"], c["rcpt_hi"], "AND", 0)], r["pim_selected"]
    if q == 19:                                     # AND superset of the three OR groups ('AIR REG' absent in the data)
        s = r["superset"]
        return [("shipmode", s["mode"], s["mode"], "SET", 0), ("instruct", s["instruct"], s["instruct"], "AND", 0),
                ("size", s["size_lo"], s["size_hi"], "AND", 0), ("brand", s["brand_lo"], s["brand_hi"], "AND", 0),
                ("qty", s["qty_lo"], s["qty_hi"], "AND", 0)], r["pim_selected"]
    raise SystemExit(f"unknown query {q}")


def bitmap(filters, sf):
    """Functional PU: the final mask per record (bool, length n)."""
    cache = {}
    M = None
    for col, lo, hi, op, inv in filters:
        npz, _, _, _, bits = COL[col]
        if npz not in cache:
            cache[npz] = np.load(os.path.join(HERE, "cache", f"{npz}_sf{sf}.npz"))
        x = cache[npz][col]
        lo = TMIN[bits] if lo is None else lo
        hi = TMAX[bits] if hi is None else hi
        R = (x >= lo) & (x <= hi)
        if inv:
            R = ~R
        M = R if op == "SET" else (M & R if op == "AND" else M | R)
    return M


def cmds(filters, steps):
    multi = len(filters) > 1
    out = [] if multi else [("PWGB", 0, 0, 1, "")]
    for s in range(steps):
        for col, *_ in filters:
            _, base, w0, nw, _ = COL[col]
            if multi:
                out.append(("PWGB", 0, 0, 1, ""))
            out.append(("PCMP", base + s, w0, nw, ""))
        out.append(("PRD", 0, 0, BANKS, "bitmap"))
    return out


def job(a):
    ch, steps, filters = a
    c = cmds(filters, steps)
    cyc, n, us, _, _ = S.simulate(c)
    return dict(channel=ch, steps=steps, cmds=n, cycles=cyc, scan_us=us)


def main():
    q = int(sys.argv[1])
    sf = int(sys.argv[2]) if len(sys.argv) > 2 else 10
    jobs = int(sys.argv[3]) if len(sys.argv) > 3 else 24
    filters, expect = plan(q, sf)
    M = bitmap(filters, sf)
    n = len(M)
    assert int(M.sum()) == expect, (int(M.sum()), expect)
    G = -(-n // GROUP)
    steps = [len(range(ch, G, CH)) for ch in range(CH)]
    with ProcessPoolExecutor(jobs) as ex:
        res = list(ex.map(job, [(ch, steps[ch], filters) for ch in range(CH)]))
    with open(os.path.join(HERE, "results", f"bb_q{q}_raw_sf{sf}.csv"), "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(res[0]))
        w.writeheader()
        w.writerows(res)
    slow = max(res, key=lambda r: r["cycles"])
    pcmp = sum(COL[f[0]][3] for f in filters)
    summ = dict(q=q, sf=sf, filters=[list(f) for f in filters], n=n, selected=int(M.sum()), groups=G,
                steps_max=max(steps), pcmp_per_step=pcmp, pwgb_per_step=len(filters) if len(filters) > 1 else 0,
                prd_per_step=BANKS, rows_per_step=len({COL[f[0]][1] for f in filters}),
                scan_ms=slow["scan_us"] / 1e3, slowest_channel=slow["channel"],
                tck_per_step=slow["cycles"] / slow["steps"], bitmap_MB=G * BANKS * 32 / 1e6,
                read_latency_tck=S.READ_LAT, functional_ok=True)
    json.dump(summ, open(os.path.join(HERE, "results", f"bb_q{q}_sf{sf}.json"), "w"), indent=1)
    out = os.path.join(HERE, "cache", f"bin_sf{sf}", f"bb_q{q}_pim.csv")
    with open(out, "wb") as fh:                                       # one 0/1 per lineitem row, row order
        fh.write(b"pim\n")
        fh.write(np.where(M, b"1\n", b"0\n").astype("S2").tobytes())
    print(json.dumps(summ))


if __name__ == "__main__":
    main()
