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

# --- T25 dirty input isolation: prior products never become data (v3) ---
random.seed(42)
rows25 = [[f"S{i}", ["drip", "flood"][i % 2], round(5 + (i % 2) * 3 + random.gauss(0, 1), 2)] for i in range(40)]
d25 = tempfile.mkdtemp(prefix="zx_selftest_"); in25 = os.path.join(d25, "in"); os.makedirs(os.path.join(in25, "artifacts"))
open(os.path.join(in25, "data.csv"), "w").write(csv_text(["id", "grp", "yield_kg"], rows25))
open(os.path.join(in25, "artifacts/cleaned_data.csv"), "w").write(csv_text(["id", "grp", "yield_kg"], [[f"S{i}", "drip", 99.9] for i in range(60)]))
json.dump({"case_id": "old", "skill_version": "zhouxi-event-notebook-1.1", "conclusions": [{"id": "C01"}],
           "unfilled_contract_fields": []}, open(os.path.join(in25, "result.json"), "w"))
open(os.path.join(in25, "report.md"), "w").write("# 数据分析报告 — case old（事件溯源分析笔记本）\n- yield_kg 范围 100-200。\n")
json.dump({"case_id": "t25-dirty", "output_contract": CONTRACT}, open(os.path.join(in25, "case.json"), "w"))
open(os.path.join(in25, "task.md"), "w").write("- 比较 grp 两组的 yield_kg 差异。\n")
out25, work25 = os.path.join(d25, "out"), os.path.join(d25, "work")
r25 = subprocess.run([sys.executable, RUNNER, "--auto", "--case", os.path.join(in25, "case.json"),
                      "--input-dir", in25, "--out", out25, "--work", work25], capture_output=True, text=True)
prof25 = json.load(open(os.path.join(out25, "artifacts/profile.json")))
check("T25 stale cleaned table does not become fact/data", list(prof25) == ["data"], str(list(prof25)))
check("T25 dirty input VERIFY PASS", "VERIFY: PASS" in r25.stdout, r25.stdout[-300:])
dic25 = json.load(open(os.path.join(out25, "artifacts/data_dictionary.json")))
check("T25 prior report does not poison dictionary", "yield_kg" not in dic25, str(dic25)[:120])

# --- T26 XLSX whitespace labels round-trip (verify recompute must pass) ---
import zipfile as _zf2, io as _io
rowsxml = '<row r="1"><c r="A1" t="inlineStr"><is><t>grp</t></is></c><c r="B1" t="inlineStr"><is><t>val</t></is></c></row>'
for i in range(2, 22):
    rowsxml += f'<row r="{i}"><c r="A{i}" t="inlineStr"><is><t>{"A " if i % 2 else "B"}</t></is></c><c r="B{i}"><v>{10 + i % 5}</v></c></row>'
buf26 = _io.BytesIO()
with _zf2.ZipFile(buf26, "w") as z: z.writestr("xl/worksheets/sheet1.xml", f'<?xml version="1.0"?><worksheet><sheetData>{rowsxml}</sheetData></worksheet>')
d26, out26, work26, r26, res26 = run_case({"b.xlsx": buf26.getvalue()}, {"case_id": "t26-xlsx", "output_contract": CONTRACT},
                                         task="- 比较 grp 的 val 差异。")
check("T26 xlsx space labels VERIFY PASS", "VERIFY: PASS" in r26.stdout, r26.stdout[-300:])

# --- T27 wide Chinese contract + required_fields discovery ---
cn27 = ["分析摘要", "清洗数据", "清洗规则", "统计结果", "组间比较", "相关分析", "回归模型", "图表", "图表说明", "报告",
        "质量检查", "异常说明", "缺失值处理", "分析方法", "代码", "结论", "限制", "分析计划", "事件日志", "数据字典",
        "敏感性分析", "假设校验", "逐条回答", "不确定性汇总", "图表结论对应", "失败分支", "数据来源"]
d27, out27, work27, r27, res27 = run_case(
    {"data.csv": csv_text(["id", "grp", "yield_kg", "x"], rows25)},
    {"case_id": "t27-cn", "output_contract": cn27}, task="- 比较 grp 的 yield_kg 差异。")
check("T27 wide Chinese contract fully filled", res27["unfilled_contract_fields"] == [], str(res27["unfilled_contract_fields"]))
d27b, out27b, work27b, r27b, res27b = run_case(
    {"data.csv": csv_text(["id", "grp", "yield_kg", "x"], rows25)},
    {"case_id": "t27b", "required_fields": CONTRACT}, task="- 比较 grp 的 yield_kg 差异。")
check("T27 required_fields contract discovered", "VERIFY: PASS" in r27b.stdout and res27b["status"] == "complete",
      r27b.stdout[-200:])

# --- T28 pairwise post-hoc answers "which groups differ" ---
random.seed(3)
rows28 = [[f"S{i}", ["A", "B", "C", "D"][i % 4], round([10, 10, 20, 20][i % 4] + random.gauss(0, 1), 2)] for i in range(60)]
d28, out28, work28, r28, res28 = run_case({"g.csv": csv_text(["id", "grp", "score"], rows28)},
                                         {"case_id": "t28-pw", "output_contract": CONTRACT},
                                         task="- 比较 grp 四组的 score 差异，哪几组之间有差异？")
