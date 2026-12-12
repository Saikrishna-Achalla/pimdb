# Execution Plan: Full 22-Query TPC-H SF10 Evaluation (Tier 1: Sirius Engine vs. Tier 2: Bare-Metal CUDA)

## 0. Goal & Deliverables

Evaluate **Sieve** (`rtl/src/*.sv` + `SieveTile` layout, **0 hardware changes**, **0 copied/denormalized dimension columns**) across **all 22 TPC-H queries (`Q1`–`Q22`) at Scale Factor 10 (SF10)** under two complementary evaluation tiers, producing two 22-query comparison graphs and backing CSVs for the paper:

1. **Tier 1 — End-to-End GPU Analytics Engine (`Sirius` Alone vs. `Sirius + Sieve`):**
   - **Baseline (`Sirius Alone`):** Unmodified Sirius (`/home/sai/cs254_project/sirius`) running all 22 TPC-H SF10 queries with tables pinned in GPU memory (`tier='gpu'`), capturing full engine behavior (SQL planning + `libcudf` multi-kernel execution, hash-table builds/probes, intermediate allocations, and host orchestration).
   - **With PIM (`Sirius + Sieve`):** Same Sirius engine with the same software stack for the query remainder, except PIM-offloaded filter and semi-join scans are replaced by Sieve (`bank_scan_ms [sim]` + phase/mode-switch/hand-off overheads + measured GPU helper charges for dictionary/window/survivor materialization) and Sirius executes the remaining joins/aggregations on the surviving rows (`sirius_rem`).
   - **Output CSV:** `/home/sai/cs254_project/results/tpch22_sirius_vs_pim.csv`
   - **Graph 1:** `/home/sai/cs254_project/results/plots/fig_tpch22_sirius_vs_pim.{pdf,png}`

2. **Tier 2 — Stripped-Down Hand-Written C++/CUDA Operator Chains (`Bare-Metal GPU-Only` vs. `Bare-Metal GPU + Sieve`):**
   - Strip away SQL parsing/planning and `libcudf`/Sirius runtime bloat. Run lean C++/CUDA chains of generic operators (`tpch/gpu/ops.cuh` + `tpch/sortjoin/gpu/ops_join.cuh`) directly on the RTX 5070 over the exact same `SieveTile` data layout (sorted primary/foreign keys, hierarchical surrogate keys on `customer`/`supplier`, forward-sorted string dictionaries).
   - **Baseline (`Bare-Metal GPU-Only`):** Fastest generic C++/CUDA operator chain per query on `SieveTile` (measured on RTX 5070).
   - **With PIM (`Bare-Metal GPU + Sieve`):** Sieve simulated bank phases + hand-off gaps + measured C++/CUDA dimension/window/remainder kernels, governed by the cost-based offload gate.
   - **Output CSV:** `/home/sai/cs254_project/results/tpch22_baremetal_vs_pim.csv`
   - **Graph 2:** `/home/sai/cs254_project/results/plots/fig_tpch22_baremetal_vs_pim.{pdf,png}`

3. **Consolidated Summary Report:**
   - `/home/sai/cs254_project/results/tpch22_full_summary.md` (all 22-query tables, geomeans, total suite times, DuckDB exactness sign-off, and RTL invariance check).

---

## 1. Non-Negotiable Rules & Measurement Hygiene

1. **Zero RTL changes:** `git diff rtl/src/` MUST remain empty (`0` gates added). Every PIM scan must compile through `/home/sai/cs254_project/common/pim_compiler.py` and simulate with `pimdep_es` (24 GDDR7 channels × 16 banks, early row switch `k=14`, slowest channel reported).
2. **Zero schema denormalization:** Do **not** copy dimension columns into `lineitem`, `orders`, or `partsupp`. (In particular, `Q14` and `Q19` must use `part` dictionary filtering + semi-join/GPU probe rather than earlier denormalized `li_q14_dn` / `li_q19_dn` tables; see Section 3.)
3. **Exclusive GPU lock:** Every binary or script touching the RTX 5070 (`run_sirius.sh`, `nsys`, `survivor_gather_str`, `job_gpu_ops`, `sj_bench`, `tpch22_bench`, etc.) **must** acquire `/home/sai/cs254_project/pim_exploration/.gpu.lock` via `flock /home/sai/cs254_project/pim_exploration/.gpu.lock <cmd>`. Check `nvidia-smi` before starting batches. **Never run `ncu`.**
4. **Python & Toolchain Paths:**
   - Python with DuckDB/NumPy/PyArrow/Matplotlib: `/home/sai/cs254_project/tpch_q1_analysis/venv/bin/python -I`
   - DuckDB + Sirius CLI: `/home/sai/cs254_project/sirius/sirius-duckdb/build/release/duckdb`
   - Sirius runner & config: `/home/sai/cs254_project/pim_exploration/sf10_all/scripts/run_sirius.sh` (uses `sirius.yaml`, 0.85 GPU memory pool)
   - CUDA compiler (`nvcc` 13.5): follow `/home/sai/cs254_project/tpch/sortjoin/gpu/build.sh` and `/home/sai/cs254_project/job/gpu/build.sh`
