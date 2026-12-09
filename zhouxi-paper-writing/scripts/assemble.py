#!/usr/bin/env python3
"""Slot assembly: fill IMRaD rhetorical slots from typed atoms.

Sections are emitted in declared order from a fixed slot list, so a
missing section can never be inserted in the wrong place. Numbers are
printed only from the value registry. Citations are emitted only on
sentences derived from a bound citation atom, at the polarity the bound
evidence earns. Null outcomes are first-class Results content.
"""
import re

from atoms import (SECTION_LABEL, SECTION_ORDER, find_citations, fmt_value,
                   polarity_of, quantity_draft_only,
                   quantity_material_supported)

CAUSAL_ZH = ["导致", "引起", "促使", "使…", "证明了", "证实了"]
CAUSAL_EN = ["caused", "causes", "led to", "leads to", "resulted in", "proves", "proved"]
SOFTEN = [("导致", "与"), ("引起", "与"), ("促使", "与"), ("证明了", "表明"), ("证实了", "表明"),
          ("显著降低了", "显著低于"), ("显著提高了", "显著高于"), ("降低了", "低于"), ("提高了", "高于"),
          ("caused", "was associated with"), ("causes", "is associated with"),
          ("led to", "was associated with"), ("resulted in", "was associated with"),
          ("proves", "suggests"), ("proved", "suggested")]


def render_citation(ref, style, lang, index):
    if style == "numbered":
        return "[%d]" % (index + 1)
    if style == "author-year":
        sn = ref.get("surname", "")
        yr = ref.get("year", "")
        if lang == "zh" and re.search(r"[\u4e00-\u9fff]", sn):
            return "（%s等，%s）" % (sn, yr)
        return "(%s et al., %s)" % (sn, yr)
    return "[%s]" % ref["key"]


def qtext(q):
    v = fmt_value(q["value"])
    if q["kind"] == "p":
        return "p = %s" % v
    if q["unit"] == "%":
        return "%s%%" % v
    if q["unit"]:
        return "%s %s" % (v, q["unit"])
    return v


def find_q(bundle, kind=None, label_contains=None, group=None):
    for q in bundle["registry"].quantities:
        if kind and q["kind"] != kind:
            continue
        if label_contains and label_contains not in q["label"]:
            continue
        if group is not None and q["group"] != group:
            continue
        return q
    return None


def primary_pair(bundle):
    """(treatment_q, control_q, derived) for the headline comparison."""
    for d in bundle["derived"]:
        a = next((q for q in bundle["registry"].quantities if q["id"] == d["inputs"][0]), None)
        b = next((q for q in bundle["registry"].quantities if q["id"] == d["inputs"][1]), None)
        if a and b:
            return a, b, d
    return None, None, None


def strip_unresolved_citations(bundle, text):
    """Remove citation tokens that do not resolve to the provided
    reference list; returns (text, first_resolved_ref_key). A verbatim
    source sentence must never carry a phantom citation into the
    manuscript."""
    cites = find_citations(text, bundle["refs"])
    resolved = next((c["ref"] for c in cites if c["ref"] is not None), None)
    for c in sorted(cites, key=lambda c: -c["span"][0]):
        if c["ref"] is None:
            text = text[:c["span"][0]] + text[c["span"][1]:]
    return re.sub(r"\s+", " ", text).strip(), resolved


def outcome_sentence(bundle, atom, lang):
    """Sentence for an outcome atom, worded at its earned strength.
    Null outcomes are retained as non-significance with the p-value."""
    text, _ref = strip_unresolved_citations(bundle, atom["text"].strip())
    if lang == "zh" and text.startswith("组间比较"):
        treat, _c, _d = primary_pair(bundle)
        if treat is not None:
            text = treat["label"] + text
    if not text.endswith(("。", ".", "！", "？")):
        text += "。" if lang == "zh" else "."
    if atom["polarity"] == "null":
        if lang == "zh":
            if "未见显著差异" not in text and "无显著差异" not in text and "差异无统计学意义" not in text:
                text = text.rstrip("。") + "，组间未见显著差异。"
            text = text.replace("无效果", "未见显著差异").replace("没有影响", "未见显著差异")
        else:
            if "not significant" not in text.lower() and "no significant" not in text.lower():
                text = text.rstrip(".") + "; the difference was not significant."
            text = re.sub(r"no effect", "no significant difference", text, flags=re.I)
    if not bundle["design"]["causal_claims_allowed"]:
        for a, b in SOFTEN:
            if a in text:
                text = text.replace(a, b)
    return text


def citation_sentence(bundle, atom, lang, ref_index):
    """Sentence carrying a citation. Contradicted material claims are
    replaced by the bound evidence wording; the citation only ever sits
    on content the bound evidence supports."""
    ref = next((r for r in bundle["refs"] if r["key"] == atom["ref"]), None)
    if ref is None:
        return None
    cite = render_citation(ref, bundle["citation_style"], lang, ref_index.get(ref["key"], 0))
    if atom["verdict"] == "contradicted":
        ev = (ref.get("note") or ref.get("title") or "").strip()
        if lang == "zh":
            base = "既往研究显示，%s" % (ev if ev else "该结局未见显著差异")
            if not base.endswith("。"):
                base += "。"
            return base.rstrip("。") + cite + "。"
        base = "Prior work reported that %s" % (ev if ev else "the difference was not significant")
        return base.rstrip(".") + " " + cite + "."
    text = atom["text"].strip()
    # strip any existing citation token; re-render in the venue style
    text = re.sub(r"\[@?[A-Za-z][A-Za-z0-9_:\-]*\d{4}[A-Za-z]?\]|\[\d{1,3}\]", "", text)
    text = re.sub(r"[（(][^）)]{0,30}\d{4}[)）]", "", text)
    text = re.sub(r"[\u4e00-\u9fff]{1,3}等\s*[（(]\d{4}[)）]", "", text)
    text = re.sub(r"\s+", " ", text).strip(" ，,")
    if not text.endswith(("。", ".")):
        text += "。" if lang == "zh" else "."
    if lang == "zh":
        return text.rstrip("。") + cite + "。"
    return text.rstrip(".") + " " + cite + "."


