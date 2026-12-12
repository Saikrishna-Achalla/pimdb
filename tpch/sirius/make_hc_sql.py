#!/usr/bin/env python3
"""HILL-CLIMB variant of make_bb_sql.py (unchanged logic; only the hand-off table's storage format changes).
  make_hc_sql.py <out_dir> <q> <tag> [sf=10] [iters=15]
  tag rg   : flag TINYINT; hand-off parquet written with the base lineitem file's row-group size (RG rows), so
             DuckDB's per-query parquet metadata read at bind time is the same size as for the original table.
             Cases hc_rg / hc_rg_norm; also writes alone_rg (Sirius alone on the denormalized table rewritten with the
             same row-group size) so the baseline gets the same treatment.
  tag sv   : survivor table: only the rows the bank passed, only the payload columns (no flag), written as 56 row
             groups like the base table (rows / 56 per group); the remainder SQL drops the flag test. The GPU work
             that makes this table from the bitmap is measured separately (gpu/survivor_gather) and charged.
             Cases hc_sv / hc_sv_norm.
  tag bool : as rg, but the flag is a BOOLEAN column tested as `where pim` (cases hc_bool / hc_bool_norm).
Original description:
Sirius + PIM on the bare-bones, filter-only PU (bare.py): every filter of the query ran in the bank; Sirius runs the
rest of the query on the bitmap, expanded to one TINYINT flag per lineitem row (`pim`, 1 B per row against the PIM's
1 bit, an overcharge of 7/8 of the flag column's bytes), with the original Sirius column types. Sirius therefore does
the gather of the payload columns itself (its own filter on pim = 1), then everything else (column-vs-column rechecks,
the exact Q19 OR groups, joins, group-by, aggregates).

Cases (Sirius alone is unchanged: the better of its two layouts, make_q<q>_sql.py):
  bbrem       : the PIM-side layout (denormalized for Q12, Q14, Q19; lineitem itself for Q1, Q6, Q15)
  bbrem_norm  : Q12, Q14, Q19 only: lineitem + flag joined with the dimension table (orders / part) after the filter
Each case is checked in DuckDB (CPU) against the original query on the original tables before the SQL is written.
    make_bb_sql.py <out_dir> <q> [sf=10] [iters=15]
"""
import os, sys
import duckdb

HERE = os.path.dirname(os.path.abspath(__file__))
out, q, TAG = sys.argv[1], int(sys.argv[2]), sys.argv[3]
sf = int(sys.argv[4]) if len(sys.argv) > 4 else 10
iters = int(sys.argv[5]) if len(sys.argv) > 5 else 15
RG = 1071448                    # rows per row group of the base lineitem parquet (56 row groups at SF10)
FLAGT = "BOOLEAN" if TAG.startswith("bool") else "TINYINT"
T = os.path.abspath(os.path.join(HERE, ".."))
PQ = os.path.abspath(os.path.join(T, "..", "sirius", "test_datasets", f"tpch_parquet_sf{sf}"))
pq = lambda t: os.path.join(PQ, t, "part.0.parquet")
li = pq("lineitem")
DN = os.path.join(T, "cache", f"sirius_sf{sf}")
flag = os.path.join(T, "cache", f"bin_sf{sf}", f"bb_q{q}_pim.csv")
con = duckdb.connect()


def with_flag(src, cols, name):
    """lineitem-ordered source + the PIM flag (positional), written once."""
    dst = os.path.join(DN, f"li_q{q}_{name}_{TAG}.parquet")
    if TAG == "sv":
        if not os.path.exists(dst):
            k = con.execute(f"select count(*) from read_csv('{flag}', header=true, columns={{'pim': 'TINYINT'}}) where pim = 1").fetchone()[0]
            con.execute(f"""copy (select {', '.join('s.' + c for c in cols)} from read_parquet('{src}') s
                positional join read_csv('{flag}', header=true, columns={{'pim': 'TINYINT'}}) f where f.pim = 1) to '{dst}'
                (format parquet, row_group_size {-(-k // 56)})""")
        n, g = con.execute(f"select count(*), (select count(distinct row_group_id) from parquet_metadata('{dst}')) from read_parquet('{dst}')").fetchone()
        print(name, "survivors", n, "row groups", g)
        return dst, cols
    if not os.path.exists(dst) or os.path.getmtime(dst) < os.path.getmtime(flag):
        con.execute(f"""copy (select {', '.join('s.' + c for c in cols)}, f.pim from read_parquet('{src}') s
            positional join read_csv('{flag}', header=true, columns={{'pim': '{FLAGT}'}}) f) to '{dst}'
            (format parquet, row_group_size {RG})""")
    n, k = con.execute(f"select count(*), sum(pim) from read_parquet('{dst}')").fetchone()
    print(name, n, k)
    return dst, cols + ["pim"]


