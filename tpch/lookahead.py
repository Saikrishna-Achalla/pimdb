#!/usr/bin/env python3
"""Plan-level look-ahead on the bare-bones, filter-only PU (pim_exploration/notes/24_lookahead_verify.md section 6):
the planner walks the whole plan, not only the WHERE clause, and every predicate on a code or plain column (WHERE,
each arm of an OR, CASE conditions) becomes one more bitmap. Same PU, same commands (PWGB, PCMP, PRD), one mask M:
each bitmap is a chain of filters SET / AND / OR into M, then read out by 16 PRDs before the next bitmap's SET.
The GPU combines the bitmaps with AND / OR and aggregates; it no longer runs the dimension join, the string compares
or the string CASEs.

Bitmaps (all constants resolved from the dictionaries at plan time, results/ref_q<q>_sf<sf>.json):
  Q14  a = ship in Sept 1995;  p = p_type in PROMO% (a code range on the lexicographic dictionary); GPU: a AND p
  Q12  sel = shipmode IN (MAIL, SHIP) AND receipt in 1994 (the WHERE clause as one bitmap, so the GPU scan can push
       sel = 1 down); m = shipmode = MAIL (the group key); h = priority in {1-URGENT, 2-HIGH} (adjacent codes, one
       range; the CASE). commit < receipt and ship < commit stay on the GPU (column vs column). A first version with
       m = MAIL AND receipt, s = SHIP AND receipt (same 5 filters) made Sirius evaluate (m = 1 or s = 1) and the date
       compares in its expression interpreter on all rows: 9.8 ms remainder against 6.1 for one bitmap.
  Q19  c = shipmode = AIR AND instruct = DELIVER IN PERSON (common to the three OR groups; 'AIR REG' is not in the
       dictionary);  g1, g2, g3 = container IN (4 codes, as ranges OR-ed first) AND brand = b AND size range AND
       quantity range. Exact (no superset); GPU: c AND (g1 OR g2 OR g3).

Commands per step: for every filter of every bitmap, PWGB 1 then PCMP <row> <first word> <words>; after each bitmap
PRD 16 (one word per bank). Simulated with stream.simulate (Ramulator 2.1 GDDR7_PIM), 24 channels, slowest channel.
    lookahead.py <q> [sf=10] [jobs=24]  (q in 12 14 19)
      -> results/la_q<q>_raw_sf<sf>.csv, results/la_q<q>_sf<sf>.json, cache/bin_sf<sf>/la_q<q>_pim.csv (one 0/1 column
         per bitmap, row order)
"""
import csv, json, os, sys
from concurrent.futures import ProcessPoolExecutor
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import stream as S                                                   # noqa: E402
import bare as B                                                     # noqa: E402

CH, BANKS, T = B.CH, B.BANKS, B.T
G3 = 1222
COL = dict(B.COL)
COL.update({"container": ("li_g4b", B.G4, 40, 8, 8), "ptype": ("li_g4", B.G4, 56, 8, 8),
            "prio": ("li_g3", G3, 16, 8, 8)})


def ranges(codes):
    """Sorted codes -> maximal runs [(lo, hi)]."""
    out = []
    for c in sorted(codes):
        if out and c == out[-1][1] + 1:
            out[-1][1] = c
        else:
            out.append([c, c])
    return [tuple(r) for r in out]


def plan(q, sf):
    """Bitmaps in order: name -> [(column, lo, hi, op, invert)]; and a functional check."""
    r = B.ref(q, sf)
    c = r.get("consts", {})
    if q == 14:
        a = [("ship", c["ship_lo"], c["ship_hi"], "SET", 0)]
        bm = {"a": a, "p": [("ptype", c["promo_lo"], c["promo_hi"], "SET", 0)]}
        return bm, lambda M: int(M["a"].sum()) == r["rows"]
    if q == 12:
        rc = ("receipt", c["rcpt_lo"], c["rcpt_hi"], "AND", 0)
        bm = {"sel": [("shipmode", c["mode_a"], c["mode_a"], "SET", 0), ("shipmode", c["mode_b"], c["mode_b"], "OR", 0), rc],
              "m": [("shipmode", c["mode_a"], c["mode_a"], "SET", 0)],
              "h": [("prio", c["high_lo"], c["high_hi"], "SET", 0)]}
        return bm, lambda M: int(M["sel"].sum()) == r["pim_selected"]
    if q == 19:
        s = r["superset"]
        bm = {"c": [("shipmode", s["mode"], s["mode"], "SET", 0), ("instruct", s["instruct"], s["instruct"], "AND", 0)]}
        for i, g in enumerate(r["groups"], 1):
            f = [("container", lo, hi, "SET" if k == 0 else "OR", 0) for k, (lo, hi) in enumerate(ranges(g["containers"]))]
            f += [("brand", g["brand"], g["brand"], "AND", 0), ("size", g["size_lo"], g["size_hi"], "AND", 0),
                  ("qty", g["qty_lo"], g["qty_hi"], "AND", 0)]
            bm[f"g{i}"] = f
        return bm, lambda M: int((M["c"] & (M["g1"] | M["g2"] | M["g3"])).sum()) == r["final_selected"]
    raise SystemExit(f"unknown query {q}")


