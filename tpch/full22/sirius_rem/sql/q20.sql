CREATE VIEW r_partsupp AS SELECT * FROM read_parquet(['/home/sai/cs254_project/tpch/full22/cache/rem/q20_r_partsupp.parquet']);
CREATE VIEW r_lineitem AS SELECT * FROM read_parquet(['/home/sai/cs254_project/tpch/full22/cache/rem/q20_r_lineitem.parquet']);
CREATE VIEW supplier AS SELECT * FROM read_parquet(['/home/sai/cs254_project/sirius/test_datasets/tpch_parquet_sf10/supplier/part.0.parquet']);
.print __PIN_BEGIN__
CALL pin_table('/home/sai/cs254_project/tpch/full22/cache/rem/q20_r_partsupp.parquet', tier='gpu', name='r_partsupp', cols=['ps_partkey','ps_suppkey','ps_availqty']);
CALL pin_table('/home/sai/cs254_project/tpch/full22/cache/rem/q20_r_lineitem.parquet', tier='gpu', name='r_lineitem', cols=['l_partkey','l_suppkey','l_quantity']);
CALL pin_table('/home/sai/cs254_project/sirius/test_datasets/tpch_parquet_sf10/supplier/part.0.parquet', tier='gpu', name='supplier', cols=['s_suppkey','s_name','s_address']);
.print __PIN_END__
.mode csv
.timer on
.print __ITER__ 1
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
.print __ITER__ 2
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
.print __ITER__ 3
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
.print __ITER__ 4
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
.print __ITER__ 5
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
.print __ITER__ 6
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
.print __ITER__ 7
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
.print __ITER__ 8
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
.print __ITER__ 9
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
.print __ITER__ 10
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
.print __ITER__ 11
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
.print __ITER__ 12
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
.print __ITER__ 13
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
.print __ITER__ 14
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
.print __ITER__ 15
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
