#!/usr/bin/env python3
"""Round-2 end-to-end SF10 table of the sorted-key join (no copied dimension columns), own GPU chains as the engine.

Sources
  [meas] GPU: results/gpu/r2_chains.csv (aggregate_r2.py: median of 3 runs x 25 reps, L2 scrubbed), tree layout
         (sj_bench unchanged + r2_bench) and dbgen layout (r2_bench); round 1: ../results/gpu/summary_sf10.csv and
         ../results/composed_sj.csv (dbgen)
  [sim]  bank: results/es_*.json (run_es.py, early row switch k = 14, 24 channels, slowest), results/skip_tree.json
         (zone-skipped scans on the tree layout)
  gate:  results/gate_r2.json (gate_r2.py; its run time is charged)
Every bank phase = scan + 27 tCK last read + 2 x 150 ns mode switches (sj.pim_ms) + 2 hand-offs (GAP each).
    compose_r2.py -> results/composed_r2.csv, results/hillclimb_r2.csv, plots/*.png
"""
import csv, json, math, os, sys

H = os.path.dirname(os.path.abspath(__file__))
SJD = os.path.dirname(H)
sys.path.insert(0, SJD)
import sj  # noqa: E402

RES = os.path.join(H, "results")
GAP = 0.0061                                          # [meas] one hand-off (max of the measured values; round 1 too)
G = {}
for r in csv.DictReader(open(os.path.join(RES, "gpu", "r2_chains.csv"))):
    G[(r["layout"], r["query"], r["variant"])] = float(r["total_ms"])
ES = {}
for f in os.listdir(RES):
    if f.startswith("es_q") and f.endswith(".json"):
        d = json.load(open(os.path.join(RES, f)))
        ES[d["scan"]] = d
SK = json.load(open(os.path.join(RES, "skip_tree.json")))
GATE = json.load(open(os.path.join(RES, "gate_r2.json")))
R1 = {r["query"]: r for r in csv.DictReader(open(os.path.join(SJD, "results", "composed_sj.csv")))}
R1G = {r["query"]: r for r in csv.DictReader(open(os.path.join(SJD, "results", "gpu", "summary_sf10.csv")))}
f = lambda x: float(x) if x not in ("", None) else None


def phase(scan_ms, gaps=2):
    return sj.pim_ms(scan_ms) + gaps * GAP


def es(scan, v="spread_lc", when="after"):
    d = ES[scan]
    v = v if v in d else "spread_lc"
    return d[v][when]["scan_ms"]


def g(q, v, lay="tree"):
    return G[(lay, q, v)]


def base_tree(q):
    """Best GPU-only plan on the tree layout: every measured GPU-only chain of the query (base_*, the GPU-built
    pipelines, which are GPU-only plans too, and the zone-skipping plans)."""
    alias = {"Q7": ["Q7", "Q7s"], "Q20": ["Q20", "Q20L"], "Q4": ["Q4", "Q4b"]}.get(q, [q])
    c = {f"{a}:{v}": t for (lay, a, v), t in G.items() if lay == "tree" and a in alias and
         (v.startswith("base_") or v.startswith("gpubm"))}
    k = min(c, key=c.get)
    return c[k], k


def zskip(q, v="spread_lc"):
    return SK[q][f"li_{v}"]["scan_ms"]


def landing(q):
    """zone paths: zero the bank-bitmap landing rows of skipped steps (the two memsets of r2_bench zero_outside,
    measured in the zone dims) [meas]"""
    return 0.0064


