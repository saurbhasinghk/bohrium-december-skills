#!/usr/bin/env python3
"""Zhouxi literature document parsing -- CLI entry point.

Pipeline: ingest material from the input directory into a line ledger
(encoding audit per line), reconstruct reading order by recursive XY-cut,
classify every line to a concluded verdict, rebuild table grids and
formula token streams, parse references with year-provenance checks, and
prove completeness by round-trip line accounting.

Modes:
  --auto   parse and write a contract-complete provisional deliverable set
           plus one flat review file for the agent to adjust.
  --build  apply the flat review file, rebuild, self-check, print MISSING.
  --run    --auto then --build in one invocation.
  --verify check an existing output directory against its case contract.

Any failure still writes a partial result.json naming its limits; the
process prints the failure loudly instead of dropping data silently.
"""
import argparse
import hashlib
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import gridform
import ledger

DEFAULT_INPUT = "/input"
DEFAULT_WORK = "/app/work"
DEFAULT_OUTPUT = "/app/output"

FIELD_ALIASES = [
    (("title", "标题"), "title"),
    (("author", "作者"), "authors"),
    (("affiliation", "单位", "机构"), "affiliations"),
    (("abstract", "摘要"), "abstract"),
    (("keyword", "关键词"), "keywords"),
    (("section", "章节", "structure", "结构", "heading"), "sections"),
    (("table", "表格"), "tables"),
    (("figure", "图", "caption"), "figures"),
    (("formula", "公式", "equation"), "formulas"),
    (("reference", "参考文献", "bibliograph"), "references"),
    (("footnote", "脚注"), "footnotes"),
    (("metadata", "元数据"), "metadata"),
    (("full_text", "全文", "text", "正文", "content"), "full_text"),
    (("evidence", "证据", "source", "来源"), "evidence"),
    (("damage", "损坏", "uncertain", "不确定"), "damage"),
    (("validation", "校验", "quality", "质量"), "validation"),
    (("status", "状态"), "status"),
    (("doi",), "doi"),
    (("page", "页数", "页码"), "page_count"),
]


def load_case(input_dir):
    case_path = os.path.join(input_dir, "case.json")
    case = {}
    if os.path.exists(case_path):
        case = json.load(open(case_path, encoding="utf-8"))
    case_id = case.get("case_id") or case.get("id") or case.get("caseId")
    contract = extract_contract(case)
    return case, case_id, contract


def extract_contract(case):
    """Normalize output_contract into a list of required field names."""
    raw = None
    for key in ("output_contract", "outputContract", "contract",
                "required_fields", "output_fields", "fields"):
        if key in case:
            raw = case[key]
            break
    fields = []
    if isinstance(raw, dict):
        fields = list(raw.keys())
    elif isinstance(raw, list):
        for item in raw:
            if isinstance(item, str):
                fields.append(item)
            elif isinstance(item, dict):
                name = item.get("name") or item.get("field") or item.get("key")
                if name:
                    fields.append(name)
    elif isinstance(raw, str):
        fields = [f.strip() for f in re.split(r"[,，;；\n]", raw) if f.strip()]
    return fields


def discover_material(input_dir, case):
    """Find the document material deterministically; never guess content."""
    candidates = []
    def walk(obj):
        if isinstance(obj, str):
            p = os.path.join(input_dir, obj)
            if os.path.isfile(p) and not obj.endswith(("case.json", "task.md")):
                candidates.append(p)
        elif isinstance(obj, dict):
            for v in obj.values():
                walk(v)
        elif isinstance(obj, list):
            for v in obj:
                walk(v)
    walk(case)
    if os.path.isdir(input_dir):
        for name in sorted(os.listdir(input_dir)):
            p = os.path.join(input_dir, name)
            if os.path.isfile(p) and name not in ("case.json", "task.md"):
                candidates.append(p)
    seen, uniq = set(), []
    for c in candidates:
        if c not in seen:
            seen.add(c)
            uniq.append(c)
    def rank(p):
        low = p.lower()
        if low.endswith(".pdf"):
            return 0
        if low.endswith(".json"):
            return 1
        if low.endswith((".txt", ".md")):
            return 2
        return 3
    uniq.sort(key=lambda p: (rank(p), p))
    return uniq[0] if uniq else None


