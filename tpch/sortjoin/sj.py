#!/usr/bin/env python3
"""Shared code of the sorted-key join (notes/26 section 4, B + A) on the per-bank PU: layout, record dealing, windows,
functional model of the bank, per-step command plans and the Ramulator runs.

Terms used in the code (plain meanings):
  step     one DRAM row of all 16 banks of one channel = 4,096 records (256 per bank); group g -> channel g mod 24.
  dealing  record i of a group (0..4095) goes to bank (i // L) % 16, bank-local index k = (i // (16 L)) * L + i % L,
           L = run length (32 by default). Mask bit k of a bank = bank-local record k.
  rank     dense row number of the dimension row (orders 0..15 M-1 in o_orderkey order, part 0..2 M-1).
  low byte the 1-byte column rank & 255 stored with the fact table (olow on lineitem, plow on partsupp).
  window   the 256 bits of the dimension's result set S for ranks base .. base+255, bit for rank k at position
           k mod 256; one per 8-bit column word (8 per step); base = rank of the first record of the 512 records
           under that word.
"""
import json, os, subprocess, tempfile
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
PARQ = os.path.join(ROOT, "sirius", "test_datasets", "tpch_parquet_sf10")
CACHE = os.path.join(HERE, "cache")
RES = os.path.join(HERE, "results")
BIN = os.path.join(ROOT, "tpch", "cache", "bin_sf10")
EXE = os.path.join(HERE, "sim", "pimdep")             # pimtrace + data dependencies (sim/pimdep.cpp)
CFG_BASE = os.path.join(ROOT, "join", "pim", "configs", "gddr7pim_1ch.yaml")

CH, BANKS, T = 24, 16, 256
GROUP = BANKS * T                      # 4,096 records per step
TCK_NS = 0.571
READ_LAT = 27                          # tCK, last PRD -> data at the GPU (tpch/stream.py)
SWITCH_MS = 2 * 150e-6                 # two mode switches, 150 ns each (memory: always added)
TMIN = {8: -128, 16: -32768, 32: -2 ** 31}
TMAX = {8: 127, 16: 32767, 32: 2 ** 31 - 1}


def duck():
    import duckdb
    c = duckdb.connect()
    c.execute("set threads=24")
    for t in ("lineitem", "orders", "customer", "supplier", "part", "partsupp", "nation", "region"):
        c.execute(f"create view {t} as select * from read_parquet('{PARQ}/{t}/*.parquet')")
    return c


# ---------------------------------------------------------------- layout (schema only)
# Columns per table as stored in the bank: (name, bits, type family). Packing rule (no query knowledge): keep the
# schema order, group columns of the same SQL type family (families in order of first appearance), place each column
# first-fit into 64-word rows at a word address that is a multiple of its width in words (rtl F5).
SCHEMA = {
    "lineitem": [("olow", 8, "key"), ("partkey", 32, "key"), ("suppkey", 32, "key"), ("linenumber", 8, "int"),
                 ("qty", 8, "dec"), ("price", 32, "dec"), ("disc", 8, "dec"), ("tax", 8, "dec"),
                 ("rf", 8, "char"), ("ls", 8, "char"), ("ship", 16, "date"), ("commit", 16, "date"),
                 ("receipt", 16, "date"), ("instruct", 8, "char"), ("mode", 8, "char")],
    # denormalized reference (timing only): lineitem + copied dimension codes, appended as their own family
    "lineitem_dn": None,
    "orders": [("custkey", 32, "key"), ("clow", 8, "key"), ("status", 8, "char"), ("totalprice", 32, "dec"),
               ("odate", 16, "date"), ("prio", 8, "char"), ("shipprio", 8, "int")],
    "customer": [("nation", 8, "key"), ("acctbal", 32, "dec"), ("segment", 8, "char")],
    "partsupp": [("plow", 8, "key"), ("suppkey", 32, "key"), ("availqty", 16, "int"), ("supplycost", 32, "dec")],
}


