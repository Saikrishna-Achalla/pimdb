CREATE VIEW r_orders AS SELECT * FROM read_parquet(['/home/sai/cs254_project/tpch/full22/cache/rem/q3_r_orders.parquet']);
CREATE VIEW r_lineitem AS SELECT * FROM read_parquet(['/home/sai/cs254_project/tpch/full22/cache/rem/q3_r_lineitem.parquet']);
.print __PIN_BEGIN__
CALL pin_table('/home/sai/cs254_project/tpch/full22/cache/rem/q3_r_orders.parquet', tier='gpu', name='r_orders', cols=['o_orderkey','o_orderdate','o_shippriority']);
CALL pin_table('/home/sai/cs254_project/tpch/full22/cache/rem/q3_r_lineitem.parquet', tier='gpu', name='r_lineitem', cols=['l_orderkey','l_extendedprice','l_discount']);
.print __PIN_END__
.mode csv
.timer on
.print __ITER__ 1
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
.print __ITER__ 2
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
.print __ITER__ 3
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
.print __ITER__ 4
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
.print __ITER__ 5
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
.print __ITER__ 6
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
.print __ITER__ 7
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
.print __ITER__ 8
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
.print __ITER__ 9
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
.print __ITER__ 10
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
.print __ITER__ 11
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
.print __ITER__ 12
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
.print __ITER__ 13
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
.print __ITER__ 14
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
.print __ITER__ 15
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
