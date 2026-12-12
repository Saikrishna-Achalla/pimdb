# Sorted-key join, round 2: hill climb

SF10, 11 TPC-H queries (Q3 Q4 Q5 Q7 Q10 Q21 Q2 Q20 Q8 Q17 Q19). Own chains of generic GPU operators on the
RTX 5070 are the engine. The bank side is the round-1 sorted-key join (256-bit windows on the low byte of the key,
PSEL set-select), simulated on 24 channels; the slowest channel counts.

Marks used on every number:
- **[meas]**: measured on the 5070. Median of 25 reps (one warm-up, L2 scrubbed before each rep), then the median of 3 runs.
- **[sim]**: pimdep bank simulation.
- **[est]**: formula or assumption.
- **[synth]**: none in this round. The PU is the existing set-select build; direct-V is the +200 GE option from round 1.

Rules kept throughout:
- no copied dimension columns;
- no in-bank arithmetic or aggregation;
- generic GPU operators only (no fused query kernels);
- every PIM phase pays 2 x 150 ns mode switch + 27 tCK last read + 2 hand-offs of 0.0061 ms [meas];
- every GPU run under `flock .gpu.lock`;
- no ncu.

## 1. Method, step by step

### Early row switch (H1)
Each bank step was ACT, 16 PRD, PRE. It is now PREA, 14 PRD, ACTAB, 2 PRD, so the next row opens while the last two
reads of the current row are still going.
- k = 14 was picked once from a sweep (`results/es_sweep.json`) and used for every scan. It was not picked per query.
- Placing the PU windows in the PREA..ACTAB gap made no difference.
- `sim/pimdep_es.cpp` adds PREA (id 2) and ACTAB (id 13) to pimdep. It also adds one hazard: a PU command right after a
  mid-step PRD waits 4 tCK.
- With the early switch turned off, the new simulator gives exactly the old numbers (Q3 257.2 / 223.0 tCK per step).

Simulated tCK per step, before → after [sim]:

| Scan | Spread (set-select) | Direct-V |
|---|---|---|
| Q3 lineitem | 257.2 → 226.4 | 223.0 → 187.5 |
| Q4 lineitem | 324.9 → 294.0 | |
| Q5 lineitem | 396.6 → 366.8 | |
| Q7 lineitem, exact pairs | 840.1 → 824.6 | 775.5 → 739.3 |
| Q7s lineitem, one-pass superset | 475.2 → 443.4 | 440.0 → 402.9 |
| Q10 lineitem | 220.7 → 189.9 | 205.5 → 168.0 |
| Q21 lineitem | 541.3 → 513.1 | |
| Q21b lineitem (two bitmaps) | 580.5 → 554.1 | |
| Q2 / Q20 partsupp | 324.3 → 297.8 | 289.6 → 257.9 |
| Q8 lineitem | 179.6 → 149.4 | |
| Q19 lineitem | 298.1 → 266.7 | |
| Q20L lineitem (2nd scan) | 399.1 → 368.9 | |
| orders scans (Q4, Q10) | 181.5 → 149.5 | |
| orders scans (Q5, Q8) | 398.6 → 366.6 | |
| orders scan (Q7) | 465.3 → 433.1 | |
| orders scan (Q7s) | 253.2 → 223.8 | |
| orders scan (Q21) | 144.3 → 114.9 | |
| customer scan (Q3 chain) | 127.2 → 101.9 | |
| orders scan (Q3 chain, tree layout) | 255.1 → 225.8 | |

Every new scan was checked bit for bit against a Python reference (`run_es.py check`).

### Chained scans (H2)
The orders filter runs as its own bank scan. Its bitmap goes to the GPU, a generic window cut builds the lineitem
windows, and then the lineitem scan runs.
- Q3 adds one more link: customer, then orders, then lineitem.
- Every scan in the chain is its own PIM phase. Each one pays both mode switches and both hand-offs.
- The GPU parts between the scans were measured, not estimated (`r2_bench chain`): `chain_cut`, `chain_c3`, and
  `chain_cutz` / `chain_part` for the zone paths.

### Tree layout (H3)
This layout is a load-time sort that follows the schema's key hierarchy, the same rule for every query:
- orders are stored sorted by (customer, orderkey), with customers renumbered;
- lineitem follows its orders.

The GPU-only baselines use the same layout. It made them faster too: Q3's best baseline went from 0.8818 to 0.6696 ms.

### Zone skipping (H4)
The system keeps the min and max of o_custkey for each 4,096-row block. A query whose customer filter is a key range
skips the blocks outside that range:
- on the GPU, the operators run on the row range only, through pointer offsets, plus `affine_const` to keep the ids
  absolute;
- in the bank, steps with all-zero windows (lineitem) or outside the zone (orders) are not issued.

All results are exact on the tree layout (`skip_tree.py`):

