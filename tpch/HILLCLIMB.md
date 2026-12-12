# Hill-climb: Sirius + PIM over Sirius alone, TPC-H SF10 (Q1, Q6, Q12, Q14, Q15, Q19)

Score: geometric mean of (Sirius alone) / (Sirius + PIM), with planning (DuckDB `.timer` wall time, median of the 12
timed iterations). Also reported: the same without planning (nsys execution window).

Everything here is new files; nothing from the earlier method was overwritten.
- Runs: `sirius/run_hc.sh` (copy of `run_query.sh`, output under `results/hc/<run>/`), driven by `sirius/hc_batch.sh`
  (checks `nvidia-smi` before each query; GPU lock as before). Each iteration is measured in 3 separate runs
  (`r1`, `r2`, `r3`, ...); a case's value is the median over runs of its per-run median.
- Composition: `compose_hc.py` (same formula as `compose_bb.py`: PIM scan + 27 tCK + 2 x 150 ns mode switch +
  2 x measured hand-off gap + Sirius remainder, plus any extra GPU work an iteration charges).
- Sirius alone in this log is the best of four cases per timing basis: `alone`, `alone_norm` (the two original
  layouts) and their versions with the storage rule of iteration 1 (`alone_rg`, `alone_norm_rg`). This makes the
  baseline stronger than in NOTES.md, so the "before" numbers below are lower than the 0.99x quoted there.

## Step 0: where the remainder's extra time goes

Sirius' own log splits each query into planning (SQL `QueryBegin` to `QueryBegin: transparent_execution`), engine
(to `QueryEnd`) and the gap to the next statement (printing). From `results/sirius/q*/timing_summary.txt`
(earlier runs, 1 ms resolution):

| Case | Wall (ms) | Planning | Engine | Gap | Parquet row groups of the lineitem-side table |
|---|---|---|---|---|---|
| Q14 alone_norm (baseline) | 10 | 4 | 5 | 1 | 56 (original file) |
| Q14 bbrem_norm (remainder) | 12 | 8 | 4 | 0 | 488 |
| Q14 bbrem (remainder, denorm) | 12 | 8 | 4 | 0 | 488 |
| Q1 alone (baseline) | 53 | 4 | 48 | 0 | 56 |
| Q1 bbrem (remainder) | 65 | 12 | 52 | 1 | 488 |
| Q15 alone / bbrem | 11.5 / 13 | 4 / 7 | 7 / 5 | 0 / 1 | 56 / 488 |
| Q6 alone / bbrem | 12 / 8 | 4 / 6 | 8 / 2 | 0 / 0 | 56 / 488 |
| Q19 alone_norm / bbrem_norm | 23 / 23.5 | 5 / 10 | 18 / 13 | 1 / 1 | 56 / 488 |

Finding: the remainder loses on planning, not on the GPU and not on printing. Its engine time is lower than the
baseline's in every query except Q1, and the gap to the next statement is the same (0-1 ms). Planning grows from 4-5 ms
to 6-12 ms.

Why: the hand-off tables (`li_q*_bb*.parquet`) were written by DuckDB's `COPY` with its default row-group size of
122,880 rows, so they have 488 row groups against the original lineitem file's 56 (1,071,448 rows each). DuckDB
re-reads and parses the parquet footer of every file on every query (its parquet metadata cache is off by default), and
that work grows with row groups x columns. Planning time tracks the number of column chunks: 56 x 16 = 896 chunks
-> 4 ms; 488 x 3 = 1,464 (Q6) -> 6 ms; 488 x 4 = 1,952 (Q14) -> 8 ms; 488 x 7 = 3,416 (Q1) -> 12 ms. The same
holds for DuckDB on the CPU alone: `EXPLAIN` of a one-line query takes 2 ms on the original file, 3-4 ms on
`li_q14_bbn.parquet` and 5 ms on `li_q1_bb.parquet`. The same effect also slows the baseline's denormalized layout
(`li_q*_dn.parquet`, 489 row groups: Q14 alone 13 ms wall, 7 ms planning). The hand-off file is an artifact of
how the measurement feeds Sirius (a real system would hand over a GPU buffer, not a parquet file), so its storage
layout should not differ from the base table's.

