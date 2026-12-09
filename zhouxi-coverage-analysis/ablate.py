#!/usr/bin/env python3
"""Ablation attribution, counterfactual repair search, source attribution.

Miss attribution by counterfactual replay: for a missed reference item,
relax exactly one query component at a time (drop one exclusion, drop one
block, widen searched fields, widen the date gate, drop the language gate)
and replay. The cheapest relaxation that flips the item to retrieved is
the proven cause — the audit can point at the exact block/field/gate and
show the flip. If no single relaxation flips it, relaxations are combined
greedily and the item is attributed to the combination (still concluded,
never left pending).

Repair synthesis by edit search: candidate edits are generated from the
missed items themselves (add the missed item's own term to the block that
lost it, drop the exclusion that killed it, widen fields/date/language,
add an unsearched source). Every candidate edit is REPLAYED on the whole
corpus; gain = new reference hits, cost = new non-reference records
retrieved. Edits are applied greedily by (gain desc, cost asc) and the
cumulative recall curve is reported. A repair is recommended only with
its replay-measured gain — never asserted.

Source attribution by exact Shapley value over source orderings (sampled
permutations when >6 sources): each source is credited its average
marginal reference-hit contribution over all orders, so attribution does
not depend on an arbitrary source order. Bootstrap over reference items
gives a confidence interval for combined recall.

Standard library only. Deterministic (seeded RNG).
"""

import itertools
import random

import replay as rp

VERSION = "1.0.0"

# Relaxation costs: cheaper = more specific explanation preferred.
COST = {
    "drop_exclusion": 1,
    "add_term": 1,
    "widen_fields": 2,
    "drop_block": 3,
    "widen_date": 2,
    "drop_language": 2,
}


def _record_for_ref(ref, records_by_ref, records_by_id):
    rid = str(ref.get("id"))
    if rid in records_by_ref:
        return records_by_ref[rid]
    if rid in records_by_id:
        return records_by_id[rid]
    return None


def relaxations(query, record):
    """Yield (kind, detail, relaxed_query) single-component relaxations."""
    for i, ex in enumerate(query.exclusions):
        q = query.clone()
        q.exclusions = [t for j, t in enumerate(q.exclusions) if j != i]
        yield "drop_exclusion", ex.raw, q
    for b in query.blocks:
        q = query.clone()
        q.blocks = [x for x in q.blocks if x.name != b.name]
        yield "drop_block", b.name, q
    if set(query.fields_searched) != set(rp.FIELDS):
        q = query.clone()
        q.fields_searched = list(rp.FIELDS)
        yield "widen_fields", "all_fields", q
    if query.date_range:
        q = query.clone()
        q.date_range = None
        yield "widen_date", "no_date_gate", q
    if query.languages:
        q = query.clone()
        q.languages = None
        yield "drop_language", "no_language_gate", q


def _cause_from_relaxation(kind, detail, base_result, record, query):
    if kind == "drop_exclusion":
        neg = any(h["negated_context"] for h in base_result["exclusion_hits"]
                  if h["term"] == detail)
        return {
            "cause": "exclusion_hit",
            "detail": f"NOT term '{detail}' matched the record"
                      + (" in negated context (e.g. 'not a ...')" if neg else ""),
            "negated_context": neg,
        }
    if kind == "drop_block":
        br = base_result["block_results"].get(detail, {})
        blind = br.get("present_only_in_unsearched_fields") or {}
        if blind:
            return {"cause": "field_blind",
                    "detail": f"block '{detail}' terms occur only in "
                              f"unsearched fields {blind}"}
        return {"cause": "block_term_gap",
                "detail": f"no term of block '{detail}' matches the record "
                          f"in searched fields {query.fields_searched}"}
    if kind == "widen_fields":
        blind_blocks = [n for n, br in base_result["block_results"].items()
                        if br.get("present_only_in_unsearched_fields")]
        return {"cause": "field_blind",
                "detail": f"matching terms occur only outside searched "
                          f"fields {query.fields_searched} "
                          f"(blocks: {blind_blocks})"}
    if kind == "widen_date":
        return {"cause": "date_gate",
                "detail": f"record year {record.year} "
                          f"(source: {record.year_source}) outside "
                          f"{query.date_range}"}
    if kind == "drop_language":
        return {"cause": "language_gate",
                "detail": f"record language '{record.language}' excluded "
                          f"by {query.languages}"}
    return {"cause": kind, "detail": detail}


