CREATE VIEW r_customer AS SELECT * FROM read_parquet(['/home/sai/cs254_project/tpch/full22/cache/rem/q22_r_customer.parquet']);
CREATE VIEW orders AS SELECT * FROM read_parquet(['/home/sai/cs254_project/sirius/test_datasets/tpch_parquet_sf10/orders/part.0.parquet']);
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
