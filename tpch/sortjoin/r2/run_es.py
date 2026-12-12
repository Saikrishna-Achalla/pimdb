#!/usr/bin/env python3
"""Round 2, task 1 (+ the bank scans of tasks 2 and 4): early row switch on every bank scan of the sorted-key join.

    run_es.py sweep [q ...]          k / wpos sweep on channel 0 only -> results/es_sweep.json
    run_es.py run [q ...] [--k 14] [--wpos keep]   all 24 channels -> results/es_<scan>.json

Scans (name: table, plan):
  lineitem / partsupp scans of Q3 Q4 Q5 Q7 Q7s Q10 Q21 Q2 Q20 Q8 Q19 (queries.py plans), variants spread_lc (no new
  hardware) and direct_lc (+200 GE direct-V flag);
  orders scans of the chains (queries.py 'chain', dbgen layout) for Q4 Q5 Q7 Q8 Q10 Q21, plus Q7s (new: one orders
  scan with the FRANCE..GERMANY customer range);
  Q3 tree chain: customer scan (segment) and orders scan (date + customer window on clow);
  Q20L: second lineitem scan of Q20 (shipdate in 1994 AND supplier in CANADA), new here.
Each scan is also run without the early switch through the same binary (regression against tpch/sortjoin's numbers).
New plans (Q7s orders, Q20L lineitem) are checked bit-exact against DuckDB here; the others' bitmaps do not change
(same commands, same plans: checked in tpch/sortjoin/run.py).
"""
import argparse, json, os, sys, time
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
SJD = os.path.dirname(HERE)
sys.path.insert(0, SJD)
sys.path.insert(0, HERE)
import sj  # noqa: E402
import queries as QD  # noqa: E402
import run as R  # noqa: E402
import sj_es as E  # noqa: E402

RES = os.path.join(HERE, "results")
FACT_Q = ["3", "4", "5", "7", "7s", "10", "21", "2", "20", "8", "19"]
CHAIN_Q = ["4", "5", "7", "7s", "8", "10", "21"]


def scans(Q, ctx, L):
    """-> {name: (ops, table, n, [variants])}"""
    out = {}
    n_li, n_ps, n_o = L["n"]["lineitem"], L["n"]["partsupp"], L["n"]["orders"]
    for q in FACT_Q:
        D = Q[int(q) if q.isdigit() else q]
        tab = D["table"]
        has_win = any(o["k"] == "PSEL" for o in D["ops"])
        out[f"q{q}_{'li' if tab == 'lineitem' else 'ps'}"] = (D["ops"], tab, L["n"][tab],
                                                               ["spread_lc", "direct_lc"] if has_win else ["spread_lc"])
    for q in CHAIN_Q:
        if q == "7s":
            fr_c, de_c = ctx.crange(nation="FRANCE"), ctx.crange(nation="GERMANY")
            ops = [QD.PCMP("custkey", 32, lo=fr_c[0], hi=de_c[1], mop="SET")]
        else:
            ch = Q[int(q)]["chain"]
            ops = ch["orders"] if "orders" in ch else ch["orders2"][0] + [dict(k="PRD")] + ch["orders2"][1]
        out[f"q{q}_orders"] = (ops, "orders", n_o, ["spread_lc"])
    ch3 = Q[3]["chain"]
    out["q3_tree_customer"] = (ch3["cust"], "customer", len(np.load(os.path.join(sj.CACHE, "cust.npz"))["old"]),
                               ["spread_lc"])
    out["q3_tree_orders"] = (ch3["orders"], "orders", n_o, ["spread_lc"])
    sa = ctx.srange(nation="SAUDI ARABIA")
    # Q21 with two bitmaps from one scan: late lines of status-F orders (kept in M1, read second), and the l1
    # candidates (that AND the SAUDI ARABIA supplier range, read first). Same rows opened as q21_li.
    out["q21b_li"] = ([QD.PCC("receipt", "commit", QD.GT, mop="SET"), QD.PSEL("S21"), QD.PMC("M1", "M", "SET"),
                       QD.PCMP("suppkey", 32, lo=sa[0], hi=sa[1]), dict(k="PRD"), QD.PMC("M", "M1", "SET")],
                      "lineitem", n_li, ["spread_lc", "direct_lc"])
    ca = ctx.srange(nation="CANADA")
    out["q20L_li"] = ([QD.PCMP("ship", 16, lo=QD.d("1994-01-01"), hi=QD.d("1995-01-01") - 1, mop="SET"),
                       QD.PCMP("suppkey", 32, lo=ca[0], hi=ca[1])], "lineitem", n_li, ["spread_lc"])
    return out


