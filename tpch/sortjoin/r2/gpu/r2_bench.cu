// Round-2 GPU parts of the sorted-key join on the real RTX 5070 (tpch/sortjoin/r2). Reuses ../../gpu/sj_bench.cu
// unchanged (its main is renamed by the preprocessor; timing, operators, checks and the CSV format are the same:
// L2 scrubbed before every repetition, one warm-up dropped, median of the reps). Only generic operators from
// ../../../gpu/ops.cuh and ../../gpu/ops_join.cuh are used; no new kernel.
//
//   r2_bench <data_dir> <out_dir> <reps> parts...
// parts:
//   chain   GPU parts of the chained bank scans (orders scan in the bank instead of the GPU dimension filters):
//           cut     the lineitem windows from the orders-scan bitmap (the bitmap as the bank leaves it, L2 cold)
//           cutz    the same over the lineitem blocks of the zone only (zone skipping, tree layout), plus zeroing
//                   the orders bitmap outside the zone (the bank skips those steps and writes nothing there)
//           c3      Q3 (tree layout): customer filter (c_mktsegment) + the orders-scan windows from it (o_cbase)
//           windows are checked bit for bit against a host cut of the same bitmap
//   q5z q7z q8z  zone skipping (tree layout: orders sorted by customer, so a customer key range is one orders range
//           found from per-block min / max of o_cust, and its lineitem rows are one row range through o_off):
//           GPU-only plans and the PIM path's GPU parts restricted to the zone; results checked against DuckDB
//   q21b    Q21 remainder on two bank bitmaps from one scan (l1 candidates + late lines of status-F orders): the
//           NOT EXISTS test reads the late bit of each line of the candidate orders (probe_bitmap on row ids)
//           instead of gathering l_commitdate and l_receiptdate; result checked against DuckDB
#define main sj_bench_main
#include "../../gpu/sj_bench.cu"
#undef main

struct Zone {
  size_t oa = 0, ob = 0, r0 = 0, r1 = 0, c0 = 0, c1 = 0, R0 = 0, R1 = 0;
  bool on = false;
};
// zone of a customer key range from the zone map of o_cust (per 512-order block min / max); tree layout only
static Zone zone_of(Ctx& X, int32_t clo, int32_t chi) {
  Zone z;
  const size_t NO = X.NO, N = X.N;
  auto oc = X.d2h(X.col<int32_t>("o_cust", NO), NO);
  auto off = X.d2h(X.col<int32_t>("o_off", NO + 1), NO + 1);
  const size_t nb = (NO + 511) / 512;
  size_t b0 = nb, b1 = 0;
  for (size_t b = 0; b < nb; ++b) {   // the zone map (min, max per block) as the planner would read it
    int32_t mn = INT_MAX, mx = INT_MIN;
    for (size_t i = b * 512; i < std::min(NO, b * 512 + 512); ++i) mn = std::min(mn, oc[i]), mx = std::max(mx, oc[i]);
    if (mx >= clo && mn <= chi) b0 = std::min(b0, b), b1 = std::max(b1, b + 1);
  }
  bool sorted = std::is_sorted(oc.begin(), oc.end());
  if (!sorted || b0 >= b1) { z.oa = 0; z.ob = NO; z.r0 = 0; z.r1 = N; }
  else {
    z.on = true;
    z.oa = b0 * 512; z.ob = std::min(NO, b1 * 512);
    z.r0 = (size_t)off[z.oa] / 512 * 512;
    z.r1 = std::min(N, ((size_t)off[z.ob] + 511) / 512 * 512);
  }
  z.c0 = z.r0 / 512; z.c1 = (z.r1 + 511) / 512;
  z.R0 = z.r0 / 4096 * 4096; z.R1 = std::min(N, (z.r1 + 4095) / 4096 * 4096);
  LOG("  zone [%d, %d]: orders %zu..%zu (%.1f %%), lineitem rows %zu..%zu (%.1f %%), blocks %zu..%zu, bank steps' rows "
      "%zu..%zu%s\n", clo, chi, z.oa, z.ob, 100.0 * (z.ob - z.oa) / NO, z.r0, z.r1, 100.0 * (z.r1 - z.r0) / N, z.c0,
      z.c1, z.R0, z.R1, z.on ? "" : "  (o_cust not sorted: no zone)");
  return z;
}
// zero a bitmap outside [a, b) rows (a, b multiples of 32 or the end)
static int zero_outside(Ctx& X, const Mark& m, int i, uint32_t* B, size_t a, size_t b, size_t n) {
  const size_t wa = a / 32, wb = (b + 31) / 32, wn = (n + 31) / 32 + 64;
  m(i++); CK(cudaMemsetAsync(B, 0, wa * 4, X.s));
  m(i++); CK(cudaMemsetAsync(B + wb, 0, (wn - wb) * 4, X.s));
  return i;
}
// host cut of B into windows (reference for cut_windows)
static bool check_windows(Ctx& X, const uint32_t* dB, size_t nbits, const int32_t* dbase, size_t c0, size_t c1,
                          const uint32_t* dwin) {
  auto B = X.d2h(dB, (nbits + 31) / 32);
  auto base = X.d2h(dbase + c0, c1 - c0);
  auto w = X.d2h(dwin + c0 * 8, (c1 - c0) * 8);
  for (size_t c = 0; c < c1 - c0; ++c) {
    const long long b = base[c];
    for (int p = 0; p < 256; ++p) {
      long long k = (b & ~255LL) + p + (p < (b & 255) ? 256 : 0);
      const bool want = k < (long long)nbits && ((B[k >> 5] >> (k & 31)) & 1);
      const bool got = (w[c * 8 + p / 32] >> (p % 32)) & 1;
      if (want != got) return false;
    }
  }
  return true;
}

// device bitmap vs the bank's bitmap file over rows [r0, r1) (r0 multiple of 32)
static bool bank_match_range(Ctx& X, const std::string& q, const uint32_t* d, size_t r0, size_t r1) {
  const uint32_t* bank = X.load_bank(q, X.N);
  const size_t w0 = r0 / 32, w1 = (r1 + 31) / 32;
  auto a = X.d2h(d + w0, w1 - w0), b = X.d2h(bank + w0, w1 - w0);
  if (r1 % 32) { a.back() &= (1u << (r1 % 32)) - 1; b.back() &= (1u << (r1 % 32)) - 1; }
  return a == b;
}
// zone-restricted select: ids of set bits of B in rows [r0, r1), as absolute row ids (ixr scratch)
static int select_range(Ctx& X, const Mark& m, int i, const uint32_t* B, size_t r0, size_t r1, uint32_t* ixr,
                        uint32_t* ix, uint32_t* c) {
  m(i++); X.J.select_ordered(B + r0 / 32, r1 - r0, nullptr, ixr, c);
  m(i++); X.o.affine_const<int32_t, int32_t>((const int32_t*)ixr, 1, (int32_t)r0, c, X.N, (int32_t*)ix);
  return i;
}

