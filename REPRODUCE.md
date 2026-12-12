# Reproducing the Sieve paper results

The paper is in `project_report/` (`main.tex`, built PDF `main.pdf`).
This file lists the script behind each figure and table.

Generated data are not in the repository because of their size: the TPC-H and SSB datasets, the Parquet files, the bank layouts and caches, the RTL test vectors, compiled binaries, and raw Nsight Systems exports.
The scripts below rebuild them.
Each folder's `NOTES.md` or `README.md` describes the method, the commands and the checks in detail.

## Hardware and software used

- An NVIDIA RTX 5070 GPU with CUDA 12.
- Sirius, the GPU extension of DuckDB (see `sirius/`).
- DuckDB, used as the reference for checking query results.
- The SK hynix AiM simulator and Ramulator 2 for bank timing (`sim/`).
- Verilator or Icarus Verilog for RTL simulation.
- Synopsys Design Compiler and PrimePower with the SAED14 library for synthesis.

## Figures and tables

| Paper item | Result file | Produced by |
|---|---|---|
| Fig. 4: TPC-H on Sirius ± Sieve | `results/tpch22_sirius_vs_pim.csv` | `tpch/full22/scripts/run_sirius_alone_all22.sh`, `run_sirius_rem_tpch22.sh`, then `compose_tier1_sirius.py` |
| Fig. 5: TPC-H with handwritten CUDA kernels ± Sieve | `results/tpch22_baremetal_vs_pim.csv` | `tpch/full22/baremetal/` (kernels, `build.sh`) and `tpch/sortjoin/` (bank layouts and simulation, `run.py`), then `tpch/full22/scripts/compose_tier2_baremetal.py` |
| Fig. 6: SSB on Sirius ± Sieve | `results/ssb13_sirius_vs_pim.csv` | `ssb/full13/scripts/`: `make_parquet.py`, `gen_sql_ssb.py`, `run_sirius_ssb.sh alone`, `make_rem_ssb.py`, `run_sirius_ssb.sh rem`, `gpu_charges_ssb.py`, then `compose_ssb_sirius.py` |
| Fig. 7: SSB with handwritten CUDA kernels ± Sieve | `ssb/pim/results/composed_ssb.csv` | `ssb/pim/`: `build_layout.py`, `run_ssb.py`, then `compose_ssb.py` (see `ssb/pim/NOTES.md`) |
| Figs. 4–7 (plots) | `project_report/figures/fig_*.pdf` | `results/plot_tpch22_paper.py` |
| Survivor gather cost | measured by `tpch/gpu/survivor_gather_str.cu` | `tpch/gpu/build_sgs.sh` |
| Table II: PU area and power | `rtl/syn/saed14_v1/README.md` | `rtl/syn/syn.sh` on `rtl/src/` |
| PU share of a GDDR7 bank | `results/pu_area_share.md` | calculation and sources in that file |
| RTL check (107,456 mask words) | `tpch/sortjoin/rtl/replay_*.log` | `tpch/sortjoin/rtl/gen_replay.py`, then `tpch/sortjoin/rtl/run_replay.sh` (see `tpch/sortjoin/NOTES.md`) |

## Building the paper

```
cd project_report
pdflatex main && bibtex main && pdflatex main && pdflatex main
```
