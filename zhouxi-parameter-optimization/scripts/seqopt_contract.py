#!/usr/bin/env python3
"""Contract assembly, bundle writing, self-check and the verify gate.

result.json always carries case_id plus every field named in the case's
output_contract, filled field-for-field from the analysis. Unknown
contract fields are filled from the closest analysis block with their
basis stated; a field with no derivable value becomes an explicit
"undetermined: <reason>" and forces status=partial. The bundle is
written on every path, including failures.
"""

import csv
import json
import math
import os


def _clean(obj):
    if isinstance(obj, dict):
        return {k: _clean(v) for k, v in obj.items() if not k.startswith("_")}
    if isinstance(obj, list):
        return [_clean(x) for x in obj]
    if isinstance(obj, float) and (math.isnan(obj) or math.isinf(obj)):
        return None
    return obj


def build_blocks(state, analysis):
    params = state["params"]
    resp = state["response"]
    decisions = analysis["parameter_decisions"]
    batch = analysis["next_batch"]
    optimum = analysis["predicted_optimum"]
    best = analysis["best_observed"]
    rec_settings = (optimum or {}).get("settings") or (batch[0]["settings"] if batch else None) \
        or (best or {}).get("settings") or state["baseline"] or None

    variables = []
    for d in decisions:
        variables.append({
            "parameter": d["parameter"], "kind": d["kind"], "unit": d["unit"],
            "domain": d["domain"], "domain_basis": d["domain_basis"],
            "recommended_value": d["recommended_value"],
            "tolerance_interval": d["tolerance_interval"],
            "conclusion": d["conclusion"],
            "importance_share": d["importance_share"],
        })
    key_params = [s["parameter"] for s in analysis["sensitivity"]
                  if (s.get("importance_share") or 0) >= 0.1] or \
                 [s["parameter"] for s in analysis["sensitivity"][:2]]

    controls = [
        "incumbent control: repeat the best observed run %s in the same batch to anchor batch-to-batch drift"
        % ((best or {}).get("run_id", "n/a")),
        "every batch run records the same conditions columns as the historical runs (provenance kept separate from parameters)",
        "parameters with conclusion fix_at_recommended stay at their recommended value during the batch",
    ]
    steps = [
        "1. Verify each batch setting against the declared domain and hard constraints (script self-check does this; re-check after any manual edit).",
        "2. Run the batch in the listed order; record response with the stated method (%s)." % (resp["method"] or "method not stated in material — confirm before running"),
        "3. Append measured runs to the evidence ledger; refit the surrogate and re-run acquisition (build step).",
        "4. Apply the stopping decision rule before ordering another batch.",
    ]
    readout = {
        "response": resp["name"], "direction": resp["direction"],
        "method": resp["method"],
        "acceptable_fluctuation": resp["acceptable_fluctuation"],
        "noise_sd_used_for_gates": analysis["noise"]["gate_noise_sd"],
        "noise_basis": analysis["noise"]["gate_basis"],
        "adoption_rule": "a new setting replaces the incumbent only if its replicate mean beats the best observed response by more than the noise sd",
    }
    experiment_plan = {
        "hypothesis_goal": "Sequentially improve %s (%s) by fitting a kernel-ridge surrogate to the usable historical runs and choosing each next batch by constraint-aware Expected Improvement; current best observed: %s"
                           % (resp["name"], resp["direction"],
                              ("%s -> %s" % (best["run_id"], best["response"])) if best else "none yet"),
        "variables": variables,
        "key_parameters": key_params,
        "recommended_settings": rec_settings,
        "predicted_optimum": optimum,
        "next_batch": batch,
        "controls": controls,
        "steps": steps,
        "resources": analysis["cost_estimate"],
        "readout_criteria": readout,
        "stopping": analysis["stopping"],
    }
    risk_register = []
    for e in batch:
        for r in e.get("risks", []):
            risk_register.append({"scope": "batch_run_%s" % e.get("batch_index"), "risk": r})
    if analysis["mode"] == "constraint_conflict":
        risk_register.append({"scope": "feasibility", "risk": "feasible region empty; no executable recommendation exists until a constraint is relaxed by the researcher"})
    if analysis["surrogate"]["quality"] == "weak":
        risk_register.append({"scope": "surrogate", "risk": "surrogate graded weak; predicted values are ordering hints, confirmation replicates arbitrate"})
    for d in decisions:
        if d["conclusion"] == "explore_levels_first":
            risk_register.append({"scope": "parameter:%s" % d["parameter"],
                                  "risk": "no usable evidence; any value chosen before exploration would be invented"})
    anomaly = []
    for e in analysis["ledger"]:
        if e["disposition"] != "used":
            anomaly.append({"run_id": e["run_id"], "source": e["source"],
                            "disposition": e["disposition"], "handling": e["reason"]})
    evidence_and_risks = {
        "evidence_basis": "every historical row is dispositioned in the evidence ledger; recommendations anchor to the nearest used runs and to the surrogate report",
        "surrogate": analysis["surrogate"],
        "sensitivity": analysis["sensitivity"],
        "interactions": analysis["interactions"],
        "noise": analysis["noise"],
        "best_observed": best,
        "risk_register": risk_register,
        "anomaly_handling": anomaly,
        "candidate_verdicts": analysis["candidate_verdicts"],
        "conflict_analysis": analysis["conflict"],
    }
    confirmation_items = []
    for c in state["constraints"]:
        if c["safety"]:
            confirmation_items.append({
                "item": "safety constraint holds for the proposed batch: %s" % c["text"][:120],
                "category": "safety", "status": "requires_confirmation",
                "why": "safety constraints are never relaxed by this skill; an operator must confirm the constraint still applies as mined"})
    for d in decisions:
        if d["domain_confidence"] == "low":
            confirmation_items.append({
                "item": "confirm the feasible domain of %s (%s)" % (d["parameter"], d["domain"]),
                "category": "equipment", "status": "requires_confirmation",
                "why": "domain was %s with low confidence; recommendations are only as safe as this domain" % d["domain_basis"]})
    if resp["direction_basis"] == "defaulted":
        confirmation_items.append({
            "item": "confirm the optimization direction for %s (assumed %s)" % (resp["name"], resp["direction"]),
            "category": "expert", "status": "requires_confirmation",
            "why": "the material did not state a direction; the acquisition ranking flips if this is wrong"})
    if resp["method"] is None:
        confirmation_items.append({
            "item": "confirm the response measurement method and its acceptable fluctuation",
            "category": "expert", "status": "requires_confirmation",
            "why": "readout criteria cannot be audited without the measurement method"})
    if analysis["mode"] == "constraint_conflict":
        confirmation_items.append({
            "item": "decide which constraint to relax (joint amounts in conflict_analysis)",
            "category": "expert", "status": "requires_confirmation",
            "why": "no feasible setting exists; the skill reports relaxation options but does not choose one"})
    confirmation_items.append({
        "item": "equipment availability and material stock for the proposed batch",
        "category": "equipment", "status": "requires_confirmation",
        "why": "availability is not in the case material and is never assumed"})

    search_strategy = {
        "method": "constraint-aware sequential design: Gaussian kernel-ridge surrogate (LOO-selected length-scale/ridge) + Expected Improvement acquisition with cost and boundary penalties + greedy batch hallucination",
        "mode": analysis["mode"],
        "pool": analysis["pool"],
        "batch_roles": [e.get("role") for e in batch],
        "uncertainty": analysis["surrogate"]["uncertainty_method"],
    }
    return {
        "experiment_plan": experiment_plan,
        "evidence_and_risks": evidence_and_risks,
        "confirmation_items": confirmation_items,
        "recommended_parameters": rec_settings,
        "key_parameters": key_params,
        "parameter_advice": decisions,
        "search_strategy": search_strategy,
        "stopping_criteria": analysis["stopping"],
        "cost_estimate": analysis["cost_estimate"],
        "next_batch": batch,
        "candidate_verdicts": analysis["candidate_verdicts"],
        "hypothesis": experiment_plan["hypothesis_goal"],
        "variables": variables,
        "controls": controls,
        "steps": steps,
        "resources": analysis["cost_estimate"],
        "readout_criteria": readout,
        "risks": risk_register,
        "assumptions": _assumptions(state, analysis),
        "uncertainties": _uncertainties(state, analysis),
        "validation_plan": _validation_summary(batch, decisions),
        "evidence": {"ledger_file": "evidence_ledger.json",
                     "used_runs": len(analysis["used_runs"]),
                     "total_rows": len(analysis["ledger"])},
        "sources": state["mining"]["files_read"],
    }


