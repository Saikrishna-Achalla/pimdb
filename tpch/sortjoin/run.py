#!/usr/bin/env python3
"""Per query: dimension sets -> windows -> functional bank model (bit-exact against DuckDB) -> Ramulator scans on 24
channels (slowest channel) for the command variants -> bitmaps for the GPU side -> results/sj_q<q>.json.

    run.py <q ...> [--variants v1,v2,...] [--no-sim] [--no-chain]
q in 2 3 4 4b 5 7 7f 7s 8 10 17 19 20 21 (7f: Q7 with the first, row-unaware op order). Variant names: see VARIANTS.
"""
import argparse, json, os, sys, time
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sj  # noqa: E402
import queries as QD  # noqa: E402

# command variants (hill-climb log in NOTES.md). 'hw' marks a hardware change.
VARIANTS = {
    "base":       dict(wmode="inter"),                                    # notes/26 as written: 3 commands per word
    "batch":      dict(wmode="batch"),
    "batch_cs":   dict(wmode="batch", cfg_skip=True),
    "batch_ones": dict(wmode="batch", cfg_skip=True, ones=True),
    "inter_cs":   dict(wmode="inter", cfg_skip=True),
    "spread":     dict(wmode="spread", cfg_skip=True, ones=True),
    "spread_lc":  dict(wmode="spread", cfg_skip=True, ones=True, lowcopy=True),
    "direct_lc":  dict(wmode="direct_mix", cfg_skip=True, ones=True, lowcopy=True, hw="direct V load flag"),
    "direct":     dict(wmode="direct", cfg_skip=True, hw="direct V load flag"),
    "direct_mix": dict(wmode="direct_mix", cfg_skip=True, ones=True, hw="direct V load flag"),
    "lanes8raw":  dict(wmode="spread", cfg_skip=True, ones=True, lanes=8, nwin=32,
                       hw="8-lane set-select on the raw 32-bit l_orderkey, records dealt in runs of 8 (timing only)"),
    "lanes8":     dict(wmode="spread", cfg_skip=True, ones=True, lanes=8, hw="8-lane set-select on 32-bit rank"),
}
DEFAULT_VARIANTS = ["base", "batch_cs", "batch_ones", "spread", "spread_lc", "direct", "direct_mix", "direct_lc", "lanes8"]
GPU_RATE = 553e9                      # B/s, measured full-column compare rate (notes/26 section 3) -> [est]
LAUNCH_MS = 0.005                     # [est] per small kernel (notes/26: 4-25 us each, launch bound)
HANDOFF_MS = 0.0104                   # [meas] one hand-off pair (notes/26 section 3)
L2_TURN_MS = 0.0005                   # [est] PRD bits of one scan reach the window unit through L2


def load(table, cols):
    z = np.load(os.path.join(sj.CACHE, {"lineitem": "li", "partsupp": "ps", "orders": "orders",
                                        "customer": "cust"}[table] + ".npz"))
    return {c: z[c] for c in cols}


def pad(a, n_pad, fill=0):
    out = np.full(n_pad, fill, dtype=np.int64 if fill == -1 else a.dtype)
    out[:len(a)] = a
    return out


def cols_of(ops):
    c = set()
    for o in ops:
        if o["k"] == "PCMP":
            c.add(o["col"])
        elif o["k"] == "PCC":
            c |= {o["x"], o["v"]}
    return c


def functional(ops, cols, wins, low, n_pad):
    return sj.run_plan(ops, {k: pad(v, n_pad) for k, v in cols.items()}, wins, pad(low, n_pad))


