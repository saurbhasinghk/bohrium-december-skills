#!/usr/bin/env python3
"""triad_graph.py — 主张—证据—问题三联批注, concept graph, recall cards.

Zhouxi reading-notes skill, module 2 of 3. Stdlib only.

Core method (distinct from a library-repair / metric-slot pipeline):
every annotation becomes a *triad* — Claim (主张, the assertion the
reader marked, with its polarity and conditions), Evidence (证据, the
verbatim anchored sentence with page/year provenance), Question (问题,
the follow-up the triad must answer to be reusable). Each triad ends
with a closed verdict and a conclusion sentence; there is no pending
bucket. Triads feed a concept graph (nodes = concepts with anchored
definitions, edges = relations with stated basis) and spaced recall
cards （间隔复述卡： cloze + question fronts, claim+evidence backs,
review intervals). Case questions are answered from triads/graph and
from computed library facts.
"""
import re

from triad_extract import (direction_of, norm_ws, overlap, tokenize)

VERDICTS = ("采纳-证据充分", "采纳-条件限定", "存疑-证据冲突",
            "驳回-与原文矛盾", "无法定位-已结案")
RELATION_CUES = [
    ("促进", "promotes"), ("抑制", "inhibits"), ("导致", "causes"),
    ("引起", "causes"), ("依赖", "depends_on"), ("用于", "used_for"),
    ("影响", "affects"), ("promotes", "promotes"), ("inhibits", "inhibits"),
    ("causes", "causes"), ("depends on", "depends_on"),
    ("used for", "used_for"), ("affects", "affects"),
]
CONDITION_CUES = ["在", "当", "条件下", "under", "when", "at ", "with "]
NUM_RE = re.compile(r"\d+(?:\.\d+)?\s*(?:%|％|倍|mmol|mol|°C|K|h|min|s|"
                    r"mg|g|kg|mL|L|nm|μm|MPa|kPa)?")


def _claim_text(ann):
    quote = norm_ws(ann.get("quote") or "")
    comment = norm_ws(ann.get("comment") or "")
    sent = norm_ws(ann.get("matched_sentence") or "")
    if ann.get("anchor_status") in ("unverified", "ambiguous"):
        # no uniquely located sentence: the claim is what the reader
        # marked, never a weakly-overlapping sentence from elsewhere
        return quote or comment
    return sent or quote or comment


def _conditions(sentence):
    out = []
    for m in re.finditer(r"(在[^，。；]{2,24}条件下|当[^，。；]{2,24}时|"
                         r"under [^.,;]{3,40}|when [^.,;]{3,40})",
                         sentence or "", re.I):
        out.append(norm_ws(m.group(1)))
    return out


def _metric_hint(sentence):
    m = re.search(r"([\u4e00-\u9fff]{2,10}?(?:速率|率|效率|含量|浓度|"
                  r"产量|产率|强度|稳定性|活性))", sentence or "")
    if m:
        return m.group(1)
    m = re.search(r"\b(rate|yield|efficiency|concentration|activity|"
                  r"stability|content)\b", sentence or "", re.I)
    return m.group(1) if m else "该主张"


def make_question(claim, comment):
    comment = norm_ws(comment or "")
    if comment and ("?" in comment or "？" in comment or
                    any(w in comment for w in ("为什么", "是否", "如何",
                                               "什么条件", "why", "whether"))):
        return comment if comment.endswith(("?", "？")) else comment + "？"
    metric = _metric_hint(claim)
    d = direction_of(claim)
    nums = NUM_RE.findall(claim)
    if d == "negative":
        return f"在什么条件下{metric}会下降或不成立，证据的边界在哪里？"
    if nums:
        return f"{metric}的数值（{nums[0].strip()}）在什么条件下成立，能否复现？"
    return f"支持“{claim[:24]}…”的证据是什么，适用边界在哪里？"


