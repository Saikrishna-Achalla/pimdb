"""Coverage of the bank-level DB unit at SF1 and SF10, optimistic and pessimistic classification, with Amdahl bounds.

Run:  /home/sai/cs254_project/tpch_q1_analysis/venv/bin/python -I scripts/coverage_sf10.py
      (after scripts/anatomy/attribute.py has written results/attribution/launch_attribution_{sf1,sf10,sf1_q1}.json)

Inputs (read-only):
  results/attribution/launch_attribution_<tag>.json  every kernel launch of the LAST measured (warm) iteration of each
      query's nsys run, with real-clock duration (nsys), demangled name, Sirius task, operator instance and confidence
      (copy of pim_exploration/launch_anatomy/attribute.py; for SF1 it reproduces launch_attribution.json exactly).
  family rules  : pim_exploration/kernel_fit/build_family_table.py  (function family(), executed from its source)
  class rules   : sim/combined/coverage.py                            (function classify(), executed from its source)
  wall time     : SF1 Q2-Q22 tpch_q1_analysis/analysis/results/summary/summary_data.json warm_ms (untraced, median);
                  SF10 and SF1-Q1 <dir>/timing.json median_ms (untraced, median of 12 warm iterations)
  GPU busy      : <dir>/nsys_iteration_breakdown.json (traced; union of kernel+memcpy+memset; median of the 5 measured
                  iterations — the SF1 summary's gpu_busy_ms is the same quantity)
  Sirius plan   : <dir>/query_plan.txt (pipeline operator chains, for the pessimistic provenance rule)
  nsys sqlite   : <dir>/traces/q<N>_nsys.sqlite (per-iteration spread and union-based busy reduction)

Outputs (results/): coverage_launches_<scale>.csv (one row per launch), coverage_sf1_sf10.csv,
  coverage_families_variants.csv, bounds.json; prints the tables.
Classes: E executable by the bank-level unit, N not executable, B bookkeeping.  Kernel times are measured (nsys);
the classification and the bounds are modeled (executable time -> 0; everything else unchanged).
"""
import collections, csv, json, os, re, sqlite3, statistics, sys

ROOT = "/home/sai/cs254_project"
HERE = os.path.dirname(os.path.abspath(__file__))
TOP = os.path.dirname(HERE)
OUT = os.path.join(TOP, "results")
sys.path.insert(0, os.path.join(HERE, "anatomy")); sys.path.insert(0, HERE)
import trace_events  # noqa: E402  (window rule identical to nsys_breakdown.py)
from nsys_name import ncu_style  # noqa: E402

SF1RES = f"{ROOT}/tpch_q1_analysis/analysis/results"
SF10RES = TOP                                   # q<N>/ (14 new runs + symlinks to the 8 sf10_scaling runs)
SF1Q1RES = os.path.join(TOP, "sf1_q1")          # q1 -> sf10_scaling/q1/sf1_sf1pipe (SF1, SF1-pipeline yaml, 77 MB)

# ---------------------------------------------------------------- rules taken verbatim from the SF1 scripts
ns_f = {"__file__": f"{ROOT}/pim_exploration/kernel_fit/build_family_table.py"}
src = open(f"{ROOT}/pim_exploration/kernel_fit/build_family_table.py").read()
exec(src.split("# ---------------------------------------------------------------- load & join")[0], ns_f)
family, short, ATTR = ns_f["family"], ns_f["short"], ns_f["A"]
ns_c = {"__file__": f"{ROOT}/sim/combined/coverage.py"}
exec(open(f"{ROOT}/sim/combined/coverage.py").read().split("rows = []")[0], ns_c)
classify_sf1, SMALL_GROUP_Q, BOOK, EXEC, NOTEXEC = (ns_c["classify"], set(ns_c["SMALL_GROUP_Q"]), ns_c["BOOK"],
                                                    ns_c["EXEC"], ns_c["NOTEXEC"])
# Q1 is not in the SF1 Q2-Q22 set behind SMALL_GROUP_Q: it has a single GROUP BY (l_returnflag, l_linestatus) with 4
# result groups at every SF (result.csv of every run) -> same small-group rule applies.
SMALL_GROUP_Q_EXT = SMALL_GROUP_Q | {1}

# Families that appear in the SF1-SF10 traces but had no rule in coverage.py (filled in after inspecting the traces;
# each is listed in bounds.json['new_families']).
NEW_RULES = {
    "transform: gather fixed-width 16 B": ("N", "gather"),
    "AST compute_column (has_null)": ("E", "AST expression -> PCMP / EWALU / EWMUL (nullable input; same rule as no-null)"),
    # SF10 only: cuco bloom_filter add_n (unconditional add; SF1 used add_if_n = 'cuco: bloom-filter add (dyn filter build)')
    "other: add_n": ("N", "hash build (bloom-filter add_n of a dynamic-filter key set; same as SF1 add_if_n)"),
}


