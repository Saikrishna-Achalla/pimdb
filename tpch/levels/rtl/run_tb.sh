#!/bin/bash
# Early row switch, circuit-level check: vectors (gen_early.py, real SF10 data), then tb_early.sv on the unchanged
# rtl/src PU + decoder, with Icarus (X on every array-side input while the row is closed) and Verilator (random
# values instead of X). The "bad" vectors are a negative control and must FAIL. Exits non-zero otherwise.
export PATH=~/tools/oss-cad-suite/bin:$PATH
cd "$(dirname "$0")"
R=../../../rtl/src
S="$R/pu_pkg.sv $R/pu_cmp_seg.sv $R/pu_cfg.sv $R/pu_filter.sv $R/pu_slot.sv $R/pu_join.sv $R/pu.sv $R/pu_decoder.sv"
B=build; rm -rf $B; mkdir -p $B; LOG=$B/results.txt; : > $LOG
for q in 6 19; do for o in ok bad; do python3 gen_early.py $q 8 14 2 8 $o || exit 1; done; done
python3 gen_early.py 1 8 14 2 8 ok || exit 1
ok=0; want=0
run() {  # tag join setsel xreg vec expect(ok|bad)
  local tag=$1_j$2s$3x$4_$5 D=""
  [ "$2" = 0 ] && D="-DNO_JOIN_STATE"
  iverilog -g2012 $D -o $B/$tag.vvp -s tb_early -P tb_early.HAS_JOIN=$2 -P tb_early.HAS_SETSEL=$3 \
    -P tb_early.HAS_XREG=$4 $S tb_early.sv 2> $B/$tag.ierr || { head -5 $B/$tag.ierr; }
  verilator --binary $D -Wno-fatal -Wno-lint -Wno-style --top-module tb_early -GHAS_JOIN=$2 -GHAS_SETSEL=$3 \
    -GHAS_XREG=$4 --Mdir $B/v_$tag -o vtb $S tb_early.sv > $B/$tag.vlog 2>&1 || grep -E "%Error" $B/$tag.vlog | head -5
  for sim in icarus verilator; do
    if [ $sim = icarus ]; then out=$(vvp -n $B/$tag.vvp +VEC=vec/$5 | grep RESULT); else out=$($B/v_$tag/vtb +VEC=vec/$5 | grep RESULT); fi
    echo "[$sim $tag] $out" | tee -a $LOG
    want=$((want + 1))
    case $5 in *_ok) [[ "$out" == *" 0 errors" ]] && ok=$((ok + 1));; *_bad) [[ -n "$out" && "$out" != *" 0 errors" ]] && ok=$((ok + 1));; esac
  done
  rm -rf $B/v_$tag $B/$tag.vvp                  # the Verilator objects are about 200 MB per configuration
}
run filter 0 0 1 q6_ok; run filter 0 0 0 q6_ok; run filter 0 0 1 q19_ok; run filter 0 0 0 q19_ok
run filter 0 0 1 q1_ok; run all 1 1 1 q6_ok; run all 1 1 1 q19_ok
run filter 0 0 1 q6_bad; run filter 0 0 1 q19_bad
echo "== $ok of $want runs as expected (ok vectors: 0 errors; bad vectors: errors)"
cp $LOG ../results/rtl_tb_results.txt
[ "$ok" = "$want" ]
