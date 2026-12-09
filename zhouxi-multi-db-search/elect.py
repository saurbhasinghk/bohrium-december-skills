"""elect.py — authority-weighted field election, coverage estimation, screening.

Part of the zhouxi multi-database federation skill. Standard library only.

Three mechanisms live here, each deliberately different from a longest-value
merge:

1. Field election: every candidate value for a field is scored by the
   supplying source's *per-field authority* (Crossref is authoritative for
   the DOI and year of record, PubMed for PMID/MeSH, a preprint server is
   authoritative for nothing once a published version exists). The winner
   is the concluded value; dissenting values stay listed as conflicts with
   their sources. No field is left undecided: ties break deterministically
   and the tie is recorded.

2. Coverage estimation: beyond counting unique contributions, the overlap
   structure feeds a Chapman capture-recapture estimate (pairwise) and a
   Chao lower-bound estimate (multi-source) of the total relevant universe,
   so "what did we probably miss" is a number with stated assumptions,
   not a shrug.

3. Screening layer: each merged work is screened against the plan facets
   with word-boundary matching and negation awareness, producing a
   concluded verdict (relevant / not_relevant) with quoted evidence, and
   a rank. Nothing is deleted from the federation record; screening is
   layered on top with per-record reasons.
"""
import math
import re

from fedgraph import fold_text

# --------------------------------------------------------------------------
# source authority (per-field). Higher = more authoritative for that field.
# --------------------------------------------------------------------------

SOURCE_FAMILIES = {
    "crossref": "registry", "publisher": "registry", "doi": "registry",
    "pubmed": "index", "medline": "index", "europepmc": "index",
    "scopus": "index", "wos": "index", "webofscience": "index",
    "openalex": "aggregator", "semanticscholar": "aggregator",
    "semantic_scholar": "aggregator", "lens": "aggregator",
    "arxiv": "preprint", "medrxiv": "preprint", "biorxiv": "preprint",
    "cnki": "regional", "wanfang": "regional",
}

FIELD_AUTHORITY = {
    # field -> {family: score}
    "doi":      {"registry": 10, "index": 7, "aggregator": 6, "regional": 5, "preprint": 3},
    "year":     {"registry": 10, "index": 7, "aggregator": 6, "regional": 5, "preprint": 2},
    "journal":  {"registry": 9, "index": 8, "aggregator": 6, "regional": 6, "preprint": 1},
    "volume":   {"registry": 10, "index": 7, "aggregator": 5, "regional": 5, "preprint": 0},
    "pages":    {"registry": 10, "index": 7, "aggregator": 5, "regional": 5, "preprint": 0},
    "pmid":     {"index": 10, "aggregator": 5, "registry": 3, "regional": 2, "preprint": 0},
    "title":    {"registry": 8, "index": 8, "aggregator": 6, "regional": 6, "preprint": 5},
    "authors":  {"registry": 8, "index": 8, "aggregator": 7, "regional": 6, "preprint": 6},
    "abstract": {"index": 8, "registry": 6, "aggregator": 7, "regional": 6, "preprint": 6},
    "type":     {"registry": 9, "index": 8, "aggregator": 6, "regional": 6, "preprint": 4},
    "arxiv_id": {"preprint": 10, "aggregator": 6, "index": 4, "registry": 3, "regional": 2},
}
DEFAULT_AUTHORITY = 4


def source_family(source):
    s = re.sub(r"[^a-z]", "", str(source).lower())
    for key, fam in SOURCE_FAMILIES.items():
        if key.replace("_", "") in s:
            return fam
    return "other"


def _authority(field, source, overrides=None):
    if overrides:
        v = (overrides.get(field) or {}).get(source)
        if v is not None:
            return float(v)
    fam = source_family(source)
    return FIELD_AUTHORITY.get(field, {}).get(fam, DEFAULT_AUTHORITY)


def _value_key(field, v):
    if field == "authors":
        return tuple((a.get("surname", "").lower(), a.get("initials", "")[:1]) for a in v)
    if field == "title":
        return fold_text(v)
    if isinstance(v, str):
        return v.strip().lower()
    return v