def classify(fam, name_short, q):
    try:
        return classify_sf1({"family": fam, "name_short": name_short, "q": q})
    except SystemExit:
        pass
    if fam in NEW_RULES:
        return NEW_RULES[fam]
    raise SystemExit(f"unclassified family {fam}")


def classify_opt(fam, name_short, q):
    """optimistic = coverage.py, with the small-group rule extended to Q1"""
    if q == 1 and fam in ns_c["GROUPBY_FAMS"]:
        return "E", "small-group aggregation: single GROUP BY with <= 8 result groups (Q1: 4) -> GAGG"
    return classify(fam, name_short, q)


# ---------------------------------------------------------------- reason buckets for N
def bucket(fam, cls, why):
    if cls == "B":
        return "bookkeeping"
    if cls == "E":
        return "executable"
    if why.startswith("PESS:nonlocal"):
        return "nonlocal_input"
    if why.startswith("PESS:compact"):
        return "gather"
    if why.startswith("PESS:membership"):
        return "hash_membership"
    if fam.startswith("sort:") or fam == "cub reduce-by-key (sort-based group-by)":
        return "sort"
    if fam.startswith(("strings:", "cub scan: string offsets", "cub scan: long sizes", "cub scan: constant-size")) \
            or fam == "transform: string op (substr etc.)":
        return "strings"
    if fam.startswith(("cuco: hash-join", "cuco: semi-join", "csr join", "join:", "sirius: dense-count")) \
            or fam == "cub select: hash-join output compaction":
        return "joins"
    if fam.startswith(("transform: gather", "transform: small scatter")):
        return "gather"
    if fam.startswith(("sirius: fused membership", "for_each: dyn-filter membership", "cuco: bloom", "cuco: dyn-filter",
                       "transform: dictionary encode", "hyperloglog", "for_each: group-by hash", "groupby:",
                       "cub select: hash-table slot extract")):
        return "hash_membership"
    return "other"


BUCKETS = ["sort", "hash_membership", "joins", "strings", "gather", "other", "nonlocal_input"]

# ---------------------------------------------------------------- pessimistic rule
CLEAN_OPS = {"GPU_SCAN", "FILTER", "DYNAMIC_FILTER", "PROJECTION", "UNGROUPED_AGGREGATE", "HASH_GROUP_BY"}
TAINT = ("transform: gather", "strings: gather", "cuco: hash-join probe", "cuco: semi-join probe", "csr join", "join:",
         "sirius: dense-count", "sort:", "cub select: hash-join output compaction")
# ('transform: small scatter (flags/sequence)' is not a taint: inside a group-by it scatters flags of the key mapping,
#  it does not move the group-by's input columns)
COMPACT = {"cub select: boolean-mask compaction", "cub select: gather_mask compaction", "cub select: other"}
MEMBERSHIP = {"for_each: dyn-filter membership (needle, small set)"}
GATHERS = ("transform: gather", "strings: gather", "cub scan: string offsets")


def plan_ops(res, q):
    P, on = {}, False
    for l in open(f"{res}/q{q}/query_plan.txt", errors="replace"):
        if "=== Pipeline Overview ===" in l:
            on = True; continue
        if "=== Query Plan DAG ===" in l:
            break
        m = re.match(r"\s*Pipeline #(\d+): (.*)$", l) if on else None
        if m:
            P[int(m.group(1))] = [f"{t}({i})" for t, i in re.findall(r"([A-Z_]+) \(id=(\d+)\)", m.group(2))]
    return P


def provenance(inst, conf, P):
    """(clean, why): clean = the launch's operator reads base-table columns through scan/filter/projection only."""
    if conf not in ("high", "medium"):
        return False, f"operator attribution confidence '{conf}' (cannot tell)"
    m = re.match(r"P(\d+):(?:DEFERRED:P(\d+):)?(.+)$", inst)
    if not m:
        return False, "unattributed"
    pid = int(m.group(2) or m.group(1)); op = m.group(3)
    ops = P.get(pid, [])
    if op not in ops:
        return False, f"operator {op} not on pipeline #{pid}'s chain (publish/merge step)"
    pre = ops[:ops.index(op) + 1]
    if not pre[0].startswith("GPU_SCAN"):
        return False, f"pipeline #{pid} source is {pre[0]} (an earlier pipeline's result), not a base-table scan"
    bad = [o for o in pre if o.split("(")[0] not in CLEAN_OPS]
    if bad:
        return False, f"operator follows {bad[0]} in pipeline #{pid}"
    return True, "base-table scan chain"