def attribute_miss(ref, record, queries_by_source, searched_sources):
    """Attribute one missed reference item. Returns concluded diagnosis.

    Order of proof: (1) record absent from every searched source's corpus
    -> source_absent / corpus_absent; (2) cheapest single relaxation that
    flips replay -> that cause; (3) greedy combination of relaxations ->
    combined cause; (4) no flip even fully relaxed -> query_unreachable
    (record text shares no block vocabulary at all) with the term evidence
    listed. Every path concludes."""
    rid = str(ref.get("id"))
    if record is None:
        return {
            "ref_id": rid, "cause": "corpus_absent",
            "detail": "reference item has no record in the provided corpus; "
                      "replay cannot test it",
            "evidence": ["no corpus record carries this reference id or DOI"],
            "evidence_needed": ["the item's bibliographic record (title/"
                                "abstract/keywords) or its source export"],
            "ablation": [],
        }
    in_searched = [s for s in record.indexed_in if s in searched_sources] \
        if record.indexed_in else list(searched_sources)
    if record.indexed_in and not in_searched:
        return {
            "ref_id": rid, "cause": "source_absent",
            "detail": f"record indexed only in {record.indexed_in}, none "
                      f"of which was searched {searched_sources}",
            "evidence": [f"indexed_in={record.indexed_in}"],
            "evidence_needed": [],
            "ablation": [],
        }

    flips = []
    base_results = {}
    for src in in_searched:
        q = queries_by_source.get(src)
        if q is None:
            continue
        base = rp.execute(q, record)
        base_results[src] = base
        if base["retrieved"]:
            continue  # should not happen for a miss; defensive
        for kind, detail, rq in relaxations(q, record):
            res = rp.execute(rq, record)
            if res["retrieved"]:
                flips.append((COST[kind], src, kind, detail, q, base))
    if flips:
        flips.sort(key=lambda f: (f[0], f[1], f[2], str(f[3])))
        cost, src, kind, detail, q, base = flips[0]
        cause = _cause_from_relaxation(kind, detail, base, record, q)
        return {
            "ref_id": rid, "cause": cause["cause"],
            "detail": cause["detail"],
            "source": src,
            "evidence": [
                f"baseline replay in {src}: not retrieved "
                f"(blocks={ {k: v['pass'] for k, v in base['block_results'].items()} }, "
                f"exclusions={base['exclusion_hits']}, "
                f"date={base['date_gate']}, language={base['language_gate']})",
                f"ablation: {kind}({detail}) in {src} flips replay to retrieved",
            ],
            "evidence_needed": [],
            "ablation": [{"source": src, "relaxation": kind,
                          "detail": str(detail), "flips_to_retrieved": True,
                          "cost": cost}],
            "negated_context": cause.get("negated_context", False),
        }

    # No single flip: try full relaxation per source.
    for src in in_searched:
        q = queries_by_source.get(src)
        if q is None:
            continue
        rq = q.clone()
        rq.exclusions = []
        rq.fields_searched = list(rp.FIELDS)
        rq.date_range = None
        rq.languages = None
        base = base_results.get(src) or rp.execute(q, record)
        res = rp.execute(rq, record)
        failing = [n for n, br in res["block_results"].items() if not br["pass"]]
        if res["retrieved"]:
            return {
                "ref_id": rid, "cause": "combined_query_barriers",
                "detail": f"no single relaxation retrieves the item in "
                          f"{src}; combined relaxation (drop exclusions + "
                          f"widen fields/date/language) does — multiple "
                          f"barriers stack",
                "source": src,
                "evidence": [f"baseline blocks failing: "
                             f"{[n for n, br in base['block_results'].items() if not br['pass']]}"],
                "evidence_needed": [],
                "ablation": [{"source": src, "relaxation": "combined",
                              "detail": "exclusions+fields+date+language",
                              "flips_to_retrieved": True, "cost": 6}],
            }
        if failing:
            return {
                "ref_id": rid, "cause": "query_unreachable",
                "detail": f"even fully relaxed, block(s) {failing} share no "
                          f"vocabulary with the record in {src}; the "
                          f"record's own terms must enter the query",
                "source": src,
                "evidence": [f"record title tokens: "
                             f"{sorted(record.title_tokens)[:12]}"],
                "evidence_needed": [],
                "ablation": [{"source": src, "relaxation": "combined",
                              "detail": "exclusions+fields+date+language",
                              "flips_to_retrieved": False, "cost": 6}],
            }
    return {
        "ref_id": rid, "cause": "not_replayable",
        "detail": "no query was provided for the sources indexing this "
                  "record; attribution limited to list-level evidence",
        "evidence": [],
        "evidence_needed": ["the verbatim query (blocks/fields/limits) "
                            "for at least one searched source"],
        "ablation": [],
    }


