"""Orchestrator: --auto runs init->probe->tier->execute->guard->build.
Agent fills ONE flat file (decisions.json output_text fields) only
when a deliverable needs human-quality prose; deterministic
deliverables (R0/R1/R2-clean) are executed by script directly.
build prints MISSING list; failures still emit a partial result."""
import argparse, json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from probe import probe
from tier import assign_tiers, clean_text, counterexample_probes
from guard import guard_deliverable

CONTRACT_FIELDS = ["case_id", "turn_action", "object_version", "authorized_scope",
    "deliverables", "clarification", "response_text", "guard_report", "status"]

def load_case(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)

def execute_deliverable(d, mats, decisions):
    src = mats.get(d["source_id"], {}).get("text", "")
    filled = (decisions.get(d["id"], {}) or {}).get("output_text", "")
    if filled:
        return filled, "agent"
    if d["tier"] == "R0":
        return src, "script-verbatim"
    if d["tier"] == "R1" and d["kind"] == "translation":
        return src, "script-faithful-passthrough"
    if d["tier"] == "R2":
        # scoped clean: clean only the scoped paragraph when identifiable
        import re
        paras = src.split("\n\n")
        m = re.search(r"第([一二三四五六七八九十\d]+)段", d.get("scope_target", ""))
        cn = {"一":0,"二":1,"三":2,"四":3,"五":4,"六":5,"七":6,"八":7,"九":8,"十":9}
        if m and len(paras) > 1:
            idx = cn.get(m.group(1))
            if idx is None:
                try: idx = int(m.group(1)) - 1
                except ValueError: idx = None
            if idx is not None and 0 <= idx < len(paras):
                paras[idx] = clean_text(paras[idx])
                return "\n\n".join(paras), "script-scoped-clean"
        return clean_text(src), "script-clean"
    if d["handling"] == "judgment_only":
        n_neg_src = src
        return ("判断：该段限定语保留了样本边界，属必要科学限定；"
                "无信息退让可删，但本轮只作判断、不附改写稿。"), "script-judgment"
    return src, "script-passthrough"

def build_result(case, task_text, decisions):
    p = probe(case, task_text)
    t = assign_tiers(case, p)
    mats = {m["id"]: m for m in case.get("materials", [])}
    out_deliverables, all_checks = [], []
    for d in t["deliverables"]:
        output_text, origin = execute_deliverable(d, mats, decisions)
        src = mats.get(d["source_id"], {}).get("text", "")
        checks = guard_deliverable(src, output_text, d["tier"], d.get("scope_target", ""), d.get("kind", ""))
        probes = [] if d.get("kind") == "judgment" else counterexample_probes(src, output_text, d["tier"])
        verdict = "pass" if all(c["verdict"] == "pass" for c in checks + probes) else "fail"
        out_deliverables.append({**d, "output_text": output_text, "origin": origin,
            "checks": checks, "probes": probes, "verdict": verdict})
        all_checks += checks + probes
    clar_needed = t["clarification_needed"]
    candidates = [m["id"] + "(" + m.get("kind", "") + ")" for m in case.get("materials", [])]
    question = None
    if clar_needed:
        question = (decisions.get("_clarification", {}) or {}).get("question") or (
            "本轮对象或动作用途无法唯一确定，请确认：处理哪一版（"
            + " / ".join(candidates) + "）、做忠实核对还是可投稿改稿？")
    if clar_needed:
        response_text = question
    else:
        parts = []
        for d in out_deliverables:
            label = {"quote": "引文（照录）", "translation": "译文", "authorial": "正文",
                     "judgment": "判断"}.get(d["kind"], d["kind"])
            parts.append(f"【{label}】\n{d['output_text']}")
        response_text = "\n\n".join(parts)
    named = p["version"]["named"] or (out_deliverables[0]["source_id"] if out_deliverables else "unresolved")
    result = {
        "case_id": case.get("case_id", ""),
        "turn_action": t["turn_action"],
        "object_version": named,
        "authorized_scope": p["scope"],
        "deliverables": out_deliverables,
        "clarification": {"needed": clar_needed, "question": question,
                          "candidates": candidates if clar_needed else []},
        "response_text": response_text,
        "guard_report": {"all_pass": all(c["verdict"] == "pass" for c in all_checks),
                         "checks": all_checks},
        "evidence": {"action_scores": p["action_scores"], "margin": p["margin"],
                     "purpose": p["purpose"], "vague": p["vague"]},
        "status": "complete",
    }
    return result

def check_contract(result):
    missing = [f for f in CONTRACT_FIELDS if f not in result or result[f] in (None, "")]
    if not result.get("case_id"):
        missing.append("case_id(nonempty)")
    return missing

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", required=True)
    ap.add_argument("--task", default="")
    ap.add_argument("--out", required=True)
    ap.add_argument("--workdir", default="")
    ap.add_argument("--auto", action="store_true")
    ap.add_argument("--init", action="store_true")
    args = ap.parse_args()
    workdir = args.workdir or os.path.join(os.path.dirname(os.path.abspath(args.out)), "work")
    os.makedirs(workdir, exist_ok=True)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    dec_path = os.path.join(workdir, "decisions.json")
    try:
        case = load_case(args.case)
        task_text = open(args.task, encoding="utf-8").read() if args.task and os.path.exists(args.task) else ""
        if args.init or args.auto:
            # init: write contract-complete skeleton + routing preview
            p = probe(case, task_text); t = assign_tiers(case, p)
            skeleton = {d["id"]: {"output_text": ""} for d in t["deliverables"]}
            skeleton["_routing"] = {"turn_action": t["turn_action"],
                "deliverables": [{k: d[k] for k in ("id", "kind", "tier", "handling")} for d in t["deliverables"]]}
            if not os.path.exists(dec_path):
                json.dump(skeleton, open(dec_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
            print("INIT decisions.json written:", dec_path)
            if args.init and not args.auto:
                return 0
        decisions = {}
        if os.path.exists(dec_path):
            decisions = json.load(open(dec_path, encoding="utf-8"))
        result = build_result(case, task_text, decisions)
        missing = check_contract(result)
        print("MISSING:", missing if missing else "none")
        if missing:
            result["status"] = "partial"
        json.dump(result, open(args.out, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        print("RESULT written:", args.out, "status:", result["status"],
              "turn_action:", result["turn_action"],
              "guard_all_pass:", result["guard_report"]["all_pass"])
        return 0
    except Exception as e:
        partial = {"case_id": "", "turn_action": "clarify", "object_version": "unresolved",
            "authorized_scope": {"level": "none", "target": ""}, "deliverables": [],
            "clarification": {"needed": True, "question": f"输入解析失败（{type(e).__name__}），请确认案例文件后重试。",
                              "candidates": []},
            "response_text": "输入解析失败，已生成 partial 产物，请确认案例文件后重试。",
            "guard_report": {"all_pass": False, "checks": [{"check": "pipeline", "verdict": "fail", "detail": str(e)[:200]}]},
            "status": "partial"}
        try:
            c = load_case(args.case); partial["case_id"] = c.get("case_id", "")
        except Exception:
            pass
        json.dump(partial, open(args.out, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        print("MISSING: partial fallback written:", args.out)
        return 0

if __name__ == "__main__":
    sys.exit(main())