DESIGN_ZH = {"rct": "随机对照", "cohort": "队列", "observational": "观察性", "cross_sectional": "横断面",
             "experimental": "实验", "case_control": "病例对照", "qualitative": "质性", "review": "综述"}
GROUP_ZH = {"treatment": "干预组", "control": "对照组", "baseline": "基线", "followup": "干预后"}


def design_label(bundle, lang):
    t = bundle["design"]["type"]
    return DESIGN_ZH.get(t, t) if lang == "zh" else t


def rq_clean(atom):
    if not atom:
        return ""
    t = atom["text"]
    t = re.sub(r"^(研究问题|research question)[：:\s]*", "", t, flags=re.I)
    # a draft abstract restates the question behind its own framing
    # ('本研究为队列研究，旨在回答以下问题：…'); keep only the question
    t = re.sub(r"^本研究为[^，。]{0,16}研究[，,]旨在回答以下问题[：:]", "", t)
    t = re.sub(r"^[^。]{0,24}旨在回答以下问题[：:]", "", t)
    return t


def bounded_statement(slot, lang):
    if lang == "zh":
        return "（材料未提供本节所需内容，此处为限定声明：本节结论待作者补充材料后完善，见待核清单。）"
    return "(The materials do not provide the content this section requires; this bounded statement marks the gap for the author — see the review checklist.)"