# ---------------------------------------------------------------------------
# Counterfactual repair search
# ---------------------------------------------------------------------------

_STOP = {"with", "from", "that", "this", "were", "was", "are", "and",
         "for", "the", "study", "studies", "using", "based", "among",
         "between", "during", "after", "before", "their", "these"}


def _candidate_terms_for_block(ref, record, block, query):
    """Terms from the missed record that could enter `block`: title/keyword
    tokens & bigrams not already covered by the block AND not borrowed
    from another block's vocabulary (adding an outcome phrase to the
    intervention block would game the AND logic, not repair it)."""
    existing = set()
    for t in block.terms:
        existing.update(t.tokens)
    other_block_tokens = set()
    for b in query.blocks:
        if b.name != block.name:
            for t in b.terms:
                other_block_tokens.update(t.tokens)
    banned = existing | other_block_tokens | _STOP
    cands = []
    streams = [record.fields["ti"], record.fields["kw"]]
    seen = set()
    for toks in streams:
        for i, tok in enumerate(toks):
            if len(tok) < 4 or tok in banned or tok in seen:
                continue
            seen.add(tok)
            cands.append(tok)
            if i + 1 < len(toks) and toks[i + 1] not in banned \
                    and len(toks[i + 1]) >= 3:
                cands.append(f"{tok} {toks[i + 1]}")
    return cands[:14]


def generate_edits(missed, refs_by_id, records_by_ref, queries_by_source,
                   searched_sources, all_sources):
    """Candidate edits: {kind, source, detail, apply(query)->query}."""
    edits = []
    seen_keys = set()

    def add(kind, source, detail, fn):
        key = (kind, source, str(detail))
        if key in seen_keys:
            return
        seen_keys.add(key)
        edits.append({"kind": kind, "source": source, "detail": str(detail),
                      "_apply": fn})

    for diag in missed:
        rid = diag["ref_id"]
        ref = refs_by_id.get(rid) or {}
        record = records_by_ref.get(rid)
        cause = diag["cause"]
        src = diag.get("source") or (searched_sources[0] if searched_sources else None)
        if cause == "exclusion_hit" and src:
            for h in [diag["detail"]]:
                pass
            # drop each exclusion of that source (replay decides which helps)
            q0 = queries_by_source.get(src)
            if q0:
                for ex in q0.exclusions:
                    def make_drop(exraw):
                        def fn(q):
                            q.exclusions = [t for t in q.exclusions
                                            if t.raw != exraw]
                            return q
                        return fn
                    add("drop_exclusion", src, ex.raw, make_drop(ex.raw))
        elif cause in ("block_term_gap", "query_unreachable",
                       "combined_query_barriers") and src and record is not None:
            q0 = queries_by_source.get(src)
            if q0:
                base = rp.execute(q0, record)
                failing = [n for n, br in base["block_results"].items()
                           if not br["pass"]] or [b.name for b in q0.blocks]
                for bname in failing:
                    block = next((b for b in q0.blocks if b.name == bname), None)
                    if block is None:
                        continue
                    for term_text in _candidate_terms_for_block(ref, record, block, q0):
                        def make_add(bn, tt):
                            def fn(q):
                                for b in q.blocks:
                                    if b.name == bn:
                                        b.terms.append(rp.Term(tt, b.field))
                                return q
                            return fn
                        add("add_term", src, f"{bname} += '{term_text}'",
                            make_add(bname, term_text))
        elif cause == "field_blind" and src:
            def widen(q):
                q.fields_searched = list(rp.FIELDS)
                return q
            add("widen_fields", src, "search ti/ab/kw/ct/ft", widen)
        elif cause == "date_gate" and src and record is not None \
                and record.year is not None:
            yr = int(record.year)
            def extend(q, yr=yr):
                if q.date_range:
                    lo, hi = q.date_range
                    q.date_range = [min(lo, yr), max(hi, yr)]
                return q
            add("extend_date", src, f"include year {yr}", extend)
        elif cause == "language_gate" and src and record is not None:
            lang = record.language
            def addlang(q, lang=lang):
                if q.languages and lang not in q.languages:
                    q.languages = q.languages + [lang]
                return q
            add("add_language", src, f"allow '{lang}'", addlang)
        elif cause == "source_absent" and record is not None:
            for s in record.indexed_in:
                if s not in searched_sources:
                    add("add_source", s,
                        f"search source '{s}' with the same query blocks",
                        None)
    return edits