// ================================================================= chain parts
static void r2_chain(Ctx& x, bool tree) {
  DECL;
  const size_t NO = X.NO, NC = X.NC;
  auto o_date = X.col<int16_t>("o_date", NO);
  auto o_cust = X.col<int32_t>("o_cust", NO);
  auto o_status = X.col<int8_t>("o_status", NO);
  auto l_base = X.col<int32_t>("li_base", X.LB);
  uint32_t *So = X.mask("o", NO), *So2 = X.mask("o2", NO), *Sc = X.mask("c", NC);
  uint32_t *win = X.buf<uint32_t>("win", X.LB * 8), *win2 = X.buf<uint32_t>("win2", X.LB * 8);
  auto mk = [&](const char* q, int16_t lo, int16_t hi, int32_t clo, int32_t chi, uint32_t* S) {
    o.cmp_mask<int16_t>(o_date, NO, nullptr, lo, hi, SET, S);
    if (clo <= chi) o.cmp_mask<int32_t>(o_cust, NO, nullptr, clo, chi, AND, S);
    CK(cudaStreamSynchronize(X.s));
    (void)q;
  };
  auto cut = [&](const char* Q, uint32_t* S, const std::string& note) {
    Timing t = X.chain([&](const Mark& m) { m(0); J.cut_windows(S, NO, l_base, X.LB, win); return 1; });
    const bool ok = check_windows(X, S, NO, l_base, 0, X.LB, win);
    report(X, Q, "chain_cut", t, ok, note);
  };
  auto cutz = [&](const char* Q, uint32_t* S, int32_t clo, int32_t chi, const std::string& note) {
    if (!tree) return;
    Zone z = zone_of(X, clo, chi);
    Timing t = X.chain([&](const Mark& m) {
      int i = zero_outside(X, m, 0, S, z.oa, z.ob, NO);
      m(i++); J.cut_windows(S, NO, l_base + z.c0, z.c1 - z.c0, win + z.c0 * 8);
      return i;
    });
    const bool ok = check_windows(X, S, NO, l_base, z.c0, z.c1, win);
    report(X, Q, "chain_cutz", t, ok, note + " blocks " + std::to_string(z.c1 - z.c0));
  };
  const int16_t big = 32767, small = -32768;
  // Q4 / Q10 / Q21: orders' own predicates
  mk("Q4", (int16_t)X.k("q4.lo"), (int16_t)X.k("q4.hi"), 1, 0, So);
  cut("Q4", So, "orders 1993-Q3");
  mk("Q10", (int16_t)X.k("q10.lo"), (int16_t)X.k("q10.hi"), 1, 0, So);
  cut("Q10", So, "orders 1993-Q4");
  {
    const int8_t st = (int8_t)X.k("q21.status");
    o.cmp_mask<int8_t>(o_status, NO, nullptr, st, st, SET, So);
    CK(cudaStreamSynchronize(X.s));
    cut("Q21", So, "orders status F");
  }
  // Q5 / Q8 / Q7s / Q7: customer key ranges (renumbered customer keys)
  mk("Q5", (int16_t)X.k("q5.lo"), (int16_t)X.k("q5.hi"), X.k("q5.cust", 0), X.k("q5.cust", 1), So);
  cut("Q5", So, "1994 orders of ASIA customers");
  cutz("Q5", So, X.k("q5.cust", 0), X.k("q5.cust", 1), "zone ASIA");
  mk("Q8", (int16_t)X.k("q8.lo"), (int16_t)X.k("q8.hi"), X.k("q8.cust", 0), X.k("q8.cust", 1), So);
  cut("Q8", So, "1995-96 orders of AMERICA customers");
  cutz("Q8", So, X.k("q8.cust", 0), X.k("q8.cust", 1), "zone AMERICA");
  mk("Q7s", small, big, X.k("q7.c_fr", 0), X.k("q7.c_de", 1), So);
  cut("Q7s", So, "orders of FRANCE or GERMANY customers");
  cutz("Q7s", So, X.k("q7.c_fr", 0), X.k("q7.c_de", 1), "zone FRANCE..GERMANY");
  {
    mk("Q7", small, big, X.k("q7.c_fr", 0), X.k("q7.c_fr", 1), So);
    mk("Q7", small, big, X.k("q7.c_de", 0), X.k("q7.c_de", 1), So2);
    Timing t = X.chain([&](const Mark& m) {
      m(0); J.cut_windows(So, NO, l_base, X.LB, win);
      m(1); J.cut_windows(So2, NO, l_base, X.LB, win2);
      return 2;
    });
    bool ok = check_windows(X, So, NO, l_base, 0, X.LB, win) && check_windows(X, So2, NO, l_base, 0, X.LB, win2);
    report(X, "Q7", "chain_cut", t, ok, "two window sets (FRANCE, GERMANY customers)");
    if (tree) {
      Zone z = zone_of(X, X.k("q7.c_fr", 0), X.k("q7.c_de", 1));
      t = X.chain([&](const Mark& m) {
        int i = zero_outside(X, m, 0, So, z.oa, z.ob, NO);
        i = zero_outside(X, m, i, So2, z.oa, z.ob, NO);
        m(i++); J.cut_windows(So, NO, l_base + z.c0, z.c1 - z.c0, win + z.c0 * 8);
        m(i++); J.cut_windows(So2, NO, l_base + z.c0, z.c1 - z.c0, win2 + z.c0 * 8);
        return i;
      });
      ok = check_windows(X, So, NO, l_base, z.c0, z.c1, win) && check_windows(X, So2, NO, l_base, z.c0, z.c1, win2);
      report(X, "Q7", "chain_cutz", t, ok, "two window sets, zone FRANCE..GERMANY blocks " + std::to_string(z.c1 - z.c0));
    }
  }
  // Q3: customer -> orders -> lineitem (tree layout: orders sorted by customer, windows over the customer rank)
  if (tree) {
    const int8_t seg = (int8_t)X.k("q3.seg");
    const int16_t date = (int16_t)X.k("q3.date");
    const size_t OB = X.k("o_blocks");
    auto c_seg = X.col<int8_t>("c_seg", NC);
    auto o_cbase = X.col<int32_t>("o_cbase", OB);
    uint32_t* wino = X.buf<uint32_t>("wino", OB * 8);
    Timing t = X.chain([&](const Mark& m) {
      m(0); o.cmp_mask<int8_t>(c_seg, NC, nullptr, seg, seg, SET, Sc);
      m(1); J.cut_windows(Sc, NC, o_cbase, OB, wino);
      return 2;
    });
    bool ok = check_windows(X, Sc, NC, o_cbase, 0, OB, wino);
    report(X, "Q3", "chain_c3", t, ok, "customer filter + orders-scan windows (" + std::to_string(OB) + ")");
    // the orders scan's bitmap: orders before the date of BUILDING customers (what the bank returns)
    o.cmp_mask<int16_t>(o_date, NO, nullptr, small, (int16_t)(date - 1), SET, So);
    J.probe_bitmap<int32_t>(o_cust, NO, nullptr, Sc, AND, So);
    CK(cudaStreamSynchronize(X.s));
    cut("Q3", So, "orders of BUILDING customers before the date");
  }
}

