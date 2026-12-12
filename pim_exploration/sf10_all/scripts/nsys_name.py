"""Rewrite an nsys demangled kernel name into the ncu demangling style that the SF1 family rules
(kernel_fit/build_family_table.py family()) were written against. nsys keeps full namespaces
(cub::detail::, cuda::std::__4::, cudf::binops::compiled::ops::, (bool)1); ncu prints them shortened."""
import re

RW = [(r"\(bool\)1", "1"), (r"\(bool\)0", "0"), (r"cuda::std::__4::", "std::"), (r"__4::", ""),
      (r"\(anonymous namespace\)", "<unnamed>"), (r"cudf::binops::compiled::ops::", "binops::"),
      (r"cudf::binops::compiled::", "binops::"), (r"\bcub::detail::", ""), (r"\bcub::", ""), (r"(?<![A-Za-z_])detail::", ""),
      (r"thrust::cuda_cub::", "cuda_cub::")]


def ncu_style(n):
    for a, b in RW:
        n = re.sub(a, b, n)
    return n
