#!/usr/bin/env python3
"""Q15 on the PIM side: filter l_shipdate (Q1 1996) in the bank, stream (suppkey, price, discount) of the survivors
(stream.py); 24 channels, slowest; channel 0 traced for the count-word latency. GPU: revenue, group by suppkey
(dense, 100 K), max, select equal, fetch the supplier row.

Tiles (T = 256): G1 row s (base 0): price 0-31, shipdate 32-47, discount 48-55; G5 row 2444 + s: orderkey 0-31,
suppkey 32-63. Per step: G1: PCMP 32..47, PGAG 0..31 (price), PGAG 48..55 (discount); G5: PGAG 32..63 (suppkey);
count PRD; drains of the previous step in between.
    q15_pim.py [sf=10] [jobs=24] -> results/pim_q15_raw_sf<sf>.csv, results/pim_q15_sf<sf>.json,
                                    cache/bin_sf<sf>/q15_stream_{suppkey,price,disc}.bin
"""
import csv, json, os, sys
from concurrent.futures import ProcessPoolExecutor
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import stream as S                                                   # noqa: E402

T, NCOLS, G5_BASE = 256, 3, 2444


def seq(s):
    return ([("PCMP", s, 32 + i) for i in range(16)] + [("PGAG", s, i) for i in range(32)]
            + [("PGAG", s, 48 + i) for i in range(8)] + [("PGAG", G5_BASE + s, 32 + i) for i in range(32)])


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
    ref = json.load(open(os.path.join(HERE, "results", f"ref_q15_sf{sf}.json")))
    c = ref["consts"]
    g1 = np.load(os.path.join(HERE, "cache", f"li_g1_sf{sf}.npz"))
    g5 = np.load(os.path.join(HERE, "cache", f"li_g5_sf{sf}.npz"))
    n = len(g1["price"])
    sel = (g1["ship"] >= c["ship_lo"]) & (g1["ship"] <= c["ship_hi"])
    img, CC = S.image(sel, {"suppkey": g5["suppkey"], "price": g1["price"], "disc": g1["disc"]}, T, n)
    # functional check on the landed stream: revenue per supplier, max, keys at the max = DuckDB
    rev = img["price"].astype(np.int64) * (100 - img["disc"].astype(np.int64))
    rev[img["price"] == 0] = 0
    tot = np.zeros(ref["n_supp"] + 1, np.int64)
    np.add.at(tot, img["suppkey"], rev)
    assert int(tot.max()) == ref["max_e4"] and np.nonzero(tot == tot.max())[0].tolist() == ref["keys"]
    assert sum(int(x.sum()) for x in CC) == ref["n_selected"]
    out = os.path.join(HERE, "cache", f"bin_sf{sf}")
    for k, v in img.items():
        v.tofile(os.path.join(out, f"q15_stream_{k}.bin"))
    open(os.path.join(out, "q15_stream_n.txt"), "w").write(str(len(img["price"])))
    with ProcessPoolExecutor(jobs) as ex:
        res = list(ex.map(job, list(enumerate(CC))))
    with open(os.path.join(HERE, "results", f"pim_q15_raw_sf{sf}.csv"), "w", newline="") as fh:
        wr = csv.DictWriter(fh, fieldnames=list(res[0]))
        wr.writeheader()
        wr.writerows(res)
    slow = max(res, key=lambda r: r["cycles"])
    r0 = res[0]
    summ = dict(sf=sf, scan_ms=slow["scan_us"] / 1e3, slowest_channel=slow["channel"], steps_max=slow["steps"],
                tck_per_step=slow["cycles"] / slow["steps"], stream_words=sum(r["drain_words"] for r in res),
                stream_MB=sum(r["drain_words"] for r in res) * 32 / 1e6, image_len=len(img["price"]),
                fifo_words_max=max(r["fifo_words_max"] for r in res),
                count_to_drain_min_tck=r0["count_to_drain_min_tck"], final_flush_gap_tck=r0["final_flush_gap_tck"],
                read_latency_tck=S.READ_LAT, functional_ok=True)
    assert summ["count_to_drain_min_tck"] >= S.READ_LAT, summ
    json.dump(summ, open(os.path.join(HERE, "results", f"pim_q15_sf{sf}.json"), "w"), indent=1)
    print(summ)


if __name__ == "__main__":
    main()
