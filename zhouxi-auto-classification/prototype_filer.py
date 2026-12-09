#!/usr/bin/env python3
"""Hierarchical prototype-centroid filing for research libraries (zhouxi line).

Method (distinct from rule-score classification):
  1. Taxonomy induction into a 3-level tree: L1 domain -> L2 subtopic -> facets
     (document type, year). A supplied taxonomy is kept verbatim at L1; L2
     subtopics are induced from discriminative phrases. Without a supplied
     taxonomy, L1 domains are induced by TF-IDF agglomerative clustering.
  2. Prototype-centroid classification: each category gets a TF-IDF centroid
     built from its seed documents (positive examples / strong title-keyword
     matches) plus its inclusion phrases, and a negative centroid from its
     exclusion phrases / negative examples. Items are scored by cosine to
     the centroid minus a negative-centroid penalty, with negation-aware
     vetoes and word-boundary (anti-substring) term handling.
  3. Placement planning: every item receives a final placement conclusion —
     a target folder (L1/L2/doc-type/year), a collision-free new filename,
     and a conflict verdict (duplicate / version / name collision / none).
     Originals are never moved; organized copies are written and hash-checked.

Commands:
  init   inventory + extract + induce + classify + write a contract-complete
         result set immediately; prints MISSING.
  build  apply the single flat decisions file (decisions.json) and reassemble;
         prints MISSING.
  verify independently re-check coverage, contract, placement and hashes.

Standard library only. Deterministic: same inputs -> byte-identical outputs.
"""
import argparse, csv, hashlib, io, json, math, os, re, shutil, sys, unicodedata, zipfile, zlib
from collections import Counter, defaultdict
from pathlib import Path

