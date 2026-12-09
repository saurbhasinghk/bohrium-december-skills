#!/usr/bin/env python3
"""Representative roles, rename/succession adjudication, gap candidates.

Zhouxi route:
- Representatives are picked by ROLE, not by a single ranking:
  originator (earliest genuine introduction), bridge (connects
  early and late vocabularies), consolidator (highest citation
  velocity with broad term coverage), challenger (limitation /
  negative-result record). Tie-breaks are explicit and tested:
  "latest" means max by (year, velocity, citations, id) -- highest
  velocity wins a same-year tie, never the lowest. When the corpus
  carries no citation counts the velocity criterion is declared
  non-discriminating instead of being claimed. A contracting
  line's most recent work is reported as its latest activity,
  never as a frontier marker, and prefers records that carry no
  expanding-term.
- Rename vs succession vs parallel lines: a rename candidate needs
  temporal complementarity AND substantive overlap measured with
  IDF-weighted distinctive tokens (generic head nouns shared by
  most terms -- e.g. "electrolyte" in "garnet electrolyte" vs
  "sulfide electrolyte" -- carry near-zero weight) AND co-term
  overlap. Shared authors/venues alone classify as succession,
  never rename. A bridge record using both names is the strongest
  rename evidence. Unconfirmed candidates stay unmerged; both
  readings are reported.
- Gap candidates come from question lineage: limitation /
  future-work sentences clustered on content tokens (cue and
  function words stripped, so boilerplate cannot fake repetition),
  method x object matrix holes with stated expectation, and
  extinct-candidate topics. All are candidates until exclusion
  evidence is complete; the upgrade rule lives in the pipeline.

Standard library only. Deterministic.
"""
import math
import re
from collections import Counter, defaultdict

from mine_records import tokenize, term_in_text

STOPWORDS = set(
    "the a an and or of to in for on with is are was were be been "
    "that this these those it its as at by from we our their they "
    "however although despite remains remain still yet future work "
    "limitation limitations challenge challenges problem problems "
    "need needs needed require requires required lack lacks lacking "
    "under over into per via using used use can could may might "
    "的 了 是 在 和 与 及 对 为 以 于 中 上 下 个 这 那 其 之 也 都 而 但 或".split())

LIMITATION_CUES = (
    "limitation", "future work", "remains unclear", "remains unknown",
    "remains a challenge", "open question", "not yet", "poorly understood",
    "fails to", "failed to", "does not", "cannot", "no reliable",
    "尚未", "仍待", "有待", "局限", "不足", "未解决", "尚不清楚")


def citation_velocity(rec, current_year):
    age = max(current_year - rec["year"] + 1, 1)
    return round(rec["citations"] / age, 3)


def _sentence_with_term(rec, term):
    """Verbatim sentence from the record's own text mentioning the
    term (token-boundary match). Falls back to the title."""
    text = (rec.get("abstract") or "").strip()
    if text:
        for sent in re.split(r"(?<=[.!?。！？])\s+", text):
            if term_in_text(term, sent):
                return sent.strip()[:400], "record_text_sentence"
    return (rec["title"][:300], "title")


