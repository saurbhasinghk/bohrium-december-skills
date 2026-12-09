#!/usr/bin/env python3
"""Ground-truth self-test battery for the sequential-design skill.

Every scenario runs the real CLI (auto/build/verify) on generated inputs
whose true response surface is known to the test but withheld from the
skill. Assertions check dispositions, feasibility, batch quality against
the true surface, contract completeness and the verify gate.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)
SEQOPT = os.path.join(SKILL, "scripts", "seqopt.py")
CASE = os.path.join(HERE, "case_input")
FAILURES = []


def true_y(s):
    bonus = {"DMSO": 0.8, "DMF": 0.0}.get(s["溶剂体系"], 0.0)
    return (22 - 0.0012 * (s["退火温度"] - 140) ** 2 - 0.004 * (s["退火时间"] - 25) ** 2
            - 18 * (s["前驱体浓度"] - 1.25) ** 2 - 3e-7 * (s["旋涂转速"] - 4000) ** 2
            + bonus + 0.0006 * (s["退火温度"] - 140) * (s["退火时间"] - 25))


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + ((" :: " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILURES.append(name)


def run_cli(args, cwd=None):
    r = subprocess.run([sys.executable, SEQOPT] + args, capture_output=True, text=True, cwd=cwd)
    return r


def load(out, name="result.json"):
    return json.load(open(os.path.join(out, name), encoding="utf-8"))


def fresh_case(dst, mutate=None):
    shutil.copytree(CASE, dst, dirs_exist_ok=True)
    if mutate:
        mutate(dst)
    return dst


def auto(inp, tag):
    work = tempfile.mkdtemp(prefix="zpo-%s-work-" % tag)
    out = tempfile.mkdtemp(prefix="zpo-%s-out-" % tag)
    r = run_cli(["auto", "--input-dir", inp, "--work-dir", work, "--out-dir", out])
    return r, work, out


# ---------------------------------------------------------------- T1 main case
def t1():
    r, work, out = auto(CASE, "t1")
    check("T1 auto exit 0", r.returncode == 0, r.stderr[-300:])
    res = load(out)
    check("T1 status complete", res["status"] == "complete", res.get("partial_reasons"))
    check("T1 contract fields all present", all(f in res for f in res["contract_fields"]))
    check("T1 self_check pass", res["self_check"]["passed"], res["self_check"])
    ledger = load(out, "evidence_ledger.json")
    disp = {e["run_id"]: e["disposition"] for e in ledger}
    check("T1 ledger covers 33 rows", len(ledger) == 33, len(ledger))
    check("T1 out-of-bounds run excluded", disp.get("PV-90") == "excluded_infeasible", disp.get("PV-90"))
    check("T1 missing response excluded", disp.get("PV-91") == "excluded_missing_response")
    check("T1 unparseable excluded", disp.get("PV-92") == "excluded_unparseable")
    check("T1 negation-excluded solvent run excluded", disp.get("PV-93") == "excluded_infeasible")
    dec = {d["parameter"]: d for d in load(out, "parameter_decisions.json")}
    check("T1 every parameter decided", len(dec) == 5 and all(d["conclusion"] for d in dec.values()))
    check("T1 solvent fixed to DMSO", dec["溶剂体系"]["recommended_value"] == "DMSO", dec["溶剂体系"])
    check("T1 temperature interval brackets 140",
          dec["退火温度"]["tolerance_interval"][0] <= 140 <= dec["退火温度"]["tolerance_interval"][1],
          dec["退火温度"]["tolerance_interval"])
    verd = {v["candidate_id"]: v for v in load(out, "candidate_verdicts.json")}
    check("T1 plan_v2 infeasible (170C over negation bound)", verd["plan_v2"]["verdict"] == "infeasible_reject")
    check("T1 plan_v1 feasible with prediction near truth",
          verd["plan_v1"]["feasible"] and abs(verd["plan_v1"]["predicted_mean"] - true_y(verd["plan_v1"]["settings"])) < 1.0,
          verd["plan_v1"])
    opt = res["experiment_plan"]["predicted_optimum"]
    check("T1 predicted optimum true PCE >= 22.5", true_y(opt["settings"]) >= 22.5, opt)
    check("T1 optimum band covers truth",
          opt["band"][0] - 0.5 <= true_y(opt["settings"]) <= opt["band"][1] + 0.5, opt)
    check("T1 stopping converged with confirmation batch",
          res["stopping"]["decision"] == "stop_converged" and len(res["next_batch"]) == 2)
    check("T1 batch all feasible & distinct",
          len({json.dumps(e["settings"], sort_keys=True) for e in res["next_batch"]}) == 2)
    v = run_cli(["verify", "--out-dir", out])
    check("T1 verify PASS", v.returncode == 0 and "VERIFY PASS" in v.stdout, v.stdout)
    return work, out


# ------------------------------------------------- T2 early-stage EI batch
def t2():
    def mut(dst):
        lines = open(os.path.join(dst, "runs.csv"), encoding="utf-8").read().splitlines()
        keep = [lines[0]] + [ln for ln in lines[1:] if ln.split(",")[0] in
                             ("PV-%02d" % i for i in range(1, 15))]
        open(os.path.join(dst, "runs.csv"), "w", encoding="utf-8").write("\n".join(keep) + "\n")
        os.remove(os.path.join(dst, "runs_batch2.md"))
    inp = fresh_case(tempfile.mkdtemp(prefix="zpo-t2-in-"), mut)
    r, work, out = auto(inp, "t2")
    res = load(out)
    check("T2 status complete or partial-with-batch", len(res["next_batch"]) >= 4, res["status"])
    batch = res["next_batch"]
    keys = [json.dumps(e["settings"], sort_keys=True) for e in batch]
    check("T2 batch points distinct", len(set(keys)) == len(keys), keys)
    check("T2 batch feasible (T<=160, solvent allowed)",
          all(e["settings"]["退火温度"] <= 160 and e["settings"]["溶剂体系"] != "氯苯" for e in batch))
    best_true_batch = max(true_y(e["settings"]) for e in batch)
    ledger = load(out, "evidence_ledger.json")
    best_obs_true = max(true_y(e["settings"]) for e in ledger if e["disposition"] == "used")
    check("T2 one EI batch beats best observed (true surface)",
          best_true_batch > best_obs_true, (best_true_batch, best_obs_true))
    check("T2 stopping not converged", res["stopping"]["decision"] != "stop_converged")
    v = run_cli(["verify", "--out-dir", out])
    check("T2 verify PASS", v.returncode == 0, v.stdout)


# ------------------------------------------------- T3 encoding damage
def t3():
    def mut(dst):
        text = open(os.path.join(dst, "runs.csv"), encoding="utf-8").read()
        # re-encode as GBK bytes and corrupt one data row with replacement chars
        lines = text.splitlines()
        lines[3] = lines[3].replace("130", "�30")
        open(os.path.join(dst, "runs.csv"), "wb").write("\n".join(lines).encode("gbk", errors="replace"))
    inp = fresh_case(tempfile.mkdtemp(prefix="zpo-t3-in-"), mut)
    r, work, out = auto(inp, "t3")
    check("T3 auto survives GBK+damage", r.returncode == 0 and os.path.exists(os.path.join(out, "result.json")), r.stdout[-200:])
    res = load(out)
    ledger = load(out, "evidence_ledger.json")
    check("T3 ledger still covers rows", len(ledger) >= 30, len(ledger))
    check("T3 damaged row not silently used",
          all(e["disposition"] != "used" for e in ledger if "�" in json.dumps(e["settings"], ensure_ascii=False)))
    v = run_cli(["verify", "--out-dir", out])
    check("T3 verify PASS", v.returncode == 0, v.stdout)


# ------------------------------------------------- T4 constraint conflict
def t4():
    def mut(dst):
        t = open(os.path.join(dst, "task.md"), encoding="utf-8").read()
        t = t.replace("退火温度不得超过 160 °C（基底耐温限制）", "退火温度不得低于 175 °C（工艺下限）")
        open(os.path.join(dst, "task.md"), "w", encoding="utf-8").write(t)
    inp = fresh_case(tempfile.mkdtemp(prefix="zpo-t4-in-"), mut)
    r, work, out = auto(inp, "t4")
    res = load(out)
    check("T4 conflict mode", res["mode"] == "constraint_conflict", res["mode"])
    check("T4 status partial", res["status"] == "partial")
    check("T4 no executable batch", res["next_batch"] == [])
    conf = res["evidence_and_risks"]["conflict_analysis"]
    check("T4 joint relaxations reported", bool(conf and conf["joint_relaxations"]), conf)
    check("T4 stopping stop_no_feasible_region", res["stopping"]["decision"] == "stop_no_feasible_region")
    v = run_cli(["verify", "--out-dir", out])
    check("T4 verify PASS", v.returncode == 0, v.stdout)


# ------------------------------------------------- T5 sparse data
def t5():
    def mut(dst):
        lines = open(os.path.join(dst, "runs.csv"), encoding="utf-8").read().splitlines()
        open(os.path.join(dst, "runs.csv"), "w", encoding="utf-8").write("\n".join(lines[:4]) + "\n")
        os.remove(os.path.join(dst, "runs_batch2.md"))
    inp = fresh_case(tempfile.mkdtemp(prefix="zpo-t5-in-"), mut)
    r, work, out = auto(inp, "t5")
    res = load(out)
    check("T5 explore mode", res["mode"] == "sequential_explore", res["mode"])
    check("T5 no optimum claimed", res["experiment_plan"]["predicted_optimum"] is None)
    dec = load(out, "parameter_decisions.json")
    check("T5 all decisions are exploration/hold",
          all(d["conclusion"] in ("explore_levels_first", "hold_at_incumbent_collect_data") for d in dec),
          [d["conclusion"] for d in dec])
    check("T5 batch predictions withheld",
          all(e.get("predicted_mean") is None for e in res["next_batch"]))
    verd = {v["candidate_id"]: v for v in load(out, "candidate_verdicts.json")}
    check("T5 candidate needs confirmation run",
          verd["plan_v1"]["verdict"] == "feasible_needs_confirmation_run", verd["plan_v1"])
    v = run_cli(["verify", "--out-dir", out])
    check("T5 verify PASS", v.returncode == 0, v.stdout)


# ------------------------------------------------- T6 substring trap
def t6():
    d = tempfile.mkdtemp(prefix="zpo-t6-in-")
    open(os.path.join(d, "case.json"), "w", encoding="utf-8").write(json.dumps(
        {"case_id": "substring-trap", "output_contract": ["experiment_plan", "evidence_and_risks", "confirmation_items"]}))
    open(os.path.join(d, "task.md"), "w", encoding="utf-8").write(
        "# 目标：最大化产率\n\n- 退火温度 80–180 °C。\n- 基片温度 20–60 °C。\n- 反应时间 5–60 min。\n\n总预算 5000 元，每次实验成本约 100 元。\n")
    open(os.path.join(d, "runs.csv"), "w", encoding="utf-8").write(
        "退火温度,基片温度,温度,反应时间,产率\n"
        "100,30,25,20,40\n120,35,26,30,55\n140,40,24,25,70\n160,45,27,35,62\n")
    r, work, out = auto(d, "t6")
    res = load(out)
    dec = load(out, "parameter_decisions.json")
    names = [x["parameter"] for x in dec]
    check("T6 ambiguous 温度 column not a parameter", "温度" not in names, names)
    check("T6 both declared temperatures kept", "退火温度" in names and "基片温度" in names, names)
    notes = load(out, "mining_notes.json")
    check("T6 ambiguity noted", any("substring" in n for n in notes["notes"]), notes["notes"])
    v = run_cli(["verify", "--out-dir", out])
    check("T6 verify PASS", v.returncode == 0, v.stdout)


# ------------------------------------------------- T7 build after fix
def t7():
    def mut(dst):
        t = open(os.path.join(dst, "task.md"), encoding="utf-8").read()
        t = t.replace("- 旋涂转速 2000–6000 rpm，步进 250。\n", "")
        open(os.path.join(dst, "task.md"), "w", encoding="utf-8").write(t)
    inp = fresh_case(tempfile.mkdtemp(prefix="zpo-t7-in-"), mut)
    r, work, out = auto(inp, "t7")
    check("T7 MISSING flags derived domain", "旋涂转速" in r.stdout and "MISSING" in r.stdout, r.stdout[-400:])
    fixes = json.load(open(os.path.join(work, "agent_fixes.json"), encoding="utf-8"))
    fixes["fix.param.旋涂转速.min"] = 2000
    fixes["fix.param.旋涂转速.max"] = 6000
    json.dump(fixes, open(os.path.join(work, "agent_fixes.json"), "w", encoding="utf-8"), ensure_ascii=False)
    b = run_cli(["build", "--work-dir", work, "--out-dir", out, "--case", os.path.join(inp, "case.json")])
    check("T7 build applies fix", "fix.param.旋涂转速.min" in b.stdout, b.stdout[-300:])
    res = load(out)
    check("T7 MISSING cleared for fixed param",
          all("旋涂转速" not in m["item"] for m in res["missing"]), res["missing"])
    v = run_cli(["verify", "--out-dir", out])
    check("T7 verify PASS", v.returncode == 0, v.stdout)


# ------------------------------------------------- T8 determinism + platform layout
def t8():
    r1, w1, o1 = auto(CASE, "t8a")
    r2, w2, o2 = auto(CASE, "t8b")
    b1 = open(os.path.join(o1, "result.json"), "rb").read()
    b2 = open(os.path.join(o2, "result.json"), "rb").read()
    check("T8 deterministic result.json", b1 == b2)
    plat = tempfile.mkdtemp(prefix="zpo-plat-")
    shutil.copytree(os.path.join(SKILL, "scripts"), os.path.join(plat, "weekly-skill", "scripts"))
    work = tempfile.mkdtemp(prefix="zpo-plat-work-")
    out = tempfile.mkdtemp(prefix="zpo-plat-out-")
    r = subprocess.run([sys.executable, os.path.join(plat, "weekly-skill", "scripts", "seqopt.py"),
                        "auto", "--input-dir", CASE, "--work-dir", work, "--out-dir", out],
                       capture_output=True, text=True, cwd="/tmp")
    check("T8 platform-layout run from foreign cwd", r.returncode == 0 and "self_check: PASS" in r.stdout, r.stdout[-200:] + r.stderr[-200:])


def main():
    t1(); t2(); t3(); t4(); t5(); t6(); t7(); t8()
    print()
    if FAILURES:
        print("SELFTEST FAILURES: %s" % FAILURES)
        return 1
    print("SELFTEST ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
