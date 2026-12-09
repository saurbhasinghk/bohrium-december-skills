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
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from triad_extract import (anchor_all, extract_all, inventory, norm_ws,
                           overlap, tokenize)
from triad_graph import (VERDICTS, answer_questions, build_cards,
                         build_graph, build_triads, extract_concepts,
                         gain_evidence, graph_mermaid, question_qid,
                         question_text, retrieval_test)

SKILL_SLUG = "zhouxi-reading-notes"
CHALLENGE_ID = "challenge-c050aaed"


def _read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.loads(fh.read(), strict=False)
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
    """Tolerant case parsing: case_id under several key spellings,
    contract as a dict or a list of {field, description} objects,
    questions as strings or {id, question} objects, optional nesting
    under a "case" key. Never raises on a well-formed JSON file."""
    data = _read_json(case_path, {}) or {}
    if isinstance(data, list):
        data = data[0] if data and isinstance(data[0], dict) and (
            "output_contract" in data[0] or "case_id" in data[0]) \
            else {"questions": data}
    if not isinstance(data, dict):
        data = {}
    if isinstance(data.get("case"), dict):
        merged = dict(data["case"])
        merged.update({k: v for k, v in data.items() if k != "case"})
        data = merged
    case_id = ""
    for k in ("case_id", "caseId", "caseID", "id", "identifier"):
        if data.get(k):
            case_id = str(data[k])
            break
    raw_contract = data.get("output_contract") or data.get("contract") or {}
    contract = {}
    if isinstance(raw_contract, dict):
        contract = {str(k): ("" if v is None else str(v))
                    for k, v in raw_contract.items()}
    elif isinstance(raw_contract, list):
        for item in raw_contract:
            if isinstance(item, dict):
                key = next((str(item[kk]) for kk in ("field", "name", "key", "id")
                            if item.get(kk)), "")
                desc = next((str(item[kk]) for kk in
                             ("description", "desc", "label", "说明")
                             if item.get(kk)), "")
                if key:
                    contract[key] = desc
            elif item is not None:
                contract[str(item)] = ""
    questions = data.get("questions") or data.get("case_questions") or \
        data.get("queries") or []
    if isinstance(questions, dict):
        questions = list(questions.values())
    if not isinstance(questions, list):
        questions = [questions]
    return {"case_id": case_id or "unknown-case",
            "output_contract": contract, "questions": questions,
            "raw": data}


# ------------------------------------------------------------------- pipeline
def _existing_good_result(out_dir):
    """A prior deliverable worth protecting from a mispointed rerun."""
    result = _read_json(os.path.join(out_dir, "result.json"))
    if not isinstance(result, dict):
        return None
    if result.get("status") in ("成功", "部分完成") and (
            result.get("triads") or
            (result.get("library_inventory") or {}).get("files")):
        return result
    return None


def _shell_state(case, failures):
    """Contract-complete honest shell: every case question answered as
    unanswerable with the failure named — never zero artifacts."""
    answers = [{"qid": question_qid(q, i), "text": question_text(q),
                "status": "unanswerable",
                "answer": "管线未能完成抽取（见 failures_and_recovery）；"
                          "结论：不可答，不臆造。",
                "citations": [], "conclusion": "已结案：unanswerable"}
               for i, q in enumerate(case["questions"], 1)]
    return {"case": case,
            "inventory": {"files": [], "duplicates": [],
                          "version_groups": [], "directories": [],
                          "file_type_counts": {}, "failures": []},
            "documents": [], "annotations": [], "triads": [],
            "concepts": [], "graph": {"nodes": [], "edges": [],
                                      "node_count": 0, "edge_count": 0,
                                      "edge_rule": "每条边必须有 basis（同句关系词或同三联证据）；仅关键词重合不建边"},
            "knowledge_cards": [], "recall_cards": [], "answers": answers,
            "retrieval": {"probes": [], "probe_count": 0, "hit_count": 0},
            "gain": {"comparison": [], "annotation_anchor_rate": 0.0,
                     "method": "pipeline shell; no triads to compare"},
            "failures": failures,
            "alias_statements": [], "change_log": []}


