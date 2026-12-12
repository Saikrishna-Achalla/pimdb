#!/usr/bin/env python3
"""Unit + RTL verification tests for common/pim_compiler.py.

Tests:
  1. Dict encoding + LIKE lowering (prefix any D, suffix/middle D <= 256, GPUFallback D > 256).
  2. Exclusive-V + single-config hoisting (0 per-step PWGB, 0 per-step PLD_GB).
  3. Multi-bound config tracking (PSEL after PCMP with mismatched mop emits word-0 PWGB;
     with PMC all-ones init all AND ops share cfg.mop).
  4. Shared-V with PCC (constant PSEL reloads V from reserved GB word 1 every step).
  5. Shared-V with join windows (GB word 0 = cfg, word 1 = constant set, words 2..17 =
     double-buffered windows; strictly disjoint, verified in Verilator RTL!).
  6. Two-OR-group M1/PMC plan (SSB Q3.3/Q3.4 shape: 5 word-0 PWGBs/step, verified in Verilator RTL!).
  7. Method A hierarchical renumbering + Method B sj.place() span-check padding.
"""
import os
import subprocess
import sys
import tempfile

import numpy as np

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)

from common import pim_compiler as pc  # noqa: E402

RUN_REPLAY = os.path.join(ROOT, "tpch", "sortjoin", "rtl", "run_replay.sh")


def test_dict_and_like():
    # Low cardinality (D <= 256)
    vals = ["PROMO BRASS", "STANDARD COPPER", "SMALL BRASS", "PROMO STEEL", "ECONOMY TIN"] * 20
    codes, vocab, bits, sgn = pc.encode_dict(vals)
    assert bits == 8 and sgn == 0 and len(vocab) == 5
    # Prefix -> PCMP
    op_pre = pc.lower_like("c", "PROMO%", vocab, bits, sgn, mop="SET")
    assert op_pre["k"] == "PCMP" and op_pre["sgn"] == 0
    r_pre = pc.eval_ops([op_pre], {"c": codes}, len(codes))
    assert np.array_equal(r_pre, np.array([s.startswith("PROMO") for s in vals]))
    # Suffix on D <= 256 -> PSEL_CONST
    op_suf = pc.lower_like("c", "%BRASS", vocab, bits, sgn, mop="SET")
    assert op_suf["k"] == "PSEL_CONST"
    r_suf = pc.eval_ops([op_suf], {"c": codes}, len(codes))
    assert np.array_equal(r_suf, np.array([s.endswith("BRASS") for s in vals]))
    # Middle on D <= 256 -> PSEL_CONST
    op_mid = pc.lower_like("c", "%COP%", vocab, bits, sgn, mop="SET")
    assert op_mid["k"] == "PSEL_CONST"
    r_mid = pc.eval_ops([op_mid], {"c": codes}, len(codes))
    assert np.array_equal(r_mid, np.array(["COP" in s for s in vals]))

    # High cardinality (D > 256)
    big = [f"forest_{i:04d}" if i % 7 == 0 else f"meadow_{i:04d}" for i in range(400)]
    bcodes, bvocab, bbits, bsgn = pc.encode_dict(big)
    assert bbits == 16 and bsgn == 1 and len(bvocab) == 400
    op_bpre = pc.lower_like("name", "forest%", bvocab, bbits, bsgn, mop="SET")
    assert op_bpre["k"] == "PCMP"
    rb = pc.eval_ops([op_bpre], {"name": bcodes}, len(bcodes))
    assert np.array_equal(rb, np.array([s.startswith("forest") for s in big]))
    # Non-prefix on D > 256 -> GPUFallback
    fb = pc.lower_like("name", "%0007%", bvocab, bbits, bsgn)
    assert isinstance(fb, pc.GPUFallback) and fb.reason == "non_prefix_like_D_gt_256"
    fb2 = pc.lower_like("name", "%0007", bvocab, bbits, bsgn)
    assert isinstance(fb2, pc.GPUFallback)
    print("PASS test_dict_and_like")


