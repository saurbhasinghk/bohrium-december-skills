"""fedgraph.py — heterogeneous ingest + record normalization + identity graph.

Part of the zhouxi multi-database federation skill. Standard library only.

Ingest sniffers accept the payload shapes real multi-source work produces:
Crossref/OpenAlex/Europe PMC/PubMed-style JSON, JSONL, CSV/TSV exports
(English or Chinese headers), RIS exports, and BibTeX files. Every record
is normalized onto one canonical schema while its raw provenance (source,
file, raw id, raw field names) is preserved.

Identity resolution is graph-based, not rule-ordered: records are nodes,
identity assertions (shared DOI / PMID / arXiv id / title fingerprint +
author) are weighted edges, and vetoes (different first authors, implausible
year spread) block edges that would falsely merge distinct works. Clusters
are connected components; every edge and every veto is written to an audit
trail with its reason.
"""
import csv
import io
import json
import re
import unicodedata

# --------------------------------------------------------------------------
# text helpers
# --------------------------------------------------------------------------

def fold_text(s):
    """Unicode-fold for matching keys: strip accents, lowercase, punct->space."""
    if not s:
        return ""
    s = unicodedata.normalize("NFKD", str(s))
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.lower()
    s = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def title_shingles(title_key, n=3):
    toks = title_key.split()
    if len(toks) < n:
        return {" ".join(toks)} if toks else set()
    return {" ".join(toks[i:i + n]) for i in range(len(toks) - n + 1)}


def jaccard(a, b):
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


_MOJIBAKE_RE = re.compile(r"(Ã[\x80-\xbf]|â€|æ[\x80-\xbf]|ç[\x80-\xbf]|ï¿½|�)")


def detect_mojibake(s):
    if not s:
        return False
    return bool(_MOJIBAKE_RE.search(str(s)))


def repair_mojibake(s):
    """Best-effort UTF-8 mojibake repair; returns (text, repaired?)."""
    if not s or not detect_mojibake(s):
        return s, False
    try:
        fixed = str(s).encode("latin-1").decode("utf-8")
        if fixed and not detect_mojibake(fixed):
            return fixed, True
    except (UnicodeEncodeError, UnicodeDecodeError):
        pass
    return s, False


# --------------------------------------------------------------------------
# identifier + author normalization
# --------------------------------------------------------------------------

def norm_doi(v):
    if not v:
        return None
    s = str(v).strip().lower()
    s = re.sub(r"^(https?://(dx\.)?doi\.org/|doi:\s*)", "", s)
    s = s.strip().rstrip(".,;")
    return s or None


def norm_arxiv(v):
    if not v:
        return None
    s = str(v).strip().lower()
    s = re.sub(r"^(arxiv:\s*|https?://arxiv\.org/abs/)", "", s)
    s = re.sub(r"v\d+$", "", s)
    return s or None


def parse_authors(raw):
    """Parse many author shapes into [{surname, initials, full}]."""
    out = []
    if raw is None:
        return out
    items = []
    if isinstance(raw, str):
        items = [p.strip() for p in re.split(r";|\band\b|,(?=\s*[A-Z][a-z])", raw) if p.strip()]
        # comma-separated "Surname I., Surname I." needs smarter split
        if len(items) == 1 and raw.count(",") >= 1 and re.search(r"\b[A-Z]\.", raw):
            items = [p.strip() for p in re.split(r",\s*(?=[A-Z][a-zA-Z\-']+\s+[A-Z]\.)", raw) if p.strip()]
    elif isinstance(raw, list):
        items = raw
    for it in items:
        if isinstance(it, dict):
            surname = it.get("family") or it.get("surname") or it.get("last") or it.get("lastName") or ""
            given = it.get("given") or it.get("fore") or it.get("first") or it.get("firstName") or ""
            if not surname and it.get("name"):
                surname, given = _split_name(str(it["name"]))
            if not surname and it.get("author"):
                surname, given = _split_name(str(it["author"]))
            if not surname:
                continue
            initials = "".join(w[0].upper() for w in re.split(r"[\s\-\.]+", str(given)) if w)
            out.append({"surname": str(surname).strip(), "initials": initials,
                        "full": (str(given).strip() + " " + str(surname).strip()).strip()})
        elif isinstance(it, str) and it.strip():
            surname, given = _split_name(it.strip())
            initials = "".join(w[0].upper() for w in re.split(r"[\s\-\.]+", given) if w)
            out.append({"surname": surname, "initials": initials,
                        "full": (given + " " + surname).strip()})
    return out


