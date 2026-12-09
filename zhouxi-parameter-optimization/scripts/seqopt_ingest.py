#!/usr/bin/env python3
"""Ingestion for the sequential parameter-optimization skill (stdlib only).

Scans the case input directory, mines parameters/domains/constraints/runs/
candidates from tables and prose, and returns one state dict. Every mined
item carries a source anchor and a confidence label. Guards built in for
the traps that break naive miners:

* negation bounds (不得超过 / 禁止使用 X) are hard limits, not decoration;
* substring traps: exact header match wins, a header that is a substring
  of two declared parameters is ambiguous and never silently mapped,
  condition columns (环境温度/批次/年份) are provenance, not parameters;
* year/batch columns are provenance even though they are numeric;
* encoding damage (GBK bytes, mojibake) is detected and labeled, rows
  with damaged key fields are dispositioned later, never dropped here.
"""

import csv
import io
import json
import os
import re

TEXT_EXT = {".json", ".md", ".txt", ".csv", ".tsv", ".yaml", ".yml"}
NUM_RE = r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?"

PROVENANCE_ALIASES = ["批次", "batch", "年份", "年度", "year", "日期", "date",
                      "操作者", "operator", "来源", "source", "实验室", "lab",
                      "仪器编号", "设备编号", "记录人"]
ID_ALIASES = ["实验编号", "run_id", "runid", "编号", "id", "no", "序号"]
CONDITION_ALIASES = ["环境温度", "室温", "ambient", "湿度", "humidity",
                     "环境湿度", "气压环境", "备注", "note", "comment"]
COST_ALIASES = ["成本", "cost", "费用", "价格", "price"]
RESPONSE_ALIASES = ["光电转换效率", "转换效率", "产率", "收率", "效率", "yield",
                    "pce", "response", "响应值", "响应", "性能", "score",
                    "指标值", "output", "result", "结果值", "目标值", "y"]
LETTER_CONCEPTS = {"T": ["温度", "temperature"], "t": ["时间", "time"],
                   "c": ["浓度", "concentration"], "s": ["转速", "speed"],
                   "p": ["压力", "气压", "pressure", "功率", "power"]}

_pending_exclusions = []


def fnum(v):
    try:
        if isinstance(v, str):
            v = v.strip().replace(",", "").replace("，", "")
        return float(v)
    except (TypeError, ValueError):
        return None


def read_text(path):
    """Return (text, encoding, damaged)."""
    raw = open(path, "rb").read()
    for enc in ("utf-8-sig", "gb18030"):
        try:
            t = raw.decode(enc)
            damaged = t.count("�") > 0 or _mojibake(t)
            return t, enc, damaged
        except UnicodeDecodeError:
            continue
    t = raw.decode("utf-8", errors="replace")
    return t, "utf-8-replace", True


def _mojibake(t):
    hits = len(re.findall(r"[ÃÂ][\x80-\xbf]", t)) + len(re.findall(r"锟斤拷|ï¼|æ|çš„", t))
    return hits >= 3


def norm_header(h):
    h = str(h).strip()
    h = re.sub(r"[（(][^）)]*[）)]", "", h)
    h = re.sub(r"\[[^\]]*\]", "", h)
    return h.strip().lower().replace(" ", "").replace("_", "")


def _alias_hit(norm, aliases):
    return any(norm == norm_header(a) for a in aliases)


def _alias_sub(norm, aliases):
    return any(norm_header(a) and norm_header(a) in norm for a in aliases)


def _clean_name(raw):
    n = raw.strip(" \t-•·*、:：，,;；。()（）[]【】\"'“”")
    n = re.sub(r"^(参数|变量|其中|设置|设定|取|将|为|是|的|和|与|及|或|、)", "", n)
    n = re.sub(r"(范围|取值|设定值|水平)$", "", n)
    return n.strip()


def _new_param(name):
    return {"name": name, "kind": "numeric", "unit": "", "min": None, "max": None,
            "step": None, "levels": None, "excluded_levels": [],
            "basis": "prose", "confidence": "high", "anchors": [],
            "range_stated": None, "hard_bounds": []}