// ================================================================= Q5 with zone skipping
static void r2_q5z(Ctx& x) {
  DECL;
  const size_t NO = X.NO, NC = X.NC, NS = X.NS;
  const int16_t lo = (int16_t)X.k("q5.lo"), hi = (int16_t)X.k("q5.hi");
  const int32_t clo = (int32_t)X.k("q5.cust", 0), chi = (int32_t)X.k("q5.cust", 1);
  const int32_t slo = (int32_t)X.k("q5.supp", 0), shi = (int32_t)X.k("q5.supp", 1);
  auto o_date = X.col<int16_t>("o_date", NO);
  auto o_cust = X.col<int32_t>("o_cust", NO);
  auto o_off = X.col<int32_t>("o_off", NO + 1);
  auto c_nat = X.col<int8_t>("c_nation", NC);
  auto s_nat = X.col<int8_t>("s_nation", NS);
  auto l_rank = X.col<int32_t>("li_rank", N);
  auto l_base = X.col<int32_t>("li_base", X.LB);
  auto l_supp = X.col<int32_t>("li_supp", N);
  auto l_price = X.col<int32_t>("li_price", N);
  auto l_disc = X.col<int8_t>("li_disc", N);
  uint32_t *So = X.mask("o", NO), *m2 = X.mask("m2", N);
  uint32_t *ix = X.buf<uint32_t>("ix", N), *ix2 = X.buf<uint32_t>("ix2", N), *ix3 = X.buf<uint32_t>("ix3", N),
           *ixr = X.buf<uint32_t>("ixr", N);
  uint32_t *rows = X.buf<uint32_t>("rows", N), *pos = X.buf<uint32_t>("pos", N), *oid = X.buf<uint32_t>("oid", NO);
  uint32_t* win = X.buf<uint32_t>("win", X.LB * 8);
  int32_t *sk = X.buf<int32_t>("i32a", N), *rk = X.buf<int32_t>("i32b", N), *ck = X.buf<int32_t>("i32c", N),
          *p1 = X.buf<int32_t>("i32d", N), *omd = X.buf<int32_t>("i32e", N), *key = X.buf<int32_t>("i32f", N);
  int8_t *cn = X.buf<int8_t>("i8a", N), *sn = X.buf<int8_t>("i8b", N), *d1 = X.buf<int8_t>("i8c", N),
         *sn2 = X.buf<int8_t>("i8d", N);
  int64_t *rev = X.buf<int64_t>("i64a", N / 2), *grp = X.buf<int64_t>("i64b", 64);
  const Zone z = zone_of(X, clo, chi);
  const size_t nO = z.ob - z.oa;
  auto dimz = [&](const Mark& m, int i) {
    m(i++); o.cmp_mask<int16_t>(o_date + z.oa, nO, nullptr, lo, hi, SET, So + z.oa / 32);
    m(i++); o.cmp_mask<int32_t>(o_cust + z.oa, nO, nullptr, clo, chi, AND, So + z.oa / 32);
    return i;
  };
  auto rem = [&](const Mark& m, int i, const uint32_t* IX, uint32_t* c0) {   // = sj_bench run_q5 rem
    m(i++); o.gather<int32_t>(l_supp, IX, c0, sk);
    m(i++); o.gather<int32_t>(l_rank, IX, c0, rk);
    m(i++); o.gather<int32_t>(o_cust, (const uint32_t*)rk, c0, ck);
    m(i++); o.gather<int8_t>(c_nat, (const uint32_t*)ck, c0, cn);
    m(i++); o.gather<int8_t>(s_nat, (const uint32_t*)sk, c0, sn);
    m(i++); J.cmp2_op<int8_t, int8_t>(cn, sn, N, c0, EQ, SET, m2);
    m(i++); J.select_ordered(m2, N, c0, ix2, cnt + 1);
    m(i++); o.gather<uint32_t>(IX, ix2, cnt + 1, ix3);
    m(i++); o.gather<int8_t>(sn, ix2, cnt + 1, sn2);
    m(i++); o.gather<int32_t>(l_price, ix3, cnt + 1, p1);
    m(i++); o.gather<int8_t>(l_disc, ix3, cnt + 1, d1);
    m(i++); o.rsub_const<int8_t>(d1, 100, cnt + 1, omd);
    m(i++); o.mul_wide<int32_t, int32_t>(p1, omd, cnt + 1, rev);
    m(i++); o.affine_const<int8_t, int32_t>(sn2, 1, 0, cnt + 1, N, key);
    m(i++); o.groupby_sum_dense(key, rev, cnt + 1, grp, 25);
    return i;
  };
  auto result = [&]() {
    auto h = X.d2h(grp, 25);
    std::vector<std::pair<long long, long long>> r;
    for (int g = 0; g < 25; ++g)
      if (h[g]) r.push_back({h[g], g});
    std::sort(r.begin(), r.end(), [](auto& a, auto& b) { return a.first > b.first; });
    std::vector<long long> v;
    for (auto& p : r) v.insert(v.end(), {p.second, p.first});
    return v;
  };
  const auto want = X.ref(5);
  Timing t = X.chain([&](const Mark& m) {   // O with the zone
    int i = dimz(m, 0);
    m(i++); J.select_ordered(So + z.oa / 32, nO, nullptr, oid, cnt + 5);
    m(i++); J.expand_ranges(o_off + z.oa, oid, NO, cnt + 5, rows, nullptr, cnt + 6, pos);
    m(i++); o.gather<int32_t>(l_supp, rows, cnt + 6, p1);
    m(i++); o.cmp_mask<int32_t>(p1, N, cnt + 6, slo, shi, SET, m2);
    m(i++); J.select_ordered(m2, N, cnt + 6, ix2, cnt);
    m(i++); o.gather<uint32_t>(rows, ix2, cnt, ix);
    return rem(m, i, ix, cnt);
  });
  report(X, "Q5", "base_Oz", t, same(result(), want, "Q5 Oz"), "zone orders " + std::to_string(nO));
  t = X.chain([&](const Mark& m) { int i = zero_outside(X, m, 0, So, z.oa, z.ob, NO); return dimz(m, i); });
  report(X, "Q5", "pim_dimz", t, true, "zone + zero outside");
  t = X.chain([&](const Mark& m) { m(0); J.cut_windows(So, NO, l_base + z.c0, z.c1 - z.c0, win + z.c0 * 8); return 1; });
  report(X, "Q5", "pim_winz", t, check_windows(X, So, NO, l_base, z.c0, z.c1, win));
  uint32_t* bb = X.load_bank("5", N);
  t = X.chain([&](const Mark& m) {
    m(0); J.select_ordered(bb + z.R0 / 32, z.R1 - z.R0, nullptr, ixr, cnt);
    m(1); o.affine_const<int32_t, int32_t>((const int32_t*)ixr, 1, (int32_t)z.R0, cnt, N, (int32_t*)ix);
    return rem(m, 2, ix, cnt);
  });
  report(X, "Q5", "pim_remz", t, same(result(), want, "Q5 pim_remz"), "bank rows " + std::to_string(z.R1 - z.R0));
  {   // the PIM pipeline with the bank's bitmap built on the GPU over the zone (also a GPU-only plan: Wz)
    auto l_rank8 = X.col<uint8_t>("li_rank8", N);
    uint32_t* bm = X.mask("bm", N);
    const size_t nL = z.r1 - z.r0;
    int i_dim = 0, i_bank = 0;
    t = X.chain([&](const Mark& m) {
      i_dim = dimz(m, 0);
      int i = i_dim;
      m(i++); J.probe_window8(l_rank8 + z.r0, l_base + z.c0, 9, nL, So, SET, bm + z.r0 / 32);
      m(i++); o.cmp_mask<int32_t>(l_supp + z.r0, nL, nullptr, slo, shi, AND, bm + z.r0 / 32);
      i_bank = i;
      i = select_range(X, m, i, bm, z.r0, z.r1, ixr, ix, cnt);
      return rem(m, i, ix, cnt);
    });
    const bool okb = bank_match_range(X, "5", bm, z.r0, z.r1);
    report(X, "Q5", "gpubmz", t, same(result(), want, "Q5 gpubmz") && okb,
           std::string(okb ? "bitmap = bank bitmap" : "BITMAP DIFFERS") + " ops dim/bank " + std::to_string(i_dim) + "/" +
               std::to_string(i_bank));
  }
}

