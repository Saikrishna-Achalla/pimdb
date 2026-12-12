#!/usr/bin/env python3
"""Early row switch (controller scheduling only) on the bare-bones filter PU of tpch/bare.py.

bare.py ends every step with PRD x16 (the 256-bit mask of each bank); the controller then precharges and opens the
next step's row only when the next PCMP arrives. PRD reads the PU's mask register, not the array, so the controller
can close the row first and read the mask while the banks precharge / activate:

  baseline (bare.py) : ... PCMP(last of step s)  PRD 16                         [PWGB] PCMP(step s+1) ...
  early switch       : ... PCMP(last of step s)  PREA  PRD k  ACTAB <row>  PRD 16-k  [PWGB] PCMP(step s+1) ...

The last step keeps PRD 16. Nothing else changes: same filters, same commands per step, same functional model (the
bitmap is computed and checked against the DuckDB reference exactly as bare.py does; it is written only to
tpch/levels/results/, the bare.py outputs are not touched).

Variants (a trace is a list of (name, row, col, n, tag) as in stream.py; PREA / ACTAB are explicit lines):
  k        PRDs between PREA and ACTAB (0..16). 16 = all mask reads before the activate.
  pw       where the next step's first PWGB goes (multi-filter queries): "post" after the PRDs (default), "pre"
           right after the last PCMP (before PREA), "mid" between PREA and the first PRD.
  inner    1 = also schedule the row changes inside a step (Q19: 3 rows per step) explicitly: PREA + ACTAB right
           after the last PCMP of a row, before the next filter's PWGB (the controller otherwise issues them only when
           the PCMP of the new row reaches the head of its in-order queue, i.e. after the PWGB).
  base     1 = the bare.py trace unchanged (control run through the same simulator binary).

    bare_es.py run <q> [k=14] [pw=post] [inner=0] [base=0] [sf=10] [jobs=24]   -> results/es_q<q>_<tag>_sf<sf>.json
    bare_es.py sweep <q> [sf=10]     k = 0..16 on the slowest baseline channel only (channel 0, 611 steps)
"""
import csv, json, os, subprocess, sys, tempfile
from concurrent.futures import ProcessPoolExecutor
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
TP = os.path.dirname(HERE)
sys.path.insert(0, TP)
import bare as B                                                     # noqa: E402
import stream as S                                                   # noqa: E402

EXE = os.path.join(HERE, "pimtrace_es")
CFG = S.CFG
RES = os.path.join(HERE, "results")


def cmds(filters, steps, k=14, pw="post", inner=0, base=0):
    if base:
        return B.cmds(filters, steps)
    multi = len(filters) > 1
    out = [] if multi else [("PWGB", 0, 0, 1, "")]
    rows = [B.COL[f[0]][1] for f in filters]
    pre_pwgb = False                                       # the step's first PWGB was already sent (pw = pre / mid)
    for s in range(steps):
        for i, (col, *_) in enumerate(filters):
            _, base_row, w0, nw, _ = B.COL[col]
            if multi and not (i == 0 and pre_pwgb):
                out.append(("PWGB", 0, 0, 1, ""))
            out.append(("PCMP", base_row + s, w0, nw, ""))
            nxt = i + 1 < len(filters)
            if inner and nxt and rows[i + 1] != rows[i]:   # row change inside the step, scheduled before the PWGB
                out.append(("PREA", 0, 0, 1, ""))
                out.append(("ACTAB", rows[i + 1] + s, 0, 1, ""))
        pre_pwgb = False
        if s + 1 == steps:
            out.append(("PRD", 0, 0, B.BANKS, "bitmap"))
            continue
        if multi and pw == "pre":
            out.append(("PWGB", 0, 0, 1, ""))
            pre_pwgb = True
        out.append(("PREA", 0, 0, 1, ""))
        if multi and pw == "mid":
            out.append(("PWGB", 0, 0, 1, ""))
            pre_pwgb = True
        if k:
            out.append(("PRD", 0, 0, k, "bitmap"))
        out.append(("ACTAB", rows[0] + s + 1, 0, 1, ""))
        if B.BANKS - k:
            out.append(("PRD", 0, 0, B.BANKS - k, "bitmap"))
    return out


def simulate(c, trace=False):
    fd, path = tempfile.mkstemp(suffix=".pim")
    with os.fdopen(fd, "w") as f:
        for name, row, col, n, _ in c:
            if name == "PREA":
                f.write("PREA\n")
            elif name == "ACTAB":
                f.write(f"ACTAB {row}\n")
            elif name in ("PRD", "PWGB"):
                f.write(f"{name} {n}\n")
            else:
                f.write(f"{name} {row} {col} {n}\n")
    tr = path + ".tr"
    try:
        out = subprocess.run([EXE, CFG, path] + ([tr] if trace else []), capture_output=True, text=True,
                             check=True).stdout
        kv = dict(t.split("=", 1) for t in out.split())
        iss = np.loadtxt(tr, dtype=np.int64) if trace else None
    finally:
        os.remove(path)
        if os.path.exists(tr):
            os.remove(tr)
    return int(kv["cycles"]), int(kv["cmds"]), float(kv["time_us"]), iss


