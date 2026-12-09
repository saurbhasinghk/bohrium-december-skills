#!/usr/bin/env python3
"""Ingest layer for zhouxi trend analysis.

Mines analyzable literature records from case materials:
JSON / JSONL / CSV / TSV / BibTeX / RIS / Markdown / PDF text layers.

Design notes (zhouxi route, distinct from a monolithic driver):
- PDF text: FlateDecode streams, literal (...) and hex <...> string
  operands in Tj / TJ / ' / " operators. Hex strings with a UTF-16BE
  BOM or NUL-interleaved bytes are decoded as UTF-16BE. A PDF that
  yields no text is reported in the mining inventory with a repair
  action -- never silently dropped.
- Publication year is cue-anchored, never "first year-shaped number":
  explicit year field > copyright line > Published/Accepted line >
  year adjacent to the title block > first year in front matter.
  Years inside the References section and citation-context years
  ("Smith et al., 2015", "(Jones, 2015)") are excluded. The basis is
  recorded per record as year_basis.
- Encoding health: mojibake (UTF-8 mis-decoded as Latin-1, U+FFFD
  runs) is scored per record; a repair (latin-1 -> utf-8 round trip)
  is attempted and kept only when it improves the score. The status
  is recorded; corrupted records still receive a disposition.
- Term matching elsewhere is token-boundary aware; this module
  provides tokenize() / term_in_text() implementing that rule so a
  term like "ion" never matches inside "function" and "cell" never
  matches inside "cellular" unless the term itself is that word.

Standard library only. Deterministic.
"""
import csv
import io
import json
import os
import re
import zlib
from collections import Counter

YEAR_RE = re.compile(r"(?<!\d)(19\d{2}|20\d{2})(?!\d)")
DOI_RE = re.compile(r"10\.\d{4,9}/[^\s\"'<>]+", re.I)
REFS_HEADING_RE = re.compile(
    r"^\s*(?:\d+\.?\s*)?(references|bibliography|参考文献)\s*$", re.I | re.M)
COPYRIGHT_RE = re.compile(
    r"(?:©|copyright|\(c\))\s*(19\d{2}|20\d{2})", re.I)
# Publication cues only. "Received" is a submission date, never the
# publication year, so it is handled as an exclusion below. The gap
# between cue and year may contain a day-of-month ("Published 3 June
# 2021"), so it must tolerate digits but stop at sentence end.
PUBLISHED_RE = re.compile(
    r"(?:published|accepted|available online|first published"
    r"|publication date|发表于|发表日期|发表时间|出版日期|刊发)"
    r"[^.\n]{0,60}?(19\d{2}|20\d{2})", re.I)
RECEIVED_RE = re.compile(
    r"(?:received|submitted|投稿|收稿)[^.\n]{0,60}?(19\d{2}|20\d{2})", re.I)
CITATION_CTX_RES = (
    re.compile(r"(?:et al\.?|\(\s*[A-Z][A-Za-z\-]+"
               r"(?:\s*(?:&|and)\s*[A-Z][A-Za-z\-]+)?\s*,?\s*)"
               r"(19\d{2}|20\d{2})"),
    # narrative citation: "Smith (2015) showed ..." / "Smith et al. (2015)"
    re.compile(r"[A-Z][A-Za-z\-]+(?:\s+et al\.?)?\s*\(\s*(19\d{2}|20\d{2})\s*\)"),
    # Chinese narrative citation: "张三等（2015）" / "张三 (2015)"
    re.compile(r"[\u4e00-\u9fff]{2,4}等?\s*[\(（]\s*(19\d{2}|20\d{2})\s*[\)）]"),
)

