// General, reusable GPU operators for the TPC-H work (notes/20 component C7). No query-specific fusion: every
// operator is typed and parameterised, and queries are chains of them.
//
//   cmp_mask<T>   : bitmask of lo <= v <= hi over a column (int8/16/32), combined into an existing mask with
//                   SET / AND / OR. Optional device-side row count (for columns produced earlier in a chain).
//                   Warp-cooperative 16 B loads, bits assembled in shared memory.
//   select_mask   : bitmask -> selection vector (row ids of set bits), count on the device. Unordered
//                   (warp-aggregated atomics); used where the consumer aggregates.
//   gather<T>     : out[i] = src[idx[i]], i < *n
//   mul_wide<A,B> : out[i] = int64(a[i]) * int64(b[i]), i < *n
//   reduce_sum    : *out += sum of int64 x[i], i < *n (block reduce + one 64-bit atomic per block)
//   rsub_const<T> : out[i] = int32(c) - int32(x[i]), i < *n (e.g. 1 - discount at x100 scale)
//   groupby_sum_dense : res[key[i]] += val[i] (int64), keys in [0, G): direct-address array, global atomics
//                       (large dense domains such as suppkey / custkey / partkey)
//   reduce_max    : *out = max of int64 x[i], i < n
//   select_eq_dev : indices i < n with x[i] == *v (v on the device: e.g. the max just computed), unordered
//   cmp2_mask<T>  : bitmask of a[i] < b[i] (two columns of the same rows), SET / AND / OR into a mask
//   key_pack<A,B> : out[i] = int32(a[i]) * K + int32(b[i]) (multi-column group key, small domains)
//   groupby_count_dense : res[key[i]] += 1 (int64), keys in [0, G)
//   in_mask<T>    : bitmask of (code x[i] in a 256-entry set), set given as 8 x 32-bit words on the device (IN-lists on
//                   8-bit dictionary codes), SET / AND / OR into a mask
//   mask_logic    : out[w] = a[w] AND / OR b[w] over the mask words of n rows
//   affine_const<T,O> : out[i] = O(a * x[i] + c) (e.g. 100 - discount, 100 + tax at x100 scale, narrow output)
//   mul<A,B,O>    : out[i] = O(a[i]) * O(b[i]) (mul_wide is mul<A,B,int64_t>)
//   groupby_multi : one pass over (key, optional mask) summing up to 6 value columns of any integer width (int64
//                   accumulators) and a count per group; small dense key domain (G <= 64), shared-memory privatised
//                   (several aggregations per group-by call, as cuDF's groupby takes several requests). For G <= 8
//                   each thread accumulates in registers (predicated adds over the 8 groups, no atomics per row) and
//                   merges once per warp, one pass per value column (a single pass with 6 x 8 64-bit register
//                   accumulators ran at 120 registers per thread and 5.4 ms for Q1; shared-memory atomics per row,
//                   contended on 8 counters, 13 ms).
//   gather_rows   : out[j][0..w) = src[idx[j]][0..w) for fixed-width byte rows (e.g. NUL-padded strings)
#pragma once
#include <cuda_runtime.h>
#include <algorithm>
#include <climits>
#include <cstdint>

enum Comb { SET = 0, AND = 1, OR = 2 };

