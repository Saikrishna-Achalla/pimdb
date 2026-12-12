#!/usr/bin/env python3
"""Q19 on the PIM side: the AND superset of the three OR groups in the bank (shipmode == AIR, shipinstruct == DELIVER
IN PERSON, quantity 1-30, size 1-15, brand #12..#34; notes/20 section 2), stream (brand, container, size, quantity,
price, discount) of the survivors (stream.py); the exact OR of AND groups is rechecked on the GPU (notes/20 D3).
24 channels, slowest; channel 0 traced for the count-word latency.

Tiles (T = 256): G1 row s: price 0-31, discount 48-55, quantity 56-63; G2 row 611 + s: shipmode 32-39, shipinstruct
40-47; G4 row 1833 + s: brand 32-39, container 40-47, size 48-55. Per step: G2: PCMP 32..39 (== AIR, SET),
PCMP 40..47 (== DIP, AND); G4: PCMP 48..55 (size, AND), PCMP 32..39 (brand range, AND); G1: PCMP 56..63 (quantity,
AND), PGAG 56..63, 0..31, 48..55 (pack quantity, price, discount); G4: PGAG 32..39, 40..47, 48..55 (pack brand,
container, size); count PRD; drains in between (112 compute commands, 4 row opens per step).
    q19_pim.py [sf=10] [jobs=24] -> results/pim_q19_raw_sf<sf>.csv, results/pim_q19_sf<sf>.json,
                                    cache/bin_sf<sf>/q19_stream_{brand,container,size,qty,price,disc}.bin, q19_groups.txt
"""
import csv, json, os, sys
from concurrent.futures import ProcessPoolExecutor
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import stream as S                                                   # noqa: E402

T, NCOLS, G2_BASE, G4_BASE = 256, 6, 611, 1833


def seq(s):
    r2, r4 = G2_BASE + s, G4_BASE + s
    w = lambda name, row, a, k: [(name, row, a + i) for i in range(k)]
    return (w("PCMP", r2, 32, 8) + w("PCMP", r2, 40, 8) + w("PCMP", r4, 48, 8) + w("PCMP", r4, 32, 8)
            + w("PCMP", s, 56, 8) + w("PGAG", s, 56, 8) + w("PGAG", s, 0, 32) + w("PGAG", s, 48, 8)
            + w("PGAG", r4, 32, 8) + w("PGAG", r4, 40, 8) + w("PGAG", r4, 48, 8))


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
    ref = json.load(open(os.path.join(HERE, "results", f"ref_q19_sf{sf}.json")))
    u = ref["superset"]
    g1 = np.load(os.path.join(HERE, "cache", f"li_g1_sf{sf}.npz"))
    g2 = np.load(os.path.join(HERE, "cache", f"li_g2_sf{sf}.npz"))
    g2b = np.load(os.path.join(HERE, "cache", f"li_g2b_sf{sf}.npz"))
    g4b = np.load(os.path.join(HERE, "cache", f"li_g4b_sf{sf}.npz"))
    n = len(g1["price"])
    qty, size, brand = g1["qty"], g4b["size"], g4b["brand"]
    sel = ((g2["shipmode"] == u["mode"]) & (g2b["instruct"] == u["instruct"]) & (qty >= u["qty_lo"]) & (qty <= u["qty_hi"])
           & (size >= u["size_lo"]) & (size <= u["size_hi"]) & (brand >= u["brand_lo"]) & (brand <= u["brand_hi"]))
    img, CC = S.image(sel, {"brand": brand, "container": g4b["container"], "size": size, "qty": qty,
                            "price": g1["price"], "disc": g1["disc"]}, T, n)
    # functional check on the landed stream: exact OR of the three AND groups + revenue = DuckDB (zero lanes: size 0)
    ex = np.zeros(len(img["qty"]), bool)
    for g in ref["groups"]:
        ex |= ((img["brand"] == g["brand"]) & np.isin(img["container"], g["containers"]) & (img["qty"] >= g["qty_lo"])
               & (img["qty"] <= g["qty_hi"]) & (img["size"] >= g["size_lo"]) & (img["size"] <= g["size_hi"]))
    r = int((img["price"][ex].astype(np.int64) * (100 - img["disc"][ex].astype(np.int64))).sum())
    assert r == ref["revenue_e4"] and int(ex.sum()) == ref["final_selected"], (r, ref["revenue_e4"])
    assert sum(int(x.sum()) for x in CC) == ref["pim_selected"]
    out = os.path.join(HERE, "cache", f"bin_sf{sf}")
    for k, v in img.items():
        v.tofile(os.path.join(out, f"q19_stream_{k}.bin"))
    open(os.path.join(out, "q19_stream_n.txt"), "w").write(str(len(img["qty"])))
    # predicate constants for gpu/tpch_bench q19: superset line, then one line per exact group
    G = [f"{u['qty_lo']} {u['qty_hi']} {u['size_lo']} {u['size_hi']} {u['brand_lo']} {u['brand_hi']}"]
    G += [" ".join(map(str, [g["brand"], g["qty_lo"], g["qty_hi"], g["size_lo"], g["size_hi"]] + g["containers"]))
          for g in ref["groups"]]
    open(os.path.join(out, "q19_groups.txt"), "w").write("\n".join(G) + "\n")
    with ProcessPoolExecutor(jobs) as ex:
        res = list(ex.map(job, list(enumerate(CC))))
    with open(os.path.join(HERE, "results", f"pim_q19_raw_sf{sf}.csv"), "w", newline="") as fh:
        wr = csv.DictWriter(fh, fieldnames=list(res[0]))
        wr.writeheader()
        wr.writerows(res)
    slow = max(res, key=lambda r: r["cycles"])
    r0 = res[0]
    summ = dict(sf=sf, scan_ms=slow["scan_us"] / 1e3, slowest_channel=slow["channel"], steps_max=slow["steps"],
                tck_per_step=slow["cycles"] / slow["steps"], stream_words=sum(r["drain_words"] for r in res),
                stream_MB=sum(r["drain_words"] for r in res) * 32 / 1e6, image_len=len(img["qty"]),
                fifo_words_max=max(r["fifo_words_max"] for r in res),
                count_to_drain_min_tck=r0["count_to_drain_min_tck"], final_flush_gap_tck=r0["final_flush_gap_tck"],
                read_latency_tck=S.READ_LAT, functional_ok=True)
    assert summ["count_to_drain_min_tck"] >= S.READ_LAT, summ
    json.dump(summ, open(os.path.join(HERE, "results", f"pim_q19_sf{sf}.json"), "w"), indent=1)
    print(summ)


if __name__ == "__main__":
    main()
