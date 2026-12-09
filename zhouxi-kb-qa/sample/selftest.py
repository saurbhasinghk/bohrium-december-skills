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
check("U11 >=3-char CJK concept matches (facets 溶解氧+饱和度)",
      "溶解氧" in matched and "饱和度" in matched, str(matched))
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

# ---- v2 defect-fix regressions ---------------------------------------
check("U19 date components are not numeric values",
      graph.extract_values("2026-11-02 溶解氧监测报告已归档", "numeric") == [])
check("U20 version number is not a numeric value",
      graph.extract_values("现行协议v2的溶解氧阈值见附件", "numeric") == [])
check("U21 same-clause unrelated negation stays affirmed (ZH+EN)",
      graph.polarity("未破损的样品水温为18°C", graph.extract_values("未破损的样品水温为18°C", "numeric"),
                     graph.question_concepts("水温是多少")) == "affirmed"
      and graph.polarity("The sample was not damaged and water temperature was 18 degrees",
                         graph.extract_values("The sample was not damaged and water temperature was 18 degrees", "numeric"),
                         graph.question_concepts("water temperature")) == "affirmed")
check("U22 p-value forms settle, significance level does not",
      graph.extract_values("叶绿素a的p值为0.03", "p_value")[0]["value"] == "0.03"
      and graph.extract_values("叶绿素a的p<0.05", "p_value")[0]["value"] == "<0.05"
      and graph.extract_values("The p-value was 0.04", "p_value")[0]["value"] == "0.04"
      and graph.extract_values("显著性水平为0.05", "p_value") == [])
check("U23 range is one value and contains its points",
      graph.extract_values("水温范围为18-20°C", "numeric")[0]["value"] == "18-20"
      and graph._values_compatible("numeric", "18-20", "19")
      and not graph._values_compatible("numeric", "18-20", "25"))
check("U24 year-month and English dates parse",
      graph.extract_values("采样日期为2026年11月", "date")[0]["value"] == "2026-11"
      and graph.extract_values("The sampling date was November 2, 2026", "date")[0]["value"] == "2026-11-02")
check("U25 correction governs the post-marker value",
      graph._correction_value("溶解氧阈值由5.0 mg/L更正为6.0 mg/L，以此为准",
                              graph.extract_values("溶解氧阈值由5.0 mg/L更正为6.0 mg/L，以此为准", "numeric")) == "6.0")
check("U26 saturation asks the ratio family (度 is not temperature)",
      graph._asked_family(graph.question_concepts("溶解氧饱和度是多少"), "溶解氧饱和度是多少") == "ratio")
check("U27 GBK text decodes without mojibake",
      "溶解氧阈值" in mine._decode_text("溶解氧阈值为6.0 mg/L".encode("gbk")))
nested_pdf = (b"%PDF-1.4\n1 0 obj\n<< /Length 90 /Filter /FlateDecode /DecodeParms << /Predictor 1 >> >>\nstream\n"
              + zlib.compress(b"BT (Dissolved oxygen threshold is 6.0) Tj ET") + b"\nendstream\nendobj\n"
              b"2 0 obj\n<< /Length 40 >>\nstream\nBT (Water temperature is 18) Tj ET\nendstream\nendobj\n%%EOF\n")
check("U28 nested-dict PDF streams both decode",
      "Dissolved oxygen threshold is 6.0" in pdf_text(nested_pdf) and "Water temperature is 18" in pdf_text(nested_pdf),
      pdf_text(nested_pdf))
import zipfile as _zf2
_docx_buf = io.BytesIO() if False else None
import io as _io
_buf = _io.BytesIO()
with _zf2.ZipFile(_buf, "w") as z:
    z.writestr("word/document.xml",
               '<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
               '<w:p><w:r><w:t>溶解氧阈值为6.0 mg/L</w:t></w:r></w:p>'
               '<w:tbl><w:tr><w:tc><w:p><w:r><w:t>水温</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>18°C</w:t></w:r></w:p></w:tc></w:tr></w:tbl>'
               '</w:body></w:document>')
_docx_segs = mine.extract_docx_segments(_buf.getvalue())
check("U29 DOCX table paragraphs are not duplicated as body paragraphs",
      sum(1 for _, t in _docx_segs if "18°C" in t) == 1, str(_docx_segs))
_buf2 = _io.BytesIO()
with _zf2.ZipFile(_buf2, "w") as z:
    z.writestr("xl/workbook.xml", '<?xml version="1.0"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Data" sheetId="7" r:id="rId2"/></sheets></workbook>')
    z.writestr("xl/_rels/workbook.xml.rels", '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId2" Target="worksheets/sheet2.xml"/></Relationships>')
    z.writestr("xl/worksheets/sheet2.xml", '<?xml version="1.0"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
               '<row><c t="inlineStr"><is><t>sampling_date</t></is></c><c t="inlineStr"><is><t>volume_ml</t></is></c></row>'
               '<row><c><v>44927</v></c><c><v>250</v></c></row></sheetData></worksheet>')
_xlsx_segs = mine.extract_xlsx_segments(_buf2.getvalue())
check("U30 XLSX rels sheet name + Excel serial date conversion",
      any(loc.get("sheet") == "Data" and "2023-01-01" in t for loc, t in _xlsx_segs), str(_xlsx_segs))


