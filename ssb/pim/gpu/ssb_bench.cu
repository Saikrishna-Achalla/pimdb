// Generic-operator GPU benchmark for all 13 SSB SF10 queries on the same renumbered/encoded
// lineorder layout as the PIM banks (fair primary baseline, PIM remainder, GPU-built bitmap control).
// Reuses ../../tpch/gpu/ops.cuh unchanged + two tiny generic typed ops (sub_wide, groupby_sum_dense_t).
// Timing: RTX 5070, L2 scrubbed (256 MB) before every rep, 1 warm-up dropped, median of reps.
//
//   ssb_bench <cache_dir> <out_csv> <reps>
#include <cuda_runtime.h>
#include <algorithm>
#include <climits>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <map>
#include <sstream>
#include <string>
#include <vector>

#include "../../../tpch/gpu/ops.cuh"

#define CK(x) do { cudaError_t e = (x); if (e != cudaSuccess) { \
  fprintf(stderr, "CUDA %s:%d: %s\n", __FILE__, __LINE__, cudaGetErrorString(e)); exit(2); } } while (0)

template <typename A, typename B>
__global__ void sub_wide_kernel(const A* __restrict__ a, const B* __restrict__ b, const uint32_t* n_dev,
                                int64_t* __restrict__ out) {
  const uint32_t n = *n_dev;
  for (uint32_t i = blockIdx.x * blockDim.x + threadIdx.x; i < n; i += gridDim.x * blockDim.x)
    out[i] = (int64_t)a[i] - (int64_t)b[i];
}

template <typename V>
__global__ void groupby_sum_t_kernel(const int32_t* __restrict__ key, const V* __restrict__ val,
                                     const uint32_t* n_dev, unsigned long long* res) {
  const uint32_t n = *n_dev;
  for (uint32_t i = blockIdx.x * blockDim.x + threadIdx.x; i < n; i += gridDim.x * blockDim.x)
    atomicAdd(res + key[i], (unsigned long long)(long long)val[i]);
}

__global__ void scrub_l2_kernel(uint4* p, size_t n, uint32_t seed) {
  for (size_t i = blockIdx.x * (size_t)blockDim.x + threadIdx.x; i < n; i += (size_t)gridDim.x * blockDim.x)
    p[i] = make_uint4(seed, seed ^ 1u, seed ^ 2u, seed ^ 3u);
}

__global__ void noop_kernel() {}

static float measure_gap(cudaStream_t s) {
  cudaEvent_t a, b;
  CK(cudaEventCreate(&a));
  CK(cudaEventCreate(&b));
  std::vector<float> ts;
  for (int r = 0; r < 60; ++r) {
    CK(cudaStreamSynchronize(s));
    CK(cudaEventRecord(a, s));
    noop_kernel<<<1, 1, 0, s>>>();
    CK(cudaEventRecord(b, s));
    CK(cudaStreamSynchronize(s));
    float ms = 0;
    CK(cudaEventElapsedTime(&ms, a, b));
    if (r >= 5) ts.push_back(ms);
  }
  std::sort(ts.begin(), ts.end());
  CK(cudaEventDestroy(a));
  CK(cudaEventDestroy(b));
  return ts[ts.size() / 2];
}

struct Ctx {
  std::string dir;
  int reps = 25;
  cudaStream_t s = 0;
  Ops o;
  uint4* scrub = nullptr;
  size_t scrub16 = (256ull << 20) / 16;  // 256 MB L2 scrub
  uint32_t* cnt = nullptr;
  unsigned long long* dsum = nullptr;
  int64_t* gres = nullptr;
  size_t gres_cap = 600000;
  std::map<std::string, std::vector<long long>> K;
  std::map<std::string, void*> bufs;
  cudaEvent_t ea, eb;

  void init(const std::string& d, int r) {
    dir = d;
    reps = r;
    cudaDeviceProp prop;
    CK(cudaGetDeviceProperties(&prop, 0));
    o.sms = prop.multiProcessorCount;
    CK(cudaMalloc(&scrub, scrub16 * 16));
    CK(cudaMalloc(&cnt, 64));
    CK(cudaMalloc(&dsum, 64));
    CK(cudaMalloc(&gres, gres_cap * sizeof(int64_t)));
    CK(cudaEventCreate(&ea));
    CK(cudaEventCreate(&eb));
    std::ifstream f(dir + "/consts.txt");
    if (!f) { fprintf(stderr, "missing %s/consts.txt\n", dir.c_str()); exit(2); }
    std::string line;
    while (std::getline(f, line)) {
      if (line.empty()) continue;
      std::istringstream ss(line);
      std::string name;
      int m;
      ss >> name >> m;
      auto& v = K[name];
      v.resize(m);
      for (int i = 0; i < m; ++i) ss >> v[i];
    }
  }

