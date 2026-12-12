#!/usr/bin/env bash
# Round-2 GPU measurements: 3 runs x 25 reps (median of 25 after one warm-up, L2 scrubbed per rep).
#   tree layout: sj_bench (unchanged binary) on all queries + r2_bench parts; dbgen layout: r2_bench chain + q21b
set -euo pipefail
cd "$(dirname "$0")"
L=/home/sai/cs254_project/pim_exploration/.gpu.lock
C=/home/sai/cs254_project/tpch/cache
R=../results/gpu
for r in 1 2 3; do
  mkdir -p $R/tree/run$r $R/dbgen/run$r
  flock $L ../../gpu/sj_bench $C/sjgpu_sf10_tree $R/tree/run$r 25 q3 q4 q5 q7 q10 q21 q20 q2 q8 q17 q19
  flock $L ./r2_bench $C/sjgpu_sf10_tree $R/tree/run$r 25 calib chain q5z q7z q8z q21b
  flock $L ./r2_bench $C/sjgpu_sf10_r2 $R/dbgen/run$r 25 chain q21b
done
