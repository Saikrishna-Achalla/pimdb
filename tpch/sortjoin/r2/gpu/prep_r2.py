#!/usr/bin/env python3
"""Data for the round-2 GPU runs (reads tpch/cache/sjgpu_sf10, written by ../../gpu/prep.py; does not change it).

1. tpch/cache/sjgpu_sf10_r2: every file of sjgpu_sf10 (symlinks) plus
     bank_q21late.bin  second bitmap of the two-bitmap Q21 scan (r2 run_es.py q21b_li): lines with
                       commit < receipt whose order has status F (exact predicate; bit j of word w = row 32w + j)
2. tpch/cache/sjgpu_sf10_tree: the tree layout (orders sorted by (renumbered customer, orderkey), lineitem following
   its orders; tpch/sortjoin/build_layout.py 'tree'), same file names, so ../../gpu/sj_bench runs on it unchanged:
     li_* and o_* permuted, li_rank / li_rank8 / li_base / o_off recomputed in the tree rank,
     bank_q*.bin of lineitem queries permuted (the same rows), partsupp / part / customer / supplier files linked,
     bank_q21late.bin (as in 1, permuted),
     o_cbase.bin  per 512-order block (tree order) the customer rank of its first order (windows for the chained
                  orders scan of Q3, which looks up the customer bitmap through the low byte of o_cust),
     consts.txt   + o_blocks.
    prep_r2.py
"""
import os, shutil
import numpy as np

SRC = "/home/sai/cs254_project/tpch/cache/sjgpu_sf10"
R2 = "/home/sai/cs254_project/tpch/cache/sjgpu_sf10_r2"
TR = "/home/sai/cs254_project/tpch/cache/sjgpu_sf10_tree"
LI_BANK = ["3", "4", "4b", "5", "7", "7s", "8", "10", "19", "21", "20li"]
DT = dict(li_rank=np.int32, li_rank8=np.uint8, li_base=np.int32, li_supp=np.int32, li_part=np.int32, li_qty=np.int8,
          li_price=np.int32, li_disc=np.int8, li_ship=np.int16, li_commit=np.int16, li_receipt=np.int16,
          li_rf=np.uint8, li_mode=np.uint8, li_instr=np.uint8, o_key=np.int32, o_cust=np.int32, o_date=np.int16,
          o_status=np.uint8, o_prio=np.uint8, o_shippri=np.int32, o_off=np.int32)


def rd(name, d=SRC):
    return np.fromfile(os.path.join(d, name + ".bin"), DT[name])


def bits_read(name, n, d=SRC):
    w = np.fromfile(os.path.join(d, name + ".bin"), np.uint32)
    return np.unpackbits(w.view(np.uint8), bitorder="little")[:n].astype(bool)


def bits_write(path, m):
    b = np.packbits(m, bitorder="little")
    b = np.concatenate([b, np.zeros((-len(b)) % 4, np.uint8)])
    b.view(np.uint32).tofile(path)


def link_all(dst, skip=()):
    os.makedirs(dst, exist_ok=True)
    for f in os.listdir(SRC):
        p = os.path.join(dst, f)
        if f in skip or os.path.lexists(p):
            continue
        os.symlink(os.path.join(SRC, f), p)


def consts():
    out = {}
    for line in open(os.path.join(SRC, "consts.txt")):
        t = line.split()
        out[t[0]] = [int(x) for x in t[2:]]
    return out


def main():
    C = consts()
    N, NO = C["N"][0], C["NO"][0]
    # ---- 1. r2 dir
    link_all(R2)
    rank, commit, rcpt = rd("li_rank"), rd("li_commit"), rd("li_receipt")
    st = rd("o_status")
    late = (commit < rcpt) & (st[rank] == C["q21.status"][0])
    bits_write(os.path.join(R2, "bank_q21late.bin"), late)
    print("bank_q21late", int(late.sum()))                     # = run_es.py check q21b_li second_prd
    # ---- 2. tree dir
    ocust, okey = rd("o_cust"), rd("o_key")
    oord = np.lexsort((okey, ocust))                           # orders: (renumbered customer, orderkey)
    t_of_r = np.empty(NO, np.int64)
    t_of_r[oord] = np.arange(NO)
    li_t = t_of_r[rank]
    lord = np.argsort(li_t, kind="stable")                    # lineitem follows its orders
    li_t = li_t[lord].astype(np.int32)
    assert (np.diff(li_t) >= 0).all()
    perm = {"li": lord, "o": oord}
    skip = {f"{n}.bin" for n in DT} | {f"bank_q{q}.bin" for q in LI_BANK} | {"consts.txt"}
    if os.path.isdir(TR):
        shutil.rmtree(TR)
    link_all(TR, skip)
    for name in DT:
        if name in ("li_rank", "li_rank8", "li_base", "o_off"):
            continue
        a = rd(name)
        a[perm[name.split("_")[0]]].tofile(os.path.join(TR, name + ".bin"))
    li_t.tofile(os.path.join(TR, "li_rank.bin"))
    (li_t & 255).astype(np.uint8).tofile(os.path.join(TR, "li_rank8.bin"))
    base = li_t[::512].astype(np.int32)
    last = li_t[np.minimum(np.arange(len(base)) * 512 + 511, N - 1)]
    assert (last - base).max() <= 255, (last - base).max()
    base.tofile(os.path.join(TR, "li_base.bin"))
    off = np.zeros(NO + 1, np.int32)
    np.cumsum(np.bincount(li_t, minlength=NO), out=off[1:])
    off.tofile(os.path.join(TR, "o_off.bin"))
    oc_t = ocust[oord]
    cb = oc_t[::512].astype(np.int32)
    cl = oc_t[np.minimum(np.arange(len(cb)) * 512 + 511, NO - 1)]
    assert (cl - cb).max() <= 255, (cl - cb).max()
    cb.tofile(os.path.join(TR, "o_cbase.bin"))
    bits_write(os.path.join(TR, "bank_q21late.bin"), late[lord])
    for q in LI_BANK:
        m = bits_read(f"bank_q{q}", N)
        bits_write(os.path.join(TR, f"bank_q{q}.bin"), m[lord])
    with open(os.path.join(TR, "consts.txt"), "w") as f:
        f.write(open(os.path.join(SRC, "consts.txt")).read())
        f.write(f"o_blocks 1 {len(cb)}\n")
    print("tree: li span max", int((last - base).max()), "orders->customer span max", int((cl - cb).max()),
          "o_blocks", len(cb))


if __name__ == "__main__":
    main()
