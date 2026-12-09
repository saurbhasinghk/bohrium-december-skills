#!/usr/bin/env python3
"""Self-test for the formula-probe skill. Run: python3 sample/selftest.py
(from the skill root). Exits nonzero on any failure; prints PASS count.
All expectations are planted-truth checks on the bundled sample plus
unit checks of the parser/probe machinery."""

import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from latex_parse import (canonical_str, evaluate, identity_check,
                         parse_formula, symbols_of, to_latex)
from probe import (dimension_check, dims_str, limit_probe, parse_unit,
                   probe_claim, probe_identity)

CHECKS = []


def check(name, cond, detail=""):
    CHECKS.append((name, bool(cond), detail))
    print(("PASS " if cond else "FAIL ") + name + (f" — {detail}" if detail and not cond else ""))


def run_cli(args, cwd=None):
    return subprocess.run([sys.executable] + args, capture_output=True,
                          text=True, cwd=cwd or ROOT)


# ---------------------------------------------------------------- parser
ast, notes = parse_formula(r"k = A \exp(-E_a/(R T))")
check("parser: Arrhenius symbols", set(symbols_of(ast)) ==
      {"k", "A", "E_a", "R", "T"}, str(symbols_of(ast)))
check("parser: subscript kept (E_a not Ea)", "E_a" in symbols_of(ast))
check("parser: LaTeX round-trip keeps frac",
      r"\frac" in to_latex(ast) or "/" in to_latex(ast), to_latex(ast))
ast2, _ = parse_formula(r"q = h A_s \Delta T")
check("parser: ΔT fused symbol", "ΔT" in symbols_of(ast2), str(symbols_of(ast2)))
check("parser: A_s distinct from A", "A_s" in symbols_of(ast2))
ast3, _ = parse_formula(r"\omega = \sqrt{k_s/m}")
check("parser: sqrt+subscript", set(symbols_of(ast3)) == {"ω", "k_s", "m"})
ast4, _ = parse_formula("v2 = v0 + a*t", latex_mode=False)
check("parser: plain mode", evaluate(ast4["args"][1],
      {"v0": 3, "a": 2, "t": 4}) == 11)
chain, _ = parse_formula(r"k = A \exp(-E_a/(R T)) = A \exp(E_a/(R T))")
check("parser: chain of 3 sides", chain["op"] == "chain" and len(chain["args"]) == 3)
sum_ast, _ = parse_formula(r"\bar{x} = \frac{\sum_{i=1}^{n} x_i}{n}")
check("parser: sum bounds", "x_i" in symbols_of(sum_ast))

# ------------------------------------------------------- canonical identity
a, _ = parse_formula("(x+1)^2", latex_mode=False)
b, _ = parse_formula("x^2+2*x+1", latex_mode=False)
check("canonical: (x+1)^2 ≡ x^2+2x+1", identity_check(a, b) is True,
      canonical_str(a) + " vs " + canonical_str(b))
a, _ = parse_formula(r"\frac{n R T}{V}")
b, _ = parse_formula(r"\frac{R T n}{V}")
check("canonical: rearrangement identical", identity_check(a, b) is True)
a, _ = parse_formula(r"\frac{1}{2} m v^2")
b, _ = parse_formula(r"m v^2")
check("canonical: dropped 1/2 detected", identity_check(a, b) is False)

# ---------------------------------------------------------------- probing
a, _ = parse_formula(r"A \exp(-E_a/(R T))")
b, _ = parse_formula(r"A \exp(E_a/(R T))")
pr = probe_identity(a, b, ranges={"T": (200, 400)})
check("probe: sign error falsified with counterexample",
      pr["verdict"] == "falsified" and "counterexample" in pr, str(pr)[:200])
a, _ = parse_formula(r"\frac{n R T}{V}")
b, _ = parse_formula(r"\frac{R T n}{V}")
pr = probe_identity(a, b)
check("probe: rearrangement no counterexample in 200 probes",
      pr["verdict"] == "no_counterexample" and pr["probes_evaluated"] == 200,
      str(pr)[:200])
arr, _ = parse_formula(r"k = A \exp(-E_a/(R T))")
res = probe_claim(arr, {"A": 1e13, "E_a": 50000, "R": 8.314, "T": 300}, 37562.0)
check("probe_claim: planted wrong value mismatch",
      res["verdict"] == "mismatch" and abs(res["computed"] - 19674.8866) < 0.01,
      str(res))
