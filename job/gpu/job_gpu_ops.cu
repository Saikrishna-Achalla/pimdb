// JOB + PIM: GPU charges that are not Sirius work, measured with libcudf (Sirius' library) on the RTX 5070.
//   job_gpu_ops like   <dir> <n> <iters> <pattern>...   cudf::strings::like over a dictionary (dir/x.off int32 n+1,
//                                                       dir/x.chr), one call per pattern, all timed together
//   job_gpu_ops gather <dir> <n_idx> <D> <iters>        cudf::gather of a BOOL8 column of D entries (the dictionary /
//                                                       parent result) by dir/idx.bin (int32, n_idx): code set -> row
//                                                       bitmap, or parent bitmap -> local-rank window bits
// RMM pool as Sirius. Timed: host wall clock from the first call to device sync, median of <iters> after 3 warm-ups.
#include <cudf/column/column.hpp>
#include <cudf/column/column_factories.hpp>
#include <cudf/copying.hpp>
#include <cudf/strings/contains.hpp>
#include <cudf/strings/strings_column_view.hpp>
#include <cudf/table/table_view.hpp>
#include <rmm/device_buffer.hpp>
#include <rmm/cuda_stream_view.hpp>
#include <rmm/mr/pool_memory_resource.hpp>
#include <rmm/mr/cuda_memory_resource.hpp>
#include <rmm/mr/per_device_resource.hpp>
#include <cuda_runtime.h>
#include <algorithm>
#include <chrono>
#include <cstdio>
#include <fstream>
#include <string>
#include <vector>
static std::vector<char> slurp(const std::string& p) {
  std::ifstream f(p, std::ios::binary | std::ios::ate);
  if (!f) { fprintf(stderr, "cannot open %s\n", p.c_str()); exit(1); }
  std::vector<char> b(f.tellg()); f.seekg(0); f.read(b.data(), b.size()); return b;
}
static rmm::device_buffer to_dev(const std::vector<char>& h) {
  rmm::device_buffer d(std::max<size_t>(h.size(), 1), rmm::cuda_stream_default);
  cudaMemcpy(d.data(), h.data(), h.size(), cudaMemcpyHostToDevice); return d;
}
int main(int argc, char** argv) {
  std::string mode = argv[1], dir = argv[2];
  rmm::mr::cuda_memory_resource cuda_mr;
  rmm::mr::pool_memory_resource pool(cuda_mr, size_t(2) << 30);
  rmm::mr::set_current_device_resource(rmm::device_async_resource_ref{pool});
  std::vector<double> ms; long long out = 0;
  if (mode == "like") {
    cudf::size_type n = std::stoi(argv[3]); int iters = std::stoi(argv[4]);
    auto off = slurp(dir + "/x.off"), chr = slurp(dir + "/x.chr");
    auto offc = std::make_unique<cudf::column>(cudf::data_type{cudf::type_id::INT32}, n + 1, to_dev(off), rmm::device_buffer{}, 0);
    auto s = cudf::make_strings_column(n, std::move(offc), to_dev(chr), 0, rmm::device_buffer{});
    cudf::strings_column_view sv(s->view());
    cudaDeviceSynchronize();
    for (int i = 0; i < iters + 3; ++i) {
      auto t0 = std::chrono::steady_clock::now();
      std::vector<std::unique_ptr<cudf::column>> r;
      for (int a = 5; a < argc; ++a) r.push_back(cudf::strings::like(sv, std::string_view(argv[a])));
      cudaDeviceSynchronize();
      auto t1 = std::chrono::steady_clock::now();
      if (i >= 3) ms.push_back(std::chrono::duration<double, std::milli>(t1 - t0).count());
      out = r.size();
    }
  } else {
    cudf::size_type n = std::stoi(argv[3]), D = std::stoi(argv[4]); int iters = std::stoi(argv[5]);
    auto idx = slurp(dir + "/idx.bin");
    cudf::column ic(cudf::data_type{cudf::type_id::INT32}, n, to_dev(idx), rmm::device_buffer{}, 0);
    std::vector<char> b(D, 1); cudf::column bc(cudf::data_type{cudf::type_id::BOOL8}, D, to_dev(b), rmm::device_buffer{}, 0);
    std::vector<cudf::column_view> v{bc.view()}; cudf::table_view tv(v);
    cudaDeviceSynchronize();
    for (int i = 0; i < iters + 3; ++i) {
      auto t0 = std::chrono::steady_clock::now();
      auto r = cudf::gather(tv, ic.view());
      cudaDeviceSynchronize();
      auto t1 = std::chrono::steady_clock::now();
      if (i >= 3) ms.push_back(std::chrono::duration<double, std::milli>(t1 - t0).count());
      out = r->num_rows();
    }
  }
  std::sort(ms.begin(), ms.end());
  printf("out %lld median_ms %.4f min_ms %.4f\n", out, ms[ms.size() / 2], ms[0]);
  return 0;
}