gc28 = json.load(open(os.path.join(out28, "artifacts/group_comparisons.json")))["tests"][0]
pw_sig = {(p["a"], p["b"]) for p in gc28.get("pairwise", []) if p.get("significant_holm")}
check("T28 pairwise finds A~C, A~D, B~C, B~D only",
      pw_sig == {("A", "C"), ("A", "D"), ("B", "C"), ("B", "D")}, str(pw_sig))
check("T28 headline names significant pairs", "A vs C" in res28["headline_answers"][0]["direct_answer"],
      res28["headline_answers"][0]["direct_answer"][:120])

# --- T29 unit-suffix numerics + synonym/numeric key join ---
rows29 = [[f"S{i}", ["a", "b"][i % 2], f"{10 + i % 7} kg"] for i in range(30)]
d29, out29, work29, r29, res29 = run_case({"u.csv": csv_text(["id", "grp", "weight"], rows29)},
                                         {"case_id": "t29-unit", "output_contract": CONTRACT},
                                         task="- 比较 grp 的 weight 差异。")
prof29 = json.load(open(os.path.join(out29, "artifacts/profile.json")))
check("T29 unit-suffixed column is measurement", prof29["u"]["roles"]["weight"]["role"] == "measurement",
      str(prof29["u"]["roles"]["weight"]))
d29b, out29b, work29b, r29b, res29b = run_case(
    {"fact.csv": csv_text(["id", "y"], [[i, 5 + i % 4] for i in range(1, 21)]),
     "dim.csv": csv_text(["样本编号", "region"], [[f"{i:03d}", ["n", "s"][i % 2]] for i in range(1, 21)])},
    {"case_id": "t29-join", "output_contract": CONTRACT}, task="- 比较 region 的 y 差异。")
fa29 = json.load(open(os.path.join(out29b, "artifacts/field_alignment.json")))
check("T29 synonym+001 keys join onto fact", fa29["fact_table"] == "fact" and fa29["joins"] and fa29["joins"][0]["matched"] == 20,
      str(fa29)[:200])

# --- T30 semicolon decimal commas + columnar JSON ---
txt30 = "id;grp;val\n" + "\n".join(f"S{i};{'a' if i % 2 else 'b'};{10 + i % 5},5" for i in range(20)) + "\n"
d30, out30, work30, r30, res30 = run_case({"eu.csv": txt30}, {"case_id": "t30-eu", "output_contract": CONTRACT},
                                         task="- 比较 grp 的 val 差异。")
desc30 = json.load(open(os.path.join(out30, "artifacts/describe.json")))
check("T30 decimal comma parsed as 12.5 not 125", desc30["val"]["mean"] == 12.5, str(desc30["val"]["mean"]))
col30 = json.dumps({"id": [f"S{i}" for i in range(20)], "grp": ["a" if i % 2 else "b" for i in range(20)],
                    "y": [5 + i % 4 for i in range(20)]})
d30b, out30b, work30b, r30b, res30b = run_case({"col.json": col30}, {"case_id": "t30-json", "output_contract": CONTRACT},
                                               task="- 比较 grp 的 y 差异。")
prof30 = json.load(open(os.path.join(out30b, "artifacts/profile.json")))
check("T30 columnar JSON transposed", prof30["col"]["rows"] == 20 and prof30["col"]["columns"] == ["id", "grp", "y"],
      str(prof30["col"]))

# --- T31 stale artifacts purged on rerun; dup-key conflict disclosed ---
d31, out31, work31, r31, res31 = run_case({"alpha.csv": csv_text(["id", "grp", "y"], rows25)},
                                         {"case_id": "t31", "output_contract": CONTRACT}, task="- 比较 grp 的 yield_kg 差异。")
inp31 = os.path.join(d31, "in2"); os.makedirs(inp31)
open(os.path.join(inp31, "beta.csv"), "w").write(csv_text(["id", "grp", "y"], rows25))
json.dump({"case_id": "t31", "output_contract": CONTRACT}, open(os.path.join(inp31, "case.json"), "w"))
open(os.path.join(inp31, "task.md"), "w").write("- 比较 grp 的 y 差异。\n")
subprocess.run([sys.executable, RUNNER, "--auto", "--case", os.path.join(inp31, "case.json"),
                "--input-dir", inp31, "--out", out31, "--work", work31], capture_output=True, text=True)
check("T31 stale cleaned_alpha purged", not os.path.exists(os.path.join(out31, "artifacts/cleaned_alpha.csv"))
      and os.path.exists(os.path.join(out31, "artifacts/cleaned_beta.csv")))
rows31 = [[f"S{i // 2}", ["a", "b"][i % 2], round(5 + i, 2)] for i in range(20)]
d31b, out31b, work31b, r31b, res31b = run_case({"dup.csv": csv_text(["sample_id", "grp", "y"], rows31)},
                                              {"case_id": "t31-dup", "output_contract": CONTRACT},
                                              task="- 比较 grp 的 y 差异。")
anom31 = json.load(open(os.path.join(out31b, "artifacts/anomalies.json")))
check("T31 dup-key conflict disclosed", any(a.get("code") == "DUP_KEY_CONFLICT" for a in anom31), str(anom31)[:160])

# --- T32 asked-pair scatter exists; pairwise tamper caught by verify ---
random.seed(1)
rows32 = []
for i in range(50):
    base = random.uniform(0, 10); wx = random.uniform(0, 10)
    rows32.append([round(base, 2), round(base * 2 + random.gauss(0, .2), 2), round(wx, 2), round(wx * .5 + random.gauss(0, 2), 2)])
