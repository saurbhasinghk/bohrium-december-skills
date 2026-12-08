#!/usr/bin/env python3
"""Battery charge/discharge & cycling-performance plotting.

Usage: plot_cycles.py <data.csv> <config.json> <output_dir>

Reads a cycler CSV export (column-name and unit variants supported) plus a
JSON plotting config, segments charge/discharge/rest steps, computes
per-cycle capacities, coulombic efficiency and capacity retention strictly
per the config definitions, and writes:
  figure.svg            publication-style figure (V-Q curves + cycling panel)
  metrics.json          full per-cycle metrics table + headline numbers
  processing_record.md  column mapping, formulas, assumptions, warnings
  result.json           platform result record (case_id + status + files)

Stdlib only. Never fabricates measurements: missing rows are dropped and
counted, curve gaps break the polyline, CE > 100% is flagged not clipped.
"""
import csv
import json
import math
import os
import re
import sys

# --------------------------------------------------------------------------
# Column / unit handling
# --------------------------------------------------------------------------

ALIASES = {
    "time": ["time", "elapsed", "testtime", "t", "时间", "测试时间", "elapsedtime"],
    "current": ["current", "cur", "i", "电流", "currentma", "currenta"],
    "voltage": ["voltage", "volt", "v", "potential", "电压", "ewe", "voltagev"],
    "cycle": ["cycle", "cycleindex", "cyclenumber", "cycleid", "循环", "循环数", "cycleno"],
    "step": ["step", "stepindex", "stepid", "工步", "stepno", "mode", "steptype"],
    "capacity": ["capacity", "cap", "容量", "chargecapacity", "dischargecapacity",
                 "capacitymah", "capacityah", "q"],
}

UNIT_SCALE = {
    # current -> mA
    "current": {"ma": 1.0, "a": 1000.0, "ua": 0.001, "µa": 0.001},
    # time -> s
    "time": {"s": 1.0, "sec": 1.0, "min": 60.0, "h": 3600.0, "hr": 3600.0},
    # voltage -> V
    "voltage": {"v": 1.0, "mv": 0.001},
    # capacity -> mAh
    "capacity": {"mah": 1.0, "ah": 1000.0, "uah": 0.001},
}


def norm_header(h):
    h = h.strip().lower()
    unit = None
    m = re.search(r"\(([^)]*)\)", h)
    if m:
        unit = m.group(1).strip()
        h = h[: m.start()]
    h = re.sub(r"[\s_\-./]+", "", h)
    return h, unit


def map_columns(headers):
    mapping, units = {}, {}
    normed = [(h, *norm_header(h)) for h in headers]
    for role, aliases in ALIASES.items():
        for raw, nh, unit in normed:
            if nh in aliases or any(nh == a for a in aliases):
                mapping[role] = raw
                if unit:
                    units[role] = unit
                break
    return mapping, units


def parse_float(x):
    if x is None:
        return None
    x = str(x).strip()
    if x in ("", "-", "NA", "N/A", "null", "None", "nan", "NaN"):
        return None
    try:
        v = float(x)
    except ValueError:
        return None
    return None if (math.isnan(v) or math.isinf(v)) else v


def unit_scale(role, unit, config, default_unit):
    if unit is None:
        unit = config.get(role + "_unit", default_unit)
    table = UNIT_SCALE.get(role, {})
    return table.get(str(unit).lower().replace(" ", ""), 1.0), unit


# --------------------------------------------------------------------------
# Config
# --------------------------------------------------------------------------