def run_case(files, questions, contract=None, manifest=None, task_text=None):
    tmp = tempfile.mkdtemp(prefix="zxkb3-")
    inp, out, work = (os.path.join(tmp, d) for d in ("input", "out", "work"))
    os.makedirs(os.path.join(inp, "corpus"))
    for name, content in files.items():
        p = os.path.join(inp, "corpus", name)
        if isinstance(content, bytes):
            open(p, "wb").write(content)
        else:
            open(p, "w", encoding="utf-8").write(content)
    json.dump({"case_id": "SAMPLE-ZXKB-03", "output_contract": contract or {"answers": "x", "gaps": "y"}},
              open(os.path.join(inp, "case.json"), "w", encoding="utf-8"))
    open(os.path.join(inp, "task.md"), "w", encoding="utf-8").write(
        task_text or ("# Task\n\n" + "\n".join("%d. %s" % (i + 1, q) for i, q in enumerate(questions)) + "\n"))
    if manifest is not None:
        json.dump(manifest, open(os.path.join(inp, "manifest.json"), "w", encoding="utf-8"))
    r = subprocess.run([sys.executable, os.path.join(SKILL, "run.py"), "run",
                        "--case", os.path.join(inp, "case.json"), "--task", os.path.join(inp, "task.md"),
                        "--input-dir", inp, "--out-dir", out, "--work-dir", work],
                       capture_output=True, text=True)
    ans = {}
    try:
        ans = {a["question_id"]: a for a in json.load(open(os.path.join(out, "answers.json"), encoding="utf-8"))["answers"]}
    except Exception:
        pass
    res = {}
    try:
        res = json.load(open(os.path.join(out, "result.json"), encoding="utf-8"))
    except Exception:
        pass
    return tmp, inp, out, work, r, res, ans


_, _, _, _, _, _, _a = run_case({"corr.md": "# 更正\n\n溶解氧阈值由5.0 mg/L更正为6.0 mg/L，以此为准。\n"}, ["溶解氧阈值是多少？"])
check("T18 correction old->new governs 6.0 end to end",
      _a["Q1"]["verdict"] == "answered" and "6.0" in _a["Q1"]["direct_answer"], _a["Q1"]["direct_answer"])
_, _, _, _, _, _, _a = run_case({"m.md": "# 记录\n\n计划样本量为100份，实际采集97份。\n"}, ["计划样本量是多少？", "实际采集了多少样本？"])
check("T19 stage-mixed sentence settles both stages correctly",
      "100" in _a["Q1"]["direct_answer"] and "97" in _a["Q2"]["direct_answer"],
      _a["Q1"]["direct_answer"] + " | " + _a["Q2"]["direct_answer"])
_, _, _, _, _, _, _a = run_case({"sites.md": "# 站点\n\n监测站点包括湖滨湿地站、河口站和山地站。\n"}, ["列出全部监测站点名称"])
check("T20 list question answers with every listed item",
      _a["Q1"]["verdict"] == "answered" and all(x in _a["Q1"]["direct_answer"] for x in ("湖滨湿地站", "河口站", "山地站")),
      _a["Q1"]["direct_answer"])
_, _, _, _, _, _, _a = run_case({"s.md": "# 记录\n\n溶解氧饱和度为85%。\n"}, ["溶解氧饱和度是多少？"])
check("T21 saturation percent settles (ratio family)", _a["Q1"]["verdict"] == "answered" and "85" in _a["Q1"]["direct_answer"], _a["Q1"]["direct_answer"])
_tmp, _inp, _out, _work, _r, _res, _a = run_case({"a.md": "# A\n\n溶解氧阈值为6.0 mg/L。\n"}, ["溶解氧阈值是多少？"])
_before = open(os.path.join(_out, "result.json"), "rb").read()
_empty = os.path.join(_tmp, "empty")
os.makedirs(_empty)
_r2 = subprocess.run([sys.executable, os.path.join(SKILL, "run.py"), "run",
                      "--case", os.path.join(_inp, "case.json"), "--task", os.path.join(_inp, "task.md"),
                      "--input-dir", _empty, "--out-dir", _out, "--work-dir", _work],
                     capture_output=True, text=True)
check("T22 mispointed input dir guard preserves good result",
      open(os.path.join(_out, "result.json"), "rb").read() == _before and _r2.returncode == 2 and "GUARD" in _r2.stdout)
_res2 = json.load(open(os.path.join(_out, "result.json"), encoding="utf-8"))
_res2["answers"][0]["direct_answer"] = _res2["answers"][0]["direct_answer"].replace("6.0", "9.9")
json.dump(_res2, open(os.path.join(_out, "result.json"), "w", encoding="utf-8"), ensure_ascii=False)
_v = subprocess.run([sys.executable, os.path.join(SKILL, "run.py"), "verify",
                     "--case", os.path.join(_inp, "case.json"), "--out-dir", _out, "--work-dir", _work],
                    capture_output=True, text=True)
_b = subprocess.run([sys.executable, os.path.join(SKILL, "run.py"), "build",
                     "--case", os.path.join(_inp, "case.json"), "--work-dir", _work, "--out-dir", _out],
                    capture_output=True, text=True)
check("T23 tampered result.json fails verify and build drift gate",
      "SELF_CHECK: FAIL" in _v.stdout and "SELF_CHECK: FAIL" in _b.stdout)
_tmp, _inp, _out, _work, _r, _res, _a = run_case({"a.md": "# A\n\n溶解氧阈值为6.0 mg/L。\n"}, ["溶解氧阈值是多少？"])
_edits = [json.loads(l) for l in open(os.path.join(_work, "agent_edits.jsonl"), encoding="utf-8") if l.strip()]
for _e in _edits:
    _e["action"] = "drop"
