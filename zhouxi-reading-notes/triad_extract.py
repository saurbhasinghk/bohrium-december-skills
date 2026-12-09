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
POS_CUES = ["提高", "上升", "升高", "增加", "增大", "增强", "促进",
            "增长", "提升", "increases", "increased", "raises",
            "promotes", "higher"]
NEG_CUES = ["下降", "降低", "减少", "减小", "回落", "抑制", "并未",
            "没有", "未见", "不显著", "decreases", "decreased",
            "lowers", "inhibits", "no significant", "did not"]
_NEG_POS_RE = re.compile(
    r"(?:并未|没有|未曾|未能|未|不曾|不再|不(?![断停仅但过]))"
    r"(?:显著|明显|进一步|继续|再)?(?:提高|上升|升高|增加|增大|增强|增长|提升|促进)")
_NEG_NEG_RE = re.compile(
    r"(?:并未|没有|未曾|未能|未|不曾|不再|不(?![断停仅但过]))"
    r"(?:显著|明显|进一步|继续|再)?(?:下降|降低|减少|减小|抑制|回落)")
NEGATION_WORDS = ["并未", "没有", "未", "不", "无", "did not", "not ",
                  "no significant", "never"]
COMPOUND_SUFFIX = "率度值量性比"


# ---------------------------------------------------------------- text utils
def decode_bytes(raw):
    """Return (text, encoding, damaged_count). BOM -> utf-8 -> gb18030."""
    if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
        text = raw.decode("utf-16", "replace")
        return text, "utf-16", text.count("\ufffd")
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


def _norm_num(x):
    """22.40 and 22.4 are the same number: format drift in an exported
    quote must not lower its overlap with the source sentence."""
    if "." in x:
        x = x.rstrip("0").rstrip(".")
    return x.lstrip("0") or "0" if x.isdigit() else x


def tokenize(s):
    """EN word tokens + CJK bigrams (function-char filtered)."""
    s = (s or "").lower()
    toks = set(re.findall(r"[a-z][a-z0-9\-]{1,}", s))
    toks |= {_norm_num(x) for x in re.findall(r"\d+(?:\.\d+)?", s)}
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
    low = s.lower()
    if _NEG_POS_RE.search(s) or re.search(
            r"\b(?:did not|does not|do not|not|no|never)\s+"
            r"(?:\w+\s+){0,2}?(?:increase|increased|raise|raised|higher|promote|promoted)\b",
            low):
        return "negative"
    if _NEG_NEG_RE.search(s) or re.search(
            r"\b(?:did not|does not|do not|not|no|never)\s+"
            r"(?:\w+\s+){0,2}?(?:decrease|decreased|lower|lowered|inhibit|inhibited)\b",
            low):
        return "positive"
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
    # no \b: in "2023年" the year is followed by a CJK word char
    years = re.findall(r"(?<!\d)(?:19|20)\d{2}(?!\d)", text or "")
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


_STEM_CJK_SUF = re.compile(r"[-_ ]?(?:副本|修订版|修订|终稿|定稿|备份|版本\d+)$")
_STEM_VER_SUF = re.compile(r"[-_ ]?(?:v\d+|rev\d+)$")
_STEM_WORD_SUF = re.compile(r"[-_ ](?:copy|final|backup|new|old|\(\d+\))$")


def stem_key(name):
    stem = os.path.splitext(os.path.basename(name))[0].lower()
    while True:
        new = _STEM_WORD_SUF.sub("", _STEM_VER_SUF.sub(
            "", _STEM_CJK_SUF.sub("", stem)))
        if new == stem or not new:
            return stem
        stem = new


def inventory(input_dir):
    files, failures = [], []
    if not os.path.isdir(input_dir):
        return {"files": [], "duplicates": [], "version_groups": [],
                "directories": [], "file_type_counts": {},
                "failures": [{"file": str(input_dir), "stage": "inventory",
                              "error": "input directory missing or not a directory",
                              "recovery": "recorded; shell result written unless the guard preserves a prior good result"}]}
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


