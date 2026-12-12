CREATE VIEW lineitem_la AS SELECT * FROM read_parquet(['/home/sai/cs254_project/tpch/cache/sirius_sf10/li_q19_la.parquet']);
.print __PIN_BEGIN__
CALL pin_table('/home/sai/cs254_project/tpch/cache/sirius_sf10/li_q19_la.parquet', tier='gpu', name='lineitem_la', cols=['l_extendedprice', 'l_discount', 'c', 'g1', 'g2', 'g3']);
.print __PIN_END__
.mode csv
.timer on
.print __ITER__ 1
select sum(l_extendedprice * (1 - l_discount)) as revenue from lineitem_la
where c = 1 and (g1 = 1 or g2 = 1 or g3 = 1);
.print __ITER__ 2
select sum(l_extendedprice * (1 - l_discount)) as revenue from lineitem_la
where c = 1 and (g1 = 1 or g2 = 1 or g3 = 1);
.print __ITER__ 3
select sum(l_extendedprice * (1 - l_discount)) as revenue from lineitem_la
where c = 1 and (g1 = 1 or g2 = 1 or g3 = 1);
.print __ITER__ 4
select sum(l_extendedprice * (1 - l_discount)) as revenue from lineitem_la
where c = 1 and (g1 = 1 or g2 = 1 or g3 = 1);
.print __ITER__ 5
select sum(l_extendedprice * (1 - l_discount)) as revenue from lineitem_la
where c = 1 and (g1 = 1 or g2 = 1 or g3 = 1);
.print __ITER__ 6
select sum(l_extendedprice * (1 - l_discount)) as revenue from lineitem_la
where c = 1 and (g1 = 1 or g2 = 1 or g3 = 1);
.print __ITER__ 7
select sum(l_extendedprice * (1 - l_discount)) as revenue from lineitem_la
where c = 1 and (g1 = 1 or g2 = 1 or g3 = 1);
.print __ITER__ 8
select sum(l_extendedprice * (1 - l_discount)) as revenue from lineitem_la
where c = 1 and (g1 = 1 or g2 = 1 or g3 = 1);
.print __ITER__ 9
select sum(l_extendedprice * (1 - l_discount)) as revenue from lineitem_la
where c = 1 and (g1 = 1 or g2 = 1 or g3 = 1);
.print __ITER__ 10
select sum(l_extendedprice * (1 - l_discount)) as revenue from lineitem_la
where c = 1 and (g1 = 1 or g2 = 1 or g3 = 1);
.print __ITER__ 11
select sum(l_extendedprice * (1 - l_discount)) as revenue from lineitem_la
where c = 1 and (g1 = 1 or g2 = 1 or g3 = 1);
.print __ITER__ 12
select sum(l_extendedprice * (1 - l_discount)) as revenue from lineitem_la
where c = 1 and (g1 = 1 or g2 = 1 or g3 = 1);
.print __ITER__ 13
select sum(l_extendedprice * (1 - l_discount)) as revenue from lineitem_la
where c = 1 and (g1 = 1 or g2 = 1 or g3 = 1);
.print __ITER__ 14
select sum(l_extendedprice * (1 - l_discount)) as revenue from lineitem_la
where c = 1 and (g1 = 1 or g2 = 1 or g3 = 1);
.print __ITER__ 15
select sum(l_extendedprice * (1 - l_discount)) as revenue from lineitem_la
where c = 1 and (g1 = 1 or g2 = 1 or g3 = 1);
