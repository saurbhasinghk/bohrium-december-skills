#!/usr/bin/env python3
"""Truth suite for zhouxi-auto-classification (v5). Run: python3 sample/selftest.py

Layers: the v1 sample checks, one regression per retained defect fix
(each defect was reproduced on v1 code with an adversarial probe before
the fix was kept), and v5-specific checks pinning the v1 output surface:
sample conclusions/scores/filenames/targets equal the v1 baseline table
exactly, and the reverted v2-v4 layers (plural phrase variants, surname
heuristics, synonym annotation, confidence/naming/dedup increment fields)
stay absent.
"""
import json, re, shutil, subprocess, sys, tempfile, unicodedata, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "prototype_filer.py"
fails = []
def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (f" — {detail}" if detail and not cond else ""))
    if not cond: fails.append(name)

def run(*args):
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True)

def _norm(s):
    s = unicodedata.normalize("NFKC", str(s or "")).casefold()
    s = re.sub(r"[^\w\u4e00-\u9fff]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()

tmp = Path(tempfile.mkdtemp(prefix="zac-selftest-"))
work, out = tmp / "work", tmp / "out"
r = run("init", "--case", str(ROOT / "sample/case.json"), "--input-dir", str(ROOT / "sample/input"),
        "--work-dir", str(work), "--output-dir", str(out))
check("init exit 0", r.returncode == 0, r.stderr[-500:])
check("init prints MISSING", "MISSING:" in r.stdout)
cls = json.loads((out / "classification.json").read_text())
rec = {r_["path"]: r_ for r_ in cls["records"]}
def prim(p): return rec[p]["classification"]["primary"]
def concl(p): return rec[p]["classification"]["conclusion"]
check("12 items inventoried (2 sidecars excluded)", len(cls["records"]) == 12, str(len(cls["records"])))
check("marine sonar -> marine-robotics", prim("inbox/marine_sonar.txt") == "marine-robotics")
check("battery cathode -> battery-materials", prim("inbox/battery_cathode.txt") == "battery-materials")
check("nutrition trial -> clinical-nutrition", prim("inbox/nutrition_trial.txt") == "clinical-nutrition")
check("negation: not-battery glider -> marine-robotics, battery vetoed",
      prim("inbox/not_battery.txt") == "marine-robotics" and
      next(s for s in rec["inbox/not_battery.txt"]["scores"] if s["category"] == "battery-materials")["vetoed"])
check("substring trap: particle -> marine-ecology", prim("inbox/particle_trap.txt") == "marine-ecology")
check("cross-class: battery+marine both labels",
      set(rec["inbox/cross_battery_marine.txt"]["classification"]["labels"]) == {"battery-materials", "marine-robotics"})
check("year provenance: published 2023 beats reprint 2025",
      rec["inbox/year_trap.txt"]["year"] == 2023 and rec["inbox/year_trap.txt"]["year_source"] == "year_event:published")
check("missing metadata degrades honestly (no invented author/year)",
      "unknown-author-unknown-year" in rec["inbox/no_meta.txt"]["placement"]["filename"])
check("encoding damage (UTF-8 mojibake) flagged, still classified",
      "encoding_damaged" in (rec["inbox/broken_encoding.txt"]["extraction_note"] or "") and prim("inbox/broken_encoding.txt") == "marine-ecology")
check("shipped broken_encoding sample is valid UTF-8 (Harbor-safe)",
      bool((ROOT / "sample/input/inbox/broken_encoding.txt").read_bytes().decode("utf-8")))
check("textless scan -> final rejected conclusion (no pending bucket)",
      concl("scans/scan_marine.txt") == "rejected_insufficient_evidence")
check("every item has a final conclusion",
      all(r_["classification"]["conclusion"] in ("classified", "classified_low_confidence", "rejected_insufficient_evidence") for r_ in cls["records"]))
plan = json.loads((out / "placement_plan.json").read_text())
roles = plan["clusters"][0]["roles"] if plan["clusters"] else {}
check("version cluster: copy=exact_duplicate, preprint=preprint_version, original=canonical",
      roles.get(rec["downloads/marine_copy.txt"]["id"]) == "exact_duplicate" and
      roles.get(rec["inbox/marine_preprint.txt"]["id"]) == "preprint_version" and
      roles.get(rec["inbox/marine_sonar.txt"]["id"]) == "canonical")
check("admin-note/hash conflict reported once, on the copy",
      len([c for c in plan["conflicts"] if c["kind"] == "admin_note_claims_revision_but_hash_identical"]) == 1)
targets = [r_["placement"]["target_path"] for r_ in cls["records"] if r_["placement"]["target_path"]]
check("placement targets unique", len(targets) == len(set(t.casefold() for t in targets)))
check("placement hierarchy L1/L2/doc_type/year",
      rec["inbox/battery_cathode.txt"]["placement"]["target_path"].startswith("library/Battery-Materials/cathode/journal-article/2024/"))
sr = json.loads((out / "search_results.json").read_text())
check("search: sonar question answered, quantum gravity honest no-hit",
      sr[0]["status"] == "answered" and sr[2]["status"] == "no_hit_in_library")
res = json.loads((out / "result.json").read_text())
check("contract: only planted unfillable field null",
      res["unfilled_contract_fields"] == ["journal_submission_id"], str(res["unfilled_contract_fields"]))
check("status partial with reasons", res["status"] == "partial" and bool(res["missing"]))

# ---------------------------------------------------------- v5 baseline diff
# The v1 baseline below was produced by running the v1 code (GitHub commit
# ae3db42) on this shipped sample. v5 must reproduce every conclusion,
# score, margin, label set, filename, target path, search outcome and
# MISSING line exactly; the only permitted sample differences are the
# retained tag generation and the anchor verified flag (checked below).
v1_baseline = {
    "downloads/marine_copy.txt": ("classified", "marine-robotics", "high", 0.8663, 0.9484, ["marine-robotics"], "library/_archive/duplicates/VC1/li-2023-Autonomous-Underwater-Vehicle-Sonar-Mapping-of-Seabed-Terrain.txt"),
    "inbox/battery_cathode.txt": ("classified", "battery-materials", "high", 0.8095, 0.8131, ["battery-materials"], "library/Battery-Materials/cathode/journal-article/2024/zhang-2024-Nickel-Rich-Cathode-Materials-for-Lithium-Ion-Batteries.txt"),
    "inbox/broken_encoding.txt": ("classified", "marine-ecology", "high", 0.5083, 0.6369, ["marine-ecology"], "library/Marine-Ecology/coastal-wetlands/journal-article/2020/he-2020-Ocean-Survey-of-Coastal-Wetlands.txt"),
    "inbox/cross_battery_marine.txt": ("classified", "battery-materials", "high", 0.2076, 0.7253, ["battery-materials", "marine-robotics"], "library/Battery-Materials/cathode/journal-article/2024/liu-2024-Lithium-Ion-Battery-Packs-for-Autonomous-Underwater-Vehicles.txt"),
    "inbox/marine_preprint.txt": ("classified", "marine-robotics", "high", 0.7802, 0.8584, ["marine-robotics"], "library/_archive/versions/VC1/li-2022-Autonomous-Underwater-Vehicle-Sonar-Mapping-of-Seabed-Terrain.txt"),
    "inbox/marine_sonar.txt": ("classified", "marine-robotics", "high", 0.8663, 0.9484, ["marine-robotics"], "library/Marine-Robotics/autonomous-underwater-vehicle/journal-article/2023/li-2023-Autonomous-Underwater-Vehicle-Sonar-Mapping-of-Seabed-Terrain.txt"),
    "inbox/no_meta.txt": ("classified", "marine-robotics", "high", 0.4408, 0.5078, ["marine-robotics"], "library/Marine-Robotics/autonomous-underwater-vehicle/journal-article/unknown-year/unknown-author-unknown-year-Sonar-bathymetry-survey-notes.txt"),
    "inbox/not_battery.txt": ("classified", "marine-robotics", "high", 0.4247, 0.486, ["marine-robotics"], "library/Marine-Robotics/underwater-glider/journal-article/2023/li-2023-Underwater-Glider-Propulsion-Without-Batteries-Buoyancy-Driven-Ocean.txt"),
    "inbox/nutrition_trial.txt": ("classified", "clinical-nutrition", "high", 1.0951, 1.1043, ["clinical-nutrition"], "library/Clinical-Nutrition/diet/journal-article/2022/wang-2022-Mediterranean-Diet-and-Glycemic-Control-in-Adults-with.txt"),
    "inbox/particle_trap.txt": ("classified", "marine-ecology", "high", 0.8925, 0.9347, ["marine-ecology"], "library/Marine-Ecology/ocean-currents/journal-article/2021/chen-2021-Particle-Tracking-in-Turbulent-Ocean-Currents-for-Larval.txt"),
    "inbox/year_trap.txt": ("classified", "battery-materials", "high", 0.6628, 0.6679, ["battery-materials"], "library/Battery-Materials/cathode/journal-article/2023/zhao-2023-Cathode-Coating-Strategies-for-High-Voltage-Batteries.txt"),
    "scans/scan_marine.txt": ("rejected_insufficient_evidence", None, "none", None, None, [], None),
}
_base_ok = True
for p_, (cc, pp, cf, mg, ps, lb, tp) in v1_baseline.items():
    c_ = rec[p_]["classification"]
    got = (c_["conclusion"], c_["primary"], c_["confidence"], c_["margin"], c_["primary_score"], c_["labels"], rec[p_]["placement"]["target_path"])
    if got != (cc, pp, cf, mg, ps, lb, tp):
        _base_ok = False; print("  baseline mismatch", p_, got)
check("v5: sample conclusions/scores/margins/labels/targets equal v1 baseline exactly", _base_ok)
check("v5: MISSING list equals v1 baseline (4 lines, same wording)",
      res["missing"] == ["item-012: rejected_insufficient_evidence (supply extractable text or metadata for this item)",
                          "conflict item-001: admin_note_claims_revision_but_hash_identical — note contradicts hash; treated as exact duplicate, conflict reported not resolved by preference",
                          "search no-hit: Which items discuss quantum gravity?",
                          "contract field unfilled: journal_submission_id"])
check("v5: search outcomes equal v1 baseline (statuses and hit order)",
      [(s["status"], [h["item"] for h in s["hits"]]) for s in sr] ==
      [("answered", ["item-005", "item-004", "item-001", "item-006", "item-007"]),
       ("answered", ["item-004", "item-002", "item-011", "item-008"]),
       ("no_hit_in_library", [])])

# ------------------------------------------------- v5 output-surface pins
check("v5: no reverted increment fields (boundary/confidence/naming/synonym/missing-fields)",
      all("boundary_note" not in r_["classification"] and "confidence_basis" not in r_["classification"]
          and "naming_basis" not in r_["placement"] and "filename_year_candidate" not in r_
          and all("synonym_support_phrases" not in s for s in r_["scores"]) for r_ in cls["records"])
      and "scoring_note" not in res["summary"])
check("v5: result scores are the v1 subset; clusters carry no dedup-evidence fields",
      all(set(s.keys()) == {"category", "score", "centroid_cosine", "negative_cosine", "vetoed", "support_phrases"}
          for c in res["classification"] for s in c["scores"])
      and all("canonical_basis" not in cl and "dedup_summary" not in cl
              and all(set(l.keys()) == {"a", "b", "basis"} for l in cl["links"]) for cl in plan["clusters"]))
case_md = json.loads((ROOT / "sample/case.json").read_text())
case_md["output_contract"] = ["case_id", "metadata", "placement_plan"]; case_md["case_id"] = "v5-metadata-surface"
cmd = tmp / "case_md.json"; cmd.write_text(json.dumps(case_md))
run("init", "--case", str(cmd), "--input-dir", str(ROOT / "sample/input"), "--work-dir", str(tmp / "v5md_work"), "--output-dir", str(tmp / "v5md_out"))
res_md = json.loads((tmp / "v5md_out/result.json").read_text())
check("v5: metadata entries carry no missing_fields/filename_year_candidate; placement_plan carries rollback hashes",
      all("missing_fields" not in m and "filename_year_candidate" not in m for m in res_md["metadata"])
      and all(m.get("sha256_before") and "inverse" in m for m in res_md["placement_plan"]))
check("v5: taxonomy categories carry tag_vocabulary but no expansion-seed field",
      all("tag_vocabulary" in c and "prototype_expansion_seeds" not in c for c in res["taxonomy_tree"]["categories"]))
def _score_arithmetic_ok(s):
    expect = (s["centroid_cosine"] - 0.5 * s["negative_cosine"]
              + (0.03 * min(len(s["support_phrases"]), 4) if s["support_phrases"] else 0)
              - (0.05 if s["negated_support_phrases"] and not s["support_phrases"] else 0))
    return abs(round(expect, 4) - s["score"]) < 0.0011
check("v5: every score equals cosine - 0.5*negative + direct-support bonus (v1 arithmetic)",
      all(_score_arithmetic_ok(s) for r_ in cls["records"] for s in r_["scores"]))
_anchors_ok = True
for r_ in cls["records"]:
    _src = (ROOT / "sample/input" / r_["path"]).read_text(encoding="utf-8", errors="ignore")
    _hay = _norm(_src).replace(" ", "")
    for a in r_["evidence_anchors"]:
        if a.get("verified") is not True or _norm(a["quote"]).replace(" ", "") not in _hay:
            _anchors_ok = False
check("v5: every evidence anchor carries verified=true and its quote occurs verbatim in source", _anchors_ok)
_tags_ok = True
for r_ in cls["records"]:
    _src = (ROOT / "sample/input" / r_["path"]).read_text(encoding="utf-8", errors="ignore")
    _hay = _norm(_src).replace(" ", "")
    for t in r_.get("tags") or []:
        if t["source"] not in ("keywords_field", "matched_inclusion_phrase"):
            _tags_ok = False
        if _norm(t["quote"]).replace(" ", "") not in _hay:
            _tags_ok = False
        if _norm(t["tag"]).replace(" ", "") not in _norm(t["quote"]).replace(" ", ""):
            # plural/stem-tolerant carrying: every tag token's stem form
            # must occur among the quote's stemmed tokens (e.g. tag
            # "lithium-ion battery" carried by "...Lithium-Ion Batteries")
            def _stem(w):
                if w.endswith("ies") and len(w) > 4: return w[:-3] + "y"
                if re.search(r"(ses|xes|zes|ches|shes)$", w) and len(w) > 4: return w[:-2]
                if w.endswith("s") and not w.endswith(("ss", "us", "is")): return w[:-1]
                return w
            _qt = {_stem(w) for w in _norm(t["quote"]).split()}
            _tt = {_stem(w) for w in _norm(t["tag"]).split()}
            if not _tt <= _qt: _tags_ok = False
check("v5: tags only from verbatim sources; each quote is verbatim and carries its tag", _tags_ok)
check("v5: every classified item carries 1-8 faceted tags; rejected item carries none",
      all(0 < len(r_["tags"]) <= 8 and all(t["facet"] in ("object", "method", "material") and t["quote"] for t in r_["tags"])
          for r_ in cls["records"] if r_["classification"]["conclusion"] == "classified")
      and rec["scans/scan_marine.txt"]["tags"] == [])

# review override through the flat decisions file
dec = json.loads((work / "decisions.json").read_text())
scan_id = rec["scans/scan_marine.txt"]["id"]
dec["items"] = [{"id": scan_id, "primary_category": "marine-robotics",
                 "rationale": "filename and folder indicate marine scan; filed by reviewer",
                 "evidence_quote": "scanned image, no text layer"}]
(work / "decisions.json").write_text(json.dumps(dec, ensure_ascii=False))
r = run("build", "--case", str(ROOT / "sample/case.json"), "--work-dir", str(work), "--output-dir", str(out))
cls2 = json.loads((out / "classification.json").read_text())
scan2 = next(r_ for r_ in cls2["records"] if r_["id"] == scan_id)
check("review override files the scan as marine-robotics", scan2["classification"]["primary"] == "marine-robotics")
r = run("verify", "--case", str(ROOT / "sample/case.json"), "--work-dir", str(work), "--output-dir", str(out))
check("verify SELF_CHECK PASS", "SELF_CHECK: PASS" in r.stdout, r.stdout)

# determinism: two clean inits are byte-identical
out2 = tmp / "out2"
run("init", "--case", str(ROOT / "sample/case.json"), "--input-dir", str(ROOT / "sample/input"),
    "--work-dir", str(tmp / "work2"), "--output-dir", str(out2))
out2b = tmp / "out2b"
run("init", "--case", str(ROOT / "sample/case.json"), "--input-dir", str(ROOT / "sample/input"),
    "--work-dir", str(tmp / "work2b"), "--output-dir", str(out2b))
check("rebuild byte-identical result.json and classification.json",
      (out2 / "result.json").read_bytes() == (out2b / "result.json").read_bytes() and
      (out2 / "classification.json").read_bytes() == (out2b / "classification.json").read_bytes())

# induced taxonomy (no supplied taxonomy)
case2 = json.loads((ROOT / "sample/case.json").read_text()); case2.pop("taxonomy")
c2p = tmp / "case2.json"; c2p.write_text(json.dumps(case2))
r = run("init", "--case", str(c2p), "--input-dir", str(ROOT / "sample/input"),
        "--work-dir", str(tmp / "work3"), "--output-dir", str(tmp / "out3"))
tree = json.loads((tmp / "out3/classification.json").read_text())["taxonomy_tree"]
check("induced taxonomy when none supplied", tree["induced"] is True and len(tree["categories"]) >= 2, r.stderr[-300:])
r = run("verify", "--case", str(c2p), "--work-dir", str(tmp / "work3"), "--output-dir", str(tmp / "out3"))
check("induced-taxonomy run verifies", "SELF_CHECK: PASS" in r.stdout, r.stdout)

# name collision: two different papers, same author/year/title slug
inp = tmp / "collide"; inp.mkdir()
body = "Title: Sonar Survey of Harbor Channels\nAuthors: Li Wei\nYear: 2023\nKeywords: sonar; seabed\nAbstract: Sonar seabed survey of harbor channels with autonomous underwater vehicle support.\n"
(inp / "a.txt").write_text(body + "First version body about sonar mapping.\n")
(inp / "b.txt").write_text(body + "Completely different body about battery cathode testing in harbor labs.\n")
r = run("init", "--case", str(ROOT / "sample/case.json"), "--input-dir", str(inp),
        "--work-dir", str(tmp / "work4"), "--output-dir", str(tmp / "out4"))
cls4 = json.loads((tmp / "out4/classification.json").read_text())
t4 = [r_["placement"]["target_path"] for r_ in cls4["records"] if r_["placement"]["target_path"]]
check("name collision resolved without overwrite (unique targets)", len(t4) == len(set(t.casefold() for t in t4)), str(t4))

# latin-1 fallback: raw invalid bytes are generated only in this temp dir
inp2 = tmp / "rawenc"; inp2.mkdir()
(inp2 / "raw_broken.txt").write_bytes(
    b"Title: Ocean Survey of Coastal Wetlands\nAuthors: He Ping\nYear: 2020\n"
    b"Abstract: Coastal wetlands survey with sonar and tide gauges. "
    b"\xff\xfe\xfd damaged bytes follow \x81\x82.\n")
r = run("init", "--case", str(ROOT / "sample/case.json"), "--input-dir", str(inp2),
        "--work-dir", str(tmp / "work5"), "--output-dir", str(tmp / "out5"))
raw5 = json.loads((tmp / "out5/classification.json").read_text())["records"][0]
check("raw invalid bytes take latin-1 fallback and are flagged encoding_damaged",
      raw5["encoding"] == "latin-1-fallback" and "encoding_damaged" in (raw5["extraction_note"] or ""),
      f"{raw5['encoding']} {raw5['extraction_note']}")
check("raw damaged file still classified marine-ecology",
      raw5["classification"]["primary"] == "marine-ecology")

# ---------------------------------------------------------------- retained-fix regressions
# Each defect below was reproduced on the v1 code first (see self-test.md
# v5 probe record); the check pins the retained fix.

# (1) review template ships primary_category=null; untouched build does not
# auto-confirm; an agent-set value always applies (grounded ->
# review_confirmed, ungrounded -> review_applied); re-init keeps edits.
inp_v2 = tmp / "v2a"; inp_v2.mkdir()
(inp_v2 / "weak.txt").write_text("Title: Harbor Notes\nAuthors: John Smith\nYear: 2021\nAbstract: General harbor observations with one sonar mention and routine channel notes about weather, tides, schedules, maintenance logs and visitor information for the marina office.\nBody: Routine harbor operations, staffing, parking, fuel dock hours and seasonal notices. A single sonar line appears in an appendix list.\n")
(inp_v2 / "strong.txt").write_text("Title: Autonomous Underwater Vehicle Sonar Mapping of Seabed Terrain\nAuthors: Li Wei\nYear: 2023\nKeywords: autonomous underwater vehicle; sonar; seabed\nAbstract: We present an autonomous underwater vehicle that uses side-scan sonar to map seabed terrain and bathymetry.\n")
w_v2, o_v2 = tmp / "v2a_work", tmp / "v2a_out"
run("init", "--case", str(ROOT / "sample/case.json"), "--input-dir", str(inp_v2), "--work-dir", str(w_v2), "--output-dir", str(o_v2))
weak = {x["path"]: x for x in json.loads((o_v2 / "classification.json").read_text())["records"]}["weak.txt"]
check("fix: weak item starts low-confidence; v1 surname rule files John Smith under john",
      weak["classification"]["conclusion"] == "classified_low_confidence" and weak["placement"]["filename"].startswith("john-2021-"))
dec_t0 = json.loads((w_v2 / "decisions.json").read_text())
check("fix: decisions template primary_category is null (current_primary is reference only)",
      all(d.get("primary_category") is None and "current_primary" in d for d in dec_t0["items"]))
run("build", "--case", str(ROOT / "sample/case.json"), "--work-dir", str(w_v2), "--output-dir", str(o_v2))
weak2 = {x["path"]: x for x in json.loads((o_v2 / "classification.json").read_text())["records"]}["weak.txt"]
check("fix: untouched build does not auto-confirm (stays low-confidence)",
      weak2["classification"]["conclusion"] == "classified_low_confidence")
dec_v2 = json.loads((w_v2 / "decisions.json").read_text())
dec_v2["items"] = [{"id": weak["id"], "primary_category": "marine-ecology", "rationale": "", "evidence_quote": ""}]
(w_v2 / "decisions.json").write_text(json.dumps(dec_v2))
run("build", "--case", str(ROOT / "sample/case.json"), "--work-dir", str(w_v2), "--output-dir", str(o_v2))
weak3 = {x["path"]: x for x in json.loads((o_v2 / "classification.json").read_text())["records"]}["weak.txt"]
check("fix: rationale-free agent override applies as review_applied (not discarded)",
      weak3["classification"]["primary"] == "marine-ecology" and weak3["classification"]["confidence"] == "review_applied")
dec_v2["items"] = [{"id": weak["id"], "primary_category": "marine-robotics",
                    "rationale": "sonar appendix line plus harbor channel notes fit marine robotics survey",
                    "evidence_quote": "sonar line in the appendix list of harbor notes"}]
(w_v2 / "decisions.json").write_text(json.dumps(dec_v2))
run("init", "--case", str(ROOT / "sample/case.json"), "--input-dir", str(inp_v2), "--work-dir", str(w_v2), "--output-dir", str(o_v2))
dec_kept = json.loads((w_v2 / "decisions.json").read_text())
check("fix: re-init preserves agent decisions edits",
      any(d.get("id") == weak["id"] and d.get("rationale") for d in dec_kept["items"]))
run("build", "--case", str(ROOT / "sample/case.json"), "--work-dir", str(w_v2), "--output-dir", str(o_v2))
weak4 = {x["path"]: x for x in json.loads((o_v2 / "classification.json").read_text())["records"]}["weak.txt"]
check("fix: grounded override (paraphrased quote) applies as review_confirmed",
      weak4["classification"]["conclusion"] == "classified" and weak4["classification"]["confidence"] == "review_confirmed")
dec_v2["items"] = [{"id": weak["id"], "decision": "reject"}]
(w_v2 / "decisions.json").write_text(json.dumps(dec_v2))
run("build", "--case", str(ROOT / "sample/case.json"), "--work-dir", str(w_v2), "--output-dir", str(o_v2))
weak5 = {x["path"]: x for x in json.loads((o_v2 / "classification.json").read_text())["records"]}["weak.txt"]
check("fix: rationale-free reject applies as rejected_by_review",
      weak5["classification"]["conclusion"] == "rejected_by_review")

# (2) misdirected input dir refuses to overwrite good outputs; output dir
# inside the input tree is refused before anything is written.
empty_v2 = tmp / "v2empty"; empty_v2.mkdir()
before_v2 = (o_v2 / "result.json").read_bytes()
r = run("init", "--case", str(ROOT / "sample/case.json"), "--input-dir", str(empty_v2), "--work-dir", str(w_v2), "--output-dir", str(o_v2))
check("fix: empty input dir refused, good outputs untouched",
      r.returncode != 0 and (o_v2 / "result.json").read_bytes() == before_v2 and (o_v2 / "library").exists())
r = run("init", "--case", str(ROOT / "sample/case.json"), "--input-dir", str(inp_v2), "--work-dir", str(tmp / "g2_work"), "--output-dir", str(inp_v2 / "out"))
check("fix: output dir inside input tree refused, nothing written",
      r.returncode != 0 and not (inp_v2 / "out/result.json").exists())

# (3) version/year precedence (year adjudication: labeled reprint year loses)
inp_de = tmp / "v2de"; inp_de.mkdir()
(inp_de / "pub.txt").write_text("Title: Cathode Coating Study\nAuthors: Zhao Lei\nYear: 2025\nPublished online: 2023-01-15\nReprint issued: 2025\nKeywords: cathode; battery\nAbstract: This is the published version of record. A preprint was posted earlier. Cathode coatings stabilize lithium-ion batteries and electrolyte oxidation.\n")
run("init", "--case", str(ROOT / "sample/case.json"), "--input-dir", str(inp_de), "--work-dir", str(tmp / "v2de_work"), "--output-dir", str(tmp / "v2de_out"))
rec_de = json.loads((tmp / "v2de_out/classification.json").read_text())["records"][0]
check("fix: published version beats preprint mention; published year beats reprint-labeled year",
      rec_de["version_kind"] == "published" and rec_de["year"] == 2023)

# (4) version self-vs-mention: preprint mentioning revision stays preprint;
# published paper mentioning supplementary availability stays journal article
inp_ver = tmp / "v3ver"; inp_ver.mkdir()
(inp_ver / "pre.txt").write_text("Title: Sonar Mapping Study\nAuthors: Li Wei\nYear: 2022\nKeywords: sonar; seabed\nAbstract: This preprint reports sonar mapping results. A revised version has been submitted to a journal. Autonomous underwater vehicle sonar mapping of seabed terrain and bathymetry.\n")
(inp_ver / "pub.txt").write_text("Title: Sonar Mapping Study Two\nAuthors: Li Wei\nYear: 2023\nKeywords: sonar; seabed\nAbstract: Autonomous underwater vehicle sonar mapping of seabed terrain. Supplementary information is available online with calibration tables.\n")
run("init", "--case", str(ROOT / "sample/case.json"), "--input-dir", str(inp_ver), "--work-dir", str(tmp / "v3ver_work"), "--output-dir", str(tmp / "v3ver_out"))
recs_ver = {x["path"]: x for x in json.loads((tmp / "v3ver_out/classification.json").read_text())["records"]}
check("fix: preprint mentioning a revised version stays preprint",
      recs_ver["pre.txt"]["version_kind"] == "preprint")
check("fix: published paper mentioning supplementary availability stays journal-article",
      recs_ver["pub.txt"]["doc_type"] == "journal-article" and recs_ver["pub.txt"]["version_kind"] != "supplement")

# (5) three identical copies: unique targets, verify passes
inp_r = tmp / "v2r"; inp_r.mkdir()
body_r = "Title: Autonomous Underwater Vehicle Sonar Mapping of Seabed Terrain\nAuthors: Li Wei\nYear: 2023\nKeywords: sonar; seabed\nAbstract: Autonomous underwater vehicle sonar mapping of seabed terrain and bathymetry survey.\n"
for n_ in ("c1.txt", "c2.txt", "c3.txt"): (inp_r / n_).write_text(body_r)
run("init", "--case", str(ROOT / "sample/case.json"), "--input-dir", str(inp_r), "--work-dir", str(tmp / "v2r_work"), "--output-dir", str(tmp / "v2r_out"))
t_r = [x["placement"]["target_path"] for x in json.loads((tmp / "v2r_out/classification.json").read_text())["records"]]
r = run("verify", "--case", str(ROOT / "sample/case.json"), "--work-dir", str(tmp / "v2r_work"), "--output-dir", str(tmp / "v2r_out"))
check("fix: three identical copies get unique targets and verify PASS",
      len(t_r) == len(set(t.casefold() for t in t_r)) and "SELF_CHECK: PASS" in r.stdout, str(t_r))

# (6) long CJK title does not crash; filename stays within byte limits
inp_q = tmp / "v2q"; inp_q.mkdir()
(inp_q / "long.txt").write_text("Title: " + "深海自主航行器声呐测绘与海底地形分类方法研究进展综述" * 6 + "\nAuthors: Li Wei\nYear: 2023\nKeywords: sonar; seabed\nAbstract: Autonomous underwater vehicle sonar mapping of seabed terrain.\n")
r = run("init", "--case", str(ROOT / "sample/case.json"), "--input-dir", str(inp_q), "--work-dir", str(tmp / "v2q_work"), "--output-dir", str(tmp / "v2q_out"))
fn_q = json.loads((tmp / "v2q_out/classification.json").read_text())["records"][0]["placement"]["filename"] if r.returncode == 0 else ""
check("fix: over-long CJK title files without crashing, filename <=180 bytes",
      r.returncode == 0 and len(fn_q.encode("utf-8")) <= 180, r.stderr[-300:])

# (7) admin-named literature is inventoried; binary blob is not classified
inp_am = tmp / "v2am"; inp_am.mkdir()
(inp_am / "administrative_reform.txt").write_text("Title: Administrative Reform and Coastal Wetlands Governance\nAuthors: He Ping\nYear: 2020\nAbstract: Coastal wetlands governance, marine ecology policy and larval dispersal habitat protection in coastal wetlands.\n")
(inp_am / "noext").write_bytes(b"\x00\x01\x02\x03" + b"sonar seabed " * 3 + bytes(range(200, 256)) * 2)
run("init", "--case", str(ROOT / "sample/case.json"), "--input-dir", str(inp_am), "--work-dir", str(tmp / "v2am_work"), "--output-dir", str(tmp / "v2am_out"))
recs_am = {x["path"]: x for x in json.loads((tmp / "v2am_out/classification.json").read_text())["records"]}
check("fix: administrative_reform.txt inventoried as literature", "administrative_reform.txt" in recs_am)
check("fix: NUL-bearing binary blob rejected as binary_no_text",
      recs_am["noext"]["classification"]["conclusion"] == "rejected_insufficient_evidence" and recs_am["noext"]["extraction_note"] == "binary_no_text")

# (8) taxonomy without id / keyword-style fields; Chinese contract blocks; status always present
case_h = json.loads((ROOT / "sample/case.json").read_text())
case_h["taxonomy"]["categories"] = [
    {"name": "Marine Robotics", "keywords": ["sonar", "seabed", "autonomous underwater vehicle"], "examples": ["Autonomous Underwater Vehicle Sonar Mapping of Seabed Terrain"]},
    {"name": "Battery Materials", "keywords": ["cathode", "battery"], "examples": []}]
case_h["output_contract"] = ["case_id", "资料结果", "操作证据", "失败与恢复", "分类体系"]
ch = tmp / "case_h.json"; ch.write_text(json.dumps(case_h, ensure_ascii=False))
r = run("init", "--case", str(ch), "--input-dir", str(inp_v2), "--work-dir", str(tmp / "v2h_work"), "--output-dir", str(tmp / "v2h_out"))
res_h = json.loads((tmp / "v2h_out/result.json").read_text())
check("fix: id-less taxonomy normalized (no crash)", r.returncode == 0, r.stderr[-300:])
check("fix: Chinese contract blocks filled incl. 失败与恢复, 操作证据 carries manifest hashes",
      res_h["unfilled_contract_fields"] == [] and res_h["失败与恢复"] is not None
      and any(m.get("sha256_before") for m in res_h["操作证据"]["manifest"]))
check("fix: status present even when contract omits it", res_h.get("status") in ("completed", "partial"))

# (9) verify catches tampering, by check name
o_m = tmp / "v2m_out"; w_m = tmp / "v2m_work"
run("init", "--case", str(ROOT / "sample/case.json"), "--input-dir", str(ROOT / "sample/input"), "--work-dir", str(w_m), "--output-dir", str(o_m))
res_m = json.loads((o_m / "result.json").read_text()); res_m["taxonomy_tree"] = None
(o_m / "result.json").write_text(json.dumps(res_m))
r = run("verify", "--case", str(ROOT / "sample/case.json"), "--work-dir", str(w_m), "--output-dir", str(o_m))
check("fix: verify FAILs contract_fields_nonnull_or_listed on nulled contract field",
      "FAIL contract_fields_nonnull_or_listed" in r.stdout, r.stdout)
run("init", "--case", str(ROOT / "sample/case.json"), "--input-dir", str(ROOT / "sample/input"), "--work-dir", str(w_m), "--output-dir", str(o_m))
cls_m = json.loads((o_m / "classification.json").read_text())
cls_m["records"][0]["placement"]["target_path"] = "library/Ghost/nowhere/journal-article/1999/ghost.txt"
(o_m / "classification.json").write_text(json.dumps(cls_m))
r = run("verify", "--case", str(ROOT / "sample/case.json"), "--work-dir", str(w_m), "--output-dir", str(o_m))
check("fix: verify FAILs manifest_matches_placement on ghost placement target",
      "FAIL manifest_matches_placement" in r.stdout, r.stdout)
run("init", "--case", str(ROOT / "sample/case.json"), "--input-dir", str(ROOT / "sample/input"), "--work-dir", str(w_m), "--output-dir", str(o_m))
_copy = next((o_m / "library").rglob("*.txt"))
_copy.write_bytes(_copy.read_bytes() + b"tamper")
r = run("verify", "--case", str(ROOT / "sample/case.json"), "--work-dir", str(w_m), "--output-dir", str(o_m))
check("fix: verify FAILs organized_copies_hash_verified on corrupted copy",
      "FAIL organized_copies_hash_verified" in r.stdout, r.stdout)
run("init", "--case", str(ROOT / "sample/case.json"), "--input-dir", str(ROOT / "sample/input"), "--work-dir", str(w_m), "--output-dir", str(o_m))
res_m2 = json.loads((o_m / "result.json").read_text()); res_m2["classification"][0]["primary"] = "tampered-category"
(o_m / "result.json").write_text(json.dumps(res_m2))
r = run("verify", "--case", str(ROOT / "sample/case.json"), "--work-dir", str(w_m), "--output-dir", str(o_m))
check("fix: verify FAILs result_matches_classification on flipped primary",
      "FAIL result_matches_classification" in r.stdout, r.stdout)
run("init", "--case", str(ROOT / "sample/case.json"), "--input-dir", str(ROOT / "sample/input"), "--work-dir", str(w_m), "--output-dir", str(o_m))
r = run("verify", "--case", str(ROOT / "sample/case.json"), "--work-dir", str(w_m), "--output-dir", str(o_m))
check("fix: verify PASSes again after tamper is undone by re-init", "SELF_CHECK: PASS" in r.stdout, r.stdout)

# (10) CID/ToUnicode PDF text + TJ hex strings + sidecar title outranks PDF Info
def make_cid_pdf(path, text, info_title):
    chars = sorted(set(text)); codes = {c: i + 1 for i, c in enumerate(chars)}
    bfchar = "\n".join(f"<{codes[c]:04X}> <{ord(c):04X}>" for c in chars)
    cmap = ("/CIDInit /ProcSet findresource begin\n12 dict begin\nbegincmap\n"
            "1 begincodespacerange\n<0000> <FFFF>\nendcodespacerange\n"
            f"{len(chars)} beginbfchar\n{bfchar}\nendbfchar\nendcmap\n"
            "CMapName currentdict /CMap defineresource pop\nend\nend").encode()
    hexcodes = "".join(f"{codes[c]:04X}" for c in text)
    content = f"BT /F1 12 Tf <{hexcodes}> Tj ET".encode()
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"\nendstream",
            b"<< /Type /Font /Subtype /Type0 /BaseFont /FakeCID /Encoding /Identity-H /DescendantFonts [6 0 R] /ToUnicode 7 0 R >>",
            b"<< /Type /Font /Subtype /CIDFontType2 /BaseFont /FakeCID /CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >> /DW 1000 >>",
            b"<< /Length " + str(len(cmap)).encode() + b" >>\nstream\n" + cmap + b"\nendstream",
            b"<< /Title (" + info_title.encode() + b") /Author (Wrong Author) >>"]
    out_b = b"%PDF-1.4\n"; offsets = []
    for i, ob in enumerate(objs, 1):
        offsets.append(len(out_b)); out_b += f"{i} 0 obj\n".encode() + ob + b"\nendobj\n"
    xref = len(out_b)
    out_b += f"xref\n0 {len(objs)+1}\n0000000000 65535 f \n".encode()
    for off in offsets: out_b += f"{off:010d} 00000 n \n".encode()
    out_b += f"trailer\n<< /Size {len(objs)+1} /Root 1 0 R /Info 8 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    Path(path).write_bytes(out_b)

