CREATE VIEW partials AS SELECT * FROM read_parquet(['/home/sai/cs254_project/tpch/results/sirius/sql/q6_partials.parquet']);
.print __PIN_BEGIN__
CALL pin_table('/home/sai/cs254_project/tpch/results/sirius/sql/q6_partials.parquet', tier='gpu', name='partials', cols=['rev']);
.print __PIN_END__
.mode csv
.timer on
.shell sleep 0.3
.print __ITER__ 1
select sum(rev) as revenue_e4 from partials;
.shell sleep 0.3
.print __ITER__ 2
select sum(rev) as revenue_e4 from partials;
.shell sleep 0.3
.print __ITER__ 3
select sum(rev) as revenue_e4 from partials;
.shell sleep 0.3
.print __ITER__ 4
select sum(rev) as revenue_e4 from partials;
.shell sleep 0.3
.print __ITER__ 5
select sum(rev) as revenue_e4 from partials;
.shell sleep 0.3
.print __ITER__ 6
select sum(rev) as revenue_e4 from partials;
.shell sleep 0.3
.print __ITER__ 7
select sum(rev) as revenue_e4 from partials;
.shell sleep 0.3
.print __ITER__ 8
select sum(rev) as revenue_e4 from partials;
.shell sleep 0.3
.print __ITER__ 9
select sum(rev) as revenue_e4 from partials;
.shell sleep 0.3
.print __ITER__ 10
select sum(rev) as revenue_e4 from partials;
.shell sleep 0.3
.print __ITER__ 11
select sum(rev) as revenue_e4 from partials;
.shell sleep 0.3
.print __ITER__ 12
select sum(rev) as revenue_e4 from partials;
.shell sleep 0.3
.print __ITER__ 13
select sum(rev) as revenue_e4 from partials;
.shell sleep 0.3
.print __ITER__ 14
select sum(rev) as revenue_e4 from partials;
.shell sleep 0.3
.print __ITER__ 15
select sum(rev) as revenue_e4 from partials;
