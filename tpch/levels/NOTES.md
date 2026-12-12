# Early row switch: controller scheduling for the filter PU (TPC-H, SF10)

Marks: [sim] Ramulator 2.1 GDDR7_PIM, [meas] measured on the RTX 5070, [rtl] RTL simulation, [est] estimate.

## What changed

Only the order in which the controller sends commands. Nothing on the DRAM die or in the PU changes.

`tpch/bare.py` ends every row step with `PRD x16` (one 32 B mask word per bank). The next step's row is closed
and opened only when the next `PCMP` reaches the head of the controller's in-order queue, so the 16 mask reads and
the row switch happen one after the other. `PRD` reads the PU's mask register, not the array, so the controller can
close the row first:

    before: ... PCMP(last of step s)  PRD 16                          [PWGB] PCMP(step s+1) ...
    after : ... PCMP(last of step s)  PREA  PRD 14  ACTAB <row>  PRD 2  [PWGB] PCMP(step s+1) ...

The last step keeps `PRD 16`. Same commands per step, same filters, same bitmap.

## Method

- `pimtrace_es.cpp`: copy of `join/pim_stream/pimtrace.cpp` that also accepts `PREA` (id 2) and `ACTAB <row>`
  (id 13) lines. Built by `build.sh` (same container and libramulator as the original). The original is untouched.
- `bare_es.py`: imports `bare.py` (plan, functional bitmap, tile map, baseline trace) and writes the early-switch
  trace. 24 channels, slowest channel, as `bare.py`. Every run recomputes the bitmap and asserts that its count
  equals the DuckDB reference (as `bare.py`). `base=1` replays the unchanged `bare.py` trace through the new binary:
  it gives exactly the `results/bb_q*_sf10.json` numbers (166.09 / 268.01 / 443.22 tCK per step), so the binary
  change does not affect the old traces.
- The issue-cycle trace is checked for every run: the mask is read out before the next step's first `PCMP`
  (smallest gap last `PRD` -> next `PCMP`: 27 tCK with k = 14), and the first `PRD` follows the last `PCMP` by
  at least the PU result latency (nPULAT = 2 tCK; with the early switch it is the 5 tCK `PCMP` -> `PREA` rule
  plus the `PREA` slot).

## Scan time, 24 channels, slowest channel [sim]

| Query | Rows per step | tCK/step before | after | Scan ms before | after | PIM part ms before | after |
|---|---|---|---|---|---|---|---|
| Q1  | 1 | 166.1 | **138.3** | 0.0579 | **0.0483** | 0.0583 | 0.0486 |
| Q6  | 1 | 268.0 | **207.4** | 0.0935 | **0.0723** | 0.0938 | 0.0727 |
| Q12 | 1 | 268.0 | **207.4** | 0.0935 | **0.0723** | 0.0938 | 0.0727 |
| Q14 | 1 | 166.1 | **138.3** | 0.0579 | **0.0483** | 0.0583 | 0.0486 |
| Q15 | 1 | 166.1 | **138.3** | 0.0579 | **0.0483** | 0.0583 | 0.0486 |
| Q19 | 3 | 443.2 | **383.6** | 0.1546 | **0.1338** | 0.1549 | 0.1341 |

PIM part = scan + 27 tCK read latency + 2 x 150 ns mode switch. Slowest channels: 0-5 (611 steps, the others 610),
spread between channels under 0.15 %. Same values as the one-channel replay of notes/31.

### How many PRDs before ACTAB (channel 0, 611 steps) [sim]

| PRDs before ACTAB (k) | 0 | 4 | 8 | 12 | 13 | **14** | 15 | 16 |
|---|---|---|---|---|---|---|---|---|
| Q1 / Q14 / Q15 tCK/step | 143.8 | 139.9 | 139.9 | 139.9 | 138.3 | **138.3** | 138.3 | 141.0 |
| Q6 / Q12 | 242.2 | 232.4 | 223.5 | 214.4 | 211.5 | **207.4** | 207.4 | 214.4 |
| Q19 | 415.5 | 404.9 | 395.7 | 388.6 | 385.0 | **383.6** | 383.6 | 386.2 |

