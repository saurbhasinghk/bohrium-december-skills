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
chk("year extraction is first-in-text, not minimum cited year",
    pe.first_year("published in 2024, citing 2019 work") == 2024)
chk("record year prefers the title-line year over cited years",
    pe.record_year("## S9 New method (2024)\n\nIt improves over the 2019 baseline.") == 2024)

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


# ---------------- v2 defect-fix regressions ----------------
# overwrite guard: a degraded run must not destroy a good result
good_bytes = (tmp / "ex-out" / "result.json").read_bytes()
rG = run("auto", "--case", str(tmp / "does-not-exist" / "case.json"),
         "--out-dir", str(tmp / "ex-out"), "--work-dir", str(tmp / "ex-work"))
chk("guard: misdirected case refused, good result intact",
    rG.returncode == 2 and (tmp / "ex-out" / "result.json").read_bytes() == good_bytes, rG.stderr[-200:])
empty_dir = tmp / "empty-case"; empty_dir.mkdir(exist_ok=True)
(empty_dir / "case.json").write_text("{}")
rG2 = run("auto", "--case", str(empty_dir / "case.json"),
          "--out-dir", str(tmp / "ex-out"), "--work-dir", str(tmp / "ex-work"))
chk("guard: empty-input run refused, good result intact",
    rG2.returncode == 2 and (tmp / "ex-out" / "result.json").read_bytes() == good_bytes)

# contract robustness: case_id/problems/sources fields, dict-style fields, BOM
case4 = tmp / "contract-case"; shutil.copytree(HERE / "example-input", case4)
c4 = json.loads((case4 / "case.json").read_text())
c4["output_contract"]["fields"] += ["case_id", "problems", "sources", "选题定义", "文献比较", "资源前提", "证据回链"]
(case4 / "case.json").write_text(json.dumps(c4, ensure_ascii=False))
rC = run("auto", "--case", str(case4 / "case.json"), "--out-dir", str(tmp / "c-out"), "--work-dir", str(tmp / "c-work"))
resC = json.loads((tmp / "c-out" / "result.json").read_text())
chk("contract: case_id field keeps the real case_id (not corrupted)",
    resC["case_id"] == "SAMPLE-ZX31-1" and rC.returncode == 0, str(resC.get("case_id"))[:60])
chk("contract: problems/sources/meta fields fill consistently (verify passes)",
    "SELF_CHECK: PASS" in rC.stdout and resC["unfilled_contract_fields"] == ["journal_submission_id"])
chk("contract: Chinese field variants reach their content",
    all(resC[k] is not None for k in ("选题定义", "文献比较", "资源前提", "证据回链")))
c4["output_contract"] = {"fields": [{"name": "选题评估"}, {"name": "status"}]}
(case4 / "case.json").write_bytes(b"\xef\xbb\xbf" + json.dumps(c4, ensure_ascii=False).encode("utf-8"))
rC2 = run("auto", "--case", str(case4 / "case.json"), "--out-dir", str(tmp / "c2-out"), "--work-dir", str(tmp / "c2-work"))
resC2 = json.loads((tmp / "c2-out" / "result.json").read_text()) if (tmp / "c2-out" / "result.json").exists() else {}
chk("contract: dict-style fields + BOM case.json parse cleanly",
    rC2.returncode == 0 and resC2.get("case_id") == "SAMPLE-ZX31-1" and resC2.get("选题评估") is not None, rC2.stderr[-200:])

# crash guards: non-dict case.json, string JSON material, textless PDF
case5 = tmp / "crash-case"; case5.mkdir(exist_ok=True)
(case5 / "case.json").write_text('[{"case_id": "X"}]')
(case5 / "task.md").write_text("# T\n\n### T1 Topic\n\nThe object is cells. The outcome variable is efficiency. "
    "We compare against the standard baseline. The claim fails if efficiency is below 10%. We propose a novel method.\n")
