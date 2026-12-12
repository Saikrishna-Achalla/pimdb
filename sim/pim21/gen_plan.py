#!/usr/bin/env python3
"""Write a DB-unit operator chain as a GDDR7_PIM command file for Vortex + Ramulator 2.1, after checking the chain's
result against DuckDB with the existing bit-exact functional model (sim/aim_pim/dbpu.py, workloads.py).

    gen_plan.py <workload> <sf> <sched> <out.pim>
      workload: q6_main | q6_mulwb_sum | q1_main      sched: tile (chain per open row) | op (operator at a time)

File format (one line per command group; all commands go to all 16 banks of channel 0):
    PWGB <n>                 n constant / register-clear writes over the bus (WR_GB, WR_BIAS)
    <CMD> <row> <col> <n>    n commands CMD in {PCMP, PALU, PMUL, PGAG, PWB} at row, columns col..col+n-1
    PRD <n>                  n result read-outs over the bus (RD_MAC: 32 B each)
The geometry is the one dbpu.Layout uses (16 banks, 2 KB rows of 64 x 32 B words), which is also GDDR7_16Gb_x8's.
"""
import os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "aim_pim"))
import dbpu as P          # noqa: E402
import data as D          # noqa: E402
import workloads as WL    # noqa: E402

ROW_WORDS = 64


def main():
    name, sf, sched, out = sys.argv[1], float(sys.argv[2]), sys.argv[3], sys.argv[4]
    d, ref = D.lineitem(sf), D.reference(sf)
    ws = {w.name: w for w in WL.q6_chains(sf, d, ref) + WL.q1_chain(sf, d, ref)}
    w = ws[name]
    L = w.L
    assert L.n_channels == 1 and P.BANKS_PER_CH == 16 and P.ROW_WORDS == ROW_WORDS
    pu = P.run_functional(L, w.base, w.setup + w.ops)
    ok = bool(w.check(pu))
    ctx = P.Ctx(L, sched, pu, "host" if sched == "op" else "seq")
    lines = [f"# {name} sf={sf:g} sched={sched} n={L.n} T={L.T} rows={L.rows} check={'OK' if ok else 'FAIL'}"]
    n_consts = sum(op.consts for op in w.ops)
    lines.append(f"PWGB {n_consts + 1}")          # constants + one clear of the accumulators (WR_BIAS)
    ncmd = {}

    def emit_row(op, r):
        col = 0
        for cls, n in op.rowcmds(ctx, r):
            if n > 0:
                lines.append(f"{cls} {r} {col % ROW_WORDS} {n}")
                ncmd[cls] = ncmd.get(cls, 0) + n
                col += n

    if sched == "op":
        for op in w.ops:
            for r in range(L.rows):
                emit_row(op, r)
    else:
        for r in range(L.rows):
            for op in w.ops:
                emit_row(op, r)
    ro = sum(op.readout for op in w.ops)
    lines.append(f"PRD {ro}")
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    open(out, "w").write("\n".join(lines) + "\n")
    print(f"{name} sf={sf:g} sched={sched}: check={'OK' if ok else 'FAIL'} rows={L.rows} T={L.T} "
          f"cmds={ncmd} consts={n_consts + 1} readouts={ro}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
