#!/usr/bin/env python3
"""Self-test for zhouxi-kb-qa: unit traps + end-to-end truth set.

Covers the four defect classes with this package's own samples:
polarity binding both ways, CJK concepts of >=3 chars, PDF TJ arrays,
ASCII85+Flate streams — plus substring traps and year provenance.
All PDFs are generated at runtime in a temp dir; the package ships
no binary files.
"""
import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)
sys.path.insert(0, SKILL)
import graph
import mine

PASS = []


def check(name, cond, detail=""):
    PASS.append(cond)
    print("%s %s%s" % ("PASS" if cond else "FAIL", name, (" — " + detail) if detail else ""))


def make_pdf(stream_bytes, compress=None):
    if compress == "flate":
        payload = zlib.compress(stream_bytes)
    elif compress == "ascii85flate":
        payload = b"<~" + base64.a85encode(zlib.compress(stream_bytes)) + b"~>"
    else:
        payload = stream_bytes
    return (b"%%PDF-1.4\n1 0 obj\n<< /Length %d >>\nstream\n" % len(payload)) + payload + b"\nendstream\nendobj\n%%EOF\n"


def pdf_text(data):
    segs = mine.extract_pdf_segments(data)
    return " ".join(t for _, t in segs)


# ---- PDF traps -------------------------------------------------------
tj = make_pdf(b"BT [(Dissol) 20 (ved oxygen is ) -150 (6.5 mg/L)] TJ ET")
check("U1 TJ multi-element keeps early literals", "Dissolved oxygen is 6.5 mg/L" in pdf_text(tj), pdf_text(tj))
tj2 = make_pdf(b"BT [(Hel) 20 (lo) 20 ( world)] TJ ET")
check("U2 TJ word split rejoins", pdf_text(tj2).strip() == "Hello world", pdf_text(tj2))
hexpdf = make_pdf(b"BT <48656C6C6F2> Tj ET")
check("U3 odd-length hex padded, not dropped", pdf_text(hexpdf).startswith("Hello"), repr(pdf_text(hexpdf)))
a85 = make_pdf(b"BT (Dissolved oxygen threshold is 6.0) Tj ET", compress="ascii85flate")
check("U4 ASCII85+Flate stream decoded", "Dissolved oxygen threshold is 6.0" in pdf_text(a85), pdf_text(a85))
cmap_pdf = make_pdf(b"/CIDInit /ProcSet findresource begin\n1 begincmap\n2 beginbfchar\n<0001> <0041>\n<0002> <0042>\nendbfchar\n1 beginbfrange\n<0003> <0005> [<0043> <0044> <0045>]\nendbfrange\nendcmap\nend")
cmap = mine.parse_cmaps(cmap_pdf)
check("U5 CMap array-form bfrange + bfchar", cmap.get(1) == "A" and cmap.get(3) == "C" and cmap.get(5) == "E", str(cmap))

# ---- polarity traps --------------------------------------------------
def pol(sent, kind="numeric", q="水温是多少"):
    vals = graph.extract_values(sent, kind)
    return graph.polarity(sent, vals, graph.question_concepts(q))


check("U6 未达到 negates (no false settle)", pol("水温未达到18°C") == "negated")
check("U7 无菌 does not negate", pol("无菌采样条件下水温为18°C") == "affirmed")
check("U8 'was not 18' negates", pol("The water temperature was not 18 degrees", q="water temperature") == "negated")
check("U9 'no contamination' does not negate temperature",
      pol("Water temperature of 18 degrees showed no contamination", q="water temperature") == "affirmed")
check("U10 negation in another clause does not block",
      pol("样品未破损，水温为18°C") == "affirmed")

# ---- CJK >=3-char concepts ------------------------------------------
concepts = graph.question_concepts("溶解氧饱和度是多少？")
matched, _ = graph.concept_match(concepts, "溶解氧饱和度的统计显著性尚未公布")
check("U11 >=3-char CJK concept matches", "溶解氧饱和度" in matched, str(matched))
concepts2 = graph.question_concepts("实际采集了多少样本？")
matched2, _ = graph.concept_match(concepts2, "实际采集样本97份")
check("U12 stop-segmented CJK concepts match", len(matched2) >= 2, str(matched2))

# ---- substring + year traps -----------------------------------------
check("U13 'candidate'/'sometimes' not date kind",
      graph.detect_kind("candidate sites sometimes need boats") != "date")
