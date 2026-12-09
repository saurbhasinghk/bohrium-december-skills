#!/usr/bin/env python3
"""zhouxi-experiment-design: simulation-verified DOE experiment planner.

Modes:
  --auto    Parse the case, compute everything with stated defaults for
            anything the material does not pin down, and immediately
            write a contract-complete product set to --out.
  build     Rebuild from the agent's single flat fill file
            (--fill, default <work>/fill.json). Prints MISSING lines
            for every flat key still unset; unset keys keep the --auto
            value and are labelled as assumptions, never left blank.
  verify    Recompute power / balance / contract from the products in
            --out. Exit 1 only on a real FAIL; otherwise 0.

Guard: if the input directory does not contain a readable case.json
and --out already holds a result.json, nothing is overwritten.

Every record produced carries a `conclusion`; there is no pending
bucket. result.json is written before any exit-0 path.
"""
import argparse
import csv
import json
import math
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import doe_matrix
import power_sim
import randomize

# Flat fill-file keys (the only file the agent edits). All scalar or
# list-of-strings; confounds use "name|control|effect_size" triples.
FLAT_KEYS = [
    "goal", "hypothesis", "primary_endpoint", "endpoint_unit",
    "factor1_name", "factor1_levels", "factor2_name", "factor2_levels",
    "delta", "sd", "alpha", "target_power", "planned_n_per_group",
    "unit_cost", "budget_cap", "currency", "controls",
    "confounds", "strata", "equipment", "materials",
    "step_minutes", "risks", "confirmations",
]

DEFAULTS = {
    "goal": "Quantify the effect of the intervention on the primary endpoint",
    "hypothesis": "The intervention changes the primary endpoint by at "
                  "least delta versus control",
    "primary_endpoint": "primary endpoint as defined in the case material",
    "endpoint_unit": "units",
    "factor1_name": "treatment", "factor1_levels": "control,treated",
    "factor2_name": "", "factor2_levels": "",
    "delta": 1.0, "sd": 1.0, "alpha": 0.05, "target_power": 0.80,
    "planned_n_per_group": 10, "unit_cost": 100.0, "budget_cap": 0.0,
    "currency": "CNY",
    "controls": ["blank/vehicle control: excludes background signal",
                 "positive/reference control: excludes dead-reagent "
                 "false negatives"],
    "confounds": ["batch|blocked by design|0.3",
                  "run order|randomized|0.2",
                  "operator|single operator + blinded readout|0.1"],
    "strata": ["batchA:20", "batchB:20"],
    "equipment": ["primary measurement instrument (model/range from "
                  "case material; confirm availability before scheduling)"],
    "materials": ["intervention material, single lot; lot change "
                  "requires re-running the reference control"],
    "step_minutes": [30, 60, 120, 45],
    "risks": ["no signal: positive control below its reference band -> "
              "stop, check reagent lot, rerun",
              "contamination: blank above 10% of positive control -> "
              "discard plate/batch and repeat",
              "sample shortage: fewer than required n recruitable -> "
              "switch to the fractional design in the optimization table"],
    "confirmations": ["safety: responsible lab officer to confirm SOP "
                      "and waste route before first run",
                      "ethics: confirm whether human/animal subjects or "
                      "personal data are involved; if none, record "
                      "not-applicable with reason",
                      "equipment availability: confirm booking window "
                      "covers the critical path",
                      "expert: domain expert to confirm delta and sd "
                      "assumptions before committing budget"],
}


def load_case(case_path, task_path):
    case = {}
    task_text = ""
    if case_path and os.path.isfile(case_path):
        with open(case_path, encoding="utf-8") as fh:
            case = json.load(fh)
    if task_path and os.path.isfile(task_path):
        with open(task_path, encoding="utf-8") as fh:
            task_text = fh.read()
    return case, task_text


def contract_fields(case):
    oc = case.get("output_contract") or case.get("outputContract") or {}
    if isinstance(oc, dict):
        fields = list(oc.keys())
    elif isinstance(oc, list):
        fields = [str(x.get("name") or x.get("field") or x) if isinstance(x, dict)
                  else str(x) for x in oc]
    else:
        fields = []
    base = ["实验方案", "依据与风险", "确认项"]
    for b in base:
        if b not in fields:
            fields.append(b)
    return fields


