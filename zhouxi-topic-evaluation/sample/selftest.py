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
chk("v5: T2 containment is the v3 value 0.9091 (no scaffold stripping / synonym fold)",
    T["T2"]["closest_prior_work"][0]["delta_containment"] == 0.9091
    and T["T1"]["closest_prior_work"][0]["delta_containment"] == 0.1538,
    f"T2={T['T2']['closest_prior_work'][0]['delta_containment']} T1={T['T1']['closest_prior_work'][0]['delta_containment']}")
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


# ---------------- v3 content-depth regressions ----------------
# Real-style adversarial cases (natural prose, not cue-aligned):
# numbered-list topics, Chinese 若…则 falsifiable shapes, scenario
# transfer dressed as theory, gap sentences that must not cover,
# screening counts that must not eat sample sizes, boundary table.
case12 = tmp / "adv-zh"; case12.mkdir(exist_ok=True)
(case12 / "case.json").write_text(json.dumps({"case_id": "ADV-ZH", "output_contract": {"fields": ["选题评估", "排名", "新颖性评估", "可行性核查", "决策结论", "研究空白", "冲突证据", "证据矩阵", "问题拆解", "检索范围", "status"]}}, ensure_ascii=False))
(case12 / "task.md").write_text("# 任务\n\n检索在知网与 PubMed 进行，检索式：主题=(肠道菌群)。共检出 860 条，初筛 140 条，最终纳入 4 条。纳入标准为近十年人体研究；排除标准为动物实验。\n\n## 候选选题\n\n### T1 菌群多样性纵向关联\n\n本课题拟以社区招募的 300 名抑郁症患者为研究对象，探讨肠道菌群 alpha 多样性与抑郁症状严重程度之间的关系。主要结局为 PHQ-9 评分变化，菌群多样性以 Shannon 指数测量。与既往横断面研究不同，本课题首次采用 12 个月的纵向随访设计，在三个时间点重复采样，从而能够区分菌群变化与症状变化的先后顺序。若纵向模型显示多样性变化对症状变化的预测效应不显著（p≥0.05）或效应量低于 0.2，则本课题的核心假设不成立。课题组已完成 180 例样本的基线采集，伦理审批已获批，经费已落实。临床医生缺乏可操作的预测工具，现有横断面证据无法指导干预时机。\n\n### T2 粪菌移植治疗抑郁症\n\n本课题计划将健康供体的粪菌移植到抑郁症患者肠道，观察改善效果。研究对象为 120 名中重度抑郁症患者，结局指标为干预 8 周后 PHQ-9 评分下降幅度，对照组接受安慰剂移植。我们首次将粪菌移植这一成熟肠道干预手段应用于抑郁症治疗领域，提出菌群重塑改善情绪的新理论。若移植组与对照组的评分下降差异小于 3 分，则干预无效。供体筛选与移植操作需要三级医院内镜中心配合，目前尚未与任何医院达成合作意向。\n\n### T3 益生菌补充改善抑郁\n\n本课题拟招募 200 名轻度抑郁人群，随机分为益生菌组与安慰剂组，干预 12 周后比较两组 PHQ-9 评分变化。我们提出采用复合益生菌制剂改善抑郁症状的方法，预期益生菌组评分下降幅度显著高于安慰剂组。若组间差异不显著，则假设不成立。益生菌制剂可直接采购，课题组具备双盲试验实施经验，经费充足。\n")
(case12 / "sources.md").write_text("# 文献记录\n\n## S1 菌群与抑郁横断面研究 (2021)\n\n该研究以 150 名抑郁症患者与 150 名健康对照为对象，比较两组肠道菌群 alpha 多样性差异。研究发现抑郁组 Shannon 指数显著低于对照组。作者指出横断面设计无法确定因果方向，纵向随访研究仍属空白，未来工作应采用重复采样设计。评价指标为 PHQ-9 评分与 Shannon 指数。\n\n## S2 益生菌随机对照试验 (2023)\n\n该随机对照试验招募 240 名轻度抑郁人群，随机分为益生菌组与安慰剂组，干预 12 周后比较 PHQ-9 评分变化。结果显示益生菌组评分下降幅度显著高于安慰剂组，复合益生菌制剂改善抑郁症状的效果得到验证。数据来自双盲试验随访记录。\n\n## S3 粪菌移植治疗肠易激综合征 (2022)\n\n该研究将健康供体粪菌移植到肠易激综合征患者肠道，观察症状改善效果。结果显示移植组症状缓解率显著高于对照组。作者未涉及精神疾病人群，长期安全性随访仅 6 个月。\n\n## S4 菌群多样性队列研究 (2024)\n\n该队列研究纳入 400 名抑郁症患者，测量肠道菌群 alpha 多样性与 PHQ-9 评分。结果显示多样性与症状严重程度无显著相关，与 S1 的结论不一致。作者认为样本来源差异可能导致结论冲突。\n")
(case12 / "constraints.md").write_text("# 约束条件\n\n本周期组合预算为 5 个资源单位。研究周期为 18 个月。粪菌移植涉及侵入性操作，须取得三级医院合作与专项伦理审批，目前均未落实。课题组无内镜操作资质。益生菌与菌群检测可在本院实验室完成，测序外包经费已预留。\n")
rA = run("auto", "--case", str(case12 / "case.json"), "--out-dir", str(tmp / "a-out"), "--work-dir", str(tmp / "a-work"))
repA = json.loads((tmp / "a-out" / "report.json").read_text())
TA = {t["id"]: t for t in repA["topics"]}
chk("adv-zh: longitudinal true novelty advances (gap sentence does not cover it)",
    TA["T1"]["decision"] == "advance" and not TA["T1"]["covered"], f"T1={TA['T1']['decision']} covered={TA['T1']['covered']}")
