// TPC-H on the real RTX 5070: GPU-only baselines built from the general operators in ops.cuh, and the GPU part of
// the GPU + PIM version (notes/20, component C7). Phase 1: Q6.
//
// Q6 baseline, two plan orders (best is reported, as in join/DESIGN.md):
//   A (bitmask): cmp_mask(ship, SET), cmp_mask(disc, AND), cmp_mask(qty, AND), select_mask -> idx,
//                gather(price), gather(disc), mul_wide, reduce_sum                                 (8 ops)
//   B (select-then-gather): cmp_mask(ship) -> select -> idx1 (15 % of rows); gather disc, qty at idx1;
//                cmp_mask(disc1, SET), cmp_mask(qty1, AND) -> select -> idx2; gather idx1[idx2] -> idx;
//                gather(price), gather(disc), mul_wide, reduce_sum                                 (12 ops)
// PIM side, GPU part: reduce_sum over the 384 per-bank partial sums read out of the banks; hand-off gap.
// Columns are the coded G1 columns (tpch/encode.py): price int32 cents, ship int16 days since 1992-01-01,
// disc int8 x100, qty int8. Wall clock over the chain incl. launch gaps, L2 scrubbed before every repetition,
// median of reps (1 warm-up). Run under the GPU lock (pim_exploration/.gpu.lock).
//
// Q14 baseline (denormalized lineitem with p_type codes; two plan orders):
//   A (select-then-gather): cmp_mask(ship) -> select -> idx (1.25 %); gather price, disc, ptype; rsub_const(100 - disc);
//                mul_wide -> rev; reduce_sum (total); cmp_mask(ptype1, PROMO code range) -> select -> gather rev ->
//                reduce_sum (promo)                                                                      (12 ops)
//   B (bitmask): cmp_mask(ship) -> select -> gather price, disc -> rsub, mul_wide, reduce (total);
//                cmp_mask(ship, SET), cmp_mask(ptype full column, AND) -> select -> gather price, disc -> rsub,
//                mul_wide, reduce (promo)                                                                (15 ops)
// Q14 PIM side, GPU part: the landed stream (record-aligned int32 arrays ptype, price, disc; stream.py): rsub,
//   mul_wide, reduce (total); cmp_mask(ptype) -> select -> gather rev -> reduce (promo). 100 * promo / total on the host.
//
//   tpch_bench q6  <bin_dir> <sf> <expected_q6_e4> <ship_lo> <ship_hi> <disc_lo> <disc_hi> <qty_hi> [reps=15] [out=../results]
// Q15 baseline (one predicate, so one plan order): cmp_mask(ship) -> select -> gather suppkey, price, disc -> rsub,
//   mul_wide -> groupby_sum_dense(suppkey, 100 K + 1 groups) -> reduce_max -> select_eq_dev -> gather_rows of
//   s_name, s_address, s_phone (fixed-width) for the key(s) at the max                                     (13 ops)
// Q15 PIM side, GPU part: the same from rsub on the landed stream (suppkey, price, disc).
//
// Q12 baseline (denormalized lineitem with shipmode and orderpriority codes; two plan orders):
//   A (bitmask): cmp_mask(shipmode == MAIL, SET), (== SHIP, OR), cmp_mask(receipt range, AND) -> select -> gather ship,
//                commit, receipt, shipmode, prio -> cmp2_mask(commit < receipt, SET), cmp2_mask(ship < commit, AND) ->
//                select -> gather shipmode, prio -> key_pack(shipmode * 5 + prio) -> groupby_count_dense (35)  (16 ops)
//   B (receipt first): cmp_mask(receipt) -> select -> gather shipmode -> cmp_mask(== MAIL, SET), (== SHIP, OR) -> select
//                -> gather (compose indices) -> then A's tail from the five gathers                          (19 ops)
// Q12 PIM side, GPU part: the stream (shipmode, prio, ship, commit, receipt): the two cmp2_mask rechecks -> select ->
//   gather shipmode, prio -> key_pack -> groupby_count_dense. The host folds the 35 counts into high/low per shipmode.
//
//   tpch_bench q12 <bin_dir> <sf> <mail_hi> <mail_lo> <ship_hi> <ship_lo> <mode_a> <mode_b> <rcpt_lo> <rcpt_hi> [reps] [out]
// Q19 baseline (denormalized lineitem with brand / container / size codes; two plan orders):
//   A (superset first): cmp_mask(shipmode == AIR), (instruct == DIP), (qty 1..30), (size 1..15), (brand #12..#34), AND
//                -> select (0.33 %) -> gather brand, container, size, qty, price, disc -> exact OR of 3 AND groups
//                (per group: cmp brand ==, in_mask container, cmp qty, cmp size; mask_logic OR) -> select -> gather
//                price, disc -> rsub, mul_wide, reduce_sum
//   B (exact on full columns): the 3 groups over the full columns -> OR -> AND shipmode, instruct -> select -> gather
//                price, disc -> rsub, mul_wide, reduce_sum
// Q19 PIM side, GPU part: the exact OR of the 3 groups on the stream (brand, container, size, qty, price, disc) ->
//   select -> gather price, disc -> rsub, mul_wide, reduce_sum.
//
//   tpch_bench q19 <bin_dir> <sf> <revenue_e4> <groups.txt> <mode> <instruct> [reps] [out]
//     groups.txt: superset line "qlo qhi slo shi blo bhi", then per group "brand qlo qhi slo shi c1 c2 c3 c4"
// Q1 baseline (98.6 % of rows pass; two plan orders):
//   A (masked): cmp_mask(ship <= 1998-09-02) -> key_pack(rf * 2 + ls, int8) -> affine(100 - disc, int8) -> mul(price x
//                (100 - disc), int32) -> affine(100 + tax, int8) -> mul(dp x (100 + tax), int64) -> groupby_multi(key,
//                mask; qty, price, dp, charge, disc; count)                                                    (7 ops)
//   B (select-then-gather): cmp_mask -> select -> 6 gathers -> the same arithmetic -> groupby_multi (no mask) (14 ops)
// Q1 PIM side, GPU part: combine the 24 x 16 x 8 x 6 per-bank partial sums read out of the banks (groupby_sum_dense on
//   a static group/aggregate index, 48 groups). Averages are derived from the sums on the host.
//
//   tpch_bench q1 <bin_dir> <sf> <ship_hi> [reps] [out]      (expected sums: <bin_dir>/q1_expect.txt)
//   tpch_bench q15 <bin_dir> <sf> <max_e4> <key> <ship_lo> <ship_hi> [reps=15] [out=../results]
//   tpch_bench q14 <bin_dir> <sf> <promo_e4> <total_e4> <ship_lo> <ship_hi> <promo_lo> <promo_hi> [reps=15] [out=../results]
#include <cuda_runtime.h>

#include <algorithm>
#include <type_traits>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <string>
#include <vector>

#include "ops.cuh"

