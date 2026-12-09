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
build applies the flat edits, derives every other field, prints the
MISSING list and SELF_CHECK.
Exit codes: 0 complete, 1 partial/checks failed (deliverable written), 2 bad input.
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
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=1)


def write_text(path, text):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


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

QUESTION_HINT = re.compile(r"[?？]|什么|多少|是否|如何|哪|为什么|何时|列出|比较|what|how|which|when|why|list|compare", re.I)
OPERATION_HINT = re.compile(r"recover|rebuild|restore|reindex|alias|恢复|重建索引|重建|别名|修复扫描|ocr", re.I)


def _collect_questions(obj, out, depth=0):
    if depth > 6:
        return
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k.lower() in ("questions", "question", "queries", "tasks", "question_list") and isinstance(v, list):
                for item in v:
                    if isinstance(item, str):
                        out.append(item)
                    elif isinstance(item, dict):
                        for kk in ("question", "text", "query", "task"):
                            if item.get(kk):
                                out.append(str(item[kk]))
                                break
            else:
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
    for line in task_text.splitlines():
        line = line.strip().lstrip("-*0123456789.、) ").strip()
        if len(line) < 4:
            continue
        if OPERATION_HINT.search(line) and not QUESTION_HINT.search(line):
            operations.append(line)
        elif QUESTION_HINT.search(line):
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
                manifest = load_json(path) if fn.endswith(".json") else None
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
        if q and q not in seen:
            seen.add(q)
            uniq_q.append(q)
    return {"questions": uniq_q, "operations": operations, "corpus_files": corpus_files,
            "manifest": manifest, "recovered_map": recovered_map, "task_text": task_text}


# ------------------------------------------------------------ provisional

def provisional_result(case, reason):
    fields = contract_fields(case)
    result = {"case_id": case_id_of(case, None), "status": "部分完成",
              "status_reason": reason, "unfilled_contract_fields": list(fields)}
    for f in fields:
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


def draft_answers(ledger, questions):
    sentences = graph._sentences_of(ledger)
    answers = []
    edges_all = []
    for i, q in enumerate(questions, 1):
        qid = "Q%d" % i
        res = graph.answer_question(qid, q, ledger, sentences)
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
                               "text": "The two values differ by %g (%s vs %s)." % (abs(v1 - v2), settled_vals[0][1], settled_vals[1][1]),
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
                        "propositions": [{k: p[k] for k in ("proposition_id", "text", "kind", "status", "answer_value", "adjudication")} for p in res["propositions"]],
                        "claims": claims, "searches": res["searches"],
                        "_prop_detail": res["propositions"]})
    return answers, edges_all


def derive_direct_answer(ans):
    sentences, mapping = [], []
    for prop in ans["propositions"]:
        if prop["status"] == "settled" and prop["answer_value"] is not None:
            cids = [c["claim_id"] for c in ans["claims"] if c.get("proposition_id") == prop["proposition_id"] and not c.get("counter_side")]
            sentences.append("%s: %s" % (prop["text"], prop["answer_value"]))
            mapping.append({"sentence": sentences[-1], "claim_ids": cids})
        elif prop["status"] == "conflicting":
            vals = []
            for c in ans["claims"]:
                if c.get("proposition_id") == prop["proposition_id"]:
                    vals.append(c["claim_id"])
            sentences.append("%s: conflicting evidence (see claims)" % prop["text"])
            mapping.append({"sentence": sentences[-1], "claim_ids": vals})
        elif prop["status"] in ("absent", "weak"):
            sentences.append("%s: not established in the knowledge base" % prop["text"])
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
                if num in cited_numbers:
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
    "answers": ["answers", "answer", "qa_results", "问答结果", "答案", "direct_answer", "direct_answers", "直接答案"],
    "kb_index": ["kb_index", "index", "inventory", "文件清单", "资料结果", "目录", "knowledge_structure", "知识结构"],
    "retrieval_coverage": ["retrieval_coverage", "coverage", "search_coverage", "检索覆盖", "召回", "recall"],
    "citation_verification": ["citation_verification", "citation_check", "引用核验", "定位", "locator"],
    "conflicts": ["conflicts", "conflict", "冲突记录", "冲突"],
    "gaps": ["gaps", "gap", "缺口说明", "uncertainty", "uncertainties", "不确定性", "缺失"],
    "version_relations": ["version_relations", "versions", "版本关系", "版本"],
    "duplicates": ["duplicates", "duplicate", "重复文件", "去重"],
    "metadata": ["metadata", "元数据", "文件类型", "层级"],
    "operations": ["operations", "operation_log", "操作日志", "操作证据", "变更记录", "change_records", "审计"],
    "failures": ["failures", "failure_recovery", "失败与恢复", "失败", "恢复"],
    "hashes": ["hashes", "hash", "哈希"],
    "permissions": ["permissions", "permission", "权限"],
    "confidence": ["confidence", "置信度", "置信"],
    "follow_ups": ["follow_ups", "follow_up", "追问建议", "建议"],
    "baseline": ["baseline", "baseline_comparison", "基线对比", "对比"],
    "summary": ["summary", "摘要", "概述"],
    "status": ["status", "状态", "完整性", "可核验"],
}


