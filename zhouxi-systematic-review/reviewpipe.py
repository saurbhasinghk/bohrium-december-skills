#!/usr/bin/env python3
"""reviewpipe.py — eligibility-as-code systematic review pipeline.

One command runs the whole review and writes a complete,
contract-filled product set:

    python3 /skills/weekly-skill/reviewpipe.py --auto \
        --case /input/case.json --task /input/task.md \
        --input-dir /input --work-dir /app/work --out-dir /app/output

Pipeline: ingest -> dedup -> draft executable PEO protocol ->
dual independent screening (strict vs concept-expanded, Cohen's
kappa, disagreement queue with concluded provisional verdicts) ->
full-text predicate pass (not-retrieved concluded, never pending)
-> script extraction with anchors -> 8-item points-rubric appraisal
-> SWiM direction-harvest synthesis with conflict matrix and
per-outcome certainty -> seed-recall + concept-block audits ->
PRISMA conservation self-check -> result.json with case_id and
every output_contract field.

The agent edits exactly ONE flat file, /app/work/adjudication_flat.json:
record-id keys flip queue verdicts, the reserved "__protocol__" key
corrects the drafted standard, "__seeds__" declares known-relevant
seed ids. `build` re-runs the pipeline applying the flat file and
records every replaced decision in the audit trail. `verify`
recomputes conservation and kappa independently and fails on any
tampered count.

On any unexpected failure the pipeline still writes a
contract-complete partial result naming its limits — never an
empty or fabricated output.
"""
import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import records as records_mod
import eligibility
import evidence
import contract as contract_mod

FLAT_NAME = "adjudication_flat.json"


# ---------------------------------------------------------------- inputs

def load_case(path):
    if path and os.path.isfile(path):
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {"_raw": data}
    return {}


def load_task(path):
    if path and os.path.isfile(path):
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    return ""


def extract_question(case, task_text):
    for k in ("research_question", "review_question", "question",
              "研究问题", "task", "prompt", "topic", "theme", "review_topic",
              "research_topic", "综述问题", "研究主题", "主题"):
        v = case.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip()
        if isinstance(v, dict):
            for kk in ("research_question", "question", "研究问题", "topic"):
                vv = v.get(kk)
                if isinstance(vv, str) and vv.strip():
                    return vv.strip()
    for line in task_text.splitlines():
        line = line.strip().lstrip("#").strip()
        if ("?" in line or "？" in line) and len(line) > 8:
            return line
    for line in task_text.splitlines():
        line = line.strip().lstrip("#").strip()
        if len(line) > 12:
            return line
    return "research question not stated in provided materials"


def extract_seeds(case, task_text, flat):
    seeds = []
    for k in ("seed_ids", "known_relevant", "seeds", "种子文献"):
        v = case.get(k)
        if isinstance(v, list):
            seeds += [str(x) for x in v]
    m = re.search(r"seeds?\s*[:：]\s*([A-Za-z0-9_\-,，\s]+)", task_text or "")
    if m:
        seeds += [s.strip() for s in re.split(r"[,，\s]+", m.group(1)) if s.strip()]
    m = re.search(r"(?:种子文献|已知相关文献|种子)\s*[:：]?\s*"
                  r"([A-Za-z][A-Za-z0-9_\-]*(?:\s*[,，、]\s*[A-Za-z][A-Za-z0-9_\-]*)*)",
                  task_text or "")
    if m:
        seeds += [s.strip() for s in re.split(r"[,，、\s]+", m.group(1)) if s.strip()]
    seeds += [str(x) for x in (flat.get("__seeds__") or [])]
    return sorted(set(seeds))


# ---------------------------------------------------------------- flat file

def load_flat(work_dir):
    """Return (flat_dict, error_or_None).

    A malformed flat file must never be silently treated as "no
    adjudications": the error is surfaced in MISSING and the audit
    trail so the agent can fix the file instead of believing its
    flips were applied.
    """
    path = os.path.join(work_dir, FLAT_NAME)
    if os.path.isfile(path):
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict):
                return data, None
            return {}, "adjudication_flat.json is not a JSON object"
        except (OSError, json.JSONDecodeError) as exc:
            return {}, f"adjudication_flat.json unreadable: {exc}"
    return {}, None