def elect_field(field, candidates, overrides=None):
    """candidates: [{record_id, source, value}]. Returns election dict."""
    usable = [c for c in candidates if c.get("value") not in (None, "", [])]
    if not usable:
        return {"value": None, "source": None, "record_id": None,
                "status": "missing_everywhere", "conflicts": [], "votes": []}
    scored = []
    for c in usable:
        score = _authority(field, c["source"], overrides)
        # completeness bonus: longer author lists / abstracts carry more signal
        if field == "authors":
            score += min(len(c["value"]), 10) * 0.05
        if field in ("abstract", "title") and isinstance(c["value"], str):
            score += min(len(c["value"]), 2000) / 20000.0
        scored.append(dict(c, score=round(score, 3)))
    scored.sort(key=lambda c: (-c["score"], c["record_id"]))
    winner = scored[0]
    wkey = _value_key(field, winner["value"])
    conflicts, votes = [], []
    for c in scored:
        votes.append({"record_id": c["record_id"], "source": c["source"],
                      "score": c["score"], "value": c["value"]})
        if _value_key(field, c["value"]) != wkey:
            conflicts.append({"record_id": c["record_id"], "source": c["source"],
                              "value": c["value"], "score": c["score"]})
    status = "elected"
    if conflicts:
        status = "elected_with_conflict"
        if len(scored) > 1 and scored[1]["score"] == winner["score"] and \
                _value_key(field, scored[1]["value"]) != wkey:
            status = "elected_tie_broken_by_record_order"
    return {"value": winner["value"], "source": winner["source"],
            "record_id": winner["record_id"], "status": status,
            "conflicts": conflicts, "votes": votes}


ELECT_FIELDS = ("title", "authors", "journal", "year", "doi", "pmid",
                "arxiv_id", "abstract", "type", "volume", "pages")


def elect_cluster(cluster, by_id, overrides=None, field_overrides=None):
    recs = [by_id[r] for r in cluster["record_ids"]]
    elections = {}
    for f in ELECT_FIELDS:
        cands = [{"record_id": r["record_id"], "source": r["source"],
                  "value": r.get(f)} for r in recs]
        elections[f] = elect_field(f, cands, overrides)
    merged = {f: elections[f]["value"] for f in ELECT_FIELDS}
    # version-of-record rule: a published DOI outranks a preprint DOI
    dois = sorted({r["doi"] for r in recs if r["doi"]})
    versions = []
    for r in recs:
        versions.append({"record_id": r["record_id"], "source": r["source"],
                         "doi": r["doi"], "year": r["year"], "type": r["type"],
                         "journal": r["journal"]})
    retracted = any(r["retracted"] for r in recs)
    merged.update({
        "cluster_id": cluster["cluster_id"],
        "member_record_ids": cluster["record_ids"],
        "sources": cluster["sources"],
        "n_sources": len(cluster["sources"]),
        "distinct_dois": dois,
        "versions": versions,
        "retracted": retracted,
        "status": "retracted" if retracted else "no_retraction_flag_reported",
        "encoding_damage_members": [r["record_id"] for r in recs if r["encoding_damage"]],
        "field_elections": elections,
        "conflicts": {f: e["conflicts"] for f, e in elections.items() if e["conflicts"]},
        "flags": list(cluster["flags"]),
    })
    if field_overrides:
        applied = {}
        for f, v in field_overrides.items():
            if f in ELECT_FIELDS:
                applied[f] = {"replaced": merged.get(f), "value": v}
                merged[f] = v
        if applied:
            merged["field_override_audit"] = applied
    return merged


# --------------------------------------------------------------------------
# coverage + capture-recapture
# --------------------------------------------------------------------------

def chapman(n1, n2, m):
    """Chapman capture-recapture estimate of universe size from two sources."""
    if m == 0:
        return None
    return ((n1 + 1) * (n2 + 1) / (m + 1)) - 1


def chao_lower_bound(freq):
    """Chao1 lower bound from capture frequencies {times_seen: count}."""
    s_obs = sum(freq.values())
    f1 = freq.get(1, 0)
    f2 = freq.get(2, 0)
    if f1 == 0:
        return float(s_obs)
    if f2 == 0:
        return s_obs + f1 * (f1 - 1) / 2.0
    return s_obs + (f1 * f1) / (2.0 * f2)