Other candidate causes checked and ruled out by the same table: string columns (Q14's p_type is in both cases), a
join added back (bbrem and bbrem_norm plan the same), GPU caching (all tables are pinned the same way; engine time is
lower for the remainder), result printing (gap 0-1 ms in all cases). For Q1 the engine is also 4 ms slower (48 ->
52): 98.6 % of rows pass, so Sirius still compacts all six payload columns and additionally reads the flag.

## Iterations

All results matched DuckDB CPU in every run (`run_hc.sh` check, `gpu_equals_cpu`), and every hand-off SQL is checked
against the original query in DuckDB before it is written.

### Before (same session, same baseline): current method (`bbrem`, `bbrem_norm`)

`compose_hc.py cur bbrem,bbrem_norm r1,r2,r3` -> `results/hc/composed_cur.csv`

| Query | Sirius alone, with planning (ms) | Sirius + PIM | Speedup | No planning: alone | + PIM | Speedup |
|---|---|---|---|---|---|---|
| Q1 | 54.0 | 69.07 | 0.78x | 50.61 | 53.92 | 0.94x |
| Q6 | 12.0 | 10.10 | 1.19x | 8.71 | 2.61 | 3.34x |
| Q12 | 17.0 | 20.10 | 0.85x | 13.66 | 7.31 | 1.87x |
| Q14 | 9.0 | 14.07 | 0.64x | 6.24 | 5.30 | 1.18x |
| Q15 | 12.0 | 16.07 | 0.75x | 8.13 | 6.99 | 1.16x |
| Q19 | 23.5 | 27.17 | 0.86x | 18.66 | 15.23 | 1.23x |
| Geomean | | | **0.83x** | | | **1.46x** |

Per run (with planning): 0.85, 0.81, 0.83.

### Iteration 1: hand-off table keeps the base table's row-group size — KEPT

- Hypothesis: the remainder's extra planning time comes from the hand-off parquet's 488 row groups (step 0). Writing
  it with the base lineitem file's row-group size (1,071,448 rows, 56 groups) removes it.
- Rule (same for every query): every lineitem-side table handed to Sirius is written with `row_group_size 1071448`.
  The baseline gets the same treatment: Sirius alone is also run on the denormalized table and on lineitem
  narrowed to the query's pinned columns, both rewritten with the same row-group size (`alone_rg`, `alone_norm_rg`),
  and the best of the four baseline cases is used.
- Files: `sirius/make_hc_sql.py <sql_dir> <q> rg` (cases `hc_rg`, `hc_rg_norm`, and `alone_rg` for Q12, Q14, Q19),
  `sirius/make_hc_alone_narrow.py <sql_dir> <q> rg alone|alone_norm` (`alone_rg` for Q1, Q6, Q15; `alone_norm_rg`
  for Q12, Q14, Q19); tables `cache/sirius_sf10/li_q*_rg.parquet`.
- Planning drops to 2-4 ms for every case on a rewritten table (e.g. Q14 hc_rg_norm: 3 ms planning, 4 ms engine;
  Q1 hc_rg: 3 + 53).

`compose_hc.py rg hc_rg,hc_rg_norm r1,r2,r3` -> `results/hc/composed_rg.csv`

| Query | Alone, with planning (ms) | + PIM | Speedup | Alone, no planning | + PIM | Speedup |
|---|---|---|---|---|---|---|
| Q1 | 54.0 | 57.57 | 0.94x | 50.61 | 54.17 | 0.93x |
| Q6 | 12.0 | 4.10 | 2.92x | 8.71 | 2.43 | 3.59x |
| Q12 | 17.0 | 9.10 | 1.87x | 13.66 | 6.78 | 2.02x |
| Q14 | 9.0 | 7.07 | 1.27x | 6.24 | 4.36 | 1.43x |
| Q15 | 12.0 | 9.07 | 1.32x | 8.13 | 6.47 | 1.26x |
| Q19 | 23.5 | 18.17 | 1.29x | 18.66 | 14.56 | 1.28x |
| Geomean | | | **1.50x** | | | **1.58x** |

Per run (with planning): 1.48, 1.43, 1.48 (before: 0.85, 0.81, 0.83). Kept: every query gains by 3-11 ms with
planning, in all three runs. Worse than 1.0: Q1 (0.94x with planning, 0.93x without).

### Iteration 2: offload gate on the estimated pass rate — KEPT

- Hypothesis: Q1 loses because 98.6 % of rows pass; the bank filter removes nothing and Sirius pays for the flag. A
  gate that keeps such scans on the GPU makes Q1 equal to Sirius alone.
- Rule: offload a query's scan filters only if the estimated pass rate is below 0.5 (fixed in advance; any threshold
  from 0.05 to 0.95 gives the same decisions here). Estimate from per-block min/max of the filter columns (zone maps,
  one block per base-table row group), codes assumed uniform within a block, filters combined by
  product (AND) and p + q - pq (OR). Not offloaded -> Sirius alone + the estimate's cost. The estimate's cost
  (0.005-0.023 ms, timed) is charged to every query, offloaded or not.
