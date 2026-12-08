#!/usr/bin/env python3
"""Validate a structured scientific-figure record.

Input: a figure-record JSON (see templates/figure-record.template.json):
panels with axes/ticks, series with readings (each reading carries a
reading_uncertainty), error-bar definitions, caption panel references,
and optional derived quantities (ratio / difference of two readings).

Checks performed:
  1. Axis-scale sanity — tick monotonicity; linear ticks equally spaced;
     log ticks positive and geometrically spaced; a geometrically spaced
     tick set declared "linear" (or vice versa) is flagged as a probable
     scale misread. Bar charts must include the zero baseline.
  2. Reading-uncertainty propagation for derived ratios/differences
     (first-order Gaussian propagation; reading uncertainty and the
     plotted error bar are combined in quadrature and also reported
     separately, because they are different things).
  3. Caption<->panel reference matching (caption cites a panel that is
     not in the record; a panel never referenced by the caption).
  4. Defect checks — non-zero bar baseline, error bars without a stated
     definition, missing n, unlabelled series, colour-only encoding,
     dual-axis ambiguity, significance marks without a named test,
     readings without uncertainty, missing units.

Output: JSON report (stdout or --out file) + optional Markdown summary.
Exit codes: 0 = no major defects, 1 = major defects found, 2 = bad input.

Stdlib only. Readings are estimates read off a chart, never source data;
the report says so on every derived number.
"""
import argparse, json, math, sys

MAJOR = "major"; MINOR = "minor"; INFO = "info"

def rel_close(a, b, tol=1e-6):
    return abs(a - b) <= tol * max(1.0, abs(a), abs(b))

def tick_values(axis):
    vals = []
    for t in axis.get("ticks", []):
        if isinstance(t, dict) and isinstance(t.get("value"), (int, float)):
            vals.append(float(t["value"]))
        elif isinstance(t, (int, float)):
            vals.append(float(t))
    return vals

def spacing_kind(vals):
    """Return 'linear', 'geometric', 'irregular' or 'insufficient'."""
    if len(vals) < 3:
        return "insufficient"
    diffs = [vals[i+1] - vals[i] for i in range(len(vals)-1)]
    if all(rel_close(d, diffs[0], 1e-4) for d in diffs):
        return "linear"
    if all(v > 0 for v in vals):
        ratios = [vals[i+1] / vals[i] for i in range(len(vals)-1)]
        if all(rel_close(r, ratios[0], 1e-4) for r in ratios) and not rel_close(ratios[0], 1.0, 1e-9):
            return "geometric"
    return "irregular"

def check_axis(panel_id, axis_name, axis, chart_type, findings):
    where = f"{panel_id}.{axis_name}"
    scale = (axis.get("scale") or "linear").lower()
    vals = tick_values(axis)
    unit = axis.get("unit")
    if not axis.get("label"):
        findings.append((MINOR, where, "axis has no label"))
    if unit is None and scale != "category":
        findings.append((MINOR, where, "unit not recorded (unit magnitude errors, e.g. mV read as V, start here)"))
    if vals != sorted(vals) or len(set(vals)) != len(vals):
        findings.append((MAJOR, where, f"ticks not strictly increasing: {vals}"))
    kind = spacing_kind(vals)
    if scale in ("log10", "log2", "log"):
        if any(v <= 0 for v in vals):
            findings.append((MAJOR, where, f"log axis carries non-positive tick(s): {[v for v in vals if v <= 0]}"))
        elif kind == "linear":
            findings.append((MAJOR, where, "ticks are equally spaced in value but scale is declared log — probable scale misread"))
        elif kind == "irregular":
            findings.append((MINOR, where, "log-axis ticks are neither geometric nor linear; re-read tick labels"))
    elif scale == "linear":
        if kind == "geometric":
            findings.append((MAJOR, where, "ticks are geometrically spaced but scale is declared linear — probable log axis misread as linear"))
        elif kind == "irregular":
            findings.append((MINOR, where, "linear-axis ticks are not equally spaced; check for a broken axis or misread tick"))
    if chart_type == "bar" and axis_name == "y":
        base = axis.get("baseline")
        rng = axis.get("range")
        if scale in ("log10", "log2", "log"):
            findings.append((MAJOR, where, "bar chart on a log axis: bar lengths are not proportional to values"))
        if base is not None and not rel_close(float(base), 0.0):
            findings.append((MAJOR, where, f"bar baseline is {base}, not 0 — bar lengths misrepresent ratios"))
        elif rng and isinstance(rng, list) and len(rng) == 2 and float(rng[0]) > 0:
            findings.append((MAJOR, where, f"bar axis range starts at {rng[0]}, truncating the bars"))
    if axis.get("dual_axis"):
        findings.append((MINOR, where, "dual axis present: record which series binds to which axis, or the panel is ambiguous"))
    return {"scale": scale, "tick_values": vals, "spacing": kind, "unit": unit}

