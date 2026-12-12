# Joins without copied columns on the PU: sorted-key windows, simulated (TPC-H SF10)

Implements and tests, on the bank side, method B (+ A) of `pim_exploration/notes/26_joins_without_denormalization.md`.
GPU side: `gpu/` (another agent). File formats for it: `README.md`.

Marks: **[sim]** Ramulator 2.1 GDDR7_PIM result of this work (24 channels, slowest channel); **[data]** counted on the
SF10 data here; **[syn]** Yosys + ABC synthesis to Nangate45 here; **[rtl]** RTL simulation here; **[est]** estimate,
not simulated; **[meas]** measured on the RTX 5070 earlier in the project (quoted, not re-measured).

## 1. Results in short

- **Every bank bitmap is bit-exact** against DuckDB on the same predicate set (13 plans, 2 tables) [data], and the
  RTL of the set-select PU (decoder + 16 PUs, real row words, real windows) gives the same PRD words as the functional
  model on 11 full channels of Q3 / Q4 / Q7 / Q10 / Q21, 6,716 steps, 107 K PRD words, 0 errors [rtl].
- **Span rule holds on real data:** 512 consecutive lineitem rows cover at most **157** orders (mean 128.8) [data];
  partsupp exactly 128 parts. No padding is ever needed.
- **Cost of the join word** [sim]: +75 tCK per step over the same scan without it when a copy of the low byte sits
  in the row that is already open (Q3, Q4, Q10, Q21), +142 tCK when it needs its own row (Q5). With the direct-V flag:
  +41 to +60 tCK. notes/26 estimated +106 tCK [est].
- **Against the denormalized plan** (copied codes, same command scheduling, same packing rule) [sim]: faster on Q3
  (-30 %), Q10 (-24 %), equal on Q4, slower on Q5 (+19 %), Q21 (+16 %) and exact Q7 (+35 %; the one-pass superset
  is -24 %). Q8's bank scan is faster but passes 6.07 % of rows instead of 0.04 %.
- **Hill-climb** (section 6): command scheduling alone (no hardware) took tCK per step down 11-30 %; a schema-only
  layout rule (copy the 1-byte low key into free words of the other tiles) another 0-24 %; the direct-V decoder flag
  another 0-13 % for +0.5 % PU area [syn]. 8-lane set-select variants are slower everywhere and rejected.
- **Chaining** (orders scan in the bank makes the lineitem windows) costs 0.013-0.041 ms of bank time [sim] against
  0.03-0.19 ms of GPU dimension work [est], and removes one GPU-PIM hand-off.
- **Window transport:** 117,168 windows = 3.75 MB per lineitem query, one `PWGB` each on the normal write data path.
  They take 16 tCK of data bus per step, 3-9 % of the step [sim]; the bus is not the limit. The limit is the PU
  slots for `PLD GB` + `PSEL` (section 7).

![scan per query](plots/fig_scan.png)

## 2. Method and layout (schema only)

| Item | Rule | Source of the choice |
|---|---|---|
| Fact order | lineitem in `l_orderkey` order (dbgen order, checked), partsupp in `ps_partkey` order (4 rows per part, checked) | key of the table |
| Rank | order rank = row number of the order in `o_orderkey` order (0..15 M-1); part rank = `p_partkey` - 1 | dense key |
| Low byte | `olow` = order rank & 255 (lineitem), `plow` = part rank & 255 (partsupp), 1 B per row | |
| Dealing | record i of a 4,096-record group: bank `(i // 32) % 16`, bank-local index `(i // 512) * 32 + i % 32` | 512 records under one 8-bit column command |
| Supplier, customer keys | renumbered by (region, nation, old key); a nation or region is one key range | schema hierarchy |
| Tiles | columns grouped by SQL type family in schema order, placed first-fit into 64-word rows at a word address that is a multiple of their width | schema only |
| Low-byte copies | every other tile with a free 8-word slot also stores the low byte (lineitem: 2 copies, +120 MB at SF10) | free space, schema only (hill-climb H5) |

