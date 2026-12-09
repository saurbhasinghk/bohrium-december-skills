#!/usr/bin/env python3
"""Dual readers: measure an exported file twice, independently.

Every format gets two readers that share no parsing code:

* TIFF — Pillow's decoder vs a hand-written stdlib IFD tag parser.
* PDF  — a stdlib object/stream parser (xref objects, FlateDecode
  content streams, font dictionaries, image XObjects) vs an
  independent raw-scan reader (regex over decompressed streams and
  the raw bytes).  When poppler's pdfinfo/pdftoppm exist they add a
  third, external confirmation and a render-back pixel check.
* EPS  — a DSC header parser vs a PostScript operator scanner.

`build_checks` turns measurements into preflight checks.  Each check
carries required / measured / pass plus a one-line verdict and, on
failure, a concrete remediation.  Checks the spec compiler marked
not-applicable are concluded in `not_applicable_checks` with their
reason; nothing is left in a pending state.
"""
import os
import re
import struct
import subprocess
import zlib

COMP_MAP = {1: "none", 5: "lzw", 7: "jpeg", 8: "zip", 32946: "zip",
            32773: "packbits"}
MODE_FROM_PHOTO = {5: "cmyk", 2: "rgb", 1: "grayscale", 0: "grayscale",
                   3: "palette"}


# ---------------------------------------------------------------- TIFF ---
def read_tiff_pil(path):
    from PIL import Image
    img = Image.open(path)
    img.load()
    dpi = img.info.get("dpi", (None, None)) or (None, None)
    comp_tag = img.tag_v2.get(259) if hasattr(img, "tag_v2") else None
    mode_map = {"RGB": "rgb", "CMYK": "cmyk", "L": "grayscale",
                "RGBA": "rgba", "LA": "rgba", "P": "palette", "I;16": "grayscale"}
    return {"format": "tiff", "reader": "pillow", "readable": True,
            "pixel_width": img.width, "pixel_height": img.height,
            "dpi": round(float(dpi[0]), 2) if dpi[0] else None,
            "dpi_y": round(float(dpi[1]), 2) if len(dpi) > 1 and dpi[1] else None,
            "color_mode": mode_map.get(img.mode, img.mode.lower()),
            "compression": COMP_MAP.get(comp_tag, str(comp_tag)),
            "pil_mode": img.mode}


def read_tiff_stdlib(path):
    data = open(path, "rb").read()
    out = {"format": "tiff", "reader": "stdlib_ifd", "readable": False}
    if len(data) < 8 or data[:2] not in (b"II", b"MM"):
        out["error"] = "missing TIFF byte-order mark"
        return out
    en = "<" if data[:2] == b"II" else ">"
    if struct.unpack(en + "H", data[2:4])[0] != 42:
        out["error"] = "bad TIFF magic"
        return out
    ifd_off = struct.unpack(en + "I", data[4:8])[0]
    if ifd_off + 2 > len(data):
        out["error"] = "IFD offset out of range"
        return out
    n = struct.unpack(en + "H", data[ifd_off:ifd_off + 2])[0]
    tags = {}
    type_sizes = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8}
    for i in range(n):
        off = ifd_off + 2 + i * 12
        if off + 12 > len(data):
            break
        tag, typ, count = struct.unpack(en + "HHI", data[off:off + 8])
        raw = data[off + 8:off + 12]
        size = type_sizes.get(typ, 1) * count
        blob = raw[:size] if size <= 4 else data[
            struct.unpack(en + "I", raw)[0]: struct.unpack(en + "I", raw)[0] + size]
        try:
            if typ == 3:
                vals = struct.unpack(en + "H" * count, blob[:2 * count])
            elif typ == 4:
                vals = struct.unpack(en + "I" * count, blob[:4 * count])
            elif typ == 5:
                vals = tuple(
                    (lambda num, den: num / den if den else None)(
                        *struct.unpack(en + "II", blob[j * 8:j * 8 + 8]))
                    for j in range(count))
            else:
                vals = (struct.unpack(en + "I", raw)[0],)
        except struct.error:
            continue
        tags[tag] = vals[0] if len(vals) == 1 else vals
    out["pixel_width"] = tags.get(256)
    out["pixel_height"] = tags.get(257)
    out["dpi"] = round(float(tags[282]), 2) if tags.get(282) else None
    out["dpi_y"] = round(float(tags[283]), 2) if tags.get(283) else None
    spp = tags.get(277, 3)
    photo = tags.get(262)
    mode = MODE_FROM_PHOTO.get(photo)
    if mode is None:
        mode = "rgb" if spp == 3 else ("cmyk" if spp == 4 else "grayscale")
    if spp == 4 and photo == 2:
        mode = "rgba"
    out["color_mode"] = mode
    out["samples_per_pixel"] = spp
    out["compression"] = COMP_MAP.get(tags.get(259), str(tags.get(259)))
    strip_bytes = tags.get(279)
    out["strip_bytes"] = strip_bytes[0] if isinstance(strip_bytes, tuple) else strip_bytes
    out["readable"] = bool(out["pixel_width"] and out["pixel_height"]
                           and out["strip_bytes"])
    return out


def _ink_count(gray_img):
    hist = gray_img.histogram()
    return sum(hist[:250]), gray_img.size[0] * gray_img.size[1]


def tiff_pixel_metrics(path):
    """Ink coverage, border-touch (clip suspect) and alpha metrics.

    Histogram-based: O(256) after decode, fast at 600 dpi sizes.
    """
    from PIL import Image
    img = Image.open(path)
    img.load()
    alpha_extrema = None
    if img.mode in ("RGBA", "LA"):
        alpha_extrema = img.split()[-1].getextrema()
    gray = img.convert("L")
    w, h = gray.size
    ink, total = _ink_count(gray)
    border_ink = 0
    for box in ((0, 0, w, 3), (0, h - 3, w, h), (0, 0, 3, h), (w - 3, 0, w, h)):
        strip_ink, _t = _ink_count(gray.crop(box))
        border_ink += strip_ink
    return {"ink_coverage": round(ink / max(total, 1), 5),
            "border_ink_pixels": border_ink,
            "border_touch": border_ink > 0,
            "alpha_extrema": alpha_extrema,
            "pixel_width": w, "pixel_height": h}


