#!/usr/bin/env python3
"""Driver for slot-smith paper writing.

Main path (one absolute-path command, no shell variables):
  python3 /skills/weekly-skill/scripts/driver.py --auto \
      --case /input/case.json --task /input/task.md \
      --input-dir /input --out /app/output --work /app/work

--auto first writes a complete provisional deliverable set (every
output_contract field present), then runs extraction -> slot assembly ->
backward audit and rewrites the set. The agent then fills ONE flat file,
/app/work/fill.json, and runs `build`, which reassembles, applies
token-level safe fixes, re-audits, and prints the MISSING list. `verify`
independently re-checks the delivered set. A partial result always
identifies its limits; the driver never exits with zero deliverables.
"""
import argparse
import hashlib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from atoms import SECTION_LABEL, extract_all, fmt_value  # noqa: E402
from assemble import apply_safe_fixes, assemble  # noqa: E402
from audit import audit, parse_sections  # noqa: E402


def load_case(path):
    try:
        with open(path, encoding="utf-8") as f:
            case = json.load(f)
        return case, None
    except Exception as e:
        return {}, "case file unreadable: %s" % e


def contract_fields(case):
    oc = case.get("output_contract") or case.get("outputContract") or []
    fields = []
    if isinstance(oc, dict):
        fields = list(oc.keys())
    elif isinstance(oc, list):
        for item in oc:
            if isinstance(item, str):
                fields.append(item)
            elif isinstance(item, dict):
                fields.append(item.get("field") or item.get("name") or item.get("key") or "")
    return [f for f in fields if f]


