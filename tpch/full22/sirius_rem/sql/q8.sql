CREATE VIEW r_part AS SELECT * FROM read_parquet(['/home/sai/cs254_project/tpch/full22/cache/rem/q8_r_part.parquet']);
CREATE VIEW r_orders AS SELECT * FROM read_parquet(['/home/sai/cs254_project/tpch/full22/cache/rem/q8_r_orders.parquet']);
CREATE VIEW r_lineitem AS SELECT * FROM read_parquet(['/home/sai/cs254_project/tpch/full22/cache/rem/q8_r_lineitem.parquet']);
CREATE VIEW supplier AS SELECT * FROM read_parquet(['/home/sai/cs254_project/sirius/test_datasets/tpch_parquet_sf10/supplier/part.0.parquet']);
CREATE VIEW nation AS SELECT * FROM read_parquet(['/home/sai/cs254_project/sirius/test_datasets/tpch_parquet_sf10/nation/part.0.parquet']);
.print __PIN_BEGIN__
CALL pin_table('/home/sai/cs254_project/tpch/full22/cache/rem/q8_r_part.parquet', tier='gpu', name='r_part', cols=['p_partkey']);
CALL pin_table('/home/sai/cs254_project/tpch/full22/cache/rem/q8_r_orders.parquet', tier='gpu', name='r_orders', cols=['o_orderkey','o_orderdate']);
CALL pin_table('/home/sai/cs254_project/tpch/full22/cache/rem/q8_r_lineitem.parquet', tier='gpu', name='r_lineitem', cols=['l_partkey','l_suppkey','l_orderkey','l_extendedprice','l_discount']);
CALL pin_table('/home/sai/cs254_project/sirius/test_datasets/tpch_parquet_sf10/supplier/part.0.parquet', tier='gpu', name='supplier', cols=['s_suppkey','s_nationkey']);
CALL pin_table('/home/sai/cs254_project/sirius/test_datasets/tpch_parquet_sf10/nation/part.0.parquet', tier='gpu', name='nation', cols=['n_nationkey','n_name']);
.print __PIN_END__
.mode csv
.timer on
.print __ITER__ 1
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
.print __ITER__ 2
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
.print __ITER__ 3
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
.print __ITER__ 4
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
.print __ITER__ 5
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
.print __ITER__ 6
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
.print __ITER__ 7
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
.print __ITER__ 8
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
.print __ITER__ 9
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
.print __ITER__ 10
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
.print __ITER__ 11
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
.print __ITER__ 12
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
.print __ITER__ 13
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
.print __ITER__ 14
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
.print __ITER__ 15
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
