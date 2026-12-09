#!/usr/bin/env python3
"""zhouxi-spec-export pipeline CLI.

Modes:
  --auto   compile specs, export with the repair loop, write the full
           product set (exported file(s), preflight.json, result.json)
           plus one flat review file for the agent.
  build    re-run applying review_flat.json adjudications.
  verify   re-measure delivered files and check preflight truthfulness
           and result.json contract completeness (exit 1 on FAIL).
  audit    read-only preflight of an existing file against a spec.

Exit codes: 0 whenever result.json was written (even for an honest
partial); 1 only for verify FAIL; 2 when the output dir is unwritable.
A mis-pointed input directory never overwrites a completed output set.
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import repair_loop  # noqa: E402
import spec_compiler  # noqa: E402

CONTRACT_SYNONYMS = {
    "exported_file": "output_file", "output_file": "output_file",
    "file_name": "output_file", "artwork": "output_file",
    "export_file": "output_file", "figure_file": "output_file",
    "preflight": "preflight_file", "preflight_file": "preflight_file",
    "preflight_report": "preflight", "preflight_results": "preflight",
    "all_pass": "all_pass", "passed": "all_pass",
    "failed_checks": "failed_checks", "failures": "failed_checks",
    "checks": "checks", "check_results": "checks",
    "measured": "measured_summary", "measured_summary": "measured_summary",
    "measurements": "measured_summary",
    "notes": "notes", "note": "notes", "remarks": "notes",
    "status": "status", "case_id": "case_id",
    "spec": "spec_used", "spec_used": "spec_used",
    "requirements": "spec_used", "uncertainties": "uncertainties",
    "limitations": "uncertainties", "conclusions": "conclusions",
    "repair_history": "repair_history", "outputs": "exported_files",
    "exported_files": "exported_files", "output_files": "exported_files",
}


def _write_json(path, obj):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


def _existing_good_output(out_dir):
    rp = os.path.join(out_dir, "result.json")
    if not os.path.isfile(rp):
        return None
    try:
        result = json.load(open(rp, encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if result.get("status") != "completed":
        return None
    files = result.get("exported_files") or [result.get("output_file")]
    if all(f and os.path.isfile(os.path.join(out_dir, str(f))) for f in files):
        return result
    return None


def _fill_contract(result, contract):
    """Fill every contract field verbatim; unfillable stay null + listed."""
    unfilled = []
    for field in contract:
        if field in result and result[field] is not None:
            continue
        canon = CONTRACT_SYNONYMS.get(field)
        if canon and result.get(canon) is not None:
            result[field] = result[canon]
        elif field in (result.get("checks") or {}):
            result[field] = result["checks"][field]
        else:
            result[field] = None
            unfilled.append(field)
    result["unfilled_contract_fields"] = unfilled
    return unfilled


def run_pipeline(args, apply_review=False):
    out_dir, work_dir = args.out, args.work
    try:
        os.makedirs(out_dir, exist_ok=True)
        os.makedirs(work_dir, exist_ok=True)
        probe = os.path.join(out_dir, ".write_probe")
        open(probe, "w").close()
        os.remove(probe)
    except OSError as exc:
        print(f"ERROR: output directory unwritable: {exc}")
        return 2

    case, jobs, inventory = spec_compiler.load_case(
        args.case, args.task, args.input_dir)
    case_id = case.get("_case_id_resolved")
    inputs_valid = bool(case.get("_case_file_ok")) and bool(jobs) and \
        any(j.get("figure_path") for j in jobs)
    if not inputs_valid:
        good = _existing_good_output(out_dir)
        if good is not None:
            print("PRESERVED_EXISTING_GOOD_OUTPUT: input directory does not "
                  "contain a usable case (missing/unparseable case.json or "
                  "no figure source); existing completed output left "
                  "untouched")
            print(f"MISSING: []")
            print("SELF_CHECK: PASS (preserved)")
            return 0

    contract = spec_compiler.contract_fields(case)
    overrides = {}
    if apply_review:
        flat_path = os.path.join(work_dir, "review_flat.json")
        if os.path.isfile(flat_path):
            try:
                overrides = json.load(open(flat_path, encoding="utf-8"))
            except (OSError, ValueError):
                overrides = {}

    job_results = []
    preflights = {}
    uncertainties = []
    for job in jobs:
        raw_req = dict(job.get("requirements_raw") or {})
        spec_over = (overrides.get("__spec_overrides__") or {}).get(job["job_id"]) \
            or overrides.get("__spec_overrides__") or {}
        applied_over = {}
        for k, v in (spec_over.items() if isinstance(spec_over, dict) else []):
            raw_req[k] = v
            applied_over[k] = v
        spec = spec_compiler.compile_spec(raw_req, case_id=case_id)
        if overrides.get("__font_substitute__") and spec.get("font"):
            spec["font"] = overrides["__font_substitute__"]
            spec["defaults_applied"].append(
                {"field": "font", "value": spec["font"],
                 "reason": "agent-approved substitute from review_flat.json"})
        job_over = {}
        if overrides.get("__figure_script__"):
            job_over["figure_script"] = overrides["__figure_script__"]
        res = repair_loop.run_job(job, spec, work_dir, out_dir,
                                  overrides=job_over)
        res["spec"] = spec
        res["applied_spec_overrides"] = applied_over
        job_results.append(res)
        if res.get("ok"):
            preflights[res["output_file"]] = res["preflight"]
        else:
            uncertainties.append(
                f"{job['job_id']}: {res.get('error', 'export failed')}")

    exported = [r["output_file"] for r in job_results if r.get("ok")]
    primary = job_results[0] if job_results else {}
    primary_pre = primary.get("preflight") or {}
    all_pass = bool(job_results) and all(r.get("all_pass") for r in job_results)
    failed = []
    for r in job_results:
        failed += [f"{r['job_id']}:{c}" for c in (r.get("failed_checks") or [])]
    for r in job_results:
        if r.get("ok") and not r.get("all_pass"):
            for c in r.get("failed_checks") or []:
                concl = (r["preflight"].get("conclusions") or {}).get(c, "")
                uncertainties.append(f"{r['job_id']} check {c}: {concl}")
    if not inputs_valid:
        uncertainties.append("input case incomplete; product set is an "
                             "honest partial naming what is missing")

    # preflight.json: single-job shape at top level, per-file map alongside.
    preflight_doc = dict(primary_pre)
    if len(preflights) > 1:
        preflight_doc["per_file"] = preflights
        preflight_doc["all_pass"] = all_pass
        preflight_doc["failed_checks"] = failed
    if not preflight_doc:
        preflight_doc = {"file": None, "checks": {}, "all_pass": False,
                         "failed_checks": ["figure_source"],
                         "conclusions": {"figure_source":
                                         "FAIL — no figure source could be "
                                         "loaded from the input directory"}}
    _write_json(os.path.join(out_dir, "preflight.json"), preflight_doc)

    measured_summary = {}
    for r in job_results:
        if r.get("ok"):
            m = r.get("measured") or {}
            measured_summary[r["output_file"]] = {
                k: m.get(k) for k in ("format", "pixel_width", "pixel_height",
                                      "width_mm", "height_mm", "dpi",
                                      "color_mode", "compression",
                                      "file_size_kb", "fonts_embedded",
                                      "font_names", "min_linewidth_pt")}
    notes = []
    for r in job_results:
        for rnd in r.get("rounds") or []:
            notes += rnd.get("render_notes") or []
    if overrides.get("__notes__"):
        notes.append(str(overrides["__notes__"]))

    result = {
        "case_id": case_id,
        "status": "completed",
        "output_file": exported[0] if exported else None,
        "exported_files": exported,
        "preflight_file": "preflight.json",
        "preflight": preflight_doc,
        "all_pass": all_pass,
        "failed_checks": failed,
        "checks": preflight_doc.get("checks") or {},
        "conclusions": preflight_doc.get("conclusions") or {},
        "measured_summary": measured_summary,
        "spec_used": {r["job_id"]: {k: r["spec"].get(k) for k in
                                    ("file_name", "format", "width_mm",
                                     "height_mm", "dpi", "color_mode",
                                     "compression", "font", "transparent",
                                     "min_linewidth_pt", "max_file_size_kb")}
                      for r in job_results},
        "repair_history": {r["job_id"]: r.get("rounds") for r in job_results},
        "notes": " ".join(notes) if notes else
                 "All measured values were read back from the exported "
                 "files by two independent readers.",
        "uncertainties": uncertainties,
        "input_inventory": inventory,
        "generated_by": "zhouxi-spec-export spec_export_pipeline.py",
    }
    unfilled = _fill_contract(result, contract)
    if unfilled or not all_pass or uncertainties and not all_pass:
        result["status"] = "partial" if (unfilled or not all_pass) else "completed"
    if not exported:
        result["status"] = "partial"
    _write_json(os.path.join(out_dir, "result.json"), result)

    # Work files: compiled specs + the ONE flat review file + checklist.
    _write_json(os.path.join(work_dir, "compiled_specs.json"),
                {r["job_id"]: r["spec"] for r in job_results})
    flat_path = os.path.join(work_dir, "review_flat.json")
    if not os.path.isfile(flat_path) or not apply_review:
        _write_json(flat_path, {
            "__figure_script__": "",
            "__font_substitute__": "",
            "__spec_overrides__": {},
            "__notes__": "",
            "_instructions": "Edit ONLY this file. __figure_script__: path "
                             "if the wrong figure source was picked. "
                             "__font_substitute__: approved replacement when "
                             "the required font is unavailable. "
                             "__spec_overrides__: {field: value} only with a "
                             "reason in __notes__. Then run build."})
    review_lines = ["# Review checklist (work top to bottom)", ""]
    review_lines.append(f"- case_id: {case_id}")
    review_lines.append(f"- exported: {exported}")
    review_lines.append(f"- all_pass: {all_pass}")
    review_lines.append("- Input inventory:")
    for item in inventory:
        review_lines.append(f"  - {item['file']}: {item['disposition']} "
                            f"({item['reason']})")
    review_lines.append("- Failed checks (each needs a conclusion):")
    for f in failed or ["(none)"]:
        review_lines.append(f"  - {f}")
    review_lines.append("- Unfilled contract fields:")
    for f in unfilled or ["(none)"]:
        review_lines.append(f"  - {f}")
    review_lines.append("- If the required font is unavailable, approve a "
                        "substitute in __font_substitute__ or leave the "
                        "honest failure standing.")
    open(os.path.join(work_dir, "review.md"), "w", encoding="utf-8").write(
        "\n".join(review_lines) + "\n")

    missing = list(unfilled)
    for f in exported + ["preflight.json", "result.json"]:
        if not os.path.isfile(os.path.join(out_dir, f)):
            missing.append(f)
    self_ok = os.path.isfile(os.path.join(out_dir, "result.json")) and \
        result.get("case_id") == case_id and not [
            f for f in contract if f not in result]
    print(f"MISSING: {json.dumps(missing, ensure_ascii=False)}")
    print(f"SELF_CHECK: {'PASS' if self_ok else 'FAIL'}")
    print(f"STATUS: {result['status']} all_pass={all_pass} exported={exported}")
    return 0


def run_verify(args):
    out_dir = args.out
    problems = []
    case = {}
    if args.case and os.path.isfile(args.case):
        try:
            case = json.load(open(args.case, encoding="utf-8"))
        except (OSError, ValueError):
            problems.append("case.json unparseable")
    case_id = case.get("case_id") or case.get("id")
    contract = spec_compiler.contract_fields(case)
    rp = os.path.join(out_dir, "result.json")
    pp = os.path.join(out_dir, "preflight.json")
    if not os.path.isfile(rp):
        problems.append("result.json missing")
        result = {}
    else:
        result = json.load(open(rp, encoding="utf-8"))
    if case_id and result.get("case_id") != case_id:
        problems.append(f"case_id mismatch: result has "
                        f"{result.get('case_id')!r}, case has {case_id!r}")
    for f in contract:
        if f not in result:
            problems.append(f"contract field missing from result.json: {f}")
    if not os.path.isfile(pp):
        problems.append("preflight.json missing")
        preflight = {}
    else:
        preflight = json.load(open(pp, encoding="utf-8"))
    for name, c in (preflight.get("checks") or {}).items():
        for key in ("required", "measured", "pass"):
            if key not in c:
                problems.append(f"preflight check {name} lacks {key}")
    if "all_pass" not in preflight:
        problems.append("preflight lacks all_pass")
    # Truthfulness: re-measure the delivered file and compare.
    exported = result.get("exported_files") or (
        [result.get("output_file")] if result.get("output_file") else [])
    specs = {}
    work_specs = os.path.join(args.work, "compiled_specs.json") if args.work else None
    if work_specs and os.path.isfile(work_specs):
        specs = json.load(open(work_specs, encoding="utf-8"))
    for fname in exported:
        fpath = os.path.join(out_dir, str(fname))
        if not os.path.isfile(fpath):
            problems.append(f"exported file missing: {fname}")
            continue
        spec = None
        for _jid, sp in specs.items():
            if sp.get("file_name") == fname:
                spec = sp
        if spec is None:
            # Rebuild a spec from the result's spec_used summary.
            for _jid, sp in (result.get("spec_used") or {}).items():
                if sp.get("file_name") == fname:
                    spec = spec_compiler.compile_spec(sp, case_id=case_id)
        if spec is None:
            problems.append(f"no spec available to re-verify {fname}")
            continue
        audit = (preflight.get("figure_audit") or {})
        fresh = repair_loop.audit_existing_file(fpath, spec, audit=audit)
        recorded = preflight.get("checks") or {}
        for cname, fc in fresh["checks"].items():
            rc = recorded.get(cname)
            if rc is None:
                problems.append(f"preflight lacks check {cname} for {fname}")
            elif bool(rc.get("pass")) != bool(fc.get("pass")):
                problems.append(
                    f"preflight check {cname} pass={rc.get('pass')} but "
                    f"fresh measurement says pass={fc.get('pass')} "
                    f"(measured {fc.get('measured')})")
    if problems:
        print("VERIFY: FAIL")
        for p in problems:
            print(f" - {p}")
        return 1
    print("VERIFY: PASS")
    return 0


def run_audit(args):
    spec_raw = {}
    if args.requirements and os.path.isfile(args.requirements):
        spec_raw = json.load(open(args.requirements, encoding="utf-8"))
    spec = spec_compiler.compile_spec(spec_raw)
    if args.format:
        spec["format"] = args.format
    report = repair_loop.audit_existing_file(args.file, spec)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(description="zhouxi-spec-export pipeline")
    p.add_argument("mode", nargs="?", default="auto",
                   choices=["auto", "build", "verify", "audit"])
    p.add_argument("--auto", action="store_true")
    p.add_argument("--case", default="/input/case.json")
    p.add_argument("--task", default="/input/task.md")
    p.add_argument("--input-dir", default="/input")
    p.add_argument("--out", "--out-dir", dest="out", default="/app/output")
    p.add_argument("--work", "--work-dir", dest="work", default="/app/work")
    p.add_argument("--file", default=None)
    p.add_argument("--requirements", default=None)
    p.add_argument("--format", default=None)
    args = p.parse_args(argv)
    mode = "auto" if args.auto else args.mode
    if mode == "verify":
        return run_verify(args)
    if mode == "audit":
        return run_audit(args)
    return run_pipeline(args, apply_review=(mode == "build"))


if __name__ == "__main__":
    sys.exit(main())
