"""Line ledger ingest for zhouxi literature document parsing.

Distinct core vs the sibling package: every source line becomes a ledger
entry with a concluded verdict, an encoding audit, and a round-trip proof.
Reading order for layout input is reconstructed by recursive XY-cut
partitioning (not gutter-median clustering). Encoding damage is audited
per line: verbatim text is always kept, repair candidates are proposed
with confidence, and damaged lines are concluded as damaged -- never
silently dropped.
"""
import json
import re
import zlib

REPLACEMENT = "\ufffd"
MOJIBAKE_HINTS = ("Ã", "â€", "æ", "ç", "é", "å", "ä", "ï¼", "ã€", "Â")
GREEK = {"α": "alpha", "β": "beta", "γ": "gamma", "δ": "delta", "Δ": "Delta",
         "λ": "lambda", "μ": "mu", "Ω": "Omega", "θ": "theta", "π": "pi",
         "σ": "sigma", "φ": "phi", "ε": "epsilon", "η": "eta", "κ": "kappa"}
MATH_SYMBOLS = set("=<>≤≥±×÷∑∫√∞∂∇∈∝≈≠→←·−") | set(GREEK)
NAMED_HEADINGS = {
    "introduction", "methods", "method", "results", "discussion",
    "conclusions", "conclusion", "abstract", "references", "acknowledgments",
    "acknowledgements", "引言", "绪论", "方法", "实验方法", "结果", "讨论",
    "结论", "摘要", "参考文献", "致谢", "材料与方法", "结果与讨论",
}
PAGE_MARKER = re.compile(r"^===\s*PAGE\s+(\d+)\s*===$", re.I)
PAGENUM = re.compile(r"^\s*[-—–]?\s*\d{1,4}\s*[-—–]?\s*$")
NUMBERED_HEADING = re.compile(r"^(\d+(?:\.\d+){0,3})[\s、.．]+(\S.{0,60})$")
TABLE_CAPTION = re.compile(
    r"^\s*(?:表|Table|TABLE)\s*(\d+)\s*(?:[（(]\s*(?:续|continued)\s*[）)])?\s*[:：.．、]?\s*(.*)$")
FIGURE_CAPTION = re.compile(
    r"^\s*(?:图|Fig\.?|Figure|FIGURE)\s*(\d+)\s*[:：.．、]\s*(.*)$")
FORMULA_NUM = re.compile(r"[（(]\s*(\d{1,3})\s*[）)]\s*$")
REF_ENTRY = re.compile(r"^\s*(?:\[(\d+)\]|(\d+)[.．、])\s*(.*)$")
FOOTNOTE = re.compile(r"^\s*(?:[*†‡§]|注\s*[:：]|Note\s*[:：])")
TABLE_INREF = re.compile(r"(?<![代列])(?:表|Table)\s*(\d+)")
FIGURE_INREF = re.compile(r"(?<![试意地插拼])(?:图|Fig\.?|Figure)\s*(\d+)")
FORMULA_INREF = re.compile(r"(?:式|Eq\.?|Equation)\s*[（(]?\s*(\d+)\s*[）)]?")
CITATION = re.compile(r"\[(\d+)\]")
YEAR = re.compile(r"(?:19|20)\d{2}")
DOI = re.compile(r"10\.\d{4,9}/[^\s,;，；]+")
AFFIL_HINTS = ("大学", "学院", "研究所", "研究院", "实验室", "University",
               "Institute", "College", "Laboratory", "Department", "中心")
AUTHOR_HINT = re.compile(r"^[\u4e00-\u9fffA-Za-z·\s,，、;；\d*†‡]{2,80}$")


def _symbol_density(text):
    if not text:
        return 0.0
    sym = sum(1 for ch in text if not ch.isalnum() and ch not in " \t")
    return sym / len(text)


