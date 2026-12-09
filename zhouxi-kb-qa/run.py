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
    return {"proposition_id": p["proposition_id"], "text": p["text"], "kind": p["kind"],
            "status": p["status"], "answer_value": p["answer_value"],
            "answer_unit": _answer_unit(p),
            "conflicting_values": conflicting if p["status"] == "conflicting" else [],
            "nearest_evidence": [{"anchor": e["anchor"], "doc_id": e["doc_id"],
                                  "sentence": e["sentence"], "why": e.get("why", "")}
                                 for e in p.get("nearest", [])[:3]],
            "adjudication": p["adjudication"]}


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
        for prop in res["propositions"]:
            for e in prop["supports"]:
                cn += 1
                claims.append({
                    "claim_id": "%s-C%d" % (qid, cn), "layer": "stated",
                    "text": e["sentence"], "proposition_id": prop["proposition_id"],
                    "citations": [{"anchor": e["anchor"], "doc_id": e["doc_id"],
                                   "quote": e["sentence"], "locator": e["locator"],
                                   "locator_str": _locator_str(e["locator"])}],
                })
                edges_all.append(dict(e, question_id=qid, proposition_id=prop["proposition_id"]))
            for e in prop["contradictions"]:
                cn += 1
                claims.append({
                    "claim_id": "%s-C%d" % (qid, cn), "layer": "stated",
                    "text": e["sentence"], "proposition_id": prop["proposition_id"],
                    "counter_side": True,
                    "citations": [{"anchor": e["anchor"], "doc_id": e["doc_id"],
                                   "quote": e["sentence"], "locator": e["locator"],
                                   "locator_str": _locator_str(e["locator"])}],
                })
                edges_all.append(dict(e, question_id=qid, proposition_id=prop["proposition_id"]))
            for e in prop["absences"]:
                cn += 1
                claims.append({
                    "claim_id": "%s-C%d" % (qid, cn), "layer": "stated",
                    "text": e["sentence"], "proposition_id": prop["proposition_id"],
                    "absence_evidence": True,
                    "citations": [{"anchor": e["anchor"], "doc_id": e["doc_id"],
                                   "quote": e["sentence"], "locator": e["locator"],
                                   "locator_str": _locator_str(e["locator"])}],
                })
                edges_all.append(dict(e, question_id=qid, proposition_id=prop["proposition_id"]))
        # synthesized comparison claim when two settled numeric propositions differ
        settled_vals = [(p["proposition_id"], p["answer_value"]) for p in res["propositions"]
                        if p["status"] == "settled" and p["answer_value"] is not None]
        if res["verdict"] == "answered" and len(settled_vals) >= 2 and re.search(r"比较|相差|compare|differ|how does", q, re.I):
            try:
                v1, v2 = float(settled_vals[0][1]), float(settled_vals[1][1])
                cn += 1
                cites = []
                for p in res["propositions"][:2]:
                    if p["supports"]:
                        e = p["supports"][0]
                        cites.append({"anchor": e["anchor"], "doc_id": e["doc_id"], "quote": e["sentence"],
                                      "locator": e["locator"], "locator_str": _locator_str(e["locator"])})
                claims.append({"claim_id": "%s-C%d" % (qid, cn), "layer": "synthesized",
                               "text": ("两值相差 %g（%s 与 %s）。" % (abs(v1 - v2), settled_vals[0][1], settled_vals[1][1])
                                        if re.search(r"[\u4e00-\u9fff]", q) else
                                        "The two values differ by %g (%s vs %s)." % (abs(v1 - v2), settled_vals[0][1], settled_vals[1][1])),
                               "proposition_id": settled_vals[0][0],
                               "citations": cites, "computed_from": [settled_vals[0][1], settled_vals[1][1]]})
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
                        "_prop_detail": res["propositions"]})
    return answers, edges_all


def derive_direct_answer(ans):
    zh = bool(re.search(r"[\u4e00-\u9fff]", ans.get("question", "")))
    sentences, mapping = [], []
    for prop in ans["propositions"]:
        if prop["status"] == "settled" and prop["answer_value"] is not None:
            cids = [c["claim_id"] for c in ans["claims"] if c.get("proposition_id") == prop["proposition_id"] and not c.get("counter_side")]
            unit = prop.get("answer_unit", "")
            sentences.append("%s: %s%s" % (prop["text"], prop["answer_value"], (" " + unit) if unit else ""))
            mapping.append({"sentence": sentences[-1], "claim_ids": cids})
        elif prop["status"] == "conflicting":
            vals = []
            for c in ans["claims"]:
                if c.get("proposition_id") == prop["proposition_id"]:
                    vals.append(c["claim_id"])
            cvals = prop.get("conflicting_values") or []
            vtxt = (" 与 ".join(str(v) for v in cvals) if zh else " vs ".join(str(v) for v in cvals))
            sentences.append(("%s: 证据冲突（%s，见 claims）" % (prop["text"], vtxt)) if zh
                             else ("%s: conflicting evidence (%s; see claims)" % (prop["text"], vtxt)))
            mapping.append({"sentence": sentences[-1], "claim_ids": vals})
        elif prop["status"] in ("absent", "weak"):
            sentences.append(("%s: 知识库中未确立" % prop["text"]) if zh
                             else ("%s: not established in the knowledge base" % prop["text"]))
            mapping.append({"sentence": sentences[-1], "claim_ids": []})
    return " ".join(sentences), mapping


