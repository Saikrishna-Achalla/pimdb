#!/usr/bin/env python3
"""Offload gate for the sorted-key join (round 2, task 3): per query, choose GPU only, PIM (one bank scan of the
fact table) or chained (orders scan in the bank, then the fact scan), from a cost model that uses only what the
system has before running the query. No query is named in the model; each query enters only through its own plan
(the predicates of its SQL, as the planner sees them).

What the gate reads (all [stat], kept at load time, not charged):
  row counts; the per-step zone map (min / max per 4,096 rows, the bank's step) of o_custkey (renumbered), the
  clustering key of the stored (tree) order; table-level min / max of every other predicate column (o_orderdate,
  o_orderstatus code, c_mktsegment code, p_type / p_size codes, the fact tables' predicate columns);
  the bank command plan of each scan (deterministic: commands per step and rows opened per step).
What it estimates:
  z      fraction of the orders (and of their lineitem rows) the query can touch: steps whose o_custkey min / max
         meets a customer key range (1 if the query has none)
  s_dim  fraction of dimension rows passing, from the zone maps, uniform within a block (as tpch/gate_hc.py);
         LIKE on a string gets the textbook default 0.05; a column-vs-column compare 0.5
  s_fact fraction of fact rows passing the fact table's own predicates (the bank plan's compares), same method;
         survivors = s_dim z s_fact n_fact, which sets the cost of turning a bitmap into row ids (select)
GPU rates [meas, calibration chains in r2_bench 'calib', not query chains]: one small op L, streaming bandwidth BW
(cmp_mask over 120 MB), expansion and gathers per expanded row (one quarter's orders -> 2.3 M rows), window cut per
block. Bank rate [formula]: tCK per step = 1.115 x (4 x (PU commands - rows) + 64 x rows + 34 x (extra PRD groups)),
the floor of tpch/levels (64 tCK per row switch with the early switch, 4 tCK per PU slot) with the refresh factor
fitted there on the filter-only scans (Q1, Q6, Q19 of the old layout), not on these plans.
Path costs (the remainder after the fact filter is the same work in every path and is left out):
  GPU    = dims_gpu + min(scan plan: every fact predicate column + the low-byte probe over the zone,
                          expand plan: L x 4 + x (expand + one gather per fact predicate column), x = s_dim z n_fact)
  PIM    = dims_gpu + cut + bank(fact) + 2 gaps + one PIM phase (27 tCK + 2 x 150 ns)
  chain  = small GPU dims (non-key-range customer filter, part filter) + bank(orders) + cut + bank(fact)
           + 4 gaps + two PIM phases          (only when every orders-side predicate is a bank predicate)
  dims_gpu = orders-side compares over z n_orders (+ customer filter and o_custkey probe when it is not a range)
The gate picks the smallest estimate. Its own run time (Python, median of 200) is charged to the query.
    gate_r2.py -> results/gate_r2.json
"""
import csv, json, math, os, statistics, sys, time
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
SJD = os.path.dirname(HERE)
sys.path.insert(0, SJD)
sys.path.insert(0, HERE)
import sj  # noqa: E402
import queries as QD  # noqa: E402
import run as R  # noqa: E402
import run_es as RE  # noqa: E402

BLOCK = 4096
TCK_MS = sj.TCK_NS * 1e-6
PHASE_MS = sj.READ_LAT * TCK_MS + sj.SWITCH_MS
REFRESH = 1.115                       # tpch/levels: mean / floor step on Q1, Q6, Q19 (filter-only scans)
W = dict(odate=2, custkey=4, status=1, segment=1, ship=2, commit=2, receipt=2, suppkey=4, rf=1, mode=1, instruct=1,
         qty=1, p_type=1, p_size=1, p_name=56)


def cal():
    rows = {(r["layout"], r["query"], r["variant"]): r for r in csv.DictReader(open(os.path.join(HERE, "results", "gpu",
                                                                                                "r2_chains.csv")))}
    g = lambda v: float(rows[("tree", "CAL", v)]["total_ms"])
    L = g("small_op")
    bw = 119972104 / (g("scan_i16_N") - L)                                     # bytes per ms
    ex = [float(x) for x in rows[("tree", "CAL", "expand")]["op_ms"].split(";")]
    nrow = 2294856
    gap = max(float(rows[(lay, "ALL", "gap")]["total_ms"]) for lay in ("tree", "dbgen"))
    sel = (ex[1] - L - 15000000 / 8 / bw) / 573671                            # select_ordered, per id written
    return dict(L=L, BW=bw, exp=ex[2] / nrow, g1=ex[3] / nrow, g4=ex[4] / nrow, g2=(ex[3] + ex[4]) / 2 / nrow,
                cut=g("cut_all") / 117161, gap=gap, sel=sel)


