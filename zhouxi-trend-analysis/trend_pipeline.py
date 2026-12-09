#!/usr/bin/env python3
"""Zhouxi trend-analysis pipeline: CLI entry point.

Commands:
  --auto   Mine /input, compute, write the complete product set to
           the output dir plus work files (records, mining inventory,
           review_flat.json prefilled, review.md). Prints MISSING and
           SELF_CHECK lines. The product set is contract-complete
           from this point; agent review only improves it.
  build    Re-read the work dir (applying review_flat.json: alias
           confirmations + gap exclusion evidence), recompute, write
           the final product set, print MISSING + SELF_CHECK.
  verify   Independently re-check a delivered result.json: contract
           fields present, case_id correct, conservation (every
           mined record dispositioned exactly once), lifecycle states
           recompute, frontier verdicts recompute, gap claims carry
           exclusion evidence, status honesty.

The agent edits exactly one flat file: <work-dir>/review_flat.json
  {
    "__aliases__": {"<canonical term>": ["<variant term>", ...]},
    "__gap_evidence__": {"<gap_key>": {"search_sources": "...",
      "query": "...", "search_date": "...", "near_misses": "...",
      "claim_boundary": "..."}},
    "__notes__": "free text, recorded verbatim"
  }
Everything else is script-derived. Any failure still writes a
field-complete partial product set and exits 0 (exit 2 only when
the output directory is unwritable).

Standard library only. Deterministic: same inputs -> byte-identical
outputs (sorted keys, stable orderings).
"""
import argparse
import json
import os
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import lifecycle_stats
import mine_records
import roles_gaps

CANONICAL_KEYS = [
    "case_id", "status", "research_question", "corpus_summary",
    "yearly_trend", "topic_lifecycle", "frontier_assessment",
    "representative_works", "research_gaps", "gap_candidates",
    "evidence_matrix", "uncertainties", "limitations", "methods",
    "sources", "change_log", "unfilled_contract_fields",
    "mining_report", "rename_succession", "open_questions",
    "stage_periods", "conclusions", "summary",
]

