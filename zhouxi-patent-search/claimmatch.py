#!/usr/bin/env python3
"""Claim-element decomposition and polarity-aware evidence matching.

Part of the claim-anchored patent search skill (zhouxi-patent-search).
Standard library only. Deterministic.

The unit of relevance here is not a keyword hit but a claim ELEMENT.
An independent claim is split into its elements (preamble, transitional
phrase, semicolon-separated elements, wherein clauses). Each element
carries bilingual keywords. A candidate record is then matched element
by element: for every element the matcher finds the strongest sentence
in the record's title / abstract / claims text, records its polarity
(present / negated / absent / cannot_judge), and quotes the sentence
as evidence. A record that mentions every element in passing but
negates a core one ("does not comprise a dry electrode") is concluded
differently from one that merely fails to mention it — that
distinction is invisible to keyword counting and is the point of this
module.

Matching discipline:
- English keywords match on word boundaries with an optional trailing
  plural 's' only. 'patch' does not fire inside 'dispatch', 'cell'
  does not fire inside 'cellular', 'rat' does not fire inside 'rates'.
  Naive substring hits are computed separately so a substring-only
  trap can be NAMED in the verdict reason.
- Chinese keywords match as substrings of length >= 2 (CJK has no word
  boundaries to anchor on), with negation cues that must be multi-
  character or directly adjacent: 非侵入式 (non-invasive) must not
  negate 心电, while 不含刚性外壳 must negate 刚性外壳.
- Negation is checked in both directions: pre-posed ("without a
  chatbot", "does not comprise X") and post-posed ("X was not used",
  "X is absent").
- Elements phrased negatively in the reference claim ("wherein the
  patch does not comprise a rigid housing") get expect='absent':
  a positive mention violates the element, a negated mention
  satisfies it, silence satisfies it weakly (absent-by-silence is
  reported as such, never upgraded to stated evidence).
"""

import re

from numparse import fold_text, mojibake_report

# ---------------------------------------------------------------------------
# Bilingual term map (reusable resource): English patent vocabulary ->
# Chinese equivalents. Used to expand auto-extracted claim keywords so
# a Chinese record can satisfy an English reference claim and vice
# versa. Deliberately small and domain-general; case-specific terms
# are added through the strategy override, not by editing this map.
# ---------------------------------------------------------------------------

TERM_MAP_EN_ZH = {
    "electrode": ["电极"],
    "electrodes": ["电极"],
    "substrate": ["基底", "衬底"],
    "flexible": ["柔性"],
    "rigid": ["刚性"],
    "housing": ["外壳", "壳体"],
    "circuit": ["电路"],
    "signal": ["信号"],
    "signals": ["信号"],
    "acquisition": ["采集"],
    "wireless": ["无线"],
    "transmission": ["传输"],
    "transmit": ["传输", "发送"],
    "patch": ["贴片"],
    "electrocardiogram": ["心电"],
    "ecg": ["心电"],
    "dry": ["干式", "干"],
    "wet": ["湿式", "湿"],
    "sensor": ["传感器"],
    "temperature": ["温度"],
    "module": ["模块"],
    "device": ["装置", "设备"],
    "method": ["方法"],
    "system": ["系统"],
    "battery": ["电池"],
    "cell": ["电池", "电芯"],
    "anode": ["负极"],
    "cathode": ["正极"],
    "membrane": ["膜"],
    "layer": ["层"],
    "coating": ["涂层"],
    "wearable": ["可穿戴"],
    "monitor": ["监测"],
    "monitoring": ["监测"],
    "connected": ["连接"],
    "disposed": ["设置"],
    "comprising": ["包括"],
    "configured": ["配置"],
    "adhesive": ["粘合", "胶"],
    "gel": ["凝胶"],
    "skin": ["皮肤"],
    "heart": ["心脏"],
    "rate": ["率"],
    "data": ["数据"],
    "processor": ["处理器"],
    "memory": ["存储器"],
    "display": ["显示"],
    "housing": ["外壳"],
    "enclosure": ["外壳", "封装"],
    "sealed": ["密封"],
    "waterproof": ["防水"],
    "stretchable": ["可拉伸"],
    "transparent": ["透明"],
    "conductive": ["导电"],
    "polymer": ["聚合物"],
    "silicone": ["硅胶"],
    "textile": ["纺织", "织物"],
    "garment": ["服装", "衣物"],
}

