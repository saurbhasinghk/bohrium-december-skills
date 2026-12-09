#!/usr/bin/env python3
"""zhouxi-paper-slides — paper -> academic PPT via question ladder + ledger.

Subcommands:
  auto    build ledger, write provisional fill + complete provisional outputs
  build   assemble deck from work/fill.json, self-check, print MISSING lines
  verify  round-trip reconcile out/deck.pptx against the ledger (exit 1 on FAIL)
  run     auto (if needed) + build, one line

Exit codes: 0 whenever result.json is written; nonzero only for verify FAIL.
A misdirected --input-dir never overwrites existing good outputs.
"""
import argparse
import csv
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ledger import build_ledger  # noqa: E402
from qladder import auto_fill  # noqa: E402
from render_pptx import build_pptx  # noqa: E402
from reconcile import reconcile  # noqa: E402


def load_case(case_path):
    with open(case_path, encoding="utf-8") as f:
        case = json.load(f)
    return case


def case_constraints(case):
    c = {}
    for src in (case.get("constraints") or {}, case):
        for k in ("slide_budget", "max_slides", "talk_minutes", "audience",
                  "paper_title", "template"):
            if k in src and k not in c:
                c[k] = src[k]
    return c


def contract_fields(case):
    oc = case.get("output_contract") or {}
    if isinstance(oc, dict):
        return list(oc.keys())
    if isinstance(oc, list):
        out = []
        for item in oc:
            if isinstance(item, dict):
                out.append(item.get("field") or item.get("name") or str(item))
            else:
                out.append(str(item))
        return out
    return []


def fill_value(field, ctx):
    f = field.lower()
    if any(w in f for w in ("pptx", "deck", "presentation", "演示", "幻灯", "editable")):
        return {"file": "deck.pptx", "slides": ctx["slides"],
                "editable": True, "format": "OOXML .pptx (16:9)"}
    if any(w in f for w in ("evidence", "证据", "映射", "map", "traceab")):
        return {"file": "evidence_map.json", "rows": ctx["evidence_rows"],
                "also": "evidence_map.csv"}
    if any(w in f for w in ("render", "渲染", "version", "版本", "record", "记录", "build")):
        return {"file": "build_report.json", "render": ctx["render_status"],
                "pptx_sha256": ctx["sha"]}
    if any(w in f for w in ("note", "讲稿", "备注", "speaker")):
        return {"file": "speaker_notes.md", "embedded_in_pptx_notes": True}
    if any(w in f for w in ("outline", "大纲", "structure", "结构")):
        return {"file": "outline.md", "slides": ctx["slides"]}
    if any(w in f for w in ("reconcile", "对账", "verify", "校验", "check")):
        return {"file": "reconcile_report.json", "verdict": ctx["verdict"]}
    return ctx["summary"]


def slide_notes(sl):
    parts = []
    if sl.get("speaker_notes"):
        parts.append("讲稿：" + sl["speaker_notes"])
    if sl.get("transition"):
        parts.append("过渡：" + sl["transition"])
    for qa in sl.get("qa") or []:
        parts.append("预答：%s — %s" % (qa.get("q", ""), qa.get("a", "")))
    if sl.get("evidence_ids"):
        parts.append("证据：" + ", ".join(sl["evidence_ids"]))
    return "\n".join(parts) or "（无备注）"


