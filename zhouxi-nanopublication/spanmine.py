#!/usr/bin/env python3
"""spanmine.py — evidence-span-first assertion mining (stdlib only).

Unlike a validate-only serializer, this module performs the core
extraction work itself:

1. Sentence segmentation (EN + ZH, abbreviation-guarded).
2. Claim-bearing candidate scoring with a bilingual cue lexicon
   (result verbs, comparisons, significance, numbers with units,
   association / causal language, explicit unknowns).
3. Polarity analysis: pre- and post-posed negation ("did not
   significantly improve", "was not significant", "未显著提高")
   flips polarity; "not significant" is preserved as a hedge and
   never rewritten as "no effect".
4. Hedge / strength analysis: hedged evidence yields hedged
   assertions; association cues map to `associated_with` and are
   never upgraded to `causes`.
5. Rule-based subject-predicate-object generation from verb
   frames (EN + ZH). Subjects/objects are checked with
   word-boundary (EN) / longest-phrase (ZH) matching so a term
   that merely appears as a substring of another word does not
   count as grounded in the evidence.
6. Compound splitting: a sentence carrying two verb-frame
   findings joined by a conjunction is split into two candidates.
7. Evidence binding: the minimal clause containing the cue (plus
   an adjacent numeric clause when present) becomes the quote,
   with paragraph / sentence / char-offset locators, or the
   source's own paragraph IDs when present (JATS-style).
8. Provenance annotation: paper year vs cited-work years are
   kept apart ("Smith et al. (2021) reported..." is a citation
   claim attributed to the cited work, never to this paper).
9. Encoding-damage detection: UTF-8 mojibake segments are
   flagged; claims mined from them are concluded as excluded
   unless an agent confirms them in the review flat file.

Every candidate leaves this module with a concluded verdict:
publishable / excluded_unsupported / excluded_encoding_damaged /
merged_duplicate. There is no pending bucket.
"""
import re

# ---------------------------------------------------------------- lexicon
RESULT_VERBS_EN = {
    "increased": "increases", "increase": "increases", "increases": "increases",
    "raised": "increases", "elevated": "increases",
    "decreased": "decreases", "decrease": "decreases", "decreases": "decreases",
    "reduced": "decreases", "reduce": "decreases", "lowered": "decreases",
    "improved": "improves", "improve": "improves", "improves": "improves",
    "enhanced": "improves", "outperformed": "outperforms",
    "outperforms": "outperforms", "exceeded": "outperforms",
    "inhibited": "inhibits", "inhibits": "inhibits", "inhibit": "inhibits",
    "suppressed": "inhibits", "suppress": "inhibits",
    "activated": "activates", "activates": "activates", "activate": "activates",
    "caused": "causes", "causes": "causes", "led to": "causes",
    "resulted in": "causes", "showed": "shows", "found": "shows",
    "observed": "shows", "measured": "measures", "measures": "measures",
    "bound": "binds", "binds": "binds", "treated": "treats",
}
RESULT_VERBS_ZH = {
    "提高": "improves", "提升": "improves", "改善": "improves",
    "降低": "decreases", "减少": "decreases", "下降": "decreases",
    "增加": "increases", "上升": "increases", "抑制": "inhibits",
    "激活": "activates", "导致": "causes", "优于": "outperforms",
    "超过": "outperforms", "表明": "shows", "发现": "shows",
}
ASSOC_EN = ["associated with", "correlated with", "association between",
            "correlation between", "linked to"]
ASSOC_ZH = ["相关", "关联"]
HEDGE_EN = ["may", "might", "suggests", "suggested", "suggest", "appears",
            "possibly", "could", "likely", "tend to", "tends to"]
HEDGE_ZH = ["可能", "提示", "似乎", "倾向于", "或可"]
NEG_EN = [r"\bdid not\b", r"\bdoes not\b", r"\bdo not\b", r"\bwas not\b",
          r"\bwere not\b", r"\bnot significant", r"\bno significant\b",
          r"\bfailed to\b", r"\bno effect\b", r"\bnot observed\b",
          r"\bwithout\b"]