_FIELD_ALIASES = {
    "id": "id", "record_id": "id", "uid": "id", "key": "id",
    "title": "title", "article_title": "title", "paper_title": "title",
    "题名": "title", "标题": "title", "论文标题": "title",
    "文献标题": "title", "篇名": "title",
    "year": "year", "publication_year": "year", "pub_year": "year",
    "published_year": "year", "year_published": "year",
    "publication_date": "year", "published_date": "year",
    "pub_date": "year", "date_published": "year",
    "年份": "year", "出版年": "year", "date": "year",
    "发表时间": "year", "发表日期": "year", "出版日期": "year",
    "发表年": "year", "刊发年份": "year", "出版时间": "year",
    "authors": "authors", "author": "authors", "作者": "authors",
    "venue": "venue", "journal": "venue", "source": "venue",
    "source_title": "venue", "journal_title": "venue",
    "conference": "venue", "booktitle": "venue",
    "期刊": "venue", "会议": "venue", "来源": "venue",
    "文献来源": "venue", "期刊名": "venue", "刊名": "venue",
    "会议名": "venue", "出版物": "venue",
    "citations": "citations", "citation_count": "citations",
    "cited_by": "citations", "cited_by_count": "citations",
    "times_cited": "citations", "times_cited_all_databases": "citations",
    "被引": "citations", "被引次数": "citations",
    "引用次数": "citations", "被引频次": "citations",
    "terms": "terms", "keywords": "terms", "topics": "terms",
    "author_keywords": "terms", "author_keyword": "terms",
    "keywords_plus": "terms", "keyword": "terms",
    "关键词": "terms", "主题词": "terms", "作者关键词": "terms",
    "abstract": "abstract", "text": "abstract", "full_text": "abstract",
    "fulltext": "abstract", "abstract_text": "abstract",
    "body": "abstract", "摘要": "abstract",
    "doi": "doi",
    "date_type": "date_type", "year_type": "date_type",
}


def _norm_field_key(k):
    """Normalize an export header for alias lookup: drop BOM, lower,
    and fold spaces/hyphens to underscores ("Source title" ->
    "source_title", "Cited by" -> "cited_by")."""
    s = str(k).replace("\ufeff", "").strip().lower()
    s = re.sub(r"[\s\-]+", "_", s)
    return re.sub(r"_+", "_", s).strip("_")


def tokenize(text):
    """Lowercase word tokens: ASCII words/numbers + CJK runs.

    CJK runs of length >=2 also emit bigrams so Chinese terms can
    match without substring false positives on single characters.
    """
    text = str(text or "").lower()
    out = []
    for m in re.finditer(r"[a-z0-9][a-z0-9\-]*|[\u4e00-\u9fff]+", text):
        tok = m.group(0)
        out.append(tok)
        if len(tok) >= 2 and "\u4e00" <= tok[0] <= "\u9fff":
            out.extend(tok[i:i + 2] for i in range(len(tok) - 1))
    return out


def _cjk_chars(s):
    return "".join(ch for ch in str(s or "") if "\u4e00" <= ch <= "\u9fff")


def term_in_text(term, text):
    """Token-boundary term match. Multi-word terms match as a token
    sequence; single tokens must equal a whole token. This is the
    substring-trap guard: term_in_text('ion', 'function') is False,
    term_in_text('cell', 'cellular') is False, while
    term_in_text('solid electrolyte', 'a solid electrolyte layer')
    is True. CJK terms match when the term's CJK string occurs inside
    a CJK run of the text (so '电解质' matches '卤化物电解质的...'),
    falling back to all-bigrams-present for punctuation-split text.
    """
    term_cjk = _cjk_chars(term)
    term_ascii = re.findall(r"[a-z0-9]", str(term or "").lower())
    if term_cjk and not term_ascii:
        if len(term_cjk) == 1:
            return term_cjk in _cjk_chars(text)
        for run in re.findall(r"[\u4e00-\u9fff]+", str(text or "")):
            if term_cjk in run:
                return True
        text_bigrams = set()
        for run in re.findall(r"[\u4e00-\u9fff]+", str(text or "")):
            text_bigrams.update(run[i:i + 2] for i in range(len(run) - 1))
        term_bigrams = [term_cjk[i:i + 2] for i in range(len(term_cjk) - 1)]
        return all(b in text_bigrams for b in term_bigrams)
    t_tokens = tokenize(term)
    if not t_tokens:
        return False
    text_tokens = tokenize(text)
    if len(t_tokens) == 1:
        return t_tokens[0] in set(text_tokens)
    # sequence containment (allow hyphen variants already tokenized)
    n = len(t_tokens)
    for i in range(len(text_tokens) - n + 1):
        if text_tokens[i:i + n] == t_tokens:
            return True
    return False


# ---------------------------------------------------------------- encoding

_MOJIBAKE_MARKERS = ("Ã", "â€", "Â", "æ", "ç", "å", "�")


def mojibake_score(text):
    """Higher = more likely corrupted. Counts classic UTF-8-as-Latin1
    marker bigrams plus replacement chars, normalized per 100 chars."""
    s = str(text or "")
    if not s:
        return 0.0
    hits = s.count("�") * 3
    hits += len(re.findall(r"[ÃÂ][\x80-\xbf]", s)) * 2
    hits += len(re.findall(r"â€", s)) * 2
    hits += len(re.findall(r"[æçå][\x80-\xbf]", s))
    return round(hits * 100.0 / max(len(s), 1), 3)


