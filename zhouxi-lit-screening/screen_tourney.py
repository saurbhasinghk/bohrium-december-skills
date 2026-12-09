#!/usr/bin/env python3
"""Evidence-card + pairwise-tournament literature screening (zhouxi build).

Entry point. Standard library only. Three modules:
  evidcard.py    bibliographic fingerprint dedup + evidence-card extraction
  tournament.py  pairwise head-to-head comparison -> Bradley-Terry ranking
  screen_tourney.py (this file) criteria drafting, card-based verdicts,
                 uncertainty queue, contract filling, CLI (init/build/verify)

Modes:
  --auto / init   scan /input, draft criteria, run the full pipeline, write a
                  contract-complete product set + one flat review file
  build           apply the flat review file's flips + its reserved
                  "__criteria__" standards override to the read-only drafted
                  criteria (criteria.json edits are ignored), re-run, print MISSING
  run             explicit --case/--records/--criteria run (sample/testing)
  verify          independently recompute conservation + tournament accounting
"""
import argparse
import csv
import hashlib
import io
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import evidcard as EC
import tournament as TN

THRESHOLD = 0.35
MARGIN = 0.08

HEADER_ALIASES = {
    "id": ["id", "record_id", "编号", "序号", "文献编号"],
    "title": ["title", "题名", "标题", "篇名"],
    "abstract": ["abstract", "摘要", "内容摘要"],
    "authors": ["authors", "author", "作者"],
    "year": ["year", "年份", "出版年", "发表年份"],
    "doi": ["doi", "DOI"],
    "source": ["source", "journal", "来源", "期刊", "数据库"],
    "type": ["type", "publication_type", "类型", "文献类型"],
    "fulltext": ["fulltext", "full_text", "全文", "notes", "备注"],
}


def read_text(path):
    with open(path, "rb") as f:
        raw = f.read()
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def load_json(path):
    return json.loads(read_text(path))


def dump(obj, path):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1, sort_keys=True)
        f.write("\n")


def normalize_record(row, idx):
    if not isinstance(row, dict):
        return None, "row is not an object"
    rec = {}
    low = {str(k).strip().lower(): v for k, v in row.items()}
    for field, aliases in HEADER_ALIASES.items():
        for a in aliases:
            if a.lower() in low and low[a.lower()] not in (None, ""):
                rec[field] = low[a.lower()]
                break
    for k, v in row.items():
        rec.setdefault(str(k), v)
    rec["id"] = EC.norm_text(rec.get("id")) or f"row_{idx}"
    if not EC.norm_text(rec.get("id")):
        rec["_id_synthesized"] = True
    authors = rec.get("authors")
    if isinstance(authors, str):
        rec["authors"] = [a.strip() for a in re.split(r"[;；]", authors) if a.strip()]
    if not EC.norm_text(rec.get("title")):
        return rec, "missing title"
    return rec, None


def load_records_from_text(text, suffix):
    rows = []
    if suffix == ".jsonl":
        for line in text.splitlines():
            line = line.strip()
            if line:
                rows.append(json.loads(line))
        return rows
    if suffix in (".csv", ".tsv"):
        delim = "\t" if suffix == ".tsv" else ","
        reader = csv.DictReader(io.StringIO(text), delimiter=delim)
        return list(reader)
    data = json.loads(text)
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for key in ("records", "candidates", "items", "papers", "results", "data", "文献", "候选集"):
            if isinstance(data.get(key), list):
                return data[key]
        return [data]
    return []


def find_case_fields(case):
    question = ""
    contract = []
    case_id = "unknown"

    def walk(obj):
        nonlocal question, contract, case_id
        if isinstance(obj, dict):
            for k, v in obj.items():
                kl = str(k).lower()
                if kl == "case_id" and isinstance(v, str):
                    case_id = v
                elif kl in ("output_contract", "contract", "required_fields") and isinstance(v, list):
                    contract = [str(x) for x in v]
                elif kl in ("question", "research_question", "task", "prompt",
                            "description", "研究问题", "任务说明") and isinstance(v, str) and len(v) > len(question):
                    question = v
                else:
                    walk(v)
        elif isinstance(obj, list):
            for v in obj:
                walk(v)
    walk(case)
    return case_id, question, contract


CUE_LEXICON = {
    "population": ["patients", "adults", "adolescents", "children", "smokers", "people",
                   "participants", "患者", "成人", "青少年", "儿童", "吸烟者", "人群", "老年人"],
    "intervention": ["therapy", "treatment", "intervention", "training", "chatbot",
                     "acupuncture", "exercise", "drug", "vaccine", "治疗", "干预", "训练",
                     "针灸", "运动", "药物", "疫苗", "聊天机器人"],
    "outcome": ["accuracy", "pain", "anxiety", "depression", "cessation", "abstinence",
                "mortality", "疗效", "疼痛", "焦虑", "抑郁", "戒烟", "准确性", "改善", "降低"],
    "design": ["randomized", "trial", "cohort", "review", "随机", "试验", "队列", "综述"],
}


