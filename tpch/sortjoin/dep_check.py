#!/usr/bin/env python3
"""Regression of the simulator wrapper against tpch/bare.py: bare.py's Q6 plan on its own tile (G1: price 0-31,
ship 32-47, disc 48-55, qty 56-63, one row) through sim/pimdep without dependencies must give bare.py's 268.0 tCK
per step; with the global-buffer data dependency (PWGB -> next PCMP >= 8 tCK) it shows what that rule costs.
    dep_check.py -> results/dep_check_q6.json"""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sj  # noqa: E402
from queries import PCMP  # noqa: E402


def main():
    ops = [PCMP("ship", 16, lo=731, hi=1095, mop="SET"), PCMP("disc", 8, lo=5, hi=7), PCMP("qty", 8, hi=23)]
    sj.SCHEMA["g1"] = [("price", 32, "a"), ("ship", 16, "a"), ("disc", 8, "a"), ("qty", 8, "a")]
    out = {}
    for name, v in (("bare_nodep", dict(wmode="inter", nodep=True)), ("bare_dep", dict(wmode="inter"))):
        r = sj.sim_scan(ops, "g1", 59986052, v)
        r.pop("channels")
        out[name] = r
        print(name, round(r["tck_per_step"], 2), round(r["scan_ms"], 4))
    out["bare_py_reference"] = json.load(open(os.path.join(sj.ROOT, "tpch", "results", "bb_q6_sf10.json")))["tck_per_step"]
    json.dump(out, open(os.path.join(sj.RES, "dep_check_q6.json"), "w"), indent=1)


if __name__ == "__main__":
    main()
