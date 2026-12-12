CREATE VIEW lineitem_bb AS SELECT * FROM read_parquet(['/home/sai/cs254_project/tpch/cache/sirius_sf10/li_q14_bbn_rg.parquet']);
CREATE VIEW part AS SELECT * FROM read_parquet(['/home/sai/cs254_project/sirius/test_datasets/tpch_parquet_sf10/part/part.0.parquet']);
.mode csv
.timer on
.print __ITER__ 1
select 100.00 * sum(case when p_type like 'PROMO%' then l_extendedprice * (1 - l_discount) else 0 end)
  / sum(l_extendedprice * (1 - l_discount)) as promo_revenue from lineitem_bb, part where pim = 1 and l_partkey = p_partkey;
.print __ITER__ 2
select 100.00 * sum(case when p_type like 'PROMO%' then l_extendedprice * (1 - l_discount) else 0 end)
  / sum(l_extendedprice * (1 - l_discount)) as promo_revenue from lineitem_bb, part where pim = 1 and l_partkey = p_partkey;
.print __ITER__ 3
select 100.00 * sum(case when p_type like 'PROMO%' then l_extendedprice * (1 - l_discount) else 0 end)
  / sum(l_extendedprice * (1 - l_discount)) as promo_revenue from lineitem_bb, part where pim = 1 and l_partkey = p_partkey;
.print __ITER__ 4
select 100.00 * sum(case when p_type like 'PROMO%' then l_extendedprice * (1 - l_discount) else 0 end)
  / sum(l_extendedprice * (1 - l_discount)) as promo_revenue from lineitem_bb, part where pim = 1 and l_partkey = p_partkey;
.print __ITER__ 5
select 100.00 * sum(case when p_type like 'PROMO%' then l_extendedprice * (1 - l_discount) else 0 end)
  / sum(l_extendedprice * (1 - l_discount)) as promo_revenue from lineitem_bb, part where pim = 1 and l_partkey = p_partkey;
.print __ITER__ 6
select 100.00 * sum(case when p_type like 'PROMO%' then l_extendedprice * (1 - l_discount) else 0 end)
  / sum(l_extendedprice * (1 - l_discount)) as promo_revenue from lineitem_bb, part where pim = 1 and l_partkey = p_partkey;
.print __ITER__ 7
select 100.00 * sum(case when p_type like 'PROMO%' then l_extendedprice * (1 - l_discount) else 0 end)
  / sum(l_extendedprice * (1 - l_discount)) as promo_revenue from lineitem_bb, part where pim = 1 and l_partkey = p_partkey;
.print __ITER__ 8
select 100.00 * sum(case when p_type like 'PROMO%' then l_extendedprice * (1 - l_discount) else 0 end)
  / sum(l_extendedprice * (1 - l_discount)) as promo_revenue from lineitem_bb, part where pim = 1 and l_partkey = p_partkey;
.print __ITER__ 9
select 100.00 * sum(case when p_type like 'PROMO%' then l_extendedprice * (1 - l_discount) else 0 end)
  / sum(l_extendedprice * (1 - l_discount)) as promo_revenue from lineitem_bb, part where pim = 1 and l_partkey = p_partkey;
.print __ITER__ 10
select 100.00 * sum(case when p_type like 'PROMO%' then l_extendedprice * (1 - l_discount) else 0 end)
  / sum(l_extendedprice * (1 - l_discount)) as promo_revenue from lineitem_bb, part where pim = 1 and l_partkey = p_partkey;
.print __ITER__ 11
select 100.00 * sum(case when p_type like 'PROMO%' then l_extendedprice * (1 - l_discount) else 0 end)
  / sum(l_extendedprice * (1 - l_discount)) as promo_revenue from lineitem_bb, part where pim = 1 and l_partkey = p_partkey;
.print __ITER__ 12
select 100.00 * sum(case when p_type like 'PROMO%' then l_extendedprice * (1 - l_discount) else 0 end)
  / sum(l_extendedprice * (1 - l_discount)) as promo_revenue from lineitem_bb, part where pim = 1 and l_partkey = p_partkey;
.print __ITER__ 13
select 100.00 * sum(case when p_type like 'PROMO%' then l_extendedprice * (1 - l_discount) else 0 end)
  / sum(l_extendedprice * (1 - l_discount)) as promo_revenue from lineitem_bb, part where pim = 1 and l_partkey = p_partkey;
.print __ITER__ 14
select 100.00 * sum(case when p_type like 'PROMO%' then l_extendedprice * (1 - l_discount) else 0 end)
  / sum(l_extendedprice * (1 - l_discount)) as promo_revenue from lineitem_bb, part where pim = 1 and l_partkey = p_partkey;
.print __ITER__ 15
select 100.00 * sum(case when p_type like 'PROMO%' then l_extendedprice * (1 - l_discount) else 0 end)
  / sum(l_extendedprice * (1 - l_discount)) as promo_revenue from lineitem_bb, part where pim = 1 and l_partkey = p_partkey;
