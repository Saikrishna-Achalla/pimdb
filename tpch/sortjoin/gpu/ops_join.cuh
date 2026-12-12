// Generic GPU operators added for the sorted-layout join work (tpch/sortjoin). They extend ../../gpu/ops.cuh, whose
// operators are used unchanged. No operator knows about a query: each is typed and parameterised, and queries are
// chains of them (project rule: no per-query fusion).
//
//   scan_excl_u32   : exclusive prefix sum of uint32 over n (n on the device or the host), total on the device.
//                     Fixed grid of NB blocks, each owning one contiguous chunk (count, scan of block sums, re-scan).
//   select_ordered  : bitmask -> row ids of set bits in ascending order (stream compaction that keeps order), count
//                     on the device. Same three-phase chunk scheme on popcounts of mask words.
//   probe_bitmap<K> : mask bit i = B[key[i]] (semi-join of a column of dense keys against a key bitmap), SET/AND/OR.
//   probe_window8   : the sorted-layout semi-join: key = base[i >> blk_log2] + ((lb8[i] - base) mod 256), bit = B[key]
//                     (low byte of the key per row + the first key of each block of 2^blk_log2 rows), SET/AND/OR.
//   cut_windows     : for each block c (one bank column command), the 256 bits of B for keys base[c] .. base[c]+255,
//                     bit for key k at position k mod 256 (8 x 32-bit words per block).
//   expand_ranges   : for each id j < n, emit off[id[j]] .. off[id[j]+1]-1 (CSR expansion of per-key offsets) and,
//                     optionally, the segment number j of each emitted row; count on the device.
//   run_ids         : sorted keys -> run number of every element, the key of every run, and the number of runs.
//   seg_reduce<V>   : out[run[i]] op= v[i] (SUM / MIN / MAX), out pre-filled with fill<V>.
//   cmp2_op<A,B>    : mask bit = a[i] OP b[i] (LT LE EQ NE GT GE) for two columns of the same rows, SET/AND/OR.
//   bucketize<T>    : out[i] = (number of bounds <= x[i]) - 1 (e.g. year of a day number), int8 output.
//   where_val<T>    : out[i] = mask bit i ? a[i] : c.
//   affine64<T>     : out[i] = int64(x[i]) * m + c.
//   shl_or64        : out[i] = (a[i] << sh) | b[i] on uint64 (composite sort keys).
//   groupby_count_global : res[key[i]] += 1 (int64), any domain size (global atomics).
//   fill<T>         : out[i] = v, i < n (n on the device).
//   probe_bitmap2<K>: probe_bitmap with a summary of B (1 bit per 2^g keys, <= 32 KB) in shared memory; B in L2 is
//                     read only where the summary bit is set (two-level bitmap; helps sparse sets)
//   in_set8         : mask bit = (8-bit code in a 256-bit set), thread per mask word with 16 B loads
//   prefix_mask     : mask bit = fixed-width string starts with a prefix (LIKE 'abc%')
//   seg_find<K>     : the row of segment seg[i] (CSR offsets) whose value equals target[i], or -1
//   find_sorted     : position of key[i] in an ascending uint32 array (binary search), or -1
//   set_bits        : bitmap scatter B[key[i]] = 1
//   segment_any     : per id, OR of a bitmap over the id's run of fact rows (CSR offsets)
//   sort_pairs_desc : sort (uint64 key, uint32 value) pairs by key, descending (cub radix sort). The number of items
//                     is read back to the host first (one device -> host copy and stream sync, counted in the time).
#pragma once
#include <cuda_runtime.h>
#include <cub/cub.cuh>
#include <cstdint>

#include "../../gpu/ops.cuh"

enum CmpOp { LT = 0, LE = 1, EQ = 2, NE = 3, GT = 4, GE = 5 };
enum RedOp { RSUM = 0, RMIN = 1, RMAX = 2 };

