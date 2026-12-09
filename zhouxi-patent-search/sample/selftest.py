#!/usr/bin/env python3
"""Planted-truth self-test for the claim-anchored patent search skill.

Runs unit checks (number grammar, date provenance, polarity/substring
matching, mojibake, claim splitting) and full-pipeline checks on the
synthetic ECG-patch sample, the platform layout (--auto/build/verify
from a foreign cwd), the one-flat-file correction path, failure
fallback, tamper detection and determinism. Prints PASS/FAIL per
check and a final count; exits non-zero on any failure.

Sample truths planted in records.json (18 records):
  S01 seed CN114000001A (register granted 2022 vs aggregator pending)
  S02 US family member; aggregator 'lapsed' vs register annuity 2024
  S03 WO member whose OCR blob merges a second document (rigid
      housing text after an uncertain boundary must not be attributed)
  S04 EP grant with claim v1 -> v2 adding a temperature-sensor element
  S05 CIP continuation: extended-family member, not simple-family
  S06 dispatch/cellular substring trap (patch in dispatch, signal in
      signaling) -> substring_only_match
  S07 rigid housing + 'without dry electrodes' -> negated_core_element
  S08 Chinese record: 非侵入式 must not negate; 不含刚性外壳 satisfies E5
  S09 UTF-8 mojibake title/abstract -> damaged, provisional, no core tier
  S10 spaced duplicate of S01 from aggregator -> merged, conflict kept
  S11 same title as S01, different inventor/priority -> not_linked
  S12 priority 2024 after 2023-12-31 cutoff -> after_cutoff
  S13 publication 2024 but priority 2022 -> included (priority date
      decides), cites S01
  S14 missing title and number -> unprocessable
  T01 paper online 2023-02, issue 2024-01 -> included by online date
  T02 cellular/dispatch paper -> substring_only_match
  T03 standard, title-only element evidence -> margin-band provisional
      exclude
  T04 DOI-resolver duplicate of T01 -> merged
Expected flow: 18 identified = 1 unprocessable + 2 duplicates + 15
screened; 10 included / 5 excluded; contract field 自由实施结论
honestly null (out of scope) -> status partial.
"""

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from numparse import (canonical_doi, mojibake_report, parse_date,
                      parse_number, relevant_date)
from claimmatch import (build_card, compare_claim_versions,
                        match_element, split_claim_elements)

RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(f"{'PASS' if cond else 'FAIL'}  {name}" + (f"  {detail}" if detail and not cond else ""))


def run_cli(args, cwd=None):
    proc = subprocess.run([sys.executable, str(ROOT / "patsearch.py")] + args,
                          capture_output=True, text=True, cwd=cwd)
    return proc


# ---------------------------------------------------------------- units