def _repair_candidates(text):
    """Propose mojibake repairs; return list of (repaired, method, confidence)."""
    out = []
    for enc, method in (("latin1", "utf8-as-latin1"), ("cp1252", "utf8-as-cp1252")):
        try:
            rep = text.encode(enc).decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            continue
        if rep != text and REPLACEMENT not in rep:
            cjk = sum(1 for ch in rep if "\u4e00" <= ch <= "\u9fff")
            conf = 0.9 if cjk >= 3 else 0.6
            out.append((rep, method, conf))
    try:
        rep = text.encode("gbk").decode("utf-8")
        if rep != text and REPLACEMENT not in rep:
            out.append((rep, "utf8-as-gbk", 0.5))
    except (UnicodeEncodeError, UnicodeDecodeError):
        pass
    seen, uniq = set(), []
    for rep, method, conf in out:
        if rep not in seen:
            seen.add(rep)
            uniq.append((rep, method, conf))
    return uniq


def audit_encoding(text):
    """Per-line encoding audit. Returns dict with conclusion, never drops text."""
    reasons = []
    if REPLACEMENT in text:
        reasons.append("replacement_char")
    if any(ord(ch) < 32 and ch not in "\t" for ch in text):
        reasons.append("control_char")
    if any(0x80 <= ord(ch) <= 0x9F for ch in text):
        reasons.append("c1_control")
    mojibake = sum(text.count(h) for h in MOJIBAKE_HINTS)
    if mojibake >= 3:
        reasons.append("mojibake_pattern")
    if _symbol_density(text) > 0.45 and len(text) >= 8:
        reasons.append("symbol_soup")
    candidates = _repair_candidates(text) if reasons else []
    if not reasons:
        return {"encoding_status": "clean", "reasons": [], "repair": None,
                "repair_method": None, "repair_confidence": None}
    best = max(candidates, key=lambda c: c[2]) if candidates else None
    return {"encoding_status": "damaged", "reasons": reasons,
            "repair": best[0] if best else None,
            "repair_method": best[1] if best else None,
            "repair_confidence": best[2] if best else None}


def decode_bytes(raw):
    """Strict-decode bytes; on failure decode per-line with damage flags.

    Returns (text, file_level_notes). Damaged byte ranges become lines
    flagged via replacement chars so the ledger audit catches them --
    the failure is loud, never a silent drop.
    """
    try:
        return raw.decode("utf-8"), []
    except UnicodeDecodeError:
        notes = ["file_not_strict_utf8: decoded with replacement, damaged lines flagged"]
        return raw.decode("utf-8", errors="replace"), notes


def _line(idx, page, text, x0=None, y0=None, x1=None, y1=None, size=None):
    audit = audit_encoding(text)
    return {"id": "L%04d" % idx, "page": page, "idx": idx, "text": text,
            "x0": x0, "y0": y0, "x1": x1, "y1": y1, "size": size,
            "block": None, "verdict": None, "verdict_reason": None,
            "encoding": audit,
            "anchor": {"page": page, "line_start": idx, "line_end": idx}}


def ingest_text(path):
    raw = open(path, "rb").read()
    text, notes = decode_bytes(raw)
    lines, page, idx = [], 1, 0
    saw_marker = False
    for raw_line in text.splitlines():
        m = PAGE_MARKER.match(raw_line.strip())
        if m:
            page = int(m.group(1))
            saw_marker = True
            continue
        if raw_line.strip() == "" :
            idx += 1
            lines.append(_line(idx, page, ""))
            continue
        idx += 1
        lines.append(_line(idx, page, raw_line.strip()))
    pages = sorted({l["page"] for l in lines}) if lines else [1]
    return lines, {"mode": "text", "pages": pages, "notes": notes,
                   "saw_page_markers": saw_marker, "page_width": None,
                   "page_height": None}