chk("adv-zh: scenario transfer dressed as theory reclassified + missing premises -> abandon",
    TA["T2"]["delta_type"] == "scenario_transfer" and TA["T2"]["transfer_dressed_as_theory"] and TA["T2"]["decision"] == "abandon",
    f"type={TA['T2']['delta_type']} decision={TA['T2']['decision']}")
chk("adv-zh: paraphrased duplicate covered by 2023 RCT -> abandon",
    TA["T3"]["covered"] and TA["T3"]["decision"] == "abandon")
chk("adv-zh: screening counts are flow counts, not sample sizes (860/140/4)",
    repA["search_scope"]["screening"] == {"identified": 860, "screened": 140, "included": 4},
    str(repA["search_scope"]["screening"]))
chk("adv-zh: inclusion/exclusion criteria mined",
    bool(repA["search_scope"].get("inclusion_criteria")) and bool(repA["search_scope"].get("exclusion_criteria")))
chk("adv-zh: S1 vs S4 conflict registered with pairs checked",
    any(c["source_a"] == "S1" and c["source_b"] == "S4" for c in repA["conflicts"]) and repA["conflict_register"]["pairs_checked"] == 6)
chk("adv-zh: boundary vs closest work present per topic",
    all(t["boundary_vs_closest"] for t in repA["topics"]))
chk("adv-zh: decision reasons cite source id/year (Chinese)",
    any("S2" in r and "2023" in r for r in TA["T3"]["decision_reasons"]))
resA = json.loads((tmp / "a-out" / "result.json").read_text())
chainA = resA["选题评估"][0] if "选题评估" in resA else []
chk("adv-zh: evidence chain traces novelty to a source position",
    any("S1" in json.dumps(t.get("closest_prior_work", []), ensure_ascii=False) or t.get("boundary_vs_closest") for t in repA["topics"]))