TERM_MAP_ZH_EN = {}
for _en, _zhs in TERM_MAP_EN_ZH.items():
    for _zh in _zhs:
        TERM_MAP_ZH_EN.setdefault(_zh, []).append(_en)

_EN_STOP = {
    "the", "a", "an", "and", "or", "of", "to", "in", "on", "for",
    "with", "wherein", "comprising", "comprises", "comprised",
    "including", "includes", "said", "at", "least", "one", "each",
    "first", "second", "third", "thereof", "thereto", "being",
    "is", "are", "was", "were", "be", "by", "from", "that", "which",
    "such", "into", "onto", "upon", "over", "under", "between",
    "through", "configured", "adapted", "arranged", "provided",
    "having", "has", "have", "does", "do", "not", "no",
}

# ---------------------------------------------------------------------------
# Sentence splitting (English + Chinese punctuation)
# ---------------------------------------------------------------------------

_SENT_SPLIT_RE = re.compile(r"(?<=[.!?。！？；;])\s+|\n+")


def split_sentences(text):
    if not text:
        return []
    parts = [p.strip() for p in _SENT_SPLIT_RE.split(str(text))]
    return [p for p in parts if p]


# ---------------------------------------------------------------------------
# Claim element splitting
# ---------------------------------------------------------------------------

_TRANSITION_RE = re.compile(
    r"\b(comprising|consisting of|including|characterized by)\b|包括|包含|其特征在于",
    re.IGNORECASE)
_NEGATIVE_CLAUSE_RE = re.compile(
    r"\bdoes not (comprise|include|contain|have)\b|\bwithout\b|"
    r"\bfree of\b|\bno\b[^.;]{0,40}\b(is|are) (provided|present)\b|"
    r"不包括|不含|未设置|无[^，。；]{1,12}(?:设置|配置)",
    re.IGNORECASE)


def _extract_keywords(element_text):
    """Auto-extract bilingual keywords for one element: English content
    words (stopwords dropped) expanded through the term map, plus CJK
    bigrams/trigrams from any Chinese in the element text."""
    keywords = []
    seen = set()

    def add(kw):
        kw = kw.strip().lower()
        if kw and kw not in seen:
            seen.add(kw)
            keywords.append(kw)

    for token in re.findall(r"[A-Za-z][A-Za-z\-]{2,}", element_text or ""):
        word = token.lower().strip("-")
        if word in _EN_STOP or len(word) < 3:
            continue
        add(word)
        for zh in TERM_MAP_EN_ZH.get(word, []):
            add(zh)
    cjk_runs = re.findall(r"[一-鿿]{2,}", element_text or "")
    for run in cjk_runs:
        # whole run if short, else bigrams + mapped English
        if len(run) <= 4:
            add(run)
        for i in range(len(run) - 1):
            add(run[i:i + 2])
        for zh, ens in TERM_MAP_ZH_EN.items():
            if zh in run:
                for en in ens:
                    add(en)
    return keywords


def split_claim_elements(claim_text):
    """Split an independent claim into elements.

    Returns list of dicts: id (E1..), text, keywords, expect
    ('present' normally; 'absent' for negatively-phrased elements),
    core (first two elements + negative elements default core; the
    strategy may override), source ('claim_text').
    """
    if not claim_text or not str(claim_text).strip():
        return []
    text = re.sub(r"\s+", " ", str(claim_text)).strip()
    m = _TRANSITION_RE.search(text)
    body = text[m.end():] if m else text
    body = body.strip(" :：")
    raw_parts = [p.strip(" .。") for p in re.split(r"[;；]", body)]
    raw_parts = [p for p in raw_parts if len(p) >= 4]
    if not raw_parts:
        raw_parts = [body]
    elements = []
    for i, part in enumerate(raw_parts, start=1):
        neg_match = _NEGATIVE_CLAUSE_RE.search(part)
        negative = bool(neg_match)
        # For a negatively-phrased element ("does not comprise a rigid
        # housing"), keywords come from the negated OBJECT only (text
        # after the cue). Taking the whole clause would make the
        # subject word ("patch") a keyword and every positive mention
        # of the subject would falsely violate the element.
        keyword_text = part[neg_match.end():] if negative else part
        elements.append({
            "id": f"E{i}",
            "text": part,
            "keywords": _extract_keywords(keyword_text),
            "expect": "absent" if negative else "present",
            "core": i <= 2 or negative,
            "source": "claim_text",
        })
    return elements