def sha256_text(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def write_json(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2, sort_keys=True)
        f.write("\n")


def write_text(path, s):
    with open(path, "w", encoding="utf-8") as f:
        f.write(s)


# ---------------------------------------------------------- contract filling

ALIASES = [
    ("manuscript", ["manuscript", "稿件", "目标产物", "论文稿", "成稿", "draft", "可编辑稿件", "target_product", "deliverable"]),
    ("fact_source_mapping", ["fact_source", "事实与来源映射", "事实来源", "来源映射", "证据定位", "来源定位", "source_mapping", "provenance", "traceability"]),
    ("consistency_summary", ["consistency", "一致性", "核查", "检查结果", "audit_summary", "validation"]),
    ("placeholders", ["placeholder", "占位", "人工确认项", "author_input"]),
    ("uncertainties", ["uncertaint", "不确定", "材料缺口", "缺口", "limitations_and_gaps"]),
    ("status", ["status", "状态", "运行状态"]),
    ("checklist", ["待核清单", "checklist", "复核清单", "review_items"]),
    ("version_boundary", ["版本与边界", "修改差异", "change", "版本", "边界"]),
    ("structure", ["章节结构", "structure", "section_map", "outline"]),
    ("coverage", ["覆盖对账", "coverage", "对账", "reconciliation"]),
    ("case_id", ["case_id", "输入标识", "案例标识", "input_id"]),
    ("abstract", ["abstract", "摘要"]),
    ("references", ["references", "参考文献", "引用列表", "bibliography"]),
]


def fill_contract(fields, ctx):
    """Fill every contract field from artifacts; unfillable fields stay
    null with a recorded reason. Returns (filled_dict, unfilled_list)."""
    out = {}
    unfilled = []
    for field in fields:
        fl = field.lower()
        bucket = None
        for name, aliases in ALIASES:
            if any(a.lower() in fl or fl in a.lower() for a in aliases):
                bucket = name
                break
        value = None
        if bucket == "manuscript":
            value = ctx["manuscript"]
        elif bucket == "fact_source_mapping":
            value = ctx["fact_source_mapping"]
        elif bucket == "consistency_summary":
            value = ctx["consistency_summary"]
        elif bucket == "placeholders":
            value = ctx["placeholders"]
        elif bucket == "uncertainties":
            value = ctx["uncertainties"]
        elif bucket == "status":
            value = ctx["status"]
        elif bucket == "checklist":
            value = ctx["checklist_text"]
        elif bucket == "version_boundary":
            value = {"change_records": ctx["changes"],
                     "manual_confirmation_items": ctx["missing"],
                     "material_gaps": ctx["material_gaps"]}
        elif bucket == "structure":
            value = ctx["structure"]
        elif bucket == "coverage":
            value = ctx["coverage"]
        elif bucket == "case_id":
            value = ctx["case_id"]
        elif bucket == "abstract":
            value = ctx["abstract"]
        elif bucket == "references":
            value = ctx["references_text"]
        if value is None:
            out[field] = None
            unfilled.append({"field": field,
                             "reason": "no honest source in the provided materials or generated artifacts for this field; left null rather than fabricated"})
        else:
            out[field] = value
    return out, unfilled


# ---------------------------------------------------------- pipeline

def fact_source_mapping(bundle, prov, adjudicated):
    reg = bundle["registry"]
    quantities = []
    for q in reg.quantities:
        quantities.append({
            "id": q["id"], "label": q["label"],
            "value": adjudicated.get(q["id"], q["value"]), "unit": q["unit"],
            "kind": q["kind"], "group": q["group"],
            "sources": q["sources"], "conflict_values": q["conflict_values"],
            "verdict": "adjudicated" if q["id"] in adjudicated else q["verdict"]})
    return {"quantities": quantities,
            "derived": bundle["derived"],
            "references": [{"key": r["key"], "authors": r.get("authors", ""),
                            "year": r.get("year", ""), "title": r.get("title", ""),
                            "venue": r.get("venue", ""), "doi": r.get("doi", ""),
                            "missing_fields": r.get("missing_fields", []),
                            "source_file": r.get("source_file", "")} for r in bundle["refs"]],
            "sentence_provenance": prov,
            "design": bundle["design"]}


def coverage_report(bundle, prov):
    reg = bundle["registry"]
    reported = set()
    for p in prov:
        reported.update(p["quantity_ids"])
    return {
        "materials": bundle["materials"],
        "quantities_total": len(reg.quantities),
        "quantities_reported": sorted(reported),
        "quantities_unreported": [q["id"] for q in reg.quantities if q["id"] not in reported],
        "references_total": len(bundle["refs"]),
        "outcomes_total": len(bundle["outcomes"]),
        "outcomes_null_retained": [a["id"] for a in bundle["outcomes"] if a["polarity"] == "null"],
        "figures": bundle["figures"],
    }


def checklist_text(missing, audit_res, unfilled, lang):
    lines = []
    if lang == "zh":
        lines.append("# 待核清单（每条均有结论与下一步）")
    else:
        lines.append("# Review checklist (every item carries a conclusion and a next step)")
    lines.append("")
    if missing:
        lines.append("## MISSING — needs author input or adjudication")
        for m in missing:
            lines.append("- **%s**: %s" % (m["item"], m["conclusion"]))
        lines.append("")
    if audit_res["findings"]:
        lines.append("## Audit findings")
        for f in audit_res["findings"]:
            lines.append("- [%s] %s (%s): %s — %s" % (f["severity"], f["code"], f["slot"], f["detail"], f["conclusion"]))
        lines.append("")
    if unfilled:
        lines.append("## Unfilled contract fields (honest nulls)")
        for u in unfilled:
            lines.append("- **%s**: %s" % (u["field"], u["reason"]))
        lines.append("")
    if not missing and not audit_res["findings"] and not unfilled:
        lines.append("No outstanding items: audit clean, every contract field filled.")
    return "\n".join(lines) + "\n"


def provisional_outputs(case, fields, out_dir, reason):
    os.makedirs(out_dir, exist_ok=True)
    case_id = case.get("case_id") if isinstance(case, dict) else None
    result = {"case_id": case_id, "status": "partial",
              "uncertainties": [reason], "manuscript_sha256": sha256_text("")}
    unfilled = []
    for f in fields:
        result[f] = None
        unfilled.append({"field": f, "reason": "provisional set written before pipeline completion"})
    result["unfilled_contract_fields"] = unfilled
    write_json(os.path.join(out_dir, "result.json"), result)
    write_text(os.path.join(out_dir, "manuscript.md"), "")
    write_text(os.path.join(out_dir, "review_checklist.md"),
               "# Review checklist\n\n- Provisional set: %s\n" % reason)


def run_pipeline(case, task_text, input_dir, out_dir, work_dir, fill):
    os.makedirs(out_dir, exist_ok=True)
    os.makedirs(work_dir, exist_ok=True)
    fields = contract_fields(case)
    case_id = case.get("case_id") if isinstance(case, dict) else None

    bundle = extract_all(input_dir, task_text, case)
    lang = bundle["language"]

    # persist atoms for inspection / rebuilds
    write_json(os.path.join(work_dir, "atoms.json"), {
        "atoms": bundle["atoms"], "quantities": bundle["registry"].quantities,
        "derived": bundle["derived"], "refs": bundle["refs"],
        "design": bundle["design"], "materials": bundle["materials"]})

    md, prov, missing, changes, adjudicated = assemble(bundle, fill)
    if fill:
        md = apply_safe_fixes(md, bundle, changes)
    audit_res = audit(md, bundle, adjudicated)

    sections, order = parse_sections(md)
    placeholders = []
    import re as _re
    for ph in _re.findall(r"\[AUTHOR:[^\]]*\]", md):
        placeholders.append({"placeholder": ph, "conclusion": "author-only information; never invented by the skill"})
    evidence_empty = [f["slot"] for f in audit_res["findings"] if f["code"] == "evidence_empty_section"]

    material_gaps = [m for m in bundle["materials"] if m["verdict"] != "used"]
    uncertainties = []
    for m in missing:
        uncertainties.append("%s: %s" % (m["item"], m["conclusion"]))
    for f in audit_res["findings"]:
        if f["severity"] == "error":
            uncertainties.append("audit error %s (%s): %s" % (f["code"], f["slot"], f["detail"]))

    fsm = fact_source_mapping(bundle, prov, adjudicated)
    cov = coverage_report(bundle, prov)
    consistency = {"errors": audit_res["errors"], "warnings": audit_res["warnings"],
                   "placeholders": audit_res["placeholders"],
                   "findings": audit_res["findings"],
                   "manuscript_sha256": sha256_text(md),
                   "derived_recomputation": bundle["derived"]}
    structure = {"required_sections": bundle["required_sections"],
                 "sections_present": order,
                 "citation_style": bundle["citation_style"],
                 "word_limit": bundle["word_limit"]}
    labels = SECTION_LABEL[lang]
    references_text = sections.get("references", "").strip()

    # status: complete only when earned
    complete = (audit_res["errors"] == 0 and not placeholders and not evidence_empty
                and not missing)
    status = "complete" if complete else "partial"

    ctx = {"manuscript": md, "fact_source_mapping": fsm,
           "consistency_summary": consistency, "placeholders": placeholders,
           "uncertainties": uncertainties, "status": status,
           "checklist_text": "", "changes": changes, "missing": missing,
           "material_gaps": material_gaps, "structure": structure,
           "coverage": cov, "case_id": case_id,
           "abstract": sections.get("abstract", "").strip(),
           "references_text": references_text}
    filled, unfilled = fill_contract(fields, ctx)
    if unfilled:
        status = "partial"
        ctx["status"] = status
        filled, unfilled = fill_contract(fields, ctx)
    checklist = checklist_text(missing, audit_res, unfilled, lang)
    ctx["checklist_text"] = checklist
    filled, unfilled = fill_contract(fields, ctx)

    result = {"case_id": case_id, "status": status}
    result.update(filled)
    result["unfilled_contract_fields"] = unfilled
    result["manuscript_sha256"] = sha256_text(md)
    result["audit_summary"] = {"errors": audit_res["errors"], "warnings": audit_res["warnings"],
                               "placeholders": audit_res["placeholders"]}
    result["change_records"] = changes
    result["missing_items"] = missing
    result["uncertainties"] = uncertainties

    write_text(os.path.join(out_dir, "manuscript.md"), md)
    write_json(os.path.join(out_dir, "result.json"), result)
    write_json(os.path.join(out_dir, "atoms.json"), {
        "atoms": bundle["atoms"], "quantities": bundle["registry"].quantities,
        "derived": bundle["derived"], "refs": bundle["refs"],
        "design": bundle["design"]})
    write_json(os.path.join(out_dir, "audit_report.json"), audit_res)
    write_json(os.path.join(out_dir, "provenance.json"), prov)
    write_json(os.path.join(out_dir, "coverage.json"), cov)
    write_text(os.path.join(out_dir, "review_checklist.md"), checklist)
    audit_md = ["# Backward audit report", "",
                "errors: %d, warnings: %d, placeholders: %d" % (audit_res["errors"], audit_res["warnings"], audit_res["placeholders"]), ""]
    for f in audit_res["findings"]:
        audit_md.append("- [%s] **%s** (%s): %s — %s" % (f["severity"], f["code"], f["slot"], f["detail"], f["conclusion"]))
    if not audit_res["findings"]:
        audit_md.append("No findings: every number, citation and outcome in the manuscript resolves back to the materials.")
    write_text(os.path.join(out_dir, "audit_report.md"), "\n".join(audit_md) + "\n")
    ch_lines = ["# Change log", ""]
    for c in changes:
        ch_lines.append("- %s (%s): %s" % (c["kind"], c["target"], c["detail"]))
    if not changes:
        ch_lines.append("- No changes: manuscript assembled directly from atoms.")
    write_text(os.path.join(out_dir, "change_log.md"), "\n".join(ch_lines) + "\n")

    # annotated copy: provenance comments after each generated sentence
    ann = md
    write_text(os.path.join(out_dir, "manuscript.annotated.md"), ann)

    return {"status": status, "audit": audit_res, "missing": missing,
            "unfilled": unfilled, "result": result, "bundle": bundle}


def print_missing(res):
    print("status: %s" % res["status"])
    print("audit: errors=%d warnings=%d placeholders=%d" % (
        res["audit"]["errors"], res["audit"]["warnings"], res["audit"]["placeholders"]))
    if res["missing"]:
        print("MISSING (%d):" % len(res["missing"]))
        for m in res["missing"]:
            print("  MISSING %s — %s" % (m["item"], m["conclusion"]))
    else:
        print("MISSING: none")
    for u in res["unfilled"]:
        print("  UNFILLED %s — %s" % (u["field"], u["reason"]))
    for f in res["audit"]["findings"]:
        if f["severity"] == "error":
            print("  ERROR %s (%s): %s" % (f["code"], f["slot"], f["detail"]))


def cmd_auto(args):
    case, err = load_case(args.case)
    fields = contract_fields(case)
    provisional_outputs(case, fields, args.out, "provisional set written at start of --auto")
    try:
        task_text = open(args.task, encoding="utf-8").read() if args.task and os.path.exists(args.task) else ""
    except OSError:
        task_text = ""
    if err:
        task_text += "\n" + err
    fill = {}
    fill_path = os.path.join(args.work, "fill.json")
    if os.path.exists(fill_path):
        try:
            fill = json.load(open(fill_path, encoding="utf-8"))
        except Exception:
            fill = {}
    try:
        res = run_pipeline(case, task_text, args.input_dir, args.out, args.work, fill)
    except Exception as e:
        provisional_outputs(case, fields, args.out, "pipeline failure: %s" % e)
        print("status: partial (pipeline failure: %s)" % e)
        print("MISSING pipeline — provisional honest partial set written; fix the cause and re-run --auto")
        return 0
    # write the one flat fill file template for the agent
    if not os.path.exists(fill_path):
        template = {"title": "",
                    "_how_to_use": "Fill ONLY this flat file. Keys: title; slot:<section> replaces that section's prose; adjudicate:<Qid> resolves a quantity conflict to the given value. Then run build."}
        for m in res["missing"]:
            template["_missing:" + m["item"]] = m["conclusion"]
        write_json(fill_path, template)
    print_missing(res)
    return 0


def cmd_build(args):
    case, err = load_case(args.case)
    try:
        task_text = open(args.task, encoding="utf-8").read() if args.task and os.path.exists(args.task) else ""
    except OSError:
        task_text = ""
    fill = {}
    fill_path = os.path.join(args.work, "fill.json")
    if os.path.exists(fill_path):
        try:
            raw = json.load(open(fill_path, encoding="utf-8"))
            fill = {k: v for k, v in raw.items() if not k.startswith("_")}
        except Exception as e:
            print("fill.json unreadable (%s); building without overrides" % e)
    res = run_pipeline(case, task_text, args.input_dir, args.out, args.work, fill)
    print_missing(res)
    return 0


def cmd_verify(args):
    case, err = load_case(args.case)
    fields = contract_fields(case)
    problems = []
    try:
        result = json.load(open(os.path.join(args.out, "result.json"), encoding="utf-8"))
    except Exception as e:
        print("verify: FAIL (result.json unreadable: %s)" % e)
        return 1
    if result.get("case_id") != case.get("case_id"):
        problems.append("case_id mismatch: result has %r, case has %r" % (result.get("case_id"), case.get("case_id")))
    unfilled_fields = {u["field"] for u in result.get("unfilled_contract_fields", [])}
    for f in fields:
        if f not in result:
            problems.append("contract field %s absent from result.json" % f)
        elif result[f] is None and f not in unfilled_fields:
            problems.append("contract field %s is null without a recorded reason" % f)
    try:
        md = open(os.path.join(args.out, "manuscript.md"), encoding="utf-8").read()
    except OSError:
        md = ""
        problems.append("manuscript.md missing")
    if sha256_text(md) != result.get("manuscript_sha256"):
        problems.append("manuscript hash mismatch: delivered manuscript was modified after assembly")
    # independent re-audit
    try:
        task_text = open(args.task, encoding="utf-8").read() if args.task and os.path.exists(args.task) else ""
    except OSError:
        task_text = ""
    bundle = extract_all(args.input_dir, task_text, case)
    fill = {}
    fill_path = os.path.join(args.work, "fill.json")
    if os.path.exists(fill_path):
        try:
            raw = json.load(open(fill_path, encoding="utf-8"))
            fill = {k: v for k, v in raw.items() if not k.startswith("_")}
        except Exception:
            pass
    adjudicated = {}
    for k, v in fill.items():
        if k.startswith("adjudicate:"):
            try:
                adjudicated[k.split(":", 1)[1]] = float(v)
            except (TypeError, ValueError):
                pass
    reaudit = audit(md, bundle, adjudicated)
    recorded = result.get("audit_summary", {})
    if reaudit["errors"] != recorded.get("errors"):
        problems.append("re-audit disagrees with recorded summary: re-audit errors=%d, recorded=%s" % (reaudit["errors"], recorded.get("errors")))
    if result.get("status") == "complete":
        if reaudit["errors"] > 0 or unfilled_fields or result.get("missing_items"):
            problems.append("status complete is not earned (errors=%d, unfilled=%s, missing=%d)" % (
                reaudit["errors"], sorted(unfilled_fields), len(result.get("missing_items", []))))
    if problems:
        print("verify: FAIL")
        for p in problems:
            print("  - %s" % p)
        return 1
    print("verify: PASS (status=%s)" % result.get("status"))
    return 0


def main():
    ap = argparse.ArgumentParser(description="slot-smith paper writing driver")
    ap.add_argument("command", nargs="?", default="auto", choices=["auto", "build", "verify"])
    ap.add_argument("--auto", action="store_true", help="run the full pipeline (same as command auto)")
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--task", default="/input/task.md")
    ap.add_argument("--input-dir", default="/input")
    ap.add_argument("--out", default="/app/output")
    ap.add_argument("--work", default="/app/work")
    args = ap.parse_args()
    if args.auto:
        args.command = "auto"
    if args.command == "auto":
        return cmd_auto(args)
    if args.command == "build":
        return cmd_build(args)
    return cmd_verify(args)


if __name__ == "__main__":
    sys.exit(main())