def run_pipeline(input_dir, work, out_dir, case_path):
    os.makedirs(work, exist_ok=True)
    os.makedirs(out_dir, exist_ok=True)
    case = load_case(case_path)
    failures = []
    if not os.path.exists(case_path):
        failures.append({"file": str(case_path), "stage": "case-load",
                         "error": "case file missing; case_id/contract unavailable",
                         "recovery": "shell contract used; re-run with the real case file"})
    try:
        inv = inventory(input_dir)
    except Exception as exc:  # never zero artifacts
        inv = {"files": [], "duplicates": [], "version_groups": [],
               "directories": [], "file_type_counts": {}, "failures": []}
        failures.append({"file": str(input_dir), "stage": "inventory",
                         "error": str(exc), "recovery": "empty inventory"})
    if not inv["files"]:
        good = _existing_good_result(out_dir)
        if good is not None:
            print(f"GUARD: input has no files ({input_dir}); preserving "
                  f"existing good result in {out_dir} "
                  f"(case_id={good.get('case_id')}, "
                  f"triads={len(good.get('triads', []))})")
            return verify(out_dir, case_path)
    try:
        got = extract_all(input_dir, inv)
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
    except Exception as exc:
        failures.extend(inv.get("failures", []))
        failures.append({"file": str(input_dir), "stage": "pipeline",
                         "error": f"{type(exc).__name__}: {exc}",
                         "recovery": "shell result written; no zero-artifact outcome"})
        state = _shell_state(case, failures)
        state["inventory"] = inv
        _save_work(work, state)
        _write_agent_flat(work, state)
        result = assemble(state, out_dir)
        print(f"EXTRACT files={len(inv['files'])} documents=0 "
              f"annotations=0 triads=0 concepts=0 failures={len(failures)}")
        print(f"BUILD status={result['status']} triads=0 cards=0 "
              f"unfilled={len(result['unfilled_contract_fields'])}")
        for f in result["unfilled_contract_fields"]:
            print(f"MISSING: contract field {f} has no honest source")
        return verify(out_dir, case_path)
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
    if not isinstance(raw, dict):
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
        "ambiguous": sum(1 for t in triads
                         if t["evidence"]["anchor_status"] == "ambiguous"),
        "unlocated_closed": sum(1 for t in triads
                                if t["verdict"] == "无法定位-已结案"),
        "documents_total": len(docs),
        "documents_with_triads": len({t["evidence"]["doc_id"]
                                      for t in triads if t["evidence"]["doc_id"]}),
        "every_triad_has_conclusion": all(t["conclusion"] for t in triads),
        "pending_bucket": 0,
        "by_verdict": {v: sum(1 for t in triads if t["verdict"] == v)
                       for v in VERDICTS},
        "by_kind": {},
        "by_tag": {},
        "by_color": {},
    }
    for t in triads:
        k = t.get("annotation_kind") or "unknown"
        coverage["by_kind"][k] = coverage["by_kind"].get(k, 0) + 1
        for tag in t.get("annotation_tags") or []:
            coverage["by_tag"][tag] = coverage["by_tag"].get(tag, 0) + 1
        if t.get("annotation_color"):
            c = t["annotation_color"]
            coverage["by_color"][c] = coverage["by_color"].get(c, 0) + 1
    metadata = {d["doc_id"]: {"metadata": d.get("metadata", {}),
                              "missing": d.get("metadata_missing", []),
                              "provenance": d.get("metadata_provenance", {})}
                for d in docs}
    ann_by_doc = {}
    for a in state["annotations"]:
        if a.get("doc_id"):
            ann_by_doc[a["doc_id"]] = ann_by_doc.get(a["doc_id"], 0) + 1
    groups_detail = []
    for g in inv["version_groups"]:
        members = [d for d in docs if d["source_file"] in g["files"]]
        member_rows = [{
            "doc_id": d["doc_id"], "source_file": d["source_file"],
            "year": d.get("year"), "sha256": (d.get("sha256") or "")[:16],
            "sentences": len(d["sentences"]),
            "annotations_anchored": ann_by_doc.get(d["doc_id"], 0),
            "merged_into": d.get("merged_into"),
        } for d in members]

        def _ver_key(d):
            m = re.search(r"v(\d+)", d["doc_id"])
            return (d.get("year") or 0, int(m.group(1)) if m else 0,
                    d["doc_id"])
        current = max(members, key=_ver_key) if members else None
        by_metric = {}
        for d in members:
            for s in d["sentences"]:
                mm = re.search(r"([\u4e00-\u9fff]{2,10}?(?:速率|率|效率|"
                               r"含量|浓度|产量|产率|强度|稳定性|活性))", s)
                nums = sorted({x.strip() for x in re.findall(
                    r"\d+(?:\.\d+)?\s*(?:%|％|倍|mmol|mol|°C)?", s)
                    if x.strip()})
                if mm and nums:
                    by_metric.setdefault(mm.group(1), {}).setdefault(
                        d["doc_id"], set()).update(nums)
        numeric_changes = [
            {"metric": metric,
             "per_version": {k: sorted(v) for k, v in per_doc.items()}}
            for metric, per_doc in sorted(by_metric.items())
            if len(per_doc) > 1 and
            len({tuple(sorted(v)) for v in per_doc.values()}) > 1]
        groups_detail.append({
            "stem": g["stem"], "members": member_rows,
            "current_version": current["doc_id"] if current else None,
            "current_version_basis": (
                "年份最新（并列取版本号最高）" if current else "无成员"),
            "numeric_changes": numeric_changes})
    versions = {"version_groups": inv["version_groups"],
                "version_groups_detail": groups_detail,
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
            "ambiguous_triads": [t["triad_id"] for t in triads
                                 if t["evidence"]["anchor_status"] == "ambiguous"],
            "conflict_triads": [t["triad_id"] for t in triads
                                if t["verdict"] == "存疑-证据冲突"],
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
    "知识沉淀": "knowledge_structure", "沉淀": "knowledge_structure",
    "笔记": "knowledge_structure", "结构化": "knowledge_structure",
    "批注提取": "annotations", "检索入口": "retrieval_test",
    "问答": "case_questions", "回答": "case_questions",
    "证据定位": "triad_annotations", "回溯": "triad_annotations",
    "概念关联": "concept_graph", "关联图": "concept_graph",
    "卡片": "knowledge_cards", "冲突": "failures_and_recovery",
    "跳过": "failures_and_recovery", "日志": "operation_evidence",
    "变更": "operation_evidence", "对比": "gain_evidence",
    "基线": "gain_evidence", "索引": "retrieval_test",
    "检索索引": "retrieval_test", "清单": "library_inventory",
    "整理": "library_inventory", "出处": "triad_annotations",
    "页码": "triad_annotations", "标签": "triad_annotations",
    "颜色": "annotations", "类型": "annotations",
    "关联": "concept_graph", "search index": "retrieval_test",
    "index": "retrieval_test", "tags": "triad_annotations",
}