def _split_name(name):
    name = name.strip().strip(",")
    if "," in name:  # "Surname, Given"
        last, fore = name.split(",", 1)
        return last.strip(), fore.strip()
    parts = name.split()
    if not parts:
        return "", ""
    if len(parts) == 1:
        return parts[0], ""
    # trailing initials form: "Wright EE" / "Beck D."
    if re.fullmatch(r"[A-Z]\.?([A-Z]\.?)*", parts[-1]) and len(parts) >= 2:
        return " ".join(parts[:-1]), parts[-1]
    return parts[-1], " ".join(parts[:-1])


def first_author_key(authors):
    if not authors:
        return ""
    a = authors[0]
    return fold_text(a.get("surname", "")) + "|" + (a.get("initials", "")[:1].upper())


def extract_year(*vals):
    for v in vals:
        if v is None:
            continue
        if isinstance(v, (list, tuple)):
            for x in v:
                y = extract_year(x)
                if y:
                    return y
            continue
        if isinstance(v, dict):
            for k in ("date-parts", "year", "date", "issued", "published"):
                if k in v:
                    y = extract_year(v[k])
                    if y:
                        return y
            continue
        m = re.search(r"(19|20)\d{2}", str(v))
        if m:
            return int(m.group(0))
    return None


TYPE_MAP = {
    "journal-article": "article", "journal article": "article", "article": "article",
    "ar": "article", "review": "review", "re": "review", "systematic review": "review",
    "meta-analysis": "review", "proceedings-article": "conference", "cp": "conference",
    "conference": "conference", "conference paper": "conference",
    "posted-content": "preprint", "preprint": "preprint", "preprint server": "preprint",
    "book-chapter": "chapter", "editorial": "editorial", "ed": "editorial",
    "letter": "letter", "dataset": "dataset", "dissertation": "thesis",
}


def norm_type(v, source=""):
    if not v:
        return None
    s = str(v).strip().lower()
    if s in TYPE_MAP:
        return TYPE_MAP[s]
    if "arxiv" in str(source).lower() or "medrxiv" in s or "biorxiv" in s:
        return "preprint"
    return s


# --------------------------------------------------------------------------
# ingest sniffers
# --------------------------------------------------------------------------

def _first(d, *keys):
    for k in keys:
        if isinstance(d, dict) and d.get(k) not in (None, "", []):
            return d[k]
    return None


def _unwrap_json(payload):
    """Return (record_dicts, shape_name) for known API payload shapes."""
    if isinstance(payload, list):
        return [x for x in payload if isinstance(x, dict)], "json-list"
    if isinstance(payload, dict):
        msg = payload.get("message")
        if isinstance(msg, dict) and isinstance(msg.get("items"), list):
            return msg["items"], "crossref"
        if isinstance(payload.get("items"), list):
            return payload["items"], "items"
        if isinstance(payload.get("results"), list):
            return payload["results"], "results"
        rl = payload.get("resultList")
        if isinstance(rl, dict) and isinstance(rl.get("result"), list):
            return rl["result"], "europepmc"
        for k in ("records", "data", "hits", "papers", "documents"):
            if isinstance(payload.get(k), list):
                return [x for x in payload[k] if isinstance(x, dict)], k
        if any(k in payload for k in ("title", "DOI", "doi", "display_name")):
            return [payload], "single"
    return [], "unknown"


def records_from_json_text(text, source, ref):
    payload = json.loads(text)
    rows, shape = _unwrap_json(payload)
    out = []
    for i, r in enumerate(rows):
        rr = dict(r)
        rr["_source"] = _first(rr, "source", "database", "Source", "Database") or source
        rr["_ref"] = "%s#%d" % (ref, i)
        rr["_shape"] = shape
        out.append(rr)
    return out


def records_from_jsonl_text(text, source, ref):
    out = []
    for i, line in enumerate(text.splitlines()):
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(r, dict):
            rr = dict(r)
            rr["_source"] = _first(rr, "source", "database") or source
            rr["_ref"] = "%s#%d" % (ref, i)
            rr["_shape"] = "jsonl"
            out.append(rr)
    return out


CSV_ALIASES = {
    "title": ("title", "标题", "篇名", "dc:title", "display_name", "article title"),
    "authors": ("authors", "author", "作者", "authorstring", "creators"),
    "journal": ("journal", "source title", "期刊", "container-title", "source", "venue", "刊名"),
    "year": ("year", "publication year", "年份", "pubyear", "coverdate", "发表年"),
    "doi": ("doi", "prism:doi", "digital object identifier"),
    "pmid": ("pmid", "pubmed id"),
    "abstract": ("abstract", "摘要", "description", "dc:description"),
    "type": ("type", "document type", "文献类型", "subtype", "pubtype"),
    "volume": ("volume", "卷"),
    "pages": ("pages", "page range", "页码", "prism:pageRange"),
    "id": ("id", "eid", "record id", "编号", "accession number"),
}