def load_config(path):
    with open(path, encoding="utf-8") as f:
        c = json.load(f)
    cfg = {}
    cfg["case_id"] = c.get("case_id")
    mass = c.get("active_mass") or {}
    if isinstance(mass, (int, float)):
        mass = {"value": mass, "unit": "g"}
    mv = mass.get("value", c.get("active_mass_g", c.get("active_mass_mg")))
    mu = mass.get("unit", "mg" if "active_mass_mg" in c else "g")
    if mv is None:
        raise ValueError("config must give active mass (active_mass.value/unit)")
    cfg["active_mass_g"] = float(mv) * (0.001 if str(mu).lower() == "mg" else 1.0)
    cfg["active_mass_label"] = f"{mv} {mu}"
    cfg["area_cm2"] = c.get("electrode_area_cm2")
    cfg["normalization"] = c.get("normalization", "specific")  # specific|areal|absolute
    tc = c.get("target_cycles") or c.get("cycles") or c.get("plot_cycles")
    cfg["target_cycles"] = [int(x) for x in tc] if tc else None
    base = c.get("retention_baseline", "first_discharge")
    if isinstance(base, dict):
        base = base.get("cycle", "first_discharge")
    cfg["retention_baseline"] = base
    cfg["capacity_type"] = c.get("capacity_type", "discharge")
    cfg["ce_definition"] = c.get("ce_definition", "discharge/charge")
    cfg["plot_type"] = c.get("plot_type", "combined")  # combined|voltage_capacity|cycling|rate
    cfg["width_mm"] = float(c.get("figure_width_mm", c.get("width_mm", 170)))
    cfg["current_sign"] = c.get("current_sign")  # charge_positive|charge_negative|None
    cfg["discharge_first"] = bool(c.get("discharge_first", False))
    cfg["rest_threshold_ma"] = c.get("rest_current_threshold_ma")
    cfg["y_from_zero"] = bool(c.get("capacity_axis_from_zero", True))
    cfg["raw"] = c
    return cfg


# --------------------------------------------------------------------------
# Segmentation & metrics
# --------------------------------------------------------------------------

def segment_steps(rows, cfg, warnings):
    """rows: list of dicts with t(s), i(mA), v(V), cap(mAh|None), cycle_hint.
    Returns steps: [{kind: charge|discharge|rest, rows:[...]}]"""
    max_i = max((abs(r["i"]) for r in rows if r["i"] is not None), default=0.0)
    thr = cfg["rest_threshold_ma"]
    if thr is None:
        thr = max(0.005 * max_i, 1e-9)
    sign = cfg["current_sign"]
    if sign is None:
        # Heuristic: the first substantial-current step of a standard protocol
        # is charge unless config says discharge_first.
        sign = "charge_positive"
        warnings.append("current_sign not in config; assumed charge_positive "
                        "(verify against cycler convention)")
    pos_is_charge = sign == "charge_positive"

    def kind_of(i):
        if i is None or abs(i) <= thr:
            return "rest"
        return "charge" if (i > 0) == pos_is_charge else "discharge"

    steps = []
    for r in rows:
        k = kind_of(r["i"])
        if steps and steps[-1]["kind"] == k:
            steps[-1]["rows"].append(r)
        else:
            steps.append({"kind": k, "rows": [r]})
    # Merge rest steps shorter than 2 samples into neighbours (noise guard),
    # but keep real rests: only merge single-sample rests between same kinds.
    merged = []
    for s in steps:
        if (merged and s["kind"] == "rest" and len(s["rows"]) == 1
                and merged[-1]["kind"] != "rest"):
            merged[-1]["rows"].extend(s["rows"])
        elif merged and merged[-1]["kind"] == s["kind"]:
            merged[-1]["rows"].extend(s["rows"])
        else:
            merged.append(s)
    return merged, thr


def step_capacity_mah(step):
    """Integrate |I| dt (trapezoidal). Falls back to capacity column span.
    Returns (capacity_mAh, source, curve) where curve=[(cum_mAh, V), ...]."""
    rows = step["rows"]
    curve = []
    q = 0.0
    prev = None
    for r in rows:
        if prev is not None and r["t"] is not None and prev["t"] is not None:
            dt = r["t"] - prev["t"]
            if dt < 0:
                dt = 0.0  # time reset inside step; do not fabricate charge
            if r["i"] is not None and prev["i"] is not None:
                q += 0.5 * (abs(r["i"]) + abs(prev["i"])) * dt / 3600.0
        if r["v"] is not None:
            curve.append((q, r["v"]))
        prev = r
    caps = [r["cap"] for r in rows if r["cap"] is not None]
    cap_col = (max(caps) - min(caps)) if len(caps) >= 2 else None
    if q > 0:
        return q, "integrated |I|dt", curve, cap_col
    if cap_col:
        curve2 = []
        base = caps[0]
        for r in rows:
            if r["cap"] is not None and r["v"] is not None:
                curve2.append((abs(r["cap"] - base), r["v"]))
        return cap_col, "capacity column span", curve2, cap_col
    return 0.0, "none", curve, cap_col