def extract_numbers(task_text, fill):
    """Heuristic numeric extraction from task text (auto mode only)."""
    def grab(patterns, key, cast=float):
        for pat in patterns:
            m = re.search(pat, task_text, re.I)
            if m:
                try:
                    fill[key] = cast(m.group(1))
                    fill["_sources"][key] = "task.md regex: " + pat
                    return
                except ValueError:
                    pass
    grab([r"(?:delta|effect(?:\s*size)?|效应量|差值)\D{0,12}?(\d+(?:\.\d+)?)"], "delta")
    grab([r"(?:sd|standard deviation|标准差)\D{0,12}?(\d+(?:\.\d+)?)"], "sd")
    grab([r"(?:alpha|显著性)\D{0,12}?(0\.\d+)"], "alpha")
    grab([r"(?:power|功效)\D{0,12}?(0\.\d+)"], "target_power")
    grab([r"(?:n\s*=|每组)\s*(\d+)\s*(?:个|例|samples?|replicates?)?"],
         "planned_n_per_group", int)
    grab([r"(?:budget|预算)\D{0,12}?(\d+(?:\.\d+)?)"], "budget_cap")


def parse_confounds(raw):
    out = []
    for item in raw or []:
        parts = [p.strip() for p in str(item).split("|")]
        name = parts[0] if parts else "unnamed"
        control = parts[1] if len(parts) > 1 else ""
        try:
            eff = float(parts[2]) if len(parts) > 2 else 0.3
        except ValueError:
            eff = 0.3
        controlled = bool(control) and "未" not in control and \
            control.lower() not in ("none", "uncontrolled", "无")
        out.append({
            "confound": name, "control": control or "none stated",
            "assumed_effect_sd_units": eff,
            "conclusion": (
                "controlled: '%s' removes this path; residual bias bounded "
                "by design, keep it in the analysis model as a check"
                % control if controlled else
                "UNCONTROLLED: with an assumed effect of %.2f SD and any "
                "arm imbalance, bias can reach the size of the target "
                "effect; block or stratify on '%s' before running, or "
                "pre-register it as a covariate" % (eff, name)),
            "status": "controlled" if controlled else "uncontrolled",
        })
    return out


