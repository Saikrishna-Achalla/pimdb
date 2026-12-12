// Phase 1 fair GPU benchmark for TPC-H Q20 using the forward-sorted int32 p_name dictionary code
// (8 MB vs 112 MB raw 56-byte strings). Reuses sj_bench.cu's exact timing harness (L2 scrubbed 256 MB,
// 1 warm-up dropped, median of 25 reps, DuckDB ref check).
#define main sj_bench_main
#include "sj_bench.cu"
#undef main

static void run_q20_dict(Ctx& x, int32_t name_lo, int32_t name_hi) {
  DECL;
  const size_t NP = X.NP, NPS = X.NPS, NS = X.NS;
  const int32_t slo = X.k("q20.supp", 0), shi = X.k("q20.supp", 1);
  const int16_t lo = (int16_t)X.k("q20.lo"), hi = (int16_t)X.k("q20.hi");
  auto p_name_code = X.col<int32_t>("p_name_code", NP);
  auto s_key = X.col<int32_t>("s_key", NS);
  auto s_name = X.col<uint8_t>("s_name", NS * 25);
  auto s_addr = X.col<uint8_t>("s_address", NS * 40);
  auto ps_part = X.col<int32_t>("ps_part", NPS);
  auto ps_rank8 = X.col<uint8_t>("ps_rank8", NPS);
  auto ps_base = X.col<int32_t>("ps_base", X.PB);
  auto ps_off = X.col<int32_t>("ps_off", NP + 1);
  auto ps_supp = X.col<int32_t>("ps_supp", NPS);
  auto ps_avail = X.col<int32_t>("ps_avail", NPS);
  auto l_part = X.col<int32_t>("li_part", N);
  auto l_supp = X.col<int32_t>("li_supp", N);
  auto l_ship = X.col<int16_t>("li_ship", N);
  auto l_qty = X.col<int8_t>("li_qty", N);
  uint32_t *Sp = X.mask("p", NP), *bm = X.mask("bm2", NPS), *m2 = X.mask("m2", N), *lm = X.mask("bm", N),
           *m3 = X.mask("m3", N), *Ss = X.mask("s", NS), *S2 = X.buf<uint32_t>("sum2", 9000);
  uint32_t *ix = X.buf<uint32_t>("ixp", NPS), *ixp2 = X.buf<uint32_t>("ix2p", NPS), *rows = X.buf<uint32_t>("rows", N),
           *pos = X.buf<uint32_t>("pos", N), *pid = X.buf<uint32_t>("oid", NP), *li = X.buf<uint32_t>("ix", N),
           *li1 = X.buf<uint32_t>("ix1", N), *li2 = X.buf<uint32_t>("ix2", N), *ci = X.buf<uint32_t>("ix3", N),
           *sid = X.buf<uint32_t>("sid", NS), *crow = X.buf<uint32_t>("ix4", NPS);
  uint32_t* win = X.buf<uint32_t>("win", X.PB * 8);
  int32_t *pk = X.buf<int32_t>("i32a", N), *sk = X.buf<int32_t>("i32b", N), *psr = X.buf<int32_t>("i32c", N),
          *av = X.buf<int32_t>("i32d", NPS), *sk2 = X.buf<int32_t>("i32e", NPS), *t32 = X.buf<int32_t>("i32f", N),
          *okey = X.buf<int32_t>("i32g", NS);
  int8_t* q1 = X.buf<int8_t>("i8a", N);
  int16_t* sh = X.buf<int16_t>("i16a", N);
  int64_t *q64 = X.buf<int64_t>("i64a", N / 2), *sq = X.buf<int64_t>("i64b", NPS), *cq = X.buf<int64_t>("i64c", NPS),
          *one = X.buf<int64_t>("i64d", N / 2), *av2 = X.buf<int64_t>("i64e", NPS);
  uint8_t *nout = X.buf<uint8_t>("o_sname", NS * 25), *aout = X.buf<uint8_t>("o_saddr", NS * 40);

  // Fair GPU dim filter using the same forward-sorted int32 dictionary code as the bank!
  Stage dim = [&](const Mark& m, int i) {
    m(i++); o.cmp_mask<int32_t>(p_name_code, NP, nullptr, name_lo, name_hi, SET, Sp);
    return i;
  };
  Stage bank = [&](const Mark& m, int i) {
    m(i++); J.probe_window8(ps_rank8, ps_base, 9, NPS, Sp, SET, bm);
    m(i++); o.cmp_mask<int32_t>(ps_supp, NPS, nullptr, slo, shi, AND, bm);
    return i;
  };
  Stage wins = [&](const Mark& m, int i) { m(i++); J.cut_windows(Sp, NP, ps_base, X.PB, win); return i; };
  auto li_plan = [&](const Mark& m, int i, int plan) {
    if (plan == 0) {
      m(i++); J.probe_bitmap2<int32_t>(l_part, N, nullptr, Sp, NP, SET, lm, S2);
      m(i++); o.cmp_mask<int16_t>(l_ship, N, nullptr, lo, hi, AND, lm);
      m(i++); o.cmp_mask<int32_t>(l_supp, N, nullptr, slo, shi, AND, lm);
      m(i++); J.select_ordered(lm, N, nullptr, li, cnt + 1);
    } else if (plan == 1) {
      m(i++); o.cmp_mask<int32_t>(l_supp, N, nullptr, slo, shi, SET, lm);
      m(i++); J.select_ordered(lm, N, nullptr, li1, cnt + 8);
      m(i++); o.gather<int16_t>(l_ship, li1, cnt + 8, sh);
      m(i++); o.gather<int32_t>(l_part, li1, cnt + 8, t32);
      m(i++); o.cmp_mask<int16_t>(sh, N, cnt + 8, lo, hi, SET, m2);
      m(i++); J.probe_bitmap2<int32_t>(t32, N, cnt + 8, Sp, NP, AND, m2, S2);
      m(i++); J.select_ordered(m2, N, cnt + 8, li2, cnt + 1);
      m(i++); o.gather<uint32_t>(li1, li2, cnt + 1, li);
    } else {
      m(i++); o.cmp_mask<int16_t>(l_ship, N, nullptr, lo, hi, SET, lm);
      m(i++); J.select_ordered(lm, N, nullptr, li1, cnt + 8);
      m(i++); o.gather<int32_t>(l_supp, li1, cnt + 8, t32);
      m(i++); o.cmp_mask<int32_t>(t32, N, cnt + 8, slo, shi, SET, m2);
      m(i++); J.select_ordered(m2, N, cnt + 8, li2, cnt + 9);
      m(i++); o.gather<uint32_t>(li1, li2, cnt + 9, ci);
      m(i++); o.gather<int32_t>(l_part, ci, cnt + 9, t32);
      m(i++); J.probe_bitmap2<int32_t>(t32, N, cnt + 9, Sp, NP, SET, m3, S2);
      m(i++); J.select_ordered(m3, N, cnt + 9, li2, cnt + 1);
      m(i++); o.gather<uint32_t>(ci, li2, cnt + 1, li);
    }
    return i;
  };
  auto tail = [&](const Mark& m, int i, const uint32_t* IX, uint32_t* c0) {
    m(i++); o.gather<int32_t>(l_part, li, cnt + 1, pk);
    m(i++); o.gather<int32_t>(l_supp, li, cnt + 1, sk);
    m(i++); o.gather<int8_t>(l_qty, li, cnt + 1, q1);
    m(i++); J.seg_find<int32_t>(ps_off, pk, ps_supp, sk, N, cnt + 1, psr);
    m(i++); J.find_sorted(IX, c0, psr, N, cnt + 1, ci);
    m(i++); J.affine64<int8_t>(q1, 1, 0, N, cnt + 1, q64);
    m(i++); J.fill<int64_t>(one, 1, N, cnt + 1);
    m(i++); J.fill<int64_t>(sq, 0, NPS, c0);
    m(i++); J.fill<int64_t>(cq, 0, NPS, c0);
    m(i++); J.seg_reduce<int64_t, int64_t>(ci, q64, N, cnt + 1, RSUM, sq);
    m(i++); J.seg_reduce<int64_t, int64_t>(ci, one, N, cnt + 1, RSUM, cq);
    m(i++); o.gather<int32_t>(ps_avail, IX, c0, av);
    m(i++); J.affine64<int32_t>(av, 2, 0, NPS, c0, av2);
    m(i++); J.cmp2_op<int64_t, int64_t>(av2, sq, NPS, c0, GT, SET, m3);
    m(i++); o.cmp_mask<int64_t>(cq, NPS, c0, (int64_t)1, (int64_t)LLONG_MAX, AND, m3);
    m(i++); J.select_ordered(m3, NPS, c0, ixp2, cnt + 2);
    m(i++); o.gather<uint32_t>(IX, ixp2, cnt + 2, crow);
    m(i++); o.gather<int32_t>(ps_supp, crow, cnt + 2, sk2);
    m(i++); J.fill<uint32_t>(Ss, 0u, (NS + 31) / 32, nullptr);
    m(i++); J.set_bits(sk2, NPS, cnt + 2, Ss);
    m(i++); J.select_ordered(Ss, NS, nullptr, sid, cnt + 3);
    m(i++); o.gather<int32_t>(s_key, sid, cnt + 3, okey);
    m(i++); o.gather_rows(s_name, 25, sid, cnt + 3, nout);
    m(i++); o.gather_rows(s_addr, 40, sid, cnt + 3, aout);
    return i;
  };
  int LP = 0;
  Rem rem = [&](const Mark& m, int i, const uint32_t* IX, uint32_t* c0) { return tail(m, li_plan(m, i, LP), IX, c0); };
  Res result = [&]() {
    const uint32_t n = X.get_cnt(3);
    auto a = X.d2h(okey, n);
    return std::vector<long long>(a.begin(), a.end());
  };
  const auto want = X.ref(20);
  Summary S;
  S.q = "Q20D";
  float bestL = 1e9;
  const char* LN[3] = {"W_partfirst", "W_suppfirst", "W_shipfirst"};
  for (int L = 0; L < 3; ++L) {
    base_plan(X, S, "Q20D", LN[L], [&](const Mark& m) {
      int i = bank(m, dim(m, 0));
      m(i++); J.select_ordered(bm, NPS, nullptr, ix, cnt);
      return tail(m, li_plan(m, i, L), ix, cnt);
    }, result, want);
    if (S.base.back().second < bestL) { bestL = S.base.back().second; LP = L; }
  }
  base_plan(X, S, "Q20D", "O", [&](const Mark& m) {
    int i = dim(m, 0);
    m(i++); J.select_ordered(Sp, NP, nullptr, pid, cnt + 5);
    m(i++); J.expand_ranges(ps_off, pid, NP, cnt + 5, rows, nullptr, cnt + 6, pos);
    m(i++); o.gather<int32_t>(ps_supp, rows, cnt + 6, t32);
    m(i++); o.cmp_mask<int32_t>(t32, NPS, cnt + 6, slo, shi, SET, m2);
    m(i++); J.select_ordered(m2, NPS, cnt + 6, ixp2, cnt);
    m(i++); o.gather<uint32_t>(rows, ixp2, cnt, ix);
    return rem(m, i, ix, cnt);
  }, result, want);
  pim_parts(X, S, "20", "Q20D", dim, wins, bank, rem, bm, NPS, ix, result, want);
  g_sum.push_back(S);

  // Q20L (2-scan PIM: partsupp + lineitem) with sorted-code dim
  {
    Summary S3;
    S3.q = "Q20DL";
    S3.base = S.base;
    S3.ok_base = S.ok_base;
    uint32_t* bl = X.load_bank("20li", N);
    uint32_t* bb = X.load_bank("20", NPS);
    auto li_from_bank = [&](const Mark& m, int i, const uint32_t* BL) {
      m(i++); J.select_ordered(BL, N, nullptr, li1, cnt + 8);
      m(i++); o.gather<int32_t>(l_part, li1, cnt + 8, t32);
      m(i++); J.probe_bitmap2<int32_t>(t32, N, cnt + 8, Sp, NP, SET, m2, S2);
      m(i++); J.select_ordered(m2, N, cnt + 8, li2, cnt + 1);
      m(i++); o.gather<uint32_t>(li1, li2, cnt + 1, li);
      return i;
    };
    Timing t = X.chain([&](const Mark& m) {
      m(0); J.select_ordered(bb, NPS, nullptr, ix, cnt);
      return tail(m, li_from_bank(m, 1, bl), ix, cnt);
    });
    bool ok = same(result(), want, "Q20DL pim_rem");
    S3.dim = S.dim;
    S3.win = S.win;
    S3.rem = t.total;
    S3.ok_pim = ok;
    report(X, "Q20DL", "pim_rem", t, ok, "sorted p_name code");
    uint32_t* bl2 = X.mask("m4", N);
    t = X.chain([&](const Mark& m) {
      int i = dim(m, 0);
      i = bank(m, i);
      m(i++); o.cmp_mask<int16_t>(l_ship, N, nullptr, lo, hi, SET, bl2);
      m(i++); o.cmp_mask<int32_t>(l_supp, N, nullptr, slo, shi, AND, bl2);
      m(i++); J.select_ordered(bm, NPS, nullptr, ix, cnt);
      return tail(m, li_from_bank(m, i, bl2), ix, cnt);
    });
    ok = same(result(), want, "Q20DL gpubm");
    S3.bm_match = X.bank_match("20", bm, NPS) && X.bank_match("20li", bl2, N);
    report(X, "Q20DL", "gpubm", t, ok, S3.bm_match ? "bitmaps = bank bitmaps" : "BITMAP DIFFERS");
    S3.gpubm = t.total;
    S3.ok_gpubm = ok;
    g_sum.push_back(S3);
  }
}