namespace sj {
constexpr int NB = 1024;       // chunks (blocks) of the three-phase scans
constexpr int TB = 256;        // threads per block in the scans

__device__ __forceinline__ uint64_t dev_n(uint64_t n_cap, const uint32_t* n_dev) { return n_dev ? *n_dev : n_cap; }
__device__ __forceinline__ void chunk_of(uint64_t n, uint64_t& lo, uint64_t& hi) {
  const uint64_t c = (n + NB - 1) / NB;
  lo = min(n, (uint64_t)blockIdx.x * c);
  hi = min(n, lo + c);
}
// writes word w of the mask: SET, or AND / OR with the word already there (read only when needed)
__device__ __forceinline__ void put(uint32_t* mask, uint64_t w, uint32_t b, int comb) {
  if (comb == AND) b &= mask[w];
  else if (comb == OR) b |= mask[w];
  mask[w] = b;
}

// ---------------------------------------------------------------- scan of uint32
__global__ void chunk_sum_kernel(const uint32_t* __restrict__ in, uint64_t n_cap, const uint32_t* n_dev, uint32_t* bsum) {
  using BR = cub::BlockReduce<uint32_t, TB>;
  __shared__ typename BR::TempStorage t;
  uint64_t lo, hi;
  chunk_of(dev_n(n_cap, n_dev), lo, hi);
  uint32_t s = 0;
  for (uint64_t i = lo + threadIdx.x; i < hi; i += TB) s += in[i];
  s = BR(t).Sum(s);
  if (threadIdx.x == 0) bsum[blockIdx.x] = s;
}
__global__ void scan_bsum_kernel(uint32_t* bsum, uint32_t* total) {   // one block of NB threads, in place
  using BS = cub::BlockScan<uint32_t, NB>;
  __shared__ typename BS::TempStorage t;
  uint32_t v = bsum[threadIdx.x], agg;
  BS(t).ExclusiveSum(v, v, agg);
  bsum[threadIdx.x] = v;
  if (threadIdx.x == 0 && total) *total = agg;
}
__global__ void chunk_scan_kernel(const uint32_t* __restrict__ in, uint64_t n_cap, const uint32_t* n_dev,
                                  const uint32_t* __restrict__ boff, uint32_t* __restrict__ out) {
  using BS = cub::BlockScan<uint32_t, TB>;
  __shared__ typename BS::TempStorage t;
  uint64_t lo, hi;
  chunk_of(dev_n(n_cap, n_dev), lo, hi);
  uint32_t carry = boff[blockIdx.x];
  for (uint64_t b0 = lo; b0 < hi; b0 += TB) {
    const uint64_t i = b0 + threadIdx.x;
    uint32_t v = i < hi ? in[i] : 0, agg;
    BS(t).ExclusiveSum(v, v, agg);
    if (i < hi) out[i] = carry + v;
    carry += agg;
    __syncthreads();
  }
}

// ---------------------------------------------------------------- ordered select
__device__ __forceinline__ uint32_t word_bits(const uint32_t* mask, uint64_t w, uint64_t n) {
  uint32_t b = mask[w];
  if ((w + 1) * 32 > n) b &= (n % 32) ? ((1u << (n % 32)) - 1) : ~0u;
  return b;
}
__global__ void sel_count_kernel(const uint32_t* __restrict__ mask, uint64_t n_cap, const uint32_t* n_dev, uint32_t* bsum) {
  using BR = cub::BlockReduce<uint32_t, TB>;
  __shared__ typename BR::TempStorage t;
  const uint64_t n = dev_n(n_cap, n_dev);
  uint64_t lo, hi;
  chunk_of((n + 31) / 32, lo, hi);
  uint32_t s = 0;
  for (uint64_t w = lo + threadIdx.x; w < hi; w += TB) s += __popc(word_bits(mask, w, n));
  s = BR(t).Sum(s);
  if (threadIdx.x == 0) bsum[blockIdx.x] = s;
}
__global__ void sel_write_kernel(const uint32_t* __restrict__ mask, uint64_t n_cap, const uint32_t* n_dev,
                                 const uint32_t* __restrict__ boff, uint32_t* __restrict__ out) {
  using BS = cub::BlockScan<uint32_t, TB>;
  __shared__ typename BS::TempStorage t;
  const uint64_t n = dev_n(n_cap, n_dev);
  uint64_t lo, hi;
  chunk_of((n + 31) / 32, lo, hi);
  uint32_t carry = boff[blockIdx.x];
  for (uint64_t b0 = lo; b0 < hi; b0 += TB) {
    const uint64_t w = b0 + threadIdx.x;
    uint32_t b = w < hi ? word_bits(mask, w, n) : 0, pos, agg;
    BS(t).ExclusiveSum((uint32_t)__popc(b), pos, agg);
    pos += carry;
    while (b) {
      const int j = __ffs(b) - 1;
      out[pos++] = (uint32_t)(w * 32 + j);
      b &= b - 1;
    }
    carry += agg;
    __syncthreads();
  }
}

// ---------------------------------------------------------------- probes
// thread per mask word: its 32 rows are loaded with 16 B vector loads (all loads issued before the lookups)
template <typename T>
__device__ __forceinline__ void load32(const T* __restrict__ p, T (&v)[32]) {
#pragma unroll
  for (int q = 0; q < (int)(32 * sizeof(T) / 16); ++q)
    reinterpret_cast<uint4*>(v)[q] = __ldg(reinterpret_cast<const uint4*>(p) + q);
}
template <typename K>
__global__ void probe_bitmap_kernel(const K* __restrict__ key, uint64_t n_cap, const uint32_t* n_dev,
                                    const uint32_t* __restrict__ B, int comb, uint32_t* __restrict__ mask) {
  const uint64_t n = dev_n(n_cap, n_dev), nw = (n + 31) / 32;
  for (uint64_t w = blockIdx.x * (uint64_t)blockDim.x + threadIdx.x; w < nw; w += (uint64_t)gridDim.x * blockDim.x) {
    const uint64_t i0 = w * 32;
    uint32_t bits = 0;
    if (i0 + 32 <= n) {
      K v[32];
      load32(key + i0, v);
#pragma unroll
      for (int j = 0; j < 32; ++j) {
        const uint32_t k = (uint32_t)v[j];
        bits |= ((__ldg(B + (k >> 5)) >> (k & 31)) & 1u) << j;
      }
    } else {
      for (int j = 0; i0 + j < n; ++j) {
        const uint32_t k = (uint32_t)key[i0 + j];
        bits |= ((B[k >> 5] >> (k & 31)) & 1u) << j;
      }
    }
    put(mask, w, bits, comb);
  }
}
// thread per mask word: 32 low bytes = two 16 B loads
__global__ void probe_window8_kernel(const uint8_t* __restrict__ lb, const int32_t* __restrict__ base, int blk_log2,
                                     uint64_t n, const uint32_t* __restrict__ B, int comb, uint32_t* __restrict__ mask) {
  const uint64_t nw = (n + 31) / 32;
  for (uint64_t w = blockIdx.x * (uint64_t)blockDim.x + threadIdx.x; w < nw; w += (uint64_t)gridDim.x * blockDim.x) {
    const uint64_t i0 = w * 32;
    const int32_t b = __ldg(base + (i0 >> blk_log2));     // 32 rows never cross a block (blocks are >= 32 rows)
    uint32_t bits = 0;
    if (i0 + 32 <= n) {
      uint4 q[2];
      q[0] = __ldg(reinterpret_cast<const uint4*>(lb + i0));
      q[1] = __ldg(reinterpret_cast<const uint4*>(lb + i0) + 1);
      const uint8_t* v = reinterpret_cast<const uint8_t*>(q);
#pragma unroll
      for (int j = 0; j < 32; ++j) {
        const uint32_t k = (uint32_t)b + ((uint32_t)(v[j] - (b & 255)) & 255u);
        bits |= ((__ldg(B + (k >> 5)) >> (k & 31)) & 1u) << j;
      }
    } else {
      for (int j = 0; i0 + j < n; ++j) {
        const uint32_t k = (uint32_t)b + ((uint32_t)(lb[i0 + j] - (b & 255)) & 255u);
        bits |= ((B[k >> 5] >> (k & 31)) & 1u) << j;
      }
    }
    put(mask, w, bits, comb);
  }
}
__device__ __forceinline__ uint32_t bits32(const uint32_t* __restrict__ B, uint32_t k) {   // bits k .. k+31 of B
  return __funnelshift_r(__ldg(B + (k >> 5)), __ldg(B + (k >> 5) + 1), k & 31);
}
// thread per output word j of block c: positions p = 32j .. 32j+31 hold keys b0 + p (p >= lo) or b0 + 256 + p (p < lo)
// with b0 = base & ~255, lo = base & 255; B must be zero beyond nbits (+ one padding word)
__global__ void cut_windows_kernel(const uint32_t* __restrict__ B, uint64_t nbits, const int32_t* __restrict__ base,
                                   uint64_t ncmd, uint32_t* __restrict__ out) {
  for (uint64_t t = blockIdx.x * (uint64_t)blockDim.x + threadIdx.x; t < ncmd * 8; t += (uint64_t)gridDim.x * blockDim.x) {
    const uint32_t b = (uint32_t)__ldg(base + (t >> 3)), b0 = b & ~255u, lo = b & 255u, p0 = 32u * (uint32_t)(t & 7);
    const uint32_t hiw = bits32(B, b0 + p0), low = bits32(B, b0 + 256 + p0);
    const uint32_t m = lo <= p0 ? 0u : (lo >= p0 + 32 ? ~0u : ((1u << (lo - p0)) - 1u));
    out[t] = (low & m) | (hiw & ~m);
  }
}

// ---------------------------------------------------------------- two-level probe and vectorized 8-bit IN-set
// summary bit j = OR of B over keys [j << g, (j + 1) << g); the probe keeps the summary in shared memory and reads B
// (in L2) only for keys whose summary bit is set
__global__ void summarize_kernel(const uint32_t* __restrict__ B, uint64_t nbits, int g, uint64_t nsw, uint32_t* __restrict__ S2) {
  for (uint64_t u = blockIdx.x * (uint64_t)blockDim.x + threadIdx.x; u < nsw; u += (uint64_t)gridDim.x * blockDim.x) {
    uint32_t w = 0;
    for (int b = 0; b < 32; ++b) {
      const uint64_t k0 = ((u * 32 + b) << g);
      if (k0 >= nbits) break;
      bool any = false;
      if (g < 5) any = (B[k0 >> 5] >> (k0 & 31)) & ((1u << (1 << g)) - 1u);
      else
        for (uint64_t q = k0 >> 5; q < ((k0 + (1ull << g)) >> 5) && q * 32 < nbits; ++q) any |= B[q] != 0;
      w |= (uint32_t)any << b;
    }
    S2[u] = w;
  }
}
template <typename K>
__global__ void probe2_kernel(const K* __restrict__ key, uint64_t n_cap, const uint32_t* n_dev, const uint32_t* __restrict__ B,
                              const uint32_t* __restrict__ S2, int g, int nsw, int comb, uint32_t* __restrict__ mask) {
  extern __shared__ uint32_t sh[];
  for (int t = threadIdx.x; t < nsw; t += blockDim.x) sh[t] = S2[t];
  __syncthreads();
  const uint64_t n = dev_n(n_cap, n_dev), nw = (n + 31) / 32;
  for (uint64_t w = blockIdx.x * (uint64_t)blockDim.x + threadIdx.x; w < nw; w += (uint64_t)gridDim.x * blockDim.x) {
    const uint64_t i0 = w * 32;
    uint32_t bits = 0;
    if (i0 + 32 <= n) {
      K v[32];
      load32(key + i0, v);
#pragma unroll
      for (int j = 0; j < 32; ++j) {
        const uint32_t k = (uint32_t)v[j], c = k >> g;
        if ((sh[c >> 5] >> (c & 31)) & 1u) bits |= ((__ldg(B + (k >> 5)) >> (k & 31)) & 1u) << j;
      }
    } else {
      for (int j = 0; i0 + j < n; ++j) {
        const uint32_t k = (uint32_t)key[i0 + j];
        bits |= ((B[k >> 5] >> (k & 31)) & 1u) << j;
      }
    }
    put(mask, w, bits, comb);
  }
}
// thread per mask word: 32 one-byte codes (two 16 B loads), 256-bit set in shared memory
__global__ void in_set8_kernel(const uint8_t* __restrict__ x, uint64_t n_cap, const uint32_t* n_dev,
                               const uint32_t* __restrict__ table, int comb, uint32_t* __restrict__ mask) {
  __shared__ uint32_t tab[8];
  if (threadIdx.x < 8) tab[threadIdx.x] = table[threadIdx.x];
  __syncthreads();
  const uint64_t n = dev_n(n_cap, n_dev), nw = (n + 31) / 32;
  for (uint64_t w = blockIdx.x * (uint64_t)blockDim.x + threadIdx.x; w < nw; w += (uint64_t)gridDim.x * blockDim.x) {
    const uint64_t i0 = w * 32;
    uint32_t bits = 0;
    if (i0 + 32 <= n) {
      uint8_t v[32];
      load32(x + i0, v);
#pragma unroll
      for (int j = 0; j < 32; ++j) bits |= ((tab[v[j] >> 5] >> (v[j] & 31)) & 1u) << j;
    } else {
      for (int j = 0; i0 + j < n; ++j) bits |= ((tab[x[i0 + j] >> 5] >> (x[i0 + j] & 31)) & 1u) << j;
    }
    put(mask, w, bits, comb);
  }
}


// ---------------------------------------------------------------- strings, searches, scatter
// mask bit = the fixed-width string of row i starts with prefix (plen bytes)
__global__ void prefix_mask_kernel(const uint8_t* __restrict__ chars, int width, uint64_t n, const uint8_t* __restrict__ pre,
                                   int plen, int comb, uint32_t* __restrict__ mask) {
  __shared__ uint8_t p[64];
  if (threadIdx.x < plen) p[threadIdx.x] = pre[threadIdx.x];
  __syncthreads();
  const uint64_t nw = (n + 31) / 32;
  const int lane = threadIdx.x & 31;
  const uint64_t warps = (uint64_t)gridDim.x * (blockDim.x >> 5);
  for (uint64_t w = blockIdx.x * (uint64_t)(blockDim.x >> 5) + (threadIdx.x >> 5); w < nw; w += warps) {
    const uint64_t i = w * 32 + lane;
    bool ok = i < n;
    for (int j = 0; ok && j < plen; ++j) ok = chars[i * width + j] == p[j];
    const uint32_t bits = __ballot_sync(~0u, ok);
    if (lane == 0) put(mask, w, bits, comb);
  }
}
// out[i] = the row r in [off[seg[i]], off[seg[i]+1]) with val[r] == target[i] (first), or -1
template <typename K>
__global__ void seg_find_kernel(const int32_t* __restrict__ off, const int32_t* __restrict__ seg, const K* __restrict__ val,
                                const K* __restrict__ target, uint64_t n_cap, const uint32_t* n_dev, int32_t* __restrict__ out) {
  const uint64_t n = dev_n(n_cap, n_dev);
  for (uint64_t i = blockIdx.x * (uint64_t)blockDim.x + threadIdx.x; i < n; i += (uint64_t)gridDim.x * blockDim.x) {
    const int32_t s = seg[i], e = off[s + 1];
    const K t = target[i];
    int32_t r = off[s];
    while (r < e && val[r] != t) ++r;
    out[i] = r < e ? r : -1;
  }
}
// out[i] = position of key[i] in the ascending array a[0 .. *na) (binary search), or -1 (0xffffffff) if absent
__global__ void find_sorted_kernel(const uint32_t* __restrict__ a, const uint32_t* na, const int32_t* __restrict__ key,
                                   uint64_t n_cap, const uint32_t* n_dev, uint32_t* __restrict__ out) {
  const uint64_t n = dev_n(n_cap, n_dev);
  const uint32_t m = *na;
  for (uint64_t i = blockIdx.x * (uint64_t)blockDim.x + threadIdx.x; i < n; i += (uint64_t)gridDim.x * blockDim.x) {
    const uint32_t k = (uint32_t)key[i];
    uint32_t lo = 0, hi = m;
    while (lo < hi) {
      const uint32_t mid = (lo + hi) >> 1;
      if (a[mid] < k) lo = mid + 1;
      else hi = mid;
    }
    out[i] = (lo < m && a[lo] == k) ? lo : 0xffffffffu;
  }
}
// B[key[i]] = 1 (bitmap scatter)
__global__ void set_bits_kernel(const int32_t* __restrict__ key, uint64_t n_cap, const uint32_t* n_dev, uint32_t* B) {
  const uint64_t n = dev_n(n_cap, n_dev);
  for (uint64_t i = blockIdx.x * (uint64_t)blockDim.x + threadIdx.x; i < n; i += (uint64_t)gridDim.x * blockDim.x) {
    const uint32_t k = (uint32_t)key[i];
    atomicOr(B + (k >> 5), 1u << (k & 31));
  }
}
// mask bit j = OR of bitmap bits off[ids[j]] .. off[ids[j]+1]-1 (does a key's run of fact rows hold a set bit)
__global__ void segment_any_kernel(const int32_t* __restrict__ off, const uint32_t* __restrict__ ids, uint64_t n_cap,
                                   const uint32_t* n_dev, const uint32_t* __restrict__ bm, uint32_t* __restrict__ mask) {
  const uint64_t n = dev_n(n_cap, n_dev), nw = (n + 31) / 32;
  const int lane = threadIdx.x & 31;
  const uint64_t warps = (uint64_t)gridDim.x * (blockDim.x >> 5);
  for (uint64_t w = blockIdx.x * (uint64_t)(blockDim.x >> 5) + (threadIdx.x >> 5); w < nw; w += warps) {
    const uint64_t i = w * 32 + lane;
    bool any = false;
    if (i < n) {
      const uint32_t k = ids[i];
      for (int32_t r = off[k]; r < off[k + 1] && !any; ++r) any = (bm[r >> 5] >> (r & 31)) & 1u;
    }
    const uint32_t bits = __ballot_sync(~0u, any);
    if (lane == 0) mask[w] = bits;
  }
}

// ---------------------------------------------------------------- expansion, runs, segmented reduce
__global__ void range_len_kernel(const int32_t* __restrict__ off, const uint32_t* __restrict__ ids, uint64_t n_cap,
                                 const uint32_t* n_dev, uint32_t* __restrict__ len) {
  const uint64_t n = dev_n(n_cap, n_dev);
  for (uint64_t i = blockIdx.x * (uint64_t)blockDim.x + threadIdx.x; i < n; i += (uint64_t)gridDim.x * blockDim.x) {
    const uint32_t k = ids[i];
    len[i] = (uint32_t)(off[k + 1] - off[k]);
  }
}
// one warp per 32 ids: the warp writes its ids' output range together (coalesced); the id of output t is found
// by a 5-step binary search over the lanes' start positions (shuffles)
__global__ void range_fill_kernel(const int32_t* __restrict__ off, const uint32_t* __restrict__ ids, uint64_t n_cap,
                                  const uint32_t* n_dev, const uint32_t* __restrict__ pos, uint32_t* __restrict__ rows,
                                  uint32_t* __restrict__ seg) {
  const uint64_t n = dev_n(n_cap, n_dev);
  const int lane = threadIdx.x & 31;
  const uint64_t warps = (uint64_t)gridDim.x * (blockDim.x >> 5);
  for (uint64_t i0 = (blockIdx.x * (uint64_t)(blockDim.x >> 5) + (threadIdx.x >> 5)) * 32; i0 < n; i0 += warps * 32) {
    const uint64_t i = i0 + lane;
    const bool valid = i < n;
    int32_t a = 0, len = 0;
    uint32_t p = 0xffffffffu;
    if (valid) {
      const uint32_t k = ids[i];
      a = off[k];
      len = off[k + 1] - a;
      p = pos[i];
    }
    const int last = (n - 1 - i0) < 31 ? (int)(n - 1 - i0) : 31;
    const uint32_t start = __shfl_sync(~0u, p, 0), end = __shfl_sync(~0u, p + (uint32_t)len, last);
    for (uint32_t b0 = start; b0 < end; b0 += 32) {
      const uint32_t t = b0 + lane;
      int j = 0;
#pragma unroll
      for (int st = 16; st; st >>= 1) {
        const uint32_t pc = __shfl_sync(~0u, p, j + st);
        if (pc <= t) j += st;
      }
      const int32_t aj = __shfl_sync(~0u, a, j);
      const uint32_t pj = __shfl_sync(~0u, p, j);
      if (t < end) {
        rows[t] = (uint32_t)aj + (t - pj);
        if (seg) seg[t] = (uint32_t)(i0 + j);
      }
    }
  }
}
template <typename K>
__global__ void run_flag_kernel(const K* __restrict__ key, uint64_t n_cap, const uint32_t* n_dev, uint32_t* __restrict__ flag) {
  const uint64_t n = dev_n(n_cap, n_dev);
  for (uint64_t i = blockIdx.x * (uint64_t)blockDim.x + threadIdx.x; i < n; i += (uint64_t)gridDim.x * blockDim.x)
    flag[i] = (i == 0 || key[i] != key[i - 1]) ? 1u : 0u;
}
template <typename K>
__global__ void run_fin_kernel(const K* __restrict__ key, uint64_t n_cap, const uint32_t* n_dev,
                               const uint32_t* __restrict__ flag, uint32_t* __restrict__ run, K* __restrict__ uniq) {
  const uint64_t n = dev_n(n_cap, n_dev);
  for (uint64_t i = blockIdx.x * (uint64_t)blockDim.x + threadIdx.x; i < n; i += (uint64_t)gridDim.x * blockDim.x) {
    const bool f = (i == 0 || key[i] != key[i - 1]);
    const uint32_t r = run[i] + (f ? 1u : 0u) - 1u;    // run[] holds the exclusive scan of the flags on entry
    run[i] = r;
    if (f && uniq) uniq[r] = key[i];
  }
}
__device__ __forceinline__ void red(int64_t* p, int64_t v, int op) {
  if (op == RSUM) atomicAdd(reinterpret_cast<unsigned long long*>(p), (unsigned long long)v);
  else if (op == RMIN) atomicMin(reinterpret_cast<long long*>(p), (long long)v);
  else atomicMax(reinterpret_cast<long long*>(p), (long long)v);
}
__device__ __forceinline__ void red(int32_t* p, int32_t v, int op) {
  if (op == RSUM) atomicAdd(p, v);
  else if (op == RMIN) atomicMin(p, v);
  else atomicMax(p, v);
}
template <typename V, typename A>
__global__ void seg_reduce_kernel(const uint32_t* __restrict__ run, const V* __restrict__ val, uint64_t n_cap,
                                  const uint32_t* n_dev, int op, A* __restrict__ out) {
  const uint64_t n = dev_n(n_cap, n_dev);
  for (uint64_t i = blockIdx.x * (uint64_t)blockDim.x + threadIdx.x; i < n; i += (uint64_t)gridDim.x * blockDim.x)
    if (run[i] != 0xffffffffu) red(out + run[i], (A)val[i], op);
}

// ---------------------------------------------------------------- element-wise
__device__ __forceinline__ bool cmp_op(long long x, long long y, int op) {
  return op == LT ? x < y : op == LE ? x <= y : op == EQ ? x == y : op == NE ? x != y : op == GT ? x > y : x >= y;
}
// as cmp_mask_kernel: one warp per 1024-row chunk, coalesced 16 B vector loads (lane l takes vectors l, l+32, ...),
// bits assembled in shared memory, then one coalesced read-modify-write of the 32 mask words
template <typename A, typename B>
__global__ void cmp2_op_kernel(const A* __restrict__ a, const B* __restrict__ b, uint64_t n_cap, const uint32_t* n_dev,
                               int op, int comb, uint32_t* __restrict__ mask) {
  static_assert(sizeof(A) == sizeof(B), "same width");
  constexpr int VPV = 16 / sizeof(A), NV = 1024 / VPV;
  __shared__ uint32_t sw[8][32];
  const int lane = threadIdx.x & 31, wib = threadIdx.x >> 5;
  const uint64_t n = dev_n(n_cap, n_dev), chunks = (n + 1023) / 1024;
  const uint64_t warps = (uint64_t)gridDim.x * (blockDim.x >> 5);
  for (uint64_t ch = blockIdx.x * (uint64_t)(blockDim.x >> 5) + wib; ch < chunks; ch += warps) {
    sw[wib][lane] = 0;
    __syncwarp();
    const uint64_t base = ch * 1024;
    if (base + 1024 <= n) {
#pragma unroll
      for (int r = 0; r < NV / 32; ++r) {
        const int v = lane + 32 * r;
        uint4 qa = __ldg(reinterpret_cast<const uint4*>(a + base) + v), qb = __ldg(reinterpret_cast<const uint4*>(b + base) + v);
        const A* ea = reinterpret_cast<const A*>(&qa);
        const B* eb = reinterpret_cast<const B*>(&qb);
        uint32_t bits = 0;
#pragma unroll
        for (int j = 0; j < VPV; ++j) bits |= (uint32_t)cmp_op((long long)ea[j], (long long)eb[j], op) << j;
        const int row0 = v * VPV;
        atomicOr(&sw[wib][row0 >> 5], bits << (row0 & 31));
      }
    } else {
      for (uint64_t i = base + lane; i < n && i < base + 1024; i += 32)
        if (cmp_op((long long)a[i], (long long)b[i], op)) atomicOr(&sw[wib][(i - base) >> 5], 1u << ((i - base) & 31));
    }
    __syncwarp();
    const uint64_t w = ch * 32 + lane;
    if (w * 32 < n) put(mask, w, sw[wib][lane], comb);
    __syncwarp();
  }
}
template <typename T>
__global__ void bucketize_kernel(const T* __restrict__ x, const T* __restrict__ bounds, int nb, uint64_t n_cap,
                                 const uint32_t* n_dev, int8_t* __restrict__ out) {
  const uint64_t n = dev_n(n_cap, n_dev);
  for (uint64_t i = blockIdx.x * (uint64_t)blockDim.x + threadIdx.x; i < n; i += (uint64_t)gridDim.x * blockDim.x) {
    const T v = x[i];
    int c = 0;
    for (int j = 0; j < nb; ++j) c += bounds[j] <= v;
    out[i] = (int8_t)(c - 1);
  }
}
template <typename T>
__global__ void where_val_kernel(const uint32_t* __restrict__ mask, const T* __restrict__ a, T c, uint64_t n_cap,
                                 const uint32_t* n_dev, T* __restrict__ out) {
  const uint64_t n = dev_n(n_cap, n_dev);
  for (uint64_t i = blockIdx.x * (uint64_t)blockDim.x + threadIdx.x; i < n; i += (uint64_t)gridDim.x * blockDim.x)
    out[i] = ((mask[i >> 5] >> (i & 31)) & 1) ? a[i] : c;
}
template <typename T>
__global__ void affine64_kernel(const T* __restrict__ x, long long m, long long c, uint64_t n_cap, const uint32_t* n_dev,
                                int64_t* __restrict__ out) {
  const uint64_t n = dev_n(n_cap, n_dev);
  for (uint64_t i = blockIdx.x * (uint64_t)blockDim.x + threadIdx.x; i < n; i += (uint64_t)gridDim.x * blockDim.x)
    out[i] = (long long)x[i] * m + c;
}
__global__ void shl_or64_kernel(const int64_t* __restrict__ a, int sh, const int64_t* __restrict__ b, uint64_t n_cap,
                                const uint32_t* n_dev, uint64_t* __restrict__ out) {
  const uint64_t n = dev_n(n_cap, n_dev);
  for (uint64_t i = blockIdx.x * (uint64_t)blockDim.x + threadIdx.x; i < n; i += (uint64_t)gridDim.x * blockDim.x)
    out[i] = ((uint64_t)a[i] << sh) | (uint64_t)b[i];
}
__global__ void groupby_count_global_kernel(const int32_t* __restrict__ key, uint64_t n_cap, const uint32_t* n_dev,
                                            unsigned long long* res) {
  const uint64_t n = dev_n(n_cap, n_dev);
  for (uint64_t i = blockIdx.x * (uint64_t)blockDim.x + threadIdx.x; i < n; i += (uint64_t)gridDim.x * blockDim.x)
    atomicAdd(res + key[i], 1ull);
}
template <typename T>
__global__ void fill_kernel(T* out, T v, uint64_t n_cap, const uint32_t* n_dev) {
  const uint64_t n = dev_n(n_cap, n_dev);
  for (uint64_t i = blockIdx.x * (uint64_t)blockDim.x + threadIdx.x; i < n; i += (uint64_t)gridDim.x * blockDim.x)
    out[i] = v;
}
__global__ void iota_kernel(uint32_t* out, uint64_t n_cap, const uint32_t* n_dev) {
  const uint64_t n = dev_n(n_cap, n_dev);
  for (uint64_t i = blockIdx.x * (uint64_t)blockDim.x + threadIdx.x; i < n; i += (uint64_t)gridDim.x * blockDim.x)
    out[i] = (uint32_t)i;
}
__global__ void min_count_kernel(uint32_t* dst, const uint32_t* n, uint32_t k) { *dst = min(*n, k); }
}  // namespace sj

