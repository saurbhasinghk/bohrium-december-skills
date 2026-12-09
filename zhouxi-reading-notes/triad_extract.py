#!/usr/bin/env python3
"""triad_extract.py — inventory, carrier extraction and anchor verification.

Zhouxi reading-notes skill, module 1 of 3. Stdlib only.

Responsibilities (mechanically executed, never narrated):
  * inventory every input file: sha256, type, permissions, directory,
    exact-duplicate groups, version groups, alias statements, metadata
    sidecars, unreadable / encoding-damaged files;
  * extract document text and annotations from PDF (annotation layer +
    text runs), DOCX comments, HTML <mark>, Markdown ==marks== and
    page-marked exports, JSON/CSV/TSV annotation exports, TXT/MD
    structure;
  * anchor every annotation quote to a sentence of its document with
    negation-aware, substring-trap-aware verification, and record
    page / year provenance.

Anchor verdicts are closed: verified / reanchored / contested /
unverified. "contested" means the quote text occurs but the sentence
that contains it asserts the opposite direction (negation or a
substring trap such as 提高率…下降) — the annotation is never silently
attached to a sentence that contradicts it.
"""
import csv
import hashlib
import io
import json
import os
import re
import zipfile
import zlib
from html.parser import HTMLParser

TEXT_EXTS = {".txt", ".md", ".markdown", ".html", ".htm", ".json",
             ".csv", ".tsv", ".bib", ".ris"}
EXPORT_HINTS = ("annotation", "annotations", "export", "批注", "zotero",
                "highlight", "marks")
POS_CUES = ["提高", "上升", "增加", "增强", "促进", "增长", "提升",
            "increases", "increased", "raises", "promotes", "higher"]
NEG_CUES = ["下降", "降低", "减少", "抑制", "并未", "没有", "未见",
            "不显著", "decreases", "decreased", "lowers", "inhibits",
            "no significant", "did not"]
NEGATION_WORDS = ["并未", "没有", "未", "不", "无", "did not", "not ",
                  "no significant", "never"]
COMPOUND_SUFFIX = "率度值量性比"


# ---------------------------------------------------------------- text utils
def decode_bytes(raw):
    """Return (text, encoding, damaged_count). BOM -> utf-8 -> gb18030."""
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw.decode("utf-8-sig", "replace"), "utf-8-sig", \
            raw.decode("utf-8-sig", "replace").count("\ufffd")
    try:
        return raw.decode("utf-8"), "utf-8", 0
    except UnicodeDecodeError:
        pass
    try:
        return raw.decode("gb18030"), "gb18030", 0
    except UnicodeDecodeError:
        text = raw.decode("utf-8", "replace")
        return text, "utf-8-replace(damaged)", text.count("\ufffd")


def norm_ws(s):
    return re.sub(r"\s+", " ", (s or "")).strip()


def split_sentences(text):
    """Split EN + CJK text into sentences; CJK enders need no space."""
    text = norm_ws(text.replace("\r", "\n"))
    parts = re.split(r"(?<=[。！？!?])\s*|(?<=[.;])\s+(?=[A-Z0-9\u4e00-\u9fff])",
                     text)
    return [p.strip() for p in parts if p and len(p.strip()) >= 4]


def tokenize(s):
    """EN word tokens + CJK bigrams (function-char filtered)."""
    s = (s or "").lower()
    toks = set(re.findall(r"[a-z][a-z0-9\-]{1,}", s))
    cjk = re.findall(r"[\u4e00-\u9fff]", s)
    stop = set("的了是在和与及对为以被把从到中上个这那有也都就而但或")
    seq = [c for c in cjk]
    for i in range(len(seq) - 1):
        if seq[i] not in stop and seq[i + 1] not in stop:
            toks.add(seq[i] + seq[i + 1])
    return toks


