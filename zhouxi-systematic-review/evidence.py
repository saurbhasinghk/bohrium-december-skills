"""evidence.py — extraction, points-rubric appraisal, SWiM synthesis.

Three deliberate method choices, distinct from a RoB-domain /
pooling-gate design:

  * Extraction is performed by the script from the record material
    (design, setting, exposure, comparator, outcome, effect text,
    direction, sample size), every value carrying the sentence it
    came from. "not_reported" is an explicit value; a blank is a
    defect the self-check flags.
  * Quality appraisal is a POINTS RUBRIC: 8 items scored 0/1/2 from
    observable evidence signals, summed to a tier (A >= 12,
    B 8-11, C < 8). Every item score cites its anchor sentence or
    records not_reported -> 0. The tier then weights the synthesis.
  * Synthesis follows SWiM (Synthesis Without Meta-analysis):
    studies are grouped by outcome, effect directions are tallied
    BY TIER (descriptive direction harvest — significance
    vote-counting is prohibited and never emitted), conflicts get
    an explicit matrix, and certainty per outcome is graded from
    tier mix + consistency + volume with named reasons. No pooled
    number is produced from text-mined effects; magnitudes are
    quoted as reported, with anchors.

Seed-recall audit: records the case/task names as known-relevant
(or the agent marks via the flat file) must survive dedup + pass 1;
if a seed dies, the audit names the rule that killed it — that is
the search/criteria quality test. Concept-block coverage checks
that every PEO block retrieves at least one included study.
"""
import re

from eligibility import find_hits, detect_design, _sentence_at, OUTCOME_CONCEPTS

NOT_REPORTED = "not_reported"

# ---------------------------------------------------------------- extraction

_SAMPLE_PATTERNS = [
    re.compile(r"\bn\s*=\s*(\d[\d,]*)", re.I),
    re.compile(r"(\d[\d,]*)\s+(sites|stations|plots|households|participants|"
               r"residents|neighbourhoods|neighborhoods|blocks|sensors|"
               r"children|patients|people|adults|students|subjects|"
               r"roofs|buildings|trees|streets|visitors|homes|dwellings)", re.I),
    re.compile(r"(\d[\d,]*)\s*(?:个|名|处)?\s*(样点|站点|监测站|住户|参与者|街区|传感器|儿童|患者|学生|屋顶|建筑|树木|街道|访客|游客)"),
    re.compile(r"(?:sample of|样本量为?|共)\s*(\d[\d,]*)", re.I),
]

# Tempered char class: any char except a sentence-ending '.'/'。',
# but a '.' followed by a digit (decimal point) is allowed through.
_C = r"(?:[^.。]|\.(?=\d))"
_EFFECT_PATTERNS = [
    re.compile(_C + r"{0,80}?\d+(?:\.\d+)?\s*(?:°\s*C|℃|degrees?)" + _C + r"{0,60}", re.I),
    re.compile(_C + r"{0,80}?\d+(?:\.\d+)?\s*%" + _C + r"{0,60}", re.I),
    re.compile(_C + r"{0,80}?(?:95%\s*CI|confidence interval|置信区间)" + _C + r"{0,60}", re.I),
    re.compile(_C + r"{0,80}?p\s*[<=>]\s*0?\.\d+" + _C + r"{0,40}", re.I),
    # generic clinical/quantitative effect forms (ratio measures,
    # mean differences, common units) so non-temperature reviews
    # still quote effects as reported instead of not_reported
    re.compile(_C + r"{0,80}?(?:odds ratio|hazard ratio|risk ratio|relative risk|mean difference|OR|HR|RR|SMD)\s*[:=]?\s*-?\d+(?:\.\d+)?" + _C + r"{0,60}", re.I),
    re.compile(_C + r"{0,80}?\d+(?:\.\d+)?\s*(?:mmHg|mg/dL|mmol/L|kg|cm|points|分|倍)" + _C + r"{0,60}", re.I),
]

_DIRECTION_DOWN = ["reduced", "reduction", "lowered", "lower", "decreased",
                   "decrease", "cooled", "cooling effect", "dropped",
                   "declined", "fell", "shorter", "shortened", "faster",
                   "降低", "下降", "减少", "降温", "回落", "减轻", "缩短"]
_DIRECTION_UP = ["increased", "increase", "raised", "higher", "warmer",
                 "rose", "climbed", "longer", "prolonged", "slower",
                 "升高", "增加", "上升", "增温", "增高", "延长"]
_DIRECTION_NULL = ["no significant", "no clear", "no effect", "negligible",
                   "not significant", "no difference", "did not differ",
                   "no reduction", "no increase", "failed to",
                   "无显著", "无明显", "不显著", "无差异", "未见降低", "未见升高"]

# Outcome families beyond temperature: each maps to the direction
# that counts as favourable, so a mortality decrease or a survival
# increase is judged instead of lumped into an undifferentiated
# "other_outcomes" bucket where unrelated outcomes (mortality vs
# pain) manufactured false conflicts and false consistency.
_OUTCOME_FAVOURABLE_DIRECTION = {
    "mortality": "decreases_outcome",
    "survival": "increases_outcome",
    "length_of_stay": "decreases_outcome",
    "readmission": "decreases_outcome",
    "pain": "decreases_outcome",
    "adverse_events": "decreases_outcome",
    "quality_of_life": "increases_outcome",
    "blood_pressure": "decreases_outcome",
    "glycemic": "decreases_outcome",
    "body_weight": "decreases_outcome",
    "function": "increases_outcome",
    "recovery": "increases_outcome",
    "infection": "decreases_outcome",
    "fever": "decreases_outcome",
    "satisfaction": "increases_outcome",
    "cost": "decreases_outcome",
    "body_temperature": "decreases_outcome",
    "air_temperature": "decreases_outcome",
    "surface_temperature": "decreases_outcome",
    "heat_island_intensity": "decreases_outcome",
    "thermal_comfort": "increases_outcome",
}

_BASELINE_MARKERS = ["were female", "were male", "% of participants",
                     "% of patients", "baseline characteristics",
                     "mean age", "基线", "女性占", "男性占"]


def _sentences(text):
    parts = re.split(r"(?<=[.。])\s+|\n+", text or "")
    return [p.strip() for p in parts if p and p.strip()]


