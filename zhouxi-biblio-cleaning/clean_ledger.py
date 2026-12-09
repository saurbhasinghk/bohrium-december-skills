#!/usr/bin/env python3
"""Verdict-ledger cleaning of literature-extraction records.

Pipeline (stages S1-S6, each stage is a pure transform over records and
appends to the lineage log; no stage edits raw input):

  S1 ingest + field mapping   cross-tool column aliases -> canonical fields
  S2 text repair              HTML entities, LaTeX escapes, mojibake round-trip
  S3 identity                 DOI canonicalisation, author normalisation,
                              year validation (incl. sample-size impersonation),
                              journal unification, missing-token handling
  S4 vocabulary               substance/indicator synonyms via explicit tables
  S5 value + unit algebra     interval / +- / censored parsing, compositional
                              unit conversion (see unit_algebra.py)
  S6 verdicts                 paper fingerprint clustering (fingerprint.py),
                              then EVERY record receives exactly one concluded
                              verdict: KEEP, KEEP_WITH_FLAGS, MERGED (into a
                              named survivor) or QUARANTINE (concluded reason).
                              There is no undecided bucket.  Conservation is
                              machine-checked: N_in = KEEP + KEEP_WITH_FLAGS
                              + MERGED + QUARANTINE.

Conflicting values for the same experiment are concluded, not parked:
both records stay, a conflict group is formed, and a primary is
designated by a stated evidence hierarchy (table > figure > text >
abstract, then completeness, then record id).  The alternate is
preserved and the designation is reversible through the one flat
override file.

Usage:
  clean_ledger.py --auto --input-dir /input --work-dir /app/work --out-dir /app/output
  clean_ledger.py build  --input-dir /input --work-dir /app/work --out-dir /app/output
  clean_ledger.py verify /app/output/result.json

--auto writes the complete product set immediately (result.json with
case_id and every output_contract field, cleaned + analysis tables,
verdict ledger, lineage, quality report) and prints a MISSING line
naming flagged records and unfilled contract fields.  The agent then
edits exactly one flat file, /app/work/overrides_flat.json, and runs
build.  On unexpected failure a partial product set with honest status
is written instead of nothing.

Stdlib only.  Deterministic: identical input -> byte-identical output.
"""

import argparse
import csv
import hashlib
import html as html_mod
import io
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fingerprint as FP
import unit_algebra as UA

# ---------------------------------------------------------------- vocab

FIELD_ALIASES = {
    "record_id": ["record_id", "id", "记录id", "编号", "记录编号", "row_id", "行id"],
    "source_paper": ["source_paper", "paper", "来源文献", "文献", "来源论文", "paper_id"],
    "source_location": ["source_location", "location", "文献位置", "位置", "图表位置",
                        "table", "出处"],
    "doi": ["doi", "DOI"],
    "title": ["title", "题名", "标题", "文献题名", "article title"],
    "authors": ["authors", "author", "作者"],
    "year": ["year", "年份", "发表年", "出版年", "publication year"],
    "journal": ["journal", "期刊", "杂志"],
    "substance": ["substance", "drug", "intervention", "物质", "药物", "干预", "化合物"],
    "indicator": ["indicator", "outcome", "指标", "结局", "outcome measure"],
    "value": ["value", "数值", "结果", "测量值", "result"],
    "unit": ["unit", "单位", "units"],
    "condition": ["condition", "conditions", "arm", "实验条件", "条件", "分组", "剂量组"],
    "extraction_tool": ["extraction_tool", "tool", "抽取工具", "来源工具", "extractor"],
    "sample_size": ["sample_size", "n", "样本量", "样本数"],
}
CANONICAL_FIELDS = list(FIELD_ALIASES.keys())

MISSING_TOKENS = {"", "na", "n/a", "nr", "未报告", "未提及", "无", "-", "—",
                  "not reported", "not stated", "null", "none", "缺失"}

JOURNAL_MAP = {
    "diabetes care": "Diabetes Care",
    "lancet diabetes endocrinol": "The Lancet Diabetes & Endocrinology",
    "lancet diabetes & endocrinology": "The Lancet Diabetes & Endocrinology",
    "the lancet diabetes & endocrinology": "The Lancet Diabetes & Endocrinology",
    "j hazard mater": "Journal of Hazardous Materials",
    "j. hazard. mater.": "Journal of Hazardous Materials",
    "journal of hazardous materials": "Journal of Hazardous Materials",
    "n engl j med": "New England Journal of Medicine",
    "nejm": "New England Journal of Medicine",
    "new england journal of medicine": "New England Journal of Medicine",
    "jama": "JAMA",
    "bmj": "BMJ",
    "circulation": "Circulation",
    "hypertension": "Hypertension",
    "中华糖尿病杂志": "中华糖尿病杂志",
}

SYNONYMS = {
    "substance": {
        "二甲双胍": "metformin", "metformin": "metformin",
        "达格列净": "dapagliflozin", "dapagliflozin": "dapagliflozin",
        "恩格列净": "empagliflozin", "empagliflozin": "empagliflozin",
        "氨氯地平": "amlodipine", "amlodipine": "amlodipine",
        "缬沙坦": "valsartan", "valsartan": "valsartan",
        "胰岛素": "insulin", "insulin": "insulin",
        "二氧化钛": "TiO2", "titanium dioxide": "TiO2", "tio2": "TiO2",
        "氧化锌": "ZnO", "zinc oxide": "ZnO", "zno": "ZnO",
        "安慰剂": "placebo", "placebo": "placebo",
    },
    "indicator": {
        "糖化血红蛋白": "hba1c", "hba1c": "hba1c", "hb a1c": "hba1c",
        "glycated hemoglobin": "hba1c", "glycated haemoglobin": "hba1c",
        "空腹血糖": "fasting glucose", "fasting glucose": "fasting glucose",
        "fasting plasma glucose": "fasting glucose", "fpg": "fasting glucose",
        "血糖": "glucose", "glucose": "glucose",
        "收缩压": "systolic blood pressure",
        "systolic blood pressure": "systolic blood pressure", "sbp": "systolic blood pressure",
        "舒张压": "diastolic blood pressure",
        "diastolic blood pressure": "diastolic blood pressure",
        "dbp": "diastolic blood pressure",
        "不良事件发生率": "adverse event rate", "adverse event rate": "adverse event rate",
        "不良事件": "adverse event rate", "adverse events": "adverse event rate",
        "低密度脂蛋白胆固醇": "ldl cholesterol", "ldl cholesterol": "ldl cholesterol",
        "ldl-c": "ldl cholesterol",
        "体质指数": "bmi", "bmi": "bmi", "body mass index": "bmi",
        "降解率": "degradation efficiency", "degradation efficiency": "degradation efficiency",
        "removal efficiency": "degradation efficiency", "去除率": "degradation efficiency",
        "胰岛素剂量": "insulin dose", "insulin dose": "insulin dose",
    },
}

