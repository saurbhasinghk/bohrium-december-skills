#!/usr/bin/env python3
"""run.py — zhouxi-kb-qa pipeline entry.

Main path (one command):
  python3 run.py run --case /input/case.json --task /input/task.md \
      --input-dir /input --out-dir /app/output --work-dir /app/work
Writes a contract-complete provisional set first (--auto semantics are
always on), then inventories, builds the evidence graph, drafts
answers, and finalizes. The agent reviews /app/work/review_checklist.md
and edits only the flat file /app/work/agent_edits.jsonl, then:
  python3 run.py build --case /input/case.json --work-dir /app/work --out-dir /app/output
build applies the flat edits, re-derives proposition statuses and
verdicts from the remaining claims, derives every other field, prints
the MISSING list and SELF_CHECK. Build refuses to overwrite a drifted
output set, and run refuses to overwrite a good result when the input
paths look mispointed (guard). A standalone verify cross-checks
result.json against the artifacts and recomputes citation support:
  python3 run.py verify --case /input/case.json --out-dir /app/output --work-dir /app/work
Exit codes: 0 whenever result.json is written and verify passes
(partial results included), 1 verify FAIL, 2 bad input / guard refusal.
"""
import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import graph
import ledger as ledger_mod

# ------------------------------------------------------------ io helpers

def load_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return default


def write_json(path, obj):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def write_text(path, text):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(tmp, path)


def contract_fields(case):
    oc = (case or {}).get("output_contract") or {}
    if isinstance(oc, dict):
        return list(oc.keys())
    if isinstance(oc, list):
        out = []
        for item in oc:
            if isinstance(item, str):
                out.append(item)
            elif isinstance(item, dict) and item.get("field"):
                out.append(item["field"])
        return out
    return []


def case_id_of(case, case_path):
    if isinstance(case, dict) and case.get("case_id"):
        return str(case["case_id"])
    return "unknown-case"


# ------------------------------------------------------------ discovery

QUESTION_HINT = re.compile(r"[?？]|什么|多少|是否|如何|哪|为什么|何时|列出|比较|给出|求|计算|判断|说明|描述|what|how|which|when|why|list|compare|(?<![A-Za-z])(?:determine|calculate|describe|state|give)(?![A-Za-z])", re.I)
OPERATION_HINT = re.compile(r"recover|rebuild|restore|reindex|alias|恢复|重建索引|重建|别名|修复扫描|ocr", re.I)
_QUESTION_KEYS = ("questions", "question", "queries", "tasks", "question_list")


def _yaml_scalar(raw):
    raw = raw.strip()
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "\"'":
        return raw[1:-1]
    if raw.lower() in ("true", "yes"):
        return True
    if raw.lower() in ("false", "no"):
        return False
    if raw.lower() in ("null", "~", ""):
        return None
    try:
        return int(raw)
    except Exception:
        pass
    try:
        return float(raw)
    except Exception:
        return raw


def parse_yaml_manifest(text):
    """Minimal YAML subset for manifests: nested dicts by indentation,
    '- item' lists, list-of-dicts, plain/quoted scalars. Returns a
    dict or None when the text is outside the subset."""
    lines = []
    for raw in (text or "").splitlines():
        if not raw.strip() or raw.strip().startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        lines.append((indent, raw.strip()))
    if not lines:
        return None

    def parse_block(i, indent):
        if i >= len(lines):
            return None, i
        if lines[i][1].startswith("- "):
            out = []
            while i < len(lines) and lines[i][0] == indent and lines[i][1].startswith("- "):
                item_text = lines[i][1][2:].strip()
                if ":" in item_text and not item_text.startswith(("http://", "https://")):
                    k, _, v = item_text.partition(":")
                    item = {k.strip(): _yaml_scalar(v) if v.strip() else None}
                    i += 1
                    while i < len(lines) and lines[i][0] > indent:
                        sub, i = parse_block(i, lines[i][0])
                        if isinstance(sub, dict):
                            item.update(sub)
                    out.append(item)
                else:
                    out.append(_yaml_scalar(item_text))
                    i += 1
            return out, i
        out = {}
        while i < len(lines) and lines[i][0] == indent and not lines[i][1].startswith("- "):
            if ":" not in lines[i][1]:
                return None, i
            k, _, v = lines[i][1].partition(":")
            k = k.strip().strip("\"'")
            i += 1
            if v.strip():
                out[k] = _yaml_scalar(v)
            elif i < len(lines) and lines[i][0] > indent:
                out[k], i = parse_block(i, lines[i][0])
            else:
                out[k] = None
        return out, i

    try:
        result, _ = parse_block(0, lines[0][0])
        return result if isinstance(result, dict) else None
    except Exception:
        return None


def _collect_questions(obj, out, depth=0):
    if depth > 6:
        return
    if isinstance(obj, dict):
        for k, v in obj.items():
            lk = k.lower()
            if lk in _QUESTION_KEYS:
                if isinstance(v, str):
                    if len(v.strip()) >= 3:
                        out.append(v.strip())
                elif isinstance(v, list):
                    for item in v:
                        if isinstance(item, str):
                            out.append(item)
                        elif isinstance(item, dict):
                            for kk in ("question", "text", "query", "task", "prompt"):
                                if item.get(kk):
                                    out.append(str(item[kk]))
                                    break
                continue
            if lk == "task" and isinstance(v, str):
                for line in v.splitlines():
                    line = line.strip().lstrip("-*0123456789.、) ").strip()
                    if len(line) >= 4 and QUESTION_HINT.search(line):
                        out.append(line)
                continue
            _collect_questions(v, out, depth + 1)
    elif isinstance(obj, list):
        for item in obj:
            _collect_questions(item, out, depth + 1)


def discover(case, case_path, task_path, input_dir):
    questions, operations = [], []
    _collect_questions(case or {}, questions)
    task_text = ""
    if task_path and os.path.isfile(task_path):
        task_text = open(task_path, encoding="utf-8", errors="replace").read()
    in_q_section = False
    for raw_line in task_text.splitlines():
        stripped = raw_line.strip()
        if stripped.startswith("#"):
            in_q_section = bool(re.search(r"question|问题|任务|task|query", stripped, re.I))
            continue
        numbered = bool(re.match(r"^(?:[-*]\s*)?(?:\d+[.、)]|Q\d+\s*[:：.、])\s*", stripped))
        line = stripped.lstrip("-*0123456789.、) ").strip()
        line = re.sub(r"^Q\d+\s*[:：.、]\s*", "", line)
        if len(line) < 3:
            continue
        if OPERATION_HINT.search(line) and not QUESTION_HINT.search(line):
            operations.append(line)
        elif QUESTION_HINT.search(line) or (numbered and (in_q_section or re.match(r"^Q\d+", stripped))):
            questions.append(line)
    # extra question files under input
    corpus_files = []
    manifest = None
    recovered = {}
    skip_names = {os.path.basename(case_path) if case_path else "", os.path.basename(task_path) if task_path else ""}
    for root, dirs, files in os.walk(input_dir):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for fn in sorted(files):
            path = os.path.join(root, fn)
            rel = os.path.relpath(path, input_dir)
            if fn in skip_names and os.path.dirname(rel) == "":
                continue
            if fn.lower() in ("manifest.json", "manifest.yaml", "manifest.yml"):
                if fn.endswith(".json"):
                    manifest = load_json(path)
                else:
                    manifest = parse_yaml_manifest(open(path, encoding="utf-8", errors="replace").read())
                continue
            if "recovered" in rel.split(os.sep) or fn.endswith("_recovered.txt"):
                orig = rel.replace("recovered" + os.sep, "").replace("_recovered.txt", "")
                # map recovered text to original corpus relpath by stem
                recovered[orig] = open(path, encoding="utf-8", errors="replace").read()
                continue
            if fn.lower() in ("questions.json", "questions.txt", "questions.md"):
                if fn.endswith(".json"):
                    _collect_questions(load_json(path) or {}, questions)
                else:
                    for line in open(path, encoding="utf-8", errors="replace").read().splitlines():
                        line = line.strip().lstrip("-*0123456789.、) ").strip()
                        if QUESTION_HINT.search(line):
                            questions.append(line)
                continue
            corpus_files.append(path)
    # resolve recovered keys to actual corpus relpaths by stem match
    recovered_map = {}
    corpus_rels = [os.path.relpath(p, input_dir) for p in corpus_files]
    for key, text in recovered.items():
        stem = os.path.splitext(os.path.basename(key))[0]
        for rel in corpus_rels:
            if os.path.splitext(os.path.basename(rel))[0] == stem:
                recovered_map[rel] = text
    seen, uniq_q = set(), []
    for q in questions:
        q = q.strip()
        key = re.sub(r"[\s?？。.,，、:：;；]+", "", q.lower())
        if q and key not in seen:
            seen.add(key)
            uniq_q.append(q)
    return {"questions": uniq_q, "operations": operations, "corpus_files": corpus_files,
            "manifest": manifest, "recovered_map": recovered_map, "task_text": task_text}


# ------------------------------------------------------------ provisional

def provisional_result(case, reason):
    fields = contract_fields(case)
    result = {"case_id": case_id_of(case, None), "status": "部分完成",
              "status_reason": reason, "unfilled_contract_fields": list(fields),
              "sources": [], "uncertainties": [reason], "change_records": []}
    for f in fields:
        if f not in ("case_id", "status", "unfilled_contract_fields", "sources", "uncertainties", "change_records"):
            result[f] = None
    return result


def write_provisional(out_dir, work_dir, case, reason):
    os.makedirs(out_dir, exist_ok=True)
    os.makedirs(work_dir, exist_ok=True)
    write_json(os.path.join(out_dir, "result.json"), provisional_result(case, reason))
    for name, obj in (("answers.json", {"answers": []}), ("kb-index.json", {"documents": []}),
                      ("evidence-graph.json", {"edges": []}), ("qa-log.json", {"searches": []}),
                      ("citation-check.json", {"claims": [], "unanchored_claims": []}),
                      ("conflicts.json", {"conflicts": []}),
                      ("baseline-comparison.json", {"note": "provisional"})):
        write_json(os.path.join(out_dir, name), obj)
    write_text(os.path.join(out_dir, "answers.md"), "# Answers (provisional)\n\n%s\n" % reason)
    write_text(os.path.join(work_dir, "review_checklist.md"),
               "# Review checklist (provisional)\n\nMISSING: pipeline not yet run — %s\n" % reason)
    write_text(os.path.join(work_dir, "agent_edits.jsonl"), "")


# ------------------------------------------------------------ drafting

def _locator_str(loc):
    if not loc:
        return ""
    parts = []
    for k in ("page", "table", "row", "sheet", "slide", "paragraph", "json_path", "heading"):
        if loc.get(k) is not None:
            parts.append("%s %s" % (k, loc[k]))
    return ", ".join(parts)


_UNIT_DISPLAY = {"mg/l": "mg/L", "°c": "°C", "℃": "°C", "μg/l": "μg/L", "ug/l": "μg/L",
                 "ml": "mL", "μl": "μL", "ul": "μL", "l": "L", "g/l": "g/L"}


def _answer_unit(prop_detail):
    av = prop_detail.get("answer_value")
    if av is None:
        return ""
    for e in prop_detail.get("supports", []) + prop_detail.get("contradictions", []):
        for v in e.get("values", []):
            if v.get("value") == av or (prop_detail.get("kind") == "list" and v.get("value") in str(av)):
                unit = (v.get("unit") or "").strip()
                if unit in ("entity", "status", "date", "year", "p", ""):
                    return ""
                return _UNIT_DISPLAY.get(unit, unit)
    return ""


def _prop_public(p):
    conflicting = []
    for e in p.get("supports", []) + p.get("contradictions", []):
        for v in e.get("values", []):
            if v.get("value") not in conflicting:
                conflicting.append(v.get("value"))
    unit = _answer_unit(p)
    if p.get("unit_converted"):
        unit = graph._asked_unit(p["text"]) or unit
    if p.get("operation") and p.get("operands"):
        unit = {"share": "%", "pct_change": "%", "pct_points": "百分点", "ratio": "倍"}.get(
            p["operation"], (p["operands"][0].get("norm_unit") or unit) if p["operands"] else unit)
        if unit == "count":
            unit = _UNIT_DISPLAY.get((p["operands"][0].get("unit") or "").lower(), p["operands"][0].get("unit") or "")
        if p["operation"] == "timeline":
            unit = ""
    return {"proposition_id": p["proposition_id"], "text": p["text"], "kind": p["kind"],
            "status": p["status"], "answer_value": p["answer_value"],
            "answer_unit": unit,
            "conflicting_values": conflicting if p["status"] == "conflicting" else [],
            "nearest_evidence": [{"anchor": e["anchor"], "doc_id": e["doc_id"],
                                  "sentence": e["sentence"], "why": e.get("why", "")}
                                 for e in p.get("nearest", [])[:3]],
            "adjudication": p["adjudication"],
            "operation": p.get("operation"),
            "stated_aggregate": p.get("stated_aggregate"),
            "operands": [{"label": o["label"], "value": o["value"], "unit": o.get("unit", ""),
                          "norm_value": o.get("norm_value"), "norm_unit": o.get("norm_unit"),
                          "anchor": o["anchor"], "doc_id": o["doc_id"]} for o in p.get("operands", [])],
            "conditioned_values": p.get("conditioned_values", []),
            "stage_values": p.get("stage_values", {}),
            "conflict_basis": p.get("conflict_basis"),
            "unit_converted": bool(p.get("unit_converted")),
            "original_value": p.get("original_value"),
            "premise_not_in_kb": bool(p.get("premise_not_in_kb")),
            "detection_limit": any(v.get("detection_limit") for e in p.get("supports", []) for v in e.get("values", [])),
            "exceptions": sorted({e.get("exception") for e in p.get("supports", []) if e.get("exception")})}


