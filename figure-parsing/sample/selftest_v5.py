#!/usr/bin/env python3
"""v5 self-test: synthetic-chart digitization accuracy.

Generates PNG charts with known ground truth using a stdlib PNG encoder
(filter variety + palette + Adam7 interlace variants), runs the v5
pipeline (digitize -> calibrate -> readings), and asserts digitized
readings match ground truth within the reported uncertainty budget.
Also exercises: lazy-agent auto-calibration from mined tick values,
cross-check vs mined table readings, platform-layout simulation.

Run: python3 sample/selftest_v5.py   (exit 0 = all pass)
"""
import json, math, os, struct, subprocess, sys, tempfile, zlib

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)
sys.path.insert(0, SKILL)
import digitize as D

FAILS = []
def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)

# ------------------------------------------------------------ PNG encoder

def _chunk(typ, data):
    c = struct.pack(">I", len(data)) + typ + data
    return c + struct.pack(">I", zlib.crc32(typ + data) & 0xFFFFFFFF)

def encode_png(w, h, rgb, filter_mode=0, palette=False, interlace=False):
    """rgb: bytes w*h*3. filter_mode: 0 none, 1 sub, 2 up, 4 paeth, 5 mixed."""
    if palette:
        colors = []
        index = {}
        idx = bytearray(w * h)
        for i in range(w * h):
            px = rgb[i * 3:i * 3 + 3]
            if px not in index:
                index[px] = len(colors)
                colors.append(px)
            idx[i] = index[px]
        pal = b"".join(colors)
        raw_rows = [bytes(idx[y * w:(y + 1) * w]) for y in range(h)]
        ihdr = struct.pack(">IIBBBBB", w, h, 8, 3, 0, 0, 1 if interlace else 0)
        bpp = 1
    else:
        raw_rows = [rgb[y * w * 3:(y + 1) * w * 3] for y in range(h)]
        ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 1 if interlace else 0)
        pal = None
        bpp = 3
    def filt(row, prev, f):
        out = bytearray(len(row))
        for i, v in enumerate(row):
            a = row[i - bpp] if i >= bpp else 0
            b = prev[i] if prev else 0
            c = prev[i - bpp] if prev and i >= bpp else 0
            if f == 0: pred = 0
            elif f == 1: pred = a
            elif f == 2: pred = b
            elif f == 3: pred = (a + b) >> 1
            else: pred = D._paeth(a, b, c)
            out[i] = (v - pred) & 0xFF
        return bytes([f]) + bytes(out)
    stream = bytearray()
    if not interlace:
        prev = None
        for y, row in enumerate(raw_rows):
            f = (y % 5) if filter_mode == 5 else filter_mode
            stream += filt(row, prev, f)
            prev = row
    else:
        for x0, y0, dx, dy in D._ADAM7:
            pw = max(0, (w - x0 + dx - 1) // dx)
            ph = max(0, (h - y0 + dy - 1) // dy)
            if pw == 0 or ph == 0:
                continue
            prev = None
            for j in range(ph):
                y = y0 + j * dy
                full = raw_rows[y]
                row = bytearray()
                for i in range(pw):
                    x = x0 + i * dx
                    row += full[x * bpp:(x + 1) * bpp]
                stream += filt(bytes(row), prev, 0)
                prev = bytes(row)
    png = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr)
    if pal:
        png += _chunk(b"PLTE", pal)
    png += _chunk(b"IDAT", zlib.compress(bytes(stream), 6)) + _chunk(b"IEND", b"")
    return png

# ------------------------------------------------------------ chart drawing

class Canvas:
    def __init__(self, w, h, bg=(255, 255, 255)):
        self.w, self.h = w, h
        self.buf = bytearray(bytes(bg) * (w * h))
    def set(self, x, y, c):
        if 0 <= x < self.w and 0 <= y < self.h:
            i = (y * self.w + x) * 3
            self.buf[i:i + 3] = bytes(c)
    def hline(self, x0, x1, y, c, t=1):
        for yy in range(y, y + t):
            for x in range(x0, x1 + 1):
                self.set(x, yy, c)
    def vline(self, x, y0, y1, c, t=1):
        for xx in range(x, x + t):
            for y in range(y0, y1 + 1):
                self.set(xx, y, c)
    def rect(self, x0, y0, x1, y1, c):
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                self.set(x, y, c)
    def disc(self, cx, cy, r, c):
        for y in range(cy - r, cy + r + 1):
            for x in range(cx - r, cx + r + 1):
                if (x - cx) ** 2 + (y - cy) ** 2 <= r * r:
                    self.set(x, y, c)
    def line(self, x0, y0, x1, y1, c, t=2):
        n = max(abs(x1 - x0), abs(y1 - y0), 1)
        for i in range(n + 1):
            x = round(x0 + (x1 - x0) * i / n)
            y = round(y0 + (y1 - y0) * i / n)
            for dy in range(t):
                self.set(x, y + dy, c)

BLACK = (20, 20, 20); BLUE = (31, 119, 180); RED = (214, 39, 40)
GREEN = (44, 160, 44); GRAY = (210, 210, 210)

def axes(cv, box, xticks_px, yticks_px, grid=False):
    x0, y0, x1, y1 = box
    if grid:
        for gx in xticks_px:
            cv.vline(gx, y0, y1, GRAY)
        for gy in yticks_px:
            cv.hline(x0, x1, gy, GRAY)
    cv.vline(x0, y0, y1, BLACK, 2)
    cv.hline(x0, x1, y1, BLACK, 2)
    cv.hline(x0, x1, y0, BLACK, 2)
    cv.vline(x1, y0, y1, BLACK, 2)
    for gx in xticks_px:
        cv.vline(gx, y1, y1 + 6, BLACK, 2)
    for gy in yticks_px:
        cv.hline(x0 - 6, x0, gy, BLACK, 2)

def make_line_chart():
    """y = 20 + 60*sin(x/8) (blue), y = 90 - 0.8x (red); x 0..60, y 0..100."""
    W, H = 900, 620
    box = (110, 60, 850, 540)
    x0, y0, x1, y1 = box
    xt = [x0 + round(i * (x1 - x0) / 6) for i in range(7)]
    yt = [y1 - round(i * (y1 - y0) / 5) for i in range(6)]
    cv = Canvas(W, H)
    axes(cv, box, xt, yt, grid=True)
    def X(v): return x0 + v / 60.0 * (x1 - x0)
    def Y(v): return y1 - v / 100.0 * (y1 - y0)
    prev = None
    for i in range(121):
        x = i * 0.5
        y = 20 + 60 * math.sin(x / 8.0) + 30
        p = (round(X(x)), round(Y(y)))
        if prev: cv.line(prev[0], prev[1], p[0], p[1], BLUE, 2)
        prev = p
    prev = None
    for i in range(61):
        x = float(i)
        y = 90 - 0.8 * x
        p = (round(X(x)), round(Y(y)))
        if prev: cv.line(prev[0], prev[1], p[0], p[1], RED, 2)
        prev = p
    truth = {"blue": lambda x: 50 + 60 * math.sin(x / 8.0),
             "red": lambda x: 90 - 0.8 * x}
    return cv, box, [0, 10, 20, 30, 40, 50, 60], [0, 20, 40, 60, 80, 100], truth

def make_bar_chart():
    """Category bars: means [100,84,63,42], errs [6,5,7,5], y 0..120."""
    W, H = 800, 600
    box = (100, 60, 760, 520)
    x0, y0, x1, y1 = box
    means = [100.0, 84.0, 63.0, 42.0]; errs = [6.0, 5.0, 7.0, 5.0]
    cats = ["0", "1", "5", "10"]
    yt = [y1 - round(i * (y1 - y0) / 6) for i in range(7)]
    cv = Canvas(W, H)
    axes(cv, box, [], yt)
    def Y(v): return y1 - v / 120.0 * (y1 - y0)
    bw, gap = 90, 60
    for i, (m, e) in enumerate(zip(means, errs)):
        bx = x0 + 60 + i * (bw + gap)
        cv.rect(bx, round(Y(m)), bx + bw, y1 - 1, BLUE)
        cx = bx + bw // 2
        cv.vline(cx, round(Y(m + e)), round(Y(m - e)), BLACK, 2)
        cv.hline(cx - 12, cx + 12, round(Y(m + e)), BLACK, 2)
        cv.hline(cx - 12, cx + 12, round(Y(m - e)), BLACK, 2)
    return cv, box, cats, [0, 20, 40, 60, 80, 100, 120], means, errs

def make_scatter_chart():
    """Scatter y = 2x + 5 + noise-free offsets, x 0..10, y 0..30, err ±1.5."""
    W, H = 760, 560
    box = (90, 50, 720, 490)
    x0, y0, x1, y1 = box
    xt = [x0 + round(i * (x1 - x0) / 5) for i in range(6)]
    yt = [y1 - round(i * (y1 - y0) / 6) for i in range(7)]
    cv = Canvas(W, H)
    axes(cv, box, xt, yt)
    def X(v): return x0 + v / 10.0 * (x1 - x0)
    def Y(v): return y1 - v / 30.0 * (y1 - y0)
    pts = []
    for i in range(11):
        x = float(i); y = 2 * x + 5 + (1.0 if i % 2 else -1.0)
        pts.append((x, y))
        cx, cy = round(X(x)), round(Y(y))
        cv.vline(cx, round(Y(y + 1.5)), round(Y(y - 1.5)), BLACK, 2)
        cv.disc(cx, cy, 5, GREEN)
    return cv, box, [0, 2, 4, 6, 8, 10], [0, 5, 10, 15, 20, 25, 30], pts

def make_log_spectrum():
    """Log-y spectrum: peaks at x=300 (h=800) and x=520 (h=120); x 200..700 nm, y 1..1000 log."""
    W, H = 880, 600
    box = (110, 60, 840, 520)
    x0, y0, x1, y1 = box
    xt = [x0 + round(i * (x1 - x0) / 5) for i in range(6)]
    yt = [y1 - round(i * (y1 - y0) / 3) for i in range(4)]  # decades 1,10,100,1000
    cv = Canvas(W, H)
    axes(cv, box, xt, yt)
    def X(v): return x0 + (v - 200) / 500.0 * (x1 - x0)
    def Y(v): return y1 - math.log10(max(v, 1.0)) / 3.0 * (y1 - y0)
    def f(x):
        return 3 + 797 * math.exp(-((x - 300) ** 2) / (2 * 12 ** 2)) + \
               117 * math.exp(-((x - 520) ** 2) / (2 * 18 ** 2))
    prev = None
    for i in range(501):
        x = 200 + i
        p = (round(X(x)), round(Y(f(x))))
        if prev: cv.line(prev[0], prev[1], p[0], p[1], RED, 2)
        prev = p
    return cv, box, [200, 300, 400, 500, 600, 700], [1, 10, 100, 1000], f

def make_two_panel():
    W, H = 1000, 520
    cv = Canvas(W, H)
    boxes = [(90, 60, 470, 460), (560, 60, 950, 460)]
    truths = []
    for bi, box in enumerate(boxes):
        x0, y0, x1, y1 = box
        xt = [x0 + round(i * (x1 - x0) / 4) for i in range(5)]
        yt = [y1 - round(i * (y1 - y0) / 4) for i in range(5)]
        axes(cv, box, xt, yt)
        def X(v, x0=x0, x1=x1): return x0 + v / 40.0 * (x1 - x0)
        def Y(v, y0=y0, y1=y1): return y1 - v / 50.0 * (y1 - y0)
        fn = (lambda x: 10 + x) if bi == 0 else (lambda x: 45 - 0.9 * x)
        prev = None
        for i in range(81):
            x = i * 0.5
            p = (round(X(x)), round(Y(fn(x))))
            if prev: cv.line(prev[0], prev[1], p[0], p[1], BLUE if bi == 0 else RED, 2)
            prev = p
        truths.append(fn)
    return cv, boxes, [0, 10, 20, 30, 40], [0, 12.5, 25, 37.5, 50], truths

# ------------------------------------------------------------ test helpers

def run_pipeline(png_bytes, calib, tmp, name):
    path = os.path.join(tmp, name)
    with open(path, "wb") as fh:
        fh.write(png_bytes)
    result = D.digitize_file(path)
    frags = []
    for i, panel in enumerate(result["panels"]):
        cal = calib[i] if isinstance(calib, list) else calib
        frags.append(D.calibrate_panel(panel, cal))
    return result, frags

def series_by_color(frag, hexcol):
    for s in frag["series"]:
        if s["color"].lower() == hexcol.lower():
            return s
    return None

def main():
    tmp = tempfile.mkdtemp(prefix="fp-v5-")
    print(f"workdir {tmp}")

    # ---- PNG decoder variants (filters, palette, interlace)
    cv, box, xv, yv, truth = make_line_chart()
    for mode, kw in [("filter-none", {}), ("filter-sub", {"filter_mode": 1}),
                     ("filter-paeth", {"filter_mode": 4}), ("filter-mixed", {"filter_mode": 5}),
                     ("palette", {"palette": True}), ("interlaced", {"interlace": True})]:
        png = encode_png(cv.w, cv.h, bytes(cv.buf), **kw)
        img = D.decode_png(png)
        same = bytes(img.rgb) == bytes(cv.buf)
        check(same, f"PNG decoder round-trip: {mode}")

    # ---- line chart digitization accuracy
    png = encode_png(cv.w, cv.h, bytes(cv.buf), filter_mode=5)
    calib = {"x": {"values": xv}, "y": {"values": yv},
             "series_names": {"#1f77b4": "sinusoid", "#d62728": "decay"}}
    result, frags = run_pipeline(png, calib, tmp, "line.png")
    check(len(result["panels"]) == 1, "line chart: one panel detected")
    p0 = result["panels"][0]
    check(len(p0["x_tick_px"]) == 7, f"line chart: 7 x ticks detected (got {len(p0['x_tick_px'])})")
    check(len(p0["y_tick_px"]) == 6, f"line chart: 6 y ticks detected (got {len(p0['y_tick_px'])})")
    frag = frags[0]
    check(frag["diagnostics"].get("y_fit", {}).get("scale") == "linear", "line chart: y scale linear")
    for hexcol, key in (("#1f77b4", "blue"), ("#d62728", "red")):
        s = series_by_color(frag, hexcol)
        check(s is not None and len(s["readings"]) >= 10,
              f"line chart: series {key} digitized ({0 if not s else len(s['readings'])} readings)")
        if s:
            errs = [abs(r["y"] - truth[key](r["x"])) for r in s["readings"]]
            tol_ok = all(e <= max(2.5 * r["reading_uncertainty"], 1.2)
                         for e, r in zip(errs, s["readings"]))
            check(tol_ok, f"line chart: {key} readings within tolerance (max err {max(errs):.3f})")
            check(all("digitized" in r["source_loc"] for r in s["readings"]),
                  f"line chart: {key} readings carry pixel anchors")

    # ---- bar chart with error bars (category x)
    cvb, _b, cats, yvb, means, errs_true = make_bar_chart()
    png = encode_png(cvb.w, cvb.h, bytes(cvb.buf), palette=True)
    calib = {"x": {"scale": "category", "labels": cats}, "y": {"values": yvb},
             "series_names": {"#1f77b4": "viability"}}
    result, frags = run_pipeline(png, calib, tmp, "bar.png")
    frag = frags[0]
    s = series_by_color(frag, "#1f77b4")
    check(s is not None and s["kind"] == "bar", "bar chart: bar series detected")
    if s:
        check(len(s["readings"]) == 4, f"bar chart: 4 bars (got {len(s['readings'])})")
        ok = all(abs(r["y"] - m) <= max(2.5 * r["reading_uncertainty"], 1.5)
                 for r, m in zip(s["readings"], means))
        check(ok, "bar chart: bar tops within tolerance of true means")
        eok = all(r.get("y_err") is not None and abs(r["y_err"] - e) <= 1.8
                  for r, e in zip(s["readings"], errs_true))
        check(eok, "bar chart: error-bar half-lengths recovered")
        check([r["x"] for r in s["readings"]] == cats, "bar chart: category labels bound in order")

    # ---- scatter with error bars
    cvs, _b, xvs, yvs, pts = make_scatter_chart()
    png = encode_png(cvs.w, cvs.h, bytes(cvs.buf), interlace=True)
    calib = {"x": {"values": xvs}, "y": {"values": yvs}}
    result, frags = run_pipeline(png, calib, tmp, "scatter.png")
    frag = frags[0]
    s = series_by_color(frag, "#2ca02c")
    check(s is not None and s["kind"] == "scatter", "scatter: scatter series detected")
    if s:
        check(len(s["readings"]) == len(pts), f"scatter: {len(pts)} points (got {len(s['readings'])})")
        ok = all(abs(r["y"] - y) <= 1.0 and abs(r["x"] - x) <= 0.35
                 for r, (x, y) in zip(s["readings"], pts))
        check(ok, "scatter: centroids within tolerance")
        # points at x=0 and x=10 sit on the axes: their error ink coincides
        # with the axis lines and is pixel-indistinguishable — err may be
        # None there (honest degrade, documented in digitize.py).
        eok = all(r.get("y_err") is not None and abs(r["y_err"] - 1.5) <= 0.6
                  for r in s["readings"][1:-1])
        check(eok, "scatter: error bars recovered (±1.5, off-axis points)")

    # ---- log-y spectrum + peak detection
    cvl, _b, xvl, yvl, f = make_log_spectrum()
    png = encode_png(cvl.w, cvl.h, bytes(cvl.buf))
    calib = {"x": {"values": xvl}, "y": {"values": yvl}}  # scale auto-detected
    result, frags = run_pipeline(png, calib, tmp, "spectrum.png")
    frag = frags[0]
    check(frag["diagnostics"].get("y_fit", {}).get("scale") == "log10",
          "spectrum: log10 y-scale auto-detected from tick values")
    s = series_by_color(frag, "#d62728")
    check(s is not None and len(s["readings"]) >= 10, "spectrum: trace digitized")
    peaks = (frag["diagnostics"].get("spectrum_peaks") or [{}])[0].get("peaks", [])
    check(len(peaks) == 2, f"spectrum: 2 peaks found (got {len(peaks)})")
    if len(peaks) == 2:
        check(abs(peaks[0]["x"] - 300) <= 6 and abs(peaks[0]["y"] - 800) <= 90,
              f"spectrum: peak1 at ({peaks[0]['x']}, {peaks[0]['y']}) ≈ (300, 800)")
        check(abs(peaks[1]["x"] - 520) <= 8 and abs(peaks[1]["y"] - 120) <= 25,
              f"spectrum: peak2 at ({peaks[1]['x']}, {peaks[1]['y']}) ≈ (520, 120)")

    # ---- two-panel figure
    cv2, _boxes, xv2, yv2, truths = make_two_panel()
    png = encode_png(cv2.w, cv2.h, bytes(cv2.buf))
    calib = {"x": {"values": xv2}, "y": {"values": yv2}}
    result, frags = run_pipeline(png, calib, tmp, "two-panel.png")
    check(len(result["panels"]) == 2, f"two-panel: 2 panels detected (got {len(result['panels'])})")
    for i, fn in enumerate(truths):
        s = frags[i]["series"][0] if frags[i]["series"] else None
        ok = bool(s) and all(abs(r["y"] - fn(r["x"])) <= max(2.5 * r["reading_uncertainty"], 1.2)
                             for r in s["readings"])
        check(ok, f"two-panel: panel {i} readings within tolerance")

    # ---- missing calibration names the exact gap
    frag_nc = D.calibrate_panel(result["panels"][0], {"x": {}, "y": {}})
    check(any("y calibration incomplete" in m for m in frag_nc["diagnostics"]["missing"]),
          "no-calibration: MISSING names the y tick values needed")

    # ---- end-to-end via parse_figure driver (auto -> calibrate -> build)
    case_dir = os.path.join(tmp, "case")
    os.makedirs(os.path.join(case_dir, "input"), exist_ok=True)
    with open(os.path.join(case_dir, "input", "fig1.png"), "wb") as fh:
        fh.write(encode_png(cv.w, cv.h, bytes(cv.buf), filter_mode=5))
    with open(os.path.join(case_dir, "input", "task.md"), "w") as fh:
        fh.write("Figure 1. Two kinetic curves. Values are mean ± SD, n = 4.\n"
                 "What is the sinusoid value at x = 30?\n")
    case = {"case_id": "v5-e2e",
            "output_contract": ["figure_id", "panels", "readings", "derived",
                                "answers", "sources", "uncertainty_statement"]}
    with open(os.path.join(case_dir, "input", "case.json"), "w") as fh:
        json.dump(case, fh)
    work = os.path.join(case_dir, "work"); out = os.path.join(case_dir, "out")
    driver = os.path.join(SKILL, "parse_figure.py")
    r = subprocess.run([sys.executable, driver, "--auto",
                        "--input-dir", os.path.join(case_dir, "input"),
                        "--work", work, "--out", out],
                       capture_output=True, text=True)
    check(os.path.isfile(os.path.join(work, "calibration.json")),
          "e2e: --auto wrote calibration.json")
    check(os.path.isfile(os.path.join(work, "digitize.json")),
          "e2e: --auto wrote digitize.json")
    # simulate the agent: fill tick values + names + labels + answer
    cal_path = os.path.join(work, "calibration.json")
    cal = json.load(open(cal_path))
    p = cal["panels"]["a"]
    p["x"]["values"] = [0, 10, 20, 30, 40, 50, 60]
    p["y"]["values"] = [0, 20, 40, 60, 80, 100]
    p["x_label"] = "Time"; p["x_unit"] = "min"
    p["y_label"] = "Signal"; p["y_unit"] = "AU"
    p["chart_type"] = "line"
    p["series_names"] = {"#1f77b4": "sinusoid", "#d62728": "decay"}
    cal["calibration_verified"] = True
    json.dump(cal, open(cal_path, "w"), indent=2)
    ans_path = os.path.join(work, "answers.json")
    ans = json.load(open(ans_path))
    ans["auto_verified"] = True
    for q in ans.get("answers", {}):
        ans["answers"][q] = {"answer": "digitized sinusoid value at x=30 (see readings)",
                             "strength": "directly_readable",
                             "evidence": [{"panel": "a", "series": "sinusoid", "x": 30}]}
    json.dump(ans, open(ans_path, "w"), indent=2)
    r = subprocess.run([sys.executable, driver, "--build",
                        "--input-dir", os.path.join(case_dir, "input"),
                        "--work", work, "--out", out],
                       capture_output=True, text=True)
    res = json.load(open(os.path.join(out, "result.json")))
    readings = res.get("readings") or []
    check(len(readings) >= 20, f"e2e: digitized readings in result ({len(readings)})")
    near30 = [r0 for r0 in readings if r0.get("series") == "sinusoid"
              and isinstance(r0.get("x"), (int, float)) and abs(r0["x"] - 30) < 2]
    check(bool(near30) and abs(near30[0]["y"] - truth["blue"](near30[0]["x"])) <= 2.0,
          "e2e: sinusoid reading near x=30 matches ground truth at its x")
    check(res.get("status") in ("ok", "partial"), f"e2e: status honest ({res.get('status')})")
    check(os.path.isfile(os.path.join(out, "digitization.json")),
          "e2e: digitization.json evidence artifact written")

    # ---- platform-layout simulation (skill copied elsewhere, foreign cwd)
    sim = os.path.join(tmp, "sim")
    os.makedirs(os.path.join(sim, "skills", "weekly-skill"), exist_ok=True)
    for fn in ("parse_figure.py", "digitize.py", "validate_figure_record.py"):
        with open(os.path.join(SKILL, fn), "rb") as fh:
            data = fh.read()
        with open(os.path.join(sim, "skills", "weekly-skill", fn), "wb") as fh:
            fh.write(data)
    r = subprocess.run([sys.executable,
                        os.path.join(sim, "skills", "weekly-skill", "parse_figure.py"),
                        "--auto", "--input-dir", os.path.join(case_dir, "input"),
                        "--work", os.path.join(sim, "work"), "--out", os.path.join(sim, "out")],
                       capture_output=True, text=True, cwd=sim)
    check(os.path.isfile(os.path.join(sim, "out", "result.json")),
          "platform-layout sim: driver runs from copied skill dir, foreign cwd")

    # ---- regression: v4 worked example unchanged
    r = subprocess.run([sys.executable, driver, "--build",
                        "--case", os.path.join(SKILL, "sample", "case.json"),
                        "--answers", os.path.join(SKILL, "sample", "answers-flat.json"),
                        "--out", os.path.join(tmp, "regression-out")],
                       capture_output=True, text=True)
    check("SELF_CHECK: PASS" in r.stdout, "regression: v4 worked example SELF_CHECK PASS")
    check("status=ok" in r.stdout, "regression: v4 worked example status=ok")

    print(f"\n{'ALL PASS' if not FAILS else str(len(FAILS)) + ' FAILURES'}")
    return 1 if FAILS else 0

if __name__ == "__main__":
    sys.exit(main())