res0 = probe_claim(arr, {"A": 1e13, "E_a": 50000, "R": 8.314, "T": 0}, 0.0)
check("probe_claim: T=0 singularity reported, not crashed",
      res0["verdict"] == "cannot_evaluate", str(res0))
lp = limit_probe(arr, "T", "zero_plus",
                 {"A": 1e13, "E_a": 50000, "R": 8.314})
check("limit: Arrhenius k→0 as T→0+", lp["trend"] == "tends_to_zero", str(lp["trend"]))
inv, _ = parse_formula(r"y = 1/T")
lp2 = limit_probe(inv, "T", "zero_plus")
check("limit: 1/T grows unbounded as T→0+", lp2["trend"] == "grows_unbounded")

# ------------------------------------------------------------- dimensions
osc, _ = parse_formula(r"\omega = \sqrt{k_s/m}")
ud = {"ω": parse_unit("1/s"), "k_s": parse_unit("kg/s"), "m": parse_unit("kg")}
dims, probs = dimension_check(osc, ud)
hard = [p for p in probs if p["kind"] == "dimension_mismatch_equation"]
check("dimension: sqrt(kg/s / kg) = T^-1/2 ≠ T^-1 flagged",
      len(hard) == 1 and "T^-1/2" in str(hard[0].get("sides")), str(probs))
ud2 = {"ω": parse_unit("1/s"), "k_s": parse_unit("N/m"), "m": parse_unit("kg")}
dims2, probs2 = dimension_check(osc, ud2)
check("dimension: correct unit N/m passes",
      dims2 is not None and not [p for p in probs2 if "mismatch" in p["kind"]],
      str(probs2))
bad, _ = parse_formula(r"y = \exp(x)")
_, probs3 = dimension_check(bad, {"y": parse_unit("1"), "x": parse_unit("m")})
check("dimension: exp of metres flagged",
      any(p["kind"] == "dimensioned_function_argument" for p in probs3), str(probs3))
check("dimension: compound unit J/(mol*K) parses",
      dims_str(parse_unit("J/(mol*K)")) == "M L^2 T^-2 Θ^-1 N^-1",
      dims_str(parse_unit("J/(mol*K)")))

# ------------------------------------------------------------- pipeline
tmp = tempfile.mkdtemp(prefix="formula-probe-test-")
work, out = os.path.join(tmp, "work"), os.path.join(tmp, "out")
r = run_cli([os.path.join(ROOT, "formula_probe.py"), "--auto",
             "--input-dir", os.path.join(ROOT, "sample"),
             "--work-dir", work, "--out-dir", out])
check("pipeline --auto exits 0 + SELF_CHECK PASS",
      r.returncode == 0 and "SELF_CHECK: PASS" in r.stdout, r.stdout + r.stderr)
result = json.load(open(os.path.join(out, "result.json"), encoding="utf-8"))
by_id = {f["id"]: f for f in result["formulas"]}
check("pipeline: 9 formulas extracted", len(by_id) == 9, str(sorted(by_id)))
check("F1 Arrhenius claim_falsified (19674.89 vs claimed 37562)",
      by_id["F1"]["verdict"] == "claim_falsified", by_id["F1"]["verdict_reason"])
check("F2 chain: sign step does_not_follow",
      any(d["id"] == "F2-chain2" and d["verdict"] == "does_not_follow"
          for d in result["derivation_audit"]), str(result["derivation_audit"])[:300])
check("F3 oscillator dimension_mismatch (kg/s trap)",
      by_id["F3"]["verdict"] == "dimension_mismatch", by_id["F3"]["verdict_reason"])
check("F4 Beer-Lambert verified (A=1000 recomputes)",
      by_id["F4"]["verdict"] == "verified", by_id["F4"]["verdict_reason"])
check("F7 plain v2 verified with ambiguity note",
      by_id["F7"]["verdict"] == "verified" and
      any("ambiguous" in n for n in by_id["F7"]["parse_notes"]),
      str(by_id["F7"]))
check("F8 pressure drop cannot_verify (ζ undefined)",
      by_id["F8"]["verdict"] == "cannot_verify")
