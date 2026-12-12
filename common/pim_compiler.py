#!/usr/bin/env python3
"""General schema-driven PIM compiler for the unchanged per-bank PU (rtl/src/*.sv).

Shared across TPC-H SF10 and SSB SF10. Implements:
  Rule 1: Forward-sorted order-preserving dictionary encoding (1 code column per string).
  Rule 2: General LIKE & IN lowering + V-register conflict tracking + config-register
          tracking + Global Buffer (GB) word allocator:
            - word 0        : bounds + config (gb_w0)
            - words 1..K    : K constant PSEL masks (preloaded once before step 0)
            - words K+1..   : double-buffered join windows (16 words per stream)
          Exclusive-V (K=1, no PCC, no join windows) hoists PWGB + PLD_GB before step 0.
          Shared-V hoists PWGB once into words 1..K and emits 1 PLD_GB per step.
          Config-register hoisting: when all ops in a step share <=1 distinct config
          (using PMC M <- M | ~M all-ones init for flat conjunctions), word-0 PWGB is
          hoisted once before step 0 (0 per-step PWGB).
  Rule 3: Method A (hierarchical surrogate key renumbering) and Method B (sorted FK +
          1-byte low-rank + runs-of-32 dealing + mandatory sj.place() span check).

Also provides:
  - Functional model eval_ops() (signed/unsigned PCMP, windowed PSEL, PSEL_CONST, PCC, PMC)
  - Early-row-switch 24-channel Ramulator simulation via tpch/sortjoin/r2/sim/pimdep_es
  - Generic RTL replay vector generator for tpch/sortjoin/rtl/tb_sjchan.sv (any table)
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SJD = os.path.join(ROOT, "tpch", "sortjoin")
R2D = os.path.join(SJD, "r2")
sys.path.insert(0, SJD)
sys.path.insert(0, R2D)

import sj  # noqa: E402
import sj_es  # noqa: E402

CH = sj.CH
BANKS = sj.BANKS
T = sj.T
GROUP = sj.GROUP
TCK_NS = sj.TCK_NS
READ_LAT = sj.READ_LAT
SWITCH_MS = sj.SWITCH_MS
GB_LAT = sj.GB_LAT
PU_SLOT = sj_es.PU_SLOT
CFG_BASE = sj.CFG_BASE
PIMDEP_ES = sj_es.EXE

TMIN_S = {8: -128, 16: -32768, 32: -(1 << 31), 64: -(1 << 63)}
TMAX_S = {8: 127, 16: 32767, 32: (1 << 31) - 1, 64: (1 << 63) - 1}
TMIN_U = {8: 0, 16: 0, 32: 0, 64: 0}
TMAX_U = {8: 255, 16: 65535, 32: (1 << 32) - 1, 64: (1 << 64) - 1}

OPC = dict(NOP=0, PWGB=1, PCMP=2, PLD_ROW=3, PLD_GB=4, PCC=5, PSEL=6, PMC=7, PRD=8)
SIZE_CODE = {8: 0, 16: 1, 32: 2, 64: 3}
MOP_CODE = {"SET": 0, "AND": 1, "OR": 2}


def tmin(bits: int, sgn: int) -> int:
    return TMIN_S[bits] if sgn else TMIN_U[bits]


def tmax(bits: int, sgn: int) -> int:
    return TMAX_S[bits] if sgn else TMAX_U[bits]


# ------------------------------------------------------------------ op constructors
def PCMP(col: str, bits: int, lo=None, hi=None, mop: str = "AND", inv: int = 0, sgn: int = 1) -> dict:
    return dict(k="PCMP", col=col, bits=bits, lo=lo, hi=hi, mop=mop, inv=int(inv), sgn=int(sgn))


def PSEL(win: str, mop: str = "AND", lowcol: str = "olow", inv: int = 0) -> dict:
    return dict(k="PSEL", win=win, mop=mop, lowcol=lowcol, inv=int(inv))


def PSEL_CONST(col: str, mask256: np.ndarray, mop: str = "AND", inv: int = 0, name: Optional[str] = None) -> dict:
    """Constant 256-bit set-select on an 8-bit column (D <= 256)."""
    m = np.asarray(mask256, dtype=bool)
    assert m.shape == (256,), f"mask256 must have shape (256,), got {m.shape}"
    word = np.packbits(m, bitorder="little").tobytes()
    return dict(k="PSEL_CONST", col=col, mask_bytes=word, mop=mop, inv=int(inv), name=name or f"cset_{col}")


def PCC(x: str, v: str, cc: Tuple[int, int, int], bits: int = 16, mop: str = "AND", sgn: int = 1) -> dict:
    return dict(k="PCC", x=x, v=v, cc=tuple(cc), bits=bits, mop=mop, sgn=int(sgn))


def PMC(dst: str, src: str, op: str, inv: int = 0) -> dict:
    return dict(k="PMC", dst=dst, src=src, op=op, inv=int(inv))


@dataclass
class GPUFallback:
    col: str
    reason: str
    pattern: Optional[str] = None


# ------------------------------------------------------------------ Rule 1: dictionary encoding
def encode_dict(values: Sequence[str]) -> Tuple[np.ndarray, List[str], int, int]:
    """Encode strings into a single forward-sorted integer code column.
    Returns (codes, sorted_vocab, bits, sgn).
    Uses uint8 (sgn=0) when D <= 256, int16 (sgn=1) when D <= 32767, else int32 (sgn=1).
    """
    arr = np.asarray(values, dtype=object)
    vocab, inv = np.unique(arr, return_inverse=True)
    D = len(vocab)
    if D <= 256:
        return inv.astype(np.uint8), vocab.tolist(), 8, 0
    if D <= 32767:
        return inv.astype(np.int16), vocab.tolist(), 16, 1
    return inv.astype(np.int32), vocab.tolist(), 32, 1


# ------------------------------------------------------------------ Rule 2: LIKE & IN lowering
def _like_to_regex(pattern: str) -> re.Pattern:
    parts = ["^"]
    for ch in pattern:
        if ch == "%":
            parts.append(".*")
        elif ch == "_":
            parts.append(".")
        else:
            parts.append(re.escape(ch))
    parts.append("$")
    return re.compile("".join(parts), re.DOTALL)


def lower_like(col: str, pattern: str, vocab: Sequence[str], bits: int, sgn: int,
               mop: str = "AND", inv: int = 0) -> Any:
    """Lower SQL `col LIKE pattern` using forward-sorted `vocab` (no reverse-sorted columns):
      1. Prefix 'abc%' (any D) -> binary search vocab -> single PCMP range.
      2. Any LIKE when D <= 256 -> evaluate on vocab -> single PSEL_CONST mask.
      3. Non-prefix LIKE when D > 256 -> GPUFallback.
    """
    D = len(vocab)
    # 1. Exact equality (no wildcards)
    if "%" not in pattern and "_" not in pattern:
        import bisect
        idx = bisect.bisect_left(vocab, pattern)
        if idx < D and vocab[idx] == pattern:
            return PCMP(col, bits, lo=idx, hi=idx, mop=mop, inv=inv, sgn=sgn)
        return PCMP(col, bits, lo=1, hi=0, mop=mop, inv=inv, sgn=sgn)  # always false

    # 2. Pure prefix 'abc%' (no other % or _)
    if pattern.endswith("%") and "%" not in pattern[:-1] and "_" not in pattern[:-1]:
        import bisect
        prefix = pattern[:-1]
        lo = bisect.bisect_left(vocab, prefix)
        # Upper bound: first string >= prefix with last char incremented (or binary scan)
        hi = lo
        # Fast binary search for end of prefix range
        l, r = lo, D
        while l < r:
            mid = (l + r) // 2
            if vocab[mid].startswith(prefix):
                l = mid + 1
            else:
                r = mid
        hi = l - 1
        if lo <= hi:
            return PCMP(col, bits, lo=lo, hi=hi, mop=mop, inv=inv, sgn=sgn)
        return PCMP(col, bits, lo=1, hi=0, mop=mop, inv=inv, sgn=sgn)

    # 3. Arbitrary LIKE when D <= 256 -> constant PSEL
    if D <= 256 and bits == 8:
        rx = _like_to_regex(pattern)
        mask = np.zeros(256, dtype=bool)
        for i, s in enumerate(vocab):
            if rx.match(s):
                mask[i] = True
        return PSEL_CONST(col, mask, mop=mop, inv=inv, name=f"like_{col}")

    return GPUFallback(col=col, reason="non_prefix_like_D_gt_256", pattern=pattern)


def lower_in_dict(col: str, values: Sequence[str], vocab: Sequence[str], bits: int, sgn: int,
                  mop: str = "AND", inv: int = 0) -> Any:
    """Lower SQL `col IN (values)` against forward-sorted `vocab`."""
    import bisect
    D = len(vocab)
    codes = sorted({bisect.bisect_left(vocab, v) for v in values
                    if bisect.bisect_left(vocab, v) < D and vocab[bisect.bisect_left(vocab, v)] == v})
    if not codes:
        return [PCMP(col, bits, lo=1, hi=0, mop=mop, inv=inv, sgn=sgn)]
    # Contiguous single range -> single PCMP
    if codes[-1] - codes[0] + 1 == len(codes):
        return [PCMP(col, bits, lo=codes[0], hi=codes[-1], mop=mop, inv=inv, sgn=sgn)]
    if D <= 256 and bits == 8:
        mask = np.zeros(256, dtype=bool)
        mask[codes] = True
        return [PSEL_CONST(col, mask, mop=mop, inv=inv, name=f"in_{col}")]
    # Merge into disjoint ranges and emit OR-group
    ranges = []
    a = b = codes[0]
    for c in codes[1:]:
        if c == b + 1:
            b = c
        else:
            ranges.append((a, b))
            a = b = c
    ranges.append((a, b))
    return lower_ranges(col, ranges, bits, sgn, mop=mop, inv=inv)


def lower_ranges(col: str, ranges: Sequence[Tuple[int, int]], bits: int, sgn: int = 1,
                 mop: str = "AND", inv: int = 0) -> List[dict]:
    """Lower a union of inclusive ranges on `col`, merging adjacent ranges first.
    Uses M directly when mop == 'SET'; uses M1 to combine when mop == 'AND' and >1 disjoint range.
    """
    if not ranges:
        return [PCMP(col, bits, lo=1, hi=0, mop=mop, inv=inv, sgn=sgn)]
    sr = sorted(ranges)
    merged = [list(sr[0])]
    for lo, hi in sr[1:]:
        if lo <= merged[-1][1] + 1:
            merged[-1][1] = max(merged[-1][1], hi)
        else:
            merged.append([lo, hi])
    if len(merged) == 1:
        return [PCMP(col, bits, lo=merged[0][0], hi=merged[0][1], mop=mop, inv=inv, sgn=sgn)]
    assert inv == 0, "inverted multi-range union not supported directly; apply PMC invert"
    if mop == "SET":
        ops = [PCMP(col, bits, lo=merged[0][0], hi=merged[0][1], mop="SET", sgn=sgn)]
        for lo, hi in merged[1:]:
            ops.append(PCMP(col, bits, lo=lo, hi=hi, mop="OR", sgn=sgn))
        return ops
    if mop == "AND":
        ops = [PMC("M1", "M", "SET"), PCMP(col, bits, lo=merged[0][0], hi=merged[0][1], mop="SET", sgn=sgn)]
        for lo, hi in merged[1:]:
            ops.append(PCMP(col, bits, lo=lo, hi=hi, mop="OR", sgn=sgn))
        ops.append(PMC("M", "M1", "AND"))
        return ops
    raise ValueError(f"unsupported mop={mop} for multi-range")


# ------------------------------------------------------------------ Rule 3: layout helpers
def pack_schema(cols: Sequence[Tuple[str, int, str]]) -> Tuple[Dict[str, Tuple[int, int, int, int]], int]:
    """Schema-only first-fit packing into 64-word DRAM rows, identical to sj.pack()."""
    fams = []
    for _, _, f in cols:
        if f not in fams:
            fams.append(f)
    order = [c for f in fams for c in cols if c[2] == f]
    rows, out = [], {}
    for name, bits, _ in order:
        nw = bits  # 256 records * bits / 8 / 32 = bits words per bank row
        for t, used in enumerate(rows + [None]):
            if used is None:
                rows.append(np.zeros(64, bool))
                used = rows[-1]
            spot = next((w for w in range(0, 64, nw) if not used[w:w + nw].any()), None)
            if spot is not None:
                used[spot:spot + nw] = True
                out[name] = (t, spot, nw, bits)
                break
    return out, len(rows)


def place_checked(rank: np.ndarray, block: int = 512, span: int = 256) -> Tuple[np.ndarray, int, int]:
    """Mandatory Method-B loader span check (wraps sj.place). Pads blocks if rank span >= 256."""
    return sj.place(np.asarray(rank, dtype=np.int64), block=block, span=span)


def windows_checked(rank_pad: np.ndarray, S: np.ndarray, block: int = 512) -> Tuple[np.ndarray, np.ndarray]:
    """Mandatory Method-B window builder; asserts (hi - base < 256).all()."""
    return sj.windows(np.asarray(rank_pad, dtype=np.int64), np.asarray(S, dtype=bool), block=block)


def renumber_hierarchy(old_keys: np.ndarray, levels: Dict[str, np.ndarray],
                       order_cols: Sequence[str]) -> Tuple[np.ndarray, np.ndarray, Dict[str, Dict[str, List[int]]]]:
    """Method A: renumber PK in lexicographic order of `order_cols` + old_key.
    Returns (new_of_old, old_of_new, ranges_by_level).
    """
    old_keys = np.asarray(old_keys, dtype=np.int64)
    sort_arrays = [old_keys] + [np.asarray(levels[c]) for c in reversed(order_cols)]
    perm = np.lexsort(tuple(sort_arrays))
    old_of_new = old_keys[perm]
    new_of_old = np.full(int(old_keys.max()) + 1, -1, dtype=np.int32)
    new_of_old[old_of_new] = np.arange(len(old_of_new), dtype=np.int32)
    ranges: Dict[str, Dict[str, List[int]]] = {}
    for col in order_cols:
        vals = np.asarray(levels[col])[perm]
        # Verify each unique value is contiguous in the renumbered key space
        rdict: Dict[str, List[int]] = {}
        # Run-length scan on sorted values
        uniq = np.unique(vals)
        for u in uniq:
            idx = np.nonzero(vals == u)[0]
            lo, hi = int(idx[0]), int(idx[-1])
            assert hi - lo + 1 == len(idx), f"hierarchy column {col}={u} is not contiguous!"
            rdict[str(u)] = [lo, hi]
        ranges[col] = rdict
    return new_of_old, old_of_new, ranges


# ------------------------------------------------------------------ Functional model
def eval_ops(ops: Sequence[dict], cols: Dict[str, np.ndarray], n_pad: int,
             wins: Optional[Dict[str, np.ndarray]] = None, low: Optional[np.ndarray] = None) -> np.ndarray:
    """Bit-exact functional model of the PU for any plan (record order, length n_pad)."""
    wins = wins or {}
    M = None
    M1 = None
    blk = np.arange(n_pad) // 512
    for op in ops:
        k = op["k"]
        if k == "PCMP":
            x = cols[op["col"]]
            bits = op["bits"]
            sgn = op.get("sgn", 1)
            dt = {8: np.int8, 16: np.int16, 32: np.int32, 64: np.int64}[bits] if sgn else \
                {8: np.uint8, 16: np.uint16, 32: np.uint32, 64: np.uint64}[bits]
            xv = x.astype(dt, copy=False)
            lo = tmin(bits, sgn) if op.get("lo") is None else op["lo"]
            hi = tmax(bits, sgn) if op.get("hi") is None else op["hi"]
            R = (xv >= lo) & (xv <= hi)
            if op.get("inv", 0):
                R = ~R
        elif k == "PSEL_CONST":
            mask = np.unpackbits(np.frombuffer(op["mask_bytes"], dtype=np.uint8), bitorder="little").astype(bool)
            x = cols[op["col"]].astype(np.uint8, copy=False)
            R = mask[x]
            if op.get("inv", 0):
                R = ~R
        elif k == "PSEL":
            assert low is not None, "PSEL requires low-byte column"
            R = wins[op["win"]][blk, low.astype(np.int64)]
            if op.get("inv", 0):
                R = ~R
        elif k == "PCC":
            x, v = cols[op["x"]], cols[op["v"]]
            bits = op["bits"]
            sgn = op.get("sgn", 1)
            dt = {8: np.int8, 16: np.int16, 32: np.int32, 64: np.int64}[bits] if sgn else \
                {8: np.uint8, 16: np.uint16, 32: np.uint32, 64: np.uint64}[bits]
            xv, vv = x.astype(dt, copy=False), v.astype(dt, copy=False)
            L, E, G = op["cc"]
            R = ((bool(L) & (xv < vv)) | (bool(E) & (xv == vv)) | (bool(G) & (xv > vv))).astype(bool)
        elif k == "PMC":
            z = np.zeros(n_pad, dtype=bool)
            src = {"M": M if M is not None else z, "M1": M1 if M1 is not None else z}[op["src"]]
            src = ~src if op.get("inv", 0) else src
            old = (M if op["dst"] == "M" else M1)
            old = z if old is None else old
            new = src if op["op"] == "SET" else (old & src if op["op"] == "AND" else old | src)
            if op["dst"] == "M":
                M = new
            else:
                M1 = new
            continue
        elif k == "PRD":
            continue
        else:
            raise ValueError(f"unknown op kind: {k}")
        mop = op["mop"]
        M = R if mop == "SET" else (M & R if mop == "AND" else M | R)
    assert M is not None
    return M.astype(bool)


# ------------------------------------------------------------------ Compiler: V, cfg, GB allocator
def _is_flat_conjunction(ops: Sequence[dict]) -> bool:
    """True if every op is a pure SET/AND predicate (no OR, no M1/PMC, no mid-step PRD)."""
    if not ops:
        return False
    for i, o in enumerate(ops):
        if o["k"] in ("PMC", "PRD"):
            return False
        if i == 0:
            if o.get("mop") not in ("SET", "AND"):
                return False
        else:
            if o.get("mop") != "AND":
                return False
    return True


def analyze_plan(ops: Sequence[dict], ones: bool = True) -> dict:
    """Analyze V-register conflicts, Global Buffer allocation, and config-register hoisting.

    Returns dict with:
      ops           : rewritten ops (all-ones PMC prepended when flat conjunction & ones=True)
      const_sets    : list of unique mask_bytes for PSEL_CONST -> GB words 1..K
      const_gb      : {mask_bytes: gb_idx}
      win_streams   : list of unique window stream names -> GB words K+1 .. K+16*S
      win_gb_base   : {stream: base_gb_idx} (step s word j -> base + 8*(s%2) + j)
      v_exclusive   : bool (K == 1 and S == 0 and no PCC -> PLD_GB hoisted once before step 0)
      hoist_cfg     : Optional[tuple] = (lo, hi, bits, sgn, inv, mop) if <=1 distinct config
                      serves every op in the step (hoisted once before step 0 -> 0 per-step word-0 PWGB)
    """
    ops_out = [dict(o) for o in ops]
    if ones and _is_flat_conjunction(ops_out):
        ops_out[0]["mop"] = "AND"
        ops_out = [PMC("M", "M", "OR", inv=1)] + ops_out

    # Deduplicate constant sets -> GB words 1..K
    const_sets: List[bytes] = []
    const_gb: Dict[bytes, int] = {}
    win_streams: List[str] = []
    has_pcc = False
    for o in ops_out:
        if o["k"] == "PSEL_CONST":
            mb = o["mask_bytes"]
            if mb not in const_gb:
                const_sets.append(mb)
                const_gb[mb] = len(const_sets)  # 1..K
        elif o["k"] == "PSEL":
            if o["win"] not in win_streams:
                win_streams.append(o["win"])
        elif o["k"] == "PCC":
            has_pcc = True

    K = len(const_sets)
    S = len(win_streams)
    assert K + 16 * S <= 63, f"GB overflow: 1 (cfg) + {K} (const) + {16 * S} (win) > 64"
    win_gb_base = {name: 1 + K + 16 * i for i, name in enumerate(win_streams)}
    # Assert strictly disjoint GB words
    used_words = {0}
    for w in const_gb.values():
        assert w not in used_words
        used_words.add(w)
    for base in win_gb_base.values():
        for off in range(16):
            assert (base + off) not in used_words
            used_words.add(base + off)

    v_exclusive = (K == 1) and (S == 0) and (not has_pcc)

    # Check if a single word-0 config serves every op in the step
    hoist_cfg = _find_single_cfg(ops_out)

    return dict(
        ops=ops_out,
        const_sets=const_sets,
        const_gb=const_gb,
        win_streams=win_streams,
        win_gb_base=win_gb_base,
        v_exclusive=v_exclusive,
        hoist_cfg=hoist_cfg,
    )


def _find_single_cfg(ops: Sequence[dict]) -> Optional[Tuple[Any, Any, int, int, int, str]]:
    """Return one unified (lo, hi, bits, sgn, inv, mop) tuple if ALL ops in `ops` can share it, else None."""
    lo = hi = bits = sgn = inv = mop = None
    has_any = False
    for o in ops:
        k = o["k"]
        if k in ("PMC", "PRD"):
            continue
        has_any = True
        omop = o["mop"]
        if mop is None:
            mop = omop
        elif mop != omop:
            return None

        if k == "PCMP":
            obits, osgn, oinv = o["bits"], o.get("sgn", 1), o.get("inv", 0)
            olo = tmin(obits, osgn) if o.get("lo") is None else o["lo"]
            ohi = tmax(obits, osgn) if o.get("hi") is None else o["hi"]
            if bits is not None and (bits != obits or sgn != osgn):
                return None
            if inv is not None and inv != oinv:
                return None
            if lo is not None and (lo != olo or hi != ohi):
                return None
            lo, hi, bits, sgn, inv = olo, ohi, obits, osgn, oinv
        elif k in ("PSEL", "PSEL_CONST"):
            oinv = o.get("inv", 0)
            if inv is not None and inv != oinv:
                return None
            inv = oinv
        elif k == "PCC":
            obits, osgn = o["bits"], o.get("sgn", 1)
            if bits is not None and (bits != obits or sgn != osgn):
                return None
            bits, sgn = obits, osgn
    if not has_any:
        return None
    bits = 8 if bits is None else bits
    sgn = 1 if sgn is None else sgn
    inv = 0 if inv is None else inv
    lo = tmin(bits, sgn) if lo is None else lo
    hi = tmax(bits, sgn) if hi is None else hi
    return (lo, hi, bits, sgn, inv, mop)


def compile_channel(ops: Sequence[dict], tiles: Dict[str, Tuple[int, int, int, int]],
                    base_row: Sequence[int], steps: int, *,
                    ones: bool = True, spread: bool = True, early: bool = True, k_es: int = 14) -> dict:
    """Compile a full channel command stream with:
      - preamble (hoisted constant PSEL PWGBs into words 1..K, hoisted single word-0 PWGB,
        and hoisted exclusive PLD_GB before step 0)
      - per-step commands with live config-register tracking and V-register reload when shared
      - spread double-buffered join windows using GB words K+1..K+16*S
      - early row switch (PREA ; PRD x k_es ; ACTAB next_row ; PRD x (16-k_es))

    Returns dict(plan=..., preamble=list, per_step=list[list], lines=list[(name,row,col,n,dep)]).
    """
    plan = analyze_plan(ops, ones=ones)
    ops_w = plan["ops"]
    const_gb = plan["const_gb"]
    win_gb_base = plan["win_gb_base"]
    v_exclusive = plan["v_exclusive"]
    hoist_cfg = plan["hoist_cfg"]

    def row_of(col: str, s: int) -> Tuple[int, int, int]:
        t, w0, nw, _ = tiles[col]
        return base_row[t] + s, w0, nw

    def first_array_row(s: int) -> int:
        for o in ops_w:
            if o["k"] in ("PCMP", "PSEL_CONST"):
                return row_of(o["col"], s)[0]
            if o["k"] == "PSEL":
                return row_of(o.get("lowcol", "olow"), s)[0]
            if o["k"] == "PCC":
                return row_of(o["x"], s)[0]
        return base_row[0] + s

    # ---- Preamble (executed once before step 0)
    preamble: List[list] = []
    hoisted_cset_tags: Dict[int, tuple] = {}
    for idx, mb in enumerate(plan["const_sets"], start=1):
        tag = ("cset_pwgb", idx)
        hoisted_cset_tags[idx] = tag
        preamble.append(["PWGB", 0, 0, tag, None, ("CSET", idx, mb)])

    hoisted_cfg_tag = None
    live_cfg: Optional[Tuple[Any, Any, int, int, int, str]] = None
    if hoist_cfg is not None:
        hoisted_cfg_tag = ("cfg_hoist", 0)
        lo, hi, bits, sgn, inv, mop = hoist_cfg
        preamble.append(["PWGB", 0, 0, hoisted_cfg_tag, None, ("CFG", lo, hi, bits, sgn, inv, mop)])
        live_cfg = hoist_cfg

    if v_exclusive and steps > 0:
        r0 = first_array_row(0)
        # Load V once from GB word 1 (waits GB_LAT after hoisted CSET PWGB)
        preamble.append(["PALU", r0, 0, ("v_init", 1), hoisted_cset_tags[1], ("PLDGB_CONST", 1)])

    # ---- Per-step command generation (tracking live_cfg across steps)
    per_step: List[List[list]] = []
    ncfg = 0
    cfg_consumed = False  # tracks whether hoisted_cfg_tag wait has been attached on step 0

    for s in range(steps):
        st: List[list] = []
        cur_row: Optional[int] = None

        def emit_cfg(lo, hi, bits, sgn, inv, mop):
            nonlocal ncfg, live_cfg
            ncfg += 1
            tag = ("cfg", s, ncfg)
            st.append(["PWGB", 0, 0, tag, None, ("CFG", lo, hi, bits, sgn, inv, mop)])
            live_cfg = (lo, hi, bits, sgn, inv, mop)
            return tag

        def ensure_cfg(need_lo, need_hi, need_bits, need_sgn, need_inv, need_mop):
            nonlocal cfg_consumed
            if live_cfg is not None:
                l0, h0, b0, sg0, iv0, m0 = live_cfg
                ok = (m0 == need_mop) and \
                     (need_inv is None or iv0 == need_inv) and \
                     (need_bits is None or b0 == need_bits) and \
                     (need_sgn is None or sg0 == need_sgn) and \
                     (need_lo is None or (l0 == need_lo and h0 == need_hi))
                if ok:
                    if hoisted_cfg_tag is not None and not cfg_consumed:
                        cfg_consumed = True
                        return hoisted_cfg_tag
                    return None
            # Emit a new word-0 PWGB
            b = need_bits if need_bits is not None else (live_cfg[2] if live_cfg else 8)
            sg = need_sgn if need_sgn is not None else (live_cfg[3] if live_cfg else 1)
            iv = need_inv if need_inv is not None else 0
            lo = need_lo if need_lo is not None else tmin(b, sg)
            hi = need_hi if need_hi is not None else tmax(b, sg)
            return emit_cfg(lo, hi, b, sg, iv, need_mop)

        for i, op in enumerate(ops_w):
            k = op["k"]
            if k == "PCMP":
                row, w0, nw = row_of(op["col"], s)
                bits, sgn, inv, mop = op["bits"], op.get("sgn", 1), op.get("inv", 0), op["mop"]
                lo = tmin(bits, sgn) if op.get("lo") is None else op["lo"]
                hi = tmax(bits, sgn) if op.get("hi") is None else op["hi"]
                need = ensure_cfg(lo, hi, bits, sgn, inv, mop)
                for j in range(nw):
                    st.append(["PCMP", row, w0 + j, None, need if j == 0 else None, ("PCMP", op["col"])])
                cur_row = row

            elif k == "PSEL_CONST":
                row, w0, nw = row_of(op["col"], s)
                gb_idx = const_gb[op["mask_bytes"]]
                need_cfg = ensure_cfg(None, None, None, None, op.get("inv", 0), op["mop"])
                if not v_exclusive:
                    # Shared V: reload V from preloaded GB word gb_idx (only step 0 needs GB_LAT wait on preamble)
                    need_v = hoisted_cset_tags[gb_idx] if s == 0 else None
                    st.append(["PALU", row, w0, None, need_v, ("PLDGB_CONST", gb_idx)])
                for j in range(nw):
                    st.append(["PCMP", row, w0 + j, None, need_cfg if j == 0 else None, ("PSEL", op["col"])])
                cur_row = row

            elif k == "PSEL":
                col = op.get("lowcol", "olow")
                copies = [c for c in tiles if c == col or c.startswith(col + "@")]
                if len(copies) > 1:
                    nxt = ops_w[i + 1] if i + 1 < len(ops_w) else None
                    want = []
                    if cur_row is not None:
                        want.append(cur_row)
                    if nxt is not None and nxt["k"] in ("PCMP", "PSEL_CONST", "PCC"):
                        ncol = nxt["x"] if nxt["k"] == "PCC" else nxt["col"]
                        want.append(row_of(ncol, s)[0])
                    for w in want:
                        hit = [c for c in copies if row_of(c, s)[0] == w]
                        if hit:
                            col = hit[0]
                            break
                row, w0, nw = row_of(col, s)
                cur_row = row
                assert nw == 8
                need_cfg = ensure_cfg(None, None, None, None, op.get("inv", 0), op["mop"])
                stream_name = op["win"]
                gb_base = win_gb_base[stream_name]
                wtag_kind = "wr" if spread else "w"
                for j in range(8):
                    gb_idx = gb_base + 8 * (s % 2) + j
                    wt = (wtag_kind, s, stream_name, j, gb_idx)
                    st.append(["PWGB", 0, 0, wt, None, ("WIN", stream_name, j, gb_idx)])
                for j in range(8):
                    gb_idx = gb_base + 8 * (s % 2) + j
                    wt = (wtag_kind, s, stream_name, j, gb_idx)
                    st.append(["PALU", row, w0 + j, None, wt, ("PLDGB", stream_name, j, gb_idx)])
                    st.append(["PCMP", row, w0 + j, None, need_cfg if j == 0 else None, ("PSEL", col)])

            elif k == "PCC":
                rx, x0, nw = row_of(op["x"], s)
                rv, v0, _ = row_of(op["v"], s)
                need_cfg = ensure_cfg(None, None, op["bits"], op.get("sgn", 1), None, op["mop"])
                for j in range(nw):
                    st.append(["PCMP", rv, v0 + j, None, None, ("PLDROW", op["v"])])
                    st.append(["PCMP", rx, x0 + j, None, need_cfg if j == 0 else None, ("PCC", op["x"], op["cc"])])
                cur_row = rx

            elif k == "PMC":
                r = cur_row if cur_row is not None else first_array_row(s)
                st.append(["PALU", r, 0, None, None, ("PMC", op["dst"], op["src"], op.get("inv", 0), op["op"])])

            elif k == "PRD":
                st.append(["PRD", 0, 0, None, None, ("PRD",)])

            else:
                raise ValueError(f"unknown op kind: {k}")

        st.append(["PRD", 0, 0, None, None, ("PRD",)])
        per_step.append(st)

    # ---- Spread window PWGBs of step s+1 into step s (using double-buffered GB slots K+1..K+16*S)
    if spread and plan["win_streams"] and steps > 0:
        wins_per = [[c for c in st if c[3] and c[3][0] == "wr"] for st in per_step]
        per_step = [[c for c in st if not (c[3] and c[3][0] == "wr")] for st in per_step]
        for s in range(steps):
            nxt = wins_per[s + 1] if s + 1 < steps else []
            st = per_step[s]
            if s == 0:
                st[0:0] = wins_per[0]
            arrays = [idx for idx, c in enumerate(st) if c[0] in ("PCMP", "PALU")]
            if nxt:
                pos = [arrays[min(len(arrays) - 1, j)] for j in range(len(nxt))]
                for j in reversed(range(len(nxt))):
                    st.insert(pos[j] + 1, nxt[j])

    # ---- Mid-step PRD hazard (4 tCK wait before overwriting M)
    for s, st in enumerate(per_step):
        for i in range(len(st) - 1):
            if st[i][0] == "PRD":
                j = next((j for j in range(i + 1, len(st)) if st[j][0] in ("PCMP", "PALU")), None)
                if j is not None and st[j][4] is None:
                    st[i][3] = ("prd", s, i)
                    st[j][4] = ("prd", s, i)

    # Save logical (pre-early-switch) per-step commands for RTL replay
    rtl_per_step = [list(st) for st in per_step]

    # ---- Early row switch for pimdep_es simulation
    sim_per_step = [list(st) for st in per_step]
    if early and steps > 1:
        for s in range(steps - 1):
            st = sim_per_step[s]
            assert st[-1][0] == "PRD"
            st.pop()
            nxt_row = sj_es.first_row(sim_per_step[s + 1])
            st.append(["PREA", 0, 0, None, None, ("PREA",)])
            if k_es:
                st.append(["PRD", 0, 0, None, None, ("PRD", k_es)])
            st.append(["ACTAB", nxt_row, 0, None, None, ("ACTAB",)])
            if BANKS - k_es:
                st.append(["PRD", 0, 0, None, None, ("PRD", BANKS - k_es)])

    # ---- Flatten to pimdep_es lines
    lines, where, g = [], {}, 0
    for block in [preamble] + sim_per_step:
        for name, row, col, tag, need, real in block:
            n = (real[1] if (name == "PRD" and real and len(real) > 1) else BANKS) if name == "PRD" else 1
            dep = None
            if need is not None and need in where:
                dep = (g - where[need], PU_SLOT if need[0] == "prd" else GB_LAT)
            if tag is not None:
                where[tag] = g + n - 1 if tag[0] == "prd" else g
            last = lines[-1] if lines else None
            if dep is None and last is not None and last[0] == name and name not in ("PREA", "ACTAB") and \
                    (name in ("PWGB", "PRD") or (last[1] == row and last[2] + last[3] == col)):
                lines[-1] = (last[0], last[1], last[2], last[3] + n, last[4])
                g += n
                continue
            lines.append((name, row, col, n, dep))
            g += n

    return dict(plan=plan, preamble=preamble, per_step=rtl_per_step, sim_per_step=sim_per_step, lines=lines)


# ------------------------------------------------------------------ 24-channel Ramulator simulation
def _sim_ch_job(args):
    ch, steps, ops, tiles, base_row, kw, cfg = args
    comp = compile_channel(ops, tiles, base_row, steps, **kw)
    cyc, n, us, iss = sj_es.simulate(comp["lines"], cfg, trace=True)
    ga, gb = sj_es.check_trace(comp["lines"], iss)
    return dict(channel=ch, steps=steps, cmds=n, cycles=cyc, scan_us=us,
                min_pu_to_prd=ga, min_prd_to_next_pu=gb)


def sim_scan_es(ops: Sequence[dict], tiles: Dict[str, Tuple[int, int, int, int]], ntiles: int, n: int, *,
                ones: bool = True, spread: bool = True, early: bool = True, k_es: int = 14,
                cfg: str = CFG_BASE, jobs: int = 24, channels: Optional[List[int]] = None) -> dict:
    """Simulate a 24-channel scan via pimdep_es (slowest channel)."""
    steps_all, G = sj.steps_per_channel(n)
    base_row = [t * max(steps_all) for t in range(ntiles)]
    chs = list(range(CH)) if channels is None else channels
    kw = dict(ones=ones, spread=spread, early=early, k_es=k_es)
    with ProcessPoolExecutor(min(jobs, len(chs))) as ex:
        res = list(ex.map(_sim_ch_job, [(ch, steps_all[ch], ops, tiles, base_row, kw, cfg) for ch in chs]))
    slow = max(res, key=lambda r: r["cycles"])
    comp1 = compile_channel(ops, tiles, base_row, min(2, max(steps_all)), **kw)
    st_sample = comp1["per_step"][-1]
    per_cmd = sj.count_cmds(st_sample)
    seq = [x[1] for x in st_sample if x[0] in ("PCMP", "PALU")]
    rows_per_step = sum(1 for i, r in enumerate(seq) if i == 0 or r != seq[i - 1])
    return dict(
        scan_ms=slow["scan_us"] / 1e3,
        pim_ms=sj.pim_ms(slow["scan_us"] / 1e3),
        slowest_channel=slow["channel"],
        steps_max=max(steps_all),
        groups=G,
        tck_per_step=slow["cycles"] / max(1, slow["steps"]),
        cmds=slow["cmds"],
        cmds_per_step=sum(per_cmd.values()),
        per_step=per_cmd,
        rows_per_step=rows_per_step,
        preamble_cmds=len(comp1["preamble"]),
        v_exclusive=comp1["plan"]["v_exclusive"],
        hoist_cfg=comp1["plan"]["hoist_cfg"] is not None,
        min_pu_to_prd=min(r["min_pu_to_prd"] for r in res if r["min_pu_to_prd"] is not None),
        min_prd_to_next_pu=min((r["min_prd_to_next_pu"] for r in res if r["min_prd_to_next_pu"] is not None),
                               default=None),
        channels=res,
    )


# ------------------------------------------------------------------ Generic RTL Replay Generator (tb_sjchan.sv)
def _rep64(v: int, bits: int) -> int:
    v &= (1 << bits) - 1
    out = 0
    for i in range(64 // bits):
        out |= v << (i * bits)
    return out


def _cfg_word(lo: int, hi: int, bits: int, sgn: int, inv: int, mop: str) -> int:
    cfg = SIZE_CODE[bits] | (int(sgn) << 2) | (int(inv) << 3) | (MOP_CODE[mop] << 4)
    return _rep64(lo, bits) | (_rep64(hi, bits) << 64) | (cfg << 128)


def gen_rtl_vectors(out_dir: str, ops: Sequence[dict], tiles: Dict[str, Tuple[int, int, int, int]], ntiles: int,
                    cols: Dict[str, np.ndarray], n: int, ch: int = 0, max_steps: Optional[int] = None,
                    win_words: Optional[Dict[str, np.ndarray]] = None, M_expected: Optional[np.ndarray] = None,
                    ones: bool = True, spread: bool = True) -> dict:
    """Generate ctrl.hex / x.hex / gb.hex / rd.hex / n.txt for tpch/sortjoin/rtl/tb_sjchan.sv
    on ANY table and ANY plan supported by compile_channel() (including PSEL_CONST and unsigned PCMP).
    """
    os.makedirs(out_dir, exist_ok=True)
    steps_all, G = sj.steps_per_channel(n)
    nst = steps_all[ch] if max_steps is None else min(max_steps, steps_all[ch])
    n_pad = G * GROUP
    base_row = [t * max(steps_all) for t in range(ntiles)]
    comp = compile_channel(ops, tiles, base_row, nst, ones=ones, spread=spread, early=False)

    # Pad columns to n_pad
    padded = {}
    for c, arr in cols.items():
        if len(arr) < n_pad:
            padded[c] = np.concatenate([arr, np.zeros(n_pad - len(arr), dtype=arr.dtype)])
        else:
            padded[c] = arr

    if M_expected is None:
        win_bool = {}
        if win_words:
            for sname, ww in win_words.items():
                win_bool[sname] = np.unpackbits(ww, axis=1, bitorder="little").astype(bool)
        low_col = next((o.get("lowcol", "olow") for o in ops if o["k"] == "PSEL"), None)
        M_expected = eval_ops(ops, padded, n_pad, wins=win_bool, low=padded[low_col] if low_col else None)
    elif len(M_expected) < n_pad:
        M_expected = np.concatenate([M_expected, np.zeros(n_pad - len(M_expected), dtype=bool)])

    bb = np.arange(16)[:, None]
    kk = np.arange(256)[None, :]

    def recs(g: int) -> np.ndarray:
        return g * GROUP + (kk // 32) * 512 + bb * 32 + kk % 32

    def read_words(col_key: str, addr: int, g: int) -> List[int]:
        name = col_key.split("@")[0]
        _, w0, _, bits = tiles[col_key]
        j = addr - w0
        nl = 256 // bits
        vals = padded[name][recs(g)[:, j * nl:(j + 1) * nl]]
        dt = {8: np.uint8, 16: np.uint16, 32: np.uint32, 64: np.uint64}[bits]
        return [int.from_bytes(vals[b].astype(dt).tobytes(), "little") for b in range(16)]

    C, X, GB, RD = [], [], [], []
    gbuf = [0] * 64
    zero16 = [0] * 16

    def emit(ctrl: int, x16: List[int], gbw: int, rd: int = 0):
        C.append(ctrl)
        X.extend(x16)
        GB.append(gbw)
        RD.append(rd)

    # Hardware init: M has no reset flop, initialize M = all ones before the scan
    w_init = _cfg_word(1, 0, 8, 1, 1, "SET")
    emit(OPC["PWGB"], zero16, w_init)
    for a in range(8):
        emit(OPC["PCMP"] | (a << 8), zero16, 0)

    counts: Dict[str, int] = {}

    def emit_item(item, g: int):
        name, row, col, tag, need_, real = item
        kind = real[0]
        counts[kind] = counts.get(kind, 0) + (16 if kind == "PRD" else 1)
        if kind == "CFG":
            _, lo, hi, bits, sgn, inv, mop = real
            w = _cfg_word(lo, hi, bits, sgn, inv, mop)
            gbuf[0] = w
            emit(OPC["PWGB"], zero16, w)
        elif kind == "CSET":
            _, idx, mb = real
            w = int.from_bytes(mb, "little")
            gbuf[idx] = w
            emit(OPC["PWGB"] | (idx << 23), zero16, w)
        elif kind == "PLDGB_CONST":
            _, idx = real
            emit(OPC["PLD_GB"] | (idx << 23), zero16, gbuf[idx])
        elif kind == "WIN":
            _, stream_name, j, gb_idx = real
            gs = tag[1] * CH + ch
            w = int.from_bytes(win_words[stream_name][gs * 8 + j].tobytes(), "little")
            gbuf[gb_idx] = w
            emit(OPC["PWGB"] | (gb_idx << 23), zero16, w)
        elif kind == "PLDGB":
            _, stream_name, j, gb_idx = real
            emit(OPC["PLD_GB"] | (gb_idx << 23), zero16, gbuf[gb_idx])
        elif kind == "PCMP":
            emit(OPC["PCMP"] | (col << 8), read_words(real[1], col, g), 0)
        elif kind == "PSEL":
            emit(OPC["PSEL"] | (col << 8), read_words(real[1], col, g), 0)
        elif kind == "PLDROW":
            emit(OPC["PLD_ROW"] | (col << 8), read_words(real[1], col, g), 0)
        elif kind == "PCC":
            L, E, Gt = real[2]
            emit(OPC["PCC"] | (col << 8) | (((L << 2) | (E << 1) | Gt) << 14), read_words(real[1], col, g), 0)
        elif kind == "PMC":
            _, dst, src, inv, op = real
            emit(OPC["PMC"] | ((dst == "M1") << 17) | ({"M": 0, "M1": 1}[src] << 18) | (inv << 20) |
                 (MOP_CODE[op] << 21), zero16, 0)
        elif kind == "PRD":
            r = recs(g)
            for b in range(16):
                exp = np.packbits(M_expected[r[b]], bitorder="little")
                emit(OPC["PRD"] | (b << 4) | (1 << 29), zero16, 0, int.from_bytes(exp.tobytes(), "little"))
        else:
            raise ValueError(f"unknown real kind: {kind}")

    for item in comp["preamble"]:
        emit_item(item, ch)
    for s, st in enumerate(comp["per_step"]):
        g = s * CH + ch
        for item in st:
            emit_item(item, g)

    with open(os.path.join(out_dir, "ctrl.hex"), "w") as f:
        f.write("".join(f"{c:08x}\n" for c in C))
    with open(os.path.join(out_dir, "x.hex"), "w") as f:
        f.write("".join(f"{x:064x}\n" for x in X))
    with open(os.path.join(out_dir, "gb.hex"), "w") as f:
        f.write("".join(f"{x:064x}\n" for x in GB))
    with open(os.path.join(out_dir, "rd.hex"), "w") as f:
        f.write("".join(f"{x:064x}\n" for x in RD))
    with open(os.path.join(out_dir, "n.txt"), "w") as f:
        f.write(f"{len(C)}\n")

    nprd = sum(1 for c in C if (c >> 29) & 1)
    meta = dict(
        channel=ch,
        steps=nst,
        commands=len(C),
        prd_words=nprd,
        per_kind=counts,
        v_exclusive=comp["plan"]["v_exclusive"],
        hoist_cfg=comp["plan"]["hoist_cfg"] is not None,
    )
    with open(os.path.join(out_dir, "meta.json"), "w") as f:
        json.dump(meta, f, indent=1)
    return meta