def _get_param(params, name):
    name = _clean_name(name)
    if not name or len(name) > 16:
        return None
    if name not in params:
        params[name] = _new_param(name)
    return params[name]


def mine_prose(text, anchor_file, state):
    params = state["_params"]
    for ln, line in enumerate(text.splitlines(), 1):
        anchor = "%s:line%d" % (anchor_file, ln)
        s = line.strip()
        if not s:
            continue
        _mine_ranges(s, anchor, params)
        _mine_bounds(s, anchor, params)
        _mine_levels(s, anchor, params)
        _mine_linear(s, anchor, state)
        _mine_budget(s, anchor, state)
        _mine_baseline(s, anchor, state)
        _mine_direction(s, anchor, state)
        _mine_candidates_prose(s, anchor, state)


def _mine_ranges(s, anchor, params):
    pats = [
        r"([A-Za-z\u4e00-\u9fff][A-Za-z\u4e00-\u9fff0-9]{0,11}?)\s*(?:∈|范围|取值范围)?\s*[\[【]\s*(%s)\s*[,，]\s*(%s)\s*[\]】]" % (NUM_RE, NUM_RE),
        r"([A-Za-z\u4e00-\u9fff][A-Za-z\u4e00-\u9fff0-9]{0,11}?)\s*(?:范围|取值范围|:|：)?\s*(%s)\s*(?:–|—|-|~|～|至|到)\s*(%s)\s*([A-Za-z°/%%\u4e00-\u9fff]{0,8})" % (NUM_RE, NUM_RE),
    ]
    for pat in pats:
        for m in re.finditer(pat, s):
            name, a, b = m.group(1), fnum(m.group(2)), fnum(m.group(3))
            if a is None or b is None or a >= b:
                continue
            p = _get_param(params, name)
            if p is None:
                continue
            if p["range_stated"] is None:
                p["range_stated"] = [a, b]
                # prose range wins over any table-derived placeholder domain
                p["min"] = a if p["min"] is None else max(p["min"], a) if p["basis"] == "prose" else a
                p["max"] = b if p["max"] is None else min(p["max"], b) if p["basis"] == "prose" else b
                p["basis"] = "prose"
                p["confidence"] = "high"
                p["anchors"].append(anchor)
                if m.lastindex and m.lastindex >= 4 and m.group(4):
                    p["unit"] = m.group(4).strip()
    m = re.search(r"(?:步进|步长|step)\s*(?:为|:|：)?\s*(%s)" % NUM_RE, s)
    if m and fnum(m.group(1)):
        before = s[:m.start()]
        cands = [pn for pn in params if pn in before]
        if cands:
            p = params[max(cands, key=len)]
            p["step"] = fnum(m.group(1))
            p["anchors"].append(anchor)


MAX_NEG = ["不得超过", "禁止超过", "不允许超过", "不超过", "上限为", "上限", "最高不超过", "≤", "<=", "最大为"]
MIN_NEG = ["不得低于", "禁止低于", "不允许低于", "不低于", "下限为", "下限", "最低不低于", "≥", ">=", "最小为"]


def _mine_bounds(s, anchor, params):
    for kw in MAX_NEG:
        for m in re.finditer(r"([A-Za-z\u4e00-\u9fff][A-Za-z\u4e00-\u9fff0-9]{0,11}?)\s*" + re.escape(kw) + r"\s*(%s)" % NUM_RE, s):
            _apply_bound(params, m.group(1), "max", fnum(m.group(2)), anchor, s)
    for kw in MIN_NEG:
        for m in re.finditer(r"([A-Za-z\u4e00-\u9fff][A-Za-z\u4e00-\u9fff0-9]{0,11}?)\s*" + re.escape(kw) + r"\s*(%s)" % NUM_RE, s):
            _apply_bound(params, m.group(1), "min", fnum(m.group(2)), anchor, s)