check("F9 mojibake formula cannot_verify (encoding damage)",
      by_id["F9"]["verdict"] == "cannot_verify" and
      "encoding" in by_id["F9"]["verdict_reason"])
syms = {e["symbol"]: e for e in result["symbol_table"]}
check("symbols: A vs A_s distinct, c vs c_p distinct",
      {"A", "A_s", "c", "c_p"} <= set(syms))
check("symbols: A notation conflict reported, not merged",
      syms["A"]["unit_conflict"] == ["1/s", "dimensionless"] and
      "conflict" in syms["A"]["conclusion"], syms["A"]["conclusion"])
check("symbols: ζ undefined with concluded row",
      syms["ζ"]["source_class"] == "undefined" and "conclusion" in syms["ζ"])
check("symbols: v definition found across line wrap",
      syms["v"]["definition"] is not None, str(syms["v"]))
check("contract: all fields present, case_id correct",
      result["case_id"] == "sample-formula-probe-001" and
      all(k in result for k in json.load(open(
          os.path.join(ROOT, "sample", "case.json"),
          encoding="utf-8"))["output_contract"]))
check("contract: mystery field honestly null + listed",
      result["同行评审意见"] is None and
      "同行评审意见" in result["unfilled_contract_fields"])
check("status partial with reasons (cannot_verify formulas exist)",
      result["status"] == "partial" and bool(result["status_reason"]))

# flat-file round: add derivations + limit + T=0 test, then build
flat_path = os.path.join(work, "adjudicate_flat.json")
flat = json.load(open(flat_path, encoding="utf-8"))
flat["derivations"] += [
    {"id": "D-valid", "from": r"\frac{n R T}{V}", "to": r"\frac{R T n}{V}",
     "operation": "commute factors"},
    {"id": "D-factor", "from": r"\frac{1}{2} m v^2", "to": r"m v^2",
     "operation": "claimed simplification"},
]
flat["limits"] = [{"formula": "F1", "variable": "T", "approach": "zero_plus",
                   "claim": "k tends to 0 as T approaches 0",
                   "base_values": {"A": 1e13, "E_a": 50000, "R": 8.314},
                   "label": "Arrhenius low-temperature limit"}]
flat["tests"] = [{"formula": "F1",
                  "values": {"A": 1e13, "E_a": 50000, "R": 8.314, "T": 0},
                  "claimed": 0.0, "label": "boundary T=0"}]
json.dump(flat, open(flat_path, "w", encoding="utf-8"),
          ensure_ascii=False, indent=2)
r = run_cli([os.path.join(ROOT, "formula_probe.py"), "build",
             "--input-dir", os.path.join(ROOT, "sample"),
             "--work-dir", work, "--out-dir", out])
check("build exits 0 + SELF_CHECK PASS",
      r.returncode == 0 and "SELF_CHECK: PASS" in r.stdout, r.stdout + r.stderr)
result = json.load(open(os.path.join(out, "result.json"), encoding="utf-8"))
derivs = {d["id"]: d for d in result["derivation_audit"]}
check("build: D-valid holds (canonical identity)",
      derivs["D-valid"]["verdict"] == "holds", str(derivs.get("D-valid")))
check("build: D-factor does_not_follow (dropped 1/2)",
      derivs["D-factor"]["verdict"] == "does_not_follow")
f1 = {f["id"]: f for f in result["formulas"]}["F1"]
check("build: limit probe tends_to_zero recorded",
      f1["checks"]["limits"][0]["trend"] == "tends_to_zero",
      str(f1["checks"].get("limits")))
check("build: T=0 test cannot_evaluate recorded",
      any(t["verdict"] == "cannot_evaluate" for t in f1["checks"]["numeric"]))

# verify + determinism
r = run_cli([os.path.join(ROOT, "formula_probe.py"), "verify",
             os.path.join(out, "result.json")])
check("verify PASS", "VERIFY: PASS" in r.stdout, r.stdout + r.stderr)
digest1 = [ln for ln in r.stdout.splitlines() if "DIGEST" in ln]
out2 = os.path.join(tmp, "out2")
run_cli([os.path.join(ROOT, "formula_probe.py"), "build",
         "--input-dir", os.path.join(ROOT, "sample"),
         "--work-dir", work, "--out-dir", out2])
