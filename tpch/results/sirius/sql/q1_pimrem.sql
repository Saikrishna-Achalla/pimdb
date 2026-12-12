CREATE VIEW partials AS SELECT * FROM read_parquet(['/home/sai/cs254_project/tpch/results/sirius/sql/q1_partials.parquet']);
.print __PIN_BEGIN__
CALL pin_table('/home/sai/cs254_project/tpch/results/sirius/sql/q1_partials.parquet', tier='gpu', name='partials', cols=['rf','ls','sq','sp','sdp','sch','sd','cnt']);
.print __PIN_END__
.mode csv
.timer on
.print __ITER__ 1
select rf as l_returnflag, ls as l_linestatus, sum(sq) as sum_qty, sum(sp) as sum_base_price_e2,
  sum(sdp) as sum_disc_price_e4, sum(sch) as sum_charge_e6, sum(sq) / sum(cnt) as avg_qty,
  sum(sp) / sum(cnt) / 100 as avg_price, sum(sd) / sum(cnt) / 100 as avg_disc, sum(cnt) as count_order
from partials group by rf, ls having sum(cnt) > 0 order by rf, ls;
.print __ITER__ 2
select rf as l_returnflag, ls as l_linestatus, sum(sq) as sum_qty, sum(sp) as sum_base_price_e2,
  sum(sdp) as sum_disc_price_e4, sum(sch) as sum_charge_e6, sum(sq) / sum(cnt) as avg_qty,
  sum(sp) / sum(cnt) / 100 as avg_price, sum(sd) / sum(cnt) / 100 as avg_disc, sum(cnt) as count_order
from partials group by rf, ls having sum(cnt) > 0 order by rf, ls;
.print __ITER__ 3
select rf as l_returnflag, ls as l_linestatus, sum(sq) as sum_qty, sum(sp) as sum_base_price_e2,
  sum(sdp) as sum_disc_price_e4, sum(sch) as sum_charge_e6, sum(sq) / sum(cnt) as avg_qty,
  sum(sp) / sum(cnt) / 100 as avg_price, sum(sd) / sum(cnt) / 100 as avg_disc, sum(cnt) as count_order
from partials group by rf, ls having sum(cnt) > 0 order by rf, ls;
.print __ITER__ 4
select rf as l_returnflag, ls as l_linestatus, sum(sq) as sum_qty, sum(sp) as sum_base_price_e2,
  sum(sdp) as sum_disc_price_e4, sum(sch) as sum_charge_e6, sum(sq) / sum(cnt) as avg_qty,
  sum(sp) / sum(cnt) / 100 as avg_price, sum(sd) / sum(cnt) / 100 as avg_disc, sum(cnt) as count_order
from partials group by rf, ls having sum(cnt) > 0 order by rf, ls;
.print __ITER__ 5
select rf as l_returnflag, ls as l_linestatus, sum(sq) as sum_qty, sum(sp) as sum_base_price_e2,
  sum(sdp) as sum_disc_price_e4, sum(sch) as sum_charge_e6, sum(sq) / sum(cnt) as avg_qty,
  sum(sp) / sum(cnt) / 100 as avg_price, sum(sd) / sum(cnt) / 100 as avg_disc, sum(cnt) as count_order
from partials group by rf, ls having sum(cnt) > 0 order by rf, ls;
.print __ITER__ 6
select rf as l_returnflag, ls as l_linestatus, sum(sq) as sum_qty, sum(sp) as sum_base_price_e2,
  sum(sdp) as sum_disc_price_e4, sum(sch) as sum_charge_e6, sum(sq) / sum(cnt) as avg_qty,
  sum(sp) / sum(cnt) / 100 as avg_price, sum(sd) / sum(cnt) / 100 as avg_disc, sum(cnt) as count_order
from partials group by rf, ls having sum(cnt) > 0 order by rf, ls;
.print __ITER__ 7
select rf as l_returnflag, ls as l_linestatus, sum(sq) as sum_qty, sum(sp) as sum_base_price_e2,
  sum(sdp) as sum_disc_price_e4, sum(sch) as sum_charge_e6, sum(sq) / sum(cnt) as avg_qty,
  sum(sp) / sum(cnt) / 100 as avg_price, sum(sd) / sum(cnt) / 100 as avg_disc, sum(cnt) as count_order