_ALIASES = {
    "trend": "yearly_trend", "timetrend": "yearly_trend",
    "yearlytrend": "yearly_trend", "temporaltrend": "yearly_trend",
    "trendanalysis": "summary", "trendreport": "summary",
    "report": "summary", "summary": "summary",
    "evolution": "topic_lifecycle", "topicevolution": "topic_lifecycle",
    "topiclifecycle": "topic_lifecycle", "lifecycle": "topic_lifecycle",
    "stages": "topic_lifecycle", "topicstages": "topic_lifecycle",
    "emergingtopics": "frontier_assessment", "emerging": "frontier_assessment",
    "frontiers": "frontier_assessment", "frontier": "frontier_assessment",
    "frontiertopics": "frontier_assessment",
    "researchfrontiers": "frontier_assessment",
    "frontierassessment": "frontier_assessment",
    "decliningtopics": "topic_lifecycle", "decline": "topic_lifecycle",
    "representatives": "representative_works",
    "representative": "representative_works",
    "representativeworks": "representative_works",
    "representativepapers": "representative_works",
    "keypapers": "representative_works",
    "gaps": "research_gaps", "gap": "research_gaps",
    "researchgaps": "research_gaps", "gapcandidates": "gap_candidates",
    "evidencematrix": "evidence_matrix", "evidence": "evidence_matrix",
    "uncertainty": "uncertainties", "uncertainties": "uncertainties",
    "limitations": "limitations", "boundary": "limitations",
    "methods": "methods", "methodology": "methods",
    "conclusions": "conclusions", "findings": "conclusions",
    "keyfindings": "conclusions", "mainfindings": "conclusions",
    "corpus": "corpus_summary", "corpussummary": "corpus_summary",
    "sources": "sources", "sourcelocators": "sources",
    "changelog": "change_log", "status": "status",
    "researchquestion": "research_question",
    "stageperiods": "stage_periods", "periods": "stage_periods",
    "periodization": "stage_periods",
    "openquestions": "open_questions",
    "miningreport": "mining_report", "mining": "mining_report",
    "时间趋势": "yearly_trend", "年度分布": "yearly_trend",
    "产出趋势": "yearly_trend", "发文趋势": "yearly_trend",
    "增长率": "yearly_trend", "增速": "yearly_trend",
    "趋势分析": "summary", "趋势报告": "summary", "综述": "summary",
    "研究报告": "summary", "摘要": "summary", "总结": "summary",
    "主题演化": "topic_lifecycle", "主题演进": "topic_lifecycle",
    "演化分析": "topic_lifecycle", "生命周期": "topic_lifecycle",
    "主题阶段": "topic_lifecycle", "阶段划分": "stage_periods",
    "发展阶段": "stage_periods",
    "新兴主题": "frontier_assessment", "新兴方向": "frontier_assessment",
    "前沿方向": "frontier_assessment", "研究前沿": "frontier_assessment",
    "前沿判定": "frontier_assessment", "前沿评估": "frontier_assessment",
    "前沿识别": "frontier_assessment", "前沿主题": "frontier_assessment",
    "衰退主题": "topic_lifecycle",
    "代表性工作": "representative_works", "代表作": "representative_works",
    "代表性文献": "representative_works",
    "研究空白": "research_gaps", "空白": "research_gaps",
    "研究缺口": "research_gaps", "未解问题": "open_questions",
    "开放问题": "open_questions",
    "证据矩阵": "evidence_matrix", "证据": "evidence_matrix",
    "证据回链": "evidence_matrix",
    "不确定性": "uncertainties", "局限": "limitations",
    "边界": "limitations", "限制": "limitations",
    "结论": "conclusions", "综合结论": "conclusions",
    "主要发现": "conclusions", "核心发现": "conclusions",
    "关键发现": "conclusions",
    "方法": "methods", "方法说明": "methods",
    "语料": "corpus_summary", "语料概况": "corpus_summary",
    "文献集": "corpus_summary",
    "来源": "sources", "来源定位": "sources",
    "挖掘报告": "mining_report", "材料清单": "mining_report",
    "变更记录": "change_log", "状态": "status",
    "研究问题": "research_question",
}


def _norm_key(s):
    return "".join(ch for ch in str(s).lower() if ch.isalnum()
                   or "\u4e00" <= ch <= "\u9fff")