# (pattern, requires_stem_match): a bare "即" is ordinary prose, so it
# only counts as an alias statement when a side resolves to a known file
ALIAS_PATTERNS = [
    (re.compile(r"alias\s*[:：]\s*(.+?)\s*(?:->|→|is|为|即)\s*(.+)", re.I), False),
    (re.compile(r"(.+?)\s*(?:又名|别名|亦称)\s*(.+)"), False),
    (re.compile(r"(.+?)\s+is\s+an?\s+alias\s+of\s+(.+)", re.I), False),
    (re.compile(r"(.+?)\s*即\s*(.+)"), True),
]


def parse_alias_statements(text, known_stems):
    out = []
    for line in (text or "").splitlines():
        for pat, needs_stem in ALIAS_PATTERNS:
            m = pat.search(line.strip())
            if not m:
                continue
            a = norm_ws(m.group(1)).rstrip("。；;，,")
            b = norm_ws(m.group(2)).rstrip("。；;，,")
            if not a or not b or a == b or len(a) > 40 or len(b) > 40:
                break
            if any(ch in a + b for ch in ("=", "。", "；", ";")):
                break  # markup / sentence fragment, not an alias statement
            if needs_stem and stem_key(a) not in known_stems and \
                    stem_key(b) not in known_stems:
                break
            out.append({"alias": a, "canonical": b,
                        "basis": line.strip()[:160]})
            break
    return out


# ---------------------------------------------------------------- extraction
class _MarkParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.text_parts, self.marks, self.title = [], [], ""
        self._mark_stack, self._in_title, self._skip = [], False, 0

    def handle_starttag(self, tag, attrs):
        if tag == "mark":
            self._mark_stack.append([])
        if tag == "title":
            self._in_title = True
        if tag in ("script", "style"):
            self._skip += 1

    def handle_endtag(self, tag):
        if tag == "mark" and self._mark_stack:
            buf = self._mark_stack.pop()
            txt = norm_ws("".join(buf))
            if txt:
                self.marks.append(txt)
            if self._mark_stack:  # nested mark text belongs to the outer mark too
                self._mark_stack[-1].extend(buf)
        if tag == "title":
            self._in_title = False
        if tag in ("script", "style") and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if self._skip:
            return
        if self._in_title:
            self.title += data
        self.text_parts.append(data)
        if self._mark_stack:
            self._mark_stack[-1].append(data)


def _pdf_unescape(s):
    return (s.replace("\\(", "(").replace("\\)", ")")
             .replace("\\\\", "\\"))


def _pdf_streams(raw):
    streams = []
    for m in re.finditer(rb"stream\r?\n(.*?)endstream", raw, re.S):
        data = m.group(1)
        try:
            streams.append(zlib.decompress(data))
        except zlib.error:
            streams.append(data)
    return streams


def _pdf_objects(raw):
    objs = {}
    for m in re.finditer(rb"(\d+)\s+0\s+obj\b(.*?)endobj", raw, re.S):
        objs[int(m.group(1))] = m.group(2)
    return objs


