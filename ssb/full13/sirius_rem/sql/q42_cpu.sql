CREATE VIEW r_lineorder AS SELECT * FROM read_parquet(['/home/sai/cs254_project/ssb/full13/cache/rem/q42_r_lineorder.parquet']);
CREATE VIEW date AS SELECT * FROM read_parquet(['/home/sai/cs254_project/ssb/full13/parquet_sf10/date/part.0.parquet']);
CREATE VIEW supplier AS SELECT * FROM read_parquet(['/home/sai/cs254_project/ssb/full13/parquet_sf10/supplier/part.0.parquet']);
CREATE VIEW part AS SELECT * FROM read_parquet(['/home/sai/cs254_project/ssb/full13/parquet_sf10/part/part.0.parquet']);
.mode csv
.timer on
.print __ITER__ 1
select d_year, s_nation, p_category, sum(lo_revenue - lo_supplycost) as profit
from date, supplier, part, r_lineorder
where lo_suppkey = s_suppkey and lo_partkey = p_partkey and lo_orderdate = d_datekey
group by d_year, s_nation, p_category order by d_year, s_nation, p_category;
.print __ITER__ 2
select d_year, s_nation, p_category, sum(lo_revenue - lo_supplycost) as profit
from date, supplier, part, r_lineorder
where lo_suppkey = s_suppkey and lo_partkey = p_partkey and lo_orderdate = d_datekey
group by d_year, s_nation, p_category order by d_year, s_nation, p_category;
.print __ITER__ 3
select d_year, s_nation, p_category, sum(lo_revenue - lo_supplycost) as profit
from date, supplier, part, r_lineorder
where lo_suppkey = s_suppkey and lo_partkey = p_partkey and lo_orderdate = d_datekey
group by d_year, s_nation, p_category order by d_year, s_nation, p_category;
.print __ITER__ 4
select d_year, s_nation, p_category, sum(lo_revenue - lo_supplycost) as profit
from date, supplier, part, r_lineorder
where lo_suppkey = s_suppkey and lo_partkey = p_partkey and lo_orderdate = d_datekey
group by d_year, s_nation, p_category order by d_year, s_nation, p_category;
.print __ITER__ 5
select d_year, s_nation, p_category, sum(lo_revenue - lo_supplycost) as profit
from date, supplier, part, r_lineorder
where lo_suppkey = s_suppkey and lo_partkey = p_partkey and lo_orderdate = d_datekey
group by d_year, s_nation, p_category order by d_year, s_nation, p_category;
.print __ITER__ 6
select d_year, s_nation, p_category, sum(lo_revenue - lo_supplycost) as profit
from date, supplier, part, r_lineorder
where lo_suppkey = s_suppkey and lo_partkey = p_partkey and lo_orderdate = d_datekey
group by d_year, s_nation, p_category order by d_year, s_nation, p_category;
.print __ITER__ 7
select d_year, s_nation, p_category, sum(lo_revenue - lo_supplycost) as profit
from date, supplier, part, r_lineorder
where lo_suppkey = s_suppkey and lo_partkey = p_partkey and lo_orderdate = d_datekey
group by d_year, s_nation, p_category order by d_year, s_nation, p_category;
.print __ITER__ 8
select d_year, s_nation, p_category, sum(lo_revenue - lo_supplycost) as profit
from date, supplier, part, r_lineorder
where lo_suppkey = s_suppkey and lo_partkey = p_partkey and lo_orderdate = d_datekey
group by d_year, s_nation, p_category order by d_year, s_nation, p_category;
.print __ITER__ 9
select d_year, s_nation, p_category, sum(lo_revenue - lo_supplycost) as profit
from date, supplier, part, r_lineorder
where lo_suppkey = s_suppkey and lo_partkey = p_partkey and lo_orderdate = d_datekey
group by d_year, s_nation, p_category order by d_year, s_nation, p_category;
.print __ITER__ 10
select d_year, s_nation, p_category, sum(lo_revenue - lo_supplycost) as profit
from date, supplier, part, r_lineorder
where lo_suppkey = s_suppkey and lo_partkey = p_partkey and lo_orderdate = d_datekey
group by d_year, s_nation, p_category order by d_year, s_nation, p_category;
.print __ITER__ 11
select d_year, s_nation, p_category, sum(lo_revenue - lo_supplycost) as profit
from date, supplier, part, r_lineorder
where lo_suppkey = s_suppkey and lo_partkey = p_partkey and lo_orderdate = d_datekey
group by d_year, s_nation, p_category order by d_year, s_nation, p_category;
.print __ITER__ 12
select d_year, s_nation, p_category, sum(lo_revenue - lo_supplycost) as profit
from date, supplier, part, r_lineorder
where lo_suppkey = s_suppkey and lo_partkey = p_partkey and lo_orderdate = d_datekey
group by d_year, s_nation, p_category order by d_year, s_nation, p_category;
.print __ITER__ 13
select d_year, s_nation, p_category, sum(lo_revenue - lo_supplycost) as profit
from date, supplier, part, r_lineorder
where lo_suppkey = s_suppkey and lo_partkey = p_partkey and lo_orderdate = d_datekey
group by d_year, s_nation, p_category order by d_year, s_nation, p_category;
.print __ITER__ 14
select d_year, s_nation, p_category, sum(lo_revenue - lo_supplycost) as profit
from date, supplier, part, r_lineorder
where lo_suppkey = s_suppkey and lo_partkey = p_partkey and lo_orderdate = d_datekey
group by d_year, s_nation, p_category order by d_year, s_nation, p_category;
.print __ITER__ 15
select d_year, s_nation, p_category, sum(lo_revenue - lo_supplycost) as profit
from date, supplier, part, r_lineorder
where lo_suppkey = s_suppkey and lo_partkey = p_partkey and lo_orderdate = d_datekey
group by d_year, s_nation, p_category order by d_year, s_nation, p_category;
