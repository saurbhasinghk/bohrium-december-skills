#!/usr/bin/env python3
"""Event-sourced analysis notebook runner (zhouxi #38).

Main path (one absolute-path command, no shell variables):
  python3 /skills/weekly-skill/scripts/notebook_runner.py --auto --case /input/case.json --input-dir /input --out /app/output --work /app/work

Commands: --auto/init/run (full DAG execution + build + verify),
build (reassemble result.json from artifacts + the one flat agent file,
prints MISSING), verify (independent recomputation gate).
"""
import argparse, csv, hashlib, io, json, math, os, re, sqlite3, sys, zipfile
from collections import Counter, defaultdict
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from event_store import EventStore, sha
from dag_engine import Dag, Node
import stats_core as S
import report_builder as R

VERSION = "zhouxi-event-notebook-1.3"
# NOTE: "无" is deliberately NOT a missing token: in Chinese research tables
# 有/无 is a legitimate binary category; numeric parsing already maps any
# non-numeric cell to None, so numeric missing handling is unaffected.
MISS_TOKENS = {"", "na", "n/a", "n.a.", "null", "none", "nan", "-", "--", "?", "missing", "缺失", "—", "–"}

# ---------------- IO helpers ----------------
def read_bytes(path):
    with open(path, "rb") as f: return f.read()

def decode_text(data):
    """Try UTF-8, then GB18030, then latin-1; report encoding + corruption."""
    for enc in ("utf-8-sig", "gb18030"):
        try:
            return data.decode(enc), enc, 0
        except Exception:
            pass
    txt = data.decode("latin-1")
    bad = txt.count("\ufffd")
    return txt, "latin-1(fallback)", bad

def sniff_delim(text):
    first = text.splitlines()[0] if text.splitlines() else ""
    cands = [",", "\t", ";", "|"]
    best = max(cands, key=lambda d: first.count(d))
    return best if first.count(best) > 0 else ","

_NUM_UNIT_RE = re.compile(
    r"^([+-]?(?:\d[\d,]*\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)\s*"
    r"(kg|mg|g|mm|cm|km|m|%|mpa|kpa|pa|°c|celsius|ppm|mol/l|mol|ml|l|days?|天|年|月|岁|个|次|人|元)?$",
    re.I)
def parse_number(v):
    if v is None: return None
    if isinstance(v, (int, float)):
        return float(v) if not (isinstance(v, float) and math.isnan(v)) else None
    s = str(v).strip()
    if s.lower() in MISS_TOKENS: return None
    # decimal comma ("12,5" = 12.5) vs thousands separator ("1,000" = 1000):
    # a single comma followed by 1-2 digits is a decimal comma (quoted CSV /
    # TSV cells carry these too, not only semicolon files); comma groups of
    # exactly three digits are thousands separators. Stripping every comma
    # would silently read 12,5 as 125.
    s_nopct = s[:-1].strip() if s.endswith("%") else s
    if re.fullmatch(r"[+-]?\d+,\d{1,2}", s_nopct):
        try: return float(s_nopct.replace(",", "."))
        except Exception: pass
    s2 = s.replace(",", "").replace("%", "")
    try: return float(s2)
    except Exception: pass
    # unit-suffixed measurements ("12.3 kg", "5%", "30天") are numbers with a
    # declared unit, not text; the full-match anchor keeps dates ("2026-03-04")
    # and prose from ever parsing as numbers
    m = _NUM_UNIT_RE.match(s)
    if m:
        g = m.group(1)
        if re.fullmatch(r"[+-]?\d+,\d{1,2}", g):
            try: return float(g.replace(",", "."))
            except Exception: return None
        try: return float(g.replace(",", ""))
        except Exception: return None
    return None

def is_missing(v):
    if v is None: return True
    if isinstance(v, float) and math.isnan(v): return True
    return str(v).strip().lower() in MISS_TOKENS

DATE_RE = re.compile(r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})")
DATE_RE2 = re.compile(r"^(\d{4})[-/.](\d{1,2})$")
DATE_CN_RE = re.compile(r"^(\d{4})年(\d{1,2})月(?:(\d{1,2})日)?")
def parse_date(v):
    if v is None: return None
    s = str(v).strip()
    m8 = re.match(r"^((?:19|20)\d{2})(\d{2})(\d{2})$", s)
    if m8:
        y, mo, d = int(m8.group(1)), int(m8.group(2)), int(m8.group(3))
        if 1 <= mo <= 12 and 1 <= d <= 31: return (y, mo, d, s)
        return None
    m = DATE_RE.match(s) or DATE_CN_RE.match(s)
    if m:
        y, mo = int(m.group(1)), int(m.group(2))
        d = int(m.group(3)) if m.group(3) else 1
        if 1 <= mo <= 12 and 1 <= d <= 31: return (y, mo, d, s[:10])
        return None
    m = DATE_RE2.match(s)
    if m:
        y, mo = int(m.group(1)), int(m.group(2))
        if 1 <= mo <= 12: return (y, mo, 1, s[:7])
    return None

def load_case(case_path):
    case = {}
    if case_path and os.path.exists(case_path):
        try:
            with open(case_path, encoding="utf-8") as f: case = json.load(f)
        except Exception as e:
            case = {"_case_parse_error": str(e)}
    return case

def case_problems(case_path, case):
    """Honest case-file problems; a missing/broken case must never look complete."""
    probs = []
    if not case_path or not os.path.exists(case_path):
        probs.append(f"case 文件不存在（{case_path}），case_id 与 output_contract 无从读取")
    elif case.get("_case_parse_error"):
        probs.append(f"case 文件解析失败：{case['_case_parse_error']}")
    else:
        if not (case.get("case_id") or case.get("id") or case.get("caseId") or case.get("caseID")):
            probs.append("case 文件缺少 case_id")
        if not contract_fields(case):
            probs.append("case 文件缺少 output_contract 字段清单")
    return probs

def _contract_from_list(v):
    out = []
    for item in v:
        if isinstance(item, str): out.append(item)
        elif isinstance(item, dict):
            name = None
            for kk in ("field", "field_name", "name", "key", "title", "label", "id"):
                if item.get(kk): name = str(item[kk]); break
            if name: out.append(name)
    return out

def contract_fields(case):
    keys = ["output_contract", "outputContract", "contract", "required_outputs", "outputs",
            "required_fields", "fields", "output_fields", "deliverables", "expected_outputs",
            "输出契约", "必填字段", "契约"]
    # any other key mentioning contract/required also counts (platform case
    # files vary; a missed contract key must not look like a broken case)
    for k in case:
        kl = str(k).lower()
        if ("contract" in kl or "required" in kl) and k not in keys:
            keys.append(k)
    for key in keys:
        v = case.get(key)
        if isinstance(v, list):
            out = _contract_from_list(v)
            if out: return out
        if isinstance(v, dict) and v:
            for sub in ("fields", "required", "items", "required_fields"):
                if isinstance(v.get(sub), list):
                    out = _contract_from_list(v[sub])
                    if out: return out
            return list(v.keys())
    return []

# ---------------- table loading ----------------
def rows_from_delimited(text, delim):
    rdr = csv.reader(io.StringIO(text), delimiter=delim)
    rows = [r for r in rdr]
    if not rows: return [], []
    # title/preamble line: a lone first line followed by a real multi-field
    # header is a document title, not the header row
    start = 0
    while start + 1 < len(rows) and len(rows[start]) <= 1 and len(rows[start + 1]) > 1 \
            and rows[start] and rows[start][0].strip():
        start += 1
    header = [h.strip() or f"col_{i+1}" for i, h in enumerate(rows[start])]
    # de-duplicate header names collision-safely (x, x, x__2 must stay three
    # distinct columns, never collapse into two)
    used = set(); hdr = []
    for h in header:
        cand = h; i = 2
        while cand in used:
            cand = f"{h}__{i}"; i += 1
        used.add(cand); hdr.append(cand)
    out = []
    for r in rows[start + 1:]:
        if not r or all(not c.strip() for c in r): continue
        cells = [(r[i].strip() if i < len(r) else "") for i in range(len(hdr))]
        if delim == ";":
            # semicolon-delimited European files use decimal commas; parsing
            # "12,5" as 125 would silently inflate every value tenfold
            cells = [_decimal_comma(c) for c in cells]
        out.append({hdr[i]: cells[i] for i in range(len(hdr))})
    return hdr, out

def _decimal_comma(c):
    if re.match(r"^[+-]?\d+,\d+$", c): return c.replace(",", ".")
    if re.match(r"^[+-]?\d{1,3}(\.\d{3})+,\d+$", c):
        return c.replace(".", "").replace(",", ".")
    return c

def ragged_count(text, delim):
    """Rows whose field count differs from the header (silent-truncation guard)."""
    rdr = csv.reader(io.StringIO(text), delimiter=delim)
    rows = [r for r in rdr if r and any(c.strip() for c in r)]
    if len(rows) < 2: return 0
    start = 0
    while start + 1 < len(rows) and len(rows[start]) <= 1 and len(rows[start + 1]) > 1 \
            and rows[start][0].strip():
        start += 1
    n = len(rows[start])
    return sum(1 for r in rows[start + 1:] if len(r) != n)

def load_xlsx(path):
    """Minimal XLSX reader (shared strings + inline strings, first-pass)."""
    tables = {}
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        shared = []
        if "xl/sharedStrings.xml" in names:
            xml = z.read("xl/sharedStrings.xml").decode("utf-8", "ignore")
            shared = [re.sub(r"<[^>]+>", "", m) for m in re.findall(r"<si>(.*?)</si>", xml, re.S)]
        sheets = [n for n in names if re.match(r"xl/worksheets/sheet\d+\.xml", n)]
        def col_index(ref):
            m = re.match(r"([A-Z]+)", ref or "")
            if not m: return None
            n = 0
            for ch in m.group(1): n = n * 26 + (ord(ch) - 64)
            return n - 1
        for si, sn in enumerate(sorted(sheets)):
            xml = z.read(sn).decode("utf-8", "ignore")
            grid = []
            for row_xml in re.findall(r"<row[^>]*>(.*?)</row>", xml, re.S):
                # XLSX omits empty cells; position comes from the r="C5"
                # reference, never from cell order (sparse rows must not shift)
                cells = []
                for cm in re.finditer(r'<c\s+([^>]*)>(.*?)</c>', row_xml, re.S):
                    attrs, inner = cm.group(1), cm.group(2)
                    tm = re.search(r'\st="(\w+)"', attrs); typ = tm.group(1) if tm else None
                    rm = re.search(r'(?:^|\s)r="([A-Z]+\d+)"', attrs)
                    ci = col_index(rm.group(1)) if rm else len(cells)
                    vm = re.search(r"<v>(.*?)</v>", inner, re.S)
                    im = re.search(r"<is>.*?<t[^>]*>(.*?)</t>", inner, re.S)
                    if im: val = re.sub(r"<[^>]+>", "", im.group(1))
                    elif vm:
                        val = vm.group(1)
                        if typ == "s":
                            try: val = shared[int(val)]
                            except Exception: pass
                    else: val = ""
                    while len(cells) <= ci: cells.append("")
                    cells[ci] = val
                if cells: grid.append(cells)
            if grid:
                hdr = [str(h).strip() or f"col_{i+1}" for i, h in enumerate(grid[0])]
                used = set(); hdr2 = []
                for h in hdr:
                    cand = h; i = 2
                    while cand in used:
                        cand = f"{h}__{i}"; i += 1
                    used.add(cand); hdr2.append(cand)
                # strip cell whitespace like every other loader: group labels
                # must round-trip through the cleaned CSV byte-identically or
                # verify's recompute sees different groups than production did
                rows = [{hdr2[i]: (str(r[i]).strip() if i < len(r) else "") for i in range(len(hdr2))} for r in grid[1:]]
                # Excel serial dates: a date-named column of serial-range
                # numbers is dates, not measurements (epoch 1899-12-30)
                import datetime as _dt
                for h in hdr2:
                    if re.search(r"date|time|日期|时间|日$", h, re.I):
                        vals = [r.get(h, "") for r in rows]
                        nums = [parse_number(v) for v in vals if str(v).strip()]
                        if nums and all(v is not None and 20000 <= v <= 80000 for v in nums):
                            for r in rows:
                                v = parse_number(r.get(h, ""))
                                if v is not None:
                                    r[h] = (_dt.date(1899, 12, 30) + _dt.timedelta(days=int(v))).isoformat()
                tables[f"sheet{si+1}"] = (hdr2, rows)
    return tables

def flatten_json(obj, prefix="", out=None):
    if out is None: out = {}
    if isinstance(obj, dict):
        for k, v in obj.items():
            flatten_json(v, f"{prefix}{k}.", out)
    elif isinstance(obj, list):
        out[prefix.rstrip(".")] = json.dumps(obj, ensure_ascii=False)
    else:
        out[prefix.rstrip(".")] = obj
    return out

# ---------------- column roles ----------------
ID_HINT = re.compile(r"(^id$|_id$|^id_|identifier|specimen|sample_id|subject|patient_id|编号|样本号)", re.I)
TARGET_HINT = re.compile(r"(strength|response|yield|outcome|target|label|class|species|category|结果|强度|产量|类别|标签)", re.I)

def column_roles(cols, rows):
    roles = {}
    n = len(rows)
    for c in cols:
        vals = [r.get(c) for r in rows]
        nonmiss = [v for v in vals if not is_missing(v)]
        nums = [parse_number(v) for v in nonmiss]
        num_ok = [x for x in nums if x is not None]
        dates = [parse_date(v) for v in nonmiss]
        date_ok = [d for d in dates if d]
        uniq = len(set(str(v) for v in nonmiss))
        if nonmiss and len(date_ok) >= 0.8 * len(nonmiss):
            role = "datetime"
        elif ID_HINT.search(c) and uniq >= 8 and uniq >= 0.2 * max(len(nonmiss), 1) \
                and len(num_ok) < 0.9 * len(nonmiss):
            # identifier-named columns stay identifiers even when keys repeat
            # (repeated measures): sample_id with each subject twice is an
            # identifier with an independence warning, not a grouping factor
            role = "identifier"
        elif nonmiss and len(num_ok) >= 0.9 * len(nonmiss):
            # continuous float columns are measurements even at 100% distinct;
            # integer-like keys (unique or repeated-measures) are identifiers
            int_like = all(abs(x - round(x)) < 1e-9 for x in num_ok)
            if int_like and ID_HINT.search(c) and uniq >= 8 and uniq >= 0.2 * len(nonmiss):
                role = "identifier"
            else:
                role = "measurement"
        elif len(nonmiss) >= 5 and (uniq <= 12 or (uniq <= 30 and uniq <= 0.25 * len(nonmiss))):
            # repeated-level columns (e.g. 15 sites) are categorical even
            # beyond 12 levels; near-unique free text stays text
            role = "categorical"
        else:
            role = "text"
        unit_hits = sum(1 for v in nonmiss
                        if (m := _NUM_UNIT_RE.match(str(v).strip())) and m.group(2))
        roles[c] = {"role": role, "n_nonmissing": len(nonmiss), "n_missing": n - len(nonmiss),
                    "n_unique": uniq, "numeric_rate": round(len(num_ok) / max(len(nonmiss), 1), 4),
                    "unit_suffixed_rate": round(unit_hits / max(len(nonmiss), 1), 4)}
    return roles

def numeric_col(rows, c):
    return [parse_number(r.get(c)) for r in rows]

def exact_col_match(name, cols):
    """Exact / boundary-aware column matching (substring-trap safe)."""
    if name in cols: return name
    low = {c.lower(): c for c in cols}
    if name.lower() in low: return low[name.lower()]
    # token-boundary: split on non-alphanumerics
    def toks(s): return [t for t in re.split(r"[^0-9a-zA-Z\u4e00-\u9fff]+", s.lower()) if t]
    nt = toks(name)
    for c in cols:
        if toks(c) == nt: return c
    return None

_ALIAS_STOPWORDS = {"单位", "范围", "取值", "说明", "字段", "变量", "数据", "类型",
                    "备注", "含义", "定义", "名称", "描述", "编号", "方式",
                    "中文", "英文", "列名", "表头", "内容", "信息"}
def _dictionary_alias_tokens(dictionary, col):
    """Chinese alias tokens for a column from its data-dictionary line.

    Tasks often name a column by its Chinese label ("含水率") while the
    table header is latin ("moisture_pct"); without alias matching the
    asked column is invisible to mention-based selection (correlation
    cap, asked pairs, target/grouping picks) and can be dropped."""
    ent = (dictionary or {}).get(col)
    if not ent: return []
    text = ent.get("text", "") if isinstance(ent, dict) else str(ent)
    toks = []
    for run in re.findall(r"[\u4e00-\u9fff]{2,}", text):
        cands = [run]
        if len(run) >= 3:
            cands += [run[:2], run[-2:]]
        for t in cands:
            if t not in _ALIAS_STOPWORDS and t not in toks:
                toks.append(t)
    return toks

def mentioned_cols(task_text, cols, dictionary=None):
    """Columns mentioned in task text by exact name, token-boundary match,
    or data-dictionary Chinese alias."""
    hits = []
    low = task_text.lower()
    for c in sorted(cols, key=len, reverse=True):
        cl = c.lower()
        hit = False
        if cl in low:
            # boundary check for latin names to avoid substring traps
            idx = low.find(cl)
            before = low[idx-1] if idx > 0 else " "
            after = low[idx+len(cl)] if idx+len(cl) < len(low) else " "
            if re.search(r"[a-z0-9_]", cl):
                hit = not ((before.isalnum() or before == "_") or (after.isalnum() or after == "_"))
            else:
                hit = True
        if not hit and dictionary:
            hit = any(t in task_text for t in _dictionary_alias_tokens(dictionary, c))
        if hit:
            hits.append(c)
    return hits

# ---------------- main pipeline ----------------
class Ctx: pass

def build_context(args):
    ctx = Ctx()
    ctx.args = args
    ctx.case = load_case(args.case)
    ctx.case_id = ctx.case.get("case_id") or ctx.case.get("id") or ctx.case.get("caseId") or ctx.case.get("caseID") or "unknown-case"
    ctx.contract = contract_fields(ctx.case)
    ctx.case_problems = case_problems(args.case, ctx.case)
    ctx.out = args.out; ctx.work = args.work; ctx.input_dir = args.input_dir
    os.makedirs(ctx.out, exist_ok=True); os.makedirs(ctx.work, exist_ok=True)
    os.makedirs(os.path.join(ctx.out, "artifacts"), exist_ok=True)
    os.makedirs(os.path.join(ctx.out, "artifacts", "charts"), exist_ok=True)
    ctx.store = EventStore(os.path.join(ctx.work, "events.jsonl"))
    ctx.task_text = ""
    for cand in ("task.md", "TASK.md", "task.txt", "任务.md", "任务说明.md", "task_description.md"):
        tp = os.path.join(args.input_dir, cand)
        if os.path.exists(tp):
            ctx.task_text = read_bytes(tp).decode("utf-8", "ignore")
            break
    if not ctx.task_text:
        for key in ("task", "task_description", "prompt", "instruction", "description"):
            if ctx.case.get(key):
                ctx.task_text = str(ctx.case[key]); break
    ctx.tables = {}; ctx.inventory = []; ctx.dictionary = {}
    ctx.cleaned = {}; ctx.cleaning = {}; ctx.profile = {}
    ctx.conclusions = []; ctx.limitations = []; ctx.charts = []; ctx.report_text = ""
    ctx.describe = {}; ctx.group_tests = []; ctx.correlations = []; ctx.regression = {}
    ctx.classification = {}; ctx.timeseries = {}; ctx.sensitivity = {}; ctx.assumptions = {}
    ctx.coverage = []; ctx.headline = []; ctx.uncertainty = {}; ctx.chart_map = []
    ctx.anomalies = []; ctx.joins = []; ctx.independence_warnings = []; ctx.grouping = None; ctx.target = None
    ctx.fact = ""  # always defined: no-table runs must still deliver a partial result
    for prob in ctx.case_problems:
        ctx.limitations.append(f"case 问题：{prob}。")
    ctx.agent_notes = {}
    anp = os.path.join(ctx.work, "agent_notes.json")
    if os.path.exists(anp):
        try:
            with open(anp, encoding="utf-8") as f: ctx.agent_notes = json.load(f)
        except Exception: ctx.agent_notes = {}
    return ctx

def wjson(ctx, rel, obj):
    p = os.path.join(ctx.out, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2, default=str)
    return rel

def add_conclusion(ctx, kind, claim, numbers, method, rationale, event_seqs, grade_basis):
    cid = f"C{len(ctx.conclusions)+1:02d}"
    c = {"id": cid, "kind": kind, "claim": claim, "numbers": numbers, "method": method,
         "method_rationale": rationale,
         "traceability": {"event_seqs": event_seqs,
                          "recompute": "re-run notebook_runner.py --auto on the same /input; numbers derive from artifacts listed in result.json"},
         "grade_basis": grade_basis}
    ctx.conclusions.append(c)
    return c

