CREATE VIEW r_part AS SELECT * FROM read_parquet(['/home/sai/cs254_project/tpch/full22/cache/rem/q2_r_part.parquet']);
CREATE VIEW r_partsupp AS SELECT * FROM read_parquet(['/home/sai/cs254_project/tpch/full22/cache/rem/q2_r_partsupp.parquet']);
CREATE VIEW supplier AS SELECT * FROM read_parquet(['/home/sai/cs254_project/sirius/test_datasets/tpch_parquet_sf10/supplier/part.0.parquet']);
CREATE VIEW nation AS SELECT * FROM read_parquet(['/home/sai/cs254_project/sirius/test_datasets/tpch_parquet_sf10/nation/part.0.parquet']);
.print __PIN_BEGIN__
CALL pin_table('/home/sai/cs254_project/tpch/full22/cache/rem/q2_r_part.parquet', tier='gpu', name='r_part', cols=['p_partkey','p_mfgr']);
CALL pin_table('/home/sai/cs254_project/tpch/full22/cache/rem/q2_r_partsupp.parquet', tier='gpu', name='r_partsupp', cols=['ps_partkey','ps_suppkey','ps_supplycost']);
CALL pin_table('/home/sai/cs254_project/sirius/test_datasets/tpch_parquet_sf10/supplier/part.0.parquet', tier='gpu', name='supplier', cols=['s_suppkey','s_acctbal','s_name','s_nationkey','s_address','s_phone','s_comment']);
CALL pin_table('/home/sai/cs254_project/sirius/test_datasets/tpch_parquet_sf10/nation/part.0.parquet', tier='gpu', name='nation', cols=['n_nationkey','n_name']);
.print __PIN_END__
.mode csv
.timer on
.print __ITER__ 1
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
.print __ITER__ 2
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
.print __ITER__ 3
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
.print __ITER__ 4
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
.print __ITER__ 5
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
.print __ITER__ 6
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
.print __ITER__ 7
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
.print __ITER__ 8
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
.print __ITER__ 9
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
.print __ITER__ 10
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
.print __ITER__ 11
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
.print __ITER__ 12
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
.print __ITER__ 13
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
.print __ITER__ 14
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
.print __ITER__ 15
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
