#!/usr/bin/env python3
"""Phase C Step 1: Generate survivor Parquet tables (ROW_GROUP_SIZE 1071448), remainder SQL scripts
(pin + cpu, 15 iters), and verify EVERY remainder SQL matches orig/q<N>.sql in DuckDB CPU (tol=1e-9)
BEFORE launching Sirius.

Writes:
  tpch/full22/cache/rem/q<N>_<tag>.parquet
  tpch/full22/cache/rem/manifest.json
  tpch/full22/sirius_rem/sql/q<N>.sql
  tpch/full22/sirius_rem/sql/q<N>_cpu.sql
"""
import glob
import json
import math
import os
import sys
import time

import duckdb
import numpy as np

ROOT = "/home/sai/cs254_project"
F22 = os.path.join(ROOT, "tpch", "full22")
CACHE = os.path.join(F22, "cache")
BM_DIR = os.path.join(CACHE, "bitmaps")
REM_DIR = os.path.join(CACHE, "rem")
SQL_DIR = os.path.join(F22, "sirius_rem", "sql")
PQ = os.path.join(ROOT, "sirius", "test_datasets", "tpch_parquet_sf10")
ORIG_QDIR = os.path.join(ROOT, "sirius", "test", "tpch_performance", "tpch_queries", "orig")
RG_SIZE = 1071448

