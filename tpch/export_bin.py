#!/usr/bin/env python3
"""Raw binary columns for tpch_bench (GPU-format = the same codes and widths as the PIM tiles), plus the Q6
per-bank partial sums the PIM side reads out (q6_pim.layout_partials).   export_bin.py [sf=10]"""
import json, os, sys
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import q6_pim                                                       # noqa: E402

sf = int(sys.argv[1]) if len(sys.argv) > 1 else 10
out = os.path.join(HERE, "cache", f"bin_sf{sf}")
os.makedirs(out, exist_ok=True)
z = np.load(os.path.join(HERE, "cache", f"li_g1_sf{sf}.npz"))
d = {k: z[k] for k in z.files}
for k, v in d.items():
    v.tofile(os.path.join(out, f"{k}.bin"))
open(os.path.join(out, "n.txt"), "w").write(str(len(d["price"])))
g4 = os.path.join(HERE, "cache", f"li_g4_sf{sf}.npz")                # denormalized part attributes (encode_g4.py)
if os.path.exists(g4):
    np.load(g4)["ptype"].tofile(os.path.join(out, "ptype.bin"))
ref = json.load(open(os.path.join(HERE, "results", f"ref_q6_sf{sf}.json")))
part, _, _, _ = q6_pim.layout_partials(d, ref["consts"])
part.astype(np.int64).reshape(-1).tofile(os.path.join(out, "q6_partials.bin"))
print(out, len(d["price"]), int(part.sum()) == ref["q6_revenue_e4"])
