#!/usr/bin/env python3
"""Self-test for RunLedger (synthetic ground-truth fixtures).

Run: python3 samples/selftest.py   (from the package root)
Prints PASS/FAIL per case; final line SELFTEST: ALL PASS on success.
"""

import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from audit import audit_all, audit_run, result_stats  # noqa: E402
from ledger import Ledger, import_runs, normalize_run, scan_runs  # noqa: E402
from protocol import load_protocol, param_bounds, validate_protocol  # noqa: E402

FAILURES = []


def check(name, cond, detail=""):
    print(f"{'PASS' if cond else 'FAIL'}  {name}" + (f" — {detail}" if detail else ""))
    if not cond:
        FAILURES.append(name)


PROTO = load_protocol(os.path.join(HERE, "protocol_enzyme.json"))
RUNS = import_runs(os.path.join(HERE, "runs_enzyme.csv"))
AUDIT = audit_all(RUNS, PROTO)
BY_ID = {a["run_id"]: a for a in AUDIT["runs"]}

# T1 protocol validation
check("T1 protocol valid", validate_protocol(PROTO) == [])
bad = dict(PROTO)
bad["parameters"] = [{"name": "x"}]
check("T1b protocol without bounds rejected", validate_protocol(bad) != [])
check("T1c bounds target+-tol", param_bounds(PROTO["parameters"][0]) == (36.0, 38.0))

# T2 conclusions on planted deviations (ground truth)
expected = {"R01": "reproducible", "R02": "reproducible", "R09": "reproducible",
            "R13": "reproducible", "R07": "reproducible_with_deviations",
            "R08": "reproducible_with_deviations", "R11": "reproducible_with_deviations",
            "R12": "reproducible_with_deviations", "R03": "not_reproducible",
            "R04": "not_reproducible", "R05": "not_reproducible",
            "R06": "not_reproducible", "R10": "not_reproducible", "R14": "not_reproducible"}
check("T2 all 14 conclusions match ground truth",
      all(BY_ID[k]["conclusion"] == v for k, v in expected.items()),
      str({k: BY_ID[k]["conclusion"] for k in expected if BY_ID[k]["conclusion"] != expected[k]}))
codes = {k: [d["code"] for d in v["deviations"]] for k, v in BY_ID.items()}
check("T2b R03 critical temp", "PARAM_OUT_OF_RANGE_CRITICAL" in codes["R03"])
check("T2c R05 step missing", "STEP_MISSING" in codes["R05"])
check("T2d R06 artifact missing", "ARTIFACT_MISSING" in codes["R06"])
check("T2e R08 extra step non-critical", codes["R08"] == ["STEP_EXTRA"])
check("T2f R10 param missing critical", "PARAM_MISSING_CRITICAL" in codes["R10"])
check("T2g R11 duration anomaly", "DURATION_ANOMALY" in codes["R11"], str(codes["R11"]))

# T3 comparability grouping: clean runs share a group; R03 not with them
groups = AUDIT["comparability_groups"]
clean_group = [g for g in groups if "R01" in g["run_ids"]][0]
check("T3 clean runs grouped together",
      {"R01", "R02", "R09", "R13"} <= set(clean_group["run_ids"]), str(clean_group["run_ids"]))
check("T3b R03 excluded from clean group", "R03" not in clean_group["run_ids"])
check("T3c every run in exactly one group",
      sum(g["n"] for g in groups) == 14)

# T4 result statistics split: headline excludes not_reproducible
stats = result_stats(RUNS, AUDIT, PROTO)
h = stats["headline"]
check("T4 headline split", h["n_excluded_not_reproducible"] == 6
      and h["mean_all_runs"] != h["mean_reproducible_only"], json.dumps(h))
clean_vals = [12.4, 12.1, 13.9, 12.2, 12.5, 12.3, 10.8, 12.7]
check("T4b reproducible mean recomputes",
      abs(h["mean_reproducible_only"] - sum(clean_vals) / len(clean_vals)) < 1e-6)

# T5 ledger hash chain + tamper detection + idempotent append
with tempfile.TemporaryDirectory() as td:
    lp = os.path.join(td, "ledger.jsonl")
    led = Ledger(lp)
    for r in RUNS:
        led.append(r)
    check("T5 chain ok", led.verify_chain()[0])
    check("T5b duplicate append idempotent", led.append(RUNS[0]) is None
          and len(led.entries) == 14)
    lines = open(lp, encoding="utf-8").read().splitlines()
    tampered = json.loads(lines[2])
    tampered["parameters"]["temperature_c"] = 37.0  # hide R03 deviation
    lines[2] = json.dumps(tampered, ensure_ascii=False, sort_keys=True)
    open(lp, "w", encoding="utf-8").write("\n".join(lines) + "\n")
    ok, info = Ledger(lp).verify_chain()
    check("T5c tampered record detected", not ok, info)

