#!/usr/bin/env python3
"""Sequential parameter-optimization skill — CLI entry (stdlib only).

Commands:
  auto    mine the input dir, write a contract-complete bundle immediately,
          plus work/state.json + work/agent_fixes.json (the ONE flat file
          the agent may edit) + work/review_notes.md; prints MISSING lines.
  build   apply agent_fixes.json to the mined state, re-run the analysis,
          rewrite the bundle, print MISSING again + the self-check verdict.
  verify  independent bundle gate; exit 1 on any failure.

Every path writes a bundle: on unexpected failure a partial bundle naming
the failure and the fix is written and the exit code stays 0 (2 only when
the output directory itself is unwritable).
"""

import argparse
import json
import os
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from seqopt_ingest import ingest, public_state
from seqopt_acquire import analyze
from seqopt_contract import assemble_result, write_bundle, verify_bundle


def compute_missing(state, analysis):
    missing = []
    for p in state["params"]:
        if p["confidence"] == "low":
            missing.append({
                "item": "parameter %s domain is %s (low confidence): [%s, %s]" % (p["name"], p["basis"], p["min"], p["max"]),
                "fix": "confirm equipment/material limits in the material, then set \"fix.param.%s.min\"/\"fix.param.%s.max\" in agent_fixes.json" % (p["name"], p["name"])})
    if state["response"]["direction_basis"] == "defaulted":
        missing.append({"item": "response direction defaulted to %s" % state["response"]["direction"],
                        "fix": "set \"fix.response.direction\" to maximize/minimize from the task goal"})
    if state["response"]["method"] is None:
        missing.append({"item": "response measurement method not found in material",
                        "fix": "set \"fix.response.method\" if the material states it (e.g. in a PDF table)"})
    for f in state["mining"]["files_not_mined"]:
        missing.append({"item": "file not mined: %s (%s)" % (f["file"], f["reason"]),
                        "fix": "if it carries runs/domains, add them via \"fix.add_run.<n>\" entries or correct the mined values in agent_fixes.json"})
    for rel, enc in state["mining"]["encoding"].items():
        if enc["damaged"]:
            missing.append({"item": "encoding damage detected in %s (%s)" % (rel, enc["encoding"]),
                            "fix": "rows with replacement characters are dispositioned excluded_encoding_damaged; re-extract that file if it carries key runs"})
    for d in analysis["parameter_decisions"]:
        if d["conclusion"] == "explore_levels_first":
            missing.append({"item": "parameter %s has no usable evidence" % d["parameter"],
                            "fix": "no fix needed if the material truly lacks runs for it — exploration levels are already in the plan; if runs exist in an unmined file, add them"})
    if not analysis["used_runs"]:
        missing.append({"item": "no usable historical runs were mined",
                        "fix": "check review_notes.md for the mining record; add runs via agent_fixes.json if a table was missed"})
    if state["budget"]["total"] is None:
        missing.append({"item": "no budget found in material; batch size is not budget-checked",
                        "fix": "set \"fix.budget.total\" and \"fix.budget.per_run\" if the material states them"})
    if not state["candidates"]:
        missing.append({"item": "no candidate plans found in material",
                        "fix": "none needed unless the material carries candidate plans in an unmined file"})
    return missing


def write_agent_fixes(state, missing, work_dir):
    fixes = {"_instructions": "Edit VALUES only. Keys starting with fix. are applied by build. "
                              "This is the only file the agent edits; never hand-edit /app/output."}
    for p in state["params"]:
        if p["kind"] == "numeric":
            fixes["fix.param.%s.min" % p["name"]] = p["min"]
            fixes["fix.param.%s.max" % p["name"]] = p["max"]
            fixes["fix.param.%s.step" % p["name"]] = p["step"]
        else:
            fixes["fix.param.%s.levels" % p["name"]] = p["levels"]
            fixes["fix.param.%s.excluded_levels" % p["name"]] = p["excluded_levels"]
    for p in state["params"]:
        if p["confidence"] == "low":
            fixes["fix.confirm.param.%s" % p["name"]] = False
    fixes["fix.response.direction"] = state["response"]["direction"]
    fixes["fix.response.method"] = state["response"]["method"]
    fixes["fix.budget.total"] = state["budget"]["total"]
    fixes["fix.budget.per_run"] = state["budget"]["per_run"]
    fixes["_missing"] = missing
    with open(os.path.join(work_dir, "agent_fixes.json"), "w", encoding="utf-8") as f:
        json.dump(fixes, f, ensure_ascii=False, indent=2)