d32, out32, work32, r32, res32 = run_case({"t.csv": csv_text(["a1", "b1", "weak_x", "weak_y"], rows32)},
                                         {"case_id": "t32-chart", "output_contract": CONTRACT},
                                         task="- 分析 weak_x 与 weak_y 的相关性并画散点图。")
specs32 = json.load(open(os.path.join(out32, "artifacts/chart_specs.json")))
check("T32 asked-pair scatter charted", any(s["chart_id"] == "scatter_asked_pair" for s in specs32),
      str([s["chart_id"] for s in specs32]))
gp28 = os.path.join(out28, "artifacts/group_comparisons.json")
gc32 = json.load(open(gp28)); orig_pw = gc32["tests"][0]["pairwise"][0]["p_holm"]
gc32["tests"][0]["pairwise"][0]["p_holm"] = 0.999
json.dump(gc32, open(gp28, "w"), ensure_ascii=False)
r32b = _verify(out28, os.path.join(d28, "in"), work28)
check("T32 tampered pairwise p fails verify", "FAIL group_tests_recompute_from_cleaned" in r32b.stdout,
      r32b.stdout[-250:])
gc32["tests"][0]["pairwise"][0]["p_holm"] = orig_pw
json.dump(gc32, open(gp28, "w"), ensure_ascii=False)

# --- T33 fact scoring: wide short dimension must not outrank observations ---
random.seed(7)
sites33 = [[f"S{i}", 30 + i * 0.1, 120 + i * 0.2, 100 + i * 10, 5 + i, 1000 + i * 100] for i in range(1, 7)]
trials33 = []
for i in range(120):
    g33 = ["A", "B"][i % 2]; y33 = 10 + (5 if g33 == "B" else 0) + random.gauss(0, 1)
    trials33.append([f"S{1 + i % 6}", g33, round(y33, 3), round(y33 * 0.5 + random.gauss(0, 0.5), 3)])
d33, out33, work33, r33, res33 = run_case(
    {"sites.csv": csv_text(["site", "lat", "lon", "altitude_m", "area_ha", "capacity"], sites33),
     "trials.csv": csv_text(["site", "group", "yield_kg", "brix"], trials33)},
    {"case_id": "t33-fact", "output_contract": CONTRACT},
    task="- 比较 group 的 yield_kg 是否有差异。\n- 分析 yield_kg 与 brix 的相关性。\n- 预测 yield_kg。\n")
fa33 = json.load(open(os.path.join(out33, "artifacts/field_alignment.json")))
check("T33 observation table is fact, dimension joined onto it",
      fa33["fact_table"] == "trials" and fa33["joins"] and fa33["joins"][0]["dim_table"] == "sites"
      and fa33["joins"][0]["matched"] == 120, str(fa33)[:240])

# --- T34 join keys: unit-decorated keys stay distinct; missing keys never join ---
random.seed(7)
rows34 = []
for i in range(30):
    code34 = ["5mg", "5g", ""][i % 3]
    resp34 = 10 + (8 if code34 == "5g" else 0) + random.gauss(0, 0.5)
    rows34.append([code34, round(resp34, 3), round(resp34 * 2, 3)])
d34, out34, work34, r34, res34 = run_case(
    {"dim.csv": "code,treatment_label\n5mg,low\n5g,high\n,blankrow\n",
     "fact.csv": csv_text(["code", "response", "aux"], rows34)},
    {"case_id": "t34-key", "output_contract": CONTRACT},
    task="- 比较 treatment_label 的 response 是否有差异。\n")
clean34 = open(os.path.join(out34, "artifacts/cleaned_fact.csv")).read()
check("T34 5mg/5g keys not merged and blank key not grafted",
      "5g" in clean34 and ",high" in clean34 and "blankrow" not in clean34, clean34[:200])

# --- T35 JSON data shapes: dict-of-dicts and arbitrary wrapper keys ---
random.seed(7)
obj35 = {f"subj{i}": {"group": ["A", "B"][i % 2], "score": round(50 + (10 if i % 2 else 0) + random.gauss(0, 2), 3),
                       "aux": round(i * 1.3, 3)} for i in range(40)}
d35, out35, work35, r35, res35 = run_case({"data.json": json.dumps(obj35)},
                                          {"case_id": "t35-jsondict", "output_contract": CONTRACT},
                                          task="- 比较 group 的 score 是否有差异。\n")
check("T35 dict-of-dicts JSON ingested as table",
      res35.get("status") == "complete" and len(res35.get("conclusions", [])) >= 5, str(res35.get("status")))
obj35b = {"measurements": [{"group": ["A", "B"][i % 2], "score": round(50 + (10 if i % 2 else 0) + random.gauss(0, 2), 3),
                            "aux": round(i * 1.3, 3)} for i in range(40)], "instrument": "X1"}
d35b, out35b, work35b, r35b, res35b = run_case({"data.json": json.dumps(obj35b)},
                                                {"case_id": "t35-jsonwrap", "output_contract": CONTRACT},
                                                task="- 比较 group 的 score 是否有差异。\n")
check("T35 measurements-wrapper JSON ingested as table",
      res35b.get("status") == "complete" and len(res35b.get("conclusions", [])) >= 5, str(res35b.get("status")))

