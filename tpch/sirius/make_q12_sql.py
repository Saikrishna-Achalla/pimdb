#!/usr/bin/env python3
"""Sirius SQL scripts for Q12 (notes/20 D2), format as make_q14_sql.py.
  alone      : Q12 on the denormalized lineitem (o_orderpriority copied in), standard column types, canonical constants.
  alone_norm : canonical Q12 on the original orders + lineitem (reference).
  pimrem     : the rest of Q12 in Sirius on the landed stream (int32 codes: shipmode, prio, ship, commit, receipt);
               the column-vs-column predicates are rechecked here; zero-padded flush lanes fail commit < receipt.
               Output: shipmode code, high, low (the host maps the code to its name).
    make_q12_sql.py <out_dir> [sf=10] [iters=15]
"""
import json, os, sys
import duckdb, numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
out, sf = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 10
iters = int(sys.argv[3]) if len(sys.argv) > 3 else 15
T = os.path.abspath(os.path.join(HERE, ".."))
PQ = os.path.abspath(os.path.join(T, "..", "sirius", "test_datasets", f"tpch_parquet_sf{sf}"))
li, od = os.path.join(PQ, "lineitem", "part.0.parquet"), os.path.join(PQ, "orders", "part.0.parquet")
c = json.load(open(os.path.join(T, "results", f"ref_q12_sf{sf}.json")))["consts"]
dn = os.path.join(T, "cache", f"sirius_sf{sf}", "li_q12_dn.parquet")
os.makedirs(os.path.dirname(dn), exist_ok=True)
con = duckdb.connect()
if not os.path.exists(dn):
    con.execute(f"""copy (select l.l_shipmode, l.l_commitdate, l.l_receiptdate, l.l_shipdate, o.o_orderpriority
        from read_parquet('{li}', file_row_number=true) l join read_parquet('{od}') o on o.o_orderkey = l.l_orderkey
        order by l.file_row_number) to '{dn}' (format parquet)""")
b = os.path.join(T, "cache", f"bin_sf{sf}")
cols = ("shipmode", "prio", "ship", "commit", "receipt")
s = {k: np.fromfile(os.path.join(b, f"q12_stream_{k}.bin"), dtype=np.int32) for k in cols}
sp = os.path.abspath(os.path.join(out, "q12_stream.parquet"))
con.execute(f"create table st({', '.join(k + ' INTEGER' for k in cols)})")
con.execute(f"insert into st select * from (select {', '.join('unnest(?::INTEGER[])' for _ in cols)})",
            [s[k].tolist() for k in cols])
con.execute(f"copy st to '{sp}' (format parquet)")
Q = lambda tab, extra: f"""select l_shipmode,
  sum(case when o_orderpriority = '1-URGENT' or o_orderpriority = '2-HIGH' then 1 else 0 end) as high_line_count,
  sum(case when o_orderpriority <> '1-URGENT' and o_orderpriority <> '2-HIGH' then 1 else 0 end) as low_line_count
from {tab} where {extra}l_shipmode in ('MAIL', 'SHIP') and l_commitdate < l_receiptdate and l_shipdate < l_commitdate
  and l_receiptdate >= CAST('1994-01-01' AS date) and l_receiptdate < CAST('1995-01-01' AS date)
group by l_shipmode order by l_shipmode;"""
REM = f"""select shipmode,
  sum(case when prio <= {c['high_hi']} then 1 else 0 end) as high_line_count,
  sum(case when prio > {c['high_hi']} then 1 else 0 end) as low_line_count
from stream where commit < receipt and ship < commit group by shipmode order by shipmode;"""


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
              [f"CALL pin_table('{dn}', tier='gpu', name='lineitem_dn', "
               "cols=['l_shipmode','l_commitdate','l_receiptdate','l_shipdate','o_orderpriority']);"],
              Q("lineitem_dn", "")),
    "alone_norm": ([f"CREATE VIEW orders AS SELECT * FROM read_parquet(['{od}']);",
                    f"CREATE VIEW lineitem AS SELECT * FROM read_parquet(['{li}']);"],
                   [f"CALL pin_table('{PQ}/orders/*.parquet', tier='gpu', name='orders', "
                    "cols=['o_orderkey','o_orderpriority']);",
                    f"CALL pin_table('{PQ}/lineitem/*.parquet', tier='gpu', name='lineitem', "
                    "cols=['l_orderkey','l_shipmode','l_commitdate','l_receiptdate','l_shipdate']);"],
                   Q("orders, lineitem", "o_orderkey = l_orderkey and ")),
    "pimrem": ([f"CREATE VIEW stream AS SELECT * FROM read_parquet(['{sp}']);"],
               [f"CALL pin_table('{sp}', tier='gpu', name='stream', cols=['shipmode','prio','ship','commit','receipt']);"],
               REM),
}
for k, (v, p, q) in cases.items():
    open(os.path.join(out, f"q12_{k}.sql"), "w").write(script(v, p, q, True))
    open(os.path.join(out, f"q12_{k}_cpu.sql"), "w").write(script(v, p, q, False))
print(out)
