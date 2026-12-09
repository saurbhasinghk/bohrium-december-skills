"""eligibility.py — eligibility-as-code: protocol drafting + dual screening.

The core method difference of this skill: eligibility criteria are
compiled into executable predicates over record text and *run* by
the script, twice, by two independent screeners:

  * Screener A (strict-literal): a facet counts as present only on a
    non-negated hit of a CORE concept term (word-boundary matched).
  * Screener B (concept-expanded): core + expanded synonyms count,
    and a weak abstract-only hit counts as present.

Both screeners share the hard-exclusion rules. Agreement is
quantified with Cohen's kappa; every disagreement enters an
adjudication queue with a concluded provisional verdict (declared
tie-break: hard exclusion wins, otherwise retrieve for full text —
pass 1 errs toward retrieval, never toward silent exclusion).

Matching is polarity-aware and substring-safe:
  * Latin terms match on word boundaries (optional plural 's'), so
    "heat" does not fire inside "heather" and "green" does not fire
    inside "greenhouse";
  * a hit inside a negation window ("without tree canopy",
    "no vegetation cover", "temperature was not measured") is
    recorded as NEGATED evidence, not as presence;
  * CJK terms match as substrings of >=2 characters with the same
    negation-window logic (无/没有/未/不含 ...).

Pass 2 applies full-text predicates (outcome actually measured,
comparator present, setting matches) to records that carry
full_text/methods/results material. Records without retrievable
full text are concluded NOT_RETRIEVED — a terminal conclusion with
a reason, counted in the PRISMA flow, never an undecided bucket.

PRISMA conservation (recomputed independently in contract.verify):
    screened  = pass1_excluded + sought
    sought    = not_retrieved + assessed
    assessed  = pass2_excluded + included
    sum(primary exclusion reasons) == pass1_excluded + pass2_excluded
"""
import hashlib
import json
import re

# ---------------------------------------------------------------- lexicon

# Bilingual concept lexicon used to draft PEO facets from the research
# question. Core terms are the strict screener's vocabulary; expanded
# terms are added for screener B. The lexicon is a drafting aid: the
# agent corrects it through the flat file's __protocol__ key, and the
# corpus-corroboration step only promotes terms actually seen in the
# provided records.
LEXICON = {
    "setting": {
        "core": ["urban", "city", "cities", "neighbourhood", "neighborhood",
                 "street", "district", "metropolitan", "built environment",
                 "城市", "城区", "街区", "社区", "都市"],
        "expanded": ["residential area", "downtown", "municipal", "township",
                     "住宅区", "建成区", "市中心"],
    },
    "exposure": {
        "core": ["green infrastructure", "urban green", "tree canopy",
                 "vegetation", "green roof", "green space", "urban forest",
                 "park", "street trees", "绿色基础设施", "绿化", "树冠",
                 "植被", "绿地", "公园", "行道树", "屋顶绿化"],
        "expanded": ["canopy cover", "greenness", "ndvi", "shade trees",
                     "greening", "planting", "绿量", "遮阴", "植树"],
    },
    "outcome": {
        "core": ["temperature", "heat", "cooling", "thermal comfort",
                 "heat island", "air temperature", "surface temperature",
                 "气温", "温度", "降温", "热岛", "热舒适", "地表温度"],
        "expanded": ["heat stress", "thermal", "microclimate", "cool",
                     "热应激", "微气候", "凉爽"],
    },
}

FACETS = ["setting", "exposure", "outcome"]

# Generic outcome concepts used to draft the outcome facet outside
# the built-in lexicon domain. Without them a clinical question fell
# back to an EMPTY outcome facet: screening never tested the outcome
# and extraction reported outcome=not_reported for every study even
# when the outcome (mortality, pain, ...) was stated throughout.
OUTCOME_CONCEPTS = [
    ("mortality", ["mortality", "death", "deaths", "fatal", "死亡率", "死亡", "病死率"]),
    ("survival", ["survival", "survived", "存活", "生存率", "生存"]),
    ("length_of_stay", ["length of stay", "hospital stay", "icu stay",
                        "住院时间", "住院天数", "住院时长"]),
    ("readmission", ["readmission", "rehospitalization", "再入院", "再住院"]),
    ("pain", ["pain", "疼痛", "痛感"]),
    ("adverse_events", ["adverse event", "adverse events", "complication",
                        "complications", "不良事件", "并发症", "不良反应"]),
    ("quality_of_life", ["quality of life", "生活质量", "生命质量"]),
    ("blood_pressure", ["blood pressure", "systolic", "diastolic", "血压", "收缩压"]),
    ("glycemic", ["hba1c", "glycemic", "glycaemic", "blood glucose", "血糖", "糖化血红蛋白"]),
    ("body_weight", ["body weight", "weight loss", "bmi", "体重"]),
    ("function", ["functional", "function", "mobility", "功能", "活动能力"]),
    ("recovery", ["recovery", "recovered", "康复", "恢复"]),
    ("infection", ["infection", "infections", "感染"]),
    ("fever", ["fever", "febrile", "发热", "发烧", "退热"]),
    ("satisfaction", ["satisfaction", "满意度"]),
    ("cost", ["cost", "costs", "费用", "成本"]),
    ("temperature", ["temperature", "气温", "温度"]),
]

# Population/setting concepts for fallback drafting (setting facet).
POPULATION_CONCEPTS = [
    "adult", "adults", "children", "child", "paediatric", "pediatric",
    "adolescent", "elderly", "older adults", "patients", "icu",
    "intensive care", "hospital", "clinic", "school", "students",
    "成人", "儿童", "老年", "患者", "医院", "重症", "学生", "社区",
]

_CHILD_SIGNALS = ["children", "child", "paediatric", "pediatric",
                  "adolescent", "adolescents", "infant", "infants",
                  "儿童", "小儿", "青少年", "患儿", "婴儿"]
_ADULT_SIGNALS = ["adult", "adults", "elderly", "older adults",
                  "成人", "成年", "老年"]
# A population signal is STRONG only when it describes the study's
# own sample: in the title, in a sample-describing sentence
# (participants/patients/enrolled/aged/...), or as a stated age
# range. A background mention ("evidence in children remains
# limited") in an adult trial whose sample is described by age
# alone must never auto-exclude the study — v3 did exactly that.
_SAMPLE_SENTENCE_MARKERS = ["participant", "patient", "enrolled", "recruited",
                            "sample", "included", "aged", "years old",
                            "参与者", "患者", "纳入", "样本", "入选", "岁", "例", "名"]


def _age_side(text):
    """'child'/'adult'/'mixed'/None from stated age ranges."""
    ages = []
    for m in re.finditer(r"aged?\s*(\d{1,3})\s*(?:to|-|–|—|至)\s*(\d{1,3})", text):
        ages.append((int(m.group(1)), int(m.group(2))))
    for m in re.finditer(r"(\d{1,3})\s*[-–—]\s*(\d{1,3})\s*(?:years|岁)", text):
        ages.append((int(m.group(1)), int(m.group(2))))
    for m in re.finditer(r"(\d{1,3})\s*(?:至|到|-)\s*(\d{1,3})\s*岁", text):
        ages.append((int(m.group(1)), int(m.group(2))))
    if not ages:
        return None
    lo = min(a for a, _ in ages)
    hi = max(b for _, b in ages)
    if hi < 18:
        return "child"
    if lo >= 18:
        return "adult"
    return "mixed"