// ================================================================= Q8 with zone skipping
static void r2_q8z(Ctx& x) {
  DECL;
  const size_t NO = X.NO, NP = X.NP;
  const int16_t lo = (int16_t)X.k("q8.lo"), hi = (int16_t)X.k("q8.hi");
  const int32_t clo = X.k("q8.cust", 0), chi = X.k("q8.cust", 1), blo = X.k("q8.supp_br", 0), bhi = X.k("q8.supp_br", 1);
  const int8_t pt = (int8_t)X.k("q8.ptype");
  auto o_date = X.col<int16_t>("o_date", NO);
  auto o_cust = X.col<int32_t>("o_cust", NO);
  auto o_off = X.col<int32_t>("o_off", NO + 1);
  auto p_type = X.col<int8_t>("p_type", NP);
  auto ystart = X.col<int16_t>("year_start", 8);
  auto l_rank = X.col<int32_t>("li_rank", N);
  auto l_base = X.col<int32_t>("li_base", X.LB);
  auto l_part = X.col<int32_t>("li_part", N);
  auto l_supp = X.col<int32_t>("li_supp", N);
  auto l_price = X.col<int32_t>("li_price", N);
  auto l_disc = X.col<int8_t>("li_disc", N);
  uint32_t *So = X.mask("o", NO), *Sp = X.mask("p", NP), *m2 = X.mask("m2", N), *m3 = X.mask("m3", N),
           *S2 = X.buf<uint32_t>("sum2", 9000);
  uint32_t *ix = X.buf<uint32_t>("ix", N), *ix2 = X.buf<uint32_t>("ix2", N), *ix3 = X.buf<uint32_t>("ix3", N),
           *ix4 = X.buf<uint32_t>("ix4", N), *ixr = X.buf<uint32_t>("ixr", N);
  uint32_t *rows = X.buf<uint32_t>("rows", N), *pos = X.buf<uint32_t>("pos", N), *oid = X.buf<uint32_t>("oid", NO);
  uint32_t* win = X.buf<uint32_t>("win", X.LB * 8);
  int32_t *pk = X.buf<int32_t>("i32a", N), *rk = X.buf<int32_t>("i32b", N), *sk = X.buf<int32_t>("i32c", N),
          *p1 = X.buf<int32_t>("i32d", N), *omd = X.buf<int32_t>("i32e", N), *key = X.buf<int32_t>("i32f", N),
          *key2 = X.buf<int32_t>("i32g", N);
  int8_t *d1 = X.buf<int8_t>("i8a", N), *yr = X.buf<int8_t>("i8b", N);
  int16_t* od = X.buf<int16_t>("i16a", N);
  int64_t *rev = X.buf<int64_t>("i64a", N / 2), *rev2 = X.buf<int64_t>("i64c", N / 2), *gt = X.buf<int64_t>("i64b", 64),
          *gb = X.buf<int64_t>("i64d", 64);
  const Zone z = zone_of(X, clo, chi);
  const size_t nO = z.ob - z.oa;
  auto dimz = [&](const Mark& m, int i) {
    m(i++); o.cmp_mask<int16_t>(o_date + z.oa, nO, nullptr, lo, hi, SET, So + z.oa / 32);
    m(i++); o.cmp_mask<int32_t>(o_cust + z.oa, nO, nullptr, clo, chi, AND, So + z.oa / 32);
    m(i++); o.cmp_mask<int8_t>(p_type, NP, nullptr, pt, pt, SET, Sp);
    return i;
  };
  auto tail = [&](const Mark& m, int i, const uint32_t* IX, uint32_t* c1) {   // = sj_bench run_q8 tail
    m(i++); o.gather<int32_t>(l_rank, IX, c1, rk);
    m(i++); o.gather<int16_t>(o_date, (const uint32_t*)rk, c1, od);
    m(i++); J.bucketize<int16_t>(od, ystart, 8, N, c1, yr);
    m(i++); o.affine_const<int8_t, int32_t>(yr, 1, -3, c1, N, key);
    m(i++); o.gather<int32_t>(l_supp, IX, c1, sk);
    m(i++); o.gather<int32_t>(l_price, IX, c1, p1);
    m(i++); o.gather<int8_t>(l_disc, IX, c1, d1);
    m(i++); o.rsub_const<int8_t>(d1, 100, c1, omd);
    m(i++); o.mul_wide<int32_t, int32_t>(p1, omd, c1, rev);
    m(i++); o.groupby_sum_dense(key, rev, c1, gt, 2);
    m(i++); o.cmp_mask<int32_t>(sk, N, c1, blo, bhi, SET, m3);
    m(i++); J.select_ordered(m3, N, c1, ix4, cnt + 3);
    m(i++); o.gather<int64_t>(rev, ix4, cnt + 3, rev2);
    m(i++); o.gather<int32_t>(key, ix4, cnt + 3, key2);
    m(i++); o.groupby_sum_dense(key2, rev2, cnt + 3, gb, 2);
    return i;
  };
  auto rem = [&](const Mark& m, int i, const uint32_t* IX, uint32_t* c0) {
    m(i++); o.gather<int32_t>(l_part, IX, c0, pk);
    m(i++); J.probe_bitmap2<int32_t>(pk, N, c0, Sp, NP, SET, m2, S2);
    m(i++); J.select_ordered(m2, N, c0, ix2, cnt + 1);
    m(i++); o.gather<uint32_t>(IX, ix2, cnt + 1, ix3);
    return tail(m, i, ix3, cnt + 1);
  };
  auto result = [&]() {
    auto a = X.d2h(gt, 2), b = X.d2h(gb, 2);
    std::vector<long long> v;
    for (int y = 0; y < 2; ++y)
      if (a[y]) v.insert(v.end(), {1995 + y, b[y], a[y]});
    return v;
  };
  const auto want = X.ref(8);
  Timing t = X.chain([&](const Mark& m) {
    int i = dimz(m, 0);
    m(i++); J.select_ordered(So + z.oa / 32, nO, nullptr, oid, cnt + 5);
    m(i++); J.expand_ranges(o_off + z.oa, oid, NO, cnt + 5, rows, nullptr, cnt, pos);
    return rem(m, i, rows, cnt);
  });
  report(X, "Q8", "base_Oz", t, same(result(), want, "Q8 Oz"), "zone orders " + std::to_string(nO));
  t = X.chain([&](const Mark& m) { int i = zero_outside(X, m, 0, So, z.oa, z.ob, NO); return dimz(m, i); });
  report(X, "Q8", "pim_dimz", t, true, "zone + zero outside, incl. part bitmap");
  t = X.chain([&](const Mark& m) { m(0); J.cut_windows(So, NO, l_base + z.c0, z.c1 - z.c0, win + z.c0 * 8); return 1; });
  report(X, "Q8", "pim_winz", t, check_windows(X, So, NO, l_base, z.c0, z.c1, win));
  uint32_t* bb = X.load_bank("8", N);
  t = X.chain([&](const Mark& m) {
    m(0); J.select_ordered(bb + z.R0 / 32, z.R1 - z.R0, nullptr, ixr, cnt);
    m(1); o.affine_const<int32_t, int32_t>((const int32_t*)ixr, 1, (int32_t)z.R0, cnt, N, (int32_t*)ix);
    return rem(m, 2, ix, cnt);
  });
  report(X, "Q8", "pim_remz", t, same(result(), want, "Q8 pim_remz"), "bank rows " + std::to_string(z.R1 - z.R0));
  {   // GPU-built bank bitmap over the zone
    auto l_rank8 = X.col<uint8_t>("li_rank8", N);
    uint32_t* bm = X.mask("bm", N);
    const size_t nL = z.r1 - z.r0;
    int i_dim = 0, i_bank = 0;
    t = X.chain([&](const Mark& m) {
      i_dim = dimz(m, 0);
      int i = i_dim;
      m(i++); J.probe_window8(l_rank8 + z.r0, l_base + z.c0, 9, nL, So, SET, bm + z.r0 / 32);
      i_bank = i;
      i = select_range(X, m, i, bm, z.r0, z.r1, ixr, ix, cnt);
      return rem(m, i, ix, cnt);
    });
    const bool okb = bank_match_range(X, "8", bm, z.r0, z.r1);
    report(X, "Q8", "gpubmz", t, same(result(), want, "Q8 gpubmz") && okb,
           std::string(okb ? "bitmap = bank bitmap" : "BITMAP DIFFERS") + " ops dim/bank " + std::to_string(i_dim) + "/" +
               std::to_string(i_bank));
  }
  // part bitmap only (the chained path keeps it on the GPU; the orders filters move to the bank)
  t = X.chain([&](const Mark& m) { m(0); o.cmp_mask<int8_t>(p_type, NP, nullptr, pt, pt, SET, Sp); return 1; });
  report(X, "Q8", "chain_part", t, true, "part bitmap (stays on the GPU in the chained path)");
}