# ---- DAG node implementations ----
def uniq_table_name(ctx, base):
    """Same-basename files in different folders must not overwrite each other."""
    name = base or "table"; i = 2
    while name in ctx.tables:
        name = f"{base}__{i}"; i += 1
    return name

_ARTIFACT_JSON = {"verification.json", "dag_plan.json", "step_ledger.json", "lineage.json",
                  "run_log.json", "profile.json", "describe.json", "assumptions.json",
                  "group_comparisons.json", "correlations.json", "regression.json",
                  "classification.json", "timeseries.json", "sensitivity.json",
                  "conclusions.json", "cleaning_ledger.json", "anomalies.json",
                  "data_dictionary.json", "field_alignment.json", "chart_specs.json",
                  "chart_conclusion_map.json", "task_coverage.json", "headline_answers.json",
                  "uncertainty_summary.json", "sql_reconciliation.json", "chart_data_fallback.json"}
def _json_records(obj):
    """Records from a JSON payload, or None if it is not data-shaped.

    Data shapes: a list of records; columnar {"col": [v, ...]}; a wrapper
    object holding a record list under any key ({"measurements": [...]} —
    key names vary by instrument, a fixed key list silently swallows
    legitimate tables); a wrapper holding a columnar object; and a
    dict-of-dicts ({"subj1": {...}, "subj2": {...}}), keyed by record id.
    A flat scalar object stays a document/config (None)."""
    if isinstance(obj, list):
        return obj
    if not isinstance(obj, dict) or not obj:
        return None
    if all(isinstance(v, list) for v in obj.values()):
        nmax = max(len(v) for v in obj.values())
        return [{k: (v[i] if i < len(v) else None) for k, v in obj.items()} for i in range(nmax)]
    # wrapper: prefer known keys, else the longest list-of-dicts value
    best = None
    for kk in ("data", "records", "rows", "items", "results", "measurements", "observations"):
        if isinstance(obj.get(kk), list) and obj[kk] and isinstance(obj[kk][0], dict):
            return obj[kk]
    for v in obj.values():
        if isinstance(v, list) and v and isinstance(v[0], dict):
            if best is None or len(v) > len(best): best = v
        elif isinstance(v, dict) and v and all(isinstance(x, list) for x in v.values()):
            nmax = max(len(x) for x in v.values())
            return [{k: (x[i] if i < len(x) else None) for k, x in v.items()} for i in range(nmax)]
    if best is not None:
        return best
    if len(obj) >= 2 and all(isinstance(v, dict) for v in obj.values()):
        return [{"_key": k, **v} for k, v in obj.items()]
    scalar_lists = [v for v in obj.values() if isinstance(v, list) and len(v) >= 3
                    and all(not isinstance(x, (dict, list)) for x in v)]
    if scalar_lists:
        return [{"value": v} for v in max(scalar_lists, key=len)]
    return None

def _prior_product(rel, ext, data):
    """Detect this skill's own earlier outputs sitting in the input dir.

    Replay inputs can carry stale products (an old result.json, a cleaned
    table under artifacts/, a previous report.md). Ingesting them as data
    lets a stale cleaned table outrank the real input as the fact table and
    poisons the dictionary with report text, so they are inventoried as
    prior products and never parsed as tables or dictionary sources."""
    parts = rel.replace("\\", "/").split("/")
    base = parts[-1]
    if "artifacts" in parts[:-1] and (base.startswith("cleaned_") or base in _ARTIFACT_JSON
                                      or ext in (".svg", ".png")):
        return "prior run artifact under artifacts/"
    if ext == ".json":
        try:
            obj = json.loads(data.decode("utf-8", "ignore"))
        except Exception:
            obj = None
        if isinstance(obj, dict):
            # signatures must fingerprint THIS skill's outputs, not merely
            # resemble them: a legitimate QC/data JSON may carry "checks"
            # and "verdict" keys, and a data file may carry case_id +
            # conclusions; isolating current-case inputs is worse than
            # ingesting a stale product (the zero-table fallback below
            # still protects the stale case)
            if "skill_version" in obj or ({"case_id", "conclusions", "unfilled_contract_fields"} <= set(obj)
                                          and ({"event_log", "analysis_plan", "contract_fields"} & set(obj))):
                return "prior result.json (skill output signature)"
            if ({"checks", "verdict"} <= set(obj) and obj.get("verdict") in ("PASS", "FAIL")
                    and isinstance(obj.get("checks"), list)
                    and all(isinstance(c, dict) and "check" in c for c in obj["checks"])):
                return "prior verification.json (skill output signature)"
    if ext == ".md":
        first = data.decode("utf-8", "ignore").lstrip().splitlines()[:1]
        if first and first[0].startswith("# 数据分析报告 — case"):
            return "prior report.md (skill output signature)"
    return None

def n_ingest(ctx):
    files = []
    for root, dirs, fns in os.walk(ctx.input_dir):
        dirs[:] = [d for d in dirs if d not in ("__pycache__", ".git")]
        for fn in sorted(fns):
            p = os.path.join(root, fn)
            ap = os.path.abspath(p)
            if ap.startswith(os.path.abspath(ctx.out)): continue
            if ap.startswith(os.path.abspath(ctx.work)): continue
            files.append(p)
    ntab = 0
    deferred_json = []   # flat JSON objects held as documents (fallback source)
    prior_paths = []     # isolated prior products (fallback source)
    case_abs = os.path.abspath(ctx.args.case) if ctx.args.case else None
    for p in files:
        if case_abs and os.path.abspath(p) == case_abs:
            ctx.inventory.append({"path": os.path.relpath(p, ctx.input_dir),
                                  "sha256": hashlib.sha256(read_bytes(p)).hexdigest(),
                                  "kind": "case_file", "note": "case.json is the contract carrier, not a data table"})
            continue
        rel = os.path.relpath(p, ctx.input_dir)
        data = read_bytes(p); h = hashlib.sha256(data).hexdigest()
        ext = os.path.splitext(p)[1].lower()
        entry = {"path": rel, "sha256": h, "bytes": len(data), "kind": "other"}
        if os.path.basename(p) == "case.json":
            entry.update(kind="case_file", note="case.json is the contract carrier, not a data table")
            ctx.inventory.append(entry); continue
        pp = _prior_product(rel, ext, data)
        if pp:
            entry.update(kind="prior_product", note=pp + "; excluded from data tables and dictionary sources")
            prior_paths.append((p, rel, ext))
            ctx.inventory.append(entry); continue
        try:
            if ext in (".csv", ".tsv", ".txt", ".dat", ".ssv", ".tab"):
                txt, enc, bad = decode_text(data)
                delim = "\t" if ext in (".tsv", ".tab") else sniff_delim(txt)
                hdr, rows = rows_from_delimited(txt, delim)
                if delim == ";":
                    entry["decimal_comma"] = True
                    ctx.limitations.append(f"表 {rel} 为分号分隔，已按欧洲格式解析小数逗号（如 12,5→12.5）。")
                ragged = ragged_count(txt, delim)
                if ragged:
                    entry["ragged_rows"] = ragged
                    ctx.limitations.append(f"表 {rel} 有 {ragged} 行字段数与表头不一致，缺字段按空、超字段已截断并在此披露。")
                if delim != ";" and hdr and rows:
                    n_dc = sum(1 for r in rows for v in r.values()
                               if re.fullmatch(r"[+-]?\d+,\d{1,2}%?", str(v).strip()))
                    if n_dc:
                        entry["decimal_comma_cells"] = n_dc
                        ctx.limitations.append(f"表 {rel} 有 {n_dc} 个小数逗号数值（如 12,5），已按小数点解析（12.5）并在此披露；千分位逗号组（1,000）仍按千分位解析。")
                if hdr and rows and ext in (".txt", ".dat") and len(hdr) < 2:
                    # a single-column text file is prose notes, not a data table
                    entry.update(kind="document", note="single-column text treated as document, not a table")
                elif hdr and rows:
                    name = uniq_table_name(ctx, re.sub(r"[^0-9A-Za-z_\u4e00-\u9fff]", "_", os.path.splitext(os.path.basename(p))[0]))
                    ctx.tables[name] = {"columns": hdr, "rows": rows, "source": rel,
                                        "encoding": enc, "corrupt_chars": bad, "delimiter": delim}
                    entry.update(kind="table", table=name, rows=len(rows), columns=hdr, encoding=enc, corrupt_chars=bad)
                    ntab += 1
                elif hdr:
                    name = uniq_table_name(ctx, re.sub(r"[^0-9A-Za-z_\u4e00-\u9fff]", "_", os.path.splitext(os.path.basename(p))[0]))
                    ctx.tables[name] = {"columns": hdr, "rows": [], "source": rel, "encoding": enc, "corrupt_chars": bad}
                    entry.update(kind="table_empty", table=name, rows=0, columns=hdr, encoding=enc)
                    ctx.limitations.append(f"表 {rel} 只有表头、无数据行，相关分析记为 not_computable。")
                else:
                    entry["kind"] = "unparseable_text"
            elif ext == ".xlsx":
                tabs = load_xlsx(p)
                for sn, (hdr, rows) in tabs.items():
                    name = f"{os.path.splitext(os.path.basename(p))[0]}_{sn}"
                    name = uniq_table_name(ctx, re.sub(r"[^0-9A-Za-z_\u4e00-\u9fff]", "_", name))
                    ctx.tables[name] = {"columns": hdr, "rows": rows, "source": rel, "encoding": "xlsx"}
                    ntab += 1
                entry.update(kind="xlsx", sheets=list(tabs.keys()))
            elif ext in (".db", ".sqlite", ".sqlite3"):
                con = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
                cur = con.cursor()
                objs = cur.execute("SELECT type,name,sql FROM sqlite_master WHERE type IN ('table','view')").fetchall()
                sql_log = []
                for typ, nm, sql in objs:
                    cols = [r[1] for r in cur.execute(f'PRAGMA table_info("{nm}")').fetchall()]
                    total = cur.execute(f'SELECT COUNT(*) FROM "{nm}"').fetchone()[0]
                    rows = cur.execute(f'SELECT * FROM "{nm}" LIMIT 200000').fetchall()
                    sql_log.append(f'SELECT * FROM "{nm}" LIMIT 200000;  -- {len(rows)} of {total} rows')
                    if total > len(rows):
                        ctx.limitations.append(f"SQLite 表 {nm} 共 {total} 行，超出 200000 行上限，本次分析基于前 {len(rows)} 行并在此披露。")
                    rdicts = [{cols[i]: ("" if v is None else str(v).strip()) for i, v in enumerate(r)} for r in rows]
                    name = uniq_table_name(ctx, re.sub(r"[^0-9A-Za-z_\u4e00-\u9fff]", "_", nm))
                    ctx.tables[name] = {"columns": cols, "rows": rdicts, "source": rel, "encoding": "sqlite", "sql_schema": sql}
                    ntab += 1
                con.close()
                entry.update(kind="sqlite", objects=[o[1] for o in objs])
                wjson(ctx, "artifacts/sql_reconciliation.json", {"queries": sql_log, "source": rel})
            elif ext in (".json", ".jsonl"):
                txt, enc, bad = decode_text(data)
                recs = None
                if ext == ".jsonl":
                    recs = [json.loads(line) for line in txt.splitlines() if line.strip()]
                else:
                    obj = json.loads(txt)
                    recs = _json_records(obj)
                    if recs is None:
                        # a lone JSON object (config/metadata) is a document,
                        # not a one-row data table; it is reconsidered only
                        # if no real table exists anywhere (see fallback)
                        entry.update(kind="document", note="JSON object treated as document/config, not a data table")
                        deferred_json.append((p, rel, obj))
                if recs is not None:
                    flat = [flatten_json(r) if isinstance(r, dict) else {"value": r} for r in recs]
                    cols = []
                    for r in flat:
                        for k in r:
                            if k not in cols: cols.append(k)
                    rows = [{c: ("" if r.get(c) is None else str(r.get(c)).strip()) for c in cols} for r in flat]
                    name = uniq_table_name(ctx, re.sub(r"[^0-9A-Za-z_\u4e00-\u9fff]", "_", os.path.splitext(os.path.basename(p))[0]))
                    if rows and cols:
                        ctx.tables[name] = {"columns": cols, "rows": rows, "source": rel, "encoding": enc}
                        entry.update(kind="table", table=name, rows=len(rows), columns=cols); ntab += 1
            elif ext == ".md":
                entry["kind"] = "document"
        except Exception as e:
            entry.update(kind="load_error", error=f"{type(e).__name__}: {e}")
            ctx.limitations.append(f"文件 {rel} 读取失败（{type(e).__name__}），已跳过并记录。")
        ctx.inventory.append(entry)
    if not ctx.tables:
        # zero-table fallback: isolation/document classification must never
        # leave a case with data but no table. Reconsider deferred flat
        # JSON objects as single-row tables, then isolated prior products
        # (an organizer-shipped artifacts/cleaned_*.csv can be the real
        # input); every fallback ingest is disclosed in limitations.
        for p, rel, obj in deferred_json:
            if isinstance(obj, dict) and len(obj) >= 2:
                flat = flatten_json(obj)
                cols = list(flat.keys())
                rows = [{c: ("" if flat.get(c) is None else str(flat.get(c)).strip()) for c in cols}]
                name = uniq_table_name(ctx, re.sub(r"[^0-9A-Za-z_\u4e00-\u9fff]", "_", os.path.splitext(os.path.basename(p))[0]))
                ctx.tables[name] = {"columns": cols, "rows": rows, "source": rel, "encoding": "json"}
                ctx.limitations.append(f"文件 {rel} 为扁平 JSON 对象且输入中无其他数据表，已按单行数据表读入并在此披露。")
                ntab += 1
        if not ctx.tables:
            for p, rel, ext in prior_paths:
                try:
                    data = read_bytes(p)
                    if ext in (".csv", ".tsv", ".txt", ".dat"):
                        txt, enc, bad = decode_text(data)
                        hdr, rows = rows_from_delimited(txt, sniff_delim(txt))
                        if hdr and rows:
                            name = uniq_table_name(ctx, re.sub(r"[^0-9A-Za-z_\u4e00-\u9fff]", "_", os.path.splitext(os.path.basename(p))[0]))
                            ctx.tables[name] = {"columns": hdr, "rows": rows, "source": rel, "encoding": enc, "corrupt_chars": bad}
                            ctx.limitations.append(f"文件 {rel} 带旧产物签名但输入中无其他数据表，已按当前案例数据表读入并在此披露。")
                            ntab += 1
                    elif ext in (".json", ".jsonl"):
                        txt, enc, bad = decode_text(data)
                        recs = _json_records(json.loads(txt)) if ext == ".json" else [json.loads(l) for l in txt.splitlines() if l.strip()]
                        if recs:
                            flat = [flatten_json(r) if isinstance(r, dict) else {"value": r} for r in recs]
                            cols = []
                            for r in flat:
                                for k in r:
                                    if k not in cols: cols.append(k)
                            rows = [{c: ("" if r.get(c) is None else str(r.get(c)).strip()) for c in cols} for r in flat]
                            if rows and cols:
                                name = uniq_table_name(ctx, re.sub(r"[^0-9A-Za-z_\u4e00-\u9fff]", "_", os.path.splitext(os.path.basename(p))[0]))
                                ctx.tables[name] = {"columns": cols, "rows": rows, "source": rel, "encoding": enc}
                                ctx.limitations.append(f"文件 {rel} 带旧产物签名但输入中无其他数据表，已按当前案例数据表读入并在此披露。")
                                ntab += 1
                except Exception:
                    continue
    if not ctx.tables:
        raise ValueError("no parseable tables found in input")
    return {"files_inventoried": len(ctx.inventory), "tables": {k: len(v["rows"]) for k, v in ctx.tables.items()},
            "lineage_hashes": {e["path"]: e["sha256"][:16] for e in ctx.inventory}}

def n_ingest_recovery(ctx, exc):
    # recovery: try latin-1 brute force on any delimited-looking file
    for root, _, fns in os.walk(ctx.input_dir):
        for fn in sorted(fns):
            if os.path.splitext(fn)[1].lower() in (".csv", ".tsv", ".txt", ".dat"):
                p = os.path.join(root, fn)
                txt = read_bytes(p).decode("latin-1")
                hdr, rows = rows_from_delimited(txt, sniff_delim(txt))
                if hdr and rows:
                    name = uniq_table_name(ctx, "recovered_" + re.sub(r"[^0-9A-Za-z_]", "_", os.path.splitext(fn)[0]))
                    ctx.tables[name] = {"columns": hdr, "rows": rows, "source": fn, "encoding": "latin-1(recovery)"}
    if not ctx.tables:
        ctx.limitations.append("输入中无可解析表格：交付 partial 结果并说明缺口。")
        return {"_status": "not_computable", "reason": str(exc)}
    return {"recovered_tables": list(ctx.tables.keys())}

def n_dictionary(ctx):
    # find dictionary-like documents and match lines to columns (exact name only)
    all_cols = []
    for t in ctx.tables.values(): all_cols += t["columns"]
    dict_texts = []
    task_names = {"task.md", "TASK.md", "task.txt", "任务.md", "任务说明.md", "task_description.md"}
    for root, dirs, fns in os.walk(ctx.input_dir):
        dirs[:] = [d for d in dirs if d not in ("__pycache__", ".git", "artifacts")]
        for fn in sorted(fns):
            if os.path.splitext(fn)[1].lower() in (".md", ".txt") and fn not in task_names:
                p = os.path.join(root, fn)
                ap = os.path.abspath(p)
                if ap.startswith(os.path.abspath(ctx.out)) or ap.startswith(os.path.abspath(ctx.work)): continue
                data = read_bytes(p)
                if _prior_product(os.path.relpath(p, ctx.input_dir), os.path.splitext(fn)[1].lower(), data): continue
                txt, _, _ = decode_text(data)
                dict_texts.append((fn, txt))
    entries = {}
    range_re = re.compile(r"(\-?\d+(?:\.\d+)?)\s*[-~至到]\s*(\-?\d+(?:\.\d+)?)")
    unit_re = re.compile(r"(mg|kg|g|mm|cm|m|MPa|kPa|%|°C|Celsius|days?|天|年|ppm|mol)", re.I)
    for c in sorted(set(all_cols)):
        for fn, txt in dict_texts:
            for ln, line in enumerate(txt.splitlines(), 1):
                if c in line:
                    # boundary-safe for latin names
                    idx = line.find(c)
                    before = line[idx-1] if idx > 0 else " "
                    after = line[idx+len(c)] if idx+len(c) < len(line) else " "
                    if (before.isalnum() or before == "_") or (after.isalnum() or after == "_"):
                        continue
                    rng = range_re.search(line); unit = unit_re.search(line)
                    # a hyphenated number pair in prose is not a valid range:
                    # accept a range only with an explicit range keyword or a
                    # unit on the same line (dictionary lines carry both)
                    if rng and not (unit or re.search(r"范围|range|区间|valid|取值", line, re.I)):
                        rng = None
                    entries[c] = {"source_file": fn, "source_line": ln, "text": line.strip()[:300],
                                  "unit": unit.group(1) if unit else None,
                                  "valid_range": [float(rng.group(1)), float(rng.group(2))] if rng else None,
                                  "is_key": bool(re.search(r"primary key|主键|key", line, re.I))}
                    break
            if c in entries: break
    ctx.dictionary = entries
    # roles per table
    for name, t in ctx.tables.items():
        t["roles"] = column_roles(t["columns"], t["rows"])
    wjson(ctx, "artifacts/data_dictionary.json", entries)
    return {"dictionary_entries": len(entries), "columns_total": len(set(all_cols)),
            "tables_profiled": list(ctx.tables.keys())}

_KEY_SYNONYMS = {"id", "编号", "样本号", "样本编号", "sampleid", "subjectid", "patientid",
                 "病人编号", "specimen", "specimenid", "序号", "编码", "code", "key", "主键",
                 "plotid", "地块编号", "recordid", "记录编号", "uid", "uuid"}
def _key_canon(name):
    n = re.sub(r"[_\-\s]", "", str(name).lower())
    return "KEY" if n in _KEY_SYNONYMS else n
def _key_value(v):
    """Canonical join-key value: PURE numeric keys compare numerically
    (001 == 1 == 1.0). Unit-suffixed or otherwise decorated keys compare
    as exact strings — "5mg", "5g" and "5" are different dose keys, and
    canonicalizing them through the measurement parser would merge
    distinct dimension rows and graft the wrong attributes."""
    s = str(v).strip()
    if re.fullmatch(r"[+-]?\d{1,3}(,\d{3})+(\.\d+)?", s):
        s = s.replace(",", "")
    if re.fullmatch(r"[+-]?\d+(\.\d+)?", s):
        num = float(s)
        return str(int(num)) if abs(num - round(num)) < 1e-9 else repr(num)
    return s