def _population_side(record):
    """Population side from title+abstract.

    Returns 'child'/'adult' (strong, sample-describing evidence),
    'mixed', 'weak_child'/'weak_adult' (background mention only —
    the population rule queues these instead of excluding), or
    'unstated'.
    """
    title = record["title"].lower()
    abstract = record["abstract"].lower()
    text = title + " " + abstract

    def strong(signals):
        if any(_pat(t).search(title) for t in signals):
            return True
        for sent in re.split(r"(?<=[.。])\s+|\n+", abstract):
            if any(_pat(t).search(sent) for t in signals) and \
                    any(mk in sent for mk in _SAMPLE_SENTENCE_MARKERS):
                return True
        return False

    def weak(signals):
        return any(_pat(t).search(text) for t in signals)

    child_s, adult_s = strong(_CHILD_SIGNALS), strong(_ADULT_SIGNALS)
    age = _age_side(text)
    if age == "child":
        child_s = True
    elif age == "adult":
        adult_s = True
    elif age == "mixed":
        return "mixed"
    if child_s and adult_s:
        return "mixed"
    if child_s:
        return "child"
    if adult_s:
        return "adult"
    if weak(_CHILD_SIGNALS) and weak(_ADULT_SIGNALS):
        return "mixed"
    if weak(_CHILD_SIGNALS):
        return "weak_child"
    if weak(_ADULT_SIGNALS):
        return "weak_adult"
    return "unstated"

# Generic fallback concepts when the question is outside the lexicon
# domain: content words of the question become exposure concepts.
_STOPWORDS = set(
    "the a an of for in on and or to with by from at as is are was were be "
    "been does do did can could should would what which who how when where "
    "effect effects impact influence role study studies research review "
    "systematic evidence using based among between during after before "
    "是否 能否 影响 作用 研究 综述 系统 文献 效果".split())

_NEGATORS_BEFORE = ["no", "not", "without", "absence of", "lack of", "lacking",
                    "never", "none", "non", "无", "没有", "未", "不含", "缺乏", "非"]
# After-negators are MEASUREMENT negations only. Bare "was not" must
# not appear here: "the temperature difference was not significant"
# reports a measured null effect, not an absent outcome.
_NEGATORS_AFTER = ["not measured", "not assessed", "not reported",
                   "not included", "not analysed", "not analyzed",
                   "not collected", "not obtained", "not examined",
                   "未测量", "未报告", "未纳入", "未分析", "未收集"]

# A negated facet hit whose sentence carries null-effect language
# ("no significant effect on temperature") negates the EFFECT, not
# the facet's presence: the outcome was measured and found null.
# Excluding such studies would bias the synthesis toward positive
# results. Measurement-negation language overrides the rescue.
_NULL_EFFECT_MARKERS = ["significant", "effect", "difference", "differ",
                        "association", "associated", "change", "impact",
                        "显著", "差异", "效应", "关联", "变化", "影响"]
_MEASUREMENT_NEGATION_MARKERS = [
    "not measured", "not analysed", "not analyzed", "not assessed",
    "not reported", "not collected", "not obtained", "not examined",
    "no data", "未测量", "未分析", "未报告", "未收集", "无数据"]


def _is_null_effect_sentence(sentence):
    s = (sentence or "").lower()
    if any(m in s for m in _MEASUREMENT_NEGATION_MARKERS):
        return False
    return any(m in s for m in _NULL_EFFECT_MARKERS)

DESIGN_SIGNALS = [
    ("randomized", ["randomly assigned", "randomized", "randomised", "rct",
                    "随机对照", "随机分组"]),
    ("quasi_experimental", ["before-after", "before and after", "difference-in-differences",
                            "matched control", "quasi-experimental", "准实验", "前后对照"]),
    ("field_measurement", ["field measurement", "measured in situ", "sensor",
                           "monitoring station", "field experiment", "实测", "监测站", "现场测量"]),
    ("observational", ["cohort", "cross-sectional", "observational", "survey",
                       "观察性", "横断面", "队列"]),
    ("modelling", ["simulation", "modelled", "modeled", "modeling", "modelling",
                   "cfd", "envi-met", "模拟", "建模", "数值模拟"]),
    ("review", ["systematic review", "meta-analysis", "literature review",
                "narrative review", "系统综述", "荟萃分析", "文献综述"]),
    ("editorial", ["editorial", "commentary", "opinion", "社论", "述评"]),
    ("lab_experiment", ["greenhouse experiment", "growth chamber", "laboratory experiment",
                        "wind tunnel", "温室实验", "实验室", "风洞"]),
    ("animal", ["rat", "rats", "mouse", "mice", "animal model", "大鼠", "小鼠", "动物实验"]),
]


def _term_pattern(term):
    term = term.strip().lower()
    if re.search(r"[一-鿿]", term):
        return re.compile(re.escape(term))
    return re.compile(r"(?<![a-z0-9])" + re.escape(term) + r"s?(?![a-z0-9])")


_PATTERN_CACHE = {}


def _pat(term):
    if term not in _PATTERN_CACHE:
        _PATTERN_CACHE[term] = _term_pattern(term)
    return _PATTERN_CACHE[term]


def _is_boundary(text, i):
    """Sentence boundary at i: '.', '。' or newline — but a '.' between
    two digits is a decimal point (1.8 °C), never a boundary."""
    ch = text[i]
    if ch in "。\n":
        return True
    if ch == ".":
        prev = text[i - 1] if i > 0 else ""
        nxt = text[i + 1] if i + 1 < len(text) else ""
        return not (prev.isdigit() and nxt.isdigit())
    return False


def _sentence_at(text, pos):
    start = 0
    for i in range(pos - 1, -1, -1):
        if _is_boundary(text, i):
            start = i + 1
            break
    end = len(text)
    for i in range(pos, len(text)):
        if _is_boundary(text, i):
            end = i + 1
            break
    return text[start:end].strip()


def _is_negated(text_low, mstart, mend):
    window_before = text_low[max(0, mstart - 40):mstart]
    for neg in _NEGATORS_BEFORE:
        if re.search(r"[一-鿿]", neg):
            if neg in window_before[-8:]:
                return True
        elif re.search(r"(?<![a-z])" + re.escape(neg) + r"(?![a-z])[^.;]{0,24}$",
                       window_before):
            return True
    window_after = text_low[mend:mend + 30]
    for neg in _NEGATORS_AFTER:
        if neg in window_after:
            return True
    return False


def find_hits(text, terms):
    """Return list of {term, negated, sentence} for non-overlapping hits."""
    if not text:
        return []
    low = text.lower()
    hits = []
    occupied = []
    for term in sorted(terms, key=len, reverse=True):
        for m in _pat(term).finditer(low):
            if any(m.start() < e and m.end() > s for s, e in occupied):
                continue
            occupied.append((m.start(), m.end()))
            hits.append({
                "term": term,
                "negated": _is_negated(low, m.start(), m.end()),
                "sentence": _sentence_at(text, m.start())[:280],
            })
    return hits


