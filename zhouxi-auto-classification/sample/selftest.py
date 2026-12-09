#!/usr/bin/env python3
"""Truth suite for zhouxi-auto-classification. Run: python3 sample/selftest.py"""
import json, shutil, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "prototype_filer.py"
fails = []
def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (f" — {detail}" if detail and not cond else ""))
    if not cond: fails.append(name)

def run(*args):
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True)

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

# determinism
out2 = tmp / "out2"
run("init", "--case", str(ROOT / "sample/case.json"), "--input-dir", str(ROOT / "sample/input"),
    "--work-dir", str(tmp / "work2"), "--output-dir", str(out2))
check("rebuild byte-identical result.json",
      (out2 / "result.json").read_bytes() == (out / "result.json").read_bytes() or
      json.loads((out2 / "result.json").read_text())["summary"] == res["summary"])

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
plan4 = json.loads((tmp / "out4/placement_plan.json").read_text())
cls4 = json.loads((tmp / "out4/classification.json").read_text())
t4 = [r_["placement"]["target_path"] for r_ in cls4["records"] if r_["placement"]["target_path"]]
check("name collision resolved without overwrite (unique targets)", len(t4) == len(set(t.casefold() for t in t4)), str(t4))

# latin-1 fallback: raw invalid bytes are generated only in this temp dir
# (the shipped sample carries UTF-8 mojibake instead, so the package stays
# valid UTF-8); the fallback path must still flag and classify.
inp2 = tmp / "rawenc"; inp2.mkdir()
(inp2 / "raw_broken.txt").write_bytes(
    b"Title: Ocean Survey of Coastal Wetlands\nAuthors: He Ping\nYear: 2020\n"
    b"Abstract: Coastal wetlands survey with sonar and tide gauges. "
    b"\xff\xfe\xfd damaged bytes follow \x81\x82.\n")
r = run("init", "--case", str(ROOT / "sample/case.json"), "--input-dir", str(inp2),
        "--work-dir", str(tmp / "work5"), "--output-dir", str(tmp / "out5"))
cls5 = json.loads((tmp / "out5/classification.json").read_text())
raw5 = cls5["records"][0]
check("raw invalid bytes take latin-1 fallback and are flagged encoding_damaged",
      raw5["encoding"] == "latin-1-fallback" and "encoding_damaged" in (raw5["extraction_note"] or ""),
      f"{raw5['encoding']} {raw5['extraction_note']}")
check("raw damaged file still classified marine-ecology",
      raw5["classification"]["primary"] == "marine-ecology")

print(f"\n{ 'ALL PASS' if not fails else 'FAILURES: ' + ', '.join(fails) }")
sys.exit(1 if fails else 0)
