"""contract.py — result.json assembly + independent verification.

Assembles the canonical payload from pipeline products, fills every
field of the case output_contract by semantic alias matching
(English + Chinese field names), and reports honestly: a field that
cannot be filled from real products stays null, is named in
`unfilled_fields`, and downgrades the status to partial. Nothing is
fabricated to fill a field.

verify() recomputes the PRISMA conservation equations and the
kappa/agreement counts from the ledger independently of the values
stored in flow.json, so a hand-edited count is caught.
"""
import json

from eligibility import cohens_kappa

# canonical payload key -> contract field aliases (lowercased)
ALIASES = {
    "synthesis": ["synthesis", "review", "review_conclusion", "conclusion",
                  "conclusions", "research_product", "findings",
                  "evidence_synthesis", "synthesis_results",
                  "综述", "综述结论", "研究产物", "综合结论", "结论", "研究结果",
                  "证据综合", "综合分析", "综述结果"],
    "evidence_matrix": ["evidence_matrix", "evidence", "evidence_table",
                        "extraction_table", "included_studies", "studies",
                        "characteristics", "study_characteristics",
                        "证据矩阵", "证据表", "证据", "纳入研究", "纳入文献",
                        "研究特征", "特征表", "纳入研究特征", "文献特征"],
    "uncertainty": ["uncertainty", "uncertainties", "limitations", "gaps",
                    "不确定性", "局限", "研究空白", "空白"],
    "screening_ledger": ["screening_ledger", "screening", "screening_record",
                         "screening_records", "screening_results",
                         "筛选记录", "筛选", "纳排记录", "文献筛选记录",
                         "文献筛选", "筛选结果", "纳排结果"],
    "flow": ["flow", "flow_counts", "prisma", "prisma_flow", "counts",
             "prisma_flowchart",
             "流程计数", "prisma流程", "筛选流程", "计数", "prisma流程图",
             "流程图"],
    "search_strategy": ["search_strategy", "search", "searches", "检索式",
                        "检索策略", "检索", "检索方案"],
    "protocol": ["protocol", "criteria", "eligibility", "eligibility_criteria",
                 "纳排标准", "纳入标准", "排除标准", "方案", "研究方案",
                 "判定标准", "纳排准则"],
    "quality_appraisal": ["quality_appraisal", "appraisal", "quality",
                          "quality_assessment",
                          "risk_of_bias", "rob", "质量评价", "偏倚评估", "质量",
                          "质量评估", "偏倚风险"],
    "conflicts": ["conflicts", "conflict_matrix", "冲突证据", "冲突"],
    "agreement": ["agreement", "kappa", "inter_rater", "一致性", "筛选一致性"],
    "included_ids": ["included_ids", "included", "纳入集", "纳入清单"],
    "excluded_ids": ["excluded_ids", "excluded", "排除清单"],
    "status": ["status", "状态"],
    "sources": ["sources", "来源", "数据来源"],
    "change_record": ["change_record", "changes", "audit_trail", "变更记录", "审计"],
    "outcome_syntheses": ["outcome_syntheses", "effect_summary",
                          "effects_summary", "effect_synthesis",
                          "outcome_synthesis", "heterogeneity",
                          "效应汇总", "效应量汇总", "效应综合", "结局汇总",
                          "异质性", "异质性分析", "效应量", "合并效应"],
}


def _norm(name):
    return str(name).strip().lower().replace(" ", "_").replace("-", "_")


def contract_fields(case):
    """Extract output_contract field names from the case, if declared."""
    if not isinstance(case, dict):
        return []
    oc = []
    for key in ("output_contract", "outputContract", "output_fields",
                "required_fields", "contract_fields"):
        if case.get(key):
            oc = case[key]
            break
    fields = []
    if isinstance(oc, dict):
        fields = list(oc.keys())
    elif isinstance(oc, list):
        for item in oc:
            if isinstance(item, str):
                fields.append(item)
            elif isinstance(item, dict):
                name = (item.get("name") or item.get("field") or item.get("key")
                        or item.get("field_name") or item.get("label")
                        or item.get("title"))
                if name:
                    fields.append(str(name))
    return fields


def case_id_of(case, task_text=""):
    if isinstance(case, dict):
        for k in ("case_id", "caseId", "caseID", "id", "uid", "编号"):
            if case.get(k):
                return str(case[k])
    return "unknown-case"