def _flat_has_edits(flat, queue, ledger):
    """True when the flat file carries agent edits beyond the template."""
    if flat.get("__protocol__"):
        return True
    if flat.get("__seeds__"):
        return True
    by_id = {e["record_id"]: e for e in ledger}
    for key, value in flat.items():
        if key in ("__protocol__", "__seeds__", "_instructions"):
            continue
        if key in by_id and key in queue:
            if value != by_id[key]["pass1_verdict"]:
                return True
        else:
            return True  # flip for a non-queue record = agent edit
    return False


def write_flat_template(work_dir, queue, ledger):
    """Prefill the ONE agent-edited file with current queue verdicts."""
    by_id = {e["record_id"]: e for e in ledger}
    flat = {}
    for rid in queue:
        flat[rid] = by_id[rid]["pass1_verdict"]
    flat["__protocol__"] = {}
    flat["__seeds__"] = []
    flat["_instructions"] = (
        "Flip a queue verdict by changing its value to include/exclude. "
        "Correct the drafted standard inside __protocol__ (facet_keywords, "
        "facet_keywords_add, facet_keywords_remove, rules_remove, rules_add, "
        "year_min). Declare known-relevant seed ids in __seeds__. "
        "Then run the build command. Do not edit any other file.")
    contract_mod.write_json(os.path.join(work_dir, FLAT_NAME), flat)


def apply_flips(ledger, flat):
    """Apply agent flips to pass-1 verdicts before pass 2. Returns audit.

    Flip values are normalized (case/whitespace); flips naming an
    unknown record or carrying an invalid value are audited as
    ignored instead of vanishing silently.
    """
    audit = []
    known = {e["record_id"] for e in ledger}
    for key, value in flat.items():
        if key in ("__protocol__", "__seeds__", "_instructions"):
            continue
        norm = str(value).strip().lower() if value is not None else ""
        if key not in known:
            audit.append({"event": "flip_ignored_unknown_record",
                          "record_id": key, "value": value})
        elif norm not in ("include", "exclude"):
            audit.append({"event": "flip_ignored_invalid_value",
                          "record_id": key, "value": value})
    for entry in ledger:
        rid = entry["record_id"]
        raw = flat.get(rid)
        flip = str(raw).strip().lower() if raw is not None else None
        if flip not in ("include", "exclude"):
            continue
        if flip == entry["pass1_verdict"]:
            continue
        audit.append({
            "event": "adjudication_flip", "record_id": rid,
            "replaced_pass1_verdict": entry["pass1_verdict"],
            "replaced_reason": entry["pass1_reason"],
            "new_verdict": flip,
            "screeners": {"a": entry["screener_a"], "b": entry["screener_b"]},
        })
        entry["pass1_verdict"] = flip
        entry["pass1_reason"] = ("E-adjudicated-exclude" if flip == "exclude"
                                 else "I-adjudicated-include")
        entry["pass1_reason_text"] = "verdict set by agent adjudication in the flat file"
        entry["status"] = "adjudicated"
        entry["confidence"] = "adjudicated"
    return audit


# ---------------------------------------------------------------- synthesis text

