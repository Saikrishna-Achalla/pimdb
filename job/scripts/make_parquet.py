"""Write a DuckDB script that converts the IMDB CSVs (imdb.tgz from event.cwi.nl/da/job) to one Parquet file per table.
Usage: python3 -I make_parquet.py <schema.sql> <csv_dir> <out_dir> > load.sql ; duckdb < load.sql
Types from the JOB schema.sql: integer -> INTEGER, text / varchar -> VARCHAR. CSVs: no header, quote '"', escape '\\'."""
import re, sys
schema, csvdir, out = sys.argv[1:4]
for m in re.finditer(r"CREATE TABLE (\w+) \((.*?)\n\);", open(schema).read(), re.S):
    t, body = m.group(1), m.group(2)
    cols = []
    for line in body.strip().splitlines():
        name, typ = line.strip().rstrip(",").split()[:2]
        cols.append((name, "INTEGER" if typ == "integer" else "VARCHAR"))
    spec = ", ".join(f"'{c}': '{ty}'" for c, ty in cols)
    print(f"COPY (SELECT * FROM read_csv('{csvdir}/{t}.csv', header=false, quote='\"', escape='\\', "
          f"columns={{{spec}}}, strict_mode=false)) TO '{out}/{t}.parquet' (FORMAT parquet, ROW_GROUP_SIZE 1000000);")