def make_tj_hex_pdf(path, text):
    hx = text.encode().hex()
    content = f"BT /F1 12 Tf [<{hx}>] TJ ET".encode()
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out_b = b"%PDF-1.4\n"; offsets = []
    for i, ob in enumerate(objs, 1):
        offsets.append(len(out_b)); out_b += f"{i} 0 obj\n".encode() + ob + b"\nendobj\n"
    xref = len(out_b)
    out_b += f"xref\n0 {len(objs)+1}\n0000000000 65535 f \n".encode()
    for off in offsets: out_b += f"{off:010d} 00000 n \n".encode()
    out_b += f"trailer\n<< /Size {len(objs)+1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    Path(path).write_bytes(out_b)

inp_pdf = tmp / "v2pdf"; inp_pdf.mkdir()
make_cid_pdf(inp_pdf / "cid_paper.pdf",
             "Sonar seabed survey with autonomous underwater vehicle bathymetry mapping and ocean sampling",
             "Wrong PDF Info Title Here")
make_tj_hex_pdf(inp_pdf / "tj_paper.pdf",
                "Sonar seabed survey with autonomous underwater vehicle bathymetry mapping and ocean sampling")
(inp_pdf / "metadata.csv").write_text("filename,title,authors,year\ncid_paper.pdf,Correct Sidecar Title For Sonar Study,Li Wei,2023\n")
run("init", "--case", str(ROOT / "sample/case.json"), "--input-dir", str(inp_pdf), "--work-dir", str(tmp / "v2pdf_work"), "--output-dir", str(tmp / "v2pdf_out"))
recs_pdf = {x["path"]: x for x in json.loads((tmp / "v2pdf_out/classification.json").read_text())["records"]}
check("fix: CID/ToUnicode PDF yields text and classifies marine-robotics",
      recs_pdf["cid_paper.pdf"]["text_available"] and recs_pdf["cid_paper.pdf"]["classification"]["primary"] == "marine-robotics")
