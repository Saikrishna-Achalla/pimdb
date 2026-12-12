#!/usr/bin/env python3
"""Prepare the small extra binary columns + PIM bitmaps + DuckDB reference outputs for Tier 2
bare-metal CUDA evaluation of the 11 non-sortjoin queries (Q1, Q6, Q9, Q11, Q12, Q13, Q14, Q15, Q16, Q18, Q22).
Reuses all existing columns in tpch/cache/sjgpu_sf10/!

Writes into tpch/full22/cache/bm_gpu/:
  li_ls.bin, li_tax.bin, o_totalprice.bin, o_comment_off.bin, o_comment_chr.bin, c_cntry.bin
  bank_q{1,6,9_ps,11_ps,12,14,15,16_p,16_ps,22_c}.bin
  consts_extra.txt
  ref_q{1,6,9,11,12,13,14,15,16,18,22}.txt
"""
import datetime
import json
import os
import sys
import time

import numpy as np

ROOT = "/home/sai/cs254_project"
SJD = os.path.join(ROOT, "tpch", "sortjoin")
F22 = os.path.join(ROOT, "tpch", "full22")
CACHE = os.path.join(F22, "cache")
BM_DIR = os.path.join(CACHE, "bitmaps")
OUT = os.path.join(CACHE, "bm_gpu")
ORIG_QDIR = os.path.join(ROOT, "sirius", "test", "tpch_performance", "tpch_queries", "orig")

sys.path.insert(0, SJD)
import sj  # noqa: E402


def d_days(s: str) -> int:
    return (datetime.date.fromisoformat(s) - datetime.date(1992, 1, 1)).days


def pack_bm(path_npy, path_bin):
    bm = np.load(path_npy).astype(bool)
    # Pad to multiple of 32 bits for uint32 word loads
    pad = (-len(bm)) % 32
    if pad:
        bm = np.concatenate([bm, np.zeros(pad, dtype=bool)])
    np.packbits(bm, bitorder="little").tofile(path_bin)