# Per-query remainder specification:
#   surv: dict of {view_name: (base_table, bm_tag, [cols])}
#   base: dict of {table_name: [cols]}  (unfiltered base tables still needed by remainder)
#   sql : remainder SQL query string
REM_SPECS = {
    "q1": dict(
        surv={"r_lineitem": ("lineitem", "lineitem", ["l_returnflag", "l_linestatus", "l_quantity", "l_extendedprice", "l_discount", "l_tax"])},
        base={},
        sql="""
select
    l_returnflag,
    l_linestatus,
    sum(l_quantity) as sum_qty,
    sum(l_extendedprice) as sum_base_price,
    sum(l_extendedprice * (1 - l_discount)) as sum_disc_price,
    sum(l_extendedprice * (1 - l_discount) * (1 + l_tax)) as sum_charge,
    avg(l_quantity) as avg_qty,
    avg(l_extendedprice) as avg_price,
    avg(l_discount) as avg_disc,
    count(*) as count_order
from
    r_lineitem
group by
    l_returnflag,
    l_linestatus
order by
    l_returnflag,
    l_linestatus;
""",
    ),
    "q2": dict(
        surv={
            "r_part": ("part", "part", ["p_partkey", "p_mfgr"]),
            "r_partsupp": ("partsupp", "partsupp", ["ps_partkey", "ps_suppkey", "ps_supplycost"]),
        },
        base={
            "supplier": ["s_suppkey", "s_acctbal", "s_name", "s_nationkey", "s_address", "s_phone", "s_comment"],
            "nation": ["n_nationkey", "n_name"],
        },
        sql="""
select
  s.s_acctbal,
  s.s_name,
  n.n_name,
  p.p_partkey,
  p.p_mfgr,
  s.s_address,
  s.s_phone,
  s.s_comment
from
  r_part p,
  supplier s,
  r_partsupp ps,
  nation n
where
  p.p_partkey = ps.ps_partkey
  and s.s_suppkey = ps.ps_suppkey
  and s.s_nationkey = n.n_nationkey
  and ps.ps_supplycost = (
    select
      min(ps2.ps_supplycost)
    from
      r_partsupp ps2
    where
      p.p_partkey = ps2.ps_partkey
  )
order by
  s.s_acctbal desc,
  n.n_name,
  s.s_name,
  p.p_partkey
limit 100;
""",
    ),
    "q3": dict(
        surv={
            "r_orders": ("orders", "orders", ["o_orderkey", "o_orderdate", "o_shippriority"]),
            "r_lineitem": ("lineitem", "lineitem", ["l_orderkey", "l_extendedprice", "l_discount"]),
        },
        base={},
        sql="""
select
  l.l_orderkey,
  sum(l.l_extendedprice * (1 - l.l_discount)) as revenue,
  o.o_orderdate,
  o.o_shippriority
from
  r_orders o,
  r_lineitem l
where
  l.l_orderkey = o.o_orderkey
group by
  l.l_orderkey,
  o.o_orderdate,
  o.o_shippriority
order by
  revenue desc,
  o.o_orderdate
limit 10;
""",
    ),
    "q4": dict(
        surv={
            "r_orders": ("orders", "orders", ["o_orderkey", "o_orderpriority"]),
            "r_lineitem": ("lineitem", "lineitem", ["l_orderkey"]),
        },
        base={},
        sql="""
select
  o.o_orderpriority,
  count(*) as order_count
from
  r_orders o
where
  exists (
    select
      *
    from
      r_lineitem l
    where
      l.l_orderkey = o.o_orderkey
  )
group by
  o.o_orderpriority
order by
  o.o_orderpriority;
""",
    ),
    "q5": dict(
        surv={
            "r_orders": ("orders", "orders", ["o_orderkey", "o_custkey"]),
            "r_lineitem": ("lineitem", "lineitem", ["l_orderkey", "l_suppkey", "l_extendedprice", "l_discount"]),
        },
        base={
            "customer": ["c_custkey", "c_nationkey"],
            "supplier": ["s_suppkey", "s_nationkey"],
            "nation": ["n_nationkey", "n_name"],
        },
        sql="""
select
  n.n_name,
  sum(l.l_extendedprice * (1 - l.l_discount)) as revenue
from
  r_orders o,
  r_lineitem l,
  supplier s,
  nation n,
  customer c
where
  c.c_custkey = o.o_custkey
  and l.l_orderkey = o.o_orderkey
  and l.l_suppkey = s.s_suppkey
  and c.c_nationkey = s.s_nationkey
  and s.s_nationkey = n.n_nationkey
group by
  n.n_name
order by
  revenue desc;
""",
    ),
    "q6": dict(
        surv={
            "r_lineitem": ("lineitem", "lineitem", ["l_extendedprice", "l_discount"]),
        },
        base={},
        sql="""
select
  sum(l_extendedprice * l_discount) as revenue
from
  r_lineitem;
""",
    ),
    "q7": dict(
        surv={
            "r_orders": ("orders", "orders", ["o_orderkey", "o_custkey"]),
            "r_lineitem": ("lineitem", "lineitem", ["l_orderkey", "l_suppkey", "l_shipdate", "l_extendedprice", "l_discount"]),
        },
        base={
            "supplier": ["s_suppkey", "s_nationkey"],
            "customer": ["c_custkey", "c_nationkey"],
            "nation": ["n_nationkey", "n_name"],
        },
        sql="""
select
  supp_nation,
  cust_nation,
  l_year,
  sum(volume) as revenue
from
  (
    select
      n1.n_name as supp_nation,
      n2.n_name as cust_nation,
      extract(year from l.l_shipdate) as l_year,
      l.l_extendedprice * (1 - l.l_discount) as volume
    from
      supplier s,
      r_lineitem l,
      r_orders o,
      customer c,
      nation n1,
      nation n2
    where
      s.s_suppkey = l.l_suppkey
      and o.o_orderkey = l.l_orderkey
      and c.c_custkey = o.o_custkey
      and s.s_nationkey = n1.n_nationkey
      and c.c_nationkey = n2.n_nationkey
      and (
        (n1.n_name = 'EGYPT' and n2.n_name = 'UNITED STATES')
        or (n1.n_name = 'UNITED STATES' and n2.n_name = 'EGYPT')
      )
  ) as shipping
group by
  supp_nation,
  cust_nation,
  l_year
order by
  supp_nation,
  cust_nation,
  l_year;
""",
    ),
    "q8": dict(
        surv={
            "r_part": ("part", "part", ["p_partkey"]),
            "r_orders": ("orders", "orders", ["o_orderkey", "o_orderdate"]),
            "r_lineitem": ("lineitem", "lineitem", ["l_partkey", "l_suppkey", "l_orderkey", "l_extendedprice", "l_discount"]),
        },
        base={
            "supplier": ["s_suppkey", "s_nationkey"],
            "nation": ["n_nationkey", "n_name"],
        },
        sql="""
select
  o_year,
  sum(case
    when nation = 'EGYPT' then volume
    else 0
  end) / sum(volume) as mkt_share
from
  (
    select
      extract(year from o.o_orderdate) as o_year,
      l.l_extendedprice * (1 - l.l_discount) as volume,
      n2.n_name as nation
    from
      r_lineitem l,
      r_part p,
      supplier s,
      r_orders o,
      nation n2
    where
      p.p_partkey = l.l_partkey
      and s.s_suppkey = l.l_suppkey
      and l.l_orderkey = o.o_orderkey
      and s.s_nationkey = n2.n_nationkey
  ) as all_nations
group by
  o_year
order by
  o_year;
""",
    ),
    "q9": dict(
        surv={
            "r_part": ("part", "part_yellow", ["p_partkey"]),
            "r_partsupp": ("partsupp", "partsupp", ["ps_partkey", "ps_suppkey", "ps_supplycost"]),
        },
        base={
            "supplier": ["s_suppkey", "s_nationkey"],
            "lineitem": ["l_suppkey", "l_partkey", "l_orderkey", "l_extendedprice", "l_discount", "l_quantity"],
            "orders": ["o_orderkey", "o_orderdate"],
            "nation": ["n_nationkey", "n_name"],
        },
        sql="""
select
  nation,
  o_year,
  sum(amount) as sum_profit
from
  (
    select
      n.n_name as nation,
      extract(year from o.o_orderdate) as o_year,
      l.l_extendedprice * (1 - l.l_discount) - ps.ps_supplycost * l.l_quantity as amount
    from
      r_part p,
      supplier s,
      lineitem l,
      r_partsupp ps,
      orders o,
      nation n
    where
      s.s_suppkey = l.l_suppkey
      and ps.ps_suppkey = l.l_suppkey
      and ps.ps_partkey = l.l_partkey
      and p.p_partkey = l.l_partkey
      and o.o_orderkey = l.l_orderkey
      and s.s_nationkey = n.n_nationkey
  ) as profit
group by
  nation,
  o_year
order by
  nation,
  o_year desc;
""",
    ),
    "q10": dict(
        surv={
            "r_orders": ("orders", "orders", ["o_orderkey", "o_custkey"]),
            "r_lineitem": ("lineitem", "lineitem", ["l_orderkey", "l_extendedprice", "l_discount"]),
        },
        base={
            "customer": ["c_custkey", "c_name", "c_acctbal", "c_nationkey", "c_address", "c_phone", "c_comment"],
            "nation": ["n_nationkey", "n_name"],
        },
        sql="""
select
  c.c_custkey,
  c.c_name,
  sum(l.l_extendedprice * (1 - l.l_discount)) as revenue,
  c.c_acctbal,
  n.n_name,
  c.c_address,
  c.c_phone,
  c.c_comment
from
  customer c,
  r_orders o,
  r_lineitem l,
  nation n
where
  c.c_custkey = o.o_custkey
  and l.l_orderkey = o.o_orderkey
  and c.c_nationkey = n.n_nationkey
group by
  c.c_custkey,
  c.c_name,
  c.c_acctbal,
  c.c_phone,
  n.n_name,
  c.c_address,
  c.c_comment
order by
  revenue desc
limit 20;
""",
    ),
    "q11": dict(
        surv={
            "r_partsupp": ("partsupp", "partsupp", ["ps_partkey", "ps_supplycost", "ps_availqty"]),
        },
        base={},
        sql="""
select
  ps.ps_partkey,
  sum(ps.ps_supplycost * ps.ps_availqty) as value
from
  r_partsupp ps
group by
  ps.ps_partkey having
    sum(ps.ps_supplycost * ps.ps_availqty) > (
      select
        sum(ps2.ps_supplycost * ps2.ps_availqty) * 0.00001
      from
        r_partsupp ps2
    )
order by
  value desc;
""",
    ),
    "q12": dict(
        surv={
            "r_lineitem": ("lineitem", "lineitem", ["l_orderkey", "l_shipmode", "l_shipdate", "l_commitdate"]),
        },
        base={
            "orders": ["o_orderkey", "o_orderpriority"],
        },
        sql="""
select
  l.l_shipmode,
  sum(case
    when o.o_orderpriority = '1-URGENT'
      or o.o_orderpriority = '2-HIGH'
      then 1
    else 0
  end) as high_line_count,
  sum(case
    when o.o_orderpriority <> '1-URGENT'
      and o.o_orderpriority <> '2-HIGH'
      then 1
    else 0
  end) as low_line_count
from
  orders o,
  r_lineitem l
where
  o.o_orderkey = l.l_orderkey
  and l.l_shipdate < l.l_commitdate
group by
  l.l_shipmode
order by
  l.l_shipmode;
""",
    ),
    "q14": dict(
        surv={
            "r_lineitem": ("lineitem", "lineitem", ["l_partkey", "l_extendedprice", "l_discount"]),
        },
        base={
            "part": ["p_partkey", "p_type"],
        },
        sql="""
select
  100.00 * sum(case
    when p.p_type like 'PROMO%'
      then l.l_extendedprice * (1 - l.l_discount)
    else 0
  end) / sum(l.l_extendedprice * (1 - l.l_discount)) as promo_revenue
from
  r_lineitem l,
  part p
where
  l.l_partkey = p.p_partkey;
""",
    ),
    "q15": dict(
        surv={
            "r_lineitem": ("lineitem", "lineitem", ["l_suppkey", "l_extendedprice", "l_discount"]),
        },
        base={
            "supplier": ["s_suppkey", "s_name", "s_address", "s_phone"],
        },
        sql="""
with revenue_view as (
  select
    l_suppkey as supplier_no,
    sum(l_extendedprice * (1 - l_discount)) as total_revenue
  from
    r_lineitem
  group by
    l_suppkey
)
select
  s.s_suppkey,
  s.s_name,
  s.s_address,
  s.s_phone,
  r.total_revenue
from
  supplier s,
  revenue_view r
where
  s.s_suppkey = r.supplier_no
  and r.total_revenue = (
    select
      max(total_revenue)
    from
      revenue_view
  )
order by
  s.s_suppkey;
""",
    ),
    "q16": dict(
        surv={
            "r_part": ("part", "part", ["p_partkey", "p_brand", "p_type", "p_size"]),
            "r_partsupp": ("partsupp", "partsupp", ["ps_partkey", "ps_suppkey"]),
        },
        base={
            "supplier": ["s_suppkey", "s_comment"],
        },
        sql="""
select
  p.p_brand,
  p.p_type,
  p.p_size,
  count(distinct ps.ps_suppkey) as supplier_cnt
from
  r_partsupp ps,
  r_part p
where
  p.p_partkey = ps.ps_partkey
  and ps.ps_suppkey not in (
    select
      s.s_suppkey
    from
      supplier s
    where
      s.s_comment like '%Customer%Complaints%'
  )
group by
  p.p_brand,
  p.p_type,
  p.p_size
order by
  supplier_cnt desc,
  p.p_brand,
  p.p_type,
  p.p_size;
""",
    ),
    "q19": dict(
        surv={
            "r_lineitem": ("lineitem", "lineitem", ["l_partkey", "l_quantity", "l_extendedprice", "l_discount"]),
            "r_part": ("part", "part", ["p_partkey", "p_brand", "p_container", "p_size"]),
        },
        base={},
        sql="""
select
  sum(l.l_extendedprice * (1 - l.l_discount)) as revenue
from
  r_lineitem l,
  r_part p
where
  (
    p.p_partkey = l.l_partkey
    and p.p_brand = 'Brand#41'
    and p.p_container in ('SM CASE', 'SM BOX', 'SM PACK', 'SM PKG')
    and l.l_quantity >= 2 and l.l_quantity <= 12
    and p.p_size between 1 and 5
  )
  or
  (
    p.p_partkey = l.l_partkey
    and p.p_brand = 'Brand#13'
    and p.p_container in ('MED BAG', 'MED BOX', 'MED PKG', 'MED PACK')
    and l.l_quantity >= 14 and l.l_quantity <= 24
    and p.p_size between 1 and 10
  )
  or
  (
    p.p_partkey = l.l_partkey
    and p.p_brand = 'Brand#55'
    and p.p_container in ('LG CASE', 'LG BOX', 'LG PACK', 'LG PKG')
    and l.l_quantity >= 23 and l.l_quantity <= 33
    and p.p_size between 1 and 15
  );
""",
    ),
    "q20": dict(
        surv={
            "r_partsupp": ("partsupp", "partsupp", ["ps_partkey", "ps_suppkey", "ps_availqty"]),
            "r_lineitem": ("lineitem", "lineitem", ["l_partkey", "l_suppkey", "l_quantity"]),
        },
        base={
            "supplier": ["s_suppkey", "s_name", "s_address"],
        },
        sql="""
select
  s.s_name,
  s.s_address
from
  supplier s
where
  s.s_suppkey in (
    select
      ps.ps_suppkey
    from
      r_partsupp ps
    where
      ps.ps_availqty > (
        select
          0.5 * sum(l.l_quantity)
        from
          r_lineitem l
        where
          l.l_partkey = ps.ps_partkey
          and l.l_suppkey = ps.ps_suppkey
      )
  )
order by
  s.s_name;
""",
    ),
    "q21": dict(
        surv={
            "r_l1": ("lineitem", "l1", ["l_orderkey", "l_suppkey"]),
        },
        base={
            "supplier": ["s_suppkey", "s_name"],
            "lineitem": ["l_orderkey", "l_suppkey", "l_receiptdate", "l_commitdate"],
        },
        sql="""
select
  s.s_name,
  count(*) as numwait
from
  supplier s,
  r_l1 l1
where
  s.s_suppkey = l1.l_suppkey
  and exists (
    select
      *
    from
      lineitem l2
    where
      l2.l_orderkey = l1.l_orderkey
      and l2.l_suppkey <> l1.l_suppkey
  )
  and not exists (
    select
      *
    from
      lineitem l3
    where
      l3.l_orderkey = l1.l_orderkey
      and l3.l_suppkey <> l1.l_suppkey
      and l3.l_receiptdate > l3.l_commitdate
  )
group by
  s.s_name
order by
  numwait desc,
  s.s_name
limit 100;
""",
    ),
    "q22": dict(
        surv={
            "r_customer": ("customer", "customer", ["c_custkey", "c_phone", "c_acctbal"]),
        },
        base={
            "orders": ["o_custkey"],
        },
        sql="""
select
  cntrycode,
  count(*) as numcust,
  sum(c_acctbal) as totacctbal
from
  (
    select
      substring(c.c_phone from 1 for 2) as cntrycode,
      c.c_acctbal
    from
      r_customer c
    where
      not exists (
        select
          *
        from
          orders o
        where
          o.o_custkey = c.c_custkey
      )
  ) as custsale
group by
  cntrycode
order by
  cntrycode;
""",
    ),
}


