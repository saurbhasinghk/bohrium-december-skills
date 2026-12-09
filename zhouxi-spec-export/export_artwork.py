#!/usr/bin/env python3
"""Platform positional entry: export_artwork.py <requirements.json>
<figure_script.py> <output_dir>.

Thin shim over the zhouxi-spec-export pipeline core: compiles the
requirements into a spec, exports with the closed-loop repair engine,
measures the delivered file with two independent readers, and writes
the exported file, preflight.json and result.json into <output_dir>.
Exits 0 whenever result.json was written (an honest partial included).
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import repair_loop  # noqa: E402
import spec_compiler  # noqa: E402


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) < 3:
        print("usage: export_artwork.py <requirements.json> "
              "<figure_script.py> <output_dir>", file=sys.stderr)
        return 2
    req_path, figure_path, out_dir = argv[0], argv[1], argv[2]
    os.makedirs(out_dir, exist_ok=True)
    work_dir = os.path.join(out_dir, ".spec_export_work")
    os.makedirs(work_dir, exist_ok=True)
    try:
        raw_req = json.load(open(req_path, encoding="utf-8"))
    except (OSError, ValueError) as exc:
        result = {"case_id": None, "status": "partial",
                  "output_file": None, "exported_files": [],
                  "preflight_file": "preflight.json", "all_pass": False,
                  "failed_checks": ["requirements_unreadable"],
                  "notes": f"requirements JSON unreadable: {exc}",
                  "uncertainties": [f"requirements JSON unreadable: {exc}"]}
        json.dump(result, open(os.path.join(out_dir, "result.json"), "w",
                               encoding="utf-8"), ensure_ascii=False, indent=2)
        json.dump({"file": None, "checks": {}, "all_pass": False,
                   "failed_checks": ["requirements_unreadable"]},
                  open(os.path.join(out_dir, "preflight.json"), "w",
                       encoding="utf-8"), ensure_ascii=False, indent=2)
        print(json.dumps(result, ensure_ascii=False))
        return 0
    case_id = raw_req.get("case_id") if isinstance(raw_req, dict) else None
    spec = spec_compiler.compile_spec(raw_req, case_id=case_id)
    kind = "image" if os.path.splitext(figure_path)[1].lower() in \
        spec_compiler.IMAGE_EXTS else "script"
    job = {"job_id": "job-1", "requirements_raw": raw_req,
           "requirements_source": req_path, "figure_path": figure_path,
           "figure_kind": kind}
    res = repair_loop.run_job(job, spec, work_dir, out_dir)
    if res.get("ok"):
        json.dump(res["preflight"],
                  open(os.path.join(out_dir, "preflight.json"), "w",
                       encoding="utf-8"), ensure_ascii=False, indent=2)
    else:
        json.dump({"file": None, "checks": {}, "all_pass": False,
                   "failed_checks": res.get("failed_checks") or ["export_failed"],
                   "conclusions": {"export": f"FAIL — {res.get('error')}"}},
                  open(os.path.join(out_dir, "preflight.json"), "w",
                       encoding="utf-8"), ensure_ascii=False, indent=2)
    result = {
        "case_id": case_id,
        "status": "completed" if res.get("all_pass") else "partial",
        "output_file": res.get("output_file"),
        "exported_files": [res["output_file"]] if res.get("ok") else [],
        "preflight_file": "preflight.json",
        "all_pass": bool(res.get("all_pass")),
        "failed_checks": res.get("failed_checks") or [],
        "checks": (res.get("preflight") or {}).get("checks") or {},
        "conclusions": (res.get("preflight") or {}).get("conclusions") or {},
        "spec_used": {k: spec.get(k) for k in
                      ("file_name", "format", "width_mm", "height_mm", "dpi",
                       "color_mode", "compression", "font", "transparent",
                       "min_linewidth_pt", "max_file_size_kb")},
        "notes": "All measured values were read back from the exported "
                 "file by two independent readers; see preflight.json "
                 "conclusions for per-check verdicts and fixes.",
        "uncertainties": [] if res.get("all_pass") else
            [f"check {c} failed; see preflight.json conclusions"
             for c in (res.get("failed_checks") or [])],
        "generated_by": "zhouxi-spec-export export_artwork.py",
    }
    json.dump(result, open(os.path.join(out_dir, "result.json"), "w",
                           encoding="utf-8"), ensure_ascii=False, indent=2)
    print(json.dumps({"status": result["status"],
                      "output_file": result["output_file"],
                      "all_pass": result["all_pass"],
                      "failed_checks": result["failed_checks"]},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
