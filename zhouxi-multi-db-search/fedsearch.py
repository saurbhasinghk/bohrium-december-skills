#!/usr/bin/env python3
"""fedsearch.py — multi-database federation: identity-graph dedup,
authority-weighted field election, capture-recapture coverage estimation,
and a concluded screening layer. Standard library only.

Main path (see SKILL.md):
  python3 /skills/weekly-skill/fedsearch.py --auto --input-dir /input --work-dir /app/work --out-dir /app/output
  # review /app/work/review.md; edit ONLY /app/work/adjudicate_flat.json
  python3 /skills/weekly-skill/fedsearch.py build --input-dir /input --work-dir /app/work --out-dir /app/output
  python3 /skills/weekly-skill/fedsearch.py verify /app/output/result.json
"""
import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fedgraph
import elect

# --------------------------------------------------------------------------
# case / input discovery
# --------------------------------------------------------------------------

def find_case_fields(case):
    case_id, question, contract = "unknown", "", []
    def walk(o):
        nonlocal case_id, question, contract
        if isinstance(o, dict):
            for k, v in o.items():
                kl = str(k).lower()
                if kl == "case_id" and isinstance(v, str):
                    case_id = v
                elif kl in ("output_contract", "contract", "required_fields") and isinstance(v, list):
                    contract = [str(x.get("field") or x.get("name") or x) if isinstance(x, dict)
                                else str(x) for x in v]
                elif kl in ("question", "research_question", "topic", "研究问题") and isinstance(v, str):
                    question = v
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(case)
    return case_id, question, contract


def scan_inputs(input_dir):
    case, task_text, files = {}, "", []
    if os.path.isdir(input_dir):
        for root, _dirs, names in os.walk(input_dir):
            for n in sorted(names):
                p = os.path.join(root, n)
                rel = os.path.relpath(p, input_dir)
                if n == "case.json":
                    try:
                        case = json.load(open(p, encoding="utf-8"))
                    except Exception:
                        case = {}
                elif n in ("task.md", "task.txt"):
                    task_text = open(p, encoding="utf-8", errors="replace").read()
                else:
                    files.append((rel, p))
    return case, task_text, files


def embedded_records(case):
    """Records embedded directly in case.json (lists of record-like dicts)."""
    found = []
    def looks_like_record(d):
        keys = {str(k).lower() for k in d}
        return bool(keys & {"title", "display_name", "dc:title", "篇名", "标题"}) and \
            bool(keys & {"doi", "authors", "author", "year", "abstract", "journal",
                         "作者", "年份", "摘要"})
    def walk(o, path="case"):
        if isinstance(o, dict):
            if looks_like_record(o):
                found.append((path, o))
                return
            for k, v in o.items():
                if str(k).lower() in ("output_contract", "contract"):
                    continue
                walk(v, path + "." + str(k))
        elif isinstance(o, list):
            for i, v in enumerate(o):
                walk(v, "%s[%d]" % (path, i))
    walk(case)
    out = []
    for i, (path, d) in enumerate(found):
        rr = dict(d)
        rr["_source"] = rr.get("source") or rr.get("database") or "case_embedded"
        rr["_ref"] = "%s#%d" % (path, i)
        rr["_shape"] = "case-embedded"
        out.append(rr)
    return out


def ingest_all(case, files):
    raw, ingest_log = [], []
    for rel, p in files:
        try:
            text = open(p, encoding="utf-8", errors="replace").read()
        except Exception as e:
            ingest_log.append({"file": rel, "status": "unreadable", "error": str(e)})
            continue
        try:
            recs = fedgraph.sniff_records(rel, text)
        except Exception as e:
            ingest_log.append({"file": rel, "status": "parse_failed", "error": str(e)})
            continue
        if recs:
            ingest_log.append({"file": rel, "status": "ingested", "records": len(recs),
                               "shape": recs[0].get("_shape")})
            raw.extend(recs)
        else:
            ingest_log.append({"file": rel, "status": "no_records_found"})
    emb = embedded_records(case)
    if emb:
        ingest_log.append({"file": "case.json (embedded)", "status": "ingested",
                           "records": len(emb), "shape": "case-embedded"})
        raw.extend(emb)
    # deterministic order: by source, then ref
    raw.sort(key=lambda r: (str(r.get("_source")), str(r.get("_ref"))))
    records = [fedgraph.normalize_record(r, "R%03d" % (i + 1)) for i, r in enumerate(raw)]
    return records, ingest_log


# --------------------------------------------------------------------------
# search plan: facets + capability-checked query cards (pushdown vs post-filter)
# --------------------------------------------------------------------------

