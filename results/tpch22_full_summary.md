# Full 22-Query TPC-H SF10 Evaluation Summary (Tier 1: Sirius Engine & Tier 2: Bare-Metal CUDA)

## Headline Results

- **Hardware & Schema Invariance:** `0` RTL changes (`git diff rtl/src/` is empty), `0` copied/denormalized dimension columns (`Q14` and `Q19` fully normalized).
- **Verilator RTL Replay (channel 0, 64 steps, unchanged `rtl/src/*.sv`):**
  - `q11_partsupp`: `== 1 of 1 vector sets passed (/home/sai/cs254_project/tpch/full22/cache/rtl_vectors/q11_partsupp, dv=)`
  - `q12_lineitem`: `== 1 of 1 vector sets passed (/home/sai/cs254_project/tpch/full22/cache/rtl_vectors/q12_lineitem, dv=)`
  - `q16_part`: `== 1 of 1 vector sets passed (/home/sai/cs254_project/tpch/full22/cache/rtl_vectors/q16_part, dv=)`
- **DuckDB SF10 Exactness (`tol = 1e-9`):** **22/22** pass in Tier 1 (`Sirius Alone` & `Sirius + Sieve`) and **22/22** pass in Tier 2 (`Bare-Metal GPU-Only` & `Bare-Metal GPU + Sieve`).
- **Tier 1 (`Sirius Alone` vs. `Sirius + Sieve`):**
  - GPU Engine Execution (no planning): **1.643×** all-22 geomean (**1.979×** across 16/22 offloaded queries); total suite **294.82 → 218.08 ms (1.35×)**.
  - Full Wall Time (incl. SQL planning): **1.324×** all-22 geomean (**1.471×** across 16/22 offloaded queries); total suite **411.00 → 334.26 ms (1.23×)**.
- **Tier 2 (`Bare-Metal C++/CUDA GPU-Only` vs. `GPU + Sieve`):**
  - Gated end-to-end: **1.261×** all-22 geomean (**1.443×** across 14/22 offloaded queries); total suite **35.06 → 31.90 ms (1.10×)**.

## Tier 1 Table — Sirius GPU Engine (`tpch22_sirius_vs_pim.csv`)

| Query | Gate | Sirius Exec (ms) | PIM Phase (ms) | GPU Charges (ms) | Rem Exec (ms) | Sirius+Sieve Exec (ms) | Exec Speedup | Wall Speedup | DuckDB OK |
|---|---|---:|---:|---:|---:|---:|---:|---:|:---:|
| Q1 | gpu | 30.285 | 0.0628 | 10.2695 | 24.667 | 30.290 | **1.00×** | 1.00× | True |
| Q2 | pim | 8.284 | 0.0399 | 0.1162 | 6.117 | 6.278 | **1.32×** | 1.18× | True |
| Q3 | pim | 7.630 | 0.1622 | 1.2631 | 2.726 | 4.156 | **1.84×** | 1.41× | True |
| Q4 | pim | 5.466 | 0.1617 | 0.9230 | 2.086 | 3.176 | **1.72×** | 1.30× | True |
| Q5 | pim | 8.637 | 0.1813 | 0.9101 | 3.926 | 5.023 | **1.72×** | 1.32× | True |
| Q6 | pim | 8.300 | 0.1179 | 0.2523 | 1.115 | 1.490 | **5.57×** | 2.31× | True |
| Q7 | pim | 14.108 | 0.2889 | 0.9239 | 6.388 | 7.606 | **1.85×** | 1.52× | True |
| Q8 | pim | 9.275 | 0.1086 | 1.5796 | 3.983 | 5.676 | **1.63×** | 1.29× | True |
| Q9 | gpu | 23.886 | 0.0192 | 1.2654 | 30.808 | 23.891 | **1.00×** | 1.00× | True |
| Q10 | pim | 20.927 | 0.1234 | 0.9700 | 16.482 | 17.581 | **1.19×** | 1.16× | True |
| Q11 | pim | 4.237 | 0.0225 | 0.0847 | 2.008 | 2.120 | **2.00×** | 1.36× | True |
| Q12 | pim | 12.722 | 0.1672 | 0.5640 | 4.156 | 4.893 | **2.60×** | 1.77× | True |
| Q13 | gpu | 4.553 | 0.0000 | 0.0000 | 4.553 | 4.553 | **1.00×** | 1.00× | True |
| Q14 | pim | 6.037 | 0.0628 | 0.2337 | 3.781 | 4.083 | **1.48×** | 1.24× | True |
| Q15 | pim | 7.088 | 0.0628 | 0.4247 | 3.033 | 3.525 | **2.01×** | 1.45× | True |
| Q16 | pim | 24.300 | 0.0340 | 0.3609 | 20.104 | 20.503 | **1.19×** | 1.14× | True |
| Q17 | gpu | 4.315 | 0.0000 | 0.0000 | 4.315 | 4.315 | **1.00×** | 1.00× | True |
| Q18 | gpu | 33.979 | 0.0000 | 0.0000 | 33.979 | 33.979 | **1.00×** | 1.00× | True |
| Q19 | pim | 19.589 | 0.1071 | 0.5558 | 4.227 | 4.895 | **4.00×** | 2.50× | True |
| Q20 | pim | 12.071 | 0.1696 | 0.2611 | 3.343 | 3.779 | **3.19×** | 1.85× | True |
| Q21 | gpu | 21.783 | 0.2333 | 0.8009 | 39.878 | 21.788 | **1.00×** | 1.00× | True |
| Q22 | pim | 7.351 | 0.0146 | 0.0820 | 4.378 | 4.480 | **1.64×** | 1.40× | True |

