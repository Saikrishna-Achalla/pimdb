CREATE VIEW r_partsupp AS SELECT * FROM read_parquet(['/home/sai/cs254_project/tpch/full22/cache/rem/q11_r_partsupp.parquet']);
.print __PIN_BEGIN__
CALL pin_table('/home/sai/cs254_project/tpch/full22/cache/rem/q11_r_partsupp.parquet', tier='gpu', name='r_partsupp', cols=['ps_partkey','ps_supplycost','ps_availqty']);
.print __PIN_END__
.mode csv
.timer on
.print __ITER__ 1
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
.print __ITER__ 2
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
.print __ITER__ 3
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
.print __ITER__ 4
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
.print __ITER__ 5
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
.print __ITER__ 6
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
.print __ITER__ 7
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
.print __ITER__ 8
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
.print __ITER__ 9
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
.print __ITER__ 10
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
.print __ITER__ 11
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
.print __ITER__ 12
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
.print __ITER__ 13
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
.print __ITER__ 14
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
.print __ITER__ 15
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