- Files: `gate_hc.py` -> `results/hc/gate.json`; `compose_hc.py rg_gate hc_rg,hc_rg_norm r1,r2,r3 - results/hc/gate.json`.
- Estimates vs true pass rates: Q1 0.964 / 0.986 (not offloaded); Q6 0.018 / 0.019; Q12 0.038 / 0.043; Q14 0.012 /
  0.012; Q15 0.036 / 0.038; Q19 0.0033 / 0.0033 (offloaded).
- Result: Q1 57.57 -> 54.005 ms with planning (1.00x), 54.17 -> 50.62 ms without (1.00x). Geomean **1.509x** with
  planning (per run 1.494, 1.439, 1.485), **1.595x** without. Kept: a 3.5 ms change on Q1 in all three runs.

Note on drift: the same case measured in different rounds of runs moves by up to 1 ms (e.g. Q14 hc_rg 7 ms in
r1-r3, 8 ms in r4-r6). From iteration 3 on, every comparison is paired: the old and the new configuration and all
baseline cases are run in the same rounds, and both are composed from those rounds only.

### Iteration 3: flag as BOOLEAN instead of TINYINT — KEPT

- Hypothesis: `pim = 1` on a TINYINT column makes Sirius compare and build a boolean column before compacting; a
  BOOLEAN flag tested as `where pim` can be used as the filter directly. Same 1 B per row.
- Rule: the flag column is BOOLEAN and the remainder tests `pim` (every query).
- Files: `sirius/make_hc_sql.py <sql_dir> <q> bool` (cases `hc_bool`, `hc_bool_norm`; tables
  `li_q*_{bb,bbn}_bool.parquet`, same row-group size as iteration 1).
- Paired rounds r7, r8, r9 (BOOLEAN run first in each query, to rule out an order effect seen in r4-r6, where it ran
  second and won by the same margin):

