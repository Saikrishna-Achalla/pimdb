CREATE VIEW r_lineitem AS SELECT * FROM read_parquet(['/home/sai/cs254_project/tpch/full22/cache/rem/q12_r_lineitem.parquet']);
CREATE VIEW orders AS SELECT * FROM read_parquet(['/home/sai/cs254_project/sirius/test_datasets/tpch_parquet_sf10/orders/part.0.parquet']);
.print __PIN_BEGIN__
CALL pin_table('/home/sai/cs254_project/tpch/full22/cache/rem/q12_r_lineitem.parquet', tier='gpu', name='r_lineitem', cols=['l_orderkey','l_shipmode','l_shipdate','l_commitdate']);
CALL pin_table('/home/sai/cs254_project/sirius/test_datasets/tpch_parquet_sf10/orders/part.0.parquet', tier='gpu', name='orders', cols=['o_orderkey','o_orderpriority']);
.print __PIN_END__
.mode csv
.timer on
.print __ITER__ 1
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
.print __ITER__ 2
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
.print __ITER__ 3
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
.print __ITER__ 4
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
.print __ITER__ 5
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
.print __ITER__ 6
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
.print __ITER__ 7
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
.print __ITER__ 8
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
.print __ITER__ 9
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
.print __ITER__ 10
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
.print __ITER__ 11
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
.print __ITER__ 12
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
.print __ITER__ 13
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
.print __ITER__ 14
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
.print __ITER__ 15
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