def repair_encoding(text):
    """Attempt latin-1 -> utf-8 repair. Returns (text, status) where
    status in {ok, repaired, corrupted_unrepaired}. Repair is kept
    only when it strictly lowers the mojibake score."""
    s = str(text or "")
    before = mojibake_score(s)
    if before <= 0.5:
        return s, "ok"
    try:
        fixed = s.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return s, "corrupted_unrepaired"
    if mojibake_score(fixed) < before:
        return fixed, "repaired"
    return s, "corrupted_unrepaired"


# ---------------------------------------------------------------- PDF

def _decode_pdf_hex(hexstr):
    raw = bytes.fromhex(re.sub(r"\s+", "", hexstr)) if hexstr.strip() else b""
    if raw.startswith(b"\xfe\xff"):
        return raw[2:].decode("utf-16-be", errors="replace")
    if len(raw) >= 4 and raw[0] == 0 and raw[2] == 0:
        return raw.decode("utf-16-be", errors="replace")
    return raw.decode("latin-1", errors="replace")


def _decode_pdf_literal(s):
    out = []
    i = 0
    while i < len(s):
        ch = s[i]
        if ch == "\\" and i + 1 < len(s):
            nxt = s[i + 1]
            if nxt in "01234567":
                j = i + 1
                oct_digits = ""
                while j < len(s) and len(oct_digits) < 3 and s[j] in "01234567":
                    oct_digits += s[j]
                    j += 1
                out.append(chr(int(oct_digits, 8)))
                i = j
                continue
            mapping = {"n": "\n", "r": "\r", "t": "\t", "(": "(", ")": ")",
                       "\\": "\\"}
            out.append(mapping.get(nxt, nxt))
            i += 2
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def pdf_text(path):
    """Extract text from FlateDecode streams: Tj/TJ/'/\" operators
    with literal and hex operands. Returns (text, note)."""
    try:
        data = open(path, "rb").read()
    except OSError as exc:
        return "", "unreadable: %s" % exc
    chunks = []
    hex_chunks = 0
    for m in re.finditer(rb"stream\r?\n(.*?)endstream", data, re.S):
        blob = m.group(1).rstrip(b"\r\n")
        try:
            decoded = zlib.decompress(blob)
        except zlib.error:
            try:
                decoded = zlib.decompress(blob, -15)
            except zlib.error:
                # Uncompressed content stream: parse the raw bytes
                # when they actually carry text-showing operators.
                # (Silently skipping these loses whole papers.)
                if b"Tj" in blob or b"TJ" in blob:
                    decoded = blob
                else:
                    continue
        s = decoded.decode("latin-1", errors="replace")
        # TJ arrays: [ (a) 10 <hex> (b) ] TJ
        for arr in re.finditer(r"\[(.*?)\]\s*TJ", s, re.S):
            inner = arr.group(1)
            parts = []
            for tok in re.finditer(r"\((?:\\.|[^()\\])*\)|<([0-9A-Fa-f\s]+)>", inner):
                if tok.group(1) is not None:
                    parts.append(_decode_pdf_hex(tok.group(1)))
                    hex_chunks += 1
                else:
                    parts.append(_decode_pdf_literal(tok.group(0)[1:-1]))
            chunks.append("".join(parts))
        s_noarr = re.sub(r"\[(.*?)\]\s*TJ", " ", s, flags=re.S)
        for tok in re.finditer(r"\((?:\\.|[^()\\])*\)\s*(?:Tj|'|\")", s_noarr):
            chunks.append(_decode_pdf_literal(tok.group(0).rsplit(")", 1)[0][1:]))
        for tok in re.finditer(r"<([0-9A-Fa-f\s]+)>\s*(?:Tj|'|\")", s_noarr):
            chunks.append(_decode_pdf_hex(tok.group(1)))
            hex_chunks += 1
    text = "\n".join(c for c in chunks if c.strip())
    note = "hex_operands_decoded=%d" % hex_chunks if hex_chunks else "literal_only"
    return text, note