| Query | Alone, with planning | + PIM (TINYINT) | + PIM (BOOLEAN) | Speedup BOOLEAN | Alone, no planning | + PIM TINYINT | + PIM BOOLEAN | Speedup BOOLEAN |
|---|---|---|---|---|---|---|---|---|
| Q1 | 54.0 | 54.005 (gate) | 54.005 (gate) | 1.00x | 50.92 | 50.92 | 50.92 | 1.00x |
| Q6 | 11.0 | 4.12 | 4.12 | 2.67x | 8.67 | 2.46 | 1.99 | 4.36x |
| Q12 | 17.0 | 9.12 | 8.12 | 2.09x | 13.74 | 6.52 | 5.89 | 2.33x |
| Q14 | 9.0 | 7.07 | 7.07 | 1.27x | 5.99 | 4.24 | 3.83 | 1.57x |
| Q15 | 11.0 | 9.57 | 9.07 | 1.21x | 7.97 | 6.74 | 5.97 | 1.34x |
| Q19 | 22.0 | 18.19 | 17.69 | 1.24x | 18.68 | 14.68 | 14.03 | 1.33x |
| Geomean | | 1.437x | **1.485x** | | | 1.584x | **1.746x** | |

Per run, with planning, TINYINT vs BOOLEAN: r7 1.437 / 1.485, r8 1.425 / 1.492, r9 1.473 / 1.541. Kept: every
run rises, the execution window drops 0.4-0.8 ms on every offloaded query, and Q12 gains 1 ms of wall time in the
paired runs (also in r4-r6: 9.0 vs 9.5-10). `compose_hc.py bool_gate_r789 hc_bool,hc_bool_norm r7,r8,r9 - results/hc/gate.json`.
Note the baseline in r7-r9 is 1 ms faster than in r1-r3 for Q6, Q15 and Q19 (drift), which is why the geomean is
below iteration 2's 1.509x even though nothing got slower.

### Iteration 4: hand Sirius a survivor table instead of a flag — KEPT

- Hypothesis: with a flag, Sirius still reads and compacts all 60 M rows of every payload column, and in the
  denormalized layout it carries 60 M copied strings through its filter (the reason Sirius is slow on that layout).
  If the GPU first gathers the rows the bank passed (0.3-4.3 % of rows), Sirius works on 0.2-2.6 M rows only.
- Rule (every offloaded query): the GPU turns the bitmap into a survivor table holding only the passing rows and only
  the columns the rest of the query needs; Sirius runs the original query minus the in-bank filters on it (Q12
  keeps its two column-against-column tests, Q19 its exact OR groups, all joins and aggregates). The survivor
  table is written as about 56 row groups (rows / 56 per group), like the base table, so its parquet metadata is not
  smaller than the base table's in row groups. Both layouts (denormalized `hc_sv`, normalized `hc_sv_norm`) are run
  and the better one per timing basis is used, including each layout's own gather charge.
- GPU charge for making the survivor table (measured on the RTX 5070 under the GPU lock, real data and the real
  bitmap, median of 30 after 3 warm-ups, host wall clock to stream sync):
  - layouts with only fixed-width columns: `gpu/survivor_gather_own` = `ops.cuh` `select_mask` (bitmap -> row ids)
    + one `gather<T>` per column;
  - layouts with string columns: `gpu/survivor_gather` = libcudf `apply_boolean_mask` on all columns (the bitmap used
    as the validity mask of an all-true BOOL8 column, so no expansion kernel; RMM pool allocator as in Sirius);
  - plus one more measured hand-off gap (0.005 ms) for the extra kernel boundary. No parquet write is charged.

  | Case | Columns gathered | Survivors | Gather (ms) |
  |---|---|---|---|
  | Q6 | extendedprice, discount | 1,139,264 | 0.242 (own) |
  | Q12 denorm | shipmode, commitdate, receiptdate, shipdate, o_orderpriority | 2,600,101 | 2.182 (libcudf) |
  | Q12 norm | orderkey, shipmode, commitdate, receiptdate, shipdate | 2,600,101 | 1.655 (libcudf) |
  | Q14 denorm | extendedprice, discount, p_type | 749,223 | 1.058 (libcudf) |
  | Q14 norm | partkey, extendedprice, discount | 749,223 | 0.215 (own) |
  | Q15 | suppkey, extendedprice, discount | 2,265,714 | 0.427 (own) |
  | Q19 denorm | quantity, extendedprice, discount, p_brand, p_container, p_size | 200,191 | 0.766 (libcudf) |
  | Q19 norm | partkey, quantity, extendedprice, discount | 200,191 | 0.152 (own) |

  For reference, libcudf on the fixed-width layouts was 3-4x slower (Q6 0.80, Q14 norm 0.73, Q15 0.96, Q19 norm
  0.57 ms); own kernels for the numeric columns plus libcudf for the strings alone was slower than libcudf on all
  columns for Q12 (0.52 + 1.17 ms for the norm layout).