def _retrieved_refs(queries_by_source, records_by_ref, searched_sources,
                    corpus_records, ref_ids):
    """Replay all queries; return (hit_ref_ids, retrieved_record_ids)."""
    hits, retrieved_recs = set(), set()
    for rec in corpus_records:
        srcs = [s for s in rec.indexed_in if s in searched_sources] \
            if rec.indexed_in else list(searched_sources)
        for src in srcs:
            q = queries_by_source.get(src)
            if q is None:
                continue
            if rp.execute(q, rec)["retrieved"]:
                retrieved_recs.add(rec.id)
                if rec.ref_id and str(rec.ref_id) in ref_ids:
                    hits.add(str(rec.ref_id))
                break
    return hits, retrieved_recs


def search_repairs(missed, refs_by_id, records_by_ref, queries_by_source,
                   searched_sources, all_sources, corpus_records,
                   eligible_ids, max_edits=6, fixed_hits=frozenset()):
    """Greedy counterfactual edit search with replay-measured gain/cost.

    fixed_hits: reference items already hit by identity assignment (not
    query-repairable, not counted as edit gain)."""
    ref_ids = set(eligible_ids)
    fixed = set(fixed_hits) & ref_ids
    base_hits, base_recs = _retrieved_refs(
        queries_by_source, records_by_ref, searched_sources,
        corpus_records, ref_ids)
    base_hits = base_hits | fixed
    nonref_base = {r for r in base_recs}
    plan = []
    current_queries = {s: q.clone() for s, q in queries_by_source.items()}
    current_searched = list(searched_sources)
    current_hits, current_recs = set(base_hits), set(base_recs)
    remaining_missed = [d for d in missed if d["ref_id"] not in current_hits]

    for _round in range(max_edits):
        if not remaining_missed:
            break
        edits = generate_edits(remaining_missed, refs_by_id, records_by_ref,
                               current_queries, current_searched, all_sources)
        best = None
        for e in edits:
            trial_queries = {s: q.clone() for s, q in current_queries.items()}
            trial_searched = list(current_searched)
            if e["kind"] == "add_source":
                src = e["source"]
                if src in trial_searched:
                    continue
                # new source inherits blocks from the first searched source
                template = next(iter(current_queries.values()), None)
                if template is None:
                    continue
                nq = template.clone()
                nq.id = f"Q-{src}"
                nq.source = src
                trial_queries[src] = nq
                trial_searched.append(src)
            else:
                if e["source"] not in trial_queries:
                    continue
                trial_queries[e["source"]] = e["_apply"](
                    trial_queries[e["source"]].clone())
            hits, recs = _retrieved_refs(trial_queries, records_by_ref,
                                         trial_searched, corpus_records,
                                         ref_ids)
            hits = hits | fixed
            gain = len(hits - current_hits)
            cost = len((recs - current_recs) - {r.id for r in corpus_records
                                                if r.ref_id in ref_ids})
            if gain <= 0:
                continue
            key = (-gain, cost, e["kind"], str(e["detail"]))
            if best is None or key < best[0]:
                best = (key, e, trial_queries, trial_searched, hits, recs,
                        gain, cost)
        if best is None:
            break
        _, e, current_queries, current_searched, new_hits, new_recs, gain, cost = best
        plan.append({
            "edit": e["kind"], "source": e["source"], "detail": e["detail"],
            "new_reference_hits": sorted(new_hits - current_hits),
            "gain": gain, "new_nonreference_records": cost,
            "recall_before": round(len(current_hits) / len(ref_ids), 4)
                             if ref_ids else None,
            "recall_after": round(len(new_hits) / len(ref_ids), 4)
                            if ref_ids else None,
            "proof": "replay of the edited query on the full corpus",
        })
        current_hits, current_recs = new_hits, new_recs
        remaining_missed = [d for d in missed
                            if d["ref_id"] not in current_hits]

    residual = sorted(ref_ids - current_hits)
    return {
        "baseline_hits": sorted(base_hits),
        "plan": plan,
        "recall_after_plan": round(len(current_hits) / len(ref_ids), 4)
                             if ref_ids else None,
        "residual_missed_after_plan": residual,
        "stopping_rule": "stop when no candidate edit in the searched edit "
                         "space gains a new reference hit, or all residual "
                         "misses are source_absent/corpus_absent/"
                         "identity-caused (not query-repairable)",
        "searched_edit_space": ["add_term from missed item vocabulary",
                                "drop_exclusion", "widen_fields",
                                "extend_date", "add_language", "add_source"],
    }