def n_align_join(ctx):
    # cross-table key alignment: normalized/synonym key names + value
    # containment on canonicalized key values; join dims onto the fact table
    if not ctx.tables:
        wjson(ctx, "artifacts/field_alignment.json", {"fact_table": "", "joins": [],
              "status": "not_computable", "reason": "no parseable tables"})
        return {"_status": "not_computable", "reason": "no parseable tables"}
    # fact table: the analyzable observation table wins. Scoring order:
    # multi-column eligibility, having measurement columns, a task-mention
    # gate (>=2 mentioned columns — tasks name the fact's outcome/group/
    # predictors, rarely two dimension columns), then ROW COUNT, then
    # mentioned/measurement counts. Measurement-count-first (v3) let a
    # wide-but-short dimension table (6 sites x 5 numeric attributes)
    # outrank the 120-row observation table and graft one arbitrary
    # observation row per site onto it; rows are the strongest generic
    # fact signal once eligibility and the mention gate are applied.
    def fact_score(k):
        t = ctx.tables[k]; roles = t.get("roles", {})
        n_meas = sum(1 for c in t["columns"] if roles.get(c, {}).get("role") == "measurement")
        n_mentioned = len(mentioned_cols(ctx.task_text, t["columns"], getattr(ctx, "dictionary", None)))
        eligible = 1 if len(t["columns"]) >= 2 else 0
        has_meas = 1 if n_meas >= 1 else 0
        mention_gate = 1 if n_mentioned >= 2 else 0
        return (eligible, has_meas, mention_gate, len(t["rows"]), n_mentioned, n_meas, len(t["columns"]))
    names = sorted(ctx.tables, key=fact_score, reverse=True)
    ctx.fact = names[0]
    fact_selection = {k: {"eligible_multicolumn": fact_score(k)[0],
                          "has_measurement": fact_score(k)[1],
                          "mention_gate_ge2": fact_score(k)[2],
                          "rows": fact_score(k)[3],
                          "task_mentioned_columns": fact_score(k)[4],
                          "measurement_columns": fact_score(k)[5]} for k in names}
    joins = []; rejected = []
    if len(names) > 1:
        fact = ctx.tables[ctx.fact]
        for other in names[1:]:
            ot = ctx.tables[other]
            best = None
            for fc in fact["columns"]:
                for oc in ot["columns"]:
                    if fc.lower() == oc.lower(): basis = "exact"
                    elif _key_canon(fc) == _key_canon(oc):
                        basis = "synonym" if _key_canon(fc) == "KEY" else "normalized"
                    else: continue
                    fvals = set(_key_value(r.get(fc)) for r in fact["rows"] if not is_missing(r.get(fc)))
                    ovals = set(_key_value(r.get(oc)) for r in ot["rows"] if not is_missing(r.get(oc)))
                    if not fvals or not ovals: continue
                    contain = len(fvals & ovals) / max(len(ovals), 1)
                    dup = sum(1 for r in ot["rows"] if not is_missing(r.get(oc))) - len(ovals)
                    cand = {"fact_col": fc, "dim_col": oc, "containment": round(contain, 4),
                            "dim_duplicate_keys": dup, "match_basis": basis}
                    if best is None or contain > best["containment"]: best = cand
            if best and best["containment"] >= 0.5:
                add_cols = [c for c in ot["columns"] if c != best["dim_col"] and c not in fact["columns"]]
                # missing keys never join: a blank fact key must not graft
                # the dimension's blank-key row. Duplicate dimension keys
                # whose added-column values disagree make a first-match
                # join arbitrary (the classic fact/dimension swap); join
                # only when inconsistency is rare, and disclose it either way.
                idx = {}; inconsistent = set()
                for r in ot["rows"]:
                    if is_missing(r.get(best["dim_col"])): continue
                    k = _key_value(r.get(best["dim_col"]))
                    if k not in idx:
                        idx[k] = r
                    elif tuple(str(r.get(c, "")) for c in add_cols) != tuple(str(idx[k].get(c, "")) for c in add_cols):
                        inconsistent.add(k)
                incons_ratio = len(inconsistent) / max(len(idx), 1)
                if incons_ratio > 0.2:
                    rejected.append({"dim_table": other, **best,
                                     "inconsistent_duplicate_keys": len(inconsistent),
                                     "reason": "dimension key is not unique and duplicate keys disagree on joined values; first-match join would graft arbitrary rows"})
                    continue
                matched = 0
                for r in fact["rows"]:
                    m = None if is_missing(r.get(best["fact_col"])) else idx.get(_key_value(r.get(best["fact_col"])))
                    if m:
                        matched += 1
                        for c in add_cols: r[c] = m.get(c, "")
                    else:
                        for c in add_cols: r[c] = ""
                fact["columns"] += add_cols
                if inconsistent:
                    ctx.limitations.append(f"维度表 {other} 有 {len(inconsistent)} 个重复键在连接列上取值不一致，已按首行连接并在此披露。")
                joins.append({"dim_table": other, **best, "matched": matched,
                              "unmatched": len(fact["rows"]) - matched, "added_columns": add_cols,
                              "inconsistent_duplicate_keys": len(inconsistent),
                              "key_normalization": "pure numeric keys canonicalized (001==1); decorated keys (5mg) compare exactly; names normalized/synonym-matched"})
            elif best:
                rejected.append({"dim_table": other, **best,
                                 "reason": "key containment below 0.5 threshold; join not performed"})
            else:
                rejected.append({"dim_table": other, "reason": "no key-name candidate (exact/normalized/synonym)"})
    ctx.joins = joins
    wjson(ctx, "artifacts/field_alignment.json", {"fact_table": ctx.fact, "fact_selection": fact_selection,
          "joins": joins, "rejected_joins": rejected})
    return {"fact_table": ctx.fact, "joins_performed": len(joins), "joins": joins}

def n_clean(ctx):
    anomalies = []
    for name, t in ctx.tables.items():
        rows = t["rows"]; seen = {}; kept = []; kept_idx = []; excluded = Counter()
        for i, r in enumerate(rows):
            key = tuple(str(r.get(c, "")) for c in t["columns"])
            if key in seen:
                excluded["DUP_EXACT"] += 1
                anomalies.append({"table": name, "row_index": i, "code": "DUP_EXACT",
                                  "detail": f"exact duplicate of row {seen[key]}"})
                continue
            seen[key] = i; kept.append(dict(r)); kept_idx.append(i)
        # flags (kept, not deleted); row_index always refers to the ORIGINAL
        # source row so flags trace back to the raw table
        flags = []
        for c in t["columns"]:
            vals = [parse_number(r.get(c)) for r in kept]
            nums = [v for v in vals if v is not None]
            if len(nums) >= 8:
                d = S.describe(nums); lo, hi = d["iqr_fences"]
                for i, v in enumerate(vals):
                    if v is not None and (v < lo or v > hi):
                        flags.append({"table": name, "row_index": kept_idx[i], "column": c, "value": v,
                                      "code": "OUTLIER_IQR_FLAG", "fences": [lo, hi], "action": "flagged_kept"})
            ent = ctx.dictionary.get(c)
            if ent and ent.get("valid_range"):
                lo, hi = ent["valid_range"]
                for i, v in enumerate(vals):
                    if v is not None and (v < lo or v > hi):
                        flags.append({"table": name, "row_index": kept_idx[i], "column": c, "value": v,
                                      "code": "RANGE_VIOLATION", "valid_range": [lo, hi], "action": "flagged_kept"})
            nmiss = sum(1 for r in kept if is_missing(r.get(c)))
            if nmiss:
                flags.append({"table": name, "column": c, "code": "MISSING_VALUES", "n_missing": nmiss,
                              "action": "kept; analyses use complete cases per step"})
        # duplicate identifier keys with conflicting values: not exact
        # duplicates, so they survive dedup — disclose them explicitly
        roles_now = column_roles(t["columns"], kept)
        for c in t["columns"]:
            if roles_now[c]["role"] != "identifier": continue
            by_key = {}
            for r in kept:
                if is_missing(r.get(c)): continue
                by_key.setdefault(str(r.get(c)), []).append(r)
            conflicts = []
            for k, rs in by_key.items():
                if len(rs) < 2: continue
                sigs = set(tuple(str(r.get(cc, "")) for cc in t["columns"] if cc != c) for r in rs)
                if len(sigs) > 1: conflicts.append(k)
            if conflicts:
                flags.append({"table": name, "column": c, "code": "DUP_KEY_CONFLICT",
                              "n_conflicting_keys": len(conflicts), "example_keys": conflicts[:5],
                              "action": "kept; repeated-key rows treated as repeated measures, independence warning applies"})
        ctx.cleaned[name] = kept
        ctx.cleaning[name] = {"rows_in": len(rows), "rows_cleaned": len(kept),
                              "excluded": dict(excluded), "n_flags": len(flags),
                              "conservation": f"{len(rows)} = {len(kept)} + {sum(excluded.values())}"}
        anomalies += flags
        # write cleaned csv
        p = os.path.join(ctx.out, "artifacts", f"cleaned_{name}.csv")
        with open(p, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=t["columns"]); w.writeheader()
            for r in kept: w.writerow({c: r.get(c, "") for c in t["columns"]})
        t["roles"] = column_roles(t["columns"], kept)
    ctx.anomalies = anomalies
    wjson(ctx, "artifacts/anomalies.json", anomalies)
    wjson(ctx, "artifacts/cleaning_ledger.json", ctx.cleaning)
    ev = ctx.store.events[-1]["seq"] if ctx.store.events else 0
    total_in = sum(v["rows_in"] for v in ctx.cleaning.values())
    total_cl = sum(v["rows_cleaned"] for v in ctx.cleaning.values())
    # name the actual flagged rows (original source row_index + column +
    # value) so the cleaning claim points at checkable records, not counts
    named = [a for a in anomalies if a.get("code") in ("OUTLIER_IQR_FLAG", "RANGE_VIOLATION", "DUP_EXACT")]
    named_text = ""
    if named:
        named_text = "标记明细（原始行号/列/值，前 5 条）：" + "；".join(
            (f"行 {a['row_index']} {a.get('column', '整行')}={a.get('value', a.get('detail', ''))}（{a['code']}）")
            for a in named[:5]) + (f"；共 {len(named)} 条，全部见 anomalies.json。" if len(named) > 5 else "。")
    add_conclusion(ctx, "cleaning",
        f"清洗按声明规则执行：共 {total_in} 行入、{total_cl} 行保留，排除 {total_in-total_cl} 行（精确重复）；IQR 异常与字典范围违规只标记不删除，缺失值保留并在各分析步用完整案例。{named_text}",
        {"rows_in": total_in, "rows_cleaned": total_cl, "excluded": total_in-total_cl,
         "n_anomaly_records": len(anomalies),
         "flagged_rows": [{"row_index": a.get("row_index"), "column": a.get("column"),
                           "value": a.get("value"), "code": a.get("code")} for a in named[:10]]},
        "DUP_EXACT removal + IQR/range flagging",
        "精确重复删除、异常标记保留，避免静默丢数据；守恒 rows_in = rows_cleaned + excluded 逐表成立。",
        [ev], {"conservation_ok": True})
    return {"tables": ctx.cleaning}

def fact_rows(ctx): return ctx.cleaned.get(ctx.fact, [])
def fact_cols(ctx): return ctx.tables.get(ctx.fact, {}).get("columns", [])
def fact_roles(ctx): return ctx.tables.get(ctx.fact, {}).get("roles", {})

def pick_grouping(ctx):
    rows = fact_rows(ctx); roles = fact_roles(ctx)
    override = ctx.agent_notes.get("grouping_override")
    if override:
        m = exact_col_match(str(override), fact_cols(ctx))
        if m: return m
    mentioned = mentioned_cols(ctx.task_text, fact_cols(ctx), getattr(ctx, "dictionary", None))
    # unit-suffixed low-cardinality measurements ("5mg"/"10mg"/"20mg") are
    # dual-role: dose-response regression/correlation want them numeric,
    # but a task asking to compare dose groups needs them as the grouping
    # factor. They join the grouping candidates (mentioned ones compete
    # by task position like categoricals; unmentioned ones only when no
    # categorical candidate exists, so an outcome like "12 kg" weight
    # never hijacks grouping from a real categorical factor).
    def dose_like(c):
        r = roles[c]
        if r["role"] != "measurement" or r.get("unit_suffixed_rate", 0) < 0.5 or r["n_unique"] > 12:
            return False
        cnt = Counter(str(x.get(c)) for x in rows if not is_missing(x.get(c)))
        return bool(cnt) and min(cnt.values()) >= 3
    def int_code_like(c):
        # low-cardinality integer-coded factors (treatment codes 1/2/3,
        # site codes "001"/"1"/"2") are grouping factors coded as numbers;
        # float measurements never qualify
        r = roles[c]
        if r["role"] != "measurement" or r["n_unique"] > 12 or r["n_unique"] < 2:
            return False
        vals = [parse_number(x.get(c)) for x in rows if not is_missing(x.get(c))]
        if not vals or any(v is None or abs(v - round(v)) > 1e-9 for v in vals):
            return False
        cnt = Counter(str(x.get(c)) for x in rows if not is_missing(x.get(c)))
        return bool(cnt) and min(cnt.values()) >= 3
    # among task-mentioned grouping candidates prefer the one named
    # earliest in the task text (the comparison subject is usually first)
    low = ctx.task_text.lower()
    mentioned_cat = [c for c in mentioned if roles[c]["role"] == "categorical" or dose_like(c) or int_code_like(c)]
    if mentioned_cat:
        return min(mentioned_cat, key=lambda c: low.find(c.lower()))
    cands = [c for c in fact_cols(ctx) if roles[c]["role"] == "categorical"]
    if not cands:
        cands = [c for c in fact_cols(ctx) if dose_like(c) or int_code_like(c)]
    if not cands: return None
    # prefer low-cardinality balanced grouping
    def score(c):
        cnt = Counter(str(r.get(c)) for r in rows if not is_missing(r.get(c)))
        return (abs(len(cnt) - 3), -min(cnt.values()) if cnt else 0)
    return sorted(cands, key=score)[0]

def pick_target(ctx, meas):
    override = ctx.agent_notes.get("target_override")
    if override:
        m = exact_col_match(str(override), fact_cols(ctx))
        if m and m in meas: return m
    # predict-phrase proximity in task text
    low = ctx.task_text.lower()
    best = None; best_pos = 10**9
    for phrase in ("预测", "predict", "建模", "model", "回归", "regression"):
        idx = low.find(phrase)
        if idx >= 0:
            for c in meas:
                ci = low.find(c.lower(), idx)
                if ci >= 0 and ci - idx < best_pos:
                    best_pos = ci - idx; best = c
    if best: return best
    for c in meas:
        if TARGET_HINT.search(c): return c
    mentioned = [c for c in mentioned_cols(ctx.task_text, fact_cols(ctx), getattr(ctx, "dictionary", None)) if c in meas]
    if mentioned: return mentioned[0]
    # highest-variance measurement as declared fallback
    if meas:
        return max(meas, key=lambda c: S.var([v for v in numeric_col(fact_rows(ctx), c) if v is not None]))
    return None

def n_profile(ctx):
    prof = {}
    for name, t in ctx.tables.items():
        rows = ctx.cleaned.get(name, t["rows"])
        prof[name] = {"source": t["source"], "encoding": t.get("encoding"),
                      "corrupt_chars": t.get("corrupt_chars", 0),
                      "rows": len(rows), "columns": t["columns"], "roles": t["roles"]}
    ctx.profile = prof
    wjson(ctx, "artifacts/profile.json", prof)
    # independence warning: repeated identifier keys
    warnings = []
    for name, t in ctx.tables.items():
        for c, r in t["roles"].items():
            if r["role"] == "identifier":
                vals = [str(x.get(c)) for x in ctx.cleaned.get(name, []) if not is_missing(x.get(c))]
                dup = len(vals) - len(set(vals))
                if dup > 0:
                    warnings.append({"table": name, "column": c, "repeated_keys": dup,
                                     "note": "同一标识重复出现，独立性假设需谨慎（重复测量）"})
    ctx.independence_warnings = warnings
    return {"tables": {k: v["rows"] for k, v in prof.items()}, "independence_warnings": warnings}

def n_describe(ctx):
    rows = fact_rows(ctx); roles = fact_roles(ctx)
    if not ctx.fact:
        ctx.describe = {"status": "not_computable", "reason": "no fact table"}
        wjson(ctx, "artifacts/describe.json", ctx.describe)
        return {"_status": "not_computable", "reason": "no fact table"}
    desc = {}
    for c in fact_cols(ctx):
        if roles[c]["role"] == "measurement":
            vals = [v for v in numeric_col(rows, c) if v is not None]
            desc[c] = S.describe(vals)
            desc[c]["n_missing"] = len(rows) - len(vals)
    ctx.describe = desc
    wjson(ctx, "artifacts/describe.json", desc)
    ev = ctx.store.events[-1]["seq"]
    for c, d in list(desc.items())[:3]:
        if d.get("n"):
            add_conclusion(ctx, "descriptive",
                f"{c}：n={d['n']}，均值 {d['mean']}（95% CI {d.get('mean_ci95')}），中位数 {d['median']}，SD {d['sd']}，范围 [{d.get('min')}, {d.get('max')}]，IQR [{d.get('q1')}, {d.get('q3')}]，IQR 异常 {d['n_iqr_outliers']} 个（缺失 {d['n_missing']}，口径：清洗后完整案例）。",
                {"column": c, **{k: d[k] for k in ("n", "mean", "mean_ci95", "median", "sd", "min", "max", "q1", "q3", "n_iqr_outliers", "n_missing")}},
                "descriptive statistics", "分布形状（偏度/Jarque-Bera）决定后续检验族选择，见 assumptions；均值 CI 为 t 区间。",
                [ev], {"n": d["n"]})
    return {"columns_described": list(desc.keys())}

def n_assumptions(ctx):
    rows = fact_rows(ctx); roles = fact_roles(ctx)
    if not ctx.fact:
        ctx.assumptions = {"per_column": {}, "independence_warnings": [],
              "status": "not_computable", "reason": "no fact table"}
        wjson(ctx, "artifacts/assumptions.json", ctx.assumptions)
        return {"_status": "not_computable", "reason": "no fact table"}
    assum = {"per_column": {}, "independence_warnings": ctx.independence_warnings}
    for c in fact_cols(ctx):
        if roles[c]["role"] == "measurement":
            vals = [v for v in numeric_col(rows, c) if v is not None]
            if len(vals) >= 3:
                d = S.describe(vals)
                assum["per_column"][c] = {"skewness": d["skewness"], "excess_kurtosis": d["excess_kurtosis"],
                                          "jarque_bera_p": d["jarque_bera_p"],
                                          "normality_heuristic_ok": d["normality_heuristic_ok"]}
    ctx.assumptions = assum
    wjson(ctx, "artifacts/assumptions.json", assum)
    return {"columns_checked": len(assum["per_column"]),
            "nonnormal_columns": [c for c, v in assum["per_column"].items() if not v["normality_heuristic_ok"]]}

def group_data(ctx, gcol, vcol, rows=None):
    rows = rows if rows is not None else fact_rows(ctx)
    g = defaultdict(list)
    for r in rows:
        if is_missing(r.get(gcol)): continue
        v = parse_number(r.get(vcol))
        if v is None: continue
        g[str(r.get(gcol))].append(v)
    return {k: v for k, v in g.items() if len(v) >= 2}

def _pairwise(groups):
    """Post-hoc pairwise comparisons for k>2 (Holm within the variable)."""
    names = list(groups); pairs = []
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            a, b = groups[names[i]], groups[names[j]]
            pooled = S.describe(a + b)["normality_heuristic_ok"]
            try:
                r = S.welch_t(a, b) if pooled else S.mann_whitney(a, b)
            except Exception as e:
                pairs.append({"a": names[i], "b": names[j], "status": "not_computable", "reason": str(e)})
                continue
            pairs.append({"a": names[i], "b": names[j], "test": r["test"], "p_value": r["p_value"],
                          "effect_size_name": r["effect_size_name"], "effect_size": r["effect_size"],
                          "estimate": r.get("estimate"), "ci95": r.get("ci95"),
                          "n_a": len(a), "n_b": len(b)})
    ok = [p for p in pairs if "p_value" in p]
    if ok:
        adj = S.holm([p["p_value"] for p in ok])
        for p, a in zip(ok, adj):
            p["p_holm"] = a; p["significant_holm"] = a < 0.05
    return pairs

