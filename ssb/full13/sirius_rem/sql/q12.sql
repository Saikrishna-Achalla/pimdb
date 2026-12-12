CREATE VIEW r_lineorder AS SELECT * FROM read_parquet(['/home/sai/cs254_project/ssb/full13/cache/rem/q12_r_lineorder.parquet']);
.print __PIN_BEGIN__
CALL pin_table('/home/sai/cs254_project/ssb/full13/cache/rem/q12_r_lineorder.parquet', tier='gpu', name='r_lineorder', cols=['lo_extendedprice','lo_discount']);
.print __PIN_END__
.mode csv
.timer on
.print __ITER__ 1
select sum(lo_extendedprice * lo_discount) as revenue from r_lineorder;
.print __ITER__ 2
select sum(lo_extendedprice * lo_discount) as revenue from r_lineorder;
.print __ITER__ 3
select sum(lo_extendedprice * lo_discount) as revenue from r_lineorder;
.print __ITER__ 4
select sum(lo_extendedprice * lo_discount) as revenue from r_lineorder;
.print __ITER__ 5
select sum(lo_extendedprice * lo_discount) as revenue from r_lineorder;
.print __ITER__ 6
select sum(lo_extendedprice * lo_discount) as revenue from r_lineorder;
.print __ITER__ 7
select sum(lo_extendedprice * lo_discount) as revenue from r_lineorder;
.print __ITER__ 8
select sum(lo_extendedprice * lo_discount) as revenue from r_lineorder;
.print __ITER__ 9
select sum(lo_extendedprice * lo_discount) as revenue from r_lineorder;
.print __ITER__ 10
select sum(lo_extendedprice * lo_discount) as revenue from r_lineorder;
.print __ITER__ 11
select sum(lo_extendedprice * lo_discount) as revenue from r_lineorder;
.print __ITER__ 12
select sum(lo_extendedprice * lo_discount) as revenue from r_lineorder;
.print __ITER__ 13
select sum(lo_extendedprice * lo_discount) as revenue from r_lineorder;
.print __ITER__ 14
select sum(lo_extendedprice * lo_discount) as revenue from r_lineorder;
.print __ITER__ 15
select sum(lo_extendedprice * lo_discount) as revenue from r_lineorder;
