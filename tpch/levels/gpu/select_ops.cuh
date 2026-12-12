// Generic byte-input selection, the counterpart of ops.cuh select_mask (which already takes a bitmap, 1 bit per
// row, and is the operator the own chains use):
//   select_flag : uint8 flag per row (0 / non-0) -> row ids of the non-zero flags, unordered (warp-aggregated
//                 atomics, as select_mask), count on the device. Each lane reads 16 flags (one 16 B load) per
//                 iteration, so a warp covers 512 rows (the flag array must be 16 B aligned, as cudaMalloc gives).
// Used only to compare the 60 MB byte form with the 7.5 MB bitmap (select_bench.cu).
#pragma once
#include <cuda_runtime.h>
#include <cstdint>

__global__ void select_flag_kernel(const uint8_t* __restrict__ flag, uint64_t n, uint32_t* __restrict__ out,
                                   uint32_t* out_count) {
  const int lane = threadIdx.x & 31;
  const uint64_t warps = (uint64_t)gridDim.x * (blockDim.x >> 5);
  for (uint64_t r0 = (blockIdx.x * (uint64_t)(blockDim.x >> 5) + (threadIdx.x >> 5)) * 512; r0 < n;
       r0 += warps * 512) {
    const uint64_t r = r0 + 16 * lane;              // 16 flags per lane: one 16 B load
    uint32_t b = 0;
    if (r + 16 <= n) {
      const uint4 q = __ldg(reinterpret_cast<const uint4*>(flag + r));
      const uint32_t v[4] = {q.x, q.y, q.z, q.w};
#pragma unroll
      for (int k = 0; k < 4; ++k)
#pragma unroll
        for (int j = 0; j < 4; ++j) b |= (uint32_t)(((v[k] >> (8 * j)) & 0xff) != 0) << (4 * k + j);
    } else {
      for (int j = 0; j < 16 && r + j < n; ++j) b |= (uint32_t)(flag[r + j] != 0) << j;
    }
    const uint32_t c = __popc(b);
    uint32_t inc = c;
#pragma unroll
    for (int o = 1; o < 32; o <<= 1) {
      const uint32_t t = __shfl_up_sync(~0u, inc, o);
      if (lane >= o) inc += t;
    }
    uint32_t base = 0;
    if (lane == 31) base = atomicAdd(out_count, inc);
    base = __shfl_sync(~0u, base, 31);
    uint32_t pos = base + inc - c;
    while (b) {
      const int j = __ffs(b) - 1;
      out[pos++] = (uint32_t)(r + j);
      b &= b - 1;
    }
  }
}

template <typename OpsT>
void o_select_flag(OpsT& o, const uint8_t* flag, uint64_t n, uint32_t* out, uint32_t* count) {
  cudaMemsetAsync(count, 0, 4, o.s);
  select_flag_kernel<<<o.sms * 8, 256, 0, o.s>>>(flag, n, out, count);
}
