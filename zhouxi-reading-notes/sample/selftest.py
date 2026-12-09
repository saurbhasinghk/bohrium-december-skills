#!/usr/bin/env python3
"""Self-test for zhouxi-reading-notes. Constructed sample only.

Covers: negation conclusion, substring trap, page/year provenance,
encoding damage (GBK + corrupt bytes + corrupt PDF), duplicate
annotations, missing context, PDF annotation layer, determinism,
agent_flat build, empty-input partial fallback, platform layout
(skill copied to an independent dir, run from a foreign cwd).
"""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)
PASS = []


def check(name, cond, detail=""):
    PASS.append((name, bool(cond), detail))
    print(("PASS " if cond else "FAIL ") + name + (f" — {detail}" if detail else ""))


def run(cmd, cwd=None):
    return subprocess.run(cmd, shell=True, cwd=cwd, capture_output=True,
                          text=True)


def make_pdf(path):
    text = "Hydrothermal carbon fixation rate reached 18.6 mmol in 2023."
    content = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET"
    objs = []
    objs.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objs.append(b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>")
    objs.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                b"/Contents 4 0 R /Annots [5 0 R] >>")
    stream = content.encode()
    objs.append(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream))
    objs.append(b"<< /Type /Annot /Subtype /Highlight /Rect [72 712 400 728] "
                b"/Contents (key number) >>")
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (i, body)
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    for off in offsets:
        out += b"%010d 00000 n \n" % off
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF" % (
        len(objs) + 1, xref)
    with open(path, "wb") as fh:
        fh.write(out)