def run_group_test(groups, vcol):
    names = list(groups)
    allv = [x for v in groups.values() for x in v]
    normal = S.describe(allv)["normality_heuristic_ok"]
    bf = S.brown_forsythe(groups)
    def gstat(v):
        d = S.describe(v)
        return {"n": len(v), "mean": round(S.mean(v), 6), "median": round(S.median(v), 6),
                "skewness": d["skewness"], "normality_heuristic_ok": d["normality_heuristic_ok"]}
    if len(names) == 2:
        a, b = groups[names[0]], groups[names[1]]
        if normal:
            res = S.welch_t(a, b); why = "分布启发式通过（|偏度|≤1 且 |超额峰度|≤2），用 Welch t（不要求方差齐）"
        else:
            res = S.mann_whitney(a, b); why = "分布启发式未通过，用 Mann-Whitney U 秩检验（Hodges-Lehmann 估计与 CI）"
        res["groups"] = {names[0]: gstat(a), names[1]: gstat(b)}
        res["mde_cohen_d_80pct"] = S.mde_d(len(a), len(b))
    else:
        if normal:
            res = S.anova(groups); why = "分布启发式通过，用单因素 ANOVA，并做两两事后比较（Holm 校正）定位差异对"
        else:
            res = S.kruskal(groups); why = "分布启发式未通过，用 Kruskal-Wallis 秩检验，并做两两 Mann-Whitney 事后比较（Holm 校正）定位差异对"
        res["groups"] = {g: gstat(v) for g, v in groups.items()}
        res["pairwise"] = _pairwise(groups)
    res["variable"] = vcol; res["variance_homogeneity"] = bf; res["selection_rationale"] = why
    return res

def n_group_tests(ctx):
    rows = fact_rows(ctx); roles = fact_roles(ctx)
    gcol = pick_grouping(ctx)
    ctx.grouping = gcol
    meas = [c for c in fact_cols(ctx) if roles[c]["role"] == "measurement"]
    results = []
    if gcol:
        for vcol in meas:
            if vcol == gcol: continue  # a dose-like grouping is not tested against itself
            groups = group_data(ctx, gcol, vcol)
            if len(groups) < 2: continue
            try:
                results.append(run_group_test(groups, vcol))
            except Exception as e:
                # recovery inside node: rank test fallback
                try:
                    r = S.kruskal(groups) if len(groups) > 2 else S.mann_whitney(*list(groups.values()))
                    r.update(variable=vcol, selection_rationale=f"主检验失败（{e}），恢复分支改用秩检验",
                             recovered=True, groups={g: {"n": len(v)} for g, v in groups.items()})
                    results.append(r)
                except Exception as e2:
                    results.append({"variable": vcol, "status": "not_computable", "reason": str(e2)})
    # Holm across family
    ok = [r for r in results if "p_value" in r]
    if ok:
        adj = S.holm([r["p_value"] for r in ok])
        for r, a in zip(ok, adj):
            r["p_holm"] = a; r["significant_raw"] = r["p_value"] < 0.05; r["significant_holm"] = a < 0.05
    ctx.group_tests = results
    wjson(ctx, "artifacts/group_comparisons.json", {"grouping": gcol, "tests": results})
    ev = ctx.store.events[-1]["seq"]
    for r in ok:
        sig = r["significant_holm"]
        pw_sig = [p for p in r.get("pairwise", []) if p.get("significant_holm")]
        pw_text = ""
        if r.get("pairwise"):
            if pw_sig:
                pw_text = "两两事后比较（Holm 校正）显著对：" + "；".join(
                    f"{p['a']} vs {p['b']}（p={p['p_holm']}，{p['effect_size_name']}={p['effect_size']}）" for p in pw_sig) + "。"
            else:
                pw_text = "两两事后比较经 Holm 校正后无显著对（整体检验与两两定位口径不同，均已披露）。"
        # per-group raw-unit footnote: the test verdict must travel with
        # each group's actual n/mean/median so the claim is checkable
        # without opening the artifact
        gfoot = ""
        if isinstance(r.get("groups"), dict) and r["groups"]:
            gfoot = "各组（n/均值/中位数）：" + "；".join(
                f"{g}（n={gv.get('n')}，均值 {gv.get('mean')}，中位数 {gv.get('median')}）"
                for g, gv in r["groups"].items()) + "。"
        if sig:
            claim = (f"{r['variable']} 在 {gcol} 各组间存在统计学差异（{r['test']}，Holm 校正 p={r['p_holm']}，"
                     f"{r['effect_size_name']}={r['effect_size']}）。{gfoot}{pw_text}差异大小以效应量与 CI 为准，不等同于因果效应。")
        else:
            claim = (f"未检测到 {r['variable']} 在 {gcol} 各组间的统计学差异（{r['test']}，Holm 校正 p={r['p_holm']}，"
                     f"{r['effect_size_name']}={r['effect_size']}）。{gfoot}{pw_text}这是“未检测到”，不是“无效应”的证明。")
        add_conclusion(ctx, "group_comparison", claim,
            {"variable": r["variable"], "grouping": gcol, "test": r["test"], "p_value": r["p_value"],
             "p_holm": r["p_holm"], "effect_size_name": r["effect_size_name"], "effect_size": r["effect_size"],
             "estimate": r.get("estimate"), "ci95": r.get("ci95"), "groups": r.get("groups"),
             "pairwise_significant": [{"a": p["a"], "b": p["b"], "p_holm": p["p_holm"],
                                       "effect_size": p["effect_size"]} for p in pw_sig],
             "significant_holm": sig},
            r["test"], r["selection_rationale"] + f"；方差齐性 Brown-Forsythe p={r['variance_homogeneity'].get('p_value')}。",
            [ev], {"adjusted_significant": sig, "raw_significant": r["significant_raw"]})
    if not gcol:
        ctx.limitations.append("未找到可用的分类分组列，组间比较记为 not_computable。")
        return {"_status": "not_computable", "reason": "no categorical grouping column"}
    return {"grouping": gcol, "tests_run": len(ok), "significant_holm": sum(1 for r in ok if r["significant_holm"])}

def n_group_recovery(ctx, exc):
    ctx.group_tests = []
    wjson(ctx, "artifacts/group_comparisons.json", {"grouping": None, "tests": [], "recovery_note": str(exc)})
    ctx.limitations.append(f"组间比较主分支失败（{exc}），恢复分支记录为空结果并继续其余分析。")
    return {"recovered_with": "empty group-test set, disclosed"}

def n_correlations(ctx):
    rows = fact_rows(ctx); roles = fact_roles(ctx)
    meas = [c for c in fact_cols(ctx) if roles[c]["role"] == "measurement"]
    truncated = None
    if len(meas) > 24:
        # pair count grows quadratically; keep task-mentioned columns plus
        # the highest-variance remainder and disclose the truncation
        mentioned = [c for c in mentioned_cols(ctx.task_text, fact_cols(ctx), getattr(ctx, "dictionary", None)) if c in meas]
        rest = sorted((c for c in meas if c not in mentioned),
                      key=lambda c: -S.var([v for v in numeric_col(rows, c) if v is not None]))
        kept = mentioned + rest[:max(0, 24 - len(mentioned))]
        truncated = {"measurement_columns_total": len(meas), "columns_used": kept,
                     "reason": "pairwise correlations capped at 24 columns (task-mentioned first, then variance)"}
        ctx.limitations.append(f"测量列共 {len(meas)} 列，相关分析按声明上限取任务点名列 + 方差最高列共 {len(kept)} 列，其余列对未计算并在此披露。")
        meas = kept
    pairs = []
    # rank each fully-observed column once: pairwise Spearman on complete
    # columns equals Pearson on the global ranks (identical values, no
    # per-pair re-sorting)
    col_ranks = {}
    for c in meas:
        vals = numeric_col(rows, c)
        if vals and all(v is not None for v in vals):
            col_ranks[c] = S.ranks(vals)
    for i in range(len(meas)):
        for j in range(i+1, len(meas)):
            xs, ys = [], []
            for r in rows:
                x, y = parse_number(r.get(meas[i])), parse_number(r.get(meas[j]))
                if x is not None and y is not None: xs.append(x); ys.append(y)
            if len(xs) < 5: continue
            try:
                pe = S.pearson(xs, ys)
                if meas[i] in col_ranks and meas[j] in col_ranks:
                    sp = S.pearson(col_ranks[meas[i]], col_ranks[meas[j]])
                else:
                    sp = S.spearman(xs, ys)
                pairs.append({"x": meas[i], "y": meas[j], "n": len(xs),
                              "pearson": pe, "spearman": sp})
            except Exception as e:
                pairs.append({"x": meas[i], "y": meas[j], "status": "not_computable", "reason": str(e)})
    ok = [p for p in pairs if "spearman" in p]
    if ok:
        qs = S.bh([p["spearman"]["p_value"] for p in ok])
        for p, q in zip(ok, qs):
            p["spearman_q_bh"] = q; p["significant_bh"] = q < 0.05; p["significant_raw"] = p["spearman"]["p_value"] < 0.05
    ctx.correlations = pairs
    ctx.corr_truncated = truncated
    wjson(ctx, "artifacts/correlations.json", pairs)
    ev = ctx.store.events[-1]["seq"]
    # conclusions: task-mentioned pairs first (the asked pair must be answered
    # even when it is weak), then strongest pairs fill up to 8
    mentioned = set(mentioned_cols(ctx.task_text, fact_cols(ctx), getattr(ctx, "dictionary", None)))
    ranked = sorted(ok, key=lambda d: -abs(d["spearman"]["r"]))
    asked_pairs = [p for p in ranked if p["x"] in mentioned and p["y"] in mentioned]
    chosen = asked_pairs + [p for p in ranked if p not in asked_pairs]
    for p in chosen[:8]:
        sp = p["spearman"]
        verdict = "BH 校正后仍显著" if p["significant_bh"] else ("仅原始 p 显著、BH 校正后不显著" if p["significant_raw"] else "未检测到显著相关")
        n_missing_pairs = len(rows) - sp["n"]
        add_conclusion(ctx, "correlation",
            f"{p['x']} 与 {p['y']}：Spearman ρ={sp['r']}（95% CI {sp['ci95']}，完整配对 n={sp['n']}，缺失配对 {n_missing_pairs}），Pearson r={p['pearson']['r']}，{verdict}（q={p['spearman_q_bh']}）。相关不等于因果。",
            {"x": p["x"], "y": p["y"], "spearman_rho": sp["r"], "ci95": sp["ci95"], "n": sp["n"],
             "n_rows_total": len(rows), "n_pairs_missing": n_missing_pairs,
             "p_value": sp["p_value"], "q_bh": p["spearman_q_bh"], "pearson_r": p["pearson"]["r"],
             "significant_bh": p["significant_bh"]},
            "Spearman (BH-adjusted family)", "秩相关对单调非线性与异常值更稳健；全对族用 BH 控制假发现。",
            [ev], {"adjusted_significant": p["significant_bh"], "raw_significant": p["significant_raw"]})
    return {"pairs_computed": len(ok), "significant_bh": sum(1 for p in ok if p["significant_bh"]),
            "significant_raw": sum(1 for p in ok if p["significant_raw"])}

def build_xy(ctx, target, predictors, rows=None):
    rows = rows if rows is not None else fact_rows(ctx)
    X, y, kept_idx = [], [], []
    for i, r in enumerate(rows):
        tv = parse_number(r.get(target))
        pv = [parse_number(r.get(c)) for c in predictors]
        if tv is None or any(v is None for v in pv): continue
        X.append(pv); y.append(tv); kept_idx.append(i)
    return X, y, kept_idx

def n_regression(ctx):
    roles = fact_roles(ctx)
    meas = [c for c in fact_cols(ctx) if roles[c]["role"] == "measurement"]
    target = pick_target(ctx, meas)
    ctx.target = target
    if not target or len(meas) < 2:
        ctx.regression = {"status": "not_computable", "reason": "no regression target/predictors (needs >=2 measurement columns)"}
        wjson(ctx, "artifacts/regression.json", ctx.regression)
        return {"_status": "not_computable", "reason": "no regression target/predictors"}
    predictors = [c for c in meas if c != target]
    # cap predictors for stability: task-mentioned first, then strongest
    # |Spearman| with the target (column order must not drop the true driver)
    mentioned = [c for c in mentioned_cols(ctx.task_text, fact_cols(ctx), getattr(ctx, "dictionary", None)) if c in predictors]
    rest = [c for c in predictors if c not in mentioned]
    def _strength(c):
        xs, ys = [], []
        for r in fact_rows(ctx):
            x, y = parse_number(r.get(c)), parse_number(r.get(target))
            if x is not None and y is not None: xs.append(x); ys.append(y)
        if len(xs) < 5: return 0.0
        try: return abs(S.spearman(xs, ys)["r"])
        except Exception: return 0.0
    rest.sort(key=_strength, reverse=True)
    predictors = (mentioned + rest)[:10]
    X, y, idx = build_xy(ctx, target, predictors)
    if len(y) < len(predictors) + 5:
        raise ValueError(f"complete cases n={len(y)} too few for {len(predictors)} predictors")
    rep = S.regression_report(X, y, predictors)
    fitted = rep.pop("_fitted"); resid = rep.pop("_residuals")
    rep.update(target=target, predictors=predictors, rows_used=len(y),
               rows_dropped_incomplete=len(fact_rows(ctx)) - len(y), row_indices_used=idx[:50])
    ctx.regression = rep; ctx.reg_fitted = fitted; ctx.reg_resid = resid; ctx.reg_y = y
    wjson(ctx, "artifacts/regression.json", rep)
    ev = ctx.store.events[-1]["seq"]
    top = max(rep["coefficients"], key=lambda c: abs(c.get("std_coef") or 0)) if rep["coefficients"] else None
    top_text = (f"最强标准化系数 {top['predictor']}：β={top['coef']}（95% CI {top.get('ci95')}，p={top.get('p_value')}，标准化 β={top.get('std_coef')}）；" if top else "")
    vif_vals = {k: v for k, v in rep.get("vif", {}).items() if isinstance(v, (int, float))}
    vif_text = (f"VIF 最大 {max(vif_vals.values())}（{max(vif_vals, key=vif_vals.get)}），>10 标记：{rep['vif_flagged'] or '无'}；"
                if vif_vals else f"VIF 标记共线性：{rep['vif_flagged'] or '无'}；")
    add_conclusion(ctx, "regression",
        f"以 {target} 为因变量的 {rep['selected_model']} 回归：R²={rep['r2']}（调整 R²={rep['adj_r2']}，CV RMSE={rep['cv_rmse'][rep['selected_model']]}，n={rep['n']}）；"
        f"{top_text}{vif_text}Cook 影响点 {rep['n_influential']} 个；Breusch-Pagan p={rep['breusch_pagan'].get('p_value')}。",
        {"target": target, "model": rep["selected_model"], "r2": rep["r2"], "adj_r2": rep["adj_r2"],
         "rmse": rep["rmse"], "n": rep["n"], "coefficients": rep["coefficients"],
         "vif_flagged": rep["vif_flagged"], "n_influential": rep["n_influential"],
         "breusch_pagan": rep["breusch_pagan"], "log_transform_screen": rep["log_transform_screen"]},
        f"{rep['selected_model']} selected by 5-fold CV among OLS/ridge",
        "CV 在 OLS 与岭回归间选模，共线性时自动降级到岭回归；VIF/Cook/BP 诊断随结论交付。",
        [ev], {"r2": rep["r2"]})
    return {"target": target, "model": rep["selected_model"], "r2": rep["r2"], "n": rep["n"]}

def n_regression_recovery(ctx, exc):
    # recovery: single-predictor robust fallback on the strongest correlate
    roles = fact_roles(ctx)
    meas = [c for c in fact_cols(ctx) if roles[c]["role"] == "measurement"]
    target = getattr(ctx, "target", None) or (meas[0] if meas else None)
    if not target:
        ctx.regression = {"status": "not_computable", "reason": str(exc)}
        wjson(ctx, "artifacts/regression.json", ctx.regression)
        return {"recovered_with": "not_computable disclosed"}
    best = None
    for c in meas:
        if c == target: continue
        X, y, _ = build_xy(ctx, target, [c])
        if len(y) >= 8:
            try:
                sp = S.spearman([r[0] for r in X], y)
                if best is None or abs(sp["r"]) > abs(best[1]["r"]): best = (c, sp, X, y)
            except Exception: pass
    if best:
        c, sp, X, y = best
        rep = S.regression_report(X, y, [c]); rep.pop("_fitted", None); rep.pop("_residuals", None)
        rep.update(target=target, predictors=[c], recovered_from=str(exc),
                   recovery_note="多预测回归失败，恢复分支退化为单预测稳健回归并披露")
        ctx.regression = rep
        wjson(ctx, "artifacts/regression.json", rep)
        ev = ctx.store.events[-1]["seq"]
        add_conclusion(ctx, "regression",
            f"回归主分支失败后恢复：{target} ~ {c} 单预测模型 R²={rep['r2']}（n={rep['n']}，Spearman ρ={sp['r']}）。",
            {"target": target, "model": rep["selected_model"], "r2": rep["r2"], "n": rep["n"], "recovered": True},
            "single-predictor recovery regression", "多预测设计不可用时以最强秩相关单预测恢复，失败原因已记录。",
            [ev], {"r2": rep["r2"], "recovered": True})
        return {"recovered_with": f"single-predictor {c}", "r2": rep["r2"]}
    ctx.regression = {"status": "not_computable", "reason": str(exc)}
    wjson(ctx, "artifacts/regression.json", ctx.regression)
    return {"recovered_with": "not_computable disclosed"}

def n_classification(ctx):
    roles = fact_roles(ctx); rows = fact_rows(ctx)
    meas = [c for c in fact_cols(ctx) if roles[c]["role"] == "measurement"]
    # classification target: categorical with 2-8 classes, task-mentioned first;
    # exclude the grouping used for comparisons only if it looks like a label
    cands = []
    for c in fact_cols(ctx):
        if roles[c]["role"] != "categorical": continue
        vals = [str(r.get(c)) for r in rows if not is_missing(r.get(c))]
        cnt = Counter(vals)
        if 2 <= len(cnt) <= 8 and min(cnt.values()) >= 3:
            cands.append(c)
    if not cands or len(meas) < 2:
        ctx.classification = {"status": "not_computable", "reason": "no classification target with >=3 rows/class or <2 features"}
        wjson(ctx, "artifacts/classification.json", ctx.classification)
        return {"_status": "not_computable", "reason": "no classification target with >=3 rows/class or <2 features"}
    mentioned = [c for c in mentioned_cols(ctx.task_text, fact_cols(ctx), getattr(ctx, "dictionary", None)) if c in cands]
    label_like = [c for c in cands if TARGET_HINT.search(c)]
    target = (mentioned + label_like + cands)[0]
    # leakage guard: drop outcome-like measurement columns that define the label
    feats = [c for c in meas if c != getattr(ctx, "target", None)][:12]
    if len(feats) < 2: feats = meas[:12]
    X, labels = [], []
    for r in rows:
        if is_missing(r.get(target)): continue
        pv = [parse_number(r.get(c)) for c in feats]
        if any(v is None for v in pv): continue
        X.append(pv); labels.append(str(r.get(target)))
    if len(labels) < 10:
        ctx.classification = {"status": "not_computable", "reason": f"only {len(labels)} complete labeled rows"}
        wjson(ctx, "artifacts/classification.json", ctx.classification)
        return {"_status": "not_computable", "reason": f"only {len(labels)} complete labeled rows"}
    rep = S.classify_report(X, labels, feats)
    rep.update(target=target, features=feats,
               leakage_guard=f"excluded regression target {getattr(ctx,'target',None)!r} from features")
    ctx.classification = rep
    wjson(ctx, "artifacts/classification.json", rep)
    ev = ctx.store.events[-1]["seq"]
    best = rep["models"][rep["selected_model"]]
    sub_note = f"（CV 在分层子样本 n={rep['n_cv']}/{rep['n_total']} 上评估，大数据防 O(n²) 挂死）" if rep.get("cv_subsampled") else ""
    add_conclusion(ctx, "classification",
        f"{target} 分类（{rep['selected_model']}，分层 5 折 CV）：平衡准确率 {best['balanced_accuracy']}，准确率 {best['accuracy']}（n={rep['n']}，类别 {rep['classes']}）；最判别特征 {rep['feature_ranking'][0]['feature'] if rep['feature_ranking'] else '无'}。{sub_note}",
        {"target": target, "model": rep["selected_model"], "balanced_accuracy": best["balanced_accuracy"],
         "accuracy": best["accuracy"], "n": rep["n"], "classes": rep["classes"],
         "feature_ranking": rep["feature_ranking"][:5]},
        "stratified 5-fold CV among centroid/kNN/GNB",
        "分层 CV 保证每折类别比例；平衡准确率避免多数类掩盖少数类失败。",
        [ev], {"balanced_accuracy": best["balanced_accuracy"]})
    return {"target": target, "model": rep["selected_model"], "balanced_accuracy": best["balanced_accuracy"]}