# ---------------------------------------------------------------- utilities
def norm(s):
    if not s: return ""
    s = unicodedata.normalize("NFKC", str(s)).casefold()
    s = re.sub(r"[^\w\u4e00-\u9fff]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()

def tokens(s):
    """Latin word tokens + CJK bigrams. Word boundaries are intrinsic, so a
    substring trap ('art' inside 'particle') can never produce a token."""
    t = norm(s); out = []
    for w in t.split():
        if re.search(r"[\u4e00-\u9fff]", w):
            chars = [c for c in w if "\u4e00" <= c <= "\u9fff"]
            lat = re.sub(r"[\u4e00-\u9fff]", " ", w).split()
            out += lat
            out += [chars[i] + chars[i+1] for i in range(len(chars)-1)] or chars
        else:
            out.append(w)
    return [x for x in out if len(x) > 1 or re.search(r"[\u4e00-\u9fff]", x)]

STOP = set("the a an and or of for with in on to from by at is are was were be been this that these those we our it its as using used use based study studies research paper article journal volume pages pp et al".split())

def stem(t):
    """Light Latin stemming (batteries->battery, studies->study,
    vehicles->vehicle). v4: used ONLY for tag canonicalization and
    evidence-sentence retrieval — scoring tokens are unstemmed (v1口径).
    CJK bigrams and short tokens pass through unchanged."""
    if len(t) <= 3 or re.search(r"[\u4e00-\u9fff]", t): return t
    if t in ("diabetes", "analysis", "thesis", "status", "series", "species"): return t
    if t.endswith("ies") and len(t) > 4: return t[:-3] + "y"
    if re.search(r"(ses|xes|zes|ches|shes)$", t) and len(t) > 4: return t[:-2]
    if t.endswith("s") and not t.endswith(("ss", "us", "is")): return t[:-1]
    return t

def content_tokens(s):
    # v4: scoring tokens are unstemmed (v1口径 restored). The v3 light
    # stemming merged morphological variants inside every TF-IDF vector,
    # which changed scores/margins batch-wide; v4 keeps stem() only for
    # tag canonicalization and evidence-sentence retrieval, never scoring.
    return [t for t in tokens(s) if t not in STOP]

# Generic research-paraphrase synonyms. v4: this layer is ANNOTATION ONLY.
# It records which inclusion phrases an item reaches only through a
# paraphrase/abbreviation (synonym_support_phrases) as review evidence;
# it never expands scoring vectors and never adds score (v3 did both,
# which changed the classification口径; v4 restores the v1口径).
SYNONYMS = {
    "submersible": ["underwater", "vehicle"],
    "auv": ["autonomous", "underwater", "vehicle"],
    "uuv": ["autonomous", "underwater", "vehicle"],
    "unmanned": ["autonomous"],
    "driverless": ["autonomous"],
    "robotic": ["autonomous"],
    "ocean floor": ["seabed"],
    "sea floor": ["seabed"],
    "seafloor": ["seabed"],
    "ocean bottom": ["seabed"],
    "bottom topography": ["bathymetry", "seabed"],
    "acoustic imaging": ["sonar"],
    "acoustic sensor": ["sonar"],
    "acoustic sensors": ["sonar"],
    "echo sounder": ["sonar"],
    "energy storage": ["battery"],
    "accumulator": ["battery"],
    "dietary": ["diet", "nutrition"],
    "clinical trial": ["randomized", "trial"],
    "larvae": ["larval"],
    "dispersion": ["dispersal"],
    "seabed terrain": ["seabed", "bathymetry"],
}

def synonym_expansion(normed_text):
    """Canonical tokens for synonym phrases present in normalized text.
    Annotation-layer helper only (v4): used to detect synonym-reached
    inclusion phrases for the review record, never for scoring."""
    out = []
    for phrase, canon in SYNONYMS.items():
        if re.search(r"(?<![\w])" + re.escape(phrase) + r"(?![\w])", normed_text):
            out += list(canon)
    return out

def abbreviation_map(texts):
    """Batch-derived abbreviation expansions: 'autonomous underwater
    vehicle (AUV)' in any item lets an AUV-only item reach the prototype."""
    amap = {}
    for t in texts:
        for m in re.finditer(r"([A-Za-z][A-Za-z\- ]{4,60}?)\s*\(([A-Z]{2,6})\)", t or ""):
            abbr = m.group(2).casefold()
            expansion = content_tokens(m.group(1))
            if expansion and abbr not in amap: amap[abbr] = expansion
    return amap

def abbreviation_expansion(normed_text, amap):
    """Annotation-layer helper only (v4): abbreviation-reached tokens for
    the synonym-support record, never for scoring."""
    out = []
    toks = set(normed_text.split())
    for abbr, expansion in amap.items():
        if abbr in toks: out += list(expansion)
    return out

def annotation_token_set(blob, amap):
    """Tokens reachable through the synonym/abbreviation annotation layer
    (direct content tokens plus paraphrase expansions). Used ONLY to
    record synonym_support_phrases; classification scores never see it."""
    nt = norm(blob)
    return set(content_tokens(blob)) | set(synonym_expansion(nt)) | set(abbreviation_expansion(nt, amap))

def slug(s, maxw=8):
    t = unicodedata.normalize("NFKC", str(s or ""))
    t = re.sub(r"[^\w\u4e00-\u9fff]+", "-", t).strip("-")
    parts = [p for p in t.split("-") if p]
    out = "-".join(parts[:maxw]) or "untitled"
    # Byte cap: a spaceless CJK title is one huge token; filenames/folders
    # must stay well under filesystem byte limits.
    while len(out.encode("utf-8")) > 120 and len(out) > 1:
        out = out[:-1].rstrip("-")
    return out or "untitled"

def sha256_bytes(b): return hashlib.sha256(b).hexdigest()

def load_json(p, default=None):
    try: return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception: return default

def write_json(p, obj):
    Path(p).parent.mkdir(parents=True, exist_ok=True)
    Path(p).write_text(json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")

DOI_RE = re.compile(r"10\.\d{4,9}/[^\s\"'<>]+")
def clean_doi(d):
    if not d: return None
    d = str(d).strip().casefold()
    for p in ("https://doi.org/", "http://doi.org/", "doi.org/", "doi:"):
        if d.startswith(p): d = d[len(p):]
    d = d.rstrip(".,;)")
    return d or None

# ---------------------------------------------------------------- extraction
MOJIBAKE_RE = re.compile(r"(?:Ã[\u0080-\u00ff]|Â[\u0080-\u00bf]|â€.|ðŸ.|ï¿½|ï»¿|\ufffd)")
def mojibake_ratio(t):
    """Share of characters in UTF-8-misdecoded-as-Latin-1 mojibake sequences
    (e.g. Ã©, â€™, ï¿½ re-encoded as UTF-8). Lets UTF-8-safe shipped samples
    still register as encoding-damaged without carrying invalid bytes."""
    if not t: return 0.0
    return sum(len(m.group(0)) for m in MOJIBAKE_RE.finditer(t)) / len(t)

def decode_bytes(b):
    """Return (text, encoding, damaged_ratio). Tries utf-8, gb18030, latin-1.
    A clean UTF-8 decode that carries mojibake sequences is flagged as
    utf-8-mojibake with the mojibake share as its damaged ratio."""
    for enc in ("utf-8", "gb18030"):
        try:
            t = b.decode(enc)
            bad = sum(1 for c in t if ord(c) == 0xFFFD or (ord(c) < 32 and c not in "\n\t\r"))
            ratio = bad / max(len(t), 1)
            moji = mojibake_ratio(t)
            if moji > ratio:
                return t, f"{enc}-mojibake", moji
            return t, enc, ratio
        except Exception:
            continue
    t = b.decode("latin-1")
    bad = sum(1 for c in t if 0x80 <= ord(c) <= 0x9F)
    return t, "latin-1-fallback", (bad / max(len(t), 1) + 0.02)

def _literal_bytes(raw):
    """Decode a PDF literal-string body (escapes resolved) to text."""
    def _esc(m):
        e = m.group(1)
        if e.isdigit(): return bytes([int(e, 8) & 0xFF])
        return {"n": b"\n", "r": b"\r", "t": b"\t", "b": b"\b", "f": b"\f"}.get(e, e.encode("latin-1", "ignore"))
    b = re.sub(rb"\\([0-7]{1,3}|.)", _esc, raw, flags=re.S)
    if b.startswith(b"\xfe\xff"):
        return b[2:].decode("utf-16-be", "ignore")
    return b.decode("utf-8", "ignore")

def _parse_tounicode(streams):
    """Build {code: text} from ToUnicode CMaps (bfchar/bfrange) in streams."""
    cmap, width = {}, 2
    def dst_text(hx):
        hx = re.sub(r"\s", "", hx)
        if not hx: return ""
        raw = bytes.fromhex(hx) if len(hx) % 2 == 0 else b""
        if len(raw) >= 2 and len(raw) % 2 == 0:
            try: return raw.decode("utf-16-be")
            except Exception: pass
        return raw.decode("utf-8", "ignore")
    for data in streams:
        if b"beginbfchar" not in data and b"beginbfrange" not in data: continue
        t = data.decode("latin-1", "ignore")
        m = re.search(r"begincodespacerange\s*<([0-9A-Fa-f]+)>", t)
        if m: width = max(1, len(m.group(1)) // 2)
        for sec in re.findall(r"beginbfchar(.*?)endbfchar", t, re.S):
            for src, dst in re.findall(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", sec):
                cmap[int(src, 16)] = dst_text(dst)
        for sec in re.findall(r"beginbfrange(.*?)endbfrange", t, re.S):
            for lo, hi, dst in re.findall(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", sec):
                lo_i, hi_i, base = int(lo, 16), int(hi, 16), dst_text(dst)
                if base and hi_i - lo_i < 4096:
                    for code in range(lo_i, hi_i + 1):
                        cmap[code] = base[:-1] + chr(ord(base[-1]) + code - lo_i) if base else ""
            for lo, hi, arr in re.findall(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*\[(.*?)\]", sec, re.S):
                lo_i = int(lo, 16)
                for j, dst in enumerate(re.findall(r"<([0-9A-Fa-f]+)>", arr)):
                    cmap[lo_i + j] = dst_text(dst)
    return cmap, width

def _hex_text(hx, cmap, width):
    hx = re.sub(rb"\s", b"", hx)
    if len(hx) % 2: hx += b"0"
    if cmap:
        step = width * 2
        out = []
        for i in range(0, len(hx) - step + 1, step):
            try: out.append(cmap.get(int(hx[i:i+step], 16), ""))
            except Exception: pass
        return "".join(out)
    try: raw = bytes.fromhex(hx.decode())
    except Exception: return ""
    if raw.startswith(b"\xfe\xff"): return raw[2:].decode("utf-16-be", "ignore")
    if len(raw) >= 4 and len(raw) % 2 == 0 and raw[0] == 0:
        return raw.decode("utf-16-be", "ignore")
    return raw.decode("utf-8", "ignore")

def pdf_text(b):
    out = []
    # Info dict (trailer-referenced object only, simplified: last /Info ref)
    info = {}
    m = re.search(rb"/Info\s+(\d+)\s+\d+\s+R", b)
    if m:
        om = re.search(rb"(?m)^" + m.group(1) + rb"\s+\d+\s+obj(.*?)endobj", b, re.S)
        seg = om.group(1) if om else b""
        for key in (b"Title", b"Author", b"Keywords", b"CreationDate"):
            km = re.search(rb"/" + key + rb"\s*\((?:\\.|[^\\()])*\)", seg)
            if km:
                raw = km.group(0)
                inner = raw[raw.find(b"(")+1:-1]
                info[key.decode()] = _literal_bytes(inner).strip()
    # XMP
    xm = re.search(rb"<x:xmpmeta.*?</x:xmpmeta>", b, re.S)
    if xm:
        x = xm.group(0).decode("utf-8", "ignore")
        t = re.search(r"<dc:title>.*?<rdf:li[^>]*>(.*?)</rdf:li>", x, re.S)
        if t: info.setdefault("Title", re.sub(r"<[^>]+>", "", t.group(1)).strip())
        d = re.search(r"prism:doi[^>]*>([^<]+)<", x)
        if d: info["DOI"] = d.group(1).strip()
    encrypted = b"/Encrypt" in b
    streams = []
    for sm in re.finditer(rb"stream\r?\n(.*?)endstream", b, re.S):
        data = sm.group(1)
        try: data = zlib.decompress(data)
        except Exception: pass
        streams.append(data)
    cmap, width = _parse_tounicode(streams)
    for data in streams:
        if b"beginbfchar" in data or b"beginbfrange" in data: continue
        for tm in re.finditer(rb"\((?:\\.|[^\\()])*\)\s*Tj|<([0-9A-Fa-f\s]+)>\s*Tj|\[(.*?)\]\s*TJ", data, re.S):
            if tm.group(1):
                out.append(_hex_text(tm.group(1), cmap, width))
            elif tm.group(2) is not None:
                for pm in re.finditer(rb"\((?:\\.|[^\\()])*\)|<([0-9A-Fa-f\s]+)>", tm.group(2), re.S):
                    if pm.group(1): out.append(_hex_text(pm.group(1), cmap, width))
                    else: out.append(_literal_bytes(pm.group(0)[1:-1]))
            else:
                seg = tm.group(0)
                for pm in re.finditer(rb"\((?:\\.|[^\\()])*\)", seg):
                    out.append(_literal_bytes(pm.group(0)[1:-1]))
    text = " ".join(out)
    # glyph-noise gate: mostly non-word chars -> no text layer
    if text:
        words = len(re.findall(r"[A-Za-z\u4e00-\u9fff]{2,}", text))
        if words < 3: text = ""
    return text, info, encrypted

def docx_text(b):
    try:
        z = zipfile.ZipFile(io.BytesIO(b))
        xml = z.read("word/document.xml").decode("utf-8", "ignore")
        return re.sub(r"<[^>]+>", " ", xml)
    except Exception:
        return ""

def office_zip_text(b, name_patterns):
    """Text from OOXML parts (xlsx shared strings/sheets, pptx slides)."""
    try:
        z = zipfile.ZipFile(io.BytesIO(b))
        parts = []
        for name in z.namelist():
            if any(re.match(pat, name) for pat in name_patterns):
                xml = z.read(name).decode("utf-8", "ignore")
                parts.append(re.sub(r"<[^>]+>", " ", xml))
        return " ".join(parts)
    except Exception:
        return ""

LABEL_RE = {
    "title": re.compile(r"(?im)^[ \t]*(?:title|标题)[ \t]*[:：][ \t]*(.+)$"),
    "authors": re.compile(r"(?im)^[ \t]*(?:authors?|作者)[ \t]*[:：][ \t]*(.+)$"),
    "year": re.compile(r"(?im)^[ \t]*(?:year|年份)[ \t]*[:：][ \t]*(\d{4})"),
    "venue": re.compile(r"(?im)^[ \t]*(?:venue|journal|期刊|会议)[ \t]*[:：][ \t]*(.+)$"),
    "keywords": re.compile(r"(?im)^[ \t]*(?:keywords?|关键词)[ \t]*[:：][ \t]*(.+)$"),
    "abstract": re.compile(r"(?im)^[ \t]*(?:abstract|摘要)[ \t]*[:：][ \t]*(.+)$"),
    "doi": re.compile(r"(?im)^[ \t]*doi[ \t]*[:：][ \t]*(\S+)"),
    "version": re.compile(r"(?im)^[ \t]*(?:version|版本)[ \t]*[:：][ \t]*(.+)$"),
}
YEAR_EVENTS = [
    ("published", re.compile(r"(?i)(?:published(?: online)?|publication date|正式发表)[^\d]{0,20}(\d{4})")),
    ("accepted", re.compile(r"(?i)(?:accepted|录用)[^\d]{0,20}(\d{4})")),
    ("received", re.compile(r"(?i)(?:received|投稿)[^\d]{0,20}(\d{4})")),
    ("reprint", re.compile(r"(?i)(?:reprint|重印)[^\d]{0,20}(\d{4})")),
    ("copyright", re.compile(r"(?i)(?:copyright|©)[^\d]{0,10}(\d{4})")),
]

def extract_year(text, fields):
    """Year with provenance: publication beats accepted/received/reprint."""
    events = {}
    for name, rx in YEAR_EVENTS:
        m = rx.search(text or "")
        if m: events[name] = int(m.group(1))
    if fields.get("year"):
        ly = int(fields["year"])
        # A labeled year that merely repeats the reprint/received/accepted/
        # copyright event loses to an explicit publication event.
        if "published" in events and events["published"] != ly and \
                ly in {events.get(k) for k in ("reprint", "received", "accepted", "copyright")}:
            return events["published"], "year_event:published_over_labeled_event_year", events
        return ly, "labeled_year_field", events
    for name in ("published", "accepted", "copyright", "received", "reprint"):
        if name in events:
            return events[name], f"year_event:{name}", events
    m = re.search(r"\b(19|20)\d{2}\b", text or "")
    if m: return int(m.group(0)), "bare_year_in_text", events
    return None, None, events

VERSION_CUES = [
    ("preprint", re.compile(r"(?i)\b(preprint|arxiv|not peer[- ]reviewed|预印本)\b")),
    ("supplement", re.compile(r"(?i)\b(supplement(?:ary)? (?:information|material|data)|补充材料)\b")),
    ("revised", re.compile(r"(?i)\b(revised version|revision|修订版)\b")),
    ("published", re.compile(r"(?i)\b(published version|version of record|正式版)\b")),
]
# Self-referential version signals vs mere mentions. A preprint that says
# "a revised version has been submitted" is still a preprint; a published
# paper that says "supplementary information is available online" is not a
# supplement. Strong self cues therefore outrank mention-level cues.
STRONG_PREPRINT = re.compile(r"(?i)\bnot peer[- ]reviewed\b|未经同行评审|this preprint|preprint version|arxiv\s*:\s*\d|arxiv\.org|预印本|posted (?:on|to) (?:a )?preprint")
SUPPLEMENT_MENTION = re.compile(r"(?i)supplement(?:ary)? (?:information|material|data) (?:is|are) (?:available|provided|accessible)")
PUBLISHED_STRONG = re.compile(r"(?i)\bpublished version\b|version of record|正式版|正式发表|journal version|published in\b")

def detect_version(text, fields):
    v = (fields.get("version") or "").casefold()
    for name, rx in VERSION_CUES:
        if rx.search(v): return name, "labeled_version_field"
    t = text or ""
    title = fields.get("title") or ""
    if STRONG_PREPRINT.search(t): return "preprint", "text_cue_strong_self"
    cues = dict(VERSION_CUES)
    # Supplement as a document kind needs a self cue: the title says so, or
    # the text presents supplementary material without an availability
    # mention ("supplementary information is available online" is a
    # published paper pointing at its supplement, not a supplement).
    if cues["supplement"].search(title): return "supplement", "title_cue"
    if cues["supplement"].search(t) and not SUPPLEMENT_MENTION.search(t):
        return "supplement", "text_cue"
    if PUBLISHED_STRONG.search(t): return "published", "text_cue_strong_self"
    if cues["revised"].search(t): return "revised", "text_cue"
    if cues["preprint"].search(t): return "preprint", "text_cue"
    if cues["published"].search(t): return "published", "text_cue"
    return "unknown", None

def parse_fields(text):
    f = {}
    for k, rx in LABEL_RE.items():
        m = rx.search(text or "")
        if m: f[k] = m.group(1).strip()
    if "abstract" not in f and text:
        paras = [p.strip() for p in re.split(r"\n\s*\n", text) if len(p.strip()) > 80]
        if paras: f["abstract"] = paras[0][:1200]; f["_abstract_source"] = "first_paragraph"
    if "title" not in f and text:
        lines = [l.strip() for l in text.splitlines() if l.strip()]
        if lines and len(lines[0]) < 200 and not lines[0].startswith("["):
            f["title"] = lines[0]; f["_title_source"] = "first_line"
    return f

def bib_fields(text):
    f = {}
    for key, pat in (("title", r"title\s*=\s*[{](.+?)[}]"),
                     ("venue", r"(?:journal|booktitle)\s*=\s*[{](.+?)[}]"),
                     ("keywords", r"keywords\s*=\s*[{](.+?)[}]"),
                     ("abstract", r"abstract\s*=\s*[{](.+?)[}]")):
        m = re.search(pat, text, re.S | re.I)
        if m: f[key] = re.sub(r"\s+", " ", m.group(1)).strip()
    m = re.search(r"author\s*=\s*[{](.+?)[}]", text, re.S | re.I)
    if m: f["authors"] = m.group(1).replace(" and ", "; ").strip()
    m = re.search(r"year\s*=\s*[{]?(\d{4})", text, re.I)
    if m: f["year"] = m.group(1)
    m = re.search(r"doi\s*=\s*[{](.+?)[}]", text, re.S | re.I)
    if m: f["doi"] = m.group(1).strip()
    return f

def ris_fields(text):
    """RIS reference-manager export: TY/TI/AU/PY/JO/KW/AB/DO tag lines."""
    f, authors, keywords = {}, [], []
    for line in (text or "").splitlines():
        m = re.match(r"^([A-Z][A-Z0-9])\s+-\s*(.*)$", line.strip())
        if not m: continue
        tag, val = m.group(1), m.group(2).strip()
        if tag in ("TI", "T1") and val: f["title"] = val
        elif tag in ("AU", "A1") and val: authors.append(val)
        elif tag in ("PY", "Y1") and val:
            ym = re.search(r"(\d{4})", val)
            if ym: f["year"] = ym.group(1)
        elif tag in ("JO", "JF", "JA", "T2") and val: f["venue"] = val
        elif tag == "KW" and val: keywords.append(val)
        elif tag in ("AB", "N2") and val: f["abstract"] = val
        elif tag == "DO" and val: f["doi"] = val
    if authors: f["authors"] = "; ".join(authors)
    if keywords: f["keywords"] = "; ".join(keywords)
    return f

def extract_file(path, rel):
    b = Path(path).read_bytes()
    ext = Path(path).suffix.casefold()
    rec = {"path": rel, "ext": ext, "size": len(b), "sha256": sha256_bytes(b),
           "mode_octal": oct(os.stat(path).st_mode & 0o777),
           "readable": os.access(path, os.R_OK), "writable": os.access(path, os.W_OK)}
    text, enc, damaged, note = "", None, 0.0, None
    info = {}
    try:
        if ext == ".pdf":
            text, info, encrypted = pdf_text(b)
            enc = "pdf"
            if encrypted and not text: note = "pdf-encrypted-no-text"
            elif not text: note = "pdf-no-text-layer"
        elif ext in (".docx",):
            text, enc = docx_text(b), "docx-xml"
            if not text.strip(): note = "office-no-text"
        elif ext in (".xlsx",):
            text, enc = office_zip_text(b, [r"xl/sharedStrings\.xml", r"xl/worksheets/.*\.xml"]), "xlsx-xml"
            if not text.strip(): note = "office-no-text"
        elif ext in (".pptx",):
            text, enc = office_zip_text(b, [r"ppt/slides/.*\.xml", r"ppt/notesSlides/.*\.xml"]), "pptx-xml"
            if not text.strip(): note = "office-no-text"
        elif ext in (".txt", ".md", ".csv", ".json", ".bib", ".ris", ".tex", ""):
            if b"\x00" in b[:8192]:
                note = "binary_no_text"
            else:
                text, enc, damaged = decode_bytes(b)
        else:
            note = "unsupported_format"
    except Exception as e:
        note = f"extraction_failed:{type(e).__name__}"
    if damaged > 0.005: note = (note + ";" if note else "") + f"encoding_damaged:{enc}"
    fields = {}
    if text:
        if ext == ".bib": fields = bib_fields(text)
        elif ext == ".ris" or re.match(r"\s*TY\s+-", text): fields = ris_fields(text)
        else: fields = parse_fields(text)
    # PDF metadata fills only what text lacks (records outrank it at merge)
    pdf_fields = []
    for k, ik in (("title", "Title"), ("authors", "Author"), ("keywords", "Keywords"), ("doi", "DOI")):
        if k not in fields and info.get(ik):
            v = info[ik]
            if k == "title" and (len(v) < 8 or v.casefold().startswith(("microsoft word", "untitled")) or v == Path(rel).stem):
                continue
            fields[k] = v; fields[f"_src_{k}"] = "pdf_metadata"; pdf_fields.append(k)
    if "year" not in fields and info.get("CreationDate"):
        ym = re.search(r"(\d{4})", info["CreationDate"])
        if ym: fields["year"] = ym.group(1); fields["_src_year"] = "pdf_creation_date_fallback"
    year, ysrc, yevents = extract_year(text, fields)
    # v4: a year-like token in the filename (li2021_survey.txt) is recorded
    # as a candidate only and is NOT adopted as the publication year. v3
    # adopted it, which changed the placement year axis and filename year
    # segment on inference alone (a filename year may be a download or
    # project year); v4 restores the v1 honest degradation (unknown-year)
    # and surfaces the candidate in metadata/naming_basis so a reviewer
    # can adopt it through metadata_corrections with a cited source.
    filename_year_candidate = None
    if year is None:
        fm = re.search(r"(?<![0-9])(19|20)\d{2}(?![0-9])", Path(rel).stem)
        if fm: filename_year_candidate = int(fm.group(0))
    version, vsrc = detect_version(text, fields)
    doi = clean_doi(fields.get("doi") or (DOI_RE.search(text).group(0) if text and DOI_RE.search(text) else None))
    rec.update({
        "text": text[:20000], "text_available": bool(text.strip()) and len(content_tokens(text)) >= 3,
        "encoding": enc, "damaged_ratio": round(damaged, 4), "extraction_note": note,
        "title": fields.get("title"), "authors": fields.get("authors"),
        "year": year, "year_source": ysrc, "year_events": yevents,
        "filename_year_candidate": filename_year_candidate,
        "venue": fields.get("venue"), "keywords": fields.get("keywords"),
        "abstract": fields.get("abstract"), "doi": doi,
        "doi_valid": bool(doi and re.match(r"^10\.\d{4,9}/\S+$", doi)),
        "version_kind": version, "version_source": vsrc,
        "doc_type": guess_doc_type(rel, text, fields, version),
        "_pdf_fields": pdf_fields,
        # Weak extractions a case/sidecar record may override: PDF metadata
        # plus the first-line title heuristic (labeled fields win). The
        # first-paragraph abstract is NOT weak for override purposes: a
        # sidecar abstract fills a missing abstract but never replaces
        # extracted body text, which carries the classification evidence.
        "_weak_fields": pdf_fields
                        + (["title"] if fields.get("_title_source") == "first_line" else []),
    })
    return rec

def guess_doc_type(rel, text, fields, version):
    blob = norm((rel + " " + (fields.get("venue") or "") + " " + (text or "")[:600]))
    # Supplement doc-type follows the version verdict (self cues only): a
    # published paper mentioning its supplementary material stays a
    # journal article.
    if version == "supplement": return "supplement"
    if version == "preprint" or "arxiv" in blob: return "preprint"
    if any(w in blob for w in ("thesis", "dissertation", "学位论文")): return "thesis"
    if any(w in blob for w in ("dataset", "data descriptor", "数据集")): return "dataset"
    if any(w in blob for w in ("conference", "proceedings", "会议")): return "conference-paper"
    if "[scanned" in (text or "").casefold() or "scanned image" in blob: return "scan"
    return "journal-article"

# ---------------------------------------------------------------- TF-IDF core
class Tfidf:
    def __init__(self, docs_tokens):
        self.df = Counter()
        for toks in docs_tokens:
            for t in set(toks): self.df[t] += 1
        n = max(len(docs_tokens), 1)
        self.idf = {t: math.log((n + 1) / (c + 1)) + 1.0 for t, c in self.df.items()}
    def vec(self, toks, boost=None):
        tf = Counter(toks); v = {}
        for t, c in tf.items():
            w = (1 + math.log(c)) * self.idf.get(t, 1.0)
            if boost and t in boost: w *= boost[t]
            v[t] = w
        return v

def cosine(a, b):
    if not a or not b: return 0.0
    dot = sum(w * b.get(t, 0.0) for t, w in a.items())
    na = math.sqrt(sum(w*w for w in a.values())); nb = math.sqrt(sum(w*w for w in b.values()))
    return dot / (na * nb) if na and nb else 0.0

def centroid(vecs):
    if not vecs: return {}
    acc = Counter()
    for v in vecs:
        for t, w in v.items(): acc[t] += w
    return {t: w / len(vecs) for t, w in acc.items()}

def _phrase_regex(p):
    """Word-boundary regex for a normalized phrase, with English plural
    variants on the last word (battery -> battery/batteries, class ->
    class/classes) so support/veto matching does not miss plurals."""
    words = p.split(" ")
    last = words[-1]
    if len(last) > 1 and last.endswith("y") and last[-2] not in "aeiou":
        last_pat = re.escape(last[:-1]) + r"(?:y|ies)"
    elif re.search(r"(s|x|z|ch|sh)$", last):
        last_pat = re.escape(last) + r"(?:es)?"
    else:
        last_pat = re.escape(last) + r"s?"
    return r"(?<![\w])" + r"\s+".join([re.escape(w) for w in words[:-1]] + [last_pat]) + r"(?![\w])"

def phrase_present(phrase, normed_text):
    """Word-boundary phrase match (anti-substring). CJK: substring on spaceless."""
    p = norm(phrase)
    if not p: return False
    if re.search(r"[\u4e00-\u9fff]", p):
        return p.replace(" ", "") in normed_text.replace(" ", "")
    return re.search(_phrase_regex(p), normed_text) is not None

NEG_CUES = re.compile(r"(?i)\b(not|no|never|without|excluding|exclude|excluded|non|isn't|doesn't|does not|is not|rather than|instead of)\b|不是|不含|排除|非|无")
def negated_occurrence(phrase, text):
    """True if every occurrence of phrase sits in a negation window."""
    p = norm(phrase); t = norm(text)
    if not p: return False
    if re.search(r"[\u4e00-\u9fff]", p):
        occ = [m.start() for m in re.finditer(re.escape(p.replace(" ", "")), t.replace(" ", ""))]
    else:
        occ = [m.start() for m in re.finditer(_phrase_regex(p), t)]
    if not occ: return False
    for pos in occ:
        window = t[max(0, pos-60):pos]
        if not NEG_CUES.search(window):
            return False
    return True

def quote_around(text, term, width=90):
    t = text or ""
    # Sentence-level evidence first: the sentence that actually carries the
    # term (plural/stem aware), so the anchor can be checked verbatim
    # against the source instead of a window around an approximate offset.
    first = norm(term).split()[0] if norm(term) else ""
    if first:
        pat = re.compile(r"(?<![\w])" + re.escape(stem(first)) + r"\w*", re.I)
        for sent in re.split(r"(?<=[.!?。！？])\s+|\n+", t):
            s = re.sub(r"\s+", " ", sent).strip()
            if s and pat.search(norm(s)):
                return s[:180]
    raw_m = re.search(re.escape(term.split()[0]), t, re.I) if term.split() else None
    pos = raw_m.start() if raw_m else 0
    s = max(0, pos - width // 2); e = min(len(t), pos + width // 2)
    return re.sub(r"\s+", " ", t[s:e]).strip()

# ---------------------------------------------------------------- taxonomy
def _as_phrase_list(v):
    if v is None: return []
    if isinstance(v, str): return [s.strip() for s in re.split(r"[;,；、]", v) if s.strip()]
    if isinstance(v, (list, tuple)): return [str(x).strip() for x in v if str(x).strip()]
    return [str(v)]

def normalize_taxonomy(raw):
    """Tolerate supplied-taxonomy shape variance: categories may lack `id`
    (name/label/title instead), use keyword-style field names, or arrive as
    an id->category mapping. Returns None when nothing usable is present."""
    if not isinstance(raw, dict): return None
    cats_raw = raw.get("categories") or raw.get("classes") or raw.get("labels")
    if isinstance(cats_raw, dict):
        cats_raw = [{**({"id": k} if isinstance(v, dict) else {}), **(v if isinstance(v, dict) else {"label": str(v)})}
                    for k, v in cats_raw.items()]
    if not isinstance(cats_raw, list) or not cats_raw: return None
    cats, seen = [], set()
    for n, c in enumerate(cats_raw, 1):
        if isinstance(c, str): c = {"label": c, "inclusion": [c]}
        if not isinstance(c, dict): continue
        label = c.get("label") or c.get("name") or c.get("title") or c.get("id") or f"Category {n}"
        cid = c.get("id") or c.get("category_id") or slug(label)
        base, k = cid, 2
        while cid in seen: cid = f"{base}-{k}"; k += 1
        seen.add(cid)
        def pick(*keys):
            for key in keys:
                if c.get(key) is not None: return c[key]
            return None
        cats.append({
            "id": cid, "label": str(label),
            "definition": c.get("definition") or c.get("description"),
            "boundary_rule": pick("boundary_rule", "boundary", "rule"),
            "inclusion": _as_phrase_list(pick("inclusion", "inclusion_phrases", "include", "keywords", "key_phrases", "phrases")),
            "exclusion": _as_phrase_list(pick("exclusion", "exclusion_phrases", "exclude", "excluded", "exclusion_keywords")),
            "positive_examples": _as_phrase_list(pick("positive_examples", "examples", "positive", "seed_examples", "seeds")),
            "negative_examples": _as_phrase_list(pick("negative_examples", "negative", "counter_examples")),
        })
    if not cats: return None
    mode = raw.get("mode") if raw.get("mode") in ("multi_label", "single_label") else "multi_label"
    return {"mode": mode, "categories": cats}

def induce_l2(category, items, tfidf):
    """L2 subtopics: cluster the category's inclusion phrases by co-occurrence
    in seed items; fall back to one subtopic per strong phrase."""
    incl = category.get("inclusion") or []
    if len(incl) <= 2:
        return [{"id": slug(category["id"] + "-core"), "label": category.get("label", category["id"]) + " — core",
                 "phrases": incl}]
    # phrase co-occurrence across items
    co = defaultdict(Counter)
    for it in items:
        nt = norm(it.get("text", ""))
        present = [p for p in incl if phrase_present(p, nt)]
        for a in present:
            for b in present:
                if a != b: co[a][b] += 1
    used, subs = set(), []
    for p in incl:
        if p in used: continue
        group = [p] + [q for q, c in co[p].most_common() if c >= 1 and q not in used and q != p][:2]
        for g in group: used.add(g)
        subs.append({"id": slug(category["id"] + "-" + p), "label": p, "phrases": group})
    return subs

def induce_taxonomy(items, tfidf, item_vecs):
    """No supplied taxonomy: agglomerative clustering on TF-IDF cosine."""
    idx = [i for i, it in enumerate(items) if it["text_available"]]
    clusters = [[i] for i in idx]
    def sim(a, b):
        return cosine(centroid([item_vecs[i] for i in a]), centroid([item_vecs[i] for i in b]))
    changed = True
    while changed and len(clusters) > 1:
        changed = False; best = (0.18, None, None)
        for x in range(len(clusters)):
            for y in range(x+1, len(clusters)):
                s = sim(clusters[x], clusters[y])
                if s > best[0]: best = (s, x, y)
        if best[1] is not None:
            clusters[best[1]] += clusters[best[2]]; clusters.pop(best[2]); changed = True
    cats = []
    for n, cl in enumerate(sorted(clusters, key=lambda c: -len(c)), 1):
        cen = centroid([item_vecs[i] for i in cl])
        top = [t for t, _ in sorted(cen.items(), key=lambda kv: -kv[1])[:6]]
        cats.append({"id": f"induced-{n:02d}", "label": " / ".join(top[:3]) or f"Induced {n}",
                     "definition": "Induced from TF-IDF clustering of the batch (no supplied taxonomy).",
                     "inclusion": top, "exclusion": [], "positive_examples": [], "negative_examples": [],
                     "seed_items": [items[i]["id"] for i in cl], "induced": True})
    return {"mode": "multi_label", "categories": cats, "induced": True}

def build_prototypes(taxonomy, items, tfidf, item_vecs):
    by_title = {norm(it.get("title") or ""): it for it in items}
    protos = {}
    for cat in taxonomy["categories"]:
        incl = cat.get("inclusion") or []
        seeds = []
        for ex in cat.get("positive_examples") or []:
            it = by_title.get(norm(ex))
            if it: seeds.append(it["id"])
        seeds += cat.get("seed_items") or []
        # strong matches: inclusion phrase in title or keywords
        for it in items:
            if it["id"] in seeds or not it["text_available"]: continue
            head = norm((it.get("title") or "") + " " + (it.get("keywords") or ""))
            if any(phrase_present(p, head) for p in incl): seeds.append(it["id"])
        id2idx = {it["id"]: i for i, it in enumerate(items)}
        seed_vecs = [item_vecs[id2idx[s]] for s in seeds if s in id2idx]
        # v4: prototype phrase vector uses direct phrase tokens only (v1
        # 口径). v3 blended synonym-expansion tokens into the prototype,
        # shifting every centroid; that scoring change is reverted.
        phrase_vec = tfidf.vec([t for p in incl for t in content_tokens(p) * 3])
        pos = centroid(seed_vecs + ([phrase_vec] if phrase_vec else []))
        neg_phrases = (cat.get("exclusion") or []) + (cat.get("negative_examples") or [])
        neg = tfidf.vec([t for p in neg_phrases for t in content_tokens(p) * 2])
        protos[cat["id"]] = {"positive": pos, "negative": neg, "seeds": seeds,
                             "top_terms": [t for t, _ in sorted(pos.items(), key=lambda kv: -kv[1])[:12]],
                             "expansion_seeds": []}
    return protos

# v4 note: the v3 pseudo-relevance-feedback second pass (confident
# first-pass filings strengthening prototypes) is removed. It changed
# scores batch-wide after the first pass; v4 classifies in a single pass
# against seed+phrase prototypes exactly as v1 did. The
# prototype_expansion_seeds output field is retained (always empty) so
# the output schema is unchanged.

# Tag facets: research object / method / material, assigned by small
# generic cue lexicons; everything else defaults to object. Tags are
# synonym-merged (plural/stem canonical form) and capped per item so the
# vocabulary cannot explode.
TAG_METHOD_CUES = set("sonar survey trial model simulation algorithm imaging mapping tracking assay sequencing analysis method measurement experiment observation detection classification prediction sampling monitoring test testing evaluation imaging spectroscopy microscopy chromatography 测绘 试验 模型 检测 分析 方法 测量 模拟 监测 分类".split())
TAG_MATERIAL_CUES = set("cathode anode electrolyte alloy polymer catalyst coating oxide lithium nickel battery material materials membrane electrode semiconductor composite 材料 催化剂 电解质 正极 负极 合金 聚合物 涂层 电池".split())

def _tag_facet(tag_norm):
    toks = set(tag_norm.split())
    if toks & TAG_MATERIAL_CUES or any(c in tag_norm for c in TAG_MATERIAL_CUES if re.search(r"[\u4e00-\u9fff]", c)):
        return "material"
    if toks & TAG_METHOD_CUES or any(c in tag_norm for c in TAG_METHOD_CUES if re.search(r"[\u4e00-\u9fff]", c)):
        return "method"
    return "object"

def _canonical_tag(tag):
    n = norm(tag)
    return " ".join(stem(w) for w in n.split())

def _quote_carries_tag(quote, tag):
    """True when the evidence quote actually carries the tag: normalized
    containment, or every content token of the tag present in the quote
    (plural/stem tolerant via stem comparison). A tag whose quote does
    not carry it would fail the statement's checkability criterion
    (标签与原文对不上), so such tags are dropped, never shipped."""
    nq, nt_ = norm(quote), norm(tag)
    if not nq or not nt_: return False
    if nt_.replace(" ", "") in nq.replace(" ", ""): return True
    qtoks = {stem(t) for t in nq.split()}
    ttoks = {stem(t) for t in content_tokens(tag)} or {stem(t) for t in nt_.split()}
    return bool(ttoks) and ttoks <= qtoks

def generate_tags(it, cls):
    """Per-item tags derived mechanically from the item itself (v4
    precision rule): its keywords field first, then inclusion phrases it
    directly matched (verbatim, word-boundary) for its labels. v3 also
    tagged synonym-reached phrases and single discriminating terms;
    those inferred tags could carry quotes that never contain the tag,
    so v4 drops them — synonym reach stays visible as
    synonym_support_phrases annotation instead. Every shipped tag must
    pass _quote_carries_tag against its sentence quote. Each tag carries
    its facet (object/method/material), source, and verbatim quote."""
    tags, seen = [], set()
    def add(tag, source):
        tag = str(tag).strip()
        if not tag: return
        canon = _canonical_tag(tag)
        if not canon or canon in seen or len(tags) >= 8: return
        quote = quote_around(it.get("text", ""), tag)
        if not _quote_carries_tag(quote, tag): return
        seen.add(canon)
        tags.append({"tag": tag, "canonical": canon, "facet": _tag_facet(canon),
                     "source": source, "quote": quote})
    for kw in re.split(r"[;,；、|]", it.get("keywords") or ""):
        add(kw, "keywords_field")
    if cls.get("primary"):
        by_cat = {s["category"]: s for s in cls["scores"]}
        for lab in cls.get("labels") or [cls["primary"]]:
            for p in (by_cat.get(lab) or {}).get("support_phrases") or []:
                add(p, "matched_inclusion_phrase")
    return tags

# ---------------------------------------------------------------- classify
def classify_item(it, vec, taxonomy, protos, annotation_tokens=None):
    nt = norm(it.get("text", ""))
    # v4: synonym/abbreviation reach is annotation only. annotation_tokens
    # (direct tokens + paraphrase expansions) records which inclusion
    # phrases the item reaches only through paraphrase; it never enters
    # the score. Defaults to the scoring vector's tokens (no annotation
    # reach beyond direct matches) when not supplied.
    ann_tokens = annotation_tokens if annotation_tokens is not None else set(vec.keys())
    scored = []
    for cat in taxonomy["categories"]:
        pr = protos[cat["id"]]
        sim = cosine(vec, pr["positive"])
        neg_sim = cosine(vec, pr["negative"]) if pr["negative"] else 0.0
        score = sim - 0.5 * neg_sim
        veto, veto_notes = False, []
        for ex in cat.get("exclusion") or []:
            if phrase_present(ex, nt):
                if negated_occurrence(ex, it.get("text", "")):
                    veto_notes.append(f"exclusion '{ex}' present but negated — not vetoed")
                else:
                    veto = True; veto_notes.append(f"exclusion '{ex}' present")
        # inclusion phrases under negation do not count as support
        support, negated_support, synonym_support = [], [], []
        for p in cat.get("inclusion") or []:
            if phrase_present(p, nt):
                (negated_support if negated_occurrence(p, it.get("text", "")) else support).append(p)
            else:
                # Synonym reach (annotation only, v4): every content token
                # of the phrase is present in the annotation token set,
                # e.g. "robotic submersible" reaching "autonomous
                # underwater vehicle". Recorded for review; adds NO score
                # (v3 added the support bonus for these, changing the
                # classification口径; v4 restores the v1 direct-only bonus).
                ptoks = set(content_tokens(p))
                if ptoks and ptoks <= ann_tokens:
                    synonym_support.append(p)
        if support:
            score += 0.03 * min(len(support), 4)
        if negated_support and not support: score -= 0.05
        contrib = sorted(((t, w * pr["positive"].get(t, 0.0)) for t, w in vec.items() if t in pr["positive"]),
                         key=lambda kv: -kv[1])[:5]
        scored.append({"category": cat["id"], "label": cat.get("label", cat["id"]),
                       "score": round(score, 4), "centroid_cosine": round(sim, 4),
                       "negative_cosine": round(neg_sim, 4), "vetoed": veto,
                       "veto_notes": veto_notes, "support_phrases": support,
                       "synonym_support_phrases": synonym_support,
                       "negated_support_phrases": negated_support,
                       "top_contributing_terms": [t for t, _ in contrib]})
    live = [s for s in scored if not s["vetoed"]]
    live.sort(key=lambda s: -s["score"])
    scored_sorted = sorted(scored, key=lambda s: -s["score"])
    if not it["text_available"] or not live or live[0]["score"] <= 0.02:
        # v4 pure increment: rejection basis mechanically derived from the
        # score table (text availability, best live score vs the 0.02
        # reach threshold, vetoed categories). Adds audit depth; the
        # rejection conclusion itself is unchanged from v1.
        vetoed_cats = [s["category"] for s in scored if s["vetoed"]]
        best_live = live[0]["score"] if live else None
        rejection_basis = (
            f"text_available={bool(it['text_available'])}; "
            f"best live score={best_live} (reach threshold >0.02); "
            f"vetoed categories: {', '.join(vetoed_cats) if vetoed_cats else 'none'}; "
            f"extraction_note={it.get('extraction_note')}")
        return {"conclusion": "rejected_insufficient_evidence", "primary": None, "labels": [],
                "confidence": "none", "runner_up": None, "margin": None,
                "reason": ("no extractable text" if not it["text_available"] else "no category prototype within reach"),
                "confidence_basis": rejection_basis,
                "scores": scored_sorted}
    top = live[0]; runner = live[1] if len(live) > 1 else None
    margin = round(top["score"] - (runner["score"] if runner else 0.0), 4)
    labels = [top["category"]]
    if taxonomy.get("mode") == "multi_label":
        for s in live[1:]:
            if s["score"] >= 0.6 * top["score"] and s["score"] > 0.08:
                labels.append(s["category"])
    if top["score"] >= 0.25 and margin >= 0.08: conf = "high"
    elif top["score"] >= 0.12 and margin >= 0.03: conf = "medium"
    else: conf = "low"
    conclusion = "classified" if conf in ("high", "medium") else "classified_low_confidence"
    # v4 pure increment: confidence basis mechanically derived from the
    # emitted score table (score/margin vs the published gates, direct
    # support count driving the bonus, negated/synonym-annotation counts,
    # vetoed categories). It explains the confidence label; it does not
    # change it.
    vetoed_cats = [s["category"] for s in scored if s["vetoed"]]
    confidence_basis = (
        f"primary score {top['score']} (centroid cosine {top['centroid_cosine']} "
        f"- 0.5*negative cosine {top['negative_cosine']} "
        f"+ direct-support bonus for {len(top['support_phrases'])} phrase(s)); "
        f"margin {margin} over runner-up {runner['category'] if runner else 'none'}; "
        f"gates high>=0.25/0.08 medium>=0.12/0.03 -> {conf}; "
        f"direct support: {top['support_phrases'] or 'none'}; "
        f"negated support (not counted): {top['negated_support_phrases'] or 'none'}; "
        f"synonym-reached (annotation only, no score): {top['synonym_support_phrases'] or 'none'}; "
        f"vetoed categories: {', '.join(vetoed_cats) if vetoed_cats else 'none'}")
    # Boundary accounting for cross-topic items: name the runner-up, the
    # margin, and the terms that actually discriminate the primary from
    # the runner-up, so a close call carries its grounds instead of a
    # bare label.
    boundary_note = None
    if runner:
        runner_terms = set(runner["top_contributing_terms"])
        discriminating = [t for t in top["top_contributing_terms"] if t not in runner_terms]
        boundary_note = (f"primary {top['category']} over runner-up {runner['category']} "
                         f"by margin {margin}; discriminating terms: "
                         f"{', '.join(discriminating) if discriminating else 'none (decided by overall centroid distance)'}")
        if len(labels) > 1:
            boundary_note += f"; cross-topic item keeps secondary label(s) {', '.join(labels[1:])} at >=60% of primary score"
        # v4: surface the runner-up's synonym-only reach as review
        # evidence (text only; scores and conclusions unchanged). A
        # paraphrased item whose true category is reachable only through
        # synonyms shows up here instead of being silently flipped.
        if runner.get("synonym_support_phrases"):
            boundary_note += (f"; runner-up reaches {len(runner['synonym_support_phrases'])} inclusion phrase(s) "
                              f"only via synonym/abbreviation annotation (not scored): "
                              f"{', '.join(runner['synonym_support_phrases'])} — reviewer may confirm via decisions.json")
    return {"conclusion": conclusion, "primary": top["category"], "labels": labels,
            "confidence": conf, "runner_up": runner["category"] if runner else None,
            "margin": margin, "primary_score": top["score"], "scores": scored_sorted,
            "boundary_note": boundary_note, "confidence_basis": confidence_basis}

def pick_l2(it, cat, subs):
    nt = norm(it.get("text", ""))
    best, bestn = None, -1
    for s in subs:
        n = sum(1 for p in s["phrases"] if phrase_present(p, nt))
        if n > bestn: best, bestn = s, n
    return best or (subs[0] if subs else {"id": "core", "label": "core", "phrases": []})

# ---------------------------------------------------------------- placement
PINYIN_SURNAMES = set("li wang zhang liu chen yang huang zhao wu zhou xu sun hu zhu guo he gao lin luo zheng liang xie song tang han feng yu dong xiao cheng cao yuan deng fu shen zeng peng lu su jiang cai jia ding wei xue ye yan pan du dai xia zhong ren jiang fan fang shi yao tan liao zou xiong jin lu hao kong bai cui kang mao qiu qin jiang shi gu hou shao meng long wan duan lei qian tang yin li yi chang wu mo he lai gong wen".split())

CJK_TWO_CHAR_SURNAMES = set("欧阳 司马 上官 诸葛 夏侯 皇甫 尉迟 公孙 慕容 长孙 宇文 司徒 鲜于 司空 令狐 钟离 闾丘 子车 亓官 司寇 巫马 公西 颛孙 壤驷 公良 漆雕 乐正 宰父 谷梁 拓跋 夹谷 轩辕 段干 百里 呼延 东郭 南门 羊舌 微生 梁丘 左丘 东门 西门 南宫 墨哈".split())

def first_author_surname(authors):
    """Surname for the author-year-title filename: 'Smith, John' -> smith;
    Western order ('John Smith') -> smith; pinyin family-first
    ('Li Wei') -> li; CJK names take the family character(s) first
    ('李 伟' -> 李, '李伟' -> 李, '欧阳娜' -> 欧阳)."""
    if not authors: return "unknown-author"
    seg = re.split(r";|\s+and\s+|；|、", str(authors))[0].strip()
    if "," in seg or "，" in seg:
        parts = norm(re.split(r"[,，]", seg)[0]).split()
        if not parts: return "unknown-author"
        tok = parts[-1]
        if re.search(r"[\u4e00-\u9fff]", tok):
            return slug(tok[:2] if tok[:2] in CJK_TWO_CHAR_SURNAMES else tok[:1])
        return slug(tok)
    parts = norm(seg).split()
    if not parts: return "unknown-author"
    first = parts[0]
    if re.search(r"[\u4e00-\u9fff]", first):
        # CJK name: family name comes first (one character, or a known
        # two-character compound surname).
        return slug(first[:2] if first[:2] in CJK_TWO_CHAR_SURNAMES else first[:1])
    if len(parts) == 1: return slug(parts[0])
    first_is_surname = first in PINYIN_SURNAMES
    last_is_surname = parts[-1] in PINYIN_SURNAMES
    if first_is_surname and last_is_surname:
        return slug(first)  # pinyin family-first convention (Li Wei)
    if first_is_surname: return slug(first)
    return slug(parts[-1])

def surname_form(authors):
    """Which surname rule produced the filename surname (v4 naming-basis
    increment; mirrors first_author_surname's branches without changing
    its result): comma_form / cjk_family_first / pinyin_family_first /
    western_last_token / single_token / missing_author."""
    if not authors: return "missing_author"
    seg = re.split(r";|\s+and\s+|；|、", str(authors))[0].strip()
    if "," in seg or "，" in seg: return "comma_form"
    parts = norm(seg).split()
    if not parts: return "missing_author"
    if re.search(r"[\u4e00-\u9fff]", parts[0]): return "cjk_family_first"
    if len(parts) == 1: return "single_token"
    if parts[0] in PINYIN_SURNAMES: return "pinyin_family_first"
    return "western_last_token"

def plan_placement(records):
    """Assign target folders/names; resolve collisions; return conflicts."""
    taken = {}
    conflicts = []
    for r in records:
        if r["placement"]["folder"] is None: continue
        base = f"{first_author_surname(r['authors'])}-{r['year'] or 'unknown-year'}-{slug(r['title'] or Path(r['path']).stem)}"
        ext = r["ext"] or ".txt"
        while len((base + ext).encode("utf-8")) > 180 and len(base) > 1:
            base = base[:-1].rstrip("-")
        name = base + ext
        key = (r["placement"]["folder"], name.casefold())
        if key in taken:
            other = taken[key]
            n = 2
            while (r["placement"]["folder"], f"{base}-v{n}{ext}".casefold()) in taken: n += 1
            name = f"{base}-v{n}{ext}"
            if other["sha256"] == r["sha256"]:
                r["placement"]["conflict"] = "same_target_same_hash"
                conflicts.append({"item": r["id"], "kind": "same_target_same_hash", "with": other["id"],
                                  "conclusion": f"duplicate content at same target; filed as separate copy {name}"})
            else:
                r["placement"]["conflict"] = "name_collision_different_content"
                conflicts.append({"item": r["id"], "kind": "name_collision_different_content", "with": other["id"],
                                  "conclusion": f"renamed to {name}; no overwrite"})
            key = (r["placement"]["folder"], name.casefold())
        taken[key] = r
        r["placement"]["filename"] = name
        r["placement"]["target_path"] = f"{r['placement']['folder']}/{name}"
    return conflicts

def cluster_versions(records):
    """Link duplicates/versions by hash -> DOI -> normalized title+author."""
    parent = {r["id"]: r["id"] for r in records}
    def find(x):
        while parent[x] != x: parent[x] = parent[parent[x]]; x = parent[x]
        return x
    def union(a, b, basis, evidence):
        ra, rb = find(a), find(b)
        if ra != rb: parent[rb] = ra
        # v4 pure increment: each dedup link carries the shared evidence
        # value that linked the pair (hash prefix / DOI / normalized
        # title), so the dedup judgment can be rechecked without
        # re-deriving it. Clustering itself is unchanged.
        links.append({"a": a, "b": b, "basis": basis, "evidence": evidence})
    links = []
    by_hash, by_doi, by_title = defaultdict(list), defaultdict(list), defaultdict(list)
    for r in records:
        if r["sha256"]: by_hash[r["sha256"]].append(r["id"])
        if r["doi_valid"]: by_doi[r["doi"]].append(r["id"])
        tk = norm(r["title"] or "")
        if tk: by_title[(tk, first_author_surname(r["authors"]))].append(r["id"])
    for h, g in by_hash.items():
        for other in g[1:]: union(g[0], other, "sha256", f"identical sha256 {h[:16]}…")
    for d, g in by_doi.items():
        for other in g[1:]: union(g[0], other, "doi", f"shared valid DOI {d}")
    for (tk, sn), g in by_title.items():
        for other in g[1:]: union(g[0], other, "title+author", f"same normalized title '{tk}' + surname '{sn}'")
    clusters = defaultdict(list)
    for r in records: clusters[find(r["id"])].append(r)
    out = []
    rank = {"published": 0, "unknown": 1, "revised": 1, "supplement": 2, "preprint": 3}
    for n, (root, members) in enumerate(sorted([c for c in clusters.items() if len(c[1]) > 1]), 1):
        # Canonical must be a filed member when one exists: an unfiled
        # (rejected) published-version record must not push the only usable
        # preprint copy into the archive.
        members_sorted = sorted(members, key=lambda r: (0 if (r.get("placement") or {}).get("folder") else 1,
                                                         rank.get(r["version_kind"], 1),
                                                         -(1 if r["doi_valid"] else 0), r["id"]))
        canon = members_sorted[0]
        roles = {}
        for r in members:
            if r["id"] == canon["id"]: roles[r["id"]] = "canonical"
            elif r["sha256"] == canon["sha256"]: roles[r["id"]] = "exact_duplicate"
            elif r["version_kind"] == "preprint": roles[r["id"]] = "preprint_version"
            elif r["version_kind"] == "supplement": roles[r["id"]] = "supplement"
            else: roles[r["id"]] = "related_version"
        kind = ("exact_duplicate" if all(r["sha256"] == canon["sha256"] for r in members)
                else "version_cluster" if any(r["version_kind"] == "preprint" for r in members)
                else "related_cluster")
        unfiled_published = [r["id"] for r in members
                             if r["version_kind"] == "published" and not (r.get("placement") or {}).get("folder")]
        basis = (f"canonical {canon['id']} chosen among filed members "
                 f"(version_kind={canon['version_kind']}, doi_valid={canon['doi_valid']}); "
                 "published beats preprint, valid DOI preferred")
        if unfiled_published and canon["id"] not in unfiled_published:
            basis += (f"; published record(s) {', '.join(unfiled_published)} carry no extractable text "
                      "and stay unfiled, so the usable filed copy remains canonical instead of archiving the only readable version")
        cl_links = [l for l in links if l["a"] in roles and l["b"] in roles]
        dedup_summary = ("; ".join(f"{l['a']}~{l['b']} by {l['basis']} ({l['evidence']})" for l in cl_links)
                         or "clustered without pairwise link record")
        out.append({"cluster_id": f"VC{n}", "kind": kind, "canonical": canon["id"],
                    "canonical_basis": basis, "dedup_summary": dedup_summary,
                    "members": [r["id"] for r in members], "roles": roles,
                    "links": cl_links})
    return out

# ---------------------------------------------------------------- case plumbing
def read_case(case_path):
    case = load_json(case_path, {}) or {}
    # task.md fallback: the runtime delivers case.json + task.md. When the
    # case file omits search questions or a taxonomy, recover them from the
    # sibling task.md (question lines; a fenced JSON block with categories)
    # instead of silently running without them.
    try:
        task_md = Path(case_path).parent / "task.md"
        if task_md.exists() and (not (case.get("questions") or case.get("search_questions") or case.get("queries"))
                                 or not case.get("taxonomy")):
            t = task_md.read_text(encoding="utf-8", errors="ignore")
            if not (case.get("questions") or case.get("search_questions") or case.get("queries")):
                # Only genuine library-search questions are recovered:
                # questions under a search/questions heading, or questions
                # in library-search form ("Which items discuss ...?",
                # "哪些文献...?"). Instructional questions in the task
                # text ("How should duplicates be handled?") are not
                # search questions and must not become no-hit noise.
                qs, in_search_section = [], False
                search_form = re.compile(r"(?i)^(which|what)\s+(items|papers|documents|files|studies|records)\b|^哪些|^哪几|^什么(文献|资料|文件)")
                for line in t.splitlines():
                    if re.match(r"^\s*#{1,6}\s", line):
                        in_search_section = bool(re.search(r"(?i)检索|问题|questions?|search|queries", line))
                        continue
                    s = re.sub(r"^\s*(?:[-*+]|\d+[.)、])\s*", "", line).strip().strip("*`")
                    # A search question may follow an instruction sentence
                    # on the same line; recover it from its start.
                    m = re.search(r"(?i)\b(which|what)\s+(items|papers|documents|files|studies|records)\b.*?[?？]", s)
                    if m: s = m.group(0)
                    if not (s.endswith("?") or s.endswith("？")) or len(s) <= 8: continue
                    if (in_search_section or search_form.search(s)) and s not in qs:
                        qs.append(s)
                if qs: case["questions"] = qs[:20]
            if not case.get("taxonomy"):
                for block in re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", t, re.S):
                    try: data = json.loads(block)
                    except Exception: continue
                    cand = None
                    if isinstance(data, dict) and data.get("categories"): cand = data
                    elif isinstance(data, dict) and isinstance(data.get("taxonomy"), dict): cand = data["taxonomy"]
                    if cand and normalize_taxonomy(cand) and any(
                            c["inclusion"] or c["positive_examples"]
                            for c in normalize_taxonomy(cand)["categories"]):
                        case["taxonomy"] = cand; break
    except Exception:
        pass
    contract = case.get("output_contract") or case.get("contract") or []
    if isinstance(contract, dict): contract = list(contract.keys())
    contract = [str(c) for c in contract]
    if "case_id" not in contract: contract = ["case_id"] + contract
    return case, contract

def inventory(case, input_dir):
    input_dir = Path(input_dir)
    files = []
    if input_dir.exists():
        for p in sorted(input_dir.rglob("*")):
            if p.is_file(): files.append(p)
    records, sidecars, admin_notes = [], [], []
    sidecar_meta = {}
    for p in files:
        rel = str(p.relative_to(input_dir))
        name = p.name.casefold()
        if name in ("case.json", "task.md"): continue
        # Sidecar detection stays narrow: a literature file whose name merely
        # contains "admin"/"metadata" (administrative_reform.txt) is an item,
        # not evidence furniture.
        stem = p.stem.casefold()
        if re.match(r"metadata([_.\-]|$)", name) and p.suffix.casefold() in (".csv", ".json"):
            sidecars.append(rel)
            try:
                if p.suffix.casefold() == ".csv":
                    for row in csv.DictReader(io.StringIO(p.read_text(encoding="utf-8", errors="ignore"))):
                        fn = (row.get("filename") or row.get("file") or row.get("path") or row.get("relative_path") or "").strip()
                        if fn:
                            meta_row = {k: v for k, v in row.items() if v}
                            sidecar_meta[fn] = meta_row
                            sidecar_meta.setdefault(Path(fn).name, meta_row)
                else:
                    data = load_json(p, {})
                    if isinstance(data, dict):
                        for fn, meta in data.items():
                            if isinstance(meta, dict):
                                sidecar_meta[fn] = meta
                                sidecar_meta.setdefault(Path(fn).name, meta)
            except Exception: pass
            continue
        if p.suffix.casefold() in (".md", ".txt") and (
                stem == "admin" or re.search(r"(^|[_\-])admin[_\- ]?notes?($|[_\-])", stem)):
            admin_notes.append({"path": rel, "text": p.read_text(encoding="utf-8", errors="ignore")[:4000]})
            sidecars.append(rel); continue
        records.append((p, rel))
    items = []
    for i, (p, rel) in enumerate(records, 1):
        try:
            rec = extract_file(p, rel)
        except Exception as e:
            rec = {"path": rel, "ext": p.suffix.casefold(), "size": 0, "sha256": None,
                   "text": "", "text_available": False, "extraction_note": f"unreadable:{type(e).__name__}",
                   "title": None, "authors": None, "year": None, "year_source": None, "year_events": {},
                   "filename_year_candidate": None,
                   "venue": None, "keywords": None, "abstract": None, "doi": None, "doi_valid": False,
                   "version_kind": "unknown", "version_source": None, "doc_type": "unknown",
                   "mode_octal": None, "readable": False, "writable": False, "damaged_ratio": 0, "encoding": None}
        rec["id"] = f"item-{i:03d}"
        rec["source_path"] = str(p)
        # case-embedded + sidecar metadata outrank PDF metadata
        embedded = {}
        for src in (case.get("items") or case.get("records") or []):
            if isinstance(src, dict) and (src.get("path") == rel or src.get("filename") == p.name):
                embedded = src
        meta = dict(sidecar_meta.get(rel) or sidecar_meta.get(p.name, {})); meta.update(embedded)
        sources = {}
        pdf_fields = set(rec.get("_pdf_fields") or [])
        weak_fields = set(rec.get("_weak_fields") or []) | pdf_fields
        for k in ("title", "authors", "venue", "keywords", "abstract"):
            # Case/sidecar records outrank PDF Info/XMP metadata and
            # first-line heuristics (documented precedence); text-labeled
            # fields keep their priority.
            if meta.get(k) and (not rec.get(k) or k in weak_fields):
                rec[k] = meta[k]
                sources[k] = ("case_or_sidecar_record_over_pdf_metadata" if k in pdf_fields
                              else "case_or_sidecar_record_over_weak_extraction" if k in weak_fields
                              else "case_or_sidecar_record")
        if meta.get("year") and (not rec.get("year") or rec.get("year_source") == "pdf_creation_date_fallback"):
            try: rec["year"] = int(meta["year"]); rec["year_source"] = "case_or_sidecar_record"
            except Exception: pass
        if meta.get("version"):
            vk, _ = detect_version("", {"version": str(meta["version"])})
            if vk != "unknown":
                rec["version_kind"] = vk; rec["version_source"] = "case_or_sidecar_record"
                sources["version"] = "case_or_sidecar_record"
                rec["doc_type"] = guess_doc_type(rel, rec.get("text", ""), {}, vk)
        if meta.get("doi") and not rec.get("doi"):
            rec["doi"] = clean_doi(meta["doi"]); rec["doi_valid"] = bool(rec["doi"] and re.match(r"^10\.\d{4,9}/\S+$", rec["doi"]))
            sources["doi"] = "case_or_sidecar_record"
        rec["metadata_sources"] = sources
        items.append(rec)
    return items, sidecars, admin_notes

def search_answers(questions, records, tfidf, item_vecs):
    out = []
    filed = [(r, v) for r, v in zip(records, item_vecs)
             if r["classification"]["conclusion"] in ("classified", "classified_low_confidence")]
    for q in questions or []:
        qv = tfidf.vec(content_tokens(q))
        scored = sorted(((cosine(qv, v), r) for r, v in filed), key=lambda x: -x[0])
        hits = [{"item": r["id"], "path": r["path"], "title": r["title"], "score": round(s, 4),
                 "primary_category": r["classification"]["primary"]} for s, r in scored if s >= 0.08][:5]
        # published/preprint wording ranks matching version first
        ql = q.casefold()
        if hits and ("published" in ql or "正式" in q):
            hits.sort(key=lambda h: 0 if next(r for r in records if r["id"] == h["item"])["version_kind"] in ("published", "unknown") else 1)
        out.append({"question": q, "status": "answered" if hits else "no_hit_in_library", "hits": hits})
    return out

ALIASES = {
    "taxonomy_tree": ["taxonomy", "taxonomy_tree", "分类体系", "类目", "层级", "hierarchy"],
    "inventory": ["inventory", "文件清单", "清单", "input_files"],
    "classification": ["classification", "分类结果", "分类", "assignments"],
    "placement_plan": ["placement", "placement_plan", "落位", "目录", "organized", "manifest", "操作记录", "rename", "命名"],
    "duplicates_and_versions": ["duplicates", "versions", "去重", "版本关系", "version_relations"],
    "conflicts": ["conflicts", "冲突"],
    "search_results": ["search", "search_results", "检索", "questions"],
    "index": ["index", "索引", "library_index"],
    "uncertainties": ["uncertainties", "uncertainty", "不确定", "review_queue", "待复核"],
    "change_log": ["change_log", "变更", "日志", "audit"],
    "summary": ["summary", "摘要", "overview"],
    "prototypes": ["prototypes", "原型", "centroid", "质心"],
    "evidence": ["evidence", "证据", "evidence_chain"],
    "tags": ["tags", "标签", "tagging", "tag_vocabulary", "关键词标签", "labels_and_tags"],
    "metadata": ["metadata", "元数据"],
    "file_types": ["file_types", "文件类型"],
    "permissions": ["permissions", "权限"],
    "deliverable": ["deliverable", "资料结果", "资料清单", "library_result", "organized_library", "整理结果"],
    "operation_evidence": ["operation_evidence", "操作证据", "evidence_and_sources", "操作记录与证据", "hashes_and_logs"],
    "failure_recovery": ["failure_recovery", "失败与恢复", "failure_and_recovery", "failures", "recovery", "跳过与冲突", "skipped_and_conflicts"],
}
def fill_contract(contract, facts):
    result, unfilled = {}, []
    flat = {}
    for k, v in facts.items():
        flat[norm(k).replace(" ", "_")] = v
        for a in ALIASES.get(k, []): flat.setdefault(norm(a).replace(" ", "_"), v)
    for field in contract:
        key = norm(field).replace(" ", "_")
        if key in flat: result[field] = flat[key]; continue
        # token-overlap fallback (CJK bigrams included via tokens())
        ft = set(tokens(field)); best, bestn = None, 0
        for k, v in facts.items():
            overlap = len(ft & set(tokens(k + " " + " ".join(ALIASES.get(k, [])))))
            if overlap > bestn: best, bestn = v, overlap
        if best is not None and bestn >= 1: result[field] = best
        else: result[field] = None; unfilled.append(field)
    return result, unfilled

# ---------------------------------------------------------------- pipeline
def run_pipeline(case, contract, input_dir, work_dir, output_dir, decisions):
    work_dir, output_dir, input_dir = Path(work_dir), Path(output_dir), Path(input_dir)
    # Misdirection guards, checked before anything is written: organized
    # copies must never land inside the input tree (a re-run would then
    # inventory its own output), and an empty/wrong input dir must never
    # overwrite a good earlier result set.
    try:
        out_res, in_res = output_dir.resolve(), input_dir.resolve()
        if out_res == in_res or in_res in out_res.parents:
            raise SystemExit(f"REFUSED: output dir {output_dir} is inside input dir {input_dir}; "
                             "choose an output dir outside the input tree. Nothing was written.")
    except SystemExit:
        raise
    except Exception:
        pass
    items, sidecars, admin_notes = inventory(case, input_dir)
    if not items:
        prev = load_json(output_dir / "result.json", {}) or {}
        if (prev.get("summary") or {}).get("items"):
            raise SystemExit(f"REFUSED: input dir {input_dir} yielded no literature items, but {output_dir} "
                             f"already holds a result set with {prev['summary']['items']} items. "
                             "Existing outputs left untouched; check --input-dir.")
    work_dir.mkdir(parents=True, exist_ok=True); output_dir.mkdir(parents=True, exist_ok=True)
    amap = abbreviation_map([it.get("text") or "" for it in items])
    docs_tokens, ann_tokens_list = [], []
    for it in items:
        blob = (it.get("title") or "") + " " + (it.get("keywords") or "") + " " + \
               (it.get("abstract") or "") + " " + (it.get("text") or "")
        # v4: scoring tokens are the item's direct content tokens only
        # (v1口径). Synonym/abbreviation reach is computed separately as
        # an annotation set for the review record and never scored.
        docs_tokens.append(content_tokens(blob))
        ann_tokens_list.append(annotation_token_set(blob, amap))
    tfidf = Tfidf(docs_tokens)
    item_vecs = []
    for it, toks in zip(items, docs_tokens):
        boost = {t: 3.0 for t in content_tokens(it.get("title") or "")}
        boost.update({t: 2.0 for t in content_tokens(it.get("keywords") or "")})
        item_vecs.append(tfidf.vec(toks, boost))
    taxonomy = normalize_taxonomy(case.get("taxonomy")) or induce_taxonomy(items, tfidf, item_vecs)
    taxonomy.setdefault("mode", "multi_label")
    protos = build_prototypes(taxonomy, items, tfidf, item_vecs)
    # v4: single-pass classification against seed+phrase prototypes
    # (v1口径). The v3 feedback second pass is removed; see the note at
    # build_prototypes.
    l2_map = {c["id"]: induce_l2(c, items, tfidf) for c in taxonomy["categories"]}
    cat_by_id = {c["id"]: c for c in taxonomy["categories"]}
    change_log = []
    if taxonomy.get("induced"):
        change_log.append({"event": "taxonomy_induced", "detail": f"{len(taxonomy['categories'])} L1 domains from TF-IDF clustering"})
    # decisions (flat file) application
    dec_by_id = {d.get("id"): d for d in (decisions.get("items") or []) if isinstance(d, dict)}
    records = []
    for it, vec, ann in zip(items, item_vecs, ann_tokens_list):
        cls = classify_item(it, vec, taxonomy, protos, annotation_tokens=ann)
        d = dec_by_id.get(it["id"]) or {}
        rationale = str(d.get("rationale") or "").strip()
        quote = str(d.get("evidence_quote") or "").strip()
        # The template ships primary_category=null, so any primary_category
        # present at build time was set by the reviewing agent deliberately
        # and applies. Grounds strengthen the audit trail (rationale and a
        # verified quote earn review_confirmed) but their absence never
        # silently discards the agent's correction: an unsubstantiated
        # override is applied as review_applied and logged as such. A
        # quote is verified fuzzily (verbatim containment, or >=70% of
        # its content tokens present in the item) so punctuation-level
        # paraphrase still counts as grounded.
        if d.get("primary_category") and d["primary_category"] in cat_by_id:
            haystack = norm((it.get("text") or "") + " " + (it.get("title") or "") + " " +
                            (it.get("keywords") or "") + " " + (it.get("abstract") or "") + " " + it["path"])
            quote_verified = False
            if quote:
                if norm(quote).replace(" ", "") in haystack.replace(" ", ""):
                    quote_verified = True
                else:
                    qtoks = set(content_tokens(quote)); htoks = set(content_tokens(haystack))
                    quote_verified = bool(qtoks) and len(qtoks & htoks) / len(qtoks) >= 0.7
            grounded = bool(rationale) or quote_verified
            cls = {"conclusion": "classified", "primary": d["primary_category"],
                   "labels": d.get("labels") or [d["primary_category"]],
                   "confidence": "review_confirmed" if grounded else "review_applied",
                   "runner_up": cls.get("runner_up"),
                   "margin": cls.get("margin"), "primary_score": cls.get("primary_score"),
                   "scores": cls["scores"], "boundary_note": cls.get("boundary_note"),
                   "confidence_basis": (f"reviewer override to {d['primary_category']} "
                                        f"({'grounded: ' + ('rationale recorded' if rationale else '') + ('; evidence quote verified against item text' if quote_verified else '') if grounded else 'ungrounded: applied on reviewer judgment, logged as review_applied'}); "
                                        f"machine filing before review: score {cls.get('primary_score')}, margin {cls.get('margin')}"),
                   "review_rationale": d.get("rationale"),
                   "review_evidence_quote": d.get("evidence_quote"),
                   "review_quote_verified": quote_verified if quote else None}
            change_log.append({"event": "review_override", "item": it["id"], "to": d["primary_category"],
                               "grounded": grounded, "quote_verified": quote_verified if quote else None})
            if quote and not quote_verified:
                change_log.append({"event": "review_quote_unverified", "item": it["id"],
                                   "detail": "evidence_quote not found verbatim in the item; override applied on the reviewer's judgment and flagged"})
        elif d.get("decision") == "reject":
            cls = {**cls, "conclusion": "rejected_by_review", "primary": None, "labels": [],
                   "confidence_basis": (f"rejected by reviewer ({'rationale recorded' if rationale else 'no rationale recorded'}); "
                                        f"machine filing before review: {cls.get('conclusion')} primary={cls.get('primary')} "
                                        f"score={cls.get('primary_score')} margin={cls.get('margin')}"),
                   "reason": rationale or "rejected by reviewer (no rationale recorded)"}
            change_log.append({"event": "review_reject", "item": it["id"], "grounded": bool(rationale)})
        for corr in decisions.get("metadata_corrections") or []:
            if corr.get("id") == it["id"] and corr.get("source"):
                for k in ("title", "authors", "year", "venue", "doi"):
                    if corr.get(k) is not None:
                        it[k] = corr[k]; it.setdefault("metadata_sources", {})[k] = corr["source"]
                change_log.append({"event": "metadata_correction", "item": it["id"], "source": corr["source"]})
        # evidence anchors from top contributing terms (sentence-level
        # verbatim quotes; v4 adds an honest verified flag: the quote's
        # normalized text must occur in the item's normalized text)
        anchors = []
        if cls.get("primary"):
            top = next((s for s in cls["scores"] if s["category"] == cls["primary"]), None)
            hay = norm(it.get("text", "")).replace(" ", "")
            def _anchor(term):
                q = quote_around(it.get("text", ""), term)
                return {"term": term, "quote": q, "locator": f"{it['path']}#body",
                        "verified": bool(q) and norm(q).replace(" ", "") in hay}
            if top:
                for t in top["top_contributing_terms"][:3]:
                    anchors.append(_anchor(t))
                for p in top["support_phrases"][:2]:
                    anchors.append(_anchor(p))
            if cls.get("confidence") in ("review_confirmed", "review_applied"):
                anchors.append({"term": "review_override",
                                "quote": (cls.get("review_evidence_quote") or cls.get("review_rationale") or
                                          "reviewer override recorded in decisions.json"),
                                "locator": "decisions.json",
                                "verified": bool(cls.get("review_quote_verified"))})
        tags = generate_tags(it, cls)
        # placement
        if cls["conclusion"] in ("classified", "classified_low_confidence"):
            cat = cat_by_id[cls["primary"]]
            l2 = pick_l2(it, cat, l2_map[cls["primary"]])
            folder = f"library/{slug(cat.get('label', cat['id']))}/{slug(l2['label'])}/{it['doc_type']}/{it['year'] or 'unknown-year'}"
            placement = {"folder": folder, "l1": cat["id"], "l2": l2["id"], "l2_label": l2["label"],
                         "doc_type": it["doc_type"], "year_axis": it["year"], "conflict": None,
                         "filename": None, "target_path": None, "conclusion": "filed"}
        elif cls["conclusion"] == "rejected_by_review":
            placement = {"folder": None, "l1": None, "l2": None, "l2_label": None, "doc_type": it["doc_type"],
                         "year_axis": it["year"], "conflict": None, "filename": None, "target_path": None,
                         "conclusion": "rejected_by_review"}
        else:
            placement = {"folder": None, "l1": None, "l2": None, "l2_label": None, "doc_type": it["doc_type"],
                         "year_axis": it["year"], "conflict": None, "filename": None, "target_path": None,
                         "conclusion": "rejected_insufficient_evidence"}
        # v4 pure increment: naming basis mechanically derived from the
        # metadata actually used (surname rule, year provenance incl. a
        # non-adopted filename-year candidate, slug source). The filename
        # itself is produced by plan_placement exactly as before.
        _slug_src = "title" if it.get("title") else "filename_stem"
        _year_part = (f"year {it['year']} via {it.get('year_source')}" if it.get("year")
                      else "year missing -> unknown-year (honest degradation, not fabricated)"
                           + (f"; filename carries year-like candidate {it['filename_year_candidate']} (recorded, not adopted)"
                              if it.get("filename_year_candidate") else ""))
        placement["naming_basis"] = (f"surname '{first_author_surname(it.get('authors'))}' via {surname_form(it.get('authors'))} "
                                     f"from authors={it.get('authors')!r}; {_year_part}; "
                                     f"title slug from {_slug_src}; template surname-year-title-slug{it.get('ext') or '.txt'}")
        rec = {k: it.get(k) for k in ("id", "path", "ext", "size", "sha256", "mode_octal", "readable", "writable",
                                      "title", "authors", "year", "year_source", "year_events", "filename_year_candidate", "venue", "keywords",
                                      "doi", "doi_valid", "version_kind", "version_source", "doc_type",
                                      "text_available", "encoding", "damaged_ratio", "extraction_note", "metadata_sources")}
        rec["classification"] = {k: cls.get(k) for k in ("conclusion", "primary", "labels", "confidence", "runner_up", "margin", "primary_score", "reason", "boundary_note", "confidence_basis")}
        rec["scores"] = cls["scores"]
        rec["evidence_anchors"] = anchors
        rec["tags"] = tags
        rec["placement"] = placement
        rec["_source_path"] = it["source_path"]
        records.append(rec)
    # version clusters adjust placement for duplicates/preprints
    clusters = cluster_versions(records)
    role_of = {}
    for c in clusters:
        for mid, role in c["roles"].items(): role_of[mid] = (c["cluster_id"], role)
    for r in records:
        if r["id"] in role_of:
            cid, role = role_of[r["id"]]
            r["version_cluster"] = cid; r["version_role"] = role
            if role == "exact_duplicate" and r["placement"]["folder"]:
                r["placement"]["folder"] = f"library/_archive/duplicates/{cid}"
                r["placement"]["conclusion"] = "archived_duplicate"
            elif role == "preprint_version" and r["placement"]["folder"]:
                r["placement"]["folder"] = f"library/_archive/versions/{cid}"
                r["placement"]["conclusion"] = "archived_preprint"
            elif role == "supplement":
                r["placement"]["conclusion"] = "filed_supplement"
    conflicts = plan_placement(records)
    # admin-note vs hash conflicts
    by_name = {Path(r["path"]).name: r for r in records}
    for note in admin_notes:
        if not re.search(r"(?i)revised|修订", note["text"]): continue
        named = sorted((note["text"].find(name), name) for name in by_name if name in note["text"])
        if not named: continue
        r = by_name[named[0][1]]  # the claimed-revised file is named first
        twins = [o for o in records if o["sha256"] == r["sha256"] and o["id"] != r["id"]]
        if twins:
            conflicts.append({"item": r["id"], "kind": "admin_note_claims_revision_but_hash_identical",
                              "with": twins[0]["id"],
                              "conclusion": "note contradicts hash; treated as exact duplicate, conflict reported not resolved by preference"})
    # organized copies (originals untouched)
    lib_root = output_dir / "library"
    if lib_root.exists(): shutil.rmtree(lib_root)
    manifest = []
    for r in records:
        entry = {"item": r["id"], "source": r["path"], "sha256_before": r["sha256"],
                 "target": r["placement"]["target_path"], "op": "none" if not r["placement"]["target_path"] else "copy",
                 "inverse": "delete the organized copy at target; original untouched",
                 "conclusion": r["placement"]["conclusion"]}
        if r["placement"]["target_path"]:
            dst = output_dir / r["placement"]["target_path"]
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(r["_source_path"], dst)
            entry["sha256_after"] = sha256_bytes(dst.read_bytes())
            entry["hash_verified"] = entry["sha256_after"] == r["sha256"]
        manifest.append(entry)
    # index + search
    questions = (case.get("questions") or case.get("search_questions") or case.get("queries")
                 or ((case.get("search") or {}).get("questions") if isinstance(case.get("search"), dict) else None)) or []
    search = search_answers(questions, records, tfidf, item_vecs)
    index_rows = [{"item": r["id"], "title": r["title"], "authors": r["authors"], "year": r["year"],
                   "primary_category": r["classification"]["primary"], "labels": r["classification"]["labels"],
                   "tags": [t["canonical"] for t in r.get("tags") or []],
                   "target_path": r["placement"]["target_path"], "doi": r["doi"], "doc_type": r["doc_type"]}
                  for r in records]
    inverted = defaultdict(list)
    for r, toks in zip(records, docs_tokens):
        for t in set(toks): inverted[t].append(r["id"])
    def _tag_vocabulary(cid):
        counts = Counter()
        facets = {}
        for r in records:
            if r["classification"]["primary"] != cid: continue
            for t in r.get("tags") or []:
                counts[t["canonical"]] += 1; facets[t["canonical"]] = t["facet"]
        return [{"tag": t, "facet": facets[t], "count": n} for t, n in counts.most_common(20)]
    taxonomy_tree = {"mode": taxonomy.get("mode"), "induced": bool(taxonomy.get("induced")),
                     "levels": ["L1 domain", "L2 subtopic", "facet: doc_type", "facet: year"],
                     "categories": [{"id": c["id"], "label": c.get("label", c["id"]),
                                     "definition": c.get("definition"), "inclusion": c.get("inclusion") or [],
                                     "exclusion": c.get("exclusion") or [], "boundary_rule": c.get("boundary_rule"),
                                     "l2_subtopics": l2_map[c["id"]],
                                     "prototype_top_terms": protos[c["id"]]["top_terms"],
                                     "prototype_seeds": protos[c["id"]]["seeds"],
                                     "prototype_expansion_seeds": protos[c["id"]].get("expansion_seeds") or [],
                                     "tag_vocabulary": _tag_vocabulary(c["id"]),
                                     "member_count": sum(1 for r in records if r["classification"]["primary"] == c["id"])}
                                    for c in taxonomy["categories"]]}
    counts = Counter(r["classification"]["conclusion"] for r in records)
    uncertainties = [{"item": r["id"], "conclusion": r["classification"]["conclusion"],
                      "confidence": r["classification"]["confidence"],
                      "primary": r["classification"]["primary"], "runner_up": r["classification"]["runner_up"],
                      "margin": r["classification"]["margin"],
                      "settling_evidence": ("confirm or override in decisions.json with a quote from the item"
                                            if r["classification"]["conclusion"] == "classified_low_confidence"
                                            else "supply extractable text or metadata for this item")}
                     for r in records if r["classification"]["conclusion"] in ("classified_low_confidence", "rejected_insufficient_evidence")]
    file_types = {"by_extension": dict(Counter(r["ext"] or "(none)" for r in records)),
                  "by_doc_type": dict(Counter(r["doc_type"] for r in records)),
                  "no_text_layer": [r["id"] for r in records if not r["text_available"]],
                  "encoding_damaged": [r["id"] for r in records if r["damaged_ratio"] and r["damaged_ratio"] > 0.005]}
    facts = {
        "case_id": case.get("case_id"),
        "summary": {"items": len(records), "sidecar_evidence_files": sidecars,
                    "conclusions": dict(counts), "clusters": len(clusters), "conflicts": len(conflicts),
                    "method": "L1/L2 taxonomy induction + TF-IDF prototype-centroid classification + placement planning",
                    "scoring_note": "single-pass centroid scoring on direct content tokens (score = cosine(positive) - 0.5*cosine(negative) + direct-support bonus); synonym/abbreviation reach is recorded as annotation only and never scored"},
        "taxonomy_tree": taxonomy_tree,
        "inventory": [{"item": r["id"], "path": r["path"], "sha256": r["sha256"], "size": r["size"],
                       "ext": r["ext"], "readable": r["readable"], "mode_octal": r["mode_octal"],
                       "text_available": r["text_available"], "extraction_note": r["extraction_note"]} for r in records],
        "classification": [{"item": r["id"], "path": r["path"], **r["classification"],
                            "evidence_anchors": r["evidence_anchors"], "tags": r.get("tags") or [],
                            # v4: full score detail (veto notes, negated and
                            # synonym-annotation phrases, contributing terms)
                            # instead of the trimmed subset; same conclusions,
                            # deeper audit trail.
                            "scores": r["scores"]}
                           for r in records],
        "tags": [{"item": r["id"], "path": r["path"], "primary_category": r["classification"]["primary"],
                  "tags": r.get("tags") or []} for r in records],
        "placement_plan": [{"item": r["id"], "source": r["path"], **r["placement"],
                            "sha256_before": m["sha256_before"], "sha256_after": m.get("sha256_after"),
                            "hash_verified": m.get("hash_verified"), "op": m["op"], "inverse": m["inverse"]}
                           for r, m in zip(records, manifest)],
        "duplicates_and_versions": clusters,
        "conflicts": conflicts,
        "search_results": search,
        "index": {"rows": index_rows, "inverted_index_terms": len(inverted)},
        "uncertainties": uncertainties,
        "change_log": change_log,
        "prototypes": {cid: {"top_terms": p["top_terms"], "seeds": p["seeds"],
                             "expansion_seeds": p.get("expansion_seeds") or []} for cid, p in protos.items()},
        "evidence": [{"item": r["id"], "anchors": r["evidence_anchors"]} for r in records],
        "metadata": [{"item": r["id"], "title": r["title"], "authors": r["authors"], "year": r["year"],
                      "year_source": r["year_source"], "year_events": r["year_events"],
                      "filename_year_candidate": r.get("filename_year_candidate"), "venue": r["venue"],
                      "doi": r["doi"], "doi_valid": r["doi_valid"], "version_kind": r["version_kind"],
                      # v4 pure increment: core fields still missing are
                      # named per item (missing = not fabricated), so
                      # metadata completeness is checkable field by field.
                      "missing_fields": [k for k in ("title", "authors", "year", "venue", "doi") if not r.get(k)],
                      "sources": r["metadata_sources"]} for r in records],
        "file_types": file_types,
        "permissions": [{"item": r["id"], "mode_octal": r["mode_octal"], "readable": r["readable"], "writable": r["writable"]} for r in records],
    }
    # The three required result blocks, assembled from the same generated
    # facts (no new product types): deliverable / operation evidence /
    # failure & recovery.
    facts["deliverable"] = {"classification": facts["classification"],
                            "placement_plan": facts["placement_plan"],
                            "duplicates_and_versions": clusters,
                            "index_rows": index_rows,
                            "organized_library": "library/ (hash-verified copies; originals untouched)"}
    facts["operation_evidence"] = {"inventory": facts["inventory"], "manifest": manifest,
                                   "permissions": facts["permissions"], "change_log": change_log,
                                   "prototypes": facts["prototypes"]}
    facts["failure_recovery"] = {"uncertainties": uncertainties, "conflicts": conflicts,
                                 "rejected": [{"item": r["id"], "conclusion": r["classification"]["conclusion"],
                                               "reason": r["classification"].get("reason")}
                                              for r in records if r["classification"]["conclusion"].startswith("rejected")],
                                 "rollback": "Delete the organized copies listed in the manifest; originals were never moved or deleted."}
    result, unfilled = fill_contract(contract, facts)
    result["case_id"] = case.get("case_id")
    missing = []
    for u in uncertainties: missing.append(f"{u['item']}: {u['conclusion']} ({u['settling_evidence']})")
    for c in conflicts: missing.append(f"conflict {c['item']}: {c['kind']} — {c['conclusion']}")
    for s in search:
        if s["status"] == "no_hit_in_library": missing.append(f"search no-hit: {s['question']}")
    for f in unfilled: missing.append(f"contract field unfilled: {f}")
    status = "completed" if not missing else "partial"
    if "status" in contract:
        result["status"] = status
        if "status" in unfilled:
            unfilled.remove("status")
            missing = [m for m in missing if m != "contract field unfilled: status"]
            status = "completed" if not missing else "partial"
            result["status"] = status
    result["_status"] = status
    result["status"] = status  # honest status is always present, contract or not
    result["unfilled_contract_fields"] = unfilled
    result["missing"] = missing
    # write outputs
    for r in records: r.pop("_source_path", None)
    write_json(output_dir / "result.json", result)
    write_json(output_dir / "classification.json", {"taxonomy_tree": taxonomy_tree, "records": records})
    write_json(output_dir / "placement_plan.json", {"manifest": manifest, "conflicts": conflicts, "clusters": clusters})
    write_json(output_dir / "library_index.json", {"rows": index_rows, "inverted_index": {k: v for k, v in sorted(inverted.items())}})
    write_json(output_dir / "search_results.json", search)
    with open(output_dir / "library_index.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["item", "title", "authors", "year", "primary_category", "target_path", "doi", "doc_type"])
        w.writeheader()
        for row in index_rows: w.writerow({k: row.get(k) for k in w.fieldnames})
    (output_dir / "INDEX.md").write_text("# Library index\n\n" + "\n".join(
        f"- {r['id']} · {r['title'] or r['path']} → {r['placement']['target_path'] or r['placement']['conclusion']}" for r in records) + "\n", encoding="utf-8")
    audit = ["# Audit report", "",
             f"Items: {len(records)} · conclusions: {dict(counts)} · clusters: {len(clusters)} · conflicts: {len(conflicts)}",
             f"Status: {status}", "", "## Per-item conclusions"]
    for r in records:
        c = r["classification"]
        audit.append(f"- {r['id']} `{r['path']}` → {c['conclusion']} primary={c['primary']} conf={c['confidence']} "
                     f"margin={c['margin']} target={r['placement']['target_path']}")
        if r.get("tags"):
            audit.append(f"  tags: {', '.join(t['tag'] + ' [' + t['facet'] + ']' for t in r['tags'])}")
        if c.get("boundary_note"):
            audit.append(f"  boundary: {c['boundary_note']}")
        if c.get("confidence_basis"):
            audit.append(f"  confidence basis: {c['confidence_basis']}")
        if r["placement"].get("naming_basis"):
            audit.append(f"  naming basis: {r['placement']['naming_basis']}")
        _missing_meta = [k for k in ("title", "authors", "year", "venue", "doi") if not r.get(k)]
        if _missing_meta:
            audit.append(f"  metadata missing (not fabricated): {', '.join(_missing_meta)}"
                         + (f"; filename year candidate {r['filename_year_candidate']} recorded, not adopted"
                            if r.get("filename_year_candidate") else ""))
    audit += ["", "## Conflicts"] + ([f"- {c['item']}: {c['kind']} — {c['conclusion']}" for c in conflicts] or ["- none"])
    audit += ["", "## Rollback", "Delete organized copies listed in placement_plan.json manifest; originals were never moved."]
    (output_dir / "audit_report.md").write_text("\n".join(audit) + "\n", encoding="utf-8")
    # work files: flat decisions template for the agent. primary_category
    # starts null (current_primary is information only) so an untouched
    # build can never masquerade as a review. Re-running init preserves
    # agent edits already made instead of silently discarding them.
    dec_path = work_dir / "decisions.json"
    if not dec_path.exists() or decisions.get("_regenerate"):
        existing = load_json(dec_path, {}) or {}
        def _agent_set(d):
            return bool(d.get("primary_category") or d.get("decision")
                        or str(d.get("rationale") or "").strip() or str(d.get("evidence_quote") or "").strip())
        kept = {d["id"]: d for d in (existing.get("items") or []) if isinstance(d, dict) and d.get("id") and _agent_set(d)}
        template_items = []
        for u in uncertainties:
            if u["item"] in kept:
                entry = dict(kept.pop(u["item"])); entry["current_primary"] = u["primary"]
                template_items.append(entry)
            else:
                template_items.append({"id": u["item"], "current_primary": u["primary"],
                                       "primary_category": None, "decision": "",
                                       "rationale": "", "evidence_quote": ""})
        template_items += list(kept.values())
        write_json(dec_path, {"items": template_items,
                              "metadata_corrections": existing.get("metadata_corrections") or []})
    write_json(work_dir / "state.json", {"case_id": case.get("case_id"), "items": len(records),
                                         "contract": contract, "input_dir": str(input_dir)})
    return {"records": records, "missing": missing, "status": status, "unfilled": unfilled, "counts": dict(counts)}

def print_missing(out):
    print(f"items={len(out['records'])} conclusions={out['counts']} status={out['status']}")
    if out["missing"]:
        print("MISSING:")
        for m in out["missing"]: print(f"  - {m}")
    else:
        print("MISSING: none")

def _result_matches_records(result, records):
    """result.json's classification block (when contract-shaped as a list of
    per-item dicts) must agree with classification.json record by record."""
    block = result.get("classification")
    if isinstance(block, dict): block = block.get("classification")
    if not isinstance(block, list) or not block or not isinstance(block[0], dict) or "item" not in block[0]:
        return True  # contract mapped the field elsewhere; other checks cover presence
    by_item = {r["id"]: r["classification"] for r in records}
    if {b.get("item") for b in block} != set(by_item): return False
    return all(b.get("primary") == by_item[b["item"]]["primary"]
               and b.get("conclusion") == by_item[b["item"]]["conclusion"] for b in block)

def verify(case, contract, work_dir, output_dir):
    output_dir = Path(output_dir); checks = []
    result = load_json(output_dir / "result.json", {})
    cls = load_json(output_dir / "classification.json", {})
    plan = load_json(output_dir / "placement_plan.json", {})
    records = cls.get("records") or []
    checks.append(("result_exists", bool(result)))
    checks.append(("case_id_matches", bool(case.get("case_id")) and result.get("case_id") == case.get("case_id")))
    checks.append(("contract_fields_present", all(f in result for f in contract)))
    unfilled = result.get("unfilled_contract_fields") or []
    checks.append(("contract_fields_nonnull_or_listed",
                   all(result.get(f) is not None or f in unfilled for f in contract)))
    checks.append(("status_consistent",
                   result.get("status") in ("completed", "partial")
                   and (result.get("status") == "completed") == (not result.get("missing") and not unfilled)))
    checks.append(("result_matches_classification", _result_matches_records(result, records)))
    manifest_targets = {e["item"]: e.get("target") for e in (plan.get("manifest") or [])}
    checks.append(("manifest_matches_placement",
                   bool(records) and all(manifest_targets.get(r["id"]) == r["placement"]["target_path"] for r in records)))
    checks.append(("every_item_has_final_conclusion",
                   bool(records) and all(r["classification"]["conclusion"] in
                       ("classified", "classified_low_confidence", "rejected_insufficient_evidence", "rejected_by_review") for r in records)))
    checks.append(("no_pending_bucket", all("needs_human" not in json.dumps(r["classification"]) for r in records)))
    targets = [r["placement"]["target_path"] for r in records if r["placement"]["target_path"]]
    checks.append(("placement_targets_unique", len(targets) == len(set(t.casefold() for t in targets))))
    hashes_ok = True
    for e in plan.get("manifest") or []:
        if e.get("target"):
            p = output_dir / e["target"]
            if not p.exists() or sha256_bytes(p.read_bytes()) != e["sha256_before"]: hashes_ok = False
    checks.append(("organized_copies_hash_verified", hashes_ok))
    checks.append(("classified_have_evidence_or_review", all(
        (r["evidence_anchors"] or str(r["classification"]["confidence"]).startswith("review_"))
        for r in records if r["classification"]["conclusion"] == "classified")))
    idx = load_json(output_dir / "library_index.json", {})
    checks.append(("index_covers_all_items", len(idx.get("rows") or []) == len(records)))
    failed = [n for n, ok in checks if not ok]
    for n, ok in checks: print(f"  {'PASS' if ok else 'FAIL'} {n}")
    print("SELF_CHECK: PASS" if not failed else f"SELF_CHECK: FAIL ({', '.join(failed)})")
    return 0 if not failed else 1

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("command", nargs="?", choices=["init", "build", "verify"])
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--input-dir", default="/input")
    ap.add_argument("--work-dir", default="/app/work/classify")
    ap.add_argument("--output-dir", default="/app/output")
    ap.add_argument("--auto", action="store_true", help="run init+build+verify in one go")
    args = ap.parse_args()
    case, contract = read_case(args.case)
    work_dir = Path(args.work_dir)
    if args.auto or args.command == "init":
        out = run_pipeline(case, contract, args.input_dir, work_dir, args.output_dir, {"_regenerate": True})
        print_missing(out)
        if args.auto:
            dec = load_json(work_dir / "decisions.json", {})
            out = run_pipeline(case, contract, args.input_dir, work_dir, args.output_dir, dec)
            print_missing(out)
            return verify(case, contract, work_dir, args.output_dir)
        return 0
    if args.command == "build":
        dec = load_json(work_dir / "decisions.json", {})
        state = load_json(work_dir / "state.json", {})
        out = run_pipeline(case, contract, state.get("input_dir") or args.input_dir, work_dir, args.output_dir, dec)
        print_missing(out)
        return 0
    if args.command == "verify":
        return verify(case, contract, work_dir, args.output_dir)
    ap.print_help(); return 2

if __name__ == "__main__":
    sys.exit(main())