- Files: `sirius/make_hc_sql.py <sql_dir> <q> sv` (tables `li_q*_{bb,bbn}_sv.parquet`), `gpu/dump_sg.py` (gather
  inputs from the hand-off tables into `cache/sg_sf10/`), `gpu/survivor_gather.cu` + `gpu/build_sg.sh`,
  `gpu/survivor_gather_own.cu` + `gpu/build_sgo.sh`, charges in `results/hc/extra_sv.json`;
  `compose_hc.py sv_gate_r10_12 hc_sv,hc_sv_norm r10,r11,r12 results/hc/extra_sv.json results/hc/gate.json`.
- Paired rounds r10, r11, r12 (survivor cases run first in each query, then the BOOLEAN flag cases, then baselines):

| Query | Alone, with planning | + PIM (flag) | + PIM (survivors) | Speedup | Alone, no planning | + PIM flag | + PIM survivors | Speedup |
|---|---|---|---|---|---|---|---|---|
| Q1 | 54.0 | 54.005 (gate) | 54.005 (gate) | 1.00x | 50.41 | 50.41 | 50.41 | 1.00x |
| Q6 | 11.0 | 4.12 | 2.37 | 4.65x | 8.74 | 1.87 | 1.37 | 6.40x |
| Q12 | 17.0 | 9.12 | 7.31 (denorm) | 2.33x | 13.99 | 5.96 | 4.99 (denorm) | 2.81x |
| Q14 | 9.0 | 7.07 | 5.14 (denorm) | 1.75x | 6.16 | 3.76 | 3.80 (denorm) | 1.62x |
| Q15 | 12.0 | 9.07 | 6.51 | 1.84x | 7.85 | 5.86 | 4.69 | 1.67x |
| Q19 | 22.5 | 17.19 | 6.96 (denorm) | 3.23x | 18.69 | 13.92 | 3.16 (denorm) | 5.92x |
| Geomean | | 1.491x | **2.199x** | | | 1.784x | **2.570x** | |

Per run, with planning, flag vs survivors: r10 1.538 / 2.147, r11 1.464 / 2.159, r12 1.567 / 2.207. Kept.
- Sirius log split (r10): Q19 denorm survivors 6 ms wall = 3 planning + 2 engine (flag, normalized: 17 = 4 + 13);
  Q12 5 = 2 + 3; Q14 4 = 2 + 2; Q6 2 = 1 + 1; Q15 7 = 2 + 4. With survivors, the denormalized layout wins
  everywhere: the copied strings now cover only the passing rows, and the normalized layout pays for a full
  hash join build against `part` / `orders`.
- Worse than before: Q14 without planning, 3.76 -> 3.80 ms (its survivor gather includes the p_type strings, 1.06
  ms); within noise, and Q14 with planning improves by 1.9 ms.

### Iteration 5: one gather method for every layout: row ids from the bitmap, then libcudf gather — KEPT

- Hypothesis: libcudf's `apply_boolean_mask` is slow on this input (it walks all 60 M rows of every column);
  turning the bitmap into row ids once (`ops.cuh select_mask`) and then letting libcudf gather only those rows
  (`cudf::gather`, which handles strings) should be cheaper, also for the string layouts.