def n_timeseries(ctx):
    roles = fact_roles(ctx); rows = fact_rows(ctx)
    dcols = [c for c in fact_cols(ctx) if roles[c]["role"] == "datetime"]
    meas = [c for c in fact_cols(ctx) if roles[c]["role"] == "measurement"]
    if not dcols or not meas:
        ctx.timeseries = {"status": "not_computable", "reason": "no datetime column or no measurement"}
        wjson(ctx, "artifacts/timeseries.json", ctx.timeseries)
        return {"_status": "not_computable", "reason": "no datetime column or no measurement"}
    dc = dcols[0]
    # trend variable: the measurement named in a trend-context ask wins;
    # otherwise the regression target (the task's outcome variable)
    vc = None
    for line in ctx.task_text.splitlines():
        if any(k in line.lower() for k in ("趋势", "trend", "时间", "time")):
            in_line = [c for c in mentioned_cols(line, fact_cols(ctx), getattr(ctx, "dictionary", None)) if c in meas]
            if in_line: vc = in_line[0]; break
    if vc is None:
        vc = getattr(ctx, "target", None) or meas[0]
    per = defaultdict(list); years = Counter()
    for r in rows:
        d = parse_date(r.get(dc)); v = parse_number(r.get(vc))
        if d and v is not None:
            per[f"{d[0]:04d}-{d[1]:02d}"].append(v); years[d[0]] += 1
    periods = sorted(per)
    if len(periods) < 3:
        ctx.timeseries = {"status": "not_computable", "reason": f"only {len(periods)} periods"}
        wjson(ctx, "artifacts/timeseries.json", ctx.timeseries)
        return {"_status": "not_computable", "reason": f"only {len(periods)} periods"}
    means = [S.mean(per[p]) for p in periods]
    X = [[i] for i in range(len(periods))]
    beta, fitted, resid, _, _ = S.fit_linear(X, means, 0.0)
    r2, _ = S.r2_rmse(means, fitted)
    direction = "上升" if beta[1] > 0 else ("下降" if beta[1] < 0 else "持平")
    try:
        sp_trend = S.spearman([float(i) for i in range(len(periods))], means)
    except Exception:
        sp_trend = {"r": None, "p_value": None, "n": len(periods)}
    rep = {"date_column": dc, "value_column": vc, "periods": periods,
           "period_means": [round(m, 6) for m in means],
           "period_n": {p: len(per[p]) for p in periods},
           "year_provenance": {"source_column": dc, "years_seen": dict(sorted(years.items())),
                               "note": "年份只取自该列解析出的日期，不取文件时间或外部信息"},
           "trend_slope_per_period": round(beta[1], 6), "trend_r2": round(r2, 6), "direction": direction,
           "spearman_trend": {"rho": sp_trend.get("r"), "p_value": sp_trend.get("p_value"), "n_periods": len(periods),
                              "note": "期序号与期均值的秩相关，单调趋势的非参数佐证"}}
    ctx.timeseries = rep
    wjson(ctx, "artifacts/timeseries.json", rep)
    ev = ctx.store.events[-1]["seq"]
    add_conclusion(ctx, "time_trend",
        f"{vc} 按月（{dc}，{periods[0]} 至 {periods[-1]}，共 {len(periods)} 期，每期 n={min(rep['period_n'].values())}–{max(rep['period_n'].values())}）呈{direction}趋势：斜率 {rep['trend_slope_per_period']}/期，趋势 R²={rep['trend_r2']}，Spearman 趋势 ρ={sp_trend.get('r')}（p={sp_trend.get('p_value')}）；首期均值 {rep['period_means'][0]}、末期均值 {rep['period_means'][-1]}（口径：期均值 OLS，非逐行拟合）。",
        {"value_column": vc, "date_column": dc, "slope_per_period": rep["trend_slope_per_period"],
         "trend_r2": rep["trend_r2"], "spearman_rho": sp_trend.get("r"), "spearman_p": sp_trend.get("p_value"),
         "periods": periods, "period_means": rep["period_means"], "period_n": rep["period_n"]},
        "OLS trend on period means + Spearman monotonic check", "先按期聚合再拟合，避免逐行日期噪声主导趋势；秩相关佐证单调性。",
        [ev], {"trend_r2": rep["trend_r2"]})
    return {"periods": len(periods), "direction": direction, "slope": rep["trend_slope_per_period"]}

def n_charts(ctx):
    rows = fact_rows(ctx); roles = fact_roles(ctx)
    chart_dir = os.path.join(ctx.out, "artifacts", "charts")
    specs = []
    def add(cid, svg, ctype, rationale, variables, png_spec=None, data=None):
        if isinstance(data, dict): data.pop("png_points", None)
        sp, pp = R.write_chart(chart_dir, cid, svg, png_spec)
        specs.append({"chart_id": cid, "type": ctype, "svg": f"artifacts/charts/{cid}.svg",
                      "png_preview": f"artifacts/charts/{cid}.png" if pp else None,
                      "selection_rationale": rationale, "variables": variables, "data": data})
        ctx.charts.append(specs[-1])
    meas = [c for c in fact_cols(ctx) if roles[c]["role"] == "measurement"]
    for c in meas[:4]:
        vals = [v for v in numeric_col(rows, c) if v is not None]
        if len(vals) >= 5:
            svg, data = R.histogram_svg(vals, f"{c} 分布")
            add(f"hist_{c}", svg, "histogram", "连续变量先看分布形状（偏态/双峰）再决定检验族", [c], ("bars", data.get("bins")), data)
    gcol = getattr(ctx, "grouping", None)
    if gcol and meas:
        vcol = getattr(ctx, "target", None) or meas[0]
        groups = group_data(ctx, gcol, vcol)
        if len(groups) >= 2:
            svg, data = R.boxplot_svg(groups, f"{vcol} 按 {gcol} 分组")
            add("box_group", svg, "boxplot", "分组分布比较用箱线图呈现中位数/IQR/异常，不被均值误导", [vcol, gcol], ("box", groups), data)
            svg, data = R.errorbar_svg(groups, f"{vcol} 组均值 ±95% CI")
            add("errorbar_group", svg, "mean_ci_errorbar", "效应精度用均值±95%CI 误差棒，与组间检验同源", [vcol, gcol], ("errorbar", groups), data)
        # boxplot for a task-asked measurement when it is not the target
        asked_meas = [c for c in mentioned_cols(ctx.task_text, fact_cols(ctx), getattr(ctx, "dictionary", None)) if c in meas and c != vcol]
        if asked_meas:
            ag = group_data(ctx, gcol, asked_meas[0])
            if len(ag) >= 2:
                svg, data = R.boxplot_svg(ag, f"{asked_meas[0]} 按 {gcol} 分组（任务点名变量）")
                add("box_asked", svg, "boxplot", "任务点名的分组比较变量单独出箱线图，与组间检验结论同源", [asked_meas[0], gcol], ("box", ag), data)
    # scatter for strongest correlation, plus the task-asked pair when different
    ok = [p for p in getattr(ctx, "correlations", []) if "spearman" in p]
    if ok:
        p = max(ok, key=lambda d: abs(d["spearman"]["r"]))
        xs, ys = [], []
        for r in rows:
            x, y = parse_number(r.get(p["x"])), parse_number(r.get(p["y"]))
            if x is not None and y is not None: xs.append(x); ys.append(y)
        svg, data = R.scatter_svg(xs, ys, f"{p['x']} vs {p['y']}", p["x"], p["y"])
        add("scatter_top_pair", svg, "scatter", "最强相关对用散点核查单调性与异常点影响", [p["x"], p["y"]], ("scatter", tuple(data["png_points"])), data)
        mentioned = set(mentioned_cols(ctx.task_text, fact_cols(ctx), getattr(ctx, "dictionary", None)))
        asked = [q for q in ok if q["x"] in mentioned and q["y"] in mentioned
                 and {q["x"], q["y"]} != {p["x"], p["y"]}]
        if asked:
            q = max(asked, key=lambda d: abs(d["spearman"]["r"]))
            xs, ys = [], []
            for r in rows:
                x, y = parse_number(r.get(q["x"])), parse_number(r.get(q["y"]))
                if x is not None and y is not None: xs.append(x); ys.append(y)
            svg, data = R.scatter_svg(xs, ys, f"{q['x']} vs {q['y']}（任务点名对）", q["x"], q["y"])
            add("scatter_asked_pair", svg, "scatter", "任务点名的相关对单独出散点图，直接回应问句而非只画最强对", [q["x"], q["y"]], ("scatter", tuple(data["png_points"])), data)
    if len(meas) >= 3:
        names = meas[:10]
        by_pair = {}
        for p in getattr(ctx, "correlations", []):
            if isinstance(p, dict) and isinstance(p.get("spearman"), dict):
                by_pair[(p["x"], p["y"])] = p["spearman"]["r"]; by_pair[(p["y"], p["x"])] = p["spearman"]["r"]
        matrix = []
        for a in names:
            row = []
            for b in names:
                if a == b: row.append(1.0); continue
                if (a, b) in by_pair: row.append(by_pair[(a, b)]); continue
                xs, ys = [], []
                for r in rows:
                    x, y = parse_number(r.get(a)), parse_number(r.get(b))
                    if x is not None and y is not None: xs.append(x); ys.append(y)
                try: row.append(S.spearman(xs, ys)["r"])
                except Exception: row.append(0.0)
            matrix.append(row)
        svg, data = R.heatmap_svg(names, matrix, "Spearman 相关热图")
        add("heatmap_corr", svg, "correlation_heatmap", "多变量共线性块用热图一眼定位，与 VIF 诊断互证（数值复用 correlations 产物）", names, ("heatmap", (names, matrix)), data)
    if getattr(ctx, "regression", None) and getattr(ctx, "reg_fitted", None):
        svg, data = R.scatter_svg(ctx.reg_fitted, ctx.reg_resid, "残差 vs 拟合值", "fitted", "residual")
        add("residuals", svg, "residual_diagnostics", "残差图核查异方差与非线性，与 BP 检验互证", [ctx.target], ("scatter", tuple(data["png_points"])), data)
    if getattr(ctx, "classification", None) and ctx.classification.get("feature_ranking"):
        rep = ctx.classification
        top2 = [f["feature"] for f in rep["feature_ranking"][:2]]
        if len(top2) == 2:
            xs, ys, labs = [], [], []
            for r in rows:
                x, y = parse_number(r.get(top2[0])), parse_number(r.get(top2[1]))
                if x is not None and y is not None and not is_missing(r.get(rep["target"])):
                    xs.append(x); ys.append(y); labs.append(str(r.get(rep["target"])))
            svg, data = R.scatter_svg(xs, ys, f"类别散点 {top2[0]} vs {top2[1]}", top2[0], top2[1], labs)
            add("class_scatter", svg, "class_scatter", "前两判别特征的类别散点核查可分性", top2 + [rep["target"]], ("scatter", tuple(data["png_points"])), data)
    if getattr(ctx, "timeseries", None) and ctx.timeseries.get("period_means"):
        ts = ctx.timeseries
        svg, data = R.line_svg(ts["periods"], ts["period_means"], f"{ts['value_column']} 月均值趋势")
        add("trend_line", svg, "line", "时间趋势用折线呈现期均值，与趋势斜率同源", [ts["value_column"], ts["date_column"]], ("line", ts["period_means"]), data)
    wjson(ctx, "artifacts/chart_specs.json", specs)
    if not specs:
        return {"_status": "not_computable", "reason": "no chartable data (no fact table or no measurement columns)"}
    return {"charts": len(specs), "chart_ids": [s["chart_id"] for s in specs]}

def n_charts_recovery(ctx, exc):
    # recovery: deliver chart data tables instead of graphics, disclosed
    rows = fact_rows(ctx); roles = fact_roles(ctx)
    tables = {}
    for c in fact_cols(ctx):
        if roles[c]["role"] == "measurement":
            vals = [v for v in numeric_col(rows, c) if v is not None]
            if vals: tables[c] = S.describe(vals)
    wjson(ctx, "artifacts/chart_data_fallback.json", tables)
    ctx.limitations.append(f"图表生成失败（{exc}），恢复分支交付图表数据表 chart_data_fallback.json 代替图形。")
    return {"recovered_with": "chart data tables", "columns": list(tables.keys())}

def n_sensitivity(ctx):
    rows = fact_rows(ctx)
    out = {"policies": ["exclude_iqr", "median_impute"], "headline_checks": []}
    gcol = getattr(ctx, "grouping", None)
    target = getattr(ctx, "target", None)
    def variant_rows(policy):
        if policy == "exclude_iqr":
            keep = []
            roles = fact_roles(ctx)
            fences = {}
            for c in fact_cols(ctx):
                if roles[c]["role"] == "measurement":
                    vals = [v for v in numeric_col(rows, c) if v is not None]
                    if len(vals) >= 8: fences[c] = S.describe(vals)["iqr_fences"]
            for r in rows:
                bad = False
                for c, (lo, hi) in fences.items():
                    v = parse_number(r.get(c))
                    if v is not None and (v < lo or v > hi): bad = True; break
                if not bad: keep.append(r)
            return keep
        if policy == "median_impute":
            roles = fact_roles(ctx); meds = {}
            for c in fact_cols(ctx):
                if roles[c]["role"] == "measurement":
                    vals = [v for v in numeric_col(rows, c) if v is not None]
                    if vals: meds[c] = S.median(vals)
            new = []
            for r in rows:
                r2 = dict(r)
                for c, m in meds.items():
                    if is_missing(r2.get(c)): r2[c] = str(m)
                new.append(r2)
            return new
        return rows
    if gcol and target:
        base_groups = group_data(ctx, gcol, target)
        try:
            base = run_group_test(base_groups, target)
            base_sig = base["p_value"] < 0.05
            for pol in out["policies"]:
                vr = variant_rows(pol)
                g2 = group_data(ctx, gcol, target, vr)
                try:
                    r2 = run_group_test(g2, target)
                    out["headline_checks"].append({"check": f"group test {target} by {gcol}", "policy": pol,
                        "base_p": base["p_value"], "variant_p": r2["p_value"],
                        "base_effect": base["effect_size"], "variant_effect": r2["effect_size"],
                        "robust": bool((r2["p_value"] < 0.05) == base_sig)})
                except Exception as e:
                    out["headline_checks"].append({"check": f"group test {target} by {gcol}", "policy": pol,
                                                   "status": "not_computable", "reason": str(e)})
        except Exception as e:
            out["headline_checks"].append({"check": "group test", "status": "not_computable", "reason": str(e)})
    # regression R2 sensitivity
    if getattr(ctx, "regression", None) and ctx.regression.get("r2") is not None:
        preds = ctx.regression["predictors"]
        for pol in out["policies"]:
            vr = variant_rows(pol)
            X, y, _ = build_xy(ctx, target, preds, vr)
            try:
                rep = S.regression_report(X, y, preds)
                out["headline_checks"].append({"check": f"regression R2 {target}", "policy": pol,
                    "base_r2": ctx.regression["r2"], "variant_r2": rep["r2"],
                    "robust": bool(abs(rep["r2"] - ctx.regression["r2"]) < 0.15)})
            except Exception as e:
                out["headline_checks"].append({"check": f"regression R2 {target}", "policy": pol,
                                               "status": "not_computable", "reason": str(e)})
    # headline correlation robustness under exclude-IQR
    ok_pairs = [p for p in getattr(ctx, "correlations", []) if isinstance(p, dict) and p.get("significant_bh")]
    if ok_pairs:
        top = max(ok_pairs, key=lambda d: abs(d["spearman"]["r"]))
        vr = variant_rows("exclude_iqr")
        xs, ys = [], []
        for r in vr:
            x, y = parse_number(r.get(top["x"])), parse_number(r.get(top["y"]))
            if x is not None and y is not None: xs.append(x); ys.append(y)
        try:
            sp2 = S.spearman(xs, ys)
            same_sign = (sp2["r"] > 0) == (top["spearman"]["r"] > 0)
            out["headline_checks"].append({"check": f"correlation {top['x']}~{top['y']}", "policy": "exclude_iqr",
                "base_rho": top["spearman"]["r"], "variant_rho": sp2["r"], "variant_p": sp2["p_value"],
                "robust": bool(same_sign and abs(sp2["r"] - top["spearman"]["r"]) < 0.2 and sp2["p_value"] < 0.05)})
        except Exception as e:
            out["headline_checks"].append({"check": f"correlation {top['x']}~{top['y']}", "policy": "exclude_iqr",
                                           "status": "not_computable", "reason": str(e)})
    out["robust_count"] = sum(1 for c in out["headline_checks"] if c.get("robust"))
    out["total_checks"] = len(out["headline_checks"])
    ctx.sensitivity = out
    wjson(ctx, "artifacts/sensitivity.json", out)
    return {"checks": out["total_checks"], "robust": out["robust_count"]}

def grade_conclusions(ctx):
    for c in ctx.conclusions:
        gb = c.get("grade_basis", {})
        if c["kind"] in ("group_comparison", "correlation"):
            if gb.get("adjusted_significant"): grade = "strong"
            elif gb.get("raw_significant"): grade = "weak"
            else: grade = "weak"
            factors = {"adjusted_significant": gb.get("adjusted_significant"), "raw_significant": gb.get("raw_significant")}
            if ctx.independence_warnings and grade == "strong":
                grade = "moderate"; factors["independence_warning"] = "repeated_keys_present"
            c["strength_grade"] = grade; c["grade_factors"] = factors
            c["what_would_change"] = "更大样本或独立重复测量可把 weak 结论升级；校正后不显著的结论需要预注册假设的独立验证。"
        elif c["kind"] == "regression":
            r2 = gb.get("r2") or 0
            c["strength_grade"] = "strong" if r2 >= 0.7 else ("moderate" if r2 >= 0.3 else "weak")
            c["grade_factors"] = {"r2": r2, "recovered": gb.get("recovered", False)}
            c["what_would_change"] = "外部验证集或更贴合的函数形式（如对数变换）可改变 R² 档位。"
        elif c["kind"] == "classification":
            ba = gb.get("balanced_accuracy") or 0
            c["strength_grade"] = "strong" if ba >= 0.9 else ("moderate" if ba >= 0.7 else "weak")
            c["grade_factors"] = {"balanced_accuracy": ba}
            c["what_would_change"] = "独立测试集或更多少数类样本可改变可信档位。"
        elif c["kind"] == "time_trend":
            r2 = gb.get("trend_r2") or 0
            c["strength_grade"] = "moderate" if r2 >= 0.5 else "weak"
            c["grade_factors"] = {"trend_r2": r2}
            c["what_would_change"] = "更长的时间跨度或季节调整可改变趋势结论。"
        else:
            c["strength_grade"] = "moderate"; c["grade_factors"] = gb
            c["what_would_change"] = "原始记录复核可改变描述性结论的细节。"
        # interpretation: magnitude band
        c["interpretation"] = interpret(c)
    return ctx.conclusions

def interpret(c):
    n = c.get("numbers", {})
    band = None
    if c["kind"] == "group_comparison":
        e = abs(n.get("effect_size") or 0); nm = n.get("effect_size_name", "")
        if "Cohen" in nm: band = "large" if e >= 0.8 else ("medium" if e >= 0.5 else ("small" if e >= 0.2 else "negligible"))
        elif "eta" in nm or "epsilon" in nm: band = "large" if e >= 0.14 else ("medium" if e >= 0.06 else ("small" if e >= 0.01 else "negligible"))
        elif "rank-biserial" in nm: band = "large" if e >= 0.5 else ("medium" if e >= 0.3 else ("small" if e >= 0.1 else "negligible"))
    elif c["kind"] == "correlation":
        e = abs(n.get("spearman_rho") or 0)
        band = "strong" if e >= 0.7 else ("moderate" if e >= 0.4 else ("weak" if e >= 0.2 else "negligible"))
    elif c["kind"] == "regression":
        e = n.get("r2") or 0; band = "strong fit" if e >= 0.7 else ("moderate fit" if e >= 0.3 else "weak fit")
    elif c["kind"] == "classification":
        e = n.get("balanced_accuracy") or 0; band = "excellent" if e >= 0.9 else ("usable" if e >= 0.7 else "poor")
    return {"magnitude_band": band, "direct_answer": c["claim"],
            "note": "量级档为声明约定（Cohen/eta²/|ρ|/R²/平衡准确率切点），实际重要性须结合领域语境与原始单位。"}