def build_cycles(steps, cfg, warnings):
    """Group steps into cycles. Standard: charge then discharge.
    discharge_first protocols: discharge then charge."""
    order = ["discharge", "charge"] if cfg["discharge_first"] else ["charge", "discharge"]
    cycles = []
    cur = {"charge": None, "discharge": None, "rest_steps": 0, "partial": False}
    for s in steps:
        if s["kind"] == "rest":
            cur["rest_steps"] += 1
            continue
        slot = s["kind"]
        if cur[slot] is not None:
            # same kind again before cycle completed -> close current cycle
            cycles.append(cur)
            cur = {"charge": None, "discharge": None, "rest_steps": 0, "partial": False}
        cur[slot] = s
        if cur["charge"] is not None and cur["discharge"] is not None:
            cycles.append(cur)
            cur = {"charge": None, "discharge": None, "rest_steps": 0, "partial": False}
    if cur["charge"] is not None or cur["discharge"] is not None:
        cur["partial"] = True
        cycles.append(cur)
    for idx, c in enumerate(cycles, start=1):
        c["index"] = idx
        if c["charge"] is None or c["discharge"] is None:
            c["partial"] = True
    return cycles


def compute_metrics(cycles, cfg, warnings):
    mass_g = cfg["active_mass_g"]
    table = []
    for c in cycles:
        row = {"cycle": c["index"], "partial": c["partial"],
               "rest_steps": c["rest_steps"], "flags": []}
        for kind in ("charge", "discharge"):
            s = c[kind]
            if s is None:
                row[f"q_{kind}_mah"] = None
                row[f"q_{kind}_specific"] = None
                row[f"curve_{kind}"] = []
                continue
            q, src, curve, cap_col = step_capacity_mah(s)
            row[f"q_{kind}_mah"] = q
            row[f"q_{kind}_specific"] = q / mass_g
            row[f"curve_{kind}"] = curve
            row[f"capacity_source_{kind}"] = src
            if cap_col and q > 0 and abs(cap_col - q) / q > 0.02:
                row["flags"].append(
                    f"{kind}: capacity column span {cap_col:.4f} mAh differs from "
                    f"integrated {q:.4f} mAh by >2%; integrated value used")
        qc, qd = row["q_charge_mah"], row["q_discharge_mah"]
        if qc and qd is not None:
            if cfg["ce_definition"] == "charge/discharge":
                ce = qc / qd * 100 if qd else None
            else:
                ce = qd / qc * 100
            row["ce_percent"] = ce
            if ce is not None and ce > 100.0:
                row["flags"].append(f"CE {ce:.2f}% > 100% (flagged, not clipped)")
        else:
            row["ce_percent"] = None
            if c["partial"]:
                row["flags"].append("partial cycle: missing "
                                     + ("charge" if qc is None else "discharge")
                                     + " step; excluded from CE/retention headlines")
        table.append(row)

    # Retention baseline per config
    cap_key = f"q_{cfg['capacity_type']}_mah"
    base = cfg["retention_baseline"]
    base_cycle, base_q = None, None
    complete = [r for r in table if not r["partial"] and r[cap_key]]
    if isinstance(base, int) or (isinstance(base, str) and base.isdigit()):
        want = int(base)
        hit = next((r for r in table if r["cycle"] == want), None)
        if hit and hit[cap_key]:
            base_cycle, base_q = want, hit[cap_key]
        else:
            warnings.append(f"retention baseline cycle {want} unavailable; "
                            "fell back to first complete cycle")
    if base_q is None and complete:
        if base == "max":
            best = max(complete, key=lambda r: r[cap_key])
            base_cycle, base_q = best["cycle"], best[cap_key]
        else:
            base_cycle, base_q = complete[0]["cycle"], complete[0][cap_key]
    for r in table:
        r["retention_percent"] = (r[cap_key] / base_q * 100
                                  if base_q and r[cap_key] else None)
    return table, base_cycle, base_q


