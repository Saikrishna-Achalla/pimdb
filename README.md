# pimdb: Sieve, bank-level PIM for GPU analytics

This repository holds the code, data pipelines, hardware design and results behind the paper
**"Sieve: Bank-Level Filtering and Semi-Joins for GPU Analytics"**
([`project_report/main.pdf`](project_report/main.pdf)).

Sieve adds a small fixed-function processing unit (PU) next to each bank of the GPU's GDDR7 memory.
The PUs run filters and semi-joins inside the banks, so only a one-bit-per-record survivor bitmap crosses the memory bus.
The GPU then runs the rest of the query on the surviving records.

| Result in the paper | TPC-H (22 queries, SF10) | SSB (13 queries, SF10) |
|---|---|---|
| Speedup over the Sirius GPU engine, including SQL planning (geometric mean) | 1.32× | 1.52× |
| Speedup over handwritten CUDA kernels (geometric mean) | 1.26× (up to 2.16×) | 2.12× (up to 3.32×) |
| Added area per GDDR7 bank | 2.5–5.3% | |

## Start here

- **Read the paper:** [`project_report/main.pdf`](project_report/main.pdf).
- **Check the numbers in the paper:** the result tables are committed. Regenerating the figures from them takes under a minute and needs no GPU. See [Quick check](#quick-check).
- **Rerun the experiments:** see [`REPRODUCE.md`](REPRODUCE.md). It gives the setup, the exact commands, and the order to run them in for every figure and table.

## Quick check

This rebuilds Figures 4–7 from the committed result tables and recompiles the paper.
It needs Python 3.12 or newer and a LaTeX distribution, but no GPU.

```bash
git clone https://github.com/Saikrishna-Achalla/pimdb.git
cd pimdb
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python results/plot_tpch22_paper.py
```

```bash
cd project_report && pdflatex main && bibtex main && pdflatex main && pdflatex main
```

The first block writes `project_report/figures/fig_{tpch22_sirius,tpch22_cuda,ssb13_sirius,ssb13_cuda}.{pdf,png}`.
The second rebuilds `project_report/main.pdf`.

## Repository layout

These folders produce the paper's results:

| Folder | What it holds |
|---|---|
| [`project_report/`](project_report) | Paper source (LaTeX), figures and the built PDF |
| [`results/`](results) | Final result tables (CSV), the plotting script, and the bank-area calculation |
| [`tpch/`](tpch) | TPC-H: bank layouts, PIM plans and simulation (`sortjoin/`, `full22/pim/`), handwritten CUDA kernels (`gpu/`, `sortjoin/gpu/`, `full22/baremetal/`), and Sirius runs (`full22/`) |
| [`ssb/`](ssb) | SSB: handwritten-kernel pipeline (`pim/`) and Sirius pipeline (`full13/`) |
| [`common/`](common) | `pim_compiler.py`: lowers filters and semi-joins to PIM commands and models them |
| [`rtl/`](rtl) | SystemVerilog of the per-bank PU and channel decoder, testbenches, and synthesis (`syn/saed14_v1/` gives Table II) |
| [`sim/`](sim) | Simulator setup. `patches/ramulator21/` turns Ramulator 2 into the GDDR7 PIM timing model used for every bank time |
| [`pim_exploration/sf10_all/scripts/`](pim_exploration/sf10_all/scripts), [`job/scripts/`](job/scripts), [`job/gpu/`](job/gpu), [`join/pim/configs/`](join/pim/configs) | Shared helpers: the Sirius run harness, the nsys timing parser, GPU helper kernels, and the simulator configuration |

Everything else is earlier exploration that the paper does not depend on:
- `pim_exploration/`, apart from the scripts listed above;
- `tpch_q1_analysis/` and `cudf_u4/`;
- in `tpch/`: `levels/`, `results/`, `sirius/` and the top-level `*.py` scripts;
- in `sim/`: `vortex_baseline/`, `aim_pim/` and `combined/`.

Submodules: `sirius` (the Sirius GPU SQL engine) is needed for the Sirius experiments.
`sim/vortex`, `sim/aim_simulator` and `cudf_u4/cudf` belong to the earlier exploration.

## What is and is not in the repository

The repository contains the code, the scripts, the final result tables, and the small intermediate files that the final steps read.
It leaves out everything the scripts can regenerate and anything too large for git, about 80 GB in total:

- the TPC-H and SSB datasets and their Parquet copies;
- bank layouts, bitmaps and other caches;
- RTL test vectors;
- compiled binaries;
- raw run logs.

Raw Nsight Systems exports are also left out, because they record the process environment of the machine that ran them.

## License and third-party code

This repository does not yet include a license for its own code.

Third-party code is not copied into the repository, and each project keeps its own license:
- Sirius, cuDF, Vortex and the AiM simulator come in as git submodules;
- Ramulator 2 is cloned by `sim/scripts/setup_ramulator.sh`;
- SSB dbgen is cloned by hand, as described in `REPRODUCE.md`.
