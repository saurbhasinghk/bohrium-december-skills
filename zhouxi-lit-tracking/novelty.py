#!/usr/bin/env python3
"""Novelty / proximity scoring + token-bucket alert allocation.

Distinct design (zhouxi build): instead of keyword-block
relevance grades, each ledger event is scored on three axes —
concept relevance with polarity, TF-IDF novelty against the
baseline corpus centroid (how much this record moves the
picture), and citation-neighbourhood proximity to the seed set
(bibliographic coupling / shared authors / shared venue).
Alerts are allocated from a per-window token bucket so alert
volume is budgeted, not firehosed; retractions bypass the
bucket and the bypass is logged.
"""
import math, re
from collections import Counter
from ledger import tokens, fold, concept_polarity, surname_set

STOP = set("""a an the of for and or in on to with by from at as is are was were be been
this that these those we our their its it into over under between using use used based
study studies paper research results result method methods approach analysis data show shows
showed found report reports new novel toward towards via per""".split())


def tfidf_vectors(docs):
    """docs: list of token lists -> (vectors list of dict, idf dict)."""
    n = max(len(docs), 1)
    df = Counter()
    for d in docs:
        for t in set(d):
            df[t] += 1
    idf = {t: math.log((n + 1) / (c + 1)) + 1.0 for t, c in df.items()}
    vecs = []
    for d in docs:
        c = Counter(d)
        v = {t: (1 + math.log(cnt)) * idf[t] for t, cnt in c.items() if t in idf}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        vecs.append({t: x / norm for t, x in v.items()})
    return vecs, idf


def centroid(vecs):
    if not vecs:
        return {}
    c = Counter()
    for v in vecs:
        for t, x in v.items():
            c[t] += x
    c = {t: x / len(vecs) for t, x in c.items()}
    norm = math.sqrt(sum(x * x for x in c.values())) or 1.0
    return {t: x / norm for t, x in c.items()}


def cosine(a, b):
    if not a or not b:
        return 0.0
    small, big = (a, b) if len(a) <= len(b) else (b, a)
    return sum(x * big.get(t, 0.0) for t, x in small.items())


def doc_tokens(rec):
    text = (rec.get("title", "") + " " + (rec.get("abstract") or ""))
    return [t for t in tokens(text) if t not in STOP and len(t) > 1]


def concept_relevance(rec, concepts):
    """concepts: [{name, terms[], required}] -> score + per-concept polarity."""
    text = (rec.get("title", "") + ". " + (rec.get("abstract") or ""))
    detail = []
    score = 0.0
    total_w = 0.0
    negated_required = False
    for c in concepts:
        w = 2.0 if c.get("required") else 1.0
        total_w += w
        best, frag = "absent", ""
        for term in c["terms"]:
            pol, f = concept_polarity(text, term)
            if pol == "present":
                best, frag = "present", f
                break
            if pol == "negated":
                best, frag = "negated", f
        if best == "present":
            score += w
        elif best == "negated" and c.get("required"):
            negated_required = True
        detail.append({"concept": c["name"], "polarity": best,
                       "required": bool(c.get("required")), "evidence": frag})
    rel = score / total_w if total_w else 0.0
    if negated_required:
        rel = min(rel, 0.1)
    return round(rel, 4), detail, negated_required


def coupling_proximity(rec, seeds):
    """Bibliographic coupling + author/venue proximity to seed set."""
    refs = set()
    for r in (rec.get("references") or []):
        refs.add(fold(r))
    best = 0.0
    basis = "no seed proximity evidence"
    rec_authors = surname_set(rec)
    rec_venue = fold(rec.get("journal") or rec.get("venue") or "")
    for s in seeds:
        srefs = set(fold(r) for r in (s.get("references") or []))
        score = 0.0
        parts = []
        if refs and srefs:
            j = len(refs & srefs) / len(refs | srefs)
            if j > 0:
                score += 0.6 * min(1.0, j * 3)
                parts.append(f"shared references {len(refs & srefs)}")
        shared_auth = rec_authors & surname_set(s)
        if shared_auth:
            score += 0.25
            parts.append("shared author " + ",".join(sorted(shared_auth)[:2]))
        svenue = fold(s.get("journal") or s.get("venue") or "")
        if rec_venue and svenue and rec_venue == svenue:
            score += 0.15
            parts.append("same venue")
        if score > best:
            best = score
            basis = "; ".join(parts) if parts else basis
    return round(min(best, 1.0), 4), basis


def priority_score(relevance, novelty, proximity):
    return round(0.5 * relevance + 0.3 * novelty + 0.2 * proximity, 4)


def allocate_alerts(events, bucket_tokens=5, digest_floor=0.25):
    """Token-bucket allocation. events: list of dicts with keys
    event_type, priority, relevance. Mutates copies, returns
    (decisions, bucket_log). Retractions bypass (logged).
    Suppressed classes never consume tokens."""
    decisions = {}
    log = {"bucket_tokens": bucket_tokens, "spent": 0, "bypassed_retractions": []}
    candidates = []
    for e in events:
        et = e["event_type"]
        if et in ("already_ledgered", "duplicate_arrival", "outside_window"):
            decisions[e["record_id"]] = ("suppress", f"{et}: suppressed by ledger rule")
        elif et == "retraction_event":
            decisions[e["record_id"]] = ("immediate", "retraction bypasses token bucket")
            log["bypassed_retractions"].append(e["record_id"])
        elif e.get("relevance", 0) <= 0.1 and et not in ("version_promotion", "version_revision"):
            decisions[e["record_id"]] = ("suppress", "relevance at/below noise floor (concept polarity absent/negated)")
        else:
            candidates.append(e)
    candidates.sort(key=lambda e: (-e.get("priority", 0), e["record_id"]))
    for e in candidates:
        if log["spent"] < bucket_tokens:
            decisions[e["record_id"]] = ("immediate", f"token bucket: priority {e.get('priority')} within budget {bucket_tokens}")
            log["spent"] += 1
        elif e.get("priority", 0) >= digest_floor:
            decisions[e["record_id"]] = ("digest", f"token bucket exhausted; priority {e.get('priority')} >= digest floor {digest_floor}")
        else:
            decisions[e["record_id"]] = ("digest_low", f"token bucket exhausted; priority {e.get('priority')} below digest floor — listed in digest appendix")
    log["remaining"] = bucket_tokens - log["spent"]
    return decisions, log