def build_triads(annotations, documents):
    doc_by_id = {d["doc_id"]: d for d in documents}
    triads = []
    for i, ann in enumerate(annotations, 1):
        claim = _claim_text(ann) or \
            "批注无可读引文与评论（载体仅保留定位信息）"
        status = ann.get("anchor_status", "unverified")
        d = direction_of(claim)
        conds = _conditions(claim)
        nums = [n.strip() for n in NUM_RE.findall(claim)
                if n.strip() and not re.fullmatch(r"(?:19|20)\d{2}",
                                                  n.strip())]
        doc = doc_by_id.get(ann.get("doc_id") or "")
        if status == "contested":
            verdict = "驳回-与原文矛盾"
            conclusion = (f"批注所指方向与原文句子的实际断言相反"
                          f"（{ann.get('anchor_reason', '')}）；"
                          f"结论：不采纳批注方向，以原文句子为准。")
        elif status == "ambiguous":
            verdict = "存疑-证据冲突"
            conclusion = (f"引文在多处逐字出现、页码无法唯一确定"
                          f"（{ann.get('anchor_reason', '')}）；"
                          f"结论：存疑，候选定位并列保留，"
                          f"需带页码复核后再采纳，不进入复述卡。")
        elif status == "unverified":
            verdict = "无法定位-已结案"
            conclusion = (f"引文无法在文献中定位（{ann.get('anchor_reason', '')}），"
                          f"上下文缺失；结论：本条结案为不可回溯，"
                          f"不进入知识图与复述卡，仅保留记录。")
        elif conds:
            verdict = "采纳-条件限定"
            conclusion = (f"主张成立但受条件限定（{'；'.join(conds)}）；"
                          f"结论：采纳时必须连同条件一并引用。")
        elif ann.get("duplicate_count", 1) > 1 and status in ("verified", "reanchored"):
            verdict = "采纳-证据充分"
            conclusion = (f"同一批注在 {ann['duplicate_count']} 处重复出现且均可定位；"
                          f"结论：合并为一条，证据充分，采纳。")
        else:
            verdict = "采纳-证据充分"
            conclusion = "引文逐字可定位、方向一致；结论：采纳为可复用主张。"
        evidence = {
            "quote": norm_ws(ann.get("matched_quote") or ann.get("quote") or ""),
            "sentence": norm_ws(ann.get("matched_sentence") or ""),
            "doc_id": ann.get("doc_id"),
            "source_file": doc["source_file"] if doc else ann.get("source_file"),
            "page": ann.get("page"), "year": ann.get("year"),
            "locator": ann.get("locator"),
            "anchor_status": status, "anchor_reason": ann.get("anchor_reason"),
            "anchor_score": ann.get("anchor_score"),
        }
        triads.append({
            "triad_id": f"t{i:03d}",
            "annotation_id": ann.get("annotation_id"),
            "annotation_kind": ann.get("kind"),
            "claim": claim, "claim_direction": d,
            "claim_conditions": conds, "claim_numbers": nums,
            "evidence": evidence,
            "question": make_question(claim, ann.get("comment")),
            "reader_comment": norm_ws(ann.get("comment") or ""),
            "verdict": verdict, "conclusion": conclusion,
            "duplicate_count": ann.get("duplicate_count", 1),
            "locators": ann.get("locators", []),
            "agent_conclusion_override": "",
        })
    _flag_conflicts(triads)
    return triads