NEG_ZH = ["未显著", "无显著", "没有显著", "未观察到", "未发现", "不显著",
          "未提高", "未降低", "无明显"]
UNKNOWN_CUES = ["remains unknown", "remain unknown", "remains unclear",
                "not yet known", "尚不清楚", "仍不清楚", "尚待", "未知"]
NUMERIC_RE = re.compile(
    r"(\d+(?:\.\d+)?\s*(?:%|mg|kg|g|ml|l|mm|cm|m|nm|µm|um|°c|k|h|min|s|"
    r"fold|times|倍|个百分点|个|例|天|小时|分钟|秒)|p\s*[<=>]\s*0?\.\d+|"
    r"95%\s*ci|confidence interval)", re.I)
SIG_RE = re.compile(r"(p\s*[<=>]\s*0?\.\d+|significant|显著)", re.I)
CITED_RE = re.compile(
    r"([A-Z][A-Za-z\-]+(?:\s+et al\.?)?)\s*\((\d{4})\)\s*"
    r"(reported|found|showed|observed|demonstrated)")
CITED_ZH_RE = re.compile(r"([一-鿿]{2,4}(?:等)?)\s*[（(](\d{4})[)）]\s*(报道|发现|表明|指出)")
MOJIBAKE_RE = re.compile(
    r"(Ã[\x80-\xbf]|â€|�|æ[^\s]{0,2}ç|ï¼|ã€|Â[\x80-\xbf])")
ABBREV = ["et al.", "e.g.", "i.e.", "fig.", "dr.", "mr.", "vs.", "approx.",
          "no.", "st.", "u.s.", "u.k."]
PAGE_RE = re.compile(r"\[\[\s*page\s+(\d+)\s*\]\]|^---\s*page\s+(\d+)", re.I | re.M)
PARA_ID_RE = re.compile(r'id\s*=\s*"(p-[\w\-]+)"|<(p-[\w\-]+)>')


def split_sentences(paragraph):
    text = paragraph.strip()
    for ab in ABBREV:
        text = text.replace(ab, ab.replace(".", "\x00"))
        text = text.replace(ab.capitalize(), ab.capitalize().replace(".", "\x00"))
    parts = re.split(r"(?<=[。！？.!?])\s+", text)
    out = []
    for p in parts:
        p = p.replace("\x00", ".").strip()
        if len(p) >= 8:
            out.append(p)
    return out


def split_paragraphs(text):
    paras, offset = [], 0
    for chunk in re.split(r"\n\s*\n", text):
        idx = text.find(chunk, offset)
        if chunk.strip():
            paras.append({"text": chunk.strip(), "char_start": max(idx, 0)})
        offset = max(idx, 0) + len(chunk)
    return paras


def boundary_contains(needle, haystack):
    """Whole-term containment: EN word boundaries, ZH phrase match.

    Substring traps (needle 'cell' inside 'cellular', needle 'rat'
    inside 'rates') must NOT count as grounding.
    """
    needle = needle.strip()
    if not needle:
        return False
    if re.search(r"[A-Za-z]", needle):
        pat = r"(?<![A-Za-z0-9\-])" + re.escape(needle) + r"(?![A-Za-z0-9\-])"
        return re.search(pat, haystack, re.I) is not None
    return needle in haystack


def has_negation(sentence):
    low = sentence.lower()
    for pat in NEG_EN:
        if re.search(pat, low):
            return True
    return any(n in sentence for n in NEG_ZH)


def is_not_significant(sentence):
    low = sentence.lower()
    return ("not significant" in low or "no significant" in low
            or "不显著" in sentence or "未显著" in sentence
            or "无显著" in sentence or "没有显著" in sentence)


def hedge_of(sentence):
    low = sentence.lower()
    for h in HEDGE_EN:
        if re.search(r"(?<![a-z])" + re.escape(h) + r"(?![a-z])", low):
            return h
    for h in HEDGE_ZH:
        if h in sentence:
            return h
    return None


