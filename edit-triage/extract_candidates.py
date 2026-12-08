#!/usr/bin/env python3
"""Extract triage candidates + manuscript context from case inputs.

Accepts, in priority order:
  1. Any *.json under the input dir that contains a candidate list
     (keys: candidates / candidate_list / items / highlights, or a
     top-level list of objects with an id-like key).
  2. A .docx manuscript: paragraphs are extracted with stdlib
     zipfile+XML; runs with highlight/shading become candidates;
     ids come from nearby text like C01-1 when present, else
     sequential <case>-<n>.
  3. A .txt/.md manuscript: candidates from lines marked
     [CANDIDATE] or the Chinese candidate marker.

Writes into the work dir: ledger.json, manuscript.txt,
judgments.template.json and (if absent) a ready-to-edit
judgments.json whose entries carry a signal-derived
provisional judgment (_signal_provisional: verdict /
severity / confidence / evidence draft from signal_triage.py)
plus three blank fields (verdict / severity / evidence) for
the agent's review-and-override; signal_provisional.json
holds the full provisional record. The provisional four-file
deliverable in output/ already carries the signal
provisionals (real verdicts with mechanical findings, status
部分完成 pending agent review), so a run stopped after
step 1 still leaves a contract-complete, genuinely derived
result. Exit 0 if artifacts produced; 2 only when the input
dir itself is unreadable. Stdlib only.
"""
import json, os, re, sys, zipfile
import xml.etree.ElementTree as ET

ID_RE = re.compile(r"\b([A-Z]\d{2}-\d+|P01-\d+|C\d{2}-\d+)\b")
SENT_RE = re.compile(r"(?<=[。！？；.!?;])\s*")
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def read_json(path):
    try:
        with open(path, encoding="utf-8-sig") as f:
            return json.load(f)
    except Exception:
        return None


def find_files(root, exts):
    out = []
    for dp, _dn, fn in os.walk(root):
        for n in sorted(fn):
            if os.path.splitext(n)[1].lower() in exts:
                out.append(os.path.join(dp, n))
    return sorted(out)


def case_id_from(data, fallback="UNKNOWN"):
    if isinstance(data, dict):
        for k in ("case_id", "caseId", "id", "case"):
            if isinstance(data.get(k), str) and data[k].strip():
                return data[k].strip()
    return fallback


def candidates_from_json(data):
    lists = []
    if isinstance(data, list):
        lists.append(data)
    elif isinstance(data, dict):
        for k in ("candidates", "candidate_list", "candidateList",
                  "items", "highlights", "flagged", "spans"):
            if isinstance(data.get(k), list):
                lists.append(data[k])
        for v in data.values():
            if isinstance(v, dict):
                lists += candidates_from_json(v)
    out = []
    for lst in lists:
        for it in lst:
            if isinstance(it, str):
                out.append({"id": None, "span": it})
            elif isinstance(it, dict):
                cid = None
                for k in ("candidate_id", "id", "candidateId"):
                    if it.get(k):
                        cid = str(it[k])
                        break
                span = ""
                for k in ("span", "text", "candidate", "expression",
                          "highlight", "highlighted_text", "quote",
                          "anchor", "anchor_text", "sentence"):
                    if isinstance(it.get(k), str) and it[k].strip():
                        span = it[k].strip()
                        break
                if span or cid:
                    entry = {"id": cid, "span": span}
                    for src, dst in (("sentence", "sentence"),
                                     ("context", "sentence"),
                                     ("paragraph", "paragraph"),
                                     ("paragraph_index", "paragraph_index"),
                                     ("paragraphIndex", "paragraph_index")):
                        if it.get(src) not in (None, "") and dst not in entry:
                            entry[dst] = it[src]
                    out.append(entry)
    return out


def manuscript_from_json(data):
    if isinstance(data, dict):
        for k in ("manuscript", "text", "content", "full_text"):
            if isinstance(data.get(k), str) and len(data[k]) > 50:
                return data[k]
        for v in data.values():
            r = manuscript_from_json(v)
            if r:
                return r
    return ""