# ---------------------------------------------------------------- final configuration (tree layout)
def final_paths(q, dv=False):
    """-> dict(pim=(ms, label), chain=(ms, label) or None, gpubm=ms)"""
    V = "direct_lc" if dv else "spread_lc"
    P, C, GB = {}, {}, {}
    if q == "Q3":
        P["pim"] = g(q, "pim_dim") + g(q, "pim_win") + phase(es("q3_li", V)) + g(q, "pim_rem")
        C["chain"] = g(q, "chain_c3") + phase(es("q3_tree_orders")) + g(q, "chain_cut") + phase(es("q3_li", V)) + \
            g(q, "pim_rem")
        GB = g(q, "gpubm")
    elif q in ("Q4", "Q10"):
        P["pim"] = g(q, "pim_dim") + g(q, "pim_win") + phase(es(f"{q.lower()}_li", V)) + g(q, "pim_rem")
        C["chain"] = phase(es(f"{q.lower()}_orders")) + g(q, "chain_cut") + phase(es(f"{q.lower()}_li", V)) + \
            g(q, "pim_rem")
        GB = g(q, "gpubm")
    elif q in ("Q5", "Q8"):
        k = q[1:]
        P["pim"] = g(q, "pim_dimz") + g(q, "pim_winz") + phase(zskip(k, V)) + g(q, "pim_remz") + landing(q)
        C["chain"] = phase(SK[k]["orders_zone"]["scan_ms"]) + (g(q, "chain_part") if q == "Q8" else 0) + \
            g(q, "chain_cutz") + phase(zskip(k, V)) + g(q, "pim_remz") + landing(q)
        GB = g(q, "gpubmz")
    elif q == "Q7":
        for k, Qn in (("7", "Q7"), ("7s", "Q7s")):
            P[f"pim_{k}"] = g(Qn, "pim_dimz") + g(Qn, "pim_winz") + phase(zskip(k, V)) + g(Qn, "pim_remz") + landing(q)
            C[f"chain_{k}"] = phase(SK[k]["orders_zone"]["scan_ms"]) + g(Qn, "chain_cutz") + phase(zskip(k, V)) + \
                g(Qn, "pim_remz") + landing(q)
        GB = min(g("Q7", "gpubmz"), g("Q7s", "gpubmz"))
    elif q == "Q21":
        P["pim_late"] = g(q, "pim_dim") + g(q, "pim_win") + phase(es("q21b_li", V)) + g(q, "pim_rem_late")
        P["pim"] = g(q, "pim_dim") + g(q, "pim_win") + phase(es("q21_li", V)) + g(q, "pim_rem")
        C["chain_late"] = phase(es("q21_orders")) + g(q, "chain_cut") + phase(es("q21b_li", V)) + g(q, "pim_rem_late")
        C["chain"] = phase(es("q21_orders")) + g(q, "chain_cut") + phase(es("q21_li", V)) + g(q, "pim_rem")
        GB = g(q, "gpubm")
    elif q == "Q2":
        P["pim"] = g(q, "pim_dim") + g(q, "pim_win") + phase(es("q2_ps", V)) + g(q, "pim_rem")
        GB = g(q, "gpubm")
    elif q == "Q20":
        P["pim"] = g(q, "pim_dim") + g(q, "pim_win") + phase(es("q20_ps", V)) + g(q, "pim_rem")
        P["pim_L"] = g(q, "pim_dim") + g(q, "pim_win") + phase(es("q20_ps", V)) + phase(es("q20L_li")) + \
            g("Q20L", "pim_rem")
        GB = min(g(q, "gpubm"), g("Q20L", "gpubm"))
    elif q == "Q19":
        P["pim"] = phase(es("q19_li")) + g(q, "pim_rem")
        GB = g(q, "gpubm")
    pk = min(P, key=P.get) if P else None
    ck = min(C, key=C.get) if C else None
    return dict(pim=(P[pk], pk) if P else None, chain=(C[ck], ck) if C else None, gpubm=GB + 2 * GAP if P else None,
                all={**P, **C})


QS = ["Q3", "Q4", "Q5", "Q7", "Q10", "Q21", "Q2", "Q20", "Q8", "Q17", "Q19"]
SETS = [("lineitem join (Q3 Q4 Q5 Q7 Q10 Q21)", ["Q3", "Q4", "Q5", "Q7", "Q10", "Q21"]),
        ("partsupp (Q2 Q20)", ["Q2", "Q20"]), ("part on GPU (Q8 Q17 Q19)", ["Q8", "Q17", "Q19"]), ("all 11", QS)]
gm = lambda l: math.exp(sum(map(math.log, l)) / len(l))