SOURCE_CAPABILITIES = {
    "pubmed": {"fields": ["title_abstract", "mesh", "author", "journal"],
               "truncation": True, "phrase": True, "proximity": "two-word",
               "controlled_vocab": "MeSH", "limits": ["date", "language", "pubtype"],
               "syntax": '("TERM"[tiab] OR "VOCAB"[Mesh])'},
    "crossref": {"fields": ["bibliographic", "author", "container"],
                 "truncation": False, "phrase": False, "proximity": None,
                 "controlled_vocab": None, "limits": ["date", "type"],
                 "syntax": "query.bibliographic=TERMS&filter=from-pub-date:YYYY"},
    "openalex": {"fields": ["title_abstract", "concepts", "author"],
                 "truncation": False, "phrase": True, "proximity": None,
                 "controlled_vocab": "concepts", "limits": ["date", "type", "language"],
                 "syntax": "search=TERMS&filter=publication_year:YYYY-YYYY"},
    "europepmc": {"fields": ["title_abstract", "author", "journal"],
                  "truncation": True, "phrase": True, "proximity": None,
                  "controlled_vocab": None, "limits": ["date", "language", "pubtype"],
                  "syntax": 'TITLE_ABS:"TERM"'},
    "scopus": {"fields": ["title_abstract_keywords", "indexterms", "author"],
               "truncation": True, "phrase": True, "proximity": "W/N",
               "controlled_vocab": "Emtree", "limits": ["date", "language", "doctype"],
               "syntax": "TITLE-ABS-KEY(TERMS)"},
    "wos": {"fields": ["topic", "title", "author"],
            "truncation": True, "phrase": True, "proximity": "NEAR/N",
            "controlled_vocab": None, "limits": ["date", "language", "doctype"],
            "syntax": "TS=(TERMS)"},
    "arxiv": {"fields": ["title", "abstract", "author", "category"],
              "truncation": False, "phrase": True, "proximity": None,
              "controlled_vocab": "categories", "limits": ["date", "category"],
              "syntax": 'all:"TERM"'},
    "semanticscholar": {"fields": ["title_abstract", "author", "venue"],
                        "truncation": False, "phrase": True, "proximity": None,
                        "controlled_vocab": None, "limits": ["date", "type"],
                        "syntax": "query=TERMS&fields=title,abstract,authors,year,externalIds"},
    "generic": {"fields": ["title_abstract"], "truncation": False, "phrase": False,
                "proximity": None, "controlled_vocab": None, "limits": ["date"],
                "syntax": "TERMS"},
}

STOP = set("the a an of and or in on for with to from by at as is are was were be "
           "研究 文献 检索 相关 问题 情况 分析 基于 及其 影响 作用".split())


def derive_facets(question, task_text, case):
    """Draft facets from quoted terms / explicit case facets / keywords."""
    facets = {}
    # explicit facets in case
    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if str(k).lower() in ("facets", "concepts", "concept_blocks") and isinstance(v, dict):
                    for fk, fv in v.items():
                        if isinstance(fv, list):
                            facets[str(fk)] = [str(x) for x in fv]
                        elif isinstance(fv, dict) and isinstance(fv.get("terms"), list):
                            facets[str(fk)] = [str(x) for x in fv["terms"]]
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(case)
    if facets:
        return facets, "explicit facets from case materials"
    text = (question or "") + "\n" + (task_text or "")
    quoted = re.findall(r"[\"“「]([^\"”」]{2,60})[\"”」]", text)
    quoted = [q.strip() for q in quoted if q.strip()]
    if quoted:
        for i, q in enumerate(quoted[:6]):
            facets["facet_%d" % (i + 1)] = [q]
        return facets, "quoted terms from question/task text"
    words = re.findall(r"[A-Za-z][A-Za-z\-]{3,}", question or "")
    seen = []
    for w in words:
        wl = w.lower()
        if wl not in STOP and wl not in seen:
            seen.append(wl)
    for i, w in enumerate(seen[:4]):
        facets["facet_%d" % (i + 1)] = [w]
    if not facets:
        facets["facet_1"] = [question.strip()] if question.strip() else ["(question terms)"]
    return facets, "keyword draft from the research question (review in adjudicate_flat.json __plan__)"


def transcribe_standards(task_text, case):
    """Transcribe explicit limits/exclusions stated in the task, with quotes."""
    text = task_text or ""
    year_min = year_max = None
    notes = []
    m = re.search(r"(20\d{2})\s*[-–—至到]\s*(20\d{2})", text)
    if m:
        year_min, year_max = int(m.group(1)), int(m.group(2))
        notes.append("year window %d-%d transcribed from task text" % (year_min, year_max))
    m = re.search(r"(?:since|from|after|自|从)\s*(20\d{2})", text)
    if m and year_min is None:
        year_min = int(m.group(1))
        notes.append("year_min %d transcribed from task text" % year_min)
    exclude = []
    for pat in (r"exclude\s+([a-z][a-z\- ]{2,40}?)(?:\.|,|;|\n|$)",
                r"排除([^\n，。；]{2,30})", r"不含([^\n，。；]{2,30})"):
        for mm in re.finditer(pat, text, re.I):
            term = mm.group(1).strip()
            if term and term not in exclude:
                exclude.append(term)
    def walk(o):
        nonlocal year_min, year_max
        if isinstance(o, dict):
            for k, v in o.items():
                kl = str(k).lower()
                if kl in ("year_min", "from_year") and isinstance(v, int):
                    year_min = v
                elif kl in ("year_max", "to_year") and isinstance(v, int):
                    year_max = v
                elif kl in ("exclude_terms", "exclusions", "排除词") and isinstance(v, list):
                    for t in v:
                        if str(t) not in exclude:
                            exclude.append(str(t))
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(case)
    if exclude:
        notes.append("exclusion terms transcribed: %s" % ", ".join(exclude))
    return year_min, year_max, exclude, notes


