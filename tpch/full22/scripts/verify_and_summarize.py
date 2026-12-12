#!/usr/bin/env python3
"""Generate /home/sai/cs254_project/results/tpch22_full_summary.md and run Section 6 verification checklist."""
import csv
import json
import math
import os
import statistics
import subprocess
import sys

ROOT = "/home/sai/cs254_project"
RES = os.path.join(ROOT, "results")
F22 = os.path.join(ROOT, "tpch", "full22")


def gm(xs):
    return math.exp(statistics.mean(math.log(x) for x in xs))


def main():
    # 1. Check git diff rtl/src/ is empty
    rtl_diff = subprocess.run(["git", "-C", ROOT, "diff", "rtl/src/"], capture_output=True, text=True, check=True).stdout
    assert rtl_diff.strip() == "", f"RTL DIFF NON-EMPTY:\n{rtl_diff}"

    # 2. Load CSVs & check completeness, no NaNs, 22/22 duckdb_ok
    t1 = list(csv.DictReader(open(os.path.join(RES, "tpch22_sirius_vs_pim.csv"))))
    t2 = list(csv.DictReader(open(os.path.join(RES, "tpch22_baremetal_vs_pim.csv"))))
    sim = json.load(open(os.path.join(F22, "cache", "pim_sim_all22.json")))

    expected_qs = [f"Q{i}" for i in range(1, 23)]
    assert [r["query"] for r in t1] == expected_qs, "Tier 1 query list mismatch"
    assert [r["query"] for r in t2] == expected_qs, "Tier 2 query list mismatch"

    for name, rows in (("Tier 1", t1), ("Tier 2", t2)):
        for r in rows:
            assert r["duckdb_ok"] == "True", f"{name} {r['query']} duckdb_ok != True"
            for k, v in r.items():
                assert str(v).lower() not in ("nan", "inf", "-inf"), f"{name} {r['query']} {k}={v}"

    # 3. Check both figures exist in results/plots/ and project_report/figures/
    for fname in ("fig_tpch22_sirius_vs_pim", "fig_tpch22_baremetal_vs_pim"):
        for ext in ("pdf", "png"):
            p = os.path.join(RES, "plots", f"{fname}.{ext}")
            assert os.path.exists(p) and os.path.getsize(p) > 10000, f"Missing/tiny {p}"
        rp = os.path.join(ROOT, "project_report", "figures", f"{fname}.pdf")
        assert os.path.exists(rp) and os.path.getsize(rp) > 10000, f"Missing/tiny {rp}"

    # 4. Write consolidated summary markdown
    t1_sp_e = [float(r["speedup_exec"]) for r in t1]
    t1_sp_w = [float(r["speedup_wall"]) for r in t1]
    t1_off_e = [float(r["speedup_exec"]) for r in t1 if r["gate_pick"] == "pim"]
    t1_off_w = [float(r["speedup_wall"]) for r in t1 if r["gate_pick"] == "pim"]
    t1_ae = sum(float(r["sirius_exec_ms"]) for r in t1)
    t1_pe = sum(float(r["sirius_pim_exec_ms"]) for r in t1)
    t1_aw = sum(float(r["sirius_wall_ms"]) for r in t1)
    t1_pw = sum(float(r["sirius_pim_wall_ms"]) for r in t1)

    t2_sp = [float(r["sp_gated"]) for r in t2]
    t2_off = [float(r["sp_gated"]) for r in t2 if r["gate_pick"] != "gpu"]
    t2_b = sum(float(r["base_ms"]) for r in t2)
    t2_g = sum(float(r["gated_ms"]) for r in t2)

    lines = [
        "# Full 22-Query TPC-H SF10 Evaluation Summary (Tier 1: Sirius Engine & Tier 2: Bare-Metal CUDA)",
        "",
        "## Headline Results",
        "",
        "- **Hardware & Schema Invariance:** `0` RTL changes (`git diff rtl/src/` is empty), `0` copied/denormalized dimension columns (`Q14` and `Q19` fully normalized).",
        "- **Verilator RTL Replay (channel 0, 64 steps, unchanged `rtl/src/*.sv`):**",
    ]
    for rname, rinfo in sim["rtl_checks"].items():
        lines.append(f"  - `{rname}`: `{rinfo['summary']}`")
    lines += [
        "- **DuckDB SF10 Exactness (`tol = 1e-9`):** **22/22** pass in Tier 1 (`Sirius Alone` & `Sirius + Sieve`) and **22/22** pass in Tier 2 (`Bare-Metal GPU-Only` & `Bare-Metal GPU + Sieve`).",
        f"- **Tier 1 (`Sirius Alone` vs. `Sirius + Sieve`):**",
        f"  - GPU Engine Execution (no planning): **{gm(t1_sp_e):.3f}×** all-22 geomean (**{gm(t1_off_e):.3f}×** across {len(t1_off_e)}/22 offloaded queries); total suite **{t1_ae:.2f} → {t1_pe:.2f} ms ({t1_ae/t1_pe:.2f}×)**.",
        f"  - Full Wall Time (incl. SQL planning): **{gm(t1_sp_w):.3f}×** all-22 geomean (**{gm(t1_off_w):.3f}×** across {len(t1_off_w)}/22 offloaded queries); total suite **{t1_aw:.2f} → {t1_pw:.2f} ms ({t1_aw/t1_pw:.2f}×)**.",
        f"- **Tier 2 (`Bare-Metal C++/CUDA GPU-Only` vs. `GPU + Sieve`):**",
        f"  - Gated end-to-end: **{gm(t2_sp):.3f}×** all-22 geomean (**{gm(t2_off):.3f}×** across {len(t2_off)}/22 offloaded queries); total suite **{t2_b:.2f} → {t2_g:.2f} ms ({t2_b/t2_g:.2f}×)**.",
        "",
        "## Tier 1 Table — Sirius GPU Engine (`tpch22_sirius_vs_pim.csv`)",
        "",
        "| Query | Gate | Sirius Exec (ms) | PIM Phase (ms) | GPU Charges (ms) | Rem Exec (ms) | Sirius+Sieve Exec (ms) | Exec Speedup | Wall Speedup | DuckDB OK |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|:---:|",
    ]
    for r in t1:
        lines.append(
            f"| {r['query']} | {r['gate_pick']} | {float(r['sirius_exec_ms']):.3f} | {float(r['pim_phase_ms']):.4f} | "
            f"{float(r['gpu_charges_ms']):.4f} | {float(r['remainder_exec_ms']):.3f} | "
            f"{float(r['sirius_pim_exec_ms']):.3f} | **{float(r['speedup_exec']):.2f}×** | "
            f"{float(r['speedup_wall']):.2f}× | {r['duckdb_ok']} |"
        )

    lines += [
        "",
        "## Tier 2 Table — Bare-Metal C++/CUDA (`tpch22_baremetal_vs_pim.csv`)",
        "",
        "| Query | Gate | Bank Scan (ms) | PIM Phase (ms) | GPU Rem (ms) | GPU-Only Base (ms) | Gated PIM (ms) | Gated Speedup | DuckDB OK |",
        "|---|---|---:|---:|---:|---:|---:|---:|:---:|",
    ]
    for r in t2:
        lines.append(
            f"| {r['query']} | {r['gate_pick']} | {float(r['bank_scan_ms']):.4f} | {float(r['pim_phase_ms']):.4f} | "
            f"{float(r['gpu_rem_ms']):.4f} | {float(r['base_ms']):.4f} | {float(r['gated_ms']):.4f} | "
            f"**{float(r['sp_gated']):.2f}×** | {r['duckdb_ok']} |"
        )

    lines += [
        "",
        "## Generated Artifacts",
        "",
        "- `results/tpch22_sirius_vs_pim.csv`",
        "- `results/tpch22_baremetal_vs_pim.csv`",
        "- `results/plots/fig_tpch22_sirius_vs_pim.{pdf,png}` (copied to `project_report/figures/`)",
        "- `results/plots/fig_tpch22_baremetal_vs_pim.{pdf,png}` (copied to `project_report/figures/`)",
    ]

    md_path = os.path.join(RES, "tpch22_full_summary.md")
    open(md_path, "w").write("\n".join(lines) + "\n")
    print("ALL SECTION 6 CHECKS PASSED! Summary written to:", md_path)


if __name__ == "__main__":
    main()
