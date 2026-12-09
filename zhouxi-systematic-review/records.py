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
import io
import json
import os
import re

# ---------------------------------------------------------------- schema

FIELD_ALIASES = {
    "id": ["id", "record_id", "uid", "编号", "记录编号", "文献编号"],
    "title": ["title", "标题", "题名", "文献标题", "paper_title",
              "article_title", "题目", "文献题名"],
    "abstract": ["abstract", "摘要", "abstract_text", "summary",
                 "摘要文本", "内容摘要"],
    "authors": ["authors", "author", "作者", "author_names", "作者姓名"],
    "year": ["year", "年份", "发表年份", "publication_year",
             "publication_date", "pub_year", "出版年份", "发表时间", "date"],
    "doi": ["doi", "DOI"],
    "type": ["type", "publication_type", "文献类型", "类型", "study_type",
             "doc_type", "article_type", "研究类型"],
    "language": ["language", "语言", "lang", "语种"],
    "source": ["source", "database", "来源", "数据库", "journal", "期刊",
               "期刊名称"],
    "full_text": ["full_text", "fulltext", "全文", "body", "text", "content",
                  "正文", "全文文本", "全文内容", "pdf_text", "body_text",
                  "excerpt"],
    "methods": ["methods", "方法", "methods_text"],
    "results": ["results", "结果", "results_text", "findings", "研究结果",
                "结果文本"],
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

_LIST_KEYS = ("records", "candidates", "items", "papers", "studies", "文献",
              "articles", "literature", "data", "候选文献", "candidate_papers",
              "candidate_records", "文献列表")


def _list_of_records(value):
    return (isinstance(value, list) and bool(value)
            and all(isinstance(v, dict) for v in value))


def _rows_from_json_text(text):
    data = json.loads(text)
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for key in _LIST_KEYS:
            if isinstance(data.get(key), list):
                return data[key]
        # generic fallback: any list-of-objects value is the record list
        for value in data.values():
            if _list_of_records(value):
                return value
        return [data]
    return []


def _rows_from_jsonl(text):
    rows = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            # one damaged line must not kill the whole export: keep
            # it as a non-object row so ingest counts it
            # unprocessable and names it, other lines survive
            rows.append(line)
    return rows


def _rows_from_delimited(text, delimiter=None):
    if delimiter is None:
        first = text.splitlines()[0] if text.splitlines() else ""
        delimiter = max((",", ";", "\t"), key=first.count)
    # StringIO, not splitlines(): quoted abstracts legitimately
    # contain embedded newlines, which splitlines() destroys
    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    return [dict(r) for r in reader]


# Tagged bibliographic exports (RIS from EndNote/Zotero, NBIB from
# PubMed) are how multi-database searches actually arrive. Ignoring
# them silently shrank a mixed-database corpus to whichever source
# happened to export JSON/CSV.
_TAG_MAP = {
    "TI": "title", "T1": "title", "AB": "abstract", "N2": "abstract",
    "AU": "authors", "A1": "authors", "PY": "year", "Y1": "year",
    "DP": "year", "DO": "doi", "DI": "doi", "ID": "id", "PMID": "id",
    "TY": "type", "PT": "type", "LA": "language", "JO": "source",
    "JF": "source", "TA": "source", "KW": "keywords",
}
_TAG_RE = re.compile(r"^([A-Z][A-Z0-9]{1,3})\s*-\s?(.*)$")


def _rows_from_tagged(text):
    rows = []
    cur = None
    last_key = None
    for line in text.splitlines():
        m = _TAG_RE.match(line)
        if m and (m.group(1) in _TAG_MAP or m.group(1) in ("ER", "TY")):
            tag, val = m.group(1), m.group(2).strip()
            if tag == "TY" and cur is not None and cur.get("title"):
                rows.append(cur)
                cur = None
            if cur is None:
                cur = {}
            if tag == "ER":
                if cur.get("title"):
                    rows.append(cur)
                cur = None
                last_key = None
                continue
            key = _TAG_MAP.get(tag)
            if key:
                if key == "authors":
                    cur.setdefault("authors", []).append(val)
                elif key == "doi":
                    cur[key] = re.sub(r"\s*\[doi\]\s*$", "", val, flags=re.I)
                elif key == "year":
                    ym = re.search(r"(?:19|20)\d{2}", val)
                    cur[key] = ym.group(0) if ym else val
                elif cur.get(key):
                    cur[key] = cur[key] + " " + val
                else:
                    cur[key] = val
                last_key = key
            else:
                last_key = None
        elif cur is not None and last_key and line.strip():
            # continuation line of a wrapped abstract/title
            if last_key == "authors":
                cur["authors"][-1] += " " + line.strip()
            else:
                cur[last_key] = (cur.get(last_key, "") + " "
                                 + line.strip()).strip()
    if cur is not None and cur.get("title"):
        rows.append(cur)
    return rows


def _rows_from_bibtex(text):
    rows = []
    for m in re.finditer(r"@(\w+)\s*\{\s*([^,]+),", text):
        start = m.end()
        depth = 1
        i = start
        while i < len(text) and depth:
            if text[i] == "{":
                depth += 1
            elif text[i] == "}":
                depth -= 1
            i += 1
        body = text[start:i - 1]
        row = {"id": m.group(2).strip(), "type": m.group(1)}
        for fm in re.finditer(r"(\w+)\s*=\s*(\{[^{}]*\}|\"[^\"]*\"|[^,]+)",
                              body, re.S):
            key = fm.group(1).lower()
            val = fm.group(2).strip().strip("{}").strip('"').strip()
            val = re.sub(r"\s+", " ", val)
            if key == "author":
                row["authors"] = [a.strip() for a in
                                  re.split(r"\s+and\s+", val) if a.strip()]
            elif key in ("title", "abstract", "year", "doi", "journal",
                         "language"):
                row[{"journal": "source"}.get(key, key)] = val
        if row.get("title"):
            rows.append(row)
    return rows


def _read_text(path):
    """Read a text file tolerating BOM and GBK-family encodings.

    Chinese research corpora are commonly exported as GBK/GB18030 CSV
    or UTF-8-with-BOM; strict UTF-8 reading silently dropped such
    files wholesale. Returns None only when no codec can read it.
    """
    try:
        with open(path, "rb") as fh:
            raw = fh.read()
    except OSError:
        return None
    for codec in ("utf-8-sig", "gb18030"):
        try:
            return raw.decode(codec)
        except UnicodeDecodeError:
            continue
    return None


def discover_record_files(input_dir, case):
    """Find candidate record sources: files under input_dir + embedded.

    Returns (sources, unreadable_files). Discovery is recursive (cases
    may nest literature in a subdirectory). A file that cannot be
    decoded or parsed is NAMED in unreadable_files, never silently
    skipped — silent file loss would shrink the corpus invisibly.
    """
    sources = []  # (label, rows)
    unreadable = []
    embedded = []
    if isinstance(case, dict):
        for key in _LIST_KEYS:
            if isinstance(case.get(key), list) and case[key]:
                embedded = case[key]
                break
        if not embedded:
            for value in case.values():
                if _list_of_records(value):
                    embedded = value
                    break
    if embedded:
        sources.append(("case.json:embedded", embedded))
    skip = {"case.json", "task.md"}
    if os.path.isdir(input_dir):
        paths = []
        for root, dirs, files in os.walk(input_dir):
            dirs.sort()
            for name in sorted(files):
                paths.append(os.path.join(root, name))
        for path in sorted(paths):
            name = os.path.basename(path)
            if name in skip:
                continue
            low = name.lower()
            if not low.endswith((".jsonl", ".ndjson", ".json", ".csv", ".tsv",
                                 ".ris", ".bib", ".nbib", ".txt")):
                continue
            label = os.path.relpath(path, input_dir)
            text = _read_text(path)
            if text is None:
                unreadable.append(label)
                continue
            try:
                if low.endswith(".jsonl") or low.endswith(".ndjson"):
                    rows = _rows_from_jsonl(text)
                elif low.endswith(".json"):
                    rows = _rows_from_json_text(text)
                elif low.endswith(".bib"):
                    rows = _rows_from_bibtex(text)
                elif low.endswith((".ris", ".nbib")):
                    rows = _rows_from_tagged(text)
                elif low.endswith(".txt"):
                    # a .txt counts as a record source only when it
                    # carries tagged-export or BibTeX structure;
                    # free-text notes stay out of the corpus
                    if re.search(r"^TY\s*-", text, re.M) or \
                            re.search(r"^PMID\s*-", text, re.M):
                        rows = _rows_from_tagged(text)
                    elif re.search(r"@\w+\s*\{", text):
                        rows = _rows_from_bibtex(text)
                    else:
                        continue
                else:
                    rows = _rows_from_delimited(text)
            except (json.JSONDecodeError, csv.Error):
                unreadable.append(label)
                continue
            if rows:
                sources.append((label, rows))
    return sources, unreadable


def ingest(input_dir, case):
    """Return (records, ingest_report).

    ingest_report counts every identified row exactly once:
    identified == unprocessable + usable.
    """
    records = []
    problems = []
    seen_ids = {}
    identified = 0
    sources, unreadable_files = discover_record_files(input_dir, case)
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
        "unreadable_files": unreadable_files,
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
    if da and db and da != db:
        # Two journal articles carrying DIFFERENT DOIs are distinct
        # reports even when titles are near-identical (e.g. same team,
        # different city). Title merging stays allowed for
        # preprint/journal pairs, whose DOIs legitimately differ.
        if _representative_rank(a)[0] >= 3 and _representative_rank(b)[0] >= 3:
            return None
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