def build_query_cards(facets, sources, year_min, year_max):
    """Per-source query with an explicit pushdown vs post-filter split."""
    cards = []
    facet_terms = {k: v for k, v in facets.items()}
    for s in sources:
        fam = s.lower().replace(" ", "").replace("_", "")
        cap = None
        for key, c in SOURCE_CAPABILITIES.items():
            if key in fam or fam in key:
                cap = c
                break
        if cap is None:
            cap = SOURCE_CAPABILITIES["generic"]
        pushed, postfilter, degradations = [], [], []
        blocks = []
        for fname, terms in facet_terms.items():
            if cap["phrase"] or all(" " not in t for t in terms):
                pushed.append(fname)
                blocks.append("(" + " OR ".join(
                    ('"%s"' % t if " " in t else t) for t in terms) + ")")
            else:
                postfilter.append(fname)
                degradations.append(
                    "facet %s: source cannot phrase-search; terms pushed as "
                    "bag-of-words and the facet is enforced post-retrieval "
                    "by the screening layer" % fname)
                blocks.append("(" + " OR ".join(terms) + ")")
        if not cap["truncation"]:
            degradations.append("no truncation support: word-family variants "
                                "must be enumerated or caught post-retrieval")
        if not cap["controlled_vocab"]:
            degradations.append("no controlled vocabulary: thesaurus terms "
                                "degrade to free text")
        query = " AND ".join(blocks)
        limits = []
        if year_min or year_max:
            if "date" in cap["limits"]:
                limits.append("date %s-%s pushed to source" % (year_min or "", year_max or ""))
            else:
                postfilter.append("year_window")
                degradations.append("date limit not pushable: year window enforced post-retrieval")
        cards.append({
            "source": s, "query": query, "syntax_template": cap["syntax"],
            "capabilities": cap, "pushed_facets": pushed,
            "postfilter_facets": postfilter, "limits": limits,
            "degradations": degradations,
        })
    return cards


def draft_plan(case, task_text, sources):
    case_id, question, contract = find_case_fields(case)
    facets, facet_src = derive_facets(question, task_text, case)
    year_min, year_max, exclude, notes = transcribe_standards(task_text, case)
    cards = build_query_cards(facets, sources, year_min, year_max)
    return {
        "case_id": case_id, "question": question, "contract": contract,
        "facets": facets, "facet_source": facet_src,
        "year_min": year_min, "year_max": year_max,
        "exclude_terms": exclude, "standard_notes": notes,
        "query_cards": cards,
        "authority_overrides": {},
    }


def apply_plan_override(plan, override):
    audit = {}
    if not override:
        return audit
    for key in ("year_min", "year_max"):
        if key in override:
            audit[key] = {"replaced": plan.get(key), "value": override[key]}
            plan[key] = override[key]
    if isinstance(override.get("facets"), dict):
        audit["facets"] = {"replaced": plan["facets"], "value": override["facets"]}
        plan["facets"] = {k: [str(x) for x in v] for k, v in override["facets"].items()}
    if isinstance(override.get("facet_keywords_add"), dict):
        for k, v in override["facet_keywords_add"].items():
            plan["facets"].setdefault(k, []).extend(str(x) for x in v)
        audit["facet_keywords_add"] = override["facet_keywords_add"]
    if isinstance(override.get("exclude_terms_add"), list):
        plan["exclude_terms"].extend(str(x) for x in override["exclude_terms_add"])
        audit["exclude_terms_add"] = override["exclude_terms_add"]
    if isinstance(override.get("authority_overrides"), dict):
        plan["authority_overrides"] = override["authority_overrides"]
        audit["authority_overrides"] = override["authority_overrides"]
    known = {"year_min", "year_max", "facets", "facet_keywords_add",
             "exclude_terms_add", "authority_overrides"}
    ignored = [k for k in override if k not in known]
    if ignored:
        audit["_ignored_unknown_keys"] = ignored
    plan["query_cards"] = build_query_cards(plan["facets"],
                                            [c["source"] for c in plan["query_cards"]],
                                            plan["year_min"], plan["year_max"])
    return audit


# --------------------------------------------------------------------------
# pipeline
# --------------------------------------------------------------------------

def apply_adjudications(clusters, flat):
    """Apply split / force-merge adjudications. Returns (clusters, audit)."""
    audit = []
    if not flat:
        return clusters, audit
    by_cluster = {c["cluster_id"]: c for c in clusters}
    # splits
    new_clusters = []
    for c in clusters:
        action = flat.get(c["cluster_id"])
        if action == "split" and len(c["record_ids"]) > 1:
            audit.append({"cluster": c["cluster_id"], "action": "split",
                          "members": c["record_ids"]})
            for rid in c["record_ids"]:
                new_clusters.append({"cluster_id": c["cluster_id"] + "-" + rid,
                                     "record_ids": [rid], "sources": [],
                                     "distinct_dois": [], "flags": ["split by adjudication"]})
        else:
            new_clusters.append(c)
    clusters = new_clusters
    # force merges
    merges = flat.get("__merge__") or []
    for pair in merges:
        if not (isinstance(pair, list) and len(pair) == 2):
            continue
        a, b = pair
        ca = next((c for c in clusters if c["cluster_id"] == a), None)
        cb = next((c for c in clusters if c["cluster_id"] == b), None)
        if ca and cb and ca is not cb:
            ca["record_ids"] = sorted(ca["record_ids"] + cb["record_ids"])
            ca["flags"] = ca.get("flags", []) + ["force-merged with %s by adjudication" % b]
            clusters.remove(cb)
            audit.append({"action": "force_merge", "pair": pair})
    return clusters, audit