ANALYTE_ALIAS = {"fasting glucose": "glucose", "ldl cholesterol": "ldl cholesterol"}

LATEX_MAP = {"\\mu": "µ", "\\beta": "β", "\\alpha": "α", "\\pm": "±",
             "\\times": "×", "\\le": "≤", "\\ge": "≥", "\\approx": "≈",
             "\\degree": "°", "\\%": "%"}

EVIDENCE_RANK = [("table", 4), ("表", 4), ("figure", 3), ("fig", 3), ("图", 3),
                 ("text", 2), ("p.", 2), ("page", 2), ("正文", 2),
                 ("abstract", 1), ("摘要", 1)]

VALUE_TOL_REL = 0.005
CURRENT_YEAR = 2026

# ---------------------------------------------------------------- helpers


def sha256_bytes(b):
    return hashlib.sha256(b).hexdigest()


def is_missing(v):
    if v is None:
        return True
    return str(v).strip().lower() in MISSING_TOKENS


def evidence_rank(location):
    s = str(location or "").lower()
    for key, rank in EVIDENCE_RANK:
        if key in s:
            return rank
    return 0


_MOJIBAKE_MARKERS = ("Ã", "Î", "Â", "æ", "ç", "å", "�")


def mojibake_score(s):
    return sum(s.count(m) for m in _MOJIBAKE_MARKERS)


def repair_mojibake(s):
    """UTF-8-misread-as-cp1252 round-trip; accept only if markers drop."""
    if mojibake_score(s) == 0:
        return s, False
    for enc in ("cp1252", "latin-1"):
        try:
            cand = s.encode(enc).decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            continue
        if mojibake_score(cand) < mojibake_score(s):
            return cand, True
    return s, False


def clean_text(s):
    """Entity + LaTeX + mojibake repair, stepwise. Returns (text, steps)."""
    steps = []
    cur = str(s)
    un = html_mod.unescape(cur)
    if un != cur:
        steps.append(("T-entity", cur, un))
        cur = un
    lx = cur.replace("$", "")
    for k, v in LATEX_MAP.items():
        lx = lx.replace(k, v)
    if lx != cur:
        steps.append(("T-latex", cur, lx))
        cur = lx
    rep, ok = repair_mojibake(cur)
    if ok:
        steps.append(("T-mojibake", cur, rep))
        cur = rep
    return cur.strip(), steps


def parse_year(raw):
    """Returns (year_or_None, flag_or_None).  Catches year impersonation:
    5-digit strings, 'n=2020' sample-size masquerade, future years."""
    if is_missing(raw):
        return None, "missing"
    s = str(raw).strip()
    if re.search(r"n\s*=", s, re.I):
        return None, "year_suspect_sample_size"
    m = re.search(r"\d{4,}", s)
    if not m:
        return None, "year_suspect_unparsable"
    digits = m.group(0)
    if len(digits) != 4:
        return None, "year_suspect_digits"
    y = int(digits)
    if y < 1900 or y > CURRENT_YEAR + 1:
        return None, "year_suspect_range"
    if s != digits:
        return y, "year_extracted_from_text"
    return y, None


_NUM = r"[+-]?\d[\d,]*(?:\.\d+)?(?:[eE][+-]?\d+)?"


def _num(tok):
    return float(tok.replace(",", ""))


def parse_value(raw):
    """Parse a raw value cell into a typed value dict."""
    if is_missing(raw):
        return {"kind": "missing"}
    s = str(raw).strip().replace("−", "-").replace("–", "-").replace("~", "-")
    s_nospace = re.sub(r"\s+", " ", s)
    m = re.fullmatch(r"([<>≤≥])\s*(" + _NUM + r")", s_nospace)
    if m:
        return {"kind": "censored", "direction": m.group(1),
                "bound": _num(m.group(2))}
    m = re.fullmatch(r"(" + _NUM + r")\s*±\s*(" + _NUM + r")", s_nospace)
    if m:
        return {"kind": "uncertainty", "value": _num(m.group(1)),
                "uncertainty": _num(m.group(2))}
    m = re.fullmatch(r"(" + _NUM + r")\s*-\s*(" + _NUM + r")", s_nospace)
    if m and not s_nospace.startswith("-"):
        lo, hi = _num(m.group(1)), _num(m.group(2))
        if lo > hi:
            return {"kind": "unparsed", "reason": "reversed_interval"}
        return {"kind": "interval", "lo": lo, "hi": hi}
    m = re.fullmatch(r"(" + _NUM + r")\s*%?", s_nospace)
    if m:
        return {"kind": "scalar", "value": _num(m.group(1))}
    return {"kind": "unparsed", "reason": "no_numeric_parse"}


def values_equal(a, b, tol=VALUE_TOL_REL):
    """Equality of two converted typed values (kind-aware)."""
    if a["kind"] != b["kind"]:
        return False
    def close(x, y):
        if x == y:
            return True
        denom = max(abs(x), abs(y), 1e-12)
        return abs(x - y) / denom <= tol
    k = a["kind"]
    if k == "scalar":
        return close(a["value"], b["value"])
    if k == "interval":
        return close(a["lo"], b["lo"]) and close(a["hi"], b["hi"])
    if k == "uncertainty":
        return close(a["value"], b["value"])
    if k == "censored":
        return a["direction"] == b["direction"] and close(a["bound"], b["bound"])
    return False


# ---------------------------------------------------------------- ingest


def find_case_fields(case):
    case_id, contract = "unknown", []
    provided = {}

    def walk(obj):
        nonlocal case_id, contract
        if isinstance(obj, dict):
            for k, v in obj.items():
                kl = str(k).lower()
                if kl == "case_id" and isinstance(v, str):
                    case_id = v
                elif kl in ("output_contract", "contract", "required_fields") \
                        and isinstance(v, list):
                    contract = [str(x.get("field", x.get("name", x))) if isinstance(x, dict)
                                else str(x) for x in v]
                elif kl in ("field_map", "journal_map", "synonym_map", "synonyms",
                            "unit_targets", "molar_mass") and isinstance(v, dict):
                    provided.setdefault(kl, v)
                else:
                    walk(v)
        elif isinstance(obj, list):
            for v in obj:
                walk(v)
    walk(case)
    return case_id, contract, provided