def records_from_delimited_text(text, source, ref):
    sample = text[:4096]
    delim = "\t" if sample.count("\t") > sample.count(",") else ","
    reader = csv.DictReader(io.StringIO(text), delimiter=delim)
    if not reader.fieldnames:
        return []
    lower = {str(f).strip().lower(): f for f in reader.fieldnames}
    colmap = {}
    for canon, aliases in CSV_ALIASES.items():
        for a in aliases:
            if a.lower() in lower:
                colmap[canon] = lower[a.lower()]
                break
    out = []
    for i, row in enumerate(reader):
        rr = {"_source": source, "_ref": "%s#%d" % (ref, i), "_shape": "csv"}
        for canon, col in colmap.items():
            if row.get(col):
                rr[canon] = row[col]
        if rr.get("title") or rr.get("doi"):
            out.append(rr)
    return out


RIS_TAGS = {"TI": "title", "T1": "title", "AU": "authors", "A1": "authors",
            "JO": "journal", "JF": "journal", "T2": "journal", "PY": "year",
            "Y1": "year", "DO": "doi", "AB": "abstract", "N2": "abstract",
            "VL": "volume", "SP": "pages", "ID": "id", "TY": "type", "SN": "issn"}


def records_from_ris_text(text, source, ref):
    out, cur = [], None
    for line in text.splitlines():
        m = re.match(r"^([A-Z0-9]{2})\s+-\s?(.*)$", line)
        if not m:
            continue
        tag, val = m.group(1), m.group(2).strip()
        if tag == "TY":
            cur = {"_source": source, "_ref": "%s#%d" % (ref, len(out)), "_shape": "ris",
                   "type": val, "authors": []}
        elif tag == "ER":
            if cur:
                out.append(cur)
            cur = None
        elif cur is not None and tag in RIS_TAGS:
            key = RIS_TAGS[tag]
            if key == "authors":
                cur["authors"].append(val)
            elif key == "pages" and cur.get("pages"):
                cur["pages"] = cur["pages"] + "-" + val
            elif key not in cur or not cur.get(key):
                cur[key] = val
    if cur:
        out.append(cur)
    return out


def records_from_bibtex_text(text, source, ref):
    out = []
    for i, m in enumerate(re.finditer(r"@(\w+)\s*\{\s*([^,]+),(.*?)\n\}", text, re.S)):
        body = m.group(3)
        rr = {"_source": source, "_ref": "%s#%d" % (ref, i), "_shape": "bibtex",
              "type": m.group(1), "id": m.group(2).strip()}
        for fm in re.finditer(r"(\w+)\s*=\s*[\{\"](.*?)[\}\"]\s*,?\s*\n", body, re.S):
            k, v = fm.group(1).lower(), fm.group(2).strip()
            if k == "author":
                rr["authors"] = [a.strip() for a in re.split(r"\s+and\s+", v)]
            elif k in ("title", "journal", "year", "doi", "abstract", "volume", "pages"):
                rr[k] = v
            elif k == "booktitle":
                rr["journal"] = v
        if rr.get("title"):
            out.append(rr)
    return out


def sniff_records(path, text):
    """Dispatch on extension/content; returns list of raw record dicts."""
    name = path.replace("\\", "/").rsplit("/", 1)[-1]
    stem = re.sub(r"\.[^.]+$", "", name)
    source = stem
    low = name.lower()
    if low.endswith(".jsonl"):
        return records_from_jsonl_text(text, source, name)
    if low.endswith(".json"):
        return records_from_json_text(text, source, name)
    if low.endswith((".csv", ".tsv")):
        return records_from_delimited_text(text, source, name)
    if low.endswith(".ris"):
        return records_from_ris_text(text, source, name)
    if low.endswith(".bib"):
        return records_from_bibtex_text(text, source, name)
    # content sniff for .txt/.md dumps
    if re.search(r"^TY\s+-", text, re.M):
        return records_from_ris_text(text, source, name)
    if text.lstrip().startswith(("{", "[")):
        try:
            return records_from_json_text(text, source, name)
        except json.JSONDecodeError:
            pass
    return []