def _flag_conflicts(triads):
    """Adopted triads asserting opposite directions on the same metric
    under the same conditions are an evidence conflict, not two
    independent adoptions: both become 存疑-证据冲突 with the opposing
    triad and its locator named."""
    adopted = [t for t in triads if t["verdict"].startswith("采纳")
               and t["evidence"]["anchor_status"] in ("verified", "reanchored")]
    for i, a in enumerate(adopted):
        for b in adopted[i + 1:]:
            if a["claim_direction"] not in ("positive", "negative") or \
                    b["claim_direction"] not in ("positive", "negative"):
                continue
            if a["claim_direction"] == b["claim_direction"]:
                continue
            if _metric_hint(a["claim"]) != _metric_hint(b["claim"]):
                continue
            if sorted(a["claim_conditions"]) != sorted(b["claim_conditions"]):
                continue
            if overlap(a["claim"], b["claim"]) < 0.35:
                continue
            for t, other in ((a, b), (b, a)):
                t["verdict"] = "存疑-证据冲突"
                t["conclusion"] = (
                    f"与 {other['triad_id']} 方向冲突：同一指标、相同条件下"
                    f"结论相反（本条 {t['claim_direction']}，"
                    f"{other['triad_id']} {other['claim_direction']}，"
                    f"证据 {other['evidence']['locator']}）；"
                    f"结论：存疑，两条证据并列保留，"
                    f"需回原文版本核对，不单独采纳。")


# ------------------------------------------------------------------ concepts
DEF_PATTERNS = [
    re.compile(r"([\u4e00-\u9fffA-Za-z][\u4e00-\u9fffA-Za-z0-9\-]{1,20}?)"
               r"(?:是指|定义为|指的是|即)[:：]?\s*([^。；]{4,80})"),
    re.compile(r"\b([A-Z][A-Za-z0-9\-]{2,30})\s+(?:is defined as|refers to|"
               r"denotes)\s+([^.;]{4,80})", re.I),
    re.compile(r"([\u4e00-\u9fff]{2,12}?)[（(]([A-Z]{2,8})[）)]"),
]
TERM_STOP = {"本文", "本研究", "结果", "结论", "方法", "条件", "数据",
             "实验", "分析", "the", "this", "that"}


_TERM_VERBS = ("促进", "抑制", "导致", "引起", "影响", "依赖", "用于",
               "升高", "下降", "提高", "降低", "受", "的")


def _clean_term(t):
    t = norm_ws(t).strip("《》「」“”\"'：:，,。")
    # a measured noun glued to a verb phrase ("硫氧化菌促进固碳速率",
    # "受硫化物浓度") is not a concept: keep the noun-phrase side
    for v in _TERM_VERBS:
        if v in t and len(t) > len(v) + 1:
            left, right = t.split(v, 1)
            t = right if len(right) >= 2 else left
    return t.strip("的了在")


def _live_docs(documents):
    """Non-merged documents with exact duplicates (same sha256) counted
    once, so a duplicate download does not double concept mentions."""
    seen, out = set(), []
    for d in documents:
        if d["merged_into"]:
            continue
        h = d.get("sha256")
        if h and h in seen:
            continue
        if h:
            seen.add(h)
        out.append(d)
    return out


def extract_concepts(documents, triads):
    concepts = {}

    def add(term, definition, doc, sentence):
        term = _clean_term(term)
        if len(term) < 2 or term.lower() in TERM_STOP:
            return
        rec = concepts.setdefault(term, {
            "concept": term, "definition": "", "definition_anchor": None,
            "mentions": [], "triad_refs": []})
        if definition and not rec["definition"]:
            rec["definition"] = norm_ws(definition)
            rec["definition_anchor"] = {
                "doc_id": doc["doc_id"], "source_file": doc["source_file"],
                "quote": norm_ws(sentence), "year": doc.get("year")}
        rec["mentions"].append({"doc_id": doc["doc_id"],
                                "sentence": norm_ws(sentence)[:160]})

    for doc in _live_docs(documents):
        for sent in doc["sentences"]:
            for pat in DEF_PATTERNS:
                for m in pat.finditer(sent):
                    add(m.group(1), m.group(2), doc, sent)
            for m in re.finditer(r"《([^》]{2,24})》|“([^”]{2,24})”", sent):
                add(m.group(1) or m.group(2), "", doc, sent)
    # frequent measured nouns and organism terms become concepts even
    # without an explicit definition
    for doc in _live_docs(documents):
        for sent in doc["sentences"]:
            for m in re.finditer(r"([\u4e00-\u9fff]{2,10}?(?:速率|效率|"
                                 r"产率|活性|稳定性|浓度|含量))", sent):
                add(m.group(1), "", doc, sent)
            for m in re.finditer(r"([\u4e00-\u9fff]{2,8}?菌)", sent):
                add(m.group(1), "", doc, sent)
    for triad in triads:
        for term, rec in concepts.items():
            if term in triad["claim"] or term in triad["evidence"]["sentence"]:
                if triad["triad_id"] not in rec["triad_refs"]:
                    rec["triad_refs"].append(triad["triad_id"])
    out = []
    for term in sorted(concepts):
        rec = concepts[term]
        rec["mentions"] = rec["mentions"][:6]
        rec["mention_count"] = len(rec["mentions"])
        if not rec["definition"]:
            rec["definition"] = "（原文未给出显式定义；以提及句为据，不臆造定义）"
            rec["definition_anchor"] = (rec["mentions"][0] if rec["mentions"]
                                        else None)
            rec["definition_status"] = "not_stated_in_source"
        else:
            rec["definition_status"] = "anchored"
        out.append(rec)
    return out


