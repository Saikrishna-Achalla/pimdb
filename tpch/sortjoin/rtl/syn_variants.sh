#!/bin/bash
# Yosys + ABC (Nangate45 typical) synthesis of the PU variants of the sorted-key join, same flow as rtl/syn/syn.sh
# (flattened; gate-equivalents = area / 0.798 um^2): set-select build (rtl/src), + direct-V-load flag (src_dv),
# 8-lane set-select (src_l8), the core without set-select, and the decoders. Writes syn/summary.txt.
export PATH=~/tools/oss-cad-suite/bin:$PATH
cd "$(dirname "$0")"
set -e
LIB=~/tools/pdk/nangate45/NangateOpenCellLibrary_typical.lib
R=../../../rtl/src
COMMON="$R/pu_pkg.sv $R/pu_cmp_seg.sv $R/pu_cfg.sv $R/pu_filter.sv $R/pu_slot.sv"
ABC="abc -liberty $LIB -constr ../../../rtl/syn/abc.constr -D 2284"
mkdir -p syn
one() {  # tag files setsel xreg
  yosys -m slang -q -l syn/$1.log -p "read_liberty -lib $LIB; read_slang $2 --top pu -G HAS_JOIN=1 -G HAS_SETSEL=$3 -G HAS_XREG=$4;
    synth -top pu -flatten; check -assert; dfflibmap -liberty $LIB; $ABC; opt_clean; check -assert;
    tee -o syn/$1.stat stat -liberty $LIB"
}
for xr in 1 0; do
  one setsel_x$xr "$COMMON $R/pu_join.sv $R/pu.sv" 1 $xr &
  one dv_x$xr "$COMMON src_dv/pu_join.sv src_dv/pu.sv" 1 $xr &
  one lanes8_x$xr "$COMMON src_l8/pu_join.sv src_l8/pu.sv" 1 $xr &
  one core_x$xr "$COMMON $R/pu_join.sv $R/pu.sv" 0 $xr &
done
for d in base dv; do
  src=$R/pu_decoder.sv; [ $d = dv ] && src=src_dv/pu_decoder.sv
  yosys -m slang -q -l syn/dec_$d.log -p "read_liberty -lib $LIB; read_slang $R/pu_pkg.sv $src --top pu_decoder;
    synth -top pu_decoder -flatten; check -assert; dfflibmap -liberty $LIB; $ABC; opt_clean; check -assert;
    tee -o syn/dec_$d.stat stat -liberty $LIB" &
done
wait
for f in syn/*.stat; do
  t=$(basename $f .stat)
  a=$(grep "Chip area" $f | awk '{print $NF}')
  ff=$(awk '/DFF_X1/{print $1}' $f); ff=${ff:-0}
  printf "%-12s %10.1f um2 %9.0f gate-eq %5s flops\n" $t $a $(echo "$a/0.798" | bc -l) $ff
done | tee syn/summary.txt