def run_pipeline(case, task_text, files, flat=None, plan_override=None):
    records, ingest_log = ingest_all(case, files)
    sources = sorted({r["source"] for r in records})
    plan = draft_plan(case, task_text, sources)
    plan_audit = apply_plan_override(plan, plan_override or {})
    clusters, graph_audit = fedgraph.build_identity_graph(records)
    clusters, adj_audit = apply_adjudications(clusters, flat or {})
    by_id = {r["record_id"]: r for r in records}
    for c in clusters:  # refresh derived fields after adjudication
        recs = [by_id[r] for r in c["record_ids"]]
        c["sources"] = sorted({r["source"] for r in recs})
        c["distinct_dois"] = sorted({r["doi"] for r in recs if r["doi"]})
    merged_works = []
    for c in clusters:
        fo = None
        entry = (flat or {}).get(c["cluster_id"])
        if isinstance(entry, dict) and isinstance(entry.get("field_overrides"), dict):
            fo = entry["field_overrides"]
        merged_works.append(elect.elect_cluster(
            c, by_id, overrides=plan["authority_overrides"], field_overrides=fo))
    screened = []
    verdict_flips = []
    for m in merged_works:
        scr = elect.screen_work(m, plan["facets"], plan["year_min"],
                                plan["year_max"], plan["exclude_terms"])
        flip = (flat or {}).get(m["cluster_id"])
        if isinstance(flip, dict) and flip.get("verdict") in ("relevant", "not_relevant"):
            if flip["verdict"] != scr["verdict"]:
                verdict_flips.append({"cluster": m["cluster_id"],
                                      "replaced": scr["verdict"],
                                      "value": flip["verdict"]})
                scr["verdict"] = flip["verdict"]
                scr["reasons"].append("verdict set by adjudication (see audit)")
        elif flip in ("relevant", "not_relevant") and flip != scr["verdict"]:
            verdict_flips.append({"cluster": m["cluster_id"],
                                  "replaced": scr["verdict"], "value": flip})
            scr["verdict"] = flip
            scr["reasons"].append("verdict set by adjudication (see audit)")
        screened.append({"merged": m, "screening": scr})
    ranking = elect.rank_works(screened)
    coverage = elect.coverage_analysis(clusters, records, sources)
    execution_log = []
    for card in plan["query_cards"]:
        s = card["source"]
        n = sum(1 for r in records if r["source"] == s)
        execution_log.append({
            "source": s, "query": card["query"],
            "status": "responses_supplied_by_case" if n else "execution_pending_no_responses_supplied",
            "records_ingested": n,
            "pushed_facets": card["pushed_facets"],
            "postfilter_facets": card["postfilter_facets"],
            "degradations": card["degradations"],
            "note": ("case supplied this source's responses; treated as the "
                     "execution evidence, no live coverage claimed beyond them"
                     if n else
                     "no responses supplied and no live access assumed: query "
                     "is execution-ready, hit counts are NOT fabricated"),
        })
    status = "completed" if records else "partial"
    limits = []
    if not records:
        limits.append("no database responses were supplied in the input; "
                      "delivered the federation plan and execution-ready "
                      "queries only")
    if any(r["encoding_damage"] for r in records):
        limits.append("encoding-damaged records present; affected works carry "
                      "low-confidence screening verdicts")
    omissions = []
    cr = coverage["capture_recapture"]
    if cr["estimated_missed_chao"] > 0:
        omissions.append("capture-recapture (Chao lower bound %.1f) suggests "
                         "≈%.1f further works exist in the searched universe "
                         "beyond the %d observed; assumptions stated in coverage"
                         % (cr["chao_lower_bound"], cr["estimated_missed_chao"],
                            cr["observed_distinct_works"]))
    for s, gaps in coverage["systematic_field_gaps"].items():
        for g in gaps:
            omissions.append("source %s: %s" % (s, g))
    if not records:
        omissions.append("all sources unexecuted: coverage is unknown, not zero")
    relevant = [s for s in screened if s["screening"]["verdict"] == "relevant"]
    pool = build_pool(plan, records, clusters, screened, ranking, coverage,
                      execution_log, graph_audit, ingest_log, omissions,
                      status, limits, plan_audit, adj_audit, verdict_flips)
    result, unfilled = fill_contract(plan["case_id"], plan["contract"], pool)
    artifacts = {
        "merged_records": [dict(s["merged"], screening=s["screening"]) for s in screened],
        "search_plan": plan,
        "execution_log": execution_log,
        "dedup_audit": {"edges": graph_audit["edges"], "vetoes": graph_audit["vetoes"],
                        "adjudications": adj_audit, "verdict_flips": verdict_flips,
                        "plan_override_audit": plan_audit},
        "coverage": coverage,
        "ranking": ranking,
        "ingest_log": ingest_log,
    }
    # adjudication queue: flagged clusters + low/medium confidence verdicts
    queue = []
    for s in screened:
        m, scr = s["merged"], s["screening"]
        reasons = list(m["flags"])
        if m["conflicts"]:
            reasons.append("field conflicts: %s" % ", ".join(sorted(m["conflicts"])))
        if scr["confidence"] != "high":
            reasons.append("screening confidence %s" % scr["confidence"])
        if reasons:
            queue.append({"cluster_id": m["cluster_id"], "title": m.get("title"),
                          "current_verdict": scr["verdict"],
                          "concluded_action": "keep",
                          "queue_reasons": reasons})
    return result, artifacts, pool, queue, unfilled


