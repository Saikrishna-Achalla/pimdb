CREATE VIEW partials AS SELECT * FROM read_parquet(['/home/sai/cs254_project/tpch/results/sirius/sql/q6_partials.parquet']);
.mode csv
.timer on
.print __ITER__ 1
select sum(rev) as revenue_e4 from partials;
.print __ITER__ 2
select sum(rev) as revenue_e4 from partials;
.print __ITER__ 3
select sum(rev) as revenue_e4 from partials;
.print __ITER__ 4
select sum(rev) as revenue_e4 from partials;
.print __ITER__ 5
select sum(rev) as revenue_e4 from partials;
.print __ITER__ 6
select sum(rev) as revenue_e4 from partials;
.print __ITER__ 7
select sum(rev) as revenue_e4 from partials;
.print __ITER__ 8
select sum(rev) as revenue_e4 from partials;
.print __ITER__ 9
select sum(rev) as revenue_e4 from partials;
.print __ITER__ 10
select sum(rev) as revenue_e4 from partials;
.print __ITER__ 11
select sum(rev) as revenue_e4 from partials;
.print __ITER__ 12
select sum(rev) as revenue_e4 from partials;
.print __ITER__ 13
select sum(rev) as revenue_e4 from partials;
.print __ITER__ 14
select sum(rev) as revenue_e4 from partials;
.print __ITER__ 15
select sum(rev) as revenue_e4 from partials;
