#!/bin/bash
# RTL replay of the sorted-key join: tb_sjchan (pu_decoder + 16 PUs, HAS_JOIN = HAS_SETSEL = HAS_XREG = 1) on vector
# sets made by gen_replay.py.   run_replay.sh <sim: verilator|icarus> <dv: 0|1> <vec dir> ...
# dv = 1 compiles the direct-V-load variant (src_dv/: pu, pu_join, pu_decoder with gb_v); rtl/src is used unchanged
# otherwise. Prints one RESULT line per vector set; exits non-zero unless all have 0 errors.
export PATH=~/tools/oss-cad-suite/bin:$PATH
cd "$(dirname "$0")"
SIM=$1; DV=$2; shift 2
R=../../../rtl/src
if [ "$DV" = 1 ]; then
  S="$R/pu_pkg.sv $R/pu_cmp_seg.sv $R/pu_cfg.sv $R/pu_filter.sv $R/pu_slot.sv src_dv/pu_join.sv src_dv/pu.sv src_dv/pu_decoder.sv"
  D="-DDV"
else
  S="$R/pu_pkg.sv $R/pu_cmp_seg.sv $R/pu_cfg.sv $R/pu_filter.sv $R/pu_slot.sv $R/pu_join.sv $R/pu.sv $R/pu_decoder.sv"
  D=""
fi
B=build/${SIM}_dv$DV; mkdir -p $B
if [ "$SIM" = verilator ]; then
  [ -x $B/vtb ] || verilator --binary $D -O3 -Wno-fatal -Wno-lint -Wno-style --top-module tb_sjchan --Mdir $B -o vtb \
      $S tb_sjchan.sv > $B/build.log 2>&1 || { grep -E "%Error" $B/build.log | head; exit 1; }
  RUN="$B/vtb"
else
  iverilog -g2012 $D -o $B/tb.vvp -s tb_sjchan $S tb_sjchan.sv 2> $B/build.err || { head $B/build.err; exit 1; }
  RUN="vvp -n $B/tb.vvp"
fi
ok=0; all=0
for v in "$@"; do
  all=$((all + 1))
  $RUN +VEC=$v | grep -E "RESULT|mismatch|transparent|FAIL" | tee -a $B/results.txt
  tail -1 $B/results.txt | grep -q "RESULT.* 0 errors" && ok=$((ok + 1))
done
echo "== $ok of $all vector sets passed ($SIM, dv=$DV)"
[ "$ok" = "$all" ]
