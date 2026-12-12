#!/usr/bin/env bash
# Build and run Crystal SF10 on the exact same ssb/data/sf10/*.tbl files as an external
# fused-GPU reference (reported separately from our generic operator chains).
set -euo pipefail
ROOT=/home/sai/cs254_project
CR=$ROOT/ssb/crystal
OUT=$ROOT/ssb/pim/results/crystal_sf10
COL=$ROOT/ssb/pim/cache/crystal_s10_columnar
TMP=$ROOT/ssb/pim/cache/crystal_s10_tbl
BUILD=$ROOT/ssb/pim/cache/crystal_s10_build
mkdir -p "$OUT" "$COL" "$TMP" "$BUILD/inc"

# 1. Convert .tbl -> Crystal columnar format (once)
if [ ! -f "$COL/LINEORDER0" ]; then
  for t in lineorder date customer supplier part; do
    ln -sf "$ROOT/ssb/data/sf10/$t.tbl" "$TMP/$t.tbl"
  done
  (cd "$CR/test/ssb/loader" && /home/sai/aimdb/.venv/bin/python convert.py "$TMP/" && \
   ./loader --lineorder "$TMP/lineorder.tbl" --ddate "$TMP/date.tbl" \
            --customer "$TMP/customer.tbl.p" --supplier "$TMP/supplier.tbl.p" \
            --part "$TMP/part.tbl.p" --datadir "$COL/")
fi

# 2. Copy src/ssb/*.cu + overridden ssb_utils.h into $BUILD/src (keeps ssb/crystal untouched)
mkdir -p "$BUILD/src"
cp "$CR/src/ssb/gpu_utils.h" "$CR/src/ssb"/q*.cu "$BUILD/src/"
sed -e "s|#define SF 1|#define SF 10|" \
    -e "s|#define DATA_DIR BASE_PATH \"s10_columnar/\"|#define DATA_DIR \"$COL/\"|" \
    -e "s|#define LO_LEN 59986214|#define LO_LEN 59986217|" \
    -e "s|#define D_LEN 2556|#define D_LEN 2557|" \
    "$CR/src/ssb/ssb_utils.h" > "$BUILD/src/ssb_utils.h"

# 3. Compile all 13 Crystal SF10 queries for RTX 5070 (sm_120)
P=$ROOT/sirius/.pixi/envs/default
NVCC="$P/bin/nvcc"
CCBIN="$P/bin/x86_64-conda-linux-gnu-g++"
export PATH="$P/bin:$PATH"

for q in 11 12 13 21 22 23 31 32 33 34 41 42 43; do
  "$NVCC" -ccbin "$CCBIN" -O3 -std=c++14 -arch=sm_120 -DSM520 -Xptxas="-dlcm=cg" \
    -w -I"$BUILD/src" -I"$CR/cub" -I"$CR/cub/test" -I"$CR" \
    "$BUILD/src/q$q.cu" -lcurand -o "$BUILD/q$q"
  flock "$ROOT/pim_exploration/.gpu.lock" "$BUILD/q$q" > "$OUT/q$q.log"
done

# 4. Parse timings + cross-check answers against ref_duckdb_sf10.json
/home/sai/aimdb/.venv/bin/python - <<'PY'
import csv, json, os, re, statistics
OUT = "/home/sai/cs254_project/ssb/pim/results/crystal_sf10"
REF = json.load(open("/home/sai/cs254_project/ssb/pim/results/ref_duckdb_sf10.json"))
rows = []
for q in (11, 12, 13, 21, 22, 23, 31, 32, 33, 34, 41, 42, 43):
    txt = open(f"{OUT}/q{q}.log").read()
    assert "LO_LEN 59986217" in txt, f"Q{q} did not run SF10!"
    ts = [float(m.group(1)) for m in re.finditer(r'"time_query":\s*([0-9.]+)', txt)]
    tot = [float(m.group(1)) for m in re.finditer(r'Time Taken Total:\s*([0-9.]+)', txt)]
    vals = []
    for line in txt.splitlines():
        line = line.strip()
        m = re.match(r"Revenue:\s*(-?\d+)", line)
        if m:
            vals = [int(m.group(1))]
            break
        if line.startswith("Res Count") or line.startswith("Time Taken"):
            break
        if re.fullmatch(r"-?\d+( -?\d+)+", line):
            vals.append(int(line.split()[-1]))
    want = sorted(int(r[-1]) for r in REF[str(q)]["rows"] if r[-1] is not None)
    got = sorted(vals)
    match = (got == want)
    med = statistics.median(ts[1:]) if len(ts) > 1 else ts[0]
    med_tot = statistics.median(tot[1:]) if len(tot) > 1 else tot[0]
    rows.append(dict(query=f"Q{q}", trials=len(ts), first_ms=round(ts[0], 4),
                     median_ms=round(med, 4), total_median_ms=round(med_tot, 4),
                     min_ms=round(min(ts), 4), duckdb_match=match))
    print(f"Crystal SF10 Q{q}: median={med:.4f} ms (total={med_tot:.4f} ms)  match={match} (rows {len(got)}/{len(want)})")
with open(f"{OUT}/crystal_sf10.csv", "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
    w.writeheader()
    w.writerows(rows)
PY