def compose_synthesis_text(question, flow, outcome_syntheses, conflicts,
                           gaps, agreement, seed_audit):
    lines = []
    lines.append(f"# Systematic review synthesis")
    lines.append("")
    lines.append(f"Research question: {question}")
    lines.append("")
    lines.append(
        f"Flow: {flow['identified']} identified -> {flow['screened']} screened "
        f"-> {flow['sought_full_text']} sought -> {flow['assessed_full_text']} "
        f"assessed -> {flow['included']} included "
        f"({flow['not_retrieved']} not retrieved).")
    k = agreement.get("cohens_kappa")
    lines.append(
        f"Dual screening agreement: {agreement.get('agree')}/{agreement.get('n')} "
        f"records, Cohen's kappa = {k} ({agreement.get('kappa_interpretation')}).")
    lines.append(f"Seed recall: {seed_audit.get('seed_recall')}.")
    lines.append("")
    if not outcome_syntheses:
        lines.append("No study met the eligibility predicates; no synthesis "
                     "claim is supported. An empty included set with a "
                     "documented, reproducible screen is the result.")
    for o in outcome_syntheses:
        lines.append(f"## Outcome: {o['outcome']} (n={o['n_studies']}, "
                     f"certainty: {o['certainty']})")
        lines.append(o["statement"])
        lines.append(f"Certainty reasons: {'; '.join(o['certainty_reasons']) or 'none'}.")
        het = o.get("heterogeneity") or {}
        if het:
            lines.append(
                f"Heterogeneity: {het.get('level')} ({het.get('level_reason')}); "
                f"{het.get('direction_consistency')}; tier A/B CIs crossing "
                f"the null: {het.get('ci_crossing_null_tier_ab')}; total "
                f"sample size: {het.get('total_sample_size')}.")
            for key, r in (het.get("effect_ranges_by_measure") or {}).items():
                lines.append(
                    f"Effect range ({key}): {r['min']} to {r['max']} "
                    f"(median {r['median']}, n={r['n']}) — descriptive "
                    f"range of reported effects, not a pooled estimate.")
            if het.get("bias_concerns"):
                lines.append("Risk-of-bias concerns: "
                             + "; ".join(het["bias_concerns"]) + ".")
        for h in o["harvest"]:
            lines.append(
                f"- {h['record_id']} [{h['design']}, tier {h['tier']}]: "
                f"{h['direction']} ({h['favourable']}); effect as reported: "
                f"{'; '.join(h['effect_as_reported'])}")
            if h["anchor"]:
                lines.append(f"  anchor: \"{h['anchor'][:200]}\"")
        lines.append("")
    if conflicts:
        lines.append("## Conflicting evidence")
        for c in conflicts:
            if c.get("decreases_studies") or c.get("increases_studies"):
                lines.append(
                    f"- {c['outcome']}: decreases {c['decreases_studies']} vs "
                    f"increases {c['increases_studies']} — {c['status']}.")
            else:
                lines.append(
                    f"- {c['outcome']}: favourable {c['favourable_studies']} vs "
                    f"unfavourable {c['unfavourable_studies']} — {c['status']}.")
        lines.append("")
    if gaps:
        lines.append("## Research gaps and indeterminable points")
        for g in gaps:
            lines.append(f"- {g}")
    return "\n".join(lines) + "\n"


def search_strategy_product(protocol, ingest_report, kept, case=None):
    years = [r["year"] for r in kept if r["year"]]
    blocks = []
    intent = {
        "setting": "restrict to the review's population/setting facet",
        "exposure": "capture the intervention/exposure facet incl. synonyms",
        "outcome": "capture the outcome facet as measured, not as mentioned",
    }
    for facet in ("setting", "exposure", "outcome"):
        f = protocol["facets"][facet]
        blocks.append({
            "block": facet,
            "intent": intent[facet],
            "core_terms": f["core_terms"],
            "expanded_terms": f["expanded_terms"],
            "corroborated_in_corpus": f["corroborated_core_terms"],
            "boolean": "OR within block; blocks combined with AND at screening",
        })
    case = case or {}
    search_date = None
    for k in ("search_date", "searchDate", "检索日期", "search_dates"):
        if case.get(k):
            search_date = str(case[k])
            break
    return {
        "framework": protocol["framework"],
        "concept_blocks": blocks,
        "search_date": search_date or "not stated in provided materials",
        "databases": ("not stated; candidate corpus provided as files: "
                      + ", ".join(ingest_report["sources"])),
        "sources_as_provided": ingest_report["sources"],
        "corpus_year_bounds": ([min(years), max(years)] if years else "not stated"),
        "limits_from_rules": [r for r in protocol["rules"] if r["kind"] == "exclude"],
        "note": ("the case provides a fixed candidate corpus; live-database "
                 "coverage is out of scope for this run and is not claimed"),
    }


# ---------------------------------------------------------------- pipeline