def ingest(path):
    low = path.lower()
    if low.endswith(".pdf"):
        return ledger.ingest_pdf(path)
    if low.endswith(".json"):
        return ledger.ingest_layout(path)
    return ledger.ingest_text(path)


def run_parse(material_path):
    lines, meta = ingest(material_path)
    ordered, cut_log = ledger.order_lines(lines, meta)
    ordered = ledger.classify(ordered, meta, lines)
    metadata = ledger.extract_metadata(ordered, meta)
    sections = ledger.build_sections(ordered)
    tables = gridform.build_tables(ordered)
    figures = gridform.build_figures(ordered)
    formulas = gridform.build_formulas(ordered)
    references = ledger.parse_references(ordered)
    damage = ledger.damage_report(ordered, meta, lines)
    proof = ledger.roundtrip_proof(lines, ordered)
    footnotes = [{"text": l["text"], "anchor": l["anchor"], "line_id": l["id"]}
                 for l in ordered if l["verdict"] == "footnote"]
    stripped = [{"text": l["text"], "kind": l["verdict"],
                 "reason": l["verdict_reason"], "anchor": l["anchor"]}
                for l in ordered if (l["verdict"] or "").startswith("stripped")]
    anchored = sum(1 for l in ordered if l["anchor"])
    validation = {
        "required_fields": {
            "title": bool(metadata["title"]), "authors": bool(metadata["authors"]),
            "abstract": bool(metadata["abstract"]),
            "sections": any(s["level"] > 0 for s in sections),
            "references": bool(references)},
        "anchor_coverage": (anchored / len(ordered)) if ordered else 0.0,
        "reference_parse_rate": (
            sum(1 for r in references if r["parse_status"] == "full") / len(references)
            if references else None),
        "roundtrip_proof": proof,
        "damage_count": len(damage),
        "stripped_count": len(stripped),
        "cut_log": cut_log,
        "warnings": list(meta["notes"]),
    }
    if meta["mode"] == "text":
        validation["warnings"].append(
            "text mode: no coordinates, reading order taken as file order")
    full_text = "\n".join(
        p["text"] for s in sections for p in s["paragraphs"])
    payload = {
        "source": {"input_file": os.path.basename(material_path),
                   "mode": meta["mode"], "pages": meta["pages"],
                   "page_count": len(meta["pages"])},
        "metadata": metadata, "sections": sections, "tables": tables,
        "figures": figures, "formulas": formulas, "references": references,
        "footnotes": footnotes, "stripped": stripped, "damage": damage,
        "validation": validation, "full_text": full_text,
        "line_ledger": [{k: l[k] for k in
                         ("id", "page", "idx", "text", "block", "verdict",
                          "verdict_reason", "encoding", "anchor")}
                        for l in ordered],
    }
    return payload


def map_contract_field(field, payload, status):
    low = field.lower()
    kind = None
    for aliases, target in FIELD_ALIASES:
        if any(a in low or a in field for a in aliases):
            kind = target
            break
    if kind is None:
        return None, "no mapping for contract field '%s'; see ledger payload" % field
    if kind == "status":
        return status, None
    if kind == "evidence":
        ev = []
        for s in payload["sections"]:
            for p in s["paragraphs"]:
                ev.append({"element": p["id"], "anchor": p["anchor"]})
        for t in payload["tables"]:
            ev.append({"element": t["id"], "anchor": t["anchor"]})
        for f in payload["formulas"]:
            ev.append({"element": f["id"], "anchor": f["anchor"]})
        return ev, None
    if kind == "page_count":
        return payload["source"]["page_count"], None
    if kind in ("title", "authors", "affiliations", "abstract", "keywords", "doi"):
        value = payload["metadata"].get(kind)
        if value in (None, [], ""):
            return None, "field '%s' not present in source document" % kind
        return value, None
    value = payload.get(kind)
    if value in (None, [], ""):
        return None, "no %s elements found in source document" % kind
    return value, None