_RATIO_RE = re.compile(
    r"\b(RR|OR|HR|SMD|MD|risk ratio|odds ratio|hazard ratio|"
    r"relative risk|mean difference)\s*[:=]?\s*(-?\d+(?:\.\d+)?)", re.I)
_CI_RE = re.compile(
    r"(?:95%\s*CI|confidence interval|置信区间)\s*[:：]?\s*"
    r"(-?\d+(?:\.\d+)?)\s*(?:to|-|–|—|,|至)\s*(-?\d+(?:\.\d+)?)", re.I)
_P_RE = re.compile(r"\bp\s*([<=>])\s*(0?\.\d+)", re.I)
_DIFF_RE = re.compile(
    r"(-?\d+(?:\.\d+)?)\s*(°\s*C|℃|%|days?|points?|mmHg|mg/dL|mmol/L|kg|cm|"
    r"天|分|倍)", re.I)


def _parse_effect(sentence):
    """Parse a structured effect estimate from one sentence.

    Returns dict with measure/estimate/CI/p as reported (never
    computed or pooled), or None when the sentence carries no
    parseable estimate. ci_crosses_null is judged against 1 for
    ratio measures and 0 for differences.
    """
    if not sentence:
        return None
    measure = None
    estimate = None
    unit = ""
    m = _RATIO_RE.search(sentence)
    if m:
        measure = m.group(1).upper()
        measure = {"RISK RATIO": "RR", "RELATIVE RISK": "RR",
                   "ODDS RATIO": "OR", "HAZARD RATIO": "HR",
                   "MEAN DIFFERENCE": "MD"}.get(measure, measure)
        estimate = float(m.group(2))
    else:
        m = _DIFF_RE.search(sentence)
        if m and re.search(r"reduc|decreas|increas|lower|higher|differ|"
                           r"降低|升高|下降|上升|减少|增加|差异", sentence, re.I):
            # The numeric must belong to the direction statement:
            # "reduced by 1.8 °C", "1.8 °C lower", "降低1.2°C". A
            # group rate quoted later in the sentence ("higher in
            # the intervention group (11% versus 8%)") is not a
            # difference estimate — the text between direction and
            # numeric must be a bare connector ("by", "了", spaces).
            d = re.search(r"reduc|decreas|increas|lower|higher|differ|"
                          r"降低|升高|下降|上升|减少|增加|差异", sentence, re.I)
            near = False
            if d:
                if m.start() >= d.end():
                    between = sentence[d.end():m.start()]
                    near = len(between) <= 6 or bool(
                        re.search(r"\bby\b|了", between))
                else:
                    between = sentence[m.end():d.start()]
                    near = len(between) <= 14
            if near:
                measure = "difference"
                estimate = float(m.group(1))
                unit = m.group(2).replace("℃", "°C").replace(" ", "")
    if estimate is None:
        return None
    ci_low = ci_high = None
    mc = _CI_RE.search(sentence)
    if mc:
        ci_low, ci_high = float(mc.group(1)), float(mc.group(2))
    p_value = None
    mp = _P_RE.search(sentence)
    if mp:
        p_value = float(mp.group(2))
    crosses = None
    if ci_low is not None:
        null = 1.0 if measure in ("RR", "OR", "HR") else 0.0
        crosses = ci_low <= null <= ci_high
    return {"measure": measure, "estimate": estimate, "unit": unit,
            "ci_low": ci_low, "ci_high": ci_high, "p_value": p_value,
            "ci_crosses_null": crosses}

# For these outcome families a decrease is the favourable direction;
# for comfort/wellbeing families an increase is favourable.
_DOWN_FAVOURABLE = ["temperature", "heat", "气温", "温度", "热岛", "地表温度"]
_UP_FAVOURABLE = ["comfort", "wellbeing", "well-being", "satisfaction",
                  "舒适", "满意度"]


def _first_sentence_with(text, terms):
    hits = find_hits(text, terms)
    good = [h for h in hits if not h["negated"]]
    return good[0]["sentence"] if good else ""


