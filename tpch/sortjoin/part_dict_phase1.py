#!/usr/bin/env python3
"""Phase 1: Forward-sorted dictionary encoding of TPC-H SF10 `part`, general LIKE lowering
for Q2 (constant PSEL, exclusive V, hoisted config) and Q20 (32-bit prefix PCMP), 24-channel
pimdep_es bank simulation, DuckDB bit-exactness checks, and Verilator RTL replay.

Writes:
  tpch/sortjoin/cache/part.npz
  tpch/cache/sjgpu_sf10/p_name_code.bin  (int32 forward-sorted code for fair GPU Q20 baseline)
  tpch/sortjoin/results/part_dict_phase1.json
"""
import json
import os
import subprocess
import sys
import time

import numpy as np

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tpch", "sortjoin"))

from common import pim_compiler as pc  # noqa: E402
import sj  # noqa: E402

RUN_REPLAY = os.path.join(ROOT, "tpch", "sortjoin", "rtl", "run_replay.sh")
GPU_CACHE = os.path.join(ROOT, "tpch", "cache", "sjgpu_sf10")

PART_SCHEMA = [
    ("p_size", 8, "int"),
    ("p_brand", 8, "char"),
    ("p_type", 8, "char"),
    ("p_container", 8, "char"),
    ("p_name", 32, "char"),
    ("p_retailprice", 32, "dec"),
]


