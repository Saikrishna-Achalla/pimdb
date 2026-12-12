CREATE VIEW r_customer AS SELECT * FROM read_parquet(['/home/sai/cs254_project/tpch/full22/cache/rem/q22_r_customer.parquet']);
CREATE VIEW orders AS SELECT * FROM read_parquet(['/home/sai/cs254_project/sirius/test_datasets/tpch_parquet_sf10/orders/part.0.parquet']);
.print __PIN_BEGIN__
CALL pin_table('/home/sai/cs254_project/tpch/full22/cache/rem/q22_r_customer.parquet', tier='gpu', name='r_customer', cols=['c_custkey','c_phone','c_acctbal']);
CALL pin_table('/home/sai/cs254_project/sirius/test_datasets/tpch_parquet_sf10/orders/part.0.parquet', tier='gpu', name='orders', cols=['o_custkey']);
.print __PIN_END__
.mode csv
.timer on
.print __ITER__ 1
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
.print __ITER__ 2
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
.print __ITER__ 3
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
.print __ITER__ 4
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
.print __ITER__ 5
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
.print __ITER__ 6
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
.print __ITER__ 7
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
.print __ITER__ 8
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
.print __ITER__ 9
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
.print __ITER__ 10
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
.print __ITER__ 11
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
.print __ITER__ 12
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
.print __ITER__ 13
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
.print __ITER__ 14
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
.print __ITER__ 15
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