def _apply_bound(params, name, which, val, anchor, line):
    if val is None:
        return
    p = _get_param(params, name)
    if p is None:
        return
    safety = any(k in line for k in ["安全", "不得", "禁止", "热", "耐温", "阈值"])
    p["hard_bounds"].append({"which": which, "value": val, "safety": safety, "anchor": anchor})
    if which == "max":
        p["max"] = val if p["max"] is None else min(p["max"], val)
    else:
        p["min"] = val if p["min"] is None else max(p["min"], val)
    p["anchors"].append(anchor)


def _mine_levels(s, anchor, params):
    m = re.search(r"([A-Za-z\u4e00-\u9fff][A-Za-z\u4e00-\u9fff0-9]{0,11}?)\s*(?:可选|水平|类别|∈)?\s*[:：]?\s*[\{｛]([^}｝]+)[\}｝]", s)
    if m:
        p = _get_param(params, m.group(1))
        if p is not None:
            levels = [x.strip() for x in re.split(r"[,，、/]", m.group(2)) if x.strip()]
            if 2 <= len(levels) <= 12:
                p["kind"] = "categorical"
                p["levels"] = levels
                p["anchors"].append(anchor)
    m = re.search(r"([A-Za-z\u4e00-\u9fff][A-Za-z\u4e00-\u9fff0-9]{0,11}?)\s*(?:可选值|可选|水平为|取值为)\s*[:：]?\s*([A-Za-z\u4e00-\u9fff0-9、,，/ ]{3,60})", s)
    if m:
        p = _get_param(params, m.group(1))
        if p is not None:
            levels = [x.strip() for x in re.split(r"[,，、/。;；]", m.group(2)) if x.strip()]
            levels = [re.split(r"[。;；]", lv)[0].strip() for lv in levels]
            levels = [lv for lv in levels if 0 < len(lv) <= 12]
            if 2 <= len(levels) <= 12:
                # prose-declared levels override/merge table-derived ones
                merged = list(levels)
                for lv in (p["levels"] or []):
                    if lv not in merged:
                        merged.append(lv)
                p["kind"] = "categorical"
                p["levels"] = merged
                p["basis"] = "prose"
                p["confidence"] = "high"
                p["anchors"].append(anchor)
    for m in re.finditer(r"(?:禁止使用|不得使用|禁止采用|不得采用|禁用)\s*([A-Za-z\u4e00-\u9fff0-9]{1,12})", s):
        _pending_exclusions.append((m.group(1), anchor))
    for m in re.finditer(r"([A-Za-z\u4e00-\u9fff0-9]{1,12})\s*(?:已禁用|被禁用|不得使用)", s):
        _pending_exclusions.append((m.group(1), anchor))


def _resolve_exclusions(params):
    for lvl, anchor in _pending_exclusions:
        for p in params.values():
            if p["levels"]:
                for cand in p["levels"]:
                    if cand == lvl or cand in lvl or lvl in cand:
                        if cand not in p["excluded_levels"]:
                            p["excluded_levels"].append(cand)
                            p["anchors"].append(anchor)


def _resolve_term_name(name, state):
    params = state["_params"]
    if name in params:
        return name
    if len(name) == 1 and name in LETTER_CONCEPTS:
        cands = [pn for pn in params if any(k in pn for k in LETTER_CONCEPTS[name])]
        return cands[0] if len(cands) == 1 else None
    cands = [pn for pn in params if name in pn or pn in name]
    return cands[0] if len(cands) == 1 else None


