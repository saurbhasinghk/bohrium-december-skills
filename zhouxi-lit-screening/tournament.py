#!/usr/bin/env python3
"""Pairwise tournament ranking + uncertainty queue.

Zhouxi lit-screening engine, module 2 of 3. Standard library only.

Included records are not ordered by one composite score. Every pair meets
head-to-head on the evidence-card dimensions; wins/draws feed a
Bradley-Terry rating whose order is the final ranking. The naive
title-keyword order is kept as the *seed* so displacement (seed rank ->
tournament rank) is itself a reported, checkable artifact.
"""
import math

DIM_WEIGHTS = {
    "directness": 0.40,
    "design_strength": 0.25,
    "card_completeness": 0.15,
    "effect_reporting": 0.10,
    "sample_size": 0.05,
    "recency": 0.05,
}
DRAW_MARGIN = 0.03


def _sample_score(n):
    if not n or n <= 0:
        return 0.0
    return min(1.0, math.log10(n) / 3.0)  # n=1000 -> 1.0


def _recency_score(year, reference_year, matters):
    if not matters:
        return 0.5
    if not year or not reference_year:
        return 0.0
    return max(0.0, 1.0 - (reference_year - year) / 15.0)


def dimension_vector(entry, reference_year, recency_matters):
    card = entry["card"]
    return {
        "directness": entry["directness"],
        "design_strength": card["design_strength"],
        "card_completeness": card["completeness"],
        "effect_reporting": 1.0 if card["has_effect_reporting"] else 0.0,
        # missing sample/year is neutral in a pair, never scored as zero:
        # a meta-analysis without a participant count is not a tiny study
        "sample_size": _sample_score(card["sample_size"]) if card["sample_size"] else None,
        "recency": (_recency_score(card["year"], reference_year, recency_matters)
                    if (card["year"] or not recency_matters) else None),
    }


def compare_pair(a_vec, b_vec, weights):
    """Return (winner: 'a'|'b'|'draw', margin, per-dimension detail)."""
    margin = 0.0
    detail = {}
    for dim, w in weights.items():
        if a_vec[dim] is None or b_vec[dim] is None:
            detail[dim] = None
            continue
        d = round(a_vec[dim] - b_vec[dim], 4)
        detail[dim] = d
        margin += w * d
    margin = round(margin, 4)
    if margin > DRAW_MARGIN:
        return "a", margin, detail
    if margin < -DRAW_MARGIN:
        return "b", margin, detail
    return "draw", margin, detail


def bradley_terry(ids, wins):
    """MM iteration. wins[i][j] = score i earned vs j (win 1, draw 0.5)."""
    n = len(ids)
    if n == 0:
        return {}
    rating = {i: 1.0 for i in ids}
    total_wins = {i: sum(wins[i].values()) for i in ids}
    for _ in range(200):
        new = {}
        for i in ids:
            denom = 0.0
            for j in ids:
                if i == j:
                    continue
                games = wins[i][j] + wins[j][i]
                if games > 0:
                    denom += games / (rating[i] + rating[j])
            new[i] = (total_wins[i] + 0.5) / denom if denom > 0 else rating[i]
        shift = max(abs(new[i] - rating[i]) for i in ids)
        rating = new
        if shift < 1e-9:
            break
    # normalize so geometric mean = 1
    if n:
        g = math.exp(sum(math.log(max(r, 1e-12)) for r in rating.values()) / n)
        rating = {i: round(r / g, 4) for i, r in rating.items()}
    return rating