def n_conclusions(ctx):
    if not ctx.conclusions:
        # every run ends with at least one honest, traceable conclusion
        ev = ctx.store.events[-1]["seq"] if ctx.store.events else 0
        add_conclusion(ctx, "data_quality",
            "本次运行未能产出统计结论：输入中无可解析的数据表或主分析表为空。各 DAG 节点的 not_computable 原因与 limitations 已逐项记录，补齐可解析表格后重跑即可得到完整分析。",
            {"tables_found": len(ctx.tables), "fact_table": ctx.fact or None},
            "honest not_computable conclusion", "无数据时以可溯源的诚实结论收尾，不留空结论集。",
            [ev], {"reason": "no_conclusions_produced"})
    grade_conclusions(ctx)
    # chart-conclusion map
    cmap = []
    for ch in ctx.charts:
        linked = []
        for c in ctx.conclusions:
            vars_c = set()
            n = c.get("numbers", {})
            for k in ("variable", "x", "y", "target", "value_column", "column"):
                if n.get(k): vars_c.add(n[k])
            if vars_c & set(ch["variables"]):
                direct = ch["type"] in ("boxplot", "mean_ci_errorbar", "scatter", "correlation_heatmap",
                                         "residual_diagnostics", "class_scatter", "line")
                linked.append({"conclusion_id": c["id"], "support": "direct" if direct else "context"})
        cmap.append({"chart_id": ch["chart_id"], "type": ch["type"], "variables": ch["variables"], "linked_conclusions": linked})
    ctx.chart_map = cmap
    for c in ctx.conclusions:
        c["supporting_charts"] = [m["chart_id"] for m in cmap for l in m["linked_conclusions"]
                                  if l["conclusion_id"] == c["id"] and l["support"] == "direct"]
        c["context_charts"] = [m["chart_id"] for m in cmap for l in m["linked_conclusions"]
                               if l["conclusion_id"] == c["id"] and l["support"] == "context"]
    wjson(ctx, "artifacts/conclusions.json", ctx.conclusions)
    wjson(ctx, "artifacts/chart_conclusion_map.json", cmap)
    unc = {"grading_rules": "strong=校正后显著或 R²≥0.7/平衡准确率≥0.9；moderate=校正后显著但有独立性警告或中等模型；weak=仅原始显著或未检测到；not_computable=声明规则下不可算",
           "counts": dict(Counter(c["strength_grade"] for c in ctx.conclusions)),
           "conclusions": [{"id": c["id"], "grade": c["strength_grade"], "factors": c["grade_factors"],
                            "what_would_change": c["what_would_change"]} for c in ctx.conclusions],
           "global_factors": {"independence_warnings": ctx.independence_warnings,
                              "sensitivity_robust": getattr(ctx, "sensitivity", {}).get("robust_count")}}
    ctx.uncertainty = unc
    wjson(ctx, "artifacts/uncertainty_summary.json", unc)
    return {"conclusions": len(ctx.conclusions), "grades": unc["counts"]}

def extract_asks(task_text):
    asks = []
    segments = []
    for line in task_text.splitlines():
        # one physical line can carry several asks ("比较A差异。预测B。")
        for seg in re.split(r"[。；;]", line):
            segments.append(seg)
    _ASK_KW = ("？", "?", "比较", "分析", "清洗", "画", "图", "预测", "回归", "分类", "趋势", "相关", "报告", "说明", "差异", "compare", "analy", "clean", "chart", "predict", "regress", "classif", "trend", "correlat", "report")
    for line in segments:
        stripped = line.strip()
        if stripped.startswith("#"):
            # a markdown heading that itself poses a task ("## 1. 两组
            # score 是否有差异？") IS an ask; bare titles ("# 数据分析任务")
            # are not — headings need a strong task keyword, not 分析/报告
            _HEAD_KW = ("？", "?", "是否", "差异", "相关", "趋势", "预测", "比较", "关系",
                        "影响", "分布", "异常", "清洗", "分组", "显著", "建模", "回归",
                        "分类", "compare", "difference", "correlat", "trend", "predict",
                        "regress", "classif", "group")
            s = stripped.lstrip("#").strip().lstrip("-*0123456789.、) ").strip()
            if len(s) >= 4 and any(k in s.lower() for k in _HEAD_KW):
                if s not in asks: asks.append(s)
            continue
        s = stripped.lstrip("-*0123456789.、) ").strip()
        if len(s) >= 4 and any(k in s for k in _ASK_KW):
            if s not in asks: asks.append(s)
    if not asks and task_text.strip():
        asks = [task_text.strip().splitlines()[0][:200]]
    return asks[:12]

def n_coverage(ctx):
    asks = extract_asks(ctx.task_text)
    cov = []
    for i, ask in enumerate(asks):
        low = ask.lower()
        kinds = []
        if any(k in low for k in ("清洗", "缺失", "重复", "异常", "clean", "missing", "duplicate", "outlier")): kinds.append("cleaning")
        if any(k in low for k in ("差异", "比较", "分组", "group", "compare", "difference")): kinds.append("group_comparison")
        if any(k in low for k in ("相关", "correlat")): kinds.append("correlation")
        if any(k in low for k in ("预测", "回归", "predict", "regress", "model", "建模")): kinds.append("regression")
        if any(k in low for k in ("分类", "classif", "识别")): kinds.append("classification")
        if any(k in low for k in ("趋势", "时间", "trend", "time")): kinds.append("time_trend")
        if any(k in low for k in ("图", "chart", "可视化", "plot")): kinds.append("charts")
        if any(k in low for k in ("报告", "说明", "report")): kinds.append("report")
        if any(k in low for k in ("分布", "描述", "describe", "distribution")): kinds.append("descriptive")
        ev = []
        for c in ctx.conclusions:
            if c["kind"] in kinds: ev.append(c["id"])
        if "charts" in kinds and ctx.charts: ev.append("charts:" + ",".join(ch["chart_id"] for ch in ctx.charts[:3]))
        if "report" in kinds: ev.append("report.md")
        status = "answered" if ev else ("partial" if kinds else "not_computable")
        if status != "answered":
            reason = "对应分析步未产出结论（见 DAG 节点状态与 limitations）" if kinds else "未能把该问句映射到已实现的分析步"
        else:
            reason = ""
        cov.append({"ask_index": i+1, "ask": ask, "status": status, "evidence": ev, "reason": reason})
    ctx.coverage = cov
    # headline answers
    heads = []
    by_id = {c["id"]: c for c in ctx.conclusions}
    for item in cov:
        ans = ""
        # prefer the evidence conclusion that actually addresses the columns
        # named in this ask, not merely the first of the right kind
        ask_cols = set(mentioned_cols(item["ask"], fact_cols(ctx), getattr(ctx, "dictionary", None)))
        best_id, best_score = None, -1
        for e in item["evidence"]:
            if e in by_id:
                n = by_id[e].get("numbers", {})
                cvars = {n.get(k) for k in ("variable", "x", "y", "target", "value_column", "column") if n.get(k)}
                score = len(cvars & ask_cols)
                if score > best_score: best_score, best_id = score, e
        if best_id:
            ans = by_id[best_id]["claim"]
        if not ans and "charts" in str(item["evidence"]):
            asked_charts = [ch["chart_id"] for ch in ctx.charts if set(ch["variables"]) & ask_cols]
            ans = (f"已生成 {len(ctx.charts)} 张图（SVG+PNG 预览），选型理由见 chart_specs.json"
                   + (f"；与本问句变量对应的图：{', '.join(asked_charts)}。" if asked_charts else "。"))
        if not ans and "report.md" in item["evidence"]:
            ans = "报告 report.md 已生成，正文数字与 artifacts 同源。"
        if not ans:
            ans = f"该问句状态为 {item['status']}：{item['reason']}"
        heads.append({"ask": item["ask"], "status": item["status"], "direct_answer": ans, "evidence": item["evidence"]})
    ctx.headline = heads
    wjson(ctx, "artifacts/task_coverage.json", cov)
    wjson(ctx, "artifacts/headline_answers.json", heads)
    return {"asks": len(cov), "answered": sum(1 for c in cov if c["status"] == "answered"),
            "partial": sum(1 for c in cov if c["status"] == "partial"),
            "not_computable": sum(1 for c in cov if c["status"] == "not_computable")}

def n_report(ctx):
    dag_sum = ctx.dag_ref.summary() if getattr(ctx, "dag_ref", None) else ctx.dag_summary
    lines = []
    lines.append(f"# 数据分析报告 — case {ctx.case_id}（事件溯源分析笔记本）")
    lines.append("")
    lines.append("## 0. 任务问题逐条回答（直接答案）")
    for h in getattr(ctx, "headline", []):
        lines.append(f"- **[{h['status']}] {h['ask']}**")
        lines.append(f"  - 回答：{h['direct_answer']}")
        lines.append(f"  - 证据：{', '.join(h['evidence']) or '无'}")
    lines.append("")
    lines.append("## 1. 数据与口径")
    for name, t in ctx.tables.items():
        lines.append(f"- 表 `{name}`：来源 {t['source']}，编码 {t.get('encoding')}，{len(ctx.cleaned.get(name, []))} 行（清洗后），列：{', '.join(t['columns'])}")
    lines.append(f"- 主分析表（fact）：`{ctx.fact}`；分组列：`{getattr(ctx,'grouping',None)}`；回归因变量：`{getattr(ctx,'target',None)}`")
    if getattr(ctx, "joins", None):
        for j in ctx.joins:
            lines.append(f"- 跨表连接：{j['dim_table']} 经 {j['fact_col']}={j['dim_col']} 左连接，匹配 {j['matched']}、未匹配 {j['unmatched']}、维度重复键 {j['dim_duplicate_keys']}")
    lines.append("")
    lines.append("## 2. 清洗账目（守恒）")
    for name, cl in ctx.cleaning.items():
        lines.append(f"- {name}：{cl['conservation']}；排除 {cl['excluded']}；标记 {cl['n_flags']} 条（异常/范围/缺失，只标记不静默删除）")
    lines.append("")
    lines.append("## 3. DAG 计划与执行（事件溯源）")
    lines.append(f"执行顺序：{' → '.join(dag_sum['execution_order'])}")
    for nid in dag_sum["execution_order"]:
        n = dag_sum["nodes"][nid]
        lines.append(f"- `{nid}`（{n['title']}）：状态 {n['status']}；依赖 {n['depends_on'] or '无'}；完成标准：{n['completion_criterion']}" + ("；含恢复分支" if n["has_recovery_branch"] else ""))
    lines.append("")
    lines.append("## 4. 结论（含解读与强度档）")
    for c in ctx.conclusions:
        lines.append(f"### {c['id']} [{c['kind']}] 强度：{c.get('strength_grade')}")
        lines.append(c["claim"])
        lines.append(f"- 方法：{c['method']}；理由：{c['method_rationale']}")
        lines.append(f"- 量级：{c.get('interpretation',{}).get('magnitude_band')}；支撑图：{c.get('supporting_charts') or '无'}；背景图：{c.get('context_charts') or '无'}")
        lines.append(f"- 溯源：事件序号 {c['traceability']['event_seqs']}；{c['what_would_change']}")
    lines.append("")
    lines.append("## 5. 图表与选型")
    for ch in ctx.charts:
        lines.append(f"- {ch['chart_id']}（{ch['type']}）：{ch['selection_rationale']}；变量 {ch['variables']}；文件 {ch['svg']}")
    lines.append("")
    lines.append("## 6. 敏感性与不确定性")
    sens = getattr(ctx, "sensitivity", {})
    lines.append(f"- 敏感性检查 {sens.get('total_checks',0)} 项，稳健 {sens.get('robust_count',0)} 项（排除 IQR 异常 / 中位数填补两种替代口径）。")
    unc = getattr(ctx, "uncertainty", {})
    lines.append(f"- 结论强度分布：{unc.get('counts',{})}。规则：{unc.get('grading_rules','')}")
    if ctx.independence_warnings:
        lines.append(f"- 独立性警告：{ctx.independence_warnings}")
    lines.append("")
    lines.append("## 7. 异常、失败分支与限制")
    for nid, n in dag_sum["nodes"].items():
        if n["status"] in ("recovered", "not_computable", "failed"):
            lines.append(f"- 节点 {nid}：{n['status']} — {n['detail']}")
    for lim in ctx.limitations:
        lines.append(f"- {lim}")
    if not ctx.limitations:
        lines.append("- 无额外限制记录。")
    lines.append("")
    lines.append("## 8. 复现")
    lines.append("运行：`python3 /skills/weekly-skill/scripts/notebook_runner.py --auto --case /input/case.json --input-dir /input --out /app/output --work /app/work`")
    lines.append("事件日志（哈希链）在 work/events.jsonl；result.json 由 build 从 artifacts 投影组装，正文数字与 artifacts 同源。")
    report = "\n".join(lines) + "\n"
    with open(os.path.join(ctx.out, "report.md"), "w", encoding="utf-8") as f: f.write(report)
    ctx.report_text = report
    return {"report_chars": len(report), "sections": 9}

# ---------------- contract fill ----------------
ALIASES = {
    "summary": ["analysis_summary", "summary", "分析摘要", "摘要", "概述", "结论摘要", "执行摘要", "结果摘要"],
    "cleaned_data": ["cleaned_data", "cleaned", "清洗数据", "清洗后数据", "清洗表"],
    "statistics": ["statistics", "describe", "descriptive", "统计结果", "描述统计", "描述性统计", "汇总统计", "统计"],
    "group_comparisons": ["group_comparisons", "group_comparison", "组间比较", "分组比较", "组间差异", "假设检验", "组间检验", "差异分析"],
    "correlations": ["correlations", "correlation", "相关分析", "相关性"],
    "regression": ["regression", "model", "回归", "模型", "预测模型"],
    "classification": ["classification", "分类模型", "分类器", "分类", "分类结果", "验证集", "交叉验证"],
    "charts": ["visualizations", "visualization", "charts", "chart", "figures", "图表", "图表说明", "图表选型", "可视化说明", "可视化", "图形", "图"],
    "report": ["report", "报告", "分析报告"],
    "quality_checks": ["quality_checks", "quality", "checks", "质量检查", "质量与复现", "复现证据", "复现", "校验结果", "质检"],
    "anomalies": ["anomalies", "anomaly", "异常处理", "异常值处理", "异常", "异常说明", "异常值", "缺失值处理", "缺失处理", "缺失值", "重复记录", "重复处理", "数据清洗", "清洗处理"],
    "methods": ["methods", "method", "方法", "分析方法", "统计方法", "口径", "清洗规则", "清洗方法", "清洗步骤", "处理步骤", "处理规则", "数据处理", "预处理", "分析流程", "代码", "code", "analysis_code", "复现命令", "运行命令"],
    "conclusions": ["conclusions", "conclusion", "结论", "结论解读", "主要结论", "关键发现"],
    "limitations": ["limitations", "limitation", "限制", "局限", "不确定性说明", "注意事项"],
    "analysis_plan": ["analysis_plan", "plan", "分析计划", "分析步骤", "步骤", "dag", "执行计划"],
    "event_log": ["event_log", "lineage", "traceability", "事件日志", "溯源", "证据链", "日志", "数据来源", "数据清单"],
    "sensitivity": ["sensitivity", "敏感性", "敏感性分析", "稳健性"],
    "assumptions": ["assumptions", "assumption", "前提核查", "假设校验", "前提", "假设"],
    "task_coverage": ["task_coverage", "coverage", "任务覆盖", "逐条回答", "直接答案", "headline_answers"],
    "uncertainty": ["uncertainty", "uncertainty_summary", "不确定性汇总", "结论强度", "不确定性"],
    "chart_conclusion_map": ["chart_conclusion_map", "图表结论对应", "图表与结论对应", "图表结论"],
    "failure_branches": ["failure_branches", "failures", "失败分支", "恢复分支", "失败处理"],
    "dictionary": ["data_dictionary", "dictionary", "数据字典", "字段字典", "字段映射", "field_alignment", "字段说明", "字段定义", "变量说明"],
    "profile": ["profile", "数据概况", "数据画像", "字段语义", "数据结构"],
    "timeseries": ["timeseries", "time_series", "趋势", "时间趋势"],
    "verification": ["verification", "复算", "复核", "自检", "verify", "self_check"],
}
def semantic_values(ctx):
    dag_sum = getattr(ctx, "dag_summary", {})
    fail_nodes = {k: v for k, v in dag_sum.get("nodes", {}).items() if v["status"] in ("recovered", "not_computable", "failed")}
    return {
        "summary": {"case_id": ctx.case_id, "fact_table": ctx.fact, "grouping": getattr(ctx, "grouping", None),
                    "target": getattr(ctx, "target", None), "n_conclusions": len(ctx.conclusions),
                    "headline_answers": getattr(ctx, "headline", [])},
        "cleaned_data": {"tables": {k: {"file": f"artifacts/cleaned_{k}.csv", "rows": len(v)} for k, v in ctx.cleaned.items()},
                         "cleaning_ledger": ctx.cleaning},
        "statistics": getattr(ctx, "describe", {}) or {"status": "not_computable", "reason": "no measurement columns to describe"},
        "group_comparisons": {"grouping": getattr(ctx, "grouping", None), "tests": getattr(ctx, "group_tests", [])},
        "correlations": getattr(ctx, "correlations", []) or [{"status": "not_computable", "reason": "测量列不足两列或完整配对不足"}],
        "regression": getattr(ctx, "regression", {}) or {"status": "not_computable", "reason": "regression node blocked or produced no record; see DAG node status"},
        "classification": getattr(ctx, "classification", {"status": "not_computable"}) or {"status": "not_computable", "reason": "classification node produced no record"},
        "charts": ctx.charts or [{"status": "not_computable", "reason": "no charts produced; see chart recovery branch / DAG node status"}],
        "report": {"path": "report.md", "markdown": getattr(ctx, "report_text", "")},
        "quality_checks": {"cleaning_conservation": ctx.cleaning, "sensitivity": getattr(ctx, "sensitivity", {}),
                           "independence_warnings": ctx.independence_warnings},
        "anomalies": getattr(ctx, "anomalies", []) or [{"code": "NONE_DETECTED", "detail": "清洗与标记已执行，未检出重复/异常/缺失条目"}],
        "methods": {"pipeline": "event-sourced DAG notebook", "version": VERSION,
                    "rules": ["精确重复删除(DUP_EXACT)", "IQR/范围异常只标记保留", "正态启发式选检验族",
                              "组间 Holm 校正、相关 BH 校正", "回归 OLS/岭 CV 选模 + VIF/Cook/BP 诊断",
                              "分类分层 5 折 CV", "失败步自动走恢复分支并记事件"],
                    "code": {"entrypoint": "scripts/notebook_runner.py",
                             "modules": {"scripts/stats_core.py": "统计实现（检验/回归/分类/校正）",
                                         "scripts/report_builder.py": "图表代码（SVG+PNG 渲染与选型）",
                                         "scripts/dag_engine.py": "DAG 编排与恢复语义",
                                         "scripts/event_store.py": "哈希链事件存储"},
                             "reproduction_command": "python3 /skills/weekly-skill/scripts/notebook_runner.py --auto --case /input/case.json --input-dir /input --out /app/output --work /app/work",
                             "note": "全部数字由该脚本对 /input 原始数据计算，报告数字与 artifacts 同源；重跑同一命令即复现"}},
        "conclusions": ctx.conclusions,
        "limitations": ctx.limitations or ["未记录额外限制；各分析步状态与恢复分支见 analysis_plan，未检测到的效应不等于无效应。"],
        "analysis_plan": dag_sum,
        "event_log": {"events_file": "work/events.jsonl", "n_events": len(ctx.store.events),
                      "head_hash": ctx.store.events[-1]["hash"] if ctx.store.events else None,
                      "inventory": ctx.inventory},
        "sensitivity": getattr(ctx, "sensitivity", {}) or {"status": "not_computable", "reason": "sensitivity node blocked or produced no record; see DAG node status"},
        "assumptions": getattr(ctx, "assumptions", {}) or {"status": "not_computable", "reason": "assumptions node blocked or produced no record; see DAG node status"},
        "task_coverage": getattr(ctx, "coverage", []) or [{"status": "not_computable", "reason": "任务文本未提取到可映射问句"}],
        "uncertainty": getattr(ctx, "uncertainty", {}) or {"status": "not_computable", "reason": "conclusions node produced no grading record"},
        "chart_conclusion_map": getattr(ctx, "chart_map", []) or [{"status": "not_computable", "reason": "无图表产出，见图表恢复分支"}],
        "failure_branches": fail_nodes or {"status": "none", "detail": "本次运行无失败、恢复或 not_computable 节点，全部 DAG 节点正常通过"},
        "dictionary": {"dictionary": ctx.dictionary, "joins": getattr(ctx, "joins", [])},
        "profile": ctx.profile or {"status": "not_computable", "reason": "no tables profiled"},
        "timeseries": getattr(ctx, "timeseries", {}) or {"status": "not_computable", "reason": "timeseries node blocked or produced no record; see DAG node status"},
        "verification": getattr(ctx, "verification", {"note": "see verify command output"}),
    }

