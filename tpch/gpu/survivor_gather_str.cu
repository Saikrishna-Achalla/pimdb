// HILL-CLIMB: survivor table from the PIM bitmap with general operators only, strings included, in row order.
//   survivor_gather_str <dir> <n_rows> <iters> <col>...   col = name:i32 | name:i64 | name:str (inputs as survivor_gather)
// Steps (all on the GPU, one stream):
//   1. ordered select: row ids of the set bits, in row order: popcount per 32-bit mask word -> exclusive scan
//      (cub) -> each thread writes its word's set-bit row ids at its offset; the count is the scan's last entry;
//      one 4 B copy of the count to the host (to size the outputs).
//   2. fixed-width columns: ops.cuh gather<T>.
//   3. string columns (Arrow / libcudf layout: int32 offsets + chars): sizes of the selected strings -> exclusive
//      scan (cub) = new offsets -> one thread per string copies its bytes. Output is a valid libcudf strings column
//      layout (no conversion needed for Sirius).
// Output buffers come from a preallocated arena (as from a pool). Timed: host wall clock from the first launch to
// stream sync, median of <iters> after 3 warmups. Checked against a host gather on the first iteration.
#include "ops.cuh"
#include <cub/device/device_scan.cuh>
#include <cub/device/device_select.cuh>
#include <thrust/iterator/counting_iterator.h>
#include <algorithm>
#include <chrono>
#include <cstdio>
#include <cstring>
#include <fstream>
#include <string>
#include <vector>

static std::vector<char> slurp(const std::string& p) {
  std::ifstream f(p, std::ios::binary | std::ios::ate);
  if (!f) { fprintf(stderr, "cannot open %s\n", p.c_str()); exit(1); }
  std::vector<char> b(f.tellg());
  f.seekg(0);
  f.read(b.data(), b.size());
  return b;
}
static void* dev(const std::vector<char>& h, size_t sz) {
  void* d; cudaMalloc(&d, sz); cudaMemset(d, 0, sz); cudaMemcpy(d, h.data(), h.size(), cudaMemcpyHostToDevice); return d;
}

__global__ void word_pop_kernel(const uint32_t* __restrict__ m, uint64_t n, int32_t* __restrict__ c) {
  const uint64_t nw = (n + 31) / 32;
  for (uint64_t w = blockIdx.x * (uint64_t)blockDim.x + threadIdx.x; w <= nw; w += (uint64_t)gridDim.x * blockDim.x) {
    uint32_t b = w < nw ? m[w] : 0;
    if (w < nw && (w + 1) * 32 > n && (n % 32)) b &= (1u << (n % 32)) - 1;
    c[w] = __popc(b);
  }
}
__global__ void word_expand_kernel(const uint32_t* __restrict__ m, uint64_t n, const int32_t* __restrict__ pos,
                                   uint32_t* __restrict__ out, uint32_t* cnt) {
  const uint64_t nw = (n + 31) / 32;
  for (uint64_t w = blockIdx.x * (uint64_t)blockDim.x + threadIdx.x; w < nw; w += (uint64_t)gridDim.x * blockDim.x) {
    uint32_t b = m[w];
    if ((w + 1) * 32 > n && (n % 32)) b &= (1u << (n % 32)) - 1;
    int32_t p = pos[w];
    while (b) { out[p++] = (uint32_t)(w * 32 + __ffs(b) - 1); b &= b - 1; }
  }
  if (blockIdx.x == 0 && threadIdx.x == 0) *cnt = (uint32_t)pos[nw];
}

struct BitSet {
  const uint32_t* m;
  __host__ __device__ bool operator()(uint32_t i) const { return (m[i >> 5] >> (i & 31)) & 1u; }
};

__global__ void str_sizes_kernel(const int32_t* __restrict__ off, const uint32_t* __restrict__ idx, const uint32_t* n_dev,
                                 int32_t* __restrict__ sz, int32_t* __restrict__ st) {
  const uint32_t n = *n_dev;
  for (uint32_t i = blockIdx.x * blockDim.x + threadIdx.x; i <= n; i += gridDim.x * blockDim.x) {
    const int32_t a = i < n ? off[idx[i]] : 0;
    sz[i] = i < n ? off[idx[i] + 1] - a : 0;
    if (i < n) st[i] = a;                                         // source start, so the copy does not re-read offsets
  }
}
__global__ void str_copy_kernel(const int32_t* __restrict__ st, const char* __restrict__ chr,
                                const uint32_t* n_dev, const int32_t* __restrict__ noff, char* __restrict__ out) {
  const uint32_t n = *n_dev;
  for (uint32_t i = blockIdx.x * blockDim.x + threadIdx.x; i < n; i += gridDim.x * blockDim.x) {
    const int32_t s = st[i], d = noff[i], l = noff[i + 1] - d;
    for (int32_t b = 0; b < l; ++b) out[d + b] = chr[s + b];
  }
}