def overlap(a, b):
    ta, tb = tokenize(a), tokenize(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / min(len(ta), len(tb))


def direction_of(sentence):
    """Main asserted direction: the cue nearest the sentence end wins,
    so 提高率随温度升高而下降 reads as declining, not rising."""
    s = sentence or ""
    best, best_pos = "neutral", -1
    for cue in POS_CUES:
        p = s.rfind(cue)
        if p > best_pos:
            best, best_pos = "positive", p
    for cue in NEG_CUES:
        p = s.rfind(cue)
        if p > best_pos:
            best, best_pos = "negative", p
    if any(w in s for w in ("并未", "没有提高", "did not increase",
                            "no significant")):
        return "negative"
    return best


def polarity_of(text):
    d = direction_of(text)
    return d


def extract_year(text):
    m = re.findall(r"(19|20)\d{2}", text or "")
    years = [y for y in re.findall(r"\b(?:19|20)\d{2}\b", text or "")]
    return int(years[0]) if years else None


def page_markers(text):
    """Map char offset -> page from [p.3] / 第3页 / --- page 3 --- markers."""
    marks = []
    for m in re.finditer(r"\[\s*p\.?\s*(\d+)\s*\]|第\s*(\d+)\s*页|"
                         r"-{2,}\s*page\s*(\d+)\s*-{2,}", text or "",
                         re.IGNORECASE):
        page = int(m.group(1) or m.group(2) or m.group(3))
        marks.append((m.start(), page))
    return marks


def page_at(marks, offset):
    page = None
    for pos, p in marks:
        if pos <= offset:
            page = p
    return page


# ------------------------------------------------------------------ inventory
def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def stem_key(name):
    stem = os.path.splitext(os.path.basename(name))[0].lower()
    stem = re.sub(r"[-_ ]?(v\d+|copy|副本|\(\d+\)|final|修订版?)$", "", stem)
    return stem


def inventory(input_dir):
    files, failures = [], []
    for root, dirs, names in os.walk(input_dir):
        dirs.sort()
        for name in sorted(names):
            path = os.path.join(root, name)
            rel = os.path.relpath(path, input_dir)
            rec = {"file": rel, "ext": os.path.splitext(name)[1].lower(),
                   "size": 0, "sha256": None, "readable": False,
                   "writable": False, "mode": None, "encoding": None,
                   "damaged_chars": 0}
            try:
                st = os.stat(path)
                rec["size"] = st.st_size
                rec["mode"] = oct(st.st_mode & 0o777)
                rec["readable"] = os.access(path, os.R_OK)
                rec["writable"] = os.access(path, os.W_OK)
                rec["sha256"] = sha256_of(path)
            except OSError as exc:
                failures.append({"file": rel, "stage": "inventory",
                                 "error": str(exc),
                                 "recovery": "recorded unreadable; run continues"})
                files.append(rec)
                continue
            files.append(rec)
    by_hash = {}
    for f in files:
        if f["sha256"]:
            by_hash.setdefault(f["sha256"], []).append(f["file"])
    duplicates = [{"sha256": h, "files": sorted(v)}
                  for h, v in sorted(by_hash.items()) if len(v) > 1]
    by_stem = {}
    for f in files:
        by_stem.setdefault(stem_key(f["file"]), []).append(f["file"])
    version_groups = [{"stem": k, "files": sorted(v)}
                      for k, v in sorted(by_stem.items()) if len(v) > 1]
    dirs = sorted({os.path.dirname(f["file"]) or "." for f in files})
    type_counts = {}
    for f in files:
        type_counts[f["ext"] or "(none)"] = type_counts.get(f["ext"] or "(none)", 0) + 1
    return {"files": files, "duplicates": duplicates,
            "version_groups": version_groups, "directories": dirs,
            "file_type_counts": dict(sorted(type_counts.items())),
            "failures": failures}


ALIAS_PATTERNS = [
    re.compile(r"alias\s*[:：]\s*(.+?)\s*(?:->|→|is|为|即)\s*(.+)", re.I),
    re.compile(r"(.+?)\s*(?:又名|别名|即|亦称)\s*(.+)"),
    re.compile(r"(.+?)\s+is\s+an?\s+alias\s+of\s+(.+)", re.I),
]


def parse_alias_statements(text, known_stems):
    out = []
    for line in (text or "").splitlines():
        for pat in ALIAS_PATTERNS:
            m = pat.search(line.strip())
            if not m:
                continue
            a, b = norm_ws(m.group(1)), norm_ws(m.group(2))
            if a and b and a != b:
                out.append({"alias": a, "canonical": b,
                            "basis": line.strip()[:160]})
            break
    return out


# ---------------------------------------------------------------- extraction
class _MarkParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.text_parts, self.marks, self.title = [], [], ""
        self._mark_depth, self._mark_buf, self._in_title = 0, [], False

    def handle_starttag(self, tag, attrs):
        if tag == "mark":
            self._mark_depth += 1
            self._mark_buf = []
        if tag == "title":
            self._in_title = True

    def handle_endtag(self, tag):
        if tag == "mark" and self._mark_depth:
            self._mark_depth -= 1
            if self._mark_depth == 0:
                txt = norm_ws("".join(self._mark_buf))
                if txt:
                    self.marks.append(txt)
        if tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        self.text_parts.append(data)
        if self._mark_depth:
            self._mark_buf.append(data)


def _pdf_unescape(s):
    return (s.replace("\\(", "(").replace("\\)", ")")
             .replace("\\\\", "\\"))


def extract_pdf(raw):
    """Minimal stdlib PDF reader: text runs + annotation layer."""
    text_parts, annotations, failures = [], [], []
    if b"/Encrypt" in raw:
        failures.append("encrypted PDF: annotation layer not decrypted")
    streams = []
    for m in re.finditer(rb"stream\r?\n(.*?)endstream", raw, re.S):
        data = m.group(1)
        try:
            streams.append(zlib.decompress(data))
        except zlib.error:
            streams.append(data)
    page_count = len(re.findall(rb"/Type\s*/Page[^s]", raw)) or 1
    runs = []  # (y, text) for covered-text mapping under annotation rects
    for stream in streams:
        try:
            s = stream.decode("latin-1")
        except Exception:
            continue
        for m in re.finditer(r"([\d.\-]+)\s+([\d.\-]+)\s+Td\s*"
                             r"\(((?:\\.|[^()\\])*)\)\s*(?:Tj|')", s):
            runs.append((float(m.group(2)), _pdf_unescape(m.group(3))))
        for m in re.finditer(r"\(((?:\\.|[^()\\])*)\)\s*(?:Tj|')", s):
            text_parts.append(_pdf_unescape(m.group(1)))
        for m in re.finditer(r"\[((?:\((?:\\.|[^()\\])*\)|[^\]])*)\]\s*TJ", s):
            seg = "".join(_pdf_unescape(x) for x in
                          re.findall(r"\(((?:\\.|[^()\\])*)\)", m.group(1)))
            if seg.strip():
                text_parts.append(seg)
    body = raw.decode("latin-1", "replace")
    kind_map = {"Highlight": "highlight", "Underline": "underline",
                "Text": "margin_note", "FreeText": "margin_note",
                "Square": "margin_note", "Ink": "handwriting",
                "Caret": "comment", "Popup": "comment"}
    for m in re.finditer(r"/Subtype\s*/(\w+)(.*?)(?=/Subtype\s*/|\Z)", body, re.S):
        kind = kind_map.get(m.group(1))
        if not kind:
            continue
        chunk = m.group(2)
        cm = re.search(r"/Contents\s*\(((?:\\.|[^()\\])*)\)", chunk)
        rm = re.search(r"/Rect\s*\[([\d.\s\-]+)\]", chunk)
        rect = [float(x) for x in rm.group(1).split()] if rm else None
        quote = ""
        if rect and runs and len(rect) == 4:
            covered = [t for y, t in runs if rect[1] - 6 <= y <= rect[3] + 6]
            if not covered:  # margin mark: nearest line by vertical distance
                covered = [min(runs, key=lambda r: abs(r[0] - rect[1]))[1]]
            quote = norm_ws(" ".join(covered))
        annotations.append({
            "kind": kind, "comment": _pdf_unescape(cm.group(1)) if cm else "",
            "rect": rect,
            "page": 1 if page_count == 1 else None, "quote": quote})
    text = "\n".join(p for p in text_parts if p.strip())
    if not text.strip() and not annotations:
        failures.append("no extractable text or annotations (scan without text layer?)")
    return {"text": text, "annotations": annotations,
            "pages": page_count, "failures": failures}


def extract_docx(raw):
    text, annotations = "", []
    try:
        zf = zipfile.ZipFile(io.BytesIO(raw))
        names = zf.namelist()
        if "word/document.xml" in names:
            xml = zf.read("word/document.xml").decode("utf-8", "replace")
            text = norm_ws(re.sub(r"<[^>]+>", " ", xml))
        if "word/comments.xml" in names:
            xml = zf.read("word/comments.xml").decode("utf-8", "replace")
            for m in re.finditer(r"<w:comment[^>]*>(.*?)</w:comment>", xml, re.S):
                ctext = norm_ws(re.sub(r"<[^>]+>", " ", m.group(1)))
                if ctext:
                    annotations.append({"kind": "comment", "comment": ctext,
                                        "quote": "", "page": None})
    except Exception as exc:
        return {"text": "", "annotations": [],
                "failures": [f"docx unreadable: {exc}"]}
    return {"text": text, "annotations": annotations, "failures": []}


def _field(row, names):
    lowered = {str(k).strip().lower(): v for k, v in row.items()}
    for n in names:
        if n.lower() in lowered and str(lowered[n.lower()]).strip():
            return str(lowered[n.lower()]).strip()
    return ""


QUOTE_FIELDS = ["quote", "text", "annotation text", "highlight", "引文", "原文",
                "摘录", "annotationtext", "selected text"]
COMMENT_FIELDS = ["comment", "note", "annotation", "批注", "注释", "commenttext"]
PAGE_FIELDS = ["page", "pagenumber", "页码", "page number", "pagelabel"]
KIND_FIELDS = ["kind", "type", "annotationtype", "类型"]
DOC_FIELDS = ["doc", "document", "file", "title", "文献", "文件", "itemtitle"]
COLOR_FIELDS = ["color", "颜色", "colour"]


def rows_to_annotations(rows, source_file):
    anns = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        quote = _field(row, QUOTE_FIELDS)
        comment = _field(row, COMMENT_FIELDS)
        if not quote and not comment:
            continue
        page_raw = _field(row, PAGE_FIELDS)
        pm = re.search(r"\d+", page_raw or "")
        kind = (_field(row, KIND_FIELDS) or "highlight").lower()
        kind = {"高亮": "highlight", "划线": "underline", "页边批注": "margin_note",
                "手写": "handwriting", "评论": "comment", "剪藏": "clip",
                "书签": "bookmark"}.get(kind, kind)
        if kind not in ("highlight", "underline", "margin_note",
                         "handwriting", "comment", "clip", "bookmark"):
            kind = "highlight"
        anns.append({"kind": kind, "quote": quote, "comment": comment,
                     "page": int(pm.group(0)) if pm else None,
                     "color": _field(row, COLOR_FIELDS) or None,
                     "doc_hint": _field(row, DOC_FIELDS),
                     "source_file": source_file, "locator": ""})
    return anns


def extract_export(text, ext, source_file):
    anns = []
    if ext == ".json":
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            return anns
        rows = data if isinstance(data, list) else \
            data.get("annotations") or data.get("items") or []
        if isinstance(data, dict) and not rows and _field(data, QUOTE_FIELDS):
            rows = [data]
        anns = rows_to_annotations(rows if isinstance(rows, list) else [],
                                   source_file)
    elif ext in (".csv", ".tsv"):
        delim = "\t" if ext == ".tsv" else None
        try:
            if delim is None:
                delim = csv.Sniffer().sniff(text[:2048], delimiters=",\t;").delimiter
        except csv.Error:
            delim = ","
        reader = csv.DictReader(io.StringIO(text), delimiter=delim)
        anns = rows_to_annotations(list(reader), source_file)
    return anns


def extract_text_marks(text, source_file):
    """==highlight== marks and [批注 p.N] margin lines in TXT/MD."""
    anns = []
    for m in re.finditer(r"==(.+?)==", text or "", re.S):
        anns.append({"kind": "highlight", "quote": norm_ws(m.group(1)),
                     "comment": "", "page": None, "color": None,
                     "doc_hint": "", "source_file": source_file,
                     "locator": ""})
    for m in re.finditer(r"\[(?:批注|note|comment)(?:\s*p\.?\s*(\d+))?\]\s*(.+)",
                         text or "", re.I):
        anns.append({"kind": "margin_note", "quote": "",
                     "comment": norm_ws(m.group(2)),
                     "page": int(m.group(1)) if m.group(1) else None,
                     "color": None, "doc_hint": "",
                     "source_file": source_file, "locator": ""})
    return anns


def looks_like_export(rel, text, ext):
    low = rel.lower()
    if any(h in low for h in EXPORT_HINTS):
        return True
    if ext == ".json":
        try:
            data = json.loads(text)
            rows = data if isinstance(data, list) else \
                (data.get("annotations") or data.get("items") or [])
            return bool(rows) and isinstance(rows[0], dict) and \
                bool(_field(rows[0], QUOTE_FIELDS + COMMENT_FIELDS))
        except Exception:
            return False
    if ext in (".csv", ".tsv"):
        head = (text or "")[:512].lower()
        return any(f.lower() in head for f in QUOTE_FIELDS + PAGE_FIELDS)
    return False


def extract_all(input_dir, inv):
    """Return documents, annotations, failures, alias statements, metadata."""
    documents, annotations, failures = [], [], list(inv["failures"])
    alias_statements, sidecar_meta = [], {}
    known_stems = {stem_key(f["file"]) for f in inv["files"]}
    raw_texts = {}
    for f in inv["files"]:
        rel, path = f["file"], os.path.join(input_dir, f["file"])
        ext = f["ext"]
        try:
            with open(path, "rb") as fh:
                raw = fh.read()
        except OSError as exc:
            failures.append({"file": rel, "stage": "read", "error": str(exc),
                             "recovery": "skipped; other files processed"})
            continue
        if ext == ".pdf":
            try:
                got = extract_pdf(raw)
            except Exception as exc:
                failures.append({"file": rel, "stage": "pdf-extract",
                                 "error": str(exc),
                                 "recovery": "skipped; other files processed"})
                continue
            for msg in got["failures"]:
                failures.append({"file": rel, "stage": "pdf-extract",
                                 "error": msg,
                                 "recovery": "annotations kept unverified if any"})
            raw_texts[rel] = got["text"]
            doc = _make_doc(rel, got["text"], f, pages=got["pages"])
            documents.append(doc)
            for a in got["annotations"]:
                a.update({"doc_hint": rel, "source_file": rel, "color": None,
                          "locator": ""})
                annotations.append(a)
            continue
        if ext == ".docx":
            got = extract_docx(raw)
            for msg in got["failures"]:
                failures.append({"file": rel, "stage": "docx-extract",
                                 "error": msg, "recovery": "skipped"})
            raw_texts[rel] = got["text"]
            documents.append(_make_doc(rel, got["text"], f))
            for a in got["annotations"]:
                a.update({"doc_hint": rel, "source_file": rel, "color": None,
                          "locator": ""})
                annotations.append(a)
            continue
        if ext not in TEXT_EXTS and ext not in (".pdf", ".docx"):
            failures.append({"file": rel, "stage": "carrier",
                             "error": f"unsupported carrier {ext or '(none)'}",
                             "recovery": "inventoried with hash; not mined"})
            continue
        text, encoding, damaged = decode_bytes(raw)
        f["encoding"], f["damaged_chars"] = encoding, damaged
        if damaged:
            failures.append({"file": rel, "stage": "decode",
                             "error": f"encoding damage: {damaged} replacement chars via {encoding}",
                             "recovery": "decoded with replacement; damaged spans flagged"})
        raw_texts[rel] = text
        if ext in (".md", ".txt") or "说明" in rel or "readme" in rel.lower():
            alias_statements.extend(parse_alias_statements(text, known_stems))
        if ext == ".json" and not looks_like_export(rel, text, ext):
            try:
                data = json.loads(text)
                if isinstance(data, dict):
                    sidecar_meta[rel] = data
                    continue
            except json.JSONDecodeError:
                pass
        if looks_like_export(rel, text, ext):
            annotations.extend(extract_export(text, ext, rel))
            continue
        if ext in (".html", ".htm"):
            parser = _MarkParser()
            parser.feed(text)
            body = norm_ws(" ".join(parser.text_parts))
            doc = _make_doc(rel, body, f, title=parser.title.strip() or None)
            documents.append(doc)
            for mark in parser.marks:
                annotations.append({"kind": "highlight", "quote": mark,
                                    "comment": "", "page": None,
                                    "color": None, "doc_hint": rel,
                                    "source_file": rel, "locator": ""})
            continue
        if ext in (".bib", ".ris"):
            sidecar_meta[rel] = {"bibtex_raw": text[:4000]}
            continue
        documents.append(_make_doc(rel, text, f))
        annotations.extend(extract_text_marks(text, rel))
    # metadata sidecars: attach by stem match, recover missing from text
    for doc in documents:
        meta = {}
        for rel, data in sorted(sidecar_meta.items()):
            if stem_key(rel) == stem_key(doc["source_file"]) or \
                    stem_key(rel).replace("metadata", "").strip("-_") == \
                    stem_key(doc["source_file"]):
                for k in ("title", "year", "doi", "authors", "author"):
                    if data.get(k):
                        meta[k] = data[k]
        _fill_metadata(doc, meta)
    # alias consolidation: merge alias docs into canonical by stem/title
    _consolidate_aliases(documents, annotations, alias_statements)
    return {"documents": documents, "annotations": annotations,
            "failures": failures, "alias_statements": alias_statements,
            "sidecar_meta": sidecar_meta}


_PAGE_MARK_RE = re.compile(r"\[\s*p\.?\s*(\d+)\s*\]|第\s*(\d+)\s*页|"
                           r"-{2,}\s*page\s*(\d+)\s*-{2,}", re.I)


def _make_doc(rel, text, file_rec, pages=None, title=None):
    # split by page markers so each sentence carries its page; the
    # stored text has markers removed so claims never leak "[p.2]".
    sentences, sentence_pages, cleaned_parts = [], [], []
    page, last = None, 0
    for m in _PAGE_MARK_RE.finditer(text or ""):
        seg = text[last:m.start()]
        cleaned_parts.append(seg)
        for s in split_sentences(seg):
            sentences.append(s)
            sentence_pages.append(page)
        page = int(m.group(1) or m.group(2) or m.group(3))
        last = m.end()
    seg = (text or "")[last:]
    cleaned_parts.append(seg)
    for s in split_sentences(seg):
        sentences.append(s)
        sentence_pages.append(page)
    cleaned = "\n".join(cleaned_parts)
    if not sentences:
        sentences = split_sentences(cleaned)
        sentence_pages = [None] * len(sentences)
    first = sentences[0] if sentences else ""
    return {"doc_id": stem_key(rel) or rel, "source_file": rel,
            "title": title or (first[:80] if first else rel),
            "sha256": file_rec.get("sha256"), "pages": pages,
            "encoding": file_rec.get("encoding"),
            "damaged_chars": file_rec.get("damaged_chars", 0),
            "text": cleaned, "sentences": sentences,
            "sentence_pages": sentence_pages,
            "page_marks": page_markers(text),
            "metadata": {}, "metadata_missing": [], "merged_into": None,
            "files": [rel]}


def _fill_metadata(doc, sidecar):
    meta, provenance = {}, {}
    text = doc["text"]
    for k in ("title", "year", "doi", "authors"):
        v = sidecar.get(k) or sidecar.get("author" if k == "authors" else k)
        if v:
            meta[k] = v
            provenance[k] = "metadata sidecar"
    if "doi" not in meta:
        m = re.search(r"10\.\d{4,9}/[^\s\"']+", text)
        if m:
            meta["doi"] = m.group(0).rstrip(".,;")
            provenance["doi"] = "recovered from document text"
    if "year" not in meta:
        y = extract_year(text[:1200])
        if y:
            meta["year"] = y
            provenance["year"] = "recovered from document text"
    if "authors" not in meta:
        m = re.search(r"(?:作者|Authors?)\s*[:：]\s*([^\n。]{2,60})", text)
        if m:
            meta["authors"] = norm_ws(m.group(1))
            provenance["authors"] = "recovered from document text"
    if "title" not in meta and doc["title"]:
        meta["title"] = doc["title"]
        provenance["title"] = "first line / heading of document"
    doc["metadata"] = meta
    doc["metadata_provenance"] = provenance
    doc["metadata_missing"] = [k for k in ("title", "year", "doi", "authors")
                               if k not in meta]
    doc["year"] = meta.get("year") or extract_year(text[:1200])


def _consolidate_aliases(documents, annotations, alias_statements):
    by_id = {d["doc_id"]: d for d in documents}
    by_title = {}
    for d in documents:
        by_title.setdefault(norm_ws(str(d["title"])).lower(), []).append(d)
    for stmt in alias_statements:
        a_key = stem_key(stmt["alias"])
        c_key = stem_key(stmt["canonical"])
        alias_doc = by_id.get(a_key)
        canon_doc = by_id.get(c_key)
        if alias_doc is None:
            for d in documents:
                if norm_ws(str(d["title"])).lower() == stmt["alias"].lower():
                    alias_doc = d
        if canon_doc is None:
            for d in documents:
                if norm_ws(str(d["title"])).lower() == stmt["canonical"].lower():
                    canon_doc = d
        if alias_doc and canon_doc and alias_doc is not canon_doc and \
                not alias_doc["merged_into"]:
            alias_doc["merged_into"] = canon_doc["doc_id"]
            canon_doc["files"] = sorted(set(canon_doc["files"] +
                                            alias_doc["files"]))
            for a in annotations:
                if a.get("doc_hint") == alias_doc["source_file"]:
                    a["doc_hint"] = canon_doc["source_file"]
                    a["alias_from"] = alias_doc["source_file"]
            stmt["applied"] = True
        else:
            stmt["applied"] = False
            stmt["note"] = "statement recorded; target document not resolved"


# ------------------------------------------------------------------ anchoring
def resolve_doc(ann, documents):
    hint = (ann.get("doc_hint") or "").strip()
    if hint:
        for d in documents:
            if d["source_file"] == hint or d["doc_id"] == stem_key(hint) or \
                    norm_ws(str(d["title"])).lower() == hint.lower():
                return d, "doc_hint"
    quote = ann.get("quote") or ""
    best, best_score = None, 0.0
    for d in documents:
        if d["merged_into"]:
            continue
        for s in d["sentences"]:
            sc = overlap(quote, s)
            if sc > best_score:
                best, best_score = d, sc
    if best is not None and best_score >= 0.6:
        return best, f"quote-overlap {best_score:.2f}"
    if documents:
        live = [d for d in documents if not d["merged_into"]]
        return (live[0] if live else documents[0]), "fallback-first-document"
    return None, "no documents"


def anchor_annotation(ann, doc):
    """Verify one annotation against its document. Closed verdicts."""
    quote = norm_ws(ann.get("quote") or "")
    comment = norm_ws(ann.get("comment") or "")
    result = {"anchor_status": "unverified", "matched_sentence": "",
              "matched_quote": quote, "score": 0.0, "reason": "",
              "page": ann.get("page"), "locator": ann.get("locator") or ""}
    if doc is None:
        result["reason"] = "no document available for anchoring"
        return result
    sentences = doc["sentences"]
    probe = quote or comment
    if not probe:
        result["reason"] = "annotation carries neither quote nor comment text"
        return result
    # exact substring, with substring-trap and negation guards
    full = norm_ws(doc["text"])
    if quote and quote in full:
        idx = full.index(quote)
        sent_idx = next((i for i, s in enumerate(sentences)
                         if quote in norm_ws(s)), -1)
        sent = sentences[sent_idx] if sent_idx >= 0 else ""
        trailing = full[idx + len(quote):idx + len(quote) + 1]
        trap = trailing and trailing in COMPOUND_SUFFIX
        q_dir, s_dir = direction_of(quote), direction_of(sent)
        conflict = q_dir in ("positive", "negative") and \
            s_dir in ("positive", "negative") and q_dir != s_dir
        result["matched_sentence"] = sent
        result["score"] = 1.0
        if result["page"] is None and sent_idx >= 0:
            result["page"] = doc.get("sentence_pages", [None] * len(sentences))[sent_idx]
        if trap:
            result["anchor_status"] = "contested"
            result["reason"] = (f"substring trap: quote is embedded in a "
                                f"compound (…{quote}{trailing}…); the sentence "
                                f"asserts '{s_dir}', not the quote's direction")
        elif conflict:
            result["anchor_status"] = "contested"
            result["reason"] = (f"negation/direction conflict: quote reads "
                                f"'{q_dir}' but its sentence asserts '{s_dir}'")
        else:
            result["anchor_status"] = "verified"
            result["reason"] = "verbatim quote found in document text"
        return result
    # token-overlap re-anchoring against sentences
    best, best_score, best_idx = "", 0.0, -1
    for i, s in enumerate(sentences):
        sc = overlap(probe, s)
        if sc > best_score:
            best, best_score, best_idx = s, sc, i
    result["score"] = round(best_score, 4)
    if best_score >= 0.6:
        q_dir, s_dir = direction_of(probe), direction_of(best)
        result["matched_sentence"] = best
        result["matched_quote"] = best
        if result["page"] is None and best_idx >= 0:
            result["page"] = doc.get("sentence_pages",
                                     [None] * len(sentences))[best_idx]
        if q_dir in ("positive", "negative") and s_dir in ("positive", "negative") \
                and q_dir != s_dir:
            result["anchor_status"] = "contested"
            result["reason"] = (f"re-anchored at overlap {best_score:.2f} but "
                                f"direction conflicts ({q_dir} vs {s_dir})")
        else:
            result["anchor_status"] = "reanchored"
            result["reason"] = f"quote drifted; re-anchored by token overlap {best_score:.2f}"
        return result
    result["reason"] = (f"quote not found; best sentence overlap "
                        f"{best_score:.2f} below 0.60 — missing context")
    result["matched_sentence"] = best if best_score >= 0.3 else ""
    return result


def anchor_all(annotations, documents):
    """Resolve, anchor and deduplicate annotations. Duplicates merge by
    (canonical doc, normalized quote) keeping every locator."""
    anchored = []
    for i, ann in enumerate(annotations, 1):
        doc, basis = resolve_doc(ann, documents)
        res = anchor_annotation(ann, doc)
        rec = dict(ann)
        rec.update({"annotation_id": f"a{i:03d}",
                    "doc_id": doc["doc_id"] if doc else None,
                    "association_basis": basis,
                    "anchor_status": res["anchor_status"],
                    "anchor_reason": res["reason"],
                    "anchor_score": res["score"],
                    "matched_sentence": res["matched_sentence"],
                    "matched_quote": res["matched_quote"],
                    "page": res["page"],
                    "year": doc.get("year") if doc else None,
                    "locator": res["locator"] or
                    (f"p.{res['page']}" if res["page"] else
                     (doc["source_file"] if doc else "")),
                    "duplicate_count": 1, "locators": []})
        anchored.append(rec)
    merged, seen = [], {}
    for rec in anchored:
        key = (rec["doc_id"], norm_ws(rec.get("quote") or
                                       rec.get("matched_quote") or
                                       rec.get("comment") or "").lower())
        if key[1] and key in seen:
            host = seen[key]
            host["duplicate_count"] += 1
            host["locators"].append({"annotation_id": rec["annotation_id"],
                                     "page": rec["page"],
                                     "source_file": rec.get("source_file"),
                                     "kind": rec.get("kind")})
            if host["anchor_status"] == "unverified" and \
                    rec["anchor_status"] != "unverified":
                host["anchor_status"] = rec["anchor_status"]
                host["matched_sentence"] = rec["matched_sentence"]
                host["anchor_reason"] = rec["anchor_reason"]
        else:
            rec["locators"] = [{"annotation_id": rec["annotation_id"],
                                "page": rec["page"],
                                "source_file": rec.get("source_file"),
                                "kind": rec.get("kind")}]
            if key[1]:
                seen[key] = rec
            merged.append(rec)
    for rec in merged:
        rec["locators"] = sorted(rec["locators"],
                                 key=lambda x: x["annotation_id"])
    return merged