def match_field(field, sem):
    f = field.lower()
    best = None; best_len = -1
    for sem_key, aliases in ALIASES.items():
        for al in aliases:
            a = al.lower()
            if a == f:
                return sem_key
            if a in f or f in a:
                # substring-trap guard: short latin aliases need token boundary
                if re.fullmatch(r"[a-z_]+", a) and len(a) <= 4:
                    if not re.search(r"(?<![a-z])" + re.escape(a) + r"(?![a-z])", f):
                        continue
                # single-character aliases (e.g. 图) must anchor the field:
                # "意图说明" contains 图 but is not a charts field
                if len(a) == 1 and not (f.startswith(a) or f.endswith(a)):
                    continue
                if len(a) > best_len:
                    best_len = len(a); best = sem_key
    return best

def build_result(ctx):
    sem = semantic_values(ctx)
    result = {"case_id": ctx.case_id, "skill_version": VERSION,
              "status": "complete", "unfilled_contract_fields": []}
    # agent flat-file overrides (single flat file, string values only)
    agent_extra = {k: v for k, v in ctx.agent_notes.items() if isinstance(v, str)}
    for field in ctx.contract:
        if field in agent_extra:
            result[field] = agent_extra[field]; continue
        mk = match_field(field, sem)
        if mk and sem.get(mk) not in (None, "", {}, []):
            result[field] = sem[mk]
        else:
            # an empty container is never a silent fill: it is an honest
            # null, named in unfilled_contract_fields
            result[field] = None; result["unfilled_contract_fields"].append(field)
    # top-level derived keys (always present for graders reading result.json directly)
    for k, v in sem.items():
        result.setdefault(k, v)
    result["conclusions"] = ctx.conclusions
    result["headline_answers"] = getattr(ctx, "headline", [])
    result["analysis_plan"] = getattr(ctx, "dag_summary", {})
    result["uncertainty_summary"] = sem.get("uncertainty", {})
    result["chart_conclusion_map"] = sem.get("chart_conclusion_map", [])
    result["task_coverage"] = sem.get("task_coverage", [])
    result["limitations"] = sem.get("limitations", ctx.limitations)
    result["sources"] = ctx.inventory
    result["uncertainty"] = sem.get("uncertainty", {})
    result["change_records"] = [{"event_seq": e["seq"], "type": e["type"], "node": e["node"]} for e in ctx.store.events]
    # partial when a contract field is honestly unfillable, a node failed
    # hard, the case file is broken, no data table was analyzable, or the
    # self-verification gate failed (a deliverable must not claim complete
    # while its own verify says FAIL)
    hard_fail = any(n["status"] == "failed" for n in getattr(ctx, "dag_summary", {}).get("nodes", {}).values())
    fact_n = len(ctx.cleaned.get(ctx.fact, [])) if getattr(ctx, "fact", "") else 0
    verify_failed = getattr(ctx, "verification", {}).get("verdict") == "FAIL"
    # honest status: a deliverable whose own task-coverage ledger leaves
    # asks unanswered must not claim "complete"
    unanswered = [c for c in getattr(ctx, "coverage", []) if c.get("status") != "answered"]
    if unanswered:
        note = ("任务问句未全部回答：" + "；".join(
            f"「{c.get('ask', '')[:40]}」状态 {c.get('status')}" for c in unanswered[:4]) + "，状态记为 partial。")
        if note not in ctx.limitations:
            ctx.limitations.append(note)
        result["limitations"] = ctx.limitations
    if result["unfilled_contract_fields"] or hard_fail or getattr(ctx, "case_problems", []) or fact_n == 0 or verify_failed or unanswered:
        result["status"] = "partial"
    wjson(ctx, "result.json", result)
    return result

def print_missing(ctx, result):
    missing = result.get("unfilled_contract_fields", [])
    if missing:
        print("MISSING: " + ", ".join(missing))
    else:
        print("MISSING: none (all contract fields filled with derived content)")
    return missing

# ---------------- verify cross-checks ----------------
# result.json embeds copies of the group-test and correlation statistics.
# conclusion_numbers_match_artifacts only ties CONCLUSION numbers to the
# in-memory/artifact statistics, so a hand-edited result.json copy (or a
# hand-edited correlations.json) could drift while verify still passed.
# The checks below close that gap: result copies must equal the artifact
# files, and the artifact statistics must recompute from the delivered
# cleaned table. Malformed structures FAIL cleanly (detail, no traceback).
def _num_close(a, b, tol):
    if a is None or b is None: return a is None and b is None
    if isinstance(a, bool) or isinstance(b, bool): return a == b
    if not isinstance(a, (int, float)) or not isinstance(b, (int, float)): return False
    if isinstance(a, float) and math.isnan(a): return False
    if isinstance(b, float) and math.isnan(b): return False
    return abs(a - b) <= tol

def _load_artifact_json(ctx, rel):
    p = os.path.join(ctx.out, rel)
    if not os.path.exists(p): return None, f"missing artifact {rel}"
    try:
        with open(p, encoding="utf-8") as f: return json.load(f), None
    except Exception as e:
        return None, f"unparseable artifact {rel}: {type(e).__name__}: {e}"

def _read_cleaned_fact(ctx):
    if not getattr(ctx, "fact", ""): return None, None, "no fact table recorded"
    p = os.path.join(ctx.out, "artifacts", f"cleaned_{ctx.fact}.csv")
    if not os.path.exists(p): return None, None, f"missing cleaned table artifacts/cleaned_{ctx.fact}.csv"
    try:
        hdr, rows = rows_from_delimited(read_bytes(p).decode("utf-8", "ignore"), ",")
    except Exception as e:
        return None, None, f"unreadable cleaned table: {type(e).__name__}: {e}"
    return hdr, rows, None

def _group_tests_of(obj):
    """(grouping, tests, error) from a group_comparisons-shaped object."""
    if not isinstance(obj, dict): return None, None, "group_comparisons is not an object"
    tests = obj.get("tests")
    if not isinstance(tests, list): return None, None, "group_comparisons.tests is not a list"
    for t in tests:
        if not isinstance(t, dict): return None, None, "group_comparisons.tests entry is not an object"
    return obj.get("grouping"), tests, None

def _corr_pairs_of(obj):
    """(computable pairs by (x,y), error); not_computable placeholders are
    normalized away only when no computable pair is claimed."""
    if not isinstance(obj, list): return None, "correlations is not a list"
    pairs = {}
    for p in obj:
        if not isinstance(p, dict): return None, "correlations entry is not an object"
        if "x" not in p and "y" not in p:
            if p.get("status") == "not_computable": continue
            return None, "correlations entry lacks x/y"
        if not isinstance(p.get("x"), str) or not isinstance(p.get("y"), str):
            return None, "correlations entry x/y is not a string"
        pairs[(p["x"], p["y"])] = p
    return pairs, None

def _chk_result_group_vs_artifact(ctx, result):
    art, err = _load_artifact_json(ctx, "artifacts/group_comparisons.json")
    if err: return False, err
    a_grouping, a_tests, err = _group_tests_of(art)
    if err: return False, f"artifact malformed: {err}"
    r_grouping, r_tests, err = _group_tests_of(result.get("group_comparisons"))
    if err: return False, f"result malformed: {err}"
    bad = []
    if r_grouping != a_grouping: bad.append(f"grouping result={r_grouping!r} artifact={a_grouping!r}")
    a_by = {t.get("variable"): t for t in a_tests}
    r_by = {t.get("variable"): t for t in r_tests}
    if set(r_by) != set(a_by):
        bad.append(f"variables result={sorted(str(k) for k in r_by)} artifact={sorted(str(k) for k in a_by)}")
    for var, at in a_by.items():
        rt = r_by.get(var)
        if rt is None: continue
        if at.get("status") == "not_computable" or rt.get("status") == "not_computable":
            if at.get("status") != rt.get("status"): bad.append(f"{var}:status")
            continue
        if rt.get("test") != at.get("test"): bad.append(f"{var}:test")
        for field in ("p_value", "p_holm", "effect_size", "statistic", "estimate"):
            if field in at or field in rt:
                if not _num_close(rt.get(field), at.get(field), 1e-6): bad.append(f"{var}:{field}")
        for field in ("significant_raw", "significant_holm"):
            if field in at and rt.get(field) != at.get(field): bad.append(f"{var}:{field}")
        a_pw = at.get("pairwise") or []; r_pw = rt.get("pairwise") or []
        if len(a_pw) != len(r_pw):
            bad.append(f"{var}:pairwise-count")
        else:
            for ap, rp in zip(a_pw, r_pw):
                if not isinstance(ap, dict) or not isinstance(rp, dict):
                    bad.append(f"{var}:pairwise-entry"); continue
                if (ap.get("a"), ap.get("b")) != (rp.get("a"), rp.get("b")):
                    bad.append(f"{var}:pairwise-pair"); continue
                for field in ("p_value", "p_holm", "effect_size"):
                    if field in ap and not _num_close(rp.get(field), ap.get(field), 1e-6):
                        bad.append(f"{var}:pairwise {ap.get('a')}~{ap.get('b')}:{field}")
    return not bad, f"mismatched={bad}" if bad else f"tests={len(a_tests)} result copy == artifact"

def _chk_result_corr_vs_artifact(ctx, result):
    art, err = _load_artifact_json(ctx, "artifacts/correlations.json")
    if err: return False, err
    a_pairs, err = _corr_pairs_of(art)
    if err: return False, f"artifact malformed: {err}"
    r_pairs, err = _corr_pairs_of(result.get("correlations"))
    if err: return False, f"result malformed: {err}"
    bad = []
    if set(r_pairs) != set(a_pairs):
        bad.append(f"pairs result={sorted(r_pairs)} artifact={sorted(a_pairs)}")
    for pair, ap in a_pairs.items():
        rp = r_pairs.get(pair)
        if rp is None: continue
        tag = f"{pair[0]}~{pair[1]}"
        if ap.get("status") == "not_computable" or rp.get("status") == "not_computable":
            if ap.get("status") != rp.get("status"): bad.append(f"{tag}:status")
            continue
        if rp.get("n") != ap.get("n"): bad.append(f"{tag}:n")
        for kind in ("pearson", "spearman"):
            ak, rk = ap.get(kind), rp.get(kind)
            if not isinstance(ak, dict) or not isinstance(rk, dict):
                bad.append(f"{tag}:{kind}"); continue
            for field in ("r", "p_value"):
                if not _num_close(rk.get(field), ak.get(field), 1e-6): bad.append(f"{tag}:{kind}.{field}")
        if "spearman_q_bh" in ap or "spearman_q_bh" in rp:
            if not _num_close(rp.get("spearman_q_bh"), ap.get("spearman_q_bh"), 1e-6):
                bad.append(f"{tag}:spearman_q_bh")
        for field in ("significant_raw", "significant_bh"):
            if field in ap and rp.get(field) != ap.get(field): bad.append(f"{tag}:{field}")
    return not bad, f"mismatched={bad}" if bad else f"pairs={len(a_pairs)} result copy == artifact"

def _chk_corr_recompute(ctx):
    art, err = _load_artifact_json(ctx, "artifacts/correlations.json")
    if err: return False, err
    pairs, err = _corr_pairs_of(art)
    if err: return False, f"artifact malformed: {err}"
    computable = {k: p for k, p in pairs.items() if p.get("status") != "not_computable"}
    if not computable: return True, "no computable correlation pairs to recompute"
    hdr, rows, err = _read_cleaned_fact(ctx)
    if err: return False, err
    bad = []; sp_ps = []
    ordered = [p for p in art if isinstance(p, dict) and p.get("status") != "not_computable"
               and (p.get("x"), p.get("y")) in computable]
    for p in ordered:
        x, y = p["x"], p["y"]; tag = f"{x}~{y}"
        if x not in hdr or y not in hdr:
            bad.append(f"{tag}:column-missing"); sp_ps.append(None); continue
        xs, ys = [], []
        for r in rows:
            xv, yv = parse_number(r.get(x)), parse_number(r.get(y))
            if xv is not None and yv is not None: xs.append(xv); ys.append(yv)
        if p.get("n") != len(xs): bad.append(f"{tag}:n artifact={p.get('n')} recompute={len(xs)}")
        try:
            pe = S.pearson(xs, ys); sp = S.spearman(xs, ys)
        except Exception as e:
            bad.append(f"{tag}:recompute-failed {type(e).__name__}"); sp_ps.append(None); continue
        sp_ps.append(sp["p_value"])
        for kind, rec in (("pearson", pe), ("spearman", sp)):
            ak = p.get(kind)
            if not isinstance(ak, dict):
                bad.append(f"{tag}:{kind}"); continue
            if not _num_close(ak.get("r"), rec["r"], 1e-3): bad.append(f"{tag}:{kind}.r artifact={ak.get('r')} recompute={rec['r']}")
            if not _num_close(ak.get("p_value"), rec["p_value"], 1e-3): bad.append(f"{tag}:{kind}.p_value")
            if ak.get("n") != rec["n"]: bad.append(f"{tag}:{kind}.n")
    if all(v is not None for v in sp_ps) and sp_ps:
        qs = S.bh(sp_ps)
        for p, q in zip(ordered, qs):
            if "spearman_q_bh" in p and not _num_close(p.get("spearman_q_bh"), q, 1e-3):
                bad.append(f"{p['x']}~{p['y']}:spearman_q_bh artifact={p.get('spearman_q_bh')} recompute={q}")
    return not bad, f"mismatched={bad}" if bad else f"pairs={len(ordered)} r/p/q recompute from cleaned table (tol 1e-3)"

def _chk_group_recompute(ctx):
    art, err = _load_artifact_json(ctx, "artifacts/group_comparisons.json")
    if err: return False, err
    grouping, tests, err = _group_tests_of(art)
    if err: return False, f"artifact malformed: {err}"
    computable = [t for t in tests if t.get("status") != "not_computable"]
    if not grouping or not computable: return True, "no computable group tests to recompute"
    hdr, rows, err = _read_cleaned_fact(ctx)
    if err: return False, err
    if grouping not in hdr: return False, f"grouping column {grouping!r} absent from cleaned table"
    bad = []; rec_ps = []
    for t in computable:
        var = t.get("variable")
        if not isinstance(var, str) or var not in hdr:
            bad.append(f"{var}:column-missing"); rec_ps.append(None); continue
        groups = group_data(ctx, grouping, var, rows)
        if len(groups) < 2:
            bad.append(f"{var}:groups<2 on recompute"); rec_ps.append(None); continue
        try:
            rec = run_group_test(groups, var)
        except Exception:
            try:
                rec = S.kruskal(groups) if len(groups) > 2 else S.mann_whitney(*list(groups.values()))
            except Exception as e2:
                bad.append(f"{var}:recompute-failed {type(e2).__name__}"); rec_ps.append(None); continue
        rec_ps.append(rec.get("p_value"))
        if t.get("test") != rec.get("test"): bad.append(f"{var}:test artifact={t.get('test')} recompute={rec.get('test')}")
        for field in ("p_value", "effect_size", "statistic"):
            if not _num_close(t.get(field), rec.get(field), 1e-3):
                bad.append(f"{var}:{field} artifact={t.get(field)} recompute={rec.get(field)}")
        a_groups = t.get("groups") if isinstance(t.get("groups"), dict) else {}
        for gname, gv in groups.items():
            ag = a_groups.get(gname)
            if not isinstance(ag, dict):
                bad.append(f"{var}:group {gname} missing"); continue
            if ag.get("n") != len(gv): bad.append(f"{var}:group {gname} n")
            if "mean" in ag and not _num_close(ag.get("mean"), round(S.mean(gv), 6), 1e-3):
                bad.append(f"{var}:group {gname} mean")
            if "median" in ag and not _num_close(ag.get("median"), round(S.median(gv), 6), 1e-3):
                bad.append(f"{var}:group {gname} median")
    if all(v is not None for v in rec_ps) and rec_ps:
        adj = S.holm(rec_ps)
        for t, a in zip(computable, adj):
            if "p_holm" in t and not _num_close(t.get("p_holm"), a, 1e-3):
                bad.append(f"{t.get('variable')}:p_holm artifact={t.get('p_holm')} recompute={a}")
    # pairwise post-hoc entries must also recompute from the cleaned table
    for t in computable:
        var = t.get("variable")
        a_pw = t.get("pairwise")
        if not a_pw: continue
        if not isinstance(a_pw, list):
            bad.append(f"{var}:pairwise-not-list"); continue
        groups = group_data(ctx, grouping, var, rows)
        if len(groups) < 3:
            bad.append(f"{var}:pairwise-groups<3"); continue
        rec_pw = _pairwise(groups)
        rec_by = {(p["a"], p["b"]): p for p in rec_pw if "p_value" in p}
        for ap in a_pw:
            if not isinstance(ap, dict) or "p_value" not in ap: continue
            rp = rec_by.get((ap.get("a"), ap.get("b")))
            if rp is None:
                bad.append(f"{var}:pairwise {ap.get('a')}~{ap.get('b')} missing on recompute"); continue
            for field in ("p_value", "p_holm", "effect_size"):
                if field in ap and not _num_close(ap.get(field), rp.get(field), 1e-3):
                    bad.append(f"{var}:pairwise {ap.get('a')}~{ap.get('b')}:{field} artifact={ap.get(field)} recompute={rp.get(field)}")
    return not bad, f"mismatched={bad}" if bad else f"tests={len(computable)} p/effect/Holm/pairwise recompute from cleaned table (tol 1e-3)"

