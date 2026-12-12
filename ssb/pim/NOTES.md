# SSB SF10 on GPU + Per-Bank PIM (Zero Copied Columns, Unchanged PU RTL)

Marks: **[meas]** RTX 5070 (256 MB L2 scrubbed, 1 warm-up + median of 25 reps × 3 runs, under `.gpu.lock`); **[sim]** Ramulator 2.1 GDDR7_PIM (`pimdep_es`, 24 channels, early row switch `k=14`, slowest channel); **[rtl]** Verilator replay through `tpch/sortjoin/rtl/tb_sjchan.sv` (unchanged `rtl/src/*.sv`); **[data]** counted on SF10 tables; **[est]** fixed phase overhead (2 × 150 ns mode switch + 27 tCK last read + 2 × 0.0061 ms hand-off).

## 1. Layout & Positioning

- **Dataset:** SSB SF10 (`59,986,217` `lineorder` rows, `300,000` `customer`, `20,000` `supplier`, `800,000` `part`, `2,557` `date`).

- **Hierarchical surrogate keys (Method A):** `c_custkey` renumbered by `(c_region, c_nation, c_city)`, `s_suppkey` by `(s_region, s_nation, s_city)`, `p_partkey` by `(p_mfgr, p_category, p_brand1)` (Karayannidis et al., VLDB 2002; Abadi et al., SIGMOD 2008). No dimension columns are copied into `lineorder`, though the hierarchy is encoded in the surrogate key numbering itself (moving an entity to a different city/nation requires rekeying).

- **Consequence for baselines:** Renumbering eliminates dimension joins on **both** the PIM path and the primary fair GPU baseline — so all 13 SSB queries measure **single-table filter-then-aggregate scans** (like TPC-H Q6), not joins or chaining. No zone maps are used on either side (`lineorder` stays in `lo_orderkey` order).

- **Date contiguity (verified dynamically from `date.tbl`, epoch `1991-12-31`):** All 6 SSB date predicates resolve to single contiguous `int16` ranges, including Q1.3 `d_year = 1994 AND d_weeknuminyear = 6` (`19940204..19940210`, 7 days).

- **Q3.3 / Q3.4:** `UNITED KI1` and `UNITED KI5` are non-adjacent in `UNITED KI0..9`, so both queries run two `OR` groups (`c1 SET; c2 OR; M1 <- M; s1 SET; s2 OR; M <- M & M1; date AND`, 5 word-0 `PWGB`s per step).


## 2. Per-Query Results (SF10)

