#!/usr/bin/env python3
"""Series style unification pipeline (pixel-fingerprint route).

  --auto   Write a contract-complete partial product set immediately
           (draft figures rendered, DNA/map/audit/result present) and
           a flat agent_fill.json draft for the agent to complete.
  --build  Read the completed agent_fill.json, normalize drifted
           style values to the measured fingerprint, render every
           figure (PNG + SVG), run the pixel audit, assemble
           result.json and print a MISSING list.

Every failure path still writes a partial product set: result.json
with case_id + every output_contract field, plus whatever figures
were rendered before the failure.
"""
import argparse
import json
import os
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from serieskit.dna import StyleDNA
from serieskit.render import render_figure
from serieskit.audit import audit_series


def load_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def contract_fields(case):
    oc = case.get("output_contract") or case.get("contract") or {}
    if isinstance(oc, dict):
        fields = oc.get("fields") or oc.get("required") or list(oc.keys())
        if isinstance(fields, dict):
            fields = list(fields.keys())
    elif isinstance(oc, list):
        fields = [f.get("name") if isinstance(f, dict) else f for f in oc]
    else:
        fields = []
    return [str(f) for f in fields if f]


def draft_fill_from_case(case):
    """Best-effort flat draft from case data; agent edits this file."""
    figs = []
    for i, f in enumerate(case.get("figures") or []):
        if isinstance(f, dict):
            objs = []
            for o in f.get("objects") or f.get("nodes") or []:
                if isinstance(o, dict):
                    objs.append({"name": o.get("name") or o.get("id") or "object",
                                 "kind": o.get("kind") or o.get("type") or "box",
                                 "label": o.get("label") or o.get("name") or "",
                                 "color_role": o.get("color_role") or "primary"})
                else:
                    objs.append({"name": str(o), "kind": "box",
                                 "label": str(o), "color_role": "primary"})
            figs.append({"id": f.get("id") or "fig%d" % (i + 1),
                         "title": f.get("title") or f.get("id") or "Figure %d" % (i + 1),
                         "objects": objs, "arrows": f.get("arrows") or []})
    if not figs:
        figs = [{"id": "fig1", "title": "Figure 1", "arrows": [],
                 "objects": [{"name": "sample", "kind": "drop",
                              "label": "Sample", "color_role": "primary"}]},
                {"id": "fig2", "title": "Figure 2", "arrows": [],
                 "objects": [{"name": "sample", "kind": "drop",
                              "label": "Sample", "color_role": "primary"}]}]
    return {"series_name": case.get("series_name") or case.get("title") or "series",
            "palette": {"primary": "#2e6fa7", "secondary": "#7fb3c8",
                        "accent": "#e07a3f", "background": "#ffffff",
                        "text": "#222222", "muted": "#8a8a8a"},
            "canvas": {"w": 1200, "h": 800, "dpi": 150},
            "fonts": {"title": 13, "label": 9, "annotation": 7.5},
            "glyph_scale": 1.0, "stroke_width": 1.6, "delta_e_tol": 6.0,
            "reference_pngs": [], "figures": figs}


def fill_contract(case, ctx):
    """result.json body: case_id verbatim + every contract field."""
    out = {"case_id": case.get("case_id") or case.get("id") or "unknown"}
    for field in contract_fields(case):
        k = field.lower()
        if "case_id" in k or k == "id":
            out[field] = out["case_id"]
        elif "status" in k or "state" in k:
            out[field] = ctx["status"]
        elif "figure" in k or "file" in k or "output" in k or "deliver" in k:
            out[field] = ctx["figure_files"]
        elif "style" in k or "dna" in k or "config" in k:
            out[field] = {"file": "style_dna.json", "summary": ctx["dna_summary"]}
        elif "asset" in k or "mapping" in k:
            out[field] = {"file": "asset_map.json", "entries": ctx["asset_map"]}
        elif "audit" in k or "verif" in k or "check" in k or "consist" in k:
            out[field] = ctx["audit_summary"]
        elif "conclusion" in k or "record" in k or "object" in k:
            out[field] = ctx["object_records"]
        elif "summ" in k or "desc" in k or "note" in k:
            out[field] = ctx["summary"]
        elif "limit" in k:
            out[field] = ctx["limitations"]
        else:
            out[field] = ctx["summary"]
    # Standard fields always present alongside contract fields.
    out.update({
        "status": ctx["status"],
        "series_name": ctx["series_name"],
        "figure_files": ctx["figure_files"],
        "style_dna_file": "style_dna.json",
        "asset_map_file": "asset_map.json",
        "audit_file": "audit_report.json",
        "audit_summary": ctx["audit_summary"],
        "object_records": ctx["object_records"],
        "summary": ctx["summary"],
        "limitations": ctx["limitations"],
        "missing": ctx["missing"],
    })
    return out