def assemble(bundle, fill=None):
    """Returns (manuscript_md, provenance, missing, changes).
    fill: flat dict from fill.json; keys: title, slot:<section>, adjudicate:<Qid>."""
    fill = fill or {}
    lang = bundle["language"]
    labels = SECTION_LABEL[lang]
    reg = bundle["registry"]
    ref_index = {r["key"]: i for i, r in enumerate(bundle["refs"])}
    missing = []
    changes = []
    prov = []   # {slot, sentence, atom_ids, quantity_ids, ref}

    def emit(slot, text, atom_ids=None, quantity_ids=None, ref=None):
        prov.append({"slot": slot, "sentence": text,
                     "atom_ids": atom_ids or [], "quantity_ids": quantity_ids or [],
                     "ref": ref})
        return text

    # adjudications from the flat fill file resolve conflicts explicitly
    adjudicated = {}
    for k, v in fill.items():
        if k.startswith("adjudicate:"):
            qid = k.split(":", 1)[1]
            q = next((x for x in reg.quantities if x["id"] == qid), None)
            if q:
                try:
                    adjudicated[qid] = float(v)
                    changes.append({"kind": "adjudication", "target": qid,
                                    "detail": "conflict adjudicated to %s via fill.json" % v})
                except (TypeError, ValueError):
                    pass

    def qval(q):
        return adjudicated.get(q["id"], q["value"])

    def qtext_adj(q):
        qq = dict(q)
        qq["value"] = qval(q)
        return qtext(qq)

    draft_files = set(bundle.get("draft_files", []))
    conflict_missing_done = set()

    def add_conflict_missing(q):
        if q["id"] in conflict_missing_done or q["id"] in adjudicated:
            return
        conflict_missing_done.add(q["id"])
        alts = "、".join(fmt_value(c["value"]) for c in q["conflict_values"])
        missing.append({"item": "quantity conflict %s" % q["id"],
                        "conclusion": "materials disagree on %s (%s vs %s); both values reported, author adjudicates via fill.json key adjudicate:%s" % (q["label"], fmt_value(q["value"]), alts, q["id"])})

    def append_clause(s, clause, lang):
        # comma-joined: a semicolon would split the disagreement note into
        # a separate audit sentence from the value it qualifies
        if lang == "zh":
            return s.rstrip("。") + "，" + clause + "。"
        return s.rstrip(".") + ", " + clause + "."

    def derived_claim_mismatch(q):
        return not any(abs(float(q["value"]) - float(d["value"])) <= 0.05
                       for d in bundle["derived"])

    treat, ctrl, derived = primary_pair(bundle)
    primary_draft_only = bool(treat is not None and ctrl is not None
                              and quantity_draft_only(treat, draft_files)
                              and quantity_draft_only(ctrl, draft_files))
    # p_main belongs to the primary outcome atom, not merely the first
    # p-value mined (file order must not choose the headline statistic)
    p_main = None
    if bundle["outcomes"]:
        pm = __import__("re").search(r"p\s*[=<为]\s*(0?\.\d+)", bundle["outcomes"][0]["text"], __import__("re").I)
        if pm:
            p_main = next((q for q in reg.quantities if q["kind"] == "p"
                           and abs(float(q["value"]) - float(pm.group(1))) < 1e-9), None)
    if p_main is None:
        p_main = find_q(bundle, kind="p")
    n_main = find_q(bundle, kind="n")
    design = bundle["design"]
    rq_atom = bundle["rq"][0] if bundle["rq"] else None

    slots = {}
    # ---- title
    title = fill.get("title") or ""
    if not title:
        if treat is not None:
            title = ("%s的%s研究" % (treat["label"], design_label(bundle, lang)) if lang == "zh"
                     else "A %s study of %s" % (design["type"], treat["label"]))
        else:
            title = "学术论文稿" if lang == "zh" else "Manuscript draft"
        missing.append({"item": "title", "conclusion": "no title in materials; working title generated from the primary outcome — author to confirm or replace via fill.json key 'title'"})
    slots["title"] = ["# " + title]

    # ---- abstract: design + primary result + conclusion, same numbers as Results
    abs_s = []
    if lang == "zh":
        abs_s.append(emit("abstract", "本研究为%s研究，旨在回答以下问题：%s" % (
            design_label(bundle, lang),
            (rq_clean(rq_atom) if rq_atom else "任务所提出的研究问题")),
            atom_ids=[rq_atom["id"]] if rq_atom else []))
    else:
        abs_s.append(emit("abstract", "This %s study addresses the following question: %s" % (
            design["type"], rq_clean(rq_atom) if rq_atom else "the research question stated in the task"),
            atom_ids=[rq_atom["id"]] if rq_atom else []))
    if n_main is not None:
        if quantity_draft_only(n_main, draft_files):
            abs_s.append(emit("abstract",
                              ("草稿记载共纳入%s例研究对象，该样本量尚无材料来源，待核实（见待核清单）。" % fmt_value(qval(n_main))) if lang == "zh"
                              else "The draft reports %s participants; this sample size has no material source yet and awaits verification (see the review checklist)." % fmt_value(qval(n_main)),
                              quantity_ids=[n_main["id"]]))
        else:
            abs_s.append(emit("abstract",
                              ("共纳入%s例研究对象。" % fmt_value(qval(n_main))) if lang == "zh"
                              else "A total of %s participants were included." % fmt_value(qval(n_main)),
                              quantity_ids=[n_main["id"]]))
    if primary_draft_only:
        abs_s.append(emit("abstract",
                          "主要结局数值仅见于已有稿件、尚无材料来源，结论判定为无来源待核实（见结果与待核清单）。" if lang == "zh"
                          else "The primary-outcome values appear only in the existing draft with no material source; they are reported as unverified draft claims (see Results and the review checklist).",
                          quantity_ids=[treat["id"], ctrl["id"]]))
    elif treat is not None and ctrl is not None:
        s = ("干预组%s为%s，对照组为%s" % (treat["label"], qtext_adj(treat), qtext_adj(ctrl))) if lang == "zh" else (
            "The %s was %s in the treatment group and %s in the control group" % (treat["label"], qtext_adj(treat), qtext_adj(ctrl)))
        if derived is not None:
            s += ("，相对变化为%s%%" % fmt_value(derived["value"])) if lang == "zh" else (
                ", a relative change of %s%%" % fmt_value(derived["value"]))
        if p_main is not None:
            s += "（%s）" % qtext(p_main) if lang == "zh" else " (%s)" % qtext(p_main)
        s += "。" if lang == "zh" else "."
        abs_s.append(emit("abstract", s, quantity_ids=[treat["id"], ctrl["id"]] + ([p_main["id"]] if p_main else [])))
    null_outcomes = sorted([a for a in bundle["outcomes"] if a["polarity"] == "null"],
                           key=lambda a: -len(a["text"]))
    # draft-claim nulls are concluded in Results as unverified claims;
    # the abstract only carries registry-supported or conflicted nulls
    for a in [x for x in null_outcomes if x.get("support") != "draft_claim"][:1]:
        abs_s.append(emit("abstract", outcome_sentence(bundle, a, lang), atom_ids=[a["id"]],
                          quantity_ids=a.get("quantity_ids", [])))
    if primary_draft_only:
        concl = ("结论：主要结局主张待核实，核实前不作结论。" if lang == "zh"
                 else "Conclusion: the primary-outcome claim awaits verification; no conclusion is drawn until it is verified.")
    elif lang == "zh":
        concl = ("结论：在本研究条件下，干预与%s的改善相关，结论强度与%s设计相匹配。" % (
            treat["label"] if treat else "主要结局", design_label(bundle, lang))) if not design["causal_claims_allowed"] else (
            "结论：干预提高了%s，效应与随机对照设计相匹配。" % (treat["label"] if treat else "主要结局"))
    else:
        concl = ("Conclusion: under the study conditions, the intervention was associated with improvement in %s, at a strength matched to the %s design." % (
            treat["label"] if treat else "the primary outcome", design["type"])) if not design["causal_claims_allowed"] else (
            "Conclusion: the intervention improved %s, consistent with the randomized design." % (treat["label"] if treat else "the primary outcome"))
    abs_s.append(emit("abstract", concl))
    slots["abstract"] = abs_s

    # ---- introduction: RQ + bound citation context (never decorative)
    intro = []
    if rq_atom:
        intro.append(emit("introduction", rq_clean(rq_atom), atom_ids=[rq_atom["id"]]))
    used_refs = set()
    for a in bundle["citations"]:
        if a["verdict"] in ("used", "contradicted") and a["ref"] not in used_refs:
            s = citation_sentence(bundle, a, lang, ref_index)
            if s:
                intro.append(emit("introduction", s, atom_ids=[a["id"]], ref=a["ref"]))
                used_refs.add(a["ref"])
                if a["verdict"] == "contradicted":
                    changes.append({"kind": "citation_contradiction_replaced", "target": a["ref"],
                                    "detail": "material claim contradicted its bound evidence; evidence wording used: %s" % a["verdict_reason"]})
    if not intro:
        intro.append(emit("introduction", bounded_statement("introduction", lang)))
        missing.append({"item": "introduction content", "conclusion": "no research-question or citable context atom in materials; bounded statement emitted, author to supply background via fill.json slot:introduction"})
    slots["introduction"] = intro

    # ---- methods
    meth = []
    if lang == "zh":
        meth.append(emit("methods", "本研究采用%s设计。" % design_label(bundle, lang)))
    else:
        meth.append(emit("methods", "This study used a %s design." % design["type"]))
    if n_main is not None:
        n_draft_only = quantity_draft_only(n_main, draft_files)
        if n_draft_only:
            s = ("草稿记载共纳入%s例研究对象，该样本量尚无材料来源，待核实" % fmt_value(qval(n_main))) if lang == "zh" else (
                "The draft reports %s participants; this sample size has no material source yet and awaits verification" % fmt_value(qval(n_main)))
            missing.append({"item": "draft claim sample size %s" % n_main["id"],
                            "conclusion": "sample size appears only in the existing draft with no material registry source; reported as unverified, author to supply the material source"})
        else:
            s = ("共纳入%s例研究对象" % fmt_value(qval(n_main))) if lang == "zh" else (
                "A total of %s participants were included" % fmt_value(qval(n_main)))
        if n_main["conflict_values"] and n_main["id"] not in adjudicated:
            alts = "、".join(fmt_value(c["value"]) for c in n_main["conflict_values"])
            s += ("；另有%s例的记载，两处不一致，待作者核定（见待核清单）" % alts) if lang == "zh" else (
                "; another report gives %s, an unresolved disagreement flagged for the author" % alts)
            add_conflict_missing(n_main)
        s += "。" if lang == "zh" else "."
        meth.append(emit("methods", s, quantity_ids=[n_main["id"]]))
    for a in bundle["atoms"]:
        if a["type"] == "method" and a["text"] not in [p["sentence"] for p in prov]:
            t = a["text"]
            if not t.endswith(("。", ".", "？", "！", "?", "!")):
                t += "。" if lang == "zh" else "."
            meth.append(emit("methods", t, atom_ids=[a["id"]]))
            if len(meth) >= 8:
                break
    slots["methods"] = meth

    # ---- results: primary comparison first, every outcome incl. nulls
    res = []
    if treat is not None and ctrl is not None and not primary_draft_only:
        s = ("干预组%s为%s，对照组为%s" % (treat["label"], qtext_adj(treat), qtext_adj(ctrl))) if lang == "zh" else (
            "The %s was %s in the treatment group and %s in the control group" % (treat["label"], qtext_adj(treat), qtext_adj(ctrl)))
        if derived is not None:
            s += ("，相对变化为%s%%（由两组数值复算）" % fmt_value(derived["value"])) if lang == "zh" else (
                ", a relative change of %s%% (recomputed from the two group values)" % fmt_value(derived["value"]))
        if p_main is not None:
            s += "（%s）" % qtext(p_main) if lang == "zh" else " (%s)" % qtext(p_main)
        s += "。" if lang == "zh" else "."
        res.append(emit("results", s, quantity_ids=[treat["id"], ctrl["id"]] + ([p_main["id"]] if p_main else [])))
    # one Results sentence per (polarity, p-value) outcome: the same null
    # result stated in prose and in a table row is reported once, using
    # the fuller wording
    by_outcome = {}
    for a in bundle["outcomes"]:
        pm = re.search(r"p\s*[=<为]\s*(0?\.\d+)", a["text"], re.I)
        key = (a["polarity"], pm.group(1) if pm else a["text"][:20])
        if key not in by_outcome or len(a["text"]) > len(by_outcome[key]["text"]):
            by_outcome[key] = a
    for a in sorted(by_outcome.values(), key=lambda x: 0 if x.get("role") == "primary" else 1):
        qids = a.get("quantity_ids", [])
        if a.get("support") == "draft_claim":
            # no material registry source: conclude as an unverified draft
            # claim in Results — reported, judged, and routed to the
            # checklist, never printed as an established finding
            txt, txt_ref = strip_unresolved_citations(bundle, a["text"].strip())
            if not txt.endswith(("。", ".", "！", "？")):
                txt += "。" if lang == "zh" else "."
            if lang == "zh":
                s = ("草稿主张（无来源，待核实）：%s该主张仅见于已有稿件（%s），未见于材料注册表，"
                     "结论判定为无来源待核实；作者须补充材料来源，或删除该主张。" % (txt, a["source"]))
            else:
                s = ("Draft claim (no source, unverified): %s This claim appears only in the existing "
                     "draft (%s) with no material registry source; it is concluded as unverified — "
                     "the author must supply the material source or remove the claim." % (txt, a["source"]))
            res.append(emit("results", s, atom_ids=[a["id"]], quantity_ids=qids, ref=txt_ref))
            missing.append({"item": "draft claim %s" % a["id"],
                            "conclusion": "outcome '%s' appears only in the existing draft (%s) with no material registry source; reported as an unverified draft claim — author to supply the material source or remove it" % (a["text"][:60], a["source"])})
            changes.append({"kind": "draft_claim_disposition", "target": a["id"],
                            "detail": "draft-only outcome concluded as an unverified draft claim in Results instead of being printed as a finding"})
            continue
        s = outcome_sentence(bundle, a, lang)
        for qid in qids:
            q = next((x for x in reg.quantities if x["id"] == qid), None)
            if q is None:
                continue
            if qid in adjudicated:
                # adjudicated conflicts print the adjudicated value, not
                # whichever value the source sentence happened to carry
                bad = {round(float(q["value"]), 4)} | {round(float(c["value"]), 4) for c in q["conflict_values"]}
                bad.discard(round(float(adjudicated[qid]), 4))
                def _sub_adj(m, bad=bad, adj=adjudicated[qid]):
                    return fmt_value(adj) if round(float(m.group(1)), 4) in bad else m.group(0)
                s = re.sub(r"(\d+(?:\.\d+)?)", _sub_adj, s)
            elif q["conflict_values"]:
                # dual-report whichever conflicted values the sentence does
                # not already carry (a draft sentence may carry the
                # alternate value while the registry primary is the other)
                present = {round(float(x), 4) for x in re.findall(r"\d+(?:\.\d+)?", s)}
                vals = [q["value"]] + [c["value"] for c in q["conflict_values"]]
                alts = "、".join(fmt_value(v) for v in vals
                                 if round(float(v), 4) not in present)
                if "不一致" not in s and "disagreement" not in s.lower():
                    if alts:
                        clause = ("材料中另有%s的记载，两处不一致，待作者核定" % alts) if lang == "zh" else (
                            "the materials also report %s, an unresolved disagreement" % alts)
                    else:
                        clause = "两处记载不一致，待作者核定" if lang == "zh" else (
                            "the two reports disagree and await author adjudication")
                    s = append_clause(s, clause, lang)
                add_conflict_missing(q)
            if q["kind"] == "derived_claim" and derived_claim_mismatch(q) and bundle["derived"]:
                d0 = bundle["derived"][0]
                clause = ("其中相对变化由两组数值复算为%s%%，与所报%s%%不一致，待作者核定"
                          % (fmt_value(d0["value"]), fmt_value(q["value"]))) if lang == "zh" else (
                    "the relative change recomputes to %s%% from the two group values, disagreeing with the reported %s%%" % (fmt_value(d0["value"]), fmt_value(q["value"])))
                if "不一致" not in s and "disagreement" not in s.lower() and "disagreeing" not in s.lower():
                    s = append_clause(s, clause, lang)
                missing.append({"item": "derived claim %s" % q["id"],
                                "conclusion": "reported relative change %s%% disagrees with the recomputed %s%%; both values reported, author to correct the draft or the group values" % (fmt_value(q["value"]), fmt_value(d0["value"]))})
        res.append(emit("results", s, atom_ids=[a["id"]], quantity_ids=qids))
    # remaining outcome-like registry quantities not yet reported.
    # Prose context quantities (follow-up months, age thresholds, repeat
    # counts) stay in Methods via method atoms; only outcome quantities
    # (percentages, grouped values, table values) are reported here.
    reported = set()
    for p in prov:
        reported.update(p["quantity_ids"])
    # derived claims are verified against recomputation: a matching claim
    # is already carried by the primary sentence; a mismatching one is
    # dual-reported with the recomputed value
    for q in reg.quantities:
        if q["kind"] != "derived_claim" or q["id"] in reported:
            continue
        if not derived_claim_mismatch(q):
            reported.add(q["id"])
            continue
        if bundle["derived"]:
            d0 = bundle["derived"][0]
            s = ("所报%s为%s，由两组数值复算为%s%%，两处不一致，待作者核定。" % (q["label"], qtext_adj(q), fmt_value(d0["value"]))) if lang == "zh" else (
                "The reported %s was %s; recomputation from the two group values gives %s%%, an unresolved disagreement." % (q["label"], qtext_adj(q), fmt_value(d0["value"])))
            missing.append({"item": "derived claim %s" % q["id"],
                            "conclusion": "reported relative change %s%% disagrees with the recomputed %s%%; both values reported, author to correct the draft or the group values" % (fmt_value(q["value"]), fmt_value(d0["value"]))})
        else:
            s = ("草稿主张（无来源，待核实）：%s为%s，该相对变化无可复算的组间数值，待作者补充来源。" % (q["label"], qtext_adj(q))) if lang == "zh" else (
                "Draft claim (no source, unverified): the %s was %s, with no group values to recompute it from; the author must supply the source." % (q["label"], qtext_adj(q)))
            missing.append({"item": "draft claim %s" % q["id"],
                            "conclusion": "derived claim has no group values to recompute from; reported as unverified, author to supply the material source"})
        res.append(emit("results", s, quantity_ids=[q["id"]]))
        reported.add(q["id"])
    for q in reg.quantities:
        if q["id"] in reported or q["kind"] in ("p", "n"):
            continue
        csv_sourced = any(str(s.get("source", "")).lower().endswith(".csv") for s in q["sources"])
        if not (q["kind"] in ("pct", "value")
                or (q.get("group") and (csv_sourced or quantity_draft_only(q, draft_files)))):
            continue
        gword = GROUP_ZH.get(q.get("group", ""), "") if lang == "zh" else (
            {"treatment": "treatment-group ", "control": "control-group "}.get(q.get("group", ""), ""))
        if quantity_draft_only(q, draft_files):
            s = ("草稿主张（无来源，待核实）：%s%s为%s，该数值仅见于已有稿件，未见于材料注册表，待作者补充材料来源或删除该主张。" % (gword, q["label"], qtext_adj(q))) if lang == "zh" else (
                "Draft claim (no source, unverified): the %s%s was %s; this value appears only in the existing draft with no material registry source — the author must supply the source or remove the claim." % (gword, q["label"], qtext_adj(q)))
            missing.append({"item": "draft claim %s" % q["id"],
                            "conclusion": "quantity %s (%s) appears only in the existing draft with no material registry source; reported as an unverified draft claim — author to supply the material source or remove it" % (q["label"], qtext_adj(q))})
            changes.append({"kind": "draft_claim_disposition", "target": q["id"],
                            "detail": "draft-only quantity concluded as an unverified draft claim in Results instead of being printed as a finding"})
        elif q["conflict_values"] and q["id"] not in adjudicated:
            alts = "、".join(fmt_value(c["value"]) for c in q["conflict_values"])
            s = ("%s%s为%s，材料中另有%s的记载，两处不一致，待作者核定。" % (gword, q["label"], qtext_adj(q), alts)) if lang == "zh" else (
                "The %s%s was %s; the materials also report %s, an unresolved disagreement." % (gword, q["label"], qtext_adj(q), alts))
            add_conflict_missing(q)
        else:
            s = ("%s%s为%s。" % (gword, q["label"], qtext_adj(q))) if lang == "zh" else ("The %s%s was %s." % (gword, q["label"], qtext_adj(q)))
        res.append(emit("results", s, quantity_ids=[q["id"]]))
        reported.add(q["id"])
    # figures/tables: mention + regenerated caption from registry supports
    for fig in bundle["figures"]:
        fid_zh = ("图" if fig["kind"] == "figure" else "表") + fig["id"].split()[-1]
        mention = ("结果见%s。" % fid_zh) if lang == "zh" else ("Results are shown in %s." % fig["id"])
        res.append(emit("results", mention))
        sup_qs = [next((q for q in reg.quantities if q["id"] == sid), None) for sid in fig["supports"]]
        sup_qs = [q for q in sup_qs if q]
        if sup_qs:
            cap_text = fig.get("caption") or ("结果汇总" if lang == "zh" else "Summary of results")
            if fig["verdict"] == "caption-unsupported":
                # strip the unsupported numbers from the material caption;
                # only registry values may be printed
                cap_text = re.sub(r"[（(][^）)]*\d[^）)]*[)）]", "", cap_text).strip()
                cap_text = re.sub(r"\d+(?:\.\d+)?\s*%?", "", cap_text).strip(" ，,")
                changes.append({"kind": "caption_regenerated", "target": fig["id"],
                                "detail": "material caption reported a number no quantity supports; caption regenerated from registry values"})
            else:
                # a caption that already carries a numeric parenthetical
                # (e.g. from an existing draft) would duplicate the
                # registry supports appended below; print supports once,
                # from the registry
                cap_text = re.sub(r"[（(][^）)]*\d[^）)]*[)）]\s*$", "", cap_text).strip()
            cap = ("%s %s（%s）" % (fid_zh, cap_text,
                                   "；".join("%s%s %s" % (GROUP_ZH.get(q.get("group", ""), ""), q["label"], qtext_adj(q)) for q in sup_qs))) if lang == "zh" else (
                "%s. %s (%s)" % (fig["id"], cap_text,
                                  "; ".join("%s %s" % (q["label"], qtext_adj(q)) for q in sup_qs)))
        else:
            cap = ("%s %s" % (fid_zh, fig.get("caption") or "（图注待作者补充）")) if lang == "zh" else (
                "%s. %s" % (fig["id"], fig.get("caption") or "(caption to be supplied by the author)"))
            missing.append({"item": "caption for %s" % fig["id"],
                            "conclusion": "no registry quantity supports this caption; caption kept verbatim/placeholder and flagged for author confirmation"})
        res.append(emit("results", cap))
    if not res:
        res.append(emit("results", bounded_statement("results", lang)))
        missing.append({"item": "results content", "conclusion": "no outcome atom or quantity in materials; bounded statement emitted, author to supply results via fill.json slot:results"})
    slots["results"] = res

    # ---- discussion: principal finding -> literature -> limitations
    disc = []
    if primary_draft_only:
        s = ("草稿所称主要发现（待核实）：干预组%s（%s）高于对照组（%s），该数值尚无材料来源，核实前不作讨论结论。" % (treat["label"], qtext_adj(treat), qtext_adj(ctrl))) if lang == "zh" else (
            "The draft's principal claim (unverified): %s was higher in the treatment group (%s) than in the control group (%s); these values have no material source yet, so no discussion conclusion is drawn until they are verified." % (treat["label"], qtext_adj(treat), qtext_adj(ctrl)))
        disc.append(emit("discussion", s, quantity_ids=[treat["id"], ctrl["id"]]))
    elif treat is not None:
        s = ("本研究的主要发现是：干预组%s（%s）高于对照组（%s）" % (treat["label"], qtext_adj(treat), qtext_adj(ctrl))) if lang == "zh" else (
            "The principal finding is that %s was higher in the treatment group (%s) than in the control group (%s)" % (treat["label"], qtext_adj(treat), qtext_adj(ctrl)))
        if p_main is not None:
            s += "（%s）" % qtext(p_main) if lang == "zh" else " (%s)" % qtext(p_main)
        s += "。" if lang == "zh" else "."
        disc.append(emit("discussion", s, quantity_ids=[treat["id"], ctrl["id"]]))
    for a in bundle["citations"]:
        if a["verdict"] == "contradicted":
            s = citation_sentence(bundle, a, lang, ref_index)
            if s and s not in [p["sentence"] for p in prov]:
                disc.append(emit("discussion", s, atom_ids=[a["id"]], ref=a["ref"]))
                changes.append({"kind": "citation_contradiction_replaced", "target": a["ref"],
                                "detail": "material claim contradicted its bound evidence; evidence wording used: %s" % a["verdict_reason"]})
    lims = [a for a in bundle["atoms"] if a["type"] == "limitation"]
    if lims:
        for a in lims[:3]:
            t = a["text"]
            if not t.endswith(("。", ".", "？", "！", "?", "!")):
                t += "。" if lang == "zh" else "."
            disc.append(emit("discussion", t, atom_ids=[a["id"]]))
    else:
        if lang == "zh":
            disc.append(emit("discussion", "本研究存在以下局限：%s设计不能完全排除残余混杂，结论应按相关性强度理解；样本来自单一来源，结果的外推需谨慎。" % design_label(bundle, lang)))
        else:
            disc.append(emit("discussion", "Limitations: the %s design cannot fully exclude residual confounding, so findings should be read at associational strength; the single-source sample limits generalizability." % design["type"]))
    slots["discussion"] = disc

    # ---- conclusion: answer the RQ at earned strength
    if primary_draft_only:
        c = ("针对研究问题，主要结局主张仅见于已有稿件且无材料来源，待核实后方可下结论；核实前本稿不作结论性陈述。" if lang == "zh"
             else "In answer to the research question, the primary-outcome claim appears only in the existing draft with no material source; no conclusion is drawn until it is verified.")
    elif lang == "zh":
        c = ("针对研究问题，本研究显示干预与%s的改善相关" % (treat["label"] if treat else "主要结局")) if not design["causal_claims_allowed"] else (
            "针对研究问题，本研究表明干预提高了%s" % (treat["label"] if treat else "主要结局"))
        if treat is not None and ctrl is not None:
            c += "（%s vs %s" % (qtext_adj(treat), qtext_adj(ctrl))
            if p_main is not None:
                c += "，%s" % qtext(p_main)
            c += "）"
        if any(a.get("support") != "draft_claim" for a in null_outcomes):
            c += "；次要结局未见显著差异，该阴性结果与主要结局一并报告"
        c += "。"
    else:
        c = ("In answer to the research question, the intervention was associated with improvement in %s" % (treat["label"] if treat else "the primary outcome")) if not design["causal_claims_allowed"] else (
            "In answer to the research question, the intervention improved %s" % (treat["label"] if treat else "the primary outcome"))
        if treat is not None and ctrl is not None:
            c += " (%s vs %s" % (qtext_adj(treat), qtext_adj(ctrl))
            if p_main is not None:
                c += ", %s" % qtext(p_main)
            c += ")"
        if any(a.get("support") != "draft_claim" for a in null_outcomes):
            c += "; the secondary outcome showed no significant difference, reported alongside the primary result"
        c += "."
    slots["conclusion"] = [emit("conclusion", c,
                                quantity_ids=([treat["id"], ctrl["id"]] if treat else []))]

    # ---- declarations
    for kind in ("data_availability", "funding", "ethics", "conflicts"):
        d = bundle["declarations"].get(kind, {})
        if d.get("provided"):
            slots[kind] = [emit(kind, d["text"])]
        else:
            ph = ("[AUTHOR: 请补充%s]" % labels[kind]) if lang == "zh" else ("[AUTHOR: please supply the %s statement]" % labels[kind])
            slots[kind] = [emit(kind, ph)]
            conc = "no strong-pattern declaration in materials; author placeholder kept (never invented)"
            if d.get("weak_candidate"):
                conc += "; weak cue found for author confirmation: %s" % d["weak_candidate"][:80]
            missing.append({"item": "declaration %s" % kind, "conclusion": conc})

    # ---- references (only cited refs; uncited stay out and are concluded in checklist)
    cited = []
    for p in prov:
        if p.get("ref") and p["ref"] not in cited:
            cited.append(p["ref"])
    ref_lines = []
    for i, r in enumerate(bundle["refs"]):
        if r["key"] not in cited:
            missing.append({"item": "uncited reference %s" % r["key"],
                            "conclusion": "provided reference is not bound to any content-bearing sentence; left uncited rather than decoratively cited — author may bind it via fill.json prose"})
            continue
        parts = [r.get("authors", ""), "(%s)" % r.get("year", "") if r.get("year") else "",
                 r.get("title", ""), r.get("venue", "")]
        line = ". ".join(p for p in parts if p)
        if r.get("doi"):
            line += ". DOI: %s" % r["doi"]
        if bundle["citation_style"] == "bracket":
            line = "[%s] %s" % (r["key"], line)
        elif bundle["citation_style"] == "numbered":
            line = "[%d] %s" % (i + 1, line)
        ref_lines.append(line)
        if r.get("missing_fields"):
            missing.append({"item": "reference fields %s" % r["key"],
                            "conclusion": "materials lack %s for this reference; fields left missing and flagged, never reconstructed" % ", ".join(r["missing_fields"])})
    slots["references"] = ref_lines if ref_lines else [bounded_statement("references", lang)]

    # ---- apply agent slot overrides (one flat fill file)
    for k, v in fill.items():
        if k.startswith("slot:") and isinstance(v, str) and v.strip():
            slot = k.split(":", 1)[1]
            slots[slot] = [v.strip()]
            changes.append({"kind": "agent_slot_override", "target": slot,
                            "detail": "slot prose replaced from fill.json; backward audit re-checks every number and citation in it"})

    # ---- render in declared order
    required = bundle["required_sections"]
    order = [s for s in SECTION_ORDER if s in required or s in ("title", "abstract", "references")]
    for s in required:
        if s not in order:
            order.append(s)
    lines = []
    for s in order:
        if s == "title":
            lines.extend(slots.get("title", []))
            lines.append("")
            continue
        if s not in slots:
            slots[s] = [bounded_statement(s, lang)]
            missing.append({"item": "section %s" % s,
                            "conclusion": "required section has no slot content from materials; bounded statement emitted in declared order, author to supply via fill.json slot:%s" % s})
        lines.append("## " + labels.get(s, s))
        lines.append("")
        for para in slots[s]:
            lines.append(para)
            lines.append("")
    md = "\n".join(lines).strip() + "\n"
    return md, prov, missing, changes, adjudicated