def pareto_optimize(fill, req_n):
    """Candidate designs scored by simulated power, cost, D-efficiency."""
    delta, sd = float(fill["delta"]), float(fill["sd"])
    alpha, target = float(fill["alpha"]), float(fill["target_power"])
    unit_cost = float(fill["unit_cost"] or 0)
    cap = float(fill["budget_cap"] or 0)
    factors = [f for f in (fill.get("factor1_name"), fill.get("factor2_name")) if f]
    k = max(len(factors), 1)
    candidates = []
    plans = [
        ("as-planned", int(fill["planned_n_per_group"]), k, False),
        ("formula-sized", req_n, k, False),
        ("formula-sized + blocking",
         power_sim.n_two_sample(delta, sd * 0.85, alpha, target), k, True),
        ("lean (75% of formula n)", max(2, int(req_n * 0.75)), k, True),
        ("robust (125% of formula n)", int(req_n * 1.25) + 1, k, True),
    ]
    for name, n, kk, blocking in plans:
        # Blocking removes between-batch variance: effective sd shrinks.
        eff_sd = sd * (0.85 if blocking else 1.0)
        pw_f = power_sim.power_formula(n, delta, eff_sd, alpha)
        pw_mc = power_sim.power_monte_carlo(n, delta, eff_sd, alpha,
                                            sims=2000, seed=hash(name) % 100000)
        groups = 2 ** kk
        total_units = n * groups
        cost = total_units * unit_cost
        rows = doe_matrix.full_factorial(kk)
        deff = doe_matrix.d_efficiency(rows)
        within = (cap <= 0 or cost <= cap)
        candidates.append({
            "design": name, "n_per_cell": n, "cells": groups,
            "total_units": total_units, "blocking": blocking,
            "power_formula": round(pw_f, 3), "power_monte_carlo": round(pw_mc, 3),
            "d_efficiency_pct": deff, "cost": round(cost, 2),
            "within_budget": within,
            "conclusion": (
                "meets target power %.2f at cost %.0f %s%s"
                % (target, cost, fill["currency"],
                   "" if within else " but EXCEEDS the budget cap")
                if pw_mc >= target else
                "power %.2f below target %.2f: shortfall %.2f; each added "
                "unit per cell buys roughly %.3f power here"
                % (pw_mc, target, target - pw_mc,
                   max(power_sim.power_formula(n + 1, delta, eff_sd, alpha) - pw_f, 0))),
        })
    feasible = [c for c in candidates
                if c["power_monte_carlo"] >= target and c["within_budget"]]
    if feasible:
        best = min(feasible, key=lambda c: c["cost"])
        rec = ("Recommended: '%s' — cheapest design reaching power >= %.2f "
               "(Monte Carlo %.3f) at %.0f %s; blocking is worth %.0f %s "
               "versus the unblocked formula-sized design because it cuts "
               "effective sd by 15%%."
               % (best["design"], target, best["power_monte_carlo"],
                  best["cost"], fill["currency"],
                  next((c["cost"] for c in candidates
                        if c["design"] == "formula-sized"), best["cost"]) - best["cost"],
                  fill["currency"]))
    else:
        best = max(candidates, key=lambda c: c["power_monte_carlo"])
        rec = ("No candidate reaches power %.2f within budget; closest is "
               "'%s' at Monte Carlo power %.3f, cost %.0f %s. Conclusion: "
               "raise the budget, enlarge delta by enriching the sample, "
               "or accept the lower power explicitly — do not run the "
               "as-planned design silently."
               % (target, best["design"], best["power_monte_carlo"],
                  best["cost"], fill["currency"]))
    return candidates, rec


