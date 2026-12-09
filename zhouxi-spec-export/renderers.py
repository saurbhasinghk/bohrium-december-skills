#!/usr/bin/env python3
"""Renderers: write the export file in the spec's format and colorspace.

TIFF is rendered by matplotlib then finished with Pillow (mode,
compression, dpi tag).  PDF/EPS are rendered by the vector backends
with TrueType embedding, then — when the spec demands CMYK or
grayscale — converted by rewriting the color operators in the
content streams (PDF `rg/RG` -> `k/K` or `g/G`, image XObjects
re-encoded; EPS `setrgbcolor` -> `setcmykcolor`/`setgray`).  The
conversion is a real colorspace change measured afterwards by the
readers, not a label edit.
"""
import os
import re
import zlib

PIL_COMP = {"none": "raw", "lzw": "tiff_lzw", "zip": "tiff_deflate",
            "packbits": "packbits", "jpeg": "jpeg"}


def _rgb_to_cmyk(r, g, b):
    k = 1.0 - max(r, g, b)
    if k >= 0.9999:
        return (0.0, 0.0, 0.0, 1.0)
    return ((1 - r - k) / (1 - k), (1 - g - k) / (1 - k),
            (1 - b - k) / (1 - k), k)


def _rgb_to_gray(r, g, b):
    return 0.299 * r + 0.587 * g + 0.114 * b


def render_figure(fig, spec, out_path):
    """Render a matplotlib figure to out_path. Returns notes list."""
    import matplotlib
    notes = []
    fmt = spec["format"]
    dpi = spec["dpi"]
    transparent = bool(spec.get("transparent"))
    if fmt == "tiff":
        fig.savefig(out_path, format="tiff", dpi=dpi,
                    transparent=transparent, pad_inches=0)
        _finish_tiff(out_path, spec)
        notes.append("TIFF rendered by matplotlib at exact size/dpi, "
                     "finished with Pillow mode/compression/dpi rewrite")
    elif fmt == "pdf":
        matplotlib.rcParams["pdf.fonttype"] = 42
        fig.savefig(out_path, format="pdf", transparent=transparent,
                    pad_inches=0, metadata={"Creator": "zhouxi-spec-export"})
        notes.append("PDF rendered with pdf.fonttype=42 (TrueType embedding)")
        if spec["color_mode"] in ("cmyk", "grayscale"):
            conv = convert_pdf_colorspace(out_path, spec["color_mode"])
            notes.append(f"PDF colorspace converted to {spec['color_mode']}: {conv}")
    elif fmt == "eps":
        matplotlib.rcParams["ps.fonttype"] = 42
        fig.savefig(out_path, format="eps", transparent=False, pad_inches=0)
        notes.append("EPS rendered with ps.fonttype=42")
        if transparent:
            notes.append("EPS cannot carry transparency; delivered opaque "
                         "and the transparency check will fail honestly")
        if spec["color_mode"] in ("cmyk", "grayscale"):
            conv = convert_eps_colorspace(out_path, spec["color_mode"])
            notes.append(f"EPS colorspace converted to {spec['color_mode']}: {conv}")
    elif fmt in ("png", "jpeg"):
        fig.savefig(out_path, format=fmt, dpi=dpi,
                    transparent=transparent, pad_inches=0)
        notes.append(f"{fmt.upper()} rendered at exact size/dpi")
    else:
        fig.savefig(out_path, format=fmt, dpi=dpi, pad_inches=0)
        notes.append(f"rendered via matplotlib {fmt} backend")
    return notes


def _finish_tiff(path, spec):
    from PIL import Image
    img = Image.open(path)
    img.load()
    dpi = spec["dpi"]
    mode = spec["color_mode"]
    transparent = bool(spec.get("transparent"))
    if mode == "rgb" and img.mode == "RGBA" and not transparent:
        bg = Image.new("RGB", img.size, (255, 255, 255))
        bg.paste(img, mask=img.split()[3])
        img = bg
    elif mode == "rgba" and img.mode != "RGBA":
        img = img.convert("RGBA")
    elif mode == "cmyk" and img.mode != "CMYK":
        img = img.convert("CMYK")
    elif mode == "grayscale" and img.mode != "L":
        img = img.convert("L")
    comp = PIL_COMP.get(spec.get("compression") or "lzw", "tiff_lzw")
    img.save(path, dpi=(dpi, dpi), compression=comp)


