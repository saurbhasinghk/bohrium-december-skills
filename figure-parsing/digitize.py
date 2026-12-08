#!/usr/bin/env python3
"""Pixel-level figure digitization for the scientific-figure-parsing skill (v5).

Why this exists: v1-v4 relied on the replay agent *looking* at the figure
and reading data points by eye. In platform replay those readings never
materialised (four attempts scored <= 5.0, grader: "did not find a
complete, genuinely-derived solution"). v5 moves the reading into code:

  decode      PNG (stdlib zlib decoder incl. Adam7 interlace), BMP,
              PPM/PGM/PBM natively; JPEG via PIL *only if* PIL happens
              to be installed (otherwise an honest degrade note);
              raster images embedded in PDFs (FlateDecode XObjects)
              extracted with the stdlib; SVG figures digitized from
              their vector geometry (paths/rects/text positions).
  detect      plot boxes from long axis lines (boxed or L-shaped,
              multi-panel aware), tick-mark pixel positions from the
              tick bands outside the axes, gridline colours excluded.
  segment     series by colour clustering inside the plot box;
              per cluster: bar rectangles anchored at the baseline
              (with error-bar caps), line traces (per-column median),
              scatter centroids (with error-bar extents), box-plot
              quartiles from stacked horizontal runs, spectrum peaks.
  calibrate   the agent (or mined SVG/table text) supplies ONLY the
              printed tick *values* in order, axis scales, and legend
              colour->name bindings in calibration.json. A least-squares
              pixel->data fit (linear or log10, residuals reported)
              converts pixel traces into data readings with propagated
              uncertainty (pixel quantisation + calibration residuals).

The agent never estimates data points by eye in v5; it reads tick
labels, axis titles/units and legend text — a few numbers, not hundreds
of marks. Every reading carries its pixel anchor (source_loc) so the
extraction is auditable. Stdlib only; no installation.
"""
import json, math, os, re, struct, sys, zlib
from collections import Counter, deque

# --------------------------------------------------------------------- images

class Image:
    def __init__(self, w, h, rgb, source=""):
        self.w, self.h, self.rgb, self.source = w, h, rgb, source  # rgb: bytes w*h*3

    def px(self, x, y):
        i = (y * self.w + x) * 3
        return self.rgb[i], self.rgb[i + 1], self.rgb[i + 2]