def unit_checks():
    p = parse_number("CN 114000001 A", field_role="publication")
    check("numparse: spaced CN publication parses",
          p["key"] == "CN114000001A" and p["role"] == "publication")
    p = parse_number("CN201910111111.5", field_role="publication")
    check("numparse: application-shaped number in publication field flagged",
          any("role_mismatch" in w for w in p["warnings"]), str(p))
    p = parse_number("US20210200001A1")
    check("numparse: US A1 is publication, not grant",
          p["role"] == "publication" and p["doc_type"] == "published_application")
    p = parse_number("EP3900002B1", field_role="publication")
    check("numparse: EP B1 in publication field flagged as grant",
          p["role"] == "grant" and any("grant_number" in w for w in p["warnings"]))
    p = parse_number("PCT/CN2020/000111")
    check("numparse: PCT number grammar",
          p["role"] == "pct_application" and p["key"] == "WO2020000111")
    p = parse_number("NOT-A-NUMBER")
    check("numparse: garbage number unparseable, not repaired",
          not p["parseable"])

    d = parse_date("2023年12月31日")
    check("date: Chinese date parses", d["iso"] == "2023-12-31")
    d = parse_date("2023-13-01")
    check("date: invalid month rejected, not guessed", d["iso"] is None)
    rel = relevant_date({"source_type": "patent",
                         "priority_dates": ["2022-03-01"],
                         "publication_date": "2024-04-04"})
    check("date: patent relevant date is earliest priority",
          rel["iso"] == "2022-03-01" and "priority" in rel["field"])
    rel = relevant_date({"source_type": "paper", "online_date": "2023-02-10",
                         "issue_date": "2024-01-15"})
    check("date: paper relevant date is online-first",
          rel["iso"] == "2023-02-10" and rel["field"] == "online_first_date")

    els = split_claim_elements(
        "A patch, comprising: a flexible substrate; dry electrodes; "
        "wherein the patch does not comprise a rigid housing.")
    check("claim: split into 3 elements", len(els) == 3, str(els))
    check("claim: negative element expects absent, keywords are the object only",
          els[2]["expect"] == "absent" and "patch" not in els[2]["keywords"]
          and "rigid" in els[2]["keywords"], str(els[2]))

    el = {"id": "E1", "keywords": ["patch", "signal"], "expect": "present",
          "core": True, "text": "x"}
    m = match_element(el, {"title": "Method for dispatching data",
                           "abstract": "Signaling channels route packets."})
    check("match: patch/signaling substrings do not fire",
          m["polarity"] == "absent" and m["naive_only"] is True, str(m))
    m = match_element(el, {"abstract": "The skin patch transmits a signal."})
    check("match: whole-word patch/signal present",
          m["polarity"] == "present" and m["satisfied"] is True)
    m = match_element(el, {"abstract": "A device without a patch is shown."})
    check("match: pre-posed negation detected",
          m["polarity"] == "negated" and m["satisfied"] is False)
    m = match_element(el, {"abstract": "The patch was not used in this study."})
    check("match: post-posed negation detected", m["polarity"] == "negated")

    el_zh = {"id": "E2", "keywords": ["心电", "刚性", "外壳"],
             "expect": "present", "core": True, "text": "x"}
    m = match_element(el_zh, {"abstract": "一种非侵入式心电贴片，不含刚性外壳。"})
    check("match: 非侵入式 does not negate 心电 (present wins)",
          m["polarity"] == "present", str(m))
    el_neg = {"id": "E5", "keywords": ["刚性", "外壳"], "expect": "absent",
              "core": True, "text": "x"}
    m = match_element(el_neg, {"abstract": "贴片不含刚性外壳。"})
    check("match: 不含刚性外壳 satisfies expect=absent element",
          m["polarity"] == "negated" and m["satisfied"] is True)
    m = match_element(el_neg, {"abstract": "监测仪装在刚性外壳内。"})
    check("match: positive rigid housing violates expect=absent element",
          m["polarity"] == "present" and m["satisfied"] is False)

    moji = "心电贴片".encode("utf-8").decode("latin-1")
    check("mojibake: UTF-8 mojibake detected",
          mojibake_report(moji)["damaged"] is True)
    check("mojibake: clean Chinese not flagged",
          mojibake_report("柔性可穿戴心电贴片")["damaged"] is False)
    check("doi: resolver + case canonicalized",
          canonical_doi("https://doi.org/10.0000/ECG.2023.001")
          == "10.0000/ecg.2023.001")

    diff = compare_claim_versions([
        {"label": "v1", "locator": "A1",
         "claim_text": "A patch, comprising: a flexible substrate; dry electrodes."},
        {"label": "v2", "locator": "register",
         "claim_text": "A patch, comprising: a flexible substrate; dry electrodes; a temperature sensor."}])
    check("claim versions: added element detected as added",
          len(diff["diffs"][0]["added_elements"]) == 1
          and "temperature" in diff["diffs"][0]["added_elements"][0],
          json.dumps(diff, ensure_ascii=False))


# ---------------------------------------------------------------- pipeline