def extract_study(rec, protocol):
    """Extract one evidence row from an included record."""
    design, design_basis = detect_design(rec)
    body = "\n".join(p for p in [rec.get("abstract", ""), rec.get("methods", ""),
                                 rec.get("results", ""), rec.get("full_text", "")]
                     if p)
    row = {
        "record_id": rec["id"],
        "title": rec["title"],
        "year": rec["year"] if rec["year"] else NOT_REPORTED,
        "design": design,
        "design_basis": design_basis,
        "reports": rec.get("cluster_members", [rec["id"]]),
    }
    for facet in ("setting", "exposure", "outcome"):
        terms = (protocol["facets"][facet]["core_terms"]
                 + protocol["facets"][facet]["expanded_terms"])
        anchor = _first_sentence_with(body, terms) if terms else ""
        row[facet] = anchor if anchor else NOT_REPORTED
        row[facet + "_anchor"] = anchor
    comp = _first_sentence_with(body, ["control", "compared with", "versus",
                                       "baseline", "对照", "相比"])
    row["comparator"] = comp if comp else NOT_REPORTED
    # sample size
    sample = NOT_REPORTED
    sample_anchor = ""
    for pat in _SAMPLE_PATTERNS:
        m = pat.search(body)
        if m:
            sample = m.group(0).strip()
            sample_anchor = _sentence_at(body, m.start())[:280]
            break
    row["sample_size"] = sample
    row["sample_anchor"] = sample_anchor
    nums = re.findall(r"\d[\d,]*", sample) if sample != NOT_REPORTED else []
    row["sample_n"] = int(nums[0].replace(",", "")) if nums else None
    # population characteristic (for the included-studies table):
    # a population-describing sentence, else the sample-size
    # sentence (which describes the studied units), else honest
    # not_reported — never a fabricated characteristic.
    pop_anchor = _first_sentence_with(
        body, ["adult", "adults", "children", "patients", "participants",
               "residents", "sites", "visitors", "households", "roofs",
               "成人", "儿童", "患者", "参与者", "居民", "访客", "游客",
               "监测站", "站点", "样点"])
    row["population"] = pop_anchor or sample_anchor or NOT_REPORTED

    # --- effect sentences: direction and magnitude are read from the
    # sentence that reports the study's OUTCOME effect, not from any
    # sentence containing a direction word. Scanning the whole body
    # DOWN-before-UP let a secondary outcome ("length of stay was
    # reduced") override the primary one ("mortality increased"),
    # and let baseline percentages ("45% were female") pose as
    # effects. Candidate sentences are scored on outcome-term
    # presence + effect signals; results text outranks abstract.
    outcome_terms = (protocol["facets"]["outcome"]["core_terms"]
                     + protocol["facets"]["outcome"]["expanded_terms"])
    if not outcome_terms:
        outcome_terms = [t for _n, ts in OUTCOME_CONCEPTS for t in ts]
    scored = []
    _ANAPHORA = ("it ", "this ", "these ", "the difference", "values ",
                 "该", "其", "差异", "结果显示", "结果表明")
    for source_rank, text in ((0, rec.get("results", "")),
                              (1, rec.get("abstract", "")),
                              (2, rec.get("full_text", "")),
                              (3, rec.get("methods", ""))):
        sents = _sentences(text)
        # An outcome sentence whose effect lands in an anaphoric
        # next sentence ("Temperature data were collected. Values
        # were 2 °C lower.") is scored as the joined pair, so the
        # direction is not lost to a pronoun.
        expanded = []
        for i, s in enumerate(sents):
            expanded.append(s)
            if i + 1 < len(sents) and sents[i + 1].lower().startswith(_ANAPHORA) \
                    and find_hits(s, outcome_terms):
                expanded.append(s + " " + sents[i + 1])
        for s in expanded:
            if not re.search(r"\d", s):
                continue
            low_s = s.lower()
            if any(b in low_s for b in _BASELINE_MARKERS) and not re.search(
                    r"versus|compared|rr|or|hr|相比|对照", low_s):
                continue
            score = 0
            has_outcome = bool(find_hits(s, outcome_terms))
            if has_outcome:
                score += 3
            has_effect_sig = bool(_RATIO_RE.search(s) or _CI_RE.search(s)
                                  or _P_RE.search(s))
            if has_effect_sig:
                score += 2
            has_direction = bool(find_hits(s, _DIRECTION_DOWN + _DIRECTION_UP))
            if has_direction:
                score += 1
            has_comparative = bool(re.search(
                r"compared|versus|vs\.|对照|相比", low_s))
            if has_comparative:
                score += 1
            # an outcome mention with a stray number (methods text:
            # "recorded mortality, follow-up 12 months"; "52 blocks,
            # 14 stations") is not an effect report: require an
            # effect-bearing numeric (ratio/CI/p or number+unit)
            has_effect_numeric = has_effect_sig or bool(_DIFF_RE.search(s))
            if score >= 3 and has_effect_numeric and (
                    has_effect_sig or has_direction or has_comparative):
                scored.append((source_rank, -score, s))
    scored.sort(key=lambda x: (x[0], x[1]))
    effect_sentences = [s for _r, _s, s in scored]
    # effect fragments: the scored sentences themselves, deduplicated
    # by numeric signature so the abstract and results restatements
    # of one estimate are quoted once (longest form kept).
    by_sig = {}
    for s in effect_sentences:
        p = _parse_effect(s)
        if p:
            sig = (p["measure"], p["estimate"], p.get("unit", ""))
        else:
            sig = tuple(re.findall(r"-?\d+(?:\.\d+)?", s)[:4])
        if sig not in by_sig or len(s) > len(by_sig[sig]):
            by_sig[sig] = s[:240]
    effects = list(by_sig.values())[:3]
    if not effects:  # fall back to pattern fragments, baseline-free
        for pat in _EFFECT_PATTERNS:
            for m in pat.finditer(body):
                frag = m.group(0).strip()
                if frag and not any(b in frag.lower() for b in _BASELINE_MARKERS):
                    effects.append(frag[:240])
                if len(effects) >= 3:
                    break
        effects = [e for e in effects
                   if not any(e != o and e in o for o in effects)]
    row["effect_as_reported"] = effects if effects else [NOT_REPORTED]

    # --- direction, read from the study's OWN outcome family.
    # The primary outcome group is fixed first (title + outcome
    # anchor); candidate clauses are then ranked so that a clause
    # reporting the primary outcome beats a secondary outcome's
    # clause wherever each appears in the sentence — v3's
    # nearest-to-first-number rule read "PET fell by 4.2 °C, and
    # comfort votes increased by 38%" as a comfort decrease, and a
    # mortality trial's length-of-stay sentence as a mortality
    # decrease. Qualitative direction statements ("mortality was
    # lower in the intervention group") count when no numeric
    # effect sentence exists. A negated direction ("mortality was
    # not reduced") is a measured NULL, not a missing direction.
    primary_group = _outcome_group({"outcome": row["outcome"],
                                    "direction_anchor": "",
                                    "title": rec["title"]})
    group_terms = _GROUP_TERMS.get(primary_group, outcome_terms)

    def clauses_of(sentence):
        parts = re.split(r"[,;，；]|\band\b|\bbut\b|而|但", sentence)
        return [p.strip() for p in parts if p and p.strip()]

    def clause_direction(clause, terms):
        """(direction_or_None, is_null) for one clause."""
        down_hits = find_hits(clause, _DIRECTION_DOWN)
        up_hits = find_hits(clause, _DIRECTION_UP)
        live_down = [h for h in down_hits if not h["negated"]]
        live_up = [h for h in up_hits if not h["negated"]]
        low_c = clause.lower()
        if live_down and live_up:
            # nearest direction to the estimate that follows the
            # outcome term (else the first estimate in the clause)
            tpos = None
            for h in find_hits(clause, terms):
                i = low_c.find(h["term"])
                if i >= 0:
                    tpos = i
                    break
            nums = [m.start() for m in re.finditer(r"-?\d+(?:\.\d+)?", clause)]
            after = [n for n in nums if tpos is None or n >= tpos]
            pos = after[0] if after else (nums[0] if nums else 0)

            def _dist(h):
                i = low_c.find(h["term"])
                return abs(i - pos) if i >= 0 else 10 ** 6
            direction = ("decreases_outcome"
                         if _dist(min(live_down, key=_dist))
                         <= _dist(min(live_up, key=_dist))
                         else "increases_outcome")
            return direction, False
        if live_down or live_up:
            if any(t in low_c for t in ("no significant", "not significant",
                                        "no clear", "无显著", "不显著")):
                return None, True
            return ("decreases_outcome" if live_down
                    else "increases_outcome"), False
        negated_dir = bool(down_hits or up_hits)
        if negated_dir or find_hits(clause, _DIRECTION_NULL):
            return None, True
        return None, False

    def has_numeric_effect(clause):
        return bool(_RATIO_RE.search(clause) or _CI_RE.search(clause)
                    or _P_RE.search(clause) or _DIFF_RE.search(clause))

    # candidate sentences in source order: numeric effect sentences
    # first (results outrank abstract), then qualitative outcome
    # sentences from results/abstract/full text
    qual_sentences = []
    for _rank, text in ((0, rec.get("results", "")),
                        (1, rec.get("abstract", "")),
                        (2, rec.get("full_text", ""))):
        for s in _sentences(text):
            if find_hits(s, outcome_terms) and (
                    find_hits(s, _DIRECTION_DOWN + _DIRECTION_UP)
                    or find_hits(s, _DIRECTION_NULL)):
                if not any(b in s.lower() for b in _BASELINE_MARKERS):
                    qual_sentences.append(s)
    candidates = list(effect_sentences) + [s for s in qual_sentences
                                           if s not in effect_sentences]

    direction = "not_reported"
    direction_anchor = ""

    def scan(terms, require_numeric):
        """First (direction, anchor, clause) among clauses with `terms`."""
        for s in candidates:
            for clause in clauses_of(s):
                if not find_hits(clause, terms):
                    continue
                if require_numeric and not has_numeric_effect(clause):
                    continue
                d, is_null = clause_direction(clause, terms)
                if d:
                    return d, s, clause
                if is_null:
                    return "no_clear_effect", s, clause
        return None, "", ""

    # Numeric effect clauses outrank qualitative statements (a
    # background sentence in the abstract must not beat a results
    # effect); within each tier the primary outcome's clauses win,
    # and a primary-outcome numeric null outranks a secondary
    # outcome's live direction.
    direction_clause = ""
    for terms, numeric in ((group_terms, True), (outcome_terms, True),
                           (group_terms, False), (outcome_terms, False)):
        direction, direction_anchor, direction_clause = scan(terms, numeric)
        if direction:
            break
    if not direction:
        direction = "not_reported"
    if direction == "not_reported":
        # Explicit labelled group rates ("Mortality was 8% in the
        # intervention group and 11% in the control group") state a
        # direction without a direction word. The intervention arm
        # may carry its own name ("8% in the early mobilization
        # group and 11% in the usual care group"): any labelled
        # "<rate>% in the <label> group" counts, classified as the
        # comparator only when the label names a comparator
        # (control / usual care / placebo / standard care / sham).
        # An unlabelled "11% versus 8%" is never guessed at.
        _COMP_LABEL = ("control", "usual care", "usual-care", "placebo",
                       "comparison", "standard care", "standard-care",
                       "sham", "对照", "常规")
        _RATE_LABEL = re.compile(
            r"(\d+(?:\.\d+)?)\s*%\s*(?:in|among|for)\s+(?:the\s+)?"
            r"((?:[A-Za-z][A-Za-z\-]*\s+){0,3}[A-Za-z][A-Za-z\-]*)"
            r"\s+group\b", re.I)
        for _rank, text in ((0, rec.get("results", "")),
                            (1, rec.get("abstract", "")),
                            (2, rec.get("full_text", ""))):
            for s in _sentences(text):
                if not find_hits(s, outcome_terms):
                    continue
                rates = [(float(m.group(1)), m.group(2).strip().lower())
                         for m in _RATE_LABEL.finditer(s)]
                comp = [v for v, lab in rates
                        if any(c in lab for c in _COMP_LABEL)]
                interv = [v for v, lab in rates
                          if not any(c in lab for c in _COMP_LABEL)]
                if comp and interv:
                    vi, vc = interv[0], comp[0]
                    direction = ("decreases_outcome" if vi < vc else
                                 "increases_outcome" if vi > vc else
                                 "no_clear_effect")
                    direction_anchor = s
                    direction_clause = s
                    break
            if direction != "not_reported":
                break
    if direction == "not_reported":
        for s in effect_sentences:
            p = _parse_effect(s)
            if p and p["ci_crosses_null"] and \
                    (p["p_value"] is None or p["p_value"] >= 0.05):
                direction = "no_clear_effect"
                direction_anchor = s
                break
    if direction == "not_reported":
        hits = find_hits(body, _DIRECTION_NULL)
        good = [h for h in hits if not h["negated"]]
        if good:
            direction = "no_clear_effect"
            direction_anchor = good[0]["sentence"]
    row["effect_direction"] = direction
    row["direction_anchor"] = direction_anchor[:280]
    # structured estimate from the direction CLAUSE first, so the
    # parsed estimate belongs to the outcome the direction reports
    # (a secondary clause's number must not pose as the estimate)
    parsed = _parse_effect(direction_clause) if direction_clause else None
    if parsed is not None and direction_anchor:
        # clause splitting can sever "(RR 0.80, 95% CI ...)" at the
        # comma: restore CI/p from the full direction sentence
        sent_parsed = _parse_effect(direction_anchor)
        if sent_parsed:
            for k in ("ci_low", "ci_high", "p_value"):
                if parsed.get(k) is None:
                    parsed[k] = sent_parsed.get(k)
            if parsed["ci_low"] is not None:
                null = 1.0 if parsed["measure"] in ("RR", "OR", "HR") else 0.0
                parsed["ci_crosses_null"] = \
                    parsed["ci_low"] <= null <= parsed["ci_high"]
    if parsed is None:
        # fallback: only an effect sentence reporting the SAME
        # outcome family may supply the estimate — a secondary
        # outcome's estimate must not attach to this direction
        for s in effect_sentences:
            if not find_hits(s, group_terms):
                continue
            parsed = _parse_effect(s)
            if parsed:
                break
    row["effect_estimate"] = parsed
    if row["effect_as_reported"] == [NOT_REPORTED] and direction_anchor:
        row["effect_as_reported"] = [direction_anchor[:240]]
    row["favourable"] = _favourable(direction, row, body.lower())
    return row