# --------------------------------------------------------------------------
# canonical normalization
# --------------------------------------------------------------------------

def _openalex_abstract(inv):
    if not isinstance(inv, dict) or not inv:
        return None
    words = []
    for w, positions in inv.items():
        for p in positions:
            words.append((p, w))
    return " ".join(w for _, w in sorted(words)) or None


def normalize_record(raw, rid):
    source = str(raw.get("_source") or "unknown")
    title = _first(raw, "title", "display_name", "dc:title", "Title", "标题", "篇名")
    if isinstance(title, list):
        title = title[0] if title else None
    title = str(title).strip() if title else None
    encoding_damage = detect_mojibake(title) or detect_mojibake(_first(raw, "abstract", "摘要"))
    repaired_title, was_repaired = repair_mojibake(title) if title else (title, False)
    authors_raw = _first(raw, "authors", "author", "authorString", "作者", "authorships", "creators")
    if isinstance(authors_raw, list) and authors_raw and isinstance(authors_raw[0], dict) \
            and "author" in authors_raw[0]:
        authors_raw = [a.get("author", {}) for a in authors_raw]  # OpenAlex authorships
    authors = parse_authors(authors_raw)
    journal = _first(raw, "journal", "container-title", "prism:publicationName",
                     "source title", "期刊", "刊名")
    if isinstance(journal, list):
        journal = journal[0] if journal else None
    if not journal:
        loc = raw.get("primary_location") or {}
        src = loc.get("source") or {}
        journal = src.get("display_name")
    if not journal and isinstance(raw.get("journalInfo"), dict):
        journal = raw["journalInfo"].get("journal", {}).get("title")
    doi = norm_doi(_first(raw, "doi", "DOI", "prism:doi"))
    if not doi:
        ids = raw.get("ids") or raw.get("externalIds") or {}
        doi = norm_doi(ids.get("doi") or ids.get("DOI"))
    pmid = _first(raw, "pmid", "PMID")
    if not pmid:
        ids = raw.get("ids") or raw.get("externalIds") or {}
        pmid = ids.get("pmid") or ids.get("PubMed")
    arxiv = norm_arxiv(_first(raw, "arxiv_id", "arxivId"))
    if not arxiv:
        ids = raw.get("ids") or raw.get("externalIds") or {}
        arxiv = norm_arxiv(ids.get("arxiv") or ids.get("ArXiv"))
    if not arxiv and doi and doi.startswith("10.48550/arxiv."):
        arxiv = norm_arxiv(doi.split("arxiv.", 1)[1])
    year = extract_year(_first(raw, "year", "pubYear", "publication_year", "coverDate",
                               "prism:coverDate", "issued", "published", "年份"))
    abstract = _first(raw, "abstract", "dc:description", "摘要", "description")
    if not abstract:
        abstract = _openalex_abstract(raw.get("abstract_inverted_index"))
    if abstract:
        abstract = re.sub(r"<[^>]+>", " ", str(abstract))
        abstract = re.sub(r"\s+", " ", abstract).strip() or None
    rtype = norm_type(_first(raw, "type", "subtype", "document type", "文献类型", "pubType"), source)
    status_text = " ".join(str(_first(raw, k) or "") for k in
                           ("status", "retraction", "update", "notice")).lower()
    retracted = ("retract" in status_text or "撤回" in status_text or
                 bool(raw.get("is_retracted")) or
                 any("retract" in str(u.get("type", "")).lower()
                     for u in (raw.get("update-to") or []) if isinstance(u, dict)))
    title_key = fold_text(repaired_title or title or "")
    rec = {
        "record_id": rid,
        "source": source,
        "source_ref": raw.get("_ref"),
        "payload_shape": raw.get("_shape"),
        "raw_id": str(_first(raw, "id", "eid", "accession number", "编号") or raw.get("_ref")),
        "title": repaired_title or title,
        "title_original": title,
        "title_key": title_key,
        "title_shingles": sorted(title_shingles(title_key)),
        "authors": authors,
        "first_author_key": first_author_key(authors),
        "journal": str(journal).strip() if journal else None,
        "year": year,
        "doi": doi,
        "pmid": str(pmid) if pmid else None,
        "arxiv_id": arxiv,
        "abstract": abstract,
        "type": rtype,
        "volume": str(_first(raw, "volume", "卷")) if _first(raw, "volume", "卷") else None,
        "pages": str(_first(raw, "pages", "page", "页码")) if _first(raw, "pages", "page", "页码") else None,
        "retracted": retracted,
        "encoding_damage": encoding_damage,
        "encoding_repaired": was_repaired,
        "citations": raw.get("cited_by_count") or raw.get("citationCount"),
    }
    rec["missing_fields"] = [f for f in ("title", "authors", "journal", "year", "doi",
                                         "abstract", "type", "volume", "pages")
                             if not rec.get(f)]
    return rec