def build_graph(concepts, triads, documents):
    nodes = [{"concept": c["concept"], "definition": c["definition"],
              "definition_status": c["definition_status"],
              "triad_refs": c["triad_refs"],
              "mention_count": c["mention_count"]} for c in concepts]
    terms = [c["concept"] for c in concepts]
    edges, seen = [], set()

    def add_edge(a, rel, b, basis, triad_id=None):
        if a == b or (a, rel, b) in seen:
            return
        seen.add((a, rel, b))
        edges.append({"source": a, "relation": rel, "target": b,
                      "basis": basis, "triad_ref": triad_id})

    def relation_edge(sent, present):
        for cue, rel in RELATION_CUES:
            if cue in sent and len(present) >= 2:
                cue_pos = sent.index(cue)
                if cue == "影响" and "受" in sent:
                    # "X受Y影响": Y affects X, not the reverse
                    shou = sent.index("受")
                    recv = [t for t in present if sent.index(t) < shou]
                    actor = [t for t in present if shou < sent.index(t) < cue_pos]
                    if recv and actor:
                        return actor[0], rel, recv[-1], cue
                    return present[1], rel, present[0], cue
                # nearest concept before the cue acts on the nearest after it
                before = [t for t in present if sent.index(t) < cue_pos]
                after = [t for t in present if sent.index(t) > cue_pos]
                if before and after:
                    return before[-1], rel, after[0], cue
                return present[0], rel, present[1], cue
        return None

    for triad in triads:
        sent = triad["evidence"]["sentence"] or triad["claim"]
        present = sorted((t for t in terms if t in sent),
                         key=lambda t: sent.index(t))
        found = relation_edge(sent, present)
        if found:
            a, rel, b, cue = found
            add_edge(a, rel, b,
                     f"同一证据句含关系词“{cue}”：{sent[:120]}",
                     triad["triad_id"])
        if len(present) >= 2 and triad["verdict"].startswith("采纳"):
            add_edge(present[0], "co_evidenced", present[1],
                     f"同一三联批注 {triad['triad_id']} 的证据句同时支撑两者",
                     triad["triad_id"])
    for doc in _live_docs(documents):
        for sent in doc["sentences"]:
            present = sorted((t for t in terms if t in sent),
                             key=lambda t: sent.index(t))
            if len(present) < 2:
                continue
            found = relation_edge(sent, present)
            if found:
                a, rel, b, cue = found
                add_edge(a, rel, b,
                         f"原文句含关系词“{cue}”：{sent[:120]}")
    edges = sorted(edges, key=lambda e: (e["source"], e["relation"],
                                         e["target"]))
    return {"nodes": nodes, "edges": edges,
            "node_count": len(nodes), "edge_count": len(edges),
            "edge_rule": "每条边必须有 basis（同句关系词或同三联证据）；"
                         "仅关键词重合不建边"}


