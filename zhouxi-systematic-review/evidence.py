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

from eligibility import find_hits, detect_design, _sentence_at

NOT_REPORTED = "not_reported"

# ---------------------------------------------------------------- extraction

_SAMPLE_PATTERNS = [
    re.compile(r"\bn\s*=\s*(\d[\d,]*)", re.I),
    re.compile(r"(\d[\d,]*)\s+(sites|stations|plots|households|participants|"
               r"residents|neighbourhoods|neighborhoods|blocks|sensors|"
               r"children|patients|people|adults|students|subjects)", re.I),
    re.compile(r"(\d[\d,]*)\s*(?:个|名|处)?\s*(样点|站点|监测站|住户|参与者|街区|传感器|儿童|患者|学生)"),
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
                   "declined", "fell",
                   "降低", "下降", "减少", "降温", "回落", "减轻"]
_DIRECTION_UP = ["increased", "increase", "raised", "higher", "warmer",
                 "rose", "climbed",
                 "升高", "增加", "上升", "增温", "增高"]
_DIRECTION_NULL = ["no significant", "no clear", "no effect", "negligible",
                   "not significant", "无显著", "无明显", "不显著"]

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
    # effect text + direction
    effects = []
    for pat in _EFFECT_PATTERNS:
        for m in pat.finditer(body):
            frag = m.group(0).strip()
            if frag and frag not in effects:
                effects.append(frag[:240])
            if len(effects) >= 3:
                break
    # keep only maximal fragments (drop near-duplicates that are
    # substrings of a longer fragment from another pattern)
    effects = [e for e in effects
               if not any(e != o and e in o for o in effects)]
    row["effect_as_reported"] = effects if effects else [NOT_REPORTED]
    low = body.lower()
    # Direction is read from effect-bearing sentences first (a stray
    # "negligible" about a secondary contrast must not override the
    # primary reported effect), then the whole body; a null verdict
    # requires the absence of any directional signal.
    effect_sentences = " ".join(
        s for s in re.split(r"(?<=[.。])\s+", body)
        if re.search(r"\d", s))
    direction = "not_reported"
    direction_anchor = ""
    for scope in (effect_sentences, body):
        if not scope:
            continue
        for label, terms in (("decreases_outcome", _DIRECTION_DOWN),
                             ("increases_outcome", _DIRECTION_UP)):
            hits = find_hits(scope, terms)
            good = [h for h in hits if not h["negated"]]
            if good:
                direction = label
                direction_anchor = good[0]["sentence"]
                break
        if direction != "not_reported":
            break
    if direction == "not_reported":
        hits = find_hits(body, _DIRECTION_NULL)
        good = [h for h in hits if not h["negated"]]
        if good:
            direction = "no_clear_effect"
            direction_anchor = good[0]["sentence"]
    row["effect_direction"] = direction
    row["direction_anchor"] = direction_anchor
    row["favourable"] = _favourable(direction, row["outcome"], low)
    return row


def _favourable(direction, outcome_text, body_low):
    """Favourability is judged against the study's OWN outcome family:
    a temperature decrease is favourable, a comfort increase is
    favourable — a body mentioning both families must not cancel out."""
    if direction in ("not_reported", "no_clear_effect"):
        return "indeterminate"
    group = _outcome_group({"outcome": outcome_text, "title": ""})
    if group == "thermal_comfort":
        return "favourable" if direction == "increases_outcome" else "unfavourable"
    if group in ("air_temperature", "surface_temperature",
                 "heat_island_intensity", "body_temperature"):
        return "favourable" if direction == "decreases_outcome" else "unfavourable"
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

def _outcome_group(row):
    text = (row["outcome"] + " " + row["title"]).lower()
    if any(t in text for t in ["body temperature", "fever", "体温", "发热", "发烧"]):
        return "body_temperature"
    if any(t in text for t in ["surface temperature", "地表温度", "land surface"]):
        return "surface_temperature"
    if any(t in text for t in ["thermal comfort", "comfort", "热舒适", "舒适"]):
        return "thermal_comfort"
    if any(t in text for t in ["heat island", "热岛"]):
        return "heat_island_intensity"
    if any(t in text for t in ["temperature", "气温", "温度", "heat", "热"]):
        return "air_temperature"
    return "other_outcomes"


def synthesize(extractions, appraisals):
    """SWiM synthesis: group by outcome, harvest directions by tier."""
    tier_of = {a["record_id"]: a["tier"] for a in appraisals}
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
            outcome_syntheses.append({
                "outcome": outcome,
                "n_studies": n,
                "direction_tally_by_tier": tally,
                "harvest": harvest,
                "conflict": conflict,
                "certainty": certainty,
                "certainty_reasons": reasons,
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
        outcome_syntheses.append({
            "outcome": outcome,
            "n_studies": n,
            "direction_tally_by_tier": tally,
            "harvest": harvest,
            "conflict": conflict,
            "certainty": certainty,
            "certainty_reasons": reasons,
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