SCHEMA["lineitem_dn"] = SCHEMA["lineitem"] + [("o_odate", 16, "copy"), ("o_status", 8, "copy"),
                                               ("c_segment", 8, "copy"), ("c_nation", 8, "copy"),
                                               ("s_nation", 8, "copy"), ("p_type", 8, "copy")]


def pack(table):
    """-> {column: (tile, first word, words, bits)}"""
    cols = SCHEMA[table]
    fams = []
    for _, _, f in cols:
        if f not in fams:
            fams.append(f)
    order = [c for f in fams for c in cols if c[2] == f]
    rows, out = [], {}
    for name, bits, _ in order:
        nw = bits                       # words per row for 256 records of `bits` bits = bits * 256 / 8 / 32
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


def steps_per_channel(n):
    G = -(-n // GROUP)
    return [len(range(ch, G, CH)) for ch in range(CH)], G


# ---------------------------------------------------------------- dealing
def bank_index(n_pad, L=32):
    """For records 0..n_pad-1 (n_pad multiple of 4,096): (group, bank, bank-local index k)."""
    r = np.arange(n_pad, dtype=np.int64)
    g, i = r // GROUP, r % GROUP
    return g, (i // L) % BANKS, (i // (BANKS * L)) * L + i % L


def place(rank, block=512, span=256):
    """Loader rule: records in fact order; a block of `block` records may cover at most `span` ranks; if the next
    record would exceed it, the block is padded and a new block starts. Returns (position of each record, number of
    padded positions, blocks). On SF10 lineitem / partsupp nothing is padded (checked by the caller)."""
    n = len(rank)
    pos = np.empty(n, np.int64)
    i, p, pads = 0, 0, 0
    # fast path: check all fixed blocks at once
    nb = -(-n // block)
    first = rank[np.arange(nb) * block]
    last = rank[np.minimum(np.arange(nb) * block + block - 1, n - 1)]
    if (last - first < span).all():
        return np.arange(n, dtype=np.int64), 0, nb
    while i < n:                                            # general path (used only if some block is too wide)
        j = min(i + block, n)
        lim = int(np.searchsorted(rank[i:j], rank[i] + span, side="left"))
        pos[i:i + lim] = p + np.arange(lim)
        pads += block - lim if i + lim < n else 0
        i += lim
        p += block
    return pos, pads, -(-p // block)


def span_stats(rank, block):
    nb = len(rank) // block
    r = rank[:nb * block].reshape(nb, block)
    distinct = 1 + (np.diff(r, axis=1) != 0).sum(axis=1)
    sp = r[:, -1] - r[:, 0] + 1
    return dict(block=block, blocks=int(nb), distinct_mean=float(distinct.mean()), distinct_max=int(distinct.max()),
                span_mean=float(sp.mean()), span_max=int(sp.max()), over_256=int((sp > 256).sum()))


def windows(rank_pad, S, block=512):
    """Controller windows: one 256-bit word per block of `block` records (padded positions have rank -1).
    Returns (base per block, bool windows [blocks, 256])."""
    nb = len(rank_pad) // block
    r = rank_pad.reshape(nb, block)
    valid = r >= 0
    base = np.where(valid.any(axis=1), r[np.arange(nb), valid.argmax(axis=1)], 0).astype(np.int64)
    hi = np.where(valid, r, -1).max(axis=1)
    assert (hi - base < 256).all(), "window span rule broken"
    p = np.arange(256, dtype=np.int64)
    W = np.zeros((nb, 256), bool)
    M = len(S)
    for a in range(0, nb, 8192):                              # chunks keep memory small
        b = base[a:a + 8192, None]
        k = b + ((p[None, :] - b) % 256)
        ok = k < M
        W[a:a + 8192] = np.where(ok, S[np.minimum(k, M - 1)], False)
    return base, W


def window_words(W):
    """bool [blocks, 256] -> uint8 [blocks, 32] (bit p of the window = bit p % 8 of byte p // 8, little endian)."""
    return np.packbits(W, axis=1, bitorder="little")


# ---------------------------------------------------------------- functional model of the bank (per record)
def run_plan(ops, cols, wins, low):
    """Per-record bank result of a plan. ops: list of dicts (see plan_* in queries.py). cols: {name: array} in
    record order (padded); wins: {stream: bool [blocks, 256]}; low: low-byte column. Returns M (bool per record).
    PSEL uses the windows exactly as the controller sends them: bit = window[record // 512][low byte]."""
    M = M1 = None
    blk = np.arange(len(low)) // 512
    for op in ops:
        k = op["k"]
        if k == "PCMP":
            x = cols[op["col"]]
            bits = op["bits"]
            lo = TMIN[bits] if op.get("lo") is None else op["lo"]
            hi = TMAX[bits] if op.get("hi") is None else op["hi"]
            R = (x >= lo) & (x <= hi)
            if op.get("inv"):
                R = ~R
        elif k == "PRD":
            continue
        elif k == "PSEL":
            R = wins[op["win"]][blk, low.astype(np.int64)]
            if op.get("inv"):
                R = ~R
        elif k == "PCC":                                     # X op V, cc = (L, E, G)
            x, v = cols[op["x"]], cols[op["v"]]
            L, E, G = op["cc"]
            R = ((L & (x < v)) | (E & (x == v)) | (G & (x > v))).astype(bool)
        elif k == "PMC":                                     # dst = op(dst, src ^ inv)
            z = np.zeros(len(low), bool)
            src = {"M": M if M is not None else z, "M1": M1 if M1 is not None else z}[op["src"]]
            src = ~src if op.get("inv") else src
            old = (M if op["dst"] == "M" else M1)
            old = z if old is None else old
            new = src if op["op"] == "SET" else (old & src if op["op"] == "AND" else old | src)
            if op["dst"] == "M":
                M = new
            else:
                M1 = new
            continue
        else:
            raise ValueError(k)
        mop = op["mop"]
        M = R if mop == "SET" else (M & R if mop == "AND" else M | R)
    return M.astype(bool)


# ---------------------------------------------------------------- command plans (per step)
def prepare(ops, variant, tiles=None):
    """Planner rewrites that keep the result: 'ones' starts the step with PMC M <- M OR ~M (all ones) so every op can
    be an AND with one shared config; 'direct_mix' puts the PSEL right before a PCMP-AND op of the same pass."""
    ops = [dict(o) for o in ops]
    if variant.get("ones") and ops and ops[0]["k"] != "PMC":
        ops[0]["mop"] = "AND" if ops[0]["mop"] == "SET" else ops[0]["mop"]
        assert ops[0]["mop"] == "AND"
        ops = [dict(k="PMC", dst="M", src="M", inv=1, op="OR")] + ops
    if variant.get("wmode") == "direct_mix" and tiles is not None:
        # with 'ones' every op of a pass is an AND: move each PSEL right before a PCMP-AND op of its pass whose row
        # holds a copy of the low byte, so step_cmds can interleave the two (no PMC / SET op in between)
        def tile(col):
            return tiles[col][0]
        i = 0
        while i < len(ops):
            o = ops[i]
            if o["k"] == "PSEL" and o["mop"] == "AND" and not o.get("inv") and not o.get("_moved"):
                lc = o.get("lowcol", "olow")
                lt = {tiles[c][0] for c in tiles if c == lc or c.startswith(lc + "@")}
                cand = [j for j, p in enumerate(ops) if p["k"] == "PCMP" and p["mop"] == "AND" and not p.get("inv")
                        and tile(p["col"]) in lt
                        and all(ops[m]["k"] != "PMC" and ops[m].get("mop") != "SET"
                                for m in range(min(i, j), max(i, j) + 1) if m != i)]
                o["_moved"] = True
                if cand:
                    p = ops.pop(i)
                    j = cand[-1] - 1 if cand[-1] > i else cand[-1]
                    ops.insert(j, p)
                    i = 0
                    continue
            i += 1
    return ops


GB_LAT = 8          # tCK: a PWGB's data reaches the global buffer nWL + nBL = 6 + 2 after the command (GDDR7 preset)
# A PWGB that loads PU registers (word 0: bounds + config; with the direct-V flag: V) acts when its data arrives
# (GB_LAT); the next command that uses the register waits GB_LAT (a dependency in the stream). The previous command
# has already used the old value by then, so no other spacing is needed.


def step_cmds(ops, tiles, base_row, s, variant):
    """Commands of step s: list of [name, row, col, tag, need]. tag names a producer (a PWGB), need names the
    producer the command must wait for (GB_LAT after its issue). variant keys:
      wmode  'inter'  : per word PWGB(window) ; PLD_GB ; PSEL
             'batch'  : 8 x PWGB(window -> GB words 1..8) first, then 8 x (PLD_GB ; PSEL)
             'spread' : as batch, but the 8 window PWGBs of step s+1 are slotted between the array commands of
                        step s (GB words 1-8 / 9-16 used alternately); a PWGB fits in the 4-tCK gap between two
                        commands to the same banks, so it costs no time when there are enough array commands
             'direct' : per word PWGB(window, decoder flag: also loads V) ; PSEL              (hardware variant)
             'direct_mix': as direct, with the PSELs interleaved with the words of the PCMP-AND op that follows
                           (same config: AND, no invert) to cover the GB data latency        (hardware variant)
      lanes  32 (8-bit low byte) or 8 (8-lane set-select on a 32-bit rank column; hardware variant)
      cfg_skip  True: no config PWGB before a PSEL / PCC when the config register already serves it
    ops must have gone through prepare(). Simulator mapping: PCMP, PSEL, PCC, PLD_ROW -> PCMP (array read of the
    open row); PLD_GB, PMC -> PALU on the open row (notes/22 item 11); PWGB -> PWGB (column + data bus, timed as
    WR); PRD -> PRD (16 per item)."""
    out = []
    cur_row = [None]
    cfg = [None]                     # (size bits, inv, mop) held by the config register (sgn is always 1 here)
    wmode = variant.get("wmode", "inter")
    cfg_skip = variant.get("cfg_skip", False)
    lanes = variant.get("lanes", 32)
    ncfg = [0]

    def row_of(col):
        t, w0, nw, _ = tiles[col]
        return base_row[t] + s, w0, nw

    def cfg_pwgb(real):
        ncfg[0] += 1
        tag = ("c", s, ncfg[0])
        out.append(["PWGB", 0, 0, tag, None, real])
        return tag

    cur_cfg_tag = [None]

    def need_cfg(size, inv, mop):
        h = cfg[0]
        ok = cfg_skip and h is not None and h[2] == mop and (inv is None or h[1] == inv) and \
            (size is None or h[0] == size)
        if not ok:
            cur_cfg_tag[0] = cfg_pwgb(("CFG", None, None, size if size is not None else 8, inv or 0, mop))
            cfg[0] = (size if size is not None else 8, inv or 0, mop)
            return cur_cfg_tag[0]
        return None

    def arr(name, row, col, need=None, real=None):
        out.append([name, row, col, None, need, real])

    i = 0
    while i < len(ops):
        op = ops[i]
        k = op["k"]
        if k == "PCMP":
            row, w0, nw = row_of(op["col"])
            t = cfg_pwgb(("CFG", op.get("lo"), op.get("hi"), op["bits"], op.get("inv", 0), op["mop"]))  # always
            cfg[0] = (op["bits"], op.get("inv", 0), op["mop"])
            for j in range(nw):
                arr("PCMP", row, w0 + j, t if j == 0 else None, ("PCMP", op["col"]))
            cur_row[0] = row
        elif k == "PSEL":
            col = op.get("lowcol", "olow") if lanes == 32 else "orank32"
            copies = [c for c in tiles if c == col or c.startswith(col + "@")]
            if len(copies) > 1:                              # a copy of the low byte in the row that is open
                nxt_op = ops[i + 1] if i + 1 < len(ops) else None
                want = []
                if cur_row[0] is not None:
                    want.append(cur_row[0])
                if nxt_op is not None and nxt_op["k"] in ("PCMP", "PCC"):
                    want.append(row_of(nxt_op["col"] if nxt_op["k"] == "PCMP" else nxt_op["x"])[0])
                for w in want:
                    hit = [c for c in copies if row_of(c)[0] == w]
                    if hit:
                        col = hit[0]
                        break
            row, w0, nw = row_of(col)
            cur_row[0] = row
            nwin = variant.get("nwin", 8)                    # windows per step (one per 512-record block)
            per = nw // nwin                                 # PSELs per window (1 with 32 lanes, 4 with 8 lanes)
            nxt = ops[i + 1] if i + 1 < len(ops) else None
            mix = wmode == "direct_mix" and nxt is not None and nxt["k"] == "PCMP" and nxt["mop"] == "AND" \
                and not nxt.get("inv") and op["mop"] == "AND" and not op.get("inv") and lanes == 32 \
                and row_of(nxt["col"])[0] == row
            # PSEL forces the 8-bit geometry; with mix the partner's bounds PWGB sets the config (AND, no invert)
            t = None if mix else need_cfg(None if lanes == 32 else 32, op.get("inv", 0), op["mop"])

            def sel(j, first_need=None):
                for q in range(per):
                    arr("PCMP", row, w0 + j * per + q, first_need if q == 0 else None, ("PSEL", col))
            # window PWGB tags: "wr" = may be moved into step s-1 by stream() (GB words 1-16 used alternately)
            spread = wmode in ("spread", "direct_mix")
            wt = lambda j: ("wr" if spread and not mix else "w", s, op["win"], j)
            win = lambda j: ["PWGB", 0, 0, wt(j), None, ("WIN", op["win"], j, "direct" if wt(j)[0] == "w" and
                                                                     wmode in ("direct", "direct_mix") else "gb")]
            if wmode in ("inter", "batch", "spread") or (wmode == "direct_mix" and not mix):
                # PLD_GB path (with the flag the planner still uses it when no same-row partner hides the latency)
                if wmode != "inter":
                    out.extend(win(j) for j in range(nwin))
                for j in range(nwin):
                    if wmode == "inter":
                        out.append(win(j))
                    arr("PALU", row, w0 + j * per, wt(j), ("PLDGB", op["win"], j))           # PLD_GB
                    sel(j, t if j == 0 else None)
                    t = None
            elif mix:
                r2, v0, n2 = row_of(nxt["col"])
                tb = cfg_pwgb(("CFG", nxt.get("lo"), nxt.get("hi"), nxt["bits"], 0, "AND"))  # partner's bounds,
                cfg[0] = (nxt["bits"], 0, "AND")                                           # its config serves PSEL
                pc = [("PCMP", r2, v0 + j, None, ("PCMP", nxt["col"])) for j in range(n2)]
                per_win = -(-len(pc) // nwin)
                first = True
                for j in range(nwin):
                    out.append(win(j))
                    for c in pc[j * per_win:(j + 1) * per_win]:
                        arr(c[0], c[1], c[2], tb if first else None, c[4])
                        first = False
                    sel(j, wt(j))
                for c in pc[nwin * per_win:]:
                    arr(*c)
                cur_row[0] = r2
                i += 1
            else:                                            # direct
                for j in range(nwin):
                    out.append(win(j))
                    sel(j, wt(j))
        elif k == "PCC":
            rx, x0, nw = row_of(op["x"])
            rv, v0, _ = row_of(op["v"])
            t = need_cfg(op["bits"], None, op["mop"])
            for j in range(nw):
                arr("PCMP", rv, v0 + j, None, ("PLDROW", op["v"]))                       # PLD_ROW v_j
                arr("PCMP", rx, x0 + j, t if j == 0 else None, ("PCC", op["x"], op["cc"]))   # PCC x_j
            cur_row[0] = rx
        elif k == "PRD":
            out.append(["PRD", 0, 0, None, None, ("PRD",)])
        elif k == "PMC":
            r = cur_row[0]
            if r is None:                                    # first command of the step: the next op's row
                nx = ops[i + 1] if i + 1 < len(ops) else None
                if nx is not None and nx["k"] == "PSEL":
                    lc = nx.get("lowcol", "olow") if lanes == 32 else "orank32"
                    nn = ops[i + 2] if i + 2 < len(ops) else None
                    if nn is not None and nn["k"] in ("PCMP", "PCC"):
                        rn = row_of(nn["col"] if nn["k"] == "PCMP" else nn["x"])[0]
                        if any(row_of(c)[0] == rn for c in tiles if c == lc or c.startswith(lc + "@")):
                            lc = None
                            r = rn
                    if lc is not None:
                        r = row_of(lc)[0]
                elif nx is not None and nx["k"] in ("PCMP", "PCC"):
                    r = row_of(nx["col"] if nx["k"] == "PCMP" else nx["x"])[0]
                else:
                    r = base_row[0] + s
            arr("PALU", r, 0, None, ("PMC", op["dst"], op["src"], op.get("inv", 0), op["op"]))
        i += 1
    out.append(["PRD", 0, 0, None, None, ("PRD",)])
    return out


def stream(ops, tiles, base_row, steps, variant, items=False):
    """All steps of one channel, with 'spread' window placement and dependencies resolved -> pimtrace lines
    (name, row, col, n, dep) with dep = (back, lat) or None."""
    per_step = [step_cmds(ops, tiles, base_row, s, variant) for s in range(steps)]
    if variant.get("wmode") in ("spread", "direct_mix"):
        wins = [[c for c in st if c[3] and c[3][0] == "wr"] for st in per_step]
        per_step = [[c for c in st if not (c[3] and c[3][0] == "wr")] for st in per_step]
        for s in range(steps):
            nxt = wins[s + 1] if s + 1 < steps else []
            st = per_step[s]
            if s == 0:
                st[0:0] = wins[0]
            # slot the next step's windows after the array commands of this step, evenly
            arrays = [i for i, c in enumerate(st) if c[0] in ("PCMP", "PALU")]
            if nxt:
                pos = [arrays[min(len(arrays) - 1, j)] for j in range(len(nxt))]   # one after each, front-loaded
                for j in reversed(range(len(nxt))):
                    st.insert(pos[j] + 1, nxt[j])
    if items:
        return per_step
    lines, where, g = [], {}, 0
    for st in per_step:
        for name, row, col, tag, need, _ in st:
            n = BANKS if name == "PRD" else 1
            dep = None
            if isinstance(need, tuple) and need[0] == "prev":
                if lines and lines[-1][0] != "PWGB" and lines[-1][0] != "PRD":
                    dep = (1, need[1])                       # 1 back = the last command of the previous line
            elif need is not None and need in where and not variant.get("nodep"):
                dep = (g - where[need], GB_LAT)
            if tag is not None:
                where[tag] = g
            l = lines[-1] if lines else None
            if dep is None and l is not None and l[0] == name and \
                    (name in ("PWGB", "PRD") or (l[1] == row and l[2] + l[3] == col)):
                lines[-1] = (l[0], l[1], l[2], l[3] + n, l[4])
                g += n
                continue
            lines.append((name, row, col, n, dep))
            g += n
    return lines


def count_cmds(cmds):
    c = {}
    for x in cmds:
        c[x[0]] = c.get(x[0], 0) + (BANKS if x[0] == "PRD" else 1)
    return c


def simulate(lines, cfg=CFG_BASE, trace=False):
    fd, path = tempfile.mkstemp(suffix=".pim", dir=os.environ.get("SJ_TMP"))
    with os.fdopen(fd, "w") as f:
        for name, row, col, n, dep in lines:
            d = f" @ {dep[0]} {dep[1]}" if dep else ""
            f.write(f"{name} {n}{d}\n" if name in ("PRD", "PWGB") else f"{name} {row} {col} {n}{d}\n")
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


def low_copies(table, tiles, ntiles):
    """Layout rule (schema only): every tile with a free 8-word slot also stores a copy of the low-byte column."""
    low = {"lineitem": "olow", "partsupp": "plow", "orders": "clow"}.get(table)
    if low is None:
        return tiles
    used = [np.zeros(64, bool) for _ in range(ntiles)]
    for t, w0, nw, _ in tiles.values():
        used[t][w0:w0 + nw] = True
    out = dict(tiles)
    for t in range(ntiles):
        if t == tiles[low][0]:
            continue
        spot = next((w for w in range(0, 64, 8) if not used[t][w:w + 8].any()), None)
        if spot is not None:
            out[f"{low}@{t}"] = (t, spot, 8, 8)
            used[t][spot:spot + 8] = True
    return out


def tiles_for(table, variant):
    tiles, ntiles = pack(table)
    if variant.get("lowcopy"):
        tiles = low_copies(table, tiles, ntiles)
    if variant.get("lanes", 32) == 8:
        tiles = dict(tiles)
        tiles["orank32"] = tiles["partkey"] if table == "lineitem" else tiles["suppkey"]   # a 32-bit key column
    return tiles, ntiles


def channel_job(a):
    """(ch, steps, ops, tiles, base_row, variant, cfg) -> dict"""
    ch, steps, ops, tiles, base_row, variant, cfg = a
    lines = stream(prepare(ops, variant, tiles), tiles, base_row, steps, variant)
    cyc, n, us, _ = simulate(lines, cfg)
    return dict(channel=ch, steps=steps, cmds=n, cycles=cyc, scan_us=us)


def sim_scan(ops, table, n, variant, cfg=CFG_BASE, jobs=24, row_offset=0, steps=None):
    """Simulate one scan of `table` (n records) on 24 channels. Returns summary dict (slowest channel).
    steps: optional steps per channel (e.g. after skipping steps whose windows are all zero)."""
    from concurrent.futures import ProcessPoolExecutor
    tiles, ntiles = tiles_for(table, variant)
    steps_all, G = steps_per_channel(n)
    steps = steps_all if steps is None else steps
    base_row = [row_offset + t * max(steps_all) for t in range(ntiles)]
    with ProcessPoolExecutor(jobs) as ex:
        res = list(ex.map(channel_job, [(ch, steps[ch], ops, tiles, base_row, variant, cfg) for ch in range(CH)]))
    slow = max(res, key=lambda r: r["cycles"])
    c = step_cmds(prepare(ops, variant, tiles), tiles, base_row, 1, variant)
    per = count_cmds(c)
    seq = [x[1] for x in c if x[0] in ("PCMP", "PALU")]
    rows = sum(1 for i, r in enumerate(seq) if i == 0 or r != seq[i - 1])     # row openings per step
    return dict(scan_ms=slow["scan_us"] / 1e3, slowest_channel=slow["channel"], steps_max=max(steps), groups=G,
                tck_per_step=slow["cycles"] / slow["steps"], cmds_per_step=sum(per.values()), per_step=per,
                rows_per_step=rows, channels=res)


def pim_ms(scan_ms, phases=1):
    """End-to-end PIM time of one phase: scan + read latency of the last PRD + 2 mode switches (compose_bb.py)."""
    return scan_ms + phases * (READ_LAT * TCK_NS * 1e-6 + SWITCH_MS)


def bitmap_files(q, tag, M, g, b, k, n):
    """Write the bank result for the GPU side: record order (packbits, little) and PRD word order."""
    os.makedirs(BIN, exist_ok=True)
    rec = np.packbits(M[:n], bitorder="little")
    rec.tofile(os.path.join(BIN, f"sj_q{q}_{tag}.bin"))
    G = len(M) // GROUP
    words = np.zeros((G, BANKS, 256), bool)
    words[g, b, k] = M
    np.packbits(words.reshape(G * BANKS, 256), axis=1, bitorder="little").tofile(
        os.path.join(BIN, f"sj_q{q}_{tag}_prd.bin"))