def check_new(con, ctx, Q, sc):
    """Bit-exact checks of the plans that are new in round 2."""
    out = {}
    okeys = np.load(os.path.join(sj.CACHE, "orders.npz"))["orderkey"].astype(np.int64)
    oc = np.load(os.path.join(sj.CACHE, "orders.npz"))
    no = len(okeys)
    _, G = sj.steps_per_channel(no)
    ops = sc["q7s_orders"][0]
    Mo = R.functional(ops, {c: oc[c] for c in R.cols_of(ops)}, {}, oc["clow"], G * sj.GROUP)[:no]
    S = Q["7s"]["sets"](okeys)["S7FG"]
    out["q7s_orders"] = dict(exact=bool(np.array_equal(Mo, S)), members=int(Mo.sum()))
    ops = sc["q20L_li"][0]
    n = sc["q20L_li"][2]
    _, G = sj.steps_per_channel(n)
    li = np.load(os.path.join(sj.CACHE, "li.npz"))
    M = R.functional(ops, {c: li[c] for c in R.cols_of(ops)}, {}, li["olow"], G * sj.GROUP)[:n]
    key = np.sort((li["orderkey"].astype(np.int64) * 8 + li["linenumber"])[M])
    sql = f"""select {QD.LI_KEY} from lineitem join supplier on l_suppkey = s_suppkey join nation
        on s_nationkey = n_nationkey where n_name = 'CANADA' and l_shipdate >= date '1994-01-01'
        and l_shipdate < date '1995-01-01'"""
    ref = np.sort(next(iter(con.execute(sql).fetchnumpy().values())).astype(np.int64))
    out["q20L_li"] = ([QD.PCMP("ship", 16, lo=QD.d("1994-01-01"), hi=QD.d("1995-01-01") - 1, mop="SET"),
                       QD.PCMP("suppkey", 32, lo=ca[0], hi=ca[1])], "lineitem", n_li, ["spread_lc"])
    return out