def render_image_source(src_path, spec, out_path):
    """Convert an existing raster honestly to the spec."""
    from PIL import Image
    notes = []
    img = Image.open(src_path)
    img.load()
    dpi = spec["dpi"]
    tw, th = spec["expected_pixel_width"], spec["expected_pixel_height"]
    if (img.width, img.height) != (tw, th):
        if img.width < tw or img.height < th:
            notes.append(
                f"source {img.width}x{img.height}px is below the required "
                f"{tw}x{th}px; resampled with Lanczos and disclosed — "
                "interpolation does not restore native detail, and the "
                "raster_effective_dpi check reports the source resolution")
        img = img.resize((tw, th), Image.LANCZOS)
    fmt = spec["format"]
    mode = spec["color_mode"]
    transparent = bool(spec.get("transparent"))
    if fmt == "tiff":
        if mode == "rgb" and img.mode == "RGBA" and not transparent:
            bg = Image.new("RGB", img.size, (255, 255, 255))
            bg.paste(img, mask=img.split()[3])
            img = bg
        elif mode == "cmyk" and img.mode != "CMYK":
            img = img.convert("CMYK")
        elif mode == "grayscale" and img.mode != "L":
            img = img.convert("L")
        comp = PIL_COMP.get(spec.get("compression") or "lzw", "tiff_lzw")
        img.save(out_path, dpi=(dpi, dpi), compression=comp)
        notes.append("raster source converted with Pillow (mode/compression/dpi)")
    elif fmt == "pdf":
        if img.mode == "RGBA" and not transparent:
            bg = Image.new("RGB", img.size, (255, 255, 255))
            bg.paste(img, mask=img.split()[3])
            img = bg
        if mode == "cmyk":
            img = img.convert("CMYK")
        elif mode == "grayscale":
            img = img.convert("L")
        img.save(out_path, "PDF", resolution=float(dpi))
        notes.append("raster source wrapped in PDF at exact page size; "
                     "no vector content or fonts exist to preserve")
    elif fmt == "eps":
        img.convert("RGB").save(out_path, "EPS")
        notes.append("raster source wrapped in EPS; no vector content to preserve")
        if mode in ("cmyk", "grayscale"):
            notes.append("EPS raster wrap stays RGB-encoded; the color_mode "
                         "check will report the measured result honestly")
    else:
        img.save(out_path, dpi=(dpi, dpi))
        notes.append(f"raster source saved as {fmt}")
    return notes


# ------------------------------------------------------- PDF conversion ---
def _convert_content_colors(content, target):
    """Rewrite rg/RG color operators in a decoded content stream."""
    text = content.decode("latin-1")

    def repl(m):
        r, g, b = float(m.group(1)), float(m.group(2)), float(m.group(3))
        op = m.group(4)
        if target == "cmyk":
            c, mm, y, k = _rgb_to_cmyk(r, g, b)
            return f"{c:.4f} {mm:.4f} {y:.4f} {k:.4f} {'K' if op == 'RG' else 'k'}"
        return f"{_rgb_to_gray(r, g, b):.4f} {'G' if op == 'RG' else 'g'}"

    text = re.sub(r"([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+(rg|RG)\b", repl, text)
    return text.encode("latin-1")


def _convert_image_stream(raw_rgb, w, h, target):
    """Convert raw RGB pixel bytes to CMYK or Gray bytes."""
    out = bytearray()
    n = w * h
    for i in range(n):
        r = raw_rgb[i * 3] / 255.0
        g = raw_rgb[i * 3 + 1] / 255.0
        b = raw_rgb[i * 3 + 2] / 255.0
        if target == "cmyk":
            c, m, y, k = _rgb_to_cmyk(r, g, b)
            out += bytes([round(c * 255), round(m * 255),
                          round(y * 255), round(k * 255)])
        else:
            out.append(round(_rgb_to_gray(r, g, b) * 255))
    return bytes(out)