def facet_evidence(record, facet_terms, min_distinct=1):
    """Judge one facet on title+abstract. Returns polarity + evidence.

    min_distinct > 1 (fallback-vocabulary strict screener): presence
    needs that many DISTINCT terms, or a title hit — a single shared
    question word is weak evidence outside the built-in lexicon.
    """
    title_hits = find_hits(record["title"], facet_terms)
    abs_hits = find_hits(record["abstract"], facet_terms)
    hits = title_hits + abs_hits
    present = [h for h in hits if not h["negated"]]
    # null-effect rescue: a negated hit in a null-effect sentence
    # ("no significant effect on temperature") evidences a measured
    # null result, not an absent facet.
    rescued = [h for h in hits if h["negated"]
               and _is_null_effect_sentence(h["sentence"])]
    negated = [h for h in hits if h["negated"] and h not in rescued]
    present = present + rescued
    if present:
        distinct = {h["term"] for h in present}
        title_present = any(not h["negated"] or h in rescued
                            for h in title_hits)
        if len(distinct) < min_distinct and not title_present:
            return {"polarity": "absent", "strength": 0.0,
                    "hits": hits, "anchor": "",
                    "weak_single_term": sorted(distinct)}
        strength = 1.0 if title_present \
            else (0.75 if len(present) >= 2 else 0.6)
        return {"polarity": "present", "strength": strength,
                "hits": hits, "anchor": present[0]["sentence"]}
    if negated:
        return {"polarity": "negated", "strength": 0.0,
                "hits": hits, "anchor": negated[0]["sentence"]}
    if not record["abstract"]:
        return {"polarity": "cannot_judge", "strength": 0.0,
                "hits": [], "anchor": ""}
    return {"polarity": "absent", "strength": 0.0, "hits": [], "anchor": ""}


# Designs that hard-exclusion rules target. A primary study routinely
# CITES reviews/animal work in its background ("Previous systematic
# reviews suggest..."); an abstract mention alone must not reclassify
# it. For these designs a body-text signal counts only in a
# self-describing sentence (this/we/our/本研究/本文...).
_GUARDED_DESIGNS = {"review", "editorial", "animal"}
_SELF_REF_MARKERS = ["this ", "we ", "our ", "the present", "本研究", "本文",
                     "我们", "本综述", "该综述", "本荟萃", "该研究", "本试验",
                     "本研究为", "采用", "conducted", "were randomly",
                     "were assigned", "were allocated"]


def _design_in_text(text, self_ref_only=False):
    """First design signal in text, honouring the guarded-design rule.

    With self_ref_only, every design (not just the guarded ones)
    must appear in a self-describing sentence — used for abstract
    text, where a background citation ("Randomized trials are
    lacking; we conducted a cohort study") must not reclassify the
    study's own design.
    """
    for name, signals in DESIGN_SIGNALS:
        for s in signals:
            m = _pat(s).search(text)
            if not m:
                continue
            if self_ref_only or name in _GUARDED_DESIGNS:
                sentence = _sentence_at(text, m.start())
                if not any(marker in sentence for marker in _SELF_REF_MARKERS):
                    continue
                return name, s
            return name, s
    return None, None


def detect_design(record):
    declared = record["type"].lower()
    for name, signals in DESIGN_SIGNALS:
        for s in signals:
            if _pat(s).search(declared):
                return name, f"type field declares '{record['type']}'"
    title = record["title"].lower()
    for name, signals in DESIGN_SIGNALS:
        for s in signals:
            if _pat(s).search(title):
                return name, f"signal '{s}' in title"
    # Methods text describes the study's own design; abstract text
    # routinely cites other designs in its background. Methods
    # therefore outranks abstract, and abstract signals must be
    # self-describing before a bare abstract mention counts.
    methods = (record.get("methods") or "").lower()
    if methods:
        name, s = _design_in_text(methods)
        if name:
            return name, f"signal '{s}' in methods"
    abstract = (record.get("abstract") or "").lower()
    if abstract:
        name, s = _design_in_text(abstract, self_ref_only=True)
        if name:
            return name, f"self-describing signal '{s}' in abstract"
        name, s = _design_in_text(abstract)
        if name:
            return name, f"signal '{s}' in abstract"
    body = " ".join([record["abstract"], record.get("full_text", "")]).lower()
    if body.strip():
        name, s = _design_in_text(body, self_ref_only=True)
        if name:
            return name, f"self-describing signal '{s}' in record text"
    return "not_stated", "no design signal in provided material"


# ---------------------------------------------------------------- protocol

def _question_terms(question):
    latin = re.findall(r"[a-z][a-z\-]{2,}", question.lower())
    cjk_chunks = re.findall(r"[一-鿿]{2,}", question)
    terms = [w for w in latin if w not in _STOPWORDS]
    for chunk in cjk_chunks:
        for i in range(len(chunk) - 1):
            bg = chunk[i:i + 2]
            if bg not in _STOPWORDS:
                terms.append(bg)
    return sorted(set(terms))


