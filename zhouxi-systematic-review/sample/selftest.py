#!/usr/bin/env python3
"""selftest.py — ground-truth assertions for zhouxi-systematic-review.

Runs the real pipeline on the constructed urban-heat sample in
sample/input and asserts the planted truth: dedup traps, substring
traps, polarity traps, dual-screener disagreement + kappa, PRISMA
conservation, not-retrieved conclusion, pass-2 outcome-measured
gate, SWiM conflict matrix, seed-recall audit, contract filling
(Chinese field names), flat-file adjudication + protocol override,
tamper detection, determinism, partial fallback, empty input.
Exits non-zero on the first failed batch (all failures listed).
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)
PIPE = os.path.join(SKILL, "reviewpipe.py")
INPUT = os.path.join(HERE, "input")

FAILURES = []
CHECKS = [0]


def check(cond, label):
    CHECKS[0] += 1
    if not cond:
        FAILURES.append(label)
        print(f"FAIL: {label}")
    else:
        print(f"ok: {label}")


def run_pipe(work, out, command=None, input_dir=INPUT, case=None, task=None):
    cmd = [sys.executable, PIPE]
    if command:
        cmd.append(command)
    else:
        cmd.append("--auto")
    cmd += ["--case", case or os.path.join(input_dir, "case.json"),
            "--task", task or os.path.join(input_dir, "task.md"),
            "--input-dir", input_dir,
            "--work-dir", work, "--out-dir", out]
    p = subprocess.run(cmd, capture_output=True, text=True)
    return p


def load(out, name):
    with open(os.path.join(out, name), encoding="utf-8") as fh:
        return json.load(fh)


def main():
    tmp = tempfile.mkdtemp(prefix="sr-selftest-")
    work, out = os.path.join(tmp, "work"), os.path.join(tmp, "out")
    p = run_pipe(work, out)
    print(p.stdout.strip())
    check(p.returncode == 0, f"--auto exits 0 (got {p.returncode}: {p.stderr[-300:]})")
    check("SELF_CHECK: PASS" in p.stdout, "SELF_CHECK PASS printed")
    check("MISSING:" in p.stdout and "adjudication_queue:" in p.stdout,
          "MISSING line names the adjudication queue")

    result = load(out, "result.json")
    flow = load(out, "flow.json")
    ledger = {e["record_id"]: e for e in load(out, "screening_ledger.json")}
    extractions = {r["record_id"]: r for r in load(out, "extraction_table.json")}
    appraisals = {a["record_id"]: a for a in load(out, "appraisal.json")}

    # --- contract ---
    check(result["case_id"] == "sample-sr-urban-heat-01", "case_id correct")
    for f in ["综述结论", "证据矩阵", "不确定性", "筛选记录", "流程计数",
              "检索式", "质量评价", "冲突证据", "agreement", "included_ids"]:
        check(result.get(f) not in (None, ""), f"contract field '{f}' filled")
    check(result["status"] == "completed", "status completed")
    check(result["unfilled_fields"] == [], "no unfilled contract fields")

    # --- PRISMA conservation ---
    check(flow["identified"] == 18, f"identified=18 (got {flow['identified']})")
    check(flow["duplicates_removed"] == 2, "duplicates_removed=2")
    check(flow["screened"] == 16, "screened=16")
    check(flow["pass1_excluded"] == 7, f"pass1_excluded=7 (got {flow['pass1_excluded']})")
    check(flow["sought_full_text"] == 9, "sought=9")
    check(flow["not_retrieved"] == 1, "not_retrieved=1")
    check(flow["assessed_full_text"] == 8, "assessed=8")
    check(flow["pass2_excluded"] == 1, "pass2_excluded=1")
    check(flow["included"] == 7, f"included=7 (got {flow['included']})")
    check(all(flow["equations"].values()), "all conservation equations balance")
    check(sum(flow["exclusion_reasons"].values()) == 9,
          "exclusion reasons sum to total exclusions")

    # --- dedup traps ---
    clusters = {c["representative"]: c for c in result["dedup_clusters"]}
    check("R01" in clusters and set(clusters["R01"]["members"]) == {"R01", "R02"},
          "R02 DOI-resolver variant merged into R01")
    check("R04" in clusters and set(clusters["R04"]["members"]) == {"R03", "R04"},
          "R03 preprint merged into journal R04")

    # --- screening traps ---
    check(ledger["R05"]["primary_reason"] == "E-outcome-absent",
          "R05 heather substring trap: 'heat' does not fire inside 'heather'")
    check(ledger["R05"]["facet_evidence"]["outcome"]["polarity"] == "absent",
          "R05 outcome polarity absent")
    check(ledger["R06"]["primary_reason"] == "E-outcome-absent",
          "R06 greenhouse-gas trap excluded on outcome")
    check(ledger["R07"]["primary_reason"] == "E-exposure-negated",
          "R07 'without tree canopy' polarity trap -> exposure negated")
    check(ledger["R08"]["primary_reason"] == "E-exposure-absent",
          "R08 cooling-tower trap excluded on exposure")
    check(ledger["R09"]["primary_reason"] == "E-review",
          "R09 review hard-excluded by task-stated rule")
    check(ledger["R10"]["primary_reason"] == "E-lab",
          "R10 growth-chamber lab study hard-excluded")
    check(ledger["R11"]["primary_reason"] == "E-year-min",
          "R11 2011 study excluded by 2015 bound")
    check(ledger["R12"]["final_stage"] == "not_retrieved"
          and ledger["R12"]["primary_reason"] == "NR-full-text-unavailable",
          "R12 missing abstract+full text concluded not-retrieved")
    check(ledger["R17"]["primary_reason"] == "E2-outcome-not-measured",
          "R17 pass-2 gate: outcome mentioned but not measured")
    inc = {rid for rid, e in ledger.items() if e["final_verdict"] == "include"}
    check(inc == {"R01", "R04", "R13", "R14", "R15", "R16", "R18"},
          f"included set exact (got {sorted(inc)})")
    check(all(e["final_verdict"] in ("include", "exclude") for e in ledger.values()),
          "every record concluded, no undecided bucket")

    # --- dual screening / kappa ---
    ag = result["agreement"]
    check(ag["disagree"] == 1, f"exactly one screener disagreement (got {ag['disagree']})")
    check(0 < ag["cohens_kappa"] < 1, f"kappa in (0,1) (got {ag['cohens_kappa']})")
    check(ledger["R18"]["screeners_agree"] is False
          and ledger["R18"]["status"] == "provisional_disagreement",
          "R18 NDVI/microclimate record is the disagreement, provisionally included")
    check("R18" in result["adjudication_queue"], "R18 in adjudication queue")

    # --- mojibake ---
    check(ledger["R13"]["encoding_damage"] is True, "R13 mojibake flagged")
    check(any("R13" in s for s in result["uncertainty"]["indeterminable"]),
          "R13 encoding damage named in indeterminable points")
    check(ledger["R13"]["final_verdict"] == "include",
          "R13 still screened on surviving facet evidence")

    # --- extraction / appraisal / synthesis ---
    check(extractions["R01"]["effect_direction"] == "decreases_outcome"
          and extractions["R01"]["favourable"] == "favourable",
          "R01 direction extracted as favourable decrease")
    check("1.8" in " ".join(extractions["R01"]["effect_as_reported"]),
          "R01 effect magnitude quoted as reported")
    check(extractions["R01"]["direction_anchor"] != "",
          "R01 direction carries a source anchor")
    check(extractions["R16"]["sample_size"] != "not_reported",
          "R16 Chinese sample size extracted (36个监测站)")
    check(appraisals["R01"]["tier"] == "A", f"R01 tier A (got {appraisals['R01']['tier']}, {appraisals['R01']['total']}/16)")
    check(appraisals["R04"]["tier"] == "B", "R04 tier B")
    synth = {o["outcome"]: o for o in result["outcome_syntheses"]}
    check(synth["air_temperature"]["conflict"] is True,
          "air_temperature conflict detected (R14 vs R01/R13/R16)")
    check(synth["air_temperature"]["certainty"] == "moderate",
          "conflict downgrades certainty to moderate")
    check(synth["thermal_comfort"]["n_studies"] == 1, "thermal_comfort group has R15")
    # --- v4 regression guards ---
    check(extractions["R15"]["effect_direction"] == "increases_outcome"
          and extractions["R15"]["favourable"] == "favourable",
          "R15 primary comfort outcome read as favourable increase "
          "(comfort votes +38%, not the secondary PET decrease)")
    check(extractions["R15"]["effect_estimate"]["estimate"] == 38.0,
          "R15 structured estimate comes from the comfort clause (38%)")
    check(synth["surface_temperature"]["certainty"] == "low"
          and synth["thermal_comfort"]["certainty"] == "low",
          "certainties moderate/low/low on the v2 basis "
          "(heterogeneity descriptive, no quantified downgrade)")
    check(extractions["R04"]["sample_n"] == 30,
          "R04 sample_n extracted from '30 roofs'")
    check(all(v["balanced"] and v["lhs"] == v["rhs"]
              for v in flow["conservation_recheck"].values()),
          "conservation recheck: every equation lhs == rhs numerically")
    conf = result["conflicts"]
    check(conf and "R14" in conf[0]["unfavourable_studies"],
          "conflict matrix names R14 on the unfavourable side")
    check(all(c["evidence"] for c in result["claims"]),
          "every synthesis claim carries evidence ids")

    # --- seed recall audit ---
    sa = result["uncertainty"]["seed_recall_audit"]
    seeds = {s["seed"]: s for s in sa["seeds"]}
    check(seeds["R01"]["status"] == "retrieved", "seed R01 retrieved")
    check(seeds["R11"]["status"] == "seed_lost"
          and seeds["R11"]["killed_by"] == "E-year-min",
          "seed R11 lost, audit names E-year-min as the killer")

    # --- determinism ---
    work2, out2 = os.path.join(tmp, "work2"), os.path.join(tmp, "out2")
    run_pipe(work2, out2)
    with open(os.path.join(out, "result.json"), "rb") as a, \
            open(os.path.join(out2, "result.json"), "rb") as b:
        check(a.read() == b.read(), "rerun produces byte-identical result.json")

    # --- flat-file adjudication flip ---
    flat_path = os.path.join(work, "adjudication_flat.json")
    flat = json.load(open(flat_path, encoding="utf-8"))
    flat["R11"] = "include"
    json.dump(flat, open(flat_path, "w", encoding="utf-8"), ensure_ascii=False)
    p = run_pipe(work, out, command="build")
    check(p.returncode == 0, "build after flip exits 0")
    r2 = load(out, "result.json")
    check("R11" in r2["included_ids"], "flip moves R11 into the included set")
    check(any(c.get("event") == "adjudication_flip" and c.get("record_id") == "R11"
              for c in r2["change_record"]), "flip recorded in audit trail")

    # --- protocol override via flat file ---
    flat["R11"] = "exclude"
    flat["__protocol__"] = {"year_min": 2010}
    json.dump(flat, open(flat_path, "w", encoding="utf-8"), ensure_ascii=False)
    run_pipe(work, out, command="build")
    r3 = load(out, "result.json")
    led3 = {e["record_id"]: e for e in r3["screening_ledger"]}
    check(led3["R11"]["screener_a"]["decision"] == "include",
          "__protocol__ year_min override re-screens R11 as include")

    # --- tamper detection ---
    r3["flow"]["included"] = 99
    json.dump(r3, open(os.path.join(out, "result.json"), "w", encoding="utf-8"),
              ensure_ascii=False)
    p = run_pipe(work, out, command="verify")
    check(p.returncode == 1 and "VERIFY: FAIL" in p.stdout,
          "verify catches tampered flow count")

    # --- partial fallback: unfillable contract field ---
    inp2 = os.path.join(tmp, "input2")
    shutil.copytree(INPUT, inp2)
    case = json.load(open(os.path.join(inp2, "case.json"), encoding="utf-8"))
    case["output_contract"] = case["output_contract"] + ["funding_statement"]
    json.dump(case, open(os.path.join(inp2, "case.json"), "w", encoding="utf-8"),
              ensure_ascii=False)
    w3, o3 = os.path.join(tmp, "w3"), os.path.join(tmp, "o3")
    run_pipe(w3, o3, input_dir=inp2)
    rp = load(o3, "result.json")
    check(rp["status"] == "partial" and "funding_statement" in rp["unfilled_fields"],
          "unfillable field -> honest partial, field named")

    # --- empty input does not crash ---
    inp3 = os.path.join(tmp, "input3")
    os.makedirs(inp3)
    json.dump({"case_id": "empty-1", "output_contract": ["综述结论"]},
              open(os.path.join(inp3, "case.json"), "w", encoding="utf-8"))
    open(os.path.join(inp3, "task.md"), "w", encoding="utf-8").write(
        "Does urban green infrastructure reduce air temperature?\n")
    w4, o4 = os.path.join(tmp, "w4"), os.path.join(tmp, "o4")
    p = run_pipe(w4, o4, input_dir=inp3)
    re_ = load(o4, "result.json")
    check(re_["flow"]["identified"] == 0 and re_["case_id"] == "empty-1",
          "empty corpus: contract-complete result with zero counts")
    check("empty" in re_["synthesis"].lower() or "No study" in re_["synthesis"],
          "empty included set stated honestly in synthesis")

    print(f"\n{CHECKS[0]} checks, {len(FAILURES)} failures")
    if FAILURES:
        print("FAILURES:\n- " + "\n- ".join(FAILURES))
        return 1
    print("ALL CHECKS PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