def reading_total_uncertainty(r):
    """Combine reading uncertainty and plotted error (treated as 1-sigma
    equivalent, flagged) in quadrature; report both components."""
    ru = r.get("reading_uncertainty")
    ye = r.get("y_err")
    parts = {}
    if isinstance(ru, (int, float)):
        parts["reading"] = float(ru)
    if isinstance(ye, (int, float)):
        parts["plotted_error_1sigma_equiv"] = float(ye)
    total = math.sqrt(sum(v*v for v in parts.values())) if parts else None
    return total, parts

def find_reading(record, panel_id, series_name, x):
    for p in record.get("panels", []):
        if p.get("panel_id") != panel_id:
            continue
        for s in p.get("series", []):
            if s.get("name") != series_name:
                continue
            for r in s.get("readings", []):
                if rel_close(float(r.get("x", float("nan"))), float(x), 1e-9) or str(r.get("x")) == str(x):
                    return r
    return None

def derive(record, spec, findings):
    kind = spec.get("type")
    a = find_reading(record, spec["a"]["panel"], spec["a"]["series"], spec["a"]["x"])
    b = find_reading(record, spec["b"]["panel"], spec["b"]["series"], spec["b"]["x"])
    name = spec.get("name", kind)
    if a is None or b is None:
        findings.append((MAJOR, f"derived:{name}", "operand reading not found in record"))
        return {"name": name, "type": kind, "status": "operand_missing"}
    va, vb = float(a["y"]), float(b["y"])
    ua, pa = reading_total_uncertainty(a)
    ub, pb = reading_total_uncertainty(b)
    if ua is None or ub is None:
        findings.append((MINOR, f"derived:{name}", "operand without uncertainty — derived value has no defensible error bar"))
        ua = ua or 0.0; ub = ub or 0.0
    if kind == "ratio":
        if vb == 0:
            findings.append((MAJOR, f"derived:{name}", "ratio denominator reading is 0"))
            return {"name": name, "type": kind, "status": "division_by_zero"}
        val = va / vb
        sigma = abs(val) * math.sqrt((ua/va)**2 + (ub/vb)**2) if va != 0 else abs(ua/vb)
    elif kind == "difference":
        val = va - vb
        sigma = math.sqrt(ua*ua + ub*ub)
    else:
        findings.append((MINOR, f"derived:{name}", f"unknown derived type {kind!r}"))
        return {"name": name, "type": kind, "status": "unknown_type"}
    return {"name": name, "type": kind, "value": round(val, 6),
            "sigma_1": round(sigma, 6),
            "operands": {"a": {"value": va, "uncertainty_parts": pa},
                         "b": {"value": vb, "uncertainty_parts": pb}},
            "note": "operands are chart readings (estimates), not source data; sigma combines reading uncertainty and plotted error treated as 1-sigma equivalent"}

