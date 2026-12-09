#!/usr/bin/env python3
"""Slot-compiler discussion drafter — CLI.

  --auto : harvest /input, build atoms, compile a complete provisional
           discussion, write atoms.json + slots.tsv + audit.json +
           result.json, print MISSING / SELF_CHECK.
  build  : apply the agent's slots.tsv edits (the ONLY edited file),
           validate every sentence against its atom, fall back to the
           compiled sentence on any hard fidelity break, reassemble
           result.json, print MISSING / SELF_CHECK.
  verify : re-check a result.json against the case contract.

Stdlib only. No network, no credentials.
"""
import argparse
import csv
import hashlib
import io
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from atoms import (build_atoms, parse_outline_items, extract_design,
                   claim_strength, detect_language, extract_numbers)
from compiler import (compile_sentence, default_decision, audit_sentence,
                      assemble, word_count, PARAGRAPH_HOME)

# ---------------------------------------------------------------- harvesting
def read_text(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read()


def harvest(input_dir):
    case, task_md, materials = {}, "", []
    case_path = os.path.join(input_dir, "case.json")
    if os.path.exists(case_path):
        case = json.loads(read_text(case_path))
    for name in ("task.md", "task.txt"):
        p = os.path.join(input_dir, name)
        if os.path.exists(p):
            task_md = read_text(p)
            break
    for root, _dirs, files in os.walk(input_dir):
        for fn in sorted(files):
            if fn in ("case.json", "task.md", "task.txt"):
                continue
            if fn.lower().endswith((".txt", ".md", ".json")):
                materials.append(read_text(os.path.join(root, fn)))
    return case, task_md, materials


def pick(case, keys, default=None):
    for k in keys:
        if isinstance(case, dict) and case.get(k) not in (None, "", []):
            return case[k]
    return default


def case_id_of(case):
    return str(pick(case, ["case_id", "caseId", "case_code", "id"], "UNKNOWN"))


def contract_fields(case):
    oc = pick(case, ["output_contract", "outputFields", "required_fields",
                     "output_fields"], None)
    fields = []
    if isinstance(oc, dict):
        fields = list(oc.keys())
    elif isinstance(oc, list):
        for f in oc:
            if isinstance(f, str):
                fields.append(f)
            elif isinstance(f, dict):
                fields.append(str(f.get("name") or f.get("field") or f.get("key") or ""))
    return [f for f in fields if f]


def collect_texts(case, task_md, materials):
    """Record text, outline (structured or text), requirements text."""
    record = pick(case, ["research_record", "record", "study_record",
                         "materials_text", "source_text"], "")
    outline_struct = pick(case, ["outline", "outline_items", "discussion_outline"], None)
    outline_text = ""
    if isinstance(outline_struct, str):
        outline_text, outline_struct = outline_struct, None
    req = pick(case, ["requirements", "style_requirements", "writing_requirements"], "")
    if isinstance(req, (dict, list)):
        req = json.dumps(req, ensure_ascii=False)
    extra = []
    def walk(v, key=""):
        if isinstance(v, str) and len(v) >= 8:
            extra.append((key, v))
        elif isinstance(v, dict):
            for k, x in v.items():
                walk(x, k)
        elif isinstance(v, list):
            for x in v:
                walk(x, key)
    if not record:
        walk(case)
        record = "\n".join(v for k, v in extra
                           if any(h in k for h in ("record", "material", "study", "source", "text")))
    if not record:
        record = "\n".join(materials)
    if not outline_struct and not outline_text:
        outline_text = "\n".join(v for k, v in extra if "outline" in k)
    req_text = (str(req) + "\n" + task_md)
    return str(record), outline_struct, outline_text, req_text


def parse_word_range(req_text):
    m = re.search(r"(\d{2,5})\s*[-~至]\s*(\d{2,5})\s*(字|words)", req_text or "")
    if m:
        return int(m.group(1)), int(m.group(2))
    m = re.search(r"(?:不超过|至多|≤|max\w*)\s*(\d{2,5})\s*(字|words)", req_text or "", re.I)
    if m:
        return None, int(m.group(1))
    return None, None


# ---------------------------------------------------------------- pipeline
def run_pipeline(input_dir):
    case, task_md, materials = harvest(input_dir)
    record, outline_struct, outline_text, req_text = collect_texts(case, task_md, materials)
    items = parse_outline_items(outline_text, outline_struct if isinstance(outline_struct, list) else None)
    atoms = build_atoms(record, items)
    design = extract_design(record)
    csi, tier = claim_strength(design)
    lang = detect_language(record)
    rows = []
    for a in atoms:
        sent, mode = compile_sentence(a, tier, lang)
        rows.append({
            "atom_id": a["id"], "kind": a["kind"], "source": a["source"],
            "paragraph": PARAGRAPH_HOME.get(a["kind"], 2),
            "decision": default_decision(a),
            "compiled_sentence": sent, "compile_mode": mode,
            "agent_sentence": sent, "note": "",
        })
    return {"case": case, "record": record, "atoms": atoms, "design": design,
            "csi": csi, "tier": tier, "lang": lang, "rows": rows,
            "word_range": parse_word_range(req_text), "req_text": req_text}


def finalize(state, rows, work_dir, out_dir):
    atoms = {a["id"]: a for a in state["atoms"]}
    record, tier, lang = state["record"], state["tier"], state["lang"]
    seen_lim = set()
    verdicts, audit_rows = [], []
    for r in rows:
        a = atoms[r["atom_id"]]
        dec = r["decision"]
        if dec == "quarantine":
            r["final_sentence"] = ""
            verdict = "编码损坏-隔离（未写入正文）"
        elif dec == "omit_conflict":
            r["final_sentence"] = ""
            verdict = "已省略-提纲与记录冲突（以记录为准）"
        elif dec == "omit_covered":
            r["final_sentence"] = ""
            verdict = "已省略-事实已由记录原子承载"
        elif dec == "omit_context":
            r["final_sentence"] = ""
            verdict = "已省略-背景句不进讨论"
        elif dec == "omit":
            r["final_sentence"] = ""
            verdict = "已省略-Agent决定（结论已记录）"
        else:
            cand = (r.get("agent_sentence") or "").strip() or r["compiled_sentence"]
            hard, soft = audit_sentence(cand, a, tier, record, seen_lim)
            audit_rows.append({"atom_id": r["atom_id"], "hard": hard, "soft": soft,
                               "suggestion": r["compiled_sentence"] if hard else ""})
            if hard:
                r["final_sentence"] = r["compiled_sentence"]
                verdict = "已回退编译句（保真兜底：" + ";".join(hard) + "）"
            elif cand == r["compiled_sentence"]:
                r["final_sentence"] = cand
                verdict = "已写入-编译句"
            else:
                r["final_sentence"] = cand
                verdict = "已写入-Agent句通过校验"
            if a["kind"] in ("limitation", "boundary"):
                seen_lim.update(a["limitation_terms"])
        verdicts.append({"atom_id": r["atom_id"], "kind": a["kind"],
                         "decision": dec, "verdict": verdict,
                         "compile_mode": r["compile_mode"]})
    text = assemble(rows, lang)
    lo, hi = state["word_range"]
    wc = word_count(text, lang)
    notes = []
    if lo and wc < lo:
        notes.append(f"word_count {wc} below required minimum {lo}; no grounded material left to add without repetition")
    if hi and wc > hi:
        notes.append(f"word_count {wc} above required maximum {hi}; boundaries/negative results kept per boundary-protection rule")
    damaged = [a["id"] for a in state["atoms"] if a["kind"] == "damaged"]
    if damaged:
        notes.append("encoding-damaged atoms quarantined: " + ",".join(damaged))
    evidence = {
        "method": "slot-compiler: evidence atoms -> Claim Strength Index -> slot-grammar sentences -> atom-level fidelity audit",
        "design_features": state["design"], "claim_strength_index": state["csi"],
        "strength_tier": tier, "language": lang, "word_count": wc,
        "word_range": {"min": lo, "max": hi},
        "atom_verdicts": verdicts, "sentence_audit": audit_rows,
        "atoms_file": "atoms.json", "slots_file": "slots.tsv",
    }
    result_core = {"text": text, "word_count": wc, "language": lang}
    return text, result_core, evidence, notes, verdicts


ALIASES = {
    "text": "text", "discussion": "text", "discussion_text": "text",
    "body": "text", "content": "text", "manuscript": "text",
    "正文": "text", "讨论正文": "text", "讨论": "text",
    "evidence": "evidence", "drafting_notes": "evidence", "notes": "evidence",
    "依据": "evidence", "起草记录": "evidence", "核查记录": "evidence",
    "status": "status", "状态": "status",
    "uncertainties": "uncertainties", "不确定性": "uncertainties",
    "summary": "summary", "摘要": "summary", "说明": "summary",
    "word_count": "word_count", "字数": "word_count",
    "checklist": "checklist", "核查清单": "checklist", "自查": "checklist",
    "result": "result", "结果": "result",
}


def build_result(state, text, result_core, evidence, notes):
    case = state["case"]
    fields = contract_fields(case)
    summary = (f"Slot-compiled discussion: {len(state['atoms'])} atoms, "
               f"CSI={state['csi']} ({state['tier']}), {result_core['word_count']} "
               f"{'chars' if state['lang']=='zh' else 'words'}.")
    checklist = [f"{v['atom_id']} [{v['kind']}] {v['verdict']}" for v in evidence["atom_verdicts"]]
    canonical = {"result": result_core, "text": text, "evidence": evidence,
                 "drafting_notes": evidence, "summary": summary,
                 "word_count": result_core["word_count"], "checklist": checklist,
                 "uncertainties": notes}
    out = {"case_id": case_id_of(case)}
    unfilled = []
    for f in fields:
        key = ALIASES.get(f) or ALIASES.get(f.lower())
        if f in ("case_id", "status"):
            continue  # status is computed below and always present
        if key and key in canonical:
            out[f] = canonical[key]
        elif f in canonical:
            out[f] = canonical[f]
        else:
            out[f] = None
            unfilled.append(f)
    for k in ("result", "evidence", "uncertainties"):
        out.setdefault(k, canonical[k])
    if not text.strip():
        notes.append("no discussion text could be compiled from the materials")
    partial = bool(unfilled or not text.strip()
                   or notes and any("below" in n or "above" in n for n in notes))
    out["status"] = "partial" if partial else "completed"
    out["status_reason"] = ("; ".join(notes + (["unfilled contract fields: " + ",".join(unfilled)] if unfilled else []))
                            or "all contract fields filled from materials; every atom concluded")
    out["unfilled_contract_fields"] = unfilled
    return out, unfilled


def write_products(state, rows, work_dir, out_dir):
    os.makedirs(work_dir, exist_ok=True)
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(work_dir, "atoms.json"), "w", encoding="utf-8") as f:
        json.dump({"design": state["design"], "csi": state["csi"], "tier": state["tier"],
                   "atoms": state["atoms"]}, f, ensure_ascii=False, indent=2)
    with open(os.path.join(work_dir, "slots.tsv"), "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, delimiter="\t")
        w.writerow(["atom_id", "kind", "paragraph", "decision",
                    "compiled_sentence", "agent_sentence", "note"])
        for r in rows:
            w.writerow([r["atom_id"], r["kind"], r["paragraph"], r["decision"],
                        r["compiled_sentence"], r.get("agent_sentence", ""), r.get("note", "")])
    text, result_core, evidence, notes, _v = finalize(state, rows, work_dir, out_dir)
    with open(os.path.join(work_dir, "audit.json"), "w", encoding="utf-8") as f:
        json.dump(evidence, f, ensure_ascii=False, indent=2)
    result, unfilled = build_result(state, text, result_core, evidence, notes)
    with open(os.path.join(out_dir, "result.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    with open(os.path.join(out_dir, "discussion.txt"), "w", encoding="utf-8") as f:
        f.write(text + "\n")
    hard_left = [a for a in evidence["sentence_audit"] if a["hard"]]
    missing = []
    if unfilled:
        missing.append("contract:" + ",".join(unfilled))
    if not text.strip():
        missing.append("discussion_text_empty")
    print("MISSING: " + ("; ".join(missing) if missing else "none"))
    print(f"SELF_CHECK: {'FAIL' if (not text.strip()) else 'PASS'} "
          f"atoms={len(state['atoms'])} tier={state['tier']} csi={state['csi']} "
          f"words={result_core['word_count']} status={result['status']}")
    return result


def cmd_auto(args):
    state = run_pipeline(args.input_dir)
    write_products(state, state["rows"], args.work_dir, args.out_dir)
    return 0


def cmd_build(args):
    state = run_pipeline(args.input_dir)
    slots_path = os.path.join(args.work_dir, "slots.tsv")
    edited = {}
    if os.path.exists(slots_path):
        with open(slots_path, encoding="utf-8") as f:
            for row in csv.DictReader(f, delimiter="\t"):
                edited[row["atom_id"]] = row
    for r in state["rows"]:
        e = edited.get(r["atom_id"])
        if e:
            r["paragraph"] = int(e.get("paragraph") or r["paragraph"])
            r["decision"] = (e.get("decision") or r["decision"]).strip()
            r["agent_sentence"] = (e.get("agent_sentence") or "").strip()
            r["note"] = e.get("note", "")
    write_products(state, state["rows"], args.work_dir, args.out_dir)
    return 0


def cmd_verify(args):
    path = args.result or os.path.join(args.out_dir, "result.json")
    try:
        result = json.loads(read_text(path))
    except Exception as e:
        print(f"VERIFY: FAIL cannot read result: {e}")
        return 1
    problems = []
    if not result.get("case_id") or result["case_id"] == "UNKNOWN":
        problems.append("case_id missing/unknown")
    text = (result.get("result") or {}).get("text") or result.get("text") or ""
    if not text.strip():
        problems.append("discussion text empty")
    case = {}
    cp = os.path.join(args.input_dir, "case.json") if args.input_dir else ""
    if cp and os.path.exists(cp):
        case = json.loads(read_text(cp))
        if case_id_of(case) != result.get("case_id"):
            problems.append("case_id mismatch")
        for f in contract_fields(case):
            if f not in result:
                problems.append(f"contract field absent: {f}")
    ev = result.get("evidence") or {}
    for v in ev.get("atom_verdicts", []):
        if not v.get("verdict"):
            problems.append(f"atom {v.get('atom_id')} unconcluded")
    if problems:
        print("VERIFY: FAIL " + "; ".join(problems))
        return 1
    print("VERIFY: PASS")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--auto", action="store_true",
                    help="run the full provisional pipeline (default)")
    ap.add_argument("--input-dir", default="/input")
    ap.add_argument("--work-dir", default="/app/work")
    ap.add_argument("--out-dir", default="/app/output")
    ap.add_argument("--result", default="")
    ap.add_argument("cmd", nargs="?", default="auto",
                    choices=["auto", "build", "verify"])
    args = ap.parse_args()
    try:
        if args.cmd == "build":
            return cmd_build(args)
        if args.cmd == "verify":
            return cmd_verify(args)
        return cmd_auto(args)
    except Exception as e:  # partial-result fallback: never leave nothing
        out_dir = getattr(args, "out_dir", "/app/output")
        os.makedirs(out_dir, exist_ok=True)
        cid = "UNKNOWN"
        try:
            cid = case_id_of(json.loads(read_text(os.path.join(args.input_dir, "case.json"))))
        except Exception:
            pass
        partial = {"case_id": cid, "result": {"text": ""}, "evidence": {},
                   "status": "partial",
                   "status_reason": f"pipeline error: {type(e).__name__}: {e}",
                   "uncertainties": ["pipeline failed before drafting; no text fabricated"],
                   "unfilled_contract_fields": []}
        with open(os.path.join(out_dir, "result.json"), "w", encoding="utf-8") as f:
            json.dump(partial, f, ensure_ascii=False, indent=2)
        print(f"MISSING: pipeline_error:{e}")
        print("SELF_CHECK: FAIL partial result written")
        return 1


if __name__ == "__main__":
    sys.exit(main())
