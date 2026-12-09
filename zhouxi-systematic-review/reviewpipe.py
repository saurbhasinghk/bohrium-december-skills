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
              "研究问题", "task", "prompt"):
        v = case.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip()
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
    seeds += [str(x) for x in (flat.get("__seeds__") or [])]
    return sorted(set(seeds))


# ---------------------------------------------------------------- flat file

def load_flat(work_dir):
    path = os.path.join(work_dir, FLAT_NAME)
    if os.path.isfile(path):
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
            return data if isinstance(data, dict) else {}
        except (OSError, json.JSONDecodeError):
            return {}
    return {}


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
    """Apply agent flips to pass-1 verdicts before pass 2. Returns audit."""
    audit = []
    for entry in ledger:
        rid = entry["record_id"]
        flip = flat.get(rid)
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
            lines.append(
                f"- {c['outcome']}: favourable {c['favourable_studies']} vs "
                f"unfavourable {c['unfavourable_studies']} — {c['status']}.")
        lines.append("")
    if gaps:
        lines.append("## Research gaps and indeterminable points")
        for g in gaps:
            lines.append(f"- {g}")
    return "\n".join(lines) + "\n"


def search_strategy_product(protocol, ingest_report, kept):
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
    return {
        "framework": protocol["framework"],
        "concept_blocks": blocks,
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
    flat = load_flat(args.work_dir) if apply_flat else {}
    overrides = flat.get("__protocol__") or {}

    change_record = []
    recs, ingest_report = records_mod.ingest(args.input_dir, case)
    # Guard: never let a mis-pointed input dir silently overwrite a good
    # deliverable with an empty run. A genuinely empty corpus (input dir
    # present, no prior non-empty result) still proceeds as a valid result.
    prior_path = os.path.join(args.out_dir, "result.json")
    prior_identified = 0
    if os.path.isfile(prior_path):
        try:
            with open(prior_path, encoding="utf-8") as fh:
                prior_identified = (json.load(fh).get("flow") or {}).get("identified", 0) or 0
        except Exception:
            prior_identified = 0
    if not os.path.isdir(args.input_dir) or (not recs and prior_identified > 0):
        print("MISSING: input-dir %s yielded %d records but a prior result with "
              "identified=%d exists; refusing to overwrite it. Re-run with the "
              "correct --input-dir." % (args.input_dir, len(recs), prior_identified))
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
    ledger = eligibility.pass2_screen(by_id, ledger, protocol)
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
        "search_strategy": search_strategy_product(protocol, ingest_report, kept),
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
    if not apply_flat:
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
    print(f"case_id={case_id} identified={flow['identified']} "
          f"screened={flow['screened']} included={flow['included']} "
          f"kappa={agreement['cohens_kappa']}")
    print("MISSING: " + ("; ".join(missing) if missing else "none"))
    print("SELF_CHECK: " + ("PASS" if ok else "FAIL " + "; ".join(problems)))
    return 0 if ok else 1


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


def run_verify(args):
    """Re-run the pipeline in-memory and verify stored outputs match."""
    case = load_case(args.case)
    task_text = load_task(args.task)
    case_id = contract_mod.case_id_of(case, task_text)
    fields = contract_mod.contract_fields(case)
    result_path = os.path.join(args.out_dir, "result.json")
    if not os.path.isfile(result_path):
        print("VERIFY: FAIL result.json not found")
        return 1
    with open(result_path, encoding="utf-8") as fh:
        stored = json.load(fh)
    # recompute products from inputs + flat file, then compare flow
    tmp = argparse.Namespace(**vars(args))
    code = run_pipeline(tmp, apply_flat=True)
    with open(result_path, encoding="utf-8") as fh:
        recomputed = json.load(fh)
    problems = []
    if stored.get("flow") != recomputed.get("flow"):
        problems.append("stored flow differs from recomputation (tampered or stale)")
    if stored.get("case_id") != case_id:
        problems.append("stored case_id mismatch")
    for f in fields:
        if f not in stored:
            problems.append(f"contract field '{f}' missing")
    if code != 0:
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
                # replace it with an empty partial.
                print(f"MISSING: pipeline_failure:{type(exc).__name__} (prior result kept)")
                print("SELF_CHECK: FAIL-PARTIAL")
                return 1
            case = load_case(args.case)
            task_text = load_task(args.task)
            case_id = contract_mod.case_id_of(case, task_text)
            fields = contract_mod.contract_fields(case)
            result = contract_mod.partial_result(
                case_id, fields, f"{type(exc).__name__}: {exc}")
            contract_mod.write_json(os.path.join(args.out_dir, "result.json"), result)
            print(f"MISSING: pipeline_failure:{type(exc).__name__}")
            print("SELF_CHECK: FAIL-PARTIAL")
        except Exception:
            print(f"FATAL: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
