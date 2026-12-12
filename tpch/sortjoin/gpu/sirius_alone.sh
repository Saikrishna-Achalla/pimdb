#!/usr/bin/env bash
# Sirius alone (unmodified, original dbgen parquet tables, columns pinned on the GPU), TPC-H SF10, with planning:
# DuckDB .timer wall time per iteration, 15 iterations, first 3 warm-up, median of 12 (as tpch/HILLCLIMB.md's
# with-planning basis and pim_exploration/sf10_all). Result checked against DuckDB on the CPU (parse_timing.py).
#   sirius_alone.sh 2 3 4 5 7 8 10 17 19 20 21
# Output: tpch/sortjoin/results/sirius/q<N>/timing_summary.txt, timing.json; SQL in .../sirius/sql/.
set -euo pipefail
S=/home/sai/cs254_project/pim_exploration/sf10_all/scripts
LOCK=/home/sai/cs254_project/pim_exploration/.gpu.lock
DUCKDB=/home/sai/cs254_project/sirius/sirius-duckdb/build/release/duckdb
PY="/home/sai/cs254_project/tpch_q1_analysis/venv/bin/python -I"
R=/home/sai/cs254_project/tpch/sortjoin/results/sirius
mkdir -p "$R/sql"
for Q in "$@"; do
  O="$R/q$Q"; mkdir -p "$O/traces"; rm -rf "$O/traces/sirius_log_timing"
  python3 -I "$S/gen_sql.py" "$Q" 15 pin > "$R/sql/q${Q}.sql"
  python3 -I "$S/gen_sql.py" "$Q" 15 cpu > "$R/sql/q${Q}_cpu.sql"
  nvidia-smi --query-gpu=utilization.gpu,memory.used --format=csv,noheader > "$O/traces/nvidia_smi_before.txt"
  flock "$LOCK" "$S/run_sirius.sh" "$R/sql/q${Q}.sql" "$O/traces/sirius_log_timing" > "$O/traces/timing_run.txt" 2>&1
  if grep -qiE "^(Error|Invalid Error|.*Exception)" "$O/traces/timing_run.txt"; then echo "Sirius error in q$Q"; tail "$O/traces/timing_run.txt"; continue; fi
  "$DUCKDB" -no-agent -bail < "$R/sql/q${Q}_cpu.sql" > "$O/traces/duckdb_cpu_run.txt" 2>&1
  $PY "$S/parse_timing.py" "$O/traces/timing_run.txt" "$O/traces/duckdb_cpu_run.txt" "$O/traces/sirius_log_timing" 3 "$O" || true
  echo "== q$Q"; head -4 "$O/timing_summary.txt"; tail -1 "$O/timing_summary.txt"
done