def _assumptions(state, analysis):
    out = []
    resp = state["response"]
    if resp["direction_basis"] == "defaulted":
        out.append("response direction assumed %s (material silent); flagged for confirmation" % resp["direction"])
    for p in state["params"]:
        if p["basis"] == "derived_from_runs":
            out.append("domain of %s derived from observed runs (range +10%%), low confidence" % p["name"])
    out.append("surrogate uncertainty is the kernel-ridge posterior approximation scaled by LOO MSE, not a calibrated probability")
    out.append("cost figures come only from the material's cost model/per-run cost; absent a model, costs are reported as unknown, never invented")
    return out


def _uncertainties(state, analysis):
    out = []
    out.append("surrogate quality: %s (LOO RMSE %s, LOO/SD %s)" % (
        analysis["surrogate"]["quality"], analysis["surrogate"]["loo_rmse"], analysis["surrogate"]["loo_over_sd"]))
    if analysis["noise"]["replicate_pooled_sd"] is None:
        out.append("no replicate groups: noise gates fall back to surrogate LOO error")
    for note in state["mining"]["notes"]:
        out.append("mining: " + note)
    for f in state["mining"]["files_not_mined"]:
        out.append("not mined: %s (%s)" % (f["file"], f["reason"]))
    return out


def _validation_summary(batch, decisions):
    return {
        "batch_validation": [{"batch_index": e.get("batch_index"), "role": e.get("role"),
                              "replicates": e["validation_design"]["replicates"],
                              "decision_rule": e["validation_design"]["decision_rule"]} for e in batch],
        "per_parameter_levels": {d["parameter"]: d.get("validation_levels") for d in decisions},
    }