def test_hoisting_and_conflicts():
    tiles, ntiles = pc.pack_schema([("a", 8, "int"), ("b", 8, "char"), ("c", 16, "date"),
                                    ("d", 16, "date"), ("olow", 8, "key")])
    base_row = [t * 10 for t in range(ntiles)]
    m1 = np.zeros(256, bool)
    m1[[1, 5, 9]] = True

    # Case A: Exclusive V + single config (Q2 part shape) -> 0 per-step PWGB, 0 per-step PLD_GB
    ops_a = [pc.PCMP("a", 8, lo=15, hi=15, mop="SET", sgn=0), pc.PSEL_CONST("b", m1, mop="AND")]
    ca = pc.compile_channel(ops_a, tiles, base_row, steps=4, ones=True)
    assert ca["plan"]["v_exclusive"] is True
    assert ca["plan"]["hoist_cfg"] is not None
    assert len(ca["preamble"]) == 3  # CSET PWGB + CFG PWGB + PLDGB_CONST
    for s, st in enumerate(ca["per_step"]):
        pwgbs = [x for x in st if x[0] == "PWGB"]
        pldgbs = [x for x in st if x[5][0] == "PLDGB_CONST"]
        assert len(pwgbs) == 0, f"step {s} had unexpected PWGB: {pwgbs}"
        assert len(pldgbs) == 0, f"step {s} had unexpected PLD_GB: {pldgbs}"

    # Case A2: Without all-ones PMC init -> SET != AND, so word-0 PWGB IS emitted per step!
    ca2 = pc.compile_channel(ops_a, tiles, base_row, steps=3, ones=False)
    assert ca2["plan"]["v_exclusive"] is True
    assert ca2["plan"]["hoist_cfg"] is None
    for st in ca2["per_step"]:
        cfgs = [x for x in st if x[5][0] == "CFG"]
        assert len(cfgs) == 2, f"expected 2 word-0 PWGBs without ones-init, got {len(cfgs)}"

    # Case B: Shared V with PCC -> PLDGB_CONST emitted every step, CSET PWGB hoisted once
    ops_b = [pc.PCC("c", "d", (0, 0, 1), bits=16, mop="SET"), pc.PSEL_CONST("b", m1, mop="AND")]
    cb = pc.compile_channel(ops_b, tiles, base_row, steps=3, ones=True)
    assert cb["plan"]["v_exclusive"] is False
    assert cb["plan"]["hoist_cfg"] is not None  # PCC + PSEL_CONST both AND, single cfg!
    assert sum(1 for x in cb["preamble"] if x[5][0] == "CSET") == 1
    for st in cb["per_step"]:
        assert sum(1 for x in st if x[5][0] == "PLDGB_CONST") == 1
        assert sum(1 for x in st if x[5][0] == "CSET") == 0

    # Case C: Shared V with join window -> GB word 1 reserved for CSET, words 2..17 for windows
    ops_c = [pc.PSEL("S1", mop="SET", lowcol="olow"), pc.PSEL_CONST("b", m1, mop="AND")]
    cc = pc.compile_channel(ops_c, tiles, base_row, steps=4, ones=True)
    assert cc["plan"]["v_exclusive"] is False
    assert cc["plan"]["const_gb"][ops_c[1]["mask_bytes"]] == 1
    assert cc["plan"]["win_gb_base"]["S1"] == 2
    for st in cc["per_step"]:
        for item in st:
            if item[5][0] == "WIN":
                gb_idx = item[5][3]
                assert 2 <= gb_idx <= 17, f"window overwrote reserved GB word {gb_idx}"
    print("PASS test_hoisting_and_conflicts")


def test_method_a_and_b():
    # Method A
    keys = np.array([10, 20, 30, 40, 50, 60])
    levels = dict(region=np.array(["B", "A", "B", "A", "A", "B"]),
                  nation=np.array(["B1", "A2", "B2", "A1", "A2", "B1"]))
    new_of_old, old_of_new, ranges = pc.renumber_hierarchy(keys, levels, ["region", "nation"])
    assert ranges["region"]["A"] == [0, 2] and ranges["region"]["B"] == [3, 5]
    assert ranges["nation"]["A1"] == [0, 0] and ranges["nation"]["A2"] == [1, 2]
    # Method B span check (1 row per key -> must pad)
    pos, pads, nb = pc.place_checked(np.arange(1000, dtype=np.int64))
    assert pads > 0 and (np.diff(pos) > 0).all()
    print("PASS test_method_a_and_b")