def build_pool(plan, records, clusters, screened, ranking, coverage,
               execution_log, graph_audit, ingest_log, omissions, status,
               limits, plan_audit, adj_audit, verdict_flips):
    merged = [s["merged"] for s in screened]
    relevant = [s for s in screened if s["screening"]["verdict"] == "relevant"]
    not_relevant = [s for s in screened if s["screening"]["verdict"] != "relevant"]
    candidates = []
    rank_by_cluster = {r["cluster_id"]: r for r in ranking}
    for s in screened:
        m, scr = s["merged"], s["screening"]
        candidates.append({
            "cluster_id": m["cluster_id"], "title": m.get("title"),
            "authors": m.get("authors"), "journal": m.get("journal"),
            "year": m.get("year"), "doi": m.get("doi"), "pmid": m.get("pmid"),
            "arxiv_id": m.get("arxiv_id"), "type": m.get("type"),
            "abstract": m.get("abstract"), "retracted": m["retracted"],
            "sources": m["sources"], "member_record_ids": m["member_record_ids"],
            "verdict": scr["verdict"], "verdict_confidence": scr["confidence"],
            "verdict_reasons": scr["reasons"],
            "rank": rank_by_cluster.get(m["cluster_id"], {}).get("rank"),
            "rank_basis": rank_by_cluster.get(m["cluster_id"], {}).get("basis"),
            "field_provenance": {f: {"source": e["source"], "record_id": e["record_id"],
                                     "status": e["status"]}
                                 for f, e in m["field_elections"].items()},
            "conflicts": m["conflicts"],
        })
    candidates.sort(key=lambda c: (c["rank"] is None, c["rank"] or 999, c["cluster_id"]))
    flow = {
        "records_ingested": len(records),
        "sources": sorted({r["source"] for r in records}),
        "distinct_works_after_federation": len(clusters),
        "duplicates_removed": len(records) - len(clusters),
        "relevant": len(relevant), "not_relevant": len(not_relevant),
        "retracted_flagged": sum(1 for m in merged if m["retracted"]),
    }
    uncertainties = []
    for s in screened:
        if s["screening"]["confidence"] != "high":
            uncertainties.append({"cluster_id": s["merged"]["cluster_id"],
                                  "issue": "screening confidence %s" % s["screening"]["confidence"],
                                  "concluded_verdict": s["screening"]["verdict"]})
    pool = {
        "case_id": plan["case_id"],
        "status": status, "status_limits": limits,
        "research_question": plan["question"],
        "search_strategy": {"facets": plan["facets"], "facet_source": plan["facet_source"],
                            "year_min": plan["year_min"], "year_max": plan["year_max"],
                            "exclude_terms": plan["exclude_terms"],
                            "standard_notes": plan["standard_notes"]},
        "queries": plan["query_cards"],
        "execution_log": execution_log,
        "candidate_records": candidates,
        "merged_records": candidates,
        "ranked_records": [c for c in candidates if c["rank"]],
        "ranking": ranking,
        "screening_basis": [{"cluster_id": s["merged"]["cluster_id"],
                             "verdict": s["screening"]["verdict"],
                             "reasons": s["screening"]["reasons"],
                             "facet_evidence": s["screening"]["facet_evidence"]}
                            for s in screened],
        "dedup_audit": {"edges": graph_audit["edges"], "vetoes": graph_audit["vetoes"],
                        "adjudications": adj_audit, "verdict_flips": verdict_flips},
        "coverage": coverage,
        "omissions": omissions,
        "flow_counts": flow,
        "provenance": [{"cluster_id": m["cluster_id"],
                        "members": [{"record_id": rid} for rid in m["member_record_ids"]],
                        "field_provenance": {f: e["source"] for f, e in m["field_elections"].items()}}
                       for m in merged],
        "uncertainties": uncertainties,
        "sources": sorted({r["source"] for r in records}),
        "ingest_log": ingest_log,
        "change_records": {"plan_override_audit": plan_audit,
                           "adjudications": adj_audit, "verdict_flips": verdict_flips},
        "method": ("identity-graph federation (weighted identity edges + vetoes) -> "
                   "authority-weighted field election with concluded values and "
                   "listed dissent -> Chapman/Chao capture-recapture coverage "
                   "estimation -> polarity-aware facet screening with concluded "
                   "verdicts and ranking; nothing deleted from the federation record"),
    }
    return pool