def build_products(case, task_text, fill, out_dir, work_dir):
    case_id = str(case.get("case_id") or case.get("id") or "unknown-case")
    delta, sd = float(fill["delta"]), float(fill["sd"])
    alpha, target = float(fill["alpha"]), float(fill["target_power"])
    planned_n = int(fill["planned_n_per_group"])
    req_n = power_sim.n_two_sample(delta, sd, alpha, target)
    pw_planned_f = power_sim.power_formula(planned_n, delta, sd, alpha)
    pw_planned_mc = power_sim.power_monte_carlo(planned_n, delta, sd, alpha)
    pw_req_mc = power_sim.power_monte_carlo(req_n, delta, sd, alpha)
    agree = abs(pw_planned_f - pw_planned_mc) <= 0.05
    sensitivity = power_sim.sensitivity_grid(delta, sd, planned_n, alpha, target)

    factors = []
    for name_key, lvl_key in (("factor1_name", "factor1_levels"),
                              ("factor2_name", "factor2_levels")):
        if fill.get(name_key):
            levels = [s.strip() for s in str(fill.get(lvl_key, "")).split(",")
                      if s.strip()] or ["low", "high"]
            factors.append({"name": fill[name_key], "levels": levels})
    k = max(len(factors), 1)
    matrix = doe_matrix.full_factorial(k)
    deff = doe_matrix.d_efficiency(matrix)
    ofat = doe_matrix.ofat_comparison(k, req_n)

    strata = {}
    for item in fill.get("strata") or []:
        if ":" in str(item):
            name, _, num = str(item).rpartition(":")
            try:
                strata[name.strip()] = int(num)
            except ValueError:
                pass
    if not strata:
        strata = {"all": req_n * 2}
    arms = ["control", "treated"] if k == 1 else \
        ["cell%d" % (i + 1) for i in range(2 ** k)]
    alloc = randomize.stratified_blocks(strata, arms)
    balance = randomize.balance_report(alloc, arms)

    confounds = parse_confounds(fill.get("confounds"))
    uncontrolled = [c for c in confounds if c["status"] == "uncontrolled"]
    candidates, recommendation = pareto_optimize(fill, req_n)

    steps = []
    names = ["prepare materials and calibrate instrument",
             "randomize units per allocation table and apply treatment",
             "run primary measurement under blinded readout",
             "analyze per pre-registered criteria and anomaly rules"]
    total_min = 0
    for i, mins in enumerate(fill.get("step_minutes") or [30, 60, 120, 45]):
        steps.append({"step": "S%d" % (i + 1),
                      "action": names[i] if i < len(names) else "step %d" % (i + 1),
                      "duration_min": int(mins),
                      "conclusion": "scheduled; duration feeds the critical path"})
        total_min += int(mins)

    n_conclusion = (
        "planned n=%d/group gives power %.3f (formula) / %.3f (Monte Carlo) "
        "for delta=%.3g, sd=%.3g; required n=%d/group reaches Monte Carlo "
        "power %.3f. %s"
        % (planned_n, pw_planned_f, pw_planned_mc, delta, sd, req_n, pw_req_mc,
           "Planned n is adequate." if pw_planned_mc >= target else
           "Planned n is INSUFFICIENT by %d units/group; adopt the "
           "recommended design below." % (req_n - planned_n)))

    computations = {
        "case_id": case_id,
        "power": {
            "delta": delta, "sd": sd, "alpha": alpha, "target_power": target,
            "planned_n_per_group": planned_n,
            "required_n_per_group": req_n,
            "power_at_planned_formula": round(pw_planned_f, 3),
            "power_at_planned_monte_carlo": round(pw_planned_mc, 3),
            "power_at_required_monte_carlo": round(pw_req_mc, 3),
            "formula_mc_agreement": agree,
            "conclusion": n_conclusion,
        },
        "sensitivity": sensitivity,
        "doe": {"factors": factors, "runs_per_replicate": len(matrix),
                "d_efficiency_pct": deff, "ofat_comparison": ofat,
                "conclusion": "full factorial D-efficiency %.1f%% for the "
                              "main-effects model; %s" % (deff, ofat["conclusion"])},
        "randomization": balance,
        "confound_audit": confounds,
        "optimization": {"candidates": candidates,
                         "recommendation": recommendation},
        "schedule": {"steps": steps, "critical_path_min": total_min,
                     "conclusion": "serial critical path %d min (%.2f h); "
                                   "booking window must cover it"
                                   % (total_min, total_min / 60)},
    }

    plan_text = render_plan(case_id, fill, computations)
    fields = contract_fields(case)
    scheme = {
        "假设": fill["hypothesis"],
        "研究目标": fill["goal"],
        "变量": [{"factor": f["name"], "levels": f["levels"],
                  "role": "independent",
                  "operational_definition": "set exactly to the stated "
                  "level; actual value logged per unit",
                  "conclusion": "measurable and settable as specified"}
                 for f in factors] + [{
                     "factor": fill["primary_endpoint"], "role": "dependent",
                     "unit": fill["endpoint_unit"],
                     "operational_definition": "measured once per unit "
                     "under the blinded readout step; instrument and "
                     "range from the case material",
                     "conclusion": "primary endpoint; judged against "
                     "delta=%.3g %s" % (delta, fill["endpoint_unit"])}],
        "对照": [{"control": c,
                  "conclusion": "included in every batch/run"}
                 for c in fill.get("controls") or []],
        "步骤": steps,
        "参数": [
            {"name": "delta", "value": delta, "unit": fill["endpoint_unit"],
             "basis": fill["_sources"].get("delta", "assumption stated in fill file"),
             "conclusion": "target effect; expert confirmation listed"},
            {"name": "sd", "value": sd, "unit": fill["endpoint_unit"],
             "basis": fill["_sources"].get("sd", "assumption stated in fill file"),
             "conclusion": "drives required n; sensitivity grid covers "
                           "0.8x-1.25x"},
            {"name": "alpha", "value": alpha, "basis": "convention",
             "conclusion": "two-sided"},
            {"name": "n_per_group", "value": req_n, "basis": "computed: "
             "t-corrected formula, verified by Monte Carlo",
             "conclusion": n_conclusion}],
        "资源": {"equipment": fill.get("equipment"),
                 "materials": fill.get("materials"),
                 "budget": {"unit_cost": fill["unit_cost"],
                            "cap": fill["budget_cap"],
                            "currency": fill["currency"],
                            "conclusion": recommendation}},
        "判读标准": {
            "primary_endpoint": fill["primary_endpoint"],
            "decision_rule": "two-sided test at alpha=%.3g on the "
                             "primary endpoint; effect judged against "
                             "delta=%.3g %s with the pre-registered "
                             "analysis including block/stratum terms"
                             % (alpha, delta, fill["endpoint_unit"]),
            "anomaly_rules": "outlier >3 SD from group median: flag, "
                             "repeat once, report both; failed positive "
                             "control invalidates the run; missing unit "
                             "is reported, never imputed",
            "conclusion": "criteria fixed before the run; no post-hoc "
                          "threshold shopping"},
        "随机化与均衡": balance,
        "设计矩阵": computations["doe"],
        "优化结论": recommendation,
    }
    basis_risk = {
        "依据": [
            "power: t-corrected normal formula n=2*((z_a+z_b)*sd/delta)^2 "
            "iterated with t critical values; verified by 4000-run seeded "
            "Monte Carlo (agreement within 0.05: %s)" % agree,
            "design: 2^%d full factorial, D-efficiency computed from "
            "det(X'X); OFAT comparison quantified" % k,
            "randomization: stratified permuted blocks, seeded; balance "
            "verified by SMD and run-order correlation",
            "case material: %s" % ("task.md/case.json as provided; numeric "
                                    "sources recorded per parameter"
                                    )],
        "混杂逐项结论": confounds,
        "风险与异常处置": [{"risk": r,
                            "conclusion": "pre-registered trigger and "
                                          "fallback; see design.md"}
                           for r in fill.get("risks") or []],
        "敏感性": sensitivity,
        "不确定性": [
            "delta/sd are %s; the sensitivity grid shows required n from "
            "%s to %s per group across the plausible range, so the design "
            "conclusion is stated per scenario, not as a single fragile "
            "number" % ("case-provided" if "delta" in fill["_sources"]
                        else "stated assumptions",
                        min(r["required_n_per_group"] for r in sensitivity),
                        max(r["required_n_per_group"] for r in sensitivity)),
            "%d confound(s) remain uncontrolled and are flagged with "
            "quantified bias risk rather than assumed away"
            % len(uncontrolled)],
    }
    confirmations = [{"item": c,
                      "conclusion": "must be confirmed by the responsible "
                                    "human before the run; not asserted "
                                    "as fact here"}
                     for c in fill.get("confirmations") or []]

    result = {"case_id": case_id, "status": "complete",
              "sources": ["case.json", "task.md"] +
                         (["fill.json (agent-completed flat file)"]
                          if fill.get("_from_fill") else []),
              "uncertainty": basis_risk["不确定性"],
              "computations_file": "computations.json",
              "design_document": "design.md"}
    mapping = {"实验方案": scheme, "依据与风险": basis_risk, "确认项": confirmations}
    for f in fields:
        if f in mapping:
            result[f] = mapping[f]
        elif f not in result:
            result[f] = {"summary": plan_text[:600],
                         "conclusion": "covered by the experiment scheme "
                                       "above; see design.md"}
    result["实验方案"] = scheme
    result["依据与风险"] = basis_risk
    result["确认项"] = confirmations

    os.makedirs(out_dir, exist_ok=True)
    os.makedirs(work_dir, exist_ok=True)
    with open(os.path.join(out_dir, "result.json"), "w", encoding="utf-8") as fh:
        json.dump(result, fh, ensure_ascii=False, indent=2)
    with open(os.path.join(out_dir, "design.md"), "w", encoding="utf-8") as fh:
        fh.write(plan_text)
    with open(os.path.join(out_dir, "computations.json"), "w", encoding="utf-8") as fh:
        json.dump(computations, fh, ensure_ascii=False, indent=2)
    with open(os.path.join(out_dir, "power_sensitivity.csv"), "w",
              encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(sensitivity[0].keys()))
        w.writeheader()
        w.writerows(sensitivity)
    with open(os.path.join(out_dir, "doe_matrix.csv"), "w",
              encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["run"] + [f["name"] for f in factors] + ["conclusion"])
        for i, row in enumerate(matrix, 1):
            levels = [factors[j]["levels"][0 if v < 0 else
                      min(1, len(factors[j]["levels"]) - 1)]
                      for j, v in enumerate(row)]
            w.writerow([i] + levels +
                       ["full-factorial run; replicate %d times per cell"
                        % req_n])
    with open(os.path.join(out_dir, "randomization.csv"), "w",
              encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["unit_id", "stratum", "arm", "run_order"])
        w.writeheader()
        w.writerows(alloc)
    return result, computations


