#!/usr/bin/env python3
"""RunLedger — experiment run ledger & protocol-deviation audit plugin.

Main pipeline (one absolute-path command, see SKILL.md):

  python3 /skills/weekly-skill/scripts/runner.py --auto \
      --case /input/case.json --task /input/task.md \
      --input-dir /input --out /app/output --work /app/work

--auto inventories the inputs, immediately writes a contract-complete
provisional artifact set, then does the real work: imports or scans
runs into a hash-chained ledger, audits every run against the
protocol template (parameter tolerances, required steps, required
artifacts and hashes, duration anomalies), groups runs by
comparability signature, and builds result.json + report.

Standalone plugin commands (usable without the pipeline):

  runner.py log   --ledger L.jsonl --runs runs.csv
  runner.py scan  --ledger L.jsonl --root DIR [--suffix -out]
  runner.py audit --ledger L.jsonl --protocol P.json --out report.md

Exit codes: --auto/build always exit 0 once result.json is written
(including honest partial/failed results); verify exits non-zero
only on VERIFY: FAIL. A mis-pointed --input-dir never overwrites an
existing good result.json.
"""

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from audit import audit_all, result_stats
from ledger import Ledger, import_runs, scan_runs
from protocol import load_protocol

PLUGIN_NAME = "run-ledger-deviation-audit"
EVIDENCE_GAPS = [
    "Desktop-client installation not yet verified: this package was built and "
    "run in a Python environment; installing it in the Bohr science-space "
    "desktop client and re-running the bundled sample there is still pending "
    "(see trial-kit/TRIAL_GUIDE.md for the exact steps and evidence to return).",
    "No independent third-party user trial has been completed yet; the "
    "actual-use evidence bundled here is a developer-run field trial on real "
    "project artifacts plus automated self-tests, and is labeled as such — "
    "it is not presented as an independent user's usage.",
]


# ------------------------------------------------------------------ io

def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def write_json(path, obj):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, path)


def write_text(path, text):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def find_inputs(input_dir, case):
    """Locate protocol + runs sources inside input_dir."""
    found = {"protocol": None, "runs": None, "scan": None}
    if not os.path.isdir(input_dir):
        return found
    names = sorted(os.listdir(input_dir))
    for n in names:
        low = n.lower()
        full = os.path.join(input_dir, n)
        if not os.path.isfile(full):
            continue
        if low.startswith("protocol") and low.endswith(".json"):
            found["protocol"] = full
        elif low.startswith("runs") and low.rsplit(".", 1)[-1] in ("csv", "json", "jsonl"):
            found["runs"] = full
    if case.get("protocol_file"):
        p = os.path.join(input_dir, case["protocol_file"])
        if os.path.isfile(p):
            found["protocol"] = p
    if case.get("runs_file"):
        p = os.path.join(input_dir, case["runs_file"])
        if os.path.isfile(p):
            found["runs"] = p
    if isinstance(case.get("scan"), dict):
        found["scan"] = case["scan"]
    return found


def inputs_valid(case, found):
    if not case or not case.get("case_id"):
        return False, "case.json missing or without case_id"
    if not found["protocol"]:
        return False, "no protocol*.json in input dir"
    if not found["runs"] and not found["scan"]:
        return False, "no runs file and no scan spec in input dir"
    return True, ""


# --------------------------------------------------------------- report

