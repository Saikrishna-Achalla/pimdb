# GPU side of the sorted-layout join (notes/26, B + A), TPC-H SF10, RTX 5070

All times in this file are **measured** on the real RTX 5070 unless they are marked otherwise. Bank (PIM) times are
not measured here. They come from the separate Ramulator runs in tpch/sortjoin/ (**simulated**).

## Layout (same for the GPU-only baselines and the PIM path)

- lineitem stays in orderkey order, and partsupp stays in partkey order (dbgen order).
- **Order rank** is the dense row number of orders.
  - lineitem carries `li_rank8`, the low byte of the rank, plus `li_base`, the rank of the first row of each 512-row block.
  - Rank of a row = base + ((low byte − base) & 255). The widest block covers 156 ranks, so one 256-bit window always covers it.
  - partsupp does the same with the part rank (`ps_rank8`, `ps_base`).
- Supplier and customer keys are renumbered region by region, and nation by nation inside a region. A nation or region
  predicate then becomes a key range. FRANCE and GERMANY are next to each other.
- `o_off` and `ps_off` give the first fact row of each order and each part. These are fixed per-key offsets.
- **Bitmaps** use uint32 words in row order: bit j of word w = row 32w + j. This is the same as the bank bitmaps
  `tpch/sortjoin/.../sj_q*_li.bin` and `sj_q20_ps.bin`. All of them were checked equal, bit for bit.
- The PIM path assumes the bank bitmap reaches the GPU in row order. One 32-bit word = one bank's 32 lanes.

## What is timed

These are the plan letters and timed parts in `sj_bench`:

| Name | What it is |
|---|---|
| W | GPU-only plan: scan, then a semi-join through the low-byte column and the per-block base (`probe_window8`) |
| K | GPU-only plan: scan, then a probe on the full 32-bit rank column (`probe_bitmap`) |
| O | GPU-only plan: expand the qualifying orders or parts to their fact rows through `o_off` / `ps_off`, then apply the row filters |
| F / J | GPU-only plan: one filter first, then the join probe on its survivors |
| P | GPU-only plan: part bitmap probe on the full `l_partkey` column first (Q8, Q19) |
| Ws | Q7 only: one order set for both nations and one supplier range, then the exact nation pairs |
| dim | PIM path, GPU part 1: dimension filters and the build of bitmap S, in rank order |
| win | PIM path, GPU part 2: cut S into one 256-bit window per 512-row block (117,161 for lineitem, 15,625 for partsupp) |
| rem | PIM path, GPU part 3: the rest of the query on the bank bitmap (select, gathers, dimension payload, aggregation, top-k) |
| gpubm | The same pipeline with the bank bitmap built on the GPU instead: dim, then the GPU bitmap, then the same rem |
| gap | One hand-off, a host round trip, measured with `measure_gap`'s method from `tpch_bench.cu`: **0.0061 ms** |

**Method:**
- Each chain is a sequence of CUDA events, one per op.
- L2 is scrubbed (256 MB) before every repetition.
- One warm-up repetition is dropped, and the median of 25 repetitions is taken.
- The whole run was done 3 times (run1..run3). The machine was under CPU load from other simulations, so the
  number reported is the median of the three run medians.

**Ops and correctness:**
- Every query is a chain of generic ops from `../../gpu/ops.cuh` (unchanged) and `ops_join.cuh` (new). There are no
  query-specific kernels.
- Every chain's result is checked against DuckDB (`ref_q*.txt`). All three runs print ALL RESULTS MATCH DUCKDB.
- The bitmap built on the GPU equals the bank bitmap bit for bit in every query.

## Per-query results (ms, measured, median of 3 × 25 reps)

The columns are:
- **PIM-path GPU total** = dim + win + rem. It does not include the bank time or the gaps.
- **+2 gaps** adds two hand-offs.
- **Bank survivors** = set bits in the bank bitmap.