5. **Exactness against DuckDB CPU SF10:**
   - Every query `Q1`–`Q22` in **both** Tier 1 (`Sirius Alone` and `Sirius + Sieve`) and Tier 2 (`Bare-Metal GPU-Only` and `Bare-Metal GPU + Sieve`) must match DuckDB CPU SF10 (`tol = 1e-9` on floating-point aggregates, exact row count and ordering). Record `duckdb_ok` per query; `22/22` must pass before plotting.
6. **Honest PIM Phase & Helper Cost Charging (same formula across all queries):**
   - Per PIM phase (`common/pim_compiler.py`):
     $$\text{pim\_phase\_ms} = \text{bank\_scan\_ms}_{[\text{sim}]} + 27 \cdot t_{\text{CK}} + 2 \times 150\,\text{ns} + 2 \times \text{GAP\_MS}$$
     where $\text{GAP\_MS} = 0.0061\,\text{ms}$ (`ssb/pim/results/ssb_summary.json["gap_ms"]`).
   - Multiple dependent PIM phases (e.g., `orders` scan $\to$ window cut $\to$ `lineitem` scan) pay `PHASE` once per phase. Independent tables scanned in the same phase sum their `bank_scan_ms` inside one phase (as in `job/pim/compose.py`).

---

## 2. Unified `SieveTile` Layout for TPC-H SF10

Build/extend a single unified SF10 layout directory (reuse `/home/sai/cs254_project/tpch/sortjoin/build_layout.py` and `part_dict_phase1.py`, extending only the missing columns needed by the newly added queries so existing caches remain intact; write new artifacts under `/home/sai/cs254_project/tpch/full22/cache/`):

- **Table sort orders & Method B low-byte columns (already built in `tpch/sortjoin/cache/`):**
  - `lineitem` (`59,986,052` rows): sorted by `(o_custkey_renum, l_orderkey)` (tree layout `tree.npz`) or `l_orderkey` (`li.npz`); carries `olow` (`uint8 = orank & 255`) + per-512-row `base_lineitem.npy` (max span 157 < 256, 0 padding).
  - `orders` (`15,000,000` rows): sorted by `o_orderkey` (or `(o_custkey_renum, o_orderkey)` in tree layout); carries `clow` (`uint8 = custrank & 255`) + per-512-row base.
  - `partsupp` (`8,000,000` rows): sorted by `ps_partkey`; carries `plow` (`uint8 = prank & 255`, max span 128 < 256, 0 padding).
  - `customer` (`1,500,000` rows), `part` (`2,000,000` rows), `supplier` (`100,000` rows), `nation` (`25` rows), `region` (`5` rows).
- **Method A hierarchical surrogate keys (already built in `supp.npz`, `cust.npz`):**
  - `s_suppkey` and `c_custkey` renumbered by `(n_regionkey, n_nationkey, old_key)` so any `region` or `nation` predicate on `supplier` or `customer` becomes a single contiguous integer range `lo <= key <= hi` (`PCMP`).
- **Forward-sorted dictionary codes (Rule 1 of `common/pim_compiler.py`):**
  - Already encoded for `lineitem` (`rf`, `ls`, `instruct`, `mode`) and `part` (`p_brand`, `p_type`, `p_container`, `p_name`).
  - Add forward-sorted codes as needed for `orders` (`o_orderstatus`, `o_orderpriority`, `o_comment`), `customer` (`c_mktsegment`, `c_phone` or its 2-byte prefix / sorted `c_phone` code where `substring(c_phone, 1, 2)` maps cleanly to contiguous prefix ranges!), and `supplier` (`s_comment`).

