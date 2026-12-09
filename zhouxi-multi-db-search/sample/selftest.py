#!/usr/bin/env python3
"""Self-test for the zhouxi multi-database federation skill (sample data).

Planted truth: 14 records in 4 source shapes (Crossref JSON, OpenAlex
JSON, arXiv JSONL, WoS-style RIS) -> 11 distinct works. Traps: DOI case/
prefix duplicate, preprint/published version pair, same-title different-
author distinct work, retracted record, lead vs lead-free exclusion
polarity, negated facet ("without perovskite"), instability substring
trap, UTF-8 mojibake title, online-first vs issue-year conflict,
out-of-window year, off-topic LED paper.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)
sys.path.insert(0, SKILL)
import elect
import fedgraph

CHECKS = []


def check(name, cond, detail=""):
    CHECKS.append((name, bool(cond), detail))
    print("%s %s %s" % ("PASS" if cond else "FAIL", name, detail))


def run_cli(args, cwd=None):
    return subprocess.run([sys.executable, os.path.join(SKILL, "fedsearch.py")] + args,
                          capture_output=True, text=True, cwd=cwd)


def main():
    # ---- unit: capture-recapture math
    check("chapman 4x5 overlap2 = 9.0", elect.chapman(4, 5, 2) == 9.0,
          str(elect.chapman(4, 5, 2)))
    check("chapman zero overlap undefined", elect.chapman(4, 5, 0) is None)
    check("chao f1=8 f2=3 s=11 -> 21.67",
          abs(elect.chao_lower_bound({1: 8, 2: 3}) - 21.6667) < 0.01,
          "%.2f" % elect.chao_lower_bound({1: 8, 2: 3}))
    # ---- unit: polarity / substring guards
    ev = elect.find_term_evidence("Lead-free perovskite cells", "lead")
    check("lead-free negates lead", ev and ev[0]["polarity"] == "negated", str(ev))
    ev = elect.find_term_evidence("Lead halide perovskite", "lead")
    check("lead halide positive", ev and ev[0]["polarity"] == "positive", str(ev))
    ev = elect.find_term_evidence("instability mechanisms", "stability")
    check("stability does not fire inside instability", ev == [], str(ev))
    ev = elect.find_term_evidence("cells without perovskite absorbers", "perovskite")
    check("without-perovskite negated", ev and ev[0]["polarity"] == "negated", str(ev))
    # ---- unit: mojibake repair
    fixed, rep = fedgraph.repair_mojibake("Ã©tude of damp-heat ageing")
    check("mojibake repaired", rep and "étude" in fixed, fixed)
    # ---- integration: --auto on sample input
    tmp = tempfile.mkdtemp(prefix="zx_mdb_")
    inp, work, out = (os.path.join(tmp, d) for d in ("input", "work", "output"))
    os.makedirs(inp)
    for f in os.listdir(HERE):
        if f != "selftest.py":
            shutil.copy(os.path.join(HERE, f), os.path.join(inp, f))
    r = run_cli(["--auto", "--input-dir", inp, "--work-dir", work, "--out-dir", out])
    check("--auto exit 0", r.returncode == 0, r.stdout[-400:] + r.stderr[-400:])
    check("SELF_CHECK PASS printed", "SELF_CHECK: PASS" in r.stdout, r.stdout[-300:])
    result = json.load(open(os.path.join(out, "result.json"), encoding="utf-8"))
    check("case_id correct", result["case_id"] == "SAMPLE-ZX-MDB-01", result["case_id"])
    flow = result["flow_counts"]
    check("14 records ingested", flow["records_ingested"] == 14, str(flow))
    check("11 distinct works", flow["distinct_works_after_federation"] == 11, str(flow))
    check("3 duplicates removed", flow["duplicates_removed"] == 3, str(flow))
    check("5 relevant / 6 not_relevant", flow["relevant"] == 5 and flow["not_relevant"] == 6, str(flow))
    check("mystery contract field honestly null",
          result.get("mystery_field_xyz") is None and
          any(u["field"] == "mystery_field_xyz" for u in result["unfilled_contract_fields"]))
    check("Chinese contract alias filled", isinstance(result.get("检索策略"), dict))
    merged = json.load(open(os.path.join(out, "merged_records.json"), encoding="utf-8"))
    by_title = {}
    for m in merged:
        by_title.setdefault(m["title"], []).append(m)
    encap = by_title.get("Encapsulation strategies for stable perovskite solar cells", [])
    check("same-title different-author kept as 2 works", len(encap) == 2,
          "found %d" % len(encap))
    audit = json.load(open(os.path.join(out, "dedup_audit.json"), encoding="utf-8"))
    check("author veto recorded", any("different first authors" in v["veto"]
                                      for v in audit["vetoes"]), str(audit["vetoes"])[:200])
    vp = [m for m in merged if len(m["distinct_dois"]) > 1]
    check("one version-pair cluster (preprint+published)", len(vp) == 1,
          str([m["cluster_id"] for m in vp]))
    if vp:
        m = vp[0]
        check("version pair elects published year 2024", m["year"] == 2024, str(m["year"]))
        check("version pair elects published DOI", m["doi"] == "10.1000/psc.2024.002", str(m["doi"]))
        check("version pair keeps arXiv id", m["arxiv_id"] == "2305.00001", str(m["arxiv_id"]))
        check("year conflict listed with dissent",
              any(c["value"] == 2023 for c in m["conflicts"].get("year", [])))
    retracted = [m for m in merged if m["retracted"]]
    check("retracted work flagged and not_relevant",
          len(retracted) == 1 and retracted[0]["screening"]["verdict"] == "not_relevant")
    lead_paper = [m for m in merged if (m["title"] or "").startswith("Lead halide")]
    check("lead paper excluded by positive lead evidence",
          lead_paper and lead_paper[0]["screening"]["verdict"] == "not_relevant" and
          lead_paper[0]["screening"]["exclusion_evidence"])
    check("lead-free retracted paper NOT excluded via lead",
          retracted and not retracted[0]["screening"]["exclusion_evidence"])
    neg = [m for m in merged if "without perovskite" in (m["title"] or "")]
    check("negated-facet work not_relevant with negation reason",
          neg and neg[0]["screening"]["verdict"] == "not_relevant" and
          any("negated" in x for x in neg[0]["screening"]["reasons"]))
    moj = [m for m in merged if m["encoding_damage_members"]]
    check("mojibake work relevant but low confidence",
          len(moj) == 1 and moj[0]["screening"]["verdict"] == "relevant" and
          moj[0]["screening"]["confidence"] == "low", str([m["cluster_id"] for m in moj]))
    old = [m for m in merged if (m["title"] or "").startswith("Early perovskite")]
    check("out-of-window work excluded; year conflict 2012 vs 2013 listed",
          old and old[0]["screening"]["verdict"] == "not_relevant" and
          old[0]["year"] == 2012 and
          any(c["value"] == 2013 for c in old[0]["conflicts"].get("year", [])))
    cov = result["coverage"]["capture_recapture"]
    check("chao estimate 21.7, missed ~10.7",
          abs(cov["chao_lower_bound"] - 21.7) < 0.05 and
          abs(cov["estimated_missed_chao"] - 10.7) < 0.05, str(cov))
    check("chapman crossref x openalex = 9.0",
          cov["pairwise_chapman"].get("crossref × openalex", {}).get("chapman_estimate") == 9.0,
          str(cov["pairwise_chapman"]))
    check("every work concluded",
          all(m["screening"]["verdict"] in ("relevant", "not_relevant") for m in merged))
    check("ranking has 5 entries", len(result["ranking"]) == 5, str(len(result["ranking"])))
    check("MISSING line printed", "MISSING:" in r.stdout)
    # ---- verify + tamper detection
    rv = run_cli(["verify", os.path.join(out, "result.json")])
    check("verify PASS", rv.returncode == 0, rv.stdout)
    tampered = json.load(open(os.path.join(out, "result.json"), encoding="utf-8"))
    tampered["flow_counts"]["relevant"] = 99
    tdir = os.path.join(tmp, "tamper")
    shutil.copytree(out, tdir)
    json.dump(tampered, open(os.path.join(tdir, "result.json"), "w"), ensure_ascii=False)
    rv2 = run_cli(["verify", os.path.join(tdir, "result.json")])
    check("verify catches tampered count", rv2.returncode == 1, rv2.stdout)
    # ---- determinism
    out2 = os.path.join(tmp, "output2")
    run_cli(["--auto", "--input-dir", inp, "--work-dir", os.path.join(tmp, "work2"),
             "--out-dir", out2])
    a = open(os.path.join(out, "result.json"), "rb").read()
    b = open(os.path.join(out2, "result.json"), "rb").read()
    check("rerun byte-identical", a == b)
    # ---- flat-file adjudication: flip instability work, split version pair test
    inst = [m for m in merged if "instability" in (m["title"] or "")]
    check("instability work initially not_relevant (substring trap held)",
          inst and inst[0]["screening"]["verdict"] == "not_relevant")
    flat_path = os.path.join(work, "adjudicate_flat.json")
    flat = json.load(open(flat_path, encoding="utf-8"))
    flat[inst[0]["cluster_id"]] = {"verdict": "relevant"}
    flat["__plan__"] = {"facet_keywords_add": {"property": ["instability"]}}
    json.dump(flat, open(flat_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    rb = run_cli(["build", "--input-dir", inp, "--work-dir", work, "--out-dir", out])
    check("build exit 0", rb.returncode == 0, rb.stdout[-300:])
    result2 = json.load(open(os.path.join(out, "result.json"), encoding="utf-8"))
    check("after build: 6 relevant (instability now evidenced)",
          result2["flow_counts"]["relevant"] == 6, str(result2["flow_counts"]))
    check("plan override audited",
          "facet_keywords_add" in json.dumps(result2["change_records"], ensure_ascii=False))
    rv3 = run_cli(["verify", os.path.join(out, "result.json")])
    check("verify PASS after build", rv3.returncode == 0, rv3.stdout)
    # ---- partial fallback: empty input
    ein = os.path.join(tmp, "empty_in")
    os.makedirs(ein)
    json.dump({"case_id": "EMPTY-01", "output_contract": ["candidate_records", "status"]},
              open(os.path.join(ein, "case.json"), "w"))
    re_ = run_cli(["--auto", "--input-dir", ein, "--work-dir", os.path.join(tmp, "ew"),
                   "--out-dir", os.path.join(tmp, "eo")])
    eres = json.load(open(os.path.join(tmp, "eo", "result.json"), encoding="utf-8"))
    check("empty input -> honest partial, no fabricated records",
          eres["status"] == "partial" and eres["candidate_records"] == [] and
          eres["case_id"] == "EMPTY-01", str(eres.get("status")))
    # ---- platform-layout run from foreign cwd (skill installed elsewhere)
    plat = os.path.join(tmp, "platform")
    skill_dst = os.path.join(plat, "skills", "weekly-skill")
    os.makedirs(skill_dst)
    for f in ("fedsearch.py", "fedgraph.py", "elect.py"):
        shutil.copy(os.path.join(SKILL, f), os.path.join(skill_dst, f))
    rp = subprocess.run([sys.executable, os.path.join(skill_dst, "fedsearch.py"),
                         "--auto", "--input-dir", inp,
                         "--work-dir", os.path.join(plat, "work"),
                         "--out-dir", os.path.join(plat, "output")],
                        capture_output=True, text=True, cwd="/")
    check("platform-layout run from foreign cwd PASS",
          rp.returncode == 0 and "SELF_CHECK: PASS" in rp.stdout, rp.stdout[-300:])
    failed = [c for c in CHECKS if not c[1]]
    print("\n%d/%d checks PASS" % (len(CHECKS) - len(failed), len(CHECKS)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