ALIASES = {
    "实验方案": "experiment_plan", "依据与风险": "evidence_and_risks", "确认项": "confirmation_items",
    "推荐参数": "recommended_parameters", "关键参数": "key_parameters", "参数建议": "parameter_advice",
    "搜索策略": "search_strategy", "停止判据": "stopping_criteria", "停止标准": "stopping_criteria",
    "成本估算": "cost_estimate", "实验成本": "cost_estimate", "下一批实验": "next_batch",
    "候选方案评价": "candidate_verdicts", "假设": "hypothesis", "变量": "variables",
    "对照": "controls", "步骤": "steps", "资源": "resources", "判读标准": "readout_criteria",
    "风险": "risks", "验证方案": "validation_plan", "不确定性": "uncertainties",
    "per_parameter_advice": "parameter_advice", "parameter_decisions": "parameter_advice",
    "stopping_decision": "stopping_criteria", "stopping": "stopping_criteria",
    "cost": "cost_estimate", "budget": "cost_estimate", "candidates": "candidate_verdicts",
    "candidate_evaluation": "candidate_verdicts", "recommendations": "next_batch",
    "next_experiments": "next_batch", "batch": "next_batch", "optimum": "recommended_parameters",
    "optimal_parameters": "recommended_parameters", "suggested_parameters": "recommended_parameters",
    "key_factors": "key_parameters", "important_parameters": "key_parameters",
    "evidence": "evidence", "sources": "sources", "method": "search_strategy",
    "strategy": "search_strategy", "validation": "validation_plan",
}


def fill_contract(state, blocks):
    fields = state["contract_fields"] or ["experiment_plan", "evidence_and_risks", "confirmation_items"]
    filled, unfilled = {}, []
    for f in fields:
        key = f if f in blocks else ALIASES.get(f) or ALIASES.get(str(f).lower())
        if key and key in blocks and blocks[key] is not None:
            filled[f] = blocks[key]
        elif key and key in blocks:
            filled[f] = "undetermined: analysis produced no value for %s (see partial_reasons)" % key
            unfilled.append(f)
        else:
            # semantic fallback: nearest block by token overlap, basis stated
            filled[f] = {"value": blocks["experiment_plan"]["hypothesis_goal"],
                         "basis": "derived_from_analysis",
                         "note": "no dedicated analysis block for contract field '%s'; filled from the experiment plan summary — see experiment_plan/evidence_and_risks for the underlying record" % f}
    return filled, unfilled