def prepare_slides(fill, ledger):
    by_id = {e["id"]: e for e in ledger["entries"]}
    figs = {f["id"]: f for f in ledger["figures"]}
    tabs = {t["id"]: t for t in ledger["tables"]}
    out, missing = [], []
    for i, sl in enumerate(fill.get("slides") or [], 1):
        ids = sl.get("evidence_ids") or []
        anchors = []
        for eid in ids:
            e = by_id.get(eid)
            if e is None:
                missing.append("slide %d: evidence id %s not in ledger" % (i, eid))
            else:
                anchors.append("%s·%s" % (eid, e["locator"] or e["source"]))
        if i > 1 and not ids:
            missing.append("slide %d: no evidence_ids" % i)
        if not sl.get("bullets"):
            missing.append("slide %d: no bullets" % i)
        ref = sl.get("figure_ref") or sl.get("table_ref")
        cap = sl.get("figure_caption") or ""
        if ref:
            src = figs.get(ref) or tabs.get(ref)
            if src is None:
                missing.append("slide %d: %s not in paper inventory" % (i, ref))
            elif not cap:
                cap = src["caption"][:120]
        out.append({
            "title": sl.get("title") or sl.get("claim") or ("第 %d 页" % i),
            "bullets": sl.get("bullets") or ["（待填）"],
            "caveat": sl.get("caveat") or "",
            "figure_ref": sl.get("figure_ref") or "",
            "table_ref": sl.get("table_ref") or "",
            "figure_caption": cap,
            "evidence_line": sl.get("evidence_line")
            or ("证据：" + "；".join(anchors) if anchors else "证据：见证据映射"),
            "notes": slide_notes(sl),
            "role": sl.get("role", ""), "question": sl.get("question", ""),
            "claim": sl.get("claim", ""), "evidence_ids": ids,
        })
    return out, missing


def write_svg_previews(slides, prev_dir):
    os.makedirs(prev_dir, exist_ok=True)
    from xml.sax.saxutils import escape
    for i, sl in enumerate(slides, 1):
        lines = ['<text x="40" y="60" font-size="24" font-weight="bold" fill="#1F3864">%s</text>'
                 % escape(sl["title"][:60])]
        y = 110
        for b in sl["bullets"]:
            lines.append('<text x="40" y="%d" font-size="15" fill="#262626">• %s</text>'
                         % (y, escape(b[:70])))
            y += 30
        if sl.get("figure_ref") or sl.get("table_ref"):
            ref = sl.get("figure_ref") or sl.get("table_ref")
            lines.append('<rect x="700" y="100" width="420" height="240" fill="#DCE6F1" stroke="#1F3864"/>')
            lines.append('<text x="720" y="140" font-size="16" fill="#1F3864">%s</text>' % escape(ref))
            lines.append('<text x="720" y="170" font-size="12" fill="#404040">%s</text>'
                         % escape(sl["figure_caption"][:60]))
        lines.append('<text x="40" y="520" font-size="11" fill="#595959">%s</text>'
                     % escape(sl["evidence_line"][:100]))
        svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="560">'
               '<rect width="1200" height="560" fill="white"/>%s</svg>' % "".join(lines))
        with open(os.path.join(prev_dir, "slide-%02d.svg" % i), "w", encoding="utf-8") as f:
            f.write(svg)


def try_libreoffice(pptx_path, prev_dir):
    exe = shutil.which("libreoffice") or shutil.which("soffice")
    if not exe:
        return "not rendered: LibreOffice not on PATH; SVG previews provided"
    try:
        r = subprocess.run([exe, "--headless", "--convert-to", "pdf",
                            "--outdir", prev_dir, pptx_path],
                           capture_output=True, text=True, timeout=300)
        pdf = os.path.join(prev_dir, os.path.splitext(os.path.basename(pptx_path))[0] + ".pdf")
        if r.returncode == 0 and os.path.exists(pdf):
            return "rendered PDF via LibreOffice (%s)" % os.path.basename(pdf)
        return "LibreOffice render failed (rc=%s); SVG previews provided" % r.returncode
    except Exception as e:  # noqa: BLE001
        return "LibreOffice render error: %s; SVG previews provided" % e


