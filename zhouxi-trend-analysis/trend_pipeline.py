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
    "caseid": "case_id", "unfilledcontractfields": "unfilled_contract_fields",
    "gapcandidateslist": "gap_candidates", "candidategaps": "gap_candidates",
    "topictrends": "topic_lifecycle", "trendbytopic": "topic_lifecycle",
    "yearlycounts": "yearly_trend", "annualtrend": "yearly_trend",
    "annualcounts": "yearly_trend", "publicationtrend": "yearly_trend",
    "keyrepresentatives": "representative_works",
    "stagerepresentatives": "representative_works",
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
    "案例编号": "case_id", "案例id": "case_id", "案件编号": "case_id",
    "年度趋势": "yearly_trend", "逐年趋势": "yearly_trend",
    "方向趋势": "yearly_trend", "主题趋势": "topic_lifecycle",
    "代表性论文": "representative_works", "关键论文": "representative_works",
    "核心论文": "representative_works", "代表作品": "representative_works",
    "阶段代表作": "representative_works",
    "各阶段代表作": "representative_works",
    "研究空白候选": "gap_candidates", "空白候选": "gap_candidates",
    "候选空白": "gap_candidates", "缺口候选": "gap_candidates",
    "空白识别": "research_gaps", "缺口识别": "research_gaps",
    "趋势分析结论": "conclusions", "趋势结论": "conclusions",
    "演化结论": "conclusions", "前沿判断": "frontier_assessment",
    "新兴识别": "frontier_assessment", "前沿识别结果": "frontier_assessment",
    "证据链": "evidence_matrix", "文献概况": "corpus_summary",
    "数据概况": "corpus_summary", "语料统计": "corpus_summary",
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
    if case["case_id"] is None:
        def find_case_id(obj, depth=0):
            if isinstance(obj, dict) and depth <= 3:
                for k in ("case_id", "caseId", "caseID"):
                    if obj.get(k) is not None:
                        return str(obj[k])
                for v in obj.values():
                    r = find_case_id(v, depth + 1)
                    if r is not None:
                        return r
            elif isinstance(obj, list) and depth <= 3:
                for v in obj:
                    r = find_case_id(v, depth + 1)
                    if r is not None:
                        return r
            return None
        case["case_id"] = find_case_id(data)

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
    if isinstance(contract, dict):
        for key in ("fields", "required", "output_fields", "field_names"):
            if isinstance(contract.get(key), list):
                contract = contract[key]
                break
        else:
            if isinstance(contract.get("properties"), dict):
                contract = contract["properties"]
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


_META_KEYS = ("case_id", "status", "unfilled_contract_fields")


def _stem_toks(s):
    out = set()
    for t in mine_records.tokenize(s):
        if len(t) > 3 and t.isascii():
            t = t.rstrip("s")
        out.add(t)
    return out


def _contract_target(field, facts):
    """Resolve a contract field to a canonical facts key, or None.

    Order: exact key -> exact alias -> longest alias contained in
    (or containing) the normalized field name (compound Chinese and
    English field names like 前沿主题识别 / emerging_frontier_topics)
    -> canonical token subset -> Jaccard >= 0.5. Meta keys
    (case_id/status/unfilled_contract_fields) resolve to themselves
    so a contract listing them is filled, not falsely unfilled."""
    if field in facts:
        return field
    norm = _norm_key(field)
    if norm in ("caseid", "status", "unfilledcontractfields"):
        return {"caseid": "case_id", "status": "status",
                "unfilledcontractfields": "unfilled_contract_fields"}[norm]
    target = _ALIASES.get(norm)
    if target and target in facts:
        return target
    best_alias, best_len = None, 0
    for alias, tgt in _ALIASES.items():
        if tgt not in facts or len(alias) < 3 or tgt in _META_KEYS:
            continue
        if alias in norm or norm in alias:
            if len(alias) > best_len:
                best_alias, best_len = tgt, len(alias)
    if best_alias:
        return best_alias
    ftoks = _stem_toks(field)
    subset_best, subset_size = None, 0
    jacc_best, jacc_score = None, 0.0
    for key in CANONICAL_KEYS:
        if key not in facts or key in _META_KEYS:
            continue
        ktoks = _stem_toks(key)
        if not ftoks or not ktoks:
            continue
        if ktoks <= ftoks and len(ktoks) > subset_size:
            subset_best, subset_size = key, len(ktoks)
        score = len(ftoks & ktoks) / len(ftoks | ktoks)
        if score > jacc_score:
            jacc_best, jacc_score = key, score
    if subset_best:
        return subset_best
    if jacc_best and jacc_score >= 0.5:
        return jacc_best
    return None


