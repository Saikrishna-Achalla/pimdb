#!/usr/bin/env python3
"""Vectors for tb_sjchan.sv: the real command stream of one channel for a query and command variant (the same
stream sj.stream() gives Ramulator), with each bank's real row words (lineitem columns dealt in runs of 32), the
Global Buffer contents (real windows from cache/win_q<q>_<S>.npy) and the expected PRD words from the functional
model (sj.run_plan, per record), mapped to (group, bank, bank-local bit).

    gen_replay.py <q> <variant> <channel> [steps=all] [out=vec/q<q>_<variant>_ch<ch>]
Global Buffer words: 0 = bounds + config; windows of stream i, step s, word j -> 1 + 16 i + 8 (s % 2) + j (two sets,
so the next step's windows can be written while this step's are read); direct-V windows -> word 63.
"""
import json, os, sys
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
import sj  # noqa: E402
import queries as QD  # noqa: E402
import run as R  # noqa: E402

OPC = dict(NOP=0, PWGB=1, PCMP=2, PLD_ROW=3, PLD_GB=4, PCC=5, PSEL=6, PMC=7, PRD=8)
SIZE = {8: 0, 16: 1, 32: 2, 64: 3}
MOP = {"SET": 0, "AND": 1, "OR": 2}


def rep64(v, bits):
    v &= (1 << bits) - 1
    out = 0
    for i in range(64 // bits):
        out |= v << (i * bits)
    return out


def cfg_word(lo, hi, bits, inv, mop):
    lo = sj.TMIN[bits] if lo is None else lo
    hi = sj.TMAX[bits] if hi is None else hi
    cfg = SIZE[bits] | (1 << 2) | (int(inv) << 3) | (MOP[mop] << 4)
    return rep64(lo, bits) | (rep64(hi, bits) << 64) | (cfg << 128)


def main():
    q = int(sys.argv[1]) if sys.argv[1].isdigit() else sys.argv[1]
    vname = sys.argv[2]
    v = R.VARIANTS[vname]
    ch = int(sys.argv[3])
    con = sj.duck()
    layout = json.load(open(os.path.join(sj.RES, "layout_sf10.json")))
    D = QD.defs(QD.Ctx(con, layout))[q]
    table = D["table"]
    assert table == "lineitem"
    n = layout["n"][table]
    steps, G = sj.steps_per_channel(n)
    nst = steps[ch] if len(sys.argv) <= 4 or sys.argv[4] == "all" else min(int(sys.argv[4]), steps[ch])
    out = sys.argv[5] if len(sys.argv) > 5 else os.path.join(HERE, "vec", f"q{q}_{vname}_ch{ch}")
    os.makedirs(out, exist_ok=True)
    n_pad = G * sj.GROUP
    tiles, ntiles = sj.tiles_for(table, v)
    base_row = [t * max(steps) for t in range(ntiles)]
    ops = sj.prepare(D["ops"], v, tiles)
    per_step = sj.stream(ops, tiles, base_row, nst, v, items=True)

    # data: columns (padded), windows, functional result
    li = np.load(os.path.join(sj.CACHE, "li.npz"))
    need = {c.split("@")[0] for c in tiles}
    cols = {c: R.pad(li[c], n_pad) for c in need if c in li.files}
    streams = [o["win"] for o in D["ops"] if o["k"] == "PSEL"]
    winw = {s: np.load(os.path.join(sj.CACHE, f"win_q{q}_{s}.npy")) for s in streams}
    rank_pad = R.pad(li["orank"].astype(np.int64), n_pad, -1)
    okeys = np.load(os.path.join(sj.CACHE, "orders.npz"))["orderkey"].astype(np.int64)
    sets = D["sets"](okeys)
    wins = {s: sj.windows(rank_pad, sets[s])[1] for s in streams}
    for s in streams:                                              # cached windows = the ones built here
        assert np.array_equal(sj.window_words(wins[s]), winw[s])
    M = R.functional(D["ops"], {c: li[c] for c in R.cols_of(D["ops"])}, wins, li["olow"], n_pad)

    bb = np.arange(16)[:, None]
    kk = np.arange(256)[None, :]

    def recs(g):                                                   # record index of (bank, bank-local k)
        return g * sj.GROUP + (kk // 32) * 512 + bb * 32 + kk % 32

    def words(col, addr, g):
        name = col.split("@")[0]
        t, w0, nw, bits = tiles[col]
        j = addr - w0
        nl = 256 // bits
        vals = cols[name][recs(g)[:, j * nl:(j + 1) * nl]]
        dt = {8: np.uint8, 16: np.uint16, 32: np.uint32}[bits]
        return [int.from_bytes(vals[b].astype(dt).tobytes(), "little") for b in range(16)]

    def gbidx(tag):
        _, s, stream, j = tag
        return 1 + 16 * streams.index(stream) + 8 * (s % 2) + j

    C, X, GB, RD = [], [], [], []
    gbuf = [0] * 64
    zero16 = [0] * 16

    def emit(ctrl, x16, gbw, rd=0):
        C.append(ctrl)
        X.extend(x16)
        GB.append(gbw)
        RD.append(rd)

    # preamble: M <- all ones in every bank (M has no reset; 'ones' plans start with M | ~M)
    w0 = cfg_word(1, 0, 8, 1, "SET")
    emit(OPC["PWGB"], zero16, w0)
    for a in range(8):
        emit(OPC["PCMP"] | (a << 8), zero16, 0)
    counts = {}
    for s, st in enumerate(per_step):
        g = s * sj.CH + ch
        for name, row, col, tag, need_, real in st:
            kind = real[0]
            counts[kind] = counts.get(kind, 0) + (16 if kind == "PRD" else 1)
            if kind == "CFG":
                _, lo, hi, bits, inv, mop = real
                w = cfg_word(lo, hi, bits, inv, mop)
                gbuf[0] = w
                emit(OPC["PWGB"], zero16, w)
            elif kind == "WIN":
                _, stream, j, mode = real
                gs = tag[1] * sj.CH + ch                           # the step this window belongs to
                w = int.from_bytes(winw[stream][gs * 8 + j].tobytes(), "little")
                idx = 63 if mode == "direct" else gbidx(tag)
                gbuf[idx] = w
                emit(OPC["PWGB"] | (idx << 23), zero16, w)
            elif kind == "PLDGB":
                idx = gbidx(need_)
                emit(OPC["PLD_GB"] | (idx << 23), zero16, gbuf[idx])
            elif kind == "PCMP":
                emit(OPC["PCMP"] | (col << 8), words(real[1], col, g), 0)
            elif kind == "PSEL":
                emit(OPC["PSEL"] | (col << 8), words(real[1], col, g), 0)
            elif kind == "PLDROW":
                emit(OPC["PLD_ROW"] | (col << 8), words(real[1], col, g), 0)
            elif kind == "PCC":
                L, E, Gt = real[2]
                emit(OPC["PCC"] | (col << 8) | (((L << 2) | (E << 1) | Gt) << 14), words(real[1], col, g), 0)
            elif kind == "PMC":
                _, dst, src, inv, op = real
                emit(OPC["PMC"] | ((dst == "M1") << 17) | ({"M": 0, "M1": 1}[src] << 18) | (inv << 20)
                     | (MOP[op] << 21), zero16, 0)
            elif kind == "PRD":
                r = recs(g)
                for b in range(16):
                    exp = np.packbits(M[r[b]], bitorder="little")
                    emit(OPC["PRD"] | (b << 4) | (1 << 29), zero16, 0, int.from_bytes(exp.tobytes(), "little"))
            else:
                raise ValueError(kind)
    with open(os.path.join(out, "ctrl.hex"), "w") as f:
        f.write("".join(f"{c:08x}\n" for c in C))
    with open(os.path.join(out, "x.hex"), "w") as f:
        f.write("".join(f"{x:064x}\n" for x in X))
    with open(os.path.join(out, "gb.hex"), "w") as f:
        f.write("".join(f"{x:064x}\n" for x in GB))
    with open(os.path.join(out, "rd.hex"), "w") as f:
        f.write("".join(f"{x:064x}\n" for x in RD))
    open(os.path.join(out, "n.txt"), "w").write(f"{len(C)}\n")
    nprd = sum(1 for c in C if c >> 29 & 1)
    meta = dict(q=str(q), variant=vname, channel=ch, steps=nst, commands=len(C), prd_words=nprd, per_kind=counts,
                survivors_in_replay=int(sum(M[recs(s * sj.CH + ch)].sum() for s in range(nst))))
    json.dump(meta, open(os.path.join(out, "meta.json"), "w"), indent=1)
    print(json.dumps(meta))


if __name__ == "__main__":
    main()