def sim_all(q, ops, table, n, variants, jobs):
    out = {}
    for v in variants:
        t0 = time.time()
        r = sj.sim_scan(ops, table, n, VARIANTS[v], jobs=jobs)
        r.pop("channels")
        r["pim_ms"] = sj.pim_ms(r["scan_ms"])
        r["hw"] = VARIANTS[v].get("hw", "")
        out[v] = r
        print(f"  Q{q} {v:11s} scan {r['scan_ms']:.4f} ms  {r['tck_per_step']:.1f} tCK/step  "
              f"{r['cmds_per_step']} cmds/step {r['per_step']}  ({time.time() - t0:.0f} s)", flush=True)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("q", nargs="+")
    ap.add_argument("--variants", default=",".join(DEFAULT_VARIANTS))
    ap.add_argument("--no-sim", action="store_true")
    ap.add_argument("--no-chain", action="store_true")
    ap.add_argument("--jobs", type=int, default=24)
    ap.add_argument("--chain-variant", default="spread_lc")
    a = ap.parse_args()
    variants = [v for v in a.variants.split(",") if v]
    con = sj.duck()
    layout = json.load(open(os.path.join(sj.RES, "layout_sf10.json")))
    ctx = QD.Ctx(con, layout)
    Q = QD.defs(ctx)
    okeys = np.load(os.path.join(sj.CACHE, "orders.npz"))["orderkey"].astype(np.int64)

    for qs in a.q:
        q = int(qs) if qs.isdigit() else qs
        D = Q[q]
        t0 = time.time()
        table = D["table"]
        n = layout["n"][table]
        steps, G = sj.steps_per_channel(n)
        n_pad = G * sj.GROUP
        res = dict(q=str(q), table=table, n=n, note=D.get("note", ""), steps_max=max(steps), groups=G)
        ops = D["ops"]

        # ---- dimension sets and windows
        if table == "lineitem":
            rank = load("lineitem", ["orank"])["orank"]
            lowname = "olow"
            sets = D["sets"](okeys)
            M_dim = len(okeys)
        else:
            rank = load("partsupp", ["prank"])["prank"]
            lowname = "plow"
            pk = con.execute(f"select p_partkey from part where {D['part_where']}").fetchnumpy()["p_partkey"]
            S = np.zeros(2000000, bool)
            S[pk.astype(np.int64) - 1] = True
            sets = {[o["win"] for o in ops if o["k"] == "PSEL"][0]: S}
            M_dim = 2000000
        rank_pad = pad(rank.astype(np.int64), n_pad, -1)
        wins, nwin = {}, 0
        for name, S in sets.items():
            base, W = sj.windows(rank_pad, S)
            wins[name] = W
            nwin += len(base)
            np.save(os.path.join(sj.CACHE, f"win_q{q}_{name}.npy"), sj.window_words(W))
            np.save(os.path.join(sj.CACHE, f"base_{table}.npy"), base)
            res.setdefault("sets", {})[name] = dict(members=int(S.sum()), of=int(M_dim),
                                                    fraction=float(S.sum() / M_dim))
        res["windows"] = nwin
        res["window_bytes"] = nwin * 32
        res["windows_all_zero"] = int(sum((~W.any(axis=1)).sum() for W in wins.values()))

        # ---- functional model vs DuckDB
        if ops:
            low = load(table, [lowname])[lowname]
            cols = load(table, sorted(cols_of(ops)))
            M = functional(ops, cols, wins, low, n_pad)
            if table == "lineitem":
                kk = load("lineitem", ["orderkey", "linenumber"])
                key = kk["orderkey"].astype(np.int64) * 8 + kk["linenumber"]
            else:
                kk = load("partsupp", ["partkey", "suppkey"])
                sup = np.load(os.path.join(sj.CACHE, "supp.npz"))
                key = kk["partkey"].astype(np.int64) * 1048576 + sup["old"][kk["suppkey"]]
            ours = np.sort(key[M[:n]])
            r = con.execute(D["ref"]).fetchnumpy()
            ref = np.sort(next(iter(r.values())).astype(np.int64))
            exact = bool(len(ours) == len(ref) and np.array_equal(ours, ref))
            # rewritten plans of the variants must give the same bits
            for v in variants:
                Mv = functional(sj.prepare(ops, VARIANTS[v], sj.tiles_for(table, VARIANTS[v])[0]), cols, wins, low,
                                n_pad)
                assert np.array_equal(Mv[:n], M[:n]), f"variant {v} changes the result"
            res.update(survivors=int(M[:n].sum()), fraction=float(M[:n].sum() / n), ref_rows=int(len(ref)),
                       exact=exact)
            gg, bb, kk2 = sj.bank_index(n_pad)
            sj.bitmap_files(q, "li" if table == "lineitem" else "ps", M, gg, bb, kk2, n)
            print(f"Q{q}: survivors {int(M[:n].sum())} ({M[:n].sum() / n:.4%}), ref {len(ref)}, exact {exact}, "
                  f"windows {nwin}  ({time.time() - t0:.0f} s)", flush=True)
            assert exact, f"Q{q} bank bitmap differs from DuckDB"
        else:
            res.update(survivors=n, fraction=1.0, exact=True, ref_rows=n)
        if "exact" in D:
            res["final_rows_after_gpu_checks"] = int(con.execute(D["exact"]).fetchone()[0])
        if "denorm_ref" in D:
            dn = int(con.execute(D["denorm_ref"]).fetchone()[0])
            res["denorm_survivors"] = dn
            res["denorm_fraction"] = dn / n

        # ---- simulation
        if not a.no_sim and ops:
            res["sim"] = sim_all(q, ops, table, n, variants, a.jobs)
            res["sim_nojoin"] = None
            nj = [o for o in ops if o["k"] != "PSEL"]
            if nj and len(nj) < len(ops) and all(o["k"] != "PMC" for o in ops):
                nj[0] = dict(nj[0], mop="SET")
                r = sj.sim_scan(nj, table, n, VARIANTS["spread"], jobs=a.jobs)
                r.pop("channels")
                res["sim_nojoin"] = r
                print(f"  Q{q} without the join word: {r['scan_ms']:.4f} ms {r['tck_per_step']:.1f} tCK/step")
            if D.get("denorm"):
                r = sj.sim_scan(D["denorm"], "lineitem_dn", n, VARIANTS["spread"], jobs=a.jobs)
                r.pop("channels")
                res["sim_denorm"] = r
                print(f"  Q{q} denormalized plan (timing only): {r['scan_ms']:.4f} ms {r['tck_per_step']:.1f} tCK/step")

        # ---- chain: dimension scans in the bank produce S
        ch = D.get("chain")
        if ch and not a.no_chain:
            res["chain"] = chain(q, D, ch, sets, con, okeys, layout, a, variants)
        p = os.path.join(sj.RES, f"sj_q{q}.json")
        if os.path.exists(p):                         # keep results of variants / chains not run this time
            old = json.load(open(p))
            if "sim" in res:
                for k, v in old.get("sim", {}).items():
                    res["sim"].setdefault(k, v)
            for k in ("sim", "chain", "sim_nojoin", "sim_denorm"):
                if k not in res and k in old:
                    res[k] = old[k]
        json.dump(res, open(p, "w"), indent=1, default=str)