def _alias_match(alias, field, desc):
    """CJK aliases match as substrings of field+description; ASCII
    aliases match whole tokens only, so "log" never fires inside
    "catalog" and an opaque field name can still be filled from its
    Chinese description."""
    text = f"{field} {desc}"
    if any("\u4e00" <= ch <= "\u9fff" for ch in alias):
        return alias in text
    toks = set(re.split(r"[^a-z0-9]+", text.lower()))
    atoks = [t for t in re.split(r"[^a-z0-9]+", alias.lower()) if t]
    return bool(atoks) and all(t in toks for t in atoks)


def fill_contract(contract, pool):
    filled, unfilled = {}, []
    pool_toks = {}
    for pk in pool:
        toks = tokenize(pk.replace("_", " "))
        for alias, target in ALIASES.items():
            if target == pk:
                toks |= tokenize(alias)
        pool_toks[pk] = toks
    for field, desc in contract.items():
        key, desc = str(field), str(desc or "")
        if key in pool:
            filled[key] = pool[key]
            continue
        matches = [(len(alias), alias, target)
                   for alias, target in ALIASES.items()
                   if target in pool and _alias_match(alias, key, desc)]
        if matches:
            matches.sort(key=lambda x: (-x[0], x[1]))
            filled[key] = pool[matches[0][2]]
            continue
        ftoks = tokenize(key.replace("_", " ")) | tokenize(desc)
        best, best_sc = None, 0.0
        for pk, pv in pool.items():
            ptoks = pool_toks[pk]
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
    elif unfilled or has_failures or not triads:
        # documents without a single triad never claim full success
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
        page_disp = f"p.{ev['page']}" if ev["page"] else "页码未标注"
        year_disp = str(ev["year"]) if ev["year"] else "年份未标注"
        lines.append(f"- [{t['triad_id']}] {t['verdict']}｜主张：{t['claim'][:80]}"
                     f"｜证据：{ev['locator']}（{page_disp}, {year_disp}）"
                     f"｜问题：{t['question']}")
    cov = result.get("coverage", {})
    lines += ["", "## 覆盖统计", "",
              f"- 判定分布：{cov.get('by_verdict', {})}",
              f"- 批注类型：{cov.get('by_kind', {})}",
              f"- 标签：{cov.get('by_tag', {}) or '无'}"]
    lines += ["", "## 概念图要点", ""]
    for e in state["graph"]["edges"][:12]:
        lines.append(f"- {e['source']} —{e['relation']}→ {e['target']}"
                     f"（依据：{e['basis'][:80]}）")
    if not state["graph"]["edges"]:
        lines.append("- 无带依据的边（不以关键词重合建边）")
    lines += ["", "## 版本与别名关系", ""]
    vrel = result.get("version_and_alias_relations", {})
    for g in vrel.get("version_groups_detail", []):
        lines.append(f"- 版本组 {g['stem']}：当前版本 "
                     f"{g['current_version']}（{g['current_version_basis']}）")
        for m in g["members"]:
            lines.append(f"  - {m['doc_id']}（{m['year'] or '年份未标注'}，"
                         f"{m['sentences']} 句，锚定批注 "
                         f"{m['annotations_anchored']} 条）")
        for ch in g["numeric_changes"]:
            lines.append(f"  - 数值变化（{ch['metric']}）："
                         f"{ch['per_version']}")
    for md in vrel.get("merged_documents", []):
        lines.append(f"- 别名合并：{md['doc_id']} → {md['merged_into']}")
    if not vrel.get("version_groups_detail") and \
            not vrel.get("merged_documents"):
        lines.append("- 无版本组与别名合并")
    lines += ["", "## 检索入口", ""]
    idx = (state["retrieval"] or {}).get("index", {})
    lines.append(f"- 按概念 {len(idx.get('by_concept', {}))} 个、"
                 f"按标签 {len(idx.get('by_tag', {}))} 个、"
                 f"按来源 {len(idx.get('by_source', {}))} 个、"
                 f"按年份 {len(idx.get('by_year', {}))} 个、"
                 f"按批注类型 {len(idx.get('by_kind', {}))} 类；"
                 f"检索探针 {state['retrieval'].get('hit_count', 0)}/"
                 f"{state['retrieval'].get('probe_count', 0)} 命中")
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
    """Independently recompute contract completeness, evidence
    veracity, coverage counts, graph/card/answer integrity, status
    honesty and cross-artifact consistency from the delivered files."""
    case = load_case(case_path)
    result = _read_json(os.path.join(out_dir, "result.json"))
    problems = []

    def fail(msg, missing=None):
        problems.append(msg)
        if missing:
            print(f"MISSING: {missing}")

    if not isinstance(result, dict):
        print("MISSING: result.json")
        print("SELF_CHECK: FAIL")
        return 1
    if result.get("case_id") != case["case_id"]:
        fail(f"case_id mismatch: {result.get('case_id')}")
    contract = case["output_contract"]
    if set(result.get("output_contract_fields", [])) != set(contract):
        fail("output_contract_fields does not match the case contract")
    named_unfilled = set(result.get("unfilled_contract_fields", []))
    actual_none = set()
    for field in contract:
        if field not in result:
            fail(f"contract field absent: {field}", f"contract field {field}")
        elif result[field] is None:
            actual_none.add(field)
    if named_unfilled != actual_none:
        fail(f"unfilled list inconsistent: named={sorted(named_unfilled)} "
             f"actual_null={sorted(actual_none)}")
    triads = result.get("triads", []) or []
    triad_ids = [t.get("triad_id") for t in triads]
    if len(set(triad_ids)) != len(triad_ids):
        fail("duplicate triad_id values")
    triad_by_id = {t.get("triad_id"): t for t in triads}
    for t in triads:
        tid = t.get("triad_id")
        if t.get("verdict") not in VERDICTS:
            fail(f"{tid}: verdict not closed", f"{tid} closed verdict")
        if not norm_ws(t.get("conclusion") or ""):
            fail(f"{tid}: empty conclusion", f"{tid} conclusion")
        if not norm_ws(t.get("claim") or ""):
            fail(f"{tid}: empty claim", f"{tid} claim")
        ev = t.get("evidence", {}) or {}
        status = ev.get("anchor_status")
        if status not in ("verified", "reanchored", "contested",
                          "ambiguous", "unverified"):
            fail(f"{tid}: unknown anchor_status {status}")
        sentence = norm_ws(ev.get("sentence") or "")
        quote = norm_ws(ev.get("quote") or "")
        if status in ("verified", "reanchored"):
            if not sentence:
                fail(f"{tid}: anchored but no sentence")
            elif not quote:
                fail(f"{tid}: anchored but no quote")
            elif quote not in sentence and overlap(quote, sentence) < 0.6:
                fail(f"{tid}: evidence quote not supported by its sentence")
        if status == "contested" and not sentence:
            fail(f"{tid}: contested but no sentence")
        page, year = ev.get("page"), ev.get("year")
        if page is not None and not (type(page) is int and page >= 1):
            fail(f"{tid}: page is not a positive int: {page!r}")
        if year is not None and not (type(year) is int and 1900 <= year <= 2100):
            fail(f"{tid}: year out of range: {year!r}")
        if t.get("duplicate_count") != len(t.get("locators") or []) or \
                not t.get("locators"):
            fail(f"{tid}: duplicate_count/locators inconsistent")
    annotations = result.get("annotations", []) or []
    ann_ids = [a.get("annotation_id") for a in annotations]
    if len(set(ann_ids)) != len(ann_ids):
        fail("duplicate annotation_id values")
    if set(ann_ids) != {t.get("annotation_id") for t in triads} or \
            len(ann_ids) != len(triads):
        fail(f"annotation/triad coverage mismatch: "
             f"annotations={len(ann_ids)} triads={len(triads)}",
             "annotation without triad")
    coverage = result.get("coverage", {}) or {}
    recomputed = {
        "annotations_total": len(annotations),
        "triads_total": len(triads),
        "anchored": sum(1 for t in triads if t["evidence"]["anchor_status"]
                        in ("verified", "reanchored")),
        "contested": sum(1 for t in triads
                         if t["evidence"]["anchor_status"] == "contested"),
        "unlocated_closed": sum(1 for t in triads
                                if t["verdict"] == "无法定位-已结案"),
        "ambiguous": sum(1 for t in triads
                         if t["evidence"]["anchor_status"] == "ambiguous"),
        "every_triad_has_conclusion": all(t["conclusion"] for t in triads),
        "pending_bucket": 0,
    }
    for k, v in recomputed.items():
        if k in coverage and coverage[k] != v:
            fail(f"coverage[{k}]={coverage[k]} != recomputed {v}")
    graph = result.get("concept_graph", {}) or {}
    node_names = [n.get("concept") for n in graph.get("nodes", [])]
    if len(set(node_names)) != len(node_names):
        fail("duplicate concept nodes")
    node_set = set(node_names)
    for e in graph.get("edges", []):
        if not norm_ws(e.get("basis") or ""):
            fail(f"graph edge without basis: {e}", "graph edge basis")
        if e.get("source") not in node_set or e.get("target") not in node_set:
            fail(f"graph edge endpoint not a node: {e}")
        if e.get("triad_ref") is not None and e["triad_ref"] not in triad_by_id:
            fail(f"graph edge triad_ref unknown: {e}")
    for kc in result.get("knowledge_cards", []) or []:
        if node_set and kc.get("concept") not in node_set:
            fail(f"knowledge card concept not in graph: {kc.get('concept')}")
        if not norm_ws(kc.get("conclusion") or ""):
            fail(f"knowledge card without conclusion: {kc.get('concept')}")
        for ref in kc.get("evidence_triads", []) or []:
            if ref not in triad_by_id:
                fail(f"knowledge card evidence triad unknown: {ref}")
    for c in result.get("recall_cards", []) or []:
        cid = c.get("card_id")
        ref = triad_by_id.get(c.get("triad_ref"))
        if ref is None:
            fail(f"recall card {cid}: triad_ref unknown")
            continue
        if not str(ref.get("verdict", "")).startswith("采纳"):
            fail(f"recall card {cid}: built from a non-adopted triad")
        if not norm_ws(c.get("front_question") or ""):
            fail(f"recall card {cid}: empty front_question")
        if "____" not in (c.get("front_cloze") or ""):
            fail(f"recall card {cid}: front_cloze has no blank")
        if not c.get("cloze_answer") or \
                c["cloze_answer"] not in (c.get("back_claim") or ""):
            fail(f"recall card {cid}: cloze_answer not in back_claim")
        if not c.get("back_claim") or \
                c.get("review_intervals_days") != [1, 3, 7, 16, 35]:
            fail(f"recall card incomplete: {cid}",
                 f"recall card {cid} back/schedule")
        if not (c.get("back_evidence") or {}).get("locator"):
            fail(f"recall card {cid}: back_evidence without locator")
    answers = result.get("case_questions", []) or []
    if len(answers) != len(case["questions"]):
        fail(f"case answer count {len(answers)} != questions "
             f"{len(case['questions'])}")
    qids = [a.get("qid") for a in answers]
    if len(set(qids)) != len(qids):
        fail("duplicate case question qid values")
    for a in answers:
        if a.get("status") not in ("answered", "partial", "unanswerable"):
            fail(f"case question unresolved: {a.get('qid')}",
                 f"case question {a.get('qid')} status")
        if not norm_ws(a.get("answer") or ""):
            fail(f"case question {a.get('qid')}: empty answer")
        for cit in a.get("citations", []) or []:
            if cit.get("triad_id") not in triad_by_id:
                fail(f"case question {a.get('qid')}: citation triad unknown")
        if a.get("status") == "unanswerable" and a.get("citations"):
            fail(f"case question {a.get('qid')}: unanswerable but cited")
    if result.get("status") == "成功" and (
            named_unfilled or result.get("failures_and_recovery") or not triads):
        fail("status 成功 claimed despite unfilled fields, failures or zero triads")
    # retrieval index and version detail must reference real records
    rindex = (result.get("retrieval_test") or {}).get("index") or {}
    for group, mapping in rindex.items():
        for key, refs in (mapping or {}).items():
            for ref in refs or []:
                if ref not in triad_by_id:
                    fail(f"retrieval index {group}[{key}] ref unknown: {ref}")
    vrel = result.get("version_and_alias_relations") or {}
    for g in vrel.get("version_groups_detail", []) or []:
        member_ids = {m.get("doc_id") for m in g.get("members", [])}
        if g.get("current_version") is not None and \
                g["current_version"] not in member_ids:
            fail(f"version group {g.get('stem')}: current_version "
                 f"{g['current_version']} not a member")
    for kc in result.get("knowledge_cards", []) or []:
        for ref in kc.get("conflict_triads", []) or []:
            if ref not in triad_by_id:
                fail(f"knowledge card conflict triad unknown: {ref}")
    # cross-artifact consistency: tampering with a side file must fail
    def _load_artifact(name):
        path = os.path.join(out_dir, name)
        if not os.path.exists(path):
            fail(f"artifact absent: {name}", f"artifact {name}")
            return None
        return _read_json(path)
    tj = _load_artifact("triads.json")
    if isinstance(tj, dict):
        file_triads = tj.get("triads", [])
        sig = lambda ts: [(t.get("triad_id"), t.get("verdict"),
                           t.get("conclusion"),
                           (t.get("evidence") or {}).get("sentence"),
                           (t.get("evidence") or {}).get("quote")) for t in ts]
        if sig(file_triads) != sig(triads):
            fail("triads.json inconsistent with result.json triads")
    gj = _load_artifact("concept-graph.json")
    if isinstance(gj, dict) and (gj.get("node_count") != graph.get("node_count")
                                 or gj.get("edge_count") != graph.get("edge_count")):
        fail("concept-graph.json counts inconsistent with result.json")
    for name, key, expected in (
            ("recall-cards.json", "cards", len(result.get("recall_cards", []) or [])),
            ("knowledge-cards.json", "cards", len(result.get("knowledge_cards", []) or [])),
            ("annotations.json", "annotations", len(annotations)),
            ("case-questions.json", "questions", len(answers))):
        art = _load_artifact(name)
        if isinstance(art, dict) and len(art.get(key, []) or []) != expected:
            fail(f"{name} count inconsistent with result.json")
    _load_artifact("operation-log.json")
    for name in ("digest.md", "concept-graph.md"):
        path = os.path.join(out_dir, name)
        if not os.path.exists(path):
            fail(f"artifact absent: {name}", f"artifact {name}")
        else:
            with open(path, encoding="utf-8") as fh:
                content = fh.read()
            if not content.strip():
                fail(f"artifact empty: {name}")
            elif name == "digest.md" and case["case_id"] not in content:
                fail("digest.md does not carry the case_id")
    if problems:
        print(f"SELF_CHECK: FAIL problems={len(problems)}")
        for pr in problems:
            print(f"  - {pr}")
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
        good = _existing_good_result(out_dir)
        if good is not None:
            print(f"GUARD: preserving existing good result in {out_dir}; "
                  f"shell not written over it")
            return verify(out_dir, case_path)
        case = load_case(case_path)
        state = _shell_state(case, [{"file": work, "stage": "build",
                                     "error": "state.json missing",
                                     "recovery": "shell result written; run run-case"}])
    else:
        state["case"] = load_case(case_path)
        _merge_agent_flat(work, state)
    try:
        result = assemble(state, out_dir)
    except Exception as exc:
        state = _shell_state(state["case"], [{
            "file": work, "stage": "build",
            "error": f"{type(exc).__name__}: {exc}",
            "recovery": "shell result written; run run-case"}])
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