# --------------------------------------------------------------------------
# identity graph
# --------------------------------------------------------------------------

class _UnionFind:
    def __init__(self, items):
        self.parent = {x: x for x in items}

    def find(self, x):
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[max(ra, rb)] = min(ra, rb)


def _pair_evidence(a, b):
    """Return (edge_weight, reasons, veto_reason). weight 0 = no edge."""
    reasons = []
    if a["doi"] and b["doi"] and a["doi"] == b["doi"]:
        return 1.0, ["identical DOI %s" % a["doi"]], None
    if a["pmid"] and b["pmid"] and a["pmid"] == b["pmid"]:
        return 0.98, ["identical PMID %s" % a["pmid"]], None
    if a["arxiv_id"] and b["arxiv_id"] and a["arxiv_id"] == b["arxiv_id"]:
        return 0.97, ["identical arXiv id %s" % a["arxiv_id"]], None
    same_title = a["title_key"] and a["title_key"] == b["title_key"]
    sim = jaccard(set(a["title_shingles"]), set(b["title_shingles"]))
    same_author = a["first_author_key"] and a["first_author_key"] == b["first_author_key"]
    diff_author = (a["first_author_key"] and b["first_author_key"]
                   and a["first_author_key"] != b["first_author_key"])
    year_gap = abs(a["year"] - b["year"]) if (a["year"] and b["year"]) else None
    if same_title and diff_author:
        return 0.0, [], ("identical title but different first authors "
                         "(%s vs %s): distinct works kept separate"
                         % (a["first_author_key"], b["first_author_key"]))
    if (same_title or sim >= 0.9) and same_author:
        if year_gap is not None and year_gap > 3:
            return 0.0, [], ("title+author match but year gap %d > 3: "
                             "kept separate, flagged" % year_gap)
        reasons.append("title fingerprint match (shingle Jaccard %.2f)" % sim)
        reasons.append("same first author %s" % a["first_author_key"])
        if year_gap:
            reasons.append("year spread %d (version-pair candidate)" % year_gap)
        return 0.9, reasons, None
    if sim >= 0.9 and diff_author:
        return 0.0, [], ("near-identical title (Jaccard %.2f) but different first "
                         "authors: kept separate, flagged" % sim)
    return 0.0, [], None


def build_identity_graph(records):
    """Cluster records by identity evidence. Returns (clusters, audit).

    clusters: list of dicts {cluster_id, record_ids, sources, flags}
    audit: {edges: [...], vetoes: [...]}
    """
    uf = _UnionFind([r["record_id"] for r in records])
    by_id = {r["record_id"]: r for r in records}
    edges, vetoes = [], []
    ids = sorted(by_id)
    for i, x in enumerate(ids):
        for y in ids[i + 1:]:
            w, reasons, veto = _pair_evidence(by_id[x], by_id[y])
            if w > 0:
                uf.union(x, y)
                edges.append({"pair": [x, y], "weight": w, "reasons": reasons,
                              "decision": "same work"})
            elif veto:
                vetoes.append({"pair": [x, y], "veto": veto,
                               "decision": "kept separate"})
    groups = {}
    for rid in ids:
        groups.setdefault(uf.find(rid), []).append(rid)
    clusters = []
    for n, root in enumerate(sorted(groups, key=lambda r: min(groups[r])), 1):
        members = sorted(groups[root])
        recs = [by_id[m] for m in members]
        dois = sorted({r["doi"] for r in recs if r["doi"]})
        flags = []
        if len(dois) > 1:
            flags.append("version_pair: %d distinct DOIs in one work cluster" % len(dois))
        if any(r["retracted"] for r in recs):
            flags.append("retracted member present")
        if any(r["encoding_damage"] for r in recs):
            flags.append("encoding-damaged member present")
        years = sorted({r["year"] for r in recs if r["year"]})
        if len(years) > 1:
            flags.append("year spread %s (online-first vs issue year to adjudicate)" % years)
        clusters.append({
            "cluster_id": "C%03d" % n,
            "record_ids": members,
            "sources": sorted({r["source"] for r in recs}),
            "distinct_dois": dois,
            "flags": flags,
        })
    return clusters, {"edges": edges, "vetoes": vetoes}