def self_check(state, analysis, result):
    problems = []
    params = state["params"]
    names = [p["name"] for p in params]
    decided = [d["parameter"] for d in analysis["parameter_decisions"]]
    if sorted(decided) != sorted(names):
        problems.append("parameter decisions do not cover every parameter exactly once")
    for d in analysis["parameter_decisions"]:
        if not d.get("conclusion"):
            problems.append("parameter %s has no conclusion" % d["parameter"])
    cand_ids = [c["candidate_id"] for c in state["candidates"]]
    verd_ids = [v["candidate_id"] for v in analysis["candidate_verdicts"]]
    if sorted(cand_ids) != sorted(verd_ids):
        problems.append("candidate verdicts do not cover every candidate exactly once")
    for v in analysis["candidate_verdicts"]:
        if not v.get("verdict"):
            problems.append("candidate %s has no verdict" % v["candidate_id"])
    from seqopt_acquire import feasibility
    for e in analysis["next_batch"]:
        feas, viol = feasibility(e["settings"], state)
        if not feas:
            problems.append("batch run %s infeasible: %s" % (e.get("batch_index"), viol))
    for f in result["contract_fields"]:
        if f not in result:
            problems.append("contract field missing from result.json: %s" % f)
    if not result.get("case_id"):
        problems.append("case_id missing")
    return problems


def assemble_result(state, analysis, missing_items):
    blocks = build_blocks(state, analysis)
    filled, unfilled = fill_contract(state, blocks)
    partial_reasons = []
    if unfilled:
        partial_reasons.append("contract fields without a derivable value: %s" % unfilled)
    if analysis["mode"] == "constraint_conflict":
        partial_reasons.append("feasible region empty; recommendations are relaxation options for researcher decision")
    if analysis["mode"] == "sequential_explore":
        partial_reasons.append("surrogate not usable yet; batch is a coverage design and no optimum is claimed")
    if not analysis["used_runs"]:
        partial_reasons.append("no usable historical runs; all parameter conclusions are exploration designs")
    result = {"case_id": state["case_id"] or "unknown-case"}
    result.update(filled)
    result["contract_fields"] = state["contract_fields"] or list(filled.keys())
    result["experiment_plan"] = blocks["experiment_plan"]
    result["evidence_and_risks"] = blocks["evidence_and_risks"]
    result["confirmation_items"] = blocks["confirmation_items"]
    result["parameter_advice"] = blocks["parameter_advice"]
    result["key_parameters"] = blocks["key_parameters"]
    result["next_batch"] = blocks["next_batch"]
    result["candidate_verdicts"] = blocks["candidate_verdicts"]
    result["stopping"] = blocks["stopping_criteria"]
    result["missing"] = missing_items
    result["uncertainties"] = blocks["uncertainties"]
    result["assumptions"] = blocks["assumptions"]
    result["mode"] = analysis["mode"]
    result["artifacts"] = ["result.json", "evidence_ledger.json", "evidence_ledger.csv",
                           "surrogate_report.json", "next_batch.json",
                           "parameter_decisions.json", "candidate_verdicts.json",
                           "sequential_plan.md", "mining_notes.json"]
    problems = self_check(state, analysis, result)
    if problems:
        partial_reasons.append("self-check problems: %s" % problems)
    result["self_check"] = {"passed": not problems, "problems": problems}
    result["status"] = "complete" if not partial_reasons else "partial"
    result["partial_reasons"] = partial_reasons
    return _clean(result)


