CREATE VIEW lineitem_bb AS SELECT * FROM read_parquet(['/home/sai/cs254_project/tpch/cache/sirius_sf10/li_q6_bb_rg.parquet']);
.print __PIN_BEGIN__
CALL pin_table('/home/sai/cs254_project/tpch/cache/sirius_sf10/li_q6_bb_rg.parquet', tier='gpu', name='lineitem_bb', cols=['l_extendedprice', 'l_discount', 'pim']);
.print __PIN_END__
.mode csv
.timer on
.print __ITER__ 1
select sum(l_extendedprice * l_discount) as revenue from lineitem_bb where pim = 1;
.print __ITER__ 2
select sum(l_extendedprice * l_discount) as revenue from lineitem_bb where pim = 1;
.print __ITER__ 3
select sum(l_extendedprice * l_discount) as revenue from lineitem_bb where pim = 1;
.print __ITER__ 4
select sum(l_extendedprice * l_discount) as revenue from lineitem_bb where pim = 1;
.print __ITER__ 5
select sum(l_extendedprice * l_discount) as revenue from lineitem_bb where pim = 1;
.print __ITER__ 6
select sum(l_extendedprice * l_discount) as revenue from lineitem_bb where pim = 1;
.print __ITER__ 7
select sum(l_extendedprice * l_discount) as revenue from lineitem_bb where pim = 1;
.print __ITER__ 8
select sum(l_extendedprice * l_discount) as revenue from lineitem_bb where pim = 1;
.print __ITER__ 9
select sum(l_extendedprice * l_discount) as revenue from lineitem_bb where pim = 1;
.print __ITER__ 10
select sum(l_extendedprice * l_discount) as revenue from lineitem_bb where pim = 1;
.print __ITER__ 11
select sum(l_extendedprice * l_discount) as revenue from lineitem_bb where pim = 1;
.print __ITER__ 12
select sum(l_extendedprice * l_discount) as revenue from lineitem_bb where pim = 1;
.print __ITER__ 13
select sum(l_extendedprice * l_discount) as revenue from lineitem_bb where pim = 1;
.print __ITER__ 14
select sum(l_extendedprice * l_discount) as revenue from lineitem_bb where pim = 1;
.print __ITER__ 15
select sum(l_extendedprice * l_discount) as revenue from lineitem_bb where pim = 1;
