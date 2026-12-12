"""DuckDB/Sirius script for one JOB query (IMDB, one Parquet file per table in job/data).
Usage: python3 -I gen_sql.py <qname e.g. 1a> <iterations> <pin|cpu>
pin: views + pin_table(tier='gpu') of the columns the query uses + .mode csv + .timer on + query x iterations.
Markers: __PIN_BEGIN__/__PIN_END__, `__ITER__ i` (same format as pim_exploration/sf10_all/scripts/gen_sql.py)."""
import os, re, sys
J = "/home/sai/cs254_project/job"
QD, DD = f"{J}/download/jobq", f"{J}/data"
SCHEMA = {}
for m in re.finditer(r"CREATE TABLE (\w+) \((.*?)\n\);", open(f"{QD}/schema.sql").read(), re.S):
    SCHEMA[m.group(1)] = [l.strip().split()[0] for l in m.group(2).strip().splitlines()]

def query(q):
    """query text; alias `at` (aka_title, 15a-d) is a reserved word in DuckDB -> renamed `at_`"""
    s = open(f"{QD}/{q}.sql").read().strip()
    return re.sub(r"\bAS at\b", "AS at_", re.sub(r"\bat\.", "at_.", s))

def used(sql):
    """{table: [columns]} from `table AS alias` in FROM and alias.column references"""
    frm = re.search(r"\bFROM\b(.*?)\bWHERE\b", sql, re.S | re.I).group(1)
    alias = {a: t for t, a in re.findall(r"(\w+)\s+AS\s+(\w+)", frm, re.I)}
    cols = {t: set() for t in alias.values()}
    for a, c in re.findall(r"\b(\w+)\.(\w+)\b", re.sub(r"'[^']*'", "''", sql)):
        if a in alias:
            assert c in SCHEMA[alias[a]], (a, c)
            cols[alias[a]].add(c)
    return {t: [c for c in SCHEMA[t] if c in cs] for t, cs in cols.items()}

def main(q, iters, mode):
    sql = query(q); u = used(sql); out = []
    for t in u:
        out.append(f"CREATE VIEW {t} AS SELECT * FROM read_parquet(['{DD}/{t}.parquet']);")
    if mode == "pin":
        out.append(".print __PIN_BEGIN__")
        for t, cs in u.items():
            out.append(f"CALL pin_table('{DD}/{t}.parquet', tier='gpu', name='{t}', cols=[{','.join(repr(c) for c in cs)}]);")
        out.append(".print __PIN_END__")
    out += [".mode csv", ".timer on"]
    for i in range(1, int(iters) + 1):
        out += [f".print __ITER__ {i}", sql if sql.endswith(";") else sql + ";"]
    print("\n".join(out))

if __name__ == "__main__":
    main(*sys.argv[1:4])