def main():
    t0 = time.time()
    con = sj.duck()
    p = con.execute("""
        select p_partkey, p_size, p_brand, p_type, p_container, p_name,
               cast(round(p_retailprice * 100) as int) as p_retailprice
        from part order by p_partkey
    """).fetchnumpy()
    pk = p["p_partkey"].astype(np.int64)
    NP = len(pk)
    assert np.array_equal(pk, np.arange(1, NP + 1)), "part not dense 1..NP"

    # Encode string columns with single forward-sorted dictionary codes (Rule 1)
    enc = {}
    vocabs = {}
    meta_cols = {}
    raw_bytes = {}
    code_bytes = {}
    dict_bytes = {}
    for col in ("p_brand", "p_type", "p_container", "p_name"):
        arr = p[col].astype(object)
        # Raw Arrow string bytes = 4 B/row offsets + total UTF-8 byte length
        raw_str_len = int(sum(len(s) for s in arr))
        raw_bytes[col] = 4 * (NP + 1) + raw_str_len
        codes, vocab, bits, sgn = pc.encode_dict(arr)
        enc[col] = codes
        vocabs[col] = vocab
        meta_cols[col] = dict(D=len(vocab), bits=bits, sgn=sgn)
        code_bytes[col] = int(codes.nbytes)
        dict_bytes[col] = 4 * (len(vocab) + 1) + int(sum(len(s) for s in vocab))

    p_size = p["p_size"].astype(np.uint8)
    p_retailprice = p["p_retailprice"].astype(np.int32)

    np.savez(
        os.path.join(sj.CACHE, "part.npz"),
        partkey=pk.astype(np.int32),
        p_size=p_size,
        p_brand=enc["p_brand"],
        p_type=enc["p_type"],
        p_container=enc["p_container"],
        p_name=enc["p_name"],
        p_retailprice=p_retailprice,
    )
    # Also write p_name_code.bin for fair GPU Q20 benchmark
    os.makedirs(GPU_CACHE, exist_ok=True)
    enc["p_name"].astype(np.int32).tofile(os.path.join(GPU_CACHE, "p_name_code.bin"))

    tiles, ntiles = pc.pack_schema(PART_SCHEMA)
    _, G = sj.steps_per_channel(NP)
    n_pad = G * pc.GROUP

    def pad_arr(a):
        return np.concatenate([a, np.zeros(n_pad - len(a), dtype=a.dtype)])

    part_cols = dict(p_size=pad_arr(p_size), p_type=pad_arr(enc["p_type"]), p_name=pad_arr(enc["p_name"]))

    # ---- Q2 part scan: p_size = 15 AND p_type LIKE '%BRASS'
    op_q2_type = pc.lower_like("p_type", "%BRASS", vocabs["p_type"], 8, 0, mop="AND")
    assert op_q2_type["k"] == "PSEL_CONST"
    ops_q2_part = [pc.PCMP("p_size", 8, lo=15, hi=15, mop="SET", sgn=0), op_q2_type]
    M_q2_part = pc.eval_ops(ops_q2_part, part_cols, n_pad)[:NP]
    ref_q2 = con.execute("select p_partkey - 1 as r from part where p_size = 15 and p_type like '%BRASS'").fetchnumpy()["r"]
    S2_ref = np.zeros(NP, bool)
    S2_ref[ref_q2] = True
    assert np.array_equal(M_q2_part, S2_ref), "Q2 part bitmap mismatch vs DuckDB!"

    # ---- Q20 part scan: p_name LIKE 'forest%'
    op_q20_name = pc.lower_like("p_name", "forest%", vocabs["p_name"], 32, 1, mop="SET")
    assert op_q20_name["k"] == "PCMP"
    ops_q20_part = [op_q20_name]
    M_q20_part = pc.eval_ops(ops_q20_part, part_cols, n_pad)[:NP]
    ref_q20 = con.execute("select p_partkey - 1 as r from part where p_name like 'forest%'").fetchnumpy()["r"]
    S20_ref = np.zeros(NP, bool)
    S20_ref[ref_q20] = True
    assert np.array_equal(M_q20_part, S20_ref), "Q20 part bitmap mismatch vs DuckDB!"

    # ---- Verify chained partsupp bitmaps using these part bitmaps (Method B with span check!)
    ps = np.load(os.path.join(sj.CACHE, "ps.npz"))
    layout = json.load(open(os.path.join(sj.RES, "layout_sf10.json")))
    NPS = len(ps["partkey"])
    pos, pads, _ = pc.place_checked(ps["prank"])
    assert pads == 0
    _, Gps = sj.steps_per_channel(NPS)
    nps_pad = Gps * pc.GROUP
    prank_pad = np.concatenate([ps["prank"].astype(np.int64), np.full(nps_pad - NPS, -1, dtype=np.int64)])
    plow_pad = np.concatenate([ps["plow"], np.zeros(nps_pad - NPS, dtype=np.uint8)])
    ps_supp_pad = np.concatenate([ps["suppkey"], np.zeros(nps_pad - NPS, dtype=np.int32)])

    # Check Q2 partsupp
    eu = layout["supplier_ranges"]["region"]["3"]  # EUROPE = region 3
    _, W2 = pc.windows_checked(prank_pad, M_q2_part)
    M_q2_ps = pc.eval_ops([pc.PCMP("suppkey", 32, lo=eu[0], hi=eu[1], mop="SET"), pc.PSEL("S2", lowcol="plow")],
                          {"suppkey": ps_supp_pad}, nps_pad, wins={"S2": W2}, low=plow_pad)[:NPS]
    q2_ps_keys = np.sort((ps["partkey"].astype(np.int64) * 1048576 + ps["partkey"] * 0 +
                          np.load(os.path.join(sj.CACHE, "supp.npz"))["old"][ps["suppkey"]])[M_q2_ps])
    q2_ps_ref = np.sort(con.execute("""
        select ps_partkey::bigint * 1048576 + ps_suppkey as k
        from partsupp join part on ps_partkey = p_partkey
        join supplier on ps_suppkey = s_suppkey join nation on s_nationkey = n_nationkey
        join region on n_regionkey = r_regionkey
        where p_size = 15 and p_type like '%BRASS' and r_name = 'EUROPE'
    """).fetchnumpy()["k"].astype(np.int64))
    assert np.array_equal(q2_ps_keys, q2_ps_ref), "Q2 chained partsupp mismatch vs DuckDB!"

    # Check Q20 partsupp
    ca = layout["supplier_ranges"]["nation"]["3"]  # CANADA = nation 3
    _, W20 = pc.windows_checked(prank_pad, M_q20_part)
    M_q20_ps = pc.eval_ops([pc.PCMP("suppkey", 32, lo=ca[0], hi=ca[1], mop="SET"), pc.PSEL("S20", lowcol="plow")],
                           {"suppkey": ps_supp_pad}, nps_pad, wins={"S20": W20}, low=plow_pad)[:NPS]
    q20_ps_keys = np.sort((ps["partkey"].astype(np.int64) * 1048576 +
                           np.load(os.path.join(sj.CACHE, "supp.npz"))["old"][ps["suppkey"]])[M_q20_ps])
    q20_ps_ref = np.sort(con.execute("""
        select ps_partkey::bigint * 1048576 + ps_suppkey as k
        from partsupp join part on ps_partkey = p_partkey
        join supplier on ps_suppkey = s_suppkey join nation on s_nationkey = n_nationkey
        where p_name like 'forest%' and n_name = 'CANADA'
    """).fetchnumpy()["k"].astype(np.int64))
    assert np.array_equal(q20_ps_keys, q20_ps_ref), "Q20 chained partsupp mismatch vs DuckDB!"

    # ---- 24-channel Ramulator simulation (pimdep_es, early row switch k=14)
    sim_q2 = pc.sim_scan_es(ops_q2_part, tiles, ntiles, NP, ones=True, early=True, k_es=14)
    sim_q2.pop("channels")
    sim_q20 = pc.sim_scan_es(ops_q20_part, tiles, ntiles, NP, ones=True, early=True, k_es=14)
    sim_q20.pop("channels")

    # ---- Verilator RTL replay of channel 0 (all steps) for Q2 part and Q20 part
    vec_root = os.path.join(ROOT, "tpch", "sortjoin", "rtl", "vec")
    v_q2 = os.path.join(vec_root, "phase1_q2_part_ch0")
    v_q20 = os.path.join(vec_root, "phase1_q20_part_ch0")
    meta_rtl_q2 = pc.gen_rtl_vectors(v_q2, ops_q2_part, tiles, ntiles,
                                     {"p_size": p_size, "p_type": enc["p_type"]}, NP, ch=0)
    meta_rtl_q20 = pc.gen_rtl_vectors(v_q20, ops_q20_part, tiles, ntiles,
                                      {"p_name": enc["p_name"]}, NP, ch=0)
    rtl_run = subprocess.run([RUN_REPLAY, "verilator", "0", v_q2, v_q20], capture_output=True, text=True)
    print(rtl_run.stdout)
    assert rtl_run.returncode == 0, f"RTL replay failed:\n{rtl_run.stderr}"

    out = dict(
        NP=NP,
        part_tiles={k: list(v) for k, v in tiles.items()},
        part_ntiles=ntiles,
        columns=meta_cols,
        storage_bytes=dict(raw=raw_bytes, code=code_bytes, dict_vocab=dict_bytes),
        q2_part=dict(
            survivors=int(M_q2_part.sum()),
            ps_survivors=int(M_q2_ps.sum()),
            duckdb_exact=True,
            sim=sim_q2,
            rtl=meta_rtl_q2,
            rtl_errors=0,
        ),
        q20_part=dict(
            lo=int(op_q20_name["lo"]),
            hi=int(op_q20_name["hi"]),
            survivors=int(M_q20_part.sum()),
            ps_survivors=int(M_q20_ps.sum()),
            duckdb_exact=True,
            sim=sim_q20,
            rtl=meta_rtl_q20,
            rtl_errors=0,
        ),
        elapsed_s=round(time.time() - t0, 1),
    )
    out_path = os.path.join(sj.RES, "part_dict_phase1.json")
    with open(out_path, "w") as f:
        json.dump(out, f, indent=1)
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