def run_pipeline(args, apply_flat):
    os.makedirs(args.work_dir, exist_ok=True)
    os.makedirs(args.out_dir, exist_ok=True)
    case = load_case(args.case)
    task_text = load_task(args.task)
    case_id = contract_mod.case_id_of(case, task_text)
    fields = contract_mod.contract_fields(case)
    question = extract_question(case, task_text)
    flat, flat_error = load_flat(args.work_dir)
    if not apply_flat:
        overrides = {}
    else:
        overrides = flat.get("__protocol__") or {}

    change_record = []
    if apply_flat and flat_error:
        change_record.append({"event": "flat_file_unreadable",
                              "error": flat_error,
                              "note": "adjudications were NOT applied; fix "
                                      "adjudication_flat.json and re-run build"})
    recs, ingest_report = records_mod.ingest(args.input_dir, case)
    # Guard: never let a mis-pointed run silently overwrite a good
    # deliverable — empty/wrong input dir, a missing or wrong case
    # file, or a different case_id all refuse when a prior non-empty
    # result exists. With no prior result, the run proceeds and
    # writes an honest (possibly empty-corpus) result.
    prior_path = os.path.join(args.out_dir, "result.json")
    prior_identified = 0
    prior_case_id = None
    if os.path.isfile(prior_path):
        try:
            with open(prior_path, encoding="utf-8") as fh:
                prior = json.load(fh)
            prior_identified = (prior.get("flow") or {}).get("identified", 0) or 0
            prior_case_id = prior.get("case_id")
        except Exception:
            prior_identified = 0
    case_file_ok = bool(args.case and os.path.isfile(args.case))
    guard_reason = None
    if prior_identified > 0:
        if not os.path.isdir(args.input_dir):
            guard_reason = f"input-dir {args.input_dir} is not a directory"
        elif not recs:
            guard_reason = (f"input-dir {args.input_dir} yielded 0 records")
        elif not case_file_ok or case_id == "unknown-case":
            guard_reason = "case file missing or unreadable (case_id unknown)"
        elif prior_case_id and prior_case_id != case_id:
            guard_reason = (f"case_id {case_id} differs from prior result "
                            f"case_id {prior_case_id}")
    if guard_reason:
        print("MISSING: %s but a prior result with identified=%d exists; "
              "refusing to overwrite it. Re-run with the correct "
              "--case/--input-dir, or use a fresh --out-dir."
              % (guard_reason, prior_identified))
        print("SELF_CHECK: FAIL")
        return 1
    kept, clusters, dup_removed = records_mod.deduplicate(recs)
    protocol = eligibility.draft_protocol(question, task_text, kept, overrides)
    if protocol.get("override_audit"):
        change_record.append({"event": "protocol_overrides_applied",
                              "audit": protocol["override_audit"]})
    contract_mod.write_json(os.path.join(args.work_dir, "protocol_draft.json"),
                            protocol)

    ledger, agreement, queue = eligibility.pass1_screen(kept, protocol)
    low_conf = [e["record_id"] for e in ledger
                if e["confidence"] == "low" and e["record_id"] not in queue]
    queue = queue + low_conf
    if apply_flat:
        flip_audit = apply_flips(ledger, flat)
        change_record += flip_audit
    by_id = {r["id"]: r for r in kept}
    corpus_has_fulltext = any(eligibility._full_text_of(r) for r in kept)
    ledger = eligibility.pass2_screen(by_id, ledger, protocol,
                                      corpus_has_fulltext=corpus_has_fulltext)
    # Pass-2 setting-unverified records carry a provisional include:
    # they belong in the adjudication queue like every other
    # provisional verdict, so the agent can flip them in the flat file.
    for e in ledger:
        if (e.get("pass2") or {}).get("setting_unverified") \
                and e["record_id"] not in queue:
            queue.append(e["record_id"])
    flow = eligibility.flow_counts(ingest_report, dup_removed, ledger)

    extractions = [evidence.extract_study(by_id[e["record_id"]], protocol)
                   for e in ledger if e.get("final_verdict") == "include"]
    appraisals = [evidence.appraise_study(by_id[r["record_id"]], r)
                  for r in extractions]
    outcome_syntheses, conflicts, claims = evidence.synthesize(extractions, appraisals)
    gaps = evidence.research_gaps(protocol, extractions, ledger)
    seeds = extract_seeds(case, task_text, flat)
    seed_audit = evidence.seed_recall_audit(seeds, ledger, clusters)
    coverage = evidence.concept_block_coverage(protocol, extractions, by_id)
    indeterminable = []
    for e in ledger:
        if e.get("final_stage") == "not_retrieved":
            indeterminable.append(
                f"{e['record_id']}: eligibility on merits indeterminable "
                f"(full text not provided)")
        if e.get("encoding_damage"):
            indeterminable.append(
                f"{e['record_id']}: encoding damage in provided text; "
                f"facet evidence may be incomplete")
    for c in conflicts:
        indeterminable.append(
            f"outcome {c['outcome']}: direction conflict unexplained by "
            f"script checks; agent adjudication of anchors required")
    limits = [
        "screening predicates operate on provided title/abstract/full-text "
        "material only; live database searching is out of scope",
        "effect magnitudes are quoted as reported; no meta-analytic pooling "
        "is performed from text-mined values",
    ]
    if not extractions:
        limits.append("included set is empty under the current protocol")
    if not corpus_has_fulltext and kept:
        limits.append("no full-text material was provided for any record; "
                      "pass-2 eligibility was assessed at abstract level "
                      "and each ledger entry is labelled "
                      "assessment_level=abstract")
    if ingest_report.get("unreadable_files"):
        limits.append("input files that could not be decoded or parsed "
                      "were excluded from the corpus and are named in "
                      "ingest.unreadable_files: "
                      + ", ".join(ingest_report["unreadable_files"]))
    synthesis_text = compose_synthesis_text(question, flow, outcome_syntheses,
                                            conflicts, gaps, agreement, seed_audit)
    products = {
        "case_id": case_id, "status": "completed",
        "ledger": ledger, "flow": flow, "agreement": agreement,
        "extractions": extractions, "appraisals": appraisals,
        "outcome_syntheses": outcome_syntheses, "conflicts": conflicts,
        "claims": claims, "gaps": gaps, "indeterminable": indeterminable,
        "seed_audit": seed_audit, "coverage": coverage,
        "protocol": protocol,
        "search_strategy": search_strategy_product(protocol, ingest_report, kept, case),
        "synthesis_text": synthesis_text,
        "sources": ingest_report["sources"],
        "change_record": change_record, "clusters": clusters,
        "queue": queue, "limits": limits,
        "ingest": ingest_report,
    }
    payload = contract_mod.build_payload(products)
    result, unfilled = contract_mod.fill_contract(payload, fields)
    if unfilled:
        result["status"] = "partial"
        products["status"] = "partial"
    result["unfilled_fields"] = unfilled
    ok, problems = contract_mod.verify(products, result, fields)
    if not ok:
        result["status"] = "partial"
    result["self_check"] = {"pass": ok, "problems": problems}
    write_outputs(args, products, result)
    flat_preserved = False
    if not apply_flat:
        # --auto must not silently destroy agent adjudications: an
        # edited (or unparseable) flat file is preserved and named.
        if flat_error or _flat_has_edits(flat, queue, ledger):
            flat_preserved = True
        else:
            write_flat_template(args.work_dir, queue, ledger)
    write_review_md(args.work_dir, ledger, queue, protocol)
    missing = []
    if queue:
        missing.append("adjudication_queue:" + ",".join(queue))
    if unfilled:
        missing.append("unfilled_contract_fields:" + ",".join(unfilled))
    nr = [e["record_id"] for e in ledger if e.get("final_stage") == "not_retrieved"]
    if nr:
        missing.append("not_retrieved:" + ",".join(nr))
    if not seed_audit["all_seeds_retrieved"]:
        missing.append("seed_lost:" + ",".join(
            r["seed"] for r in seed_audit["seeds"] if r["status"] == "seed_lost"))
    if flat_error:
        missing.append("flat_file_unreadable: fix adjudication_flat.json "
                       "and re-run build (adjudications NOT applied)")
    elif flat_preserved:
        missing.append("flat_file_preserved: adjudication_flat.json has "
                       "edits that --auto did not apply; run build")
    if ingest_report.get("unreadable_files"):
        missing.append("unreadable_input_files:"
                       + ",".join(ingest_report["unreadable_files"]))
    narrow = [f for f, c in coverage.items() if c["flag"] != "ok"]
    if narrow:
        missing.append("concept_block_over_narrow:" + ",".join(narrow)
                       + " (correct vocabulary via __protocol__ if the "
                         "block should retrieve studies)")
    rejected = [a for a in (protocol.get("override_audit") or [])
                if str(a.get("change", "")).endswith("_rejected")]
    if rejected:
        missing.append("protocol_override_rejected:"
                       + ",".join(str(a.get("rejected")) for a in rejected)
                       + " (see change_record; fix __protocol__ and "
                         "re-run build)")
    if flow["screened"] > 0 and flow["included"] == 0:
        missing.append("empty_included_set: no record passed eligibility; "
                       "check protocol vocabulary/standards against the "
                       "records and correct via __protocol__, or confirm "
                       "the empty set is genuine")
    if not corpus_has_fulltext and kept:
        missing.append("abstract_level_assessment: no full-text material "
                       "provided; pass-2 predicates assessed on abstracts")
    print(f"case_id={case_id} identified={flow['identified']} "
          f"screened={flow['screened']} included={flow['included']} "
          f"kappa={agreement['cohens_kappa']}")
    print("MISSING: " + ("; ".join(missing) if missing else "none"))
    print("SELF_CHECK: " + ("PASS" if ok else "FAIL " + "; ".join(problems)))
    # A written result.json is the deliverable: exit 0 even when the
    # self-check downgraded it to partial (status + SELF_CHECK line
    # carry the signal). Only `verify` FAIL and guard refusals exit
    # non-zero, so a replay agent never discards a usable result.
    return 0