def ingest_layout(path):
    data = json.load(open(path, encoding="utf-8"))
    lines, idx, pages = [], 0, []
    width = height = None
    for pg in data.get("pages", []):
        pno = int(pg.get("page", len(pages) + 1))
        pages.append(pno)
        width = pg.get("width", width)
        height = pg.get("height", height)
        for ln in pg.get("lines", []):
            idx += 1
            lines.append(_line(idx, pno, str(ln.get("text", "")).strip(),
                               ln.get("x0"), ln.get("y0"), ln.get("x1"),
                               ln.get("y1"), ln.get("size")))
    return lines, {"mode": "layout", "pages": sorted(set(pages)), "notes": [],
                   "saw_page_markers": True, "page_width": width,
                   "page_height": height}


# --- minimal PDF extraction with ToUnicode CMap support (stdlib only) ---
def _pdf_streams(raw):
    streams = []
    for m in re.finditer(rb"stream\r?\n(.*?)endstream", raw, re.S):
        data = m.group(1).rstrip(b"\r\n")
        try:
            streams.append(zlib.decompress(data))
        except zlib.error:
            streams.append(data)
    return streams


def _parse_tounicode(streams):
    cmap = {}
    for s in streams:
        try:
            t = s.decode("latin1")
        except UnicodeDecodeError:
            continue
        for m in re.finditer(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", t):
            src, dst = m.group(1), m.group(2)
            if len(src) <= 4 and len(dst) % 4 == 0 and len(dst) >= 4:
                try:
                    cmap[int(src, 16)] = bytes.fromhex(dst).decode("utf-16-be")
                except (ValueError, UnicodeDecodeError):
                    pass
        for m in re.finditer(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", t):
            try:
                lo, hi, base = int(m.group(1), 16), int(m.group(2), 16), int(m.group(3), 16)
                for code in range(lo, min(hi, lo + 512) + 1):
                    cmap[code] = chr(base + (code - lo))
            except ValueError:
                pass
    return cmap


def _decode_pdf_string(token, cmap):
    token = token.strip()
    if token.startswith("<") and token.endswith(">"):
        hexs = re.sub(r"\s", "", token[1:-1])
        if len(hexs) % 2:
            hexs += "0"
        raw = bytes.fromhex(hexs)
        if cmap and len(raw) >= 2:
            out = []
            for i in range(0, len(raw) - 1, 2):
                code = (raw[i] << 8) | raw[i + 1]
                out.append(cmap.get(code, REPLACEMENT))
            return "".join(out)
        return raw.decode("latin1")
    if token.startswith("(") and token.endswith(")"):
        body = token[1:-1].replace("\\(", "(").replace("\\)", ")").replace("\\\\", "\\")
        return body
    return ""


def ingest_pdf(path):
    raw = open(path, "rb").read()
    if not raw.startswith(b"%PDF"):
        raise ValueError("not a PDF file")
    if b"/Encrypt" in raw:
        raise ValueError("encrypted PDF: text layer not accessible")
    streams = _pdf_streams(raw)
    cmap = _parse_tounicode(streams)
    lines, idx, page = [], 0, 0
    notes = []
    if cmap:
        notes.append("tounicode_cmap_entries=%d" % len(cmap))
    content_streams = [s for s in streams if b"Tj" in s or b"TJ" in s]
    if not content_streams:
        notes.append("no_text_showing_operators: scanned/image-only PDF suspected")
    for s in content_streams:
        page += 1
        t = s.decode("latin1")
        x = y = 0.0
        size = 10.0
        cur = []
        tokens = re.findall(r"<[^>]*>|\((?:\\.|[^()\\])*\)|\[.*?\]|-?\d+\.?\d*|/[A-Za-z0-9]+|[A-Za-z'\"*]+", t, re.S)
        stack = []
        def flush():
            nonlocal cur, idx
            text = "".join(cur).strip()
            cur = []
            if text:
                idx += 1
                # PDF y grows upward from bottom-left; ledger uses top origin
                y_top = 842.0 - y - size
                lines.append(_line(idx, page, text, x, y_top,
                                   x + 0.5 * size * len(text), y_top + size, size))
        for tok in tokens:
            if tok in ("Tj", "'", '"'):
                if stack:
                    cur.append(_decode_pdf_string(stack[-1], cmap))
                if tok in ("'", '"'):
                    flush()
                stack = []
            elif tok == "TJ":
                if stack:
                    arr = stack[-1]
                    for part in re.findall(r"<[^>]*>|\((?:\\.|[^()\\])*\)", arr):
                        cur.append(_decode_pdf_string(part, cmap))
                stack = []
            elif tok == "Tm":
                if len(stack) >= 6:
                    try:
                        x, y = float(stack[-2]), float(stack[-1])
                    except ValueError:
                        pass
                flush()
                stack = []
            elif tok in ("Td", "TD"):
                flush()
                stack = []
            elif tok == "T*":
                flush()
                stack = []
            elif tok == "Tf":
                if stack:
                    try:
                        size = float(stack[-1])
                    except ValueError:
                        pass
                stack = []
            elif tok in ("BT", "ET"):
                flush()
                stack = []
            else:
                stack.append(tok)
        flush()
    pages = sorted({l["page"] for l in lines}) or [1]
    return lines, {"mode": "layout", "pages": pages, "notes": notes,
                   "saw_page_markers": True, "page_width": 595,
                   "page_height": 842}


# --- recursive XY-cut reading order ---
def _largest_gap(intervals, min_gap):
    """intervals: list of (lo, hi, item). Return (gap_lo, gap_hi) of widest valley."""
    if len(intervals) < 2:
        return None
    ordered = sorted(intervals, key=lambda v: v[0])
    best = None
    covered_hi = ordered[0][1]
    for lo, hi, _ in ordered[1:]:
        if lo > covered_hi:
            gap = lo - covered_hi
            if gap >= min_gap and (best is None or gap > best[1] - best[0]):
                best = (covered_hi, lo)
        covered_hi = max(covered_hi, hi)
    return best


def _xycut(block, log, depth=0):
    if len(block) <= 1 or depth > 12:
        return list(block)
    xs = [(l["x0"], l["x1"], l) for l in block if l["x0"] is not None]
    if len(xs) == len(block):
        gap = _largest_gap(xs, 14.0)
        if gap:
            mid = (gap[0] + gap[1]) / 2.0
            left = [l for l in block if (l["x0"] + l["x1"]) / 2.0 < mid]
            right = [l for l in block if (l["x0"] + l["x1"]) / 2.0 >= mid]
            # lines crossing the valley are separators, not column members
            crossing = [l for l in block if l["x0"] < gap[0] and l["x1"] > gap[1]]
            if crossing:
                log.append({"cut": "vertical_with_separators", "depth": depth,
                            "gap": [round(gap[0], 1), round(gap[1], 1)],
                            "separators": [l["id"] for l in crossing]})
                plain = [l for l in block if l not in crossing]
                return _order_with_separators(plain, crossing, gap, log, depth)
            if left and right:
                log.append({"cut": "vertical", "depth": depth,
                            "gap": [round(gap[0], 1), round(gap[1], 1)]})
                return _xycut(left, log, depth + 1) + _xycut(right, log, depth + 1)
    ys = [(l["y0"], l["y1"], l) for l in block if l["y0"] is not None]
    if len(ys) == len(block):
        heights = sorted(l["y1"] - l["y0"] for l in block)
        med = heights[len(heights) // 2] if heights else 10.0
        gap = _largest_gap(ys, max(8.0, 1.9 * med))
        if gap:
            mid = (gap[0] + gap[1]) / 2.0
            top = [l for l in block if (l["y0"] + l["y1"]) / 2.0 < mid]
            bottom = [l for l in block if (l["y0"] + l["y1"]) / 2.0 >= mid]
            if top and bottom:
                log.append({"cut": "horizontal", "depth": depth,
                            "gap": [round(gap[0], 1), round(gap[1], 1)]})
                return _xycut(top, log, depth + 1) + _xycut(bottom, log, depth + 1)
    return sorted(block, key=lambda l: (l["y0"] or 0, l["x0"] or 0))


def _order_with_separators(plain, separators, gap, log, depth):
    ordered = []
    seps = sorted(separators, key=lambda l: l["y0"] or 0)
    remaining = list(plain)
    for sep in seps:
        above = [l for l in remaining if (l["y0"] or 0) < (sep["y0"] or 0)]
        remaining = [l for l in remaining if l not in above]
        ordered.extend(_xycut(above, log, depth + 1))
        ordered.append(sep)
    ordered.extend(_xycut(remaining, log, depth + 1))
    return ordered


def order_lines(lines, meta):
    """Return (ordered_lines, cut_log). Text mode keeps file order, stated."""
    log = []
    if meta["mode"] != "layout":
        for l in lines:
            l["block"] = "page%d" % l["page"]
        return list(lines), [{"cut": "none_text_mode"}]
    ordered = []
    for page in meta["pages"]:
        block = [l for l in lines if l["page"] == page and l["text"] != ""]
        page_log = []
        result = _xycut(block, page_log)
        for entry in page_log:
            entry["page"] = page
        log.extend(page_log)
        for pos, l in enumerate(result):
            l["block"] = "p%d-b%d" % (page, pos)
        ordered.extend(result)
    return ordered, log


def _digit_norm(text):
    return re.sub(r"\d+", "#", text.strip().lower())


def classify(ordered, meta, all_lines):
    """Assign a concluded verdict to every non-empty line. No pending bucket."""
    pages = meta["pages"]
    height = meta.get("page_height") or 842
    by_page = {p: [l for l in ordered if l["page"] == p] for p in pages}
    margin_texts = {}
    for p, plines in by_page.items():
        for l in plines:
            in_margin = False
            if meta["mode"] == "layout" and l["y0"] is not None:
                in_margin = l["y0"] < 0.08 * height or l["y0"] > 0.92 * height
            else:
                in_margin = l is plines[0] or l is plines[-1]
            l["_margin"] = in_margin
            if in_margin:
                margin_texts.setdefault(_digit_norm(l["text"]), set()).add(p)
    in_refs = False
    for i, l in enumerate(ordered):
        text = l["text"]
        if l["encoding"]["encoding_status"] == "damaged":
            l["verdict"] = "damaged"
            l["verdict_reason"] = "encoding:" + ",".join(l["encoding"]["reasons"])
            continue
        if l.get("_margin") and PAGENUM.match(text):
            l["verdict"], l["verdict_reason"] = "stripped_pagenum", "margin page-number pattern"
            continue
        if l.get("_margin") and len(margin_texts.get(_digit_norm(text), set())) >= 2:
            kind = "stripped_header"
            if meta["mode"] == "layout" and l["y0"] is not None and l["y0"] > 0.92 * height:
                kind = "stripped_footer"
            elif meta["mode"] != "layout":
                plines = by_page[l["page"]]
                kind = "stripped_footer" if l is plines[-1] else "stripped_header"
            l["verdict"], l["verdict_reason"] = kind, "repeated margin line across pages"
            continue
        stripped_md = text.lstrip("#").strip()
        low = stripped_md.lower().rstrip(":：")
        if low in NAMED_HEADINGS and len(text) <= 40:
            l["verdict"], l["verdict_reason"] = "heading", "named heading whole-line"
            in_refs = low in ("references", "参考文献")
            continue
        m = NUMBERED_HEADING.match(stripped_md)
        if m and len(text) <= 90 and not re.search(r"[。；;]\s*\S", text):
            l["verdict"], l["verdict_reason"] = "heading", "numbered heading level %d" % (m.group(1).count(".") + 1)
            in_refs = False
            continue
        if TABLE_CAPTION.match(text) and _caption_ok(ordered, i, "table"):
            l["verdict"], l["verdict_reason"] = "table_caption", "line-start table caption with row block"
            continue
        if FIGURE_CAPTION.match(text):
            l["verdict"], l["verdict_reason"] = "figure_caption", "line-start figure caption"
            continue
        if FOOTNOTE.match(text):
            l["verdict"], l["verdict_reason"] = "footnote", "footnote marker lead"
            continue
        if in_refs and REF_ENTRY.match(text):
            l["verdict"], l["verdict_reason"] = "reference", "entry inside reference section"
            continue
        if in_refs and l["verdict"] is None and _looks_ref_continuation(ordered, i):
            l["verdict"], l["verdict_reason"] = "reference", "reference continuation line"
            continue
        if _is_formula(text):
            l["verdict"], l["verdict_reason"] = "formula", "math symbols with equation number or operator density"
            continue
        if _is_table_row(text):
            l["verdict"], l["verdict_reason"] = "table_row", "multi-cell row pattern"
            continue
        l["verdict"], l["verdict_reason"] = "body", "default concluded as body text"
    for l in ordered:
        l.pop("_margin", None)
    return ordered


def _caption_ok(ordered, i, kind):
    """A table caption needs a following row block or title punctuation.

    In-text mentions such as a mid-sentence reference never reach here
    because the caption regex is anchored at line start; a bare
    line-start mention without rows or punctuation stays body.
    """
    text = ordered[i]["text"]
    if re.search(r"[:：.．、]", text.split(None, 2)[-1] if len(text.split(None, 2)) > 2 else ""):
        return True
    for nxt in ordered[i + 1:i + 4]:
        if nxt["page"] != ordered[i]["page"]:
            break
        if _is_table_row(nxt["text"]):
            return True
    m = TABLE_CAPTION.match(text)
    return bool(m and m.group(2).strip())


def _looks_ref_continuation(ordered, i):
    prev = ordered[i - 1] if i > 0 else None
    return bool(prev and prev.get("verdict") == "reference")


def _is_formula(text):
    symbols = sum(1 for ch in text if ch in MATH_SYMBOLS)
    if FORMULA_NUM.search(text) and symbols >= 1:
        return True
    if symbols >= 3 and "=" in text and len(text) <= 160:
        return True
    return False


def _is_table_row(text):
    if "\t" in text:
        return len([c for c in text.split("\t") if c.strip()]) >= 2
    if text.count("|") >= 2:
        return len([c for c in text.split("|") if c.strip()]) >= 2
    cells = [c for c in re.split(r"\s{2,}", text.strip()) if c.strip()]
    if len(cells) >= 3:
        numeric = sum(1 for c in cells if re.search(r"\d", c))
        if numeric >= 1:
            return True
        # header row: several short label cells, no sentence punctuation
        return all(len(c) <= 16 for c in cells) and not re.search(r"[。；;]", text)
    if len(cells) == 2 and any(re.search(r"\d", c) for c in cells):
        return True
    return False


def split_cells(text):
    if "\t" in text:
        return [c.strip() for c in text.split("\t") if c.strip() != ""]
    if text.count("|") >= 2:
        return [c.strip() for c in text.strip().strip("|").split("|")]
    return [c.strip() for c in re.split(r"\s{2,}", text.strip()) if c.strip() != ""]


def extract_metadata(ordered, meta):
    page1 = [l for l in ordered if l["page"] == meta["pages"][0]
             and l["verdict"] in ("body", "heading")]
    title, title_anchor = None, None
    if meta["mode"] == "layout":
        sized = [l for l in page1 if l["size"]]
        if sized:
            top = max(l["size"] for l in sized)
            title_lines = [l for l in sized if l["size"] >= top - 0.5]
            title = " ".join(l["text"] for l in title_lines)
            title_anchor = title_lines[0]["anchor"] if title_lines else None
    authors, affiliations = [], []
    abstract, keywords = None, []
    idx = 0
    if title is None:
        front = []
        for l in page1:
            if l["verdict"] == "heading":
                break
            front.append(l)
            if len(front) >= 3:
                break
        if front:
            title = front[0]["text"]
            title_anchor = front[0]["anchor"]
            idx = 1
            rest = front[1:]
        else:
            rest = []
    else:
        rest = [l for l in page1 if l["text"] not in (title or "")]
    for l in rest:
        t = l["text"]
        if any(h in t for h in AFFIL_HINTS):
            affiliations.append(t)
        elif AUTHOR_HINT.match(t) and len(t) <= 80 and not re.search(r"[。；;]", t):
            if not authors:
                authors = [a.strip() for a in re.split(r"[,，、;；]", t) if a.strip()]
    for i, l in enumerate(ordered):
        t = l["text"]
        m = re.match(r"^\s*(?:摘要|Abstract)\s*[:：]?\s*(.*)$", t)
        if m and abstract is None:
            parts = [m.group(1)] if m.group(1) else []
            for nxt in ordered[i + 1:]:
                if nxt["verdict"] in ("heading",) or re.match(r"^\s*(?:关键词|Keywords?)\b", nxt["text"]):
                    break
                if nxt["verdict"] == "body":
                    parts.append(nxt["text"])
                if len(parts) > 12:
                    break
            abstract = " ".join(p for p in parts if p).strip() or None
        km = re.match(r"^\s*(?:关键词|Keywords?)\s*[:：]\s*(.*)$", t)
        if km:
            keywords = [k.strip() for k in re.split(r"[;；,，、]", km.group(1)) if k.strip()]
    doi = None
    for l in ordered:
        m = DOI.search(l["text"])
        if m and l["verdict"] != "reference":
            doi = m.group(0)
            break
    return {"title": title, "title_anchor": title_anchor, "authors": authors,
            "affiliations": affiliations, "abstract": abstract,
            "keywords": keywords, "doi": doi}


def build_sections(ordered):
    sections = []
    current = {"id": "S0", "level": 0, "number": None, "title": "front matter",
               "anchor": None, "paragraphs": []}
    sections.append(current)
    para, joins = [], []

    def flush():
        nonlocal para, joins
        if para:
            text = para[0]["text"]
            for prev, nxt in zip(para, para[1:]):
                if text.endswith("-") and nxt["text"][:1].islower():
                    joins.append({"joined": text[-12:] + "|" + nxt["text"][:12],
                                   "anchor": prev["anchor"]})
                    text = text[:-1] + nxt["text"]
                elif re.search(r"[\u4e00-\u9fff]$", text) and re.match(r"^[\u4e00-\u9fff]", nxt["text"]):
                    text += nxt["text"]
                else:
                    text += " " + nxt["text"]
            current["paragraphs"].append({
                "id": "P%d" % (len(current["paragraphs"]) + 1), "text": text,
                "joins": list(joins),
                "anchor": {"page": para[0]["page"],
                           "line_start": para[0]["idx"],
                           "line_end": para[-1]["idx"],
                           "block": para[0]["block"]}})
            para, joins = [], []

    prev_block = None
    for l in ordered:
        if l["verdict"] == "heading":
            flush()
            m = NUMBERED_HEADING.match(l["text"].lstrip("#").strip())
            level = m.group(1).count(".") + 1 if m else 1
            current = {"id": "S%d" % len(sections), "level": level,
                       "number": m.group(1) if m else None,
                       "title": l["text"], "anchor": l["anchor"], "paragraphs": []}
            sections.append(current)
            prev_block = l["block"]
        elif l["verdict"] == "body":
            if prev_block is not None and l["block"] != prev_block and para:
                flush()
            para.append(l)
            prev_block = l["block"]
        else:
            flush()
            prev_block = l["block"]
    flush()
    return [s for s in sections if s["paragraphs"] or s["level"] > 0]


def parse_references(ordered):
    refs, current = [], None
    for l in ordered:
        if l["verdict"] != "reference":
            continue
        m = REF_ENTRY.match(l["text"])
        if m:
            if current:
                refs.append(current)
            num = m.group(1) or m.group(2)
            current = {"id": "R%s" % num, "number": int(num), "raw": m.group(3).strip(),
                       "anchor": l["anchor"], "lines": [l["id"]]}
        elif current:
            current["raw"] += " " + l["text"]
            current["lines"].append(l["id"])
            current["anchor"] = {"page": current["anchor"]["page"],
                                 "line_start": current["anchor"]["line_start"],
                                 "line_end": l["idx"]}
    if current:
        refs.append(current)
    body_citations = {}
    for l in ordered:
        if l["verdict"] == "body":
            prev_end = 0
            for m in CITATION.finditer(l["text"]):
                # year provenance window: the clause segment since the
                # previous citation (so a neighbouring citation's year
                # cannot leak in), plus a year stated right after [n].
                segment = l["text"][prev_end:m.start()]
                clause = re.split(r"[。；;]", segment)[-1]
                ym = YEAR.search(clause)
                if ym is None:
                    ym = re.match(r"\s*[（(]((?:19|20)\d{2})[）)]",
                                  l["text"][m.end():m.end() + 12])
                body_citations.setdefault(int(m.group(1)), []).append(
                    {"anchor": l["anchor"], "year_near_citation": ym.group(0) if ym else None})
                prev_end = m.end()
    for r in refs:
        raw = r["raw"]
        ym = YEAR.search(raw)
        dm = DOI.search(raw)
        r["year"] = int(ym.group(0)) if ym else None
        r["doi"] = dm.group(0) if dm else None
        r["year_provenance"] = ("verbatim in raw entry" if ym else
                                "no year token in raw entry; year left null")
        authors_part = raw[:ym.start()].strip(" ,，") if ym else None
        r["authors"] = authors_part or None
        title_part = None
        if ym:
            rest = raw[ym.end():].strip(" .。")
            title_part = rest.split(".")[0].strip() or None
        r["title"] = title_part
        if r["year"] and r["title"] and r["authors"]:
            r["parse_status"] = "full"
        elif r["year"] or r["doi"]:
            r["parse_status"] = "partial"
        else:
            r["parse_status"] = "raw_only"
        cites = body_citations.get(r["number"], [])
        r["in_text_citations"] = cites
        mismatches = [c for c in cites if c["year_near_citation"] and r["year"]
                      and int(c["year_near_citation"]) != r["year"]]
        r["year_mismatch"] = mismatches
        r["conclusion"] = ("year_mismatch_flagged" if mismatches else
                           "consistent" if cites else "no_in_text_citation_found")
    return refs


def damage_report(ordered, meta, all_lines):
    damage = []
    present = set(meta["pages"])
    if present:
        for p in range(min(present), max(present) + 1):
            if p not in present:
                damage.append({"page": p, "kind": "missing_page",
                               "detail": "page %d absent from page sequence" % p,
                               "anchor": None})
    for l in ordered:
        if l["verdict"] == "damaged":
            damage.append({"page": l["page"], "kind": "damaged_line",
                           "detail": l["verdict_reason"],
                           "verbatim": l["text"],
                           "repair": l["encoding"]["repair"],
                           "anchor": l["anchor"]})
    nonempty_pages = {l["page"] for l in ordered if l["text"]}
    for p in meta["pages"]:
        if p not in nonempty_pages:
            damage.append({"page": p, "kind": "empty_page",
                           "detail": "no extractable text; OCR required, none fabricated",
                           "anchor": None})
    return damage


def roundtrip_proof(all_lines, ordered):
    source = [l for l in all_lines if l["text"] != ""]
    accounted = {}
    for l in ordered:
        accounted[l["id"]] = l["verdict"]
    missing = [l["id"] for l in source if l["id"] not in accounted]
    stripped = [l["id"] for l in ordered if (l["verdict"] or "").startswith("stripped")]
    damaged = [l["id"] for l in ordered if l["verdict"] == "damaged"]
    extra = [lid for lid in accounted if lid not in {l["id"] for l in source}]
    return {"source_lines": len(source), "accounted_lines": len(accounted),
            "missing_line_ids": missing, "extra_line_ids": extra,
            "stripped_line_ids": stripped, "damaged_line_ids": damaged,
            "proof_holds": not missing and not extra}
