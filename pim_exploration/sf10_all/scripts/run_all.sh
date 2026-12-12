#!/usr/bin/env bash
# Run the 14 TPC-H queries not covered by sf10_scaling at SF10 (sf10_main config), stages sql timing pcie selftest.
# Sequential; every GPU process takes the shared GPU lock inside profile_query.sh. A failing query is recorded and skipped.
P="$(cd "$(dirname "$0")" && pwd)"; E=$(dirname "$P")
QS=${QS:-"2 4 5 7 8 11 12 14 15 17 19 20 21 22"}
for n in $QS; do
  mkdir -p $E/q$n
  SF=10 "$P/profile_query.sh" $n sql timing pcie selftest > $E/q$n/pipeline_run.log 2>&1; echo "q$n sf10 main exit $? $(date +%T)"
done