def test_rtl_verilator():
    """Replay exclusive-V, shared-V (with PCC and with join windows), and 2-OR-group SSB Q3.3 shape in Verilator."""
    rng = np.random.default_rng(42)
    n = 3 * pc.GROUP * pc.CH  # 3 steps per channel
    # Synthetic table with 4 rows per key so Method-B span is 128 < 256
    rank = np.arange(n, dtype=np.int64) // 4
    olow = (rank & 255).astype(np.uint8)
    a = rng.integers(0, 50, size=n, dtype=np.uint8)
    b = rng.integers(0, 150, size=n, dtype=np.uint8)
    c = rng.integers(-5000, 5000, size=n, dtype=np.int16)
    d = rng.integers(-5000, 5000, size=n, dtype=np.int16)
    k1 = rng.integers(0, 10000, size=n, dtype=np.int32)
    k2 = rng.integers(0, 10000, size=n, dtype=np.int32)

    S = rng.random(int(rank.max()) + 1) < 0.25
    _, W_bool = pc.windows_checked(rank, S)
    W_words = pc.sj.window_words(W_bool)

    m1 = np.zeros(256, bool)
    m1[rng.choice(150, size=20, replace=False)] = True

    tiles, ntiles = pc.pack_schema([
        ("a", 8, "int"), ("b", 8, "char"), ("olow", 8, "key"),
        ("c", 16, "date"), ("d", 16, "date"),
        ("k1", 32, "key"), ("k2", 32, "key"),
    ])
    cols = dict(a=a, b=b, olow=olow, c=c, d=d, k1=k1, k2=k2)

    cases = {
        "excl_v_hoist": (
            [pc.PCMP("a", 8, lo=15, hi=15, mop="SET", sgn=0), pc.PSEL_CONST("b", m1, mop="AND")],
            None,
        ),
        "shared_v_pcc": (
            [pc.PCC("c", "d", (0, 0, 1), bits=16, mop="SET"), pc.PSEL_CONST("b", m1, mop="AND")],
            None,
        ),
        "shared_v_win": (
            [pc.PSEL("S1", mop="SET", lowcol="olow"), pc.PSEL_CONST("b", m1, mop="AND")],
            {"S1": W_words},
        ),
        "two_or_groups": (
            pc.lower_ranges("k1", [(100, 1500), (6000, 7500)], 32, sgn=1, mop="SET")
            + pc.lower_ranges("k2", [(500, 2000), (8000, 9500)], 32, sgn=1, mop="AND")
            + [pc.PCMP("c", 16, lo=-1000, hi=2000, mop="AND", sgn=1)],
            None,
        ),
    }

    with tempfile.TemporaryDirectory(prefix="pim_comp_rtl_") as tmp:
        vec_dirs = []
        for name, (ops, ww) in cases.items():
            vdir = os.path.join(tmp, name)
            meta = pc.gen_rtl_vectors(vdir, ops, tiles, ntiles, cols, n, ch=0, max_steps=3, win_words=ww)
            print(f"  vec {name}: cmds={meta['commands']} prds={meta['prd_words']} "
                  f"v_excl={meta['v_exclusive']} hoist_cfg={meta['hoist_cfg']} kinds={meta['per_kind']}")
            if name == "two_or_groups":
                # 5 word-0 CFG PWGBs per step * 3 steps = 15
                assert meta["per_kind"]["CFG"] == 15, meta["per_kind"]
            if name == "excl_v_hoist":
                assert meta["per_kind"]["CFG"] == 1 and meta["per_kind"]["CSET"] == 1
                assert meta["per_kind"]["PLDGB_CONST"] == 1
            vec_dirs.append(vdir)

        res = subprocess.run([RUN_REPLAY, "verilator", "0"] + vec_dirs, capture_output=True, text=True)
        print(res.stdout)
        if res.returncode != 0:
            print(res.stderr)
            raise AssertionError("Verilator RTL replay failed!")
    print("PASS test_rtl_verilator")


if __name__ == "__main__":
    test_dict_and_like()
    test_hoisting_and_conflicts()
    test_method_a_and_b()
    test_rtl_verilator()
    print("ALL COMPILER TESTS PASSED")