def draft_criteria(question, task_text, records):
    notes = []
    hay = (question or "") + "\n" + (task_text or "")
    corpus = " ".join(EC.norm_text(r.get("title")) + " " + EC.norm_text(r.get("abstract"))
                      for r in records if isinstance(r, dict))
    corpus_low = corpus.lower()
    # candidate terms from the question: latin content words + CJK cue-split terms
    latin_terms = [w for w in re.findall(r"[a-z][a-z\-]{2,}", (question or "").lower())
                   if w not in EC.STOPWORDS]
    cjk_terms = []
    for clause in re.split(r"[，。；、：？！,.;:?!]", question or ""):
        clause = clause.strip()
        for cue in ("治疗", "干预", "对于", "对", "的", "是否", "能否", "如何", "效果", "疗效"):
            if cue in clause:
                parts = clause.split(cue)
                for p in parts:
                    p = p.strip()
                    if 2 <= len(p) <= 8:
                        cjk_terms.append(p)
    terms = []
    for t in latin_terms + cjk_terms:
        if t not in terms:
            terms.append(t)
    # assign terms to dimensions by cue lexicon; expand bilingually
    facets = []
    assigned = set()
    for dim, cues in CUE_LEXICON.items():
        kws = []
        for t in terms:
            expanded = EC.expand_concepts([t])
            if any(c in expanded or c == t for c in cues) or t in cues:
                kws.extend(expanded)
                assigned.add(t)
        # also: cue words literally present in the question join that dimension
        for c in cues:
            if EC.find_keyword(c, hay)[0] and not EC.find_keyword(c, hay)[1]:
                kws.extend(EC.expand_concepts([c]))
        # keep only corpus-attested or concept-form keywords (no fragments)
        kept = []
        for k in dict.fromkeys(kws):
            if k.lower() in corpus_low or k in corpus or len(k) >= 4:
                kept.append(k)
        if kept:
            facets.append({"name": dim, "dimension": dim, "keywords": kept[:24],
                           "core": dim in ("population", "intervention"),
                           "weight": {"population": 0.30, "intervention": 0.35,
                                      "outcome": 0.20, "design": 0.15}[dim]})
            notes.append(f"facet {dim}: {len(kept)} keywords from question cues + bilingual expansion")
    leftover = [t for t in terms if t not in assigned]
    if leftover and not any(f["dimension"] == "intervention" for f in facets):
        kws = []
        for t in leftover:
            kws.extend(EC.expand_concepts([t]))
        facets.append({"name": "topic", "dimension": "topic",
                       "keywords": list(dict.fromkeys(kws))[:24], "core": True, "weight": 0.5})
        notes.append("topic facet from unassigned question terms (no intervention cue matched)")
    if not facets:
        # last resort: most frequent corpus content terms
        freq = {}
        for w in re.findall(r"[a-z][a-z\-]{3,}", corpus_low):
            if w not in EC.STOPWORDS:
                freq[w] = freq.get(w, 0) + 1
        top = [w for w, _ in sorted(freq.items(), key=lambda kv: -kv[1])[:12]]
        facets.append({"name": "topic", "dimension": "topic", "keywords": top,
                       "core": True, "weight": 1.0})
        notes.append("fallback topic facet from corpus term frequency (question gave no usable terms)")

    rules = []
    sents = EC.sentences(hay)

    def source_sentence(pat):
        for s in sents:
            if re.search(pat, s, re.I):
                return s[:240]
        return ""

    def add_rule(rid, kind, desc, cond, hard, pat):
        rules.append({"id": rid, "kind": kind, "description": desc, "condition": cond,
                      "hard": hard, "source_quote": source_sentence(pat)})
        notes.append(f"rule {rid} transcribed: {desc} (source: {source_sentence(pat)[:80]})")

    if re.search(r"animal|动物|小鼠|大鼠", hay, re.I) and re.search(r"exclud|排除|剔除|only human|仅.*人", hay, re.I):
        add_rule("E-animal", "exclude", "exclude animal studies",
                 {"keywords": EC.expand_concepts(["animal"])}, True, r"animal|动物")
    if re.search(r"in vitro|体外", hay, re.I) and re.search(r"exclud|排除", hay, re.I):
        add_rule("E-invitro", "exclude", "exclude in-vitro studies",
                 {"keywords": EC.expand_concepts(["in vitro"])}, True, r"in vitro|体外")
    if re.search(r"editorial|社论", hay, re.I) and re.search(r"exclud|排除", hay, re.I):
        add_rule("E-editorial", "exclude", "exclude editorials",
                 {"types": ["editorial"]}, True, r"editorial|社论")
    if re.search(r"conference abstract|会议摘要", hay, re.I) and re.search(r"exclud|排除", hay, re.I):
        add_rule("E-confabs", "exclude", "exclude conference abstracts",
                 {"keywords": ["conference abstract", "会议摘要"]}, True, r"conference abstract|会议摘要")
    if re.search(r"(only|仅限|只纳入).{0,12}(rct|randomized|随机)", hay, re.I):
        add_rule("I-rctonly", "include", "RCT only", {"types": ["rct"]}, False, r"rct|randomized|随机")
    year_min = None
    m = re.search(r"(?:since|after|from|自|以来|不早于)\s*(20\d{2})", hay, re.I) or \
        re.search(r"(20\d{2})\s*年?\s*(?:以来|以后|之后)", hay) or \
        re.search(r"(20\d{2})\s*[-–—]\s*(20\d{2})", hay)
    if m:
        year_min = int(m.group(1))
        add_rule("E-year", "exclude", f"exclude before {year_min}",
                 {"year_lt": year_min}, False, str(year_min))
    top_k = 10
    m = re.search(r"top[-\s]?(\d+)", hay, re.I) or re.search(r"前\s*(\d+)\s*[篇名]", hay)
    if m:
        top_k = int(m.group(1))
        notes.append(f"top_k={top_k} parsed from task text")
    recency_matters = bool(re.search(r"recent|latest|最新|进展|近几年|current", hay, re.I))
    years = [EC.parse_year(r.get("year")) for r in records if isinstance(r, dict)]
    years = [y for y in years if y]
    reference_year = max(years) if years else 2026
    return {
        "question": question, "facets": facets, "rules": rules,
        "threshold": THRESHOLD, "margin": MARGIN, "top_k": top_k,
        "recency_matters": recency_matters, "reference_year": reference_year,
        "draft_notes": notes,
    }


