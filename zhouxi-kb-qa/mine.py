#!/usr/bin/env python3
"""mine.py — text extraction for zhouxi-kb-qa.

Own implementation. PDF: stream decode chain (zlib -> ASCII85 -> ASCIIHex
-> raw), block-scoped ToUnicode CMap parsing (bfchar + bfrange incl.
array form), operator-stack content parsing so every literal inside a
TJ array is emitted in order with kerning-aware joins, odd-length hex
strings padded per PDF spec. DOCX/XLSX/PPTX/ODT via zip+xml.
Returns segments: list of (locator_dict, text).
"""
import base64
import csv
import html as _html
import io
import json
import re
import zlib
import zipfile
import xml.etree.ElementTree as ET

# ---------------------------------------------------------------- PDF

def _pad_hex(s):
    s = re.sub(r"\s+", "", s)
    if len(s) % 2:
        s += "0"
    return s


def _decode_stream(raw, filters=b""):
    """Decode per declared /Filter; without a filter declaration only
    unambiguous decodings are attempted (zlib success, <~ ASCII85
    framing, hex-only bodies) so plain content streams pass through
    untouched instead of being mangled by a speculative ASCII85 pass."""
    f = filters or b""
    stripped = raw.strip()
    if b"ASCII85Decode" in f or stripped.startswith(b"<~"):
        body = stripped[2:] if stripped.startswith(b"<~") else stripped
        if body.endswith(b"~>"):
            body = body[:-2]
        try:
            dec = base64.a85decode(body, adobe=False)
        except Exception:
            try:
                dec = base64.a85decode(b"<~" + body + b"~>", adobe=True)
            except Exception:
                dec = None
        if dec is not None:
            if b"FlateDecode" in f:
                try:
                    return zlib.decompress(dec)
                except Exception:
                    return dec
            try:
                return zlib.decompress(dec)
            except Exception:
                return dec
    if b"ASCIIHexDecode" in f:
        hexbody = re.sub(rb"[^0-9A-Fa-f>]", b"", raw).rstrip(b">")
        if hexbody:
            try:
                dec = bytes.fromhex(_pad_hex(hexbody.decode("ascii", "ignore")))
                if b"FlateDecode" in f:
                    try:
                        return zlib.decompress(dec)
                    except Exception:
                        return dec
                return dec
            except Exception:
                pass
    if b"FlateDecode" in f:
        try:
            return zlib.decompress(stripped)
        except Exception:
            return raw
    # no declared filter: zlib success is unambiguous; hex-only bodies
    # (with a terminating >) decode as ASCIIHex; otherwise raw.
    try:
        return zlib.decompress(stripped)
    except Exception:
        pass
    if re.fullmatch(rb"[0-9A-Fa-f\s]+>", stripped or b""):
        try:
            return bytes.fromhex(_pad_hex(stripped.rstrip(b">").decode("ascii", "ignore")))
        except Exception:
            pass
    return raw if raw else None


def _pdf_streams(data):
    out = []
    for m in re.finditer(rb"stream\r?\n(.*?)endstream", data, re.S):
        # filter declarations live in the object dict before the stream;
        # nested dicts (<< /Resources <<...>> >>) must not hide /Filter
        head = data[max(0, m.start() - 4096):m.start()]
        obj_at = head.rfind(b" obj")
        dict_bytes = head[obj_at:] if obj_at >= 0 else head[head.rfind(b"<<"):] if b"<<" in head else b""
        dec = _decode_stream(m.group(1).rstrip(b"\r\n"), dict_bytes)
        if dec:
            out.append(dec)
    return out


def _cmap_dst(hexs):
    hexs = _pad_hex(hexs)
    try:
        b = bytes.fromhex(hexs)
    except Exception:
        return ""
    if len(b) >= 2 and len(b) % 2 == 0:
        try:
            return b.decode("utf-16-be")
        except Exception:
            pass
    return b.decode("latin-1", "ignore")


