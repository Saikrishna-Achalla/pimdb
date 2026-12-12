CREATE VIEW stream AS SELECT * FROM read_parquet(['/home/sai/cs254_project/tpch/results/sirius/sql/q12_stream.parquet']);
.print __PIN_BEGIN__
CALL pin_table('/home/sai/cs254_project/tpch/results/sirius/sql/q12_stream.parquet', tier='gpu', name='stream', cols=['shipmode','prio','ship','commit','receipt']);
.print __PIN_END__
.mode csv
.timer on
.print __ITER__ 1
select shipmode,
  sum(case when prio <= 1 then 1 else 0 end) as high_line_count,
  sum(case when prio > 1 then 1 else 0 end) as low_line_count
from stream where commit < receipt and ship < commit group by shipmode order by shipmode;
.print __ITER__ 2
select shipmode,
  sum(case when prio <= 1 then 1 else 0 end) as high_line_count,
  sum(case when prio > 1 then 1 else 0 end) as low_line_count
from stream where commit < receipt and ship < commit group by shipmode order by shipmode;
.print __ITER__ 3
select shipmode,
  sum(case when prio <= 1 then 1 else 0 end) as high_line_count,
  sum(case when prio > 1 then 1 else 0 end) as low_line_count
from stream where commit < receipt and ship < commit group by shipmode order by shipmode;
.print __ITER__ 4
select shipmode,
  sum(case when prio <= 1 then 1 else 0 end) as high_line_count,
  sum(case when prio > 1 then 1 else 0 end) as low_line_count
from stream where commit < receipt and ship < commit group by shipmode order by shipmode;
.print __ITER__ 5
select shipmode,
  sum(case when prio <= 1 then 1 else 0 end) as high_line_count,
  sum(case when prio > 1 then 1 else 0 end) as low_line_count
from stream where commit < receipt and ship < commit group by shipmode order by shipmode;
.print __ITER__ 6
select shipmode,
  sum(case when prio <= 1 then 1 else 0 end) as high_line_count,
  sum(case when prio > 1 then 1 else 0 end) as low_line_count
from stream where commit < receipt and ship < commit group by shipmode order by shipmode;
.print __ITER__ 7
select shipmode,
  sum(case when prio <= 1 then 1 else 0 end) as high_line_count,
  sum(case when prio > 1 then 1 else 0 end) as low_line_count
from stream where commit < receipt and ship < commit group by shipmode order by shipmode;
.print __ITER__ 8
select shipmode,
  sum(case when prio <= 1 then 1 else 0 end) as high_line_count,
  sum(case when prio > 1 then 1 else 0 end) as low_line_count
from stream where commit < receipt and ship < commit group by shipmode order by shipmode;
.print __ITER__ 9
select shipmode,
  sum(case when prio <= 1 then 1 else 0 end) as high_line_count,
  sum(case when prio > 1 then 1 else 0 end) as low_line_count
from stream where commit < receipt and ship < commit group by shipmode order by shipmode;
.print __ITER__ 10
select shipmode,
  sum(case when prio <= 1 then 1 else 0 end) as high_line_count,
  sum(case when prio > 1 then 1 else 0 end) as low_line_count
from stream where commit < receipt and ship < commit group by shipmode order by shipmode;
.print __ITER__ 11
select shipmode,
  sum(case when prio <= 1 then 1 else 0 end) as high_line_count,
  sum(case when prio > 1 then 1 else 0 end) as low_line_count
from stream where commit < receipt and ship < commit group by shipmode order by shipmode;
.print __ITER__ 12
select shipmode,
  sum(case when prio <= 1 then 1 else 0 end) as high_line_count,
  sum(case when prio > 1 then 1 else 0 end) as low_line_count
from stream where commit < receipt and ship < commit group by shipmode order by shipmode;
.print __ITER__ 13
select shipmode,
  sum(case when prio <= 1 then 1 else 0 end) as high_line_count,
  sum(case when prio > 1 then 1 else 0 end) as low_line_count
from stream where commit < receipt and ship < commit group by shipmode order by shipmode;
.print __ITER__ 14
select shipmode,
  sum(case when prio <= 1 then 1 else 0 end) as high_line_count,
  sum(case when prio > 1 then 1 else 0 end) as low_line_count
from stream where commit < receipt and ship < commit group by shipmode order by shipmode;
.print __ITER__ 15
select shipmode,
  sum(case when prio <= 1 then 1 else 0 end) as high_line_count,
  sum(case when prio > 1 then 1 else 0 end) as low_line_count
from stream where commit < receipt and ship < commit group by shipmode order by shipmode;
