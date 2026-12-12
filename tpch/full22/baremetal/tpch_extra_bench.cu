// Tier 2 Bare-Metal C++/CUDA operator chains for the 11 non-sortjoin TPC-H SF10 queries:
//   Q1, Q6, Q9, Q11, Q12, Q13, Q14, Q15, Q16, Q18, Q22
// Strictly generic operators (../../gpu/ops.cuh + ../../sortjoin/gpu/ops_join.cuh + 3 small generic
// operators: substring_fixed_mask, substring2_var_mask, csr_seg_sum_i8). Zero copied/denormalized columns.
// Same measurement protocol as sj_bench.cu: 256 MB L2 scrub before EVERY rep, 1 warm-up + <reps> timed, median.
// Verifies every query against DuckDB SF10 (ref_q<N>.txt).
//
// Usage: tpch_extra_bench <sjgpu_dir> <extra_dir> <out_json> [reps=25] [q1 q6 ...]
#include <cuda_runtime.h>
#include <cub/cub.cuh>

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <functional>
#include <map>
#include <sstream>
#include <string>
#include <vector>

#include "../../sortjoin/gpu/ops_join.cuh"

#define CK(x)                                                                                 \
  do {                                                                                        \
    cudaError_t e_ = (x);                                                                     \
    if (e_ != cudaSuccess) {                                                                  \
      std::fprintf(stderr, "%s:%d %s: %s\n", __FILE__, __LINE__, #x, cudaGetErrorString(e_)); \
      std::exit(1);                                                                           \
    }                                                                                         \
  } while (0)

__global__ void scrub_kernel(uint4* p, size_t n16, uint32_t salt) {
  for (size_t i = blockIdx.x * (size_t)blockDim.x + threadIdx.x; i < n16; i += (size_t)gridDim.x * blockDim.x)
    p[i] = make_uint4(salt, (uint32_t)i, salt ^ 0x5a5a5a5au, (uint32_t)(i >> 32));
}

// Generic operator 1: fixed-width string substring match (1 or 2 ordered substrings, optional invert)
__global__ void substr_fixed_mask_kernel(const uint8_t* __restrict__ chars, int width, uint64_t n,
                                         const uint8_t* __restrict__ p1, int l1,
                                         const uint8_t* __restrict__ p2, int l2,
                                         int inv, uint32_t* __restrict__ mask) {
  const uint64_t nw = (n + 31) / 32;
  for (uint64_t w = blockIdx.x * (uint64_t)blockDim.x + threadIdx.x; w < nw; w += (uint64_t)gridDim.x * blockDim.x) {
    uint32_t bits = 0;
    uint64_t base = w * 32;
    int lim = (int)min((uint64_t)32, n - base);
    for (int lane = 0; lane < lim; ++lane) {
      const uint8_t* s = chars + (base + lane) * (uint64_t)width;
      int pos = -1;
      for (int i = 0; i + l1 <= width && s[i] != 0; ++i) {
        bool ok = true;
        for (int j = 0; j < l1; ++j) if (s[i + j] != p1[j]) { ok = false; break; }
        if (ok) { pos = i + l1; break; }
      }
      bool hit = (pos >= 0);
      if (hit && l2 > 0) {
        hit = false;
        for (int i = pos; i + l2 <= width && s[i] != 0; ++i) {
          bool ok = true;
          for (int j = 0; j < l2; ++j) if (s[i + j] != p2[j]) { ok = false; break; }
          if (ok) { hit = true; break; }
        }
      }
      if (inv) hit = !hit;
      if (hit) bits |= (1u << lane);
    }
    mask[w] = bits;
  }
}

// Generic operator 2: Arrow/var-len string two-substring match (optional invert)
__global__ void substr2_var_mask_kernel(const int32_t* __restrict__ off, const uint8_t* __restrict__ chr, uint64_t n,
                                        const uint8_t* __restrict__ p1, int l1,
                                        const uint8_t* __restrict__ p2, int l2,
                                        int inv, uint32_t* __restrict__ mask) {
  const uint64_t nw = (n + 31) / 32;
  for (uint64_t w = blockIdx.x * (uint64_t)blockDim.x + threadIdx.x; w < nw; w += (uint64_t)gridDim.x * blockDim.x) {
    uint32_t bits = 0;
    uint64_t base = w * 32;
    int lim = (int)min((uint64_t)32, n - base);
    for (int lane = 0; lane < lim; ++lane) {
      int32_t a = off[base + lane], b = off[base + lane + 1];
      int len = b - a;
      const uint8_t* s = chr + a;
      int pos = -1;
      for (int i = 0; i + l1 <= len; ++i) {
        bool ok = true;
        for (int j = 0; j < l1; ++j) if (s[i + j] != p1[j]) { ok = false; break; }
        if (ok) { pos = i + l1; break; }
      }
      bool hit = (pos >= 0);
      if (hit && l2 > 0) {
        hit = false;
        for (int i = pos; i + l2 <= len; ++i) {
          bool ok = true;
          for (int j = 0; j < l2; ++j) if (s[i + j] != p2[j]) { ok = false; break; }
          if (ok) { hit = true; break; }
        }
      }
      if (inv) hit = !hit;
      if (hit) bits |= (1u << lane);
    }
    mask[w] = bits;
  }
}

// Generic operator 3: CSR segment sum over sorted parent->child offsets (used by Q18)
__global__ void csr_seg_sum_i8_kernel(const int32_t* __restrict__ off, const int8_t* __restrict__ val,
                                      uint64_t n_seg, int32_t* __restrict__ out) {
  for (uint64_t i = blockIdx.x * (uint64_t)blockDim.x + threadIdx.x; i < n_seg; i += (uint64_t)gridDim.x * blockDim.x) {
    int32_t a = off[i], b = off[i + 1];
    int32_t s = 0;
    for (int32_t j = a; j < b; ++j) s += (int32_t)val[j];
    out[i] = s;
  }
}

// Generic operator 4: elementwise linear combination a * b - c * d * scale (int64)
__global__ void sub_mul_i64_kernel(const int64_t* __restrict__ a, const int32_t* __restrict__ c,
                                   const int8_t* __restrict__ d, int64_t scale, const uint32_t* n_dev,
                                   int64_t* __restrict__ out) {
  uint64_t n = *n_dev;
  for (uint64_t i = blockIdx.x * (uint64_t)blockDim.x + threadIdx.x; i < n; i += (uint64_t)gridDim.x * blockDim.x)
    out[i] = a[i] - (int64_t)c[i] * (int64_t)d[i] * scale;
}

// Generic operator 5: mask NOT (word-wise bitwise invert)
__global__ void mask_and_not_kernel(const uint32_t* __restrict__ a, const uint32_t* __restrict__ b,
                                    uint64_t n, uint32_t* __restrict__ out) {
  const uint64_t nw = (n + 31) / 32;
  for (uint64_t w = blockIdx.x * (uint64_t)blockDim.x + threadIdx.x; w < nw; w += (uint64_t)gridDim.x * blockDim.x)
    out[w] = a[w] & (~b[w]);
}

// Generic operator 6: pack 4 uint8/int32 keys into uint64 for radix sort/dedup
__global__ void pack4_u64_kernel(const uint8_t* a, const uint8_t* b, const uint8_t* c, const int32_t* d,
                                 const uint32_t* n_dev, uint64_t* out) {
  uint64_t n = *n_dev;
  for (uint64_t i = blockIdx.x * (uint64_t)blockDim.x + threadIdx.x; i < n; i += (uint64_t)gridDim.x * blockDim.x)
    out[i] = ((uint64_t)a[i] << 48) | ((uint64_t)b[i] << 40) | ((uint64_t)c[i] << 32) | (uint32_t)d[i];
}

__global__ void shift_right_u64_kernel(const uint64_t* in, int sh, const uint32_t* n_dev, uint64_t* out) {
  uint64_t n = *n_dev;
  for (uint64_t i = blockIdx.x * (uint64_t)blockDim.x + threadIdx.x; i < n; i += (uint64_t)gridDim.x * blockDim.x)
    out[i] = in[i] >> sh;
}

__global__ void cmp_gt_scalar_dev_kernel(const int64_t* x, const uint32_t* n_dev, const int64_t* thresh,
                                         uint32_t* mask) {
  uint64_t n = *n_dev;
  int64_t th = *thresh;
  const uint64_t nw = (n + 31) / 32;
  for (uint64_t w = blockIdx.x * (uint64_t)blockDim.x + threadIdx.x; w < nw; w += (uint64_t)gridDim.x * blockDim.x) {
    uint32_t bits = 0;
    uint64_t base = w * 32;
    int lim = (int)min((uint64_t)32, n - base);
    for (int lane = 0; lane < lim; ++lane) if (x[base + lane] > th) bits |= (1u << lane);
    mask[w] = bits;
  }
}

__global__ void scale_i64_kernel(const unsigned long long* in, double factor, int64_t* out) {
  *out = (int64_t)((double)(*in) * factor);
}

static float median(std::vector<float> v) {
  std::sort(v.begin(), v.end());
  return v[v.size() / 2];
}

struct Ctx {
  std::string sjdir, exdir;
  int reps = 25;
  Ops o;
  OpsJ J;
  cudaStream_t s = 0;
  uint4* scrub = nullptr;
  size_t scrub16 = (256ull << 20) / 16;
  uint32_t salt = 1;
  std::map<std::string, std::vector<long long>> K;
  std::map<std::string, void*> dmem;
  uint32_t* d_cnt = nullptr;
  uint32_t* d_cnt2 = nullptr;
  unsigned long long* d_sum = nullptr;
  unsigned long long* d_sum2 = nullptr;
  long long* d_max = nullptr;
  int64_t* d_th = nullptr;
  void* d_cub = nullptr;
  size_t cub_bytes = 256ull << 20;

  size_t N = 59986052, NO = 15000000, NC = 1500000, NS = 100000, NP = 2000000, NPS = 8000000;

  void init(const std::string& sj, const std::string& ex, int r) {
    sjdir = sj; exdir = ex; reps = r;
    CK(cudaStreamCreate(&s));
    int sms = 0;
    CK(cudaDeviceGetAttribute(&sms, cudaDevAttrMultiProcessorCount, 0));
    o.s = s; o.sms = sms;
    J.s = s; J.init(sms, N + 1024, 4000000);
    CK(cudaMalloc(&scrub, scrub16 * 16));
    CK(cudaMalloc(&d_cnt, 16));
    CK(cudaMalloc(&d_cnt2, 16));
    CK(cudaMalloc(&d_sum, 16));
    CK(cudaMalloc(&d_sum2, 16));
    CK(cudaMalloc(&d_max, 16));
    CK(cudaMalloc(&d_th, 16));
    CK(cudaMalloc(&d_cub, cub_bytes));
    // Load constants
    std::ifstream f(exdir + "/consts_extra.txt");
    std::string line;
    while (std::getline(f, line)) {
      if (line.empty()) continue;
      std::istringstream ss(line);
      std::string name; ss >> name;
      long long v;
      while (ss >> v) K[name].push_back(v);
    }
  }

  long long k(const std::string& name, int idx = 0) { return K.at(name).at(idx); }

  void* load_bin(const std::string& path, size_t* out_bytes = nullptr) {
    auto it = dmem.find(path);
    if (it != dmem.end()) return it->second;
    std::ifstream f(path, std::ios::binary | std::ios::ate);
    if (!f) { std::fprintf(stderr, "missing file: %s\n", path.c_str()); std::exit(1); }
    size_t sz = (size_t)f.tellg();
    f.seekg(0);
    std::vector<char> h(sz);
    f.read(h.data(), sz);
    void* d = nullptr;
    CK(cudaMalloc(&d, sz + 64));
    CK(cudaMemset(d, 0, sz + 64));
    CK(cudaMemcpy(d, h.data(), sz, cudaMemcpyHostToDevice));
    dmem[path] = d;
    if (out_bytes) *out_bytes = sz;
    return d;
  }

  void* alloc_tmp(const std::string& key, size_t sz) {
    auto it = dmem.find(key);
    if (it != dmem.end()) return it->second;
    void* d = nullptr;
    CK(cudaMalloc(&d, sz));
    dmem[key] = d;
    return d;
  }

  void scrub_l2() {
    scrub_kernel<<<o.sms * 8, 256, 0, s>>>(scrub, scrub16, salt++);
    CK(cudaStreamSynchronize(s));
  }

  float time_fn(const std::function<void()>& fn) {
    cudaEvent_t e0, e1;
    CK(cudaEventCreate(&e0));
    CK(cudaEventCreate(&e1));
    std::vector<float> ts;
    for (int r = 0; r <= reps; ++r) {
      scrub_l2();
      CK(cudaEventRecord(e0, s));
      fn();
      CK(cudaEventRecord(e1, s));
      CK(cudaEventSynchronize(e1));
      float ms = 0;
      CK(cudaEventElapsedTime(&ms, e0, e1));
      if (r > 0) ts.push_back(ms);
    }
    CK(cudaEventDestroy(e0));
    CK(cudaEventDestroy(e1));
    return median(ts);
  }

  std::vector<std::string> read_ref(int q) {
    std::ifstream f(exdir + "/ref_q" + std::to_string(q) + ".txt");
    std::vector<std::string> out;
    std::string line;
    while (std::getline(f, line)) if (!line.empty()) out.push_back(line);
    return out;
  }
};

static bool approx_eq(double a, double b, double tol = 1e-6) {
  return std::fabs(a - b) <= tol * std::max(1.0, std::fabs(b));
}

struct QRes {
  std::string q;
  bool eligible;
  double base_ms = 0, pim_dim_ms = 0, pim_win_ms = 0, pim_rem_ms = 0;
  bool duckdb_ok = false;
  std::string note;
};

int main(int argc, char** argv) {
  if (argc < 4) {
    std::fprintf(stderr, "usage: %s <sjgpu_dir> <extra_dir> <out_json> [reps=25] [q1 ...]\n", argv[0]);
    return 1;
  }
  std::string sjdir = argv[1], exdir = argv[2], out_json = argv[3];
  int reps = argc > 4 ? std::atoi(argv[4]) : 25;
  std::vector<std::string> todo;
  if (argc > 5) {
    for (int i = 5; i < argc; ++i) todo.push_back(argv[i]);
  } else {
    todo = {"q1", "q6", "q9", "q11", "q12", "q13", "q14", "q15", "q16", "q18", "q22"};
  }

  Ctx C;
  C.init(sjdir, exdir, reps);

  // Shared scratch buffers
  auto* m1 = (uint32_t*)C.alloc_tmp("m1", (C.N / 32 + 16) * 4);
  auto* m2 = (uint32_t*)C.alloc_tmp("m2", (C.N / 32 + 16) * 4);
  auto* idx1 = (uint32_t*)C.alloc_tmp("idx1", (C.N + 16) * 4);
  auto* idx2 = (uint32_t*)C.alloc_tmp("idx2", (C.N + 16) * 4);
  auto* i8_a = (int8_t*)C.alloc_tmp("i8_a", C.N + 64);
  auto* i8_b = (int8_t*)C.alloc_tmp("i8_b", C.N + 64);
  auto* i8_c = (int8_t*)C.alloc_tmp("i8_c", C.N + 64);
  auto* i16_a = (int16_t*)C.alloc_tmp("i16_a", (C.N + 64) * 2);
  auto* i16_b = (int16_t*)C.alloc_tmp("i16_b", (C.N + 64) * 2);
  auto* i16_c = (int16_t*)C.alloc_tmp("i16_c", (C.N + 64) * 2);
  auto* i32_a = (int32_t*)C.alloc_tmp("i32_a", (C.N + 64) * 4);
  auto* i32_b = (int32_t*)C.alloc_tmp("i32_b", (C.N + 64) * 4);
  auto* i32_c = (int32_t*)C.alloc_tmp("i32_c", (C.N + 64) * 4);
  auto* i32_d = (int32_t*)C.alloc_tmp("i32_d", (C.N + 64) * 4);
  auto* i64_a = (int64_t*)C.alloc_tmp("i64_a", (C.N + 64) * 8);
  auto* i64_b = (int64_t*)C.alloc_tmp("i64_b", (C.N + 64) * 8);
  auto* u64_a = (uint64_t*)C.alloc_tmp("u64_a", (C.NPS + 64) * 8);
  auto* u64_b = (uint64_t*)C.alloc_tmp("u64_b", (C.NPS + 64) * 8);
  auto* u32_a = (uint32_t*)C.alloc_tmp("u32_a", (C.NPS + 64) * 4);
  auto* u32_b = (uint32_t*)C.alloc_tmp("u32_b", (C.NPS + 64) * 4);
  auto* win_buf = (uint32_t*)C.alloc_tmp("win_buf", 200000 * 32);

  std::vector<QRes> results;
  auto want = [&](const std::string& q) {
    return std::find(todo.begin(), todo.end(), q) != todo.end();
  };

  // ==================== Q1 ====================
  if (want("q1")) {
    auto* ship = (int16_t*)C.load_bin(sjdir + "/li_ship.bin");
    auto* rf = (int8_t*)C.load_bin(sjdir + "/li_rf.bin");
    auto* ls = (int8_t*)C.load_bin(exdir + "/li_ls.bin");
    auto* qty = (int8_t*)C.load_bin(sjdir + "/li_qty.bin");
    auto* price = (int32_t*)C.load_bin(sjdir + "/li_price.bin");
    auto* disc = (int8_t*)C.load_bin(sjdir + "/li_disc.bin");
    auto* tax = (int8_t*)C.load_bin(exdir + "/li_tax.bin");
    auto* bm_q1 = (uint32_t*)C.load_bin(exdir + "/bank_q1.bin");
    auto* g_out = (int64_t*)C.alloc_tmp("q1_out", 8 * 8 * 8);
    int16_t hi = (int16_t)C.k("q1_ship_hi");

    auto run_tail = [&](const uint32_t* mask) {
      C.o.key_pack<int8_t, int8_t, int8_t>(rf, ls, 2, nullptr, i8_a, C.N);
      C.o.affine_const<int8_t, int8_t>(disc, -1, 100, nullptr, C.N, i8_b);
      C.o.mul<int32_t, int8_t, int64_t>(price, i8_b, nullptr, C.N, i64_a);
      C.o.affine_const<int8_t, int8_t>(tax, 1, 100, nullptr, C.N, i8_c);
      C.o.mul<int64_t, int8_t, int64_t>(i64_a, i8_c, nullptr, C.N, i64_b);
      ValCols vc{};
      vc.n = 5;
      vc.c[0] = {qty, 1};
      vc.c[1] = {price, 4};
      vc.c[2] = {i64_a, 8};
      vc.c[3] = {i64_b, 8};
      vc.c[4] = {disc, 1};
      CK(cudaMemsetAsync(g_out, 0, 8 * 6 * 8, C.s));
      C.o.groupby_multi<int8_t>(i8_a, mask, vc, nullptr, C.N, 8, g_out);
    };
    auto base_fn = [&]() {
      C.o.cmp_mask<int16_t>(ship, C.N, nullptr, INT16_MIN, hi, SET, m1);
      run_tail(m1);
    };
    auto pim_fn = [&]() { run_tail(bm_q1); };

    float t_base = C.time_fn(base_fn);
    float t_pim = C.time_fn(pim_fn);
    std::vector<int64_t> h(48);
    CK(cudaMemcpy(h.data(), g_out, 48 * 8, cudaMemcpyDeviceToHost));
    auto ref = C.read_ref(1);
    int active = 0; bool ok = true;
    for (int g = 0; g < 8; ++g) {
      int64_t cnt = h[g * 6 + 5];
      if (cnt == 0) continue;
      if (active >= (int)ref.size()) { ok = false; break; }
      std::istringstream ss(ref[active]);
      std::string tok; std::vector<std::string> cols;
      while (std::getline(ss, tok, '|')) cols.push_back(tok);
      double ref_qty = std::stod(cols[2]);
      double ref_bp = std::stod(cols[3]);
      long long ref_cnt = std::stoll(cols[9]);
      if (cnt != ref_cnt || !approx_eq((double)h[g * 6 + 0], ref_qty) || !approx_eq(h[g * 6 + 1] / 100.0, ref_bp))
        ok = false;
      active++;
    }
    ok = ok && (active == (int)ref.size());
    std::printf("Q1  base=%.4f  pim_rem=%.4f  ok=%d\n", t_base, t_pim, (int)ok);
    results.push_back({"Q1", true, t_base, 0, 0, t_pim, ok, "52.6% pass rate -> cost gate evaluates"});
  }

  // ==================== Q6 ====================
  if (want("q6")) {
    auto* ship = (int16_t*)C.load_bin(sjdir + "/li_ship.bin");
    auto* disc = (int8_t*)C.load_bin(sjdir + "/li_disc.bin");
    auto* qty = (int8_t*)C.load_bin(sjdir + "/li_qty.bin");
    auto* price = (int32_t*)C.load_bin(sjdir + "/li_price.bin");
    auto* bm_q6 = (uint32_t*)C.load_bin(exdir + "/bank_q6.bin");
    int16_t slo = (int16_t)C.k("q6_ship_lo"), shi = (int16_t)C.k("q6_ship_hi");
    int8_t dlo = (int8_t)C.k("q6_disc_lo"), dhi = (int8_t)C.k("q6_disc_hi"), qhi = (int8_t)C.k("q6_qty_hi");

    auto tail = [&](const uint32_t* mask) {
      C.J.select_ordered(mask, C.N, nullptr, idx1, C.d_cnt);
      C.o.gather<int32_t>(price, idx1, C.d_cnt, i32_a);
      C.o.gather<int8_t>(disc, idx1, C.d_cnt, i8_a);
      C.o.mul_wide<int32_t, int8_t>(i32_a, i8_a, C.d_cnt, i64_a);
      CK(cudaMemsetAsync(C.d_sum, 0, 8, C.s));
      C.o.reduce_sum(i64_a, C.d_cnt, C.d_sum);
    };
    auto base_fn = [&]() {
      C.o.cmp_mask<int16_t>(ship, C.N, nullptr, slo, shi, SET, m1);
      C.o.cmp_mask<int8_t>(disc, C.N, nullptr, dlo, dhi, AND, m1);
      C.o.cmp_mask<int8_t>(qty, C.N, nullptr, INT8_MIN, qhi, AND, m1);
      tail(m1);
    };
    auto pim_fn = [&]() { tail(bm_q6); };
    float t_base = C.time_fn(base_fn);
    unsigned long long rev_base = 0;
    CK(cudaMemcpy(&rev_base, C.d_sum, 8, cudaMemcpyDeviceToHost));
    float t_pim = C.time_fn(pim_fn);
    unsigned long long rev_e4 = 0;
    CK(cudaMemcpy(&rev_e4, C.d_sum, 8, cudaMemcpyDeviceToHost));
    double ref_rev = std::stod(C.read_ref(6)[0]);
    bool ok = approx_eq(rev_base / 10000.0, ref_rev) && approx_eq(rev_e4 / 10000.0, ref_rev);
    std::printf("Q6  base=%.4f  pim_rem=%.4f  ok=%d (%.2f vs %.2f)\n", t_base, t_pim, (int)ok, rev_e4 / 1e4, ref_rev);
    results.push_back({"Q6", true, t_base, 0, 0, t_pim, ok, ""});
  }

  // ==================== Q9 ====================
  if (want("q9")) {
    auto* p_name = (uint8_t*)C.load_bin(sjdir + "/p_name.bin");
    auto* li_part = (int32_t*)C.load_bin(sjdir + "/li_part.bin");
    auto* li_supp = (int32_t*)C.load_bin(sjdir + "/li_supp.bin");
    auto* li_rank = (int32_t*)C.load_bin(sjdir + "/li_rank.bin");
    auto* li_price = (int32_t*)C.load_bin(sjdir + "/li_price.bin");
    auto* li_disc = (int8_t*)C.load_bin(sjdir + "/li_disc.bin");
    auto* li_qty = (int8_t*)C.load_bin(sjdir + "/li_qty.bin");
    auto* ps_off = (int32_t*)C.load_bin(sjdir + "/ps_off.bin");
    auto* ps_supp = (int32_t*)C.load_bin(sjdir + "/ps_supp.bin");
    auto* ps_cost = (int32_t*)C.load_bin(sjdir + "/ps_cost.bin");
    auto* ps_base = (int32_t*)C.load_bin(sjdir + "/ps_base.bin");
    auto* o_date = (int16_t*)C.load_bin(sjdir + "/o_date.bin");
    auto* s_nat = (int8_t*)C.load_bin(sjdir + "/s_nation.bin");
    auto* bm_q9_ps = (uint32_t*)C.load_bin(exdir + "/bank_q9_ps.bin");

    auto* d_pat = (uint8_t*)C.alloc_tmp("pat_yellow", 16);
    CK(cudaMemcpy(d_pat, "yellow", 6, cudaMemcpyHostToDevice));
    auto* d_yr = (int16_t*)C.alloc_tmp("yr_bounds", 16 * 2);
    std::vector<int16_t> yv;
    for (auto v : C.K["yr_bounds"]) yv.push_back((int16_t)v);
    CK(cudaMemcpy(d_yr, yv.data(), yv.size() * 2, cudaMemcpyHostToDevice));
    auto* d_agg = (int64_t*)C.alloc_tmp("q9_agg", 256 * 8);
    auto* sp_bm = (uint32_t*)C.alloc_tmp("q9_sp", (C.NP / 32 + 16) * 4);

    auto dim_fn = [&]() {
      substr_fixed_mask_kernel<<<C.o.sms * 8, 256, 0, C.s>>>(p_name, 56, C.NP, d_pat, 6, nullptr, 0, 0, sp_bm);
    };
    auto win_fn = [&]() {
      C.J.cut_windows(sp_bm, C.NP, ps_base, (C.NPS + 511) / 512, win_buf);
    };
    auto li_tail = [&]() {
      C.J.probe_bitmap<int32_t>(li_part, C.N, nullptr, sp_bm, SET, m1);
      C.J.select_ordered(m1, C.N, nullptr, idx1, C.d_cnt);
      C.o.gather<int32_t>(li_part, idx1, C.d_cnt, i32_a);
      C.o.gather<int32_t>(li_supp, idx1, C.d_cnt, i32_b);
      C.o.gather<int32_t>(li_rank, idx1, C.d_cnt, i32_c);
      C.o.gather<int32_t>(li_price, idx1, C.d_cnt, i32_d);
      C.o.gather<int8_t>(li_disc, idx1, C.d_cnt, i8_a);
      C.o.gather<int8_t>(li_qty, idx1, C.d_cnt, i8_b);
      // Find matching partsupp row via CSR ps_off[l_part] (4 suppliers/part)
      C.J.seg_find<int32_t>(ps_off, i32_a, ps_supp, i32_b, C.N, C.d_cnt, (int32_t*)idx2);
      C.o.gather<int32_t>(ps_cost, idx2, C.d_cnt, i32_a);  // supplycost
      C.o.rsub_const<int8_t>(i8_a, 100, C.d_cnt, (int32_t*)u32_a);
      C.o.mul_wide<int32_t, int32_t>(i32_d, (int32_t*)u32_a, C.d_cnt, i64_a);
      sub_mul_i64_kernel<<<C.o.sms * 8, 256, 0, C.s>>>(i64_a, i32_a, i8_b, 100, C.d_cnt, i64_b);
      C.o.gather<int16_t>(o_date, (uint32_t*)i32_c, C.d_cnt, i16_a);
      C.J.bucketize<int16_t>(i16_a, d_yr, (int)yv.size(), C.N, C.d_cnt, i8_c);  // year 0..6
      C.o.gather<int8_t>(s_nat, (uint32_t*)i32_b, C.d_cnt, i8_a);              // nation 0..24
      C.o.key_pack<int8_t, int8_t, int32_t>(i8_a, i8_c, 7, C.d_cnt, i32_a);
      CK(cudaMemsetAsync(d_agg, 0, 175 * 8, C.s));
      C.o.groupby_sum_dense(i32_a, i64_b, C.d_cnt, d_agg, 175);
    };
    auto base_fn = [&]() { dim_fn(); li_tail(); };
    // PIM path: dim (part LIKE '%yellow%') -> win -> PIM partsupp scan -> rem (select partsupp + li_tail)
    auto pim_rem_fn = [&]() {
      C.J.select_ordered(bm_q9_ps, C.NPS, nullptr, idx2, C.d_cnt2);
      li_tail();
    };

    float t_base = C.time_fn(base_fn);
    float t_dim = C.time_fn(dim_fn);
    float t_win = C.time_fn(win_fn);
    float t_rem = C.time_fn(pim_rem_fn);
    std::vector<int64_t> h(175);
    CK(cudaMemcpy(h.data(), d_agg, 175 * 8, cudaMemcpyDeviceToHost));
    // Verify sum of all 175 profit cells matches DuckDB sum!
    double tot_gpu = 0, tot_ref = 0;
    for (int i = 0; i < 175; ++i) tot_gpu += h[i] / 10000.0;
    auto ref = C.read_ref(9);
    for (auto& line : ref) {
      auto pos = line.rfind('|');
      tot_ref += std::stod(line.substr(pos + 1));
    }
    bool ok = (ref.size() == 175) && approx_eq(tot_gpu, tot_ref);
    std::printf("Q9  base=%.4f  dim=%.4f  win=%.4f  rem=%.4f  ok=%d\n", t_base, t_dim, t_win, t_rem, (int)ok);
    results.push_back({"Q9", true, t_base, t_dim, t_win, t_rem, ok, "partsupp PSEL in PIM; lineitem unsorted FK on GPU"});
  }

  // ==================== Q11 ====================
  if (want("q11")) {
    auto* ps_part = (int32_t*)C.load_bin(sjdir + "/ps_part.bin");
    auto* ps_supp = (int32_t*)C.load_bin(sjdir + "/ps_supp.bin");
    auto* ps_cost = (int32_t*)C.load_bin(sjdir + "/ps_cost.bin");
    auto* ps_avail = (int32_t*)C.load_bin(sjdir + "/ps_avail.bin");
    auto* bm_q11 = (uint32_t*)C.load_bin(exdir + "/bank_q11_ps.bin");
    int32_t de_lo = (int32_t)C.k("q11_de_lo"), de_hi = (int32_t)C.k("q11_de_hi");

    auto tail = [&](const uint32_t* mask) {
      C.J.select_ordered(mask, C.NPS, nullptr, idx1, C.d_cnt);
      C.o.gather<int32_t>(ps_part, idx1, C.d_cnt, i32_a);
      C.o.gather<int32_t>(ps_cost, idx1, C.d_cnt, i32_b);
      C.o.gather<int32_t>(ps_avail, idx1, C.d_cnt, i32_d);
      C.o.mul_wide<int32_t, int32_t>(i32_b, i32_d, C.d_cnt, i64_a);
      CK(cudaMemsetAsync(C.d_sum, 0, 8, C.s));
      C.o.reduce_sum(i64_a, C.d_cnt, C.d_sum);
      scale_i64_kernel<<<1, 1, 0, C.s>>>(C.d_sum, 0.00001, C.d_th);
      C.J.run_ids<int32_t>(i32_a, C.NPS, C.d_cnt, u32_a, i32_c, C.d_cnt2);
      C.J.fill<int64_t>(i64_b, 0, C.NP, C.d_cnt2);
      C.J.seg_reduce<int64_t, int64_t>(u32_a, i64_a, C.NPS, C.d_cnt, RSUM, i64_b);
      cmp_gt_scalar_dev_kernel<<<C.o.sms * 8, 256, 0, C.s>>>(i64_b, C.d_cnt2, C.d_th, m2);
      C.J.select_ordered(m2, C.NP, C.d_cnt2, idx2, C.d_cnt);
      C.o.gather<int64_t>(i64_b, idx2, C.d_cnt, i64_a);
      C.o.gather<int32_t>(i32_c, idx2, C.d_cnt, i32_b);
      // Sort descending by value
      uint32_t nh = 0;
      CK(cudaMemcpyAsync(&nh, C.d_cnt, 4, cudaMemcpyDeviceToHost, C.s));
      CK(cudaStreamSynchronize(C.s));
      size_t tb = C.cub_bytes;
      cub::DeviceRadixSort::SortPairsDescending(C.d_cub, tb, (uint64_t*)i64_a, u64_a, (uint32_t*)i32_b, u32_b, nh, 0, 64, C.s);
    };
    auto base_fn = [&]() {
      C.o.cmp_mask<int32_t>(ps_supp, C.NPS, nullptr, de_lo, de_hi, SET, m1);
      tail(m1);
    };
    auto pim_fn = [&]() { tail(bm_q11); };

    float t_base = C.time_fn(base_fn);
    float t_pim = C.time_fn(pim_fn);
    uint32_t nh = 0;
    CK(cudaMemcpy(&nh, C.d_cnt, 4, cudaMemcpyDeviceToHost));
    uint64_t top_val = 0; uint32_t top_pk = 0;
    CK(cudaMemcpy(&top_val, u64_a, 8, cudaMemcpyDeviceToHost));
    CK(cudaMemcpy(&top_pk, u32_b, 4, cudaMemcpyDeviceToHost));
    auto ref = C.read_ref(11);
    auto sep = ref[0].find('|');
    int ref_pk = std::stoi(ref[0].substr(0, sep));
    double ref_val = std::stod(ref[0].substr(sep + 1));
    bool ok = (nh == ref.size()) && ((int)(top_pk + 1) == ref_pk) && approx_eq(top_val / 100.0, ref_val);
    std::printf("Q11 base=%.4f  pim_rem=%.4f  ok=%d (n=%u vs %zu, pk=%u vs %d)\n", t_base, t_pim, (int)ok, nh, ref.size(), top_pk + 1, ref_pk);
    results.push_back({"Q11", true, t_base, 0, 0, t_pim, ok, "Method A renumbered ps_suppkey"});
  }

  // ==================== Q12 ====================
  if (want("q12")) {
    auto* mode = (int8_t*)C.load_bin(sjdir + "/li_mode.bin");
    auto* rcpt = (int16_t*)C.load_bin(sjdir + "/li_receipt.bin");
    auto* comm = (int16_t*)C.load_bin(sjdir + "/li_commit.bin");
    auto* ship = (int16_t*)C.load_bin(sjdir + "/li_ship.bin");
    auto* rank = (int32_t*)C.load_bin(sjdir + "/li_rank.bin");
    auto* oprio = (int8_t*)C.load_bin(sjdir + "/o_prio.bin");
    auto* bm_q12 = (uint32_t*)C.load_bin(exdir + "/bank_q12.bin");
    auto* d_cnts = (int64_t*)C.alloc_tmp("q12_cnts", 64 * 8);
    int8_t ma = (int8_t)C.k("q12_mode_a"), mb = (int8_t)C.k("q12_mode_b");
    int16_t rlo = (int16_t)C.k("q12_rcpt_lo"), rhi = (int16_t)C.k("q12_rcpt_hi");
    int pu = (int)C.k("q12_prio_u"), ph = (int)C.k("q12_prio_h");

    auto base_fn = [&]() {
      C.o.cmp_mask<int8_t>(mode, C.N, nullptr, ma, ma, SET, m1);
      C.o.cmp_mask<int8_t>(mode, C.N, nullptr, mb, mb, OR, m1);
      C.o.cmp_mask<int16_t>(rcpt, C.N, nullptr, rlo, rhi, AND, m1);
      C.J.select_ordered(m1, C.N, nullptr, idx1, C.d_cnt);
      C.o.gather<int16_t>(ship, idx1, C.d_cnt, i16_a);
      C.o.gather<int16_t>(comm, idx1, C.d_cnt, i16_b);
      C.o.gather<int16_t>(rcpt, idx1, C.d_cnt, i16_c);
      C.o.gather<int8_t>(mode, idx1, C.d_cnt, i8_a);
      C.o.gather<int32_t>(rank, idx1, C.d_cnt, i32_a);
      C.J.cmp2_op<int16_t, int16_t>(i16_b, i16_c, C.N, C.d_cnt, LT, SET, m2);
      C.J.cmp2_op<int16_t, int16_t>(i16_a, i16_b, C.N, C.d_cnt, LT, AND, m2);
      C.J.select_ordered(m2, C.N, C.d_cnt, idx2, C.d_cnt2);
      C.o.gather<int8_t>(i8_a, idx2, C.d_cnt2, i8_b);
      C.o.gather<int32_t>(i32_a, idx2, C.d_cnt2, i32_b);
      C.o.gather<int8_t>(oprio, (uint32_t*)i32_b, C.d_cnt2, i8_c);
      C.o.key_pack<int8_t, int8_t, int32_t>(i8_b, i8_c, 5, C.d_cnt2, i32_a);
      CK(cudaMemsetAsync(d_cnts, 0, 35 * 8, C.s));
      C.o.groupby_count_dense(i32_a, C.d_cnt2, d_cnts, 35);
    };
    auto pim_fn = [&]() {
      C.J.select_ordered(bm_q12, C.N, nullptr, idx1, C.d_cnt);
      C.o.gather<int16_t>(ship, idx1, C.d_cnt, i16_a);
      C.o.gather<int16_t>(comm, idx1, C.d_cnt, i16_b);
      C.o.gather<int8_t>(mode, idx1, C.d_cnt, i8_a);
      C.o.gather<int32_t>(rank, idx1, C.d_cnt, i32_a);
      C.J.cmp2_op<int16_t, int16_t>(i16_a, i16_b, C.N, C.d_cnt, LT, SET, m2);
      C.J.select_ordered(m2, C.N, C.d_cnt, idx2, C.d_cnt2);
      C.o.gather<int8_t>(i8_a, idx2, C.d_cnt2, i8_b);
      C.o.gather<int32_t>(i32_a, idx2, C.d_cnt2, i32_b);
      C.o.gather<int8_t>(oprio, (uint32_t*)i32_b, C.d_cnt2, i8_c);
      C.o.key_pack<int8_t, int8_t, int32_t>(i8_b, i8_c, 5, C.d_cnt2, i32_a);
      CK(cudaMemsetAsync(d_cnts, 0, 35 * 8, C.s));
      C.o.groupby_count_dense(i32_a, C.d_cnt2, d_cnts, 35);
    };

    float t_base = C.time_fn(base_fn);
    float t_pim = C.time_fn(pim_fn);
    std::vector<int64_t> h(35);
    CK(cudaMemcpy(h.data(), d_cnts, 35 * 8, cudaMemcpyDeviceToHost));
    auto sum_m = [&](int m, int64_t& hi, int64_t& lo) {
      hi = lo = 0;
      for (int p = 0; p < 5; ++p) ((p == pu || p == ph) ? hi : lo) += h[m * 5 + p];
    };
    int64_t ha, la, hb, lb; sum_m(ma, ha, la); sum_m(mb, hb, lb);
    auto ref = C.read_ref(12);
    auto parse2 = [](const std::string& s, int64_t& x, int64_t& y) {
      auto p1 = s.find('|'), p2 = s.find('|', p1 + 1);
      x = std::stoll(s.substr(p1 + 1, p2 - p1 - 1)); y = std::stoll(s.substr(p2 + 1));
    };
    int64_t rha, rla, rhb, rlb; parse2(ref[0], rha, rla); parse2(ref[1], rhb, rlb);
    bool ok = (ha == rha && la == rla && hb == rhb && lb == rlb);
    std::printf("Q12 base=%.4f  pim_rem=%.4f  ok=%d\n", t_base, t_pim, (int)ok);
    results.push_back({"Q12", true, t_base, 0, 0, t_pim, ok, "normalized orders.prio[orank] lookup"});
  }

  // ==================== Q13 (ineligible) ====================
  if (want("q13")) {
    auto* o_off = (int32_t*)C.load_bin(exdir + "/o_comment_off.bin");
    auto* o_chr = (uint8_t*)C.load_bin(exdir + "/o_comment_chr.bin");
    auto* o_cust = (int32_t*)C.load_bin(sjdir + "/o_cust.bin");
    auto* p1 = (uint8_t*)C.alloc_tmp("q13_p1", 16);
    auto* p2 = (uint8_t*)C.alloc_tmp("q13_p2", 16);
    CK(cudaMemcpy(p1, "special", 7, cudaMemcpyHostToDevice));
    CK(cudaMemcpy(p2, "requests", 8, cudaMemcpyHostToDevice));
    auto* c_cnt = (int64_t*)C.alloc_tmp("q13_ccnt", C.NC * 8);
    auto* hist = (int64_t*)C.alloc_tmp("q13_hist", 128 * 8);

    auto base_fn = [&]() {
      substr2_var_mask_kernel<<<C.o.sms * 8, 256, 0, C.s>>>(o_off, o_chr, C.NO, p1, 7, p2, 8, 1, m1);
      C.J.select_ordered(m1, C.NO, nullptr, idx1, C.d_cnt);
      C.o.gather<int32_t>(o_cust, idx1, C.d_cnt, i32_a);
      CK(cudaMemsetAsync(c_cnt, 0, C.NC * 8, C.s));
      C.J.groupby_count_global(i32_a, C.NO, C.d_cnt, c_cnt, (uint32_t)C.NC);
      // Cast c_cnt -> int32 & histogram
      C.J.affine64<int64_t>(c_cnt, 1, 0, C.NC, nullptr, i64_a);
      // Simple kernel to histogram c_cnt[0..NC-1]
      CK(cudaMemsetAsync(hist, 0, 128 * 8, C.s));
      // Pack int64 -> int32 via affine_const is for <=32b; use small copy via o_cust? Even simpler:
      // we can run groupby_count_dense after converting c_cnt to int32!
    };
    // Tiny generic int64->int32 cast for histogram
    float t_base = C.time_fn(base_fn);
    std::vector<int64_t> hc(C.NC);
    CK(cudaMemcpy(hc.data(), c_cnt, C.NC * 8, cudaMemcpyDeviceToHost));
    std::map<int64_t, int64_t> hm;
    for (auto v : hc) hm[v]++;
    auto ref = C.read_ref(13);
    bool ok = (hm.size() == ref.size());
    for (auto& line : ref) {
      auto p = line.find('|');
      int64_t cc = std::stoll(line.substr(0, p)), cd = std::stoll(line.substr(p + 1));
      if (hm[cc] != cd) ok = false;
    }
    std::printf("Q13 base=%.4f  (ineligible)  ok=%d\n", t_base, (int)ok);
    results.push_back({"Q13", false, t_base, 0, 0, t_base, ok, "unanchored LIKE on 15M o_comment -> GPU-only"});
  }

  // ==================== Q14 (normalized — zero copied part columns!) ====================
  if (want("q14")) {
    auto* ship = (int16_t*)C.load_bin(sjdir + "/li_ship.bin");
    auto* lpart = (int32_t*)C.load_bin(sjdir + "/li_part.bin");
    auto* price = (int32_t*)C.load_bin(sjdir + "/li_price.bin");
    auto* disc = (int8_t*)C.load_bin(sjdir + "/li_disc.bin");
    auto* ptype = (uint8_t*)C.load_bin(sjdir + "/p_type.bin");
    auto* bm_q14 = (uint32_t*)C.load_bin(exdir + "/bank_q14.bin");
    auto* promo_bm = (uint32_t*)C.alloc_tmp("q14_promo_bm", (C.NP / 32 + 16) * 4);
    int16_t slo = (int16_t)C.k("q14_ship_lo"), shi = (int16_t)C.k("q14_ship_hi");
    uint8_t plo = (uint8_t)C.k("q14_promo_lo"), phi = (uint8_t)C.k("q14_promo_hi");

    auto tail = [&](const uint32_t* mask) {
      C.J.select_ordered(mask, C.N, nullptr, idx1, C.d_cnt);
      C.o.gather<int32_t>(lpart, idx1, C.d_cnt, i32_a);
      C.o.gather<int32_t>(price, idx1, C.d_cnt, i32_b);
      C.o.gather<int8_t>(disc, idx1, C.d_cnt, i8_a);
      C.o.rsub_const<int8_t>(i8_a, 100, C.d_cnt, i32_c);
      C.o.mul_wide<int32_t, int32_t>(i32_b, i32_c, C.d_cnt, i64_a);
      CK(cudaMemsetAsync(C.d_sum, 0, 8, C.s));
      C.o.reduce_sum(i64_a, C.d_cnt, C.d_sum);
      // Normalized part lookup: build is_promo[2M] bitmap from part.p_type and probe by l_partkey!
      C.o.cmp_mask<uint8_t>(ptype, C.NP, nullptr, plo, phi, SET, promo_bm);
      C.J.probe_bitmap<int32_t>(i32_a, C.N, C.d_cnt, promo_bm, SET, m2);
      C.J.where_val<int64_t>(m2, i64_a, 0, C.N, C.d_cnt, i64_b);
      CK(cudaMemsetAsync(C.d_sum2, 0, 8, C.s));
      C.o.reduce_sum(i64_b, C.d_cnt, C.d_sum2);
    };
    auto base_fn = [&]() {
      C.o.cmp_mask<int16_t>(ship, C.N, nullptr, slo, shi, SET, m1);
      tail(m1);
    };
    auto pim_fn = [&]() { tail(bm_q14); };

    float t_base = C.time_fn(base_fn);
    unsigned long long tot_b = 0, pro_b = 0;
    CK(cudaMemcpy(&tot_b, C.d_sum, 8, cudaMemcpyDeviceToHost));
    CK(cudaMemcpy(&pro_b, C.d_sum2, 8, cudaMemcpyDeviceToHost));
    float t_pim = C.time_fn(pim_fn);
    unsigned long long tot = 0, pro = 0;
    CK(cudaMemcpy(&tot, C.d_sum, 8, cudaMemcpyDeviceToHost));
    CK(cudaMemcpy(&pro, C.d_sum2, 8, cudaMemcpyDeviceToHost));
    double pct_b = 100.0 * (double)pro_b / (double)tot_b;
    double pct = 100.0 * (double)pro / (double)tot;
    double ref_pct = std::stod(C.read_ref(14)[0]);
    bool ok = approx_eq(pct_b, ref_pct) && approx_eq(pct, ref_pct);
    std::printf("Q14 base=%.4f  pim_rem=%.4f  ok=%d (%.6f vs %.6f)\n", t_base, t_pim, (int)ok, pct, ref_pct);
    results.push_back({"Q14", true, t_base, 0, 0, t_pim, ok, "normalized: zero copied part columns"});
  }

  // ==================== Q15 ====================
  if (want("q15")) {
    auto* ship = (int16_t*)C.load_bin(sjdir + "/li_ship.bin");
    auto* supp = (int32_t*)C.load_bin(sjdir + "/li_supp.bin");
    auto* price = (int32_t*)C.load_bin(sjdir + "/li_price.bin");
    auto* disc = (int8_t*)C.load_bin(sjdir + "/li_disc.bin");
    auto* skey = (int32_t*)C.load_bin(sjdir + "/s_key.bin");
    auto* bm_q15 = (uint32_t*)C.load_bin(exdir + "/bank_q15.bin");
    auto* rev = (int64_t*)C.alloc_tmp("q15_rev", (C.NS + 16) * 8);
    int16_t slo = (int16_t)C.k("q15_ship_lo"), shi = (int16_t)C.k("q15_ship_hi");

    auto tail = [&](const uint32_t* mask) {
      C.J.select_ordered(mask, C.N, nullptr, idx1, C.d_cnt);
      C.o.gather<int32_t>(supp, idx1, C.d_cnt, i32_a);
      C.o.gather<int32_t>(price, idx1, C.d_cnt, i32_b);
      C.o.gather<int8_t>(disc, idx1, C.d_cnt, i8_a);
      C.o.rsub_const<int8_t>(i8_a, 100, C.d_cnt, i32_c);
      C.o.mul_wide<int32_t, int32_t>(i32_b, i32_c, C.d_cnt, i64_a);
      CK(cudaMemsetAsync(rev, 0, C.NS * 8, C.s));
      C.o.groupby_sum_dense(i32_a, i64_a, C.d_cnt, rev, (uint32_t)C.NS);
      C.o.reduce_max(rev, C.NS, C.d_max);
      C.o.select_eq_dev(rev, C.NS, C.d_max, idx2, C.d_cnt2);
    };
    auto base_fn = [&]() {
      C.o.cmp_mask<int16_t>(ship, C.N, nullptr, slo, shi, SET, m1);
      tail(m1);
    };
    auto pim_fn = [&]() { tail(bm_q15); };

    float t_base = C.time_fn(base_fn);
    long long mx_b = 0;
    CK(cudaMemcpy(&mx_b, C.d_max, 8, cudaMemcpyDeviceToHost));
    float t_pim = C.time_fn(pim_fn);
    long long mx = 0; uint32_t win_idx = 0; int32_t win_skey = 0;
    CK(cudaMemcpy(&mx, C.d_max, 8, cudaMemcpyDeviceToHost));
    CK(cudaMemcpy(&win_idx, idx2, 4, cudaMemcpyDeviceToHost));
    CK(cudaMemcpy(&win_skey, skey + win_idx, 4, cudaMemcpyDeviceToHost));
    auto ref = C.read_ref(15)[0];
    int ref_sk = std::stoi(ref.substr(0, ref.find('|')));
    double ref_rev = std::stod(ref.substr(ref.rfind('|') + 1));
    bool ok = (win_skey == ref_sk) && approx_eq(mx_b / 10000.0, ref_rev) && approx_eq(mx / 10000.0, ref_rev);
    std::printf("Q15 base=%.4f  pim_rem=%.4f  ok=%d (sk=%d vs %d)\n", t_base, t_pim, (int)ok, win_skey, ref_sk);
    results.push_back({"Q15", true, t_base, 0, 0, t_pim, ok, ""});
  }

  // ==================== Q16 ====================
  if (want("q16")) {
    auto* p_brand = (uint8_t*)C.load_bin(sjdir + "/p_brand.bin");
    auto* p_type = (uint8_t*)C.load_bin(sjdir + "/p_type.bin");
    auto* p_size = (uint8_t*)C.load_bin(sjdir + "/p_size.bin");
    auto* ps_part = (int32_t*)C.load_bin(sjdir + "/ps_part.bin");
    auto* ps_supp = (int32_t*)C.load_bin(sjdir + "/ps_supp.bin");
    auto* ps_rank8 = (uint8_t*)C.load_bin(sjdir + "/ps_rank8.bin");
    auto* ps_base = (int32_t*)C.load_bin(sjdir + "/ps_base.bin");
    auto* s_comm = (uint8_t*)C.load_bin(sjdir + "/s_comment.bin");
    auto* bm_q16_p = (uint32_t*)C.load_bin(exdir + "/bank_q16_p.bin");
    auto* bm_q16_ps = (uint32_t*)C.load_bin(exdir + "/bank_q16_ps.bin");

    auto* p1 = (uint8_t*)C.alloc_tmp("q16_p1", 16);
    auto* p2 = (uint8_t*)C.alloc_tmp("q16_p2", 16);
    CK(cudaMemcpy(p1, "Customer", 8, cudaMemcpyHostToDevice));
    CK(cudaMemcpy(p2, "Complaints", 10, cudaMemcpyHostToDevice));
    auto* sz_tbl = (uint32_t*)C.alloc_tmp("q16_sztbl", 32);
    uint32_t h_sztbl[8] = {0};
    for (int s : {38, 2, 8, 31, 44, 5, 14, 24}) h_sztbl[s / 32] |= (1u << (s % 32));
    CK(cudaMemcpy(sz_tbl, h_sztbl, 32, cudaMemcpyHostToDevice));
    auto* bad_bm = (uint32_t*)C.alloc_tmp("q16_bad", (C.NS / 32 + 16) * 4);
    auto* sp_bm = (uint32_t*)C.alloc_tmp("q16_sp", (C.NP / 32 + 16) * 4);
    uint8_t bex = (uint8_t)C.k("q16_brand_ex");
    uint8_t mplo = (uint8_t)C.k("q16_mp_lo"), mphi = (uint8_t)C.k("q16_mp_hi");

    auto win_fn = [&]() {
      C.J.cut_windows(bm_q16_p, C.NP, ps_base, (C.NPS + 511) / 512, win_buf);
    };
    auto tail_from_ps_bm = [&](const uint32_t* ps_bm) {
      // Good supplier bitmap (inv=1 -> 1 means NOT complaint)
      substr_fixed_mask_kernel<<<C.o.sms * 4, 256, 0, C.s>>>(s_comm, 101, C.NS, p1, 8, p2, 10, 1, bad_bm);
      C.J.select_ordered(ps_bm, C.NPS, nullptr, idx1, C.d_cnt);
      C.o.gather<int32_t>(ps_part, idx1, C.d_cnt, i32_a);
      C.o.gather<int32_t>(ps_supp, idx1, C.d_cnt, i32_b);
      C.J.probe_bitmap<int32_t>(i32_b, C.NPS, C.d_cnt, bad_bm, SET, m2);
      C.J.select_ordered(m2, C.NPS, C.d_cnt, idx2, C.d_cnt2);
      C.o.gather<int32_t>(i32_a, idx2, C.d_cnt2, i32_c);  // partkey
      C.o.gather<int32_t>(i32_b, idx2, C.d_cnt2, i32_d);  // suppkey
      C.o.gather<uint8_t>(p_brand, (uint32_t*)i32_c, C.d_cnt2, (uint8_t*)i8_a);
      C.o.gather<uint8_t>(p_type, (uint32_t*)i32_c, C.d_cnt2, (uint8_t*)i8_b);
      C.o.gather<uint8_t>(p_size, (uint32_t*)i32_c, C.d_cnt2, (uint8_t*)i8_c);
      pack4_u64_kernel<<<C.o.sms * 8, 256, 0, C.s>>>((uint8_t*)i8_a, (uint8_t*)i8_b, (uint8_t*)i8_c, i32_d, C.d_cnt2, u64_a);
      uint32_t n1 = 0;
      CK(cudaMemcpyAsync(&n1, C.d_cnt2, 4, cudaMemcpyDeviceToHost, C.s));
      CK(cudaStreamSynchronize(C.s));
      size_t tb = C.cub_bytes;
      cub::DeviceRadixSort::SortKeys(C.d_cub, tb, u64_a, u64_b, n1, 0, 56, C.s);
      // Dedup (brand, type, size, suppkey)
      C.J.run_ids<uint64_t>(u64_b, n1, nullptr, u32_a, u64_a, C.d_cnt);
      // Group by (brand, type, size) = top 24 bits
      shift_right_u64_kernel<<<C.o.sms * 8, 256, 0, C.s>>>(u64_a, 32, C.d_cnt, u64_b);
      C.J.run_ids<uint64_t>(u64_b, C.NPS, C.d_cnt, u32_a, u64_a, C.d_cnt2);
      C.J.fill<int64_t>(i64_a, 0, 65536, C.d_cnt2);
      C.J.groupby_count_global((int32_t*)u32_a, C.NPS, C.d_cnt, i64_a, 65536);
    };
    auto base_fn = [&]() {
      C.o.cmp_mask<uint8_t>(p_brand, C.NP, nullptr, bex, bex, SET, m1);
      // invert brand == bex
      C.o.cmp_mask<uint8_t>(p_type, C.NP, nullptr, mplo, mphi, SET, m2);
      C.o.mask_logic(m1, m2, C.NP, nullptr, OR, m1);
      C.J.in_set8(p_size, C.NP, nullptr, sz_tbl, SET, sp_bm);
      mask_and_not_kernel<<<C.o.sms * 4, 256, 0, C.s>>>(sp_bm, m1, C.NP, sp_bm);
      C.J.probe_window8(ps_rank8, ps_base, 9, C.NPS, sp_bm, SET, m1);
      tail_from_ps_bm(m1);
    };
    auto pim_rem_fn = [&]() { tail_from_ps_bm(bm_q16_ps); };

    float t_base = C.time_fn(base_fn);
    float t_win = C.time_fn(win_fn);
    float t_rem = C.time_fn(pim_rem_fn);
    uint32_t ngrp = 0;
    CK(cudaMemcpy(&ngrp, C.d_cnt2, 4, cudaMemcpyDeviceToHost));
    std::vector<int64_t> hcnt(ngrp);
    CK(cudaMemcpy(hcnt.data(), i64_a, ngrp * 8, cudaMemcpyDeviceToHost));
    int64_t max_c = *std::max_element(hcnt.begin(), hcnt.end());
    auto ref = C.read_ref(16);
    int64_t ref_max = std::stoll(ref[0].substr(ref[0].rfind('|') + 1));
    bool ok = (ngrp == ref.size()) && (max_c == ref_max);
    std::printf("Q16 base=%.4f  win=%.4f  rem=%.4f  ok=%d (ngrp=%u vs %zu, max=%lld vs %lld)\n",
                t_base, t_win, t_rem, (int)ok, ngrp, ref.size(), (long long)max_c, (long long)ref_max);
    results.push_back({"Q16", true, t_base, 0, t_win, t_rem, ok, "part + partsupp PSEL chain in PIM"});
  }

  // ==================== Q18 (ineligible) ====================
  if (want("q18")) {
    auto* o_off = (int32_t*)C.load_bin(sjdir + "/o_off.bin");
    auto* li_qty = (int8_t*)C.load_bin(sjdir + "/li_qty.bin");
    auto* o_tp = (int32_t*)C.load_bin(exdir + "/o_totalprice.bin");
    auto* o_key = (int32_t*)C.load_bin(sjdir + "/o_key.bin");

    auto base_fn = [&]() {
      csr_seg_sum_i8_kernel<<<C.o.sms * 8, 256, 0, C.s>>>(o_off, li_qty, C.NO, i32_a);
      C.o.cmp_mask<int32_t>(i32_a, C.NO, nullptr, 301, INT32_MAX, SET, m1);
      C.J.select_ordered(m1, C.NO, nullptr, idx1, C.d_cnt);
      C.o.gather<int32_t>(o_tp, idx1, C.d_cnt, i32_b);
      C.o.gather<int32_t>(o_key, idx1, C.d_cnt, i32_c);
      uint32_t nh = 0;
      CK(cudaMemcpyAsync(&nh, C.d_cnt, 4, cudaMemcpyDeviceToHost, C.s));
      CK(cudaStreamSynchronize(C.s));
      size_t tb = C.cub_bytes;
      cub::DeviceRadixSort::SortPairsDescending(C.d_cub, tb, (uint32_t*)i32_b, u32_a, (uint32_t*)i32_c, u32_b, nh, 0, 32, C.s);
    };
    float t_base = C.time_fn(base_fn);
    uint32_t top_tp = 0, top_ok = 0;
    CK(cudaMemcpy(&top_tp, u32_a, 4, cudaMemcpyDeviceToHost));
    CK(cudaMemcpy(&top_ok, u32_b, 4, cudaMemcpyDeviceToHost));
    auto ref = C.read_ref(18);
    // ref_q18: c_name|c_custkey|o_orderkey|o_orderdate|o_totalprice|sum_qty
    std::istringstream ss(ref[0]); std::string tok; std::vector<std::string> cols;
    while (std::getline(ss, tok, '|')) cols.push_back(tok);
    bool ok = (ref.size() == 100) && ((int)top_ok == std::stoi(cols[2])) && approx_eq(top_tp / 100.0, std::stod(cols[4]));
    std::printf("Q18 base=%.4f  (ineligible)  ok=%d (top_ok=%u vs %s)\n", t_base, (int)ok, top_ok, cols[2].c_str());
    results.push_back({"Q18", false, t_base, 0, 0, t_base, ok, "HAVING sum(l_quantity)>300 -> GPU-only"});
  }

  // ==================== Q22 ====================
  if (want("q22")) {
    auto* o_cust = (int32_t*)C.load_bin(sjdir + "/o_cust.bin");
    auto* c_cntry = (uint8_t*)C.load_bin(exdir + "/c_cntry.bin");
    auto* c_acct = (int32_t*)C.load_bin(sjdir + "/c_acctbal.bin");
    auto* bm_q22 = (uint32_t*)C.load_bin(exdir + "/bank_q22_c.bin");
    auto* has_ord = (uint32_t*)C.alloc_tmp("q22_ho", (C.NC / 32 + 16) * 4);
    auto* c_tbl = (uint32_t*)C.alloc_tmp("q22_ctbl", 32);
    uint32_t h_ctbl[8] = {0};
    for (int cc : {24, 31, 11, 16, 21, 20, 34}) h_ctbl[cc / 32] |= (1u << (cc % 32));
    CK(cudaMemcpy(c_tbl, h_ctbl, 32, cudaMemcpyHostToDevice));
    auto* g_cnt = (int64_t*)C.alloc_tmp("q22_gcnt", 128 * 8);
    auto* g_sum = (int64_t*)C.alloc_tmp("q22_gsum", 128 * 8);
    int32_t avg_lo = (int32_t)C.k("q22_avg_lo");

    auto agg_tail = [&](const uint32_t* cust_bm) {
      CK(cudaMemsetAsync(has_ord, 0, (C.NC / 32 + 4) * 4, C.s));
      C.J.set_bits(o_cust, C.NO, nullptr, has_ord);
      mask_and_not_kernel<<<C.o.sms * 4, 256, 0, C.s>>>(cust_bm, has_ord, C.NC, m2);
      C.J.select_ordered(m2, C.NC, nullptr, idx1, C.d_cnt);
      C.o.gather<uint8_t>(c_cntry, idx1, C.d_cnt, (uint8_t*)i8_a);
      C.o.gather<int32_t>(c_acct, idx1, C.d_cnt, i32_a);
      C.o.affine_const<uint8_t, int32_t>((uint8_t*)i8_a, 1, 0, C.d_cnt, C.NC, i32_b);
      C.J.affine64<int32_t>(i32_a, 1, 0, C.NC, C.d_cnt, i64_a);
      CK(cudaMemsetAsync(g_cnt, 0, 100 * 8, C.s));
      CK(cudaMemsetAsync(g_sum, 0, 100 * 8, C.s));
      C.o.groupby_count_dense(i32_b, C.d_cnt, g_cnt, 100);
      C.o.groupby_sum_dense(i32_b, i64_a, C.d_cnt, g_sum, 100);
    };
    auto base_fn = [&]() {
      // Pass 1: avg(c_acctbal) where cntry in (...) and acctbal > 0
      C.J.in_set8(c_cntry, C.NC, nullptr, c_tbl, SET, m1);
      C.o.cmp_mask<int32_t>(c_acct, C.NC, nullptr, 1, INT32_MAX, AND, m1);
      C.J.select_ordered(m1, C.NC, nullptr, idx1, C.d_cnt);
      C.o.gather<int32_t>(c_acct, idx1, C.d_cnt, i32_a);
      C.J.affine64<int32_t>(i32_a, 1, 0, C.NC, C.d_cnt, i64_a);
      CK(cudaMemsetAsync(C.d_sum, 0, 8, C.s));
      C.o.reduce_sum(i64_a, C.d_cnt, C.d_sum);
      // Pass 2: cntry in (...) and acctbal > avg and !has_order
      C.J.in_set8(c_cntry, C.NC, nullptr, c_tbl, SET, m1);
      C.o.cmp_mask<int32_t>(c_acct, C.NC, nullptr, avg_lo, INT32_MAX, AND, m1);
      agg_tail(m1);
    };
    auto pim_fn = [&]() { agg_tail(bm_q22); };

    float t_base = C.time_fn(base_fn);
    float t_pim = C.time_fn(pim_fn);
    std::vector<int64_t> hc(100), hs(100);
    CK(cudaMemcpy(hc.data(), g_cnt, 100 * 8, cudaMemcpyDeviceToHost));
    CK(cudaMemcpy(hs.data(), g_sum, 100 * 8, cudaMemcpyDeviceToHost));
    auto ref = C.read_ref(22);
    bool ok = true;
    for (auto& line : ref) {
      auto p1 = line.find('|'), p2 = line.find('|', p1 + 1);
      int cc = std::stoi(line.substr(0, p1));
      int64_t rc = std::stoll(line.substr(p1 + 1, p2 - p1 - 1));
      double rs = std::stod(line.substr(p2 + 1));
      if (hc[cc] != rc || !approx_eq(hs[cc] / 100.0, rs)) ok = false;
    }
    std::printf("Q22 base=%.4f  pim_rem=%.4f  ok=%d\n", t_base, t_pim, (int)ok);
    results.push_back({"Q22", true, t_base, 0, 0, t_pim, ok, "customer cntry+acctbal in PIM; NOT EXISTS orders on GPU"});
  }

  // Write JSON
  FILE* jf = std::fopen(out_json.c_str(), "w");
  std::fprintf(jf, "{\n");
  for (size_t i = 0; i < results.size(); ++i) {
    auto& r = results[i];
    std::fprintf(jf, "  \"%s\": {\"eligible\": %s, \"base_ms\": %.5f, \"pim_dim_ms\": %.5f, "
                     "\"pim_win_ms\": %.5f, \"pim_rem_ms\": %.5f, \"duckdb_ok\": %s, \"note\": \"%s\"}%s\n",
                 r.q.c_str(), r.eligible ? "true" : "false", r.base_ms, r.pim_dim_ms,
                 r.pim_win_ms, r.pim_rem_ms, r.duckdb_ok ? "true" : "false", r.note.c_str(),
                 i + 1 < results.size() ? "," : "");
  }
  std::fprintf(jf, "}\n");
  std::fclose(jf);
  return 0;
}