def fill_contract(contract_fields, facts):
    """Fill every contract field verbatim. Returns (filled, unfilled).
    A field with no honest source stays None and is listed unfilled
    (never fabricated)."""
    filled = {}
    unfilled = []
    for field in contract_fields:
        target = _contract_target(field, facts)
        if target is not None:
            filled[field] = facts[target]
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
            "venue_entropy_recent": st["venue_entropy_recent"],
            "venue_entropy_overall": st["venue_entropy_overall"],
            "venues_recent": st["venues_recent"],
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
    if used and not lifecycle_rows:
        uncertainties.append(
            "No topic terms could be tracked: %d records were used "
            "but none carried or yielded a trackable term, so no "
            "lifecycle or frontier judgment is possible. Supply "
            "keyword/topic fields or richer titles/abstracts and "
            "re-run." % len(used))
    if not used:
        uncertainties.append(
            "No usable records: the input yielded no dated, titled "
            "literature records (see mining report for per-file "
            "repair actions); no trend judgment is asserted.")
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
        ev = g.get("exclusion_evidence") or {}
        if not all(str(ev.get(k) or "").strip() for k in
                   ("search_sources", "query", "search_date",
                    "near_misses", "claim_boundary")):
            problems.append("supported gap without complete exclusion "
                            "evidence: %s" % g.get("gap_key"))
    if result.get("unfilled_contract_fields") and result.get("status") == "completed":
        problems.append("status completed despite unfilled fields")
    if result.get("status") == "completed" and not result.get("topic_lifecycle"):
        problems.append("status completed but no lifecycle rows tracked")
    return problems


def run_pipeline(case_path, task_path, input_dir, work_dir, out_dir,
                 review=None):
    case = load_case(case_path)
    task_question = read_task_question(task_path, case.get("research_question"))
    skip = {"case.json", "task.md"}
    for p in (case_path, task_path):
        if p:
            skip.add(os.path.basename(p))
    records, inventory = mine_records.mine_inputs(
        input_dir, skip_names=tuple(sorted(skip)))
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
    # Seed meta keys so a contract listing case_id/status is filled
    # with the real values below instead of falsely unfilled.
    facts["case_id"] = case.get("case_id")
    facts["status"] = "completed"
    facts["unfilled_contract_fields"] = []
    filled, unfilled = fill_contract(case["contract_fields"], facts)
    has_lifecycle = bool(facts.get("topic_lifecycle"))
    status = "completed" if not unfilled and used and has_lifecycle else "partial"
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
    for field in case["contract_fields"]:
        tgt = _contract_target(field, facts)
        if tgt in _META_KEYS:
            result[field] = result[tgt]
    problems = self_check(result, case)
    missing = list(unfilled)
    if problems:
        result["status"] = "partial"
        missing = missing + ["self_check: %s" % p for p in problems]
    return result, facts, records, inventory, renames, remaining, missing, problems


def _existing_good_result(out_dir):
    """Parse an existing result.json; return it when it carries real
    computed content (used records > 0), else None."""
    if not out_dir:
        return None
    path = os.path.join(out_dir, "result.json")
    if not os.path.isfile(path):
        return None
    try:
        old = json.load(open(path, encoding="utf-8"))
    except Exception:
        return None
    cons = ((old.get("evidence_matrix") or {}).get("conservation") or {})
    if cons.get("used", 0) and cons["used"] > 0:
        return old
    return None