def gather_rate(C, w):
    return C["g1"] if w == 1 else (C["g2"] if w == 2 else C["g4"])


def step_tck(ops, table, variant="spread_lc"):
    """Bank tCK per step from the command plan (formula, not the simulator)."""
    var = R.VARIANTS[variant]
    tiles, nt = sj.tiles_for(table, var)
    c = sj.step_cmds(sj.prepare(ops, var, tiles), tiles, [t * 1000 for t in range(nt)], 1, var)
    seq = [x[1] for x in c if x[0] in ("PCMP", "PALU")]
    rows = sum(1 for i, r in enumerate(seq) if i == 0 or r != seq[i - 1])
    prd = sum(1 for x in c if x[0] == "PRD")
    return REFRESH * (4 * (len(seq) - rows) + 64 * rows + 34 * (prd - 1))


_STEP = {}


def bank_ms(ops, table, n, z, variant="spread_lc"):
    """Steps of the slowest channel x tCK per step. The tCK per step of a plan is computed once when the plan is
    built (cached; like the GPU chains, plans are prepared ahead) and is not part of the charged gate time."""
    key = (id(ops), table, variant)
    if key not in _STEP:
        _STEP[key] = step_tck(ops, table, variant)
    steps = math.ceil(math.ceil(n / BLOCK) * z / sj.CH)
    return steps * _STEP[key] * TCK_MS


class Stats:
    """Zone maps (per 4,096 rows) of the stored tables, tree order for orders."""

    def __init__(self, con):
        oc = np.load(os.path.join(sj.CACHE, "orders.npz"))
        oo = np.load(os.path.join(sj.CACHE, "tree.npz"))["orders_order"]
        cu = np.load(os.path.join(sj.CACHE, "cust.npz"))
        pa = con.execute("""select dense_rank() over (order by p_type) - 1 t, p_size s from part
                            order by p_partkey""").fetchnumpy()
        self.n = dict(lineitem=59986052, orders=15000000, customer=1500000, part=2000000, partsupp=8000000)
        self.zm = {}
        li = np.load(os.path.join(sj.CACHE, "li.npz"))
        ps = np.load(os.path.join(sj.CACHE, "ps.npz"))
        fact = [(f"lineitem.{c}", li[c]) for c in ("ship", "suppkey", "rf", "mode", "instruct", "qty")] + \
            [("partsupp.suppkey", ps["suppkey"])]
        for name, a in [("custkey", oc["custkey"][oo]), ("odate", oc["odate"][oo]), ("status", oc["status"][oo]),
                        ("segment", cu["segment"]), ("p_type", pa["t"]), ("p_size", pa["s"])] + fact:
            a = a.astype(np.int64)
            # per-step zone map for the clustering key o_custkey; one min / max for the whole table for the other
            # columns (their blocks span the full range in this layout, so the per-block map adds nothing)
            st = np.arange(0, len(a), BLOCK) if name == "custkey" else np.array([0])
            self.zm[name] = (np.minimum.reduceat(a, st), np.maximum.reduceat(a, st), np.diff(np.append(st, len(a))))

        mn, mx, n = self.zm["custkey"]
        self.ck_sorted = bool((np.diff(mn) >= 0).all() and (np.diff(mx) >= 0).all())
        self.ck_cum = np.concatenate([[0], np.cumsum(n)])

    def zone(self, col, lo, hi):
        """fraction of rows in blocks whose [min, max] meets [lo, hi] (binary search when the column is clustered)"""
        mn, mx, n = self.zm[col]
        if col == "custkey" and self.ck_sorted:
            i0 = int(np.searchsorted(mx, lo, side="left"))
            i1 = int(np.searchsorted(mn, hi, side="right"))
            return float((self.ck_cum[i1] - self.ck_cum[i0]) / self.ck_cum[-1]), None
        hit = (mx >= lo) & (mn <= hi)
        return float(n[hit].sum() / n.sum()), hit

    def sel(self, col, lo, hi, hit=None):
        mn, mx, n = self.zm[col]
        if len(mn) == 1:                                  # table-level min / max: plain arithmetic
            a, b = int(mn[0]), int(mx[0])
            return max(0, min(hi, b) - max(lo, a) + 1) / (b - a + 1)
        f = np.clip(np.minimum(hi, mx) - np.maximum(lo, mn) + 1, 0, None) / (mx - mn + 1)
        if hit is not None:
            f, n = f[hit], n[hit]
        return float((f * n).sum() / n.sum())


