#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
P=/home/sai/cs254_project/sirius/.pixi/envs/default
PATH=$P/bin:$PATH "$P/bin/nvcc" -ccbin "$P/bin/x86_64-conda-linux-gnu-g++" \
  -O3 -std=c++17 -arch=sm_120 -lineinfo tpch_extra_bench.cu -o tpch_extra_bench