def coverage_analysis(clusters, records, sources):
    by_id = {r["record_id"]: r for r in records}
    per_source = {}
    for s in sources:
        mine = [c for c in clusters if s in c["sources"]]
        unique = [c for c in clusters if c["sources"] == [s]]
        per_source[s] = {
            "records_retrieved": sum(1 for r in records if r["source"] == s),
            "clusters_contributed": len(mine),
            "unique_clusters": len(unique),
            "unique_cluster_ids": [c["cluster_id"] for c in unique],
        }
    overlaps = {}
    for i, a in enumerate(sources):
        for b in sources[i + 1:]:
            both = sum(1 for c in clusters if a in c["sources"] and b in c["sources"])
            overlaps["%s ∩ %s" % (a, b)] = both
    # capture-recapture
    pairwise = {}
    for i, a in enumerate(sources):
        for b in sources[i + 1:]:
            n1 = per_source[a]["clusters_contributed"]
            n2 = per_source[b]["clusters_contributed"]
            m = overlaps["%s ∩ %s" % (a, b)]
            est = chapman(n1, n2, m)
            pairwise["%s × %s" % (a, b)] = {
                "n1": n1, "n2": n2, "overlap": m,
                "chapman_estimate": round(est, 1) if est is not None else None,
                "note": None if est is not None else
                        "zero overlap: estimator undefined, sources may cover disjoint literatures",
            }
    freq = {}
    for c in clusters:
        k = len(c["sources"])
        freq[k] = freq.get(k, 0) + 1
    observed = len(clusters)
    chao = chao_lower_bound(freq)
    ests = [v["chapman_estimate"] for v in pairwise.values() if v["chapman_estimate"]]
    median_est = sorted(ests)[len(ests) // 2] if ests else None
    # systematic field gaps per source
    gaps = {}
    for s in sources:
        recs = [r for r in records if r["source"] == s]
        if not recs:
            continue
        gaps[s] = []
        for f in ("doi", "pmid", "abstract", "volume", "pages", "journal", "year"):
            present = sum(1 for r in recs if r.get(f))
            if present / len(recs) < 0.5:
                gaps[s].append("%s present in %d/%d records" % (f, present, len(recs)))
    return {
        "per_source": per_source,
        "pairwise_overlaps": overlaps,
        "capture_recapture": {
            "pairwise_chapman": pairwise,
            "chao_lower_bound": round(chao, 1),
            "median_pairwise_estimate": median_est,
            "observed_distinct_works": observed,
            "estimated_missed_chao": round(max(chao - observed, 0.0), 1),
            "assumptions": ("Capture-recapture assumes source captures are "
                            "approximately independent and every work has a "
                            "nonzero capture probability in each source. "
                            "Bibliographic sources violate strict independence "
                            "(shared indexing feeds), so treat estimates as "
                            "lower-bound guidance, not exact counts."),
        },
        "systematic_field_gaps": gaps,
    }


# --------------------------------------------------------------------------
# screening layer (facet evidence with polarity)
# --------------------------------------------------------------------------

NEGATION_BEFORE = ("not", "no", "without", "never", "non", "lack", "lacking",
                   "absence of", "free of", "未", "无", "不", "没有", "缺乏")
NEGATION_AFTER = ("was not", "were not", "is not", "are not", "not observed",
                  "not detected", "not used", "not included", "excluded",
                  "未见", "未检出", "未使用", "不含")


def _term_pattern(term):
    t = term.strip().lower()
    if re.search(r"[\u4e00-\u9fff]", t):
        return re.compile(re.escape(t))
    # word-boundary match; hyphenated terms match hyphen or space joins.
    # The boundary guard is what stops "lead" firing inside "lead-free"
    # as a positive lead hit, and "rat" firing inside "rates".
    pat = re.escape(t).replace(r"\-", r"[\-\s]").replace(r"\ ", r"[\-\s]")
    # plural tolerance: multiword terms and long words may take a trailing
    # "s" ("solar cell" -> "solar cells"); short single tokens may not
    # ("lead" must not fire on the verb "leads", "rat" not on "rates").
    last = re.split(r"[\-\s]", t)[-1]
    plural = "s?" if (" " in t or "-" in t or len(last) >= 5) else ""
    return re.compile(r"(?<![a-z0-9])" + pat + plural + r"(?![a-z0-9])")


def find_term_evidence(text, term):
    """Return [{quote, polarity}] for a term in text (polarity-aware)."""
    if not text:
        return []
    low = text.lower()
    pat = _term_pattern(term)
    out = []
    for m in pat.finditer(low):
        start, end = m.start(), m.end()
        window_before = low[max(0, start - 60):start]
        window_after = low[end:end + 40]
        negated = any(re.search(r"(?<![a-z])" + re.escape(n) + r"(?![a-z])\s*$|"
                                r"(?<![a-z])" + re.escape(n) + r"(?![a-z])[^.;]{0,30}$",
                                window_before) for n in NEGATION_BEFORE)
        if not negated:
            negated = any(n in window_after for n in NEGATION_AFTER)
        # hyphen-negated compounds: "lead-free" negates "lead"
        if not negated and re.match(r"-free\b", low[end:end + 6]):
            negated = True
        sent_start = max(low.rfind(".", 0, start), low.rfind("。", 0, start)) + 1
        sent_end = low.find(".", end)
        if sent_end == -1:
            sent_end = min(len(text), end + 160)
        quote = text[sent_start:sent_end + 1].strip()
        out.append({"term": term, "quote": quote[:300],
                    "polarity": "negated" if negated else "positive"})
    return out


def screen_work(merged, facets, year_min=None, year_max=None, exclude_terms=()):
    """Conclude a relevance verdict for one merged work. Always concluded."""
    text = " ".join(x for x in (merged.get("title") or "",
                                merged.get("abstract") or "") if x)
    facet_hits = {}
    for name, terms in facets.items():
        ev = []
        for t in terms:
            ev.extend(find_term_evidence(text, t))
        facet_hits[name] = ev
    core = [n for n, spec in facets.items()]  # all facets are core by default
    positive = {n: [e for e in ev if e["polarity"] == "positive"]
                for n, ev in facet_hits.items()}
    negated_only = [n for n, ev in facet_hits.items()
                    if ev and not positive[n]]
    missing = [n for n, ev in facet_hits.items() if not ev]
    excl_ev = []
    for t in exclude_terms:
        excl_ev.extend([e for e in find_term_evidence(text, t)
                        if e["polarity"] == "positive"])
    year = merged.get("year")
    reasons = []
    verdict = "relevant"
    if excl_ev:
        verdict = "not_relevant"
        reasons.append("exclusion term matched: %s" % excl_ev[0]["term"])
    if negated_only:
        verdict = "not_relevant"
        reasons.append("facet(s) present only in negated form: %s" % ", ".join(negated_only))
    if missing:
        verdict = "not_relevant"
        reasons.append("no evidence for facet(s): %s" % ", ".join(missing))
    if year_min and year and year < year_min:
        verdict = "not_relevant"
        reasons.append("year %d before window start %d" % (year, year_min))
    if year_max and year and year > year_max:
        verdict = "not_relevant"
        reasons.append("year %d after window end %d" % (year, year_max))
    if merged.get("retracted"):
        reasons.append("RETRACTED: kept in the federation record and flagged; "
                       "excluded from the relevant set")
        verdict = "not_relevant"
    if verdict == "relevant":
        reasons.append("all %d facets positively evidenced" % len(core))
    facet_score = (sum(1 for n in core if positive[n]) / len(core)) if core else 0.0
    confidence = "high" if (verdict == "relevant" and facet_score == 1.0) or \
        (verdict == "not_relevant" and (excl_ev or negated_only)) else "medium"
    if merged.get("encoding_damage_members"):
        confidence = "low"
        reasons.append("encoding-damaged member(s): title/abstract evidence "
                       "may be incomplete")
    return {
        "verdict": verdict,
        "confidence": confidence,
        "reasons": reasons,
        "facet_evidence": facet_hits,
        "facet_coverage": round(facet_score, 3),
        "exclusion_evidence": excl_ev,
    }


def rank_works(screened):
    """Rank relevant works: facet coverage, corroboration, recency."""
    rel = [s for s in screened if s["screening"]["verdict"] == "relevant"]
    def key(s):
        m = s["merged"]
        return (-s["screening"]["facet_coverage"], -m["n_sources"],
                -(m.get("year") or 0), m["cluster_id"])
    rel.sort(key=key)
    ranking = []
    for i, s in enumerate(rel, 1):
        ranking.append({
            "rank": i, "cluster_id": s["merged"]["cluster_id"],
            "title": s["merged"].get("title"),
            "basis": ("facet coverage %.2f; corroborated by %d source(s); year %s"
                      % (s["screening"]["facet_coverage"], s["merged"]["n_sources"],
                         s["merged"].get("year"))),
        })
    return ranking