def extract_year(text, explicit=None):
    """Cue-anchored publication year. Returns (year|None, basis).

    Priority: explicit field > copyright > published/accepted line >
    title-block year (first 600 chars, excluding citation contexts)
    > first front-matter year (first 1500 chars). References-section
    years and citation-context years never win.
    """
    if explicit is not None:
        y = _coerce_year(explicit)
        if y:
            return y, "explicit_field"
    s = str(text or "")
    if not s:
        return None, "no_text"
    m = REFS_HEADING_RE.search(s)
    front = s[:m.start()] if m else s
    m = COPYRIGHT_RE.search(front)
    if m:
        return int(m.group(1)), "copyright_line"
    m = PUBLISHED_RE.search(front)
    if m:
        return int(m.group(1)), "published_line"
    cited = set()
    for rx in CITATION_CTX_RES:
        for cm in rx.finditer(front):
            cited.add(cm.group(1))
    # A "Received/Submitted" year is a submission date, not the
    # publication year; exclude it from the generic zones as well.
    for cm in RECEIVED_RE.finditer(front):
        cited.add(cm.group(1))
    doi_spans = [(dm.start(), dm.end()) for dm in DOI_RE.finditer(front)]
    for zone, basis in ((front[:600], "title_block"),
                        (front[:1500], "front_matter")):
        for ym in YEAR_RE.finditer(zone):
            if ym.group(1) in cited:
                continue
            if any(a <= ym.start() < b for a, b in doi_spans):
                continue
            return int(ym.group(1)), basis
    return None, "no_year_found"