def bitmap(filters, sf, cache):
    M = None
    for col, lo, hi, op, inv in filters:
        npz, _, _, _, bits = COL[col]
        if npz not in cache:
            cache[npz] = np.load(os.path.join(HERE, "cache", f"{npz}_sf{sf}.npz"))
        x = cache[npz][col]
        lo = B.TMIN[bits] if lo is None else lo
        hi = B.TMAX[bits] if hi is None else hi
        R = (x >= lo) & (x <= hi)
        if inv:
            R = ~R
        M = R if op == "SET" else (M & R if op == "AND" else M | R)
    return M


def cmds(bms, steps):
    out = []
    for s in range(steps):
        for fs in bms.values():
            for col, *_ in fs:
                _, base, w0, nw, _ = COL[col]
                out.append(("PWGB", 0, 0, 1, ""))
                out.append(("PCMP", base + s, w0, nw, ""))
            out.append(("PRD", 0, 0, BANKS, "bitmap"))
    return out


def job(a):
    ch, steps, bms = a
    cyc, n, us, _, _ = S.simulate(cmds(bms, steps))
    return dict(channel=ch, steps=steps, cmds=n, cycles=cyc, scan_us=us)


def main():
    q = int(sys.argv[1])
    sf = int(sys.argv[2]) if len(sys.argv) > 2 else 10
    jobs = int(sys.argv[3]) if len(sys.argv) > 3 else 24
    bms, check = plan(q, sf)
    cache = {}
    M = {k: bitmap(f, sf, cache) for k, f in bms.items()}
    assert check(M), {k: int(v.sum()) for k, v in M.items()}
    n = len(next(iter(M.values())))
    G = -(-n // (BANKS * T))
    steps = [len(range(ch, G, CH)) for ch in range(CH)]
    with ProcessPoolExecutor(jobs) as ex:
        res = list(ex.map(job, [(ch, steps[ch], bms) for ch in range(CH)]))
    with open(os.path.join(HERE, "results", f"la_q{q}_raw_sf{sf}.csv"), "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(res[0]))
        w.writeheader()
        w.writerows(res)
    slow = max(res, key=lambda r: r["cycles"])
    nf = sum(len(f) for f in bms.values())
    summ = dict(q=q, sf=sf, bitmaps={k: [list(x) for x in f] for k, f in bms.items()}, n=n,
                selected={k: int(v.sum()) for k, v in M.items()}, groups=G, steps_max=max(steps),
                filters_per_step=nf, pcmp_per_step=sum(COL[x[0]][3] for f in bms.values() for x in f),
                pwgb_per_step=nf, prd_per_step=BANKS * len(bms), scan_ms=slow["scan_us"] / 1e3,
                slowest_channel=slow["channel"], tck_per_step=slow["cycles"] / slow["steps"],
                bitmap_MB=len(bms) * G * BANKS * 32 / 1e6, read_latency_tck=S.READ_LAT, functional_ok=True)
    json.dump(summ, open(os.path.join(HERE, "results", f"la_q{q}_sf{sf}.json"), "w"), indent=1)
    out = os.path.join(HERE, "cache", f"bin_sf{sf}", f"la_q{q}_pim.csv")
    names = list(M)
    A = np.stack([M[k] for k in names], axis=1).astype(np.uint8) + ord("0")
    lines = np.concatenate([np.insert(A, list(range(1, len(names))), ord(","), axis=1),
                            np.full((n, 1), ord("\n"), np.uint8)], axis=1)
    with open(out, "wb") as fh:
        fh.write((",".join(names) + "\n").encode())
        fh.write(lines.tobytes())
    print(json.dumps({k: v for k, v in summ.items() if k != "bitmaps"}))


if __name__ == "__main__":
    main()
