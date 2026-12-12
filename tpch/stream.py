#!/usr/bin/env python3
"""Generic result streaming for TPC-H scans (notes/20 C4/C5, generalising join/pim_stream/stream_plan.py).

Stream format (phase-1 choice, notes/20 D7 "sensitivity" variant made the default to keep the unit simple):
every streamed column is packed in 32-bit lanes, 8 values per 32 B word, narrow codes zero/sign-extended by the pack
logic. All streamed columns of a bank therefore complete words at the same survivor counts, so word k of bank b has the
same 8 survivors in every column; the controller lands word k of (bank b, column c) in slot j of column c's landing
array, with the same j for every column, and the GPU arrays are record-aligned without any re-ordering pass.
Counts: T = 256 needs 9 bits, so the count word holds 16 per-bank counts of 16 bits (one 32 B word).

Per step s (all 16 banks in lockstep): the query's compute commands (predicates, then one pack command per word of
every streamed column), drains of the words step s-1 completed spread evenly between them, then one count PRD.
After the last step: one PRD per remaining word (last step's words + one partial flush word per bank and column).
"""
import os, subprocess, tempfile
import numpy as np

CH, BANKS, VPW = 24, 16, 8
READ_LAT = 1 + 24 + 0 + 2                  # count word read latency, tCK (join/pim_stream/run_stream.py)
EXE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "join", "pim_stream", "pimtrace")
CFG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "join", "pim", "configs", "gddr7pim_1ch.yaml")


def words(cc):
    """cc (steps, 16) survivors per step and bank -> words completed per step and bank, flush words per bank."""
    cum = np.cumsum(cc.astype(np.int64), axis=0)
    full = cum // VPW
    w = np.diff(full, axis=0, prepend=np.zeros((1, BANKS), dtype=np.int64))
    flush = (cum[-1] % VPW > 0).astype(np.int64)
    return w, flush


def stream_cmds(cc, step_seq, ncols, consts=1):
    """step_seq(s) -> [(name, row, col)] compute commands of step s. Returns tagged lines [(name, row, col, n, tag)],
    per-step drain counts D, words w, flush."""
    w, flush = words(cc)
    D = ncols * w.sum(axis=1)
    out = [("PWGB", 0, 0, consts, "")]
    for s in range(cc.shape[0]):
        seq = step_seq(s)
        d, placed, run, n = (int(D[s - 1]) if s > 0 else 0), 0, None, len(seq)
        for i, (name, row, col) in enumerate(seq):
            if run and run[0] == name and run[1] == row and run[2] + run[3] == col:
                run = (name, row, run[2], run[3] + 1)
            else:
                if run:
                    out.append((run[0], run[1], run[2], run[3], ""))
                run = (name, row, col, 1)
            k = round(d * (i + 1) / n) - placed
            if k > 0:
                out.append((run[0], run[1], run[2], run[3], ""))
                run = None
                out.append(("PRD", 0, 0, k, "drain"))
                placed += k
        if run:
            out.append((run[0], run[1], run[2], run[3], ""))
        out.append(("PRD", 0, 0, 1, "count"))
    out.append(("PRD", 0, 0, int(D[-1]) + ncols * int(flush.sum()), "drain"))
    return out, D, w, flush


def simulate(cmds, trace=False):
    """pimtrace one channel; returns cycles, cmds, us, and (if trace) min count->first-drain gap and final gap."""
    fd, path = tempfile.mkstemp(suffix=".pim")
    with os.fdopen(fd, "w") as f:
        for name, row, col, n, _ in cmds:
            f.write(f"{name} {n}\n" if name in ("PRD", "PWGB") else f"{name} {row} {col} {n}\n")
    tr = path + ".tr" if trace else None
    try:
        out = subprocess.run([EXE, CFG, path] + ([tr] if tr else []), capture_output=True, text=True,
                             check=True).stdout
        kv = dict(t.split("=", 1) for t in out.split())
        gap_min = final_gap = -1
        if tr:
            iss = np.loadtxt(tr, dtype=np.int64)
            idx, pos = [], 0
            for c in cmds:
                idx.append(pos)
                pos += c[3]
            assert pos == len(iss) == int(kv["cmds"])
            gaps, last = [], None
            for li, (c, i0) in enumerate(zip(cmds, idx)):
                if li == len(cmds) - 1:
                    final_gap = int(iss[i0] - last) if last is not None else -1
                    continue
                if c[4] == "count":
                    last = iss[i0]
                elif c[4] == "drain" and last is not None:
                    gaps.append(int(iss[i0] - last))
                    last = None
            gap_min = min(gaps) if gaps else -1
    finally:
        os.remove(path)
        if tr and os.path.exists(tr):
            os.remove(tr)
    return int(kv["cycles"]), int(kv["cmds"]), float(kv["time_us"]), gap_min, final_gap


def image(sel, cols, T, n):
    """Functional stream image: sel = bool mask over records (len n), cols = {name: array}. Returns {name: int32
    landing array} in landing-slot order (channel-major; within a channel by completion step, then bank, then word;
    flush words last, zero-padded lanes), plus per-channel counts (steps, 16)."""
    group = BANKS * T
    G = -(-n // group)
    pad = G * group - n
    s = np.concatenate([sel, np.zeros(pad, bool)]).reshape(G, BANKS, T)
    cnt = s.sum(axis=2)
    out = {k: [] for k in cols}
    cc_ch = []
    for ch in range(CH):
        gs = np.arange(ch, G, CH)
        cc = cnt[gs]
        cc_ch.append(cc)
        w, flush = words(cc)
        slots = []                                            # (bank, first value index of the word)
        for st in range(len(gs)):
            for b in np.nonzero(w[st])[0]:
                done = int(np.cumsum(cc[:, b])[st] // VPW) - int(w[st, b])
                slots += [(b, (done + k) * VPW) for k in range(int(w[st, b]))]
        for b in np.nonzero(flush)[0]:
            slots.append((b, int(cc[:, b].sum() // VPW) * VPW))
        for k, v in cols.items():
            vv = np.concatenate([v, np.zeros(pad, v.dtype)]).reshape(G, BANKS, T)
            per_bank = [vv[gs, b][s[gs, b]] for b in range(BANKS)]     # survivors of bank b in record order
            arr = np.zeros(len(slots) * VPW, np.int32)
            for j, (b, f) in enumerate(slots):
                x = per_bank[b][f:f + VPW]
                arr[j * VPW:j * VPW + len(x)] = x
            out[k].append(arr)
    return {k: np.concatenate(v) for k, v in out.items()}, cc_ch