def docx_paragraphs(path):
    paras = []
    with zipfile.ZipFile(path) as z:
        xml = z.read("word/document.xml")
    root = ET.fromstring(xml)
    for p in root.iter(W + "p"):
        texts, spans, cur = [], [], ""
        for r in p.iter(W + "r"):
            t = "".join(n.text or "" for n in r.iter(W + "t"))
            if not t:
                continue
            hl = r.find(f"{W}rPr/{W}highlight")
            shd = r.find(f"{W}rPr/{W}shd")
            highlighted = hl is not None or (
                shd is not None and (shd.get(W + "fill") or "").upper()
                not in ("", "AUTO", "FFFFFF"))
            texts.append(t)
            if highlighted:
                cur += t
            elif cur:
                spans.append(cur)
                cur = ""
        if cur:
            spans.append(cur)
        text = "".join(texts).strip()
        if text:
            paras.append((text, spans))
    return paras


def _norm(text):
    return re.sub(r"[\s，。；：、,.!?！？;:'\"“”‘’（）()\[\]【】\-—/\\]", "",
                  str(text or "")).lower()


def _sentences(para):
    protected = para
    for abbr in ("et al.", "Fig.", "fig.", "No.", "Dr.", "Mr.", "Ms.",
                 "vs.", "e.g.", "i.e.", "approx."):
        protected = protected.replace(abbr, abbr[:-1] + "\u0001")
    return [s.replace("\u0001", ".").strip()
            for s in SENT_RE.split(protected) if s.strip()]


def context_for(span, paragraphs, cid=None, given=None):
    given = given or {}
    if given.get("sentence"):
        return {"sentence": str(given["sentence"]).strip(),
                "prev_sentence": "", "next_sentence": "",
                "paragraph_index": given.get("paragraph_index", -1),
                "paragraph": str(given.get("paragraph", "")).strip()}
    keys = [k for k in (span, cid) if k]
    nkeys = [k for k in (_norm(span), _norm(cid)) if k]
    for pi, para in enumerate(paragraphs):
        npara = _norm(para)
        hit = any(k and k[:24] in para for k in keys) or \
            any(nk and nk[:24] in npara for nk in nkeys)
        if hit:
            sents = _sentences(para)
            si = next((i for i, s in enumerate(sents)
                       if any(k and k[:24] in s for k in keys)
                       or any(nk and nk[:24] in _norm(s) for nk in nkeys)), 0)
            return {
                "sentence": sents[si] if sents else para,
                "prev_sentence": sents[si - 1] if si > 0 else "",
                "next_sentence": sents[si + 1] if si + 1 < len(sents) else "",
                "paragraph_index": pi,
                "paragraph": para,
            }
    return {"sentence": "", "prev_sentence": "", "next_sentence": "",
            "paragraph_index": -1, "paragraph": ""}


