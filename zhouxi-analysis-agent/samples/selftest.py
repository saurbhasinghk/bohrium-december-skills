#!/usr/bin/env python3
"""Ground-truth self-test for the event-sourced analysis notebook.

Covers: planted group effect, null effect (negative result), empty table,
substring-trap column names, date-year provenance, GBK encoding, missing
values, collinearity + outlier sensitivity, DAG regression recovery
branch, classification, multiplicity control, SQLite input, Chinese
contract fields, hash-chain tamper detection, determinism.
Run: python3 samples/selftest.py   (prints PASS/FAIL per assertion)
"""
import csv, json, math, os, random, shutil, sqlite3, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
RUNNER = os.path.join(HERE, "..", "scripts", "notebook_runner.py")
FAIL = []
def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (f" | {detail}" if detail else ""))
    if not cond: FAIL.append(name)

def run_case(files, case, task=""):
    d = tempfile.mkdtemp(prefix="zx_selftest_")
    inp, out, work = os.path.join(d, "in"), os.path.join(d, "out"), os.path.join(d, "work")
    os.makedirs(inp)
    for name, content in files.items():
        p = os.path.join(inp, name)
        if isinstance(content, bytes):
            with open(p, "wb") as f: f.write(content)
        else:
            with open(p, "w", encoding="utf-8") as f: f.write(content)
    with open(os.path.join(inp, "case.json"), "w", encoding="utf-8") as f: json.dump(case, f, ensure_ascii=False)
    with open(os.path.join(inp, "task.md"), "w", encoding="utf-8") as f: f.write(task)
    r = subprocess.run([sys.executable, RUNNER, "--auto", "--case", os.path.join(inp, "case.json"),
                        "--input-dir", inp, "--out", out, "--work", work],
                       capture_output=True, text=True)
    res = {}
    rp = os.path.join(out, "result.json")
    if os.path.exists(rp):
        with open(rp, encoding="utf-8") as f: res = json.load(f)
    return d, out, work, r, res

def csv_text(header, rows):
    buf = [",".join(header)]
    for r in rows: buf.append(",".join(str(x) for x in r))
    return "\n".join(buf) + "\n"

CONTRACT = ["analysis_summary", "cleaned_data", "statistics", "group_comparisons", "correlations",
            "regression", "visualizations", "report", "quality_checks", "anomalies", "methods",
            "conclusions", "limitations", "analysis_plan", "event_log", "sensitivity", "assumptions",
            "task_coverage", "uncertainty_summary", "chart_conclusion_map"]

# --- T1 planted effect + collinearity + outlier + missing (Concrete-shaped) ---
random.seed(3)
rows = []
for i in range(120):
    cement = round(random.uniform(100, 500), 1)
    slag = round(random.uniform(0, 200), 1)
    ash = round(slag * 0.98 + random.uniform(-3, 3), 1)  # collinear pair
    age = random.choice([3, 7, 14, 28, 90, 180, 365])
    strength = round(5 + 0.06 * cement + 8 * math.log(age) + random.uniform(-3, 3), 2)
    rows.append([f"S{i}", cement, slag, ash, age, strength])
rows[5][5] = ""          # missing outcome
rows[9][5] = 400.0       # outlier
rows.append(list(rows[2]))  # exact duplicate
d, out, work, r, res = run_case(
    {"concrete.csv": csv_text(["specimen", "cement", "slag", "ash", "age", "strength"], rows)},
    {"case_id": "t1-concrete", "output_contract": CONTRACT},
    task="- 清洗数据并说明缺失与异常处理。\n- 预测 strength：建立回归模型并报告诊断。\n- 分析 cement 与 strength 的相关性。\n- 画出图表并给出报告。")