def apply_safe_fixes(md, bundle, changes):
    """Token-level safe fixes on agent prose. One regex pass with a
    replacement function — offsets are never reused across edits, so
    text cannot be corrupted by stale positions. Unresolvable citation
    tokens are removed; numbers that mismatch the quantity their
    sentence names are substituted with the registry value."""
    lang = bundle["language"]
    refs = bundle["refs"]
    known_keys = {r["key"] for r in refs}

    def drop_bad_cite(m):
        k = m.group(1)
        if k in known_keys:
            return m.group(0)
        changes.append({"kind": "phantom_citation_removed", "target": k,
                        "detail": "citation [%s] does not resolve to the provided reference list; token removed, sentence kept" % k})
        return ""
    md = re.sub(r"\[@?([A-Za-z][A-Za-z0-9_:\-]*\d{4}[A-Za-z]?)\]", drop_bad_cite, md)

    # number substitution: a quantity may only claim a number in a
    # sentence that names its label (and, for grouped quantities, its
    # group cue before the number). Topic words alone never trigger a
    # substitution, so unrelated numbers are left untouched.
    reg = bundle["registry"]
    GROUP_CUES_F = {"treatment": ["干预组", "治疗组", "实验组", "观察组", "treatment", "intervention"],
                    "control": ["对照组", "常规组", "control", "placebo"],
                    "baseline": ["基线", "干预前", "baseline", "before"],
                    "followup": ["干预后", "随访后", "follow-up", "after"]}
    out_lines = []
    for line in md.splitlines():
        if line.startswith("#") or not re.search(r"\d", line):
            out_lines.append(line)
            continue
        protected = re.sub(r"(\d)\.(\d)", r"\1<dot>\2", line)
        sentences = re.split(r"(?<=[。！？.!?；;])", protected)
        fixed = []
        for sent in sentences:
            sent = sent.replace("<dot>", ".")
            def sub_num(m, sent=sent):
                val = float(m.group(1))
                unit = m.group(2) or ""
                if any(abs(float(q["value"]) - val) < 1e-9 for q in reg.quantities):
                    return m.group(0)
                best = None
                for q in reg.quantities:
                    if q["kind"] in ("p", "n"):
                        continue
                    if unit.strip() == "%" and q["unit"] != "%":
                        continue
                    if q["label"] not in sent:
                        continue
                    if q.get("group"):
                        cues = [c for c in GROUP_CUES_F.get(q["group"], []) if c in sent]
                        if not cues:
                            continue
                        gpos = max(sent.find(c) for c in cues)
                        if gpos > m.start():
                            continue
                        between = sent[gpos:m.start()]
                        others = [c for g, cs in GROUP_CUES_F.items() if g != q["group"] for c in cs]
                        if any(c in between for c in others):
                            continue
                        dist = m.start() - gpos
                    else:
                        dist = abs(sent.find(q["label"]) - m.start())
                    if best is None or dist < best[0]:
                        best = (dist, q)
                if best is not None:
                    q = best[1]
                    changes.append({"kind": "numeric_substitution", "target": q["id"],
                                    "detail": "agent prose value %s replaced with registry value %s for %s" % (fmt_value(val), fmt_value(q["value"]), q["label"])})
                    return fmt_value(q["value"]) + unit
                return m.group(0)
            sent = re.sub(r"(\d+(?:\.\d+)?)(\s*%|\s*(?:mg/L|mmHg|°C|kg|cm|mm|mL|g/L))?", sub_num, sent)
            fixed.append(sent)
        out_lines.append("".join(fixed))
    md = "\n".join(out_lines)
    # causal softening under non-causal designs
    if not bundle["design"]["causal_claims_allowed"]:
        for a, b in SOFTEN:
            if a in md:
                md = md.replace(a, b)
                changes.append({"kind": "causal_softening", "target": a,
                                "detail": "causal wording '%s' softened to '%s' under %s design" % (a, b, bundle["design"]["type"])})
    return md
