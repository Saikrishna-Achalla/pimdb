// GPU side of the sorted-layout join (notes/26 B + A) on the real RTX 5070, TPC-H SF10.
// Layout and data: prep.py (tpch/cache/sjgpu_sf10). Operators: ../../gpu/ops.cuh (unchanged) + ops_join.cuh (new,
// generic). Every query is a chain of generic operators; no query-specific kernel.
//
// Per query this measures (median of reps after one warm-up, L2 scrubbed before every repetition, as tpch_bench):
//   base_<X>  GPU-only plans on the same sorted layout (all from base tables to the final result):
//             W = scan, semi-join through the low-byte column + per-block first key (probe_window8)
//             K = scan, semi-join through the full 32-bit rank column (probe_bitmap; a bitmap "hash" join on the
//                 dense key)
//             O = per-key offsets: expand the qualifying orders / parts to their fact rows, then the row filters
//             F = row-local filter first, the join probe on its survivors
//             P = part-side bitmap probe on the full l_partkey column first (Q8, Q19)
//   pim_dim   PIM path, GPU part 1: dimension filters and bitmap build (S in rank order)
//   pim_win   PIM path, GPU part 2: cut S into one 256-bit window per bank column command (512 fact rows)
//   pim_rem   PIM path, GPU part 3: the rest of the query on the bank's bitmap (select, gathers, joins to the
//             dimensions for payload, aggregation, top-k)
//   gpubm     the PIM pipeline with the bank's bitmap built by the GPU instead (dim + GPU bitmap + the same remainder)
//   gap       one hand-off (host round trip), measure_gap's method from tpch_bench.cu
// Results are checked against DuckDB (ref_q<q>.txt); the GPU-built bank bitmap is checked bit for bit against the
// exact predicate bitmap (bank_q<q>.bin) that the remainder of the PIM path reads.
//
//   sj_bench <data_dir> <out_dir> <reps> q3 q4 ...
#include <cuda_runtime.h>

#include <algorithm>
#include <climits>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <functional>
#include <map>
#include <string>
#include <vector>

#include "ops_join.cuh"

