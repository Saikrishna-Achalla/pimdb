#!/usr/bin/env python3
"""Q12 on the PIM side: l_shipmode IN ('MAIL','SHIP') (two == compares OR-ed into one mask, notes/20 D3) AND
l_receiptdate in 1994, in the bank; stream (shipmode, orderpriority, shipdate, commitdate, receiptdate) of the survivors
(stream.py). The two column-vs-column predicates (commit < receipt, ship < commit) are rechecked on the GPU (notes/20
D8). 24 channels, slowest; channel 0 traced for the count-word latency.

Tiles (T = 256): G1 row s: shipdate 32-47; G2 row 611 + s: commitdate 0-15, receiptdate 16-31, shipmode 32-39;
G3 row 1222 + s: orderpriority 16-23. Per step: G2: PCMP 32..39 (== MAIL, SET), PCMP 32..39 (== SHIP, OR),
PCMP 16..31 (receipt range, AND), PGAG 32..39, 0..15, 16..31 (pack shipmode, commit, receipt); G1: PGAG 32..47 (pack
shipdate); G3: PGAG 16..23 (pack priority); count PRD; drains in between (96 compute commands, 3 rows per step).
    q12_pim.py [sf=10] [jobs=24] -> results/pim_q12_raw_sf<sf>.csv, results/pim_q12_sf<sf>.json,
                                    cache/bin_sf<sf>/q12_stream_{shipmode,prio,ship,commit,receipt}.bin
"""
import csv, json, os, sys
from concurrent.futures import ProcessPoolExecutor
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import stream as S                                                   # noqa: E402

T, NCOLS, G2_BASE, G3_BASE = 256, 5, 611, 1222


def seq(s):
    r2, r3 = G2_BASE + s, G3_BASE + s
    return ([("PCMP", r2, 32 + i) for i in range(8)] + [("PCMP", r2, 32 + i) for i in range(8)]
            + [("PCMP", r2, 16 + i) for i in range(16)] + [("PGAG", r2, 32 + i) for i in range(8)]
            + [("PGAG", r2, i) for i in range(16)] + [("PGAG", r2, 16 + i) for i in range(16)]
            + [("PGAG", s, 32 + i) for i in range(16)] + [("PGAG", r3, 16 + i) for i in range(8)])


def job(a):
    ch, cc = a
    cmds, D, w, flush = S.stream_cmds(cc, seq, NCOLS, consts=1)
    cyc, n, us, gmin, gfin = S.simulate(cmds, trace=(ch == 0))
    occ = NCOLS * int((w[:-1] + w[1:]).max()) + NCOLS if len(w) > 1 else NCOLS * int(w.max()) + NCOLS
    return dict(channel=ch, steps=cc.shape[0], survivors=int(cc.sum()), cmds=n, cycles=cyc, scan_us=us,
                drain_words=int(D.sum() + NCOLS * flush.sum()), count_words=cc.shape[0], fifo_words_max=occ,
                count_to_drain_min_tck=gmin, final_flush_gap_tck=gfin)


def main():
    sf = int(sys.argv[1]) if len(sys.argv) > 1 else 10
    jobs = int(sys.argv[2]) if len(sys.argv) > 2 else 24
    ref = json.load(open(os.path.join(HERE, "results", f"ref_q12_sf{sf}.json")))
    c = ref["consts"]
    g1 = np.load(os.path.join(HERE, "cache", f"li_g1_sf{sf}.npz"))
    g2 = np.load(os.path.join(HERE, "cache", f"li_g2_sf{sf}.npz"))
    g3 = np.load(os.path.join(HERE, "cache", f"li_g3_sf{sf}.npz"))
    n = len(g1["price"])
    sm = g2["shipmode"]
    sel = ((sm == c["mode_a"]) | (sm == c["mode_b"])) & (g2["receipt"] >= c["rcpt_lo"]) & (g2["receipt"] <= c["rcpt_hi"])
    img, CC = S.image(sel, {"shipmode": sm, "prio": g3["prio"], "ship": g1["ship"], "commit": g2["commit"],
                            "receipt": g2["receipt"]}, T, n)
    # functional check on the landed stream: GPU recheck + counts = DuckDB (zero lanes fail commit < receipt)
    ok = (img["commit"] < img["receipt"]) & (img["ship"] < img["commit"])
    got = []
    for m in (c["mode_a"], c["mode_b"]):
        s = ok & (img["shipmode"] == m)
        hi = int((s & (img["prio"] <= c["high_hi"])).sum())
        got.append([hi, int(s.sum()) - hi])
    assert got == [r[1:] for r in ref["rows"]], (got, ref["rows"])
    assert sum(int(x.sum()) for x in CC) == ref["pim_selected"]
    out = os.path.join(HERE, "cache", f"bin_sf{sf}")
    for k, v in img.items():
        v.tofile(os.path.join(out, f"q12_stream_{k}.bin"))
    open(os.path.join(out, "q12_stream_n.txt"), "w").write(str(len(img["ship"])))
    with ProcessPoolExecutor(jobs) as ex:
        res = list(ex.map(job, list(enumerate(CC))))
    with open(os.path.join(HERE, "results", f"pim_q12_raw_sf{sf}.csv"), "w", newline="") as fh:
        wr = csv.DictWriter(fh, fieldnames=list(res[0]))
        wr.writeheader()
        wr.writerows(res)
    slow = max(res, key=lambda r: r["cycles"])
    r0 = res[0]
    summ = dict(sf=sf, scan_ms=slow["scan_us"] / 1e3, slowest_channel=slow["channel"], steps_max=slow["steps"],
                tck_per_step=slow["cycles"] / slow["steps"], stream_words=sum(r["drain_words"] for r in res),
                stream_MB=sum(r["drain_words"] for r in res) * 32 / 1e6, image_len=len(img["ship"]),
                fifo_words_max=max(r["fifo_words_max"] for r in res),
                count_to_drain_min_tck=r0["count_to_drain_min_tck"], final_flush_gap_tck=r0["final_flush_gap_tck"],
                read_latency_tck=S.READ_LAT, functional_ok=True)
    assert summ["count_to_drain_min_tck"] >= S.READ_LAT, summ
    json.dump(summ, open(os.path.join(HERE, "results", f"pim_q12_sf{sf}.json"), "w"), indent=1)
    print(summ)


if __name__ == "__main__":
    main()
