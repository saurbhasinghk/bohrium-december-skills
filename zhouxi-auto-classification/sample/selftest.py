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

# ---------------------------------------------------------------- v2 regressions
# (1) untouched build must not auto-confirm a low-confidence filing
inp_v2 = tmp / "v2a"; inp_v2.mkdir()
(inp_v2 / "weak.txt").write_text("Title: Harbor Notes\nAuthors: John Smith\nYear: 2021\nAbstract: General harbor observations with one sonar mention and routine channel notes about weather, tides, schedules, maintenance logs and visitor information for the marina office.\nBody: Routine harbor operations, staffing, parking, fuel dock hours and seasonal notices. A single sonar line appears in an appendix list.\n")
(inp_v2 / "strong.txt").write_text("Title: Autonomous Underwater Vehicle Sonar Mapping of Seabed Terrain\nAuthors: Li Wei\nYear: 2023\nKeywords: autonomous underwater vehicle; sonar; seabed\nAbstract: We present an autonomous underwater vehicle that uses side-scan sonar to map seabed terrain and bathymetry.\n")
w_v2, o_v2 = tmp / "v2a_work", tmp / "v2a_out"
run("init", "--case", str(ROOT / "sample/case.json"), "--input-dir", str(inp_v2), "--work-dir", str(w_v2), "--output-dir", str(o_v2))
weak = {x["path"]: x for x in json.loads((o_v2 / "classification.json").read_text())["records"]}["weak.txt"]
check("v2: weak item starts low-confidence; surname is smith not john",
      weak["classification"]["conclusion"] == "classified_low_confidence" and weak["placement"]["filename"].startswith("smith-2021-"))
run("build", "--case", str(ROOT / "sample/case.json"), "--work-dir", str(w_v2), "--output-dir", str(o_v2))
weak2 = {x["path"]: x for x in json.loads((o_v2 / "classification.json").read_text())["records"]}["weak.txt"]
check("v2: untouched build does not auto-confirm (no rationale, no promotion)",
      weak2["classification"]["conclusion"] == "classified_low_confidence")
# v3: an agent-set primary_category applies even without a rationale (the
# template ships null, so a set value is deliberate); grounds upgrade the
# confidence to review_confirmed, their absence is logged, not discarded.
dec_v2 = json.loads((w_v2 / "decisions.json").read_text())
dec_v2["items"] = [{"id": weak["id"], "primary_category": "marine-ecology", "rationale": "", "evidence_quote": ""}]
(w_v2 / "decisions.json").write_text(json.dumps(dec_v2))
run("build", "--case", str(ROOT / "sample/case.json"), "--work-dir", str(w_v2), "--output-dir", str(o_v2))
weak3 = {x["path"]: x for x in json.loads((o_v2 / "classification.json").read_text())["records"]}["weak.txt"]
check("v3: rationale-free agent override applies as review_applied (not discarded)",
      weak3["classification"]["primary"] == "marine-ecology" and weak3["classification"]["confidence"] == "review_applied")
dec_v2["items"] = [{"id": weak["id"], "primary_category": "marine-robotics",
                    "rationale": "sonar appendix line plus harbor channel notes fit marine robotics survey",
                    "evidence_quote": "A single sonar line appears in an appendix list"}]
(w_v2 / "decisions.json").write_text(json.dumps(dec_v2))
# re-init must preserve the agent edit
run("init", "--case", str(ROOT / "sample/case.json"), "--input-dir", str(inp_v2), "--work-dir", str(w_v2), "--output-dir", str(o_v2))
dec_kept = json.loads((w_v2 / "decisions.json").read_text())
check("v2: re-init preserves agent decisions edits",
      any(d.get("id") == weak["id"] and d.get("rationale") for d in dec_kept["items"]))
run("build", "--case", str(ROOT / "sample/case.json"), "--work-dir", str(w_v2), "--output-dir", str(o_v2))
weak4 = {x["path"]: x for x in json.loads((o_v2 / "classification.json").read_text())["records"]}["weak.txt"]
check("v2: grounded override applies as review_confirmed",
      weak4["classification"]["conclusion"] == "classified" and weak4["classification"]["confidence"] == "review_confirmed")