# --- T36 prior-product signatures do not isolate legitimate QC JSON ---
random.seed(7)
rows36 = [[["A", "B"][i % 2], round(50 + (10 if i % 2 else 0) + random.gauss(0, 2), 3), round(i * 1.1, 2)] for i in range(40)]
d36, out36, work36, r36, res36 = run_case(
    {"data.csv": csv_text(["group", "score", "aux"], rows36),
     "qc.json": json.dumps({"checks": ["calibration", "blank"], "verdict": "pass", "values": [1.2, 3.4, 5.6]})},
    {"case_id": "t36-qc", "output_contract": CONTRACT}, task="- 比较 group 的 score 是否有差异。\n")
inv36 = {e["path"]: e["kind"] for e in res36.get("sources", [])}
check("T36 QC json with checks/verdict not isolated as prior product",
      inv36.get("qc.json") != "prior_product", str(inv36))

# --- T37 dose grouping: unit-suffixed dose levels group, weight stays outcome ---
random.seed(7)
rows37 = []
for i in range(60):
    resp37 = 10 + [0, 5, 12][i % 3] + random.gauss(0, 1)
    rows37.append([["5mg", "10mg", "20mg"][i % 3], round(resp37, 3), round(resp37 * 0.3, 3)])
d37, out37, work37, r37, res37 = run_case({"trial.csv": csv_text(["dose", "response", "aux"], rows37)},
                                          {"case_id": "t37-dose", "output_contract": CONTRACT},
                                          task="- 比较三组 dose 的 response 是否有差异。\n")
gc37 = json.load(open(os.path.join(out37, "artifacts/group_comparisons.json")))
check("T37 dose levels form the grouping factor",
      gc37["grouping"] == "dose" and any(t["variable"] == "response" and t.get("significant_holm") for t in gc37["tests"]),
      str(gc37.get("grouping")))

# --- T38 quoted decimal commas in a comma CSV parse as decimals ---
random.seed(7)
buf38 = ["group,val,aux"]
for i in range(40):
    v38 = 12.5 + (3 if i % 2 else 0) + random.gauss(0, 0.3)
    buf38.append(f'{"A" if i % 2 == 0 else "B"},"{format(v38, ".2f").replace(".", ",")}",{v38 * 2:.2f}')
d38, out38, work38, r38, res38 = run_case({"data.csv": "\n".join(buf38) + "\n"},
                                          {"case_id": "t38-deccomma", "output_contract": CONTRACT},
                                          task="- 比较 group 的 val 是否有差异。\n")
desc38 = json.load(open(os.path.join(out38, "artifacts/describe.json")))
check("T38 quoted decimal comma mean near 14 not 1400",
      abs(desc38["val"]["mean"] - 14) < 1.0, str(desc38["val"]["mean"]))

# --- T39 heading-form asks are extracted; bare titles are not ---
random.seed(7)
rows39 = [[["A", "B"][i % 2], round(50 + (10 if i % 2 else 0) + random.gauss(0, 2), 3), round(i * 1.1, 2)] for i in range(40)]
task39 = "# 数据分析任务\n\n## 1. 两组 score 是否有差异？\n\n## 2. score 与 aux 的相关性如何？\n\n## 3. 预测 score 需要哪些变量？\n"
d39, out39, work39, r39, res39 = run_case({"data.csv": csv_text(["group", "score", "aux"], rows39)},
                                          {"case_id": "t39-headings", "output_contract": CONTRACT}, task=task39)
cov39 = res39.get("task_coverage", [])
check("T39 heading asks extracted and answered, title not an ask",
      len(cov39) == 3 and all(c["status"] == "answered" for c in cov39), str([(c["ask"], c["status"]) for c in cov39]))

# --- T40 wide table: dictionary-alias asked pair survives the 24-column cap ---
random.seed(7)
cols40 = [f"x{i}" for i in range(28)] + ["moisture_pct", "yield_kg"]
buf40 = [",".join(cols40)]
for i in range(80):
    vals40 = [random.gauss(0, 10) for _ in range(28)]
    m40 = 20 + random.gauss(0, 0.05); y40 = 5 + (m40 - 20) * 40 + random.gauss(0, 0.3)
    buf40.append(",".join(f"{v:.4f}" for v in vals40) + f",{m40:.4f},{y40:.4f}")
d40, out40, work40, r40, res40 = run_case(
    {"wide.csv": "\n".join(buf40) + "\n",
     "dictionary.md": "moisture_pct 含水率，单位 %，范围 0-100。\nyield_kg 产量，单位 kg。\n"},
    {"case_id": "t40-wide", "output_contract": CONTRACT},
    task="- 分析含水率与产量的相关性。\n- 预测产量。\n")
pairs40 = {(p.get("x"), p.get("y")) for p in res40.get("correlations", []) if isinstance(p, dict)}
check("T40 alias-named pair computed and leads correlation conclusions",
      ("moisture_pct", "yield_kg") in pairs40
      and any(c["kind"] == "correlation" and "moisture_pct" in c["claim"] for c in res40.get("conclusions", [])),
      str(sorted(pairs40)[:3]))

# --- T41 contract aliases: no substring misfills ---
random.seed(7)
rows41 = [[["A", "B"][i % 2], round(50 + (10 if i % 2 else 0) + random.gauss(0, 2), 3), round(i * 1.1, 2)] for i in range(40)]
contract41 = ["分类模型", "异常处理", "意图说明", "验证集结果", "清洗步骤", "conclusions"]
d41, out41, work41, r41, res41 = run_case({"data.csv": csv_text(["group", "score", "aux"], rows41)},
                                          {"case_id": "t41-alias", "output_contract": contract41},
                                          task="- 比较 group 的 score 是否有差异。\n")