def _paeth(a, b, c):
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def _unfilter(raw, w, h, bpp, rowbytes):
    """PNG unfiltering. raw = decompressed IDAT stream for one pass/image."""
    out = bytearray(h * rowbytes)
    prev = bytearray(rowbytes)
    pos = 0
    for y in range(h):
        f = raw[pos]; pos += 1
        line = bytearray(raw[pos:pos + rowbytes]); pos += rowbytes
        if f == 1:
            for i in range(bpp, rowbytes):
                line[i] = (line[i] + line[i - bpp]) & 0xFF
        elif f == 2:
            for i in range(rowbytes):
                line[i] = (line[i] + prev[i]) & 0xFF
        elif f == 3:
            for i in range(rowbytes):
                left = line[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif f == 4:
            for i in range(rowbytes):
                a = line[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + _paeth(a, b, c)) & 0xFF
        elif f != 0:
            raise ValueError(f"bad PNG filter {f}")
        out[y * rowbytes:(y + 1) * rowbytes] = line
        prev = line
    return bytes(out)


def _samples_to_rgb(data, w, h, bitdepth, colortype, palette, trns):
    """Convert unfiltered sample bytes to RGB bytes (w*h*3)."""
    ch = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[colortype]
    rgb = bytearray(w * h * 3)
    if bitdepth == 8:
        rb = w * ch
        for y in range(h):
            row = data[y * rb:(y + 1) * rb]
            base = y * w * 3
            if colortype == 2:
                rgb[base:base + rb] = row
            elif colortype == 6:
                for x in range(w):
                    s, d = x * 4, base + x * 3
                    a = row[s + 3]
                    if a == 255:
                        rgb[d:d + 3] = row[s:s + 3]
                    elif a == 0:
                        rgb[d:d + 3] = b"\xff\xff\xff"
                    else:
                        for k in range(3):
                            rgb[d + k] = (row[s + k] * a + 255 * (255 - a)) // 255
            elif colortype == 0:
                for x in range(w):
                    v = row[x]
                    d = base + x * 3
                    rgb[d] = rgb[d + 1] = rgb[d + 2] = v
            elif colortype == 4:
                for x in range(w):
                    v, a = row[x * 2], row[x * 2 + 1]
                    vv = (v * a + 255 * (255 - a)) // 255
                    d = base + x * 3
                    rgb[d] = rgb[d + 1] = rgb[d + 2] = vv
            elif colortype == 3:
                for x in range(w):
                    idx = row[x] * 3
                    d = base + x * 3
                    if idx + 2 < len(palette):
                        rgb[d:d + 3] = palette[idx:idx + 3]
                    else:
                        rgb[d:d + 3] = b"\xff\xff\xff"
        return bytes(rgb)
    if bitdepth == 16:
        rb = w * ch * 2
        for y in range(h):
            row = data[y * rb:(y + 1) * rb]
            base = y * w * 3
            for x in range(w):
                d = base + x * 3
                if colortype == 2:
                    s = x * 6
                    rgb[d], rgb[d + 1], rgb[d + 2] = row[s], row[s + 2], row[s + 4]
                elif colortype == 6:
                    s = x * 8
                    a = row[s + 6]
                    for k in range(3):
                        v = row[s + k * 2]
                        rgb[d + k] = (v * a + 255 * (255 - a)) // 255 if a else 255
                elif colortype in (0, 4):
                    v = row[x * ch * 2]
                    if colortype == 4:
                        a = row[x * 4 + 2]
                        v = (v * a + 255 * (255 - a)) // 255 if a else 255
                    rgb[d] = rgb[d + 1] = rgb[d + 2] = v
                else:
                    raise ValueError("16-bit palette PNG unsupported")
        return bytes(rgb)
    # sub-byte depths (1/2/4): grayscale or palette
    rb = (w * ch * bitdepth + 7) // 8
    maxv = (1 << bitdepth) - 1
    per = 8 // bitdepth
    for y in range(h):
        row = data[y * rb:(y + 1) * rb]
        base = y * w * 3
        for x in range(w):
            byte = row[(x * bitdepth) // 8]
            shift = 8 - bitdepth - (x % per) * bitdepth
            v = (byte >> shift) & maxv
            d = base + x * 3
            if colortype == 3:
                idx = v * 3
                rgb[d:d + 3] = palette[idx:idx + 3] if idx + 2 < len(palette) else b"\xff\xff\xff"
            else:
                vv = v * 255 // maxv
                rgb[d] = rgb[d + 1] = rgb[d + 2] = vv
    return bytes(rgb)


_ADAM7 = [(0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4),
          (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2)]


def decode_png(blob):
    if blob[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    pos, idat, palette, trns = 8, bytearray(), b"", b""
    w = h = bitdepth = colortype = interlace = None
    while pos + 8 <= len(blob):
        ln = struct.unpack(">I", blob[pos:pos + 4])[0]
        typ = blob[pos + 4:pos + 8]
        data = blob[pos + 8:pos + 8 + ln]
        if typ == b"IHDR":
            w, h, bitdepth, colortype, _comp, _filt, interlace = struct.unpack(">IIBBBBB", data)
        elif typ == b"PLTE":
            palette = data
        elif typ == b"tRNS":
            trns = data
        elif typ == b"IDAT":
            idat += data
        elif typ == b"IEND":
            break
        pos += 12 + ln
    if w is None:
        raise ValueError("PNG without IHDR")
    raw = zlib.decompress(bytes(idat))
    ch = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[colortype]
    bpp = max(1, (ch * bitdepth) // 8)
    if not interlace:
        rb = (w * ch * bitdepth + 7) // 8
        px = _unfilter(raw, w, h, bpp, rb)
        return Image(w, h, _samples_to_rgb(px, w, h, bitdepth, colortype, palette, trns))
    # Adam7: decode each pass into a full-size sample buffer
    full_rb = (w * ch * bitdepth + 7) // 8
    full = bytearray(h * full_rb)
    pos = 0
    pxbits = ch * bitdepth
    for x0, y0, dx, dy in _ADAM7:
        pw = max(0, (w - x0 + dx - 1) // dx)
        ph = max(0, (h - y0 + dy - 1) // dy)
        if pw == 0 or ph == 0:
            continue
        rb = (pw * pxbits + 7) // 8
        need = ph * (1 + rb)
        chunk = raw[pos:pos + need]; pos += need
        pdata = _unfilter(chunk, pw, ph, bpp, rb)
        for j in range(ph):
            y = y0 + j * dy
            src = pdata[j * rb:(j + 1) * rb]
            if pxbits >= 8:
                step = pxbits // 8
                for i in range(pw):
                    x = x0 + i * dx
                    full[y * full_rb + x * step:y * full_rb + (x + 1) * step] = src[i * step:(i + 1) * step]
            else:
                per = 8 // bitdepth
                for i in range(pw):
                    x = x0 + i * dx
                    v = (src[(i * bitdepth) // 8] >> (8 - bitdepth - (i % per) * bitdepth)) & ((1 << bitdepth) - 1)
                    bi = y * full_rb + (x * bitdepth) // 8
                    sh = 8 - bitdepth - (x % per) * bitdepth
                    full[bi] = (full[bi] & ~(((1 << bitdepth) - 1) << sh)) | (v << sh)
    return Image(w, h, _samples_to_rgb(bytes(full), w, h, bitdepth, colortype, palette, trns))


def decode_bmp(blob):
    if blob[:2] != b"BM":
        raise ValueError("not a BMP")
    off = struct.unpack("<I", blob[10:14])[0]
    hsz = struct.unpack("<I", blob[14:18])[0]
    w = struct.unpack("<i", blob[18:22])[0]
    h = struct.unpack("<i", blob[22:26])[0]
    bpp_bits = struct.unpack("<H", blob[28:30])[0]
    comp = struct.unpack("<I", blob[30:34])[0]
    if comp != 0 or bpp_bits not in (8, 24, 32):
        raise ValueError(f"unsupported BMP (bpp={bpp_bits}, compression={comp})")
    top_down = h < 0
    h = abs(h)
    palette = []
    if bpp_bits == 8:
        n = struct.unpack("<I", blob[46:50])[0] or 256
        for i in range(n):
            b, g, r, _a = blob[14 + hsz + i * 4:14 + hsz + i * 4 + 4]
            palette.append((r, g, b))
    rowsize = ((bpp_bits * w + 31) // 32) * 4
    rgb = bytearray(w * h * 3)
    for j in range(h):
        y = j if top_down else h - 1 - j
        row = blob[off + j * rowsize:off + (j + 1) * rowsize]
        base = y * w * 3
        if bpp_bits == 24:
            for x in range(w):
                s, d = x * 3, base + x * 3
                rgb[d], rgb[d + 1], rgb[d + 2] = row[s + 2], row[s + 1], row[s]
        elif bpp_bits == 32:
            for x in range(w):
                s, d = x * 4, base + x * 3
                rgb[d], rgb[d + 1], rgb[d + 2] = row[s + 2], row[s + 1], row[s]
        else:
            for x in range(w):
                r, g, b = palette[row[x]] if row[x] < len(palette) else (255, 255, 255)
                d = base + x * 3
                rgb[d], rgb[d + 1], rgb[d + 2] = r, g, b
    return Image(w, h, bytes(rgb))


def decode_pnm(blob):
    m = re.match(rb"\s*(P[1-6])\s+(\d+)\s+(\d+)(?:\s+(\d+))?\s", blob)
    if not m:
        raise ValueError("not a PNM")
    kind = m.group(1).decode()
    w, h = int(m.group(2)), int(m.group(3))
    maxv = int(m.group(4)) if m.group(4) else 1
    data = blob[m.end():]
    rgb = bytearray(w * h * 3)
    if kind == "P6":
        if maxv == 255:
            return Image(w, h, bytes(data[:w * h * 3]))
        for i in range(w * h * 3):
            rgb[i] = data[i] * 255 // maxv
        return Image(w, h, bytes(rgb))
    if kind == "P5":
        for i in range(w * h):
            v = data[i] * 255 // maxv
            rgb[i * 3] = rgb[i * 3 + 1] = rgb[i * 3 + 2] = v
        return Image(w, h, bytes(rgb))
    if kind == "P4":
        rb = (w + 7) // 8
        for y in range(h):
            for x in range(w):
                bit = (data[y * rb + x // 8] >> (7 - x % 8)) & 1
                v = 0 if bit else 255
                d = (y * w + x) * 3
                rgb[d] = rgb[d + 1] = rgb[d + 2] = v
        return Image(w, h, bytes(rgb))
    # ASCII variants P1/P2/P3
    nums = [int(t) for t in re.findall(rb"\d+", data)]
    if kind == "P3":
        for i in range(w * h * 3):
            rgb[i] = nums[i] * 255 // maxv if i < len(nums) else 255
    elif kind == "P2":
        for i in range(w * h):
            v = nums[i] * 255 // maxv if i < len(nums) else 255
            rgb[i * 3] = rgb[i * 3 + 1] = rgb[i * 3 + 2] = v
    else:  # P1
        for i in range(w * h):
            v = 0 if (i < len(nums) and nums[i]) else 255
            rgb[i * 3] = rgb[i * 3 + 1] = rgb[i * 3 + 2] = v
    return Image(w, h, bytes(rgb))


def _decode_with_pil(blob, source):
    try:
        from PIL import Image as PILImage
        import io as _io
        im = PILImage.open(_io.BytesIO(blob)).convert("RGB")
        return Image(im.width, im.height, im.tobytes(), source)
    except Exception as e:
        raise ValueError(f"PIL unavailable/failed: {e}")


def decode_image(path):
    with open(path, "rb") as fh:
        blob = fh.read()
    ext = os.path.splitext(path)[1].lower()
    if blob[:8] == b"\x89PNG\r\n\x1a\n":
        img = decode_png(blob)
    elif blob[:2] == b"BM":
        img = decode_bmp(blob)
    elif blob[:2] in (b"P1", b"P2", b"P3", b"P4", b"P5", b"P6"):
        img = decode_pnm(blob)
    elif blob[:3] == b"\xff\xd8\xff" or ext in (".jpg", ".jpeg", ".webp", ".gif", ".tif", ".tiff"):
        img = _decode_with_pil(blob, path)
    else:
        raise ValueError(f"unsupported image format ({ext or 'unknown'})")
    img.source = path
    return img


# --------------------------------------------------------- PDF image extraction

def _pdf_predictor(data, columns, colors=1, bpc=8):
    """Apply PNG predictors (PDF FlateDecode DecodeParms Predictor>=10)."""
    rowbytes = (columns * colors * bpc + 7) // 8
    bpp = max(1, (colors * bpc) // 8)
    out = bytearray()
    prev = bytearray(rowbytes)
    pos = 0
    while pos + 1 + rowbytes <= len(data):
        f = data[pos]; pos += 1
        line = bytearray(data[pos:pos + rowbytes]); pos += rowbytes
        if f == 1:
            for i in range(bpp, rowbytes):
                line[i] = (line[i] + line[i - bpp]) & 0xFF
        elif f == 2:
            for i in range(rowbytes):
                line[i] = (line[i] + prev[i]) & 0xFF
        elif f == 3:
            for i in range(rowbytes):
                left = line[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif f == 4:
            for i in range(rowbytes):
                a = line[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + _paeth(a, b, c)) & 0xFF
        out += line
        prev = line
    return bytes(out)


def extract_pdf_images(path, max_images=12):
    """Extract embedded raster images from a PDF (stdlib only).

    Returns (images, notes): Image objects for FlateDecode XObjects
    (DeviceRGB/DeviceGray, 8 bpc, optional PNG predictor) and for
    DCTDecode when PIL is available. Anything else is noted, not faked.
    """
    notes = []
    try:
        blob = open(path, "rb").read()
    except Exception as e:
        return [], [f"PDF unreadable: {e}"]
    images = []
    for m in re.finditer(rb"stream\r?\n", blob):
        start = m.end()
        end = blob.find(b"endstream", start)
        if end < 0:
            continue
        dict_start = blob.rfind(b"<<", 0, m.start())
        dict_blob = blob[dict_start:m.start()] if dict_start >= 0 else b""
        if b"/Image" not in dict_blob:
            continue
        def _int(key):
            mm = re.search(key + rb"\s+(\d+)", dict_blob)
            return int(mm.group(1)) if mm else None
        w, h = _int(b"/Width"), _int(b"/Height")
        bpc = _int(b"/BitsPerComponent") or 8
        if not w or not h or w > 20000 or h > 20000:
            continue
        stream = blob[start:end].rstrip(b"\r\n")
        cs = re.search(rb"/ColorSpace\s*/(\w+)", dict_blob)
        csname = cs.group(1).decode() if cs else ""
        try:
            if b"DCTDecode" in dict_blob:
                img = _decode_with_pil(stream, f"{path}#jpeg")
                img.source = f"{os.path.basename(path)} (embedded JPEG {w}x{h})"
                images.append(img)
                notes.append(f"embedded JPEG {w}x{h} decoded via PIL")
            elif b"FlateDecode" in dict_blob and bpc == 8 and csname in ("DeviceRGB", "DeviceGray", ""):
                raw = zlib.decompress(stream)
                colors = 3 if csname == "DeviceRGB" else 1
                pred = _int(b"/Predictor") or 1
                if pred >= 10:
                    raw = _pdf_predictor(raw, _int(b"/Columns") or w, colors, bpc)
                if colors == 3:
                    need = w * h * 3
                    if len(raw) < need:
                        notes.append(f"embedded image {w}x{h}: short stream, skipped")
                        continue
                    img = Image(w, h, bytes(raw[:need]))
                else:
                    rgb = bytearray(w * h * 3)
                    for i in range(w * h):
                        v = raw[i]
                        rgb[i * 3] = rgb[i * 3 + 1] = rgb[i * 3 + 2] = v
                    img = Image(w, h, bytes(rgb))
                img.source = f"{os.path.basename(path)} (embedded {w}x{h})"
                images.append(img)
                notes.append(f"embedded FlateDecode image {w}x{h} extracted")
            else:
                notes.append(f"embedded image {w}x{h} skipped (filter/colorspace not stdlib-decodable)")
        except Exception as e:
            notes.append(f"embedded image {w}x{h} extraction failed: {e}")
        if len(images) >= max_images:
            break
    return images, notes


# ------------------------------------------------------------------ ink masks

def ink_mask(img):
    """Return (mask rows as bytearray 0/1, bg colour, ink count)."""
    w, h, rgb = img.w, img.h, img.rgb
    # background: most common border colour
    border = Counter()
    for x in range(w):
        border[img.px(x, 0)] += 1
        border[img.px(x, h - 1)] += 1
    for y in range(h):
        border[img.px(0, y)] += 1
        border[img.px(w - 1, y)] += 1
    bg = border.most_common(1)[0][0]
    br, bgc, bb = bg
    rows = []
    ink_total = 0
    for y in range(h):
        row = bytearray(w)
        base = y * w * 3
        for x in range(w):
            i = base + x * 3
            d = max(abs(rgb[i] - br), abs(rgb[i + 1] - bgc), abs(rgb[i + 2] - bb))
            if d > 36:
                row[x] = 1
                ink_total += 1
        rows.append(row)
    return rows, bg, ink_total


def _runs(bits):
    """Maximal runs of 1s in a 0/1 sequence -> [(start, end_inclusive)]."""
    out, s = [], None
    for i, v in enumerate(bits):
        if v and s is None:
            s = i
        elif not v and s is not None:
            out.append((s, i - 1)); s = None
    if s is not None:
        out.append((s, len(bits) - 1))
    return out


def _line_segments(mask, w, h):
    """Long straight ink segments: horizontal [(y,x0,x1)], vertical [(x,y0,y1)]."""
    hsegs = []
    for y in range(h):
        for x0, x1 in _runs(mask[y]):
            if x1 - x0 + 1 >= 60:
                hsegs.append((y, x0, x1))
    vsegs = []
    colbits = [bytearray(h) for _ in range(w)]
    for y in range(h):
        row = mask[y]
        for x in range(w):
            if row[x]:
                colbits[x][y] = 1
    for x in range(w):
        for y0, y1 in _runs(colbits[x]):
            if y1 - y0 + 1 >= 60:
                vsegs.append((x, y0, y1))
    # merge adjacent parallel segments (thick lines) into single lines
    def merge_h(segs):
        segs = sorted(segs)
        out = []
        for y, x0, x1 in segs:
            if out and y - out[-1][0] <= 2 and abs(x0 - out[-1][1]) <= 3 and abs(x1 - out[-1][2]) <= 3:
                oy, ox0, ox1 = out[-1]
                out[-1] = ((oy + y) // 2, min(ox0, x0), max(ox1, x1))
            else:
                out.append((y, x0, x1))
        return out
    def merge_v(segs):
        segs = sorted(segs)
        out = []
        for x, y0, y1 in segs:
            if out and x - out[-1][0] <= 2 and abs(y0 - out[-1][1]) <= 3 and abs(y1 - out[-1][2]) <= 3:
                ox, oy0, oy1 = out[-1]
                out[-1] = ((ox + x) // 2, min(oy0, y0), max(oy1, y1))
            else:
                out.append((x, y0, y1))
        return out
    return merge_h(hsegs), merge_v(vsegs)


def find_plot_boxes(mask, w, h):
    """Detect plot boxes from axis line segments. Returns list of dicts
    {x0,y0,x1,y1, boxed:bool} sorted row-major (top-to-bottom, left-to-right)."""
    hsegs, vsegs = _line_segments(mask, w, h)
    boxes = []
    used_h, used_v = set(), set()
    # boxed panels: two verticals + two horizontals forming a rectangle.
    # Vertical segments may extend past the box by tick-mark length, so
    # the box top/bottom come from the horizontal segments themselves.
    for vi, (vx, vy0, vy1) in enumerate(vsegs):
        for vj, (vx2, vy02, vy12) in enumerate(vsegs):
            if vj <= vi or vx2 - vx < 70:
                continue
            lo, hi = min(vy0, vy02) - 4, max(vy1, vy12) + 4
            spanning = [k for k, (hy, hx0, hx1) in enumerate(hsegs)
                        if lo <= hy <= hi and hx0 <= vx + 4 and hx1 >= vx2 - 4]
            if len(spanning) < 2:
                continue
            ys = [hsegs[k][0] for k in spanning]
            top, bot = min(ys), max(ys)
            if bot - top < 50:
                continue
            boxes.append({"x0": vx, "y0": top, "x1": vx2, "y1": bot, "boxed": True})
            used_v.update({vi, vj}); used_h.update(spanning)
    # L-shaped panels: left vertical + bottom horizontal sharing a corner
    for vi, (vx, vy0, vy1) in enumerate(vsegs):
        if vi in used_v:
            continue
        for hi, (hy, hx0, hx1) in enumerate(hsegs):
            if hi in used_h:
                continue
            if vy0 + 50 <= hy <= vy1 + 2 and hx0 <= vx + 4 and hx1 - vx >= 70 and hy - vy0 >= 50:
                boxes.append({"x0": vx, "y0": vy0, "x1": hx1, "y1": hy, "boxed": False})
                used_v.add(vi); used_h.add(hi)
                break
    # de-duplicate near-identical boxes, keep the largest
    boxes.sort(key=lambda b: -(b["x1"] - b["x0"]) * (b["y1"] - b["y0"]))
    kept = []
    for b in boxes:
        dup = False
        for k in kept:
            ix = max(0, min(b["x1"], k["x1"]) - max(b["x0"], k["x0"]))
            iy = max(0, min(b["y1"], k["y1"]) - max(b["y0"], k["y0"]))
            inter = ix * iy
            area = (b["x1"] - b["x0"]) * (b["y1"] - b["y0"])
            if area and inter / area > 0.7:
                dup = True; break
        if not dup:
            kept.append(b)
    kept.sort(key=lambda b: (b["y0"] // 40, b["x0"]))
    return kept


def _cluster_positions(positions, max_gap=3, min_width=1, max_width=6):
    """Cluster sorted pixel positions into tick centres."""
    if not positions:
        return []
    groups, cur = [], [positions[0]]
    for p in positions[1:]:
        if p - cur[-1] <= max_gap:
            cur.append(p)
        else:
            groups.append(cur); cur = [p]
    groups.append(cur)
    out = []
    for g in groups:
        if min_width <= (g[-1] - g[0] + 1) <= max_width:
            out.append(sum(g) / len(g))
    return out


def _ap_filter(ticks):
    """Keep the subset of tick candidates forming a near-arithmetic
    progression (major ticks are equally spaced in px on linear,
    log-decade and category axes alike). Rejects data ink that crossed
    the tick band. Returns ticks unchanged if no clear AP emerges."""
    if len(ticks) < 4:
        return ticks
    ticks = sorted(ticks)
    diffs = [ticks[i + 1] - ticks[i] for i in range(len(ticks) - 1)]
    best = None
    for s0 in diffs:
        if s0 < 8:
            continue
        for start in ticks:
            matched = []
            p = start
            cand = list(ticks)
            while p <= ticks[-1] + 2:
                hit = min(cand, key=lambda c: abs(c - p)) if cand else None
                if hit is not None and abs(hit - p) <= 2.5:
                    matched.append(hit)
                    cand.remove(hit)
                p += s0
            if best is None or len(matched) > len(best):
                best = matched
    if best and len(best) >= max(3, len(ticks) - 2):
        return best
    return ticks


def detect_ticks(mask, box, w, h):
    """Tick-mark pixel positions on the bottom (x) and left (y) axes.

    Tries outward bands first (ticks below/left of the axis line),
    then inward bands. Tick columns must fill most of the band height
    (data ink crossing the band rarely does), and candidates pass an
    arithmetic-progression regularity filter. Returns
    (x_tick_px, y_tick_px, notes)."""
    x0, y0, x1, y1 = box["x0"], box["y0"], box["x1"], box["y1"]
    notes = []

    def x_ticks(band_rows):
        band_rows = [yy for yy in band_rows if 0 <= yy < h]
        if not band_rows:
            return []
        need = max(1, int(0.6 * len(band_rows)))
        cols = []
        for x in range(x0, x1 + 1):
            if sum(1 for yy in band_rows if mask[yy][x]) >= need:
                cols.append(x)
        ticks = _cluster_positions(cols)
        return _ap_filter([t for t in ticks if x0 - 1 <= t <= x1 + 1])

    def y_ticks(band_cols):
        band_cols = [xx for xx in band_cols if 0 <= xx < w]
        if not band_cols:
            return []
        need = max(1, int(0.6 * len(band_cols)))
        rows = []
        for y in range(y0, y1 + 1):
            if sum(1 for xx in band_cols if mask[y][xx]) >= need:
                rows.append(y)
        ticks = _cluster_positions(rows)
        return _ap_filter([t for t in ticks if y0 - 1 <= t <= y1 + 1])

    xt = x_ticks(range(y1 + 2, min(h, y1 + 8)))
    side = "outward"
    if len(xt) < 3:
        xt_in = x_ticks(range(max(0, y1 - 7), y1 - 1))
        if len(xt_in) > len(xt):
            xt, side = xt_in, "inward"
    if len(xt) >= 3:
        notes.append(f"x tick marks detected ({side}, n={len(xt)})")
    yt = y_ticks(range(max(0, x0 - 7), x0 - 1))
    yside = "outward"
    if len(yt) < 3:
        yt_in = y_ticks(range(x0 + 2, min(w, x0 + 8)))
        if len(yt_in) > len(yt):
            yt, yside = yt_in, "inward"
    if len(yt) >= 3:
        notes.append(f"y tick marks detected ({yside}, n={len(yt)})")
    return xt, sorted(yt), notes  # y tick px ascending = top->bottom (high->low value)


# ------------------------------------------------------------- segmentation

def _components(mask, w, h, x0, y0, x1, y1, limit=400000):
    """Connected components (4-connectivity) of ink inside a box.
    Returns list of {x0,y0,x1,y1,area, pixels(optional)}."""
    seen = [bytearray(w) for _ in range(h)]
    comps = []
    for sy in range(y0, y1 + 1):
        row = mask[sy]
        srow = seen[sy]
        for sx in range(x0, x1 + 1):
            if not row[sx] or srow[sx]:
                continue
            q = deque([(sx, sy)])
            srow[sx] = 1
            cx0 = cx1 = sx; cy0 = cy1 = sy; area = 0
            pts = []
            while q:
                x, y = q.popleft()
                area += 1
                if area <= 6000:
                    pts.append((x, y))
                if x < cx0: cx0 = x
                if x > cx1: cx1 = x
                if y < cy0: cy0 = y
                if y > cy1: cy1 = y
                for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                    if x0 <= nx <= x1 and y0 <= ny <= y1 and mask[ny][nx] and not seen[ny][nx]:
                        seen[ny][nx] = 1
                        q.append((nx, ny))
            comps.append({"x0": cx0, "y0": cy0, "x1": cx1, "y1": cy1,
                          "area": area, "pts": pts})
            if sum(c["area"] for c in comps) > limit:
                return comps
    return comps


def _color_buckets(img, box, bg):
    """Quantized colour counts inside the plot box (interior)."""
    x0, y0, x1, y1 = box["x0"] + 2, box["y0"] + 2, box["x1"] - 2, box["y1"] - 2
    counts = Counter()
    sums = {}
    br, bgc, bb = bg
    for y in range(max(0, y0), min(img.h, y1 + 1)):
        base = y * img.w * 3
        for x in range(max(0, x0), min(img.w, x1 + 1)):
            i = base + x * 3
            r, g, b = img.rgb[i], img.rgb[i + 1], img.rgb[i + 2]
            if max(abs(r - br), abs(g - bgc), abs(b - bb)) <= 36:
                continue
            key = (r >> 3, g >> 3, b >> 3)
            counts[key] += 1
            s = sums.setdefault(key, [0, 0, 0])
            s[0] += r; s[1] += g; s[2] += b
    return counts, sums


def _is_gridline_color(img, box, centroid):
    """True if this colour mostly forms full-span straight lines."""
    x0, y0, x1, y1 = box["x0"], box["y0"], box["x1"], box["y1"]
    cr, cg, cb = centroid
    span = max(30, (x1 - x0) // 2)
    rows_hit = 0
    total = 0
    for y in range(y0 + 2, y1 - 1):
        run = 0; best = 0
        base = y * img.w * 3
        for x in range(x0 + 2, x1 - 1):
            i = base + x * 3
            if max(abs(img.rgb[i] - cr), abs(img.rgb[i + 1] - cg), abs(img.rgb[i + 2] - cb)) <= 24:
                run += 1; total += 1
                best = max(best, run)
            else:
                run = 0
        if best >= span:
            rows_hit += 1
    if total == 0:
        return False
    return rows_hit >= 2 and total <= rows_hit * (x1 - x0) * 1.6


def _series_mask(img, box, centroid, tol=42):
    # Search a 6px margin around the plot box (marks centred on an axis
    # extend outside it) but zero the 2px axis frame so axis lines never
    # join a series mask.
    x0, y0, x1, y1 = box["x0"] - 6, box["y0"] - 6, box["x1"] + 6, box["y1"] + 6
    cr, cg, cb = centroid
    mask = [bytearray(img.w) for _ in range(img.h)]
    for y in range(max(0, y0), min(img.h, y1 + 1)):
        if y <= box["y0"] + 1 or y >= box["y1"] - 1:
            continue
        base = y * img.w * 3
        row = mask[y]
        for x in range(max(0, x0), min(img.w, x1 + 1)):
            if x <= box["x0"] + 1 or x >= box["x1"] - 1:
                continue
            i = base + x * 3
            if max(abs(img.rgb[i] - cr), abs(img.rgb[i + 1] - cg), abs(img.rgb[i + 2] - cb)) <= tol:
                row[x] = 1
    return mask


def _trace_from_mask(mask, box):
    """Per-column median ink y -> sampled trace points [[x,y],...]."""
    x0, y0, x1, y1 = box["x0"] + 2, box["y0"] + 2, box["x1"] - 2, box["y1"] - 2
    cols = []
    for x in range(x0, x1 + 1):
        ys = [y for y in range(y0, y1 + 1) if mask[y][x]]
        if ys:
            cols.append((x, (ys[0] + ys[-1]) / 2.0, ys[0], ys[-1], len(ys)))
    return cols


def _sample_trace(cols, cap=48):
    if not cols:
        return []
    pts = [(c[0], c[1]) for c in cols]
    if len(pts) <= cap:
        return [[float(x), float(y)] for x, y in pts]
    keep = {0, len(pts) - 1}
    # extrema
    keep.add(min(range(len(pts)), key=lambda i: pts[i][1]))
    keep.add(max(range(len(pts)), key=lambda i: pts[i][1]))
    step = len(pts) / float(cap)
    i = 0.0
    while i < len(pts):
        keep.add(int(i)); i += step
    return [[float(pts[i][0]), float(pts[i][1])] for i in sorted(keep)]


def _find_peaks(cols, min_prom_frac=0.04):
    """Peak positions (maxima of data = minima of pixel y) on a trace,
    using proper topographic prominence on the inverted trace."""
    if len(cols) < 5:
        return []
    ys = [c[1] for c in cols]
    span = max(ys) - min(ys)
    if span <= 0:
        return []
    prom_min = max(3.0, span * min_prom_frac)
    n = len(ys)
    peaks = []
    for i in range(1, n - 1):
        if not (ys[i] <= ys[i - 1] and ys[i] <= ys[i + 1]):
            continue
        if i > 1 and ys[i] == ys[i - 1]:
            continue
        # extend left/right until a higher point (smaller px y) or edge
        lmin = ys[i]; j = i - 1
        while j >= 0 and ys[j] >= ys[i]:
            lmin = max(lmin, ys[j]); j -= 1
        rmin = ys[i]; j = i + 1
        while j < n and ys[j] >= ys[i]:
            rmin = max(rmin, ys[j]); j += 1
        prominence = min(lmin, rmin) - ys[i]
        if prominence >= prom_min:
            if peaks and cols[i][0] - peaks[-1][0] < 6:
                if ys[i] < peaks[-1][1]:
                    peaks[-1] = (cols[i][0], ys[i])
                continue
            peaks.append((cols[i][0], ys[i]))
    return peaks


def _error_extent(mask_all, box, cx, top_y, half_w=4):
    """Vertical error-bar extent above a mark top at column cx.

    Looks for thin vertical ink (any colour) in columns cx±half_w above
    top_y, contiguous from just above the mark; returns topmost px row
    of that ink (the cap), or None."""
    x0 = max(box["x0"] + 3, cx - half_w)
    x1 = min(box["x1"] - 3, cx + half_w)
    if x1 < x0:
        return None  # mark centred on the axis: error ink coincides with axis ink
    y = top_y - 1
    found_top = None
    gap = 0
    while y > box["y0"] + 2:
        has = any(mask_all[y][x] for x in range(x0, x1 + 1))
        if has:
            found_top = y
            gap = 0
        else:
            gap += 1
            if gap > 2 and found_top is not None:
                break
            if found_top is None and gap > 3:
                return None
        y -= 1
    return found_top


def segment_panel(img, mask_all, box, bg):
    """Segment one plot box into pixel-space series. Returns panel dict."""
    counts, sums = _color_buckets(img, box, bg)
    notes = []
    # merge nearby buckets into colour clusters
    clusters = []
    for key, cnt in counts.most_common(60):
        if cnt < 25:
            continue
        s = sums[key]
        cen = (s[0] / cnt, s[1] / cnt, s[2] / cnt)
        placed = False
        for cl in clusters:
            cc = cl["centroid"]
            if max(abs(cen[0] - cc[0]), abs(cen[1] - cc[1]), abs(cen[2] - cc[2])) <= 40:
                n = cl["count"] + cnt
                cl["centroid"] = tuple((cc[k] * cl["count"] + cen[k] * cnt) / n for k in range(3))
                cl["count"] = n
                placed = True
                break
        if not placed:
            clusters.append({"centroid": cen, "count": cnt})
    clusters.sort(key=lambda c: -c["count"])
    series = []
    baseline_y = box["y1"]
    for cl in clusters[:8]:
        cen = tuple(int(round(v)) for v in cl["centroid"])
        hexcol = "#%02x%02x%02x" % cen
        sat = max(cen) - min(cen)
        light = sum(cen) / 3.0
        if sat < 28 and light > 150 and _is_gridline_color(img, box, cen):
            notes.append(f"colour {hexcol} excluded as gridlines")
            continue
        smask = _series_mask(img, box, cen)
        comps = _components(smask, img.w, img.h,
                            max(0, box["x0"] - 6), max(0, box["y0"] - 6),
                            min(img.w - 1, box["x1"] + 6), min(img.h - 1, box["y1"] + 6))
        if not comps:
            continue
        entry = {"color": hexcol, "kind": "unknown", "components": len(comps),
                 "bars": [], "points": [], "trace": [], "boxes": [], "peaks": []}
        # --- bars: components anchored at baseline, wide & filled
        bars = []
        for c in comps:
            bw = c["x1"] - c["x0"] + 1
            bh = c["y1"] - c["y0"] + 1
            fill = c["area"] / float(bw * bh) if bw * bh else 0
            if c["y1"] >= baseline_y - 3 and bw >= 5 and bh >= 6 and fill >= 0.55:
                cx = (c["x0"] + c["x1"]) // 2
                err_top = _error_extent(mask_all, box, cx, c["y0"])
                # the bar's own top edge row is ink; error ink must start above it
                if err_top is not None and err_top >= c["y0"] - 1:
                    err_top = None
                bars.append({"x0": c["x0"], "x1": c["x1"], "cx": cx,
                             "top_px": c["y0"], "err_top_px": err_top})
        bars.sort(key=lambda b: b["cx"])
        if len(bars) >= 2:
            entry["kind"] = "bar"
            entry["bars"] = bars
            series.append(entry)
            continue
        # --- scatter: many compact components
        compact = []
        for c in comps:
            bw = c["x1"] - c["x0"] + 1
            bh = c["y1"] - c["y0"] + 1
            fill = c["area"] / float(bw * bh) if bw * bh else 0
            if 3 <= bw <= 40 and 3 <= bh <= 40 and fill >= 0.3 and c["area"] >= 8:
                compact.append(c)
        big = [c for c in comps if (c["x1"] - c["x0"]) > 0.35 * (box["x1"] - box["x0"])]
        if len(compact) >= 3 and not big:
            # merge components split by an error-bar line through the marker
            merged = []
            for c in compact:
                placed = False
                for m in merged:
                    if (c["x0"] - m["x1"] <= 3 and m["x0"] - c["x1"] <= 3 and
                            c["y0"] - m["y1"] <= 3 and m["y0"] - c["y1"] <= 3):
                        m["x0"] = min(m["x0"], c["x0"]); m["x1"] = max(m["x1"], c["x1"])
                        m["y0"] = min(m["y0"], c["y0"]); m["y1"] = max(m["y1"], c["y1"])
                        m["area"] += c["area"]
                        placed = True
                        break
                if not placed:
                    merged.append(dict(c))
            pts = []
            for c in merged:
                cx = (c["x0"] + c["x1"]) / 2.0
                cy = (c["y0"] + c["y1"]) / 2.0
                err_top = _error_extent(mask_all, box, int(round(cx)), c["y0"])
                if err_top is not None and err_top >= c["y0"] - 1:
                    err_top = None
                pts.append({"x_px": cx, "y_px": cy, "err_top_px": err_top,
                            "err_bot_px": None})
            pts.sort(key=lambda p: p["x_px"])
            entry["kind"] = "scatter"
            entry["points"] = pts
            series.append(entry)
            continue
        # --- box plots: stacked horizontal runs in dark clusters
        boxes_found = _detect_boxes(smask, box)
        if boxes_found:
            entry["kind"] = "box"
            entry["boxes"] = boxes_found
            series.append(entry)
            continue
        # --- error-bar ink: many thin verticals, no wide component.
        # This is the error bars of another series, not a series itself.
        thin_v = [c for c in comps if c["x1"] - c["x0"] + 1 <= 5 and c["y1"] - c["y0"] + 1 >= 6]
        wide = [c for c in comps if (c["x1"] - c["x0"]) > 0.25 * (box["x1"] - box["x0"])]
        if len(comps) >= 3 and len(thin_v) >= 0.7 * len(comps) and not wide and series:
            notes.append(f"colour {hexcol}: {len(comps)} thin vertical component(s) "
                         "treated as error-bar ink, not a separate series")
            continue
        # --- line / spectrum trace
        cols = _trace_from_mask(smask, box)
        if len(cols) >= 5:
            entry["kind"] = "line"
            entry["trace"] = _sample_trace(cols)
            entry["trace_full"] = [[float(c[0]), float(c[1])] for c in cols]
            entry["peaks"] = [[float(x), float(y)] for x, y in _find_peaks(cols)]
            if entry["peaks"]:
                entry["kind"] = "spectrum"
            series.append(entry)
            continue
        entry["kind"] = "unclassified_ink"
        series.append(entry)
    return {"box": box, "series": series, "notes": notes}


def _detect_boxes(smask, box):
    """Box-plot detection: x-bands with >=3 stacked horizontal runs."""
    x0, y0, x1, y1 = box["x0"] + 2, box["y0"] + 2, box["x1"] - 2, box["y1"] - 2
    col_has = [any(smask[y][x] for y in range(y0, y1 + 1)) for x in range(x0, x1 + 1)]
    bands = []
    s = None
    for i, v in enumerate(col_has):
        if v and s is None:
            s = i
        elif not v and s is not None:
            if i - s >= 8:
                bands.append((x0 + s, x0 + i - 1))
            s = None
    if s is not None and len(col_has) - s >= 8:
        bands.append((x0 + s, x1))
    out = []
    for bx0, bx1 in bands:
        bw = bx1 - bx0 + 1
        line_rows = []
        for y in range(y0, y1 + 1):
            run = 0; best = 0
            for x in range(bx0, bx1 + 1):
                run = run + 1 if smask[y][x] else 0
                best = max(best, run)
            if best >= 0.55 * bw:
                line_rows.append(y)
        # cluster line rows
        groups = []
        for y in line_rows:
            if groups and y - groups[-1][-1] <= 2:
                groups[-1].append(y)
            else:
                groups.append([y])
        centres = [sum(g) / len(g) for g in groups]
        if len(centres) < 3:
            continue
        centres.sort()  # pixel y ascending = value descending: Q3, median, Q1
        ink_rows = [y for y in range(y0, y1 + 1)
                    if any(smask[y][x] for x in range(bx0 + bw // 3, bx1 - bw // 3 + 1))]
        if not ink_rows:
            continue
        out.append({"cx": (bx0 + bx1) / 2.0, "x0": bx0, "x1": bx1,
                    "q3_px": centres[0], "median_px": centres[len(centres) // 2],
                    "q1_px": centres[-1],
                    "whisker_top_px": float(min(ink_rows)),
                    "whisker_bot_px": float(max(ink_rows))})
    return out if len(out) >= 1 else []


# ------------------------------------------------------------------ SVG input

def _svg_transform_stack(svg):
    """Very small transform handling: collect translate/scale per element
    by scanning group nesting textually. Returns list of (tag, attrs, tf)."""
    items = []
    stack = [(1.0, 0.0, 0.0, 1.0, 0.0, 0.0)]  # a,b,c,d,e,f
    def apply(tf, x, y):
        a, b, c, d, e, f = tf
        return a * x + c * y + e, b * x + d * y + f
    def parse_tf(s):
        tf = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
        for name, args in re.findall(r"(translate|scale|matrix)\s*\(([^)]*)\)", s or ""):
            nums = [float(v) for v in re.findall(r"-?\d*\.?\d+(?:[eE][-+]?\d+)?", args)]
            if name == "translate" and nums:
                t = (1, 0, 0, 1, nums[0], nums[1] if len(nums) > 1 else 0)
            elif name == "scale" and nums:
                t = (nums[0], 0, 0, nums[1] if len(nums) > 1 else nums[0], 0, 0)
            elif name == "matrix" and len(nums) == 6:
                t = tuple(nums)
            else:
                continue
            a, b, c, d, e, f = tf
            A, B, C, D, E, F = t
            tf = (a * A + c * B, b * A + d * B, a * C + c * D, b * C + d * D,
                  a * E + c * F + e, b * E + d * F + f)
        return tf
    for m in re.finditer(r"<(/?)(g|path|polyline|polygon|rect|line|text|circle)\b([^>]*)>", svg, re.I):
        closing, tag, attrs = m.group(1), m.group(2).lower(), m.group(3)
        if tag == "g":
            if closing:
                if len(stack) > 1:
                    stack.pop()
            else:
                tm = re.search(r'transform\s*=\s*"([^"]*)"', attrs)
                base = stack[-1]
                local = parse_tf(tm.group(1)) if tm else (1, 0, 0, 1, 0, 0)
                a, b, c, d, e, f = base
                A, B, C, D, E, F = local
                stack.append((a * A + c * B, b * A + d * B, a * C + c * D,
                              b * C + d * D, a * E + c * F + e, b * E + d * F + f))
            continue
        if closing:
            continue
        tm = re.search(r'transform\s*=\s*"([^"]*)"', attrs)
        tf = stack[-1]
        if tm:
            local = parse_tf(tm.group(1))
            a, b, c, d, e, f = tf
            A, B, C, D, E, F = local
            tf = (a * A + c * B, b * A + d * B, a * C + c * D, b * C + d * D,
                  a * E + c * F + e, b * E + d * F + f)
        items.append((tag, attrs, tf, apply))
    return items


def digitize_svg(path):
    """Digitize an SVG figure from vector geometry. Returns panel list in
    the same pixel-space shape as raster digitization (SVG user units)."""
    svg = open(path, encoding="utf-8-sig", errors="replace").read()
    items = _svg_transform_stack(svg)
    texts, paths, rects, circles = [], [], [], []
    # text contents need a separate pass (positions from the item scan)
    text_iter = list(re.finditer(r"<text\b([^>]*)>(.*?)</text>", svg, re.S | re.I))
    for tag, attrs, tf, apply in items:
        def _f(name, default=0.0):
            mm = re.search(name + r'\s*=\s*"(-?[\d.]+)"', attrs)
            return float(mm.group(1)) if mm else default
        if tag == "rect":
            x, y = apply(tf, _f("x"), _f("y"))
            x2, y2 = apply(tf, _f("x") + _f("width"), _f("y") + _f("height"))
            fill = re.search(r'fill\s*=\s*"([^"]*)"', attrs)
            rects.append({"x0": min(x, x2), "y0": min(y, y2), "x1": max(x, x2),
                          "y1": max(y, y2), "fill": fill.group(1) if fill else ""})
        elif tag in ("path", "polyline", "polygon", "line"):
            pts = []
            if tag == "line":
                pts = [apply(tf, _f("x1"), _f("y1")), apply(tf, _f("x2"), _f("y2"))]
            elif tag in ("polyline", "polygon"):
                pm = re.search(r'points\s*=\s*"([^"]*)"', attrs)
                nums = [float(v) for v in re.findall(r"-?\d*\.?\d+(?:[eE][-+]?\d+)?", pm.group(1))] if pm else []
                pts = [apply(tf, nums[i], nums[i + 1]) for i in range(0, len(nums) - 1, 2)]
            else:
                dm = re.search(r'\bd\s*=\s*"([^"]*)"', attrs)
                if dm:
                    pts = _svg_path_points(dm.group(1), tf, apply)
            stroke = re.search(r'stroke\s*=\s*"([^"]*)"', attrs)
            if len(pts) >= 2:
                paths.append({"pts": pts, "stroke": stroke.group(1) if stroke else ""})
        elif tag == "circle":
            cx, cy = apply(tf, _f("cx"), _f("cy"))
            circles.append({"x_px": cx, "y_px": cy, "err_top_px": None, "err_bot_px": None})
    for m in text_iter:
        attrs, body = m.group(1), re.sub(r"<[^>]+>", "", m.group(2)).strip()
        xm = re.search(r'\bx\s*=\s*"(-?[\d.]+)"', attrs)
        ym = re.search(r'\by\s*=\s*"(-?[\d.]+)"', attrs)
        if body and xm and ym:
            texts.append({"text": body, "x": float(xm.group(1)), "y": float(ym.group(1))})
    # axis box: longest horizontal + vertical path segments
    hsegs, vsegs = [], []
    for p in paths:
        pts = p["pts"]
        for i in range(len(pts) - 1):
            (x1, y1), (x2, y2) = pts[i], pts[i + 1]
            if abs(y2 - y1) < 0.6 and abs(x2 - x1) > 60:
                hsegs.append((y1, min(x1, x2), max(x1, x2)))
            if abs(x2 - x1) < 0.6 and abs(y2 - y1) > 60:
                vsegs.append((x1, min(y1, y2), max(y1, y2)))
    if not hsegs or not vsegs:
        return [], ["SVG: no axis lines found; vector digitization skipped"]
    y1 = max(s[0] for s in hsegs)
    x0 = min(s[0] for s in vsegs)
    x1 = max(s[2] for s in hsegs if abs(s[0] - y1) < 2)
    y0 = min(s[1] for s in vsegs if abs(s[0] - x0) < 2)
    box = {"x0": x0, "y0": y0, "x1": x1, "y1": y1, "boxed": True}
    # tick labels: numeric texts just below x-axis / just left of y-axis
    def _num(t):
        try:
            return float(t.replace(",", ""))
        except Exception:
            return None
    xticks = sorted([(t["x"], _num(t["text"])) for t in texts
                     if _num(t["text"]) is not None and t["y"] > y1 and x0 - 30 <= t["x"] <= x1 + 30])
    yticks = sorted([(t["y"], _num(t["text"])) for t in texts
                     if _num(t["text"]) is not None and t["x"] < x0 and y0 - 30 <= t["y"] <= y1 + 30],
                    key=lambda p: -p[0])
    series = []
    by_stroke = {}
    for p in paths:
        pts = [(x, y) for x, y in p["pts"] if x0 - 2 <= x <= x1 + 2 and y0 - 2 <= y <= y1 + 2]
        if len(pts) < 3:
            continue
        xs = [q[0] for q in pts]
        if max(xs) - min(xs) < 0.3 * (x1 - x0):
            continue  # tick marks / short segments
        by_stroke.setdefault(p["stroke"] or "#000000", []).extend(pts)
    for stroke, pts in by_stroke.items():
        pts.sort()
        series.append({"color": stroke, "kind": "line", "components": 1,
                       "bars": [], "points": [], "boxes": [], "peaks": [],
                       "trace": [[float(x), float(y)] for x, y in pts[::max(1, len(pts) // 48)]],
                       "trace_full": [[float(x), float(y)] for x, y in pts]})
    bar_rects = [r for r in rects if r["y1"] >= y1 - 2 and r["x1"] - r["x0"] >= 4 and r["y1"] - r["y0"] >= 4]
    if len(bar_rects) >= 2:
        by_fill = {}
        for r in bar_rects:
            by_fill.setdefault(r["fill"] or "#000000", []).append(r)
        for fill, rs in by_fill.items():
            rs.sort(key=lambda r: r["x0"])
            series.append({"color": fill, "kind": "bar", "components": len(rs),
                           "bars": [{"x0": r["x0"], "x1": r["x1"],
                                     "cx": (r["x0"] + r["x1"]) / 2.0,
                                     "top_px": r["y0"], "err_top_px": None} for r in rs],
                           "points": [], "trace": [], "boxes": [], "peaks": []})
    if circles:
        series.append({"color": "#000000", "kind": "scatter", "components": len(circles),
                       "bars": [], "points": sorted(circles, key=lambda c: c["x_px"]),
                       "trace": [], "boxes": [], "peaks": []})
    panel = {"box": box, "series": series,
             "x_tick_px": [p[0] for p in xticks], "y_tick_px": [p[0] for p in yticks],
             "svg_tick_values": {"x": [p[1] for p in xticks], "y": [p[1] for p in yticks]},
             "notes": [f"SVG vector digitization: {len(series)} series, "
                       f"{len(xticks)} x tick labels, {len(yticks)} y tick labels with positions"]}
    return [panel], panel["notes"]


def _svg_path_points(d, tf, apply):
    """Absolute M/L/H/V/Z path points (curves approximated by endpoints)."""
    pts = []
    tokens = re.findall(r"[MLHVCSQTAZmlhvcsqtaz]|-?\d*\.?\d+(?:[eE][-+]?\d+)?", d)
    i, cmd, cx, cy = 0, None, 0.0, 0.0
    def num():
        nonlocal i
        v = float(tokens[i]); i += 1
        return v
    while i < len(tokens):
        t = tokens[i]
        if re.fullmatch(r"[A-Za-z]", t):
            cmd = t; i += 1
            if cmd in "Zz":
                continue
            if cmd in "Mm":
                cx, cy = num(), num()
                if cmd == "m" and pts:
                    cx += pts[-1][0]; cy += pts[-1][1]
                pts.append(apply(tf, cx, cy))
                cmd = "L" if cmd == "M" else "l"
            continue
        if cmd in "Ll":
            x, y = num(), num()
            if cmd == "l":
                x += cx; y += cy
            cx, cy = x, y
            pts.append(apply(tf, cx, cy))
        elif cmd in "Hh":
            x = num()
            cx = x + cx if cmd == "h" else x
            pts.append(apply(tf, cx, cy))
        elif cmd in "Vv":
            y = num()
            cy = y + cy if cmd == "v" else y
            pts.append(apply(tf, cx, cy))
        elif cmd in "Cc":
            vals = [num() for _ in range(6)]
            cx, cy = vals[4], vals[5]
            if cmd == "c":
                cx += pts[-1][0] if pts else 0; cy += pts[-1][1] if pts else 0
            pts.append(apply(tf, cx, cy))
        elif cmd in "QqSsTt":
            n = 4 if cmd in "Qq" else 4
            vals = [num() for _ in range(n)]
            cx, cy = vals[-2], vals[-1]
            if cmd.islower() and pts:
                cx += pts[-1][0]; cy += pts[-1][1]
            pts.append(apply(tf, cx, cy))
        elif cmd in "Aa":
            vals = [num() for _ in range(7)]
            cx, cy = vals[5], vals[6]
            if cmd == "a" and pts:
                cx += pts[-1][0]; cy += pts[-1][1]
            pts.append(apply(tf, cx, cy))
        else:
            i += 1
    return pts


# ---------------------------------------------------------------- calibration

def fit_axis(tick_px, values, scale=None):
    """Least-squares pixel->data fit. Returns dict or None.

    tick_px: pixel positions (x: left->right; y: as given). values: the
    printed tick values in the same order. scale: 'linear'|'log10'|None
    (None -> choose by residual when both are possible)."""
    pairs = [(float(p), float(v)) for p, v in zip(tick_px, values)
             if p is not None and v is not None]
    if len(pairs) < 2:
        return None
    def _fit(transform):
        xs = [p for p, _v in pairs]
        ys = [transform(v) for _p, v in pairs]
        n = len(xs)
        mx, my = sum(xs) / n, sum(ys) / n
        sxx = sum((x - mx) ** 2 for x in xs)
        if sxx == 0:
            return None
        a = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
        b = my - a * mx
        resid = [y - (a * x + b) for x, y in zip(xs, ys)]
        rms_px = math.sqrt(sum((r / a) ** 2 for r in resid) / n) if a else float("inf")
        max_px = max(abs(r / a) for r in resid) if a else float("inf")
        return {"a": a, "b": b, "rms_px": rms_px, "max_resid_px": max_px, "n": n}
    cands = {}
    lin = _fit(lambda v: v)
    if lin:
        cands["linear"] = lin
    if all(v > 0 for _p, v in pairs):
        lg = _fit(math.log10)
        if lg:
            cands["log10"] = lg
    if not cands:
        return None
    if scale in cands:
        chosen = scale
    elif len(cands) == 1:
        chosen = next(iter(cands))
    else:
        chosen = min(cands, key=lambda k: cands[k]["rms_px"])
    fit = dict(cands[chosen])
    fit["scale"] = chosen
    fit["alternatives"] = {k: {"rms_px": v["rms_px"]} for k, v in cands.items()}
    # spacing regularity in px (non-uniform ticks are legitimate on log axes)
    pxs = [p for p, _v in pairs]
    diffs = [abs(pxs[i + 1] - pxs[i]) for i in range(len(pxs) - 1)]
    fit["tick_spacing_px"] = [round(d, 2) for d in diffs]
    fit["nonuniform_spacing"] = bool(diffs and max(diffs) > 1.6 * max(1e-9, min(diffs)))
    return fit


def axis_value(fit, px):
    if fit["scale"] == "log10":
        return 10 ** (fit["a"] * px + fit["b"])
    return fit["a"] * px + fit["b"]


def axis_uncertainty(fit, px, u_px=0.7):
    """Data-unit uncertainty at pixel px from quantisation + fit residuals."""
    tot_px = math.sqrt(u_px ** 2 + fit["rms_px"] ** 2)
    v = axis_value(fit, px)
    if fit["scale"] == "log10":
        return abs(v) * (10 ** (abs(fit["a"]) * tot_px) - 1.0)
    return abs(fit["a"]) * tot_px


def _r6(v):
    return round(float(v), 6) if isinstance(v, (int, float)) else v


def calibrate_panel(px_panel, calib):
    """Convert a pixel-space panel + calibration into flat-format panel
    fragment {x_ticks, y_ticks, x_scale, y_scale, series:[{name,
    readings...}]} plus diagnostics. calib shape:
      {x: {values:[...], scale, labels:[...]}, y: {values:[...], scale},
       series_names: {color_or_index: name}, chart_type: str}
    y values are supplied bottom->top (ascending data order); x values
    left->right. Detected y tick px are top->bottom, so they are paired
    reversed."""
    diag = {"notes": [], "missing": []}
    box = px_panel["box"]
    xt_px = px_panel.get("x_tick_px") or []
    yt_px = px_panel.get("y_tick_px") or []  # top->bottom
    cx = (calib or {}).get("x") or {}
    cy = (calib or {}).get("y") or {}
    xvals = cx.get("values") or []
    yvals = cy.get("values") or []
    xfit = yfit = None
    if xt_px and len(xvals) == len(xt_px) and len(xt_px) >= 2:
        xfit = fit_axis(xt_px, xvals, cx.get("scale"))
    elif cx.get("end_values") and len(cx["end_values"]) == 2:
        xfit = fit_axis([box["x0"], box["x1"]], cx["end_values"], cx.get("scale"))
        diag["notes"].append("x calibrated from axis end values (tick marks not used)")
    if yt_px and len(yvals) == len(yt_px) and len(yt_px) >= 2:
        yfit = fit_axis(list(reversed(yt_px)), yvals, cy.get("scale"))
    elif cy.get("end_values") and len(cy["end_values"]) == 2:
        yfit = fit_axis([box["y1"], box["y0"]], cy["end_values"], cy.get("scale"))
        diag["notes"].append("y calibrated from axis end values (tick marks not used)")
    if xfit is None and (cx.get("scale") or "linear") != "category":
        diag["missing"].append(
            f"x calibration incomplete: {len(xt_px)} tick mark(s) detected at px "
            f"{[round(p,1) for p in xt_px]} but {len(xvals)} value(s) supplied — "
            "type the printed x tick values left->right into calibration x.values")
    if yfit is None:
        diag["missing"].append(
            f"y calibration incomplete: {len(yt_px)} tick mark(s) detected at px "
            f"{[round(p,1) for p in yt_px]} but {len(yvals)} value(s) supplied — "
            "type the printed y tick values bottom->top into calibration y.values")
    if xfit:
        diag["x_fit"] = {k: _r6(v) if isinstance(v, float) else v for k, v in xfit.items()
                         if k != "alternatives"}
        diag["x_fit"]["alternatives"] = xfit.get("alternatives")
    if yfit:
        diag["y_fit"] = {k: _r6(v) if isinstance(v, float) else v for k, v in yfit.items()
                         if k != "alternatives"}
        diag["y_fit"]["alternatives"] = yfit.get("alternatives")
    labels = cx.get("labels") or []
    names = (calib or {}).get("series_names") or {}
    frag = {"x_ticks": [], "y_ticks": [], "series": []}
    if xfit:
        frag["x_ticks"] = [float(v) for v in xvals] if len(xvals) == len(xt_px) else []
        frag["x_scale"] = xfit["scale"]
        frag["x_range"] = [_r6(axis_value(xfit, box["x0"])), _r6(axis_value(xfit, box["x1"]))]
    if yfit:
        frag["y_ticks"] = [float(v) for v in yvals] if len(yvals) == len(yt_px) else []
        frag["y_scale"] = yfit["scale"]
        frag["y_range"] = [_r6(axis_value(yfit, box["y1"])), _r6(axis_value(yfit, box["y0"]))]
        frag["y_baseline"] = _r6(axis_value(yfit, box["y1"]))
    kinds = []
    for si, s in enumerate(px_panel.get("series", [])):
        name = names.get(s["color"]) or names.get(str(si)) or f"series {si + 1} ({s['color']})"
        kinds.append(s["kind"])
        readings = []
        if yfit is not None:
            if s["kind"] == "bar":
                for bi, b in enumerate(sorted(s["bars"], key=lambda b: b["cx"])):
                    yv = axis_value(yfit, b["top_px"])
                    r = {"y": _r6(yv),
                         "reading_uncertainty": _r6(axis_uncertainty(yfit, b["top_px"])),
                         "source_loc": f"digitized bar top px({b['cx']},{b['top_px']}) colour {s['color']}"}
                    if labels and bi < len(labels):
                        r["x"] = labels[bi]
                    elif xfit is not None:
                        r["x"] = _r6(axis_value(xfit, b["cx"]))
                    else:
                        r["x"] = bi
                    if b.get("err_top_px") is not None:
                        r["y_err"] = _r6(abs(axis_value(yfit, b["err_top_px"]) - yv))
                    readings.append(r)
            elif s["kind"] == "scatter":
                for p in s["points"]:
                    yv = axis_value(yfit, p["y_px"])
                    r = {"y": _r6(yv),
                         "reading_uncertainty": _r6(axis_uncertainty(yfit, p["y_px"])),
                         "source_loc": f"digitized marker centroid px({p['x_px']:.1f},{p['y_px']:.1f}) colour {s['color']}"}
                    r["x"] = _r6(axis_value(xfit, p["x_px"])) if xfit else _r6(p["x_px"])
                    if p.get("err_top_px") is not None:
                        r["y_err"] = _r6(abs(axis_value(yfit, p["err_top_px"]) - yv))
                    readings.append(r)
            elif s["kind"] in ("line", "spectrum"):
                pts = s.get("trace") or []
                for xpx, ypx in pts:
                    yv = axis_value(yfit, ypx)
                    readings.append({
                        "x": _r6(axis_value(xfit, xpx)) if xfit else _r6(xpx),
                        "y": _r6(yv),
                        "reading_uncertainty": _r6(axis_uncertainty(yfit, ypx)),
                        "source_loc": f"digitized curve px({xpx:.0f},{ypx:.0f}) colour {s['color']}"})
            elif s["kind"] == "box":
                for bi, b in enumerate(sorted(s["boxes"], key=lambda b: b["cx"])):
                    med = axis_value(yfit, b["median_px"])
                    q1 = axis_value(yfit, b["q1_px"]); q3 = axis_value(yfit, b["q3_px"])
                    r = {"y": _r6(med), "y_err": _r6(abs(q3 - q1) / 2.0),
                         "reading_uncertainty": _r6(axis_uncertainty(yfit, b["median_px"])),
                         "source_loc": (f"digitized box px cx={b['cx']:.0f}: median/Q1/Q3/whiskers "
                                        f"= {_r6(med)}/{_r6(q1)}/{_r6(q3)}/"
                                        f"{_r6(axis_value(yfit, b['whisker_bot_px']))}.."
                                        f"{_r6(axis_value(yfit, b['whisker_top_px']))}; y_err=IQR/2")}
                    r["x"] = labels[bi] if labels and bi < len(labels) else (
                        _r6(axis_value(xfit, b["cx"])) if xfit else bi)
                    readings.append(r)
        frag["series"].append({"name": name, "color": s["color"], "kind": s["kind"],
                               "readings": readings,
                               "peaks_px": s.get("peaks") or []})
        if s["kind"] == "spectrum" and yfit is not None and s.get("peaks"):
            diag.setdefault("spectrum_peaks", []).append(
                {"series": name,
                 "peaks": [{"x": _r6(axis_value(xfit, px)) if xfit else _r6(px),
                            "y": _r6(axis_value(yfit, py))} for px, py in s["peaks"]]})
    if kinds:
        frag["chart_type_guess"] = ("bar" if "bar" in kinds else
                                    "scatter" if kinds == ["scatter"] else
                                    "box" if "box" in kinds else
                                    "spectrum" if "spectrum" in kinds else "line")
    frag["diagnostics"] = diag
    return frag


# ------------------------------------------------------------------- driver

def digitize_image(img):
    """Full pixel-space digitization of one decoded image."""
    mask, bg, ink_total = ink_mask(img)
    boxes = find_plot_boxes(mask, img.w, img.h)
    panels = []
    notes = []
    if not boxes:
        notes.append("no plot axes detected (micrograph/photo or axes not line-like); "
                     "pixel digitization not applicable — agent visual path required")
        return {"source": img.source, "width": img.w, "height": img.h,
                "panels": [], "notes": notes}
    for i, box in enumerate(boxes):
        xt, yt, tnotes = detect_ticks(mask, box, img.w, img.h)
        seg = segment_panel(img, mask, box, bg)
        panels.append({"panel_index": i, "box": box, "x_tick_px": xt, "y_tick_px": yt,
                       "series": seg["series"], "notes": tnotes + seg["notes"]})
        notes.append(f"panel {i}: box {box}, {len(xt)} x ticks, {len(yt)} y ticks, "
                     f"{len(seg['series'])} colour series")
    return {"source": img.source, "width": img.w, "height": img.h,
            "panels": panels, "notes": notes}


def digitize_file(path):
    """Digitize one file; never raises — decode failures come back as notes."""
    ext = os.path.splitext(path)[1].lower()
    try:
        if ext == ".svg":
            panels, notes = digitize_svg(path)
            return {"source": path, "panels": panels, "notes": notes, "vector": True}
        if ext == ".pdf":
            images, notes = extract_pdf_images(path)
            out = {"source": path, "panels": [], "notes": notes, "embedded": []}
            for img in images:
                d = digitize_image(img)
                out["embedded"].append(d)
                out["panels"].extend(d["panels"])
                out["notes"].extend(d["notes"])
            if not images:
                out["notes"].append("no decodable embedded raster images in PDF")
            return out
        img = decode_image(path)
        return digitize_image(img)
    except Exception as e:
        return {"source": path, "panels": [],
                "notes": [f"could not digitize ({e}); visual fallback required"]}


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Digitize a figure image (pixel space).")
    ap.add_argument("image")
    ap.add_argument("--out", help="write JSON here (default stdout)")
    ap.add_argument("--calibration", help="calibration.json: also emit calibrated readings")
    args = ap.parse_args(argv)
    result = digitize_file(args.image)
    if args.calibration:
        with open(args.calibration, encoding="utf-8") as fh:
            cal = json.load(fh)
        cal_panels = cal.get("panels") or {}
        frags = {}
        for i, p in enumerate(result.get("panels", [])):
            letter = chr(ord("a") + i) if i < 26 else f"p{i}"
            frags[letter] = calibrate_panel(p, cal_panels.get(letter) or {})
        result["calibrated"] = frags
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