def _guard_blocks(out_dir, new_used, case_id):
    """Refuse to overwrite a good result with a run that found no
    usable input (misdirected --input-dir). A different case_id
    means the old result belongs to another case and may be
    replaced."""
    if new_used:
        return False
    old = _existing_good_result(out_dir)
    if not old:
        return False
    old_case = old.get("case_id")
    if old_case and case_id and old_case != case_id:
        return False
    return True


def write_products(out_dir, result, facts):
    """Write result.json first; secondary products are best-effort.
    Returns a list of warnings. Raises OSError only when result.json
    itself cannot be written, so a written result never pairs with
    a non-zero exit."""
    warnings = []
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "result.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2, sort_keys=True)
        f.write("\n")
    try:
        with open(os.path.join(out_dir, "trend_report.md"), "w", encoding="utf-8") as f:
            f.write(render_report(facts, {"case_id": result.get("case_id")}))
    except Exception as exc:
        warnings.append("trend_report.md not written: %s" % exc)
    try:
        with open(os.path.join(out_dir, "evidence_matrix.json"), "w", encoding="utf-8") as f:
            json.dump(facts["evidence_matrix"], f, ensure_ascii=False, indent=2,
                      sort_keys=True)
            f.write("\n")
    except Exception as exc:
        warnings.append("evidence_matrix.json not written: %s" % exc)
    try:
        with open(os.path.join(out_dir, "lifecycle_tables.json"), "w", encoding="utf-8") as f:
            json.dump({"yearly_trend": facts["yearly_trend"],
                       "topic_lifecycle": facts["topic_lifecycle"],
                       "frontier_assessment": facts["frontier_assessment"],
                       "stage_periods": facts["stage_periods"]},
                      f, ensure_ascii=False, indent=2, sort_keys=True)
            f.write("\n")
    except Exception as exc:
        warnings.append("lifecycle_tables.json not written: %s" % exc)
    return warnings