def validate(record):
    findings = []
    panels = record.get("panels", [])
    panel_ids = [p.get("panel_id") for p in panels]
    if not panels:
        findings.append((MAJOR, "figure", "record contains no panels"))
    # caption <-> panel matching
    cap_refs = [str(r).strip().lower() for r in record.get("caption_panel_refs", [])]
    have = [str(p).strip().lower() for p in panel_ids]
    for r in cap_refs:
        if r not in have:
            findings.append((MAJOR, "caption", f"caption references panel '{r}' which is not in the figure record"))
    for p in have:
        if cap_refs and p not in cap_refs:
            findings.append((MINOR, "caption", f"panel '{p}' is never referenced by the caption"))
    axis_summaries = {}
    for p in panels:
        pid = p.get("panel_id", "?")
        ctype = (p.get("chart_type") or "").lower()
        axes = p.get("axes", {})
        axis_summaries[pid] = {}
        for aname, axis in axes.items():
            axis_summaries[pid][aname] = check_axis(pid, aname, axis, ctype, findings)
        legend_names = {l.get("series") for l in p.get("legend", []) if isinstance(l, dict)}
        for s in p.get("series", []):
            sname = s.get("name")
            where = f"{pid}.series[{sname}]"
            if not sname:
                findings.append((MAJOR, pid, "a series has no name/label"))
                continue
            if legend_names and sname not in legend_names and not s.get("direct_label"):
                findings.append((MAJOR, where, "series is neither in the legend nor directly labelled"))
            enc = s.get("encoding", {})
            channels = [k for k, v in enc.items() if v] if isinstance(enc, dict) else []
            if channels == ["color"]:
                findings.append((MINOR, where, "series distinguished by colour only (fails in greyscale / colour-vision deficiency)"))
            readings = s.get("readings", [])
            has_err = any(isinstance(r.get("y_err"), (int, float)) for r in readings)
            if has_err and not s.get("error_definition"):
                findings.append((MAJOR, where, "error bars plotted but error_definition is missing (SD? SEM? 95% CI? — comparisons are uninterpretable)"))
            if has_err and s.get("n") is None:
                findings.append((MINOR, where, "error bars present but replicate count n not recorded"))
            for i, r in enumerate(readings):
                if not isinstance(r.get("reading_uncertainty"), (int, float)):
                    findings.append((MINOR, f"{where}.readings[{i}]", "reading has no reading_uncertainty — a chart reading without an error estimate overstates precision"))
                if not r.get("source_loc"):
                    findings.append((MINOR, f"{where}.readings[{i}]", "reading has no source_loc (where in the figure it was read)"))
        for m in p.get("significance_marks", []):
            if isinstance(m, dict) and not m.get("test"):
                findings.append((MINOR, pid, f"significance mark {m.get('mark','?')!r} without a named statistical test"))
        sb = p.get("scale_bar")
        if ctype in ("micrograph", "image") and not sb:
            findings.append((MAJOR, pid, "image panel without a scale bar record — sizes cannot be converted"))
    derived = [derive(record, d, findings) for d in record.get("derived", [])]
    majors = [f for f in findings if f[0] == MAJOR]
    return {
        "figure_id": record.get("figure_id"),
        "status": "defects_found" if majors else "ok",
        "counts": {"major": len(majors),
                   "minor": sum(1 for f in findings if f[0] == MINOR)},
        "findings": [{"severity": s, "where": w, "message": m} for s, w, m in findings],
        "axes": axis_summaries,
        "derived": derived,
        "provenance_note": "All readings are estimates read off the chart image with stated reading uncertainty; they are not the underlying source data.",
    }

def to_md(report):
    lines = [f"# Figure-record validation — {report.get('figure_id')}",
             f"Status: **{report['status']}** (major {report['counts']['major']}, minor {report['counts']['minor']})", ""]
    if report["findings"]:
        lines.append("## Findings")
        for f in report["findings"]:
            lines.append(f"- [{f['severity']}] `{f['where']}` — {f['message']}")
    else:
        lines.append("No findings.")
    if report["derived"]:
        lines += ["", "## Derived quantities (from chart readings)"]
        for d in report["derived"]:
            if "value" in d:
                lines.append(f"- {d['name']} ({d['type']}): {d['value']} ± {d['sigma_1']} (1σ, reading+plotted error combined)")
            else:
                lines.append(f"- {d['name']} ({d['type']}): {d.get('status')}")
    lines += ["", f"_{report['provenance_note']}_"]
    return "\n".join(lines) + "\n"

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("record", help="figure-record JSON file")
    ap.add_argument("--out", help="write JSON report here (default: stdout)")
    ap.add_argument("--md", help="also write a Markdown summary here")
    args = ap.parse_args()
    try:
        with open(args.record, encoding="utf-8") as fh:
            record = json.load(fh)
    except Exception as e:
        print(f"bad input: {e}", file=sys.stderr); return 2
    if not isinstance(record, dict) or "panels" not in record:
        print("bad input: record must be an object with a 'panels' list", file=sys.stderr); return 2
    report = validate(record)
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
    else:
        print(text)
    if args.md:
        with open(args.md, "w", encoding="utf-8") as fh:
            fh.write(to_md(report))
    return 1 if report["counts"]["major"] else 0

if __name__ == "__main__":
    sys.exit(main())