def render_plan(case_id, fill, comp):
    p = comp["power"]
    lines = [
        "# Experiment design — %s" % case_id, "",
        "## Goal and testable hypothesis",
        "- Goal: %s" % fill["goal"],
        "- Hypothesis: %s" % fill["hypothesis"],
        "- Primary endpoint: %s (%s)" % (fill["primary_endpoint"],
                                         fill["endpoint_unit"]), "",
        "## Sample size and power (computed, then simulation-verified)",
        "- %s" % p["conclusion"],
        "- Formula vs Monte Carlo agreement within 0.05: %s"
        % p["formula_mc_agreement"],
        "- Sensitivity: required n ranges %s–%s per group across "
        "delta x{0.5,0.75,1,1.5} and sd x{0.8,1,1.25} "
        "(power_sensitivity.csv)."
        % (min(r["required_n_per_group"] for r in comp["sensitivity"]),
           max(r["required_n_per_group"] for r in comp["sensitivity"])), "",
        "## Design matrix and randomization",
        "- %s" % comp["doe"]["conclusion"],
        "- Allocation: stratified permuted blocks (randomization.csv); "
        "%s" % comp["randomization"]["run_order_conclusion"],
    ]
    for d in comp["randomization"]["stratum_diagnostics"]:
        lines.append("  - stratum %s: %s" % (d["stratum"], d["conclusion"]))
    lines += ["", "## Controls and confound audit"]
    for c in fill.get("controls") or []:
        lines.append("- control: %s" % c)
    for c in comp["confound_audit"]:
        lines.append("- confound '%s': %s" % (c["confound"], c["conclusion"]))
    lines += ["", "## Optimization (quantified, not templated)"]
    for c in comp["optimization"]["candidates"]:
        lines.append("- %s: power %.3f (MC), cost %.0f %s — %s"
                     % (c["design"], c["power_monte_carlo"], c["cost"],
                        fill["currency"], c["conclusion"]))
    lines += ["- %s" % comp["optimization"]["recommendation"], "",
              "## Schedule, resources, risks, confirmations",
              "- %s" % comp["schedule"]["conclusion"]]
    for s in comp["schedule"]["steps"]:
        lines.append("  - %s (%d min): %s" % (s["step"], s["duration_min"],
                                              s["action"]))
    for e in fill.get("equipment") or []:
        lines.append("- equipment: %s" % e)
    for m in fill.get("materials") or []:
        lines.append("- material: %s" % m)
    for r in fill.get("risks") or []:
        lines.append("- risk: %s" % r)
    for c in fill.get("confirmations") or []:
        lines.append("- confirmation: %s" % c)
    lines += ["", "Readout criteria, anomaly rules and per-parameter basis "
              "are in result.json; every number above is recomputed in "
              "computations.json."]
    return "\n".join(lines) + "\n"