def pipeline_checks(tmp):
    out = Path(tmp) / "out"
    proc = run_cli(["run", "--case", str(ROOT / "sample/case.json"),
                    "--records", str(ROOT / "sample/records.json"),
                    "--out-dir", str(out)])
    check("pipeline: run exits 0", proc.returncode == 0, proc.stderr[-400:])
    check("pipeline: SELF_CHECK PASS printed", "SELF_CHECK: PASS" in proc.stdout)
    r = json.loads((out / "result.json").read_text(encoding="utf-8"))
    flow = r["flow_counts"]
    check("flow: 18 = 1 unprocessable + 2 duplicates + 15 screened",
          (flow["identified"], flow["unprocessable"],
           flow["duplicates_merged"], flow["screened"]) == (18, 1, 2, 15),
          json.dumps(flow))
    check("flow: 10 included / 5 excluded",
          (flow["included"], flow["excluded"]) == (10, 5))
    check("flow: exclusion reasons sum to excluded",
          sum(flow["exclusion_reasons"].values()) == 5)
    check("contract: case_id carried", r["case_id"] == "sample-patent-ecg-001")
    check("contract: 自由实施结论 honestly null -> partial",
          r["自由实施结论"] is None and r["status"] == "partial"
          and r["unfilled_contract_fields"] == ["自由实施结论"])
    check("contract: Chinese contract fields filled via aliases",
          r["检索结果"] and r["同族关系"] and r["法律状态"]
          and r["权利要求分析"])

    ranked = {x["record_id"]: x for x in r["ranked_candidates"]}
    excluded = {x["record_id"]: x for x in r["excluded_records"]}
    check("verdicts: included set exact",
          set(ranked) == {"S01", "S02", "S03", "S04", "S05", "S08",
                          "S09", "S11", "S13", "T01"}, str(sorted(ranked)))
    check("verdicts: S06/T02 substring_only_match",
          excluded["S06"]["reason"] == "substring_only_match"
          and excluded["T02"]["reason"] == "substring_only_match")
    check("verdicts: S07 negated_core_element",
          excluded["S07"]["reason"] == "negated_core_element")
    check("verdicts: S12 after_cutoff by priority date",
          excluded["S12"]["reason"] == "after_cutoff"
          and excluded["S12"]["relevant_date"]["iso"] == "2024-06-01")
    check("verdicts: T03 margin-band provisional exclude",
          excluded["T03"]["reason"] == "margin_band_provisional"
          and excluded["T03"]["provisional"] is True)
    check("verdicts: S13 included via 2022 priority despite 2024 publication",
          ranked["S13"]["relevant_date"]["iso"] == "2022-03-01"
          and "priority" in ranked["S13"]["relevant_date"]["field"])
    check("verdicts: T01 included via 2023 online date despite 2024 issue",
          ranked["T01"]["relevant_date"]["iso"] == "2023-02-10")
    check("ranking: seed S01 ranks first, core tier",
          r["ranked_candidates"][0]["record_id"] == "S01"
          and ranked["S01"]["tier"] == "core")
    check("ranking: S03 provisional (OCR boundary), rigid-housing text not attributed",
          ranked["S03"]["provisional"] is True
          and "E5" in ranked["S03"]["elements_satisfied"]
          and not ranked["S03"]["elements_negated"])
    check("ranking: S09 provisional + encoding damaged, core tier withheld",
          ranked["S09"]["provisional"] is True
          and ranked["S09"]["tier"] != "core")
    cards = {c["record_id"]: c for c in r["evidence_records"]}
    check("cards: S09 encoding_damaged flagged",
          cards["S09"]["card"]["encoding_damaged"] is True)
    check("cards: S08 Chinese record satisfies all elements incl. E5",
          cards["S08"]["card"]["coverage"] >= 0.8
          and not cards["S08"]["card"]["negated_core_elements"])
    check("cards: S07 negated core elements named",
          bool(cards["S07"]["card"]["negated_core_elements"]))

    clusters = [c for c in r["family_clusters"] if len(c["members"]) > 1]
    check("graph: one extended cluster S01-S05",
          len(clusters) == 1
          and clusters[0]["members"] == ["S01", "S02", "S03", "S04", "S05"])
    check("graph: simple-family subset is S01-S04 (S05 CIP excluded)",
          clusters[0]["simple_family_subsets"][0]["members"]
          == ["S01", "S02", "S03", "S04"])
    etypes = {(e["from"], e["to"], e["type"]) for e in r["priority_graph"]["edges"]}
    check("graph: pct_parent edge S02-S03 present",
          ("S02", "S03", "pct_parent") in etypes)
    check("graph: continuation edge S01-S05 present",
          ("S01", "S05", "continuation") in etypes)
    check("graph: citation edge S01-S13 present",
          ("S01", "S13", "citation") in etypes)
    check("graph: every edge carries basis provenance",
          all(e["basis"] for e in r["priority_graph"]["edges"]))
    cands = r["priority_graph"]["title_link_candidates"]
    check("graph: S01-S11 title candidate concluded not_linked",
          any(c["records"] == ["S01", "S11"] for c in cands))

    tls = {t["record_id"]: t for t in r["legal_status"]}
    check("status: S01 granted from register, aggregator conflict kept",
          tls["S01"]["as_of_status"] == "granted"
          and tls["S01"]["confidence"] == "register"
          and len(tls["S01"]["conflicts"]) == 1)
    check("status: S02 granted via 2024 annuity over aggregator lapsed",
          tls["S02"]["as_of_status"] == "granted"
          and len(tls["S02"]["conflicts"]) == 1)
    check("status: S03/S09/S11 unknown, never inferred",
          tls["S03"]["as_of_status"] == "unknown"
          and tls["S09"]["as_of_status"] == "unknown"
          and tls["S11"]["as_of_status"] == "unknown")
    check("status: S04 granted, S05 pending",
          tls["S04"]["as_of_status"] == "granted"
          and tls["S05"]["as_of_status"] == "pending")

    ca = r["claim_analysis"][0]
    check("claim versions: S04 v2 adds temperature-sensor element",
          ca["record_id"] == "S04"
          and len(ca["diffs"][0]["added_elements"]) == 1
          and "temperature" in ca["diffs"][0]["added_elements"][0])

    check("seed: CN114000001A located as S01 via publication number",
          r["seed_locations"][0]["located_record"] == "S01")
    check("seed order: naive title order buries S13 (displacement > 0)",
          ranked["S13"]["seed_displacement"] > 0)
    check("queue: every entry carries a concluded verdict",
          all(q["concluded_verdict"] in ("include", "exclude", "not_linked")
              for q in r["uncertainty_queue"]))
    check("queue: S03 OCR + S09 damage + T03 provisional present",
          {"S03", "S09", "T03"} <= {q["record_id"] for q in r["uncertainty_queue"]})

    proc = run_cli(["verify", str(out / "result.json")])
    check("verify: PASS on honest result", "VERIFY: PASS" in proc.stdout,
          proc.stdout + proc.stderr)

    # determinism
    out2 = Path(tmp) / "out2"
    run_cli(["run", "--case", str(ROOT / "sample/case.json"),
             "--records", str(ROOT / "sample/records.json"),
             "--out-dir", str(out2)])
    same = all((out / f).read_bytes() == (out2 / f).read_bytes()
               for f in ("result.json", "ranked_candidates.json",
                         "priority_graph.json", "search_report.md"))
    check("determinism: rerun byte-identical", same)

    # tamper detection
    tampered = json.loads((out / "result.json").read_text(encoding="utf-8"))
    tampered["flow_counts"]["included"] = 99
    tpath = Path(tmp) / "tampered.json"
    tpath.write_text(json.dumps(tampered), encoding="utf-8")
    proc = run_cli(["verify", str(tpath)])
    check("verify: tampered counts FAIL", "VERIFY: FAIL" in proc.stdout)