check("T1 run exit 0", r.returncode == 0, r.stderr[-300:])
check("T1 VERIFY PASS", "VERIFY: PASS" in r.stdout, r.stdout[-400:])
reg = json.load(open(os.path.join(out, "artifacts/regression.json")))
check("T1 VIF flags collinear slag/ash", reg["vif"].get("slag", 0) > 10, str(reg["vif"]))
check("T1 log(age) screen improves CV", any(c["predictor"] == "age" and c["improvement_pct"] > 2 for c in reg["log_transform_screen"]),
      str(reg["log_transform_screen"]))
cl = json.load(open(os.path.join(out, "artifacts/cleaning_ledger.json")))
check("T1 conservation 121=120+1", cl["concrete"]["conservation"] == "121 = 120 + 1", cl["concrete"]["conservation"])
sens = json.load(open(os.path.join(out, "artifacts/sensitivity.json")))
check("T1 sensitivity checks present", sens["total_checks"] >= 2, str(sens["total_checks"]))
check("T1 event chain in result", res.get("event_log", {}).get("n_events", 0) >= 30, str(res.get("event_log", {}).get("n_events")))

# --- T2 null effect: must say "not detected", never "no effect" ---
random.seed(5)
rows = [[f"A{i}", "armA", round(random.gauss(50, 5), 2)] for i in range(20)] + \
       [[f"B{i}", "armB", round(random.gauss(50, 5), 2)] for i in range(20)]
d2, out2, work2, r2, res2 = run_case(
    {"null.csv": csv_text(["id", "arm", "score"], rows)},
    {"case_id": "t2-null", "output_contract": CONTRACT},
    task="- 比较 arm 两组的 score 是否有差异。")
gcs = [c for c in res2["conclusions"] if c["kind"] == "group_comparison"]
check("T2 null conclusion exists", bool(gcs))
check("T2 wording is not-detected", any("未检测到" in c["claim"] for c in gcs), gcs[0]["claim"][:80] if gcs else "")
check("T2 no manufactured significance", all(not c["numbers"]["significant_holm"] for c in gcs))

# --- T3 empty table + missing file resilience ---
d3, out3, work3, r3, res3 = run_case(
    {"empty.csv": "a,b,c\n"},
    {"case_id": "t3-empty", "output_contract": CONTRACT},
    task="- 分析数据并给出报告。")
check("T3 empty table still delivers result.json", os.path.exists(os.path.join(out3, "result.json")))
check("T3 status partial", res3.get("status") == "partial", res3.get("status"))

# --- T4 substring trap: 'response' vs 'response_time' must not cross-match ---
random.seed(8)
rows = []
for i in range(40):
    grp = "treated" if i % 2 else "control"
    resp = round((70 if grp == "treated" else 40) + random.gauss(0, 4), 2)
    rtime = round(random.gauss(300, 30), 1)
    rows.append([f"P{i}", grp, resp, rtime])
d4, out4, work4, r4, res4 = run_case(
    {"trap.csv": csv_text(["patient", "group", "response", "response_time"], rows)},
    {"case_id": "t4-trap", "output_contract": CONTRACT},
    task="- 比较 group 两组的 response 是否有差异。\n- 预测 response 并报告回归。")
check("T4 regression target is response (not response_time)",
      json.load(open(os.path.join(out4, "artifacts/regression.json")))["target"] == "response")
gc4 = [c for c in res4["conclusions"] if c["kind"] == "group_comparison" and c["numbers"]["variable"] == "response"]
check("T4 planted effect detected", bool(gc4) and gc4[0]["numbers"]["significant_holm"], gc4[0]["claim"][:80] if gc4 else "none")

