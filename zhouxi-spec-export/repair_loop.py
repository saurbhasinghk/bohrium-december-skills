#!/usr/bin/env python3
"""Closed-loop repair: render -> measure -> diagnose -> fix -> re-render.

Unlike a one-shot export, every failed check is mapped to a concrete
repair action and the loop re-renders from a freshly loaded figure
(so fixes never stack on a mutated artist tree).  The best round —
most checks passed, then smallest file — is delivered.  Failures
that cannot be repaired honestly (missing font, low-resolution
raster source, EPS transparency) are concluded as failures with
remediation text, never edited into passes.
"""
import copy
import os
import shutil

import figure_audit
import readers
import renderers

# check name -> (repairable?, repair description)
REPAIR_MAP = {
    "physical_width_mm": (True, "re-render at exact size with pad_inches=0"),
    "physical_height_mm": (True, "re-render at exact size with pad_inches=0"),
    "pixel_width": (True, "re-render at exact size x dpi"),
    "pixel_height": (True, "re-render at exact size x dpi"),
    "dpi": (True, "re-render at the required dpi"),
    "color_mode": (True, "re-run colorspace conversion and re-measure"),
    "compression": (True, "rewrite TIFF with the required compression"),
    "fonts_embedded": (True, "re-export with fonttype=42 embedding"),
    "font_family": (False, "font must be installed or a substitute approved"),
    "glyph_coverage": (True, "route affected text to a glyph-complete font"),
    "min_linewidth_pt": (True, "raise sub-minimum strokes and re-export"),
    "min_font_size_pt": (True, "raise small text and re-export"),
    "vector_preserved": (True, "re-export via the vector backend"),
    "transparency": (True, "adjust alpha handling and re-export"),
    "text_presence": (True, "re-export keeping text as text"),
    "text_clipping": (True, "constrained layout / font shrink / margins"),
    "content_nonblank": (False, "figure script produced no visible content"),
    "file_size_kb": (True, "switch to a smaller lossless compression when allowed"),
    "raster_effective_dpi": (False, "source raster resolution cannot be fabricated"),
    "dual_reader_agreement": (True, "re-export and re-measure"),
    "readable": (True, "re-export"),
    "format": (True, "re-export in the required format"),
}


def _score(checks):
    return sum(1 for c in checks.values() if c["pass"])