ALIASES = {
    "候选文献": "candidate_records", "候选集": "candidate_records",
    "检索结果": "candidate_records", "合并结果": "merged_records",
    "合并记录": "merged_records", "排序结果": "ranked_records",
    "排序": "ranking", "排名": "ranking", "筛选结果": "screening_basis",
    "筛选依据": "screening_basis", "相关性依据": "screening_basis",
    "检索策略": "search_strategy", "查询式": "queries", "检索式": "queries",
    "执行日志": "execution_log", "检索日志": "execution_log",
    "去重审计": "dedup_audit", "去重记录": "dedup_audit",
    "覆盖分析": "coverage", "覆盖率": "coverage",
    "遗漏说明": "omissions", "遗漏": "omissions", "缺失说明": "omissions",
    "来源定位": "provenance", "来源": "sources", "证据记录": "screening_basis",
    "状态说明": "status", "运行状态": "status", "状态": "status",
    "不确定性": "uncertainties", "流程计数": "flow_counts", "计数": "flow_counts",
    "研究问题": "research_question", "方法": "method", "变更记录": "change_records",
}


def fill_contract(case_id, contract_fields, pool):
    result = {"case_id": case_id}
    unfilled = []
    fields = list(contract_fields) if contract_fields else []
    if not fields:
        fields = ["status", "candidate_records", "ranking", "screening_basis",
                  "coverage", "omissions", "execution_log", "uncertainties"]
    for f in fields:
        if f == "case_id":
            continue
        key = f if f in pool else ALIASES.get(f)
        if key and key in pool:
            result[f] = pool[key]
        else:
            result[f] = None
            unfilled.append({"field": f,
                             "reason": "no federation artifact maps to this "
                                       "contract field; left null rather than fabricated"})
    # always carry the core deliverables alongside the contract fields
    for k in ("status", "status_limits", "candidate_records", "ranking",
              "coverage", "omissions", "flow_counts", "method",
              "change_records", "dedup_audit", "execution_log",
              "screening_basis", "uncertainties", "queries"):
        result.setdefault(k, pool.get(k))
    result["unfilled_contract_fields"] = unfilled
    return result, unfilled


# --------------------------------------------------------------------------
# outputs / review / verify / fallback
# --------------------------------------------------------------------------

def write_outputs(out_dir, result, artifacts):
    os.makedirs(out_dir, exist_ok=True)
    def dump(name, obj):
        with open(os.path.join(out_dir, name), "w", encoding="utf-8") as fh:
            json.dump(obj, fh, ensure_ascii=False, indent=2, sort_keys=True)
    dump("result.json", result)
    dump("merged_records.json", artifacts["merged_records"])
    dump("search_plan.json", artifacts["search_plan"])
    dump("execution_log.json", artifacts["execution_log"])
    dump("dedup_audit.json", artifacts["dedup_audit"])
    dump("coverage.json", artifacts["coverage"])
    dump("ranking.json", artifacts["ranking"])
    with open(os.path.join(out_dir, "federation_ledger.md"), "w", encoding="utf-8") as fh:
        fh.write(render_ledger(result, artifacts))


