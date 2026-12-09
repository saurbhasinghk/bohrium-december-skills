#!/usr/bin/env python3
"""Self-test for trace_audit.py: trap unit checks + end-to-end runs.

Run: python3 sample/selftest.py   (from the package root)
Prints SELFTEST: PASS / FAIL. Stdlib only; uses temp directories.
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import trace_audit as ta  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(f"{'ok  ' if cond else 'FAIL'} {name} {detail}")
    if not cond:
        FAILS.append(name)


# --- trap unit checks -----------------------------------------------------
check("short-sentence kept", len(ta.segment("差异无统计学意义。p=0.032。")) == 2)
check("decimal not split", len(ta.segment("总分为23.48±3.10，p=0.019。")) == 1)
check("hanzi-glued group count", ta.first_count("共3组，每组30人", ta.GROUP_PATTERNS) == 3)
check("chinese numeral per-group", ta.find_counts("每组三十二人", ta.PER_GROUP_PATTERNS)[0][0] == 32)
check("cn numeral 120", ta.cn_to_int("一百二十") == 120)
check("negated significance", ta.sig_polarity("差异无统计学意义（p=0.032）") == "negated")
check("asserted significance", ta.sig_polarity("差异有统计学意义") == "asserted")
check("insignificant trap", ta.sig_polarity("the result was insignificant") == "negated")
check("non-random trap", ta.polarity_of("非随机分组", ta.RAND_NEG, ta.RAND_POS) == "negated")
check("unblinded trap", ta.polarity_of("评价者未设盲", ta.BLIND_NEG, ta.BLIND_POS) == "negated")
check("uncorrected trap", ta.polarity_of("未进行多重比较校正", ta.CORR_NEG, ta.CORR_POS) == "negated")
check("citation marker not a number", ta.strip_citations("见文献[12]与[3-5]").count("12") == 0)
check("hanzi-glued F extracted",
      ta.F_RE.search("三组总分比较F(2,89)=4.62") is not None)
check("grim impossible", ta.grim_check("23.48", 30)["possible"] is False)
check("grim possible", ta.grim_check("24.50", 40)["possible"] is True)
check("t->p", abs(ta.t_two_sided_p(2.41, 58) - 0.0191) < 0.001)
moji = "干预组总分为23.48±3.10。".encode("utf-8").decode("latin-1")
fixed, repaired = ta.repair_mojibake("标题行\n" + moji)
check("mojibake per-line repair", repaired and "干预组" in fixed)


def run_case(case_dir, work_root):
    inp, out, work = work_root / "input", work_root / "output", work_root / "work"
    for d in (inp, out, work):
        d.mkdir(parents=True, exist_ok=True)
    for p in Path(case_dir).iterdir():
        (inp / p.name).write_bytes(p.read_bytes())
    script = str(ROOT / "trace_audit.py")
    base = ["--case", str(inp / "case.json"), "--task", str(inp / "task.md"),
            "--input-dir", str(inp), "--out-dir", str(out), "--work-dir", str(work)]
    r1 = subprocess.run([sys.executable, script, "auto"] + base, capture_output=True, text=True)
    r2 = subprocess.run([sys.executable, script, "build"] + base, capture_output=True, text=True)
    r3 = subprocess.run([sys.executable, script, "verify", "--case", str(inp / "case.json"),
                         "--out-dir", str(out)], capture_output=True, text=True)
    payload = json.loads((out / "result.json").read_text(encoding="utf-8"))
    return r1, r2, r3, payload, out, work


with tempfile.TemporaryDirectory() as td:
    td = Path(td)
    r1, r2, r3, p, out, work = run_case(ROOT / "sample/planted-case", td / "p")
    check("planted auto", "AUTO:" in r1.stdout and r1.returncode == 0, r1.stdout.strip().splitlines()[0] if r1.stdout else r1.stderr)
    check("planted MISSING honest", "MISSING: journal_submission_id" in r1.stdout)
    check("planted build", "SELF_CHECK: PASS" in r2.stdout)
    check("planted verify", "VERIFY: PASS" in r3.stdout)
    check("planted case_id", p["case_id"] == "SELFTEST-MS-33-PLANTED")
    check("planted problems>=15", p["summary"]["problem"] >= 15, str(p["summary"]["item_verdict_counts"]))
    check("planted decision errors", p["summary"]["recomputation_counts"].get("decision_error", 0) >= 3)
    check("planted hanzi flow", p["summary"]["flow"]["group_count"] == 3 and p["summary"]["flow"]["per_group_ns"] == [32])
    check("no pending bucket", all(it["verdict"] for it in p["checklist"]))
    check("cannot_judge names material",
          all(it["missing_material"] for it in p["checklist"] if it["verdict"] == "cannot_judge"))
    # agent override through the one flat file
    notes = work / "agent_notes.tsv"
    lines = notes.read_text(encoding="utf-8").splitlines()
    lines = [ln if not ln.startswith("D3\t") else "D3\tproblem\tmajor\tAgent: comparator described but usual-care content undefined at MS §methods ¶1 S2\tDefine usual-care content per group."
             for ln in lines]
    notes.write_text("\n".join(lines), encoding="utf-8")
    script = str(ROOT / "trace_audit.py")
    base = ["--case", str(td / "p/input/case.json"), "--task", str(td / "p/input/task.md"),
            "--input-dir", str(td / "p/input"), "--out-dir", str(out), "--work-dir", str(work)]
    r4 = subprocess.run([sys.executable, script, "build"] + base, capture_output=True, text=True)
    p2 = json.loads((out / "result.json").read_text(encoding="utf-8"))
    d3 = [it for it in p2["checklist"] if it["item_id"] == "D3"][0]
    check("override applied", d3["verdict"] == "problem" and p2["change_records"], r4.stdout.strip())
    # determinism: rerun auto into a fresh dir, compare summaries
    _, _, _, p3, _, _ = run_case(ROOT / "sample/planted-case", td / "p2")
    check("determinism", p3["summary"] == p["summary"])
    # clean control
    _, _, _, pc, _, _ = run_case(ROOT / "sample/clean-case", td / "c")
    check("clean all pass", pc["summary"]["item_verdict_counts"] == {"pass": 24} and pc["status"] == "completed",
          str(pc["summary"]["item_verdict_counts"]))
    # mojibake control
    _, _, _, pm, _, _ = run_case(ROOT / "sample/mojibake-case", td / "m")
    check("mojibake repaired+recomputed",
          any("repaired" in u for u in pm["uncertainties"]) and
          pm["summary"]["recomputation_counts"].get("decision_error", 0) >= 1)
    # fallback: empty input dir still yields a partial artifact set
    ein, eout, ework = td / "e/in", td / "e/out", td / "e/work"
    for d in (ein, eout, ework):
        d.mkdir(parents=True, exist_ok=True)
    (ein / "case.json").write_text(json.dumps(
        {"case_id": "SELFTEST-MS-33-EMPTY", "output_contract": ["review_report", "findings"]}),
        encoding="utf-8")
    (ein / "task.md").write_text("task", encoding="utf-8")
    r5 = subprocess.run([sys.executable, script, "auto", "--case", str(ein / "case.json"),
                         "--task", str(ein / "task.md"), "--input-dir", str(ein),
                         "--out-dir", str(eout), "--work-dir", str(ework)],
                        capture_output=True, text=True)
    pe = json.loads((eout / "result.json").read_text(encoding="utf-8"))
    check("fallback partial artifact set",
          r5.returncode == 0 and pe["status"] == "partial" and pe["case_id"] == "SELFTEST-MS-33-EMPTY"
          and "review_report" in pe and "findings" in pe)

print("SELFTEST:", "FAIL " + ",".join(FAILS) if FAILS else "PASS")
sys.exit(1 if FAILS else 0)