def assemble_result(case_id, contract, payload, status, change_records, overrides):
    result = {"case_id": case_id, "status": status}
    missing = []
    reasons = {}
    for field in contract:
        if field in overrides:
            result[field] = overrides[field]
            continue
        value, reason = map_contract_field(field, payload, status)
        result[field] = value
        if value is None:
            missing.append(field)
            reasons[field] = reason
    evidence = []
    for s in payload["sections"]:
        for p in s["paragraphs"]:
            evidence.append({"element": p["id"], "section": s["title"],
                             "anchor": p["anchor"]})
    for t in payload["tables"]:
        evidence.append({"element": t["id"], "anchor": t["anchor"]})
    for f in payload["formulas"]:
        evidence.append({"element": f["id"], "anchor": f["anchor"]})
    uncertainties = []
    for d in payload["damage"]:
        uncertainties.append("%s page %s: %s" % (d["kind"], d["page"], d["detail"]))
    for field, reason in reasons.items():
        uncertainties.append("contract field %s unfilled: %s" % (field, reason))
    result["evidence"] = evidence
    result["uncertainties"] = uncertainties
    result["sources"] = [payload["source"]]
    result["change_records"] = change_records
    result["parse"] = {k: payload[k] for k in
                       ("metadata", "sections", "tables", "figures", "formulas",
                        "references", "footnotes", "stripped", "damage",
                        "validation")}
    result["missing_fields"] = missing
    result["missing_reasons"] = reasons
    return result, missing


def render_markdown(payload):
    out = []
    md = payload["metadata"]
    out.append("# %s" % (md["title"] or "(title not detected)"))
    if md["authors"]:
        out.append("\nAuthors: %s" % ", ".join(md["authors"]))
    if md["abstract"]:
        out.append("\n## Abstract\n\n%s" % md["abstract"])
    for s in payload["sections"]:
        if s["level"] > 0:
            out.append("\n%s %s" % ("#" * (s["level"] + 1), s["title"]))
        for p in s["paragraphs"]:
            a = p["anchor"]
            out.append("\n%s\n\n<!-- anchor page=%s lines=%s-%s block=%s -->" % (
                p["text"], a["page"], a["line_start"], a["line_end"], a.get("block")))
    for t in payload["tables"]:
        out.append("\n## Table %s: %s" % (t["number"], t["caption"]))
        if t["columns"]:
            out.append("\n| %s |" % " | ".join(t["columns"]))
            out.append("|%s|" % "|".join("---" for _ in t["columns"]))
            for row in t["rows"]:
                out.append("| %s |" % " | ".join(row))
        for note in t["notes"]:
            out.append("\nNote: %s" % note)
    for f in payload["formulas"]:
        out.append("\n## Formula (%s)\n\n`%s`\n\nLaTeX-like: `%s`" % (
            f["number"], f["verbatim"], f["latex_like"]))
    if payload["references"]:
        out.append("\n## References")
        for r in payload["references"]:
            out.append("\n[%s] %s" % (r["number"], r["raw"]))
    if payload["damage"]:
        out.append("\n## Damage (reported, not reconstructed)")
        for d in payload["damage"]:
            out.append("\n- %s page %s: %s" % (d["kind"], d["page"], d["detail"]))
    return "\n".join(out) + "\n"


