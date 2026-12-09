#!/usr/bin/env python3
"""Self-test for zhouxi-biblio-cleaning on the planted-truth clinical sample.

Runs the real pipeline (unit algebra, fingerprint clustering, verdict
ledger) on sample/records.csv and checks concluded outcomes against the
planted truth, including conservation: input = kept + merged + quarantined.
Also exercises the flat-file override path, byte-identical reruns, and a
platform-layout run (skill copied elsewhere, invoked by absolute path
from a foreign cwd).  Exits non-zero on any failure.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
sys.path.insert(0, PKG)
import clean_ledger as CL
import unit_algebra as UA

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"{'PASS' if cond else 'FAIL'} {name} {detail}")


def main():
    # ---- unit algebra unit checks
    r = UA.convert(126, "mg/dL", substance="glucose", indicator="fasting glucose")
    check("ua.glucose_bridge", r["ok"] and abs(r["value"] - 6.993) < 0.01
          and r["unit"] == "mmol/L", str(r))
    r = UA.convert(7.2, "%", indicator="hba1c")
    check("ua.hba1c_affine", r["ok"] and abs(r["value"] - 55.19) < 0.05, str(r))
    r = UA.convert(0.12, "proportion")
    check("ua.proportion_to_pct", r["ok"] and abs(r["value"] - 12) < 1e-9, str(r))
    r = UA.convert(5, "mg·m^-2·d^-1")
    check("ua.compound_unseen", r["ok"], str(r))
    r = UA.convert(5, "clicks/day")
    check("ua.unknown_refused", not r["ok"] and r["reason"] == "unknown_unit", str(r))
    r = UA.convert(5, "mmHg", "mg/L")
    check("ua.cross_dimension_refused", not r["ok"], str(r))
    r = UA.convert(100, "mg/dL", substance="mystery-analyte")
    check("ua.bridge_missing_no_guess", r["ok"] and r["unit"] == "mg/L", str(r))

    # ---- pipeline on planted sample
    with open(os.path.join(HERE, "records.csv"), "rb") as f:
        raw = f.read()
    rows = CL._parse_table(raw, "records.csv")
    art = CL.run_pipeline(rows, {}, {})
    rec = {r["record_id"]: r for r in art["records"]}
    c = art["counts"]
    check("conservation", c["conservation_ok"] and c["input_records"] == 20
          and c["input_records"] == c["keep"] + c["keep_with_flags"]
          + c["merged"] + c["quarantine"], str(c))
    check("every_record_concluded", all(
        r["verdict"] in ("KEEP", "KEEP_WITH_FLAGS", "MERGED", "QUARANTINE")
        for r in art["records"]))
    check("merge.hba1c_cross_unit", rec["C02"]["verdict"] == "MERGED"
          and rec["C02"]["merged_into"] == "C01", rec["C02"]["verdict"])
    check("merge.glucose_mgdl_mmol", rec["C06"]["verdict"] == "MERGED"
          and rec["C06"]["merged_into"] == "C05")
    check("merge.doisless_fingerprint", rec["C17"]["verdict"] == "MERGED"
          and rec["C17"]["merged_into"] == "C05"
          and rec["C17"]["cluster_id"] == rec["C05"]["cluster_id"])
    check("merge.proportion_pct", rec["C13"]["verdict"] == "MERGED"
          and rec["C13"]["merged_into"] == "C12")
    check("merge.year_suspects_still_cluster", rec["C10"]["verdict"] == "MERGED"
          and rec["C10"]["merged_into"] == "C09")
    check("separate.dose_arm", rec["C03"]["verdict"] in ("KEEP", "KEEP_WITH_FLAGS")
          and rec["C03"]["merged_into"] is None)
    check("kept_separate_evidence", len(art["quality"]["kept_separate_condition_groups"]) >= 1,
          str(art["quality"]["kept_separate_condition_groups"]))
    check("conflict.concluded_primary", len(art["conflicts"]) == 1
          and art["conflicts"][0]["primary"] == "C01"
          and rec["C04"]["conflict_role"] == "alternate"
          and rec["C04"]["verdict"] == "KEEP_WITH_FLAGS")
    check("doi.invalid_flagged_not_invented", rec["C10"]["doi_canon"] is None
          and "invalid_doi" in rec["C10"]["flags"]
          and rec["C10"]["doi_original"] == "10.2337")
    check("doi.prefix_case_canonicalised",
          rec["C02"]["doi_canon"] == "10.2337/dc23-0001")
    check("year.five_digit_suspect", rec["C09"]["year"] is None
          and "year_suspect_digits" in rec["C09"]["flags"])
    check("year.sample_size_impersonation", rec["C10"]["year"] is None
          and "year_suspect_sample_size" in rec["C10"]["flags"])
    check("mojibake.title_repaired", "β-cell" in (rec["C09"]["title"] or ""))
    check("mojibake.author_repaired", "Garc" in (rec["C07"]["authors"] or "")
          and "Ã" not in (rec["C07"]["authors"] or ""))
    check("authors.variants_unified", rec["C01"]["authors"] == rec["C02"]["authors"],
          f"{rec['C01']['authors']} vs {rec['C02']['authors']}")
    check("interval.stays_interval", rec["C07"]["converted"]["kind"] == "interval"
          and rec["C07"]["converted"]["lo"] == 128 and rec["C07"]["converted"]["hi"] == 135)
    check("pressure.kpa_to_mmhg", abs(rec["C08"]["converted"]["value"] - 128.26) < 0.1
          and rec["C08"]["unit"] == "mmHg", str(rec["C08"]["converted"]))
    check("censored.bound_kept", rec["C14"]["converted"]["kind"] == "censored"
          and rec["C14"]["converted"]["bound"] == 0.5)
    check("uncertainty.split", rec["C15"]["converted"]["kind"] == "uncertainty"
          and rec["C15"]["unit"] == "kg/m²")
    check("unknown_unit.untouched", "unknown_unit" in rec["C11"]["flags"]
          and rec["C11"]["converted"]["value"] == 38
          and rec["C11"]["unit"] == "clicks/day")
    check("missing.never_filled", rec["C16"]["converted"] is None
          and "missing_value" in rec["C16"]["flags"])
    check("quarantine.unparseable", rec["C18"]["verdict"] == "QUARANTINE")
    check("separator_and_bridge", abs(rec["C19"]["converted"]["value"] - 6.938) < 0.01,
          str(rec["C19"]["converted"]))
    check("clean_record.keep", rec["C20"]["verdict"] == "KEEP", rec["C20"]["verdict"])
    check("lineage.covers_changes", len(art["lineage"]) >= 20
          and all("transform" in e and "source_location" in e for e in art["lineage"]),
          f"lineage={len(art['lineage'])}")
    check("journal.unified", rec["C08"]["journal"] == "Hypertension"
          and rec["C05"]["journal"] == "The Lancet Diabetes & Endocrinology")

    # ---- flat-file overrides: vocab add + verdict override + conflict primary flip
    ov = {"__vocab__": {"synonym_add": {"substance": {"atorvastatin": "atorvastatin"}},
                        "conflict_primary": {"CG1": "C04"}},
          "C18": "KEEP"}
    art2 = CL.run_pipeline(rows, {}, ov)
    rec2 = {r["record_id"]: r for r in art2["records"]}
    check("override.conflict_primary_flip", art2["conflicts"][0]["primary"] == "C04"
          and rec2["C04"]["conflict_role"] == "primary")
    check("override.verdict_applied_audited", rec2["C18"]["verdict"] != "QUARANTINE"
          and any(a["record_id"] == "C18" and a["applied"]
                  for a in art2["quality"]["override_audit"]))
    check("override.conservation_holds", art2["counts"]["conservation_ok"])

    # ---- platform-layout run: copy skill, run by absolute path from foreign cwd
    with tempfile.TemporaryDirectory() as td:
        skill = os.path.join(td, "weekly-skill")
        os.makedirs(skill)
        for fn in ("clean_ledger.py", "unit_algebra.py", "fingerprint.py"):
            shutil.copy(os.path.join(PKG, fn), skill)
        inp = os.path.join(td, "input")
        os.makedirs(inp)
        shutil.copy(os.path.join(HERE, "case.json"), inp)
        shutil.copy(os.path.join(HERE, "records.csv"), inp)
        with open(os.path.join(inp, "task.md"), "w", encoding="utf-8") as f:
            f.write("Clean the extraction records.\n")
        work, out = os.path.join(td, "work"), os.path.join(td, "output")
        cmd = [sys.executable, os.path.join(skill, "clean_ledger.py"), "--auto",
               "--input-dir", inp, "--work-dir", work, "--out-dir", out]
        r1 = subprocess.run(cmd, cwd="/", capture_output=True, text=True)
        check("platform.run_exit0", r1.returncode == 0, r1.stderr[-500:])
        check("platform.missing_line", "MISSING:" in r1.stdout
              and "SELF_CHECK: PASS" in r1.stdout, r1.stdout[-500:])
        with open(os.path.join(out, "result.json"), encoding="utf-8") as f:
            result = json.load(f)
        case = json.load(open(os.path.join(HERE, "case.json"), encoding="utf-8"))
        check("platform.case_id", result.get("case_id") == case["case_id"])
        check("platform.contract_keys_present",
              all(k in result for k in case["output_contract"]))
        check("platform.mystery_field_honest_null",
              result.get("原始实验原始数据") is None
              and "原始实验原始数据" in result["unfilled_contract_fields"])
        check("platform.conservation_in_result",
              result["counts"]["conservation_ok"]
              and result["counts"]["input_records"] == 20)
        first = open(os.path.join(out, "result.json"), "rb").read()
        r2 = subprocess.run(cmd, cwd="/", capture_output=True, text=True)
        second = open(os.path.join(out, "result.json"), "rb").read()
        check("platform.rerun_byte_identical", first == second)
        rv = subprocess.run([sys.executable, os.path.join(skill, "clean_ledger.py"),
                             "verify", os.path.join(out, "result.json")],
                            cwd="/", capture_output=True, text=True)
        check("platform.verify_pass", rv.returncode == 0 and "VERIFY: PASS" in rv.stdout,
              rv.stdout + rv.stderr[-300:])
        # tamper: break conservation -> verify must fail
        result["counts"]["input_records"] = 999
        with open(os.path.join(out, "result.json"), "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False)
        rv2 = subprocess.run([sys.executable, os.path.join(skill, "clean_ledger.py"),
                              "verify", os.path.join(out, "result.json")],
                             cwd="/", capture_output=True, text=True)
        check("platform.verify_catches_tamper", rv2.returncode != 0)

    print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
    if FAIL:
        print("FAILED:", FAIL)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