open(os.path.join(_work, "agent_edits.jsonl"), "w", encoding="utf-8").write(
    "\n".join(json.dumps(_e, ensure_ascii=False) for _e in _edits) + "\n")
_b = subprocess.run([sys.executable, os.path.join(SKILL, "run.py"), "build",
                     "--case", os.path.join(_inp, "case.json"), "--work-dir", _work, "--out-dir", _out],
                    capture_output=True, text=True)
_a2 = {a["question_id"]: a for a in json.load(open(os.path.join(_out, "answers.json"), encoding="utf-8"))["answers"]}
check("T24 dropping every support unsettles the proposition honestly",
      _a2["Q1"]["verdict"] == "not_in_kb" and "6.0" not in _a2["Q1"]["direct_answer"] and "SELF_CHECK: PASS" in _b.stdout,
      _a2["Q1"]["direct_answer"])
_tmp, _inp, _out, _work, _r, _res, _a = run_case({"a.md": "# A\n\n溶解氧阈值为6.0 mg/L。\n"}, ["溶解氧阈值是多少？"])
_edits = [json.loads(l) for l in open(os.path.join(_work, "agent_edits.jsonl"), encoding="utf-8") if l.strip()]
_edits[0]["action"] = "reword"
_edits[0]["text"] = "溶解氧阈值为999 mg/L。"
open(os.path.join(_work, "agent_edits.jsonl"), "w", encoding="utf-8").write(
    "\n".join(json.dumps(_e, ensure_ascii=False) for _e in _edits) + "\n")
_b = subprocess.run([sys.executable, os.path.join(SKILL, "run.py"), "build",
                     "--case", os.path.join(_inp, "case.json"), "--work-dir", _work, "--out-dir", _out],
                    capture_output=True, text=True)
check("T25 reworded fabrication fails the verify gate", "SELF_CHECK: FAIL" in _b.stdout and _b.returncode == 1)
_, _, _, _, _r, _res, _a = run_case({"a.md": "# A\n\n溶解氧阈值为6.0 mg/L。\n"}, ["溶解氧阈值是多少？"],
                                     contract={"answers": "x", "case_id": "the case id", "sources": "src"})
check("T26 contract case_id/sources fields cannot destroy reserved keys",
      _res.get("case_id") == "SAMPLE-ZXKB-03" and _res.get("sources") == ["a"] and "SELF_CHECK: PASS" in _r.stdout)
_, _, _, _, _, _res, _a = run_case({}, ["溶解氧阈值是多少？"])
check("T27 empty corpus is an honest partial, never complete",
      _res.get("status") == "部分完成" and _a["Q1"]["verdict"] == "not_in_kb")
_, _, _, _, _, _, _a = run_case(
    {"protocol_draft.md": "# 草案\n\n溶解氧阈值为5.0 mg/L。\n", "protocol_final.md": "# 定稿\n\n溶解氧阈值为6.0 mg/L。\n"},
    ["现行协议的溶解氧阈值是多少？"],
    manifest={"aliases": {"现行协议": "protocol_final.md"}, "notes": ["protocol_final supersedes protocol_draft"]})
check("T28 alias + note supersession govern without version numbers",
      _a["Q1"]["verdict"] == "answered" and "6.0" in _a["Q1"]["direct_answer"], _a["Q1"]["direct_answer"])
_, _, _, _, _r, _, _a = run_case({"a.md": "# A\n\n溶解氧阈值为6.0 mg/L。\n"}, [],
                                 task_text="# Task\n\n## Questions\n\n1. 溶解氧阈值\n2. 请给出溶解氧阈值\n")
check("T29 numbered questions without hint words are discovered",
      len(_a) == 2 and _a["Q1"]["verdict"] == "answered", str(list(_a)))
_, _, _, _, _r, _, _a = run_case({"plain.txt": "溶解氧阈值为6.0 mg/L。\n"}, ["溶解氧阈值是多少？"])
check("T30 headingless plain text still carries paragraph locators",
      "SELF_CHECK: PASS" in _r.stdout and all(cit.get("locator") for c in _a["Q1"]["claims"] for cit in c["citations"]))

# ---- v3 core-depth regressions ----------------------------------------
check("U31 unit-normalized equality (6000 μg/L == 6.0 mg/L)",
      graph._values_compatible("numeric", "6000", "6.0", "μg/l", "mg/l")
      and not graph._values_compatible("numeric", "6000", "6.5", "μg/l", "mg/l"))
check("U32 bounds: point satisfying a bound is compatible, bound extraction keeps the marker",
      graph._values_compatible("numeric", "≥6.0", "6.8", "mg/l", "mg/l")
      and not graph._values_compatible("numeric", "≥6.0", "5.0", "mg/l", "mg/l")
      and graph.extract_values("溶解氧不得低于6.0 mg/L", "numeric")[0]["value"] == "≥6.0")
check("U33 detection limit is a bound answer, never the limit value",
      graph.extract_values("样品中铅未检出，检出限为0.01 mg/L", "numeric")[0]["value"] == "<0.01")
check("U34 operation arithmetic (sum/ratio/share/pct_change)",
      graph.compute_operation("sum", [{"label": "a", "value": "30", "norm_value": 30.0, "norm_unit": "count"},
                                      {"label": "b", "value": "40", "norm_value": 40.0, "norm_unit": "count"}], "")[0] == "70"
      and graph.compute_operation("ratio", [{"label": "actual", "value": "100", "norm_value": 100.0, "norm_unit": "count"},
                                            {"label": "planned", "value": "80", "norm_value": 80.0, "norm_unit": "count"}],
                                  "实际是计划的几倍")[0] == "1.25"
      and graph.compute_operation("pct_change", [{"label": "__from__", "value": "80", "norm_value": 80.0, "norm_unit": "%"},
                                                 {"label": "__to__", "value": "90", "norm_value": 90.0, "norm_unit": "%"}],
                                  "合格率增幅")[0] == "12.5")
