#!/usr/bin/env bash
# HILL-CLIMB: build survivor_gather (libcudf from the Sirius pixi env), as build.sh.
set -euo pipefail
cd "$(dirname "$0")"
P=/home/sai/cs254_project/sirius/.pixi/envs/default
PATH=$P/bin:$PATH "$P/bin/nvcc" -ccbin "$P/bin/x86_64-conda-linux-gnu-g++" -O3 -std=c++20 -arch=sm_120 \
  --expt-extended-lambda --expt-relaxed-constexpr -I$P/include -I$P/include/rapids -L$P/lib -Xlinker -rpath=$P/lib \
  survivor_gather.cu -o survivor_gather -lcudf -lrmm
