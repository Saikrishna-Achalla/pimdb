#!/usr/bin/env python3
"""Sirius SQL scripts for Q19 (notes/20 D2), format as make_q14_sql.py.
  alone      : Q19 on the denormalized lineitem (p_brand, p_container, p_size copied in): the canonical predicate with
               the p_partkey = l_partkey conjuncts removed; standard column types.
  alone_norm : canonical Q19 on the original lineitem + part (reference).
  pimrem     : the rest of Q19 in Sirius on the landed stream (int32 codes: brand, container, size, qty, price,
               discount): the exact OR of the three AND groups, revenue in units of 1e-4.
    make_q19_sql.py <out_dir> [sf=10] [iters=15]
"""
import json, os, sys
import duckdb, numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
out, sf = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 10
iters = int(sys.argv[3]) if len(sys.argv) > 3 else 15
T = os.path.abspath(os.path.join(HERE, ".."))
PQ = os.path.abspath(os.path.join(T, "..", "sirius", "test_datasets", f"tpch_parquet_sf{sf}"))
li, pa = os.path.join(PQ, "lineitem", "part.0.parquet"), os.path.join(PQ, "part", "part.0.parquet")
ref = json.load(open(os.path.join(T, "results", f"ref_q19_sf{sf}.json")))
dn = os.path.join(T, "cache", f"sirius_sf{sf}", "li_q19_dn.parquet")
con = duckdb.connect()
if not os.path.exists(dn):
    con.execute(f"""copy (select l.l_quantity, l.l_extendedprice, l.l_discount, l.l_shipmode, l.l_shipinstruct,
          p.p_brand, p.p_container, p.p_size
        from read_parquet('{li}', file_row_number=true) l join read_parquet('{pa}') p on p.p_partkey = l.l_partkey
        order by l.file_row_number) to '{dn}' (format parquet)""")
b = os.path.join(T, "cache", f"bin_sf{sf}")
cols = ("brand", "container", "size", "qty", "price", "disc")
s = {k: np.fromfile(os.path.join(b, f"q19_stream_{k}.bin"), dtype=np.int32) for k in cols}
sp = os.path.abspath(os.path.join(out, "q19_stream.parquet"))
con.execute(f"create table st({', '.join(k + ' INTEGER' for k in cols)})")
con.execute(f"insert into st select * from (select {', '.join('unnest(?::INTEGER[])' for _ in cols)})",
            [s[k].tolist() for k in cols])
con.execute(f"copy st to '{sp}' (format parquet)")
G = [("Brand#12", "('SM CASE', 'SM BOX', 'SM PACK', 'SM PKG')", 1, 11, 5),
     ("Brand#23", "('MED BAG', 'MED BOX', 'MED PKG', 'MED PACK')", 10, 20, 10),
     ("Brand#34", "('LG CASE', 'LG BOX', 'LG PACK', 'LG PKG')", 20, 30, 15)]


def Q(tab, join):
    ors = " or ".join(f"""({join}p_brand = '{br}' and p_container in {cs} and l_quantity >= {ql} and l_quantity <= {qh}
    and p_size between 1 and {sh} and l_shipmode in ('AIR', 'AIR REG') and l_shipinstruct = 'DELIVER IN PERSON')"""
                      for br, cs, ql, qh, sh in G)
    return f"select sum(l_extendedprice * (1 - l_discount)) as revenue from {tab} where {ors};"


REM = ("select sum(price::BIGINT * (100 - disc)) as revenue_e4 from stream where " + " or ".join(
    f"(brand = {g['brand']} and container in ({', '.join(map(str, g['containers']))}) and qty between {g['qty_lo']} "
    f"and {g['qty_hi']} and size between {g['size_lo']} and {g['size_hi']})" for g in ref["groups"]) + ";")


def script(views, pins, q, use_pin):
    s = list(views)
    if use_pin:
        s += [".print __PIN_BEGIN__"] + pins + [".print __PIN_END__"]
    s += [".mode csv", ".timer on"]
    for i in range(1, iters + 1):
        s += [f".print __ITER__ {i}", q]
    return "\n".join(s) + "\n"


cases = {
    "alone": ([f"CREATE VIEW lineitem_dn AS SELECT * FROM read_parquet(['{dn}']);"],
              [f"CALL pin_table('{dn}', tier='gpu', name='lineitem_dn', cols=['l_quantity','l_extendedprice',"
               "'l_discount','l_shipmode','l_shipinstruct','p_brand','p_container','p_size']);"], Q("lineitem_dn", "")),
    "alone_norm": ([f"CREATE VIEW lineitem AS SELECT * FROM read_parquet(['{li}']);",
                    f"CREATE VIEW part AS SELECT * FROM read_parquet(['{pa}']);"],
                   [f"CALL pin_table('{PQ}/lineitem/*.parquet', tier='gpu', name='lineitem', cols=['l_partkey',"
                    "'l_quantity','l_extendedprice','l_discount','l_shipmode','l_shipinstruct']);",
                    f"CALL pin_table('{PQ}/part/*.parquet', tier='gpu', name='part', "
                    "cols=['p_partkey','p_brand','p_container','p_size']);"],
                   Q("lineitem, part", "p_partkey = l_partkey and ")),
    "pimrem": ([f"CREATE VIEW stream AS SELECT * FROM read_parquet(['{sp}']);"],
               [f"CALL pin_table('{sp}', tier='gpu', name='stream', cols=['brand','container','size','qty','price',"
                "'disc']);"], REM),
}
for k, (v, p, q) in cases.items():
    open(os.path.join(out, f"q19_{k}.sql"), "w").write(script(v, p, q, True))
    open(os.path.join(out, f"q19_{k}_cpu.sql"), "w").write(script(v, p, q, False))
print(out, ref["revenue"])