def _mine_linear(s, anchor, state):
    if not re.search(r"≤|>=|≥|<=|不得超过|不超过|不低于|不得低于", s):
        return
    if s.count("+") + s.count("＋") < 1:
        return
    m = re.search(r"(.+?)(≤|<=|不得超过|不超过|≥|>=|不低于|不得低于)\s*(%s)" % NUM_RE, s)
    if not m:
        return
    lhs, op, rhs = m.group(1), m.group(2), fnum(m.group(3))
    if rhs is None:
        return
    terms = {}
    for part in re.split(r"[+＋]", lhs):
        part = part.strip(" ：:，,;；")
        tm = re.search(r"^(%s)?\s*[·*×x]?\s*([A-Za-z\u4e00-\u9fff][A-Za-z\u4e00-\u9fff0-9]{0,11})$" % NUM_RE, part)
        if tm:
            coef = fnum(tm.group(1)) if tm.group(1) else 1.0
            name = tm.group(2)
        else:
            tm = re.search(r"([A-Za-z\u4e00-\u9fff][A-Za-z\u4e00-\u9fff0-9]{0,11})\s*[·*×x]?\s*(%s)?$" % NUM_RE, part)
            if not tm:
                continue
            coef = fnum(tm.group(2)) if tm.group(2) else 1.0
            name = tm.group(1)
        name = _resolve_term_name(name, state)
        if name:
            terms[name] = terms.get(name, 0.0) + (coef if coef is not None else 1.0)
    if len(terms) >= 2:
        safety = any(k in s for k in ["安全", "不得", "禁止", "热", "耐温", "阈值"])
        state["constraints"].append({
            "terms": terms, "op": "<=" if op in ("≤", "<=", "不得超过", "不超过") else ">=",
            "rhs": rhs, "safety": safety, "text": s[:160], "anchor": anchor})


def _mine_budget(s, anchor, state):
    b = state["budget"]
    m = re.search(r"(?:总预算|预算上限|预算)\s*(?:为|:|：)?\s*(%s)\s*(元|CNY|人民币)?" % NUM_RE, s)
    if m and b["total"] is None:
        b["total"] = fnum(m.group(1))
        b["anchor"] = anchor
    m = re.search(r"每(?:次|个|run|组)?\s*(?:实验)?\s*成本\s*(?:约|为|:|：)?\s*(%s)" % NUM_RE, s)
    if m and b["per_run"] is None:
        b["per_run"] = fnum(m.group(1))
    m = re.search(r"成本\s*(?:模型)?\s*[:：=]\s*(.+)$", s)
    if m and ("+" in m.group(1) or "*" in m.group(1) or "×" in m.group(1) or re.search(r"\d\s*[A-Za-z\u4e00-\u9fff]", m.group(1))):
        expr = re.sub(r"^\s*成本\s*[:：=]?\s*", "", m.group(1))
        base_m = re.search(r"^\s*(%s)" % NUM_RE, expr)
        coeffs = {}
        for tm in re.finditer(r"(%s)\s*[·*×]?\s*([A-Za-z\u4e00-\u9fff][A-Za-z\u4e00-\u9fff0-9]{0,11})" % NUM_RE, expr):
            nm = _resolve_term_name(tm.group(2), state)
            if nm:
                coeffs[nm] = fnum(tm.group(1))
        if coeffs:
            b["cost_model"] = {"base": fnum(base_m.group(1)) if base_m else 0.0, "coeffs": coeffs}


def _mine_baseline(s, anchor, state):
    if not any(k in s for k in ["当前参数", "当前设置", "基线", "现状", "baseline", "初始参数"]):
        return
    body = re.sub(r"^.*?(当前参数|当前设置|基线|现状|baseline|初始参数)\s*[:：]?", "", s)
    for m in re.finditer(r"([A-Za-z\u4e00-\u9fff][A-Za-z\u4e00-\u9fff0-9]{1,11}?)\s*[=＝]\s*([^\s,，;；、]+)", body):
        name = _resolve_term_name(_clean_name(m.group(1)), state)
        if not name:
            continue
        raw = m.group(2).rstrip("。.;；")
        val = fnum(raw)
        state["baseline"][name] = val if val is not None else raw
        state["baseline_anchor"] = anchor


