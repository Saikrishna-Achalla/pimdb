#!/usr/bin/env python3
"""Steps whose windows are all zero need no commands (the controller sees the windows before the step; the GPU knows
the step's bitmap is zero). Counts them for the dbgen layout and for the tree layout (orders sorted by renumbered
customer, region-major, lineitem following), and simulates the lineitem scan with only the remaining steps.
Note: the GPU-only baseline can skip the same blocks with the same information (zone skipping).
    skip.py [q ...]  -> results/skip.json
"""
import json, os, sys
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sj, queries as QD, run as R  # noqa: E402

VAR = "spread_lc"


def active(rank_sorted, S, n):
    steps, G = sj.steps_per_channel(n)
    rp = R.pad(rank_sorted.astype(np.int64), G * sj.GROUP, -1)
    _, W = sj.windows(rp, S)
    nz = W.reshape(G, 8, 256).any(axis=(1, 2))          # group has a nonzero window
    per_ch = [int(nz[ch::sj.CH].sum()) for ch in range(sj.CH)]
    return nz, per_ch


def main():
    qs = sys.argv[1:] or ["5", "7s", "8", "3", "10"]
    con = sj.duck()
    L = json.load(open(os.path.join(sj.RES, "layout_sf10.json")))
    Q = QD.defs(QD.Ctx(con, L))
    okeys = np.load(os.path.join(sj.CACHE, "orders.npz"))["orderkey"].astype(np.int64)
    li = np.load(os.path.join(sj.CACHE, "li.npz"))
    tr = np.load(os.path.join(sj.CACHE, "tree.npz"))
    n = L["n"]["lineitem"]
    out = {}
    for qs_ in qs:
        q = int(qs_) if qs_.isdigit() else qs_
        D = Q[q]
        sets = D["sets"](okeys)
        S = np.zeros(len(okeys), bool)
        for v in sets.values():
            S |= v                                        # a step is skipped only if every stream's window is zero
        r = {}
        for lay, rank, St in (("dbgen", li["orank"], S), ("tree", tr["li_trank"], S[tr["orders_order"]])):
            nz, per_ch = active(rank, St, n)
            sim = sj.sim_scan(D["ops"], "lineitem", n, R.VARIANTS[VAR], steps=per_ch)
            sim.pop("channels")
            r[lay] = dict(groups=int(len(nz)), active_groups=int(nz.sum()), active_fraction=float(nz.mean()),
                          max_active_steps=max(per_ch), scan_ms=sim["scan_ms"])
            print(f"Q{q} {lay}: {nz.mean():.1%} of steps active, slowest channel {max(per_ch)} steps, "
                  f"scan {sim['scan_ms']:.4f} ms", flush=True)
        out[str(q)] = r
    json.dump(out, open(os.path.join(sj.RES, "skip.json"), "w"), indent=1)


if __name__ == "__main__":
    main()