# --------------------------------------------------------------------------
# SVG rendering
# --------------------------------------------------------------------------

COLORS = ["#1f6f8b", "#c0504d", "#4f81bd", "#9bbb59", "#8064a2",
          "#4bacc6", "#f79646", "#7f7f7f", "#375623", "#833c0b"]


def nice_ticks(lo, hi, n=5):
    if lo == hi:
        lo, hi = lo - 1, hi + 1
    span = hi - lo
    step = 10 ** math.floor(math.log10(span / n))
    for mult in (1, 2, 2.5, 5, 10):
        if span / (step * mult) <= n + 1:
            step *= mult
            break
    start = math.floor(lo / step) * step
    ticks = []
    v = start
    while v <= hi + step * 0.5 and len(ticks) < 12:
        ticks.append(round(v, 10))
        v += step
    return ticks, step


def fmt(x, nd=3):
    if x is None:
        return "—"
    return f"{x:.{nd}g}"


class Panel:
    def __init__(self, x0, y0, w, h, xlo, xhi, ylo, yhi):
        self.x0, self.y0, self.w, self.h = x0, y0, w, h
        self.xlo, self.xhi, self.ylo, self.yhi = xlo, xhi, ylo, yhi

    def px(self, x):
        return self.x0 + (x - self.xlo) / (self.xhi - self.xlo) * self.w

    def py(self, y):
        return self.y0 + self.h - (y - self.ylo) / (self.yhi - self.ylo) * self.h


def axes_svg(p, xlabel, ylabel, title, y2label=None, y2range=None):
    out = [f'<rect x="{p.x0}" y="{p.y0}" width="{p.w}" height="{p.h}" '
           f'fill="white" stroke="#333" stroke-width="1"/>']
    xt, _ = nice_ticks(p.xlo, p.xhi, 5)
    yt, _ = nice_ticks(p.ylo, p.yhi, 5)
    for t in xt:
        x = p.px(t)
        out.append(f'<line x1="{x:.1f}" y1="{p.y0}" x2="{x:.1f}" y2="{p.y0+p.h}" stroke="#e5e5e5"/>')
        out.append(f'<text x="{x:.1f}" y="{p.y0+p.h+14}" font-size="10" text-anchor="middle">{fmt(t)}</text>')
    for t in yt:
        y = p.py(t)
        out.append(f'<line x1="{p.x0}" y1="{y:.1f}" x2="{p.x0+p.w}" y2="{y:.1f}" stroke="#e5e5e5"/>')
        out.append(f'<text x="{p.x0-5}" y="{y+3:.1f}" font-size="10" text-anchor="end">{fmt(t)}</text>')
    if y2range:
        y2t, _ = nice_ticks(y2range[0], y2range[1], 5)
        for t in y2t:
            y = p.y0 + p.h - (t - y2range[0]) / (y2range[1] - y2range[0]) * p.h
            out.append(f'<text x="{p.x0+p.w+5}" y="{y+3:.1f}" font-size="10" fill="#c0504d">{fmt(t)}</text>')
        out.append(f'<text x="{p.x0+p.w+34}" y="{p.y0+p.h/2}" font-size="11" fill="#c0504d" '
                   f'transform="rotate(90 {p.x0+p.w+34} {p.y0+p.h/2})" text-anchor="middle">{y2label}</text>')
    out.append(f'<text x="{p.x0+p.w/2}" y="{p.y0+p.h+30}" font-size="11" text-anchor="middle">{xlabel}</text>')
    out.append(f'<text x="{p.x0-38}" y="{p.y0+p.h/2}" font-size="11" '
               f'transform="rotate(-90 {p.x0-38} {p.y0+p.h/2})" text-anchor="middle">{ylabel}</text>')
    out.append(f'<text x="{p.x0}" y="{p.y0-8}" font-size="12" font-weight="bold">{title}</text>')
    return out