check("U35 date granularity trims to the asked unit",
      graph._date_granularity("采样日期是哪一年", "2026-11-02") == "2026"
      and graph._date_granularity("采样日期是几月", "2026-11-02") == "2026-11")
check("U36 english phrase concept (dissolved oxygen is one concept)",
      "溶解氧" in [c["concept"] for c in graph.question_concepts("What is the dissolved oxygen threshold?")])

_, _, _, _, _, _, _a = run_case({"m.md": "# 记录\n\n监测期间溶解氧为6.8 mg/L。\n"}, ["溶解氧阈值是多少？"])
check("T31 measured value does not settle a threshold (facet binding)",
      _a["Q1"]["verdict"] == "not_in_kb", _a["Q1"]["direct_answer"])
_, _, _, _, _, _, _a = run_case({"m.md": "# 记录\n\n溶解氧报告共12页，阈值见附件说明。\n"}, ["溶解氧阈值是多少？"])
check("T32 bare page number in another clause does not settle (clause binding)",
      _a["Q1"]["verdict"] == "not_in_kb", _a["Q1"]["direct_answer"])
_, _, _, _, _, _, _a = run_case({"m.md": "# 记录\n\n总氮阈值为1.0 mg/L。溶解氧监测按计划开展。\n"}, ["溶解氧阈值是多少？"])
check("T33 other quantity's threshold does not settle (subject binding)",
      _a["Q1"]["verdict"] == "not_in_kb", _a["Q1"]["direct_answer"])
_, _, _, _, _, _, _a = run_case({"a.md": "# A\n\n溶解氧阈值为6.0 mg/L。\n", "b.md": "# B\n\n溶解氧阈值为6000 μg/L。\n"}, ["溶解氧阈值是多少？"])
check("T34 unit-equivalent values agree, no false conflict",
      _a["Q1"]["verdict"] == "answered" and "6.0" in _a["Q1"]["direct_answer"], _a["Q1"]["direct_answer"])
_, _, _, _, _, _, _a = run_case({"a.md": "# A\n\n溶解氧阈值为6000 μg/L。\n"}, ["溶解氧阈值是多少 mg/L？"])
check("T35 asked-unit conversion answers 6 mg/L with the original noted",
      _a["Q1"]["verdict"] == "answered" and "6 mg/L" in _a["Q1"]["direct_answer"] and "6000" in _a["Q1"]["direct_answer"],
      _a["Q1"]["direct_answer"])
_, _, _, _, _, _, _a = run_case({"a.md": "# A\n\n样品中铅未检出，检出限为0.01 mg/L。\n"}, ["铅浓度是多少？"])
check("T36 not-detected answers below the detection limit, not 0.01 as a value",
      _a["Q1"]["verdict"] == "answered" and "未检出" in _a["Q1"]["direct_answer"], _a["Q1"]["direct_answer"])
_, _, _, _, _, _, _a = run_case({"a.md": "# A\n\n除河口站外，其余站点水温均为18°C。\n"}, ["河口站水温是多少？", "各站点水温是多少？"])
check("T37 exception clause excludes the asked station, general answer notes it",
      _a["Q1"]["verdict"] == "not_in_kb" and _a["Q2"]["verdict"] == "answered" and "除河口站外" in _a["Q2"]["direct_answer"],
      _a["Q1"]["direct_answer"] + " | " + _a["Q2"]["direct_answer"])
_, _, _, _, _, _, _a = run_case({"a.md": "# A\n\n协议规定溶解氧不得低于6.0 mg/L。\n"}, ["溶解氧阈值是多少？"])
check("T38 lower-bound requirement answers as a bound",
      _a["Q1"]["verdict"] == "answered" and "不低于 6.0" in _a["Q1"]["direct_answer"], _a["Q1"]["direct_answer"])
_, _, _, _, _, _, _a = run_case({"proto_v2.md": "# 协议\n\n溶解氧阈值为6.5 mg/L。\n"}, ["协议v3规定的溶解氧阈值是多少？"])
check("T39 nonexistent version premise is corrected, not answered from v2",
      _a["Q1"]["verdict"] == "not_in_kb" and "前提纠正" in _a["Q1"]["direct_answer"], _a["Q1"]["direct_answer"])
_, _, _, _, _, _, _a = run_case({"a.md": "# A\n\n湖滨站采集样本30份。\n", "b.md": "# B\n\n河口站采集样本40份。\n",
                                 "c.md": "# C\n\n山地站采集样本50份。\n"}, ["三个站点合计采集了多少样本？"])
check("T40 cross-document sum computes 120 with operand citations",
      _a["Q1"]["verdict"] == "answered" and "120" in _a["Q1"]["direct_answer"]
      and any(c.get("layer") == "synthesized" and c.get("operation") == "sum" for c in _a["Q1"]["claims"]),
      _a["Q1"]["direct_answer"])
_, _, _, _, _, _, _a = run_case({"a.md": "# A\n\n计划样本量为80份，实际采集样本100份。合格率由80%提升到90%。\n"},
                                ["实际采集样本量是计划样本量的几倍？", "合格率提升了多少个百分点？", "合格率的增幅是多少？"])