check("T41 分类模型 maps to classification, 异常处理 to anomalies",
      isinstance(res41.get("分类模型"), dict) and "models" in res41["分类模型"]
      and isinstance(res41.get("异常处理"), list), str(res41.get("分类模型"))[:80])
check("T41 意图说明 is honest null, not charts",
      res41.get("意图说明") is None and "意图说明" in res41.get("unfilled_contract_fields", []),
      str(res41.get("意图说明"))[:80])

# --- T42 integer-coded grouping factor (001/1/2 stay distinct groups) ---
random.seed(5)
rows42 = []
for i in range(60):
    g42 = ["001", "1", "2"][i % 3]; v42 = 10 + [0, 5, 9][i % 3] + random.gauss(0, 1)
    rows42.append([g42, round(v42, 3), round(v42 * 2, 3)])
d42, out42, work42, r42, res42 = run_case({"data.csv": csv_text(["grp", "val", "aux"], rows42)},
                                          {"case_id": "t42-intcode", "output_contract": CONTRACT},
                                          task="- 比较 grp 的 val 差异。\n")
gc42 = json.load(open(os.path.join(out42, "artifacts/group_comparisons.json")))
check("T42 integer-coded grp groups with 001/1/2 distinct",
      gc42["grouping"] == "grp" and gc42["tests"]
      and set(gc42["tests"][0]["groups"].keys()) == {"001", "1", "2"}
      and "VERIFY: PASS" in r42.stdout, str(gc42.get("grouping")))

# --- T43 secondary grouping: the cultivar ask gets its own test ---
random.seed(42)
rows43 = []
pid43 = 0
for irr, base43 in (("drip", 8.5), ("sprinkler", 7.0), ("flood", 5.5)):
    for cul, add43 in (("hongyan", 1.2), ("fenhong", -0.8)):
        for _i in range(8):
            pid43 += 1
            rows43.append([f"P{pid43:02d}", irr, cul, round(base43 + add43 + random.uniform(-.4, .4), 2),
                           round(4.5 + random.uniform(-.3, .3), 2)])
d43, out43, work43, r43, res43 = run_case(
    {"data.csv": csv_text(["plot_id", "irrigation", "cultivar", "yield_kg", "brix"], rows43)},
    {"case_id": "t43-secondary", "output_contract": CONTRACT},
    task="- 比较三种 irrigation 的 yield_kg 是否有差异。\n- 比较 cultivar 两个品种的 yield_kg 是否有差异。\n- 给出一份报告。\n")
check("T43 cultivar ask answered by cultivar test",
      "cultivar" in res43["headline_answers"][1]["direct_answer"]
      and res43["headline_answers"][1]["status"] == "answered",
      res43["headline_answers"][1]["direct_answer"][:120])
check("T43 secondary family in artifact",
      any(t.get("family") == "secondary:cultivar" for t in
          json.load(open(os.path.join(out43, "artifacts/group_comparisons.json")))["tests"]))

# --- T44 categorical outcome: cure-rate comparison, arm is the grouping ---
random.seed(42)
rows44 = []
pid44 = 0
for arm44, p44 in (("treatment", 0.85), ("control", 0.4)):
    for _i in range(40):
        pid44 += 1
        rows44.append([f"S{pid44:02d}", arm44, random.randint(30, 70), "治愈" if random.random() < p44 else "未愈"])
d44, out44, work44, r44, res44 = run_case(
    {"trial.csv": csv_text(["patient_id", "arm", "age", "cured"], rows44)},
    {"case_id": "t44-categorical", "output_contract": CONTRACT},
    task="- 比较 treatment 与 control 两组的治愈率（cured）是否有差异。\n- 比较两组 age 是否有差异。\n- 给出一份报告。\n")
gc44 = json.load(open(os.path.join(out44, "artifacts/group_comparisons.json")))
check("T44 grouping is arm (value-mentioned), not cured", gc44["grouping"] == "arm", str(gc44["grouping"]))
chi44 = [t for t in gc44["tests"] if t.get("family") == "categorical"]
check("T44 chi-square cure-rate test with OR/RD",
      bool(chi44) and chi44[0]["variable"] == "cured" and chi44[0].get("odds_ratio") is not None
      and "治愈" in res44["headline_answers"][0]["direct_answer"],
      str(chi44)[:200])
check("T44 age ask answered by arm test",
      "arm" in res44["headline_answers"][1]["direct_answer"], res44["headline_answers"][1]["direct_answer"][:120])

# --- T45 wide paired pre/post ---
random.seed(42)
rows45 = []
for i in range(1, 21):
    pre45 = random.uniform(40, 60)
    rows45.append([f"S{i:02d}", round(pre45, 1), round(pre45 + random.uniform(6, 12), 1)])
d45, out45, work45, r45, res45 = run_case(
    {"paired.csv": csv_text(["subj_id", "pre_score", "post_score"], rows45)},
    {"case_id": "t45-widepaired", "output_contract": CONTRACT},
    task="- 比较治疗前后 score 的差异（pre_score 与 post_score）。\n- 给出一份报告。\n")
