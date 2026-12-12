#!/usr/bin/env bash
# Run Sirius on PIM remainder tables (pin, 15 iters, 3 warmup) + DuckDB CPU exactness + nsys exec span
# Usage: run_sirius_rem_tpch22.sh [q1 q2 ...]  (default: all *.sql in sirius_rem/sql)
set -uo pipefail

S=/home/sai/cs254_project/pim_exploration/sf10_all/scripts
F22=/home/sai/cs254_project/tpch/full22
LOCK=/home/sai/cs254_project/pim_exploration/.gpu.lock
DUCKDB=/home/sai/cs254_project/sirius/sirius-duckdb/build/release/duckdb
PY="/home/sai/aimdb/.venv/bin/python -I"
NSYS=/home/sai/nsight-systems-2025.5/opt/nvidia/nsight-systems/2025.5.2/target-linux-x64/nsys
R="$F22/sirius_rem"

if [ $# -eq 0 ]; then
  QS=$(for f in "$R"/sql/q[0-9]*.sql; do b=$(basename "$f" .sql); [[ "$b" != *_cpu ]] && echo "$b"; done | sort -V)
else
  QS="$*"
fi

for Q in $QS; do
  O="$R/$Q"
  mkdir -p "$O/traces"
  SQL="$R/sql/${Q}.sql"
  CSQL="$R/sql/${Q}_cpu.sql"

  if [ ! -f "$O/timing.json" ]; then
    rm -rf "$O/traces/sirius_log_timing"
    nvidia-smi --query-gpu=utilization.gpu,memory.used --format=csv,noheader > "$O/traces/nvidia_smi_before.txt"
    flock "$LOCK" "$S/run_sirius.sh" "$SQL" "$O/traces/sirius_log_timing" > "$O/traces/timing_run.txt" 2>&1
    if grep -qiE "^(Error|Invalid Error|.*Exception)" "$O/traces/timing_run.txt"; then
      echo "ERROR Sirius rem timing $Q"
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
      $PY "$F22/scripts/gpu_span_tpch.py" "$O/traces/nsys.sqlite" "$O/traces/sirius_log_nsys" 15 3 "$O/gpu_span.json" > "$O/traces/span.log" 2>&1 \
        && rm -f "$O/traces/nsys.sqlite" "$O/traces/nsys.nsys-rep"
    fi
  fi

  $PY -c "
import json, os
o = '$O'
t = json.load(open(o + '/timing.json')) if os.path.exists(o + '/timing.json') else {}
g = json.load(open(o + '/gpu_span.json')) if os.path.exists(o + '/gpu_span.json') else {}
print(f'$Q rem: wall={t.get(\"median_ms\")} ms  exec={g.get(\"exec_median_ms\", -1):.3f} ms  ok={t.get(\"gpu_equals_cpu\")}  ops={g.get(\"ops_per_iteration\")}')
"
done