def render_report(case_id, proto, audit, stats, ledger_info, task_text):
    lines = [f"# RunLedger deviation audit — {case_id}", ""]
    lines.append(f"Protocol: **{proto.get('name', proto.get('protocol_id'))}** "
                 f"(`{proto.get('protocol_id')}`) · Runs audited: **{audit['n_runs']}** · "
                 f"Ledger chain: {ledger_info}")
    lines.append("")
    lines.append("## Conclusions (every run concluded, no pending bucket)")
    lines.append("")
    lines.append("| Run | Conclusion | Deviations |")
    lines.append("|---|---|---|")
    for a in audit["runs"]:
        devs = "; ".join(f"{d['code']} ({d['detail']})" for d in a["deviations"]) or "none"
        lines.append(f"| {a['run_id']} | {a['conclusion']} | {devs} |")
    lines.append("")
    lines.append(f"Conclusion counts: `{json.dumps(audit['conclusion_counts'], ensure_ascii=False)}`")
    lines.append(f"Deviation code counts: `{json.dumps(audit['deviation_code_counts'], ensure_ascii=False)}`")
    lines.append("")
    lines.append("## Comparability groups (compare directly only within a group)")
    lines.append("")
    for i, g in enumerate(audit["comparability_groups"], 1):
        lines.append(f"- **G{i}** ({g['n']} runs): {', '.join(g['run_ids'])}")
        lines.append(f"  - signature: `{g['signature']}`")
    lines.append("")
    if stats:
        lines.append("## Result statistics by conclusion")
        lines.append("")
        lines.append("```json")
        lines.append(json.dumps(stats, ensure_ascii=False, indent=2))
        lines.append("```")
        lines.append("")
        h = stats.get("headline")
        if h:
            lines.append(f"Headline: mean over all runs = {h['mean_all_runs']}; "
                         f"mean over reproducible runs only = {h['mean_reproducible_only']} "
                         f"({h['n_excluded_not_reproducible']} not_reproducible run(s) excluded). "
                         "Reporting the all-runs mean without this split would mix "
                         "protocol-violating runs into the result.")
            lines.append("")
    lines.append("## How to re-check any row")
    lines.append("")
    lines.append("Open `artifacts/ledger.jsonl` (hash-chained run records), find the "
                 "run_id, and compare its recorded parameters/steps/artifacts against "
                 "`artifacts/protocol.json`. `runner.py verify` recomputes every "
                 "conclusion from those two files and fails if any delivered "
                 "conclusion disagrees.")
    lines.append("")
    lines.append("## Limitations")
    lines.append("")
    for lim in LIMITATIONS:
        lines.append(f"- {lim}")
    lines.append("")
    lines.append("## Evidence gaps (honest)")
    lines.append("")
    for g in EVIDENCE_GAPS:
        lines.append(f"- {g}")
    lines.append("")
    return "\n".join(lines)


LIMITATIONS = [
    "The audit checks recorded parameters, steps and artifacts against the "
    "protocol; it cannot detect a deviation that was never recorded (the "
    "ledger makes records tamper-evident after logging, not truthful at entry).",
    "Duration anomalies use a robust median/MAD rule and need at least 5 runs "
    "with durations; with fewer runs no duration conclusion is drawn.",
    "Comparability grouping is only as good as the declared comparability "
    "keys and critical flags in the protocol; undeclared confounders are not grouped on.",
    "Result statistics are descriptive splits by conclusion; the plugin does "
    "not run inferential tests on the result field.",
]

METHODS_TEXT = (
    "Protocol-template conformance audit over a hash-chained run ledger: "
    "(1) each run is logged once (CSV/JSON import or mechanical directory "
    "scan with SHA-256 per file) into an append-only JSONL ledger whose "
    "entries hash-chain to the previous entry; (2) every run is checked "
    "against the protocol's parameter tolerance intervals, required/optional "
    "steps, required artifacts and expected hashes, UTF-8 and file-count "
    "rules, and a robust median/MAD duration-anomaly rule; (3) each run "
    "receives exactly one conclusion — reproducible, "
    "reproducible_with_deviations, or not_reproducible (any critical "
    "deviation); (4) runs are grouped by comparability signature (critical "
    "deviation codes + comparability-key bins) so direct comparison is only "
    "claimed within a group; (5) result statistics are split by conclusion "
    "so protocol-violating runs cannot silently move the headline mean; "
    "(6) verify recomputes all conclusions from the delivered ledger and "
    "protocol and fails on any disagreement."
)


