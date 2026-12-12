#!/usr/bin/env bash
# Run Sirius Alone (pin, 15 iters, 3 warmup) + DuckDB CPU exactness + nsys exec span (no idle sleeps)
# for TPC-H SF10 queries. Usage: run_sirius_alone_all22.sh [Q1 Q2 ... (default 1..22)]
set -uo pipefail

S=/home/sai/cs254_project/pim_exploration/sf10_all/scripts
J=/home/sai/cs254_project/job/scripts
LOCK=/home/sai/cs254_project/pim_exploration/.gpu.lock
DUCKDB=/home/sai/cs254_project/sirius/sirius-duckdb/build/release/duckdb
PY="/home/sai/aimdb/.venv/bin/python -I"
NSYS=/home/sai/nsight-systems-2025.5/opt/nvidia/nsight-systems/2025.5.2/target-linux-x64/nsys
R=/home/sai/cs254_project/tpch/full22/sirius_alone

mkdir -p "$R/sql"

if [ $# -eq 0 ]; then
  QS=$(seq 1 22)
else
  QS="$*"
fi

for Q in $QS; do
  O="$R/q$Q"
  mkdir -p "$O/traces"
  SQL="$R/sql/q${Q}.sql"
  CSQL="$R/sql/q${Q}_cpu.sql"

  if [ ! -f "$O/timing.json" ]; then
    rm -rf "$O/traces/sirius_log_timing"
    python3 -I "$S/gen_sql.py" "$Q" 15 pin > "$SQL"
    python3 -I "$S/gen_sql.py" "$Q" 15 cpu > "$CSQL"
    nvidia-smi --query-gpu=utilization.gpu,memory.used --format=csv,noheader > "$O/traces/nvidia_smi_before.txt"
    flock "$LOCK" "$S/run_sirius.sh" "$SQL" "$O/traces/sirius_log_timing" > "$O/traces/timing_run.txt" 2>&1
    if grep -qiE "^(Error|Invalid Error|.*Exception)" "$O/traces/timing_run.txt"; then
      echo "ERROR Sirius timing q$Q"
      tail -5 "$O/traces/timing_run.txt"
      continue
    fi
    "$DUCKDB" -no-agent -bail < "$CSQL" > "$O/traces/duckdb_cpu_run.txt" 2>&1
    $PY "$S/parse_timing.py" "$O/traces/timing_run.txt" "$O/traces/duckdb_cpu_run.txt" "$O/traces/sirius_log_timing" 3 "$O" > "$O/traces/parse.log" 2>&1 || true
  fi

  if [ ! -f "$O/gpu_span.json" ]; then
    rm -rf "$O/traces/sirius_log_nsys" "$O/traces/nsys.sqlite" "$O/traces/nsys.nsys-rep"
    flock "$LOCK" "$S/run_sirius.sh" "$SQL" "$O/traces/sirius_log_nsys" \
      "$NSYS" profile -t cuda -s none --cpuctxsw=none --backtrace=none -f true --export sqlite -o "$O/traces/nsys" \
      > "$O/traces/nsys_run.txt" 2>&1
    if [ -f "$O/traces/nsys.sqlite" ]; then
      $PY "$J/gpu_span_job.py" "$O/traces/nsys.sqlite" "$O/traces/sirius_log_nsys" 15 3 "$O/gpu_span.json" > "$O/traces/span.log" 2>&1 \
        && rm -f "$O/traces/nsys.sqlite" "$O/traces/nsys.nsys-rep"
    fi
  fi

  $PY -c "
import json, os
o = '$O'
t = json.load(open(o + '/timing.json')) if os.path.exists(o + '/timing.json') else {}
g = json.load(open(o + '/gpu_span.json')) if os.path.exists(o + '/gpu_span.json') else {}
print(f'q$Q: wall={t.get(\"median_ms\")} ms  exec={g.get(\"exec_median_ms\", -1):.3f} ms  ok={t.get(\"gpu_equals_cpu\")}  ops={g.get(\"ops_per_iteration\")}')
"
done
