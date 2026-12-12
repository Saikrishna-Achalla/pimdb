CREATE VIEW lineitem_la AS SELECT * FROM read_parquet(['/home/sai/cs254_project/tpch/cache/sirius_sf10/li_q12_la.parquet']);
.print __PIN_BEGIN__
CALL pin_table('/home/sai/cs254_project/tpch/cache/sirius_sf10/li_q12_la.parquet', tier='gpu', name='lineitem_la', cols=['l_commitdate', 'l_receiptdate', 'l_shipdate', 'sel', 'm', 'h']);
.print __PIN_END__
.mode csv
.timer on
.print __ITER__ 1
select m, sum(case when h = 1 then 1 else 0 end) as high_line_count,
  sum(case when h = 0 then 1 else 0 end) as low_line_count
from lineitem_la where sel = 1 and l_commitdate < l_receiptdate and l_shipdate < l_commitdate
group by m order by m desc;
.print __ITER__ 2
select m, sum(case when h = 1 then 1 else 0 end) as high_line_count,
  sum(case when h = 0 then 1 else 0 end) as low_line_count
from lineitem_la where sel = 1 and l_commitdate < l_receiptdate and l_shipdate < l_commitdate
group by m order by m desc;
.print __ITER__ 3
select m, sum(case when h = 1 then 1 else 0 end) as high_line_count,
  sum(case when h = 0 then 1 else 0 end) as low_line_count
from lineitem_la where sel = 1 and l_commitdate < l_receiptdate and l_shipdate < l_commitdate
group by m order by m desc;
.print __ITER__ 4
select m, sum(case when h = 1 then 1 else 0 end) as high_line_count,
  sum(case when h = 0 then 1 else 0 end) as low_line_count
from lineitem_la where sel = 1 and l_commitdate < l_receiptdate and l_shipdate < l_commitdate
group by m order by m desc;
.print __ITER__ 5
select m, sum(case when h = 1 then 1 else 0 end) as high_line_count,
  sum(case when h = 0 then 1 else 0 end) as low_line_count
from lineitem_la where sel = 1 and l_commitdate < l_receiptdate and l_shipdate < l_commitdate
group by m order by m desc;
.print __ITER__ 6
select m, sum(case when h = 1 then 1 else 0 end) as high_line_count,
  sum(case when h = 0 then 1 else 0 end) as low_line_count
from lineitem_la where sel = 1 and l_commitdate < l_receiptdate and l_shipdate < l_commitdate
group by m order by m desc;
.print __ITER__ 7
select m, sum(case when h = 1 then 1 else 0 end) as high_line_count,
  sum(case when h = 0 then 1 else 0 end) as low_line_count
from lineitem_la where sel = 1 and l_commitdate < l_receiptdate and l_shipdate < l_commitdate
group by m order by m desc;
.print __ITER__ 8
select m, sum(case when h = 1 then 1 else 0 end) as high_line_count,
  sum(case when h = 0 then 1 else 0 end) as low_line_count
from lineitem_la where sel = 1 and l_commitdate < l_receiptdate and l_shipdate < l_commitdate
group by m order by m desc;
.print __ITER__ 9
select m, sum(case when h = 1 then 1 else 0 end) as high_line_count,
  sum(case when h = 0 then 1 else 0 end) as low_line_count
from lineitem_la where sel = 1 and l_commitdate < l_receiptdate and l_shipdate < l_commitdate
group by m order by m desc;
.print __ITER__ 10
select m, sum(case when h = 1 then 1 else 0 end) as high_line_count,
  sum(case when h = 0 then 1 else 0 end) as low_line_count
from lineitem_la where sel = 1 and l_commitdate < l_receiptdate and l_shipdate < l_commitdate
group by m order by m desc;
.print __ITER__ 11
select m, sum(case when h = 1 then 1 else 0 end) as high_line_count,
  sum(case when h = 0 then 1 else 0 end) as low_line_count
from lineitem_la where sel = 1 and l_commitdate < l_receiptdate and l_shipdate < l_commitdate
group by m order by m desc;
.print __ITER__ 12
select m, sum(case when h = 1 then 1 else 0 end) as high_line_count,
  sum(case when h = 0 then 1 else 0 end) as low_line_count
from lineitem_la where sel = 1 and l_commitdate < l_receiptdate and l_shipdate < l_commitdate
group by m order by m desc;
.print __ITER__ 13
select m, sum(case when h = 1 then 1 else 0 end) as high_line_count,
  sum(case when h = 0 then 1 else 0 end) as low_line_count
from lineitem_la where sel = 1 and l_commitdate < l_receiptdate and l_shipdate < l_commitdate
group by m order by m desc;
.print __ITER__ 14
select m, sum(case when h = 1 then 1 else 0 end) as high_line_count,
  sum(case when h = 0 then 1 else 0 end) as low_line_count
from lineitem_la where sel = 1 and l_commitdate < l_receiptdate and l_shipdate < l_commitdate
group by m order by m desc;
.print __ITER__ 15
select m, sum(case when h = 1 then 1 else 0 end) as high_line_count,
  sum(case when h = 0 then 1 else 0 end) as low_line_count
from lineitem_la where sel = 1 and l_commitdate < l_receiptdate and l_shipdate < l_commitdate
group by m order by m desc;
