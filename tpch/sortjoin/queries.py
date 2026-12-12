#!/usr/bin/env python3
"""Per-query definitions for the sorted-key join on the PU (TPC-H SF10, validation parameters).

For each query:
  sets(ctx)   the dimension result sets S as bool arrays over ranks (the GPU-side dimension work, computed here with
              DuckDB / numpy): {stream name: bool[ranks]}
  ops         the bank plan on the fact table (lineitem or partsupp), in plan order
  ref         SQL of the same predicate set (DuckDB), returning the fact rows' unique key (lineitem: l_orderkey * 8 +
              l_linenumber; partsupp: ps_partkey * 2^20 + ps_suppkey) -> compared with the bank bitmap
  chain       optional in-bank dimension scans that produce S instead of the GPU (orders scan; customer scan in the
              tree layout)
  denorm      the denormalized plan of the same query (copied dimension codes on lineitem), for a simulated reference

Plans are lists of dicts: PCMP(col, bits, lo, hi, inv, mop) / PSEL(win, mop, lowcol) / PCC(x, v, cc=(L,E,G), bits,
mop) / PMC(dst, src, inv, op). mop in SET / AND / OR.
"""
import datetime as dt

E = dt.date(1970, 1, 1)


def d(s):
    return (dt.date.fromisoformat(s) - E).days


def PCMP(col, bits, lo=None, hi=None, mop="AND", inv=0):
    return dict(k="PCMP", col=col, bits=bits, lo=lo, hi=hi, mop=mop, inv=inv)


def PSEL(win, mop="AND", lowcol="olow"):
    return dict(k="PSEL", win=win, mop=mop, lowcol=lowcol)


def PCC(x, v, cc, bits=16, mop="AND"):
    return dict(k="PCC", x=x, v=v, cc=cc, bits=bits, mop=mop)


def PMC(dst, src, op, inv=0):
    return dict(k="PMC", dst=dst, src=src, op=op, inv=inv)


GT = (0, 0, 1)                         # X > V


class Ctx:
    """Names -> keys and the renumbered key ranges (from build_layout's results/layout_sf10.json)."""

    def __init__(self, con, layout):
        self.con = con
        self.L = layout
        self.nation = {r[1]: r[0] for r in con.execute("select n_nationkey, n_name from nation").fetchall()}
        self.region = {r[1]: r[0] for r in con.execute("select r_regionkey, r_name from region").fetchall()}
        self.codes = layout["codes"]

    def srange(self, nation=None, region=None):
        r = self.L["supplier_ranges"]
        return r["nation"][str(self.nation[nation])] if nation else r["region"][str(self.region[region])]

    def crange(self, nation=None, region=None):
        r = self.L["customer_ranges"]
        return r["nation"][str(self.nation[nation])] if nation else r["region"][str(self.region[region])]

    def code(self, col, v):
        return self.codes[col].index(v)


def orders_set(con, where, join_cust=False, okeys=None):
    """bool over order ranks (o_orderkey order) of the orders passing `where`."""
    import numpy as np
    j = "join customer on o_custkey = c_custkey join nation cn on c_nationkey = cn.n_nationkey " \
        "join region cr on cn.n_regionkey = cr.r_regionkey" if join_cust else ""
    keys = con.execute(f"select o_orderkey from orders {j} where {where}").fetchnumpy()["o_orderkey"]
    S = np.zeros(len(okeys), bool)
    S[np.searchsorted(okeys, keys.astype(np.int64))] = True
    return S


LI_KEY = "l_orderkey::bigint * 8 + l_linenumber"