int main(int argc, char** argv) {
  std::string dir = argv[1];
  uint32_t n = std::stoul(argv[2]);
  int iters = std::stoi(argv[3]);
  Ops o; cudaDeviceGetAttribute(&o.sms, cudaDevAttrMultiProcessorCount, 0);
  auto bm = slurp(dir + "/bitmap.bin");
  auto* mask = (uint32_t*)dev(bm, ((n + 31) / 32) * 4);
  uint32_t *idx, *cnt; cudaMalloc(&idx, size_t(n) * 4); cudaMalloc(&cnt, 4);
  struct C { int w; void *src, *off, *out, *noff, *sz, *st; std::vector<char> hsrc, hoff; size_t chars; };
  std::vector<C> cols;
  for (int a = 4; a < argc; ++a) {
    std::string s = argv[a], name = s.substr(0, s.find(':')), ty = s.substr(s.find(':') + 1);
    C c{};
    if (ty == "str") {
      c.w = 0;
      c.hoff = slurp(dir + "/" + name + ".off"); c.hsrc = slurp(dir + "/" + name + ".chr");
      c.off = dev(c.hoff, c.hoff.size()); c.src = dev(c.hsrc, c.hsrc.size() + 1);
      cudaMalloc(&c.out, c.hsrc.size() + 1); cudaMalloc(&c.noff, size_t(n + 1) * 4); cudaMalloc(&c.sz, size_t(n + 1) * 4);
      cudaMalloc(&c.st, size_t(n) * 4);
    } else {
      c.w = ty == "i32" ? 4 : 8;
      c.hsrc = slurp(dir + "/" + name + ".bin");
      c.src = dev(c.hsrc, c.hsrc.size()); cudaMalloc(&c.out, size_t(n) * c.w);
    }
    cols.push_back(std::move(c));
  }
  const uint64_t nw = (n + 31) / 32;
  int32_t *wc, *wp; cudaMalloc(&wc, (nw + 1) * 4); cudaMalloc(&wp, (nw + 1) * 4);
  size_t tsel = 0, tscan = 0;
  cub::DeviceScan::ExclusiveSum(nullptr, tsel, wc, wp, nw + 1);
  cub::DeviceScan::ExclusiveSum(nullptr, tscan, (int32_t*)nullptr, (int32_t*)nullptr, n + 1);
  void* tmp; cudaMalloc(&tmp, std::max(tsel, tscan));
  const int blocks = o.sms * 8;
  cudaDeviceSynchronize();
  std::vector<double> ms;
  uint32_t k = 0;
  for (int i = 0; i < iters + 3; ++i) {
    auto t0 = std::chrono::steady_clock::now();
    word_pop_kernel<<<blocks, 256, 0, o.s>>>(mask, n, wc);
    cub::DeviceScan::ExclusiveSum(tmp, tsel, wc, wp, nw + 1, o.s);
    word_expand_kernel<<<blocks, 256, 0, o.s>>>(mask, n, wp, idx, cnt);
    cudaMemcpyAsync(&k, cnt, 4, cudaMemcpyDeviceToHost, o.s);
    cudaStreamSynchronize(o.s);                                   // k sizes the outputs (as libcudf does)
    for (auto& c : cols) {
      if (c.w == 4) o.gather((const int32_t*)c.src, idx, cnt, (int32_t*)c.out);
      else if (c.w == 8) o.gather((const int64_t*)c.src, idx, cnt, (int64_t*)c.out);
      else {
        str_sizes_kernel<<<blocks, 256, 0, o.s>>>((const int32_t*)c.off, idx, cnt, (int32_t*)c.sz, (int32_t*)c.st);
        cub::DeviceScan::ExclusiveSum(tmp, tscan, (int32_t*)c.sz, (int32_t*)c.noff, k + 1, o.s);
        str_copy_kernel<<<blocks, 256, 0, o.s>>>((const int32_t*)c.st, (const char*)c.src, cnt, (const int32_t*)c.noff,
                                                (char*)c.out);
      }
    }
    cudaStreamSynchronize(o.s);
    auto t1 = std::chrono::steady_clock::now();
    if (i >= 3) ms.push_back(std::chrono::duration<double, std::milli>(t1 - t0).count());
    if (i == 0) {                                                 // check against a host gather
      std::vector<uint32_t> hidx(k); cudaMemcpy(hidx.data(), idx, size_t(k) * 4, cudaMemcpyDeviceToHost);
      uint32_t e = 0;
      for (uint32_t r = 0; r < n; ++r)
        if ((reinterpret_cast<const uint32_t*>(bm.data())[r >> 5] >> (r & 31)) & 1u) {
          if (e >= k || hidx[e] != r) { fprintf(stderr, "row id mismatch at %u\n", e); return 1; }
          ++e;
        }
      if (e != k) { fprintf(stderr, "count mismatch\n"); return 1; }
      for (auto& c : cols) {
        if (c.w) {
          std::vector<char> h(size_t(k) * c.w); cudaMemcpy(h.data(), c.out, h.size(), cudaMemcpyDeviceToHost);
          for (uint32_t j = 0; j < k; ++j)
            if (memcmp(&h[size_t(j) * c.w], &c.hsrc[size_t(hidx[j]) * c.w], c.w)) { fprintf(stderr, "value mismatch\n"); return 1; }
        } else {
          std::vector<int32_t> no(k + 1); cudaMemcpy(no.data(), c.noff, (k + 1) * 4, cudaMemcpyDeviceToHost);
          std::vector<char> h(no[k]); cudaMemcpy(h.data(), c.out, no[k], cudaMemcpyDeviceToHost);
          auto* ho = reinterpret_cast<const int32_t*>(c.hoff.data());
          for (uint32_t j = 0; j < k; ++j) {
            int32_t l = ho[hidx[j] + 1] - ho[hidx[j]];
            if (no[j + 1] - no[j] != l || memcmp(&h[no[j]], &c.hsrc[ho[hidx[j]]], l)) { fprintf(stderr, "string mismatch at %u\n", j); return 1; }
          }
        }
      }
    }
  }
  std::sort(ms.begin(), ms.end());
  printf("survivors %u median_ms %.4f min_ms %.4f checked 1\n", k, ms[ms.size() / 2], ms[0]);
  return 0;
}