def table():
    out = []
    for q in QS:
        base, bk = base_tree(q)
        if q == "Q17":
            out.append(dict(query=q, base_ms=base, base_plan=bk, pim_ms="", chain_ms="", gated_ms=base + GATE["Q17"]["cost_ms"],
                            gate_pick="gpu", sp_pim=1.0, sp_chain=1.0, sp_side=1.0, sp_dv=1.0, sp_gated=round(base / (base + GATE["Q17"]["cost_ms"]), 3),
                            sp_oracle=1.0, gpubm_ms="", sp_gpubm=1.0, bank_share=1.0, note="no bank step"))
            continue
        F = final_paths(q)
        D = final_paths(q, dv=True)
        pim, pk = F["pim"]
        ch, ck = F["chain"] if F["chain"] else (None, None)
        side = min(pim, ch) if ch else pim
        dv = min(D["pim"][0], D["chain"][0]) if D["chain"] else D["pim"][0]
        gq = GATE[q.replace("Q7s", "Q7")]
        pick = gq["pick"]
        picked = {"gpu": base, "pim": pim, "chain": ch if ch else pim}[pick]
        gated = picked + gq["cost_ms"]
        gpick_dv = {"gpu": base, "pim": D["pim"][0], "chain": D["chain"][0] if D["chain"] else D["pim"][0]}[pick]
        out.append(dict(query=q, base_ms=round(base, 4), base_plan=bk, pim_ms=round(pim, 4), pim_variant=pk,
                        chain_ms=round(ch, 4) if ch else "", chain_variant=ck or "",
                        dv_best_ms=round(dv, 4), gated_ms=round(gated, 4), gate_pick=pick,
                        gate_est=json.dumps(gq["est"]), gate_cost_ms=gq["cost_ms"],
                        sp_pim=round(base / pim, 3), sp_chain=round(base / ch, 3) if ch else "",
                        sp_side=round(base / side, 3), sp_dv=round(base / dv, 3),
                        sp_gated=round(base / gated, 3), sp_gated_dv=round(base / (gpick_dv + gq["cost_ms"]), 3),
                        sp_oracle=round(base / min(base, side), 3),
                        gpubm_ms=round(F["gpubm"], 4), sp_gpubm=round(base / F["gpubm"], 3),
                        bank_share=round(F["gpubm"] / side, 3),
                        variants=json.dumps({k: round(v, 4) for k, v in F["all"].items()})))
    return out


# ---------------------------------------------------------------- hill-climb log
def r1(q, k):
    return f(R1[q][k])