check("T41 ratio / percentage points / percent change are distinguished",
      "1.25" in _a["Q1"]["direct_answer"] and "10 百分点" in _a["Q2"]["direct_answer"] and "12.5" in _a["Q3"]["direct_answer"],
      " | ".join(_a[k]["direct_answer"] for k in ("Q1", "Q2", "Q3")))
_, _, _, _, _, _, _a = run_case({"a.md": "# A\n\n夏季水温为28°C，冬季水温为8°C。\n"}, ["水温是多少？"])
check("T42 condition contrast presents both conditioned values",
      _a["Q1"]["verdict"] == "answered" and "夏季 28" in _a["Q1"]["direct_answer"] and "冬季 8" in _a["Q1"]["direct_answer"],
      _a["Q1"]["direct_answer"])
_, _, _, _, _, _, _a = run_case({"proto.md": "# 协议\n\n溶解氧阈值为6.5 mg/L。\n",
                                 "corr1.md": "# 更正通知（2026-01-05）\n\n更正：溶解氧阈值更正为6.0 mg/L，以此为准。\n",
                                 "corr2.md": "# 再次更正通知（2026-03-10）\n\n再次更正：溶解氧阈值更正为5.5 mg/L，此前更正作废，以此为准。\n"},
                                ["溶解氧阈值是多少？"])
check("T43 correction-of-correction: latest correction governs, old values annotated",
      _a["Q1"]["verdict"] == "answered" and "5.5" in _a["Q1"]["direct_answer"] and "已被更正" in _a["Q1"]["direct_answer"],
      _a["Q1"]["direct_answer"])
_, _, _, _, _, _, _a = run_case({"a.md": "# A\n\n第一次采样日期为2026-05-01。\n", "b.md": "# B\n\n第二次采样日期为2026-03-15。\n",
                                 "c.md": "# C\n\n第三次采样日期为2026-08-20。\n"}, ["按时间顺序列出三次采样日期"])
check("T44 timeline orders dates across documents",
      _a["Q1"]["verdict"] == "answered" and _a["Q1"]["direct_answer"].index("2026-03-15") < _a["Q1"]["direct_answer"].index("2026-08-20"),
      _a["Q1"]["direct_answer"])
_, _, _, _, _, _, _a = run_case({"a.md": "# A\n\n计划样本量为100份。实际采集样本97份。\n"}, ["样本量是多少？"])
check("T45 stage-unspecified question presents planned and actual, no silent pick",
      _a["Q1"]["verdict"] == "answered" and "计划 100" in _a["Q1"]["direct_answer"] and "实际 97" in _a["Q1"]["direct_answer"],
      _a["Q1"]["direct_answer"])
_, _, _, _, _, _, _a = run_case({"a.md": "# A\n\n溶解氧阈值与总氮阈值分别为6.0 mg/L和1.0 mg/L。\n"},
                                ["溶解氧阈值是多少？", "总氮阈值是多少？"])
check("T46 respectively binds values positionally",
      "6.0" in _a["Q1"]["direct_answer"] and "1.0" in _a["Q2"]["direct_answer"],
      _a["Q1"]["direct_answer"] + " | " + _a["Q2"]["direct_answer"])
_tmp, _inp, _out, _work, _r, _res, _a = run_case({"a.md": "# A\n\n溶解氧阈值为6.0 mg/L。\n", "b.md": "# B\n\n溶解氧阈值为7.0 mg/L。\n"},
                                                 ["溶解氧阈值是多少？"])
check("T47 conflict presents both sides with provenance and adjudication attempts",
      _a["Q1"]["verdict"] == "conflicting_evidence" and "证据冲突" in _a["Q1"]["direct_answer"]
      and bool(_a["Q1"]["propositions"][0].get("conflict_basis")),
      _a["Q1"]["direct_answer"])
# tamper with the adjudication: settle the conflict by hand in both files
for _fn in ("result.json", "answers.json"):
    _doc = json.load(open(os.path.join(_out, _fn), encoding="utf-8"))
    _ans = _doc["answers"][0]
    _ans["verdict"] = "answered"
    _ans["propositions"][0]["status"] = "settled"
    _ans["propositions"][0]["answer_value"] = "6.0"
    _ans["propositions"][0]["conflicting_values"] = []
    json.dump(_doc, open(os.path.join(_out, _fn), "w", encoding="utf-8"), ensure_ascii=False)
_v = subprocess.run([sys.executable, os.path.join(SKILL, "run.py"), "verify",
                     "--case", os.path.join(_inp, "case.json"), "--out-dir", _out, "--work-dir", _work],
                    capture_output=True, text=True)
check("T48 hand-settled conflict fails verify (counter-evidence without warrant / direct drift)",
      "SELF_CHECK: FAIL" in _v.stdout)
_, _, _, _, _, _, _a = run_case({"p_v1.md": "# 协议\n\n溶解氧阈值为5.0 mg/L。\n", "p_v2.md": "# 协议\n\n溶解氧阈值为6.5 mg/L。\n"},
                                ["协议v1规定的溶解氧阈值是多少？", "现行溶解氧阈值是多少？"])
check("T49 version-specific question answers from that version only",
      "5.0" in _a["Q1"]["direct_answer"] and "6.5" in _a["Q2"]["direct_answer"],
      _a["Q1"]["direct_answer"] + " | " + _a["Q2"]["direct_answer"])
_, _, _, _, _, _, _a = run_case({"a.md": "# A\n\n叶绿素a的p<0.05，差异显著。\n"}, ["叶绿素a的p值是多少？"])
check("T50 p< bound reads as less-than, not as not-detected",
      _a["Q1"]["verdict"] == "answered" and "小于 0.05" in _a["Q1"]["direct_answer"], _a["Q1"]["direct_answer"])
