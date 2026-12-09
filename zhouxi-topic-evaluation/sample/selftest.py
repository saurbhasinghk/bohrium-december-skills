#!/usr/bin/env python3
"""Self-test for the zhouxi portfolio decision engine.

Covers: main planted case (advance/revise/abandon + portfolio),
negation constraints, substring traps, year/novelty provenance,
encoding damage, resource-missing premises, extreme-risk topics,
the agent fill.tsv path, determinism, tamper detection, and the
no-source-records partial path.
"""
import json, shutil, subprocess, sys, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parent / "scripts" / "portfolio_eval.py"
sys.path.insert(0, str(SCRIPT.parent))
import portfolio_eval as pe

fails = []
def chk(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (f" [{detail}]" if detail and not cond else ""))
    if not cond:
        fails.append(name)

def run(*args):
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True)

tmp = Path(tempfile.mkdtemp(prefix="zx31-"))
out, work = tmp / "out", tmp / "work"
r = run("auto", "--case", str(HERE / "example-input" / "case.json"),
        "--out-dir", str(out), "--work-dir", str(work))
print(r.stdout)
chk("main run exit 0", r.returncode == 0, r.stderr[-500:])
rep = json.loads((out / "report.json").read_text())
res = json.loads((out / "result.json").read_text())
T = {t["id"]: t for t in rep["topics"]}

chk("6 topics mined", len(T) == 6, str(list(T)))
chk("5 source records (protocol/constraints not records)", len(rep["records"]) == 5, str(len(rep["records"])))
chk("screening 1240/210/5", rep["search_scope"]["screening"] == {"identified": 1240, "screened": 210, "included": 5},
    str(rep["search_scope"]["screening"]))
chk("T1 advance + selected", T["T1"]["decision"] == "advance" and T["T1"]["portfolio_status"] == "selected")
chk("T1 EV positive", T["T1"]["expected_value"] > 0)
chk("T1 significance 5 (beneficiaries + quantified 12% cost)", T["T1"]["significance"] == 5)
# year / novelty provenance: T2 delta is covered by the 2024 source
chk("T2 covered by 2024 source (year provenance)",
    T["T2"]["covered"] and T["T2"]["closest_prior_work"][0]["year"] == 2024
    and T["T2"]["closest_prior_work"][0]["delta_containment"] >= 0.6,
    str(T["T2"]["closest_prior_work"][:1]))
chk("T2 abandon, novelty <=1", T["T2"]["decision"] == "abandon" and T["T2"]["novelty"] <= 1)
# resource missing
chk("T3 data premise missing -> abandon", T["T3"]["premises"]["data_access"]["status"] == "missing" and T["T3"]["decision"] == "abandon")
chk("factory-data contradiction does not bind T1", T["T1"]["premises"]["data_access"]["status"] == "evidenced")
chk("T5 compute premise missing", T["T5"]["premises"]["compute"]["status"] == "missing")
chk("T5 data evidenced via database sentence", T["T5"]["premises"]["data_access"]["status"] == "evidenced")
# extreme risk
chk("T5 extreme risk flagged + abandon", T["T5"]["extreme_risk"] and T["T5"]["decision"] == "abandon")
chk("T3 extreme risk (dead-end p>=0.8 impact 5)", T["T3"]["extreme_risk"])
# vague topic: revise (not a pending bucket), gaps named, novelty capped (ungrounded delta)
chk("T4 revise with 3 named gaps", T["T4"]["decision"] == "revise" and T["T4"]["sharpening_gaps"] == ["variables", "baseline", "falsifiable"],
    str(T["T4"]["sharpening_gaps"]))
