CREATE VIEW stream AS SELECT * FROM read_parquet(['/home/sai/cs254_project/tpch/results/sirius/sql/q14_stream.parquet']);
.print __PIN_BEGIN__
CALL pin_table('/home/sai/cs254_project/tpch/results/sirius/sql/q14_stream.parquet', tier='gpu', name='stream', cols=['ptype','price','disc']);
.print __PIN_END__
.mode csv
.timer on
.shell sleep 0.3
.print __ITER__ 1
select 100.00 * sum(case when ptype between -53 and -29 then price::BIGINT * (100 - disc) else 0 end) / sum(price::BIGINT * (100 - disc)) as promo_revenue from stream;
.shell sleep 0.3
.print __ITER__ 2
select 100.00 * sum(case when ptype between -53 and -29 then price::BIGINT * (100 - disc) else 0 end) / sum(price::BIGINT * (100 - disc)) as promo_revenue from stream;
.shell sleep 0.3
.print __ITER__ 3
select 100.00 * sum(case when ptype between -53 and -29 then price::BIGINT * (100 - disc) else 0 end) / sum(price::BIGINT * (100 - disc)) as promo_revenue from stream;
.shell sleep 0.3
.print __ITER__ 4
select 100.00 * sum(case when ptype between -53 and -29 then price::BIGINT * (100 - disc) else 0 end) / sum(price::BIGINT * (100 - disc)) as promo_revenue from stream;
.shell sleep 0.3
.print __ITER__ 5
select 100.00 * sum(case when ptype between -53 and -29 then price::BIGINT * (100 - disc) else 0 end) / sum(price::BIGINT * (100 - disc)) as promo_revenue from stream;
.shell sleep 0.3
.print __ITER__ 6
select 100.00 * sum(case when ptype between -53 and -29 then price::BIGINT * (100 - disc) else 0 end) / sum(price::BIGINT * (100 - disc)) as promo_revenue from stream;
.shell sleep 0.3
.print __ITER__ 7
select 100.00 * sum(case when ptype between -53 and -29 then price::BIGINT * (100 - disc) else 0 end) / sum(price::BIGINT * (100 - disc)) as promo_revenue from stream;
.shell sleep 0.3
.print __ITER__ 8
select 100.00 * sum(case when ptype between -53 and -29 then price::BIGINT * (100 - disc) else 0 end) / sum(price::BIGINT * (100 - disc)) as promo_revenue from stream;
.shell sleep 0.3
.print __ITER__ 9
select 100.00 * sum(case when ptype between -53 and -29 then price::BIGINT * (100 - disc) else 0 end) / sum(price::BIGINT * (100 - disc)) as promo_revenue from stream;
.shell sleep 0.3
.print __ITER__ 10
select 100.00 * sum(case when ptype between -53 and -29 then price::BIGINT * (100 - disc) else 0 end) / sum(price::BIGINT * (100 - disc)) as promo_revenue from stream;
.shell sleep 0.3
.print __ITER__ 11
select 100.00 * sum(case when ptype between -53 and -29 then price::BIGINT * (100 - disc) else 0 end) / sum(price::BIGINT * (100 - disc)) as promo_revenue from stream;
.shell sleep 0.3
.print __ITER__ 12
select 100.00 * sum(case when ptype between -53 and -29 then price::BIGINT * (100 - disc) else 0 end) / sum(price::BIGINT * (100 - disc)) as promo_revenue from stream;
.shell sleep 0.3
.print __ITER__ 13
select 100.00 * sum(case when ptype between -53 and -29 then price::BIGINT * (100 - disc) else 0 end) / sum(price::BIGINT * (100 - disc)) as promo_revenue from stream;
.shell sleep 0.3
.print __ITER__ 14
select 100.00 * sum(case when ptype between -53 and -29 then price::BIGINT * (100 - disc) else 0 end) / sum(price::BIGINT * (100 - disc)) as promo_revenue from stream;
.shell sleep 0.3
.print __ITER__ 15
select 100.00 * sum(case when ptype between -53 and -29 then price::BIGINT * (100 - disc) else 0 end) / sum(price::BIGINT * (100 - disc)) as promo_revenue from stream;