# Terms identifying each outcome group, used to rank direction
# clauses by the study's primary outcome family.
_GROUP_TERMS = {
    "body_temperature": ["body temperature", "体温", "temperature", "温度"],
    "surface_temperature": ["surface temperature", "地表温度", "land surface"],
    "thermal_comfort": ["thermal comfort", "comfort", "热舒适", "舒适"],
    "heat_island_intensity": ["heat island", "热岛"],
    "air_temperature": ["air temperature", "temperature", "气温", "温度",
                        "heat", "热"],
}
for _gname, _gterms in OUTCOME_CONCEPTS:
    _GROUP_TERMS.setdefault(_gname, _gterms)


def _favourable(direction, row, body_low):
    """Favourability is judged against the study's OWN outcome family:
    a temperature decrease is favourable, a comfort increase is
    favourable — a body mentioning both families must not cancel out."""
    if direction in ("not_reported", "no_clear_effect"):
        return "indeterminate"
    group = _outcome_group(row)
    fav_dir = _OUTCOME_FAVOURABLE_DIRECTION.get(group)
    if fav_dir:
        return "favourable" if direction == fav_dir else "unfavourable"
    down_fav = any(t in body_low for t in _DOWN_FAVOURABLE)
    up_fav = any(t in body_low for t in _UP_FAVOURABLE)
    if direction == "decreases_outcome":
        if down_fav and not up_fav:
            return "favourable"
        if up_fav and not down_fav:
            return "unfavourable"
    if direction == "increases_outcome":
        if up_fav and not down_fav:
            return "favourable"
        if down_fav and not up_fav:
            return "unfavourable"
    return "indeterminate"