#define CK(x)                                                                                 \
  do {                                                                                        \
    cudaError_t e_ = (x);                                                                     \
    if (e_ != cudaSuccess) {                                                                  \
      std::fprintf(stderr, "%s:%d %s: %s\n", __FILE__, __LINE__, #x, cudaGetErrorString(e_)); \
      std::exit(1);                                                                           \
    }                                                                                         \
  } while (0)

static FILE* g_log = nullptr;
#define LOG(...)                                   \
  do {                                             \
    std::printf(__VA_ARGS__);                      \
    if (g_log) std::fprintf(g_log, __VA_ARGS__);   \
  } while (0)

__global__ void scrub_kernel(uint4* p, size_t n16, uint32_t salt) {
  for (size_t i = blockIdx.x * (size_t)blockDim.x + threadIdx.x; i < n16; i += (size_t)gridDim.x * blockDim.x)
    p[i] = make_uint4(salt, (uint32_t)i, salt ^ 0x5a5a5a5au, (uint32_t)(i >> 32));
}
__global__ void empty_kernel() {}

static float median(std::vector<float> v) {
  std::sort(v.begin(), v.end());
  return v[v.size() / 2];
}

struct Bench {
  Ops op;
  uint4* scrub = nullptr;
  size_t scrub16 = (256ull << 20) / 16;
  uint32_t salt = 1;
  void scrub_l2() {
    scrub_kernel<<<op.sms * 8, 256, 0, op.s>>>(scrub, scrub16, salt++);
    CK(cudaStreamSynchronize(op.s));
  }
  struct Timing {
    float total;
    std::vector<float> ops;
  };
  template <class F>
  Timing time_chain(int nops, int reps, F&& body) {
    std::vector<cudaEvent_t> ev(nops + 1);
    for (auto& e : ev) CK(cudaEventCreate(&e));
    std::vector<float> tot;
    std::vector<std::vector<float>> per(nops);
    for (int r = 0; r < reps + 1; ++r) {
      scrub_l2();
      body([&](int i) { CK(cudaEventRecord(ev[i], op.s)); });
      CK(cudaStreamSynchronize(op.s));
      CK(cudaGetLastError());
      if (r == 0) continue;
      float ms;
      CK(cudaEventElapsedTime(&ms, ev[0], ev[nops]));
      tot.push_back(ms);
      for (int i = 0; i < nops; ++i) {
        CK(cudaEventElapsedTime(&ms, ev[i], ev[i + 1]));
        per[i].push_back(ms);
      }
    }
    for (auto& e : ev) CK(cudaEventDestroy(e));
    Timing t{median(tot), {}};
    for (auto& p : per) t.ops.push_back(median(p));
    return t;
  }
};

template <typename T>
static T* load_col(const std::string& path, size_t n) {
  std::vector<T> h(n);
  FILE* f = std::fopen(path.c_str(), "rb");
  if (!f || std::fread(h.data(), sizeof(T), n, f) != n) { std::fprintf(stderr, "read %s\n", path.c_str()); std::exit(1); }
  std::fclose(f);
  T* d;
  CK(cudaMalloc(&d, n * sizeof(T) + 1024));
  CK(cudaMemcpy(d, h.data(), n * sizeof(T), cudaMemcpyHostToDevice));
  return d;
}

static float measure_gap(Ops& o) {
  cudaEvent_t e0, e1;
  CK(cudaEventCreate(&e0));
  CK(cudaEventCreate(&e1));
  std::vector<float> ta;
  for (int r = 0; r < 201; ++r) {
    empty_kernel<<<1, 32, 0, o.s>>>();
    CK(cudaEventRecord(e0, o.s));
    CK(cudaStreamSynchronize(o.s));
    empty_kernel<<<1, 32, 0, o.s>>>();
    CK(cudaEventRecord(e1, o.s));
    CK(cudaStreamSynchronize(o.s));
    float ms;
    CK(cudaEventElapsedTime(&ms, e0, e1));
    if (r) ta.push_back(ms);
  }
  return median(ta);
}

static size_t read_n(const std::string& path) {
  size_t n;
  FILE* f = std::fopen(path.c_str(), "r");
  if (!f || std::fscanf(f, "%zu", &n) != 1) { std::fprintf(stderr, "%s\n", path.c_str()); std::exit(1); }
  std::fclose(f);
  return n;
}

static int run_q6(int argc, char** argv) {
  if (argc < 9) { std::fprintf(stderr, "usage: see header\n"); return 1; }
  const std::string bin = argv[1];
  const int sf = std::atoi(argv[2]);
  const long long expect = std::atoll(argv[3]);
  const int16_t ship_lo = (int16_t)std::atoi(argv[4]), ship_hi = (int16_t)std::atoi(argv[5]);
  const int8_t disc_lo = (int8_t)std::atoi(argv[6]), disc_hi = (int8_t)std::atoi(argv[7]);
  const int8_t qty_hi = (int8_t)std::atoi(argv[8]);
  const int reps = argc > 9 ? std::atoi(argv[9]) : 15;
  const std::string out = argc > 10 ? argv[10] : "../results";
  g_log = std::fopen((out + "/gpu_q6_sf" + std::to_string(sf) + ".log").c_str(), "w");

  cudaDeviceProp prop;
  CK(cudaGetDeviceProperties(&prop, 0));
  Bench B;
  B.op.sms = prop.multiProcessorCount;
  CK(cudaMalloc(&B.scrub, B.scrub16 * 16));

  size_t n;
  {
    FILE* f = std::fopen((bin + "/n.txt").c_str(), "r");
    if (!f || std::fscanf(f, "%zu", &n) != 1) { std::fprintf(stderr, "n.txt\n"); return 1; }
    std::fclose(f);
  }
  LOG("device %s, %d SMs, L2 %d MB; Q6 SF%d, N = %zu, reps = %d (+1 warm-up), median\n", prop.name, B.op.sms,
      prop.l2CacheSize >> 20, sf, n, reps);
  int32_t* price = load_col<int32_t>(bin + "/price.bin", n);
  int16_t* ship = load_col<int16_t>(bin + "/ship.bin", n);
  int8_t* disc = load_col<int8_t>(bin + "/disc.bin", n);
  int8_t* qty = load_col<int8_t>(bin + "/qty.bin", n);

  const size_t nw = (n + 31) / 32 + 64;
  uint32_t *mask, *mask2, *idx, *idx1, *idx2, *cnt;
  int32_t* p1;
  int8_t *d1, *d2, *q1;
  int64_t* prod;
  unsigned long long* sum;
  CK(cudaMalloc(&mask, nw * 4));
  CK(cudaMalloc(&mask2, nw * 4));
  CK(cudaMalloc(&idx, n * 4));
  CK(cudaMalloc(&idx1, n * 4));
  CK(cudaMalloc(&idx2, n * 4));
  CK(cudaMalloc(&cnt, 64));
  CK(cudaMalloc(&p1, n * 4));
  CK(cudaMalloc(&d1, n + 1024));
  CK(cudaMalloc(&d2, n + 1024));
  CK(cudaMalloc(&q1, n + 1024));
  CK(cudaMalloc(&prod, n * 8));
  CK(cudaMalloc(&sum, 8));
  Ops& o = B.op;
  auto result = [&]() {
    unsigned long long h;
    CK(cudaMemcpy(&h, sum, 8, cudaMemcpyDeviceToHost));
    return (long long)h;
  };
  auto count = [&](int i) {
    uint32_t h;
    CK(cudaMemcpy(&h, cnt + i, 4, cudaMemcpyDeviceToHost));
    return h;
  };

  // ---------------- plan A
  auto tA = B.time_chain(8, reps, [&](auto mark) {
    mark(0); o.cmp_mask<int16_t>(ship, n, nullptr, ship_lo, ship_hi, SET, mask);
    mark(1); o.cmp_mask<int8_t>(disc, n, nullptr, disc_lo, disc_hi, AND, mask);
    mark(2); o.cmp_mask<int8_t>(qty, n, nullptr, (int8_t)-128, qty_hi, AND, mask);
    mark(3); o.select_mask(mask, n, nullptr, idx, cnt);
    mark(4); o.gather<int32_t>(price, idx, cnt, p1);
    mark(5); o.gather<int8_t>(disc, idx, cnt, d1);
    mark(6); o.mul_wide<int32_t, int8_t>(p1, d1, cnt, prod);
    mark(7); o.reduce_sum(prod, cnt, sum);
    mark(8);
  });
  const long long rA = result();
  const uint32_t nA = count(0);
  // ---------------- plan B
  auto tB = B.time_chain(12, reps, [&](auto mark) {
    mark(0); o.cmp_mask<int16_t>(ship, n, nullptr, ship_lo, ship_hi, SET, mask);
    mark(1); o.select_mask(mask, n, nullptr, idx1, cnt + 1);
    mark(2); o.gather<int8_t>(disc, idx1, cnt + 1, d2);
    mark(3); o.gather<int8_t>(qty, idx1, cnt + 1, q1);
    mark(4); o.cmp_mask<int8_t>(d2, n, cnt + 1, disc_lo, disc_hi, SET, mask2);
    mark(5); o.cmp_mask<int8_t>(q1, n, cnt + 1, (int8_t)-128, qty_hi, AND, mask2);
    mark(6); o.select_mask(mask2, n, cnt + 1, idx2, cnt + 2);
    mark(7); o.gather<uint32_t>(idx1, idx2, cnt + 2, idx);
    mark(8); o.gather<int32_t>(price, idx, cnt + 2, p1);
    mark(9); o.gather<int8_t>(disc, idx, cnt + 2, d1);
    mark(10); o.mul_wide<int32_t, int8_t>(p1, d1, cnt + 2, prod);
    mark(11); o.reduce_sum(prod, cnt + 2, sum);
    mark(12);
  });
  const long long rB = result();
  const uint32_t nB1 = count(1), nB = count(2);

  // ---------------- PIM side: combine the 384 per-bank partial sums (24 channels x 16 banks)
  const uint32_t NP = 384;
  int64_t* parts;
  CK(cudaMalloc(&parts, NP * 8));
  {
    std::vector<int64_t> h(NP, 0);
    FILE* f = std::fopen((bin + "/q6_partials.bin").c_str(), "rb");
    if (!f || std::fread(h.data(), 8, NP, f) != NP) { std::fprintf(stderr, "q6_partials.bin\n"); return 1; }
    std::fclose(f);
    CK(cudaMemcpy(parts, h.data(), NP * 8, cudaMemcpyHostToDevice));
    CK(cudaMemcpy(cnt + 3, &NP, 4, cudaMemcpyHostToDevice));
  }
  auto tP = B.time_chain(1, reps, [&](auto mark) {
    mark(0); o.reduce_sum(parts, cnt + 3, sum, 1);
    mark(1);
  });
  const long long rP = result();

  const float gap_ms = measure_gap(o);  // host round trip for one hand-off (as join/gpu/join_bench.cu)

  const bool okA = rA == expect, okB = rB == expect, okP = rP == expect;
  LOG("plan A  %.4f ms  rows %u  result %lld %s | ops:", tA.total, nA, rA, okA ? "OK" : "MISMATCH");
  for (float t : tA.ops) LOG(" %.4f", t);
  LOG("\nplan B  %.4f ms  rows %u (after shipdate %u)  result %lld %s | ops:", tB.total, nB, nB1, rB,
      okB ? "OK" : "MISMATCH");
  for (float t : tB.ops) LOG(" %.4f", t);
  LOG("\npim remainder (sum of %u partials) %.4f ms  result %lld %s\ngap %.4f ms\n", NP, tP.total, rP,
      okP ? "OK" : "MISMATCH", gap_ms);
  const float best = std::min(tA.total, tB.total);
  FILE* c = std::fopen((out + "/gpu_q6_sf" + std::to_string(sf) + ".csv").c_str(), "w");
  std::fprintf(c, "query,sf,n,base_A_ms,base_B_ms,base_ms,order,remainder_ms,gap_ms,match_base,match_pim\n");
  std::fprintf(c, "Q6,%d,%zu,%.4f,%.4f,%.4f,%s,%.4f,%.4f,%d,%d\n", sf, n, tA.total, tB.total, best,
               tA.total <= tB.total ? "A" : "B", tP.total, gap_ms, okA && okB, okP);
  std::fclose(c);
  return (okA && okB && okP) ? 0 : 2;
}

static int run_q14(int argc, char** argv) {
  if (argc < 9) { std::fprintf(stderr, "usage: see header\n"); return 1; }
  const std::string bin = argv[1];
  const int sf = std::atoi(argv[2]);
  const long long exp_promo = std::atoll(argv[3]), exp_total = std::atoll(argv[4]);
  const int16_t ship_lo = (int16_t)std::atoi(argv[5]), ship_hi = (int16_t)std::atoi(argv[6]);
  const int promo_lo = std::atoi(argv[7]), promo_hi = std::atoi(argv[8]);
  const int reps = argc > 9 ? std::atoi(argv[9]) : 15;
  const std::string out = argc > 10 ? argv[10] : "../results";
  g_log = std::fopen((out + "/gpu_q14_sf" + std::to_string(sf) + ".log").c_str(), "w");
  cudaDeviceProp prop;
  CK(cudaGetDeviceProperties(&prop, 0));
  Bench B;
  B.op.sms = prop.multiProcessorCount;
  CK(cudaMalloc(&B.scrub, B.scrub16 * 16));
  Ops& o = B.op;
  const size_t n = read_n(bin + "/n.txt");
  LOG("device %s, %d SMs, L2 %d MB; Q14 SF%d, N = %zu, reps = %d (+1 warm-up), median\n", prop.name, o.sms,
      prop.l2CacheSize >> 20, sf, n, reps);
  int32_t* price = load_col<int32_t>(bin + "/price.bin", n);
  int16_t* ship = load_col<int16_t>(bin + "/ship.bin", n);
  int8_t* disc = load_col<int8_t>(bin + "/disc.bin", n);
  int8_t* ptype = load_col<int8_t>(bin + "/ptype.bin", n);
  const size_t nw = (n + 31) / 32 + 64;
  uint32_t *mask, *mask2, *idx, *idx2, *cnt;
  int32_t *p1, *omd;
  int8_t *d1, *t1;
  int64_t *rev, *rev2;
  unsigned long long *sum, *sum2;
  CK(cudaMalloc(&mask, nw * 4));
  CK(cudaMalloc(&mask2, nw * 4));
  CK(cudaMalloc(&idx, n * 4));
  CK(cudaMalloc(&idx2, n * 4));
  CK(cudaMalloc(&cnt, 64));
  CK(cudaMalloc(&p1, n * 4));
  CK(cudaMalloc(&omd, n * 4));
  CK(cudaMalloc(&d1, n + 1024));
  CK(cudaMalloc(&t1, n + 1024));
  CK(cudaMalloc(&rev, n * 8));
  CK(cudaMalloc(&rev2, n * 8));
  CK(cudaMalloc(&sum, 8));
  CK(cudaMalloc(&sum2, 8));
  auto get = [&](unsigned long long* p) {
    unsigned long long h;
    CK(cudaMemcpy(&h, p, 8, cudaMemcpyDeviceToHost));
    return (long long)h;
  };
  const int8_t plo = (int8_t)promo_lo, phi = (int8_t)promo_hi;
  // ---------------- plan A
  auto tA = B.time_chain(12, reps, [&](auto mark) {
    mark(0); o.cmp_mask<int16_t>(ship, n, nullptr, ship_lo, ship_hi, SET, mask);
    mark(1); o.select_mask(mask, n, nullptr, idx, cnt);
    mark(2); o.gather<int32_t>(price, idx, cnt, p1);
    mark(3); o.gather<int8_t>(disc, idx, cnt, d1);
    mark(4); o.gather<int8_t>(ptype, idx, cnt, t1);
    mark(5); o.rsub_const<int8_t>(d1, 100, cnt, omd);
    mark(6); o.mul_wide<int32_t, int32_t>(p1, omd, cnt, rev);
    mark(7); o.reduce_sum(rev, cnt, sum);
    mark(8); o.cmp_mask<int8_t>(t1, n, cnt, plo, phi, SET, mask2);
    mark(9); o.select_mask(mask2, n, cnt, idx2, cnt + 1);
    mark(10); o.gather<int64_t>(rev, idx2, cnt + 1, rev2);
    mark(11); o.reduce_sum(rev2, cnt + 1, sum2);
    mark(12);
  });
  const long long aT = get(sum), aP = get(sum2);
  // ---------------- plan B
  auto tB = B.time_chain(15, reps, [&](auto mark) {
    mark(0); o.cmp_mask<int16_t>(ship, n, nullptr, ship_lo, ship_hi, SET, mask);
    mark(1); o.select_mask(mask, n, nullptr, idx, cnt);
    mark(2); o.gather<int32_t>(price, idx, cnt, p1);
    mark(3); o.gather<int8_t>(disc, idx, cnt, d1);
    mark(4); o.rsub_const<int8_t>(d1, 100, cnt, omd);
    mark(5); o.mul_wide<int32_t, int32_t>(p1, omd, cnt, rev);
    mark(6); o.reduce_sum(rev, cnt, sum);
    mark(7); o.cmp_mask<int16_t>(ship, n, nullptr, ship_lo, ship_hi, SET, mask2);
    mark(8); o.cmp_mask<int8_t>(ptype, n, nullptr, plo, phi, AND, mask2);
    mark(9); o.select_mask(mask2, n, nullptr, idx2, cnt + 1);
    mark(10); o.gather<int32_t>(price, idx2, cnt + 1, p1);
    mark(11); o.gather<int8_t>(disc, idx2, cnt + 1, d1);
    mark(12); o.rsub_const<int8_t>(d1, 100, cnt + 1, omd);
    mark(13); o.mul_wide<int32_t, int32_t>(p1, omd, cnt + 1, rev2);
    mark(14); o.reduce_sum(rev2, cnt + 1, sum2);
    mark(15);
  });
  const long long bT = get(sum), bP = get(sum2);
  // ---------------- PIM side: remainder on the landed stream (record-aligned int32 arrays)
  const size_t L = read_n(bin + "/q14_stream_n.txt");
  int32_t* sp = load_col<int32_t>(bin + "/q14_stream_price.bin", L);
  int32_t* sd = load_col<int32_t>(bin + "/q14_stream_disc.bin", L);
  int32_t* st = load_col<int32_t>(bin + "/q14_stream_ptype.bin", L);
  const uint32_t L32 = (uint32_t)L;
  CK(cudaMemcpy(cnt + 4, &L32, 4, cudaMemcpyHostToDevice));
  auto tP = B.time_chain(7, reps, [&](auto mark) {
    mark(0); o.rsub_const<int32_t>(sd, 100, cnt + 4, omd);
    mark(1); o.mul_wide<int32_t, int32_t>(sp, omd, cnt + 4, rev);
    mark(2); o.reduce_sum(rev, cnt + 4, sum);
    mark(3); o.cmp_mask<int32_t>(st, L, nullptr, promo_lo, promo_hi, SET, mask2);
    mark(4); o.select_mask(mask2, L, nullptr, idx2, cnt + 5);
    mark(5); o.gather<int64_t>(rev, idx2, cnt + 5, rev2);
    mark(6); o.reduce_sum(rev2, cnt + 5, sum2);
    mark(7);
  });
  const long long pT = get(sum), pP = get(sum2);
  const float gap_ms = measure_gap(o);
  const bool okA = aT == exp_total && aP == exp_promo, okB = bT == exp_total && bP == exp_promo,
             okP = pT == exp_total && pP == exp_promo;
  LOG("plan A  %.4f ms  promo %lld total %lld -> %.12f %s | ops:", tA.total, aP, aT, 100.0 * aP / aT, okA ? "OK" : "MISMATCH");
  for (float t : tA.ops) LOG(" %.4f", t);
  LOG("\nplan B  %.4f ms  promo %lld total %lld %s | ops:", tB.total, bP, bT, okB ? "OK" : "MISMATCH");
  for (float t : tB.ops) LOG(" %.4f", t);
  LOG("\npim remainder (stream of %zu lanes) %.4f ms  promo %lld total %lld %s | ops:", L, tP.total, pP, pT,
      okP ? "OK" : "MISMATCH");
  for (float t : tP.ops) LOG(" %.4f", t);
  LOG("\ngap %.4f ms\n", gap_ms);
  const float best = std::min(tA.total, tB.total);
  FILE* c = std::fopen((out + "/gpu_q14_sf" + std::to_string(sf) + ".csv").c_str(), "w");
  std::fprintf(c, "query,sf,n,base_A_ms,base_B_ms,base_ms,order,remainder_ms,gap_ms,match_base,match_pim\n");
  std::fprintf(c, "Q14,%d,%zu,%.4f,%.4f,%.4f,%s,%.4f,%.4f,%d,%d\n", sf, n, tA.total, tB.total, best,
               tA.total <= tB.total ? "A" : "B", tP.total, gap_ms, okA && okB, okP);
  std::fclose(c);
  return (okA && okB && okP) ? 0 : 2;
}

static int run_q15(int argc, char** argv) {
  if (argc < 7) { std::fprintf(stderr, "usage: see header\n"); return 1; }
  const std::string bin = argv[1];
  const int sf = std::atoi(argv[2]);
  const long long exp_max = std::atoll(argv[3]);
  const uint32_t exp_key = (uint32_t)std::atoll(argv[4]);
  const int16_t ship_lo = (int16_t)std::atoi(argv[5]), ship_hi = (int16_t)std::atoi(argv[6]);
  const int reps = argc > 7 ? std::atoi(argv[7]) : 15;
  const std::string out = argc > 8 ? argv[8] : "../results";
  g_log = std::fopen((out + "/gpu_q15_sf" + std::to_string(sf) + ".log").c_str(), "w");
  cudaDeviceProp prop;
  CK(cudaGetDeviceProperties(&prop, 0));
  Bench B;
  B.op.sms = prop.multiProcessorCount;
  CK(cudaMalloc(&B.scrub, B.scrub16 * 16));
  Ops& o = B.op;
  const size_t n = read_n(bin + "/n.txt");
  const uint32_t G = (uint32_t)read_n(bin + "/supp_n.txt");
  LOG("device %s, %d SMs, L2 %d MB; Q15 SF%d, N = %zu, groups %u, reps = %d (+1 warm-up), median\n", prop.name, o.sms,
      prop.l2CacheSize >> 20, sf, n, G, reps);
  int32_t* price = load_col<int32_t>(bin + "/price.bin", n);
  int16_t* ship = load_col<int16_t>(bin + "/ship.bin", n);
  int8_t* disc = load_col<int8_t>(bin + "/disc.bin", n);
  int32_t* supp = load_col<int32_t>(bin + "/suppkey.bin", n);
  const int W[3] = {25, 40, 15};
  const char* WN[3] = {"name", "address", "phone"};
  uint8_t* str[3];
  uint8_t* sout[3];
  for (int j = 0; j < 3; ++j) {
    str[j] = load_col<uint8_t>(bin + "/supp_" + WN[j] + ".bin", (size_t)G * W[j]);
    CK(cudaMalloc(&sout[j], 64 * W[j]));
  }
  const size_t nw = (n + 31) / 32 + 64;
  uint32_t *mask, *idx, *keys, *cnt;
  int32_t *k1, *p1, *omd;
  int8_t* d1;
  int64_t *rev, *grp;
  long long* mx;
  CK(cudaMalloc(&mask, nw * 4));
  CK(cudaMalloc(&idx, n * 4));
  CK(cudaMalloc(&keys, (size_t)G * 4));
  CK(cudaMalloc(&cnt, 64));
  CK(cudaMalloc(&k1, n * 4));
  CK(cudaMalloc(&p1, n * 4));
  CK(cudaMalloc(&omd, n * 4));
  CK(cudaMalloc(&d1, n + 1024));
  CK(cudaMalloc(&rev, n * 8));
  CK(cudaMalloc(&grp, (size_t)G * 8));
  CK(cudaMalloc(&mx, 8));
  auto check = [&](const char* what) {
    long long hm;
    uint32_t nk, hk[64];
    CK(cudaMemcpy(&hm, mx, 8, cudaMemcpyDeviceToHost));
    CK(cudaMemcpy(&nk, cnt + 1, 4, cudaMemcpyDeviceToHost));
    bool ok = hm == exp_max && nk == 1;
    if (nk >= 1 && nk <= 64) {
      CK(cudaMemcpy(hk, keys, 4 * nk, cudaMemcpyDeviceToHost));
      ok = ok && hk[0] == exp_key;
      std::string sname(W[0], '\0');
      CK(cudaMemcpy(&sname[0], sout[0], W[0], cudaMemcpyDeviceToHost));
      LOG("  %s: key %u max %lld name %s\n", what, hk[0], hm, sname.c_str());
    }
    return ok;
  };
  // ---------------- plan A (the only order: one predicate)
  auto tA = B.time_chain(13, reps, [&](auto mark) {
    mark(0); o.cmp_mask<int16_t>(ship, n, nullptr, ship_lo, ship_hi, SET, mask);
    mark(1); o.select_mask(mask, n, nullptr, idx, cnt);
    mark(2); o.gather<int32_t>(supp, idx, cnt, k1);
    mark(3); o.gather<int32_t>(price, idx, cnt, p1);
    mark(4); o.gather<int8_t>(disc, idx, cnt, d1);
    mark(5); o.rsub_const<int8_t>(d1, 100, cnt, omd);
    mark(6); o.mul_wide<int32_t, int32_t>(p1, omd, cnt, rev);
    mark(7); o.groupby_sum_dense(k1, rev, cnt, grp, G);
    mark(8); o.reduce_max(grp, G, mx);
    mark(9); o.select_eq_dev(grp, G, mx, keys, cnt + 1);
    mark(10); o.gather_rows(str[0], W[0], keys, cnt + 1, sout[0]);
    mark(11); o.gather_rows(str[1], W[1], keys, cnt + 1, sout[1]);
    mark(12); o.gather_rows(str[2], W[2], keys, cnt + 1, sout[2]);
    mark(13);
  });
  const bool okA = check("baseline");
  // ---------------- PIM side: remainder on the landed stream
  const size_t L = read_n(bin + "/q15_stream_n.txt");
  int32_t* sk = load_col<int32_t>(bin + "/q15_stream_suppkey.bin", L);
  int32_t* sp = load_col<int32_t>(bin + "/q15_stream_price.bin", L);
  int32_t* sd = load_col<int32_t>(bin + "/q15_stream_disc.bin", L);
  const uint32_t L32 = (uint32_t)L;
  CK(cudaMemcpy(cnt + 4, &L32, 4, cudaMemcpyHostToDevice));
  auto tP = B.time_chain(8, reps, [&](auto mark) {
    mark(0); o.rsub_const<int32_t>(sd, 100, cnt + 4, omd);
    mark(1); o.mul_wide<int32_t, int32_t>(sp, omd, cnt + 4, rev);
    mark(2); o.groupby_sum_dense(sk, rev, cnt + 4, grp, G);
    mark(3); o.reduce_max(grp, G, mx);
    mark(4); o.select_eq_dev(grp, G, mx, keys, cnt + 1);
    mark(5); o.gather_rows(str[0], W[0], keys, cnt + 1, sout[0]);
    mark(6); o.gather_rows(str[1], W[1], keys, cnt + 1, sout[1]);
    mark(7); o.gather_rows(str[2], W[2], keys, cnt + 1, sout[2]);
    mark(8);
  });
  const bool okP = check("pim remainder");
  const float gap_ms = measure_gap(o);
  LOG("plan A  %.4f ms %s | ops:", tA.total, okA ? "OK" : "MISMATCH");
  for (float t : tA.ops) LOG(" %.4f", t);
  LOG("\npim remainder (stream of %zu lanes) %.4f ms %s | ops:", L, tP.total, okP ? "OK" : "MISMATCH");
  for (float t : tP.ops) LOG(" %.4f", t);
  LOG("\ngap %.4f ms\n", gap_ms);
  FILE* c = std::fopen((out + "/gpu_q15_sf" + std::to_string(sf) + ".csv").c_str(), "w");
  std::fprintf(c, "query,sf,n,base_A_ms,base_B_ms,base_ms,order,remainder_ms,gap_ms,match_base,match_pim\n");
  std::fprintf(c, "Q15,%d,%zu,%.4f,,%.4f,A,%.4f,%.4f,%d,%d\n", sf, n, tA.total, tA.total, tP.total, gap_ms, okA, okP);
  std::fclose(c);
  return (okA && okP) ? 0 : 2;
}

static int run_q12(int argc, char** argv) {
  if (argc < 11) { std::fprintf(stderr, "usage: see header\n"); return 1; }
  const std::string bin = argv[1];
  const int sf = std::atoi(argv[2]);
  const long long exp[4] = {std::atoll(argv[3]), std::atoll(argv[4]), std::atoll(argv[5]), std::atoll(argv[6])};
  const int8_t ma = (int8_t)std::atoi(argv[7]), mb = (int8_t)std::atoi(argv[8]);
  const int16_t r_lo = (int16_t)std::atoi(argv[9]), r_hi = (int16_t)std::atoi(argv[10]);
  const int reps = argc > 11 ? std::atoi(argv[11]) : 15;
  const std::string out = argc > 12 ? argv[12] : "../results";
  const int NP = 5;  // priority codes; high = codes 0, 1
  g_log = std::fopen((out + "/gpu_q12_sf" + std::to_string(sf) + ".log").c_str(), "w");
  cudaDeviceProp prop;
  CK(cudaGetDeviceProperties(&prop, 0));
  Bench B;
  B.op.sms = prop.multiProcessorCount;
  CK(cudaMalloc(&B.scrub, B.scrub16 * 16));
  Ops& o = B.op;
  const size_t n = read_n(bin + "/n.txt");
  LOG("device %s, %d SMs, L2 %d MB; Q12 SF%d, N = %zu, reps = %d (+1 warm-up), median\n", prop.name, o.sms,
      prop.l2CacheSize >> 20, sf, n, reps);
  int16_t* ship = load_col<int16_t>(bin + "/ship.bin", n);
  int16_t* commit = load_col<int16_t>(bin + "/commit.bin", n);
  int16_t* rcpt = load_col<int16_t>(bin + "/receipt.bin", n);
  int8_t* mode = load_col<int8_t>(bin + "/shipmode.bin", n);
  int8_t* prio = load_col<int8_t>(bin + "/prio.bin", n);
  const size_t nw = (n + 31) / 32 + 64;
  uint32_t *mask, *mask2, *idx, *idx1, *idx2, *cnt;
  int16_t *s1, *c1, *r1;
  int8_t *m1, *p1, *m2, *p2, *mt;
  int32_t* key;
  int64_t* grp;
  CK(cudaMalloc(&mask, nw * 4));
  CK(cudaMalloc(&mask2, nw * 4));
  CK(cudaMalloc(&idx, n * 4));
  CK(cudaMalloc(&idx1, n * 4));
  CK(cudaMalloc(&idx2, n * 4));
  CK(cudaMalloc(&cnt, 64));
  CK(cudaMalloc(&s1, n * 2 + 1024));
  CK(cudaMalloc(&c1, n * 2 + 1024));
  CK(cudaMalloc(&r1, n * 2 + 1024));
  CK(cudaMalloc(&m1, n + 1024));
  CK(cudaMalloc(&p1, n + 1024));
  CK(cudaMalloc(&m2, n + 1024));
  CK(cudaMalloc(&p2, n + 1024));
  CK(cudaMalloc(&mt, n + 1024));
  CK(cudaMalloc(&key, n * 4));
  CK(cudaMalloc(&grp, 4096 * 8));
  auto check = [&](const char* what) {
    long long h[64];
    CK(cudaMemcpy(h, grp, 7 * NP * 8, cudaMemcpyDeviceToHost));
    long long got[4] = {0, 0, 0, 0};
    for (int k = 0; k < 2; ++k) {
      const int m = k ? mb : ma;
      for (int p = 0; p < NP; ++p) got[2 * k + (p <= 1 ? 0 : 1)] += h[m * NP + p];
    }
    const bool ok = got[0] == exp[0] && got[1] == exp[1] && got[2] == exp[2] && got[3] == exp[3];
    LOG("  %s: MAIL %lld %lld  SHIP %lld %lld %s\n", what, got[0], got[1], got[2], got[3], ok ? "OK" : "MISMATCH");
    return ok;
  };
  auto tail = [&](auto mark, int i0, const uint32_t* c0, const int16_t* S, const int16_t* C, const int16_t* R,
                  const int8_t* M, const int8_t* P) {
    mark(i0); o.cmp2_mask<int16_t>(C, R, n, c0, SET, mask2);
    mark(i0 + 1); o.cmp2_mask<int16_t>(S, C, n, c0, AND, mask2);
    mark(i0 + 2); o.select_mask(mask2, n, c0, idx2, cnt + 2);
    mark(i0 + 3); o.gather<int8_t>(M, idx2, cnt + 2, m2);
    mark(i0 + 4); o.gather<int8_t>(P, idx2, cnt + 2, p2);
    mark(i0 + 5); o.key_pack<int8_t, int8_t>(m2, p2, NP, cnt + 2, key);
    mark(i0 + 6); o.groupby_count_dense(key, cnt + 2, grp, 7 * NP);
  };
  // ---------------- plan A
  auto tA = B.time_chain(16, reps, [&](auto mark) {
    mark(0); o.cmp_mask<int8_t>(mode, n, nullptr, ma, ma, SET, mask);
    mark(1); o.cmp_mask<int8_t>(mode, n, nullptr, mb, mb, OR, mask);
    mark(2); o.cmp_mask<int16_t>(rcpt, n, nullptr, r_lo, r_hi, AND, mask);
    mark(3); o.select_mask(mask, n, nullptr, idx, cnt);
    mark(4); o.gather<int16_t>(ship, idx, cnt, s1);
    mark(5); o.gather<int16_t>(commit, idx, cnt, c1);
    mark(6); o.gather<int16_t>(rcpt, idx, cnt, r1);
    mark(7); o.gather<int8_t>(mode, idx, cnt, m1);
    mark(8); o.gather<int8_t>(prio, idx, cnt, p1);
    tail(mark, 9, cnt, s1, c1, r1, m1, p1);
    mark(16);
  });
  const bool okA = check("plan A");
  // ---------------- plan B
  auto tB = B.time_chain(19, reps, [&](auto mark) {
    mark(0); o.cmp_mask<int16_t>(rcpt, n, nullptr, r_lo, r_hi, SET, mask);
    mark(1); o.select_mask(mask, n, nullptr, idx1, cnt + 1);
    mark(2); o.gather<int8_t>(mode, idx1, cnt + 1, mt);
    mark(3); o.cmp_mask<int8_t>(mt, n, cnt + 1, ma, ma, SET, mask);
    mark(4); o.cmp_mask<int8_t>(mt, n, cnt + 1, mb, mb, OR, mask);
    mark(5); o.select_mask(mask, n, cnt + 1, idx2, cnt);
    mark(6); o.gather<uint32_t>(idx1, idx2, cnt, idx);
    mark(7); o.gather<int16_t>(ship, idx, cnt, s1);
    mark(8); o.gather<int16_t>(commit, idx, cnt, c1);
    mark(9); o.gather<int16_t>(rcpt, idx, cnt, r1);
    mark(10); o.gather<int8_t>(mode, idx, cnt, m1);
    mark(11); o.gather<int8_t>(prio, idx, cnt, p1);
    tail(mark, 12, cnt, s1, c1, r1, m1, p1);
    mark(19);
  });
  const bool okB = check("plan B");
  // ---------------- PIM side: remainder on the landed stream (int32 lanes)
  const size_t L = read_n(bin + "/q12_stream_n.txt");
  int32_t* zs = load_col<int32_t>(bin + "/q12_stream_ship.bin", L);
  int32_t* zc = load_col<int32_t>(bin + "/q12_stream_commit.bin", L);
  int32_t* zr = load_col<int32_t>(bin + "/q12_stream_receipt.bin", L);
  int32_t* zm = load_col<int32_t>(bin + "/q12_stream_shipmode.bin", L);
  int32_t* zp = load_col<int32_t>(bin + "/q12_stream_prio.bin", L);
  int32_t *gm, *gp;
  CK(cudaMalloc(&gm, L * 4));
  CK(cudaMalloc(&gp, L * 4));
  const uint32_t L32 = (uint32_t)L;
  CK(cudaMemcpy(cnt + 4, &L32, 4, cudaMemcpyHostToDevice));
  auto tP = B.time_chain(7, reps, [&](auto mark) {
    mark(0); o.cmp2_mask<int32_t>(zc, zr, L, cnt + 4, SET, mask2);
    mark(1); o.cmp2_mask<int32_t>(zs, zc, L, cnt + 4, AND, mask2);
    mark(2); o.select_mask(mask2, L, cnt + 4, idx2, cnt + 2);
    mark(3); o.gather<int32_t>(zm, idx2, cnt + 2, gm);
    mark(4); o.gather<int32_t>(zp, idx2, cnt + 2, gp);
    mark(5); o.key_pack<int32_t, int32_t>(gm, gp, NP, cnt + 2, key);
    mark(6); o.groupby_count_dense(key, cnt + 2, grp, 7 * NP);
    mark(7);
  });
  const bool okP = check("pim remainder");
  const float gap_ms = measure_gap(o);
  LOG("plan A  %.4f ms | ops:", tA.total);
  for (float t : tA.ops) LOG(" %.4f", t);
  LOG("\nplan B  %.4f ms | ops:", tB.total);
  for (float t : tB.ops) LOG(" %.4f", t);
  LOG("\npim remainder (stream of %zu lanes) %.4f ms | ops:", L, tP.total);
  for (float t : tP.ops) LOG(" %.4f", t);
  LOG("\ngap %.4f ms\n", gap_ms);
  const float best = std::min(tA.total, tB.total);
  FILE* c = std::fopen((out + "/gpu_q12_sf" + std::to_string(sf) + ".csv").c_str(), "w");
  std::fprintf(c, "query,sf,n,base_A_ms,base_B_ms,base_ms,order,remainder_ms,gap_ms,match_base,match_pim\n");
  std::fprintf(c, "Q12,%d,%zu,%.4f,%.4f,%.4f,%s,%.4f,%.4f,%d,%d\n", sf, n, tA.total, tB.total, best,
               tA.total <= tB.total ? "A" : "B", tP.total, gap_ms, okA && okB, okP);
  std::fclose(c);
  return (okA && okB && okP) ? 0 : 2;
}

static int run_q19(int argc, char** argv) {
  if (argc < 7) { std::fprintf(stderr, "usage: see header\n"); return 1; }
  const std::string bin = argv[1];
  const int sf = std::atoi(argv[2]);
  const long long expect = std::atoll(argv[3]);
  const int8_t mode_air = (int8_t)std::atoi(argv[5]), dip = (int8_t)std::atoi(argv[6]);
  const int reps = argc > 7 ? std::atoi(argv[7]) : 15;
  const std::string out = argc > 8 ? argv[8] : "../results";
  int sup[6], grp[3][9];
  {
    FILE* f = std::fopen(argv[4], "r");
    if (!f) { std::perror("groups"); return 1; }
    for (int& v : sup) if (std::fscanf(f, "%d", &v) != 1) return 1;
    for (auto& g : grp) for (int& v : g) if (std::fscanf(f, "%d", &v) != 1) return 1;
    std::fclose(f);
  }
  g_log = std::fopen((out + "/gpu_q19_sf" + std::to_string(sf) + ".log").c_str(), "w");
  cudaDeviceProp prop;
  CK(cudaGetDeviceProperties(&prop, 0));
  Bench B;
  B.op.sms = prop.multiProcessorCount;
  CK(cudaMalloc(&B.scrub, B.scrub16 * 16));
  Ops& o = B.op;
  const size_t n = read_n(bin + "/n.txt");
  LOG("device %s, %d SMs, L2 %d MB; Q19 SF%d, N = %zu, reps = %d (+1 warm-up), median\n", prop.name, o.sms,
      prop.l2CacheSize >> 20, sf, n, reps);
  int32_t* price = load_col<int32_t>(bin + "/price.bin", n);
  int8_t* disc = load_col<int8_t>(bin + "/disc.bin", n);
  int8_t* qty = load_col<int8_t>(bin + "/qty.bin", n);
  int8_t* mode = load_col<int8_t>(bin + "/shipmode.bin", n);
  int8_t* instr = load_col<int8_t>(bin + "/instruct.bin", n);
  int8_t* brand = load_col<int8_t>(bin + "/brand.bin", n);
  int8_t* cont = load_col<int8_t>(bin + "/container.bin", n);
  int8_t* size = load_col<int8_t>(bin + "/size.bin", n);
  uint32_t* tab;  // 3 x 256-bit container sets
  {
    uint32_t h[24] = {0};
    for (int g = 0; g < 3; ++g)
      for (int k = 5; k < 9; ++k) h[8 * g + (grp[g][k] >> 5)] |= 1u << (grp[g][k] & 31);
    CK(cudaMalloc(&tab, sizeof h));
    CK(cudaMemcpy(tab, h, sizeof h, cudaMemcpyHostToDevice));
  }
  const size_t nw = (n + 31) / 32 + 64;
  uint32_t *mask, *res, *gm, *idx, *idx2, *cnt;
  int8_t *b1, *c1, *z1, *q1, *d1, *d2;
  int32_t *p1, *p2, *omd;
  int64_t* rev;
  unsigned long long* sum;
  CK(cudaMalloc(&mask, nw * 4));
  CK(cudaMalloc(&res, nw * 4));
  CK(cudaMalloc(&gm, nw * 4));
  CK(cudaMalloc(&idx, n * 4));
  CK(cudaMalloc(&idx2, n * 4));
  CK(cudaMalloc(&cnt, 64));
  for (int8_t** p : {&b1, &c1, &z1, &q1, &d1, &d2}) CK(cudaMalloc(p, n + 1024));
  for (int32_t** p : {&p1, &p2, &omd}) CK(cudaMalloc(p, n * 4));
  CK(cudaMalloc(&rev, n * 8));
  CK(cudaMalloc(&sum, 8));
  auto get = [&]() {
    unsigned long long h;
    CK(cudaMemcpy(&h, sum, 8, cudaMemcpyDeviceToHost));
    return (long long)h;
  };
  // exact OR of the three AND groups over n rows (n_dev / n_cap) into res; T = column type
  auto exact = [&](auto mark, int i0, auto* Bc, auto* Cc, auto* Zc, auto* Qc, uint64_t ncap, const uint32_t* nd) {
    using T = std::remove_pointer_t<decltype(Bc)>;
    int i = i0;
    for (int g = 0; g < 3; ++g) {
      uint32_t* m = g == 0 ? res : gm;
      mark(i++); o.cmp_mask<T>(Bc, ncap, nd, (T)grp[g][0], (T)grp[g][0], SET, m);
      mark(i++); o.in_mask<T>(Cc, ncap, nd, tab + 8 * g, AND, m);
      mark(i++); o.cmp_mask<T>(Qc, ncap, nd, (T)grp[g][1], (T)grp[g][2], AND, m);
      mark(i++); o.cmp_mask<T>(Zc, ncap, nd, (T)grp[g][3], (T)grp[g][4], AND, m);
      if (g) { mark(i++); o.mask_logic(res, gm, ncap, nd, OR, res); }
    }
    return i;  // 14 ops
  };
  // ---------------- plan A
  auto tA = B.time_chain(32, reps, [&](auto mark) {
    mark(0); o.cmp_mask<int8_t>(mode, n, nullptr, mode_air, mode_air, SET, mask);
    mark(1); o.cmp_mask<int8_t>(instr, n, nullptr, dip, dip, AND, mask);
    mark(2); o.cmp_mask<int8_t>(qty, n, nullptr, (int8_t)sup[0], (int8_t)sup[1], AND, mask);
    mark(3); o.cmp_mask<int8_t>(size, n, nullptr, (int8_t)sup[2], (int8_t)sup[3], AND, mask);
    mark(4); o.cmp_mask<int8_t>(brand, n, nullptr, (int8_t)sup[4], (int8_t)sup[5], AND, mask);
    mark(5); o.select_mask(mask, n, nullptr, idx, cnt);
    mark(6); o.gather<int8_t>(brand, idx, cnt, b1);
    mark(7); o.gather<int8_t>(cont, idx, cnt, c1);
    mark(8); o.gather<int8_t>(size, idx, cnt, z1);
    mark(9); o.gather<int8_t>(qty, idx, cnt, q1);
    mark(10); o.gather<int32_t>(price, idx, cnt, p1);
    mark(11); o.gather<int8_t>(disc, idx, cnt, d1);
    int i = exact(mark, 12, b1, c1, z1, q1, n, cnt);          // 12..25
    mark(i); o.select_mask(res, n, cnt, idx2, cnt + 1);       // 26
    mark(i + 1); o.gather<int32_t>(p1, idx2, cnt + 1, p2);
    mark(i + 2); o.gather<int8_t>(d1, idx2, cnt + 1, d2);
    mark(i + 3); o.rsub_const<int8_t>(d2, 100, cnt + 1, omd);
    mark(i + 4); o.mul_wide<int32_t, int32_t>(p2, omd, cnt + 1, rev);
    mark(i + 5); o.reduce_sum(rev, cnt + 1, sum);
    mark(i + 6);
  });
  const long long rA = get();
  // ---------------- plan B
  auto tB = B.time_chain(22, reps, [&](auto mark) {
    int i = exact(mark, 0, brand, cont, size, qty, n, nullptr);  // 0..13
    mark(i); o.cmp_mask<int8_t>(mode, n, nullptr, mode_air, mode_air, AND, res);
    mark(i + 1); o.cmp_mask<int8_t>(instr, n, nullptr, dip, dip, AND, res);
    mark(i + 2); o.select_mask(res, n, nullptr, idx, cnt + 1);
    mark(i + 3); o.gather<int32_t>(price, idx, cnt + 1, p2);
    mark(i + 4); o.gather<int8_t>(disc, idx, cnt + 1, d2);
    mark(i + 5); o.rsub_const<int8_t>(d2, 100, cnt + 1, omd);
    mark(i + 6); o.mul_wide<int32_t, int32_t>(p2, omd, cnt + 1, rev);
    mark(i + 7); o.reduce_sum(rev, cnt + 1, sum);
    mark(i + 8);
  });
  const long long rB = get();
  // ---------------- PIM side: remainder on the landed stream (int32 lanes)
  const size_t L = read_n(bin + "/q19_stream_n.txt");
  int32_t* zb = load_col<int32_t>(bin + "/q19_stream_brand.bin", L);
  int32_t* zc = load_col<int32_t>(bin + "/q19_stream_container.bin", L);
  int32_t* zz = load_col<int32_t>(bin + "/q19_stream_size.bin", L);
  int32_t* zq = load_col<int32_t>(bin + "/q19_stream_qty.bin", L);
  int32_t* zp = load_col<int32_t>(bin + "/q19_stream_price.bin", L);
  int32_t* zd = load_col<int32_t>(bin + "/q19_stream_disc.bin", L);
  int32_t* zd2;
  CK(cudaMalloc(&zd2, L * 4));
  const uint32_t L32 = (uint32_t)L;
  CK(cudaMemcpy(cnt + 4, &L32, 4, cudaMemcpyHostToDevice));
  auto tP = B.time_chain(20, reps, [&](auto mark) {
    int i = exact(mark, 0, zb, zc, zz, zq, L, cnt + 4);       // 0..13
    mark(i); o.select_mask(res, L, cnt + 4, idx2, cnt + 1);
    mark(i + 1); o.gather<int32_t>(zp, idx2, cnt + 1, p2);
    mark(i + 2); o.gather<int32_t>(zd, idx2, cnt + 1, zd2);
    mark(i + 3); o.rsub_const<int32_t>(zd2, 100, cnt + 1, omd);
    mark(i + 4); o.mul_wide<int32_t, int32_t>(p2, omd, cnt + 1, rev);
    mark(i + 5); o.reduce_sum(rev, cnt + 1, sum);
    mark(i + 6);
  });
  const long long rP = get();
  const float gap_ms = measure_gap(o);
  const bool okA = rA == expect, okB = rB == expect, okP = rP == expect;
  LOG("plan A  %.4f ms  result %lld %s | ops:", tA.total, rA, okA ? "OK" : "MISMATCH");
  for (float t : tA.ops) LOG(" %.4f", t);
  LOG("\nplan B  %.4f ms  result %lld %s | ops:", tB.total, rB, okB ? "OK" : "MISMATCH");
  for (float t : tB.ops) LOG(" %.4f", t);
  LOG("\npim remainder (stream of %zu lanes) %.4f ms  result %lld %s | ops:", L, tP.total, rP, okP ? "OK" : "MISMATCH");
  for (float t : tP.ops) LOG(" %.4f", t);
  LOG("\ngap %.4f ms\n", gap_ms);
  const float best = std::min(tA.total, tB.total);
  FILE* c = std::fopen((out + "/gpu_q19_sf" + std::to_string(sf) + ".csv").c_str(), "w");
  std::fprintf(c, "query,sf,n,base_A_ms,base_B_ms,base_ms,order,remainder_ms,gap_ms,match_base,match_pim\n");
  std::fprintf(c, "Q19,%d,%zu,%.4f,%.4f,%.4f,%s,%.4f,%.4f,%d,%d\n", sf, n, tA.total, tB.total, best,
               tA.total <= tB.total ? "A" : "B", tP.total, gap_ms, okA && okB, okP);
  std::fclose(c);
  return (okA && okB && okP) ? 0 : 2;
}

static int run_q1(int argc, char** argv) {
  if (argc < 4) { std::fprintf(stderr, "usage: see header\n"); return 1; }
  const std::string bin = argv[1];
  const int sf = std::atoi(argv[2]);
  const int16_t ship_hi = (int16_t)std::atoi(argv[3]);
  const int reps = argc > 4 ? std::atoi(argv[4]) : 15;
  const std::string out = argc > 5 ? argv[5] : "../results";
  const int G = 8, NA = 6;
  long long exp[8][6];
  bool have[8] = {false};
  {
    FILE* f = std::fopen((bin + "/q1_expect.txt").c_str(), "r");
    int k;
    while (f && std::fscanf(f, "%d", &k) == 1) {
      for (int a = 0; a < NA; ++a) if (std::fscanf(f, "%lld", &exp[k][a]) != 1) return 1;
      have[k] = true;
    }
    if (f) std::fclose(f);
  }
  g_log = std::fopen((out + "/gpu_q1_sf" + std::to_string(sf) + ".log").c_str(), "w");
  cudaDeviceProp prop;
  CK(cudaGetDeviceProperties(&prop, 0));
  Bench B;
  B.op.sms = prop.multiProcessorCount;
  CK(cudaMalloc(&B.scrub, B.scrub16 * 16));
  Ops& o = B.op;
  const size_t n = read_n(bin + "/n.txt");
  LOG("device %s, %d SMs, L2 %d MB; Q1 SF%d, N = %zu, reps = %d (+1 warm-up), median\n", prop.name, o.sms,
      prop.l2CacheSize >> 20, sf, n, reps);
  int16_t* ship = load_col<int16_t>(bin + "/ship.bin", n);
  int32_t* price = load_col<int32_t>(bin + "/price.bin", n);
  int8_t* disc = load_col<int8_t>(bin + "/disc.bin", n);
  int8_t* qty = load_col<int8_t>(bin + "/qty.bin", n);
  int8_t* tax = load_col<int8_t>(bin + "/tax.bin", n);
  int8_t* rf = load_col<int8_t>(bin + "/rf.bin", n);
  int8_t* ls = load_col<int8_t>(bin + "/ls.bin", n);
  const size_t nw = (n + 31) / 32 + 64;
  uint32_t *mask, *idx, *cnt;
  int8_t *key, *omd, *opt, *g_rf, *g_ls, *g_d, *g_q, *g_t;
  int32_t *dp, *g_p;
  int64_t *ch, *res;
  CK(cudaMalloc(&mask, nw * 4));
  CK(cudaMalloc(&idx, n * 4));
  CK(cudaMalloc(&cnt, 64));
  for (int8_t** p : {&key, &omd, &opt, &g_rf, &g_ls, &g_d, &g_q, &g_t}) CK(cudaMalloc(p, n + 1024));
  for (int32_t** p : {&dp, &g_p}) CK(cudaMalloc(p, n * 4));
  CK(cudaMalloc(&ch, n * 8));
  CK(cudaMalloc(&res, 64 * 8 * 8));
  auto check = [&](const char* what) {
    long long h[64];
    CK(cudaMemcpy(h, res, G * NA * 8, cudaMemcpyDeviceToHost));
    bool ok = true;
    for (int k = 0; k < G; ++k)
      for (int a = 0; a < NA; ++a) ok = ok && h[k * NA + a] == (have[k] ? exp[k][a] : 0);
    LOG("  %s: %s (count A-F %lld)\n", what, ok ? "OK" : "MISMATCH", h[0 * NA + 5]);
    return ok;
  };
  // ---------------- plan A (masked)
  auto tA = B.time_chain(7, reps, [&](auto mark) {
    mark(0); o.cmp_mask<int16_t>(ship, n, nullptr, (int16_t)-32768, ship_hi, SET, mask);
    mark(1); o.key_pack<int8_t, int8_t, int8_t>(rf, ls, 2, nullptr, key, n);
    mark(2); o.affine_const<int8_t, int8_t>(disc, -1, 100, nullptr, n, omd);
    mark(3); o.mul<int32_t, int8_t, int32_t>(price, omd, nullptr, n, dp);
    mark(4); o.affine_const<int8_t, int8_t>(tax, 1, 100, nullptr, n, opt);
    mark(5); o.mul<int32_t, int8_t, int64_t>(dp, opt, nullptr, n, ch);
    mark(6); o.groupby_multi<int8_t>(key, mask, ValCols{{{qty, 1}, {price, 4}, {dp, 4}, {ch, 8}, {disc, 1}}, 5},
                                     nullptr, n, G, res);
    mark(7);
  });
  const bool okA = check("plan A");
  // ---------------- plan B (select-then-gather)
  auto tB = B.time_chain(14, reps, [&](auto mark) {
    mark(0); o.cmp_mask<int16_t>(ship, n, nullptr, (int16_t)-32768, ship_hi, SET, mask);
    mark(1); o.select_mask(mask, n, nullptr, idx, cnt);
    mark(2); o.gather<int8_t>(rf, idx, cnt, g_rf);
    mark(3); o.gather<int8_t>(ls, idx, cnt, g_ls);
    mark(4); o.gather<int8_t>(disc, idx, cnt, g_d);
    mark(5); o.gather<int32_t>(price, idx, cnt, g_p);
    mark(6); o.gather<int8_t>(tax, idx, cnt, g_t);
    mark(7); o.gather<int8_t>(qty, idx, cnt, g_q);
    mark(8); o.key_pack<int8_t, int8_t, int8_t>(g_rf, g_ls, 2, cnt, key, n);
    mark(9); o.affine_const<int8_t, int8_t>(g_d, -1, 100, cnt, n, omd);
    mark(10); o.mul<int32_t, int8_t, int32_t>(g_p, omd, cnt, n, dp);
    mark(11); o.affine_const<int8_t, int8_t>(g_t, 1, 100, cnt, n, opt);
    mark(12); o.mul<int32_t, int8_t, int64_t>(dp, opt, cnt, n, ch);
    mark(13); o.groupby_multi<int8_t>(key, nullptr, ValCols{{{g_q, 1}, {g_p, 4}, {dp, 4}, {ch, 8}, {g_d, 1}}, 5},
                                      cnt, n, G, res);
    mark(14);
  });
  const bool okB = check("plan B");
  // ---------------- PIM side: combine the per-bank partials
  const uint32_t NP = 24 * 16 * G * NA;
  int64_t* parts = load_col<int64_t>(bin + "/q1_partials.bin", NP);
  int32_t* pkey;
  {
    std::vector<int32_t> h(NP);
    for (uint32_t i = 0; i < NP; ++i) h[i] = (int32_t)(i % (G * NA));   // static layout index: group * 6 + aggregate
    CK(cudaMalloc(&pkey, NP * 4));
    CK(cudaMemcpy(pkey, h.data(), NP * 4, cudaMemcpyHostToDevice));
    CK(cudaMemcpy(cnt + 4, &NP, 4, cudaMemcpyHostToDevice));
  }
  auto tP = B.time_chain(1, reps, [&](auto mark) {
    mark(0); o.groupby_sum_dense(pkey, parts, cnt + 4, res, G * NA);
    mark(1);
  });
  const bool okP = check("pim remainder");
  const float gap_ms = measure_gap(o);
  LOG("plan A  %.4f ms | ops:", tA.total);
  for (float t : tA.ops) LOG(" %.4f", t);
  LOG("\nplan B  %.4f ms | ops:", tB.total);
  for (float t : tB.ops) LOG(" %.4f", t);
  LOG("\npim remainder (%u partials) %.4f ms\ngap %.4f ms\n", NP, tP.total, gap_ms);
  const float best = std::min(tA.total, tB.total);
  FILE* c = std::fopen((out + "/gpu_q1_sf" + std::to_string(sf) + ".csv").c_str(), "w");
  std::fprintf(c, "query,sf,n,base_A_ms,base_B_ms,base_ms,order,remainder_ms,gap_ms,match_base,match_pim\n");
  std::fprintf(c, "Q1,%d,%zu,%.4f,%.4f,%.4f,%s,%.4f,%.4f,%d,%d\n", sf, n, tA.total, tB.total, best,
               tA.total <= tB.total ? "A" : "B", tP.total, gap_ms, okA && okB, okP);
  std::fclose(c);
  return (okA && okB && okP) ? 0 : 2;
}

int main(int argc, char** argv) {
  if (argc < 2) { std::fprintf(stderr, "usage: tpch_bench q6|q14 ...\n"); return 1; }
  const std::string q = argv[1];
  if (q == "q6") return run_q6(argc - 1, argv + 1);
  if (q == "q14") return run_q14(argc - 1, argv + 1);
  if (q == "q15") return run_q15(argc - 1, argv + 1);
  if (q == "q12") return run_q12(argc - 1, argv + 1);
  if (q == "q19") return run_q19(argc - 1, argv + 1);
  if (q == "q1") return run_q1(argc - 1, argv + 1);
  std::fprintf(stderr, "unknown query %s\n", q.c_str());
  return 1;
}