check("fix: hex strings inside TJ arrays yield text and classify marine-robotics",
      recs_pdf["tj_paper.pdf"]["text_available"] and recs_pdf["tj_paper.pdf"]["classification"]["primary"] == "marine-robotics")
check("fix: sidecar title outranks PDF Info title", recs_pdf["cid_paper.pdf"]["title"] == "Correct Sidecar Title For Sonar Study")

# sidecar abstract fills only a missing abstract, never replaces body text
inp_sa = tmp / "v3sa"; inp_sa.mkdir()
(inp_sa / "paper.txt").write_text("Sonar Mapping of Seabed Terrain\n\nAutonomous underwater vehicle sonar mapping of seabed terrain and bathymetry survey with acoustic beacons and inertial navigation fusion for marine survey coverage.\n")
(inp_sa / "metadata.csv").write_text("filename,abstract\npaper.txt,Short note.\n")
run("init", "--case", str(ROOT / "sample/case.json"), "--input-dir", str(inp_sa), "--work-dir", str(tmp / "v3sa_work"), "--output-dir", str(tmp / "v3sa_out"))
rec_sa = json.loads((tmp / "v3sa_out/classification.json").read_text())["records"][0]
check("fix: sidecar abstract does not override extracted abstract",
      "abstract" not in rec_sa["metadata_sources"] and rec_sa["classification"]["primary"] == "marine-robotics")