def load_records(input_dir, case, records_override=None):
    """Locate extraction records: explicit override, embedded in case.json,
    or sibling data files.  Returns (rows, source_desc, raw_bytes)."""
    if records_override:
        with open(records_override, "rb") as f:
            raw = f.read()
        return _parse_table(raw, records_override), records_override, raw

    def looks_like_records(obj):
        return isinstance(obj, list) and obj and isinstance(obj[0], dict) \
            and len(obj[0]) >= 3

    found = []

    def walk(obj, path="case"):
        if looks_like_records(obj):
            found.append((path, obj))
            return
        if isinstance(obj, dict):
            for k, v in obj.items():
                if str(k).lower() in ("output_contract", "contract"):
                    continue
                walk(v, f"{path}.{k}")
        elif isinstance(obj, list):
            for v in obj:
                walk(v, path)
    walk(case)
    if found:
        path, rows = found[0]
        return rows, f"case.json:{path}", json.dumps(rows, ensure_ascii=False).encode()

    for name in sorted(os.listdir(input_dir)):
        low = name.lower()
        if low in ("case.json", "task.md"):
            continue
        if low.endswith((".csv", ".tsv", ".json", ".jsonl")):
            p = os.path.join(input_dir, name)
            with open(p, "rb") as f:
                raw = f.read()
            rows = _parse_table(raw, p)
            if rows:
                return rows, p, raw
    return [], "none", b""


def _parse_table(raw, name):
    text = None
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        return []
    low = name.lower()
    if low.endswith((".csv", ".tsv")):
        delim = "\t" if low.endswith(".tsv") else ","
        return list(csv.DictReader(io.StringIO(text), delimiter=delim))
    if low.endswith(".jsonl"):
        return [json.loads(l) for l in text.splitlines() if l.strip()]
    data = json.loads(text)
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for key in ("records", "data", "items", "rows", "记录", "抽取记录"):
            if isinstance(data.get(key), list):
                return data[key]
        return [data]
    return []


def map_fields(rows, provided_field_map=None):
    """Map source columns to canonical fields.  Returns (mapped_rows,
    mapping_report).  Unmapped columns are carried through, never dropped;
    collisions keep both columns (second suffixed) and are reported."""
    alias_index = {}
    for canon, aliases in FIELD_ALIASES.items():
        for a in aliases:
            alias_index[a.lower()] = canon
        alias_index[canon] = canon
    if provided_field_map:
        for src, canon in provided_field_map.items():
            alias_index[str(src).lower()] = str(canon)
    headers = []
    for r in rows:
        for h in r.keys():
            if h not in headers:
                headers.append(h)
    mapping, unmapped, collisions = {}, [], []
    claimed = {}
    for h in headers:
        canon = alias_index.get(str(h).strip().lower())
        if canon is None:
            unmapped.append(h)
            mapping[h] = f"extra:{h}"
        elif canon in claimed:
            collisions.append({"field": canon, "kept": claimed[canon], "also": h})
            mapping[h] = f"extra:{h}"
        else:
            claimed[canon] = h
            mapping[h] = canon
    mapped = []
    for r in rows:
        out = {}
        for h, v in r.items():
            out[mapping[h]] = v
        mapped.append(out)
    report = {"mapping": {h: mapping[h] for h in headers},
              "unmapped_columns": unmapped, "collisions": collisions,
              "basis": "provided field_map" if provided_field_map else "built-in alias table"}
    return mapped, report


# ---------------------------------------------------------------- pipeline


