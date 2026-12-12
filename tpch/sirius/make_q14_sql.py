#!/usr/bin/env python3
"""Sirius SQL scripts for Q14 (notes/20 D2), format as make_q6_sql.py (pin tier='gpu', .timer on, __ITER__ markers;
_cpu variant for the DuckDB-CPU check; _nsys variant with 0.3 s sleeps for the execution window).

  alone      : Q14 on the denormalized lineitem (p_type copied in; same layout principle as the own chain), standard
               column types (decimal, date, varchar), canonical DuckDB constants.
  alone_norm : canonical Q14 on the original normalized lineitem + part (industry-standard schema; reference).
  pimrem     : the GPU part of GPU + PIM in Sirius: the rest of Q14 on the landed stream (int32 ptype code, price
               cents, discount x100; zero-padded flush lanes contribute 0).
    make_q14_sql.py <out_dir> [sf=10] [iters=15]
"""
import json, os, sys
import duckdb, numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
out, sf = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 10
iters = int(sys.argv[3]) if len(sys.argv) > 3 else 15
os.makedirs(out, exist_ok=True)
T = os.path.abspath(os.path.join(HERE, ".."))
PQ = os.path.abspath(os.path.join(T, "..", "sirius", "test_datasets", f"tpch_parquet_sf{sf}"))
li, pa = os.path.join(PQ, "lineitem", "part.0.parquet"), os.path.join(PQ, "part", "part.0.parquet")
ref = json.load(open(os.path.join(T, "results", f"ref_q14_sf{sf}.json")))
c = ref["consts"]
dn = os.path.join(T, "cache", f"sirius_sf{sf}", "li_q14_dn.parquet")
os.makedirs(os.path.dirname(dn), exist_ok=True)
con = duckdb.connect()
if not os.path.exists(dn):
    con.execute(f"""copy (select l.l_extendedprice, l.l_discount, l.l_shipdate, p.p_type
        from read_parquet('{li}', file_row_number=true) l join read_parquet('{pa}') p on l.l_partkey = p.p_partkey
        order by l.file_row_number) to '{dn}' (format parquet)""")
b = os.path.join(T, "cache", f"bin_sf{sf}")
s = {k: np.fromfile(os.path.join(b, f"q14_stream_{k}.bin"), dtype=np.int32) for k in ("ptype", "price", "disc")}
sp = os.path.abspath(os.path.join(out, "q14_stream.parquet"))
con.execute("create table st(ptype INTEGER, price INTEGER, disc INTEGER)")
con.execute("insert into st select * from (select unnest(?::INTEGER[]), unnest(?::INTEGER[]), unnest(?::INTEGER[]))",
            [s["ptype"].tolist(), s["price"].tolist(), s["disc"].tolist()])
con.execute(f"copy st to '{sp}' (format parquet)")
Q = lambda tab, extra: f"""select 100.00 * sum(case when p_type like 'PROMO%' then l_extendedprice * (1 - l_discount)
  else 0 end) / sum(l_extendedprice * (1 - l_discount)) as promo_revenue from {tab}
where {extra}l_shipdate >= date '1995-09-01' and l_shipdate < CAST('1995-10-01' AS date);"""
REM = (f"select 100.00 * sum(case when ptype between {c['promo_lo']} and {c['promo_hi']} then price::BIGINT * (100 - disc) "
       f"else 0 end) / sum(price::BIGINT * (100 - disc)) as promo_revenue from stream;")


def script(views, pins, q, use_pin, sleep=0.0):
    s = list(views)
    if use_pin:
        s += [".print __PIN_BEGIN__"] + pins + [".print __PIN_END__"]
    s += [".mode csv", ".timer on"]
    for i in range(1, iters + 1):
        if sleep:
            s.append(f".shell sleep {sleep}")
        s += [f".print __ITER__ {i}", q]
    return "\n".join(s) + "\n"


cases = {
    "alone": ([f"CREATE VIEW lineitem_dn AS SELECT * FROM read_parquet(['{dn}']);"],
              [f"CALL pin_table('{dn}', tier='gpu', name='lineitem_dn', "
               "cols=['l_extendedprice','l_discount','l_shipdate','p_type']);"], Q("lineitem_dn", "")),
    "alone_norm": ([f"CREATE VIEW lineitem AS SELECT * FROM read_parquet(['{li}']);",
                    f"CREATE VIEW part AS SELECT * FROM read_parquet(['{pa}']);"],
                   [f"CALL pin_table('{PQ}/lineitem/*.parquet', tier='gpu', name='lineitem', "
                    "cols=['l_partkey','l_extendedprice','l_discount','l_shipdate']);",
                    f"CALL pin_table('{PQ}/part/*.parquet', tier='gpu', name='part', cols=['p_partkey','p_type']);"],
                   Q("lineitem, part", "l_partkey = p_partkey and ")),
    "pimrem": ([f"CREATE VIEW stream AS SELECT * FROM read_parquet(['{sp}']);"],
               [f"CALL pin_table('{sp}', tier='gpu', name='stream', cols=['ptype','price','disc']);"], REM),
}
for k, (v, p, q) in cases.items():
    open(os.path.join(out, f"q14_{k}.sql"), "w").write(script(v, p, q, True))
    open(os.path.join(out, f"q14_{k}_cpu.sql"), "w").write(script(v, p, q, False))
    open(os.path.join(out, f"q14_{k}_nsys.sql"), "w").write(script(v, p, q, True, sleep=0.3))
print(out, ref["q14"])