_, _, _, _, _, _, _a = run_case({"a.md": "# A\n\nSite A collected 30 samples. Site B collected 40 samples.\n"},
                                ["What is the total number of samples collected?"])
check("T51 english sum over same-document operands computes 70",
      _a["Q1"]["verdict"] == "answered" and "70" in _a["Q1"]["direct_answer"], _a["Q1"]["direct_answer"])

# v3 acceptance-return fix: result.json directAnswers is scored text,
# so editing it alone (answers.json + claims untouched) must fail.
_tmp, _inp, _out, _work, _r, _res, _a = run_case({"a.md": "# A\n\n溶解氧阈值为6.0 mg/L。\n"}, ["溶解氧阈值是多少？"],
                                                  contract={"answers": "x", "directAnswers": "y", "gaps": "z"})
_doc = json.load(open(os.path.join(_out, "result.json"), encoding="utf-8"))
_doc["directAnswers"][0]["direct_answer"] = _doc["directAnswers"][0]["direct_answer"].replace("6.0 mg/L", "6.0  mg/L") + " \n"
json.dump(_doc, open(os.path.join(_out, "result.json"), "w", encoding="utf-8"), ensure_ascii=False)
_v_ws = subprocess.run([sys.executable, os.path.join(SKILL, "run.py"), "verify",
                        "--case", os.path.join(_inp, "case.json"), "--out-dir", _out, "--work-dir", _work],
                       capture_output=True, text=True)
_doc["directAnswers"][0]["direct_answer"] = _doc["directAnswers"][0]["direct_answer"].replace("6.0", "9.9")
json.dump(_doc, open(os.path.join(_out, "result.json"), "w", encoding="utf-8"), ensure_ascii=False)
_tampered = open(os.path.join(_out, "result.json"), "rb").read()
_v = subprocess.run([sys.executable, os.path.join(SKILL, "run.py"), "verify",
                     "--case", os.path.join(_inp, "case.json"), "--out-dir", _out, "--work-dir", _work],
                    capture_output=True, text=True)
_b = subprocess.run([sys.executable, os.path.join(SKILL, "run.py"), "build",
                     "--case", os.path.join(_inp, "case.json"), "--work-dir", _work, "--out-dir", _out],
                    capture_output=True, text=True)
check("T52 result-only directAnswers tamper (6.0->9.9) fails verify+build naming Q1 drift; whitespace-only edit passes",
      "SELF_CHECK: PASS" in _v_ws.stdout
      and _v.returncode == 1 and "Q1 result directAnswers direct_answer drift vs answers.json" in _v.stdout
      and _b.returncode == 1 and "SELF_CHECK: FAIL" in _b.stdout
      and open(os.path.join(_out, "result.json"), "rb").read() == _tampered)

# v4 version-contrast fixes: v3's depth hardening over-tightened four
# mechanisms (score fell 66.67 -> 64.67). Each check below failed on v3.
_, _, _, _, _, _, _a = run_case({"a.md": "# A\n\n溶解氧阈值经修订后，现为6.0 mg/L。\n"}, ["溶解氧阈值是多少？"])
check("T53 facet in preceding clause still binds （阈值经修订后，现为6.0)",
      _a["Q1"]["verdict"] == "answered" and "6.0" in _a["Q1"]["direct_answer"], _a["Q1"]["direct_answer"])
_, _, _, _, _, _, _a = run_case({"a.md": "# A\n\n溶解氧浓度为6.8 mg/L，阈值为6.0 mg/L。\n"}, ["溶解氧阈值是多少？"])
check("T54 facet-clause value governs over measured value in same sentence",
      _a["Q1"]["verdict"] == "answered" and "6.0" in _a["Q1"]["direct_answer"], _a["Q1"]["direct_answer"])
_, _, _, _, _, _, _a = run_case({"a.md": "# A\n\n溶解氧阈值见表1。表1列出溶解氧6.0 mg/L。\n"}, ["溶解氧阈值是多少？"])
check("T55 cross-sentence table reference settles via chunk binding",
      _a["Q1"]["verdict"] == "answered" and "6.0" in _a["Q1"]["direct_answer"], _a["Q1"]["direct_answer"])
_, _, _, _, _, _, _a = run_case({"a.md": "# A\n\n总氮阈值为1.0 mg/L。溶解氧为6.8 mg/L。\n"}, ["溶解氧阈值是多少？"])
check("T56 chunk binding does not borrow another subject's facet",
      _a["Q1"]["verdict"] == "not_in_kb", _a["Q1"]["direct_answer"])
_, _, _, _, _, _, _a = run_case({"a.md": "# A\n\n第3次监测水温为18°C。第2组样本量为50份。\n"},
                                ["第3次监测的水温是多少？", "第2组样本量是多少？"])
check("T57 ordinals 第3次/第2组 are not version premises",
      _a["Q1"]["verdict"] == "answered" and "18" in _a["Q1"]["direct_answer"]
      and _a["Q2"]["verdict"] == "answered" and "50" in _a["Q2"]["direct_answer"],
      _a["Q1"]["direct_answer"] + " | " + _a["Q2"]["direct_answer"])
_, _, _, _, _r58, _, _a = run_case({"a.md": "# A\n\n平均水温为17.5°C。夏季水温28°C，冬季水温8°C。\n"}, ["平均水温是多少？"])
check("T58 stated average governs over recomputation from seasonal parts",
      _a["Q1"]["verdict"] == "answered" and "17.5" in _a["Q1"]["direct_answer"]
      and "SELF_CHECK: PASS" in _r58.stdout, _a["Q1"]["direct_answer"])