ORIG, CASES = None, {}
if q == 1:
    ORIG = f"""select l_returnflag, l_linestatus, sum(l_quantity) as sum_qty, sum(l_extendedprice) as sum_base_price,
  sum(l_extendedprice * (1 - l_discount)) as sum_disc_price, sum(l_extendedprice * (1 - l_discount) * (1 + l_tax)) as sum_charge,
  avg(l_quantity) as avg_qty, avg(l_extendedprice) as avg_price, avg(l_discount) as avg_disc, count(*) as count_order
from {{t}} where {{w}} group by l_returnflag, l_linestatus order by l_returnflag, l_linestatus;"""
    p, c = with_flag(li, ["l_returnflag", "l_linestatus", "l_quantity", "l_extendedprice", "l_discount", "l_tax"], "bb")
    CASES["bbrem"] = ({"lineitem_bb": (p, c)}, ORIG.format(t="lineitem_bb", w="pim = 1"))
    ORIG = ORIG.format(t=f"read_parquet('{li}')", w="l_shipdate <= CAST('1998-09-02' AS date)")
elif q == 6:
    p, c = with_flag(li, ["l_extendedprice", "l_discount"], "bb")
    CASES["bbrem"] = ({"lineitem_bb": (p, c)},
                      "select sum(l_extendedprice * l_discount) as revenue from lineitem_bb where pim = 1;")
    ORIG = f"""select sum(l_extendedprice * l_discount) as revenue from read_parquet('{li}')
where l_shipdate >= date '1994-01-01' and l_shipdate < date '1995-01-01' and l_discount between 0.05 and 0.07
  and l_quantity < 24;"""
elif q == 15:
    R = """with revenue as (select l_suppkey as supplier_no, sum(l_extendedprice * (1 - l_discount)) as total_revenue
  from {t} where {w} group by supplier_no)
select s_suppkey, s_name, s_address, s_phone, total_revenue from {s}, revenue
where s_suppkey = supplier_no and total_revenue = (select max(total_revenue) from revenue) order by s_suppkey;"""
    p, c = with_flag(li, ["l_suppkey", "l_extendedprice", "l_discount"], "bb")
    CASES["bbrem"] = ({"lineitem_bb": (p, c), "supplier": (pq("supplier"), ["s_suppkey", "s_name", "s_address", "s_phone"])},
                      R.format(t="lineitem_bb", w="pim = 1", s="supplier"))
    ORIG = R.format(t=f"read_parquet('{li}')", s=f"read_parquet('{pq('supplier')}')",
                    w="l_shipdate >= CAST('1996-01-01' AS date) and l_shipdate < CAST('1996-04-01' AS date)")
elif q == 14:
    R = """select 100.00 * sum(case when p_type like 'PROMO%' then l_extendedprice * (1 - l_discount) else 0 end)
  / sum(l_extendedprice * (1 - l_discount)) as promo_revenue from {t} where {w};"""
    p, c = with_flag(os.path.join(DN, "li_q14_dn.parquet"), ["l_extendedprice", "l_discount", "p_type"], "bb")
    CASES["bbrem"] = ({"lineitem_bb": (p, c)}, R.format(t="lineitem_bb", w="pim = 1"))
    p, c = with_flag(li, ["l_partkey", "l_extendedprice", "l_discount"], "bbn")
    CASES["bbrem_norm"] = ({"lineitem_bb": (p, c), "part": (pq("part"), ["p_partkey", "p_type"])},
                           R.format(t="lineitem_bb, part", w="pim = 1 and l_partkey = p_partkey"))
    ORIG = R.format(t=f"read_parquet('{li}'), read_parquet('{pq('part')}')",
                    w="l_partkey = p_partkey and l_shipdate >= date '1995-09-01' and l_shipdate < CAST('1995-10-01' AS date)")
elif q == 12:
    R = """select l_shipmode,
  sum(case when o_orderpriority = '1-URGENT' or o_orderpriority = '2-HIGH' then 1 else 0 end) as high_line_count,
  sum(case when o_orderpriority <> '1-URGENT' and o_orderpriority <> '2-HIGH' then 1 else 0 end) as low_line_count
from {t} where {w}l_commitdate < l_receiptdate and l_shipdate < l_commitdate group by l_shipmode order by l_shipmode;"""
    cols = ["l_shipmode", "l_commitdate", "l_receiptdate", "l_shipdate"]
    p, c = with_flag(os.path.join(DN, "li_q12_dn.parquet"), cols + ["o_orderpriority"], "bb")
    CASES["bbrem"] = ({"lineitem_bb": (p, c)}, R.format(t="lineitem_bb", w="pim = 1 and "))
    p, c = with_flag(li, ["l_orderkey"] + cols, "bbn")
    CASES["bbrem_norm"] = ({"lineitem_bb": (p, c), "orders": (pq("orders"), ["o_orderkey", "o_orderpriority"])},
                           R.format(t="orders, lineitem_bb", w="pim = 1 and o_orderkey = l_orderkey and "))
    ORIG = R.format(t=f"read_parquet('{pq('orders')}'), read_parquet('{li}')",
                    w="o_orderkey = l_orderkey and l_shipmode in ('MAIL', 'SHIP') and l_receiptdate >= CAST('1994-01-01' AS date) "
                      "and l_receiptdate < CAST('1995-01-01' AS date) and ")