---

## 3. All 22 Queries (`Q1`–`Q22`): Current Repo Status & Exact Implementation Spec

### Inventory Summary
- **Already in `tpch/sortjoin/` (11 queries):** `Q2, Q3, Q4, Q5, Q7, Q8, Q10, Q17, Q19, Q20, Q21` — have Tier 2 bare-metal CUDA + `pimdep_es` bank simulation (`results/sf10_tpch_ssb_summary.csv`). Need **Tier 1 (`sirius_rem`)**.
- **Already in `tpch/` filter suite (5 additional queries):** `Q1, Q6, Q12, Q14, Q15` — have `tpch_bench.cu` bare-metal CUDA and earlier `HILLCLIMB.md` Sirius runs, **but** need:
  1. Re-simulation of bank scans via `common/pim_compiler.py` (`pimdep_es` with early row switch `k=14`) for uniform simulator timing across all 22 queries.
  2. Normalization of `Q14` (replace denormalized `p_type` on `lineitem` with `lineitem` `l_shipdate` PIM scan + GPU `part` dictionary lookup on the ~1.25% `lineitem` survivors, zero copied columns!).
  3. Uniform Tier 1 (`Sirius` + `sirius_rem` `gpu_span_job.py`) & Tier 2 (`SieveTile`) timing entries.
- **Remaining 6 queries to add to both Tier 1 and Tier 2:** `Q9, Q11, Q13, Q16, Q18, Q22`.

### Per-Query PIM & Remainder Spec for the 11 Non-`sortjoin` Queries