// ------------------------------------------------------------------------------------------- cmp_mask
// One warp handles a chunk of 1024 rows = 32 mask words. Lane l loads 16 B vectors l, l+32, ...
template <typename T>
__global__ void cmp_mask_kernel(const T* __restrict__ col, uint64_t n_cap, const uint32_t* n_dev, T lo, T hi,
                                int comb, uint32_t* __restrict__ mask) {
  constexpr int VPV = 16 / sizeof(T);              // values per 16 B vector
  constexpr int NV = 1024 / VPV;                   // vectors per chunk
  __shared__ uint32_t sw[8][32];                   // 8 warps per block
  const int lane = threadIdx.x & 31, wib = threadIdx.x >> 5;
  const uint64_t n = n_dev ? *n_dev : n_cap;
  const uint64_t chunks = (n + 1023) / 1024;
  const uint64_t warps = (uint64_t)gridDim.x * (blockDim.x >> 5);
  for (uint64_t ch = blockIdx.x * (uint64_t)(blockDim.x >> 5) + wib; ch < chunks; ch += warps) {
    sw[wib][lane] = 0;
    __syncwarp();
    const uint64_t base = ch * 1024;
    if (base + 1024 <= n) {
      const uint4* v4 = reinterpret_cast<const uint4*>(col + base);
#pragma unroll
      for (int r = 0; r < NV / 32; ++r) {
        const int v = lane + 32 * r;
        uint4 q = __ldg(v4 + v);
        const T* e = reinterpret_cast<const T*>(&q);
        uint32_t bits = 0;
#pragma unroll
        for (int j = 0; j < VPV; ++j) bits |= (uint32_t)(e[j] >= lo && e[j] <= hi) << j;
        const int row0 = v * VPV;                  // first row of this vector inside the chunk
        atomicOr(&sw[wib][row0 >> 5], bits << (row0 & 31));
      }
    } else {
      for (uint64_t i = base + lane; i < n && i < base + 1024; i += 32) {
        const T x = col[i];
        if (x >= lo && x <= hi) atomicOr(&sw[wib][(i - base) >> 5], 1u << ((i - base) & 31));
      }
    }
    __syncwarp();
    const uint64_t w = ch * 32 + lane;
    if (w * 32 < n) {
      uint32_t b = sw[wib][lane];
      if (comb == AND) b &= mask[w];
      else if (comb == OR) b |= mask[w];
      mask[w] = b;
    }
    __syncwarp();
  }
}

// ------------------------------------------------------------------------------------------- select_mask
__global__ void select_mask_kernel(const uint32_t* __restrict__ mask, uint64_t n_cap, const uint32_t* n_dev,
                                   uint32_t* __restrict__ out, uint32_t* out_count) {
  const int lane = threadIdx.x & 31;
  const uint64_t n = n_dev ? *n_dev : n_cap;
  const uint64_t nw = (n + 31) / 32;
  const uint64_t warps = (uint64_t)gridDim.x * (blockDim.x >> 5);
  for (uint64_t w0 = (blockIdx.x * (uint64_t)(blockDim.x >> 5) + (threadIdx.x >> 5)) * 32; w0 < nw;
       w0 += warps * 32) {
    const uint64_t w = w0 + lane;
    uint32_t b = w < nw ? mask[w] : 0;
    if (w < nw && (w + 1) * 32 > n) b &= (n % 32) ? ((1u << (n % 32)) - 1) : ~0u;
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
      out[pos++] = (uint32_t)(w * 32 + j);
      b &= b - 1;
    }
  }
}

// ------------------------------------------------------------------------------------------- gather, mul, sum
template <typename T>
__global__ void gather_kernel(const T* __restrict__ src, const uint32_t* __restrict__ idx, const uint32_t* n_dev,
                              T* __restrict__ out) {
  const uint32_t n = *n_dev;
  for (uint32_t i = blockIdx.x * blockDim.x + threadIdx.x; i < n; i += gridDim.x * blockDim.x) out[i] = src[idx[i]];
}

template <typename A, typename B>
__global__ void mul_wide_kernel(const A* __restrict__ a, const B* __restrict__ b, const uint32_t* n_dev,
                                int64_t* __restrict__ out) {
  const uint32_t n = *n_dev;
  for (uint32_t i = blockIdx.x * blockDim.x + threadIdx.x; i < n; i += gridDim.x * blockDim.x)
    out[i] = (int64_t)a[i] * (int64_t)b[i];
}

__global__ void reduce_sum_kernel(const int64_t* __restrict__ x, const uint32_t* n_dev,
                                  unsigned long long* out) {
  __shared__ long long part[32];
  const uint32_t n = *n_dev;
  long long s = 0;
  for (uint32_t i = blockIdx.x * blockDim.x + threadIdx.x; i < n; i += gridDim.x * blockDim.x) s += x[i];
#pragma unroll
  for (int o = 16; o; o >>= 1) s += __shfl_down_sync(~0u, s, o);
  if ((threadIdx.x & 31) == 0) part[threadIdx.x >> 5] = s;
  __syncthreads();
  if (threadIdx.x < 32) {
    s = threadIdx.x < (blockDim.x >> 5) ? part[threadIdx.x] : 0;
#pragma unroll
    for (int o = 16; o; o >>= 1) s += __shfl_down_sync(~0u, s, o);
    if (threadIdx.x == 0) atomicAdd(out, (unsigned long long)s);
  }
}

