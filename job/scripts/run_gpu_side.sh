#!/usr/bin/env bash
# For each JOB query: (1) Sirius remainder wall timing + DuckDB-CPU check (parse_timing.py), (2) nsys execution
# window (gpu_span.py, as tpch/sirius/run_query.sh) of the remainder and (3) of the original query (alone).
#   run_gpu_side.sh [queries...]
set -uo pipefail
J=/home/sai/cs254_project/job; S=/home/sai/cs254_project/pim_exploration/sf10_all/scripts
LOCK=/home/sai/cs254_project/pim_exploration/.gpu.lock
DUCKDB=/home/sai/cs254_project/sirius/sirius-duckdb/build/release/duckdb
NSYS=/home/sai/nsight-systems-2025.5/opt/nvidia/nsight-systems/2025.5.2/target-linux-x64/nsys
ARGS=(profile -t cuda -s none --cpuctxsw=none --backtrace=none -f true --export sqlite)
PY="/home/sai/cs254_project/tpch_q1_analysis/venv/bin/python -I"; PY2="/home/sai/aimdb/.venv/bin/python -I"
QS=("$@"); [ ${#QS[@]} -eq 0 ] && QS=($(ls $J/download/jobq/[0-9]*.sql | xargs -n1 basename | sed 's/.sql//' | sort -V))
Y=$S/sirius.yaml
for q in "${QS[@]}"; do
  [ "$q" = 7c ] && Y=$J/scripts/sirius_095.yaml || Y=$S/sirius.yaml
  export SIRIUS_YAML=$Y
  R=$J/results/sirius_rem; O=$R/$q; mkdir -p $O/traces; rm -rf $O/traces/sirius_log_*
  timeout 900 flock $LOCK $S/run_sirius.sh $R/sql/$q.sql $O/traces/sirius_log_timing > $O/traces/timing_run.txt 2>&1; rc=$?
  if [ $rc -ne 0 ] || grep -qiE "^(Error|Invalid Error|.*Exception)" $O/traces/timing_run.txt; then
    echo "$q REM_FAIL rc=$rc $(grep -iE 'error|exception' $O/traces/timing_run.txt | head -1 | cut -c1-200)"; continue; fi
  $DUCKDB -no-agent -bail < $R/sql/${q}_cpu.sql > $O/traces/duckdb_cpu_run.txt 2>&1
  $PY $S/parse_timing.py $O/traces/timing_run.txt $O/traces/duckdb_cpu_run.txt $O/traces/sirius_log_timing 3 $O > $O/parse.log 2>&1; prc=$?
  cmp -s $O/result.csv $J/results/sirius/$q/result.csv && same=same_as_alone || same=DIFFERS_FROM_ALONE
  timeout 900 flock $LOCK $S/run_sirius.sh $R/sql/$q.sql $O/traces/sirius_log_nsys $NSYS "${ARGS[@]}" -o $O/traces/nsys > $O/traces/nsys_run.txt 2>&1
  $PY2 /home/sai/cs254_project/tpch/sirius/gpu_span.py $O/traces/nsys.sqlite $O/traces/sirius_log_nsys 15 3 $O/gpu_span.json > /dev/null 2>&1
  rm -f $O/traces/nsys.sqlite $O/traces/nsys.nsys-rep
  A=$J/results/sirius/$q; mkdir -p $A/traces; rm -rf $A/traces/sirius_log_nsys
  timeout 900 flock $LOCK $S/run_sirius.sh $J/results/sirius/sql/$q.sql $A/traces/sirius_log_nsys $NSYS "${ARGS[@]}" -o $A/traces/nsys > $A/traces/nsys_run.txt 2>&1
  $PY2 /home/sai/cs254_project/tpch/sirius/gpu_span.py $A/traces/nsys.sqlite $A/traces/sirius_log_nsys 15 3 $A/gpu_span.json > /dev/null 2>&1
  rm -f $A/traces/nsys.sqlite $A/traces/nsys.nsys-rep
  echo "$q parse_rc=$prc $same rem=$(grep -m1 median $O/timing_summary.txt | xargs) rem_exec=$(python3 -c "import json;print(json.load(open('$O/gpu_span.json')).get('exec_median_ms'))" 2>&1 | tail -1) alone_exec=$(python3 -c "import json;print(json.load(open('$A/gpu_span.json')).get('exec_median_ms'))" 2>&1 | tail -1)"
done
echo ALL_DONE