  long long k(const std::string& name, int idx = 0) {
    auto it = K.find(name);
    if (it == K.end()) { fprintf(stderr, "missing const %s\n", name.c_str()); exit(2); }
    return it->second[idx];
  }

  template <typename T>
  T* col(const std::string& name, size_t n) {
    if (bufs.count(name)) return (T*)bufs[name];
    std::string path = dir + "/" + name + ".bin";
    FILE* f = fopen(path.c_str(), "rb");
    if (!f) { fprintf(stderr, "missing %s\n", path.c_str()); exit(2); }
    std::vector<T> h(n);
    size_t rd = fread(h.data(), sizeof(T), n, f);
    fclose(f);
    if (rd != n) { fprintf(stderr, "short read %s: %zu != %zu\n", path.c_str(), rd, n); exit(2); }
    T* d = nullptr;
    CK(cudaMalloc(&d, n * sizeof(T)));
    CK(cudaMemcpy(d, h.data(), n * sizeof(T), cudaMemcpyHostToDevice));
    bufs[name] = d;
    return d;
  }

  template <typename T>
  T* buf(const std::string& name, size_t n) {
    if (bufs.count(name)) return (T*)bufs[name];
    T* d = nullptr;
    CK(cudaMalloc(&d, n * sizeof(T)));
    bufs[name] = d;
    return d;
  }

  uint32_t* load_bank(int q, size_t n) {
    size_t nw = (n + 31) / 32;
    return col<uint32_t>("bank_q" + std::to_string(q), nw);
  }

  bool bank_match(int q, const uint32_t* d, size_t n) {
    size_t nw = (n + 31) / 32;
    const uint32_t* b = load_bank(q, n);
    std::vector<uint32_t> ha(nw), hb(nw);
    CK(cudaMemcpy(ha.data(), d, nw * 4, cudaMemcpyDeviceToHost));
    CK(cudaMemcpy(hb.data(), b, nw * 4, cudaMemcpyDeviceToHost));
    if (n % 32) {
      uint32_t mask = (1u << (n % 32)) - 1u;
      ha.back() &= mask;
      hb.back() &= mask;
    }
    return ha == hb;
  }

  template <typename F>
  float bench(F&& fn) {
    std::vector<float> ts;
    ts.reserve(reps);
    for (int r = 0; r <= reps; ++r) {
      scrub_l2_kernel<<<o.sms * 8, 256, 0, s>>>(scrub, scrub16, (uint32_t)r * 1315423911u);
      CK(cudaEventRecord(ea, s));
      fn();
      CK(cudaEventRecord(eb, s));
      CK(cudaStreamSynchronize(s));
      float ms = 0;
      CK(cudaEventElapsedTime(&ms, ea, eb));
      if (r > 0) ts.push_back(ms);
    }
    std::sort(ts.begin(), ts.end());
    return ts[ts.size() / 2];
  }

  void sub_wide(const int32_t* a, const int32_t* b, const uint32_t* n_dev, int64_t* out) {
    sub_wide_kernel<int32_t, int32_t><<<o.sms * 8, 256, 0, s>>>(a, b, n_dev, out);
  }

  template <typename V>
  void groupby_sum_t(const int32_t* key, const V* val, const uint32_t* n_dev, int64_t* res, uint32_t G) {
    CK(cudaMemsetAsync(res, 0, (size_t)G * 8, s));
    groupby_sum_t_kernel<V><<<o.sms * 8, 256, 0, s>>>(key, val, n_dev, reinterpret_cast<unsigned long long*>(res));
  }

  bool check_scalar(int q) {
    unsigned long long got = 0;
    CK(cudaMemcpy(&got, dsum, 8, cudaMemcpyDeviceToHost));
    long long want = k("ref_q" + std::to_string(q) + "_sum");
    if ((long long)got != want) {
      fprintf(stderr, "Q%d scalar MISMATCH: got %lld want %lld\n", q, (long long)got, want);
      return false;
    }
    return true;
  }