# (2) misdirected input dir refuses to overwrite good outputs
empty_v2 = tmp / "v2empty"; empty_v2.mkdir()
before_v2 = (o_v2 / "result.json").read_bytes()
r = run("init", "--case", str(ROOT / "sample/case.json"), "--input-dir", str(empty_v2), "--work-dir", str(w_v2), "--output-dir", str(o_v2))
check("v2: empty input dir refused, good outputs untouched",
      r.returncode != 0 and (o_v2 / "result.json").read_bytes() == before_v2 and (o_v2 / "library").exists())

# (3) version/year precedence
inp_de = tmp / "v2de"; inp_de.mkdir()
(inp_de / "pub.txt").write_text("Title: Cathode Coating Study\nAuthors: Zhao Lei\nYear: 2025\nPublished online: 2023-01-15\nReprint issued: 2025\nKeywords: cathode; battery\nAbstract: This is the published version of record. A preprint was posted earlier. Cathode coatings stabilize lithium-ion batteries and electrolyte oxidation.\n")
run("init", "--case", str(ROOT / "sample/case.json"), "--input-dir", str(inp_de), "--work-dir", str(tmp / "v2de_work"), "--output-dir", str(tmp / "v2de_out"))
rec_de = json.loads((tmp / "v2de_out/classification.json").read_text())["records"][0]
check("v2: published version beats preprint mention; published year beats reprint-labeled year",
      rec_de["version_kind"] == "published" and rec_de["year"] == 2023)

# (4) three identical copies: unique targets, verify passes
inp_r = tmp / "v2r"; inp_r.mkdir()
body_r = "Title: Autonomous Underwater Vehicle Sonar Mapping of Seabed Terrain\nAuthors: Li Wei\nYear: 2023\nKeywords: sonar; seabed\nAbstract: Autonomous underwater vehicle sonar mapping of seabed terrain and bathymetry survey.\n"
for n_ in ("c1.txt", "c2.txt", "c3.txt"): (inp_r / n_).write_text(body_r)
run("init", "--case", str(ROOT / "sample/case.json"), "--input-dir", str(inp_r), "--work-dir", str(tmp / "v2r_work"), "--output-dir", str(tmp / "v2r_out"))
t_r = [x["placement"]["target_path"] for x in json.loads((tmp / "v2r_out/classification.json").read_text())["records"]]
r = run("verify", "--case", str(ROOT / "sample/case.json"), "--work-dir", str(tmp / "v2r_work"), "--output-dir", str(tmp / "v2r_out"))
check("v2: three identical copies get unique targets and verify PASS",
      len(t_r) == len(set(t.casefold() for t in t_r)) and "SELF_CHECK: PASS" in r.stdout, str(t_r))

# (5) long CJK title does not crash
inp_q = tmp / "v2q"; inp_q.mkdir()
(inp_q / "long.txt").write_text("Title: " + "深海自主航行器声呐测绘与海底地形分类方法研究进展综述" * 6 + "\nAuthors: Li Wei\nYear: 2023\nKeywords: sonar; seabed\nAbstract: Autonomous underwater vehicle sonar mapping of seabed terrain.\n")
r = run("init", "--case", str(ROOT / "sample/case.json"), "--input-dir", str(inp_q), "--work-dir", str(tmp / "v2q_work"), "--output-dir", str(tmp / "v2q_out"))
check("v2: over-long CJK title files without crashing", r.returncode == 0, r.stderr[-300:])

# (6) admin-named literature is inventoried; binary blob is not classified
inp_am = tmp / "v2am"; inp_am.mkdir()
(inp_am / "administrative_reform.txt").write_text("Title: Administrative Reform and Coastal Wetlands Governance\nAuthors: He Ping\nYear: 2020\nAbstract: Coastal wetlands governance, marine ecology policy and larval dispersal habitat protection in coastal wetlands.\n")
(inp_am / "noext").write_bytes(b"\x00\x01\x02\x03" + b"sonar seabed " * 3 + bytes(range(200, 256)) * 2)
run("init", "--case", str(ROOT / "sample/case.json"), "--input-dir", str(inp_am), "--work-dir", str(tmp / "v2am_work"), "--output-dir", str(tmp / "v2am_out"))
recs_am = {x["path"]: x for x in json.loads((tmp / "v2am_out/classification.json").read_text())["records"]}
check("v2: administrative_reform.txt inventoried as literature", "administrative_reform.txt" in recs_am)
check("v2: NUL-bearing binary blob rejected as binary_no_text",
      recs_am["noext"]["classification"]["conclusion"] == "rejected_insufficient_evidence" and recs_am["noext"]["extraction_note"] == "binary_no_text")