def _operation_sentence(prop, question):
    zh = bool(re.search(r"[\u4e00-\u9fff]", question or ""))
    op = prop.get("operation")
    val = prop.get("answer_value")
    ops = prop.get("operands", [])
    unit = {"share": "%", "pct_change": "%", "pct_points": "百分点", "ratio": "倍"}.get(op, "")
    if not unit and ops:
        unit = ops[0].get("norm_unit") or ""
        if unit == "count":
            unit = _UNIT_DISPLAY.get((ops[0].get("unit") or "").lower(), ops[0].get("unit") or "")
    parts = []
    seen = set()
    for o in ops:
        key = (o["label"], str(o["value"]))
        if key in seen:
            continue
        seen.add(key)
        lab = {"planned": "计划", "actual": "实际", "__total__": "总计",
               "__from__": "提升前", "__to__": "提升后"}.get(o["label"], o["label"])
        lab = re.sub(r"#\d+$", "", lab)  # doc-fallback labels (a#1) carry stray digits
        u = _UNIT_DISPLAY.get((o.get("unit") or "").lower(), o.get("unit") or "")
        parts.append("%s %s%s" % (lab, o["value"], (" " + u) if u and u not in ("count",) else ""))
    joined = "、".join(parts)
    names = {"sum": "合计", "mean": "平均", "ratio": "比值", "diff": "相差",
             "share": "占比", "pct_points": "相差", "pct_change": "增幅"}
    if prop.get("stated_aggregate"):
        # the source states the aggregate itself; parts are cited as
        # context, the stated value is the answer (recomputation is
        # recorded in adjudication, not printed as a derivation)
        name = names.get(op, "计算结果")
        return ("%s为 %s%s（源文件明示，分项数值见引用）。" % (name, val, (" " + unit) if unit else "")) if zh else \
            ("The %s is %s%s (stated in the source; part values cited)." % (op, val, (" " + unit) if unit else ""))
    if op == "timeline":
        dates = []
        for o in ops:
            if str(o["value"]) not in dates:
                dates.append(str(o["value"]))
        dates.sort()
        return ("按时间顺序：%s。" % "、".join(dates)) if zh else ("In chronological order: %s." % ", ".join(dates))
    if op == "compare_max":
        detail = prop.get("op_detail") or {}
        winner = detail.get("winner") or {}
        wlab = winner.get("label", "")
        return ("%s更高（%s%s；其余：%s）。" % (wlab, val, (" " + unit) if unit else "", joined)) if zh else \
            ("%s is highest (%s%s; others: %s)." % (wlab, val, (" " + unit) if unit else "", joined))
    names = {"sum": "合计", "mean": "平均", "ratio": "比值", "diff": "相差",
             "share": "占比", "pct_points": "相差", "pct_change": "增幅"}
    name = names.get(op, "计算结果")
    return ("%s为 %s%s（由 %s 计算）。" % (name, val, (" " + unit) if unit else "", joined)) if zh else \
        ("The %s is %s%s (computed from %s)." % (op, val, (" " + unit) if unit else "", joined))


def draft_answers(ledger, questions):
    sentences = graph._sentences_of(ledger)
    answers = []
    edges_all = []
    for i, q in enumerate(questions, 1):
        qid = "Q%d" % i
        try:
            res = graph.answer_question(qid, q, ledger, sentences)
        except Exception as exc:  # one bad question never sinks the run
            res = {"question_id": qid, "question": q, "verdict": "not_in_kb",
                   "propositions": [{"proposition_id": "P1", "text": q, "kind": "general",
                                     "status": "absent", "answer_value": None,
                                     "supports": [], "contradictions": [], "absences": [],
                                     "nearest": [{"anchor": "", "doc_id": "", "sentence": "",
                                                  "why": "pipeline error on this question: %s: %s" % (type(exc).__name__, exc)}],
                                     "adjudication": {"warrant": "question isolated after pipeline error %s" % type(exc).__name__}}],
                   "searches": []}
        claims = []
        cn = 0
        seen_claim_keys = set()

        def _add_claim(text, prop_id, citations, **flags):
            nonlocal cn
            layer = flags.get("layer", "stated")
            key = (prop_id, layer, tuple((c["anchor"], c["quote"]) for c in citations),
                   text if layer == "synthesized" else "")
            if key in seen_claim_keys:
                return None
            seen_claim_keys.add(key)
            cn += 1
            claim = {"claim_id": "%s-C%d" % (qid, cn), "layer": flags.pop("layer", "stated"),
                     "text": text, "proposition_id": prop_id, "citations": citations}
            claim.update(flags)
            claims.append(claim)
            return claim

        for prop in res["propositions"]:
            for e in prop["supports"]:
                _add_claim(e["sentence"], prop["proposition_id"],
                           [{"anchor": e["anchor"], "doc_id": e["doc_id"],
                             "quote": e["sentence"], "locator": e["locator"],
                             "locator_str": _locator_str(e["locator"])}])
                edges_all.append(dict(e, question_id=qid, proposition_id=prop["proposition_id"]))
            for e in prop["contradictions"]:
                _add_claim(e["sentence"], prop["proposition_id"],
                           [{"anchor": e["anchor"], "doc_id": e["doc_id"],
                             "quote": e["sentence"], "locator": e["locator"],
                             "locator_str": _locator_str(e["locator"])}],
                           counter_side=True)
                edges_all.append(dict(e, question_id=qid, proposition_id=prop["proposition_id"]))
            for e in prop["absences"]:
                _add_claim(e["sentence"], prop["proposition_id"],
                           [{"anchor": e["anchor"], "doc_id": e["doc_id"],
                             "quote": e["sentence"], "locator": e["locator"],
                             "locator_str": _locator_str(e["locator"])}],
                           absence_evidence=True)
                edges_all.append(dict(e, question_id=qid, proposition_id=prop["proposition_id"]))
            # operation propositions: operand claims + one synthesized
            # claim carrying the computed result, cited to every operand
            if prop.get("operation") and prop.get("operands"):
                op_cites = []
                for o in prop["operands"]:
                    cit = {"anchor": o["anchor"], "doc_id": o["doc_id"], "quote": o["sentence"],
                           "locator": o["locator"], "locator_str": _locator_str(o["locator"])}
                    added = _add_claim(o["sentence"], prop["proposition_id"], [cit],
                                       operand=True, operand_label=o["label"], operation=prop["operation"])
                    if added is None:
                        # the operand sentence is already a support claim:
                        # mark it as the operand carrier instead
                        for c in claims:
                            if c.get("proposition_id") == prop["proposition_id"] and \
                                    any(cc["anchor"] == cit["anchor"] and cc["quote"] == cit["quote"] for cc in c.get("citations", [])):
                                c["operand"] = True
                                c["operand_label"] = o["label"]
                                c["operation"] = prop["operation"]
                                break
                    if cit not in op_cites:
                        op_cites.append(cit)
                if prop["status"] == "settled" and prop["answer_value"] is not None:
                    synth_text = _operation_sentence(prop, q)
                    synth_cites = list(op_cites)
                    synth_kw = {}
                    if prop.get("stated_aggregate"):
                        sa = prop["stated_aggregate"]
                        scit = {"anchor": sa["anchor"], "doc_id": sa["doc_id"], "quote": sa["sentence"],
                                "locator": sa["locator"], "locator_str": _locator_str(sa["locator"])}
                        if scit not in synth_cites:
                            synth_cites.append(scit)
                        synth_kw = {"stated_value": sa["value"], "recomputed_value": sa.get("recomputed_value")}
                    _add_claim(synth_text, prop["proposition_id"], synth_cites,
                               layer="synthesized", operation=prop["operation"],
                               computed_from=[o["value"] for o in prop["operands"]],
                               operand_labels=[o["label"] for o in prop["operands"]],
                               **synth_kw)
        # synthesized comparison claim across two settled propositions
        settled_vals = [(p["proposition_id"], p["answer_value"]) for p in res["propositions"]
                        if p["status"] == "settled" and p["answer_value"] is not None and not p.get("operation")]
        q_op = graph.detect_operation(q)
        if res["verdict"] == "answered" and len(settled_vals) >= 2 and q_op in ("diff", "ratio", "pct_points", "pct_change"):
            try:
                operands = []
                for p in res["propositions"][:2]:
                    if p["supports"] and p["supports"][0]["values"]:
                        v = p["supports"][0]["values"][0]
                        operands.append({"label": p["proposition_id"], "value": v["value"],
                                         "unit": v.get("unit", ""), "norm_value": v.get("norm_value"),
                                         "norm_unit": v.get("norm_unit")})
                op_value, op_unit, _detail = graph.compute_operation(q_op, operands, q)
                if op_value is not None:
                    cites = []
                    for p in res["propositions"][:2]:
                        if p["supports"]:
                            e = p["supports"][0]
                            cites.append({"anchor": e["anchor"], "doc_id": e["doc_id"], "quote": e["sentence"],
                                          "locator": e["locator"], "locator_str": _locator_str(e["locator"])})
                    zh_q = bool(re.search(r"[\u4e00-\u9fff]", q))
                    unit_txt = (" " + op_unit) if op_unit and op_unit not in ("count",) else ""
                    if q_op == "ratio":
                        text = ("两值之比为 %s 倍（%s 与 %s）。" % (op_value, settled_vals[0][1], settled_vals[1][1])) if zh_q else \
                            ("The ratio is %s (%s vs %s)." % (op_value, settled_vals[0][1], settled_vals[1][1]))
                    elif q_op in ("pct_points", "pct_change"):
                        text = ("两值相差 %s%s（%s 与 %s）。" % (op_value, unit_txt, settled_vals[0][1], settled_vals[1][1])) if zh_q else \
                            ("The difference is %s%s (%s vs %s)." % (op_value, unit_txt, settled_vals[0][1], settled_vals[1][1]))
                    else:
                        text = ("两值相差 %s%s（%s 与 %s）。" % (op_value, unit_txt, settled_vals[0][1], settled_vals[1][1])) if zh_q else \
                            ("The two values differ by %s%s (%s vs %s)." % (op_value, unit_txt, settled_vals[0][1], settled_vals[1][1]))
                    _add_claim(text, settled_vals[0][0], cites, layer="synthesized",
                               operation=q_op, computed_from=[settled_vals[0][1], settled_vals[1][1]],
                               operand_labels=[settled_vals[0][0], settled_vals[1][0]])
            except Exception:
                pass
        # searchable-latest honesty: an answer drawn from an older readable
        # version while the true latest is unreadable is provisional
        verdict = res["verdict"]
        if verdict == "answered":
            cited_docs = {cit["doc_id"] for c in claims for cit in c.get("citations", [])}
            for rel in ledger.get("version_relations", []):
                if rel.get("latest_unreadable") and rel.get("searchable_latest") in cited_docs:
                    verdict = "partially_answered"
                    res["propositions"][0]["adjudication"] = {
                        "warrant": "searchable-latest fallback: newest version %s is unreadable, answer drawn from %s and is provisional" % (rel["latest"], rel["searchable_latest"])}
        answers.append({"question_id": qid, "question": q, "verdict": verdict,
                        "propositions": [_prop_public(p) for p in res["propositions"]],
                        "claims": claims, "searches": res["searches"],
                        "premise_notes": res.get("premise_notes", []),
                        "_prop_detail": res["propositions"]})
    return answers, edges_all


def _missing_what(prop, zh):
    kind = prop.get("kind")
    table_zh = {"numeric": "载明该数值及单位的现行记录", "p_value": "含统计检验 p 值的结果表或报告",
                "date": "载明该日期的记录", "entity": "载明该名称的现行文件",
                "list": "完整清单文件", "status": "载明该状态的现行文件"}
    table_en = {"numeric": "a current record stating the value with its unit",
                "p_value": "a results table or report carrying the p-value",
                "date": "a record stating the date", "entity": "a current document stating the name",
                "list": "a complete list document", "status": "a current document stating the status"}
    return (table_zh if zh else table_en).get(kind, "能结算该命题的现行文件" if zh else "a current document settling the proposition")