| Query | Baseline best (plan) | dim | win | rem | PIM-path GPU total | +2 gaps | GPU-built pipeline (dim / bitmap / rest) | Bank survivors | Correct |
|---|---|---|---|---|---|---|---|---|---|
| Q3 | 0.882 (W) | 0.336 | 0.021 | 0.228 | 0.585 | 0.597 | 0.883 (0.336 / 0.328 / 0.220) | 302,114 | yes |
| Q4 | 0.502 (O) | 0.057 | 0.021 | 0.192 | 0.271 | 0.283 | 0.788 (0.057 / 0.551 / 0.180) | 1,450,571 | yes |
| Q5 | 0.515 (O) | 0.170 | 0.021 | 0.221 | 0.412 | 0.424 | 0.884 (0.169 / 0.517 / 0.198) | 366,425 | yes |
| Q7 | 1.028 (Ws) | 0.221 | 0.037 | 0.139 | 0.397 | 0.409 | 1.600 (0.221 / 1.259 / 0.120) | 58,365 | yes |
| Q10 | 0.655 (O) | 0.058 | 0.021 | 0.437 | 0.516 | 0.528 | 0.718 (0.058 / 0.234 / 0.427) | 1,147,084 | yes |
| Q21 | 1.897 (F) | 0.031 | 0.021 | 1.058 | 1.110 | 1.122 | 2.003 (0.031 / 0.945 / 1.028) | 734,523 | yes |
| Q20 (partsupp) | 1.027 (O) | 0.129 | 0.005 | 0.859 | 0.992 | 1.004 | 1.038 (0.129 / 0.076 / 0.833) | 3,517 partsupp rows | yes |
| Q2 (partsupp, extra) | 0.249 (O) | 0.015 | 0.005 | 0.194 | 0.213 | 0.225 | 0.284 (0.015 / 0.077 / 0.192) | 6,351 partsupp rows | yes |
| Q8 (part on GPU) | 0.582 (O) | 0.175 | 0.021 | 0.328 | 0.524 | 0.536 | 0.612 (0.177 / 0.119 / 0.317) | 3,638,929 | yes |
| Q17 (part on GPU) | 0.670 (K) | no PIM path | | | | | | 61,385 rows after the part probe | yes |
| Q19 (part on GPU) | 0.680 (F) | 0 | 0 | 0.362 | 0.362 | 0.374 | 0.680 (0 / 0.334 / 0.346) | 1,284,344 | yes |

**Variants** (the bank bitmap is defined differently; the baseline is the parent query's):

| Variant | What changes | dim | win | rem | PIM-path GPU total | GPU-built pipeline | Bank survivors | Correct |
|---|---|---|---|---|---|---|---|---|
| Q4b | The bank returns every late line (commit < receipt), with no window. The GPU keeps the quarter's orders that have a late line (`segment_any` over each order's rows). | 0.074 | 0 | 0.141 | 0.215 | 0.588 | 37,929,348 | yes |
| Q7s | One pass with both nations on each side (one customer range FRANCE..GERMANY, one supplier range). The GPU drops the same-nation pairs. | 0.110 | 0.021 | 0.197 | 0.328 | 1.028 | 117,014 | yes |
| Q20L | Adds a second bank scan on lineitem (shipdate in 1994 and supplier in CANADA). The GPU probes the part set on its survivors. dim and win are the same as Q20's. This variant is not in the tpch/sortjoin simulation. | 0.129 | 0.005 | 0.218 | 0.351 | 1.012 | 369,999 lineitem rows | yes |

### All GPU-only plan times (ms, measured)

| Query | Plans |
|---|---|
| Q3 | W 0.882, K 1.178, O 0.917, F 2.438 |
| Q4 | W 0.789, K 1.090, **O 0.502**, J 0.549 |
| Q5 | W 0.883, K 1.196, **O 0.515**, J 0.579 |
| Q7 | W 1.602, K 2.208, F 1.071, **Ws 1.028** |
| Q10 | W 0.720, K 1.037, **O 0.655**, J 0.701 |
| Q21 | W 2.005, K 2.310, **F 1.897** |
| Q20 | W (part first) 1.519, W (supplier first) 1.040, W (shipdate first) 1.142, K 1.078, **O 1.027** |
| Q2 | W 0.284, K 0.328, **O 0.249** |
| Q8 | W 0.611, K 0.916, P 0.942, P (two-level) 0.883, **O 0.582** |
| Q17 | **K 0.670** |
| Q19 | **F 0.680**, P 1.050 |

Q3's best plan is W (0.882).

### What the bank bitmap holds per query (from prep.py)

