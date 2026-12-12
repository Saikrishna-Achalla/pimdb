#!/usr/bin/env bash
# select_bench: Sirius pixi CUDA + conda g++, as tpch/gpu/build.sh.
set -euo pipefail
cd "$(dirname "$0")"
P=/home/sai/cs254_project/sirius/.pixi/envs/default
PATH=$P/bin:$PATH "$P/bin/nvcc" -ccbin "$P/bin/x86_64-conda-linux-gnu-g++" \
  -O3 -std=c++17 -arch=sm_120 -lineinfo select_bench.cu -o select_bench