def render_ledger(result, artifacts):
    plan = artifacts["search_plan"]
    cov = artifacts["coverage"]
    lines = ["# Federation ledger — case %s" % result.get("case_id"), "",
             "Status: **%s**" % result.get("status")]
    for lim in result.get("status_limits") or []:
        lines.append("- limit: %s" % lim)
    lines += ["", "## Research question", "", plan.get("question") or "(not stated)", "",
              "## Facets (draft source: %s)" % plan.get("facet_source"), ""]
    for k, v in plan["facets"].items():
        lines.append("- %s: %s" % (k, ", ".join(v)))
    lines += ["", "## Query cards (pushdown vs post-filter)", ""]
    for c in plan["query_cards"]:
        lines.append("### %s" % c["source"])
        lines.append("- query: `%s`" % c["query"])
        lines.append("- pushed facets: %s" % (", ".join(c["pushed_facets"]) or "none"))
        lines.append("- post-filter facets: %s" % (", ".join(c["postfilter_facets"]) or "none"))
        for d in c["degradations"]:
            lines.append("- degradation: %s" % d)
    lines += ["", "## Execution log", ""]
    for e in artifacts["execution_log"]:
        lines.append("- %s: %s, %d records ingested" % (e["source"], e["status"], e["records_ingested"]))
    lines += ["", "## Federated works", ""]
    for m in artifacts["merged_records"]:
        scr = m["screening"]
        lines.append("### %s — %s" % (m["cluster_id"], m.get("title")))
        lines.append("- verdict: **%s** (%s confidence); sources: %s; members: %s"
                     % (scr["verdict"], scr["confidence"], ", ".join(m["sources"]),
                        ", ".join(m["member_record_ids"])))
        for r in scr["reasons"]:
            lines.append("- reason: %s" % r)
        for f, confs in m["conflicts"].items():
            lines.append("- conflict on %s: elected %r from %s; dissent: %s"
                         % (f, m.get(f), m["field_elections"][f]["source"],
                            "; ".join("%r (%s)" % (c["value"], c["source"]) for c in confs)))
        if m["retracted"]:
            lines.append("- **RETRACTED** (flag propagated from a member record; kept and marked)")
    cr = cov["capture_recapture"]
    lines += ["", "## Coverage", "",
              "- observed distinct works: %d" % cr["observed_distinct_works"],
              "- Chao lower-bound estimate: %.1f (estimated missed ≈ %.1f)"
              % (cr["chao_lower_bound"], cr["estimated_missed_chao"]),
              "- assumptions: %s" % cr["assumptions"], ""]
    for s, ps in cov["per_source"].items():
        lines.append("- %s: %d records, %d clusters, %d unique"
                     % (s, ps["records_retrieved"], ps["clusters_contributed"], ps["unique_clusters"]))
    lines += ["", "## Omissions", ""]
    for o in result.get("omissions") or []:
        lines.append("- %s" % o)
    lines += ["", "## Dedup audit (summary)", "",
              "- identity edges accepted: %d" % len(artifacts["dedup_audit"]["edges"]),
              "- vetoes (kept separate): %d" % len(artifacts["dedup_audit"]["vetoes"])]
    for v in artifacts["dedup_audit"]["vetoes"]:
        lines.append("- veto %s: %s" % (" × ".join(v["pair"]), v["veto"]))
    lines += ["", "## Re-run", "",
              "```bash",
              "python3 /skills/weekly-skill/fedsearch.py --auto --input-dir /input --work-dir /app/work --out-dir /app/output",
              "```", ""]
    return "\n".join(lines)