14 is optimal (15 ties). With fewer, the `PRD`s left after `ACTAB`, plus the 24 tCK read-to-write bus turnaround
before the next step's `PWGB`, no longer fit inside tRCD. With 16, the 16 x 2 tCK of reads (32 tCK) are longer than
tRP (29) and push the `ACTAB` back. (Q1 at k = 3 gives 138.26, 0.06 % below k = 14: the refresh falls at a slightly
different place; not a real difference.) Full sweep: `results/sweep_k_q*.json`.

### Can the switch be hidden further? No, under the modelled timing [sim]

Other placements tried on all 24 channels (`results/es_q*_k1[45]_*`):

| Variant | Q6 / Q12 | Q19 |
|---|---|---|
| k = 14, next `PWGB` after the PRDs (chosen) | **207.4** | **383.6** |
| next `PWGB` before `PREA` | 221.3 | 395.2 |
| next `PWGB` between `PREA` and the PRDs | 227.8-228.2 | 402.6 |
| + row changes inside a step (Q19) issued as explicit `PREA` / `ACTAB` before the next filter's `PWGB` | 207.4 | 383.6 |

Why nothing more is left: from the issue trace, every row change now takes exactly 64 tCK from the last `PCMP` of
one row to the first `PCMP` of the next = 5 (`PCMP` -> `PREA`) + 29 (tRP) + 30 (tRCD). Inside a Q19 step this was
already true before the change (the controller's own `PREA` / `ACTAB` already overlap the `PWGB`); only the step
boundary had 91 (Q1) or 115 (Q6) tCK. The median step is now exactly the floor:
`4 tCK x (PCMPs - 1 per row) + 64 per row`: Q1 60 + 64 = 124, Q6 124 + 64 = 188, Q19 148 + 3 x 64 = 340 tCK (all
measured as the median step in the trace). The mean is 10-12 % higher because of refresh (REFab, tRFC 315 tCK
every tREFI 3327). Under lockstep a bank has one open row, so two row switches cannot overlap; tRAS (61) never binds
(ACT -> last PCMP + 5 is at least 63 tCK). A controller that puts each refresh into a row switch (the rows are closed
anyway) would save at most the 64 tCK reopen per refresh, about 2 % [est]; not tried.

### DRAM timing and power as modelled

- Enforced for the explicit commands (yaml constraints of `gddr7pim_1ch.yaml`): `PCMP` -> `PREA` 5, `PREA` -> `ACTAB`
  29 (tRP), `ACTAB` -> `PCMP` 30 (tRCD), `ACTAB` -> `PREA` 61 (tRAS), `ACTAB` -> `ACTAB` 90 per bank (tRC) and 4
  per channel (tRRD). `PRD` and `PWGB` have no row rule (they touch only registers / the global buffer), so the
  simulator lets them run while the row is closed or opening; that is exactly what the circuit check below
  verifies for the PU.
- Activation power: the simulator does **not** limit it. Ramulator's GDDR7 has no four-activate window (tFAW) and
  the GDDR7_PIM extension counts an all-bank `ACTAB` as one activate for tRRD (docstring of
  `sim/ramulator21/python/ramulator/dram/gddr7_pim.py`), so 16 banks open at once with no stagger. This is the base
  model's assumption for every PIM result, before and after this change. The change adds no activates (one
  `ACTAB` per row, as before); it raises the activate rate by the speed-up, 1.20x (Q1/Q14/Q15), 1.29x (Q6/Q12),
  1.16x (Q19): one all-bank activate per 138 / 207 / 128 tCK on average instead of 166 / 268 / 148. Whether the
  device's power delivery allows that rate of 16-bank activates is not checked by the simulator.

## Circuit-level legality [rtl]

Question: does the PU return the right mask on `PRD` while the row is closed or an activate is in flight?

Reading `rtl/src`: `pu.sv` drives `rd_data = prd_sel ? m_q : arr_data`; `m_q` is a flip-flop register written only
by `PCMP` (and the join commands); `prd_sel` comes from `pu_decoder.sv` one slot after the `PRD`. Neither the mask
register nor the select depends on the row state, the sense-amp word `x`, or the array read data. `PREA` / `ACTAB` are
row commands; they never reach the PU decoder. The one ordering rule: the next step's first `PCMP` (op SET)
overwrites M, so all 16 `PRD`s must issue before it; the in-order controller guarantees this and the trace shows a
gap of at least 27 tCK (6+ PU slots).