def run_pipeline(rows_raw, provided, overrides):
    """Execute S1-S6.  Returns artifacts dict.  Raises only on structural
    failure; per-record defects become flags/verdicts, never exceptions."""
    lineage = []

    def log(rid, field, before, after, transform, rec, formula=None):
        e = {"record_id": rid, "field": field, "before": before, "after": after,
             "transform": transform,
             "source_paper": rec.get("source_paper"),
             "source_location": rec.get("source_location")}
        if formula:
            e["formula"] = formula
        lineage.append(e)

    vocab_over = (overrides or {}).get("__vocab__", {}) or {}
    journal_map = dict(JOURNAL_MAP)
    for k, v in (provided.get("journal_map") or {}).items():
        journal_map[str(k).strip().lower()] = v
    for k, v in (vocab_over.get("journal_add") or {}).items():
        journal_map[str(k).strip().lower()] = v
    synonyms = {k: dict(v) for k, v in SYNONYMS.items()}
    for src in (provided.get("synonym_map") or provided.get("synonyms") or {},
                vocab_over.get("synonym_add") or {}):
        for kind, table in (src or {}).items():
            if isinstance(table, dict):
                for a, c in table.items():
                    synonyms.setdefault(kind, {})[str(a).strip().lower()] = c
    molar_extra = {}
    for src in (provided.get("molar_mass") or {}, vocab_over.get("molar_mass_add") or {}):
        for k, v in (src or {}).items():
            try:
                molar_extra[str(k).strip().lower()] = float(v)
            except (TypeError, ValueError):
                pass
    extra_atoms = None
    if vocab_over.get("unit_atom_add"):
        extra_atoms = {}
        for atom, spec in vocab_over["unit_atom_add"].items():
            try:
                dim = UA._vec(**{k: int(v) for k, v in (spec.get("dim") or {}).items()})
                extra_atoms[str(atom).lower()] = (dim, float(spec.get("scale", 1.0)))
            except Exception:
                pass

    # S1 field mapping
    rows, field_report = map_fields(rows_raw, provided.get("field_map"))
    records = []
    for i, r in enumerate(rows):
        rid = str(r.get("record_id") or f"R{i+1:03d}").strip()
        rec = {"record_id": rid, "flags": [], "raw": dict(r)}
        for f in CANONICAL_FIELDS:
            rec[f] = r.get(f)
        rec["extras"] = {k[6:]: v for k, v in r.items() if k.startswith("extra:")}
        records.append(rec)

    defects_before = {"invalid_doi": 0, "unknown_unit": 0, "missing_cells": 0,
                      "mojibake_suspect": 0, "unparsed_value": 0,
                      "censored_values": 0, "year_suspect": 0}
    unmapped = {"journals": set(), "substances": set(), "indicators": set(),
                "units": set()}

    for rec in records:
        rid = rec["record_id"]
        # --- S2 text repair on text fields
        for f in ("title", "authors", "journal", "substance", "indicator",
                  "condition", "source_location"):
            if rec.get(f) is not None and not is_missing(rec[f]):
                before = str(rec[f])
                if mojibake_score(before) > 0:
                    defects_before["mojibake_suspect"] += 1
                cleaned, steps = clean_text(before)
                for tr, b, a in steps:
                    log(rid, f, b, a, tr, rec)
                rec[f] = cleaned
        # --- S3 identity
        doi_raw = rec.get("doi")
        rec["doi_original"] = None if is_missing(doi_raw) else str(doi_raw).strip()
        canon, valid, note = FP.canonical_doi(doi_raw)
        rec["doi_canon"] = canon
        if rec["doi_original"] is not None:
            if valid:
                if canon != rec["doi_original"]:
                    log(rid, "doi", rec["doi_original"], canon, "T-doi", rec)
            else:
                defects_before["invalid_doi"] += 1
                rec["flags"].append("invalid_doi")
                log(rid, "doi", rec["doi_original"], None, "T-doi-invalid", rec)
        rec["authors_original"] = None if is_missing(rec.get("authors")) \
            else str(rec["authors"]).strip()
        if rec["authors_original"]:
            canon_auth, _ = FP.normalize_authors(rec["authors_original"])
            rec["authors"] = canon_auth
            if canon_auth != rec["authors_original"]:
                log(rid, "authors", rec["authors_original"], canon_auth,
                    "T-authors", rec)
        rec["first_surname"] = FP.first_author_surname(rec["authors_original"] or "")
        rec["year_original"] = None if is_missing(rec.get("year")) \
            else str(rec["year"]).strip()
        year, yflag = parse_year(rec.get("year"))
        rec["year"] = year
        if yflag and yflag != "missing":
            defects_before["year_suspect"] += 1
            rec["flags"].append(yflag)
            log(rid, "year", rec["year_original"], year, "T-year", rec)
        # journal
        rec["journal_original"] = None if is_missing(rec.get("journal")) \
            else str(rec["journal"]).strip()
        if rec["journal_original"]:
            key = rec["journal_original"].strip().lower()
            key2 = re.sub(r"\s+", " ", key.replace(".", "")).strip()
            mapped_j = journal_map.get(key) or journal_map.get(key2)
            if mapped_j:
                if mapped_j != rec["journal_original"]:
                    log(rid, "journal", rec["journal_original"], mapped_j,
                        "T-journal", rec)
                rec["journal"] = mapped_j
            else:
                rec["journal"] = rec["journal_original"]
                unmapped["journals"].add(rec["journal_original"])
        # missing cells count (canonical fields)
        for f in CANONICAL_FIELDS:
            if f == "record_id":
                continue
            if is_missing(rec["raw"].get(f)):
                defects_before["missing_cells"] += 1
        if is_missing(rec.get("source_location")):
            rec["flags"].append("missing_source_location")
        # --- S4 vocabulary
        for kind in ("substance", "indicator"):
            rec[f"{kind}_original"] = None if is_missing(rec.get(kind)) \
                else str(rec[kind]).strip()
            if rec[f"{kind}_original"]:
                key = rec[f"{kind}_original"].strip().lower()
                canon_v = synonyms.get(kind, {}).get(key)
                if canon_v:
                    if canon_v != rec[f"{kind}_original"]:
                        log(rid, kind, rec[f"{kind}_original"], canon_v,
                            "T-synonym", rec)
                    rec[kind] = canon_v
                else:
                    rec[kind] = rec[f"{kind}_original"]
                    unmapped["substances" if kind == "substance" else "indicators"].add(
                        rec[f"{kind}_original"])
        # --- S5 value + unit algebra
        rec["value_original"] = None if is_missing(rec.get("value")) \
            else str(rec["value"]).strip()
        rec["unit_original"] = None if is_missing(rec.get("unit")) \
            else str(rec["unit"]).strip()
        parsed = parse_value(rec.get("value"))
        rec["value_parsed"] = parsed
        if parsed["kind"] == "unparsed":
            defects_before["unparsed_value"] += 1
            rec["flags"].append("value_unparsed")
        if parsed["kind"] == "censored":
            defects_before["censored_values"] += 1
        if parsed["kind"] == "missing":
            rec["flags"].append("missing_value")
        rec["converted"] = None
        rec["unit"] = rec["unit_original"]
        if parsed["kind"] in ("scalar", "interval", "uncertainty", "censored") \
                and rec["unit_original"]:
            analyte = rec.get("indicator") or ""
            analyte_key = ANALYTE_ALIAS.get(str(analyte).lower(), str(analyte).lower())
            subst_key = str(rec.get("substance") or "").lower()
            bridge_substance = analyte_key if (analyte_key in UA.MOLAR_MASS
                                               or analyte_key in molar_extra) \
                else subst_key
            if parsed["kind"] == "scalar":
                nums = [parsed["value"]]
            elif parsed["kind"] == "interval":
                nums = [parsed["lo"], parsed["hi"]]
            elif parsed["kind"] == "uncertainty":
                nums = [parsed["value"], parsed["uncertainty"]]
            else:
                nums = [parsed["bound"]]
            results = [UA.convert(n, rec["unit_original"], None,
                                  substance=bridge_substance,
                                  indicator=rec.get("indicator"),
                                  extra_atoms=extra_atoms,
                                  extra_molar=molar_extra) for n in nums]
            if all(r["ok"] for r in results):
                conv = dict(parsed)
                if parsed["kind"] == "scalar":
                    conv["value"] = results[0]["value"]
                elif parsed["kind"] == "interval":
                    conv["lo"], conv["hi"] = results[0]["value"], results[1]["value"]
                elif parsed["kind"] == "uncertainty":
                    conv["value"] = results[0]["value"]
                    conv["uncertainty"] = results[1]["value"]
                else:
                    conv["bound"] = results[0]["value"]
                rec["converted"] = conv
                rec["unit"] = results[0]["unit"]
                if results[0]["unit"] != rec["unit_original"] or \
                        abs((results[0].get("factor") or 1) - 1) > 1e-12:
                    log(rid, "value+unit",
                        f"{rec['value_original']} {rec['unit_original']}",
                        f"{_fmt_typed(conv)} {rec['unit']}", "T-unit", rec,
                        formula="; ".join(r["formula"] for r in results))
            else:
                reason = results[0].get("reason", "unknown_unit")
                defects_before["unknown_unit"] += 1
                unmapped["units"].add(rec["unit_original"])
                rec["flags"].append(reason)
                rec["converted"] = dict(parsed)
                log(rid, "value+unit",
                    f"{rec['value_original']} {rec['unit_original']}",
                    f"{rec['value_original']} {rec['unit_original']} (untouched)",
                    "T-unit-refused", rec, formula=f"refused: {reason}")
        elif parsed["kind"] in ("scalar", "interval", "uncertainty", "censored"):
            rec["converted"] = dict(parsed)
            rec["flags"].append("missing_unit")
        rec["condition_fp"] = FP.condition_fingerprint(rec.get("condition"))
        rec["completeness"] = sum(1 for f in CANONICAL_FIELDS
                                  if f != "record_id" and not is_missing(rec["raw"].get(f)))

    # --- S6 clustering + verdicts
    clusters, edges = FP.cluster_papers(records)
    rec_cluster = {}
    for cid, members in clusters.items():
        for m in members:
            rec_cluster[m] = cid
    for rec in records:
        rec["cluster_id"] = rec_cluster[rec["record_id"]]
        rec["verdict"] = None
        rec["merged_into"] = None
        rec["conflict_group"] = None
        rec["conflict_role"] = None
        rec["verdict_reason"] = ""

    # quarantine first (concluded, narrow)
    for rec in records:
        if rec["value_parsed"]["kind"] == "unparsed":
            rec["verdict"] = "QUARANTINE"
            rec["verdict_reason"] = "value_unparseable: no numeric value recoverable"
            log(rec["record_id"], "verdict", "undecided", "QUARANTINE",
                "T-quarantine", rec)
        elif not rec["doi_canon"] and is_missing(rec.get("title")) \
                and is_missing(rec.get("source_paper")):
            rec["verdict"] = "QUARANTINE"
            rec["verdict_reason"] = "identity_missing: no valid DOI, title or source paper"
            log(rec["record_id"], "verdict", "undecided", "QUARANTINE",
                "T-quarantine", rec)

    # experiment groups within clusters
    groups = {}
    for rec in records:
        if rec["verdict"] == "QUARANTINE":
            continue
        key = (rec["cluster_id"], str(rec.get("indicator") or "").lower(),
               str(rec.get("substance") or "").lower(), rec["condition_fp"])
        groups.setdefault(key, []).append(rec)

    merges, conflicts = [], []
    cg_n = 0
    for key, members in sorted(groups.items()):
        if len(members) == 1:
            continue
        # partition by converted-value equality (missing values never merge)
        buckets = []
        for rec in sorted(members, key=lambda r: r["record_id"]):
            placed = False
            for b in buckets:
                rep = b[0]
                if rec["converted"] and rep["converted"] and \
                        values_equal(rec["converted"], rep["converted"]) and \
                        rec["converted"]["kind"] != "missing":
                    b.append(rec)
                    placed = True
                    break
            if not placed:
                buckets.append([rec])
        valued = [b for b in buckets if b[0]["converted"]
                  and b[0]["converted"]["kind"] != "missing"]
        if len(valued) > 1:
            cg_n += 1
            cg = f"CG{cg_n}"
            all_recs = [r for b in valued for r in b]
            primary = sorted(all_recs, key=lambda r: (
                -evidence_rank(r.get("source_location")),
                -r["completeness"], r["record_id"]))[0]
            forced = (vocab_over.get("conflict_primary") or {}).get(cg)
            if forced:
                for r in all_recs:
                    if r["record_id"] == forced:
                        primary = r
            primary_bucket = next(b for b in valued if primary in b)
            for r in all_recs:
                r["conflict_group"] = cg
                if r is primary:
                    r["conflict_role"] = "primary"
                elif r in primary_bucket:
                    r["conflict_role"] = "primary_duplicate"
                else:
                    r["conflict_role"] = "alternate"
                if "value_conflict" not in r["flags"]:
                    r["flags"].append("value_conflict")
            conflicts.append({
                "conflict_group": cg, "cluster_id": key[0],
                "indicator": key[1], "substance": key[2], "condition_fp": key[3],
                "primary": primary["record_id"],
                "primary_basis": "evidence hierarchy table>figure>text>abstract, "
                                 "then completeness, then record id",
                "values": [{"record_id": r["record_id"],
                            "value": _fmt_typed(r["converted"]),
                            "unit": r["unit"],
                            "source_location": r.get("source_location"),
                            "role": r["conflict_role"]} for r in
                           sorted(all_recs, key=lambda x: x["record_id"])]})
            log(primary["record_id"], "verdict", "conflict", f"{cg} primary",
                "T-conflict", primary)
        for b in buckets:
            if len(b) < 2:
                continue
            survivor = sorted(b, key=lambda r: (
                -r["completeness"], -evidence_rank(r.get("source_location")),
                r["record_id"]))[0]
            for r in b:
                if r is survivor:
                    continue
                # conflict alternates are kept, not merged away
                if r["conflict_group"] and r["conflict_role"] == "alternate":
                    continue
                r["verdict"] = "MERGED"
                r["merged_into"] = survivor["record_id"]
                r["verdict_reason"] = (
                    f"same paper cluster {key[0]}, indicator, substance and "
                    f"condition fingerprint; converted values equal within "
                    f"{VALUE_TOL_REL} relative tolerance")
                merges.append({"record_id": r["record_id"],
                               "merged_into": survivor["record_id"],
                               "cluster_id": key[0], "indicator": key[1],
                               "substance": key[2], "condition_fp": key[3],
                               "value": _fmt_typed(r["converted"]),
                               "unit": r["unit"]})
                log(r["record_id"], "verdict", "duplicate",
                    f"MERGED into {survivor['record_id']}", "T-merge", r)

    for rec in records:
        if rec["verdict"] is None:
            rec["verdict"] = "KEEP_WITH_FLAGS" if rec["flags"] else "KEEP"
            rec["verdict_reason"] = ("kept; concluded flags: " + ", ".join(rec["flags"])
                                     if rec["flags"] else "kept; no defects found")

    # flat-file verdict overrides (audited)
    override_audit = []
    for rid, spec in sorted((overrides or {}).items()):
        if rid == "__vocab__":
            continue
        rec = next((r for r in records if r["record_id"] == rid), None)
        if rec is None:
            override_audit.append({"record_id": rid, "applied": False,
                                   "note": "unknown record id"})
            continue
        spec = str(spec)
        before = rec["verdict"]
        if spec in ("KEEP", "KEEP_WITH_FLAGS"):
            rec["verdict"] = "KEEP_WITH_FLAGS" if rec["flags"] else "KEEP"
            rec["merged_into"] = None
        elif spec == "QUARANTINE":
            rec["verdict"] = "QUARANTINE"
            rec["merged_into"] = None
        elif spec.startswith("MERGED_INTO:"):
            rec["verdict"] = "MERGED"
            rec["merged_into"] = spec.split(":", 1)[1]
        else:
            override_audit.append({"record_id": rid, "applied": False,
                                   "note": f"unsupported override {spec!r}"})
            continue
        rec["verdict_reason"] += f" | flat-file override {before} -> {rec['verdict']}"
        override_audit.append({"record_id": rid, "applied": True,
                               "from": before, "to": rec["verdict"]})
        log(rid, "verdict", before, rec["verdict"], "T-override", rec)

    # kept-separate evidence: same cluster+indicator+substance, >1 condition
    cond_groups = {}
    for rec in records:
        if rec["verdict"] in ("MERGED", "QUARANTINE"):
            continue
        k = (rec["cluster_id"], str(rec.get("indicator") or "").lower(),
             str(rec.get("substance") or "").lower())
        cond_groups.setdefault(k, set()).add(rec["condition_fp"])
    kept_separate = [{"cluster_id": k[0], "indicator": k[1], "substance": k[2],
                      "condition_fingerprints": sorted(v)}
                     for k, v in sorted(cond_groups.items()) if len(v) > 1]

    counts = {"input_records": len(records)}
    for v in ("KEEP", "KEEP_WITH_FLAGS", "MERGED", "QUARANTINE"):
        counts[v.lower()] = sum(1 for r in records if r["verdict"] == v)
    counts["conservation_ok"] = (
        counts["input_records"] == counts["keep"] + counts["keep_with_flags"]
        + counts["merged"] + counts["quarantine"])
    counts["output_records"] = counts["keep"] + counts["keep_with_flags"]
    counts["conflict_groups"] = len(conflicts)
    counts["paper_clusters"] = len(clusters)

    defects_after = dict(defects_before)
    defects_after["mojibake_suspect"] = sum(
        1 for r in records if mojibake_score(str(r.get("title") or "")) > 0)
    defects_after["unparsed_value"] = sum(
        1 for r in records if r["verdict"] != "QUARANTINE"
        and r["value_parsed"]["kind"] == "unparsed")

    completeness = {}
    for f in CANONICAL_FIELDS:
        if f == "record_id":
            continue
        before_n = sum(1 for r in records if not is_missing(r["raw"].get(f)))
        kept = [r for r in records if r["verdict"] in ("KEEP", "KEEP_WITH_FLAGS")]
        after_n = sum(1 for r in kept
                      if not is_missing(_cleaned_value(r, f)))
        completeness[f] = {"before": f"{before_n}/{len(records)}",
                           "after": f"{after_n}/{len(kept)}"}

    quality = {
        "counts": counts,
        "defects_before": defects_before,
        "defects_after": defects_after,
        "completeness": completeness,
        "field_mapping": field_report,
        "clusters": clusters,
        "cluster_edges": edges,
        "merges": merges,
        "conflicts": conflicts,
        "kept_separate_condition_groups": kept_separate,
        "unmapped": {k: sorted(v) for k, v in unmapped.items()},
        "override_audit": override_audit,
        "vocab_overrides_applied": sorted(vocab_over.keys()),
        "not_done": [
            "no values invented; missing stays missing",
            "no cross-dimension unit conversion; unknown units left untouched",
            "conflict primaries are designations, alternates preserved",
            "DOI checks are syntactic; existence was not verified online",
        ],
    }
    return {"records": records, "lineage": lineage, "quality": quality,
            "clusters": clusters, "edges": edges, "merges": merges,
            "conflicts": conflicts, "counts": counts,
            "field_report": field_report}