// ================================================================= Q7 (Ws baseline, 7s / 7 PIM) with zone skipping
static void r2_q7z(Ctx& x) {
  DECL;
  const size_t NO = X.NO, NC = X.NC, NS = X.NS;
  const int16_t lo = (int16_t)X.k("q7.lo"), hi = (int16_t)X.k("q7.hi");
  const int32_t cf0 = X.k("q7.c_fr", 0), cf1 = X.k("q7.c_fr", 1), cd0 = X.k("q7.c_de", 0), cd1 = X.k("q7.c_de", 1);
  const int32_t sf0 = X.k("q7.s_fr", 0), sd1 = X.k("q7.s_de", 1);
  auto o_cust = X.col<int32_t>("o_cust", NO);
  auto c_nat = X.col<int8_t>("c_nation", NC);
  auto s_nat = X.col<int8_t>("s_nation", NS);
  auto ystart = X.col<int16_t>("year_start", 8);
  auto l_rank = X.col<int32_t>("li_rank", N);
  auto l_rank8 = X.col<uint8_t>("li_rank8", N);
  auto l_base = X.col<int32_t>("li_base", X.LB);
  auto l_supp = X.col<int32_t>("li_supp", N);
  auto l_ship = X.col<int16_t>("li_ship", N);
  auto l_price = X.col<int32_t>("li_price", N);
  auto l_disc = X.col<int8_t>("li_disc", N);
  uint32_t *Sfr = X.mask("o", NO), *Sde = X.mask("o2", NO), *Sfg = X.mask("o3", NO), *bm = X.mask("bm", N),
           *m2 = X.mask("m2", N);
  uint32_t *ix = X.buf<uint32_t>("ix", N), *ix1 = X.buf<uint32_t>("ix1", N), *ix2 = X.buf<uint32_t>("ix2", N),
           *ix3 = X.buf<uint32_t>("ix3", N), *ixr = X.buf<uint32_t>("ixr", N);
  uint32_t *win = X.buf<uint32_t>("win", X.LB * 8), *win2 = X.buf<uint32_t>("win2", X.LB * 8);
  int32_t *sk = X.buf<int32_t>("i32a", N), *rk = X.buf<int32_t>("i32b", N), *ck = X.buf<int32_t>("i32c", N),
          *p1 = X.buf<int32_t>("i32d", N), *omd = X.buf<int32_t>("i32e", N), *k1 = X.buf<int32_t>("i32f", N),
          *k2 = X.buf<int32_t>("i32g", N);
  int8_t *cn = X.buf<int8_t>("i8a", N), *sn = X.buf<int8_t>("i8b", N), *d1 = X.buf<int8_t>("i8c", N),
         *yr = X.buf<int8_t>("i8d", N);
  int16_t* sh = X.buf<int16_t>("i16a", N);
  int64_t *rev = X.buf<int64_t>("i64a", N / 2), *grp = X.buf<int64_t>("i64b", 5000);
  const int G = 25 * 25 * 8;
  const Zone z = zone_of(X, cf0, cd1);
  const size_t nO = z.ob - z.oa, nL = z.r1 - z.r0;
  auto rem = [&](const Mark& m, int i, const uint32_t* IX, uint32_t* c0) {   // = sj_bench run_q7 rem
    m(i++); o.gather<int32_t>(l_supp, IX, c0, sk);
    m(i++); o.gather<int32_t>(l_rank, IX, c0, rk);
    m(i++); o.gather<int32_t>(o_cust, (const uint32_t*)rk, c0, ck);
    m(i++); o.gather<int8_t>(c_nat, (const uint32_t*)ck, c0, cn);
    m(i++); o.gather<int8_t>(s_nat, (const uint32_t*)sk, c0, sn);
    m(i++); o.gather<int16_t>(l_ship, IX, c0, sh);
    m(i++); J.bucketize<int16_t>(sh, ystart, 8, N, c0, yr);
    m(i++); o.gather<int32_t>(l_price, IX, c0, p1);
    m(i++); o.gather<int8_t>(l_disc, IX, c0, d1);
    m(i++); o.rsub_const<int8_t>(d1, 100, c0, omd);
    m(i++); o.mul_wide<int32_t, int32_t>(p1, omd, c0, rev);
    m(i++); o.key_pack<int8_t, int8_t>(sn, cn, 25, c0, k1);
    m(i++); o.key_pack<int32_t, int8_t>(k1, yr, 8, c0, k2);
    m(i++); o.groupby_sum_dense(k2, rev, c0, grp, G);
    return i;
  };
  auto rem2 = [&](const Mark& m, int i, const uint32_t* IX, uint32_t* c0) {   // = run_q7 rem2 (7s)
    m(i++); o.gather<int32_t>(l_supp, IX, c0, sk);
    m(i++); o.gather<int32_t>(l_rank, IX, c0, rk);
    m(i++); o.gather<int32_t>(o_cust, (const uint32_t*)rk, c0, ck);
    m(i++); o.gather<int8_t>(c_nat, (const uint32_t*)ck, c0, cn);
    m(i++); o.gather<int8_t>(s_nat, (const uint32_t*)sk, c0, sn);
    m(i++); J.cmp2_op<int8_t, int8_t>(sn, cn, N, c0, NE, SET, m2);
    m(i++); J.select_ordered(m2, N, c0, ix2, cnt + 6);
    m(i++); o.gather<uint32_t>(IX, ix2, cnt + 6, ix3);
    return rem(m, i, ix3, cnt + 6);
  };
  auto result = [&]() {
    auto h = X.d2h(grp, G);
    std::vector<long long> v;
    for (int g = 0; g < G; ++g)
      if (h[g]) v.insert(v.end(), {g / 8 / 25, (g / 8) % 25, 1992 + g % 8, h[g]});
    return v;
  };
  const auto want = X.ref(7);
  // Ws with the zone: one order set for both nations over the zone's orders, the lineitem filters over the zone's
  // rows only, then the exact pairs (as sj_bench base_Ws)
  Timing t = X.chain([&](const Mark& m) {
    int i = zero_outside(X, m, 0, Sfg, z.oa, z.ob, NO);
    m(i++); o.cmp_mask<int32_t>(o_cust + z.oa, nO, nullptr, cf0, cd1, SET, Sfg + z.oa / 32);
    m(i++); J.probe_window8(l_rank8 + z.r0, l_base + z.c0, 9, nL, Sfg, SET, bm + z.r0 / 32);
    m(i++); o.cmp_mask<int32_t>(l_supp + z.r0, nL, nullptr, sf0, sd1, AND, bm + z.r0 / 32);
    m(i++); o.cmp_mask<int16_t>(l_ship + z.r0, nL, nullptr, lo, hi, AND, bm + z.r0 / 32);
    m(i++); J.select_ordered(bm + z.r0 / 32, nL, nullptr, ixr, cnt + 5);
    m(i++); o.affine_const<int32_t, int32_t>((const int32_t*)ixr, 1, (int32_t)z.r0, cnt + 5, N, (int32_t*)ix1);
    m(i++); o.gather<int32_t>(l_supp, ix1, cnt + 5, sk);
    m(i++); o.gather<int32_t>(l_rank, ix1, cnt + 5, rk);
    m(i++); o.gather<int32_t>(o_cust, (const uint32_t*)rk, cnt + 5, ck);
    m(i++); o.gather<int8_t>(c_nat, (const uint32_t*)ck, cnt + 5, cn);
    m(i++); o.gather<int8_t>(s_nat, (const uint32_t*)sk, cnt + 5, sn);
    m(i++); J.cmp2_op<int8_t, int8_t>(sn, cn, N, cnt + 5, NE, SET, m2);
    m(i++); J.select_ordered(m2, N, cnt + 5, ix2, cnt + 6);
    m(i++); o.gather<uint32_t>(ix1, ix2, cnt + 6, ix3);
    return rem(m, i, ix3, cnt + 6);
  });
  report(X, "Q7", "base_Wsz", t, same(result(), want, "Q7 Wsz"), "zone rows " + std::to_string(nL));
  // PIM 7s (superset) with the zone
  t = X.chain([&](const Mark& m) {
    int i = zero_outside(X, m, 0, Sfg, z.oa, z.ob, NO);
    m(i++); o.cmp_mask<int32_t>(o_cust + z.oa, nO, nullptr, cf0, cd1, SET, Sfg + z.oa / 32);
    return i;
  });
  report(X, "Q7s", "pim_dimz", t, true, "zone + zero outside");
  t = X.chain([&](const Mark& m) { m(0); J.cut_windows(Sfg, NO, l_base + z.c0, z.c1 - z.c0, win + z.c0 * 8); return 1; });
  report(X, "Q7s", "pim_winz", t, check_windows(X, Sfg, NO, l_base, z.c0, z.c1, win));
  uint32_t* bb = X.load_bank("7s", N);
  t = X.chain([&](const Mark& m) {
    m(0); J.select_ordered(bb + z.R0 / 32, z.R1 - z.R0, nullptr, ixr, cnt);
    m(1); o.affine_const<int32_t, int32_t>((const int32_t*)ixr, 1, (int32_t)z.R0, cnt, N, (int32_t*)ix);
    return rem2(m, 2, ix, cnt);
  });
  report(X, "Q7s", "pim_remz", t, same(result(), want, "Q7s pim_remz"), "bank rows " + std::to_string(z.R1 - z.R0));
  // PIM 7 (exact pairs) with the zone
  t = X.chain([&](const Mark& m) {
    int i = zero_outside(X, m, 0, Sfr, z.oa, z.ob, NO);
    i = zero_outside(X, m, i, Sde, z.oa, z.ob, NO);
    m(i++); o.cmp_mask<int32_t>(o_cust + z.oa, nO, nullptr, cf0, cf1, SET, Sfr + z.oa / 32);
    m(i++); o.cmp_mask<int32_t>(o_cust + z.oa, nO, nullptr, cd0, cd1, SET, Sde + z.oa / 32);
    return i;
  });
  report(X, "Q7", "pim_dimz", t, true, "zone + zero outside");
  t = X.chain([&](const Mark& m) {
    m(0); J.cut_windows(Sfr, NO, l_base + z.c0, z.c1 - z.c0, win + z.c0 * 8);
    m(1); J.cut_windows(Sde, NO, l_base + z.c0, z.c1 - z.c0, win2 + z.c0 * 8);
    return 2;
  });
  report(X, "Q7", "pim_winz", t, check_windows(X, Sfr, NO, l_base, z.c0, z.c1, win) &&
                                     check_windows(X, Sde, NO, l_base, z.c0, z.c1, win2));
  bb = X.load_bank("7", N);
  t = X.chain([&](const Mark& m) {
    m(0); J.select_ordered(bb + z.R0 / 32, z.R1 - z.R0, nullptr, ixr, cnt);
    m(1); o.affine_const<int32_t, int32_t>((const int32_t*)ixr, 1, (int32_t)z.R0, cnt, N, (int32_t*)ix);
    return rem(m, 2, ix, cnt);
  });
  report(X, "Q7", "pim_remz", t, same(result(), want, "Q7 pim_remz"), "bank rows " + std::to_string(z.R1 - z.R0));
  const int32_t sf1 = X.k("q7.s_fr", 1), sd0 = X.k("q7.s_de", 0);
  int i_dim = 0, i_bank = 0;
  t = X.chain([&](const Mark& m) {   // 7s pipeline with the GPU-built bitmap over the zone
    int i = zero_outside(X, m, 0, Sfg, z.oa, z.ob, NO);
    m(i++); o.cmp_mask<int32_t>(o_cust + z.oa, nO, nullptr, cf0, cd1, SET, Sfg + z.oa / 32);
    i_dim = i;
    m(i++); J.probe_window8(l_rank8 + z.r0, l_base + z.c0, 9, nL, Sfg, SET, bm + z.r0 / 32);
    m(i++); o.cmp_mask<int32_t>(l_supp + z.r0, nL, nullptr, sf0, sd1, AND, bm + z.r0 / 32);
    m(i++); o.cmp_mask<int16_t>(l_ship + z.r0, nL, nullptr, lo, hi, AND, bm + z.r0 / 32);
    i_bank = i;
    i = select_range(X, m, i, bm, z.r0, z.r1, ixr, ix, cnt);
    return rem2(m, i, ix, cnt);
  });
  bool okb = bank_match_range(X, "7s", bm, z.r0, z.r1);
  report(X, "Q7s", "gpubmz", t, same(result(), want, "Q7s gpubmz") && okb,
         std::string(okb ? "bitmap = bank bitmap" : "BITMAP DIFFERS") + " ops dim/bank " + std::to_string(i_dim) + "/" +
             std::to_string(i_bank));
  t = X.chain([&](const Mark& m) {   // 7 (exact pairs) pipeline with the GPU-built bitmap over the zone
    int i = zero_outside(X, m, 0, Sfr, z.oa, z.ob, NO);
    i = zero_outside(X, m, i, Sde, z.oa, z.ob, NO);
    m(i++); o.cmp_mask<int32_t>(o_cust + z.oa, nO, nullptr, cf0, cf1, SET, Sfr + z.oa / 32);
    m(i++); o.cmp_mask<int32_t>(o_cust + z.oa, nO, nullptr, cd0, cd1, SET, Sde + z.oa / 32);
    i_dim = i;
    uint32_t* b0 = bm + z.r0 / 32;
    uint32_t* b2 = m2 + z.r0 / 32;
    m(i++); J.probe_window8(l_rank8 + z.r0, l_base + z.c0, 9, nL, Sfr, SET, b0);
    m(i++); o.cmp_mask<int32_t>(l_supp + z.r0, nL, nullptr, sd0, sd1, AND, b0);
    m(i++); J.probe_window8(l_rank8 + z.r0, l_base + z.c0, 9, nL, Sde, SET, b2);
    m(i++); o.cmp_mask<int32_t>(l_supp + z.r0, nL, nullptr, sf0, sf1, AND, b2);
    m(i++); o.mask_logic(b0, b2, nL, nullptr, OR, b0);
    m(i++); o.cmp_mask<int16_t>(l_ship + z.r0, nL, nullptr, lo, hi, AND, b0);
    i_bank = i;
    i = select_range(X, m, i, bm, z.r0, z.r1, ixr, ix, cnt);
    return rem(m, i, ix, cnt);
  });
  okb = bank_match_range(X, "7", bm, z.r0, z.r1);
  report(X, "Q7", "gpubmz", t, same(result(), want, "Q7 gpubmz") && okb,
         std::string(okb ? "bitmap = bank bitmap" : "BITMAP DIFFERS") + " ops dim/bank " + std::to_string(i_dim) + "/" +
             std::to_string(i_bank));
}