check("T45 wide paired test answers the ask",
      res45["headline_answers"][0]["status"] == "answered"
      and "配对差值" in res45["headline_answers"][0]["direct_answer"]
      and "Paired t-test" in res45["headline_answers"][0]["direct_answer"],
      res45["headline_answers"][0]["direct_answer"][:160])

# --- T46 long paired: repeated subject rows must not use independent test ---
random.seed(42)
rows46 = []
for i in range(1, 21):
    pre46 = random.uniform(40, 60)
    rows46.append([f"S{i:02d}", "治疗前", round(pre46, 1)])
    rows46.append([f"S{i:02d}", "治疗后", round(pre46 + random.uniform(6, 12), 1)])
d46, out46, work46, r46, res46 = run_case(
    {"long.csv": csv_text(["subj_id", "timepoint", "score"], rows46)},
    {"case_id": "t46-longpaired", "output_contract": CONTRACT},
    task="- 比较治疗前后 score 的差异。\n- 给出一份报告。\n")
gc46 = json.load(open(os.path.join(out46, "artifacts/group_comparisons.json")))
check("T46 long paired substitution (dz, not independent d)",
      gc46["tests"] and gc46["tests"][0].get("paired", {}).get("mode") == "long"
      and gc46["tests"][0]["effect_size_name"] == "Cohen dz"
      and gc46["tests"][0]["effect_size"] > 3,
      str(gc46["tests"])[:200])

# --- T47 dictionary-declared sentinel -999 becomes missing ---
random.seed(42)
rows47 = [[i, "A" if i % 2 else "B", -999 if i in (5, 11, 19) else round(random.uniform(5, 9), 2)] for i in range(1, 31)]
d47, out47, work47, r47, res47 = run_case(
    {"d.csv": csv_text(["id", "grp", "yield_kg"], rows47),
     "dictionary.md": "# 数据字典\n- id: 编号 primary key\n- grp: 分组\n- yield_kg: 产量，单位 kg，范围 0-15，-999 表示缺失\n"},
    {"case_id": "t47-sentinel", "output_contract": CONTRACT},
    task="- 清洗数据，处理缺失与异常。\n- 比较 grp 两组 yield_kg 差异。\n- 给出一份报告。\n")
desc47 = json.load(open(os.path.join(out47, "artifacts/describe.json")))
check("T47 sentinel excluded from mean (n=27, mean in 5-9)",
      desc47["yield_kg"]["n"] == 27 and 5 < desc47["yield_kg"]["mean"] < 9,
      str(desc47["yield_kg"]))

# --- T48 mixed units kg/g convert to dictionary unit ---
random.seed(42)
rows48 = []
for i in range(1, 31):
    kg48 = random.uniform(1.0, 1.4)
    rows48.append([i, "A" if i % 3 else "B", f"{kg48:.2f} kg" if i % 2 else f"{int(kg48 * 1000)} g"])
d48, out48, work48, r48, res48 = run_case(
    {"d.csv": csv_text(["id", "grp", "weight"], rows48),
     "dictionary.md": "# 数据字典\n- id: 编号 primary key\n- grp: 分组\n- weight: 重量，单位 kg\n"},
    {"case_id": "t48-unitmix", "output_contract": CONTRACT},
    task="- 描述 weight 的分布。\n- 比较 grp 两组 weight 差异。\n- 给出一份报告。\n")
desc48 = json.load(open(os.path.join(out48, "artifacts/describe.json")))
check("T48 unit mix unified to kg (mean ~1.2 not ~613)",
      1.0 < desc48["weight"]["mean"] < 1.4, str(desc48["weight"]["mean"]))
check("T48 describe ask extracted and answered",
      res48["headline_answers"][0]["status"] == "answered"
      and "weight" in res48["headline_answers"][0]["direct_answer"],
      res48["headline_answers"][0]["direct_answer"][:120])

# --- T49 daily trend inside one month ---
random.seed(42)
rows49 = [[f"2026-03-{dd:02d}", round(10 + dd * 0.8 + random.uniform(-.5, .5), 2)] for dd in range(1, 16)]
d49, out49, work49, r49, res49 = run_case(
    {"ts.csv": csv_text(["day", "value"], rows49)},
    {"case_id": "t49-daily", "output_contract": CONTRACT},
    task="- 分析 value 随时间的变化趋势。\n- 给出一份报告。\n")
ts49 = json.load(open(os.path.join(out49, "artifacts/timeseries.json")))
check("T49 daily granularity trend computed",
      ts49.get("granularity") == "day" and ts49.get("trend_slope_per_period", 0) > 0.5
      and ts49.get("trend_slope_ci95"), str(ts49)[:200])

# --- T50 n=1 level disclosed, not silently dropped ---
random.seed(42)
rows50 = [[i, "A", round(random.uniform(50, 60), 1)] for i in range(1, 13)] + \
         [[i, "B", round(random.uniform(60, 70), 1)] for i in range(13, 25)] + [[25, "C", 99.0]]
d50, out50, work50, r50, res50 = run_case(
    {"d.csv": csv_text(["id", "grp", "score"], rows50)},
    {"case_id": "t50-tinylevel", "output_contract": CONTRACT},
    task="- 比较 A、B、C 三组 score 是否有差异。\n- 给出一份报告。\n")
check("T50 excluded level C named in claim",
      "未纳入检验的水平：C" in res50["headline_answers"][0]["direct_answer"],
      res50["headline_answers"][0]["direct_answer"][:200])