elif q == 19:
    G = [("Brand#12", "('SM CASE', 'SM BOX', 'SM PACK', 'SM PKG')", 1, 11, 5),
         ("Brand#23", "('MED BAG', 'MED BOX', 'MED PKG', 'MED PACK')", 10, 20, 10),
         ("Brand#34", "('LG CASE', 'LG BOX', 'LG PACK', 'LG PKG')", 20, 30, 15)]

    def ors(join, rest):
        return " or ".join(f"({join}p_brand = '{br}' and p_container in {cs} and l_quantity >= {ql} and l_quantity <= {qh}"
                           f" and p_size between 1 and {sh}{rest})" for br, cs, ql, qh, sh in G)
    R = "select sum(l_extendedprice * (1 - l_discount)) as revenue from {t} where {w};"
    p, c = with_flag(os.path.join(DN, "li_q19_dn.parquet"),
                     ["l_quantity", "l_extendedprice", "l_discount", "p_brand", "p_container", "p_size"], "bb")
    CASES["bbrem"] = ({"lineitem_bb": (p, c)}, R.format(t="lineitem_bb", w=f"pim = 1 and ({ors('', '')})"))
    p, c = with_flag(li, ["l_partkey", "l_quantity", "l_extendedprice", "l_discount"], "bbn")
    CASES["bbrem_norm"] = ({"lineitem_bb": (p, c), "part": (pq("part"), ["p_partkey", "p_brand", "p_container", "p_size"])},
                           R.format(t="lineitem_bb, part", w=f"pim = 1 and p_partkey = l_partkey and ({ors('', '')})"))
    ORIG = R.format(t=f"read_parquet('{li}'), read_parquet('{pq('part')}')",
                    w=ors("p_partkey = l_partkey and ",
                          " and l_shipmode in ('AIR', 'AIR REG') and l_shipinstruct = 'DELIVER IN PERSON'"))
else:
    raise SystemExit(f"unknown query {q}")

if TAG == "sv":                                         # no flag: the table holds only passing rows
    CASES = {k: (t, sql.replace("where pim = 1 and ", "where ").replace(" where pim = 1", "")) for k, (t, sql) in CASES.items()}
    for k, (tabs, sql) in CASES.items():
        assert "pim" not in sql, sql
want = con.execute(ORIG).fetchall()
for k, (tabs, sql) in CASES.items():
    c2 = duckdb.connect()
    for name, (path, _) in tabs.items():
        c2.execute(f"create view {name} as select * from read_parquet('{path}')")
    got = c2.execute(sql).fetchall()
    assert got == want, (k, got, want)
    print(k, "matches the original query:", got[:2])


def script(views, pins, sql, use_pin):
    s = list(views)
    if use_pin:
        s += [".print __PIN_BEGIN__"] + pins + [".print __PIN_END__"]
    s += [".mode csv", ".timer on"]
    for i in range(1, iters + 1):
        s += [f".print __ITER__ {i}", sql]
    return "\n".join(s) + "\n"


CASES = {k.replace("bbrem", "hc_" + TAG): v for k, v in CASES.items()}
if FLAGT == "BOOLEAN" or TAG == "sv":                                   # flag is a BOOLEAN column: test it directly
    CASES = {k: (t, sql.replace("pim = 1", "pim")) for k, (t, sql) in CASES.items()}
    for k, (tabs, sql) in CASES.items():
        c2 = duckdb.connect()
        for name, (path, _) in tabs.items():
            c2.execute(f"create view {name} as select * from read_parquet('{path}')")
        assert c2.execute(sql).fetchall() == want, k
for k, (tabs, sql) in CASES.items():
    views = [f"CREATE VIEW {n} AS SELECT * FROM read_parquet(['{p}']);" for n, (p, _) in tabs.items()]
    pins = [f"CALL pin_table('{p}', tier='gpu', name='{n}', cols=[{', '.join(repr(x) for x in cols)}]);"
            for n, (p, cols) in tabs.items()]
    open(os.path.join(out, f"q{q}_{k}.sql"), "w").write(script(views, pins, sql, True))
    open(os.path.join(out, f"q{q}_{k}_cpu.sql"), "w").write(script(views, pins, sql, False))
# Sirius alone on the denormalized table with the same row-group size (fair baseline for this storage rule)
dn = os.path.join(DN, f"li_q{q}_dn.parquet")
if q in (12, 14, 19) and TAG == "rg":
    dst = os.path.join(DN, f"li_q{q}_dn_{TAG}.parquet")
    if not os.path.exists(dst):
        con.execute(f"copy (select * from read_parquet('{dn}')) to '{dst}' (format parquet, row_group_size {RG})")
    for suf in ("", "_cpu"):
        t = open(os.path.join(out, f"q{q}_alone{suf}.sql")).read()
        assert dn in t
        open(os.path.join(out, f"q{q}_alone_{TAG}{suf}.sql"), "w").write(t.replace(dn, dst))
    CASES[f"alone_{TAG}"] = None
print(out, list(CASES))