// ================================================================= Q21 remainder on two bank bitmaps
static void r2_q21b(Ctx& x) {
  DECL;
  const size_t NS = X.NS, NO = X.NO;
  auto o_off = X.col<int32_t>("o_off", NO + 1);
  auto s_key = X.col<int32_t>("s_key", NS);
  auto s_name = X.col<uint8_t>("s_name", NS * 25);
  auto l_rank = X.col<int32_t>("li_rank", N);
  auto l_supp = X.col<int32_t>("li_supp", N);
  auto l_commit = X.col<int16_t>("li_commit", N);
  auto l_rcpt = X.col<int16_t>("li_receipt", N);
  uint32_t *m2 = X.mask("m2", N), *lm = X.mask("m3", N), *ms = X.mask("s", NS);
  uint32_t *ix = X.buf<uint32_t>("ix", N), *ix2 = X.buf<uint32_t>("ix2", N);
  uint32_t *rows = X.buf<uint32_t>("rows", N), *pos = X.buf<uint32_t>("pos", N), *seg = X.buf<uint32_t>("seg", N);
  uint32_t *run = X.buf<uint32_t>("run", N), *sid = X.buf<uint32_t>("sid", NS);
  int32_t *rk = X.buf<int32_t>("i32a", N), *sk = X.buf<int32_t>("i32b", N), *uo = X.buf<int32_t>("i32c", N),
          *as = X.buf<int32_t>("i32d", N), *t1 = X.buf<int32_t>("i32e", N), *mn_a = X.buf<int32_t>("i32f", N),
          *mx_a = X.buf<int32_t>("i32g", N), *mn_l = X.buf<int32_t>("i32h", N), *mx_l = X.buf<int32_t>("i32i", N),
          *ga = X.buf<int32_t>("i32j", N), *gb = X.buf<int32_t>("i32k", N), *gc = X.buf<int32_t>("i32l", N),
          *gd = X.buf<int32_t>("i32m", N), *s2 = X.buf<int32_t>("i32n", N), *okey = X.buf<int32_t>("i32o", 128);
  int16_t *c1 = X.buf<int16_t>("i16a", N), *r1 = X.buf<int16_t>("i16b", N);
  int64_t *cg = X.buf<int64_t>("i64b", NS), *cv = X.buf<int64_t>("i64a", NS), *ts = X.buf<int64_t>("i64c", NS),
          *ocnt = X.buf<int64_t>("i64d", 128);
  uint64_t* skey = X.buf<uint64_t>("u64a", NS);
  uint8_t* nout = X.buf<uint8_t>("s_sname", 128 * 25);
  uint64_t* ko;
  uint32_t* vo;
  const uint32_t* late = X.load_bank("21late", N);
  // late(i, mask): the late flag of the expanded lines; 0 = gather both dates and compare (sj_bench), 1 = bank bitmap
  auto make_rem = [&](int use_late) {
    return [&, use_late](const Mark& m, int i, const uint32_t* IX, uint32_t* c0) {
      m(i++); o.gather<int32_t>(l_rank, IX, c0, rk);
      m(i++); o.gather<int32_t>(l_supp, IX, c0, sk);
      m(i++); J.run_ids<int32_t>(rk, N, c0, run, uo, cnt + 1);
      m(i++); J.expand_ranges(o_off, (const uint32_t*)uo, N, cnt + 1, rows, seg, cnt + 2, pos);
      m(i++); o.gather<int32_t>(l_supp, rows, cnt + 2, as);
      if (use_late) {
        m(i++); J.probe_bitmap<uint32_t>(rows, N, cnt + 2, late, SET, lm);   // late bit of each line (bank)
      } else {
        m(i++); o.gather<int16_t>(l_commit, rows, cnt + 2, c1);
        m(i++); o.gather<int16_t>(l_rcpt, rows, cnt + 2, r1);
        m(i++); J.cmp2_op<int16_t, int16_t>(c1, r1, N, cnt + 2, LT, SET, lm);
      }
      m(i++); J.fill<int32_t>(mn_a, INT_MAX, N, cnt + 1);
      m(i++); J.fill<int32_t>(mx_a, INT_MIN, N, cnt + 1);
      m(i++); J.fill<int32_t>(mn_l, INT_MAX, N, cnt + 1);
      m(i++); J.fill<int32_t>(mx_l, INT_MIN, N, cnt + 1);
      m(i++); J.seg_reduce<int32_t, int32_t>(seg, as, N, cnt + 2, RMIN, mn_a);
      m(i++); J.seg_reduce<int32_t, int32_t>(seg, as, N, cnt + 2, RMAX, mx_a);
      m(i++); J.where_val<int32_t>(lm, as, INT_MAX, N, cnt + 2, t1);
      m(i++); J.seg_reduce<int32_t, int32_t>(seg, t1, N, cnt + 2, RMIN, mn_l);
      m(i++); J.where_val<int32_t>(lm, as, INT_MIN, N, cnt + 2, t1);
      m(i++); J.seg_reduce<int32_t, int32_t>(seg, t1, N, cnt + 2, RMAX, mx_l);
      m(i++); o.gather<int32_t>(mn_a, run, c0, ga);
      m(i++); o.gather<int32_t>(mx_a, run, c0, gb);
      m(i++); o.gather<int32_t>(mn_l, run, c0, gc);
      m(i++); o.gather<int32_t>(mx_l, run, c0, gd);
      m(i++); J.cmp2_op<int32_t, int32_t>(ga, sk, N, c0, NE, SET, m2);
      m(i++); J.cmp2_op<int32_t, int32_t>(gb, sk, N, c0, NE, OR, m2);
      m(i++); J.cmp2_op<int32_t, int32_t>(gc, sk, N, c0, EQ, AND, m2);
      m(i++); J.cmp2_op<int32_t, int32_t>(gd, sk, N, c0, EQ, AND, m2);
      m(i++); J.select_ordered(m2, N, c0, ix2, cnt + 3);
      m(i++); o.gather<int32_t>(sk, ix2, cnt + 3, s2);
      m(i++); J.groupby_count_global(s2, N, cnt + 3, cg, (uint32_t)NS);
      m(i++); o.cmp_mask<int64_t>(cg, NS, nullptr, (int64_t)1, (int64_t)LLONG_MAX, SET, ms);
      m(i++); J.select_ordered(ms, NS, nullptr, sid, cnt + 4);
      m(i++); o.gather<int64_t>(cg, sid, cnt + 4, cv);
      m(i++); J.affine64<uint32_t>(sid, -1, (1 << 20) - 1, NS, cnt + 4, ts);
      m(i++); J.shl_or64(cv, 20, ts, NS, cnt + 4, skey);
      m(i++); J.sort_pairs_desc(skey, sid, cnt + 4, X.hp, &ko, &vo);
      m(i++); J.min_count(cnt + 5, cnt + 4, 100);
      m(i++); o.gather<int32_t>(s_key, vo, cnt + 5, okey);
      m(i++); o.gather<int64_t>(cg, vo, cnt + 5, ocnt);
      m(i++); o.gather_rows(s_name, 25, vo, cnt + 5, nout);
      return i;
    };
  };
  Res result = [&]() {
    const uint32_t n = X.get_cnt(5);
    auto a = X.d2h(okey, n);
    auto b = X.d2h(ocnt, n);
    std::vector<long long> v;
    for (uint32_t i = 0; i < n; ++i) v.insert(v.end(), {a[i], b[i]});
    return v;
  };
  const auto want = X.ref(21);
  uint32_t* bb = X.load_bank("21", N);
  for (int u = 0; u < 2; ++u) {
    auto rem = make_rem(u);
    Timing t = X.chain([&](const Mark& m) { m(0); J.select_ordered(bb, N, nullptr, ix, cnt); return rem(m, 1, ix, cnt); });
    report(X, "Q21", u ? "pim_rem_late" : "pim_rem", t, same(result(), want, u ? "Q21 pim_rem_late" : "Q21 pim_rem"),
           u ? "late flag from the second bank bitmap" : "late flag by gathering both dates (as sj_bench)");
  }
}