# --- T51 strict-JSON deliverable under perfect collinearity ---
random.seed(42)
rows51 = []
for i in range(1, 31):
    x51 = random.uniform(1, 10)
    rows51.append([i, round(x51, 2), round(2 * x51, 2), 5, round(3 * x51 + random.uniform(-1, 1), 2)])
d51, out51, work51, r51, res51 = run_case(
    {"d.csv": csv_text(["id", "x1", "x2", "const_col", "y"], rows51)},
    {"case_id": "t51-collinear", "output_contract": CONTRACT},
    task="- 预测 y：建立回归模型。\n- 给出一份报告。\n")
raw51 = open(os.path.join(out51, "result.json")).read()
check("T51 no Infinity/NaN tokens in result.json",
      "Infinity" not in raw51 and "NaN" not in raw51)
check("T51 VIF non-computability disclosed, not 'no collinearity'",
      any("VIF 不可算" in c["claim"] for c in res51["conclusions"] if c["kind"] == "regression"))

# --- T52 ask extraction: 统计/找出最高 are asks; extreme computed ---
random.seed(42)
rows52 = [[i, "A" if i % 2 else "B", round(random.uniform(50, 90), 1)] for i in range(1, 21)]
d52, out52, work52, r52, res52 = run_case(
    {"d.csv": csv_text(["id", "grp", "score"], rows52)},
    {"case_id": "t52-asks", "output_contract": CONTRACT},
    task="- 统计各组 score 的平均值。\n- 找出 score 最高的学员编号。\n- 给出一份报告。\n")
check("T52 three asks extracted (none silently dropped)",
      len(res52["headline_answers"]) == 3, str([h["ask"] for h in res52["headline_answers"]]))
top52 = max(rows52, key=lambda r: r[2])
check("T52 extreme ask names the top row",
      f"id={top52[0]}" in res52["headline_answers"][1]["direct_answer"]
      and str(top52[2]) in res52["headline_answers"][1]["direct_answer"],
      res52["headline_answers"][1]["direct_answer"][:160])
check("T52 per-group means headline uses group conclusion",
      "各组（n/均值/中位数）" in res52["headline_answers"][0]["direct_answer"],
      res52["headline_answers"][0]["direct_answer"][:160])

# --- T53 categorical x categorical association ---
random.seed(42)
rows53 = []
for i in range(1, 61):
    sex53 = "男" if i % 2 else "女"
    smk53 = "吸烟" if random.random() < (0.5 if sex53 == "男" else 0.15) else "不吸烟"
    rows53.append([i, sex53, smk53, round(random.uniform(18, 30), 1)])
d53, out53, work53, r53, res53 = run_case(
    {"d.csv": csv_text(["id", "sex", "smoker", "bmi"], rows53)},
    {"case_id": "t53-catcat", "output_contract": CONTRACT},
    task="- 分析 sex 与 smoker 是否有关联。\n- 比较 sex 两组 bmi 差异。\n- 给出一份报告。\n")
check("T53 association ask answered by chi-square conclusion",
      res53["headline_answers"][0]["status"] == "answered"
      and "Cramér V" in res53["headline_answers"][0]["direct_answer"],
      res53["headline_answers"][0]["direct_answer"][:160])

# --- T54 effect-size CI + chart-data tamper detection ---
specs54 = json.load(open(os.path.join(out53, "artifacts/chart_specs.json")))
check("T54 heatmap spec carries matrix",
      any(s["chart_id"] == "heatmap_corr" and isinstance(s.get("data", {}).get("matrix"), list) for s in specs54)
      or not any(s["chart_id"] == "heatmap_corr" for s in specs54))
gc54 = json.load(open(os.path.join(out43, "artifacts/group_comparisons.json")))
check("T54 effect-size CIs present and contain estimates",
      all(t.get("effect_size_ci95") and t["effect_size_ci95"][0] <= t["effect_size"] <= t["effect_size_ci95"][1]
          for t in gc54["tests"] if "p_value" in t),
      str([t.get("effect_size_ci95") for t in gc54["tests"]]))
# tamper chart data -> verify must FAIL chart_data_matches_artifacts
specs54b = json.load(open(os.path.join(out43, "artifacts/chart_specs.json")))
for s54 in specs54b:
    if s54["chart_id"] == "box_group":
        first_g = next(iter(s54["data"])); s54["data"][first_g]["median"] += 1.0
json.dump(specs54b, open(os.path.join(out43, "artifacts/chart_specs.json"), "w"), ensure_ascii=False, indent=2)
r54 = subprocess.run([sys.executable, RUNNER, "verify", "--case", os.path.join(d43, "in/case.json"),
                      "--input-dir", os.path.join(d43, "in"), "--out", out43, "--work", work43],
                     capture_output=True, text=True)
check("T54 tampered chart data fails verify",
      "FAIL chart_data_matches_artifacts" in r54.stdout, r54.stdout[-300:])
# tamper effect CI in artifact -> recompute must FAIL
gc54b = json.load(open(os.path.join(out44, "artifacts/group_comparisons.json")))
gc54b["tests"][0]["effect_size_ci95"] = [9.0, 9.5]
json.dump(gc54b, open(os.path.join(out44, "artifacts/group_comparisons.json"), "w"), ensure_ascii=False, indent=2)
r54b = subprocess.run([sys.executable, RUNNER, "verify", "--case", os.path.join(d44, "in/case.json"),
                       "--input-dir", os.path.join(d44, "in"), "--out", out44, "--work", work44],
                      capture_output=True, text=True)
