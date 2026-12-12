// HILL-CLIMB: GPU cost of turning the PIM bitmap into survivor columns with the general operators of ops.cuh:
// select_mask (bitmap -> row ids, unordered) + one gather<T> per fixed-width column, on this RTX 5070.
//   survivor_gather_own <dir> <n_rows> <iters> <col>...   col = name:i32 | name:i64 (inputs as survivor_gather)
// Output buffers are allocated once (as from a pool). Timed: host wall clock from the first launch to stream sync,
// median of <iters> after 3 warmups. String columns are not handled here (charged with survivor_gather, libcudf).
#include "ops.cuh"
#include <chrono>
#include <cstdio>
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

int main(int argc, char** argv) {
  std::string dir = argv[1];
  uint64_t n = std::stoull(argv[2]);
  int iters = std::stoi(argv[3]);
  Ops o; cudaDeviceGetAttribute(&o.sms, cudaDevAttrMultiProcessorCount, 0);
  auto bm = slurp(dir + "/bitmap.bin");
  auto* mask = (uint32_t*)dev(bm, ((n + 31) / 32) * 4);
  uint32_t *idx, *cnt; cudaMalloc(&idx, n * 4); cudaMalloc(&cnt, 4);
  struct C { void* src; void* out; int w; };
  std::vector<C> cols;
  for (int a = 4; a < argc; ++a) {
    std::string s = argv[a], name = s.substr(0, s.find(':')), ty = s.substr(s.find(':') + 1);
    int w = ty == "i32" ? 4 : 8;
    auto h = slurp(dir + "/" + name + ".bin");
    void* out; cudaMalloc(&out, n * w);
    cols.push_back({dev(h, h.size()), out, w});
  }
  cudaDeviceSynchronize();
  std::vector<double> ms;
  for (int i = 0; i < iters + 3; ++i) {
    auto t0 = std::chrono::steady_clock::now();
    o.select_mask(mask, n, nullptr, idx, cnt);
    for (auto& c : cols)
      if (c.w == 4) o.gather((const int32_t*)c.src, idx, cnt, (int32_t*)c.out);
      else o.gather((const int64_t*)c.src, idx, cnt, (int64_t*)c.out);
    cudaStreamSynchronize(o.s);
    auto t1 = std::chrono::steady_clock::now();
    if (i >= 3) ms.push_back(std::chrono::duration<double, std::milli>(t1 - t0).count());
  }
  uint32_t k; cudaMemcpy(&k, cnt, 4, cudaMemcpyDeviceToHost);
  std::sort(ms.begin(), ms.end());
  printf("survivors %u median_ms %.4f min_ms %.4f\n", k, ms[ms.size() / 2], ms[0]);
  return 0;
}