int main(int argc, char** argv) {
  if (argc < 6) {
    fprintf(stderr, "usage: %s <data_dir> <out_dir> <reps> <name_lo> <name_hi>\n", argv[0]);
    return 2;
  }
  Ctx X;
  X.dir = argv[1];
  X.out = argv[2];
  X.reps = std::atoi(argv[3]);
  g_log = std::fopen((X.out + "/q20_dict.log").c_str(), "w");
  X.csv = std::fopen((X.out + "/q20_dict.csv").c_str(), "w");
  std::fprintf(X.csv, "query,variant,total_ms,result_ok,n_ops,op_ms,note\n");
  load_consts(X);
  X.N = X.k("N"); X.NO = X.k("NO"); X.NC = X.k("NC"); X.NS = X.k("NS"); X.NP = X.k("NP"); X.NPS = X.k("NPS");
  X.LB = X.k("li_blocks"); X.PB = X.k("ps_blocks");
  cudaDeviceProp prop;
  CK(cudaGetDeviceProperties(&prop, 0));
  X.o.sms = prop.multiProcessorCount;
  X.J.init(prop.multiProcessorCount, X.N, 4u << 20);
  CK(cudaMalloc(&X.scrub, X.scrub16 * 16));
  CK(cudaMalloc(&X.cnt, 256));
  CK(cudaMallocHost(&X.hp, 64));
  X.ev.resize(160);
  for (auto& e : X.ev) CK(cudaEventCreate(&e));
  run_q20_dict(X, std::atoi(argv[4]), std::atoi(argv[5]));
  std::fclose(X.csv);
  bool all_ok = true;
  for (const auto& s : g_sum) all_ok &= s.ok_base && s.ok_pim && s.ok_gpubm;
  LOG("%s\n", all_ok ? "ALL RESULTS MATCH DUCKDB" : "MISMATCH");
  std::fclose(g_log);
  return all_ok ? 0 : 1;
}