def pick_representatives(records, terms_stats, stage_periods, current_year):
    """Role-based representatives per lifecycle state and per period.

    Returns {by_state: {...}, by_period: {...}, citations_present}.
    Every pick carries a rationale naming the criterion and whether
    citations discriminated."""
    citations_present = any(r["citations"] > 0 for r in records)
    by_id = {r["id"]: r for r in records}
    expanding_terms = set(t for t, s in terms_stats.items()
                          if s["lifecycle_state"] in ("NASCENT", "EXPANDING"))

    def velocity(rec):
        return citation_velocity(rec, current_year)

    def coverage(rec):
        return len(rec["terms"])

    def latest_pick(pool):
        # Highest velocity wins a same-year tie. (Regression guard:
        # max by (year, -velocity) would invert this.)
        return max(pool, key=lambda r: (r["year"], velocity(r),
                                        r["citations"], r["id"]))

    def earliest_pick(pool):
        return min(pool, key=lambda r: (r["year"], -velocity(r), r["id"]))

    def consolidator_pick(pool):
        if citations_present:
            return max(pool, key=lambda r: (velocity(r), coverage(r), r["id"]))
        return max(pool, key=lambda r: (coverage(r), r["year"], r["id"]))

    def bridge_pick(pool, term):
        """Record whose co-terms best connect early and late vocab."""
        if len(pool) < 3:
            return None
        years = sorted(r["year"] for r in pool)
        mid = years[len(years) // 2]
        early_vocab = set(t for r in pool if r["year"] < mid for t in r["terms"])
        late_vocab = set(t for r in pool if r["year"] >= mid for t in r["terms"])
        best, best_score = None, -1.0
        for r in pool:
            co = set(r["terms"]) - {term}
            if not co:
                continue
            score = (len(co & early_vocab) + len(co & late_vocab)) / max(len(co), 1)
            score += 0.1 * velocity(r) if citations_present else 0.0
            if score > best_score:
                best, best_score = r, score
        return best

    def challenger_pick(pool):
        cands = [r for r in pool
                 if any(cue in (r["abstract"] + " " + r["title"]).lower()
                        for cue in LIMITATION_CUES)]
        if not cands:
            return None
        if citations_present:
            return max(cands, key=lambda r: (velocity(r), r["id"]))
        return max(cands, key=lambda r: (r["year"], r["id"]))

    def describe(rec, role, term, extra="", candidate_terms=None):
        # Attribute the pick to a term the record actually carries:
        # pool-wide picks (consolidator/bridge/latest over a whole
        # state or period) must not be narrated as picks "for" an
        # anchor term the record does not contain, and the evidence
        # quote must seek a term present in the record.
        chosen = term
        prefs = candidate_terms or ([term] if term else [])
        for t in prefs:
            if t and t in rec["terms"]:
                chosen = t
                break
        else:
            if rec["terms"]:
                chosen = rec["terms"][0]
        quote, qsrc = _sentence_with_term(rec, chosen) if chosen else (rec["title"][:300], "title")
        vel_note = ("citation velocity %s" % velocity(rec)) if citations_present \
            else "citations absent in corpus: velocity non-discriminating"
        return {"record_id": rec["id"], "role": role, "year": rec["year"],
                "title": rec["title"], "venue": rec["venue"],
                "citations": rec["citations"], "velocity": velocity(rec),
                "rationale": "%s pick for '%s': %s%s" % (role, chosen, vel_note, extra),
                "evidence_quote": quote, "quote_source": qsrc,
                "source_file": rec["source_file"], "locator": rec["locator"]}

    by_state = {}
    for state in ("NASCENT", "EXPANDING", "PLATEAU", "CONTRACTING",
                  "EXTINCT_CANDIDATE"):
        state_terms = [t for t, s in terms_stats.items()
                       if s["lifecycle_state"] == state]
        if not state_terms:
            continue
        pool_ids = set()
        for t in state_terms:
            pool_ids.update(terms_stats[t]["record_ids"])
        pool = [by_id[i] for i in sorted(pool_ids) if i in by_id]
        if not pool:
            continue
        # anchor term: the state term with most records (stable tie-break)
        anchor = sorted(state_terms,
                        key=lambda t: (-terms_stats[t]["total"], t))[0]
        picks = []
        state_prefs = [anchor] + [t for t in sorted(state_terms) if t != anchor]
        anchor_pool = [by_id[i] for i in terms_stats[anchor]["record_ids"]
                       if i in by_id]
        picks.append(describe(earliest_pick(anchor_pool or pool), "originator", anchor,
                              "; earliest record carrying the anchor term",
                              candidate_terms=state_prefs))
        cons = consolidator_pick(pool)
        picks.append(describe(cons, "consolidator", anchor,
                              "; broadest coverage %d terms" % coverage(cons),
                              candidate_terms=state_prefs))
        bridge = bridge_pick(pool, anchor)
        if bridge and bridge["id"] not in {p["record_id"] for p in picks}:
            picks.append(describe(bridge, "bridge", anchor,
                                  "; co-terms span early and late vocabularies",
                                  candidate_terms=state_prefs))
        chal = challenger_pick(pool)
        if chal and chal["id"] not in {p["record_id"] for p in picks}:
            picks.append(describe(chal, "challenger", anchor,
                                  "; limitation/negative-result record",
                                  candidate_terms=state_prefs))
        if state == "CONTRACTING":
            pure = [r for r in pool
                    if not (set(r["terms"]) & expanding_terms)]
            latest = latest_pick(pure or pool)
            picks.append(describe(
                latest, "latest_activity", anchor,
                "; most recent work of the contracting line itself "
                "(not a frontier marker)%s"
                % ("; carries no expanding term" if pure else ""),
                candidate_terms=state_prefs))
        elif state in ("NASCENT", "EXPANDING"):
            picks.append(describe(latest_pick(pool), "frontier_marker", anchor,
                                  "; latest-year record, highest velocity "
                                  "wins same-year ties",
                                  candidate_terms=state_prefs))
        # de-duplicate identical record+role, keep first
        seen = set()
        uniq = []
        for p in picks:
            key = (p["record_id"], p["role"])
            if key not in seen:
                seen.add(key)
                uniq.append(p)
        by_state[state] = {"terms": sorted(state_terms), "picks": uniq}

    by_period = {}
    for period in stage_periods:
        pool = [by_id[i] for i in period["record_ids"] if i in by_id]
        if not pool:
            continue
        anchor = period["top_terms"][0]["term"] if period["top_terms"] else ""
        period_prefs = [t["term"] for t in period["top_terms"]]
        picks = [describe(earliest_pick(pool), "originator", anchor,
                          "; earliest in period",
                          candidate_terms=period_prefs),
                 describe(consolidator_pick(pool), "consolidator", anchor,
                          "; period consolidator",
                          candidate_terms=period_prefs)]
        by_period[period["label"]] = {
            "start_year": period["start_year"], "end_year": period["end_year"],
            "picks": picks}
    return {"by_state": by_state, "by_period": by_period,
            "citations_present": citations_present,
            "criterion_note": ("roles: originator/bridge/consolidator/"
                               "challenger; latest ties break to highest "
                               "velocity; %s"
                               % ("velocity discriminates"
                                  if citations_present else
                                  "no citation counts: velocity declared "
                                  "non-discriminating, coverage carries picks"))}


def _idf_weights(terms):
    """IDF over the term vocabulary: tokens shared by most terms
    (generic head nouns) get near-zero weight."""
    n = max(len(terms), 1)
    df = Counter()
    for t in terms:
        df.update(set(tokenize(t)))
    return {tok: math.log((n + 1) / (c + 0.5)) for tok, c in df.items()}


def _weighted_similarity(term_a, term_b, idf):
    a = set(tokenize(term_a))
    b = set(tokenize(term_b))
    if not a or not b:
        return 0.0
    inter = sum(idf.get(t, 0.0) for t in a & b)
    union = sum(idf.get(t, 0.0) for t in a | b)
    return round(inter / union, 4) if union > 0 else 0.0


def rename_succession(records, terms_stats):
    """Classify term pairs as rename candidates, successions, or
    parallel lines. Returns (renames, successions).

    Rename requires ALL of: temporal complementarity (early term
    has <=1 record after the late term's first year), combined span
    >=60% of corpus span, >=2 records each side, IDF-weighted
    distinctive similarity >=0.35 OR co-term Jaccard >=0.30, and
    (bridge record using both names OR co-term Jaccard >=0.30).
    Pairs meeting complementarity but failing substantive overlap
    are successions (same community, new topic) when authors or
    venues overlap, else parallel lines (not reported)."""
    terms = sorted(terms_stats)
    if len(terms) < 2 or not records:
        return [], []
    y0 = min(r["year"] for r in records)
    y1 = max(r["year"] for r in records)
    span = max(y1 - y0 + 1, 1)
    idf = _idf_weights(terms)
    by_id = {r["id"]: r for r in records}

    def co_terms(term):
        s = set()
        for rid in terms_stats[term]["record_ids"]:
            s.update(by_id[rid]["terms"])
        return s - {term}

    def authors_of(term):
        s = set()
        for rid in terms_stats[term]["record_ids"]:
            s.update(by_id[rid]["authors"])
        return s

    def venues_of(term):
        return set(by_id[rid]["venue"] for rid in terms_stats[term]["record_ids"]
                   if by_id[rid]["venue"])

    renames, successions = [], []
    for i, early in enumerate(terms):
        for late in terms:
            if early == late:
                continue
            e, l = terms_stats[early], terms_stats[late]
            if e["first_year"] >= l["first_year"]:
                continue
            if e["total"] < 2 or l["total"] < 2:
                continue
            after = sum(1 for rid in e["record_ids"]
                        if by_id[rid]["year"] > l["first_year"])
            if after > 1:
                continue
            combined_span = max(e["last_year"], l["last_year"]) - \
                min(e["first_year"], l["first_year"]) + 1
            if combined_span < 0.6 * span:
                continue
            sim = _weighted_similarity(early, late, idf)
            ce, cl = co_terms(early), co_terms(late)
            jac = round(len(ce & cl) / len(ce | cl), 4) if (ce | cl) else 0.0
            bridge = [rid for rid in set(e["record_ids"]) & set(l["record_ids"])]
            shared_authors = sorted(authors_of(early) & authors_of(late))
            shared_venues = sorted(venues_of(early) & venues_of(late))
            # Co-term overlap alone cannot carry a rename when the
            # names share no distinctive token: ubiquitous co-terms
            # (e.g. a generic methods term carried by half the
            # corpus) inflate raw Jaccard. A rename needs distinctive
            # name overlap, or a bridge record plus co-term overlap.
            substantive = (sim >= 0.35 or (jac >= 0.30 and sim >= 0.20))
            strong = bool(bridge) or (jac >= 0.30 and sim >= 0.35)
            entry = {
                "early_term": early, "late_term": late,
                "change_year": l["first_year"],
                "distinctive_similarity_idf": sim,
                "co_term_jaccard": jac,
                "bridge_records": sorted(bridge),
                "shared_authors": shared_authors[:5],
                "shared_venues": shared_venues[:5],
                "early_span": [e["first_year"], e["last_year"]],
                "late_span": [l["first_year"], l["last_year"]],
            }
            if substantive and strong:
                entry["classification"] = "rename_candidate"
                entry["conclusion"] = (
                    "'%s' -> '%s' rename candidate (IDF similarity %s, "
                    "co-term Jaccard %s, bridge %s); unmerged until "
                    "material evidence confirms"
                    % (early, late, sim, jac, sorted(bridge)))
                renames.append(entry)
            elif shared_authors or shared_venues:
                entry["classification"] = "succession"
                entry["conclusion"] = (
                    "'%s' -> '%s' succession, not rename: temporal "
                    "complementarity with community overlap but "
                    "distinctive similarity %s / Jaccard %s below the "
                    "rename bar" % (early, late, sim, jac))
                successions.append(entry)
    return renames, successions


_CUE_BIGRAMS = set()
for _cue in LIMITATION_CUES:
    _cjk = "".join(ch for ch in _cue if "\u4e00" <= ch <= "\u9fff")
    _CUE_BIGRAMS.update(_cjk[i:i + 2] for i in range(len(_cjk) - 1))


def _content_tokens(text):
    """Content tokens for question clustering: English tokens of
    length>=3 plus CJK bigrams (Chinese limitation sentences share
    bigrams, not whole clause-length runs). Cue bigrams (尚未/仍待...)
    are stripped so boilerplate cannot fake repetition."""
    out = set()
    for t in tokenize(text):
        if t in STOPWORDS:
            continue
        if "\u4e00" <= t[0] <= "\u9fff":
            if len(t) == 2 and t not in _CUE_BIGRAMS:
                out.add(t)
            elif len(t) >= 3:
                out.add(t)
        elif len(t) >= 3:
            out.add(t)
    return out


def mine_open_questions(records):
    """Limitation/future-work sentences clustered on content tokens.

    Two sentences cluster only with >=2 shared content tokens, so
    shared boilerplate ("remains a challenge") cannot fake a
    repeatedly-raised question."""
    sentences = []
    for rec in records:
        text = (rec.get("abstract") or "") + " " + rec["title"]
        for sent in re.split(r"(?<=[.!?。！？])\s+", text):
            low = sent.lower()
            if any(cue in low for cue in LIMITATION_CUES) and len(sent) >= 25:
                sentences.append({"record_id": rec["id"], "year": rec["year"],
                                  "sentence": sent.strip()[:400],
                                  "tokens": _content_tokens(sent)})
    clusters = []
    for s in sentences:
        placed = False
        for c in clusters:
            # Compare against the cluster's representative (first
            # member), not the union of all members' tokens: union
            # matching chains distinct questions together through
            # intermediate sentences and inflates raised_count.
            if len(s["tokens"] & c["tokens"]) >= 2:
                c["members"].append(s)
                placed = True
                break
        if not placed:
            clusters.append({"tokens": set(s["tokens"]), "members": [s]})
    out = []
    for c in clusters:
        members = c["members"]
        rec_ids = sorted(set(m["record_id"] for m in members))
        out.append({
            "question_key": " ".join(sorted(c["tokens"])[:6]),
            "raised_by_records": rec_ids,
            "raised_count": len(rec_ids),
            "years": sorted(set(m["year"] for m in members)),
            "example_sentence": members[0]["sentence"],
            "repeatedly_raised": len(rec_ids) >= 2,
            "conclusion": ("repeatedly raised open question (%d records)"
                           % len(rec_ids)) if len(rec_ids) >= 2 else
                          "single-record open question (weak gap signal)",
        })
    out.sort(key=lambda q: (-q["raised_count"], q["question_key"]))
    return out


def gap_candidates(records, terms_stats, open_questions, expected_min=2.0):
    """Gap candidates (never claims): repeatedly-raised questions,
    method x object holes above the independence expectation, and
    extinct-candidate topics. Each carries the exclusion-evidence
    fields required for upgrade."""
    candidates = []
    for q in open_questions:
        if q["repeatedly_raised"]:
            candidates.append({
                "gap_key": "oq:" + q["question_key"][:60],
                "kind": "repeated_open_question",
                "raised_by_records": q["raised_by_records"],
                "example_sentence": q["example_sentence"],
                "status": "candidate",
                "conclusion": "candidate gap: question raised by %d records "
                              "with no answering record in corpus; requires "
                              "exclusion evidence before any gap claim"
                              % q["raised_count"],
            })
    n = len(records)
    terms = sorted(terms_stats)
    co = Counter()
    for rec in records:
        ts = sorted(set(rec["terms"]))
        for i in range(len(ts)):
            for j in range(i + 1, len(ts)):
                co[(ts[i], ts[j])] += 1
    expected_absent = 0
    for i in range(len(terms)):
        for j in range(i + 1, len(terms)):
            a, b = terms[i], terms[j]
            expected = terms_stats[a]["total"] * terms_stats[b]["total"] / max(n, 1)
            if co.get((a, b), 0) == 0:
                if expected >= expected_min:
                    candidates.append({
                        "gap_key": "hole:%s|%s" % (a, b),
                        "kind": "unexplored_intersection",
                        "terms": [a, b],
                        "expected_under_independence": round(expected, 2),
                        "status": "candidate",
                        "conclusion": "candidate gap: '%s' x '%s' never "
                                      "co-occur (expected %.2f under "
                                      "independence); requires exclusion "
                                      "evidence" % (a, b, expected),
                    })
                else:
                    expected_absent += 1
    for term, st in sorted(terms_stats.items()):
        if st["lifecycle_state"] == "EXTINCT_CANDIDATE":
            candidates.append({
                "gap_key": "extinct:" + term,
                "kind": "abandoned_direction",
                "terms": [term],
                "last_year": st["last_year"],
                "status": "candidate",
                "conclusion": "candidate: '%s' absent since %d; distinguish "
                              "solved / refuted / superseded / retrieval "
                              "miss with exclusion evidence before claiming"
                              % (term, st["last_year"]),
            })
    return candidates, {"expected_absent_pairs_excluded": expected_absent,
                        "expected_min": expected_min}