def chain(q, D, ch, sets, con, okeys, layout, a, variants):
    out = dict(layout=ch["layout"])
    no = len(okeys)
    steps, G = sj.steps_per_channel(no)
    n_pad_o = G * sj.GROUP
    oc = np.load(os.path.join(sj.CACHE, "orders.npz"))
    if ch["layout"] == "dbgen":
        plans = ch["orders2"] if "orders2" in ch else [ch["orders"]]
        names = ch["out"] if isinstance(ch["out"], list) else [ch["out"]]
        ok = True
        for p, nm in zip(plans, names):
            Mo = functional(p, {c: oc[c] for c in cols_of(p)}, {}, oc["clow"], n_pad_o)
            ok &= bool(np.array_equal(Mo[:no], sets[nm]))
        out["orders_scan_exact"] = ok
        assert ok, "orders scan bitmap differs from the GPU-side set"
        ops = plans[0] if len(plans) == 1 else plans[0] + [dict(k="PRD")] + plans[1]
        if not a.no_sim:
            r = sj.sim_scan(ops, "orders", no, VARIANTS[a.chain_variant], jobs=a.jobs)
            r.pop("channels")
            out["orders_scan"] = r
            print(f"  Q{q} chain: orders scan {r['scan_ms']:.4f} ms {r['tck_per_step']:.1f} tCK/step", flush=True)
        print(f"  Q{q} chain: orders scan bitmap == S: {ok}")
        return out
    # tree layout: customer scan -> orders scan (customer windows) -> lineitem scan (order windows)
    tr = np.load(os.path.join(sj.CACHE, "tree.npz"))
    cu = np.load(os.path.join(sj.CACHE, "cust.npz"))
    nc = len(cu["old"])
    _, Gc = sj.steps_per_channel(nc)
    Mc = functional(ch["cust"], {c: cu[c] for c in cols_of(ch["cust"])}, {}, cu["nation"].astype(np.uint8),
                    Gc * sj.GROUP)[:nc]
    oo = tr["orders_order"]
    ocr = tr["o_custrank"].astype(np.int64)
    base, Wc = sj.windows(pad(ocr, n_pad_o, -1), Mc)
    Mo = functional(ch["orders"], {c: oc[c][oo] for c in cols_of(ch["orders"])}, {"SC": Wc}, (ocr & 255).astype(np.uint8),
                    n_pad_o)[:no]
    So_tree = sets[ch["out"]][oo]
    ok_o = bool(np.array_equal(Mo, So_tree))
    # lineitem in tree order, windows from the orders scan's bitmap
    li = np.load(os.path.join(sj.CACHE, "li.npz"))
    lo = tr["li_order"]
    n = len(lo)
    _, Gl = sj.steps_per_channel(n)
    n_pad = Gl * sj.GROUP
    trank = tr["li_trank"].astype(np.int64)
    _, Wl = sj.windows(pad(trank, n_pad, -1), Mo)
    cols = {c: li[c][lo] for c in cols_of(D["ops"])}
    wname = [o["win"] for o in D["ops"] if o["k"] == "PSEL"][0]
    Ml = functional(D["ops"], cols, {wname: Wl}, (trank & 255).astype(np.uint8), n_pad)[:n]
    key = (li["orderkey"][lo].astype(np.int64) * 8 + li["linenumber"][lo])[Ml]
    ref = np.sort(next(iter(con.execute(D["ref"]).fetchnumpy().values())).astype(np.int64))
    ok_l = bool(np.array_equal(np.sort(key), ref))
    out.update(customer_set=int(Mc.sum()), orders_scan_exact=ok_o, lineitem_exact=ok_l,
               orders_windows=int(len(base)), customer_steps=max(sj.steps_per_channel(nc)[0]))
    print(f"  Q{q} tree chain: customer {int(Mc.sum())}, orders bitmap exact {ok_o}, lineitem exact {ok_l}")
    assert ok_o and ok_l
    # step skipping is not used for Q3 (segment is not clustered); all-zero windows counted for the record
    out["orders_windows_all_zero"] = int((~Wc.any(axis=1)).sum())
    out["lineitem_windows_all_zero"] = int((~Wl.any(axis=1)).sum())
    if not a.no_sim:
        r = sj.sim_scan(ch["cust"], "customer", nc, VARIANTS[a.chain_variant], jobs=a.jobs)
        r.pop("channels")
        out["customer_scan"] = r
        r2 = sj.sim_scan(ch["orders"], "orders", no, VARIANTS[a.chain_variant], jobs=a.jobs)
        r2.pop("channels")
        out["orders_scan"] = r2
        print(f"  Q{q} tree chain: customer scan {r['scan_ms']:.4f} ms, orders scan {r2['scan_ms']:.4f} ms "
              f"({r2['tck_per_step']:.1f} tCK/step)", flush=True)
    return out


if __name__ == "__main__":
    main()
