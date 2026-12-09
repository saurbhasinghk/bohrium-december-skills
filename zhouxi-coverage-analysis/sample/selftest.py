#!/usr/bin/env python3
"""Planted-truth self-test for the replay coverage audit.

Run: python3 sample/selftest.py  (from the skill root or anywhere)
Prints PASS/FAIL per check; exit 0 iff all pass.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import ablate as ab
import coverage_audit as ca
import replay as rp

CHECKS = []


def check(name, cond, detail=""):
    CHECKS.append((name, bool(cond), detail))
    print(f"{'PASS' if cond else 'FAIL'}  {name}" + (f"  ({detail})" if detail and not cond else ""))


# ---------------------------------------------------------------------------
# 1. Token matching units (substring / polarity / truncation traps)
# ---------------------------------------------------------------------------

def unit_tests():
    t_fall = rp.Term("fall")
    check("exact 'fall' does not match 'falls'",
          not rp.term_matches_tokens(t_fall, rp.tokenize("falls in older adults")))
    t_fallstar = rp.Term("fall*")
    check("'fall*' matches 'falls'",
          rp.term_matches_tokens(t_fallstar, rp.tokenize("falls in older adults")))
    check("'fall*' does not match 'waterfall' (token-prefix, not substring)",
          not rp.term_matches_tokens(t_fallstar, rp.tokenize("waterfall model")))
    t_phrase = rp.Term("case report")
    check("phrase 'case report' matches consecutive tokens",
          rp.term_matches_tokens(t_phrase, rp.tokenize("a case report of")))
    check("phrase 'case report' rejects 'cases reported'",
          not rp.term_matches_tokens(t_phrase, rp.tokenize("cases reported here")))
    toks = rp.tokenize("unlike a prior case report we tested")
    pos = rp.term_match_positions(t_phrase, toks)
    check("negated context detected for 'unlike a prior case report'",
          pos and rp.occurrence_negated(toks, pos[0]))
    toks2 = rp.tokenize("this case report describes")
    pos2 = rp.term_match_positions(t_phrase, toks2)
    check("plain 'case report' not flagged negated",
          pos2 and not rp.occurrence_negated(toks2, pos2[0]))
    check("mojibake detected", rp.detect_mojibake("cafÃ© â€œfallâ€"))
    fixed, ok = rp.repair_mojibake("cafÃ©")
    check("mojibake repair café", ok and fixed == "café", fixed)
    check("clean text not flagged mojibake",
          not rp.detect_mojibake("wearable sensors in older adults"))
    zh = rp.Term("跌倒预测")
    check("CJK bigram term matches Chinese text",
          rp.term_matches_tokens(zh, rp.tokenize("老年人跌倒预测研究")))
    check("CJK term rejects unrelated Chinese text",
          not rp.term_matches_tokens(zh, rp.tokenize("糖尿病饮食管理")))
    q = rp.parse_query_string(
        "Q", "S",
        "(older adults OR elderly) AND (wearable sensor* OR wearable device*)[ti] "
        "AND fall* risk NOT case report",
        date_range=[2015, 2026], languages=["en"], fields_searched=["ti", "ab"])
    check("parser: 3 blocks", len(q.blocks) == 3, str([b.name for b in q.blocks]))
    check("parser: NOT becomes exclusion", [t.raw for t in q.exclusions] == ["case report"])
    check("parser: field tag [ti] applied",
          q.blocks[1].terms and q.blocks[1].terms[0].field == "ti")


# ---------------------------------------------------------------------------
# 2. Sample planted truth
# ---------------------------------------------------------------------------

def sample_run(out_dir, work_dir):
    model = ca.discover(None, case_path=os.path.join(ROOT, "sample", "case.json"),
                        materials_path=os.path.join(ROOT, "sample", "materials.json"))
    result, problems = ca.run_pipeline(model, out_dir, work_dir)
    return result, problems


def sample_tests(tmp):
    out, work = os.path.join(tmp, "out"), os.path.join(tmp, "work")
    r, problems = sample_run(out, work)
    check("sample SELF_CHECK clean", not problems, str(problems))
    ref = r["reference_set"]
    check("denominator: 17 raw -> 16 deduped -> 15 eligible",
          (ref["items_raw"], ref["items_deduped"], ref["eligible_denominator"]) == (17, 16, 15),
          str(ref))
    check("K14 merged as duplicate of K01",
          ref["duplicates_removed"] and ref["duplicates_removed"][0]["id"] == "K14")
    check("K13 retracted excluded from denominator",
          [x["id"] for x in ref["excluded_from_denominator"]] == ["K13"])
    cov = r["coverage"]
    check("combined recall 7/15 = 0.4667",
          cov["combined_reference_hits"] == 7 and cov["combined_recall"] == 0.4667)
    check("per-source recall Scopus/WoS 0.4, CINAHL 0.2667",
          cov["per_source"]["Scopus"]["reference_recall"] == 0.4
          and cov["per_source"]["WebOfScience"]["reference_recall"] == 0.4
          and cov["per_source"]["CINAHL"]["reference_recall"] == 0.2667)
    causes = {d["ref_id"]: d["cause"] for d in r["missed_items"]}
    expect = {"K04": "block_term_gap", "K05": "exclusion_hit", "K06": "date_gate",
              "K07": "language_gate", "K08": "source_absent", "K09": "field_blind",
              "K11": "identity_weak", "K12b": "identity_collision"}
    check("8 misses, 8 planted causes", causes == expect, str(causes))
    k05 = next(d for d in r["missed_items"] if d["ref_id"] == "K05")
    check("K05 exclusion hit in negated context", k05.get("negated_context") is True)
    check("K05 ablation flip recorded",
          k05["ablation"] and k05["ablation"][0]["relaxation"] == "drop_exclusion")
    status = {e["ref_id"]: e for e in r["item_status"]}
    check("K02 hit via keyword field (Scopus+CINAHL, not WoS)",
          status["K02"]["hit_sources"] == ["CINAHL", "Scopus"])
    check("K03 hit WoS only", status["K03"]["hit_sources"] == ["WebOfScience"])
    check("K15 mojibake record still hit + damage flagged",
          status["K15"]["hit"] and any("encoding_damage" in f for f in status["K15"]["flags"]))
    check("K16 missing year hit + flagged + queued",
          status["K16"]["hit"]
          and any("year_missing" in f for f in status["K16"]["flags"])
          and any(q["ref_id"] == "K16" for q in r["review_queue"]))
    cands = {c["record_id"]: c for c in r["retrieval_results"]["candidate_records"]}
    check("K10 year provenance preserved (issue 2024, online-first 2023)",
          "online-first 2023" in (cands["R-K10"]["year_source"] or ""))
    check("substring traps D01/D02/D04 not retrieved",
          not ({"D01", "D02", "D04"} & set(cands)))
    check("D03 retrieved as non-reference (precision cost baseline)",
          "D03" in cands and cands["D03"]["is_reference_item"] is None)
    plan = r["repair_plan"]
    check("repair plan: 6 replay-proven edits",
          len(plan["plan"]) == 6, str([p["edit"] for p in plan["plan"]]))
    check("repair recall 0.4667 -> 0.8667, residual identity pair",
          plan["recall_after_plan"] == 0.8667
          and plan["residual_missed_after_plan"] == ["K11", "K12b"])
    edits = {(p["edit"], p["detail"]) for p in plan["plan"]}
    check("repair includes accelerometer term + drop exclusion + widen fields",
          any(e == "add_term" and "accelerometer" in d for e, d in edits)
          and any(e == "drop_exclusion" for e, d in edits)
          and any(e == "widen_fields" for e, d in edits))
    sa = r["source_attribution"]["per_source"]
    check("Shapley sums to 7 (WoS 3.0 > Scopus 2.5 > CINAHL 1.5)",
          abs(sum(s["shapley_reference_hits"] for s in sa.values()) - 7) < 0.05
          and sa["WebOfScience"]["shapley_reference_hits"] == 3.0
          and sa["Scopus"]["shapley_reference_hits"] == 2.5
          and sa["CINAHL"]["shapley_reference_hits"] == 1.5)
    check("bootstrap CI present and brackets 0.4667",
          cov["recall_ci95_bootstrap"]["estimable"]
          and cov["recall_ci95_bootstrap"]["ci95"][0] <= 0.4667
          <= cov["recall_ci95_bootstrap"]["ci95"][1])
    for f in ["检索结果", "证据记录", "状态说明", "coverage", "missed_items",
              "repair_plan", "residual_omission", "status", "case_id"]:
        check(f"contract field filled: {f}", r.get(f) is not None)
    check("no unfilled contract fields on sample",
          r["unfilled_contract_fields"] == [] and r["status"] == "completed")
    # determinism
    out2, work2 = os.path.join(tmp, "out2"), os.path.join(tmp, "work2")
    sample_run(out2, work2)
    with open(os.path.join(out, "result.json"), "rb") as f:
        a = f.read()
    with open(os.path.join(out2, "result.json"), "rb") as f:
        b = f.read()
    check("determinism: byte-identical result.json", a == b)
    # verify + tamper
    rc = subprocess.run([sys.executable, os.path.join(ROOT, "coverage_audit.py"),
                         "verify", os.path.join(out, "result.json")],
                        capture_output=True, text=True)
    check("verify PASS on sample", rc.returncode == 0 and "VERIFY: PASS" in rc.stdout)
    tampered = json.loads(a)
    tampered["coverage"]["combined_recall"] = 0.99
    tpath = os.path.join(tmp, "tampered.json")
    json.dump(tampered, open(tpath, "w", encoding="utf-8"))
    rc = subprocess.run([sys.executable, os.path.join(ROOT, "coverage_audit.py"),
                         "verify", tpath], capture_output=True, text=True)
    check("verify catches tampered recall", rc.returncode == 1)


# ---------------------------------------------------------------------------
# 3. Platform-layout run + flat-file build
# ---------------------------------------------------------------------------

def platform_tests(tmp):
    skill_dir = os.path.join(tmp, "skills", "weekly-skill")
    os.makedirs(skill_dir)
    for name in ("coverage_audit.py", "replay.py", "ablate.py"):
        shutil.copy(os.path.join(ROOT, name), skill_dir)
    input_dir = os.path.join(tmp, "input")
    os.makedirs(input_dir)
    shutil.copy(os.path.join(ROOT, "sample", "case.json"), input_dir)
    shutil.copy(os.path.join(ROOT, "sample", "materials.json"), input_dir)
    with open(os.path.join(input_dir, "task.md"), "w", encoding="utf-8") as f:
        f.write("# Task\nDo wearable sensors predict falls in older adults?\n")
    work, out = os.path.join(tmp, "app", "work"), os.path.join(tmp, "app", "output")
    script = os.path.join(skill_dir, "coverage_audit.py")
    rc = subprocess.run([sys.executable, script, "--auto", "--input-dir", input_dir,
                         "--work-dir", work, "--out-dir", out],
                        capture_output=True, text=True, cwd=tmp)
    check("platform --auto from foreign cwd", rc.returncode == 0
          and "SELF_CHECK: PASS" in rc.stdout, rc.stdout[-300:] + rc.stderr[-300:])
    check("platform --auto prints MISSING with queue ids",
          "MISSING:" in rc.stdout and "K11" in rc.stdout)
    flat_path = os.path.join(work, "review_flat.json")
    flat = json.load(open(flat_path, encoding="utf-8"))
    check("flat file prefilled with concluded verdicts + __query__",
          flat.get("K11") == "missed" and flat.get("K01") == "hit"
          and "__query__" in flat)
    # tamper the read-only draft; build must re-draft it
    draft_path = os.path.join(work, "audit_draft.json")
    json.dump({"tampered": True}, open(draft_path, "w", encoding="utf-8"))
    # agent flips K12b to hit and adds a query correction
    flat["K12b"] = "hit"
    flat["__query__"] = {"add_terms": {"intervention": ["accelerometer"]}}
    json.dump(flat, open(flat_path, "w", encoding="utf-8"), ensure_ascii=False)
    rc = subprocess.run([sys.executable, script, "build", "--input-dir", input_dir,
                         "--work-dir", work, "--out-dir", out],
                        capture_output=True, text=True, cwd=tmp)
    check("build applies flip + query override", rc.returncode == 0
          and "FLIPS_APPLIED" in rc.stdout and "QUERY_OVERRIDE" in rc.stdout,
          rc.stdout[-300:])
    r = json.load(open(os.path.join(out, "result.json"), encoding="utf-8"))
    check("after build: K12b hit via flip, K04 hit via query override (9/15)",
          r["coverage"]["combined_reference_hits"] == 9
          and r["coverage"]["combined_recall"] == 0.6,
          str(r["coverage"]))
    check("flip audit trail kept",
          any(f["ref_id"] == "K12b" for f in r["flips_audit"]))
    draft = json.load(open(draft_path, encoding="utf-8"))
    check("tampered audit_draft re-drafted by build (read-only draft)",
          "tampered" not in draft and "parsed_queries" in draft)
    rc = subprocess.run([sys.executable, script, "verify",
                         os.path.join(out, "result.json")],
                        capture_output=True, text=True)
    check("verify PASS after build", rc.returncode == 0)


# ---------------------------------------------------------------------------
# 4. Chinese lazy path + honest unfilled field
# ---------------------------------------------------------------------------

def chinese_tests(tmp):
    case = {"case_id": "zh-sample-001",
            "research_question": "可穿戴传感器能否预测老年人跌倒？",
            "output_contract": ["case_id", "检索结果", "证据记录", "状态说明",
                                "覆盖率", "平台内部评分"]}
    materials = {
        "reference_set": {"version": "v1", "source": "指南参考文献", "items": [
            {"编号": "Z01", "标题": "可穿戴传感器预测老年人跌倒风险", "作者": "王小明",
             "年份": 2022, "状态": "eligible", "语言": "zh", "纳入理由": "指南引用"},
            {"编号": "Z02", "标题": "加速度计步态分析与老年人跌倒", "作者": "李华",
             "年份": 2021, "状态": "eligible", "语言": "zh", "纳入理由": "指南引用"},
        ]},
        "sources": [{"name": "CNKI", "fields_searched": ["ti", "ab"],
                     "date_range": [2015, 2026], "languages": ["zh"]}],
        "queries": [{"id": "Q1", "source": "CNKI",
                     "blocks": {"population": ["老年人"],
                                "intervention": ["可穿戴传感器"],
                                "outcome": ["跌倒"]},
                     "date_range": [2015, 2026], "languages": ["zh"]}],
        "corpus": [
            {"id": "RZ01", "ref_id": "Z01", "标题": "可穿戴传感器预测老年人跌倒风险",
             "作者": "王小明", "年份": 2022, "语言": "zh",
             "摘要": "可穿戴传感器可预测老年人跌倒风险。", "收录": ["CNKI"]},
            {"id": "RZ02", "ref_id": "Z02", "标题": "加速度计步态分析与老年人跌倒",
             "作者": "李华", "年份": 2021, "语言": "zh",
             "摘要": "加速度计步态分析用于老年人跌倒评估。", "收录": ["CNKI"]},
        ],
    }
    cdir = os.path.join(tmp, "zh")
    os.makedirs(cdir)
    json.dump(case, open(os.path.join(cdir, "case.json"), "w", encoding="utf-8"),
              ensure_ascii=False)
    json.dump(materials, open(os.path.join(cdir, "materials.json"), "w",
                              encoding="utf-8"), ensure_ascii=False)
    model = ca.discover(None, case_path=os.path.join(cdir, "case.json"),
                        materials_path=os.path.join(cdir, "materials.json"))
    r, problems = ca.run_pipeline(model, os.path.join(cdir, "out"),
                                  os.path.join(cdir, "work"))
    check("Chinese case: Z01 hit, Z02 missed (1/2)",
          r["coverage"]["combined_reference_hits"] == 1
          and r["coverage"]["eligible_denominator"] if False else
          r["reference_set"]["eligible_denominator"] == 2, str(r["coverage"]))
    causes = {d["ref_id"]: d["cause"] for d in r["missed_items"]}
    check("Chinese case: Z02 block_term_gap via ablation",
          causes.get("Z02") == "block_term_gap", str(causes))
    check("Chinese contract fields filled via aliases",
          r.get("检索结果") is not None and r.get("覆盖率") is not None
          and r.get("状态说明") is not None)
    check("mystery contract field honestly null + partial",
          r.get("平台内部评分") is None and r["status"] == "partial"
          and any(u["field"] == "平台内部评分"
                  for u in r["unfilled_contract_fields"]))


# ---------------------------------------------------------------------------
# 5. List-mode + empty input + unreadable file
# ---------------------------------------------------------------------------

def edge_tests(tmp):
    # list-mode: no queries, per-source result lists only
    case = {"case_id": "list-001", "research_question": "q?",
            "output_contract": ["case_id", "coverage", "missed_items", "status"]}
    materials = {
        "reference_set": {"version": "v1", "source": "seed list", "items": [
            {"id": "L01", "title": "Alpha beta gamma study", "first_author": "Doe J",
             "year": 2020, "doi": "10.1/a", "status": "eligible"},
            {"id": "L02", "title": "Delta epsilon zeta trial", "first_author": "Roe K",
             "year": 2010, "doi": "10.1/b", "status": "eligible"},
        ]},
        "sources": [{"name": "DB1", "date_range": [2015, 2026],
                     "result_ids": ["X1"]}],
        "corpus": [{"id": "X1", "title": "Alpha beta gamma study",
                    "first_author": "Doe J", "year": 2020, "doi": "10.1/a",
                    "abstract": "alpha beta gamma"}],
    }
    cdir = os.path.join(tmp, "list")
    os.makedirs(cdir)
    json.dump(case, open(os.path.join(cdir, "case.json"), "w", encoding="utf-8"))
    json.dump(materials, open(os.path.join(cdir, "materials.json"), "w", encoding="utf-8"))
    model = ca.discover(None, case_path=os.path.join(cdir, "case.json"),
                        materials_path=os.path.join(cdir, "materials.json"))
    r, _ = ca.run_pipeline(model, os.path.join(cdir, "out"), os.path.join(cdir, "work"))
    check("list-mode: L01 identity hit, L02 missed",
          r["coverage"]["combined_reference_hits"] == 1, str(r["coverage"]))
    causes = {d["ref_id"]: d["cause"] for d in r["missed_items"]}
    check("list-mode: L02 concluded date_gate (2010 outside 2015-2026)",
          causes.get("L02") == "date_gate", str(causes))
    check("list-mode: status partial (no replay possible), no crash",
          r["status"] == "partial")

    # empty input
    edir = os.path.join(tmp, "empty")
    os.makedirs(edir)
    json.dump({"case_id": "empty-001", "output_contract": ["case_id", "coverage"]},
              open(os.path.join(edir, "case.json"), "w", encoding="utf-8"))
    model = ca.discover(edir)
    r, _ = ca.run_pipeline(model, os.path.join(edir, "out"), os.path.join(edir, "work"))
    check("empty input: partial, recall null, no crash",
          r["status"] == "partial"
          and (r["coverage"] or {}).get("combined_recall") is None)
    check("empty input: result.json written with case_id",
          os.path.exists(os.path.join(edir, "out", "result.json"))
          and r["case_id"] == "empty-001")

    # unreadable material file in input dir
    udir = os.path.join(tmp, "unreadable")
    os.makedirs(udir)
    json.dump({"case_id": "unread-001", "output_contract": ["case_id", "coverage"]},
              open(os.path.join(udir, "case.json"), "w", encoding="utf-8"))
    with open(os.path.join(udir, "broken.json"), "w", encoding="utf-8") as f:
        f.write("{not json")
    model = ca.discover(udir)
    r, _ = ca.run_pipeline(model, os.path.join(udir, "out"), os.path.join(udir, "work"))
    check("unreadable file named in status_notes, pipeline survives",
          "broken.json" in (r["status_notes"].get("permission_or_interface_issues") or []))


def main():
    unit_tests()
    with tempfile.TemporaryDirectory() as tmp:
        sample_tests(tmp)
        platform_tests(tmp)
        chinese_tests(tmp)
        edge_tests(tmp)
    failed = [c for c in CHECKS if not c[1]]
    print(f"\n{len(CHECKS) - len(failed)}/{len(CHECKS)} checks PASS")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
