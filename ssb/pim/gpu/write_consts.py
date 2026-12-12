#!/usr/bin/env python3
"""Write ssb/pim/cache/sf10/consts.txt for ssb_bench from layout_sf10.json + ref_duckdb_sf10.json."""
import json
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
RES = os.path.join(ROOT, "ssb", "pim", "results")
CACHE = os.path.join(ROOT, "ssb", "pim", "cache", "sf10")


def main():
    L = json.load(open(os.path.join(RES, "layout_sf10.json")))
    R = json.load(open(os.path.join(RES, "ref_duckdb_sf10.json")))
    dp = L["date_preds"]
    cr = L["customer_ranges"]
    sr = L["supplier_ranges"]
    pr = L["part_ranges"]

    lines = [
        f"N 1 {L['n']['lineorder']}",
        f"NC 1 {L['n']['customer']}",
        f"NS 1 {L['n']['supplier']}",
        f"NP 1 {L['n']['part']}",
        f"ND 1 {L['n']['date']}",
    ]

    def put(name, vals):
        lines.append(f"{name} {len(vals)} " + " ".join(str(int(v)) for v in vals))

    # Flight 1
    put("q11.d", [dp["y1993"]["lo"], dp["y1993"]["hi"]])
    put("q11.disc", [1, 3])
    put("q11.qty", [-128, 24])
    put("q12.d", [dp["ym199401"]["lo"], dp["ym199401"]["hi"]])
    put("q12.disc", [4, 6])
    put("q12.qty", [26, 35])
    put("q13.d", [dp["w6_1994"]["lo"], dp["w6_1994"]["hi"]])
    put("q13.disc", [5, 7])
    put("q13.qty", [26, 35])

    # Flight 2
    put("q21.p", pr["category"]["MFGR#12"])
    put("q21.s", sr["region"]["AMERICA"])
    b_lo = pr["brand1"]["MFGR#2221"][0]
    b_hi = pr["brand1"]["MFGR#2228"][1]
    put("q22.p", [b_lo, b_hi])
    put("q22.s", sr["region"]["ASIA"])
    put("q23.p", pr["brand1"]["MFGR#2239"])
    put("q23.s", sr["region"]["EUROPE"])

    # Flight 3
    put("q31.c", cr["region"]["ASIA"])
    put("q31.s", sr["region"]["ASIA"])
    put("q31.d", [dp["y1992_1997"]["lo"], dp["y1992_1997"]["hi"]])
    put("q32.c", cr["nation"]["UNITED STATES"])
    put("q32.s", sr["nation"]["UNITED STATES"])
    put("q32.d", [dp["y1992_1997"]["lo"], dp["y1992_1997"]["hi"]])
    c_uk = cr["city"]["UNITED KI1"] + cr["city"]["UNITED KI5"]
    s_uk = sr["city"]["UNITED KI1"] + sr["city"]["UNITED KI5"]
    put("q33.c", c_uk)
    put("q33.s", s_uk)
    put("q33.d", [dp["y1992_1997"]["lo"], dp["y1992_1997"]["hi"]])
    put("q34.c", c_uk)
    put("q34.s", s_uk)
    put("q34.d", [dp["dec1997"]["lo"], dp["dec1997"]["hi"]])

    # Flight 4
    m12 = [pr["mfgr"]["MFGR#1"][0], pr["mfgr"]["MFGR#2"][1]]
    put("q41.c", cr["region"]["AMERICA"])
    put("q41.s", sr["region"]["AMERICA"])
    put("q41.p", m12)
    put("q42.c", cr["region"]["AMERICA"])
    put("q42.s", sr["region"]["AMERICA"])
    put("q42.p", m12)
    put("q42.d", [dp["y1997_1998"]["lo"], dp["y1997_1998"]["hi"]])
    put("q43.c", cr["region"]["AMERICA"])
    put("q43.s", sr["nation"]["UNITED STATES"])
    put("q43.p", pr["category"]["MFGR#14"])
    put("q43.d", [dp["y1997_1998"]["lo"], dp["y1997_1998"]["hi"]])

    # DuckDB reference values
    for q in (11, 12, 13, 21, 22, 23, 31, 32, 33, 34, 41, 42, 43):
        rq = R[str(q)]
        put(f"ref_q{q}_sum", [rq["sum_agg"]])
        if q >= 21:
            vals = sorted(int(r[-1]) for r in rq["rows"] if r[-1] is not None and int(r[-1]) != 0)
            put(f"ref_q{q}_vals", vals)

    with open(os.path.join(CACHE, "consts.txt"), "w") as f:
        f.write("\n".join(lines) + "\n")
    print(f"wrote {os.path.join(CACHE, 'consts.txt')} ({len(lines)} lines)")


if __name__ == "__main__":
    main()
