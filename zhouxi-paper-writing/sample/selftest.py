#!/usr/bin/env python3
"""Self-test for slot-smith paper writing (zhouxi line, challenge-308a6fdc).

Planted-truth checks: every defect class the design claims to catch is
planted and must be caught; the lazy --auto path must deliver a clean,
honest partial on the sample; agent-prose defects planted through the
one flat fill file must be repaired or flagged by build. Run from the
package root:  python3 sample/selftest.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
from atoms import extract_all  # noqa: E402
from audit import audit  # noqa: E402

PASS = [0]
FAIL = [0]


def check(name, cond, detail=""):
    if cond:
        PASS[0] += 1
        print("PASS %s" % name)
    else:
        FAIL[0] += 1
        print("FAIL %s  %s" % (name, detail))


def run_driver(args, cwd=None):
    return subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "driver.py")] + args,
                          capture_output=True, text=True, cwd=cwd)


def make_case(base):
    inp = os.path.join(base, "input")
    out = os.path.join(base, "output")
    work = os.path.join(base, "work")
    os.makedirs(inp)
    os.makedirs(out)
    os.makedirs(work)
    shutil.copy(os.path.join(ROOT, "sample", "case.json"), inp)
    shutil.copy(os.path.join(ROOT, "sample", "task.md"), inp)
    for f in os.listdir(os.path.join(ROOT, "sample", "materials")):
        shutil.copy(os.path.join(ROOT, "sample", "materials", f), inp)
    return inp, out, work


def auto_args(inp, out, work):
    return ["--auto", "--case", os.path.join(inp, "case.json"),
            "--task", os.path.join(inp, "task.md"),
            "--input-dir", inp, "--out", out, "--work", work]


def make_draft_case(base, manuscript_text=None, with_materials=True):
    """The 'complete the existing draft' layout: an existing manuscript
    sits in /input beside case.json/task.md (and optionally materials)."""
    inp, out, work = make_case(base) if with_materials else (None, None, None)
    if not with_materials:
        inp = os.path.join(base, "input")
        out = os.path.join(base, "output")
        work = os.path.join(base, "work")
        for d in (inp, out, work):
            os.makedirs(d)
        shutil.copy(os.path.join(ROOT, "sample", "case.json"), inp)
        shutil.copy(os.path.join(ROOT, "sample", "task.md"), inp)
    if manuscript_text is None:
        shutil.copy(os.path.join(ROOT, "sample", "manuscript.md"), inp)
    else:
        with open(os.path.join(inp, "manuscript.md"), "w", encoding="utf-8") as f:
            f.write(manuscript_text)
    return inp, out, work


def results_section(md):
    return md.split("## 结果")[1].split("## ")[0] if "## 结果" in md else ""


def main():
    tmp = tempfile.mkdtemp(prefix="zx16-selftest-")
    inp, out, work = make_case(os.path.join(tmp, "a"))
    r = run_driver(auto_args(inp, out, work))
    check("T1 auto exit 0", r.returncode == 0, r.stderr[-500:])
    result = json.load(open(os.path.join(out, "result.json"), encoding="utf-8"))
    md = open(os.path.join(out, "manuscript.md"), encoding="utf-8").read()
    case = json.load(open(os.path.join(inp, "case.json"), encoding="utf-8"))
    check("T1 case_id", result["case_id"] == case["case_id"])
    check("T1 contract fields present", all(f in result for f in case["output_contract"]),
          str([f for f in case["output_contract"] if f not in result]))
    check("T1 unfillable honest null", result["journal_submission_id"] is None
          and any(u["field"] == "journal_submission_id" for u in result["unfilled_contract_fields"]))
    check("T1 ZH contract fields filled", "62.4" in result["目标产物"]
          and isinstance(result["事实与来源映射"], dict)
          and "MISSING" in result["待核清单"]
          and isinstance(result["版本与边界"], dict))
    check("T1 status honest partial", result["status"] == "partial")
    check("T1 audit clean", result["audit_summary"]["errors"] == 0, str(result["audit_summary"]))

    check("T2 primary numbers", all(s in md for s in ("62.4%", "48.1%", "p = 0.002")))
    recomputed = round((62.4 - 48.1) / 48.1 * 100, 2)
    check("T2 derived recomputed", ("%.2f%%" % recomputed) in md, "expected %.2f" % recomputed)
    check("T2 abstract=results numbers", md.count("62.4%") >= 3 and md.count("48.1%") >= 3)

    check("T3 null outcome retained", "住院率" in md and "未见显著差异" in md and "p = 0.42" in md)
    check("T3 no absence overclaim", "无效果" not in md and "没有影响" not in md)
    check("T3 null in abstract", "未见显著差异" in md.split("## 引言")[0])

    check("T4 conflict surfaced", "468" in md and "486" in md and "不一致" in md)
    check("T4 conflict in MISSING", any("conflict" in m["item"] for m in result["missing_items"]))

    check("T5 mojibake quarantined", "99.9" not in md and "777" not in md)
    cov = json.load(open(os.path.join(out, "coverage.json"), encoding="utf-8"))
    broken = next((m for m in cov["materials"] if m["file"] == "broken.txt"), {})
    check("T5 damaged verdict concluded", broken.get("damaged") is True and broken.get("verdict") == "excluded", str(broken))

    audit_res = json.load(open(os.path.join(out, "audit_report.json"), encoding="utf-8"))
    codes = [f["code"] for f in audit_res["findings"]]
    check("T6 year prose not a citation", "unresolved_citation" not in codes, str(codes))
    check("T6 ZH author-year resolved", "chen2021" in audit_res["cited_refs"], str(audit_res["cited_refs"]))

    check("T7 contradicted claim replaced", "显著降低了患者住院率" not in md)
    check("T7 evidence wording cited", "未见显著差异（p = 0.42）(Wang et al., 2020)" in md)
    check("T7 contradiction recorded", any(c["kind"] == "citation_contradiction_replaced"
                                           for c in result["change_records"]))

    check("T8 caption regenerated", "62.9" not in md and "表1" in md)
    check("T8 caption change recorded", any(c["kind"] == "caption_regenerated"
                                            for c in result["change_records"]))

    # ---- T9: agent prose defects through the one flat fill file
    fill = {"slot:results": "干预组血压达标率为62.9%，对照组为48.1%。随访管理导致达标率明显上升[zhao2099]。"
                            "相关研究为本研究提供了背景，2024年的数据亦可参考（李等，2019）。"
                            "干预组与对照组住院率组间未见显著差异（p = 0.42）。"}
    json.dump(fill, open(os.path.join(work, "fill.json"), "w", encoding="utf-8"), ensure_ascii=False)
    r = run_driver(["build"] + auto_args(inp, out, work)[1:])
    check("T9 build exit 0", r.returncode == 0, r.stderr[-500:])
    md2 = open(os.path.join(out, "manuscript.md"), encoding="utf-8").read()
    result2 = json.load(open(os.path.join(out, "result.json"), encoding="utf-8"))
    check("T9 wrong number substituted", "干预组血压达标率为62.4%" in md2 and "62.9" not in md2)
    check("T9 text not corrupted", "为62.4%，对照组为48.1%" in md2)
    check("T9 phantom citation removed", "zhao2099" not in md2)
    check("T9 causal softened", "导致" not in md2)
    audit2 = json.load(open(os.path.join(out, "audit_report.json"), encoding="utf-8"))
    codes2 = [f["code"] for f in audit2["findings"]]
    check("T9 decorative citation flagged despite stray number",
          "decorative_citation" in codes2 or "citation_support_weak" in codes2, str(codes2))
    check("T9 fixes recorded", any(c["kind"] == "numeric_substitution" for c in result2["change_records"])
          and any(c["kind"] == "phantom_citation_removed" for c in result2["change_records"]))

    # ---- T10: adjudication resolves the conflict
    fill = {"adjudicate:Q1": 486}
    json.dump(fill, open(os.path.join(work, "fill.json"), "w", encoding="utf-8"), ensure_ascii=False)
    r = run_driver(["build"] + auto_args(inp, out, work)[1:])
    md3 = open(os.path.join(out, "manuscript.md"), encoding="utf-8").read()
    result3 = json.load(open(os.path.join(out, "result.json"), encoding="utf-8"))
    check("T10 adjudicated value used", "共纳入486例" in md3)
    check("T10 conflict MISSING cleared", not any("conflict" in m["item"] for m in result3["missing_items"]))
    check("T10 audit still clean", result3["audit_summary"]["errors"] == 0, str(result3["audit_summary"]))

    # ---- T11: audit unit checks on planted variants
    os.remove(os.path.join(work, "fill.json"))
    run_driver(auto_args(inp, out, work))
    base_md = open(os.path.join(out, "manuscript.md"), encoding="utf-8").read()
    task_text = open(os.path.join(inp, "task.md"), encoding="utf-8").read()
    bundle = extract_all(inp, task_text, case)

    def codes_of(variant):
        return [f["code"] for f in audit(variant, bundle)["findings"]]

    v = base_md.replace("## 讨论", "## 附录")
    check("T11 missing section caught", "missing_section" in codes_of(v))
    v = base_md.replace("干预组与对照组住院率组间未见显著差异（p = 0.42）。", "")
    check("T11 dropped null outcome caught", "outcome_not_reported" in codes_of(v))
    parts = base_md.split("## 结果")
    v = parts[0] + "## 结论\n\n结论先行。\n\n## 结果" + parts[1]
    check("T11 section order caught", "section_out_of_order" in codes_of(v))
    v = base_md.replace("未见显著差异（p = 0.42）", "显著降低（p = 0.42）", 1)
    check("T11 significance misreport caught", "significance_misreported" in codes_of(v)
          or "citation_support_contradicted" in codes_of(v))
    v = base_md.replace("未见显著差异（p = 0.42）(Wang et al., 2020)",
                        "显著降低了住院率（p = 0.42）(Wang et al., 2020)")
    check("T11 citation contradiction caught", "citation_support_contradicted" in codes_of(v))
    v = base_md.replace("62.4%", "62.9%", 1)
    check("T11 numeric mismatch caught", "numeric_mismatch" in codes_of(v)
          or "untraceable_number" in codes_of(v))
    v = base_md.replace("## 结论", "该方案具有优异的长期运行稳定性，适合大规模工业应用。\n\n## 结论")
    check("T11 sourceless assertion inventoried", "unanchored_assertion" in codes_of(v))

    # ---- T12: determinism
    inp2, out2, work2 = make_case(os.path.join(tmp, "b"))
    run_driver(auto_args(inp2, out2, work2))
    r1 = open(os.path.join(out, "result.json"), "rb").read()
    r2 = open(os.path.join(out2, "result.json"), "rb").read()
    m1 = open(os.path.join(out, "manuscript.md"), "rb").read()
    m2 = open(os.path.join(out2, "manuscript.md"), "rb").read()
    check("T12 deterministic", r1 == r2 and m1 == m2)

    # ---- T13: platform layout, fresh shell, foreign cwd
    plat = os.path.join(tmp, "plat")
    skill_dir = os.path.join(plat, "skills", "weekly-skill")
    os.makedirs(os.path.join(skill_dir, "scripts"))
    for f in os.listdir(os.path.join(ROOT, "scripts")):
        if f.endswith(".py"):
            shutil.copy(os.path.join(ROOT, "scripts", f), os.path.join(skill_dir, "scripts"))
    pin, pout, pwork = make_case(plat)
    cmd = ("python3 %s --auto --case %s --task %s --input-dir %s --out %s --work %s"
           % (os.path.join(skill_dir, "scripts", "driver.py"),
              os.path.join(pin, "case.json"), os.path.join(pin, "task.md"), pin, pout, pwork))
    r = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True, cwd="/")
    check("T13 platform auto", r.returncode == 0 and os.path.exists(os.path.join(pout, "result.json")), r.stderr[-300:])
    cmd = ("python3 %s verify --case %s --task %s --input-dir %s --out %s --work %s"
           % (os.path.join(skill_dir, "scripts", "driver.py"),
              os.path.join(pin, "case.json"), os.path.join(pin, "task.md"), pin, pout, pwork))
    r = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True, cwd="/")
    check("T13 platform verify PASS", "verify: PASS" in r.stdout, r.stdout[-300:])

    # ---- T14: tamper detection
    with open(os.path.join(pout, "manuscript.md"), "a", encoding="utf-8") as f:
        f.write("\n篡改一行。\n")
    r = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True, cwd="/")
    check("T14 tamper caught", r.returncode == 1 and "FAIL" in r.stdout, r.stdout[-300:])

    # ---- T15: partial fallback with no materials
    ein = os.path.join(tmp, "empty", "input")
    eout = os.path.join(tmp, "empty", "output")
    ework = os.path.join(tmp, "empty", "work")
    for d in (ein, eout, ework):
        os.makedirs(d)
    shutil.copy(os.path.join(ROOT, "sample", "case.json"), ein)
    shutil.copy(os.path.join(ROOT, "sample", "task.md"), ein)
    r = run_driver(auto_args(ein, eout, ework))
    eres = json.load(open(os.path.join(eout, "result.json"), encoding="utf-8"))
    check("T15 partial fallback", r.returncode == 0 and eres["status"] == "partial"
          and all(f in eres for f in case["output_contract"]) and eres["missing_items"])

    # ---- T16: English RCT case can earn complete
    cin = os.path.join(tmp, "en", "input")
    cout = os.path.join(tmp, "en", "output")
    cwork = os.path.join(tmp, "en", "work")
    for d in (cin, cout, cwork):
        os.makedirs(d)
    json.dump({"case_id": "sample-en-001",
               "output_contract": ["manuscript", "fact_source_mapping", "status"]},
              open(os.path.join(cin, "case.json"), "w", encoding="utf-8"))
    open(os.path.join(cin, "task.md"), "w", encoding="utf-8").write(
        "Write a manuscript draft from the materials.\nSections: abstract, introduction, methods, results, discussion, conclusion, references, data availability, funding, ethics, conflicts\nCitation style: author-year.\n")
    open(os.path.join(cin, "protocol.md"), "w", encoding="utf-8").write(
        "# Trial protocol\n\nResearch question: does the intervention improve recovery rate?\n\n"
        "Study design: randomized controlled trial. A total of 240 participants were enrolled. "
        "Participants were randomly assigned to intervention or control. Recovery was measured at 4 weeks.\n\n"
        "Prior work found higher recovery with structured follow-up (Chen et al., 2021).\n\n"
        "The trial was approved by the ethics committee (approval No. 2024-011). "
        "This work was funded by grant No. 8841. The authors declare no conflicts of interest. "
        "Data are available on request from the corresponding author.\n")
    open(os.path.join(cin, "results.csv"), "w", encoding="utf-8").write(
        "group,recovery rate\ntreatment,71.5%\ncontrol,55.0%\ncomparison p = 0.004\n")
    open(os.path.join(cin, "refs.bib"), "w", encoding="utf-8").write(
        "@article{chen2021,\n  author = {Chen Wei},\n  year = {2021},\n"
        "  title = {Structured follow-up and recovery},\n  journal = {Trial Journal},\n"
        "  doi = {10.1000/trial.2021.001}\n}\n")
    r = run_driver(auto_args(cin, cout, cwork))
    cres = json.load(open(os.path.join(cout, "result.json"), encoding="utf-8"))
    check("T16 EN RCT runs", r.returncode == 0, r.stderr[-300:])
    check("T16 EN audit errors 0", cres["audit_summary"]["errors"] == 0, str(cres["audit_summary"]))
    check("T16 complete earned or honestly partial with named gaps",
          cres["status"] == "complete" or (cres["status"] == "partial" and cres["missing_items"]))
    cmd = open(os.path.join(cout, "manuscript.md"), encoding="utf-8").read()
    check("T16 EN numbers present", "71.5%" in cmd and "55%" in cmd and "p = 0.004" in cmd)

    # ---- T17: existing manuscript in /input (complete-the-draft layout).
    # Regression lock: draft outcome sentences (干预组住院率为8.2%。/
    # 对照组住院率为9%。) once ended the lazy path with outcome_not_reported
    # ERRORs; every outcome atom must now conclude — registry-supported as
    # a finding, conflicted dual-reported, draft-only as an unverified
    # draft claim — with audit errors=0.
    din, dout, dwork = make_draft_case(os.path.join(tmp, "draft"))
    r = run_driver(auto_args(din, dout, dwork))
    check("T17 draft-layout exit 0", r.returncode == 0, r.stderr[-500:])
    dres = json.load(open(os.path.join(dout, "result.json"), encoding="utf-8"))
    dmd = open(os.path.join(dout, "manuscript.md"), encoding="utf-8").read()
    check("T17 draft-layout audit errors 0", dres["audit_summary"]["errors"] == 0,
          str(dres["audit_summary"]))
    daudit = json.load(open(os.path.join(dout, "audit_report.json"), encoding="utf-8"))
    check("T17 no outcome_not_reported", "outcome_not_reported" not in
          [f["code"] for f in daudit["findings"]])
    dsec = results_section(dmd)
    check("T17 hospitalization outcomes reported",
          "干预组住院率为8.2%" in dsec and "对照组住院率为9%" in dsec)
    check("T17 combined-sentence groups not conflicted",
          "另有48.1" not in dmd and "为为" not in dmd and "干预组预组" not in dmd)
    check("T17 single table caption, trap number gone",
          dmd.count("表1 两组血压达标率比较") == 1 and "62.9" not in dmd)
    check("T17 derived claim supported by recomputation",
          "29.73%" in dmd and not any("derived claim" in m["item"] for m in dres["missing_items"]))

    # draft only: no materials, so every outcome is a draft claim
    cin2, cout2, cwork2 = make_draft_case(os.path.join(tmp, "draftonly"), with_materials=False)
    r = run_driver(auto_args(cin2, cout2, cwork2))
    cres2 = json.load(open(os.path.join(cout2, "result.json"), encoding="utf-8"))
    cmd2 = open(os.path.join(cout2, "manuscript.md"), encoding="utf-8").read()
    check("T17 draft-only audit errors 0", r.returncode == 0
          and cres2["audit_summary"]["errors"] == 0, str(cres2["audit_summary"]))
    check("T17 draft-only claims dispositioned",
          "草稿主张（无来源，待核实）" in results_section(cmd2)
          and any("draft claim" in m["item"] for m in cres2["missing_items"]))
    check("T17 draft-only conclusion withheld",
          cres2["status"] == "partial" and "主要结局主张待核实" in cmd2)

    # conflicting draft: hospitalization value and relative change disagree
    draft_text = open(os.path.join(ROOT, "sample", "manuscript.md"), encoding="utf-8").read()
    draft_text = draft_text.replace("干预组住院率为8.2%", "干预组住院率为11.5%")
    draft_text = draft_text.replace("相对变化为29.73%", "相对变化为35.00%")
    kin, kout, kwork = make_draft_case(os.path.join(tmp, "draftconflict"),
                                       manuscript_text=draft_text)
    r = run_driver(auto_args(kin, kout, kwork))
    kres = json.load(open(os.path.join(kout, "result.json"), encoding="utf-8"))
    kmd = open(os.path.join(kout, "manuscript.md"), encoding="utf-8").read()
    check("T17 conflict draft audit errors 0", r.returncode == 0
          and kres["audit_summary"]["errors"] == 0, str(kres["audit_summary"]))
    check("T17 conflict dual-reported",
          "11.5" in kmd and "8.2" in kmd and "不一致" in kmd)
    check("T17 derived conflict dual-reported", "与所报35%不一致" in kmd)
    qid = next((m["item"].split()[-1] for m in kres["missing_items"]
                if m["item"].startswith("quantity conflict") and "住院率" in m["conclusion"]), None)
    json.dump({"adjudicate:%s" % qid: 8.2},
              open(os.path.join(kwork, "fill.json"), "w", encoding="utf-8"))
    r = run_driver(["build"] + auto_args(kin, kout, kwork)[1:])
    kres2 = json.load(open(os.path.join(kout, "result.json"), encoding="utf-8"))
    kmd2 = open(os.path.join(kout, "manuscript.md"), encoding="utf-8").read()
    check("T17 adjudicated outcome covered",
          kres2["audit_summary"]["errors"] == 0 and "干预组住院率为8.2%" in kmd2,
          str(kres2["audit_summary"]))

    # audit strength locks: the fix must not weaken the gate
    dbundle = extract_all(din, task_text, case)
    v = dmd.replace("干预组住院率为8.2%。", "", 1)
    check("T17 dropped draft outcome still caught",
          "outcome_not_reported" in [f["code"] for f in audit(v, dbundle)["findings"]])
    cbundle = extract_all(cin2, task_text, case)
    v = cmd2.replace("草稿主张（无来源，待核实）：", "")
    v = v.replace("该主张仅见于已有稿件（manuscript.md），未见于材料注册表，结论判定为无来源待核实；作者须补充材料来源，或删除该主张。", "")
    v = v.replace("该数值仅见于已有稿件，未见于材料注册表，待作者补充材料来源或删除该主张。", "")
    check("T17 unmarked draft claim caught",
          "draft_claim_unmarked" in [f["code"] for f in audit(v, cbundle)["findings"]])

    print("\n%d passed, %d failed" % (PASS[0], FAIL[0]))
    return 1 if FAIL[0] else 0


if __name__ == "__main__":
    sys.exit(main())