def _mine_direction(s, anchor, state):
    r = state["response"]
    if re.search(r"最大化|越大越好|最高|提升.*效率|提高.*产率|maximi[sz]e", s):
        r["direction"] = "maximize"
        r["direction_basis"] = "prose:" + anchor
    elif re.search(r"最小化|越小越好|越低越好|minimi[sz]e", s):
        r["direction"] = "minimize"
        r["direction_basis"] = "prose:" + anchor
    m = re.search(r"(?:用|采用|通过)\s*([A-Za-z\u4e00-\u9fff0-9 ./\-]{2,24}?)\s*(?:测定|测量|检测|表征)", s)
    if m and r["method"] is None:
        r["method"] = m.group(1).strip()
    m = re.search(r"(?:可接受波动|允许偏差|可接受偏差|波动容忍)\s*(?:为|:|：|±)?\s*(%s)" % NUM_RE, s)
    if m and r["acceptable_fluctuation"] is None:
        r["acceptable_fluctuation"] = fnum(m.group(1))
    m = re.search(r"(?:目标|响应指标|响应|指标)\s*(?:为|:|：|是)\s*([A-Za-z\u4e00-\u9fff0-9]{1,14})", s)
    if m and r["name"] is None:
        r["name"] = m.group(1)


def _mine_candidates_prose(s, anchor, state):
    if not re.search(r"候选方案|方案\s*[A-Za-z0-9]|candidate|plan[_ ]?[A-Za-z0-9]|版本\s*[vV]?\d", s):
        return
    settings = {}
    for m in re.finditer(r"([A-Za-z\u4e00-\u9fff][A-Za-z\u4e00-\u9fff0-9]{0,11}?)\s*[=＝]\s*([^\s,，;；、]+)", s):
        name = _resolve_term_name(_clean_name(m.group(1)), state)
        if name:
            v = fnum(m.group(2))
            settings[name] = v if v is not None else m.group(2)
    if len(settings) >= 2:
        cid_m = re.search(r"(方案\s*[A-Za-z0-9]+|plan[_ ]?[A-Za-z0-9]+|[vV]\d+|候选\s*[A-Za-z0-9]+)", s)
        cid = cid_m.group(1).replace(" ", "") if cid_m else "cand-%d" % (len(state["candidates"]) + 1)
        state["candidates"].append({"candidate_id": cid, "settings": settings, "source": anchor})


def _split_csv(text):
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        return []
    delim, best = ",", -1
    for d in [",", "\t", ";", "，"]:
        c = lines[0].count(d)
        if c > best:
            best, delim = c, d
    rows = list(csv.reader(io.StringIO(text), delimiter=delim))
    return [r for r in rows if any(c.strip() for c in r)]


def _md_tables(text):
    tables, cur = [], []
    for ln in text.splitlines():
        if ln.strip().startswith("|"):
            cells = [c.strip() for c in ln.strip().strip("|").split("|")]
            if all(re.fullmatch(r":?-{2,}:?", c or "-") for c in cells):
                continue
            cur.append(cells)
        else:
            if len(cur) >= 2:
                tables.append(cur)
            cur = []
    if len(cur) >= 2:
        tables.append(cur)
    return tables