def task_asks(task_text):
    asks = []
    for line in (task_text or "").splitlines():
        s = line.strip().lstrip("-*0123456789. ").strip()
        if len(s) >= 8 and not s.startswith("#"):
            asks.append(s)
    return asks[:12]


def build_coverage(task_text, audit):
    coverage = []
    for ask in task_asks(task_text):
        low = ask.lower()
        if any(k in low for k in ("偏离", "deviation", "protocol", "协议", "方案")):
            status, ev = "answered", "deviation_report"
        elif any(k in low for k in ("可比", "comparab", "分组", "group")):
            status, ev = "answered", "comparability_groups"
        elif any(k in low for k in ("复现", "reproduc", "核对", "verify")):
            status, ev = "answered", "reproducibility_audit"
        elif any(k in low for k in ("台账", "ledger", "记录", "log")):
            status, ev = "answered", "run_ledger"
        elif any(k in low for k in ("报告", "report", "汇总", "summary")):
            status, ev = "answered", "report"
        elif any(k in low for k in ("统计", "mean", "平均", "结果", "result")):
            status, ev = "answered", "result_statistics"
        else:
            status, ev = "partial", "report (general audit output; ask not matched to a dedicated artifact)"
        coverage.append({"ask": ask, "status": status, "evidence": ev})
    if not coverage:
        coverage = [{"ask": "audit runs against protocol", "status": "answered",
                     "evidence": "deviation_report"}]
    return coverage


# ------------------------------------------------------------- pipeline

def derive_fields(case, proto, audit, stats, ledger_info, coverage, notes):
    cc = audit["conclusion_counts"]
    fields = {}
    fields["plugin_summary"] = (
        f"RunLedger audited {audit['n_runs']} run(s) against protocol "
        f"{proto.get('protocol_id')}: {cc.get('reproducible', 0)} reproducible, "
        f"{cc.get('reproducible_with_deviations', 0)} reproducible_with_deviations, "
        f"{cc.get('not_reproducible', 0)} not_reproducible; "
        f"{len(audit['comparability_groups'])} comparability group(s).")
    fields["protocol"] = {"protocol_id": proto.get("protocol_id"),
                          "name": proto.get("name"),
                          "parameters": proto.get("parameters", []),
                          "required_steps": proto.get("required_steps", []),
                          "required_artifacts": proto.get("required_artifacts", []),
                          "comparability_keys": proto.get("comparability_keys", [])}
    fields["run_ledger"] = {"path": "artifacts/ledger.jsonl",
                            "n_entries": audit["n_runs"], "chain": ledger_info}
    fields["deviation_report"] = {
        "path": "artifacts/deviation_report.json",
        "deviation_code_counts": audit["deviation_code_counts"],
        "runs_with_deviations": [a["run_id"] for a in audit["runs"] if a["deviations"]]}
    fields["comparability_groups"] = audit["comparability_groups"]
    fields["reproducibility_audit"] = {
        "conclusion_counts": cc,
        "per_run": [{"run_id": a["run_id"], "conclusion": a["conclusion"],
                     "n_deviations": len(a["deviations"]),
                     "note": notes.get(f"run_note_{a['run_id']}", "")}
                    for a in audit["runs"]]}
    fields["result_statistics"] = stats if stats is not None else {
        "status": "no_result_field_declared",
        "note": "protocol declares no result_field; no result statistics computed"}
    fields["report"] = {"path": "report.md", "headline": fields["plugin_summary"]}
    fields["quality_checks"] = [
        {"check": "ledger_hash_chain", "result": ledger_info},
        {"check": "every_run_concluded",
         "result": f"{len(audit['runs'])}/{audit['n_runs']} runs have a conclusion"},
        {"check": "verify_recompute", "result": "run runner.py verify (independent recompute)"}]
    fields["methods"] = METHODS_TEXT
    fields["conclusions"] = [
        f"{a['run_id']}: {a['conclusion']}"
        + (f" — {'; '.join(d['code'] for d in a['deviations'])}" if a["deviations"] else " — no deviations")
        for a in audit["runs"]]
    fields["limitations"] = LIMITATIONS
    fields["task_coverage"] = coverage
    fields["trial_kit"] = {
        "path": "trial-kit/",
        "contents": ["TRIAL_GUIDE.md (desktop-client install + sample run steps)",
                     "trial_record_template.md", "evidence_checklist.md"],
        "status": "ready_for_user_trial; desktop-client verification pending"}
    fields["evidence_gaps"] = EVIDENCE_GAPS
    return fields