check("T54 tampered effect CI fails recompute",
      "FAIL group_tests_recompute_from_cleaned" in r54b.stdout, r54b.stdout[-300:])

# --- T55 coverage honesty: unasked-column comparison is partial, not answered ---
random.seed(42)
rows55 = [[i, "A" if i % 2 else "B", round(random.uniform(50, 60), 1)] for i in range(1, 31)]
d55, out55, work55, r55, res55 = run_case(
    {"d.csv": csv_text(["id", "grp", "score"], rows55)},
    {"case_id": "t55-honesty", "output_contract": CONTRACT},
    task="- 比较 site 两组的 score 是否有差异。\n- 给出一份报告。\n")
check("T55 missing-column ask is partial with named reason",
      res55["headline_answers"][0]["status"] == "partial"
      and "site" in res55["headline_answers"][0]["direct_answer"],
      res55["headline_answers"][0]["direct_answer"][:200])

# --- T56 ANCOVA: adjusted effect with grouping dummies ---
random.seed(42)
rows56 = []
pid56 = 0
for irr56, base56 in (("drip", 9.0), ("flood", 6.0)):
    for _i in range(24):
        pid56 += 1
        fert56 = random.uniform(20, 80)
        rows56.append([f"P{pid56:02d}", irr56, round(fert56, 1),
                       round(base56 + fert56 * 0.03 + random.uniform(-.5, .5), 2)])
d56, out56, work56, r56, res56 = run_case(
    {"data.csv": csv_text(["plot_id", "irrigation", "fertilizer_kg", "yield_kg"], rows56)},
    {"case_id": "t56-ancova", "output_contract": CONTRACT},
    task="- 控制 irrigation 后，fertilizer_kg 对 yield_kg 的影响如何？\n- 给出一份报告。\n")
reg56 = [c for c in res56["conclusions"] if c["kind"] == "regression"]
check("T56 ANCOVA dummies + adjusted coefficient reported",
      bool(reg56) and reg56[0]["numbers"].get("adjusted_for") == "irrigation"
      and "校正后 fertilizer_kg 系数" in reg56[0]["claim"]
      and any(c["predictor"].startswith("irrigation=") for c in reg56[0]["numbers"]["coefficients"]),
      reg56[0]["claim"][:200] if reg56 else "no regression conclusion")
check("T56 ANCOVA ask answered",
      res56["headline_answers"][0]["status"] == "answered", res56["headline_answers"][0]["direct_answer"][:120])

# --- T57 subgroup correlations ---
random.seed(42)
rows57 = []
pid57 = 0
for cul57, slope57 in (("hongyan", 0.05), ("fenhong", -0.04)):
    for _i in range(30):
        pid57 += 1
        fert57 = random.uniform(20, 80)
        rows57.append([f"P{pid57:02d}", cul57, round(fert57, 1),
                       round(5 + fert57 * slope57 + random.uniform(-.4, .4), 2)])
d57, out57, work57, r57, res57 = run_case(
    {"data.csv": csv_text(["plot_id", "cultivar", "fertilizer_kg", "yield_kg"], rows57)},
    {"case_id": "t57-subgroup", "output_contract": CONTRACT},
    task="- 分 cultivar 看 fertilizer_kg 与 yield_kg 的相关性。\n- 给出一份报告。\n")
sub57 = [c for c in res57["conclusions"] if c["kind"] == "correlation" and c["numbers"].get("subgroup_by")]
check("T57 subgroup correlations computed per cultivar",
      len(sub57) == 2 and {c["numbers"]["subgroup_level"] for c in sub57} == {"hongyan", "fenhong"}
      and res57["headline_answers"][0]["status"] == "answered"
      and "亚组内" in res57["headline_answers"][0]["direct_answer"],
      str([c["claim"][:60] for c in sub57]))

# --- T58 Fisher exact on small expected counts + binary outcome rate ---
random.seed(42)
rows58 = []
pid58 = 0
for arm58, p58 in (("treatment", 0.9), ("control", 0.3)):
    for _i in range(12):
        pid58 += 1
        rows58.append([f"S{pid58:02d}", arm58, 1 if random.random() < p58 else 0])
d58, out58, work58, r58, res58 = run_case(
    {"trial.csv": csv_text(["patient_id", "arm", "recovered"], rows58)},
    {"case_id": "t58-fisher", "output_contract": CONTRACT},
    task="- 比较 treatment 与 control 两组的 recovered 康复率是否有差异。\n- 给出一份报告。\n")
gc58 = json.load(open(os.path.join(out58, "artifacts/group_comparisons.json")))
chi58 = [t for t in gc58["tests"] if t.get("family") == "categorical"]
check("T58 binary outcome rate test present",
      bool(chi58) and chi58[0]["variable"] == "recovered" and chi58[0].get("event_level") == "1",
      str(chi58)[:200])
check("T58 Fisher used when expected counts small (or chi-square with note)",
      bool(chi58) and ("Fisher" in chi58[0]["test"] or chi58[0]["min_expected"] >= 5
                       or "期望频数" in chi58[0].get("note", "")),
      str(chi58[0].get("test") if chi58 else None))

print()
if FAIL:
    print(f"SELFTEST: FAIL ({len(FAIL)}): {FAIL}"); sys.exit(1)
print("SELFTEST: ALL PASS")
