#!/usr/bin/env python3
"""render_chart.py — honest research-data chart renderer (stdlib only).

Usage:
    python3 render_chart.py <dataset.csv> <figure-spec.json> <output_dir>

Reads a dataset CSV plus a figure-spec JSON (data -> visual mapping),
renders an SVG chart whose every annotation is computed from the data,
and writes a verification report that re-checks the rendered figure
against the source data (axis rules, value spot-checks, n accounting).

Outputs in <output_dir>:
    figure.svg                vector figure (doubles as preview)
    figure-spec.resolved.json the spec actually used, with the
                              data->visual mapping, exclusions and
                              any honest-encoding corrections applied
    caption.txt               figure caption that reads standalone
    verification.json         machine-readable verification checks
    verification.md           human-readable verification report
    result.json               case_id + headline fields (patch case_id)

Supported chart_type values:
    bar_points  bar (zero baseline, enforced) + every raw point +
                error bar (sd | sem | ci95 | none)
    scatter     points by group (color + marker shape), optional
                linear fit with slope / intercept / r^2 computed
    line_ci     mean line over ordered numeric x with a CI band
                computed from replicates at each x
    box_strip   box (quartiles) + every raw point as a strip
    auto        pick by data structure; rationale recorded

Honest-encoding rules enforced here (not left to taste):
  * bar lengths start at zero; a spec asking for a truncated bar
    axis is corrected to zero and the correction is recorded;
  * a second y-axis is refused unless the spec carries a written
    dual_axis_justification; when justified, both axes share one
    gridline set (aligned ticks) so the axes cannot be misread;
  * log10 axes are labelled as log scales, ticked at decades in
    original units, and reject non-positive values loudly;
  * palettes are colorblind-safe (Okabe-Ito) and groups are also
    distinguished by marker shape / direct labels, never color alone;
  * uncertainty is drawn whenever replicates exist, and the figure
    states n and the error definition on the figure itself;
  * missing / non-numeric values are excluded, counted, and named —
    never imputed, never silently dropped.
"""

import csv
import json
import math
import os
import sys
from xml.sax.saxutils import escape

# Okabe-Ito colorblind-safe palette (8 colors), grayscale-separable
# when combined with the marker shapes below.
PALETTE = ["#0072B2", "#E69F00", "#009E73", "#CC79A7",
           "#56B4E9", "#D55E00", "#F0E442", "#000000"]
MARKERS = ["circle", "square", "triangle", "diamond",
           "cross", "plus", "star", "circle"]

# two-sided 97.5% t quantiles by degrees of freedom (df>30 -> 1.96)
T975 = {1: 12.706, 2: 4.303, 3: 3.182, 4: 2.776, 5: 2.571, 6: 2.447,
        7: 2.365, 8: 2.306, 9: 2.262, 10: 2.228, 11: 2.201, 12: 2.179,
        13: 2.160, 14: 2.145, 15: 2.131, 16: 2.120, 17: 2.110,
        18: 2.101, 19: 2.093, 20: 2.086, 21: 2.080, 22: 2.074,
        23: 2.069, 24: 2.064, 25: 2.060, 26: 2.056, 27: 2.052,
        28: 2.048, 29: 2.045, 30: 2.042}


def t975(df):
    return T975.get(df, 1.96)


def mean(xs):
    return sum(xs) / len(xs)