def _classify_columns(headers, rows, state):
    params = state["_params"]
    roles = []
    numeric_frac = []
    for j, h in enumerate(headers):
        vals = [r[j] for r in rows if j < len(r)]
        nf = (sum(1 for v in vals if fnum(v) is not None) / len(vals)) if vals else 0
        numeric_frac.append(nf)
    resp_idx, resp_score = None, -1
    for j, h in enumerate(headers):
        nh = norm_header(h)
        if _alias_hit(nh, PROVENANCE_ALIASES) or _alias_sub(nh, ["批次", "年份", "年度"]):
            roles.append("provenance")
            continue
        if _alias_hit(nh, ID_ALIASES):
            roles.append("id")
            continue
        if _alias_sub(nh, CONDITION_ALIASES):
            roles.append("condition")
            continue
        if _alias_sub(nh, COST_ALIASES) and numeric_frac[j] > 0.5:
            roles.append("cost")
            continue
        exact = [pn for pn in params if norm_header(pn) == nh]
        if exact:
            roles.append(("param", exact[0], "exact"))
            continue
        roles.append(None)
    for j, h in enumerate(headers):
        if roles[j] is not None:
            continue
        nh = norm_header(h)
        score = 0
        for a in RESPONSE_ALIASES:
            na = norm_header(a)
            if nh == na:
                score = max(score, 100)
            elif na and na in nh:
                score = max(score, 60)
            elif nh and nh in na and len(nh) >= 2:
                score = max(score, 30)
        if numeric_frac[j] > 0.3:
            score += 10
        if score > resp_score and numeric_frac[j] > 0.3:
            resp_score, resp_idx = score, j
    for j, h in enumerate(headers):
        if roles[j] is not None:
            continue
        nh = norm_header(h)
        if j == resp_idx and resp_score >= 30:
            roles[j] = "response"
            continue
        subs = [pn for pn in params if nh and (nh in norm_header(pn) or norm_header(pn) in nh)]
        if len(subs) == 1 and numeric_frac[j] > 0.3:
            roles[j] = ("param", subs[0], "substring")
            continue
        if len(subs) >= 2:
            roles[j] = "condition"
            state["mining"]["notes"].append(
                "column '%s' is a substring of %d declared parameters %s; kept as condition, needs agent fix" % (h, len(subs), subs))
            continue
        vals = [r[j] for r in rows if j < len(r) and str(r[j]).strip()]
        if numeric_frac[j] > 0.5:
            yrs = [fnum(v) for v in vals if fnum(v) is not None]
            if yrs and all(1990 <= y <= 2035 and y == int(y) for y in yrs) and len(set(yrs)) <= 8:
                roles[j] = "provenance"
                state["mining"]["notes"].append("column '%s' holds year-like values; treated as provenance" % h)
                continue
            roles[j] = ("param", _clean_name(h) or ("param%d" % j), "table_column")
        else:
            distinct = sorted(set(str(v).strip() for v in vals))
            if 2 <= len(distinct) <= 12 and len(vals) >= 3:
                roles[j] = ("param", _clean_name(h) or ("param%d" % j), "table_column_cat")
            else:
                roles[j] = "condition"
    return roles


def _ingest_table(headers, rows, anchor_file, state, first_row_no=2):
    if not headers or not rows:
        return
    roles = _classify_columns(headers, rows, state)
    params = state["_params"]
    resp_name = None
    for j, role in enumerate(roles):
        if role == "response":
            resp_name = _clean_name(headers[j])
    if resp_name and state["response"]["name"] is None:
        state["response"]["name"] = resp_name
    for j, role in enumerate(roles):
        if isinstance(role, tuple):
            _, pname, how = role
            if pname not in params:
                p = _new_param(pname)
                p["basis"] = "table_column"
                p["confidence"] = "medium" if how == "substring" else "low"
                params[pname] = p
            if how == "table_column_cat":
                vals = sorted(set(str(r[j]).strip() for r in rows if j < len(r) and str(r[j]).strip()))
                if params[pname]["levels"] is None:
                    params[pname]["kind"] = "categorical"
                    params[pname]["levels"] = vals
            params[pname]["anchors"].append(anchor_file)
    has_response_col = any(r == "response" for r in roles)
    for i, r in enumerate(rows):
        settings, conditions, rid, resp, cost = {}, {}, None, None, None
        damaged = any("�" in str(c) for c in r)
        for j, role in enumerate(roles):
            if j >= len(r):
                continue
            cell = str(r[j]).strip()
            if role == "id":
                rid = cell or rid
            elif role == "response":
                resp = fnum(cell)
                if resp is None and cell:
                    conditions["_response_raw"] = cell
            elif role == "cost":
                cost = fnum(cell)
            elif role in ("provenance", "condition"):
                if cell:
                    conditions[_clean_name(headers[j]) or ("col%d" % j)] = cell
            elif isinstance(role, tuple):
                pname = role[1]
                p = params[pname]
                if p["kind"] == "categorical":
                    settings[pname] = cell
                else:
                    v = fnum(cell)
                    settings[pname] = v if v is not None else (cell if cell else None)
        src = "%s:row%d" % (anchor_file, first_row_no + i)
        if not has_response_col and settings:
            cid = rid or ("cand-%s" % (len(state["candidates"]) + 1))
            state["candidates"].append({"candidate_id": cid, "settings": settings, "source": src})
        elif settings or resp is not None:
            state["runs"].append({"run_id": rid, "settings": settings, "response": resp,
                                  "conditions": conditions, "cost": cost, "source": src,
                                  "encoding_damaged": damaged})