| Query | PIM-Eligible Scan(s) & Operators (`common/pim_compiler.py`) | Gate / Offload Behavior | Tier 1 (`sirius_rem` Remainder) | Tier 2 (Bare-Metal C++/CUDA Plan) |
|---|---|---|---|---|
| **Q1** | `lineitem`: `l_shipdate <= '1998-09-02'` (`PCMP` 16b) | **98.6% pass rate $\to$ Gate keeps on GPU (`1.00×`)** | Gate rejects offload $\to$ runs `Sirius Alone` (+ gate check ~0.005 ms) | Reuse `tpch/gpu/tpch_bench.cu` Q1 (6-group direct array aggregation); gated PIM = GPU-only |
| **Q6** | `lineitem`: `l_shipdate` (`PCMP` 16b) + `l_discount` (`PCMP` 8b) + `l_quantity` (`PCMP` 8b), 1.9% survivors | **Offload (`pim`)** | Survivor `lineitem(l_extendedprice, l_discount)` $\to$ Sirius `SUM(l_extendedprice * l_discount)` | Reuse `tpch_bench.cu` Q6 (`cmp_mask` vs. PIM bitmap $\to$ `select_mask` + dot-product sum) |
| **Q9** | `part`: unanchored `p_name LIKE '%yellow%'` runs `cudf::strings::like` / CUDA substring scan on `part` dictionary (2M entries $\to$ ~5.4% `part` bitmap `S_p`); **`partsupp` (8M rows, sorted by `ps_partkey`)**: `PSEL` windowed semi-join on `plow`! (`lineitem.l_partkey` is unsorted $\to$ not scanned in PIM) | **Offload `partsupp` semi-join** (if gate approves 8M-row `partsupp` scan; `lineitem` stays on GPU) | Replace `part` & `partsupp` with surviving `part(p_partkey)` and `partsupp(ps_partkey, ps_suppkey, ps_supplycost)`; Sirius joins with `lineitem`, `orders`, `supplier`, `nation` and groups by `(nation, o_year)` | GPU builds `part` bitmap `S_p`, filters/gathers `partsupp` (via GPU or PIM `PSEL` bitmap) into compact `(partkey, suppkey) -> supplycost` lookup, scans `lineitem` probing `S_p`, looks up `supplycost`, `o_year`, `s_nation`, aggregates `25 × 7` array |
| **Q11** | **`partsupp` (8M rows)**: with Method A renumbered `s_suppkey`, `n_name = 'GERMANY'` is a single `PCMP` 32b range check `lo <= ps_suppkey <= hi` (~4% = 320K survivors)! | **Offload `partsupp` (`pim`)** | Survivor `partsupp(ps_partkey, ps_supplycost, ps_availqty)` (already filtered to Germany!) $\to$ Sirius runs `GROUP BY ps_partkey HAVING SUM(...) > 0.00001 * total ORDER BY value DESC` (no `supplier`/`nation` join needed!) | Since `partsupp` is sorted by `ps_partkey`, both GPU-only (`PCMP`-equivalent range filter on `ps_suppkey`) and PIM (`PRD` bitmap) feed segmented/hash sum by `ps_partkey`, threshold filter, and sort |
| **Q12** | `lineitem`: `l_shipmode IN ('MAIL','SHIP')` (`PCMP` or `PSEL_CONST` 8b) + `l_receiptdate` range (`PCMP` 16b) + `l_commitdate < l_receiptdate` (`PLD_ROW + PCC`) + `l_shipdate < l_commitdate` (`PLD_ROW + PCC`), ~0.52% survivors! | **Offload (`pim`)** | Survivor `lineitem(l_orderkey, l_shipmode)` $\to$ Sirius joins with `orders(o_orderkey, o_orderpriority)` and groups by `l_shipmode` | `lineitem` filter (GPU vs. PIM bitmap) $\to$ direct gather `o_orderpriority[orank]` (dense rank lookup!) $\to$ 2×2 counter aggregation |
| **Q13** | `orders`: `o_comment NOT LIKE '%special%requests%'` — unanchored two-wildcard `LIKE` on 15M unique strings (~98.9% pass rate); cannot run in fixed-function PU | **Ineligible / GPU (`1.00×`)** | Not offloaded $\to$ `Sirius Alone` | GPU string scan on `o_comment` $\to$ per-customer order counter `count[c_custkey]` (1.5M ints) $\to$ histogram `custdist[c_count]` |
| **Q14** | `lineitem`: `l_shipdate` 1-month range (`PCMP` 16b, ~1.25% = 750K survivors); `part` (`2M` rows): `p_type LIKE 'PROMO%'` (`PCMP` 8b prefix range on sorted `p_type` dict!) | **Offload `lineitem` (`pim`)** (gate evaluates `part` 2M scan vs. GPU array lookup) | Survivor `lineitem(l_partkey, l_extendedprice, l_discount)` $\to$ Sirius joins with `part` and computes `100 * SUM(CASE PROMO...) / SUM(...)` | `lineitem` `l_shipdate` filter (GPU vs. PIM bitmap) $\to$ gather `l_partkey, price, disc` for 750K survivors $\to$ lookup `is_promo[l_partkey]` $\to$ two scalar reductions |
| **Q15** | `lineitem`: `l_shipdate` 3-month range (`PCMP` 16b, ~3.78% = 2.27M survivors) | **Offload (`pim`)** | Survivor `lineitem(l_suppkey, l_extendedprice, l_discount)` $\to$ Sirius aggregates `revenue(supplier_no)`, finds `MAX`, joins `supplier` | `lineitem` `l_shipdate` filter (GPU vs. PIM bitmap) $\to$ atomic/array sum into `rev[100,001]` by `l_suppkey` $\to$ max reduction + `supplier` lookup |
| **Q16** | **`part` (2M rows)**: `p_brand <> 'Brand#21'` (`PCMP` 8b `inv=1`) + `p_type NOT LIKE 'MEDIUM PLATED%'` (`PCMP` 8b prefix range `inv=1`) + `p_size IN (38,2,8,31,44,5,14,24)` (`PSEL_CONST` 8b, `p_size <= 50` fits in 256-bit mask!), ~14.8% survivors $\to$ **`partsupp` (8M rows, sorted by `ps_partkey`)**: `PSEL` windowed semi-join on `plow`! (`s_comment LIKE '%Customer%Complaints%'` on 100K `supplier` rows runs on GPU in <0.02 ms) | **Offload `part` + `partsupp` chain** (gate checks `part` 2M phase vs. GPU; `partsupp` 8M `PSEL` offloaded) | Surviving `partsupp(ps_partkey, ps_suppkey)` + surviving `part(p_partkey, p_brand, p_type, p_size)` + `supplier` complaints filter $\to$ Sirius runs `COUNT(DISTINCT ps_suppkey) GROUP BY p_brand, p_type, p_size ORDER BY ...` | `part` filter (GPU vs. PIM) + `supplier` complaint bitmap (100K strings on GPU) $\to$ `partsupp` semi-join (GPU vs. PIM `PSEL`) + `!bad_supp[ps_suppkey]` $\to$ sort/group `(brand, type, size, suppkey)` for `COUNT(DISTINCT)` |
| **Q18** | Outer query after `HAVING sum(l_quantity) > 300`: subquery must scan `lineitem.l_quantity` on GPU (no pre-agg filter; segmented sum on `l_orderkey`-sorted `lineitem` yields ~570 qualifying orders out of 15M = 0.0038%!). Then `orders` / `lineitem` outer semi-join has ultra-sparse `S_o` (~570 set bits) | **Check gate honestly:** because `lineitem` is sorted by `l_orderkey` and `o_off` / index lookup touches only ~570 orders (~2,300 rows) directly on GPU in microseconds, GPU-only `O`-plan will beat a full-table PIM scan $\to$ gate keeps on GPU (`1.00×`) in Tier 2; in Tier 1 check whether `HAVING` subquery cannot be offloaded to PIM (**no pre-agg filter $\to$ honest `1.00×` ineligible in Tier 1 as well!**) | No row-eliminating `WHERE` predicate before `GROUP BY l_orderkey HAVING SUM(l_quantity) > 300` $\to$ **Ineligible (`1.00×`, `Sirius Alone`)** | Segmented sum of `l_quantity` per order on sorted `lineitem` (GPU) $\to$ ~570 qualifying orders $\to$ gather `orders`, `customer`, `lineitem` rows $\to$ top-100 sort |
| **Q22** | **`customer` (1.5M rows, sorted by `c_custkey`)**: encode 2-char country prefix `cntry = int(c_phone[0:2])` (or forward-sorted `c_phone` code where each 2-digit prefix is a contiguous code range; note `'11','16','20','21','24','31','34'` on 8-bit `cntry` `0..99` is 1 `PSEL_CONST` op!) + `c_acctbal > 0` (`PCMP`) / `c_acctbal > avg` (`PCMP`) + `NOT EXISTS (orders)` = **`PSEL` anti-semi-join (`inv=1`)** on `customer` against the 1.5M-bit `has_order` bitmap built from `orders.o_custkey`! | **Evaluate with gate** (1.5M-row `customer` scan is ~0.002 ms bank scan + 0.0125 ms phase overhead vs. GPU scan; let cost gate decide honestly!) | If offloaded: GPU builds `has_order` bitmap + `avg(c_acctbal)` (or PIM pass 1 filters `cntry` & `acctbal > 0` for `avg`, pass 2 runs `cntry` + `acctbal > avg` + `!has_order`), hands ~60K surviving `customer(cntrycode, c_acctbal)` rows to Sirius for `GROUP BY cntrycode` | Build `has_order[1.5M]` bitmap from `orders.o_custkey` on GPU $\to$ Pass 1 `avg(c_acctbal)` for `cntry IN (...) AND acctbal > 0` $\to$ Pass 2 filter `cntry IN (...) AND acctbal > avg AND !has_order[custkey]` (GPU vs. PIM) $\to$ 7-bucket count & sum |

