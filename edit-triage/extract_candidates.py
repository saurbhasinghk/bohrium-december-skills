#!/usr/bin/env python3
"""Extract triage candidates + manuscript + case context.

Accepts, in priority order:
  1. Any *.json under the input dir that contains a candidate list
     (keys: candidates / candidate_list / items / highlights, or a
     top-level list of objects with an id-like key).
  2. A .docx manuscript: paragraphs are extracted with stdlib
     zipfile+XML; runs with highlight/shading become candidates;
     ids come from nearby text like C01-1 when present, else
     sequential <case>-<n>. If no highlights exist, docx comments
     (word/comments.xml) anchored text is used as fallback.
  3. A .txt/.md manuscript: candidates from lines marked
     [CANDIDATE] or the Chinese candidate marker.

Case context mining (v5): every input material (input.json string
fields, per-case notes, .txt/.md side files) is scanned for
genre cues, author edit scope / locked candidates, and design or
terminology notes. The mined context is written to
<work>/case_context.json and fed to the signal engine (case-note
design statements count as authoritative design evidence; locked
candidates get clarify-only handling directions).

Writes into the work dir: ledger.json, manuscript.txt,
case_context.json, judgments.template.json and (if absent) a
ready-to-edit judgments.json. judgments entries arrive PRE-FILLED
with the signal provisional (verdict / severity / evidence) plus
an inline _review block (sentence, neighbours, section, two-sided
argument, what to verify) and a top-level _review_order listing
boundary/conflict items first — the agent edits only
disagreements. The provisional deliverable in output/ is built
by build_result.build_deliverable(stage="provisional") so its
fields match the final build exactly (status 部分完成 pending
review). Exit 0 if artifacts produced; 2 only when the input
dir itself is unreadable. Stdlib only.
"""
import json, os, re, sys, zipfile
import xml.etree.ElementTree as ET

ID_RE = re.compile(r"\b([A-Z]\d{2}-\d+|P01-\d+|C\d{2}-\d+)\b")
SENT_RE = re.compile(r"(?<=[。！？；.!?;])\s*")
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

GENRE_CUES = {
    "medical": ("医学", "临床", "患者", "疗法", "治疗", "综述", "临床试验",
                "medical", "clinical", "patient"),
    "ecology": ("生态", "样地", "物种", "生物量", "群落", "ecolog",
                "species", "plot"),
    "sociology": ("社会学", "社会", "命题", "伦理", "理论框架", "访谈",
                  "田野", "sociolog", "ethics"),
}
LOCKED_KEYS = ("locked", "lock", "锁定", "不可修改", "作者锁定",
               "edit_scope", "author_scope", "编辑范围", "锁定范围")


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
                    if it.get("locked") or it.get("is_locked"):
                        entry["locked"] = True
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


def collect_context_strings(data, path=""):
    """All string leaves of a JSON value, with their key paths."""
    out = []
    if isinstance(data, dict):
        for k, v in data.items():
            out += collect_context_strings(v, f"{path}.{k}" if path else k)
    elif isinstance(data, list):
        for i, v in enumerate(data):
            out += collect_context_strings(v, f"{path}[{i}]")
    elif isinstance(data, str) and data.strip():
        out.append((path, data.strip()))
    return out