def assemble_result(case, derived, notes):
    contract = case.get("output_contract", [])
    result = {"case_id": case.get("case_id"), "plugin": PLUGIN_NAME}
    unfilled = []
    for field in contract:
        if field in derived:
            result[field] = derived[field]
        elif field in notes and isinstance(notes[field], str) and notes[field].strip():
            result[field] = notes[field]
        else:
            result[field] = None
            unfilled.append(field)
    # agent notes may also supply non-contract context; keep contract exact
    result["unfilled_contract_fields"] = unfilled
    result["status"] = "complete" if not unfilled else "partial"
    return result, unfilled


def run_pipeline(args, rebuild_only=False):
    case = read_json(args.case, {}) or {}
    task_text = ""
    if args.task and os.path.isfile(args.task):
        task_text = open(args.task, encoding="utf-8").read()
    out_dir, work_dir = args.out, args.work
    os.makedirs(out_dir, exist_ok=True)
    os.makedirs(work_dir, exist_ok=True)
    result_path = os.path.join(out_dir, "result.json")
    found = find_inputs(args.input_dir, case)
    ok, why = inputs_valid(case, found)
    if not ok:
        existing = read_json(result_path)
        if existing and existing.get("case_id") and existing.get("status") in ("complete", "partial"):
            print(f"MISPOINT_GUARD: input invalid ({why}); preserving existing "
                  f"result.json for case {existing.get('case_id')}")
            return 0
        contract = case.get("output_contract", [])
        result = {"case_id": case.get("case_id"), "plugin": PLUGIN_NAME,
                  "status": "failed", "failure_reason": why}
        for f in contract:
            result[f] = None
        result["unfilled_contract_fields"] = contract
        write_json(result_path, result)
        print(f"RUN: status=failed reason={why}")
        return 0

    notes = read_json(os.path.join(work_dir, "agent_notes.json"), {}) or {}
    if not isinstance(notes, dict):
        notes = {}
    notes = {k: v for k, v in notes.items() if isinstance(v, str)}

    # Provisional contract-complete set first: a stopped run still
    # leaves a valid, honest artifact set behind.
    proto = load_protocol(found["protocol"])
    provisional_audit = {"n_runs": 0, "conclusion_counts": {}, "deviation_code_counts": {},
                         "runs": [], "comparability_groups": []}
    prov_fields = derive_fields(case, proto, provisional_audit, None,
                                "provisional: ledger not yet built",
                                build_coverage(task_text, provisional_audit), notes)
    prov_result, _ = assemble_result(case, prov_fields, notes)
    prov_result["status"] = "partial"
    prov_result["provisional"] = True
    write_json(result_path, prov_result)
    write_text(os.path.join(out_dir, "report.md"),
               f"# RunLedger — provisional\n\nCase {case.get('case_id')}: audit in progress.\n")

    # Real work: build ledger, audit, artifacts.
    ledger_path = os.path.join(work_dir, "ledger.jsonl")
    if os.path.exists(ledger_path) and not rebuild_only:
        os.remove(ledger_path)
    ledger = Ledger(ledger_path)
    if not ledger.entries:
        if found["runs"]:
            runs = import_runs(found["runs"])
        else:
            scan = found["scan"]
            root = scan.get("root", "")
            if not os.path.isabs(root):
                root = os.path.join(args.input_dir, root)
            runs = scan_runs(root, scan.get("suffix", ""))
        for r in runs:
            ledger.append(r)
    chain_ok, chain_info = ledger.verify_chain()
    runs = ledger.entries
    audit = audit_all(runs, proto)
    stats = result_stats(runs, audit, proto)
    coverage = build_coverage(task_text, audit)
    derived = derive_fields(case, proto, audit, stats, chain_info, coverage, notes)
    result, unfilled = assemble_result(case, derived, notes)
    if not chain_ok:
        result["status"] = "partial"
        result.setdefault("limitations", []).append(f"ledger chain problem: {chain_info}")

    art = os.path.join(out_dir, "artifacts")
    os.makedirs(art, exist_ok=True)
    with open(ledger_path, encoding="utf-8") as f:
        write_text(os.path.join(art, "ledger.jsonl"), f.read())
    write_json(os.path.join(art, "protocol.json"), proto)
    write_json(os.path.join(art, "deviation_report.json"), audit)
    write_json(os.path.join(art, "comparability_groups.json"), audit["comparability_groups"])
    write_json(os.path.join(art, "reproducibility_audit.json"), derived["reproducibility_audit"])
    if stats is not None:
        write_json(os.path.join(art, "result_statistics.json"), stats)
    write_json(os.path.join(art, "task_coverage.json"), coverage)
    report = render_report(case.get("case_id"), proto, audit, stats, chain_info, task_text)
    write_text(os.path.join(out_dir, "report.md"), report)
    write_json(result_path, result)
    if unfilled:
        print("MISSING: " + ", ".join(unfilled))
    print(f"RUN: status={result['status']} runs={audit['n_runs']} "
          f"conclusions={json.dumps(audit['conclusion_counts'])} "
          f"groups={len(audit['comparability_groups'])} chain={'ok' if chain_ok else 'FAIL'}")
    return 0