# (11) xlsx/pptx text; rejected_by_review excluded from search; filed member canonical
inp_x = tmp / "v2x"; inp_x.mkdir()
with zipfile.ZipFile(inp_x / "dataset.xlsx", "w") as z:
    z.writestr("xl/sharedStrings.xml", "<sst><si><t>sonar seabed survey dataset autonomous underwater vehicle bathymetry ocean sampling</t></si></sst>")
    z.writestr("xl/worksheets/sheet1.xml", "<worksheet><sheetData/></worksheet>")
with zipfile.ZipFile(inp_x / "slides.pptx", "w") as z:
    z.writestr("ppt/slides/slide1.xml", "<p:sld><a:t>sonar seabed survey autonomous underwater vehicle bathymetry ocean sampling slides</a:t></p:sld>")
run("init", "--case", str(ROOT / "sample/case.json"), "--input-dir", str(inp_x), "--work-dir", str(tmp / "v2x_work"), "--output-dir", str(tmp / "v2x_out"))
recs_x = {x["path"]: x for x in json.loads((tmp / "v2x_out/classification.json").read_text())["records"]}
check("fix: xlsx dataset text extracted and classified", recs_x["dataset.xlsx"]["text_available"] and recs_x["dataset.xlsx"]["classification"]["primary"] == "marine-robotics")
check("fix: pptx slide text extracted and classified", recs_x["slides.pptx"]["text_available"] and recs_x["slides.pptx"]["classification"]["primary"] == "marine-robotics")