# ---------------------------------------------------------------------------
# Source attribution (Shapley) + bootstrap CI
# ---------------------------------------------------------------------------

def shapley_attribution(hits_by_source, eligible_ids, seed=20261209):
    """Exact Shapley over all orderings (<=6 sources), else 300 sampled
    permutations. Value of a coalition = reference hits it retrieves."""
    sources = sorted(hits_by_source.keys())
    if not sources:
        return {}
    n = len(sources)
    totals = {s: 0.0 for s in sources}
    if n <= 6:
        perms = list(itertools.permutations(sources))
    else:
        rng = random.Random(seed)
        perms = []
        for _ in range(300):
            p = sources[:]
            rng.shuffle(p)
            perms.append(tuple(p))
    for perm in perms:
        seen = set()
        for s in perm:
            marginal = len(hits_by_source[s] - seen)
            totals[s] += marginal
            seen |= hits_by_source[s]
    combined = len(set().union(*hits_by_source.values())) if hits_by_source else 0
    out = {}
    for s in sources:
        phi = totals[s] / len(perms)
        others = set().union(*[hits_by_source[o] for o in sources if o != s]) \
            if n > 1 else set()
        out[s] = {
            "shapley_reference_hits": round(phi, 3),
            "shapley_share_of_combined": round(phi / combined, 4)
                                         if combined else None,
            "own_hits": len(hits_by_source[s]),
            "unique_hits": sorted(hits_by_source[s] - others),
            "leave_one_out_loss": combined - len(others),
        }
    return {"per_source": out, "combined_hits": combined,
            "permutations_used": len(perms),
            "method": "exact Shapley over all source orderings"
                      if n <= 6 else "Shapley estimated from 300 seeded "
                                     "permutations",
            "check": "Shapley values sum to combined hits (efficiency)"}


def bootstrap_recall_ci(hit_flags, reps=1000, seed=20261209):
    """Percentile CI for combined recall by resampling reference items."""
    n = len(hit_flags)
    if n == 0:
        return {"estimable": False, "reason": "empty eligible reference set"}
    rng = random.Random(seed)
    vals = []
    for _ in range(reps):
        s = sum(hit_flags[rng.randrange(n)] for _ in range(n))
        vals.append(s / n)
    vals.sort()
    return {
        "estimable": True, "reps": reps,
        "ci95": [round(vals[int(0.025 * reps)], 4),
                 round(vals[min(reps - 1, int(0.975 * reps))], 4)],
        "note": "bootstrap over reference items: sampling uncertainty of "
                "the reference set itself, not of the whole literature",
    }