def mine_case_context(json_datas, side_texts, manuscript_text):
    """Genre, locked candidates and context texts from all materials."""
    context_texts, sources = [], []
    locked_ids = set()
    locked_spans = []
    for name, data in json_datas:
        for path, s in collect_context_strings(data):
            low_path = path.lower()
            if any(k in low_path for k in ("manuscript", "full_text")):
                continue
            if len(s) >= 12:
                context_texts.append(s)
                sources.append(f"{name}:{path}")
            if any(k in low_path for k in LOCKED_KEYS) or \
                    any(k in s for k in ("锁定", "不可修改", "locked")):
                for m in ID_RE.finditer(s):
                    locked_ids.add(m.group(1))
                if len(s) >= 8 and not ID_RE.search(s):
                    locked_spans.append(s)
        # explicit locked lists
        def walk(v, key=""):
            if isinstance(v, dict):
                for k, val in v.items():
                    if any(lk in k.lower() for lk in LOCKED_KEYS):
                        if isinstance(val, list):
                            for item in val:
                                if isinstance(item, str):
                                    if ID_RE.fullmatch(item.strip()):
                                        locked_ids.add(item.strip())
                                    elif len(item.strip()) >= 8:
                                        locked_spans.append(item.strip())
                                elif isinstance(item, dict):
                                    cid = item.get("candidate_id") or \
                                        item.get("id")
                                    if cid:
                                        locked_ids.add(str(cid))
                        elif isinstance(val, str) and ID_RE.search(val):
                            for m in ID_RE.finditer(val):
                                locked_ids.add(m.group(1))
                    walk(val, k)
            elif isinstance(v, list):
                for item in v:
                    walk(item, key)
        walk(data)
    for name, txt in side_texts:
        context_texts.append(txt)
        sources.append(name)
        if any(k in txt for k in ("锁定", "不可修改", "locked")):
            for m in ID_RE.finditer(txt):
                locked_ids.add(m.group(1))
    haystack = (manuscript_text + "\n" + "\n".join(context_texts)).lower()
    genre, best = "", 0
    for g, cues in GENRE_CUES.items():
        score = sum(haystack.count(c.lower()) for c in cues)
        if score > best:
            genre, best = g, score
    return {"genre": genre if best >= 2 else "general",
            "locked_candidates": sorted(locked_ids),
            "locked_spans": locked_spans[:20],
            "context_texts": context_texts[:60],
            "context_sources": sources[:60]}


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


def docx_comment_spans(path):
    """Fallback anchors: text covered by docx comments."""
    spans = []
    try:
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
            if "word/comments.xml" not in names:
                return spans
            doc = ET.fromstring(z.read("word/document.xml"))
    except Exception:
        return spans
    for p in doc.iter(W + "p"):
        cur, in_comment = "", False
        for node in p.iter():
            if node.tag == W + "commentRangeStart":
                in_comment = True
            elif node.tag == W + "commentRangeEnd":
                if cur.strip():
                    spans.append(cur.strip())
                cur, in_comment = "", False
            elif in_comment and node.tag == W + "t" and node.text:
                cur += node.text
    return spans


def _norm(text):
    return re.sub(r"[\s，。；：、,.!?！？;:'\"“”‘’（）()\[\]【】\-—/\\]", "",
                  str(text or "")).lower()


def _sentences(para):
    protected = para
    for abbr in ("et al.", "Fig.", "fig.", "No.", "Dr.", "Mr.", "Ms.",
                 "vs.", "e.g.", "i.e.", "approx."):
        protected = protected.replace(abbr, abbr[:-1] + "\u0001")
    protected = re.sub(r"(?<=\d)\.(?=\d)", "\u0001", protected)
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


def build_provisional_deliverable(work_dir, output_dir, notes):
    """Provisional artifacts via the same builder as the final
    deliverable (fields identical; status 部分完成 pending review)."""
    try:
        here = os.path.dirname(os.path.abspath(__file__))
        if here not in sys.path:
            sys.path.insert(0, here)
        import build_result
        code, _summary = build_result.build_deliverable(
            work_dir, output_dir, stage="provisional")
        if code != 0:
            notes.append("provisional build failed; see build_result output")
    except Exception as e:
        notes.append(f"provisional build unavailable: {e}")


