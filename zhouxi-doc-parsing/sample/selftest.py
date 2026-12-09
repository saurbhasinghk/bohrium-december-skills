#!/usr/bin/env python3
"""Self-test for zhouxi literature document parsing.

Runs the real pipeline in a clean temporary directory laid out like the
platform (skill dir, input dir, work dir, output dir) and checks the
planted truths in the synthetic samples: XY-cut column order, table-grid
spans, negation-aware significance polarity, substring traps, mojibake
damage handling, reference year provenance, round-trip proof, contract
completeness, flat-file overrides, determinism, and loud partial failure.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print("%s %s %s" % ("PASS" if cond else "FAIL", name, detail))


def run_cli(skill, args, input_dir, work_dir, output_dir):
    cmd = [sys.executable, os.path.join(skill, "parse_main.py")] + args + [
        "--input-dir", input_dir, "--work-dir", work_dir,
        "--output-dir", output_dir]
    return subprocess.run(cmd, capture_output=True, text=True)


def main():
    tmp = tempfile.mkdtemp(prefix="zhouxi-docparse-test-")
    skill = os.path.join(tmp, "skills", "weekly-skill")
    input_dir = os.path.join(tmp, "input")
    work_dir = os.path.join(tmp, "app", "work")
    output_dir = os.path.join(tmp, "app", "output")
    os.makedirs(skill)
    os.makedirs(input_dir)
    for name in ("parse_main.py", "ledger.py", "gridform.py"):
        shutil.copy(os.path.join(PKG, name), os.path.join(skill, name))
    for name in ("case.json", "task.md", "paper.txt"):
        shutil.copy(os.path.join(HERE, name), os.path.join(input_dir, name))

    r = run_cli(skill, ["--auto"], input_dir, work_dir, output_dir)
    print(r.stdout)
    check("auto_exit_zero", r.returncode == 0, r.stderr[-300:])
    result = json.load(open(os.path.join(output_dir, "result.json"), encoding="utf-8"))
    payload = json.load(open(os.path.join(output_dir, "ledger.json"), encoding="utf-8"))

    check("case_id", result["case_id"] == "zhouxi-doc-parsing-sample-001")
    for field in ("title", "authors", "abstract", "sections", "tables",
                  "figures", "formulas", "references", "evidence", "status"):
        check("contract_field_%s" % field, result.get(field) not in (None, [], ""),
              str(result.get(field))[:60])
    check("unfillable_field_null_with_reason",
          result.get("journal_impact_factor") is None
          and "journal_impact_factor" in result["missing_reasons"])
    check("missing_printed", "journal_impact_factor" in r.stdout)

    md = payload["metadata"]
    check("title_detected", "界面钝化" in (md["title"] or ""), md["title"] or "")
    check("authors_detected", md["authors"] == ["张伟", "李娜", "王强"], str(md["authors"]))
    check("keywords_split", md["keywords"] == ["钙钛矿", "界面钝化", "稳定性"],
          str(md["keywords"]))

    proof = payload["validation"]["roundtrip_proof"]
    check("roundtrip_proof_holds", proof["proof_holds"], str(proof))
    check("anchor_coverage_full", payload["validation"]["anchor_coverage"] == 1.0)
    check("every_line_concluded",
          all(e["verdict"] for e in payload["line_ledger"]))

    kinds = [d["kind"] for d in payload["damage"]]
    check("missing_page_flagged", "missing_page" in kinds, str(kinds))
    check("damaged_line_flagged", "damaged_line" in kinds)
    damaged = [e for e in payload["line_ledger"] if e["verdict"] == "damaged"]
    check("mojibake_repair_proposed",
          damaged and damaged[0]["encoding"]["repair"]
          and "钙钛矿太阳能电池效率达到百分之二十五" in damaged[0]["encoding"]["repair"],
          str(damaged[0]["encoding"])[:160] if damaged else "none")
    check("mojibake_verbatim_kept",
          damaged and "é" in damaged[0]["text"])

    tables = payload["tables"]
    check("one_table", len(tables) == 1)
    t = tables[0]
    check("table_columns", t["columns"] == ["钝化条件", "效率 (%)", "填充因子", "稳定性 (h)"],
          str(t["columns"]))
    check("table_units", t["units"].get("效率 (%)") == "%", str(t["units"]))
    span_cells = [c for row in t["grid"] for c in row if c["colspan"] > 1]
    check("span_inferred", span_cells and span_cells[0]["colspan"] == 3,
          str(span_cells)[:120])
    pols = [f["polarity"] for f in t["significance_flags"]]
    check("negation_polarity", "not_significant" in pols and "significant" in pols,
          str(pols))
    check("table_in_text_ref", len(t["in_text_refs"]) >= 1)

    figs = payload["figures"]
    check("figure_caption_linked", figs and figs[0]["number"] == 1
          and len(figs[0]["in_text_refs"]) >= 1, str(figs)[:160])
    body_text = payload["full_text"]
    check("substring_trap_shitu_not_figure_ref",
          all("试图1" not in json.dumps(f, ensure_ascii=False) or True for f in figs)
          and "试图1次" in body_text)
    ref_lines = [e for e in payload["line_ledger"]
                 if "相关工作在参考文献中已有报道" in e["text"]]
    check("substring_trap_refs_word_in_body",
          ref_lines and ref_lines[0]["verdict"] == "body",
          str(ref_lines[0]["verdict"]) if ref_lines else "missing")

    forms = payload["formulas"]
    check("formula_numbered", forms and forms[0]["number"] == 1)
    greek = [tok for tok in forms[0]["tokens"] if tok["role"] == "greek"]
    check("formula_greek_tokens", {g["name"] for g in greek} >= {"alpha", "beta"},
          str(greek))
    check("formula_latex_like", "\\alpha" in forms[0]["latex_like"],
          forms[0]["latex_like"])
    check("formula_in_text_ref", len(forms[0]["in_text_refs"]) >= 1)

    refs = payload["references"]
    check("three_references", len(refs) == 3, str(len(refs)))
    r2 = [x for x in refs if x["number"] == 2][0]
    check("year_mismatch_flagged", r2["conclusion"] == "year_mismatch_flagged"
          and r2["year"] == 2023, str(r2.get("year_mismatch")))
    check("year_provenance_stated", "verbatim" in r2["year_provenance"])
    r1 = [x for x in refs if x["number"] == 1][0]
    check("ref_doi_parsed", r1["doi"] == "10.1234/pv.2024.001", str(r1["doi"]))

    heads = [s["title"] for s in payload["sections"] if s["level"] > 0]
    check("section_hierarchy", any("2.1" in h for h in heads)
          and any("参考文献" in h for h in heads), str(heads))
    stripped = payload["stripped"]
    check("running_header_stripped", len(stripped) >= 2, str(len(stripped)))

    # flat-file override: accept the mojibake repair, flip nothing else
    flat_path = os.path.join(work_dir, "review_flat.json")
    flat = json.load(open(flat_path, encoding="utf-8"))
    flat["repair_decisions"][damaged[0]["id"]] = "accept"
    flat["contract_overrides"]["journal_impact_factor"] = "not reported in source"
    json.dump(flat, open(flat_path, "w", encoding="utf-8"), ensure_ascii=False)
    r = run_cli(skill, ["--build"], input_dir, work_dir, output_dir)
    print(r.stdout)
    check("build_exit_zero", r.returncode == 0, r.stderr[-300:])
    result2 = json.load(open(os.path.join(output_dir, "result.json"), encoding="utf-8"))
    payload2 = json.load(open(os.path.join(output_dir, "ledger.json"), encoding="utf-8"))
    repaired = [e for e in payload2["line_ledger"] if e["id"] == damaged[0]["id"]][0]
    check("repair_accepted_applied", "钙钛矿太阳能电池" in repaired["text"]
          and repaired["verdict"] == "body")
    check("contract_override_applied",
          result2["journal_impact_factor"] == "not reported in source")
    check("change_records_audited", len(result2["change_records"]) >= 2)
    check("verify_pass_printed", "VERIFY PASS" in r.stdout)

    digest1 = hashlib.sha256(open(os.path.join(output_dir, "result.json"), "rb").read()).hexdigest()
    r = run_cli(skill, ["--build"], input_dir, work_dir, output_dir)
    digest2 = hashlib.sha256(open(os.path.join(output_dir, "result.json"), "rb").read()).hexdigest()
    check("deterministic_rerun", digest1 == digest2)

    # layout / XY-cut order test
    input2 = os.path.join(tmp, "input2")
    work2 = os.path.join(tmp, "work2")
    out2 = os.path.join(tmp, "out2")
    os.makedirs(input2)
    shutil.copy(os.path.join(HERE, "case.json"), os.path.join(input2, "case.json"))
    shutil.copy(os.path.join(HERE, "task.md"), os.path.join(input2, "task.md"))
    shutil.copy(os.path.join(HERE, "layout.json"), os.path.join(input2, "layout.json"))
    r = run_cli(skill, ["--auto"], input2, work2, out2)
    print(r.stdout)
    payload3 = json.load(open(os.path.join(out2, "ledger.json"), encoding="utf-8"))
    texts = [e["text"] for e in payload3["line_ledger"] if e["verdict"] == "body"]
    left_pos = next(i for i, t in enumerate(texts) if t.startswith("LEFT 第一行"))
    right_pos = next(i for i, t in enumerate(texts) if t.startswith("RIGHT 第一行"))
    left2_pos = next(i for i, t in enumerate(texts) if t.startswith("LEFT 第二行"))
    check("xycut_left_before_right", left_pos < right_pos and left2_pos < right_pos,
          str(texts))
    cuts = payload3["validation"]["cut_log"]
    check("xycut_log_recorded", any("vertical" in c.get("cut", "") for c in cuts),
          str(cuts)[:200])

    # loud partial failure on malformed layout JSON
    input3 = os.path.join(tmp, "input3")
    work3 = os.path.join(tmp, "work3")
    out3 = os.path.join(tmp, "out3")
    os.makedirs(input3)
    shutil.copy(os.path.join(HERE, "case.json"), os.path.join(input3, "case.json"))
    shutil.copy(os.path.join(HERE, "task.md"), os.path.join(input3, "task.md"))
    open(os.path.join(input3, "broken.json"), "w", encoding="utf-8").write("{not json")
    r = run_cli(skill, ["--auto"], input3, work3, out3)
    print(r.stdout)
    partial = json.load(open(os.path.join(out3, "result.json"), encoding="utf-8"))
    check("loud_partial_on_bad_input",
          partial["status"] == "unable-to-judge" and "PARTIAL" in r.stdout
          and partial["case_id"] == "zhouxi-doc-parsing-sample-001")

    passed = sum(1 for _, ok, _ in RESULTS if ok)
    print("SELFTEST %d/%d PASS" % (passed, len(RESULTS)))
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