def write_outputs(args, products, result):
    out = args.out_dir
    contract_mod.write_json(os.path.join(out, "result.json"), result)
    contract_mod.write_json(os.path.join(out, "protocol.json"), products["protocol"])
    contract_mod.write_json(os.path.join(out, "screening_ledger.json"),
                            products["ledger"])
    contract_mod.write_json(os.path.join(out, "flow.json"), products["flow"])
    contract_mod.write_json(os.path.join(out, "extraction_table.json"),
                            products["extractions"])
    contract_mod.write_json(os.path.join(out, "appraisal.json"),
                            products["appraisals"])
    contract_mod.write_json(os.path.join(out, "agreement.json"),
                            products["agreement"])
    with open(os.path.join(out, "synthesis.md"), "w", encoding="utf-8") as fh:
        fh.write(products["synthesis_text"])
    report = [
        "# Review run report", "",
        f"- case_id: {products['case_id']}",
        f"- status: {result['status']}",
        f"- self_check: {'PASS' if result['self_check']['pass'] else 'FAIL'}",
    ]
    for p in result["self_check"]["problems"]:
        report.append(f"  - problem: {p}")
    report.append(f"- flow: {json.dumps(products['flow'], ensure_ascii=False)}")
    report.append(f"- agreement: {json.dumps(products['agreement'], ensure_ascii=False)}")
    report.append(f"- seed recall: {products['seed_audit']['seed_recall']}")
    report.append(f"- adjudication queue: {products['queue']}")
    with open(os.path.join(out, "report.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(report) + "\n")


def write_review_md(work_dir, ledger, queue, protocol):
    by_id = {e["record_id"]: e for e in ledger}
    lines = ["# Adjudication queue", "",
             "Every record below already carries a concluded provisional "
             "verdict. Flip it in adjudication_flat.json only when the "
             "provided material settles it.", ""]
    for rid in queue:
        e = by_id[rid]
        lines.append(f"## {rid} — {e['title']}")
        lines.append(f"- screener A (strict): {e['screener_a']['decision']} "
                     f"({e['screener_a']['reason']})")
        lines.append(f"- screener B (expanded): {e['screener_b']['decision']} "
                     f"({e['screener_b']['reason']})")
        lines.append(f"- provisional verdict: {e['pass1_verdict']} "
                     f"({e['pass1_reason']})")
        for facet, ev in e["facet_evidence"].items():
            lines.append(f"- {facet}: {ev['polarity']}"
                         + (f" — \"{ev['anchor'][:160]}\"" if ev["anchor"] else ""))
        lines.append("")
    with open(os.path.join(work_dir, "review.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))


def _canon(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True)


def run_verify(args):
    """Recompute into a temp dir and cross-check the stored outputs.

    Verify never writes to the deliverable directory (the previous
    implementation re-ran the pipeline in place, overwriting the
    very file it was checking). It compares the stored result
    against an independent recomputation across flow, included/
    excluded lists, per-record verdicts and reasons, agreement,
    conflicts, appraisal, extraction directions, synthesis text and
    every contract field, and cross-checks the artifact files
    against result.json. Any tampered count or conclusion fails.
    """
    import shutil
    import tempfile
    case = load_case(args.case)
    task_text = load_task(args.task)
    case_id = contract_mod.case_id_of(case, task_text)
    fields = contract_mod.contract_fields(case)
    result_path = os.path.join(args.out_dir, "result.json")
    if not os.path.isfile(result_path):
        print("VERIFY: FAIL result.json not found")
        return 1
    try:
        with open(result_path, encoding="utf-8") as fh:
            stored = json.load(fh)
    except (OSError, json.JSONDecodeError) as exc:
        print(f"VERIFY: FAIL result.json unreadable: {exc}")
        return 1
    os.makedirs(args.work_dir, exist_ok=True)
    tmp_root = tempfile.mkdtemp(prefix="verify-", dir=args.work_dir)
    try:
        tmp = argparse.Namespace(**vars(args))
        tmp.work_dir = os.path.join(tmp_root, "work")
        tmp.out_dir = os.path.join(tmp_root, "out")
        # recompute with the same adjudications: copy the flat file
        os.makedirs(tmp.work_dir, exist_ok=True)
        flat_src = os.path.join(args.work_dir, FLAT_NAME)
        if os.path.isfile(flat_src):
            shutil.copyfile(flat_src, os.path.join(tmp.work_dir, FLAT_NAME))
        code = run_pipeline(tmp, apply_flat=True)
        with open(os.path.join(tmp.out_dir, "result.json"), encoding="utf-8") as fh:
            recomputed = json.load(fh)
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)
    problems = []

    def cmp(label, a, b):
        if _canon(a) != _canon(b):
            problems.append(f"{label} differs from recomputation "
                            f"(tampered or stale)")

    cmp("flow", stored.get("flow"), recomputed.get("flow"))
    cmp("included_ids", sorted(stored.get("included_ids") or []),
        sorted(recomputed.get("included_ids") or []))
    cmp("excluded_ids", sorted(stored.get("excluded_ids") or []),
        sorted(recomputed.get("excluded_ids") or []))
    cmp("agreement", stored.get("agreement"), recomputed.get("agreement"))
    cmp("conflicts", stored.get("conflicts"), recomputed.get("conflicts"))
    cmp("synthesis", stored.get("synthesis"), recomputed.get("synthesis"))
    cmp("outcome_syntheses", stored.get("outcome_syntheses"),
        recomputed.get("outcome_syntheses"))
    s_led = {e["record_id"]: (e.get("final_verdict"), e.get("primary_reason"),
                              e.get("pass1_verdict"))
             for e in stored.get("screening_ledger") or []}
    r_led = {e["record_id"]: (e.get("final_verdict"), e.get("primary_reason"),
                              e.get("pass1_verdict"))
             for e in recomputed.get("screening_ledger") or []}
    if s_led != r_led:
        diff = sorted(k for k in set(s_led) | set(r_led)
                      if s_led.get(k) != r_led.get(k))
        problems.append("screening verdicts/reasons differ from "
                        f"recomputation for: {','.join(diff)}")
    s_app = {a["record_id"]: (a.get("total"), a.get("tier"))
             for a in stored.get("quality_appraisal") or []}
    r_app = {a["record_id"]: (a.get("total"), a.get("tier"))
             for a in recomputed.get("quality_appraisal") or []}
    if s_app != r_app:
        problems.append("quality appraisal totals/tiers differ from "
                        "recomputation")
    s_ext = {r["record_id"]: r.get("effect_direction")
             for r in stored.get("evidence_matrix") or []}
    r_ext = {r["record_id"]: r.get("effect_direction")
             for r in recomputed.get("evidence_matrix") or []}
    if s_ext != r_ext:
        problems.append("evidence matrix studies/directions differ from "
                        "recomputation")
    if stored.get("case_id") != case_id:
        problems.append("stored case_id mismatch")
    for f in fields:
        if f not in stored:
            problems.append(f"contract field '{f}' missing")
        elif _canon(stored.get(f)) != _canon(recomputed.get(f)):
            problems.append(f"contract field '{f}' differs from "
                            f"recomputation (tampered or stale)")
    # stored-internal conservation, recomputed from the stored ledger
    s_flow = stored.get("flow") or {}
    s_ledger = stored.get("screening_ledger") or []
    if s_flow.get("screened") != len(s_ledger):
        problems.append("stored flow.screened != stored ledger size")
    if s_flow.get("included") != len(stored.get("included_ids") or []):
        problems.append("stored flow.included != stored included_ids size")
    reasons = s_flow.get("exclusion_reasons") or {}
    if sum(reasons.values()) != (s_flow.get("pass1_excluded", 0)
                                  + s_flow.get("pass2_excluded", 0)
                                  + s_flow.get("not_retrieved", 0)):
        problems.append("stored exclusion reasons do not sum to stored "
                        "exclusion counts")
    # artifact files must agree with result.json
    def load_artifact(name):
        path = os.path.join(args.out_dir, name)
        if not os.path.isfile(path):
            problems.append(f"artifact {name} missing")
            return None
        try:
            with open(path, encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, json.JSONDecodeError):
            problems.append(f"artifact {name} unreadable")
            return None
    art_flow = load_artifact("flow.json")
    if art_flow is not None and _canon(art_flow) != _canon(s_flow):
        problems.append("flow.json differs from result.json flow")
    art_ledger = load_artifact("screening_ledger.json")
    if art_ledger is not None:
        a_led = {e["record_id"]: (e.get("final_verdict"),
                                  e.get("primary_reason"))
                 for e in art_ledger}
        s_led2 = {e["record_id"]: (e.get("final_verdict"),
                                   e.get("primary_reason"))
                  for e in s_ledger}
        if a_led != s_led2:
            problems.append("screening_ledger.json verdicts differ from "
                            "result.json ledger")
    art_ext = load_artifact("extraction_table.json")
    if art_ext is not None:
        if sorted(r["record_id"] for r in art_ext) != \
                sorted(stored.get("included_ids") or []):
            problems.append("extraction_table.json studies != result "
                            "included_ids")
    art_app = load_artifact("appraisal.json")
    if art_app is not None:
        a_app = {a["record_id"]: (a.get("total"), a.get("tier"))
                 for a in art_app}
        if a_app != s_app:
            problems.append("appraisal.json differs from result.json "
                            "quality appraisal")
    art_agree = load_artifact("agreement.json")
    if art_agree is not None and \
            _canon(art_agree) != _canon(stored.get("agreement")):
        problems.append("agreement.json differs from result.json agreement")
    if recomputed.get("self_check", {}).get("pass") is False:
        problems.append("pipeline self-check failed during recomputation")
    print("VERIFY: " + ("PASS" if not problems else "FAIL " + "; ".join(problems)))
    return 0 if not problems else 1


def main():
    ap = argparse.ArgumentParser(description="eligibility-as-code systematic review")
    ap.add_argument("--auto", action="store_true",
                    help="run the full pipeline and write the complete product set")
    ap.add_argument("command", nargs="?", choices=["build", "verify"],
                    help="build: apply adjudication_flat.json; verify: recompute and check")
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--task", default="/input/task.md")
    ap.add_argument("--input-dir", default="/input")
    ap.add_argument("--work-dir", default="/app/work")
    ap.add_argument("--out-dir", default="/app/output")
    args = ap.parse_args()
    try:
        if args.command == "verify":
            return run_verify(args)
        if args.command == "build":
            return run_pipeline(args, apply_flat=True)
        # default / --auto
        return run_pipeline(args, apply_flat=False)
    except Exception as exc:  # honest partial, never empty output
        try:
            os.makedirs(args.out_dir, exist_ok=True)
            prior_path = os.path.join(args.out_dir, "result.json")
            prior_identified = 0
            if os.path.isfile(prior_path):
                try:
                    with open(prior_path, encoding="utf-8") as fh:
                        prior_identified = (json.load(fh).get("flow") or {}).get("identified", 0) or 0
                except Exception:
                    prior_identified = 0
            if prior_identified > 0:
                # Keep the good deliverable; a failed rebuild must not
                # replace it with an empty partial. A usable result
                # remains in place, so exit 0 with the failure named
                # in MISSING (only verify FAIL / guard refusals exit
                # non-zero).
                print(f"MISSING: pipeline_failure:{type(exc).__name__} (prior result kept)")
                print("SELF_CHECK: FAIL-PARTIAL")
                return 0
            case = load_case(args.case)
            task_text = load_task(args.task)
            case_id = contract_mod.case_id_of(case, task_text)
            fields = contract_mod.contract_fields(case)
            result = contract_mod.partial_result(
                case_id, fields, f"{type(exc).__name__}: {exc}")
            contract_mod.write_json(os.path.join(args.out_dir, "result.json"), result)
            print(f"MISSING: pipeline_failure:{type(exc).__name__}")
            print("SELF_CHECK: FAIL-PARTIAL")
            return 0
        except Exception:
            print(f"FATAL: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