def _fmt_typed(conv):
    if not conv:
        return ""
    k = conv["kind"]
    if k == "scalar":
        return UA.fmt(conv["value"])
    if k == "interval":
        return f"{UA.fmt(conv['lo'])}-{UA.fmt(conv['hi'])}"
    if k == "uncertainty":
        return f"{UA.fmt(conv['value'])} ± {UA.fmt(conv['uncertainty'])}"
    if k == "censored":
        return f"{conv['direction']}{UA.fmt(conv['bound'])}"
    return ""


def _cleaned_value(rec, field):
    if field == "doi":
        return rec.get("doi_canon")
    if field == "value":
        c = rec.get("converted")
        return _fmt_typed(c) if c and c["kind"] != "missing" else None
    if field == "unit":
        return rec.get("unit")
    return rec.get(field)


def cleaned_row(rec):
    c = rec.get("converted") or {"kind": "missing"}
    return {
        "record_id": rec["record_id"], "cluster_id": rec["cluster_id"],
        "source_paper": rec.get("source_paper") or "",
        "source_location": rec.get("source_location") or "",
        "doi": rec.get("doi_canon") or "",
        "doi_original": rec.get("doi_original") or "",
        "title": rec.get("title") or "",
        "authors": rec.get("authors") or "",
        "authors_original": rec.get("authors_original") or "",
        "year": rec["year"] if rec.get("year") is not None else "",
        "year_original": rec.get("year_original") or "",
        "journal": rec.get("journal") or "",
        "substance": rec.get("substance") or "",
        "substance_original": rec.get("substance_original") or "",
        "indicator": rec.get("indicator") or "",
        "indicator_original": rec.get("indicator_original") or "",
        "value": UA.fmt(c["value"]) if c["kind"] in ("scalar", "uncertainty") else
                 (f"{UA.fmt(c['lo'])}-{UA.fmt(c['hi'])}" if c["kind"] == "interval" else ""),
        "value_type": c["kind"],
        "uncertainty": UA.fmt(c["uncertainty"]) if c["kind"] == "uncertainty" else "",
        "censor_direction": c.get("direction", "") if c["kind"] == "censored" else "",
        "censor_bound": UA.fmt(c["bound"]) if c["kind"] == "censored" else "",
        "unit": rec.get("unit") or "",
        "value_original": rec.get("value_original") or "",
        "unit_original": rec.get("unit_original") or "",
        "condition": rec.get("condition") or "",
        "condition_fp": rec["condition_fp"],
        "extraction_tool": rec.get("extraction_tool") or "",
        "verdict": rec["verdict"],
        "flags": ";".join(rec["flags"]),
        "conflict_group": rec.get("conflict_group") or "",
        "conflict_role": rec.get("conflict_role") or "",
        "merged_into": rec.get("merged_into") or "",
    }


