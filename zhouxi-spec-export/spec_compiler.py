#!/usr/bin/env python3
"""Spec compiler: turn loose case requirements into a typed export spec.

The compiler is the first stage of the zhouxi-spec-export pipeline.  It
never guesses silently: every canonical field records which raw key
supplied it (`source_fields`), every default is listed in
`defaults_applied`, and every unrecognized raw key is dispositioned in
`ignored_raw_keys` with a reason.  The compiled spec also carries an
applicability matrix: which preflight checks apply to the target
format, so a check that cannot apply (e.g. TIFF compression on a PDF)
is concluded as not-applicable with a reason instead of being faked.
"""
import json
import os
import re

IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp")
REQ_HINT_KEYS = ("file_name", "format", "output_format", "dpi", "width_mm",
                 "width", "color_mode", "compression", "resolution")

MODE_SYNONYMS = {
    "rgb": "rgb", "srgb": "rgb", "color": "rgb", "colour": "rgb",
    "cmyk": "cmyk", "grayscale": "grayscale", "greyscale": "grayscale",
    "gray": "grayscale", "grey": "grayscale", "l": "grayscale",
    "mono": "grayscale", "black_and_white": "grayscale",
    "rgba": "rgba",
}
COMP_SYNONYMS = {
    "none": "none", "raw": "none", "uncompressed": "none",
    "lzw": "lzw", "zip": "zip", "deflate": "zip", "zlib": "zip",
    "jpeg": "jpeg", "jpg": "jpeg", "packbits": "packbits",
}
FORMAT_SYNONYMS = {"tif": "tiff", "tiff": "tiff", "pdf": "pdf", "eps": "eps",
                   "ps": "eps", "png": "png", "jpg": "jpeg", "jpeg": "jpeg"}


def _pick(raw, *names):
    for n in names:
        if isinstance(raw, dict) and raw.get(n) not in (None, ""):
            return raw[n], n
    return None, None


def _as_bool(v):
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return bool(v)
    return str(v).strip().lower() in ("true", "yes", "1", "on", "required")