# T6 directory scan: hashes + utf8 + required-artifact audit
with tempfile.TemporaryDirectory() as td:
    for name, files in (("pack-a", ["SKILL.md", "GITHUB_URL.txt"]),
                        ("pack-b", ["SKILL.md"])):
        d = os.path.join(td, name)
        os.makedirs(d)
        for fn in files:
            open(os.path.join(d, fn), "w", encoding="utf-8").write("x\n")
    proto2 = {"protocol_id": "pack-test", "parameters": [],
              "required_artifacts": ["SKILL.md", "GITHUB_URL.txt"],
              "require_utf8_artifacts": True, "max_files": 50}
    scanned = scan_runs(td, "-a") + scan_runs(td, "-b")
    # scan_runs suffix matches dir names; both scanned above
    a2 = audit_all(scanned, proto2)
    by2 = {a["run_id"]: a for a in a2["runs"]}
    check("T6 scanned complete pack reproducible",
          by2["pack-a"]["conclusion"] == "reproducible", str(by2["pack-a"]))
    check("T6b scanned incomplete pack not_reproducible",
          by2["pack-b"]["conclusion"] == "not_reproducible")

# T7 pipeline end-to-end on the bundled sample + verify + mispoint guard
RUNNER = os.path.join(ROOT, "scripts", "runner.py")
with tempfile.TemporaryDirectory() as td:
    inp = os.path.join(td, "input")
    out = os.path.join(td, "out")
    work = os.path.join(td, "work")
    os.makedirs(inp)
    for fn in ("case.json", "task.md", "protocol_enzyme.json", "runs_enzyme.csv"):
        open(os.path.join(inp, fn), "wb").write(open(os.path.join(HERE, fn), "rb").read())
    cmd = [sys.executable, RUNNER, "--auto", "--case", os.path.join(inp, "case.json"),
           "--task", os.path.join(inp, "task.md"), "--input-dir", inp,
           "--out", out, "--work", work]
    r = subprocess.run(cmd, capture_output=True, text=True)
    check("T7 --auto exit 0", r.returncode == 0, r.stdout + r.stderr)
    result = json.load(open(os.path.join(out, "result.json"), encoding="utf-8"))
    check("T7b result complete + case_id", result["status"] == "complete"
          and result["case_id"] == "zhouxi-enzyme-sample", result["status"])
    check("T7c all contract fields derived", result["unfilled_contract_fields"] == [])
    v = subprocess.run([sys.executable, RUNNER, "verify", "--case",
                        os.path.join(inp, "case.json"), "--input-dir", inp,
                        "--out", out, "--work", work], capture_output=True, text=True)
    check("T7d verify PASS", v.returncode == 0 and "VERIFY: PASS" in v.stdout, v.stdout)
    # mis-pointed input dir must not overwrite the good result
    before = open(os.path.join(out, "result.json"), encoding="utf-8").read()
    empty = os.path.join(td, "empty")
    os.makedirs(empty)
    m = subprocess.run([sys.executable, RUNNER, "--auto", "--case",
                        os.path.join(empty, "case.json"), "--task",
                        os.path.join(empty, "task.md"), "--input-dir", empty,
                        "--out", out, "--work", work], capture_output=True, text=True)
    after = open(os.path.join(out, "result.json"), encoding="utf-8").read()
    check("T7e mispoint guard preserves result", m.returncode == 0
          and "MISPOINT_GUARD" in m.stdout and before == after, m.stdout)
    # tamper delivered ledger -> verify must FAIL
    lp = os.path.join(out, "artifacts", "ledger.jsonl")
    lines = open(lp, encoding="utf-8").read().splitlines()
    e = json.loads(lines[0])
    e["activity_u_ml"] = 99.9
    lines[0] = json.dumps(e, ensure_ascii=False, sort_keys=True)
    open(lp, "w", encoding="utf-8").write("\n".join(lines) + "\n")
    v2 = subprocess.run([sys.executable, RUNNER, "verify", "--case",
                         os.path.join(inp, "case.json"), "--input-dir", inp,
                         "--out", out, "--work", work], capture_output=True, text=True)
    check("T7f verify FAILs on tampered ledger", v2.returncode != 0
          and "VERIFY: FAIL" in v2.stdout, v2.stdout)

# T8 audit_run with no protocol requirements concludes reproducible
empty_run = normalize_run({"run_id": "X1"})
check("T8 empty-requirement run reproducible",
      audit_run(empty_run, {"protocol_id": "p"})["conclusion"] == "reproducible")

print()
if FAILURES:
    print(f"SELFTEST: FAIL ({len(FAILURES)}): {FAILURES}")
    sys.exit(1)
print("SELFTEST: ALL PASS")