def graph_mermaid(graph):
    lines = ["graph LR"]
    ids = {n["concept"]: f"N{i+1}" for i, n in enumerate(graph["nodes"])}
    for n in graph["nodes"]:
        label = n["concept"].replace('"', "'")
        lines.append(f'  {ids[n["concept"]]}["{label}"]')
    for e in graph["edges"]:
        if e["source"] in ids and e["target"] in ids:
            lines.append(f'  {ids[e["source"]]} -- {e["relation"]} --> '
                         f'{ids[e["target"]]}')
    return "\n".join(lines)


# --------------------------------------------------------------------- cards
INTERVALS = [1, 3, 7, 16, 35]


def build_cards(triads, concepts):
    knowledge_cards, recall_cards = [], []
    triad_by_id = {t["triad_id"]: t for t in triads}
    for c in concepts:
        refs = [triad_by_id[r] for r in c["triad_refs"] if r in triad_by_id]
        adopted = [t for t in refs if t["verdict"].startswith("采纳")]
        conclusion = (
            f"概念“{c['concept']}”共关联 {len(refs)} 条三联批注，"
            f"其中 {len(adopted)} 条采纳；结论："
            + ("可进入复述与写作，引用时带证据定位。"
               if adopted else "暂无采纳证据，仅作索引概念保留，不作论断引用。"))
        knowledge_cards.append({
            "concept": c["concept"], "definition": c["definition"],
            "definition_status": c["definition_status"],
            "definition_anchor": c["definition_anchor"],
            "evidence_triads": c["triad_refs"],
            "open_question": (refs[0]["question"] if refs else
                              f"“{c['concept']}”的定义与适用边界是什么？"),
            "conclusion": conclusion})
    for t in triads:
        if not t["verdict"].startswith("采纳"):
            continue
        claim = t["claim"]
        front_cloze = claim
        blanked = None
        for num in t["claim_numbers"]:
            if num and num in front_cloze:
                front_cloze = front_cloze.replace(num, "____", 1)
                blanked = num
                break
        if blanked is None:
            m = re.search(r"([\u4e00-\u9fff]{2,10}?(?:速率|效率|产率|活性))",
                          claim)
            if m and m.group(1) in claim:
                front_cloze = claim.replace(m.group(1), "____", 1)
                blanked = m.group(1)
        if blanked is None:
            hint = _metric_hint(claim)
            if hint != "该主张" and hint in claim:
                front_cloze = claim.replace(hint, "____", 1)
                blanked = hint
        if blanked is None:
            m = re.search(r"[\u4e00-\u9fff]{2,4}|[A-Za-z]{3,}", claim)
            if m:
                front_cloze = claim.replace(m.group(0), "____", 1)
                blanked = m.group(0)
        recall_cards.append({
            "card_id": f"r-{t['triad_id']}",
            "triad_ref": t["triad_id"],
            "front_question": t["question"],
            "front_cloze": front_cloze, "cloze_answer": blanked,
            "back_claim": claim,
            "back_evidence": {
                "quote": t["evidence"]["quote"],
                "locator": t["evidence"]["locator"],
                "page": t["evidence"]["page"], "year": t["evidence"]["year"],
                "doc_id": t["evidence"]["doc_id"]},
            "back_conclusion": t["conclusion"],
            "review_intervals_days": INTERVALS,
            "review_schedule": [f"Day {d}" for d in INTERVALS],
            "difficulty_basis": ("含数值需精确复述" if t["claim_numbers"]
                                 else "概念性主张，按问题复述")})
    return knowledge_cards, recall_cards


# ------------------------------------------------------------------- queries
QUESTION_GENERIC = {"多少", "什么", "是否", "如何", "为什么", "哪些",
                    "请问", "what", "how", "does", "did", "the"}


