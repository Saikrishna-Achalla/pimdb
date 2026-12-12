#!/usr/bin/env python3
"""Vectors for tb_early.sv: real SF10 data, the bare.py filters of one query, consecutive row steps of one channel,
ended with the early row switch of tpch/levels/bare_es.py:

  per step: [PWGB] PCMP ... (every filter, bank b gets its own row word) | PREA | PRD bank 0..k-1 | ACTAB | PRD k..15

PREA and ACTAB are DRAM row commands; they do not reach the PU decoder (cmd_valid = 0 in their slots). From the PREA
slot until the first PCMP of the next step the row is closed or opening, so the testbench drives every array-side
input of the PU (x = sense-amp word, arr_data = normal read data) and the Global Buffer bus to X (Icarus) / random
(Verilator) in those slots. Expected PRD words: the per-record bitmap of tpch/bare.py (bare.bitmap), bank b of group g
= records 4096 g + 256 b .. +255, bit r = record r.

  gen_early.py <q> [steps=8] [k=14] [pre=2] [act=8] [order=ok|bad]
    pre / act = idle slots (1 slot = 4 tCK in the RTL) after PREA / after ACTAB (tRP 29 tCK ~ 7 slots, tRCD 30 ~ 8)
    order=bad: negative control, the last 2 PRDs of each step are moved after the next step's first PCMP (the SET
    overwrites M first), so the testbench must report mismatches.
  -> vec/<q>_<order>/ ctrl.hex x.hex gb.hex rd.hex n.txt
ctrl bits: op[3:0] addr[9:4] bank[13:10] gbidx0[14] valid[15] row_closed[16] check[17]
"""
import os, sys
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
TP = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, TP)
sys.path.insert(0, os.path.join(TP, "..", "rtl", "ref"))
import bare as B                                                     # noqa: E402
import pack as P                                                     # noqa: E402

OPS = dict(NOP=0, PWGB=1, PCMP=2, PRD=8)


def main():
    q = int(sys.argv[1])
    steps = int(sys.argv[2]) if len(sys.argv) > 2 else 8
    k = int(sys.argv[3]) if len(sys.argv) > 3 else 14
    pre = int(sys.argv[4]) if len(sys.argv) > 4 else 2
    act = int(sys.argv[5]) if len(sys.argv) > 5 else 8
    order = sys.argv[6] if len(sys.argv) > 6 else "ok"
    filters, _ = B.plan(q, 10)
    exp = B.bitmap(filters, 10)
    cols = {}
    for c, *_ in filters:
        npz = B.COL[c][0]
        cols[c] = np.load(os.path.join(TP, "cache", f"{npz}_sf10.npz"))[c]
    groups = [24 * s for s in range(steps)]                            # channel 0, row steps 0..steps-1
    slots = []                                                         # dict(op, addr, bank, gb, x[16], closed, rd)

    def slot(op="NOP", addr=0, bank=0, gb=0, x=None, closed=0, rd=None, valid=1):
        slots.append(dict(op=op, addr=addr, bank=bank, gb=gb, x=x or [0] * 16, closed=closed, rd=rd, valid=valid))

    def compute(g):
        for col, lo, hi, op, inv in filters:
            _, _, w0, nw, w = B.COL[col]
            lo = B.TMIN[w] if lo is None else lo
            hi = B.TMAX[w] if hi is None else hi
            slot("PWGB", gb=P.bounds_word(lo, hi, w, 1, inv, {"SET": 0, "AND": 1, "OR": 2}[op]))
            per_bank = [P.words(P.column(cols[col], g, b), w) for b in range(16)]
            for j in range(nw):
                slot("PCMP", addr=w0 + j, x=[per_bank[b][j] for b in range(16)])

    def want(g, b):
        s, e = P.bank_records(g, b)
        return sum(int(v) << r for r, v in enumerate(exp[s:e]))

    late = []
    for si, g in enumerate(groups):
        compute(g)
        for p in late:                                                 # negative control: PRDs after the SET
            slot("PRD", bank=p[0], rd=p[1], closed=0)
        late = []
        last = si + 1 == len(groups)
        if last:
            for b in range(16):
                slot("PRD", bank=b, rd=want(g, b))
            continue
        for _ in range(pre):                                           # PREA in flight
            slot(valid=0, closed=1)
        for b in range(k):
            slot("PRD", bank=b, rd=want(g, b), closed=1)
        for _ in range(act):                                           # ACTAB in flight
            slot(valid=0, closed=1)
        for b in range(k, 16):
            if order == "bad" and b >= 14:
                late.append((b, want(g, b)))
            else:
                slot("PRD", bank=b, rd=want(g, b), closed=1)
    out = os.path.join(HERE, "vec", f"q{q}_{order}")
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "ctrl.hex"), "w") as fc, open(os.path.join(out, "x.hex"), "w") as fx, \
            open(os.path.join(out, "gb.hex"), "w") as fg, open(os.path.join(out, "rd.hex"), "w") as fr:
        for s in slots:
            c = (OPS[s["op"]] | (s["addr"] << 4) | (s["bank"] << 10) | (int(s["op"] == "PWGB") << 14)
                 | (s["valid"] << 15) | (s["closed"] << 16) | (int(s["rd"] is not None) << 17))
            fc.write(f"{c:08x}\n")
            for b in range(16):
                fx.write(f"{s['x'][b]:064x}\n")
            fg.write(f"{s['gb']:064x}\n")
            fr.write(f"{(s['rd'] or 0):064x}\n")
    open(os.path.join(out, "n.txt"), "w").write(f"{len(slots)}\n")
    n_prd = sum(s["rd"] is not None for s in slots)
    print(f"q{q}_{order}: {len(slots)} slots, {steps} steps, {n_prd} PRDs, "
          f"{sum(bin(s['rd']).count('1') for s in slots if s['rd'])} selected records -> {out}")


if __name__ == "__main__":
    main()