- Rule (every layout): survivor table = `select_mask` + `cudf::gather` of all needed columns. The Sirius runs are
  unchanged (r10-r12); only the charged GPU time changes. Measured three separate times (`SG_MODE=gather
  gpu/survivor_gather ...`, `results/hc/gather_mode_gather.txt`); the three medians agree within 0.002 ms.

  | Case | Iteration 4 (ms) | Row ids + libcudf gather (ms) |
  |---|---|---|
  | Q6 | 0.242 (own) | 0.253 |
  | Q12 denorm / norm | 2.182 / 1.655 | 1.595 / 1.053 |
  | Q14 denorm / norm | 1.058 / 0.215 | 0.559 / 0.226 |
  | Q15 | 0.427 (own) | 0.410 |
  | Q19 denorm / norm | 0.766 / 0.152 | 0.358 / 0.165 |

- Files: `gpu/survivor_gather.cu` (`SG_MODE=gather`), charges `results/hc/extra_sv_gather.json`;
  `compose_hc.py svg_gate_r10_12 hc_sv,hc_sv_norm r10,r11,r12 results/hc/extra_sv_gather.json results/hc/gate.json`.

| Query | Alone, with planning | + PIM | Speedup | Alone, no planning | + PIM | Speedup |
|---|---|---|---|---|---|---|
| Q1 | 54.0 | 54.005 (gate) | 1.00x | 50.41 | 50.41 | 1.00x |
| Q6 | 11.0 | 2.377 | 4.63x | 8.74 | 1.377 | 6.35x |
| Q12 | 17.0 | 6.719 | 2.53x | 13.99 | 4.398 | 3.18x |
| Q14 | 9.0 | 4.638 | 1.94x | 6.16 | 3.299 | 1.87x |
| Q15 | 12.0 | 6.489 | 1.85x | 7.85 | 4.674 | 1.68x |
| Q19 | 22.5 | 6.551 | 3.43x | 18.69 | 2.751 | 6.79x |
| Geomean | | | **2.290x** | | | **2.747x** |

Per run, with planning: 2.236, 2.249, 2.299 (iteration 4: 2.147, 2.159, 2.207). Kept: the per-query changes are below
1 ms (Q12 -0.59, Q14 -0.50, Q19 -0.41 ms) but the gather time is deterministic across three separate measurements
and every run's geomean rises. Worse: Q6 +0.011 ms (0.242 -> 0.253 ms gather; 4.65x -> 4.63x).

### Iteration 6: own ordered gather, strings included — KEPT

- Hypothesis: the libcudf path still spends time in its string gather, and `select_mask` returns row ids out of row
  order while the survivor table Sirius ran on is in row order. A general ordered select plus a plain string gather
  (Arrow / libcudf layout, so Sirius can take the columns as they are) should be no slower and gives exactly the
  table Sirius was measured on.
- Rule (every layout): `gpu/survivor_gather_str`:
  1. ordered select: popcount per 32-bit bitmap word -> exclusive scan (cub) -> each word writes its rows' ids at
     its offset (in row order); one 4 B copy of the count to the host to size the outputs;
  2. fixed-width columns: `ops.cuh gather<T>`;
  3. strings: sizes and source starts of the selected strings -> exclusive scan (cub) = new offsets -> one thread per
     string copies its bytes.
  Every output (row ids, every value, every string) is checked against a host gather on the first iteration.
  A first version that selected with `cub::DeviceSelect::If` and a bit-test predicate took 0.43 ms for the select
  alone on Q6 (the rewrite: 0.046 ms), and re-reading the offsets in the copy cost about 0.1 ms on Q12.
- Measured three separate times (`results/hc/gather_mode_ordered_own.txt`; the medians agree within 0.002 ms):

  | Case | Iteration 5 (ms) | Own ordered gather (ms) |
  |---|---|---|
  | Q6 | 0.253 | 0.245 |
  | Q12 denorm / norm | 1.595 / 1.053 | 1.229 / 0.887 |
  | Q14 denorm / norm | 0.559 / 0.226 | 0.556 / 0.227 |
  | Q15 | 0.410 | 0.415 |
  | Q19 denorm / norm | 0.358 / 0.165 | 0.298 / 0.176 |

