#!/usr/bin/env python3
"""Self-test: run the gate-margin audit on the bundled sample (which
contains buried defects) and on a repaired variant; assert every
buried defect is detected and the verdict is gate-derived."""
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)
SCRIPT = os.path.join(SKILL, "gate_margin_audit.py")
SAMPLE_IN = os.path.join(HERE, "input")


def run(args, **kw):
    return subprocess.run([sys.executable, SCRIPT] + args, capture_output=True, text=True, **kw)


def main():
    tmp = tempfile.mkdtemp(prefix="feas-selftest-")
    out, work = os.path.join(tmp, "out"), os.path.join(tmp, "work")
    case = os.path.join(SAMPLE_IN, "case.json")
    base = ["--case", case, "--task", os.path.join(SAMPLE_IN, "task.md"),
            "--input-dir", SAMPLE_IN, "--out", out, "--work", work]

    r = run(["auto"] + base)
    print(r.stdout.strip())
    assert r.returncode == 0, r.stderr
    result = json.load(open(os.path.join(out, "result.json"), encoding="utf-8"))
    assert result["case_id"] == "sample-feasibility-001"
    for f in ("实验方案", "依据与风险", "确认项", "主结果", "运行状态", "不确定性"):
        assert f in result, f"contract field missing: {f}"
    gates = {g["gate_id"]: g for g in result["gates"]}
    print("verdict:", result["verdict"])
    for gid, g in sorted(gates.items()):
        print(f"  {gid}: {g['verdict']} - {g['finding']}")

    # buried defects that MUST be detected
    assert result["verdict"] == "NOT_FEASIBLE_AS_WRITTEN"
    assert gates["G-BUDGET"]["verdict"] == "FAIL", "86600 > 80000 cap"
    assert gates["G-ARITH-BUDGET"]["verdict"] == "FAIL", "claimed 78000 != 86600"
    assert gates["G-TIME"]["verdict"] == "FAIL", "critical path 57d > 35d window"
    assert gates["G-ARITH-SAMPLE"]["verdict"] == "FAIL", "stated 120 != 4x8=32"
    assert gates["G-POWER"]["verdict"] == "FAIL", "8 independent < required 11"
    assert gates["G-SAMPLE-REACH"]["verdict"] == "FAIL", "inflated 40 > pool 38"
    assert gates["G-PARAM"]["verdict"] == "FAIL", "160C outside [100,150]"
    assert gates["G-EQUIP-CONFLICT"]["verdict"] == "FAIL", "solar simulator double-booked S3/S6"
    assert gates["G-EQUIP-LEAD"]["verdict"] == "FAIL", "chamber lead 30d > first use 10d"
    assert gates["G-RISK"]["verdict"] == "TIGHT", "risks named, no stop rule"
    assert gates["G-ETHICS"]["verdict"] == "TIGHT", "lead waste path named, not granted"
    assert gates["G-DESIGN"]["verdict"] == "PASS", "hypothesis/control/readout/random/blind present"
    for g in gates.values():
        assert g["verdict"] in ("PASS", "TIGHT", "FAIL") and g["decision"], g
    for rk in result["risk_register"]:
        assert rk["conclusion"] and rk["decision"], rk
    assert os.path.exists(os.path.join(work, "agent_judgments.tsv"))

    r = run(["build"] + base)
    print(r.stdout.strip())
    assert r.returncode == 0, r.stderr
    r = run(["verify"] + base)
    print("verify:", r.stdout.strip())
    assert r.returncode == 0 and "PASS" in r.stdout

    # wrong input dir must not overwrite good artifacts
    before = open(os.path.join(out, "result.json"), encoding="utf-8").read()
    r = run(["auto", "--case", os.path.join(tmp, "nope.json"), "--task", "x",
             "--input-dir", tmp, "--out", out, "--work", work])
    print("wrong-dir:", r.stdout.strip())
    assert open(os.path.join(out, "result.json"), encoding="utf-8").read() == before

    # repaired variant: fix every buried defect, verdict must improve
    fixed_in = os.path.join(tmp, "fixed-input")
    shutil.copytree(SAMPLE_IN, fixed_in)
    plan = open(os.path.join(fixed_in, "plan.md"), encoding="utf-8").read()
    plan = (plan.replace("每组独立重复：8", "每组独立重复：12")
                .replace("共 120 件器件", "共 48 件器件")
                .replace("可用样本池：38", "可用样本池：80")
                .replace("时间窗：35 天", "时间窗：65 天")
                .replace("| 湿热老化 1000h | 42天 |", "| 湿热老化 1000h | 42天 |")
                .replace("160 °C", "140 °C")
                .replace("| S6 | 并行批次效率抽测 | 2天 | S2 | 太阳模拟器 |",
                         "| S6 | 并行批次效率抽测 | 2天 | S5 | 太阳模拟器 |")
                .replace("交期 30天", "交期 5天")
                .replace("| ITO 基底 | 120 | 180 | 21600 |", "| ITO 基底 | 80 | 180 | 14400 |")
                .replace("| 钙钛矿前驱体套装 | 10 | 3200 | 32000 |", "| 钙钛矿前驱体套装 | 6 | 3200 | 19200 |")
                .replace("| 封装材料 | 120 | 60 | 7200 |", "| 封装材料 | 80 | 60 | 4800 |")
                .replace("| 预算合计 | 78000 |", "| 预算合计 | 64200 |")
                .replace("应对：每批次保留备用器件，批次间做内标校准。",
                         "应对：每批次保留备用器件，批次间做内标校准。止损：任一组存活器件 < 8 件即停止该组并转人工评估。")
                .replace("实验后集中收集。", "实验后集中收集，已获批学校危废处置预约，伦理批件在档。"))
    open(os.path.join(fixed_in, "plan.md"), "w", encoding="utf-8").write(plan)
    cons = open(os.path.join(fixed_in, "constraints.md"), encoding="utf-8").read()
    cons = cons.replace("项目窗口：35 天", "项目窗口：65 天").replace("可制备 38 件", "可制备 80 件")
    open(os.path.join(fixed_in, "constraints.md"), "w", encoding="utf-8").write(cons)
    out2, work2 = os.path.join(tmp, "out2"), os.path.join(tmp, "work2")
    base2 = ["--case", os.path.join(fixed_in, "case.json"), "--task", os.path.join(fixed_in, "task.md"),
             "--input-dir", fixed_in, "--out", out2, "--work", work2]
    r = run(["auto"] + base2)
    print("repaired:", r.stdout.strip())
    result2 = json.load(open(os.path.join(out2, "result.json"), encoding="utf-8"))
    gates2 = {g["gate_id"]: g for g in result2["gates"]}
    for gid, g in sorted(gates2.items()):
        print(f"  {gid}: {g['verdict']} - {g['finding']}")
    assert result2["verdict"] in ("FEASIBLE", "FEASIBLE_WITH_CONDITIONS"), result2["verdict"]
    assert not any(g["verdict"] == "FAIL" for g in gates2.values())
    r = run(["verify"] + base2)
    assert r.returncode == 0, r.stdout
    print("SELFTEST PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