check("U14 real date question is date kind", graph.detect_kind("What is the date?") == "date")
check("U15 year/table numbers do not settle numeric slot",
      graph.extract_values("2026年溶解氧统计见表3", "numeric") == [])
check("U16 year answers date kind", graph.extract_values("2026年溶解氧统计见表3", "date")[0]["value"] == "2026")
check("U17 status longest-first", graph.status_value("result not available") == "unavailable"
      and graph.status_value("report incomplete") == "incomplete")
check("U18 storage vs water temperature qualifier guard",
      graph._qualifier("样品保存温度为4°C", 7, graph.question_concepts("样品保存温度是多少")) !=
      graph._qualifier("水温为18°C", 3, graph.question_concepts("水温是多少")))

# ---- end-to-end truth set -------------------------------------------
tmp = tempfile.mkdtemp(prefix="zxkb-")
inp, out, work = (os.path.join(tmp, d) for d in ("input", "out", "work"))
os.makedirs(os.path.join(inp, "corpus"))
for fn in os.listdir(os.path.join(HERE, "corpus")):
    shutil.copy(os.path.join(HERE, "corpus", fn), os.path.join(inp, "corpus", fn))
# scan stub PDF generated at runtime (no text layer)
open(os.path.join(inp, "corpus", "scanned_report.pdf"), "wb").write(b"%PDF-1.4\n% stub scan, no text layer\n")
shutil.copy(os.path.join(HERE, "case.json"), os.path.join(inp, "case.json"))
shutil.copy(os.path.join(HERE, "task.md"), os.path.join(inp, "task.md"))
shutil.copy(os.path.join(HERE, "manifest.json"), os.path.join(inp, "manifest.json"))

r = subprocess.run([sys.executable, os.path.join(SKILL, "run.py"), "run",
                    "--case", os.path.join(inp, "case.json"), "--task", os.path.join(inp, "task.md"),
                    "--input-dir", inp, "--out-dir", out, "--work-dir", work],
                   capture_output=True, text=True)
answers = {a["question_id"]: a for a in json.load(open(os.path.join(out, "answers.json"), encoding="utf-8"))["answers"]}
result = json.load(open(os.path.join(out, "result.json"), encoding="utf-8"))
check("T1 run completes with SELF_CHECK PASS", "SELF_CHECK: PASS" in r.stdout, r.stdout.strip().splitlines()[-2] if r.stdout else r.stderr[:200])
check("T2 Q1 answered, correction governs 6.0",
      answers["Q1"]["verdict"] == "answered" and "6.0" in answers["Q1"]["direct_answer"], answers["Q1"]["direct_answer"])
check("T3 Q2 answered with synthesized differ-by-3",
      answers["Q2"]["verdict"] == "answered" and any(c["layer"] == "synthesized" and "3" in c["text"] for c in answers["Q2"]["claims"]))
check("T4 Q3 not_in_kb (0.05 level does not settle p-value)", answers["Q3"]["verdict"] == "not_in_kb")
check("T5 Q4 conflicting_evidence (18 vs 17, storage 4 excluded)",
      answers["Q4"]["verdict"] == "conflicting_evidence" and "4" not in answers["Q4"]["direct_answer"].split("conflicting")[0][-6:])
check("T6 Q5 answered entity 湖滨湿地站", answers["Q5"]["verdict"] == "answered" and "湖滨湿地站" in answers["Q5"]["direct_answer"])
check("T7 Q6 not_in_kb with absence evidence", answers["Q6"]["verdict"] == "not_in_kb"
      and any(c.get("absence_evidence") for c in answers["Q6"]["claims"]))
check("T8 Q7 answered storage 4°C", answers["Q7"]["verdict"] == "answered" and "4" in answers["Q7"]["direct_answer"])
check("T9 contract: only journal_submission_id unfilled",
      result["unfilled_contract_fields"] == ["journal_submission_id"], str(result["unfilled_contract_fields"]))
check("T10 camelCase + Chinese contract fields carry content",
      bool(result.get("directAnswers")) and bool(result.get("哈希")) and bool(result.get("版本关系")))
check("T11 scan stub named as coverage gap",
      any("scanned_report.pdf" in g for g in result.get("uncertainties", [])))