*(Double-check `Q18` and `Q13`: having 3–5 queries out of 22 where PIM is honestly inapplicable or gated to GPU at `1.00×` — like `Q1, Q2, Q8, Q13, Q17, Q18` — makes the 22-query plots credible and matches real ISCA workload suites!)*

---

## 4. Step-by-Step Execution Pipeline

### Phase A: Tier 1 Baseline — `Sirius Alone` Across All 22 Queries (`Q1`–`Q22`)

1. Create `/home/sai/cs254_project/tpch/full22/` with subdirectories `sirius_alone/`, `sirius_rem/`, `pim/`, `baremetal/`, `scripts/`.
2. **Row-group hygiene (critical lesson from `tpch/HILLCLIMB.md` Step 0):**
   - Check the row-group count of `/home/sai/cs254_project/sirius/test_datasets/tpch_parquet_sf10/lineitem/*.parquet` (56 row groups, ~1,071,448 rows per group).
   - Run `Sirius Alone` on all 22 queries using `tpch/sortjoin/gpu/sirius_alone.sh` (15 iterations = 3 warm-up + 12 timed, `sirius.yaml`, `tier='gpu'` pinned columns, DuckDB CPU exactness check via `parse_timing.py`).
3. **Measure exact `nsys` GPU execution window (`exec_median_ms`, no idle sleeps!) for all 22 queries:**
   - Exactly as in `/home/sai/cs254_project/job/scripts/rerun_span.sh` + `/home/sai/cs254_project/job/scripts/gpu_span_job.py`, run `nsys profile` over the 15-iteration timing script (without `--sleep`, so GPU clocks do not drop!) under `flock .gpu.lock`, export to SQLite, and extract:
     - `sirius_wall_ms` (`timing.json["median_ms"]`, with planning)
     - `sirius_exec_ms` (`gpu_span.json["exec_median_ms"]`, `QueryBegin: transparent_execution` to `QueryEnd`, without planning)
     - `original_planning_ms = max(0.0, sirius_wall_ms - sirius_exec_ms)`