def mojibake_hits(text):
    return len(MOJIBAKE_RE.findall(text))


def find_verb_frame(sentence):
    """Return (predicate, verb_surface, verb_start, verb_end) or None.

    The earliest verb frame in the sentence wins, so an
    association phrase in a later clause never steals the frame
    from an earlier result verb (and vice versa)."""
    low = sentence.lower()
    matches = []
    for phrase in ASSOC_EN:
        i = low.find(phrase)
        if i >= 0:
            matches.append((i, "associated_with", phrase, i + len(phrase)))
    for phrase in ASSOC_ZH:
        i = sentence.find(phrase)
        if i >= 0:
            matches.append((i, "associated_with", phrase, i + len(phrase)))
    for verb in RESULT_VERBS_EN:
        m = re.search(r"(?<![a-z])" + re.escape(verb) + r"(?![a-z])", low)
        if m:
            matches.append((m.start(), RESULT_VERBS_EN[verb], verb, m.end()))
    for verb in RESULT_VERBS_ZH:
        i = sentence.find(verb)
        if i >= 0:
            matches.append((i, RESULT_VERBS_ZH[verb], verb, i + len(verb)))
    if not matches:
        return None
    start, pred, verb, end = min(matches, key=lambda t: t[0])
    return (pred, verb, start, end)


def clean_np(text):
    text = re.sub(r"^(the|a|an|our|this|these|those)\s+", "", text.strip(), flags=re.I)
    text = re.sub(r"^(in|on|at|under|with|after|before|during|for)\s+[^,;，；]+[,;，；]\s*",
                  "", text, flags=re.I)
    text = re.sub(r"^(however|moreover|in addition|notably|interestingly|"
                  r"in contrast|overall|together|此外|然而|值得注意的是)[,，]?\s*",
                  "", text, flags=re.I)
    text = re.split(r"[,;，；]", text)[-1].strip() if re.search(r"[,，]", text) else re.split(r"[;；]", text)[0].strip()
    # strip trailing auxiliaries/modals/negation adverbs from subjects
    for _ in range(5):
        new = re.sub(r"\s+(was|were|is|are|may|might|could|did|does|do|"
                     r"significantly|markedly|not|no)$", "", text, flags=re.I)
        new = re.sub(r"(未显著|未|不显著)$", "", new)
        if new == text:
            break
        text = new
    text = re.sub(r"^(that|which)\s+", "", text, flags=re.I)
    text = re.sub(r"\s+", " ", text)
    return text[:80].strip(" .。\"'")


def object_np(sentence, verb_end):
    rest = sentence[verb_end:].strip()
    rest = re.sub(r"^(the|a|an)\s+", "", rest, flags=re.I)
    rest = re.sub(r"^了\s*", "", rest)
    rest = re.split(r"\s+(by|from|to|in|on|at|under|with|compared|versus|vs\.?|"
                    r"relative|after|before|during)\s+", rest, flags=re.I)[0]
    rest = re.split(r"[,;，；。]", rest)[0]
    rest = re.sub(r"\s+(significantly|markedly|substantially|slightly)$", "", rest, flags=re.I)
    return clean_np(rest)


def minimal_quote(sentence, verb_start, verb_end):
    """Smallest clause containing the cue; keep an adjacent numeric
    clause when the cue clause alone carries no number."""
    clauses = re.split(r"(?<=[,;，；])\s*", sentence)
    if len(clauses) <= 1:
        return sentence.strip()
    pos, chosen = 0, None
    for c in clauses:
        if pos <= verb_start < pos + len(c) + 1:
            chosen = c
            break
        pos += len(c) + 1
    if chosen is None:
        return sentence.strip()
    quote = chosen.strip(" ,;，；")
    if not NUMERIC_RE.search(quote):
        for c in clauses:
            if NUMERIC_RE.search(c) and c.strip(" ,;，；") != quote:
                quote = (quote + ", " + c.strip(" ,;，；")) if sentence.find(quote) < sentence.find(c) else (c.strip(" ,;，；") + ", " + quote)
                break
    return quote if len(quote) >= 12 else sentence.strip()