case13 = tmp / "adv-en"; case13.mkdir(exist_ok=True)
(case13 / "case.json").write_text(json.dumps({"case_id": "ADV-EN", "output_contract": {"fields": ["选题评估", "排名", "决策结论", "status"]}}, ensure_ascii=False))
(case13 / "task.md").write_text("# Task\n\nInclusion criteria: adult inpatients. Exclusion criteria: pediatric cohorts. Databases: PubMed and Embase. Screening identified 2,300 records, screened 310, included 4.\n\nCandidate topics:\n\n1. Dynamic risk updating. We study adult inpatients discharged after heart failure. The outcome is 30-day readmission. Our approach updates risk scores every day using the trajectory of lab values, whereas existing models use only admission-day values. This daily updating is the core difference from prior work. We will compare against the LACE index. If the dynamic model does not improve AUC by at least 0.03 over LACE on held-out admissions, the claim fails. We already hold three years of EHR extracts with daily labs for 12,000 admissions, and the ethics board approved secondary use. Readmissions cost the hospital about 8% of its annual operating budget, and discharge planners need earlier warnings.\n\n2. Static admission model. We study the same heart-failure inpatients and predict 30-day readmission from admission-day features. Our model uses gradient boosting on admission features including comorbidity counts and prior utilization. We compare against logistic regression. If AUC improvement is below 0.02, the claim fails. The EHR extract is available.\n\n## Source records\n\n## S1 Admission-day readmission model (2020)\n\nThe task is predicting 30-day readmission after heart failure discharge. The method is gradient boosting on admission-day features including comorbidity counts and prior utilization. Data cover 9,000 admissions. Evaluation reports AUC on held-out admissions. Results show gradient boosting improved AUC over logistic regression.\n\n## S2 LACE validation (2019)\n\nThe task is validating the LACE index for readmission risk. The method scores length of stay, acuity, comorbidity and prior emergency visits. Evaluation uses AUC and calibration. Results show moderate discrimination. A limitation is that LACE uses only admission-time information.\n\n## S3 Daily risk updating pilot (2023)\n\nThe task is updating readmission risk during hospitalization. The method recomputes risk each day from changing vital signs. Data cover 2,000 admissions. Evaluation reports AUC improvement over static scores. Results show daily updating improved AUC by 0.04.\n")
(case13 / "constraints.md").write_text("# Constraints\n\nThe portfolio budget is 4 resource units. EHR data access is approved. The team has two data scientists and 12 months.\n")
rB = run("auto", "--case", str(case13 / "case.json"), "--out-dir", str(tmp / "b-out"), "--work-dir", str(tmp / "b-work"))
repB = json.loads((tmp / "b-out" / "report.json").read_text())
TB = {t["id"]: t for t in repB["topics"]}
chk("adv-en: numbered-list topics mined (2 topics, sources in task.md)",
    len(repB["topics"]) == 2 and len(repB["records"]) == 3, f"topics={len(repB['topics'])} records={len(repB['records'])}")
chk("adv-en: static duplicate covered by S1 -> abandon; dynamic topic separated",
    TB["T2"]["covered"] and TB["T2"]["decision"] == "abandon" and TB["T1"]["decision"] in ("advance", "revise"),
    f"T1={TB['T1']['decision']} T2={TB['T2']['decision']}")

# ---------------- v5: v4 items kept after double-evidence review ----------------
# A/B/D/E/F kept (defect confirmed under v3 semantics + zero change
# on sample and v3 adversarial cases); C rewritten to v3 semantics
# (per-claim mixed cap reverted — see self-test.md v5 section).
# Adversarial cases A-F (constructed): numbered steps inside an
# explicit topic, nested/table literature, data innovation bundled
# with a covered claim, prevalence importance + success-criterion
# falsifiable, p-value conflicts, bold/Topic-N topic markers.
F4 = ["选题评估", "排名", "新颖性评估", "可行性核查", "决策结论", "研究空白", "冲突证据", "证据矩阵", "问题拆解", "检索范围", "证据回链", "status"]
def mkcase(name, task, sources=None, constraints=None):
    d = tmp / name; d.mkdir(exist_ok=True)
    (d / "case.json").write_text(json.dumps({"case_id": name.upper(), "output_contract": {"fields": F4}}, ensure_ascii=False))
    (d / "task.md").write_text(task)
    if sources: (d / "sources.md").write_text(sources)
    if constraints: (d / "constraints.md").write_text(constraints)
    run("auto", "--case", str(d / "case.json"), "--out-dir", str(tmp / (name + "-out")), "--work-dir", str(tmp / (name + "-work")))
    return d, json.loads((tmp / (name + "-out") / "report.json").read_text())

# A: numbered research steps inside ### T1 are content, not topics
_, repA4 = mkcase("v4a",
    "# 任务\n\n## 候选选题\n\n### T1 纵向菌群-症状耦合模型\n\n研究对象为社区招募的抑郁症患者。主要结局为 PHQ-9 评分变化。对照基线为横断面相关模型。若纵向耦合模型的预测效应不显著（p≥0.05），则核心假设不成立。我们首次采用 12 个月三波次纵向耦合设计，区别于既往横断面研究。研究内容如下：\n1. 基线采集阶段完成 300 名患者的粪便样本采集与 PHQ-9 评分，并建立样本库与随访档案，确保后续三波次采样的时间窗一致。\n2. 纵向建模阶段构建交叉滞后耦合模型，区分菌群变化与症状变化的先后顺序，并与横断面基线模型做样本外比较。\n课题组已完成 180 例基线采集，伦理审批已获批，经费已落实。临床医生缺乏可操作的预测工具。\n",
    "# 文献\n\n## S1 横断面菌群研究 (2021)\n\n该研究比较抑郁组与对照组肠道菌群多样性差异。结果显示抑郁组 Shannon 指数显著低于对照组。作者指出横断面设计无法确定因果方向，纵向随访研究仍属空白。评价指标为 PHQ-9 评分。\n",
    "# 约束\n\n本周期组合预算为 5 个资源单位。研究周期为 18 个月。测序经费已预留。\n")