def _coerce_year(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        y = int(value)
        return y if 1900 <= y <= 2100 else None
    m = YEAR_RE.search(str(value or ""))
    return int(m.group(1)) if m else None


# ---------------------------------------------------------------- records

def _split_multi(value):
    if value is None:
        return []
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    return [p.strip() for p in re.split(r"[;；,，、|]", str(value)) if p.strip()]


def normalize_record(raw, source_file, locator):
    """Normalize one raw dict into the canonical record shape.
    Always returns a record dict (possibly with year=None); the
    caller assigns the disposition conclusion."""
    rec = {"id": None, "title": "", "year": None, "year_basis": "missing",
           "authors": [], "venue": "", "citations": 0, "terms": [],
           "abstract": "", "doi": "", "date_type": "",
           "source_file": source_file, "locator": locator,
           "encoding_status": "ok", "term_source": "provided"}
    if not isinstance(raw, dict):
        rec["title"] = str(raw)[:200]
        rec["year_basis"] = "non_object_row"
        return rec
    mapped = {}
    for k, v in raw.items():
        canon = _FIELD_ALIASES.get(_norm_field_key(k)) or \
            _FIELD_ALIASES.get(str(k).strip())
        if canon and canon not in mapped:
            mapped[canon] = v
    rec["id"] = str(mapped["id"]).strip() if mapped.get("id") else None
    title, st = repair_encoding(str(mapped.get("title") or "").strip())
    rec["title"] = title
    rec["encoding_status"] = st
    abstract, st2 = repair_encoding(str(mapped.get("abstract") or "").strip())
    rec["abstract"] = abstract
    if st2 != "ok" and st == "ok":
        rec["encoding_status"] = st2
    rec["authors"] = _split_multi(mapped.get("authors"))
    rec["venue"] = str(mapped.get("venue") or "").strip()
    try:
        rec["citations"] = int(float(mapped.get("citations") or 0))
    except (TypeError, ValueError):
        rec["citations"] = 0
    rec["terms"] = [t.lower() for t in _split_multi(mapped.get("terms"))]
    rec["doi"] = str(mapped.get("doi") or "").strip().lower()
    rec["date_type"] = str(mapped.get("date_type") or "").strip().lower()
    text_for_year = (rec["title"] + "\n" + rec["abstract"])
    year, basis = extract_year(text_for_year, explicit=mapped.get("year"))
    rec["year"] = year
    rec["year_basis"] = basis
    if not rec["terms"]:
        rec["term_source"] = "to_mine"
    return rec


_MINE_STOPWORDS = set(
    "the a an and or of to in for on with by from at as is are was were "
    "be been being using used use via under over into per based study "
    "studies analysis results result research paper work novel new "
    "towards toward between within during through after before "
    "copyright authors author journal volume issue pages proceedings "
    "conference issn doi abstract keywords introduction conclusion "
    "references et al figure table section university department "
    "received accepted published online available".split())

_CJK_STOP_SUBSTRINGS = (
    "本文", "研究", "分析", "进行", "通过", "基于", "利用", "采用",
    "提出", "结果", "表明", "显示", "的", "了", "是", "与", "及",
    "对", "为", "在", "中", "上", "下", "个", "这", "那", "其",
    "之", "也", "都", "而", "但", "或", "研", "究")


def _suffix_prefix_overlap(a, b):
    """Longest overlap where a suffix of a equals a prefix of b."""
    best = 0
    for ov in range(1, min(len(a), len(b)) + 1):
        if a[-ov:] == b[:ov]:
            best = ov
    return best


def mine_terms(records, max_terms=40):
    """Mine candidate terms for records lacking them.

    Three candidate families, each with document frequency >=2:
    (a) 2-3 token phrases with no stopword token (stopword-bearing
    grams like "stability under" fragment topics and are dropped);
    (b) single tokens (len>=3, non-stopword) so one-word topics
    ("perovskite") are tracked instead of fragmenting into phrases;
    (c) CJK substrings of length 3-5 merged by suffix/prefix
    overlap into full topic phrases (卤化物固态 + 固态电解质 ->
    卤化物固态电解质), with generic academic substrings filtered.
    Marks term_source=mined_title_text. Token-boundary safe."""
    phrase_df = Counter()
    unigram_df = Counter()
    cjk_df = Counter()
    per_rec = {}
    for rec in records:
        text = rec["title"] + " " + rec["abstract"]
        toks = tokenize(text)
        phrases = set()
        for n in (2, 3):
            for i in range(len(toks) - n + 1):
                window = toks[i:i + n]
                if all(len(t) >= 3 and t not in _MINE_STOPWORDS
                       and not t.isdigit()
                       and not ("\u4e00" <= t[0] <= "\u9fff")
                       for t in window):
                    phrases.add(" ".join(window))
        unigrams = set(t for t in toks
                       if len(t) >= 3 and t not in _MINE_STOPWORDS
                       and not t.isdigit()
                       and not ("\u4e00" <= t[0] <= "\u9fff"))
        runs = re.findall(r"[\u4e00-\u9fff]+", text)
        cjk = set()
        for run in runs:
            for ln in (3, 4, 5):
                for i in range(len(run) - ln + 1):
                    cand = run[i:i + ln]
                    if any(s in cand for s in _CJK_STOP_SUBSTRINGS):
                        continue
                    cjk.add(cand)
        per_rec[rec["_idx"]] = (phrases, unigrams, runs)
        phrase_df.update(sorted(phrases))
        unigram_df.update(sorted(unigrams))
        cjk_df.update(sorted(cjk))
    kept_phrases = [g for g, c in sorted(phrase_df.items(),
                                         key=lambda kv: (-kv[1], kv[0]))
                    [:max_terms] if c >= 2]
    kept_unigrams = [g for g, c in sorted(unigram_df.items(),
                                          key=lambda kv: (-kv[1], kv[0]))
                     [:20] if c >= 2]
    kept_cjk = []
    for g, c in sorted(cjk_df.items(), key=lambda kv: (-kv[1], -len(kv[0]), kv[0])):
        if c < 2:
            continue
        if any(g in k for k in kept_cjk):
            continue
        merged = False
        for idx_k, k in enumerate(kept_cjk):
            ov = _suffix_prefix_overlap(k, g)
            if ov >= 2:
                kept_cjk[idx_k] = k + g[ov:]
                merged = True
                break
            ov = _suffix_prefix_overlap(g, k)
            if ov >= 2:
                kept_cjk[idx_k] = g + k[ov:]
                merged = True
                break
        if not merged and len(kept_cjk) < 20:
            kept_cjk.append(g)
    kept = set(kept_phrases) | set(kept_unigrams)
    for rec in records:
        if rec["term_source"] == "to_mine":
            phrases, unigrams, runs = per_rec[rec["_idx"]]
            terms = (phrases | unigrams) & kept
            for t in kept_cjk:
                if any(t in run for run in runs):
                    terms.add(t)
            rec["terms"] = sorted(terms)
            rec["term_source"] = "mined_title_text" if rec["terms"] else "none_found"


def _looks_like_record(obj):
    if not isinstance(obj, dict):
        return False
    keys = {_norm_field_key(k) for k in obj.keys()}
    return bool(keys & {"title", "article_title", "paper_title",
                        "题名", "标题", "论文标题", "篇名"})


def _find_record_list(obj, depth=0):
    """First list of record-like dicts under known keys, then any
    nested list of dicts (depth<=3). Returns list or None."""
    if isinstance(obj, list):
        return obj if obj and all(isinstance(x, dict) for x in obj) else None
    if isinstance(obj, dict) and depth <= 3:
        for key in ("records", "papers", "items", "results", "data",
                    "works", "entries", "documents"):
            if isinstance(obj.get(key), list):
                return obj[key]
        for v in obj.values():
            r = _find_record_list(v, depth + 1)
            if r is not None:
                return r
    return None


def _mine_json_text(text, fname):
    records = []
    try:
        data = json.loads(str(text).lstrip("\ufeff"))
    except json.JSONDecodeError:
        return records, "json_parse_failed"
    if isinstance(data, dict) and _looks_like_record(data):
        return [normalize_record(data, fname, "json_single")], "ok"
    if isinstance(data, dict):
        found = _find_record_list(data)
        if found is None:
            return records, "json_no_record_list"
        data = found
    if not isinstance(data, list):
        return records, "json_not_a_list"
    for i, item in enumerate(data):
        records.append(normalize_record(item, fname, "json[%d]" % i))
    return records, "ok"


def _mine_jsonl_text(text, fname):
    records = []
    bad = 0
    for i, line in enumerate(text.splitlines()):
        line = line.strip()
        if not line:
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            # A malformed line is still a mined unit: it receives a
            # rejected_with_reason disposition instead of vanishing.
            bad += 1
            rec = normalize_record({"title": line[:120]}, fname,
                                   "line %d" % (i + 1))
            rec["year"] = None
            rec["year_basis"] = "jsonl_parse_failed"
            records.append(rec)
            continue
        records.append(normalize_record(item, fname, "line %d" % (i + 1)))
    if not records:
        return records, "jsonl_empty"
    return records, "ok" if not bad else "ok_with_%d_unparseable_lines" % bad


def _mine_csv_text(text, fname, delim):
    records = []
    if delim == ",":
        header = text.splitlines()[0] if text.splitlines() else ""
        if header.count(";") > header.count(","):
            delim = ";"
    reader = csv.DictReader(io.StringIO(text), delimiter=delim)
    if not reader.fieldnames:
        return records, "csv_no_header"
    for i, row in enumerate(reader):
        records.append(normalize_record(row, fname, "row %d" % (i + 2)))
    return records, "ok" if records else "csv_empty"


def _mine_bibtex_text(text, fname):
    records = []
    i = 0
    while True:
        m = re.search(r"@\w+\s*\{", text[i:])
        if not m:
            break
        start = i + m.end()
        depth = 1
        j = start
        while j < len(text) and depth > 0:
            if text[j] == "{":
                depth += 1
            elif text[j] == "}":
                depth -= 1
            j += 1
        body = text[start:j - 1]
        i = j
        fields = {}
        for fm in re.finditer(r"(\w+)\s*=\s*(\{(?:[^{}]|\{[^{}]*\})*\}|\"[^\"]*\"|[^,]+)", body):
            val = fm.group(2).strip().strip("{}").strip('"').strip()
            fields[fm.group(1).lower()] = val
        raw = {"title": fields.get("title", ""), "year": fields.get("year", ""),
               "author": fields.get("author", "").replace(" and ", "; "),
               "journal": fields.get("journal") or fields.get("booktitle", ""),
               "keywords": fields.get("keywords", ""),
               "abstract": fields.get("abstract", ""), "doi": fields.get("doi", "")}
        records.append(normalize_record(raw, fname, "bibtex_entry"))
    return records, "ok" if records else "bibtex_empty"


def _mine_ris_text(text, fname):
    records = []
    cur = {}
    for line in text.splitlines():
        m = re.match(r"^([A-Z0-9]{2})\s*-\s*(.*)$", line)
        if not m:
            continue
        tag, val = m.group(1), m.group(2).strip()
        if tag == "TY":
            cur = {}
        elif tag in ("TI", "T1"):
            cur["title"] = val
        elif tag in ("PY", "Y1"):
            cur["year"] = val
        elif tag == "AU":
            cur.setdefault("authors", []).append(val)
        elif tag in ("JO", "JF", "T2"):
            cur["venue"] = val
        elif tag == "KW":
            cur.setdefault("terms", []).append(val)
        elif tag == "AB":
            cur["abstract"] = val
        elif tag == "DO":
            cur["doi"] = val
        elif tag == "ER" and cur:
            records.append(normalize_record(cur, fname, "ris_record"))
            cur = {}
    if cur:
        records.append(normalize_record(cur, fname, "ris_record"))
    return records, "ok" if records else "ris_empty"


def _mine_markdown_text(text, fname):
    records = []
    # tables with a title-ish header
    lines = text.splitlines()
    for li, line in enumerate(lines):
        if line.strip().startswith("|") and "---" not in line:
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            joined = " ".join(cells)
            ym = YEAR_RE.search(joined)
            if ym and len(cells) >= 2 and len(cells[0]) >= 8:
                records.append(normalize_record(
                    {"title": cells[0], "year": ym.group(1),
                     "abstract": joined}, fname, "md_table_line_%d" % (li + 1)))
    # reference-list lines after a References heading: author-year or DOI
    m = REFS_HEADING_RE.search(text)
    if m:
        for li, line in enumerate(text[m.end():].splitlines()):
            line = line.strip().lstrip("-*0123456789.[] ")
            if len(line) < 20:
                continue
            if YEAR_RE.search(line) or DOI_RE.search(line):
                ym = YEAR_RE.search(line)
                records.append(normalize_record(
                    {"title": line[:160], "year": ym.group(1) if ym else "",
                     "abstract": line}, fname, "md_reference_line_%d" % (li + 1)))
    return records, "ok" if records else "markdown_no_records"


def _mine_pdf(path, fname):
    text, note = pdf_text(path)
    if not text.strip():
        return [], "pdf_no_text_layer (%s); repair: OCR or transcribe manually" % note
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    title = ""
    for ln in lines[:12]:
        low = ln.lower()
        if any(k in low for k in ("journal", "proceedings", "copyright", "©",
                                  "volume", "issn", "doi")):
            continue
        if len(ln) >= 12:
            title = ln[:200]
            break
    year, basis = extract_year(text)
    rec = normalize_record(
        {"title": title or fname, "year": year if year else "",
         "abstract": text[:6000]}, fname, "pdf_paper (%s)" % note)
    rec["year"] = year
    rec["year_basis"] = basis
    records = [rec]
    m = REFS_HEADING_RE.search(text)
    if m:
        for li, line in enumerate(text[m.end():].splitlines()):
            line = line.strip()
            if len(line) >= 25 and (YEAR_RE.search(line) or DOI_RE.search(line)):
                ym = YEAR_RE.search(line)
                records.append(normalize_record(
                    {"title": line[:160], "year": ym.group(1) if ym else "",
                     "abstract": line}, fname, "pdf_reference_%d" % (li + 1)))
    return records, "ok (%s)" % note


def mine_inputs(input_dir, skip_names=("case.json", "task.md")):
    """Mine every file under input_dir. Returns (records, inventory).

    Every file is accounted for in the inventory: mined (with count)
    or unmined (with a repair action). Nothing is silently skipped.
    """
    records = []
    inventory = []
    if not os.path.isdir(input_dir):
        return records, [{"file": str(input_dir), "status": "missing_dir",
                          "records": 0,
                          "repair": "check --input-dir path"}]
    for root, _dirs, files in os.walk(input_dir):
        for fname in sorted(files):
            path = os.path.join(root, fname)
            rel = os.path.relpath(path, input_dir)
            if fname in skip_names:
                inventory.append({"file": rel, "status": "case_file",
                                  "records": 0, "repair": ""})
                continue
            ext = os.path.splitext(fname)[1].lower()
            try:
                if ext == ".pdf":
                    recs, status = _mine_pdf(path, rel)
                else:
                    raw = open(path, "rb").read()
                    try:
                        # utf-8-sig strips an Excel BOM that would
                        # otherwise poison the first header/JSON token
                        text = raw.decode("utf-8-sig")
                        enc_note = "utf-8"
                    except UnicodeDecodeError:
                        text = raw.decode("utf-8-sig", errors="replace")
                        enc_note = "utf-8_with_replacements"
                    if ext == ".json":
                        recs, status = _mine_json_text(text, rel)
                    elif ext == ".jsonl":
                        recs, status = _mine_jsonl_text(text, rel)
                    elif ext == ".csv":
                        recs, status = _mine_csv_text(text, rel, ",")
                    elif ext == ".tsv":
                        recs, status = _mine_csv_text(text, rel, "\t")
                    elif ext == ".bib":
                        recs, status = _mine_bibtex_text(text, rel)
                    elif ext == ".ris":
                        recs, status = _mine_ris_text(text, rel)
                    elif ext in (".md", ".txt"):
                        recs, status = _mine_markdown_text(text, rel)
                    else:
                        recs, status = [], "unsupported_extension; repair: convert to JSON/CSV/BibTeX/RIS/Markdown"
                    status = status + " [%s]" % enc_note
            except Exception as exc:  # mining must never crash the run
                recs, status = [], "mining_error: %s; repair: inspect file" % exc
            records.extend(recs)
            inventory.append({"file": rel, "status": status,
                              "records": len(recs),
                              "repair": "" if recs else status})
    for idx, rec in enumerate(records):
        rec["_idx"] = idx
        if not rec["id"]:
            rec["id"] = "M%03d" % (idx + 1)
    # Record ids must be unique across files: two exports can both
    # carry id "1" for different papers, which would collapse
    # record_id references downstream. Disambiguate repeats.
    seen_ids = {}
    for rec in records:
        if rec["id"] in seen_ids:
            seen_ids[rec["id"]] += 1
            rec["id"] = "%s#%d" % (rec["id"], seen_ids[rec["id"]])
        else:
            seen_ids[rec["id"]] = 1
    mine_terms(records)
    return records, inventory


def dedupe(records):
    """Assign every record exactly one disposition conclusion:
    used / duplicate_merged / rejected_with_reason. Returns
    (used_records, dispositions) where dispositions covers all
    input records exactly once (conservation)."""
    seen_doi = {}
    seen_title = {}
    by_id = {}
    used = []
    dispositions = []
    for rec in records:
        title_key = " ".join(tokenize(rec["title"]))[:120]
        dup_of = None
        if rec["doi"] and rec["doi"] in seen_doi:
            dup_of = seen_doi[rec["doi"]]
        elif title_key and (title_key, rec["year"]) in seen_title:
            dup_of = seen_title[(title_key, rec["year"])]
        if dup_of:
            # Merge, don't just drop: a duplicate from a richer
            # export may carry the terms/venue/citations the kept
            # copy lacks. Enrich the kept record in place.
            kept = by_id[dup_of]
            enriched = []
            for t in rec["terms"]:
                if t not in kept["terms"]:
                    kept["terms"].append(t)
                    enriched.append("terms")
            if rec["authors"] and not kept["authors"]:
                kept["authors"] = list(rec["authors"])
                enriched.append("authors")
            if rec["venue"] and not kept["venue"]:
                kept["venue"] = rec["venue"]
                enriched.append("venue")
            if rec["citations"] > kept["citations"]:
                kept["citations"] = rec["citations"]
                enriched.append("citations")
            if rec["abstract"] and not kept["abstract"]:
                kept["abstract"] = rec["abstract"]
                enriched.append("abstract")
            if rec["doi"] and not kept["doi"]:
                kept["doi"] = rec["doi"]
                enriched.append("doi")
            if "terms" in enriched and rec["term_source"] == "provided":
                kept["term_source"] = "provided"
            dispositions.append({
                "id": rec["id"], "disposition": "duplicate_merged",
                "conclusion": "duplicate of %s; merged, counted once%s"
                              % (dup_of,
                                 ("; merged fields: %s"
                                  % ", ".join(sorted(set(enriched))))
                                 if enriched else ""),
                "source_file": rec["source_file"], "locator": rec["locator"]})
            continue
        if not rec["title"].strip():
            dispositions.append({
                "id": rec["id"], "disposition": "rejected_with_reason",
                "conclusion": "rejected: missing title",
                "source_file": rec["source_file"], "locator": rec["locator"]})
            continue
        if rec["year"] is None:
            dispositions.append({
                "id": rec["id"], "disposition": "rejected_with_reason",
                "conclusion": "rejected: no publication year found "
                              "(basis=%s); excluded from trend statistics, "
                              "not re-dated" % rec["year_basis"],
                "source_file": rec["source_file"], "locator": rec["locator"]})
            continue
        if rec["doi"]:
            seen_doi[rec["doi"]] = rec["id"]
        seen_title[(title_key, rec["year"])] = rec["id"]
        by_id[rec["id"]] = rec
        used.append(rec)
        dispositions.append({
            "id": rec["id"], "disposition": "used",
            "conclusion": "used in trend statistics (year=%s via %s)"
                          % (rec["year"], rec["year_basis"]),
            "source_file": rec["source_file"], "locator": rec["locator"]})
    return used, dispositions