def apply_fixes(state, fixes):
    applied = []
    params = {p["name"]: p for p in state["params"]}
    for key, val in fixes.items():
        if not key.startswith("fix.") or val is None:
            continue
        parts = key.split(".")
        try:
            if parts[1] == "param" and len(parts) >= 4:
                pname = ".".join(parts[2:-1])
                field = parts[-1]
                p = params.get(pname)
                if p is None:
                    continue
                if field in ("min", "max", "step") and isinstance(val, (int, float)):
                    if p.get(field) != val:
                        p[field] = val
                        p["basis"] = "agent_confirmed"
                        p["confidence"] = "high"
                        applied.append(key)
                elif field in ("levels", "excluded_levels") and isinstance(val, list):
                    if p.get(field) != val:
                        p[field] = val
                        applied.append(key)
            elif parts[1] == "confirm" and parts[2] == "param" and val is True:
                pname = ".".join(parts[3:])
                p = params.get(pname)
                if p is not None and p["confidence"] != "high":
                    p["basis"] = "agent_confirmed"
                    p["confidence"] = "high"
                    applied.append(key)
            elif parts[1] == "response" and parts[2] == "direction" and val in ("maximize", "minimize"):
                if state["response"]["direction"] != val or state["response"]["direction_basis"] == "defaulted":
                    state["response"]["direction"] = val
                    state["response"]["direction_basis"] = "agent_confirmed"
                    applied.append(key)
            elif parts[1] == "response" and parts[2] == "method" and isinstance(val, str):
                state["response"]["method"] = val
                applied.append(key)
            elif parts[1] == "budget" and parts[2] in ("total", "per_run") and isinstance(val, (int, float)):
                state["budget"][parts[2]] = val
                applied.append(key)
            elif parts[1] == "add_run" and isinstance(val, dict):
                settings = val.get("settings") or {}
                state["runs"].append({
                    "run_id": val.get("run_id") or "AGENT-%s" % parts[2],
                    "settings": settings, "response": val.get("response"),
                    "conditions": {"added_by": "agent_fixes"}, "cost": val.get("cost"),
                    "source": "agent_fixes.json:%s" % key, "encoding_damaged": False})
                applied.append(key)
        except Exception:
            continue
    return applied