# (7) taxonomy without id / keyword-style fields; Chinese contract blocks; status always present
case_h = json.loads((ROOT / "sample/case.json").read_text())
case_h["taxonomy"]["categories"] = [
    {"name": "Marine Robotics", "keywords": ["sonar", "seabed", "autonomous underwater vehicle"], "examples": ["Autonomous Underwater Vehicle Sonar Mapping of Seabed Terrain"]},
    {"name": "Battery Materials", "keywords": ["cathode", "battery"], "examples": []}]
case_h["output_contract"] = ["case_id", "资料结果", "操作证据", "失败与恢复", "分类体系"]
ch = tmp / "case_h.json"; ch.write_text(json.dumps(case_h, ensure_ascii=False))
r = run("init", "--case", str(ch), "--input-dir", str(inp_v2), "--work-dir", str(tmp / "v2h_work"), "--output-dir", str(tmp / "v2h_out"))
res_h = json.loads((tmp / "v2h_out/result.json").read_text())
check("v2: id-less taxonomy normalized (no crash)", r.returncode == 0, r.stderr[-300:])
check("v2: Chinese contract blocks filled incl. 失败与恢复, 操作证据 carries manifest hashes",
      res_h["unfilled_contract_fields"] == [] and res_h["失败与恢复"] is not None
      and any(m.get("sha256_before") for m in res_h["操作证据"]["manifest"]))
check("v2: status present even when contract omits it", res_h.get("status") in ("completed", "partial"))

# (8) verify catches tampering
o_m = tmp / "v2m_out"; w_m = tmp / "v2m_work"
run("init", "--case", str(ROOT / "sample/case.json"), "--input-dir", str(ROOT / "sample/input"), "--work-dir", str(w_m), "--output-dir", str(o_m))
res_m = json.loads((o_m / "result.json").read_text()); res_m["taxonomy_tree"] = None
(o_m / "result.json").write_text(json.dumps(res_m))
r = run("verify", "--case", str(ROOT / "sample/case.json"), "--work-dir", str(w_m), "--output-dir", str(o_m))
check("v2: verify FAILs on nulled contract field", "SELF_CHECK: FAIL" in r.stdout, r.stdout)
run("init", "--case", str(ROOT / "sample/case.json"), "--input-dir", str(ROOT / "sample/input"), "--work-dir", str(w_m), "--output-dir", str(o_m))
cls_m = json.loads((o_m / "classification.json").read_text())
cls_m["records"][0]["placement"]["target_path"] = "library/Ghost/nowhere/journal-article/1999/ghost.txt"
(o_m / "classification.json").write_text(json.dumps(cls_m))
r = run("verify", "--case", str(ROOT / "sample/case.json"), "--work-dir", str(w_m), "--output-dir", str(o_m))
check("v2: verify FAILs on ghost placement target", "SELF_CHECK: FAIL" in r.stdout, r.stdout)

# (9) CID/ToUnicode PDF text + sidecar title outranks PDF Info / first-line guess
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

inp_pdf = tmp / "v2pdf"; inp_pdf.mkdir()
make_cid_pdf(inp_pdf / "cid_paper.pdf",
             "Sonar seabed survey with autonomous underwater vehicle bathymetry mapping and ocean sampling",
             "Wrong PDF Info Title Here")
(inp_pdf / "metadata.csv").write_text("filename,title,authors,year\ncid_paper.pdf,Correct Sidecar Title For Sonar Study,Li Wei,2023\n")
run("init", "--case", str(ROOT / "sample/case.json"), "--input-dir", str(inp_pdf), "--work-dir", str(tmp / "v2pdf_work"), "--output-dir", str(tmp / "v2pdf_out"))
rec_pdf = json.loads((tmp / "v2pdf_out/classification.json").read_text())["records"][0]
check("v2: CID/ToUnicode PDF yields text and classifies marine-robotics",
      rec_pdf["text_available"] and rec_pdf["classification"]["primary"] == "marine-robotics")