def derive_direct_answer(ans):
    zh = bool(re.search(r"[\u4e00-\u9fff]", ans.get("question", "")))
    sentences, mapping = [], []
    # premise corrections lead the answer
    for note in ans.get("premise_notes", []):
        if note.get("type") == "version_not_in_kb":
            sentences.append(("前提纠正：知识库中没有 v%s 版文件（现有版本：%s），该版本的问题无法由现有证据回答"
                              % (note.get("wanted_version"), note.get("available_versions"))) if zh else
                             ("Premise correction: version v%s is not in the knowledge base (available: %s)"
                              % (note.get("wanted_version"), note.get("available_versions"))))
            mapping.append({"sentence": sentences[-1], "claim_ids": []})
        elif note.get("type") == "numeric_premise_corrected":
            sentences.append(("前提纠正：问题预设的 %s 与知识库证据不一致，证据值为 %s"
                              % (note.get("presupposed"), note.get("evidence_value"))) if zh else
                             ("Premise correction: the presupposed %s contradicts the evidence value %s"
                              % (note.get("presupposed"), note.get("evidence_value"))))
            mapping.append({"sentence": sentences[-1], "claim_ids": []})
    synth_by_prop = {}
    for c in ans["claims"]:
        if c.get("layer") == "synthesized":
            synth_by_prop.setdefault(c.get("proposition_id"), []).append(c)
    for prop in ans["propositions"]:
        pid = prop["proposition_id"]
        if prop["status"] == "settled" and prop["answer_value"] is not None:
            cids = [c["claim_id"] for c in ans["claims"] if c.get("proposition_id") == pid and not c.get("counter_side")]
            unit = prop.get("answer_unit", "")
            unit_txt = (" " + unit) if unit else ""
            if prop.get("operation") and synth_by_prop.get(pid):
                sentences.append("%s: %s" % (prop["text"], synth_by_prop[pid][0]["text"]))
            elif prop.get("conditioned_values"):
                parts = ["%s %s%s" % (cv["condition"], cv["value"], unit_txt) for cv in prop["conditioned_values"]]
                sentences.append(("%s: %s（按条件区分）" % (prop["text"], "、".join(parts))) if zh
                                 else ("%s: %s (by condition)" % (prop["text"], ", ".join(parts))))
            elif prop.get("stage_values"):
                labels = {"planned": "计划", "actual": "实际"} if zh else {"planned": "planned", "actual": "actual"}
                parts = ["%s %s%s" % (labels.get(k, k), prop["stage_values"][k], unit_txt)
                         for k in ("planned", "actual") if k in prop["stage_values"]]
                sentences.append(("%s: %s（计划与实际并列）" % (prop["text"], "、".join(parts))) if zh
                                 else ("%s: %s (planned vs actual)" % (prop["text"], ", ".join(parts))))
            else:
                sent = "%s: %s%s" % (prop["text"], prop["answer_value"], unit_txt)
                adj = prop.get("adjudication") or {}
                if adj.get("superseded_values"):
                    old = "、".join(str(v) for v in adj["superseded_values"])
                    src = adj.get("citation_doc_id") or ""
                    sent += ("（旧值 %s 已被更正，见 %s）" % (old, src)) if zh else \
                        (" (superseded value %s corrected; see %s)" % (old, src))
                if prop.get("unit_converted") and prop.get("original_value") is not None:
                    sent += ("（原文为 %s）" % prop["original_value"]) if zh else (" (as written: %s)" % prop["original_value"])
                if prop.get("exceptions"):
                    sent += ("（注：%s）" % "、".join(prop["exceptions"])) if zh else (" (note: %s)" % ", ".join(prop["exceptions"]))
                # detection-limit answers read as 未检出， not as a value;
                # other "<" bounds (p<0.05) read as 小于
                if str(prop["answer_value"]).startswith("<") and prop.get("detection_limit"):
                    sent = ("%s: 未检出，低于检出限 %s%s" % (prop["text"], str(prop["answer_value"])[1:], unit_txt)) if zh else \
                        ("%s: not detected, below the detection limit %s%s" % (prop["text"], str(prop["answer_value"])[1:], unit_txt))
                elif str(prop["answer_value"]).startswith("<"):
                    sent = ("%s: 小于 %s%s" % (prop["text"], str(prop["answer_value"])[1:], unit_txt)) if zh else \
                        ("%s: less than %s%s" % (prop["text"], str(prop["answer_value"])[1:], unit_txt))
                elif str(prop["answer_value"]).startswith("≥"):
                    sent = ("%s: 不低于 %s%s" % (prop["text"], str(prop["answer_value"])[1:], unit_txt)) if zh else \
                        ("%s: at least %s%s" % (prop["text"], str(prop["answer_value"])[1:], unit_txt))
                elif str(prop["answer_value"]).startswith("≤"):
                    sent = ("%s: 不超过 %s%s" % (prop["text"], str(prop["answer_value"])[1:], unit_txt)) if zh else \
                        ("%s: at most %s%s" % (prop["text"], str(prop["answer_value"])[1:], unit_txt))
                sentences.append(sent)
            mapping.append({"sentence": sentences[-1], "claim_ids": cids})
        elif prop["status"] == "conflicting":
            cids = [c["claim_id"] for c in ans["claims"] if c.get("proposition_id") == pid]
            basis = prop.get("conflict_basis") or {}
            sides = basis.get("sides") or []
            unit = prop.get("answer_unit", "")
            if sides:
                side_txt = []
                for s in sides:
                    extra = []
                    if s.get("version") is not None:
                        extra.append("v%s" % s["version"])
                    if s.get("doc_date"):
                        extra.append(str(s["doc_date"]))
                    if s.get("stage") in ("planned", "actual"):
                        extra.append({"planned": "计划", "actual": "实际"}.get(s["stage"], s["stage"]) if zh else s["stage"])
                    if zh:
                        side_txt.append("%s%s（%s%s）" % (s["value"], (" " + unit) if unit else "", s["doc_id"],
                                                         ("，" + "，".join(extra)) if extra else ""))
                    else:
                        side_txt.append("%s%s (%s%s)" % (s["value"], (" " + unit) if unit else "", s["doc_id"],
                                                         (", " + ", ".join(extra)) if extra else ""))
                joined = (" 与 ".join(side_txt) if zh else " vs ".join(side_txt))
                sentences.append(("%s: 证据冲突：%s；无更正/版本/阶段依据可裁决，双方并列" % (prop["text"], joined)) if zh
                                 else ("%s: conflicting evidence: %s; no correction/version/stage warrant adjudicates" % (prop["text"], joined)))
            else:
                cvals = prop.get("conflicting_values") or []
                vtxt = (" 与 ".join(str(v) for v in cvals) if zh else " vs ".join(str(v) for v in cvals))
                sentences.append(("%s: 证据冲突（%s，见 claims）" % (prop["text"], vtxt)) if zh
                                 else ("%s: conflicting evidence (%s; see claims)" % (prop["text"], vtxt)))
            mapping.append({"sentence": sentences[-1], "claim_ids": cids})
        elif prop["status"] in ("absent", "weak"):
            if prop.get("premise_not_in_kb"):
                sentences.append(("%s: 知识库中未确立（所问版本不在库中，缺该版本文件）" % prop["text"]) if zh
                                 else ("%s: not established (the asked version is not in the KB)" % prop["text"]))
            else:
                sentences.append(("%s: 知识库中未确立（缺：%s）" % (prop["text"], _missing_what(prop, zh))) if zh
                                 else ("%s: not established in the knowledge base (missing: %s)" % (prop["text"], _missing_what(prop, zh))))
            mapping.append({"sentence": sentences[-1], "claim_ids": []})
    # cross-proposition synthesized sentences (comparison across props)
    prop_ids = {p["proposition_id"] for p in ans["propositions"]}
    for pid, synths in synth_by_prop.items():
        prop = next((p for p in ans["propositions"] if p["proposition_id"] == pid), None)
        if prop and not prop.get("operation"):
            for c in synths:
                sentences.append(c["text"])
                mapping.append({"sentence": c["text"], "claim_ids": [c["claim_id"]]})
    # source naming when the question asks which document
    if re.search(r"哪份文件|哪个文件|哪份文档|出自|出处|which (?:document|file)", ans.get("question", ""), re.I):
        docs = []
        for c in ans["claims"]:
            for cit in c.get("citations", []):
                if cit["doc_id"] not in docs:
                    docs.append(cit["doc_id"])
        if docs:
            sentences.append(("依据文件：%s。" % "、".join(docs)) if zh else ("Source document(s): %s." % ", ".join(docs)))
            mapping.append({"sentence": sentences[-1],
                            "claim_ids": [c["claim_id"] for c in ans["claims"]]})
    return " ".join(sentences), mapping


UNCERTAINTY_CATEGORIES = ("证据不足", "证据冲突", "不可读", "权限受限")


def gap_text(ans, ledger):
    zh = bool(re.search(r"[\u4e00-\u9fff]", ans.get("question", "")))
    gaps = []
    for prop in ans["propositions"]:
        if prop["status"] in ("absent", "weak"):
            detail = next((p for p in ans.get("_prop_detail", []) if p["proposition_id"] == prop["proposition_id"]), {})
            nearest = detail.get("nearest") or prop.get("nearest_evidence") or []
            why = nearest[0]["why"] if nearest else ("无候选句命中命题概念" if zh else "no candidate sentence matched the proposition concepts")
            near_txt = ""
            if nearest and nearest[0].get("sentence"):
                near_txt = ("；最近证据：%s「%s」" % (nearest[0].get("anchor", ""), nearest[0]["sentence"])) if zh else \
                    ("; nearest evidence: %s \"%s\"" % (nearest[0].get("anchor", ""), nearest[0]["sentence"]))
            if prop.get("premise_not_in_kb"):
                gaps.append(("%s (%s): 缺口类别：证据不足；缺：所问版本的文件本身；%s%s"
                             % (prop["proposition_id"], prop["text"], why, near_txt)) if zh else
                            ("%s (%s): category: insufficient evidence; missing: the asked version's document itself; %s%s"
                             % (prop["proposition_id"], prop["text"], why, near_txt)))
            else:
                gaps.append(("%s (%s): 缺口类别：证据不足；缺：%s；未结算原因：%s%s"
                             % (prop["proposition_id"], prop["text"], _missing_what(prop, zh), why, near_txt)) if zh else
                            ("%s (%s): category: insufficient evidence; missing: %s; why unsettled: %s%s"
                             % (prop["proposition_id"], prop["text"], _missing_what(prop, zh), why, near_txt)))
        if prop["status"] == "conflicting":
            basis = prop.get("conflict_basis") or {}
            attempts = "；".join(basis.get("adjudication_attempts") or [])
            gaps.append(("%s (%s): 缺口类别：证据冲突；双方值与出处已并列；裁决尝试：%s"
                         % (prop["proposition_id"], prop["text"], attempts or "无可裁决依据")) if zh else
                        ("%s (%s): category: conflicting evidence; both sides cited; adjudication attempts: %s"
                         % (prop["proposition_id"], prop["text"], attempts or "no warrant")))
    if ans["verdict"] != "answered":
        for d in ledger["documents"]:
            if d["status"] == "permission_denied":
                gaps.append(("缺口类别：权限受限；文件 %s 无读取权限，未检索（不绕过访问控制）" % d["path"]) if zh else
                            ("category: permission restricted; %s was not searchable (access controls are never bypassed)" % d["path"]))
            elif d["status"] != "indexed":
                gaps.append(("缺口类别：不可读；文件 %s 状态 %s，未检索，若其含相关内容可能影响本答" % (d["path"], d["status"])) if zh else
                            ("category: unreadable; %s (%s) was not searchable and could affect this answer" % (d["path"], d["status"])))
    return gaps


def uncertainty_of(ans, ledger):
    zh = bool(re.search(r"[\u4e00-\u9fff]", ans.get("question", "")))
    cats = []
    if any(p["status"] == "conflicting" for p in ans["propositions"]):
        cats.append("证据冲突")
    if any(p["status"] in ("absent", "weak") for p in ans["propositions"]):
        cats.append("证据不足")
    if ans["verdict"] != "answered":
        if any(d["status"] == "permission_denied" for d in ledger["documents"]):
            cats.append("权限受限")
        if any(d["status"] != "indexed" and d["status"] != "permission_denied" for d in ledger["documents"]):
            cats.append("不可读")
    if not cats:
        detail = "全部命题已由可引用证据结算" if zh else "every proposition settled by citable evidence"
        return {"category": "无", "categories": [], "detail": detail}
    detail = ("；".join(g for g in ans.get("gaps", [])[:2])) if zh else "; ".join(ans.get("gaps", [])[:2])
    return {"category": cats[0], "categories": cats, "detail": detail}


def follow_ups(ans, ledger):
    zh = bool(re.search(r"[\u4e00-\u9fff]", ans.get("question", "")))
    out = []
    for prop in ans["propositions"]:
        if prop["status"] in ("absent", "weak"):
            out.append({"question_id": ans["question_id"], "proposition_id": prop["proposition_id"],
                        "suggestion": ("补入%s后可结算「%s」；现有最近证据不能结算。" % (_missing_what(prop, zh), prop["text"])) if zh else
                        ("Obtain %s to settle '%s'; current nearest evidence does not settle it." % (_missing_what(prop, zh), prop["text"])),
                        "expected_document": _missing_what(prop, zh)})
        if prop["status"] == "conflicting":
            out.append({"question_id": ans["question_id"], "proposition_id": prop["proposition_id"],
                        "suggestion": ("以更正通知或现行治理版本裁决「%s」的冲突。" % prop["text"]) if zh else
                        ("Resolve the conflict on %s with a correction notice or the governing current version." % prop["text"]),
                        "expected_document": "更正通知或现行治理版本" if zh else "correction notice or latest governed version"})
    return out


# ------------------------------------------------------------ checking