def gap_text(ans, ledger):
    gaps = []
    for prop in ans["propositions"]:
        if prop["status"] in ("absent", "weak"):
            detail = next((p for p in ans.get("_prop_detail", []) if p["proposition_id"] == prop["proposition_id"]), {})
            nearest = detail.get("nearest") or []
            why = nearest[0]["why"] if nearest else "no candidate sentence matched the proposition concepts"
            gaps.append("%s (%s): missing settling evidence — %s" % (prop["proposition_id"], prop["text"], why))
        if prop["status"] == "conflicting":
            gaps.append("%s (%s): conflicting values remain unresolved; both sides are cited" % (prop["proposition_id"], prop["text"]))
    unreadable = [d["path"] for d in ledger["documents"] if d["status"] != "indexed"]
    if unreadable and ans["verdict"] != "answered":
        gaps.append("unreadable files that could affect this answer: %s" % ", ".join(unreadable))
    return gaps


def follow_ups(ans, ledger):
    out = []
    for prop in ans["propositions"]:
        if prop["status"] in ("absent", "weak"):
            out.append({"question_id": ans["question_id"], "proposition_id": prop["proposition_id"],
                        "suggestion": "Obtain a document stating %s (%s) with a citable value; current nearest evidence does not settle it." % (prop["text"], prop["kind"]),
                        "expected_document": "a primary record or current-version document covering '%s'" % prop["text"]})
        if prop["status"] == "conflicting":
            out.append({"question_id": ans["question_id"], "proposition_id": prop["proposition_id"],
                        "suggestion": "Resolve the conflict on %s with a correction notice or the governing current version." % prop["text"],
                        "expected_document": "correction notice or latest governed version"})
    return out


# ------------------------------------------------------------ checking