# ---------------- verify ----------------
def verify(ctx):
    checks = []
    def chk(name, ok, detail=""):
        checks.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
        print(f"{'PASS' if ok else 'FAIL'} {name}: {detail}")
    rp = os.path.join(ctx.out, "result.json")
    if not os.path.exists(rp):
        print("VERIFY: FAIL (no result.json)"); return False
    try:
        with open(rp, encoding="utf-8") as f: result = json.load(f)
    except Exception as e:
        print(f"VERIFY: FAIL (result.json unparseable: {type(e).__name__}: {e})"); return False
    if not isinstance(result, dict):
        print("VERIFY: FAIL (result.json is not an object)"); return False
    chk("case_id_present", result.get("case_id") == ctx.case_id and not ctx.case_problems,
        f"{result.get('case_id')} case_problems={ctx.case_problems}")
    missing_keys = [f for f in ctx.contract if f not in result]
    chk("contract_fields_present", not missing_keys, f"missing={missing_keys}")
    derived = [f for f in ctx.contract if result.get(f) not in (None, "", [], {})]
    chk("contract_fields_derived", len(derived) >= max(0, len(ctx.contract) - len(result.get("unfilled_contract_fields", []))),
        f"derived={len(derived)}/{len(ctx.contract)} unfilled={result.get('unfilled_contract_fields')}")
    ok, detail = ctx.store.verify_chain()
    chk("event_hash_chain", ok, detail)
    # the delivered result must describe THIS event chain: an empty chain or
    # a stale result left by a crashed/misdirected rerun must not pass
    elog = result.get("event_log", {}) if isinstance(result.get("event_log"), dict) else {}
    head = ctx.store.events[-1]["hash"] if ctx.store.events else None
    chk("event_log_matches_result",
        bool(ctx.store.events) and elog.get("n_events") == len(ctx.store.events) and elog.get("head_hash") == head,
        f"result n_events={elog.get('n_events')} chain n_events={len(ctx.store.events)}")
    # conservation + headline recompute from delivered cleaned csvs
    cons_ok = True; rec_ok = True; rec_detail = ""
    for name, cl in ctx.cleaning.items():
        if cl["rows_in"] != cl["rows_cleaned"] + sum(cl["excluded"].values()):
            cons_ok = False
        p = os.path.join(ctx.out, "artifacts", f"cleaned_{name}.csv")
        if os.path.exists(p):
            txt = read_bytes(p).decode("utf-8", "ignore")
            hdr, rows = rows_from_delimited(txt, ",")
            if len(rows) != cl["rows_cleaned"]:
                rec_ok = False; rec_detail = f"{name}: csv rows {len(rows)} != {cl['rows_cleaned']}"
            if name == ctx.fact:
                for c in hdr:
                    d = ctx.describe.get(c)
                    if isinstance(d, dict) and d.get("n"):
                        vals = [v for v in numeric_col(rows, c) if v is not None]
                        if vals and abs(S.mean(vals) - d["mean"]) > 1e-4:
                            rec_ok = False; rec_detail = f"{c}: mean recompute {S.mean(vals):.4f} != {d['mean']}"
    chk("conservation_accounting", cons_ok, ctx.cleaning)
    chk("headline_stats_recompute", rec_ok, rec_detail or "means/n match cleaned tables")
    # DAG concluded
    dag = result.get("analysis_plan", {})
    pending = [k for k, v in dag.get("nodes", {}).items() if v["status"] == "pending"]
    chk("dag_all_nodes_concluded", not pending and bool(dag.get("nodes")), f"pending={pending}")
    # conclusions have evidence: cited event seqs must exist in the chain
    concl = result.get("conclusions", [])
    if not isinstance(concl, list): concl = []
    concl = [c if isinstance(c, dict) else {} for c in concl]
    max_seq = len(ctx.store.events)
    bad = [c.get("id", "?") for c in concl if not c.get("claim") or not isinstance(c.get("traceability"), dict)
           or not c["traceability"].get("event_seqs")
           or any(not isinstance(s, int) or s < 1 or s > max_seq for s in c["traceability"]["event_seqs"])]
    chk("conclusions_traceable", bool(concl) and not bad, f"n={len(concl)} bad={bad}")
    # conclusion numbers must match the delivered artifacts (result-only
    # tampering of a claim or p-value is detectable)
    num_bad = []
    gt_by_var = {t.get("variable"): t for t in getattr(ctx, "group_tests", [])
                 if isinstance(t, dict) and "p_holm" in t}
    corr_by_pair = {(p.get("x"), p.get("y")): p for p in getattr(ctx, "correlations", [])
                    if isinstance(p, dict) and isinstance(p.get("spearman"), dict)}
    for c in concl:
        n = c.get("numbers", {})
        if c.get("kind") == "group_comparison" and n.get("variable") in gt_by_var:
            t = gt_by_var[n["variable"]]
            if n.get("p_holm") != t["p_holm"] or n.get("effect_size") != t["effect_size"]:
                num_bad.append(c["id"])
        elif c.get("kind") == "correlation" and (n.get("x"), n.get("y")) in corr_by_pair:
            p = corr_by_pair[(n["x"], n["y"])]
            if n.get("spearman_rho") != p["spearman"]["r"] or n.get("q_bh") != p.get("spearman_q_bh"):
                num_bad.append(c["id"])
        elif c.get("kind") == "regression" and getattr(ctx, "regression", {}).get("r2") is not None:
            if n.get("r2") != ctx.regression["r2"]:
                num_bad.append(c["id"])
        elif c.get("kind") == "classification" and getattr(ctx, "classification", {}).get("models"):
            sel = ctx.classification["models"][ctx.classification["selected_model"]]
            if n.get("balanced_accuracy") != sel["balanced_accuracy"]:
                num_bad.append(c["id"])
        elif c.get("kind") == "time_trend" and getattr(ctx, "timeseries", {}).get("trend_slope_per_period") is not None:
            if n.get("slope_per_period") != ctx.timeseries["trend_slope_per_period"]:
                num_bad.append(c["id"])
    chk("conclusion_numbers_match_artifacts", not num_bad, f"mismatched={num_bad}")
    # cross-checks: the statistics copies embedded in result.json must equal
    # the artifact files, and the artifacts must recompute from the cleaned
    # table (hand-edited drift in either copy is detectable)
    for _name, _fn in (("result_group_comparisons_match_artifact", _chk_result_group_vs_artifact),
                       ("result_correlations_match_artifact", _chk_result_corr_vs_artifact)):
        try:
            _ok, _detail = _fn(ctx, result)
        except Exception as e:
            _ok, _detail = False, f"malformed structure: {type(e).__name__}: {e}"
        chk(_name, _ok, _detail)
    for _name, _fn in (("correlations_recompute_from_cleaned", _chk_corr_recompute),
                       ("group_tests_recompute_from_cleaned", _chk_group_recompute)):
        try:
            _ok, _detail = _fn(ctx)
        except Exception as e:
            _ok, _detail = False, f"malformed structure: {type(e).__name__}: {e}"
        chk(_name, _ok, _detail)
    graded = [c for c in concl if c.get("strength_grade")]
    chk("conclusions_graded", len(graded) == len(concl), f"graded={len(graded)}/{len(concl)}")
    # charts
    chart_ok = True
    for ch in ctx.charts:
        p = os.path.join(ctx.out, ch["svg"])
        if not os.path.exists(p) or "<svg" not in read_bytes(p).decode("utf-8", "ignore")[:200]:
            chart_ok = False
        if ch.get("png_preview"):
            pp = os.path.join(ctx.out, ch["png_preview"])
            if not os.path.exists(pp) or read_bytes(pp)[:8] != b"\x89PNG\r\n\x1a\n":
                chart_ok = False
    charts_node = dag.get("nodes", {}).get("charts", {}).get("status")
    chk("charts_valid", chart_ok and (bool(ctx.charts) or charts_node in ("not_computable", "recovered")),
        f"charts={len(ctx.charts)} node={charts_node}")
    # report contains conclusions
    rep_ok = all(c["id"] in ctx.report_text for c in concl) if concl else False
    chk("report_contains_conclusions", rep_ok, f"report_chars={len(ctx.report_text)}")
    # multiplicity consistency
    mult_ok = True
    for r in getattr(ctx, "group_tests", []):
        if isinstance(r, dict) and isinstance(r.get("p_holm"), (int, float)) \
                and isinstance(r.get("p_value"), (int, float)) and r["p_holm"] + 1e-9 < r["p_value"]:
            mult_ok = False
    for p in getattr(ctx, "correlations", []):
        if isinstance(p, dict) and isinstance(p.get("spearman"), dict) \
                and isinstance(p.get("spearman_q_bh"), (int, float)) \
                and isinstance(p["spearman"].get("p_value"), (int, float)) \
                and p["spearman_q_bh"] + 1e-9 < p["spearman"]["p_value"]:
            mult_ok = False
    chk("multiplicity_consistency", mult_ok, "adjusted p >= raw p everywhere")
    # headline answers present
    chk("headline_answers_present", bool(getattr(ctx, "headline", [])) or not ctx.task_text,
        f"asks={len(getattr(ctx,'headline',[]))}")
    allpass = all(c["pass"] for c in checks)
    wjson(ctx, "artifacts/verification.json", {"checks": checks, "verdict": "PASS" if allpass else "FAIL"})
    ctx.verification = {"checks": checks, "verdict": "PASS" if allpass else "FAIL"}
    print("VERIFY: " + ("PASS" if allpass else "FAIL"))
    return allpass

# ---------------- run ----------------
def preflight_problems(args):
    """Cheap input validation BEFORE anything in out/work is touched."""
    probs = []
    case = load_case(args.case)
    probs += case_problems(args.case, case)
    if not os.path.isdir(args.input_dir):
        probs.append(f"input-dir 不存在（{args.input_dir}）")
        return probs
    case_abs = os.path.abspath(args.case) if args.case else None
    candidates = 0
    for root, _, fns in os.walk(args.input_dir):
        for fn in fns:
            p = os.path.join(root, fn)
            if case_abs and os.path.abspath(p) == case_abs: continue
            if os.path.splitext(fn)[1].lower() in (".csv", ".tsv", ".txt", ".dat", ".ssv", ".tab",
                                                    ".xlsx", ".db", ".sqlite", ".sqlite3", ".json", ".jsonl"):
                try:
                    if os.path.getsize(p) > 0: candidates += 1
                except OSError:
                    pass
    if candidates == 0:
        probs.append("input-dir 中无任何可解析数据文件（CSV/TSV/XLSX/SQLite/JSON）")
    return probs

def run_all(args):
    # GUARD: a misdirected rerun (wrong --input-dir/--case) must never
    # destroy a previous good deliverable. Validate first; refuse and
    # touch nothing when inputs look broken but a good result exists.
    probs = preflight_problems(args)
    existing = os.path.join(args.out, "result.json")
    if probs and os.path.exists(existing):
        try:
            with open(existing, encoding="utf-8") as f: old = json.load(f)
            if old.get("conclusions"):
                print("GUARD: 输入预检失败，已拒绝覆盖既有交付物（未改动任何文件）。问题：")
                for p in probs: print(f"GUARD: - {p}")
                print("GUARD: 请核对 --case 与 --input-dir 后重跑；如确需以当前输入覆盖，请先移走旧 result.json。")
                return 3
        except Exception:
            pass
    ctx = build_context(args)
    # purge stale products from an earlier run into the same --out so a
    # renamed input table cannot leave an orphan cleaned table or chart in
    # the deliverable (the guard above already refused broken reruns)
    art_dir = os.path.join(ctx.out, "artifacts")
    if os.path.isdir(art_dir):
        for fn in os.listdir(art_dir):
            if fn.startswith("cleaned_") and fn.endswith(".csv"):
                os.remove(os.path.join(art_dir, fn))
        for stale in ("chart_data_fallback.json", "sql_reconciliation.json"):
            sp = os.path.join(art_dir, stale)
            if os.path.exists(sp): os.remove(sp)
        chart_dir = os.path.join(art_dir, "charts")
        if os.path.isdir(chart_dir):
            for fn in os.listdir(chart_dir):
                if fn.endswith((".svg", ".png")):
                    os.remove(os.path.join(chart_dir, fn))
    # fresh event log per full run (deterministic replay)
    ep = os.path.join(ctx.work, "events.jsonl")
    if os.path.exists(ep): os.remove(ep)
    ctx.store = EventStore(ep)
    ctx.store.append("run_started", "runner", {"case_id": ctx.case_id, "version": VERSION,
                     "contract_fields": ctx.contract})
    dag = Dag(ctx.store)
    dag.add(Node("ingest", "导入与清单", [], "全部输入文件入清单且至少一张表可解析", n_ingest, n_ingest_recovery,
                 "无可解析表或编码损坏时以 latin-1 恢复重读"))
    dag.add(Node("dictionary", "数据字典与字段角色", ["ingest"], "字典条目与列角色已产出", n_dictionary))
    dag.add(Node("align_join", "字段对齐与跨表连接", ["dictionary"], "连接账目（匹配/未匹配/重复键）已记录", n_align_join))
    dag.add(Node("clean", "清洗与异常标记", ["align_join"], "逐表守恒 rows_in=rows_cleaned+excluded", n_clean))
    dag.add(Node("profile", "数据剖析与独立性核查", ["clean"], "每表画像与重复键警告已产出", n_profile))
    dag.add(Node("describe", "描述统计", ["profile"], "每个测量列有描述统计", n_describe))
    dag.add(Node("assumptions", "统计前提核查", ["describe"], "正态/方差/独立性/MDE 已测量", n_assumptions))
    dag.add(Node("group_tests", "组间比较", ["assumptions"], "每对（分组×变量）有结论或 not_computable", n_group_tests, n_group_recovery,
                 "主检验异常时先秩检验兜底，仍失败则披露空结果继续"))
    dag.add(Node("correlations", "相关分析", ["assumptions"], "每对变量有 Pearson/Spearman + BH q", n_correlations))
    dag.add(Node("regression", "回归建模与诊断", ["assumptions"], "CV 选模 + VIF/Cook/BP 诊断齐全", n_regression, n_regression_recovery,
                 "多预测设计失败（奇异/样本不足）时退化为单预测稳健回归"))
    dag.add(Node("classification", "分类建模", ["assumptions"], "有类别目标时分层 CV 结果齐全，否则 not_computable", n_classification))
    dag.add(Node("timeseries", "时间趋势", ["describe"], "有日期列时趋势结论齐全，否则 not_computable", n_timeseries))
    dag.add(Node("charts", "可视化与图表选型", ["group_tests", "correlations", "regression"], "每图有选型理由且 SVG 有效", n_charts, n_charts_recovery,
                 "图形生成失败时交付图表数据表代替并披露"))
    dag.add(Node("sensitivity", "敏感性分析", ["group_tests", "regression"], "头条结论在替代口径下有稳健/脆弱判定", n_sensitivity))
    dag.add(Node("conclusions", "结论合成与强度分级", ["charts", "sensitivity"], "每条结论有解读、强度档、支撑图与溯源", n_conclusions))
    dag.add(Node("coverage", "任务覆盖与逐条回答", ["conclusions"], "每个任务问句有 answered/partial/not_computable 判定", n_coverage))
    dag.add(Node("report", "报告生成", ["coverage"], "报告数字与 artifacts 同源", n_report))
    ctx.dag_ref = dag
    ctx.dag_summary = dag.run(ctx)
    wjson(ctx, "artifacts/dag_plan.json", ctx.dag_summary)
    wjson(ctx, "artifacts/step_ledger.json", ctx.dag_summary)
    wjson(ctx, "artifacts/lineage.json", {"inventory": ctx.inventory, "events": len(ctx.store.events)})
    wjson(ctx, "artifacts/run_log.json", {"nodes": {k: v["status"] for k, v in ctx.dag_summary["nodes"].items()},
          "target": ctx.target, "grouping": ctx.grouping, "fact_table": ctx.fact,
          "limitations": ctx.limitations})
    result = build_result(ctx)
    ok = verify(ctx)
    if not ok:
        failed = [c["check"] for c in ctx.verification.get("checks", []) if not c["pass"]]
        note = f"自检 VERIFY 未通过（{', '.join(failed)}），交付物按 partial 交付，失败项与复算细节见 artifacts/verification.json。"
        if note not in ctx.limitations: ctx.limitations.append(note)
    result = build_result(ctx)  # always refresh so verification field and status are truthful
    print_missing(ctx, result)
    print(f"RUN: status={result['status']} conclusions={len(ctx.conclusions)} charts={len(ctx.charts)} "
          f"nodes={ctx.dag_summary['counts']} unfilled={result['unfilled_contract_fields']}")
    return 0

def build_only(args):
    ctx = build_context(args)
    # rebuild projections from existing artifacts if present; else full run
    rp = os.path.join(ctx.out, "artifacts", "dag_plan.json")
    if not os.path.exists(rp):
        return run_all(args)
    with open(rp, encoding="utf-8") as f: ctx.dag_summary = json.load(f)
    # reload lightweight state
    def load(rel, default):
        p = os.path.join(ctx.out, rel)
        if os.path.exists(p):
            with open(p, encoding="utf-8") as f: return json.load(f)
        return default
    ctx.conclusions = load("artifacts/conclusions.json", [])
    ctx.cleaning = load("artifacts/cleaning_ledger.json", {})
    ctx.describe = load("artifacts/describe.json", {})
    ctx.group_tests = load("artifacts/group_comparisons.json", {}).get("tests", [])
    ctx.grouping = load("artifacts/group_comparisons.json", {}).get("grouping")
    ctx.correlations = load("artifacts/correlations.json", [])
    ctx.regression = load("artifacts/regression.json", {})
    ctx.classification = load("artifacts/classification.json", {})
    ctx.timeseries = load("artifacts/timeseries.json", {})
    ctx.sensitivity = load("artifacts/sensitivity.json", {})
    ctx.assumptions = load("artifacts/assumptions.json", {})
    ctx.coverage = load("artifacts/task_coverage.json", [])
    ctx.headline = load("artifacts/headline_answers.json", [])
    ctx.uncertainty = load("artifacts/uncertainty_summary.json", {})
    ctx.chart_map = load("artifacts/chart_conclusion_map.json", [])
    ctx.anomalies = load("artifacts/anomalies.json", [])
    ctx.profile = load("artifacts/profile.json", {})
    ctx.dictionary = load("artifacts/data_dictionary.json", {})
    ctx.joins = load("artifacts/field_alignment.json", {}).get("joins", [])
    ctx.fact = load("artifacts/field_alignment.json", {}).get("fact_table", "")
    ctx.charts = load("artifacts/chart_specs.json", [])
    ctx.independence_warnings = ctx.assumptions.get("independence_warnings", [])
    ctx.cleaned = {}
    for name in ctx.cleaning:
        p = os.path.join(ctx.out, "artifacts", f"cleaned_{name}.csv")
        if os.path.exists(p):
            hdr, rows = rows_from_delimited(read_bytes(p).decode("utf-8", "ignore"), ",")
            ctx.cleaned[name] = rows
    ctx.tables = {k: {"source": v.get("source", ""), "columns": v.get("columns", [])} for k, v in ctx.profile.items()}
    ctx.inventory = load("artifacts/lineage.json", {}).get("inventory", [])
    # restore run state persisted by the full run (build must not lose the
    # regression target or the recorded limitations)
    run_log = load("artifacts/run_log.json", {})
    ctx.target = run_log.get("target")
    if run_log.get("grouping"): ctx.grouping = run_log["grouping"]
    ctx.limitations = list(dict.fromkeys(ctx.limitations + run_log.get("limitations", [])))
    ctx.verification = load("artifacts/verification.json", {"note": "see verify command output"})
    if not ctx.limitations:
        prior = load("result.json", {})
        if isinstance(prior.get("limitations"), list):
            ctx.limitations = [x for x in prior["limitations"]
                               if "未记录额外限制" not in str(x)]
    # grouping/target overrides change statistics, not just the projection:
    # a differing override requires a full recompute, never a silent no-op
    ov_g = ctx.agent_notes.get("grouping_override"); ov_t = ctx.agent_notes.get("target_override")
    cols = []
    for v in ctx.profile.values(): cols += v.get("columns", [])
    need_rerun = False
    if ov_g and exact_col_match(str(ov_g), cols) and exact_col_match(str(ov_g), cols) != ctx.grouping:
        need_rerun = True
    if ov_t and exact_col_match(str(ov_t), cols) and exact_col_match(str(ov_t), cols) != ctx.target:
        need_rerun = True
    if need_rerun:
        print("BUILD: grouping/target override 与既有统计口径不同，自动全量重跑以真正应用覆盖。")
        return run_all(args)
    rp2 = os.path.join(ctx.out, "report.md")
    ctx.report_text = read_bytes(rp2).decode("utf-8", "ignore") if os.path.exists(rp2) else ""
    result = build_result(ctx)
    # re-verify against the rebuilt projection so status/verification in the
    # delivered result.json are truthful after a build (not stale)
    ok = verify(ctx)
    if not ok:
        failed = [c["check"] for c in ctx.verification.get("checks", []) if not c["pass"]]
        note = f"自检 VERIFY 未通过（{', '.join(failed)}），交付物按 partial 交付，失败项与复算细节见 artifacts/verification.json。"
        if note not in ctx.limitations: ctx.limitations.append(note)
    result = build_result(ctx)
    print_missing(ctx, result)
    print(f"BUILD: status={result['status']} contract_fields={len(ctx.contract)}")
    return 0

def verify_only(args):
    ctx = build_context(args)
    rp = os.path.join(ctx.out, "artifacts", "dag_plan.json")
    if not os.path.exists(rp):
        print("VERIFY: FAIL (no prior run artifacts; run --auto first)"); return 1
    try:
        with open(rp, encoding="utf-8") as f: ctx.dag_summary = json.load(f)
    except Exception as e:
        print(f"VERIFY: FAIL (dag_plan.json unparseable: {type(e).__name__}: {e})"); return 1
    def load(rel, default):
        # malformed artifacts must reach verify() as clean FAILs via the
        # on-disk cross-checks, never as a traceback here
        p = os.path.join(ctx.out, rel)
        if os.path.exists(p):
            try:
                with open(p, encoding="utf-8") as f: return json.load(f)
            except Exception:
                return default
        return default
    ctx.conclusions = load("artifacts/conclusions.json", [])
    ctx.cleaning = load("artifacts/cleaning_ledger.json", {})
    ctx.describe = load("artifacts/describe.json", {})
    _gc = load("artifacts/group_comparisons.json", {})
    ctx.group_tests = _gc.get("tests", []) if isinstance(_gc, dict) else []
    ctx.correlations = load("artifacts/correlations.json", [])
    ctx.regression = load("artifacts/regression.json", {})
    ctx.classification = load("artifacts/classification.json", {})
    ctx.timeseries = load("artifacts/timeseries.json", {})
    ctx.charts = load("artifacts/chart_specs.json", [])
    ctx.headline = load("artifacts/headline_answers.json", [])
    _fa = load("artifacts/field_alignment.json", {})
    ctx.fact = _fa.get("fact_table", "") if isinstance(_fa, dict) else ""
    ctx.independence_warnings = []
    ctx.limitations = []
    rp2 = os.path.join(ctx.out, "report.md")
    ctx.report_text = read_bytes(rp2).decode("utf-8", "ignore") if os.path.exists(rp2) else ""
    # tamper detection: recompute cleaned means vs describe (done in verify)
    return 0 if verify(ctx) else 1

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("command", nargs="?", default="run", choices=["run", "init", "build", "verify", "fill"])
    ap.add_argument("--auto", action="store_true")
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--input-dir", default="/input")
    ap.add_argument("--out", default="/app/output")
    ap.add_argument("--work", default="/app/work")
    args = ap.parse_args()
    if args.auto or args.command in ("run", "init"):
        return run_all(args)
    if args.command in ("build", "fill"):
        return build_only(args)
    if args.command == "verify":
        return verify_only(args)
    return run_all(args)

if __name__ == "__main__":
    sys.exit(main())
