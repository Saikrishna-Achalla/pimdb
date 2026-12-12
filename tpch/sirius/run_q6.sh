#!/usr/bin/env bash
# Sirius Q6 runs for configurations 1 (Sirius alone) and 2 (Sirius + PIM: remainder in Sirius), reusing
# pim_exploration/sf10_all/scripts/{run_sirius.sh,parse_timing.py} unchanged (same sirius.yaml as the SF10 runs).
# Output: tpch/results/sirius/q6_<case>/{timing.json,timing_summary.txt,...}. GPU runs under the shared lock.
set -euo pipefail
H="$(cd "$(dirname "$0")" && pwd)"
S=/home/sai/cs254_project/pim_exploration/sf10_all/scripts
LOCK=/home/sai/cs254_project/pim_exploration/.gpu.lock
DUCKDB=/home/sai/cs254_project/sirius/sirius-duckdb/build/release/duckdb
PY="/home/sai/cs254_project/tpch_q1_analysis/venv/bin/python -I"
R="$H/../results/sirius"; mkdir -p "$R/sql"
/home/sai/aimdb/.venv/bin/python -I "$H/make_q6_sql.py" "$R/sql" 10 15
for c in alone pimrem; do
  O="$R/q6_$c"; mkdir -p "$O/traces"; rm -rf "$O/traces/sirius_log_timing"
  flock "$LOCK" "$S/run_sirius.sh" "$R/sql/q6_$c.sql" "$O/traces/sirius_log_timing" > "$O/traces/timing_run.txt" 2>&1
  if grep -qiE "^(Error|Invalid Error|.*Exception)" "$O/traces/timing_run.txt"; then echo "Sirius error in $c"; tail "$O/traces/timing_run.txt"; exit 1; fi
  "$DUCKDB" -no-agent -bail < "$R/sql/q6_${c}_cpu.sql" > "$O/traces/duckdb_cpu_run.txt" 2>&1
  $PY "$S/parse_timing.py" "$O/traces/timing_run.txt" "$O/traces/duckdb_cpu_run.txt" "$O/traces/sirius_log_timing" 3 "$O"
  echo "== $c"; cat "$O/timing_summary.txt"
done