ROOT_FAMS = ("AST compute_column", "for_each: binop compare")
ROOT_OPS = ("GPU_SCAN", "FILTER", "DYNAMIC_FILTER")


def mark_roots(L, P):
    """Scan-filter roots: an expression launch (AST interpreter or binop compare) of a GPU_SCAN/FILTER/DYNAMIC_FILTER
    operator on a pipeline that starts at a base-table scan, attributed with high/medium confidence. At SF10 a Sirius
    task can carry several scan batches and some batches are attributed with low confidence to a neighbouring operator;
    a launch with the same demangled kernel and block and a grid within 10% of an attributed root of the same query is taken as another
    batch of the same scan filter (inferred, flagged 'root_by_signature')."""
    sig = collections.defaultdict(list)
    for x in L:
        x["prov"] = provenance(x["inst"], x["confidence"], P)
        op = re.sub(r"^P\d+:(?:DEFERRED:P\d+:)?", "", x["inst"]).split("(")[0]
        x["root"] = x["family"].startswith(ROOT_FAMS) and x["prov"][0] and op in ROOT_OPS
        if x["root"]:
            sig[(x["demangled"], x["block"])].append(x["grid"])
    for x in L:   # same demangled kernel (same expression template) and block, grid within 10% (batches differ in rows)
        g = sig.get((x["demangled"], x["block"]), [])
        x["root_by_signature"] = (not x["root"]) and x["family"].startswith(ROOT_FAMS) and any(abs(x["grid"] - y) <= 0.1 * y for y in g)
        x["root_any"] = x["root"] or x["root_by_signature"]


def pessimistic(L, i, P, q, opt, scanchain=False):
    """L = launches of the query in task/launch order (mark_roots done); returns (class, why) for launch i.
    A launch counts as executable only if it is executable under the optimistic rules AND its input is base-table data:
      - it is a scan-filter root (see mark_roots; a same-template launch with a grid within 10% is inferred to be another batch), or
      - its operator is on a base-table scan chain (provenance clean) and no gather/join/sort launch ran earlier in the
        same task since the last scan-filter root (the 'taint' rule);
    and it is not compaction feeding a GPU gather, and not a membership probe whose key set is unknown.
    scanchain=False (pessimistic): gathers that follow the scan filter's own compaction taint (Sirius compacts by gather).
    scanchain=True (pessimistic_scanchain, sensitivity): gathers on a clean scan chain do not taint; the compaction itself
        stays not executable. Models a masked plan where downstream operators run on the scan under the mask."""
    k = L[i]; fam = k["family"]
    if opt[0] != "E":
        return opt
    if fam in MEMBERSHIP:
        return "N", "PESS:membership key set comes from a join build side at run time; <= 8 keys not known from the query text"
    if fam in COMPACT:
        later = [x for x in L[i + 1:] if x["exec_block"] == k["exec_block"]]
        nxt = [x for x in L[i + 1:i + 4] if x["task"] == k["task"]]
        if any(x["family"].startswith(GATHERS) for x in later + nxt):
            return "N", "PESS:compaction output feeds a GPU gather"
    if k["root_any"]:
        return "E", opt[1] + (" [pessimistic: scan-filter root" + (", by kernel signature (inferred)]" if k["root_by_signature"] else "]"))
    j0 = max([j for j in range(i) if L[j]["task"] == k["task"] and L[j]["root_any"]], default=-1)
    earlier = [x for x in L[j0 + 1:i] if x["task"] == k["task"] and x["family"].startswith(TAINT)
               and not (scanchain and x["family"].startswith(GATHERS) and (x["prov"][0] or j0 >= 0 and x["inst"] == L[j0]["inst"]))]
    if earlier:
        return "N", f"PESS:nonlocal input: follows {earlier[-1]['family']} in the same task (gather/join output)"
    ok, why = k["prov"]
    if not ok:
        return "N", "PESS:nonlocal input: " + why
    return "E", opt[1] + " [pessimistic: base-table scan chain, no gather/join upstream]"


def pess_short(why):
    if not why.startswith("PESS"):
        return why.split(" [")[0]
    if "membership" in why:
        return "PESS: membership key set not known <= 8 from query text"
    if "compaction output feeds" in why:
        return "PESS: compaction output feeds a GPU gather"
    if "same task" in why:
        return "PESS: input is a gather/join output (gather/join/sort earlier in the same task)"
    if "source is" in why or "not on pipeline" in why or "follows" in why:
        return "PESS: input is an earlier pipeline's result / follows a join or group-by operator"
    return "PESS: operator attribution low/none (cannot tell -> not executable)"