def write_outputs(output_dir, result, payload):
    os.makedirs(output_dir, exist_ok=True)
    with open(os.path.join(output_dir, "result.json"), "w", encoding="utf-8") as fh:
        json.dump(result, fh, ensure_ascii=False, indent=2, sort_keys=True)
    with open(os.path.join(output_dir, "ledger.json"), "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2, sort_keys=True)
    with open(os.path.join(output_dir, "document.md"), "w", encoding="utf-8") as fh:
        fh.write(render_markdown(payload))


def partial_result(case_id, contract, reason):
    result = {"case_id": case_id, "status": "unable-to-judge",
              "evidence": [], "uncertainties": [reason],
              "sources": [], "change_records": [{"change": "partial fallback",
                                                 "reason": reason}],
              "missing_fields": list(contract),
              "missing_reasons": {f: reason for f in contract}}
    for field in contract:
        if field not in result:
            result[field] = None
    return result


def write_partial(output_dir, case_id, contract, reason):
    os.makedirs(output_dir, exist_ok=True)
    result = partial_result(case_id, contract, reason)
    with open(os.path.join(output_dir, "result.json"), "w", encoding="utf-8") as fh:
        json.dump(result, fh, ensure_ascii=False, indent=2, sort_keys=True)
    with open(os.path.join(output_dir, "ledger.json"), "w", encoding="utf-8") as fh:
        json.dump({"damage": [{"kind": "pipeline_failure", "detail": reason}]},
                  fh, ensure_ascii=False, indent=2)
    with open(os.path.join(output_dir, "document.md"), "w", encoding="utf-8") as fh:
        fh.write("# Partial result\n\n%s\n" % reason)
    print("PARTIAL: %s" % reason)
    print("MISSING: %s" % (", ".join(contract) if contract else "none"))
    return result


def do_auto(args):
    case, case_id, contract = load_case(args.input_dir)
    material = discover_material(args.input_dir, case)
    if material is None:
        write_partial(args.output_dir, case_id, contract,
                      "no document material found under input directory")
        return 0
    try:
        payload = run_parse(material)
    except Exception as exc:  # loud partial, never silent
        write_partial(args.output_dir, case_id, contract,
                      "parse failed: %s: %s" % (type(exc).__name__, exc))
        return 0
    status = "partial" if payload["damage"] else "success"
    result, missing = assemble_result(
        case_id, contract, payload, status,
        [{"change": "provisional parse written by --auto"}], {})
    write_outputs(args.output_dir, result, payload)
    os.makedirs(args.work_dir, exist_ok=True)
    flat = {
        "_instructions": ("Edit only this file. line_verdict_overrides maps a "
                          "ledger line id to a corrected verdict; "
                          "repair_decisions maps a damaged line id to "
                          "'accept' or 'reject'; cell_text_overrides maps "
                          "'T<n>:r<row>c<col>' to corrected cell text; "
                          "contract_overrides maps a contract field to its "
                          "final value. Then run --build."),
        "line_verdict_overrides": {},
        "repair_decisions": {},
        "cell_text_overrides": {},
        "contract_overrides": {},
        "notes": "",
    }
    flat_path = os.path.join(args.work_dir, "review_flat.json")
    if not os.path.exists(flat_path):
        with open(flat_path, "w", encoding="utf-8") as fh:
            json.dump(flat, fh, ensure_ascii=False, indent=2)
    v = payload["validation"]
    print("AUTO mode=%s pages=%d sections=%d tables=%d figures=%d formulas=%d refs=%d"
          % (payload["source"]["mode"], payload["source"]["page_count"],
             len(payload["sections"]), len(payload["tables"]),
             len(payload["figures"]), len(payload["formulas"]),
             len(payload["references"])))
    print("roundtrip_proof_holds=%s damage=%d anchor_coverage=%.3f"
          % (v["roundtrip_proof"]["proof_holds"], v["damage_count"],
             v["anchor_coverage"]))
    print("MISSING: %s" % (", ".join(missing) if missing else "none"))
    print("flat review file: %s" % flat_path)
    return 0


def do_build(args):
    case, case_id, contract = load_case(args.input_dir)
    material = discover_material(args.input_dir, case)
    if material is None:
        write_partial(args.output_dir, case_id, contract,
                      "no document material found under input directory")
        return 0
    flat_path = os.path.join(args.work_dir, "review_flat.json")
    flat = {}
    if os.path.exists(flat_path):
        try:
            flat = json.load(open(flat_path, encoding="utf-8"))
        except json.JSONDecodeError as exc:
            write_partial(args.output_dir, case_id, contract,
                          "review_flat.json is not valid JSON: %s" % exc)
            return 0
    try:
        lines, meta = ingest(material)
        ordered, cut_log = ledger.order_lines(lines, meta)
        ordered = ledger.classify(ordered, meta, lines)
    except Exception as exc:
        write_partial(args.output_dir, case_id, contract,
                      "parse failed: %s: %s" % (type(exc).__name__, exc))
        return 0
    changes = []
    verdict_overrides = flat.get("line_verdict_overrides", {}) or {}
    by_id = {l["id"]: l for l in ordered}
    for lid, verdict in verdict_overrides.items():
        if lid in by_id:
            old = by_id[lid]["verdict"]
            by_id[lid]["verdict"] = verdict
            by_id[lid]["verdict_reason"] = "agent override via review_flat.json"
            changes.append({"line": lid, "change": "verdict %s -> %s" % (old, verdict)})
        else:
            changes.append({"line": lid, "change": "override ignored: unknown line id"})
    repair_decisions = flat.get("repair_decisions", {}) or {}
    for lid, decision in repair_decisions.items():
        if lid in by_id and by_id[lid]["encoding"].get("repair"):
            if decision == "accept":
                by_id[lid]["text"] = by_id[lid]["encoding"]["repair"]
                by_id[lid]["verdict"] = "body"
                by_id[lid]["verdict_reason"] = "mojibake repair accepted by agent"
                changes.append({"line": lid, "change": "repair accepted"})
            else:
                changes.append({"line": lid, "change": "repair rejected, verbatim kept"})
    metadata = ledger.extract_metadata(ordered, meta)
    sections = ledger.build_sections(ordered)
    tables = gridform.build_tables(ordered)
    cell_overrides = flat.get("cell_text_overrides", {}) or {}
    for key, text in cell_overrides.items():
        m = re.match(r"T(\d+):r(\d+)c(\d+)$", key)
        applied = False
        if m:
            for t in tables:
                if t["number"] == int(m.group(1)):
                    for cells in t["grid"]:
                        for cell in cells:
                            if cell["row"] == int(m.group(2)) and cell["col"] == int(m.group(3)):
                                cell["text"] = text
                                cell["conclusion"] = "agent_corrected"
                                applied = True
                    t["rows"] = [gridform.expand_row(grid_row, len(t["columns"]))
                                 for grid_row in t["grid"][len(t["header_levels"]):]]
        changes.append({"cell": key, "change": "cell text override applied" if applied
                        else "cell override ignored: no such cell"})
    figures = gridform.build_figures(ordered)
    formulas = gridform.build_formulas(ordered)
    references = ledger.parse_references(ordered)
    damage = ledger.damage_report(ordered, meta, lines)
    proof = ledger.roundtrip_proof(lines, ordered)
    footnotes = [{"text": l["text"], "anchor": l["anchor"], "line_id": l["id"]}
                 for l in ordered if l["verdict"] == "footnote"]
    stripped = [{"text": l["text"], "kind": l["verdict"],
                 "reason": l["verdict_reason"], "anchor": l["anchor"]}
                for l in ordered if (l["verdict"] or "").startswith("stripped")]
    anchored = sum(1 for l in ordered if l["anchor"])
    validation = {
        "required_fields": {
            "title": bool(metadata["title"]), "authors": bool(metadata["authors"]),
            "abstract": bool(metadata["abstract"]),
            "sections": any(s["level"] > 0 for s in sections),
            "references": bool(references)},
        "anchor_coverage": (anchored / len(ordered)) if ordered else 0.0,
        "reference_parse_rate": (
            sum(1 for r in references if r["parse_status"] == "full") / len(references)
            if references else None),
        "roundtrip_proof": proof, "damage_count": len(damage),
        "stripped_count": len(stripped), "cut_log": cut_log,
        "warnings": list(meta["notes"]),
    }
    if meta["mode"] == "text":
        validation["warnings"].append(
            "text mode: no coordinates, reading order taken as file order")
    payload = {
        "source": {"input_file": os.path.basename(material), "mode": meta["mode"],
                   "pages": meta["pages"], "page_count": len(meta["pages"])},
        "metadata": metadata, "sections": sections, "tables": tables,
        "figures": figures, "formulas": formulas, "references": references,
        "footnotes": footnotes, "stripped": stripped, "damage": damage,
        "validation": validation,
        "full_text": "\n".join(p["text"] for s in sections for p in s["paragraphs"]),
        "line_ledger": [{k: l[k] for k in
                         ("id", "page", "idx", "text", "block", "verdict",
                          "verdict_reason", "encoding", "anchor")} for l in ordered],
    }
    contract_overrides = flat.get("contract_overrides", {}) or {}
    for field in contract_overrides:
        changes.append({"field": field, "change": "contract override via review_flat.json"})
    status = "partial" if damage else "success"
    result, missing = assemble_result(case_id, contract, payload, status,
                                     changes or [{"change": "no flat-file changes"}],
                                     contract_overrides)
    write_outputs(args.output_dir, result, payload)
    ok = do_verify(args, quiet=False)
    print("MISSING: %s" % (", ".join(missing) if missing else "none"))
    print("BUILD status=%s changes=%d" % (status, len(changes)))
    return 0 if ok else 1


def do_verify(args, quiet=True):
    case, case_id, contract = load_case(args.input_dir)
    result_path = os.path.join(args.output_dir, "result.json")
    problems = []
    if not os.path.exists(result_path):
        problems.append("result.json missing")
        result = {}
    else:
        result = json.load(open(result_path, encoding="utf-8"))
    if result.get("case_id") != case_id:
        problems.append("case_id mismatch: %r != %r" % (result.get("case_id"), case_id))
    for field in contract:
        if field not in result:
            problems.append("contract field absent: %s" % field)
    for field in ("status", "evidence", "uncertainties"):
        if field not in result:
            problems.append("required field absent: %s" % field)
    ledger_path = os.path.join(args.output_dir, "ledger.json")
    if os.path.exists(ledger_path):
        payload = json.load(open(ledger_path, encoding="utf-8"))
        proof = payload.get("validation", {}).get("roundtrip_proof", {})
        if proof and not proof.get("proof_holds"):
            problems.append("roundtrip proof failed: missing=%s extra=%s"
                            % (proof.get("missing_line_ids"), proof.get("extra_line_ids")))
        for entry in payload.get("line_ledger", []):
            if not entry.get("verdict"):
                problems.append("line without concluded verdict: %s" % entry.get("id"))
                break
    else:
        problems.append("ledger.json missing")
    if problems:
        print("VERIFY FAIL")
        for p in problems:
            print(" - %s" % p)
        return False
    print("VERIFY PASS case_id=%s contract_fields=%d" % (case_id, len(contract)))
    return True


def main():
    parser = argparse.ArgumentParser(description="Zhouxi literature document parsing")
    parser.add_argument("--auto", action="store_true")
    parser.add_argument("--build", action="store_true")
    parser.add_argument("--run", action="store_true")
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--input-dir", default=DEFAULT_INPUT)
    parser.add_argument("--work-dir", default=DEFAULT_WORK)
    parser.add_argument("--output-dir", default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    if args.verify:
        return 0 if do_verify(args, quiet=False) else 1
    if args.build:
        return do_build(args)
    if args.run:
        do_auto(args)
        return do_build(args)
    return do_auto(args)


if __name__ == "__main__":
    sys.exit(main())