// ------------------------------------------------------------------------------------------- host wrappers
struct OpsJ {
  int sms = 0;
  cudaStream_t s = 0;
  uint32_t* bsum = nullptr;      // NB block sums
  uint32_t* tmp_u32 = nullptr;   // scratch for lengths / flags (capacity tmp_cap)
  size_t tmp_cap = 0;
  void* cub_tmp = nullptr;
  size_t cub_bytes = 0;
  uint64_t* sk_alt = nullptr;    // radix sort double buffers (capacity sort_cap)
  uint32_t* sv_alt = nullptr;
  size_t sort_cap = 0;
  void init(int sms_, size_t tmp_capacity, size_t sort_capacity) {
    sms = sms_;
    cudaMalloc(&bsum, sj::NB * 4);
    tmp_cap = tmp_capacity;
    cudaMalloc(&tmp_u32, tmp_cap * 4 + 1024);
    sort_cap = sort_capacity;
    cudaMalloc(&sk_alt, sort_cap * 8 + 1024);
    cudaMalloc(&sv_alt, sort_cap * 4 + 1024);
    cub::DoubleBuffer<uint64_t> k(nullptr, nullptr);
    cub::DoubleBuffer<uint32_t> v(nullptr, nullptr);
    cub::DeviceRadixSort::SortPairsDescending(nullptr, cub_bytes, k, v, (int)sort_cap);
    cudaMalloc(&cub_tmp, cub_bytes + 1024);
  }
  unsigned grid(uint64_t n_cap) const {
    return (unsigned)std::max<uint64_t>(1, std::min<uint64_t>((n_cap + 255) / 256, (uint64_t)sms * 8));
  }
  void scan_excl_u32(const uint32_t* in, uint64_t n_cap, const uint32_t* n_dev, uint32_t* out, uint32_t* total) {
    sj::chunk_sum_kernel<<<sj::NB, sj::TB, 0, s>>>(in, n_cap, n_dev, bsum);
    sj::scan_bsum_kernel<<<1, sj::NB, 0, s>>>(bsum, total);
    sj::chunk_scan_kernel<<<sj::NB, sj::TB, 0, s>>>(in, n_cap, n_dev, bsum, out);
  }
  void select_ordered(const uint32_t* mask, uint64_t n_cap, const uint32_t* n_dev, uint32_t* out, uint32_t* count) {
    sj::sel_count_kernel<<<sj::NB, sj::TB, 0, s>>>(mask, n_cap, n_dev, bsum);
    sj::scan_bsum_kernel<<<1, sj::NB, 0, s>>>(bsum, count);
    sj::sel_write_kernel<<<sj::NB, sj::TB, 0, s>>>(mask, n_cap, n_dev, bsum, out);
  }
  template <typename K>
  void probe_bitmap(const K* key, uint64_t n_cap, const uint32_t* n_dev, const uint32_t* B, Comb comb, uint32_t* mask) {
    sj::probe_bitmap_kernel<K><<<grid((n_cap + 31) / 32), 256, 0, s>>>(key, n_cap, n_dev, B, comb, mask);
  }
  // two-level probe: summary of B (1 bit per 2^g keys, at most 32 KB, built here) in shared memory, then the probe
  template <typename K>
  void probe_bitmap2(const K* key, uint64_t n_cap, const uint32_t* n_dev, const uint32_t* B, uint64_t nbits, Comb comb,
                     uint32_t* mask, uint32_t* S2) {
    int g = 0;
    while ((nbits >> g) > (256ull << 10)) ++g;
    const uint64_t nsw = ((nbits >> g) + 32) / 32;
    sj::summarize_kernel<<<grid(nsw), 256, 0, s>>>(B, nbits, g, nsw, S2);
    sj::probe2_kernel<K><<<grid((n_cap + 31) / 32), 256, nsw * 4, s>>>(key, n_cap, n_dev, B, S2, g, (int)nsw, comb, mask);
  }
  void in_set8(const uint8_t* x, uint64_t n_cap, const uint32_t* n_dev, const uint32_t* table, Comb comb, uint32_t* mask) {
    sj::in_set8_kernel<<<grid((n_cap + 31) / 32), 256, 0, s>>>(x, n_cap, n_dev, table, comb, mask);
  }
  void prefix_mask(const uint8_t* chars, int width, uint64_t n, const uint8_t* pre, int plen, Comb comb, uint32_t* mask) {
    sj::prefix_mask_kernel<<<sms * 8, 256, 0, s>>>(chars, width, n, pre, plen, comb, mask);
  }
  template <typename K>
  void seg_find(const int32_t* off, const int32_t* seg, const K* val, const K* target, uint64_t n_cap, const uint32_t* n_dev,
                int32_t* out) {
    sj::seg_find_kernel<K><<<grid(n_cap), 256, 0, s>>>(off, seg, val, target, n_cap, n_dev, out);
  }
  void find_sorted(const uint32_t* a, const uint32_t* na, const int32_t* key, uint64_t n_cap, const uint32_t* n_dev,
                   uint32_t* out) {
    sj::find_sorted_kernel<<<grid(n_cap), 256, 0, s>>>(a, na, key, n_cap, n_dev, out);
  }
  void set_bits(const int32_t* key, uint64_t n_cap, const uint32_t* n_dev, uint32_t* B) {
    sj::set_bits_kernel<<<grid(n_cap), 256, 0, s>>>(key, n_cap, n_dev, B);
  }
  void segment_any(const int32_t* off, const uint32_t* ids, uint64_t n_cap, const uint32_t* n_dev, const uint32_t* bm,
                   uint32_t* mask) {
    sj::segment_any_kernel<<<sms * 8, 256, 0, s>>>(off, ids, n_cap, n_dev, bm, mask);
  }
  void probe_window8(const uint8_t* lb, const int32_t* base, int blk_log2, uint64_t n, const uint32_t* B, Comb comb,
                     uint32_t* mask) {
    sj::probe_window8_kernel<<<sms * 8, 256, 0, s>>>(lb, base, blk_log2, n, B, comb, mask);
  }
  void cut_windows(const uint32_t* B, uint64_t nbits, const int32_t* base, uint64_t ncmd, uint32_t* out) {
    sj::cut_windows_kernel<<<grid(ncmd * 8), 256, 0, s>>>(B, nbits, base, ncmd, out);
  }
  // rows / seg need capacity for the expanded count; tmp_u32 holds lengths then positions
  void expand_ranges(const int32_t* off, const uint32_t* ids, uint64_t n_cap, const uint32_t* n_dev, uint32_t* rows,
                     uint32_t* seg, uint32_t* count, uint32_t* pos) {
    sj::range_len_kernel<<<grid(n_cap), 256, 0, s>>>(off, ids, n_cap, n_dev, tmp_u32);
    scan_excl_u32(tmp_u32, n_cap, n_dev, pos, count);
    sj::range_fill_kernel<<<sms * 8, 256, 0, s>>>(off, ids, n_cap, n_dev, pos, rows, seg);
  }
  template <typename K>
  void run_ids(const K* key, uint64_t n_cap, const uint32_t* n_dev, uint32_t* run, K* uniq, uint32_t* nruns) {
    sj::run_flag_kernel<K><<<grid(n_cap), 256, 0, s>>>(key, n_cap, n_dev, tmp_u32);
    scan_excl_u32(tmp_u32, n_cap, n_dev, run, nruns);
    sj::run_fin_kernel<K><<<grid(n_cap), 256, 0, s>>>(key, n_cap, n_dev, tmp_u32, run, uniq);
  }
  template <typename V, typename A>
  void seg_reduce(const uint32_t* run, const V* val, uint64_t n_cap, const uint32_t* n_dev, RedOp op, A* out) {
    sj::seg_reduce_kernel<V, A><<<grid(n_cap), 256, 0, s>>>(run, val, n_cap, n_dev, op, out);
  }
  template <typename A, typename B>
  void cmp2_op(const A* a, const B* b, uint64_t n_cap, const uint32_t* n_dev, CmpOp op, Comb comb, uint32_t* mask) {
    sj::cmp2_op_kernel<A, B><<<(unsigned)std::max<uint64_t>(1, std::min<uint64_t>(((n_cap + 1023) / 1024 + 7) / 8, (uint64_t)sms * 8)), 256, 0, s>>>(a, b, n_cap, n_dev, op, comb, mask);
  }
  template <typename T>
  void bucketize(const T* x, const T* bounds, int nb, uint64_t n_cap, const uint32_t* n_dev, int8_t* out) {
    sj::bucketize_kernel<T><<<grid(n_cap), 256, 0, s>>>(x, bounds, nb, n_cap, n_dev, out);
  }
  template <typename T>
  void where_val(const uint32_t* mask, const T* a, T c, uint64_t n_cap, const uint32_t* n_dev, T* out) {
    sj::where_val_kernel<T><<<grid(n_cap), 256, 0, s>>>(mask, a, c, n_cap, n_dev, out);
  }
  template <typename T>
  void affine64(const T* x, long long m, long long c, uint64_t n_cap, const uint32_t* n_dev, int64_t* out) {
    sj::affine64_kernel<T><<<grid(n_cap), 256, 0, s>>>(x, m, c, n_cap, n_dev, out);
  }
  void shl_or64(const int64_t* a, int sh, const int64_t* b, uint64_t n_cap, const uint32_t* n_dev, uint64_t* out) {
    sj::shl_or64_kernel<<<grid(n_cap), 256, 0, s>>>(a, sh, b, n_cap, n_dev, out);
  }
  void groupby_count_global(const int32_t* key, uint64_t n_cap, const uint32_t* n_dev, int64_t* res, uint32_t G) {
    cudaMemsetAsync(res, 0, (size_t)G * 8, s);
    sj::groupby_count_global_kernel<<<grid(n_cap), 256, 0, s>>>(key, n_cap, n_dev,
                                                                 reinterpret_cast<unsigned long long*>(res));
  }
  template <typename T>
  void fill(T* out, T v, uint64_t n_cap, const uint32_t* n_dev) {
    sj::fill_kernel<T><<<grid(n_cap), 256, 0, s>>>(out, v, n_cap, n_dev);
  }
  void iota(uint32_t* out, uint64_t n_cap, const uint32_t* n_dev) {
    sj::iota_kernel<<<grid(n_cap), 256, 0, s>>>(out, n_cap, n_dev);
  }
  // sorts (keys, vals) by key, descending; *ko / *vo point at the sorted arrays (one of the two buffers); returns the
  // number of items. Reads the count back to the host (pinned word h_pinned) and syncs the stream.
  uint32_t sort_pairs_desc(uint64_t* keys, uint32_t* vals, const uint32_t* n_dev, uint32_t* h_pinned, uint64_t** ko,
                           uint32_t** vo) {
    cudaMemcpyAsync(h_pinned, n_dev, 4, cudaMemcpyDeviceToHost, s);
    cudaStreamSynchronize(s);
    const uint32_t n = *h_pinned;
    if (n > sort_cap) { std::fprintf(stderr, "sort_pairs_desc: %u > cap %zu\n", n, sort_cap); std::exit(1); }
    cub::DoubleBuffer<uint64_t> k(keys, sk_alt);
    cub::DoubleBuffer<uint32_t> v(vals, sv_alt);
    size_t b = cub_bytes;
    cub::DeviceRadixSort::SortPairsDescending(cub_tmp, b, k, v, (int)n, 0, 64, s);
    *ko = k.Current();
    *vo = v.Current();
    return n;
  }
  // *dst = min(*n_dev, k): the count of a top-k prefix, on the device
  void min_count(uint32_t* dst, const uint32_t* n_dev, uint32_t k) { sj::min_count_kernel<<<1, 1, 0, s>>>(dst, n_dev, k); }
};