# ---------------------------------------------------------------- appraisal

RUBRIC = [
    ("design_appropriateness",
     "design can support a comparative claim",
     {"randomized": 2, "quasi_experimental": 2, "field_measurement": 2,
      "observational": 1, "modelling": 1, "not_stated": 0}),
    ("comparator", "explicit comparator/control present", None),
    ("confounding_control", "confounders adjusted or matched", None),
    ("outcome_measurement", "outcome measured with instruments/records", None),
    ("sample_reporting", "sample size reported and non-trivial", None),
    ("temporal_coverage", "covers >=1 full season / repeated measurement", None),
    ("selective_reporting_guard", "protocol/registration or full outcome set reported", None),
    ("directness", "real-world setting matching the review question", None),
]

# Rubric signals are domain-generic: the rubric items (comparator,
# measurement, temporal coverage, directness) apply to clinical and
# social-science reviews too, so placebo/hospital/recorded/follow-up
# style evidence must score, not only field-sensor vocabulary.
_RUBRIC_SIGNALS = {
    "comparator": (["control site", "control group", "control street",
                    "matched control", "comparison site", "placebo",
                    "control arm", "usual care",
                    "对照点", "对照组", "对照街道", "安慰剂"],
                   ["compared", "versus", "baseline", "control", "对比", "相比"]),
    "confounding_control": (["adjusted for", "controlling for", "matched on",
                             "propensity", "校正", "调整了", "匹配"],
                            ["confound", "covariate", "混杂", "协变量"]),
    "outcome_measurement": (["sensor", "data logger", "monitoring station",
                             "thermometer", "measured with", "recorded",
                             "传感器", "监测站", "温度计", "实测", "测量", "检测"],
                            ["satellite", "remote sensing", "modelled", "modeled",
                             "measured", "assessed", "遥感", "模拟"]),
    "temporal_coverage": (["full summer", "two summers", "12 months", "one year",
                           "整个夏季", "两个夏季", "12个月", "一年"],
                          ["weeks", "month", "season", "follow-up", "days",
                           "hours", "周", "月", "季节", "随访"]),
    "selective_reporting_guard": (["registered", "protocol", "pre-registered",
                                   "preregistered", "注册", "预注册", "研究方案"],
                                  ["all outcomes", "primary outcome", "主要结局", "全部结局"]),
    "directness": (["field", "in situ", "real street", "actual neighbourhood",
                    "hospital", "clinic", "现场", "实地", "真实街区", "医院", "临床"],
                   ["urban", "city", "patients", "participants", "children",
                    "城市", "城区", "患者", "参与者"]),
}


def appraise_study(rec, extraction_row):
    body = "\n".join(p for p in [rec.get("abstract", ""), rec.get("methods", ""),
                                 rec.get("results", ""), rec.get("full_text", "")]
                     if p)
    items = {}
    total = 0
    for name, _desc, design_map in RUBRIC:
        if name == "design_appropriateness":
            score = design_map.get(extraction_row["design"], 0)
            anchor = extraction_row["design_basis"]
        elif name == "sample_reporting":
            if extraction_row["sample_size"] == NOT_REPORTED:
                score, anchor = 0, NOT_REPORTED
            else:
                nums = re.findall(r"\d[\d,]*", extraction_row["sample_size"])
                big = nums and int(nums[0].replace(",", "")) >= 20
                score = 2 if big else 1
                anchor = extraction_row["sample_anchor"]
        else:
            strong, weak = _RUBRIC_SIGNALS[name]
            strong_anchor = _first_sentence_with(body, strong)
            weak_anchor = _first_sentence_with(body, weak)
            if strong_anchor:
                score, anchor = 2, strong_anchor
            elif weak_anchor:
                score, anchor = 1, weak_anchor
            else:
                score, anchor = 0, NOT_REPORTED
        items[name] = {"score": score, "anchor": anchor}
        total += score
    tier = "A" if total >= 12 else ("B" if total >= 8 else "C")
    return {"record_id": rec["id"], "items": items, "total": total,
            "max": 16, "tier": tier}


# ---------------------------------------------------------------- synthesis

def _group_of_text(text):
    text = (text or "").lower()
    if not text:
        return None
    if any(t in text for t in ["body temperature", "体温"]):
        return "body_temperature"
    if any(t in text for t in ["surface temperature", "地表温度", "land surface"]):
        return "surface_temperature"
    if any(t in text for t in ["thermal comfort", "热舒适", "comfort", "舒适"]):
        return "thermal_comfort"
    if any(t in text for t in ["heat island", "热岛"]):
        return "heat_island_intensity"
    for name, terms in OUTCOME_CONCEPTS:
        if name == "temperature":
            continue
        if any(_pat_ok(t, text) for t in terms):
            return name
    if any(t in text for t in ["temperature", "气温", "温度", "heat", "热"]):
        return "air_temperature"
    return None