def polyline(pts, color, width=1.6, dash=None, opacity=1.0):
    if len(pts) < 2:
        return ""
    d = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
    da = f' stroke-dasharray="{dash}"' if dash else ""
    return (f'<polyline points="{d}" fill="none" stroke="{color}" '
            f'stroke-width="{width}"{da} opacity="{opacity}"/>')


def build_figure(table, cfg, headline, warnings):
    width_mm = cfg["width_mm"]
    W = int(width_mm * 3.78)
    combined = cfg["plot_type"] in ("combined", "rate")
    H = int(W * 0.52) if combined else int(W * 0.66)
    mass_g = cfg["active_mass_g"]
    norm = cfg["normalization"]
    if norm == "areal" and cfg["area_cm2"]:
        def conv(q): return q / cfg["area_cm2"]
        cap_unit = "mAh cm⁻²"
        basis = f"areal capacity, area {cfg['area_cm2']} cm²"
    elif norm == "absolute":
        def conv(q): return q
        cap_unit = "mAh"
        basis = "absolute capacity per cell"
    else:
        def conv(q): return q / mass_g
        cap_unit = "mAh g⁻¹"
        basis = f"specific capacity per active mass ({cfg['active_mass_label']})"

    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width_mm}mm" '
             f'height="{H/3.78:.0f}mm" viewBox="0 0 {W} {H}" '
             f'font-family="DejaVu Sans, Arial, sans-serif">',
             f'<rect width="{W}" height="{H}" fill="white"/>']

    targets = cfg["target_cycles"] or [r["cycle"] for r in table if not r["partial"]][:5]
    by_cycle = {r["cycle"]: r for r in table}
    targets = [t for t in targets if t in by_cycle]

    panels = []
    if cfg["plot_type"] in ("combined", "voltage_capacity", "rate"):
        panels.append("vq")
    if cfg["plot_type"] in ("combined", "cycling", "rate"):
        panels.append("cyc")

    margin_l, margin_t = 58, 34
    foot_h = 46
    avail_w = W - margin_l - 20
    avail_h = H - margin_t - foot_h - 34
    pw = avail_w / len(panels) - (44 if len(panels) > 1 else 10)

    for pi, kind in enumerate(panels):
        x0 = margin_l + pi * (pw + 52)
        if kind == "vq":
            xs, ys = [], []
            for t in targets:
                r = by_cycle[t]
                for br in ("charge", "discharge"):
                    for q, v in r[f"curve_{br}"]:
                        xs.append(conv(q)); ys.append(v)
            if not xs:
                continue
            xlo, xhi = 0.0, max(xs) * 1.04
            ylo, yhi = min(ys), max(ys)
            pad = (yhi - ylo) * 0.06 + 0.02
            p = Panel(x0, margin_t, pw, avail_h, xlo, xhi, ylo - pad, yhi + pad)
            parts += axes_svg(p, f"Capacity ({cap_unit})", "Voltage (V)",
                              f"({'ab'[pi]}) Charge/discharge curves")
            for ci, t in enumerate(targets):
                r = by_cycle[t]
                col = COLORS[ci % len(COLORS)]
                for br, dash, op in (("charge", "5,3", 0.75), ("discharge", None, 1.0)):
                    raw = r[f"curve_{br}"]
                    if len(raw) > 400:  # decimate for file size; endpoints kept
                        stride = len(raw) / 400
                        raw = [raw[int(i * stride)] for i in range(400)] + [raw[-1]]
                    pts = [(p.px(conv(q)), p.py(v)) for q, v in raw]
                    parts.append(polyline(pts, col, 1.6, dash, op))
            ly = margin_t + 14
            for ci, t in enumerate(targets):
                col = COLORS[ci % len(COLORS)]
                parts.append(f'<line x1="{x0+pw-118}" y1="{ly-3}" x2="{x0+pw-96}" y2="{ly-3}" stroke="{col}" stroke-width="2"/>')
                parts.append(f'<text x="{x0+pw-92}" y="{ly}" font-size="10">Cycle {t}</text>')
                ly += 13
            parts.append(f'<text x="{x0+pw-118}" y="{ly+2}" font-size="9" fill="#555">solid: discharge, dashed: charge</text>')
        else:
            comp = [r for r in table if not r["partial"]]
            if not comp:
                continue
            cyc = [r["cycle"] for r in comp]
            cap = [conv(r[f"q_{cfg['capacity_type']}_mah"]) for r in comp]
            ces = [r["ce_percent"] for r in comp if r["ce_percent"] is not None]
            ylo = 0.0 if cfg["y_from_zero"] else min(cap) * 0.95
            yhi = max(cap) * 1.08
            if ces:
                ce_lo = min(min(ces) - 2, 98.0)
                ce_hi = max(max(ces) + 1, 101.0)
            else:
                ce_lo, ce_hi = 0, 100
            p = Panel(x0, margin_t, pw, avail_h, min(cyc) - 0.4, max(cyc) + 0.4, ylo, yhi)
            capname = "Discharge" if cfg["capacity_type"] == "discharge" else "Charge"
            parts += axes_svg(p, "Cycle number", f"{capname} capacity ({cap_unit})",
                              f"({'ab'[pi]}) Cycling performance",
                              y2label="Coulombic efficiency (%)", y2range=(ce_lo, ce_hi))
            pts = [(p.px(r["cycle"]), p.py(conv(r[f"q_{cfg['capacity_type']}_mah"]))) for r in comp]
            parts.append(polyline(pts, "#1f6f8b", 1.6))
            for x, y in pts:
                parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="2.6" fill="#1f6f8b"/>')
            def py2(v):
                return p.y0 + p.h - (v - ce_lo) / (ce_hi - ce_lo) * p.h
            y100 = py2(100.0)
            parts.append(f'<line x1="{p.x0}" y1="{y100:.1f}" x2="{p.x0+p.w}" y2="{y100:.1f}" stroke="#c0504d" stroke-dasharray="4,3" opacity="0.6"/>')
            cepts = [(p.px(r["cycle"]), py2(r["ce_percent"])) for r in comp if r["ce_percent"] is not None]
            parts.append(polyline(cepts, "#c0504d", 1.3, None, 0.85))
            for r, (x, y) in zip([r for r in comp if r["ce_percent"] is not None], cepts):
                mark = ' stroke="#7a1f1f" stroke-width="1.4"' if r["ce_percent"] > 100 else ""
                parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="2.4" fill="#c0504d"{mark}/>')
            # headline annotation (same numbers as metrics.json)
            ann = []
            if headline.get("retention_last") is not None:
                ann.append(f"Retention @ cycle {headline['last_cycle']}: "
                           f"{headline['retention_last']:.1f}% (baseline cycle {headline['baseline_cycle']})")
            if headline.get("ce_first") is not None:
                ann.append(f"CE cycle {headline['first_cycle']}: {headline['ce_first']:.1f}%")
            if headline.get("ce_over100"):
                ann.append("CE > 100% at cycle(s) " + ", ".join(map(str, headline["ce_over100"]))
                           + " — flagged, not clipped")
            ay = margin_t + 14
            for a in ann:
                parts.append(f'<text x="{x0+6}" y="{ay}" font-size="9.5" fill="#333">{a}</text>')
                ay += 12

    foot = (f"Normalization: {basis}. Capacity type: {cfg['capacity_type']}. "
            f"CE = {cfg['ce_definition']} × 100%. "
            f"Retention baseline: cycle {headline.get('baseline_cycle')}. "
            f"Missing rows dropped: {headline.get('dropped_rows', 0)} (counted, never imputed).")
    parts.append(f'<text x="{margin_l}" y="{H-26}" font-size="8.5" fill="#555">{foot}</text>')
    if warnings:
        parts.append(f'<text x="{margin_l}" y="{H-12}" font-size="8.5" fill="#a33">'
                     f'Warnings: {len(warnings)} — see processing_record.md</text>')
    parts.append("</svg>")
    return "\n".join(parts)


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------