def check_new(con, ctx, Q, sc):
    """Bit-exact checks of the plans that are new in round 2."""
    out = {}
    okeys = np.load(os.path.join(sj.CACHE, "orders.npz"))["orderkey"].astype(np.int64)
    oc = np.load(os.path.join(sj.CACHE, "orders.npz"))
    no = len(okeys)
    _, G = sj.steps_per_channel(no)
    ops = sc["q7s_orders"][0]
    Mo = R.functional(ops, {c: oc[c] for c in R.cols_of(ops)}, {}, oc["clow"], G * sj.GROUP)[:no]
    S = Q["7s"]["sets"](okeys)["S7FG"]
    out["q7s_orders"] = dict(exact=bool(np.array_equal(Mo, S)), members=int(Mo.sum()))
    ops = sc["q20L_li"][0]
    n = sc["q20L_li"][2]
    _, G = sj.steps_per_channel(n)
    li = np.load(os.path.join(sj.CACHE, "li.npz"))
    M = R.functional(ops, {c: li[c] for c in R.cols_of(ops)}, {}, li["olow"], G * sj.GROUP)[:n]
    key = np.sort((li["orderkey"].astype(np.int64) * 8 + li["linenumber"])[M])
    ref = np.sort(con.execute(f"""select {QD.LI_KEY} from lineitem join supplier on l_suppkey = s_suppkey
        join nation on s_nationkey = n_nationkey where n_name = 'CANADA' and l_shipdate >= date '1994-01-01'
        and l_shipdate < date '1995-01-01'""").fetchnumpy()[QD.LI_KEY.replace('::bigint', '').join(['', ''])
        if False else None] if False else next(iter(con.execute(f'''select {QD.LI_KEY} from lineitem join supplier
        on l_suppkey = s_suppkey join nation on s_nationkey = n_nationkey where n_name = 'CANADA'
        and l_shipdate >= date '1994-01-01' and l_shipdate < date '1995-01-01' ''').fetchnumpy().values())).astype(np.int64))
    out["q20L_li"] = dict(exact=bool(len(key) == len(ref) and np.array_equal(key, ref)), members=int(M.sum()))
    # q21b: the first PRD (prefix of the plan) = the existing Q21 bitmap; the final M = late AND status F
    ops = sc["q21b_li"][0]
    D = Q[21]
    S21 = D["sets"](okeys)
    rank_pad = R.pad(li["orank"].astype(np.int64), G * sj.GROUP, -1)
    _, W = sj.windows(rank_pad, S21["S21"])
    cols = {c: li[c] for c in R.cols_of(ops)}
    pre = R.functional(ops[:ops.index(dict(k="PRD"))], cols, {"S21": W}, li["olow"], G * sj.GROUP)[:n]
    ref1 = R.functional(D["ops"], {c: li[c] for c in R.cols_of(D["ops"])}, {"S21": W}, li["olow"], G * sj.GROUP)[:n]
    fin = R.functional(ops, cols, {"S21": W}, li["olow"], G * sj.GROUP)[:n]
    late = (li["commit"] < li["receipt"]) & S21["S21"][li["orank"]]
    out["q21b_li"] = dict(exact=bool(np.array_equal(pre, ref1) and np.array_equal(fin, late)),
                          first_prd=int(pre.sum()), second_prd=int(fin.sum()))
    for k, v in out.items():
        assert v["exact"], f"{k} differs from DuckDB"
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["sweep", "run", "check"])
    ap.add_argument("only", nargs="*")
    ap.add_argument("--k", type=int, default=14)
    ap.add_argument("--wpos", default="keep")
    ap.add_argument("--jobs", type=int, default=24)
    a = ap.parse_args()
    con = sj.duck()
    L = json.load(open(os.path.join(sj.RES, "layout_sf10.json")))
    L["n"].setdefault("orders", 15000000)
    ctx = QD.Ctx(con, L)
    Q = QD.defs(ctx)
    sc = scans(Q, ctx, L)
    names = [s for s in sc if not a.only or s in a.only or s.split("_")[0][1:] in a.only]
    os.makedirs(RES, exist_ok=True)
    if a.mode == "check":
        r = check_new(con, ctx, Q, sc)
        json.dump(r, open(os.path.join(RES, "es_newplans_check.json"), "w"), indent=1)
        print(r)
        return
    if a.mode == "sweep":
        p = os.path.join(RES, "es_sweep.json")
        out = json.load(open(p)) if os.path.exists(p) else {}
        grid = [dict(early=False)] + [dict(k=k, wpos=w) for k in (0, 4, 8, 12, 13, 14, 15, 16) for w in ("keep", "gap")]
        for nm in names:
            ops, tab, n, vs = sc[nm]
            for v in vs:
                key = f"{nm}/{v}"
                out[key] = {}
                for es in grid:
                    r = E.sim_scan(ops, tab, n, R.VARIANTS[v], es, channels=[0], jobs=1)
                    tag = "none" if not es.get("early", True) else f"k{es['k']}_{es['wpos']}"
                    out[key][tag] = r["tck_per_step"]
                print(key, {t: round(x, 1) for t, x in out[key].items()}, flush=True)
                json.dump(out, open(p, "w"), indent=1)
        return
    for nm in names:
        ops, tab, n, vs = sc[nm]
        res = dict(scan=nm, table=tab, n=n, k=a.k, wpos=a.wpos)
        for v in vs:
            t0 = time.time()
            r0 = E.sim_scan(ops, tab, n, R.VARIANTS[v], dict(early=False), jobs=a.jobs)
            r0.pop("channels")
            r1 = E.sim_scan(ops, tab, n, R.VARIANTS[v], dict(k=a.k, wpos=a.wpos), jobs=a.jobs)
            r1.pop("channels")
            res[v] = dict(before=r0, after=r1, pim_ms_before=sj.pim_ms(r0["scan_ms"]), pim_ms_after=sj.pim_ms(r1["scan_ms"]))
            print(f"{nm:18s} {v:9s} tCK/step {r0['tck_per_step']:6.1f} -> {r1['tck_per_step']:6.1f}  scan "
                  f"{r0['scan_ms']:.4f} -> {r1['scan_ms']:.4f} ms  min PU->PRD {r1['min_pu_to_prd']} "
                  f"PRD->next PU {r1['min_prd_to_next_pu']}  ({time.time() - t0:.0f} s)", flush=True)
        json.dump(res, open(os.path.join(RES, f"es_{nm}.json"), "w"), indent=1)


if __name__ == "__main__":
    main()
