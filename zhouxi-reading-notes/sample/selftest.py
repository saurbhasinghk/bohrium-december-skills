#!/usr/bin/env python3
"""Self-test for zhouxi-reading-notes. Constructed sample only.

Covers: negation conclusion, substring trap, page/year provenance,
encoding damage (GBK + corrupt bytes + corrupt PDF), duplicate
annotations, missing context, PDF annotation layer, determinism,
agent_flat build, empty-input partial fallback, platform layout
(skill copied to an independent dir, run from a foreign cwd).
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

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

    failed = [p for p in PASS if not p[1]]
    print(f"\n{len(PASS) - len(failed)}/{len(PASS)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