def candidate_score(sentence):
    score, cues = 0, []
    frame = find_verb_frame(sentence)
    if frame:
        score += 3
        cues.append("verb_frame:" + frame[1])
    if NUMERIC_RE.search(sentence):
        score += 2
        cues.append("numeric")
    if SIG_RE.search(sentence):
        score += 2
        cues.append("significance")
    if re.search(r"\b(higher|lower|greater|less|more|fewer)\b[^.]{0,40}\bthan\b",
                 sentence, re.I) or "高于" in sentence or "低于" in sentence:
        score += 2
        cues.append("comparison")
    if any(u in sentence.lower() or u in sentence for u in UNKNOWN_CUES):
        score += 3
        cues.append("explicit_unknown")
    if CITED_RE.search(sentence) or CITED_ZH_RE.search(sentence):
        score += 2
        cues.append("cited_work")
    return score, cues, frame


def split_compound(sentence):
    """Split 'X improved Y and reduced Z' style compounds at the
    conjunction when both sides carry a verb frame. Returns
    (assertion_basis, source_span) pairs: the basis may carry the
    carried-over subject for readability, but the evidence quote
    is always taken from the verbatim source span."""
    parts = re.split(r"\s+(?:and|while|whereas|but)\s+|；|;|，同时|同时", sentence)
    if len(parts) < 2:
        return [(sentence, sentence)]
    frames = [find_verb_frame(p) for p in parts]
    if sum(1 for f in frames if f) >= 2:
        out = []
        first_subject = None
        for i, p in enumerate(parts):
            p = p.strip(" .。")
            if i == 0:
                f0 = frames[0]
                if f0:
                    first_subject = clean_np(p[:f0[2]])
                out.append((p, p))
            else:
                if frames[i] and first_subject and frames[i][2] <= 2:
                    out.append((first_subject + " " + p, p))
                else:
                    out.append((p, p))
        return [(a, s) for a, s in out if len(a) >= 8]
    return [(sentence, sentence)]


def mine_source(source_id, text):
    """Mine concluded assertion candidates from one source text."""
    paras = split_paragraphs(text)
    candidates = []
    page = None
    for pi, para in enumerate(paras, 1):
        pm = PAGE_RE.search(para["text"])
        if pm:
            page = pm.group(1) or pm.group(2)
        pid_m = PARA_ID_RE.search(para["text"])
        para_id = (pid_m.group(1) or pid_m.group(2)) if pid_m else "para-%03d" % pi
        damaged = mojibake_hits(para["text"]) >= 2
        for si, sent in enumerate(split_sentences(para["text"]), 1):
            for sub, span in split_compound(sent):
                score, cues, frame = candidate_score(sub)
                if score < 3:
                    continue
                cand = build_candidate(source_id, sub, sent, para_id, si,
                                       para, page, damaged, cues, frame,
                                       source_span=span)
                candidates.append(cand)
    return candidates