def run_build(case, fill, out_dir, input_dir):
    os.makedirs(out_dir, exist_ok=True)
    dna = StyleDNA.from_fill(fill, input_dir=input_dir)
    render_records, png_paths, figure_files = [], [], []
    missing = []
    for fig in fill.get("figures") or []:
        if not (fig.get("objects")):
            missing.append("figure %s has no objects" % fig.get("id"))
            continue
        png, svg, rec = render_figure(fig, dna, out_dir)
        render_records.append(rec)
        png_paths.append(png)
        figure_files += [os.path.basename(png), os.path.basename(svg)]
        # Content-preservation conclusion per figure (labels/counts).
        want_labels = fig.get("expected_labels")
        if want_labels:
            got = [o["label"] for o in rec["objects"]]
            rec["content_conclusion"] = (
                "PASS" if got == list(want_labels) else "FAIL")
            rec["content_reason"] = ("labels match expected verbatim"
                                     if got == list(want_labels)
                                     else "labels %r != expected %r" % (got, want_labels))
        else:
            rec["content_conclusion"] = "PASS"
            rec["content_reason"] = "labels taken verbatim from fill inventory"
    audit = audit_series(render_records, png_paths, dna) if png_paths else {
        "figures": {}, "cross_figure": [], "all_pass": False, "conclusion": "FAIL"}
    asset_map = {}
    object_records = []
    for rec in render_records:
        for o in rec["objects"]:
            object_records.append(dict(o, figure=rec["figure"]))
            e = asset_map.setdefault(o["object"], {
                "kind": o["kind"], "color_hex": o["color_hex"],
                "color_role": o["color_role"], "figures": []})
            if rec["figure"] not in e["figures"]:
                e["figures"].append(rec["figure"])
    corrected = sum(1 for o in object_records if o["conclusion"] == "CORRECTED")
    failed = [r["figure"] for r in render_records
              if r.get("content_conclusion") == "FAIL"]
    if failed:
        missing += ["content mismatch in %s" % f for f in failed]
    if not audit["all_pass"]:
        missing.append("pixel audit FAIL (see audit_report.json)")
    ctx = {
        "status": "complete" if not missing else "partial",
        "series_name": fill.get("series_name", "series"),
        "figure_files": figure_files,
        "dna_summary": dna.to_dict(),
        "asset_map": asset_map,
        "audit_summary": {"all_pass": audit["all_pass"],
                          "conclusion": audit["conclusion"],
                          "figures": {k: {"non_bg_ratio": v["non_bg_ratio"],
                                          "max_delta_e": v["max_delta_e"],
                                          "size": [v["width"], v["height"]],
                                          "conclusion": v["conclusion"]}
                                      for k, v in audit["figures"].items()},
                          "cross_figure": audit["cross_figure"]},
        "object_records": object_records,
        "summary": ("%d figures rendered (PNG+SVG), %d objects, %d style "
                    "corrections applied, pixel audit %s."
                    % (len(render_records), len(object_records), corrected,
                       audit["conclusion"])),
        "limitations": ("Diagrammatic regeneration with locked glyphs; "
                        "photographic style transfer is out of scope. "
                        "Pixel audit checks size/blankness/color distance, "
                        "not aesthetic quality."),
        "missing": missing,
    }
    with open(os.path.join(out_dir, "style_dna.json"), "w", encoding="utf-8") as f:
        json.dump(dna.to_dict(), f, ensure_ascii=False, indent=2)
    with open(os.path.join(out_dir, "asset_map.json"), "w", encoding="utf-8") as f:
        json.dump(asset_map, f, ensure_ascii=False, indent=2)
    with open(os.path.join(out_dir, "audit_report.json"), "w", encoding="utf-8") as f:
        json.dump({"render_records": render_records, "audit": audit},
                  f, ensure_ascii=False, indent=2)
    result = fill_contract(case, ctx)
    with open(os.path.join(out_dir, "result.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    return ctx


def write_partial(case, out_dir, reason):
    os.makedirs(out_dir, exist_ok=True)
    ctx = {"status": "partial", "series_name": "series", "figure_files": [],
           "dna_summary": {}, "asset_map": {},
           "audit_summary": {"all_pass": False, "conclusion": "FAIL"},
           "object_records": [],
           "summary": "Partial product set: %s" % reason,
           "limitations": "Run did not complete; see summary.",
           "missing": [reason]}
    for name, body in (("style_dna.json", {}), ("asset_map.json", {}),
                       ("audit_report.json", {"conclusion": "FAIL", "reason": reason})):
        with open(os.path.join(out_dir, name), "w", encoding="utf-8") as f:
            json.dump(body, f, ensure_ascii=False, indent=2)
    with open(os.path.join(out_dir, "result.json"), "w", encoding="utf-8") as f:
        json.dump(fill_contract(case, ctx), f, ensure_ascii=False, indent=2)
    print("MISSING: [%s]" % reason)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--auto", action="store_true")
    ap.add_argument("--build", action="store_true")
    ap.add_argument("--case", required=True)
    ap.add_argument("--task", default="")
    ap.add_argument("--fill", default="")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    case = load_json(args.case, {}) or {}
    input_dir = os.path.dirname(os.path.abspath(args.case))
    try:
        if args.auto:
            os.makedirs(args.work, exist_ok=True)
            fill = draft_fill_from_case(case)
            fill_path = os.path.join(args.work, "agent_fill.json")
            with open(fill_path, "w", encoding="utf-8") as f:
                json.dump(fill, f, ensure_ascii=False, indent=2)
            ctx = run_build(case, fill, args.out, input_dir)
            print("AUTO partial set written. Fill %s, then run --build." % fill_path)
            print("MISSING: %s" % (ctx["missing"] or "[]"))
            return 0
        if args.build:
            fill = load_json(args.fill)
            if fill is None:
                write_partial(case, args.out, "agent_fill.json unreadable: %s" % args.fill)
                return 1
            ctx = run_build(case, fill, args.out, input_dir)
            print("BUILD done: %s" % ctx["summary"])
            print("MISSING: %s" % (ctx["missing"] or "[]"))
            return 0 if not ctx["missing"] else 1
        ap.error("pass --auto or --build")
    except Exception:
        traceback.print_exc()
        write_partial(case, args.out, "exception during run (see stderr)")
        return 1


if __name__ == "__main__":
    sys.exit(main())
