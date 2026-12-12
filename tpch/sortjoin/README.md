# tpch/sortjoin: bank side of the sorted-key join (file formats for the GPU side)

Method, numbers and limits: `NOTES.md`. This file only says what the bank side writes and how to read it.

## Bank result bitmaps (for the GPU side)

Written by `run.py` to `tpch/cache/bin_sf10/`:

| File | Content |
|---|---|
| `sj_q<q>_li.bin` | lineitem bank result, **record order** (= parquet row order = `l_orderkey` order, row i = i-th lineitem row) |
| `sj_q<q>_ps.bin` | partsupp bank result (Q2, Q20), record order (= `ps_partkey` order) |
| `sj_q<q>_li_prd.bin`, `sj_q<q>_ps_prd.bin` | the same bits in the order the banks emit them (PRD words), see below |

- Record-order files: `np.packbits(M, bitorder="little")`, `ceil(n / 8)` bytes, bit `i % 8` of byte `i // 8` = row i.
  Read as little-endian `uint32`, bit j of word w = row 32 w + j (the same convention as `gpu/prep.py`'s
  `bank_q<q>.bin`). The last byte's unused bits are 0.
- Queries: `q` in 2, 3, 4, 4b, 5, 7, 7f, 7s, 8, 10, 19, 20, 21. n = 59,986,052 lineitem rows, 8,000,000 partsupp rows.
  - `4b`: lineitem `commit < receipt` only (EXISTS direction without the order window).
  - `7`: exact (FRANCE, GERMANY) pairs; `7s`: one-pass superset (both nations on both sides; the GPU drops the
    same-nation pairs); `7f` = `7` with another command order (same bits).
  - Q17 has no lineitem predicate of its own: no file (every row survives).
- Predicate set of each file = `ref` SQL in `queries.py`; every file is checked bit-exact against DuckDB.

### PRD word order (`*_prd.bin`)

One 32 B word per (step, bank): word index = `g * 16 + b`, g = record group (4,096 records, `g = i // 4096`,
channel `g % 24`), b = bank. Inside a word, bit k (`packbits` little) = bank-local record k. Record i of group g:
`r = i % 4096`, bank `b = (r // 32) % 16`, `k = (r // 512) * 32 + r % 32` (records dealt to the banks in runs of 32).
The last group is padded to 4,096 records; padded bits are don't-care (the window of a padded position may be 1).

## Layout data (`tpch/sortjoin/cache/`, written by `build_layout.py`)

| File | Arrays |
|---|---|
| `li.npz` | lineitem in record order: `orderkey`, `linenumber`, `orank` (order rank, int32), `olow` (uint8 = orank & 255), `suppkey` (**renumbered**), `partkey`, `qty`, `price` (cents), `disc` (x100), `tax`, `rf`, `ls`, `instruct`, `mode` (codes, sorted dictionaries in `results/layout_sf10.json`), `ship`, `commit`, `receipt` (int16 days since 1970-01-01) |
| `orders.npz` | orders in `o_orderkey` order (row = order rank): `orderkey`, `custkey` (renumbered), `clow`, `status`, `odate`, `prio`, `shipprio` |
| `supp.npz`, `cust.npz` | renumbering: `new_of_old[old key] = new key`; `old[new key] = old key`; `nation`, `region` per new key |
| `ps.npz` | partsupp in record order: `partkey`, `prank` (= partkey - 1), `plow`, `suppkey` (renumbered), `availqty`, `supplycost` |
| `tree.npz` | chain layout (orders sorted by renumbered customer): `orders_order`, `li_order`, `li_trank`, `o_custrank` |
| `win_q<q>_<S>.npy` | the windows the controller sends, uint8 [blocks, 32]: row j = window of 512-record block j, bit p (little) = S[base_j + ((p - base_j) mod 256)] |
| `base_lineitem.npy`, `base_partsupp.npy` | base rank per 512-record block (int64) |

Renumbering: new key = row number in order of (n_regionkey, n_nationkey, old key), 0-based; the nation / region
ranges are in `results/layout_sf10.json` (`supplier_ranges`, `customer_ranges`).

## Results

`results/sj_q<q>.json` per query (survivors, exactness, windows, simulated scan per command variant, chain scans,
denormalized reference), `results/summary.csv` (one row per query, chosen variants), `results/hillclimb.csv`.