def write_review_notes(state, analysis, missing, work_dir):
    L = ["# Review notes — fix only via agent_fixes.json", ""]
    L.append("Mined parameters: %s" % ", ".join(p["name"] for p in state["params"]))
    L.append("Response: %s (%s, basis %s)" % (state["response"]["name"], state["response"]["direction"], state["response"]["direction_basis"]))
    L.append("Runs mined: %d (used %d) · candidates: %d · constraints: %d" % (
        len(state["runs"]), len(analysis["used_runs"]), len(state["candidates"]), len(state["constraints"])))
    L.append("")
    L.append("## MISSING items")
    for m in missing:
        L.append("- %s\n  fix: %s" % (m["item"], m["fix"]))
    L.append("")
    L.append("## Mining notes")
    for n in state["mining"]["notes"]:
        L.append("- " + n)
    L.append("")
    L.append("After editing agent_fixes.json run:")
    L.append("python3 /skills/weekly-skill/scripts/seqopt.py build --work-dir /app/work --out-dir /app/output --case /input/case.json")
    with open(os.path.join(work_dir, "review_notes.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")


def run_pipeline(state, work_dir, out_dir, batch_size, seed, write_fixes):
    analysis = analyze(state, batch_size=batch_size, seed=seed)
    missing = compute_missing(state, analysis)
    result = assemble_result(state, analysis, missing)
    write_bundle(state, analysis, result, out_dir)
    os.makedirs(work_dir, exist_ok=True)
    with open(os.path.join(work_dir, "state.json"), "w", encoding="utf-8") as f:
        json.dump(public_state(state), f, ensure_ascii=False, indent=2)
    if write_fixes:
        write_agent_fixes(state, missing, work_dir)
    write_review_notes(state, analysis, missing, work_dir)
    print("status: %s, mode: %s, used runs: %d/%d, batch: %d, self_check: %s" % (
        result["status"], analysis["mode"], len(analysis["used_runs"]),
        len(state["runs"]), len(analysis["next_batch"]),
        "PASS" if result["self_check"]["passed"] else "FAIL %s" % result["self_check"]["problems"]))
    for m in missing:
        print("MISSING: %s | fix: %s" % (m["item"], m["fix"]))
    return result


def fallback_bundle(out_dir, case_id, contract_fields, error_text):
    os.makedirs(out_dir, exist_ok=True)
    result = {"case_id": case_id or "unknown-case"}
    for f in (contract_fields or ["experiment_plan", "evidence_and_risks", "confirmation_items"]):
        result[f] = "undetermined: pipeline failure before analysis completed"
    result["contract_fields"] = contract_fields or ["experiment_plan", "evidence_and_risks", "confirmation_items"]
    result["experiment_plan"] = {"hypothesis_goal": "undetermined: pipeline failure",
                                 "variables": [], "next_batch": [],
                                 "steps": ["Re-run: python3 /skills/weekly-skill/scripts/seqopt.py auto --input-dir /input --work-dir /app/work --out-dir /app/output"]}
    result["evidence_and_risks"] = {"evidence_basis": "pipeline failure record", "error": error_text,
                                    "risk_register": [], "anomaly_handling": []}
    result["confirmation_items"] = [{"item": "pipeline failure must be resolved before any recommendation is used",
                                     "category": "expert", "status": "requires_confirmation", "why": error_text}]
    result["parameter_advice"] = []
    result["key_parameters"] = []
    result["next_batch"] = []
    result["candidate_verdicts"] = []
    result["stopping"] = {"decision": "stop_pipeline_failure", "rationale": error_text}
    result["missing"] = [{"item": "pipeline failure", "fix": "see error; re-run auto after fixing input access"}]
    result["uncertainties"] = [error_text]
    result["assumptions"] = []
    result["mode"] = "pipeline_failure"
    result["artifacts"] = ["result.json", "evidence_ledger.json", "evidence_ledger.csv",
                           "surrogate_report.json", "next_batch.json", "parameter_decisions.json",
                           "candidate_verdicts.json", "sequential_plan.md", "mining_notes.json"]
    result["self_check"] = {"passed": False, "problems": ["pipeline failure fallback"]}
    result["status"] = "partial"
    result["partial_reasons"] = ["pipeline failure: %s" % error_text]
    with open(os.path.join(out_dir, "result.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    for name, obj in [("evidence_ledger.json", []), ("surrogate_report.json", {"surrogate": {"quality": "unfit"}, "domains_snapshot": [], "constraints_snapshot": []}),
                      ("next_batch.json", []), ("parameter_decisions.json", []), ("candidate_verdicts.json", []),
                      ("mining_notes.json", {"error": error_text})]:
        with open(os.path.join(out_dir, name), "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, indent=2)
    with open(os.path.join(out_dir, "evidence_ledger.csv"), "w", encoding="utf-8") as f:
        f.write("run_id,source,response,disposition,reason\n")
    with open(os.path.join(out_dir, "sequential_plan.md"), "w", encoding="utf-8") as f:
        f.write("# Pipeline failure (partial)\n\n%s\n\nRe-run auto after fixing the cause above.\n" % error_text)
    print("status: partial (fallback bundle written): %s" % error_text)


def _read_case(case_path):
    case_id, fields = None, []
    if case_path and os.path.exists(case_path):
        try:
            obj = json.load(open(case_path, encoding="utf-8-sig"))
            case_id = obj.get("case_id")
            oc = obj.get("output_contract") or []
            if isinstance(oc, dict):
                fields = list(oc.keys())
            elif isinstance(oc, list):
                fields = [x if isinstance(x, str) else str(x.get("name") or x.get("field") or "") for x in oc]
                fields = [x for x in fields if x]
        except Exception:
            pass
    return case_id, fields


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd")
    for name in ("auto", "init"):
        p = sub.add_parser(name)
        p.add_argument("--input-dir", default="/input")
        p.add_argument("--work-dir", default="/app/work")
        p.add_argument("--out-dir", default="/app/output")
        p.add_argument("--batch", type=int, default=6)
        p.add_argument("--seed", type=int, default=11)
    p = sub.add_parser("build")
    p.add_argument("--work-dir", default="/app/work")
    p.add_argument("--out-dir", default="/app/output")
    p.add_argument("--case", default="/input/case.json")
    p.add_argument("--batch", type=int, default=6)
    p.add_argument("--seed", type=int, default=11)
    p = sub.add_parser("verify")
    p.add_argument("--out-dir", default="/app/output")
    args = ap.parse_args()

    if args.cmd == "verify":
        problems = verify_bundle(args.out_dir)
        if problems:
            print("VERIFY FAIL:")
            for x in problems:
                print(" - " + x)
            return 1
        result = json.load(open(os.path.join(args.out_dir, "result.json"), encoding="utf-8"))
        print("VERIFY PASS: status=%s, artifacts=%d, batch=%d, decisions=%d, verdicts=%d" % (
            result.get("status"), len(result.get("artifacts", [])), len(result.get("next_batch", [])),
            len(result.get("parameter_advice", [])), len(result.get("candidate_verdicts", []))))
        return 0

    if args.cmd in ("auto", "init"):
        case_id, fields = _read_case(os.path.join(args.input_dir, "case.json"))
        try:
            state = ingest(args.input_dir)
            if case_id and not state["case_id"]:
                state["case_id"] = case_id
            if fields and not state["contract_fields"]:
                state["contract_fields"] = fields
            run_pipeline(state, args.work_dir, args.out_dir, args.batch, args.seed, write_fixes=True)
        except Exception:
            err = traceback.format_exc(limit=3)
            try:
                fallback_bundle(args.out_dir, case_id, fields, err.strip().splitlines()[-1] if err.strip() else "unknown error")
            except Exception:
                return 2
        return 0

    if args.cmd == "build":
        case_id, fields = _read_case(args.case)
        try:
            state_path = os.path.join(args.work_dir, "state.json")
            if not os.path.exists(state_path):
                fallback_bundle(args.out_dir, case_id, fields,
                                "work dir not initialized: run auto first")
                return 0
            state = json.load(open(state_path, encoding="utf-8"))
            fixes_path = os.path.join(args.work_dir, "agent_fixes.json")
            applied = []
            if os.path.exists(fixes_path):
                fixes = json.load(open(fixes_path, encoding="utf-8"))
                applied = apply_fixes(state, fixes)
            if case_id:
                state["case_id"] = case_id
            if fields:
                state["contract_fields"] = fields
            run_pipeline(state, args.work_dir, args.out_dir, args.batch, args.seed, write_fixes=False)
            if applied:
                print("applied fixes: %s" % ", ".join(applied))
        except Exception:
            err = traceback.format_exc(limit=3)
            try:
                fallback_bundle(args.out_dir, case_id, fields, err.strip().splitlines()[-1] if err.strip() else "unknown error")
            except Exception:
                return 2
        return 0

    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