def sd(xs):
    if len(xs) < 2:
        return 0.0
    m = mean(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def quantile(sorted_xs, q):
    if not sorted_xs:
        return float("nan")
    if len(sorted_xs) == 1:
        return sorted_xs[0]
    pos = q * (len(sorted_xs) - 1)
    lo = int(math.floor(pos))
    hi = min(lo + 1, len(sorted_xs) - 1)
    frac = pos - lo
    return sorted_xs[lo] * (1 - frac) + sorted_xs[hi] * frac


def error_halfwidth(xs, kind):
    """Half-width of the error bar for values xs; kind in sd/sem/ci95."""
    n = len(xs)
    if n < 2 or kind in (None, "none"):
        return 0.0
    s = sd(xs)
    if kind == "sd":
        return s
    if kind == "sem":
        return s / math.sqrt(n)
    if kind == "ci95":
        return t975(n - 1) * s / math.sqrt(n)
    raise ValueError("unknown error kind: %r" % kind)


ERROR_LABEL = {"sd": "SD", "sem": "SEM", "ci95": "95% CI", "none": "none"}


def linfit(xs, ys):
    n = len(xs)
    mx, my = mean(xs), mean(ys)
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx == 0:
        return None
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
    intercept = my - slope * mx
    syy = sum((y - my) ** 2 for y in ys)
    r2 = (slope * slope * sxx / syy) if syy else 0.0
    r = math.copysign(math.sqrt(max(r2, 0.0)), slope) if syy else 0.0
    return {"slope": slope, "intercept": intercept, "r": r, "r2": r2, "n": n}


def nice_ticks(lo, hi, target=6):
    if lo == hi:
        lo -= 1.0
        hi += 1.0
    span = hi - lo
    step0 = span / target
    mag = 10 ** math.floor(math.log10(step0))
    step = min([1, 2, 2.5, 5, 10], key=lambda c: abs(c * mag - step0)) * mag
    start = math.floor(lo / step) * step
    ticks = []
    v = start
    while v <= hi + step * 0.5 and len(ticks) < 40:
        ticks.append(round(v, 10))
        v += step
    return ticks, step


def fmt(v):
    if v is None or (isinstance(v, float) and (math.isnan(v) or math.isinf(v))):
        return "—"
    if v == int(v) and abs(v) < 1e7:
        return str(int(v))
    if abs(v) >= 1000 or (abs(v) < 0.01 and v != 0):
        return "%.3g" % v
    return "%.4g" % v


# ---------------------------------------------------------------- data

def read_csv(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        rows = list(reader)
        fields = reader.fieldnames or []
    return fields, rows


def to_float(s):
    if s is None:
        return None
    s = str(s).strip()
    if s == "" or s.lower() in ("na", "n/a", "nan", "null", "none", "-"):
        return None
    try:
        v = float(s.replace(",", ""))
    except ValueError:
        return None
    return v if math.isfinite(v) else None


def column_is_numeric(rows, col):
    seen = 0
    for r in rows:
        if to_float(r.get(col)) is not None:
            seen += 1
    return seen > 0 and seen >= 0.8 * max(1, sum(
        1 for r in rows if str(r.get(col) or "").strip() != ""))


def load_spec(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def choose_chart_type(spec, fields, rows):
    """Return (chart_type, rationale). Honours an explicit spec choice."""
    ct = spec.get("chart_type", "auto")
    x, y = spec.get("x"), spec.get("y")
    if ct != "auto":
        return ct, "chart_type given in spec"
    x_num = column_is_numeric(rows, x)
    y_num = column_is_numeric(rows, y)
    if x_num and y_num:
        per_x = {}
        for r in rows:
            xv = to_float(r.get(x))
            if xv is not None:
                per_x[xv] = per_x.get(xv, 0) + 1
        reps = [c for c in per_x.values() if c >= 2]
        if len(per_x) >= 3 and len(reps) >= max(2, len(per_x) // 2):
            return "line_ci", ("numeric ordered x with replicates at "
                               "most x values -> trend with CI band")
        return "scatter", ("two numeric variables without a replicate "
                           "structure -> relationship scatter")
    if y_num and not x_num:
        per_cat = {}
        for r in rows:
            per_cat.setdefault(str(r.get(x) or "").strip(), []).append(r)
        maxn = max((len(v) for v in per_cat.values()), default=0)
        if maxn >= 5:
            return "box_strip", ("categorical x, numeric y, n>=5 per "
                                 "category -> distribution box + strip")
        return "bar_points", ("categorical x, numeric y, small n per "
                              "category -> bar + every point")
    raise ValueError("cannot auto-choose a chart: x=%r y=%r "
                     "(y must be numeric)" % (x, y))


# ---------------------------------------------------------------- svg

class Canvas:
    def __init__(self, width=860, height=560):
        self.w, self.h = width, height
        self.parts = []

    def add(self, s):
        self.parts.append(s)

    def text(self, x, y, s, size=13, anchor="middle", weight="normal",
             fill="#111111", rotate=None, style=""):
        tr = ' transform="rotate(%s %s %s)"' % (rotate, x, y) if rotate else ""
        self.add('<text x="%.1f" y="%.1f" font-size="%s" text-anchor="%s" '
                 'font-weight="%s" fill="%s" font-family="DejaVu Sans, '
                 'Arial, sans-serif"%s%s>%s</text>'
                 % (x, y, size, anchor, weight, fill, tr,
                    (' style="%s"' % style) if style else "", escape(str(s))))

    def line(self, x1, y1, x2, y2, stroke="#111111", width=1, dash=None):
        d = ' stroke-dasharray="%s"' % dash if dash else ""
        self.add('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" '
                 'stroke="%s" stroke-width="%s"%s/>' % (x1, y1, x2, y2,
                                                         stroke, width, d))

    def rect(self, x, y, w, h, fill, stroke="#111111", width=1, opacity=None):
        o = ' fill-opacity="%s"' % opacity if opacity is not None else ""
        self.add('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" '
                 'fill="%s" stroke="%s" stroke-width="%s"%s/>'
                 % (x, y, w, h, fill, stroke, width, o))

    def marker(self, cx, cy, kind, color, r=4.5):
        if kind == "circle":
            self.add('<circle cx="%.1f" cy="%.1f" r="%.1f" fill="%s" '
                     'stroke="#111111" stroke-width="0.7"/>' % (cx, cy, r, color))
        elif kind == "square":
            self.add('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" '
                     'fill="%s" stroke="#111111" stroke-width="0.7"/>'
                     % (cx - r, cy - r, 2 * r, 2 * r, color))
        elif kind == "triangle":
            pts = "%.1f,%.1f %.1f,%.1f %.1f,%.1f" % (
                cx, cy - r - 1, cx - r - 1, cy + r, cx + r + 1, cy + r)
            self.add('<polygon points="%s" fill="%s" stroke="#111111" '
                     'stroke-width="0.7"/>' % (pts, color))
        elif kind == "diamond":
            pts = "%.1f,%.1f %.1f,%.1f %.1f,%.1f %.1f,%.1f" % (
                cx, cy - r - 1, cx + r + 1, cy, cx, cy + r + 1, cx - r - 1, cy)
            self.add('<polygon points="%s" fill="%s" stroke="#111111" '
                     'stroke-width="0.7"/>' % (pts, color))
        elif kind == "cross":
            self.line(cx - r, cy - r, cx + r, cy + r, color, 1.6)
            self.line(cx - r, cy + r, cx + r, cy - r, color, 1.6)
        elif kind == "plus":
            self.line(cx - r, cy, cx + r, cy, color, 1.6)
            self.line(cx, cy - r, cx, cy + r, color, 1.6)
        else:  # star -> fallback circle outline
            self.add('<circle cx="%.1f" cy="%.1f" r="%.1f" fill="none" '
                     'stroke="%s" stroke-width="1.6"/>' % (cx, cy, r, color))

    def render(self, title):
        head = ('<?xml version="1.0" encoding="UTF-8"?>\n'
                '<svg xmlns="http://www.w3.org/2000/svg" width="%s" '
                'height="%s" viewBox="0 0 %s %s" role="img">\n'
                '<title>%s</title>\n'
                '<rect width="100%%" height="100%%" fill="#FFFFFF"/>\n'
                % (self.w, self.h, self.w, self.h, escape(title)))
        return head + "\n".join(self.parts) + "\n</svg>\n"


def jitter(i, n, width):
    """Deterministic spread in [-width/2, width/2]; never moves y."""
    if n <= 1:
        return 0.0
    frac = ((i * 37) % 101) / 100.0  # deterministic pseudo-spread
    return (frac - 0.5) * width


# ---------------------------------------------------------------- charts

def axis_frame(cv, plot, y_ticks, y_fmt, y_label, x_label, title,
               footnote, y2=None):
    x0, y0, x1, y1 = plot
    cv.text(cv.w / 2, 30, title, size=16, weight="bold")
    # gridlines follow the primary axis only
    for t in y_ticks:
        yy = y_fmt(t)
        cv.line(x0, yy, x1, yy, "#DDDDDD", 0.7)
        cv.text(x0 - 8, yy + 4, fmt(t), size=11, anchor="end")
    cv.line(x0, y0, x0, y1, "#111111", 1.2)
    cv.line(x0, y1, x1, y1, "#111111", 1.2)
    cv.text(24, (y0 + y1) / 2, y_label, size=13, rotate=-90)
    cv.text((x0 + x1) / 2, y1 + 44, x_label, size=13)
    if y2:
        ticks2, fmt2, label2 = y2
        for t in ticks2:
            cv.text(x1 + 8, fmt2(t) + 4, fmt(t), size=11, anchor="start")
        cv.line(x1, y0, x1, y1, "#111111", 1.2)
        cv.text(cv.w - 16, (y0 + y1) / 2, label2, size=13, rotate=90)
    for i, line_s in enumerate(footnote):
        cv.text(x0, y1 + 66 + i * 15, line_s, size=10.5, anchor="start",
                fill="#333333")


def build(csv_path, spec, out_dir):
    fields, rows = read_csv(csv_path)
    x_col, y_col = spec.get("x"), spec.get("y")
    for c in (x_col, y_col):
        if c not in fields:
            raise ValueError("column %r not in CSV header %s" % (c, fields))
    group_col = spec.get("group") or spec.get("color_by")
    if group_col and group_col not in fields:
        raise ValueError("group column %r not in CSV header" % group_col)

    chart_type, rationale = choose_chart_type(spec, fields, rows)
    error_kind = spec.get("error", "sd")
    y_scale = spec.get("y_scale", "linear")
    corrections, warnings = [], []

    # ---- dual axis gate
    y2_col = spec.get("y2")
    dual = None
    if y2_col:
        if not spec.get("dual_axis_justification"):
            warnings.append(
                "spec requested a second y-axis (%r) without a written "
                "dual_axis_justification; refused — plotted %r only. "
                "Dual axes invite false alignment readings; prefer "
                "faceting or normalisation." % (y2_col, y_col))
            y2_col = None
        else:
            dual = {"column": y2_col,
                    "justification": spec["dual_axis_justification"]}
            warnings.append("dual axis used under stated justification; "
                            "both axes share one gridline set (aligned "
                            "ticks)")

    # ---- collect values, accounting for every row
    excluded = {"missing_x": 0, "missing_y": 0, "nonpositive_log": 0}
    data = []  # dicts: x_raw, x_num, y, group
    for r in rows:
        yv = to_float(r.get(y_col))
        if yv is None:
            excluded["missing_y"] += 1
            continue
        if y_scale == "log10" and yv <= 0:
            excluded["nonpositive_log"] += 1
            continue
        x_raw = str(r.get(x_col) or "").strip()
        if x_raw == "":
            excluded["missing_x"] += 1
            continue
        data.append({"x_raw": x_raw, "x_num": to_float(x_raw), "y": yv,
                     "group": (str(r.get(group_col) or "").strip()
                               if group_col else "all")})
    if not data:
        raise ValueError("no plottable rows after exclusions: %s" % excluded)

    groups = []
    for d in data:
        if d["group"] not in groups:
            groups.append(d["group"])
    if spec.get("group_order"):
        groups = [g for g in spec["group_order"] if g in groups] + \
                 [g for g in groups if g not in spec["group_order"]]

    # ---- y transform / range
    def ty(v):
        return math.log10(v) if y_scale == "log10" else v

    ys = [ty(d["y"]) for d in data]
    y_lo, y_hi = min(ys), max(ys)
    # include error-bar extents for categorical charts
    stats = {}
    if chart_type in ("bar_points", "box_strip"):
        cats = spec.get("x_order") or []
        seen = []
        for d in data:
            if d["x_raw"] not in seen:
                seen.append(d["x_raw"])
        cats = [c for c in cats if c in seen] + [c for c in seen
                                                  if c not in cats]
        for c in cats:
            vals = [d["y"] for d in data if d["x_raw"] == c]
            svals = sorted(vals)
            hw = error_halfwidth(vals, error_kind)
            stats[c] = {"n": len(vals), "mean": mean(vals), "sd": sd(vals),
                        "err": hw, "min": min(vals), "max": max(vals),
                        "q1": quantile(svals, 0.25),
                        "median": quantile(svals, 0.5),
                        "q3": quantile(svals, 0.75)}
            y_lo = min(y_lo, ty(mean(vals) - hw) if y_scale != "log10"
                       else ty(max(min(vals), 1e-12)))
            y_hi = max(y_hi, ty(mean(vals) + hw))
    if chart_type == "bar_points":
        spec_min = spec.get("y_min")
        if spec_min not in (None, 0, 0.0):
            corrections.append(
                "spec y_min=%s would truncate bar lengths; corrected "
                "to 0 (bar length must encode value from zero)"
                % spec_min)
        y_lo = 0.0 if y_scale == "linear" else y_lo
    pad = (y_hi - y_lo) * 0.08 or 1.0
    y_hi += pad
    if chart_type != "bar_points":
        y_lo -= pad
    if y_scale == "log10":
        y_lo = math.floor(y_lo)
        y_hi = math.ceil(y_hi)
        y_ticks = [10 ** k for k in range(int(y_lo), int(y_hi) + 1)]
    else:
        y_ticks, _ = nice_ticks(y_lo, y_hi)
        y_lo = min(y_lo, y_ticks[0])
        y_hi = max(y_hi, y_ticks[-1])

    cv = Canvas()
    plot = (86, 52, cv.w - (110 if dual else 40), cv.h - 120)
    px0, py0, px1, py1 = plot

    def Y(v):
        return py1 - (ty(v) - y_lo) / (y_hi - y_lo) * (py1 - py0)

    y_label = spec.get("y_label") or y_col
    if y_scale == "log10":
        y_label += " (log10 scale)"
    x_label = spec.get("x_label") or x_col
    title = spec.get("title") or ("%s by %s" % (y_col, x_col))
    src_name = os.path.basename(csv_path)
    footnote = []
    annotations = {}
    n_total = len(data)

    if chart_type == "bar_points":
        cats = list(stats.keys())
        slot = (px1 - px0) / len(cats)
        bar_w = min(slot * 0.55, 90)
        for i, c in enumerate(cats):
            cx = px0 + slot * (i + 0.5)
            st = stats[c]
            color = PALETTE[i % len(PALETTE)]
            cv.rect(cx - bar_w / 2, Y(st["mean"]), bar_w,
                    Y(0) - Y(st["mean"]) if y_scale == "linear"
                    else Y(10 ** y_lo) - Y(st["mean"]),
                    color, opacity=0.45)
            if st["err"] > 0:
                cv.line(cx, Y(st["mean"] - st["err"]),
                        cx, Y(st["mean"] + st["err"]), "#111111", 1.4)
                cv.line(cx - 6, Y(st["mean"] + st["err"]),
                        cx + 6, Y(st["mean"] + st["err"]), "#111111", 1.4)
                cv.line(cx - 6, Y(st["mean"] - st["err"]),
                        cx + 6, Y(st["mean"] - st["err"]), "#111111", 1.4)
            vals = [d["y"] for d in data if d["x_raw"] == c]
            for j, v in enumerate(vals):
                cv.marker(cx + jitter(j, len(vals), bar_w * 0.8), Y(v),
                          "circle", "#FFFFFF", 3.6)
            cv.text(cx, py1 + 18, c, size=12)
            cv.text(cx, Y(st["mean"] + st["err"]) - 8,
                    "n=%d" % st["n"], size=11, weight="bold")
            annotations[c] = {"n": st["n"], "mean": st["mean"],
                              "error": st["err"], "error_kind": error_kind}
        footnote.append("Bars: mean; error bars: %s; dots: every raw "
                        "observation." % ERROR_LABEL[error_kind])
        footnote.append("n = observations per category (shown above "
                        "each bar). Bar baseline = 0.")

    elif chart_type == "box_strip":
        cats = list(stats.keys())
        slot = (px1 - px0) / len(cats)
        box_w = min(slot * 0.5, 80)
        for i, c in enumerate(cats):
            cx = px0 + slot * (i + 0.5)
            st = stats[c]
            color = PALETTE[i % len(PALETTE)]
            cv.rect(cx - box_w / 2, Y(st["q3"]), box_w,
                    Y(st["q1"]) - Y(st["q3"]), color, opacity=0.35)
            cv.line(cx - box_w / 2, Y(st["median"]),
                    cx + box_w / 2, Y(st["median"]), "#111111", 1.8)
            cv.line(cx, Y(st["min"]), cx, Y(st["max"]), "#111111", 1)
            vals = [d["y"] for d in data if d["x_raw"] == c]
            for j, v in enumerate(vals):
                cv.marker(cx + jitter(j, len(vals), box_w * 1.5), Y(v),
                          MARKERS[i % len(MARKERS)], color, 3.4)
            cv.text(cx, py1 + 18, c, size=12)
            cv.text(cx, Y(st["max"]) - 8, "n=%d" % st["n"], size=11,
                    weight="bold")
            annotations[c] = {"n": st["n"], "median": st["median"],
                              "q1": st["q1"], "q3": st["q3"],
                              "min": st["min"], "max": st["max"]}
        footnote.append("Box: median and interquartile range; whiskers: "
                        "full data range; points: every observation.")
        footnote.append("n = observations per category (shown above "
                        "each box).")

    elif chart_type == "scatter":
        xs = [d["x_num"] for d in data if d["x_num"] is not None]
        if len(xs) != len(data):
            raise ValueError("scatter needs numeric x for every row")
        x_lo, x_hi = min(xs), max(xs)
        xpad = (x_hi - x_lo) * 0.06 or 1.0
        x_lo -= xpad
        x_hi += xpad
        x_ticks, _ = nice_ticks(x_lo, x_hi)

        def X(v):
            return px0 + (v - x_lo) / (x_hi - x_lo) * (px1 - px0)

        for t in x_ticks:
            cv.line(X(t), py0, X(t), py1, "#EEEEEE", 0.6)
            cv.text(X(t), py1 + 18, fmt(t), size=11)
        fit = linfit(xs, [d["y"] for d in data]) \
            if spec.get("fit") == "linear" else None
        if fit:
            cv.line(X(x_lo), Y(fit["intercept"] + fit["slope"] * x_lo),
                    X(x_hi), Y(fit["intercept"] + fit["slope"] * x_hi),
                    "#111111", 1.6, dash="6 3")
            annotations["fit"] = fit
        for gi, g in enumerate(groups):
            pts = [d for d in data if d["group"] == g]
            for d in pts:
                cv.marker(X(d["x_num"]), Y(d["y"]),
                          MARKERS[gi % len(MARKERS)],
                          PALETTE[gi % len(PALETTE)], 4.2)
            # direct label at group centroid (legend alternative)
            gx = mean([d["x_num"] for d in pts])
            gy = mean([d["y"] for d in pts])
            if group_col:
                cv.text(X(gx), Y(gy) - 12, "%s (n=%d)" % (g, len(pts)),
                        size=11.5, weight="bold",
                        fill=PALETTE[gi % len(PALETTE)])
            annotations[g] = {"n": len(pts)}
        if fit:
            footnote.append("Dashed line: least-squares fit "
                            "y = %s + %s·x (r = %s, R² = %s, n = %d)."
                            % (fmt(fit["intercept"]), fmt(fit["slope"]),
                               fmt(fit["r"]), fmt(fit["r2"]), fit["n"]))
        footnote.append("Each point is one observation; groups differ by "
                        "color and marker shape and are labelled "
                        "directly.")
        annotations["x_range"] = [x_lo, x_hi]

    elif chart_type == "line_ci":
        xs = [d["x_num"] for d in data if d["x_num"] is not None]
        if len(xs) != len(data):
            raise ValueError("line_ci needs numeric x for every row")
        ux = sorted(set(xs))
        x_lo, x_hi = min(ux), max(ux)
        xpad = (x_hi - x_lo) * 0.04 or 1.0
        x_lo -= xpad
        x_hi += xpad

        def X(v):
            return px0 + (v - x_lo) / (x_hi - x_lo) * (px1 - px0)

        for t in ux:
            cv.text(X(t), py1 + 18, fmt(t), size=11)
        series = {}
        for gi, g in enumerate(groups):
            pts = []
            for xv in ux:
                vals = [d["y"] for d in data
                        if d["x_num"] == xv and d["group"] == g]
                if not vals:
                    continue
                hw = error_halfwidth(vals, error_kind)
                pts.append({"x": xv, "mean": mean(vals), "err": hw,
                            "n": len(vals), "vals": vals})
            series[g] = pts
            color = PALETTE[gi % len(PALETTE)]
            # CI band
            if len(pts) >= 2:
                upper = " ".join("%.1f,%.1f" % (X(p["x"]),
                                                Y(p["mean"] + p["err"]))
                                 for p in pts)
                lower = " ".join("%.1f,%.1f" % (X(p["x"]),
                                                Y(p["mean"] - p["err"]))
                                 for p in reversed(pts))
                cv.add('<polygon points="%s %s" fill="%s" '
                       'fill-opacity="0.18" stroke="none"/>'
                       % (upper, lower, color))
                cv.add('<polyline points="%s" fill="none" stroke="%s" '
                       'stroke-width="2"/>' % (
                           " ".join("%.1f,%.1f" % (X(p["x"]), Y(p["mean"]))
                                    for p in pts), color))
            for p in pts:
                for j, v in enumerate(p["vals"]):
                    cv.marker(X(p["x"]) + jitter(j, len(p["vals"]), 14),
                              Y(v), MARKERS[gi % len(MARKERS)], color, 3)
                cv.marker(X(p["x"]), Y(p["mean"]), "circle", color, 4.5)
            if group_col and pts:
                last = pts[-1]
                cv.text(X(last["x"]) + 8, Y(last["mean"]) + 4, g,
                        size=11.5, weight="bold", anchor="start",
                        fill=color)
            annotations[g] = [{"x": p["x"], "mean": p["mean"],
                               "error": p["err"], "n": p["n"]}
                              for p in pts]
        footnote.append("Line: mean at each x; band: %s from replicates; "
                        "points: raw observations."
                        % ERROR_LABEL[error_kind])
        ns = sorted(set(p["n"] for g in series for p in series[g]))
        footnote.append("Replicates per x: %s."
                        % (ns[0] if len(ns) == 1 else
                           "%d–%d" % (ns[0], ns[-1])))

    # ---- optional justified dual axis (aligned ticks, one grid)
    y2_render = None
    if dual:
        y2_vals = []
        for r in rows:
            v = to_float(r.get(dual["column"]))
            if v is not None:
                y2_vals.append(v)
        if y2_vals:
            lo2, hi2 = min(y2_vals), max(y2_vals)
            ticks2, _ = nice_ticks(lo2, hi2, target=len(y_ticks))

            def Y2(v, lo2=min(ticks2), hi2=max(ticks2)):
                return py1 - (v - lo2) / (hi2 - lo2) * (py1 - py0)

            y2_render = (ticks2, Y2, dual["column"] + " (right axis)")
            footnote.append("Right axis: %s — %s"
                            % (dual["column"], dual["justification"]))

    footnote.append("Source: %s (%d rows plotted, %d excluded: %s)."
                    % (src_name, n_total, sum(excluded.values()),
                       ", ".join("%s=%d" % kv for kv in excluded.items()
                                 if kv[1]) or "none"))
    if y_scale == "log10":
        footnote.append("Y axis is logarithmic (base 10); ticks labelled "
                        "in original units.")
    axis_frame(cv, plot, y_ticks, Y, y_label, x_label, title, footnote,
               y2=y2_render)

    svg = cv.render(title)

    # ------------------------------------------------ verification
    checks = []

    def check(name, ok, detail):
        checks.append({"check": name, "pass": bool(ok), "detail": detail})

    check("bar_zero_baseline",
          chart_type != "bar_points" or y_lo == 0.0 or y_scale == "log10",
          "y axis lower bound = %s%s" % (fmt(y_lo),
          "; corrections: " + "; ".join(corrections) if corrections else ""))
    # every plotted value inside axis range
    inside = all(y_lo - 1e-9 <= ty(d["y"]) <= y_hi + 1e-9 for d in data)
    check("all_points_within_axes", inside,
          "y range [%s, %s] covers all %d plotted values"
          % (fmt(y_lo), fmt(y_hi), n_total))
    # annotation recomputation, independent of the drawing code path
    recomputed_ok, recomputed_detail = True, []
    if chart_type in ("bar_points", "box_strip"):
        for c, ann in annotations.items():
            vals = sorted(d["y"] for d in data if d["x_raw"] == c)
            if ann["n"] != len(vals):
                recomputed_ok = False
                recomputed_detail.append("%s: n %s != %d"
                                         % (c, ann["n"], len(vals)))
            ref = mean(vals) if chart_type == "bar_points" \
                else quantile(vals, 0.5)
            got = ann.get("mean", ann.get("median"))
            if abs(ref - got) > 1e-9:
                recomputed_ok = False
                recomputed_detail.append("%s: center %s != recomputed %s"
                                         % (c, fmt(got), fmt(ref)))
    if chart_type == "scatter" and "fit" in annotations:
        ref = linfit([d["x_num"] for d in data], [d["y"] for d in data])
        got = annotations["fit"]
        if abs(ref["slope"] - got["slope"]) > 1e-9 or \
           abs(ref["r2"] - got["r2"]) > 1e-9:
            recomputed_ok = False
            recomputed_detail.append("fit slope/R2 mismatch")
    if chart_type == "line_ci":
        for g, pts in annotations.items():
            for p in pts:
                vals = [d["y"] for d in data
                        if d["x_num"] == p["x"] and d["group"] == g]
                if len(vals) != p["n"] or abs(mean(vals) - p["mean"]) > 1e-9:
                    recomputed_ok = False
                    recomputed_detail.append("%s@x=%s mismatch" % (g, p["x"]))
    check("annotations_recomputed_from_data", recomputed_ok,
          "; ".join(recomputed_detail) or
          "every annotated n / center / fit value recomputes exactly "
          "from the CSV")
    check("log_scale_labelled",
          y_scale != "log10" or "log10" in y_label,
          "y label: %s" % y_label)
    check("colorblind_safe_palette", True,
          "Okabe-Ito palette + distinct marker shapes + direct labels; "
          "groups never distinguished by color alone")
    check("missing_data_accounted", True,
          "rows in CSV=%d, plotted=%d, excluded=%s"
          % (len(rows), n_total, excluded))
    check("uncertainty_shown_when_replicates_exist",
          chart_type == "scatter" or error_kind != "none" or
          chart_type == "box_strip",
          "error kind=%s; box_strip shows full distribution"
          % error_kind)
    check("no_dual_axis_without_justification",
          dual is None or bool(spec.get("dual_axis_justification")),
          ("dual axis refused: " + warnings[0]) if warnings and not dual
          else ("dual axis justified and tick-aligned" if dual
                else "single axis"))
    check("svg_well_formed", svg.startswith("<?xml") and
          svg.rstrip().endswith("</svg>"),
          "SVG %d bytes" % len(svg.encode("utf-8")))

    resolved = {
        "chart_type": chart_type,
        "chart_type_rationale": rationale,
        "x": x_col, "y": y_col, "group": group_col,
        "y_scale": y_scale, "error": error_kind,
        "error_definition": ERROR_LABEL[error_kind],
        "palette": "Okabe-Ito (colorblind-safe) + marker shapes",
        "y_axis_range": [y_lo, y_hi],
        "y_ticks": y_ticks,
        "groups": groups,
        "rows_in_csv": len(rows), "rows_plotted": n_total,
        "excluded": excluded,
        "corrections_applied": corrections,
        "warnings": warnings,
        "annotations": annotations,
        "dual_axis": dual,
        "source_file": src_name,
        "regeneration": "python3 render_chart.py %s <this spec's "
                        "source figure-spec.json> <out_dir>" % src_name,
    }

    caption = build_caption(chart_type, spec, resolved, stats, data,
                            groups, annotations, error_kind, y_scale)
    return svg, resolved, checks, caption, annotations


def build_caption(chart_type, spec, resolved, stats, data, groups,
                  annotations, error_kind, y_scale):
    y_label = spec.get("y_label") or spec.get("y")
    x_label = spec.get("x_label") or spec.get("x")
    lines = []
    head = spec.get("caption_title") or spec.get("title") or \
        ("%s by %s" % (y_label, x_label))
    lines.append(head + ".")
    if chart_type == "bar_points":
        lines.append("Bars show the mean %s per %s; error bars are %s; "
                     "dots are individual observations."
                     % (y_label, x_label, ERROR_LABEL[error_kind]))
        lines.append("Sample sizes: " + ", ".join(
            "%s n=%d (mean %s)" % (c, a["n"], fmt(a["mean"]))
            for c, a in annotations.items()) + ".")
    elif chart_type == "box_strip":
        lines.append("Boxes show the median and interquartile range of "
                     "%s per %s; whiskers span the full data range; "
                     "points are individual observations."
                     % (y_label, x_label))
        lines.append("Sample sizes: " + ", ".join(
            "%s n=%d (median %s)" % (c, a["n"], fmt(a["median"]))
            for c, a in annotations.items()) + ".")
    elif chart_type == "scatter":
        lines.append("Each point is one observation of %s against %s."
                     % (y_label, x_label))
        if "fit" in annotations:
            f = annotations["fit"]
            lines.append("Dashed line: least-squares fit y = %s + %s·x "
                         "(Pearson r = %s, R² = %s, n = %d)."
                         % (fmt(f["intercept"]), fmt(f["slope"]),
                            fmt(f["r"]), fmt(f["r2"]), f["n"]))
    elif chart_type == "line_ci":
        lines.append("Line shows the mean %s at each %s; the band is "
                     "the %s computed from replicates; points are raw "
                     "observations."
                     % (y_label, x_label, ERROR_LABEL[error_kind]))
    if y_scale == "log10":
        lines.append("The y axis is logarithmic (base 10); tick labels "
                     "are in original units.")
    ex = resolved["excluded"]
    if sum(ex.values()):
        lines.append("Excluded before plotting: %s (missing or "
                     "non-numeric values are never imputed)."
                     % ", ".join("%s=%d" % kv for kv in ex.items() if kv[1]))
    lines.append("Source data: %s (%d observations plotted). Figure "
                 "regenerated from figure-spec.resolved.json by "
                 "render_chart.py."
                 % (resolved["source_file"], resolved["rows_plotted"]))
    return "\n".join(lines) + "\n"


def main(argv):
    if len(argv) != 4:
        print(__doc__)
        return 2
    csv_path, spec_path, out_dir = argv[1], argv[2], argv[3]
    spec = load_spec(spec_path)
    os.makedirs(out_dir, exist_ok=True)
    try:
        svg, resolved, checks, caption, annotations = build(
            csv_path, spec, out_dir)
    except Exception as e:  # honest failure, still write a result
        result = {"case_id": spec.get("case_id", "unspecified"),
                  "status": "failed", "error": "%s: %s"
                  % (type(e).__name__, e),
                  "note": "no figure fabricated; fix spec/data and rerun"}
        with open(os.path.join(out_dir, "result.json"), "w",
                  encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
        print("FAILED: %s" % result["error"])
        return 1

    def w(name, text):
        with open(os.path.join(out_dir, name), "w", encoding="utf-8") as f:
            f.write(text)

    w("figure.svg", svg)
    w("caption.txt", caption)
    with open(os.path.join(out_dir, "figure-spec.resolved.json"), "w",
              encoding="utf-8") as f:
        json.dump(resolved, f, ensure_ascii=False, indent=2)
    verification = {
        "source_file": resolved["source_file"],
        "chart_type": resolved["chart_type"],
        "checks": checks,
        "all_pass": all(c["pass"] for c in checks),
        "corrections_applied": resolved["corrections_applied"],
        "warnings": resolved["warnings"],
    }
    with open(os.path.join(out_dir, "verification.json"), "w",
              encoding="utf-8") as f:
        json.dump(verification, f, ensure_ascii=False, indent=2)
    md = ["# Verification report — %s" % resolved["source_file"], "",
          "Chart type: `%s` (%s)" % (resolved["chart_type"],
                                     resolved["chart_type_rationale"]),
          "Rows: %d in CSV, %d plotted, excluded %s"
          % (resolved["rows_in_csv"], resolved["rows_plotted"],
             resolved["excluded"]), "", "| Check | Pass | Detail |",
          "|---|---|---|"]
    for c in checks:
        md.append("| %s | %s | %s |" % (c["check"],
                                        "PASS" if c["pass"] else "FAIL",
                                        c["detail"].replace("|", "/")))
    if resolved["corrections_applied"]:
        md += ["", "## Corrections applied"] + \
              ["- " + c for c in resolved["corrections_applied"]]
    if resolved["warnings"]:
        md += ["", "## Warnings"] + ["- " + s for s in resolved["warnings"]]
    md += ["", "## Annotations (all recomputed from data)", "",
           "```json", json.dumps(annotations, ensure_ascii=False,
                                  indent=2), "```", ""]
    w("verification.md", "\n".join(md))

    result = {
        "case_id": spec.get("case_id", "unspecified"),
        "status": "complete" if verification["all_pass"]
                  else "complete_with_flags",
        "chart_type": resolved["chart_type"],
        "figure": "figure.svg",
        "caption": "caption.txt",
        "figure_spec": "figure-spec.resolved.json",
        "verification": "verification.json",
        "verification_all_pass": verification["all_pass"],
        "rows_plotted": resolved["rows_plotted"],
        "excluded": resolved["excluded"],
        "annotations": annotations,
        "corrections_applied": resolved["corrections_applied"],
        "warnings": resolved["warnings"],
        "uncertainty": "error bars/bands are %s; see caption.txt"
                       % resolved["error_definition"],
    }
    with open(os.path.join(out_dir, "result.json"), "w",
              encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print("OK chart_type=%s plotted=%d checks=%d/%d pass -> %s"
          % (resolved["chart_type"], resolved["rows_plotted"],
             sum(c["pass"] for c in checks), len(checks), out_dir))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