V = {"opt": "optimistic", "pess": "pessimistic", "pscan": "pessimistic_scanchain"}


# ---------------------------------------------------------------- data
def launches(tag):
    A = json.load(open(f"{OUT}/attribution/launch_attribution_{tag}.json"))
    out = {}
    for q, r in A.items():
        L = []
        for inst, v in r["instances"].items():
            for x in v["launches"]:
                L.append(dict(x, inst=inst))
        L.sort(key=lambda x: (x["task"], x["t_launch"]))
        out[int(q)] = L
    return out


def busy_median(res, q):
    it = json.load(open(f"{res}/q{q}/nsys_iteration_breakdown.json"))
    return statistics.median(x["gpu_busy_ms"] for x in it), it


def union(iv):
    tot, cs, ce = 0, None, None
    for s, e in sorted(iv):
        if ce is None or s > ce:
            if ce is not None:
                tot += ce - cs
            cs, ce = s, e
        else:
            ce = max(ce, e)
    return tot + ((ce - cs) if ce is not None else 0)


def trace_detail(res, q, L):
    """union busy of the attributed iteration with and without each variant's E kernels; per-iteration optimistic share"""
    trace_events.RES = res
    c, w = trace_events.windows(q)
    names = dict(c.execute("select id, value from StringIds"))
    K = c.execute("select start, end, shortName, demangledName from CUPTI_ACTIVITY_KIND_KERNEL").fetchall()
    O = c.execute("select start, end from CUPTI_ACTIVITY_KIND_MEMCPY union all select start, end from CUPTI_ACTIVITY_KIND_MEMSET").fetchall()
    per_iter = []
    for lo, hi in w:
        ks = [(s, e, names[sn], names[dn]) for s, e, sn, dn in K if lo <= s < hi]
        tot = sum(e - s for s, e, _, _ in ks)
        eo = sum(e - s for s, e, sn, dn in ks if classify_opt(family(ncu_style(dn), sn), short(ncu_style(dn))[:160], q)[0] == "E")
        per_iter.append(dict(kernels=len(ks), kernel_ms=tot / 1e6, E_opt_share=eo / tot if tot else 0.0))
    lo, hi = w[-1]
    other = [(s, e) for s, e in O if lo <= s < hi]
    allk = [(x["gstart"], x["gstart"] + x["dur_ns"]) for x in L]
    u_all = union(allk + other)
    res_u = {}
    for v in V:
        keep = [(x["gstart"], x["gstart"] + x["dur_ns"]) for x in L if x["cls_" + v] != "E"]
        res_u[v] = (u_all - union(keep + other)) / 1e6
    return per_iter, u_all / 1e6, res_u


def wall_ms(res, q, scale):
    if scale == "SF1" and q != 1:
        return SUMM[q]["warm_ms"]
    return json.load(open(f"{res}/q{q}/timing.json"))["median_ms"]


SUMM = {d["q"]: d for d in json.load(open(f"{SF1RES}/summary/summary_data.json"))}
SETS = [("SF1", SF1RES, "sf1", list(range(2, 23))), ("SF1", SF1Q1RES, "sf1_q1", [1]),
        ("SF10", SF10RES, "sf10", list(range(1, 23)))]