// ================================================================= generic rates for the offload gate (gate_r2.py)
// L    one small op (cmp_mask over 1,024 rows): launch + event overhead
// BW   cmp_mask over full columns: li_ship (int16, N), o_cust (int32, NO), li_rf (int8, N) -> bytes / (t - L)
// expansion of one quarter's orders to their rows (O plans): select_ordered, expand_ranges, gather int8 / int32 at
//      the expanded rows -> ms per output row
// cut_windows over all lineitem blocks -> ms per block
static void r2_calib(Ctx& x) {
  DECL;
  const size_t NO = X.NO;
  auto l_ship = X.col<int16_t>("li_ship", N);
  auto l_rf = X.col<int8_t>("li_rf", N);
  auto l_price = X.col<int32_t>("li_price", N);
  auto o_cust = X.col<int32_t>("o_cust", NO);
  auto o_date = X.col<int16_t>("o_date", NO);
  auto o_off = X.col<int32_t>("o_off", NO + 1);
  auto l_base = X.col<int32_t>("li_base", X.LB);
  uint32_t *bm = X.mask("bm", N), *So = X.mask("o", NO);
  uint32_t *oid = X.buf<uint32_t>("oid", NO), *rows = X.buf<uint32_t>("rows", N), *pos = X.buf<uint32_t>("pos", N);
  uint32_t* win = X.buf<uint32_t>("win", X.LB * 8);
  int8_t* r1 = X.buf<int8_t>("i8c", N);
  int32_t* p1 = X.buf<int32_t>("i32d", N);
  Timing t = X.chain([&](const Mark& m) { m(0); o.cmp_mask<int16_t>(l_ship, 1024, nullptr, 0, 100, SET, bm); return 1; });
  report(X, "CAL", "small_op", t, true, "cmp_mask over 1024 rows");
  t = X.chain([&](const Mark& m) { m(0); o.cmp_mask<int16_t>(l_ship, N, nullptr, 0, 100, SET, bm); return 1; });
  report(X, "CAL", "scan_i16_N", t, true, std::to_string(N * 2) + " bytes");
  t = X.chain([&](const Mark& m) { m(0); o.cmp_mask<int8_t>(l_rf, N, nullptr, 0, 0, SET, bm); return 1; });
  report(X, "CAL", "scan_i8_N", t, true, std::to_string(N) + " bytes");
  t = X.chain([&](const Mark& m) { m(0); o.cmp_mask<int32_t>(o_cust, NO, nullptr, 0, 100, SET, So); return 1; });
  report(X, "CAL", "scan_i32_NO", t, true, std::to_string(NO * 4) + " bytes");
  t = X.chain([&](const Mark& m) { m(0); J.cut_windows(So, NO, l_base, X.LB, win); return 1; });
  report(X, "CAL", "cut_all", t, true, std::to_string(X.LB) + " blocks");
  t = X.chain([&](const Mark& m) {
    m(0); o.cmp_mask<int16_t>(o_date, NO, nullptr, (int16_t)X.k("q4.lo"), (int16_t)X.k("q4.hi"), SET, So);
    m(1); J.select_ordered(So, NO, nullptr, oid, cnt + 5);
    m(2); J.expand_ranges(o_off, oid, NO, cnt + 5, rows, nullptr, cnt + 6, pos);
    m(3); o.gather<int8_t>(l_rf, rows, cnt + 6, r1);
    m(4); o.gather<int32_t>(l_price, rows, cnt + 6, p1);
    return 5;
  });
  report(X, "CAL", "expand", t, true, "orders " + std::to_string(X.get_cnt(5)) + " rows " + std::to_string(X.get_cnt(6)));
}