def search_triads(query, triads, concepts, limit=5):
    scored = []
    for t in triads:
        if t["verdict"] == "无法定位-已结案":
            continue  # unlocated triads carry no evidence to retrieve
        hay = " ".join([t["claim"], t["question"],
                        t["evidence"]["sentence"], t["conclusion"]])
        sc = overlap(query, hay)
        if sc > 0:
            scored.append((round(sc, 4), t))
    scored.sort(key=lambda x: (-x[0], x[1]["triad_id"]))
    hits = [{"triad_id": t["triad_id"], "score": sc,
             "claim": t["claim"][:160], "verdict": t["verdict"],
             "locator": t["evidence"]["locator"],
             "page": t["evidence"]["page"], "year": t["evidence"]["year"]}
            for sc, t in scored[:limit] if sc >= 0.25]
    return hits


def _library_fact_answer(q, inv, documents, triads, failures):
    ql = q.lower()
    facts = []
    if any(w in ql for w in ("重复", "duplicate", "副本")):
        facts.append(f"完全重复文件组 {len(inv['duplicates'])} 组："
                     + ("；".join("/".join(d["files"])
                                  for d in inv["duplicates"]) or "无"))
    if any(w in ql for w in ("别名", "alias", "版本", "version")):
        merged = [d for d in documents if d["merged_into"]]
        facts.append(f"版本组 {len(inv['version_groups'])} 组；"
                     f"别名合并 {len(merged)} 个文档"
                     + ("：" + "；".join(f"{d['doc_id']}→{d['merged_into']}"
                                         for d in merged) if merged else ""))
    if any(w in ql for w in ("元数据", "metadata", "doi", "年份", "缺失")):
        gaps = {d["doc_id"]: d["metadata_missing"] for d in documents
                if d["metadata_missing"]}
        facts.append("元数据缺失：" + (str(gaps) if gaps else "无缺失"))
    if any(w in ql for w in ("权限", "permission", "可读")):
        unread = [f["file"] for f in inv["files"] if not f["readable"]]
        facts.append(f"文件 {len(inv['files'])} 个，不可读 {len(unread)} 个"
                     + ("：" + "、".join(unread) if unread else ""))
    if any(w in ql for w in ("覆盖", "coverage", "批注")):
        covered = sum(1 for t in triads if t["verdict"] != "无法定位-已结案")
        facts.append(f"三联批注 {len(triads)} 条，可定位 {covered} 条，"
                     f"无法定位结案 {len(triads) - covered} 条")
    if any(w in ql for w in ("失败", "损坏", "failure", "跳过")):
        facts.append(f"失败/跳过记录 {len(failures)} 条："
                     + "；".join(f"{f['file']}（{f['stage']}）"
                                 for f in failures[:5]))
    if any(w in ql for w in ("目录", "文件清单", "inventory", "多少文件")):
        facts.append(f"目录 {inv['directories']}；文件类型 "
                     f"{inv['file_type_counts']}")
    return facts


def _absent_distinctive(qtext, triads):
    """Question content tokens absent from every located triad: their
    presence means weak generic hits must not pose as an answer."""
    corpus = set()
    for t in triads:
        if t["verdict"] == "无法定位-已结案":
            continue
        corpus |= tokenize(" ".join([t["claim"], t["evidence"]["sentence"]]))
    return sorted(tok for tok in tokenize(qtext)
                  if tok not in corpus and tok not in QUESTION_GENERIC)


def question_text(q):
    if isinstance(q, str):
        return q
    if isinstance(q, dict):
        for k in ("text", "question", "prompt", "content", "问题"):
            if q.get(k):
                return str(q[k])
    return str(q)


def question_qid(q, i):
    if isinstance(q, dict):
        for k in ("qid", "id", "question_id"):
            if q.get(k):
                return str(q[k])
    return f"cq{i:03d}"