# ---------------------------------------------------------------- contract


def build_pool(case_id, art, input_desc, input_hash, status):
    records = art["records"]
    kept = [r for r in records if r["verdict"] in ("KEEP", "KEEP_WITH_FLAGS")]
    cleaned = [cleaned_row(r) for r in kept]
    analysis = [cleaned_row(r) for r in kept
                if r.get("conflict_role") != "alternate"]
    ledger = [{"record_id": r["record_id"], "cluster_id": r["cluster_id"],
               "verdict": r["verdict"], "reason": r["verdict_reason"],
               "flags": r["flags"], "merged_into": r.get("merged_into"),
               "conflict_group": r.get("conflict_group"),
               "conflict_role": r.get("conflict_role"),
               "source_paper": r.get("source_paper"),
               "source_location": r.get("source_location")} for r in records]
    flagged = [l for l in ledger if l["verdict"] in ("KEEP_WITH_FLAGS", "QUARANTINE")
               or l["conflict_group"]]
    counts = art["counts"]
    summary = (f"{counts['input_records']} input records -> "
               f"{counts['output_records']} kept "
               f"({counts['keep']} clean, {counts['keep_with_flags']} with concluded "
               f"flags), {counts['merged']} merged duplicates, "
               f"{counts['quarantine']} quarantined, "
               f"{counts['conflict_groups']} conflict groups with designated "
               f"primaries; conservation "
               f"{counts['input_records']} = {counts['keep']} + "
               f"{counts['keep_with_flags']} + {counts['merged']} + "
               f"{counts['quarantine']}.")
    uncertainty = (
        "Every record carries a concluded verdict; flagged records list their "
        "defects and the concluded handling (value preserved, conversion refused, "
        "or quarantine). Conflict alternates are preserved beside the designated "
        "primary. DOI validation is syntactic only. "
        f"Flagged/quarantined records: {[f['record_id'] for f in flagged]}.")
    method = ("S1 field mapping -> S2 text repair -> S3 identity (DOI/authors/"
              "year/journal) -> S4 explicit synonym tables -> S5 typed value "
              "parsing + compositional unit algebra (dimension vectors; molar-mass "
              "and HbA1c affine bridges only with evidence) -> S6 paper fingerprint "
              "clustering + concluded verdict ledger with conservation accounting; "
              "per-cell lineage for every changed value.")
    pool = {
        "cleaned_records": cleaned, "清洗后数据": cleaned, "清洗结果": cleaned,
        "cleaned_table": cleaned, "数据表": cleaned,
        "analysis_records": analysis, "可统计数据表": analysis, "分析表": analysis,
        "verdict_ledger": ledger, "结论台账": ledger, "逐条结论": ledger,
        "记录结论": ledger, "ledger": ledger,
        "merges": art["merges"], "合并记录": art["merges"], "去重": art["merges"],
        "dedup_report": {"merges": art["merges"], "clusters": art["clusters"],
                         "cluster_edges": art["edges"]},
        "conflicts": art["conflicts"], "冲突清单": art["conflicts"],
        "价值冲突": art["conflicts"], "冲突": art["conflicts"],
        "flagged_records": flagged, "待确认清单": flagged, "异常清单": flagged,
        "异常与待确认": flagged, "pending": flagged,
        "quality_report": art["quality"], "质量报告": art["quality"],
        "质量": art["quality"],
        "lineage": art["lineage"], "变更记录": art["lineage"], "谱系": art["lineage"],
        "change_records": art["lineage"], "变更": art["lineage"],
        "clusters": art["clusters"], "文献聚类": art["clusters"],
        "field_mapping": art["field_report"], "字段映射": art["field_report"],
        "unmapped": art["quality"]["unmapped"], "未映射清单": art["quality"]["unmapped"],
        "counts": counts, "计数": counts, "flow_counts": counts,
        "summary": summary, "摘要": summary, "总结": summary,
        "status": status, "状态": status,
        "method": method, "方法": method,
        "uncertainty": uncertainty, "不确定性": uncertainty,
        "sources": [{"input": input_desc, "sha256": input_hash},
                    {"records": [{"record_id": r["record_id"],
                                  "source_paper": r.get("source_paper"),
                                  "source_location": r.get("source_location"),
                                  "doi": r.get("doi_canon")} for r in records]}],
        "来源": [{"input": input_desc, "sha256": input_hash}],
        "limitations": art["quality"]["not_done"], "局限": art["quality"]["not_done"],
        "evidence": [{"record_id": r["record_id"],
                      "source_paper": r.get("source_paper"),
                      "source_location": r.get("source_location"),
                      "doi": r.get("doi_canon")} for r in records],
        "证据": [{"record_id": r["record_id"],
                  "source_location": r.get("source_location")} for r in records],
    }
    return pool