def _outcome_group(row):
    """Group by the outcome the study actually reports. Distinct
    clinical outcomes get distinct groups — lumping mortality,
    pain and length of stay into one bucket manufactured
    cross-outcome 'conflicts' and hid real ones. The direction
    anchor (the effect sentence the direction was read from)
    decides first, then the title, then the outcome facet anchor:
    a background outcome mention in the abstract must not pull a
    study into a group its effect does not report."""
    for text in (row.get("direction_anchor", ""), row.get("title", ""),
                 row.get("outcome", "")):
        group = _group_of_text(text)
        if group:
            return group
    return "other_outcomes"


def _pat_ok(term, text):
    if re.search(r"[一-鿿]", term):
        return term in text
    return re.search(r"(?<![a-z0-9])" + re.escape(term) + r"s?(?![a-z0-9])",
                     text) is not None


def _effect_range_sentence(het):
    parts = []
    for key, r in het["effect_ranges_by_measure"].items():
        if r["n"] >= 2:
            parts.append(f"{key} estimates ranged {r['min']} to {r['max']} "
                         f"(median {r['median']}, {r['n']} studies)")
        elif r["n"] == 1:
            parts.append(f"single {key} estimate {r['min']}")
    if not parts:
        return ""
    total = het["total_sample_size"]
    tail = f"; total sample size {total}" if total != NOT_REPORTED else ""
    return (" Effects as reported: " + "; ".join(parts) + tail
            + f". Heterogeneity: {het['level']} ({het['level_reason']}); "
            + het["direction_consistency"] + ".")


def synthesize(extractions, appraisals):
    """SWiM synthesis: group by outcome, harvest directions by tier."""
    tier_of = {a["record_id"]: a["tier"] for a in appraisals}
    appraisals_by_id = {a["record_id"]: a for a in appraisals}
    groups = {}
    for row in extractions:
        groups.setdefault(_outcome_group(row), []).append(row)
    outcome_syntheses = []
    conflicts = []
    claims = []
    for outcome in sorted(groups):
        rows = groups[outcome]
        harvest = []
        tally = {"favourable": {"A": 0, "B": 0, "C": 0},
                 "unfavourable": {"A": 0, "B": 0, "C": 0},
                 "indeterminate": {"A": 0, "B": 0, "C": 0}}
        for r in rows:
            tier = tier_of.get(r["record_id"], "C")
            fav = r["favourable"] if r["favourable"] in tally else "indeterminate"
            tally[fav][tier] += 1
            harvest.append({
                "record_id": r["record_id"], "design": r["design"],
                "tier": tier, "direction": r["effect_direction"],
                "favourable": fav,
                "effect_as_reported": r["effect_as_reported"],
                "anchor": r["direction_anchor"] or r["outcome_anchor"],
            })
        fav_ab = tally["favourable"]["A"] + tally["favourable"]["B"]
        unfav_ab = tally["unfavourable"]["A"] + tally["unfavourable"]["B"]
        n = len(rows)
        if outcome == "other_outcomes":
            # Outcome family outside the script's favourability map:
            # favourability is honestly not judged, but clear effect
            # DIRECTIONS must still be harvested and conflicts named
            # instead of reporting "no clear direction".
            down = [h for h in harvest if h["direction"] == "decreases_outcome"]
            up = [h for h in harvest if h["direction"] == "increases_outcome"]
            down_ab = sum(1 for h in down if h["tier"] in ("A", "B"))
            up_ab = sum(1 for h in up if h["tier"] in ("A", "B"))
            conflict = down_ab > 0 and up_ab > 0
            if conflict:
                conflicts.append({
                    "outcome": outcome,
                    "favourable_studies": [],
                    "unfavourable_studies": [],
                    "decreases_studies": [h["record_id"] for h in down],
                    "increases_studies": [h["record_id"] for h in up],
                    "possible_explanations_to_check": [
                        "design family differs", "setting/population differs",
                        "outcome definition differs", "tier-C studies drive one side"],
                    "status": ("direction conflict (favourability not judged "
                               "for this outcome family); unexplained until "
                               "the agent checks the anchors"),
                })
            dir_tally = {"favourable": {"A": 0, "B": 0, "C": 0},
                         "unfavourable": {"A": 0, "B": 0, "C": 0},
                         "indeterminate": {"A": 0, "B": 0, "C": 0}}
            for h in harvest:
                key = ("favourable" if h["direction"] == "decreases_outcome"
                       else "unfavourable" if h["direction"] == "increases_outcome"
                       else "indeterminate")
                dir_tally[key][h["tier"]] += 1
            certainty, reasons = _certainty(rows, dir_tally, conflict)
            het = _heterogeneity(rows, harvest, appraisals_by_id)
            reasons = [r.replace("support the direction",
                                 "report a clear direction") for r in reasons]
            if conflict:
                statement = (f"Evidence for {outcome} conflicts on direction: "
                             f"{down_ab} tier A/B studies report decreases vs "
                             f"{up_ab} reporting increases; favourability is "
                             f"not judged for this outcome family — see the "
                             f"conflict matrix and harvest before concluding.")
            elif down_ab or up_ab:
                word = "decreases" if down_ab else "increases"
                cnt = down_ab or up_ab
                statement = (f"Included tier A/B evidence consistently reports "
                             f"{word} for {outcome} ({cnt} studies, none "
                             f"reporting the opposite direction); "
                             f"favourability is not judged for this outcome "
                             f"family.")
            else:
                statement = (f"Evidence for {outcome} is indeterminate: no tier "
                             f"A/B study reports a clear effect direction.")
            statement += _effect_range_sentence(het)
            outcome_syntheses.append({
                "outcome": outcome,
                "n_studies": n,
                "direction_tally_by_tier": tally,
                "harvest": harvest,
                "conflict": conflict,
                "certainty": certainty,
                "certainty_reasons": reasons,
                "heterogeneity": {k: v for k, v in het.items()
                                  if not k.startswith("_")},
                "statement": statement,
                "method_note": ("SWiM direction harvest by quality tier; "
                                "descriptive tally only — significance "
                                "vote-counting is not used as synthesis"),
            })
            claims.append({
                "claim": statement,
                "outcome": outcome,
                "evidence": [h["record_id"] for h in harvest],
                "anchors": [h["anchor"] for h in harvest if h["anchor"]][:4],
                "certainty": certainty,
            })
            continue
        conflict = fav_ab > 0 and unfav_ab > 0
        if conflict:
            conflicts.append({
                "outcome": outcome,
                "favourable_studies": [h["record_id"] for h in harvest
                                       if h["favourable"] == "favourable"],
                "unfavourable_studies": [h["record_id"] for h in harvest
                                         if h["favourable"] == "unfavourable"],
                "possible_explanations_to_check": [
                    "design family differs", "setting/climate differs",
                    "outcome definition differs", "tier-C studies drive one side"],
                "status": "unexplained until the agent checks the anchors",
            })
        certainty, reasons = _certainty(rows, tally, conflict)
        het = _heterogeneity(rows, harvest, appraisals_by_id)
        if fav_ab > unfav_ab and not conflict:
            statement = (f"Included evidence consistently points in the "
                         f"favourable direction for {outcome} "
                         f"({fav_ab} tier A/B studies, no tier A/B study "
                         f"pointing the other way).")
        elif conflict:
            statement = (f"Evidence for {outcome} conflicts: {fav_ab} tier A/B "
                         f"studies favourable vs {unfav_ab} unfavourable; "
                         f"see conflict matrix before concluding.")
        elif unfav_ab > fav_ab:
            statement = (f"Included tier A/B evidence points against a "
                         f"favourable effect on {outcome} "
                         f"({unfav_ab} vs {fav_ab}).")
        else:
            statement = (f"Evidence for {outcome} is indeterminate: no tier "
                         f"A/B study reports a clear favourable or "
                         f"unfavourable direction.")
        statement += _effect_range_sentence(het)
        outcome_syntheses.append({
            "outcome": outcome,
            "n_studies": n,
            "direction_tally_by_tier": tally,
            "harvest": harvest,
            "conflict": conflict,
            "certainty": certainty,
            "certainty_reasons": reasons,
            "heterogeneity": {k: v for k, v in het.items()
                              if not k.startswith("_")},
            "statement": statement,
            "method_note": ("SWiM direction harvest by quality tier; "
                            "descriptive tally only — significance "
                            "vote-counting is not used as synthesis"),
        })
        claims.append({
            "claim": statement,
            "outcome": outcome,
            "evidence": [h["record_id"] for h in harvest],
            "anchors": [h["anchor"] for h in harvest if h["anchor"]][:4],
            "certainty": certainty,
        })
    return outcome_syntheses, conflicts, claims


