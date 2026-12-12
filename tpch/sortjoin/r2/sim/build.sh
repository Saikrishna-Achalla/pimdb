#!/usr/bin/env bash
# Build pimdep_es (pimdep + PREA / ACTAB lines) against sim/ramulator21/libramulator.so inside the Vortex container,
# as tpch/sortjoin/sim/build.sh and tpch/levels/build.sh do.
set -euo pipefail
R=/home/sai/cs254_project/sim/ramulator21
cd "$(dirname "$0")"
VX_WORKDIR=$PWD /home/sai/cs254_project/sim/scripts/vx.sh "g++ -O2 -std=c++20 -I$R/src -I$R/ext/yaml-cpp/include \
  -I$R/ext/fmt/include pimdep_es.cpp -o pimdep_es -L$R -lramulator -Wl,-rpath,$R"
