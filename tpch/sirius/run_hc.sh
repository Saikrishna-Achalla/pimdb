#!/usr/bin/env bash
# HILL-CLIMB copy of run_query.sh: same runs, output under $HC_OUT/q<Q>_<case> (SQL still from results/sirius/sql).
# Sirius runs for one query: wall timing (run_sirius.sh + parse_timing.py, unchanged from sf10_all/scripts) and the
# nsys execution window (gpu_span.py, same script, no idle sleeps), for every case whose q<Q>_<case>.sql exists in results/sirius/sql.
#   run_query.sh <q> <case>...      e.g. run_query.sh 14 alone alone_norm pimrem
set -euo pipefail
H="$(cd "$(dirname "$0")" && pwd)"; Q=$1; shift
S=/home/sai/cs254_project/pim_exploration/sf10_all/scripts
LOCK=/home/sai/cs254_project/pim_exploration/.gpu.lock
DUCKDB=/home/sai/cs254_project/sirius/sirius-duckdb/build/release/duckdb
NSYS=/home/sai/nsight-systems-2025.5/opt/nvidia/nsight-systems/2025.5.2/target-linux-x64/nsys
ARGS=(profile -t cuda -s none --cpuctxsw=none --backtrace=none -f true --export sqlite)
PY="/home/sai/cs254_project/tpch_q1_analysis/venv/bin/python -I"
R="$H/../results/sirius"; OUTR="${HC_OUT:?set HC_OUT}"
for c in "$@"; do
  O="$OUTR/q${Q}_$c"; mkdir -p "$O/traces"; rm -rf "$O/traces/sirius_log_timing" "$O/traces/sirius_log_nsys"
  flock "$LOCK" "$S/run_sirius.sh" "$R/sql/q${Q}_$c.sql" "$O/traces/sirius_log_timing" > "$O/traces/timing_run.txt" 2>&1
  if grep -qiE "^(Error|Invalid Error|.*Exception)" "$O/traces/timing_run.txt"; then echo "Sirius error in $c"; tail "$O/traces/timing_run.txt"; exit 1; fi
  "$DUCKDB" -no-agent -bail < "$R/sql/q${Q}_${c}_cpu.sql" > "$O/traces/duckdb_cpu_run.txt" 2>&1
  $PY "$S/parse_timing.py" "$O/traces/timing_run.txt" "$O/traces/duckdb_cpu_run.txt" "$O/traces/sirius_log_timing" 3 "$O" || true
  # execution window: nsys on the same script as the wall timing (no idle sleeps), windows from the Sirius log
  flock "$LOCK" "$S/run_sirius.sh" "$R/sql/q${Q}_$c.sql" "$O/traces/sirius_log_nsys" "$NSYS" "${ARGS[@]}" \
    -o "$O/traces/q${Q}_nsys" > "$O/traces/nsys_run.txt" 2> "$O/traces/nsys_run.err"
  /home/sai/aimdb/.venv/bin/python -I "$H/gpu_span.py" "$O/traces/q${Q}_nsys.sqlite" "$O/traces/sirius_log_nsys" 15 3 \
    "$O/gpu_span.json"
  echo "== q$Q $c"; head -4 "$O/timing_summary.txt"; tail -1 "$O/timing_summary.txt"
done