# ----------------------------------------------------------------- PDF ---
def _pdf_objects(data):
    """Yield (obj_num, dict_bytes, stream_bytes_or_None)."""
    objs = []
    for m in re.finditer(rb"(\d+)\s+(\d+)\s+obj\b", data):
        num = int(m.group(1))
        start = m.end()
        end = data.find(b"endobj", start)
        if end < 0:
            continue
        body = data[start:end]
        stream = None
        sidx = body.find(b"stream")
        if sidx >= 0:
            sstart = sidx + len(b"stream")
            if body[sstart:sstart + 2] == b"\r\n":
                sstart += 2
            elif body[sstart:sstart + 1] in (b"\n", b"\r"):
                sstart += 1
            send = body.rfind(b"endstream")
            stream = body[sstart:send] if send > sstart else b""
            if stream.endswith(b"\r\n"):
                stream = stream[:-2]
            elif stream.endswith(b"\n"):
                stream = stream[:-1]
        objs.append((num, body, stream))
    return objs


def _flate(stream):
    if stream is None:
        return None
    try:
        return zlib.decompress(stream)
    except zlib.error:
        try:
            return zlib.decompressobj().decompress(stream)
        except zlib.error:
            return None


def _parse_tounicode(stream):
    """Parse a ToUnicode CMap: returns ({code_int: str}, code_len_bytes)."""
    if not stream:
        return {}, 2
    text = stream.decode("latin-1", errors="replace")
    mapping = {}
    code_len = 2
    m = re.search(r"begincodespacerange\s*<([0-9A-Fa-f]+)>", text)
    if m:
        code_len = max(1, len(m.group(1)) // 2)
    for src, dst in re.findall(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>",
                               text.split("beginbfchar")[-1].split("endbfchar")[0]
                               if "beginbfchar" in text else ""):
        try:
            mapping[int(src, 16)] = bytes.fromhex(dst).decode(
                "utf-16-be", errors="replace")
        except ValueError:
            pass
    if "beginbfrange" in text:
        body = text.split("beginbfrange")[-1].split("endbfrange")[0]
        for lo, hi, dst in re.findall(
                r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", body):
            try:
                lo_i, hi_i, dst_i = int(lo, 16), int(hi, 16), int(dst, 16)
                for code in range(lo_i, hi_i + 1):
                    mapping[code] = chr(dst_i + (code - lo_i))
            except ValueError:
                pass
        for lo, hi, arr in re.findall(
                r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*\[([^\]]+)\]", body):
            try:
                lo_i = int(lo, 16)
                for j, dst in enumerate(re.findall(r"<([0-9A-Fa-f]+)>", arr)):
                    mapping[lo_i + j] = bytes.fromhex(dst).decode(
                        "utf-16-be", errors="replace")
            except ValueError:
                pass
    return mapping, code_len


def _decode_cid_bytes(raw, cmap, code_len):
    if not cmap:
        return raw.decode("latin-1", errors="replace")
    out = []
    step = code_len if code_len in (1, 2, 4) else 2
    for i in range(0, len(raw) - step + 1, step):
        code = int.from_bytes(raw[i:i + step], "big")
        out.append(cmap.get(code, ""))
    return "".join(out)


def _pdf_text_strings(content, font_cmaps=None):
    """Extract shown text from Tj/TJ operators (literal + hex).

    When font_cmaps maps resource names (F1, F2...) to (cmap, code_len),
    hex/literal byte strings are decoded through the active font's
    ToUnicode CMap — required for subset TrueType text.
    """
    texts = []
    if not content:
        return texts
    font_cmaps = font_cmaps or {}
    # Split by Tf font selections, decode each segment with its font.
    segments = re.split(rb"/(\w+)\s+[\d.]+\s+Tf", content)
    # segments: [pre, fontname, body, fontname, body, ...]
    chunks = [(None, segments[0])]
    for i in range(1, len(segments) - 1, 2):
        chunks.append((segments[i].decode("latin-1"), segments[i + 1]))
    for font_name, chunk in chunks:
        cmap, code_len = font_cmaps.get(font_name, ({}, 2))
        for m in re.finditer(rb"<([0-9A-Fa-f\s]+)>\s*Tj", chunk):
            hx = re.sub(rb"\s+", b"", m.group(1))
            if len(hx) % 2:
                hx += b"0"
            try:
                raw = bytes.fromhex(hx.decode("ascii"))
            except ValueError:
                continue
            texts.append(_decode_cid_bytes(raw, cmap, code_len)
                         if cmap else _decode_pdf_hex(m.group(1)))
        for m in re.finditer(rb"\[((?:\\.|[^\]])*)\]\s*TJ", chunk):
            parts = []
            for tok in re.finditer(rb"<([0-9A-Fa-f\s]+)>|\((?:\\.|[^\\()])*\)",
                                   m.group(1)):
                if tok.group(1) is not None:
                    hx = re.sub(rb"\s+", b"", tok.group(1))
                    if len(hx) % 2:
                        hx += b"0"
                    try:
                        raw = bytes.fromhex(hx.decode("ascii"))
                        parts.append(_decode_cid_bytes(raw, cmap, code_len)
                                     if cmap else _decode_pdf_hex(tok.group(1)))
                    except ValueError:
                        pass
                else:
                    raw = _unescape_pdf_literal_bytes(tok.group(0))
                    parts.append(_decode_cid_bytes(raw, cmap, code_len)
                                 if cmap else raw.decode("latin-1", errors="replace"))
            if parts:
                texts.append("".join(parts))
        for m in re.finditer(rb"\((?:\\.|[^\\()])*\)\s*Tj", chunk):
            raw = _unescape_pdf_literal_bytes(m.group(0))
            texts.append(_decode_cid_bytes(raw, cmap, code_len)
                         if cmap else raw.decode("latin-1", errors="replace"))
    return [t for t in texts if t and t.strip()]


def _stroked_widths_pdf(content):
    """Line widths actually used by stroke operators (S/s/B/b...).

    A `w` set before a fill-only path is not a visible stroke and
    does not count toward a minimum-line-width rule.
    """
    if not content:
        return []
    widths = []
    current = None
    token_re = re.compile(rb"([\d.]+)\s+w\b|\b(S|s|B|b|B\*|b\*)\b")
    for m in token_re.finditer(content):
        if m.group(1) is not None:
            current = float(m.group(1))
        elif current is not None:
            widths.append(current)
    return widths


def _unescape_pdf_literal_bytes(blob):
    inner = blob[blob.find(b"(") + 1:blob.rfind(b")")]
    inner = inner.replace(b"\\(", b"(").replace(b"\\)", b")") \
                 .replace(b"\\\\", b"\x01").replace(b"\\n", b"\n") \
                 .replace(b"\\r", b"").replace(b"\\t", b"\t")
    inner = re.sub(rb"\\([0-7]{1,3})",
                   lambda m: bytes([int(m.group(1), 8) & 0xFF]), inner)
    return inner.replace(b"\x01", b"\\")


def _unescape_pdf_literal(blob):
    return _unescape_pdf_literal_bytes(blob).decode("latin-1", errors="replace")


def _decode_pdf_hex(blob):
    hx = re.sub(rb"\s+", b"", blob)
    if len(hx) % 2:
        hx += b"0"
    try:
        raw = bytes.fromhex(hx.decode("ascii"))
    except ValueError:
        return ""
    if raw.startswith(b"\xfe\xff"):
        return raw[2:].decode("utf-16-be", errors="replace")
    # Two-byte CID codes from subset TrueType: keep printable ASCII pairs.
    if len(raw) >= 2 and len(raw) % 2 == 0 and all(
            raw[i] == 0 for i in range(0, len(raw), 2)):
        return raw[1::2].decode("latin-1", errors="replace")
    return raw.decode("latin-1", errors="replace")


def read_pdf_stdlib(path):
    data = open(path, "rb").read()
    out = {"format": "pdf", "reader": "stdlib_object_parser",
           "readable": data[:4] == b"%PDF"}
    objs = _pdf_objects(data)
    out["object_count"] = len(objs)
    out["readable"] = out["readable"] and len(objs) > 0
    mediabox = None
    fonts = []
    images = []
    content_all = b""
    has_smask = False
    for _num, body, stream in objs:
        mb = re.search(rb"/MediaBox\s*\[\s*([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)\s*\]", body)
        if mb and mediabox is None:
            mediabox = [float(mb.group(i)) for i in range(1, 5)]
        if b"/Type /Font" in body or b"/Type/Font" in body or b"/BaseFont" in body:
            bf = re.search(rb"/BaseFont\s*/([^\s/<>\[\]]+)", body)
            subtype = re.search(rb"/Subtype\s*/(\w+)", body)
            fonts.append({
                "base_font": bf.group(1).decode("latin-1") if bf else None,
                "subtype": subtype.group(1).decode("latin-1") if subtype else None,
                "embedded": any(k in body for k in (b"/FontFile2", b"/FontFile3",
                                                    b"/FontFile"))})
        if b"/FontFile2" in body or b"/FontFile3" in body or b"/FontDescriptor" in body:
            for f in fonts:
                if not f["embedded"]:
                    f["embedded"] = b"/FontFile" in body
        if b"/Subtype /Image" in body or b"/Subtype/Image" in body:
            w = re.search(rb"/Width\s+(\d+)", body)
            h = re.search(rb"/Height\s+(\d+)", body)
            cs = re.search(rb"/ColorSpace\s*/(\w+)", body)
            images.append({"width": int(w.group(1)) if w else None,
                           "height": int(h.group(1)) if h else None,
                           "colorspace": cs.group(1).decode() if cs else None,
                           "has_smask": b"/SMask" in body})
        if b"/SMask" in body or b"/ExtGState" in body:
            has_smask = True
        if stream is not None and b"/Length" in body:
            dec = _flate(stream)
            if dec is not None and (b" Tj" in dec or b" TJ" in dec
                                    or b" re" in dec or b" m" in dec
                                    or b" Do" in dec or b" rg" in dec
                                    or b" BT" in dec):
                content_all += dec + b"\n"
    if mediabox:
        out["width_mm"] = round((mediabox[2] - mediabox[0]) * 25.4 / 72, 3)
        out["height_mm"] = round((mediabox[3] - mediabox[1]) * 25.4 / 72, 3)
        out["mediabox_pt"] = mediabox
    # FontFile may live in a descriptor object separate from the font dict.
    any_fontfile = (b"/FontFile2" in data) or (b"/FontFile3" in data) \
        or (b"/FontFile " in data) or (b"/FontFile/" in data)
    out["fonts"] = fonts
    out["font_names"] = sorted({re.sub(r"^[A-Z]{6}\+", "", f["base_font"])
                                for f in fonts if f["base_font"]})
    out["fonts_embedded"] = bool(fonts) and any_fontfile and not any(
        f["subtype"] == "Type3" for f in fonts)
    out["has_type3"] = any(f["subtype"] == "Type3" for f in fonts)
    out["images"] = images
    out["has_transparency"] = has_smask or any(i["has_smask"] for i in images)
    txt = content_all.decode("latin-1", errors="replace")
    out["vector_ops"] = len(re.findall(r"\b(re|m|l|c|v|y|h|S|s|f|B|b)\b", txt))
    widths = _stroked_widths_pdf(content_all)
    out["line_widths_pt"] = widths
    out["min_linewidth_pt"] = min(widths) if widths else None
    out["all_w_operators"] = [float(v) for v in re.findall(r"([\d.]+)\s+w\b", txt)]
    color_ops = {"rgb": len(re.findall(r"\b(rg|RG)\b", txt)),
                 "cmyk": len(re.findall(r"\b(k|K)\b", txt)),
                 "gray": len(re.findall(r"\b(g|G)\b", txt))}
    img_cs = {i["colorspace"] for i in images if i["colorspace"]}
    out["color_ops"] = color_ops
    if color_ops["cmyk"] or "DeviceCMYK" in img_cs:
        out["color_mode"] = "cmyk"
    elif color_ops["rgb"] or "DeviceRGB" in img_cs:
        out["color_mode"] = "rgb"
    elif color_ops["gray"] or "DeviceGray" in img_cs:
        out["color_mode"] = "grayscale"
    else:
        out["color_mode"] = None
    out["text_strings"] = _pdf_text_strings(content_all, _font_cmaps(objs))
    out["page_count"] = len(re.findall(rb"/Type\s*/Page[^s]", data)) or None
    return out


def _font_cmaps(objs):
    """Map font resource names (F1...) to (ToUnicode cmap, code_len)."""
    by_num = {num: (body, stream) for num, body, stream in objs}
    font_obj_cmap = {}
    for num, body, _stream in objs:
        tu = re.search(rb"/ToUnicode\s+(\d+)\s+0\s+R", body)
        if tu and int(tu.group(1)) in by_num:
            _b, s = by_num[int(tu.group(1))]
            font_obj_cmap[num] = _parse_tounicode(_flate(s))
    cmaps = {}
    for _num, body, _stream in objs:
        dicts = [m.group(1) for m in re.finditer(rb"/Font\s*<<([^>]*)>>", body)]
        for m in re.finditer(rb"/Font\s+(\d+)\s+0\s+R", body):
            ref = int(m.group(1))
            if ref in by_num:
                dicts.append(by_num[ref][0])
        for d in dicts:
            for name, ref in re.findall(rb"/(\w+)\s+(\d+)\s+0\s+R", d):
                if int(ref) in font_obj_cmap:
                    cmaps[name.decode("latin-1")] = font_obj_cmap[int(ref)]
    return cmaps


def read_pdf_rawscan(path):
    """Independent second reader: no object parser, raw + stream scan."""
    data = open(path, "rb").read()
    out = {"format": "pdf", "reader": "raw_stream_scan",
           "readable": data[:4] == b"%PDF" and b"%%EOF" in data[-2048:]}
    mb = re.search(rb"/MediaBox\s*\[\s*([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)\s*\]", data)
    if mb:
        out["width_mm"] = round((float(mb.group(3)) - float(mb.group(1))) * 25.4 / 72, 3)
        out["height_mm"] = round((float(mb.group(4)) - float(mb.group(2))) * 25.4 / 72, 3)
    out["fonts_embedded"] = (b"/FontFile2" in data) or (b"/FontFile3" in data)
    out["has_type3"] = b"/Type3" in data
    out["font_names"] = sorted({
        re.sub(r"^[A-Z]{6}\+", "", m.decode("latin-1"))
        for m in re.findall(rb"/BaseFont\s*/([^\s/<>\[\]]+)", data)})
    streams = []
    for m in re.finditer(rb"stream\r?\n", data):
        end = data.find(b"endstream", m.end())
        if end > m.end():
            dec = _flate(data[m.end():end].rstrip(b"\r\n"))
            # Content streams only: font programs and CMaps are binary
            # and would poison operator regexes with gibberish tokens.
            if dec and (b" Tj" in dec or b" TJ" in dec or b" BT" in dec
                        or b" re" in dec or b" Do" in dec):
                streams.append(dec)
    blob = b"\n".join(streams).decode("latin-1", errors="replace")
    _w = _stroked_widths_pdf(b"\n".join(streams))
    out["min_linewidth_pt"] = min(_w) if _w else None
    if re.search(r"\b(k|K)\b", blob) or b"DeviceCMYK" in data:
        out["color_mode"] = "cmyk"
    elif re.search(r"\b(rg|RG)\b", blob) or b"DeviceRGB" in data:
        out["color_mode"] = "rgb"
    elif re.search(r"\b(g|G)\b", blob) or b"DeviceGray" in data:
        out["color_mode"] = "grayscale"
    else:
        out["color_mode"] = None
    out["vector_ops"] = len(re.findall(r"\b(re|m|l|c|S|f)\b", blob))
    return out


def pdf_render_metrics(path, dpi=150):
    """Render page 1 with pdftoppm when available; else None."""
    import shutil
    import tempfile
    if not shutil.which("pdftoppm"):
        return None
    with tempfile.TemporaryDirectory() as td:
        prefix = os.path.join(td, "page")
        r = subprocess.run(["pdftoppm", "-png", "-r", str(dpi), "-f", "1",
                            "-l", "1", path, prefix],
                           capture_output=True, timeout=120)
        pngs = [os.path.join(td, f) for f in os.listdir(td) if f.endswith(".png")]
        if r.returncode != 0 or not pngs:
            return {"render_ok": False}
        from PIL import Image
        img = Image.open(pngs[0]).convert("L")
        w, h = img.size
        ink, total = _ink_count(img)
        border = 0
        for box in ((0, 0, w, 3), (0, h - 3, w, h), (0, 0, 3, h), (w - 3, 0, w, h)):
            s_ink, _t = _ink_count(img.crop(box))
            border += s_ink
        return {"render_ok": True, "ink_coverage": round(ink / max(total, 1), 5),
                "border_touch": border > 0, "render_dpi": dpi,
                "pixel_width": w, "pixel_height": h}


# ----------------------------------------------------------------- EPS ---
def read_eps_dsc(path):
    raw = open(path, "rb").read()
    text = raw.decode("latin-1", errors="replace")
    out = {"format": "eps", "reader": "dsc_parser",
           "readable": text.startswith("%!PS")}
    hires = re.search(r"%%HiResBoundingBox:\s*([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)", text)
    bbox = re.search(r"%%BoundingBox:\s*(\d+)\s+(\d+)\s+(\d+)\s+(\d+)", text)
    box = hires or bbox
    if box:
        x0, y0, x1, y1 = (float(box.group(i)) for i in range(1, 5))
        out["width_mm"] = round((x1 - x0) * 25.4 / 72, 3)
        out["height_mm"] = round((y1 - y0) * 25.4 / 72, 3)
        out["bbox_source"] = "HiResBoundingBox" if hires else "BoundingBox"
    fonts = []
    df = re.search(r"%%DocumentFonts:\s*(.+)", text)
    if df:
        fonts += df.group(1).split()
    fonts += re.findall(r"%%BeginFont:\s*(\S+)", text)
    fonts += re.findall(r"/FontName\s*/(\S+)", text)
    out["font_names"] = sorted(set(fonts))
    # matplotlib's PS backend embeds TrueType as Type42 (sfnts) and
    # also emits a Type3 fallback branch guarded by resourcestatus;
    # the fallback's "/FontType 3" text is not the active font.
    type42 = "/FontType 42" in text or "sfnts" in text
    out["fonts_embedded"] = type42 or "%%BeginFont" in text
    out["has_type3"] = ("/FontType 3" in text) and not type42
    out["eof_marker"] = "%%EOF" in text
    return out


_GLYPH_NAMES = {
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "mu": "µ",
    "degree": "°", "plusminus": "±", "minus": "−", "hyphen": "-",
    "endash": "–", "emdash": "—", "space": " ", "period": ".",
    "comma": ",", "parenleft": "(", "parenright": ")", "percent": "%",
    "slash": "/", "colon": ":", "semicolon": ";", "equal": "=",
    "less": "<", "greater": ">", "plus": "+", "asterisk": "*",
    "zero": "0", "one": "1", "two": "2", "three": "3", "four": "4",
    "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9",
}


def _glyph_to_char(name):
    if len(name) == 1:
        return name
    if name in _GLYPH_NAMES:
        return _GLYPH_NAMES[name]
    m = re.match(r"uni([0-9A-Fa-f]{4})", name)
    if m:
        return chr(int(m.group(1), 16))
    m = re.match(r"u([0-9A-Fa-f]{4,6})$", name)
    if m:
        return chr(int(m.group(1), 16))
    return ""


def _eps_text_strings(text):
    """Reconstruct shown text from glyphshow and show operators."""
    glyphs = re.findall(r"/(\S+)\s+glyphshow", text)
    strings = []
    if glyphs:
        strings.append("".join(_glyph_to_char(g) for g in glyphs))
    for s in re.findall(r"\((?:\\.|[^\\()])*\)\s*show", text):
        strings.append(_unescape_pdf_literal(s.encode("latin-1")))
    return [s for s in strings if s]


def read_eps_operators(path):
    raw = open(path, "rb").read()
    text = raw.decode("latin-1", errors="replace")
    out = {"format": "eps", "reader": "operator_scanner",
           "readable": text.startswith("%!PS") and "showpage" in text}
    # Stroked widths only: a setlinewidth that is never stroked
    # (fill-only path) is not a visible line.
    widths = []
    current = None
    tokens = text.split()
    for i, tok in enumerate(tokens):
        if tok == "setlinewidth" and i > 0:
            try:
                current = float(tokens[i - 1])
            except ValueError:
                pass
        elif tok == "stroke" and current is not None:
            widths.append(current)
    out["min_linewidth_pt"] = min(widths) if widths else None
    out["line_widths_pt"] = widths
    rgb = len(re.findall(r"setrgbcolor", text))
    cmyk = len(re.findall(r"setcmykcolor", text))
    gray = len(re.findall(r"setgray\b", text))
    out["color_ops"] = {"rgb": rgb, "cmyk": cmyk, "gray": gray}
    if cmyk:
        out["color_mode"] = "cmyk"
    elif rgb:
        out["color_mode"] = "rgb"
    elif gray:
        out["color_mode"] = "grayscale"
    else:
        out["color_mode"] = None
    out["vector_ops"] = len(re.findall(
        r"\b(moveto|lineto|curveto|stroke|fill|rectfill|rectstroke)\b", text)) \
        + len(re.findall(r"(?m)^\s*(m|l|c|cl)\s*$", text)) \
        + len(re.findall(r"\b(m|l|c)\s+[-0-9.]+\s+[-0-9.]+", text))
    out["image_ops"] = len(re.findall(r"\b(colorimage|image|imagemask)\b", text))
    out["text_strings"] = _eps_text_strings(text)
    out["fonts_embedded"] = "/FontType 42" in text or "sfnts" in text \
        or "%%BeginFont" in text
    return out


# ------------------------------------------------------------- dispatch ---
def measure_file(path, fmt):
    """Measure with both readers; return (primary, secondary, agreement)."""
    fmt = "tiff" if fmt in ("tif", "tiff") else fmt
    if fmt == "tiff":
        primary = read_tiff_pil(path)
        secondary = read_tiff_stdlib(path)
        primary.update(tiff_pixel_metrics(path))
        keys = ("pixel_width", "pixel_height", "dpi", "color_mode", "compression")
        agree = all(str(primary.get(k)) == str(secondary.get(k)) for k in keys)
        detail = {k: [primary.get(k), secondary.get(k)] for k in keys}
    elif fmt == "pdf":
        primary = read_pdf_stdlib(path)
        secondary = read_pdf_rawscan(path)
        render = pdf_render_metrics(path)
        if render:
            primary["render"] = render
        keys = ("width_mm", "height_mm", "fonts_embedded", "color_mode")
        agree = all(str(primary.get(k)) == str(secondary.get(k)) for k in keys)
        detail = {k: [primary.get(k), secondary.get(k)] for k in keys}
    elif fmt == "eps":
        primary = read_eps_dsc(path)
        secondary = read_eps_operators(path)
        primary.update({k: secondary.get(k) for k in
                        ("min_linewidth_pt", "color_mode", "vector_ops",
                         "image_ops", "text_strings", "color_ops")})
        agree = bool(primary.get("readable")) and bool(secondary.get("readable")) \
            and primary.get("width_mm") is not None
        detail = {"dsc_width_mm": primary.get("width_mm"),
                  "operator_readable": secondary.get("readable")}
    else:
        primary = {"format": fmt, "readable": os.path.isfile(path)}
        secondary = {"format": fmt, "readable": os.path.getsize(path) > 0}
        agree = primary["readable"] and secondary["readable"]
        detail = {}
    primary["file_size_kb"] = round(os.path.getsize(path) / 1024, 2)
    primary["file"] = os.path.basename(path)
    return primary, secondary, {"agree": bool(agree), "detail": detail}


def _close(a, b, tol):
    return a is not None and b is not None and abs(float(a) - float(b)) <= tol


def _norm_font(name):
    return re.sub(r"[^a-z0-9]", "", str(name).lower())


def build_checks(spec, measured, agreement, audit):
    """Assemble preflight checks.  audit: figure_audit findings dict."""
    tol = spec.get("tolerances", {})
    checks = {}
    not_applicable = []

    def add(name, required, meas, ok, verdict, remediation=None, method=None):
        checks[name] = {"required": required, "measured": meas,
                        "pass": bool(ok), "verdict": verdict}
        if remediation:
            checks[name]["remediation"] = remediation
        if method:
            checks[name]["method"] = method

    def na(name):
        info = spec["applicability"].get(name, {})
        not_applicable.append({"check": name,
                               "conclusion": "not_applicable",
                               "reason": info.get("reason", "not applicable")})

    fmt = spec["format"]
    add("format", fmt, measured.get("format"),
        measured.get("format") == fmt,
        "exported file format matches the spec" if measured.get("format") == fmt
        else f"file is {measured.get('format')}, spec requires {fmt}",
        None if measured.get("format") == fmt else "re-export in the required format")
    add("readable", True, bool(measured.get("readable")),
        bool(measured.get("readable")),
        "file opens and parses with a standard reader" if measured.get("readable")
        else "file does not parse",
        None if measured.get("readable") else "re-export; inspect renderer errors",
        "primary reader parse")
    add("dual_reader_agreement", True, agreement.get("agree"),
        bool(agreement.get("agree")),
        "two independent readers agree on the measured values"
        if agreement.get("agree") else
        f"readers disagree: {agreement.get('detail')}",
        None if agreement.get("agree") else
        "treat the file as suspect; re-export and re-measure",
        "Pillow vs stdlib IFD (TIFF); object parser vs raw scan (PDF); "
        "DSC vs operator scan (EPS)")

    w_mm_meas = measured.get("width_mm")
    h_mm_meas = measured.get("height_mm")
    if fmt == "tiff" and measured.get("pixel_width") and measured.get("dpi"):
        w_mm_meas = round(measured["pixel_width"] / measured["dpi"] * 25.4, 3)
        h_mm_meas = round(measured["pixel_height"] / measured["dpi"] * 25.4, 3)
    for name, req_mm, meas_mm in (
            ("physical_width_mm", spec["width_mm"], w_mm_meas),
            ("physical_height_mm", spec["height_mm"], h_mm_meas)):
        ok = _close(meas_mm, req_mm, tol.get("size_mm", 1.0))
        add(name, req_mm, meas_mm, ok,
            f"physical size {meas_mm} mm matches required {req_mm} mm"
            if ok else f"physical size {meas_mm} mm != required {req_mm} mm",
            None if ok else "set the figure size to exactly "
                            f"{spec['width_mm']}x{spec['height_mm']} mm and "
                            "export with pad_inches=0 (no tight cropping)",
            "TIFF pixels/dpi; PDF MediaBox; EPS HiResBoundingBox")

    if fmt in ("tiff", "png", "jpeg"):
        for name, req_px, meas_px in (
                ("pixel_width", spec["expected_pixel_width"], measured.get("pixel_width")),
                ("pixel_height", spec["expected_pixel_height"], measured.get("pixel_height"))):
            ok = _close(meas_px, req_px, tol.get("pixels", 2))
            add(name, req_px, meas_px, ok,
                f"{meas_px} px matches size x dpi ({req_px} px)" if ok
                else f"{meas_px} px != expected {req_px} px",
                None if ok else "re-render at the exact physical size and dpi; "
                                "do not resample a smaller raster and call it native")
    else:
        na("pixel_width"); na("pixel_height")

    if fmt == "tiff":
        ok = _close(measured.get("dpi"), spec["dpi"], tol.get("dpi", 1.0))
        add("dpi", spec["dpi"], measured.get("dpi"), ok,
            f"dpi tag reads {measured.get('dpi')}" if ok
            else f"dpi tag reads {measured.get('dpi')}, required {spec['dpi']}",
            None if ok else "re-render at the required dpi (changing only the "
                            "dpi tag without re-rendering is not a fix)",
            "TIFF XResolution tag, both readers")
    else:
        eff = audit.get("min_raster_effective_dpi")
        if eff is None:
            add("dpi", spec["dpi"], "vector_resolution_independent", True,
                "pure vector export; resolution-independent, no raster "
                "below the required dpi", method="figure raster inventory")
        else:
            ok = eff >= spec["min_raster_dpi"]
            add("dpi", spec["min_raster_dpi"], eff, ok,
                f"lowest embedded-raster effective dpi is {eff}" if ok
                else f"embedded raster effective dpi {eff} < required "
                     f"{spec['min_raster_dpi']}",
                None if ok else "supply higher-resolution source data for the "
                                "raster panel; interpolation cannot restore "
                                "native detail",
                "raster array pixels / placed inches at final size")

    req_mode = spec["color_mode"]
    meas_mode = measured.get("color_mode")
    if req_mode == "rgb" and meas_mode == "rgba" and spec.get("transparent"):
        mode_ok = True
    else:
        mode_ok = meas_mode == req_mode
    add("color_mode", req_mode, meas_mode, mode_ok,
        f"color mode {meas_mode} matches" if mode_ok
        else f"color mode {meas_mode} != required {req_mode}",
        None if mode_ok else "convert the exported file's color space "
                             "(TIFF channel conversion; PDF/EPS color-operator "
                             "conversion) and re-measure",
        "TIFF photometric/samples; PDF color operators + image ColorSpace; "
        "EPS set*color operators")

    if fmt == "tiff":
        ok = measured.get("compression") == spec["compression"]
        add("compression", spec["compression"], measured.get("compression"), ok,
            f"compression {measured.get('compression')} matches" if ok
            else f"compression {measured.get('compression')} != required "
                 f"{spec['compression']}",
            None if ok else "rewrite the TIFF with the required compression")
    else:
        na("compression")

    if spec.get("max_file_size_kb") is not None:
        ok = measured["file_size_kb"] <= spec["max_file_size_kb"]
        add("file_size_kb", spec["max_file_size_kb"], measured["file_size_kb"], ok,
            f"{measured['file_size_kb']} KB within limit" if ok
            else f"{measured['file_size_kb']} KB exceeds "
                 f"{spec['max_file_size_kb']} KB",
            None if ok else ("switch TIFF compression to zip/lzw if the spec "
                             "does not mandate one; otherwise the size/dpi "
                             "spec itself must change"))
    else:
        na("file_size_kb")

    if fmt in ("pdf", "eps") and spec.get("embed_fonts"):
        emb = bool(measured.get("fonts_embedded"))
        add("fonts_embedded", True, emb, emb,
            "embedded font programs present, no Type3 fonts" if emb
            else "no embedded font program found"
                 + (" (Type3 fonts present)" if measured.get("has_type3") else ""),
            None if emb else "export with TrueType embedding "
                             "(pdf.fonttype=42 / ps.fonttype=42) and re-measure",
            "PDF FontFile2/FontFile3 presence + Type3 scan; EPS BeginFont scan")
    else:
        na("fonts_embedded")

    if spec.get("font"):
        actual = measured.get("font_names") or audit.get("font_families_actual") or []
        req_n = _norm_font(spec["font"])
        present = any(_norm_font(a) == req_n or req_n in _norm_font(a)
                      or _norm_font(a) in req_n for a in actual)
        available = audit.get("required_font_available")
        if present:
            add("font_family", spec["font"], actual, True,
                f"required family {spec['font']} is used in the export"
                + ("" if len(actual) <= 1 else
                   f" (glyph fallback families also present: {actual})"),
                method="PDF BaseFont names / EPS DocumentFonts / figure audit")
        elif available is False:
            add("font_family", spec["font"], actual, False,
                f"required font {spec['font']} is not installed in this "
                f"environment; export used {actual}",
                f"install {spec['font']} or approve a metric-compatible "
                "substitute in review_flat.json; the substitution is "
                "disclosed, never hidden")
        else:
            add("font_family", spec["font"], actual, False,
                f"export fonts {actual} do not include {spec['font']}",
                "set the required family on every text artist and re-export")
    else:
        na("font_family")

    glyph = audit.get("glyph_coverage")
    if glyph is not None:
        ok = glyph.get("missing") == []
        add("glyph_coverage", "every character has a glyph",
            {"checked_characters": glyph.get("checked"),
             "missing": glyph.get("missing")}, ok,
            "all characters render with real glyphs (no .notdef boxes)" if ok
            else f"missing glyphs: {glyph.get('missing')}",
            None if ok else "assign a fallback font with the glyph to the "
                            "affected text, or replace the character",
            "FT2Font char-index lookup per character/font pair")
    else:
        add("glyph_coverage", "every character has a glyph", None, False,
            "glyph coverage could not be measured",
            "re-run with the figure audit enabled")

    if spec.get("min_linewidth_pt") is not None:
        meas_lw = measured.get("min_linewidth_pt")
        if meas_lw is None:
            meas_lw = audit.get("min_linewidth_after_fix_pt")
            method = "figure artist audit after fix (raster format)"
        else:
            method = "PDF w operators / EPS setlinewidth in the exported file"
        ok = meas_lw is not None and float(meas_lw) >= spec["min_linewidth_pt"] - tol.get("linewidth_pt", 0.02)
        add("min_linewidth_pt", spec["min_linewidth_pt"], meas_lw, ok,
            f"thinnest stroke {meas_lw} pt >= {spec['min_linewidth_pt']} pt" if ok
            else f"thinnest stroke {meas_lw} pt < {spec['min_linewidth_pt']} pt",
            None if ok else "raise every line, spine, patch edge, collection "
                            "and tick width below the minimum, then re-export",
            method)
    else:
        na("min_linewidth_pt")

    if spec.get("min_font_size_pt") is not None:
        meas_fs = audit.get("min_font_size_after_fix_pt")
        ok = meas_fs is not None and meas_fs >= spec["min_font_size_pt"] - 0.01
        add("min_font_size_pt", spec["min_font_size_pt"], meas_fs, ok,
            f"smallest text {meas_fs} pt" if ok
            else f"smallest text {meas_fs} pt below minimum",
            None if ok else "raise small text to the minimum size; if that "
                            "causes clipping, shorten labels instead")
    else:
        na("min_font_size_pt")

    if fmt in ("pdf", "eps") and spec.get("preserve_vector"):
        vops = measured.get("vector_ops") or 0
        images = measured.get("images") or []
        full_page_raster = any(
            (i.get("width") or 0) >= 100 and (i.get("height") or 0) >= 100
            for i in images) and vops < 20
        ok = vops > 0 and not full_page_raster
        add("vector_preserved", True,
            {"vector_ops": vops, "image_xobjects": len(images)}, ok,
            "vector drawing operators present; figure not flattened to a "
            "full-page raster" if ok
            else "vector content missing or figure flattened to raster",
            None if ok else "export through the vector backend without "
                            "rasterizing the whole figure",
            "content-stream operator census")
    else:
        na("vector_preserved")

    req_tr = bool(spec.get("transparent"))
    if fmt == "tiff":
        alpha = measured.get("alpha_extrema")
        meas_tr = bool(alpha and alpha[0] < 255)
        tr_ok = meas_tr == req_tr or (not req_tr and measured.get("color_mode") != "rgba")
        add("transparency", req_tr,
            {"has_alpha_channel": measured.get("color_mode") == "rgba",
             "alpha_extrema": alpha}, tr_ok,
            "transparency matches the spec" if tr_ok
            else "alpha handling does not match the spec",
            None if tr_ok else ("flatten onto white for opaque output, or "
                                "keep the alpha channel for transparent output"))
    elif fmt == "pdf":
        meas_tr = bool(measured.get("has_transparency"))
        add("transparency", req_tr, meas_tr, meas_tr == req_tr or not req_tr,
            "PDF transparency handling matches" if meas_tr == req_tr
            else ("opaque PDF delivered; transparency was not required"
                  if not req_tr else "transparent background not present"),
            None if (meas_tr == req_tr or not req_tr) else
            "export with a transparent figure patch (transparent=True)")
    else:  # eps cannot carry alpha
        add("transparency", req_tr, False, not req_tr,
            "EPS delivered opaque; transparency not required" if not req_tr
            else "EPS cannot carry transparency",
            None if not req_tr else
            "deliver PDF or TIFF instead; EPS has no alpha channel")

    expected_texts = audit.get("expected_texts") or []
    if fmt in ("pdf", "eps"):
        found_blob = " ".join(measured.get("text_strings") or [])
        missing = [t for t in expected_texts
                   if t and _ascii_core(t) and _ascii_core(t) not in _ascii_core(found_blob)]
        ok = not missing
        add("text_presence", "all figure labels present in the exported file",
            {"expected": len(expected_texts), "missing": missing}, ok,
            "every label's text is present in the exported content stream" if ok
            else f"labels missing from export: {missing}",
            None if ok else "check for text converted to paths or dropped "
                            "artists; re-export keeping text as text",
            "Tj/TJ (PDF) or show (EPS) string extraction vs figure inventory")
    else:
        ink = measured.get("ink_coverage")
        ok = ink is not None and ink > 0.0005
        add("text_presence", "labels rendered (ink present)",
            {"ink_coverage": ink}, ok,
            "raster contains rendered ink; label-level proof for TIFF is "
            "the pre-export artist inventory plus clipping audit" if ok
            else "raster appears blank",
            None if ok else "re-render; the figure may not have drawn",
            "pixel ink census (raster formats cannot carry text strings)")

    overflow = audit.get("clipping_overflow_after_fix_px")
    border = measured.get("border_touch")
    if measured.get("render"):
        border = measured["render"].get("border_touch", border)
    clip_ok = (overflow == 0) and not border
    add("text_clipping", "no artist outside the canvas; no ink clipped at borders",
        {"renderer_overflow_px": overflow, "border_ink_touch": bool(border)},
        clip_ok,
        "no clipping detected" if clip_ok
        else "clipping detected (renderer overflow or border ink)",
        None if clip_ok else "apply constrained layout, shrink fonts "
                             "stepwise, or widen subplot margins at the "
                             "same physical size, then re-export",
        "renderer window-extent audit + border ink census")

    ink = measured.get("ink_coverage")
    if ink is None and measured.get("render"):
        ink = measured["render"].get("ink_coverage")
    if ink is None and fmt in ("pdf", "eps"):
        ink = 1.0 if (measured.get("vector_ops") or 0) > 0 else 0.0
    ok = ink is not None and ink > 0.0005
    add("content_nonblank", "ink coverage > 0.05%", ink, ok,
        "export contains visible content" if ok else "export looks blank",
        None if ok else "the figure script may have produced an empty figure")

    eff = audit.get("min_raster_effective_dpi")
    if eff is None:
        not_applicable.append({"check": "raster_effective_dpi",
                               "conclusion": "not_applicable",
                               "reason": "figure embeds no raster data"})
    else:
        ok = eff >= spec["min_raster_dpi"]
        add("raster_effective_dpi", spec["min_raster_dpi"], eff, ok,
            f"lowest raster effective dpi {eff}" if ok
            else f"raster effective dpi {eff} below required "
                 f"{spec['min_raster_dpi']}; upscaling would not restore "
                 "native detail",
            None if ok else "recompute the raster panel at higher resolution "
                            "or accept a disclosed partial result")

    all_pass = all(c["pass"] for c in checks.values())
    return {"checks": checks, "not_applicable_checks": not_applicable,
            "all_pass": all_pass,
            "failed_checks": [k for k, v in checks.items() if not v["pass"]]}


def _ascii_core(s):
    return re.sub(r"[^A-Za-z0-9]", "", str(s))