rows, fam_tab = [], collections.defaultdict(lambda: {"launches": 0, "ms": 0.0, "queries": set()})
launch_rows = collections.defaultdict(list)
for scale, res, tag, qs in SETS:
    LA = launches(tag)
    for q in qs:
        L = LA[q]
        P = plan_ops(res, q)
        for x in L:
            nm = ncu_style(x["demangled"])
            x["family"] = family(nm, x["short"])
            x["name_short"] = short(nm)[:160]
        mark_roots(L, P)
        for i, x in enumerate(L):
            o = classify_opt(x["family"], x["name_short"], q)
            p = pessimistic(L, i, P, q, o)
            ps = pessimistic(L, i, P, q, o, scanchain=True)
            x["cls_opt"], x["why_opt"], x["cls_pess"], x["why_pess"] = o[0], o[1], p[0], p[1]
            x["cls_pscan"], x["why_pscan"] = ps
            for v, c_ in (("opt", o), ("pess", p), ("pscan", ps)):
                x["bucket_" + v] = bucket(x["family"], c_[0], c_[1])
            fk = (x["family"], o[0], o[1], p[0], pess_short(p[1]), ps[0], pess_short(ps[1]))
            ft = fam_tab[(scale,) + fk]
            ft["launches"] += 1; ft["ms"] += x["dur_ns"] / 1e6; ft["queries"].add(q)
            launch_rows[scale].append(dict(q=q, task=x["task"], exec_block=x["exec_block"], operator=x["inst"],
                                           confidence=x["confidence"], short=x["short"], family=x["family"],
                                           dur_us=round(x["dur_ns"] / 1e3, 3), cls_opt=o[0], why_opt=o[1],
                                           cls_pess=p[0], why_pess=p[1], cls_pscan=ps[0], why_pscan=ps[1],
                                           scan_root=int(x["root"]), scan_root_by_signature=int(x["root_by_signature"])))
        busy, it = busy_median(res, q)
        per_iter, u_all, u_red = trace_detail(res, q, L)
        kms = sum(x["dur_ns"] for x in L) / 1e6
        assert len(L) == it[-1]["kernels"], (scale, q, len(L), it[-1]["kernels"])
        for v in V:
            r = dict(query=f"Q{q}", scale=scale, variant=V[v],
                     batch_MB=77.2 if scale == "SF1" else 262.3, launches=len(L), kernel_ms=kms,
                     kernel_ms_iter_mean=statistics.mean(p_["kernel_ms"] for p_ in per_iter),
                     busy_ms=busy, wall_ms=wall_ms(res, q, scale), busy_union_attr_iter_ms=u_all)
            for c in "ENB":
                r[f"ms_{c}"] = sum(x["dur_ns"] for x in L if x["cls_" + v] == c) / 1e6
            r["ms_E_AST"] = sum(x["dur_ns"] for x in L if x["cls_" + v] == "E" and x["family"].startswith("AST")) / 1e6
            for b in BUCKETS:
                r[f"ms_N_{b}"] = sum(x["dur_ns"] for x in L if x["cls_" + v] == "N" and x["bucket_" + v] == b) / 1e6
            r["busy_removed_union_ms"] = u_red[v]
            r["E_opt_share_iter_min"] = min(p_["E_opt_share"] for p_ in per_iter)
            r["E_opt_share_iter_max"] = max(p_["E_opt_share"] for p_ in per_iter)
            rows.append(r)


def derive(r):
    k = r["kernel_ms"]
    d = dict(share_E=r["ms_E"] / k, share_N=r["ms_N"] / k, share_B=r["ms_B"] / k,
             AST_share_of_E=r["ms_E_AST"] / r["ms_E"] if r["ms_E"] else 0.0)
    for b in BUCKETS:
        d[f"share_N_{b}"] = r[f"ms_N_{b}"] / k
    d["busy_share_wall"] = r["busy_ms"] / r["wall_ms"]
    d["busy_removed_product_ms"] = d["share_E"] * r["busy_ms"]          # traced kernel share x traced busy
    d["busy_removed_kernelsum_ms"] = min(r["ms_E"], r["busy_ms"])        # coverage_realclock.py basis
    d["wall_bound_product"] = r["wall_ms"] / (r["wall_ms"] - d["busy_removed_product_ms"])
    d["wall_bound_kernelsum"] = r["wall_ms"] / (r["wall_ms"] - d["busy_removed_kernelsum_ms"])
    d["busy_bound_product"] = r["busy_ms"] / (r["busy_ms"] - d["busy_removed_product_ms"]) if r["busy_ms"] > d["busy_removed_product_ms"] else float("inf")
    d["busy_share_removed_union"] = r["busy_removed_union_ms"] / r["busy_union_attr_iter_ms"]
    return d


for r in rows:
    r.update(derive(r))

# check: SF1 family and optimistic class of every launch agree with kernel_fit/launches_all.csv + coverage.py
ref = collections.Counter()
for r in ns_c["L"]:
    ref[(int(r["q"]), r["family"], classify_sf1(r)[0])] += 1
mine = collections.Counter((x["q"], x["family"], x["cls_opt"]) for x in launch_rows["SF1"] if x["q"] != 1)
diff = {k: mine[k] - ref[k] for k in set(ref) | set(mine) if mine[k] != ref[k]}
print("SF1 check vs coverage.py (q, family, class) launch-count differences:", diff or "none")


def agg(sel, label, scale, variant):
    a = collections.Counter()
    for r in sel:
        for kk, v in r.items():
            if kk.startswith(("ms_", "kernel_ms", "busy_ms", "wall_ms", "busy_removed_union", "busy_union", "launches")):
                a[kk] += v
    s = dict(query=label, scale=scale, variant=variant, batch_MB=sel[0]["batch_MB"], **a)
    s.update(derive(s))
    # summed bounds use the per-query products (share_q x busy_q), not the pooled share x pooled busy
    s["busy_removed_product_ms"] = sum(r["busy_removed_product_ms"] for r in sel)
    s["busy_removed_kernelsum_ms"] = sum(r["busy_removed_kernelsum_ms"] for r in sel)
    s["wall_bound_product"] = s["wall_ms"] / (s["wall_ms"] - s["busy_removed_product_ms"])
    s["wall_bound_kernelsum"] = s["wall_ms"] / (s["wall_ms"] - s["busy_removed_kernelsum_ms"])
    s["busy_bound_product"] = s["busy_ms"] / (s["busy_ms"] - s["busy_removed_product_ms"])
    s["busy_share_removed_product"] = s["busy_removed_product_ms"] / s["busy_ms"]
    s["E_opt_share_iter_min"] = s["E_opt_share_iter_max"] = ""
    s["queries"] = " ".join(r["query"] for r in sel)
    return s