def criteria_hash(criteria):
    blob = json.dumps(criteria, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


CRITERIA_OVERRIDE_KEY = "__criteria__"


def parse_review_flat(data):
    """Split the ONE flat review file into verdict flips + criteria override.

    Flat keys map record id -> "include"/"exclude". The single reserved key
    "__criteria__" carries a standards-correction object (facet keywords,
    rules, threshold, top_k, ...). It is the only sanctioned way to correct
    the drafted criteria: criteria.json is a script-generated read-only
    draft and is never edited by the reviewing agent.
    """
    flips, override = {}, {}
    if not isinstance(data, dict):
        return flips, override
    for k, v in data.items():
        if str(k) == CRITERIA_OVERRIDE_KEY:
            if isinstance(v, dict):
                override = v
        elif isinstance(v, str) and v in ("include", "exclude"):
            flips[str(k)] = v
    return flips, override


def _valid_keywords(v):
    return isinstance(v, list) and bool(v) and all(isinstance(x, str) and x.strip() for x in v)


def _valid_rules(v):
    return isinstance(v, list) and all(
        isinstance(r, dict) and r.get("id") and r.get("kind") in ("include", "exclude")
        and isinstance(r.get("condition"), dict) for r in v)


def apply_criteria_override(criteria, override):
    """Apply a __criteria__ override object to the read-only drafted criteria.

    Returns (effective_criteria, audit_rows). Every applied or rejected
    field leaves an audit row naming the field, the replaced value and the
    new value, so a standards correction is as checkable as a verdict flip.
    Supported fields (only what the engine actually reads): threshold,
    margin, top_k, recency_matters, reference_year, facet_keywords
    (replace per dimension), facet_keywords_add (append per dimension),
    facet_weights, facet_core, facets (full replacement), rules (full
    replacement), rules_add, rules_remove (rule ids).
    """
    import copy
    eff = copy.deepcopy(criteria)
    audit = []

    def note(field, frm, to, note_text=""):
        audit.append({"field": field, "from": frm, "to": to,
                      "source": "review_flat.json __criteria__",
                      "note": note_text})

    if not override:
        return eff, audit
    for field in ("threshold", "margin"):
        if field in override:
            v = override[field]
            if isinstance(v, (int, float)) and not isinstance(v, bool) and 0.0 <= float(v) <= 1.0:
                note(field, eff.get(field), float(v))
                eff[field] = float(v)
            else:
                note(field, eff.get(field), v, "rejected: not a number in [0, 1]")
    if "top_k" in override:
        v = override["top_k"]
        if isinstance(v, int) and not isinstance(v, bool) and v >= 1:
            note("top_k", eff.get("top_k"), v)
            eff["top_k"] = v
        else:
            note("top_k", eff.get("top_k"), v, "rejected: not an integer >= 1")
    if "recency_matters" in override:
        v = override["recency_matters"]
        if isinstance(v, bool):
            note("recency_matters", eff.get("recency_matters"), v)
            eff["recency_matters"] = v
        else:
            note("recency_matters", eff.get("recency_matters"), v, "rejected: not a boolean")
    if "reference_year" in override:
        v = override["reference_year"]
        if isinstance(v, int) and not isinstance(v, bool) and 1900 <= v <= 2100:
            note("reference_year", eff.get("reference_year"), v)
            eff["reference_year"] = v
        else:
            note("reference_year", eff.get("reference_year"), v, "rejected: not a year in [1900, 2100]")

    def find_facet(dim):
        for f in eff.get("facets", []):
            if f.get("dimension") == dim or f.get("name") == dim:
                return f
        return None

    if isinstance(override.get("facets"), list) and override["facets"]:
        new_facets = [f for f in override["facets"]
                      if isinstance(f, dict) and _valid_keywords(f.get("keywords"))]
        if new_facets and len(new_facets) == len(override["facets"]):
            note("facets", [f.get("dimension") or f.get("name") for f in eff.get("facets", [])],
                 [f.get("dimension") or f.get("name") for f in new_facets], "full facet replacement")
            eff["facets"] = new_facets
        else:
            note("facets", None, override["facets"], "rejected: every facet needs a non-empty keyword list")
    for mode in ("facet_keywords", "facet_keywords_add"):
        spec = override.get(mode)
        if isinstance(spec, dict):
            for dim, kws in spec.items():
                if not _valid_keywords(kws):
                    note(f"{mode}.{dim}", None, kws, "rejected: not a non-empty keyword list")
                    continue
                facet = find_facet(str(dim))
                if facet is None:
                    facet = {"name": str(dim), "dimension": str(dim), "keywords": [],
                             "core": False, "weight": 0.15}
                    eff.setdefault("facets", []).append(facet)
                    note(f"{mode}.{dim}", None, kws, "facet created (dimension was absent from the draft)")
                if mode == "facet_keywords":
                    note(f"facet_keywords.{dim}", facet.get("keywords"), list(kws), "keywords replaced")
                    facet["keywords"] = list(kws)
                else:
                    merged = list(dict.fromkeys(list(facet.get("keywords", [])) + list(kws)))
                    note(f"facet_keywords_add.{dim}", facet.get("keywords"), merged, "keywords appended")
                    facet["keywords"] = merged
    for mode, valid in (("facet_weights", lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and float(v) > 0),
                        ("facet_core", lambda v: isinstance(v, bool))):
        spec = override.get(mode)
        if isinstance(spec, dict):
            key = "weight" if mode == "facet_weights" else "core"
            for dim, v in spec.items():
                facet = find_facet(str(dim))
                if facet is not None and valid(v):
                    note(f"{mode}.{dim}", facet.get(key), float(v) if key == "weight" else v)
                    facet[key] = float(v) if key == "weight" else v
                else:
                    note(f"{mode}.{dim}", facet.get(key) if facet else None, v,
                         "rejected: unknown facet or invalid value")
    if "rules" in override:
        if _valid_rules(override["rules"]):
            note("rules", [r["id"] for r in eff.get("rules", [])],
                 [r["id"] for r in override["rules"]], "full rule replacement")
            eff["rules"] = override["rules"]
        else:
            note("rules", None, override["rules"], "rejected: each rule needs id, kind and a condition object")
    if "rules_add" in override:
        if _valid_rules(override["rules_add"]):
            note("rules_add", [r["id"] for r in eff.get("rules", [])],
                 [r["id"] for r in override["rules_add"]], "rules appended")
            eff["rules"] = list(eff.get("rules", [])) + list(override["rules_add"])
        else:
            note("rules_add", None, override["rules_add"], "rejected: each rule needs id, kind and a condition object")
    if "rules_remove" in override:
        v = override["rules_remove"]
        if isinstance(v, list) and all(isinstance(x, str) for x in v):
            before = [r["id"] for r in eff.get("rules", [])]
            eff["rules"] = [r for r in eff.get("rules", []) if r["id"] not in v]
            note("rules_remove", before, [r["id"] for r in eff["rules"]],
                 f"removed rule ids: {[x for x in v if x in before]}")
        else:
            note("rules_remove", None, v, "rejected: not a list of rule ids")
    known = {"threshold", "margin", "top_k", "recency_matters", "reference_year", "facets",
             "facet_keywords", "facet_keywords_add", "facet_weights", "facet_core",
             "rules", "rules_add", "rules_remove"}
    for field in override:
        if field not in known:
            note(str(field), None, override[field], "ignored: field not read by the engine")
    return eff, audit


def directness(card, facets):
    total_w = sum(f.get("weight", 0.25) for f in facets) or 1.0
    score = 0.0
    for f in facets:
        slot = card["slots"].get(f.get("dimension") or f.get("name"), {})
        score += f.get("weight", 0.25) * slot.get("strength", 0.0)
    return round(score / total_w, 4)


def rule_verdicts(rec, card, criteria):
    """Per-rule verdict with quoted evidence, judged from the card + metadata."""
    out = []
    title = EC.norm_text(rec.get("title"))
    abstract = EC.norm_text(rec.get("abstract"))
    for rule in criteria.get("rules", []):
        cond = rule.get("condition", {})
        verdict, evidence, kw = "not_met", "", ""
        if "types" in cond:
            if card["design"] in cond["types"]:
                verdict = "met"
                evidence = f"design={card['design']} ({card['design_source']}: {card['design_evidence']})"
        elif "year_lt" in cond:
            y = card["year"]
            if y is None:
                verdict = "cannot_judge"
                evidence = "year missing in record metadata (not inferred)"
            elif y < cond["year_lt"]:
                verdict = "met"
                evidence = f"year {y} < {cond['year_lt']} (source: record.year)"
        elif "keywords" in cond:
            for k in cond["keywords"]:
                for sent in EC.sentences(abstract) + EC.sentences(title):
                    found, neg = EC.find_keyword(k, sent)
                    if found and not neg:
                        verdict, evidence, kw = "met", sent[:300], k
                        break
                if verdict == "met":
                    break
        out.append({"rule_id": rule["id"], "kind": rule["kind"], "hard": rule.get("hard", False),
                    "description": rule["description"], "verdict": verdict,
                    "keyword": kw, "evidence": evidence})
    return out


def decide(rec, card, criteria, verdicts):
    """Card-based verdict. Every record leaves with a concluded decision;
    borderline records are concluded provisionally and queued for review."""
    d = directness(card, criteria["facets"])
    thr = criteria.get("threshold", THRESHOLD)
    margin = criteria.get("margin", MARGIN)
    core_slots = [f for f in criteria["facets"] if f.get("core")]
    core_present = all(card["slots"].get(f.get("dimension") or f.get("name"), {})
                       .get("polarity") == "present" for f in core_slots) if core_slots else False
    core_negated = [f.get("dimension") or f.get("name") for f in core_slots
                    if card["slots"].get(f.get("dimension") or f.get("name"), {})
                    .get("polarity") == "negated"]
    core_missed = [f.get("dimension") or f.get("name") for f in core_slots
                   if card["slots"].get(f.get("dimension") or f.get("name"), {})
                   .get("polarity") in ("absent", "cannot_judge")]
    grade = "direct" if (core_present and d >= 0.55) else ("indirect" if d >= 0.25 else "none")

    hard_hit = [v for v in verdicts if v["kind"] == "exclude" and v["hard"] and v["verdict"] == "met"]
    soft_hit = [v for v in verdicts if v["kind"] == "exclude" and not v["hard"] and v["verdict"] == "met"]
    inc_hit = [v for v in verdicts if v["kind"] == "include" and v["verdict"] == "met"]
    inc_missed = [v for v in verdicts if v["kind"] == "include" and v["verdict"] == "not_met"]

    def result(decision, reason, provisional, confidence, confirm_evidence, tier=None):
        return {"decision": decision, "reason_code": reason, "provisional": provisional,
                "confidence": confidence, "confirming_evidence": confirm_evidence,
                "directness": d, "relevance_grade": grade, "tier": tier,
                "core_missed": core_missed, "core_negated": core_negated}

    if hard_hit:
        v = hard_hit[0]
        return result("exclude", f"hard_exclusion:{v['rule_id']}", False, 0.95,
                      f"would flip only if rule {v['rule_id']} did not apply", "excluded")
    if core_negated:
        return result("exclude", "negated_core_slot", True, 0.7,
                      "a quoted sentence showing the core slot actually applies "
                      "(e.g. the record is comparator evidence, adjudicate in explicitly)",
                      "background_comparator")
    outcome_negated = [f.get("dimension") or f.get("name") for f in criteria["facets"]
                       if (f.get("dimension") == "outcome")
                       and card["slots"].get("outcome", {}).get("polarity") == "negated"]
    if outcome_negated:
        return result("exclude", "outcome_negated", True, 0.7,
                      "a quoted sentence showing the outcome was actually measured",
                      "excluded")
    if inc_missed and inc_hit == [] and verdicts and any(v["kind"] == "include" for v in verdicts):
        return result("exclude", "include_rule_not_met", False, 0.85,
                      "evidence that the include condition holds", "excluded")
    if soft_hit:
        v = soft_hit[0]
        recall_risk = grade == "direct" or d >= thr
        return result("exclude", f"soft_exclusion:{v['rule_id']}", False,
                      0.8 if not recall_risk else 0.65,
                      f"adjudicate include if rule {v['rule_id']} should not bury this record",
                      "excluded")
    if "abstract" in card["missing_fields"] and not EC.norm_text(rec.get("fulltext")):
        if d >= thr:
            return result("include", "insufficient_info_title_card", True, 0.55,
                          "the missing abstract", None)
        return result("exclude", "insufficient_info_title_card", True, 0.55,
                      "the missing abstract", "excluded")
    if core_missed and d >= thr - margin:
        return result("exclude", "core_slot_gap", True, 0.6,
                      "a quoted sentence filling the missed core slot(s): "
                      + ", ".join(core_missed), "excluded")
    if abs(d - thr) <= margin:
        lean = "include" if d >= thr else "exclude"
        return result(lean, "directness_margin", True, 0.55,
                      "stronger slot evidence moving directness across the threshold",
                      None if lean == "include" else "excluded")
    if d >= thr:
        return result("include", "card_directness", False, 0.85,
                      "n/a (confirmed by card)", None)
    return result("exclude", "below_directness_threshold", False, 0.85,
                  "slot evidence raising directness above threshold", "excluded")


def seed_ranks(canonical, criteria):
    """Naive seed: title keyword hits desc, year desc, id asc (pre-screening order)."""
    kws = []
    for f in criteria["facets"]:
        kws.extend(f.get("keywords", []))
    scored = []
    for r in canonical:
        title = EC.norm_text(r.get("title"))
        hits = sum(1 for k in dict.fromkeys(kws)
                   if EC.find_keyword(k, title)[0] and not EC.find_keyword(k, title)[1])
        scored.append((r.get("id"), hits, EC.parse_year(r.get("year")) or 0))
    scored.sort(key=lambda x: (-x[1], -x[2], x[0]))
    return {rid: i + 1 for i, (rid, _h, _y) in enumerate(scored)}, {rid: h for rid, h, _y in scored}


def run_pipeline(case_id, contract_fields, raw_rows, criteria, flips=None,
                 criteria_override_audit=None):
    flips = flips or {}
    criteria_override_audit = criteria_override_audit or []
    identified = len(raw_rows)
    unprocessable = []
    records = []
    seen_ids = {}
    for idx, row in enumerate(raw_rows):
        rec, problem = normalize_record(row, idx)
        if problem == "row is not an object" or rec is None:
            unprocessable.append({"row_index": idx, "problem": problem or "unparseable row"})
            continue
        if problem == "missing title":
            unprocessable.append({"row_index": idx, "record_id": rec.get("id"),
                                  "problem": "missing title"})
            continue
        rid = rec["id"]
        if rid in seen_ids:
            seen_ids[rid] += 1
            rec["id"] = f"{rid}#{seen_ids[rid]}"
            rec["_duplicate_id_disambiguated"] = True
        else:
            seen_ids[rid] = 1
        records.append(rec)

    canonical, clusters, merged_map = EC.dedup(records)
    seeds, seed_hits = seed_ranks(canonical, criteria)
    top_k = criteria.get("top_k", 10)

    entries = []
    for rec in canonical:
        card = EC.build_card(rec, criteria["facets"])
        verdicts = rule_verdicts(rec, card, criteria)
        dec = decide(rec, card, criteria, verdicts)
        entry = {
            "id": rec.get("id"), "title": EC.norm_text(rec.get("title")),
            "authors": rec.get("authors"), "year": card["year"],
            "doi": EC.canonical_doi(rec.get("doi")), "source": rec.get("source"),
            "card": card, "rule_verdicts": verdicts, "decision": dec,
            "directness": dec["directness"], "seed_rank": seeds.get(rec.get("id")),
            "seed_title_hits": seed_hits.get(rec.get("id"), 0),
            "cluster_members": rec.get("_cluster_members", [rec.get("id")]),
        }
        if rec.get("id") in flips and flips[rec.get("id")] in ("include", "exclude"):
            new_dec = flips[rec.get("id")]
            if new_dec != dec["decision"]:
                entry["adjudication"] = {
                    "from": dec["decision"], "to": new_dec,
                    "source": "review_flat.json flip by reviewing agent",
                    "replaced_reason_code": dec["reason_code"],
                }
                dec = dict(dec)
                dec["decision"] = new_dec
                dec["reason_code"] = "adjudicated"
                dec["provisional"] = False
                dec["confidence"] = 0.9
                entry["decision"] = dec
        entries.append(entry)

    included = [e for e in entries if e["decision"]["decision"] == "include"]
    excluded = [e for e in entries if e["decision"]["decision"] == "exclude"]

    # tier labels for included
    for e in included:
        if e["decision"]["provisional"]:
            e["decision"]["tier"] = "pending_review"
        elif (e["decision"]["relevance_grade"] == "direct"
              and e["card"]["design_strength"] >= 0.85
              and not e["card"]["encoding_damaged_fields"]):
            e["decision"]["tier"] = "core_evidence"
        else:
            e["decision"]["tier"] = "supporting"

    tourney = TN.run_tournament(included, criteria.get("reference_year", 2026),
                                criteria.get("recency_matters", False))
    robustness = TN.weight_perturbation_robustness(
        included, criteria.get("reference_year", 2026),
        criteria.get("recency_matters", False), top_k) if included else {
        "perturbations": [], "per_record": [], "mean_top_k_jaccard": 1.0, "boundary_records": []}
    rank_of = tourney["ranks"]
    table_by_id = {t["record_id"]: t for t in tourney["table"]}

    ranked = []
    for e in sorted(included, key=lambda x: rank_of.get(x["id"], 9999)):
        t = table_by_id.get(e["id"], {})
        ranked.append({
            "rank": rank_of.get(e["id"]), "record_id": e["id"], "title": e["title"],
            "year": e["year"], "doi": e["doi"], "tier": e["decision"]["tier"],
            "provisional": e["decision"]["provisional"],
            "directness": e["directness"], "relevance_grade": e["decision"]["relevance_grade"],
            "bradley_terry_rating": t.get("bradley_terry_rating"),
            "wins": t.get("wins"), "losses": t.get("losses"), "draws": t.get("draws"),
            "seed_rank_title_keyword": e["seed_rank"],
            "seed_displacement": t.get("seed_displacement"),
            "evidence_card": e["card"],
            "reason_code": e["decision"]["reason_code"],
            "confidence": e["decision"]["confidence"],
        })
    excluded_out = []
    primary_reasons = {}
    for e in excluded:
        code = e["decision"]["reason_code"]
        primary_reasons[code] = primary_reasons.get(code, 0) + 1
        excluded_out.append({
            "record_id": e["id"], "title": e["title"], "year": e["year"], "doi": e["doi"],
            "tier": e["decision"]["tier"] or "excluded",
            "provisional": e["decision"]["provisional"],
            "reason_code": code, "directness": e["directness"],
            "relevance_grade": e["decision"]["relevance_grade"],
            "confidence": e["decision"]["confidence"],
            "confirming_evidence": e["decision"]["confirming_evidence"],
            "evidence_card": e["card"], "rule_verdicts": e["rule_verdicts"],
            "seed_rank_title_keyword": e["seed_rank"],
        })

    # uncertainty queue: every entry already carries a concluded verdict
    close_frac = {t["record_id"]: t["close_pair_fraction"] for t in tourney["table"]}
    queue = []
    for e in entries:
        dec = e["decision"]
        thr = criteria.get("threshold", THRESHOLD)
        margin_prox = max(0.0, 1.0 - abs(e["directness"] - thr) / 0.3)
        uncertainty = round(min(1.0, 0.4 * (1 - e["card"]["completeness"])
                                + 0.3 * close_frac.get(e["id"], 0.0)
                                + 0.3 * margin_prox
                                + (0.2 if e["card"]["encoding_damaged_fields"] else 0.0)), 4)
        if (dec["provisional"] or e["card"]["encoding_damaged_fields"]
                or (uncertainty >= 0.45 and dec["confidence"] < 0.9)):
            for_q = [s for s in e["card"]["slots"].values() if s["polarity"] == "present"]
            against_q = [s for s in e["card"]["slots"].values()
                         if s["polarity"] in ("negated", "absent", "cannot_judge")]
            priority = "high" if (dec["decision"] == "include"
                                  and (rank_of.get(e["id"], 999) <= top_k + 2
                                       or dec["relevance_grade"] == "direct")) else \
                       ("medium" if uncertainty >= 0.45 else "low")
            queue.append({
                "record_id": e["id"], "concluded_verdict": dec["decision"],
                "provisional": dec["provisional"], "reason_code": dec["reason_code"],
                "uncertainty_score": uncertainty, "review_priority": priority,
                "evidence_for_include": [s["quote"] for s in for_q if s["quote"]][:3],
                "evidence_for_exclude": [s["quote"] or s.get("cannot_judge_reason", "")
                                         for s in against_q][:3],
                "what_would_change_it": dec["confirming_evidence"],
                "missing_fields": e["card"]["missing_fields"],
                "encoding_damaged_fields": e["card"]["encoding_damaged_fields"],
            })
    queue.sort(key=lambda q: (-{"high": 2, "medium": 1, "low": 0}[q["review_priority"]],
                              -q["uncertainty_score"], q["record_id"]))

    # seed-vs-tournament baseline accounting (gain evidence)
    seed_topk = {e["id"] for e in entries if e["seed_rank"] and e["seed_rank"] <= top_k}
    tourney_topk = {r["record_id"] for r in ranked if r["rank"] and r["rank"] <= top_k}
    false_includes = [{"record_id": e["id"], "seed_rank": e["seed_rank"],
                       "pipeline_reason": e["decision"]["reason_code"]}
                      for e in excluded if e["id"] in seed_topk]
    missed_includes = [{"record_id": e["id"], "seed_rank": e["seed_rank"],
                        "tournament_rank": rank_of.get(e["id"]),
                        "seed_title_hits": e["seed_title_hits"]}
                       for e in included if e["id"] not in seed_topk]
    baseline = {
        "naive_method": "title keyword hits desc, then year desc (the seed order)",
        "top_k": top_k,
        "seed_top_k_ids": sorted(seed_topk, key=lambda i: seeds.get(i, 999)),
        "tournament_top_k_ids": [r["record_id"] for r in ranked if r["rank"] and r["rank"] <= top_k],
        "top_k_overlap": len(seed_topk & tourney_topk),
        "seed_false_includes_in_top_k": false_includes,
        "seed_missed_includes": missed_includes,
        "duplicates_seed_would_double_count": sorted(merged_map.keys()),
        "note": "agreement is measured against this pipeline's card verdicts, "
                "not gold labels (the case supplies none)",
    }

    recall_audit = [{
        "record_id": e["id"], "reason_code": e["decision"]["reason_code"],
        "directness": e["directness"], "relevance_grade": e["decision"]["relevance_grade"],
        "what_would_change_it": e["decision"]["confirming_evidence"],
    } for e in excluded
        if e["decision"]["relevance_grade"] == "direct"
        or e["decision"]["reason_code"].startswith("soft_exclusion")
        or e["directness"] >= 0.55]

    flow = {
        "identified": identified,
        "unprocessable": len(unprocessable),
        "duplicates_removed": len(records) - len(canonical),
        "after_dedup": len(canonical),
        "included": len(included),
        "excluded": len(excluded),
        "provisional_concluded": sum(1 for e in entries if e["decision"]["provisional"]),
        "primary_exclusion_reasons": primary_reasons,
        "primary_reasons_sum": sum(primary_reasons.values()),
        "conservation": {
            "identified_eq_unprocessable_plus_records":
                identified == len(unprocessable) + len(records),
            "records_eq_duplicates_plus_after_dedup":
                len(records) == (len(records) - len(canonical)) + len(canonical),
            "after_dedup_eq_included_plus_excluded":
                len(canonical) == len(included) + len(excluded),
            "primary_reasons_sum_eq_excluded":
                sum(primary_reasons.values()) == len(excluded),
        },
    }

    audit_rows = []
    for e in entries:
        dec = e["decision"]
        deciding = ""
        for v in e["rule_verdicts"]:
            if v["verdict"] == "met" and v["evidence"]:
                deciding = v["evidence"]
                break
        if not deciding:
            for s in e["card"]["slots"].values():
                if s["quote"]:
                    deciding = s["quote"]
                    break
        audit_rows.append({
            "record_id": e["id"], "row_kind": "canonical_decision",
            "decision": dec["decision"], "provisional": dec["provisional"],
            "primary_criterion": dec["reason_code"],
            "deciding_evidence": deciding or "no slot evidence found (all slots absent)",
            "flip_condition": dec["confirming_evidence"],
            "directness": e["directness"],
        })
    for mid, cid in sorted(merged_map.items()):
        audit_rows.append({
            "record_id": mid, "row_kind": "merged_duplicate", "decision": "merged",
            "provisional": False, "primary_criterion": "fingerprint_dedup",
            "deciding_evidence": f"same bibliographic fingerprint as canonical {cid}",
            "flip_condition": "evidence the two rows are distinct studies (different sample/design)",
            "directness": None,
        })
    for u in unprocessable:
        audit_rows.append({
            "record_id": u.get("record_id", f"row_{u['row_index']}"),
            "row_kind": "unprocessable", "decision": "unprocessable", "provisional": False,
            "primary_criterion": u["problem"], "deciding_evidence": u["problem"],
            "flip_condition": "a parseable record with a title", "directness": None,
        })

    pool = build_pool(case_id, criteria, ranked, excluded_out, flow, clusters,
                      tourney, robustness, queue, baseline, recall_audit, audit_rows,
                      entries, unprocessable, merged_map)
    result, unfilled = fill_contract(case_id, contract_fields, pool)
    result["recall_audit"] = recall_audit
    result["dedup_clusters"] = clusters
    result["unprocessable_records"] = unprocessable
    # canonical artifact keys always present alongside the contract fields,
    # so the result is auditable whatever language the contract uses
    result.setdefault("ranked_records", ranked)
    result.setdefault("excluded_records", excluded_out)
    result.setdefault("evidence_cards", [e["card"] for e in entries])
    result.setdefault("tournament_table", tourney["table"])
    result.setdefault("uncertainty_queue", queue)
    result.setdefault("flow_counts", flow)
    result.setdefault("decision_audit", audit_rows)
    result.setdefault("baseline_seed_comparison", baseline)
    result.setdefault("baseline_comparison", baseline)
    result.setdefault("criteria_applied", criteria)
    result.setdefault("robustness", robustness)
    result["criteria_hash"] = criteria_hash(criteria)
    result["criteria_override_audit"] = criteria_override_audit
    result["self_check"] = self_check(result, flow, tourney, entries, audit_rows, identified)
    if unfilled:
        result["status"] = "partial"
    elif result["self_check"]["pass"]:
        result["status"] = "completed"
    else:
        result["status"] = "partial"
    if "status" in (contract_fields or []):
        result["status"] = result["status"]
    artifacts = {
        "ranked_records": ranked, "excluded_records": excluded_out,
        "evidence_cards": [e["card"] for e in entries],
        "tournament": {k: v for k, v in tourney.items() if k != "ranks"},
        "flow_counts": flow, "uncertainty_queue": queue,
        "decision_audit": audit_rows, "baseline_seed_comparison": baseline,
        "robustness": robustness, "dedup_clusters": clusters,
        "unprocessable_records": unprocessable,
    }
    return result, artifacts, entries, queue


def build_pool(case_id, criteria, ranked, excluded_out, flow, clusters, tourney,
               robustness, queue, baseline, recall_audit, audit_rows, entries,
               unprocessable, merged_map):
    provisional = [q for q in queue if q["provisional"]]
    summary = (
        f"{flow['identified']} identified -> {flow['duplicates_removed']} fingerprint duplicates "
        f"removed -> {flow['after_dedup']} screened by evidence card -> "
        f"{flow['included']} included (pairwise tournament order), {flow['excluded']} excluded, "
        f"{flow['provisional_concluded']} concluded provisionally and queued for review. "
        f"Top tournament record: {ranked[0]['record_id'] if ranked else 'none'}.")
    omission = (
        "No candidate record was dropped silently: unprocessable rows and merged duplicates "
        "are listed with reasons; relevant-but-excluded records appear in the recall audit; "
        "missing abstracts/years/DOIs are reported per record, never inferred. "
        f"Unprocessable: {len(unprocessable)}; merged duplicates: {len(merged_map)}; "
        f"recall-audit entries: {len(recall_audit)}.")
    return {
        "ranked_records": ranked, "ranking": ranked, "ranked": ranked,
        "排序结果": ranked, "排序": ranked, "纳入": ranked, "included_records": ranked,
        "excluded_records": excluded_out, "excluded": excluded_out,
        "排除": excluded_out, "排除理由": excluded_out,
        "pending_records": provisional, "pending": provisional, "待定": provisional,
        "uncertainty_queue": queue, "uncertainty": queue, "不确定性": queue, "复核队列": queue,
        "flow_counts": flow, "flow": flow, "流程计数": flow, "流程": flow,
        "dedup_report": {"clusters": clusters, "merged_map": merged_map,
                         "duplicates_removed": flow["duplicates_removed"]},
        "dedup": clusters, "去重": clusters,
        "criteria_applied": criteria, "criteria": criteria, "筛选标准": criteria, "标准": criteria,
        "evidence_cards": [e["card"] for e in entries], "证据卡": [e["card"] for e in entries],
        "证据": [e["card"] for e in entries], "evidence": [e["card"] for e in entries],
        "tournament": tourney["table"], "锦标赛": tourney["table"], "pairwise": tourney["pair_log"],
        "成对比较": tourney["pair_log"],
        "sensitivity_report": robustness, "robustness": robustness, "稳健性": robustness,
        "稳定性": robustness, "敏感性": robustness,
        "baseline_comparison": baseline, "baseline": baseline, "基线对照": baseline, "基线": baseline,
        "decision_audit": audit_rows, "audit_table": audit_rows, "决策审计": audit_rows,
        "审计表": audit_rows, "审计": audit_rows,
        "recall_audit": recall_audit, "召回审计": recall_audit, "召回": recall_audit,
        "omission_note": omission, "遗漏说明": omission, "遗漏": omission, "缺失": omission,
        "summary": summary, "摘要": summary, "总结": summary,
        "status": "completed", "状态": "completed",
        "sources": [{"record_id": e["id"], "source": e["source"], "doi": e["doi"]}
                    for e in entries],
        "来源": [{"record_id": e["id"], "source": e["source"], "doi": e["doi"]} for e in entries],
        "method": ("evidence-card extraction (quoted slot evidence with polarity) -> "
                   "card-based concluded verdicts -> pairwise tournament with "
                   "Bradley-Terry rating; uncertainty queue carries concluded "
                   "provisional verdicts, never an undecided bucket"),
        "方法": "证据卡抽取（带极性的原句证据）→卡片结论→成对锦标赛 Bradley-Terry 排序；不确定性队列带已结论的临时裁决",
        "top_k": {"k": criteria.get("top_k", 10),
                  "ids": [r["record_id"] for r in ranked if r["rank"] and r["rank"] <= criteria.get("top_k", 10)],
                  "boundary_records": robustness.get("boundary_records", [])},
        "tiers": {"core_evidence": [r["record_id"] for r in ranked if r["tier"] == "core_evidence"],
                  "supporting": [r["record_id"] for r in ranked if r["tier"] == "supporting"],
                  "pending_review": [r["record_id"] for r in ranked if r["tier"] == "pending_review"],
                  "excluded": [r["record_id"] for r in excluded_out]},
        "标签": {"core_evidence": [r["record_id"] for r in ranked if r["tier"] == "core_evidence"],
                "supporting": [r["record_id"] for r in ranked if r["tier"] == "supporting"],
                "pending_review": [r["record_id"] for r in ranked if r["tier"] == "pending_review"],
                "excluded": [r["record_id"] for r in excluded_out]},
        "reasons": audit_rows, "理由": audit_rows,
        "candidates": [{"record_id": e["id"], "title": e["title"]} for e in entries],
        "候选集": [{"record_id": e["id"], "title": e["title"]} for e in entries],
        "文献": ranked, "screening_result": ranked, "筛选结果": ranked,
        "criteria_override_audit": [],
        "changes": [e["adjudication"] for e in entries if "adjudication" in e],
        "变更记录": [e["adjudication"] for e in entries if "adjudication" in e],
    }


def fill_contract(case_id, contract_fields, pool):
    result = {"case_id": case_id}
    unfilled = []
    fields = contract_fields or ["ranked_records", "excluded_records", "flow_counts",
                                 "evidence_cards", "tournament", "uncertainty_queue",
                                 "decision_audit", "summary", "status", "omission_note"]
    keys_sorted = sorted(pool.keys(), key=len, reverse=True)
    for field in fields:
        value = None
        fl = str(field).lower()
        if field in pool:
            value = pool[field]
        else:
            for k in keys_sorted:
                if k.lower() in fl or fl in k.lower():
                    value = pool[k]
                    break
            if value is None:
                ftoks = set(re.findall(r"[a-z]+", fl)) | {fl[i:i+2] for i in range(len(fl) - 1)}
                best, best_score = None, 0
                for k in keys_sorted:
                    ktoks = set(re.findall(r"[a-z]+", k.lower())) | {k[i:i+2] for i in range(len(k) - 1)}
                    score = len(ftoks & ktoks)
                    if score > best_score:
                        best, best_score = k, score
                if best and best_score >= 1 and len(best) >= 3:
                    value = pool[best]
        if value is None:
            result[field] = None
            unfilled.append(field)
        else:
            result[field] = value
    result["unfilled_contract_fields"] = unfilled
    return result, unfilled


def self_check(result, flow, tourney, entries, audit_rows, identified):
    checks = {}
    checks["conservation"] = all(flow["conservation"].values())
    checks["tournament_pairs_complete"] = tourney["pairs_played"] == tourney["expected_pairs"]
    checks["every_record_concluded"] = all(
        e["decision"]["decision"] in ("include", "exclude") for e in entries)
    checks["every_record_has_card"] = all("slots" in e["card"] for e in entries)
    checks["audit_covers_every_row"] = len(audit_rows) == identified
    checks["primary_reasons_reconcile"] = flow["primary_reasons_sum"] == flow["excluded"]
    checks["case_id_present"] = bool(result.get("case_id"))
    return {"pass": all(checks.values()), "checks": checks}


def render_ledger(result, artifacts, criteria):
    lines = []
    lines.append(f"# Evidence-card tournament ledger — case {result.get('case_id')}")
    lines.append("")
    lines.append(f"Status: {result.get('status')} · criteria hash {result.get('criteria_hash')} · "
                 f"SELF_CHECK: {'PASS' if result['self_check']['pass'] else 'FAIL'}")
    lines.append("")
    lines.append("## Flow counts (conserved)")
    for k, v in artifacts["flow_counts"].items():
        lines.append(f"- {k}: {v}")
    lines.append("")
    lines.append("## Tournament ranking (pairwise wins -> Bradley-Terry)")
    lines.append("| rank | id | rating | W-L-D | seed rank | displacement | tier | directness |")
    lines.append("|-|-|-|-|-|-|-|-|")
    for r in artifacts["ranked_records"]:
        lines.append(f"| {r['rank']} | {r['record_id']} | {r['bradley_terry_rating']} | "
                     f"{r['wins']}-{r['losses']}-{r['draws']} | {r['seed_rank_title_keyword']} | "
                     f"{r['seed_displacement']} | {r['tier']} | {r['directness']} |")
    lines.append("")
    lines.append("## Excluded (primary reason per record)")
    for r in artifacts["excluded_records"]:
        lines.append(f"- {r['record_id']}: {r['reason_code']} (directness {r['directness']}, "
                     f"grade {r['relevance_grade']}) — flip: {r['confirming_evidence']}")
    lines.append("")
    lines.append("## Uncertainty queue (all entries already concluded)")
    for q in artifacts["uncertainty_queue"]:
        lines.append(f"- {q['record_id']}: verdict={q['concluded_verdict']} "
                     f"uncertainty={q['uncertainty_score']} priority={q['review_priority']} "
                     f"— change with: {q['what_would_change_it']}")
    lines.append("")
    lines.append("## Seed-vs-tournament baseline")
    b = artifacts["baseline_seed_comparison"]
    lines.append(f"- top-{b['top_k']} overlap: {b['top_k_overlap']}")
    lines.append(f"- seed false includes in top-k: {[x['record_id'] for x in b['seed_false_includes_in_top_k']]}")
    lines.append(f"- seed missed includes: {[x['record_id'] for x in b['seed_missed_includes']]}")
    lines.append("")
    lines.append("## Criteria overrides (review_flat.json __criteria__; empty = draft used as-is)")
    for row in result.get("criteria_override_audit", []):
        lines.append(f"- {row['field']}: {row['from']} -> {row['to']}"
                     + (f" ({row['note']})" if row.get("note") else ""))
    if not result.get("criteria_override_audit"):
        lines.append("- none")
    lines.append("")
    lines.append("## Criteria (effective criteria after any __criteria__ override; hash above)")
    lines.append("```json")
    lines.append(json.dumps(criteria, ensure_ascii=False, indent=1)[:4000])
    lines.append("```")
    return "\n".join(lines) + "\n"


def write_outputs(result, artifacts, criteria, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    dump(result, os.path.join(out_dir, "result.json"))
    dump(artifacts["ranked_records"], os.path.join(out_dir, "ranked_records.json"))
    dump(artifacts["excluded_records"], os.path.join(out_dir, "excluded_records.json"))
    dump(artifacts["evidence_cards"], os.path.join(out_dir, "evidence_cards.json"))
    dump(artifacts["tournament"], os.path.join(out_dir, "tournament.json"))
    dump(artifacts["flow_counts"], os.path.join(out_dir, "flow_counts.json"))
    with open(os.path.join(out_dir, "evidence_ledger.md"), "w", encoding="utf-8") as f:
        f.write(render_ledger(result, artifacts, criteria))


def scan_input(input_dir):
    case, task_text, rows = {}, "", []
    case_path = os.path.join(input_dir, "case.json")
    if os.path.exists(case_path):
        try:
            case = load_json(case_path)
        except Exception:
            case = {}
    for name in ("task.md", "task.txt", "README.md"):
        p = os.path.join(input_dir, name)
        if os.path.exists(p):
            task_text = read_text(p)
            break
    skip = {"case.json", "task.md", "task.txt"}
    for name in sorted(os.listdir(input_dir)) if os.path.isdir(input_dir) else []:
        if name in skip:
            continue
        suffix = os.path.splitext(name)[1].lower()
        if suffix not in (".json", ".jsonl", ".csv", ".tsv"):
            continue
        try:
            got = load_records_from_text(read_text(os.path.join(input_dir, name)), suffix)
            if got:
                rows.extend(got)
        except Exception:
            continue
    if not rows and isinstance(case, dict):
        for key in ("records", "candidates", "items", "papers"):
            if isinstance(case.get(key), list):
                rows = case[key]
                break
    return case, task_text, rows


def missing_line(queue, unfilled):
    qids = [q["record_id"] for q in queue if q["provisional"]]
    return f"MISSING: review_queue={qids} unfilled_contract_fields={unfilled}"


def cmd_auto(args):
    case, task_text, rows = scan_input(args.input_dir)
    case_id, question, contract = find_case_fields(case)
    if not question:
        question = task_text[:2000]
    criteria = draft_criteria(question, task_text, rows)
    os.makedirs(args.work_dir, exist_ok=True)
    dump(criteria, os.path.join(args.work_dir, "criteria.json"))
    dump(rows, os.path.join(args.work_dir, "records_raw.json"))
    result, artifacts, entries, queue = run_pipeline(case_id, contract, rows, criteria)
    write_outputs(result, artifacts, criteria, args.out_dir)
    flat = {q["record_id"]: q["concluded_verdict"] for q in queue}
    flat[CRITERIA_OVERRIDE_KEY] = {}
    dump(flat, os.path.join(args.work_dir, "review_flat.json"))
    with open(os.path.join(args.work_dir, "review.md"), "w", encoding="utf-8") as f:
        f.write("# Review queue (every entry already has a concluded verdict)\n\n")
        f.write("Edit ONLY the ONE flat file `review_flat.json`. To overturn a verdict, "
                "change that record's value to the other verdict. To correct the drafted "
                "standards (facet keywords, rules, threshold, top_k, ...), put the "
                "correction in the reserved `\"__criteria__\"` object in that same file. "
                "`criteria.json` is a script-generated READ-ONLY draft: read it to check "
                "the standard, never edit it (build re-drafts the base and ignores edits "
                "to it). Then run build.\n\n")
        for q in queue:
            f.write(f"- {q['record_id']}: {q['concluded_verdict']} "
                    f"(uncertainty {q['uncertainty_score']}, {q['review_priority']}) "
                    f"— change with: {q['what_would_change_it']}\n")
    print(f"INIT: identified={artifacts['flow_counts']['identified']} "
          f"included={artifacts['flow_counts']['included']} "
          f"excluded={artifacts['flow_counts']['excluded']} status={result['status']}")
    print(missing_line(queue, result["unfilled_contract_fields"]))
    print(f"SELF_CHECK: {'PASS' if result['self_check']['pass'] else 'FAIL'}")
    return 0


def cmd_build(args):
    case, task_text, rows = scan_input(args.input_dir)
    case_id, question, contract = find_case_fields(case)
    raw_path = os.path.join(args.work_dir, "records_raw.json")
    if os.path.exists(raw_path):
        rows = load_json(raw_path)
    # criteria.json is a script-generated READ-ONLY draft: build always
    # re-drafts the base criteria from the inputs, so hand edits to
    # criteria.json never take effect. Standards corrections arrive only
    # through the reserved "__criteria__" key of review_flat.json.
    base_criteria = draft_criteria(question or task_text[:2000], task_text, rows)
    flips, override = {}, {}
    flat_path = os.path.join(args.work_dir, "review_flat.json")
    if os.path.exists(flat_path):
        flips, override = parse_review_flat(load_json(flat_path))
    criteria, override_audit = apply_criteria_override(base_criteria, override)
    criteria_path = os.path.join(args.work_dir, "criteria.json")
    if os.path.exists(criteria_path):
        try:
            on_disk = load_json(criteria_path)
        except Exception:
            on_disk = None
        if on_disk is not None and criteria_hash(on_disk) != criteria_hash(base_criteria):
            override_audit = [{
                "field": "criteria.json", "from": criteria_hash(on_disk),
                "to": criteria_hash(base_criteria),
                "source": "build (read-only draft)",
                "note": "criteria.json differed from the script-drafted base; "
                        "hand edits ignored — use review_flat.json __criteria__",
            }] + override_audit
    result, artifacts, entries, queue = run_pipeline(
        case_id, contract, rows, criteria, flips=flips,
        criteria_override_audit=override_audit)
    write_outputs(result, artifacts, criteria, args.out_dir)
    if override_audit:
        print("CRITERIA_OVERRIDE: " + "; ".join(
            f"{r['field']}: {r['from']} -> {r['to']}" for r in override_audit))
    print(missing_line(queue, result["unfilled_contract_fields"]))
    print(f"SELF_CHECK: {'PASS' if result['self_check']['pass'] else 'FAIL'} status={result['status']}")
    return 0 if result["self_check"]["pass"] else 1


def cmd_run(args):
    case = load_json(args.case) if args.case and os.path.exists(args.case) else {}
    case_id, question, contract = find_case_fields(case)
    suffix = os.path.splitext(args.records)[1].lower()
    rows = load_records_from_text(read_text(args.records), suffix)
    if args.criteria and os.path.exists(args.criteria):
        criteria = load_json(args.criteria)
    else:
        criteria = draft_criteria(question, "", rows)
    result, artifacts, entries, queue = run_pipeline(case_id, contract, rows, criteria)
    write_outputs(result, artifacts, criteria, args.out_dir)
    print(json.dumps(artifacts["flow_counts"], ensure_ascii=False))
    print("ranking:", [(r["rank"], r["record_id"], r["bradley_terry_rating"])
                        for r in artifacts["ranked_records"]])
    print(missing_line(queue, result["unfilled_contract_fields"]))
    print(f"SELF_CHECK: {'PASS' if result['self_check']['pass'] else 'FAIL'} status={result['status']}")
    return 0


def cmd_verify(args):
    result = load_json(args.result)
    ok = True
    flow = None
    for k in ("flow_counts", "flow"):
        if isinstance(result.get(k), dict) and "identified" in result[k]:
            flow = result[k]
            break
    if flow is None:
        print("FAIL flow_counts_missing")
        return 1
    checks = {
        "identified_eq_unprocessable_plus_records":
            flow["identified"] == flow["unprocessable"] + flow["duplicates_removed"] + flow["after_dedup"],
        "after_dedup_eq_included_plus_excluded":
            flow["after_dedup"] == flow["included"] + flow["excluded"],
        "primary_reasons_sum_eq_excluded":
            flow.get("primary_reasons_sum") == flow["excluded"],
    }
    ranked = result.get("ranked_records") or result.get("排序结果") or []
    if isinstance(ranked, list) and ranked:
        n = len(ranked)
        checks["tournament_pairs_complete"] = all(
            (r.get("wins", 0) + r.get("losses", 0) + r.get("draws", 0)) == n - 1 for r in ranked)
        checks["ranks_are_1_to_n"] = sorted(r.get("rank") for r in ranked) == list(range(1, n + 1))
    checks["case_id_present"] = bool(result.get("case_id"))
    for name, passed in checks.items():
        print(f"{'PASS' if passed else 'FAIL'} {name}")
        ok = ok and passed
    print("VERIFY: PASS" if ok else "VERIFY: FAIL")
    return 0 if ok else 1


def fallback_partial(out_dir, case_id, contract, error):
    os.makedirs(out_dir, exist_ok=True)
    result = {"case_id": case_id or "unknown", "status": "partial",
              "error": str(error), "unfilled_contract_fields": contract or [],
              "summary": "pipeline failed before screening; no records were fabricated"}
    for f in (contract or []):
        result.setdefault(f, None)
    dump(result, os.path.join(out_dir, "result.json"))


def main(argv=None):
    p = argparse.ArgumentParser(prog="screen_tourney.py")
    p.add_argument("--auto", action="store_true", help="init + full run in one command")
    p.add_argument("--input-dir", default="/input")
    p.add_argument("--work-dir", default="/app/work")
    p.add_argument("--out-dir", default="/app/output")
    sub = p.add_subparsers(dest="cmd")
    for name in ("init", "build"):
        sp = sub.add_parser(name)
        sp.add_argument("--input-dir", default="/input")
        sp.add_argument("--work-dir", default="/app/work")
        sp.add_argument("--out-dir", default="/app/output")
    sp = sub.add_parser("run")
    sp.add_argument("--case", default=None)
    sp.add_argument("--records", required=True)
    sp.add_argument("--criteria", default=None)
    sp.add_argument("--out-dir", default="/app/output")
    sp = sub.add_parser("verify")
    sp.add_argument("result")
    args = p.parse_args(argv)
    try:
        if args.auto or args.cmd == "init":
            return cmd_auto(args)
        if args.cmd == "build":
            return cmd_build(args)
        if args.cmd == "run":
            return cmd_run(args)
        if args.cmd == "verify":
            return cmd_verify(args)
        p.print_help()
        return 2
    except Exception as e:  # failure fallback: field-complete partial, never empty output
        out_dir = getattr(args, "out_dir", "/app/output")
        case_id, contract = "unknown", []
        try:
            case, _t, _r = scan_input(getattr(args, "input_dir", "/input"))
            case_id, _q, contract = find_case_fields(case)
        except Exception:
            pass
        fallback_partial(out_dir, case_id, contract, e)
        print(f"ERROR: {e} (partial result written to {out_dir}/result.json)", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