inp_s = tmp / "v2s"; inp_s.mkdir()
(inp_s / "pre.txt").write_text("Title: Sonar Mapping Study\nAuthors: Li Wei\nYear: 2022\nVersion: preprint\nDOI: 10.1000/sonar.1\nKeywords: sonar; seabed\nAbstract: Autonomous underwater vehicle sonar mapping of seabed terrain and bathymetry.\n")
(inp_s / "scan.txt").write_text("[scanned image, no text layer]\n")
(inp_s / "metadata.csv").write_text("filename,doi,version\nscan.txt,10.1000/sonar.1,published\n")
run("init", "--case", str(ROOT / "sample/case.json"), "--input-dir", str(inp_s), "--work-dir", str(tmp / "v2s_work"), "--output-dir", str(tmp / "v2s_out"))
plan_s = json.loads((tmp / "v2s_out/placement_plan.json").read_text())
recs_s = {x["path"]: x for x in json.loads((tmp / "v2s_out/classification.json").read_text())["records"]}
check("fix: filed preprint stays canonical over unfiled published scan",
      plan_s["clusters"] and plan_s["clusters"][0]["canonical"] == recs_s["pre.txt"]["id"]
      and recs_s["pre.txt"]["placement"]["target_path"].startswith("library/Marine-Robotics/"))