lineitem tiles (word ranges): A = `olow` 0-7, `linenumber` 8-15, `qty` 16-23, `disc` 24-31, `partkey` 32-63;
B = `suppkey` 0-31, `price` 32-63; C = `tax`, `rf`, `ls`, `instruct`, `mode` 0-39, `olow` copy 40-47, `ship` 48-63;
D = `commit` 0-15, `receipt` 16-31, `olow` copy 32-39. (`results/layout_sf10.json`.)

**Per query:** the GPU (or a chained bank scan, section 8) builds the result bitmap S of the dimension in rank order.
For the 512 records under word j of the low-byte column, the controller sends the window: the 256 bits of S for
ranks base_j .. base_j + 255 (base_j = rank of the block's first record), the bit of rank k at position k mod 256.
The bank computes `V[low byte]` for its 32 lanes (`PSEL`) and ANDs it into the mask with the other predicates (`PCMP`,
`PCC`). Window traffic per lineitem scan: 117,168 x 32 B = 3.75 MB; partsupp 15,632 x 32 B = 0.50 MB.

**Span check** [data, `results/layout_sf10.json`]:

| Records under one command | Orders covered, mean / max | Blocks over 256 ranks |
|---|---|---|
| 128 | 32.8 / 48 | 0 |
| 256 | 64.8 / 84 | 0 |
| **512 (this layout)** | **128.8 / 157** | **0** |
| 1,024 (runs of 64) | 256.8 / 292 | 29,812 of 58,580 |
| 4,096 (old dealing, runs of 256) | 1,025 / 1,092 | all |
| 512, raw `l_orderkey` instead of rank | span 512 / 634 | all |
| 128, raw `l_orderkey` | span 128 / 192 | 0 |
| partsupp, 512 | 128 / 128 parts | 0 |
| tree layout: lineitem 512 / orders 512 by customer | 128.8 / 155; 35 / 46 customers (span max 80) | 0 / 0 |

The loader rule (pad and start a new word when 512 records would cover more than 256 ranks) is implemented
(`sj.place`) and tested on a synthetic table (one row per key: 1,792 pads in 2,000 rows); on SF10 it pads nothing.

## 3. Per-query plans

Plans are in `queries.py`; "same predicate set" = the `ref` SQL there. Windows S are order sets unless noted.

| Query | Bank predicates (lineitem unless noted) | Window set S | GPU does afterwards |
|---|---|---|---|
| Q3 | `l_shipdate > 1995-03-15` | orders before 1995-03-15 of BUILDING customers (9.75 % of orders) | gather, group |
| Q4 | `commit < receipt` (`PLD ROW` + `PCC`) | orders of 1993-Q3 (3.82 %) | EXISTS: reduce the bitmap to orders (an order's lineitems are contiguous), count by priority |
| Q4b | `commit < receipt` only | none | as Q4, plus the orders date filter (63 % of rows survive: the window is worth it) |
| Q5 | supplier in ASIA (one range of the renumbered key) | 1994 orders of ASIA customers (3.05 %) | `c_nation = s_nation` on survivors (72,985 rows remain [data]) |
| Q7 | exact pairs: (ship AND window GERMANY-customer AND supplier FRANCE) OR (supplier GERMANY AND window FRANCE-customer AND ship), first pass kept in M1 | orders of FRANCE / GERMANY customers (4.03 / 4.01 %), two streams | group |
| Q7s | superset: supplier in FRANCE..GERMANY (adjacent ranges), window FR-or-DE customer, ship | 8.04 % | drop same-nation pairs |
| Q8 | none of its own | 1995-96 orders of AMERICA customers (6.07 %) | `p_type` (part) on the survivors |
| Q10 | `l_returnflag = 'R'` | orders of 1993-Q4 (3.82 %) | gather, group |
| Q19 | `mode = AIR`, `instruct = DELIVER IN PERSON`, `qty` 1-30 (superset of the three OR groups; 'AIR REG' does not occur) | none | brand / container / size and the exact OR groups |
| Q21 | supplier SAUDI ARABIA (range), `receipt > commit` | orders with status F (48.7 %) | EXISTS / NOT EXISTS on the other lineitems of each candidate order (contiguous) |
| Q17 | none | none | everything (no bank scan) |
| Q20 (partsupp) | supplier CANADA (range) | parts with `p_name LIKE 'forest%'` (1.08 % of parts) on `plow` | `ps_availqty` against the 1994 lineitem quantity |
| Q2 (partsupp) | supplier EUROPE (range) | parts with size 15 and type `%BRASS` (0.39 %) | minimum cost per part |

Partsupp query choice: **Q20**, because its part set comes from `LIKE` on `p_name`, which a denormalized code
column cannot hold; it uses both the part window (B) and the supplier range (A). Q2 was added as well because the
GPU side uses it. Q11 is supplier-range only (A, no window); Q16's part predicates are codeable and its supplier
predicate is a 56-key `NOT IN`, so it tests less.

## 4. Per-query table (chosen variant: no new hardware = `spread_lc`; with the direct-V flag = `direct_lc`)

Scan time = slowest of 24 channels [sim]. PIM ms = scan + 27 tCK read latency + 2 x 150 ns mode switches. Commands
per step count each `PRD` (16 per step). Rows = row openings per step. Window bytes = windows x 32 B.

| Query | Survivors (fraction) | Exact vs DuckDB | Windows (MB) | Rows / step | Cmds / step | tCK / step | Scan ms | PIM ms | Direct-V: cmds, tCK / step, scan ms | No join word, tCK / step | Denormalized, tCK / step |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Q3 | 302,114 (0.504 %) | yes | 117,168 (3.75) | 1 | 58 | 257.2 | 0.0897 | 0.0900 | 50, 223.0, 0.0778 | 182.3 | 368.8 |
| Q4 | 1,450,571 (2.418 %) | yes | 117,168 (3.75) | 1 | 74 | 324.9 | 0.1134 | 0.1137 | 74, 324.9, 0.1134 | 250.0 | 328.9 |
| Q4b | 37,929,348 (63.230 %) | yes | 0 | 1 | 50 | 250.0 | 0.0872 | 0.0876 | same | - | - |
| Q5 | 366,425 (0.611 %) | yes | 117,168 (3.75) | 2 | 74 | 396.6 | 0.1384 | 0.1387 | same | 254.7 | 331.9 |
| Q7 exact | 58,365 (0.097 %) | yes | 234,336 (7.50) | 3 | 168 | 840.1 | 0.2931 | 0.2934 | 151, 775.5, 0.2706 | - | 621.5 |
| Q7s superset | 117,014 (0.195 %) | yes | 117,168 (3.75) | 2 | 91 | 475.2 | 0.1658 | 0.1661 | 83, 440.0, 0.1535 | 396.7 | (621.5 exact) |
| Q8 | 3,638,929 (6.066 %) | yes | 117,168 (3.75) | 1 | 42 | 179.6 | 0.0626 | 0.0630 | same | - | 332.3 |
| Q10 | 1,147,084 (1.912 %) | yes | 117,168 (3.75) | 1 | 50 | 220.7 | 0.0770 | 0.0773 | 42, 205.5, 0.0717 | 145.8 | 290.5 |
| Q17 | 59,986,052 (100 %) | - | 0 | - | - | - | 0 | 0 | - | - | - |
| Q19 | 1,284,344 (2.141 %) | yes | 0 | 2 | 44 | 298.1 | 0.1040 | 0.1043 | same | - | - |
| Q21 | 734,523 (1.225 %) | yes | 117,168 (3.75) | 2 | 107 | 541.3 | 0.1888 | 0.1892 | same | 468.2 | 465.9 |
| Q2 (partsupp) | 6,351 (0.079 %) | yes | 15,632 (0.50) | 1 | 74 | 324.3 | 0.0152 | 0.0155 | 66, 289.6, 0.0136 | 253.5 | - |
| Q20 (partsupp) | 3,517 (0.044 %) | yes | 15,632 (0.50) | 1 | 74 | 324.3 | 0.0152 | 0.0155 | 66, 289.6, 0.0136 | 253.5 | - |

Per-step command mix, e.g. Q3 without new hardware: 9 `PWGB` (1 bounds + 8 windows), 1 `PALU`-charged `PMC`,
8 `PLD GB`, 16 `PCMP` (ship) + 8 `PSEL`, 16 `PRD` (`results/hillclimb.csv`, column `per_step`). lineitem: 611 steps on
the slowest channel; partsupp: 82.

"Denormalized" is a timing reference only: the same scheduling with the copied codes (`o_orderdate`, `o_orderstatus`,
`c_mktsegment`, `c_nation`, `s_nation`, `p_type`) appended to lineitem under the same packing rule
(`sj.SCHEMA["lineitem_dn"]`); its bitmap was not built. The ratio depends on where the packing rule puts the copied
columns (Q3's copies land in another row than `ship`).

### Losses: part predicates left to the GPU [data]

| Query | Bank survivors now | Denormalized bank survivors | Final result rows |
|---|---|---|---|
| Q8 | 3,638,929 (6.07 %): order set only | 24,254 (0.040 %): + `p_type` | - |
| Q17 | all 59,986,052 (no bank scan) | 61,385 (0.102 %): brand + container | - |
| Q19 | 1,284,344 (2.14 %): lineitem's own predicates | 200,191 (0.334 %) in the earlier project plan (`tpch/bare.py`: + brand and size code ranges, 443 tCK / step [sim]); 46,115 (0.077 %) with the exact three-brand set and size 1-15 | 1,134 |

notes/26 estimated Q8 at about 6 % and Q19 at 2-3.6 % [est]; the data gives 6.07 % and 2.14 %.

## 5. What runs where, and how it was checked

| Part | How | Mark |
|---|---|---|
| Dimension sets S | DuckDB SQL on the parquet files (`queries.py` `sets`) | [data] |
| Windows | `sj.windows`: base per 512-record block, rotation k mod 256; asserted span < 256 | [data] |
| Bank bitmap | `sj.run_plan`: per-record model of `PCMP`, `PSEL` (through the windows and the low byte, as the hardware), `PCC`, `PMC`; every rewritten plan of every variant gives the same bits (asserted) | [data] |
| Exactness | sorted unique keys of the bitmap rows = DuckDB result of the same predicate set (`l_orderkey * 8 + l_linenumber`; `ps_partkey * 2^20 + ps_suppkey`) | [data] |
| Chained scans | orders-scan bitmap = S of the GPU side (7 queries); tree layout Q3: customer scan -> orders scan with customer windows -> lineitem scan, each bitmap exact | [data] |
| Timing | per-step command plan (`sj.step_cmds`), whole channel stream (`sj.stream`), `sim/pimdep` (Ramulator 2.1 GDDR7_PIM, 24 runs, slowest) | [sim] |
| RTL | `rtl/tb_sjchan.sv`: `pu_decoder` + 16 `pu` (HAS_SETSEL), real row words per bank, Global Buffer model, the exact command stream of a channel; every PRD word vs the functional model | [rtl] |
| Area | `rtl/syn_variants.sh` (Nangate45, same flow as `rtl/syn/syn.sh`) | [syn] |
| GPU dimension work, chain comparison | composed from the rates in notes/26 section 3 | [est] |

**Simulator details.** `sim/pimdep` is `join/pim_stream/pimtrace` plus one feature: a command may wait until another
command has issued + n cycles. Used for the global buffer: a `PWGB`'s data arrives nWL + nBL = 8 tCK after the
command, so the first command that uses that buffer word (`PCMP` after a bounds `PWGB`, `PLD GB` after a window
`PWGB`, `PSEL` after a direct-V `PWGB`) waits 8 tCK. Without the waits it reproduces `bare.py`'s Q6 exactly (268.01
tCK per step [sim]); the waits add 20.6 tCK per step to that plan (+7.7 %, `results/dep_check_q6.json`), a cost the
earlier filter-only results did not include. Mapping (as notes/22 item 11): `PSEL`, `PCC`, `PLD ROW` -> `PCMP` (array
read, 4 tCK between commands to the same banks); `PLD GB`, `PMC` -> `PALU` on the open row (one PU slot, 4 tCK);
`PWGB` -> `PWGB` (column command + write data burst, timed as `WR`, including the write-to-read and read-to-write bus
turnarounds against `PRD`); `PRD` unchanged.

**RTL replay** [rtl] (`rtl/run_replay.sh`, logs `rtl/replay_*.log`):

| Vector set | Hardware | Steps | Commands | PRD words | Errors |
|---|---|---|---|---|---|
| Q3, channels 0-4 (`spread_lc`) | set-select build, `rtl/src` unchanged | 3,055 | 177,235 | 48,880 | 0 (Verilator; channel 0 also Icarus) |
| Q10 channel 5, Q4 channel 9 (`PCC`), Q7 channel 8 (two window streams, `PMC` / M1), Q21 channel 10 | same | 2,441 | 243,476 | 39,056 | 0 |
| Q3 channel 6, Q10 channel 7 (`direct_lc`) | + direct-V flag (`rtl/src_dv`) | 1,220 | 56,138 | 19,520 | 0 (Verilator; Q3 also Icarus) |

Negative checks: the direct-V stream on the unchanged RTL fails (8,743 of 9,760 words wrong, V is never loaded);
a window whose 256 bits are inverted fails (16 words wrong). In total 6,716 steps, 476,849 commands, 107,456 PRD words.

## 6. Hill-climb log

Kept a change only if it lowered the simulated time, kept the bits exact (functional model and, for the kept
command orders, the RTL replay) and stayed generic. tCK per step on the slowest channel [sim].

![hill-climb](plots/fig_hillclimb.png)

| Step | Change | Q3 | Q10 | Q7 exact | Q21 | Q20 | Kept? |
|---|---|---|---|---|---|---|---|
| H0 | notes/26 as written: per word `PWGB`, `PLD GB`, `PSEL`; a config `PWGB` before every op | 400.7 | 368.9 | 1,108.9 | 682.5 | 403.0 | start |
| H1 | all 8 windows of a step written first (buffer words 1-8), then `PLD GB` + `PSEL` pairs: `PLD GB` no longer waits 8 tCK after its own `PWGB`; no config `PWGB` when the register already serves the op | 352.6 | 317.7 | 1,022.7 | 638.5 | 362.6 | yes |
| H2 | step starts with `PMC M <- M OR NOT M` (all ones), so every op is an AND with one shared config | 332.0 | 297.8 | 997.9 | 614.8 | 340.3 | yes |
| H3 | the next step's 8 windows slotted into this step's 2-tCK gaps between array commands (buffer words 1-8 / 9-16 alternate) | 324.9 | 288.4 | 977.8 | 606.8 | 324.3 | yes |
| H4 | predicate order for Q7 exact: ship and its window first, then supplier; second pass supplier, window, ship (row openings 5 -> 3) | | | 903.1 -> 840.1 (with H5) | | | yes |
| H5 | layout: copy of the low byte in every tile with a free 8-word slot (lineitem C and D; partsupp B); `PSEL` reads the copy in the open row | 257.2 | 220.7 | 840.1 | 541.3 | 324.3 | yes (+120 MB at SF10; generic) |
| H6 | hardware: decoder flag, a `PWGB` to buffer word 63 also loads V (no `PLD GB`); planner interleaves the `PSEL`s with a same-row AND predicate to cover the 8-tCK data wait, falls back to `PLD GB` otherwise | 223.0 | 205.5 | 775.5 | 541.3 | 289.6 | yes, as an option: -13 / -7 / -8 / 0 / -11 %; +200 GE per PU (+0.5 %) |
| H6' | direct-V without interleaving (each `PSEL` waits 8 tCK for its `PWGB`) | 368.9 | 332.0 | 1,038.8 | 654.3 | 365.3 | no: slower than H3 |
| H7 | hardware: 8-lane set-select on a 32-bit rank column (no low-byte column; 32 `PSEL` per step) | 433.9 | 397.4 | 1,190.2 | 720.7 | 431.2 | no: +19-38 % vs H3 |
| H8 | 8 lanes on the raw `l_orderkey` (no added column; runs of 8; 32 windows per step) | 540.8 | 504.9 | 1,420.7 | 830.2 | - | no: +37-75 % vs H3 |
| H9 | run length of the dealing | runs of 1-32 give the same 512 consecutive records per command, the same windows and commands; runs of 64 put 1,024 records (up to 292 orders) under a command, so one window is not exact for 29,812 of 58,580 blocks [data]; runs of 256 (old) up to 1,092 | | | | | 32 (largest exact) |
| H10 | Q7 exact (two passes) vs one-pass superset + GPU check | 840.1 vs 475.2 (-43 %); survivors 0.097 % vs 0.195 % | | | | | superset for bank time |
| H11 | chain (orders scan in the bank) vs GPU dimension work | section 8 | | | | | chain |
| H12 | skip steps whose windows are all zero (tree layout) | section 8 | | | | | only where the predicate follows the customer order |

Other queries follow the same pattern (`results/hillclimb.csv`): H0 -> H5 is -30 % (Q4), -16 % (Q5), -30 % (Q8),
-21 % (Q7s), -20 % (Q2, Q20). Commands that touch only the open row are cheap; what costs is row openings (about
60 tCK each) and PU slots (4 tCK each).

## 7. Window transport: what moves 117 K windows per query, and does it fit

**Traffic** [data]: one window per 512 lineitem records: 117,168 windows x 32 B = 3.75 MB per lineitem scan (Q7 exact:
two streams, 7.5 MB); 4,888 per channel. Partsupp: 15,632 (0.5 MB).

**Bus use** [sim, `results/transport.csv`]: each window is one `PWGB`: one column-command slot and a 2-tCK write burst
on the channel's own data bus, timed by Ramulator like a `WR` (2 tCK between column commands, write-to-read 17 tCK
and read-to-write 24 tCK turnarounds against the step's 16 `PRD`s), plus the 8-tCK buffer data wait.

| | Q3 | Q4 | Q5 | Q8 | Q10 | Q21 |
|---|---|---|---|---|---|---|
| Window data per step | 16 tCK (6.2 % of the step) | 16 (4.9 %) | 16 (4.0 %) | 16 (8.9 %) | 16 (7.2 %) | 16 (3.0 %) |
| Data bus busy (windows + config + 16 PRD) | 19.4 % | 15.4 % | 12.6 % | 27.8 % | 22.7 % | 9.6 % |
| Command issue slots used | 45 % | 46 % | 37 % | 47 % | 45 % | 40 % |
| Window stream per channel / all 24 | 1.74 / 42 GB/s | 1.38 / 33 | 1.13 / 27 | 2.50 / 60 | 2.03 / 49 | 0.83 / 20 |

The channel data bus carries 28 GB/s; the window stream uses 3-9 % of it. With H3 the window writes sit in the 2-tCK
gaps between commands to the same banks, and the turnaround after the `PRD`s is covered by the row switch; the
windows themselves cost about 0-4 tCK per step. What the join word costs (75 tCK per step) is PU slots: 8 `PLD GB`
+ 8 `PSEL` x 4 tCK, plus the config write. The direct-V flag removes the 8 `PLD GB` slots.

**Hardware that sources them** (not in the simulator; sizes [syn] or [est]):
1. **S in L2.** The dimension bitmap in rank order: 1.9 MB for orders (fits the 5070's L2), 250 KB for part. Written by
   the GPU kernel, or, in a chain, by the orders scan's `PRD` words landing with a fixed scatter of 32-bit pieces
   (bank b's piece j = ranks 512 j + 32 b .. +31) so they land in rank order with no kernel.
2. **A window unit per channel controller, next to the PIM command sequencer.** Per window: the block's base (a static
   table, one entry per 512 records; 0.47 MB at 4 B, or 117 KB as 1-byte steps since bases grow by at most 157 per
   block [data]); read the two aligned 32-B words of S that hold ranks base .. base+255; merge them bit by bit
   (position p >= base mod 256 from the first word, else the second): 256 two-way selects, **1.07 K gate-eq** in
   Nangate45 [syn, `rtl/window_merge.sv`] per channel, not per bank. Reads from L2: at most 64 B per window, 40-120
   GB/s across the 24 controllers during a scan [est from sim rates], small against the L2's bandwidth.
3. **A small FIFO** of ready windows per channel: 16 x 32 B = 512 B covers two steps ahead (two buffer sets), about
   0.2-0.5 µs of lead [sim step times] to hide the L2 read latency [est].
4. **Issue:** the sequencer sends each window as a `PWGB` with that data on the normal write path (no new DRAM
   command, no new pin). 

Answer: it fits. The command and data buses have room (data bus 10-28 % busy, command slots 37-47 % used) [sim];
the extra hardware is per channel controller (a 1 K gate-eq merge, a base table reader, a 512 B FIFO) [syn / est],
and nothing new per bank beyond the set-select build (or +200 GE with the direct-V flag).

## 8. Chaining and step skipping

**orders scan in the bank, dbgen layout** [sim; GPU column est from notes/26 rates]: the orders tile (15 M orders,
153 steps per channel) is scanned with the orders' own predicates (`o_orderdate`, `o_orderstatus`) and customer
nation / region as a range of the renumbered `o_custkey`; its `PRD` bitmap is S for the lineitem windows (bit-exact
for all 7 queries [data]). One PIM phase, no GPU in between. Barrier between scans: 27 tCK + 0.5 µs L2 turn [est].

| Query | Orders scan [sim] | GPU dimension work [est] | Bank path incl. orders scan [sim + est barrier] | GPU dimension + hand-off + lineitem scan [est + sim] |
|---|---|---|---|---|
| Q3 (tree layout, below) | 0.0012 customer + 0.0223 orders | 0.19 (segment filter, date filter, customer hop gather) | 0.115 | 0.290 |
| Q4 | 0.0159 | 0.059 | 0.130 | 0.183 |
| Q5 | 0.0348 | 0.17 | 0.174 | 0.319 |
| Q7 exact | 0.0407 (two bitmaps) | 0.12 | 0.335 | 0.424 |
| Q8 | 0.0348 | 0.17 | 0.098 | 0.243 |
| Q10 | 0.0159 | 0.059 | 0.094 | 0.147 |
| Q21 | 0.0126 | 0.032 | 0.202 | 0.232 |

**customer -> orders -> lineitem (tree layout).** `c_mktsegment` is not a key range, so Q3 needs orders stored in
customer order: orders sorted by renumbered customer, lineitem following its orders (still sorted on the order rank,
so the lineitem windows still work; 512 lineitem rows cover at most 155 orders, 512 orders at most 80 customers
[data]). Customer scan (`PCMP` segment, 16 steps) -> customer windows -> orders scan (date `PCMP` + `PSEL` on the
customer low byte) -> order windows -> lineitem scan: all three bitmaps exact [data], 0.0012 + 0.0223 ms before the
lineitem scan [sim]. Load cost: one sort of orders and lineitem (not measured here).

**Skipping steps with all-zero windows** [sim, `results/skip.json`]: in the tree layout, customers of one region are
contiguous, so are their orders and lineitems. Steps whose 8 windows are all zero need no commands:

| Query | dbgen layout: active steps, scan | tree layout: active steps, scan |
|---|---|---|
| Q5 (ASIA customers) | 100 %, 0.138 ms | 20.0 %, 0.028 ms |
| Q7s (FRANCE / GERMANY customers) | 100 %, 0.166 ms | 8.0 %, 0.014 ms |
| Q8 (AMERICA customers) | 100 %, 0.063 ms | 20.0 %, 0.012 ms |
| Q3, Q10 (not on the customer path) | 100 % | 100 % |

A GPU-only plan on the same tree layout can skip the same blocks; this helps both sides.

## 9. Hardware variants [syn, Nangate45 typical, flattened, `rtl/syn/summary.txt`]

| Variant | PU area (X register on) | Gate-eq | vs set-select build |
|---|---|---|---|
| core (join, no set-select) | 15,791 um2 | 19,789 | -49 % |
| set-select build (`rtl/src`, unchanged) | 30,995 um2 | 38,840 | - |
| + direct-V flag (`rtl/src_dv`) | 31,154 um2 | 39,040 | +0.5 % (+200 GE) |
| 8-lane set-select (`rtl/src_l8`, synthesis only) | 19,640 um2 | 24,612 | -37 % |
| decoder per channel: base / direct-V | 223 / 232 um2 | 279 / 291 | +12 GE |
| window merge per channel controller | 855 um2 | 1,072 | (controller side) |

The set-select build and decoder match `rtl/README.md` (38,840 / 279 GE). Nangate45 gate counts are about 2x the
SAED14 ones (core 11.0 K, set-select 20.2 K GE in `rtl/syn/saed14_v1`); scaled by the same ratio the direct-V flag is
about +0.1 K GE and the 8-lane set-select about 12.8 K GE in SAED14 terms [est].

## 10. Limits

- Bank time only. The GPU remainder, the dimension kernels and end-to-end times are not part of this work (GPU side:
  `gpu/`). GPU dimension times above are [est] from the notes/26 rates.
- The window unit, its L2 reads and the scatter of chained `PRD` words are not simulated; the windows are assumed
  ready when the sequencer needs them (16-deep FIFO).
- `PLD GB` and `PMC` are charged as `PALU` on the open row (one PU slot); `PSEL`, `PCC`, `PLD ROW` as `PCMP`.
- The RTL testbench presents one command per clock in issue order; it checks function, not DRAM timing.
- One sorted key path per stored copy of a table (lineitem -> orders; partsupp -> part). Part predicates on lineitem
  stay on the GPU (Q8, Q17, Q19 losses). The tree layout and the low-byte copies are load-time choices; appends are
  not handled.
- Row openings depend on the packing rule; a different schema-only packing changes which queries need one or two
  rows per step (and the denormalized comparison).
- The 8-tCK global-buffer data wait was not in the earlier filter-only results; numbers here include it.

## 11. Files and how to rerun

| File | What |
|---|---|
| `build_layout.py` | renumbering, ranks, low bytes, tree order, span checks -> `cache/*.npz`, `results/layout_sf10.json` (30 s) |
| `queries.py` | per-query sets, bank plans, DuckDB reference SQL, chains, denormalized plans |
| `sj.py` | dealing, windows, loader rule, functional model, command plans, stream with dependencies, Ramulator runs |
| `run.py` | per query: windows, functional check vs DuckDB, bitmaps, simulations of all variants, chains -> `results/sj_q<q>.json`, `tpch/cache/bin_sf10/sj_q<q>_*.bin` (3 min for all) |
| `skip.py`, `dep_check.py` | step skipping; simulator regression vs `bare.py` |
| `summarize.py`, `plot.py` | `results/summary.{csv,md}`, `hillclimb.csv`, `transport.csv`; `plots/*.png` |
| `trace_step.py` | issue cycle of every command of two steps (debug) |
| `sim/pimdep.cpp`, `sim/build.sh` | simulator front end with dependencies (built in the Vortex container like `join/pim_stream`) |
| `rtl/gen_replay.py`, `rtl/tb_sjchan.sv`, `rtl/run_replay.sh` | RTL replay |
| `rtl/src_dv/`, `rtl/src_l8/`, `rtl/syn_variants.sh`, `rtl/window_merge.sv` | hardware variants and synthesis |

```
P=/home/sai/aimdb/.venv/bin/python; cd tpch/sortjoin
sim/build.sh                                   # once
$P build_layout.py
$P run.py 2 3 4 4b 5 7 7f 7s 8 10 17 19 20 21  # + --variants ..., --no-chain, --no-sim
$P run.py 3 4 5 7 7s 8 10 21 --variants lanes8raw --no-chain
$P skip.py; $P dep_check.py; $P summarize.py > results/summary.md; $P plot.py
for c in 0 1 2 3 4; do $P rtl/gen_replay.py 3 spread_lc $c; done        # + 10/5, 4/9, 7/8, 21/10; direct_lc 3/6, 10/7
rtl/run_replay.sh verilator 0 rtl/vec/q3_spread_lc_ch*  ...; rtl/run_replay.sh verilator 1 rtl/vec/q*_direct_lc_*
rtl/syn_variants.sh
```