template <typename T>
__global__ void rsub_const_kernel(const T* __restrict__ x, int32_t c, const uint32_t* n_dev, int32_t* __restrict__ out) {
  const uint32_t n = *n_dev;
  for (uint32_t i = blockIdx.x * blockDim.x + threadIdx.x; i < n; i += gridDim.x * blockDim.x) out[i] = c - (int32_t)x[i];
}

template <typename T>
__global__ void cmp2_mask_kernel(const T* __restrict__ a, const T* __restrict__ b, uint64_t n_cap, const uint32_t* n_dev,
                                 int comb, uint32_t* __restrict__ mask) {
  // one warp per mask word: lane j tests row 32w + j (coalesced), __ballot_sync assembles the word
  const uint64_t n = n_dev ? *n_dev : n_cap;
  const uint64_t nw = (n + 31) / 32;
  const int lane = threadIdx.x & 31;
  const uint64_t warps = (uint64_t)gridDim.x * (blockDim.x >> 5);
  for (uint64_t w = blockIdx.x * (uint64_t)(blockDim.x >> 5) + (threadIdx.x >> 5); w < nw; w += warps) {
    const uint64_t i = w * 32 + lane;
    const bool p = i < n && a[i] < b[i];
    uint32_t bits = __ballot_sync(~0u, p);
    if (lane == 0) {
      if (comb == AND) bits &= mask[w];
      else if (comb == OR) bits |= mask[w];
      mask[w] = bits;
    }
  }
}
template <typename A, typename B, typename O = int32_t>
__global__ void key_pack_kernel(const A* __restrict__ a, const B* __restrict__ b, int32_t K, const uint32_t* n_dev,
                                uint64_t n_cap, O* __restrict__ out) {
  const uint64_t n = n_dev ? *n_dev : n_cap;
  for (uint64_t i = blockIdx.x * (uint64_t)blockDim.x + threadIdx.x; i < n; i += (uint64_t)gridDim.x * blockDim.x)
    out[i] = (O)((int32_t)a[i] * K + (int32_t)b[i]);
}
__global__ void groupby_count_dense_kernel(const int32_t* __restrict__ key, const uint32_t* n_dev,
                                           unsigned long long* res, uint32_t G) {
  extern __shared__ unsigned long long sh[];                    // privatised when G is small
  const uint32_t n = *n_dev;
  for (uint32_t g = threadIdx.x; g < G; g += blockDim.x) sh[g] = 0;
  __syncthreads();
  for (uint32_t i = blockIdx.x * blockDim.x + threadIdx.x; i < n; i += gridDim.x * blockDim.x) atomicAdd(sh + key[i], 1ull);
  __syncthreads();
  for (uint32_t g = threadIdx.x; g < G; g += blockDim.x)
    if (sh[g]) atomicAdd(res + g, sh[g]);
}
template <typename T>
__global__ void in_mask_kernel(const T* __restrict__ x, uint64_t n_cap, const uint32_t* n_dev,
                               const uint32_t* __restrict__ table, int comb, uint32_t* __restrict__ mask) {
  __shared__ uint32_t tab[8];
  if (threadIdx.x < 8) tab[threadIdx.x] = table[threadIdx.x];
  __syncthreads();
  const uint64_t n = n_dev ? *n_dev : n_cap;
  const uint64_t nw = (n + 31) / 32;
  const int lane = threadIdx.x & 31;
  const uint64_t warps = (uint64_t)gridDim.x * (blockDim.x >> 5);
  for (uint64_t w = blockIdx.x * (uint64_t)(blockDim.x >> 5) + (threadIdx.x >> 5); w < nw; w += warps) {
    const uint64_t i = w * 32 + lane;
    bool p = false;
    if (i < n) {
      const uint32_t v = (uint32_t)(uint8_t)x[i];
      p = (tab[v >> 5] >> (v & 31)) & 1;
    }
    uint32_t bits = __ballot_sync(~0u, p);
    if (lane == 0) {
      if (comb == AND) bits &= mask[w];
      else if (comb == OR) bits |= mask[w];
      mask[w] = bits;
    }
  }
}
__global__ void mask_logic_kernel(const uint32_t* __restrict__ a, const uint32_t* __restrict__ b, uint64_t n_cap,
                                  const uint32_t* n_dev, int op, uint32_t* __restrict__ out) {
  const uint64_t n = n_dev ? *n_dev : n_cap;
  const uint64_t nw = (n + 31) / 32;
  for (uint64_t w = blockIdx.x * (uint64_t)blockDim.x + threadIdx.x; w < nw; w += (uint64_t)gridDim.x * blockDim.x)
    out[w] = op == AND ? (a[w] & b[w]) : (a[w] | b[w]);
}
template <typename T, typename O>
__global__ void affine_const_kernel(const T* __restrict__ x, int32_t a, int32_t c, const uint32_t* n_dev, uint64_t n_cap,
                                    O* __restrict__ out) {
  const uint64_t n = n_dev ? *n_dev : n_cap;
  for (uint64_t i = blockIdx.x * (uint64_t)blockDim.x + threadIdx.x; i < n; i += (uint64_t)gridDim.x * blockDim.x)
    out[i] = (O)(a * (int32_t)x[i] + c);
}
template <typename A, typename B, typename O>
__global__ void mul_kernel(const A* __restrict__ a, const B* __restrict__ b, const uint32_t* n_dev, uint64_t n_cap,
                           O* __restrict__ out) {
  const uint64_t n = n_dev ? *n_dev : n_cap;
  for (uint64_t i = blockIdx.x * (uint64_t)blockDim.x + threadIdx.x; i < n; i += (uint64_t)gridDim.x * blockDim.x)
    out[i] = (O)a[i] * (O)b[i];
}
__global__ void scatter_col_kernel(const int64_t* tmp, int G, int W, int v, unsigned long long* res) {
  for (int g = threadIdx.x; g < G; g += 32) res[g * W + v] = (unsigned long long)tmp[g];
}
struct ValCol {
  const void* p;
  int bytes;  // 1, 2, 4 or 8 (signed)
};
struct ValCols {
  ValCol c[6];
  int n;
};
__device__ __forceinline__ long long load_val(const ValCol& v, uint64_t i) {
  switch (v.bytes) {
    case 1: return ((const int8_t*)v.p)[i];
    case 2: return ((const int16_t*)v.p)[i];
    case 4: return ((const int32_t*)v.p)[i];
    default: return ((const int64_t*)v.p)[i];
  }
}
template <typename K>
__global__ void groupby_multi_kernel(const K* __restrict__ key, const uint32_t* __restrict__ mask, ValCols vals,
                                     const uint32_t* n_dev, uint64_t n_cap, int G, unsigned long long* res) {
  extern __shared__ unsigned long long acc[];      // [G][vals.n + 1], count last
  const int W = vals.n + 1;
  for (int t = threadIdx.x; t < G * W; t += blockDim.x) acc[t] = 0;
  __syncthreads();
  const uint64_t n = n_dev ? *n_dev : n_cap;
  for (uint64_t i = blockIdx.x * (uint64_t)blockDim.x + threadIdx.x; i < n; i += (uint64_t)gridDim.x * blockDim.x) {
    if (mask && !((mask[i >> 5] >> (i & 31)) & 1)) continue;
    const int k = (int)key[i];
    for (int v = 0; v < vals.n; ++v) atomicAdd(acc + k * W + v, (unsigned long long)load_val(vals.c[v], i));
    atomicAdd(acc + k * W + vals.n, 1ull);
  }
  __syncthreads();
  for (int t = threadIdx.x; t < G * W; t += blockDim.x)
    if (acc[t]) atomicAdd(res + t, acc[t]);
}
template <typename K, typename V>
__global__ void groupby_one_reg8_kernel(const K* __restrict__ key, const uint32_t* __restrict__ mask,
                                        const V* __restrict__ val, const uint32_t* n_dev, uint64_t n_cap, int G,
                                        unsigned long long* res) {
  // one value column (val == nullptr: count), 8 groups in registers per thread, merged once per warp.
  // Each thread takes 16 consecutive rows per step with 16 B vector loads (key, values) and one mask word read.
  static_assert(sizeof(K) == 1, "int8 keys");
  long long a[8] = {0, 0, 0, 0, 0, 0, 0, 0};
  const uint64_t n = n_dev ? *n_dev : n_cap;
  const uint64_t chunks = n / 16;
  for (uint64_t c = blockIdx.x * (uint64_t)blockDim.x + threadIdx.x; c < chunks; c += (uint64_t)gridDim.x * blockDim.x) {
    const uint64_t i = c * 16;
    const uint4 kk = *reinterpret_cast<const uint4*>(key + i);
    const K* kv = reinterpret_cast<const K*>(&kk);
    const uint32_t mb = mask ? (mask[i >> 5] >> (i & 31)) & 0xffffu : 0xffffu;
    V vv[16];
    if (val) {
#pragma unroll
      for (int q = 0; q < (int)(16 * sizeof(V) / 16); ++q)
        reinterpret_cast<uint4*>(vv)[q] = reinterpret_cast<const uint4*>(val + i)[q];
    }
#pragma unroll
    for (int j = 0; j < 16; ++j) {
      const long long x = ((mb >> j) & 1) ? (val ? (long long)vv[j] : 1) : 0;
      switch ((int)kv[j]) {
        case 0: a[0] += x; break;
        case 1: a[1] += x; break;
        case 2: a[2] += x; break;
        case 3: a[3] += x; break;
        case 4: a[4] += x; break;
        case 5: a[5] += x; break;
        case 6: a[6] += x; break;
        case 7: a[7] += x; break;
      }
    }
  }
  for (uint64_t i = chunks * 16 + blockIdx.x * (uint64_t)blockDim.x + threadIdx.x; i < n;
       i += (uint64_t)gridDim.x * blockDim.x) {                           // tail
    if (mask && !((mask[i >> 5] >> (i & 31)) & 1)) continue;
    const long long x = val ? (long long)val[i] : 1;
    const int k = (int)key[i];
    if (k >= 0 && k < 8) a[k] += x;
  }
#pragma unroll
  for (int g = 0; g < 8; ++g) {
    long long t = a[g];
#pragma unroll
    for (int o = 16; o; o >>= 1) t += __shfl_down_sync(~0u, t, o);
    if ((threadIdx.x & 31) == 0 && t && g < G) atomicAdd(res + g, (unsigned long long)t);
  }
}
__global__ void groupby_sum_dense_kernel(const int32_t* __restrict__ key, const int64_t* __restrict__ val,
                                         const uint32_t* n_dev, unsigned long long* res) {
  const uint32_t n = *n_dev;
  for (uint32_t i = blockIdx.x * blockDim.x + threadIdx.x; i < n; i += gridDim.x * blockDim.x)
    atomicAdd(res + key[i], (unsigned long long)val[i]);
}
__global__ void set_i64_kernel(long long* p, long long v) { *p = v; }
__global__ void reduce_max_kernel(const int64_t* __restrict__ x, uint64_t n, long long* out) {
  long long m = LLONG_MIN;
  for (uint64_t i = blockIdx.x * (uint64_t)blockDim.x + threadIdx.x; i < n; i += (uint64_t)gridDim.x * blockDim.x)
    m = max(m, (long long)x[i]);
#pragma unroll
  for (int o = 16; o; o >>= 1) m = max(m, __shfl_down_sync(~0u, m, o));
  if ((threadIdx.x & 31) == 0) atomicMax(out, m);
}
__global__ void select_eq_dev_kernel(const int64_t* __restrict__ x, uint64_t n, const long long* v,
                                     uint32_t* __restrict__ out, uint32_t* count) {
  const long long t = *v;
  for (uint64_t i = blockIdx.x * (uint64_t)blockDim.x + threadIdx.x; i < n; i += (uint64_t)gridDim.x * blockDim.x)
    if ((long long)x[i] == t) out[atomicAdd(count, 1u)] = (uint32_t)i;
}
__global__ void gather_rows_kernel(const uint8_t* __restrict__ src, int w, const uint32_t* __restrict__ idx,
                                   const uint32_t* n_dev, uint8_t* __restrict__ out) {
  const uint32_t n = *n_dev;
  for (uint32_t t = blockIdx.x * blockDim.x + threadIdx.x; t < n * (uint32_t)w; t += gridDim.x * blockDim.x)
    out[t] = src[(size_t)idx[t / w] * w + t % w];
}

