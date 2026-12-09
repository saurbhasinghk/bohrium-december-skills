#!/usr/bin/env python3
"""Backward audit: independently re-extract numbers, citations and claims
from the finished manuscript and require each to resolve back to an atom
or registry value. This is the reverse direction of assembly — the audit
trusts nothing the assembler claims, only what the delivered text says.
Every finding carries a concluded disposition (fix applied / author
action named / honest limitation), never a pending bucket.
"""
import re

from atoms import (P_RE, SECTION_ORDER, canon_section, find_citations,
                   fmt_value, polarity_of, split_sentences)

DECORATIVE_ZH = ["提供了背景", "提供背景", "奠定了基础", "具有参考价值", "相关研究表明", "已有研究指出",
                 "提供了理论支持", "提供了依据", "值得借鉴"]
DECORATIVE_EN = ["provides background", "provides context", "related work", "prior studies show",
                 "previous research", "lays the foundation", "is well studied"]
CAUSAL_ZH = ["导致", "引起", "促使", "证明了", "证实了"]
CAUSAL_EN = ["caused", "causes", "led to", "leads to", "resulted in", "proves", "proved"]
ABSENCE_ZH = ["无效果", "没有效果", "没有影响", "无影响", "完全无效"]
ABSENCE_EN = ["no effect", "had no effect", "does not affect", "no impact"]
ASSERT_CUES = ["优异", "卓越", "适合大规模", "适合工业", "excellent", "outstanding",
               "suitable for industrial", "promising candidate", "具有广阔前景", "应用前景广阔"]


def parse_sections(md):
    """Split manuscript into {canon_key: text} preserving order list."""
    sections = {}
    order = []
    current = "title"
    buf = []
    for line in md.splitlines():
        m = re.match(r"^#{1,3}\s+(.+)$", line)
        if m:
            sections[current] = "\n".join(buf)
            if current not in order:
                order.append(current)
            current = canon_section(m.group(1))
            buf = []
        else:
            buf.append(line)
    sections[current] = "\n".join(buf)
    if current not in order:
        order.append(current)
    return sections, order


def sentence_list(md):
    out = []
    sections, _ = parse_sections(md)
    for key, text in sections.items():
        if key == "references":
            continue
        for s in split_sentences(text):
            out.append((key, s))
    return out


def numbers_in(text):
    """Number tokens with context flags (skip citation-internal digits and
    digits inside alphanumeric identifiers like grant number 2023Z118)."""
    text = re.sub(r"\[@?[A-Za-z][A-Za-z0-9_:\-]*\d{4}[A-Za-z]?\]|\[\d{1,3}\]", " ", text)
    text = re.sub(r"10\.\d{4,}/\S+", " ", text)
    out = []
    for m in re.finditer(r"(\d+(?:\.\d+)?)(\s*%|\s*(?:mg/L|mmHg|°C|kg|cm|mm|mL|g/L|例|人|次|天|周|月|年|岁))?", text):
        before = text[m.start() - 1] if m.start() > 0 else ""
        after = text[m.end():m.end() + 1]
        # only ASCII letters make a digit part of an identifier (2023Z118);
        # a CJK character before a number ('为62.4%') is ordinary prose —
        # treating it as an identifier would blind the audit to most
        # reported quantities in a Chinese manuscript
        if (before.isascii() and before.isalpha()) or (after.isascii() and after.isalpha()):
            continue  # part of an identifier, not a reported quantity
        out.append({"value": float(m.group(1)), "unit": (m.group(2) or "").strip(),
                    "span": m.span(), "raw": m.group(0)})
    return out


def _cjk_bigrams(s):
    chars = re.findall(r"[\u4e00-\u9fff]", s)
    return set("".join(chars[i:i + 2]) for i in range(len(chars) - 1))