### Phase B: Unified PIM Plans, Simulation & Verification for All 22 Queries

1. Write `/home/sai/cs254_project/tpch/full22/pim/plan_and_sim_all22.py` using `/home/sai/cs254_project/common/pim_compiler.py`:
   - For the 11 `sortjoin` queries (`Q2, Q3, Q4, Q5, Q7, Q8, Q10, Q17, Q19, Q20, Q21`), import or reproduce the exact validated plans and simulated `bank_scan_ms` from `tpch/sortjoin/r2/` and `tpch/sortjoin/part_dict_phase1.py` (verify identical bitmaps and `scan_ms`).
   - For the remaining 11 queries (`Q1, Q6, Q9, Q11, Q12, Q13, Q14, Q15, Q16, Q18, Q22`), compile the PIM ops via `common/pim_compiler.py`, run `eval_ops()` on SF10 data, verify the survivor bitmaps **bit-for-bit against DuckDB**, and simulate 24-channel `pimdep_es` (`k=14`) to obtain `bank_scan_ms` and `pim_phase_ms`.
   - Run Verilator RTL replay (`tpch/sortjoin/rtl/tb_sjchan.sv`, channel 0) on at least one representative new query from the added set (e.g., `Q11`, `Q12`, `Q16`) to confirm `0` RTL errors on unchanged `rtl/src/*.sv`.

### Phase C: Tier 1 PIM Path — `Sirius + Sieve` Remainder Execution & Composition (`Q1`–`Q22`)

Follow the exact architecture of `/home/sai/cs254_project/job/pim/{make_rem.py, gpu_charges.py, compose.py}` and `/home/sai/cs254_project/tpch/HILLCLIMB.md`:

1. **Generate Survivor Parquet Tables & Remainder SQL (`make_rem_tpch22.py`):**
   - For every query where PIM filters/semi-joins one or more tables (`lineitem`, `orders`, `partsupp`, `part`, `customer`):
     - Write only the surviving rows (in record order) and only the columns referenced by the remainder of the query to `tpch/full22/cache/rem/q<N>_<table>.parquet` using `(FORMAT PARQUET, ROW_GROUP_SIZE 1071448)` so Parquet metadata overhead never exceeds the base table.
     - Rewrite the SQL query to read the survivor table(s), dropping predicates already resolved in PIM while keeping all remaining joins, expressions, `GROUP BY`, `HAVING`, `ORDER BY`, and `LIMIT`.
     - **Pre-check in DuckDB CPU:** Run the remainder SQL in DuckDB CPU and assert exact equality (`1e-9` float tolerance) against the original TPC-H `q<N>.sql` output **before** launching Sirius!
2. **Measure GPU Helper Charges (`gpu_charges_tpch22.py`, under `.gpu.lock`):**
   - Charge every GPU operation required to feed or consume the PIM phase:
     - `dict_like_ms`: GPU dictionary `LIKE` scan if an unanchored substring `LIKE` produces a dimension bitmap (e.g. `Q9` `p_name LIKE '%yellow%'`, `Q16` `s_comment`).
     - `dim_win_ms`: GPU dimension filter / bitmap build + 256-bit window cut (`win` from `sj_bench` or `job_gpu_ops`) for every `PSEL` windowed semi-join (`Q3, Q4, Q5, Q7, Q9, Q10, Q16, Q20, Q21`, etc.).
     - `survivor_ms`: `tpch/gpu/survivor_gather_str` (or `survivor_gather`) compacting the PIM survivor bitmap + needed columns into the survivor table buffer handed to Sirius, plus `GAP_MS` per helper stage.