def main(argv):
    if len(argv) != 4:
        print(__doc__)
        return 2
    csv_path, cfg_path, outdir = argv[1], argv[2], argv[3]
    os.makedirs(outdir, exist_ok=True)
    warnings = []
    cfg = load_config(cfg_path)

    with open(csv_path, newline="", encoding="utf-8-sig") as f:
        sample = f.read(4096)
        f.seek(0)
        delim = "\t" if sample.count("\t") > sample.count(",") else (
            ";" if sample.count(";") > sample.count(",") else ",")
        reader = csv.DictReader(f, delimiter=delim)
        headers = reader.fieldnames or []
        raw_rows = list(reader)
    mapping, units = map_columns(headers)
    for need in ("current", "voltage"):
        if need not in mapping:
            raise ValueError(f"required column '{need}' not found in {headers}")
    if "time" not in mapping and "capacity" not in mapping:
        raise ValueError("need either a time or a capacity column")

    scales = {}
    defaults = {"current": "mA", "time": "s", "voltage": "V", "capacity": "mAh"}
    for role in ("current", "time", "voltage", "capacity"):
        if role in mapping:
            s, u = unit_scale(role, units.get(role), cfg["raw"], defaults[role])
            scales[role] = s
            units[role] = u

    rows, dropped = [], 0
    for rr in raw_rows:
        i = parse_float(rr.get(mapping["current"]))
        v = parse_float(rr.get(mapping["voltage"]))
        if i is None and v is None:
            dropped += 1
            continue
        if i is None or v is None:
            dropped += 1  # incomplete measurement row: drop, never impute
            continue
        t = parse_float(rr.get(mapping["time"])) if "time" in mapping else None
        cap = parse_float(rr.get(mapping["capacity"])) if "capacity" in mapping else None
        rows.append({
            "t": t * scales["time"] if t is not None else None,
            "i": i * scales["current"],
            "v": v * scales["voltage"],
            "cap": cap * scales["capacity"] if cap is not None else None,
            "cycle_hint": parse_float(rr.get(mapping["cycle"])) if "cycle" in mapping else None,
        })
    if not rows:
        raise ValueError("no usable data rows after parsing")

    steps, thr = segment_steps(rows, cfg, warnings)
    cycles = build_cycles(steps, cfg, warnings)
    table, base_cycle, base_q = compute_metrics(cycles, cfg, warnings)

    # Cross-check cycle column against segmentation when present
    hints = [r["cycle_hint"] for r in rows if r["cycle_hint"] is not None]
    if hints and int(max(hints)) != len(cycles):
        warnings.append(f"CSV cycle column max = {int(max(hints))} but sign-based "
                        f"segmentation found {len(cycles)} cycles; segmentation used")

    complete = [r for r in table if not r["partial"]]
    headline = {
        "baseline_cycle": base_cycle,
        "dropped_rows": dropped,
        "n_cycles": len(table),
        "n_complete_cycles": len(complete),
        "ce_over100": [r["cycle"] for r in table
                       if r["ce_percent"] is not None and r["ce_percent"] > 100],
    }
    if complete:
        headline["first_cycle"] = complete[0]["cycle"]
        headline["ce_first"] = complete[0]["ce_percent"]
        headline["last_cycle"] = complete[-1]["cycle"]
        headline["retention_last"] = complete[-1]["retention_percent"]
        key = f"q_{cfg['capacity_type']}_specific"
        headline["capacity_first_specific"] = complete[0][key]
        headline["capacity_last_specific"] = complete[-1][key]

    svg = build_figure(table, cfg, headline, warnings)
    with open(os.path.join(outdir, "figure.svg"), "w", encoding="utf-8") as f:
        f.write(svg)

    metrics = {
        "config_applied": {
            "active_mass_g": cfg["active_mass_g"],
            "active_mass_label": cfg["active_mass_label"],
            "normalization": cfg["normalization"],
            "capacity_type": cfg["capacity_type"],
            "ce_definition": cfg["ce_definition"],
            "retention_baseline": cfg["retention_baseline"],
            "retention_baseline_cycle_used": base_cycle,
            "target_cycles": cfg["target_cycles"],
            "plot_type": cfg["plot_type"],
            "figure_width_mm": cfg["width_mm"],
        },
        "headline": headline,
        "cycles": [{k: v for k, v in r.items() if not k.startswith("curve_")}
                   for r in table],
        "warnings": warnings,
    }
    with open(os.path.join(outdir, "metrics.json"), "w", encoding="utf-8") as f:
        json.dump(metrics, f, ensure_ascii=False, indent=2)

    rec = ["# Data-processing record", "",
           f"- Input CSV: `{os.path.basename(csv_path)}` ({len(raw_rows)} rows, "
           f"{dropped} dropped as incomplete/missing, never imputed)",
           f"- Column mapping: {json.dumps(mapping, ensure_ascii=False)}",
           f"- Units applied: {json.dumps(units, ensure_ascii=False)} "
           f"(scales to mA/s/V/mAh: {json.dumps(scales)})",
           f"- Rest threshold: |I| ≤ {thr:.4g} mA treated as rest",
           f"- Steps segmented: {len(steps)}; cycles found: {len(table)} "
           f"({len(complete)} complete, {len(table)-len(complete)} partial)",
           "", "## Formulas (all computed by script from raw columns)",
           "- Step capacity Q = ∫|I| dt (trapezoidal, mAh); capacity-column span "
           "used only when time/current integration is unavailable, and cross-checked "
           "(>2% mismatch flagged).",
           f"- Specific capacity = Q / active mass ({cfg['active_mass_label']} = "
           f"{cfg['active_mass_g']} g).",
           f"- CE = {cfg['ce_definition']} × 100% (per config).",
           f"- Retention(cycle n) = Q_{cfg['capacity_type']}(n) / "
           f"Q_{cfg['capacity_type']}(baseline cycle {base_cycle}) × 100%.",
           "", "## Per-cycle flags"]
    for r in table:
        for fl in r["flags"]:
            rec.append(f"- cycle {r['cycle']}: {fl}")
    rec += ["", "## Warnings"] + ([f"- {w}" for w in warnings] or ["- none"])
    with open(os.path.join(outdir, "processing_record.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(rec) + "\n")

    result = {
        "case_id": cfg["case_id"],
        "status": "ok" if complete else "no_complete_cycles",
        "figure": "figure.svg",
        "metrics_file": "metrics.json",
        "processing_record": "processing_record.md",
        "headline": headline,
        "warnings": warnings,
    }
    with open(os.path.join(outdir, "result.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    print(json.dumps({"status": result["status"], "cycles": len(table),
                      "complete": len(complete), "dropped_rows": dropped,
                      "headline": headline}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv))
    except Exception as e:  # honest failure record, never a fabricated figure
        msg = f"{type(e).__name__}: {e}"
        print(json.dumps({"status": "failed", "error": msg}, ensure_ascii=False),
              file=sys.stderr)
        if len(sys.argv) == 4:
            try:
                os.makedirs(sys.argv[3], exist_ok=True)
                with open(os.path.join(sys.argv[3], "result.json"), "w",
                          encoding="utf-8") as f:
                    json.dump({"case_id": None, "status": "failed",
                               "error": msg}, f, ensure_ascii=False, indent=2)
            except OSError:
                pass
        sys.exit(1)
