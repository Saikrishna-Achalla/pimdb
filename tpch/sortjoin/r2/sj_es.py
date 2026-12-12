#!/usr/bin/env python3
"""Early row switch on the sorted-key join scans (round 2).

Combines tpch/sortjoin's command plans with per-command data dependencies (sj.step_cmds / sj.stream, simulator
sim/pimdep) and tpch/levels' early row switch (explicit PREA / ACTAB lines, simulator pimtrace_es). New simulator
front end: r2/sim/pimdep_es (pimdep + PREA / ACTAB lines). Only the order of commands changes; the commands, the PU
and the bitmap are the same as in tpch/sortjoin.

At the end of every step but the last, the trailing PRD x16 (mask read of the 16 banks) becomes

    PREA ; PRD x k ; ACTAB <first row of the next step> ; PRD x (16 - k)

PRD reads the PU's mask register, not the array, so it can run while the banks precharge / activate (circuit check in
tpch/levels/rtl). The in-order queue keeps every PRD ahead of the next step's first PU command that writes M
(checked on the issue trace: `min_prd_to_next_m`).

Hill-climb knobs (all controller scheduling, no hardware):
  k        PRDs between PREA and ACTAB
  wpos     'keep' : the next step's window PWGBs stay where sj.stream put them (after this step's array commands)
           'gap'  : the window PWGBs that sj.stream put after the step's LAST array command move into the
                    PREA .. ACTAB gap (they only write the global buffer)
"""
import os, subprocess, sys, tempfile
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
SJD = os.path.dirname(HERE)
sys.path.insert(0, SJD)
import sj  # noqa: E402

EXE = os.path.join(HERE, "sim", "pimdep_es")
PU_SLOT = 4                     # tCK, one PU command slot


def first_row(st):
    for c in st:
        if c[0] in ("PCMP", "PALU"):
            return c[1]
    return None


def stream_es(ops, tiles, base_row, steps, variant, k=14, wpos="keep", early=True):
    """-> lines (name, row, col, n, dep) for pimdep_es; dep = (back, lat) or None."""
    per_step = sj.stream(ops, tiles, base_row, steps, variant, items=True)
    # a PU command after a mid-step PRD (a plan that reads M twice per step) waits one PU slot (4 tCK) after the
    # last PRD, so it cannot overwrite M before the PRD data left the PU (hazard rule; not needed at step ends, where
    # the row switch puts >= 27 tCK in between)
    for s, st in enumerate(per_step):
        for i in range(len(st) - 1):
            if st[i][0] == "PRD":
                j = next((j for j in range(i + 1, len(st)) if st[j][0] in ("PCMP", "PALU")), None)
                if j is not None and st[j][4] is None:
                    st[i][3] = ("prd", s, i)
                    st[j][4] = ("prd", s, i)
    if early:
        for s in range(steps - 1):
            st = per_step[s]
            assert st[-1][0] == "PRD"
            st.pop()
            nxt_row = first_row(per_step[s + 1])
            moved = []
            if wpos == "gap":                              # window PWGBs after the last array command
                last_arr = max(i for i, c in enumerate(st) if c[0] in ("PCMP", "PALU"))
                tail = st[last_arr + 1:]
                if tail and all(c[0] == "PWGB" and c[3] and c[3][0] == "wr" for c in tail):
                    moved = tail
                    del st[last_arr + 1:]
            st.append(["PREA", 0, 0, None, None, ("PREA",)])
            st.extend(moved)
            if k:
                st.append(["PRD", 0, 0, None, None, ("PRD", k)])
            st.append(["ACTAB", nxt_row, 0, None, None, ("ACTAB",)])
            if sj.BANKS - k:
                st.append(["PRD", 0, 0, None, None, ("PRD", sj.BANKS - k)])
    lines, where, g = [], {}, 0
    for st in per_step:
        for name, row, col, tag, need, real in st:
            n = (real[1] if (name == "PRD" and real and len(real) > 1) else sj.BANKS) if name == "PRD" else 1
            dep = None
            if need is not None and need in where and not variant.get("nodep"):
                dep = (g - where[need], PU_SLOT if need[0] == "prd" else sj.GB_LAT)
            if tag is not None:
                where[tag] = g + n - 1 if tag[0] == "prd" else g
            l = lines[-1] if lines else None
            if dep is None and l is not None and l[0] == name and name not in ("PREA", "ACTAB") and \
                    (name in ("PWGB", "PRD") or (l[1] == row and l[2] + l[3] == col)):
                lines[-1] = (l[0], l[1], l[2], l[3] + n, l[4])
                g += n
                continue
            lines.append((name, row, col, n, dep))
            g += n
    return lines