def build_payload(products):
    """Canonical payload from pipeline products (all real, derived)."""
    ledger = products["ledger"]
    included = [e["record_id"] for e in ledger if e.get("final_verdict") == "include"]
    excluded = [e["record_id"] for e in ledger if e.get("final_verdict") == "exclude"]
    uncertainty = {
        "conflicts": products["conflicts"],
        "research_gaps": products["gaps"],
        "indeterminable": products["indeterminable"],
        "seed_recall_audit": products["seed_audit"],
        "concept_block_coverage": products["coverage"],
        "not_retrieved": [e["record_id"] for e in ledger
                          if e.get("final_stage") == "not_retrieved"],
        "limits": products["limits"],
    }
    synthesis_text = products["synthesis_text"]
    payload = {
        "case_id": products["case_id"],
        "status": products["status"],
        "synthesis": synthesis_text,
        "outcome_syntheses": products["outcome_syntheses"],
        "claims": products["claims"],
        "evidence_matrix": products["extractions"],
        "uncertainty": uncertainty,
        "screening_ledger": ledger,
        "flow": products["flow"],
        "search_strategy": products["search_strategy"],
        "protocol": products["protocol"],
        "quality_appraisal": products["appraisals"],
        "conflicts": products["conflicts"],
        "agreement": products["agreement"],
        "included_ids": included,
        "excluded_ids": excluded,
        "sources": products["sources"],
        "change_record": products["change_record"],
        "dedup_clusters": products["clusters"],
        "adjudication_queue": products["queue"],
    }
    return payload


def _alias_key_for(field, alias_to_key):
    """Exact alias match, else longest-alias substring fallback.

    Contract field names vary ("质量评估结果", "文献筛选记录表",
    "PRISMA流程图"); exact matching alone left such fields null.
    The fallback requires the alias to appear inside the field name
    (CJK aliases of >=2 chars, Latin aliases of >=5 chars so short
    tokens like "rob" cannot match inside unrelated words).
    """
    norm = _norm(field)
    if norm in alias_to_key:
        return alias_to_key[norm]
    best = None
    for alias, key in alias_to_key.items():
        if alias not in norm:
            continue
        is_cjk = any("\u4e00" <= ch <= "\u9fff" for ch in alias)
        if is_cjk and len(alias) < 2:
            continue
        if not is_cjk and len(alias) < 5:
            continue
        if best is None or len(alias) > len(best[0]):
            best = (alias, key)
    return best[1] if best else None


def fill_contract(payload, fields):
    """Fill contract fields from payload by alias; return (result, unfilled)."""
    result = dict(payload)
    alias_to_key = {}
    for key, aliases in ALIASES.items():
        for a in aliases:
            alias_to_key[_norm(a)] = key
    unfilled = []
    for field in fields:
        if _norm(field) in {_norm(k) for k in result}:
            continue
        key = _alias_key_for(field, alias_to_key)
        if key and key in payload and payload[key] not in (None, "", []):
            result[field] = payload[key]
        elif key and key in payload:
            result[field] = payload[key]
            if payload[key] in (None, ""):
                unfilled.append(field)
        else:
            result[field] = None
            unfilled.append(field)
    return result, unfilled


