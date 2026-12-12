#!/usr/bin/env bash
# Sirius (GPU, fallback off) + DuckDB-CPU for every JOB query; 3 warm-up + 12 timed iterations; parse_timing.py output
# per query in results/sirius/<q>/. Usage: run_sirius_all.sh [queries...] (default: all 113)
set -uo pipefail
J=/home/sai/cs254_project/job; S=/home/sai/cs254_project/pim_exploration/sf10_all/scripts
LOCK=/home/sai/cs254_project/pim_exploration/.gpu.lock
DUCKDB=/home/sai/cs254_project/sirius/sirius-duckdb/build/release/duckdb
PY="/home/sai/cs254_project/tpch_q1_analysis/venv/bin/python -I"
R=$J/results/sirius; mkdir -p $R/sql
QS=("$@"); [ ${#QS[@]} -eq 0 ] && QS=($(ls $J/download/jobq/[0-9]*.sql | xargs -n1 basename | sed 's/.sql//' | sort -V))
for q in "${QS[@]}"; do
  O=$R/$q; mkdir -p $O/traces; rm -rf $O/traces/sirius_log_timing
  python3 -I $J/scripts/gen_sql.py $q 15 pin > $R/sql/$q.sql
  python3 -I $J/scripts/gen_sql.py $q 15 cpu > $R/sql/${q}_cpu.sql
  timeout 900 flock $LOCK $S/run_sirius.sh $R/sql/$q.sql $O/traces/sirius_log_timing > $O/traces/timing_run.txt 2>&1
  rc=$?
  if [ $rc -ne 0 ] || grep -qiE "^(Error|Invalid Error|.*Exception)" $O/traces/timing_run.txt; then
    echo "$q SIRIUS_FAIL rc=$rc $(grep -iE 'error|exception' $O/traces/timing_run.txt | head -1 | cut -c1-200)"; continue; fi
  $DUCKDB -no-agent -bail < $R/sql/${q}_cpu.sql > $O/traces/duckdb_cpu_run.txt 2>&1
  $PY $S/parse_timing.py $O/traces/timing_run.txt $O/traces/duckdb_cpu_run.txt $O/traces/sirius_log_timing 3 $O > $O/parse.log 2>&1
  echo "$q parse_rc=$? $(grep -m1 -i median $O/timing_summary.txt 2>/dev/null)"
done
echo ALL_DONE
