#!/usr/bin/env python3
"""Tables for NOTES.md from results/sj_q*.json, skip.json and rtl/syn/summary.txt:
results/summary.csv (per query), results/hillclimb.csv (per query x variant), results/transport.csv (bus use).
    summarize.py   (prints markdown tables)
"""
import csv, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sj  # noqa: E402

QS = ["3", "4", "4b", "5", "7", "7f", "7s", "8", "10", "17", "19", "21", "2", "20"]
VARS = ["base", "batch_cs", "batch_ones", "spread", "spread_lc", "direct", "direct_mix", "direct_lc", "lanes8",
        "lanes8raw"]
NOHW = "spread_lc"                    # best variant with no hardware change (hill-climb result)
HW = "direct_lc"                      # best variant with the direct-V-load decoder flag
# GPU-side dimension work per query [est from the measured rates of notes/26 section 3]
GPU_DIM_MS = {"3": 0.19, "4": 0.059, "5": 0.17, "7": 0.12, "7s": 0.12, "7f": 0.12, "8": 0.17, "10": 0.059,
              "21": 0.032, "2": 0.02, "20": 0.125}
HANDOFF_MS = 0.0104                   # [meas] one hand-off pair
BARRIER_MS = sj.READ_LAT * sj.TCK_NS * 1e-6 + 0.0005   # last PRD latency + L2 turn-around [est] between chained scans


def J(q):
    p = os.path.join(sj.RES, f"sj_q{q}.json")
    return json.load(open(p)) if os.path.exists(p) else None


def ms(r):
    return r["scan_ms"] if r else None


def main():
    rows, hc, tr = [], [], []
    for q in QS:
        d = J(q)
        if d is None:
            continue
        s = d.get("sim", {})
        nh, hw = s.get(NOHW), s.get(HW)
        chain = d.get("chain") or {}
        cscan = 0.0
        if "orders_scan" in chain:
            cscan = chain["orders_scan"]["scan_ms"] + chain.get("customer_scan", {}).get("scan_ms", 0.0)
            nb = 1 + int("customer_scan" in chain)
        row = dict(
            query=f"Q{q}", table=d["table"], survivors=d["survivors"], fraction=round(d["fraction"], 6),
            exact_vs_duckdb=d["exact"], windows=d["windows"], window_MB=round(d["window_bytes"] / 1e6, 3),
            rows_per_step=nh["rows_per_step"] if nh else "", cmds_per_step=nh["cmds_per_step"] if nh else "",
            tck_per_step=round(nh["tck_per_step"], 1) if nh else "", scan_ms=round(ms(nh), 4) if nh else "",
            pim_ms=round(sj.pim_ms(ms(nh)), 4) if nh else "",
            cmds_per_step_dv=hw["cmds_per_step"] if hw else "", tck_per_step_dv=round(hw["tck_per_step"], 1) if hw else "",
            scan_ms_dv=round(ms(hw), 4) if hw else "",
            base_tck_per_step=round(s["base"]["tck_per_step"], 1) if "base" in s else "",
            nojoin_tck_per_step=round(d["sim_nojoin"]["tck_per_step"], 1) if d.get("sim_nojoin") else "",
            denorm_tck_per_step=round(d["sim_denorm"]["tck_per_step"], 1) if d.get("sim_denorm") else "",
            denorm_survivors=d.get("denorm_survivors", ""),
            denorm_fraction=round(d["denorm_fraction"], 6) if "denorm_fraction" in d else "",
            final_rows=d.get("final_rows_after_gpu_checks", ""),
            chain_scan_ms=round(cscan, 4) if cscan else "",
            chain_total_pim_ms=round(cscan + nb * BARRIER_MS + sj.pim_ms(ms(nh)), 4) if cscan and nh else "",
            gpu_dim_ms_est=GPU_DIM_MS.get(q, ""),
            gpu_path_ms_est=round(GPU_DIM_MS[q] + HANDOFF_MS + sj.pim_ms(ms(nh)), 4) if q in GPU_DIM_MS and nh else "",
            note=d.get("note", ""))
        rows.append(row)
        for v in VARS:
            if v in s:
                r = s[v]
                hc.append(dict(query=f"Q{q}", variant=v, hw=r.get("hw", ""), cmds_per_step=r["cmds_per_step"],
                               rows_per_step=r["rows_per_step"], tck_per_step=round(r["tck_per_step"], 1),
                               scan_ms=round(r["scan_ms"], 4), per_step=json.dumps(r["per_step"])))
                if v in (NOHW, HW):
                    p = r["per_step"]
                    bus = 2 * (p.get("PWGB", 0) + p.get("PRD", 0))
                    cmd = 2 * sum(p.values())
                    nwin = d["windows"] / d["groups"]
                    tr.append(dict(query=f"Q{q}", variant=v, tck_per_step=round(r["tck_per_step"], 1),
                                   windows_per_step=round(nwin, 2),
                                   data_bus_busy_tck=bus, data_bus_use=round(bus / r["tck_per_step"], 3),
                                   window_bus_tck=round(2 * nwin, 1),
                                   window_share_of_step=round(2 * nwin / r["tck_per_step"], 3),
                                   cmd_bus_use=round(cmd / r["tck_per_step"], 3),
                                   window_GBps_per_channel=round(nwin * 32 / (r["tck_per_step"] * sj.TCK_NS), 3),
                                   window_GBps_total=round(sj.CH * nwin * 32 / (r["tck_per_step"] * sj.TCK_NS), 2)))
    for name, data in (("summary", rows), ("hillclimb", hc), ("transport", tr)):
        with open(os.path.join(sj.RES, f"{name}.csv"), "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(data[0]))
            w.writeheader()
            w.writerows(data)
    # markdown
    print("| Query | Survivors (fraction) | Exact | Windows (MB) | Rows/step | Cmds/step | tCK/step | Scan ms | PIM ms |"
          " DV: cmds, tCK/step, scan ms | No-join tCK/step | Denorm tCK/step |")
    print("|---|---|---|---|---|---|---|---|---|---|---|---|")
    for r in rows:
        print(f"| {r['query']} | {r['survivors']:,} ({100 * r['fraction']:.3f} %) | {'yes' if r['exact_vs_duckdb'] else 'NO'} |"
              f" {r['windows']:,} ({r['window_MB']}) | {r['rows_per_step']} | {r['cmds_per_step']} | {r['tck_per_step']} |"
              f" {r['scan_ms']} | {r['pim_ms']} | {r['cmds_per_step_dv']}, {r['tck_per_step_dv']}, {r['scan_ms_dv']} |"
              f" {r['nojoin_tck_per_step']} | {r['denorm_tck_per_step']} |")
    print()
    print("| Query | " + " | ".join(VARS) + " |")
    print("|---|" + "---|" * len(VARS))
    by = {}
    for h in hc:
        by.setdefault(h["query"], {})[h["variant"]] = h["tck_per_step"]
    for q, m in by.items():
        print(f"| {q} | " + " | ".join(str(m.get(v, "")) for v in VARS) + " |")
    print()
    for r in rows:
        if r["chain_scan_ms"]:
            print(r["query"], "chain scans", r["chain_scan_ms"], "chain total PIM", r["chain_total_pim_ms"],
                  "| GPU dim est", r["gpu_dim_ms_est"], "GPU path est", r["gpu_path_ms_est"])
    print()
    for t in tr:
        print(t)


if __name__ == "__main__":
    main()