// ------------------------------------------------------------------------------------------- host wrappers
struct Ops {
  int sms;
  cudaStream_t s = 0;
  int64_t* scratch = nullptr;
  int64_t* scratch_i64(int n) {
    if (!scratch) cudaMalloc(&scratch, 4096 * 8);
    return scratch;
  }
  template <typename T>
  void cmp_mask(const T* col, uint64_t n_cap, const uint32_t* n_dev, T lo, T hi, Comb comb, uint32_t* mask) {
    const uint64_t chunks = (n_cap + 1023) / 1024;
    const uint64_t blocks = std::min<uint64_t>((chunks + 7) / 8, (uint64_t)sms * 8);
    cmp_mask_kernel<T><<<(unsigned)std::max<uint64_t>(blocks, 1), 256, 0, s>>>(col, n_cap, n_dev, lo, hi, comb, mask);
  }
  void select_mask(const uint32_t* mask, uint64_t n_cap, const uint32_t* n_dev, uint32_t* out, uint32_t* count) {
    cudaMemsetAsync(count, 0, 4, s);
    select_mask_kernel<<<sms * 8, 256, 0, s>>>(mask, n_cap, n_dev, out, count);
  }
  template <typename T>
  void gather(const T* src, const uint32_t* idx, const uint32_t* n_dev, T* out) {
    gather_kernel<T><<<sms * 8, 256, 0, s>>>(src, idx, n_dev, out);
  }
  template <typename A, typename B>
  void mul_wide(const A* a, const B* b, const uint32_t* n_dev, int64_t* out) {
    mul_wide_kernel<A, B><<<sms * 8, 256, 0, s>>>(a, b, n_dev, out);
  }
  template <typename T>
  void rsub_const(const T* x, int32_t c, const uint32_t* n_dev, int32_t* out) {
    rsub_const_kernel<T><<<sms * 8, 256, 0, s>>>(x, c, n_dev, out);
  }
  void groupby_sum_dense(const int32_t* key, const int64_t* val, const uint32_t* n_dev, int64_t* res, uint32_t G) {
    cudaMemsetAsync(res, 0, (size_t)G * 8, s);
    groupby_sum_dense_kernel<<<sms * 8, 256, 0, s>>>(key, val, n_dev, reinterpret_cast<unsigned long long*>(res));
  }
  template <typename T>
  void cmp2_mask(const T* a, const T* b, uint64_t n_cap, const uint32_t* n_dev, Comb comb, uint32_t* mask) {
    cmp2_mask_kernel<T><<<sms * 8, 256, 0, s>>>(a, b, n_cap, n_dev, comb, mask);
  }
  template <typename A, typename B, typename O = int32_t>
  void key_pack(const A* a, const B* b, int32_t K, const uint32_t* n_dev, O* out, uint64_t n_cap = 0) {
    key_pack_kernel<A, B, O><<<sms * 8, 256, 0, s>>>(a, b, K, n_dev, n_cap, out);
  }
  void groupby_count_dense(const int32_t* key, const uint32_t* n_dev, int64_t* res, uint32_t G) {  // G <= 4096
    cudaMemsetAsync(res, 0, (size_t)G * 8, s);
    groupby_count_dense_kernel<<<sms * 4, 256, G * 8, s>>>(key, n_dev, reinterpret_cast<unsigned long long*>(res), G);
  }
  template <typename T>
  void in_mask(const T* x, uint64_t n_cap, const uint32_t* n_dev, const uint32_t* table, Comb comb, uint32_t* mask) {
    in_mask_kernel<T><<<sms * 8, 256, 0, s>>>(x, n_cap, n_dev, table, comb, mask);
  }
  void mask_logic(const uint32_t* a, const uint32_t* b, uint64_t n_cap, const uint32_t* n_dev, Comb op, uint32_t* out) {
    mask_logic_kernel<<<sms * 8, 256, 0, s>>>(a, b, n_cap, n_dev, op, out);
  }
  template <typename T, typename O>
  void affine_const(const T* x, int32_t a, int32_t c, const uint32_t* n_dev, uint64_t n_cap, O* out) {
    affine_const_kernel<T, O><<<sms * 8, 256, 0, s>>>(x, a, c, n_dev, n_cap, out);
  }
  template <typename A, typename B, typename O>
  void mul(const A* a, const B* b, const uint32_t* n_dev, uint64_t n_cap, O* out) {
    mul_kernel<A, B, O><<<sms * 8, 256, 0, s>>>(a, b, n_dev, n_cap, out);
  }
  template <typename K>
  void groupby_multi(const K* key, const uint32_t* mask, ValCols vals, const uint32_t* n_dev, uint64_t n_cap, int G,
                     int64_t* res) {
    cudaMemsetAsync(res, 0, (size_t)G * (vals.n + 1) * 8, s);
    auto r = reinterpret_cast<unsigned long long*>(res);
    if (G <= 8) {  // one register-accumulating pass per value column + one for the count; results in a [G][n+1] table
      int64_t* tmp = scratch_i64(G);
      for (int v = 0; v <= vals.n; ++v) {
        cudaMemsetAsync(tmp, 0, G * 8, s);
        auto t = reinterpret_cast<unsigned long long*>(tmp);
        const ValCol c = v < vals.n ? vals.c[v] : ValCol{nullptr, 1};
        if (c.bytes == 1) groupby_one_reg8_kernel<K, int8_t><<<sms * 8, 256, 0, s>>>(key, mask, (const int8_t*)c.p, n_dev, n_cap, G, t);
        else if (c.bytes == 2) groupby_one_reg8_kernel<K, int16_t><<<sms * 8, 256, 0, s>>>(key, mask, (const int16_t*)c.p, n_dev, n_cap, G, t);
        else if (c.bytes == 4) groupby_one_reg8_kernel<K, int32_t><<<sms * 8, 256, 0, s>>>(key, mask, (const int32_t*)c.p, n_dev, n_cap, G, t);
        else groupby_one_reg8_kernel<K, int64_t><<<sms * 8, 256, 0, s>>>(key, mask, (const int64_t*)c.p, n_dev, n_cap, G, t);
        scatter_col_kernel<<<1, 32, 0, s>>>(tmp, G, vals.n + 1, v, r);
      }
      return;
    }
    groupby_multi_kernel<K><<<sms * 8, 256, (size_t)G * (vals.n + 1) * 8, s>>>(
        key, mask, vals, n_dev, n_cap, G, reinterpret_cast<unsigned long long*>(res));
  }
  void reduce_max(const int64_t* x, uint64_t n, long long* out) {
    set_i64_kernel<<<1, 1, 0, s>>>(out, LLONG_MIN);
    reduce_max_kernel<<<sms * 4, 256, 0, s>>>(x, n, out);
  }
  void select_eq_dev(const int64_t* x, uint64_t n, const long long* v, uint32_t* out, uint32_t* count) {
    cudaMemsetAsync(count, 0, 4, s);
    select_eq_dev_kernel<<<sms * 4, 256, 0, s>>>(x, n, v, out, count);
  }
  void gather_rows(const uint8_t* src, int w, const uint32_t* idx, const uint32_t* n_dev, uint8_t* out) {
    gather_rows_kernel<<<sms, 256, 0, s>>>(src, w, idx, n_dev, out);
  }
  void reduce_sum(const int64_t* x, const uint32_t* n_dev, unsigned long long* out, int blocks = 0) {
    cudaMemsetAsync(out, 0, 8, s);
    reduce_sum_kernel<<<blocks ? blocks : sms * 4, 256, 0, s>>>(x, n_dev, out);
  }
};