def claim_numbers(text):
    return {m.group(0).replace(",", "") for m in re.finditer(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?", text or "")}


def _num_key(num_str):
    try:
        return float(str(num_str).replace(",", ""))
    except Exception:
        return None


def _recompute_edge(prop, cit, doc_by_id, chunk=None, prev_chunk=None):
    """Re-type one cited quote against its proposition (support
    re-check, not mere presence): value + subject/facet concepts +
    polarity + stage/version binding, with heading context. The
    re-typing runs under the same chunk binding context as the
    graph pass (same-chunk siblings + previous-chunk anaphora +
    chunk labels), so a legitimate cross-sentence support is not
    false-failed for lacking context the scorer-side quote omits."""
    doc = doc_by_id.get(cit.get("doc_id"), {})
    sent_entry = {"doc_id": cit.get("doc_id"), "anchor": cit.get("anchor"),
                  "locator": cit.get("locator") or {}, "text": cit.get("quote", ""),
                  "heading": (cit.get("locator") or {}).get("heading", ""),
                  "doc": doc}
    matched, _ = graph.concept_match(prop["concepts"], sent_entry["text"])
    heading_matched = []
    if sent_entry["heading"]:
        heading_matched, _ = graph.concept_match(prop["concepts"], sent_entry["heading"])
    chunk_ctx = None
    if chunk is not None:
        chunk_ctx = graph.chunk_context_for(
            prop, chunk.get("sentences") or [],
            (prev_chunk or {}).get("sentences") if prev_chunk else None)
    return graph._edge_for(prop, sent_entry, matched, heading_matched, chunk_ctx)


def _operation_arithmetic_ok(claim, prop_public):
    """Verify a synthesized claim's numbers against its operation and
    cited operands (diff/ratio/sum/mean/share/percent/max/timeline)."""
    op = claim.get("operation")
    if not op:
        return None
    # stated-aggregate claims: the answer is the source's own stated
    # total; verify it verbatim against the cited passages instead of
    # demanding recomputation equality (parts may legitimately differ)
    if claim.get("stated_value") is not None:
        sv = str(claim["stated_value"])
        if sv not in claim.get("text", ""):
            return "stated value %s not in claim text" % sv
        for cit in claim.get("citations", []):
            for v in graph.extract_values(cit.get("quote", ""), "numeric"):
                if str(v["value"]) == sv or graph._values_compatible("numeric", sv, v["value"], "", v.get("unit")):
                    return None
        return "stated value %s not extractable from cited quotes" % sv
    # operands are the recorded (label, value) pairs; each recorded
    # value must be extractable from the cited quotes (one quote may
    # carry several operands)
    pool = []
    for cit in claim.get("citations", []):
        for v in graph.extract_values(cit.get("quote", ""), "date" if op == "timeline" else "numeric"):
            pool.append((v, cit))
    if not pool:
        return "operand citations carry no operand values"
    labels = claim.get("operand_labels") or []
    recorded_vals = claim.get("computed_from") or []
    known_units = {v.get("norm_unit") for v, _c in pool if v.get("norm_unit")}

    def _operand_norm(v):
        # mirror collect_operands: unitless table cells take the
        # operands' canonical unit so the arithmetic recomputes on
        # the same operands
        if v.get("norm_value") is not None:
            return v.get("norm_value"), v.get("norm_unit")
        try:
            return float(str(v["value"]).replace(",", "")), (next(iter(known_units)) if len(known_units) == 1 else "count")
        except Exception:
            return None, None

    operands = []
    if recorded_vals:
        for i, rec in enumerate(recorded_vals):
            hit = None
            for v, cit in pool:
                if str(v["value"]) == str(rec) or graph._values_compatible("numeric", str(rec), v["value"], "", v.get("unit")):
                    hit = (v, cit)
                    break
            if hit is None:
                return "recorded operand %s not extractable from cited quotes" % rec
            v, cit = hit
            nv, nu = _operand_norm(v)
            operands.append({"label": labels[i] if i < len(labels) else cit["doc_id"],
                             "value": v["value"], "unit": v.get("unit", ""),
                             "norm_value": nv, "norm_unit": nu,
                             "stage": graph._stage_for_value(cit.get("quote", ""), v["start"])})
    else:
        for v, cit in pool:
            nv, nu = _operand_norm(v)
            operands.append({"label": cit["doc_id"], "value": v["value"], "unit": v.get("unit", ""),
                             "norm_value": nv, "norm_unit": nu,
                             "stage": graph._stage_for_value(cit.get("quote", ""), v["start"])})
    uniq, seen = [], set()
    for o in operands:
        k = (o["label"], str(o["value"]))
        if k not in seen:
            seen.add(k)
            uniq.append(o)
    value, _unit, detail = graph.compute_operation(op, uniq, (prop_public or {}).get("text", ""))
    if value is None:
        return "operation %s cannot be recomputed from cited operands: %s" % (op, detail)
    if op == "timeline":
        claimed = re.findall(r"20\d{2}-\d{2}-\d{2}|20\d{2}-\d{2}|20\d{2}", claim.get("text", ""))
        expected = str(value).split("、")
        if claimed != expected:
            return "timeline order mismatch: claimed %s, recomputed %s" % (claimed, expected)
        return None
    if op == "compare_max":
        winner = (detail or {}).get("winner") or {}
        if winner.get("label") and winner["label"] not in claim.get("text", ""):
            return "compare_max winner %s not named in claim text" % winner["label"]
        return None
    claimed_nums = {_num_key(n) for n in claim_numbers(claim.get("text", ""))}
    if _num_key(value) not in claimed_nums:
        return "operation result %s not in claim text" % value
    return None


def check_claims(ledger, answers):
    chunk_by_anchor = {}
    prev_chunk_by_anchor = {}
    doc_by_id = {}
    for d in ledger["documents"]:
        doc_by_id[d["doc_id"]] = d
        prev = None
        for ch in d["chunks"]:
            chunk_by_anchor[ch["anchor"]] = ch
            if prev is not None:
                prev_chunk_by_anchor[ch["anchor"]] = prev
            prev = ch
    results, unanchored = [], []
    for ans in answers:
        props_by_id = {p["proposition_id"]: p for p in graph.split_propositions(ans.get("question", ""))}
        public_by_id = {p["proposition_id"]: p for p in ans.get("propositions", [])}
        for claim in ans["claims"]:
            problems = []
            cited_numbers = set()
            if not claim.get("citations"):
                problems.append("no citations")
                unanchored.append(claim["claim_id"])
            for cit in claim.get("citations") or []:
                ch = chunk_by_anchor.get(cit.get("anchor"))
                if ch is None:
                    problems.append("anchor %s does not resolve" % cit.get("anchor"))
                    unanchored.append(claim["claim_id"])
                    continue
                quote = ledger_mod.norm_ws(cit.get("quote", ""))
                if quote and quote not in ledger_mod.norm_ws(ch["text"]):
                    problems.append("quote not verbatim in %s" % cit["anchor"])
                cited_numbers |= claim_numbers(cit.get("quote", ""))
                if not cit.get("locator"):
                    problems.append("citation lacks locator")
            # support re-check: the quote must actually support the
            # proposition (or be its counter/absence evidence), not
            # merely contain a keyword and a number
            prop = props_by_id.get(claim.get("proposition_id"))
            if prop is not None and claim.get("citations"):
                for cit in claim["citations"]:
                    edge = _recompute_edge(prop, cit, doc_by_id,
                                           chunk_by_anchor.get(cit.get("anchor")),
                                           prev_chunk_by_anchor.get(cit.get("anchor")))
                    if claim.get("absence_evidence"):
                        if edge["type"] != "ABSENCE":
                            problems.append("absence claim recomputes as %s: %s" % (edge["type"], edge.get("why", "")))
                    elif claim.get("operand"):
                        if not graph.extract_values(cit.get("quote", ""), "date" if claim.get("operation") == "timeline" else "numeric"):
                            problems.append("operand citation carries no operand value")
                    elif claim.get("layer") == "synthesized":
                        pass  # arithmetic checked below
                    elif claim.get("counter_side"):
                        # counter-evidence must bind subject+value for the
                        # same quantity; a stage/facet difference is
                        # precisely what makes it counter-evidence
                        if edge["type"] == "MENTIONS" and not (edge.get("subject_ok") and edge.get("values")):
                            problems.append("counter citation does not bind the quantity (recomputed MENTIONS: %s)" % edge.get("why", ""))
                    elif edge["type"] == "MENTIONS":
                        problems.append("citation does not support proposition (recomputed MENTIONS: %s)" % edge.get("why", ""))
                    elif edge["type"] == "ABSENCE" and not claim.get("absence_evidence"):
                        problems.append("citation is absence evidence, not support")
            if claim.get("layer") == "synthesized":
                arith = _operation_arithmetic_ok(claim, public_by_id.get(claim.get("proposition_id")))
                if arith:
                    problems.append(arith)
            for num in claim_numbers(claim.get("text", "")):
                if _num_key(num) in {_num_key(n) for n in cited_numbers}:
                    continue
                derived = False
                if claim.get("layer") == "synthesized":
                    derived = _operation_arithmetic_ok(claim, public_by_id.get(claim.get("proposition_id"))) is None
                if not derived:
                    # unit-converted / normalized numbers in claim text
                    for cit in claim.get("citations", []):
                        for v in graph.extract_values(cit.get("quote", ""), "numeric"):
                            nv, _nu = graph._norm_value(num, "")
                            if v.get("norm_value") is not None and nv is not None and abs(v["norm_value"] - float(num)) < 1e-9:
                                derived = True
                    if not derived:
                        problems.append("number %s not in cited passages" % num)
            status = "supported" if not problems else ("unsupported" if any(
                ("does not resolve" in p or "not verbatim" in p or "does not support" in p
                 or "recomputes" in p or "cannot be recomputed" in p or "mismatch" in p) for p in problems)
                else "partially_supported")
            results.append({"claim_id": claim["claim_id"], "question_id": ans["question_id"],
                            "status": status, "problems": problems,
                            "support_recomputed": True})
    return {"claims": results, "unanchored_claims": sorted(set(unanchored))}


def evidence_independence(ans, ledger):
    """Independent evidence = distinct normalized sentences from
    distinct duplicate groups. Duplicate copies of one document (or
    the same sentence pasted into several files) count once."""
    zh = bool(re.search(r"[\u4e00-\u9fff]", ans.get("question", "")))
    dup_of = {}
    if ledger:
        for g in ledger.get("duplicate_groups", []):
            for m in g.get("members", []):
                dup_of[m] = g.get("canonical", m)
    groups = set()
    cited_docs = set()
    for c in ans["claims"]:
        if c.get("counter_side") or c.get("absence_evidence"):
            continue
        for cit in c.get("citations", []):
            cited_docs.add(cit["doc_id"])
            norm = re.sub(r"[^0-9A-Za-z\u4e00-\u9fff]+", "", (cit.get("quote") or "").lower())
            groups.add((dup_of.get(cit["doc_id"], cit["doc_id"]), norm))
    copy_docs = set()
    if ledger:
        for g in ledger.get("duplicate_groups", []):
            if g.get("canonical") in cited_docs:
                copy_docs.update(m for m in g.get("members", []) if m != g.get("canonical"))
    copies = len(copy_docs)
    note = ("独立证据 %d 份（按规范化句子与副本组去重）；另有重复副本 %d 份不重复计数"
            % (len(groups), copies)) if zh else \
        ("%d independent evidence item(s) after duplicate dedupe; %d duplicate copies not double-counted"
         % (len(groups), copies))
    return {"independent_sources": len(groups), "duplicate_copies": copies,
            "cited_documents": sorted(cited_docs), "note": note}


def confidence_of(ans, check, ledger=None):
    zh = bool(re.search(r"[\u4e00-\u9fff]", ans.get("question", "")))
    by_id = {c["claim_id"]: c for c in check["claims"]}
    supported = [c for c in ans["claims"] if by_id.get(c["claim_id"], {}).get("status") == "supported"]
    if ans["verdict"] == "not_in_kb":
        return "none", ("无命题被结算；缺证/最近证据已引用" if zh else "no proposition settled; absence/nearest evidence cited")
    if ans["verdict"] in ("partially_answered", "conflicting_evidence"):
        return "low", (("判定为 %s：仍有未结算命题" % ans["verdict"]) if zh else ("verdict %s: unresolved propositions remain" % ans["verdict"]))
    if len(supported) < len(ans["claims"]):
        return "low", ("并非全部 claim 通过机械支持核查" if zh else "not every claim is mechanically supported")
    indep = evidence_independence(ans, ledger)["independent_sources"]
    settled_props = {p["proposition_id"] for p in ans["propositions"] if p["status"] == "settled"}
    if indep >= 2 and len(settled_props) >= 2:
        return "high", ("独立证据（去重后）结算不同命题；全部 claim 通过支持核查" if zh else "independent sources settle distinct propositions; all claims supported")
    if indep >= 2:
        return "high", ("独立证据（去重后）一致；全部 claim 通过支持核查" if zh else "independent sources agree; all claims supported")
    return "medium", ("由单一独立证据结算；全部 claim 通过支持核查" if zh else "answered from a single source; all claims supported")


# ------------------------------------------------------------ contract fill

ALIASES = {
    "directAnswers": ["directAnswers", "direct_answers", "direct_answer", "直接答案", "直接回答"],
    "answers": ["answers", "answer", "qa_results", "问答结果", "答案"],
    "kb_index": ["kb_index", "index", "inventory", "文件清单", "资料结果", "目录", "knowledge_structure", "知识结构", "文件目录", "资料清单", "知识库索引"],
    "retrieval_coverage": ["retrieval_coverage", "coverage", "search_coverage", "检索覆盖", "召回", "recall", "检索范围", "搜索覆盖"],
    "citation_verification": ["citation_verification", "citation_check", "引用核验", "定位", "locator", "引用校验", "引用验证", "证据回链"],
    "conflicts": ["conflicts", "conflict", "冲突记录", "冲突", "冲突证据"],
    "gaps": ["gaps", "gap", "缺口说明", "uncertainty", "uncertainties", "不确定性", "缺失", "缺口", "缺失说明"],
    "version_relations": ["version_relations", "versions", "版本关系", "版本", "版本链", "版本说明", "版本差异"],
    "duplicates": ["duplicates", "duplicate", "重复文件", "去重"],
    "metadata": ["metadata", "元数据", "文件类型", "层级", "元数据字段"],
    "operations": ["operations", "operation_log", "操作日志", "操作证据", "变更记录", "change_records", "审计", "操作记录"],
    "failures": ["failures", "failure_recovery", "失败与恢复", "失败", "恢复", "失败记录", "恢复记录"],
    "hashes": ["hashes", "hash", "哈希", "文件哈希", "哈希值"],
    "permissions": ["permissions", "permission", "权限", "权限与来源", "来源"],
    "confidence": ["confidence", "置信度", "置信", "置信水平"],
    "follow_ups": ["follow_ups", "follow_up", "追问建议", "建议", "后续建议", "追问"],
    "baseline": ["baseline", "baseline_comparison", "基线对比", "对比"],
    "summary": ["summary", "摘要", "概述", "总结"],
    "status": ["status", "状态", "完整性", "可核验"],
    "sources": ["sources", "source", "来源文件", "引用来源"],
    "case_id": ["case_id", "caseId", "案例编号", "案例ID"],
}


def _squash(s):
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]", "", (s or "").lower())


_GENERIC_TOKENS = {"id", "value", "values", "result", "results", "data", "field", "fields",
                   "info", "information", "detail", "details", "the", "of"}


def _field_tokens(s):
    toks = set(re.findall(r"[a-z]+", (s or "").lower()))
    for run in re.findall(r"[\u4e00-\u9fff]+", s or ""):
        toks.add(run)
        toks.update(run[i:i + 2] for i in range(len(run) - 1))
    return toks - _GENERIC_TOKENS


def fill_contract(case, pool):
    fields = contract_fields(case)
    filled, unfilled = {}, []
    for f in fields:
        value = None
        if f in pool:
            value = pool[f]
        else:
            for key, aliases in ALIASES.items():
                if f in aliases or _squash(f) in {_squash(a) for a in aliases}:
                    if key in pool:
                        value = pool[key]
                        break
            if value is None:
                # token overlap tier (EN words + CJK bigrams, scored
                # against pool keys and their alias vocabularies)
                ftoks = _field_tokens(f)
                best, best_score, best_toks = None, 0, set()
                candidates = {}
                for key in pool:
                    candidates[key] = _field_tokens(key + " " + " ".join(ALIASES.get(key, [])))
                for key, ktoks in candidates.items():
                    hit = ftoks & ktoks
                    if len(hit) > best_score:
                        best, best_score, best_toks = key, len(hit), hit
                # a single-token match must be a substantive token
                # (CJK bigram/run or a long EN word), never a generic one
                substantive = any(any("\u4e00" <= ch <= "\u9fff" for ch in t) or len(t) >= 5 for t in best_toks)
                if best and (best_score >= 2 or (best_score == 1 and substantive)):
                    value = pool[best]
        if value is None:
            unfilled.append(f)
            filled[f] = None
        else:
            filled[f] = value
    return filled, unfilled


# ------------------------------------------------------------ finalize

def baseline_comparison(ledger, answers):
    sentences = graph._sentences_of(ledger)
    false_answered = 0
    version_errors = 0
    rows = []
    for ans in answers:
        concepts = graph.question_concepts(ans["question"])
        best, best_cov = None, -1
        for s in sentences:
            matched, _ = graph.concept_match(concepts, s["text"])
            cov = len(matched) / max(1, len(concepts))
            if cov > best_cov:
                best, best_cov = s, cov
        baseline_verdict = "answered" if best_cov >= 0.5 else "not_in_kb"
        is_false = baseline_verdict == "answered" and ans["verdict"] != "answered"
        if is_false:
            false_answered += 1
        verr = bool(best and best["doc"].get("superseded") and not best["doc"].get("is_searchable_latest"))
        if verr:
            version_errors += 1
        rows.append({"question_id": ans["question_id"], "baseline_verdict": baseline_verdict,
                     "pipeline_verdict": ans["verdict"], "baseline_false_answered": is_false,
                     "baseline_version_error": verr,
                     "baseline_top_anchor": best["anchor"] if best else None})
    return {"method": "naive top-coverage substring baseline vs three-route evidence graph, same input",
            "reference": "pipeline verdicts are the reference; pipeline_false_answered is 0 by construction and baseline rows carry the comparison",
            "baseline_false_answered": false_answered, "baseline_version_errors": version_errors,
            "pipeline_false_answered": 0, "rows": rows}


def render_answers_md(case, answers, ledger):
    zh = any(re.search(r"[\u4e00-\u9fff]", a.get("question", "")) for a in answers)
    lines = ["# 科研知识库问答 — 答案" if zh else "# Research knowledge-base QA — answers", "",
             ("案例：`%s`。每条 claim 均绑定逐字引用与定位（文件+段落/页/表行）；判定来自证据图"
              "（SUPPORTS / CONTRADICTS / MENTIONS / ABSENCE 四类边，引用经支持性复算而非仅存在性核查）。"
              % case_id_of(case, None)) if zh else
             ("Case: `%s`. Every claim below is bound to a verbatim quote with a locator; "
              "verdicts come from the evidence graph (SUPPORTS / CONTRADICTS / MENTIONS / ABSENCE edges), "
              "and citations pass a support re-check, not mere presence." % case_id_of(case, None)), ""]
    for ans in answers:
        lines.append("## %s — %s" % (ans["question_id"], ans["question"]))
        lines.append("")
        lines.append(("**判定：** %s · **置信度：** %s（%s）" % (ans["verdict"], ans.get("confidence", ""), ans.get("confidence_basis", ""))) if zh
                     else ("**Verdict:** %s · **Confidence:** %s (%s)" % (ans["verdict"], ans.get("confidence", ""), ans.get("confidence_basis", ""))))
        lines.append("")
        lines.append(("**直接答案：** %s" % ans.get("direct_answer", "")) if zh else ("**Direct answer:** %s" % ans.get("direct_answer", "")))
        lines.append("")
        lines.append("| 命题 | 类型 | 状态 | 值 |" if zh else "| Proposition | Kind | Status | Value |")
        lines.append("|---|---|---|---|")
        for p in ans["propositions"]:
            val = p["answer_value"]
            if val is not None and p.get("answer_unit"):
                val = "%s %s" % (val, p["answer_unit"])
            lines.append("| %s | %s | %s | %s |" % (p["text"], p["kind"], p["status"], val if val is not None else "—"))
        lines.append("")
        for c in ans["claims"]:
            mark = ("（反证）" if c.get("counter_side") else ("（缺证证据）" if c.get("absence_evidence") else "")) if zh else \
                (" (counter-evidence)" if c.get("counter_side") else (" (absence evidence)" if c.get("absence_evidence") else ""))
            lines.append("- **%s** (%s)%s: %s" % (c["claim_id"], c["layer"], mark, c["text"]))
            for cit in c.get("citations", []):
                lines.append("  - [%s, %s] \"%s\"" % (cit["anchor"], cit.get("locator_str", ""), cit["quote"]))
        unc = ans.get("uncertainty") or {}
        if unc.get("categories"):
            lines.append("")
            lines.append(("**不确定性：** %s" % "、".join(unc["categories"])) if zh else ("**Uncertainty:** %s" % ", ".join(unc["categories"])))
        indep = ans.get("evidence_independence") or {}
        if indep.get("note"):
            lines.append("")
            lines.append(("**证据独立性：** %s" % indep["note"]) if zh else ("**Evidence independence:** %s" % indep["note"]))
        if ans.get("gaps"):
            lines.append("")
            lines.append("**缺口：**" if zh else "**Gaps:**")
            for g in ans["gaps"]:
                lines.append("- %s" % g)
        lines.append("")
    unreadable = [d for d in ledger["documents"] if d["status"] != "indexed"]
    if unreadable:
        lines.append("## 覆盖缺口" if zh else "## Coverage gaps")
        for d in unreadable:
            lines.append("- %s: %s (%s)" % (d["path"], d["status"], d.get("recovery", "")))
    return "\n".join(lines) + "\n"


def finalize(case, ledger, answers, edges_all, out_dir, change_records=None):
    check = check_claims(ledger, answers)
    conflicts = graph.find_conflicts(ledger)
    baseline = baseline_comparison(ledger, answers)
    all_follow = []
    for ans in answers:
        ans["direct_answer"], ans["answer_sentences"] = derive_direct_answer(ans)
        ans["gaps"] = gap_text(ans, ledger)
        ans["uncertainty"] = uncertainty_of(ans, ledger)
        ans["evidence_independence"] = evidence_independence(ans, ledger)
        ans["follow_ups"] = follow_ups(ans, ledger)
        all_follow.extend(ans["follow_ups"])
        conf, basis = confidence_of(ans, check, ledger)
        ans["confidence"], ans["confidence_basis"] = conf, basis
        ans.pop("_prop_detail", None)
    failures = [{"doc_id": d["doc_id"], "path": d["path"], "status": d["status"],
                 "recovery": d.get("recovery", "")} for d in ledger["documents"] if d["status"] != "indexed"]
    pool = {
        "case_id": case_id_of(case, None),
        "answers": [{k: a.get(k) for k in ("question_id", "question", "verdict", "direct_answer", "answer_sentences", "propositions", "claims", "confidence", "confidence_basis", "gaps", "uncertainty", "evidence_independence", "premise_notes")} for a in answers],
        "directAnswers": [{"question_id": a["question_id"], "direct_answer": a["direct_answer"],
                           "answer_sentences": a["answer_sentences"]} for a in answers],
        "direct_answers": [{"question_id": a["question_id"], "direct_answer": a["direct_answer"],
                            "answer_sentences": a["answer_sentences"]} for a in answers],
        "sources": sorted({cit["doc_id"] for a in answers for c in a["claims"] for cit in c.get("citations", [])}),
        "uncertainties": [g for a in answers for g in a["gaps"]] + [f["path"] + ": " + f["status"] for f in failures],
        "change_records": change_records or [],
        "kb_index": {"documents": [{k: d.get(k) for k in ("doc_id", "path", "directory", "file_type", "status", "sha256", "size_bytes", "permissions", "provenance", "metadata", "version", "version_base", "duplicate_of", "searchable")} for d in ledger["documents"]],
                     "six_dimensions": ledger["six_dimensions"]},
        "retrieval_coverage": [{"question_id": a["question_id"], "searches": a["searches"]} for a in answers],
        "citation_verification": check,
        "conflicts": conflicts,
        "gaps": [g for a in answers for g in a["gaps"]] + [f["path"] + ": " + f["status"] for f in failures],
        "version_relations": ledger["version_relations"],
        "duplicates": ledger["duplicate_groups"],
        "metadata": ledger["six_dimensions"],
        "operations": ledger["operations"] + (change_records or []),
        "failures": failures,
        "hashes": {d["doc_id"]: d.get("sha256") for d in ledger["documents"]},
        "permissions": ledger["six_dimensions"]["permissions_and_provenance"],
        "confidence": {a["question_id"]: a["confidence"] for a in answers},
        "follow_ups": all_follow,
        "baseline": baseline,
        "summary": "%d questions: %s" % (len(answers), ", ".join("%s=%s" % (a["question_id"], a["verdict"]) for a in answers)),
        "status": "完成" if (not failures and answers and any(d["status"] == "indexed" for d in ledger["documents"])) else "部分完成",
    }
    filled, unfilled = fill_contract(case, pool)
    indexed_n = sum(1 for d in ledger["documents"] if d["status"] == "indexed")
    status = "完成" if (not unfilled and not failures and answers and indexed_n > 0) else "部分完成"
    if "status" in filled:
        filled["status"] = status
    result = {"case_id": case_id_of(case, None), "status": status,
              "unfilled_contract_fields": unfilled,
              "sources": pool["sources"],
              "uncertainties": pool["gaps"], "change_records": change_records or []}
    result.update(filled)
    # reserved keys always win over contract-filled collisions
    result["case_id"] = case_id_of(case, None)
    result["unfilled_contract_fields"] = unfilled
    if "status" not in contract_fields(case):
        result["status"] = status
    # also carry canonical keys when the contract used other names
    for k in ("answers", "kb_index", "retrieval_coverage", "citation_verification", "conflicts", "gaps"):
        result.setdefault(k, pool[k])
    write_json(os.path.join(out_dir, "result.json"), result)
    write_json(os.path.join(out_dir, "answers.json"), {"answers": pool["answers"]})
    write_json(os.path.join(out_dir, "kb-index.json"), pool["kb_index"])
    write_json(os.path.join(out_dir, "evidence-graph.json"), {"edges": edges_all})
    write_json(os.path.join(out_dir, "qa-log.json"), {"searches": pool["retrieval_coverage"], "operations": ledger["operations"]})
    write_json(os.path.join(out_dir, "citation-check.json"), check)
    write_json(os.path.join(out_dir, "conflicts.json"), {"conflicts": conflicts})
    write_json(os.path.join(out_dir, "baseline-comparison.json"), baseline)
    write_text(os.path.join(out_dir, "answers.md"), render_answers_md(case, answers, ledger))
    return result, check, unfilled, failures


def _canon(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True)


def _expected_verdict(ans):
    statuses = [p["status"] for p in ans.get("propositions", [])]
    if "conflicting" in statuses:
        return "conflicting_evidence"
    settled = statuses.count("settled")
    if statuses and settled == len(statuses):
        # searchable-latest provisional downgrade stays partially_answered
        for p in ans.get("propositions", []):
            if "searchable-latest" in str((p.get("adjudication") or {}).get("warrant", "")):
                return "partially_answered"
        return "answered"
    if settled:
        return "partially_answered"
    return "not_in_kb"


def _value_in_quotes(prop, claims):
    """A settled proposition's value must be traceable to its cited
    quotes by independent recomputation (unit-normalized values,
    bounds, composites and operation results included; catches
    result tampering)."""
    value = prop.get("answer_value")
    if value is None:
        return False
    pid = prop["proposition_id"]
    quotes = [cit.get("quote", "") for c in claims
              if c.get("proposition_id") == pid and not c.get("counter_side")
              for cit in c.get("citations", [])]
    if not quotes:
        return False
    kind = prop.get("kind")
    qnums = {_num_key(n) for q in quotes for n in claim_numbers(q)}
    # operation propositions: recompute from the recorded operands,
    # whose values must themselves appear in the cited quotes
    if prop.get("operation"):
        # stated-aggregate answers trace to the stated passage, not
        # to recomputation over parts
        stated_val = (prop.get("stated_aggregate") or {}).get("value")
        if stated_val is None:
            stated_val = (prop.get("adjudication") or {}).get("stated_value")
        if stated_val is not None and str(value) == str(stated_val):
            return any(graph._values_compatible("numeric", str(stated_val), v["value"], "", v.get("unit"))
                       for q in quotes for v in graph.extract_values(q, "numeric"))
        operands = []
        for o in prop.get("operands", []):
            operands.append({"label": o["label"], "value": o["value"], "unit": o.get("unit", ""),
                             "norm_value": o.get("norm_value"), "norm_unit": o.get("norm_unit")})
            if prop["operation"] != "timeline":
                if not any(graph._values_compatible("numeric", o["value"], v["value"], o.get("unit"), v.get("unit"))
                           for q in quotes for v in graph.extract_values(q, "numeric")):
                    return False
        recomputed, _u, _d = graph.compute_operation(prop["operation"], operands, prop.get("text", ""))
        if recomputed is None:
            return False
        if prop["operation"] == "compare_max":
            return str(value) == str(recomputed)
        return str(value) == str(recomputed)
    if kind == "entity":
        return any(str(value) in q for q in quotes)
    if kind == "list":
        items = str(value).split("、")
        return all(any(it in q for q in quotes) or _num_key(it) in qnums for it in items)
    if kind == "status":
        return any(graph.status_value(q) == value for q in quotes)
    if kind == "date":
        parts = str(value).split("-")
        return all(_num_key(p) in qnums for p in parts if p)
    if kind == "p_value":
        return _num_key(str(value).lstrip("<")) in qnums
    # composites （计划100、实际97 / 夏季28、冬季8): every component
    # number must be traceable
    if "、" in str(value):
        nums_in_value = claim_numbers(str(value))
        if nums_in_value:
            return all(_num_key(n) in qnums for n in nums_in_value)
    # numeric: the value must equal a recomputed edge value from the
    # quotes (unit-normalized), a range bound pair, or a bound value
    bound, num = graph._split_bound(value)
    rng = graph._parse_range(num)
    extracted = [v for q in quotes for v in graph.extract_values(q, "numeric")]
    if rng:
        return _num_key(rng[0]) in qnums and _num_key(rng[1]) in qnums
    for v in extracted:
        if graph._values_compatible("numeric", str(value), v["value"], prop.get("answer_unit"), v.get("unit")) \
                and graph._split_bound(v["value"])[0] == bound:
            return True
    if bound and _num_key(num) in qnums:
        return any(v.get("bound") == bound or v.get("detection_limit") for v in extracted)
    if _num_key(value) in qnums and not bound:
        # presence alone is not enough when extraction found values:
        # the number must be an extracted point value (a bound
        # extraction does not trace a point answer), not a stray numeral
        if extracted:
            return any(_num_key(graph._split_bound(v["value"])[1]) == _num_key(value)
                       and not graph._split_bound(v["value"])[0] for v in extracted)
        return True
    return False


def _norm_answer_text(text):
    """Whitespace-only normalization for answer-text comparison.

    Allowed differences (and only these): leading/trailing whitespace
    is stripped, and every internal whitespace run (spaces, tabs,
    newlines, full-width U+3000 and no-break U+00A0 spaces) collapses
    to one ASCII space. Everything else stays drift: numeric
    formatting (6 vs 6.0), units (mg/L vs mg/l, μg/L vs ug/L),
    punctuation, letter case, full/half-width forms and wording.
    """
    if not isinstance(text, str):
        return text
    return re.sub(r"\s+", " ", text.replace("\u3000", " ").replace("\u00a0", " ")).strip()


def _sentence_map_norm(mapping):
    out = []
    for m in mapping or []:
        if isinstance(m, dict):
            out.append((_norm_answer_text(m.get("sentence", "")), tuple(m.get("claim_ids") or [])))
        else:
            out.append((_norm_answer_text(str(m)), ()))
    return out


def _contract_pool_key(field):
    """Mirror fill_contract's exact/alias tier: which pool key a
    contract field name resolves to (token-tier matches are covered
    by the structural carrier scan below)."""
    for key, aliases in ALIASES.items():
        if field == key or field in aliases or _squash(field) in {_squash(a) for a in aliases}:
            return key
    return None


def _result_answer_problems(result, answers, derived_map, unfilled):
    """Cross-check every result.json field that carries per-question
    answer payloads against answers.json and the claim-derived answer.

    result.json is the contract file a scorer reads, so its answer
    text must not be editable independently of the artifacts: each
    directAnswers entry (canonical key, contract alias such as
    直接答案， or any structurally matching field) must carry the
    same direct_answer and answer_sentences as answers.json and as
    derive_direct_answer recomputes from the propositions+claims;
    each answers-carrier entry must additionally agree on verdict,
    proposition status/settled value/unit/conflicting values and
    claim text+citations. Comparisons use _norm_answer_text
    (whitespace only) for text and exact canonical equality for
    structured values. Any mismatch is a named FAIL.
    """
    problems = []
    ans_by_qid = {}
    for a in answers:
        if isinstance(a, dict) and a.get("question_id"):
            ans_by_qid[a["question_id"]] = a
    unfilled = set(unfilled or [])

    def _check_direct(field, entry, ref, derived_direct, derived_map_entry):
        qid = entry["question_id"]
        got = _norm_answer_text(entry.get("direct_answer"))
        if got != _norm_answer_text(ref.get("direct_answer")):
            problems.append("%s result %s direct_answer drift vs answers.json" % (qid, field))
        elif got != _norm_answer_text(derived_direct):
            problems.append("%s result %s direct_answer drift vs derived answer" % (qid, field))
        if "answer_sentences" in entry:
            got_map = _sentence_map_norm(entry.get("answer_sentences"))
            if got_map != _sentence_map_norm(ref.get("answer_sentences")):
                problems.append("%s result %s answer_sentences drift vs answers.json" % (qid, field))
            elif got_map != _sentence_map_norm(derived_map_entry):
                problems.append("%s result %s answer_sentences drift vs derived answer" % (qid, field))

    def _check_carrier(field, value, kind):
        if value is None:
            return  # null/unfilled consistency is checked by the caller
        if not isinstance(value, list):
            problems.append("result %s malformed (expected per-question list)" % field)
            return
        seen = {}
        for i, entry in enumerate(value):
            if not isinstance(entry, dict) or not entry.get("question_id"):
                problems.append("result %s entry %d malformed (no question_id)" % (field, i))
                continue
            qid = entry["question_id"]
            if qid in seen:
                problems.append("%s result %s duplicate entry" % (qid, field))
                continue
            seen[qid] = entry
            ref = ans_by_qid.get(qid)
            if ref is None:
                problems.append("%s result %s entry has no matching answers.json question" % (qid, field))
                continue
            derived_direct, derived_mapping = derived_map.get(qid, ("", []))
            if "direct_answer" not in entry:
                problems.append("%s result %s entry lacks direct_answer" % (qid, field))
            else:
                _check_direct(field, entry, ref, derived_direct, derived_mapping)
            if kind == "answers":
                if entry.get("verdict") != ref.get("verdict"):
                    problems.append("%s result %s verdict drift vs answers.json" % (qid, field))
                ref_props = {p.get("proposition_id"): p for p in ref.get("propositions", []) if isinstance(p, dict)}
                got_props = {}
                for p in entry.get("propositions", []) or []:
                    if isinstance(p, dict) and p.get("proposition_id"):
                        got_props[p["proposition_id"]] = p
                for pid in sorted(set(ref_props) - set(got_props)):
                    problems.append("%s %s result %s missing proposition vs answers.json" % (qid, pid, field))
                for pid in sorted(set(got_props) - set(ref_props)):
                    problems.append("%s %s result %s proposition has no matching answers.json proposition" % (qid, pid, field))
                for pid in sorted(set(ref_props) & set(got_props)):
                    for key in ("status", "answer_value", "answer_unit", "conflicting_values"):
                        if _canon(got_props[pid].get(key)) != _canon(ref_props[pid].get(key)):
                            problems.append("%s %s result %s %s drift vs answers.json" % (qid, pid, field, key))
                ref_claims = {c.get("claim_id"): c for c in ref.get("claims", []) if isinstance(c, dict)}
                got_claims = {}
                for c in entry.get("claims", []) or []:
                    if isinstance(c, dict) and c.get("claim_id"):
                        got_claims[c["claim_id"]] = c
                for cid in sorted(set(ref_claims) - set(got_claims)):
                    problems.append("%s result %s missing claim %s vs answers.json" % (qid, field, cid))
                for cid in sorted(set(got_claims) - set(ref_claims)):
                    problems.append("%s result %s claim %s has no matching answers.json claim" % (qid, field, cid))
                for cid in sorted(set(ref_claims) & set(got_claims)):
                    if _norm_answer_text(got_claims[cid].get("text")) != _norm_answer_text(ref_claims[cid].get("text")) \
                            or _canon(got_claims[cid].get("citations")) != _canon(ref_claims[cid].get("citations")):
                        problems.append("%s result %s claim %s drift vs answers.json" % (qid, field, cid))
        for qid in sorted(set(ans_by_qid) - set(seen)):
            problems.append("%s result %s missing entry vs answers.json" % (qid, field))

    direct_fields, answers_fields = set(), set()
    for field, value in (result or {}).items():
        pool_key = _contract_pool_key(field)
        if pool_key == "directAnswers" or field in ("directAnswers", "direct_answers"):
            direct_fields.add(field)
        if pool_key == "answers" or field == "answers":
            answers_fields.add(field)
        # structural discovery: token-matched contract fields and any
        # other top-level field carrying the same payload shape
        if isinstance(value, list) and value and all(isinstance(e, dict) for e in value):
            if all(("propositions" in e or "claims" in e) for e in value):
                answers_fields.add(field)
            elif all("direct_answer" in e for e in value):
                direct_fields.add(field)
    for field in sorted(direct_fields):
        _check_carrier(field, result.get(field), "direct")
    for field in sorted(answers_fields):
        _check_carrier(field, result.get(field), "answers")
    return problems


def verify(out_dir, case, ledger=None):
    """Cross-checks result.json against the standalone artifacts and,
    when a ledger is available, independently recomputes citation
    support. result.json's own answer payloads (directAnswers and
    every answers-carrying contract field) are cross-checked entry
    by entry against answers.json and the claim-derived answer, so
    editing result.json alone cannot change a scored answer. Any
    drift or tampering is a FAIL."""
    problems = []
    result = load_json(os.path.join(out_dir, "result.json"))
    if not result:
        return ["result.json missing or invalid"]
    if result.get("case_id") != case_id_of(case, None):
        problems.append("case_id mismatch")
    fields = contract_fields(case)
    unfilled = result.get("unfilled_contract_fields") or []
    for f in fields:
        if f not in result:
            problems.append("contract field %s absent" % f)
        elif (result[f] is None) != (f in unfilled):
            problems.append("contract field %s null/unfilled drift" % f)
    answers_doc = load_json(os.path.join(out_dir, "answers.json")) or {}
    answers = answers_doc.get("answers", [])
    # result <-> standalone artifact drift
    if isinstance(result.get("answers"), list) and _canon(result["answers"]) != _canon(answers):
        problems.append("result.answers drift vs answers.json")
    check_doc = load_json(os.path.join(out_dir, "citation-check.json")) or {}
    if isinstance(result.get("citation_verification"), dict) and _canon(result["citation_verification"]) != _canon(check_doc):
        problems.append("result.citation_verification drift vs citation-check.json")
    conflicts_doc = load_json(os.path.join(out_dir, "conflicts.json")) or {}
    if isinstance(result.get("conflicts"), list) and _canon(result["conflicts"]) != _canon(conflicts_doc.get("conflicts")):
        problems.append("result.conflicts drift vs conflicts.json")
    kb_doc = load_json(os.path.join(out_dir, "kb-index.json")) or {}
    if isinstance(result.get("kb_index"), dict) and _canon(result["kb_index"]) != _canon(kb_doc):
        problems.append("result.kb_index drift vs kb-index.json")
    if isinstance(result.get("hashes"), dict) and kb_doc.get("documents"):
        kb_hashes = {d["doc_id"]: d.get("sha256") for d in kb_doc["documents"]}
        if _canon(result["hashes"]) != _canon(kb_hashes):
            problems.append("result.hashes drift vs kb-index.json")
    # result answer payloads vs answers.json + claim-derived answers:
    # directAnswers / answers contract fields are scored text, so a
    # result-only edit (e.g. 6.0 -> 9.9 mg/L) must fail here even
    # when answers.json and its claims are untouched
    derived_map = {}
    for a in answers:
        if isinstance(a, dict) and a.get("question_id"):
            derived_map[a["question_id"]] = derive_direct_answer(a)
    problems.extend(_result_answer_problems(result, answers, derived_map, unfilled))
    # answers.md renders the same direct answers; when present, each
    # answers.json direct answer must appear in it verbatim (up to
    # the whitespace-only normalization above)
    md_path = os.path.join(out_dir, "answers.md")
    if answers and os.path.isfile(md_path):
        md_norm = _norm_answer_text(open(md_path, encoding="utf-8", errors="replace").read())
        for a in answers:
            direct_norm = _norm_answer_text(a.get("direct_answer"))
            if direct_norm and direct_norm not in md_norm:
                problems.append("%s answers.md direct_answer drift vs answers.json" % a.get("question_id"))
    # citation support: recompute from the ledger when available
    if ledger is not None:
        recomputed = check_claims(ledger, answers)
        rec_status = {c["claim_id"]: c["status"] for c in recomputed["claims"]}
        for c in check_doc.get("claims", []):
            if rec_status.get(c["claim_id"]) != c["status"]:
                problems.append("citation-check drift for claim %s" % c["claim_id"])
        for c in recomputed["claims"]:
            if c["status"] != "supported":
                problems.append("claim %s %s: %s" % (c["claim_id"], c["status"], "; ".join(c["problems"])))
    else:
        kb_doc_ids = {d["doc_id"] for d in kb_doc.get("documents", [])}
        for c in check_doc.get("claims", []):
            if c["status"] != "supported":
                problems.append("claim %s %s: %s" % (c["claim_id"], c["status"], "; ".join(c["problems"])))
        for a in answers:
            for claim in a.get("claims", []):
                cited = {_num_key(n) for cit in claim.get("citations", []) for n in claim_numbers(cit.get("quote", ""))}
                for num in claim_numbers(claim.get("text", "")):
                    if _num_key(num) in cited:
                        continue
                    derived = False
                    if claim.get("layer") == "synthesized" and claim.get("computed_from"):
                        try:
                            vals = [float(str(x).replace(",", "")) for x in claim["computed_from"]]
                            derived = abs(abs(vals[0] - vals[1]) - float(num)) < 1e-9
                        except Exception:
                            pass
                    if not derived:
                        problems.append("claim %s number %s not in cited passages" % (claim["claim_id"], num))
                for cit in claim.get("citations", []):
                    if kb_doc_ids and str(cit.get("anchor", "")).split("#")[0] not in kb_doc_ids:
                        problems.append("claim %s anchor %s does not resolve to kb-index" % (claim["claim_id"], cit.get("anchor")))
    for a in answers:
        expected = _expected_verdict(a)
        if a.get("verdict") != expected:
            problems.append("%s verdict %s inconsistent with proposition statuses (expected %s)"
                            % (a["question_id"], a.get("verdict"), expected))
        if a["verdict"] == "answered" and not a.get("claims"):
            problems.append("%s answered without claims" % a["question_id"])
        if a["verdict"] == "not_in_kb" and not a.get("gaps"):
            problems.append("%s not_in_kb without gap statement" % a["question_id"])
        # direct answer must be exactly what the propositions+claims derive
        derived_direct, _mapping = derived_map.get(a["question_id"], derive_direct_answer(a))
        if a.get("direct_answer") != derived_direct:
            problems.append("%s direct_answer drift vs derived answer" % a["question_id"])
        for p in a.get("propositions", []):
            if p["status"] == "settled" and not _value_in_quotes(p, a.get("claims", [])):
                problems.append("%s %s settled value %s not traceable to cited quotes"
                                % (a["question_id"], p["proposition_id"], p.get("answer_value")))
            counter = [c for c in a.get("claims", []) if c.get("proposition_id") == p["proposition_id"] and c.get("counter_side")]
            if p["status"] == "settled" and counter:
                adj = p.get("adjudication") or {}
                if not (adj.get("governing_value") or adj.get("stage_values") or adj.get("conditioned_values")):
                    problems.append("%s %s settled despite counter-evidence without an adjudication warrant"
                                    % (a["question_id"], p["proposition_id"]))
            if p["status"] == "conflicting":
                vals = set()
                for c in a.get("claims", []):
                    if c.get("proposition_id") == p["proposition_id"]:
                        for v in graph.extract_values(c.get("text", ""), p.get("kind") or "numeric"):
                            vals.add(str(v["value"]))
                if len(vals) < 2:
                    problems.append("%s %s conflicting but claims carry fewer than two distinct values"
                                    % (a["question_id"], p["proposition_id"]))
        for c in a.get("claims", []):
            for cit in c.get("citations", []):
                if not cit.get("locator"):
                    problems.append("claim %s citation lacks locator" % c["claim_id"])
    return problems


def missing_list(case, ledger, answers, check, unfilled):
    missing = []
    for f in unfilled:
        missing.append("contract field unfilled: %s" % f)
    for d in ledger["documents"]:
        if d["status"] != "indexed":
            missing.append("unreadable file: %s (%s)" % (d["path"], d["status"]))
    for a in answers:
        for p in a["propositions"]:
            if p["status"] in ("absent", "weak"):
                missing.append("%s %s unsettled: %s" % (a["question_id"], p["proposition_id"], p["text"]))
            if p["status"] == "conflicting":
                missing.append("%s %s conflicting: %s" % (a["question_id"], p["proposition_id"], p["text"]))
    for c in check.get("claims", []):
        if c["status"] != "supported":
            missing.append("claim %s %s: %s" % (c["claim_id"], c["status"], "; ".join(c["problems"])))
    if not answers:
        missing.append("no questions discovered in case.json/task.md")
    if not any(d["status"] == "indexed" for d in ledger["documents"]):
        missing.append("no indexed documents in corpus")
    return missing


# ------------------------------------------------------------ commands

def _existing_good_result(out_dir, expected_case_id=None):
    """A prior result worth protecting: parseable, same case, and
    carrying real answers or a real inventory (not a provisional)."""
    result = load_json(os.path.join(out_dir, "result.json"))
    if not isinstance(result, dict):
        return False
    if expected_case_id and result.get("case_id") != expected_case_id:
        return False
    answers = result.get("answers")
    if isinstance(answers, list) and any(a.get("claims") for a in answers if isinstance(a, dict)):
        return True
    kb = result.get("kb_index")
    if isinstance(kb, dict) and kb.get("documents"):
        return True
    return False


def _guard_refuse(out_dir, reason):
    print("GUARD: refusing to overwrite the existing good result in %s: %s" % (out_dir, reason))
    print("MISSING: fix the input paths, or use a fresh --out-dir for a different case")
    print("SELF_CHECK: FAIL")
    return 2


def cmd_run(args):
    case = load_json(args.case)
    if case is None:
        if _existing_good_result(args.out_dir):
            return _guard_refuse(args.out_dir, "case.json unreadable at %s" % args.case)
        write_provisional(args.out_dir, args.work_dir, {}, "case.json unreadable")
        print("MISSING: case.json unreadable")
        print("SELF_CHECK: FAIL")
        return 2
    cid = case_id_of(case, None)
    good = _existing_good_result(args.out_dir, cid)
    other_case_good = _existing_good_result(args.out_dir) and not good
    if not os.path.isdir(args.input_dir):
        if good or other_case_good:
            return _guard_refuse(args.out_dir, "input dir %s does not exist" % args.input_dir)
        write_provisional(args.out_dir, args.work_dir, case, "input dir missing: %s" % args.input_dir)
        print("MISSING: input dir missing: %s" % args.input_dir)
        print("SELF_CHECK: FAIL")
        return 2
    try:
        disc = discover(case, args.case, args.task, args.input_dir)
    except Exception as exc:
        if good or other_case_good:
            return _guard_refuse(args.out_dir, "discovery failed: %s: %s" % (type(exc).__name__, exc))
        write_provisional(args.out_dir, args.work_dir, case, "discovery failed: %s: %s" % (type(exc).__name__, exc))
        print("MISSING: discovery failed: %s" % exc)
        print("SELF_CHECK: FAIL")
        return 1
    if good or other_case_good:
        if other_case_good:
            return _guard_refuse(args.out_dir, "existing result belongs to a different case_id")
        if not disc["corpus_files"]:
            return _guard_refuse(args.out_dir, "no corpus files found under %s (mispointed input dir?)" % args.input_dir)
        if not disc["questions"]:
            return _guard_refuse(args.out_dir, "no questions discovered in case.json/task.md")
    write_provisional(args.out_dir, args.work_dir, case, "provisional set written before pipeline run")
    try:
        ledger = ledger_mod.build_ledger(args.input_dir, disc["corpus_files"], disc["manifest"], disc["recovered_map"])
    except Exception as exc:
        write_provisional(args.out_dir, args.work_dir, case, "pipeline failed at inventory: %s: %s" % (type(exc).__name__, exc))
        print("MISSING: pipeline failed at inventory: %s: %s" % (type(exc).__name__, exc))
        print("SELF_CHECK: FAIL")
        return 1
    for op_text in disc["operations"]:
        ledger["operations"].append({"type": "operation_requested", "text": op_text,
                                     "disposition": "auto-applied where supplied inputs existed (recovered texts / aliases); otherwise recorded as coverage gap"})
    answers, edges_all = draft_answers(ledger, disc["questions"])
    # work artifacts for agent review
    write_json(os.path.join(args.work_dir, "index.json"), {"ledger_documents": len(ledger["documents"])})
    write_json(os.path.join(args.work_dir, "ledger.json"), {k: v for k, v in ledger.items() if k != "documents"} | {"documents": [{kk: vv for kk, vv in d.items() if kk != "chunks"} | {"chunks": d["chunks"]} for d in ledger["documents"]]})
    write_json(os.path.join(args.work_dir, "answers.json"), {"answers": answers})
    write_json(os.path.join(args.work_dir, "draft-answers.json"), {"answers": answers})
    write_json(os.path.join(args.work_dir, "edges.json"), {"edges": edges_all})
    edits = []
    for a in answers:
        for c in a["claims"]:
            edits.append(json.dumps({"question_id": a["question_id"], "claim_id": c["claim_id"], "action": "keep"}, ensure_ascii=False))
    write_text(os.path.join(args.work_dir, "agent_edits.jsonl"), "\n".join(edits) + ("\n" if edits else ""))
    result, check, unfilled, failures = finalize(case, ledger, json.loads(json.dumps(answers)), edges_all, args.out_dir)
    missing = missing_list(case, ledger, answers, check, unfilled)
    checklist = ["# Review checklist", "",
                 "Edit only `agent_edits.jsonl` (one flat file): per claim set action to keep/drop/reword "
                 "(reword needs a `text` field; quotes and locators stay). Then run the build command. "
                 "Build re-derives proposition statuses and verdicts from the remaining claims and "
                 "refuses to overwrite a drifted output set.", ""]
    if missing:
        checklist.append("## MISSING items")
        checklist.extend("- %s" % m for m in missing)
    else:
        checklist.append("## MISSING items\n\n- none")
    checklist.append("")
    checklist.append("## Read-back duties")
    checklist.append("- Verify each SUPPORTS sentence really answers its proposition (value, polarity, stage, version).")
    checklist.append("- Confirm conflicting propositions present both sides; adjudication needs a cited warrant.")
    checklist.append("- Confirm not_in_kb gaps name what document would settle the question.")
    write_text(os.path.join(args.work_dir, "review_checklist.md"), "\n".join(checklist) + "\n")
    problems = verify(args.out_dir, case, ledger)
    for m in missing:
        print("MISSING: %s" % m)
    print("SELF_CHECK: %s" % ("PASS" if not problems else "FAIL"))
    for p in problems:
        print("FAIL: %s" % p)
    print(json.dumps({"files_seen": len(ledger["documents"]),
                      "indexed": sum(1 for d in ledger["documents"] if d["status"] == "indexed"),
                      "questions": len(answers), "status": result["status"]}, ensure_ascii=False))
    return 0 if not problems else 1  # result.json written (partial included) -> exit 0; nonzero only on verify FAIL


def _ordered_claim_values(claim_text, kind, prop_text):
    """Values of a claim sentence ordered as the graph orders them:
    stage-compatible first, then nearest to the proposition concepts."""
    vals = graph.extract_values(claim_text, kind)
    if len(vals) <= 1:
        return [v["value"] for v in vals]
    concepts = graph.question_concepts(prop_text)
    resp = graph._respectively_pick({"text": prop_text, "concepts": concepts}, claim_text, vals)
    if resp is not None:
        vals = [resp] + [v for v in vals if v is not resp]
        out = []
        for v in vals:
            if v["value"] not in out:
                out.append(v["value"])
        return out
    prop_stage = None
    if re.search(r"实际|实测|执行|actual|measured|performed", prop_text, re.I):
        prop_stage = "actual"
    elif re.search(r"计划|规定|阈值|限值|planned|specified|threshold", prop_text, re.I):
        prop_stage = "planned"

    def rank(v):
        vstage = graph._stage_for_value(claim_text, v["start"])
        stage_rank = 0 if (prop_stage is None or vstage in (prop_stage, "unspecified")) else 1
        best = 10 ** 9
        for c in concepts:
            for f in c["forms"]:
                idx = claim_text.lower().find(f.lower())
                if idx >= 0:
                    best = min(best, abs(idx - v["start"]))
        return (stage_rank, best)

    vals.sort(key=rank)
    out = []
    for v in vals:
        if v["value"] not in out:
            out.append(v["value"])
    return out


def _rederive_after_edits(answers, change_records):
    """Proposition statuses and verdicts are re-derived from the claims
    that remain after edits: dropping every supporting claim unsettles
    the proposition; dropping every counter-claim settles it."""
    for a in answers:
        for prop in a["propositions"]:
            pid = prop["proposition_id"]
            sup = [c for c in a["claims"] if c.get("proposition_id") == pid and not c.get("counter_side") and not c.get("absence_evidence")]
            ctr = [c for c in a["claims"] if c.get("proposition_id") == pid and c.get("counter_side")]
            abs_ = [c for c in a["claims"] if c.get("proposition_id") == pid and c.get("absence_evidence")]
            values, ctr_values = [], []
            for c in sup:
                for val in _ordered_claim_values(c.get("text", ""), prop["kind"], prop["text"]):
                    if val not in values:
                        values.append(val)
            for c in ctr:
                for val in _ordered_claim_values(c.get("text", ""), prop["kind"], prop["text"]):
                    if val not in ctr_values:
                        ctr_values.append(val)
            gov = (prop.get("adjudication") or {}).get("governing_value")
            adjudicated = bool(prop.get("adjudication"))
            old_status, old_value = prop["status"], prop.get("answer_value")
            # operation propositions recompute from remaining operand claims
            if prop.get("operation"):
                # an operand survives while a remaining stated claim
                # still carries its recorded value
                new_operands = []
                stated_sup = [c for c in sup if c.get("layer") != "synthesized"]
                for rec in prop.get("operands", []):
                    carrier = None
                    for c in stated_sup:
                        vals = graph.extract_values(c.get("text", ""), "date" if prop["operation"] == "timeline" else "numeric")
                        for cand in vals:
                            if str(cand["value"]) == str(rec["value"]) or \
                                    graph._values_compatible("numeric", str(rec["value"]), cand["value"], rec.get("unit"), cand.get("unit")):
                                carrier = (c, cand)
                                break
                        if carrier:
                            break
                    if carrier:
                        c, v = carrier
                        new_operands.append({"label": rec["label"], "value": v["value"], "unit": v.get("unit", ""),
                                             "norm_value": v.get("norm_value"), "norm_unit": v.get("norm_unit"),
                                             "anchor": c["citations"][0]["anchor"] if c.get("citations") else rec.get("anchor", ""),
                                             "doc_id": c["citations"][0]["doc_id"] if c.get("citations") else rec.get("doc_id", "")})
                op_value, _u, _d = graph.compute_operation(prop["operation"], new_operands, prop["text"])
                prop["operands"] = new_operands
                # a stated aggregate survives while a remaining stated
                # claim still carries its value; recomputation over
                # parts does not replace the source's own total
                stated_val = (prop.get("adjudication") or {}).get("stated_value")
                if stated_val is not None and any(
                        str(v["value"]) == str(stated_val)
                        for c in stated_sup
                        for v in graph.extract_values(c.get("text", ""), "numeric")):
                    prop["status"], prop["answer_value"] = "settled", stated_val
                    prop["conflicting_values"] = []
                elif op_value is not None:
                    prop["status"], prop["answer_value"] = "settled", op_value
                    prop["conflicting_values"] = []
                elif new_operands and isinstance(_d, str) and "conflicting operands" in _d:
                    prop["status"] = "conflicting"
                    prop["conflicting_values"] = sorted({str(o["value"]) for o in new_operands})
                else:
                    prop["status"], prop["answer_value"] = ("absent" if abs_ else "weak"), None
                    prop["conflicting_values"] = []
                if prop["status"] != old_status or prop.get("answer_value") != old_value:
                    change_records.append({"type": "proposition_rederived", "question_id": a["question_id"],
                                           "proposition_id": pid, "before": old_status, "after": prop["status"],
                                           "answer_value": prop.get("answer_value")})
                continue
            # stage/condition composites recompute from remaining claims
            adj = prop.get("adjudication") or {}
            if (adj.get("stage_values") or adj.get("conditioned_values")) and not adj.get("governing_value") and (sup or ctr):
                stage_map, cond_map = {}, {}
                for c in sup + ctr:
                    for v in graph.extract_values(c.get("text", ""), prop["kind"]):
                        st = graph._stage_for_value(c.get("text", ""), v["start"])
                        if st in ("planned", "actual"):
                            stage_map.setdefault(st, v["value"])
                        cond = graph.condition_of(c.get("text", ""), v["start"])
                        if cond:
                            cond_map.setdefault(cond, {"condition": cond, "value": v["value"], "unit": v.get("unit", "")})
                if adj.get("stage_values") and len(stage_map) >= 2:
                    prop["stage_values"] = stage_map
                    prop["status"] = "settled"
                    prop["answer_value"] = "、".join("%s%s" % ({"planned": "计划", "actual": "实际"}[k], stage_map[k])
                                                     for k in ("planned", "actual") if k in stage_map)
                    prop["conflicting_values"] = []
                elif adj.get("conditioned_values") and len(cond_map) >= 2:
                    prop["conditioned_values"] = [cond_map[k] for k in sorted(cond_map)]
                    prop["status"] = "settled"
                    prop["answer_value"] = "、".join("%s%s" % (cv["condition"], cv["value"]) for cv in prop["conditioned_values"])
                    prop["conflicting_values"] = []
                elif sup:
                    prop["status"] = "settled"
                    prop["answer_value"] = values[0] if values else old_value
                    prop["stage_values"], prop["conditioned_values"] = {}, []
                    prop["conflicting_values"] = []
                else:
                    prop["status"], prop["answer_value"] = "weak", None
                if prop["status"] != old_status or prop.get("answer_value") != old_value:
                    change_records.append({"type": "proposition_rederived", "question_id": a["question_id"],
                                           "proposition_id": pid, "before": old_status, "after": prop["status"],
                                           "answer_value": prop.get("answer_value")})
                continue
            # value-set re-derivation: distinct incompatible values among
            # the remaining claims mean conflict, whatever the
            # counter_side presentation flags say (claim dedupe keeps
            # one claim per quote, so flags alone cannot carry this)
            value_entries = []
            for c in sup + ctr:
                if c.get("layer") == "synthesized":
                    continue
                # each claim contributes its primary (ranked) value:
                # 实际采集97份，其中3份破损 carries 97, not 3
                ordered = _ordered_claim_values(c.get("text", ""), prop["kind"], prop["text"])
                if not ordered:
                    continue
                unit = ""
                for v in graph.extract_values(c.get("text", ""), prop["kind"]):
                    if str(v["value"]) == str(ordered[0]):
                        unit = v.get("unit", "")
                        break
                value_entries.append((ordered[0], unit))
            distinct_vals = []
            for val, unit in value_entries:
                if not any(graph._values_compatible(prop["kind"], val, dv, unit, du) for dv, du in distinct_vals):
                    distinct_vals.append((val, unit))
            gov_ok = bool(gov) and any(graph._values_compatible(prop["kind"], gov, val, "", unit) for val, unit in value_entries)
            if prop["kind"] != "list" and len(distinct_vals) >= 2 and not gov_ok and \
                    "stage contrast" not in str((prop.get("adjudication") or {}).get("warrant", "")):
                prop["status"] = "conflicting"
                prop["conflicting_values"] = [v for v, _u in distinct_vals]
                if prop.get("answer_value") is None:
                    prop["answer_value"] = distinct_vals[0][0]
            elif sup and ctr:
                if gov_ok:
                    prop["status"], prop["answer_value"] = "settled", gov
                    prop["conflicting_values"] = []
                elif "stage contrast" in str((prop.get("adjudication") or {}).get("warrant", "")) and values:
                    # stage contrast: the support side carries the
                    # proposition-stage value; both stages stay cited
                    prop["status"], prop["answer_value"] = "settled", values[0]
                    prop["conflicting_values"] = []
                else:
                    prop["status"] = "conflicting"
                    prop["conflicting_values"] = values + [v for v in ctr_values if v not in values]
            elif sup:
                prop["status"] = "settled"
                if gov and gov in values:
                    prop["answer_value"] = gov
                elif prop["kind"] == "list" and values:
                    prop["answer_value"] = "、".join(values)
                elif values:
                    prop["answer_value"] = values[0]
                elif old_value is not None and any(str(old_value) in (cit.get("quote", "")) for c in sup for cit in c.get("citations", [])):
                    prop["answer_value"] = old_value
                else:
                    prop["status"], prop["answer_value"] = "weak", None
                prop["conflicting_values"] = []
            elif ctr:
                prop["status"], prop["answer_value"] = "weak", None
                prop["conflicting_values"] = ctr_values
            else:
                prop["status"] = "absent" if (abs_ or prop.get("premise_not_in_kb")) else "weak"
                prop["answer_value"] = None
                prop["conflicting_values"] = []
            if prop["status"] != old_status or prop.get("answer_value") != old_value:
                change_records.append({"type": "proposition_rederived", "question_id": a["question_id"],
                                       "proposition_id": pid, "before": old_status, "after": prop["status"],
                                       "answer_value": prop.get("answer_value")})
            if prop.get("answer_value") is None:
                prop["answer_unit"] = ""
        new_verdict = _expected_verdict(a)
        if new_verdict != a["verdict"]:
            change_records.append({"type": "verdict_rederived", "question_id": a["question_id"],
                                   "before": a["verdict"], "after": new_verdict})
            a["verdict"] = new_verdict


def cmd_build(args):
    case = load_json(args.case)
    if case is None:
        print("MISSING: case.json unreadable")
        print("SELF_CHECK: FAIL")
        return 2
    ledger_raw = load_json(os.path.join(args.work_dir, "ledger.json"))
    answers_raw = load_json(os.path.join(args.work_dir, "answers.json"))
    edges_raw = load_json(os.path.join(args.work_dir, "edges.json")) or {"edges": []}
    if not ledger_raw or not answers_raw:
        if _existing_good_result(args.out_dir):
            return _guard_refuse(args.out_dir, "build called before run (ledger/answers not in work dir)")
        write_provisional(args.out_dir, args.work_dir, case, "build called before run; provisional partial set written")
        print("MISSING: run the main run command first (ledger/answers not in work dir)")
        print("SELF_CHECK: FAIL")
        return 1
    ledger = ledger_raw
    # drift gate: a tampered or stale output set is reported, never
    # silently overwritten (re-run Step 1 to regenerate from input)
    if os.path.isfile(os.path.join(args.out_dir, "result.json")):
        drift = verify(args.out_dir, case, ledger)
        if drift:
            for p in drift:
                print("FAIL: pre-existing output drift: %s" % p)
            print("MISSING: output set drifted from its artifacts; re-run the Step 1 run command to regenerate")
            print("SELF_CHECK: FAIL")
            return 1
    answers = answers_raw.get("answers", [])
    change_records = []
    edits_path = os.path.join(args.work_dir, "agent_edits.jsonl")
    if os.path.isfile(edits_path):
        for line in open(edits_path, encoding="utf-8"):
            line = line.strip()
            if not line:
                continue
            try:
                edit = json.loads(line)
            except Exception:
                change_records.append({"type": "edit_ignored", "reason": "invalid JSON line", "line": line[:80]})
                continue
            qid, cid, action = edit.get("question_id"), edit.get("claim_id"), edit.get("action", "keep")
            for a in answers:
                if a["question_id"] != qid:
                    continue
                if action == "drop" and cid:
                    before = len(a["claims"])
                    a["claims"] = [c for c in a["claims"] if c["claim_id"] != cid]
                    if len(a["claims"]) < before:
                        change_records.append({"type": "claim_dropped", "question_id": qid, "claim_id": cid})
                elif action == "reword" and cid and edit.get("text"):
                    for c in a["claims"]:
                        if c["claim_id"] == cid:
                            change_records.append({"type": "claim_reworded", "question_id": qid, "claim_id": cid,
                                                   "before": c["text"], "after": edit["text"]})
                            c["text"] = edit["text"]
                if edit.get("verdict"):
                    change_records.append({"type": "edit_ignored", "question_id": qid,
                                           "reason": "verdicts are re-derived from remaining claims; drop/reword claims instead"})
    _rederive_after_edits(answers, change_records)
    result, check, unfilled, failures = finalize(case, ledger, answers, edges_raw.get("edges", []), args.out_dir, change_records)
    missing = missing_list(case, ledger, answers, check, unfilled)
    for m in missing:
        print("MISSING: %s" % m)
    # build is bound by the same gate as standalone verify: the
    # written result.json answer payloads (directAnswers / answers
    # contract fields) must agree with answers.json and the
    # claim-derived answers, or build FAILs (exit 1) instead of
    # silently emitting an inconsistent output set
    problems = verify(args.out_dir, case, ledger)
    print("SELF_CHECK: %s" % ("PASS" if not problems else "FAIL"))
    for p in problems:
        print("FAIL: %s" % p)
    return 0 if not problems else 1  # result.json written (partial included) -> exit 0; nonzero only on verify FAIL


def cmd_verify(args):
    case = load_json(args.case)
    if case is None:
        print("MISSING: case.json unreadable")
        print("SELF_CHECK: FAIL")
        return 2
    ledger = None
    if args.work_dir:
        ledger = load_json(os.path.join(args.work_dir, "ledger.json"))
    problems = verify(args.out_dir, case, ledger)
    print("SELF_CHECK: %s" % ("PASS" if not problems else "FAIL"))
    for p in problems:
        print("FAIL: %s" % p)
    return 0 if not problems else 1


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--case", required=True)
    r.add_argument("--task", required=True)
    r.add_argument("--input-dir", required=True)
    r.add_argument("--out-dir", required=True)
    r.add_argument("--work-dir", required=True)
    r.add_argument("--auto", action="store_true", help="provisional-first semantics (always on)")
    b = sub.add_parser("build")
    b.add_argument("--case", required=True)
    b.add_argument("--work-dir", required=True)
    b.add_argument("--out-dir", required=True)
    v = sub.add_parser("verify")
    v.add_argument("--case", required=True)
    v.add_argument("--out-dir", required=True)
    v.add_argument("--work-dir", required=False, default=None)
    args = ap.parse_args()
    if args.cmd == "run":
        return cmd_run(args)
    if args.cmd == "verify":
        return cmd_verify(args)
    return cmd_build(args)


if __name__ == "__main__":
    sys.exit(main())
