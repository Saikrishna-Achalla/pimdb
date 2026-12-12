CREATE VIEW r_lineorder AS SELECT * FROM read_parquet(['/home/sai/cs254_project/ssb/full13/cache/rem/q23_r_lineorder.parquet']);
CREATE VIEW date AS SELECT * FROM read_parquet(['/home/sai/cs254_project/ssb/full13/parquet_sf10/date/part.0.parquet']);
CREATE VIEW part AS SELECT * FROM read_parquet(['/home/sai/cs254_project/ssb/full13/parquet_sf10/part/part.0.parquet']);
.print __PIN_BEGIN__
CALL pin_table('/home/sai/cs254_project/ssb/full13/cache/rem/q23_r_lineorder.parquet', tier='gpu', name='r_lineorder', cols=['lo_orderdate','lo_partkey','lo_revenue']);
CALL pin_table('/home/sai/cs254_project/ssb/full13/parquet_sf10/date/part.0.parquet', tier='gpu', name='date', cols=['d_datekey','d_year']);
CALL pin_table('/home/sai/cs254_project/ssb/full13/parquet_sf10/part/part.0.parquet', tier='gpu', name='part', cols=['p_partkey','p_brand1']);
.print __PIN_END__
.mode csv
.timer on
.print __ITER__ 1
select sum(lo_revenue) as revenue, d_year, p_brand1
from r_lineorder, date, part
where lo_orderdate = d_datekey and lo_partkey = p_partkey
group by d_year, p_brand1 order by d_year, p_brand1;
.print __ITER__ 2
select sum(lo_revenue) as revenue, d_year, p_brand1
from r_lineorder, date, part
where lo_orderdate = d_datekey and lo_partkey = p_partkey
group by d_year, p_brand1 order by d_year, p_brand1;
.print __ITER__ 3
select sum(lo_revenue) as revenue, d_year, p_brand1
from r_lineorder, date, part
where lo_orderdate = d_datekey and lo_partkey = p_partkey
group by d_year, p_brand1 order by d_year, p_brand1;
.print __ITER__ 4
select sum(lo_revenue) as revenue, d_year, p_brand1
from r_lineorder, date, part
where lo_orderdate = d_datekey and lo_partkey = p_partkey
group by d_year, p_brand1 order by d_year, p_brand1;
.print __ITER__ 5
select sum(lo_revenue) as revenue, d_year, p_brand1
from r_lineorder, date, part
where lo_orderdate = d_datekey and lo_partkey = p_partkey
group by d_year, p_brand1 order by d_year, p_brand1;
.print __ITER__ 6
select sum(lo_revenue) as revenue, d_year, p_brand1
from r_lineorder, date, part
where lo_orderdate = d_datekey and lo_partkey = p_partkey
group by d_year, p_brand1 order by d_year, p_brand1;
.print __ITER__ 7
select sum(lo_revenue) as revenue, d_year, p_brand1
from r_lineorder, date, part
where lo_orderdate = d_datekey and lo_partkey = p_partkey
group by d_year, p_brand1 order by d_year, p_brand1;
.print __ITER__ 8
select sum(lo_revenue) as revenue, d_year, p_brand1
from r_lineorder, date, part
where lo_orderdate = d_datekey and lo_partkey = p_partkey
group by d_year, p_brand1 order by d_year, p_brand1;
.print __ITER__ 9
select sum(lo_revenue) as revenue, d_year, p_brand1
from r_lineorder, date, part
where lo_orderdate = d_datekey and lo_partkey = p_partkey
group by d_year, p_brand1 order by d_year, p_brand1;
.print __ITER__ 10
select sum(lo_revenue) as revenue, d_year, p_brand1
from r_lineorder, date, part
where lo_orderdate = d_datekey and lo_partkey = p_partkey
group by d_year, p_brand1 order by d_year, p_brand1;
.print __ITER__ 11
select sum(lo_revenue) as revenue, d_year, p_brand1
from r_lineorder, date, part
where lo_orderdate = d_datekey and lo_partkey = p_partkey
group by d_year, p_brand1 order by d_year, p_brand1;
.print __ITER__ 12
select sum(lo_revenue) as revenue, d_year, p_brand1
from r_lineorder, date, part
where lo_orderdate = d_datekey and lo_partkey = p_partkey
group by d_year, p_brand1 order by d_year, p_brand1;
.print __ITER__ 13
select sum(lo_revenue) as revenue, d_year, p_brand1
from r_lineorder, date, part
where lo_orderdate = d_datekey and lo_partkey = p_partkey
group by d_year, p_brand1 order by d_year, p_brand1;
.print __ITER__ 14
select sum(lo_revenue) as revenue, d_year, p_brand1
from r_lineorder, date, part
where lo_orderdate = d_datekey and lo_partkey = p_partkey
group by d_year, p_brand1 order by d_year, p_brand1;
.print __ITER__ 15
select sum(lo_revenue) as revenue, d_year, p_brand1
from r_lineorder, date, part
where lo_orderdate = d_datekey and lo_partkey = p_partkey
group by d_year, p_brand1 order by d_year, p_brand1;