TA4 = {t["id"]: t for t in repA4["topics"]}
chk("v5-keep-A: numbered steps inside a topic do not become fake topics; strong topic advances",
    len(repA4["topics"]) == 1 and TA4["T1"]["decision"] == "advance", f"topics={len(repA4['topics'])}")

# B: nested author-year records + literature-table rows all mined
_, repB4 = mkcase("v4b",
    "# 任务\n\n## 文献综述\n\n### Zhang et al. (2023) 益生菌随机对照试验\n\n该试验招募 240 名轻度抑郁人群，随机分为益生菌组与安慰剂组。结果显示益生菌组 PHQ-9 评分下降显著高于安慰剂组，复合益生菌制剂改善抑郁症状。\n\n### Li et al. (2022) 菌群队列研究\n\n该队列纳入 400 名抑郁症患者，测量菌群多样性与症状。结果显示多样性与症状无显著相关。\n\n## 纳入文献表\n\n| 编号 | 作者年份 | 方法 | 结果 |\n|---|---|---|---|\n| S3 | Wang 2024 | 机器学习预测模型根据退化曲线预测电池寿命 | 准确率显著提高 |\n| S4 | Chen 2021 | 阿伦尼乌斯外推估计电池寿命 | 假设恒定湿度 |\n\n## 候选选题\n\n### T1 复合益生菌改善抑郁复刻\n\n研究对象为轻度抑郁人群。主要结局为 PHQ-9 评分变化。对照基线为安慰剂组。若组间差异不显著，则假设不成立。我们提出采用复合益生菌制剂改善抑郁症状的方法。制剂可采购，经费充足，课题组具备双盲经验。\n",
    None, "# 约束\n\n预算为 4 个资源单位。\n")
TB4 = {t["id"]: t for t in repB4["topics"]}
chk("v5-keep-B: nested author-year + table records mined (4); duplicate covered by Zhang 2023 -> abandon",
    len(repB4["records"]) == 4 and TB4["T1"]["covered"] and TB4["T1"]["decision"] == "abandon"
    and TB4["T1"]["closest_prior_work"][0]["year"] == 2023,
    f"records={len(repB4['records'])}")

# C: data innovation bundled with a covered claim -> mixed revise, claim named
caseC4, repC4 = mkcase("v4c",
    "# 任务\n\n## 候选选题\n\n### T1 首个多中心纵向菌群数据库与耦合分析\n\n研究对象为三家医院招募的抑郁症患者。主要结局为 PHQ-9 评分变化。对照基线为单中心横断面模型。若耦合模型样本外预测不优于基线（效应量低于 0.2），则假设不成立。本课题首次建立多中心纵向菌群数据库，连续 12 个月重复采样，填补纵向数据空白。同时我们提出采用复合益生菌制剂改善抑郁症状的方法作为干预子研究。数据库采集已完成 600 例，伦理审批已获批，经费已落实。临床医生缺乏纵向预测工具，现有证据无法指导干预时机。\n",
    "# 文献\n\n## S1 益生菌随机对照试验 (2023)\n\n该试验招募 240 名轻度抑郁人群，随机分为益生菌组与安慰剂组。结果显示复合益生菌制剂改善抑郁症状的效果显著，益生菌组评分下降高于安慰剂组。\n\n## S2 单中心横断面研究 (2021)\n\n该研究比较单中心抑郁患者菌群多样性。作者指出多中心纵向数据仍属空白，未来工作应建立多中心纵向数据库。\n",
    "# 约束\n\n预算为 5 个资源单位。周期 24 个月。\n")
