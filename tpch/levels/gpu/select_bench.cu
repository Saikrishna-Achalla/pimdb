// Bitmap vs byte-mask selection on this RTX 5070 (tpch/levels/NOTES.md, step 5).
//   select_bench <bitmap.bin> <n_rows> [reps=30]
// <bitmap.bin>: the PIM bitmap of a query, 1 bit per lineitem row, LSB first (np.packbits(bitorder='little')),
// 7.5 MB at SF10. Operators timed (all generic, no query logic):
//   bit   : ops.cuh select_mask   (32-bit bitmap words -> row ids of set bits, unordered, count on the device)
//   byte  : select_flag (select_ops.cuh) on a 1 B/row flag array expanded from the same bitmap (60 MB at SF10)
// Each under two cache states: "warm" = the input was just written by a kernel (as when cmp_mask or the PIM
// landing has just produced it; 7.5 MB fits the 48 MB L2, 60 MB does not), "cold" = a 256 MB buffer was
// touched first. Timing: CUDA events around the one operator (as tpch_bench.cu), median of <reps> after 3 warm-ups.
// Checks: both operators return the bitmap's popcount and the same set of row ids (sorted on the host, once).
#include "../../gpu/ops.cuh"
#include "select_ops.cuh"
#include <algorithm>
#include <cstring>
#include <cstdio>
#include <fstream>
#include <string>
#include <vector>

#define CK(x) do { cudaError_t e = (x); if (e != cudaSuccess) { fprintf(stderr, "%s:%d %s\n", __FILE__, __LINE__, \
  cudaGetErrorString(e)); exit(1); } } while (0)

__global__ void expand_kernel(const uint32_t* __restrict__ bits, uint64_t n, uint8_t* __restrict__ flags) {
  for (uint64_t i = blockIdx.x * (uint64_t)blockDim.x + threadIdx.x; i < n; i += (uint64_t)gridDim.x * blockDim.x)
    flags[i] = (bits[i >> 5] >> (i & 31)) & 1u;
}
__global__ void rewrite_kernel(uint32_t* p, uint64_t nw) {   // read + write every word: leaves it in L2
  for (uint64_t i = blockIdx.x * (uint64_t)blockDim.x + threadIdx.x; i < nw; i += (uint64_t)gridDim.x * blockDim.x)
    p[i] = p[i] ^ 0u;
}

int main(int argc, char** argv) {
  std::string path = argv[1];
  uint64_t n = std::stoull(argv[2]);
  int reps = argc > 3 ? std::stoi(argv[3]) : 30;
  Ops o;
  CK(cudaDeviceGetAttribute(&o.sms, cudaDevAttrMultiProcessorCount, 0));
  std::ifstream f(path, std::ios::binary | std::ios::ate);
  std::vector<char> h(f.tellg());
  f.seekg(0);
  f.read(h.data(), h.size());
  const uint64_t nw = (n + 31) / 32;
  uint32_t *bits, *idx, *cnt;
  uint8_t* flags;
  CK(cudaMalloc(&bits, nw * 4));
  CK(cudaMemset(bits, 0, nw * 4));
  CK(cudaMemcpy(bits, h.data(), std::min<size_t>(h.size(), nw * 4), cudaMemcpyHostToDevice));
  CK(cudaMalloc(&flags, n));
  CK(cudaMalloc(&idx, n * 4));
  CK(cudaMalloc(&cnt, 4));
  const uint64_t big = 256ull << 20;
  uint32_t* evict;
  CK(cudaMalloc(&evict, big));
  CK(cudaMemset(evict, 0, big));
  expand_kernel<<<o.sms * 8, 256>>>(bits, n, flags);
  CK(cudaDeviceSynchronize());
  uint64_t pop = 0;
  for (uint64_t w = 0; w < nw; ++w) {
    uint32_t v = 0;
    std::memcpy(&v, h.data() + 4 * w, std::min<size_t>(4, h.size() - std::min<size_t>(h.size(), 4 * w)));
    if (w == nw - 1 && n % 32) v &= (1u << (n % 32)) - 1;
    pop += __builtin_popcount(v);
  }
  cudaEvent_t e0, e1;
  CK(cudaEventCreate(&e0));
  CK(cudaEventCreate(&e1));
  auto prep = [&](bool warm, bool byte) {
    if (warm) {
      if (byte) rewrite_kernel<<<o.sms * 8, 256>>>((uint32_t*)flags, n / 4);
      else rewrite_kernel<<<o.sms * 8, 256>>>(bits, nw);
    } else {
      rewrite_kernel<<<o.sms * 8, 256>>>(evict, big / 4);
    }
  };
  auto run = [&](bool byte) {
    if (byte) o_select_flag(o, flags, n, idx, cnt);
    else o.select_mask(bits, n, nullptr, idx, cnt);
  };
  std::vector<uint32_t> ref;
  printf("n %llu popcount %llu bitmap_MB %.2f flags_MB %.2f\n", (unsigned long long)n, (unsigned long long)pop,
         nw * 4 / 1e6, n / 1e6);
  for (int byte = 0; byte < 2; ++byte) {
    for (int warm = 1; warm >= 0; --warm) {
      std::vector<float> ms;
      for (int r = 0; r < reps + 3; ++r) {
        prep(warm, byte);
        CK(cudaEventRecord(e0, o.s));
        run(byte);
        CK(cudaEventRecord(e1, o.s));
        CK(cudaEventSynchronize(e1));
        float t;
        CK(cudaEventElapsedTime(&t, e0, e1));
        if (r >= 3) ms.push_back(t);
      }
      std::sort(ms.begin(), ms.end());
      uint32_t k;
      CK(cudaMemcpy(&k, cnt, 4, cudaMemcpyDeviceToHost));
      std::vector<uint32_t> got(k);
      CK(cudaMemcpy(got.data(), idx, (size_t)k * 4, cudaMemcpyDeviceToHost));
      std::sort(got.begin(), got.end());
      bool ok = k == pop;
      if (ref.empty()) ref = got; else ok = ok && got == ref;
      printf("%s %s median_ms %.4f min_ms %.4f count %u %s\n", byte ? "byte" : "bit", warm ? "warm" : "cold",
             ms[ms.size() / 2], ms[0], k, ok ? "OK" : "MISMATCH");
    }
  }
  return 0;
}