int main(int argc, char** argv) {
  if (argc < 5) { std::fprintf(stderr, "usage: r2_bench <data_dir> <out_dir> <reps> parts...\n"); return 1; }
  Ctx X;
  X.dir = argv[1];
  X.out = argv[2];
  X.reps = std::atoi(argv[3]);
  std::string tag;
  for (int a = 4; a < argc; ++a) tag += std::string(a > 4 ? "_" : "") + argv[a];
  g_log = std::fopen((X.out + "/r2_" + tag + ".log").c_str(), "w");
  X.csv = std::fopen((X.out + "/r2_chains_" + tag + ".csv").c_str(), "w");
  std::fprintf(X.csv, "query,variant,total_ms,result_ok,n_ops,op_ms,note\n");
  load_consts(X);
  X.N = X.k("N"); X.NO = X.k("NO"); X.NC = X.k("NC"); X.NS = X.k("NS"); X.NP = X.k("NP"); X.NPS = X.k("NPS");
  X.LB = X.k("li_blocks"); X.PB = X.k("ps_blocks");
  const bool tree = X.K.count("o_blocks") > 0;
  cudaDeviceProp prop;
  CK(cudaGetDeviceProperties(&prop, 0));
  X.o.sms = prop.multiProcessorCount;
  X.J.init(prop.multiProcessorCount, X.N, 4u << 20);
  CK(cudaMalloc(&X.scrub, X.scrub16 * 16));
  CK(cudaMalloc(&X.cnt, 256));
  CK(cudaMallocHost(&X.hp, 64));
  X.ev.resize(160);
  for (auto& e : X.ev) CK(cudaEventCreate(&e));
  LOG("device %s, %d SMs; data %s (%s layout), reps = %d (+1 warm-up), median, L2 scrubbed per rep\n", prop.name,
      X.o.sms, X.dir.c_str(), tree ? "tree" : "dbgen", X.reps);
  const float gap = measure_gap(X.s);
  LOG("hand-off gap %.4f ms\n", gap);
  std::fprintf(X.csv, "ALL,gap,%.4f,1,0,,one hand-off (measure_gap)\n", gap);
  bool all = true;
  for (int a = 4; a < argc; ++a) {
    const std::string p = argv[a];
    if (p == "chain") r2_chain(X, tree);
    else if (p == "q5z") r2_q5z(X);
    else if (p == "q7z") r2_q7z(X);
    else if (p == "q8z") r2_q8z(X);
    else if (p == "q21b") r2_q21b(X);
    else if (p == "calib") r2_calib(X);
    else { std::fprintf(stderr, "unknown %s\n", p.c_str()); return 1; }
  }
  std::fclose(X.csv);
  // every reported row carries result_ok; scan the file
  FILE* f = std::fopen((X.out + "/r2_chains_" + tag + ".csv").c_str(), "r");
  char line[8192];
  std::fgets(line, sizeof line, f);
  while (std::fgets(line, sizeof line, f)) {
    char* c = line;
    for (int k = 0; k < 3; ++k) c = std::strchr(c, ',') + 1;
    all &= *c == '1';
  }
  std::fclose(f);
  LOG("%s\n", all ? "ALL CHECKS OK (results = DuckDB, windows = host cut)" : "SOME CHECK FAILED");
  return all ? 0 : 2;
}