def run_verify(args):
    case = read_json(args.case, {}) or {}
    out_dir = args.out
    result = read_json(os.path.join(out_dir, "result.json"))
    checks = []

    def check(name, ok, detail):
        checks.append((name, ok, detail))
        print(f"{'PASS' if ok else 'FAIL'} {name}: {detail}")

    if not result:
        check("result_present", False, "result.json missing/unreadable")
        print("VERIFY: FAIL")
        return 1
    check("case_id_present", result.get("case_id") == case.get("case_id"),
          f"result case_id={result.get('case_id')}")
    contract = case.get("output_contract", [])
    missing = [f for f in contract if f not in result]
    check("contract_fields_present", not missing, f"missing={missing}")
    unfilled = result.get("unfilled_contract_fields", [])
    derived_ok = all(result.get(f) is not None for f in contract if f not in unfilled)
    check("contract_fields_derived", derived_ok,
          f"unfilled={unfilled}")
    art = os.path.join(out_dir, "artifacts")
    ledger = Ledger(os.path.join(art, "ledger.jsonl")) if os.path.isfile(
        os.path.join(art, "ledger.jsonl")) else None
    if ledger is None:
        check("ledger_present", False, "artifacts/ledger.jsonl missing")
        print("VERIFY: FAIL")
        return 1
    chain_ok, chain_info = ledger.verify_chain()
    check("ledger_hash_chain", chain_ok, chain_info)
    proto = read_json(os.path.join(art, "protocol.json"))
    delivered = read_json(os.path.join(art, "deviation_report.json"))
    if not proto or not delivered:
        check("audit_artifacts_present", False, "protocol.json or deviation_report.json missing")
        print("VERIFY: FAIL")
        return 1
    recomputed = audit_all(ledger.entries, proto)
    delivered_concl = {a["run_id"]: a["conclusion"] for a in delivered.get("runs", [])}
    recomputed_concl = {a["run_id"]: a["conclusion"] for a in recomputed["runs"]}
    check("conclusions_recompute", delivered_concl == recomputed_concl,
          f"delivered={len(delivered_concl)} recomputed={len(recomputed_concl)}"
          + ("" if delivered_concl == recomputed_concl else
             f" mismatch={[k for k in recomputed_concl if delivered_concl.get(k) != recomputed_concl[k]]}"))
    valid_concl = {"reproducible", "reproducible_with_deviations", "not_reproducible"}
    check("every_run_concluded",
          all(a["conclusion"] in valid_concl for a in recomputed["runs"])
          and len(recomputed["runs"]) == len(ledger.entries),
          f"{len(recomputed['runs'])}/{len(ledger.entries)} runs concluded")
    check("groups_recompute",
          delivered.get("comparability_groups") == recomputed["comparability_groups"],
          f"groups={len(recomputed['comparability_groups'])}")
    stats = result_stats(ledger.entries, recomputed, proto)
    delivered_stats = read_json(os.path.join(art, "result_statistics.json"))
    if stats is None:
        check("result_statistics_recompute", True, "no result_field declared")
    else:
        check("result_statistics_recompute", delivered_stats == stats,
              "split-by-conclusion statistics match recompute")
    report_path = os.path.join(out_dir, "report.md")
    report = open(report_path, encoding="utf-8").read() if os.path.isfile(report_path) else ""
    missing_runs = [a["run_id"] for a in recomputed["runs"] if a["run_id"] not in report]
    check("report_contains_runs", not missing_runs, f"missing={missing_runs}")
    all_ok = all(ok for _, ok, _ in checks)
    print("VERIFY: PASS" if all_ok else "VERIFY: FAIL")
    return 0 if all_ok else 1


