#!/usr/bin/env python3
"""Zhouxi deep-research driver: rival-hypothesis tournament.

Modes:
  run   --case /input/case.json --task /input/task.md --input-dir /input --work-dir /app/work --out-dir /app/output
        init (contract-complete provisional set) -> mine -> tournament -> build.
  init  same flags: only the provisional set + flat agent_notes.json.
  build --case ... --work-dir ... --out-dir ...: re-assemble from work state, print MISSING.
  verify --case ... --out-dir ...: re-check delivered artifacts.

Agent edits exactly one flat file: <work-dir>/agent_notes.json
(flat keys: hypothesis_wording_H1.., direction_override_E1.., claim_note).
Everything else is derived by script. Stdlib only, deterministic.
"""
import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from zresearch import ingest, decompose, evidence as ev_mod, tournament, assemble

SIX_SECTIONS = ["问题拆解", "检索覆盖", "证据回链", "冲突证据", "综合结论", "研究空白"]


def log_step(log_path, kind, title, body, t0):
    entry = {"type": kind, "title": title, "body": body, "duration_s": round(time.time() - t0, 3)}
    Path(log_path).parent.mkdir(parents=True, exist_ok=True)
    with open(log_path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")


def provisional_ctx(case, cid, question, fields):
    return {"case_id": cid, "question": question, "status": "partial",
            "hypotheses": [], "sub_questions": [], "plan": [], "records": [],
            "evidence": [], "adjudication": None, "synthesis": [], "claims": [],
            "gaps": [{"id": "G0", "basis": "provisional", "detail": "初始化产物集，挖掘尚未运行。",
                      "next_action": "运行 run 完成挖掘与淘汰赛。", "conclusion": "空白结论：初始化占位，已命名。"}],
            "metrics": {}, "missing": list(fields), "limits": "初始化临时产物集：契约字段齐全但内容为占位，挖掘完成后由 build 覆盖。",
            "report_text": ""}


def emit(ctx, fields, out_dir, work_dir):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    ctx["report_text"] = assemble.report_md(ctx)
    pool = assemble.build_pool(ctx)
    values, missing = assemble.fill_contract(fields, pool)
    ctx["missing"] = missing
    # status honesty: complete only when nothing missing and evidence exists
    if missing:
        ctx["status"] = "partial"
    elif not ctx["evidence"]:
        ctx["status"] = "partial"
    result = {"case_id": ctx["case_id"], "status": ctx["status"]}
    result.update(values)
    result["unfilled_contract_fields"] = missing
    result["evidence"] = ctx["evidence"]
    result["uncertainties"] = pool["uncertainty"]
    result["change_log"] = ctx.get("change_log", [])
    assemble.write_json(out / "result.json", result)
    (out / "research-report.md").write_text(ctx["report_text"], encoding="utf-8")
    (out / "evidence-matrix.csv").write_text(assemble.evidence_csv(ctx["evidence"]), encoding="utf-8")
    (out / "screening-ledger.csv").write_text(assemble.screening_csv(ctx["records"]), encoding="utf-8")
    assemble.write_json(out / "hypotheses.json", {"hypotheses": ctx["hypotheses"], "rounds": ctx.get("rounds", [])})
    assemble.write_json(out / "metrics.json", ctx["metrics"])
    assemble.write_json(Path(work_dir) / "state.json", {k: ctx[k] for k in
                        ("case_id", "question", "status", "hypotheses", "sub_questions", "plan",
                         "evidence", "adjudication", "synthesis", "claims", "gaps", "metrics", "missing", "limits")})
    # verification with hashes
    hashes = {}
    for name in ("result.json", "research-report.md", "evidence-matrix.csv", "screening-ledger.csv", "hypotheses.json", "metrics.json"):
        p = out / name
        if p.is_file():
            hashes[name] = assemble.sha256_text(p.read_text(encoding="utf-8"))
    assemble.write_json(out / "verification.json", {"case_id": ctx["case_id"], "status": ctx["status"],
                                                    "missing_contract_fields": missing, "hashes": hashes})
    print("MISSING: " + (", ".join(missing) if missing else "none"))
    return result, missing


def flat_notes_template(ctx):
    notes = {"_readme": "Agent 只编辑本扁平文件：改措辞/覆写方向/补结论注记；其余全部由脚本派生。"}
    for h in ctx.get("hypotheses", []):
        notes[f"hypothesis_wording_{h['id']}"] = h["statement"]
    for e in ctx.get("evidence", []):
        notes[f"direction_override_{e['id']}"] = ""
    notes["claim_note"] = ""
    notes["gap_note"] = ""
    return notes


def apply_notes(ctx, work_dir):
    p = Path(work_dir) / "agent_notes.json"
    if not p.is_file():
        return
    try:
        notes = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        ctx.setdefault("change_log", []).append("agent_notes.json 解析失败，已忽略并记录。")
        return
    for h in ctx["hypotheses"]:
        v = notes.get(f"hypothesis_wording_{h['id']}")
        if isinstance(v, str) and v.strip() and v.strip() != h["statement"]:
            h["statement"] = v.strip()
            ctx.setdefault("change_log", []).append(f"{h['id']} 措辞经 agent_notes 修订。")
    for e in ctx["evidence"]:
        v = notes.get(f"direction_override_{e['id']}")
        if v in ("supports", "contradicts", "mixed", "descriptive") and v != e["direction"]:
            ctx.setdefault("change_log", []).append(f"{e['id']} 方向 {e['direction']}->{v}（agent_notes 覆写，原依据保留：{e['direction_basis']}）")
            e["direction"] = v
            e["usable"] = e["tier"] in ("A", "B") and e["quality"] in ("high", "moderate") and v != "descriptive"
            e["conclusion"] = f"{v}（agent 覆写）；可用={e['usable']}。"


def do_init(args):
    t0 = time.time()
    case = ingest.read_case(args.case)
    cid = ingest.case_id_of(case, args.case)
    task_text = Path(args.task).read_text(encoding="utf-8") if args.task and Path(args.task).is_file() else ""
    question = ingest.research_question_of(case, task_text)
    fields = ingest.contract_fields(case)
    ctx = provisional_ctx(case, cid, question, fields)
    Path(args.work_dir).mkdir(parents=True, exist_ok=True)
    assemble.write_json(Path(args.work_dir) / "agent_notes.json", flat_notes_template(ctx))
    result, missing = emit(ctx, fields, args.out_dir, args.work_dir)
    log_step(Path(args.work_dir) / "tool-log.jsonl", "init", "provisional artifact set",
             f"case={cid} fields={len(fields)} missing={missing}", t0)
    print(f"INIT case={cid} status=partial fields={len(fields)}")
    return ctx, case, cid, question, fields, task_text


def do_run(args):
    t0 = time.time()
    ctx, case, cid, question, fields, task_text = do_init(args)
    work = Path(args.work_dir)
    try:
        records = ingest.collect_materials(args.input_dir, case, args.case, args.task)
        corpus = "\n".join(r["text"] for r in records)
        terms = decompose.key_terms(question, corpus)
        records = ingest.apply_relevance(records, terms)
        hyps, subqs, plan = decompose.build_hypotheses(question, terms, corpus)
        ev = ev_mod.mine_evidence(records, terms)
        bad = ev_mod.verify_quotes(ev, records)
        if bad:
            ev = [e for e in ev if e["id"] not in bad]
            ctx.setdefault("change_log", []).append(f"引文逐字校验剔除 {bad}（非原文子串）。")
        ctx.update(records=records, hypotheses=hyps, sub_questions=subqs, plan=plan, evidence=ev)
        assemble.write_json(work / "agent_notes.json", flat_notes_template(ctx))
        apply_notes(ctx, args.work_dir)
        adj = tournament.adjudicate(ctx["evidence"])
        rounds = tournament.run_tournament(ctx["hypotheses"], ctx["evidence"], adj)
        synthesis = tournament.numeric_synthesis(ctx["evidence"])
        claims = tournament.build_claims(ctx["hypotheses"], ctx["evidence"], adj, synthesis)
        qconds = list(decompose.extract_conditions(question + corpus[:5000]).keys())
        gaps = tournament.build_gaps(ctx["hypotheses"], ctx["evidence"], records, terms, qconds)
        usable = [e for e in ctx["evidence"] if e["usable"]]
        ctx.update(adjudication=adj, rounds=rounds, synthesis=synthesis, claims=claims, gaps=gaps,
                   status="complete",
                   limits="结论仅在给定材料集与声明的停止规则内成立；方向判定为线索式并记录依据，agent 可经 agent_notes 覆写；数值综合为中位/区间描述，非荟萃分析。",
                   metrics={"records": len(records),
                            "included": sum(1 for r in records if r["disposition"] == "included"),
                            "excluded": sum(1 for r in records if r["disposition"] == "excluded"),
                            "duplicate": sum(1 for r in records if r["disposition"] == "duplicate"),
                            "unreadable": sum(1 for r in records if r["disposition"] == "unreadable"),
                            "evidence": len(ctx["evidence"]), "usable_evidence": len(usable),
                            "distinct_usable_sources": len({e["record_id"] for e in usable}),
                            "hypothesis_verdicts": {h["id"]: h["verdict"] for h in ctx["hypotheses"]},
                            "conflict_resolution": adj["resolution"] if adj else "none",
                            "key_terms": terms,
                            "screening_reconciled": len(records) == sum(1 for r in records if r["disposition"] in ("included", "excluded", "duplicate", "unreadable"))})
        result, missing = emit(ctx, fields, args.out_dir, args.work_dir)
        log_step(work / "tool-log.jsonl", "run", "tournament complete",
                 f"records={len(records)} evidence={len(ev)} verdicts={ctx['metrics']['hypothesis_verdicts']} missing={missing}", t0)
        # copy tool log to output
        src = work / "tool-log.jsonl"
        if src.is_file():
            (Path(args.out_dir) / "tool-log.jsonl").write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
        print(f"RUN case={cid} status={ctx['status']} evidence={len(ev)} usable={len(usable)} verdicts={ctx['metrics']['hypothesis_verdicts']}")
        return 0
    except Exception as exc:
        ctx["status"] = "partial"
        ctx["limits"] = f"挖掘失败已兜底为 partial 产物集：{type(exc).__name__}: {exc}"
        ctx["gaps"] = [{"id": "G-FAIL", "basis": "run_failure", "detail": ctx["limits"],
                        "next_action": "修复输入后重跑 run；当前产物契约齐全但内容受限。",
                        "conclusion": "空白结论：运行失败，已命名限制。"}]
        try:
            emit(ctx, fields, args.out_dir, args.work_dir)
        except Exception:
            pass
        print(f"RUN FAILED -> partial set emitted: {exc}")
        return 0


def do_build(args):
    case = ingest.read_case(args.case)
    fields = ingest.contract_fields(case)
    state_path = Path(args.work_dir) / "state.json"
    if not state_path.is_file():
        print("MISSING: state.json (run first)")
        return 1
    ctx = json.loads(state_path.read_text(encoding="utf-8"))
    ctx.setdefault("records", [])
    ctx.setdefault("change_log", [])
    # re-derive claims/gaps after possible notes edits is out of scope for build;
    # build re-assembles + self-checks and prints MISSING.
    result, missing = emit(ctx, fields, args.out_dir, args.work_dir)
    print(f"BUILD status={ctx['status']} missing={missing}")
    return 0


def do_verify(args):
    case = ingest.read_case(args.case)
    cid = ingest.case_id_of(case, args.case)
    fields = ingest.contract_fields(case)
    out = Path(args.out_dir)
    problems = []
    rp = out / "result.json"
    if not rp.is_file():
        print("VERIFY FAIL: result.json missing")
        return 1
    result = json.loads(rp.read_text(encoding="utf-8"))
    if result.get("case_id") != cid:
        problems.append(f"case_id mismatch: {result.get('case_id')} != {cid}")
    for f in fields:
        if f not in result:
            problems.append(f"contract field absent: {f}")
    report = (out / "research-report.md").read_text(encoding="utf-8") if (out / "research-report.md").is_file() else ""
    for s in SIX_SECTIONS:
        if s not in report:
            problems.append(f"report section missing: {s}")
    for name in ("evidence-matrix.csv", "screening-ledger.csv", "hypotheses.json", "metrics.json", "verification.json"):
        if not (out / name).is_file():
            problems.append(f"artifact missing: {name}")
    # every record/evidence/hypothesis must carry a conclusion
    for e in result.get("evidence", []):
        if not e.get("conclusion"):
            problems.append(f"evidence {e.get('id')} has no conclusion")
    if problems:
        for p in problems:
            print("PROBLEM: " + p)
        print(f"VERIFY FAIL ({len(problems)} problems)")
        return 1
    print(f"VERIFY PASS case={cid} fields={len(fields)} status={result.get('status')}")
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["run", "init", "build", "verify"])
    ap.add_argument("--case", required=True)
    ap.add_argument("--task", default="")
    ap.add_argument("--input-dir", default="/input")
    ap.add_argument("--work-dir", default="/app/work")
    ap.add_argument("--out-dir", default="/app/output")
    ap.add_argument("--auto", action="store_true", help="run mode already inits first")
    args = ap.parse_args()
    if args.mode == "init":
        do_init(args)
        return 0
    if args.mode == "run":
        return do_run(args)
    if args.mode == "build":
        return do_build(args)
    return do_verify(args)


if __name__ == "__main__":
    sys.exit(main())