def run_tournament(entries, reference_year, recency_matters, weights=None):
    """entries: included records with card + directness + seed_rank."""
    weights = dict(weights or DIM_WEIGHTS)
    ids = [e["id"] for e in entries]
    vecs = {e["id"]: dimension_vector(e, reference_year, recency_matters) for e in entries}
    wins = {i: {j: 0.0 for j in ids} for i in ids}
    record = {i: {"wins": 0, "losses": 0, "draws": 0, "close_pairs": 0} for i in ids}
    pair_log = []
    upsets = []
    seed = {e["id"]: e.get("seed_rank") for e in entries}
    for x in range(len(ids)):
        for y in range(x + 1, len(ids)):
            a, b = ids[x], ids[y]
            winner, margin, detail = compare_pair(vecs[a], vecs[b], weights)
            if winner == "a":
                wins[a][b] += 1.0
                record[a]["wins"] += 1; record[b]["losses"] += 1
                w_id, l_id = a, b
            elif winner == "b":
                wins[b][a] += 1.0
                record[b]["wins"] += 1; record[a]["losses"] += 1
                w_id, l_id = b, a
            else:
                wins[a][b] += 0.5; wins[b][a] += 0.5
                record[a]["draws"] += 1; record[b]["draws"] += 1
                w_id = l_id = None
            if abs(margin) <= 0.08:
                record[a]["close_pairs"] += 1; record[b]["close_pairs"] += 1
            if w_id and seed.get(w_id) and seed.get(l_id) and seed[w_id] > seed[l_id]:
                upsets.append({"winner": w_id, "loser": l_id,
                               "winner_seed_rank": seed[w_id], "loser_seed_rank": seed[l_id],
                               "margin": margin})
            pair_log.append({"a": a, "b": b, "winner": w_id, "margin": margin,
                             "dimension_diffs_a_minus_b": detail})
    rating = bradley_terry(ids, wins)
    direct = {e["id"]: e["directness"] for e in entries}
    # tie-break chain: rating -> wins -> directness -> id (documented, deterministic)
    order = sorted(ids, key=lambda i: (-rating.get(i, 0), -record[i]["wins"],
                                       -direct.get(i, 0), i))
    ranks = {}
    for pos, i in enumerate(order, 1):
        ranks[i] = pos
    n = len(ids)
    table = []
    for i in order:
        pairs_played = max(n - 1, 1)
        table.append({
            "record_id": i,
            "tournament_rank": ranks[i],
            "bradley_terry_rating": rating.get(i),
            "wins": record[i]["wins"], "losses": record[i]["losses"],
            "draws": record[i]["draws"],
            "close_pair_fraction": round(record[i]["close_pairs"] / pairs_played, 4),
            "seed_rank_title_keyword": seed.get(i),
            "seed_displacement": (seed[i] - ranks[i]) if seed.get(i) else None,
            "dimension_vector": vecs[i],
        })
    return {
        "method": "pairwise head-to-head on evidence-card dimensions -> Bradley-Terry rating",
        "dimension_weights": weights,
        "draw_margin": DRAW_MARGIN,
        "pairs_played": len(pair_log),
        "expected_pairs": n * (n - 1) // 2,
        "table": table,
        "pair_log": pair_log,
        "upsets": upsets,
        "ranks": ranks,
        "ratings": rating,
    }


def weight_perturbation_robustness(entries, reference_year, recency_matters, top_k):
    base = run_tournament(entries, reference_year, recency_matters)
    base_ranks = base["ranks"]
    ids = [e["id"] for e in entries]
    runs = []
    rank_ranges = {i: [base_ranks[i], base_ranks[i]] for i in ids}
    topk_counts = {i: 0 for i in ids}
    base_topk = {i for i in ids if base_ranks[i] <= top_k}
    for dim in DIM_WEIGHTS:
        for delta in (0.1, -0.1):
            w = dict(DIM_WEIGHTS)
            w[dim] = max(0.0, w[dim] + delta)
            tot = sum(w.values())
            w = {k: v / tot for k, v in w.items()}
            t = run_tournament(entries, reference_year, recency_matters, weights=w)
            r = t["ranks"]
            topk = {i for i in ids if r[i] <= top_k}
            inter = len(topk & base_topk)
            union = len(topk | base_topk) or 1
            for i in ids:
                rank_ranges[i][0] = min(rank_ranges[i][0], r[i])
                rank_ranges[i][1] = max(rank_ranges[i][1], r[i])
                if r[i] <= top_k:
                    topk_counts[i] += 1
            runs.append({
                "perturbed_dimension": dim, "delta": delta,
                "top_k_overlap": inter,
                "top_k_jaccard": round(inter / union, 4),
                "entered_top_k": sorted(topk - base_topk),
                "left_top_k": sorted(base_topk - topk),
            })
    per_record = []
    for i in ids:
        lo, hi = rank_ranges[i]
        cls = "stable" if hi - lo <= 1 else ("near_stable" if hi - lo <= 3 else "unstable")
        per_record.append({
            "record_id": i, "base_rank": base_ranks[i],
            "rank_range": [lo, hi], "top_k_membership_of_8": topk_counts[i],
            "stability": cls,
            "straddles_top_k_boundary": lo <= top_k < hi,
        })
    mean_j = round(sum(r["top_k_jaccard"] for r in runs) / len(runs), 4) if runs else 1.0
    return {
        "perturbations": runs,
        "per_record": per_record,
        "mean_top_k_jaccard": mean_j,
        "boundary_records": [p["record_id"] for p in per_record if p["straddles_top_k_boundary"]],
        "note": "8 runs: each tournament dimension weight +/-0.1, renormalized; "
                "criteria-content errors are out of scope and guarded by card review.",
    }