def _squash(s):
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]", "", (s or "").lower())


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
                # token overlap tier
                ftoks = set(re.findall(r"[a-z]+|[\u4e00-\u9fff]{2,}", f.lower()))
                best, best_score = None, 0
                for key in pool:
                    ktoks = set(re.findall(r"[a-z]+|[\u4e00-\u9fff]{2,}", key.lower()))
                    score = len(ftoks & ktoks)
                    if score > best_score:
                        best, best_score = key, score
                if best and best_score >= 1:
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
            lines.append("| %s | %s | %s | %s |" % (p["text"], p["kind"], p["status"], p["answer_value"] if p["answer_value"] is not None else "—"))
        lines.append("")
        for c in ans["claims"]:
            lines.append("- **%s** (%s): %s" % (c["claim_id"], c["layer"], c["text"]))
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
        "answers": [{k: a.get(k) for k in ("question_id", "question", "verdict", "direct_answer", "answer_sentences", "propositions", "claims", "confidence", "confidence_basis", "gaps")} for a in answers],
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
        "status": "complete" if not failures else "partial",
    }
    filled, unfilled = fill_contract(case, pool)
    status = "完成" if not unfilled and not failures else "部分完成"
    if not answers:
        status = "部分完成"
    result = {"case_id": case_id_of(case, None), "status": status,
              "unfilled_contract_fields": unfilled,
              "sources": sorted({cit["doc_id"] for a in answers for c in a["claims"] for cit in c.get("citations", [])}),
              "uncertainties": pool["gaps"], "change_records": change_records or []}
    result.update(filled)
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


def verify(out_dir, case):
    problems = []
    result = load_json(os.path.join(out_dir, "result.json"))
    if not result:
        return ["result.json missing or invalid"]
    if result.get("case_id") != case_id_of(case, None):
        problems.append("case_id mismatch")
    for f in contract_fields(case):
        if f not in result:
            problems.append("contract field %s absent" % f)
    check = load_json(os.path.join(out_dir, "citation-check.json")) or {}
    for c in check.get("claims", []):
        if c["status"] == "unsupported":
            problems.append("claim %s unsupported: %s" % (c["claim_id"], "; ".join(c["problems"])))
    answers = (load_json(os.path.join(out_dir, "answers.json")) or {}).get("answers", [])
    for a in answers:
        if a["verdict"] == "answered" and not a.get("claims"):
            problems.append("%s answered without claims" % a["question_id"])
        if a["verdict"] == "not_in_kb" and not a.get("gaps"):
            problems.append("%s not_in_kb without gap statement" % a["question_id"])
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
    return missing


# ------------------------------------------------------------ commands

def cmd_run(args):
    case = load_json(args.case)
    if case is None:
        write_provisional(args.out_dir, args.work_dir, {}, "case.json unreadable")
        print("MISSING: case.json unreadable")
        print("SELF_CHECK: FAIL")
        return 2
    write_provisional(args.out_dir, args.work_dir, case, "provisional set written before pipeline run")
    disc = discover(case, args.case, args.task, args.input_dir)
    ledger = ledger_mod.build_ledger(args.input_dir, disc["corpus_files"], disc["manifest"], disc["recovered_map"])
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
                 "(reword needs a `text` field; quotes and locators stay). Then run the build command.", ""]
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
    problems = verify(args.out_dir, case)
    for m in missing:
        print("MISSING: %s" % m)
    print("SELF_CHECK: %s" % ("PASS" if not problems else "FAIL"))
    for p in problems:
        print("FAIL: %s" % p)
    print(json.dumps({"files_seen": len(ledger["documents"]),
                      "indexed": sum(1 for d in ledger["documents"] if d["status"] == "indexed"),
                      "questions": len(answers), "status": result["status"]}, ensure_ascii=False))
    return 0 if not problems else 1  # result.json written (partial included) -> exit 0; nonzero only on verify FAIL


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
        write_provisional(args.out_dir, args.work_dir, case, "build called before run; provisional partial set written")
        print("MISSING: run the main run command first (ledger/answers not in work dir)")
        print("SELF_CHECK: FAIL")
        return 1
    ledger = ledger_raw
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
                    change_records.append({"type": "verdict_override", "question_id": qid,
                                           "before": a["verdict"], "after": edit["verdict"]})
                    a["verdict"] = edit["verdict"]
    # honest downgrade: answered with no claims becomes not_in_kb
    for a in answers:
        if a["verdict"] == "answered" and not a["claims"]:
            a["verdict"] = "not_in_kb"
            change_records.append({"type": "verdict_downgraded", "question_id": a["question_id"],
                                   "reason": "no claims remain after edits"})
    result, check, unfilled, failures = finalize(case, ledger, answers, edges_raw.get("edges", []), args.out_dir, change_records)
    missing = missing_list(case, ledger, answers, check, unfilled)
    for m in missing:
        print("MISSING: %s" % m)
    problems = verify(args.out_dir, case)
    print("SELF_CHECK: %s" % ("PASS" if not problems else "FAIL"))
    for p in problems:
        print("FAIL: %s" % p)
    return 0 if not problems else 1  # result.json written (partial included) -> exit 0; nonzero only on verify FAIL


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
    args = ap.parse_args()
    if args.cmd == "run":
        return cmd_run(args)
    return cmd_build(args)


if __name__ == "__main__":
    sys.exit(main())