def _contract_list(v):
    if isinstance(v, list):
        out = []
        for x in v:
            if isinstance(x, str):
                out.append(x)
            elif isinstance(x, dict):
                out.append(str(x.get("name") or x.get("field") or x.get("key") or ""))
        return [x for x in out if x]
    if isinstance(v, dict):
        return list(v.keys())
    return []


def _json_run_list(lst, anchor_file, state):
    keys = []
    for x in lst:
        for k in x.keys():
            if k not in keys:
                keys.append(k)
    if not keys:
        return
    keys = [k for k in keys if not any(isinstance(x.get(k), (dict, list)) for x in lst)]
    if not keys:
        return
    headers = [str(k) for k in keys]
    rows = [[("" if x.get(k) is None else str(x.get(k))) for k in keys] for x in lst]
    _ingest_table(headers, rows, anchor_file, state)


def _mine_json(obj, anchor_file, state, path=""):
    if isinstance(obj, dict):
        for k, v in obj.items():
            lk = str(k).lower()
            if lk in ("case_id", "caseid") and state["case_id"] is None and isinstance(v, str):
                state["case_id"] = v
            elif lk in ("output_contract", "contract", "output_fields", "required_fields"):
                state["contract_fields"] = _contract_list(v)
            elif lk in ("candidates", "candidate_plans", "plans", "候选方案", "方案") and isinstance(v, list):
                for i, c in enumerate(v):
                    if isinstance(c, dict):
                        settings = c.get("settings") or c.get("parameters") or c.get("params") or \
                            {kk: vv for kk, vv in c.items() if kk not in ("id", "candidate_id", "name", "version")}
                        cid = c.get("candidate_id") or c.get("id") or c.get("name") or ("cand-%d" % (i + 1))
                        state["candidates"].append({"candidate_id": str(cid), "settings": dict(settings),
                                                    "source": "%s:%s" % (anchor_file, k)})
            elif lk in ("runs", "experiments", "prior_runs", "history", "历史实验") and isinstance(v, list):
                _json_run_list(v, anchor_file, state)
            elif isinstance(v, str) and len(v) > 40:
                mine_prose(v, anchor_file, state)
            else:
                _mine_json(v, anchor_file, state, path + "/" + str(k))
    elif isinstance(obj, list):
        if obj and all(isinstance(x, dict) for x in obj):
            if all(isinstance(x.get("settings") or x.get("parameters") or x.get("params"), dict) for x in obj):
                for i, c in enumerate(obj):
                    settings = c.get("settings") or c.get("parameters") or c.get("params")
                    cid = c.get("candidate_id") or c.get("id") or c.get("name") or ("cand-%d" % (i + 1))
                    state["candidates"].append({"candidate_id": str(cid), "settings": dict(settings),
                                                "source": anchor_file})
            else:
                _json_run_list(obj, anchor_file, state)


