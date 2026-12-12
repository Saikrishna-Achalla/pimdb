CREATE VIEW r_lineorder AS SELECT * FROM read_parquet(['/home/sai/cs254_project/ssb/full13/cache/rem/q41_r_lineorder.parquet']);
CREATE VIEW date AS SELECT * FROM read_parquet(['/home/sai/cs254_project/ssb/full13/parquet_sf10/date/part.0.parquet']);
CREATE VIEW customer AS SELECT * FROM read_parquet(['/home/sai/cs254_project/ssb/full13/parquet_sf10/customer/part.0.parquet']);
.print __PIN_BEGIN__
CALL pin_table('/home/sai/cs254_project/ssb/full13/cache/rem/q41_r_lineorder.parquet', tier='gpu', name='r_lineorder', cols=['lo_custkey','lo_orderdate','lo_revenue','lo_supplycost']);
CALL pin_table('/home/sai/cs254_project/ssb/full13/parquet_sf10/date/part.0.parquet', tier='gpu', name='date', cols=['d_datekey','d_year']);
CALL pin_table('/home/sai/cs254_project/ssb/full13/parquet_sf10/customer/part.0.parquet', tier='gpu', name='customer', cols=['c_custkey','c_nation']);
.print __PIN_END__
.mode csv
.timer on
.print __ITER__ 1
select d_year, c_nation, sum(lo_revenue - lo_supplycost) as profit
from date, customer, r_lineorder
where lo_custkey = c_custkey and lo_orderdate = d_datekey
group by d_year, c_nation order by d_year, c_nation;
.print __ITER__ 2
select d_year, c_nation, sum(lo_revenue - lo_supplycost) as profit
from date, customer, r_lineorder
where lo_custkey = c_custkey and lo_orderdate = d_datekey
group by d_year, c_nation order by d_year, c_nation;
.print __ITER__ 3
select d_year, c_nation, sum(lo_revenue - lo_supplycost) as profit
from date, customer, r_lineorder
where lo_custkey = c_custkey and lo_orderdate = d_datekey
group by d_year, c_nation order by d_year, c_nation;
.print __ITER__ 4
select d_year, c_nation, sum(lo_revenue - lo_supplycost) as profit
from date, customer, r_lineorder
where lo_custkey = c_custkey and lo_orderdate = d_datekey
group by d_year, c_nation order by d_year, c_nation;
.print __ITER__ 5
select d_year, c_nation, sum(lo_revenue - lo_supplycost) as profit
from date, customer, r_lineorder
where lo_custkey = c_custkey and lo_orderdate = d_datekey
group by d_year, c_nation order by d_year, c_nation;
.print __ITER__ 6
select d_year, c_nation, sum(lo_revenue - lo_supplycost) as profit
from date, customer, r_lineorder
where lo_custkey = c_custkey and lo_orderdate = d_datekey
group by d_year, c_nation order by d_year, c_nation;
.print __ITER__ 7
select d_year, c_nation, sum(lo_revenue - lo_supplycost) as profit
from date, customer, r_lineorder
where lo_custkey = c_custkey and lo_orderdate = d_datekey
group by d_year, c_nation order by d_year, c_nation;
.print __ITER__ 8
select d_year, c_nation, sum(lo_revenue - lo_supplycost) as profit
from date, customer, r_lineorder
where lo_custkey = c_custkey and lo_orderdate = d_datekey
group by d_year, c_nation order by d_year, c_nation;
.print __ITER__ 9
select d_year, c_nation, sum(lo_revenue - lo_supplycost) as profit
from date, customer, r_lineorder
where lo_custkey = c_custkey and lo_orderdate = d_datekey
group by d_year, c_nation order by d_year, c_nation;
.print __ITER__ 10
select d_year, c_nation, sum(lo_revenue - lo_supplycost) as profit
from date, customer, r_lineorder
where lo_custkey = c_custkey and lo_orderdate = d_datekey
group by d_year, c_nation order by d_year, c_nation;
.print __ITER__ 11
select d_year, c_nation, sum(lo_revenue - lo_supplycost) as profit
from date, customer, r_lineorder
where lo_custkey = c_custkey and lo_orderdate = d_datekey
group by d_year, c_nation order by d_year, c_nation;
.print __ITER__ 12
select d_year, c_nation, sum(lo_revenue - lo_supplycost) as profit
from date, customer, r_lineorder
where lo_custkey = c_custkey and lo_orderdate = d_datekey
group by d_year, c_nation order by d_year, c_nation;
.print __ITER__ 13
select d_year, c_nation, sum(lo_revenue - lo_supplycost) as profit
from date, customer, r_lineorder
where lo_custkey = c_custkey and lo_orderdate = d_datekey
group by d_year, c_nation order by d_year, c_nation;
.print __ITER__ 14
select d_year, c_nation, sum(lo_revenue - lo_supplycost) as profit
from date, customer, r_lineorder
where lo_custkey = c_custkey and lo_orderdate = d_datekey
group by d_year, c_nation order by d_year, c_nation;
.print __ITER__ 15
select d_year, c_nation, sum(lo_revenue - lo_supplycost) as profit
from date, customer, r_lineorder
where lo_custkey = c_custkey and lo_orderdate = d_datekey
group by d_year, c_nation order by d_year, c_nation;