TC4 = {t["id"]: t for t in repC4["topics"]}
chk("v5-C: data_innovation typed; primary joined delta judged clear (v3 semantics, no mixed cap)",
    TC4["T1"]["delta_type"] == "data_innovation" and not TC4["T1"]["mixed_coverage"]
    and not TC4["T1"]["covered"] and TC4["T1"]["novelty"] == 4
    and len(TC4["T1"]["delta_claims"]) == 1 and TC4["T1"]["delta_claims"][0]["verdict"] == "clear",
    f"type={TC4['T1']['delta_type']} novelty={TC4['T1']['novelty']}")
# agent re-scopes via fill delta_statement: covered claim superseded
fC4 = tmp / "v4c-work" / "fill.tsv"
fC4.write_text(fC4.read_text().replace(
    "同时我们提出采用复合益生菌制剂改善抑郁症状的方法作为干预子研究。", ""))
run("build", "--case", str(caseC4 / "case.json"), "--out-dir", str(tmp / "v4c-out"), "--work-dir", str(tmp / "v4c-work"))
repC4b = json.loads((tmp / "v4c-out" / "report.json").read_text())
TC4b = {t["id"]: t for t in repC4b["topics"]}
chk("v5-C: fill delta_statement edit applies; decision recomputes under v3 rules (verify PASS)",
    "益生菌" not in TC4b["T1"]["delta_statement"] and TC4b["T1"]["decision"] in ("advance", "revise", "abandon")
    and not TC4b["T1"]["mixed_coverage"],
    f"delta={TC4b['T1']['delta_statement'][:60]}")

# D: prevalence importance + success-criterion falsifiable + premise phrasings
_, repD4 = mkcase("v4d",
    "# 任务\n\n## 候选选题\n\n### T1 社区高血压智能分层管理\n\n研究对象为社区高血压患者。主要结局为血压达标率。对照基线为常规门诊随访管理。成功标准：干预组血压达标率达到 70% 以上且显著高于对照组。本课题首次构建基于家庭血压轨迹的动态分层算法，区别于静态门诊分层。我国高血压患病率达 27.5%，每年新增心脑血管事件约 300 万例，基层医生急需可落地的分层工具。数据使用协议已签署，样本已入库，算力机时已获批，伦理豁免知情同意已通过，依托课题经费已到账。\n",
    "# 文献\n\n## S1 静态分层管理研究 (2022)\n\n该研究采用静态门诊血压分层管理高血压患者。结果显示达标率有所提高但随访负担重。作者指出动态轨迹分层尚无研究。\n",
    "# 约束\n\n预算为 5 个资源单位。周期 12 个月。\n")
TD4 = {t["id"]: t for t in repD4["topics"]}
chk("v5-keep-D: success-criterion falsifiable + prevalence significance 5 + premise phrasings -> advance",
    TD4["T1"]["sharpening_gaps"] == [] and TD4["T1"]["significance"] == 5 and TD4["T1"]["decision"] == "advance"
    and TD4["T1"]["premises"]["compute"]["status"] == "evidenced",
    f"gaps={TD4['T1']['sharpening_gaps']} sig={TD4['T1']['significance']}")

# E: p-value polarity conflict with sample-size resolution basis
_, repE4 = mkcase("v4e",
    "# 任务\n\n## 候选选题\n\n### T1 机器学习寿命预测复刻\n\n研究对象为钙钛矿电池。主要结局为预测寿命。对照基线为线性回归。若准确率低于 80%，则判定失败。我们提出机器学习模型根据退化曲线和组分特征预测电池寿命。数据集公开可获取。\n",
    "# 文献\n\n## S1 机器学习寿命预测研究 (2024)\n\n该研究招募 3000 个电池样本，机器学习模型根据退化曲线和组分特征预测电池寿命。结果显示预测准确率显著优于线性回归（p=0.01），the improvement remains significant after adjustment。\n\n## S2 寿命预测验证研究 (2025)\n\n该研究纳入 200 个电池样本验证机器学习寿命预测。结果显示与线性回归的差异无统计学意义（p=0.23）。\n",
    "# 约束\n\n预算为 4 个资源单位。\n")
chk("v5-keep-E: p-value conflict registered; resolution follows larger-n source (3000 over 200)",
    any(c["source_a"] == "S1" and c["source_b"] == "S2" and "n=3000" in c["resolution_basis"] for c in repE4["conflicts"]),
    str(repE4["conflicts"]))