def rows_match(a, b, tol=1e-9):
    if len(a) != len(b):
        return False, f"row count {len(a)} != {len(b)}"
    for i, (ra, rb) in enumerate(zip(a, b)):
        if len(ra) != len(rb):
            return False, f"col count row {i}"
        for j, (va, vb) in enumerate(zip(ra, rb)):
            if va == vb:
                continue
            try:
                fa, fb = float(va), float(vb)
                if math.isclose(fa, fb, rel_tol=tol, abs_tol=tol):
                    continue
            except (TypeError, ValueError):
                pass
            return False, f"mismatch row {i} col {j}: {va!r} != {vb!r}"
    return True, "exact"


def main():
    t0 = time.time()
    os.makedirs(REM_DIR, exist_ok=True)
    os.makedirs(SQL_DIR, exist_ok=True)

    # Ensure Q9 yellow bitmap is also saved under bitmaps/q9_part_yellow.npy
    y_src = os.path.join(CACHE, "part_q9_yellow.npy")
    y_dst = os.path.join(BM_DIR, "q9_part_yellow.npy")
    if os.path.exists(y_src) and not os.path.exists(y_dst):
        np.save(y_dst, np.load(y_src).astype(bool))

    con = duckdb.connect()
    con.execute("set threads=24")
    for t in ("lineitem", "orders", "customer", "supplier", "part", "partsupp", "nation", "region"):
        files = sorted(glob.glob(os.path.join(PQ, t, "*.parquet")))
        con.execute(f"CREATE VIEW {t} AS SELECT * FROM read_parquet([{','.join(repr(f) for f in files)}]);")

    manifest = {}
    for qname, spec in REM_SPECS.items():
        qnum = int(qname[1:])
        man_q = {}
        views = []
        pin_lines = []

        # 1. Materialize survivor parquet files
        for vname, (btab, bm_tag, cols) in spec["surv"].items():
            bm_path = os.path.join(BM_DIR, f"{qname}_{bm_tag}.npy")
            bm = np.load(bm_path)
            idx = np.nonzero(bm)[0].astype(np.int64)
            out_pq = os.path.join(REM_DIR, f"{qname}_{vname}.parquet")
            con.register("_sel_idx", {"_rid": idx})
            col_list = ", ".join(cols)
            con.execute(f"""
                COPY (
                    SELECT {col_list}
                    FROM (SELECT row_number() OVER () - 1 AS _rid, {col_list} FROM {btab}) t
                    SEMI JOIN _sel_idx s ON t._rid = s._rid
                    ORDER BY t._rid
                ) TO '{out_pq}' (FORMAT PARQUET, ROW_GROUP_SIZE {RG_SIZE})
            """)
            con.unregister("_sel_idx")
            views.append((vname, [out_pq]))
            pin_lines.append(f"CALL pin_table('{out_pq}', tier='gpu', name='{vname}', cols=[{','.join(repr(c) for c in cols)}]);")
            man_q[vname] = dict(base_table=btab, bm_tag=bm_tag, bm_file=bm_path, parquet=out_pq,
                                cols=cols, n_total=int(len(bm)), n_surv=int(len(idx)))

        # 2. Unfiltered base tables still needed
        for btab, cols in spec["base"].items():
            files = sorted(glob.glob(os.path.join(PQ, btab, "*.parquet")))
            views.append((btab, files))
            # pin_table expects glob or single file path
            pin_src = files[0] if len(files) == 1 else os.path.join(PQ, btab, "*.parquet")
            pin_lines.append(f"CALL pin_table('{pin_src}', tier='gpu', name='{btab}', cols=[{','.join(repr(c) for c in cols)}]);")

        # 3. Pre-check in DuckDB CPU against orig/q<N>.sql!
        check_con = duckdb.connect()
        check_con.execute("set threads=24")
        for t in ("lineitem", "orders", "customer", "supplier", "part", "partsupp", "nation", "region"):
            files = sorted(glob.glob(os.path.join(PQ, t, "*.parquet")))
            check_con.execute(f"CREATE VIEW {t} AS SELECT * FROM read_parquet([{','.join(repr(f) for f in files)}]);")
        for vname, (btab, bm_tag, cols) in spec["surv"].items():
            out_pq = man_q[vname]["parquet"]
            check_con.execute(f"CREATE VIEW {vname} AS SELECT * FROM read_parquet(['{out_pq}']);")

        orig_sql = open(os.path.join(ORIG_QDIR, f"q{qnum}.sql")).read().strip()
        ref_rows = check_con.execute(orig_sql).fetchall()
        rem_rows = check_con.execute(spec["sql"].strip()).fetchall()
        ok, msg = rows_match(rem_rows, ref_rows, tol=1e-9)
        assert ok, f"DuckDB CPU pre-check FAILED for {qname}: {msg}"

        # 4. Write Sirius pin & cpu SQL scripts (15 iters)
        sql_clean = spec["sql"].strip()
        for mode in ("pin", "cpu"):
            out = []
            for vname, files in views:
                out.append(f"CREATE VIEW {vname} AS SELECT * FROM read_parquet([{','.join(repr(f) for f in files)}]);")
            if mode == "pin":
                out.append(".print __PIN_BEGIN__")
                out.extend(pin_lines)
                out.append(".print __PIN_END__")
            out += [".mode csv", ".timer on"]
            for i in range(1, 16):
                out += [f".print __ITER__ {i}", sql_clean if sql_clean.endswith(";") else sql_clean + ";"]
            dst = os.path.join(SQL_DIR, f"{qname}{'' if mode == 'pin' else '_cpu'}.sql")
            open(dst, "w").write("\n".join(out) + "\n")

        manifest[qname] = man_q
        print(f"{qname.upper():4s} DuckDB pre-check OK ({len(ref_rows)} rows) | "
              + ", ".join(f"{k}={v['n_surv']:,}" for k, v in man_q.items()), flush=True)

    json.dump(manifest, open(os.path.join(REM_DIR, "manifest.json"), "w"), indent=1)
    print(f"All {len(REM_SPECS)} remainder tables & SQL generated and verified in {time.time() - t0:.1f} s", flush=True)


if __name__ == "__main__":
    main()