def platform_checks(tmp):
    """Platform layout: /input-style dir, foreign cwd, --auto then
    one-flat-file correction then build."""
    inp = Path(tmp) / "input"
    work = Path(tmp) / "work"
    out = Path(tmp) / "pout"
    inp.mkdir(parents=True)
    shutil.copy(ROOT / "sample/case.json", inp / "case.json")
    shutil.copy(ROOT / "sample/records.json", inp / "records.json")
    shutil.copy(ROOT / "sample/wo_merged_ocr.txt", inp / "wo_merged_ocr.txt")
    (inp / "task.md").write_text(
        "对柔性可穿戴心电贴片做技术查新。种子专利 CN114000001A。"
        "截止 2023-12-31。截至 2024-06-01 核验法律状态。\n",
        encoding="utf-8")
    foreign = Path(tmp) / "foreign"
    foreign.mkdir()
    proc = run_cli(["--auto", "--input-dir", str(inp),
                    "--work-dir", str(work), "--out-dir", str(out)],
                   cwd=str(foreign))
    check("platform: --auto from foreign cwd exits 0",
          proc.returncode == 0, proc.stderr[-400:])
    check("platform: --auto prints MISSING + SELF_CHECK",
          "MISSING:" in proc.stdout and "SELF_CHECK: PASS" in proc.stdout)
    r = json.loads((out / "result.json").read_text(encoding="utf-8"))
    check("platform: task.md cutoff transcribed (S12 still excluded)",
          any(x["record_id"] == "S12" for x in r["excluded_records"]))
    check("platform: review_flat.json prefilled, strategy.json drafted",
          (work / "review_flat.json").exists()
          and (work / "strategy.json").exists())

    # one-flat-file correction: flip T03 in + tighten threshold via
    # __strategy__; hand-edit strategy.json to prove it is ignored
    flat = json.loads((work / "review_flat.json").read_text(encoding="utf-8"))
    flat["T03"] = "include"
    flat["__strategy__"] = {"coverage_threshold": 0.45}
    (work / "review_flat.json").write_text(
        json.dumps(flat, ensure_ascii=False), encoding="utf-8")
    strat = json.loads((work / "strategy.json").read_text(encoding="utf-8"))
    strat["coverage_threshold"] = 0.99
    (work / "strategy.json").write_text(json.dumps(strat), encoding="utf-8")
    proc = run_cli(["build", "--input-dir", str(inp),
                    "--work-dir", str(work), "--out-dir", str(out)],
                   cwd=str(foreign))
    check("platform: build exits 0 + prints STRATEGY_OVERRIDE",
          proc.returncode == 0 and "STRATEGY_OVERRIDE" in proc.stdout,
          proc.stdout + proc.stderr[-300:])
    r2 = json.loads((out / "result.json").read_text(encoding="utf-8"))
    check("flat file: T03 flipped to include with audit trail",
          any(x["record_id"] == "T03" for x in r2["ranked_candidates"])
          and any(a["record_id"] == "T03" and a["action"] == "flipped"
                  for a in r2["flip_audit"]))
    check("flat file: __strategy__ threshold applied + audited, "
          "hand-edited strategy.json ignored",
          r2["strategy"]["coverage_threshold"] == 0.45
          and any(a["field"] == "coverage_threshold"
                  and a["action"] == "applied"
                  for a in r2["strategy_override_audit"]))
    proc = run_cli(["verify", str(out / "result.json")])
    check("platform: verify PASS after build", "VERIFY: PASS" in proc.stdout)


def fallback_checks(tmp):
    inp = Path(tmp) / "empty_input"
    inp.mkdir(parents=True)
    (inp / "case.json").write_text(json.dumps(
        {"case_id": "empty-001", "output_contract": ["检索结果", "状态说明"]}),
        encoding="utf-8")
    out = Path(tmp) / "empty_out"
    proc = run_cli(["--auto", "--input-dir", str(inp),
                    "--work-dir", str(Path(tmp) / "empty_work"),
                    "--out-dir", str(out)])
    r = json.loads((out / "result.json").read_text(encoding="utf-8"))
    check("fallback: empty input still writes reconciled result",
          proc.returncode == 0 and r["flow_counts"]["identified"] == 0
          and r["case_id"] == "empty-001")
    proc = run_cli(["verify", str(out / "result.json")])
    check("fallback: empty result verifies", "VERIFY: PASS" in proc.stdout)


def main():
    unit_checks()
    with tempfile.TemporaryDirectory() as tmp:
        pipeline_checks(tmp)
        platform_checks(tmp)
        fallback_checks(tmp)
    passed = sum(1 for _, ok, _ in RESULTS if ok)
    print(f"\n{passed}/{len(RESULTS)} checks PASS")
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