def write_work(work_dir, artifacts, queue):
    os.makedirs(work_dir, exist_ok=True)
    with open(os.path.join(work_dir, "plan.json"), "w", encoding="utf-8") as fh:
        json.dump(artifacts["search_plan"], fh, ensure_ascii=False, indent=2, sort_keys=True)
    flat = {}
    for q in queue:
        flat[q["cluster_id"]] = "keep"
    flat_path = os.path.join(work_dir, "adjudicate_flat.json")
    if not os.path.exists(flat_path):
        with open(flat_path, "w", encoding="utf-8") as fh:
            json.dump(flat, fh, ensure_ascii=False, indent=2, sort_keys=True)
    lines = ["# Adjudication queue (every entry already carries a concluded action)", "",
             "Edit ONLY `adjudicate_flat.json` in this directory. Values:",
             "- `\"C###\": \"keep\"` (default) or `\"split\"` to break a cluster apart",
             "- `\"C###\": {\"verdict\": \"relevant\"|\"not_relevant\"}` to flip a verdict",
             "- `\"C###\": {\"field_overrides\": {\"year\": 2024}}` to override an elected field",
             "- `\"__merge__\": [[\"C001\", \"C002\"]]` to force-merge two clusters",
             "- `\"__plan__\": {\"facets\": {...}, \"facet_keywords_add\": {...}, \"year_min\": 2020, \"exclude_terms_add\": [...], \"authority_overrides\": {...}}` to correct the plan",
             "plan.json is a read-only draft: build re-drafts it and ignores hand edits.", ""]
    for q in queue:
        lines.append("## %s — %s" % (q["cluster_id"], q["title"]))
        lines.append("- concluded action: keep; current verdict: %s" % q["current_verdict"])
        for r in q["queue_reasons"]:
            lines.append("- queue reason: %s" % r)
        lines.append("")
    with open(os.path.join(work_dir, "review.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))


def self_check(result, artifacts):
    checks = {}
    checks["case_id_present"] = bool(result.get("case_id")) and result["case_id"] != "unknown"
    checks["contract_fields_present"] = all(
        f in result for f in (artifacts["search_plan"].get("contract") or []))
    merged = artifacts["merged_records"]
    checks["every_work_concluded"] = all(
        m["screening"]["verdict"] in ("relevant", "not_relevant") for m in merged)
    checks["every_field_has_provenance"] = all(
        all(e["status"] for e in m["field_elections"].values()) for m in merged)
    flow = result.get("flow_counts") or {}
    checks["counts_consistent"] = (
        flow.get("distinct_works_after_federation") == len(merged) and
        (flow.get("relevant", 0) + flow.get("not_relevant", 0)) == len(merged))
    checks["ranking_matches_verdicts"] = all(
        any(m["cluster_id"] == r["cluster_id"] and
            m["screening"]["verdict"] == "relevant" for m in merged)
        for r in artifacts["ranking"])
    return checks


def fallback_partial(out_dir, case_id, contract, error):
    os.makedirs(out_dir, exist_ok=True)
    result = {"case_id": case_id or "unknown", "status": "partial",
              "status_limits": ["pipeline failure: %s" % error],
              "candidate_records": [], "ranking": [], "omissions":
              ["federation did not complete; no records are claimed"],
              "uncertainties": [{"issue": str(error)}]}
    for f in contract or []:
        result.setdefault(f, None)
    with open(os.path.join(out_dir, "result.json"), "w", encoding="utf-8") as fh:
        json.dump(result, fh, ensure_ascii=False, indent=2, sort_keys=True)
    with open(os.path.join(out_dir, "federation_ledger.md"), "w", encoding="utf-8") as fh:
        fh.write("# Federation ledger (partial)\n\nPipeline failure: %s\n" % error)
    return result


def missing_line(queue, unfilled):
    qids = [q["cluster_id"] for q in queue]
    uf = [u["field"] for u in unfilled]
    return "MISSING: adjudication_queue=%s unfilled_contract_fields=%s" % (qids, uf)


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def cmd_auto(args):
    case, task_text, files = scan_inputs(args.input_dir)
    result, artifacts, pool, queue, unfilled = run_pipeline(case, task_text, files)
    write_outputs(args.out_dir, result, artifacts)
    write_work(args.work_dir, artifacts, queue)
    checks = self_check(result, artifacts)
    print("federated %d records -> %d distinct works (%d relevant)"
          % (pool["flow_counts"]["records_ingested"],
             pool["flow_counts"]["distinct_works_after_federation"],
             pool["flow_counts"]["relevant"]))
    print(missing_line(queue, unfilled))
    print("SELF_CHECK: %s %s" % ("PASS" if all(checks.values()) else "FAIL", checks))
    return 0 if all(checks.values()) else 1


def cmd_build(args):
    case, task_text, files = scan_inputs(args.input_dir)
    flat = {}
    flat_path = os.path.join(args.work_dir, "adjudicate_flat.json")
    if os.path.exists(flat_path):
        flat = json.load(open(flat_path, encoding="utf-8"))
    plan_override = flat.pop("__plan__", {}) if isinstance(flat, dict) else {}
    result, artifacts, pool, queue, unfilled = run_pipeline(
        case, task_text, files, flat=flat, plan_override=plan_override)
    write_outputs(args.out_dir, result, artifacts)
    write_work(args.work_dir, artifacts, queue)
    checks = self_check(result, artifacts)
    print("build applied adjudications: %s" % json.dumps(
        artifacts["dedup_audit"]["adjudications"], ensure_ascii=False))
    print("verdict flips: %s" % json.dumps(
        artifacts["dedup_audit"]["verdict_flips"], ensure_ascii=False))
    print(missing_line(queue, unfilled))
    print("SELF_CHECK: %s %s" % ("PASS" if all(checks.values()) else "FAIL", checks))
    return 0 if all(checks.values()) else 1


def cmd_verify(args):
    result = json.load(open(args.result, encoding="utf-8"))
    out_dir = os.path.dirname(os.path.abspath(args.result))
    problems = []
    if not result.get("case_id") or result["case_id"] == "unknown":
        problems.append("case_id missing/unknown")
    merged_path = os.path.join(out_dir, "merged_records.json")
    if os.path.exists(merged_path):
        merged = json.load(open(merged_path, encoding="utf-8"))
        flow = result.get("flow_counts") or {}
        if flow.get("distinct_works_after_federation") != len(merged):
            problems.append("flow distinct count != merged_records length")
        rel = sum(1 for m in merged if m["screening"]["verdict"] == "relevant")
        if flow.get("relevant") != rel:
            problems.append("flow relevant count != verdicts in merged_records")
        for m in merged:
            if m["screening"]["verdict"] not in ("relevant", "not_relevant"):
                problems.append("unconcluded verdict on %s" % m["cluster_id"])
        rank_ids = {r["cluster_id"] for r in result.get("ranking") or []}
        rel_ids = {m["cluster_id"] for m in merged if m["screening"]["verdict"] == "relevant"}
        if rank_ids != rel_ids:
            problems.append("ranking set != relevant set")
    else:
        problems.append("merged_records.json missing next to result.json")
    if problems:
        print("VERIFY: FAIL")
        for p in problems:
            print("- %s" % p)
        return 1
    print("VERIFY: PASS")
    return 0


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd")
    p.add_argument("--auto", action="store_true", help="init + full run in one command")
    p.add_argument("--input-dir", default="/input")
    p.add_argument("--work-dir", default="/app/work")
    p.add_argument("--out-dir", default="/app/output")
    vp = sub.add_parser("verify")
    vp.add_argument("result")
    bp = sub.add_parser("build")
    bp.add_argument("--input-dir", default="/input")
    bp.add_argument("--work-dir", default="/app/work")
    bp.add_argument("--out-dir", default="/app/output")
    args = p.parse_args()
    try:
        if args.cmd == "verify":
            return cmd_verify(args)
        if args.cmd == "build":
            return cmd_build(args)
        return cmd_auto(args)
    except Exception as e:
        case_id, contract = "unknown", []
        try:
            case, _t, _f = scan_inputs(getattr(args, "input_dir", "/input"))
            case_id, _q, contract = find_case_fields(case)
        except Exception:
            pass
        fallback_partial(getattr(args, "out_dir", "/app/output"), case_id, contract, e)
        print("SELF_CHECK: FAIL (partial fallback written: %s)" % e)
        return 1


if __name__ == "__main__":
    sys.exit(main())