def elements_from_concepts(concepts):
    """Fallback when no reference claim text is provided: each concept
    block (name + bilingual keywords) becomes one element."""
    elements = []
    for i, concept in enumerate(concepts or [], start=1):
        keywords = []
        seen = set()
        for kw in concept.get("keywords") or []:
            kw = str(kw).strip().lower()
            if kw and kw not in seen:
                seen.add(kw)
                keywords.append(kw)
            for zh in TERM_MAP_EN_ZH.get(kw, []):
                if zh not in seen:
                    seen.add(zh)
                    keywords.append(zh)
            for en in TERM_MAP_ZH_EN.get(kw, []):
                if en not in seen:
                    seen.add(en)
                    keywords.append(en)
        elements.append({
            "id": f"E{i}",
            "text": concept.get("name") or f"concept {i}",
            "keywords": keywords,
            "expect": concept.get("expect", "present"),
            "core": bool(concept.get("core", i <= 2)),
            "source": "concept_block",
        })
    return elements


# ---------------------------------------------------------------------------
# Polarity-aware keyword matching
# ---------------------------------------------------------------------------

_NEG_PRE_EN = [
    re.compile(r"\bwithout\b[^.;]{0,30}$", re.I),
    re.compile(r"\bdoes not (comprise|include|contain|have|use)\b[^.;]{0,30}$", re.I),
    re.compile(r"\bdo not (comprise|include|contain|have|use)\b[^.;]{0,30}$", re.I),
    re.compile(r"\bfree of\b[^.;]{0,20}$", re.I),
    re.compile(r"\blacks?\b[^.;]{0,20}$", re.I),
    re.compile(r"\bno\b[^.;]{0,20}$", re.I),
    re.compile(r"\bnot\b[^.;]{0,20}$", re.I),
    re.compile(r"\babsent\b[^.;]{0,10}$", re.I),
]
_NEG_POST_EN = [
    re.compile(r"^[^.;]{0,20}\b(was|were|is|are) not\b", re.I),
    re.compile(r"^[^.;]{0,20}\bnot (used|provided|present|included|required)\b", re.I),
    re.compile(r"^[^.;]{0,15}\bis absent\b", re.I),
]
# Chinese negation cues must be multi-character or the single char 无
# directly governing the keyword. Bare 非/不 are excluded on purpose:
# 非侵入式 / 不锈钢 are lexicalized positives, not negations.
_NEG_ZH_CUES = ["不包括", "不含", "未设置", "未采用", "未配置", "没有",
                "缺少", "不存在", "未使用", "无"]
_NEG_ZH_POST = ["不存在", "未采用", "未设置", "未使用", "缺失"]


def _en_keyword_pattern(keyword):
    """Word-boundary pattern with optional trailing plural 's' only.
    Multiword keywords allow flexible whitespace/hyphens."""
    parts = [re.escape(p) for p in keyword.split()]
    body = r"[\s\-]+".join(parts)
    return re.compile(r"\b" + body + r"s?\b", re.IGNORECASE)


def _find_keyword(sentence, keyword):
    """Locate keyword in sentence. Returns (start, end) or None.
    English: word-boundary. CJK (>=2 chars): substring. Single CJK
    char keywords (e.g. 干) require a following CJK char boundary
    context: match only inside a 2+ char run containing it as first
    char of a known compound handled by longer keywords first — a
    bare single-char keyword matches only when adjacent to another
    keyword character sequence; to stay safe it matches as substring
    but is only used when no longer keyword matched (caller order)."""
    if re.search(r"[一-鿿]", keyword):
        idx = sentence.find(keyword)
        if idx < 0:
            return None
        return (idx, idx + len(keyword))
    m = _en_keyword_pattern(keyword).search(sentence)
    if m:
        return (m.start(), m.end())
    return None