_, _, _, _, _, _, _a = run_case({"a.md": "# A\n\n湖滨站采集30份，河口站采集40份，山地站采集27份。\n"},
                                ["三个站点合计采集了多少样本？"])
check("T59 station-labelled operands sum without repeating the subject word",
      _a["Q1"]["verdict"] == "answered" and "97" in _a["Q1"]["direct_answer"], _a["Q1"]["direct_answer"])
_, _, _, _, _, _, _a = run_case({"a.md": "# A\n\n总氮浓度为1.0 mg/L，溶解氧为6.0 mg/L。\n"}, ["溶解氧是总氮的几倍？"])
check("T60 ratio orders operands by subject mention order (6, not 0.167)",
      _a["Q1"]["verdict"] == "answered" and "6 倍" in _a["Q1"]["direct_answer"], _a["Q1"]["direct_answer"])
_, _, _, _, _, _, _a = run_case({"a.md": "# A\n\n溶解氧阈值不得低于6.0 mg/L。\n",
                                 "b.md": "# B\n\n溶解氧阈值不得低于6.5 mg/L。\n"}, ["溶解氧阈值是多少？"])
check("T61 different same-direction bounds conflict (≥6.0 vs ≥6.5)",
      _a["Q1"]["verdict"] == "conflicting_evidence", _a["Q1"]["direct_answer"])
_, _, _, _, _, _, _a = run_case({"protocol_v1.md": "# 协议\n\n溶解氧阈值为6.5 mg/L。\n",
                                 "corr1.md": "# 更正通知（2026-01-10）\n\n更正：溶解氧阈值由6.5更正为6.0 mg/L。\n",
                                 "corr2.md": "# 再次更正\n\n再次更正：溶解氧阈值更正为5.5 mg/L。\n"},
                                ["溶解氧阈值是多少？"])
check("T62 undated correction clashing with dated chain surfaces as conflict",
      _a["Q1"]["verdict"] == "conflicting_evidence", _a["Q1"]["direct_answer"])
_, _, _, _, _, _, _a = run_case({"a.md": "# A\n\n计划湖滨站采集30份，实际湖滨站采集28份，实际河口站采集40份。\n"},
                                ["实际合计采集了多少样本？"])
check("T63 stage-named sum counts only that stage (68, not 98)",
      _a["Q1"]["verdict"] == "answered" and "68" in _a["Q1"]["direct_answer"], _a["Q1"]["direct_answer"])

# v5 last-attempt fixes: every check below failed on v4 (wrong answer,
# honest miss on a stated fact, or SELF_CHECK FAIL on a correct answer).
_, _, _, _, _r64, _, _a = run_case({"a.md": "# 说明\n\n溶解氧阈值见附表说明。\n\n该值为6.0 mg/L。\n"}, ["溶解氧阈值是多少？"])
check("T64 cross-paragraph anaphora binds previous chunk and passes verify",
      _a["Q1"]["verdict"] == "answered" and "6.0" in _a["Q1"]["direct_answer"]
      and "SELF_CHECK: PASS" in _r64.stdout, _a["Q1"]["direct_answer"])
_, _, _, _, _, _, _a = run_case({"a.md": "# 说明\n\n溶解氧阈值见附表说明。\n\n溶解氧为6.0 mg/L。\n"}, ["溶解氧阈值是多少？"])
check("T65 bare measured value in next paragraph does not borrow the binding",
      _a["Q1"]["verdict"] == "not_in_kb", _a["Q1"]["direct_answer"])
_, _, _, _, _r66, _, _a = run_case({"a.md": "# 协议\n\n样品在冷藏条件下保存，其温度为4°C。湖水温度为18°C。\n"},
                                   ["保存温度是多少？", "水温是多少？"])
check("T66 distant storage modifier settles and passes verify (v4 SELF_CHECK FAIL)",
      _a["Q1"]["verdict"] == "answered" and "4" in _a["Q1"]["direct_answer"]
      and _a["Q2"]["verdict"] == "answered" and "18" in _a["Q2"]["direct_answer"]
      and "SELF_CHECK: PASS" in _r66.stdout, _a["Q1"]["direct_answer"] + " | " + _a["Q2"]["direct_answer"])
_, _, _, _, _, _, _a = run_case({"a.md": "# 记录\n\n水温为-5°C。\n"}, ["水温是多少？"])
check("T67 negative value keeps its sign (-5, not 5)",
      _a["Q1"]["verdict"] == "answered" and "-5" in _a["Q1"]["direct_answer"], _a["Q1"]["direct_answer"])
_, _, _, _, _, _, _a = run_case({"a.md": "# 记录\n\n铅浓度为1.2e-3 mg/L。\n"}, ["铅浓度是多少？"])
check("T68 exponent notation is one value (1.2e-3, not 1)",
      _a["Q1"]["verdict"] == "answered" and "1.2e-3" in _a["Q1"]["direct_answer"], _a["Q1"]["direct_answer"])
_, _, _, _, _, _, _a = run_case({"a.md": "# 记录\n\n第1组水温为18°C，第2组水温为20°C。\n"},
                                ["第2组水温是多少？", "水温是多少？"])
check("T69 group label binds its own value; plain question gets a labelled composite",
      _a["Q1"]["verdict"] == "answered" and "20" in _a["Q1"]["direct_answer"]
      and _a["Q2"]["verdict"] == "answered" and "第1组" in _a["Q2"]["direct_answer"] and "第2组" in _a["Q2"]["direct_answer"],
      _a["Q1"]["direct_answer"] + " | " + _a["Q2"]["direct_answer"])