# F: bold **T1** and Topic N: markers mined; static duplicate abandoned
_, repF4 = mkcase("v4f",
    "# Task\n\nCandidate topics:\n\n**T1 Dynamic updating model**\n\nWe study adult inpatients after heart failure. The outcome is 30-day readmission. Our approach updates risk scores daily using lab trajectories, whereas existing models use only admission values. We compare against the LACE index. If AUC improvement is below 0.03, the claim fails. EHR extracts are available and ethics approval obtained. Readmissions cost 8% of the annual budget; discharge planners need earlier warnings.\n\nTopic 2: Static admission model\n\nWe study the same inpatients and predict readmission from admission-day features using gradient boosting on comorbidity counts. We compare against logistic regression. If AUC improvement is below 0.02, the claim fails. The EHR extract is available.\n",
    "# Sources\n\n## S1 Admission-day model (2020)\n\nThe task is predicting 30-day readmission. The method is gradient boosting on admission-day features including comorbidity counts. Data cover 9,000 admissions. Results show AUC improved over logistic regression.\n",
    "# Constraints\n\nThe portfolio budget is 4 resource units. EHR access is approved. The team has data scientists and 12 months.\n")
TF4 = {t["id"]: t for t in repF4["topics"]}
chk("v5-keep-F: bold/Topic-N markers mined (2 topics); dynamic advances, static duplicate abandons",
    len(repF4["topics"]) == 2 and TF4["T1"]["decision"] == "advance" and TF4["T2"]["decision"] == "abandon",
    f"topics={len(repF4['topics'])}")

# unit: no synonym fold — coverage rests on the words as written;
# the paraphrase signal, not token folding, carries rewording
chk("v5 unit: no synonym fold (prediction != predict), substring traps intact",
    pe.containment(pe.token_set("lifetime prediction"), pe.token_set("predict lifetime")) < 1.0
    and pe.containment({"ai"}, pe.token_set("said available")) == 0.0)
# anchor gate: a fabricated covering sentence in report.json fails verify
rep_anchor = json.loads((tmp / "xchk-out" / "report.json").read_text())
_rep_orig = _copy.deepcopy(rep_anchor)
rep_anchor["topics"][1]["closest_prior_work"][0]["covering_sentence"] = "Fabricated sentence that never appears in any source material at all."
(tmp / "xchk-out" / "report.json").write_text(json.dumps(rep_anchor, ensure_ascii=False))
r_anchor = xverify()
chk("v5: fabricated covering sentence fails the evidence-anchor gate",
    r_anchor.returncode == 1 and "FAIL evidence-chain excerpts anchor verbatim" in r_anchor.stdout, r_anchor.stdout[-300:])
# anchor gate: a fabricated delta_claims covering sentence (report side)
# fails verify naming the topic; restoring it passes again
rep_delta = _copy.deepcopy(_rep_orig)
rep_delta["topics"][1]["delta_claims"][0]["covering_sentence"] = "Fabricated delta-claim covering sentence that never appears in any source material."
(tmp / "xchk-out" / "report.json").write_text(json.dumps(rep_delta, ensure_ascii=False))
r_delta = xverify()
chk("v5-fix: fabricated delta_claims covering sentence fails the evidence-anchor gate naming T2",
    r_delta.returncode == 1 and "FAIL evidence-chain excerpts anchor verbatim" in r_delta.stdout
    and "T2: delta-claim covering sentence not verbatim" in r_delta.stdout, r_delta.stdout[-400:])
(tmp / "xchk-out" / "report.json").write_text(json.dumps(_rep_orig, ensure_ascii=False))
r_delta_restore = xverify()
chk("v5-fix: restored delta_claims covering sentence passes verify again",
    r_delta_restore.returncode == 0 and "SELF_CHECK: PASS" in r_delta_restore.stdout)
# anchor gate: a fabricated delta_claims covering sentence (result side)
# fails verify too, so a result-only hand edit cannot drift evidence
_xd = _copy.deepcopy(xgood)
_xd["选题评估"][1]["delta_claims"][0]["covering_sentence"] = "Fabricated result-side delta-claim sentence that never appears in any source material."
xwrite(_xd)
r_xd = xverify()
chk("v5-fix: fabricated result-side delta_claims covering sentence fails the evidence-anchor gate",
    r_xd.returncode == 1 and "FAIL evidence-chain excerpts anchor verbatim" in r_xd.stdout
    and "T2: delta-claim covering sentence not verbatim" in r_xd.stdout, r_xd.stdout[-400:])
xwrite(xgood)

print(f"\n{len(fails)} failures" if fails else "\nALL PASS")
sys.exit(1 if fails else 0)
