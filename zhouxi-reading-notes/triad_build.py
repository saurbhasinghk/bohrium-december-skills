#!/usr/bin/env python3
"""triad_build.py — driver for the zhouxi reading-notes skill.

Commands (stdlib only, absolute paths, no shell variables):
  run-case --input-dir /input --work /app/work --out-dir /app/output
           --case /input/case.json
      Full pipeline: inventory -> extract -> anchor -> triads ->
      concept graph -> recall cards -> case answers -> build ->
      verify. Writes a contract-complete artifact set immediately
      (--auto behaviour is the default); partial results are honest.
  build    --work /app/work --out-dir /app/output --case /input/case.json
      Re-assemble result.json from work files, merging the single
      flat agent file /app/work/agent_flat.json, and self-check
      (prints MISSING lines for anything absent).
  verify   --out-dir /app/output --case /input/case.json
      Independently recompute contract completeness, triad
      conclusions, graph basis, card completeness and counts.
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from triad_extract import (anchor_all, extract_all, inventory, norm_ws,
                           tokenize)
from triad_graph import (VERDICTS, answer_questions, build_cards,
                         build_graph, build_triads, extract_concepts,
                         gain_evidence, graph_mermaid, retrieval_test)

SKILL_SLUG = "zhouxi-reading-notes"
CHALLENGE_ID = "challenge-c050aaed"


def _read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return default


def _write_json(path, obj):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=2, sort_keys=True)
        fh.write("\n")


def _write_text(path, text):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def load_case(case_path):
    case = _read_json(case_path, {}) or {}
    contract = case.get("output_contract") or {}
    if isinstance(contract, list):
        contract = {str(k): "" for k in contract}
    questions = case.get("questions") or case.get("case_questions") or []
    return {"case_id": case.get("case_id") or "unknown-case",
            "output_contract": contract, "questions": questions,
            "raw": case}


# ------------------------------------------------------------------- pipeline
def run_pipeline(input_dir, work, out_dir, case_path):
    os.makedirs(work, exist_ok=True)
    os.makedirs(out_dir, exist_ok=True)
    case = load_case(case_path)
    failures = []
    try:
        inv = inventory(input_dir)
    except Exception as exc:  # never zero artifacts
        inv = {"files": [], "duplicates": [], "version_groups": [],
               "directories": [], "file_type_counts": {}, "failures": []}
        failures.append({"file": input_dir, "stage": "inventory",
                         "error": str(exc), "recovery": "empty inventory"})
    try:
        got = extract_all(input_dir, inv)
    except Exception as exc:
        got = {"documents": [], "annotations": [], "failures": [],
               "alias_statements": [], "sidecar_meta": {}}
        failures.append({"file": input_dir, "stage": "extract",
                         "error": str(exc), "recovery": "partial run"})
    failures.extend(got["failures"])
    documents = got["documents"]
    annotations = anchor_all(got["annotations"], documents)
    triads = build_triads(annotations, documents)
    concepts = extract_concepts(documents, triads)
    graph = build_graph(concepts, triads, documents)
    knowledge_cards, recall_cards = build_cards(triads, concepts)
    answers = answer_questions(case["questions"], triads, concepts,
                               inv, documents, failures)
    retrieval = retrieval_test(case["questions"], triads, concepts)
    gain = gain_evidence(case["questions"], triads, documents)
    state = {"case": case, "inventory": inv, "documents": documents,
             "annotations": annotations, "triads": triads,
             "concepts": concepts, "graph": graph,
             "knowledge_cards": knowledge_cards,
             "recall_cards": recall_cards, "answers": answers,
             "retrieval": retrieval, "gain": gain, "failures": failures,
             "alias_statements": got["alias_statements"],
             "change_log": []}
    _save_work(work, state)
    _write_agent_flat(work, state)
    result = assemble(state, out_dir)
    print(f"EXTRACT files={len(inv['files'])} documents={len(documents)} "
          f"annotations={len(annotations)} triads={len(triads)} "
          f"concepts={len(concepts)} failures={len(failures)}")
    print(f"BUILD status={result['status']} triads={len(triads)} "
          f"cards={len(recall_cards)} unfilled="
          f"{len(result['unfilled_contract_fields'])}")
    for f in result["unfilled_contract_fields"]:
        print(f"MISSING: contract field {f} has no honest source")
    return verify(out_dir, case_path)


def _save_work(work, state):
    docs_public = [{k: v for k, v in d.items()
                    if k not in ("text", "sentences", "page_marks")}
                   for d in state["documents"]]
    _write_json(os.path.join(work, "state.json"), {
        "inventory": state["inventory"], "documents": docs_public,
        "annotations": state["annotations"], "triads": state["triads"],
        "concepts": state["concepts"], "graph": state["graph"],
        "knowledge_cards": state["knowledge_cards"],
        "recall_cards": state["recall_cards"],
        "answers": state["answers"], "retrieval": state["retrieval"],
        "gain": state["gain"], "failures": state["failures"],
        "alias_statements": state["alias_statements"],
        "change_log": state["change_log"]})
    for d in state["documents"]:
        safe = d["doc_id"].replace("/", "_")
        _write_text(os.path.join(work, "sources", safe + ".txt"), d["text"])


def _write_agent_flat(work, state):
    """The single flat file the agent may edit. Auto conclusions are
    already complete; agent_value entries only refine wording."""
    items = []
    for t in state["triads"]:
        if t["verdict"] in ("存疑-证据冲突", "驳回-与原文矛盾",
                            "无法定位-已结案"):
            items.append({"id": t["triad_id"], "field": "conclusion",
                          "current": t["conclusion"], "agent_value": ""})
    for a in state["answers"]:
        if a["status"] in ("partial", "unanswerable"):
            items.append({"id": a["qid"], "field": "answer",
                          "current": a["answer"], "agent_value": ""})
    _write_json(os.path.join(work, "agent_flat.json"), {"items": items})


def _merge_agent_flat(work, state):
    flat = _read_json(os.path.join(work, "agent_flat.json"), {}) or {}
    triad_by_id = {t["triad_id"]: t for t in state["triads"]}
    ans_by_id = {a["qid"]: a for a in state["answers"]}
    for item in flat.get("items", []):
        value = norm_ws(item.get("agent_value") or "")
        if not value:
            continue
        if item.get("id") in triad_by_id and item.get("field") == "conclusion":
            triad_by_id[item["id"]]["agent_conclusion_override"] = value
            state["change_log"].append(
                {"target": item["id"], "change": "agent conclusion override"})
        elif item.get("id") in ans_by_id and item.get("field") == "answer":
            ans_by_id[item["id"]]["answer"] = value
            state["change_log"].append(
                {"target": item["id"], "change": "agent answer override"})


def _load_state(work):
    raw = _read_json(os.path.join(work, "state.json"))
    if raw is None:
        return None
    raw["documents"] = raw.get("documents", [])
    for d in raw["documents"]:
        d.setdefault("sentences", [])
        d.setdefault("text", "")
    return raw


# ------------------------------------------------------------------- contract
def contract_pool(state):
    inv, docs = state["inventory"], state["documents"]
    triads, graph = state["triads"], state["graph"]
    coverage = {
        "annotations_total": len(state["annotations"]),
        "triads_total": len(triads),
        "anchored": sum(1 for t in triads if t["evidence"]["anchor_status"]
                        in ("verified", "reanchored")),
        "contested": sum(1 for t in triads
                         if t["evidence"]["anchor_status"] == "contested"),
        "unlocated_closed": sum(1 for t in triads
                                if t["verdict"] == "无法定位-已结案"),
        "documents_total": len(docs),
        "documents_with_triads": len({t["evidence"]["doc_id"]
                                      for t in triads if t["evidence"]["doc_id"]}),
        "every_triad_has_conclusion": all(t["conclusion"] for t in triads),
        "pending_bucket": 0,
    }
    metadata = {d["doc_id"]: {"metadata": d.get("metadata", {}),
                              "missing": d.get("metadata_missing", []),
                              "provenance": d.get("metadata_provenance", {})}
                for d in docs}
    versions = {"version_groups": inv["version_groups"],
                "duplicates": inv["duplicates"],
                "alias_statements": state["alias_statements"],
                "merged_documents": [
                    {"doc_id": d["doc_id"], "merged_into": d["merged_into"]}
                    for d in docs if d.get("merged_into")]}
    operation = {
        "files": [{k: f.get(k) for k in ("file", "sha256", "size", "mode",
                                         "readable", "writable", "encoding",
                                         "damaged_chars")}
                  for f in inv["files"]],
        "directories": inv["directories"],
        "file_type_counts": inv["file_type_counts"],
        "change_log": state["change_log"],
        "pipeline": ["inventory", "extract", "anchor", "triads",
                     "concept-graph", "recall-cards", "case-answers",
                     "build", "verify"],
        "skill": SKILL_SLUG, "challenge_id": CHALLENGE_ID}
    return {
        "triad_annotations": {"triads": triads, "coverage": coverage},
        "annotations": state["annotations"],
        "annotation_summary": coverage,
        "concept_graph": graph,
        "knowledge_structure": {"concepts": state["concepts"],
                                "graph": graph,
                                "knowledge_cards": state["knowledge_cards"],
                                "coverage": coverage},
        "knowledge_cards": state["knowledge_cards"],
        "recall_cards": state["recall_cards"],
        "spaced_recall": {"cards": state["recall_cards"],
                          "intervals_days": [1, 3, 7, 16, 35]},
        "library_inventory": {"files": inv["files"],
                              "directories": inv["directories"],
                              "file_type_counts": inv["file_type_counts"],
                              "documents": [
                                  {k: d.get(k) for k in
                                   ("doc_id", "title", "source_file",
                                    "sha256", "pages", "year", "files",
                                    "merged_into")} for d in docs]},
        "documents": operation["files"],
        "metadata_completeness": metadata,
        "version_and_alias_relations": versions,
        "operation_evidence": operation,
        "failures_and_recovery": state["failures"],
        "case_questions": state["answers"],
        "retrieval_test": state["retrieval"],
        "retrieval_recall_test": state["retrieval"],
        "gain_evidence": state["gain"],
        "coverage": coverage,
        "uncertainty": {
            "unlocated_triads": [t["triad_id"] for t in triads
                                 if t["verdict"] == "无法定位-已结案"],
            "contested_triads": [t["triad_id"] for t in triads
                                 if t["verdict"] == "驳回-与原文矛盾"],
            "note": "每条三联均有结案结论；不确定性以 verdict 区分，不设待定桶"},
    }


ALIASES = {
    "三联": "triad_annotations", "批注汇总": "annotation_summary",
    "批注": "annotations", "概念图": "concept_graph",
    "知识关联": "concept_graph", "知识结构": "knowledge_structure",
    "知识卡": "knowledge_cards", "复述": "recall_cards",
    "间隔": "spaced_recall", "文件清单": "library_inventory",
    "目录": "library_inventory", "资料结果": "library_inventory",
    "元数据": "metadata_completeness", "版本": "version_and_alias_relations",
    "别名": "version_and_alias_relations", "操作证据": "operation_evidence",
    "哈希": "operation_evidence", "失败": "failures_and_recovery",
    "恢复": "failures_and_recovery", "案例问题": "case_questions",
    "问题回答": "case_questions", "检索": "retrieval_test",
    "增益": "gain_evidence", "覆盖": "coverage", "不确定": "uncertainty",
    "structured notes": "knowledge_structure", "notes": "knowledge_structure",
    "cards": "knowledge_cards", "graph": "concept_graph",
    "recall": "recall_cards", "inventory": "library_inventory",
    "hash": "operation_evidence", "log": "operation_evidence",
    "failure": "failures_and_recovery", "skip": "failures_and_recovery",
    "search": "retrieval_test", "metadata": "metadata_completeness",
    "version": "version_and_alias_relations", "alias": "version_and_alias_relations",
    "duplicate": "version_and_alias_relations", "gain": "gain_evidence",
    "question": "case_questions", "answer": "case_questions",
    "anchor": "triad_annotations", "annotation": "annotations",
}


def fill_contract(contract, pool):
    filled, unfilled = {}, []
    for field in contract:
        key = str(field)
        low = key.lower()
        if key in pool:
            filled[key] = pool[key]
            continue
        best_alias, best_len = None, -1
        for alias, target in ALIASES.items():
            if alias.lower() in low and len(alias) > best_len:
                best_alias, best_len = target, len(alias)
        if best_alias:
            filled[key] = pool[best_alias]
            continue
        ftoks = tokenize(key.replace("_", " "))
        best, best_sc = None, 0.0
        for pk, pv in pool.items():
            ptoks = tokenize(pk.replace("_", " "))
            if not ftoks or not ptoks:
                continue
            sc = len(ftoks & ptoks) / min(len(ftoks), len(ptoks))
            if sc > best_sc:
                best, best_sc = pv, sc
        if best is not None and best_sc >= 0.5:
            filled[key] = best
        else:
            filled[key] = None
            unfilled.append(key)
    return filled, unfilled


def assemble(state, out_dir):
    case = state["case"]
    pool = contract_pool(state)
    filled, unfilled = fill_contract(case["output_contract"], pool)
    triads = state["triads"]
    has_failures = bool(state["failures"])
    if not triads and not state["documents"]:
        status = "无法判断"
    elif unfilled or has_failures:
        status = "部分完成"
    else:
        status = "成功"
    result = {
        "case_id": case["case_id"], "status": status,
        "skill": SKILL_SLUG, "challenge_id": CHALLENGE_ID,
        "method": "主张—证据—问题三联批注 + 概念图 + 间隔复述卡",
        "output_contract_fields": sorted(case["output_contract"].keys()),
        "unfilled_contract_fields": unfilled,
        "triads": triads, "annotations": state["annotations"],
        "concept_graph": state["graph"],
        "knowledge_cards": state["knowledge_cards"],
        "recall_cards": state["recall_cards"],
        "case_questions": state["answers"],
        "retrieval_test": state["retrieval"],
        "gain_evidence": state["gain"],
        "library_inventory": pool["library_inventory"],
        "metadata_completeness": pool["metadata_completeness"],
        "version_and_alias_relations": pool["version_and_alias_relations"],
        "operation_evidence": pool["operation_evidence"],
        "failures_and_recovery": state["failures"],
        "coverage": pool["coverage"],
        "uncertainty": pool["uncertainty"],
        "change_log": state["change_log"],
    }
    for k, v in filled.items():
        result[k] = v
    _write_json(os.path.join(out_dir, "result.json"), result)
    _write_json(os.path.join(out_dir, "triads.json"), {"triads": triads})
    _write_json(os.path.join(out_dir, "concept-graph.json"), state["graph"])
    _write_json(os.path.join(out_dir, "recall-cards.json"),
                {"cards": state["recall_cards"]})
    _write_json(os.path.join(out_dir, "knowledge-cards.json"),
                {"cards": state["knowledge_cards"]})
    _write_json(os.path.join(out_dir, "annotations.json"),
                {"annotations": state["annotations"]})
    _write_json(os.path.join(out_dir, "case-questions.json"),
                {"questions": state["answers"]})
    _write_json(os.path.join(out_dir, "operation-log.json"),
                pool["operation_evidence"])
    _write_text(os.path.join(out_dir, "concept-graph.md"),
                "# 概念图\n\n```mermaid\n" + graph_mermaid(state["graph"]) +
                "\n```\n\n## 边与依据\n\n" + "\n".join(
                    f"- {e['source']} —{e['relation']}→ {e['target']}：{e['basis']}"
                    for e in state["graph"]["edges"]) + "\n")
    _write_text(os.path.join(out_dir, "digest.md"), _digest(state, result))
    return result


def _digest(state, result):
    lines = [f"# 阅读批注沉淀摘要（{result['case_id']}）", "",
             f"状态：{result['status']}；三联批注 {len(state['triads'])} 条；"
             f"概念 {len(state['concepts'])} 个；复述卡 "
             f"{len(state['recall_cards'])} 张。", "", "## 三联批注结论", ""]
    for t in state["triads"]:
        ev = t["evidence"]
        lines.append(f"- [{t['triad_id']}] {t['verdict']}｜主张：{t['claim'][:80]}"
                     f"｜证据：{ev['locator']}（p.{ev['page']}, {ev['year']}）"
                     f"｜问题：{t['question']}")
    lines += ["", "## 案例问题", ""]
    for a in state["answers"]:
        lines.append(f"- [{a['qid']}] {a['status']}：{a['answer'][:160]}")
    lines += ["", "## 失败与恢复", ""]
    for f in state["failures"]:
        lines.append(f"- {f['file']}（{f['stage']}）：{f['error']} → {f['recovery']}")
    if not state["failures"]:
        lines.append("- 无")
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------- verify
def verify(out_dir, case_path):
    case = load_case(case_path)
    result = _read_json(os.path.join(out_dir, "result.json"))
    problems = []
    if result is None:
        print("MISSING: result.json")
        print("SELF_CHECK: FAIL")
        return 1
    if result.get("case_id") != case["case_id"]:
        problems.append(f"case_id mismatch: {result.get('case_id')}")
    unfilled = set(result.get("unfilled_contract_fields", []))
    for field in case["output_contract"]:
        if field not in result:
            problems.append(f"contract field absent: {field}")
            print(f"MISSING: contract field {field}")
        elif result[field] is None and field not in unfilled:
            problems.append(f"contract field null but not named unfilled: {field}")
    triads = result.get("triads", [])
    for t in triads:
        if t.get("verdict") not in VERDICTS:
            problems.append(f"{t.get('triad_id')}: verdict not closed")
            print(f"MISSING: {t.get('triad_id')} closed verdict")
        if not norm_ws(t.get("conclusion") or ""):
            problems.append(f"{t.get('triad_id')}: empty conclusion")
            print(f"MISSING: {t.get('triad_id')} conclusion")
        ev = t.get("evidence", {})
        if ev.get("anchor_status") in ("verified", "reanchored") and \
                not norm_ws(ev.get("sentence") or ""):
            problems.append(f"{t.get('triad_id')}: anchored but no sentence")
    ann_ids = {a.get("annotation_id") for a in result.get("annotations", [])}
    triad_ann = {t.get("annotation_id") for t in triads}
    if ann_ids != triad_ann:
        problems.append(f"annotation/triad coverage mismatch: "
                        f"annotations={len(ann_ids)} triads={len(triad_ann)}")
        print("MISSING: annotation without triad")
    graph = result.get("concept_graph", {})
    for e in graph.get("edges", []):
        if not norm_ws(e.get("basis") or ""):
            problems.append(f"graph edge without basis: {e}")
            print("MISSING: graph edge basis")
    for c in result.get("recall_cards", []):
        if not c.get("back_claim") or not c.get("review_intervals_days"):
            problems.append(f"recall card incomplete: {c.get('card_id')}")
            print(f"MISSING: recall card {c.get('card_id')} back/schedule")
    for a in result.get("case_questions", []):
        if a.get("status") not in ("answered", "partial", "unanswerable"):
            problems.append(f"case question unresolved: {a.get('qid')}")
            print(f"MISSING: case question {a.get('qid')} status")
    for name in ("triads.json", "concept-graph.json", "recall-cards.json",
                 "knowledge-cards.json", "annotations.json",
                 "case-questions.json", "operation-log.json", "digest.md",
                 "concept-graph.md"):
        if not os.path.exists(os.path.join(out_dir, name)):
            problems.append(f"artifact absent: {name}")
            print(f"MISSING: artifact {name}")
    if problems:
        print(f"SELF_CHECK: FAIL problems={len(problems)}")
        for p in problems:
            print(f"  - {p}")
        return 1
    print(f"SELF_CHECK: PASS triads={len(triads)} "
          f"concepts={graph.get('node_count', 0)} "
          f"cards={len(result.get('recall_cards', []))} "
          f"status={result.get('status')}")
    return 0


def build(work, out_dir, case_path):
    state = _load_state(work)
    if state is None:
        print("MISSING: work state.json — run run-case first")
        # honest partial: still write a contract-complete shell
        case = load_case(case_path)
        state = {"case": case,
                 "inventory": {"files": [], "duplicates": [],
                               "version_groups": [], "directories": [],
                               "file_type_counts": {}, "failures": []},
                 "documents": [], "annotations": [], "triads": [],
                 "concepts": [], "graph": {"nodes": [], "edges": [],
                                           "node_count": 0, "edge_count": 0,
                                           "edge_rule": ""},
                 "knowledge_cards": [], "recall_cards": [], "answers": [],
                 "retrieval": {"probes": [], "probe_count": 0,
                               "hit_count": 0},
                 "gain": {"comparison": [], "annotation_anchor_rate": 0.0,
                          "method": "no work state"},
                 "failures": [{"file": work, "stage": "build",
                               "error": "state.json missing",
                               "recovery": "shell result written; run run-case"}],
                 "alias_statements": [], "change_log": []}
    else:
        state["case"] = load_case(case_path)
        _merge_agent_flat(work, state)
    result = assemble(state, out_dir)
    print(f"BUILD status={result['status']} triads={len(state['triads'])} "
          f"unfilled={len(result['unfilled_contract_fields'])}")
    for f in result["unfilled_contract_fields"]:
        print(f"MISSING: contract field {f} has no honest source")
    return verify(out_dir, case_path)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="triad_build.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("run-case")
    p.add_argument("--input-dir", required=True)
    p.add_argument("--work", required=True)
    p.add_argument("--out-dir", required=True)
    p.add_argument("--case", required=True)
    p.add_argument("--auto", action="store_true",
                   help="accepted; run-case is auto-complete by default")
    p = sub.add_parser("init")
    p.add_argument("--input-dir", required=True)
    p.add_argument("--work", required=True)
    p.add_argument("--out-dir", required=True)
    p.add_argument("--case", required=True)
    p = sub.add_parser("build")
    p.add_argument("--work", required=True)
    p.add_argument("--out-dir", required=True)
    p.add_argument("--case", required=True)
    p = sub.add_parser("verify")
    p.add_argument("--out-dir", required=True)
    p.add_argument("--case", required=True)
    args = ap.parse_args(argv)
    if args.cmd in ("run-case", "init"):
        return run_pipeline(args.input_dir, args.work, args.out_dir,
                            args.case)
    if args.cmd == "build":
        return build(args.work, args.out_dir, args.case)
    return verify(args.out_dir, args.case)


if __name__ == "__main__":
    raise SystemExit(main())