def plans(ctx, Q, sc):
    """Per query, the planner's view: fact table and its predicate columns, orders-side predicates (column, lo, hi),
    customer range, customer / part predicates on the GPU, and the bank plans (fact, orders). From the query's SQL
    predicates (queries.py)."""
    d = QD.d
    asia, amer = ctx.crange(region="ASIA"), ctx.crange(region="AMERICA")
    frde = (ctx.crange(nation="FRANCE")[0], ctx.crange(nation="GERMANY")[1])
    F = ctx.code("status", "F")
    bld = ctx.code("segment", "BUILDING")
    P = {}
    P["Q3"] = dict(fact="lineitem", fcols=["ship"], ocols=[("odate", -32768, d("1995-03-15") - 1)],
                   cpred=("segment", bld, bld), fact_ops=[("q3_li", "lineitem")], orders_ops=("q3_tree_orders",),
                   extra_gpu="customer")
    P["Q4"] = dict(fact="lineitem", fcols=["commit", "receipt"], ocols=[("odate", d("1993-07-01"), d("1993-10-01") - 1)],
                   fact_ops=[("q4_li", "lineitem")], orders_ops=("q4_orders",))
    P["Q5"] = dict(fact="lineitem", fcols=["suppkey"], ocols=[("odate", d("1994-01-01"), d("1995-01-01") - 1),
                                                              ("custkey",) + tuple(asia)],
                   crange=asia, fact_ops=[("q5_li", "lineitem")], orders_ops=("q5_orders",))
    P["Q7"] = dict(fact="lineitem", fcols=["suppkey", "ship"], ocols=[("custkey",) + frde], crange=frde,
                   fact_ops=[("q7_li", "lineitem"), ("q7s_li", "lineitem")], orders_ops=("q7_orders", "q7s_orders"))
    P["Q8"] = dict(fact="lineitem", fcols=[], ocols=[("odate", d("1995-01-01"), d("1996-12-31")),
                                                     ("custkey",) + tuple(amer)],
                   crange=amer, fact_ops=[("q8_li", "lineitem")], orders_ops=("q8_orders",), extra_gpu="part")
    P["Q10"] = dict(fact="lineitem", fcols=["rf"], ocols=[("odate", d("1993-10-01"), d("1994-01-01") - 1)],
                    fact_ops=[("q10_li", "lineitem")], orders_ops=("q10_orders",))
    P["Q21"] = dict(fact="lineitem", fcols=["suppkey", "commit", "receipt"], ocols=[("status", F, F)],
                    fact_ops=[("q21b_li", "lineitem")], orders_ops=("q21_orders",))
    P["Q2"] = dict(fact="partsupp", fcols=["suppkey"], pcols=[("p_size", 15, 15), ("p_type", None, None)],
                   fact_ops=[("q2_ps", "partsupp")])
    P["Q20"] = dict(fact="partsupp", fcols=["suppkey"], pcols=[("p_name", "like")],
                    fact_ops=[("q20_ps", "partsupp"), ("q20L_li", "lineitem")], second_fact_cols=["ship", "suppkey"])
    P["Q19"] = dict(fact="lineitem", fcols=["mode", "instruct", "qty"], fact_ops=[("q19_li", "lineitem")])
    P["Q17"] = dict(fact="lineitem", fcols=[], fact_ops=[])
    for k, v in P.items():
        v["sc"] = sc
    return P


