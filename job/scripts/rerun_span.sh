#!/usr/bin/env bash
# nsys execution window (gpu_span_job.py) for <kind> in {alone, rem} of the given queries, where gpu_span.json is missing
set -uo pipefail
J=/home/sai/cs254_project/job; S=/home/sai/cs254_project/pim_exploration/sf10_all/scripts
NSYS=/home/sai/nsight-systems-2025.5/opt/nvidia/nsight-systems/2025.5.2/target-linux-x64/nsys
kind=$1; shift
for q in "$@"; do
  [ "$q" = 7c ] && export SIRIUS_YAML=$J/scripts/sirius_095.yaml || export SIRIUS_YAML=$S/sirius.yaml
  if [ $kind = alone ]; then A=$J/results/sirius/$q; SQL=$J/results/sirius/sql/$q.sql; else A=$J/results/sirius_rem/$q; SQL=$J/results/sirius_rem/sql/$q.sql; fi
  [ -f $A/gpu_span.json ] && continue
  rm -rf $A/traces/sirius_log_nsys; mkdir -p $A/traces
  flock /home/sai/cs254_project/pim_exploration/.gpu.lock $S/run_sirius.sh $SQL $A/traces/sirius_log_nsys $NSYS profile -t cuda -s none --cpuctxsw=none --backtrace=none -f true --export sqlite -o $A/traces/nsys > $A/traces/nsys_run.txt 2>&1
  /home/sai/aimdb/.venv/bin/python -I $J/scripts/gpu_span_job.py $A/traces/nsys.sqlite $A/traces/sirius_log_nsys 15 3 $A/gpu_span.json > $A/traces/span.log 2>&1 && rm -f $A/traces/nsys.sqlite $A/traces/nsys.nsys-rep
  echo "$kind $q $(test -f $A/gpu_span.json && echo ok || tail -1 $A/traces/span.log)"
done
