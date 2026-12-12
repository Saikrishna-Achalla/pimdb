#!/usr/bin/env python3
"""Q6 on the PIM side: in-bank filter + masked multiply-accumulate on the G1 tile, one command file per channel,
simulated in Ramulator 2.1 GDDR7_PIM (join/pim_stream/pimtrace), slowest of 24 channels (notes/20, phase 1).

Tile G1 (aligned column group, T = 256 records per bank row, 2 KB = 64 words, 100 % data):
    words  0-31  extendedprice int32 cents   (8 per word)
    words 32-47  shipdate      int16 days    (16 per word)
    words 48-55  discount      int8  x100    (32 per word)
    words 56-63  quantity      int8          (32 per word)
Record i: group g = i div 4096, channel g mod 24, row g div 24, bank (i div 256) mod 16, slot i mod 256.
Padding records past N have shipdate = -1 (never selected).

Per step (one row of one channel, all 16 banks in lockstep):
    PCMP 32..47  shipdate in [ship_lo, ship_hi]          -> mask (SET)
    PCMP 56..63  quantity <= qty_hi                      -> mask (AND)
    for k in 0..7:
      PCMP 48+k  discount in [disc_lo, disc_hi]          -> mask (AND); the word stays in the PU input latch
      PMUL 4k..4k+3  price word x latched discounts      -> masked multiply-accumulate into a 64-bit per-bank sum
Start: PWGB 2 (constants; accumulator clear). End: PRD 4 (16 banks x 8 B). GPU adds the 384 partial sums.
Uses the generic PU register set (NOTES.md, "The PU: generic units"): compare lanes at 8/16/32 bit; word register V0
holds the discount word for the next 4 PMULs; 8 multiply lanes; one entry of the accumulator file.

    q6_pim.py [sf=10] [jobs=24]  -> results/pim_q6_raw.csv, results/pim_q6.json
"""
import csv, json, math, os, subprocess, sys, tempfile
from concurrent.futures import ProcessPoolExecutor
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
EXE = os.path.join(HERE, "..", "join", "pim_stream", "pimtrace")
CFG = os.path.join(HERE, "..", "join", "pim", "configs", "gddr7pim_1ch.yaml")
CH, BANKS, T = 24, 16, 256
GROUP = BANKS * T
W_PRICE, W_SHIP, W_DISC, W_QTY = 0, 32, 48, 56


def layout_partials(d, c):
    """Per-(channel, bank) masked sums of price*disc via the tile mapping; also per-channel step counts."""
    n = len(d["price"])
    G = math.ceil(n / GROUP)
    pad = G * GROUP - n
    ship = np.concatenate([d["ship"], np.full(pad, -1, np.int16)])
    disc = np.concatenate([d["disc"], np.zeros(pad, np.int8)])
    qty = np.concatenate([d["qty"], np.zeros(pad, np.int8)])
    price = np.concatenate([d["price"], np.zeros(pad, np.int32)])
    m = ((ship >= c["ship_lo"]) & (ship <= c["ship_hi"]) & (qty <= c["qty_hi"]) & (disc >= c["disc_lo"])
         & (disc <= c["disc_hi"]))
    prod = np.where(m, price.astype(np.int64) * disc.astype(np.int64), 0).reshape(G, BANKS, T).sum(axis=2)
    cnt = m.reshape(G, BANKS, T).sum(axis=2)
    part = np.zeros((CH, BANKS), np.int64)
    rows = np.zeros((CH, BANKS), np.int64)
    for ch in range(CH):
        part[ch] = prod[ch::CH].sum(axis=0)
        rows[ch] = cnt[ch::CH].sum(axis=0)
    steps = [len(range(ch, G, CH)) for ch in range(CH)]
    return part, rows, steps, G


def cmd_lines(steps):
    L = ["PWGB 2"]
    for s in range(steps):
        L.append(f"PCMP {s} {W_SHIP} 16")
        L.append(f"PCMP {s} {W_QTY} 8")
        for k in range(8):
            L.append(f"PCMP {s} {W_DISC + k} 1")
            L.append(f"PMUL {s} {W_PRICE + 4 * k} 4")
    L.append("PRD 4")
    return L


def job(a):
    ch, steps = a
    fd, path = tempfile.mkstemp(suffix=".pim")
    with os.fdopen(fd, "w") as f:
        f.write(f"# q6 inbank T=256 channel={ch}\n" + "\n".join(cmd_lines(steps)) + "\n")
    try:
        out = subprocess.run([EXE, CFG, path], capture_output=True, text=True, check=True).stdout
    finally:
        os.remove(path)
    kv = dict(t.split("=", 1) for t in out.split())
    return dict(channel=ch, steps=steps, cmds=int(kv["cmds"]), cycles=int(kv["cycles"]), scan_us=float(kv["time_us"]))


def main():
    sf = int(sys.argv[1]) if len(sys.argv) > 1 else 10
    jobs = int(sys.argv[2]) if len(sys.argv) > 2 else 24
    ref = json.load(open(os.path.join(HERE, "results", f"ref_q6_sf{sf}.json")))
    z = np.load(os.path.join(HERE, "cache", f"li_g1_sf{sf}.npz"))
    d = {k: z[k] for k in z.files}
    part, rows, steps, G = layout_partials(d, ref["consts"])
    total = int(part.sum())
    assert total == ref["q6_revenue_e4"] and int(rows.sum()) == ref["q6_rows"], (total, ref["q6_revenue_e4"])
    assert int(np.abs(part).max()) < 2 ** 63
    with ProcessPoolExecutor(jobs) as ex:
        res = list(ex.map(job, [(ch, steps[ch]) for ch in range(CH)]))
    with open(os.path.join(HERE, "results", f"pim_q6_raw_sf{sf}.csv"), "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(res[0]))
        w.writeheader()
        w.writerows(res)
    slow = max(res, key=lambda r: r["cycles"])
    summary = dict(sf=sf, groups=G, steps_max=max(steps), column_cmds_per_step=64,
                   scan_ms=slow["scan_us"] / 1e3, slowest_channel=slow["channel"],
                   spread_pct=100 * (max(r["cycles"] for r in res) / min(r["cycles"] for r in res) - 1),
                   partial_sums=CH * BANKS, functional_total_e4=total, functional_ok=True,
                   tck_per_step=slow["cycles"] / slow["steps"])
    json.dump(summary, open(os.path.join(HERE, "results", f"pim_q6_sf{sf}.json"), "w"), indent=1)
    print(summary)


if __name__ == "__main__":
    main()
