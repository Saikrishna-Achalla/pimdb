CREATE VIEW stream AS SELECT * FROM read_parquet(['/home/sai/cs254_project/tpch/results/sirius/sql/q19_stream.parquet']);
.print __PIN_BEGIN__
CALL pin_table('/home/sai/cs254_project/tpch/results/sirius/sql/q19_stream.parquet', tier='gpu', name='stream', cols=['brand','container','size','qty','price','disc']);
.print __PIN_END__
.mode csv
.timer on
.print __ITER__ 1
select sum(price::BIGINT * (100 - disc)) as revenue_e4 from stream where (brand = 1 and container in (25, 27, 30, 31) and qty between 1 and 11 and size between 1 and 5) or (brand = 7 and container in (16, 17, 22, 23) and qty between 10 and 20 and size between 1 and 10) or (brand = 13 and container in (9, 11, 14, 15) and qty between 20 and 30 and size between 1 and 15);
.print __ITER__ 2
select sum(price::BIGINT * (100 - disc)) as revenue_e4 from stream where (brand = 1 and container in (25, 27, 30, 31) and qty between 1 and 11 and size between 1 and 5) or (brand = 7 and container in (16, 17, 22, 23) and qty between 10 and 20 and size between 1 and 10) or (brand = 13 and container in (9, 11, 14, 15) and qty between 20 and 30 and size between 1 and 15);
.print __ITER__ 3
select sum(price::BIGINT * (100 - disc)) as revenue_e4 from stream where (brand = 1 and container in (25, 27, 30, 31) and qty between 1 and 11 and size between 1 and 5) or (brand = 7 and container in (16, 17, 22, 23) and qty between 10 and 20 and size between 1 and 10) or (brand = 13 and container in (9, 11, 14, 15) and qty between 20 and 30 and size between 1 and 15);
.print __ITER__ 4
select sum(price::BIGINT * (100 - disc)) as revenue_e4 from stream where (brand = 1 and container in (25, 27, 30, 31) and qty between 1 and 11 and size between 1 and 5) or (brand = 7 and container in (16, 17, 22, 23) and qty between 10 and 20 and size between 1 and 10) or (brand = 13 and container in (9, 11, 14, 15) and qty between 20 and 30 and size between 1 and 15);
.print __ITER__ 5
select sum(price::BIGINT * (100 - disc)) as revenue_e4 from stream where (brand = 1 and container in (25, 27, 30, 31) and qty between 1 and 11 and size between 1 and 5) or (brand = 7 and container in (16, 17, 22, 23) and qty between 10 and 20 and size between 1 and 10) or (brand = 13 and container in (9, 11, 14, 15) and qty between 20 and 30 and size between 1 and 15);
.print __ITER__ 6
select sum(price::BIGINT * (100 - disc)) as revenue_e4 from stream where (brand = 1 and container in (25, 27, 30, 31) and qty between 1 and 11 and size between 1 and 5) or (brand = 7 and container in (16, 17, 22, 23) and qty between 10 and 20 and size between 1 and 10) or (brand = 13 and container in (9, 11, 14, 15) and qty between 20 and 30 and size between 1 and 15);
.print __ITER__ 7
select sum(price::BIGINT * (100 - disc)) as revenue_e4 from stream where (brand = 1 and container in (25, 27, 30, 31) and qty between 1 and 11 and size between 1 and 5) or (brand = 7 and container in (16, 17, 22, 23) and qty between 10 and 20 and size between 1 and 10) or (brand = 13 and container in (9, 11, 14, 15) and qty between 20 and 30 and size between 1 and 15);
.print __ITER__ 8
select sum(price::BIGINT * (100 - disc)) as revenue_e4 from stream where (brand = 1 and container in (25, 27, 30, 31) and qty between 1 and 11 and size between 1 and 5) or (brand = 7 and container in (16, 17, 22, 23) and qty between 10 and 20 and size between 1 and 10) or (brand = 13 and container in (9, 11, 14, 15) and qty between 20 and 30 and size between 1 and 15);
.print __ITER__ 9
select sum(price::BIGINT * (100 - disc)) as revenue_e4 from stream where (brand = 1 and container in (25, 27, 30, 31) and qty between 1 and 11 and size between 1 and 5) or (brand = 7 and container in (16, 17, 22, 23) and qty between 10 and 20 and size between 1 and 10) or (brand = 13 and container in (9, 11, 14, 15) and qty between 20 and 30 and size between 1 and 15);
.print __ITER__ 10
select sum(price::BIGINT * (100 - disc)) as revenue_e4 from stream where (brand = 1 and container in (25, 27, 30, 31) and qty between 1 and 11 and size between 1 and 5) or (brand = 7 and container in (16, 17, 22, 23) and qty between 10 and 20 and size between 1 and 10) or (brand = 13 and container in (9, 11, 14, 15) and qty between 20 and 30 and size between 1 and 15);
.print __ITER__ 11
select sum(price::BIGINT * (100 - disc)) as revenue_e4 from stream where (brand = 1 and container in (25, 27, 30, 31) and qty between 1 and 11 and size between 1 and 5) or (brand = 7 and container in (16, 17, 22, 23) and qty between 10 and 20 and size between 1 and 10) or (brand = 13 and container in (9, 11, 14, 15) and qty between 20 and 30 and size between 1 and 15);
.print __ITER__ 12
select sum(price::BIGINT * (100 - disc)) as revenue_e4 from stream where (brand = 1 and container in (25, 27, 30, 31) and qty between 1 and 11 and size between 1 and 5) or (brand = 7 and container in (16, 17, 22, 23) and qty between 10 and 20 and size between 1 and 10) or (brand = 13 and container in (9, 11, 14, 15) and qty between 20 and 30 and size between 1 and 15);
.print __ITER__ 13
select sum(price::BIGINT * (100 - disc)) as revenue_e4 from stream where (brand = 1 and container in (25, 27, 30, 31) and qty between 1 and 11 and size between 1 and 5) or (brand = 7 and container in (16, 17, 22, 23) and qty between 10 and 20 and size between 1 and 10) or (brand = 13 and container in (9, 11, 14, 15) and qty between 20 and 30 and size between 1 and 15);
.print __ITER__ 14
select sum(price::BIGINT * (100 - disc)) as revenue_e4 from stream where (brand = 1 and container in (25, 27, 30, 31) and qty between 1 and 11 and size between 1 and 5) or (brand = 7 and container in (16, 17, 22, 23) and qty between 10 and 20 and size between 1 and 10) or (brand = 13 and container in (9, 11, 14, 15) and qty between 20 and 30 and size between 1 and 15);
.print __ITER__ 15
select sum(price::BIGINT * (100 - disc)) as revenue_e4 from stream where (brand = 1 and container in (25, 27, 30, 31) and qty between 1 and 11 and size between 1 and 5) or (brand = 7 and container in (16, 17, 22, 23) and qty between 10 and 20 and size between 1 and 10) or (brand = 13 and container in (9, 11, 14, 15) and qty between 20 and 30 and size between 1 and 15);