def _heterogeneity(rows, harvest, appraisals_by_id):
    """Quantified heterogeneity + imprecision + bias summary.

    Descriptive only: derived from the parsed estimates themselves
    (direction consistency, estimate range/median per measure
    family, CI-crossing-null count among tier A/B, total sample
    size, design/setting spread, rubric items most often scored 0)
    and reported alongside the certainty grade. It does NOT move
    the grade: v3's quantified downgrades (magnitude spread, CI
    crossing, total-N thresholds) dropped three consistent
    tier-A studies from high to low certainty on thresholds that
    do not transfer across domains (a total of 66 monitoring
    sites is not an imprecise sample), so the grade rests on the
    v2 basis — tier mix, direction consistency and volume, each
    reason named — while the heterogeneity numbers stay visible
    for the reader to weigh. No pooling: ranges and medians
    describe the reported effects, they are not a meta-analytic
    estimate.
    """
    dirs = [h["direction"] for h in harvest
            if h["direction"] in ("decreases_outcome", "increases_outcome")]
    same = 0
    if dirs:
        same = max(dirs.count("decreases_outcome"),
                   dirs.count("increases_outcome"))
    consistency = (f"{same}/{len(dirs)} studies with a clear direction "
                   f"agree" if dirs else "no study reports a clear direction")
    families = {}
    for r in rows:
        p = r.get("effect_estimate")
        if p:
            key = p["measure"] + (f" ({p['unit']})" if p.get("unit") else "")
            families.setdefault(key, []).append(p["estimate"])
    ranges = {}
    spread_flag = False
    for key, vals in families.items():
        vals_sorted = sorted(vals)
        med = vals_sorted[len(vals_sorted) // 2] if len(vals_sorted) % 2 \
            else (vals_sorted[len(vals_sorted) // 2 - 1]
                  + vals_sorted[len(vals_sorted) // 2]) / 2
        ranges[key] = {"n": len(vals), "min": vals_sorted[0],
                       "max": vals_sorted[-1], "median": round(med, 4)}
        if len(vals) >= 2:
            if key.split(" ")[0] in ("RR", "OR", "HR"):
                if vals_sorted[0] > 0 and vals_sorted[-1] / vals_sorted[0] > 2:
                    spread_flag = True
            elif vals_sorted[-1] - vals_sorted[0] > max(abs(med), 1.0) * 2:
                spread_flag = True
    ab_cross = ab_total = 0
    for r in rows:
        tier = appraisals_by_id.get(r["record_id"], {}).get("tier", "C")
        p = r.get("effect_estimate")
        if tier in ("A", "B") and p and p["ci_crosses_null"] is not None:
            ab_total += 1
            if p["ci_crosses_null"]:
                ab_cross += 1
    total_n = sum(r["sample_n"] for r in rows if r.get("sample_n"))
    designs = sorted({r["design"] for r in rows})
    settings = sorted({(r.get("setting") or "")[:40] for r in rows
                       if r.get("setting") not in (None, "", NOT_REPORTED)})
    zero_items = {}
    for r in rows:
        ap = appraisals_by_id.get(r["record_id"], {})
        for item, v in (ap.get("items") or {}).items():
            if v.get("score") == 0:
                zero_items[item] = zero_items.get(item, 0) + 1
    bias_concerns = [f"{k} scored 0 in {v}/{len(rows)} studies"
                     for k, v in sorted(zero_items.items(),
                                        key=lambda kv: -kv[1])
                     if rows and v * 2 >= len(rows)]
    opposite = ("decreases_outcome" in dirs and "increases_outcome" in dirs)
    if opposite:
        level = "high"
        level_reason = "studies report opposite effect directions"
    elif spread_flag:
        level = "moderate"
        level_reason = "effect magnitudes vary widely within a measure family"
    elif dirs:
        level = "low"
        level_reason = "directions agree and magnitudes are comparable"
    else:
        level = "not assessable"
        level_reason = "no parseable directional effects"
    return {
        "direction_consistency": consistency,
        "effect_ranges_by_measure": ranges,
        "ci_crossing_null_tier_ab": f"{ab_cross}/{ab_total}",
        "total_sample_size": total_n if total_n else NOT_REPORTED,
        "clinical_heterogeneity": {
            "designs": designs,
            "n_distinct_settings": len(settings),
        },
        "bias_concerns": bias_concerns,
        "level": level,
        "level_reason": level_reason,
        "_spread_flag": spread_flag,
        "_ab_cross": ab_cross,
        "_ab_total": ab_total,
        "_total_n": total_n,
    }


def _certainty(rows, tally, conflict):
    n = len(rows)
    a = sum(v["A"] for v in tally.values())
    b = sum(v["B"] for v in tally.values())
    reasons = []
    score = 3  # start moderate-high, move by named reasons
    if a >= 2:
        reasons.append(f"{a} tier-A studies support the direction")
    elif a + b == 0:
        score -= 2
        reasons.append("no tier A/B study — all evidence is tier C")
    elif a == 0:
        score -= 1
        reasons.append("no tier-A study; best evidence is tier B")
    if conflict:
        score -= 1
        reasons.append("tier A/B studies conflict on direction (inconsistency)")
    if n < 3:
        score -= 1
        reasons.append(f"only {n} included stud{'y' if n == 1 else 'ies'} (imprecision)")
    indet = sum(tally["indeterminate"].values())
    if indet > n / 2:
        score -= 1
        reasons.append("majority of studies report no clear direction")
    score = max(0, min(3, score))
    label = ["very_low", "low", "moderate", "high"][score]
    return label, reasons


def research_gaps(protocol, extractions, ledger):
    gaps = []
    covered_outcomes = {_outcome_group(r) for r in extractions}
    outcome_terms = protocol["facets"]["outcome"]["core_terms"]
    for group, probes in (("surface_temperature", ["surface temperature", "地表温度"]),
                          ("thermal_comfort", ["thermal comfort", "热舒适"]),
                          ("heat_island_intensity", ["heat island", "热岛"]),
                          ("air_temperature", ["temperature", "气温"])):
        if any(p in outcome_terms for p in probes) and group not in covered_outcomes:
            gaps.append(f"protocol outcome '{group}' has no included study")
    for name, terms in OUTCOME_CONCEPTS:
        if name == "temperature":
            continue
        if any(t in outcome_terms for t in terms) and name not in covered_outcomes:
            gaps.append(f"protocol outcome '{name}' has no included study")
    designs = {r["design"] for r in extractions}
    if extractions and "randomized" not in designs and "quasi_experimental" not in designs:
        gaps.append("no randomized or quasi-experimental evidence in the included set")
    nr = [e["record_id"] for e in ledger if e.get("final_stage") == "not_retrieved"]
    if nr:
        gaps.append(f"{len(nr)} record(s) not retrieved ({', '.join(nr)}); "
                    "their eligibility is undecided on merits and could "
                    "change the included set")
    if not extractions:
        gaps.append("included set is empty; no synthesis claim is supported")
    return gaps


# ---------------------------------------------------------------- audits

def seed_recall_audit(seed_ids, ledger, clusters):
    """Known-relevant seeds must survive dedup + pass 1."""
    by_id = {e["record_id"]: e for e in ledger}
    member_to_rep = {}
    for c in clusters:
        for m in c["members"]:
            member_to_rep[m] = c["representative"]
    results = []
    for sid in seed_ids:
        rep = member_to_rep.get(sid, sid)
        entry = by_id.get(rep)
        if entry is None:
            results.append({"seed": sid, "status": "seed_not_in_corpus",
                            "note": "seed id not found among identified records"})
        elif entry["pass1_verdict"] == "include":
            results.append({"seed": sid, "status": "retrieved",
                            "representative": rep,
                            "final_verdict": entry.get("final_verdict")})
        else:
            results.append({"seed": sid, "status": "seed_lost",
                            "representative": rep,
                            "killed_by": entry["pass1_reason"],
                            "reason_text": entry["pass1_reason_text"],
                            "note": "search block or criterion is too narrow, "
                                    "or the seed is genuinely out of scope — "
                                    "agent must adjudicate"})
    lost = [r for r in results if r["status"] == "seed_lost"]
    return {"seeds": results, "seed_recall": (
        f"{len(results) - len(lost)}/{len(results)}" if results else "no seeds declared"),
        "all_seeds_retrieved": not lost}


def concept_block_coverage(protocol, extractions, records_by_id):
    """Each PEO block should retrieve >=1 included study."""
    coverage = {}
    for facet in ("setting", "exposure", "outcome"):
        terms = (protocol["facets"][facet]["core_terms"]
                 + protocol["facets"][facet]["expanded_terms"])
        hits = 0
        for row in extractions:
            rec = records_by_id[row["record_id"]]
            text = rec["title"] + " " + rec["abstract"]
            if any(not h["negated"] for h in find_hits(text, terms)):
                hits += 1
        if not terms:
            flag = ("no terms drafted for this block (fallback "
                    "vocabulary) — supply via __protocol__ if the "
                    "facet is operative")
        elif hits == 0 and records_by_id:
            # Flag whenever a non-empty corpus yields zero retrievals
            # for a block — including an empty included set, which is
            # exactly when an over-narrow block is most likely. The
            # previous condition (extractions non-empty) reported
            # "ok" precisely when the audit mattered most.
            flag = ("block retrieves no included study — possibly "
                    "over-narrow or the facet is not operative in this corpus")
        else:
            flag = "ok"
        coverage[facet] = {
            "included_studies_retrieved": hits,
            "flag": flag,
        }
    return coverage