def hillclimb(final):
    """Per step: per query (baseline ms, PIM-side ms) -> speedups and geomeans."""
    steps = []
    J = ["Q3", "Q4", "Q5", "Q7", "Q10", "Q21", "Q2", "Q20", "Q8", "Q19"]
    # H0: round 1 as reported (dbgen, Q7 exact)
    s0 = {q: (r1(q, "base_ms"), r1(q, "pim_ms")) for q in J}
    steps.append(("H0", "round 1 as reported (dbgen layout, no early switch, Q7 exact pairs)", s0))
    # H0b: Q7 superset (round-1 numbers)
    s = dict(s0)
    s["Q7"] = (r1("Q7s", "base_ms"), r1("Q7s", "pim_ms"))
    steps.append(("H0b", "Q7: one-pass superset (FRANCE..GERMANY) instead of exact pairs (round-1 numbers)", s))
    # H1: early row switch on every bank scan (dbgen)
    scan = {"Q3": "q3_li", "Q4": "q4_li", "Q5": "q5_li", "Q7": "q7s_li", "Q10": "q10_li", "Q21": "q21_li", "Q2": "q2_ps",
            "Q20": "q20_ps", "Q8": "q8_li", "Q19": "q19_li"}
    s1 = {q: (b, p - (es(scan[q], when="before") - es(scan[q]))) for q, (b, p) in s.items()}
    steps.append(("H1", "early row switch (PREA, 14 PRD, ACTAB, 2 PRD) on every bank scan", s1))
    # H2: chained orders scan, GPU parts measured (dbgen): best of PIM / chain per query (oracle choice; gate later)
    s2 = dict(s1)
    for q in ("Q4", "Q5", "Q7", "Q8", "Q10", "Q21"):
        qq = "Q7s" if q == "Q7" else q
        oname = "q7s_orders" if q == "Q7" else f"{q.lower()}_orders"
        rem = f(R1G[qq]["pim_rem_ms"])
        extra = 0.0
        if q == "Q8":
            extra = 0.0063                                 # part bitmap stays on the GPU [meas, tree run]
        ch = phase(es(oname)) + g(qq, "chain_cut", "dbgen") + extra + phase(es(scan[q])) + rem
        s2[q] = (s1[q][0], min(s1[q][1], ch))
    steps.append(("H2", "chained orders scan in the bank, GPU parts measured (dbgen); best of PIM / chain", s2))
    # H3: tree layout, both sides re-measured, no zone skipping; Q3 customer -> orders -> lineitem chain
    s3 = {}
    for q in J:
        alias = {"Q7": ["Q7", "Q7s"], "Q20": ["Q20"]}.get(q, [q])
        c = [t for (lay, a, v), t in G.items() if lay == "tree" and a in alias and
             (v.startswith("base_") or v == "gpubm") and not v.endswith("z")]
        b = min(c)
        if q == "Q3":
            p = min(g(q, "pim_dim") + g(q, "pim_win") + phase(es("q3_li")) + g(q, "pim_rem"),
                    g(q, "chain_c3") + phase(es("q3_tree_orders")) + g(q, "chain_cut") + phase(es("q3_li")) +
                    g(q, "pim_rem"))
        elif q in ("Q4", "Q10", "Q21", "Q5", "Q8", "Q7"):
            qq = "Q7s" if q == "Q7" else q
            ln = scan[q]
            on = "q7s_orders" if q == "Q7" else f"{q.lower()}_orders"
            pim = g(qq, "pim_dim") + g(qq, "pim_win") + phase(es(ln)) + g(qq, "pim_rem")
            ch = phase(es(on)) + g(qq, "chain_cut") + (0.0063 if q == "Q8" else 0) + phase(es(ln)) + g(qq, "pim_rem")
            p = min(pim, ch)
        elif q in ("Q2", "Q20"):
            p = g(q, "pim_dim") + g(q, "pim_win") + phase(es(scan[q])) + g(q, "pim_rem")
        else:
            p = phase(es("q19_li")) + g(q, "pim_rem")
        s3[q] = (b, p)
    steps.append(("H3", "tree layout (orders by customer, lineitem by order) for both sides; Q3 customer -> orders -> "
                  "lineitem chain", s3))
    # H4: zone skipping on both sides (Q5, Q7, Q8)
    s4 = dict(s3)
    for q in ("Q5", "Q7", "Q8"):
        F = final_paths(q)
        P = {k: v for k, v in F["all"].items()}
        s4[q] = (base_tree(q)[0], min(P.values()))
    steps.append(("H4", "zone skipping from per-block min / max of o_custkey, both sides (Q5, Q7, Q8)", s4))
    # H5: Q21 two-bitmap scan
    s5 = dict(s4)
    F = final_paths("Q21")
    s5["Q21"] = (s4["Q21"][0], min(F["all"]["pim_late"], F["all"]["chain_late"]))
    steps.append(("H5", "Q21: second bitmap from the same scan (late lines of status-F orders) replaces two date "
                  "gathers in the remainder", s5))
    # H6: Q20 second lineitem scan
    s6 = dict(s5)
    F = final_paths("Q20")
    s6["Q20"] = (base_tree("Q20")[0], min(F["all"].values()))
    steps.append(("H6", "Q20: a second bank scan on lineitem (shipdate in 1994 AND supplier in CANADA)", s6))
    # H7: gate (charged), picks by the cost model
    s7 = {}
    for r in final:
        if r["query"] in J:
            s7[r["query"]] = (r["base_ms"], r["gated_ms"])
    steps.append(("H7", "offload gate (cost model on table statistics; its run time charged)", s7))
    rows = []
    for name, what, st in steps:
        sp = {q: b / p for q, (b, p) in st.items()}
        jn = gm([sp[q] for q in ("Q3", "Q4", "Q5", "Q7", "Q10", "Q21")])
        al = gm([sp[q] for q in J] + [1.0])                 # + Q17 at 1.00
        rows.append(dict(step=name, change=what, geomean_join=round(jn, 3), geomean_all11=round(al, 3),
                         **{f"{q}_base": round(st[q][0], 4) for q in J}, **{f"{q}_pim": round(st[q][1], 4) for q in J},
                         **{f"{q}_x": round(sp[q], 3) for q in J}))
    return rows