| Query | Lineitem active | Lineitem scan | Orders zone scan |
|---|---|---|---|
| Q5 | 20% | 0.0257 ms [sim] | 0.0064 ms [sim] |
| Q8 | 20% | 0.0103 ms [sim] | 0.0064 ms [sim] |
| Q7s | 8% | 0.0126 ms (direct-V 0.0113) [sim] | 0.0015 ms [sim] |
| Q7 | 8% | 0.0236 ms (direct-V 0.0212) [sim] | 0.0031 ms [sim] |

The skipped landing rows of the bitmap are zeroed on the GPU, 0.0064 ms [meas].

### GPU parts made shorter with generic operators (task 4)
- Zone ranges, the tree layout and the GPU-built bitmap with zones (`gpubmz`) were all added to the baseline as well.
- The baseline is the fastest of every GPU-only plan measured: base_F / base_K / base_O / base_W / gpubm / base_Oz /
  gpubmz.
- Q21 (H5): the same bank scan writes a second bitmap: "late line AND order status F" (PCC set, PSEL, a copy between
  M and M1, PCMP on suppkey, a second PRD). It replaces two date gathers in the GPU remainder; the remainder reads it
  with `probe_bitmap` on row ids.
- Q20 (H6): a second bank scan over lineitem (ship date in 1994 AND supplier in CANADA) replaces the GPU's lineitem
  filter.

### Offload gate (H7)
`gate_r2.py` picks GPU only, PIM (one scan) or chained, using only:
- table statistics: row counts, table min / max, and the o_custkey block zone map;
- the deterministic bank command plan of each scan.

The model:
- **Bank:** 1.115 x (4·(PU cmds − rows) + 64·rows + 34·(extra PRD groups)) tCK per step. These are the floors from
  tpch/levels. The refresh factor was fitted there on filter-only scans, not on these plans.
- **GPU:** rates from calibration chains (`r2_bench calib`), not from query chains.
- **Selectivity:** uniform within a block. LIKE gets 0.05 and a column-vs-column compare gets 0.5.

No query name appears in the model. Its Python run time (median of 200 calls, 0.3 to 6 µs) is charged to every
query [meas].

## 2. Hill-climb log

Geomean speedup over the best GPU-only plan at that step. Join = Q3 Q4 Q5 Q7 Q10 Q21. Full per-query rows are in
`results/hillclimb_r2.csv`.

| Step | Change | Join | All 11 | Kept? |
|---|---|---|---|---|
| H0 | round 1 as reported (dbgen layout) | 1.226 | 1.155 | start |
| H0b | Q7 one-pass superset instead of exact pairs | 1.295 | 1.190 | yes |
| H1 | early row switch on every bank scan [sim] | 1.319 | 1.207 | yes |
| H2 | chained orders scan, GPU parts measured | 1.453 | 1.300 | yes |
| H3 | tree layout on both sides; Q3 customer→orders→lineitem chain | 1.522 | 1.313 | yes, both sides faster |
| H4 | zone skipping on both sides (Q5, Q7, Q8) | 1.352 | 1.219 | yes (see below) |
| H5 | Q21 second bitmap in the same scan | 1.379 | 1.233 | yes |
| H6 | Q20 second lineitem scan | 1.379 | 1.309 | yes |
| H7 | offload gate instead of the best side picked after the fact, cost charged | 1.343 | 1.287 | yes (it is the deployable number) |

H4 cuts time on both sides, but the GPU-only baseline gains more:
- Q7: 1.0 → 0.21 ms on the GPU, against 0.38 → 0.18 ms for PIM, so Q7 falls from 2.62x to 1.17x;
- Q8 now loses, 0.96x.

It is kept because the rule is that the baseline must be the best GPU-only plan. The H3 numbers are not a fair
comparison for these queries.

H7 lowers the geomean because the gate pays its own run time and misses twice:
- Q5 picks PIM (0.2679 ms) where chained is 0.2479 ms, an 8% loss;
- Q2 picks GPU where PIM is 3% faster.

Its correct calls:
- Q8 → GPU (both bank paths lose);
- Q7 → PIM (PIM and chained are within 0.3%);
- the rest → chained or PIM, the right side.

![hill climb](plots/fig_hillclimb_r2.png)

## 3. Final table (SF10, tree layout, early switch, spread / set-select PU)

Times in ms. Base is [meas]. PIM and chained are [meas] GPU parts + [sim] bank scans + [est] fixed costs (mode switch,
gaps). Speedup columns use the base.