def draft_protocol(question, task_text, records, overrides=None):
    """Draft the executable protocol. Every drafted rule quotes its source."""
    overrides = overrides or {}
    corpus_text = " ".join((r["title"] + " " + r["abstract"]).lower()
                           for r in records)
    facets = {}
    for facet in FACETS:
        core = list(LEXICON[facet]["core"])
        expanded = list(LEXICON[facet]["expanded"])
        # corpus corroboration: keep lexicon terms seen in the corpus,
        # but never drop a core term just because this corpus is small.
        seen_core = [t for t in core if _pat(t).search(corpus_text)]
        facets[facet] = {
            "core_terms": core,
            "expanded_terms": expanded,
            "corroborated_core_terms": seen_core,
        }
    qterms = _question_terms(question)
    # The built-in lexicon is domain-specific (environment/health).
    # A single shared outcome word ("temperature" in a fever trial
    # question) must not trigger the whole urban-green vocabulary and
    # exclude every record on exposure. Coverage requires an exposure
    # hit, or hits in at least two facets.
    facet_hits = {
        f: any(_pat(t).search(question.lower())
               for t in LEXICON[f]["core"] + LEXICON[f]["expanded"])
        for f in FACETS}
    lexicon_covered = facet_hits["exposure"] or sum(facet_hits.values()) >= 2
    fallback_vocabulary = False
    if not lexicon_covered and qterms:
        fallback_vocabulary = True
        # Outside the built-in lexicon domain: draft each facet from
        # the question itself. Outcome concepts and population
        # concepts named in the question become the outcome/setting
        # facets (an empty outcome facet would leave the outcome
        # untested at screening and unextractable afterwards); the
        # remaining content words become the exposure facet. The
        # agent can still correct any of this via __protocol__.
        qlow = question.lower()
        outcome_terms = []
        triggered = set()
        for _name, terms in OUTCOME_CONCEPTS:
            # a concept named in the question in either language
            # brings its full bilingual vocabulary: an English
            # "mortality" question must still retrieve 死亡率
            if any(_pat(t).search(qlow) for t in terms):
                outcome_terms.extend(terms)
                triggered.add(_name)
        # Complementary outcome concepts measure the same endpoint
        # from the other side (survival = 1 - mortality; fever
        # duration is a body-temperature outcome). A study reporting
        # only the complement must not fall to E-outcome-absent.
        _COMPLEMENTS = {"mortality": "survival", "survival": "mortality",
                        "fever": "temperature", "temperature": "fever"}
        concept_terms = dict(OUTCOME_CONCEPTS)
        for name in list(triggered):
            comp = _COMPLEMENTS.get(name)
            if comp and comp not in triggered:
                outcome_terms.extend(concept_terms[comp])
        _SETTING_SYN = {"adult": ["成人", "成年"], "adults": ["成人", "成年"],
                        "children": ["儿童"], "child": ["儿童"],
                        "elderly": ["老年"], "patients": ["患者"],
                        "hospital": ["医院"], "students": ["学生"],
                        "成人": ["adult", "adults"], "儿童": ["children", "child"],
                        "老年": ["elderly"], "患者": ["patients"],
                        "医院": ["hospital"], "学生": ["students"]}
        setting_terms = [t for t in POPULATION_CONCEPTS
                         if _pat(t).search(qlow)]
        setting_terms += [s for t in list(setting_terms)
                          for s in _SETTING_SYN.get(t, [])]
        reserved = set(outcome_terms) | set(setting_terms)
        exposure_terms = [t for t in qterms
                          if t not in reserved
                          and not any(t in r or r in t for r in reserved)]
        if not exposure_terms:
            exposure_terms = qterms
        # bilingual intervention synonyms as EXPANDED terms: a
        # Chinese record of an English-question review (早期活动 for
        # early mobilization) must at least reach the disagreement
        # queue via screener B instead of being silently excluded
        _SYN = {"mobilization": ["早期活动", "活动"], "mobilisation": ["早期活动"],
                "exercise": ["运动", "锻炼"], "rehabilitation": ["康复"],
                "training": ["训练"], "therapy": ["治疗", "疗法"],
                "intervention": ["干预"], "nursing": ["护理"],
                "ventilation": ["通气"], "education": ["教育"],
                "counselling": ["咨询"], "counseling": ["咨询"],
                "diet": ["饮食"], "vaccination": ["疫苗", "接种"],
                "screening": ["筛查"], "surgery": ["手术"],
                "活动": ["mobilization", "activity"], "运动": ["exercise"],
                "康复": ["rehabilitation"], "干预": ["intervention"],
                "护理": ["nursing"], "治疗": ["therapy", "treatment"],
                "疫苗": ["vaccination", "vaccine"], "筛查": ["screening"]}
        expanded_syn = sorted({s for t in exposure_terms
                               for s in _SYN.get(t, [])})
        facets["exposure"] = {"core_terms": exposure_terms,
                              "expanded_terms": expanded_syn,
                              "corroborated_core_terms": exposure_terms}
        facets["setting"] = {"core_terms": setting_terms, "expanded_terms": [],
                             "corroborated_core_terms": setting_terms}
        facets["outcome"] = {"core_terms": outcome_terms, "expanded_terms": [],
                             "corroborated_core_terms": outcome_terms}

    rules = []
    text = task_text or ""
    # year bounds stated in the task text (single bounds and ranges,
    # Chinese and English phrasings, 19xx and 20xx)
    year_min = year_max = None
    year_source = ""
    range_patterns = [
        r"((?:19|20)\d{2})\s*年\s*(?:至|到|-|—|–|~)\s*((?:19|20)\d{2})\s*年",
        r"(?:from|between)\s+((?:19|20)\d{2})\s+(?:to|and)\s+((?:19|20)\d{2})",
        r"((?:19|20)\d{2})\s*[-—–~]\s*((?:19|20)\d{2})",
    ]
    for pat in range_patterns:
        mr = re.search(pat, text)
        if mr:
            year_min, year_max = int(mr.group(1)), int(mr.group(2))
            if year_min > year_max:
                year_min, year_max = year_max, year_min
            year_source = _sentence_at(text, mr.start())[:200]
            break
    if year_min is None:
        m = re.search(r"(?:纳入|since|from|after)\s*((?:19|20)\d{2})", text)
        m2 = re.search(r"((?:19|20)\d{2})\s*年(?:以来|起|之后|以后)", text)
        m4 = re.search(r"((?:19|20)\d{2})\s*(?:onwards|or later)", text)
        hit = m2 or m4 or m
        if hit:
            year_min = int(hit.group(1))
            year_source = _sentence_at(text, hit.start())[:200]
    if year_max is None:
        m3 = re.search(r"(?:before|截至|至)\s*((?:19|20)\d{2})", text)
        if m3:
            year_max = int(m3.group(1))
            year_source = year_source or _sentence_at(text, m3.start())[:200]
    if year_min:
        rules.append({"id": "E-year-min", "kind": "exclude", "hard": True,
                      "check": "year_min", "value": year_min,
                      "source": year_source})
    if year_max:
        rules.append({"id": "E-year-max", "kind": "exclude", "hard": True,
                      "check": "year_max", "value": year_max,
                      "source": year_source})
    # design-type exclusions stated in the task text
    type_excludes = [
        ("E-review", "review", ["排除综述", "不纳入综述", "综述不纳入", "排除系统综述",
                                "不纳入系统综述", "排除荟萃分析", "exclude review",
                                "exclude reviews", "exclude systematic review",
                                "exclude systematic reviews", "exclude meta-analysis",
                                "reviews excluded",
                                "primary studies only", "只纳入原始研究", "仅原始研究"]),
        ("E-editorial", "editorial", ["排除社论", "不纳入社论", "exclude editorial",
                                      "editorials excluded"]),
        ("E-animal", "animal", ["排除动物", "不纳入动物", "动物研究不纳入",
                                "exclude animal", "animal studies excluded"]),
        ("E-lab", "lab_experiment", ["排除实验室", "不纳入实验室", "实验室研究不纳入",
                                     "exclude laboratory", "exclude lab",
                                     "lab studies excluded",
                                     "排除温室", "field studies only", "仅现场研究"]),
    ]
    low = text.lower()
    for rid, design, phrases in type_excludes:
        for p in phrases:
            if p.lower() in low:
                rules.append({"id": rid, "kind": "exclude", "hard": True,
                              "check": "design", "value": design,
                              "source": _sentence_at(text, low.find(p.lower()))[:200]})
                break
    # language restriction stated in the task text (zh_en tested
    # before zh-only: "中英文文献" contains "中文文献")
    if re.search(r"english only|仅英文|只纳入英文|英文文献", low):
        rules.append({"id": "E-language", "kind": "exclude", "hard": True,
                      "check": "language", "value": "en",
                      "source": "task text states English-only"})
    elif re.search(r"chinese and english|中英文|中文和英文", low):
        rules.append({"id": "E-language", "kind": "exclude", "hard": True,
                      "check": "language", "value": "zh_en",
                      "source": "task text states Chinese and English only"})
    elif re.search(r"chinese only|仅中文|只纳入中文|中文文献", low):
        rules.append({"id": "E-language", "kind": "exclude", "hard": True,
                      "check": "language", "value": "zh",
                      "source": "task text states Chinese-only"})
    # design-INCLUSION restrictions ("仅纳入随机对照试验" / "RCTs only"):
    # without this rule a cohort study passed an RCT-only review.
    # The trigger must state a RESTRICTION: a bare mention
    # ("纳入随机对照试验和队列研究等原始研究") lists eligible designs,
    # it does not restrict to one — v3's bare-phrase trigger
    # hard-excluded every cohort study in such a review.
    design_inclusions = [
        ("randomized", ["仅纳入随机对照", "只纳入随机对照", "仅纳入随机",
                        "只纳入随机", "仅随机对照", "只随机对照",
                        "限于随机对照", "限定随机对照", "随机对照试验限定",
                        "randomized controlled trials only",
                        "randomised controlled trials only",
                        "rcts only", "only randomized", "only randomised",
                        "only rcts", "randomized trials only",
                        "restricted to randomized", "restricted to randomised"]),
        ("quasi_experimental", ["仅纳入准实验", "只纳入准实验"]),
    ]
    _OTHER_DESIGN_WORDS = ["队列", "观察性", "准实验", "横断面", "cohort",
                           "observational", "quasi", "cross-sectional",
                           "case-control", "病例对照"]
    for design_value, phrases in design_inclusions:
        for p in phrases:
            if p.lower() in low:
                source = _sentence_at(text, low.find(p.lower()))[:200]
                # "仅纳入随机对照试验和队列研究" names a second
                # eligible design in the same sentence: not an
                # RCT-only restriction.
                if any(w in source.lower() for w in _OTHER_DESIGN_WORDS):
                    break
                rules.append({"id": "E-design-inclusion", "kind": "exclude",
                              "hard": True, "check": "design_inclusion",
                              "value": design_value,
                              "source": source})
                break
    # population restrictions ("仅纳入成人" / "排除儿童研究" / adults only)
    if re.search(r"仅纳入成人|只纳入成人|仅成人|排除儿童|不纳入儿童|"
                 r"儿童研究不纳入|adults only|adult patients only|"
                 r"exclude children|children excluded|exclude paediatric|"
                 r"exclude pediatric", low):
        rules.append({"id": "E-population", "kind": "exclude", "hard": True,
                      "check": "population", "value": "adults_only",
                      "source": "task text restricts the population to adults"})
    elif re.search(r"仅纳入儿童|只纳入儿童|仅儿童|排除成人|不纳入成人|"
                   r"children only|paediatric only|pediatric only|"
                   r"exclude adults", low):
        rules.append({"id": "E-population", "kind": "exclude", "hard": True,
                      "check": "population", "value": "children_only",
                      "source": "task text restricts the population to children"})

    # facet-presence inclusion rules (the PEO core)
    for facet in FACETS:
        if facets[facet]["core_terms"]:
            rules.append({"id": f"I-{facet}", "kind": "include", "hard": False,
                          "check": "facet_present", "value": facet,
                          "source": f"PEO facet '{facet}' drafted from research question"})

    protocol = {
        "framework": "PEO (Population/setting, Exposure, Outcome)",
        "research_question": question,
        "facets": facets,
        "rules": rules,
        "fallback_vocabulary": fallback_vocabulary,
        "tie_break": ("hard exclusion wins; otherwise provisional include "
                      "(retrieve for full text) with low confidence"),
        "pass2_predicates": ["outcome_measured", "comparator_present",
                             "setting_matches"],
        "drafted_by": "script (read-only draft; correct via __protocol__)",
    }
    protocol = apply_protocol_overrides(protocol, overrides)
    protocol["protocol_hash"] = _hash(protocol)
    return protocol


