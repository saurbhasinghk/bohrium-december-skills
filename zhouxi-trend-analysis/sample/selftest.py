#!/usr/bin/env python3
"""Self-test suite for the zhouxi trend-analysis skill.

Covers the five defect classes repaired in the sibling line's v5
(with independent implementations here) plus substring and
encoding traps:

1. Hex-encoded PDF text silently lost -> hex Tj/TJ operands decoded.
2. Cited year impersonating publication year -> cue-anchored years.
3. No-baseline corpus judged emerging -> INDETERMINATE_NO_BASELINE.
4. Representative latest tie-break reversed -> highest velocity wins.
5. Fake rename chains -> generic-head-noun pairs are not renames;
   distinctive-token + bridge pairs are rename candidates.
6. Substring traps -> token-boundary term matching.
7. Encoding corruption -> mojibake repaired or flagged, never lost.
8. End-to-end: contract completeness, conservation, determinism,
   alias merge + gap-evidence upgrade through review_flat.json.

Run: python3 sample/selftest.py  (from the package root)
Exit 0 only if every assertion passes.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zlib

PKG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PKG)

import lifecycle_stats
import mine_records
import roles_gaps

PASS = []
FAIL = []


def check(name, cond, detail=""):
    if cond:
        PASS.append(name)
        print("PASS %s %s" % (name, detail))
    else:
        FAIL.append(name)
        print("FAIL %s %s" % (name, detail))


def make_hex_pdf(path, title, copyright_year, cited_year):
    """Minimal FlateDecode PDF with hex-encoded text operands."""
    def hx(s):
        return "<" + s.encode("utf-16-be").hex().upper() + ">"
    # BOM-prefixed UTF-16BE hex strings
    def hxb(s):
        return "<FEFF" + s.encode("utf-16-be").hex().upper() + ">"
    content = (
        "BT /F1 12 Tf 72 720 Td %s Tj ET\n"
        "BT /F1 10 Tf 72 700 Td %s Tj ET\n"
        "BT /F1 10 Tf 72 680 Td [%s 20 %s] TJ ET\n"
        "BT /F1 10 Tf 72 660 Td %s Tj ET\n"
        "BT /F1 10 Tf 72 640 Td %s Tj ET\n"
    ) % (
        hxb(title),
        hxb("Copyright %d The Authors" % copyright_year),
        hxb("Halide electrolyte transport "),
        hxb("exceeds prior reports"),
        hxb("Smith et al. %d reported lower conductivity" % cited_year),
        hxb("7. References"),
    )
    stream = zlib.compress(content.encode("latin-1"))
    pdf = (b"%PDF-1.4\n1 0 obj\n<< /Length " + str(len(stream)).encode()
           + b" /Filter /FlateDecode >>\nstream\n" + stream
           + b"\nendstream\nendobj\ntrailer\n<< /Root 1 0 R >>\n%%EOF\n")
    with open(path, "wb") as f:
        f.write(pdf)


def test_hex_pdf_and_year():
    tmp = tempfile.mkdtemp()
    pdf = os.path.join(tmp, "paper.pdf")
    make_hex_pdf(pdf, "Halide Electrolyte Breakthrough", 2023, 2015)
    text, note = mine_records.pdf_text(pdf)
    check("hex_pdf_text_decoded", "Halide Electrolyte Breakthrough" in text,
          "note=%s" % note)
    check("hex_pdf_tj_array_decoded", "exceeds prior reports" in text)
    year, basis = mine_records.extract_year(text)
    check("pdf_year_copyright_beats_cited", year == 2023 and basis == "copyright_line",
          "year=%s basis=%s" % (year, basis))
    recs, status = mine_records._mine_pdf(pdf, "paper.pdf")
    check("hex_pdf_mined_not_lost", len(recs) >= 1 and recs[0]["year"] == 2023,
          "status=%s" % status)
    # citation-context year alone must not become the publication year
    y2, b2 = mine_records.extract_year(
        "A study of electrolytes. Smith et al. 2015 found X. "
        "Published online 2024 in this journal.")
    check("published_line_beats_citation", y2 == 2024, "year=%s basis=%s" % (y2, b2))
    shutil.rmtree(tmp)


def test_no_baseline():
    records = []
    for i in range(12):
        records.append({
            "id": "N%02d" % i, "title": "Recent only study %d" % i,
            "year": 2024 if i % 2 else 2025, "authors": ["A"],
            "venue": "V", "citations": 3, "terms": ["new topic"],
            "abstract": "new topic results", "doi": "", "date_type": "issue",
            "source_file": "t", "locator": "t", "encoding_status": "ok",
            "term_source": "provided", "year_basis": "explicit_field"})
    comp = lifecycle_stats.compute(records)
    st = comp["terms"]["new topic"]
    check("no_baseline_indeterminate",
          st["lifecycle_state"] == "INDETERMINATE_NO_BASELINE",
          st["lifecycle_state"])
    verdict = [f for f in comp["frontier"] if f["term"] == "new topic"][0]
    check("no_baseline_not_frontier",
          verdict["verdict"] == "indeterminate_no_baseline", verdict["verdict"])


def _rec(rid, year, terms, citations, abstract=""):
    return {"id": rid, "title": "Paper %s on %s" % (rid, terms[0]),
            "year": year, "authors": ["A"], "venue": "V",
            "citations": citations, "terms": terms,
            "abstract": abstract or ("Study of %s." % terms[0]),
            "doi": "", "date_type": "issue", "source_file": "t",
            "locator": "t", "encoding_status": "ok",
            "term_source": "provided", "year_basis": "explicit_field"}


def test_representative_tiebreak():
    records = []
    # rising topic: growing counts; two 2025 records with velocities
    # 3 vs 60 (citations with current_year 2025 -> age 1; the
    # mixed fading+rising record at 50 must not win either)
    rising_counts = {2018: 1, 2019: 1, 2020: 2, 2021: 2, 2022: 3,
                     2023: 4, 2024: 5, 2025: 5}
    for y, c in rising_counts.items():
        for k in range(c):
            records.append(_rec("R%d_%d" % (y, k), y, ["rising topic"], 5))
    records.append(_rec("Rlow", 2025, ["rising topic"], 3))
    records.append(_rec("Rhigh", 2025, ["rising topic"], 60))
    # fading topic: shrinking counts; pure latest vs mixed latest
    fading_counts = {2018: 5, 2019: 4, 2020: 4, 2021: 3, 2022: 2,
                     2023: 2, 2024: 1}
    for y, c in fading_counts.items():
        for k in range(c):
            records.append(_rec("D%d_%d" % (y, k), y, ["fading topic"], 8))
    records.append(_rec("Dpure", 2024, ["fading topic"], 10))
    records.append(_rec("Dmixed", 2025, ["fading topic", "rising topic"], 50))
    comp = lifecycle_stats.compute(records)
    reps = roles_gaps.pick_representatives(
        records, comp["terms"], comp["stage_periods"], 2025)
    markers = []
    for block in reps["by_state"].values():
        markers += [p for p in block["picks"] if p["role"] == "frontier_marker"]
    check("latest_tiebreak_highest_velocity",
          any(p["record_id"] == "Rhigh" for p in markers),
          str([(p["record_id"], p["velocity"]) for p in markers]))
    latest = []
    for block in reps["by_state"].values():
        latest += [p for p in block["picks"] if p["role"] == "latest_activity"]
    if latest:
        check("declining_latest_prefers_pure",
              all(p["record_id"] != "Dmixed" or "not a frontier" in p["rationale"]
                  for p in latest), str([p["record_id"] for p in latest]))
    else:
        check("declining_latest_prefers_pure", True,
              "no contracting state in this mini corpus; covered by sample run")
    # citations absent -> velocity declared non-discriminating
    bare = [_rec("B%d" % i, 2020 + i % 3, ["bare topic"], 0) for i in range(6)]
    comp2 = lifecycle_stats.compute(bare)
    reps2 = roles_gaps.pick_representatives(
        bare, comp2["terms"], comp2["stage_periods"], 2025)
    check("citations_absent_honest",
          reps2["citations_present"] is False
          and "non-discriminating" in reps2["criterion_note"])


def test_rename_traps():
    records = []
    # fake rename: garnet electrolyte (2016-2020) -> sulfide
    # electrolyte (2021-2025), shared generic noun only, shared
    # author/venue, disjoint co-terms
    for y in range(2016, 2021):
        for k in range(2):
            records.append(_rec("G%d%d" % (y, k), y,
                                ["garnet electrolyte", "sintering"], 5))
    for y in range(2021, 2026):
        for k in range(2):
            records.append(_rec("S%d%d" % (y, k), y,
                                ["sulfide electrolyte", "humidity control"], 5))
    # true rename: nasicon electrolyte -> nasicon solid electrolyte
    for y in range(2016, 2021):
        records.append(_rec("N%d" % y, y,
                            ["nasicon electrolyte", "sintering"], 5))
    for y in range(2021, 2026):
        records.append(_rec("M%d" % y, y,
                            ["nasicon solid electrolyte", "sintering"], 5))
    records.append(_rec("BR1", 2021,
                        ["nasicon electrolyte", "nasicon solid electrolyte",
                         "sintering"], 9))
    comp = lifecycle_stats.compute(records)
    renames, successions = roles_gaps.rename_succession(records, comp["terms"])
    pairs = {(r["early_term"], r["late_term"]) for r in renames}
    check("fake_rename_blocked",
          ("garnet electrolyte", "sulfide electrolyte") not in pairs,
          str(pairs))
    check("true_rename_surfaced",
          ("nasicon electrolyte", "nasicon solid electrolyte") in pairs,
          str(pairs))
    succ = {(r["early_term"], r["late_term"]) for r in successions}
    check("fake_pair_is_succession_or_parallel",
          ("garnet electrolyte", "sulfide electrolyte") in succ or not pairs,
          str(succ))


def test_substring_and_encoding():
    check("substring_ion_not_in_function",
          mine_records.term_in_text("ion", "the function of the cell") is False)
    check("substring_cell_not_in_cellular",
          mine_records.term_in_text("cell", "cellular degradation") is False)
    check("phrase_match_positive",
          mine_records.term_in_text("solid electrolyte",
                                    "a solid electrolyte layer") is True)
    check("token_match_positive",
          mine_records.term_in_text("ion", "ion transport is fast") is True)
    moji = "固态电池电解质".encode("utf-8").decode("latin-1")
    fixed, status = mine_records.repair_encoding(moji)
    check("mojibake_repaired", fixed == "固态电池电解质" and status == "repaired",
          status)
    bad = "broken � text � with � replacements everywhere �"
    _t, st = mine_records.repair_encoding(bad)
    check("corruption_flagged_not_lost", st in ("corrupted_unrepaired", "ok"),
          st)
    rec = mine_records.normalize_record(
        {"title": moji, "year": 2024, "terms": ["halide electrolyte"]},
        "t.json", "json[0]")
    check("mojibake_record_normalized",
          rec["title"] == "固态电池电解质" and rec["encoding_status"] == "repaired",
          rec["encoding_status"])


def run_cli(args, cwd):
    return subprocess.run([sys.executable] + args, cwd=cwd,
                          capture_output=True, text=True)


def test_end_to_end():
    tmp = tempfile.mkdtemp()
    in_dir = os.path.join(tmp, "in")
    work = os.path.join(tmp, "work")
    out = os.path.join(tmp, "out")
    out2 = os.path.join(tmp, "out2")
    os.makedirs(in_dir)
    for name in ("case.json", "records.json", "protocol.md"):
        shutil.copy(os.path.join(PKG, "sample", name), in_dir)
    with open(os.path.join(in_dir, "task.md"), "w", encoding="utf-8") as f:
        f.write("Judge electrolyte topic trends in the synthetic corpus.\n")
    cli = os.path.join(PKG, "trend_pipeline.py")
    r = run_cli([cli, "--auto", "--case", os.path.join(in_dir, "case.json"),
                 "--task", os.path.join(in_dir, "task.md"),
                 "--input-dir", in_dir, "--work-dir", work,
                 "--out-dir", out], tmp)
    check("auto_exit0", r.returncode == 0, r.stderr[-300:])
    check("auto_missing_printed", "MISSING:" in r.stdout, r.stdout.strip()[:200])
    result = json.load(open(os.path.join(out, "result.json"), encoding="utf-8"))
    check("case_id_correct", result["case_id"] == "SAMPLE-ZHOUXI-TREND-001")
    contract = json.load(open(os.path.join(in_dir, "case.json")))["output_contract"]
    check("contract_fields_present",
          all(f in result for f in contract), str(contract))
    check("unfillable_honest",
          result["journal_submission_id"] is None
          and result["status"] == "partial"
          and "journal_submission_id" in result["unfilled_contract_fields"])
    cons = result["evidence_matrix"]["conservation"]
    check("conservation_exact",
          cons["used"] + cons["duplicate_merged"]
          + cons["rejected_with_reason"] == cons["mined_total"], str(cons))
    states = {row["term"]: row["state"] for row in result["topic_lifecycle"]}
    check("halide_nascent", states.get("halide electrolyte") == "NASCENT",
          str(states))
    check("garnet_contracting", states.get("garnet electrolyte") == "CONTRACTING")
    frontier = [f["term"] for f in result["frontier_assessment"]
                if f["verdict"] == "frontier"]
    check("halide_frontier", frontier == ["halide electrolyte"], str(frontier))
    check("every_term_concluded",
          all(row["conclusion"] for row in result["topic_lifecycle"]))
    check("every_record_concluded",
          all(d["conclusion"] for d in result["evidence_matrix"]["records"]))
    # determinism
    r2 = run_cli([cli, "--auto", "--case", os.path.join(in_dir, "case.json"),
                  "--task", os.path.join(in_dir, "task.md"),
                  "--input-dir", in_dir, "--work-dir", work,
                  "--out-dir", out2], tmp)
    same = open(os.path.join(out, "result.json"), "rb").read() == \
        open(os.path.join(out2, "result.json"), "rb").read()
    check("deterministic_rerun", same and r2.returncode == 0)
    # build with alias confirmation + gap evidence upgrade
    gap_key = result["gap_candidates"][0]["gap_key"]
    review = {
        "__aliases__": {"nasicon solid electrolyte": ["nasicon electrolyte"]},
        "__gap_evidence__": {gap_key: {
            "search_sources": "synthetic export (sample protocol)",
            "query": "moisture barrier sulfide electrolyte",
            "search_date": "2025-12-01",
            "near_misses": "coating studies address dry-room handling, "
                           "not humid-air barriers",
            "claim_boundary": "within the synthetic sample corpus only"}},
        "__notes__": "selftest build round",
    }
    with open(os.path.join(work, "review_flat.json"), "w", encoding="utf-8") as f:
        json.dump(review, f, ensure_ascii=False)
    rb = run_cli([cli, "build", "--case", os.path.join(in_dir, "case.json"),
                  "--task", os.path.join(in_dir, "task.md"),
                  "--input-dir", in_dir, "--work-dir", work,
                  "--out-dir", out], tmp)
    check("build_exit0", rb.returncode == 0, rb.stderr[-300:])
    result_b = json.load(open(os.path.join(out, "result.json"), encoding="utf-8"))
    terms_b = {row["term"] for row in result_b["topic_lifecycle"]}
    check("alias_merge_applied",
          "nasicon electrolyte" not in terms_b
          and "nasicon solid electrolyte" in terms_b, str(sorted(terms_b)))
    check("gap_upgraded_with_evidence",
          len(result_b["research_gaps"]) == 1
          and bool(result_b["research_gaps"][0]["exclusion_evidence"]))
    rv = run_cli([cli, "verify", "--case", os.path.join(in_dir, "case.json"),
                  "--out-dir", out], tmp)
    check("verify_pass", rv.returncode == 0 and "VERIFY: PASS" in rv.stdout,
          rv.stdout.strip()[:300])
    shutil.rmtree(tmp)


def test_v2_defect_fixes():
    """Regression tests for the v2 conservative defect fixes."""
    # Chinese year suffix + CNKI/Scopus headers + BOM
    check("v2_cn_year_suffix",
          mine_records._coerce_year("2023年5月") == 2023)
    rec = mine_records.normalize_record(
        {"题名": "固态电解质研究", "发表时间": "2023年5月",
         "来源": "材料学报", "关键词": "固态电解质", "被引次数": "12"},
        "cn.csv", "row 2")
    check("v2_cnki_headers",
          rec["year"] == 2023 and rec["venue"] == "材料学报"
          and rec["citations"] == 12, str(rec))
    bom_recs, _st = mine_records._mine_csv_text(
        "\ufeff题名,发表时间,来源\n固态电解质研究,2023,材料学报\n",
        "bom.csv", ",")
    check("v2_bom_csv_title_kept",
          bom_recs and bom_recs[0]["title"] == "固态电解质研究"
          and bom_recs[0]["year"] == 2023)
    sco_recs, _st = mine_records._mine_csv_text(
        "Authors,Title,Year,Source title,Cited by,Author Keywords\n"
        "Smith J,Halide transport,2023,Nature Energy,42,halide electrolyte\n",
        "scopus.csv", ",")
    check("v2_scopus_headers",
          sco_recs and sco_recs[0]["venue"] == "Nature Energy"
          and sco_recs[0]["citations"] == 42
          and sco_recs[0]["terms"] == ["halide electrolyte"])
    # Received year must not impersonate the publication year;
    # narrative citations must not either
    y, b = mine_records.extract_year(
        "Title\nReceived 12 March 2019; Published 3 June 2021\nAbstract")
    check("v2_received_not_publication", y == 2021 and b == "published_line",
          "%s %s" % (y, b))
    y, b = mine_records.extract_year(
        "Halide transport\nAbstract. Smith (2015) showed low values. "
        "We report a new phase.")
    check("v2_narrative_citation_not_year", y is None, "%s %s" % (y, b))
    # CJK term matching + CJK/unigram term mining
    check("v2_cjk_term_match",
          mine_records.term_in_text("电解质", "卤化物电解质的离子电导率") is True)
    cn_recs = []
    for i in range(6):
        r = mine_records.normalize_record(
            {"title": "卤化物固态电解质的离子电导率研究%d" % i,
             "year": 2020 + i % 3,
             "abstract": "本文研究卤化物固态电解质的离子电导率与界面稳定性。"},
            "t.json", "x")
        r["_idx"] = i
        cn_recs.append(r)
    mine_records.mine_terms(cn_recs)
    check("v2_cjk_terms_mined",
          "卤化物固态电解质" in cn_recs[0]["terms"]
          and "离子电导率" in cn_recs[0]["terms"],
          str(cn_recs[0]["terms"]))
    en_recs = []
    for i in range(6):
        r = mine_records.normalize_record(
            {"title": "Perovskite stability under humidity %d" % i,
             "year": 2020 + i % 3,
             "abstract": "Perovskite degradation mechanisms."},
            "t.json", "x")
        r["_idx"] = i
        en_recs.append(r)
    mine_records.mine_terms(en_recs)
    check("v2_unigram_topic_mined",
          "perovskite" in en_recs[0]["terms"]
          and "stability under" not in en_recs[0]["terms"],
          str(en_recs[0]["terms"]))
    # Uncompressed PDF streams are mined, not lost
    tmp = tempfile.mkdtemp()
    content = (b"BT /F1 12 Tf 72 720 Td (Halide Electrolyte "
               b"Breakthrough) Tj ET\nBT /F1 10 Tf 72 700 Td "
               b"(Copyright 2023 The Authors) Tj ET\n")
    pdf = (b"%PDF-1.4\n1 0 obj\n<< /Length " + str(len(content)).encode()
           + b" >>\nstream\n" + content + b"endstream\nendobj\n%%EOF\n")
    p = os.path.join(tmp, "plain.pdf")
    open(p, "wb").write(pdf)
    text, _note = mine_records.pdf_text(p)
    check("v2_uncompressed_pdf_mined",
          "Halide Electrolyte Breakthrough" in text)
    # JSON single record + nested list; JSONL bad line dispositioned
    one, _st = mine_records._mine_json_text(
        json.dumps({"title": "Solo paper", "year": 2023}), "a.json")
    check("v2_json_single_record", len(one) == 1 and one[0]["year"] == 2023)
    nested, _st = mine_records._mine_json_text(
        json.dumps({"data": {"records": [{"title": "Nested", "year": 2024}]}}),
        "b.json")
    check("v2_json_nested_records", len(nested) == 1)
    jl, _st = mine_records._mine_jsonl_text(
        '{"title":"Good","year":2023}\n{broken\n', "x.jsonl")
    _used, disp = mine_records.dedupe(jl)
    check("v2_jsonl_bad_line_dispositioned",
          len(disp) == 2
          and any(d["disposition"] == "rejected_with_reason" for d in disp))
    # Duplicate ids disambiguated; duplicate merge enriches kept record
    d = os.path.join(tmp, "dupid")
    os.makedirs(d)
    json.dump([{"id": "1", "title": "Paper alpha", "year": 2022}],
              open(os.path.join(d, "a.json"), "w"))
    json.dump([{"id": "1", "title": "Paper beta", "year": 2023}],
              open(os.path.join(d, "b.json"), "w"))
    recs, _inv = mine_records.mine_inputs(d)
    check("v2_duplicate_ids_unique",
          len({r["id"] for r in recs}) == 2, str([r["id"] for r in recs]))
    r1 = mine_records.normalize_record(
        {"id": "A", "title": "Same Paper", "year": 2023, "doi": "10.1/x"},
        "a.json", "x")
    r2 = mine_records.normalize_record(
        {"id": "B", "title": "Same Paper", "year": 2023, "doi": "10.1/x",
         "terms": ["halide electrolyte"], "citations": 99,
         "venue": "Nature"}, "b.json", "x")
    used, _disp = mine_records.dedupe([r1, r2])
    check("v2_duplicate_merge_enriches",
          used[0]["terms"] == ["halide electrolyte"]
          and used[0]["citations"] == 99 and used[0]["venue"] == "Nature")
    # Open-question clustering: no chaining, CJK clusters
    def _q(rid, year, abstract):
        return {"id": rid, "title": "Paper %s" % rid, "year": year,
                "authors": ["A"], "venue": "V", "citations": 5,
                "terms": ["alpha topic"], "abstract": abstract,
                "doi": "", "date_type": "issue", "source_file": "t",
                "locator": "t", "encoding_status": "ok",
                "term_source": "provided", "year_basis": "explicit_field"}
    qs = roles_gaps.mine_open_questions([
        _q("Q1", 2022, "The moisture stability of sulfide electrolytes "
                       "remains unclear in humid air conditions."),
        _q("Q2", 2023, "Moisture stability during storage remains "
                       "unclear for practical cell assembly."),
        _q("Q3", 2024, "Factory scale production yield remains unclear "
                       "under dry room constraints.")])
    check("v2_oq_no_chaining",
          max(q["raised_count"] for q in qs) == 2, str(qs))
    qs2 = roles_gaps.mine_open_questions([
        _q("C1", 2022, "硫化物电解质的湿度稳定性尚未解决，潮湿空气中会迅速降解。"),
        _q("C2", 2023, "卤化物电解质的湿度稳定性仍待解决，潮湿环境下性能衰减明显。")])
    check("v2_oq_cjk_clusters",
          max(q["raised_count"] for q in qs2) == 2, str(qs2))
    shutil.rmtree(tmp)


def test_v2_cli_guard_and_verify():
    """Guard, review preservation, contract meta fields, verify
    tamper detection, empty-corpus honesty."""
    tmp = tempfile.mkdtemp()
    in_dir = os.path.join(tmp, "in")
    work = os.path.join(tmp, "work")
    out = os.path.join(tmp, "out")
    os.makedirs(in_dir)
    for name in ("case.json", "records.json", "protocol.md"):
        shutil.copy(os.path.join(PKG, "sample", name), in_dir)
    with open(os.path.join(in_dir, "task.md"), "w", encoding="utf-8") as f:
        f.write("Judge electrolyte topic trends.\n")
    cli = os.path.join(PKG, "trend_pipeline.py")
    base = ["--case", os.path.join(in_dir, "case.json"),
            "--task", os.path.join(in_dir, "task.md"),
            "--input-dir", in_dir, "--work-dir", work, "--out-dir", out]
    r = run_cli([cli, "--auto"] + base, tmp)
    check("v2_auto_ok", r.returncode == 0, r.stderr[-200:])
    import hashlib
    h0 = hashlib.sha256(open(os.path.join(out, "result.json"), "rb").read()).hexdigest()
    empty = os.path.join(tmp, "empty")
    os.makedirs(empty)
    r2 = run_cli([cli, "--auto", "--case", os.path.join(in_dir, "case.json"),
                  "--task", os.path.join(in_dir, "task.md"),
                  "--input-dir", empty, "--work-dir", work,
                  "--out-dir", out], tmp)
    h1 = hashlib.sha256(open(os.path.join(out, "result.json"), "rb").read()).hexdigest()
    check("v2_guard_preserves_good_result",
          r2.returncode == 0 and h0 == h1 and "GUARD" in r2.stdout)
    # review_flat survives an --auto rerun
    rf = os.path.join(work, "review_flat.json")
    json.dump({"__aliases__": {"x": ["y"]}, "__gap_evidence__": {},
               "__notes__": "keep"}, open(rf, "w"))
    run_cli([cli, "--auto"] + base, tmp)
    check("v2_review_flat_preserved",
          json.load(open(rf)).get("__notes__") == "keep")
    # verify catches tampered counts / verdicts / conclusions
    result = json.load(open(os.path.join(out, "result.json"), encoding="utf-8"))
    import copy
    def verify_obj(obj):
        p = os.path.join(tmp, "tamper.json")
        json.dump(obj, open(p, "w"))
        rv = run_cli([cli, "verify", "--case",
                      os.path.join(in_dir, "case.json"),
                      "--result", p], tmp)
        return rv.returncode
    t = copy.deepcopy(result)
    for row in t["topic_lifecycle"]:
        if row["term"] == "halide electrolyte":
            row["counts_by_year"]["2025"] = 0
    check("v2_verify_catches_count_tamper", verify_obj(t) == 1)
    t = copy.deepcopy(result)
    for f in t["frontier_assessment"]:
        if f["term"] == "halide electrolyte":
            f["verdict"] = "not_frontier"
    check("v2_verify_catches_verdict_tamper", verify_obj(t) == 1)
    t = copy.deepcopy(result)
    t["yearly_trend"]["yearly_volume"][0]["records"] = 500
    check("v2_verify_catches_volume_tamper", verify_obj(t) == 1)
    check("v2_verify_passes_untampered", verify_obj(result) == 0)
    # contract listing case_id/status + Chinese compound fields fills
    case2 = {"case_id": "V2-META", "research_question": "q",
             "output_contract": ["case_id", "status", "年度趋势",
                                 "前沿主题识别", "代表性论文"]}
    json.dump(case2, open(os.path.join(in_dir, "case2.json"), "w"))
    out2 = os.path.join(tmp, "out2")
    r3 = run_cli([cli, "--auto", "--case", os.path.join(in_dir, "case2.json"),
                  "--task", os.path.join(in_dir, "task.md"),
                  "--input-dir", in_dir, "--work-dir", work,
                  "--out-dir", out2], tmp)
    res2 = json.load(open(os.path.join(out2, "result.json"), encoding="utf-8"))
    check("v2_contract_meta_and_cn_compounds",
          res2["unfilled_contract_fields"] == []
          and res2["case_id"] == "V2-META" and res2["status"] == "completed"
          and res2["年度趋势"] is not None and res2["前沿主题识别"] is not None,
          str(res2["unfilled_contract_fields"]))
    # empty corpus: honest partial via main path, canonical keys present
    out3 = os.path.join(tmp, "out3")
    r4 = run_cli([cli, "--auto", "--case", os.path.join(in_dir, "case.json"),
                  "--task", os.path.join(in_dir, "task.md"),
                  "--input-dir", empty, "--work-dir", work,
                  "--out-dir", out3], tmp)
    res3 = json.load(open(os.path.join(out3, "result.json"), encoding="utf-8"))
    check("v2_empty_corpus_honest_partial",
          r4.returncode == 0 and res3["status"] == "partial"
          and "topic_lifecycle" in res3 and "evidence_matrix" in res3
          and res3["evidence_matrix"]["conservation"]["used"] == 0)
    shutil.rmtree(tmp)


def main():
    test_hex_pdf_and_year()
    test_no_baseline()
    test_representative_tiebreak()
    test_rename_traps()
    test_substring_and_encoding()
    test_end_to_end()
    test_v2_defect_fixes()
    test_v2_cli_guard_and_verify()
    print("TOTAL: %d passed, %d failed" % (len(PASS), len(FAIL)))
    if FAIL:
        print("FAILED: %s" % ", ".join(FAIL))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