def verify(products, result, fields):
    """Independent recomputation. Returns (ok, problems list)."""
    problems = []
    ledger = products["ledger"]
    flow = products["flow"]
    # conservation recomputed from the ledger alone
    screened = len(ledger)
    p1x = sum(1 for e in ledger if e["pass1_verdict"] == "exclude")
    nr = sum(1 for e in ledger if e.get("final_stage") == "not_retrieved")
    p2x = sum(1 for e in ledger if e.get("final_stage") == "pass2")
    inc = sum(1 for e in ledger if e.get("final_verdict") == "include")
    expected = {
        "screened": screened,
        "pass1_excluded": p1x,
        "sought_full_text": screened - p1x,
        "not_retrieved": nr,
        "assessed_full_text": screened - p1x - nr,
        "pass2_excluded": p2x,
        "included": inc,
    }
    for k, v in expected.items():
        if flow.get(k) != v:
            problems.append(f"flow.{k} stored {flow.get(k)} != recomputed {v}")
    reasons = {}
    for e in ledger:
        if e.get("final_verdict") == "exclude":
            reasons[e["primary_reason"]] = reasons.get(e["primary_reason"], 0) + 1
    if reasons != flow.get("exclusion_reasons"):
        problems.append("exclusion_reasons do not match ledger recomputation")
    # every screened record concluded exactly once
    for e in ledger:
        if e.get("final_verdict") not in ("include", "exclude"):
            problems.append(f"{e['record_id']}: no concluded final verdict")
        if e.get("final_verdict") == "exclude" and not e.get("primary_reason"):
            problems.append(f"{e['record_id']}: excluded without a primary reason")
    # kappa recomputed
    pairs = [(e["screener_a"]["decision"], e["screener_b"]["decision"]) for e in ledger]
    k = cohens_kappa(pairs)
    if products["agreement"].get("cohens_kappa") != k:
        problems.append(f"kappa stored {products['agreement'].get('cohens_kappa')} != recomputed {k}")
    # extraction completeness: included set == extraction rows, anchors present
    ext_ids = {r["record_id"] for r in products["extractions"]}
    inc_ids = {e["record_id"] for e in ledger if e.get("final_verdict") == "include"}
    if ext_ids != inc_ids:
        problems.append(f"extraction rows {sorted(ext_ids)} != included set {sorted(inc_ids)}")
    for r in products["extractions"]:
        for f in ("design", "effect_direction"):
            if not r.get(f):
                problems.append(f"{r['record_id']}: extraction field '{f}' blank")
    # claims anchored
    for c in products["claims"]:
        if not c.get("evidence"):
            problems.append(f"claim for {c.get('outcome')} has no evidence ids")
    # contract completeness
    if result.get("case_id") != products["case_id"]:
        problems.append("result.json case_id mismatch")
    for f in fields:
        if f not in result:
            problems.append(f"contract field '{f}' missing from result.json")
    # result-internal cross-checks: the stored lists must agree with
    # the ledger they claim to summarize (a hand-edited included_ids
    # or flow equation must not pass)
    if sorted(result.get("included_ids") or []) != sorted(inc_ids):
        problems.append("result included_ids do not match ledger included set")
    exc_ids = {e["record_id"] for e in ledger if e.get("final_verdict") == "exclude"}
    if sorted(result.get("excluded_ids") or []) != sorted(exc_ids):
        problems.append("result excluded_ids do not match ledger excluded set")
    eq = (result.get("flow") or {}).get("equations") or {}
    if eq and not all(eq.values()):
        problems.append("result flow conservation equations do not all balance")
    recheck = (result.get("flow") or {}).get("conservation_recheck") or {}
    for eq_name, vals in recheck.items():
        if vals.get("lhs") != vals.get("rhs") or not vals.get("balanced"):
            problems.append(f"conservation recheck unbalanced: {eq_name} "
                            f"lhs={vals.get('lhs')} rhs={vals.get('rhs')}")
    unfilled = set(result.get("unfilled_fields") or [])
    for f in fields:
        if result.get(f) in (None, "") and f not in unfilled:
            problems.append(f"contract field '{f}' is null but not named "
                            f"in unfilled_fields")
    if unfilled and result.get("status") == "completed":
        problems.append("status is completed but unfilled_fields is non-empty")
    return (not problems), problems


def partial_result(case_id, fields, reason, products_so_far=None):
    """Contract-complete honest partial result for failure paths."""
    payload = {
        "case_id": case_id,
        "status": "partial",
        "synthesis": ("Partial result: the pipeline stopped before a "
                      "defensible synthesis could be produced. "
                      f"Reason: {reason}"),
        "evidence_matrix": [],
        "uncertainty": {"limits": [reason],
                        "indeterminable": ["all downstream products"]},
        "screening_ledger": [],
        "flow": {},
        "search_strategy": {},
        "protocol": {},
        "quality_appraisal": [],
        "conflicts": [],
        "agreement": {},
        "included_ids": [],
        "excluded_ids": [],
        "sources": [],
        "change_record": [{"event": "partial_fallback", "reason": reason}],
    }
    if products_so_far:
        for k, v in products_so_far.items():
            if v not in (None, "", []):
                payload[k] = v
    result, unfilled = fill_contract(payload, fields)
    result["unfilled_fields"] = unfilled
    result["status"] = "partial"
    return result


def write_json(path, obj):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=2, sort_keys=False)
        fh.write("\n")