def compile_spec(raw, case_id=None):
    """Compile one requirements mapping into a canonical spec dict."""
    if not isinstance(raw, dict):
        raw = {}
    # Unwrap a nested requirements/spec object, outer keys fill gaps.
    for nest_key in ("requirements", "export_spec", "spec",
                     "technical_requirements", "export_requirements"):
        if isinstance(raw.get(nest_key), dict):
            merged = dict(raw[nest_key])
            for k, v in raw.items():
                merged.setdefault(k, v)
            raw = merged
            break
    spec = {"source_fields": {}, "defaults_applied": [], "ignored_raw_keys": {}}
    used = set()

    def take(field, names, convert=None, default=None):
        v, src = _pick(raw, *names)
        if v is None:
            if default is not None:
                spec[field] = default
                spec["defaults_applied"].append(
                    {"field": field, "value": default,
                     "reason": "not present in requirements; documented default"})
            return None
        used.add(src)
        spec["source_fields"][field] = src
        spec[field] = convert(v) if convert else v
        return spec[field]

    file_name = take("file_name", ("file_name", "filename", "output_file",
                                   "output_name", "target_file", "name"))
    fmt_raw, fmt_src = _pick(raw, "format", "output_format", "file_format",
                             "target_format", "type")
    if fmt_raw is not None:
        used.add(fmt_src)
        spec["source_fields"]["format"] = fmt_src
    fmt = FORMAT_SYNONYMS.get(str(fmt_raw).lower().strip(".")) if fmt_raw else None
    if fmt is None and file_name:
        fmt = FORMAT_SYNONYMS.get(os.path.splitext(str(file_name))[1].lower().strip("."))
    if fmt is None:
        fmt = "tiff"
        spec["defaults_applied"].append(
            {"field": "format", "value": "tiff",
             "reason": "no format or file extension given"})
    spec["format"] = fmt
    if not file_name:
        file_name = "figure." + fmt
        spec["defaults_applied"].append(
            {"field": "file_name", "value": file_name,
             "reason": "file_name not given"})
    file_name = os.path.basename(str(file_name))
    if "." not in file_name:
        file_name += "." + fmt
    spec["file_name"] = file_name

    # --- physical size: normalize everything to mm -----------------------
    dpi_v, dpi_src = _pick(raw, "dpi", "resolution_dpi", "resolution",
                           "ppi", "resolution_ppi")
    if dpi_v is not None:
        used.add(dpi_src)
        spec["source_fields"]["dpi"] = dpi_src
    dpi = int(float(dpi_v)) if dpi_v is not None else 300
    if dpi_v is None:
        spec["defaults_applied"].append(
            {"field": "dpi", "value": 300, "reason": "dpi not given"})
    spec["dpi"] = dpi

    width_mm = height_mm = None
    w_in, w_in_src = _pick(raw, "width_in", "width_inches", "width_inch")
    h_in, h_in_src = _pick(raw, "height_in", "height_inches", "height_inch")
    w_cm, w_cm_src = _pick(raw, "width_cm")
    h_cm, h_cm_src = _pick(raw, "height_cm")
    w_mm, w_mm_src = _pick(raw, "width_mm", "physical_width_mm")
    h_mm, h_mm_src = _pick(raw, "height_mm", "physical_height_mm")
    w_any, w_any_src = _pick(raw, "width", "physical_width", "page_width")
    h_any, h_any_src = _pick(raw, "height", "physical_height", "page_height")
    unit_v, unit_src = _pick(raw, "unit", "size_unit", "units", "dimension_unit")
    if unit_src:
        used.add(unit_src)
    unit = str(unit_v or "mm").lower()
    if w_in is not None and h_in is not None:
        width_mm, height_mm = float(w_in) * 25.4, float(h_in) * 25.4
        spec["source_fields"]["width_mm"], spec["source_fields"]["height_mm"] = w_in_src, h_in_src
        used.update({w_in_src, h_in_src})
    elif w_cm is not None and h_cm is not None:
        width_mm, height_mm = float(w_cm) * 10, float(h_cm) * 10
        spec["source_fields"]["width_mm"], spec["source_fields"]["height_mm"] = w_cm_src, h_cm_src
        used.update({w_cm_src, h_cm_src})
    elif w_mm is not None and h_mm is not None:
        width_mm, height_mm = float(w_mm), float(h_mm)
        spec["source_fields"]["width_mm"], spec["source_fields"]["height_mm"] = w_mm_src, h_mm_src
        used.update({w_mm_src, h_mm_src})
    elif w_any is not None and h_any is not None:
        w, h = float(w_any), float(h_any)
        if unit in ("cm", "centimeter", "centimeters"):
            w, h = w * 10, h * 10
        elif unit in ("in", "inch", "inches"):
            w, h = w * 25.4, h * 25.4
        elif unit in ("px", "pixel", "pixels"):
            w, h = w / dpi * 25.4, h / dpi * 25.4
        elif unit in ("pt", "point", "points"):
            w, h = w * 25.4 / 72, h * 25.4 / 72
        width_mm, height_mm = w, h
        spec["source_fields"]["width_mm"], spec["source_fields"]["height_mm"] = w_any_src, h_any_src
        used.update({w_any_src, h_any_src})
    if width_mm is None:
        width_mm, height_mm = 85.0, 60.0
        spec["defaults_applied"].append(
            {"field": "width_mm/height_mm", "value": [85.0, 60.0],
             "reason": "no physical size given; single-column default"})
    spec["width_mm"] = round(float(width_mm), 3)
    spec["height_mm"] = round(float(height_mm), 3)
    spec["width_in"] = spec["width_mm"] / 25.4
    spec["height_in"] = spec["height_mm"] / 25.4
    spec["expected_pixel_width"] = round(spec["width_in"] * dpi)
    spec["expected_pixel_height"] = round(spec["height_in"] * dpi)

    mode_v = take("color_mode", ("color_mode", "colour_mode", "mode",
                                 "color_space", "colour_space", "colorspace"))
    if mode_v is not None:
        spec["color_mode"] = MODE_SYNONYMS.get(
            str(mode_v).lower().replace(" ", "_"), str(mode_v).lower())
    else:
        spec["color_mode"] = "rgb"
        spec["defaults_applied"].append(
            {"field": "color_mode", "value": "rgb", "reason": "color_mode not given"})
    comp_v = take("compression", ("compression", "compress", "tiff_compression"))
    if comp_v is not None:
        spec["compression"] = COMP_SYNONYMS.get(str(comp_v).lower(), str(comp_v).lower())
        spec["compression_mandated"] = True
    else:
        spec["compression"] = "lzw" if fmt == "tiff" else None
        spec["compression_mandated"] = False
        if fmt == "tiff":
            spec["defaults_applied"].append(
                {"field": "compression", "value": "lzw",
                 "reason": "compression not mandated; lossless default, "
                           "repair loop may switch if file size demands"})
    take("font", ("font", "font_family", "typeface", "font_name"))
    if spec.get("font"):
        spec["font"] = str(spec["font"]).strip()
    tr = take("transparent", ("transparent", "transparency", "alpha",
                              "transparent_background"))
    spec["transparent"] = _as_bool(tr) if tr is not None else False
    if tr is None:
        spec["defaults_applied"].append(
            {"field": "transparent", "value": False, "reason": "transparency not given"})
    lw = take("min_linewidth_pt", ("min_linewidth_pt", "min_line_width_pt",
                                   "minimum_linewidth_pt", "line_width_pt",
                                   "min_line_width", "minimum_line_width_pt"))
    spec["min_linewidth_pt"] = float(lw) if lw is not None else None
    fs = take("min_font_size_pt", ("min_font_size_pt", "minimum_font_size_pt",
                                   "min_text_size_pt"))
    spec["min_font_size_pt"] = float(fs) if fs is not None else None
    mb, mb_src = _pick(raw, "max_file_size_mb", "max_size_mb")
    kb = take("max_file_size_kb", ("max_file_size_kb", "max_size_kb",
                                   "file_size_limit_kb", "max_file_size"))
    if kb is not None:
        spec["max_file_size_kb"] = float(kb)
    elif mb is not None:
        used.add(mb_src)
        spec["source_fields"]["max_file_size_kb"] = mb_src
        spec["max_file_size_kb"] = float(mb) * 1024
    else:
        spec["max_file_size_kb"] = None
    ef = take("embed_fonts", ("embed_fonts", "font_embedding",
                              "fonts_embedded", "embed_font"))
    spec["embed_fonts"] = _as_bool(ef) if ef is not None else (fmt in ("pdf", "eps"))
    pv = take("preserve_vector", ("preserve_vector", "vector", "keep_vector",
                                  "vector_preserved"))
    spec["preserve_vector"] = _as_bool(pv) if pv is not None else (fmt in ("pdf", "eps"))
    rd = take("min_raster_dpi", ("min_raster_dpi", "raster_dpi",
                                 "min_effective_dpi", "effective_dpi"))
    spec["min_raster_dpi"] = int(float(rd)) if rd is not None else dpi

    # Tolerances: a physical size is exact to sub-mm; pixel dims allow the
    # rounding a renderer applies when inches x dpi is fractional.
    spec["tolerances"] = {"size_mm": 1.0, "pixels": 2, "dpi": 1.0,
                          "linewidth_pt": 0.02}
    spec["applicability"] = applicability_matrix(spec)
    for k in raw:
        if k not in used and k not in ("requirements", "export_spec", "spec",
                                       "technical_requirements",
                                       "export_requirements"):
            spec["ignored_raw_keys"][k] = (
                "not a recognized export-spec field; carried in raw "
                "requirements record, no check derived from it")
    if case_id is not None:
        spec["case_id"] = case_id
    return spec


