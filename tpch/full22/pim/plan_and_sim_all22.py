#!/usr/bin/env python3
"""Phase B: Unified PIM plans, DuckDB bit-exact bitmap verification, 24-channel pimdep_es (k=14)
bank simulation, and Verilator RTL replay for all 22 TPC-H SF10 queries (exact orig/q*.sql constants).

Writes:
  tpch/full22/cache/cust_extra.npz
  tpch/full22/cache/part_vocabs.json
  tpch/full22/cache/supp_extra.npz
  tpch/full22/cache/bitmaps/q<N>_<tag>.npy   (bool bitmaps in original parquet row order)
  tpch/full22/cache/pim_sim_all22.json
"""
import datetime
import json
import os
import subprocess
import sys
import time

import numpy as np

ROOT = "/home/sai/cs254_project"
SJD = os.path.join(ROOT, "tpch", "sortjoin")
F22 = os.path.join(ROOT, "tpch", "full22")
CACHE = os.path.join(F22, "cache")
BM_DIR = os.path.join(CACHE, "bitmaps")
RTL_DIR = os.path.join(CACHE, "rtl_vectors")
RUN_REPLAY = os.path.join(SJD, "rtl", "run_replay.sh")

sys.path.insert(0, ROOT)
sys.path.insert(0, SJD)

from common import pim_compiler as pc  # noqa: E402
import sj  # noqa: E402

GAP_MS = json.load(open(os.path.join(ROOT, "ssb", "pim", "results", "ssb_summary.json")))["gap_ms"]
PHASE_OH_MS = pc.READ_LAT * pc.TCK_NS * 1e-6 + pc.SWITCH_MS + 2 * GAP_MS

PART_SCHEMA = [
    ("p_size", 8, "int"),
    ("p_brand", 8, "char"),
    ("p_type", 8, "char"),
    ("p_container", 8, "char"),
    ("p_name", 32, "char"),
    ("p_retailprice", 32, "dec"),
]
CUST_SCHEMA = [
    ("nation", 8, "key"),
    ("clow", 8, "key"),
    ("acctbal", 32, "dec"),
    ("segment", 8, "char"),
    ("cntry", 8, "char"),
]


def d_days(s: str) -> int:
    return (datetime.date.fromisoformat(s) - datetime.date(1970, 1, 1)).days


def mask256(vals) -> np.ndarray:
    m = np.zeros(256, dtype=bool)
    for v in vals:
        m[int(v)] = True
    return m


def pad_to(a: np.ndarray, n_pad: int) -> np.ndarray:
    if len(a) >= n_pad:
        return a[:n_pad]
    return np.concatenate([a, np.zeros(n_pad - len(a), dtype=a.dtype)])


def build_extra_caches(con, cust, supp):
    os.makedirs(CACHE, exist_ok=True)
    os.makedirs(BM_DIR, exist_ok=True)

    # 1. customer extra (in renumbered c_custkey order matching cust.npz)
    ce_path = os.path.join(CACHE, "cust_extra.npz")
    if not os.path.exists(ce_path):
        print("Building cust_extra.npz ...", flush=True)
        c_df = con.execute("""
            select c_custkey,
                   cast(round(c_acctbal * 100) as int) as acctbal,
                   cast(substring(c_phone from 1 for 2) as int) as cntry
            from customer order by c_custkey
        """).fetchnumpy()
        # cust["old"] is old c_custkey in renumbered order; c_custkey is dense 1..NC
        assert np.array_equal(c_df["c_custkey"], np.arange(1, len(c_df["c_custkey"]) + 1))
        idx = cust["old"].astype(np.int64) - 1
        acctbal = c_df["acctbal"][idx].astype(np.int32)
        cntry = c_df["cntry"][idx].astype(np.uint8)
        # has_order in renumbered customer order
        has_ord_old = con.execute("select distinct o_custkey from orders").fetchnumpy()["o_custkey"].astype(np.int64)
        has_order = np.zeros(len(idx), dtype=bool)
        has_order[cust["new_of_old"][has_ord_old]] = True
        np.savez(ce_path, acctbal=acctbal, cntry=cntry, has_order=has_order)

    # 2. part vocabs (sorted unique strings matching part.npz codes)
    pv_path = os.path.join(CACHE, "part_vocabs.json")
    if not os.path.exists(pv_path):
        print("Building part_vocabs.json ...", flush=True)
        voc = {}
        for col in ("p_brand", "p_type", "p_container"):
            voc[col] = [r[0] for r in con.execute(f"select distinct {col} from part order by 1").fetchall()]
        # p_name has 2M unique strings; store only prefix bounds we need or check directly
        p_names = con.execute("select p_name from part order by p_partkey").fetchnumpy()["p_name"].astype(object)
        vocab_name, _ = np.unique(p_names, return_inverse=True)
        # Prefix range for 'antique%' (Q20)
        import bisect
        lo = bisect.bisect_left(vocab_name, "antique")
        l, r = lo, len(vocab_name)
        while l < r:
            mid = (l + r) // 2
            if vocab_name[mid].startswith("antique"):
                l = mid + 1
            else:
                r = mid
        voc["p_name_antique_range"] = [int(lo), int(l - 1)]
        # Q9 yellow bitmap (in p_partkey - 1 order)
        yellow = np.array(["yellow" in s for s in p_names], dtype=bool)
        np.save(os.path.join(CACHE, "part_q9_yellow.npy"), yellow)
        json.dump(voc, open(pv_path, "w"), indent=1)

    # 3. supplier extra (Q16 bad suppliers in renumbered order and raw s_suppkey-1 order)
    se_path = os.path.join(CACHE, "supp_extra.npz")
    if not os.path.exists(se_path):
        print("Building supp_extra.npz ...", flush=True)
        bad_keys = con.execute("""
            select s_suppkey from supplier where s_comment like '%Customer%Complaints%'
        """).fetchnumpy()["s_suppkey"].astype(np.int64)
        NS = len(supp["old"])
        bad_raw = np.zeros(NS, dtype=bool)
        bad_raw[bad_keys - 1] = True
        bad_renum = np.zeros(NS, dtype=bool)
        bad_renum[supp["new_of_old"][bad_keys]] = True
        np.savez(se_path, bad_raw=bad_raw, bad_renum=bad_renum)