def defs(ctx):
    """-> {q: dict(table, sets(okeys, nparts) -> {name: S}, ops, ref, chain, denorm, note)}"""
    c = ctx
    Q = {}
    BLD = "'BUILDING'"

    # ---------------- Q3
    Q[3] = dict(
        table="lineitem",
        sets=lambda o: {"S3": orders_set(c.con, f"c_mktsegment = {BLD} and o_orderdate < date '1995-03-15'", True, o)},
        ops=[PCMP("ship", 16, lo=d("1995-03-15") + 1, mop="SET"), PSEL("S3")],
        ref=f"""select {LI_KEY} from lineitem join orders on l_orderkey = o_orderkey join customer on o_custkey = c_custkey
                where c_mktsegment = {BLD} and o_orderdate < date '1995-03-15' and l_shipdate > date '1995-03-15'""",
        chain=dict(layout="tree", cust=[PCMP("segment", 8, lo=c.code("segment", "BUILDING"),
                                             hi=c.code("segment", "BUILDING"), mop="SET")],
                   orders=[PCMP("odate", 16, hi=d("1995-03-15") - 1, mop="SET"), PSEL("SC", lowcol="clow")],
                   out="S3"),
        denorm=[PCMP("ship", 16, lo=d("1995-03-15") + 1, mop="SET"), PCMP("o_odate", 16, hi=d("1995-03-15") - 1),
                PCMP("c_segment", 8, lo=1, hi=1)],
        note="S3 = orders before 1995-03-15 of BUILDING customers")

    # ---------------- Q4 (EXISTS: bank gives lineitems with commit < receipt of orders in the quarter; the GPU
    # reduces the bitmap to the order set: an order qualifies if any of its (contiguous) lineitems has a bit)
    Q[4] = dict(
        table="lineitem",
        sets=lambda o: {"S4": orders_set(c.con, "o_orderdate >= date '1993-07-01' and o_orderdate < date '1993-10-01'",
                                         False, o)},
        ops=[PCC("receipt", "commit", GT, mop="SET"), PSEL("S4")],
        ref=f"""select {LI_KEY} from lineitem join orders on l_orderkey = o_orderkey
                where o_orderdate >= date '1993-07-01' and o_orderdate < date '1993-10-01'
                and l_commitdate < l_receiptdate""",
        chain=dict(layout="dbgen", orders=[PCMP("odate", 16, lo=d("1993-07-01"), hi=d("1993-10-01") - 1, mop="SET")],
                   out="S4"),
        denorm=[PCC("receipt", "commit", GT, mop="SET"), PCMP("o_odate", 16, lo=d("1993-07-01"),
                                                               hi=d("1993-10-01") - 1)],
        note="S4 = orders of 1993-Q3")
    Q["4b"] = dict(
        table="lineitem", sets=lambda o: {},
        ops=[PCC("receipt", "commit", GT, mop="SET")],
        ref=f"select {LI_KEY} from lineitem where l_commitdate < l_receiptdate",
        note="EXISTS direction without the window: the bank gives every late lineitem, the GPU reduces it to orders "
             "and ANDs the orders date filter")

    # ---------------- Q5
    asia_s, asia_c = c.srange(region="ASIA"), c.crange(region="ASIA")
    Q[5] = dict(
        table="lineitem",
        sets=lambda o: {"S5": orders_set(c.con, "cr.r_name = 'ASIA' and o_orderdate >= date '1994-01-01' "
                                                "and o_orderdate < date '1995-01-01'", True, o)},
        ops=[PCMP("suppkey", 32, lo=asia_s[0], hi=asia_s[1], mop="SET"), PSEL("S5")],
        ref=f"""select {LI_KEY} from lineitem join orders on l_orderkey = o_orderkey join customer on o_custkey = c_custkey
                join nation cn on c_nationkey = cn.n_nationkey join region cr on cn.n_regionkey = cr.r_regionkey
                join supplier on l_suppkey = s_suppkey join nation sn on s_nationkey = sn.n_nationkey
                join region sr on sn.n_regionkey = sr.r_regionkey
                where cr.r_name = 'ASIA' and sr.r_name = 'ASIA' and o_orderdate >= date '1994-01-01'
                and o_orderdate < date '1995-01-01'""",
        exact=f"""select count(*) from lineitem join orders on l_orderkey = o_orderkey join customer on o_custkey = c_custkey
                join supplier on l_suppkey = s_suppkey and c_nationkey = s_nationkey join nation on s_nationkey = n_nationkey
                join region on n_regionkey = r_regionkey where r_name = 'ASIA' and o_orderdate >= date '1994-01-01'
                and o_orderdate < date '1995-01-01'""",
        chain=dict(layout="dbgen", orders=[PCMP("odate", 16, lo=d("1994-01-01"), hi=d("1995-01-01") - 1, mop="SET"),
                                           PCMP("custkey", 32, lo=asia_c[0], hi=asia_c[1])], out="S5"),
        denorm=[PCMP("s_nation", 8, lo=8, hi=12, mop="SET"), PCMP("c_nation", 8, lo=8, hi=12),
                PCMP("o_odate", 16, lo=d("1994-01-01"), hi=d("1995-01-01") - 1)],
        note="S5 = 1994 orders of ASIA customers; supplier ASIA = one range of the renumbered l_suppkey; "
             "c_nation = s_nation is checked on the GPU on the survivors")

    # ---------------- Q7 (exact pairs in two passes, M1 holds the first)
    fr_s, de_s = c.srange(nation="FRANCE"), c.srange(nation="GERMANY")
    fr_c, de_c = c.crange(nation="FRANCE"), c.crange(nation="GERMANY")
    lo7, hi7 = d("1995-01-01"), d("1996-12-31")
    Q[7] = dict(
        table="lineitem",
        sets=lambda o: {"S7F": orders_set(c.con, "cn.n_name = 'FRANCE'", True, o),
                        "S7G": orders_set(c.con, "cn.n_name = 'GERMANY'", True, o)},
        # order chosen so a step opens 3 rows (ship row, supplier row, ship row); see NOTES hill-climb
        ops=[PCMP("ship", 16, lo=lo7, hi=hi7, mop="SET"), PSEL("S7G"), PCMP("suppkey", 32, lo=fr_s[0], hi=fr_s[1]),
             PMC("M1", "M", "SET"),
             PCMP("suppkey", 32, lo=de_s[0], hi=de_s[1], mop="SET"), PSEL("S7F"), PCMP("ship", 16, lo=lo7, hi=hi7),
             PMC("M", "M1", "OR")],
        ops_first=[PCMP("suppkey", 32, lo=fr_s[0], hi=fr_s[1], mop="SET"), PSEL("S7G"), PMC("M1", "M", "SET"),
                   PCMP("suppkey", 32, lo=de_s[0], hi=de_s[1], mop="SET"), PSEL("S7F"), PMC("M", "M1", "OR"),
                   PCMP("ship", 16, lo=lo7, hi=hi7)],
        ref=f"""select {LI_KEY} from lineitem join orders on l_orderkey = o_orderkey join customer on o_custkey = c_custkey
                join nation cn on c_nationkey = cn.n_nationkey join supplier on l_suppkey = s_suppkey
                join nation sn on s_nationkey = sn.n_nationkey
                where ((sn.n_name = 'FRANCE' and cn.n_name = 'GERMANY') or (sn.n_name = 'GERMANY' and cn.n_name = 'FRANCE'))
                and l_shipdate between date '1995-01-01' and date '1996-12-31'""",
        chain=dict(layout="dbgen", orders2=[[PCMP("custkey", 32, lo=fr_c[0], hi=fr_c[1], mop="SET")],
                                            [PCMP("custkey", 32, lo=de_c[0], hi=de_c[1], mop="SET")]],
                   out=["S7F", "S7G"]),
        denorm=[PCMP("s_nation", 8, lo=6, hi=6, mop="SET"), PCMP("c_nation", 8, lo=7, hi=7), PMC("M1", "M", "SET"),
                PCMP("s_nation", 8, lo=7, hi=7, mop="SET"), PCMP("c_nation", 8, lo=6, hi=6), PMC("M", "M1", "OR"),
                PCMP("ship", 16, lo=lo7, hi=hi7)],
        note="exact (FRANCE, GERMANY) pairs: two passes, first result kept in M1")
    assert fr_s[1] + 1 == de_s[0] and fr_c[1] + 1 == de_c[0]
    Q["7s"] = dict(
        table="lineitem",
        sets=lambda o: {"S7FG": orders_set(c.con, "cn.n_name in ('FRANCE', 'GERMANY')", True, o)},
        ops=[PCMP("suppkey", 32, lo=fr_s[0], hi=de_s[1], mop="SET"), PSEL("S7FG"), PCMP("ship", 16, lo=lo7, hi=hi7)],
        ref=f"""select {LI_KEY} from lineitem join orders on l_orderkey = o_orderkey join customer on o_custkey = c_custkey
                join nation cn on c_nationkey = cn.n_nationkey join supplier on l_suppkey = s_suppkey
                join nation sn on s_nationkey = sn.n_nationkey
                where sn.n_name in ('FRANCE', 'GERMANY') and cn.n_name in ('FRANCE', 'GERMANY')
                and l_shipdate between date '1995-01-01' and date '1996-12-31'""",
        note="superset variant: both nations on each side in one pass (FRANCE and GERMANY are adjacent ranges); the "
             "GPU drops same-nation pairs")

    Q["7f"] = dict(Q[7], ops=Q[7]["ops_first"], chain=None, denorm=None,
                   note="Q7 exact, first op order (supplier pass first; ship last): more row switches")

    # ---------------- Q10
    Q[10] = dict(
        table="lineitem",
        sets=lambda o: {"S10": orders_set(c.con, "o_orderdate >= date '1993-10-01' and o_orderdate < date '1994-01-01'",
                                          False, o)},
        ops=[PCMP("rf", 8, lo=c.code("rf", "R"), hi=c.code("rf", "R"), mop="SET"), PSEL("S10")],
        ref=f"""select {LI_KEY} from lineitem join orders on l_orderkey = o_orderkey
                where o_orderdate >= date '1993-10-01' and o_orderdate < date '1994-01-01' and l_returnflag = 'R'""",
        chain=dict(layout="dbgen", orders=[PCMP("odate", 16, lo=d("1993-10-01"), hi=d("1994-01-01") - 1, mop="SET")],
                   out="S10"),
        denorm=[PCMP("rf", 8, lo=2, hi=2, mop="SET"), PCMP("o_odate", 16, lo=d("1993-10-01"), hi=d("1994-01-01") - 1)],
        note="S10 = orders of 1993-Q4")

    # ---------------- Q21 (l1 candidates; EXISTS / NOT EXISTS on other suppliers of the same order on the GPU, which
    # reads each candidate order's contiguous lineitems)
    sa = c.srange(nation="SAUDI ARABIA")
    Q[21] = dict(
        table="lineitem",
        sets=lambda o: {"S21": orders_set(c.con, "o_orderstatus = 'F'", False, o)},
        ops=[PCMP("suppkey", 32, lo=sa[0], hi=sa[1], mop="SET"), PCC("receipt", "commit", GT), PSEL("S21")],
        ref=f"""select {LI_KEY} from lineitem join orders on l_orderkey = o_orderkey join supplier on l_suppkey = s_suppkey
                join nation on s_nationkey = n_nationkey
                where n_name = 'SAUDI ARABIA' and o_orderstatus = 'F' and l_receiptdate > l_commitdate""",
        chain=dict(layout="dbgen", orders=[PCMP("status", 8, lo=c.code("status", "F"), hi=c.code("status", "F"),
                                                mop="SET")], out="S21"),
        denorm=[PCMP("s_nation", 8, lo=20, hi=20, mop="SET"), PCC("receipt", "commit", GT),
                PCMP("o_status", 8, lo=0, hi=0)],
        note="l1 candidates: SAUDI ARABIA supplier (key range), late, order status F")

    # ---------------- losses: Q8, Q17, Q19 (part predicates left to the GPU)
    Q[8] = dict(
        table="lineitem",
        sets=lambda o: {"S8": orders_set(c.con, "cr.r_name = 'AMERICA' and o_orderdate between date '1995-01-01' "
                                                "and date '1996-12-31'", True, o)},
        ops=[PSEL("S8", mop="SET")],
        ref=f"""select {LI_KEY} from lineitem join orders on l_orderkey = o_orderkey join customer on o_custkey = c_custkey
                join nation cn on c_nationkey = cn.n_nationkey join region cr on cn.n_regionkey = cr.r_regionkey
                where cr.r_name = 'AMERICA' and o_orderdate between date '1995-01-01' and date '1996-12-31'""",
        denorm_ref="""select count(*) from lineitem join orders on l_orderkey = o_orderkey join customer on o_custkey = c_custkey
                join nation cn on c_nationkey = cn.n_nationkey join region cr on cn.n_regionkey = cr.r_regionkey
                join part on l_partkey = p_partkey where cr.r_name = 'AMERICA' and p_type = 'ECONOMY ANODIZED STEEL'
                and o_orderdate between date '1995-01-01' and date '1996-12-31'""",
        chain=dict(layout="dbgen", orders=[PCMP("odate", 16, lo=d("1995-01-01"), hi=d("1996-12-31"), mop="SET"),
                                           PCMP("custkey", 32, lo=c.crange(region="AMERICA")[0],
                                                hi=c.crange(region="AMERICA")[1])], out="S8"),
        denorm=[PCMP("c_nation", 8, lo=1, hi=1, mop="SET"), PCMP("o_odate", 16, lo=d("1995-01-01"), hi=d("1996-12-31")),
                PCMP("p_type", 8, lo=0, hi=0)],
        note="part type on the GPU; the bank applies the order set only")
    Q[19] = dict(
        table="lineitem", sets=lambda o: {},
        ops=[PCMP("mode", 8, lo=c.code("mode", "AIR"), hi=c.code("mode", "AIR"), mop="SET"),
             PCMP("instruct", 8, lo=c.code("instruct", "DELIVER IN PERSON"), hi=c.code("instruct", "DELIVER IN PERSON")),
             PCMP("qty", 8, lo=1, hi=30)],
        ref=f"""select {LI_KEY} from lineitem where l_shipmode in ('AIR', 'AIR REG')
                and l_shipinstruct = 'DELIVER IN PERSON' and l_quantity between 1 and 30""",
        denorm_ref="""select count(*) from lineitem join part on l_partkey = p_partkey where l_shipmode in ('AIR', 'AIR REG')
                and l_shipinstruct = 'DELIVER IN PERSON' and l_quantity between 1 and 30
                and p_brand in ('Brand#12', 'Brand#23', 'Brand#34') and p_size between 1 and 15""",
        exact="""select count(*) from lineitem join part on p_partkey = l_partkey where
           (p_brand = 'Brand#12' and p_container in ('SM CASE', 'SM BOX', 'SM PACK', 'SM PKG') and l_quantity >= 1
            and l_quantity <= 11 and p_size between 1 and 5 and l_shipmode in ('AIR', 'AIR REG')
            and l_shipinstruct = 'DELIVER IN PERSON')
        or (p_brand = 'Brand#23' and p_container in ('MED BAG', 'MED BOX', 'MED PKG', 'MED PACK') and l_quantity >= 10
            and l_quantity <= 20 and p_size between 1 and 10 and l_shipmode in ('AIR', 'AIR REG')
            and l_shipinstruct = 'DELIVER IN PERSON')
        or (p_brand = 'Brand#34' and p_container in ('LG CASE', 'LG BOX', 'LG PACK', 'LG PKG') and l_quantity >= 20
            and l_quantity <= 30 and p_size between 1 and 15 and l_shipmode in ('AIR', 'AIR REG')
            and l_shipinstruct = 'DELIVER IN PERSON')""",
        note="lineitem's own predicates only (OR groups' superset: mode AIR ('AIR REG' does not occur), DELIVER IN "
             "PERSON, quantity 1-30); brand / container / size on the GPU")
    Q[17] = dict(
        table="lineitem", sets=lambda o: {}, ops=[],
        ref=None,
        denorm_ref="""select count(*) from lineitem join part on l_partkey = p_partkey
                      where p_brand = 'Brand#23' and p_container = 'MED BOX'""",
        note="no lineitem predicate of its own: nothing for the bank, every row survives")

    # ---------------- partsupp: Q2 (part size / type -> part set; EUROPE supplier range). Also run for the GPU side.
    eu = c.srange(region="EUROPE")
    Q[2] = dict(
        table="partsupp",
        sets=lambda o: {"S2": None},
        part_where="p_size = 15 and p_type like '%BRASS'",
        ops=[PCMP("suppkey", 32, lo=eu[0], hi=eu[1], mop="SET"), PSEL("S2", lowcol="plow")],
        ref="""select ps_partkey::bigint * 1048576 + ps_suppkey from partsupp join part on ps_partkey = p_partkey
               join supplier on ps_suppkey = s_suppkey join nation on s_nationkey = n_nationkey
               join region on n_regionkey = r_regionkey
               where p_size = 15 and p_type like '%BRASS' and r_name = 'EUROPE'""",
        note="partsupp candidates: part set (size 15, type '%BRASS', on plow) and EUROPE supplier (key range); the "
             "GPU then takes the minimum cost per part")

    # ---------------- partsupp: Q20 (part name LIKE -> run-time part set on the sorted ps_partkey; CANADA range)
    ca = c.srange(nation="CANADA")
    Q[20] = dict(
        table="partsupp",
        sets=lambda o: {"S20": None},          # filled in run.py (part ranks)
        part_where="p_name like 'forest%'",
        ops=[PCMP("suppkey", 32, lo=ca[0], hi=ca[1], mop="SET"), PSEL("S20", lowcol="plow")],
        ref="""select ps_partkey::bigint * 1048576 + ps_suppkey from partsupp join part on ps_partkey = p_partkey
               join supplier on ps_suppkey = s_suppkey join nation on s_nationkey = n_nationkey
               where p_name like 'forest%' and n_name = 'CANADA'""",
        note="partsupp candidates: part name 'forest%' (part window on plow) and CANADA supplier (key range); the "
             "GPU then checks ps_availqty against the 1994 lineitem quantity")
    return Q