- Files: `gpu/survivor_gather_str.cu` + `gpu/build_sgs.sh`, charges `results/hc/extra_sv_own.json`;
  `compose_hc.py svo_gate_r10_12 hc_sv,hc_sv_norm r10,r11,r12 results/hc/extra_sv_own.json results/hc/gate.json`.

| Query | Alone, with planning | + PIM | Speedup | Alone, no planning | + PIM | Speedup |
|---|---|---|---|---|---|---|
| Q1 | 54.0 | 54.005 (gate) | 1.00x | 50.41 | 50.41 | 1.00x |
| Q6 | 11.0 | 2.369 | 4.64x | 8.74 | 1.368 | 6.39x |
| Q12 | 17.0 | 6.353 | 2.68x | 13.99 | 4.032 | 3.47x |
| Q14 | 9.0 | 4.635 | 1.94x | 6.16 | 3.296 | 1.87x |
| Q15 | 12.0 | 6.494 | 1.85x | 7.85 | 4.678 | 1.68x |
| Q19 | 22.5 | 6.491 | 3.47x | 18.69 | 2.691 | 6.94x |
| Geomean | | | **2.317x** | | | **2.801x** |

Per run, with planning: 2.262, 2.275, 2.325 (iteration 5: 2.236, 2.249, 2.299). Kept (below 1 ms per query,
deterministic over three measurements, every run rises; also removes the row-order mismatch). Worse: Q15 +0.005 ms
(1.849x -> 1.848x).

### Considered and not run

- Survivor tables written with the base table's row-group size (1 to 3 row groups instead of about 56): would cut
  Sirius' planning further, but only because the survivor file has less metadata than the table a real planner
  plans against (lineitem, before the bank runs). Not a real saving, so not tried.

## Final configuration (iterations 1-6), confirmed in fresh rounds

Rule set, the same for every query:
1. Gate: estimate the scan's pass rate from per-block min/max of the filter columns; offload only below 0.5.
2. Offloaded: all scan filters run in the banks (bare-bones PU, unchanged, `bare.py`), the bitmap streams to the GPU.
3. The GPU turns the bitmap into a survivor table, in row order, with only the columns the rest of the query needs
   (`gpu/survivor_gather_str`, measured and charged, plus one more hand-off gap).
4. Sirius runs the rest of the original query on the survivor table (denormalized or normalized, the better one).
5. Every table handed to Sirius, and every table the baseline gets, keeps the base table's row-group layout.

Fresh rounds r13, r14, r15 alone: 2.251x with planning (per run 2.268, 2.165, 2.339), 2.967x without. All six
rounds of this configuration (r10-r15), `compose_hc.py final_r10_15 hc_sv,hc_sv_norm r10,r11,r12,r13,r14,r15
results/hc/extra_sv_own.json results/hc/gate.json` -> `results/hc/composed_final_r10_15.csv`:

| Query | Sirius alone, with planning (ms) | Sirius + PIM (ms) | Speedup | Sirius alone, no planning (ms) | Sirius + PIM (ms) | Speedup |
|---|---|---|---|---|---|---|
| Q1 | 54.0 | 54.005 (not offloaded) | 1.00x | 50.31 | 50.31 | 1.00x |
| Q6 | 11.0 | 2.369 | 4.64x | 8.64 | 1.341 | 6.44x |
| Q12 | 17.0 | 6.353 | 2.68x | 13.62 | 3.985 | 3.42x |
| Q14 | 9.0 | 4.635 | 1.94x | 6.10 | 2.556 | 2.39x |
| Q15 | 11.0 | 6.994 | 1.57x | 7.95 | 4.532 | 1.76x |
| Q19 | 22.25 | 6.491 | 3.43x | 18.63 | 2.892 | 6.44x |
| **Geomean** | | | **2.25x** | | | **2.90x** |

