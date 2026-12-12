#!/usr/bin/env bash
# Sirius pixi CUDA + conda g++, as join/gpu/build.sh.
set -euo pipefail
cd "$(dirname "$0")"
P=/home/sai/cs254_project/sirius/.pixi/envs/default
PATH=$P/bin:$PATH "$P/bin/nvcc" -ccbin "$P/bin/x86_64-conda-linux-gnu-g++" \
  -O3 -std=c++17 -arch=sm_120 -lineinfo tpch_bench.cu -o tpch_bench