def applicability_matrix(spec):
    """Which preflight checks apply, and why the others do not."""
    fmt = spec["format"]
    raster = fmt in ("tiff", "png", "jpeg")
    matrix = {
        "format": (True, "always"),
        "readable": (True, "always"),
        "dual_reader_agreement": (True, "two independent readers per format"),
        "physical_width_mm": (True, "always"),
        "physical_height_mm": (True, "always"),
        "pixel_width": (raster, "pixel dimensions exist only for raster formats"),
        "pixel_height": (raster, "pixel dimensions exist only for raster formats"),
        "dpi": (True, "TIFF dpi tag, or effective raster dpi for vector formats"),
        "color_mode": (True, "always"),
        "compression": (fmt == "tiff", "compression tag exists only in TIFF"),
        "file_size_kb": (spec.get("max_file_size_kb") is not None,
                         "no file-size limit given"),
        "fonts_embedded": (fmt in ("pdf", "eps") and bool(spec.get("embed_fonts")),
                           "font embedding applies to PDF/EPS when required"),
        "font_family": (bool(spec.get("font")), "no font family required"),
        "glyph_coverage": (True, "every rendered character must have a glyph"),
        "min_linewidth_pt": (spec.get("min_linewidth_pt") is not None,
                             "no minimum line width required"),
        "min_font_size_pt": (spec.get("min_font_size_pt") is not None,
                             "no minimum font size required"),
        "vector_preserved": (fmt in ("pdf", "eps") and bool(spec.get("preserve_vector")),
                             "vector preservation applies to PDF/EPS"),
        "transparency": (True, "transparency requirement is always decidable"),
        "text_presence": (True, "expected labels must survive export"),
        "text_clipping": (True, "no artist may overflow the canvas"),
        "content_nonblank": (True, "export must not be blank"),
        "raster_effective_dpi": (True,
                                 "applies when the figure embeds raster data; "
                                 "concluded not-applicable per-job otherwise"),
    }
    return {k: {"applicable": bool(v[0]), "reason": v[1]} for k, v in matrix.items()}


