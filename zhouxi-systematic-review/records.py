"""records.py — ingest, normalise and deduplicate candidate records.

Part of the eligibility-as-code systematic review skill
(zhouxi-systematic-review). Standard library only.

Responsibilities:
  * discover candidate-record files under the input directory
    (JSON / JSONL / CSV / TSV, English or Chinese headers);
  * normalise every row into one record schema, counting rows that
    cannot be processed instead of crashing or silently dropping;
  * flag UTF-8 mojibake (text that was decoded with the wrong codec
    and re-encoded, e.g. "cafÃ©") without ever emitting illegal bytes;
  * deduplicate by bibliographic fingerprint: canonical DOI first,
    then title-token Jaccard + first-author surname + year window,
    which merges preprint/journal pairs and punctuation variants.

Conservation contract (checked again by contract.verify):
    identified == unprocessable + duplicates_removed + screened
"""
import csv
import json
import os
import re

# ---------------------------------------------------------------- schema

FIELD_ALIASES = {
    "id": ["id", "record_id", "uid", "编号", "记录编号", "文献编号"],
    "title": ["title", "标题", "题名", "文献标题"],
    "abstract": ["abstract", "摘要", "abstract_text"],
    "authors": ["authors", "author", "作者"],
    "year": ["year", "年份", "发表年份", "publication_year"],
    "doi": ["doi", "DOI"],
    "type": ["type", "publication_type", "文献类型", "类型", "study_type"],
    "language": ["language", "语言", "lang"],
    "source": ["source", "database", "来源", "数据库", "journal", "期刊"],
    "full_text": ["full_text", "fulltext", "全文", "body"],
    "methods": ["methods", "方法", "methods_text"],
    "results": ["results", "结果", "results_text", "findings"],
    "keywords": ["keywords", "关键词", "keyword"],
}

TEXT_FIELDS = ["title", "abstract", "full_text", "methods", "results", "keywords"]

_MOJIBAKE_HINTS = ("Ã", "Â", "â€", "æ", "çš", "ï¼", "ã€")


def looks_like_mojibake(text):
    """True when text carries the classic UTF-8-read-as-Latin1 scars.

    The sample data expresses encoding damage as mojibake strings
    (valid UTF-8 text), never as illegal bytes, so detection is a
    pure text test: a high density of the scar characters relative
    to length.
    """
    if not text:
        return False
    hits = sum(text.count(h) for h in _MOJIBAKE_HINTS)
    return hits >= 2 and hits / max(len(text), 1) > 0.01


def _norm_key(k):
    return str(k).strip().lower().replace(" ", "_")


def _pick(row, aliases):
    lowered = {_norm_key(k): v for k, v in row.items()}
    for a in aliases:
        v = lowered.get(_norm_key(a))
        if v is not None and str(v).strip() != "":
            return v
    return None


def _as_year(v):
    if v is None:
        return None
    m = re.search(r"(19|20)\d{2}", str(v))
    return int(m.group(0)) if m else None


def _as_authors(v):
    if v is None:
        return []
    if isinstance(v, list):
        return [str(x).strip() for x in v if str(x).strip()]
    parts = re.split(r"[;；,，、]|\band\b", str(v))
    return [p.strip() for p in parts if p.strip()]


def normalise_row(row, fallback_id):
    """Return (record_dict, problem_or_None)."""
    if not isinstance(row, dict):
        return None, "row_not_object"
    rec = {}
    for field, aliases in FIELD_ALIASES.items():
        rec[field] = _pick(row, aliases)
    rec["id"] = str(rec["id"]).strip() if rec["id"] else fallback_id
    rec["title"] = str(rec["title"]).strip() if rec["title"] else ""
    for f in TEXT_FIELDS:
        rec[f] = str(rec[f]).strip() if rec.get(f) else ""
    rec["authors"] = _as_authors(rec["authors"])
    rec["year"] = _as_year(rec["year"])
    rec["doi"] = str(rec["doi"]).strip() if rec["doi"] else ""
    rec["type"] = str(rec["type"]).strip() if rec["type"] else ""
    rec["language"] = str(rec["language"]).strip() if rec["language"] else ""
    rec["source"] = str(rec["source"]).strip() if rec["source"] else ""
    rec["encoding_damage"] = any(looks_like_mojibake(rec[f]) for f in TEXT_FIELDS)
    if not rec["title"]:
        return None, "missing_title"
    return rec, None


# ---------------------------------------------------------------- ingest

def _rows_from_json_text(text):
    data = json.loads(text)
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for key in ("records", "candidates", "items", "papers", "studies", "文献"):
            if isinstance(data.get(key), list):
                return data[key]
        return [data]
    return []


def _rows_from_jsonl(text):
    rows = []
    for line in text.splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


def _rows_from_delimited(text, delimiter):
    reader = csv.DictReader(text.splitlines(), delimiter=delimiter)
    return [dict(r) for r in reader]


