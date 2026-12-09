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
_NEGATORS_AFTER = ["was not", "were not", "is not", "not measured",
                   "not assessed", "not reported", "not included",
                   "未测量", "未报告", "未纳入"]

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


def facet_evidence(record, facet_terms):
    """Judge one facet on title+abstract. Returns polarity + evidence."""
    title_hits = find_hits(record["title"], facet_terms)
    abs_hits = find_hits(record["abstract"], facet_terms)
    hits = title_hits + abs_hits
    present = [h for h in hits if not h["negated"]]
    negated = [h for h in hits if h["negated"]]
    if present:
        strength = 1.0 if (title_hits and any(not h["negated"] for h in title_hits)) \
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


def detect_design(record):
    text = " ".join([record["type"], record["title"], record["abstract"],
                     record["methods"]]).lower()
    declared = record["type"].lower()
    for name, signals in DESIGN_SIGNALS:
        for s in signals:
            if _pat(s).search(declared):
                return name, f"type field declares '{record['type']}'"
    for name, signals in DESIGN_SIGNALS:
        for s in signals:
            if _pat(s).search(text):
                return name, f"signal '{s}' in record text"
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
    lexicon_covered = any(
        _pat(t).search(question.lower())
        for f in FACETS for t in LEXICON[f]["core"] + LEXICON[f]["expanded"])
    if not lexicon_covered and qterms:
        # Outside the built-in lexicon domain: the question's own
        # content words become the exposure facet; setting/outcome
        # fall back to question bigrams split by position. The agent
        # is expected to correct this via __protocol__.
        facets["exposure"] = {"core_terms": qterms, "expanded_terms": [],
                              "corroborated_core_terms": qterms}
        facets["setting"] = {"core_terms": [], "expanded_terms": [],
                             "corroborated_core_terms": []}
        facets["outcome"] = {"core_terms": [], "expanded_terms": [],
                             "corroborated_core_terms": []}

    rules = []
    text = task_text or ""
    # year bounds stated in the task text
    m = re.search(r"(?:纳入|since|from|after)\s*(20\d{2})\s*(?:年以来|年起|onwards)?", text)
    m2 = re.search(r"(20\d{2})\s*年(?:以来|起|之后)", text)
    year_min = None
    if m2:
        year_min = int(m2.group(1))
    elif m:
        year_min = int(m.group(1))
    if year_min:
        rules.append({"id": "E-year-min", "kind": "exclude", "hard": True,
                      "check": "year_min", "value": year_min,
                      "source": _sentence_at(text, (m2 or m).start())[:200]})
    m3 = re.search(r"(?:before|截至|至)\s*(20\d{2})", text)
    if m3:
        rules.append({"id": "E-year-max", "kind": "exclude", "hard": True,
                      "check": "year_max", "value": int(m3.group(1)),
                      "source": _sentence_at(text, m3.start())[:200]})
    # design-type exclusions stated in the task text
    type_excludes = [
        ("E-review", "review", ["排除综述", "exclude review", "exclude reviews",
                                "primary studies only", "只纳入原始研究", "仅原始研究"]),
        ("E-editorial", "editorial", ["排除社论", "exclude editorial", "editorials excluded"]),
        ("E-animal", "animal", ["排除动物", "exclude animal", "animal studies excluded"]),
        ("E-lab", "lab_experiment", ["排除实验室", "exclude laboratory", "lab studies excluded",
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
    # language restriction stated in the task text
    if re.search(r"english only|仅英文|只纳入英文", low):
        rules.append({"id": "E-language", "kind": "exclude", "hard": True,
                      "check": "language", "value": "en",
                      "source": "task text states English-only"})
    elif re.search(r"chinese and english|中英文|中文和英文", low):
        rules.append({"id": "E-language", "kind": "exclude", "hard": True,
                      "check": "language", "value": "zh_en",
                      "source": "task text states Chinese and English only"})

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
        if isinstance(r, dict) and r.get("id"):
            protocol["rules"].append(r)
            audit.append({"change": "rules_add", "added": r["id"]})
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
    """Return (rule_id, reason) of the first firing hard rule, else None."""
    for rule in protocol["rules"]:
        if rule["kind"] != "exclude" or not rule.get("hard"):
            continue
        check, value = rule.get("check"), rule.get("value")
        if check == "year_min" and record["year"] and record["year"] < int(value):
            return rule["id"], f"published {record['year']} before {value} bound"
        if check == "year_max" and record["year"] and record["year"] > int(value):
            return rule["id"], f"published {record['year']} after {value} bound"
        if check == "design" and design == value:
            return rule["id"], f"design '{design}' excluded by {rule['id']}"
        if check == "language":
            lang = (record["language"] or "").lower()
            if lang:
                is_en = lang.startswith("en") or "english" in lang or "英文" in lang
                is_zh = lang.startswith("zh") or "chinese" in lang or "中文" in lang
                if value == "en" and not is_en:
                    return rule["id"], f"language '{record['language']}' outside English-only bound"
                if value == "zh_en" and not (is_en or is_zh):
                    return rule["id"], f"language '{record['language']}' outside zh/en bound"
    return None


def _screener_decision(record, protocol, expanded):
    """One screener's pass-1 decision with per-facet evidence."""
    design, design_basis = detect_design(record)
    hard = _hard_exclusion(record, protocol, design)
    evidence = {}
    for facet in FACETS:
        terms = list(protocol["facets"][facet]["core_terms"])
        if expanded:
            terms += list(protocol["facets"][facet]["expanded_terms"])
        if not terms:
            evidence[facet] = {"polarity": "not_applicable", "strength": 0.0,
                               "hits": [], "anchor": ""}
            continue
        evidence[facet] = facet_evidence(record, terms)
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
    return {"decision": "include", "primary_reason": "I-peo-met",
            "reason_text": "all core PEO facets present with non-negated evidence",
            "evidence": evidence, "design": design, "design_basis": design_basis}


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


def pass2_screen(records_by_id, ledger, protocol):
    """Apply full-text predicates to pass-1 includes. Concludes all."""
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
        if not ft:
            entry["final_verdict"] = "exclude"
            entry["final_stage"] = "not_retrieved"
            entry["primary_reason"] = "NR-full-text-unavailable"
            entry["pass2"] = {"retrieved": False,
                              "note": "no full_text/methods/results material "
                                      "provided; concluded not-retrieved, "
                                      "not excluded on merits"}
            continue
        results_text = rec.get("results", "") or ft
        outcome_hits = find_hits(results_text, outcome_terms) if outcome_terms else []
        outcome_measured = any(not h["negated"] for h in outcome_hits) and \
            bool(find_hits(ft, _MEASURED_TERMS)) if outcome_terms else True
        comparator_hits = find_hits(ft, _COMPARATOR_TERMS)
        comparator_present = any(not h["negated"] for h in comparator_hits)
        setting_hits = find_hits(ft, setting_terms) if setting_terms else []
        setting_matches = (any(not h["negated"] for h in setting_hits)
                           if setting_terms else True)
        checks = {
            "retrieved": True,
            "outcome_measured": bool(outcome_measured),
            "comparator_present": bool(comparator_present),
            "setting_matches": bool(setting_matches),
            "outcome_anchor": next((h["sentence"] for h in outcome_hits
                                    if not h["negated"]), ""),
        }
        entry["pass2"] = checks
        if outcome_terms and not outcome_measured:
            entry["final_verdict"] = "exclude"
            entry["final_stage"] = "pass2"
            entry["primary_reason"] = "E2-outcome-not-measured"
        elif setting_terms and not setting_matches:
            entry["final_verdict"] = "exclude"
            entry["final_stage"] = "pass2"
            entry["primary_reason"] = "E2-setting-mismatch"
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