def checks(c, iss):
    """From the issue cycles: (min gap last PCMP of a step -> first PRD of its bitmap, min gap last PRD of a step ->
    first PCMP of the next step, i.e. the mask is read out before the next SET overwrites M)."""
    idx, pos = [], 0
    for x in c:
        idx.append(pos)
        pos += x[3]
    assert pos == len(iss)
    g1, g2, last_pcmp, last_prd, want_pcmp = [], [], None, None, False
    for x, i0 in zip(c, idx):
        if x[0] == "PCMP":
            if want_pcmp:
                g2.append(int(iss[i0] - last_prd))
                want_pcmp = False
            last_pcmp = iss[i0 + x[3] - 1]
        elif x[0] == "PRD":
            if last_pcmp is not None:
                g1.append(int(iss[i0] - last_pcmp))
                last_pcmp = None
            last_prd = iss[i0 + x[3] - 1]
            want_pcmp = True
    return min(g1), min(g2)


def job(a):
    ch, steps, filters, kw = a
    c = cmds(filters, steps, **kw)
    cyc, n, us, iss = simulate(c, trace=True)
    g1, g2 = checks(c, iss)
    return dict(channel=ch, steps=steps, cmds=n, cycles=cyc, scan_us=us, min_pcmp_to_prd=g1, min_prd_to_next_pcmp=g2)


def tag(kw):
    if kw.get("base"):
        return "base"
    return f"k{kw['k']}_{kw['pw']}_i{kw['inner']}"


def run(q, kw, sf=10, jobs=24):
    filters, expect = B.plan(q, sf)
    M = B.bitmap(filters, sf)
    n = len(M)
    assert int(M.sum()) == expect, (int(M.sum()), expect)               # functional model unchanged
    G = -(-n // B.GROUP)
    steps = [len(range(ch, G, B.CH)) for ch in range(B.CH)]
    with ProcessPoolExecutor(jobs) as ex:
        res = list(ex.map(job, [(ch, steps[ch], filters, kw) for ch in range(B.CH)]))
    t = tag(kw)
    with open(os.path.join(RES, f"es_q{q}_{t}_raw_sf{sf}.csv"), "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(res[0]))
        w.writeheader()
        w.writerows(res)
    slow = max(res, key=lambda r: r["cycles"])
    bb = json.load(open(os.path.join(TP, "results", f"bb_q{q}_sf{sf}.json")))
    summ = dict(q=q, sf=sf, variant=t, **kw, n=n, selected=int(M.sum()), groups=G, steps_max=max(steps),
                rows_per_step=len({B.COL[f[0]][1] for f in filters}), scan_ms=slow["scan_us"] / 1e3,
                slowest_channel=slow["channel"], tck_per_step=slow["cycles"] / slow["steps"],
                min_pcmp_to_prd_tck=min(r["min_pcmp_to_prd"] for r in res),
                min_prd_to_next_pcmp_tck=min(r["min_prd_to_next_pcmp"] for r in res),
                bb_scan_ms=bb["scan_ms"], bb_tck_per_step=bb["tck_per_step"],
                bitmap_matches_bb=bool(bb["selected"] == int(M.sum())), functional_ok=True,
                read_latency_tck=S.READ_LAT)
    json.dump(summ, open(os.path.join(RES, f"es_q{q}_{t}_sf{sf}.json"), "w"), indent=1)
    return summ


def sweep(q, sf=10):
    filters, _ = B.plan(q, sf)
    n = len(B.bitmap(filters, sf))
    steps = len(range(0, -(-n // B.GROUP), B.CH))
    kws = [dict(base=1)] + [dict(k=k, pw="post", inner=0) for k in range(17)]
    with ProcessPoolExecutor(18) as ex:
        out = list(ex.map(job, [(0, steps, filters, kw) for kw in kws]))
    return [dict(variant=tag(kw), tck_per_step=r["cycles"] / steps, **{k: r[k] for k in ("min_pcmp_to_prd",
                                                                                         "min_prd_to_next_pcmp")})
            for kw, r in zip(kws, out)]


def main():
    a = sys.argv[1:]
    if a[0] == "sweep":
        q = int(a[1])
        r = sweep(q, int(a[2]) if len(a) > 2 else 10)
        json.dump(r, open(os.path.join(RES, f"sweep_k_q{q}.json"), "w"), indent=1)
        for x in r:
            print(q, x)
        return
    q = int(a[1])
    kw = dict(k=int(a[2]) if len(a) > 2 else 14, pw=a[3] if len(a) > 3 else "post",
              inner=int(a[4]) if len(a) > 4 else 0)
    if len(a) > 5 and int(a[5]):
        kw = dict(base=1)
    sf = int(a[6]) if len(a) > 6 else 10
    jobs = int(a[7]) if len(a) > 7 else 24
    print(json.dumps(run(q, kw, sf, jobs)))


if __name__ == "__main__":
    main()