_, _, _, _, _, _, _a = run_case({"a.md": "# 记录\n\n处理前溶解氧为5.0 mg/L，处理后溶解氧为6.0 mg/L。\n"},
                                ["处理后溶解氧提高了多少？", "处理后溶解氧提高到多少？"])
check("T70 change amount computes the diff; raise-to asks the final value",
      _a["Q1"]["verdict"] == "answered" and "1" in _a["Q1"]["direct_answer"]
      and _a["Q2"]["verdict"] == "answered" and "6.0" in _a["Q2"]["direct_answer"],
      _a["Q1"]["direct_answer"] + " | " + _a["Q2"]["direct_answer"])
_, _, _, _, _, _, _a = run_case({"a.md": "# 记录\n\n进水温度为20°C。出水温度为22°C。\n"}, ["出水温度是多少？"])
check("T71 inlet temperature does not contradict outlet temperature",
      _a["Q1"]["verdict"] == "answered" and "22" in _a["Q1"]["direct_answer"], _a["Q1"]["direct_answer"])
_, _, _, _, _, _, _a = run_case({"a.md": "# 记录\n\n溶解氧为6.8 mg/L，总氮为1.2 mg/L。\n"},
                                ["溶解氧浓度是多少？", "总氮浓度是多少？", "溶解氧阈值是多少？"])
check("T72 bare measured value states its concentration but never a threshold",
      _a["Q1"]["verdict"] == "answered" and "6.8" in _a["Q1"]["direct_answer"]
      and _a["Q2"]["verdict"] == "answered" and "1.2" in _a["Q2"]["direct_answer"]
      and _a["Q3"]["verdict"] == "not_in_kb",
      _a["Q1"]["direct_answer"] + " | " + _a["Q2"]["direct_answer"] + " | " + _a["Q3"]["direct_answer"])
_, _, _, _, _, _, _a = run_case({"a.md": "# 记录\n\n水温不是18°C，而是17°C。\n"}, ["水温是多少？"])
check("T73 contrastive negation affirms the post-contrast value (17, not a miss)",
      _a["Q1"]["verdict"] == "answered" and "17" in _a["Q1"]["direct_answer"], _a["Q1"]["direct_answer"])
_, _, _, _, _r74, _, _a = run_case({"a.md": "# 结果表\n\n| 站点 | 样本量 |\n|---|---|\n| 湖滨站 | 30 |\n| 河口站 | 40 |\n"},
                                   ["湖滨站样本量是多少？", "两个站点合计样本量是多少？"])
check("T74 markdown table rows bind label+header and sum as operands",
      _a["Q1"]["verdict"] == "answered" and "30" in _a["Q1"]["direct_answer"]
      and _a["Q2"]["verdict"] == "answered" and "70" in _a["Q2"]["direct_answer"]
      and "SELF_CHECK: PASS" in _r74.stdout, _a["Q1"]["direct_answer"] + " | " + _a["Q2"]["direct_answer"])
_, _, _, _, _, _, _a = run_case({"a.md": "# 结果\n\n组间差异P<0.05。\n"}, ["p值是多少？"])
check("T75 uppercase P<0.05 settles a bare p-value question",
      _a["Q1"]["verdict"] == "answered" and "0.05" in _a["Q1"]["direct_answer"], _a["Q1"]["direct_answer"])
_, _, _, _, _, _, _a = run_case({"a.md": "# 记录\n\n样本量为九十七份。\n"}, ["样本量是多少？"])
check("T76 chinese numeral with measure word is a value （九十七份 = 97)",
      _a["Q1"]["verdict"] == "answered" and "97" in _a["Q1"]["direct_answer"], _a["Q1"]["direct_answer"])
_, _, _, _, _, _, _a = run_case({"a.md": "# 协议\n\n溶解氧阈值不低于6.0 mg/L且不高于8.0 mg/L。\n"}, ["溶解氧阈值是多少？"])
check("T77 compound bounds keep both ends (6.0-8.0, not only ≥6.0)",
      _a["Q1"]["verdict"] == "answered" and "6.0-8.0" in _a["Q1"]["direct_answer"], _a["Q1"]["direct_answer"])
_, _, _, _, _, _, _a = run_case({"a.md": "# 记录\n\n上午采集30份。下午采集40份。\n"}, ["全天合计采集了多少样本？"])
check("T78 time-of-day labels are sum operands （上午/下午 = 70)",
      _a["Q1"]["verdict"] == "answered" and "70" in _a["Q1"]["direct_answer"], _a["Q1"]["direct_answer"])
_, _, _, _, _, _, _a = run_case({"a.md": "# 协议\n\n溶氧量下限为6.0 mg/L。\n"}, ["溶解氧阈值是多少？"])
check("T79 synonym subject + lower-limit facet settles as a bound （溶氧量下限）",
      _a["Q1"]["verdict"] == "answered" and "6.0" in _a["Q1"]["direct_answer"], _a["Q1"]["direct_answer"])
_, _, _, _, _, _, _a = run_case({"a.md": "# 记录\n\n三次水温分别为18°C、20°C和22°C。\n"}, ["平均水温是多少？"])
check("T80 run count 三次 is not a temperature operand (mean 20)",
      _a["Q1"]["verdict"] == "answered" and "20" in _a["Q1"]["direct_answer"], _a["Q1"]["direct_answer"])

print("\n%d/%d passed" % (sum(PASS), len(PASS)))
sys.exit(0 if all(PASS) else 1)
