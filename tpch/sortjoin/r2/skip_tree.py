#!/usr/bin/env python3
"""Tree layout (orders sorted by renumbered customer, lineitem following its orders) with zone skipping on the bank
side, early row switch on (k = 14). For the queries whose customer predicate is a key range (Q5 ASIA, Q8 AMERICA,
Q7 / Q7s FRANCE..GERMANY):
  lineitem scan: a step is skipped when all its windows are zero (the window unit sees them; tpch/sortjoin/skip.py);
  orders scan (chain): a step (4,096 orders) is skipped when the per-step min / max of o_custkey (zone map, a table
                 statistic) does not meet the customer range.
Also checks, on the tree layout, that the bank bitmap (functional model, tree low byte, windows over the tree rank)
equals DuckDB's rows of the same predicate set, and that the orders-scan bitmap over the active steps equals S.
    skip_tree.py [q ...]   -> results/skip_tree.json
"""
import json, os, sys
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
SJD = os.path.dirname(HERE)
sys.path.insert(0, SJD)
sys.path.insert(0, HERE)
import sj  # noqa: E402
import queries as QD  # noqa: E402
import run as R  # noqa: E402
import sj_es as E  # noqa: E402
import run_es as RE  # noqa: E402

ES = dict(k=14, wpos="keep")


def per_channel(active):
    G = len(active)
    return [int(active[ch::sj.CH].sum()) for ch in range(sj.CH)]


def main():
    qs = sys.argv[1:] or ["5", "8", "7s", "7"]
    con = sj.duck()
    L = json.load(open(os.path.join(sj.RES, "layout_sf10.json")))
    ctx = QD.Ctx(con, L)
    Q = QD.defs(ctx)
    sc = RE.scans(Q, ctx, L)
    okeys = np.load(os.path.join(sj.CACHE, "orders.npz"))["orderkey"].astype(np.int64)
    oc = np.load(os.path.join(sj.CACHE, "orders.npz"))
    li = np.load(os.path.join(sj.CACHE, "li.npz"))
    tr = np.load(os.path.join(sj.CACHE, "tree.npz"))
    oo, lo = tr["orders_order"], tr["li_order"]
    trank = tr["li_trank"].astype(np.int64)
    n, no = L["n"]["lineitem"], L["n"]["orders"]
    _, G = sj.steps_per_channel(n)
    _, Go = sj.steps_per_channel(no)
    ocust_t = oc["custkey"][oo].astype(np.int64)
    p = os.path.join(HERE, "results", "skip_tree.json")
    out = json.load(open(p)) if os.path.exists(p) else {}
    crange = {"5": ctx.crange(region="ASIA"), "8": ctx.crange(region="AMERICA"),
              "7s": (ctx.crange(nation="FRANCE")[0], ctx.crange(nation="GERMANY")[1]),
              "7": (ctx.crange(nation="FRANCE")[0], ctx.crange(nation="GERMANY")[1])}
    for q in qs:
        D = Q[int(q) if q.isdigit() else q]
        sets = D["sets"](okeys)
        r = dict(q=q)
        # ---- lineitem scan in the tree layout: windows over the tree rank, functional check vs DuckDB
        rp = R.pad(trank, G * sj.GROUP, -1)
        wins, anyw = {}, np.zeros(G * 8, bool)
        for nm, S in sets.items():
            _, W = sj.windows(rp, S[oo])
            wins[nm] = W
            anyw |= W.any(axis=1)
        cols = {c: li[c][lo] for c in R.cols_of(D["ops"])}
        M = R.functional(D["ops"], cols, wins, (trank & 255).astype(np.uint8), G * sj.GROUP)[:n]
        key = np.sort((li["orderkey"][lo].astype(np.int64) * 8 + li["linenumber"][lo])[M])
        ref = np.sort(next(iter(con.execute(D["ref"]).fetchnumpy().values())).astype(np.int64))
        r["lineitem_tree_exact"] = bool(np.array_equal(key, ref))
        assert r["lineitem_tree_exact"], q
        act = anyw.reshape(G, 8).any(axis=1)
        idx = np.nonzero(act)[0]
        r["li_active_groups"] = int(act.sum())
        r["li_active_fraction"] = float(act.mean())
        r["li_active_group_range"] = [int(idx.min()), int(idx.max()) + 1]
        r["li_active_contiguous"] = bool(idx.max() + 1 - idx.min() == len(idx))
        r["li_rows_outside_active_are_zero"] = bool(not M[: idx.min() * sj.GROUP].any() and
                                                    not M[(idx.max() + 1) * sj.GROUP:].any())
        steps = per_channel(act)
        name = "q7s_li" if q == "7s" else f"q{q}_li"
        ops, tab, nn, vs = sc[name]
        for v in vs:
            s1 = E.sim_scan(ops, tab, nn, R.VARIANTS[v], ES, steps=steps)
            s1.pop("channels")
            r[f"li_{v}"] = dict(scan_ms=s1["scan_ms"], steps_max=max(steps), tck_per_step=s1["tck_per_step"],
                                pim_ms=sj.pim_ms(s1["scan_ms"]))
        # ---- orders scan (chain) with the zone map of o_custkey per step of 4,096 orders
        clo, chi = crange[q]
        oc_pad = np.concatenate([ocust_t, np.full(Go * sj.GROUP - no, -1)])
        g = oc_pad.reshape(Go, sj.GROUP)
        gmin = np.where(g >= 0, g, np.iinfo(np.int64).max).min(axis=1)
        gmax = g.max(axis=1)
        oact = (gmax >= clo) & (gmin <= chi)
        r["orders_active_groups"] = int(oact.sum())
        r["orders_active_fraction"] = float(oact.mean())
        # the bank's orders bitmap over the active steps only = S (tree order): nothing is lost by skipping
        plan = sc[f"q{q}_orders"][0]
        plans = [plan] if not any(o["k"] == "PRD" for o in plan) else \
            [plan[:plan.index(dict(k="PRD"))], plan[plan.index(dict(k="PRD")) + 1:]]
        ok = True
        for pl, (nm, S) in zip(plans, sorted(sets.items(), key=lambda kv: kv[0] != "S7F")):
            Mo = R.functional(pl, {c: oc[c][oo] for c in R.cols_of(pl)}, {}, oc["clow"][oo], Go * sj.GROUP)
            Mo = Mo & np.repeat(oact, sj.GROUP)
            want = S[oo] if q != "7s" else sets["S7FG"][oo]
            ok &= bool(np.array_equal(Mo[:no], want))
        r["orders_skip_exact"] = ok
        assert ok, q
        osteps = per_channel(oact)
        s2 = E.sim_scan(plan, "orders", no, R.VARIANTS["spread_lc"], ES, steps=osteps)
        s2.pop("channels")
        s3 = E.sim_scan(plan, "orders", no, R.VARIANTS["spread_lc"], ES)
        s3.pop("channels")
        r["orders_zone"] = dict(scan_ms=s2["scan_ms"], steps_max=max(osteps), pim_ms=sj.pim_ms(s2["scan_ms"]))
        r["orders_full"] = dict(scan_ms=s3["scan_ms"], pim_ms=sj.pim_ms(s3["scan_ms"]))
        print(json.dumps(r), flush=True)
        out[q] = r
        json.dump(out, open(p, "w"), indent=1)


if __name__ == "__main__":
    main()
