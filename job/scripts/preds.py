"""List single-table predicates of every JOB query: (query, table, column, kind)."""
import re, sys, glob, os, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gen_sql import query
rows = []
for f in sorted(glob.glob("/home/sai/cs254_project/job/download/jobq/[0-9]*.sql")):
    q = os.path.basename(f)[:-4]; s = query(q)
    frm = re.search(r"\bFROM\b(.*?)\bWHERE\b", s, re.S | re.I).group(1)
    alias = {a: t for t, a in re.findall(r"(\w+)\s+AS\s+(\w+)", frm, re.I)}
    where = s[re.search(r"\bWHERE\b", s, re.I).end():]
    # split on top-level AND
    depth, cur, parts, i = 0, "", [], 0
    toks = re.split(r"(\(|\)|'[^']*'|\bAND\b)", where, flags=re.I)
    for t in toks:
        if t is None: continue
        if t == "(": depth += 1
        if t == ")": depth -= 1
        if t.upper() == "AND" and depth == 0 and not re.search(r"\bBETWEEN\s+\S+\s*$", cur, re.I):
            parts.append(cur); cur = ""
        else: cur += t
    parts.append(cur)
    for p in parts:
        p = " ".join(p.split()).rstrip(";")
        refs = set(re.findall(r"\b(\w+)\.(\w+)\b", re.sub(r"'[^']*'", "''", p)))
        al = {a for a, c in refs if a in alias}
        if len(al) != 1: continue
        a = al.pop(); cols = sorted({c for x, c in refs if x == a})
        P = p.upper()
        kind = ("like" if " LIKE " in P else "in" if " IN " in P else "null" if " NULL" in P
                else "between" if "BETWEEN" in P else "range" if re.search(r"[<>]", p) else "eq" if "=" in p else "other")
        rows.append((q, alias[a], ",".join(cols), kind, p))
for r in rows: print("\t".join(r))