| Query | Survivors (%) | Rows/step | tCK/step `[sim]` | Bank scan ms `[sim]` | GPU rem ms `[meas]` | PIM total ms | Fair GPU base ms `[meas]` (plan) | Sp PIM | Gate pick | Gated Sp | Bank share | Crystal SF10 ms `[meas]` (ref) |
|---|---:|---:|---:|---:|---:|---:|---|---:|---|---:|---:|---:|
| Q11 | 1,192,215 (1.988%) | 1 | 237.3 | 0.0828 | 0.1778 | 0.2731 | 0.6021 (`base_A`) | **2.21x** | pim | **2.20x** | 2.25x | 1.5029 (ok) |
| Q12 | 42,148 (0.070%) | 1 | 237.3 | 0.0828 | 0.061 | 0.1563 | 0.3338 (`base_B_date`) | **2.14x** | pim | **2.12x** | 3.17x | 1.5028 (ok) |
| Q13 | 9,501 (0.016%) | 1 | 237.3 | 0.0828 | 0.0512 | 0.1465 | 0.297 (`base_B_date`) | **2.03x** | pim | **2.02x** | 3.31x | 1.5069 (ok) |
| Q21 | 497,009 (0.829%) | 1 | 374.6 | 0.1307 | 0.2413 | 0.3845 | 0.8233 (`base_B_part`) | **2.14x** | pim | **2.14x** | 2.75x | 1.8172 (ok) |
| Q22 | 96,682 (0.161%) | 1 | 374.6 | 0.1307 | 0.1085 | 0.2517 | 0.5939 (`base_B_part`) | **2.36x** | pim | **2.35x** | 3.73x | 1.7848 (ok) |
| Q23 | 12,134 (0.020%) | 1 | 374.6 | 0.1307 | 0.0696 | 0.2128 | 0.514 (`base_B_part`) | **2.42x** | pim | **2.41x** | 4.24x | 1.7229 (ok) |
| Q31 | 2,196,234 (3.661%) | 3 | 576.8 | 0.2012 | 0.6697 | 0.8834 | 1.7172 (`base_A`) | **1.94x** | pim | **1.94x** | 1.96x | 2.213 (ok) |
| Q32 | 87,593 (0.146%) | 3 | 576.8 | 0.2012 | 0.1228 | 0.3365 | 0.7434 (`base_B_cust`) | **2.21x** | pim | **2.20x** | 3.46x | 1.6283 (ok) |
| Q33 | 3,307 (0.006%) | 3 | 886.8 | 0.3094 | 0.0717 | 0.3936 | 0.9544 (`base_B_cust`) | **2.42x** | pim | **2.42x** | 4.91x | 1.6344 (ok) |
| Q34 | 59 (0.000%) | 3 | 886.8 | 0.3094 | 0.065 | 0.3869 | 0.3499 (`base_B_date`) | **0.90x** | pim | **0.90x** | 4.97x | 1.6369 (ok) |
| Q41 | 977,326 (1.629%) | 2 | 588.1 | 0.2052 | 0.485 | 0.7027 | 1.6953 (`base_A`) | **2.41x** | pim | **2.41x** | 2.43x | 4.8814 (ok) |
| Q42 | 234,575 (0.391%) | 3 | 737.9 | 0.2574 | 0.2229 | 0.4929 | 1.6422 (`base_B_sel`) | **3.33x** | pim | **3.32x** | 3.38x | 2.4438 (ok) |
| Q43 | 4,662 (0.008%) | 3 | 737.9 | 0.2574 | 0.084 | 0.354 | 0.7143 (`base_B_sel`) | **2.02x** | pim | **2.01x** | 4.35x | 2.5166 (ok) |

**Geomeans (all 13 queries):** PIM **2.12x**, Gated **2.12x**, Oracle **2.14x**, Bank share **3.33x**.

**By flight (gated / bank share):** F1: **2.11x** (2.87x), F2: **2.30x** (3.52x), F3: **1.75x** (3.59x), F4: **2.52x** (3.29x).

**Total time across 13 queries:** Fair GPU baseline **10.98 ms** → Gated PIM **4.99 ms** (**2.20x** on total time).

**Offload gate note (out-of-sample, calibrated on TPC-H `r2_chains.csv`):** All 13 queries are eligible; the gate chooses `pim` on 13/13 and is right on 12/13. On **Q34**, the GPU's `Dec1997`-first plan (`0.3499 ms`, 120 MB scan) beats PIM (`0.3869 ms`, 5-bound 2-OR-group bank scan = `0.3094 ms`); the gate estimated GPU `0.3425 ms` vs PIM `0.3257 ms` (underestimating the 5-bound bank scan by 0.012 ms).


## 3. Verification

- **DuckDB exactness:** All 13 bank bitmaps (`ssb/pim/run_ssb.py`) and all 13 end-to-end GPU aggregates across all plans and all 3 runs (`ssb/pim/gpu/ssb_bench`) match DuckDB SF10 exactly.

- **RTL replay `[rtl]` (`tpch/sortjoin/rtl/tb_sjchan.sv`, `rtl/src/*.sv` unchanged):**

  - `ssb_q11_ch0`: 529 commands, 160 PRD words compared, **0 errors** (`per_kind={'PMC': 10, 'CFG': 30, 'PCMP': 320, 'PRD': 160}`)

  - `ssb_q21_ch0`: 839 commands, 160 PRD words compared, **0 errors** (`per_kind={'PMC': 10, 'CFG': 20, 'PCMP': 640, 'PRD': 160}`)

  - `ssb_q33_ch0`: 1679 commands, 160 PRD words compared, **0 errors** (`per_kind={'CFG': 50, 'PCMP': 1440, 'PMC': 20, 'PRD': 160}`)

  - `ssb_q42_ch0`: 1339 commands, 160 PRD words compared, **0 errors** (`per_kind={'PMC': 10, 'CFG': 40, 'PCMP': 1120, 'PRD': 160}`)