Sirius + PIM = PIM part (0.058-0.155 ms incl. 27 tCK and 2 x 150 ns) + 2 x hand-off gap (0.010 ms) + survivor gather
and its gap (0.250-1.234 ms) + gate estimate (0.005-0.023 ms) + Sirius remainder. Sirius alone is the best of
`alone`, `alone_norm`, `alone_rg`, `alone_norm_rg` per timing basis.

Q15 is the case most sensitive to the 1 ms timer: its remainder is 6 ms in r10-r12 and 7 ms in r13-r15 (median 6.5).

## How to rerun

```
cd tpch
PY=/home/sai/aimdb/.venv/bin/python
# hand-off and baseline tables + SQL (checked against the original query in DuckDB)
for q in 1 6 12 14 15 19; do $PY -I sirius/make_hc_sql.py results/sirius/sql $q rg; done        # alone_rg (Q12/14/19)
for q in 1 6 15; do $PY -I sirius/make_hc_alone_narrow.py results/sirius/sql $q rg alone; done
for q in 12 14 19; do $PY -I sirius/make_hc_alone_narrow.py results/sirius/sql $q rg alone_norm; done
for q in 6 12 14 15 19; do $PY -I sirius/make_hc_sql.py results/sirius/sql $q bool; $PY -I sirius/make_hc_sql.py results/sirius/sql $q sv; done
# gate
$PY -I gate_hc.py
# survivor gather (inputs from the BOOLEAN hand-off tables, 14 GB in cache/sg_sf10), under the GPU lock
gpu/build_sgs.sh
$PY -I gpu/dump_sg.py cache/sirius_sf10/li_q14_bb_bool.parquet cache/sg_sf10/q14 l_extendedprice l_discount p_type   # etc., see iteration 4
flock /home/sai/cs254_project/pim_exploration/.gpu.lock gpu/survivor_gather_str cache/sg_sf10/q14 59986052 30 l_extendedprice:i64 l_discount:i64 p_type:str
# Sirius runs (GPU lock inside), three rounds
B4="alone alone_norm alone_rg alone_norm_rg"
for r in r13 r14 r15; do sirius/hc_batch.sh $r "1:alone alone_rg" "6:alone alone_rg hc_sv" "12:$B4 hc_sv hc_sv_norm" \
  "14:$B4 hc_sv hc_sv_norm" "15:alone alone_rg hc_sv" "19:$B4 hc_sv hc_sv_norm"; done
$PY -I compose_hc.py final_r13_15 hc_sv,hc_sv_norm r13,r14,r15 results/hc/extra_sv_own.json results/hc/gate.json
```

## Headline basis (decided by the user, 2026-12-04)

The headline charges Sirius + PIM with the **original query's** planning time, not the remainder's: a real engine
plans the original query once and then hands off, so the smaller remainder's cheaper planning is not credited.

    Sirius + PIM = (Sirius + PIM without planning) + (Sirius alone wall - Sirius alone GPU window)

`hc_origplan.py` → `results/hc/composed_final_r10_15_origplan.csv`.

| Query | Sirius alone (ms) | Original planning (ms) | Sirius + PIM (ms) | Speedup |
|---|---|---|---|---|
| Q1 | 54.0 | 3.69 | 54.01 | 1.00× |
| Q6 | 11.0 | 2.36 | 3.70 | 2.97× |
| Q12 | 17.0 | 3.38 | 7.37 | 2.31× |
| Q14 | 9.0 | 2.90 | 5.46 | 1.65× |
| Q15 | 11.0 | 3.05 | 7.58 | 1.45× |
| Q19 | 22.25 | 3.62 | 6.51 | 3.42× |
| **Geomean** | | | | **1.96×** |

The 2.25× above (remainder's own planning) is kept as the measured value. Note: Sirius alone takes its best layout
per timing basis, so for Q1, Q12 and Q14 the wall time and the GPU window come from different layouts; the
"original planning" column is their difference.