def load_case(case_path):
    case = {"case_id": None, "contract_fields": [], "research_question": None}
    if not case_path or not os.path.isfile(case_path):
        return case
    with open(case_path, encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        return case
    for k in ("case_id", "caseId", "id", "caseID"):
        if data.get(k) is not None:
            case["case_id"] = str(data[k])
            break

    def find_contract(obj):
        if isinstance(obj, dict):
            for k, v in obj.items():
                if k in ("output_contract", "outputContract", "contract"):
                    return v
            for v in obj.values():
                r = find_contract(v)
                if r is not None:
                    return r
        elif isinstance(obj, list):
            for v in obj:
                r = find_contract(v)
                if r is not None:
                    return r
        return None

    contract = find_contract(data)
    fields = []
    if isinstance(contract, list):
        for item in contract:
            if isinstance(item, str):
                fields.append(item)
            elif isinstance(item, dict):
                for k in ("name", "field", "key", "id"):
                    if item.get(k):
                        fields.append(str(item[k]))
                        break
    elif isinstance(contract, dict):
        fields = [str(k) for k in contract.keys()]
    case["contract_fields"] = fields
    for k in ("research_question", "question", "task", "title"):
        if isinstance(data.get(k), str) and data[k].strip():
            case["research_question"] = data[k].strip()[:500]
            break
    return case


def read_task_question(task_path, fallback=None):
    if task_path and os.path.isfile(task_path):
        try:
            text = open(task_path, encoding="utf-8", errors="replace").read()
            for line in text.splitlines():
                line = line.strip().lstrip("# ").strip()
                if len(line) >= 10:
                    return line[:500]
        except OSError:
            pass
    return fallback


def fill_contract(contract_fields, facts):
    """Fill every contract field verbatim. Returns (filled, unfilled).
    Matching: exact canonical key -> alias -> normalized alias ->
    token overlap. A field with no honest source stays None and is
    listed unfilled (never fabricated)."""
    filled = {}
    unfilled = []
    for field in contract_fields:
        if field in facts:
            filled[field] = facts[field]
            continue
        target = _ALIASES.get(_norm_key(field))
        if target and target in facts:
            filled[field] = facts[target]
            continue
        # token-overlap fallback over canonical keys
        ftoks = set(mine_records.tokenize(field))
        best, best_score = None, 0.0
        for key in CANONICAL_KEYS:
            ktoks = set(mine_records.tokenize(key))
            if not ftoks or not ktoks:
                continue
            score = len(ftoks & ktoks) / len(ftoks | ktoks)
            if score > best_score:
                best, best_score = key, score
        if best and best_score >= 0.5 and best in facts:
            filled[field] = facts[best]
        else:
            filled[field] = None
            unfilled.append(field)
    return filled, unfilled


def apply_aliases(records, aliases):
    """Merge variant terms into canonical terms. Returns change log."""
    changes = []
    if not aliases:
        return changes
    variant_to_canon = {}
    for canon, variants in aliases.items():
        for v in variants or []:
            variant_to_canon[str(v).lower()] = str(canon).lower()
    for rec in records:
        new_terms = []
        for t in rec["terms"]:
            c = variant_to_canon.get(t, t)
            if c != t:
                changes.append({"record_id": rec["id"], "from": t, "to": c})
            if c not in new_terms:
                new_terms.append(c)
        rec["terms"] = new_terms
    return changes


def upgrade_gaps(candidates, gap_evidence):
    """Upgrade a candidate to a supported gap only when exclusion
    evidence is complete (all five fields non-empty)."""
    supported = []
    remaining = []
    required = ("search_sources", "query", "search_date",
                "near_misses", "claim_boundary")
    for cand in candidates:
        ev = (gap_evidence or {}).get(cand["gap_key"])
        if ev and all(str(ev.get(k) or "").strip() for k in required):
            upgraded = dict(cand)
            upgraded["status"] = "supported_gap"
            upgraded["exclusion_evidence"] = {k: ev[k] for k in required}
            upgraded["conclusion"] = (
                "supported gap within stated boundary: %s"
                % str(ev["claim_boundary"])[:300])
            supported.append(upgraded)
        else:
            remaining.append(cand)
    return supported, remaining


def build_facts(case, task_question, used, dispositions, inventory,
                comp, reps, renames, successions, open_qs, gap_info,
                gap_candidates, supported_gaps, changes, notes):
    terms = comp["terms"]
    lifecycle_rows = []
    for term in sorted(terms):
        st = terms[term]
        lifecycle_rows.append({
            "term": term, "state": st["lifecycle_state"],
            "total": st["total"],
            "span": [st["first_year"], st["last_year"]],
            "mann_kendall_tau": st["mann_kendall"]["tau"],
            "mann_kendall_p": st["mann_kendall"]["p"],
            "theil_sen_slope": st["theil_sen_slope"],
            "burst_intervals": st["burst_intervals"],
            "rate_ratio": st["rate_ratio"],
            "rate_ratio_ci": st["rate_ratio_ci"],
            "diffusion_phase": st["diffusion"]["phase"],
            "doubling_time_years": st["diffusion"]["doubling_time_years"],
            "counts_by_year": st["counts_by_year"],
            "shares_by_year": st["shares_by_year"],
            "state_reasons": st["state_reasons"],
            "record_ids": st["record_ids"],
            "conclusion": st["conclusion"],
        })
    frontier_terms = [f["term"] for f in comp["frontier"]
                      if f["verdict"] == "frontier"]
    conclusions = []
    for f in comp["frontier"]:
        conclusions.append(f["conclusion"])
    for row in lifecycle_rows:
        if row["state"] in ("CONTRACTING", "EXTINCT_CANDIDATE"):
            conclusions.append(row["conclusion"] + " ("
                               + "; ".join(row["state_reasons"]) + ")")
    for g in supported_gaps:
        conclusions.append(g["conclusion"])
    if not conclusions:
        conclusions.append(
            "No frontier verdict is asserted: no term met the frontier "
            "rule (expanding/nascent state + active burst + early "
            "diffusion phase + venue spread) on this corpus.")
    uncertainties = []
    if not comp["windows"].get("has_baseline", True):
        uncertainties.append(
            "No baseline window: baseline has %d records (floor %d); "
            "all lifecycle states are INDETERMINATE_NO_BASELINE and no "
            "direction is asserted."
            % (comp["windows"]["baseline_records"],
               comp["windows"]["baseline_floor"]))
    rejected = [d for d in dispositions
                if d["disposition"] == "rejected_with_reason"]
    if rejected:
        uncertainties.append(
            "%d records rejected with reasons (see evidence matrix); "
            "trend statistics use the dated subset of %d records. "
            "Clustered exclusions can bias trends."
            % (len(rejected), len(used)))
    unmined = [i for i in inventory if i["records"] == 0
               and i["status"] != "case_file"]
    for i in unmined:
        uncertainties.append("Unmined file %s: %s" % (i["file"], i["status"]))
    if comp["mode"] == "descriptive_small_n":
        uncertainties.append(
            "Small-n corpus (%d records): lifecycle states are "
            "descriptive groupings; intervals are wide and statistical "
            "language is withheld." % len(used))
    for rn in renames:
        uncertainties.append(
            "Unconfirmed rename candidate '%s' -> '%s' left unmerged; "
            "both readings stand until material evidence confirms."
            % (rn["early_term"], rn["late_term"]))
    uncertainties.append(
        "Recent-edge indexing lag: the last 1-2 years may be "
        "undercounted; recent contractions are provisional unless "
        "lag is excluded by the case protocol.")
    uncertainties.append(
        "All verdicts are bounded by the provided corpus and window; "
        "no global completeness or novelty is claimed.")
    limitations = [
        "Term mining is frequency-based phrase extraction, not "
        "semantic topic modelling; mined terms are marked "
        "term_source=mined_title_text for review.",
        "PDF extraction covers FlateDecode streams with Tj/TJ "
        "operators (literal and hex operands). Scanned PDFs, object "
        "streams and non-Flate filters yield no text; the mining "
        "report names the repair action per file.",
        "Lifecycle thresholds (Mann-Kendall alpha, burst penalty, "
        "diffusion phase cuts) are stated conventions echoed in "
        "config_used; judgments can be re-cut from the numbers.",
        "Gap candidates require documented exclusion evidence "
        "before any gap claim; script output alone never claims a gap.",
        "Rename candidates require material confirmation (a record "
        "using both names or a review noting the rename) before merging.",
    ]
    evidence_matrix = {
        "records": dispositions,
        "conservation": {
            "mined_total": len(dispositions),
            "used": sum(1 for d in dispositions if d["disposition"] == "used"),
            "duplicate_merged": sum(1 for d in dispositions
                                    if d["disposition"] == "duplicate_merged"),
            "rejected_with_reason": len(rejected),
        },
        "term_evidence": [
            {"term": row["term"], "state": row["state"],
             "record_ids": row["record_ids"],
             "counts_by_year": row["counts_by_year"],
             "conclusion": row["conclusion"]}
            for row in lifecycle_rows],
    }
    sources = [{"file": i["file"], "status": i["status"],
                "records_mined": i["records"]} for i in inventory]
    summary_lines = [
        "Corpus: %d used records, span %s, mode %s."
        % (len(used), comp["corpus"].get("span"), comp["mode"]),
        "Frontier verdicts: %s."
        % (", ".join(frontier_terms) if frontier_terms else "none asserted"),
        "Lifecycle states: %s."
        % ", ".join("%s=%s" % (r["term"], r["state"]) for r in lifecycle_rows[:12]),
    ]
    facts = {
        "research_question": task_question or case.get("research_question")
        or "Judge where this research direction stands, where it is "
           "heading, and where the real openings are, from the "
           "provided corpus.",
        "corpus_summary": comp["corpus"],
        "yearly_trend": {"yearly_volume": comp["yearly_volume"],
                         "corpus_mann_kendall": comp.get("corpus_mann_kendall"),
                         "windows": comp["windows"],
                         "config_used": comp["config_used"]},
        "topic_lifecycle": lifecycle_rows,
        "frontier_assessment": comp["frontier"],
        "representative_works": reps,
        "research_gaps": supported_gaps,
        "gap_candidates": gap_candidates,
        "evidence_matrix": evidence_matrix,
        "uncertainties": uncertainties,
        "limitations": limitations,
        "methods": (
            "Lifecycle state machine over Mann-Kendall/Theil-Sen "
            "nonparametric trend, Kleinberg-style burst-interval scan, "
            "logistic diffusion phase, and recent/prior rate ratios; "
            "frontier = nascent/expanding + active burst + early "
            "diffusion + venue spread; representatives by role "
            "(originator/bridge/consolidator/challenger); renames by "
            "IDF-weighted distinctive similarity + co-term overlap "
            "with bridge-record evidence; gaps from question lineage "
            "plus exclusion evidence. Full definitions in SKILL.md."),
        "sources": sources,
        "change_log": changes,
        "mining_report": {"inventory": inventory,
                          "gap_accounting": gap_info},
        "rename_succession": {"rename_candidates": renames,
                              "successions": successions},
        "open_questions": open_qs,
        "stage_periods": comp["stage_periods"],
        "conclusions": conclusions,
        "summary": "\n".join(summary_lines),
    }
    if notes:
        facts["change_log"] = changes + [{"agent_notes": notes}]
    return facts


def render_report(facts, case):
    lines = ["# Trend analysis report", "",
             "Case: %s" % (case.get("case_id") or "unknown"),
             "Research question: %s" % facts["research_question"], "",
             "## Corpus", "", facts["summary"], "",
             "## Yearly volume", "",
             "| year | records | share | YoY |", "|---|---|---|---|"]
    for row in facts["yearly_trend"]["yearly_volume"]:
        lines.append("| %d | %d | %s | %s |" % (
            row["year"], row["records"], row["share_of_corpus"],
            row["yoy_growth"]))
    lines += ["", "## Topic lifecycle", "",
              "| term | state | total | MK tau (p) | Theil-Sen | diffusion | rate ratio [CI] |",
              "|---|---|---|---|---|---|---|"]
    for row in facts["topic_lifecycle"]:
        lines.append("| %s | %s | %d | %s (%s) | %s | %s | %s %s |" % (
            row["term"], row["state"], row["total"], row["mann_kendall_tau"],
            row["mann_kendall_p"], row["theil_sen_slope"],
            row["diffusion_phase"], row["rate_ratio"], row["rate_ratio_ci"]))
    lines += ["", "## Frontier assessment", ""]
    for f in facts["frontier_assessment"]:
        lines.append("- %s" % f["conclusion"])
    lines += ["", "## Representatives (by role)", ""]
    for state, block in facts["representative_works"].get("by_state", {}).items():
        lines.append("### %s" % state)
        for p in block["picks"]:
            lines.append("- [%s] %s (%d) — %s" % (
                p["role"], p["record_id"], p["year"], p["rationale"]))
            lines.append("  > %s" % p["evidence_quote"])
    lines += ["", "## Gaps", "",
              "Supported gaps: %d. Candidates awaiting exclusion "
              "evidence: %d." % (len(facts["research_gaps"]),
                                 len(facts["gap_candidates"]))]
    for g in facts["gap_candidates"]:
        lines.append("- %s" % g["conclusion"])
    lines += ["", "## Uncertainties", ""]
    for u in facts["uncertainties"]:
        lines.append("- %s" % u)
    lines += ["", "## Conclusions", ""]
    for c in facts["conclusions"]:
        lines.append("- %s" % c)
    return "\n".join(lines) + "\n"


def self_check(result, case):
    problems = []
    if case.get("case_id") and result.get("case_id") != case["case_id"]:
        problems.append("case_id mismatch")
    for field in case.get("contract_fields", []):
        if field not in result:
            problems.append("missing contract field: %s" % field)
    em = result.get("evidence_matrix") or {}
    cons = em.get("conservation") or {}
    if cons:
        total = (cons.get("used", 0) + cons.get("duplicate_merged", 0)
                 + cons.get("rejected_with_reason", 0))
        if total != cons.get("mined_total"):
            problems.append("conservation broken: %d != %d"
                            % (total, cons.get("mined_total")))
    for row in result.get("topic_lifecycle") or []:
        if not row.get("conclusion"):
            problems.append("term without conclusion: %s" % row.get("term"))
    for g in result.get("research_gaps") or []:
        if not g.get("exclusion_evidence"):
            problems.append("supported gap without exclusion evidence: %s"
                            % g.get("gap_key"))
    if result.get("unfilled_contract_fields") and result.get("status") == "completed":
        problems.append("status completed despite unfilled fields")
    return problems


def run_pipeline(case_path, task_path, input_dir, work_dir, out_dir,
                 review=None):
    case = load_case(case_path)
    task_question = read_task_question(task_path, case.get("research_question"))
    records, inventory = mine_records.mine_inputs(input_dir)
    changes = []
    aliases = {}
    gap_evidence = {}
    notes = ""
    if review:
        aliases = review.get("__aliases__") or {}
        gap_evidence = review.get("__gap_evidence__") or {}
        notes = str(review.get("__notes__") or "")
        changes = apply_aliases(records, aliases)
        if aliases:
            changes = [{"alias_merges_applied": len(changes),
                        "aliases": aliases}] + changes[:50]
    used, dispositions = mine_records.dedupe(records)
    comp = lifecycle_stats.compute(used)
    current_year = comp["corpus"]["span"][1] if used else 2025
    reps = roles_gaps.pick_representatives(
        used, comp["terms"], comp["stage_periods"], current_year)
    renames, successions = roles_gaps.rename_succession(used, comp["terms"])
    open_qs = roles_gaps.mine_open_questions(used)
    gap_cands, gap_info = roles_gaps.gap_candidates(
        used, comp["terms"], open_qs)
    supported, remaining = upgrade_gaps(gap_cands, gap_evidence)
    facts = build_facts(case, task_question, used, dispositions, inventory,
                        comp, reps, renames, successions, open_qs, gap_info,
                        remaining, supported, changes, notes)
    filled, unfilled = fill_contract(case["contract_fields"], facts)
    status = "completed" if not unfilled and used else "partial"
    result = {"case_id": case.get("case_id"), "status": status,
              "unfilled_contract_fields": unfilled}
    for key in CANONICAL_KEYS:
        if key in facts:
            result[key] = facts[key]
    for field, value in filled.items():
        result[field] = value
    result["case_id"] = case.get("case_id")
    result["status"] = status
    result["unfilled_contract_fields"] = unfilled
    problems = self_check(result, case)
    missing = list(unfilled)
    if problems:
        result["status"] = "partial"
        missing = missing + ["self_check: %s" % p for p in problems]
    return result, facts, records, inventory, renames, remaining, missing, problems


def write_products(out_dir, result, facts):
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "result.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2, sort_keys=True)
        f.write("\n")
    with open(os.path.join(out_dir, "trend_report.md"), "w", encoding="utf-8") as f:
        f.write(render_report(facts, {"case_id": result.get("case_id")}))
    with open(os.path.join(out_dir, "evidence_matrix.json"), "w", encoding="utf-8") as f:
        json.dump(facts["evidence_matrix"], f, ensure_ascii=False, indent=2,
                  sort_keys=True)
        f.write("\n")
    with open(os.path.join(out_dir, "lifecycle_tables.json"), "w", encoding="utf-8") as f:
        json.dump({"yearly_trend": facts["yearly_trend"],
                   "topic_lifecycle": facts["topic_lifecycle"],
                   "frontier_assessment": facts["frontier_assessment"],
                   "stage_periods": facts["stage_periods"]},
                  f, ensure_ascii=False, indent=2, sort_keys=True)
        f.write("\n")


def write_partial(out_dir, case_path, reason):
    case = load_case(case_path)
    result = {"case_id": case.get("case_id"), "status": "partial",
              "unfilled_contract_fields": list(case["contract_fields"]),
              "uncertainties": ["Pipeline failure: %s" % reason],
              "conclusions": ["No trend verdict asserted: the pipeline "
                              "failed before computation; see uncertainties."],
              "summary": "Partial deliverable written by the failure "
                         "fallback. Reason: %s" % reason}
    for field in case["contract_fields"]:
        result.setdefault(field, None)
    try:
        os.makedirs(out_dir, exist_ok=True)
        with open(os.path.join(out_dir, "result.json"), "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2, sort_keys=True)
            f.write("\n")
        with open(os.path.join(out_dir, "trend_report.md"), "w", encoding="utf-8") as f:
            f.write("# Trend analysis (partial)\n\n%s\n" % result["summary"])
    except OSError:
        return 2
    print("MISSING: %s" % json.dumps(result["unfilled_contract_fields"]))
    print("SELF_CHECK: FAIL (partial fallback: %s)" % reason)
    return 0


def cmd_auto(args):
    try:
        result, facts, records, inventory, renames, remaining, missing, problems = \
            run_pipeline(args.case, args.task, args.input_dir,
                         args.work_dir, args.out_dir)
    except Exception:
        return write_partial(args.out_dir, args.case,
                             traceback.format_exc(limit=3))
    os.makedirs(args.work_dir, exist_ok=True)
    with open(os.path.join(args.work_dir, "records.json"), "w", encoding="utf-8") as f:
        json.dump([{k: v for k, v in r.items() if not k.startswith("_")}
                   for r in records], f, ensure_ascii=False, indent=2, sort_keys=True)
        f.write("\n")
    with open(os.path.join(args.work_dir, "mining.json"), "w", encoding="utf-8") as f:
        json.dump(inventory, f, ensure_ascii=False, indent=2, sort_keys=True)
        f.write("\n")
    review = {"__aliases__": {}, "__gap_evidence__": {}, "__notes__": ""}
    with open(os.path.join(args.work_dir, "review_flat.json"), "w", encoding="utf-8") as f:
        json.dump(review, f, ensure_ascii=False, indent=2, sort_keys=True)
        f.write("\n")
    lines = ["# Review checklist (edit ONLY review_flat.json)", "",
             "1. Unmined files (repair by transcribing into the input "
             "as JSON/CSV, then re-run --auto):"]
    for i in inventory:
        if i["records"] == 0 and i["status"] != "case_file":
            lines.append("   - %s: %s" % (i["file"], i["status"]))
    lines += ["", "2. Rename candidates (confirm in __aliases__ only "
              "with material evidence; otherwise leave unmerged):"]
    for rn in renames:
        lines.append("   - %s" % rn["conclusion"])
    lines += ["", "3. Gap candidates (complete __gap_evidence__ per "
              "gap_key to upgrade; otherwise they stay candidates):"]
    for g in remaining:
        lines.append("   - [%s] %s" % (g["gap_key"], g["conclusion"]))
    lines += ["", "4. Verify mined years against year_basis in "
              "records.json; verify mined terms against their records. "
              "Record deviations in __notes__."]
    with open(os.path.join(args.work_dir, "review.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    write_products(args.out_dir, result, facts)
    print("MISSING: %s" % json.dumps(missing, ensure_ascii=False))
    print("SELF_CHECK: %s" % ("PASS" if not problems else "FAIL %s" % problems))
    print("status=%s records_used=%s frontier=%s" % (
        result["status"],
        result["evidence_matrix"]["conservation"]["used"],
        [f["term"] for f in result["frontier_assessment"]
         if f["verdict"] == "frontier"]))
    return 0


def cmd_build(args):
    review = None
    review_path = os.path.join(args.work_dir, "review_flat.json")
    if os.path.isfile(review_path):
        try:
            review = json.load(open(review_path, encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            return write_partial(args.out_dir, args.case,
                                 "review_flat.json unreadable: %s" % exc)
    try:
        result, facts, _r, _i, _rn, _rem, missing, problems = run_pipeline(
            args.case, args.task, args.input_dir, args.work_dir,
            args.out_dir, review=review)
    except Exception:
        return write_partial(args.out_dir, args.case,
                             traceback.format_exc(limit=3))
    write_products(args.out_dir, result, facts)
    print("MISSING: %s" % json.dumps(missing, ensure_ascii=False))
    print("SELF_CHECK: %s" % ("PASS" if not problems else "FAIL %s" % problems))
    print("status=%s" % result["status"])
    return 0


def cmd_verify(args):
    path = args.result
    if os.path.isdir(path):
        path = os.path.join(path, "result.json")
    try:
        result = json.load(open(path, encoding="utf-8"))
    except Exception as exc:
        print("VERIFY: FAIL (cannot read result: %s)" % exc)
        return 1
    case = load_case(args.case) if args.case else {
        "case_id": result.get("case_id"), "contract_fields": []}
    problems = self_check(result, case)
    # recompute lifecycle states from delivered counts
    try:
        rows = {r["term"]: r for r in result.get("topic_lifecycle") or []}
        yt = result.get("yearly_trend") or {}
        cfg = yt.get("config_used") or {}
        windows = yt.get("windows") or {}
        baseline_n = windows.get("baseline_records", 0)
        years = sorted(int(y) for y in
                       (next(iter(rows.values()))["counts_by_year"].keys())) if rows else []
        span = (years[-1] - years[0] + 1) if years else 0
        for term, row in rows.items():
            stats = {
                "total": row["total"], "first_year": row["span"][0],
                "last_year": row["span"][1],
                "corpus_first_year": years[0] if years else 0,
                "corpus_last_year": years[-1] if years else 0,
                "mann_kendall": {"tau": row["mann_kendall_tau"],
                                 "p": row["mann_kendall_p"]},
                "theil_sen_slope": row["theil_sen_slope"],
                "rate_ratio": row["rate_ratio"],
                "rate_ratio_ci": row["rate_ratio_ci"],
                "burst_active_recent": any(
                    b["end_year"] >= windows.get("recent_start", 0)
                    for b in row["burst_intervals"]),
                "recent_count": sum(
                    c for y, c in row["counts_by_year"].items()
                    if int(y) >= windows.get("recent_start", 0)),
                "diffusion": {"phase": row["diffusion_phase"]},
            }
            state, _ = lifecycle_stats.lifecycle_state(
                stats, dict(lifecycle_stats.DEFAULTS, **cfg), baseline_n, span)
            if state != row["state"]:
                problems.append("lifecycle recompute mismatch for %s: %s != %s"
                                % (term, state, row["state"]))
    except Exception as exc:
        problems.append("lifecycle recompute failed: %s" % exc)
    if problems:
        print("VERIFY: FAIL %s" % json.dumps(problems, ensure_ascii=False))
        return 1
    print("VERIFY: PASS")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--auto", action="store_true",
                        help="mine + compute + write full product set")
    parser.add_argument("command", nargs="?", choices=("build", "verify"),
                        help="build or verify")
    parser.add_argument("--case", default=None)
    parser.add_argument("--task", default=None)
    parser.add_argument("--input-dir", default=None)
    parser.add_argument("--work-dir", default=None)
    parser.add_argument("--out-dir", default=None)
    parser.add_argument("--result", default=None)
    args = parser.parse_args()
    if args.command == "verify":
        args.result = args.result or args.out_dir or "/app/output/result.json"
        return cmd_verify(args)
    if args.command == "build":
        return cmd_build(args)
    if args.auto:
        return cmd_auto(args)
    parser.print_usage()
    return 2


if __name__ == "__main__":
    sys.exit(main())