def ingest(input_dir):
    _pending_exclusions.clear()
    state = {
        "case_id": None, "contract_fields": [],
        "_params": {}, "constraints": [], "runs": [], "candidates": [],
        "response": {"name": None, "unit": "", "direction": "maximize",
                     "direction_basis": "defaulted", "method": None,
                     "acceptable_fluctuation": None},
        "budget": {"total": None, "per_run": None, "cost_model": None, "anchor": None},
        "baseline": {}, "baseline_anchor": None,
        "mining": {"files_read": [], "files_not_mined": [], "notes": [], "encoding": {}},
    }
    files = []
    for root, dirs, names in os.walk(input_dir):
        dirs.sort()
        for n in sorted(names):
            files.append(os.path.join(root, n))
    prose_files, table_files, json_files = [], [], []
    for fp in files:
        ext = os.path.splitext(fp)[1].lower()
        rel = os.path.relpath(fp, input_dir)
        if ext not in TEXT_EXT:
            state["mining"]["files_not_mined"].append(
                {"file": rel, "reason": "binary/non-text; extract tables into agent_fixes or runs via review"})
            continue
        if ext == ".json":
            json_files.append((fp, rel))
        elif ext in (".csv", ".tsv"):
            table_files.append((fp, rel))
        else:
            prose_files.append((fp, rel))
    for fp, rel in json_files:
        text, enc, damaged = read_text(fp)
        state["mining"]["files_read"].append(rel)
        state["mining"]["encoding"][rel] = {"encoding": enc, "damaged": damaged}
        try:
            obj = json.loads(text)
        except Exception as e:
            state["mining"]["notes"].append("%s: JSON parse failed (%s); mined as prose" % (rel, e))
            mine_prose(text, rel, state)
            continue
        _mine_json(obj, rel, state)
    for fp, rel in prose_files:
        text, enc, damaged = read_text(fp)
        state["mining"]["files_read"].append(rel)
        state["mining"]["encoding"][rel] = {"encoding": enc, "damaged": damaged}
        mine_prose(text, rel, state)
        for tbl in _md_tables(text):
            _ingest_table(tbl[0], tbl[1:], rel, state)
    for fp, rel in table_files:
        text, enc, damaged = read_text(fp)
        state["mining"]["files_read"].append(rel)
        state["mining"]["encoding"][rel] = {"encoding": enc, "damaged": damaged}
        rows = _split_csv(text)
        if rows:
            _ingest_table(rows[0], rows[1:], rel, state)
    _resolve_exclusions(state["_params"])
    _finalize(state)
    return state


def _finalize(state):
    params = state["_params"]
    in_runs = set()
    for r in state["runs"]:
        in_runs.update(r["settings"].keys())
    for c in state["candidates"]:
        in_runs.update(c["settings"].keys())
    drop = [n for n, p in params.items()
            if p["min"] is None and p["max"] is None and not p["levels"] and n not in in_runs]
    for n in drop:
        del params[n]
    for name, p in params.items():
        if p["kind"] == "categorical":
            if not p["levels"]:
                vals = sorted(set(str(r["settings"][name]) for r in state["runs"]
                                  if r["settings"].get(name) not in (None, "")))
                p["levels"] = vals
            continue
        if p["min"] is None or p["max"] is None:
            vals = [fnum(r["settings"].get(name)) for r in state["runs"]]
            vals = [v for v in vals if v is not None]
            if vals:
                lo, hi = min(vals), max(vals)
                pad = 0.1 * (hi - lo) if hi > lo else max(1.0, abs(lo) * 0.1)
                if p["min"] is None:
                    p["min"] = lo - pad
                if p["max"] is None:
                    p["max"] = hi + pad
                if p["basis"] == "prose" and p["range_stated"] is None:
                    p["basis"] = "derived_from_runs"
                p["confidence"] = "low"
                p["anchors"].append("derived_from_runs")
            else:
                p["confidence"] = "low"
        if p["min"] is not None and p["max"] is not None and p["min"] > p["max"]:
            p["min"], p["max"] = p["max"], p["min"]
            state["mining"]["notes"].append("parameter %s: min>max after bounds merge; swapped" % name)
    seen = set()
    cands = []
    for c in state["candidates"]:
        key = (c["candidate_id"], json.dumps(c["settings"], sort_keys=True, ensure_ascii=False, default=str))
        if key in seen:
            continue
        seen.add(key)
        cands.append(c)
    state["candidates"] = cands
    for i, r in enumerate(state["runs"], 1):
        if not r["run_id"]:
            r["run_id"] = "R%02d" % i
    kept = []
    for c in state["constraints"]:
        terms = {k: v for k, v in c["terms"].items() if k in params}
        if len(terms) >= 2:
            c["terms"] = terms
            kept.append(c)
        else:
            state["mining"]["notes"].append("constraint dropped (terms unresolved): %s" % c["text"][:80])
    state["constraints"] = kept
    if state["response"]["name"] is None:
        state["response"]["name"] = "response"
    state["params"] = list(params.values())
    del state["_params"]


def public_state(state):
    return {k: v for k, v in state.items() if not k.startswith("_")}