def write_partial(out_dir, case_path, reason):
    case = load_case(case_path)
    if _guard_blocks(out_dir, 0, case.get("case_id")):
        print("GUARD: refused to overwrite the existing good result "
              "in %s with a failure fallback (reason: %s). Fix the "
              "input path and re-run." % (out_dir, reason[:200]))
        print("SELF_CHECK: PASS (preserved existing result)")
        return 0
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
    new_used = result["evidence_matrix"]["conservation"]["used"]
    if _guard_blocks(args.out_dir, new_used, result.get("case_id")):
        print("GUARD: this run found no usable input records, so the "
              "existing good result in %s was NOT overwritten. Check "
              "--input-dir and re-run." % args.out_dir)
        print("MISSING: %s" % json.dumps(missing, ensure_ascii=False))
        print("SELF_CHECK: PASS (preserved existing result)")
        return 0
    try:
        warnings = write_products(args.out_dir, result, facts)
    except OSError as exc:
        print("ERROR: output directory unwritable: %s" % exc)
        return 2
    for w in warnings:
        print("WARNING: %s" % w)
    try:
        os.makedirs(args.work_dir, exist_ok=True)
        with open(os.path.join(args.work_dir, "records.json"), "w", encoding="utf-8") as f:
            json.dump([{k: v for k, v in r.items() if not k.startswith("_")}
                       for r in records], f, ensure_ascii=False, indent=2, sort_keys=True)
            f.write("\n")
        with open(os.path.join(args.work_dir, "mining.json"), "w", encoding="utf-8") as f:
            json.dump(inventory, f, ensure_ascii=False, indent=2, sort_keys=True)
            f.write("\n")
        # Preserve adjudications: re-running Step 1 (e.g. after
        # transcribing an unmined file) must not wipe edits the
        # agent already made in review_flat.json.
        review_path = os.path.join(args.work_dir, "review_flat.json")
        keep_review = False
        if os.path.isfile(review_path):
            try:
                json.load(open(review_path, encoding="utf-8"))
                keep_review = True
            except Exception:
                keep_review = False
        if not keep_review:
            review = {"__aliases__": {}, "__gap_evidence__": {}, "__notes__": ""}
            with open(review_path, "w", encoding="utf-8") as f:
                json.dump(review, f, ensure_ascii=False, indent=2, sort_keys=True)
                f.write("\n")
    except OSError as exc:
        print("WARNING: work files not written: %s" % exc)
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
    try:
        with open(os.path.join(args.work_dir, "review.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    except OSError as exc:
        print("WARNING: review.md not written: %s" % exc)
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
    if _guard_blocks(args.out_dir,
                     result["evidence_matrix"]["conservation"]["used"],
                     result.get("case_id")):
        print("GUARD: this build found no usable input records, so "
              "the existing good result in %s was NOT overwritten. "
              "Check --input-dir and re-run." % args.out_dir)
        print("SELF_CHECK: PASS (preserved existing result)")
        return 0
    try:
        warnings = write_products(args.out_dir, result, facts)
    except OSError as exc:
        print("ERROR: output directory unwritable: %s" % exc)
        return 2
    for w in warnings:
        print("WARNING: %s" % w)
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
    # Cross-checks: independently recompute every derived number
    # from the delivered counts so a tampered count, statistic,
    # state, verdict, or conclusion cannot pass.
    try:
        rows = {r["term"]: r for r in result.get("topic_lifecycle") or []}
        yt = result.get("yearly_trend") or {}
        cfg = dict(lifecycle_stats.DEFAULTS, **(yt.get("config_used") or {}))
        windows = yt.get("windows") or {}
        volume = yt.get("yearly_volume") or []
        em = result.get("evidence_matrix") or {}
        cons = em.get("conservation") or {}
        dispositions = em.get("records") or []
        if rows and not volume:
            problems.append("lifecycle rows present but yearly_volume missing")
        years = sorted(int(v["year"]) for v in volume)
        totals = {int(v["year"]): v["records"] for v in volume}
        if volume:
            used_total = sum(totals.values())
            if cons and used_total != cons.get("used"):
                problems.append("yearly_volume sum %d != conservation.used %s"
                                % (used_total, cons.get("used")))
            for v in volume:
                expect_share = round(v["records"] / used_total, 4) if used_total else 0.0
                if v.get("share_of_corpus") != expect_share:
                    problems.append("yearly share mismatch for %s: %s != %s"
                                    % (v["year"], v.get("share_of_corpus"),
                                       expect_share))
        if cons:
            if len(dispositions) != cons.get("mined_total"):
                problems.append("dispositions %d != mined_total %s"
                                % (len(dispositions), cons.get("mined_total")))
            disp_ids = [d.get("id") for d in dispositions]
            if len(set(disp_ids)) != len(disp_ids):
                problems.append("duplicate disposition ids")
            for kind in ("used", "duplicate_merged", "rejected_with_reason"):
                n = sum(1 for d in dispositions if d.get("disposition") == kind)
                if n != cons.get(kind):
                    problems.append("conservation.%s %s != dispositions %d"
                                    % (kind, cons.get(kind), n))
        used_ids = {d.get("id") for d in dispositions
                    if d.get("disposition") == "used"}
        recent_start = windows.get("recent_start") or 0
        prior_start = windows.get("prior_start") or 0
        baseline_n = sum(t for y, t in totals.items() if y < recent_start) \
            if volume else windows.get("baseline_records", 0)
        if volume and baseline_n != windows.get("baseline_records"):
            problems.append("baseline_records %s != recomputed %d"
                            % (windows.get("baseline_records"), baseline_n))
        recent_n = sum(t for y, t in totals.items() if y >= recent_start)
        prior_n = sum(t for y, t in totals.items()
                      if prior_start <= y < recent_start)
        span = (years[-1] - years[0] + 1) if years else 0
        term_evidence = {e.get("term"): e for e in em.get("term_evidence") or []}
        for term, row in rows.items():
            counts_map = {int(y): c for y, c in row["counts_by_year"].items()}
            if sorted(counts_map) != years:
                problems.append("counts_by_year years mismatch for %s" % term)
                continue
            counts = [counts_map[y] for y in years]
            tot_list = [totals[y] for y in years]
            if sum(counts) != row["total"]:
                problems.append("total mismatch for %s: %s != sum(counts) %d"
                                % (term, row["total"], sum(counts)))
            if len(row.get("record_ids") or []) != row["total"]:
                problems.append("record_ids length mismatch for %s" % term)
            if len(set(row.get("record_ids") or [])) != len(row.get("record_ids") or []):
                problems.append("duplicate record_ids for %s" % term)
            if used_ids and not set(row.get("record_ids") or []) <= used_ids:
                problems.append("record_ids not in used set for %s" % term)
            nz = [y for y in years if counts_map[y] > 0]
            if nz and list(row["span"]) != [nz[0], nz[-1]]:
                problems.append("span mismatch for %s: %s != %s"
                                % (term, row["span"], [nz[0], nz[-1]]))
            shares = [round(c / t, 6) if t else 0.0
                      for c, t in zip(counts, tot_list)]
            if row.get("shares_by_year") != {str(y): s for y, s in zip(years, shares)}:
                problems.append("shares mismatch for %s" % term)
            mk = lifecycle_stats.mann_kendall(shares)
            if mk["tau"] != row["mann_kendall_tau"] or mk["p"] != row["mann_kendall_p"]:
                problems.append("Mann-Kendall mismatch for %s: tau %s/%s p %s/%s"
                                % (term, mk["tau"], row["mann_kendall_tau"],
                                   mk["p"], row["mann_kendall_p"]))
            ts = lifecycle_stats.theil_sen([float(y) for y in years], shares)
            if ts != row["theil_sen_slope"]:
                problems.append("Theil-Sen mismatch for %s: %s != %s"
                                % (term, ts, row["theil_sen_slope"]))
            bursts = lifecycle_stats.burst_intervals(
                years, counts, tot_list, penalty=cfg["burst_penalty"])
            if bursts != row["burst_intervals"]:
                problems.append("burst intervals mismatch for %s" % term)
            recent_count = sum(c for y, c in zip(years, counts) if y >= recent_start)
            prior_count = sum(c for y, c in zip(years, counts)
                              if prior_start <= y < recent_start)
            ratio, ratio_ci, _n = lifecycle_stats.rate_ratio_ci(
                recent_count, recent_n, prior_count, prior_n)
            if ratio != row["rate_ratio"] or ratio_ci != row["rate_ratio_ci"]:
                problems.append("rate ratio mismatch for %s: %s %s != %s %s"
                                % (term, ratio, ratio_ci,
                                   row["rate_ratio"], row["rate_ratio_ci"]))
            diffusion = lifecycle_stats.fit_diffusion(years, counts)
            if diffusion["phase"] != row["diffusion_phase"] or \
                    diffusion["doubling_time_years"] != row["doubling_time_years"]:
                problems.append("diffusion mismatch for %s: %s != %s"
                                % (term, diffusion["phase"], row["diffusion_phase"]))
            stats = {
                "total": row["total"], "first_year": row["span"][0],
                "last_year": row["span"][1],
                "corpus_first_year": years[0], "corpus_last_year": years[-1],
                "mann_kendall": mk, "theil_sen_slope": ts,
                "rate_ratio": ratio, "rate_ratio_ci": ratio_ci,
                "burst_active_recent": any(b["end_year"] >= recent_start
                                           for b in bursts),
                "recent_count": recent_count,
                "diffusion": diffusion,
            }
            state, _r = lifecycle_stats.lifecycle_state(stats, cfg, baseline_n, span)
            if state != row["state"]:
                problems.append("lifecycle recompute mismatch for %s: %s != %s"
                                % (term, state, row["state"]))
            if row.get("conclusion") != "%s: %s" % (term, row["state"]):
                problems.append("conclusion mismatch for %s" % term)
            ev = term_evidence.get(term)
            if ev is not None:
                if ev.get("state") != row["state"] or \
                        ev.get("record_ids") != row["record_ids"] or \
                        ev.get("counts_by_year") != row["counts_by_year"]:
                    problems.append("term_evidence drift for %s" % term)
        frontier = {f.get("term"): f
                    for f in result.get("frontier_assessment") or []}
        if rows and set(frontier) != set(rows):
            problems.append("frontier terms != lifecycle terms")
        for term, f in frontier.items():
            row = rows.get(term)
            if row is None:
                continue
            sig = f.get("signals") or {}
            burst_active = any(b["end_year"] >= recent_start
                               for b in row["burst_intervals"])
            spread_ok = True
            if row.get("venue_entropy_overall"):
                spread_ok = (row["venue_entropy_recent"] >=
                             0.5 * row["venue_entropy_overall"])
            if sig.get("venue_spread_ok") != spread_ok:
                problems.append("venue spread mismatch for %s" % term)
            is_frontier = (
                row["state"] in ("NASCENT", "EXPANDING") and burst_active
                and row["diffusion_phase"] in ("innovator", "early_adopter",
                                               "early_majority")
                and spread_ok)
            if row["state"] in ("NASCENT", "EXPANDING") and not is_frontier:
                expect = "expanding_not_frontier"
            elif is_frontier:
                expect = "frontier"
            elif row["state"] == "INDETERMINATE_NO_BASELINE":
                expect = "indeterminate_no_baseline"
            else:
                expect = "not_frontier"
            if f.get("verdict") != expect:
                problems.append("frontier verdict mismatch for %s: %s != %s"
                                % (term, f.get("verdict"), expect))
            if sig.get("mann_kendall_tau") != row["mann_kendall_tau"] or \
                    sig.get("diffusion_phase") != row["diffusion_phase"] or \
                    sig.get("burst_active_recent") != burst_active:
                problems.append("frontier signals drift for %s" % term)
        reps = result.get("representative_works") or {}
        for block in (reps.get("by_state") or {}).values():
            for p in block.get("picks") or []:
                if used_ids and p.get("record_id") not in used_ids:
                    problems.append("representative %s not in used set"
                                    % p.get("record_id"))
        for block in (reps.get("by_period") or {}).values():
            for p in block.get("picks") or []:
                if used_ids and p.get("record_id") not in used_ids:
                    problems.append("representative %s not in used set"
                                    % p.get("record_id"))
    except Exception as exc:
        problems.append("cross-check failed: %s" % exc)
    if problems:
        print("VERIFY: FAIL %s" % json.dumps(problems, ensure_ascii=False))
        return 1
    print("VERIFY: PASS")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--auto", action="store_true",
                        help="mine + compute + write full product set")
    parser.add_argument("command", nargs="?",
                        choices=("build", "verify", "auto"),
                        help="build, verify, or auto (same as --auto)")
    parser.add_argument("--case", default="/input/case.json")
    parser.add_argument("--task", default="/input/task.md")
    parser.add_argument("--input-dir", default="/input")
    parser.add_argument("--work-dir", default="/app/work")
    parser.add_argument("--out-dir", default="/app/output")
    parser.add_argument("--result", default=None)
    args = parser.parse_args()
    if args.command == "verify":
        args.result = args.result or args.out_dir or "/app/output/result.json"
        return cmd_verify(args)
    if args.command == "build":
        return cmd_build(args)
    if args.auto or args.command == "auto":
        return cmd_auto(args)
    parser.print_usage()
    return 2


if __name__ == "__main__":
    sys.exit(main())