def build_candidate(source_id, sub, full_sent, para_id, si, para, page,
                    damaged, cues, frame, source_span=None):
    span = source_span or sub
    # polarity/hedge are judged on the evidence clause carrying the
    # verb frame, not on neighbouring clauses of the same sentence
    _sf = find_verb_frame(span)
    _basis = minimal_quote(span, _sf[2], _sf[3]) if _sf else sub
    neg = has_negation(_basis)
    not_sig = is_not_significant(_basis)
    hedge = hedge_of(_basis) or hedge_of(sub)
    cited = CITED_RE.search(sub) or CITED_ZH_RE.search(sub)
    attribution = "this_paper"
    cited_year, cited_author = None, None
    if cited:
        attribution = "cited_work"
        cited_author = cited.group(1)
        cited_year = int(cited.group(2))
    unknown = any(u in sub.lower() or u in sub for u in UNKNOWN_CUES)
    if unknown and not frame:
        predicate, subject, obj = "shows", clean_np(re.split(
            r"remains|尚|仍", sub)[0]) or "the mechanism", "unknown"
        verb_start, verb_end = 0, 0
        triple_status = "explicit_unknown"
    elif frame:
        predicate, verb, verb_start, verb_end = frame
        subject = clean_np(sub[:verb_start])
        if cited:
            inner = sub[cited.end():]
            inner_frame = find_verb_frame(inner)
            if inner_frame:
                subject = clean_np(inner[:inner_frame[2]])
                predicate = inner_frame[0]
        obj = object_np(sub, verb_end)
        if not obj and subject:
            # intransitive improvement ("湿度稳定性未显著改善"): the
            # metric itself is the object; recorded honestly
            obj = subject
        triple_status = "parsed" if subject and obj else "partial"
        if predicate == "causes" and hedge:
            predicate = "associated_with"
    else:
        predicate, subject, obj = None, None, None
        verb_start, verb_end = 0, 0
        triple_status = "unparsed"
    if neg and predicate in ("improves", "increases", "decreases", "outperforms"):
        polarity = "negative"
    elif neg:
        polarity = "negative"
    else:
        polarity = "positive"
    span_frame = find_verb_frame(span)
    quote = minimal_quote(span, span_frame[2], span_frame[3]) if span_frame else span.strip()
    if quote not in full_sent:
        quote = span.strip()
    numeric = NUMERIC_RE.search(sub)
    qualifiers = {}
    if numeric:
        qualifiers["value"] = numeric.group(0)
    if hedge:
        qualifiers["hedge"] = hedge
    if not_sig:
        qualifiers["significance"] = "not significant (preserved; not 'no effect')"
    if neg:
        qualifiers["polarity"] = "negative"
    if cited_year:
        qualifiers["cited_year"] = cited_year
        qualifiers["cited_author"] = cited_author
    assertion = sub.strip()
    if not assertion.endswith((".", "。")):
        assertion += "."
    if attribution == "cited_work" and not assertion.lower().startswith("cited"):
        assertion = "Cited work (%s, %s): %s" % (cited_author, cited_year, assertion)
    # grounding: subject/object must appear as whole terms in evidence
    grounded = {}
    for role, term in (("subject", subject), ("object", obj)):
        if term:
            grounded[role] = ("source" if boundary_contains(term, sub)
                              else "ungrounded")
    verdict, reason = "publishable", "evidence-bound atomic assertion"
    if damaged:
        verdict, reason = ("excluded_encoding_damaged",
                           "paragraph shows UTF-8 mojibake damage; excluded "
                           "unless confirmed in review_flat.json")
    elif triple_status == "unparsed":
        verdict, reason = ("excluded_unsupported",
                           "no verb frame could be parsed; agent may supply "
                           "a triple in review_flat.json to revive")
    elif subject and grounded.get("subject") == "ungrounded":
        verdict, reason = ("excluded_unsupported",
                           "subject term not found as a whole term in its "
                           "evidence span (subject-confusion guard)")
    confidence = "high" if (numeric and not hedge and not damaged) else (
        "low" if (unknown or damaged or attribution == "cited_work") else "medium")
    char_off = para["char_start"] + max(para["text"].find(sub[:24]), 0)
    locator = para_id + "/s%02d" % si
    if page:
        locator = "page-%s/%s" % (page, locator)
    return {
        "source_id": source_id,
        "assertion_text": assertion,
        "subject": subject, "predicate": predicate, "object": obj,
        "triple_status": triple_status,
        "polarity": polarity, "hedge": hedge,
        "attribution": attribution,
        "qualifiers": qualifiers, "grounding": grounded,
        "evidence": [{"source_id": source_id, "locator": locator,
                      "quote": quote, "evidence_type": "direct",
                      "char_offset": char_off}],
        "confidence": {"level": confidence,
                       "basis": "cues=" + ",".join(cues) + "; strength per source wording"},
        "cues": cues,
        "verdict": verdict, "verdict_reason": reason,
        "encoding_damaged": damaged,
    }