def discover_record_files(input_dir, case):
    """Find candidate record sources: files in input_dir + embedded lists."""
    sources = []  # (label, rows)
    embedded = []
    if isinstance(case, dict):
        for key in ("records", "candidates", "candidate_records", "papers", "studies"):
            if isinstance(case.get(key), list) and case[key]:
                embedded = case[key]
                break
    if embedded:
        sources.append(("case.json:embedded", embedded))
    skip = {"case.json", "task.md"}
    if os.path.isdir(input_dir):
        for name in sorted(os.listdir(input_dir)):
            if name in skip:
                continue
            path = os.path.join(input_dir, name)
            if not os.path.isfile(path):
                continue
            low = name.lower()
            try:
                with open(path, encoding="utf-8", errors="strict") as fh:
                    text = fh.read()
            except (OSError, UnicodeDecodeError):
                continue
            try:
                if low.endswith(".jsonl") or low.endswith(".ndjson"):
                    rows = _rows_from_jsonl(text)
                elif low.endswith(".json"):
                    rows = _rows_from_json_text(text)
                elif low.endswith(".csv"):
                    rows = _rows_from_delimited(text, ",")
                elif low.endswith(".tsv"):
                    rows = _rows_from_delimited(text, "\t")
                else:
                    continue
            except (json.JSONDecodeError, csv.Error):
                continue
            if rows:
                sources.append((name, rows))
    return sources


def ingest(input_dir, case):
    """Return (records, ingest_report).

    ingest_report counts every identified row exactly once:
    identified == unprocessable + usable.
    """
    records = []
    problems = []
    seen_ids = {}
    identified = 0
    sources = discover_record_files(input_dir, case)
    for label, rows in sources:
        for i, row in enumerate(rows):
            identified += 1
            rec, problem = normalise_row(row, f"{label}#{i + 1}")
            if problem:
                problems.append({"source": label, "row": i + 1, "problem": problem})
                continue
            if rec["id"] in seen_ids:
                problems.append({"source": label, "row": i + 1,
                                 "problem": f"duplicate_id:{rec['id']}"})
                continue
            seen_ids[rec["id"]] = True
            rec["ingest_source"] = label
            records.append(rec)
    report = {
        "identified": identified,
        "unprocessable": len(problems),
        "usable": len(records),
        "problems": problems,
        "sources": [s for s, _ in sources],
    }
    return records, report


# ---------------------------------------------------------------- dedup

def canonical_doi(doi):
    if not doi:
        return ""
    d = doi.strip().lower()
    d = re.sub(r"^(https?://)?(dx\.)?doi\.org/", "", d)
    d = re.sub(r"^doi:\s*", "", d)
    return d.strip().strip(".")


def title_tokens(title):
    t = title.lower()
    latin = re.findall(r"[a-z0-9]+", t)
    cjk = re.findall(r"[一-鿿]", t)
    bigrams = ["".join(p) for p in zip(cjk, cjk[1:])]
    return set(latin) | set(bigrams)


def first_author_surname(authors):
    if not authors:
        return ""
    a = authors[0].strip()
    if re.search(r"[一-鿿]", a):
        return a[:1]
    parts = re.split(r"[\s,]+", a)
    parts = [p for p in parts if p]
    if not parts:
        return ""
    # "Smith, J." -> Smith ; "J. Smith" -> Smith
    if "," in a:
        return parts[0].lower()
    return parts[-1].lower()


def _same_study(a, b):
    da, db = canonical_doi(a["doi"]), canonical_doi(b["doi"])
    if da and db and da == db:
        return "doi_exact"
    ta, tb = title_tokens(a["title"]), title_tokens(b["title"])
    if not ta or not tb:
        return None
    jacc = len(ta & tb) / len(ta | tb)
    if jacc < 0.88:
        return None
    sa, sb = first_author_surname(a["authors"]), first_author_surname(b["authors"])
    if sa and sb and sa != sb:
        return None
    ya, yb = a["year"], b["year"]
    if ya and yb and abs(ya - yb) > 1:
        return None
    return f"title_jaccard_{jacc:.2f}"


_TYPE_RANK = {"journal": 3, "article": 3, "conference": 2, "preprint": 1, "": 0}


def _representative_rank(rec):
    t = rec["type"].lower()
    rank = 0
    for k, v in _TYPE_RANK.items():
        if k and k in t:
            rank = max(rank, v)
    meta = sum(1 for f in ("abstract", "doi", "year", "authors", "full_text")
               if rec.get(f))
    return (rank, meta, len(rec["abstract"]))


def deduplicate(records):
    """Cluster duplicates; return (kept, clusters, duplicates_removed).

    kept: representative record per cluster (original order preserved).
    clusters: list of {representative, members, match_basis} for size>1.
    """
    n = len(records)
    parent = list(range(n))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(x, y):
        rx, ry = find(x), find(y)
        if rx != ry:
            parent[max(rx, ry)] = min(rx, ry)

    basis = {}
    for i in range(n):
        for j in range(i + 1, n):
            why = _same_study(records[i], records[j])
            if why:
                union(i, j)
                basis[(i, j)] = why
    groups = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(i)
    kept = []
    clusters = []
    removed = 0
    for root in sorted(groups, key=lambda r: min(groups[r])):
        members = sorted(groups[root])
        rep_i = max(members, key=lambda i: _representative_rank(records[i]))
        rep = dict(records[rep_i])
        member_ids = [records[i]["id"] for i in members]
        rep["cluster_members"] = member_ids
        rep["cluster_size"] = len(members)
        kept.append(rep)
        if len(members) > 1:
            removed += len(members) - 1
            whys = sorted({basis[(i, j)] for (i, j) in basis
                           if i in members and j in members})
            clusters.append({
                "representative": records[rep_i]["id"],
                "members": member_ids,
                "match_basis": whys,
                "note": "one evidence unit; all reports listed, representative screened",
            })
    return kept, clusters, removed