r2 = run_cli([os.path.join(ROOT, "formula_probe.py"), "verify",
              os.path.join(out2, "result.json")])
digest2 = [ln for ln in r2.stdout.splitlines() if "DIGEST" in ln]
check("deterministic rerun (same digest)", digest1 == digest2 and digest1)

# clean mini-case → completed
mini = os.path.join(tmp, "mini")
os.makedirs(mini)
json.dump({"case_id": "mini-001",
           "output_contract": {"公式转写": "", "变量表": "", "数值核验": ""}},
          open(os.path.join(mini, "case.json"), "w", encoding="utf-8"),
          ensure_ascii=False)
open(os.path.join(mini, "task.md"), "w", encoding="utf-8").write("Verify the formula.\n")
open(os.path.join(mini, "paper.md"), "w", encoding="utf-8").write(
    "# Mini\n\n$$P = \\frac{n R T}{V}$$\n\n"
    "where P is the pressure, n is the amount of substance, R is the "
    "gas constant, T is the temperature, and V is the volume. "
    "Units: P in Pa; n in mol; R in J/(mol*K); T in K; V in m^3. "
    "With n = 2, R = 8.314, T = 300 and V = 0.05 the paper reports "
    "P = 99768.\n")
mwork, mout = os.path.join(tmp, "mwork"), os.path.join(tmp, "mout")
r = run_cli([os.path.join(ROOT, "formula_probe.py"), "--auto",
             "--input-dir", mini, "--work-dir", mwork, "--out-dir", mout])
mres = json.load(open(os.path.join(mout, "result.json"), encoding="utf-8"))
check("clean mini-case: completed + verified",
      mres["status"] == "completed" and
      mres["formulas"][0]["verdict"] == "verified",
      mres["status"] + " " + str(mres["formulas"][0]["verdict_reason"]))
r = run_cli([os.path.join(ROOT, "formula_probe.py"), "verify",
             os.path.join(mout, "result.json")])
check("clean mini-case: verify PASS", "VERIFY: PASS" in r.stdout)

# platform layout: skill installed at /skills/weekly-skill, foreign cwd
skill_dir = os.path.join(tmp, "skills", "weekly-skill")
os.makedirs(skill_dir)
for fn in ("formula_probe.py", "latex_parse.py", "probe.py"):
    shutil.copy(os.path.join(ROOT, fn), skill_dir)
r = run_cli([os.path.join(skill_dir, "formula_probe.py"), "--auto",
             "--input-dir", os.path.join(ROOT, "sample"),
             "--work-dir", os.path.join(tmp, "pwork"),
             "--out-dir", os.path.join(tmp, "pout")], cwd=tmp)
check("platform layout run from foreign cwd",
      r.returncode == 0 and "SELF_CHECK: PASS" in r.stdout, r.stdout + r.stderr)

# no-formula material → honest partial, no fabricated formula
empty = os.path.join(tmp, "empty")
os.makedirs(empty)
json.dump({"case_id": "empty-001", "output_contract": {"公式转写": ""}},
          open(os.path.join(empty, "case.json"), "w", encoding="utf-8"),
          ensure_ascii=False)
open(os.path.join(empty, "task.md"), "w", encoding="utf-8").write("Verify.\n")
open(os.path.join(empty, "notes.md"), "w", encoding="utf-8").write(
    "The snapshot reports an aggregate accuracy of 0.91 but contains "
    "no formula representation and no per-item data.\n")
r = run_cli([os.path.join(ROOT, "formula_probe.py"), "--auto",
             "--input-dir", empty, "--work-dir", os.path.join(tmp, "ework"),
             "--out-dir", os.path.join(tmp, "eout")])
eres = json.load(open(os.path.join(tmp, "eout", "result.json"), encoding="utf-8"))
check("no-formula material: partial + insufficient_evidence, nothing invented",
      eres["status"] == "partial" and eres["formulas"] == [] and
      "insufficient_evidence" in eres["status_reason"], eres["status_reason"])

shutil.rmtree(tmp, ignore_errors=True)
passed = sum(1 for _n, ok, _d in CHECKS if ok)
print(f"\n{passed}/{len(CHECKS)} checks PASS")
sys.exit(0 if passed == len(CHECKS) else 1)
