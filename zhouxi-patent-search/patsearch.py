#!/usr/bin/env python3
"""Claim-anchored patent & technical-literature search — orchestrator.

Skill installed at /skills/weekly-skill. Main path (see SKILL.md):

    python3 /skills/weekly-skill/patsearch.py --auto \
        --input-dir /input --work-dir /app/work --out-dir /app/output
    # review /app/work/review.md, edit ONLY /app/work/review_flat.json
    python3 /skills/weekly-skill/patsearch.py build \
        --input-dir /input --work-dir /app/work --out-dir /app/output
    python3 /skills/weekly-skill/patsearch.py verify /app/output/result.json

Method in one paragraph: the search runs on two tracks. Track N is
number-anchored: seed numbers from the case are parsed with a
jurisdiction-aware grammar (numparse.py), located in the corpus, and
expanded along a typed priority graph (shared-priority / PCT-parent /
continuation / citation edges, each with field-level provenance).
Track T is topic-anchored: a reference claim is decomposed into
elements (claimmatch.py) and every candidate record earns an
element-evidence card — per element, the strongest quoted sentence
with its polarity. Legal status is reconstructed as a dated event
timeline per record: the as-of status comes from the latest
register-tier event, aggregator events are labelled secondary, and
silence stays 'unknown'. Every record exits with a concluded verdict
(include / exclude / unprocessable / duplicate-merged); borderline
records carry a concluded provisional verdict into an uncertainty
queue that names the evidence that would change it. The naive
title-keyword order is reported next to the final ranking so every
displacement is checkable.

Standard library only. Deterministic: same inputs -> byte-identical
outputs (no wall-clock timestamps; the as-of date comes from the case
or the strategy).
"""

import argparse
import csv
import hashlib
import io
import json
import re
import sys
import zlib
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from numparse import (canonical_doi, date_order_checks, extract_numbers_from_text,
                      first_author_key, fold_text, jaccard, parse_date,
                      parse_number, relevant_date, title_shingles)
from claimmatch import (build_card, compare_claim_versions,
                        elements_from_concepts, naive_substring_hit,
                        split_claim_elements)

# ---------------------------------------------------------------------------
# Small IO helpers
# ---------------------------------------------------------------------------


def read_text(path):
    return Path(path).read_text(encoding="utf-8", errors="replace")


def load_json(path):
    return json.loads(read_text(path))