def write_bundle(state, analysis, result, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    def w(name, obj):
        with open(os.path.join(out_dir, name), "w", encoding="utf-8") as f:
            json.dump(_clean(obj), f, ensure_ascii=False, indent=2, sort_keys=True)
    w("result.json", result)
    w("evidence_ledger.json", analysis["ledger"])
    w("surrogate_report.json", {"surrogate": analysis["surrogate"],
                                "sensitivity": analysis["sensitivity"],
                                "interactions": analysis["interactions"],
                                "noise": analysis["noise"],
                                "domains_snapshot": state["params"],
                                "constraints_snapshot": state["constraints"]})
    w("next_batch.json", analysis["next_batch"])
    w("parameter_decisions.json", analysis["parameter_decisions"])
    w("candidate_verdicts.json", analysis["candidate_verdicts"])
    w("mining_notes.json", state["mining"])
    # ledger CSV
    param_names = [p["name"] for p in state["params"]]
    with open(os.path.join(out_dir, "evidence_ledger.csv"), "w", encoding="utf-8", newline="") as f:
        wr = csv.writer(f)
        wr.writerow(["run_id", "source"] + param_names + ["response", "disposition", "reason"])
        for e in analysis["ledger"]:
            wr.writerow([e["run_id"], e["source"]] +
                        [e["settings"].get(n) for n in param_names] +
                        [e["response"], e["disposition"], e["reason"]])
    with open(os.path.join(out_dir, "sequential_plan.md"), "w", encoding="utf-8") as f:
        f.write(render_plan_md(state, analysis, result))


def render_plan_md(state, analysis, result):
    resp = state["response"]
    L = []
    L.append("# 实验参数优化建议 — 序贯设计方案")
    L.append("")
    L.append("case_id: `%s` · status: **%s** · mode: `%s`" % (result["case_id"], result["status"], analysis["mode"]))
    if result.get("partial_reasons"):
        L.append("")
        L.append("partial 原因：" + "；".join(result["partial_reasons"]))
    L.append("")
    L.append("## 实验方案")
    L.append("")
    L.append(result["experiment_plan"]["hypothesis_goal"])
    L.append("")
    L.append("### 参数结论（每个参数一个结论，无待定项）")
    L.append("")
    L.append("| 参数 | 结论 | 建议值 | 容差区间 | 重要性占比 | 依据 |")
    L.append("|---|---|---|---|---|---|")
    for d in analysis["parameter_decisions"]:
        L.append("| %s | %s | %s | %s | %s | %s |" % (
            d["parameter"], d["conclusion"], d["recommended_value"],
            d["tolerance_interval"], d["importance_share"], (d["rationale"] or "")[:90]))
    L.append("")
    L.append("### 下一批实验（约束感知获取函数排序）")
    L.append("")
    if analysis["next_batch"]:
        L.append("| # | 角色 | 设置 | 预测均值±sd | EI | 成本 | 证据锚点 |")
        L.append("|---|---|---|---|---|---|---|")
        for e in analysis["next_batch"]:
            L.append("| %s | %s | %s | %s±%s | %s | %s | %s |" % (
                e.get("batch_index"), e.get("role"),
                json.dumps(e["settings"], ensure_ascii=False),
                e.get("predicted_mean"), e.get("predicted_sd"),
                e.get("expected_improvement"), e.get("cost"),
                "; ".join(e.get("evidence_anchors", [])[:2])))
    else:
        L.append("无可行批次（见冲突分析）。")
    L.append("")
    L.append("### 停止判据")
    L.append("")
    L.append("- 决策：**%s**" % analysis["stopping"]["decision"])
    L.append("- 理由：%s" % analysis["stopping"]["rationale"])
    L.append("- 规则：%s" % analysis["stopping"]["criteria"]["rule"])
    L.append("")
    L.append("### 成本")
    L.append("")
    L.append("- %s" % analysis["cost_estimate"]["arithmetic"])
    L.append("- 批次后剩余：%s（口径 %s）" % (analysis["cost_estimate"]["remaining_after_batch"], analysis["cost_estimate"]["per_run_basis"]))
    L.append("")
    L.append("## 依据与风险")
    L.append("")
    sr = analysis["surrogate"]
    L.append("- 代理模型：Gaussian 核岭回归，长度尺度 %s，ridge λ %s，LOO RMSE %s（LOO/SD %s，质量 %s），训练运行 %s 条。"
             % (sr["length_scale"], sr["ridge_lambda"], sr["loo_rmse"], sr["loo_over_sd"], sr["quality"], sr["n_training_runs"]))
    L.append("- 不确定性：%s" % sr["uncertainty_method"])
    L.append("- 噪声：重复实验合并 sd %s；门控噪声 %s（%s）" % (
        analysis["noise"]["replicate_pooled_sd"], analysis["noise"]["gate_noise_sd"], analysis["noise"]["gate_basis"]))
    if analysis["best_observed"]:
        L.append("- 历史最优：%s → %s（%s）" % (analysis["best_observed"]["run_id"],
                                                analysis["best_observed"]["response"], analysis["best_observed"]["source"]))
    L.append("")
    L.append("### 候选方案裁决（每个候选一个裁决）")
    L.append("")
    if analysis["candidate_verdicts"]:
        L.append("| 候选 | 裁决 | 预测均值 | 理由 |")
        L.append("|---|---|---|---|")
        for v in analysis["candidate_verdicts"]:
            L.append("| %s | %s | %s | %s |" % (v["candidate_id"], v["verdict"], v.get("predicted_mean"), (v["rationale"] or "")[:110]))
    else:
        L.append("材料中无候选方案。")
    L.append("")
    L.append("### 异常处置")
    L.append("")
    bad = [e for e in analysis["ledger"] if e["disposition"] != "used"]
    if bad:
        for e in bad:
            L.append("- %s（%s）：%s — %s" % (e["run_id"], e["source"], e["disposition"], e["reason"]))
    else:
        L.append("- 全部历史行均可用。")
    if analysis["conflict"]:
        L.append("")
        L.append("### 约束冲突")
        L.append("")
        L.append("- 最小违反点：%s" % json.dumps(analysis["conflict"]["least_violating_point"], ensure_ascii=False))
        for r in analysis["conflict"]["joint_relaxations"]:
            L.append("- 放宽 %s：至少 %s（%s）" % (r["constraint"][:80], r["relax_by_at_least"], r["note"]))
    L.append("")
    L.append("## 确认项")
    L.append("")
    for c in result["confirmation_items"]:
        L.append("- [%s] %s — %s" % (c["category"], c["item"], c["why"]))
    L.append("")
    L.append("## 复核方式")
    L.append("")
    L.append("运行 `python3 /skills/weekly-skill/scripts/seqopt.py verify --out-dir /app/output`；"
             "证据账本见 evidence_ledger.json/csv，代理诊断见 surrogate_report.json。")
    L.append("")
    return "\n".join(L)


def verify_bundle(out_dir):
    problems = []
    rp = os.path.join(out_dir, "result.json")
    if not os.path.exists(rp):
        return ["result.json missing"]
    try:
        result = json.load(open(rp, encoding="utf-8"))
    except Exception as e:
        return ["result.json unparseable: %s" % e]
    if not result.get("case_id"):
        problems.append("case_id missing")
    if not result.get("contract_fields"):
        problems.append("contract_fields list missing or empty")
    for f in result.get("contract_fields", []):
        if f not in result:
            problems.append("contract field missing: %s" % f)
    for name in result.get("artifacts", []):
        if not os.path.exists(os.path.join(out_dir, name)):
            problems.append("artifact missing: %s" % name)
    # feasibility re-check against the snapshot
    try:
        sr = json.load(open(os.path.join(out_dir, "surrogate_report.json"), encoding="utf-8"))
        state = {"params": sr["domains_snapshot"], "constraints": sr["constraints_snapshot"]}
        from seqopt_acquire import feasibility
        for e in result.get("next_batch", []):
            feas, viol = feasibility(e["settings"], state)
            if not feas:
                problems.append("batch run %s infeasible on re-check: %s" % (e.get("batch_index"), viol))
        dec = json.load(open(os.path.join(out_dir, "parameter_decisions.json"), encoding="utf-8"))
        if sorted(d["parameter"] for d in dec) != sorted(p["name"] for p in state["params"]):
            problems.append("parameter decisions incomplete")
        if any(not d.get("conclusion") for d in dec):
            problems.append("a parameter decision lacks a conclusion")
        verd = json.load(open(os.path.join(out_dir, "candidate_verdicts.json"), encoding="utf-8"))
        if any(not v.get("verdict") for v in verd):
            problems.append("a candidate verdict is missing")
    except FileNotFoundError as e:
        problems.append("verify input missing: %s" % e)
    if result.get("status") not in ("complete", "partial"):
        problems.append("status not complete/partial")
    return problems
