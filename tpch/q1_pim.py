#!/usr/bin/env python3
"""Q1 on the PIM side: filter + grouped aggregation entirely in the bank on the aligned column groups (no own tile:
intermediates stay in PU registers instead of scratch columns in the row, unlike sim/aim_pim/workloads.q1_chain).

Tiles (T = 256): G1 row s: price 0-31, shipdate 32-47, discount 48-55, quantity 56-63; G2 row 611 + s: returnflag
48-55, linestatus 56-63; G3 row 1222 + s: tax 56-63.
Per step (one row per group, 16 banks in lockstep):
  G2: PALU 48..55 (returnflag -> key latch, key = 2 rf), PALU 56..63 (linestatus: key += ls)        16
  G3: PALU 56..63 (tax -> latch of 100 + tax)                                                       8
  G1: PCMP 32..47 (shipdate <= 1998-09-02 -> mask)                                                  16
      per 32-record block k (8 blocks):
        PALU 48+k (discount word -> latch: disc, 100 - disc); PALU 56+k (quantity word -> latch)      2
        4 x PGAG (sum quantity + count by key, 8 lanes each); 4 x PGAG (sum discount by key)         8
        per price word 4k+j (4): PGAG (sum price, word stays latched), PMUL (price x (100 - disc) -> R1),
          PGAG R1, PMUL (R1 x (100 + tax) -> R2), PGAG R2                                             20
  = 280 column commands, 3 row opens per step.
Start: PWGB 2 (constants, accumulator clear). End: PRD 192 (16 banks x 8 groups x 6 accumulators x 8 B = 6 KB).
Uses the generic PU register set (NOTES.md, "The PU: generic units"): tile registers T0 = group key, T1 = 100 + tax
(one value per record, kept across the row switches); word registers V0, V1 = the latched discount and quantity words;
the accumulator file indexed by group key x slot (8 x 6 of its 64 entries); 8 aggregation lanes per PGAG.
    q1_pim.py [sf=10] [jobs=24] -> results/pim_q1_raw_sf<sf>.csv, results/pim_q1_sf<sf>.json,
                                   cache/bin_sf<sf>/q1_expect.txt, q1_partials.bin (int64 [24][16][8][6]: qty, price, dp, charge, disc, count)
"""
import csv, json, math, os, subprocess, sys, tempfile
from concurrent.futures import ProcessPoolExecutor
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import stream as S                                                   # noqa: E402

CH, BANKS, T, G2_BASE, G3_BASE = 24, 16, 256, 611, 1222
GROUP = BANKS * T
NG, NA = 8, 6


def cmd_lines(steps):
    L = ["PWGB 2"]
    for s in range(steps):
        r2, r3 = G2_BASE + s, G3_BASE + s
        L += [f"PALU {r2} 48 8", f"PALU {r2} 56 8", f"PALU {r3} 56 8", f"PCMP {s} 32 16"]
        for k in range(8):
            L += [f"PALU {s} {48 + k} 1", f"PALU {s} {56 + k} 1", f"PGAG {s} {56 + k} 4", f"PGAG {s} {48 + k} 4"]
            for j in range(4):
                w = 4 * k + j
                L += [f"PGAG {s} {w} 1", f"PMUL {s} {w} 1", f"PGAG {s} {w} 1", f"PMUL {s} {w} 1", f"PGAG {s} {w} 1"]
    L.append(f"PRD {BANKS * NG * NA * 8 // 32}")
    return L


def job(a):
    ch, steps = a
    fd, path = tempfile.mkstemp(suffix=".pim")
    with os.fdopen(fd, "w") as f:
        f.write(f"# q1 inbank T=256 channel={ch}\n" + "\n".join(cmd_lines(steps)) + "\n")
    try:
        out = subprocess.run([S.EXE, S.CFG, path], capture_output=True, text=True, check=True).stdout
    finally:
        os.remove(path)
    kv = dict(t.split("=", 1) for t in out.split())
    return dict(channel=ch, steps=steps, cmds=int(kv["cmds"]), cycles=int(kv["cycles"]), scan_us=float(kv["time_us"]))


def main():
    sf = int(sys.argv[1]) if len(sys.argv) > 1 else 10
    jobs = int(sys.argv[2]) if len(sys.argv) > 2 else 24
    ref = json.load(open(os.path.join(HERE, "results", f"ref_q1_sf{sf}.json")))
    g1 = np.load(os.path.join(HERE, "cache", f"li_g1_sf{sf}.npz"))
    x = np.load(os.path.join(HERE, "cache", f"li_q1x_sf{sf}.npz"))
    n = len(g1["price"])
    G = math.ceil(n / GROUP)
    pad = G * GROUP - n
    P = lambda a, v: np.concatenate([a.astype(np.int64), np.full(pad, v, np.int64)]).reshape(G, BANKS, T)
    ship, price, disc, qty = P(g1["ship"], -1), P(g1["price"], 0), P(g1["disc"], 0), P(g1["qty"], 0)
    key, tax = P(x["rf"], 0) * 2 + P(x["ls"], 0), P(x["tax"], 0)
    m = (ship >= 0) & (ship <= ref["consts"]["ship_hi"])
    dp = price * (100 - disc)
    vals = [qty, price, dp, dp * (100 + tax), disc, np.ones_like(qty)]
    part = np.zeros((CH, BANKS, NG, NA), np.int64)                   # per (channel, bank, group, aggregate)
    for gk in range(NG):
        mk = m & (key == gk)
        for a, v in enumerate(vals):
            s = np.where(mk, v, 0).sum(axis=2)                       # (G, BANKS)
            for ch in range(CH):
                part[ch, :, gk, a] = s[ch::CH].sum(axis=0)
    tot = part.sum(axis=(0, 1))
    for r in ref["rows"]:
        assert list(tot[r["key"]]) == [r["sum_qty"], r["sum_price"], r["sum_dp"], r["sum_charge"], r["sum_disc"],
                                       r["count"]], (r, tot[r["key"]])
    assert int(tot[:, 5].sum()) == ref["selected"]
    part.tofile(os.path.join(HERE, "cache", f"bin_sf{sf}", "q1_partials.bin"))
    with open(os.path.join(HERE, "cache", f"bin_sf{sf}", "q1_expect.txt"), "w") as f:   # for gpu/tpch_bench q1
        for r in ref["rows"]:
            f.write(f"{r['key']} {r['sum_qty']} {r['sum_price']} {r['sum_dp']} {r['sum_charge']} {r['sum_disc']} {r['count']}\n")
    steps = [len(range(ch, G, CH)) for ch in range(CH)]
    with ProcessPoolExecutor(jobs) as ex:
        res = list(ex.map(job, [(ch, steps[ch]) for ch in range(CH)]))
    with open(os.path.join(HERE, "results", f"pim_q1_raw_sf{sf}.csv"), "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(res[0]))
        w.writeheader()
        w.writerows(res)
    slow = max(res, key=lambda r: r["cycles"])
    summ = dict(sf=sf, groups=G, steps_max=max(steps), column_cmds_per_step=280, scan_ms=slow["scan_us"] / 1e3,
                slowest_channel=slow["channel"], tck_per_step=slow["cycles"] / slow["steps"],
                readout_prd_per_channel=BANKS * NG * NA * 8 // 32, partials=CH * BANKS * NG * NA,
                functional_ok=True)
    json.dump(summ, open(os.path.join(HERE, "results", f"pim_q1_sf{sf}.json"), "w"), indent=1)
    print(summ)


if __name__ == "__main__":
    main()