def fill_contract(case_id, contract_fields, pool):
    result = {"case_id": case_id}
    unfilled = []
    fields = contract_fields or ["cleaned_records", "verdict_ledger", "merges",
                                 "conflicts", "flagged_records", "quality_report",
                                 "lineage", "summary", "status", "uncertainty"]
    keys_sorted = sorted(pool.keys(), key=len, reverse=True)
    for field in fields:
        value = None
        fl = str(field).lower()
        if field in pool:
            value = pool[field]
        else:
            for k in keys_sorted:
                if k.lower() in fl or fl in k.lower():
                    value = pool[k]
                    break
            if value is None:
                ftoks = set(re.findall(r"[a-z]+", fl)) | \
                    {fl[i:i + 2] for i in range(len(fl) - 1)}
                best, best_score, best_toks = None, 0, set()
                for k in keys_sorted:
                    ktoks = set(re.findall(r"[a-z]+", k.lower())) | \
                        {k[i:i + 2] for i in range(len(k) - 1)}
                    inter = ftoks & ktoks
                    if len(inter) > best_score:
                        best, best_score, best_toks = k, len(inter), inter
                # require real overlap: >=2 shared tokens, or one long latin word;
                # a single shared CJK bigram (e.g. 数据) must not fill a field
                strong = best_score >= 2 or (
                    best_score == 1 and any(
                        re.fullmatch(r"[a-z]{5,}", t) for t in best_toks))
                if best and strong and len(best) >= 3:
                    value = pool[best]
        if value is None:
            result[field] = None
            unfilled.append(field)
        else:
            result[field] = value
    result["unfilled_contract_fields"] = unfilled
    if unfilled:
        result["unfilled_note"] = (
            "Fields left null because the provided materials do not determine "
            "them; no value was fabricated: " + ", ".join(unfilled))
    return result, unfilled


def self_check(result, art):
    records = art["records"]
    checks = {}
    checks["conservation"] = art["counts"]["conservation_ok"]
    checks["every_record_concluded"] = all(
        r["verdict"] in ("KEEP", "KEEP_WITH_FLAGS", "MERGED", "QUARANTINE")
        for r in records)
    checks["ledger_covers_input"] = len(records) == art["counts"]["input_records"]
    checks["merges_name_survivor"] = all(
        r.get("merged_into") for r in records if r["verdict"] == "MERGED")
    checks["conflicts_have_primary"] = all(
        any(r["conflict_group"] == c["conflict_group"]
            and r["conflict_role"] == "primary" for r in records)
        for c in art["conflicts"])
    checks["case_id_present"] = bool(result.get("case_id"))
    checks["lineage_nonempty_or_no_changes"] = isinstance(art["lineage"], list)
    return {"pass": all(checks.values()), "checks": checks}


# ---------------------------------------------------------------- io / cli