inp_t = tmp / "v2t"; inp_t.mkdir()
(inp_t / "s.txt").write_text(body_r)
run("init", "--case", str(ROOT / "sample/case.json"), "--input-dir", str(inp_t), "--work-dir", str(tmp / "v2t_work"), "--output-dir", str(tmp / "v2t_out"))
iid_t = json.loads((tmp / "v2t_out/classification.json").read_text())["records"][0]["id"]
dec_t = json.loads((tmp / "v2t_work/decisions.json").read_text())
dec_t["items"] = [{"id": iid_t, "decision": "reject", "rationale": "out of scope for this library"}]
(tmp / "v2t_work/decisions.json").write_text(json.dumps(dec_t))
run("build", "--case", str(ROOT / "sample/case.json"), "--work-dir", str(tmp / "v2t_work"), "--output-dir", str(tmp / "v2t_out"))
sr_t = json.loads((tmp / "v2t_out/search_results.json").read_text())
check("fix: rejected_by_review item absent from search hits",
      all(h["item"] != iid_t for s in sr_t for h in s["hits"]))

# (12) RIS/BibTeX metadata parsing
inp_ris = tmp / "v3ris"; inp_ris.mkdir()
(inp_ris / "paper.ris").write_text("TY  - JOUR\nTI  - Sonar Mapping of Seabed Terrain\nAU  - Li, Wei\nPY  - 2023\nJO  - Ocean Engineering\nKW  - sonar\nKW  - seabed\nAB  - Autonomous underwater vehicle sonar mapping of seabed terrain and bathymetry.\nDO  - 10.1000/sonar.9\nER  - \n")
(inp_ris / "paper.bib").write_text("@article{li2023sonar,\n  title = {Sonar Mapping of Harbor Channels},\n  author = {Li Wei and Chen Na},\n  journal = {Ocean Engineering},\n  keywords = {sonar, seabed},\n  abstract = {Autonomous underwater vehicle sonar mapping of seabed terrain and bathymetry survey.},\n  year = {2023},\n  doi = {10.1000/sonar.10}\n}\n")
(inp_ris / "li2021_survey.txt").write_text("Harbor survey notes\nSide-scan sonar imaged the seabed channel and bathymetry was charted.\n")
run("init", "--case", str(ROOT / "sample/case.json"), "--input-dir", str(inp_ris), "--work-dir", str(tmp / "v3ris_work"), "--output-dir", str(tmp / "v3ris_out"))
recs_ris = {x["path"]: x for x in json.loads((tmp / "v3ris_out/classification.json").read_text())["records"]}
check("fix: RIS export parses title/authors/venue/doi",
      recs_ris["paper.ris"]["title"] == "Sonar Mapping of Seabed Terrain" and
      recs_ris["paper.ris"]["authors"] == "Li, Wei" and recs_ris["paper.ris"]["doi"] == "10.1000/sonar.9")