from partials group by rf, ls having sum(cnt) > 0 order by rf, ls;
.print __ITER__ 8
select rf as l_returnflag, ls as l_linestatus, sum(sq) as sum_qty, sum(sp) as sum_base_price_e2,
  sum(sdp) as sum_disc_price_e4, sum(sch) as sum_charge_e6, sum(sq) / sum(cnt) as avg_qty,
  sum(sp) / sum(cnt) / 100 as avg_price, sum(sd) / sum(cnt) / 100 as avg_disc, sum(cnt) as count_order
from partials group by rf, ls having sum(cnt) > 0 order by rf, ls;
.print __ITER__ 9
select rf as l_returnflag, ls as l_linestatus, sum(sq) as sum_qty, sum(sp) as sum_base_price_e2,
  sum(sdp) as sum_disc_price_e4, sum(sch) as sum_charge_e6, sum(sq) / sum(cnt) as avg_qty,
  sum(sp) / sum(cnt) / 100 as avg_price, sum(sd) / sum(cnt) / 100 as avg_disc, sum(cnt) as count_order
from partials group by rf, ls having sum(cnt) > 0 order by rf, ls;
.print __ITER__ 10
select rf as l_returnflag, ls as l_linestatus, sum(sq) as sum_qty, sum(sp) as sum_base_price_e2,
  sum(sdp) as sum_disc_price_e4, sum(sch) as sum_charge_e6, sum(sq) / sum(cnt) as avg_qty,
  sum(sp) / sum(cnt) / 100 as avg_price, sum(sd) / sum(cnt) / 100 as avg_disc, sum(cnt) as count_order
from partials group by rf, ls having sum(cnt) > 0 order by rf, ls;
.print __ITER__ 11
select rf as l_returnflag, ls as l_linestatus, sum(sq) as sum_qty, sum(sp) as sum_base_price_e2,
  sum(sdp) as sum_disc_price_e4, sum(sch) as sum_charge_e6, sum(sq) / sum(cnt) as avg_qty,
  sum(sp) / sum(cnt) / 100 as avg_price, sum(sd) / sum(cnt) / 100 as avg_disc, sum(cnt) as count_order
from partials group by rf, ls having sum(cnt) > 0 order by rf, ls;
.print __ITER__ 12
select rf as l_returnflag, ls as l_linestatus, sum(sq) as sum_qty, sum(sp) as sum_base_price_e2,
  sum(sdp) as sum_disc_price_e4, sum(sch) as sum_charge_e6, sum(sq) / sum(cnt) as avg_qty,
  sum(sp) / sum(cnt) / 100 as avg_price, sum(sd) / sum(cnt) / 100 as avg_disc, sum(cnt) as count_order
from partials group by rf, ls having sum(cnt) > 0 order by rf, ls;
.print __ITER__ 13
select rf as l_returnflag, ls as l_linestatus, sum(sq) as sum_qty, sum(sp) as sum_base_price_e2,
  sum(sdp) as sum_disc_price_e4, sum(sch) as sum_charge_e6, sum(sq) / sum(cnt) as avg_qty,
  sum(sp) / sum(cnt) / 100 as avg_price, sum(sd) / sum(cnt) / 100 as avg_disc, sum(cnt) as count_order
from partials group by rf, ls having sum(cnt) > 0 order by rf, ls;
.print __ITER__ 14
select rf as l_returnflag, ls as l_linestatus, sum(sq) as sum_qty, sum(sp) as sum_base_price_e2,
  sum(sdp) as sum_disc_price_e4, sum(sch) as sum_charge_e6, sum(sq) / sum(cnt) as avg_qty,
  sum(sp) / sum(cnt) / 100 as avg_price, sum(sd) / sum(cnt) / 100 as avg_disc, sum(cnt) as count_order
from partials group by rf, ls having sum(cnt) > 0 order by rf, ls;
.print __ITER__ 15
select rf as l_returnflag, ls as l_linestatus, sum(sq) as sum_qty, sum(sp) as sum_base_price_e2,
  sum(sdp) as sum_disc_price_e4, sum(sch) as sum_charge_e6, sum(sq) / sum(cnt) as avg_qty,
  sum(sp) / sum(cnt) / 100 as avg_price, sum(sd) / sum(cnt) / 100 as avg_disc, sum(cnt) as count_order
from partials group by rf, ls having sum(cnt) > 0 order by rf, ls;