| Query | Bank bitmap |
|---|---|
| Q3 | shipdate > 1995-03-15 AND the order is in S (orderdate < 1995-03-15 and customer in BUILDING) |
| Q4 | commit < receipt AND the order is in the quarter |
| Q5 | order in 1994 with an ASIA customer AND an ASIA supplier key range |
| Q7 | shipdate in 1995–96 AND (FR customer, DE supplier OR DE customer, FR supplier) |
| Q8 | order in 1995–96 with an AMERICA customer; the part type is applied on the GPU in the remainder |
| Q10 | returnflag = R AND the order is in the quarter |
| Q21 | orderstatus F (through S) AND commit < receipt AND supplier in SAUDI ARABIA |
| Q19 | shipmode AIR AND instruct DELIVER IN PERSON AND quantity 1..30; the brand, container and size groups are applied on the GPU |
| Q20 | partsupp rows whose part name starts with "forest" (through S) AND supplier in CANADA |
| Q2 | partsupp rows with part size 15 and type %BRASS AND a EUROPE supplier |

Q17 has no lineitem predicate of its own, so it has no bank step; only its GPU baseline is timed.

## Sirius alone, SF10, with planning (measured)

These runs use unmodified Sirius on the original dbgen parquet tables, with the columns pinned on the GPU.
- The time is the DuckDB `.timer` wall time per iteration over 15 iterations. The first 3 are warm-up; the number
  reported is the median of the other 12.
- Each result is checked against DuckDB on the CPU.

| Query | Wall median (ms) | Planning (ms) | Engine (ms) | DuckDB CPU warm (ms) | Result vs DuckDB |
|---|---|---|---|---|---|
| Q2 | 12 | 4 | 8 | 41.0 | exact |
| Q3 | 12 | 5 | 7 | 130.0 | exact |
| Q4 | 10 | 4 | 5 | 69.5 | exact |
| Q5 | 14 | 6 | 8 | 101.0 | exact |
| Q7 | 19 | 6 | 12 | 96.0 | exact |
| Q8 | 16 | 6 | 9 | 119.5 | exact |
| Q10 | 24 | 5 | 19 | 241.0 | exact |
| Q17 | 12 | 7 | 5 | 78.0 | exact |
| Q19 | 24 | 5 | 19 | 83.0 | exact |
| Q20 | 19 | 6 | 12 | 96.0 | exact |
| Q21 | 33 | 11 | 22 | 207.0 | exact |

The Sirius log split has a resolution of 1 ms. Per-query detail is in `results/sirius/q<N>/timing_summary.txt`.

## Notes

- Q19: the shipmode 'AIR REG' does not occur in the data, so the shipmode predicate is effectively shipmode = AIR only.
- The sort ops (`sort_pairs_desc`) include one host read of the count.
- Small group results (25 groups or fewer) are sorted on the host, as in tpch_bench.
- String outputs (names, addresses, comments) are gathered on the GPU, but they are checked only through their keys.
- The PIM-path GPU total does not include the bank time (simulated, from tpch/sortjoin's Ramulator runs) or the
  two hand-off gaps. The "+2 gaps" column adds the gaps.
- One run had a single 1.5 ms host-sync spike (in Q21 gpubm), caused by CPU load. The median of 3 runs removes it.
- Raw per-op times are in `chains_sf10.csv` (`op_ms`, taken from the run closest to the median).

## Files

- `prep.py`: writes the coded columns, layout tables, bank bitmaps and DuckDB references to `tpch/cache/sjgpu_sf10/`.
  It takes about 18 s. Log: `tpch/sortjoin/results/gpu/prep_sf10.log`.
- `ops_join.cuh`: the new generic ops.
- `sj_bench.cu`: the queries, as chains of ops. `build.sh` builds it.
- `aggregate.py`: combines `results/gpu/run*/` into `results/gpu/chains_sf10.csv` and `summary_sf10.csv`.
- `sirius_alone.sh`: Sirius with planning. Output goes to `results/sirius/q<N>/` and the SQL to `results/sirius/sql/`.

## Rerun

```
cd /home/sai/cs254_project/tpch/sortjoin/gpu
/home/sai/cs254_project/sirius/.pixi/envs/default/bin/python prep.py 10
./build.sh
for r in 1 2 3; do
  mkdir -p ../results/gpu/run$r
  flock /home/sai/cs254_project/pim_exploration/.gpu.lock ./sj_bench ../../cache/sjgpu_sf10 ../results/gpu/run$r 25 \
      q3 q4 q5 q7 q10 q21 q20 q2 q8 q17 q19
done
python3 aggregate.py
./sirius_alone.sh 2 3 4 5 7 8 10 17 19 20 21     # flocks internally around Sirius
```
