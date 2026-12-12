#!/usr/bin/env python3
"""Print the issue cycle of every command of steps 3..4 on one channel (debug aid).  trace_step.py <q> <variant>"""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sj, queries as QD, run as R
q = int(sys.argv[1]) if sys.argv[1].isdigit() else sys.argv[1]
v = R.VARIANTS[sys.argv[2]]
con = sj.duck(); L = json.load(open(os.path.join(sj.RES, "layout_sf10.json")))
D = QD.defs(QD.Ctx(con, L))[q]
tiles, nt = sj.tiles_for(D["table"], v)
base_row = [t * 611 for t in range(nt)]
lines = sj.stream(sj.prepare(D["ops"], v, tiles), tiles, base_row, 6, v)
cmds = [(l[0], l[1], l[2] + i if l[0] not in ("PWGB", "PRD") else 0, l[4] if i == 0 else None)
        for l in lines for i in range(l[3])]
cyc, n, us, iss = sj.simulate(lines, trace=True)
prev = 0
lo, hi = int(len(cmds) * 3 / 6), int(len(cmds) * 5 / 6)
for (name, row, col, dep), t in list(zip(cmds, iss))[lo:hi]:
    print(f"{name:5s} row {row:5d} col {col:3d} {'dep' + str(dep) if dep else '':14s} t={t}  +{t - prev}")
    prev = t