ALLROWS = list(rows)
for scale, qset, label in (("SF1", range(2, 23), "ALL_Q2-Q22"), ("SF1", range(1, 23), "ALL_Q1-Q22"),
                           ("SF10", range(2, 23), "ALL_Q2-Q22"), ("SF10", range(1, 23), "ALL_Q1-Q22"),
                           ("SF1", range(2, 23), "ALL_Q2-Q22_excl_Q16"), ("SF10", range(2, 23), "ALL_Q2-Q22_excl_Q16")):
    for variant in V.values():
        sel = [r for r in rows if r["scale"] == scale and r["variant"] == variant and int(r["query"][1:]) in qset
               and not (label.endswith("excl_Q16") and r["query"] == "Q16")]
        ALLROWS.append(agg(sel, label, scale, variant))
for r in rows:
    r["busy_share_removed_product"] = r["busy_removed_product_ms"] / r["busy_ms"]
    r["queries"] = r["query"]

cols = ["query", "scale", "variant", "batch_MB", "queries", "launches", "kernel_ms", "kernel_ms_iter_mean", "busy_ms", "wall_ms",
        "busy_share_wall", "ms_E", "ms_N", "ms_B", "share_E", "share_N", "share_B"] + [f"share_N_{b}" for b in BUCKETS] + \
       ["ms_E_AST", "AST_share_of_E", "busy_removed_product_ms", "busy_share_removed_product", "busy_removed_kernelsum_ms",
        "busy_union_attr_iter_ms", "busy_removed_union_ms", "busy_share_removed_union", "wall_bound_product",
        "wall_bound_kernelsum", "busy_bound_product", "E_opt_share_iter_min", "E_opt_share_iter_max"]
with open(f"{OUT}/coverage_sf1_sf10.csv", "w", newline="") as f:
    w = csv.writer(f); w.writerow(cols)
    for r in sorted(ALLROWS, key=lambda r: (r["scale"], r["variant"], r["query"].startswith("ALL"), int(r["query"][1:]) if r["query"][1:].isdigit() else 0, r["query"])):
        w.writerow([round(r[c], 5) if isinstance(r[c], float) else r[c] for c in cols])

with open(f"{OUT}/coverage_families_variants.csv", "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["scale", "family", "class_optimistic", "reason_optimistic", "class_pessimistic", "reason_pessimistic",
                "class_pessimistic_scanchain", "reason_pessimistic_scanchain", "launches", "kernel_ms", "queries", "rule_source"])
    for (scale, fam, co, wo, cp, wp, cs, ws), v in sorted(fam_tab.items(), key=lambda kv: (kv[0][0], -kv[1]["ms"])):
        src_ = "NEW (no SF1 rule)" if fam in NEW_RULES else "coverage.py"
        w.writerow([scale, fam, co, wo, cp, wp, cs, ws, v["launches"], round(v["ms"], 4), " ".join(f"Q{q}" for q in sorted(v["queries"])), src_])

