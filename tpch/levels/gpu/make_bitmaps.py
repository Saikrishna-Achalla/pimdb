#!/usr/bin/env python3
"""The six queries' PIM bitmaps (tpch/bare.py functional model, checked against the DuckDB counts) as packed bit
files for select_bench: data/q<q>_bitmap.bin (1 bit per lineitem row, LSB first), data/n.txt.
    make_bitmaps.py [sf=10]"""
import os, sys
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
import bare as B  # noqa: E402
sf = int(sys.argv[1]) if len(sys.argv) > 1 else 10
os.makedirs(os.path.join(HERE, "data"), exist_ok=True)
for q in (1, 6, 12, 14, 15, 19):
    f, expect = B.plan(q, sf)
    M = B.bitmap(f, sf)
    assert int(M.sum()) == expect
    np.packbits(M, bitorder="little").tofile(os.path.join(HERE, "data", f"q{q}_bitmap.bin"))
    print(q, len(M), int(M.sum()))
open(os.path.join(HERE, "data", "n.txt"), "w").write(f"{len(M)}\n")