def plots(out, hc):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    os.makedirs(os.path.join(H, "plots"), exist_ok=True)
    # hill-climb geomeans
    fig, ax = plt.subplots(figsize=(8, 3.4))
    x = range(len(hc))
    ax.plot(x, [r["geomean_join"] for r in hc], "o-", color="#2a6fb0", label="lineitem join queries (6)")
    ax.plot(x, [r["geomean_all11"] for r in hc], "s-", color="#c0662b", label="all 11")
    ax.set_xticks(list(x))
    ax.set_xticklabels([r["step"] for r in hc])
    ax.axhline(1, color="#888", lw=0.8)
    ax.set_ylabel("geomean speedup over\nbest GPU-only plan")
    ax.set_title("Round-2 hill climb (each step keeps the earlier ones)", fontsize=10)
    ax.legend(frameon=False, fontsize=8)
    ax.grid(axis="y", alpha=0.3)
    fig.tight_layout()
    fig.savefig(os.path.join(H, "plots", "fig_hillclimb_r2.png"), dpi=150)
    # per-query final times
    fig, ax = plt.subplots(figsize=(9, 3.6))
    qs = [r["query"] for r in out]
    w = 0.27
    xs = range(len(qs))
    ax.bar([i - w for i in xs], [r["base_ms"] for r in out], w, color="#9a9a9a", label="best GPU-only plan [meas]")
    ax.bar(list(xs), [float(r["pim_ms"]) if r["pim_ms"] != "" else r["base_ms"] for r in out], w, color="#2a6fb0",
           label="PIM, one bank phase [meas + sim]")
    ax.bar([i + w for i in xs], [float(r["chain_ms"]) if r["chain_ms"] != "" else float("nan") for r in out], w,
           color="#3c9a5f", label="chained scans [meas + sim]")
    for i, r in enumerate(out):
        ax.text(i, max(r["base_ms"], 0) + 0.03, f"{r['sp_gated']:.2f}x", ha="center", fontsize=7)
    ax.set_xticks(list(xs))
    ax.set_xticklabels(qs)
    ax.set_ylabel("ms, SF10")
    ax.set_title("End to end, tree layout, early switch; label = speedup with the gate's pick", fontsize=10)
    ax.legend(frameon=False, fontsize=8)
    fig.tight_layout()
    fig.savefig(os.path.join(H, "plots", "fig_final_r2.png"), dpi=150)


def main():
    out = table()
    keys = []
    for r in out:
        for k in r:
            if k not in keys:
                keys.append(k)
    with open(os.path.join(RES, "composed_r2.csv"), "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=keys)
        w.writeheader()
        w.writerows(out)
    for r in out:
        print({k: r.get(k) for k in ("query", "base_ms", "base_plan", "pim_ms", "pim_variant", "chain_ms", "chain_variant",
                                     "gate_pick", "gated_ms", "sp_pim", "sp_chain", "sp_dv", "sp_gated", "sp_oracle",
                                     "sp_gpubm", "bank_share")})
    gms = []
    for name, qs in SETS:
        R = [r for r in out if r["query"] in qs]
        row = dict(set=name)
        for k in ("sp_pim", "sp_side", "sp_dv", "sp_gated", "sp_gated_dv", "sp_oracle", "sp_gpubm", "bank_share"):
            row[k] = round(gm([float(r[k]) if r.get(k) not in ("", None) else float(r["sp_side"]) for r in R]), 3)
        gms.append(row)
        print(row)
    with open(os.path.join(RES, "geomeans_r2.csv"), "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(gms[0]))
        w.writeheader()
        w.writerows(gms)
    hc = hillclimb(out)
    with open(os.path.join(RES, "hillclimb_r2.csv"), "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(hc[0]))
        w.writeheader()
        w.writerows(hc)
    for r in hc:
        print(r["step"], r["geomean_join"], r["geomean_all11"], {q: r[f"{q}_x"] for q in ("Q3", "Q4", "Q5", "Q7", "Q10",
                                                                                         "Q21", "Q2", "Q20", "Q8", "Q19")})
    plots(out, hc)


if __name__ == "__main__":
    main()