# --- T5 date-year provenance: years only from the date column ---
rows = []
for i in range(36):
    y = 2024 + (i // 12); m = 1 + (i % 12)
    rows.append([f"M{i}", f"{y}-{m:02d}-15", round(10 + i * 0.3, 2)])
d5, out5, work5, r5, res5 = run_case(
    {"trend.csv": csv_text(["id", "visit_date", "value"], rows)},
    {"case_id": "t5-trend", "output_contract": CONTRACT},
    task="- 按 visit_date 分析 value 的时间趋势。")
ts = json.load(open(os.path.join(out5, "artifacts/timeseries.json")))
check("T5 year provenance from column", ts["year_provenance"]["years_seen"] == {"2024": 12, "2025": 12, "2026": 12},
      str(ts["year_provenance"]["years_seen"]))
check("T5 trend direction up", ts["direction"] == "上升" and ts["trend_slope_per_period"] > 0)

# --- T6 GBK encoding + SQLite + Chinese contract ---
gbk_csv = "样本,组别,数值\n" + "\n".join(f"S{i},{'甲' if i % 2 else '乙'},{10+i%5}" for i in range(20)) + "\n"
d6 = tempfile.mkdtemp(prefix="zx_t6_"); inp6 = os.path.join(d6, "in"); os.makedirs(inp6)
with open(os.path.join(inp6, "gbk.csv"), "wb") as f: f.write(gbk_csv.encode("gb18030"))
con = sqlite3.connect(os.path.join(inp6, "lab.db"))
con.execute("CREATE TABLE meas (id TEXT, grp TEXT, val REAL)")
con.executemany("INSERT INTO meas VALUES (?,?,?)", [(f"R{i}", "x" if i % 2 else "y", 5 + i % 7) for i in range(16)])
con.commit(); con.close()
cn_contract = ["分析摘要", "清洗数据", "统计结果", "组间比较", "图表", "报告", "异常说明", "结论", "分析计划", "事件日志", "逐条回答", "图表结论对应", "不确定性汇总"]
with open(os.path.join(inp6, "case.json"), "w", encoding="utf-8") as f: json.dump({"case_id": "t6-cn", "output_contract": cn_contract}, f, ensure_ascii=False)
with open(os.path.join(inp6, "task.md"), "w", encoding="utf-8") as f: f.write("- 比较组别的数值差异。\n- 给出报告。")
r6 = subprocess.run([sys.executable, RUNNER, "--auto", "--case", os.path.join(inp6, "case.json"),
                     "--input-dir", inp6, "--out", os.path.join(d6, "out"), "--work", os.path.join(d6, "work")],
                    capture_output=True, text=True)
res6 = json.load(open(os.path.join(d6, "out/result.json")))
check("T6 GBK+SQLite run ok", r6.returncode == 0 and "VERIFY: PASS" in r6.stdout, r6.stdout[-300:])
check("T6 Chinese contract fully filled", res6["unfilled_contract_fields"] == [], str(res6["unfilled_contract_fields"]))
check("T6 SQL reconciliation present", os.path.exists(os.path.join(d6, "out/artifacts/sql_reconciliation.json")))

# --- T7 DAG recovery: too many predictors for n -> single-predictor recovery ---
random.seed(9)
header = ["id"] + [f"x{j}" for j in range(12)] + ["y"]
rows = []
for i in range(14):
    xs = [round(random.uniform(0, 10), 2) for _ in range(12)]
    rows.append([f"R{i}"] + xs + [round(3 * xs[0] + random.gauss(0, 1), 2)])
d7, out7, work7, r7, res7 = run_case(
    {"wide.csv": csv_text(header, rows)},
    {"case_id": "t7-recovery", "output_contract": CONTRACT},
    task="- 预测 y 并报告回归模型。")
dag = json.load(open(os.path.join(out7, "artifacts/dag_plan.json")))
check("T7 regression node recovered", dag["nodes"]["regression"]["status"] == "recovered",
      dag["nodes"]["regression"]["status"] + " " + str(dag["nodes"]["regression"]["detail"])[:150])
check("T7 recovery conclusion present", any(c["kind"] == "regression" for c in res7["conclusions"]))
evs = [json.loads(l) for l in open(os.path.join(work7, "events.jsonl"), encoding="utf-8")]
check("T7 failure+recovery events logged", any(e["type"] == "node_failed" for e in evs) and any(e["type"] == "node_recovered" for e in evs))

# --- T8 classification (Iris-shaped) + multiplicity (Wine-shaped) ---
random.seed(12)
rows = []
for i in range(90):
    sp = ["setosa", "versicolor", "virginica"][i % 3]
    base = {"setosa": (1.4, 0.2), "versicolor": (4.2, 1.3), "virginica": (5.6, 2.0)}[sp]
    rows.append([f"F{i}", round(base[0] + random.gauss(0, 0.3), 2), round(base[1] + random.gauss(0, 0.15), 2),
                 round(random.gauss(5, 1), 2), sp])
d8, out8, work8, r8, res8 = run_case(
    {"iris.csv": csv_text(["specimen", "petal_len", "petal_wid", "noise", "species"], rows)},
    {"case_id": "t8-iris", "output_contract": CONTRACT},
    task="- 分类 species 并报告准确率。\n- 比较 species 间的 petal_len 差异。")
cls = json.load(open(os.path.join(out8, "artifacts/classification.json")))
check("T8 classification balanced acc >= 0.9", cls["models"][cls["selected_model"]]["balanced_accuracy"] >= 0.9,
      str(cls["models"][cls["selected_model"]]["balanced_accuracy"]))

random.seed(14)
rows = []
for i in range(150):
    f0 = random.gauss(0, 1)
    row = [f"W{i}", round(f0, 3), round(f0 * 0.9 + random.gauss(0, 0.3), 3)] + [round(random.gauss(0, 1), 3) for _ in range(8)]
    rows.append(row)
d9, out9, work9, r9, res9 = run_case(
    {"wine.csv": csv_text(["id"] + [f"f{j}" for j in range(10)], rows)},
    {"case_id": "t9-wine", "output_contract": CONTRACT},
    task="- 分析各特征之间的相关性。")
cors = json.load(open(os.path.join(out9, "artifacts/correlations.json")))
true_pair = [p for p in cors if {p["x"], p["y"]} == {"f0", "f1"}]
check("T9 true pair survives BH", bool(true_pair) and true_pair[0]["significant_bh"])
raw_sig = sum(1 for p in cors if p.get("significant_raw")); bh_sig = sum(1 for p in cors if p.get("significant_bh"))
check("T9 BH cuts false positives", bh_sig < raw_sig or bh_sig <= 3, f"raw={raw_sig} bh={bh_sig}")

# --- T10 tamper detection: edit cleaned csv -> verify FAIL ---
p = os.path.join(out, "artifacts/cleaned_concrete.csv")
txt = open(p, encoding="utf-8").read().replace("400.0", "40.0", 1)
open(p, "w", encoding="utf-8").write(txt)
r10 = subprocess.run([sys.executable, RUNNER, "verify", "--case", os.path.join(d, "in/case.json"),
                      "--input-dir", os.path.join(d, "in"), "--out", out, "--work", work],
                     capture_output=True, text=True)
check("T10 tampered cleaned table fails verify", "VERIFY: FAIL" in r10.stdout, r10.stdout[-200:])

# --- T11 determinism: rerun T4, byte-identical result.json ---
random.seed(8)
rows = []
for i in range(40):
    grp = "treated" if i % 2 else "control"
    resp = round((70 if grp == "treated" else 40) + random.gauss(0, 4), 2)
    rtime = round(random.gauss(300, 30), 1)
    rows.append([f"P{i}", grp, resp, rtime])
d11, out11, work11, r11, res11 = run_case(
    {"trap.csv": csv_text(["patient", "group", "response", "response_time"], rows)},
    {"case_id": "t4-trap", "output_contract": CONTRACT},
    task="- 比较 group 两组的 response 是否有差异。\n- 预测 response 并报告回归。")
a = open(os.path.join(out4, "result.json"), "rb").read(); b = open(os.path.join(out11, "result.json"), "rb").read()
check("T11 deterministic result.json", a == b, f"{len(a)} vs {len(b)} bytes")

# --- T12 empty input: honest partial deliverable, exit 0 (v1 crashed) ---
d12, out12, work12, r12, res12 = run_case(
    {}, {"case_id": "t12-empty", "output_contract": CONTRACT}, task="- 分析数据并给出报告。")
check("T12 empty input exit 0 with result", r12.returncode == 0 and bool(res12), r12.stderr[-200:])
check("T12 empty input partial + honest conclusion",
      res12.get("status") == "partial" and len(res12.get("conclusions", [])) >= 1, res12.get("status"))

# --- T13 misdirect guard: broken rerun must not destroy a good result ---
before = open(os.path.join(out12, "result.json"), "rb").read()
empty_in = os.path.join(d12, "empty_in"); os.makedirs(empty_in)
json.dump({"case_id": "t12-empty", "output_contract": CONTRACT}, open(os.path.join(empty_in, "case.json"), "w"))
r13 = subprocess.run([sys.executable, RUNNER, "--auto", "--case", os.path.join(empty_in, "case.json"),
                      "--input-dir", empty_in, "--out", out12, "--work", work12],
                     capture_output=True, text=True)
after = open(os.path.join(out12, "result.json"), "rb").read()
check("T13 guard refuses misdirected rerun", r13.returncode == 3 and "GUARD" in r13.stdout and before == after,
      f"exit={r13.returncode}")

# --- T14 build preserves target; grouping override truly applies ---
d14, out14, work14, r14, res14 = run_case(
    {"g.csv": csv_text(["id", "irrigation", "cultivar", "yield_kg"],
                       [[f"P{i}", ["drip", "flood"][i % 2], ["a", "b", "c"][i % 3], round(5 + (i % 2) * 3 + (i % 3), 2)] for i in range(30)])},
    {"case_id": "t14-build", "output_contract": CONTRACT},
    task="- 预测 yield_kg 建立回归。\n- 比较 irrigation 差异。")
r14b = subprocess.run([sys.executable, RUNNER, "build", "--case", os.path.join(d14, "in/case.json"),
                       "--input-dir", os.path.join(d14, "in"), "--out", out14, "--work", work14],
                      capture_output=True, text=True)
res14b = json.load(open(os.path.join(out14, "result.json")))
check("T14 build preserves target", res14b["analysis_summary"]["target"] == "yield_kg",
      str(res14b["analysis_summary"].get("target")))
json.dump({"grouping_override": "cultivar"}, open(os.path.join(work14, "agent_notes.json"), "w"))
subprocess.run([sys.executable, RUNNER, "build", "--case", os.path.join(d14, "in/case.json"),
                "--input-dir", os.path.join(d14, "in"), "--out", out14, "--work", work14],
               capture_output=True, text=True)
res14c = json.load(open(os.path.join(out14, "result.json")))
check("T14 grouping override applies via build", res14c["group_comparisons"]["grouping"] == "cultivar",
      str(res14c["group_comparisons"].get("grouping")))

# --- T15 XLSX sparse cells keep their columns; serial dates become dates ---
import zipfile as _zf
d15 = tempfile.mkdtemp(prefix="zx_selftest_"); in15 = os.path.join(d15, "in"); os.makedirs(in15)
sheet = ('<?xml version="1.0"?><worksheet><sheetData>'
         '<row r="1"><c r="A1" t="inlineStr"><is><t>visit_date</t></is></c><c r="B1" t="inlineStr"><is><t>dose</t></is></c><c r="C1" t="inlineStr"><is><t>resp</t></is></c></row>'
         + "".join(f'<row r="{i}"><c r="A{i}"><v>{46000 + (i - 2) * 30}</v></c>' + (f'<c r="B{i}"><v>{i * 10}</v></c>' if i % 2 else '') + f'<c r="C{i}"><v>{i}.5</v></c></row>' for i in range(2, 14))
         + '</sheetData></worksheet>')
with _zf.ZipFile(os.path.join(in15, "b.xlsx"), "w") as z: z.writestr("xl/worksheets/sheet1.xml", sheet)
json.dump({"case_id": "t15-xlsx", "output_contract": CONTRACT}, open(os.path.join(in15, "case.json"), "w"))
open(os.path.join(in15, "task.md"), "w").write("- 按 visit_date 分析 resp 时间趋势。\n")
out15, work15 = os.path.join(d15, "out"), os.path.join(d15, "work")
r15 = subprocess.run([sys.executable, RUNNER, "--auto", "--case", os.path.join(in15, "case.json"),
                      "--input-dir", in15, "--out", out15, "--work", work15], capture_output=True, text=True)
cleaned15 = open(os.path.join(out15, "artifacts/cleaned_b_sheet1.csv")).read()
check("T15 sparse xlsx cells stay in column", "2.5" in cleaned15 and ",,2.5" in cleaned15.replace(" ", ""), cleaned15[:120])
ts15 = json.load(open(os.path.join(out15, "artifacts/timeseries.json")))
check("T15 excel serial dates parsed as dates", bool(ts15.get("periods")), str(ts15)[:120])

# --- T16 有/无 binary grouping + Chinese dates ---
rows16 = [[i, "有" if i % 2 else "无", (20 if i % 2 else 10) + i % 3, f"2026年{(i % 6) + 1}月{(i % 27) + 1}日"] for i in range(1, 31)]
d16, out16, work16, r16, res16 = run_case(
    {"t.csv": csv_text(["id", "adverse", "score", "visit_date"], rows16)},
    {"case_id": "t16-cn", "output_contract": CONTRACT},
    task="- 比较 adverse 两组的 score 差异。\n- 按 visit_date 分析 score 趋势。")
gt16 = json.load(open(os.path.join(out16, "artifacts/group_comparisons.json")))
check("T16 有/无 both groups tested", gt16["tests"] and set(gt16["tests"][0]["groups"]) == {"有", "无"}, str(gt16)[:160])
ts16 = json.load(open(os.path.join(out16, "artifacts/timeseries.json")))
check("T16 Chinese dates parsed", bool(ts16.get("periods")), str(ts16)[:120])

# --- T17 asked correlation pair is answered, not the strongest pair ---
random.seed(1)
rows17 = []
for i in range(60):
    base = random.uniform(0, 10)
    wx = random.uniform(0, 10)
    rows17.append([round(base + random.uniform(-.2, .2), 2), round(base * 2 + random.uniform(-.3, .3), 2),
                   round(wx, 2), round(wx * 0.3 + random.uniform(-3, 3), 2)])
d17, out17, work17, r17, res17 = run_case(
    {"t.csv": csv_text(["a1", "b1", "weak_x", "weak_y"], rows17)},
    {"case_id": "t17-ask", "output_contract": CONTRACT}, task="- 分析 weak_x 与 weak_y 的相关性。")
check("T17 headline answers asked pair", "weak_x" in res17["headline_answers"][0]["direct_answer"],
      res17["headline_answers"][0]["direct_answer"][:100])

# --- T18 result-only tamper + empty chain both fail verify ---
res18 = json.load(open(os.path.join(out17, "result.json")))
for c in res18["conclusions"]:
    if c["kind"] == "correlation": c["numbers"]["spearman_rho"] = 0.111; break
json.dump(res18, open(os.path.join(out17, "result.json"), "w"), ensure_ascii=False)
r18 = subprocess.run([sys.executable, RUNNER, "verify", "--case", os.path.join(d17, "in/case.json"),
                      "--input-dir", os.path.join(d17, "in"), "--out", out17, "--work", work17],
                     capture_output=True, text=True)
check("T18 tampered conclusion number fails verify", "FAIL conclusion_numbers_match_artifacts" in r18.stdout, r18.stdout[-200:])
w18 = os.path.join(d17, "work_empty"); os.makedirs(w18)
r18b = subprocess.run([sys.executable, RUNNER, "verify", "--case", os.path.join(d17, "in/case.json"),
                       "--input-dir", os.path.join(d17, "in"), "--out", out17, "--work", w18],
                      capture_output=True, text=True)
check("T18 empty event chain fails verify", "FAIL event_log_matches_result" in r18b.stdout, r18b.stdout[-200:])

# --- T19 same-basename tables + single-column txt is not the fact table ---
d19 = tempfile.mkdtemp(prefix="zx_selftest_"); in19 = os.path.join(d19, "in")
os.makedirs(os.path.join(in19, "a")); os.makedirs(os.path.join(in19, "b"))
open(os.path.join(in19, "a/data.csv"), "w").write(csv_text(["x", "y"], [[i, i * 2] for i in range(8)]))
open(os.path.join(in19, "b/data.csv"), "w").write(csv_text(["p", "q"], [[i * 100, i * 200] for i in range(8)]))
open(os.path.join(in19, "notes.txt"), "w").write("\n".join(f"实验记录第{i}行" for i in range(40)) + "\n")
json.dump({"case_id": "t19-collide", "output_contract": CONTRACT}, open(os.path.join(in19, "case.json"), "w"))
open(os.path.join(in19, "task.md"), "w").write("- 分析数据。\n")
out19, work19 = os.path.join(d19, "out"), os.path.join(d19, "work")
subprocess.run([sys.executable, RUNNER, "--auto", "--case", os.path.join(in19, "case.json"),
                "--input-dir", in19, "--out", out19, "--work", work19], capture_output=True, text=True)
prof19 = json.load(open(os.path.join(out19, "artifacts/profile.json")))
check("T19 same-basename tables both kept", "data" in prof19 and "data__2" in prof19, str(list(prof19)))
fa19 = json.load(open(os.path.join(out19, "artifacts/field_alignment.json")))
check("T19 notes txt is not fact table", fa19["fact_table"] != "notes", fa19["fact_table"])

# --- T20 every chart ships a PNG preview ---
specs20 = json.load(open(os.path.join(out19, "artifacts/chart_specs.json")))
check("T20 all charts have PNG previews",
      bool(specs20) and all(s.get("png_preview") and os.path.exists(os.path.join(out19, s["png_preview"])) for s in specs20),
      str([s.get("png_preview") for s in specs20]))

# --- T21 result-only group tamper: embedded p_holm copy must match artifact ---
def _verify(out_dir, in_dir, work_dir):
    return subprocess.run([sys.executable, RUNNER, "verify", "--case", os.path.join(in_dir, "case.json"),
                           "--input-dir", in_dir, "--out", out_dir, "--work", work_dir],
                          capture_output=True, text=True)
rp4 = os.path.join(out4, "result.json")
res21 = json.load(open(rp4))
orig_holm = res21["group_comparisons"]["tests"][0]["p_holm"]
res21["group_comparisons"]["tests"][0]["p_holm"] = 0.999
json.dump(res21, open(rp4, "w"), ensure_ascii=False)
r21 = _verify(out4, os.path.join(d4, "in"), work4)
check("T21 tampered result p_holm fails verify",
      r21.returncode != 0 and "FAIL result_group_comparisons_match_artifact" in r21.stdout, r21.stdout[-200:])
res21["group_comparisons"]["tests"][0]["p_holm"] = orig_holm
json.dump(res21, open(rp4, "w"), ensure_ascii=False)
r21b = _verify(out4, os.path.join(d4, "in"), work4)
check("T21 restored result passes verify", r21b.returncode == 0 and "VERIFY: PASS" in r21b.stdout, r21b.stdout[-200:])

# --- T22 artifact correlation tamper: r must recompute from cleaned table ---
cp9 = os.path.join(out9, "artifacts/correlations.json"); rp9 = os.path.join(out9, "result.json")
cors22 = json.load(open(cp9)); orig_r = cors22[0]["pearson"]["r"]
cors22[0]["pearson"]["r"] = 0.123
json.dump(cors22, open(cp9, "w"), ensure_ascii=False)
r22 = _verify(out9, os.path.join(d9, "in"), work9)
check("T22 tampered artifact pearson.r fails recompute",
      r22.returncode != 0 and "FAIL correlations_recompute_from_cleaned" in r22.stdout, r22.stdout[-200:])
cors22[0]["pearson"]["r"] = orig_r
json.dump(cors22, open(cp9, "w"), ensure_ascii=False)
# consistent tamper of BOTH copies: cross-match passes, recompute must still catch it
res22 = json.load(open(rp9)); orig_sp = cors22[0]["spearman"]["r"]
cors22[0]["spearman"]["r"] = 0.5; res22["correlations"][0]["spearman"]["r"] = 0.5
json.dump(cors22, open(cp9, "w"), ensure_ascii=False); json.dump(res22, open(rp9, "w"), ensure_ascii=False)
r22b = _verify(out9, os.path.join(d9, "in"), work9)
check("T22 consistent two-copy tamper still fails recompute",
      "FAIL correlations_recompute_from_cleaned" in r22b.stdout
      and "PASS result_correlations_match_artifact" in r22b.stdout, r22b.stdout[-300:])
cors22[0]["spearman"]["r"] = orig_sp; res22["correlations"][0]["spearman"]["r"] = orig_sp
json.dump(cors22, open(cp9, "w"), ensure_ascii=False); json.dump(res22, open(rp9, "w"), ensure_ascii=False)
r22c = _verify(out9, os.path.join(d9, "in"), work9)
check("T22 restored correlations pass verify", r22c.returncode == 0 and "VERIFY: PASS" in r22c.stdout, r22c.stdout[-200:])

# --- T23 consistent group p tamper in both copies fails recompute ---
gp4 = os.path.join(out4, "artifacts/group_comparisons.json")
gc23 = json.load(open(gp4)); res23 = json.load(open(rp4))
orig_p = gc23["tests"][0]["p_value"]
gc23["tests"][0]["p_value"] = 0.5; res23["group_comparisons"]["tests"][0]["p_value"] = 0.5
json.dump(gc23, open(gp4, "w"), ensure_ascii=False); json.dump(res23, open(rp4, "w"), ensure_ascii=False)
r23 = _verify(out4, os.path.join(d4, "in"), work4)
check("T23 consistent group p tamper fails recompute",
      "FAIL group_tests_recompute_from_cleaned" in r23.stdout
      and "PASS result_group_comparisons_match_artifact" in r23.stdout, r23.stdout[-300:])
gc23["tests"][0]["p_value"] = orig_p; res23["group_comparisons"]["tests"][0]["p_value"] = orig_p
json.dump(gc23, open(gp4, "w"), ensure_ascii=False); json.dump(res23, open(rp4, "w"), ensure_ascii=False)

# --- T24 malformed structures fail cleanly (no traceback) ---
res24 = json.load(open(rp9)); res24["correlations"] = "bogus"
json.dump(res24, open(rp9, "w"), ensure_ascii=False)
r24 = _verify(out9, os.path.join(d9, "in"), work9)
check("T24 malformed correlations fails cleanly",
      r24.returncode != 0 and "FAIL result_correlations_match_artifact" in r24.stdout
      and "Traceback" not in (r24.stdout + r24.stderr), (r24.stdout + r24.stderr)[-300:])
res24["correlations"] = json.load(open(cp9))
json.dump(res24, open(rp9, "w"), ensure_ascii=False)
open(cp9, "w").write("{broken")
r24b = _verify(out9, os.path.join(d9, "in"), work9)
check("T24 unparseable artifact fails cleanly",
      r24b.returncode != 0 and "FAIL correlations_recompute_from_cleaned" in r24b.stdout
      and "Traceback" not in (r24b.stdout + r24b.stderr), (r24b.stdout + r24b.stderr)[-300:])
json.dump(json.load(open(rp9))["correlations"], open(cp9, "w"), ensure_ascii=False)

print()
if FAIL:
    print(f"SELFTEST: FAIL ({len(FAIL)}): {FAIL}"); sys.exit(1)
print("SELFTEST: ALL PASS")