def do_build(args, provisional=False):
    case_path = args.case
    if not os.path.exists(case_path):
        print("ABORT: case file not found: %s — existing outputs preserved" % case_path)
        return 0
    case = load_case(case_path)
    case_id = case.get("case_id") or case.get("id") or "unknown"
    existing = os.path.join(args.out, "result.json")
    if os.path.exists(existing):
        try:
            with open(existing, encoding="utf-8") as f:
                old = json.load(f)
            if old.get("case_id") not in (None, case_id):
                print("ABORT: --out already holds case %s, input is %s — "
                      "refusing to overwrite good artifacts" % (old.get("case_id"), case_id))
                return 0
        except Exception:
            pass
    ledger = build_ledger(args.input_dir)
    if ledger["counts"]["entries"] == 0:
        print("ABORT: no readable paper material under %s — existing outputs preserved"
              % args.input_dir)
        return 0
    os.makedirs(args.work, exist_ok=True)
    with open(os.path.join(args.work, "ledger.json"), "w", encoding="utf-8") as f:
        json.dump(ledger, f, ensure_ascii=False, indent=1)

    fill_path = args.fill or os.path.join(args.work, "fill.json")
    if not os.path.exists(fill_path):
        fill = auto_fill(ledger, case_constraints(case))
        with open(fill_path, "w", encoding="utf-8") as f:
            json.dump(fill, f, ensure_ascii=False, indent=1)
        provisional = True
    else:
        with open(fill_path, encoding="utf-8") as f:
            fill = json.load(f)

    constraints = case_constraints(case)
    slides, missing = prepare_slides(fill, ledger)

    stage = os.path.join(args.work, "stage")
    if os.path.isdir(stage):
        shutil.rmtree(stage)
    os.makedirs(stage)
    pptx_stage = os.path.join(stage, "deck.pptx")
    build_pptx(slides, fill.get("paper_title", "论文汇报"), pptx_stage)
    report = reconcile(pptx_stage, ledger, fill, constraints)
    for c in report["checks"]:
        if c["status"] == "FAIL":
            missing.append("reconcile %s: %s" % (c["check"], c["detail"]))

    by_id = {e["id"]: e for e in ledger["entries"]}
    ev_rows = []
    for i, sl in enumerate(slides, 1):
        for eid in sl["evidence_ids"] or [""]:
            e = by_id.get(eid, {})
            ev_rows.append({
                "slide": i, "question": sl["question"], "claim": sl["claim"] or sl["title"],
                "evidence_id": eid, "kind": e.get("kind", ""),
                "source": e.get("source", ""), "locator": e.get("locator", ""),
                "verbatim": e.get("text", ""), "verdict": e.get("verdict", "unresolved"),
                "figure_ref": sl["figure_ref"] or sl["table_ref"]})
    with open(os.path.join(stage, "evidence_map.json"), "w", encoding="utf-8") as f:
        json.dump(ev_rows, f, ensure_ascii=False, indent=1)
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=list(ev_rows[0].keys()) if ev_rows else ["slide"])
    w.writeheader()
    for r in ev_rows:
        w.writerow(r)
    with open(os.path.join(stage, "evidence_map.csv"), "w", encoding="utf-8") as f:
        f.write(buf.getvalue())

    outline = ["# 汇报大纲（问题阶梯）", ""]
    notes_doc = ["# 讲稿与备注", ""]
    for i, sl in enumerate(slides, 1):
        outline.append("## %d. %s" % (i, sl["title"]))
        outline.append("- 听众问题：%s" % sl["question"])
        for b in sl["bullets"]:
            outline.append("- %s" % b)
        outline.append("- 证据：%s" % sl["evidence_line"])
        outline.append("")
        notes_doc.append("## %d. %s" % (i, sl["title"]))
        notes_doc.append(sl["notes"])
        notes_doc.append("")
    with open(os.path.join(stage, "outline.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(outline))
    with open(os.path.join(stage, "speaker_notes.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(notes_doc))

    prev_dir = os.path.join(stage, "previews")
    write_svg_previews(slides, prev_dir)
    render_status = try_libreoffice(pptx_stage, prev_dir)

    sha = hashlib.sha256(open(pptx_stage, "rb").read()).hexdigest()
    build_report = {
        "case_id": case_id, "slides": len(slides),
        "template": "handwritten OOXML 16:9 master (stdlib); theme fonts Calibri / Microsoft YaHei",
        "render_status": render_status, "pptx_sha256": sha,
        "ledger_counts": ledger["counts"],
        "reconcile_verdict": report["verdict"],
        "provisional_auto": bool(provisional or fill.get("auto_generated")),
        "change_record": "auto provisional deck" if provisional else
        "agent-refined fill.json assembled; auto provisional superseded",
        "unreadable_sources": ledger["unreadable_sources"],
    }
    with open(os.path.join(stage, "build_report.json"), "w", encoding="utf-8") as f:
        json.dump(build_report, f, ensure_ascii=False, indent=1)
    with open(os.path.join(stage, "reconcile_report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)

    status = "completed" if not missing else "partial"
    ctx = {"slides": len(slides), "evidence_rows": len(ev_rows),
           "render_status": render_status, "sha": sha,
           "verdict": report["verdict"],
           "summary": "%d-slide editable deck reconciled against paper ledger" % len(slides)}
    result = {"case_id": case_id, "status": status,
              "uncertainties": missing,
              "sources": ledger["sources"],
              "files": ["deck.pptx", "evidence_map.json", "evidence_map.csv",
                        "outline.md", "speaker_notes.md", "build_report.json",
                        "reconcile_report.json", "previews/"],
              "reconcile": report["counts"],
              "ledger_counts": ledger["counts"]}
    fields = contract_fields(case)
    contract_out = {}
    for fld in fields:
        contract_out[fld] = fill_value(fld, ctx)
        result[fld] = contract_out[fld]
    result["output_contract"] = contract_out
    if not fields:
        result["editable_presentation"] = fill_value("presentation", ctx)
        result["evidence_mapping"] = fill_value("evidence", ctx)
        result["render_record"] = fill_value("render", ctx)
    with open(os.path.join(stage, "result.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=1)

    os.makedirs(args.out, exist_ok=True)
    for name in os.listdir(stage):
        src = os.path.join(stage, name)
        dst = os.path.join(args.out, name)
        if os.path.isdir(src):
            if os.path.isdir(dst):
                shutil.rmtree(dst)
            shutil.copytree(src, dst)
        else:
            shutil.copy2(src, dst)
    for m in missing:
        print("MISSING: %s" % m)
    print("built %d slides; reconcile %s (%s); status=%s -> %s"
          % (len(slides), report["verdict"], report["counts"], status, args.out))
    return 0


def do_verify(args):
    case = load_case(args.case)
    ledger = build_ledger(args.input_dir)
    fill_path = args.fill or os.path.join(args.work, "fill.json")
    fill = {}
    if os.path.exists(fill_path):
        with open(fill_path, encoding="utf-8") as f:
            fill = json.load(f)
    pptx_path = os.path.join(args.out, "deck.pptx")
    if not os.path.exists(pptx_path):
        print("FAIL: deck.pptx not found in %s" % args.out)
        return 1
    report = reconcile(pptx_path, ledger, fill, case_constraints(case))
    for c in report["checks"]:
        print("%s %s — %s" % (c["status"], c["check"], c["detail"]))
    print("verdict=%s counts=%s" % (report["verdict"], report["counts"]))
    return 0 if report["verdict"] == "PASS" else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["auto", "build", "verify", "run"])
    ap.add_argument("--case", required=True)
    ap.add_argument("--task", default="")
    ap.add_argument("--input-dir", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--work", required=True)
    ap.add_argument("--fill", default="")
    args = ap.parse_args()
    if args.cmd == "verify":
        return do_verify(args)
    if args.cmd == "auto":
        fill_path = args.fill or os.path.join(args.work, "fill.json")
        os.makedirs(args.work, exist_ok=True)
        if not os.path.exists(fill_path):
            case = load_case(args.case)
            ledger = build_ledger(args.input_dir)
            with open(os.path.join(args.work, "ledger.json"), "w", encoding="utf-8") as f:
                json.dump(ledger, f, ensure_ascii=False, indent=1)
            with open(fill_path, "w", encoding="utf-8") as f:
                json.dump(auto_fill(ledger, case_constraints(case)), f,
                          ensure_ascii=False, indent=1)
        return do_build(args, provisional=True)
    return do_build(args)


if __name__ == "__main__":
    sys.exit(main())