def main():
    t0 = time.time()
    os.makedirs(OUT, exist_ok=True)
    con = sj.duck()
    li = np.load(os.path.join(sj.CACHE, "li.npz"))
    cust = np.load(os.path.join(sj.CACHE, "cust.npz"))
    ce = np.load(os.path.join(CACHE, "cust_extra.npz"))
    layout = json.load(open(os.path.join(sj.RES, "layout_sf10.json")))
    pvoc = json.load(open(os.path.join(CACHE, "part_vocabs.json")))

    # 1. Extra columns not in sjgpu_sf10
    if not os.path.exists(os.path.join(OUT, "li_ls.bin")):
        li["ls"].astype(np.int8).tofile(os.path.join(OUT, "li_ls.bin"))
        li["tax"].astype(np.int8).tofile(os.path.join(OUT, "li_tax.bin"))
    if not os.path.exists(os.path.join(OUT, "c_cntry.bin")):
        ce["cntry"].astype(np.uint8).tofile(os.path.join(OUT, "c_cntry.bin"))
    if not os.path.exists(os.path.join(OUT, "o_totalprice.bin")):
        tp = con.execute("select cast(round(o_totalprice * 100) as int) as tp from orders").fetchnumpy()["tp"]
        tp.astype(np.int32).tofile(os.path.join(OUT, "o_totalprice.bin"))
    if not os.path.exists(os.path.join(OUT, "o_comment_off.bin")):
        print("Dumping o_comment for Q13 ...", flush=True)
        oc = con.execute("select o_comment from orders").fetchnumpy()["o_comment"]
        b = [s.encode("utf-8") for s in oc]
        off = np.zeros(len(b) + 1, dtype=np.int32)
        off[1:] = np.cumsum([len(x) for x in b], dtype=np.int64)
        off.tofile(os.path.join(OUT, "o_comment_off.bin"))
        with open(os.path.join(OUT, "o_comment_chr.bin"), "wb") as fh:
            fh.write(b"".join(b))

    # 2. Pack PIM bitmaps (note: Q22 customer in sjgpu_sf10 is in renumbered cust order!)
    for src_tag, dst_name in [
        ("q1_lineitem", "bank_q1.bin"),
        ("q6_lineitem", "bank_q6.bin"),
        ("q9_partsupp", "bank_q9_ps.bin"),
        ("q11_partsupp", "bank_q11_ps.bin"),
        ("q12_lineitem", "bank_q12.bin"),
        ("q14_lineitem", "bank_q14.bin"),
        ("q15_lineitem", "bank_q15.bin"),
        ("q16_part", "bank_q16_p.bin"),
        ("q16_partsupp", "bank_q16_ps.bin"),
    ]:
        pack_bm(os.path.join(BM_DIR, f"{src_tag}.npy"), os.path.join(OUT, dst_name))

    # Q22 customer bitmap in renumbered cust order (matching c_acctbal.bin & c_cntry.bin)
    bm_q22_raw = np.load(os.path.join(BM_DIR, "q22_customer.npy"))
    bm_q22_renum = bm_q22_raw[cust["old"].astype(np.int64) - 1]
    pad = (-len(bm_q22_renum)) % 32
    if pad:
        bm_q22_renum = np.concatenate([bm_q22_renum, np.zeros(pad, dtype=bool)])
    np.packbits(bm_q22_renum, bitorder="little").tofile(os.path.join(OUT, "bank_q22_c.bin"))

    # 3. Constants file for C++
    nat_id = {r[0]: int(r[1]) for r in con.execute("select n_name, n_nationkey from nation").fetchall()}
    de_s = layout["supplier_ranges"]["nation"][str(nat_id["GERMANY"])]
    codes = layout["codes"]
    mode_id = {v: i for i, v in enumerate(codes["mode"])}
    prio_id = {v: i for i, v in enumerate(codes["prio"])}
    pbrand_id = {v: i for i, v in enumerate(pvoc["p_brand"])}
    promo_codes = [i for i, v in enumerate(pvoc["p_type"]) if v.startswith("PROMO")]
    med_plated_codes = [i for i, v in enumerate(pvoc["p_type"]) if v.startswith("MEDIUM PLATED")]
    avg_q22 = con.execute("""
        select avg(c_acctbal) from customer
        where c_acctbal > 0.00 and substring(c_phone from 1 for 2) in ('24', '31', '11', '16', '21', '20', '34')
    """).fetchone()[0]
    avg_q22_cents_lo = int(np.floor(avg_q22 * 100.0)) + 1

    # Year boundaries for Q9 (1992..1998)
    yr_bounds = [d_days(f"{y}-01-01") for y in range(1992, 2000)]

    consts = [
        f"q1_ship_hi {d_days('1995-08-19')}",
        f"q6_ship_lo {d_days('1997-01-01')}",
        f"q6_ship_hi {d_days('1998-01-01') - 1}",
        f"q6_disc_lo 2",
        f"q6_disc_hi 4",
        f"q6_qty_hi 23",
        f"q11_de_lo {de_s[0]}",
        f"q11_de_hi {de_s[1]}",
        f"q12_mode_a {mode_id['REG AIR']}",
        f"q12_mode_b {mode_id['TRUCK']}",
        f"q12_rcpt_lo {d_days('1994-01-01')}",
        f"q12_rcpt_hi {d_days('1995-01-01') - 1}",
        f"q12_prio_u {prio_id['1-URGENT']}",
        f"q12_prio_h {prio_id['2-HIGH']}",
        f"q14_ship_lo {d_days('1994-08-01')}",
        f"q14_ship_hi {d_days('1994-09-01') - 1}",
        f"q14_promo_lo {min(promo_codes)}",
        f"q14_promo_hi {max(promo_codes)}",
        f"q15_ship_lo {d_days('1993-05-01')}",
        f"q15_ship_hi {d_days('1993-08-01') - 1}",
        f"q16_brand_ex {pbrand_id['Brand#21']}",
        f"q16_mp_lo {min(med_plated_codes)}",
        f"q16_mp_hi {max(med_plated_codes)}",
        f"q22_avg_lo {avg_q22_cents_lo}",
        "yr_bounds " + " ".join(map(str, yr_bounds)),
    ]
    open(os.path.join(OUT, "consts_extra.txt"), "w").write("\n".join(consts) + "\n")

    # 4. DuckDB reference outputs for all 11 queries
    for q in (1, 6, 9, 11, 12, 13, 14, 15, 16, 18, 22):
        sql = open(os.path.join(ORIG_QDIR, f"q{q}.sql")).read()
        rows = con.execute(sql).fetchall()
        with open(os.path.join(OUT, f"ref_q{q}.txt"), "w") as fh:
            for r in rows:
                fh.write("|".join(str(x) for x in r) + "\n")
        print(f"ref_q{q}.txt: {len(rows)} rows", flush=True)

    print(f"Done prep_extra in {time.time() - t0:.1f} s", flush=True)


if __name__ == "__main__":
    main()