for scale, L in launch_rows.items():
    with open(f"{OUT}/coverage_launches_{scale}.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(L[0])); w.writeheader(); w.writerows(L)

known = set(BOOK) | set(EXEC) | set(NOTEXEC) | set(ns_c["GROUPBY_FAMS"]) | {
    "for_each: binop mul/div", "cub reduce: block partial (min/max, sum)", "transform: misc elementwise (not/unique flag/other)",
    "cub select: other", "transform: cast decimal/wide (to/from int128, fixed_point)"}
new_seen = {}
for scale, L in launch_rows.items():
    for x in L:
        if x["family"] not in known:
            d = new_seen.setdefault(x["family"], {"class": x["cls_opt"], "reason": x["why_opt"], "launches": {}, "ms": {}, "queries": set()})
            d["launches"][scale] = d["launches"].get(scale, 0) + 1
            d["ms"][scale] = d["ms"].get(scale, 0) + x["dur_us"] / 1e3
            d["queries"].add(f"{scale}:Q{x['q']}")
for d in new_seen.values():
    d["queries"] = sorted(d["queries"])
json.dump({"new_families": new_seen, "rows": ALLROWS}, open(f"{OUT}/coverage_rows_all.json", "w"), indent=1, default=str)

# ---------------------------------------------------------------- print
for r in ALLROWS:
    if not r["query"].startswith("ALL"):
        continue
    print(f"{r['scale']:4s} {r['variant']:11s} {r['query']:22s} kern {r['kernel_ms']:8.2f} busy {r['busy_ms']:8.2f} wall {r['wall_ms']:7.1f} "
          f"E {100*r['share_E']:5.1f}% B {100*r['share_B']:4.1f}% | sort {100*r['share_N_sort']:4.1f} hash {100*r['share_N_hash_membership']:4.1f} "
          f"join {100*r['share_N_joins']:4.1f} str {100*r['share_N_strings']:4.1f} gath {100*r['share_N_gather']:4.1f} oth {100*r['share_N_other']:4.1f} "
          f"nonloc {100*r['share_N_nonlocal_input']:4.1f} | AST/E {100*r['AST_share_of_E']:4.1f}% | busy-removed {100*r['busy_share_removed_product']:4.1f}% "
          f"wall x{r['wall_bound_product']:.4f} (ksum x{r['wall_bound_kernelsum']:.4f}) busy x{r['busy_bound_product']:.3f}")
print("new families:", json.dumps(new_seen, default=str))

# ---------------------------------------------------------------- bounds.json
def pick(scale, variant, query):
    return next(r for r in ALLROWS if r["scale"] == scale and r["variant"] == variant and r["query"] == query)


KEYS = ["kernel_ms", "busy_ms", "wall_ms", "share_E", "share_N", "share_B"] + [f"share_N_{b}" for b in BUCKETS] + \
       ["AST_share_of_E", "ms_E", "ms_E_AST", "busy_removed_product_ms", "busy_share_removed_product", "busy_removed_kernelsum_ms",
        "busy_share_removed_union", "wall_bound_product", "wall_bound_kernelsum", "busy_bound_product"]
B = {"basis": {
    "kernel time": "sum of real-clock nsys kernel durations of ONE warm iteration per query (the last measured iteration "
                   "of the nsys run, the one operator attribution uses); per-launch, not union",
    "share_E": "executable kernel time / kernel time (pooled over the query set)",
    "busy_ms": "traced GPU-busy time: union of kernel+memcpy+memset intervals in the Sirius engine window, median of the 5 "
               "measured nsys iterations (nsys_iteration_breakdown.json; for SF1 Q2-Q22 identical to summary_data.json gpu_busy_ms)",
    "wall_ms": "untraced warm wall time per query, median of 12 timed iterations (timing.json median_ms; SF1 Q2-Q22 summary_data.json warm_ms); 1 ms timer resolution",
    "busy_removed_product_ms": "per query: share_E(q) x busy_ms(q), summed over queries = 'traced kernel share x traced busy'",
    "busy_removed_kernelsum_ms": "per query: min(executable kernel ms, busy ms), summed = basis of sim/combined/coverage_realclock.py",
    "busy_share_removed_union": "busy union of the attributed iteration minus busy union with executable kernels deleted (other kernels/copies not moved) / busy union",
    "wall_bound_product": "sum wall / (sum wall - sum busy_removed_product): Amdahl bound on summed untraced wall time with executable kernel time -> 0",
    "wall_bound_kernelsum": "same with busy_removed_kernelsum",
    "busy_bound_product": "sum busy / (sum busy - sum busy_removed_product): Amdahl bound on summed GPU-busy time",
    "batch": "SF1: original SF1 pipeline yaml (0.25 pool) -> 77.2 MB scan batches; SF10: 0.85 pool -> 262.3 MB batches (sf10_main); SF1 Q1 from sf10_scaling/q1/sf1_sf1pipe (77.2 MB)",
    "queries": "SF1 Q2-Q22 = the paper's set; SF10 all 22 ran; ALL_Q2-Q22 is the like-for-like comparison",
    "what is modeled": "class of each kernel (rules), executable time -> 0, everything else (host time, other kernels) unchanged"},
    "variants": {
    "optimistic": "sim/combined/coverage.py rules applied per launch (families from kernel_fit/build_family_table.py); Q1 small-group rule added (4 groups)",
    "pessimistic": "optimistic E launches stay E only if: not a membership probe (key set from a join build side, size unknown from query text); "
                   "not a compaction whose output feeds a GPU gather; and the input is base-table data: the launch is a scan-filter root "
                   "(AST/compare of a GPU_SCAN/FILTER/DYNAMIC_FILTER on a pipeline that starts at a scan, high/medium attribution confidence, "
                   "or same kernel+block with grid within 10% of such a root = another batch, inferred) or it lies on such a scan chain "
                   "with no gather/join/sort launch earlier in the same task since the last root. Group-by kernels: <= 8 result groups "
                   "(as optimistic) AND base-table input. Low/none attribution confidence -> not executable (cannot tell).",
    "pessimistic_scanchain": "sensitivity: as pessimistic, but the gathers that follow the scan filter's own compaction do not make "
                             "the downstream scan-chain operators non-local (a masked plan would run them under the mask)"}}
B["coverage"] = {}
for scale in ("SF1", "SF10"):
    for label in ("ALL_Q2-Q22", "ALL_Q1-Q22", "ALL_Q2-Q22_excl_Q16"):
        for v in V.values():
            r = pick(scale, v, label)
            B["coverage"][f"{scale}|{label}|{v}"] = {k: r[k] for k in KEYS} | {"queries": r["queries"]}
B["per_query_SF10"] = {}
for q in range(1, 23):
    B["per_query_SF10"][f"Q{q}"] = {v: {k: pick("SF10", v, f"Q{q}")[k] for k in KEYS + ["E_opt_share_iter_min", "E_opt_share_iter_max", "launches"]}
                                    for v in V.values()}
B["per_query_SF1"] = {f"Q{q}": {v: {k: pick("SF1", v, f"Q{q}")[k] for k in ("share_E", "wall_bound_product", "busy_ms", "wall_ms", "kernel_ms")}
                                for v in V.values()} for q in range(1, 23)}
# pessimistic rule effects: optimistic-E kernel time moved to N, by rule, as share of kernel time
eff = {}
for scale in ("SF1", "SF10"):
    for label, qs in (("ALL_Q2-Q22", range(2, 23)), ("ALL_Q1-Q22", range(1, 23))):
        Ls = [x for x in launch_rows[scale] if x["q"] in qs]
        tot = sum(x["dur_us"] for x in Ls)
        for v in ("pess", "pscan"):
            c = collections.Counter()
            for x in Ls:
                if x["cls_opt"] == "E" and x["cls_" + v] == "N":
                    c[pess_short(x["why_" + v])] += x["dur_us"]
            eff[f"{scale}|{label}|{V[v]}"] = {k: round(val / tot, 5) for k, val in c.most_common()}
        sig = [x for x in Ls if x["scan_root_by_signature"]]
        eff[f"{scale}|{label}|roots_inferred_by_signature"] = {"launches": len(sig), "share_of_kernel_time": round(sum(x["dur_us"] for x in sig) / tot, 5)}
        lowc = [x for x in Ls if x["cls_opt"] == "E" and x["confidence"] in ("low", "none")]
        eff[f"{scale}|{label}|optimistic_E_with_low_or_no_attribution"] = {"launches": len(lowc), "share_of_kernel_time": round(sum(x["dur_us"] for x in lowc) / tot, 5)}
B["pessimistic_rule_effects_share_of_kernel_time"] = eff
# sort and the Q16 block sorts
srt = {}
for scale in ("SF1", "SF10"):
    for label, qs in (("ALL_Q2-Q22", range(2, 23)), ("ALL_Q1-Q22", range(1, 23))):
        Ls = [x for x in launch_rows[scale] if x["q"] in qs]
        tot = sum(x["dur_us"] for x in Ls)
        bs = [x for x in Ls if x["q"] == 16 and x["family"] == "sort: merge-sort block sort"]
        srt[f"{scale}|{label}"] = {
            "sort_families_share": sum(x["dur_us"] for x in Ls if x["family"].startswith("sort:")) / tot,
            "Q16_block_sort_launches": len(bs), "Q16_block_sort_ms": sum(x["dur_us"] for x in bs) / 1e3,
            "Q16_block_sort_share_of_kernel_time": sum(x["dur_us"] for x in bs) / tot,
            "Q16_block_sort_us_each": [x["dur_us"] for x in bs],
            "all_block_sort_share": sum(x["dur_us"] for x in Ls if x["family"] == "sort: merge-sort block sort") / tot,
            "top_families": [(f, round(v / tot, 4)) for f, v in collections.Counter(
                {f: sum(x["dur_us"] for x in Ls if x["family"] == f) for f in {x["family"] for x in Ls}}).most_common(8)]}
B["sort_and_Q16"] = srt
B["new_families"] = new_seen
json.dump(B, open(f"{OUT}/bounds.json", "w"), indent=1, default=str)
for k, v in srt.items():
    print(k, {kk: (round(vv, 4) if isinstance(vv, float) else vv) for kk, vv in v.items() if kk != "top_families"})
    print("   top:", v["top_families"][:6])
for k, v in eff.items():
    print(k, v)