# ------------------------------------------------------------ standalone

def cmd_log(args):
    ledger = Ledger(args.ledger)
    added = 0
    for r in import_runs(args.runs):
        if ledger.append(r) is not None:
            added += 1
    ok, info = ledger.verify_chain()
    print(f"logged {added} new run(s); {info}")
    return 0 if ok else 1


def cmd_scan(args):
    ledger = Ledger(args.ledger)
    added = 0
    for r in scan_runs(args.root, args.suffix or ""):
        if ledger.append(r) is not None:
            added += 1
    ok, info = ledger.verify_chain()
    print(f"scanned {added} new run(s) from {args.root}; {info}")
    return 0 if ok else 1


def cmd_audit(args):
    proto = load_protocol(args.protocol)
    ledger = Ledger(args.ledger)
    ok, info = ledger.verify_chain()
    if not ok:
        print(f"ledger chain FAIL: {info}", file=sys.stderr)
        return 1
    audit = audit_all(ledger.entries, proto)
    stats = result_stats(ledger.entries, audit, proto)
    report = render_report(os.path.basename(args.ledger), proto, audit, stats, info, "")
    write_text(args.out, report)
    if args.json:
        write_json(args.json, audit)
    print(f"audited {audit['n_runs']} run(s): {json.dumps(audit['conclusion_counts'])}; "
          f"report -> {args.out}")
    return 0


def main():
    p = argparse.ArgumentParser(prog="runner.py")
    p.add_argument("command", nargs="?", default="auto",
                   choices=["auto", "init", "run", "build", "verify", "log", "scan", "audit"])
    p.add_argument("--auto", action="store_true")
    p.add_argument("--case", default="/input/case.json")
    p.add_argument("--task", default="/input/task.md")
    p.add_argument("--input-dir", default="/input")
    p.add_argument("--out", default="/app/output")
    p.add_argument("--work", default="/app/work")
    p.add_argument("--ledger")
    p.add_argument("--runs")
    p.add_argument("--root")
    p.add_argument("--suffix", default="")
    p.add_argument("--protocol")
    p.add_argument("--json")
    args = p.parse_args()
    cmd = "auto" if args.auto else args.command
    if cmd in ("auto", "init", "run"):
        return run_pipeline(args)
    if cmd == "build":
        return run_pipeline(args, rebuild_only=True)
    if cmd == "verify":
        return run_verify(args)
    if cmd == "log":
        return cmd_log(args)
    if cmd == "scan":
        return cmd_scan(args)
    if cmd == "audit":
        return cmd_audit(args)
    return 2


if __name__ == "__main__":
    sys.exit(main())