chk("T4 novelty capped <=2 (ungrounded delta)", T["T4"]["novelty"] <= 2)
chk("MISSING lines printed for T4", "MISSING T4.variables" in r.stdout)
# negation constraint
chk("T6 negated delta -> none_found + abandon", T["T6"]["delta_negated"] and T["T6"]["delta_type"] == "none_found" and T["T6"]["decision"] == "abandon")
# portfolio + contract
chk("portfolio selects only T1 under budget 6", rep["portfolio"]["selected"] == ["T1"] and rep["portfolio"]["budget"] == 6.0)
chk("disposition 1/1/4 conserved", rep["counts"] == {"topics_total": 6, "advance": 1, "revise": 1, "abandon": 4}, str(rep["counts"]))
chk("every topic has milestones + kill criteria", all(t["milestones"] and t["kill_criteria"] for t in rep["topics"]))
chk("Chinese contract fields filled, planted unfillable null",
    res["选题组合"] is not None and res["情景期望值"] is not None and res["journal_submission_id"] is None
    and res["unfilled_contract_fields"] == ["journal_submission_id"] and res["status"] == "partial")
chk("conflict S(2024 ML) vs S(2025 generative) registered",
    any({c["source_a"], c["source_b"]} == {"S2", "S4"} for c in rep["conflicts"]), str(rep["conflicts"]))
chk("verify PASS in auto output", "SELF_CHECK: PASS" in r.stdout)

# substring traps (unit): token containment must never fire on substrings
chk("substring trap: 'art' not in 'particular article'",
    pe.containment(pe.token_set("art screening"), pe.token_set("particular article said available")) == 0.0)
chk("substring trap: 'ai' not in 'said available'",
    pe.containment({"ai"}, pe.token_set("said available")) == 0.0)
chk("CJK bigram trap: 新颖性不足 does not contain 创新 bigram",
    "创新" not in pe.token_set("该方法新颖性不足"))
chk("negation unit", pe.has_negation("This topic does not propose a new method") and pe.has_negation("本选题不采用新方法，仅复现已有工作"))
chk("year extraction", pe.first_year("published in 2024, citing 2019 work") == 2019)

# agent fill.tsv path: sharpen T4 and ground its delta -> gaps close
fill = work / "fill.tsv"
txt = fill.read_text()
txt = txt.replace("T4\tvariables\t\n", "T4\tvariables\tThe outcome variable is power conversion efficiency measured weekly.\n")
txt = txt.replace("T4\tbaseline\t\n", "T4\tbaseline\tWe compare against the standard silicon baseline on the same cells.\n")
txt = txt.replace("T4\tfalsifiable\t\n", "T4\tfalsifiable\tThe claim fails if efficiency is not improved by at least 3% versus baseline.\n")
txt = txt.replace("T4\tdelta_statement\t\n",
                  "T4\tdelta_statement\tWe propose a novel active-learning loop coupling robotic synthesis with stability screening.\n")
fill.write_text(txt)
r2 = run("build", "--case", str(HERE / "example-input" / "case.json"),
         "--out-dir", str(out), "--work-dir", str(work))
rep2 = json.loads((out / "report.json").read_text())
T2d = {t["id"]: t for t in rep2["topics"]}
chk("fill path: T4 gaps closed after agent edit", T2d["T4"]["sharpening_gaps"] == [], str(T2d["T4"]["sharpening_gaps"]))
chk("fill path: no MISSING T4 lines", "MISSING T4" not in r2.stdout)
chk("fill path: T4 decision recomputed (still one of advance/revise/abandon)",
    T2d["T4"]["decision"] in ("advance", "revise", "abandon"))

# determinism
b1 = (out / "result.json").read_bytes()
run("build", "--case", str(HERE / "example-input" / "case.json"), "--out-dir", str(out), "--work-dir", str(work))
chk("deterministic rerun (byte-identical result.json)", (out / "result.json").read_bytes() == b1)