# --------------------------------------------------------------------------
# Case loading: find case_id, contract, requirements and figure source(s).
# --------------------------------------------------------------------------

def _load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def contract_fields(case):
    """Output-contract field names, verbatim, from a case mapping."""
    if not isinstance(case, dict):
        return []
    oc = case.get("output_contract") or case.get("contract") or []
    if isinstance(oc, dict):
        fields = oc.get("fields") or oc.get("required_fields") or list(oc.keys())
    elif isinstance(oc, list):
        fields = oc
    else:
        fields = []
    out = []
    for f in fields:
        if isinstance(f, dict):
            name = f.get("name") or f.get("field") or f.get("key")
            if name:
                out.append(str(name))
        elif isinstance(f, str):
            out.append(f)
    return out


def _looks_like_requirements(obj):
    return isinstance(obj, dict) and sum(1 for k in REQ_HINT_KEYS if k in obj) >= 2


def _figure_score(path):
    try:
        text = open(path, encoding="utf-8", errors="replace").read()
    except OSError:
        return -1
    score = 0
    if "make_figure" in text:
        score += 4
    if "matplotlib" in text or "pyplot" in text:
        score += 2
    if re.search(r"\bfig\b\s*=", text) or "subplots" in text:
        score += 1
    return score


def load_case(case_path, task_path, input_dir):
    """Return (case_dict, jobs, inventory).

    jobs: [{job_id, requirements_raw, requirements_source, figure_path,
            figure_kind}] — one job per figure/requirements pair.
    inventory: every input file dispositioned exactly once.
    """
    case = {}
    inventory = []
    case_ok = False
    if case_path and os.path.isfile(case_path):
        try:
            case = _load_json(case_path)
            case_ok = isinstance(case, dict)
        except (OSError, ValueError):
            case = {}
    case_id = case.get("case_id") or case.get("id") or case.get("caseId")

    files = []
    if input_dir and os.path.isdir(input_dir):
        for root, _dirs, names in os.walk(input_dir):
            for n in sorted(names):
                files.append(os.path.join(root, n))
    rel = lambda p: os.path.relpath(p, input_dir) if input_dir else p

    req_candidates = []   # (path, obj)
    fig_candidates = []   # (path, score)
    img_candidates = []
    disposition = {}
    for p in files:
        name = os.path.basename(p)
        if case_path and os.path.abspath(p) == os.path.abspath(case_path):
            disposition[p] = ("case_metadata", "the case file itself")
            continue
        if task_path and os.path.abspath(p) == os.path.abspath(task_path):
            disposition[p] = ("task_description", "the task statement")
            continue
        if name.lower().endswith(".json"):
            try:
                obj = _load_json(p)
            except (OSError, ValueError):
                disposition[p] = ("unreadable_json", "JSON parse failed")
                continue
            inner = obj.get("requirements") if isinstance(obj, dict) else None
            if _looks_like_requirements(obj) or _looks_like_requirements(inner or {}):
                req_candidates.append((p, obj))
                disposition[p] = ("requirements_candidate", "contains export-spec fields")
            else:
                disposition[p] = ("json_not_requirements",
                                  "JSON without export-spec fields")
        elif name.lower().endswith(".py"):
            s = _figure_score(p)
            if s > 0:
                fig_candidates.append((p, s))
                disposition[p] = ("figure_candidate", f"figure score {s}")
            else:
                disposition[p] = ("python_not_figure",
                                  "no matplotlib figure construction found")
        elif os.path.splitext(name)[1].lower() in IMAGE_EXTS:
            img_candidates.append(p)
            disposition[p] = ("image_candidate", "raster source candidate")
        else:
            disposition[p] = ("other_material", "not a requirements or figure file")

    # Case-embedded requirements / figure references win over scanning.
    embedded_req = None
    for key in ("requirements", "export_spec", "spec", "technical_requirements",
                "export_requirements", "config"):
        if _looks_like_requirements(case.get(key) or {}):
            embedded_req = case[key]
            break
    if embedded_req is None and _looks_like_requirements(case):
        embedded_req = {k: case[k] for k in case if k in REQ_HINT_KEYS or
                        k in ("font", "transparent", "min_linewidth_pt",
                              "max_file_size_kb", "height_mm", "height",
                              "height_in", "height_cm", "unit", "embed_fonts",
                              "preserve_vector", "min_font_size_pt")}

    def resolve_ref(ref):
        if not isinstance(ref, str) or not ref:
            return None
        for cand in (ref, os.path.join(input_dir or "", ref),
                     os.path.join(input_dir or "", os.path.basename(ref))):
            if cand and os.path.isfile(cand):
                return cand
        return None

    jobs = []
    pairs = case.get("figures") or case.get("jobs") or case.get("exports")
    if isinstance(pairs, list) and pairs:
        for i, pair in enumerate(pairs):
            if not isinstance(pair, dict):
                continue
            req = pair.get("requirements") or pair.get("spec") or pair
            req_ref = resolve_ref(pair.get("requirements_file") or pair.get("config"))
            if req_ref:
                try:
                    req = _load_json(req_ref)
                except (OSError, ValueError):
                    pass
            fig_ref = resolve_ref(pair.get("figure_script") or pair.get("script")
                                  or pair.get("figure") or pair.get("source"))
            jobs.append({"job_id": pair.get("job_id") or f"job-{i + 1}",
                         "requirements_raw": req if isinstance(req, dict) else {},
                         "requirements_source": req_ref or "case.figures[]",
                         "figure_path": fig_ref,
                         "figure_kind": "image" if fig_ref and
                         os.path.splitext(fig_ref)[1].lower() in IMAGE_EXTS else "script"})
    if not jobs:
        req_raw, req_src = None, None
        req_ref = resolve_ref(case.get("requirements_file") or case.get("config_file")
                              or case.get("requirements_path"))
        if req_ref:
            try:
                req_raw, req_src = _load_json(req_ref), req_ref
            except (OSError, ValueError):
                pass
        if req_raw is None and embedded_req is not None:
            req_raw, req_src = embedded_req, "case.json embedded requirements"
        if req_raw is None and req_candidates:
            req_raw, req_src = req_candidates[0][1], req_candidates[0][0]
        fig_ref = resolve_ref(case.get("figure_script") or case.get("script")
                              or case.get("figure") or case.get("source_script")
                              or case.get("figure_path"))
        fig_kind = "script"
        if fig_ref is None and fig_candidates:
            fig_ref = max(fig_candidates, key=lambda t: t[1])[0]
        if fig_ref is None and img_candidates:
            fig_ref, fig_kind = img_candidates[0], "image"
        if fig_ref and os.path.splitext(fig_ref)[1].lower() in IMAGE_EXTS:
            fig_kind = "image"
        jobs.append({"job_id": "job-1",
                     "requirements_raw": req_raw if isinstance(req_raw, dict) else {},
                     "requirements_source": req_src or "none found",
                     "figure_path": fig_ref,
                     "figure_kind": fig_kind})

    used_reqs = {os.path.abspath(j["requirements_source"]) for j in jobs
                 if j["requirements_source"] and os.path.isfile(str(j["requirements_source"]))}
    used_figs = {os.path.abspath(j["figure_path"]) for j in jobs if j["figure_path"]}
    for p in files:
        kind, reason = disposition.get(p, ("other_material", ""))
        if os.path.abspath(p) in used_reqs:
            kind, reason = "used_as_requirements", "selected as the export spec source"
        elif os.path.abspath(p) in used_figs:
            kind, reason = "used_as_figure_source", "selected as the figure source"
        inventory.append({"file": rel(p), "disposition": kind, "reason": reason})
    case["_case_file_ok"] = case_ok
    case["_case_id_resolved"] = str(case_id) if case_id else None
    return case, jobs, inventory