3. **Run Sirius on the Remainder (`run_sirius_rem_tpch22.sh`, under `.gpu.lock`):**
   - Run 15 iterations (`pin` mode, `sirius.yaml`) + `nsys` `gpu_span_job.py` (no idle sleeps) to measure `remainder_exec_ms` and verify `gpu_equals_cpu == True` against DuckDB CPU!
   - *(Edge case: if any query has Sirius remainder failure on tiny/empty tables or unsupported SQL rewrite construct, check `Sirius` log immediately and keep standard table aliases/types matching `orig/q<N>.sql` so Sirius never falls back to CPU.)*
4. **Apply Cost Gate & Compose Tier 1 (`compose_tier1_sirius.py`):**
   - Apply the uniform cost-based offload gate (calibrated once, never hand-picked per query):
     - Queries with no eligible pre-agg scan (`Q13, Q17, Q18`) or rejected by the pass-rate/cost gate (`Q1`, and check `Q2`/`Q8`/`Q22` via the gate model) stay on `Sirius Alone` (`gate_pick = "gpu"`, adding only `gate_cost_ms`).
   - Compute both timing bases for every `Q1`–`Q22`:
     - **Without SQL planning (GPU Engine Execution Time):**
       $$\text{sirius\_pim\_exec\_ms} = \text{pim\_ms} + \text{gpu\_charges\_ms} + \text{remainder\_exec\_ms} + \text{gate\_cost\_ms}$$
       $$\text{speedup\_exec} = \frac{\text{sirius\_exec\_ms}}{\text{sirius\_pim\_exec\_ms}}$$
     - **With SQL planning (End-to-End Wall Time, charging original query's planning per `HILLCLIMB.md`):**
       $$\text{sirius\_pim\_wall\_ms} = \text{sirius\_pim\_exec\_ms} + \text{original\_planning\_ms}$$
       $$\text{speedup\_wall} = \frac{\text{sirius\_wall\_ms}}{\text{sirius\_pim\_wall\_ms}}$$
   - Write `/home/sai/cs254_project/results/tpch22_sirius_vs_pim.csv` with all 22 rows + geomeans + totals.

### Phase D: Tier 2 — Bare-Metal C++/CUDA Operator Chains Across All 22 Queries (`Q1`–`Q22`)

1. **Reuse Existing Validated Measurements (`11 + 5` queries):**
   - `Q2, Q3, Q4, Q5, Q7, Q8, Q10, Q17, Q19, Q20, Q21`: already measured under identical rules (RTX 5070, 256 MB L2 scrub, 1 warm-up + median of 25 reps × 3 runs, DuckDB verified) in `results/sf10_tpch_ssb_summary.csv`.
   - `Q1, Q6, Q12, Q14, Q15`: reuse/extend `tpch/gpu/tpch_bench.cu` (`ops.cuh`) so:
     - All 5 follow the exact same measurement protocol (256 MB L2 scrub before each rep, 1 warm-up + 25 reps × 3 runs under `.gpu.lock`, `ALL RESULTS MATCH DUCKDB`).
     - `Q14` uses normalized `part` lookup (no copied `p_type` on `lineitem`).
     - `Q12` and `Q14` both evaluate the best GPU-only predicate order against `pimdep_es` PIM scan + CUDA remainder.
2. **Implement New Bare-Metal C++/CUDA Chains for `Q9, Q11, Q13, Q16, Q18, Q22` (`tpch/full22/baremetal/tpch_extra_bench.cu`):**
   - Build strictly out of generic reusable operators (`ops.cuh` + `ops_join.cuh`: range/set filter, bitmap probe, windowed probe, gather, dictionary prefix/substring filter, segmented reduce, hash/array group-by, radix/top-k sort) — **no fused single-pass query-specific kernels**.
   - Measure both:
     - **GPU-only baseline (`base_ms`):** best operator ordering on the `SieveTile` layout (allowed to use sorted keys, renumbered keys, and sorted dictionary codes fairly!).
     - **PIM path (`pim_ms` & `gated_ms`):** simulated `pimdep_es` phases + `PHASE` overhead + measured CUDA `dim` / `win` / `rem` kernels + cost-based offload gate (`common/pim_compiler.py` / `tpch/sortjoin/r2` gate).
   - Verify all 6 outputs match DuckDB SF10 (`ref_q<N>.txt`).
3. **Assemble Consolidated Tier 2 Table (`compose_tier2_baremetal.py`):**
   - Write `/home/sai/cs254_project/results/tpch22_baremetal_vs_pim.csv` containing all 22 rows (`Q1`–`Q22` in numerical order) with columns:
     `query, eligible, gate_pick, bank_scan_ms, pim_phase_ms, gpu_rem_ms, base_ms, pim_ms, gated_ms, sp_ungated, sp_gated, bank_share, duckdb_ok, note`.

---

## 5. Generating the Two Publication Graphs (`plot_tpch22.py`)

Write `/home/sai/cs254_project/results/plot_tpch22.py` to generate **two clean, publication-ready 22-query bar charts** (matching the clean paper style in `results/plot_timings.py`, exported as both `.pdf` and `.png` at 300 DPI, and copy the `.pdf` figures into `/home/sai/cs254_project/project_report/figures/`):

1. **Graph 1 — `fig_tpch22_sirius_vs_pim.{pdf,png}` (End-to-End Sirius Engine: All 22 TPC-H SF10 Queries):**
   - X-axis: `Q1` through `Q22` + `Geomean` bar/callout.
   - Paired bars per query:
     - Left bar: **Sirius (GPU Engine Alone)** (stacked or annotated to show SQL planning vs. GPU execution, or plot GPU Engine Execution as primary with planning stacked lightly on top — include a clear 2-panel or stacked view so both **Engine Execution speedup** and **Full Wall-Time speedup** are immediately visible!).
     - Right bar: **Sirius + Sieve PIM** (stacked: `PIM scan + phase overhead`, `GPU helper/survivor gather`, `Sirius remainder execution`, and `planning` if full wall time; hatched gray/sand if `gate_pick == "gpu"` or ineligible).
   - Annotate per-query speedup (`X.XX×`) above each PIM bar and print suite geomean & total time saved in the title/legend.

2. **Graph 2 — `fig_tpch22_baremetal_vs_pim.{pdf,png}` (Stripped-Down C++/CUDA Operator Chains: All 22 TPC-H SF10 Queries):**
   - X-axis: `Q1` through `Q22` (note: if `Q1, Q9, Q13, Q18` are much taller than sub-millisecond queries like `Q2`–`Q7`, either use a broken Y-axis / capped axis with exact millisecond labels on clipped bars, OR a log/two-panel scale so sub-ms bars like `0.39 ms vs 0.67 ms` remain clearly legible alongside multi-ms queries!).
   - Paired bars per query:
     - Left bar: **Optimized C++/CUDA GPU-Only** (`base_ms`, layout-matched on `SieveTile`).
     - Right bar: **C++/CUDA + Sieve PIM** (`gated_ms`, stacked into `PIM bank scan`, `PIM phase/gate overhead`, and `GPU remainder`; hatched when kept on GPU by the cost gate).
   - Annotate per-query gated speedup (`X.XX×`) above every bar and display the 22-query geomean (plus geomean across offloaded queries).

---

## 6. Final Verification Checklist Before Completion

Before declaring done, run an automated check script verifying:
- [ ] `git diff rtl/src/` is empty (`0` lines changed).
- [ ] `tpch22_sirius_vs_pim.csv` has exactly **22** queries (`Q1`–`Q22`), no `NaN`s, and `duckdb_ok == True` on **22/22**.
- [ ] `tpch22_baremetal_vs_pim.csv` has exactly **22** queries (`Q1`–`Q22`), no `NaN`s, and `duckdb_ok == True` on **22/22**.
- [ ] No query uses copied/denormalized dimension columns (`Q14` and `Q19` verified normalized).
- [ ] Every PIM phase includes `27 * TCK_NS + 2 * 150 ns + 2 * 0.0061 ms`, and Tier 1 includes measured `survivor_gather` / `window` / `dict_like` GPU charges.
- [ ] Both figures (`fig_tpch22_sirius_vs_pim.pdf` and `fig_tpch22_baremetal_vs_pim.pdf`) exist in `results/plots/` and `project_report/figures/`, and `/home/sai/cs254_project/results/tpch22_full_summary.md` summarizes all numbers clearly.