## Tier 2 Table — Bare-Metal C++/CUDA (`tpch22_baremetal_vs_pim.csv`)

| Query | Gate | Bank Scan (ms) | PIM Phase (ms) | GPU Rem (ms) | GPU-Only Base (ms) | Gated PIM (ms) | Gated Speedup | DuckDB OK |
|---|---|---:|---:|---:|---:|---:|---:|:---:|
| Q1 | gpu | 0.0503 | 0.0628 | 7.7058 | 7.9125 | 7.9160 | **1.00×** | True |
| Q2 | gpu | 0.0015 | 0.0399 | 0.2005 | 0.2481 | 0.2509 | **0.99×** | True |
| Q3 | chain | 0.1247 | 0.1622 | 0.2251 | 0.6696 | 0.3910 | **1.71×** | True |
| Q4 | chain | 0.1367 | 0.1617 | 0.1936 | 0.5021 | 0.3582 | **1.40×** | True |
| Q5 | pim | 0.1563 | 0.1813 | 0.0666 | 0.3093 | 0.2730 | **1.13×** | True |
| Q6 | pim | 0.1054 | 0.1179 | 0.1723 | 0.5923 | 0.2937 | **2.02×** | True |
| Q7 | pim | 0.0980 | 0.1073 | 0.0716 | 0.2091 | 0.1855 | **1.13×** | True |
| Q8 | gpu | 0.0836 | 0.1086 | 0.2596 | 0.3541 | 0.3587 | **0.99×** | True |
| Q9 | gpu | 0.0066 | 0.0192 | 5.2896 | 5.2588 | 5.2622 | **1.00×** | True |
| Q10 | chain | 0.0984 | 0.1234 | 0.4365 | 0.6530 | 0.5632 | **1.16×** | True |
| Q11 | pim | 0.0100 | 0.0225 | 0.1940 | 0.2531 | 0.2200 | **1.15×** | True |
| Q12 | pim | 0.1547 | 0.1672 | 0.3957 | 1.0735 | 0.5665 | **1.90×** | True |
| Q13 | gpu | 0.0000 | 0.0000 | 9.9372 | 9.9372 | 9.9372 | **1.00×** | True |
| Q14 | pim | 0.0503 | 0.0628 | 0.2421 | 0.4506 | 0.3084 | **1.46×** | True |
| Q15 | pim | 0.0503 | 0.0628 | 0.4221 | 0.6366 | 0.4884 | **1.30×** | True |
| Q16 | gpu | 0.0090 | 0.0340 | 0.8275 | 0.8656 | 0.8691 | **1.00×** | True |
| Q17 | gpu | 0.0000 | 0.0000 | 0.6696 | 0.6696 | 0.6699 | **1.00×** | True |
| Q18 | gpu | 0.0000 | 0.0000 | 0.5050 | 0.5050 | 0.5050 | **1.00×** | True |
| Q19 | pim | 0.0946 | 0.1071 | 0.3612 | 0.6802 | 0.4711 | **1.44×** | True |
| Q20 | pim_3scan | 0.0025 | 0.1696 | 0.2349 | 0.8830 | 0.4080 | **2.16×** | True |
| Q21 | chain | 0.2083 | 0.2333 | 0.9109 | 1.8976 | 1.1477 | **1.65×** | True |
| Q22 | pim | 0.0021 | 0.0146 | 0.4371 | 0.5023 | 0.4552 | **1.10×** | True |

## Generated Artifacts

- `results/tpch22_sirius_vs_pim.csv`
- `results/tpch22_baremetal_vs_pim.csv`
- `results/plots/fig_tpch22_sirius_vs_pim.{pdf,png}` (copied to `project_report/figures/`)
- `results/plots/fig_tpch22_baremetal_vs_pim.{pdf,png}` (copied to `project_report/figures/`)