| Query | Best GPU-only (plan) | PIM | Chained | Best side x | Direct-V x | Gate pick | Gated ms | Gated x |
|---|---|---|---|---|---|---|---|---|
| Q3 | 0.6696 (base_O) | 0.5276 | 0.3873 | 1.729 | 1.791 | chain | 0.3910 | 1.712 |
| Q4 | 0.5021 (base_O) | 0.3876 | 0.3553 | 1.413 | 1.413 | chain | 0.3582 | 1.402 |
| Q5 | 0.3093 (gpubmz) | 0.2679 | 0.2479 | 1.248 | 1.248 | pim | 0.2730 | 1.133 |
| Q7 | 0.2091 (gpubmz) | 0.1794 | 0.1789 | 1.169 | 1.184 | pim | 0.1855 | 1.127 |
| Q10 | 0.6530 (base_O) | 0.5920 | 0.5599 | 1.166 | 1.182 | chain | 0.5632 | 1.159 |
| Q21 | 1.8976 (base_F) | 1.1528 | 1.1442 | 1.658 | 1.658 | chain | 1.1477 | 1.653 |
| Q2 | 0.2481 (base_O) | 0.2404 | – | 1.032 | 1.040 | gpu | 0.2509 | 0.989 |
| Q20 | 1.0114 (Q20L gpubm) | 0.5185 | – | 1.951 | 1.958 | pim | 0.5220 | 1.938 |
| Q8 | 0.3541 (base_Oz) | 0.3886 | 0.3682 | 0.962 | 0.962 | gpu | 0.3587 | 0.987 |
| Q17 | 0.6696 (base_K) | – | – | 1.000 | 1.000 | gpu | 0.6699 | 1.000 |
| Q19 | 0.6802 (base_F) | 0.4683 | – | 1.453 | 1.453 | pim | 0.4711 | 1.444 |

Geomeans:

| Set | PIM only | Best side | Direct-V | Gated | Gated, direct-V | GPU-built bitmap | Bank share |
|---|---|---|---|---|---|---|---|
| lineitem join (Q3 Q4 Q5 Q7 Q10 Q21) | 1.261 | 1.379 | 1.394 | **1.343** | 1.357 | 0.871 | 1.583 |
| partsupp (Q2 Q20) | 1.419 | 1.419 | 1.427 | **1.384** | 1.387 | 0.914 | 1.553 |
| part on GPU (Q8 Q17 Q19) | 1.098 | 1.118 | 1.118 | **1.125** | 1.125 | 0.967 | 1.155 |
| all 11 | 1.241 | 1.309 | 1.318 | **1.287** | 1.295 | 0.904 | 1.448 |

How the columns are defined:
- **Best side:** min(PIM, chained) for each query. It does not fall back to the GPU when both bank paths lose (Q8).
- **Oracle:** the same with the fallback. Join 1.379, all 11 1.314.
- **GPU-built bitmap:** the same plan, but the GPU builds the bitmap the bank would build, plus 2 hand-offs. Below 1
  means building that bitmap on the GPU is worse than the best GPU-only plan.
- **Bank share:** GPU-built-bitmap time / best side time. It is how much of the gain the bank scan itself brings.

![final](plots/fig_final_r2.png)

## 4. What is simulated, measured, estimated

| Item | Kind | Source |
|---|---|---|
| all GPU times (baselines, dims, windows, cuts, remainders, zone memsets, calibration) | [meas] | `results/gpu/r2_chains.csv` (139 rows, every result matches DuckDB) |
| hand-off gap 0.0061 ms | [meas] | round 1, max of measured values |
| bank scan time per step, 24 channels, slowest | [sim] | `results/es_*.json`, `results/skip_tree.json` |
| 27 tCK last read, 2 x 150 ns mode switch | [est] | `sj.pim_ms` |
| GPU-built-bitmap pipeline + 2 gaps | [meas] + [est] | round-1 convention |
| gate run time | [meas] | Python, median of 200. An upper bound for C++. |
| gate cost model | [est] | `gate_r2.py` docstring |

Assumptions to keep in mind:
- The tree layout is a one-time load sort.
- The zone map is kept at load time and its cost is not charged.
- Direct-V is shown only as a separate column.

Not done:
- top-k for Q3 / Q10;
- a Q4 variant with a second bitmap;
- RTL for the Q21 two-bitmap command sequence. It uses the existing commands only, so the PU is unchanged.

## 5. How to rerun

```
cd tpch/sortjoin/r2
sim/build.sh                                   # pimdep_es (through vx.sh)
python run_es.py sweep; python run_es.py run; python run_es.py check
python skip_tree.py                            # zone-skipped scans, tree layout
python gpu/prep_r2.py                          # builds tpch/cache/sjgpu_sf10_r2 and sjgpu_sf10_tree
gpu/build.sh && gpu/run_all.sh                 # 3 runs x 25 reps, every call under flock .gpu.lock
python aggregate_r2.py                         # -> results/gpu/r2_chains.csv
python gate_r2.py                              # -> results/gate_r2.json
python compose_r2.py                           # -> results/composed_r2.csv, geomeans_r2.csv, hillclimb_r2.csv, plots
```

Python is `/home/sai/aimdb/.venv/bin/python`.
