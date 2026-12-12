# Consolidated SF10 Summary: General Dictionary-Encoded Filtering on TPC-H & SSB

## 1. Hardware Invariance Sign-Off

- **`git diff rtl/src/`:** **EMPTY (0 gates added)** — unchanged per-bank PU (`Filter+join+setsel`: 20.2 K GE in SAED14, 38.8 K GE in Nangate45).

- **Shared compiler:** `common/pim_compiler.py` (tested by `common/test_pim_compiler.py`, 4/4 synthetic Verilator RTL cases including exclusive-`V` hoisting, shared-`V` with `PCC`, shared-`V` with join windows + disjoint GB word allocator, and 2-OR-group `M1`/`PMC`: **0 errors**).


## 2. Storage & Update-Cost Report (SF10, Single Forward-Sorted Dictionary per String)

| Workload / Column | Cardinality `D` | Code width | Raw Arrow bytes `[data]` | Code bytes `[data]` | Dict vocab bytes `[data]` | Net ratio (code / raw) |
|---|---:|---:|---:|---:|---:|---:|
| TPC-H `part.p_brand` | 25 | 8 b | 24.00 MB | 2.00 MB | 0.00 MB | 0.083x |
| TPC-H `part.p_type` | 150 | 8 b | 49.20 MB | 2.00 MB | 0.00 MB | 0.041x |
| TPC-H `part.p_container` | 40 | 8 b | 23.15 MB | 2.00 MB | 0.00 MB | 0.086x |
| TPC-H `part.p_name` | 1,999,828 | 32 b | 73.50 MB | 8.00 MB | 73.49 MB | 0.109x |
| SSB `customer.c_city` | 250 | 8 b | 4.20 MB | 0.30 MB | 0.00 MB | 0.071x |
| SSB `customer.c_nation` | 25 | 8 b | 3.32 MB | 0.30 MB | 0.00 MB | 0.090x |
| SSB `customer.c_region` | 5 | 8 b | 3.24 MB | 0.30 MB | 0.00 MB | 0.093x |
| SSB `lineorder.lo_orderpriority` | 5 | 8 b | 743.87 MB | 59.99 MB | 0.00 MB | 0.081x |
| SSB `lineorder.lo_shipmode` | 7 | 8 b | 497.03 MB | 59.99 MB | 0.00 MB | 0.121x |
| SSB `part.p_brand1` | 1,000 | 16 b | 10.22 MB | 1.60 MB | 0.01 MB | 0.157x |
| SSB `part.p_category` | 25 | 8 b | 8.80 MB | 0.80 MB | 0.00 MB | 0.091x |
| SSB `part.p_mfgr` | 5 | 8 b | 8.00 MB | 0.80 MB | 0.00 MB | 0.100x |
| SSB `supplier.s_city` | 250 | 8 b | 0.28 MB | 0.02 MB | 0.00 MB | 0.071x |
| SSB `supplier.s_nation` | 25 | 8 b | 0.22 MB | 0.02 MB | 0.00 MB | 0.090x |
| SSB `supplier.s_region` | 5 | 8 b | 0.22 MB | 0.02 MB | 0.00 MB | 0.092x |

**Update & append limits (must be noted explicitly):**

- **Sorted high-cardinality dictionaries (`part.p_name`, `D = 1,999,828`):** Inserting a new string that sorts between existing codes invalidates code order and requires full column re-encoding (or an unsorted GPU-scanned delta). Low-cardinality dictionaries (`D ≤ 256`) only add new codes when new categories appear, though `PCMP` prefix ranges still depend on alphabetical order.

- **Hierarchical surrogate keys (Method A on SSB & TPC-H `supplier`/`customer`):** No columns are copied into fact tables (fact row width is unchanged), but moving an entity to a different parent (`city`/`nation`/`category`) requires rekeying its fact references.

- **Method B sorted FK + `sj.place()` span check:** On SF10 `lineitem` (max 157 orders / 512 rows) and `partsupp` (128 parts / 512 rows), padding is 0; any table with <2 rows per key incurs block padding via `sj.place()` to keep `hi - base < 256`.


## 3. Phase 1 Highlight: TPC-H SF10 `part` Dictionary Encoding (Q2 & Q20)

| Query | Operation | Part bank scan `[sim]` | Part PIM phase `[sim+est]` | Fair GPU `part` dim `[meas]` | Gate on `part` | Fair GPU base `[meas]` | Best PIM total | Gated Sp | Bank share |
|---|---|---:|---:|---:|---|---:|---:|---:|---:|
| Q2 | `p_size=15` (`PCMP`) + `p_type LIKE '%BRASS'` (const `PSEL`, excl-`V`, 0/step `PWGB`) | 0.0015 ms | 0.0141 ms | 0.0150 ms | **gpu** (overall: gpu) | 0.2481 ms | 0.2404 ms | 0.99x | 1.22x |
| Q20 | `p_name LIKE 'forest%'` (32-bit prefix `PCMP`, 0/step `PWGB`) | 0.0025 ms | 0.0150 ms | 0.0168 ms (was 0.129 raw) | **pim** | 0.8830 ms (was 1.0114) | 0.4045 ms (2-scan: 0.4063) | **2.18x** | 2.28x |

- **Takeaway:** Replacing raw 56-byte `p_name` with forward-sorted `int32` codes cut GPU `part` filtering from `0.129 ms` to `0.0168 ms`, dropping the fair Q20 GPU baseline from `1.0114 ms` to `0.8830 ms` while **increasing** Q20 PIM speedup from `1.94x` to `2.18x` (because PIM also sheds `0.112 ms` of GPU `p_name` scanning). The 2M-row `part` bank phase (`0.0141–0.0150 ms`) essentially ties the GPU (`0.0150–0.0168 ms`) due to the `0.0125 ms` fixed phase overhead. Unsorted-FK queries **Q8, Q17, Q19** remain untouched (`part` is not on `lineitem`'s sort key).


## 4. Cross-Workload Geomeans & Totals (SF10)

| Workload | Queries | Eligible in-bank | Gate-offloaded | Geomean gated Sp | Bank share (geomean) | DuckDB exact | RTL replay (0 err) |
|---|---:|---|---:|---:|---:|---|---|
| TPC-H SF10 (join/partsupp suite) | 11 | 10/11 (Q17 none; Q8/Q19 partial) | 8/11 (Q2, Q8, Q17 → GPU) | **1.30x** | 1.47x | 11/11 | Q2, Q3, Q4, Q7, Q10, Q20, Q21 |
| SSB SF10 (filter-then-agg, Method A) | 13 | 13/13 | 13/13 (12/13 win; Q34 0.90x) | **2.12x** | **3.33x** | 13/13 | Q11, Q21, Q33, Q42 |

**SSB External Fused-GPU Reference (Crystal SF10 on standard dbgen keys, `[meas]`):** total time across 13 queries = **26.79 ms** vs. our fair renumbered generic GPU chains **10.98 ms** and gated PIM **4.99 ms** (geomean Crystal / gated PIM = **5.74x**; note Crystal uses fused query kernels + hash joins on un-renumbered keys, whereas our primary comparison keeps both sides on generic operators and the same renumbered layout).
