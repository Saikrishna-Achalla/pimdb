#!/usr/bin/env python3
"""Q14 on the PIM side: filter l_shipdate in the bank, stream (p_type, price, discount) of the survivors to the GPU
(stream.py), 24 channels in Ramulator 2.1 GDDR7_PIM, slowest channel; channel 0 traced for the count-word latency.

Tiles (aligned column groups, notes/20 section 4, T = 256): G1 row s (base 0): price 0-31, shipdate 32-47,
discount 48-55, quantity 56-63; G4 row 1833 + s: p_type at words 56-63 (int8, biased).
Per step: G1: PCMP 32..47 (shipdate range -> mask), PGAG 0..31 (pack price), PGAG 48..55 (pack discount);
G4: PGAG 56..63 (pack p_type); count PRD; drains of the previous step in between. The mask stays in the unit across
the row switch (notes/20 D7).
    q14_pim.py [sf=10] [jobs=24] -> results/pim_q14_raw_sf<sf>.csv, results/pim_q14_sf<sf>.json,
                                    cache/bin_sf<sf>/q14_stream_{ptype,price,disc}.bin
"""
import csv, json, os, sys
from concurrent.futures import ProcessPoolExecutor
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import stream as S                                                   # noqa: E402

T, NCOLS = 256, 3
G4_BASE = 1833
CC = []


def seq(s):
    return ([("PCMP", s, 32 + i) for i in range(16)] + [("PGAG", s, i) for i in range(32)]
            + [("PGAG", s, 48 + i) for i in range(8)] + [("PGAG", G4_BASE + s, 56 + i) for i in range(8)])


def job(a):
    ch, cc = a
    cmds, D, w, flush = S.stream_cmds(cc, seq, NCOLS, consts=1)
    cyc, n, us, gmin, gfin = S.simulate(cmds, trace=(ch == 0))
    occ = NCOLS * int((w[:-1] + w[1:]).max()) + NCOLS if len(w) > 1 else NCOLS * int(w.max()) + NCOLS
    return dict(channel=ch, steps=cc.shape[0], survivors=int(cc.sum()), cmds=n, cycles=cyc, scan_us=us,
                drain_words=int(D.sum() + NCOLS * flush.sum()), count_words=cc.shape[0], fifo_words_max=occ,
                count_to_drain_min_tck=gmin, final_flush_gap_tck=gfin)


def main():
    global CC
    sf = int(sys.argv[1]) if len(sys.argv) > 1 else 10
    jobs = int(sys.argv[2]) if len(sys.argv) > 2 else 24
    ref = json.load(open(os.path.join(HERE, "results", f"ref_q14_sf{sf}.json")))
    c = ref["consts"]
    g1 = np.load(os.path.join(HERE, "cache", f"li_g1_sf{sf}.npz"))
    g4 = np.load(os.path.join(HERE, "cache", f"li_g4_sf{sf}.npz"))
    n = len(g1["price"])
    sel = (g1["ship"] >= c["ship_lo"]) & (g1["ship"] <= c["ship_hi"])
    img, CC = S.image(sel, {"ptype": g4["ptype"], "price": g1["price"], "disc": g1["disc"]}, T, n)
    # functional check on the stream image: the GPU computation on the landed arrays gives DuckDB's answer
    rev = img["price"].astype(np.int64) * (100 - img["disc"].astype(np.int64))
    rev[img["price"] == 0] = 0                                     # zero-padded flush lanes contribute nothing
    pm = (img["ptype"] >= c["promo_lo"]) & (img["ptype"] <= c["promo_hi"]) & (img["price"] != 0)
    assert int(rev.sum()) == ref["total_e4"] and int(rev[pm].sum()) == ref["promo_e4"]
    assert sum(int(x.sum()) for x in CC) == ref["rows"]
    out = os.path.join(HERE, "cache", f"bin_sf{sf}")
    for k, v in img.items():
        v.tofile(os.path.join(out, f"q14_stream_{k}.bin"))
    open(os.path.join(out, "q14_stream_n.txt"), "w").write(str(len(img["price"])))
    with ProcessPoolExecutor(jobs) as ex:
        res = list(ex.map(job, list(enumerate(CC))))
    with open(os.path.join(HERE, "results", f"pim_q14_raw_sf{sf}.csv"), "w", newline="") as fh:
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
    json.dump(summ, open(os.path.join(HERE, "results", f"pim_q14_sf{sf}.json"), "w"), indent=1)
    print(summ)


if __name__ == "__main__":
    main()