def _hash(obj):
    blob = json.dumps({k: v for k, v in obj.items() if k != "protocol_hash"},
                      ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


def apply_protocol_overrides(protocol, overrides):
    if not overrides:
        return protocol
    audit = protocol.setdefault("override_audit", [])
    for facet, terms in (overrides.get("facet_keywords") or {}).items():
        if facet in protocol["facets"]:
            old = protocol["facets"][facet]["core_terms"]
            protocol["facets"][facet]["core_terms"] = list(terms)
            audit.append({"change": f"facet_keywords.{facet}",
                          "from": old, "to": list(terms)})
    for facet, terms in (overrides.get("facet_keywords_add") or {}).items():
        if facet in protocol["facets"]:
            cur = protocol["facets"][facet]["core_terms"]
            protocol["facets"][facet]["core_terms"] = sorted(set(cur) | set(terms))
            audit.append({"change": f"facet_keywords_add.{facet}", "added": list(terms)})
    for facet, terms in (overrides.get("facet_keywords_remove") or {}).items():
        if facet in protocol["facets"]:
            cur = protocol["facets"][facet]["core_terms"]
            protocol["facets"][facet]["core_terms"] = [t for t in cur if t not in terms]
            audit.append({"change": f"facet_keywords_remove.{facet}", "removed": list(terms)})
    remove = set(overrides.get("rules_remove") or [])
    if remove:
        protocol["rules"] = [r for r in protocol["rules"] if r["id"] not in remove]
        audit.append({"change": "rules_remove", "removed": sorted(remove)})
    for r in overrides.get("rules_add") or []:
        # Validate before appending: a malformed agent rule must be
        # rejected with an audit entry, never crash the pipeline.
        if (isinstance(r, dict) and r.get("id")
                and r.get("kind") in ("exclude", "include")
                and r.get("check") in ("year_min", "year_max", "design",
                                       "design_inclusion", "population",
                                       "language", "facet_present")
                and r.get("value") is not None):
            protocol["rules"].append(r)
            audit.append({"change": "rules_add", "added": r["id"]})
        else:
            audit.append({"change": "rules_add_rejected",
                          "rejected": (r.get("id") if isinstance(r, dict)
                                       else str(r)[:40]),
                          "reason": "rule needs id, kind, a known check "
                                    "and a value"})
    if "year_min" in overrides:
        protocol["rules"] = [r for r in protocol["rules"] if r["id"] != "E-year-min"]
        if overrides["year_min"]:
            protocol["rules"].append({"id": "E-year-min", "kind": "exclude",
                                      "hard": True, "check": "year_min",
                                      "value": int(overrides["year_min"]),
                                      "source": "agent override via __protocol__"})
        audit.append({"change": "year_min", "to": overrides["year_min"]})
    return protocol


# ---------------------------------------------------------------- screening

def _hard_exclusion(record, protocol, design):
    """Return (rule_id, reason) of the first firing hard rule, else None.

    Returns ("__unknown__", reason) when a year bound exists but the
    record reports no year: eligibility is unverifiable, which must
    surface as low confidence + adjudication queue, never as a
    silent high-confidence pass.
    """
    unknown = None
    for rule in protocol["rules"]:
        if rule.get("kind") != "exclude" or not rule.get("hard"):
            continue
        check, value = rule.get("check"), rule.get("value")
        if check in ("year_min", "year_max") and not record["year"]:
            unknown = ("__unknown__",
                       "publication year not reported; year bound "
                       "unverifiable from provided material")
            continue
        if check == "year_min" and record["year"] and record["year"] < int(value):
            return rule["id"], f"published {record['year']} before {value} bound"
        if check == "year_max" and record["year"] and record["year"] > int(value):
            return rule["id"], f"published {record['year']} after {value} bound"
        if check == "design" and design == value:
            return rule["id"], f"design '{design}' excluded by {rule['id']}"
        if check == "design_inclusion":
            if design == "not_stated":
                # design unverifiable from provided material: queue
                # for adjudication, never silently pass or exclude
                unknown = ("__unknown__",
                           f"study design not stated; the {value}-only "
                           "restriction is unverifiable from provided "
                           "material")
                continue
            if design != value:
                return rule["id"], (f"design '{design}' is outside the "
                                    f"{value}-only inclusion restriction")
        if check == "population":
            side = _population_side(record)
            if value == "adults_only" and side == "child":
                return rule["id"], ("child-population study outside the "
                                    "adults-only population restriction")
            if value == "children_only" and side == "adult":
                return rule["id"], ("adult-population study outside the "
                                    "children-only population restriction")
            # A background-only population mention is not sample
            # evidence: queue for adjudication with a provisional
            # include instead of hard-excluding on a citation.
            if value == "adults_only" and side == "weak_child":
                unknown = ("__unknown__",
                           "child population mentioned only outside a "
                           "sample-describing context; the adults-only "
                           "restriction is unverifiable from provided "
                           "material")
            if value == "children_only" and side == "weak_adult":
                unknown = ("__unknown__",
                           "adult population mentioned only outside a "
                           "sample-describing context; the children-only "
                           "restriction is unverifiable from provided "
                           "material")
        if check == "language":
            lang = (record["language"] or "").lower()
            if not lang:
                # infer from the record's own text: CJK presence -> zh
                text = record["title"] + " " + record["abstract"]
                lang = "zh" if re.search(r"[一-鿿]", text) else "en"
            is_en = lang.startswith("en") or "english" in lang or "英文" in lang
            is_zh = lang.startswith("zh") or "chinese" in lang or "中文" in lang
            if value == "en" and not is_en:
                return rule["id"], f"language '{record['language'] or lang}' outside English-only bound"
            if value == "zh" and not is_zh:
                return rule["id"], f"language '{record['language'] or lang}' outside Chinese-only bound"
            if value == "zh_en" and not (is_en or is_zh):
                return rule["id"], f"language '{record['language'] or lang}' outside zh/en bound"
    return unknown


def _screener_decision(record, protocol, expanded):
    """One screener's pass-1 decision with per-facet evidence."""
    design, design_basis = detect_design(record)
    hard = _hard_exclusion(record, protocol, design)
    year_unknown = bool(hard and hard[0] == "__unknown__")
    unknown_reason = hard[1] if year_unknown else ""
    if year_unknown:
        hard = None
    evidence = {}
    # In fallback-vocabulary mode both screeners would otherwise share
    # one vocabulary and never disagree (kappa 1.0, empty queue, no
    # adjudication prompt). The strict screener then requires >=2
    # distinct question terms (or a title hit); the expanded screener
    # accepts any single term — disagreements queue for the agent.
    for facet in FACETS:
        terms = list(protocol["facets"][facet]["core_terms"])
        if expanded:
            terms += list(protocol["facets"][facet]["expanded_terms"])
        if not terms:
            evidence[facet] = {"polarity": "not_applicable", "strength": 0.0,
                               "hits": [], "anchor": ""}
            continue
        # the >=2-distinct-terms strictness guards the EXPOSURE facet
        # (a single shared question word is weak exposure evidence);
        # outcome/setting concepts are specific terms, so one clear
        # hit (e.g. "mortality") is sufficient there
        min_distinct = 2 if (protocol.get("fallback_vocabulary")
                             and not expanded and facet == "exposure") else 1
        evidence[facet] = facet_evidence(record, terms,
                                         min_distinct=min_distinct)
    if hard:
        return {"decision": "exclude", "primary_reason": hard[0],
                "reason_text": hard[1], "evidence": evidence,
                "design": design, "design_basis": design_basis}
    # facet logic: exposure and outcome are core; setting is supportive
    core_facets = [f for f in ("exposure", "outcome")
                   if evidence[f]["polarity"] != "not_applicable"]
    negated_core = [f for f in core_facets if evidence[f]["polarity"] == "negated"]
    if negated_core:
        f = negated_core[0]
        return {"decision": "exclude", "primary_reason": f"E-{f}-negated",
                "reason_text": (f"{f} evidence is explicitly negated "
                                f"('{evidence[f]['anchor'][:120]}') — background/"
                                f"comparator material, not exposure evidence"),
                "evidence": evidence, "design": design, "design_basis": design_basis}
    absent_core = [f for f in core_facets if evidence[f]["polarity"] == "absent"]
    if absent_core:
        f = absent_core[0]
        return {"decision": "exclude", "primary_reason": f"E-{f}-absent",
                "reason_text": f"no {f} evidence in title/abstract under this screener's vocabulary",
                "evidence": evidence, "design": design, "design_basis": design_basis}
    cannot = [f for f in core_facets if evidence[f]["polarity"] == "cannot_judge"]
    if cannot:
        return {"decision": "include", "primary_reason": "I-cannot-judge-retrieve",
                "reason_text": "abstract missing; cannot judge "
                               + ",".join(cannot) + " — retrieve for full text",
                "evidence": evidence, "design": design, "design_basis": design_basis,
                "low_confidence": True}
    result = {"decision": "include", "primary_reason": "I-peo-met",
              "reason_text": "all core PEO facets present with non-negated evidence",
              "evidence": evidence, "design": design, "design_basis": design_basis}
    if year_unknown:
        result["low_confidence"] = True
        result["reason_text"] += ("; " + unknown_reason
                                  + " — queued for adjudication")
    return result


def cohens_kappa(pairs):
    """Cohen's kappa over (a, b) include/exclude pairs."""
    n = len(pairs)
    if n == 0:
        return None
    agree = sum(1 for a, b in pairs if a == b)
    po = agree / n
    pa_inc = sum(1 for a, _ in pairs if a == "include") / n
    pb_inc = sum(1 for _, b in pairs if b == "include") / n
    pe = pa_inc * pb_inc + (1 - pa_inc) * (1 - pb_inc)
    if pe >= 1.0:
        return 1.0
    return round((po - pe) / (1 - pe), 4)


def pass1_screen(records, protocol):
    """Dual-screen every record; conclude every verdict; return ledger."""
    ledger = []
    pairs = []
    queue = []
    for rec in records:
        a = _screener_decision(rec, protocol, expanded=False)
        b = _screener_decision(rec, protocol, expanded=True)
        pairs.append((a["decision"], b["decision"]))
        agree = a["decision"] == b["decision"]
        if agree:
            verdict = a["decision"]
            reason = a["primary_reason"] if verdict == "exclude" else "I-peo-met"
            reason_text = a["reason_text"]
            confidence = "high" if not a.get("low_confidence") else "low"
            status = "concluded"
        else:
            # declared tie-break: hard exclusion wins; else retrieve
            hard_side = None
            for side in (a, b):
                if side["decision"] == "exclude" and side["primary_reason"].startswith("E-") \
                        and "negated" not in side["primary_reason"] \
                        and "absent" not in side["primary_reason"]:
                    hard_side = side
            if hard_side:
                verdict, reason = "exclude", hard_side["primary_reason"]
                reason_text = hard_side["reason_text"] + " (tie-break: hard exclusion wins)"
            else:
                verdict, reason = "include", "I-disagreement-retrieve"
                reason_text = ("screeners disagree; provisional include per "
                               "declared tie-break (pass 1 errs toward retrieval)")
            confidence = "low"
            status = "provisional_disagreement"
            queue.append(rec["id"])
        entry = {
            "record_id": rec["id"],
            "title": rec["title"],
            "design": a["design"],
            "design_basis": a["design_basis"],
            "screener_a": {"decision": a["decision"], "reason": a["primary_reason"]},
            "screener_b": {"decision": b["decision"], "reason": b["primary_reason"]},
            "screeners_agree": agree,
            "pass1_verdict": verdict,
            "pass1_reason": reason,
            "pass1_reason_text": reason_text,
            "confidence": confidence,
            "status": status,
            "facet_evidence": {
                f: {"polarity": a["evidence"][f]["polarity"],
                    "anchor": a["evidence"][f]["anchor"]}
                for f in FACETS},
            "encoding_damage": rec.get("encoding_damage", False),
            "cluster_members": rec.get("cluster_members", [rec["id"]]),
        }
        ledger.append(entry)
    kappa = cohens_kappa(pairs)
    agreement = {
        "n": len(pairs),
        "agree": sum(1 for x, y in pairs if x == y),
        "disagree": sum(1 for x, y in pairs if x != y),
        "cohens_kappa": kappa,
        "kappa_interpretation": _kappa_label(kappa),
    }
    return ledger, agreement, queue


def _kappa_label(k):
    if k is None:
        return "not computable (no records)"
    if k >= 0.81:
        return "almost perfect agreement"
    if k >= 0.61:
        return "substantial agreement"
    if k >= 0.41:
        return "moderate agreement"
    if k >= 0.21:
        return "fair agreement"
    return "slight agreement — criteria vocabulary needs adjudication"


# ---------------------------------------------------------------- pass 2

_COMPARATOR_TERMS = ["control", "comparison", "compared with", "versus", "vs",
                     "baseline", "对照", "相比", "对比"]
_MEASURED_TERMS = ["measured", "measurement", "recorded", "observed", "monitored",
                   "sensors", "thermometer", "实测", "监测", "观测", "记录"]


def _full_text_of(rec):
    parts = [rec.get("full_text", ""), rec.get("methods", ""), rec.get("results", "")]
    return "\n".join(p for p in parts if p)


_EFFECT_SIGNAL_RE = re.compile(
    r"\d+(?:\.\d+)?\s*(?:°\s*c|℃|%|mmhg|mg/dl|mmol/l|kg|cm|points|分|倍)"
    r"|95%\s*ci|confidence interval|置信区间|p\s*[<=>]\s*0?\.\d+"
    r"|\b(?:or|hr|rr)\s*[:=]?\s*\d", re.I)
_DIRECTION_SIGNAL_TERMS = ["reduced", "increased", "decreased", "lowered",
                           "raised", "declined", "improved", "lower", "higher",
                           "greater", "fewer", "shorter", "longer", "worsened",
                           "降低", "升高", "下降", "上升", "减少", "增加", "改善",
                           "较低", "较高", "更低", "更高", "更少", "缩短", "延长"]


_COMPARATIVE_TERMS = ["compared", "versus", "vs", "difference", "differed",
                      "relative to", "than", "对照", "相比", "差异", "高于", "低于"]

_MEASURED_TERMS_EXTRA = ["collected", "obtained", "assessed", "evaluated",
                         "determined", "测定", "检测", "采集", "测量"]
_GROUP_CONTRAST_TERMS = ["control", "intervention", "treatment", "group",
                         "arm", "versus", "vs", "compared",
                         "对照", "干预", "组", "相比"]
_ANAPHORA_STARTS = ("it ", "this ", "these ", "the difference", "values ",
                    "该", "其", "差异", "结果显示", "结果表明")


def _split_sentences(text):
    parts = re.split(r"(?<=[.。])\s+|\n+", text or "")
    return [p.strip() for p in parts if p and p.strip()]


def _sentence_signal(s):
    """Measurement signal inside one sentence (see _outcome_measured)."""
    if (find_hits(s, _DIRECTION_SIGNAL_TERMS)
            or find_hits(s, _COMPARATIVE_TERMS)
            or find_hits(s, _MEASURED_TERMS + _MEASURED_TERMS_EXTRA)
            or re.search(r"95%\s*ci|confidence interval|置信区间|"
                         r"p\s*[<=>]\s*0?\.\d+|\b(?:or|hr|rr|smd)\s*[:=]?\s*\d",
                         s, re.I)):
        return True
    # Group-contrast numeric report ("Mortality was 8% in the
    # intervention group and 11% in the control group"): a numeric
    # value with unit plus group-contrast language is a measured
    # outcome even without a direction word.
    if _EFFECT_SIGNAL_RE.search(s) and find_hits(s, _GROUP_CONTRAST_TERMS):
        return True
    return False


def _outcome_measured(outcome_hits, evidence_text):
    """Outcome counts as measured only when the measurement signal
    CO-OCCURS with the outcome: a direction statement, a
    comparative, a ratio/CI/p-value, a measurement verb, or a
    group-contrast numeric report in the outcome's own sentence —
    or in an immediately following anaphoric sentence ("Temperature
    data were collected at all sites. Values were 2 °C lower.").
    Searching the whole evidence text for any numeric signal
    anywhere let a covariate mention pass ("station temperature
    averaged 31.2 °C" + an unrelated growth effect elsewhere): a
    bare absolute value with no direction/comparison/group
    contrast is context, not a measured outcome, and a following
    sentence about a different subject is not anaphora. A measured
    null ("no reduction ... p=0.62") still qualifies via its
    comparative/p-value signal."""
    live = [h for h in outcome_hits
            if not h["negated"] or _is_null_effect_sentence(h["sentence"])]
    if not live:
        return False, ""
    sentences = _split_sentences(evidence_text)
    live_sentences = {h["sentence"] for h in live}
    for i, s in enumerate(sentences):
        if s not in live_sentences:
            # outcome hit sentence may be truncated at 280 chars in
            # the hit record; fall back to prefix matching
            if not any(s.startswith(ls[:80]) or ls.startswith(s[:80])
                       for ls in live_sentences):
                continue
        if any(m in s.lower() for m in _MEASUREMENT_NEGATION_MARKERS):
            continue
        if _sentence_signal(s):
            return True, s
        # anaphoric continuation: the next sentence carries the
        # signal and refers back to this outcome
        if i + 1 < len(sentences):
            nxt = sentences[i + 1]
            if nxt.lower().startswith(_ANAPHORA_STARTS) \
                    and _sentence_signal(nxt) \
                    and not any(m in nxt.lower()
                                for m in _MEASUREMENT_NEGATION_MARKERS):
                return True, s + " " + nxt
    # hits whose sentence is not in the split (truncation edge):
    for h in live:
        s = h["sentence"]
        if any(m in s.lower() for m in _MEASUREMENT_NEGATION_MARKERS):
            continue
        if _sentence_signal(s):
            return True, s
    return False, live[0]["sentence"]


def pass2_screen(records_by_id, ledger, protocol, corpus_has_fulltext=True):
    """Apply full-text predicates to pass-1 includes. Concludes all.

    When NO record in the corpus carries full_text/methods/results
    material, the provided abstracts are the entire evidence base:
    predicates are then assessed at abstract level (and labelled as
    such) instead of concluding every record not-retrieved, which
    would empty the review despite eligible abstracts reporting
    measured effects. When some records do carry full text, records
    without it stay concluded not-retrieved, as before.
    """
    outcome_terms = (protocol["facets"]["outcome"]["core_terms"]
                     + protocol["facets"]["outcome"]["expanded_terms"])
    setting_terms = (protocol["facets"]["setting"]["core_terms"]
                     + protocol["facets"]["setting"]["expanded_terms"])
    for entry in ledger:
        if entry["pass1_verdict"] != "include":
            entry["final_verdict"] = "exclude"
            entry["final_stage"] = "pass1"
            entry["primary_reason"] = entry["pass1_reason"]
            continue
        rec = records_by_id[entry["record_id"]]
        ft = _full_text_of(rec)
        if not ft and corpus_has_fulltext:
            entry["final_verdict"] = "exclude"
            entry["final_stage"] = "not_retrieved"
            entry["primary_reason"] = "NR-full-text-unavailable"
            entry["pass2"] = {"retrieved": False,
                              "note": "no full_text/methods/results material "
                                      "provided; concluded not-retrieved, "
                                      "not excluded on merits"}
            continue
        if ft:
            level = "full_text"
            results_text = rec.get("results", "") or ft
            evidence_text = ft
        else:
            level = "abstract"
            results_text = rec.get("abstract", "")
            evidence_text = rec.get("abstract", "")
        # Setting is a study-level attribute: evidence in title or
        # abstract counts even when the methods/results text does
        # not repeat the setting word.
        setting_text = " ".join([rec["title"], rec.get("abstract", ""), ft])
        if not results_text:
            entry["final_verdict"] = "exclude"
            entry["final_stage"] = "not_retrieved"
            entry["primary_reason"] = "NR-full-text-unavailable"
            entry["pass2"] = {"retrieved": False,
                              "assessment_level": "abstract",
                              "note": "no abstract or full-text material "
                                      "provided; concluded not-retrieved, "
                                      "not excluded on merits"}
            continue
        outcome_hits = find_hits(results_text, outcome_terms) if outcome_terms else []
        if outcome_terms:
            outcome_measured, outcome_anchor = _outcome_measured(
                outcome_hits, evidence_text)
        else:
            outcome_measured, outcome_anchor = True, ""
        comparator_hits = find_hits(evidence_text, _COMPARATOR_TERMS)
        comparator_present = any(not h["negated"] for h in comparator_hits)
        setting_hits = find_hits(setting_text, setting_terms) if setting_terms else []
        setting_matches = (any(not h["negated"] for h in setting_hits)
                           if setting_terms else True)
        # Setting evidence ABSENT is not setting evidence CONTRADICTED.
        # A record silent on the population/setting (no setting hit,
        # no strong opposite-population sample evidence, no negated
        # setting hit) is unverifiable, not ineligible: it is queued
        # with a provisional include, exactly like unverifiable year
        # or design under a hard rule. Only contradiction excludes:
        # strong sample-describing evidence of the opposite age side,
        # or setting hits that are all negated.
        setting_contradicted = False
        if setting_terms and not setting_matches:
            if setting_hits and all(h["negated"] for h in setting_hits):
                setting_contradicted = True
            else:
                side = _population_side(rec)
                adult_setting = any(t in _ADULT_SIGNALS for t in setting_terms)
                child_setting = any(t in _CHILD_SIGNALS for t in setting_terms)
                if (adult_setting and side == "child") or \
                        (child_setting and side == "adult"):
                    setting_contradicted = True
        checks = {
            "retrieved": True,
            "assessment_level": level,
            "outcome_measured": bool(outcome_measured),
            "comparator_present": bool(comparator_present),
            "setting_matches": bool(setting_matches),
            "setting_contradicted": bool(setting_contradicted),
            "outcome_anchor": outcome_anchor,
        }
        entry["pass2"] = checks
        if outcome_terms and not outcome_measured:
            entry["final_verdict"] = "exclude"
            entry["final_stage"] = "pass2"
            entry["primary_reason"] = "E2-outcome-not-measured"
        elif setting_terms and not setting_matches and setting_contradicted:
            entry["final_verdict"] = "exclude"
            entry["final_stage"] = "pass2"
            entry["primary_reason"] = "E2-setting-mismatch"
        elif setting_terms and not setting_matches:
            entry["final_verdict"] = "include"
            entry["final_stage"] = "included"
            entry["primary_reason"] = "I-pass2-setting-unverified"
            entry["confidence"] = "low"
            entry["status"] = "provisional_setting_unverified"
            checks["setting_unverified"] = True
        else:
            entry["final_verdict"] = "include"
            entry["final_stage"] = "included"
            entry["primary_reason"] = "I-pass2-met"
    return ledger


def flow_counts(ingest_report, duplicates_removed, ledger):
    screened = len(ledger)
    pass1_excluded = sum(1 for e in ledger if e["pass1_verdict"] == "exclude")
    sought = screened - pass1_excluded
    not_retrieved = sum(1 for e in ledger if e.get("final_stage") == "not_retrieved")
    assessed = sought - not_retrieved
    pass2_excluded = sum(1 for e in ledger if e.get("final_stage") == "pass2")
    included = sum(1 for e in ledger if e.get("final_verdict") == "include")
    reasons = {}
    for e in ledger:
        if e.get("final_verdict") == "exclude":
            reasons[e["primary_reason"]] = reasons.get(e["primary_reason"], 0) + 1
    # Independent conservation recheck: both sides of every PRISMA
    # equation recomputed from the ledger/ingest counts and stored
    # numerically, so a reader (or verify) can see the actual
    # left/right values instead of trusting a boolean.
    recheck = {
        "identified = unprocessable + duplicates_removed + screened": (
            ingest_report["identified"],
            ingest_report["unprocessable"] + duplicates_removed + screened),
        "screened = pass1_excluded + sought_full_text": (
            screened, pass1_excluded + sought),
        "sought_full_text = not_retrieved + assessed_full_text": (
            sought, not_retrieved + assessed),
        "assessed_full_text = pass2_excluded + included": (
            assessed, pass2_excluded + included),
        "sum(exclusion_reasons) = pass1_excluded + pass2_excluded + not_retrieved": (
            sum(reasons.values()),
            pass1_excluded + pass2_excluded + not_retrieved),
    }
    return {
        "identified": ingest_report["identified"],
        "unprocessable": ingest_report["unprocessable"],
        "duplicates_removed": duplicates_removed,
        "screened": screened,
        "pass1_excluded": pass1_excluded,
        "sought_full_text": sought,
        "not_retrieved": not_retrieved,
        "assessed_full_text": assessed,
        "pass2_excluded": pass2_excluded,
        "included": included,
        "exclusion_reasons": reasons,
        "conservation_recheck": {
            eq: {"lhs": lhs, "rhs": rhs, "balanced": lhs == rhs}
            for eq, (lhs, rhs) in recheck.items()},
        "equations": {
            "identified = unprocessable + duplicates_removed + screened":
                ingest_report["identified"] == ingest_report["unprocessable"]
                + duplicates_removed + screened,
            "screened = pass1_excluded + sought_full_text":
                screened == pass1_excluded + sought,
            "sought_full_text = not_retrieved + assessed_full_text":
                sought == not_retrieved + assessed,
            "assessed_full_text = pass2_excluded + included":
                assessed == pass2_excluded + included,
            "sum(exclusion_reasons) = pass1_excluded + pass2_excluded + not_retrieved":
                sum(reasons.values()) == pass1_excluded + pass2_excluded + not_retrieved,
        },
    }