def parse_cmaps(data):
    """Block-scoped CMap parse: bfchar and bfrange (incl. array form)."""
    cmap = {}
    for stream in _pdf_streams(data):
        text = stream.decode("latin-1", "ignore")
        if "beginbfchar" not in text and "beginbfrange" not in text:
            continue
        for block in re.finditer(r"beginbfchar(.*?)endbfchar", text, re.S):
            for src, dst in re.findall(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", block.group(1)):
                cmap[int(_pad_hex(src), 16)] = _cmap_dst(dst)
        for block in re.finditer(r"beginbfrange(.*?)endbfrange", text, re.S):
            body = block.group(1)
            for lo, hi, arr in re.findall(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*\[([^\]]*)\]", body):
                dsts = re.findall(r"<([0-9A-Fa-f]+)>", arr)
                lo_i = int(_pad_hex(lo), 16)
                for i, d in enumerate(dsts):
                    cmap[lo_i + i] = _cmap_dst(d)
            body_noarr = re.sub(r"<[0-9A-Fa-f]+>\s*<[0-9A-Fa-f]+>\s*\[[^\]]*\]", "", body)
            for lo, hi, dst in re.findall(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", body_noarr):
                lo_i, hi_i, dst_i = int(_pad_hex(lo), 16), int(_pad_hex(hi), 16), int(_pad_hex(dst), 16)
                width = max(2, len(_pad_hex(dst)))
                for code in range(lo_i, hi_i + 1):
                    cmap[code] = _cmap_dst(("%0" + str(width) + "X") % (dst_i + code - lo_i))
    return cmap


def _decode_pdf_bytes(raw, cmap):
    if cmap:
        out = []
        i = 0
        while i < len(raw):
            if i + 1 < len(raw):
                code = (raw[i] << 8) | raw[i + 1]
                if code in cmap:
                    out.append(cmap[code])
                    i += 2
                    continue
            if raw[i] in cmap:
                out.append(cmap[raw[i]])
            else:
                out.append(chr(raw[i]) if 32 <= raw[i] < 127 or raw[i] in (9, 10, 13) else "")
            i += 1
        return "".join(out)
    return raw.decode("latin-1", "ignore")


def _read_literal(content, i):
    """content[i] == '(' ; return (bytes, next_index)."""
    out = bytearray()
    depth = 1
    i += 1
    while i < len(content) and depth:
        c = content[i]
        if c == 0x5C:  # backslash
            nxt = content[i + 1:i + 2]
            mapping = {b"n": 10, b"r": 13, b"t": 9, b"(": 40, b")": 41, b"\\": 92}
            if nxt in mapping:
                out.append(mapping[nxt])
                i += 2
            elif nxt.isdigit():
                j = i + 1
                oct_digits = b""
                while j < len(content) and len(oct_digits) < 3 and content[j:j+1].isdigit():
                    oct_digits += content[j:j+1]
                    j += 1
                out.append(int(oct_digits, 8) & 0xFF)
                i = j
            else:
                i += 2
            continue
        if c == 0x28:
            depth += 1
            out.append(c)
        elif c == 0x29:
            depth -= 1
            if depth:
                out.append(c)
        else:
            out.append(c)
        i += 1
    return bytes(out), i


def _read_hex(content, i):
    """content[i] == '<' (single); return (bytes, next_index)."""
    j = content.find(b">", i)
    if j < 0:
        return b"", len(content)
    hexs = _pad_hex(content[i + 1:j].decode("latin-1", "ignore"))
    try:
        return bytes.fromhex(hexs), j + 1
    except Exception:
        return b"", j + 1


def extract_content_text(content, cmap):
    """Operator-stack parse: collect operands, emit on Tj/TJ/'/\"."""
    pieces = []
    stack = []  # operands: ('str', bytes) | ('num', float) | ('arr', list)
    i = 0
    n = len(content)
    while i < n:
        c = content[i:i+1]
        if c == b"(":
            raw, i = _read_literal(content, i)
            stack.append(("str", raw))
            continue
        if c == b"<" and content[i:i+2] != b"<<":
            raw, i = _read_hex(content, i)
            stack.append(("str", raw))
            continue
        if c == b"[":
            # parse array of literals/hex/numbers until ]
            arr = []
            i += 1
            while i < n and content[i:i+1] != b"]":
                cc = content[i:i+1]
                if cc == b"(":
                    raw, i = _read_literal(content, i)
                    arr.append(("str", raw))
                elif cc == b"<" and content[i:i+2] != b"<<":
                    raw, i = _read_hex(content, i)
                    arr.append(("str", raw))
                elif cc.isdigit() or cc in b"+-.":
                    m = re.match(rb"[+-]?\d*\.?\d+", content[i:])
                    if m:
                        arr.append(("num", float(m.group(0))))
                        i += len(m.group(0))
                    else:
                        i += 1
                else:
                    i += 1
            i += 1  # skip ]
            stack.append(("arr", arr))
            continue
        if c.isalpha() or c in b"'\"*":
            m = re.match(rb"[A-Za-z'\"*]{1,4}", content[i:])
            op = m.group(0).decode("latin-1") if m else ""
            i += len(m.group(0)) if m else 1
            if op in ("Tj", "'", '"'):
                for kind, val in stack:
                    if kind == "str":
                        pieces.append(_decode_pdf_bytes(val, cmap))
                if op in ("'", '"'):
                    pieces.append("\n")
            elif op == "TJ":
                for kind, val in stack:
                    if kind == "arr":
                        buf = ""
                        for akind, aval in val:
                            if akind == "str":
                                buf += _decode_pdf_bytes(aval, cmap)
                            elif akind == "num" and aval <= -120:
                                buf += " "
                        pieces.append(buf)
            elif op in ("Td", "TD", "T*"):
                pieces.append("\n")
            stack = []
            continue
        if c.isdigit() or c in b"+-.":
            m = re.match(rb"[+-]?\d*\.?\d+", content[i:])
            if m:
                stack.append(("num", float(m.group(0))))
                i += len(m.group(0))
                continue
        i += 1
    return "".join(pieces)


def _page_order(data):
    # order content streams by /Type /Page appearance when possible
    pages = []
    for m in re.finditer(rb"(\d+)\s+\d+\s+obj(.*?)endobj", data, re.S):
        body = m.group(2)
        if b"/Type" in body and b"/Page" in body and b"/Pages" not in body:
            cm = re.search(rb"/Contents\s*(?:\[([^\]]*)\]|(\d+)\s+\d+\s+R)", body)
            if cm:
                if cm.group(2):
                    pages.append(int(cm.group(2)))
                else:
                    pages.extend(int(x) for x in re.findall(rb"(\d+)\s+\d+\s+R", cm.group(1)))
    objs = {}
    for m in re.finditer(rb"(\d+)\s+\d+\s+obj(.*?)endobj", data, re.S):
        objs[int(m.group(1))] = m.group(2)
    ordered = []
    for pid in pages:
        body = objs.get(pid, b"")
        sm = re.search(rb"stream\r?\n(.*?)endstream", body, re.S)
        if sm:
            dec = _decode_stream(sm.group(1).rstrip(b"\r\n"), body)
            if dec:
                ordered.append(dec)
    return ordered


def extract_pdf_segments(data):
    cmap = parse_cmaps(data)
    ordered = _page_order(data)
    streams = ordered if ordered else _pdf_streams(data)
    segments = []
    page = 0
    for stream in streams:
        if b"beginbfchar" in stream or b"beginbfrange" in stream:
            continue
        text = extract_content_text(stream, cmap)
        text = re.sub(r"[ \t]+", " ", text).strip()
        if text:
            page += 1
            segments.append(({"page": page}, text))
    return segments


# ---------------------------------------------------------------- Office

def _local(tag):
    return tag.rsplit("}", 1)[-1]


def _elem_text(elem):
    return "".join(t or "" for t in elem.itertext())


def extract_docx_segments(data):
    segments = []
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = z.namelist()
        targets = [n for n in names if n == "word/document.xml" or
                   n.startswith("word/footnotes") or n.startswith("word/header") or n.startswith("word/footer")]
        for name in targets:
            root = ET.fromstring(z.read(name))
            para = 0
            table_no = 0
            # paragraphs inside tables are emitted once as table rows,
            # never again as standalone paragraphs (duplicate evidence)
            table_para_ids = {id(p) for tbl in root.iter() if _local(tbl.tag) == "tbl"
                              for p in tbl.iter() if _local(p.tag) == "p"}
            for elem in root.iter():
                if _local(elem.tag) == "tbl":
                    table_no += 1
                    row_no = 0
                    for tr in elem.iter():
                        if _local(tr.tag) == "tr":
                            row_no += 1
                            cells = [_elem_text(tc).strip() for tc in tr.iter() if _local(tc.tag) == "tc"]
                            if any(cells):
                                segments.append(({"table": table_no, "row": row_no, "part": name},
                                                 " | ".join(cells)))
                if _local(elem.tag) == "p" and id(elem) not in table_para_ids:
                    para += 1
                    t = _elem_text(elem).strip()
                    if t:
                        segments.append(({"paragraph": para, "part": name}, t))
    return segments


def _excel_date(raw):
    """Excel serial -> ISO date string, or None when out of range."""
    try:
        serial = float(raw)
    except Exception:
        return None
    if not (20000 <= serial <= 80000):
        return None
    import datetime as _dt
    base = _dt.datetime(1899, 12, 30) + _dt.timedelta(days=serial)
    return base.strftime("%Y-%m-%d")


def extract_xlsx_segments(data):
    segments = []
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            root = ET.fromstring(z.read("xl/sharedStrings.xml"))
            for si in root:
                shared.append(_elem_text(si))
        # sheet file -> display name via workbook rels (sheet order in
        # workbook.xml need not match sheetN.xml numbering)
        sheet_names = {}
        rels = {}
        if "xl/_rels/workbook.xml.rels" in z.namelist():
            rroot = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
            for rel in rroot.iter():
                if _local(rel.tag) == "Relationship":
                    rels[rel.get("Id")] = rel.get("Target", "").split("/")[-1]
        if "xl/workbook.xml" in z.namelist():
            root = ET.fromstring(z.read("xl/workbook.xml"))
            for i, sh in enumerate([e for e in root.iter() if _local(e.tag) == "sheet"], 1):
                rid = sh.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")
                target = rels.get(rid)
                if target:
                    sheet_names[target] = sh.get("name", "Sheet%d" % i)
                else:
                    sheet_names["sheet%d.xml" % i] = sh.get("name", "Sheet%d" % i)
        for name in sorted(n for n in z.namelist() if re.match(r"xl/worksheets/sheet\d+\.xml", n)):
            sheet = sheet_names.get(name.split("/")[-1], "Sheet%s" % re.search(r"sheet(\d+)\.xml", name).group(1))
            root = ET.fromstring(z.read(name))
            rows = []
            for row in [e for e in root.iter() if _local(e.tag) == "row"]:
                cells = []
                for c in [e for e in row if _local(e.tag) == "c"]:
                    v = c.find(".//{*}v")
                    is_elem = c.find(".//{*}is")
                    if is_elem is not None:
                        cells.append(_elem_text(is_elem).strip())
                    elif v is not None:
                        raw = (v.text or "").strip()
                        if c.get("t") == "s":
                            try:
                                raw = shared[int(raw)]
                            except Exception:
                                pass
                        elif c.get("t") == "b":
                            raw = "TRUE" if raw == "1" else "FALSE"
                        cells.append(raw)
                    else:
                        cells.append("")
                if any(cells):
                    rows.append(cells)
            if not rows:
                continue
            header = rows[0]
            segments.append(({"sheet": sheet, "row": 1}, " | ".join(header)))
            for r_no, row in enumerate(rows[1:], 2):
                labelled = []
                for h, val in zip(header, row):
                    if val != "":
                        # date columns: serial numbers become ISO dates
                        if re.search(r"date|日期|时间|time", h or "", re.I):
                            iso = _excel_date(val)
                            if iso:
                                val = iso
                        labelled.append("%s=%s" % (h, val) if h else val)
                if labelled:
                    segments.append(({"sheet": sheet, "row": r_no}, "; ".join(labelled)))
    return segments


def extract_pptx_segments(data):
    segments = []
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        slide_names = sorted((n for n in z.namelist() if re.match(r"ppt/slides/slide\d+\.xml", n)),
                             key=lambda n: int(re.search(r"slide(\d+)\.xml", n).group(1)))
        for name in slide_names:
            idx = int(re.search(r"slide(\d+)\.xml", name).group(1))
            root = ET.fromstring(z.read(name))
            texts = [t.text for t in root.iter() if _local(t.tag) == "t" and t.text]
            if texts:
                segments.append(({"slide": idx}, " ".join(texts)))
    return segments


def extract_odt_segments(data):
    segments = []
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        root = ET.fromstring(z.read("content.xml"))
        para = 0
        for elem in root.iter():
            if _local(elem.tag) in ("p", "h"):
                para += 1
                t = _elem_text(elem).strip()
                if t:
                    segments.append(({"paragraph": para}, t))
    return segments


# ---------------------------------------------------------------- text-ish

def strip_html(text):
    text = re.sub(r"(?is)<(script|style).*?</\1>", " ", text)
    text = re.sub(r"(?i)<br\s*/?>", "\n", text)
    text = re.sub(r"(?i)</(p|div|tr|li|h\d)>", "\n", text)
    text = re.sub(r"<[^>]+>", " ", text)
    return _html.unescape(text)


def _decode_text(data):
    """UTF-8 first, then GB18030 (GBK Chinese corpora), UTF-16 by BOM
    or NUL density, latin-1 last. Never silent mojibake."""
    if data.startswith(b"\xff\xfe") or data.startswith(b"\xfe\xff"):
        try:
            return data.decode("utf-16")
        except Exception:
            pass
    if data.startswith(b"\xef\xbb\xbf"):
        return data.decode("utf-8-sig", "replace")
    try:
        return data.decode("utf-8")
    except Exception:
        pass
    if data[:2000].count(b"\x00") > 20:
        try:
            return data.decode("utf-16")
        except Exception:
            pass
    try:
        return data.decode("gb18030")
    except Exception:
        pass
    return data.decode("utf-8", "replace")


def _json_records(obj, path=""):
    out = []
    if isinstance(obj, dict):
        scalar = {k: v for k, v in obj.items() if not isinstance(v, (dict, list))}
        if scalar:
            out.append((path or "$", "; ".join("%s=%s" % (k, v) for k, v in scalar.items())))
        for k, v in obj.items():
            out.extend(_json_records(v, "%s.%s" % (path, k) if path else k))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            if isinstance(v, (dict, list)):
                out.extend(_json_records(v, "%s[%d]" % (path, i)))
            elif v is not None and str(v).strip():
                out.append(("%s[%d]" % (path, i), str(v)))
    elif obj is not None and str(obj).strip():
        out.append((path or "$", str(obj)))
    return out


def _md_table_segments(text):
    """Markdown pipe tables -> header-labelled row segments (the
    XLSX/CSV treatment): each data row becomes one segment
    'header=value header=value' with a table/row locator, so a row
    value binds its row label and column header. Non-table text
    passes through as plain segments. Returns None when the text
    holds no pipe table."""
    lines = (text or "").splitlines()
    segs = []
    buf = []
    table_no = 0
    i = 0
    found = False

    def _cells(line):
        s = line.strip()
        if s.startswith("|"):
            s = s[1:]
        if s.endswith("|"):
            s = s[:-1]
        return [c.strip() for c in s.split("|")]

    def _is_separator(line):
        s = line.strip()
        return bool(s) and "-" in s and all(ch in "|-: " for ch in s) and s.count("-") >= 3

    while i < len(lines):
        if "|" in lines[i] and i + 1 < len(lines) and _is_separator(lines[i + 1]):
            if buf:
                segs.append(({}, "\n".join(buf)))
                buf = []
            found = True
            table_no += 1
            header = _cells(lines[i])
            segs.append(({"table": table_no, "row": 1}, " | ".join(header)))
            i += 2
            row_no = 1
            while i < len(lines) and "|" in lines[i] and lines[i].strip():
                row_no += 1
                cells = _cells(lines[i])
                labelled = ["%s=%s" % (h, v) for h, v in zip(header, cells) if v != ""]
                if labelled:
                    segs.append(({"table": table_no, "row": row_no}, " ".join(labelled)))
                i += 1
            continue
        buf.append(lines[i])
        i += 1
    if buf:
        segs.append(({}, "\n".join(buf)))
    return segs if found else None


def extract_segments(path, data):
    """Return (segments, status). status: indexed|no_text_layer|empty|unsupported|error:..."""
    ext = path.rsplit(".", 1)[-1].lower() if "." in path else ""
    try:
        if ext == "pdf":
            segs = extract_pdf_segments(data)
            return (segs, "indexed") if segs else ([], "no_text_layer")
        if ext == "docx":
            segs = extract_docx_segments(data)
            return (segs, "indexed") if segs else ([], "empty")
        if ext == "xlsx":
            segs = extract_xlsx_segments(data)
            return (segs, "indexed") if segs else ([], "empty")
        if ext == "pptx":
            segs = extract_pptx_segments(data)
            return (segs, "indexed") if segs else ([], "empty")
        if ext == "odt":
            segs = extract_odt_segments(data)
            return (segs, "indexed") if segs else ([], "empty")
        text = _decode_text(data)
        if ext in ("html", "htm"):
            text = strip_html(text)
        if ext == "csv":
            try:
                dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
            except Exception:
                dialect = csv.excel
            rows = list(csv.reader(io.StringIO(text), dialect))
            if not rows:
                return [], "empty"
            header = rows[0]
            segs = [({"row": 1}, " | ".join(header))]
            for i, row in enumerate(rows[1:], 2):
                labelled = ["%s=%s" % (h, v) for h, v in zip(header, row) if v.strip() != ""]
                if labelled:
                    segs.append(({"row": i}, "; ".join(labelled)))
            return segs, "indexed"
        if ext == "json":
            try:
                obj = json.loads(text)
                segs = [({"json_path": p}, t) for p, t in _json_records(obj)]
                return (segs, "indexed") if segs else ([({"json_path": "$"}, text[:4000])], "indexed")
            except Exception:
                return [({}, text)], "indexed"
        if ext in ("txt", "md", "markdown", "xml", "log", ""):
            if ext == "xml":
                text = strip_html(text)
            if not text.strip():
                return [], "empty"
            if ext in ("txt", "md", "markdown", ""):
                table_segs = _md_table_segments(text)
                if table_segs:
                    return table_segs, "indexed"
            return [({}, text)], "indexed"
        # unknown binary-ish: try text decode ratio
        printable = sum(1 for ch in text[:2000] if ch.isprintable() or ch in "\n\t\r")
        if text.strip() and printable / max(1, len(text[:2000])) > 0.9:
            return [({}, text)], "indexed"
        return [], "unsupported"
    except Exception as exc:  # extraction failure is a recorded gap, never a crash
        return [], "error:%s" % type(exc).__name__