def _is_negated(sentence, start, end):
    before = sentence[max(0, start - 60):start]
    after = sentence[end:end + 40]
    for pat in _NEG_PRE_EN:
        if pat.search(before):
            return True
    for pat in _NEG_POST_EN:
        if pat.search(after):
            return True
    # Chinese: cue within 8 chars before, or post cue within 8 after
    window_before = sentence[max(0, start - 8):start]
    for cue in _NEG_ZH_CUES:
        if cue in window_before:
            # single-char 无 must directly precede (distance <= 2)
            if cue == "无":
                idx = window_before.rfind("无")
                if len(window_before) - idx <= 3:
                    return True
                continue
            return True
    window_after = sentence[end:end + 8]
    for cue in _NEG_ZH_POST:
        if cue in window_after:
            return True
    return False


def naive_substring_hit(text, keyword):
    """What a naive substring search would claim. Used only to NAME
    substring-only traps in verdict reasons."""
    if not text or not keyword:
        return False
    return keyword.lower() in str(text).lower()


# ---------------------------------------------------------------------------
# Element matching against a record
# ---------------------------------------------------------------------------

FIELD_STRENGTH = {"claims": 1.0, "abstract": 0.85, "title": 0.6,
                  "ocr_text": 0.7}


def match_element(element, record, ocr_uncertain=False):
    """Match one element against a record's text fields.

    Returns dict(element_id, polarity, satisfied, strength, quote,
    field, keyword, naive_only). Polarity is from the RECORD's point
    of view: present / negated / absent / cannot_judge. `satisfied`
    folds in the element's expectation: for expect='absent' elements,
    a negated mention satisfies and a positive mention violates.
    OCR-uncertain records: text after the uncertain boundary is not
    passed in by the caller; matches from ocr_text are capped and
    flagged via field name.
    """
    keywords = sorted(element.get("keywords") or [],
                      key=lambda k: -len(k))
    fields = []
    for fname in ("claims", "abstract", "title", "ocr_text"):
        value = record.get(fname) or record.get(
            {"claims": "claims_excerpt"}.get(fname, fname))
        if value:
            fields.append((fname, str(value)))
    if not fields:
        return {"element_id": element["id"], "polarity": "cannot_judge",
                "satisfied": None, "strength": 0.0, "quote": None,
                "field": None, "keyword": None, "naive_only": False,
                "reason": "no_text_fields_in_record"}

    best_present = None
    best_negated = None
    naive_only = False
    for fname, ftext in fields:
        for sentence in split_sentences(ftext):
            for kw in keywords:
                loc = _find_keyword(sentence, kw)
                if loc is None:
                    if naive_substring_hit(sentence, kw):
                        naive_only = True
                    continue
                negated = _is_negated(sentence, loc[0], loc[1])
                strength = FIELD_STRENGTH.get(fname, 0.5)
                hit = {"field": fname, "keyword": kw,
                       "quote": sentence[:300], "strength": strength}
                if negated:
                    if best_negated is None or strength > best_negated["strength"]:
                        best_negated = hit
                else:
                    if best_present is None or strength > best_present["strength"]:
                        best_present = hit
                break  # one keyword per sentence is enough evidence

    expect = element.get("expect", "present")
    if best_present is not None:
        polarity = "present"
        chosen = best_present
        satisfied = expect == "present"
    elif best_negated is not None:
        polarity = "negated"
        chosen = best_negated
        satisfied = expect == "absent"
    else:
        polarity = "absent"
        chosen = None
        satisfied = True if expect == "absent" else False
    out = {"element_id": element["id"], "polarity": polarity,
           "satisfied": satisfied,
           "strength": chosen["strength"] if chosen else 0.0,
           "quote": chosen["quote"] if chosen else None,
           "field": chosen["field"] if chosen else None,
           "keyword": chosen["keyword"] if chosen else None,
           "naive_only": naive_only and polarity == "absent"}
    if expect == "absent" and polarity == "absent":
        out["reason"] = "satisfied_by_silence_no_positive_mention"
    if ocr_uncertain and out["field"] == "ocr_text":
        out["reason"] = "ocr_boundary_uncertain_evidence_capped"
    return out