Testbench `rtl/tb_early.sv` (new; `rtl/src` unchanged): `pu_decoder` + 16 `pu`, each bank with its own row words,
real SF10 data (`gen_early.py`, bare.py filters, 8 consecutive steps of channel 0). Each step ends `PREA`, 2 idle
slots, `PRD` banks 0-13, `ACTAB`, 8 idle slots, `PRD` banks 14-15. From `PREA` to the next step's first `PCMP`
the testbench drives the sense-amp word, the normal array read data and the global-buffer bus to X (Icarus) or to
new random values every slot (Verilator). Expected PRD words: the `bare.bitmap` bits of that bank and step.

| Vectors | Configuration | Icarus (X) | Verilator (random) |
|---|---|---|---|
| Q6, Q19, Q1 (128 PRDs each, 112 with the row closed / opening) | filter only, X register 0/1 | 0 errors | 0 errors |
| Q6, Q19 | filter + join + set-select | 0 errors | 0 errors |
| negative control: last 2 PRDs of each step moved after the next step's PCMPs | filter only | 14 / 11 errors (caught) | 14 / 11 errors |

18 of 18 runs as expected. Result: **the PU is legal for the early switch**; its PRD output depends only on M.

Assumption on the DRAM side (not in the RTL, not verified): the bank's column read path from the PU's read-path mux
to the channel I/O (global data lines, column-timing control, serializer) can carry a `PRD` while the bank is
precharging or activating. In a normal DRAM this path is idle during PRE / ACT (no column select is active; the
array's local data lines are disconnected from the bit lines), so nothing else drives it, but the device's command
decoder must accept a column-read-type command to a bank that is not in the active state and enable the data-line
drivers for it. `PRD` is a new command anyway, so this is a decoder rule, not a change to the array. A second
assumption, inherited unchanged: the simulator spaces `PRD`s 2 tCK apart while the RTL models one column command
per 4 tCK slot; the early switch does not change that.

## GPU: selection on the bitmap vs on a byte mask [meas]

The levels note (notes/31 section 3.1) says `select_mask` was timed on a 60 MB byte mask. That is not the case for
the own chains: `tpch/gpu/ops.cuh select_mask` already reads a 1-bit-per-row bitmap (32-bit words, 7.5 MB at SF10),
and the chain times (0.041 / 0.061 / 0.041 / 0.063 / 0.035 ms) were taken on that. The 1 B/row form appears only in
the Sirius path (`survivor_gather.cu` uses an all-true BOOL8 column, 60 MB, with the bitmap as its validity mask).
So no new bit-input operator was needed; `levels/gpu/select_ops.cuh` adds the byte-input counterpart
(`select_flag`, generic, 16 B loads) only to compare.

`levels/gpu/select_bench` on each query's PIM bitmap (`make_bitmaps.py`, from `bare.bitmap`), CUDA events around
the one operator, median of 50, after the input was just written (L2-warm) or after a 256 MB eviction pass (cold;
same numbers within 0.001 ms). Both return the bitmap's popcount and the same row ids.

| Query | Survivors | bit (7.5 MB), ms | byte (60 MB), ms | chain's select_mask, ms (gpu_q*_sf10.log) |
|---|---|---|---|---|
| Q1  | 98.6 % | 1.097 | 1.109 | not used (masked group-by) |
| Q6  | 1.90 % | 0.041 | 0.111 | 0.041 |
| Q12 | 4.33 % | 0.059 | 0.118 | 0.061 |
| Q14 | 1.25 % | 0.039 | 0.109 | 0.041 |
| Q15 | 3.78 % | 0.061 | 0.118 | 0.063 |
| Q19 | 0.33 % | 0.035 | 0.104 | 0.035 |

The bitmap form is 2-3x faster than a byte mask at low survival and equal to what the chains already measured.
(Q1 is bound by writing 59 M row ids either way.)

## End-to-end [meas GPU / Sirius + sim PIM] (`compose_levels.py`)

### (a) Own chain alone vs own chain + PU (method of bank_share.py question 2)

| Query | Own chain, ms | + PU before | x | + PU after | x | + PU after, select on the PIM bitmap | x |
|---|---|---|---|---|---|---|---|
| Q1  | 6.685 | 6.536 | 1.02 | 6.527 | 1.02 | 6.527 | 1.02 |
| Q6  | 0.604 | 0.276 | 2.19 | 0.254 | **2.37** | 0.254 | 2.37 |
| Q12 | 1.038 | 0.708 | 1.47 | 0.687 | **1.51** | 0.685 | 1.52 |
| Q14 | 0.414 | 0.265 | 1.56 | 0.255 | **1.62** | 0.253 | 1.64 |
| Q15 | 0.656 | 0.506 | 1.30 | 0.497 | **1.32** | 0.495 | 1.33 |
| Q19 | 0.743 | 0.363 | 2.05 | 0.342 | **2.17** | 0.342 | 2.17 |
| geomean | | | 1.546 | | **1.606** | | 1.610 |
| without Q1 | | | 1.679 | | 1.757 | | 1.762 |

### (b) Sirius alone vs Sirius + PIM (method of bank_share.py question 1)

With planning = original-planning basis (hc_origplan.py). GPU-built bitmap = the bank's PIM part replaced by the
chain's measured `cmp_mask` kernels (does not depend on the scan). Q1 is not offloaded (gate): 1.00x everywhere.

| Query | Sirius wp, ms | + PIM before | after | x before | x after | x GPU bitmap | Sirius np | x before | x after | x GPU bitmap |
|---|---|---|---|---|---|---|---|---|---|---|
| Q6  | 11.00 | 3.700 | 3.679 | 2.973 | 2.990 | 2.724 | 8.641 | 6.444 | 6.547 | 5.144 |
| Q12 | 17.00 | 7.366 | 7.345 | 2.308 | 2.315 | 2.206 | 13.619 | 3.418 | 3.436 | 3.149 |
| Q14 | 9.00  | 5.459 | 5.449 | 1.649 | 1.652 | 1.602 | 6.097 | 2.385 | 2.394 | 2.245 |
| Q15 | 11.00 | 7.579 | 7.569 | 1.451 | 1.453 | 1.421 | 7.953 | 1.755 | 1.759 | 1.695 |
| Q19 | 22.25 | 6.510 | 6.489 | 3.418 | 3.429 | 3.224 | 18.632 | 6.443 | 6.489 | 5.676 |
| geomean (6 queries) | | | | **1.957** | **1.961** | 1.880 | | **2.899** | **2.916** | 2.655 |

Plain reading: the early switch takes 13-23 % off every scan (0.010-0.021 ms per query). Against the own chains
that is 1.55x -> 1.61x; against Sirius it is invisible (0.01-0.02 ms out of 4-8 ms).

## Rerun

```
cd tpch/levels
./build.sh                                              # pimtrace_es (container)
for q in 1 6 12 14 15 19; do
  python3 bare_es.py run $q 14 post 0 1                 # baseline through the new binary (= bb_q*_sf10.json)
  python3 bare_es.py run $q 14 post 0                   # early switch -> results/es_q<q>_k14_post_i0_sf10.json
  python3 bare_es.py sweep $q                           # k = 0..16 -> results/sweep_k_q<q>.json
done
python3 bare_es.py run 19 14 post 1                     # explicit in-step switches; also pw = pre | mid
rtl/run_tb.sh                                           # circuit check, about 3 min, exits 0 only if all 18 runs behave
python3 gpu/make_bitmaps.py && gpu/build.sh
for q in 1 6 12 14 15 19; do echo "== Q$q"; flock /home/sai/cs254_project/pim_exploration/.gpu.lock \
  gpu/select_bench gpu/data/q${q}_bitmap.bin 59986052 50; done > results/select_bench_sf10.txt
python3 compose_levels.py                               # tables above -> results/levels_composed.csv
```

Files: `pimtrace_es.cpp`, `build.sh`, `bare_es.py`, `compose_levels.py`, `rtl/{gen_early.py,tb_early.sv,run_tb.sh}`,
`gpu/{select_ops.cuh,select_bench.cu,make_bitmaps.py,build.sh}`, `results/`. No existing file was modified.
