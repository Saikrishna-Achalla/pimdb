CREATE VIEW r_orders AS SELECT * FROM read_parquet(['/home/sai/cs254_project/tpch/full22/cache/rem/q4_r_orders.parquet']);
CREATE VIEW r_lineitem AS SELECT * FROM read_parquet(['/home/sai/cs254_project/tpch/full22/cache/rem/q4_r_lineitem.parquet']);
.mode csv
.timer on
.print __ITER__ 1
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
.print __ITER__ 2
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
.print __ITER__ 3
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
.print __ITER__ 4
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
.print __ITER__ 5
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
.print __ITER__ 6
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
.print __ITER__ 7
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
.print __ITER__ 8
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
.print __ITER__ 9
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
.print __ITER__ 10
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
.print __ITER__ 11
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
.print __ITER__ 12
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
.print __ITER__ 13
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
.print __ITER__ 14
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
.print __ITER__ 15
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
