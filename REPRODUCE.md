# Reproducing the Sieve paper

This guide reruns every experiment in [`project_report/main.pdf`](project_report/main.pdf), from the datasets to the final figures and tables.
You can stop at any of three depths:

| Depth | What you get | Needs | Time |
|---|---|---|---|
| **A. Figures from committed results** | Figures 4–7 and the paper PDF | Python 3.12+, LaTeX | about 1 minute |
| **B. Full rerun** | Every number in Figures 4–7, plus the RTL check | NVIDIA RTX 5070 (or another sm_120 GPU), Linux, pixi, CMake, GCC 11+, OSS CAD Suite, Nsight Systems, about 150 GB of free disk | about a day of compute |
| **C. Synthesis** | Table II (area and power) | Licensed Synopsys Design Compiler, VCS and PrimeTime/PrimePower, and the SAED14 library | a few hours |

Most of depth B's time goes to the Sirius runs, where every query runs twice, once for timing and once under Nsight Systems, and to the GPU benchmarks (three runs of 25 repetitions each).
Per-step times were not recorded, except where a step below gives one.

Depth A is covered in the [README](README.md#quick-check).
The rest of this file covers B and C.

---

## 1. One-time setup

### 1.1 Hardware and software used for the paper

| Item | Version used |
|---|---|
| GPU | NVIDIA GeForce RTX 5070, 12 GB GDDR7 (sm_120, 48 SMs) |
| NVIDIA driver | 580.173.02 |
| CUDA | 13.5 (`nvcc` from Sirius's pixi environment) |
| OS | Fedora Linux 43, x86-64 |
| Python | 3.14, with the packages in [`requirements.txt`](requirements.txt) (any Python 3.12 or newer) |
| Nsight Systems | 2025.5.2 |
| Sirius | submodule commit `f2e4784`, with DuckDB 2.0.0 |
| Ramulator 2 | `CMU-SAFARI/ramulator2` commit `7bead6c` plus the patches in `sim/patches/ramulator21/` |
| RTL simulation | OSS CAD Suite 2026-11-03 (Verilator 5.055, Icarus Verilog 14) |
| Synthesis (Table II only) | Synopsys DC Y-2026.03-SP2, PrimeTime/PrimePower Y-2026.03-SP3, VCS X-2025.06-SP1, SAED14 EDK 08/2025 |

Other GPUs of the same architecture should run the code, but the measured times will differ.

### 1.2 Get the code

The full submodule tree is very large: Sirius alone pulls in several big projects.
Clone only what the paper needs:

```bash
git clone https://github.com/Saikrishna-Achalla/pimdb.git
cd pimdb
git submodule update --init sirius
export PIMDB="$PWD"
```

Then initialise only the Sirius submodules its build needs.
Running `--init` with no paths would also pull several large projects the build does not use.

```bash
git -C sirius submodule update --init --recursive \
    duckdb substrait cucascade sirius-duckdb/duckdb sirius-duckdb/extension-ci-tools
```

### 1.3 Paths the scripts expect

The scripts were run from a checkout at **`/home/sai/cs254_project`**, and that absolute path is written into most of them.
They also call a few tools by absolute path.
The simplest way to run them unchanged is to make those paths exist:

```bash
sudo mkdir -p /home/sai && sudo chown "$USER" /home/sai
ln -s "$PIMDB" /home/sai/cs254_project                      # the repository
python3 -m venv /home/sai/aimdb/.venv                       # the Python environment the scripts call
/home/sai/aimdb/.venv/bin/pip install -r "$PIMDB/requirements.txt"
NSYS_DIR=/home/sai/nsight-systems-2025.5/opt/nvidia/nsight-systems/2025.5.2/target-linux-x64
mkdir -p "$NSYS_DIR" && ln -s "$(command -v nsys)" "$NSYS_DIR/nsys"   # Nsight Systems 2025.5.2
```

Two more locations are used:

| Location | What must be there |
|---|---|
| `$PIMDB/sirius/.pixi/envs/default` | Created when you build Sirius (step 1.4). Every `build*.sh` takes `nvcc` from here. |
| `~/tools/oss-cad-suite/bin` (in your own home directory) | OSS CAD Suite. `tpch/sortjoin/rtl/run_replay.sh` puts it on `PATH`. Steps 2.2, 2.3 and 2.7 all replay command streams through the RTL with Verilator or Icarus. |

If you would rather not create `/home/sai`, rewrite the path in every script and in the committed SQL:

```bash
grep -rl /home/sai/cs254_project --include='*.py' --include='*.sh' --include='*.sql' . \
  | xargs sed -i "s#/home/sai/cs254_project#$PIMDB#g"
```

Then rewrite the Python and Nsight Systems paths the same way, and use `P=$PIMDB/.venv/bin/python` in step 2.0:

```bash
python3 -m venv $PIMDB/.venv && $PIMDB/.venv/bin/pip install -r $PIMDB/requirements.txt
grep -rl /home/sai/aimdb/.venv --include='*.py' --include='*.sh' . \
  | xargs sed -i "s#/home/sai/aimdb/.venv#$PIMDB/.venv#g"
grep -rl /home/sai/nsight-systems-2025.5 --include='*.sh' . \
  | xargs sed -i "s#/home/sai/nsight-systems-2025.5/opt/nvidia/nsight-systems/2025.5.2/target-linux-x64/nsys#$(command -v nsys)#g"
```

All GPU measurements take a lock with `flock pim_exploration/.gpu.lock`, so no two measurements share the GPU.
The file is created on first use.

### 1.4 Build the tools

**Sirius (GPU SQL engine).** Install [pixi](https://pixi.sh) 0.78 or newer, then:

```bash
cd $PIMDB/sirius && pixi run make
```

This builds `sirius/sirius-duckdb/build/release/duckdb` and the Sirius extension, and creates the pixi environment with `nvcc`.

**Ramulator 2 with the GDDR7 PIM model** (bank timing for every figure):

```bash
$PIMDB/sim/scripts/setup_ramulator.sh
```

This clones Ramulator 2 at commit `7bead6c` into `sim/ramulator21` and applies the two patches in `sim/patches/ramulator21/`.
It then builds `sim/ramulator21/libramulator.so`.
It needs CMake, GCC 11 or newer, and network access, because CMake downloads yaml-cpp and fmt.
The paper's build used GCC 11.4.
`sim/ramulator21/` is ignored by git, so it won't show up as untracked.

**Simulator front ends** `pimdep` and `pimdep_es`, which replay PIM command streams through Ramulator:

```bash
R=$PIMDB/sim/ramulator21
INC="-I$R/src -I$R/ext/yaml-cpp/include -I$R/ext/fmt/include"
g++ -O2 -std=c++20 $INC $PIMDB/tpch/sortjoin/sim/pimdep.cpp -o $PIMDB/tpch/sortjoin/sim/pimdep \
    -L$R -lramulator -Wl,-rpath,$R
g++ -O2 -std=c++20 $INC $PIMDB/tpch/sortjoin/r2/sim/pimdep_es.cpp -o $PIMDB/tpch/sortjoin/r2/sim/pimdep_es \
    -L$R -lramulator -Wl,-rpath,$R
```

These are the same commands as `tpch/sortjoin/sim/build.sh` and `tpch/sortjoin/r2/sim/build.sh`.
Those two scripts run the commands inside the author's private build container, so run the commands directly instead.

### 1.5 Generate the datasets

**TPC-H SF10** (about 2.5 GB of Parquet), using Sirius's generator:

```bash
cd $PIMDB/sirius/test/tpch_performance
pixi run bash generate_tpch_data.sh 10
```

The scripts expect the data in `sirius/test_datasets/tpch_parquet_sf10/` and nowhere else.
To keep it elsewhere, put a symbolic link at that path.

**SSB SF10** (about 6 GB of `.tbl` files), using [SSB dbgen](https://github.com/eyalroz/ssb-dbgen) at commit `ae1e254`:

```bash
git clone https://github.com/eyalroz/ssb-dbgen.git $PIMDB/ssb/ssb-dbgen
cd $PIMDB/ssb/ssb-dbgen && git checkout ae1e254
cmake -B build && cmake --build build
mkdir -p $PIMDB/ssb/data/sf10 && cd $PIMDB/ssb/data/sf10
ln -s $PIMDB/ssb/ssb-dbgen/build/dists.dss .
$PIMDB/ssb/ssb-dbgen/build/dbgen -s 10
```

To check the result, `lineorder.tbl` should have 59,986,217 rows.

---

## 2. Run the experiments

### 2.0 Before you start

**Remove the committed outputs that the scripts would otherwise reuse.**
The Sirius run scripts skip any query that already has a `timing.json` or `gpu_span.json`.
`gpu_charges_tpch22.py` reuses the measurements already stored in its output file.
Both kinds of output are committed, so without this step a rerun silently reports the paper's numbers:

```bash
cd $PIMDB
rm -rf tpch/full22/sirius_alone/q* tpch/full22/sirius_rem/q* ssb/full13/sirius_alone/q* ssb/full13/sirius_rem/q*
rm -f  tpch/full22/cache/gpu_charges_tpch22.json tpch/full22/cache/part_vocabs.json
```

`plan_and_sim_all22.py` (step 2.3) builds `part_vocabs.json` and the Q9 `part` bitmap together.
It skips both if `part_vocabs.json` already exists, so that file must be removed too.

**Order.** Run the steps in the order below, because later steps read files that earlier steps write.
For example:
- the SSB step (2.2) calibrates its cost model on the GPU measurements of step 2.1;
- the remaining TPC-H steps read the GPU hand-off cost (`GAP_MS`) from the SSB step's `ssb/pim/results/ssb_summary.json`.

**Conventions.** Set `P` in your shell; every step below uses it:

```bash
P=/home/sai/aimdb/.venv/bin/python
```

- **Handwritten-kernel runs:**
  - before each repetition, the L2 cache is flushed by writing a 256 MB buffer;
  - one warm-up run is followed by 25 timed repetitions, and the median is taken;
  - the whole run is repeated three times, and the median of the three is reported.
- **Sirius runs:** 15 iterations, of which the first 3 are dropped, in a single run.
- **Checking:** every query result is checked against DuckDB on the CPU.

### 2.1 TPC-H sort-join queries: bank side and GPU kernels

**Bank layouts, plans and simulation**, following [`tpch/sortjoin/NOTES.md`](tpch/sortjoin/NOTES.md#11-files-and-how-to-rerun):

```bash
cd $PIMDB/tpch/sortjoin
$P build_layout.py                                  # about 30 s -> cache/*.npz
$P run.py 2 3 4 4b 5 7 7f 7s 8 10 17 19 20 21       # about 3 min -> results/sj_q*.json, tpch/cache/bin_sf10/
```

**GPU kernels** (from [`tpch/sortjoin/gpu/NOTES.md`](tpch/sortjoin/gpu/NOTES.md)):

```bash
cd $PIMDB/tpch/sortjoin/gpu
$P prep.py 10                     # -> tpch/cache/sjgpu_sf10
./build.sh
for r in 1 2 3; do
  mkdir -p ../results/gpu/run$r
  flock $PIMDB/pim_exploration/.gpu.lock ./sj_bench ../../cache/sjgpu_sf10 ../results/gpu/run$r 25 \
      q3 q4 q5 q7 q10 q21 q20 q2 q8 q17 q19
done
$P aggregate.py
cd $PIMDB/tpch/sortjoin && $P skip.py && $P summarize.py > results/summary.md && $P compose_sj.py
```

**Second-round layouts, chains and cost model** (from [`tpch/sortjoin/r2/NOTES.md`](tpch/sortjoin/r2/NOTES.md)):

```bash
cd $PIMDB/tpch/sortjoin/r2
$P run_es.py sweep && $P run_es.py run && $P run_es.py check
$P skip_tree.py
$P gpu/prep_r2.py
gpu/build.sh && gpu/run_all.sh
$P aggregate_r2.py && $P gate_r2.py && $P compose_r2.py   # -> results/gpu/r2_chains.csv, results/composed_r2.csv
```

### 2.2 Figure 7: SSB with handwritten CUDA kernels

```bash
cd $PIMDB/ssb/pim
$P build_layout.py          # bank layout and DuckDB reference results -> cache/sf10/, results/layout_sf10.json
$P run_ssb.py               # bank bitmaps, functional check, simulation, RTL replay -> cache/sf10/bank_q*.bin
$P gpu/write_consts.py
gpu/build.sh
for r in 1 2 3; do
  flock $PIMDB/pim_exploration/.gpu.lock gpu/ssb_bench cache/sf10 results/gpu/ssb_run$r.csv 25
done
$P compose_ssb.py           # -> results/composed_ssb.csv, gate_ssb.json, ssb_summary.json
```

Result: `ssb/pim/results/composed_ssb.csv`.

### 2.3 Figure 5: TPC-H with handwritten CUDA kernels (all 22 queries)

```bash
cd $PIMDB
$P results/generate_summary.py                     # -> results/sf10_tpch_ssb_summary.csv
$P tpch/full22/pim/plan_and_sim_all22.py           # plans, bitmaps checked against DuckDB, simulation, RTL replay
$P tpch/full22/baremetal/prep_extra.py             # -> tpch/full22/cache/bm_gpu/
tpch/full22/baremetal/build.sh
for r in 1 2 3; do
  flock pim_exploration/.gpu.lock tpch/full22/baremetal/tpch_extra_bench \
      tpch/cache/sjgpu_sf10 tpch/full22/cache/bm_gpu tpch/full22/baremetal/run$r.json 25
done
$P tpch/full22/scripts/compose_tier2_baremetal.py  # -> results/tpch22_baremetal_vs_pim.csv
```

`plan_and_sim_all22.py` writes `tpch/full22/cache/pim_sim_all22.json`.

`generate_summary.py` has two things to know:
- **Side effect:** it also rewrites `ssb/pim/NOTES.md` from the new SSB results.
- **Committed inputs:** it reads the TPC-H Q2 and Q20 dictionary-encoding results from the committed files `tpch/sortjoin/results/part_dict_phase1.json` and `phase1_composed.json`. `tpch/sortjoin/part_dict_phase1.py` and `phase1_summary.py` produce them, and this guide uses the committed copies.
  It also reads, if present, the Crystal baseline in `ssb/pim/results/crystal_sf10/crystal_sf10.csv`. That file is made by `ssb/pim/run_crystal_sf10.sh` and is not part of the paper.

`plan_and_sim_all22.py` replays one new query's command stream through the RTL with Icarus Verilog.

Result: `results/tpch22_baremetal_vs_pim.csv`.

### 2.4 Figure 4: TPC-H on Sirius

```bash
cd $PIMDB
tpch/full22/scripts/run_sirius_alone_all22.sh       # Sirius alone: timing, DuckDB check, nsys -> tpch/full22/sirius_alone/
$P tpch/full22/pim/make_rem_tpch22.py              # survivor tables and remainder SQL -> tpch/full22/cache/rem/, sirius_rem/sql/
tpch/gpu/build_sgs.sh                              # survivor gather kernel
job/gpu/build.sh                                   # GPU helper kernels (dimension bitmaps, windows)
$P tpch/full22/pim/gpu_charges_tpch22.py           # -> tpch/full22/cache/gpu_charges_tpch22.json
tpch/full22/scripts/run_sirius_rem_tpch22.sh        # Sirius on the survivor tables -> tpch/full22/sirius_rem/
$P tpch/full22/scripts/compose_tier1_sirius.py     # -> results/tpch22_sirius_vs_pim.csv
```

Result: `results/tpch22_sirius_vs_pim.csv`.

### 2.5 Figure 6: SSB on Sirius

```bash
cd $PIMDB/ssb/full13/scripts
$P make_parquet.py              # .tbl -> ssb/full13/parquet_sf10/
./run_sirius_ssb.sh alone       # Sirius alone (generates any SQL that is missing; the SQL is committed)
$P make_rem_ssb.py              # survivor tables; each remainder query checked against DuckDB
./run_sirius_ssb.sh rem         # Sirius on the survivor tables
$P gpu_charges_ssb.py           # survivor gather cost -> ssb/full13/cache/gpu_charges_ssb.json
$P compose_ssb_sirius.py        # -> results/ssb13_sirius_vs_pim.csv
```

Result: `results/ssb13_sirius_vs_pim.csv`.

### 2.6 Plots

```bash
cd $PIMDB && $P results/plot_tpch22_paper.py    # -> project_report/figures/fig_*.{pdf,png} (Figures 4-7)
```

### 2.7 RTL check (Section IV, "RTL check")

This replays the exact command streams of 11 channels from TPC-H Q3, Q4, Q7, Q10 and Q21 through the RTL of one channel: its decoder and 16 PUs.
It needs the bank layouts from step 2.1.

```bash
cd $PIMDB/tpch/sortjoin
for c in 0 1 2 3 4; do $P rtl/gen_replay.py 3 spread_lc $c; done
$P rtl/gen_replay.py 10 spread_lc 5;  $P rtl/gen_replay.py 4 spread_lc 9
$P rtl/gen_replay.py 7 spread_lc 8;   $P rtl/gen_replay.py 21 spread_lc 10
$P rtl/gen_replay.py 3 direct_lc 6;   $P rtl/gen_replay.py 10 direct_lc 7
cd rtl
./run_replay.sh verilator 0 vec/q*_spread_lc_ch*
./run_replay.sh verilator 1 vec/q*_direct_lc_*
```

Expected: the two commands end with `== 9 of 9 vector sets passed (verilator, dv=0)` and `== 2 of 2 vector sets passed (verilator, dv=1)`, and every `RESULT` line reports 0 errors.
The PRD words (the mask words read out) add up to 107,456, which is 6,716 steps × 16 PUs.
Each command takes under a minute.
The committed logs `tpch/sortjoin/rtl/replay_{v0,v1,i0,i1}.log` show the paper's run.

### 2.8 Table II: area and power (depth C)

Table II comes from Synopsys Design Compiler and PrimePower on the SAED14 library, with switching activity from VCS.
These tools and the library need a license.
[`rtl/syn/saed14_v1/README.md`](rtl/syn/saed14_v1/README.md) records:
- the exact RTL commit (`8f481b2`);
- the tool versions;
- the commands (`scripts/run_dc.sh`, `scripts/run_pwr.sh`, `per_op.py`);
- every reported number.

The netlists and the SAED14 cell models are not committed, because the library license does not allow it.
Table II's "Full PU" column is the `all_x1` configuration in that README.

`rtl/syn/syn.sh` is a separate open-source Yosys flow on Nangate45.
It is not the source of Table II.

The PU's share of a GDDR7 bank is worked out, with sources, in [`results/pu_area_share.md`](results/pu_area_share.md).

---

## 3. Expected results

| File | Paper item | Headline numbers |
|---|---|---|
| `results/tpch22_sirius_vs_pim.csv` | Fig. 4 | 1.32× geometric mean over 22 queries, 1.47× over the 16 offloaded |
| `results/tpch22_baremetal_vs_pim.csv` | Fig. 5 | 1.26× over 22 queries, 1.44× over the 14 offloaded, maximum 2.16× (Q20) |
| `results/ssb13_sirius_vs_pim.csv` | Fig. 6 | 1.52× over 13 queries |
| `ssb/pim/results/composed_ssb.csv` | Fig. 7 | 2.12× over 13 queries, maximum 3.32× (Q4.2), Q3.4 at 0.90× |
| `rtl/syn/saed14_v1/README.md` | Table II | Full PU 6,279 µm², 1.79 mW at 438 MHz |

Bank times come from simulation and are deterministic.
GPU times are measured, so they vary somewhat between runs and machines.

## 4. Troubleshooting

- **A rerun reports exactly the paper's numbers**: the committed outputs were reused. See step 2.0.
- **`libramulator.so` not found**: run `sim/scripts/setup_ramulator.sh` (step 1.4).
- **`verilator: command not found`** (steps 2.2, 2.7) or **`iverilog: command not found`** (step 2.3): install OSS CAD Suite in `~/tools/oss-cad-suite` (step 1.3).
- **A Sirius result does not match DuckDB**: the run script records the check in the query's `timing.json`. Look at the Sirius log in that query's `traces/` folder.
- **Times much higher than expected**: make sure nothing else is using the GPU. All measurements take `pim_exploration/.gpu.lock`, but other programs don't.