def build_card(record, elements, ocr_uncertain=False):
    """Element-evidence card for one record: per-element matches,
    weighted coverage, negated-core flag, completeness, damage flags."""
    matches = [match_element(el, record, ocr_uncertain=ocr_uncertain)
               for el in elements]
    total_w = 0.0
    sat_w = 0.0
    negated_core = []
    absent_core = []
    for el, m in zip(elements, matches):
        w = 2.0 if el.get("core") else 1.0
        total_w += w
        if m["satisfied"]:
            sat_w += w * (m["strength"] if m["polarity"] != "absent"
                          else 0.5)
        if el.get("core") and not m["satisfied"]:
            if m["polarity"] in ("negated", "present"):
                negated_core.append(el["id"])
            elif m["polarity"] == "absent":
                absent_core.append(el["id"])
    coverage = round(sat_w / total_w, 4) if total_w else 0.0

    texts = " ".join(str(record.get(f) or "") for f in
                     ("title", "abstract", "claims", "claims_excerpt",
                      "ocr_text"))
    damage = mojibake_report(texts)
    has_abstract = bool(record.get("abstract"))
    has_claims = bool(record.get("claims") or record.get("claims_excerpt")
                      or record.get("claim_versions"))
    completeness = round(
        (0.4 if has_claims else 0.0) + (0.4 if has_abstract else 0.0)
        + (0.2 if record.get("title") else 0.0), 4)
    return {
        "record_id": record.get("record_id"),
        "elements": matches,
        "coverage": coverage,
        "negated_core_elements": negated_core,
        "absent_core_elements": absent_core,
        "evidence_completeness": completeness,
        "encoding_damaged": damage["damaged"],
        "encoding_damage": damage,
        "ocr_boundary_uncertain": bool(ocr_uncertain),
        "naive_only_elements": [m["element_id"] for m in matches
                                if m["naive_only"]],
    }


# ---------------------------------------------------------------------------
# Claim-version comparison
# ---------------------------------------------------------------------------

def compare_claim_versions(versions):
    """Diff claim versions (e.g. as-published vs amended). Each version:
    {label, locator, claim_text} or {label, locator, elements:[...]}.
    Returns per-version element ids + added/removed element texts
    between consecutive versions, matched by keyword overlap so a
    reworded element is 'changed', not 'removed+added'."""
    parsed = []
    for v in versions or []:
        if v.get("elements"):
            els = [{"id": e.get("id") or f"E{i+1}",
                    "text": e.get("text", ""),
                    "keywords": e.get("keywords") or _extract_keywords(e.get("text", ""))}
                   for i, e in enumerate(v["elements"])]
        else:
            els = split_claim_elements(v.get("claim_text", ""))
        parsed.append({"label": v.get("label"),
                       "locator": v.get("locator"),
                       "elements": els})
    diffs = []
    for prev, cur in zip(parsed, parsed[1:]):
        prev_kw = [set(e["keywords"]) for e in prev["elements"]]
        added, removed, changed = [], [], []
        matched_prev = set()
        for e in cur["elements"]:
            kw = set(e["keywords"])
            best, best_j = None, 0.0
            for i, pk in enumerate(prev_kw):
                if not kw or not pk:
                    continue
                j = len(kw & pk) / len(kw | pk)
                if j > best_j:
                    best, best_j = i, j
            if best is None or best_j < 0.5:
                added.append(e["text"])
            else:
                matched_prev.add(best)
                if best_j < 0.85:
                    changed.append({"from": prev["elements"][best]["text"],
                                    "to": e["text"],
                                    "keyword_overlap": round(best_j, 3)})
        for i, e in enumerate(prev["elements"]):
            if i not in matched_prev:
                removed.append(e["text"])
        diffs.append({"from_label": prev["label"],
                      "to_label": cur["label"],
                      "added_elements": added,
                      "removed_elements": removed,
                      "changed_elements": changed})
    return {"versions": [{"label": p["label"], "locator": p["locator"],
                          "element_count": len(p["elements"]),
                          "elements": [e["text"] for e in p["elements"]]}
                         for p in parsed],
            "diffs": diffs}