def main(argv):
    input_dir, work_dir, output_dir = "/app/input", "/app/work", "/app/output"
    args = argv[1:]
    for i, a in enumerate(args):
        if a == "--input" and i + 1 < len(args): input_dir = args[i + 1]
        elif a == "--work" and i + 1 < len(args): work_dir = args[i + 1]
        elif a == "--output" and i + 1 < len(args): output_dir = args[i + 1]
    if not os.path.isdir(input_dir):
        print(f"error: input dir not found: {input_dir}", file=sys.stderr)
        return 2
    os.makedirs(work_dir, exist_ok=True)
    os.makedirs(output_dir, exist_ok=True)
    notes = []

    case_id = "UNKNOWN"
    raw_cands, paragraphs = [], []
    json_datas, side_texts = [], []
    manuscript_text = ""
    for jp in find_files(input_dir, (".json",)):
        if re.search(r"expected|answer|gold|scoring", os.path.basename(jp), re.I):
            notes.append(f"scoring/expected file ignored: {os.path.basename(jp)}")
            continue
        data = read_json(jp)
        if data is None:
            notes.append(f"unreadable json skipped: {os.path.basename(jp)}")
            continue
        json_datas.append((os.path.basename(jp), data))
        if case_id == "UNKNOWN":
            case_id = case_id_from(data, case_id)
        raw_cands += candidates_from_json(data)
        if not manuscript_text:
            manuscript_text = manuscript_from_json(data)
    for dp in find_files(input_dir, (".docx",)):
        if case_id == "UNKNOWN":
            m = re.search(r"\b([A-Z]\d{2}|P01)\b", os.path.basename(dp))
            if m:
                case_id = m.group(1)
        try:
            paras = docx_paragraphs(dp)
            for text, spans in paras:
                paragraphs.append(text)
                for sp in spans:
                    m = ID_RE.search(text)
                    raw_cands.append({"id": m.group(1) if m else None,
                                      "span": sp})
            if not any(c.get("span") for c in raw_cands):
                cspans = docx_comment_spans(dp)
                if cspans:
                    notes.append(f"docx comments fallback: {len(cspans)} "
                                 "comment-anchored spans used as candidates")
                    for sp in cspans:
                        raw_cands.append({"id": None, "span": sp})
        except Exception as e:
            notes.append(f"docx parse failed {os.path.basename(dp)}: {e}")
    for tp in find_files(input_dir, (".txt", ".md")):
        try:
            txt = open(tp, encoding="utf-8-sig").read()
        except Exception:
            continue
        if not manuscript_text and (len(txt) > 200 or
                                    "[CANDIDATE]" in txt or
                                    "候选" in txt):
            manuscript_text = txt
        else:
            side_texts.append((os.path.basename(tp), txt[:8000]))
        for line in txt.splitlines():
            s = line.strip()
            if s.startswith("[CANDIDATE]") or s.startswith("候选"):
                m = ID_RE.search(s)
                span = re.sub(r"^\[CANDIDATE\]\s*|^候选\s*[:：]?\s*", "", s)
                if m:
                    span = span.replace(m.group(1), "", 1).strip(" ：:")
                raw_cands.append({"id": m.group(1) if m else None,
                                  "span": span or s})
    if manuscript_text and not paragraphs:
        paragraphs = [ln.strip() for ln in manuscript_text.splitlines()
                      if ln.strip()]
    if case_id == "UNKNOWN" and raw_cands:
        m = ID_RE.search(json.dumps(raw_cands, ensure_ascii=False))
        if m:
            case_id = m.group(1).rsplit("-", 1)[0]
    if not raw_cands:
        notes.append("no candidate list / highlights found in input; "
                     "candidates must be supplied manually in ledger.json")

    case_context = mine_case_context(json_datas, side_texts,
                                     manuscript_text or
                                     "\n".join(paragraphs))
    notes.append(f"case context mined: genre={case_context['genre']}, "
                 f"locked={case_context['locked_candidates'] or 'none'}, "
                 f"context sources={len(case_context['context_sources'])}")

    seen, cands = set(), []
    for c in raw_cands:
        cid = c.get("id")
        span = (c.get("span") or "").strip()
        if not cid:
            cid = f"{case_id}-{len(cands) + 1}"
        cid = str(cid).strip()
        if cid in seen:
            continue
        seen.add(cid)
        ctx = context_for(span, paragraphs, cid=cid, given=c)
        locked = bool(c.get("locked")) or \
            cid in case_context["locked_candidates"] or \
            any(_norm(span) and _norm(span)[:24] in _norm(ls)
                for ls in case_context["locked_spans"])
        cands.append({
            "candidate_id": cid,
            "span": span,
            "sentence": ctx["sentence"] or span,
            "prev_sentence": ctx["prev_sentence"],
            "next_sentence": ctx["next_sentence"],
            "paragraph_index": ctx["paragraph_index"],
            "paragraph": ctx["paragraph"],
            "anchor_found": bool(ctx["sentence"]) or bool(c.get("sentence")),
            "locked": locked,
        })
    ledger = {"case_id": case_id, "candidates": cands,
              "extraction_notes": notes}
    with open(os.path.join(work_dir, "ledger.json"), "w",
              encoding="utf-8") as f:
        json.dump(ledger, f, ensure_ascii=False, indent=2)
    with open(os.path.join(work_dir, "manuscript.txt"), "w",
              encoding="utf-8") as f:
        f.write("\n".join(paragraphs))
    with open(os.path.join(work_dir, "case_context.json"), "w",
              encoding="utf-8") as f:
        json.dump(case_context, f, ensure_ascii=False, indent=2)

    # Pre-filled judgments: signal provisional + inline review block.
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)
    provisionals = {}
    try:
        import signal_triage
        provisionals = signal_triage.analyze_all(
            ledger, paragraphs, case_context=case_context)
    except Exception as e:
        notes.append(f"signal provisional unavailable: {e}")
    entries, review_order = [], []
    for c in cands:
        prov = provisionals.get(c["candidate_id"]) or {}
        sig_codes = [s["code"] for s in prov.get("signals", [])]
        check_hint = ("信号冲突：双向证据并存，须回查冲突信号定案"
                      if prov.get("conflict") else
                      "边界案例：核对双向论证后定案" if prov.get("boundary_case") else
                      "硬伤已点名：核对证据引用后保留或改判" if sig_codes else
                      "无信号：确认语境功能后保留即可")
        entries.append({
            "candidate_id": c["candidate_id"],
            "verdict": prov.get("verdict", "应保留"),
            "severity": prov.get("severity", "S0"),
            "evidence": prov.get("evidence_text",
                                 "信号初判不可用，待人工复核"),
            "_review": {
                "span": c["span"],
                "sentence": c["sentence"],
                "prev_sentence": c["prev_sentence"],
                "next_sentence": c["next_sentence"],
                "section": prov.get("section", ""),
                "locked": c["locked"],
                "confidence": prov.get("confidence", "low"),
                "signals": sig_codes,
                "argument_for_revise": prov.get("argument_for_revise", []),
                "argument_for_keep": prov.get("argument_for_keep", []),
                "decision_rationale": prov.get("decision_rationale", ""),
                "check_hint": check_hint,
                "how_to_override": ("认同初判：不动本条；改判：改 verdict"
                                    "（必要时 severity）并在 evidence 写"
                                    "一句理由；补证据：把 evidence 换成"
                                    "更具体的原文引用+核查结果"),
            },
        })
        if prov.get("boundary_case") or prov.get("conflict"):
            review_order.append(c["candidate_id"])
    review_order += [c["candidate_id"] for c in cands
                     if c["candidate_id"] not in review_order]
    template = {
        "_how_to_use": ("每条已预填信号初判（verdict/severity/evidence）。"
                        "按 _review_order 顺序复核（边界与冲突优先）："
                        "认同就不动；改判改 verdict 并在 evidence 写"
                        "理由；补证据换 evidence。不要删除或改名"
                        "candidate_id。_review 块只读参考，可保留。"),
        "_review_order": review_order,
        "judgments": entries,
    }
    with open(os.path.join(work_dir, "judgments.template.json"), "w",
              encoding="utf-8") as f:
        json.dump(template, f, ensure_ascii=False, indent=2)
    jpath = os.path.join(work_dir, "judgments.json")
    if not os.path.exists(jpath):
        with open(jpath, "w", encoding="utf-8") as f:
            json.dump(template, f, ensure_ascii=False, indent=2)
    build_provisional_deliverable(work_dir, output_dir, notes)
    print(json.dumps({"case_id": case_id, "candidates": len(cands),
                      "genre": case_context["genre"],
                      "locked": case_context["locked_candidates"],
                      "notes": notes}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
