#!/usr/bin/env bash
# Build pimdep against sim/ramulator21/libramulator.so inside the Vortex container (as join/pim_stream/build.sh)
set -euo pipefail
R=/home/sai/cs254_project/sim/ramulator21
cd "$(dirname "$0")"
VX_WORKDIR=$PWD /home/sai/cs254_project/sim/scripts/vx.sh "g++ -O2 -std=c++20 -I$R/src -I$R/ext/yaml-cpp/include \
  -I$R/ext/fmt/include pimdep.cpp -o pimdep -L$R -lramulator -Wl,-rpath,$R"