def estimate(p, S, C):
    """-> dict(gpu=, pim=, chain=) in ms (fact filtering + dimension work only)."""
    L, BW = C["L"], C["BW"]
    sc = p["sc"]
    if not p["fact_ops"]:
        return dict(gpu=0.0, pim=None, chain=None, z=1.0, s_dim=1.0, s_fact=1.0, surv=0)
    nf = S.n[p["fact"]]
    z, hit = 1.0, None
    if p.get("crange"):
        z, hit = S.zone("custkey", *p["crange"])
    # dimension selectivity and GPU dimension work
    s_dim, dims = 1.0, 0.0
    if "ocols" in p:
        no = S.n["orders"]
        for c, lo, hi in p["ocols"]:
            if c == "custkey" and p.get("crange"):
                continue                                  # the customer range is the zone itself
            s_dim *= S.sel(c, lo, hi)
            dims += L + z * no * W[c] / BW
        if p.get("cpred"):
            c, lo, hi = p["cpred"]
            s_dim *= S.sel(c, lo, hi)
            dims += L + S.n["customer"] * W[c] / BW + L + z * no * 4 / BW        # filter + probe of o_custkey
    if "pcols" in p:
        npart = S.n["part"]
        for t in p["pcols"]:
            c = t[0]
            if t[1] == "like":
                s_dim *= 0.05
            elif t[1] is None:
                s_dim *= 1.0 / 30                         # a LIKE '%x' over a 150-value dictionary: 5 types match
            else:
                s_dim *= S.sel(c, t[1], t[2])
            dims += L + npart * W[c] / BW
    if p.get("extra_gpu") == "part":
        dims_extra = L + S.n["part"] * 1 / BW
        dims += dims_extra
    # fact predicate selectivity from the fact table's zone maps, through the first fact plan's own predicates
    s_fact = 1.0
    ops0 = sc[p["fact_ops"][0][0]][0]
    for o in ops0:
        if o["k"] == "PCMP" and o.get("mop") != "OR":
            zm = f"{p['fact']}.{o['col']}"
            if zm in S.zm:
                lo = sj.TMIN[o["bits"]] if o.get("lo") is None else o["lo"]
                hi = sj.TMAX[o["bits"]] if o.get("hi") is None else o["hi"]
                s_fact *= S.sel(zm, lo, hi)
        elif o["k"] == "PCC":
            s_fact *= 0.5
    sel = lambda nbits, k: L + nbits / 8 / BW + k * C["sel"]
    # GPU-only fact side
    zf = z * nf
    x = s_dim * zf
    surv = x * s_fact
    scan = sum(L + zf * W[c] / BW for c in p["fcols"]) + (L + zf / BW if s_dim < 1 else 0) + sel(zf, surv)
    if s_dim < 1:
        nd = z * (S.n["orders"] if "ocols" in p else S.n["part"])
        expand = sel(nd, s_dim * nd) + 4 * L + x * (C["exp"] + sum(gather_rate(C, W[c]) for c in p["fcols"])) + \
            (sel(x, surv) + L + surv * C["g4"] if p["fcols"] else 0)
    else:
        expand = float("inf")
    if p.get("second_fact_cols"):                         # a second fact table filtered on the GPU (full scan)
        scan += sum(L + S.n["lineitem"] * W[c] / BW for c in p["second_fact_cols"])
        expand += sum(L + S.n["lineitem"] * W[c] / BW for c in p["second_fact_cols"])
    gpu = dims + min(scan, expand)
    # PIM: one phase per fact scan, choose the cheaper bank plan when there are two forms
    bank = []
    for name, tab in p["fact_ops"]:
        ops, t, n, _ = sc[name]
        bank.append(bank_ms(ops, t, n, z if t == "lineitem" else 1.0))
    if p.get("second_fact_cols"):
        bank_fact = sum(bank)
        phases = len(bank)
    else:
        bank_fact = min(bank)
        phases = 1
    blocks = math.ceil(zf / 512)
    cut = L + blocks * C["cut"] if s_dim < 1 else 0.0
    pick_ids = sel(zf, surv) + (L + surv * C["g4"] if z < 1 else 0)     # ids of the bank bitmap (+ zone offset)
    pim = dims + cut + bank_fact + phases * (2 * C["gap"] + PHASE_MS) + pick_ids
    chain = None
    if p.get("orders_ops"):
        bo = min(bank_ms(sc[o][0], "orders", S.n["orders"], z) for o in p["orders_ops"])
        small = 0.0
        if p.get("cpred"):
            small += L + S.n["customer"] / BW + L + math.ceil(S.n["orders"] / 512) * C["cut"]
        if p.get("extra_gpu") == "part":
            small += L + S.n["part"] / BW
        chain = small + bo + cut + bank_fact + 2 * (2 * C["gap"] + PHASE_MS) + pick_ids
    return dict(gpu=gpu, pim=pim, chain=chain, z=z, s_dim=s_dim, s_fact=s_fact, surv=surv, gpu_scan=dims + scan,
                gpu_expand=dims + expand)


def main():
    con = sj.duck()
    Lay = json.load(open(os.path.join(sj.RES, "layout_sf10.json")))
    ctx = QD.Ctx(con, Lay)
    Q = QD.defs(ctx)
    sc = RE.scans(Q, ctx, Lay)
    S = Stats(con)
    C = cal()
    P = plans(ctx, Q, sc)
    out = dict(calibration=C)
    for q, p in P.items():
        ts = []
        for _ in range(200):
            t0 = time.perf_counter()
            e = estimate(p, S, C)
            ts.append((time.perf_counter() - t0) * 1e3)
        cand = {k: e[k] for k in ("gpu", "pim", "chain") if e[k] is not None}
        pick = min(cand, key=cand.get)
        out[q] = dict(est={k: round(v, 4) for k, v in cand.items()}, z=round(e["z"], 4), s_dim=round(e["s_dim"], 5),
                      s_fact=round(e.get("s_fact", 1.0), 5), surv_est=int(e.get("surv", 0)),
                      pick=pick, cost_ms=round(statistics.median(ts), 4))
        print(q, out[q], flush=True)
    json.dump(out, open(os.path.join(HERE, "results", "gate_r2.json"), "w"), indent=1)


if __name__ == "__main__":
    main()
