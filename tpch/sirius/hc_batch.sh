#!/usr/bin/env bash
# HILL-CLIMB batch: hc_batch.sh <run_name> "<q>:<case> <case>..." ...   -> results/hc/<run_name>/q<q>_<case>
# Checks that no other process uses the GPU before each query's runs.
set -uo pipefail
H="$(cd "$(dirname "$0")" && pwd)"; RUN=$1; shift
export HC_OUT="$H/../results/hc/$RUN"; mkdir -p "$HC_OUT"
for spec in "$@"; do
  q=${spec%%:*}; cases=${spec#*:}
  n=$(nvidia-smi --query-compute-apps=pid --format=csv,noheader | wc -l)
  [ "$n" -eq 0 ] || { echo "GPU busy ($n apps), waiting"; sleep 30; }
  "$H/run_hc.sh" "$q" $cases 2>&1 | grep -E "^==|warm median|result:|error|Error" 
done