def main(argv):
    input_dir, work_dir, output_dir = "/input", "/app/work", "/app/output"
    args = argv[1:]
    for i, a in enumerate(args):
        if a == "--input-dir" and i + 1 < len(args):
            input_dir = args[i + 1]
        elif a == "--work" and i + 1 < len(args):
            work_dir = args[i + 1]
        elif a == "--output" and i + 1 < len(args):
            output_dir = args[i + 1]
    if not os.path.isdir(input_dir):
        print(f"error: input dir not found: {input_dir}", file=sys.stderr)
        return 2
    os.makedirs(work_dir, exist_ok=True)
    os.makedirs(output_dir, exist_ok=True)
    notes, case_id, raw_cands, paragraphs = [], "UNKNOWN", [], []

    for jp in find_files(input_dir, {".json"}):
        data = read_json(jp)
        if data is None:
            notes.append(f"unreadable json skipped: {os.path.basename(jp)}")
            continue
        if case_id == "UNKNOWN":
            case_id = case_id_from(data)
        c = candidates_from_json(data)
        if c and not raw_cands:
            raw_cands = c
            notes.append(f"candidates from {os.path.basename(jp)}: {len(c)}")
        if not paragraphs:
            m = manuscript_from_json(data)
            if m:
                paragraphs = [p.strip() for p in m.splitlines() if p.strip()]

    if not paragraphs:
        for dp in find_files(input_dir, {".docx"}):
            try:
                paras = docx_paragraphs(dp)
            except Exception as e:
                notes.append(f"docx parse failed {os.path.basename(dp)}: {e}")
                continue
            paragraphs = [t for t, _ in paras]
            if not raw_cands:
                for _t, spans in paras:
                    para_ids = ID_RE.findall(_t)
                    flat = []
                    for s in spans:
                        parts = _sentences(s)
                        flat.extend(parts if len(parts) > 1 else [s.strip()])
                    for si, s in enumerate(flat):
                        m = ID_RE.search(s)
                        cid = m.group(1) if m else (
                            para_ids[si] if si < len(para_ids) else None)
                        raw_cands.append({"id": cid, "span": s.strip()})
                notes.append(f"candidates from docx highlights: {len(raw_cands)}")
            if case_id == "UNKNOWN":
                m = ID_RE.search(os.path.basename(dp)) or re.search(
                    r"(?<![A-Za-z0-9])(C\d{2}|P01)(?![0-9])", os.path.basename(dp))
                if m:
                    case_id = m.group(1).rsplit("-", 1)[0]
            break
    if not paragraphs:
        for tp in find_files(input_dir, {".txt", ".md"}):
            try:
                txt = open(tp, encoding="utf-8-sig").read()
            except Exception:
                continue
            paragraphs = [p.strip() for p in txt.splitlines() if p.strip()]
            if not raw_cands:
                for line in paragraphs:
                    if "[CANDIDATE]" in line:
                        raw_cands.append({"id": None, "span": line})
            break

    if case_id == "UNKNOWN":
        for p in paragraphs:
            m = ID_RE.search(p)
            if m:
                case_id = m.group(1).rsplit("-", 1)[0]
                break

    ledger_cands, seen = [], set()
    for i, c in enumerate(raw_cands, 1):
        cid = c.get("id") or f"{case_id}-{i}"
        if cid in seen:
            cid = f"{cid}#{i}"
        seen.add(cid)
        span = (c.get("span") or "").strip()
        ctx = context_for(span, paragraphs, cid=cid, given=c)
        ledger_cands.append({
            "candidate_id": cid, "span": span, "source": "input",
            "anchor_found": bool(ctx["sentence"]), **ctx})

    ledger = {"case_id": case_id, "candidate_count": len(ledger_cands),
              "candidates": ledger_cands, "extraction_notes": notes,
              "paragraph_count": len(paragraphs)}
    with open(os.path.join(work_dir, "ledger.json"), "w", encoding="utf-8") as f:
        json.dump(ledger, f, ensure_ascii=False, indent=2)
    with open(os.path.join(work_dir, "manuscript.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(paragraphs))

    # v4: signal-derived provisional judgments. Even if the agent
    # never fills judgments.json, the provisional deliverable and
    # the build fallback carry real, mechanically derived verdicts.
    provisionals = {}
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import signal_triage
        provisionals = signal_triage.analyze_all(ledger, paragraphs)
    except Exception as e:
        notes.append(f"signal engine unavailable: {e}")
    with open(os.path.join(work_dir, "signal_provisional.json"), "w",
              encoding="utf-8") as f:
        json.dump({"case_id": case_id, "provisionals": provisionals},
                  f, ensure_ascii=False, indent=2)

    def _prov(c):
        return provisionals.get(c["candidate_id"]) or {
            "verdict": "应保留", "severity": "S0", "confidence": "low",
            "risk_hits": [], "conflict": True, "signals": [],
            "checks": {}, "evidence_text": "信号引擎未运行，待复核",
            "protective_function": ""}

    tmpl = {"case_id": case_id,
            "_how_to_fill": ("每项已附信号初判（_signal_provisional）。同意初判："
                             "verdict/severity/evidence 可不填，组装时自动采用"
                             "初判；推翻初判：填 verdict 并在 evidence 写一句"
                             "复核理由；补证据：把 evidence 改为更具体的原文"
                             "引句+核查结论。evidence 最终须含候选句原文引句"
                             "（初判草稿已含）。不要改 candidate_id 与 _sentence。"),
            "judgments": [
                {"candidate_id": c["candidate_id"],
                 "_sentence": c["sentence"] or c["span"],
                 "_signal_provisional": {
                     "verdict": _prov(c)["verdict"],
                     "severity": _prov(c)["severity"],
                     "confidence": _prov(c)["confidence"],
                     "risk_hits": _prov(c)["risk_hits"],
                     "evidence_draft": (
                         f"「{c['sentence'] or c['span']}」"
                         f"{_prov(c)['evidence_text']}")},
                 "_example": ("同意初判可不填；推翻示例：verdict=应保留，"
                              "severity=S0，evidence=「候选句原文」+ 复核理由"
                              "（如：引用已在参考文献表核实对应，信号误报）"),
                 "verdict": "", "severity": "", "evidence": ""}
                for c in ledger_cands]}
    tmpl_path = os.path.join(work_dir, "judgments.template.json")
    with open(tmpl_path, "w", encoding="utf-8") as f:
        json.dump(tmpl, f, ensure_ascii=False, indent=2)
    jpath = os.path.join(work_dir, "judgments.json")
    if not os.path.exists(jpath):
        with open(jpath, "w", encoding="utf-8") as f:
            json.dump(tmpl, f, ensure_ascii=False, indent=2)

    def _prov_direction(verdict, severity, hits, conflict):
        labels = {"factual_error": "事实错误",
                  "fabricated_or_unverifiable_citation": "虚构或不可核实引用",
                  "causal_overreach": "因果越界",
                  "missing_baseline": "缺失基线",
                  "logic_break": "逻辑断裂",
                  "scope_generalization": "推广超范围",
                  "disclosure_missing": "披露缺失",
                  "style_packaging_only": "纯文风包装"}
        if verdict == "应保留":
            return ("疑点保留待复核：信号冲突未定修改，保护其语境功能"
                    "不作修改，复核者须回查冲突信号" if conflict else
                    "保护其语境功能：不作修改；不得删除或削弱其承担的功能")
        lab = "、".join(labels.get(h, h) for h in hits) or "已确认的编辑缺陷"
        if severity == "S3":
            return (f"实质修改（需作者澄清）：{lab}缺陷成立，事实修复须作者"
                    "提供真实来源或设计依据，编辑只清理越界断言、不代拟事实")
        if severity == "S1":
            return f"轻处理：只清理包装元素（{lab}）"
        return f"实质修改：清理{lab}缺陷元素，保护候选句承载的事实与限定信息"

    prov_result = []
    for c in ledger_cands:
        sent = c["sentence"] or ""
        p = _prov(c)
        function = p.get("protective_function") or \
            "结果或命题陈述（按候选句语境）"
        prov_result.append({
            "candidate_id": c["candidate_id"],
            "observed_features": (f"候选表达「{c['span']}」" if c["span"]
                                  else "脚本标记的候选表达"),
            "verdict": p["verdict"], "severity": p["severity"],
            "contextual_function": function,
            "risk_hits": p["risk_hits"],
            "evidence": (f"候选句（段 {c['paragraph_index']}）：「{sent}」"
                         f"信号初判依据：{p['evidence_text']}" if sent else
                         f"anchor unreadable — 信号初判依据：{p['evidence_text']}"),
            "handling_direction": _prov_direction(
                p["verdict"], p["severity"], p["risk_hits"],
                bool(p.get("conflict"))),
            "must_not_lose": "候选句承载的事实、条件与证据限定信息",
            "derivation": "signal_based", "confidence": p["confidence"],
            "signal_conflict": bool(p.get("conflict")),
            "signal_provisional": {
                "verdict": p["verdict"], "severity": p["severity"],
                "confidence": p["confidence"],
                "risk_hits": p["risk_hits"], "signals": p["signals"],
                "checks": p["checks"]},
            "span": c["span"], "sentence": sent,
            "paragraph_index": c["paragraph_index"]})
    prov_unc = [f"{c['candidate_id']}: 信号初判（{_prov(c)['verdict']}/"
                f"{_prov(c)['severity']}，置信度 {_prov(c)['confidence']}），"
                "待执行者复核确认" for c in ledger_cands]
    n_rev = sum(1 for r in prov_result if r["verdict"] == "应修改")
    sev_counts = {s: sum(1 for r in prov_result if r["severity"] == s)
                  for s in ("S0", "S1", "S2", "S3")}
    hard = any(r["severity"] == "S3" and
               ("fabricated_or_unverifiable_citation" in r["risk_hits"]
                or "factual_error" in r["risk_hits"]) for r in prov_result)
    prov_grade = ("建议拒稿" if hard else
                  "需修改" if (sev_counts["S2"] or sev_counts["S3"]) else
                  "需作者澄清" if sev_counts["S1"] else "无问题")
    provisional = {
        "case_id": case_id, "result": prov_result,
        "summary": {"total": len(prov_result), "revise": n_rev,
                    "keep": len(prov_result) - n_rev,
                    "severity_counts": sev_counts,
                    "manuscript_grade": prov_grade,
                    "derivation_counts": {"agent": 0,
                                          "signal_based": len(prov_result)},
                    "agent_overrides": []},
        "evidence": {"extraction_notes": notes, "stage": "provisional",
                     "judgments_source": "signal provisional (agent review pending)",
                     "files": ["result.json", "triage-report.md",
                               "checklist.md", "evidence-list.md"]},
        "status": (f"部分完成：信号初判已生成（应修改 {n_rev} / "
                   f"应保留 {len(prov_result) - n_rev}），待执行者复核确认"
                   if prov_result else "失败：未提取到任何候选（见 extraction_notes）"),
        "uncertainties": prov_unc,
        "self_check": {"passed": False,
                       "checks": {"coverage_exactly_once": True,
                                  "signal_coverage_complete": bool(prov_result),
                                  "judgments_complete": False},
                       "missing_judgments": [c["candidate_id"]
                                             for c in ledger_cands],
                       "signal_based_items": [c["candidate_id"]
                                              for c in ledger_cands],
                       "agent_reviewed_items": [],
                       "agent_overrides": []}}
    with open(os.path.join(output_dir, "result.json"), "w", encoding="utf-8") as f:
        json.dump(provisional, f, ensure_ascii=False, indent=2)
    with open(os.path.join(output_dir, "triage-report.md"), "w", encoding="utf-8") as f:
        f.write(f"# 编辑判定报告 — {case_id}（信号初判，待复核）\n\n候选 "
                f"{len(prov_result)} 项：应修改 {n_rev}，应保留 "
                f"{len(prov_result) - n_rev}。以下为信号派生初判，执行者"
                "复核（同意/推翻/补证据）后运行 build_result.py 生成正式"
                "报告。\n\n")
        for r in prov_result:
            f.write(f"## {r['candidate_id']} — {r['verdict']}（{r['severity']}，"
                    f"信号初判，置信度 {r['confidence']}）\n"
                    f"- 依据：{r['evidence']}\n"
                    f"- 处理方向：{r['handling_direction']}\n\n")
    with open(os.path.join(output_dir, "checklist.md"), "w", encoding="utf-8") as f:
        f.write(f"# 逐项核查表 — {case_id}（信号初判，待复核）\n\n| 编号 | "
                "初判 | 等级 | 置信度 | 段落 | 复核动作 |\n"
                "|---|---|---|---|---|---|\n")
        for r in prov_result:
            f.write(f"| {r['candidate_id']} | {r['verdict']} | {r['severity']} | "
                    f"{r['confidence']} | {r['paragraph_index']} | "
                    "同意不填 / 推翻填 verdict+理由 / 补证据改 evidence |\n")
    with open(os.path.join(output_dir, "evidence-list.md"), "w", encoding="utf-8") as f:
        f.write(f"# 证据清单 — {case_id}（信号初判，待复核）\n\n")
        for r in prov_result:
            f.write(f"- {r['candidate_id']}（段 {r['paragraph_index']}）："
                    f"{r['sentence'] or r['span']}\n  依据：{r['evidence']}\n")
    print(json.dumps({"case_id": case_id, "candidates": len(ledger_cands),
                      "paragraphs": len(paragraphs), "notes": notes,
                      "signal_provisional": {"revise": n_rev,
                                             "keep": len(prov_result) - n_rev},
                      "judgments_file": jpath,
                      "next_step": ("review _signal_provisional in judgments.json "
                                    "(agree: leave blank; override: fill verdict "
                                    "+ reason; strengthen: replace evidence), "
                                    "then run build_result.py")},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