check("fix: BibTeX parses journal/keywords/abstract",
      recs_ris["paper.bib"]["venue"] == "Ocean Engineering" and "sonar" in (recs_ris["paper.bib"]["keywords"] or ""))
check("v5: filename year is not adopted as publication year (unknown-year degradation)",
      recs_ris["li2021_survey.txt"]["year"] is None and
      "unknown-year" in recs_ris["li2021_survey.txt"]["placement"]["filename"])

# (13) tags contract field filled
case_t = json.loads((ROOT / "sample/case.json").read_text())
case_t["output_contract"] = case_t["output_contract"] + ["标签", "tags"]; case_t["case_id"] = "v5-tags"
ct = tmp / "case_t.json"; ct.write_text(json.dumps(case_t, ensure_ascii=False))
run("init", "--case", str(ct), "--input-dir", str(ROOT / "sample/input"), "--work-dir", str(tmp / "v5t_work"), "--output-dir", str(tmp / "v5t_out"))
res_t = json.loads((tmp / "v5t_out/result.json").read_text())
check("fix: 标签/tags contract fields filled (not null)",
      res_t["标签"] is not None and res_t["tags"] is not None and "标签" not in res_t["unfilled_contract_fields"])

# (14) task.md fallback recovers only library-search questions
case_q = json.loads((ROOT / "sample/case.json").read_text()); case_q.pop("questions"); case_q["case_id"] = "v5-taskmd"
inp_q2 = tmp / "v5q"; inp_q2.mkdir()
(inp_q2 / "strong.txt").write_text(body_r)
(inp_q2 / "case.json").write_text(json.dumps(case_q))
(inp_q2 / "task.md").write_text("# Task\nOrganize the library. Which items discuss sonar mapping?\nHow should duplicates be handled?\nWhat does the grader check?\n", encoding="utf-8")
run("init", "--case", str(inp_q2 / "case.json"), "--input-dir", str(inp_q2), "--work-dir", str(tmp / "v5q_work"), "--output-dir", str(tmp / "v5q_out"))
sr_q = json.loads((tmp / "v5q_out/search_results.json").read_text())
check("fix: task.md fallback keeps only the library-search question",
      [s["question"] for s in sr_q] == ["Which items discuss sonar mapping?"] and sr_q[0]["status"] == "answered")