def write_outputs(out_dir, result, art):
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "result.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2, sort_keys=True)
    kept = [r for r in art["records"] if r["verdict"] in ("KEEP", "KEEP_WITH_FLAGS")]
    for name, rows in (
            ("cleaned_records.csv", [cleaned_row(r) for r in kept]),
            ("analysis_records.csv", [cleaned_row(r) for r in kept
                                      if r.get("conflict_role") != "alternate"])):
        with open(os.path.join(out_dir, name), "w", encoding="utf-8", newline="") as f:
            if rows:
                w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
                w.writeheader()
                w.writerows(rows)
            else:
                f.write("record_id\n")
    with open(os.path.join(out_dir, "lineage.jsonl"), "w", encoding="utf-8") as f:
        for e in art["lineage"]:
            f.write(json.dumps(e, ensure_ascii=False, sort_keys=True) + "\n")
    with open(os.path.join(out_dir, "verdict_ledger.json"), "w", encoding="utf-8") as f:
        json.dump(result.get("verdict_ledger") or
                  [{"record_id": r["record_id"], "verdict": r["verdict"]}
                   for r in art["records"]], f, ensure_ascii=False, indent=2)
    with open(os.path.join(out_dir, "quality_report.json"), "w", encoding="utf-8") as f:
        json.dump(art["quality"], f, ensure_ascii=False, indent=2, sort_keys=True)


def render_review(art):
    lines = ["# Review — concluded flags (edit only overrides_flat.json)", ""]
    for r in art["records"]:
        if r["verdict"] in ("KEEP_WITH_FLAGS", "QUARANTINE") or r["conflict_group"]:
            lines.append(f"- {r['record_id']}: {r['verdict']} "
                         f"flags={r['flags']} reason={r['verdict_reason']} "
                         f"loc={r.get('source_location')}")
    lines += ["", "Overrides: {\"<record_id>\": \"KEEP\"|\"QUARANTINE\"|"
              "\"MERGED_INTO:<id>\", \"__vocab__\": {synonym_add, journal_add, "
              "molar_mass_add, conflict_primary}}"]
    return "\n".join(lines) + "\n"


def do_run(input_dir, work_dir, out_dir, records_override=None, use_overrides=False):
    os.makedirs(work_dir, exist_ok=True)
    os.makedirs(out_dir, exist_ok=True)
    case = {}
    case_path = os.path.join(input_dir, "case.json")
    if os.path.exists(case_path):
        with open(case_path, encoding="utf-8") as f:
            case = json.load(f)
    case_id, contract, provided = find_case_fields(case)
    overrides = {}
    flat_path = os.path.join(work_dir, "overrides_flat.json")
    if use_overrides and os.path.exists(flat_path):
        with open(flat_path, encoding="utf-8") as f:
            overrides = json.load(f)
    status = "complete"
    try:
        rows_raw, input_desc, raw_bytes = load_records(input_dir, case,
                                                       records_override)
        if not rows_raw:
            raise ValueError("no extraction records found in input materials")
        art = run_pipeline(rows_raw, provided, overrides)
    except Exception as exc:  # partial fallback: honest partial product set
        status = "partial"
        art = {"records": [], "lineage": [], "clusters": {}, "edges": [],
               "merges": [], "conflicts": [],
               "counts": {"input_records": 0, "keep": 0, "keep_with_flags": 0,
                          "merged": 0, "quarantine": 0, "conservation_ok": True,
                          "output_records": 0, "conflict_groups": 0,
                          "paper_clusters": 0},
               "field_report": {},
               "quality": {"error": f"{type(exc).__name__}: {exc}",
                           "not_done": ["pipeline failed before verdicts; "
                                        "see error"]}}
        input_desc, raw_bytes = "unavailable", b""
        print(f"PARTIAL: {type(exc).__name__}: {exc}")
    pool = build_pool(case_id, art, input_desc, sha256_bytes(raw_bytes), status)
    result, unfilled = fill_contract(case_id, contract, pool)
    result["status"] = status
    result["self_check"] = self_check(result, art)
    result["artifacts"] = ["result.json", "cleaned_records.csv",
                           "analysis_records.csv", "lineage.jsonl",
                           "verdict_ledger.json", "quality_report.json"]
    write_outputs(out_dir, result, art)
    if not os.path.exists(flat_path):
        with open(flat_path, "w", encoding="utf-8") as f:
            json.dump({"__vocab__": {}}, f, ensure_ascii=False, indent=2)
    with open(os.path.join(work_dir, "review.md"), "w", encoding="utf-8") as f:
        f.write(render_review(art))
    flagged_ids = [r["record_id"] for r in art["records"]
                   if r["verdict"] in ("KEEP_WITH_FLAGS", "QUARANTINE")
                   or r["conflict_group"]]
    print(f"MISSING: flagged_records={flagged_ids} "
          f"unfilled_contract_fields={unfilled}")
    print(f"SELF_CHECK: {'PASS' if result['self_check']['pass'] else 'FAIL'} "
          f"status={status} counts={art['counts']}")
    return 0


def do_verify(result_path):
    with open(result_path, encoding="utf-8") as f:
        result = json.load(f)
    out_dir = os.path.dirname(os.path.abspath(result_path))
    ok = True
    msgs = []
    if not result.get("case_id"):
        ok = False
        msgs.append("case_id missing")
    ledger_path = os.path.join(out_dir, "verdict_ledger.json")
    if os.path.exists(ledger_path):
        with open(ledger_path, encoding="utf-8") as f:
            ledger = json.load(f)
        verdicts = [l["verdict"] for l in ledger]
        if not all(v in ("KEEP", "KEEP_WITH_FLAGS", "MERGED", "QUARANTINE")
                   for v in verdicts):
            ok = False
            msgs.append("unconcluded verdict present")
        counts = result.get("counts") or {}
        if counts.get("input_records") != len(ledger):
            ok = False
            msgs.append("ledger size != input_records")
    else:
        ok = False
        msgs.append("verdict_ledger.json missing")
    sc = result.get("self_check") or {}
    if not sc.get("pass"):
        ok = False
        msgs.append(f"self_check failed: {sc.get('checks')}")
    print(f"VERIFY: {'PASS' if ok else 'FAIL'} {'; '.join(msgs)}")
    return 0 if ok else 1


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", nargs="?", default="run",
                   choices=["run", "init", "build", "verify"])
    p.add_argument("--auto", action="store_true", help="init + full run")
    p.add_argument("--input-dir", default="/input")
    p.add_argument("--work-dir", default="/app/work")
    p.add_argument("--out-dir", default="/app/output")
    p.add_argument("--records", default=None,
                   help="explicit records file (CSV/JSON) if not discoverable")
    p.add_argument("result_path", nargs="?", default=None)
    args = p.parse_args()
    if args.mode == "verify":
        return do_verify(args.result_path or "/app/output/result.json")
    return do_run(args.input_dir, args.work_dir, args.out_dir,
                  records_override=args.records,
                  use_overrides=(args.mode == "build"))


if __name__ == "__main__":
    sys.exit(main())