# tamper detection
rep3 = json.loads((out / "report.json").read_text())
rep3["topics"][0]["expected_value"] = 99.99
(out / "report.json").write_text(json.dumps(rep3, ensure_ascii=False))
r3 = run("verify", "--case", str(HERE / "example-input" / "case.json"), "--out-dir", str(out), "--work-dir", str(work))
chk("tampered EV fails verify", r3.returncode == 1 and "SELF_CHECK: FAIL" in r3.stdout)

# encoding damage: invalid UTF-8 material -> tolerant partial, no crash
case_dir = tmp / "enc-case"; case_dir.mkdir()
(case_dir / "case.json").write_text(json.dumps({"case_id": "ENC-1", "output_contract": {"fields": ["选题评估", "status"]}}))
(case_dir / "task.md").write_text(
    "# Task\n\n### T1 Encoded topic\n\nThe object is test cells. The outcome variable is efficiency. "
    "We compare against the standard baseline. The claim fails if efficiency is below 10%. "
    "We propose a novel screening method for test cells.\n", encoding="utf-8")
(case_dir / "sources.md").write_bytes(b"## S1 Broken record (2023)\n\nThe method is \xff\xfe\x80\x81 broken bytes \x93\x94 "
                                      b"for screening test cells with evaluation accuracy reported.\n" * 3)
r4 = run("auto", "--case", str(case_dir / "case.json"), "--out-dir", str(tmp / "enc-out"), "--work-dir", str(tmp / "enc-work"))
rep4 = json.loads((tmp / "enc-out" / "report.json").read_text())
chk("encoding damage reported, artifacts still produced",
    any("encoding damaged" in p for p in rep4["problems"]) and (tmp / "enc-out" / "result.json").exists(), str(rep4["problems"]))
chk("encoding case still decides every topic", all(t["decision"] in ("advance", "revise", "abandon") for t in rep4["topics"]))

# no source records: novelty cannot_assess, honest partial, decision=revise
case2 = tmp / "norec-case"; case2.mkdir()
(case2 / "case.json").write_text(json.dumps({"case_id": "NOREC-1", "output_contract": {"fields": ["新颖性评估", "status"]}}))
(case2 / "task.md").write_text(
    "# Task\n\n### T1 Lonely topic\n\nThe object is test cells. The outcome variable is efficiency. "
    "We compare against the standard baseline. The claim fails if efficiency is below 10%. "
    "We propose a novel screening method for test cells. The dataset is publicly available.\n", encoding="utf-8")
r5 = run("auto", "--case", str(case2 / "case.json"), "--out-dir", str(tmp / "norec-out"), "--work-dir", str(tmp / "norec-work"))
rep5 = json.loads((tmp / "norec-out" / "report.json").read_text())
t5 = rep5["topics"][0]
chk("no records -> novelty cannot_assess (not zero, not invented)", t5["novelty"] is None and t5["novelty_status"] == "cannot_assess")
chk("no records -> revise + partial status", t5["decision"] == "revise" and rep5["status"] == "partial")

# extreme-risk EV path: high p_succ override cannot rescue a covered delta
case3 = tmp / "extreme-case"; shutil.copytree(HERE / "example-input", case3)
r6 = run("auto", "--case", str(case3 / "case.json"), "--out-dir", str(tmp / "ex-out"), "--work-dir", str(tmp / "ex-work"))
fill6 = tmp / "ex-work" / "fill.tsv"
f6 = fill6.read_text() + "T2\tp_success\t0.9\nT2\tnovelty\t5\n"
fill6.write_text(f6)
run("build", "--case", str(case3 / "case.json"), "--out-dir", str(tmp / "ex-out"), "--work-dir", str(tmp / "ex-work"))
rep6 = json.loads((tmp / "ex-out" / "report.json").read_text())
t6 = {t["id"]: t for t in rep6["topics"]}["T2"]
chk("covered delta stays abandon even with optimistic fill overrides", t6["decision"] == "abandon" and t6["covered"])

print(f"\n{len(fails)} failures" if fails else "\nALL PASS")
sys.exit(1 if fails else 0)