def claim_numbers(text):
    return {m.group(0).replace(",", "") for m in re.finditer(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?", text or "")}


def _num_key(num_str):
    try:
        return float(str(num_str).replace(",", ""))
    except Exception:
        return None


def check_claims(ledger, answers):
    chunk_by_anchor = {}
    for d in ledger["documents"]:
        for ch in d["chunks"]:
            chunk_by_anchor[ch["anchor"]] = ch
    results, unanchored = [], []
    for ans in answers:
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
            for num in claim_numbers(claim.get("text", "")):
                if _num_key(num) in {_num_key(n) for n in cited_numbers}:
                    continue
                # arithmetic derivation for synthesized claims
                derived = False
                if claim.get("layer") == "synthesized" and claim.get("computed_from"):
                    try:
                        vals = [float(str(x).replace(",", "")) for x in claim["computed_from"]]
                        if abs(abs(vals[0] - vals[1]) - float(num)) < 1e-9 or abs(vals[0] + vals[1] - float(num)) < 1e-9:
                            derived = True
                    except Exception:
                        pass
                if not derived:
                    problems.append("number %s not in cited passages" % num)
            status = "supported" if not problems else ("unsupported" if any("does not resolve" in p or "not verbatim" in p for p in problems) else "partially_supported")
            results.append({"claim_id": claim["claim_id"], "question_id": ans["question_id"],
                            "status": status, "problems": problems})
    return {"claims": results, "unanchored_claims": sorted(set(unanchored))}


def confidence_of(ans, check):
    by_id = {c["claim_id"]: c for c in check["claims"]}
    supported = [c for c in ans["claims"] if by_id.get(c["claim_id"], {}).get("status") == "supported"]
    if ans["verdict"] == "not_in_kb":
        return "none", "no proposition settled; absence/nearest evidence cited"
    if ans["verdict"] in ("partially_answered", "conflicting_evidence"):
        return "low", "verdict %s: unresolved propositions remain" % ans["verdict"]
    if len(supported) < len(ans["claims"]):
        return "low", "not every claim is mechanically supported"
    sources = {cit["doc_id"] for c in ans["claims"] for cit in c.get("citations", [])}
    settled_props = {p["proposition_id"] for p in ans["propositions"] if p["status"] == "settled"}
    if len(sources) >= 2 and len(settled_props) >= 2:
        return "high", "independent sources settle distinct propositions; all claims supported"
    if len(sources) >= 2:
        return "high", "independent sources agree; all claims supported"
    return "medium", "answered from a single source; all claims supported"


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
    lines = ["# Research knowledge-base QA — answers", "",
             "Case: `%s`. Every claim below is bound to a verbatim quote with a locator; "
             "verdicts come from the evidence graph (SUPPORTS / CONTRADICTS / MENTIONS / ABSENCE edges)." % case_id_of(case, None), ""]
    for ans in answers:
        lines.append("## %s — %s" % (ans["question_id"], ans["question"]))
        lines.append("")
        lines.append("**Verdict:** %s · **Confidence:** %s (%s)" % (ans["verdict"], ans.get("confidence", ""), ans.get("confidence_basis", "")))
        lines.append("")
        lines.append("**Direct answer:** %s" % ans.get("direct_answer", ""))
        lines.append("")
        lines.append("| Proposition | Kind | Status | Value |")
        lines.append("|---|---|---|---|")
        for p in ans["propositions"]:
            val = p["answer_value"]
            if val is not None and p.get("answer_unit"):
                val = "%s %s" % (val, p["answer_unit"])
            lines.append("| %s | %s | %s | %s |" % (p["text"], p["kind"], p["status"], val if val is not None else "—"))
        lines.append("")
        for c in ans["claims"]:
            mark = " (counter-evidence)" if c.get("counter_side") else (" (absence evidence)" if c.get("absence_evidence") else "")
            lines.append("- **%s** (%s)%s: %s" % (c["claim_id"], c["layer"], mark, c["text"]))
            for cit in c.get("citations", []):
                lines.append("  - [%s, %s] \"%s\"" % (cit["anchor"], cit.get("locator_str", ""), cit["quote"]))
        if ans.get("gaps"):
            lines.append("")
            lines.append("**Gaps:**")
            for g in ans["gaps"]:
                lines.append("- %s" % g)
        lines.append("")
    unreadable = [d for d in ledger["documents"] if d["status"] != "indexed"]
    if unreadable:
        lines.append("## Coverage gaps")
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
        ans["follow_ups"] = follow_ups(ans, ledger)
        all_follow.extend(ans["follow_ups"])
        conf, basis = confidence_of(ans, check)
        ans["confidence"], ans["confidence_basis"] = conf, basis
        ans.pop("_prop_detail", None)
    failures = [{"doc_id": d["doc_id"], "path": d["path"], "status": d["status"],
                 "recovery": d.get("recovery", "")} for d in ledger["documents"] if d["status"] != "indexed"]
    pool = {
        "case_id": case_id_of(case, None),
        "answers": [{k: a.get(k) for k in ("question_id", "question", "verdict", "direct_answer", "answer_sentences", "propositions", "claims", "confidence", "confidence_basis", "gaps")} for a in answers],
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
    quotes (independent recomputation, catches result tampering)."""
    value = prop.get("answer_value")
    if value is None:
        return False
    quotes = [cit.get("quote", "") for c in claims
              if c.get("proposition_id") == prop["proposition_id"] and not c.get("counter_side")
              for cit in c.get("citations", [])]
    if not quotes:
        return False
    kind = prop.get("kind")
    qnums = {_num_key(n) for q in quotes for n in claim_numbers(q)}
    if kind == "entity":
        return any(str(value) in q for q in quotes)
    if kind == "list":
        items = str(value).split("、")
        return all(any(it in q for q in quotes) or _num_key(it) in qnums for it in items)
    if kind == "status":
        return any(graph.status_value(q) == value for q in quotes)
    if kind == "date":
        year = str(value)[:4]
        return _num_key(year) in qnums
    if kind == "p_value":
        return _num_key(str(value).lstrip("<")) in qnums
    # numeric / general / comparison: value, range bounds, or arithmetic
    rng = graph._parse_range(value)
    if rng:
        return _num_key(rng[0]) in qnums and _num_key(rng[1]) in qnums
    if _num_key(value) in qnums:
        return True
    # synthesized difference of two cited values
    nums = [n for n in qnums if n is not None]
    for i in range(len(nums)):
        for j in range(len(nums)):
            if abs(abs(nums[i] - nums[j]) - (_num_key(value) or -1)) < 1e-9:
                return True
    return False


def verify(out_dir, case, ledger=None):
    """Cross-checks result.json against the standalone artifacts and,
    when a ledger is available, independently recomputes citation
    support. Any drift or tampering is a FAIL."""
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
        for p in a.get("propositions", []):
            if p["status"] == "settled" and not _value_in_quotes(p, a.get("claims", [])):
                problems.append("%s %s settled value %s not traceable to cited quotes"
                                % (a["question_id"], p["proposition_id"], p.get("answer_value")))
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
            if sup and ctr:
                if gov and gov in values:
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
                prop["status"] = "absent" if abs_ else "weak"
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
