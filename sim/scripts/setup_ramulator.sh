#!/usr/bin/env bash
# Build the GDDR7 PIM version of Ramulator 2 used for all bank timings in the paper.
# Clones CMU-SAFARI/ramulator2 at commit 7bead6c into sim/ramulator21, applies
# sim/patches/ramulator21/0001-gddr7-pim.patch and 0002-pmem.patch, and builds libramulator.so.
# The paper build used GCC 11.4 (Ubuntu 22.04); any GCC 11 or newer with C++20 should work. CMake fetches yaml-cpp and fmt.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
R="$ROOT/sim/ramulator21"
if [ ! -d "$R/.git" ]; then
  git clone https://github.com/CMU-SAFARI/ramulator2.git "$R"
  git -C "$R" checkout 7bead6c
  git -C "$R" apply "$ROOT/sim/patches/ramulator21/0001-gddr7-pim.patch"
  git -C "$R" apply "$ROOT/sim/patches/ramulator21/0002-pmem.patch"
fi
cmake -S "$R" -B "$R/build" -DCMAKE_BUILD_TYPE=Release -DRAMULATOR_PYTHON_BINDINGS=OFF
cmake --build "$R/build" -j"$(nproc)"
ls -l "$R/libramulator.so"