def main():
    t0 = time.time()
    con = sj.duck()
    layout = json.load(open(os.path.join(sj.RES, "layout_sf10.json")))
    cust = np.load(os.path.join(sj.CACHE, "cust.npz"))
    supp = np.load(os.path.join(sj.CACHE, "supp.npz"))
    orders = np.load(os.path.join(sj.CACHE, "orders.npz"))
    li = np.load(os.path.join(sj.CACHE, "li.npz"))
    ps = np.load(os.path.join(sj.CACHE, "ps.npz"))
    part = np.load(os.path.join(sj.CACHE, "part.npz"))
    tree = np.load(os.path.join(sj.CACHE, "tree.npz"))

    build_extra_caches(con, cust, supp)
    ce = np.load(os.path.join(CACHE, "cust_extra.npz"))
    pvoc = json.load(open(os.path.join(CACHE, "part_vocabs.json")))
    yellow_part = np.load(os.path.join(CACHE, "part_q9_yellow.npy"))

    # Nation/Region lookup maps
    nat_id = {r[0]: int(r[1]) for r in con.execute("select n_name, n_nationkey from nation").fetchall()}
    reg_id = {r[0]: int(r[1]) for r in con.execute("select r_name, r_regionkey from region").fetchall()}

    def s_nat(name):
        return tuple(layout["supplier_ranges"]["nation"][str(nat_id[name])])

    def s_reg(name):
        return tuple(layout["supplier_ranges"]["region"][str(reg_id[name])])

    def c_nat(name):
        return tuple(layout["customer_ranges"]["nation"][str(nat_id[name])])

    def c_reg(name):
        return tuple(layout["customer_ranges"]["region"][str(reg_id[name])])

    # Table schemas & packed tiles
    TILES = {}
    NTILES = {}
    for tname in ("lineitem", "orders", "partsupp"):
        TILES[tname], NTILES[tname] = pc.pack_schema(sj.SCHEMA[tname])
    TILES["part"], NTILES["part"] = pc.pack_schema(PART_SCHEMA)
    TILES["customer"], NTILES["customer"] = pc.pack_schema(CUST_SCHEMA)

    N_LI = len(li["orderkey"])
    N_O = len(orders["orderkey"])
    N_PS = len(ps["partkey"])
    N_P = len(part["partkey"])
    N_C = len(cust["old"])

    # Precompute n_pad for each table
    NPAD = {}
    for tname, n in (("lineitem", N_LI), ("orders", N_O), ("partsupp", N_PS), ("part", N_P), ("customer", N_C)):
        _, G = sj.steps_per_channel(n)
        NPAD[tname] = G * pc.GROUP

    # Method B rank arrays (padded to n_pad) — check zero padding!
    li_orank_pad = pad_to(li["orank"].astype(np.int64), NPAD["lineitem"])
    ps_prank_pad = pad_to(ps["prank"].astype(np.int64), NPAD["partsupp"])
    # For customer: dense 0..N_C-1
    c_rank_pad = np.arange(NPAD["customer"], dtype=np.int64)
    c_rank_pad[N_C:] = N_C - 1
    c_clow_pad = (c_rank_pad & 255).astype(np.uint8)
    # Tree orders: sorted by (custkey, orderkey)
    oord = tree["orders_order"].astype(np.int64)
    o_tree_cust_pad = pad_to(orders["custkey"][oord].astype(np.int64), NPAD["orders"])
    o_tree_clow_pad = (o_tree_cust_pad & 255).astype(np.uint8)
    # Verify spans once
    for name, rpad in (("li_orank", li_orank_pad), ("ps_prank", ps_prank_pad), ("o_tree_cust", o_tree_cust_pad)):
        b = rpad.reshape(-1, 512)
        assert (b[:, -1] - b[:, 0] < 256).all(), f"span >= 256 for {name}"

    def eval_table(tname, ops, cols_dict, wins=None, low=None):
        n_pad = NPAD[tname]
        pcols = {k: pad_to(v, n_pad) for k, v in cols_dict.items()}
        plow = pad_to(low, n_pad) if low is not None else None
        M = pc.eval_ops(ops, pcols, n_pad, wins=wins, low=plow)
        n_real = {"lineitem": N_LI, "orders": N_O, "partsupp": N_PS, "part": N_P, "customer": N_C}[tname]
        return M[:n_real]

    def make_win(rank_pad, S_bool):
        _, w = pc.windows_checked(rank_pad, S_bool, block=512)
        return w

    def check_bm_duck(sql_idx_expr, n_real, bm, desc):
        idx = con.execute(sql_idx_expr).fetchnumpy()
        arr = next(iter(idx.values())).astype(np.int64)
        ref = np.zeros(n_real, dtype=bool)
        ref[arr] = True
        assert np.array_equal(bm, ref), f"MISMATCH {desc}: bm={bm.sum()} ref={ref.sum()} diff={(bm != ref).sum()}"

    # Helpers to get raw parquet row indices (0..n-1) in DuckDB for verification
    # Note: lineitem, orders, partsupp, part are in exact file order!
    # Customer in cust.npz is renumbered; raw parquet row index is cust["old"] - 1!
    c_raw_of_renum = cust["old"].astype(np.int64) - 1  # raw_idx = c_raw_of_renum[renum_idx]

    def cust_bm_to_raw(bm_renum):
        out = np.zeros(N_C, dtype=bool)
        out[c_raw_of_renum[bm_renum]] = True
        return out

    # Code maps
    codes = layout["codes"]
    mode_id = {v: i for i, v in enumerate(codes["mode"])}
    inst_id = {v: i for i, v in enumerate(codes["instruct"])}
    rf_id = {v: i for i, v in enumerate(codes["rf"])}
    st_id = {v: i for i, v in enumerate(codes["status"])}
    seg_id = {v: i for i, v in enumerate(codes["segment"])}
    pbrand_id = {v: i for i, v in enumerate(pvoc["p_brand"])}
    ptype_id = {v: i for i, v in enumerate(pvoc["p_type"])}

    results = {}

    def sim_and_record(qname, scans_spec, eligible=True, note=""):
        """scans_spec: list of dicts {phase, table, tag, ops, n, bm_raw, needs_win, win_source, rtl_tag}"""
        phase_scans = {}
        scan_details = []
        for sp in scans_spec:
            tname = sp["table"]
            ops = sp["ops"]
            n = sp["n"]
            sim = pc.sim_scan_es(ops, TILES[tname], NTILES[tname], n, early=True, k_es=14)
            ph = sp["phase"]
            phase_scans[ph] = phase_scans.get(ph, 0.0) + sim["scan_ms"]
            bm_raw = sp["bm_raw"]
            bm_path = os.path.join(BM_DIR, f"{qname}_{sp['tag']}.npy")
            np.save(bm_path, bm_raw.astype(bool))
            scan_details.append(dict(
                phase=ph,
                table=tname,
                tag=sp["tag"],
                n_rows=int(n),
                n_surv=int(bm_raw.sum()),
                sel=round(float(bm_raw.sum()) / n, 6),
                scan_ms=round(sim["scan_ms"], 5),
                cmds_per_step=sim["cmds_per_step"],
                rows_per_step=sim["rows_per_step"],
                tck_per_step=round(sim["tck_per_step"], 2),
                v_exclusive=sim["v_exclusive"],
                hoist_cfg=sim["hoist_cfg"],
                needs_win=bool(sp.get("needs_win", False)),
                win_source=sp.get("win_source", ""),
                bm_file=bm_path,
            ))
        n_phases = len(phase_scans)
        bank_scan_ms = sum(phase_scans.values())
        pim_phase_ms = bank_scan_ms + n_phases * PHASE_OH_MS if n_phases > 0 else 0.0
        results[qname] = dict(
            query=qname.upper(),
            eligible=eligible,
            n_phases=n_phases,
            bank_scan_ms=round(bank_scan_ms, 5),
            phase_oh_ms=round(n_phases * PHASE_OH_MS, 5),
            pim_phase_ms=round(pim_phase_ms, 5),
            scans=scan_details,
            note=note,
        )
        print(f"{qname.upper():4s} phases={n_phases} bank={bank_scan_ms:.4f} ms  pim_phase={pim_phase_ms:.4f} ms  "
              + " ".join(f"{s['tag']}={s['n_surv']:,}({s['sel']*100:.2f}%)" for s in scan_details), flush=True)

    # ---- Q1: lineitem l_shipdate <= '1995-08-19' (53.4% pass -> gate will evaluate)
    ops_q1 = [pc.PCMP("ship", 16, lo=None, hi=d_days("1995-08-19"), mop="SET")]
    bm_q1 = eval_table("lineitem", ops_q1, dict(ship=li["ship"]))
    check_bm_duck("select row_number() over () - 1 from lineitem qualify l_shipdate <= date '1995-08-19'",
                  N_LI, bm_q1, "Q1 lineitem")
    sim_and_record("q1", [dict(phase=1, table="lineitem", tag="lineitem", ops=ops_q1, n=N_LI, bm_raw=bm_q1)],
                   note="high selectivity (~53.4%); cost gate evaluates offload vs GPU")

    # ---- Q2: part (p_size=41 AND p_type LIKE '%NICKEL') -> partsupp (PSEL plow AND suppkey in EUROPE)
    op_q2_type = pc.lower_like("p_type", "%NICKEL", pvoc["p_type"], 8, 0, mop="AND")
    ops_q2_p = [pc.PCMP("p_size", 8, lo=41, hi=41, mop="SET", sgn=0), op_q2_type]
    bm_q2_p = eval_table("part", ops_q2_p, dict(p_size=part["p_size"], p_type=part["p_type"]))
    check_bm_duck("select p_partkey - 1 from part where p_size = 41 and p_type like '%NICKEL'", N_P, bm_q2_p, "Q2 part")
    w_q2 = make_win(ps_prank_pad, bm_q2_p)
    eu_s = s_reg("EUROPE")
    ops_q2_ps = [pc.PSEL("S2", mop="SET", lowcol="plow"), pc.PCMP("suppkey", 32, lo=eu_s[0], hi=eu_s[1], mop="AND")]
    bm_q2_ps = eval_table("partsupp", ops_q2_ps, dict(suppkey=ps["suppkey"]), wins=dict(S2=w_q2), low=ps["plow"])
    check_bm_duck("""
        with t as (select row_number() over () - 1 as r, ps_partkey, ps_suppkey from partsupp)
        select t.r from t join part p on t.ps_partkey = p.p_partkey
        join supplier s on t.ps_suppkey = s.s_suppkey
        join nation n on s.s_nationkey = n.n_nationkey
        join region r on n.n_regionkey = r.r_regionkey
        where p.p_size = 41 and p.p_type like '%NICKEL' and r.r_name = 'EUROPE'
    """, N_PS, bm_q2_ps, "Q2 partsupp")
    sim_and_record("q2", [
        dict(phase=1, table="part", tag="part", ops=ops_q2_p, n=N_P, bm_raw=bm_q2_p),
        dict(phase=2, table="partsupp", tag="partsupp", ops=ops_q2_ps, n=N_PS, bm_raw=bm_q2_ps,
             needs_win=True, win_source="part"),
    ])

    # ---- Q3: customer (HOUSEHOLD) -> orders (odate < 1995-03-25 + PSEL clow on tree) -> lineitem (ship > 1995-03-25 + PSEL olow)
    ops_q3_c = [pc.PCMP("segment", 8, lo=seg_id["HOUSEHOLD"], hi=seg_id["HOUSEHOLD"], mop="SET")]
    bm_q3_c_renum = eval_table("customer", ops_q3_c, dict(segment=cust["segment"]))
    bm_q3_c_raw = cust_bm_to_raw(bm_q3_c_renum)
    check_bm_duck("select c_custkey - 1 from customer where c_mktsegment = 'HOUSEHOLD'", N_C, bm_q3_c_raw, "Q3 cust")
    w_q3_c = make_win(o_tree_cust_pad, bm_q3_c_renum)
    ops_q3_o = [pc.PCMP("odate", 16, lo=None, hi=d_days("1995-03-25") - 1, mop="SET"),
                pc.PSEL("SC3", mop="AND", lowcol="clow")]
    bm_q3_o_tree = eval_table("orders", ops_q3_o, dict(odate=orders["odate"][oord]),
                              wins=dict(SC3=w_q3_c), low=o_tree_clow_pad[:N_O])
    bm_q3_o_raw = np.zeros(N_O, dtype=bool)
    bm_q3_o_raw[oord[bm_q3_o_tree]] = True
    check_bm_duck("""
        with t as (select row_number() over () - 1 as r, o_custkey, o_orderdate from orders)
        select t.r from t join customer c on t.o_custkey = c.c_custkey
        where c.c_mktsegment = 'HOUSEHOLD' and t.o_orderdate < date '1995-03-25'
    """, N_O, bm_q3_o_raw, "Q3 orders")
    w_q3_o = make_win(li_orank_pad, bm_q3_o_raw)
    ops_q3_li = [pc.PCMP("ship", 16, lo=d_days("1995-03-25") + 1, hi=None, mop="SET"),
                 pc.PSEL("SO3", mop="AND", lowcol="olow")]
    bm_q3_li = eval_table("lineitem", ops_q3_li, dict(ship=li["ship"]), wins=dict(SO3=w_q3_o), low=li["olow"])
    check_bm_duck("""
        with t as (select row_number() over () - 1 as r, l_orderkey, l_shipdate from lineitem)
        select t.r from t join orders o on t.l_orderkey = o.o_orderkey
        join customer c on o.o_custkey = c.c_custkey
        where c.c_mktsegment = 'HOUSEHOLD' and o.o_orderdate < date '1995-03-25' and t.l_shipdate > date '1995-03-25'
    """, N_LI, bm_q3_li, "Q3 lineitem")
    sim_and_record("q3", [
        dict(phase=1, table="customer", tag="customer", ops=ops_q3_c, n=N_C, bm_raw=bm_q3_c_raw),
        dict(phase=2, table="orders", tag="orders", ops=ops_q3_o, n=N_O, bm_raw=bm_q3_o_raw,
             needs_win=True, win_source="customer"),
        dict(phase=3, table="lineitem", tag="lineitem", ops=ops_q3_li, n=N_LI, bm_raw=bm_q3_li,
             needs_win=True, win_source="orders"),
    ])

    # ---- Q4: orders (1996-10-01..1997-01-01) -> lineitem (commit < receipt + PSEL olow)
    ops_q4_o = [pc.PCMP("odate", 16, lo=d_days("1996-10-01"), hi=d_days("1997-01-01") - 1, mop="SET")]
    bm_q4_o = eval_table("orders", ops_q4_o, dict(odate=orders["odate"]))
    check_bm_duck("select row_number() over () - 1 from orders qualify o_orderdate >= date '1996-10-01' and o_orderdate < date '1997-01-01'",
                  N_O, bm_q4_o, "Q4 orders")
    w_q4 = make_win(li_orank_pad, bm_q4_o)
    ops_q4_li = [pc.PCC("commit", "receipt", (1, 0, 0), bits=16, mop="SET"), pc.PSEL("SO4", mop="AND", lowcol="olow")]
    bm_q4_li = eval_table("lineitem", ops_q4_li, dict(commit=li["commit"], receipt=li["receipt"]),
                          wins=dict(SO4=w_q4), low=li["olow"])
    check_bm_duck("""
        with t as (select row_number() over () - 1 as r, l_orderkey, l_commitdate, l_receiptdate from lineitem)
        select t.r from t join orders o on t.l_orderkey = o.o_orderkey
        where o.o_orderdate >= date '1996-10-01' and o.o_orderdate < date '1997-01-01' and t.l_commitdate < t.l_receiptdate
    """, N_LI, bm_q4_li, "Q4 lineitem")
    sim_and_record("q4", [
        dict(phase=1, table="orders", tag="orders", ops=ops_q4_o, n=N_O, bm_raw=bm_q4_o),
        dict(phase=2, table="lineitem", tag="lineitem", ops=ops_q4_li, n=N_LI, bm_raw=bm_q4_li,
             needs_win=True, win_source="orders"),
    ])

    # ---- Q5: orders (1997 + custkey in EUROPE) -> lineitem (suppkey in EUROPE + PSEL olow)
    eu_c = c_reg("EUROPE")
    ops_q5_o = [pc.PCMP("odate", 16, lo=d_days("1997-01-01"), hi=d_days("1998-01-01") - 1, mop="SET"),
                pc.PCMP("custkey", 32, lo=eu_c[0], hi=eu_c[1], mop="AND")]
    bm_q5_o = eval_table("orders", ops_q5_o, dict(odate=orders["odate"], custkey=orders["custkey"]))
    w_q5 = make_win(li_orank_pad, bm_q5_o)
    ops_q5_li = [pc.PCMP("suppkey", 32, lo=eu_s[0], hi=eu_s[1], mop="SET"), pc.PSEL("SO5", mop="AND", lowcol="olow")]
    bm_q5_li = eval_table("lineitem", ops_q5_li, dict(suppkey=li["suppkey"]), wins=dict(SO5=w_q5), low=li["olow"])
    check_bm_duck("""
        with t as (select row_number() over () - 1 as r, l_orderkey, l_suppkey from lineitem)
        select t.r from t join orders o on t.l_orderkey = o.o_orderkey
        join customer c on o.o_custkey = c.c_custkey
        join nation nc on c.c_nationkey = nc.n_nationkey join region rc on nc.n_regionkey = rc.r_regionkey
        join supplier s on t.l_suppkey = s.s_suppkey
        join nation ns on s.s_nationkey = ns.n_nationkey join region rs on ns.n_regionkey = rs.r_regionkey
        where o.o_orderdate >= date '1997-01-01' and o.o_orderdate < date '1998-01-01'
          and rc.r_name = 'EUROPE' and rs.r_name = 'EUROPE'
    """, N_LI, bm_q5_li, "Q5 lineitem")
    sim_and_record("q5", [
        dict(phase=1, table="orders", tag="orders", ops=ops_q5_o, n=N_O, bm_raw=bm_q5_o),
        dict(phase=2, table="lineitem", tag="lineitem", ops=ops_q5_li, n=N_LI, bm_raw=bm_q5_li,
             needs_win=True, win_source="orders"),
    ])

    # ---- Q6: lineitem (1997, disc 2..4, qty < 24)
    ops_q6 = [
        pc.PCMP("ship", 16, lo=d_days("1997-01-01"), hi=d_days("1998-01-01") - 1, mop="SET"),
        pc.PCMP("disc", 8, lo=2, hi=4, mop="AND"),
        pc.PCMP("qty", 8, lo=None, hi=23, mop="AND"),
    ]
    bm_q6 = eval_table("lineitem", ops_q6, dict(ship=li["ship"], disc=li["disc"], qty=li["qty"]))
    check_bm_duck("""
        select row_number() over () - 1 from lineitem
        qualify l_shipdate >= date '1997-01-01' and l_shipdate < date '1998-01-01'
          and l_discount between 0.02 and 0.04 and l_quantity < 24
    """, N_LI, bm_q6, "Q6 lineitem")
    sim_and_record("q6", [dict(phase=1, table="lineitem", tag="lineitem", ops=ops_q6, n=N_LI, bm_raw=bm_q6)])

    # ---- Q7: orders (custkey in EGYPT or US) -> lineitem (ship 1995..1996, suppkey in EGYPT or US, PSEL olow)
    eg_c, us_c = c_nat("EGYPT"), c_nat("UNITED STATES")
    eg_s, us_s = s_nat("EGYPT"), s_nat("UNITED STATES")
    ops_q7_o = pc.lower_ranges("custkey", [eg_c, us_c], 32, sgn=1, mop="SET")
    bm_q7_o = eval_table("orders", ops_q7_o, dict(custkey=orders["custkey"]))
    w_q7 = make_win(li_orank_pad, bm_q7_o)
    ops_q7_li = [
        pc.PCMP("ship", 16, lo=d_days("1995-01-01"), hi=d_days("1996-12-31"), mop="SET"),
        pc.PSEL("SO7", mop="AND", lowcol="olow"),
    ] + pc.lower_ranges("suppkey", [eg_s, us_s], 32, sgn=1, mop="AND")
    bm_q7_li = eval_table("lineitem", ops_q7_li, dict(ship=li["ship"], suppkey=li["suppkey"]),
                          wins=dict(SO7=w_q7), low=li["olow"])
    check_bm_duck("""
        with t as (select row_number() over () - 1 as r, l_orderkey, l_suppkey, l_shipdate from lineitem)
        select t.r from t join orders o on t.l_orderkey = o.o_orderkey
        join customer c on o.o_custkey = c.c_custkey join nation n2 on c.c_nationkey = n2.n_nationkey
        join supplier s on t.l_suppkey = s.s_suppkey join nation n1 on s.s_nationkey = n1.n_nationkey
        where t.l_shipdate between date '1995-01-01' and date '1996-12-31'
          and n1.n_name in ('EGYPT', 'UNITED STATES') and n2.n_name in ('EGYPT', 'UNITED STATES')
    """, N_LI, bm_q7_li, "Q7 lineitem")
    sim_and_record("q7", [
        dict(phase=1, table="orders", tag="orders", ops=ops_q7_o, n=N_O, bm_raw=bm_q7_o),
        dict(phase=2, table="lineitem", tag="lineitem", ops=ops_q7_li, n=N_LI, bm_raw=bm_q7_li,
             needs_win=True, win_source="orders"),
    ])

    # ---- Q8: part (p_type = 'PROMO BRUSHED COPPER') + orders (1995..1996 AND custkey in MIDDLE EAST) -> lineitem (PSEL olow)
    me_c = c_reg("MIDDLE EAST")
    pt_q8 = ptype_id["PROMO BRUSHED COPPER"]
    ops_q8_p = [pc.PCMP("p_type", 8, lo=pt_q8, hi=pt_q8, mop="SET", sgn=0)]
    bm_q8_p = eval_table("part", ops_q8_p, dict(p_type=part["p_type"]))
    check_bm_duck("select p_partkey - 1 from part where p_type = 'PROMO BRUSHED COPPER'", N_P, bm_q8_p, "Q8 part")
    ops_q8_o = [pc.PCMP("odate", 16, lo=d_days("1995-01-01"), hi=d_days("1996-12-31"), mop="SET"),
                pc.PCMP("custkey", 32, lo=me_c[0], hi=me_c[1], mop="AND")]
    bm_q8_o = eval_table("orders", ops_q8_o, dict(odate=orders["odate"], custkey=orders["custkey"]))
    w_q8 = make_win(li_orank_pad, bm_q8_o)
    ops_q8_li = [pc.PSEL("SO8", mop="SET", lowcol="olow")]
    bm_q8_li = eval_table("lineitem", ops_q8_li, {}, wins=dict(SO8=w_q8), low=li["olow"])
    check_bm_duck("""
        with t as (select row_number() over () - 1 as r, l_orderkey from lineitem)
        select t.r from t join orders o on t.l_orderkey = o.o_orderkey
        join customer c on o.o_custkey = c.c_custkey
        join nation n on c.c_nationkey = n.n_nationkey join region r on n.n_regionkey = r.r_regionkey
        where r.r_name = 'MIDDLE EAST' and o.o_orderdate between date '1995-01-01' and date '1996-12-31'
    """, N_LI, bm_q8_li, "Q8 lineitem")
    sim_and_record("q8", [
        dict(phase=1, table="part", tag="part", ops=ops_q8_p, n=N_P, bm_raw=bm_q8_p),
        dict(phase=1, table="orders", tag="orders", ops=ops_q8_o, n=N_O, bm_raw=bm_q8_o),
        dict(phase=2, table="lineitem", tag="lineitem", ops=ops_q8_li, n=N_LI, bm_raw=bm_q8_li,
             needs_win=True, win_source="orders"),
    ])

    # ---- Q9: part LIKE '%yellow%' on GPU -> partsupp PSEL on plow (lineitem unsorted FK stays on GPU)
    w_q9 = make_win(ps_prank_pad, yellow_part)
    ops_q9_ps = [pc.PSEL("SP9", mop="SET", lowcol="plow")]
    bm_q9_ps = eval_table("partsupp", ops_q9_ps, {}, wins=dict(SP9=w_q9), low=ps["plow"])
    check_bm_duck("""
        with t as (select row_number() over () - 1 as r, ps_partkey from partsupp)
        select t.r from t join part p on t.ps_partkey = p.p_partkey where p.p_name like '%yellow%'
    """, N_PS, bm_q9_ps, "Q9 partsupp")
    sim_and_record("q9", [
        dict(phase=1, table="partsupp", tag="partsupp", ops=ops_q9_ps, n=N_PS, bm_raw=bm_q9_ps,
             needs_win=True, win_source="part_gpu_like"),
    ], note="part LIKE '%yellow%' runs on GPU dict_like; partsupp semi-join runs in PIM")

    # ---- Q10: orders (1994-03-01..1994-06-01) -> lineitem (rf='R' + PSEL olow)
    ops_q10_o = [pc.PCMP("odate", 16, lo=d_days("1994-03-01"), hi=d_days("1994-06-01") - 1, mop="SET")]
    bm_q10_o = eval_table("orders", ops_q10_o, dict(odate=orders["odate"]))
    w_q10 = make_win(li_orank_pad, bm_q10_o)
    ops_q10_li = [pc.PCMP("rf", 8, lo=rf_id["R"], hi=rf_id["R"], mop="SET"), pc.PSEL("SO10", mop="AND", lowcol="olow")]
    bm_q10_li = eval_table("lineitem", ops_q10_li, dict(rf=li["rf"]), wins=dict(SO10=w_q10), low=li["olow"])
    check_bm_duck("""
        with t as (select row_number() over () - 1 as r, l_orderkey, l_returnflag from lineitem)
        select t.r from t join orders o on t.l_orderkey = o.o_orderkey
        where o.o_orderdate >= date '1994-03-01' and o.o_orderdate < date '1994-06-01' and t.l_returnflag = 'R'
    """, N_LI, bm_q10_li, "Q10 lineitem")
    sim_and_record("q10", [
        dict(phase=1, table="orders", tag="orders", ops=ops_q10_o, n=N_O, bm_raw=bm_q10_o),
        dict(phase=2, table="lineitem", tag="lineitem", ops=ops_q10_li, n=N_LI, bm_raw=bm_q10_li,
             needs_win=True, win_source="orders"),
    ])

    # ---- Q11: partsupp (ps_suppkey in GERMANY via Method A renumbered suppkey)
    de_s = s_nat("GERMANY")
    ops_q11_ps = [pc.PCMP("suppkey", 32, lo=de_s[0], hi=de_s[1], mop="SET")]
    bm_q11_ps = eval_table("partsupp", ops_q11_ps, dict(suppkey=ps["suppkey"]))
    check_bm_duck("""
        with t as (select row_number() over () - 1 as r, ps_suppkey from partsupp)
        select t.r from t join supplier s on t.ps_suppkey = s.s_suppkey
        join nation n on s.s_nationkey = n.n_nationkey where n.n_name = 'GERMANY'
    """, N_PS, bm_q11_ps, "Q11 partsupp")
    sim_and_record("q11", [dict(phase=1, table="partsupp", tag="partsupp", ops=ops_q11_ps, n=N_PS, bm_raw=bm_q11_ps)])

    # ---- Q12: lineitem (mode in {TRUCK, REG AIR}, receipt 1994, commit < receipt; ship < commit in remainder to avoid cross-tile PCC)
    ops_q12_li = [
        pc.PCMP("mode", 8, lo=mode_id["REG AIR"], hi=mode_id["REG AIR"], mop="SET"),
        pc.PCMP("mode", 8, lo=mode_id["TRUCK"], hi=mode_id["TRUCK"], mop="OR"),
        pc.PCMP("receipt", 16, lo=d_days("1994-01-01"), hi=d_days("1995-01-01") - 1, mop="AND"),
        pc.PCC("commit", "receipt", (1, 0, 0), bits=16, mop="AND"),
    ]
    bm_q12_li = eval_table("lineitem", ops_q12_li,
                           dict(mode=li["mode"], receipt=li["receipt"], commit=li["commit"]))
    check_bm_duck("""
        select row_number() over () - 1 from lineitem
        qualify l_shipmode in ('TRUCK', 'REG AIR')
          and l_commitdate < l_receiptdate
          and l_receiptdate >= date '1994-01-01' and l_receiptdate < date '1995-01-01'
    """, N_LI, bm_q12_li, "Q12 lineitem")
    sim_and_record("q12", [dict(phase=1, table="lineitem", tag="lineitem", ops=ops_q12_li, n=N_LI, bm_raw=bm_q12_li)],
                   note="same-tile commit<receipt in PIM; cross-tile ship<commit in remainder")

    # ---- Q13: ineligible (o_comment NOT LIKE '%special%requests%' on 15M unique strings)
    sim_and_record("q13", [], eligible=False, note="unanchored two-wildcard LIKE on 15M unique o_comment (~98.9% pass)")

    # ---- Q14: lineitem (shipdate 1994-08-01..1994-09-01) — normalized, 0 copied columns!
    ops_q14_li = [pc.PCMP("ship", 16, lo=d_days("1994-08-01"), hi=d_days("1994-09-01") - 1, mop="SET")]
    bm_q14_li = eval_table("lineitem", ops_q14_li, dict(ship=li["ship"]))
    check_bm_duck("""
        select row_number() over () - 1 from lineitem
        qualify l_shipdate >= date '1994-08-01' and l_shipdate < date '1994-09-01'
    """, N_LI, bm_q14_li, "Q14 lineitem")
    sim_and_record("q14", [dict(phase=1, table="lineitem", tag="lineitem", ops=ops_q14_li, n=N_LI, bm_raw=bm_q14_li)],
                   note="normalized: zero copied part columns")

    # ---- Q15: lineitem (shipdate 1993-05-01..1993-08-01)
    ops_q15_li = [pc.PCMP("ship", 16, lo=d_days("1993-05-01"), hi=d_days("1993-08-01") - 1, mop="SET")]
    bm_q15_li = eval_table("lineitem", ops_q15_li, dict(ship=li["ship"]))
    check_bm_duck("""
        select row_number() over () - 1 from lineitem
        qualify l_shipdate >= date '1993-05-01' and l_shipdate < date '1993-08-01'
    """, N_LI, bm_q15_li, "Q15 lineitem")
    sim_and_record("q15", [dict(phase=1, table="lineitem", tag="lineitem", ops=ops_q15_li, n=N_LI, bm_raw=bm_q15_li)])

    # ---- Q16: part (brand <> Brand#21, type NOT LIKE 'MEDIUM PLATED%', size IN (...)) -> partsupp PSEL plow
    op_q16_type = pc.lower_like("p_type", "MEDIUM PLATED%", pvoc["p_type"], 8, 0, mop="AND", inv=1)
    ops_q16_p = [
        pc.PCMP("p_brand", 8, lo=pbrand_id["Brand#21"], hi=pbrand_id["Brand#21"], mop="SET", inv=1, sgn=0),
        op_q16_type,
        pc.PSEL_CONST("p_size", mask256([38, 2, 8, 31, 44, 5, 14, 24]), mop="AND", name="q16_size"),
    ]
    bm_q16_p = eval_table("part", ops_q16_p, dict(p_brand=part["p_brand"], p_type=part["p_type"], p_size=part["p_size"]))
    check_bm_duck("""
        select p_partkey - 1 from part
        where p_brand <> 'Brand#21' and p_type not like 'MEDIUM PLATED%' and p_size in (38, 2, 8, 31, 44, 5, 14, 24)
    """, N_P, bm_q16_p, "Q16 part")
    w_q16 = make_win(ps_prank_pad, bm_q16_p)
    ops_q16_ps = [pc.PSEL("SP16", mop="SET", lowcol="plow")]
    bm_q16_ps = eval_table("partsupp", ops_q16_ps, {}, wins=dict(SP16=w_q16), low=ps["plow"])
    check_bm_duck("""
        with t as (select row_number() over () - 1 as r, ps_partkey from partsupp)
        select t.r from t join part p on t.ps_partkey = p.p_partkey
        where p.p_brand <> 'Brand#21' and p.p_type not like 'MEDIUM PLATED%' and p.p_size in (38, 2, 8, 31, 44, 5, 14, 24)
    """, N_PS, bm_q16_ps, "Q16 partsupp")
    sim_and_record("q16", [
        dict(phase=1, table="part", tag="part", ops=ops_q16_p, n=N_P, bm_raw=bm_q16_p),
        dict(phase=2, table="partsupp", tag="partsupp", ops=ops_q16_ps, n=N_PS, bm_raw=bm_q16_ps,
             needs_win=True, win_source="part"),
    ])

    # ---- Q17: ineligible (unsorted l_partkey FK)
    sim_and_record("q17", [], eligible=False, note="unsorted l_partkey FK on lineitem; no PIM scan")

    # ---- Q18: ineligible (no row-eliminating WHERE before GROUP BY l_orderkey HAVING SUM(l_quantity) > 300)
    sim_and_record("q18", [], eligible=False, note="no pre-aggregation WHERE filter before HAVING SUM(l_quantity) > 300")

    # ---- Q19: normalized! lineitem superset (mode in AIR/AIR REG, instruct=DIP, qty in 2..33) + part superset (size 1..15, brand in {41,13,55})
    q19_modes = [mode_id[m] for m in ("AIR", "AIR REG") if m in mode_id]
    ops_q19_li = [
        pc.PCMP("mode", 8, lo=q19_modes[0], hi=q19_modes[0], mop="SET") if len(q19_modes) == 1
        else pc.PSEL_CONST("mode", mask256(q19_modes), mop="SET", name="q19_mode"),
        pc.PCMP("instruct", 8, lo=inst_id["DELIVER IN PERSON"], hi=inst_id["DELIVER IN PERSON"], mop="AND"),
        pc.PCMP("qty", 8, lo=2, hi=33, mop="AND"),
    ]
    bm_q19_li = eval_table("lineitem", ops_q19_li,
                           dict(mode=li["mode"], instruct=li["instruct"], qty=li["qty"]))
    check_bm_duck("""
        select row_number() over () - 1 from lineitem
        qualify l_shipmode in ('AIR', 'AIR REG') and l_shipinstruct = 'DELIVER IN PERSON' and l_quantity between 2 and 33
    """, N_LI, bm_q19_li, "Q19 lineitem")
    ops_q19_p = [
        pc.PCMP("p_size", 8, lo=1, hi=15, mop="SET", sgn=0),
        pc.PSEL_CONST("p_brand", mask256([pbrand_id["Brand#41"], pbrand_id["Brand#13"], pbrand_id["Brand#55"]]),
                      mop="AND", name="q19_brand"),
    ]
    bm_q19_p = eval_table("part", ops_q19_p, dict(p_size=part["p_size"], p_brand=part["p_brand"]))
    check_bm_duck("""
        select p_partkey - 1 from part
        where p_size between 1 and 15 and p_brand in ('Brand#41', 'Brand#13', 'Brand#55')
    """, N_P, bm_q19_p, "Q19 part")
    sim_and_record("q19", [
        dict(phase=1, table="lineitem", tag="lineitem", ops=ops_q19_li, n=N_LI, bm_raw=bm_q19_li),
        dict(phase=1, table="part", tag="part", ops=ops_q19_p, n=N_P, bm_raw=bm_q19_p),
    ], note="normalized: zero copied part columns")

    # ---- Q20: part (p_name LIKE 'antique%') + lineitem (ship 1993, suppkey in KENYA) -> partsupp (PSEL plow + suppkey in KENYA)
    ke_s = s_nat("KENYA")
    lo20, hi20 = pvoc["p_name_antique_range"]
    ops_q20_p = [pc.PCMP("p_name", 32, lo=lo20, hi=hi20, mop="SET", sgn=1)]
    bm_q20_p = eval_table("part", ops_q20_p, dict(p_name=part["p_name"]))
    check_bm_duck("select p_partkey - 1 from part where p_name like 'antique%'", N_P, bm_q20_p, "Q20 part")
    ops_q20_li = [
        pc.PCMP("ship", 16, lo=d_days("1993-01-01"), hi=d_days("1994-01-01") - 1, mop="SET"),
        pc.PCMP("suppkey", 32, lo=ke_s[0], hi=ke_s[1], mop="AND"),
    ]
    bm_q20_li = eval_table("lineitem", ops_q20_li, dict(ship=li["ship"], suppkey=li["suppkey"]))
    check_bm_duck("""
        with t as (select row_number() over () - 1 as r, l_shipdate, l_suppkey from lineitem)
        select t.r from t join supplier s on t.l_suppkey = s.s_suppkey join nation n on s.s_nationkey = n.n_nationkey
        where t.l_shipdate >= date '1993-01-01' and t.l_shipdate < date '1994-01-01' and n.n_name = 'KENYA'
    """, N_LI, bm_q20_li, "Q20 lineitem")
    w_q20 = make_win(ps_prank_pad, bm_q20_p)
    ops_q20_ps = [pc.PSEL("SP20", mop="SET", lowcol="plow"), pc.PCMP("suppkey", 32, lo=ke_s[0], hi=ke_s[1], mop="AND")]
    bm_q20_ps = eval_table("partsupp", ops_q20_ps, dict(suppkey=ps["suppkey"]), wins=dict(SP20=w_q20), low=ps["plow"])
    check_bm_duck("""
        with t as (select row_number() over () - 1 as r, ps_partkey, ps_suppkey from partsupp)
        select t.r from t join part p on t.ps_partkey = p.p_partkey
        join supplier s on t.ps_suppkey = s.s_suppkey join nation n on s.s_nationkey = n.n_nationkey
        where p.p_name like 'antique%' and n.n_name = 'KENYA'
    """, N_PS, bm_q20_ps, "Q20 partsupp")
    sim_and_record("q20", [
        dict(phase=1, table="part", tag="part", ops=ops_q20_p, n=N_P, bm_raw=bm_q20_p),
        dict(phase=1, table="lineitem", tag="lineitem", ops=ops_q20_li, n=N_LI, bm_raw=bm_q20_li),
        dict(phase=2, table="partsupp", tag="partsupp", ops=ops_q20_ps, n=N_PS, bm_raw=bm_q20_ps,
             needs_win=True, win_source="part"),
    ])

    # ---- Q21: orders (status='F') -> lineitem dual-bitmap (l1: status='F' & late & BRAZIL; l3: status='F' & late)
    br_s = s_nat("BRAZIL")
    ops_q21_o = [pc.PCMP("status", 8, lo=st_id["F"], hi=st_id["F"], mop="SET")]
    bm_q21_o = eval_table("orders", ops_q21_o, dict(status=orders["status"]))
    check_bm_duck("select row_number() over () - 1 from orders qualify o_orderstatus = 'F'", N_O, bm_q21_o, "Q21 orders")
    w_q21 = make_win(li_orank_pad, bm_q21_o)
    ops_q21_li = [
        pc.PCC("receipt", "commit", (0, 0, 1), bits=16, mop="SET"),
        pc.PSEL("SO21", mop="AND", lowcol="olow"),
        pc.PCMP("suppkey", 32, lo=br_s[0], hi=br_s[1], mop="AND"),
    ]
    bm_q21_l1 = eval_table("lineitem", ops_q21_li, dict(receipt=li["receipt"], commit=li["commit"], suppkey=li["suppkey"]),
                           wins=dict(SO21=w_q21), low=li["olow"])
    check_bm_duck("""
        with t as (select row_number() over () - 1 as r, l_orderkey, l_suppkey, l_receiptdate, l_commitdate from lineitem)
        select t.r from t join orders o on t.l_orderkey = o.o_orderkey
        join supplier s on t.l_suppkey = s.s_suppkey join nation n on s.s_nationkey = n.n_nationkey
        where o.o_orderstatus = 'F' and t.l_receiptdate > t.l_commitdate and n.n_name = 'BRAZIL'
    """, N_LI, bm_q21_l1, "Q21 l1")
    # Also compute l2/l3 restricted to qualifying l1 orderkeys (or status='F' late)
    # Note: in Sirius remainder, we can pass l1 survivor table directly! (And orders filtered to status='F')
    sim_and_record("q21", [
        dict(phase=1, table="orders", tag="orders", ops=ops_q21_o, n=N_O, bm_raw=bm_q21_o),
        dict(phase=2, table="lineitem", tag="l1", ops=ops_q21_li, n=N_LI, bm_raw=bm_q21_l1,
             needs_win=True, win_source="orders"),
    ])

    # ---- Q22: customer (cntry in {24,31,11,16,21,20,34}, acctbal > avg; NOT EXISTS orders in remainder since 512 distinct custkeys/block > 256 window span)
    q22_cntries = [24, 31, 11, 16, 21, 20, 34]
    avg_val = con.execute("""
        select avg(c_acctbal) from customer
        where c_acctbal > 0.00 and substring(c_phone from 1 for 2) in ('24', '31', '11', '16', '21', '20', '34')
    """).fetchone()[0]
    avg_cents_lo = int(np.floor(avg_val * 100.0)) + 1
    ops_q22_c = [
        pc.PSEL_CONST("cntry", mask256(q22_cntries), mop="SET", name="q22_cntry"),
        pc.PCMP("acctbal", 32, lo=avg_cents_lo, hi=None, mop="AND", sgn=1),
    ]
    bm_q22_renum = eval_table("customer", ops_q22_c, dict(cntry=ce["cntry"], acctbal=ce["acctbal"]))
    bm_q22_raw = cust_bm_to_raw(bm_q22_renum)
    check_bm_duck("""
        select c_custkey - 1 from customer c
        where substring(c_phone from 1 for 2) in ('24', '31', '11', '16', '21', '20', '34')
          and c_acctbal > (
              select avg(c_acctbal) from customer
              where c_acctbal > 0.00 and substring(c_phone from 1 for 2) in ('24', '31', '11', '16', '21', '20', '34')
          )
    """, N_C, bm_q22_raw, "Q22 customer")
    sim_and_record("q22", [
        dict(phase=1, table="customer", tag="customer", ops=ops_q22_c, n=N_C, bm_raw=bm_q22_raw),
    ], note="customer cntry+acctbal>avg in PIM; NOT EXISTS orders in remainder")

    # ---- Verilator RTL replay on Q11 (partsupp), Q12 (lineitem), Q16 (part)
    rtl_checks = {}
    rtl_cases = [
        ("q11_partsupp", "partsupp", ops_q11_ps, dict(suppkey=ps["suppkey"]), N_PS, None, None),
        ("q12_lineitem", "lineitem", ops_q12_li,
         dict(mode=li["mode"], receipt=li["receipt"], commit=li["commit"]),
         N_LI, None, None),
        ("q16_part", "part", ops_q16_p, dict(p_brand=part["p_brand"], p_type=part["p_type"], p_size=part["p_size"]),
         N_P, None, None),
    ]
    for rname, tname, ops, cols, n, win_words, low_arr in rtl_cases:
        vdir = os.path.join(RTL_DIR, rname)
        meta = pc.gen_rtl_vectors(vdir, ops, TILES[tname], NTILES[tname], cols, n, ch=0, max_steps=64)
        proc = subprocess.run([RUN_REPLAY, vdir], capture_output=True, text=True, check=True)
        out_line = proc.stdout.strip().splitlines()[-1] if proc.stdout.strip() else ""
        print(f"RTL replay {rname}: {out_line}", flush=True)
        assert "0 err" in out_line or "err=0" in out_line or "PASS" in out_line.upper(), f"RTL fail {rname}: {out_line}"
        rtl_checks[rname] = dict(summary=out_line, steps=64, cmds=meta.get("n_cmds", 0))

    out_obj = dict(
        gap_ms=GAP_MS,
        phase_oh_ms=round(PHASE_OH_MS, 6),
        rtl_checks=rtl_checks,
        queries=results,
    )
    out_path = os.path.join(CACHE, "pim_sim_all22.json")
    json.dump(out_obj, open(out_path, "w"), indent=1)
    print(f"Saved {out_path} in {time.time() - t0:.1f} s", flush=True)


if __name__ == "__main__":
    main()