def _pdf_cmap(streams):
    cmap = {}
    for st in streams:
        s = st.decode("latin-1", "replace")
        for m in re.finditer(r"beginbfchar(.*?)endbfchar", s, re.S):
            for a, b in re.findall(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", m.group(1)):
                try:
                    cmap[int(a, 16)] = bytes.fromhex(b).decode("utf-16-be", "replace")
                except Exception:
                    pass
        for m in re.finditer(r"beginbfrange(.*?)endbfrange", s, re.S):
            for a, b, c in re.findall(
                    r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", m.group(1)):
                try:
                    lo, hi, dst = int(a, 16), int(b, 16), int(c, 16)
                    for code in range(lo, min(hi, lo + 512) + 1):
                        cmap[code] = chr(dst + (code - lo))
                except Exception:
                    pass
    return cmap


def _pdf_hex_text(hexs, cmap):
    hexs = re.sub(r"\s+", "", hexs)
    if len(hexs) % 2:
        hexs += "0"
    try:
        raw = bytes.fromhex(hexs)
    except ValueError:
        return ""
    if cmap:
        step = 2 if max(cmap) > 255 else 1
        txt = "".join(cmap.get(int.from_bytes(raw[i:i + step], "big"), "")
                      for i in range(0, len(raw) - step + 1, step))
        if txt.strip():
            return txt
    if raw.startswith(b"\xfe\xff"):
        return raw[2:].decode("utf-16-be", "replace")

    def printable(t):
        return bool(t) and sum(ch.isprintable() or ch in " \t"
                               for ch in t) / max(len(t), 1) >= 0.85
    if len(raw) % 2 == 0:
        txt16 = raw.decode("utf-16-be", "replace")
        if printable(txt16) and any("\u4e00" <= ch <= "\u9fff" for ch in txt16):
            return txt16
    txt = raw.decode("latin-1", "replace")
    return txt if printable(txt) else ""


_PDF_TOKEN_RE = re.compile(
    r"(?P<td>[\d.\-]+\s+(?P<tdy>[\d.\-]+)\s+Td)"
    r"|(?P<tm>[\d.\-]+\s+[\d.\-]+\s+[\d.\-]+\s+[\d.\-]+\s+[\d.\-]+\s+(?P<tmy>[\d.\-]+)\s+Tm)"
    r"|(?P<tj>\((?P<tjtext>(?:\\.|[^()\\])*)\)\s*(?:Tj|'))"
    r"|(?P<hex><(?P<hextext>[0-9A-Fa-f\s]+)>\s*(?:Tj|'))"
    r"|(?P<arr>\[(?P<arrtext>(?:\((?:\\.|[^()\\])*\)|<[0-9A-Fa-f\s]+>|[^\]])*)\]\s*TJ)")


def _pdf_stream_text(stream, cmap):
    """Return (runs, parts): runs = [(y, text)] in stream order."""
    s = stream.decode("latin-1", "replace")
    runs, parts, y = [], [], 0.0
    for m in _PDF_TOKEN_RE.finditer(s):
        if m.group("td"):
            y = float(m.group("tdy"))
        elif m.group("tm"):
            y = float(m.group("tmy"))
        elif m.group("tj"):
            t = _pdf_unescape(m.group("tjtext"))
            if t.strip():
                runs.append((y, t)); parts.append(t)
        elif m.group("hex"):
            t = _pdf_hex_text(m.group("hextext"), cmap)
            if t.strip():
                runs.append((y, t)); parts.append(t)
        elif m.group("arr"):
            seg = ""
            for mm in re.finditer(r"\(((?:\\.|[^()\\])*)\)|<([0-9A-Fa-f\s]+)>",
                                  m.group("arrtext")):
                seg += _pdf_unescape(mm.group(1)) if mm.group(1) is not None \
                    else _pdf_hex_text(mm.group(2), cmap)
            if seg.strip():
                runs.append((y, seg)); parts.append(seg)
    return runs, parts


def extract_pdf(raw):
    """Page-aware stdlib PDF reader: per-page text runs + annotation layer.

    Page order follows the /Pages /Kids list; each annotation keeps the
    page whose /Annots references it, and covered text is mapped from
    that page's runs only. Page text is emitted with [p.N] markers so
    sentence pages survive into anchoring.
    """
    annotations, failures = [], []
    if b"/Encrypt" in raw:
        failures.append("encrypted PDF: annotation layer not decrypted")
    streams = _pdf_streams(raw)
    cmap = _pdf_cmap(streams)
    objs = _pdf_objects(raw)
    kind_map = {"Highlight": "highlight", "Underline": "underline",
                "Text": "margin_note", "FreeText": "margin_note",
                "Square": "margin_note", "Ink": "handwriting",
                "Caret": "comment", "Popup": "comment"}

    def parse_annot(body_bytes, page, runs):
        body = body_bytes.decode("latin-1", "replace")
        sm = re.search(r"/Subtype\s*/(\w+)", body)
        if not sm:
            return None
        kind = kind_map.get(sm.group(1))
        if not kind:
            return None
        cm = re.search(r"/Contents\s*\(((?:\\.|[^()\\])*)\)", body)
        rm = re.search(r"/Rect\s*\[([\d.\s\-]+)\]", body)
        rect = None
        if rm:
            try:
                rect = [float(x) for x in rm.group(1).split()]
            except ValueError:
                rect = None
        quote = ""
        if rect and runs and len(rect) == 4:
            covered = [t for yy, t in runs if rect[1] - 6 <= yy <= rect[3] + 6]
            if not covered:  # margin mark: nearest line by vertical distance
                covered = [min(runs, key=lambda r: abs(r[0] - rect[1]))[1]]
            quote = norm_ws(" ".join(covered))
        return {"kind": kind,
                "comment": _pdf_unescape(cm.group(1)) if cm else "",
                "rect": rect, "page": page, "quote": quote}

    page_nums = []
    for num in sorted(objs):
        if re.search(rb"/Type\s*/Pages\b", objs[num]):
            km = re.search(rb"/Kids\s*\[([^\]]*)\]", objs[num])
            if km:
                page_nums = [int(x) for x in re.findall(rb"(\d+)\s+0\s+R", km.group(1))]
            break
    if not page_nums:
        page_nums = [num for num in sorted(objs)
                     if re.search(rb"/Type\s*/Page[^s]", objs[num])]
    if page_nums:
        page_texts = []
        for pno, pnum in enumerate(page_nums, 1):
            body = objs.get(pnum, b"")
            runs, parts = [], []
            cm = re.search(rb"/Contents\s*(?:\[([^\]]*)\]|(\d+)\s+0\s+R)", body)
            refs = []
            if cm:
                if cm.group(1):
                    refs = [int(x) for x in re.findall(rb"(\d+)\s+0\s+R", cm.group(1))]
                elif cm.group(2):
                    refs = [int(cm.group(2))]
            for ref in refs:
                sm = re.search(rb"stream\r?\n(.*?)endstream", objs.get(ref, b""), re.S)
                if sm:
                    data = sm.group(1)
                    try:
                        data = zlib.decompress(data)
                    except zlib.error:
                        pass
                    r2, p2 = _pdf_stream_text(data, cmap)
                    runs.extend(r2); parts.extend(p2)
            page_texts.append(" ".join(parts))
            am = re.search(rb"/Annots\s*\[([^\]]*)\]", body)
            if am:
                for ref in [int(x) for x in re.findall(rb"(\d+)\s+0\s+R", am.group(1))]:
                    a = parse_annot(objs.get(ref, b""), pno, runs)
                    if a:
                        annotations.append(a)
        text = "\n".join(f"[p.{i + 1}]\n{t}" for i, t in enumerate(page_texts)
                         if t.strip())
        page_count = len(page_nums)
    else:  # fallback: global scan without page structure
        runs, text_parts = [], []
        for stream in streams:
            r2, p2 = _pdf_stream_text(stream, cmap)
            runs.extend(r2); text_parts.extend(p2)
        page_count = len(re.findall(rb"/Type\s*/Page[^s]", raw)) or 1
        body = raw.decode("latin-1", "replace")
        for m in re.finditer(r"/Subtype\s*/(\w+)(.*?)(?=/Subtype\s*/|\Z)", body, re.S):
            a = parse_annot((f"/Subtype /{m.group(1)}" + m.group(2)).encode(
                "latin-1", "replace"), 1 if page_count == 1 else None, runs)
            if a:
                annotations.append(a)
        text = "\n".join(t for t in text_parts if t.strip())
    if not text.strip() and not annotations:
        failures.append("no extractable text or annotations (scan without text layer?)")
    return {"text": text, "annotations": annotations,
            "pages": page_count, "failures": failures}


def extract_docx(raw):
    text, annotations = "", []
    try:
        zf = zipfile.ZipFile(io.BytesIO(raw))
        names = zf.namelist()
        ranges = {}
        if "word/document.xml" in names:
            xml = zf.read("word/document.xml").decode("utf-8", "replace")
            text = norm_ws(re.sub(r"<[^>]+>", " ", xml))
            for m in re.finditer(
                    r'<w:commentRangeStart[^>]*w:id="(\d+)"[^>]*>(.*?)'
                    r'<w:commentRangeEnd[^>]*w:id="\1"', xml, re.S):
                ranges[m.group(1)] = norm_ws(re.sub(r"<[^>]+>", " ", m.group(2)))
        if "word/comments.xml" in names:
            xml = zf.read("word/comments.xml").decode("utf-8", "replace")
            for m in re.finditer(r'<w:comment[^>]*w:id="(\d+)"[^>]*>(.*?)</w:comment>',
                                 xml, re.S):
                ctext = norm_ws(re.sub(r"<[^>]+>", " ", m.group(2)))
                if ctext:
                    annotations.append({"kind": "comment", "comment": ctext,
                                        "quote": ranges.get(m.group(1), ""),
                                        "page": None})
            if not annotations:  # comments without w:id: keep text, no quote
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
TAG_FIELDS = ["tag", "tags", "label", "labels", "标签", "分类"]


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
        tag_raw = _field(row, TAG_FIELDS)
        tags = [t.strip() for t in re.split(r"[,;/、，；|]", tag_raw or "")
                if t.strip()]
        anns.append({"kind": kind, "quote": quote, "comment": comment,
                     "page": int(pm.group(0)) if pm else None,
                     "color": _field(row, COLOR_FIELDS) or None,
                     "tags": tags,
                     "doc_hint": _field(row, DOC_FIELDS),
                     "source_file": source_file, "locator": ""})
    return anns


def _flatten_rows(rows):
    """Flatten nested annotation lists (e.g. Zotero items carrying an
    annotations array) into flat rows, inheriting the parent doc hint."""
    flat = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        subs = None
        for key in ("annotations", "notes", "highlights", "comments"):
            if isinstance(row.get(key), list) and row.get(key):
                subs = row[key]
                break
        if subs:
            hint = _field(row, DOC_FIELDS)
            for sub in subs:
                if isinstance(sub, dict):
                    merged = dict(sub)
                    if hint and not _field(merged, DOC_FIELDS):
                        merged["doc"] = hint
                    flat.append(merged)
        else:
            flat.append(row)
    return flat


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
        anns = rows_to_annotations(
            _flatten_rows(rows) if isinstance(rows, list) else [], source_file)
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
    """==highlight== marks and [批注 p.N] margin lines in TXT/MD.

    A margin note anchors to the nearest preceding sentence (its
    quote), so the triad claim is the marked sentence and the reader
    comment stays the question — not an unlocatable comment-only row.
    """
    anns = []
    marks = page_markers(text)
    for m in re.finditer(r"==(.+?)==", text or "", re.S):
        anns.append({"kind": "highlight", "quote": norm_ws(m.group(1)),
                     "comment": "", "page": page_at(marks, m.start()),
                     "color": None, "doc_hint": "",
                     "source_file": source_file, "locator": ""})
    for m in re.finditer(r"\[(?:批注|note|comment)(?:\s*p\.?\s*(\d+))?\]\s*(.+)",
                         text or "", re.I):
        sents = split_sentences((text or "")[:m.start()])
        anns.append({"kind": "margin_note",
                     "quote": sents[-1] if sents else "",
                     "comment": norm_ws(m.group(2)),
                     "page": int(m.group(1)) if m.group(1)
                     else page_at(marks, m.start()),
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
            except json.JSONDecodeError:
                data = None
            if isinstance(data, dict):
                body_text = ""
                for k in ("text", "content", "body", "full_text", "fulltext"):
                    if isinstance(data.get(k), str) and len(data[k].strip()) >= 20:
                        body_text = data[k]
                        break
                if body_text:  # text-bearing JSON is a document, not a sidecar
                    documents.append(_make_doc(
                        rel, body_text, f,
                        title=str(data.get("title") or "") or None))
                    sidecar_meta[rel] = data
                    continue
                sidecar_meta[rel] = data
                continue
            if isinstance(data, list) and data and \
                    all(isinstance(x, dict) for x in data):
                texts = [str(x.get("text") or x.get("content") or "")
                         for x in data]
                if any(len(t.strip()) >= 20 for t in texts):
                    documents.append(_make_doc(
                        rel, "\n".join(t for t in texts if t.strip()), f))
                    continue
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
    # doc_id must stay unique across versions/duplicates (stem_key is
    # only the grouping key); disambiguate same-stem different-ext files
    seen_ids = {}
    for doc in documents:
        base = doc["doc_id"]
        if base in seen_ids:
            seen_ids[base] += 1
            doc["doc_id"] = f"{base}__{seen_ids[base]}"
        else:
            seen_ids[base] = 1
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
    stem_full = os.path.splitext(rel)[0].replace(os.sep, "__").replace("/", "__")
    return {"doc_id": stem_full or rel, "source_file": rel,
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
        m = re.search(r"(?:作者|Authors?)\s*[:：]?\s*([^\n。，;；]{2,40})",
                      text[:1200])
        if not m:
            m = re.search(r"\bby\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,3})",
                          text[:600])
        if not m:
            m = re.search(r"([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)\s+et al",
                          text[:1200])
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
    def _find(key, raw):
        for d in documents:  # exact doc_id beats a stem (version) match
            if d["doc_id"] == key:
                return d
        for d in documents:
            if stem_key(d["source_file"]) == key:
                return d
        for d in documents:
            if norm_ws(str(d["title"])).lower() == raw.lower():
                return d
        return None

    for stmt in alias_statements:
        alias_doc = _find(stem_key(stmt["alias"]), stmt["alias"])
        canon_doc = _find(stem_key(stmt["canonical"]), stmt["canonical"])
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
            if d["source_file"] == hint:
                return d, "doc_hint"
        hint_id = os.path.splitext(hint)[0].replace(os.sep, "__").replace("/", "__")
        exact = [d for d in documents if d["doc_id"] in (hint, hint_id)]
        if exact:
            quote = norm_ws(ann.get("quote") or "")
            if quote and not any(quote in norm_ws(s)
                                 for s in exact[0]["sentences"]):
                # the hint names the work, but this quote lives in a
                # sibling version: anchor there, not in the version
                # that does not carry it
                siblings = [d for d in documents
                            if d not in exact and
                            stem_key(d["source_file"]) == stem_key(hint)
                            and any(quote in norm_ws(s)
                                    for s in d["sentences"])]
                if siblings:
                    return siblings[0], "doc_hint-version"
            return exact[0], "doc_hint"
        stem_matches = [d for d in documents
                        if stem_key(d["source_file"]) == stem_key(hint)
                        or norm_ws(str(d["title"])).lower()
                        == hint.lower()]
        if stem_matches:
            # a version-group hint must land on the version that
            # actually carries the quote, not the first file listed
            quote = norm_ws(ann.get("quote") or "")
            def _rank(d):
                verbatim = any(quote and quote in norm_ws(s)
                               for s in d["sentences"])
                best = max((overlap(quote, s) for s in d["sentences"]),
                           default=0.0)
                return (not verbatim, -best, d["source_file"])
            return sorted(stem_matches, key=_rank)[0], "doc_hint-version"
    quote = ann.get("quote") or ann.get("comment") or ""
    scored = []
    for d in documents:
        if d["merged_into"]:
            continue
        best_for_doc = max((overlap(quote, sent) for sent in d["sentences"]),
                           default=0.0)
        if best_for_doc > 0:
            scored.append((best_for_doc, d))
    if scored:
        best_score = max(sc for sc, _ in scored)
        ties = [d for sc, d in scored if sc == best_score]
        # an exact-duplicate download ties with its original: cite the
        # canonical file (doc_id == stem), not the -copy variant
        ties.sort(key=lambda d: (d["doc_id"] != stem_key(d["source_file"]),
                                 d["source_file"]))
        return ties[0], f"quote-overlap {best_score:.2f}"
    if documents:
        live = [d for d in documents if not d["merged_into"]]
        return (live[0] if live else documents[0]), "fallback-first-document"
    return None, "no documents"


def _sentence_candidates(doc, quote):
    """Sentences (or short joins spanning a boundary) containing quote."""
    sentences = doc["sentences"]
    cands = [(i, sent) for i, sent in enumerate(sentences)
             if quote in norm_ws(sent)]
    if cands:
        return cands
    for span in (2, 3):
        for i in range(len(sentences) - span + 1):
            joined = "".join(sentences[i:i + span])
            if quote in norm_ws(joined):
                cands.append((i, joined))
        if cands:
            return cands
    return cands


def _eval_candidate(quote, sent):
    ns = norm_ws(sent)
    idx = ns.find(quote)
    trailing = ns[idx + len(quote):idx + len(quote) + 1] if idx >= 0 else ""
    trap = bool(trailing) and trailing in COMPOUND_SUFFIX
    q_dir, s_dir = direction_of(quote), direction_of(sent)
    conflict = q_dir in ("positive", "negative") and \
        s_dir in ("positive", "negative") and q_dir != s_dir
    return trap, conflict, q_dir, s_dir


def _assertion_sig(sent):
    """What a sentence materially asserts: direction + numbers. Two
    occurrences with the same signature make the same claim even when
    their surrounding wording differs."""
    nums = frozenset(_norm_num(x)
                     for x in re.findall(r"\d+(?:\.\d+)?", sent or ""))
    return direction_of(sent), nums


def anchor_annotation(ann, doc):
    """Verify one annotation against its document. Closed verdicts:
    verified / reanchored / contested / ambiguous / unverified.

    Every verbatim occurrence is evaluated (a clean later occurrence
    beats a trapped first one, and the page hint breaks ties); a quote
    spanning a sentence boundary anchors to the joined sentences; a
    quote occurring cleanly on several pages with no page hint is
    ambiguous, never silently pinned to the first page.
    """
    quote = norm_ws(ann.get("quote") or "")
    comment = norm_ws(ann.get("comment") or "")
    result = {"anchor_status": "unverified", "matched_sentence": "",
              "matched_quote": quote, "score": 0.0, "reason": "",
              "page": ann.get("page"), "locator": ann.get("locator") or ""}
    if doc is None:
        result["reason"] = "no document available for anchoring"
        return result
    sentences = doc["sentences"]
    pages = doc.get("sentence_pages", [None] * len(sentences))
    probe = quote or comment
    if not probe:
        result["reason"] = "annotation carries neither quote nor comment text"
        return result
    hint_page = ann.get("page")

    def pick(pool):
        if hint_page is not None:
            for e in pool:
                if e["page"] == hint_page:
                    return e
        return pool[0]

    if quote:
        cands = _sentence_candidates(doc, quote)
        if cands:
            evaluated = []
            for idx, sent in cands:
                trap, conflict, q_dir, s_dir = _eval_candidate(quote, sent)
                evaluated.append({
                    "idx": idx, "sent": sent, "trap": trap,
                    "conflict": conflict, "q_dir": q_dir, "s_dir": s_dir,
                    "page": pages[idx] if idx < len(pages) else None})
            clean = [e for e in evaluated if not e["trap"] and not e["conflict"]]
            result["score"] = 1.0
            if clean:
                chosen = pick(clean)
                result["matched_sentence"] = chosen["sent"]
                result["page"] = chosen["page"] if chosen["page"] is not None \
                    else hint_page
                distinct_pages = {e["page"] for e in clean}
                distinct_sents = {norm_ws(e["sent"]) for e in clean}
                sigs = {_assertion_sig(e["sent"]) for e in clean}
                pages_disp = sorted(pg for pg in distinct_pages
                                    if pg is not None)
                if hint_page is None and len(distinct_pages) > 1 and \
                        len(distinct_sents) > 1 and len(sigs) > 1:
                    # occurrences materially disagree (direction or
                    # numbers differ): the page choice changes the
                    # claim, so this is a genuine ambiguity
                    result["anchor_status"] = "ambiguous"
                    result["reason"] = (
                        f"quote occurs verbatim in {len(clean)} sentences "
                        f"on pages {pages_disp} asserting different "
                        f"directions/numbers; no page hint to "
                        f"disambiguate")
                else:
                    result["anchor_status"] = "verified"
                    result["reason"] = "verbatim quote found in document text" + (
                        f" ({len(clean)} clean occurrence(s) on pages "
                        f"{pages_disp} agree on direction/numbers; "
                        f"earliest/hinted page used, other pages kept "
                        f"as candidate locators)"
                        if len(clean) > 1 else "")
                return result
            chosen = pick(evaluated)
            result["matched_sentence"] = chosen["sent"]
            result["page"] = chosen["page"] if chosen["page"] is not None \
                else hint_page
            result["anchor_status"] = "contested"
            if chosen["trap"]:
                result["reason"] = (
                    f"substring trap: quote is embedded in a compound "
                    f"(…{quote}…); the sentence asserts '{chosen['s_dir']}', "
                    f"not the quote's direction")
            else:
                result["reason"] = (
                    f"negation/direction conflict: quote reads "
                    f"'{chosen['q_dir']}' but its sentence asserts '{chosen['s_dir']}'")
            return result
    # token-overlap re-anchoring against sentences
    scored = [(overlap(probe, sent), i, sent) for i, sent in enumerate(sentences)]
    best_score = max((sc for sc, _, _ in scored), default=0.0)
    result["score"] = round(best_score, 4)
    if best_score >= 0.6:
        ties = [(i, sent) for sc, i, sent in scored if sc == best_score]
        best_idx, best = ties[0]
        if hint_page is not None:
            for i, sent in ties:
                if (pages[i] if i < len(pages) else None) == hint_page:
                    best_idx, best = i, sent
                    break
        q_dir, s_dir = direction_of(probe), direction_of(best)
        result["matched_sentence"] = best
        result["matched_quote"] = best
        result["page"] = pages[best_idx] if best_idx < len(pages) \
            and pages[best_idx] is not None else hint_page
        if q_dir in ("positive", "negative") and \
                s_dir in ("positive", "negative") and q_dir != s_dir:
            result["anchor_status"] = "contested"
            result["reason"] = (f"re-anchored at overlap {best_score:.2f} but "
                                f"direction conflicts ({q_dir} vs {s_dir})")
        elif hint_page is None and len({norm_ws(sent) for _, sent in ties}) > 1 \
                and len({pages[i] if i < len(pages) else None
                         for i, _ in ties}) > 1 \
                and len({_assertion_sig(sent) for _, sent in ties}) > 1:
            result["anchor_status"] = "ambiguous"
            result["reason"] = (f"{len(ties)} sentences tie at overlap "
                                f"{best_score:.2f} on different pages "
                                f"asserting different directions/numbers; "
                                f"no page hint to disambiguate")
        else:
            result["anchor_status"] = "reanchored"
            result["reason"] = (f"quote drifted; re-anchored by token "
                                f"overlap {best_score:.2f}" + (
                                    f" ({len(ties)} tied sentences agree "
                                    f"on direction/numbers; earliest "
                                    f"used)" if len(ties) > 1 else ""))
        return result
    result["reason"] = (f"quote not found; best sentence overlap "
                        f"{best_score:.2f} below 0.60 — missing context")
    best = max(scored, key=lambda x: x[0])[2] if scored else ""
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
    sha_by_doc = {d["doc_id"]: d.get("sha256") for d in documents}
    for rec in anchored:
        # exact-duplicate downloads share a sha256: the same quote in
        # the original and its copy is one annotation, not two
        key = (sha_by_doc.get(rec["doc_id"]) or rec["doc_id"],
               norm_ws(rec.get("quote") or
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
