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

print()
if FAIL:
    print(f"SELFTEST: FAIL ({len(FAIL)}): {FAIL}"); sys.exit(1)
print("SELFTEST: ALL PASS")