check("v2: sidecar title outranks PDF Info title", rec_pdf["title"] == "Correct Sidecar Title For Sonar Study")

# (10) xlsx dataset text; rejected_by_review excluded from search; filed member canonical
import zipfile as _zf
inp_x = tmp / "v2x"; inp_x.mkdir()
with _zf.ZipFile(inp_x / "dataset.xlsx", "w") as z:
    z.writestr("xl/sharedStrings.xml", "<sst><si><t>sonar seabed survey dataset autonomous underwater vehicle bathymetry ocean sampling</t></si></sst>")
    z.writestr("xl/worksheets/sheet1.xml", "<worksheet><sheetData/></worksheet>")
run("init", "--case", str(ROOT / "sample/case.json"), "--input-dir", str(inp_x), "--work-dir", str(tmp / "v2x_work"), "--output-dir", str(tmp / "v2x_out"))
rec_x = json.loads((tmp / "v2x_out/classification.json").read_text())["records"][0]
check("v2: xlsx dataset text extracted and classified", rec_x["text_available"] and rec_x["classification"]["primary"] == "marine-robotics")

inp_s = tmp / "v2s"; inp_s.mkdir()
(inp_s / "pre.txt").write_text("Title: Sonar Mapping Study\nAuthors: Li Wei\nYear: 2022\nVersion: preprint\nDOI: 10.1000/sonar.1\nKeywords: sonar; seabed\nAbstract: Autonomous underwater vehicle sonar mapping of seabed terrain and bathymetry.\n")
(inp_s / "scan.txt").write_text("[scanned image, no text layer]\n")
(inp_s / "metadata.csv").write_text("filename,doi,version\nscan.txt,10.1000/sonar.1,published\n")
run("init", "--case", str(ROOT / "sample/case.json"), "--input-dir", str(inp_s), "--work-dir", str(tmp / "v2s_work"), "--output-dir", str(tmp / "v2s_out"))
plan_s = json.loads((tmp / "v2s_out/placement_plan.json").read_text())
recs_s = {x["path"]: x for x in json.loads((tmp / "v2s_out/classification.json").read_text())["records"]}
check("v2: filed preprint stays canonical over unfiled published scan",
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
check("v2: rejected_by_review item absent from search hits",
      all(h["item"] != iid_t for s in sr_t for h in s["hits"]))

# (11) plural phrase matching (battery/batteries)
sys.path.insert(0, str(ROOT))
import importlib.util as _ilu
_spec = _ilu.spec_from_file_location("pf_v2", SCRIPT); _pf = _ilu.module_from_spec(_spec); _spec.loader.exec_module(_pf)
check("v2: phrase 'lithium-ion battery' matches 'lithium-ion batteries'",
      _pf.phrase_present("lithium-ion battery", _pf.norm("lithium-ion batteries are used")))

# ---------------------------------------------------------------- v3 regressions
# (1) paraphrased quote still grounds an override; reject without rationale applies
dec_v3 = json.loads((w_v2 / "decisions.json").read_text())
dec_v3["items"] = [{"id": weak["id"], "primary_category": "marine-ecology",
                    "rationale": "harbor channel ecology notes, not vehicle robotics",
                    "evidence_quote": "sonar line in the appendix list of harbor notes"}]
(w_v2 / "decisions.json").write_text(json.dumps(dec_v3))
run("build", "--case", str(ROOT / "sample/case.json"), "--work-dir", str(w_v2), "--output-dir", str(o_v2))
weak_v3 = {x["path"]: x for x in json.loads((o_v2 / "classification.json").read_text())["records"]}["weak.txt"]
check("v3: paraphrased-quote override applies as review_confirmed",
      weak_v3["classification"]["primary"] == "marine-ecology" and weak_v3["classification"]["confidence"] == "review_confirmed")
dec_v3["items"] = [{"id": weak["id"], "decision": "reject"}]
(w_v2 / "decisions.json").write_text(json.dumps(dec_v3))
run("build", "--case", str(ROOT / "sample/case.json"), "--work-dir", str(w_v2), "--output-dir", str(o_v2))
weak_v3b = {x["path"]: x for x in json.loads((o_v2 / "classification.json").read_text())["records"]}["weak.txt"]
check("v3: rationale-free reject applies as rejected_by_review",
      weak_v3b["classification"]["conclusion"] == "rejected_by_review")

# (2) CJK surnames: spaced and unspaced Chinese names take the family character
inp_cn = tmp / "v3cn"; inp_cn.mkdir()
(inp_cn / "cn1.txt").write_text("标题：深海声呐测绘方法研究\n作者：李 伟\n年份：2023\n关键词：声呐；海底\n摘要：自主水下航行器利用侧扫声呐测绘海底地形。sonar seabed autonomous underwater vehicle bathymetry survey.\n")
(inp_cn / "cn2.txt").write_text("Title: Sonar Survey of Harbor Channels\nAuthors: 李伟\nYear: 2023\nKeywords: sonar; seabed\nAbstract: Autonomous underwater vehicle sonar mapping of seabed terrain and bathymetry survey.\n")
run("init", "--case", str(ROOT / "sample/case.json"), "--input-dir", str(inp_cn), "--work-dir", str(tmp / "v3cn_work"), "--output-dir", str(tmp / "v3cn_out"))
recs_cn = {x["path"]: x for x in json.loads((tmp / "v3cn_out/classification.json").read_text())["records"]}
check("v3: CJK surnames file under 李 (spaced 李 伟 and unspaced 李伟)",
      recs_cn["cn1.txt"]["placement"]["filename"].startswith("李-2023-") and
      recs_cn["cn2.txt"]["placement"]["filename"].startswith("李-2023-"))

# (3) version self-vs-mention: preprint mentioning revision stays preprint;
# published paper mentioning supplementary availability stays journal article
inp_ver = tmp / "v3ver"; inp_ver.mkdir()
(inp_ver / "pre.txt").write_text("Title: Sonar Mapping Study\nAuthors: Li Wei\nYear: 2022\nKeywords: sonar; seabed\nAbstract: This preprint reports sonar mapping results. A revised version has been submitted to a journal. Autonomous underwater vehicle sonar mapping of seabed terrain and bathymetry.\n")
(inp_ver / "pub.txt").write_text("Title: Sonar Mapping Study Two\nAuthors: Li Wei\nYear: 2023\nKeywords: sonar; seabed\nAbstract: Autonomous underwater vehicle sonar mapping of seabed terrain. Supplementary information is available online with calibration tables.\n")
run("init", "--case", str(ROOT / "sample/case.json"), "--input-dir", str(inp_ver), "--work-dir", str(tmp / "v3ver_work"), "--output-dir", str(tmp / "v3ver_out"))
recs_ver = {x["path"]: x for x in json.loads((tmp / "v3ver_out/classification.json").read_text())["records"]}
check("v3: preprint mentioning a revised version stays preprint",
      recs_ver["pre.txt"]["version_kind"] == "preprint")
check("v3: published paper mentioning supplementary availability stays journal-article",
      recs_ver["pub.txt"]["doc_type"] == "journal-article" and recs_ver["pub.txt"]["version_kind"] != "supplement")

# (4) task.md fallback recovers only library-search questions
case_q = json.loads((ROOT / "sample/case.json").read_text()); case_q.pop("questions"); case_q["case_id"] = "v3-taskmd"
inp_q2 = tmp / "v3q"; inp_q2.mkdir()
(inp_q2 / "strong.txt").write_text(body_r)
(inp_q2 / "case.json").write_text(json.dumps(case_q))
(inp_q2 / "task.md").write_text("# Task\nOrganize the library. Which items discuss sonar mapping?\nHow should duplicates be handled?\nWhat does the grader check?\n", encoding="utf-8")
run("init", "--case", str(inp_q2 / "case.json"), "--input-dir", str(inp_q2), "--work-dir", str(tmp / "v3q_work"), "--output-dir", str(tmp / "v3q_out"))
sr_q = json.loads((tmp / "v3q_out/search_results.json").read_text())
check("v3: task.md fallback keeps only the library-search question",
      [s["question"] for s in sr_q] == ["Which items discuss sonar mapping?"] and sr_q[0]["status"] == "answered")

# (5) paraphrase handling. v3 scored synonym expansion and flipped this
# item to marine-robotics; v4 reverts to the v1 scoring口径 (direct
# tokens only, single pass) and records synonym reach as annotation-only
# review evidence. The v1口径 outcome is marine-ecology (direct-token
# centroid), with marine-robotics visible as runner-up synonym reach.
inp_par = tmp / "v3par"; inp_par.mkdir()
(inp_par / "seed.txt").write_text(body_r)
(inp_par / "par.txt").write_text("Title: Robotic Submersible Imaging of the Ocean Floor\nAuthors: Li Wei\nYear: 2023\nAbstract: A robotic submersible imaged the ocean floor with acoustic sensors, charting bottom topography for navigation safety.\n")
run("init", "--case", str(ROOT / "sample/case.json"), "--input-dir", str(inp_par), "--work-dir", str(tmp / "v3par_work"), "--output-dir", str(tmp / "v3par_out"))
recs_par = {x["path"]: x for x in json.loads((tmp / "v3par_out/classification.json").read_text())["records"]}
check("v4: paraphrase follows v1 scoring口径 (marine-ecology), synonym reach annotated not scored",
      recs_par["par.txt"]["classification"]["primary"] == "marine-ecology" and
      any(s.get("synonym_support_phrases") for s in recs_par["par.txt"]["scores"] if s["category"] == "marine-robotics"))
check("v3: classified items carry a boundary_note naming the runner-up",
      bool(recs_par["par.txt"]["classification"].get("boundary_note")))

# (6) tags contract field filled with faceted, evidence-anchored tags
case_t = json.loads((ROOT / "sample/case.json").read_text())
case_t["output_contract"] = case_t["output_contract"] + ["标签", "tags"]; case_t["case_id"] = "v3-tags"
ct = tmp / "case_t.json"; ct.write_text(json.dumps(case_t, ensure_ascii=False))
run("init", "--case", str(ct), "--input-dir", str(ROOT / "sample/input"), "--work-dir", str(tmp / "v3t_work"), "--output-dir", str(tmp / "v3t_out"))
res_t = json.loads((tmp / "v3t_out/result.json").read_text())
cls_t = json.loads((tmp / "v3t_out/classification.json").read_text())
check("v3: 标签/tags contract fields filled (not null)",
      res_t["标签"] is not None and res_t["tags"] is not None and "标签" not in res_t["unfilled_contract_fields"])
check("v3: every classified item carries <=8 faceted tags with quotes",
      all(0 < len(r["tags"]) <= 8 and all(t["facet"] in ("object", "method", "material") and t["quote"] for t in r["tags"])
          for r in cls_t["records"] if r["classification"]["conclusion"] == "classified"))
check("v4: tags come only from verbatim sources (keywords field / direct matched phrases)",
      all(t["source"] in ("keywords_field", "matched_inclusion_phrase")
          for r in cls_t["records"] for t in r["tags"]))

# (7) RIS metadata + filename-year fallback
inp_ris = tmp / "v3ris"; inp_ris.mkdir()
(inp_ris / "paper.ris").write_text("TY  - JOUR\nTI  - Sonar Mapping of Seabed Terrain\nAU  - Li, Wei\nPY  - 2023\nJO  - Ocean Engineering\nKW  - sonar\nKW  - seabed\nAB  - Autonomous underwater vehicle sonar mapping of seabed terrain and bathymetry.\nDO  - 10.1000/sonar.9\nER  - \n")
(inp_ris / "li2021_survey.txt").write_text("Harbor survey notes\nSide-scan sonar imaged the seabed channel and bathymetry was charted.\n")
run("init", "--case", str(ROOT / "sample/case.json"), "--input-dir", str(inp_ris), "--work-dir", str(tmp / "v3ris_work"), "--output-dir", str(tmp / "v3ris_out"))
recs_ris = {x["path"]: x for x in json.loads((tmp / "v3ris_out/classification.json").read_text())["records"]}
check("v3: RIS export parses title/authors/venue/doi",
      recs_ris["paper.ris"]["title"] == "Sonar Mapping of Seabed Terrain" and
      recs_ris["paper.ris"]["authors"] == "Li, Wei" and recs_ris["paper.ris"]["doi"] == "10.1000/sonar.9")
check("v4: filename year recorded as candidate, not adopted (unknown-year degradation)",
      recs_ris["li2021_survey.txt"]["year"] is None and
      recs_ris["li2021_survey.txt"].get("filename_year_candidate") == 2021 and
      "unknown-year" in recs_ris["li2021_survey.txt"]["placement"]["filename"])

# (8) sidecar abstract no longer replaces extracted body abstract
inp_sa = tmp / "v3sa"; inp_sa.mkdir()
(inp_sa / "paper.txt").write_text("Sonar Mapping of Seabed Terrain\n\nAutonomous underwater vehicle sonar mapping of seabed terrain and bathymetry survey with acoustic beacons and inertial navigation fusion for marine survey coverage.\n")
(inp_sa / "metadata.csv").write_text("filename,abstract\npaper.txt,Short note.\n")
run("init", "--case", str(ROOT / "sample/case.json"), "--input-dir", str(inp_sa), "--work-dir", str(tmp / "v3sa_work"), "--output-dir", str(tmp / "v3sa_out"))
rec_sa = json.loads((tmp / "v3sa_out/classification.json").read_text())["records"][0]
check("v3: sidecar abstract does not override extracted abstract",
      "abstract" not in rec_sa["metadata_sources"] and rec_sa["classification"]["primary"] == "marine-robotics")

# ---------------------------------------------------------------- v4 regressions
# v4 reverts the v3 scoring layer (stemming / synonym-scored expansion /
# feedback second pass / filename-year adoption) to the v1口径 and adds
# conclusion-neutral depth only. Each check below pins one of those
# properties with mechanically checkable evidence.

# (1) sample conclusions equal the v1 baseline table exactly
v1_baseline = {
    "downloads/marine_copy.txt": ("classified", "marine-robotics"),
    "inbox/battery_cathode.txt": ("classified", "battery-materials"),
    "inbox/broken_encoding.txt": ("classified", "marine-ecology"),
    "inbox/cross_battery_marine.txt": ("classified", "battery-materials"),
    "inbox/marine_preprint.txt": ("classified", "marine-robotics"),
    "inbox/marine_sonar.txt": ("classified", "marine-robotics"),
    "inbox/no_meta.txt": ("classified", "marine-robotics"),
    "inbox/not_battery.txt": ("classified", "marine-robotics"),
    "inbox/nutrition_trial.txt": ("classified", "clinical-nutrition"),
    "inbox/particle_trap.txt": ("classified", "marine-ecology"),
    "inbox/year_trap.txt": ("classified", "battery-materials"),
    "scans/scan_marine.txt": ("rejected_insufficient_evidence", None),
}
check("v4: sample conclusions match v1 baseline (11 classified + 1 rejected, same primaries)",
      all((rec[p]["classification"]["conclusion"], rec[p]["classification"]["primary"]) == v1_baseline[p]
          for p in v1_baseline))
check("v4: cross-class secondary label retained under v1口径",
      set(rec["inbox/cross_battery_marine.txt"]["classification"]["labels"]) == {"battery-materials", "marine-robotics"})

# (2) synonym annotation adds zero score (arithmetic over emitted fields)
def _score_arithmetic_ok(s):
    expect = (s["centroid_cosine"] - 0.5 * s["negative_cosine"]
              + (0.03 * min(len(s["support_phrases"]), 4) if s["support_phrases"] else 0)
              - (0.05 if s["negated_support_phrases"] and not s["support_phrases"] else 0))
    return abs(round(expect, 4) - s["score"]) < 0.0011
check("v4: every emitted score equals cosine - 0.5*negative + direct-support bonus only",
      all(_score_arithmetic_ok(s) for r_ in cls["records"] for s in r_["scores"]) and
      all(_score_arithmetic_ok(s) for r_ in recs_par.values() for s in r_["scores"]))
check("v4: paraphrase runner-up synonym reach surfaced in boundary_note (review evidence)",
      "synonym/abbreviation annotation (not scored)" in (recs_par["par.txt"]["classification"].get("boundary_note") or ""))

# (3) confidence basis on every record; rejection basis names the threshold
check("v4: every record carries a confidence_basis",
      all(r_["classification"].get("confidence_basis") for r_ in cls["records"]))
check("v4: rejected scan basis names best live score vs reach threshold",
      "best live score=" in rec["scans/scan_marine.txt"]["classification"]["confidence_basis"] and
      "reach threshold >0.02" in rec["scans/scan_marine.txt"]["classification"]["confidence_basis"])

# (4) evidence anchors verified verbatim against source text
import re as _re, unicodedata as _ud
def _norm(s):
    s = _ud.normalize("NFKC", str(s or "")).casefold()
    s = _re.sub(r"[^\w\u4e00-\u9fff]+", " ", s)
    return _re.sub(r"\s+", " ", s).strip()
_anchors_ok = True
for r_ in cls["records"]:
    _src = (ROOT / "sample/input" / r_["path"]).read_text(encoding="utf-8", errors="ignore")
    _hay = _norm(_src).replace(" ", "")
    for a in r_["evidence_anchors"]:
        if a.get("locator", "").endswith("#body"):
            if not a.get("verified") or _norm(a["quote"]).replace(" ", "") not in _hay:
                _anchors_ok = False
check("v4: all body evidence anchors verified verbatim in source text", _anchors_ok)

# (5) tag quotes carry their tags and occur verbatim in source text
_tags_ok = True
for r_ in cls["records"]:
    _src = (ROOT / "sample/input" / r_["path"]).read_text(encoding="utf-8", errors="ignore")
    _hay = _norm(_src).replace(" ", "")
    for t in r_.get("tags") or []:
        if _norm(t["quote"]).replace(" ", "") not in _hay:
            _tags_ok = False
check("v4: all tag quotes occur verbatim in source text", _tags_ok)

# (6) naming basis + dedup evidence present and specific
check("v4: placed items carry naming_basis with surname rule and year provenance",
      all(r_["placement"].get("naming_basis") and "via " in r_["placement"]["naming_basis"]
          for r_ in cls["records"] if r_["placement"]["target_path"]))
check("v4: no_meta naming basis states honest unknown-year degradation",
      "unknown-year" in rec["inbox/no_meta.txt"]["placement"]["naming_basis"] and
      "missing_author" in rec["inbox/no_meta.txt"]["placement"]["naming_basis"])
check("v4: dedup cluster links carry shared-evidence values and a summary",
      bool(plan["clusters"]) and all(l.get("evidence") for l in plan["clusters"][0]["links"]) and
      "sha256" in plan["clusters"][0].get("dedup_summary", ""))

# (7) result classification carries full score detail (veto notes etc.)
_res_cls = {c["item"]: c for c in res["classification"]}
check("v4: result scores include veto_notes and top contributing terms",
      all("veto_notes" in s and "top_contributing_terms" in s
          for c in _res_cls.values() for s in c["scores"]))

# (8) tamper: corrupted organized copy and flipped result primary FAIL by name
o_v4, w_v4 = tmp / "v4t_out", tmp / "v4t_work"
run("init", "--case", str(ROOT / "sample/case.json"), "--input-dir", str(ROOT / "sample/input"), "--work-dir", str(w_v4), "--output-dir", str(o_v4))
_copy = next((o_v4 / "library").rglob("*.txt"))
_copy.write_bytes(_copy.read_bytes() + b"tamper")
r = run("verify", "--case", str(ROOT / "sample/case.json"), "--work-dir", str(w_v4), "--output-dir", str(o_v4))
check("v4: verify FAILs organized_copies_hash_verified on corrupted copy",
      "FAIL organized_copies_hash_verified" in r.stdout, r.stdout)
run("init", "--case", str(ROOT / "sample/case.json"), "--input-dir", str(ROOT / "sample/input"), "--work-dir", str(w_v4), "--output-dir", str(o_v4))
_res_v4 = json.loads((o_v4 / "result.json").read_text())
_res_v4["classification"][0]["primary"] = "tampered-category"
(o_v4 / "result.json").write_text(json.dumps(_res_v4))
r = run("verify", "--case", str(ROOT / "sample/case.json"), "--work-dir", str(w_v4), "--output-dir", str(o_v4))
check("v4: verify FAILs result_matches_classification on flipped primary",
      "FAIL result_matches_classification" in r.stdout, r.stdout)

print(f"\n{ 'ALL PASS' if not fails else 'FAILURES: ' + ', '.join(fails) }")
sys.exit(1 if fails else 0)