def main():
    tmp = tempfile.mkdtemp(prefix="zx-selftest-")
    inp = os.path.join(tmp, "input")
    shutil.copytree(os.path.join(HERE, "input"), inp)
    # encoding damage + GBK + corrupt PDF + synthetic real PDF
    with open(os.path.join(inp, "gbk-note.txt"), "wb") as fh:
        fh.write("热液区采样记录（2022）\n作者：王岚\n"
                 "采样站位固碳速率平均为 7.2 mmol。\n".encode("gbk"))
    with open(os.path.join(inp, "damaged.txt"), "wb") as fh:
        fh.write(b"\xff\xff\xfe\x80\x81 damaged \x9f\xff end")
    with open(os.path.join(inp, "corrupt.pdf"), "wb") as fh:
        fh.write(b"%PDF-1.4 broken \xff\xfe not a pdf")
    make_pdf(os.path.join(inp, "paper.pdf"))
    work, out = os.path.join(tmp, "work"), os.path.join(tmp, "out")
    case = os.path.join(HERE, "case.json")
    build_py = os.path.join(SKILL, "triad_build.py")
    r = run(f"python3 {build_py} run-case --input-dir {inp} --work {work} "
            f"--out-dir {out} --case {case}")
    print(r.stdout)
    check("run-case exit 0", r.returncode == 0, r.stderr[-300:])
    result = json.load(open(os.path.join(out, "result.json")))
    triads = {t["triad_id"]: t for t in result["triads"]}

    check("case_id present", result["case_id"] == "zhouxi-sample-case-001")
    check("all contract fields present",
          all(f in result for f in result["output_contract_fields"]))
    check("mystery_field honestly unfilled",
          result["mystery_field"] is None and
          result["unfilled_contract_fields"] == ["mystery_field"])
    check("status partial due to unfilled+failures",
          result["status"] == "部分完成")

    neg = [t for t in triads.values() if "并未提高" in t["claim"]]
    check("negation conclusion adopted with condition",
          neg and neg[0]["verdict"] == "采纳-条件限定" and
          neg[0]["claim_direction"] == "negative")
    trap = [t for t in triads.values() if "提高率" in t["claim"]]
    check("substring trap contested, verdict rejected",
          trap and trap[0]["evidence"]["anchor_status"] == "contested" and
          trap[0]["verdict"] == "驳回-与原文矛盾")
    dup = [t for t in triads.values() if t["duplicate_count"] >= 3]
    check("duplicate annotations merged (export x2 + alias mark)",
          bool(dup), str([t["duplicate_count"] for t in triads.values()]))
    missing = [t for t in triads.values() if t["verdict"] == "无法定位-已结案"]
    check("missing context closed, not pending",
          bool(missing) and all(t["conclusion"] for t in missing))
    check("every triad has closed verdict + conclusion",
          all(t["verdict"] in ("采纳-证据充分", "采纳-条件限定",
                               "存疑-证据冲突", "驳回-与原文矛盾",
                               "无法定位-已结案") and t["conclusion"]
              for t in triads.values()))
    check("page/year provenance on anchored triads",
          any(t["evidence"]["page"] == 2 and t["evidence"]["year"] == 2023
              for t in triads.values()))
    drift = [t for t in triads.values()
             if t["evidence"]["anchor_status"] == "reanchored"]
    check("drifted quote reanchored", bool(drift))
    fails = result["failures_and_recovery"]
    check("corrupt PDF recorded as failure",
          any(f["file"] == "corrupt.pdf" for f in fails), str(fails))
    enc = {f["file"]: f.get("encoding")
           for f in result["operation_evidence"]["files"]}
    check("GBK file decoded as gb18030", enc.get("gbk-note.txt") == "gb18030",
          str(enc))
    check("damaged file did not crash pipeline",
          os.path.exists(os.path.join(out, "result.json")))
    pdf_ann = [a for a in result["annotations"]
               if a.get("source_file") == "paper.pdf"]
    check("PDF annotation layer extracted", bool(pdf_ann), str(pdf_ann))
    graph = result["concept_graph"]
    check("concept graph edges all carry basis",
          graph["edge_count"] > 0 and
          all(e["basis"] for e in graph["edges"]))
    check("promotes edge direction correct",
          any(e["source"] == "硫氧化菌" and e["relation"] == "promotes"
              for e in graph["edges"]), str(graph["edges"]))
    check("recall cards have cloze, back and schedule",
          result["recall_cards"] and all(
              c["front_cloze"] and c["back_claim"] and
              c["review_intervals_days"] == [1, 3, 7, 16, 35]
              for c in result["recall_cards"]))
    ans = {a["qid"]: a for a in result["case_questions"]}
    check("case q1 answered with 18.6", ans["cq001"]["status"] == "answered"
          and "18.6" in ans["cq001"]["answer"])
    check("case q2 negation answered", ans["cq002"]["status"] == "answered"
          and "并未提高" in ans["cq002"]["answer"])
    check("case q3 library facts computed",
          ans["cq003"]["status"] == "answered" and
          "重复" in ans["cq003"]["answer"])
    check("case q4 unanswerable honestly",
          ans["cq004"]["status"] == "unanswerable")
    check("duplicate files detected",
          len(result["version_and_alias_relations"]["duplicates"]) == 1)
    check("alias consolidated",
          result["version_and_alias_relations"]["merged_documents"] ==
          [{"doc_id": "hydrothermal-alias",
            "merged_into": "hydrothermal-carbon"}])

    # determinism
    out2 = os.path.join(tmp, "out2")
    run(f"python3 {build_py} run-case --input-dir {inp} "
        f"--work {os.path.join(tmp, 'work2')} --out-dir {out2} --case {case}")
    same = all(open(os.path.join(out, f), "rb").read() ==
               open(os.path.join(out2, f), "rb").read()
               for f in ("result.json", "triads.json", "digest.md",
                         "concept-graph.json"))
    check("deterministic rerun byte-identical", same)

    # agent_flat build path
    flat_path = os.path.join(work, "agent_flat.json")
    flat = json.load(open(flat_path))
    check("agent_flat lists contested/unlocated items", bool(flat["items"]))
    for item in flat["items"]:
        item["agent_value"] = "Agent 复核结论：已对照原文确认。"
    json.dump(flat, open(flat_path, "w"), ensure_ascii=False)
    r = run(f"python3 {build_py} build --work {work} --out-dir {out} "
            f"--case {case}")
    check("build with agent_flat exit 0", r.returncode == 0, r.stdout[-200:])
    result = json.load(open(os.path.join(out, "result.json")))
    check("agent override merged + change_log",
          any(t["agent_conclusion_override"] for t in result["triads"]) and
          result["change_log"])
    r = run(f"python3 {build_py} verify --out-dir {out} --case {case}")
    check("verify PASS", r.returncode == 0 and "SELF_CHECK: PASS" in r.stdout)

    # empty-input partial fallback: never zero artifacts
    empty_in = os.path.join(tmp, "empty")
    os.makedirs(empty_in)
    r = run(f"python3 {build_py} run-case --input-dir {empty_in} "
            f"--work {os.path.join(tmp, 'ew')} --out-dir {os.path.join(tmp, 'eo')} "
            f"--case {case}")
    check("empty input still writes result.json",
          os.path.exists(os.path.join(tmp, "eo", "result.json")))
    eres = json.load(open(os.path.join(tmp, "eo", "result.json")))
    check("empty input status honest", eres["status"] in ("无法判断", "部分完成"),
          eres["status"])

    # platform layout: skill in independent dir, foreign cwd, fresh shell
    skill_copy = os.path.join(tmp, "skills", "weekly-skill")
    os.makedirs(skill_copy)
    for name in ("triad_build.py", "triad_extract.py", "triad_graph.py"):
        shutil.copy(os.path.join(SKILL, name), skill_copy)
    r = run(f"python3 {skill_copy}/triad_build.py run-case "
            f"--input-dir {inp} --work {os.path.join(tmp, 'pw')} "
            f"--out-dir {os.path.join(tmp, 'po')} --case {case}", cwd="/")
    check("platform layout run PASS",
          r.returncode == 0 and "SELF_CHECK: PASS" in r.stdout,
          r.stdout[-300:] + r.stderr[-200:])

    # ---- v2 conservative defect-fix regressions ----
    sys.path.insert(0, SKILL)
    import triad_build as B
    import triad_extract as E
    import triad_graph as G
    check("v2 negation 未提高 is negative",
          E.direction_of("固碳速率未提高") == "negative")
    check("v2 negation 未下降 is positive",
          E.direction_of("固碳速率未下降") == "positive")
    check("v2 year before CJK char",
          E.extract_year("本研究于2023年发表。") == 2023)
    check("v2 numeric tokens discriminate",
          E.overlap("固碳速率达到 18.6 mmol", "固碳速率达到 9.4 mmol") < 1.0)
    check("v2 version stems group compound suffixes",
          E.stem_key("paper-v2-final.pdf") == E.stem_key("paper-v1.pdf"))
    doc_ids = [d["doc_id"] for d in result["library_inventory"]["documents"]]
    check("v2 doc_id unique across duplicate download",
          len(set(doc_ids)) == len(doc_ids)
          and "hydrothermal-carbon-copy" in doc_ids)
    mp = E._MarkParser()
    mp.feed("<p><mark>外层<mark>内层</mark>尾部</mark></p>")
    check("v2 nested mark keeps outer text", "外层内层尾部" in mp.marks)
    check("v2 utf-16 decoded",
          E.decode_bytes("固碳速率达到 18.6 mmol。".encode("utf-16"))[1]
          == "utf-16")
    check("v2 bare-ji alias rejected",
          E.parse_alias_statements("硫氧化菌即优势类群。", {"paper"}) == [])
    filled, _un = B.fill_contract(
        {"field_a": "知识沉淀结构", "catalog": "目录清单"},
        {"knowledge_structure": 1, "library_inventory": 2,
         "operation_evidence": 3})
    check("v2 contract fills from description; catalog not misfilled",
          filled["field_a"] == 1 and filled["catalog"] == 2)
    objcase = os.path.join(tmp, "objcase.json")
    json.dump({"id": "case-xyz",
               "output_contract": [{"field": "triad_annotations",
                                    "description": "三联"}],
               "questions": [{"id": "Q9", "question": "固碳速率是多少？"}]},
              open(objcase, "w"), ensure_ascii=False)
    lc2 = B.load_case(objcase)
    check("v2 case object forms parsed",
          lc2["case_id"] == "case-xyz"
          and "triad_annotations" in lc2["output_contract"]
          and G.question_qid(lc2["questions"][0], 1) == "Q9")

    def mkdoc(text, rel="doc.txt"):
        return E._make_doc(rel, text, {"sha256": "x", "encoding": "utf-8",
                                       "damaged_chars": 0})

    span = E.anchor_annotation(
        {"quote": "固碳速率达到峰值。随后开始下降", "comment": "",
         "page": None, "locator": ""},
        mkdoc("[p.1]\n固碳速率达到峰值。随后开始下降。"))
    check("v2 span-boundary quote anchors with sentence",
          span["anchor_status"] == "verified" and span["matched_sentence"])
    multi = E.anchor_annotation(
        {"quote": "固碳速率提高", "comment": "", "page": 2, "locator": ""},
        mkdoc("[p.1]\n固碳速率提高率随温度升高而下降。\n"
              "[p.2]\n在最适温度下，固碳速率提高至峰值。"))
    check("v2 clean later occurrence beats first trap",
          multi["anchor_status"] == "verified" and multi["page"] == 2)
    amb = E.anchor_annotation(
        {"quote": "固碳速率达到峰值", "comment": "", "page": None,
         "locator": ""},
        mkdoc("[p.1]\n固碳速率达到峰值，显著高于背景。\n"
              "[p.3]\n重复实验中固碳速率达到峰值，再次确认。"))
    check("v3 agreeing multi-page occurrences verify with pages named",
          amb["anchor_status"] == "verified" and amb["page"] == 1
          and "agree" in amb["reason"], str(amb))
    amb2 = E.anchor_annotation(
        {"quote": "固碳速率达到峰值", "comment": "", "page": None,
         "locator": ""},
        mkdoc("[p.1]\n固碳速率达到峰值 18.6 mmol。\n"
              "[p.3]\n重复实验中固碳速率达到峰值 9.4 mmol。"))
    check("v3 materially differing multi-page occurrences ambiguous",
          amb2["anchor_status"] == "ambiguous", str(amb2))
    mann = E.extract_text_marks(
        "固碳速率达到 18.6 mmol，显著高于背景海水。\n[批注 p.1] 为什么这么高？",
        "n.txt")
    check("v2 margin note anchors to preceding sentence",
          mann and mann[0]["quote"].startswith("固碳速率达到"))
    # two-page PDF: annotation keeps page 2 and page-2 covered text
    pdf2 = os.path.join(tmp, "two.pdf")
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R 5 0 R] /Count 2 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Contents 4 0 R >>"]
    s1 = b"BT /F1 12 Tf 72 720 Td (First page rate 1.1 mmol in 2021.) Tj ET"
    objs.append(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(s1), s1))
    objs.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                b"/Contents 6 0 R /Annots [7 0 R] >>")
    s2 = b"BT /F1 12 Tf 72 720 Td (Second page rate reached 22.2 mmol in 2024.) Tj ET"
    objs.append(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(s2), s2))
    objs.append(b"<< /Type /Annot /Subtype /Highlight /Rect [72 712 400 728] "
                b"/Contents (p2 key) >>")
    outb = bytearray(b"%PDF-1.4\n")
    offs = []
    for i, b in enumerate(objs, 1):
        offs.append(len(outb))
        outb += b"%d 0 obj\n%s\nendobj\n" % (i, b)
    x = len(outb)
    outb += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    for o in offs:
        outb += b"%010d 00000 n \n" % o
    outb += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF" % (
        len(objs) + 1, x)
    open(pdf2, "wb").write(outb)
    pdf2_ann = E.extract_pdf(open(pdf2, "rb").read())["annotations"]
    check("v2 pdf annotation page + covered text per page",
          pdf2_ann and pdf2_ann[0]["page"] == 2
          and "22.2" in pdf2_ann[0]["quote"]
          and "1.1" not in pdf2_ann[0]["quote"], str(pdf2_ann))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml",
                   '<w:document><w:body><w:p><w:r><w:t>固碳速率达到 </w:t></w:r>'
                   '<w:commentRangeStart w:id="0"/><w:r><w:t>18.6 mmol</w:t></w:r>'
                   '<w:commentRangeEnd w:id="0"/><w:r><w:t>，显著高于背景海水。</w:t></w:r>'
                   '</w:p></w:body></w:document>')
        z.writestr("word/comments.xml",
                   '<w:comments><w:comment w:id="0"><w:p><w:r><w:t>关键数值？</w:t></w:r></w:p></w:comment></w:comments>')
    docx_ann = E.extract_docx(buf.getvalue())["annotations"]
    check("v2 docx comment carries ranged quote",
          docx_ann and docx_ann[0]["quote"] == "18.6 mmol", str(docx_ann))
    jin = os.path.join(tmp, "jin")
    os.makedirs(jin)
    json.dump({"title": "JSON论文", "year": 2024,
               "text": "固碳速率达到 18.6 mmol。硫氧化菌促进固碳速率上升。"},
              open(os.path.join(jin, "paper.json"), "w"), ensure_ascii=False)
    jgot = E.extract_all(jin, E.inventory(jin))
    check("v2 text-bearing JSON is a document",
          bool(jgot["documents"]) and jgot["documents"][0]["sentences"])
    doc_a = mkdoc("在相同条件下，催化剂使固碳速率提高。", "a.txt")
    doc_b = mkdoc("在相同条件下，催化剂使固碳速率下降。", "b.txt")
    for d in (doc_a, doc_b):
        E._fill_metadata(d, {})
    cann = [{"annotation_id": "a001", "kind": "highlight",
             "quote": "催化剂使固碳速率提高", "comment": "",
             "doc_hint": "a.txt", "source_file": "a.txt", "page": None,
             "locator": ""},
            {"annotation_id": "a002", "kind": "highlight",
             "quote": "催化剂使固碳速率下降", "comment": "",
             "doc_hint": "b.txt", "source_file": "b.txt", "page": None,
             "locator": ""}]
    ctri = G.build_triads(E.anchor_all(cann, [doc_a, doc_b]), [doc_a, doc_b])
    check("v2 opposite same-condition claims become conflict",
          all(t["verdict"] == "存疑-证据冲突" for t in ctri),
          str([t["verdict"] for t in ctri]))
    # guard: mispointed empty dir must not overwrite the good result
    good_bytes = open(os.path.join(out, "result.json"), "rb").read()
    r = run(f"python3 {build_py} run-case --input-dir {empty_in} "
            f"--work {os.path.join(tmp, 'gw')} --out-dir {out} --case {case}")
    check("v2 guard preserves good result on empty input",
          open(os.path.join(out, "result.json"), "rb").read() == good_bytes
          and "GUARD" in r.stdout)
    # verify catches tampering
    tdir = os.path.join(tmp, "tamper")
    shutil.copytree(out, tdir)
    tres = json.load(open(os.path.join(tdir, "result.json")))
    tres["triads"][0]["evidence"]["sentence"] = "完全伪造的句子，与引文无关。"
    json.dump(tres, open(os.path.join(tdir, "result.json"), "w"),
              ensure_ascii=False)
    r = run(f"python3 {build_py} verify --out-dir {tdir} --case {case}")
    check("v2 verify catches fabricated evidence sentence",
          r.returncode == 1 and "SELF_CHECK: FAIL" in r.stdout)
    tdir2 = os.path.join(tmp, "tamper2")
    shutil.copytree(out, tdir2)
    tj = json.load(open(os.path.join(tdir2, "triads.json")))
    tj["triads"][0]["verdict"] = "驳回-与原文矛盾"
    json.dump(tj, open(os.path.join(tdir2, "triads.json"), "w"),
              ensure_ascii=False)
    r = run(f"python3 {build_py} verify --out-dir {tdir2} --case {case}")
    check("v2 verify catches triads.json tamper", r.returncode == 1)
    # docs-only library never claims full success
    clean_case = os.path.join(tmp, "clean.json")
    json.dump({"case_id": "clean-1",
               "output_contract": {"triad_annotations": "三联",
                                   "library_inventory": "清单"},
               "questions": []}, open(clean_case, "w"), ensure_ascii=False)
    docs_in = os.path.join(tmp, "docsonly")
    os.makedirs(docs_in)
    open(os.path.join(docs_in, "plain.txt"), "w").write(
        "这是一篇没有批注的文档。固碳速率达到 18.6 mmol。")
    run(f"python3 {build_py} run-case --input-dir {docs_in} "
        f"--work {os.path.join(tmp, 'dw')} --out-dir {os.path.join(tmp, 'do')} "
        f"--case {clean_case}")
    dres = json.load(open(os.path.join(tmp, "do", "result.json")))
    check("v2 zero-triad run is not full success",
          dres["status"] == "部分完成" and not dres["triads"])

    # ---- v3 version-contrast regressions ----
    check("v3 numeric format drift normalized",
          E.overlap("固碳速率达到峰值 22.40 mmol",
                    "固碳速率达到峰值 22.4 mmol") == 1.0)
    org_a = mkdoc("在甲烷氧化菌培养中，固碳速率提高 20%。", "oa.txt")
    org_b = mkdoc("在硫氧化菌培养中，固碳速率下降 8%。", "ob.txt")
    for d in (org_a, org_b):
        E._fill_metadata(d, {})
    oann = [{"annotation_id": "a001", "kind": "highlight",
             "quote": "在甲烷氧化菌培养中，固碳速率提高 20%",
             "comment": "", "doc_hint": "oa.txt",
             "source_file": "oa.txt", "page": None, "locator": "",
             "color": "yellow", "tags": ["温度"]},
            {"annotation_id": "a002", "kind": "highlight",
             "quote": "在硫氧化菌培养中，固碳速率下降 8%",
             "comment": "", "doc_hint": "ob.txt",
             "source_file": "ob.txt", "page": None, "locator": ""}]
    otri = G.build_triads(E.anchor_all(oann, [org_a, org_b]),
                          [org_a, org_b])
    check("v3 different-organism opposite findings stay adopted",
          all(t["verdict"] == "采纳-条件限定" for t in otri)
          and all("不构成冲突" in t["conclusion"] for t in otri),
          str([(t["verdict"], t["conclusion"][:40]) for t in otri]))
    check("v3 tags and color preserved into triad",
          otri[0]["annotation_tags"] == ["温度"]
          and otri[0]["annotation_color"] == "yellow")
    check("v3 condition parser catches培养中/温度时",
          G._conditions("在甲烷氧化菌培养中，固碳速率提高")
          and G._conditions("在35°C时速率最高"))
    ocon = G.extract_concepts([org_a, org_b], otri)
    cnames = [c["concept"] for c in ocon]
    check("v3 concept terms not glued to context",
          "甲烷氧化菌" in cnames and "固碳速率" in cnames
          and not any(n.startswith("时") or "在低温下" in n
                      for n in cnames), str(cnames))
    ograph = G.build_graph(ocon, otri, [org_a, org_b])
    check("v3 no spurious inhibits edge from distant concept",
          not any(e["relation"] == "inhibits" for e in ograph["edges"]),
          str(ograph["edges"]))
    hot = mkdoc("固碳速率提高率随温度升高而下降，高温抑制酶活性。"
                "温度升高抑制酶活性，酶活性下降导致固碳速率降低。",
                "hot.txt")
    E._fill_metadata(hot, {})
    hcon = G.extract_concepts([hot], [])
    hgraph = G.build_graph(hcon, [], [hot])
    check("v3 relation actor must be adjacent to cue",
          not any(e["source"] == "固碳速率" and
                  e["relation"] == "inhibits" for e in hgraph["edges"])
          and any(e["source"] == "酶活性" and
                  e["relation"] == "causes" for e in hgraph["edges"]),
          str(hgraph["edges"]))
    auth = mkdoc("深海热液硫氧化菌研究，作者张三，2024年发表。", "au.txt")
    E._fill_metadata(auth, {})
    check("v3 authors recovered without colon",
          auth["metadata"].get("authors") == "张三",
          str(auth["metadata"]))
    pool_state = {"inventory": {"version_groups": [
                      {"stem": "paper-a",
                       "files": ["paper-a.txt", "paper-a-v2.txt"]}],
                      "duplicates": [], "files": [], "directories": [],
                      "file_type_counts": {}, "failures": []},
                  "documents": [
                      dict(mkdoc("在35°C时，固碳速率达到峰值 22.4 mmol。",
                                 "paper-a.txt"), year=2024),
                      dict(mkdoc("在35°C时，固碳速率达到峰值 24.1 mmol。",
                                 "paper-a-v2.txt"), year=2025)],
                  "triads": [], "graph": {"nodes": [], "edges": []},
                  "annotations": [], "concepts": [],
                  "knowledge_cards": [], "recall_cards": [],
                  "answers": [], "retrieval": {}, "gain": {},
                  "failures": [], "change_log": [],
                  "alias_statements": []}
    vpool = B.contract_pool(pool_state)["version_and_alias_relations"]
    gd = vpool["version_groups_detail"][0]
    check("v3 version detail current + numeric change",
          gd["current_version"] == "paper-a-v2"
          and gd["numeric_changes"]
          and "24.1 mmol" in str(gd["numeric_changes"]), str(gd))
    cards = G.build_cards(otri, ocon)[1]
    check("v3 cloze blanks measured value not temperature",
          all(c["cloze_answer"] != "35°C" for c in cards)
          and G._preferred_number(["35°C", "22.4 mmol"]) == "22.4 mmol")
    va = mkdoc("固碳速率达到峰值 18.6 mmol。", "paper-a.txt")
    vb = mkdoc("固碳速率达到峰值 24.1 mmol，修订版数据。", "paper-a-v2.txt")
    vann = [{"annotation_id": "a001", "kind": "highlight",
             "quote": "固碳速率达到峰值 24.1 mmol", "comment": "",
             "doc_hint": "paper-a", "source_file": "ann.json",
             "page": None, "locator": ""}]
    vtri = G.build_triads(E.anchor_all(vann, [va, vb]), [va, vb])
    check("v3 quote anchors to the version carrying it",
          vtri[0]["evidence"]["doc_id"] == "paper-a-v2"
          and vtri[0]["verdict"].startswith("采纳"), str(vtri[0]["evidence"]))
    rtest = G.retrieval_test([], otri, ocon)
    check("v3 retrieval index by tag/source/year",
          rtest["index"]["by_tag"].get("温度")
          and rtest["index"]["by_source"]
          and rtest["hit_count"] == rtest["probe_count"],
          str(rtest["index"]))

    failed = [p for p in PASS if not p[1]]
    print(f"\n{len(PASS) - len(failed)}/{len(PASS)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