#define CK(x)                                                                                 \
  do {                                                                                        \
    cudaError_t e_ = (x);                                                                     \
    if (e_ != cudaSuccess) {                                                                  \
      std::fprintf(stderr, "%s:%d %s: %s\n", __FILE__, __LINE__, #x, cudaGetErrorString(e_)); \
      std::exit(1);                                                                           \
    }                                                                                         \
  } while (0)

static FILE* g_log = nullptr;
#define LOG(...)                                 \
  do {                                           \
    std::printf(__VA_ARGS__);                    \
    if (g_log) std::fprintf(g_log, __VA_ARGS__); \
    std::fflush(stdout);                         \
  } while (0)

// ---------------------------------------------------------------- timing (as tpch_bench.cu)
__global__ void scrub_kernel(uint4* p, size_t n16, uint32_t salt) {
  for (size_t i = blockIdx.x * (size_t)blockDim.x + threadIdx.x; i < n16; i += (size_t)gridDim.x * blockDim.x)
    p[i] = make_uint4(salt, (uint32_t)i, salt ^ 0x5a5a5a5au, (uint32_t)(i >> 32));
}
__global__ void empty_kernel() {}
static float median(std::vector<float> v) {
  std::sort(v.begin(), v.end());
  return v[v.size() / 2];
}
static float measure_gap(cudaStream_t s) {
  cudaEvent_t e0, e1;
  CK(cudaEventCreate(&e0));
  CK(cudaEventCreate(&e1));
  std::vector<float> ta;
  for (int r = 0; r < 201; ++r) {
    empty_kernel<<<1, 32, 0, s>>>();
    CK(cudaEventRecord(e0, s));
    CK(cudaStreamSynchronize(s));
    empty_kernel<<<1, 32, 0, s>>>();
    CK(cudaEventRecord(e1, s));
    CK(cudaStreamSynchronize(s));
    float ms;
    CK(cudaEventElapsedTime(&ms, e0, e1));
    if (r) ta.push_back(ms);
  }
  return median(ta);
}

struct Timing {
  float total = 0;
  std::vector<float> ops;
};
using Mark = std::function<void(int)>;

struct Ctx {
  std::string dir, out;
  int reps = 21;
  Ops o;
  OpsJ J;
  cudaStream_t s = 0;
  uint4* scrub = nullptr;
  size_t scrub16 = (256ull << 20) / 16;
  uint32_t salt = 1;
  std::map<std::string, std::vector<long long>> K;   // constants
  std::map<std::string, void*> cols, bufs;
  std::map<std::string, size_t> buf_bytes;
  uint32_t* cnt = nullptr;   // device counters
  uint32_t* hp = nullptr;    // pinned host word
  FILE* csv = nullptr;       // one row per timed chain
  size_t N, NO, NC, NS, NP, NPS, LB, PB;
  std::vector<cudaEvent_t> ev;

  long long k(const std::string& n, int i = 0) {
    auto it = K.find(n);
    if (it == K.end()) { std::fprintf(stderr, "const %s\n", n.c_str()); std::exit(1); }
    return it->second[i];
  }
  void scrub_l2() {
    scrub_kernel<<<o.sms * 8, 256, 0, s>>>(scrub, scrub16, salt++);
    CK(cudaStreamSynchronize(s));
  }
  // body(mark) issues the chain with mark(i) before op i and returns the number of ops
  Timing chain(const std::function<int(const Mark&)>& body) {
    std::vector<float> tot;
    std::vector<std::vector<float>> per;
    int nops = 0;
    for (int r = 0; r < reps + 1; ++r) {
      scrub_l2();
      Mark m = [&](int i) { CK(cudaEventRecord(ev.at(i), s)); };
      nops = body(m);
      m(nops);
      CK(cudaStreamSynchronize(s));
      CK(cudaGetLastError());
      if (r == 0) continue;
      float ms;
      CK(cudaEventElapsedTime(&ms, ev[0], ev[nops]));
      tot.push_back(ms);
      per.resize(nops);
      for (int i = 0; i < nops; ++i) {
        CK(cudaEventElapsedTime(&ms, ev[i], ev[i + 1]));
        per[i].push_back(ms);
      }
    }
    Timing t;
    t.total = median(tot);
    for (auto& p : per) t.ops.push_back(median(p));
    return t;
  }
  template <typename T>
  T* col(const std::string& name, size_t n) {
    auto it = cols.find(name);
    if (it != cols.end()) return (T*)it->second;
    std::vector<T> h(n);
    FILE* f = std::fopen((dir + "/" + name + ".bin").c_str(), "rb");
    if (!f || std::fread(h.data(), sizeof(T), n, f) != n) { std::fprintf(stderr, "read %s\n", name.c_str()); std::exit(1); }
    std::fclose(f);
    T* d;
    CK(cudaMalloc(&d, n * sizeof(T) + 4096));
    CK(cudaMemcpy(d, h.data(), n * sizeof(T), cudaMemcpyHostToDevice));
    cols[name] = d;
    return d;
  }
  template <typename T>
  T* buf(const std::string& name, size_t n) {
    const size_t b = n * sizeof(T) + 4096;
    auto it = bufs.find(name);
    if (it != bufs.end() && buf_bytes[name] >= b) return (T*)it->second;
    if (it != bufs.end()) CK(cudaFree(it->second));
    void* d;
    CK(cudaMalloc(&d, b));
    CK(cudaMemset(d, 0, b));
    bufs[name] = d;
    buf_bytes[name] = b;
    return (T*)d;
  }
  uint32_t* mask(const std::string& name, size_t nbits) { return buf<uint32_t>("mask_" + name, (nbits + 31) / 32 + 64); }
  uint32_t* table8(const std::string& name, const std::vector<long long>& codes) {   // 256-bit set
    uint32_t h[8] = {0};
    for (long long c : codes) h[(c & 255) >> 5] |= 1u << (c & 31);
    uint32_t* d = buf<uint32_t>("tab_" + name, 8);
    CK(cudaMemcpy(d, h, sizeof h, cudaMemcpyHostToDevice));
    return d;
  }
  uint32_t get_cnt(int i) {
    uint32_t h;
    CK(cudaMemcpy(&h, cnt + i, 4, cudaMemcpyDeviceToHost));
    return h;
  }
  template <typename T>
  std::vector<T> d2h(const T* p, size_t n) {
    std::vector<T> h(n);
    if (n) CK(cudaMemcpy(h.data(), p, n * sizeof(T), cudaMemcpyDeviceToHost));
    return h;
  }
  std::vector<long long> ref(int q) {
    FILE* f = std::fopen((dir + "/ref_q" + std::to_string(q) + ".txt").c_str(), "r");
    size_t n;
    if (!f || std::fscanf(f, "%zu", &n) != 1) { std::fprintf(stderr, "ref %d\n", q); std::exit(1); }
    std::vector<long long> v(n);
    for (auto& x : v)
      if (std::fscanf(f, "%lld", &x) != 1) std::exit(1);
    std::fclose(f);
    return v;
  }
  // compares a device bitmap with bank_q<q>.bin (fact rows n)
  bool bank_match(const std::string& q, const uint32_t* d, size_t n) {
    const size_t nw = (n + 31) / 32;
    std::vector<uint32_t> want(nw);
    FILE* f = std::fopen((dir + "/bank_q" + q + ".bin").c_str(), "rb");
    if (!f || std::fread(want.data(), 4, nw, f) != nw) { std::fprintf(stderr, "bank %s\n", q.c_str()); std::exit(1); }
    std::fclose(f);
    auto got = d2h(d, nw);
    if (n % 32) got[nw - 1] &= (1u << (n % 32)) - 1;
    return got == want;
  }
  uint32_t* load_bank(const std::string& q, size_t n) {   // the bank's output bitmap, in GPU memory as PIM leaves it
    return col<uint32_t>("bank_q" + q, (n + 31) / 32);
  }
};

static void report(Ctx& X, const char* q, const char* variant, const Timing& t, bool ok, const std::string& note = "") {
  LOG("%-4s %-10s %8.4f ms  %s  ops(%zu):", q, variant, t.total, ok ? "OK      " : "MISMATCH", t.ops.size());
  for (float v : t.ops) LOG(" %.4f", v);
  LOG("%s%s\n", note.empty() ? "" : "  ", note.c_str());
  std::fprintf(X.csv, "%s,%s,%.4f,%d,%zu,", q, variant, t.total, ok ? 1 : 0, t.ops.size());
  for (size_t i = 0; i < t.ops.size(); ++i) std::fprintf(X.csv, "%s%.4f", i ? ";" : "", t.ops[i]);
  std::fprintf(X.csv, ",%s\n", note.c_str());
  std::fflush(X.csv);
}
static bool same(const std::vector<long long>& got, const std::vector<long long>& want, const char* what) {
  if (got == want) return true;
  LOG("  %s: got %zu values, want %zu\n   got :", what, got.size(), want.size());
  for (size_t i = 0; i < std::min<size_t>(got.size(), 16); ++i) LOG(" %lld", got[i]);
  LOG("\n   want:");
  for (size_t i = 0; i < std::min<size_t>(want.size(), 16); ++i) LOG(" %lld", want[i]);
  LOG("\n");
  return false;
}

// summary row per query: best baseline, PIM GPU parts, GPU-built bitmap pipeline
struct Summary {
  std::string q;
  std::vector<std::pair<std::string, float>> base;
  float dim = 0, win = 0, rem = 0, gpubm = 0, gpubm_dim = 0, gpubm_bank = 0, gpubm_rem = 0;
  long long surv = -1;
  bool ok_base = true, ok_pim = true, ok_gpubm = true, bm_match = true, has_pim = true;
};
static std::vector<Summary> g_sum;

using Stage = std::function<int(const Mark&, int)>;
using Rem = std::function<int(const Mark&, int, const uint32_t*, uint32_t*)>;
using Res = std::function<std::vector<long long>()>;
// one GPU-only plan: runs, checks, reports, records
static void base_plan(Ctx& X, Summary& S, const char* Q, const char* name, const std::function<int(const Mark&)>& body,
                      const Res& result, const std::vector<long long>& want, const std::function<std::string()>& note = {}) {
  const Timing t = X.chain(body);
  const bool ok = same(result(), want, (std::string(Q) + " base_" + name).c_str());
  report(X, Q, (std::string("base_") + name).c_str(), t, ok, note ? note() : "");
  S.base.push_back({name, t.total});
  S.ok_base &= ok;
}
// the PIM path's GPU parts and the GPU-built-bitmap pipeline. select_ordered of the bank bitmap writes cnt[0].
static void pim_parts(Ctx& X, Summary& S, const std::string& q, const char* Q, const Stage& dim, const Stage& win, const Stage& bank,
                      const Rem& rem, uint32_t* bm, size_t nfact, uint32_t* ix, const Res& result,
                      const std::vector<long long>& want, const std::function<std::string()>& rem_note = {}) {
  OpsJ& J = X.J;
  uint32_t* cnt = X.cnt;
  Timing t = X.chain([&](const Mark& m) { return dim(m, 0); });
  report(X, Q, "pim_dim", t, true);
  S.dim = t.total;
  t = X.chain([&](const Mark& m) { return win(m, 0); });
  report(X, Q, "pim_win", t, true);
  S.win = t.total;
  uint32_t* bb = X.load_bank(q, nfact);
  t = X.chain([&](const Mark& m) {
    m(0); J.select_ordered(bb, nfact, nullptr, ix, cnt);
    return rem(m, 1, ix, cnt);
  });
  bool ok = same(result(), want, (std::string(Q) + " pim_rem").c_str());
  S.surv = X.get_cnt(0);
  report(X, Q, "pim_rem", t, ok, "survivors " + std::to_string(S.surv) + (rem_note ? " " + rem_note() : ""));
  S.rem = t.total;
  S.ok_pim = ok;
  int i_dim = 0, i_bank = 0;
  t = X.chain([&](const Mark& m) {
    i_dim = dim(m, 0);
    i_bank = bank(m, i_dim);
    int i = i_bank;
    m(i++); J.select_ordered(bm, nfact, nullptr, ix, cnt);
    return rem(m, i, ix, cnt);
  });
  ok = same(result(), want, (std::string(Q) + " gpubm").c_str());
  S.bm_match = X.bank_match(q, bm, nfact);
  report(X, Q, "gpubm", t, ok, S.bm_match ? "bitmap = bank bitmap" : "BITMAP DIFFERS");
  S.gpubm = t.total;
  S.ok_gpubm = ok;
  for (int i = 0; i < i_dim; ++i) S.gpubm_dim += t.ops[i];
  for (int i = i_dim; i < i_bank; ++i) S.gpubm_bank += t.ops[i];
  S.gpubm_rem = t.total - S.gpubm_dim - S.gpubm_bank;
}

#define DECL Ctx& X = x; Ops& o = X.o; OpsJ& J = X.J; uint32_t* cnt = X.cnt; const size_t N = X.N; (void)o; (void)J; (void)cnt; (void)N

// ================================================================= Q3
static void run_q3(Ctx& x) {
  DECL;
  const size_t NO = X.NO, NC = X.NC;
  const int16_t date = (int16_t)X.k("q3.date");
  const int8_t seg = (int8_t)X.k("q3.seg");
  auto c_seg = X.col<int8_t>("c_seg", NC);
  auto o_date = X.col<int16_t>("o_date", NO);
  auto o_cust = X.col<int32_t>("o_cust", NO);
  auto o_key = X.col<int32_t>("o_key", NO);
  auto o_sp = X.col<int32_t>("o_shippri", NO);
  auto o_off = X.col<int32_t>("o_off", NO + 1);
  auto l_rank = X.col<int32_t>("li_rank", N);
  auto l_rank8 = X.col<uint8_t>("li_rank8", N);
  auto l_base = X.col<int32_t>("li_base", X.LB);
  auto l_ship = X.col<int16_t>("li_ship", N);
  auto l_price = X.col<int32_t>("li_price", N);
  auto l_disc = X.col<int8_t>("li_disc", N);
  uint32_t *Sc = X.mask("c", NC), *So = X.mask("o", NO), *bm = X.mask("bm", N), *m2 = X.mask("m2", N);
  uint32_t *ix = X.buf<uint32_t>("ix", N), *ix1 = X.buf<uint32_t>("ix1", N), *ix2 = X.buf<uint32_t>("ix2", N);
  uint32_t *rows = X.buf<uint32_t>("rows", N), *pos = X.buf<uint32_t>("pos", N), *oid = X.buf<uint32_t>("oid", NO);
  uint32_t *run = X.buf<uint32_t>("run", N), *sval = X.buf<uint32_t>("sval", N);
  uint32_t* win = X.buf<uint32_t>("win", X.LB * 8);
  int32_t *rk = X.buf<int32_t>("i32a", N), *p1 = X.buf<int32_t>("i32b", N), *omd = X.buf<int32_t>("i32c", N),
          *uk = X.buf<int32_t>("i32d", N), *tk = X.buf<int32_t>("i32e", 64), *okey = X.buf<int32_t>("i32f", 64),
          *osp = X.buf<int32_t>("i32g", 64);
  int8_t* d1 = X.buf<int8_t>("i8a", N);
  int16_t *s1 = X.buf<int16_t>("i16a", N), *gd = X.buf<int16_t>("i16b", N), *odate = X.buf<int16_t>("i16c", 64);
  int64_t *rev = X.buf<int64_t>("i64a", N / 2), *grp = X.buf<int64_t>("i64b", N / 2), *kd = X.buf<int64_t>("i64c", N / 2),
          *orev = X.buf<int64_t>("i64d", 64);
  uint64_t* skey = X.buf<uint64_t>("u64a", N / 2);
  uint64_t* ko;
  uint32_t* vo;

  auto dim = [&](const Mark& m, int i) {
    m(i++); o.cmp_mask<int8_t>(c_seg, NC, nullptr, seg, seg, SET, Sc);
    m(i++); o.cmp_mask<int16_t>(o_date, NO, nullptr, (int16_t)-32768, (int16_t)(date - 1), SET, So);
    m(i++); J.probe_bitmap<int32_t>(o_cust, NO, nullptr, Sc, AND, So);
    return i;
  };
  auto rem = [&](const Mark& m, int i, const uint32_t* IX, uint32_t* c0) {   // IX: ordered fact row ids, count c0
    m(i++); o.gather<int32_t>(l_rank, IX, c0, rk);
    m(i++); o.gather<int32_t>(l_price, IX, c0, p1);
    m(i++); o.gather<int8_t>(l_disc, IX, c0, d1);
    m(i++); o.rsub_const<int8_t>(d1, 100, c0, omd);
    m(i++); o.mul_wide<int32_t, int32_t>(p1, omd, c0, rev);
    m(i++); J.run_ids<int32_t>(rk, N, c0, run, uk, cnt + 1);
    m(i++); J.fill<int64_t>(grp, 0, N, cnt + 1);
    m(i++); J.seg_reduce<int64_t, int64_t>(run, rev, N, c0, RSUM, grp);
    m(i++); o.gather<int16_t>(o_date, (const uint32_t*)uk, cnt + 1, gd);
    m(i++); J.affine64<int16_t>(gd, -1, 65535, N, cnt + 1, kd);
    m(i++); J.shl_or64(grp, 16, kd, N, cnt + 1, skey);
    m(i++); J.iota(sval, N, cnt + 1);
    m(i++); J.sort_pairs_desc(skey, sval, cnt + 1, X.hp, &ko, &vo);
    m(i++); J.min_count(cnt + 2, cnt + 1, 10);
    m(i++); o.gather<int32_t>(uk, vo, cnt + 2, tk);
    m(i++); o.gather<int64_t>(grp, vo, cnt + 2, orev);
    m(i++); o.gather<int32_t>(o_key, (const uint32_t*)tk, cnt + 2, okey);
    m(i++); o.gather<int16_t>(o_date, (const uint32_t*)tk, cnt + 2, odate);
    m(i++); o.gather<int32_t>(o_sp, (const uint32_t*)tk, cnt + 2, osp);
    return i;
  };
  auto result = [&]() {
    const uint32_t n = X.get_cnt(2);
    auto a = X.d2h(okey, n);
    auto b = X.d2h(orev, n);
    auto c = X.d2h(odate, n);
    auto d = X.d2h(osp, n);
    std::vector<long long> v;
    for (uint32_t i = 0; i < n; ++i) v.insert(v.end(), {a[i], b[i], c[i], d[i]});
    return v;
  };
  const auto want = X.ref(3);
  Summary S;
  S.q = "Q3";
  auto bank = [&](const Mark& m, int i) {
    m(i++); o.cmp_mask<int16_t>(l_ship, N, nullptr, (int16_t)(date + 1), (int16_t)32767, SET, bm);
    m(i++); J.probe_window8(l_rank8, l_base, 9, N, So, AND, bm);
    return i;
  };
  // base W
  auto t = X.chain([&](const Mark& m) {
    int i = bank(m, dim(m, 0));
    m(i++); J.select_ordered(bm, N, nullptr, ix, cnt);
    return rem(m, i, ix, cnt);
  });
  bool ok = same(result(), want, "Q3 W");
  report(X, "Q3", "base_W", t, ok); S.base.push_back({"W", t.total}); S.ok_base &= ok;
  // base K
  t = X.chain([&](const Mark& m) {
    int i = dim(m, 0);
    m(i++); o.cmp_mask<int16_t>(l_ship, N, nullptr, (int16_t)(date + 1), (int16_t)32767, SET, bm);
    m(i++); J.probe_bitmap<int32_t>(l_rank, N, nullptr, So, AND, bm);
    m(i++); J.select_ordered(bm, N, nullptr, ix, cnt);
    return rem(m, i, ix, cnt);
  });
  ok = same(result(), want, "Q3 K");
  report(X, "Q3", "base_K", t, ok); S.base.push_back({"K", t.total}); S.ok_base &= ok;
  // base O: qualifying orders -> their lineitem rows -> shipdate on those rows
  t = X.chain([&](const Mark& m) {
    int i = dim(m, 0);
    m(i++); J.select_ordered(So, NO, nullptr, oid, cnt + 5);
    m(i++); J.expand_ranges(o_off, oid, NO, cnt + 5, rows, nullptr, cnt + 6, pos);
    m(i++); o.gather<int16_t>(l_ship, rows, cnt + 6, s1);
    m(i++); o.cmp_mask<int16_t>(s1, N, cnt + 6, (int16_t)(date + 1), (int16_t)32767, SET, m2);
    m(i++); J.select_ordered(m2, N, cnt + 6, ix2, cnt);
    m(i++); o.gather<uint32_t>(rows, ix2, cnt, ix);
    return rem(m, i, ix, cnt);
  });
  ok = same(result(), want, "Q3 O");
  report(X, "Q3", "base_O", t, ok, "orders " + std::to_string(X.get_cnt(5)) + " rows " + std::to_string(X.get_cnt(6)));
  S.base.push_back({"O", t.total}); S.ok_base &= ok;
  // base F: shipdate first, join probe on its survivors
  t = X.chain([&](const Mark& m) {
    int i = dim(m, 0);
    m(i++); o.cmp_mask<int16_t>(l_ship, N, nullptr, (int16_t)(date + 1), (int16_t)32767, SET, bm);
    m(i++); J.select_ordered(bm, N, nullptr, ix1, cnt + 5);
    m(i++); o.gather<int32_t>(l_rank, ix1, cnt + 5, p1);
    m(i++); J.probe_bitmap<int32_t>(p1, N, cnt + 5, So, SET, m2);
    m(i++); J.select_ordered(m2, N, cnt + 5, ix2, cnt);
    m(i++); o.gather<uint32_t>(ix1, ix2, cnt, ix);
    return rem(m, i, ix, cnt);
  });
  ok = same(result(), want, "Q3 F");
  report(X, "Q3", "base_F", t, ok, "after shipdate " + std::to_string(X.get_cnt(5)));
  S.base.push_back({"F", t.total}); S.ok_base &= ok;
  // PIM path GPU parts
  t = X.chain([&](const Mark& m) { return dim(m, 0); });
  report(X, "Q3", "pim_dim", t, true); S.dim = t.total;
  t = X.chain([&](const Mark& m) { m(0); J.cut_windows(So, NO, l_base, X.LB, win); return 1; });
  report(X, "Q3", "pim_win", t, true); S.win = t.total;
  uint32_t* bb = X.load_bank("3", N);
  t = X.chain([&](const Mark& m) {
    m(0); J.select_ordered(bb, N, nullptr, ix, cnt);
    return rem(m, 1, ix, cnt);
  });
  ok = same(result(), want, "Q3 pim_rem");
  S.surv = X.get_cnt(0);
  report(X, "Q3", "pim_rem", t, ok, "survivors " + std::to_string(S.surv)); S.rem = t.total; S.ok_pim = ok;
  // GPU-built bitmap pipeline
  int i_dim = 0, i_bank = 0;
  t = X.chain([&](const Mark& m) {
    i_dim = dim(m, 0);
    i_bank = bank(m, i_dim);
    int i = i_bank;
    m(i++); J.select_ordered(bm, N, nullptr, ix, cnt);
    return rem(m, i, ix, cnt);
  });
  ok = same(result(), want, "Q3 gpubm");
  S.bm_match = X.bank_match("3", bm, N);
  report(X, "Q3", "gpubm", t, ok, S.bm_match ? "bitmap = bank bitmap" : "BITMAP DIFFERS");
  S.gpubm = t.total; S.ok_gpubm = ok;
  for (int i = 0; i < i_dim; ++i) S.gpubm_dim += t.ops[i];
  for (int i = i_dim; i < i_bank; ++i) S.gpubm_bank += t.ops[i];
  S.gpubm_rem = t.total - S.gpubm_dim - S.gpubm_bank;
  g_sum.push_back(S);
}

// ================================================================= Q4
static void run_q4(Ctx& x) {
  DECL;
  const size_t NO = X.NO;
  const int16_t lo = (int16_t)X.k("q4.lo"), hi = (int16_t)X.k("q4.hi");
  auto o_date = X.col<int16_t>("o_date", NO);
  auto o_prio = X.col<int8_t>("o_prio", NO);
  auto o_off = X.col<int32_t>("o_off", NO + 1);
  auto l_rank = X.col<int32_t>("li_rank", N);
  auto l_rank8 = X.col<uint8_t>("li_rank8", N);
  auto l_base = X.col<int32_t>("li_base", X.LB);
  auto l_commit = X.col<int16_t>("li_commit", N);
  auto l_rcpt = X.col<int16_t>("li_receipt", N);
  uint32_t *So = X.mask("o", NO), *bm = X.mask("bm", N), *m2 = X.mask("m2", N);
  uint32_t *ix = X.buf<uint32_t>("ix", N), *ix1 = X.buf<uint32_t>("ix1", N), *ix2 = X.buf<uint32_t>("ix2", N);
  uint32_t *rows = X.buf<uint32_t>("rows", N), *pos = X.buf<uint32_t>("pos", N), *oid = X.buf<uint32_t>("oid", NO);
  uint32_t* run = X.buf<uint32_t>("run", N);
  uint32_t* win = X.buf<uint32_t>("win", X.LB * 8);
  int32_t *rk = X.buf<int32_t>("i32a", N), *uk = X.buf<int32_t>("i32d", N), *pk = X.buf<int32_t>("i32b", N);
  int8_t* pr = X.buf<int8_t>("i8a", N);
  int16_t *c1 = X.buf<int16_t>("i16a", N), *r1 = X.buf<int16_t>("i16b", N);
  int64_t* res = X.buf<int64_t>("i64b", 64);

  auto dim = [&](const Mark& m, int i) {
    m(i++); o.cmp_mask<int16_t>(o_date, NO, nullptr, lo, hi, SET, So);
    return i;
  };
  auto bank = [&](const Mark& m, int i) {
    m(i++); J.cmp2_op<int16_t, int16_t>(l_commit, l_rcpt, N, nullptr, LT, SET, bm);
    m(i++); J.probe_window8(l_rank8, l_base, 9, N, So, AND, bm);
    return i;
  };
  auto rem = [&](const Mark& m, int i, const uint32_t* IX, uint32_t* c0) {
    m(i++); o.gather<int32_t>(l_rank, IX, c0, rk);
    m(i++); J.run_ids<int32_t>(rk, N, c0, run, uk, cnt + 1);
    m(i++); o.gather<int8_t>(o_prio, (const uint32_t*)uk, cnt + 1, pr);
    m(i++); o.affine_const<int8_t, int32_t>(pr, 1, 0, cnt + 1, N, pk);
    m(i++); o.groupby_count_dense(pk, cnt + 1, res, 5);
    return i;
  };
  auto result = [&]() {
    auto h = X.d2h(res, 5);
    std::vector<long long> v;
    for (int p = 0; p < 5; ++p)
      if (h[p]) v.insert(v.end(), {p, h[p]});
    return v;
  };
  const auto want = X.ref(4);
  Summary S;
  S.q = "Q4";
  auto t = X.chain([&](const Mark& m) {
    int i = bank(m, dim(m, 0));
    m(i++); J.select_ordered(bm, N, nullptr, ix, cnt);
    return rem(m, i, ix, cnt);
  });
  bool ok = same(result(), want, "Q4 W");
  report(X, "Q4", "base_W", t, ok); S.base.push_back({"W", t.total}); S.ok_base &= ok;
  t = X.chain([&](const Mark& m) {
    int i = dim(m, 0);
    m(i++); J.cmp2_op<int16_t, int16_t>(l_commit, l_rcpt, N, nullptr, LT, SET, bm);
    m(i++); J.probe_bitmap<int32_t>(l_rank, N, nullptr, So, AND, bm);
    m(i++); J.select_ordered(bm, N, nullptr, ix, cnt);
    return rem(m, i, ix, cnt);
  });
  ok = same(result(), want, "Q4 K");
  report(X, "Q4", "base_K", t, ok); S.base.push_back({"K", t.total}); S.ok_base &= ok;
  t = X.chain([&](const Mark& m) {
    int i = dim(m, 0);
    m(i++); J.select_ordered(So, NO, nullptr, oid, cnt + 5);
    m(i++); J.expand_ranges(o_off, oid, NO, cnt + 5, rows, nullptr, cnt + 6, pos);
    m(i++); o.gather<int16_t>(l_commit, rows, cnt + 6, c1);
    m(i++); o.gather<int16_t>(l_rcpt, rows, cnt + 6, r1);
    m(i++); J.cmp2_op<int16_t, int16_t>(c1, r1, N, cnt + 6, LT, SET, m2);
    m(i++); J.select_ordered(m2, N, cnt + 6, ix2, cnt);
    m(i++); o.gather<uint32_t>(rows, ix2, cnt, ix);
    return rem(m, i, ix, cnt);
  });
  ok = same(result(), want, "Q4 O");
  report(X, "Q4", "base_O", t, ok, "orders " + std::to_string(X.get_cnt(5)) + " rows " + std::to_string(X.get_cnt(6)));
  S.base.push_back({"O", t.total}); S.ok_base &= ok;
  t = X.chain([&](const Mark& m) {   // join first (low-byte probe), the row compare on its survivors
    int i = dim(m, 0);
    m(i++); J.probe_window8(l_rank8, l_base, 9, N, So, SET, bm);
    m(i++); J.select_ordered(bm, N, nullptr, ix1, cnt + 5);
    m(i++); o.gather<int16_t>(l_commit, ix1, cnt + 5, c1);
    m(i++); o.gather<int16_t>(l_rcpt, ix1, cnt + 5, r1);
    m(i++); J.cmp2_op<int16_t, int16_t>(c1, r1, N, cnt + 5, LT, SET, m2);
    m(i++); J.select_ordered(m2, N, cnt + 5, ix2, cnt);
    m(i++); o.gather<uint32_t>(ix1, ix2, cnt, ix);
    return rem(m, i, ix, cnt);
  });
  ok = same(result(), want, "Q4 J");
  report(X, "Q4", "base_J", t, ok, "after join " + std::to_string(X.get_cnt(5)));
  S.base.push_back({"J", t.total}); S.ok_base &= ok;
  t = X.chain([&](const Mark& m) { return dim(m, 0); });
  report(X, "Q4", "pim_dim", t, true); S.dim = t.total;
  t = X.chain([&](const Mark& m) { m(0); J.cut_windows(So, NO, l_base, X.LB, win); return 1; });
  report(X, "Q4", "pim_win", t, true); S.win = t.total;
  uint32_t* bb = X.load_bank("4", N);
  t = X.chain([&](const Mark& m) { m(0); J.select_ordered(bb, N, nullptr, ix, cnt); return rem(m, 1, ix, cnt); });
  ok = same(result(), want, "Q4 pim_rem");
  S.surv = X.get_cnt(0);
  report(X, "Q4", "pim_rem", t, ok, "survivors " + std::to_string(S.surv)); S.rem = t.total; S.ok_pim = ok;
  int i_dim = 0, i_bank = 0;
  t = X.chain([&](const Mark& m) {
    i_dim = dim(m, 0);
    i_bank = bank(m, i_dim);
    int i = i_bank;
    m(i++); J.select_ordered(bm, N, nullptr, ix, cnt);
    return rem(m, i, ix, cnt);
  });
  ok = same(result(), want, "Q4 gpubm");
  S.bm_match = X.bank_match("4", bm, N);
  report(X, "Q4", "gpubm", t, ok, S.bm_match ? "bitmap = bank bitmap" : "BITMAP DIFFERS");
  S.gpubm = t.total; S.ok_gpubm = ok;
  for (int i = 0; i < i_dim; ++i) S.gpubm_dim += t.ops[i];
  for (int i = i_dim; i < i_bank; ++i) S.gpubm_bank += t.ops[i];
  S.gpubm_rem = t.total - S.gpubm_dim - S.gpubm_bank;
  g_sum.push_back(S);
  // ---- variant 4b (as simulated in tpch/sortjoin, "q4b"): the bank returns every late line (no window); the GPU
  // keeps the quarter's orders that have a late line: segment_any over each order's run of rows
  {
    Summary S2;
    S2.q = "Q4b";
    S2.base = S.base;
    S2.ok_base = S.ok_base;
    uint32_t* om = X.mask("om", NO);
    Stage dim2 = [&](const Mark& m, int i) {
      m(i++); o.cmp_mask<int16_t>(o_date, NO, nullptr, lo, hi, SET, So);
      m(i++); J.select_ordered(So, NO, nullptr, oid, cnt + 5);
      return i;
    };
    Stage win2 = [&](const Mark&, int i) { return i; };
    Stage bank2 = [&](const Mark& m, int i) {
      m(i++); J.cmp2_op<int16_t, int16_t>(l_commit, l_rcpt, N, nullptr, LT, SET, bm);
      return i;
    };
    // the dim stage's order list (oid, cnt[5]) is an input of this remainder
    Rem rem2 = [&](const Mark& m, int i, const uint32_t* BM, uint32_t*) {
      m(i++); J.segment_any(o_off, oid, NO, cnt + 5, BM, om);
      m(i++); J.select_ordered(om, NO, cnt + 5, ix2, cnt + 1);
      m(i++); o.gather<uint32_t>(oid, ix2, cnt + 1, (uint32_t*)uk);
      m(i++); o.gather<int8_t>(o_prio, (const uint32_t*)uk, cnt + 1, pr);
      m(i++); o.affine_const<int8_t, int32_t>(pr, 1, 0, cnt + 1, N, pk);
      m(i++); o.groupby_count_dense(pk, cnt + 1, res, 5);
      return i;
    };
    // pim_parts selects the bank bitmap first; this remainder reads the bitmap directly, so it is timed here
    Timing t2 = X.chain([&](const Mark& m) { return dim2(m, 0); });
    report(X, "Q4b", "pim_dim", t2, true, "orders filter + order list");
    S2.dim = t2.total;
    S2.win = 0;
    uint32_t* bb2 = X.load_bank("4b", N);
    dim2([](int) {}, 0);
    CK(cudaStreamSynchronize(X.s));
    t2 = X.chain([&](const Mark& m) { return rem2(m, 0, bb2, nullptr); });
    bool ok2 = same(result(), want, "Q4b pim_rem");
    J.select_ordered(bb2, N, nullptr, ix, cnt + 7);
    S2.surv = X.get_cnt(7);
    report(X, "Q4b", "pim_rem", t2, ok2, "bank bitmap of all late lines; order list from pim_dim");
    S2.rem = t2.total;
    S2.ok_pim = ok2;
    int i_dim = 0, i_bank = 0;
    t2 = X.chain([&](const Mark& m) {
      i_dim = dim2(m, 0);
      i_bank = bank2(m, i_dim);
      return rem2(m, i_bank, bm, nullptr);
    });
    ok2 = same(result(), want, "Q4b gpubm");
    S2.bm_match = X.bank_match("4b", bm, N);
    report(X, "Q4b", "gpubm", t2, ok2, S2.bm_match ? "bitmap = bank bitmap" : "BITMAP DIFFERS");
    S2.gpubm = t2.total;
    S2.ok_gpubm = ok2;
    for (int i = 0; i < i_dim; ++i) S2.gpubm_dim += t2.ops[i];
    for (int i = i_dim; i < i_bank; ++i) S2.gpubm_bank += t2.ops[i];
    S2.gpubm_rem = t2.total - S2.gpubm_dim - S2.gpubm_bank;
    (void)win2;
    g_sum.push_back(S2);
  }
}

// ================================================================= Q5
static void run_q5(Ctx& x) {
  DECL;
  const size_t NO = X.NO, NC = X.NC, NS = X.NS;
  const int16_t lo = (int16_t)X.k("q5.lo"), hi = (int16_t)X.k("q5.hi");
  const int32_t clo = (int32_t)X.k("q5.cust", 0), chi = (int32_t)X.k("q5.cust", 1);
  const int32_t slo = (int32_t)X.k("q5.supp", 0), shi = (int32_t)X.k("q5.supp", 1);
  auto o_date = X.col<int16_t>("o_date", NO);
  auto o_cust = X.col<int32_t>("o_cust", NO);
  auto o_off = X.col<int32_t>("o_off", NO + 1);
  auto c_nat = X.col<int8_t>("c_nation", NC);
  auto s_nat = X.col<int8_t>("s_nation", NS);
  auto l_rank = X.col<int32_t>("li_rank", N);
  auto l_rank8 = X.col<uint8_t>("li_rank8", N);
  auto l_base = X.col<int32_t>("li_base", X.LB);
  auto l_supp = X.col<int32_t>("li_supp", N);
  auto l_price = X.col<int32_t>("li_price", N);
  auto l_disc = X.col<int8_t>("li_disc", N);
  uint32_t *So = X.mask("o", NO), *bm = X.mask("bm", N), *m2 = X.mask("m2", N);
  uint32_t *ix = X.buf<uint32_t>("ix", N), *ix1 = X.buf<uint32_t>("ix1", N), *ix2 = X.buf<uint32_t>("ix2", N),
           *ix3 = X.buf<uint32_t>("ix3", N);
  uint32_t *rows = X.buf<uint32_t>("rows", N), *pos = X.buf<uint32_t>("pos", N), *oid = X.buf<uint32_t>("oid", NO);
  uint32_t* win = X.buf<uint32_t>("win", X.LB * 8);
  int32_t *sk = X.buf<int32_t>("i32a", N), *rk = X.buf<int32_t>("i32b", N), *ck = X.buf<int32_t>("i32c", N),
          *p1 = X.buf<int32_t>("i32d", N), *omd = X.buf<int32_t>("i32e", N), *key = X.buf<int32_t>("i32f", N);
  int8_t *cn = X.buf<int8_t>("i8a", N), *sn = X.buf<int8_t>("i8b", N), *d1 = X.buf<int8_t>("i8c", N),
         *sn2 = X.buf<int8_t>("i8d", N);
  int64_t *rev = X.buf<int64_t>("i64a", N / 2), *grp = X.buf<int64_t>("i64b", 64);

  auto dim = [&](const Mark& m, int i) {
    m(i++); o.cmp_mask<int16_t>(o_date, NO, nullptr, lo, hi, SET, So);
    m(i++); o.cmp_mask<int32_t>(o_cust, NO, nullptr, clo, chi, AND, So);
    return i;
  };
  auto bank = [&](const Mark& m, int i) {
    m(i++); J.probe_window8(l_rank8, l_base, 9, N, So, SET, bm);
    m(i++); o.cmp_mask<int32_t>(l_supp, N, nullptr, slo, shi, AND, bm);
    return i;
  };
  auto rem = [&](const Mark& m, int i, const uint32_t* IX, uint32_t* c0) {
    m(i++); o.gather<int32_t>(l_supp, IX, c0, sk);
    m(i++); o.gather<int32_t>(l_rank, IX, c0, rk);
    m(i++); o.gather<int32_t>(o_cust, (const uint32_t*)rk, c0, ck);
    m(i++); o.gather<int8_t>(c_nat, (const uint32_t*)ck, c0, cn);
    m(i++); o.gather<int8_t>(s_nat, (const uint32_t*)sk, c0, sn);
    m(i++); J.cmp2_op<int8_t, int8_t>(cn, sn, N, c0, EQ, SET, m2);
    m(i++); J.select_ordered(m2, N, c0, ix2, cnt + 1);
    m(i++); o.gather<uint32_t>(IX, ix2, cnt + 1, ix3);
    m(i++); o.gather<int8_t>(sn, ix2, cnt + 1, sn2);
    m(i++); o.gather<int32_t>(l_price, ix3, cnt + 1, p1);
    m(i++); o.gather<int8_t>(l_disc, ix3, cnt + 1, d1);
    m(i++); o.rsub_const<int8_t>(d1, 100, cnt + 1, omd);
    m(i++); o.mul_wide<int32_t, int32_t>(p1, omd, cnt + 1, rev);
    m(i++); o.affine_const<int8_t, int32_t>(sn2, 1, 0, cnt + 1, N, key);
    m(i++); o.groupby_sum_dense(key, rev, cnt + 1, grp, 25);
    return i;
  };
  auto result = [&]() {
    auto h = X.d2h(grp, 25);
    std::vector<std::pair<long long, long long>> r;
    for (int g = 0; g < 25; ++g)
      if (h[g]) r.push_back({h[g], g});
    std::sort(r.begin(), r.end(), [](auto& a, auto& b) { return a.first > b.first; });
    std::vector<long long> v;
    for (auto& p : r) v.insert(v.end(), {p.second, p.first});
    return v;
  };
  const auto want = X.ref(5);
  Summary S;
  S.q = "Q5";
  auto t = X.chain([&](const Mark& m) {
    int i = bank(m, dim(m, 0));
    m(i++); J.select_ordered(bm, N, nullptr, ix, cnt);
    return rem(m, i, ix, cnt);
  });
  bool ok = same(result(), want, "Q5 W");
  report(X, "Q5", "base_W", t, ok); S.base.push_back({"W", t.total}); S.ok_base &= ok;
  t = X.chain([&](const Mark& m) {
    int i = dim(m, 0);
    m(i++); J.probe_bitmap<int32_t>(l_rank, N, nullptr, So, SET, bm);
    m(i++); o.cmp_mask<int32_t>(l_supp, N, nullptr, slo, shi, AND, bm);
    m(i++); J.select_ordered(bm, N, nullptr, ix, cnt);
    return rem(m, i, ix, cnt);
  });
  ok = same(result(), want, "Q5 K");
  report(X, "Q5", "base_K", t, ok); S.base.push_back({"K", t.total}); S.ok_base &= ok;
  t = X.chain([&](const Mark& m) {
    int i = dim(m, 0);
    m(i++); J.select_ordered(So, NO, nullptr, oid, cnt + 5);
    m(i++); J.expand_ranges(o_off, oid, NO, cnt + 5, rows, nullptr, cnt + 6, pos);
    m(i++); o.gather<int32_t>(l_supp, rows, cnt + 6, p1);
    m(i++); o.cmp_mask<int32_t>(p1, N, cnt + 6, slo, shi, SET, m2);
    m(i++); J.select_ordered(m2, N, cnt + 6, ix2, cnt);
    m(i++); o.gather<uint32_t>(rows, ix2, cnt, ix);
    return rem(m, i, ix, cnt);
  });
  ok = same(result(), want, "Q5 O");
  report(X, "Q5", "base_O", t, ok, "orders " + std::to_string(X.get_cnt(5)) + " rows " + std::to_string(X.get_cnt(6)));
  S.base.push_back({"O", t.total}); S.ok_base &= ok;
  t = X.chain([&](const Mark& m) {   // join first (low-byte probe), supplier range on its survivors
    int i = dim(m, 0);
    m(i++); J.probe_window8(l_rank8, l_base, 9, N, So, SET, bm);
    m(i++); J.select_ordered(bm, N, nullptr, ix1, cnt + 5);
    m(i++); o.gather<int32_t>(l_supp, ix1, cnt + 5, p1);
    m(i++); o.cmp_mask<int32_t>(p1, N, cnt + 5, slo, shi, SET, m2);
    m(i++); J.select_ordered(m2, N, cnt + 5, ix2, cnt);
    m(i++); o.gather<uint32_t>(ix1, ix2, cnt, ix);
    return rem(m, i, ix, cnt);
  });
  ok = same(result(), want, "Q5 J");
  report(X, "Q5", "base_J", t, ok, "after join " + std::to_string(X.get_cnt(5)));
  S.base.push_back({"J", t.total}); S.ok_base &= ok;
  t = X.chain([&](const Mark& m) { return dim(m, 0); });
  report(X, "Q5", "pim_dim", t, true); S.dim = t.total;
  t = X.chain([&](const Mark& m) { m(0); J.cut_windows(So, NO, l_base, X.LB, win); return 1; });
  report(X, "Q5", "pim_win", t, true); S.win = t.total;
  uint32_t* bb = X.load_bank("5", N);
  t = X.chain([&](const Mark& m) { m(0); J.select_ordered(bb, N, nullptr, ix, cnt); return rem(m, 1, ix, cnt); });
  ok = same(result(), want, "Q5 pim_rem");
  S.surv = X.get_cnt(0);
  report(X, "Q5", "pim_rem", t, ok, "survivors " + std::to_string(S.surv)); S.rem = t.total; S.ok_pim = ok;
  int i_dim = 0, i_bank = 0;
  t = X.chain([&](const Mark& m) {
    i_dim = dim(m, 0);
    i_bank = bank(m, i_dim);
    int i = i_bank;
    m(i++); J.select_ordered(bm, N, nullptr, ix, cnt);
    return rem(m, i, ix, cnt);
  });
  ok = same(result(), want, "Q5 gpubm");
  S.bm_match = X.bank_match("5", bm, N);
  report(X, "Q5", "gpubm", t, ok, S.bm_match ? "bitmap = bank bitmap" : "BITMAP DIFFERS");
  S.gpubm = t.total; S.ok_gpubm = ok;
  for (int i = 0; i < i_dim; ++i) S.gpubm_dim += t.ops[i];
  for (int i = i_dim; i < i_bank; ++i) S.gpubm_bank += t.ops[i];
  S.gpubm_rem = t.total - S.gpubm_dim - S.gpubm_bank;
  g_sum.push_back(S);
}

// ================================================================= Q7
static void run_q7(Ctx& x) {
  DECL;
  const size_t NO = X.NO, NC = X.NC, NS = X.NS;
  const int16_t lo = (int16_t)X.k("q7.lo"), hi = (int16_t)X.k("q7.hi");
  const int32_t cf0 = X.k("q7.c_fr", 0), cf1 = X.k("q7.c_fr", 1), cd0 = X.k("q7.c_de", 0), cd1 = X.k("q7.c_de", 1);
  const int32_t sf0 = X.k("q7.s_fr", 0), sf1 = X.k("q7.s_fr", 1), sd0 = X.k("q7.s_de", 0), sd1 = X.k("q7.s_de", 1);
  const int8_t FR = 6, DE = 7;   // n_nationkey of FRANCE, GERMANY (the nation table is read in prep.py)
  auto o_cust = X.col<int32_t>("o_cust", NO);
  auto c_nat = X.col<int8_t>("c_nation", NC);
  auto s_nat = X.col<int8_t>("s_nation", NS);
  auto ystart = X.col<int16_t>("year_start", 8);
  auto l_rank = X.col<int32_t>("li_rank", N);
  auto l_rank8 = X.col<uint8_t>("li_rank8", N);
  auto l_base = X.col<int32_t>("li_base", X.LB);
  auto l_supp = X.col<int32_t>("li_supp", N);
  auto l_ship = X.col<int16_t>("li_ship", N);
  auto l_price = X.col<int32_t>("li_price", N);
  auto l_disc = X.col<int8_t>("li_disc", N);
  uint32_t *Sfr = X.mask("o", NO), *Sde = X.mask("o2", NO), *bm = X.mask("bm", N), *m2 = X.mask("m2", N),
           *m3 = X.mask("m3", N);
  uint32_t *ix = X.buf<uint32_t>("ix", N), *ix1 = X.buf<uint32_t>("ix1", N), *ix2 = X.buf<uint32_t>("ix2", N);
  uint32_t *win = X.buf<uint32_t>("win", X.LB * 8), *win2 = X.buf<uint32_t>("win2", X.LB * 8);
  int32_t *sk = X.buf<int32_t>("i32a", N), *rk = X.buf<int32_t>("i32b", N), *ck = X.buf<int32_t>("i32c", N),
          *p1 = X.buf<int32_t>("i32d", N), *omd = X.buf<int32_t>("i32e", N), *k1 = X.buf<int32_t>("i32f", N),
          *k2 = X.buf<int32_t>("i32g", N);
  int8_t *cn = X.buf<int8_t>("i8a", N), *sn = X.buf<int8_t>("i8b", N), *d1 = X.buf<int8_t>("i8c", N),
         *yr = X.buf<int8_t>("i8d", N);
  int16_t* sh = X.buf<int16_t>("i16a", N);
  int64_t *rev = X.buf<int64_t>("i64a", N / 2), *grp = X.buf<int64_t>("i64b", 5000);
  const int G = 25 * 25 * 8;

  auto dim = [&](const Mark& m, int i) {
    m(i++); o.cmp_mask<int32_t>(o_cust, NO, nullptr, cf0, cf1, SET, Sfr);
    m(i++); o.cmp_mask<int32_t>(o_cust, NO, nullptr, cd0, cd1, SET, Sde);
    return i;
  };
  auto bank = [&](const Mark& m, int i) {
    m(i++); J.probe_window8(l_rank8, l_base, 9, N, Sfr, SET, bm);
    m(i++); o.cmp_mask<int32_t>(l_supp, N, nullptr, sd0, sd1, AND, bm);
    m(i++); J.probe_window8(l_rank8, l_base, 9, N, Sde, SET, m2);
    m(i++); o.cmp_mask<int32_t>(l_supp, N, nullptr, sf0, sf1, AND, m2);
    m(i++); o.mask_logic(bm, m2, N, nullptr, OR, bm);
    m(i++); o.cmp_mask<int16_t>(l_ship, N, nullptr, lo, hi, AND, bm);
    return i;
  };
  auto rem = [&](const Mark& m, int i, const uint32_t* IX, uint32_t* c0) {
    m(i++); o.gather<int32_t>(l_supp, IX, c0, sk);
    m(i++); o.gather<int32_t>(l_rank, IX, c0, rk);
    m(i++); o.gather<int32_t>(o_cust, (const uint32_t*)rk, c0, ck);
    m(i++); o.gather<int8_t>(c_nat, (const uint32_t*)ck, c0, cn);
    m(i++); o.gather<int8_t>(s_nat, (const uint32_t*)sk, c0, sn);
    m(i++); o.gather<int16_t>(l_ship, IX, c0, sh);
    m(i++); J.bucketize<int16_t>(sh, ystart, 8, N, c0, yr);
    m(i++); o.gather<int32_t>(l_price, IX, c0, p1);
    m(i++); o.gather<int8_t>(l_disc, IX, c0, d1);
    m(i++); o.rsub_const<int8_t>(d1, 100, c0, omd);
    m(i++); o.mul_wide<int32_t, int32_t>(p1, omd, c0, rev);
    m(i++); o.key_pack<int8_t, int8_t>(sn, cn, 25, c0, k1);
    m(i++); o.key_pack<int32_t, int8_t>(k1, yr, 8, c0, k2);
    m(i++); o.groupby_sum_dense(k2, rev, c0, grp, G);
    return i;
  };
  auto result = [&]() {
    auto h = X.d2h(grp, G);
    std::vector<long long> v;
    for (int g = 0; g < G; ++g)
      if (h[g]) v.insert(v.end(), {g / 8 / 25, (g / 8) % 25, 1992 + g % 8, h[g]});
    return v;
  };
  const auto want = X.ref(7);
  Summary S;
  S.q = "Q7";
  auto t = X.chain([&](const Mark& m) {
    int i = bank(m, dim(m, 0));
    m(i++); J.select_ordered(bm, N, nullptr, ix, cnt);
    return rem(m, i, ix, cnt);
  });
  bool ok = same(result(), want, "Q7 W");
  report(X, "Q7", "base_W", t, ok); S.base.push_back({"W", t.total}); S.ok_base &= ok;
  t = X.chain([&](const Mark& m) {
    int i = dim(m, 0);
    m(i++); J.probe_bitmap<int32_t>(l_rank, N, nullptr, Sfr, SET, bm);
    m(i++); o.cmp_mask<int32_t>(l_supp, N, nullptr, sd0, sd1, AND, bm);
    m(i++); J.probe_bitmap<int32_t>(l_rank, N, nullptr, Sde, SET, m2);
    m(i++); o.cmp_mask<int32_t>(l_supp, N, nullptr, sf0, sf1, AND, m2);
    m(i++); o.mask_logic(bm, m2, N, nullptr, OR, bm);
    m(i++); o.cmp_mask<int16_t>(l_ship, N, nullptr, lo, hi, AND, bm);
    m(i++); J.select_ordered(bm, N, nullptr, ix, cnt);
    return rem(m, i, ix, cnt);
  });
  ok = same(result(), want, "Q7 K");
  report(X, "Q7", "base_K", t, ok); S.base.push_back({"K", t.total}); S.ok_base &= ok;
  // F: row filters first (supplier in FR or DE, shipdate), then both nations through the joins on the survivors
  t = X.chain([&](const Mark& m) {
    int i = 0;
    m(i++); o.cmp_mask<int32_t>(l_supp, N, nullptr, sf0, sd1, SET, bm);   // FRANCE and GERMANY: adjacent key ranges
    m(i++); o.cmp_mask<int16_t>(l_ship, N, nullptr, lo, hi, AND, bm);
    m(i++); J.select_ordered(bm, N, nullptr, ix1, cnt + 5);
    m(i++); o.gather<int32_t>(l_supp, ix1, cnt + 5, sk);
    m(i++); o.gather<int32_t>(l_rank, ix1, cnt + 5, rk);
    m(i++); o.gather<int32_t>(o_cust, (const uint32_t*)rk, cnt + 5, ck);
    m(i++); o.gather<int8_t>(c_nat, (const uint32_t*)ck, cnt + 5, cn);
    m(i++); o.gather<int8_t>(s_nat, (const uint32_t*)sk, cnt + 5, sn);
    m(i++); o.cmp_mask<int8_t>(sn, N, cnt + 5, FR, FR, SET, m2);
    m(i++); o.cmp_mask<int8_t>(cn, N, cnt + 5, DE, DE, AND, m2);
    m(i++); o.cmp_mask<int8_t>(sn, N, cnt + 5, DE, DE, SET, m3);
    m(i++); o.cmp_mask<int8_t>(cn, N, cnt + 5, FR, FR, AND, m3);
    m(i++); o.mask_logic(m2, m3, N, cnt + 5, OR, m2);
    m(i++); J.select_ordered(m2, N, cnt + 5, ix2, cnt);
    m(i++); o.gather<uint32_t>(ix1, ix2, cnt, ix);
    return rem(m, i, ix, cnt);
  });
  ok = same(result(), want, "Q7 F");
  report(X, "Q7", "base_F", t, ok, "after row filters " + std::to_string(X.get_cnt(5)));
  S.base.push_back({"F", t.total}); S.ok_base &= ok;
  // Ws: GPU-only form of the superset plan: one order set for both nations, one supplier range, then the exact pairs
  {
    uint32_t* Sfg = X.mask("o3", NO);
    uint32_t* ix3 = X.buf<uint32_t>("ix3", N);
    t = X.chain([&](const Mark& m) {
      int i = 0;
      m(i++); o.cmp_mask<int32_t>(o_cust, NO, nullptr, cf0, cd1, SET, Sfg);
      m(i++); J.probe_window8(l_rank8, l_base, 9, N, Sfg, SET, bm);
      m(i++); o.cmp_mask<int32_t>(l_supp, N, nullptr, sf0, sd1, AND, bm);
      m(i++); o.cmp_mask<int16_t>(l_ship, N, nullptr, lo, hi, AND, bm);
      m(i++); J.select_ordered(bm, N, nullptr, ix1, cnt + 5);
      m(i++); o.gather<int32_t>(l_supp, ix1, cnt + 5, sk);
      m(i++); o.gather<int32_t>(l_rank, ix1, cnt + 5, rk);
      m(i++); o.gather<int32_t>(o_cust, (const uint32_t*)rk, cnt + 5, ck);
      m(i++); o.gather<int8_t>(c_nat, (const uint32_t*)ck, cnt + 5, cn);
      m(i++); o.gather<int8_t>(s_nat, (const uint32_t*)sk, cnt + 5, sn);
      m(i++); J.cmp2_op<int8_t, int8_t>(sn, cn, N, cnt + 5, NE, SET, m2);
      m(i++); J.select_ordered(m2, N, cnt + 5, ix2, cnt + 6);
      m(i++); o.gather<uint32_t>(ix1, ix2, cnt + 6, ix3);
      return rem(m, i, ix3, cnt + 6);
    });
    ok = same(result(), want, "Q7 Ws");
    report(X, "Q7", "base_Ws", t, ok, "superset " + std::to_string(X.get_cnt(5)));
    S.base.push_back({"Ws", t.total}); S.ok_base &= ok;
  }
  t = X.chain([&](const Mark& m) { return dim(m, 0); });
  report(X, "Q7", "pim_dim", t, true); S.dim = t.total;
  t = X.chain([&](const Mark& m) {
    m(0); J.cut_windows(Sfr, NO, l_base, X.LB, win);
    m(1); J.cut_windows(Sde, NO, l_base, X.LB, win2);
    return 2;
  });
  report(X, "Q7", "pim_win", t, true, "two window sets"); S.win = t.total;
  uint32_t* bb = X.load_bank("7", N);
  t = X.chain([&](const Mark& m) { m(0); J.select_ordered(bb, N, nullptr, ix, cnt); return rem(m, 1, ix, cnt); });
  ok = same(result(), want, "Q7 pim_rem");
  S.surv = X.get_cnt(0);
  report(X, "Q7", "pim_rem", t, ok, "survivors " + std::to_string(S.surv)); S.rem = t.total; S.ok_pim = ok;
  int i_dim = 0, i_bank = 0;
  t = X.chain([&](const Mark& m) {
    i_dim = dim(m, 0);
    i_bank = bank(m, i_dim);
    int i = i_bank;
    m(i++); J.select_ordered(bm, N, nullptr, ix, cnt);
    return rem(m, i, ix, cnt);
  });
  ok = same(result(), want, "Q7 gpubm");
  S.bm_match = X.bank_match("7", bm, N);
  report(X, "Q7", "gpubm", t, ok, S.bm_match ? "bitmap = bank bitmap" : "BITMAP DIFFERS");
  S.gpubm = t.total; S.ok_gpubm = ok;
  for (int i = 0; i < i_dim; ++i) S.gpubm_dim += t.ops[i];
  for (int i = i_dim; i < i_bank; ++i) S.gpubm_bank += t.ops[i];
  S.gpubm_rem = t.total - S.gpubm_dim - S.gpubm_bank;
  g_sum.push_back(S);
  // ---- variant 7s (as simulated in tpch/sortjoin, "q7s"): one pass with both nations on each side (FRANCE and
  // GERMANY are adjacent key ranges); the GPU drops the same-nation pairs
  {
    Summary S2;
    S2.q = "Q7s";
    S2.base = S.base;
    S2.ok_base = S.ok_base;
    uint32_t* Sfg = X.mask("o3", NO);
    uint32_t* ix3 = X.buf<uint32_t>("ix3", N);
    Stage dim2 = [&](const Mark& m, int i) {
      m(i++); o.cmp_mask<int32_t>(o_cust, NO, nullptr, cf0, cd1, SET, Sfg);
      return i;
    };
    Stage win2 = [&](const Mark& m, int i) { m(i++); J.cut_windows(Sfg, NO, l_base, X.LB, win); return i; };
    Stage bank2 = [&](const Mark& m, int i) {
      m(i++); J.probe_window8(l_rank8, l_base, 9, N, Sfg, SET, bm);
      m(i++); o.cmp_mask<int32_t>(l_supp, N, nullptr, sf0, sd1, AND, bm);
      m(i++); o.cmp_mask<int16_t>(l_ship, N, nullptr, lo, hi, AND, bm);
      return i;
    };
    Rem rem2 = [&](const Mark& m, int i, const uint32_t* IX, uint32_t* c0) {
      m(i++); o.gather<int32_t>(l_supp, IX, c0, sk);
      m(i++); o.gather<int32_t>(l_rank, IX, c0, rk);
      m(i++); o.gather<int32_t>(o_cust, (const uint32_t*)rk, c0, ck);
      m(i++); o.gather<int8_t>(c_nat, (const uint32_t*)ck, c0, cn);
      m(i++); o.gather<int8_t>(s_nat, (const uint32_t*)sk, c0, sn);
      m(i++); J.cmp2_op<int8_t, int8_t>(sn, cn, N, c0, NE, SET, m2);
      m(i++); J.select_ordered(m2, N, c0, ix2, cnt + 6);
      m(i++); o.gather<uint32_t>(IX, ix2, cnt + 6, ix3);
      return rem(m, i, ix3, cnt + 6);
    };
    pim_parts(X, S2, "7s", "Q7s", dim2, win2, bank2, rem2, bm, N, ix, result, want);
    g_sum.push_back(S2);
  }
}

// ================================================================= Q8 (part predicate on the GPU)
static void run_q8(Ctx& x) {
  DECL;
  const size_t NO = X.NO, NP = X.NP;
  const int16_t lo = (int16_t)X.k("q8.lo"), hi = (int16_t)X.k("q8.hi");
  const int32_t clo = X.k("q8.cust", 0), chi = X.k("q8.cust", 1), blo = X.k("q8.supp_br", 0), bhi = X.k("q8.supp_br", 1);
  const int8_t pt = (int8_t)X.k("q8.ptype");
  auto o_date = X.col<int16_t>("o_date", NO);
  auto o_cust = X.col<int32_t>("o_cust", NO);
  auto o_off = X.col<int32_t>("o_off", NO + 1);
  auto p_type = X.col<int8_t>("p_type", NP);
  auto ystart = X.col<int16_t>("year_start", 8);
  auto l_rank = X.col<int32_t>("li_rank", N);
  auto l_rank8 = X.col<uint8_t>("li_rank8", N);
  auto l_base = X.col<int32_t>("li_base", X.LB);
  auto l_part = X.col<int32_t>("li_part", N);
  auto l_supp = X.col<int32_t>("li_supp", N);
  auto l_price = X.col<int32_t>("li_price", N);
  auto l_disc = X.col<int8_t>("li_disc", N);
  uint32_t *So = X.mask("o", NO), *Sp = X.mask("p", NP), *bm = X.mask("bm", N), *m2 = X.mask("m2", N),
           *m3 = X.mask("m3", N), *S2 = X.buf<uint32_t>("sum2", 9000);
  uint32_t *ix = X.buf<uint32_t>("ix", N), *ix1 = X.buf<uint32_t>("ix1", N), *ix2 = X.buf<uint32_t>("ix2", N),
           *ix3 = X.buf<uint32_t>("ix3", N), *ix4 = X.buf<uint32_t>("ix4", N);
  uint32_t *rows = X.buf<uint32_t>("rows", N), *pos = X.buf<uint32_t>("pos", N), *oid = X.buf<uint32_t>("oid", NO);
  uint32_t* win = X.buf<uint32_t>("win", X.LB * 8);
  int32_t *pk = X.buf<int32_t>("i32a", N), *rk = X.buf<int32_t>("i32b", N), *sk = X.buf<int32_t>("i32c", N),
          *p1 = X.buf<int32_t>("i32d", N), *omd = X.buf<int32_t>("i32e", N), *key = X.buf<int32_t>("i32f", N),
          *key2 = X.buf<int32_t>("i32g", N);
  int8_t *d1 = X.buf<int8_t>("i8a", N), *yr = X.buf<int8_t>("i8b", N);
  int16_t* od = X.buf<int16_t>("i16a", N);
  int64_t *rev = X.buf<int64_t>("i64a", N / 2), *rev2 = X.buf<int64_t>("i64c", N / 2), *gt = X.buf<int64_t>("i64b", 64),
          *gb = X.buf<int64_t>("i64d", 64);

  auto dim = [&](const Mark& m, int i) {
    m(i++); o.cmp_mask<int16_t>(o_date, NO, nullptr, lo, hi, SET, So);
    m(i++); o.cmp_mask<int32_t>(o_cust, NO, nullptr, clo, chi, AND, So);
    m(i++); o.cmp_mask<int8_t>(p_type, NP, nullptr, pt, pt, SET, Sp);
    return i;
  };
  // tail on fact rows IX (count c1) that passed both joins
  auto tail = [&](const Mark& m, int i, const uint32_t* IX, uint32_t* c1) {
    m(i++); o.gather<int32_t>(l_rank, IX, c1, rk);
    m(i++); o.gather<int16_t>(o_date, (const uint32_t*)rk, c1, od);
    m(i++); J.bucketize<int16_t>(od, ystart, 8, N, c1, yr);
    m(i++); o.affine_const<int8_t, int32_t>(yr, 1, -3, c1, N, key);    // 1995 -> 0, 1996 -> 1
    m(i++); o.gather<int32_t>(l_supp, IX, c1, sk);
    m(i++); o.gather<int32_t>(l_price, IX, c1, p1);
    m(i++); o.gather<int8_t>(l_disc, IX, c1, d1);
    m(i++); o.rsub_const<int8_t>(d1, 100, c1, omd);
    m(i++); o.mul_wide<int32_t, int32_t>(p1, omd, c1, rev);
    m(i++); o.groupby_sum_dense(key, rev, c1, gt, 2);
    m(i++); o.cmp_mask<int32_t>(sk, N, c1, blo, bhi, SET, m3);
    m(i++); J.select_ordered(m3, N, c1, ix4, cnt + 3);
    m(i++); o.gather<int64_t>(rev, ix4, cnt + 3, rev2);
    m(i++); o.gather<int32_t>(key, ix4, cnt + 3, key2);
    m(i++); o.groupby_sum_dense(key2, rev2, cnt + 3, gb, 2);
    return i;
  };
  auto rem = [&](const Mark& m, int i, const uint32_t* IX, uint32_t* c0) {   // part join on the survivors, then tail
    m(i++); o.gather<int32_t>(l_part, IX, c0, pk);
    m(i++); J.probe_bitmap2<int32_t>(pk, N, c0, Sp, NP, SET, m2, S2);
    m(i++); J.select_ordered(m2, N, c0, ix2, cnt + 1);
    m(i++); o.gather<uint32_t>(IX, ix2, cnt + 1, ix3);
    return tail(m, i, ix3, cnt + 1);
  };
  auto result = [&]() {
    auto a = X.d2h(gt, 2), b = X.d2h(gb, 2);
    std::vector<long long> v;
    for (int y = 0; y < 2; ++y)
      if (a[y]) v.insert(v.end(), {1995 + y, b[y], a[y]});
    return v;
  };
  const auto want = X.ref(8);
  Summary S;
  S.q = "Q8";
  auto t = X.chain([&](const Mark& m) {
    int i = dim(m, 0);
    m(i++); J.probe_window8(l_rank8, l_base, 9, N, So, SET, bm);
    m(i++); J.select_ordered(bm, N, nullptr, ix, cnt);
    return rem(m, i, ix, cnt);
  });
  bool ok = same(result(), want, "Q8 W");
  report(X, "Q8", "base_W", t, ok); S.base.push_back({"W", t.total}); S.ok_base &= ok;
  t = X.chain([&](const Mark& m) {
    int i = dim(m, 0);
    m(i++); J.probe_bitmap<int32_t>(l_rank, N, nullptr, So, SET, bm);
    m(i++); J.select_ordered(bm, N, nullptr, ix, cnt);
    return rem(m, i, ix, cnt);
  });
  ok = same(result(), want, "Q8 K");
  report(X, "Q8", "base_K", t, ok); S.base.push_back({"K", t.total}); S.ok_base &= ok;
  t = X.chain([&](const Mark& m) {   // P: both probes over full columns, part first
    int i = dim(m, 0);
    m(i++); J.probe_bitmap2<int32_t>(l_part, N, nullptr, Sp, NP, SET, bm, S2);
    m(i++); J.probe_window8(l_rank8, l_base, 9, N, So, AND, bm);
    m(i++); J.select_ordered(bm, N, nullptr, ix, cnt + 1);
    return tail(m, i, ix, cnt + 1);
  });
  ok = same(result(), want, "Q8 P");
  report(X, "Q8", "base_P", t, ok); S.base.push_back({"P", t.total}); S.ok_base &= ok;
  t = X.chain([&](const Mark& m) {   // P2: part probe on the full column, order probe on its survivors
    int i = dim(m, 0);
    m(i++); J.probe_bitmap2<int32_t>(l_part, N, nullptr, Sp, NP, SET, bm, S2);
    m(i++); J.select_ordered(bm, N, nullptr, ix1, cnt + 5);
    m(i++); o.gather<int32_t>(l_rank, ix1, cnt + 5, rk);
    m(i++); J.probe_bitmap<int32_t>(rk, N, cnt + 5, So, SET, m2);
    m(i++); J.select_ordered(m2, N, cnt + 5, ix2, cnt + 1);
    m(i++); o.gather<uint32_t>(ix1, ix2, cnt + 1, ix);
    return tail(m, i, ix, cnt + 1);
  });
  ok = same(result(), want, "Q8 P2");
  report(X, "Q8", "base_P2", t, ok, "after part " + std::to_string(X.get_cnt(5)));
  S.base.push_back({"P2", t.total}); S.ok_base &= ok;
  t = X.chain([&](const Mark& m) {
    int i = dim(m, 0);
    m(i++); J.select_ordered(So, NO, nullptr, oid, cnt + 5);
    m(i++); J.expand_ranges(o_off, oid, NO, cnt + 5, rows, nullptr, cnt, pos);
    return rem(m, i, rows, cnt);
  });
  ok = same(result(), want, "Q8 O");
  report(X, "Q8", "base_O", t, ok, "orders " + std::to_string(X.get_cnt(5)) + " rows " + std::to_string(X.get_cnt(0)));
  S.base.push_back({"O", t.total}); S.ok_base &= ok;
  t = X.chain([&](const Mark& m) { return dim(m, 0); });
  report(X, "Q8", "pim_dim", t, true, "incl. part bitmap"); S.dim = t.total;
  t = X.chain([&](const Mark& m) { m(0); J.cut_windows(So, NO, l_base, X.LB, win); return 1; });
  report(X, "Q8", "pim_win", t, true); S.win = t.total;
  uint32_t* bb = X.load_bank("8", N);
  t = X.chain([&](const Mark& m) { m(0); J.select_ordered(bb, N, nullptr, ix, cnt); return rem(m, 1, ix, cnt); });
  ok = same(result(), want, "Q8 pim_rem");
  S.surv = X.get_cnt(0);
  report(X, "Q8", "pim_rem", t, ok, "survivors " + std::to_string(S.surv) + " after part " + std::to_string(X.get_cnt(1)));
  S.rem = t.total; S.ok_pim = ok;
  int i_dim = 0, i_bank = 0;
  t = X.chain([&](const Mark& m) {
    i_dim = dim(m, 0);
    int i = i_dim;
    m(i++); J.probe_window8(l_rank8, l_base, 9, N, So, SET, bm);
    i_bank = i;
    m(i++); J.select_ordered(bm, N, nullptr, ix, cnt);
    return rem(m, i, ix, cnt);
  });
  ok = same(result(), want, "Q8 gpubm");
  S.bm_match = X.bank_match("8", bm, N);
  report(X, "Q8", "gpubm", t, ok, S.bm_match ? "bitmap = bank bitmap" : "BITMAP DIFFERS");
  S.gpubm = t.total; S.ok_gpubm = ok;
  for (int i = 0; i < i_dim; ++i) S.gpubm_dim += t.ops[i];
  for (int i = i_dim; i < i_bank; ++i) S.gpubm_bank += t.ops[i];
  S.gpubm_rem = t.total - S.gpubm_dim - S.gpubm_bank;
  g_sum.push_back(S);
}

// ================================================================= Q10
static void run_q10(Ctx& x) {
  DECL;
  const size_t NO = X.NO, NC = X.NC;
  const int16_t lo = (int16_t)X.k("q10.lo"), hi = (int16_t)X.k("q10.hi");
  const int8_t rf = (int8_t)X.k("q10.rf");
  auto o_date = X.col<int16_t>("o_date", NO);
  auto o_cust = X.col<int32_t>("o_cust", NO);
  auto o_off = X.col<int32_t>("o_off", NO + 1);
  auto c_key = X.col<int32_t>("c_key", NC);
  auto c_bal = X.col<int32_t>("c_acctbal", NC);
  auto c_nat = X.col<int8_t>("c_nation", NC);
  const int W[4] = {25, 40, 15, 117};
  const char* WN[4] = {"c_name", "c_address", "c_phone", "c_comment"};
  uint8_t *str[4], *sout[4];
  for (int j = 0; j < 4; ++j) {
    str[j] = X.col<uint8_t>(WN[j], NC * W[j]);
    sout[j] = X.buf<uint8_t>(std::string("s_") + WN[j], 64 * W[j]);
  }
  auto n_name = X.col<uint8_t>("n_name", 25 * 25);
  uint8_t* nout = X.buf<uint8_t>("s_nname", 64 * 25);
  auto l_rank = X.col<int32_t>("li_rank", N);
  auto l_rank8 = X.col<uint8_t>("li_rank8", N);
  auto l_base = X.col<int32_t>("li_base", X.LB);
  auto l_rf = X.col<int8_t>("li_rf", N);
  auto l_price = X.col<int32_t>("li_price", N);
  auto l_disc = X.col<int8_t>("li_disc", N);
  uint32_t *So = X.mask("o", NO), *bm = X.mask("bm", N), *m2 = X.mask("m2", N), *mc = X.mask("c", NC);
  uint32_t *ix = X.buf<uint32_t>("ix", N), *ix1 = X.buf<uint32_t>("ix1", N), *ix2 = X.buf<uint32_t>("ix2", N);
  uint32_t *rows = X.buf<uint32_t>("rows", N), *pos = X.buf<uint32_t>("pos", N), *oid = X.buf<uint32_t>("oid", NO);
  uint32_t *cid = X.buf<uint32_t>("cid", NC), *win = X.buf<uint32_t>("win", X.LB * 8);
  int32_t *rk = X.buf<int32_t>("i32a", N), *p1 = X.buf<int32_t>("i32b", N), *omd = X.buf<int32_t>("i32c", N),
          *ck = X.buf<int32_t>("i32d", N), *okey = X.buf<int32_t>("i32e", 64), *obal = X.buf<int32_t>("i32f", 64),
          *onat32 = X.buf<int32_t>("i32g", 64);
  int8_t *d1 = X.buf<int8_t>("i8a", N), *onat = X.buf<int8_t>("i8b", 64), *r1 = X.buf<int8_t>("i8c", N);
  int64_t *rev = X.buf<int64_t>("i64a", N / 2), *grp = X.buf<int64_t>("i64b", NC), *orev = X.buf<int64_t>("i64d", 64);
  uint64_t* skey = X.buf<uint64_t>("u64a", N / 2);
  uint64_t* ko;
  uint32_t* vo;

  Stage dim = [&](const Mark& m, int i) {
    m(i++); o.cmp_mask<int16_t>(o_date, NO, nullptr, lo, hi, SET, So);
    return i;
  };
  Stage bank = [&](const Mark& m, int i) {
    m(i++); o.cmp_mask<int8_t>(l_rf, N, nullptr, rf, rf, SET, bm);
    m(i++); J.probe_window8(l_rank8, l_base, 9, N, So, AND, bm);
    return i;
  };
  Stage wins = [&](const Mark& m, int i) { m(i++); J.cut_windows(So, NO, l_base, X.LB, win); return i; };
  Rem rem = [&](const Mark& m, int i, const uint32_t* IX, uint32_t* c0) {
    m(i++); o.gather<int32_t>(l_rank, IX, c0, rk);
    m(i++); o.gather<int32_t>(l_price, IX, c0, p1);
    m(i++); o.gather<int8_t>(l_disc, IX, c0, d1);
    m(i++); o.rsub_const<int8_t>(d1, 100, c0, omd);
    m(i++); o.mul_wide<int32_t, int32_t>(p1, omd, c0, rev);
    m(i++); o.gather<int32_t>(o_cust, (const uint32_t*)rk, c0, ck);
    m(i++); o.groupby_sum_dense(ck, rev, c0, grp, (uint32_t)NC);
    m(i++); o.cmp_mask<int64_t>(grp, NC, nullptr, (int64_t)1, (int64_t)LLONG_MAX, SET, mc);
    m(i++); J.select_ordered(mc, NC, nullptr, cid, cnt + 1);
    m(i++); o.gather<int64_t>(grp, cid, cnt + 1, (int64_t*)skey);
    m(i++); J.sort_pairs_desc(skey, cid, cnt + 1, X.hp, &ko, &vo);
    m(i++); J.min_count(cnt + 2, cnt + 1, 20);
    m(i++); o.gather<int64_t>(grp, vo, cnt + 2, orev);
    m(i++); o.gather<int32_t>(c_key, vo, cnt + 2, okey);
    m(i++); o.gather<int32_t>(c_bal, vo, cnt + 2, obal);
    m(i++); o.gather<int8_t>(c_nat, vo, cnt + 2, onat);
    for (int j = 0; j < 4; ++j) { m(i++); o.gather_rows(str[j], W[j], vo, cnt + 2, sout[j]); }
    m(i++); o.affine_const<int8_t, int32_t>(onat, 1, 0, cnt + 2, 64, onat32);
    m(i++); o.gather_rows(n_name, 25, (const uint32_t*)onat32, cnt + 2, nout);
    return i;
  };
  Res result = [&]() {
    const uint32_t n = X.get_cnt(2);
    auto a = X.d2h(okey, n);
    auto b = X.d2h(orev, n);
    auto c = X.d2h(obal, n);
    auto d = X.d2h(onat, n);
    std::vector<long long> v;
    for (uint32_t i = 0; i < n; ++i) v.insert(v.end(), {a[i], b[i], c[i], d[i]});
    return v;
  };
  const auto want = X.ref(10);
  Summary S;
  S.q = "Q10";
  base_plan(X, S, "Q10", "W", [&](const Mark& m) {
    int i = bank(m, dim(m, 0));
    m(i++); J.select_ordered(bm, N, nullptr, ix, cnt);
    return rem(m, i, ix, cnt);
  }, result, want);
  base_plan(X, S, "Q10", "K", [&](const Mark& m) {
    int i = dim(m, 0);
    m(i++); o.cmp_mask<int8_t>(l_rf, N, nullptr, rf, rf, SET, bm);
    m(i++); J.probe_bitmap<int32_t>(l_rank, N, nullptr, So, AND, bm);
    m(i++); J.select_ordered(bm, N, nullptr, ix, cnt);
    return rem(m, i, ix, cnt);
  }, result, want);
  base_plan(X, S, "Q10", "O", [&](const Mark& m) {
    int i = dim(m, 0);
    m(i++); J.select_ordered(So, NO, nullptr, oid, cnt + 5);
    m(i++); J.expand_ranges(o_off, oid, NO, cnt + 5, rows, nullptr, cnt + 6, pos);
    m(i++); o.gather<int8_t>(l_rf, rows, cnt + 6, r1);
    m(i++); o.cmp_mask<int8_t>(r1, N, cnt + 6, rf, rf, SET, m2);
    m(i++); J.select_ordered(m2, N, cnt + 6, ix2, cnt);
    m(i++); o.gather<uint32_t>(rows, ix2, cnt, ix);
    return rem(m, i, ix, cnt);
  }, result, want, [&]() { return "orders " + std::to_string(X.get_cnt(5)) + " rows " + std::to_string(X.get_cnt(6)); });
  base_plan(X, S, "Q10", "J", [&](const Mark& m) {
    int i = dim(m, 0);
    m(i++); J.probe_window8(l_rank8, l_base, 9, N, So, SET, bm);
    m(i++); J.select_ordered(bm, N, nullptr, ix1, cnt + 5);
    m(i++); o.gather<int8_t>(l_rf, ix1, cnt + 5, r1);
    m(i++); o.cmp_mask<int8_t>(r1, N, cnt + 5, rf, rf, SET, m2);
    m(i++); J.select_ordered(m2, N, cnt + 5, ix2, cnt);
    m(i++); o.gather<uint32_t>(ix1, ix2, cnt, ix);
    return rem(m, i, ix, cnt);
  }, result, want, [&]() { return "after join " + std::to_string(X.get_cnt(5)); });
  pim_parts(X, S, "10", "Q10", dim, wins, bank, rem, bm, N, ix, result, want);
  g_sum.push_back(S);
}

// ================================================================= Q21
static void run_q21(Ctx& x) {
  DECL;
  const size_t NO = X.NO, NS = X.NS;
  const int8_t st = (int8_t)X.k("q21.status");
  const int32_t slo = X.k("q21.supp", 0), shi = X.k("q21.supp", 1);
  auto o_status = X.col<int8_t>("o_status", NO);
  auto o_off = X.col<int32_t>("o_off", NO + 1);
  auto s_key = X.col<int32_t>("s_key", NS);
  auto s_name = X.col<uint8_t>("s_name", NS * 25);
  auto l_rank = X.col<int32_t>("li_rank", N);
  auto l_rank8 = X.col<uint8_t>("li_rank8", N);
  auto l_base = X.col<int32_t>("li_base", X.LB);
  auto l_supp = X.col<int32_t>("li_supp", N);
  auto l_commit = X.col<int16_t>("li_commit", N);
  auto l_rcpt = X.col<int16_t>("li_receipt", N);
  uint32_t *So = X.mask("o", NO), *bm = X.mask("bm", N), *m2 = X.mask("m2", N), *lm = X.mask("m3", N),
           *ms = X.mask("s", NS);
  uint32_t *ix = X.buf<uint32_t>("ix", N), *ix1 = X.buf<uint32_t>("ix1", N), *ix2 = X.buf<uint32_t>("ix2", N);
  uint32_t *rows = X.buf<uint32_t>("rows", N), *pos = X.buf<uint32_t>("pos", N), *seg = X.buf<uint32_t>("seg", N);
  uint32_t *run = X.buf<uint32_t>("run", N), *sid = X.buf<uint32_t>("sid", NS), *win = X.buf<uint32_t>("win", X.LB * 8);
  int32_t *rk = X.buf<int32_t>("i32a", N), *sk = X.buf<int32_t>("i32b", N), *uo = X.buf<int32_t>("i32c", N),
          *as = X.buf<int32_t>("i32d", N), *t1 = X.buf<int32_t>("i32e", N), *mn_a = X.buf<int32_t>("i32f", N),
          *mx_a = X.buf<int32_t>("i32g", N), *mn_l = X.buf<int32_t>("i32h", N), *mx_l = X.buf<int32_t>("i32i", N),
          *ga = X.buf<int32_t>("i32j", N), *gb = X.buf<int32_t>("i32k", N), *gc = X.buf<int32_t>("i32l", N),
          *gd = X.buf<int32_t>("i32m", N), *s2 = X.buf<int32_t>("i32n", N), *okey = X.buf<int32_t>("i32o", 128);
  int16_t *c1 = X.buf<int16_t>("i16a", N), *r1 = X.buf<int16_t>("i16b", N);
  int64_t *cg = X.buf<int64_t>("i64b", NS), *cv = X.buf<int64_t>("i64a", NS), *ts = X.buf<int64_t>("i64c", NS),
          *ocnt = X.buf<int64_t>("i64d", 128);
  uint64_t* skey = X.buf<uint64_t>("u64a", NS);
  uint8_t* nout = X.buf<uint8_t>("s_sname", 128 * 25);
  uint64_t* ko;
  uint32_t* vo;

  Stage dim = [&](const Mark& m, int i) {
    m(i++); o.cmp_mask<int8_t>(o_status, NO, nullptr, st, st, SET, So);
    return i;
  };
  Stage bank = [&](const Mark& m, int i) {
    m(i++); J.probe_window8(l_rank8, l_base, 9, N, So, SET, bm);
    m(i++); J.cmp2_op<int16_t, int16_t>(l_commit, l_rcpt, N, nullptr, LT, AND, bm);
    m(i++); o.cmp_mask<int32_t>(l_supp, N, nullptr, slo, shi, AND, bm);
    return i;
  };
  Stage wins = [&](const Mark& m, int i) { m(i++); J.cut_windows(So, NO, l_base, X.LB, win); return i; };
  // l1 candidates IX (ordered); EXISTS / NOT EXISTS over all lines of the candidates' orders
  Rem rem = [&](const Mark& m, int i, const uint32_t* IX, uint32_t* c0) {
    m(i++); o.gather<int32_t>(l_rank, IX, c0, rk);
    m(i++); o.gather<int32_t>(l_supp, IX, c0, sk);
    m(i++); J.run_ids<int32_t>(rk, N, c0, run, uo, cnt + 1);
    m(i++); J.expand_ranges(o_off, (const uint32_t*)uo, N, cnt + 1, rows, seg, cnt + 2, pos);
    m(i++); o.gather<int32_t>(l_supp, rows, cnt + 2, as);
    m(i++); o.gather<int16_t>(l_commit, rows, cnt + 2, c1);
    m(i++); o.gather<int16_t>(l_rcpt, rows, cnt + 2, r1);
    m(i++); J.cmp2_op<int16_t, int16_t>(c1, r1, N, cnt + 2, LT, SET, lm);
    m(i++); J.fill<int32_t>(mn_a, INT_MAX, N, cnt + 1);
    m(i++); J.fill<int32_t>(mx_a, INT_MIN, N, cnt + 1);
    m(i++); J.fill<int32_t>(mn_l, INT_MAX, N, cnt + 1);
    m(i++); J.fill<int32_t>(mx_l, INT_MIN, N, cnt + 1);
    m(i++); J.seg_reduce<int32_t, int32_t>(seg, as, N, cnt + 2, RMIN, mn_a);
    m(i++); J.seg_reduce<int32_t, int32_t>(seg, as, N, cnt + 2, RMAX, mx_a);
    m(i++); J.where_val<int32_t>(lm, as, INT_MAX, N, cnt + 2, t1);
    m(i++); J.seg_reduce<int32_t, int32_t>(seg, t1, N, cnt + 2, RMIN, mn_l);
    m(i++); J.where_val<int32_t>(lm, as, INT_MIN, N, cnt + 2, t1);
    m(i++); J.seg_reduce<int32_t, int32_t>(seg, t1, N, cnt + 2, RMAX, mx_l);
    m(i++); o.gather<int32_t>(mn_a, run, c0, ga);
    m(i++); o.gather<int32_t>(mx_a, run, c0, gb);
    m(i++); o.gather<int32_t>(mn_l, run, c0, gc);
    m(i++); o.gather<int32_t>(mx_l, run, c0, gd);
    m(i++); J.cmp2_op<int32_t, int32_t>(ga, sk, N, c0, NE, SET, m2);     // another supplier in the order
    m(i++); J.cmp2_op<int32_t, int32_t>(gb, sk, N, c0, NE, OR, m2);
    m(i++); J.cmp2_op<int32_t, int32_t>(gc, sk, N, c0, EQ, AND, m2);     // no late line of another supplier
    m(i++); J.cmp2_op<int32_t, int32_t>(gd, sk, N, c0, EQ, AND, m2);
    m(i++); J.select_ordered(m2, N, c0, ix2, cnt + 3);
    m(i++); o.gather<int32_t>(sk, ix2, cnt + 3, s2);
    m(i++); J.groupby_count_global(s2, N, cnt + 3, cg, (uint32_t)NS);
    m(i++); o.cmp_mask<int64_t>(cg, NS, nullptr, (int64_t)1, (int64_t)LLONG_MAX, SET, ms);
    m(i++); J.select_ordered(ms, NS, nullptr, sid, cnt + 4);
    m(i++); o.gather<int64_t>(cg, sid, cnt + 4, cv);
    m(i++); J.affine64<uint32_t>(sid, -1, (1 << 20) - 1, NS, cnt + 4, ts);
    m(i++); J.shl_or64(cv, 20, ts, NS, cnt + 4, skey);
    m(i++); J.sort_pairs_desc(skey, sid, cnt + 4, X.hp, &ko, &vo);
    m(i++); J.min_count(cnt + 5, cnt + 4, 100);
    m(i++); o.gather<int32_t>(s_key, vo, cnt + 5, okey);
    m(i++); o.gather<int64_t>(cg, vo, cnt + 5, ocnt);
    m(i++); o.gather_rows(s_name, 25, vo, cnt + 5, nout);
    return i;
  };
  Res result = [&]() {
    const uint32_t n = X.get_cnt(5);
    auto a = X.d2h(okey, n);
    auto b = X.d2h(ocnt, n);
    std::vector<long long> v;
    for (uint32_t i = 0; i < n; ++i) v.insert(v.end(), {a[i], b[i]});
    return v;
  };
  const auto want = X.ref(21);
  Summary S;
  S.q = "Q21";
  auto note = [&]() {
    return "cand orders " + std::to_string(X.get_cnt(1)) + " lines " + std::to_string(X.get_cnt(2)) + " l1 " +
           std::to_string(X.get_cnt(3));
  };
  base_plan(X, S, "Q21", "W", [&](const Mark& m) {
    int i = bank(m, dim(m, 0));
    m(i++); J.select_ordered(bm, N, nullptr, ix, cnt);
    return rem(m, i, ix, cnt);
  }, result, want, note);
  base_plan(X, S, "Q21", "K", [&](const Mark& m) {
    int i = dim(m, 0);
    m(i++); J.probe_bitmap<int32_t>(l_rank, N, nullptr, So, SET, bm);
    m(i++); J.cmp2_op<int16_t, int16_t>(l_commit, l_rcpt, N, nullptr, LT, AND, bm);
    m(i++); o.cmp_mask<int32_t>(l_supp, N, nullptr, slo, shi, AND, bm);
    m(i++); J.select_ordered(bm, N, nullptr, ix, cnt);
    return rem(m, i, ix, cnt);
  }, result, want);
  base_plan(X, S, "Q21", "F", [&](const Mark& m) {   // supplier range first, then the row compare and the join
    int i = dim(m, 0);
    m(i++); o.cmp_mask<int32_t>(l_supp, N, nullptr, slo, shi, SET, bm);
    m(i++); J.select_ordered(bm, N, nullptr, ix1, cnt + 6);
    m(i++); o.gather<int16_t>(l_commit, ix1, cnt + 6, c1);
    m(i++); o.gather<int16_t>(l_rcpt, ix1, cnt + 6, r1);
    m(i++); o.gather<int32_t>(l_rank, ix1, cnt + 6, rk);
    m(i++); J.cmp2_op<int16_t, int16_t>(c1, r1, N, cnt + 6, LT, SET, m2);
    m(i++); J.probe_bitmap<int32_t>(rk, N, cnt + 6, So, AND, m2);
    m(i++); J.select_ordered(m2, N, cnt + 6, ix2, cnt);
    m(i++); o.gather<uint32_t>(ix1, ix2, cnt, ix);
    return rem(m, i, ix, cnt);
  }, result, want, [&]() { return "after supplier " + std::to_string(X.get_cnt(6)); });
  pim_parts(X, S, "21", "Q21", dim, wins, bank, rem, bm, N, ix, result, want, note);
  g_sum.push_back(S);
}

// ================================================================= Q2 (partsupp, sorted on part)
static void run_q2(Ctx& x) {
  DECL;
  const size_t NP = X.NP, NPS = X.NPS, NS = X.NS;
  const int8_t size = (int8_t)X.k("q2.size");
  const int32_t slo = X.k("q2.supp", 0), shi = X.k("q2.supp", 1);
  std::vector<long long> brass(X.K["q2.brass"]);
  uint32_t* tab = X.table8("q2", brass);
  auto p_size = X.col<int8_t>("p_size", NP);
  auto p_type = X.col<int8_t>("p_type", NP);
  auto p_mfgr = X.col<uint8_t>("p_mfgr", NP * 25);
  auto s_key = X.col<int32_t>("s_key", NS);
  auto s_bal = X.col<int32_t>("s_acctbal", NS);
  auto s_nat = X.col<int8_t>("s_nation", NS);
  auto n_rank = X.col<int8_t>("n_namerank", 25);
  auto n_name = X.col<uint8_t>("n_name", 25 * 25);
  const int W[4] = {25, 40, 15, 101};
  const char* WN[4] = {"s_name", "s_address", "s_phone", "s_comment"};
  uint8_t *str[4], *sout[4];
  for (int j = 0; j < 4; ++j) {
    str[j] = X.col<uint8_t>(WN[j], NS * W[j]);
    sout[j] = X.buf<uint8_t>(std::string("o_") + WN[j], 128 * W[j]);
  }
  uint8_t *mout = X.buf<uint8_t>("o_mfgr", 128 * 25), *nout = X.buf<uint8_t>("o_nname", 128 * 25);
  auto ps_part = X.col<int32_t>("ps_part", NPS);
  auto ps_rank8 = X.col<uint8_t>("ps_rank8", NPS);
  auto ps_base = X.col<int32_t>("ps_base", X.PB);
  auto ps_off = X.col<int32_t>("ps_off", NP + 1);
  auto ps_supp = X.col<int32_t>("ps_supp", NPS);
  auto ps_cost = X.col<int32_t>("ps_cost", NPS);
  uint32_t *Sp = X.mask("p", NP), *bm = X.mask("bm", NPS), *m2 = X.mask("m2", NPS);
  uint32_t *ix = X.buf<uint32_t>("ix", NPS), *ix1 = X.buf<uint32_t>("ix1", NPS), *ix2 = X.buf<uint32_t>("ix2", NPS);
  uint32_t *rows = X.buf<uint32_t>("rows", NPS), *pos = X.buf<uint32_t>("pos", NPS), *pid = X.buf<uint32_t>("oid", NP);
  uint32_t *run = X.buf<uint32_t>("run", NPS), *sval = X.buf<uint32_t>("sval", NPS), *win = X.buf<uint32_t>("win", X.PB * 8);
  int32_t *pk = X.buf<int32_t>("i32a", NPS), *sk = X.buf<int32_t>("i32b", NPS), *cs = X.buf<int32_t>("i32c", NPS),
          *up = X.buf<int32_t>("i32d", NPS), *mn = X.buf<int32_t>("i32e", NPS), *mr = X.buf<int32_t>("i32f", NPS),
          *pk2 = X.buf<int32_t>("i32g", NPS), *sk2 = X.buf<int32_t>("i32h", NPS), *ab = X.buf<int32_t>("i32i", NPS),
          *okk = X.buf<int32_t>("i32j", NPS), *p1 = X.buf<int32_t>("i32k", NPS), *tsk = X.buf<int32_t>("i32l", 128),
          *tpk = X.buf<int32_t>("i32m", 128), *tbal = X.buf<int32_t>("i32n", 128), *tkey = X.buf<int32_t>("i32o", 128),
          *tnat = X.buf<int32_t>("i32p", 128);
  int8_t *sn = X.buf<int8_t>("i8a", NPS), *nr = X.buf<int8_t>("i8b", NPS), *tn8 = X.buf<int8_t>("i8c", 128);
  int64_t *a1 = X.buf<int64_t>("i64a", NPS), *a2 = X.buf<int64_t>("i64b", NPS), *a3 = X.buf<int64_t>("i64c", NPS),
          *a4 = X.buf<int64_t>("i64d", NPS);
  uint64_t *k1 = X.buf<uint64_t>("u64a", NPS), *k2 = X.buf<uint64_t>("u64b", NPS);
  uint64_t* ko;
  uint32_t* vo;

  Stage dim = [&](const Mark& m, int i) {
    m(i++); o.cmp_mask<int8_t>(p_size, NP, nullptr, size, size, SET, Sp);
    m(i++); J.in_set8((const uint8_t*)p_type, NP, nullptr, tab, AND, Sp);
    return i;
  };
  Stage bank = [&](const Mark& m, int i) {
    m(i++); J.probe_window8(ps_rank8, ps_base, 9, NPS, Sp, SET, bm);
    m(i++); o.cmp_mask<int32_t>(ps_supp, NPS, nullptr, slo, shi, AND, bm);
    return i;
  };
  Stage wins = [&](const Mark& m, int i) { m(i++); J.cut_windows(Sp, NP, ps_base, X.PB, win); return i; };
  Rem rem = [&](const Mark& m, int i, const uint32_t* IX, uint32_t* c0) {
    m(i++); o.gather<int32_t>(ps_part, IX, c0, pk);
    m(i++); o.gather<int32_t>(ps_supp, IX, c0, sk);
    m(i++); o.gather<int32_t>(ps_cost, IX, c0, cs);
    m(i++); J.run_ids<int32_t>(pk, NPS, c0, run, up, cnt + 1);         // min cost per part (rows sorted on part)
    m(i++); J.fill<int32_t>(mn, INT_MAX, NPS, cnt + 1);
    m(i++); J.seg_reduce<int32_t, int32_t>(run, cs, NPS, c0, RMIN, mn);
    m(i++); o.gather<int32_t>(mn, run, c0, mr);
    m(i++); J.cmp2_op<int32_t, int32_t>(cs, mr, NPS, c0, EQ, SET, m2);
    m(i++); J.select_ordered(m2, NPS, c0, ix2, cnt + 2);
    m(i++); o.gather<int32_t>(pk, ix2, cnt + 2, pk2);
    m(i++); o.gather<int32_t>(sk, ix2, cnt + 2, sk2);
    m(i++); o.gather<int32_t>(s_bal, (const uint32_t*)sk2, cnt + 2, ab);
    m(i++); o.gather<int8_t>(s_nat, (const uint32_t*)sk2, cnt + 2, sn);
    m(i++); o.affine_const<int8_t, int32_t>(sn, 1, 0, cnt + 2, NPS, p1);
    m(i++); o.gather<int8_t>(n_rank, (const uint32_t*)p1, cnt + 2, nr);
    m(i++); o.gather<int32_t>(s_key, (const uint32_t*)sk2, cnt + 2, okk);
    // sort key: s_acctbal desc, n_name asc, s_name asc (= original key), p_partkey asc
    m(i++); J.affine64<int32_t>(ab, 1, 100000, NPS, cnt + 2, a1);
    m(i++); J.affine64<int8_t>(nr, -1, 31, NPS, cnt + 2, a2);
    m(i++); J.affine64<int32_t>(okk, -1, (1 << 17) - 1, NPS, cnt + 2, a3);
    m(i++); J.affine64<int32_t>(pk2, -1, (1 << 21) - 1, NPS, cnt + 2, a4);
    m(i++); J.shl_or64(a1, 5, a2, NPS, cnt + 2, k1);
    m(i++); J.shl_or64((const int64_t*)k1, 17, a3, NPS, cnt + 2, k2);
    m(i++); J.shl_or64((const int64_t*)k2, 21, a4, NPS, cnt + 2, k1);
    m(i++); J.iota(sval, NPS, cnt + 2);
    m(i++); J.sort_pairs_desc(k1, sval, cnt + 2, X.hp, &ko, &vo);
    m(i++); J.min_count(cnt + 3, cnt + 2, 100);
    m(i++); o.gather<int32_t>(sk2, vo, cnt + 3, tsk);
    m(i++); o.gather<int32_t>(pk2, vo, cnt + 3, tpk);
    m(i++); o.gather<int32_t>(ab, vo, cnt + 3, tbal);
    m(i++); o.gather<int32_t>(okk, vo, cnt + 3, tkey);
    m(i++); o.gather<int8_t>(sn, vo, cnt + 3, tn8);
    m(i++); o.affine_const<int8_t, int32_t>(tn8, 1, 0, cnt + 3, 128, tnat);
    for (int j = 0; j < 4; ++j) { m(i++); o.gather_rows(str[j], W[j], (const uint32_t*)tsk, cnt + 3, sout[j]); }
    m(i++); o.gather_rows(p_mfgr, 25, (const uint32_t*)tpk, cnt + 3, mout);
    m(i++); o.gather_rows(n_name, 25, (const uint32_t*)tnat, cnt + 3, nout);
    return i;
  };
  Res result = [&]() {
    const uint32_t n = X.get_cnt(3);
    auto a = X.d2h(tbal, n), b = X.d2h(tkey, n), c = X.d2h(tnat, n), d = X.d2h(tpk, n);
    std::vector<long long> v;
    for (uint32_t i = 0; i < n; ++i) v.insert(v.end(), {a[i], b[i], c[i], (long long)d[i] + 1});
    return v;
  };
  const auto want = X.ref(2);
  Summary S;
  S.q = "Q2";
  base_plan(X, S, "Q2", "W", [&](const Mark& m) {
    int i = bank(m, dim(m, 0));
    m(i++); J.select_ordered(bm, NPS, nullptr, ix, cnt);
    return rem(m, i, ix, cnt);
  }, result, want);
  base_plan(X, S, "Q2", "K", [&](const Mark& m) {
    int i = dim(m, 0);
    m(i++); J.probe_bitmap<int32_t>(ps_part, NPS, nullptr, Sp, SET, bm);
    m(i++); o.cmp_mask<int32_t>(ps_supp, NPS, nullptr, slo, shi, AND, bm);
    m(i++); J.select_ordered(bm, NPS, nullptr, ix, cnt);
    return rem(m, i, ix, cnt);
  }, result, want);
  base_plan(X, S, "Q2", "O", [&](const Mark& m) {
    int i = dim(m, 0);
    m(i++); J.select_ordered(Sp, NP, nullptr, pid, cnt + 5);
    m(i++); J.expand_ranges(ps_off, pid, NP, cnt + 5, rows, nullptr, cnt + 6, pos);
    m(i++); o.gather<int32_t>(ps_supp, rows, cnt + 6, p1);
    m(i++); o.cmp_mask<int32_t>(p1, NPS, cnt + 6, slo, shi, SET, m2);
    m(i++); J.select_ordered(m2, NPS, cnt + 6, ix2, cnt);
    m(i++); o.gather<uint32_t>(rows, ix2, cnt, ix);
    return rem(m, i, ix, cnt);
  }, result, want, [&]() { return "parts " + std::to_string(X.get_cnt(5)) + " rows " + std::to_string(X.get_cnt(6)); });
  (void)ix1;
  pim_parts(X, S, "2", "Q2", dim, wins, bank, rem, bm, NPS, ix, result, want);
  g_sum.push_back(S);
}

// ================================================================= Q17 (part only: no bank filter without copied columns)
static void run_q17(Ctx& x) {
  DECL;
  const size_t NP = X.NP;
  const int8_t br = (int8_t)X.k("q17.brand"), ct = (int8_t)X.k("q17.cont");
  auto p_brand = X.col<int8_t>("p_brand", NP);
  auto p_cont = X.col<int8_t>("p_container", NP);
  auto l_part = X.col<int32_t>("li_part", N);
  auto l_qty = X.col<int8_t>("li_qty", N);
  auto l_price = X.col<int32_t>("li_price", N);
  uint32_t *Sp = X.mask("p", NP), *bm = X.mask("bm", N), *m2 = X.mask("m2", N), *S2 = X.buf<uint32_t>("sum2", 9000);
  uint32_t *ix = X.buf<uint32_t>("ix", N), *ix2 = X.buf<uint32_t>("ix2", N);
  int32_t *pk = X.buf<int32_t>("i32a", N), *p1 = X.buf<int32_t>("i32b", N), *p2 = X.buf<int32_t>("i32c", N);
  int8_t* q1 = X.buf<int8_t>("i8a", N);
  int64_t *q64 = X.buf<int64_t>("i64a", N / 2), *sq = X.buf<int64_t>("i64b", NP), *cp = X.buf<int64_t>("i64c", NP),
          *sqr = X.buf<int64_t>("i64d", N / 2), *cnr = X.buf<int64_t>("i64e", N / 2), *t = X.buf<int64_t>("i64f", N / 2),
          *lhs = X.buf<int64_t>("i64g", N / 2), *pv = X.buf<int64_t>("i64h", N / 2);
  unsigned long long* sum = X.buf<unsigned long long>("sum", 1);
  Stage dim = [&](const Mark& m, int i) {
    m(i++); o.cmp_mask<int8_t>(p_brand, NP, nullptr, br, br, SET, Sp);
    m(i++); o.cmp_mask<int8_t>(p_cont, NP, nullptr, ct, ct, AND, Sp);
    return i;
  };
  Rem rem = [&](const Mark& m, int i, const uint32_t* IX, uint32_t* c0) {
    m(i++); o.gather<int32_t>(l_part, IX, c0, pk);
    m(i++); o.gather<int8_t>(l_qty, IX, c0, q1);
    m(i++); o.gather<int32_t>(l_price, IX, c0, p1);
    m(i++); J.affine64<int8_t>(q1, 1, 0, N, c0, q64);
    m(i++); o.groupby_sum_dense(pk, q64, c0, sq, (uint32_t)NP);          // per-part sum and count of quantity
    m(i++); J.groupby_count_global(pk, N, c0, cp, (uint32_t)NP);
    m(i++); o.gather<int64_t>(sq, (const uint32_t*)pk, c0, sqr);
    m(i++); o.gather<int64_t>(cp, (const uint32_t*)pk, c0, cnr);
    m(i++); o.mul<int8_t, int64_t, int64_t>(q1, cnr, c0, N, t);
    m(i++); J.affine64<int64_t>(t, 5, 0, N, c0, lhs);                    // qty < 0.2 avg  <=>  5 qty cnt < sum
    m(i++); J.cmp2_op<int64_t, int64_t>(lhs, sqr, N, c0, LT, SET, m2);
    m(i++); J.select_ordered(m2, N, c0, ix2, cnt + 1);
    m(i++); o.gather<int32_t>(p1, ix2, cnt + 1, p2);
    m(i++); J.affine64<int32_t>(p2, 1, 0, N, cnt + 1, pv);
    m(i++); o.reduce_sum(pv, cnt + 1, sum);
    return i;
  };
  Res result = [&]() { return std::vector<long long>{(long long)X.d2h(sum, 1)[0]}; };
  const auto want = X.ref(17);
  Summary S;
  S.q = "Q17";
  S.has_pim = false;
  base_plan(X, S, "Q17", "K", [&](const Mark& m) {
    int i = dim(m, 0);
    m(i++); J.probe_bitmap2<int32_t>(l_part, N, nullptr, Sp, NP, SET, bm, S2);
    m(i++); J.select_ordered(bm, N, nullptr, ix, cnt);
    return rem(m, i, ix, cnt);
  }, result, want, [&]() { return "after part " + std::to_string(X.get_cnt(0)); });
  S.surv = X.get_cnt(0);
  g_sum.push_back(S);
}

// ================================================================= Q19 (part predicates on the GPU)
static void run_q19(Ctx& x) {
  DECL;
  const size_t NP = X.NP;
  uint32_t* tmode = X.table8("q19m", X.K["q19.mode"]);
  const int8_t instr = (int8_t)X.k("q19.instr"), qlo = (int8_t)X.k("q19.qlo"), qhi = (int8_t)X.k("q19.qhi");
  int g[3][9];
  uint32_t* tc[3];
  for (int j = 0; j < 3; ++j) {
    for (int k = 0; k < 9; ++k) g[j][k] = (int)X.k("q19.g" + std::to_string(j), k);
    tc[j] = X.table8("q19c" + std::to_string(j), {g[j][5], g[j][6], g[j][7], g[j][8]});
  }
  auto p_brand = X.col<int8_t>("p_brand", NP);
  auto p_cont = X.col<int8_t>("p_container", NP);
  auto p_size = X.col<int8_t>("p_size", NP);
  auto l_part = X.col<int32_t>("li_part", N);
  auto l_qty = X.col<int8_t>("li_qty", N);
  auto l_price = X.col<int32_t>("li_price", N);
  auto l_disc = X.col<int8_t>("li_disc", N);
  auto l_mode = X.col<int8_t>("li_mode", N);
  auto l_instr = X.col<int8_t>("li_instr", N);
  uint32_t *Sp = X.mask("p", NP), *gp = X.mask("p2", NP), *bm = X.mask("bm", N), *res = X.mask("m2", N),
           *gm = X.mask("m3", N), *S2 = X.buf<uint32_t>("sum2", 9000);
  uint32_t *ix = X.buf<uint32_t>("ix", N), *ix2 = X.buf<uint32_t>("ix2", N), *ix3 = X.buf<uint32_t>("ix3", N);
  int32_t *pk = X.buf<int32_t>("i32a", N), *p1 = X.buf<int32_t>("i32b", N), *omd = X.buf<int32_t>("i32c", N);
  int8_t *q1 = X.buf<int8_t>("i8a", N), *b1 = X.buf<int8_t>("i8b", N), *c1 = X.buf<int8_t>("i8c", N),
         *z1 = X.buf<int8_t>("i8d", N), *d1 = X.buf<int8_t>("i8e", N);
  int64_t* rev = X.buf<int64_t>("i64a", N / 2);
  unsigned long long* sum = X.buf<unsigned long long>("sum", 1);
  Stage dim = [&](const Mark&, int i) { return i; };
  Stage wins = [&](const Mark&, int i) { return i; };
  Stage bank = [&](const Mark& m, int i) {
    m(i++); J.in_set8((const uint8_t*)l_mode, N, nullptr, tmode, SET, bm);
    m(i++); o.cmp_mask<int8_t>(l_instr, N, nullptr, instr, instr, AND, bm);
    m(i++); o.cmp_mask<int8_t>(l_qty, N, nullptr, qlo, qhi, AND, bm);
    return i;
  };
  Rem rem = [&](const Mark& m, int i, const uint32_t* IX, uint32_t* c0) {
    m(i++); o.gather<int32_t>(l_part, IX, c0, pk);
    m(i++); o.gather<int8_t>(l_qty, IX, c0, q1);
    m(i++); o.gather<int8_t>(p_brand, (const uint32_t*)pk, c0, b1);
    m(i++); o.gather<int8_t>(p_cont, (const uint32_t*)pk, c0, c1);
    m(i++); o.gather<int8_t>(p_size, (const uint32_t*)pk, c0, z1);
    for (int j = 0; j < 3; ++j) {
      uint32_t* mm = j == 0 ? res : gm;
      m(i++); o.cmp_mask<int8_t>(b1, N, c0, (int8_t)g[j][0], (int8_t)g[j][0], SET, mm);
      m(i++); J.in_set8((const uint8_t*)c1, N, c0, tc[j], AND, mm);
      m(i++); o.cmp_mask<int8_t>(q1, N, c0, (int8_t)g[j][1], (int8_t)g[j][2], AND, mm);
      m(i++); o.cmp_mask<int8_t>(z1, N, c0, (int8_t)g[j][3], (int8_t)g[j][4], AND, mm);
      if (j) { m(i++); o.mask_logic(res, gm, N, c0, OR, res); }
    }
    m(i++); J.select_ordered(res, N, c0, ix2, cnt + 1);
    m(i++); o.gather<uint32_t>(IX, ix2, cnt + 1, ix3);
    m(i++); o.gather<int32_t>(l_price, ix3, cnt + 1, p1);
    m(i++); o.gather<int8_t>(l_disc, ix3, cnt + 1, d1);
    m(i++); o.rsub_const<int8_t>(d1, 100, cnt + 1, omd);
    m(i++); o.mul_wide<int32_t, int32_t>(p1, omd, cnt + 1, rev);
    m(i++); o.reduce_sum(rev, cnt + 1, sum);
    return i;
  };
  Res result = [&]() { return std::vector<long long>{(long long)X.d2h(sum, 1)[0]}; };
  const auto want = X.ref(19);
  Summary S;
  S.q = "Q19";
  base_plan(X, S, "Q19", "F", [&](const Mark& m) {
    int i = bank(m, 0);
    m(i++); J.select_ordered(bm, N, nullptr, ix, cnt);
    return rem(m, i, ix, cnt);
  }, result, want);
  // P: part superset bitmap (OR of the three part-only conditions) probed over the full l_partkey column first
  base_plan(X, S, "Q19", "P", [&](const Mark& m) {
    int i = 0;
    for (int j = 0; j < 3; ++j) {
      uint32_t* mm = j == 0 ? Sp : gp;
      m(i++); o.cmp_mask<int8_t>(p_brand, NP, nullptr, (int8_t)g[j][0], (int8_t)g[j][0], SET, mm);
      m(i++); J.in_set8((const uint8_t*)p_cont, NP, nullptr, tc[j], AND, mm);
      m(i++); o.cmp_mask<int8_t>(p_size, NP, nullptr, (int8_t)g[j][3], (int8_t)g[j][4], AND, mm);
      if (j) { m(i++); o.mask_logic(Sp, gp, NP, nullptr, OR, Sp); }
    }
    m(i++); J.probe_bitmap2<int32_t>(l_part, N, nullptr, Sp, NP, SET, bm, S2);
    m(i++); J.in_set8((const uint8_t*)l_mode, N, nullptr, tmode, AND, bm);
    m(i++); o.cmp_mask<int8_t>(l_instr, N, nullptr, instr, instr, AND, bm);
    m(i++); o.cmp_mask<int8_t>(l_qty, N, nullptr, qlo, qhi, AND, bm);
    m(i++); J.select_ordered(bm, N, nullptr, ix, cnt);
    return rem(m, i, ix, cnt);
  }, result, want, [&]() { return "after part superset and row filters " + std::to_string(X.get_cnt(0)); });
  pim_parts(X, S, "19", "Q19", dim, wins, bank, rem, bm, N, ix, result, want,
            [&]() { return "after part " + std::to_string(X.get_cnt(1)); });
  g_sum.push_back(S);
}



// ================================================================= Q20 (partsupp sorted on part; part name LIKE on the GPU)
static void run_q20(Ctx& x) {
  DECL;
  const size_t NP = X.NP, NPS = X.NPS, NS = X.NS;
  const int32_t slo = X.k("q20.supp", 0), shi = X.k("q20.supp", 1);
  const int16_t lo = (int16_t)X.k("q20.lo"), hi = (int16_t)X.k("q20.hi");
  std::vector<uint8_t> pre;
  for (long long c : X.K["q20.prefix"]) pre.push_back((uint8_t)c);
  uint8_t* d_pre = X.buf<uint8_t>("pre", 64);
  CK(cudaMemcpy(d_pre, pre.data(), pre.size(), cudaMemcpyHostToDevice));
  const int plen = (int)pre.size();
  auto p_name = X.col<uint8_t>("p_name", NP * 56);
  auto s_key = X.col<int32_t>("s_key", NS);
  auto s_name = X.col<uint8_t>("s_name", NS * 25);
  auto s_addr = X.col<uint8_t>("s_address", NS * 40);
  auto ps_part = X.col<int32_t>("ps_part", NPS);
  auto ps_rank8 = X.col<uint8_t>("ps_rank8", NPS);
  auto ps_base = X.col<int32_t>("ps_base", X.PB);
  auto ps_off = X.col<int32_t>("ps_off", NP + 1);
  auto ps_supp = X.col<int32_t>("ps_supp", NPS);
  auto ps_avail = X.col<int32_t>("ps_avail", NPS);
  auto l_part = X.col<int32_t>("li_part", N);
  auto l_supp = X.col<int32_t>("li_supp", N);
  auto l_ship = X.col<int16_t>("li_ship", N);
  auto l_qty = X.col<int8_t>("li_qty", N);
  uint32_t *Sp = X.mask("p", NP), *bm = X.mask("bm2", NPS), *m2 = X.mask("m2", N), *lm = X.mask("bm", N),
           *m3 = X.mask("m3", N), *Ss = X.mask("s", NS), *S2 = X.buf<uint32_t>("sum2", 9000);
  uint32_t *ix = X.buf<uint32_t>("ixp", NPS), *ixp2 = X.buf<uint32_t>("ix2p", NPS), *rows = X.buf<uint32_t>("rows", N),
           *pos = X.buf<uint32_t>("pos", N), *pid = X.buf<uint32_t>("oid", NP), *li = X.buf<uint32_t>("ix", N),
           *li1 = X.buf<uint32_t>("ix1", N), *li2 = X.buf<uint32_t>("ix2", N), *ci = X.buf<uint32_t>("ix3", N),
           *sid = X.buf<uint32_t>("sid", NS), *crow = X.buf<uint32_t>("ix4", NPS);
  uint32_t* win = X.buf<uint32_t>("win", X.PB * 8);
  int32_t *pk = X.buf<int32_t>("i32a", N), *sk = X.buf<int32_t>("i32b", N), *psr = X.buf<int32_t>("i32c", N),
          *av = X.buf<int32_t>("i32d", NPS), *sk2 = X.buf<int32_t>("i32e", NPS), *t32 = X.buf<int32_t>("i32f", N),
          *okey = X.buf<int32_t>("i32g", NS);
  int8_t* q1 = X.buf<int8_t>("i8a", N);
  int16_t* sh = X.buf<int16_t>("i16a", N);
  int64_t *q64 = X.buf<int64_t>("i64a", N / 2), *sq = X.buf<int64_t>("i64b", NPS), *cq = X.buf<int64_t>("i64c", NPS),
          *one = X.buf<int64_t>("i64d", N / 2), *av2 = X.buf<int64_t>("i64e", NPS);
  uint8_t *nout = X.buf<uint8_t>("o_sname", NS * 25), *aout = X.buf<uint8_t>("o_saddr", NS * 40);

  Stage dim = [&](const Mark& m, int i) {
    m(i++); J.prefix_mask(p_name, 56, NP, d_pre, plen, SET, Sp);
    return i;
  };
  Stage bank = [&](const Mark& m, int i) {
    m(i++); J.probe_window8(ps_rank8, ps_base, 9, NPS, Sp, SET, bm);
    m(i++); o.cmp_mask<int32_t>(ps_supp, NPS, nullptr, slo, shi, AND, bm);
    return i;
  };
  Stage wins = [&](const Mark& m, int i) { m(i++); J.cut_windows(Sp, NP, ps_base, X.PB, win); return i; };
  // lineitem side: rows with part in Sp, supplier in CANADA, shipdate in 1994 -> li (ordered), cnt[1]
  auto li_plan = [&](const Mark& m, int i, int plan) {
    if (plan == 0) {          // part probe first over the full column (two-level bitmap), then the two row filters
      m(i++); J.probe_bitmap2<int32_t>(l_part, N, nullptr, Sp, NP, SET, lm, S2);
      m(i++); o.cmp_mask<int16_t>(l_ship, N, nullptr, lo, hi, AND, lm);
      m(i++); o.cmp_mask<int32_t>(l_supp, N, nullptr, slo, shi, AND, lm);
      m(i++); J.select_ordered(lm, N, nullptr, li, cnt + 1);
    } else if (plan == 1) {   // supplier range first, then shipdate and part on its survivors
      m(i++); o.cmp_mask<int32_t>(l_supp, N, nullptr, slo, shi, SET, lm);
      m(i++); J.select_ordered(lm, N, nullptr, li1, cnt + 8);
      m(i++); o.gather<int16_t>(l_ship, li1, cnt + 8, sh);
      m(i++); o.gather<int32_t>(l_part, li1, cnt + 8, t32);
      m(i++); o.cmp_mask<int16_t>(sh, N, cnt + 8, lo, hi, SET, m2);
      m(i++); J.probe_bitmap2<int32_t>(t32, N, cnt + 8, Sp, NP, AND, m2, S2);
      m(i++); J.select_ordered(m2, N, cnt + 8, li2, cnt + 1);
      m(i++); o.gather<uint32_t>(li1, li2, cnt + 1, li);
    } else {                  // shipdate first
      m(i++); o.cmp_mask<int16_t>(l_ship, N, nullptr, lo, hi, SET, lm);
      m(i++); J.select_ordered(lm, N, nullptr, li1, cnt + 8);
      m(i++); o.gather<int32_t>(l_supp, li1, cnt + 8, t32);
      m(i++); o.cmp_mask<int32_t>(t32, N, cnt + 8, slo, shi, SET, m2);
      m(i++); J.select_ordered(m2, N, cnt + 8, li2, cnt + 9);
      m(i++); o.gather<uint32_t>(li1, li2, cnt + 9, ci);
      m(i++); o.gather<int32_t>(l_part, ci, cnt + 9, t32);
      m(i++); J.probe_bitmap2<int32_t>(t32, N, cnt + 9, Sp, NP, SET, m3, S2);
      m(i++); J.select_ordered(m3, N, cnt + 9, li2, cnt + 1);
      m(i++); o.gather<uint32_t>(ci, li2, cnt + 1, li);
    }
    return i;
  };
  // everything after the lineitem rows are known: candidates IX (ordered partsupp rows, c0) x lineitem rows li (cnt[1])
  auto tail = [&](const Mark& m, int i, const uint32_t* IX, uint32_t* c0) {
    m(i++); o.gather<int32_t>(l_part, li, cnt + 1, pk);
    m(i++); o.gather<int32_t>(l_supp, li, cnt + 1, sk);
    m(i++); o.gather<int8_t>(l_qty, li, cnt + 1, q1);
    m(i++); J.seg_find<int32_t>(ps_off, pk, ps_supp, sk, N, cnt + 1, psr);     // the partsupp row of (part, supp)
    m(i++); J.find_sorted(IX, c0, psr, N, cnt + 1, ci);                       // its candidate number
    m(i++); J.affine64<int8_t>(q1, 1, 0, N, cnt + 1, q64);
    m(i++); J.fill<int64_t>(one, 1, N, cnt + 1);
    m(i++); J.fill<int64_t>(sq, 0, NPS, c0);
    m(i++); J.fill<int64_t>(cq, 0, NPS, c0);
    m(i++); J.seg_reduce<int64_t, int64_t>(ci, q64, N, cnt + 1, RSUM, sq);
    m(i++); J.seg_reduce<int64_t, int64_t>(ci, one, N, cnt + 1, RSUM, cq);
    m(i++); o.gather<int32_t>(ps_avail, IX, c0, av);
    m(i++); J.affine64<int32_t>(av, 2, 0, NPS, c0, av2);                       // availqty > 0.5 sum  <=>  2 avail > sum
    m(i++); J.cmp2_op<int64_t, int64_t>(av2, sq, NPS, c0, GT, SET, m3);
    m(i++); o.cmp_mask<int64_t>(cq, NPS, c0, (int64_t)1, (int64_t)LLONG_MAX, AND, m3);   // the sum is not NULL
    m(i++); J.select_ordered(m3, NPS, c0, ixp2, cnt + 2);
    m(i++); o.gather<uint32_t>(IX, ixp2, cnt + 2, crow);
    m(i++); o.gather<int32_t>(ps_supp, crow, cnt + 2, sk2);
    m(i++); J.fill<uint32_t>(Ss, 0u, (NS + 31) / 32, nullptr);
    m(i++); J.set_bits(sk2, NPS, cnt + 2, Ss);
    m(i++); J.select_ordered(Ss, NS, nullptr, sid, cnt + 3);                  // distinct suppliers in key (= name) order
    m(i++); o.gather<int32_t>(s_key, sid, cnt + 3, okey);
    m(i++); o.gather_rows(s_name, 25, sid, cnt + 3, nout);
    m(i++); o.gather_rows(s_addr, 40, sid, cnt + 3, aout);
    return i;
  };
  int LP = 0;   // lineitem sub-plan used by the PIM path: the fastest of the three in the W baselines
  Rem rem = [&](const Mark& m, int i, const uint32_t* IX, uint32_t* c0) { return tail(m, li_plan(m, i, LP), IX, c0); };
  Res result = [&]() {
    const uint32_t n = X.get_cnt(3);
    auto a = X.d2h(okey, n);
    return std::vector<long long>(a.begin(), a.end());
  };
  const auto want = X.ref(20);
  Summary S;
  S.q = "Q20";
  float bestL = 1e9;
  const char* LN[3] = {"W_partfirst", "W_suppfirst", "W_shipfirst"};
  for (int L = 0; L < 3; ++L) {
    base_plan(X, S, "Q20", LN[L], [&](const Mark& m) {
      int i = bank(m, dim(m, 0));
      m(i++); J.select_ordered(bm, NPS, nullptr, ix, cnt);
      return tail(m, li_plan(m, i, L), ix, cnt);
    }, result, want, [&]() { return "lineitem rows " + std::to_string(X.get_cnt(1)); });
    if (S.base.back().second < bestL) { bestL = S.base.back().second; LP = L; }
  }
  LOG("Q20 lineitem sub-plan used below: %s\n", LN[LP]);
  base_plan(X, S, "Q20", "K", [&](const Mark& m) {
    int i = dim(m, 0);
    m(i++); J.probe_bitmap<int32_t>(ps_part, NPS, nullptr, Sp, SET, bm);
    m(i++); o.cmp_mask<int32_t>(ps_supp, NPS, nullptr, slo, shi, AND, bm);
    m(i++); J.select_ordered(bm, NPS, nullptr, ix, cnt);
    return rem(m, i, ix, cnt);
  }, result, want);
  base_plan(X, S, "Q20", "O", [&](const Mark& m) {
    int i = dim(m, 0);
    m(i++); J.select_ordered(Sp, NP, nullptr, pid, cnt + 5);
    m(i++); J.expand_ranges(ps_off, pid, NP, cnt + 5, rows, nullptr, cnt + 6, pos);
    m(i++); o.gather<int32_t>(ps_supp, rows, cnt + 6, t32);
    m(i++); o.cmp_mask<int32_t>(t32, NPS, cnt + 6, slo, shi, SET, m2);
    m(i++); J.select_ordered(m2, NPS, cnt + 6, ixp2, cnt);
    m(i++); o.gather<uint32_t>(rows, ixp2, cnt, ix);
    return rem(m, i, ix, cnt);
  }, result, want, [&]() { return "parts " + std::to_string(X.get_cnt(5)) + " rows " + std::to_string(X.get_cnt(6)); });
  pim_parts(X, S, "20", "Q20", dim, wins, bank, rem, bm, NPS, ix, result, want);
  g_sum.push_back(S);

  // ---- optional variant 20L: a second bank scan on lineitem (shipdate in 1994 AND supplier in CANADA, both
  // lineitem-local / key-range predicates); the GPU probes the part set on its survivors. Not in tpch/sortjoin's sim.
  {
    Summary S3;
    S3.q = "Q20L";
    S3.base = S.base;
    S3.ok_base = S.ok_base;
    uint32_t* bl = X.load_bank("20li", N);
    uint32_t* bb = X.load_bank("20", NPS);
    auto li_from_bank = [&](const Mark& m, int i, const uint32_t* BL) {
      m(i++); J.select_ordered(BL, N, nullptr, li1, cnt + 8);
      m(i++); o.gather<int32_t>(l_part, li1, cnt + 8, t32);
      m(i++); J.probe_bitmap2<int32_t>(t32, N, cnt + 8, Sp, NP, SET, m2, S2);
      m(i++); J.select_ordered(m2, N, cnt + 8, li2, cnt + 1);
      m(i++); o.gather<uint32_t>(li1, li2, cnt + 1, li);
      return i;
    };
    Timing t = X.chain([&](const Mark& m) {
      m(0); J.select_ordered(bb, NPS, nullptr, ix, cnt);
      return tail(m, li_from_bank(m, 1, bl), ix, cnt);
    });
    bool ok = same(result(), want, "Q20L pim_rem");
    S3.dim = S.dim;
    S3.win = S.win;
    J.select_ordered(bl, N, nullptr, li1, cnt + 7);
    S3.surv = X.get_cnt(7);
    report(X, "Q20L", "pim_rem", t, ok, "two bank bitmaps (partsupp + lineitem " + std::to_string(S3.surv) + ")");
    S3.rem = t.total;
    S3.ok_pim = ok;
    uint32_t* bl2 = X.mask("m4", N);
    int i_dim = 0, i_bank = 0;
    t = X.chain([&](const Mark& m) {
      i_dim = dim(m, 0);
      int i = bank(m, i_dim);
      m(i++); o.cmp_mask<int16_t>(l_ship, N, nullptr, lo, hi, SET, bl2);
      m(i++); o.cmp_mask<int32_t>(l_supp, N, nullptr, slo, shi, AND, bl2);
      i_bank = i;
      m(i++); J.select_ordered(bm, NPS, nullptr, ix, cnt);
      return tail(m, li_from_bank(m, i, bl2), ix, cnt);
    });
    ok = same(result(), want, "Q20L gpubm");
    S3.bm_match = X.bank_match("20", bm, NPS) && X.bank_match("20li", bl2, N);
    report(X, "Q20L", "gpubm", t, ok, S3.bm_match ? "bitmaps = bank bitmaps" : "BITMAP DIFFERS");
    S3.gpubm = t.total;
    S3.ok_gpubm = ok;
    for (int i = 0; i < i_dim; ++i) S3.gpubm_dim += t.ops[i];
    for (int i = i_dim; i < i_bank; ++i) S3.gpubm_bank += t.ops[i];
    S3.gpubm_rem = t.total - S3.gpubm_dim - S3.gpubm_bank;
    g_sum.push_back(S3);
  }
}

// ================================================================= main
static void load_consts(Ctx& X) {
  FILE* f = std::fopen((X.dir + "/consts.txt").c_str(), "r");
  if (!f) { std::fprintf(stderr, "consts.txt\n"); std::exit(1); }
  char name[128];
  int n;
  while (std::fscanf(f, "%127s %d", name, &n) == 2) {
    std::vector<long long> v(n);
    for (auto& x : v)
      if (std::fscanf(f, "%lld", &x) != 1) std::exit(1);
    X.K[name] = v;
  }
  std::fclose(f);
}

int main(int argc, char** argv) {
  if (argc < 5) { std::fprintf(stderr, "usage: sj_bench <data_dir> <out_dir> <reps> q3 q4 ...\n"); return 1; }
  Ctx X;
  X.dir = argv[1];
  X.out = argv[2];
  X.reps = std::atoi(argv[3]);
  std::string tag;
  for (int a = 4; a < argc; ++a) tag += std::string(a > 4 ? "_" : "") + argv[a];
  g_log = std::fopen((X.out + "/sj_" + tag + ".log").c_str(), "w");
  X.csv = std::fopen((X.out + "/sj_chains_" + tag + ".csv").c_str(), "w");
  std::fprintf(X.csv, "query,variant,total_ms,result_ok,n_ops,op_ms,note\n");
  load_consts(X);
  X.N = X.k("N"); X.NO = X.k("NO"); X.NC = X.k("NC"); X.NS = X.k("NS"); X.NP = X.k("NP"); X.NPS = X.k("NPS");
  X.LB = X.k("li_blocks"); X.PB = X.k("ps_blocks");
  cudaDeviceProp prop;
  CK(cudaGetDeviceProperties(&prop, 0));
  X.o.sms = prop.multiProcessorCount;
  X.J.init(prop.multiProcessorCount, X.N, 4u << 20);
  CK(cudaMalloc(&X.scrub, X.scrub16 * 16));
  CK(cudaMalloc(&X.cnt, 256));
  CK(cudaMallocHost(&X.hp, 64));
  X.ev.resize(160);
  for (auto& e : X.ev) CK(cudaEventCreate(&e));
  LOG("device %s, %d SMs, L2 %d MB; SF10 lineitem N = %zu, reps = %d (+1 warm-up), median, L2 scrubbed per rep\n",
      prop.name, X.o.sms, prop.l2CacheSize >> 20, X.N, X.reps);
  const float gap = measure_gap(X.s);
  LOG("hand-off gap %.4f ms\n", gap);
  for (int a = 4; a < argc; ++a) {
    const std::string q = argv[a];
    if (q == "q2") run_q2(X);
    else if (q == "q3") run_q3(X);
    else if (q == "q4") run_q4(X);
    else if (q == "q5") run_q5(X);
    else if (q == "q7") run_q7(X);
    else if (q == "q8") run_q8(X);
    else if (q == "q10") run_q10(X);
    else if (q == "q17") run_q17(X);
    else if (q == "q19") run_q19(X);
    else if (q == "q21") run_q21(X);
    else if (q == "q20") run_q20(X);
    else { std::fprintf(stderr, "unknown %s\n", q.c_str()); return 1; }
  }
  FILE* f = std::fopen((X.out + "/sj_summary_" + tag + ".csv").c_str(), "w");
  std::fprintf(f, "query,base_best_ms,base_best_plan,base_plans,pim_dim_ms,pim_win_ms,pim_rem_ms,pim_gpu_ms,gap_ms,"
                  "gpubm_ms,gpubm_dim_ms,gpubm_bank_ms,gpubm_rem_ms,survivors,ok_base,ok_pim,ok_gpubm,bitmap_match\n");
  bool all = true;
  for (auto& S : g_sum) {
    auto best = *std::min_element(S.base.begin(), S.base.end(), [](auto& a, auto& b) { return a.second < b.second; });
    std::string plans;
    for (auto& p : S.base) plans += (plans.empty() ? "" : ";") + p.first + "=" + std::to_string(p.second);
    if (S.has_pim)
      std::fprintf(f, "%s,%.4f,%s,%s,%.4f,%.4f,%.4f,%.4f,%.4f,%.4f,%.4f,%.4f,%.4f,%lld,%d,%d,%d,%d\n", S.q.c_str(),
                   best.second, best.first.c_str(), plans.c_str(), S.dim, S.win, S.rem, S.dim + S.win + S.rem, gap,
                   S.gpubm, S.gpubm_dim, S.gpubm_bank, S.gpubm_rem, S.surv, S.ok_base, S.ok_pim, S.ok_gpubm, S.bm_match);
    else
      std::fprintf(f, "%s,%.4f,%s,%s,,,,,%.4f,,,,,%lld,%d,,,\n", S.q.c_str(), best.second, best.first.c_str(),
                   plans.c_str(), gap, S.surv, S.ok_base);
    all &= S.ok_base && S.ok_pim && S.ok_gpubm && S.bm_match;
  }
  std::fclose(f);
  LOG("%s\n", all ? "ALL RESULTS MATCH DUCKDB" : "SOME RESULT DIFFERS");
  return all ? 0 : 2;
}