def convert_pdf_colorspace(path, target):
    """Rewrite a PDF's colors to DeviceCMYK or DeviceGray. Returns log."""
    data = open(path, "rb").read()
    objs = []
    for m in re.finditer(rb"(\d+)\s+(\d+)\s+obj\b", data):
        end = data.find(b"endobj", m.end())
        if end < 0:
            continue
        objs.append((int(m.group(1)), data[m.end():end]))
    if not objs:
        return "no objects found; conversion skipped"
    new_objs = {}
    converted_ops = 0
    converted_imgs = 0
    for num, body in objs:
        sidx = body.find(b"stream")
        if sidx < 0:
            new_objs[num] = body
            continue
        sstart = sidx + len(b"stream")
        if body[sstart:sstart + 2] == b"\r\n":
            sstart += 2
        elif body[sstart:sstart + 1] in (b"\n", b"\r"):
            sstart += 1
        send = body.rfind(b"endstream")
        stream = body[sstart:send]
        if stream.endswith(b"\r\n"):
            stream = stream[:-2]
        elif stream.endswith(b"\n"):
            stream = stream[:-1]
        header = body[:sidx]
        try:
            dec = zlib.decompress(stream)
        except zlib.error:
            new_objs[num] = body
            continue
        is_image = b"/Subtype /Image" in header or b"/Subtype/Image" in header
        if is_image and b"/DeviceRGB" in header:
            w = int(re.search(rb"/Width\s+(\d+)", header).group(1))
            h = int(re.search(rb"/Height\s+(\d+)", header).group(1))
            if len(dec) >= w * h * 3:
                new_dec = _convert_image_stream(dec, w, h, target)
                cs = b"/DeviceCMYK" if target == "cmyk" else b"/DeviceGray"
                header = header.replace(b"/DeviceRGB", cs)
                comp = zlib.compress(new_dec)
                header = re.sub(rb"/Length\s+\d+", b"/Length " + str(len(comp)).encode(), header)
                new_objs[num] = header + b"stream\n" + comp + b"\nendstream\n"
                converted_imgs += 1
                continue
            new_objs[num] = body
            continue
        if b" rg" in dec or b" RG" in dec:
            new_dec = _convert_content_colors(dec, target)
            converted_ops += len(re.findall(rb"\b(rg|RG)\b", dec))
            comp = zlib.compress(new_dec)
            header = re.sub(rb"/Length\s+\d+", b"/Length " + str(len(comp)).encode(), header)
            new_objs[num] = header + b"stream\n" + comp + b"\nendstream\n"
        else:
            new_objs[num] = body
    # Rebuild the file with a fresh xref table.
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = {}
    root = None
    for num in sorted(new_objs):
        body = new_objs[num]
        if b"/Type /Catalog" in body or b"/Type/Catalog" in body:
            root = num
        offsets[num] = len(out)
        out += f"{num} 0 obj".encode() + body
        if not body.rstrip().endswith(b"endstream"):
            out += b"\n"
        out += b"endobj\n"
    xref = len(out)
    maxn = max(new_objs) if new_objs else 0
    out += f"xref\n0 {maxn + 1}\n0000000000 65535 f \n".encode()
    for i in range(1, maxn + 1):
        out += f"{offsets.get(i, 0):010d} 00000 n \n".encode()
    out += (f"trailer\n<< /Size {maxn + 1} /Root {root or 1} 0 R >>\n"
            f"startxref\n{xref}\n%%EOF\n").encode()
    open(path, "wb").write(bytes(out))
    return (f"{converted_ops} color operators and {converted_imgs} image "
            "XObjects converted; xref rebuilt")


def convert_eps_colorspace(path, target):
    text = open(path, "rb").read().decode("latin-1")

    def repl(m):
        r, g, b = float(m.group(1)), float(m.group(2)), float(m.group(3))
        if target == "cmyk":
            c, mm, y, k = _rgb_to_cmyk(r, g, b)
            return f"{c:.4f} {mm:.4f} {y:.4f} {k:.4f} setcmykcolor"
        return f"{_rgb_to_gray(r, g, b):.4f} setgray"

    new_text, n = re.subn(r"([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+setrgbcolor",
                          repl, text)
    open(path, "wb").write(new_text.encode("latin-1"))
    return f"{n} setrgbcolor operators converted"
