// HILL-CLIMB: GPU cost of turning the PIM bitmap into a survivor table, measured with libcudf (the library Sirius
// runs on), on this RTX 5070.
//   survivor_gather <dir> <n_rows> <iters> <col>...     col = name:type, type in i32 | i64 | str
// <dir>/bitmap.bin : the PIM bitmap, 1 bit per lineitem row, LSB first (np.packbits(bitorder='little'))
// <dir>/<name>.bin : fixed-width values; for str: <name>.off (int32 offsets, n+1) and <name>.chr (chars)
// The bitmap is used as the validity mask of an all-true BOOL8 column (no expansion kernel; the all-true values
// column is an extra 1 B/row read, an overcharge), then cudf::apply_boolean_mask gathers the payload columns.
// Allocation: an RMM pool (4 GB initial), as Sirius uses. Timed: host wall clock around apply_boolean_mask + stream sync (includes allocation and launches), median of
// <iters> after 3 warmups. Prints: survivors, median ms, min ms.
// SG_MODE=gather: instead, ops.cuh select_mask turns the bitmap into row ids (unordered) and cudf::gather takes the
// rows of all columns by that index (libcudf's own string gather); timed from the first launch to stream sync.
#include <cudf/column/column.hpp>
#include <cudf/column/column_factories.hpp>
#include <cudf/stream_compaction.hpp>
#include <cudf/copying.hpp>
#include "ops.cuh"
#include <cudf/table/table.hpp>
#include <cudf/table/table_view.hpp>
#include <cudf/strings/strings_column_view.hpp>
#include <cudf/null_mask.hpp>
#include <rmm/device_buffer.hpp>
#include <rmm/mr/pool_memory_resource.hpp>
#include <rmm/mr/cuda_memory_resource.hpp>
#include <rmm/mr/per_device_resource.hpp>
#include <rmm/cuda_stream_view.hpp>
#include <cuda_runtime.h>
#include <algorithm>
#include <chrono>
#include <cstdio>
#include <fstream>
#include <memory>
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

static rmm::device_buffer to_dev(const std::vector<char>& h, size_t pad = 0) {
  rmm::device_buffer d(std::max(h.size(), pad), rmm::cuda_stream_default);
  if (pad > h.size()) cudaMemset(d.data(), 0, pad);
  cudaMemcpy(d.data(), h.data(), h.size(), cudaMemcpyHostToDevice);
  return d;
}

int main(int argc, char** argv) {
  std::string dir = argv[1];
  cudf::size_type n = std::stoi(argv[2]);
  int iters = std::stoi(argv[3]);
  // RMM pool allocator, as Sirius runs libcudf (no cudaMalloc per call)
  rmm::mr::cuda_memory_resource cuda_mr;
  rmm::mr::pool_memory_resource pool(cuda_mr, size_t(4) << 30);
  rmm::mr::set_current_device_resource(rmm::device_async_resource_ref{pool});
  std::vector<std::unique_ptr<cudf::column>> cols;
  for (int a = 4; a < argc; ++a) {
    std::string s = argv[a], name = s.substr(0, s.find(':')), ty = s.substr(s.find(':') + 1);
    if (ty == "str") {
      auto off = slurp(dir + "/" + name + ".off"), chr = slurp(dir + "/" + name + ".chr");
      auto offc = std::make_unique<cudf::column>(cudf::data_type{cudf::type_id::INT32}, n + 1, to_dev(off),
                                                 rmm::device_buffer{}, 0);
      cols.push_back(cudf::make_strings_column(n, std::move(offc), to_dev(chr), 0, rmm::device_buffer{}));
    } else {
      auto t = ty == "i32" ? cudf::type_id::INT32 : cudf::type_id::INT64;
      auto h = slurp(dir + "/" + name + ".bin");
      cols.push_back(std::make_unique<cudf::column>(cudf::data_type{t}, n, to_dev(h), rmm::device_buffer{}, 0));
    }
  }
  std::vector<cudf::column_view> views;
  for (auto& c : cols) views.push_back(c->view());
  cudf::table_view tv(views);
  // boolean mask: all-true BOOL8 values, validity = the PIM bitmap
  auto bm = slurp(dir + "/bitmap.bin");
  auto mask_buf = to_dev(bm, cudf::bitmask_allocation_size_bytes(n));
  std::vector<char> ones(n, 1);
  auto vals = to_dev(ones);
  cudf::size_type nulls = cudf::null_count(static_cast<cudf::bitmask_type const*>(mask_buf.data()), 0, n);
  cudf::column mcol(cudf::data_type{cudf::type_id::BOOL8}, n, std::move(vals), std::move(mask_buf), nulls);
  cudaDeviceSynchronize();
  std::vector<double> ms;
  cudf::size_type kept = 0;
  const char* mode = getenv("SG_MODE");
  bool gmode = mode && std::string(mode) == "gather";
  Ops o; cudaDeviceGetAttribute(&o.sms, cudaDevAttrMultiProcessorCount, 0);
  uint32_t *idx, *cnt; cudaMalloc(&idx, size_t(n) * 4); cudaMalloc(&cnt, 4);
  auto* bits = static_cast<const uint32_t*>(mcol.view().null_mask());
  for (int i = 0; i < iters + 3; ++i) {
    auto t0 = std::chrono::steady_clock::now();
    std::unique_ptr<cudf::table> out;
    if (gmode) {
      o.select_mask(bits, n, nullptr, idx, cnt);
      uint32_t k; cudaMemcpyAsync(&k, cnt, 4, cudaMemcpyDeviceToHost, o.s); cudaStreamSynchronize(o.s);
      cudf::column_view map(cudf::data_type{cudf::type_id::INT32}, (cudf::size_type)k, idx, nullptr, 0);
      out = cudf::gather(tv, map);
    } else {
      out = cudf::apply_boolean_mask(tv, mcol.view());
    }
    cudaDeviceSynchronize();
    auto t1 = std::chrono::steady_clock::now();
    kept = out->num_rows();
    if (i >= 3) ms.push_back(std::chrono::duration<double, std::milli>(t1 - t0).count());
  }
  std::sort(ms.begin(), ms.end());
  printf("survivors %d median_ms %.4f min_ms %.4f\n", kept, ms[ms.size() / 2], ms[0]);
  return 0;
}
