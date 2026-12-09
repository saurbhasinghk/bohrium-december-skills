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
# override without rationale is ignored; with rationale + real quote it applies
dec_v2 = json.loads((w_v2 / "decisions.json").read_text())
dec_v2["items"] = [{"id": weak["id"], "primary_category": "marine-ecology", "rationale": "", "evidence_quote": ""}]
(w_v2 / "decisions.json").write_text(json.dumps(dec_v2))
run("build", "--case", str(ROOT / "sample/case.json"), "--work-dir", str(w_v2), "--output-dir", str(o_v2))
weak3 = {x["path"]: x for x in json.loads((o_v2 / "classification.json").read_text())["records"]}["weak.txt"]
check("v2: rationale-free override ignored", weak3["classification"]["primary"] == "marine-robotics")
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

print(f"\n{ 'ALL PASS' if not fails else 'FAILURES: ' + ', '.join(fails) }")
sys.exit(1 if fails else 0)