def dump(obj, path):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(
        json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")


def stable_hash(obj):
    blob = json.dumps(obj, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()[:16]


# ---------------------------------------------------------------------------
# Minimal PDF text extraction (facsimiles). Stdlib only: FlateDecode
# streams + Tj/TJ text-showing operators. Scanned-image PDFs yield no
# text and are reported as facsimile_unread — never guessed at.
# ---------------------------------------------------------------------------


def extract_pdf_text(path):
    try:
        data = Path(path).read_bytes()
    except OSError as e:
        return "", f"read_error:{e}"
    texts = []
    for m in re.finditer(rb"stream\r?\n(.*?)endstream", data, re.S):
        chunk = m.group(1)
        try:
            chunk = zlib.decompress(chunk)
        except Exception:
            pass
        for tm in re.finditer(rb"\((?:[^()\\]|\\.)*\)\s*Tj", chunk):
            texts.append(_pdf_unescape(tm.group(0)))
        for tm in re.finditer(rb"\[(.*?)\]\s*TJ", chunk, re.S):
            parts = re.findall(rb"\((?:[^()\\]|\\.)*\)", tm.group(1))
            texts.append("".join(_pdf_unescape(p) for p in parts))
    text = "\n".join(t for t in texts if t.strip())
    if len(text.strip()) < 40:
        return "", "no_extractable_text_layer_scanned_or_encoded"
    return text, None


def _pdf_unescape(token):
    inner = token[token.find(b"(") + 1:token.rfind(b")")]
    inner = inner.replace(b"\\(", b"(").replace(b"\\)", b")") \
                 .replace(b"\\\\", b"\\")
    return inner.decode("latin-1", errors="replace")


# ---------------------------------------------------------------------------
# Record normalization (English + Chinese field aliases)
# ---------------------------------------------------------------------------

FIELD_ALIASES = {
    "record_id": ["record_id", "id", "编号", "记录编号"],
    "publication_number": ["publication_number", "pub_number", "公开号",
                           "公布号", "专利公开号"],
    "application_number": ["application_number", "app_number", "申请号"],
    "grant_number": ["grant_number", "授权号", "专利号"],
    "priority_numbers": ["priority_numbers", "priority_number", "优先权号"],
    "priority_dates": ["priority_dates", "priority_date", "优先权日"],
    "filing_date": ["filing_date", "application_date", "申请日"],
    "publication_date": ["publication_date", "pub_date", "公开日", "公布日",
                         "发表日期"],
    "grant_date": ["grant_date", "授权日", "授权公告日"],
    "online_date": ["online_date", "在线日期", "网络首发日期"],
    "issue_date": ["issue_date", "出版日期", "期号日期"],
    "title": ["title", "标题", "名称", "发明名称"],
    "abstract": ["abstract", "摘要"],
    "claims_excerpt": ["claims_excerpt", "claims", "claim_text", "权利要求",
                       "权利要求摘录"],
    "inventors": ["inventors", "inventor", "authors", "author", "发明人",
                  "作者"],
    "assignee": ["assignee", "applicant", "申请人", "权利人"],
    "jurisdiction": ["jurisdiction", "country", "法域", "国家"],
    "ipc": ["ipc", "IPC", "国际专利分类"],
    "cpc": ["cpc", "CPC"],
    "keywords": ["keywords", "关键词"],
    "legal_status": ["legal_status", "status", "法律状态"],
    "legal_status_date": ["legal_status_date", "status_date", "状态日期"],
    "status_events": ["status_events", "status_history", "法律状态事件"],
    "family_id": ["family_id", "同族编号"],
    "cited_numbers": ["cited_numbers", "citations", "引证", "引用专利"],
    "parent_application": ["parent_application", "母案申请号"],
    "pct_number": ["pct_number", "PCT号", "国际申请号"],
    "claim_versions": ["claim_versions", "权利要求版本"],
    "doi": ["doi", "DOI"],
    "source_db": ["source_db", "source", "来源", "数据库"],
    "source_type": ["source_type", "type", "文献类型"],
    "ocr_text": ["ocr_text", "OCR文本"],
    "material_file": ["material_file", "材料文件"],
}
_ALIAS_TO_CANON = {}
for _canon, _aliases in FIELD_ALIASES.items():
    for _a in _aliases:
        _ALIAS_TO_CANON[_a.lower()] = _canon

_LIST_FIELDS = {"priority_numbers", "priority_dates", "inventors", "ipc",
                "cpc", "keywords", "cited_numbers"}


def _as_list(value):
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [v.strip() for v in re.split(r"[;；,，]", str(value)) if v.strip()]


def normalize_record(row, idx, materials):
    """Map one raw row onto the canonical schema, keeping provenance:
    which raw key supplied each field, and which raw keys were left
    unmapped (preserved under extra, never dropped)."""
    rec = {"record_id": f"R{idx + 1:03d}", "_provenance": {}, "extra": {}}
    if not isinstance(row, dict):
        rec["_unprocessable"] = "row_is_not_an_object"
        return rec
    for key, value in row.items():
        canon = _ALIAS_TO_CANON.get(str(key).lower())
        if canon is None:
            rec["extra"][str(key)] = value
            continue
        rec[canon] = _as_list(value) if canon in _LIST_FIELDS else value
        rec["_provenance"][canon] = str(key)
    if not rec.get("record_id"):
        rec["record_id"] = f"R{idx + 1:03d}"
    # status events: accept legal_status+date shorthand as one event
    events = []
    for ev in rec.get("status_events") or []:
        if isinstance(ev, dict):
            events.append({
                "status": ev.get("status") or ev.get("legal_status"),
                "date": ev.get("date") or ev.get("legal_status_date"),
                "source_db": ev.get("source_db") or ev.get("source")
                             or rec.get("source_db"),
            })
    if rec.get("legal_status"):
        events.append({"status": rec.get("legal_status"),
                       "date": rec.get("legal_status_date"),
                       "source_db": rec.get("source_db")})
    rec["status_events"] = events
    # attach material text (facsimile / OCR blob) when referenced
    mat = rec.get("material_file")
    if mat and mat in materials:
        rec["ocr_text"] = materials[mat]["text"]
        rec["_provenance"]["ocr_text"] = f"material_file:{mat}"
        rec["_material_note"] = materials[mat].get("note")
    # claims from claim_versions: latest version text feeds matching,
    # all versions feed the version-diff analysis
    versions = rec.get("claim_versions") or []
    if versions and not rec.get("claims_excerpt"):
        last = versions[-1]
        if isinstance(last, dict) and last.get("claim_text"):
            rec["claims_excerpt"] = last["claim_text"]
            rec["_provenance"]["claims_excerpt"] = \
                f"claim_versions[{last.get('label')}]"
    rec["source_type"] = (rec.get("source_type") or "patent").lower()
    if rec["source_type"] in ("patent", "专利"):
        rec["source_type"] = "patent"
    return rec


def is_unprocessable(rec):
    if rec.get("_unprocessable"):
        return rec["_unprocessable"]
    has_title = bool(str(rec.get("title") or "").strip())
    has_number = bool(rec.get("publication_number")
                      or rec.get("application_number") or rec.get("doi"))
    if not has_title and not has_number:
        return "missing_title_and_number"
    return None


# ---------------------------------------------------------------------------
# Input scanning
# ---------------------------------------------------------------------------


def load_records_from_text(text, suffix):
    suffix = suffix.lower()
    if suffix in (".json", ".jsonl"):
        text = text.strip()
        if not text:
            return []
        if suffix == ".jsonl":
            return [json.loads(line) for line in text.splitlines()
                    if line.strip()]
        data = json.loads(text)
        if isinstance(data, dict):
            for key in ("records", "candidates", "items", "results", "data"):
                if isinstance(data.get(key), list):
                    return data[key]
            return [data]
        return data if isinstance(data, list) else []
    if suffix in (".csv", ".tsv"):
        dialect = "excel-tab" if suffix == ".tsv" else "excel"
        reader = csv.DictReader(io.StringIO(text), dialect=dialect)
        return [dict(r) for r in reader]
    return []


def find_case_fields(case):
    """Discover case_id and output_contract fields wherever the case
    put them (top level or nested). Contract entries may be strings or
    dicts with a name/field key."""
    case_id = None
    contract = []

    def walk(obj):
        nonlocal case_id
        if isinstance(obj, dict):
            for k, v in obj.items():
                kl = str(k).lower()
                if kl in ("case_id", "caseid", "id") and isinstance(v, str) \
                        and case_id is None:
                    case_id = v
                elif kl in ("output_contract", "contract", "required_fields",
                            "output_fields") and isinstance(v, list):
                    for item in v:
                        if isinstance(item, str):
                            contract.append(item)
                        elif isinstance(item, dict):
                            name = item.get("name") or item.get("field") \
                                or item.get("key")
                            if name:
                                contract.append(str(name))
                elif kl == "output_contract" and isinstance(v, dict):
                    contract.extend(str(kk) for kk in v.keys())
                else:
                    walk(v)
        elif isinstance(obj, list):
            for item in obj:
                walk(item)

    walk(case or {})
    return case_id, contract


def scan_input(input_dir):
    """Scan /input: case.json, task.md, record files, materials.
    Returns dict(case, case_id, contract, task_text, raw_rows,
    materials, input_inventory)."""
    input_dir = Path(input_dir)
    inventory = []
    case = {}
    task_text = ""
    raw_rows = []
    materials = {}
    files = sorted(p for p in input_dir.rglob("*") if p.is_file()) \
        if input_dir.exists() else []
    for p in files:
        rel = str(p.relative_to(input_dir))
        suffix = p.suffix.lower()
        if p.name == "case.json":
            try:
                case = load_json(p)
                inventory.append({"file": rel, "role": "case"})
            except Exception as e:
                inventory.append({"file": rel, "role": "case",
                                  "error": str(e)})
            continue
        if p.name == "task.md":
            task_text = read_text(p)
            inventory.append({"file": rel, "role": "task"})
            continue
        if suffix in (".json", ".jsonl", ".csv", ".tsv"):
            try:
                rows = load_records_from_text(read_text(p), suffix)
                # a JSON file that IS a single case-like object with no
                # record list contributes nothing; record lists do
                if rows and isinstance(rows[0], dict) and (
                        any(k in rows[0] for k in
                            ("title", "标题", "publication_number", "公开号",
                             "record_id", "doi", "DOI"))):
                    raw_rows.extend(rows)
                    inventory.append({"file": rel, "role": "records",
                                      "rows": len(rows)})
                else:
                    inventory.append({"file": rel, "role": "other_json"})
            except Exception as e:
                inventory.append({"file": rel, "role": "records",
                                  "error": str(e)})
            continue
        if suffix in (".txt", ".md"):
            materials[p.name] = {"text": read_text(p), "note": "text_material"}
            inventory.append({"file": rel, "role": "material_text"})
            continue
        if suffix == ".pdf":
            text, err = extract_pdf_text(p)
            materials[p.name] = {"text": text,
                                 "note": err or "pdf_text_extracted"}
            inventory.append({"file": rel, "role": "material_pdf",
                              "note": err or "pdf_text_extracted"})
            continue
        inventory.append({"file": rel, "role": "ignored"})
    case_id, contract = find_case_fields(case)
    return {"case": case, "case_id": case_id or "unknown",
            "contract": contract, "task_text": task_text,
            "raw_rows": raw_rows, "materials": materials,
            "input_inventory": inventory}


# ---------------------------------------------------------------------------
# Source tiers
# ---------------------------------------------------------------------------

_REGISTER_HINTS = ("register", "official", "uspto", "epo", "cnipa", "sipo",
                   "jpo", "kipo", "wipo", "登记", "官方", "专利局")
_AGGREGATOR_HINTS = ("aggregator", "google", "lens", "espacenet-mirror",
                     "mirror", "聚合", "转载", "secondary", "sample-aggregator")


def source_tier(source_db):
    name = str(source_db or "").lower()
    if any(h in name for h in _REGISTER_HINTS):
        return "register"
    if any(h in name for h in _AGGREGATOR_HINTS):
        return "secondary"
    return "unrated"


# ---------------------------------------------------------------------------
# Strategy drafting (script-generated read-only draft)
# ---------------------------------------------------------------------------

_CUTOFF_RE = re.compile(
    r"(?:截止|cutoff|prior to|before|不晚于|之前)[^\d]{0,12}"
    r"(\d{4}[-/年]\d{1,2}[-/月]\d{1,2}|\d{4}-\d{2}-\d{2})",
    re.IGNORECASE)
_ASOF_RE = re.compile(
    r"(?:as[- ]of|截至|查询日期|核验日期)[^\d]{0,12}"
    r"(\d{4}[-/年]\d{1,2}[-/月]\d{1,2}|\d{4}-\d{2}-\d{2})",
    re.IGNORECASE)
_JURISDICTION_HINTS = {
    "CN": ["中国", "china", "cnipa", "中国专利"],
    "US": ["美国", "united states", "uspto"],
    "EP": ["欧洲", "europe", "epo", "欧洲专利"],
    "WO": ["pct", "国际申请", "wipo"],
    "JP": ["日本", "japan", "jpo"],
    "KR": ["韩国", "korea", "kipo"],
}
_PURPOSE_HINTS = [
    ("novelty", ["查新", "新颖性", "novelty", "prior art", "现有技术"]),
    ("fto_landscape", ["自由实施", "fto", "侵权风险", "freedom to operate"]),
    ("trend", ["趋势", "trend", "格局", "landscape"]),
    ("watch", ["监测", "watch", "竞品", "competitor"]),
]


def _first_date(pattern, *texts):
    for text in texts:
        m = pattern.search(text or "")
        if m:
            parsed = parse_date(m.group(1))
            if parsed["iso"]:
                return parsed["iso"]
    return None


def draft_strategy(case, task_text, records):
    """Draft the search strategy from the case. Deterministic and
    quoted: every drafted knob names where it came from."""
    case_text = json.dumps(case, ensure_ascii=False)
    combined = task_text + "\n" + case_text

    seeds = []
    seed_sources = []
    for label, text in (("task.md", task_text), ("case.json", case_text)):
        for parsed in extract_numbers_from_text(text):
            if parsed["key"] not in [s["key"] for s in seeds]:
                seeds.append(parsed)
                seed_sources.append(label)
    # explicit seed fields win a place at the front
    explicit = []
    for key in ("seed_numbers", "seed_number", "target_patent",
                "目标专利", "种子专利号"):
        value = (case or {}).get(key)
        for v in _as_list(value):
            p = parse_number(v)
            if p["parseable"]:
                explicit.append(p)
    seed_keys = [p["key"] for p in explicit]
    seeds = explicit + [s for s in seeds if s["key"] not in seed_keys]

    cutoff = None
    for key in ("cutoff_date", "截止日期", "prior_art_cutoff"):
        if (case or {}).get(key):
            cutoff = parse_date(case[key])["iso"]
            if cutoff:
                break
    if not cutoff:
        cutoff = _first_date(_CUTOFF_RE, task_text, case_text)
    asof = None
    for key in ("asof_date", "as_of_date", "查询日期", "核验日期"):
        if (case or {}).get(key):
            asof = parse_date(case[key])["iso"]
            if asof:
                break
    if not asof:
        asof = _first_date(_ASOF_RE, task_text, case_text)

    jurisdictions = []
    for key in ("jurisdictions", "法域", "国家范围"):
        for v in _as_list((case or {}).get(key)):
            jurisdictions.append(str(v).upper())
    if not jurisdictions:
        low = combined.lower()
        for code, hints in _JURISDICTION_HINTS.items():
            if any(h in low for h in hints):
                jurisdictions.append(code)

    purpose = "novelty"
    low = combined.lower()
    for name, hints in _PURPOSE_HINTS:
        if any(h in low for h in hints):
            purpose = name
            break

    # reference claim: explicit case fields, else a claim-1-looking
    # passage in the task text
    claim_text = None
    claim_source = None
    for key in ("reference_claim", "claim_text", "target_claim",
                "权利要求1", "参考权利要求"):
        if (case or {}).get(key):
            claim_text = str(case[key])
            claim_source = f"case.json:{key}"
            break
    if not claim_text:
        m = re.search(r"(?:权利要求\s*1|claim\s*1)[：:]\s*(.+?)(?:\n\n|\Z)",
                      task_text, re.IGNORECASE | re.S)
        if m:
            claim_text = m.group(1).strip()
            claim_source = "task.md:claim_1_passage"
    elements = split_claim_elements(claim_text) if claim_text else []
    concepts = (case or {}).get("concept_blocks") or (case or {}).get("概念块")
    if not elements and concepts:
        elements = elements_from_concepts(concepts)
        claim_source = "case.json:concept_blocks"
    if not elements:
        # last resort: topic keywords from case title/question
        topic = str((case or {}).get("title") or (case or {}).get("question")
                    or (case or {}).get("研究问题") or "")
        kws = [w for w in re.findall(r"[A-Za-z]{3,}", topic)]
        elements = elements_from_concepts(
            [{"name": topic or "topic", "keywords": kws[:8], "core": True}])
        claim_source = "fallback:case_topic_keywords"

    return {
        "purpose": purpose,
        "seed_numbers": [{"raw": s["raw"], "key": s["key"],
                          "role": s["role"]} for s in seeds],
        "seed_sources": seed_sources,
        "cutoff_date": cutoff,
        "asof_date": asof,
        "jurisdictions": sorted(set(jurisdictions)),
        "reference_claim": claim_text,
        "reference_claim_source": claim_source,
        "elements": elements,
        "coverage_threshold": 0.5,
        "margin": 0.08,
        "graph_expansion_hops": 1,
        "drafted_from": "case.json + task.md (script draft; correct via "
                        "review_flat.json __strategy__)",
    }


_STRATEGY_OVERRIDE_FIELDS = {
    "cutoff_date", "asof_date", "jurisdictions", "coverage_threshold",
    "margin", "core_elements", "element_keywords", "element_keywords_add",
    "seed_numbers_add", "purpose", "graph_expansion_hops",
}


def apply_strategy_override(strategy, override):
    """Apply the Agent's __strategy__ corrections from the one flat
    file. Every changed field is audited; unknown fields are audited
    as ignored, never silently applied."""
    audit = []
    if not override:
        return strategy, audit
    if not isinstance(override, dict):
        return strategy, [{"field": "__strategy__", "action": "ignored",
                           "reason": "not_an_object"}]
    for field, value in sorted(override.items()):
        if field not in _STRATEGY_OVERRIDE_FIELDS:
            audit.append({"field": field, "action": "ignored",
                          "reason": "unsupported_field"})
            continue
        before = json.dumps(strategy.get(field), ensure_ascii=False,
                            sort_keys=True)
        if field in ("cutoff_date", "asof_date"):
            parsed = parse_date(value)
            if not parsed["iso"]:
                audit.append({"field": field, "action": "ignored",
                              "reason": f"unparseable_date:{value}"})
                continue
            strategy[field] = parsed["iso"]
        elif field == "jurisdictions":
            strategy[field] = sorted({str(v).upper() for v in _as_list(value)})
        elif field in ("coverage_threshold", "margin"):
            try:
                strategy[field] = float(value)
            except (TypeError, ValueError):
                audit.append({"field": field, "action": "ignored",
                              "reason": "not_a_number"})
                continue
        elif field == "core_elements":
            wanted = {str(v) for v in _as_list(value)}
            for el in strategy["elements"]:
                el["core"] = el["id"] in wanted
        elif field == "element_keywords":
            if isinstance(value, dict):
                for el in strategy["elements"]:
                    if el["id"] in value:
                        el["keywords"] = [str(k).lower()
                                          for k in _as_list(value[el["id"]])]
        elif field == "element_keywords_add":
            if isinstance(value, dict):
                for el in strategy["elements"]:
                    if el["id"] in value:
                        for k in _as_list(value[el["id"]]):
                            k = str(k).lower()
                            if k not in el["keywords"]:
                                el["keywords"].append(k)
        elif field == "seed_numbers_add":
            existing = {s["key"] for s in strategy["seed_numbers"]}
            for v in _as_list(value):
                p = parse_number(v)
                if p["parseable"] and p["key"] not in existing:
                    strategy["seed_numbers"].append(
                        {"raw": p["raw"], "key": p["key"], "role": p["role"]})
        elif field == "purpose":
            strategy[field] = str(value)
        elif field == "graph_expansion_hops":
            try:
                strategy[field] = max(0, min(2, int(value)))
            except (TypeError, ValueError):
                audit.append({"field": field, "action": "ignored",
                              "reason": "not_an_integer"})
                continue
        after = json.dumps(strategy.get(field), ensure_ascii=False,
                           sort_keys=True)
        audit.append({"field": field, "action": "applied",
                      "from": json.loads(before) if before != "null" else None,
                      "to": json.loads(after) if after != "null" else None})
    return strategy, audit


# ---------------------------------------------------------------------------
# Dedup: exact (patent numbers) + fingerprint (technical literature)
# ---------------------------------------------------------------------------

_MERGE_SCALARS = ["title", "abstract", "claims_excerpt", "assignee",
                  "filing_date", "publication_date", "grant_date",
                  "family_id", "jurisdiction", "doi"]


def dedup_records(records):
    """Exact duplicates by normalized publication key (patents) and by
    canonical DOI / title fingerprint (technical literature). Field
    conflicts are listed with both values and sources; the kept value
    prefers the register-tier source, stated in the audit."""
    patents = [r for r in records if r["source_type"] == "patent"]
    techlit = [r for r in records if r["source_type"] != "patent"]
    audit = []
    kept = []

    def merge_into(base, rec, reason):
        base.setdefault("_merged_ids", []).append(rec["record_id"])
        audit.append({"kept_record": base["record_id"],
                      "merged_record": rec["record_id"], "reason": reason})
        base_tier = source_tier(base.get("source_db"))
        rec_tier = source_tier(rec.get("source_db"))
        prefer_rec = rec_tier == "register" and base_tier != "register"
        for field in _MERGE_SCALARS:
            old, new = base.get(field), rec.get(field)
            if new in (None, "", []):
                continue
            if old in (None, "", []):
                base[field] = new
                base["_provenance"][field] = rec["record_id"]
            elif str(old).strip().lower() != str(new).strip().lower():
                base.setdefault("_conflicts", []).append({
                    "field": field,
                    "values": [
                        {"record_id": base["record_id"], "value": old,
                         "source_db": base.get("source_db")},
                        {"record_id": rec["record_id"], "value": new,
                         "source_db": rec.get("source_db")}]})
                if prefer_rec:
                    base[field] = new
                    base["_provenance"][field] = rec["record_id"]
        for field in ("inventors", "priority_numbers", "priority_dates",
                      "ipc", "cpc", "keywords", "cited_numbers"):
            seen = {str(v).lower() for v in base.get(field) or []}
            for v in rec.get(field) or []:
                if str(v).lower() not in seen:
                    base.setdefault(field, []).append(v)
                    seen.add(str(v).lower())
        base["status_events"] = (base.get("status_events") or []) + \
            (rec.get("status_events") or [])
        if rec.get("claim_versions") and not base.get("claim_versions"):
            base["claim_versions"] = rec["claim_versions"]

    by_pub_key = {}
    for rec in patents:
        parsed = parse_number(rec.get("publication_number"),
                              field_role="publication")
        rec["_pub_parse"] = parsed
        key = parsed["key"] if parsed["parseable"] else None
        if key and key in by_pub_key:
            merge_into(by_pub_key[key], rec,
                       f"identical normalized publication number {key}")
        else:
            if key:
                by_pub_key[key] = rec
            kept.append(rec)

    by_doi = {}
    tech_kept = []
    for rec in techlit:
        doi = canonical_doi(rec.get("doi"))
        rec["_doi"] = doi
        if doi and doi in by_doi:
            merge_into(by_doi[doi], rec, f"identical canonical DOI {doi}")
            continue
        if doi:
            by_doi[doi] = rec
        # title fingerprint: shingle Jaccard >= 0.85 + same first author
        # + relevant year within 1
        merged = False
        for other in tech_kept:
            j = jaccard(title_shingles(rec.get("title")),
                        title_shingles(other.get("title")))
            if j < 0.85:
                continue
            if first_author_key(rec) != first_author_key(other):
                continue
            y1 = relevant_date(rec)["year"]
            y2 = relevant_date(other)["year"]
            if y1 and y2 and abs(y1 - y2) > 1:
                continue
            merge_into(other, rec,
                       f"title fingerprint Jaccard {j:.2f} + same first "
                       f"author + year within 1")
            merged = True
            break
        if not merged:
            tech_kept.append(rec)
    return kept + tech_kept, audit


# ---------------------------------------------------------------------------
# Priority graph (typed edges with provenance; extended-family view)
# ---------------------------------------------------------------------------


def build_priority_graph(patents):
    """Nodes are deduped patent records. Edges are typed and carry the
    field values that created them:
      shared_priority  — same normalized priority number
      pct_parent       — record's pct_number matches a WO record's
                         application, or WO publication claims it
      continuation     — parent_application matches another record's
                         application/priority number
      citation         — cited_numbers resolve to a corpus record
      family_id        — explicit family identifier from a source
    Title similarity NEVER creates an edge; it only produces a
    review candidate with a concluded 'not linked' provisional call.
    Connected components are reported as observed linkage clusters
    (extended-family graph view), with simple-family subsets (identical
    priority sets) computed alongside so both 口径 are visible."""
    ids = [r["record_id"] for r in patents]
    by_id = {r["record_id"]: r for r in patents}
    edges = []

    def add_edge(a, b, etype, basis):
        if a == b:
            return
        lo, hi = sorted([a, b])
        edges.append({"from": lo, "to": hi, "type": etype, "basis": basis})

    by_priority = defaultdict(list)
    by_family = defaultdict(list)
    app_key_to_id = {}
    pub_key_to_id = {}
    for rec in patents:
        rid = rec["record_id"]
        for prio in rec.get("priority_numbers") or []:
            p = parse_number(prio, field_role="priority")
            if p["key"]:
                by_priority[p["key"]].append(rid)
        if rec.get("family_id"):
            by_family[str(rec["family_id"])].append(rid)
        app = parse_number(rec.get("application_number"),
                           field_role="application")
        if app["key"]:
            app_key_to_id[app["key"]] = rid
        pub = parse_number(rec.get("publication_number"),
                           field_role="publication")
        if pub["key"]:
            pub_key_to_id[pub["key"]] = rid
        rec["_app_parse"] = app

    for key, group in sorted(by_priority.items()):
        for other in group[1:]:
            add_edge(group[0], other, "shared_priority",
                     f"priority_number={key}")
    for fam, group in sorted(by_family.items()):
        for other in group[1:]:
            add_edge(group[0], other, "family_id", f"family_id={fam}")

    for rec in patents:
        rid = rec["record_id"]
        pct = parse_number(rec.get("pct_number"), field_role="application")
        if pct["key"]:
            for other in patents:
                if other["record_id"] == rid:
                    continue
                oapp = parse_number(other.get("application_number"),
                                    field_role="application")
                if oapp["key"] == pct["key"]:
                    add_edge(rid, other["record_id"], "pct_parent",
                             f"pct_number={pct['key']}")
        parent = parse_number(rec.get("parent_application"),
                              field_role="application")
        if parent["key"]:
            target = app_key_to_id.get(parent["key"])
            if target is None:
                # parent may be referenced by its priority number
                group = by_priority.get(parent["key"]) or []
                target = group[0] if group else None
            if target and target != rid:
                add_edge(rid, target, "continuation",
                         f"parent_application={parent['key']}")
        for cited in rec.get("cited_numbers") or []:
            cp = parse_number(cited, field_role="publication")
            target = pub_key_to_id.get(cp["key"]) if cp["key"] else None
            if target and target != rid:
                add_edge(rid, target, "citation",
                         f"cited_number={cp['key']}")

    # dedupe edges (same pair+type+basis)
    seen = set()
    uniq_edges = []
    for e in sorted(edges, key=lambda x: (x["from"], x["to"], x["type"],
                                          x["basis"])):
        sig = (e["from"], e["to"], e["type"], e["basis"])
        if sig not in seen:
            seen.add(sig)
            uniq_edges.append(e)

    # connected components over non-citation edges (family linkage);
    # citation edges are proximity evidence, not family membership
    parent = {i: i for i in ids}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for e in uniq_edges:
        if e["type"] == "citation":
            continue
        ra, rb = find(e["from"]), find(e["to"])
        if ra != rb:
            parent[rb] = ra
    components = defaultdict(list)
    for rid in ids:
        components[find(rid)].append(rid)

    clusters = []
    for root, members in sorted(components.items(),
                                key=lambda kv: sorted(kv[1])[0]):
        members = sorted(members)
        prio_sets = {}
        for rid in members:
            keys = sorted({parse_number(p, field_role="priority")["key"]
                           for p in by_id[rid].get("priority_numbers") or []
                           if parse_number(p, field_role="priority")["key"]})
            prio_sets[rid] = keys
        # simple-family subsets: identical non-empty priority sets
        subsets = defaultdict(list)
        for rid, keys in prio_sets.items():
            if keys:
                subsets[tuple(keys)].append(rid)
        simple = [{"priority_set": list(k), "members": sorted(v)}
                  for k, v in sorted(subsets.items()) if len(v) > 1]
        clusters.append({
            "cluster_id": f"C{len(clusters) + 1}",
            "members": members,
            "jurisdictions": sorted({by_id[m].get("jurisdiction")
                                     for m in members
                                     if by_id[m].get("jurisdiction")}),
            "priority_sets": prio_sets,
            "simple_family_subsets": simple,
            "scope_note": "observed linkage within the provided corpus "
                          "(extended-family graph view); not a certified "
                          "complete family; member claim scopes are not "
                          "assumed equal",
        })

    # title-similarity review candidates (concluded NOT linked)
    title_candidates = []
    for i, a in enumerate(patents):
        for b in patents[i + 1:]:
            if find(a["record_id"]) == find(b["record_id"]):
                continue
            j = jaccard(title_shingles(a.get("title")),
                        title_shingles(b.get("title")))
            if j >= 0.85:
                title_candidates.append({
                    "records": sorted([a["record_id"], b["record_id"]]),
                    "title_jaccard": round(j, 3),
                    "provisional_call": "not_linked",
                    "reason": "similar titles without shared priority / "
                              "PCT / continuation / family_id evidence; "
                              "title similarity alone never merges "
                              "families",
                    "confirming_evidence": "a shared priority number or "
                                           "register family listing",
                })
    return {"edges": uniq_edges, "clusters": clusters,
            "title_link_candidates": title_candidates}


def graph_distances(graph, seed_ids):
    """BFS distance from any seed over all edge types (citation counts
    as proximity). Returns {record_id: (distance, via_edge_type)}."""
    adj = defaultdict(list)
    for e in graph["edges"]:
        adj[e["from"]].append((e["to"], e["type"]))
        adj[e["to"]].append((e["from"], e["type"]))
    dist = {}
    frontier = []
    for sid in seed_ids:
        dist[sid] = (0, "seed")
        frontier.append(sid)
    while frontier:
        nxt = []
        for node in frontier:
            d, _ = dist[node]
            for nb, etype in sorted(adj[node]):
                if nb not in dist:
                    dist[nb] = (d + 1, etype)
                    nxt.append(nb)
        frontier = nxt
    return dist


# ---------------------------------------------------------------------------
# Legal-status timelines
# ---------------------------------------------------------------------------

_STATUS_NORMALIZE = [
    (re.compile(r"grant|授权|公告授权", re.I), "granted"),
    (re.compile(r"pending|审中|审查|公开", re.I), "pending"),
    (re.compile(r"withdraw|撤回", re.I), "withdrawn"),
    (re.compile(r"reject|驳回", re.I), "rejected"),
    (re.compile(r"lapse|失效|终止|过期|expired", re.I), "lapsed"),
    (re.compile(r"revok|撤销|无效", re.I), "revoked"),
    (re.compile(r"annuity|年费", re.I), "annuity_paid"),
    (re.compile(r"abandon|放弃", re.I), "abandoned"),
]


def normalize_status(raw):
    if not raw:
        return "unknown"
    for pat, canon in _STATUS_NORMALIZE:
        if pat.search(str(raw)):
            return canon
    return str(raw).strip().lower()


def build_status_timeline(record, asof_iso):
    """Reconstruct one record's status timeline from dated events.

    Rule: the as-of status is the status of the latest REGISTER-tier
    event on or before the as-of date (annuity_paid confirms granted).
    Secondary-tier events never override a register event; when only
    secondary events exist the status is reported as secondary and
    unconfirmed. No events -> unknown. A status is never inferred
    from kind code, age, or silence. Conflicts (a later secondary
    event contradicting the register-derived status, same-date
    disagreement) are flagged with both values kept."""
    events = []
    seen_events = set()
    for ev in record.get("status_events") or []:
        parsed = parse_date(ev.get("date"))
        sig = (normalize_status(ev.get("status")), parsed["iso"],
               str(ev.get("source_db")))
        if sig in seen_events:
            continue  # same event reported by two merged sources
        seen_events.add(sig)
        events.append({
            "status_raw": ev.get("status"),
            "status": normalize_status(ev.get("status")),
            "date": parsed["iso"],
            "date_precision": parsed["precision"],
            "source_db": ev.get("source_db"),
            "tier": source_tier(ev.get("source_db")),
            "date_warnings": parsed["warnings"],
        })
    events.sort(key=lambda e: (e["date"] or "9999", e["tier"],
                               str(e["status"])))
    asof_key = asof_iso or "9999-12-31"
    eligible = [e for e in events if e["date"] and e["date"] <= asof_key]
    undated = [e for e in events if not e["date"]]

    register_events = [e for e in eligible if e["tier"] == "register"]
    conflicts = []
    if register_events:
        latest = register_events[-1]
        status = "granted" if latest["status"] == "annuity_paid" \
            else latest["status"]
        basis = (f"latest register-tier event {latest['status']} "
                 f"@{latest['date']} from {latest['source_db']}")
        confidence = "register"
        for e in eligible:
            if e["tier"] != "register" and e["status"] not in (
                    status, "annuity_paid"):
                conflicts.append({
                    "kind": "secondary_contradicts_register",
                    "register_value": status,
                    "register_date": latest["date"],
                    "secondary_value": e["status"],
                    "secondary_date": e["date"],
                    "secondary_source": e["source_db"],
                    "resolution": "register event retained; secondary "
                                  "value kept visible, register check "
                                  "named in review queue",
                })
    elif eligible:
        latest = eligible[-1]
        status = "granted" if latest["status"] == "annuity_paid" \
            else latest["status"]
        basis = (f"latest {latest['tier']}-tier event {latest['status']} "
                 f"@{latest['date']} from {latest['source_db']}; no "
                 f"register-tier event in materials")
        confidence = "secondary_unconfirmed"
    elif undated:
        status = normalize_status(undated[-1]["status_raw"])
        basis = "undated status statement only; as-of ordering impossible"
        confidence = "secondary_unconfirmed"
    else:
        status = "unknown"
        basis = "no status event in materials; never inferred from kind " \
                "code or document age"
        confidence = "unknown"
    same_date = defaultdict(set)
    for e in eligible:
        same_date[e["date"]].add(e["status"])
    for d, vals in sorted(same_date.items()):
        if len(vals) > 1:
            conflicts.append({"kind": "same_date_disagreement", "date": d,
                              "values": sorted(vals),
                              "resolution": "register tier wins if "
                                            "present; otherwise flagged"})
    return {"record_id": record["record_id"],
            "publication_number": record.get("publication_number"),
            "as_of_status": status, "basis": basis,
            "confidence": confidence, "asof_date": asof_iso,
            "events": events, "conflicts": conflicts}


# ---------------------------------------------------------------------------
# OCR boundary handling
# ---------------------------------------------------------------------------


def ocr_boundary_check(record):
    """Detect merged-OCR documents: more than one distinct publication
    header inside one OCR blob. With an explicit page separator the
    blob is split and only the record's own segment is used; without
    one the boundary is uncertain — text from the second header on is
    withheld from matching and the record is queued. Text is never
    attributed across an uncertain boundary."""
    text = record.get("ocr_text")
    if not text:
        return {"uncertain": False, "note": None}
    headers = extract_numbers_from_text(text)
    own = parse_number(record.get("publication_number"),
                       field_role="publication")
    others = [h for h in headers if h["key"] != own["key"]
              and h["role"] in ("publication", "grant")]
    if not others:
        return {"uncertain": False, "note": "single_document_ocr"}
    # locate the second document's header token
    second_raw = others[0]["raw"]
    idx = str(text).upper().find(str(second_raw).upper().replace(" ", ""))
    if idx < 0:
        # spaced form search
        m = re.search(re.escape(str(second_raw).split()[0]), str(text),
                      re.IGNORECASE)
        idx = m.start() if m else -1
    separator = bool(re.search(r"\f|---\s*PAGE|===+|【第[二2]份",
                               str(text)[:idx] if idx > 0 else ""))
    if idx > 0 and separator:
        record["ocr_text"] = str(text)[:idx]
        return {"uncertain": False,
                "note": f"merged_ocr_split_at_separator;second_document="
                        f"{others[0]['key']} excluded"}
    if idx > 0:
        record["ocr_text"] = str(text)[:idx]
        return {"uncertain": True,
                "note": f"merged_ocr_boundary_uncertain;second_document="
                        f"{others[0]['key']};text_after_boundary_withheld"}
    return {"uncertain": True,
            "note": "second_document_header_detected_but_not_locatable"}


# ---------------------------------------------------------------------------
# Verdict ladder + dual-track ranking
# ---------------------------------------------------------------------------

TIER_ORDER = {"core": 0, "supporting": 1, "provisional": 2}


def decide_record(rec, card, strategy, graph_info, seed_ids, distances):
    """Conclude one record's verdict. Every record exits decided:
    include (core/supporting/provisional) or exclude with a reason
    code. Provisional verdicts are conclusions with named confirming
    evidence, not an undecided bucket."""
    rid = rec["record_id"]
    threshold = strategy["coverage_threshold"]
    margin = strategy["margin"]
    rel = relevant_date(rec)
    cutoff = strategy.get("cutoff_date")
    dist, via = distances.get(rid, (None, None))
    is_seed = rid in seed_ids
    family_hop = dist is not None and dist <= strategy["graph_expansion_hops"] \
        and via in ("seed", "shared_priority", "pct_parent", "continuation",
                    "family_id")

    def out(verdict, reason, tier=None, provisional=False, confidence=0.9,
            confirm=None):
        return {"record_id": rid, "verdict": verdict, "reason": reason,
                "tier": tier, "provisional": provisional,
                "confidence": confidence, "confirming_evidence": confirm,
                "relevant_date": rel, "graph_distance": dist,
                "graph_via": via, "coverage": card["coverage"]}

    # hard scope checks first (correct date field, stated provenance)
    scope = strategy.get("jurisdictions") or []
    juris = (rec.get("jurisdiction") or "").upper() or None
    if rec["source_type"] == "patent" and scope and juris \
            and juris not in scope and juris != "WO":
        return out("exclude", "jurisdiction_out_of_scope", confidence=0.95)
    if cutoff and rel["iso"]:
        rel_key = rel["iso"] if len(rel["iso"]) == 10 else \
            (rel["iso"] + "-01-01" if len(rel["iso"]) == 4
             else rel["iso"] + "-01")
        if rel_key > cutoff:
            return out("exclude", "after_cutoff", confidence=0.95,
                       confirm=f"relevant date {rel['iso']} via "
                               f"{rel['field']} is after cutoff {cutoff}")
    if card["negated_core_elements"]:
        return out("exclude", "negated_core_element", confidence=0.9,
                   confirm="core element(s) "
                           + ",".join(card["negated_core_elements"])
                           + " negated or violated in record text")
    if is_seed:
        tier = "core" if (card["evidence_completeness"] >= 0.8
                          and not card["encoding_damaged"]
                          and not card["ocr_boundary_uncertain"]) \
            else "supporting"
        return out("include", "seed_located_track_n", tier=tier,
                   provisional=card["ocr_boundary_uncertain"],
                   confidence=0.95,
                   confirm="register facsimile confirmation"
                   if card["ocr_boundary_uncertain"] else None)
    if family_hop:
        tier = "core" if (card["coverage"] >= threshold
                          and not card["absent_core_elements"]
                          and card["evidence_completeness"] >= 0.8
                          and not card["encoding_damaged"]
                          and not card["ocr_boundary_uncertain"]) \
            else "supporting"
        return out("include", f"family_member_track_n_via_{via}", tier=tier,
                   provisional=card["ocr_boundary_uncertain"],
                   confidence=0.9,
                   confirm="register facsimile confirmation of OCR "
                           "boundary" if card["ocr_boundary_uncertain"]
                   else None)
    coverage = card["coverage"]
    # No positive element evidence at all (coverage, if any, comes
    # only from expect='absent' elements satisfied by silence): the
    # record has no real element match. If a naive substring search
    # would have claimed hits, name the trap explicitly.
    has_positive_evidence = any(
        m["satisfied"] and m["polarity"] in ("present", "negated")
        for m in card["elements"])
    if not has_positive_evidence:
        if card["naive_only_elements"]:
            return out("exclude", "substring_only_match", confidence=0.9,
                       confirm="naive substring hits on element(s) "
                               + ",".join(card["naive_only_elements"])
                               + " do not survive word-boundary matching")
        return out("exclude", "no_element_evidence", confidence=0.85)
    all_core = not card["absent_core_elements"]
    damaged = card["encoding_damaged"] or card["ocr_boundary_uncertain"]
    if coverage >= threshold + margin and all_core:
        tier = "core" if (card["evidence_completeness"] >= 0.8
                          and not damaged) else "supporting"
        return out("include", "element_coverage_above_threshold",
                   tier=tier, provisional=damaged,
                   confidence=0.85 if damaged else 0.92,
                   confirm="clean text / register facsimile"
                   if damaged else None)
    if coverage >= threshold and all_core:
        return out("include", "element_coverage_at_threshold",
                   tier="supporting", provisional=damaged,
                   confidence=0.8,
                   confirm="clean text / register facsimile"
                   if damaged else None)
    if coverage >= threshold - margin:
        lean_include = coverage >= threshold
        return out("include" if lean_include else "exclude",
                   "margin_band_provisional",
                   tier="provisional" if lean_include else None,
                   provisional=True, confidence=0.55,
                   confirm="full text or claims text settling core "
                           "element(s) "
                           + (",".join(card["absent_core_elements"])
                              or "coverage margin"))
    if not all_core and coverage >= threshold:
        return out("include", "core_element_evidence_missing",
                   tier="provisional", provisional=True, confidence=0.6,
                   confirm="evidence for core element(s) "
                           + ",".join(card["absent_core_elements"]))
    return out("exclude", "low_element_coverage", confidence=0.8)


def naive_seed_order(records, elements):
    """Naive title-keyword order (what a keyword-dump agent produces):
    substring hit count over the title only. Reported next to the
    final ranking so displacements are checkable."""
    keywords = []
    for el in elements:
        keywords.extend(el.get("keywords") or [])
    scored = []
    for rec in records:
        title = str(rec.get("title") or "")
        hits = sum(1 for kw in keywords if naive_substring_hit(title, kw))
        scored.append((rec["record_id"], hits))
    scored.sort(key=lambda kv: (-kv[1], kv[0]))
    return {rid: i + 1 for i, (rid, _) in enumerate(scored)}, \
        dict(scored)


# ---------------------------------------------------------------------------
# Contract filling
# ---------------------------------------------------------------------------

_OUT_OF_SCOPE_RE = re.compile(
    r"侵权|自由实施|fto|infringement|freedom.to.operate|有效性结论|"
    r"validity.conclusion|价值评估|patent.value|法律意见|legal.opinion",
    re.IGNORECASE)

_CONTRACT_ALIASES = [
    (re.compile(r"检索结果|候选|排序|筛选结果|ranked|candidates|results|"
                r"文献列表", re.I), "ranked_candidates"),
    (re.compile(r"证据|筛选依据|evidence|依据记录", re.I), "evidence_records"),
    (re.compile(r"状态说明|运行状态|status|状态$|异常", re.I), "status"),
    (re.compile(r"同族|family|families", re.I), "family_clusters"),
    (re.compile(r"法律状态|legal.status", re.I), "legal_status"),
    (re.compile(r"检索式|查询|queries|query|执行日志", re.I),
     "execution_log"),
    (re.compile(r"来源|sources|数据源", re.I), "sources"),
    (re.compile(r"不确定|遗漏|uncertaint|gaps|缺失", re.I), "uncertainties"),
    (re.compile(r"权利要求|claim", re.I), "claim_analysis"),
    (re.compile(r"统计|计数|counts|flow", re.I), "flow_counts"),
    (re.compile(r"摘要|总结|结论|summary|conclusion", re.I), "summary"),
    (re.compile(r"报告|report", re.I), "report"),
    (re.compile(r"排除|excluded", re.I), "excluded_records"),
    (re.compile(r"号码|number", re.I), "number_audit"),
]


def fill_contract(case_id, contract_fields, pool):
    result = {"case_id": case_id}
    unfilled = []
    unfilled_reasons = {}
    for field in contract_fields:
        if _OUT_OF_SCOPE_RE.search(str(field)):
            result[field] = None
            unfilled.append(field)
            unfilled_reasons[field] = (
                "out of scope: this skill delivers checkable landscape "
                "evidence and does not conclude infringement, freedom "
                "to operate, validity, or patent value")
            continue
        value = None
        if field in pool:
            value = pool[field]
        else:
            for pattern, pool_key in _CONTRACT_ALIASES:
                if pattern.search(str(field)) and pool_key in pool:
                    value = pool[pool_key]
                    break
        if value is None:
            result[field] = None
            unfilled.append(field)
            unfilled_reasons[field] = "no corresponding evidence in the " \
                                      "provided materials"
        else:
            result[field] = value
    # canonical keys always present, whatever language the contract uses
    for key, value in pool.items():
        result.setdefault(key, value)
    result["unfilled_contract_fields"] = unfilled
    result["unfilled_reasons"] = unfilled_reasons
    return result, unfilled


# ---------------------------------------------------------------------------
# Pipeline
# ---------------------------------------------------------------------------


def run_pipeline(scan, strategy, flips=None):
    flips = flips or {}
    raw_rows = scan["raw_rows"]
    materials = scan["materials"]
    records = [normalize_record(row, i, materials)
               for i, row in enumerate(raw_rows)]

    unprocessable = []
    processable = []
    for rec in records:
        problem = is_unprocessable(rec)
        if problem:
            unprocessable.append({"record_id": rec["record_id"],
                                  "problem": problem,
                                  "verdict": "unprocessable"})
        else:
            processable.append(rec)

    # OCR boundary handling before any matching
    ocr_notes = {}
    for rec in processable:
        check = ocr_boundary_check(rec)
        rec["_ocr_uncertain"] = check["uncertain"]
        if check["note"]:
            ocr_notes[rec["record_id"]] = check["note"]

    deduped, dedup_audit = dedup_records(processable)
    patents = [r for r in deduped if r["source_type"] == "patent"]
    techlit = [r for r in deduped if r["source_type"] != "patent"]

    # number audit: parse every number field with its claimed role
    number_audit = []
    for rec in patents:
        row = {"record_id": rec["record_id"]}
        for field, role in (("publication_number", "publication"),
                            ("application_number", "application"),
                            ("grant_number", "grant")):
            if rec.get(field):
                p = parse_number(rec[field], field_role=role)
                row[field] = {"raw": rec[field], "key": p["key"],
                              "role": p["role"], "kind_code": p["kind_code"],
                              "doc_type": p["doc_type"],
                              "warnings": p["warnings"]}
        prio_rows = []
        for prio in rec.get("priority_numbers") or []:
            p = parse_number(prio, field_role="priority")
            prio_rows.append({"raw": prio, "key": p["key"],
                              "warnings": p["warnings"]})
        if prio_rows:
            row["priority_numbers"] = prio_rows
        row["date_order_flags"] = date_order_checks(rec)
        row["relevant_date"] = relevant_date(rec)
        number_audit.append(row)

    graph = build_priority_graph(patents)

    # Track N: locate seeds
    seed_ids = []
    seed_locations = []
    pub_index = {}
    app_index = {}
    prio_index = {}
    for rec in patents:
        pub = parse_number(rec.get("publication_number"),
                           field_role="publication")
        if pub["key"]:
            pub_index[pub["key"]] = rec["record_id"]
        app = parse_number(rec.get("application_number"),
                           field_role="application")
        if app["key"]:
            app_index[app["key"]] = rec["record_id"]
        for prio in rec.get("priority_numbers") or []:
            pk = parse_number(prio, field_role="priority")["key"]
            if pk:
                prio_index.setdefault(pk, []).append(rec["record_id"])
    for seed in strategy["seed_numbers"]:
        key = seed["key"]
        located = pub_index.get(key) or app_index.get(key)
        via = "publication_number" if key in pub_index else \
            ("application_number" if key in app_index else None)
        if located is None and key in prio_index:
            located = prio_index[key][0]
            via = "priority_number"
        seed_locations.append({"seed": seed, "located_record": located,
                               "located_via": via})
        if located and located not in seed_ids:
            seed_ids.append(located)
    distances = graph_distances(graph, seed_ids)

    # element cards + verdicts
    elements = strategy["elements"]
    cards = {}
    decisions = {}
    for rec in deduped:
        card = build_card(rec, elements,
                          ocr_uncertain=bool(rec.get("_ocr_uncertain")))
        cards[rec["record_id"]] = card
        decisions[rec["record_id"]] = decide_record(
            rec, card, strategy, graph, seed_ids, distances)

    # Agent flips (audited; script verdict preserved as replaced)
    flip_audit = []
    for rid, verdict in sorted(flips.items()):
        if rid not in decisions:
            flip_audit.append({"record_id": rid, "action": "ignored",
                               "reason": "unknown_record_id"})
            continue
        if verdict not in ("include", "exclude"):
            flip_audit.append({"record_id": rid, "action": "ignored",
                               "reason": f"invalid_verdict:{verdict}"})
            continue
        old = decisions[rid]
        if old["verdict"] == verdict:
            flip_audit.append({"record_id": rid, "action": "no_change",
                               "verdict": verdict})
            continue
        flip_audit.append({"record_id": rid, "action": "flipped",
                           "replaced_verdict": old["verdict"],
                           "replaced_reason": old["reason"],
                           "new_verdict": verdict})
        decisions[rid] = {**old, "verdict": verdict,
                          "reason": "agent_flip_via_review_flat",
                          "tier": "supporting" if verdict == "include"
                          else None,
                          "provisional": False, "confidence": 1.0,
                          "confirming_evidence": None}

    included = [r for r in deduped
                if decisions[r["record_id"]]["verdict"] == "include"]
    excluded = [r for r in deduped
                if decisions[r["record_id"]]["verdict"] == "exclude"]

    def rank_key(rec):
        d = decisions[rec["record_id"]]
        card = cards[rec["record_id"]]
        dist = d["graph_distance"]
        return (TIER_ORDER.get(d["tier"], 3), -card["coverage"],
                dist if dist is not None else 99,
                -card["evidence_completeness"], rec["record_id"])

    included.sort(key=rank_key)
    seed_ranks, seed_hits = naive_seed_order(deduped, elements)

    ranked = []
    for i, rec in enumerate(included, start=1):
        rid = rec["record_id"]
        d = decisions[rid]
        card = cards[rid]
        tracks = []
        if rid in seed_ids or (d["graph_distance"] is not None
                               and d["graph_distance"] <=
                               strategy["graph_expansion_hops"]):
            tracks.append("N_number")
        tracks.append("T_topic")
        ranked.append({
            "rank": i, "record_id": rid,
            "source_type": rec["source_type"],
            "title": rec.get("title"),
            "publication_number": rec.get("publication_number"),
            "application_number": rec.get("application_number"),
            "jurisdiction": rec.get("jurisdiction"),
            "tier": d["tier"], "provisional": d["provisional"],
            "reason": d["reason"], "coverage": card["coverage"],
            "evidence_completeness": card["evidence_completeness"],
            "tracks": tracks,
            "graph_distance": d["graph_distance"],
            "graph_via": d["graph_via"],
            "relevant_date": d["relevant_date"],
            "seed_rank": seed_ranks.get(rid),
            "seed_displacement": (seed_ranks.get(rid, i) - i),
            "elements_satisfied": [m["element_id"] for m in card["elements"]
                                   if m["satisfied"]],
            "elements_negated": [m["element_id"] for m in card["elements"]
                                 if m["polarity"] in ("negated", "present")
                                 and not m["satisfied"]],
            "source_db": rec.get("source_db"),
            "source_tier": source_tier(rec.get("source_db")),
        })

    excluded_out = []
    for rec in sorted(excluded, key=lambda r: r["record_id"]):
        rid = rec["record_id"]
        d = decisions[rid]
        excluded_out.append({
            "record_id": rid, "source_type": rec["source_type"],
            "title": rec.get("title"),
            "publication_number": rec.get("publication_number"),
            "reason": d["reason"], "provisional": d["provisional"],
            "coverage": cards[rid]["coverage"],
            "relevant_date": d["relevant_date"],
            "confirming_evidence": d["confirming_evidence"],
            "seed_rank": seed_ranks.get(rid),
        })

    timelines = [build_status_timeline(r, strategy.get("asof_date"))
                 for r in sorted(patents, key=lambda r: r["record_id"])]

    claim_analysis = []
    for rec in sorted(deduped, key=lambda r: r["record_id"]):
        if rec.get("claim_versions"):
            claim_analysis.append({
                "record_id": rec["record_id"],
                **compare_claim_versions(rec["claim_versions"])})

    # uncertainty queue: provisional verdicts + conflicts + OCR + title
    # candidates; every entry carries its concluded verdict
    queue = []
    for rec in deduped:
        rid = rec["record_id"]
        d = decisions[rid]
        card = cards[rid]
        reasons = []
        if d["provisional"]:
            reasons.append("provisional_verdict")
        if card["encoding_damaged"]:
            reasons.append("encoding_damaged")
        if card["ocr_boundary_uncertain"]:
            reasons.append("ocr_boundary_uncertain")
        if reasons:
            queue.append({"record_id": rid, "concluded_verdict": d["verdict"],
                          "reason": d["reason"], "queue_reasons": reasons,
                          "priority": "high" if "ocr_boundary_uncertain"
                          in reasons or "encoding_damaged" in reasons
                          else "normal",
                          "confirming_evidence": d["confirming_evidence"]
                          or "register facsimile / clean text"})
    for tl in timelines:
        if tl["conflicts"]:
            queue.append({"record_id": tl["record_id"],
                          "concluded_verdict":
                              decisions[tl["record_id"]]["verdict"],
                          "reason": "status_conflict",
                          "queue_reasons": ["status_conflict"],
                          "priority": "high",
                          "confirming_evidence": "official register "
                              "legal-status check for "
                              + str(tl["publication_number"])})
    for cand in graph["title_link_candidates"]:
        queue.append({"record_id": cand["records"][0],
                      "concluded_verdict": "not_linked",
                      "reason": "title_link_candidate",
                      "queue_reasons": ["title_link_candidate"],
                      "priority": "normal",
                      "confirming_evidence": cand["confirming_evidence"],
                      "records": cand["records"]})
    queue.sort(key=lambda q: (q["record_id"], q["reason"]))

    reason_counts = Counter(decisions[r["record_id"]]["reason"]
                            for r in excluded)
    flow = {
        "identified": len(records),
        "unprocessable": len(unprocessable),
        "duplicates_merged": len(dedup_audit),
        "screened": len(deduped),
        "included": len(included),
        "excluded": len(excluded),
        "provisional": sum(1 for d in decisions.values()
                           if d["provisional"]),
        "exclusion_reasons": dict(sorted(reason_counts.items())),
        "conservation": "identified = unprocessable + duplicates_merged "
                        "+ screened; screened = included + excluded",
    }

    execution_log = []
    for loc in seed_locations:
        execution_log.append({
            "track": "N_number", "query": f"number:{loc['seed']['key']}",
            "located_record": loc["located_record"],
            "located_via": loc["located_via"],
            "source": "provided corpus (finite; coverage claims stop "
                      "at the corpus boundary)",
            "asof_date": strategy.get("asof_date")})
    for el in elements:
        hits = sum(1 for c in cards.values()
                   for m in c["elements"]
                   if m["element_id"] == el["id"] and m["satisfied"])
        execution_log.append({
            "track": "T_topic", "query": f"element:{el['id']}",
            "element_text": el["text"], "keywords": el["keywords"],
            "records_satisfying": hits,
            "source": "provided corpus", "asof_date": strategy.get("asof_date")})

    sources = []
    seen_sources = {}
    for rec in deduped:
        name = rec.get("source_db") or "unspecified"
        seen_sources.setdefault(name, {"source_db": name,
                                       "tier": source_tier(name),
                                       "records": 0})
        seen_sources[name]["records"] += 1
    sources = [seen_sources[k] for k in sorted(seen_sources)]

    uncertainties = []
    for tl in timelines:
        if tl["confidence"] == "unknown":
            uncertainties.append(
                f"{tl['record_id']}: legal status unknown — no status "
                f"event in materials; register check required for "
                f"{tl['publication_number']}")
        elif tl["confidence"] == "secondary_unconfirmed":
            uncertainties.append(
                f"{tl['record_id']}: legal status "
                f"{tl['as_of_status']} is secondary/unconfirmed "
                f"({tl['basis']})")
    for q in queue:
        uncertainties.append(
            f"{q['record_id']}: {q['reason']} — confirming evidence: "
            f"{q['confirming_evidence']}")
    for cand in graph["title_link_candidates"]:
        uncertainties.append(
            f"title-link candidate {cand['records']}: concluded "
            f"not_linked (Jaccard {cand['title_jaccard']})")
    if not seed_ids and strategy["seed_numbers"]:
        uncertainties.append("no seed number located in the provided "
                             "corpus; Track N produced no expansion")
    uncertainties.append(
        "family clusters are observed linkage within the provided "
        "corpus (extended-family graph view), not certified complete "
        "families; claim scopes of members are not assumed equal")

    summary = (
        f"Dual-track search over {len(deduped)} deduplicated records "
        f"({len(patents)} patents, {len(techlit)} technical literature): "
        f"{len(included)} included, {len(excluded)} excluded with "
        f"reasons, {len(unprocessable)} unprocessable, "
        f"{len(dedup_audit)} duplicates merged. Track N located "
        f"{len(seed_ids)} seed record(s); Track T ranked by "
        f"claim-element coverage. Legal statuses are as-of "
        f"{strategy.get('asof_date') or 'the latest dated event'} from "
        f"dated register/secondary events; unknowns stay unknown. "
        f"This is landscape evidence, not legal advice.")

    pool = {
        "ranked_candidates": ranked,
        "excluded_records": excluded_out,
        "evidence_records": [
            {"record_id": rid, "verdict": decisions[rid]["verdict"],
             "reason": decisions[rid]["reason"],
             "card": cards[rid]}
            for rid in sorted(cards)],
        "status": {"status": "completed", "flow_counts": flow,
                   "uncertainty_queue_size": len(queue)},
        "family_clusters": graph["clusters"],
        "legal_status": timelines,
        "execution_log": execution_log,
        "sources": sources,
        "uncertainties": uncertainties,
        "claim_analysis": claim_analysis,
        "flow_counts": flow,
        "summary": summary,
        "number_audit": number_audit,
        "priority_graph": graph,
        "seed_locations": seed_locations,
        "uncertainty_queue": queue,
        "dedup_audit": dedup_audit,
        "unprocessable_records": unprocessable,
        "strategy": {k: v for k, v in strategy.items()
                     if k != "reference_claim"},
        "reference_claim": strategy.get("reference_claim"),
        "flip_audit": flip_audit,
        "input_inventory": scan["input_inventory"],
        "ocr_notes": ocr_notes,
        "boundary_note": "Landscape evidence only. No infringement, "
                         "freedom-to-operate, validity, or patent-value "
                         "conclusion is drawn; legal statuses are "
                         "reported as dated source events state them.",
    }
    result, unfilled = fill_contract(scan["case_id"], scan["contract"], pool)
    result["status"] = "partial" if unfilled else "completed"
    result["strategy_hash"] = stable_hash(
        {k: strategy[k] for k in ("purpose", "seed_numbers", "cutoff_date",
                                  "asof_date", "jurisdictions", "elements",
                                  "coverage_threshold", "margin")})
    result["self_check"] = self_check(result, flow, ranked, excluded_out,
                                      decisions, graph, timelines)
    if not result["self_check"]["pass"]:
        result["status"] = "partial"
    artifacts = {
        "ranked_candidates.json": ranked,
        "excluded_records.json": excluded_out,
        "verdict_cards.json": pool["evidence_records"],
        "priority_graph.json": graph,
        "status_timelines.json": timelines,
        "execution_log.json": execution_log,
        "flow_counts.json": flow,
    }
    return result, artifacts, queue, decisions


def self_check(result, flow, ranked, excluded_out, decisions, graph,
               timelines):
    checks = []
    checks.append(("conservation_identified",
                   flow["identified"] == flow["unprocessable"]
                   + flow["duplicates_merged"] + flow["screened"]))
    checks.append(("conservation_screened",
                   flow["screened"] == flow["included"] + flow["excluded"]))
    checks.append(("exclusion_reasons_sum",
                   sum(flow["exclusion_reasons"].values())
                   == flow["excluded"]))
    checks.append(("ranked_count_matches",
                   len(ranked) == flow["included"]))
    checks.append(("excluded_count_matches",
                   len(excluded_out) == flow["excluded"]))
    checks.append(("every_verdict_concluded",
                   all(d["verdict"] in ("include", "exclude")
                       for d in decisions.values())))
    checks.append(("graph_edges_have_provenance",
                   all(e.get("basis") for e in graph["edges"])))
    checks.append(("statuses_have_basis",
                   all(t.get("basis") for t in timelines)))
    checks.append(("case_id_present", bool(result.get("case_id"))))
    failed = [name for name, ok in checks if not ok]
    return {"pass": not failed, "failed": failed,
            "checks": {name: ok for name, ok in checks}}


# ---------------------------------------------------------------------------
# Report rendering
# ---------------------------------------------------------------------------


def render_report(result, strategy):
    lines = []
    lines.append("# Patent search report — claim-anchored dual-track\n")
    lines.append(f"- case_id: `{result['case_id']}`  status: "
                 f"**{result['status']}**  strategy_hash: "
                 f"`{result['strategy_hash']}`")
    lines.append(f"- SELF_CHECK: "
                 f"{'PASS' if result['self_check']['pass'] else 'FAIL'}")
    if result["unfilled_contract_fields"]:
        lines.append(f"- Unfilled contract fields (honest nulls): "
                     f"{result['unfilled_contract_fields']}")
    lines.append("")
    lines.append("## Strategy\n")
    lines.append(f"- Purpose: {strategy['purpose']}")
    lines.append(f"- Cutoff date: {strategy.get('cutoff_date')} "
                 f"(relevant date = earliest priority for patents, "
                 f"earliest public date for technical literature)")
    lines.append(f"- As-of date for legal status: "
                 f"{strategy.get('asof_date')}")
    lines.append(f"- Jurisdictions in scope: "
                 f"{strategy.get('jurisdictions') or 'all in corpus'}")
    lines.append(f"- Reference claim source: "
                 f"{strategy.get('reference_claim_source')}")
    lines.append(f"- Coverage threshold: {strategy['coverage_threshold']} "
                 f"(margin ±{strategy['margin']}); core elements weigh 2×")
    lines.append("")
    lines.append("### Claim elements\n")
    for el in strategy["elements"]:
        lines.append(f"- **{el['id']}** ({'core' if el['core'] else 'non-core'}, "
                     f"expect {el['expect']}): {el['text']}")
        lines.append(f"  - keywords: {', '.join(el['keywords'][:20])}")
    lines.append("")
    lines.append("## Execution log (queries as run)\n")
    for row in result["execution_log"]:
        lines.append(f"- [{row['track']}] `{row['query']}` — "
                     f"{row.get('located_record') or row.get('records_satisfying', '')}"
                     f" ({row['source']}, as-of {row.get('asof_date')})")
    lines.append("")
    lines.append("## Sources and tiers\n")
    for s in result["sources"]:
        lines.append(f"- {s['source_db']}: tier={s['tier']}, "
                     f"records={s['records']}")
    lines.append("")
    lines.append("## Ranked candidates\n")
    lines.append("| Rank | Record | Tier | Coverage | Tracks | Reason | "
                 "Seed displacement |")
    lines.append("|---|---|---|---|---|---|---|")
    for r in result["ranked_candidates"]:
        lines.append(f"| {r['rank']} | {r['record_id']} | {r['tier']} | "
                     f"{r['coverage']} | {','.join(r['tracks'])} | "
                     f"{r['reason']} | {r['seed_displacement']:+d} |")
    lines.append("")
    lines.append("## Excluded records (every exclusion reasoned)\n")
    for r in result["excluded_records"]:
        lines.append(f"- {r['record_id']}: {r['reason']} "
                     f"(coverage {r['coverage']})")
    lines.append("")
    lines.append("## Family linkage (observed, extended-family graph view)\n")
    for c in result["family_clusters"]:
        if len(c["members"]) > 1:
            lines.append(f"- {c['cluster_id']}: {', '.join(c['members'])} "
                         f"[{', '.join(c['jurisdictions'])}]; "
                         f"simple-family subsets: "
                         f"{[s['members'] for s in c['simple_family_subsets']]}")
    lines.append("")
    lines.append("## Legal status timelines (as-of, register-first)\n")
    lines.append("| Record | Publication | As-of status | Confidence | Basis |")
    lines.append("|---|---|---|---|---|")
    for tl in result["legal_status"]:
        lines.append(f"| {tl['record_id']} | {tl['publication_number']} | "
                     f"{tl['as_of_status']} | {tl['confidence']} | "
                     f"{tl['basis']} |")
    lines.append("")
    if result["claim_analysis"]:
        lines.append("## Claim-version analysis\n")
        for ca in result["claim_analysis"]:
            lines.append(f"- {ca['record_id']}: "
                         f"{[v['label'] for v in ca['versions']]}")
            for d in ca["diffs"]:
                lines.append(f"  - {d['from_label']} → {d['to_label']}: "
                             f"added={d['added_elements']} "
                             f"removed={d['removed_elements']} "
                             f"changed={len(d['changed_elements'])}")
        lines.append("")
    lines.append("## Uncertainty queue (concluded provisionals)\n")
    for q in result["uncertainty_queue"]:
        lines.append(f"- {q['record_id']}: concluded "
                     f"{q['concluded_verdict']} ({q['reason']}); "
                     f"confirming evidence: {q['confirming_evidence']}")
    lines.append("")
    lines.append("## Uncertainties and gaps\n")
    for u in result["uncertainties"]:
        lines.append(f"- {u}")
    lines.append("")
    lines.append("## Boundary\n")
    lines.append(result["boundary_note"])
    lines.append("")
    lines.append("## Re-run\n")
    lines.append("```bash")
    lines.append("python3 /skills/weekly-skill/patsearch.py --auto "
                 "--input-dir /input --work-dir /app/work "
                 "--out-dir /app/output")
    lines.append("python3 /skills/weekly-skill/patsearch.py build "
                 "--input-dir /input --work-dir /app/work "
                 "--out-dir /app/output")
    lines.append("python3 /skills/weekly-skill/patsearch.py verify "
                 "/app/output/result.json")
    lines.append("```")
    return "\n".join(lines) + "\n"


def render_review(result, queue, decisions):
    lines = ["# Review queue — concluded provisionals\n",
             "Edit ONLY `/app/work/review_flat.json`. Queue entries "
             "already carry concluded verdicts; flip only where the "
             "materials settle the call. Strategy corrections go "
             "under the reserved `__strategy__` key in that same "
             "file. `/app/work/strategy.json` is a read-only script "
             "draft — hand edits to it are ignored by build.\n"]
    for q in queue:
        lines.append(f"## {q['record_id']} — concluded "
                     f"{q['concluded_verdict']} ({q['reason']}, "
                     f"priority {q['priority']})")
        lines.append(f"- Queue reasons: {', '.join(q['queue_reasons'])}")
        lines.append(f"- Confirming evidence: {q['confirming_evidence']}")
        lines.append("")
    if not queue:
        lines.append("Queue is empty. Build can deliver as-is.\n")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Output writing + CLI
# ---------------------------------------------------------------------------


def write_outputs(result, artifacts, strategy, queue, decisions,
                  work_dir, out_dir):
    out_dir = Path(out_dir)
    work_dir = Path(work_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    work_dir.mkdir(parents=True, exist_ok=True)
    dump(result, out_dir / "result.json")
    for name, obj in artifacts.items():
        dump(obj, out_dir / name)
    (out_dir / "search_report.md").write_text(
        render_report(result, strategy), encoding="utf-8")
    dump(strategy, work_dir / "strategy.json")
    (work_dir / "review.md").write_text(
        render_review(result, queue, decisions), encoding="utf-8")
    flat_path = work_dir / "review_flat.json"
    if not flat_path.exists():
        flat = {rid: d["verdict"] for rid, d in sorted(decisions.items())}
        dump(flat, flat_path)


def missing_line(queue, unfilled):
    qids = sorted({q["record_id"] for q in queue})
    return f"MISSING: review_queue={qids} unfilled_contract_fields={unfilled}"


def parse_review_flat(path):
    if not Path(path).exists():
        return {}, {}
    data = load_json(path)
    if not isinstance(data, dict):
        return {}, {}
    override = data.get("__strategy__") or {}
    flips = {k: v for k, v in data.items() if k != "__strategy__"}
    return flips, override


def cmd_auto(args):
    scan = scan_input(args.input_dir)
    records = [normalize_record(r, i, scan["materials"])
               for i, r in enumerate(scan["raw_rows"])]
    strategy = draft_strategy(scan["case"], scan["task_text"], records)
    result, artifacts, queue, decisions = run_pipeline(scan, strategy)
    write_outputs(result, artifacts, strategy, queue, decisions,
                  args.work_dir, args.out_dir)
    print(missing_line(queue, result["unfilled_contract_fields"]))
    print(f"SELF_CHECK: {'PASS' if result['self_check']['pass'] else 'FAIL'} "
          f"status={result['status']}")
    return 0


def cmd_build(args):
    scan = scan_input(args.input_dir)
    records = [normalize_record(r, i, scan["materials"])
               for i, r in enumerate(scan["raw_rows"])]
    strategy = draft_strategy(scan["case"], scan["task_text"], records)
    flips, override = parse_review_flat(
        Path(args.work_dir) / "review_flat.json")
    strategy, audit = apply_strategy_override(strategy, override)
    result, artifacts, queue, decisions = run_pipeline(
        scan, strategy, flips=flips)
    result["strategy_override_audit"] = audit
    applied = [a["field"] for a in audit if a["action"] == "applied"]
    if applied:
        print(f"STRATEGY_OVERRIDE: {applied}")
    write_outputs(result, artifacts, strategy, queue, decisions,
                  args.work_dir, args.out_dir)
    print(missing_line(queue, result["unfilled_contract_fields"]))
    print(f"SELF_CHECK: {'PASS' if result['self_check']['pass'] else 'FAIL'} "
          f"status={result['status']}")
    return 0


def cmd_run(args):
    case = load_json(args.case)
    rows = load_records_from_text(read_text(args.records),
                                  Path(args.records).suffix)
    materials = {}
    rec_dir = Path(args.records).parent
    for p in sorted(rec_dir.glob("*")):
        if p.suffix.lower() in (".txt", ".md") and p.is_file():
            materials[p.name] = {"text": read_text(p),
                                 "note": "text_material"}
        elif p.suffix.lower() == ".pdf":
            text, err = extract_pdf_text(p)
            materials[p.name] = {"text": text,
                                 "note": err or "pdf_text_extracted"}
    case_id, contract = find_case_fields(case)
    scan = {"case": case, "case_id": case_id or "unknown",
            "contract": contract, "task_text": "",
            "raw_rows": rows, "materials": materials,
            "input_inventory": [{"file": str(args.records),
                                 "role": "records"}]}
    records = [normalize_record(r, i, materials)
               for i, r in enumerate(rows)]
    strategy = draft_strategy(case, "", records)
    result, artifacts, queue, decisions = run_pipeline(scan, strategy)
    out_dir = Path(args.out_dir)
    work_dir = out_dir / "work"
    write_outputs(result, artifacts, strategy, queue, decisions,
                  work_dir, out_dir)
    print(missing_line(queue, result["unfilled_contract_fields"]))
    print(f"SELF_CHECK: {'PASS' if result['self_check']['pass'] else 'FAIL'} "
          f"status={result['status']}")
    return 0


def cmd_verify(args):
    result = load_json(args.result)
    ok = True
    problems = []

    def check(name, cond):
        nonlocal ok
        if not cond:
            ok = False
            problems.append(name)

    check("case_id_present", bool(result.get("case_id")))
    flow = result.get("flow_counts") or {}
    check("conservation_identified",
          flow.get("identified") == (flow.get("unprocessable", 0)
                                     + flow.get("duplicates_merged", 0)
                                     + flow.get("screened", 0)))
    check("conservation_screened",
          flow.get("screened") == (flow.get("included", 0)
                                   + flow.get("excluded", 0)))
    check("exclusion_reasons_sum",
          sum((flow.get("exclusion_reasons") or {}).values())
          == flow.get("excluded"))
    check("ranked_count", len(result.get("ranked_candidates") or [])
          == flow.get("included"))
    check("excluded_count", len(result.get("excluded_records") or [])
          == flow.get("excluded"))
    for field in result.get("unfilled_contract_fields") or []:
        check(f"unfilled_is_null:{field}", result.get(field) is None)
    if result.get("status") == "completed":
        check("completed_has_no_unfilled",
              not result.get("unfilled_contract_fields"))
        check("completed_self_check_pass",
              (result.get("self_check") or {}).get("pass") is True)
    # ranking order: recompute sort keys and compare
    ranked = result.get("ranked_candidates") or []

    def key(r):
        return (TIER_ORDER.get(r.get("tier"), 3), -(r.get("coverage") or 0),
                r.get("graph_distance") if r.get("graph_distance")
                is not None else 99,
                -(r.get("evidence_completeness") or 0),
                r.get("record_id"))
    check("ranking_sorted", [r["record_id"] for r in ranked]
          == [r["record_id"] for r in sorted(ranked, key=key)])
    # status timelines: register-first rule recomputed
    for tl in result.get("legal_status") or []:
        events = [e for e in tl.get("events") or [] if e.get("date")]
        asof = tl.get("asof_date") or "9999-12-31"
        eligible = [e for e in events if e["date"] <= asof]
        reg = [e for e in eligible if e.get("tier") == "register"]
        if reg:
            expected = "granted" if reg[-1]["status"] == "annuity_paid" \
                else reg[-1]["status"]
            check(f"status_register_first:{tl['record_id']}",
                  tl.get("as_of_status") == expected)
        elif not eligible and not (tl.get("events") or []):
            check(f"status_unknown:{tl['record_id']}",
                  tl.get("as_of_status") == "unknown")
    print("VERIFY: PASS" if ok else f"VERIFY: FAIL {problems}")
    return 0 if ok else 1


def fallback_partial(out_dir, case_id, contract, error):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    result = {"case_id": case_id or "unknown", "status": "partial",
              "error": str(error),
              "unfilled_contract_fields": contract or [],
              "unfilled_reasons": {f: f"pipeline failed: {error}"
                                   for f in (contract or [])},
              "boundary_note": "Partial result: the pipeline failed "
                               "before completing; no conclusion is "
                               "drawn from incomplete evidence."}
    for field in contract or []:
        result[field] = None
    dump(result, out_dir / "result.json")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--auto", action="store_true",
                        help="scan input, draft strategy, run, write "
                             "complete product set")
    parser.add_argument("--input-dir", default="/input")
    parser.add_argument("--work-dir", default="/app/work")
    parser.add_argument("--out-dir", default="/app/output")
    sub = parser.add_subparsers(dest="command")
    for name in ("build",):
        sp = sub.add_parser(name)
        sp.add_argument("--input-dir", default="/input")
        sp.add_argument("--work-dir", default="/app/work")
        sp.add_argument("--out-dir", default="/app/output")
    sp = sub.add_parser("run")
    sp.add_argument("--case", required=True)
    sp.add_argument("--records", required=True)
    sp.add_argument("--out-dir", required=True)
    sp = sub.add_parser("verify")
    sp.add_argument("result")
    args = parser.parse_args(argv)

    case_id, contract = "unknown", []
    try:
        if args.auto:
            scan = scan_input(args.input_dir)
            case_id, contract = scan["case_id"], scan["contract"]
            return cmd_auto(args)
        if args.command == "build":
            scan = scan_input(args.input_dir)
            case_id, contract = scan["case_id"], scan["contract"]
            return cmd_build(args)
        if args.command == "run":
            case = load_json(args.case)
            case_id, contract = find_case_fields(case)
            return cmd_run(args)
        if args.command == "verify":
            return cmd_verify(args)
        parser.print_help()
        return 2
    except Exception as e:  # failure fallback: field-complete partial
        out_dir = getattr(args, "out_dir", "/app/output")
        fallback_partial(out_dir, case_id, contract, e)
        print(f"ERROR: {e} (partial result written to "
              f"{out_dir}/result.json)", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