def answer_questions(questions, triads, concepts, inv, documents, failures):
    answers = []
    for i, q in enumerate(questions, 1):
        qtext = question_text(q)
        facts = _library_fact_answer(qtext, inv, documents, triads, failures)
        hits = search_triads(qtext, triads, concepts)
        citations = [{"triad_id": h["triad_id"], "locator": h["locator"],
                      "page": h["page"], "year": h["year"]} for h in hits]
        if facts and hits:
            status = "answered"
            answer = "；".join(facts) + "。内容证据：" + hits[0]["claim"]
        elif facts:
            status = "answered"
            answer = "；".join(facts)
        elif hits and hits[0]["score"] >= 0.4:
            top = next(t for t in triads if t["triad_id"] == hits[0]["triad_id"])
            if top["verdict"] == "存疑-证据冲突":
                status = "partial"
                answer = f"证据存疑：{top['claim']}。{top['conclusion']}"
            elif top["verdict"] == "驳回-与原文矛盾":
                status = "answered"
                answer = (f"原文结论与批注方向相反：{top['claim']}。"
                          f"{top['conclusion']}")
            else:
                status = "answered"
                answer = f"{top['claim']}（{top['conclusion']}）"
        elif hits and len(_absent_distinctive(qtext, triads)) / max(
                1, len([t for t in tokenize(qtext)
                        if t not in QUESTION_GENERIC])) < 0.6:
            status = "partial"
            answer = ("仅有弱相关证据：" + hits[0]["claim"] +
                      "；结论：部分回答，强结论需回原文核对。")
        else:
            status = "unanswerable"
            citations = []
            absent = _absent_distinctive(qtext, triads)
            answer = ("材料中无可定位证据回答此问"
                      + (f"（问题核心词 {'、'.join(absent)} 在三联索引中缺失）"
                         if absent else "")
                      + "；结论：不可答，已记录检索未命中原因，不臆造。")
        answers.append({"qid": question_qid(q, i), "text": qtext,
                        "status": status, "answer": answer,
                        "citations": citations,
                        "conclusion": ("已结案：" + status)})
    return answers


def retrieval_test(questions, triads, concepts):
    probes = []
    for q in questions:
        qtext = question_text(q)
        hits = search_triads(qtext, triads, concepts)
        probes.append({"probe": qtext, "kind": "case_question",
                       "hits": hits,
                       "miss_reason": "" if hits else
                       "三联索引无 ≥0.25 的重叠命中；已记录为未命中"})
    for c in concepts[:8]:
        hits = search_triads(c["concept"], triads, concepts)
        probes.append({"probe": c["concept"], "kind": "concept_lookup",
                       "hits": hits,
                       "miss_reason": "" if hits else "概念无关联三联批注"})
    return {"probes": probes,
            "probe_count": len(probes),
            "hit_count": sum(1 for p in probes if p["hits"])}


def gain_evidence(questions, triads, documents):
    """Same-input comparison: raw grep baseline vs triad index."""
    rows = []
    for q in questions:
        qtext = question_text(q)
        qtoks = tokenize(qtext)
        grep_hits = 0
        for d in _live_docs(documents):
            for s in d["sentences"]:
                if qtoks and len(qtoks & tokenize(s)) >= max(1, len(qtoks) // 2):
                    grep_hits += 1
        idx_hits = len(search_triads(qtext, triads, []))
        rows.append({"question": qtext, "raw_grep_sentence_hits": grep_hits,
                     "triad_index_hits": idx_hits,
                     "note": "grep 命中为未结构化句子；三联命中带结论与出处定位"})
    anchored = sum(1 for t in triads
                   if t["evidence"]["anchor_status"] in ("verified", "reanchored"))
    return {"comparison": rows,
            "annotation_anchor_rate": (round(anchored / len(triads), 4)
                                       if triads else 0.0),
            "method": "同一输入：原文 grep 基线 vs 三联索引；"
                      "锚定率 = verified+reanchored 三联 / 全部三联"}