def overlap(a, b):
    ta = set(re.findall(r"[A-Za-z]{3,}", a.lower())) | _cjk_bigrams(a)
    tb = set(re.findall(r"[A-Za-z]{3,}", b.lower())) | _cjk_bigrams(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / max(min(len(ta), len(tb)), 1)


def audit(md, bundle, adjudicated=None):
    adjudicated = adjudicated or {}
    findings = []
    reg = bundle["registry"]
    refs = bundle["refs"]
    lang = bundle["language"]

    def add(code, severity, slot, detail, conclusion):
        findings.append({"code": code, "severity": severity, "slot": slot,
                         "detail": detail, "conclusion": conclusion})

    sections, order = parse_sections(md)
    sentences = sentence_list(md)
    full = md

    # ---- structure: presence + order via the single canon function
    required = bundle["required_sections"]
    for r in required:
        if r not in sections or not sections[r].strip():
            add("missing_section", "error", r, "required section %s absent or empty" % r,
                "assembly emits every required slot in declared order; a missing section means the slot was overridden away — restore via fill.json slot:%s" % r)
    idx = [SECTION_ORDER.index(s) for s in order if s in SECTION_ORDER]
    if idx != sorted(idx):
        add("section_out_of_order", "error", "structure", "section order %s" % order,
            "sections must follow the declared order; rebuild (assembly order is fixed) or restore slot order")
    for s in required:
        body = sections.get(s, "")
        if s not in ("references", "title") and body.strip():
            if "材料未提供" in body or "do not provide the content" in body:
                add("evidence_empty_section", "warning", s, "section carries only the bounded statement",
                    "honest partial: materials lack this section's content; author supplies it via fill.json slot:%s" % s)
            elif s not in ("funding", "ethics", "conflicts", "data_availability", "acknowledgements") and len(body.strip()) < 12:
                add("evidence_empty_section", "warning", s, "section body is a stub (%d chars)" % len(body.strip()),
                    "section too thin to support its claims; author expands via fill.json slot:%s" % s)

    # ---- numbers: every token resolves to the registry (backward check)
    reg_values = reg.value_set()
    for d in bundle["derived"]:
        reg_values.add(round(float(d["value"]), 4))
    for qid, v in adjudicated.items():
        reg_values.add(round(float(v), 4))
    whitelist_years = set()
    for r in refs:
        if r.get("year"):
            whitelist_years.add(float(r["year"]))
    for slot, sent in sentences:
        if slot in ("references", "funding", "ethics", "conflicts", "data_availability"):
            continue  # declaration numbers are author identifiers copied verbatim, not quantities
        for tok in numbers_in(sent):
            v = tok["value"]
            if v in whitelist_years and 1900 <= v <= 2099:
                continue
            if re.search(r"(图|表|Figure|Table|Fig\.)\s*%s\b" % fmt_value(v), sent):
                continue
            if any(abs(v - rv) < 1e-9 for rv in reg_values):
                continue
            # derived recomputation tolerance: value matches a derived within rounding
            if any(abs(v - float(d["value"])) <= 0.05 for d in bundle["derived"]):
                continue
            sev = "error" if ("." in tok["raw"] or tok["unit"]) else "warning"
            add("untraceable_number", sev, slot,
                "number %s in sentence '%s' matches no registry quantity" % (tok["raw"], sent[:90]),
                "remove the number, or add its material source to the materials and rebuild; numbers may only come from the registry")

    # ---- per-quantity cross-section agreement. A quantity only claims a
    # sentence that names its label; grouped quantities additionally need
    # their group cue, and the checked number is the first one after the
    # later of the label/group anchors. Shared topic words (e.g. a group
    # name appearing in an unrelated sentence) never claim a number.
    GROUP_CUES_A = {"treatment": ["干预组", "治疗组", "实验组", "观察组", "treatment", "intervention"],
                    "control": ["对照组", "常规组", "control", "placebo"],
                    "baseline": ["基线", "干预前", "baseline", "before"],
                    "followup": ["干预后", "随访后", "follow-up", "after"]}
    for q in reg.quantities:
        if q["kind"] in ("p", "n"):
            continue
        expect = adjudicated.get(q["id"], q["value"])
        label = q["label"]
        for slot, sent in sentences:
            if slot == "references":
                continue
            if label not in sent:
                continue
            anchor = sent.find(label)
            if q.get("group"):
                cues = [c for c in GROUP_CUES_A.get(q["group"], []) if c in sent.lower() or c in sent]
                if not cues:
                    continue
                gpos = max(sent.lower().find(c.lower()) if c.isascii() else sent.find(c) for c in cues)
                # the number must sit after the group cue that governs it:
                # use the last group-cue occurrence at or before the number
                anchor = max(anchor, gpos) if gpos <= anchor + len(label) + 30 else anchor
                tail = sent[gpos:]
                m = re.search(r"(\d+(?:\.\d+)?)", tail)
                if not m:
                    continue
                got = float(m.group(1))
                # if another group's cue sits between this cue and the
                # number, the number belongs to that group, not this one
                between = tail[:m.start()]
                others = [c for g, cs in GROUP_CUES_A.items() if g != q["group"] for c in cs]
                if any(c in between for c in others):
                    continue
            else:
                tail = sent[anchor:]
                m = re.search(r"(\d+(?:\.\d+)?)", tail)
                if not m:
                    continue
                got = float(m.group(1))
            if abs(got - float(expect)) < 1e-9:
                continue
            if any(abs(got - float(c["value"])) < 1e-9 for c in q["conflict_values"]):
                if "不一致" in sent or "disagreement" in sent.lower():
                    continue
                add("conflict_not_surfaced", "error", slot,
                    "%s reports conflicted value %s without a disagreement note" % (q["label"], fmt_value(got)),
                    "report both values with an explicit disagreement note, or adjudicate via fill.json adjudicate:%s" % q["id"])
                continue
            if any(abs(got - rv) < 1e-9 for rv in reg_values):
                continue
            add("numeric_mismatch", "error", slot,
                "%s: manuscript reports %s, registry value is %s (sentence: '%s')" % (
                    q["label"], fmt_value(got), fmt_value(expect), sent[:90]),
                "rebuild applies token-level substitution to the registry value; if the registry is wrong, correct the materials and rebuild")
    # conflict surfacing for sample-size-like quantities skipped above
    for q in reg.quantities:
        if not q["conflict_values"] or q["id"] in adjudicated:
            continue
        vals = [fmt_value(q["value"])] + [fmt_value(c["value"]) for c in q["conflict_values"]]
        mentioned = [v for v in vals if re.search(r"(?<![\d.])%s(?![\d.])" % re.escape(v), full)]
        if mentioned and len(mentioned) < len(vals):
            add("conflict_not_surfaced", "error", "structure",
                "%s: materials disagree (%s) but the manuscript reports only %s" % (q["label"], " vs ".join(vals), ", ".join(mentioned)),
                "report both values with an explicit disagreement note, or adjudicate via fill.json adjudicate:%s" % q["id"])
        elif mentioned and "不一致" not in full and "disagreement" not in full.lower():
            add("conflict_not_surfaced", "error", "structure",
                "%s: both conflicted values appear without a disagreement note" % q["label"],
                "add an explicit disagreement note, or adjudicate via fill.json adjudicate:%s" % q["id"])

    # ---- derived recomputation
    for d in bundle["derived"]:
        a = next((q for q in reg.quantities if q["id"] == d["inputs"][0]), None)
        b = next((q for q in reg.quantities if q["id"] == d["inputs"][1]), None)
        if a and b and float(b["value"]) != 0:
            recomputed = (float(a["value"]) - float(b["value"])) / float(b["value"]) * 100.0
            if abs(recomputed - float(d["value"])) > 0.05:
                add("derived_mismatch", "error", "results",
                    "derived %s declares %s but formula %s recomputes to %.2f" % (d["label"], fmt_value(d["value"]), d["formula"], recomputed),
                    "adopt the recomputed value; check the input quantities in the materials")

    # ---- outcome coverage incl. null results. Coverage is content-based:
    # a Results sentence must carry the atom's numbers together with its
    # content terms (label bigrams / content words). Counting whole CJK
    # runs as keywords can never cover a short outcome sentence
    # ('干预组住院率为8.2%。' yields a single run), so verbatim or
    # registry-equivalent reporting must be recognized by content, while
    # a genuinely dropped outcome still fails.
    results_text = sections.get("results", "")
    res_sents = split_sentences(results_text)
    GENERIC_TOKENS = {"comparison", "group", "groups", "value", "result",
                      "results", "difference", "between", "the", "was",
                      "were", "with", "from", "this", "that"}
    GROUP_BIGRAMS = {"干预", "预组", "对照", "照组", "实验", "验组", "观察",
                     "察组", "常规", "组间", "间比", "比较", "基线", "随访", "访后"}

    def _atom_numbers(text):
        t = re.sub(r"[（(][^）)]*\d{4}[)）]", " ", text)
        return [tok["value"] for tok in numbers_in(t)
                if not (1900 <= tok["value"] <= 2099 and tok["value"] == int(tok["value"]))]

    def _content_tokens(text):
        toks = _cjk_bigrams(text) - GROUP_BIGRAMS
        toks |= {w for w in re.findall(r"[A-Za-z]{4,}", text.lower())
                 if w not in GENERIC_TOKENS}
        return toks

    def _acceptable_values(n):
        # an adjudicated conflict legitimately replaces the value the
        # source sentence carried; coverage accepts the adjudicated value
        vals = {round(float(n), 4)}
        for q in reg.quantities:
            if q["id"] not in adjudicated:
                continue
            qvals = [q["value"]] + [c["value"] for c in q["conflict_values"]]
            if any(abs(float(v) - float(n)) < 1e-9 for v in qvals):
                vals.add(round(float(adjudicated[q["id"]]), 4))
        return vals

    def _covering_sentence(a):
        norm = re.sub(r"\s+", "", a["text"])
        for s in res_sents:
            if norm and norm in re.sub(r"\s+", "", s):
                return s
        nums = _atom_numbers(a["text"])
        toks = _content_tokens(a["text"])
        pm = P_RE.search(a["text"])
        for s in res_sents:
            snums = [t["value"] for t in numbers_in(s)]
            if nums and not all(
                    any(any(abs(av - sn) < 1e-9 for sn in snums)
                        for av in _acceptable_values(n))
                    for n in nums):
                continue
            if pm and not any(abs(float(pm.group(1)) - sn) < 1e-9 for sn in snums):
                continue
            if not nums and not pm:
                if len(toks & _content_tokens(s)) >= 2:
                    return s
                continue
            if toks and not (toks & _content_tokens(s)):
                continue
            return s
        return None

    DRAFT_MARKERS = ["草稿主张", "待核实", "无来源", "仅见于已有稿件",
                     "draft claim", "unverified", "no material source"]
    for a in bundle["outcomes"]:
        covering = _covering_sentence(a)
        if covering is None:
            add("outcome_not_reported", "error", "results",
                "outcome atom %s ('%s') has no corresponding Results sentence" % (a["id"], a["text"][:80]),
                "every outcome atom — including null results and draft claims — must be concluded in Results: registry-supported outcomes as findings, conflicts dual-reported, draft-only claims as unverified draft claims; restore the slot or add the sentence via fill.json slot:results")
        elif a.get("support") == "draft_claim" and not any(
                mk in covering.lower() for mk in DRAFT_MARKERS):
            add("draft_claim_unmarked", "error", "results",
                "draft-only outcome atom %s ('%s') is reported in Results without an unverified-claim disposition" % (a["id"], a["text"][:80]),
                "a claim that appears only in the existing draft must be reported as an unverified draft claim (草稿主张/待核实) with its missing source named, or backed by a material source; never print it as an established finding")

    # ---- derived claims: a reported relative change must agree with
    # recomputation, or be dual-reported with a disagreement note
    for q in reg.quantities:
        if q["kind"] != "derived_claim":
            continue
        if any(abs(float(q["value"]) - float(d["value"])) <= 0.05 for d in bundle["derived"]):
            continue
        mentioned = False
        noted = False
        for slot, sent in sentences:
            if slot == "references":
                continue
            if any(abs(t["value"] - float(q["value"])) < 1e-9 for t in numbers_in(sent)):
                mentioned = True
                if "不一致" in sent or "disagreement" in sent.lower() or "disagreeing" in sent.lower():
                    noted = True
        if mentioned and not noted:
            recomputed = fmt_value(bundle["derived"][0]["value"]) if bundle["derived"] else "n/a"
            add("conflict_not_surfaced", "error", "results",
                "derived claim %s (%s%%) disagrees with recomputation (%s%%) but is printed without a disagreement note" % (q["label"], fmt_value(q["value"]), recomputed),
                "dual-report the claimed and recomputed values with an explicit disagreement note, or correct the claim to the recomputed value")

    # ---- citations: resolution, support, contradiction, decoration
    cited_refs = set()
    for slot, sent in sentences:
        if slot == "references":
            continue
        for c in find_citations(sent, refs):
            if c["ref"] is None:
                add("unresolved_citation", "error", slot,
                    "citation %s in '%s' does not resolve to the provided reference list" % (c["raw"], sent[:90]),
                    "remove the citation or replace it with a provided reference that supports the sentence; never invent a reference")
                continue
            cited_refs.add(c["ref"])
            ref = next(r for r in refs if r["key"] == c["ref"])
            ev_text = (ref.get("note", "") + " " + ref.get("title", ""))
            ev_pol = polarity_of(ev_text)
            sent_pol = polarity_of(sent)
            # contradiction: polarity mismatch is checked regardless of any
            # number sitting in the sentence (no number exemption).
            if sent_pol == "positive" and ev_pol == "null":
                add("citation_support_contradicted", "error", slot,
                    "sentence claims a positive/significant finding but bound evidence for %s is null ('%s')" % (c["ref"], sent[:90]),
                    "replace the claim with the bound evidence wording (non-significance with its p-value) or remove the citation")
            elif sent_pol == "null" and ev_pol == "positive":
                add("citation_support_contradicted", "error", slot,
                    "sentence claims a null finding but bound evidence for %s is positive ('%s')" % (c["ref"], sent[:90]),
                    "replace the claim with the bound evidence wording or remove the citation")
            # decoration: generic filler or zero content overlap with bound
            # evidence/title. A stray number never exempts the citation:
            # exemption requires the number to appear in the evidence text.
            sent_low = sent.lower()
            decorative = any(p in sent for p in DECORATIVE_ZH) or any(p in sent_low for p in DECORATIVE_EN)
            ov = overlap(sent, ev_text)
            nums = [t["value"] for t in numbers_in(sent)]
            ev_nums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", ev_text)]
            number_supports = any(any(abs(n - e) < 1e-9 for e in ev_nums) for n in nums)
            if decorative and ov < 0.15:
                add("decorative_citation", "warning", slot,
                    "citation %s sits in a generic filler sentence with no content overlap ('%s')" % (c["ref"], sent[:90]),
                    "write a content-bearing claim the reference actually supports, or leave the reference uncited with the reason recorded")
            elif ov < 0.05 and not number_supports and sent_pol == "neutral":
                add("citation_support_weak", "warning", slot,
                    "citation %s sentence shares no content term with the bound evidence/title ('%s')" % (c["ref"], sent[:90]),
                    "read the source: keep, move, or remove the citation; cross-language support is judged by reading, not token overlap")

    ref_section = sections.get("references", "")
    for r in refs:
        if r["key"] in cited_refs:
            sn = r.get("surname", "")
            if sn and sn not in ref_section and r["key"] not in ref_section:
                add("citation_missing_from_list", "error", "references",
                    "cited reference %s has no entry in the reference list" % r["key"],
                    "rebuild regenerates the list from cited refs; check the slot:references override")
        if r.get("missing_fields"):
            add("reference_field_missing", "warning", "references",
                "reference %s lacks %s in the materials" % (r["key"], ", ".join(r["missing_fields"])),
                "leave the field missing and flagged; do not reconstruct bibliographic details")
    for m in re.finditer(r"\[@?([A-Za-z][A-Za-z0-9_:\-]*\d{4}[A-Za-z]?)\]", ref_section):
        if m.group(1) not in {r["key"] for r in refs}:
            add("phantom_reference_entry", "error", "references",
                "reference-list entry [%s] is not in the provided materials" % m.group(1),
                "delete the entry; the reference list may only contain provided references")

    # ---- language gates
    design = bundle["design"]
    for slot, sent in sentences:
        if slot == "references":
            continue
        low = sent.lower()
        if not design["causal_claims_allowed"]:
            hit = next((c for c in CAUSAL_ZH if c in sent), None) or next((c for c in CAUSAL_EN if c in low), None)
            if hit:
                add("causal_language", "warning", slot,
                    "causal wording '%s' under a %s design ('%s')" % (hit, design["type"], sent[:90]),
                    "rewrite associationally (was associated with / 与…相关）; rebuild softens known causal verbs automatically")
        abs_hit = next((c for c in ABSENCE_ZH if c in sent), None) or next((c for c in ABSENCE_EN if c in low), None)
        if abs_hit:
            pm = P_RE.search(sent)
            add("absence_overclaim", "warning", slot,
                "absence claim '%s' without equivalence evidence ('%s')" % (abs_hit, sent[:90]),
                "rewrite as non-significance with the p-value (未见显著差异）; 'no effect' requires an equivalence analysis")
        if ("显著" in sent or "significant" in low):
            pm = P_RE.search(sent)
            if pm and float(pm.group(1)) >= 0.05 and "未见显著" not in sent and "无显著" not in sent and "not significant" not in low and "no significant" not in low:
                add("significance_misreported", "error", slot,
                    "sentence claims significance with p = %s ('%s')" % (pm.group(1), sent[:90]),
                    "correct the wording to non-significance, or verify the p-value against the materials")
        if slot in ("discussion", "conclusion", "abstract", "results", "introduction"):
            cue = next((c for c in ASSERT_CUES if c in sent or c in low), None)
            if cue:
                anchored = bool(re.search(r"\d", sent)) or bool(find_citations(sent, refs))
                if not anchored:
                    add("unanchored_assertion", "warning", slot,
                        "property assertion '%s' carries no number or citation anchor ('%s')" % (cue, sent[:90]),
                        "anchor the assertion to a registry quantity or citation, or remove it; unsupported assertions are recorded, not silently kept")

    # ---- abstract elements + RQ
    abs_text = sections.get("abstract", "")
    if abs_text:
        if not re.search(r"\d", abs_text):
            add("abstract_no_quantities", "error", "abstract", "abstract reports no quantity",
                "the abstract must carry the primary result numbers, identical to Results")
        if lang == "zh":
            if "结论" not in abs_text and "表明" not in abs_text and "显示" not in abs_text:
                add("abstract_no_conclusion", "warning", "abstract", "abstract lacks a conclusion element",
                    "add a conclusion sentence at the strength the design earns")
        elif "conclusion" not in abs_text.lower():
            add("abstract_no_conclusion", "warning", "abstract", "abstract lacks a conclusion element",
                "add a conclusion sentence at the strength the design earns")
    if bundle["rq"]:
        rq_text = bundle["rq"][0]["text"]
        keys = [k for k in re.findall(r"[\u4e00-\u9fff]{2,}|[A-Za-z]{4,}", rq_text)][:5]
        intro = sections.get("introduction", "") + abs_text
        concl = sections.get("conclusion", "")
        if keys and not any(k in intro for k in keys):
            add("rq_not_stated", "warning", "introduction", "research-question keywords absent from abstract/introduction",
                "state the research question explicitly in the introduction")
        if keys and not any(k in concl for k in keys) and "研究问题" not in concl and "research question" not in concl.lower():
            add("rq_not_answered", "warning", "conclusion", "conclusion does not answer the research question",
                "answer the research question in the conclusion at earned strength")

    # ---- figures/tables
    for fig in bundle["figures"]:
        fid_zh = ("图" if fig["kind"] == "figure" else "表") + fig["id"].split()[-1]
        if fid_zh not in full and fig["id"] not in full:
            add("unmentioned_figure_table", "warning", "results",
                "%s is declared in the materials but never mentioned" % fig["id"],
                "mention the figure/table in Results, or record why it is dropped")
    for m in re.finditer(r"(?<![\u4e00-\u9fff])(图|表)\s*(\d+)|(?<![A-Za-z])(Figure|Table)\s+(\d+)", full):
        declared = {f["id"] for f in bundle["figures"]}
        kind_word = m.group(1) or m.group(3)
        num = m.group(2) or m.group(4)
        name = "%s %s" % ("Figure" if kind_word in ("图", "Figure") else "Table", num)
        if name not in declared:
            add("undeclared_figure_table", "error", "results",
                "text cites %s, which is not declared in the materials" % name,
                "remove the citation or supply the figure/table in the materials; undeclared items are never registered as real")

    # ---- captions: numbers must be supported by the figure's quantities
    for slot, sent in sentences:
        cm = re.match(r"^(图|表|Figure|Table)\s*(\d+)", sent)
        if not cm:
            continue
        name = "%s %s" % ("Figure" if cm.group(1) in ("图", "Figure") else "Table", cm.group(2))
        fig = next((f for f in bundle["figures"] if f["id"] == name), None)
        if fig is None:
            continue
        sup_vals = set()
        for sid in fig["supports"]:
            q = next((x for x in reg.quantities if x["id"] == sid), None)
            if q:
                sup_vals.add(round(float(adjudicated.get(sid, q["value"])), 4))
        for tok in numbers_in(sent):
            if tok["value"] == float(cm.group(2)):
                continue
            if any(abs(tok["value"] - sv) < 1e-9 for sv in sup_vals):
                continue
            if any(abs(tok["value"] - rv) < 1e-9 for rv in reg_values):
                add("caption_number_not_supported", "warning", slot,
                    "%s caption reports %s, a real quantity this figure does not support" % (name, tok["raw"]),
                    "move the number to the text, or correct the caption to a supported quantity")
            else:
                add("caption_number_mismatch", "error", slot,
                    "%s caption reports %s, which matches no registry quantity" % (name, tok["raw"]),
                    "correct the caption token to the supported registry value; assembly regenerates captions from supports")

    # ---- word limit + placeholders
    if bundle["word_limit"]:
        body = "\n".join(v for k, v in sections.items() if k != "references")
        count = len(re.findall(r"[A-Za-z]+", body)) + len(re.findall(r"[\u4e00-\u9fff]", body))
        if count > bundle["word_limit"]:
            add("word_limit", "warning", "structure",
                "manuscript is %d words/chars over the %d limit" % (count, bundle["word_limit"]),
                "cut interpretation before results; never cut numbers")
    placeholders = re.findall(r"\[AUTHOR:[^\]]*\]", md)
    for ph in placeholders:
        add("placeholder", "warning", "structure", "author input needed: %s" % ph,
            "author supplies this item (ethics/grant numbers, contributions); it is never invented by the skill")

    errors = [f for f in findings if f["severity"] == "error"]
    warnings = [f for f in findings if f["severity"] == "warning"]
    return {"findings": findings, "errors": len(errors), "warnings": len(warnings),
            "placeholders": len(placeholders), "cited_refs": sorted(cited_refs),
            "sections_present": order}