# (15) paraphrase follows the v1 scoring口径: direct tokens only, no
# synonym layer anywhere in the output
inp_par = tmp / "v5par"; inp_par.mkdir()
(inp_par / "seed.txt").write_text(body_r)
(inp_par / "par.txt").write_text("Title: Robotic Submersible Imaging of the Ocean Floor\nAuthors: Li Wei\nYear: 2023\nAbstract: A robotic submersible imaged the ocean floor with acoustic sensors, charting bottom topography for navigation safety.\n")
run("init", "--case", str(ROOT / "sample/case.json"), "--input-dir", str(inp_par), "--work-dir", str(tmp / "v5par_work"), "--output-dir", str(tmp / "v5par_out"))
recs_par = {x["path"]: x for x in json.loads((tmp / "v5par_out/classification.json").read_text())["records"]}
check("v5: paraphrase item follows v1口径 (marine-ecology) with runner-up and margin recorded",
      recs_par["par.txt"]["classification"]["primary"] == "marine-ecology" and
      recs_par["par.txt"]["classification"]["runner_up"] is not None and
      all(_score_arithmetic_ok(s) for s in recs_par["par.txt"]["scores"]))

# (16) module-level v1口径 pins: surname first-token rule, phrase matching
import importlib.util as _ilu
_spec = _ilu.spec_from_file_location("pf_v5", SCRIPT); _pf = _ilu.module_from_spec(_spec); _spec.loader.exec_module(_pf)
check("v5: surname rule is the v1 first-token rule (John Smith->john, Smith, John->smith, Li Wei->li, 李 伟->李, 李伟->李伟)",
      _pf.first_author_surname("John Smith") == "john" and
      _pf.first_author_surname("Smith, John") == "smith" and
      _pf.first_author_surname("Li Wei") == "li" and
      _pf.first_author_surname("李 伟") == "李" and
      _pf.first_author_surname("李伟") == "李伟")
check("v5: phrase matching is the v1 word-boundary+s? rule (batteries not matched, vehicles matched, glasses not matched)",
      _pf.phrase_present("lithium-ion battery", _pf.norm("lithium-ion batteries are used")) is False and
      _pf.phrase_present("underwater vehicle", _pf.norm("underwater vehicles")) is True and
      _pf.phrase_present("glass", _pf.norm("reading glasses for the crew")) is False)
check("v5: labeled reprint year loses to published event; labeled published year stands",
      _pf.extract_year("Year: 2025\nPublished online: 2023\nReprint issued: 2025\n", _pf.parse_fields("Year: 2025\n"))[0] == 2023 and
      _pf.extract_year("Year: 2023\nPublished online: 2023\nReprint issued: 2025\n", _pf.parse_fields("Year: 2023\n"))[0] == 2023)

print(f"\n{ 'ALL PASS' if not fails else 'FAILURES: ' + ', '.join(fails) }")
sys.exit(1 if fails else 0)