  bool check_groups(int q, uint32_t G) {
    std::vector<int64_t> h(G);
    CK(cudaMemcpy(h.data(), gres, (size_t)G * 8, cudaMemcpyDeviceToHost));
    std::vector<long long> nz;
    long long tot = 0;
    for (uint32_t i = 0; i < G; ++i) {
      if (h[i] != 0) { nz.push_back(h[i]); tot += h[i]; }
    }
    std::sort(nz.begin(), nz.end());
    auto& want = K["ref_q" + std::to_string(q) + "_vals"];
    if (nz != want) {
      fprintf(stderr, "Q%d group MISMATCH: nrows=%zu (want %zu) sum=%lld (want %lld)\n",
              q, nz.size(), want.size(), tot, k("ref_q" + std::to_string(q) + "_sum"));
      return false;
    }
    return true;
  }
};

int main(int argc, char** argv) {
  if (argc < 4) { fprintf(stderr, "usage: ssb_bench <cache_dir> <out_csv> <reps>\n"); return 2; }
  Ctx X;
  X.init(argv[1], std::atoi(argv[3]));
  FILE* csv = fopen(argv[2], "w");
  fprintf(csv, "query,variant,total_ms,result_ok,bm_match,note\n");

  const size_t N = (size_t)X.k("N");
  const size_t NC = (size_t)X.k("NC");
  const size_t NS = (size_t)X.k("NS");
  const size_t NP = (size_t)X.k("NP");
  const size_t ND = (size_t)X.k("ND");
  const size_t NW = (N + 31) / 32;

  float gap = measure_gap(X.s);
  fprintf(csv, "ALL,gap,%.4f,1,1,one host hand-off\n", gap);
  printf("hand-off gap %.4f ms\n", gap);

  // Columns on GPU (same renumbered/encoded layout as PIM!)
  auto lo_ck = X.col<int32_t>("lo_custkey", N);
  auto lo_pk = X.col<int32_t>("lo_partkey", N);
  auto lo_sk = X.col<int32_t>("lo_suppkey", N);
  auto lo_od = X.col<int16_t>("lo_orderdate", N);
  auto lo_qty = X.col<int8_t>("lo_quantity", N);
  auto lo_ep = X.col<int32_t>("lo_extendedprice", N);
  auto lo_disc = X.col<int8_t>("lo_discount", N);
  auto lo_rev = X.col<int32_t>("lo_revenue", N);
  auto lo_sc = X.col<int32_t>("lo_supplycost", N);

  auto d_yr = X.col<int8_t>("d_year_idx", ND);
  auto c_nat = X.col<int16_t>("c_nation", NC);
  auto c_cit = X.col<int16_t>("c_city", NC);
  auto s_nat = X.col<int16_t>("s_nation", NS);
  auto s_cit = X.col<int16_t>("s_city", NS);
  auto p_cat = X.col<int16_t>("p_category", NP);
  auto p_br = X.col<int16_t>("p_brand1", NP);

  // Scratch buffers
  auto m0 = X.buf<uint32_t>("m0", NW);
  auto m1 = X.buf<uint32_t>("m1", NW);
  auto ix0 = X.buf<uint32_t>("ix0", N);
  auto ix1 = X.buf<uint32_t>("ix1", N);
  auto ix2 = X.buf<uint32_t>("ix2", N);
  auto t32a = X.buf<int32_t>("t32a", N);
  auto t32b = X.buf<int32_t>("t32b", N);
  auto t32c = X.buf<int32_t>("t32c", N);
  auto t32d = X.buf<int32_t>("t32d", N);
  auto t32e = X.buf<int32_t>("t32e", N);
  auto t16a = X.buf<int16_t>("t16a", N);
  auto t16b = X.buf<int16_t>("t16b", N);
  auto t16c = X.buf<int16_t>("t16c", N);
  auto t8a = X.buf<int8_t>("t8a", N);
  auto t8b = X.buf<int8_t>("t8b", N);
  auto t64 = X.buf<int64_t>("t64", N);
  uint32_t *c0 = X.cnt, *c1 = X.cnt + 1, *c2 = X.cnt + 2;

  bool all_ok = true;
  auto rec = [&](int q, const char* var, float ms, bool ok, bool bm_ok, const char* note = "") {
    all_ok &= ok && bm_ok;
    fprintf(csv, "Q%d,%s,%.4f,%d,%d,%s\n", q, var, ms, ok ? 1 : 0, bm_ok ? 1 : 0, note);
    printf("Q%-2d %-14s %7.4f ms  ok=%d bm=%d  %s\n", q, var, ms, ok ? 1 : 0, bm_ok ? 1 : 0, note);
  };

  // ================================================================ Flight 1 (Q11, Q12, Q13)
  for (int q : {11, 12, 13}) {
    std::string p = "q" + std::to_string(q);
    int16_t dlo = (int16_t)X.k(p + ".d", 0), dhi = (int16_t)X.k(p + ".d", 1);
    int8_t clo = (int8_t)X.k(p + ".disc", 0), chi = (int8_t)X.k(p + ".disc", 1);
    int8_t qlo = (int8_t)X.k(p + ".qty", 0), qhi = (int8_t)X.k(p + ".qty", 1);
    auto bank_bm = X.load_bank(q, N);

    auto rem_f1 = [&](const uint32_t* ix, uint32_t* cn) {
      X.o.gather<int32_t>(lo_ep, ix, cn, t32a);
      X.o.gather<int8_t>(lo_disc, ix, cn, t8a);
      X.o.mul_wide<int32_t, int8_t>(t32a, t8a, cn, t64);
      X.o.reduce_sum(t64, cn, X.dsum);
    };

    // Plan A: bitmask all 3, select, gather
    float tA = X.bench([&]() {
      X.o.cmp_mask<int16_t>(lo_od, N, nullptr, dlo, dhi, SET, m0);
      X.o.cmp_mask<int8_t>(lo_disc, N, nullptr, clo, chi, AND, m0);
      X.o.cmp_mask<int8_t>(lo_qty, N, nullptr, qlo, qhi, AND, m0);
      X.o.select_mask(m0, N, nullptr, ix0, c0);
      rem_f1(ix0, c0);
    });
    rec(q, "base_A", tA, X.check_scalar(q), X.bank_match(q, m0, N), "bitmask all 3");

    // Plan B: orderdate first (most selective), gather disc & qty, filter, gather ep
    float tB = X.bench([&]() {
      X.o.cmp_mask<int16_t>(lo_od, N, nullptr, dlo, dhi, SET, m0);
      X.o.select_mask(m0, N, nullptr, ix0, c0);
      X.o.gather<int8_t>(lo_disc, ix0, c0, t8a);
      X.o.gather<int8_t>(lo_qty, ix0, c0, t8b);
      X.o.cmp_mask<int8_t>(t8a, N, c0, clo, chi, SET, m1);
      X.o.cmp_mask<int8_t>(t8b, N, c0, qlo, qhi, AND, m1);
      X.o.select_mask(m1, N, c0, ix1, c1);
      X.o.gather<uint32_t>(ix0, ix1, c1, ix2);
      X.o.gather<int8_t>(t8a, ix1, c1, t8b);
      X.o.gather<int32_t>(lo_ep, ix2, c1, t32a);
      X.o.mul_wide<int32_t, int8_t>(t32a, t8b, c1, t64);
      X.o.reduce_sum(t64, c1, X.dsum);
    });
    rec(q, "base_B_date", tB, X.check_scalar(q), true, "date first");

    // PIM remainder (from bank bitmap)
    float tP = X.bench([&]() {
      X.o.select_mask(bank_bm, N, nullptr, ix0, c0);
      rem_f1(ix0, c0);
    });
    rec(q, "pim_rem", tP, X.check_scalar(q), true, "from bank bitmap");
  }

  // ================================================================ Flight 2 (Q21, Q22, Q23)
  for (int q : {21, 22, 23}) {
    std::string p = "q" + std::to_string(q);
    int32_t plo = (int32_t)X.k(p + ".p", 0), phi = (int32_t)X.k(p + ".p", 1);
    int32_t slo = (int32_t)X.k(p + ".s", 0), shi = (int32_t)X.k(p + ".s", 1);
    auto bank_bm = X.load_bank(q, N);
    const uint32_t G = 8 * 1000;

    auto rem_f2 = [&](const uint32_t* ix, uint32_t* cn) {
      X.o.gather<int16_t>(lo_od, ix, cn, t16a);
      X.o.gather<int32_t>(lo_pk, ix, cn, t32a);
      X.o.gather<int32_t>(lo_rev, ix, cn, t32b);
      X.o.affine_const<int16_t, int32_t>(t16a, 1, 0, cn, N, t32c);
      X.o.gather<int8_t>(d_yr, (const uint32_t*)t32c, cn, t8a);
      X.o.gather<int16_t>(p_br, (const uint32_t*)t32a, cn, t16b);
      X.o.key_pack<int8_t, int16_t>(t8a, t16b, 1000, cn, t32d, N);
      X.groupby_sum_t<int32_t>(t32d, t32b, cn, X.gres, G);
    };

    float tA = X.bench([&]() {
      X.o.cmp_mask<int32_t>(lo_pk, N, nullptr, plo, phi, SET, m0);
      X.o.cmp_mask<int32_t>(lo_sk, N, nullptr, slo, shi, AND, m0);
      X.o.select_mask(m0, N, nullptr, ix0, c0);
      rem_f2(ix0, c0);
    });
    rec(q, "base_A", tA, X.check_groups(q, G), X.bank_match(q, m0, N), "bitmask both");

    // Plan B: selective partkey first
    float tB = X.bench([&]() {
      X.o.cmp_mask<int32_t>(lo_pk, N, nullptr, plo, phi, SET, m0);
      X.o.select_mask(m0, N, nullptr, ix0, c0);
      X.o.gather<int32_t>(lo_sk, ix0, c0, t32a);
      X.o.cmp_mask<int32_t>(t32a, N, c0, slo, shi, SET, m1);
      X.o.select_mask(m1, N, c0, ix1, c1);
      X.o.gather<uint32_t>(ix0, ix1, c1, ix2);
      rem_f2(ix2, c1);
    });
    rec(q, "base_B_part", tB, X.check_groups(q, G), true, "partkey first");

    float tP = X.bench([&]() {
      X.o.select_mask(bank_bm, N, nullptr, ix0, c0);
      rem_f2(ix0, c0);
    });
    rec(q, "pim_rem", tP, X.check_groups(q, G), true, "from bank bitmap");
  }

  // ================================================================ Flight 3 (Q31, Q32, Q33, Q34)
  for (int q : {31, 32, 33, 34}) {
    std::string p = "q" + std::to_string(q);
    bool two_ranges = (q == 33 || q == 34);
    int32_t c1lo = (int32_t)X.k(p + ".c", 0), c1hi = (int32_t)X.k(p + ".c", 1);
    int32_t c2lo = two_ranges ? (int32_t)X.k(p + ".c", 2) : 0, c2hi = two_ranges ? (int32_t)X.k(p + ".c", 3) : -1;
    int32_t s1lo = (int32_t)X.k(p + ".s", 0), s1hi = (int32_t)X.k(p + ".s", 1);
    int32_t s2lo = two_ranges ? (int32_t)X.k(p + ".s", 2) : 0, s2hi = two_ranges ? (int32_t)X.k(p + ".s", 3) : -1;
    int16_t dlo = (int16_t)X.k(p + ".d", 0), dhi = (int16_t)X.k(p + ".d", 1);
    auto bank_bm = X.load_bank(q, N);
    const bool by_nation = (q == 31);
    const int32_t D_geo = by_nation ? 25 : 250;
    const uint32_t G = (uint32_t)(8 * D_geo * D_geo);

    auto rem_f3 = [&](const uint32_t* ix, uint32_t* cn) {
      X.o.gather<int32_t>(lo_ck, ix, cn, t32a);
      X.o.gather<int32_t>(lo_sk, ix, cn, t32b);
      X.o.gather<int16_t>(lo_od, ix, cn, t16a);
      X.o.gather<int32_t>(lo_rev, ix, cn, t32c);
      X.o.gather<int16_t>(by_nation ? c_nat : c_cit, (const uint32_t*)t32a, cn, t16b);
      X.o.gather<int16_t>(by_nation ? s_nat : s_cit, (const uint32_t*)t32b, cn, t16c);
      X.o.affine_const<int16_t, int32_t>(t16a, 1, 0, cn, N, t32d);
      X.o.gather<int8_t>(d_yr, (const uint32_t*)t32d, cn, t8a);
      X.o.key_pack<int8_t, int16_t>(t8a, t16b, D_geo, cn, t32d, N);
      X.o.key_pack<int32_t, int16_t>(t32d, t16c, D_geo, cn, t32e, N);
      X.groupby_sum_t<int32_t>(t32e, t32c, cn, X.gres, G);
    };

    // Plan A: bitmask all
    float tA = X.bench([&]() {
      X.o.cmp_mask<int32_t>(lo_ck, N, nullptr, c1lo, c1hi, SET, m0);
      if (two_ranges) X.o.cmp_mask<int32_t>(lo_ck, N, nullptr, c2lo, c2hi, OR, m0);
      if (two_ranges) {
        X.o.cmp_mask<int32_t>(lo_sk, N, nullptr, s1lo, s1hi, SET, m1);
        X.o.cmp_mask<int32_t>(lo_sk, N, nullptr, s2lo, s2hi, OR, m1);
        X.o.mask_logic(m0, m1, N, nullptr, AND, m0);
      } else {
        X.o.cmp_mask<int32_t>(lo_sk, N, nullptr, s1lo, s1hi, AND, m0);
      }
      X.o.cmp_mask<int16_t>(lo_od, N, nullptr, dlo, dhi, AND, m0);
      X.o.select_mask(m0, N, nullptr, ix0, c0);
      rem_f3(ix0, c0);
    });
    rec(q, "base_A", tA, X.check_groups(q, G), X.bank_match(q, m0, N), "bitmask all");

    // Plan B: custkey first (selective), then gather suppkey + orderdate
    float tBc = X.bench([&]() {
      X.o.cmp_mask<int32_t>(lo_ck, N, nullptr, c1lo, c1hi, SET, m0);
      if (two_ranges) X.o.cmp_mask<int32_t>(lo_ck, N, nullptr, c2lo, c2hi, OR, m0);
      X.o.select_mask(m0, N, nullptr, ix0, c0);
      X.o.gather<int32_t>(lo_sk, ix0, c0, t32a);
      X.o.cmp_mask<int32_t>(t32a, N, c0, s1lo, s1hi, SET, m1);
      if (two_ranges) X.o.cmp_mask<int32_t>(t32a, N, c0, s2lo, s2hi, OR, m1);
      X.o.gather<int16_t>(lo_od, ix0, c0, t16a);
      X.o.cmp_mask<int16_t>(t16a, N, c0, dlo, dhi, AND, m1);
      X.o.select_mask(m1, N, c0, ix1, c1);
      X.o.gather<uint32_t>(ix0, ix1, c1, ix2);
      rem_f3(ix2, c1);
    });
    rec(q, "base_B_cust", tBc, X.check_groups(q, G), true, "custkey first");

    // Plan B2 for Q34 (Dec1997 is 1.2% on 16-bit orderdate = 120 MB!)
    if (q == 34) {
      float tBd = X.bench([&]() {
        X.o.cmp_mask<int16_t>(lo_od, N, nullptr, dlo, dhi, SET, m0);
        X.o.select_mask(m0, N, nullptr, ix0, c0);
        X.o.gather<int32_t>(lo_ck, ix0, c0, t32a);
        X.o.cmp_mask<int32_t>(t32a, N, c0, c1lo, c1hi, SET, m1);
        X.o.cmp_mask<int32_t>(t32a, N, c0, c2lo, c2hi, OR, m1);
        X.o.select_mask(m1, N, c0, ix1, c1);
        X.o.gather<uint32_t>(ix0, ix1, c1, ix2);
        X.o.gather<int32_t>(lo_sk, ix2, c1, t32b);
        X.o.cmp_mask<int32_t>(t32b, N, c1, s1lo, s1hi, SET, m0);
        X.o.cmp_mask<int32_t>(t32b, N, c1, s2lo, s2hi, OR, m0);
        X.o.select_mask(m0, N, c1, ix1, c2);
        X.o.gather<uint32_t>(ix2, ix1, c2, ix0);
        rem_f3(ix0, c2);
      });
      rec(q, "base_B_date", tBd, X.check_groups(q, G), true, "date first (120 MB)");
    }

    float tP = X.bench([&]() {
      X.o.select_mask(bank_bm, N, nullptr, ix0, c0);
      rem_f3(ix0, c0);
    });
    rec(q, "pim_rem", tP, X.check_groups(q, G), true, "from bank bitmap");
  }

  // ================================================================ Flight 4 (Q41, Q42, Q43)
  for (int q : {41, 42, 43}) {
    std::string p = "q" + std::to_string(q);
    int32_t clo = (int32_t)X.k(p + ".c", 0), chi = (int32_t)X.k(p + ".c", 1);
    int32_t slo = (int32_t)X.k(p + ".s", 0), shi = (int32_t)X.k(p + ".s", 1);
    int32_t plo = (int32_t)X.k(p + ".p", 0), phi = (int32_t)X.k(p + ".p", 1);
    bool has_d = (q == 42 || q == 43);
    int16_t dlo = has_d ? (int16_t)X.k(p + ".d", 0) : 0, dhi = has_d ? (int16_t)X.k(p + ".d", 1) : 0;
    auto bank_bm = X.load_bank(q, N);
    // Group domains: Q41 (8*25), Q42 (8*25*25), Q43 (8*250*1000? no, 8*250*1000=2M -> pack s_city(250)*p_brand(1000)?
    // Actually for Q43, s_nation=US has 10 cities & p_category=MFGR#14 has 40 brands, or we can size gres to 2M or use 8*250*40?
    // Keep it 100% general without query-specific domain compaction: allocate gres for 2,000,000 if q==43!)
    uint32_t G = (q == 41) ? (8 * 25) : ((q == 42) ? (8 * 25 * 25) : (8 * 250 * 1000));
    int64_t* gres_use = (G <= X.gres_cap) ? X.gres : X.buf<int64_t>("gres_big", G);

    auto rem_f4 = [&](const uint32_t* ix, uint32_t* cn) {
      X.o.gather<int16_t>(lo_od, ix, cn, t16a);
      X.o.gather<int32_t>(lo_rev, ix, cn, t32a);
      X.o.gather<int32_t>(lo_sc, ix, cn, t32b);
      X.sub_wide(t32a, t32b, cn, t64);
      X.o.affine_const<int16_t, int32_t>(t16a, 1, 0, cn, N, t32c);
      X.o.gather<int8_t>(d_yr, (const uint32_t*)t32c, cn, t8a);
      if (q == 41) {
        X.o.gather<int32_t>(lo_ck, ix, cn, t32d);
        X.o.gather<int16_t>(c_nat, (const uint32_t*)t32d, cn, t16b);
        X.o.key_pack<int8_t, int16_t>(t8a, t16b, 25, cn, t32e, N);
      } else if (q == 42) {
        X.o.gather<int32_t>(lo_sk, ix, cn, t32d);
        X.o.gather<int32_t>(lo_pk, ix, cn, t32c);
        X.o.gather<int16_t>(s_nat, (const uint32_t*)t32d, cn, t16b);
        X.o.gather<int16_t>(p_cat, (const uint32_t*)t32c, cn, t16c);
        X.o.key_pack<int8_t, int16_t>(t8a, t16b, 25, cn, t32d, N);
        X.o.key_pack<int32_t, int16_t>(t32d, t16c, 25, cn, t32e, N);
      } else {
        X.o.gather<int32_t>(lo_sk, ix, cn, t32d);
        X.o.gather<int32_t>(lo_pk, ix, cn, t32c);
        X.o.gather<int16_t>(s_cit, (const uint32_t*)t32d, cn, t16b);
        X.o.gather<int16_t>(p_br, (const uint32_t*)t32c, cn, t16c);
        X.o.key_pack<int8_t, int16_t>(t8a, t16b, 250, cn, t32d, N);
        X.o.key_pack<int32_t, int16_t>(t32d, t16c, 1000, cn, t32e, N);
      }
      X.groupby_sum_t<int64_t>(t32e, t64, cn, gres_use, G);
    };

    auto check_f4 = [&]() {
      std::vector<int64_t> h(G);
      CK(cudaMemcpy(h.data(), gres_use, (size_t)G * 8, cudaMemcpyDeviceToHost));
      std::vector<long long> nz;
      long long tot = 0;
      for (uint32_t i = 0; i < G; ++i) if (h[i] != 0) { nz.push_back(h[i]); tot += h[i]; }
      std::sort(nz.begin(), nz.end());
      auto& want = X.K["ref_q" + std::to_string(q) + "_vals"];
      if (nz != want) {
        fprintf(stderr, "Q%d group MISMATCH: nrows=%zu (want %zu) sum=%lld (want %lld)\n",
                q, nz.size(), want.size(), tot, X.k("ref_q" + std::to_string(q) + "_sum"));
        return false;
      }
      return true;
    };

    // Plan A: bitmask all
    float tA = X.bench([&]() {
      X.o.cmp_mask<int32_t>(lo_ck, N, nullptr, clo, chi, SET, m0);
      X.o.cmp_mask<int32_t>(lo_sk, N, nullptr, slo, shi, AND, m0);
      X.o.cmp_mask<int32_t>(lo_pk, N, nullptr, plo, phi, AND, m0);
      if (has_d) X.o.cmp_mask<int16_t>(lo_od, N, nullptr, dlo, dhi, AND, m0);
      X.o.select_mask(m0, N, nullptr, ix0, c0);
      rem_f4(ix0, c0);
    });
    rec(q, "base_A", tA, check_f4(), X.bank_match(q, m0, N), "bitmask all");

    // Plan B1: most selective key first (suppkey for Q43 = 4%, custkey for Q41/42 = 20%)
    float tBk = X.bench([&]() {
      if (q == 43) {
        X.o.cmp_mask<int32_t>(lo_sk, N, nullptr, slo, shi, SET, m0);
        X.o.select_mask(m0, N, nullptr, ix0, c0);
        X.o.gather<int32_t>(lo_pk, ix0, c0, t32a);
        X.o.cmp_mask<int32_t>(t32a, N, c0, plo, phi, SET, m1);
        X.o.select_mask(m1, N, c0, ix1, c1);
        X.o.gather<uint32_t>(ix0, ix1, c1, ix2);
        X.o.gather<int32_t>(lo_ck, ix2, c1, t32a);
        X.o.gather<int16_t>(lo_od, ix2, c1, t16a);
        X.o.cmp_mask<int32_t>(t32a, N, c1, clo, chi, SET, m0);
        X.o.cmp_mask<int16_t>(t16a, N, c1, dlo, dhi, AND, m0);
        X.o.select_mask(m0, N, c1, ix1, c2);
        X.o.gather<uint32_t>(ix2, ix1, c2, ix0);
        rem_f4(ix0, c2);
      } else {
        X.o.cmp_mask<int32_t>(lo_ck, N, nullptr, clo, chi, SET, m0);
        X.o.select_mask(m0, N, nullptr, ix0, c0);
        X.o.gather<int32_t>(lo_sk, ix0, c0, t32a);
        X.o.cmp_mask<int32_t>(t32a, N, c0, slo, shi, SET, m1);
        X.o.select_mask(m1, N, c0, ix1, c1);
        X.o.gather<uint32_t>(ix0, ix1, c1, ix2);
        X.o.gather<int32_t>(lo_pk, ix2, c1, t32a);
        X.o.cmp_mask<int32_t>(t32a, N, c1, plo, phi, SET, m0);
        if (has_d) {
          X.o.gather<int16_t>(lo_od, ix2, c1, t16a);
          X.o.cmp_mask<int16_t>(t16a, N, c1, dlo, dhi, AND, m0);
        }
        X.o.select_mask(m0, N, c1, ix1, c2);
        X.o.gather<uint32_t>(ix2, ix1, c2, ix0);
        rem_f4(ix0, c2);
      }
    });
    rec(q, "base_B_sel", tBk, check_f4(), true, "selective key first");

    // Plan B2: narrowest column (orderdate, 120 MB) first for Q42/Q43
    if (has_d) {
      float tBd = X.bench([&]() {
        X.o.cmp_mask<int16_t>(lo_od, N, nullptr, dlo, dhi, SET, m0);
        X.o.select_mask(m0, N, nullptr, ix0, c0);
        X.o.gather<int32_t>(lo_sk, ix0, c0, t32a);
        X.o.cmp_mask<int32_t>(t32a, N, c0, slo, shi, SET, m1);
        X.o.select_mask(m1, N, c0, ix1, c1);
        X.o.gather<uint32_t>(ix0, ix1, c1, ix2);
        X.o.gather<int32_t>(lo_pk, ix2, c1, t32a);
        X.o.gather<int32_t>(lo_ck, ix2, c1, t32b);
        X.o.cmp_mask<int32_t>(t32a, N, c1, plo, phi, SET, m0);
        X.o.cmp_mask<int32_t>(t32b, N, c1, clo, chi, AND, m0);
        X.o.select_mask(m0, N, c1, ix1, c2);
        X.o.gather<uint32_t>(ix2, ix1, c2, ix0);
        rem_f4(ix0, c2);
      });
      rec(q, "base_B_date", tBd, check_f4(), true, "orderdate first (120 MB)");
    }

    float tP = X.bench([&]() {
      X.o.select_mask(bank_bm, N, nullptr, ix0, c0);
      rem_f4(ix0, c0);
    });
    rec(q, "pim_rem", tP, check_f4(), true, "from bank bitmap");
  }

  fclose(csv);
  printf("%s\n", all_ok ? "ALL 13 SSB QUERIES MATCH DUCKDB AND BANK BITMAPS" : "SOME CHECK FAILED");
  return all_ok ? 0 : 1;
}