def run_job(job, spec, work_dir, out_dir, max_rounds=3, overrides=None):
    """Export one job with repair rounds. Returns a summary dict."""
    overrides = overrides or {}
    staging_dir = os.path.join(work_dir, "staging", job["job_id"])
    os.makedirs(staging_dir, exist_ok=True)
    os.makedirs(out_dir, exist_ok=True)
    rounds = []
    best = None  # (score, -size, staging_path, measured, agreement, checks, audit, notes)
    figure_path = job.get("figure_path")
    if overrides.get("figure_script"):
        figure_path = overrides["figure_script"]
    if not figure_path or not os.path.isfile(str(figure_path)):
        return {"job_id": job["job_id"], "ok": False,
                "error": f"figure source not found: {figure_path}",
                "rounds": rounds, "all_pass": False, "failed_checks": ["figure_source"]}

    for rnd in range(1, max_rounds + 1):
        staging_path = os.path.join(staging_dir, f"round{rnd}-{spec['file_name']}")
        try:
            if job.get("figure_kind") == "image":
                audit = figure_audit.audit_image_source(figure_path, spec)
                notes = renderers.render_image_source(figure_path, spec, staging_path)
                fix_log = ["raster source: no artist fixes applicable"]
            else:
                fig = figure_audit.load_figure(figure_path)
                inv = figure_audit.inventory(fig, spec)
                audit, fix_log = figure_audit.apply_fixes(fig, spec, inv)
                notes = renderers.render_figure(fig, spec, staging_path)
                import matplotlib.pyplot as plt
                plt.close(fig)
            measured, _secondary, agreement = readers.measure_file(
                staging_path, spec["format"])
            built = readers.build_checks(spec, measured, agreement, audit)
        except Exception as exc:  # concluded failure, loop reports it
            rounds.append({"round": rnd, "error": f"{type(exc).__name__}: {exc}",
                           "conclusion": "render_or_measure_failed"})
            continue
        entry = {"round": rnd, "score": _score(built["checks"]),
                 "checks_total": len(built["checks"]),
                 "failed_checks": built["failed_checks"],
                 "fixes_applied": fix_log, "render_notes": notes}
        rounds.append(entry)
        candidate = (entry["score"], -measured["file_size_kb"], staging_path,
                     measured, agreement, built, audit, notes)
        if best is None or candidate[:2] > best[:2]:
            best = candidate
        if built["all_pass"]:
            break
        repairable = [c for c in built["failed_checks"]
                      if REPAIR_MAP.get(c, (False, ""))[0]]
        entry["repair_plan"] = {c: REPAIR_MAP[c][1] for c in built["failed_checks"]}
        if not repairable:
            entry["conclusion"] = ("remaining failures are not repairable "
                                   "honestly; stopping the loop")
            break
        # File-size repair when compression is not mandated: try zip next.
        if "file_size_kb" in built["failed_checks"] and not spec.get("compression_mandated") \
                and spec["format"] == "tiff" and spec.get("compression") != "zip":
            spec = copy.deepcopy(spec)
            spec["compression"] = "zip"
            entry["repair_plan"]["file_size_kb"] += " (compression switched to zip)"

    if best is None:
        return {"job_id": job["job_id"], "ok": False,
                "error": "every render round failed; see rounds",
                "rounds": rounds, "all_pass": False,
                "failed_checks": ["render_failed"]}
    _score_v, _neg_size, staging_path, measured, agreement, built, audit, notes = best
    final_path = os.path.join(out_dir, spec["file_name"])
    shutil.copyfile(staging_path, final_path)
    # Re-measure the delivered copy so preflight describes the real file.
    measured, secondary, agreement = readers.measure_file(final_path, spec["format"])
    built = readers.build_checks(spec, measured, agreement, audit)
    preflight = {
        "file": spec["file_name"],
        "job_id": job["job_id"],
        "spec": {k: spec.get(k) for k in ("file_name", "format", "width_mm",
                                      "height_mm", "dpi", "color_mode",
                                      "compression", "font", "transparent",
                                      "min_linewidth_pt", "min_font_size_pt",
                                      "max_file_size_kb", "embed_fonts",
                                      "preserve_vector", "min_raster_dpi")},
        "checks": built["checks"],
        "not_applicable_checks": built["not_applicable_checks"],
        "all_pass": built["all_pass"],
        "failed_checks": built["failed_checks"],
        "measured_raw": _jsonable(measured),
        "second_reader": _jsonable(secondary),
        "dual_reader": agreement,
        "figure_audit": _jsonable(audit),
        "repair_history": rounds,
        "render_notes": notes,
        "conclusions": {
            name: ("PASS — " + c["verdict"] if c["pass"]
                   else "FAIL — " + c["verdict"] + " | fix: "
                   + c.get("remediation", "see check remediation"))
            for name, c in built["checks"].items()},
    }
    return {"job_id": job["job_id"], "ok": True, "output_file": spec["file_name"],
            "output_path": final_path, "preflight": preflight,
            "all_pass": built["all_pass"], "failed_checks": built["failed_checks"],
            "rounds": rounds, "audit": audit, "measured": measured}


def audit_existing_file(path, spec, audit=None):
    """Read-only preflight of an existing file (no re-export)."""
    if audit is None:
        audit = {"expected_texts": [], "required_font_available": None,
                 "font_families_actual": [],
                 "glyph_coverage": {"checked": 0, "missing": []},
                 "min_linewidth_after_fix_pt": None,
                 "min_font_size_after_fix_pt": None,
                 "clipping_overflow_after_fix_px": 0,
                 "min_raster_effective_dpi": None}
    measured, secondary, agreement = readers.measure_file(path, spec["format"])
    built = readers.build_checks(spec, measured, agreement, audit)
    return {"file": os.path.basename(path), "checks": built["checks"],
            "not_applicable_checks": built["not_applicable_checks"],
            "all_pass": built["all_pass"],
            "failed_checks": built["failed_checks"],
            "measured_raw": _jsonable(measured),
            "conclusions": {
                name: ("PASS — " + c["verdict"] if c["pass"]
                       else "FAIL — " + c["verdict"] + " | fix: "
                       + c.get("remediation", ""))
                for name, c in built["checks"].items()}}


def _jsonable(obj):
    if isinstance(obj, dict):
        return {str(k): _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_jsonable(v) for v in obj]
    if isinstance(obj, (str, int, float, bool)) or obj is None:
        return obj
    return str(obj)