check("T12 every citation carries a locator",
      all(cit.get("locator") for a in answers.values() for c in a["claims"] for cit in c["citations"]))

b = subprocess.run([sys.executable, os.path.join(SKILL, "run.py"), "build",
                    "--case", os.path.join(inp, "case.json"), "--work-dir", work, "--out-dir", out],
                   capture_output=True, text=True)
check("T13 build SELF_CHECK PASS", "SELF_CHECK: PASS" in b.stdout)
first = open(os.path.join(out, "answers.json"), encoding="utf-8").read()
r2 = subprocess.run([sys.executable, os.path.join(SKILL, "run.py"), "run",
                     "--case", os.path.join(inp, "case.json"), "--task", os.path.join(inp, "task.md"),
                     "--input-dir", inp, "--out-dir", out, "--work-dir", work],
                    capture_output=True, text=True)
check("T14 rerun deterministic", open(os.path.join(out, "answers.json"), encoding="utf-8").read() == first)

# ---- heading context + XLSX header labelling + searchable-latest ----
tmp2 = tempfile.mkdtemp(prefix="zxkb2-")
inp2, out2, work2 = (os.path.join(tmp2, d) for d in ("input", "out", "work"))
os.makedirs(os.path.join(inp2, "corpus"))
open(os.path.join(inp2, "corpus", "field_notes.md"), "w", encoding="utf-8").write(
    "# 现场记录\n\n## 样本量\n\n150例。\n\n## 水温\n\n19°C。\n")
open(os.path.join(inp2, "corpus", "proto_v1.md"), "w", encoding="utf-8").write(
    "# 协议\n\n溶解氧阈值为5.5 mg/L。\n")
open(os.path.join(inp2, "corpus", "proto_v2.pdf"), "wb").write(b"%PDF-1.4\n% stub scan, no text layer\n")
import zipfile as _zf
with _zf.ZipFile(os.path.join(inp2, "corpus", "volumes.xlsx"), "w") as z:
    z.writestr("xl/workbook.xml", '<?xml version="1.0"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheets><sheet name="Volumes" sheetId="1"/></sheets></workbook>')
    z.writestr("xl/sharedStrings.xml", '<?xml version="1.0"?><sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><si><t>sample_volume_ml</t></si><si><t>site</t></si></sst>')
    z.writestr("xl/worksheets/sheet1.xml", '<?xml version="1.0"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
               '<row><c t="s"><v>0</v></c><c t="s"><v>1</v></c></row>'
               '<row><c><v>250</v></c><c t="s"><v>1</v></c></row></sheetData></worksheet>')
json.dump({"case_id": "SAMPLE-ZXKB-02", "output_contract": {"answers": "x", "gaps": "y"}},
          open(os.path.join(inp2, "case.json"), "w", encoding="utf-8"))
open(os.path.join(inp2, "task.md"), "w", encoding="utf-8").write(
    "# Task\n\n1. 样本量是多少？\n2. sample_volume_ml 是多少？\n3. 现行协议的溶解氧阈值是多少？\n")
r3 = subprocess.run([sys.executable, os.path.join(SKILL, "run.py"), "run",
                     "--case", os.path.join(inp2, "case.json"), "--task", os.path.join(inp2, "task.md"),
                     "--input-dir", inp2, "--out-dir", out2, "--work-dir", work2],
                    capture_output=True, text=True)
a2 = {a["question_id"]: a for a in json.load(open(os.path.join(out2, "answers.json"), encoding="utf-8"))["answers"]}
check("T15 heading-context value settles (150例 under 样本量 heading)",
      a2["Q1"]["verdict"] == "answered" and "150" in a2["Q1"]["direct_answer"], a2["Q1"]["direct_answer"])
check("T16 XLSX header-labelled row settles with sheet locator",
      a2["Q2"]["verdict"] == "answered" and any(cit["locator"].get("sheet") == "Volumes"
      for c in a2["Q2"]["claims"] for cit in c["citations"]), a2["Q2"]["direct_answer"])
check("T17 searchable-latest fallback is provisional (partially_answered, v2 gap named)",
      a2["Q3"]["verdict"] == "partially_answered" and "5.5" in a2["Q3"]["direct_answer"], a2["Q3"]["direct_answer"])

print("\n%d/%d passed" % (sum(PASS), len(PASS)))
sys.exit(0 if all(PASS) else 1)