def simulate(lines, cfg=sj.CFG_BASE, trace=False):
    fd, path = tempfile.mkstemp(suffix=".pim", dir=os.environ.get("SJ_TMP"))
    with os.fdopen(fd, "w") as f:
        for name, row, col, n, dep in lines:
            d = f" @ {dep[0]} {dep[1]}" if dep else ""
            if name == "PREA":
                f.write(f"PREA{d}\n")
            elif name == "ACTAB":
                f.write(f"ACTAB {row}{d}\n")
            elif name in ("PRD", "PWGB"):
                f.write(f"{name} {n}{d}\n")
            else:
                f.write(f"{name} {row} {col} {n}{d}\n")
    tr = path + ".tr" if trace else None
    try:
        out = subprocess.run([EXE, cfg, path] + ([tr] if tr else []), capture_output=True, text=True,
                             check=True).stdout
        kv = dict(t.split("=", 1) for t in out.split())
        iss = np.loadtxt(tr, dtype=np.int64) if tr else None
    finally:
        os.remove(path)
        if tr and os.path.exists(tr):
            os.remove(tr)
    return int(kv["cycles"]), int(kv["cmds"]), float(kv["time_us"]), iss


def check_trace(lines, iss):
    """From the issue cycles, per step boundary: (a) gap last PU command (PCMP / PALU) -> first PRD of the step's
    mask (>= nPULAT = 2 tCK), (b) gap last PRD of a step -> next PU command (> 0: the mask is read out before the
    next step's first command, which may overwrite M). Returns (min a, min b)."""
    g, a, b = 0, [], []
    last_pu, last_prd, want = None, None, False
    for name, row, col, n, dep in lines:
        if name in ("PCMP", "PALU"):
            if want:
                b.append(int(iss[g] - last_prd))
                want = False
            last_pu = iss[g + n - 1]
        elif name == "PRD":
            if last_pu is not None:
                a.append(int(iss[g] - last_pu))
                last_pu = None
            last_prd = iss[g + n - 1]
            want = True
        g += n
    assert g == len(iss)
    return (min(a) if a else None), (min(b) if b else None)


def channel_job(a):
    ch, steps, ops, tiles, base_row, variant, cfg, es = a
    lines = stream_es(sj.prepare(ops, variant, tiles), tiles, base_row, steps, variant, **es)
    cyc, n, us, iss = simulate(lines, cfg, trace=True)
    ga, gb = check_trace(lines, iss)
    return dict(channel=ch, steps=steps, cmds=n, cycles=cyc, scan_us=us, min_pu_to_prd=ga, min_prd_to_next_pu=gb)


def sim_scan(ops, table, n, variant, es, cfg=sj.CFG_BASE, jobs=24, steps=None, channels=None):
    """As sj.sim_scan, with the early-switch stream. es: dict(k=, wpos=, early=). channels: subset (sweeps)."""
    from concurrent.futures import ProcessPoolExecutor
    tiles, ntiles = sj.tiles_for(table, variant)
    steps_all, G = sj.steps_per_channel(n)
    steps = steps_all if steps is None else steps
    base_row = [t * max(steps_all) for t in range(ntiles)]
    chs = list(range(sj.CH)) if channels is None else channels
    with ProcessPoolExecutor(min(jobs, len(chs))) as ex:
        res = list(ex.map(channel_job, [(ch, steps[ch], ops, tiles, base_row, variant, cfg, es) for ch in chs]))
    slow = max(res, key=lambda r: r["cycles"])
    return dict(scan_ms=slow["scan_us"] / 1e3, slowest_channel=slow["channel"], steps_max=max(steps), groups=G,
                tck_per_step=slow["cycles"] / max(1, slow["steps"]), cmds=slow["cmds"],
                min_pu_to_prd=min(r["min_pu_to_prd"] for r in res if r["min_pu_to_prd"] is not None),
                min_prd_to_next_pu=min((r["min_prd_to_next_pu"] for r in res if r["min_prd_to_next_pu"] is not None),
                                       default=None),
                channels=res)