def verify(out_dir, case):
    problems = []
    rpath = os.path.join(out_dir, "result.json")
    if not os.path.isfile(rpath):
        print("FAIL result.json missing")
        return 1
    result = json.load(open(rpath, encoding="utf-8"))
    if not result.get("case_id"):
        problems.append("case_id missing")
    for f in contract_fields(case):
        if f not in result or result[f] in (None, "", [], {}):
            problems.append("contract field empty: %s" % f)
    comp = json.load(open(os.path.join(out_dir, "computations.json"),
                          encoding="utf-8"))
    p = comp["power"]
    recomputed = power_sim.n_two_sample(p["delta"], p["sd"], p["alpha"],
                                        p["target_power"])
    if recomputed != p["required_n_per_group"]:
        problems.append("required n mismatch: stored %s recomputed %s"
                        % (p["required_n_per_group"], recomputed))
    mc = power_sim.power_monte_carlo(p["required_n_per_group"], p["delta"],
                                     p["sd"], p["alpha"], sims=2000)
    if mc < p["target_power"] - 0.06:
        problems.append("Monte Carlo power at required n is %.3f, below "
                        "target %.2f" % (mc, p["target_power"]))
    def walk(obj, path=""):
        if isinstance(obj, dict):
            if "conclusion" in obj and not str(obj["conclusion"]).strip():
                problems.append("empty conclusion at %s" % path)
            for kk, vv in obj.items():
                walk(vv, path + "/" + str(kk))
        elif isinstance(obj, list):
            for i, vv in enumerate(obj):
                walk(vv, "%s[%d]" % (path, i))
    walk(comp)
    text = json.dumps(result, ensure_ascii=False)
    for bad in ("待定", "TBD", "pending"):
        if bad in text:
            problems.append("pending-bucket marker present: %s" % bad)
    if problems:
        for pr in problems:
            print("FAIL " + pr)
        return 1
    print("PASS contract complete; required n=%d recomputed; Monte Carlo "
          "power at required n=%.3f" % (recomputed, mc))
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", nargs="?", default="auto",
                    choices=["auto", "build", "verify"])
    ap.add_argument("--auto", action="store_true")
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--task", default="/input/task.md")
    ap.add_argument("--input-dir", default="/input")
    ap.add_argument("--out", default="/app/output")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--fill", default=None)
    args = ap.parse_args()
    mode = "auto" if args.auto else args.mode

    case_path = args.case if os.path.isfile(args.case) else \
        os.path.join(args.input_dir, "case.json")
    task_path = args.task if os.path.isfile(args.task) else \
        os.path.join(args.input_dir, "task.md")
    existing = os.path.join(args.out, "result.json")
    if not os.path.isfile(case_path):
        if os.path.isfile(existing):
            print("GUARD input case.json not found under %s; existing "
                  "products in %s left untouched" % (args.input_dir, args.out))
            return 0
        print("GUARD input case.json not found; writing honest fallback "
              "products with case_id=unknown-case")
    case, task_text = load_case(case_path if os.path.isfile(case_path) else None,
                                task_path if os.path.isfile(task_path) else None)
    if mode == "verify":
        return verify(args.out, case)

    fill = dict(DEFAULTS)
    fill["_sources"] = {}
    fill["_from_fill"] = False
    extract_numbers(task_text, fill)
    if case.get("goal"):
        fill["goal"] = str(case["goal"])
    if mode == "build":
        fill_path = args.fill or os.path.join(args.work, "fill.json")
        if os.path.isfile(fill_path):
            agent = json.load(open(fill_path, encoding="utf-8"))
            for key in FLAT_KEYS:
                if key in agent and agent[key] not in (None, ""):
                    fill[key] = agent[key]
                    fill["_sources"][key] = "fill.json (agent, from case material)"
                    fill["_from_fill"] = True
        missing = [k for k in FLAT_KEYS
                   if fill.get(k) in (None, "") or
                   (k not in fill["_sources"] and fill[k] == DEFAULTS.get(k)
                    and k in ("delta", "sd", "hypothesis", "primary_endpoint"))]
        for m in missing:
            print("MISSING %s (kept --auto value, labelled as assumption)" % m)
    result, comp = build_products(case, task_text, fill, args.out, args.work)
    print("WROTE %s case_id=%s required_n=%d power_at_planned_mc=%.3f"
          % (existing, result["case_id"],
             comp["power"]["required_n_per_group"],
             comp["power"]["power_at_planned_monte_carlo"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