(case5 / "extra.json").write_text('"just a string"')
(case5 / "scan.pdf").write_bytes(b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n")
rX = run("auto", "--case", str(case5 / "case.json"), "--out-dir", str(tmp / "x-out"), "--work-dir", str(tmp / "x-work"))
repX = json.loads((tmp / "x-out" / "report.json").read_text()) if (tmp / "x-out" / "report.json").exists() else {}
chk("crash guards: artifacts produced, textless PDF named, status partial",
    bool(repX) and any("no extractable text layer" in p for p in repX["problems"]) and repX["status"] == "partial",
    str(repX.get("problems")))

# mining completeness: sources inside task.md + inline case.json sources + budget in task.md
case6 = tmp / "taskmd-case"; case6.mkdir(exist_ok=True)
(case6 / "case.json").write_text(json.dumps({"case_id": "TM-1", "output_contract": {"fields": ["选题评估", "新颖性评估", "status"]}}))
(case6 / "task.md").write_text("# Task\n\nThe portfolio budget is 2 resource units for this cycle.\n\n## Source records\n\n"
    "## S1 Prior lifetime model (2024)\n\nThe task is lifetime prediction for test cells. The method is a machine learning model "
    "that predicts lifetime from degradation curves. Data are curves from 100 cells. Evaluation reports accuracy on held-out cells. "
    "Results show the model significantly improved accuracy.\n\n## Candidate topics\n\n### T1 New lifetime model\n\n"
    "The object is test cells. The outcome variable is predicted lifetime. We compare against linear regression as baseline. "
    "The claim fails if accuracy is below 80%. We propose a machine learning model that predicts lifetime from degradation curves. "
    "The dataset is publicly available.\n")
rM = run("auto", "--case", str(case6 / "case.json"), "--out-dir", str(tmp / "m-out"), "--work-dir", str(tmp / "m-work"))
repM = json.loads((tmp / "m-out" / "report.json").read_text())
chk("mining: task.md source records mined, budget parsed from task.md",
    len(repM["records"]) == 1 and repM["portfolio"]["budget"] == 2.0 and repM["topics"][0]["covered"],
    f"records={len(repM['records'])} budget={repM['portfolio']['budget']}")
case7 = tmp / "inline-case"; case7.mkdir(exist_ok=True)
(case7 / "case.json").write_text(json.dumps({"case_id": "INL-1", "output_contract": {"fields": ["选题评估", "新颖性评估", "status"]},
    "sources": [{"title": "Prior lifetime model (2024)", "task": "lifetime prediction",
                 "method": "machine learning model that predicts lifetime from degradation curves",
                 "data": "curves from 100 cells", "evaluation": "accuracy on held-out cells",
                 "conclusion": "significantly improved accuracy"}],
    "topics": [{"id": "T1", "title": "New lifetime model",
                "body": "The object is test cells. The outcome variable is predicted lifetime. We compare against linear "
                        "regression as baseline. The claim fails if accuracy is below 80%. We propose a machine learning "
                        "model that predicts lifetime from degradation curves. The dataset is publicly available."}]}))
(case7 / "task.md").write_text("# Task\n\nEvaluate the topic in case.json against the sources in case.json.\n")
rI = run("auto", "--case", str(case7 / "case.json"), "--out-dir", str(tmp / "i-out"), "--work-dir", str(tmp / "i-work"))
repI = json.loads((tmp / "i-out" / "report.json").read_text())
chk("mining: inline case.json sources mined with year provenance",
    len(repI["records"]) == 1 and repI["records"][0]["year"] == 2024 and repI["topics"][0]["novelty"] is not None)

# decision correctness: negation-then-delta, premise specificity, override validation
case8 = tmp / "neg-case"; shutil.copytree(HERE / "example-input", case8)
t8 = (case8 / "task.md").read_text().replace(
    "We propose a novel early-warning model that couples halide-migration kinetics with humidity cycling, unlike existing lifetime models that assume constant humidity.",
    "We do not propose a new method for data collection. We propose a novel early-warning model that couples halide-migration kinetics with humidity cycling, unlike existing lifetime models that assume constant humidity.")
(case8 / "task.md").write_text(t8)
run("auto", "--case", str(case8 / "case.json"), "--out-dir", str(tmp / "n-out"), "--work-dir", str(tmp / "n-work"))
repN = json.loads((tmp / "n-out" / "report.json").read_text())
tN = {t["id"]: t for t in repN["topics"]}["T1"]
chk("negation: earlier negated sentence does not kill a later grounded delta",
    tN["delta_type"] != "none_found" and tN["decision"] == "advance", f"{tN['delta_type']}/{tN['decision']}")
case9 = tmp / "ethics-case"; case9.mkdir(exist_ok=True)
(case9 / "case.json").write_text(json.dumps({"case_id": "ETH-1", "output_contract": {"fields": ["选题评估", "status"]}}))
(case9 / "task.md").write_text("# T\n\n### T1 Animal study topic\n\nThe object is mice in animal experiments. The outcome variable is survival. "
    "We compare against the standard baseline. The claim fails if survival is below 50%. We propose a novel dosing method for animal experiments. "
    "Ethics approval for animal experiments is pending.\n\n### T2 Materials topic\n\nThe object is test cells. The outcome variable is efficiency. "
    "We compare against the standard baseline. The claim fails if efficiency is below 10%. We propose a novel screening method for test cells. "
    "The dataset is publicly available.\n")
(case9 / "constraints.md").write_text("# Constraints\n\nThe ethics approval for animal experiments was rejected by the committee.\n")
run("auto", "--case", str(case9 / "case.json"), "--out-dir", str(tmp / "e-out"), "--work-dir", str(tmp / "e-work"))
repE = json.loads((tmp / "e-out" / "report.json").read_text())
TE = {t["id"]: t for t in repE["topics"]}
chk("premise specificity: animal-ethics rejection binds only the animal topic",
    TE["T1"]["premises"]["ethics_compliance"]["status"] == "missing" and TE["T2"]["premises"]["ethics_compliance"]["status"] != "missing",
    f"T1={TE['T1']['premises']['ethics_compliance']['status']} T2={TE['T2']['premises']['ethics_compliance']['status']}")

# fill round-trip: numeric overrides survive build; invalid overrides rejected; spaces accepted
case10 = tmp / "fill-case"; shutil.copytree(HERE / "example-input", case10)
run("auto", "--case", str(case10 / "case.json"), "--out-dir", str(tmp / "f-out"), "--work-dir", str(tmp / "f-work"))
f10 = tmp / "f-work" / "fill.tsv"
f10.write_text(f10.read_text() + "T1\tresource_cost\t1.5\nT1\tmitigation_scoop\tCUSTOM MITIGATION\n"
               "T3\tpremise_data_access\tok\nT1\tdelta_type\tbanana\nT2\tresource_cost\t-5\n"
               "T4 variables The outcome variable is efficiency measured weekly.\n")
run("build", "--case", str(case10 / "case.json"), "--out-dir", str(tmp / "f-out"), "--work-dir", str(tmp / "f-work"))
repF = json.loads((tmp / "f-out" / "report.json").read_text())
TF = {t["id"]: t for t in repF["topics"]}
chk("fill: numeric + mitigation overrides survive the build round-trip",
    TF["T1"]["resource_cost"] == 1.5 and "CUSTOM MITIGATION" in TF["T1"]["risks"][0]["mitigation"])
chk("fill: invalid premise/delta_type/cost overrides rejected, draft kept",
    TF["T3"]["premises"]["data_access"]["status"] == "missing" and TF["T3"]["decision"] == "abandon"
    and TF["T1"]["delta_type"] != "banana" and TF["T2"]["resource_cost"] > 0)
chk("fill: space-separated line accepted (T4 variables gap closed)",
    "variables" not in TF["T4"]["sharpening_gaps"], str(TF["T4"]["sharpening_gaps"]))
# novelty override cannot invent novelty with zero records
f5 = tmp / "norec-work" / "fill.tsv"
f5.write_text(f5.read_text() + "T1\tnovelty\t5\n")
run("build", "--case", str(case2 / "case.json"), "--out-dir", str(tmp / "norec-out"), "--work-dir", str(tmp / "norec-work"))
rep5b = json.loads((tmp / "norec-out" / "report.json").read_text())
chk("fill: novelty override ignored with zero source records (cannot_assess kept)",
    rep5b["topics"][0]["novelty"] is None and rep5b["topics"][0]["decision"] == "revise")

# verify robustness: tampered selection FAILs cleanly, no traceback
repT = json.loads((tmp / "f-out" / "report.json").read_text())
repT["portfolio"]["selected"] = ["T99"]
(tmp / "f-out" / "report.json").write_text(json.dumps(repT, ensure_ascii=False))
rT = run("verify", "--case", str(case10 / "case.json"), "--out-dir", str(tmp / "f-out"), "--work-dir", str(tmp / "f-work"))
chk("verify: tampered selection FAILs cleanly (no traceback)",
    rT.returncode == 1 and "SELF_CHECK: FAIL" in rT.stdout and "Traceback" not in rT.stderr)

# Chinese end-to-end: covered delta abandoned, true novelty advances, screening mined
case11 = tmp / "zh-case"; case11.mkdir(exist_ok=True)
(case11 / "case.json").write_text(json.dumps({"case_id": "ZH-1", "output_contract": {"fields": ["选题评估", "排名", "新颖性评估", "可行性核查", "决策结论", "status"]}}, ensure_ascii=False))
(case11 / "task.md").write_text("# 任务\n\n## 候选选题\n\n### T1 湿度触发相分离预警模型\n\n研究对象是85%相对湿度下老化的封装钙钛矿太阳能电池。结局变量为效率损失20%所需时间，每周测量。对照基线为标准阿伦尼乌斯外推基线。失败条件：若预测误差未比基线至少降低25%则判定失败。我们提出一种新方法，将卤化物迁移动力学与湿度循环耦合，区别于假设恒定湿度的已有寿命模型。开放老化数据集可下载。模块提前失效使电站运营商损失12%的装机价值，工程师负担加重。\n\n### T2 机器学习寿命预测\n\n研究对象是具有退化曲线的钙钛矿电池。结局变量为预测寿命小时数。对照基线为线性回归。失败条件：若留出集准确率不低于80%未达成则失败。我们提出一种机器学习模型，根据退化曲线和组分特征预测钙钛矿电池寿命。退化数据集公开可获取。\n")
(case11 / "sources.md").write_text("# 文献记录\n\n检索协议：检索式：钙钛矿寿命预测。检出500条，初筛120条，纳入2条。\n\n## S1 阿伦尼乌斯寿命外推研究 (2022)\n\n任务是根据加速老化试验估计钙钛矿电池寿命。方法为高温老化数据的阿伦尼乌斯外推。数据来自40个老化批次的每周效率测量。评价指标为效率损失20%时间的预测误差。结果表明阿伦尼乌斯外推假设恒定湿度，忽略湿度驱动退化。局限：湿度循环效应仍未解决，未来工作应建模湿度触发相分离。\n\n## S2 机器学习寿命预测研究 (2024)\n\n任务是根据退化数据预测钙钛矿电池寿命。方法为机器学习模型，根据退化曲线和组分特征预测钙钛矿电池寿命。数据为3000个电池的退化曲线与组分特征。评价为留出集预测准确率。结果表明机器学习模型显著提高寿命预测准确率。\n")
(case11 / "constraints.md").write_text("# 约束场景\n\n本周期组合预算为6个资源单位。项目时间窗口为9个月，团队具备钙钛矿老化实验经验。材料实验无需伦理审批，老化测试设备可用。\n")
rZ = run("auto", "--case", str(case11 / "case.json"), "--out-dir", str(tmp / "z-out"), "--work-dir", str(tmp / "z-work"))
repZ = json.loads((tmp / "z-out" / "report.json").read_text())
TZ = {t["id"]: t for t in repZ["topics"]}
chk("ZH e2e: copied delta covered by 2024 source -> abandon; true novelty advances",
    TZ["T2"]["covered"] and TZ["T2"]["decision"] == "abandon" and TZ["T1"]["decision"] == "advance",
    f"T1={TZ['T1']['decision']} T2={TZ['T2']['decision']}")
chk("ZH e2e: screening counts mined (500/120/2)",
    repZ["search_scope"]["screening"] == {"identified": 500, "screened": 120, "included": 2},
    str(repZ["search_scope"]["screening"]))

# ---------------- v3: result <-> report cross-check regressions ----------------
# verify must catch hand edits to result.json (replay drift), not only
# report.json-internal inconsistency: each derived field in result.json
# is compared against values recomputed from report.json topics.
run("auto", "--case", str(HERE / "example-input" / "case.json"),
    "--out-dir", str(tmp / "xchk-out"), "--work-dir", str(tmp / "xchk-work"))
xres_path = tmp / "xchk-out" / "result.json"
xgood = json.loads(xres_path.read_text())
def xverify():
    return run("verify", "--case", str(HERE / "example-input" / "case.json"),
               "--out-dir", str(tmp / "xchk-out"), "--work-dir", str(tmp / "xchk-work"))
def xwrite(obj):
    xres_path.write_text(json.dumps(obj, ensure_ascii=False, indent=2))
import copy as _copy
rX0 = xverify()
chk("xcheck: untouched result passes verify", rX0.returncode == 0 and "SELF_CHECK: PASS" in rX0.stdout)
_x = _copy.deepcopy(xgood); _x["情景期望值"][0]["expected_value"] = 99.99; xwrite(_x)
rX1 = xverify()
chk("xcheck: result EV edited to 99.99 fails verify (exit 1)",
    rX1.returncode == 1 and "FAIL result EV matches report recomputation" in rX1.stdout, rX1.stdout[-300:])
_x = _copy.deepcopy(xgood); _x["排名"] = [_x["排名"][1], _x["排名"][0]] + _x["排名"][2:]; xwrite(_x)
rX2 = xverify()
chk("xcheck: result ranking order swapped fails verify",
    rX2.returncode == 1 and "FAIL result ranking matches report recomputation" in rX2.stdout)
_x = _copy.deepcopy(xgood); _x["排名"].append("T99"); xwrite(_x)
rX3 = xverify()
chk("xcheck: result ranking appended T99 fails verify",
    rX3.returncode == 1 and "FAIL result ranking matches report recomputation" in rX3.stdout)
_x = _copy.deepcopy(xgood); _x["选题组合"]["selected"] = ["T3"]; xwrite(_x)
rX4 = xverify()
chk("xcheck: result selected tampered fails verify",
    rX4.returncode == 1 and "FAIL result selected matches report recomputation" in rX4.stdout)
_x = _copy.deepcopy(xgood); _x["disposition_counts"]["advance"] = 99; xwrite(_x)
rX5 = xverify()
chk("xcheck: result disposition_counts tampered fails verify",
    rX5.returncode == 1 and "FAIL result disposition_counts matches report recomputation" in rX5.stdout)
xwrite(xgood)
rX6 = xverify()
chk("xcheck: restored result passes verify again", rX6.returncode == 0 and "SELF_CHECK: PASS" in rX6.stdout)

print(f"\n{len(fails)} failures" if fails else "\nALL PASS")
sys.exit(1 if fails else 0)
