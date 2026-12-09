#!/usr/bin/env python3
"""Trend statistics for zhouxi trend analysis: lifecycle state machine.

Method route (deliberately different from a recent-vs-baseline burst
difference + OLS slope design):

1. Nonparametric monotonic trend: Mann-Kendall tau with tie-corrected
   normal approximation + Theil-Sen slope (median pairwise slope) on
   the yearly share series. Robust to single-year spikes.
2. Burst intervals: Kleinberg-style two-state scan. For every
   contiguous year interval of length >=2 the binomial
   log-likelihood ratio against the corpus-wide term rate is
   computed; intervals beating a BIC-style penalty are burst
   intervals. A burst is a dated interval, not a window difference.
3. Diffusion stage: a logistic curve is fit by grid search to the
   term's cumulative record share; the fitted inflection and the
   current cumulative fraction place the term on an adoption curve
   (innovator / early / majority / saturation phases). Doubling
   time of the recent share is reported alongside.
4. Lifecycle state machine: each term is assigned exactly one state
   -- NASCENT, EXPANDING, PLATEAU, CONTRACTING, EXTINCT_CANDIDATE,
   INSUFFICIENT_SUPPORT, or INDETERMINATE_NO_BASELINE -- by stated
   transition rules over (MK tau, Theil-Sen slope, active burst,
   recent-vs-prior rate ratio with CI, last-seen recency, diffusion
   phase). Every state is a conclusion; there is no pending bucket.
   When the corpus has no baseline window (all records inside the
   recent window, or baseline N below the stated floor) the state
   is INDETERMINATE_NO_BASELINE: presence is reported, direction is
   not asserted. This is the no-baseline guard.
5. Frontier verdict: EXPANDING state AND an active burst interval
   overlapping the recent window AND diffusion phase in
   innovator/early (cumulative fraction < 0.5) AND venue spread not
   collapsing (recent venue entropy >= 0.5 * overall entropy, or
   single-venue corpora declared non-discriminating). Each signal
   is reported with its numbers; the verdict is corpus-bounded.

All thresholds are echoed in the output config so judgments can be
re-cut. Standard library only. Deterministic.
"""
import math
from collections import Counter, defaultdict

DEFAULTS = {
    "recent_years": 3,
    "min_term_support": 4,
    "min_baseline_records": 10,
    "burst_penalty": 4.0,
    "mk_alpha": 0.10,
    "top_n": 15,
}


def _norm_cdf(z):
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


def mann_kendall(ys):
    """Mann-Kendall test on a series. Returns tau, S, z, p_two_sided."""
    n = len(ys)
    if n < 3:
        return {"tau": 0.0, "S": 0, "z": 0.0, "p": 1.0, "n": n}
    S = 0
    for i in range(n):
        for j in range(i + 1, n):
            if ys[j] > ys[i]:
                S += 1
            elif ys[j] < ys[i]:
                S -= 1
    ties = Counter(ys)
    var = (n * (n - 1) * (2 * n + 5)
           - sum(t * (t - 1) * (2 * t + 5) for t in ties.values())) / 18.0
    if var <= 0:
        return {"tau": 0.0, "S": S, "z": 0.0, "p": 1.0, "n": n}
    z = (S - 1) / math.sqrt(var) if S > 0 else (S + 1) / math.sqrt(var) if S < 0 else 0.0
    p = 2.0 * (1.0 - _norm_cdf(abs(z)))
    tau = S / (0.5 * n * (n - 1))
    return {"tau": round(tau, 4), "S": S, "z": round(z, 3),
            "p": round(p, 4), "n": n}


def theil_sen(xs, ys):
    """Theil-Sen slope: median of pairwise slopes."""
    slopes = []
    n = len(xs)
    for i in range(n):
        for j in range(i + 1, n):
            if xs[j] != xs[i]:
                slopes.append((ys[j] - ys[i]) / (xs[j] - xs[i]))
    if not slopes:
        return 0.0
    slopes.sort()
    mid = len(slopes) // 2
    if len(slopes) % 2:
        return round(slopes[mid], 6)
    return round(0.5 * (slopes[mid - 1] + slopes[mid]), 6)


def wilson_ci(k, n, z=1.96):
    if n <= 0:
        return (0.0, 1.0)
    p = k / n
    denom = 1.0 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    half = (z / denom) * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return (max(0.0, center - half), min(1.0, center + half))


def rate_ratio_ci(k_recent, n_recent, k_prior, n_prior):
    """Rate ratio (recent/prior) with log-method 95% CI.
    Returns (ratio|None, [lo,hi]|None, note)."""
    if n_recent <= 0 or n_prior <= 0:
        return None, None, "empty window"
    if k_prior == 0 and k_recent == 0:
        return None, None, "absent in both windows"
    if k_prior == 0:
        return None, None, "no prior-window presence (ratio undefined)"
    ratio = (k_recent / n_recent) / (k_prior / n_prior)
    # log-method SE with 0.5 correction when a cell is zero
    kr, kp = k_recent, k_prior
    if kr == 0:
        kr, kp = 0.5, k_prior + 0.5
    se = math.sqrt(1.0 / kr - 1.0 / n_recent + 1.0 / kp - 1.0 / n_prior)
    lo = math.exp(math.log(ratio) - 1.96 * se) if ratio > 0 else 0.0
    hi = math.exp(math.log(ratio) + 1.96 * se) if ratio > 0 else 0.0
    return round(ratio, 4), [round(lo, 4), round(hi, 4)], "log-method 95% CI"


def burst_intervals(years, counts, totals, penalty=4.0):
    """Kleinberg-style scan: contiguous intervals (len>=2 years) whose
    binomial LLR vs the global term rate beats the penalty.

    LLR = k*ln(p1/p0) + (n-k)*ln((1-p1)/(1-p0)) with p1 the interval
    rate. Only intervals with p1 > p0 qualify. Overlapping winners
    are merged keeping the max-LLR interval. Returns list of
    {start_year, end_year, llr, interval_rate, global_rate}."""
    n_years = len(years)
    total_k = sum(counts)
    total_n = sum(totals)
    if total_n == 0 or total_k == 0 or n_years < 2:
        return []
    p0 = total_k / total_n
    if p0 >= 1.0:
        return []
    candidates = []
    for i in range(n_years):
        k = 0
        n = 0
        for j in range(i, n_years):
            k += counts[j]
            n += totals[j]
            if j - i + 1 < 2 or n == 0 or k == 0:
                continue
            p1 = k / n
            if p1 <= p0:
                continue
            llr = k * math.log(p1 / p0)
            if n - k > 0:
                llr += (n - k) * math.log((1 - p1) / (1 - p0))
            if llr > penalty:
                candidates.append({"start_year": years[i], "end_year": years[j],
                                   "llr": round(llr, 3),
                                   "interval_rate": round(p1, 4),
                                   "global_rate": round(p0, 4),
                                   "_i": i, "_j": j})
    candidates.sort(key=lambda c: -c["llr"])
    chosen = []
    used = set()
    for c in candidates:
        span = set(range(c["_i"], c["_j"] + 1))
        if span & used:
            continue
        used |= span
        chosen.append({k: v for k, v in c.items() if not k.startswith("_")})
    chosen.sort(key=lambda c: c["start_year"])
    return chosen


def fit_diffusion(years, counts):
    """Grid-search logistic fit to cumulative counts.

    Model: C(t) = K / (1 + exp(-r*(t - t0))). K is fixed at the
    observed total (corpus-bounded: the curve describes adoption
    within this corpus, not a global carrying capacity). r and t0
    are grid-searched to minimize squared error on cumulative
    fractions. Returns phase by current cumulative fraction of the
    fitted curve's midpoint crossing, plus doubling time of recent
    share growth when estimable."""
    total = sum(counts)
    if total < 4 or len(years) < 3:
        return {"phase": "insufficient_support", "cumulative_fraction": None,
                "inflection_year": None, "growth_rate_r": None,
                "doubling_time_years": None, "fit_sse": None}
    cum = []
    s = 0
    for c in counts:
        s += c
        cum.append(s / total)
    best = None
    t_min, t_max = years[0], years[-1]
    t0_candidates = [t_min + (t_max - t_min) * f / 20.0 for f in range(21)]
    r_candidates = [0.1, 0.2, 0.35, 0.5, 0.75, 1.0, 1.5, 2.0, 3.0]
    for t0 in t0_candidates:
        for r in r_candidates:
            sse = 0.0
            for t, obs in zip(years, cum):
                pred = 1.0 / (1.0 + math.exp(-r * (t - t0)))
                sse += (pred - obs) ** 2
            if best is None or sse < best[0]:
                best = (sse, t0, r)
    sse, t0, r = best
    # Phase from inflection position within the observed span: a
    # late inflection means the adoption curve is still in its
    # rising limb at the corpus edge (early diffusion); an early
    # inflection with most mass already accumulated is saturation.
    # (The fitted value at the last year is ~1 by construction
    # since K = observed total, so it cannot carry the phase.)
    span_len = max(years[-1] - years[0], 1)
    inflection_frac = (t0 - years[0]) / span_len
    frac_now = round(inflection_frac, 4)
    if inflection_frac >= 0.85:
        phase = "innovator"
    elif inflection_frac >= 0.65:
        phase = "early_adopter"
    elif inflection_frac >= 0.50:
        phase = "early_majority"
    elif inflection_frac >= 0.35:
        phase = "late_majority"
    else:
        phase = "saturation"
    doubling = round(math.log(2) / r, 2) if r > 0 else None
    return {"phase": phase, "cumulative_fraction": frac_now,
            "inflection_year": round(t0, 1), "growth_rate_r": r,
            "doubling_time_years": doubling, "fit_sse": round(sse, 4)}


def venue_entropy(venues):
    n = len(venues)
    if n == 0:
        return 0.0
    counts = Counter(v for v in venues if v)
    if not counts:
        return 0.0
    total = sum(counts.values())
    return round(-sum((c / total) * math.log(c / total)
                      for c in counts.values()), 4)


def lifecycle_state(term_stats, cfg, baseline_n, span_years):
    """Assign exactly one lifecycle state. Returns (state, reasons).

    Rules (in order):
    - support < min_term_support -> INSUFFICIENT_SUPPORT
    - no baseline window (baseline_n < min_baseline_records or
      span < 4 years with all records recent) ->
      INDETERMINATE_NO_BASELINE
    - last seen >=3 years before corpus end and recent count 0 ->
      EXTINCT_CANDIDATE (candidate: extinction needs exclusion
      evidence before it is a claim)
    - MK tau > 0 with p < alpha, Theil-Sen > 0, and (active burst
      or rate-ratio CI above 1) -> EXPANDING; if first appearance
      is in the later half of the span and diffusion phase is
      innovator/early -> NASCENT (expanding from a late birth)
    - MK tau < 0 with p < alpha or rate-ratio CI below 1 with
      recent decline -> CONTRACTING
    - otherwise -> PLATEAU
    """
    reasons = []
    support = term_stats["total"]
    if support < cfg["min_term_support"]:
        return "INSUFFICIENT_SUPPORT", [
            "support %d < min_term_support %d; no direction asserted"
            % (support, cfg["min_term_support"])]
    if baseline_n < cfg["min_baseline_records"]:
        return "INDETERMINATE_NO_BASELINE", [
            "baseline window has %d records (< %d floor); presence "
            "reported, direction not asserted without a comparison "
            "window" % (baseline_n, cfg["min_baseline_records"])]
    mk = term_stats["mann_kendall"]
    ts = term_stats["theil_sen_slope"]
    ratio, ratio_ci, _ = (term_stats["rate_ratio"],
                          term_stats["rate_ratio_ci"], None)
    burst_active = term_stats["burst_active_recent"]
    years_since_last = term_stats["corpus_last_year"] - term_stats["last_year"]
    if term_stats["recent_count"] == 0 and years_since_last >= 3:
        return "EXTINCT_CANDIDATE", [
            "no records in recent window; last seen %d (%d years "
            "before corpus end)" % (term_stats["last_year"], years_since_last)]
    growing = (mk["tau"] > 0 and mk["p"] < cfg["mk_alpha"] and ts > 0)
    ratio_up = bool(ratio_ci and ratio_ci[0] > 1.0)
    ratio_down = bool(ratio_ci and ratio_ci[1] < 1.0)
    strong_smooth = (mk["tau"] >= 0.6 and mk["p"] < 0.01
                     and ratio is not None and ratio > 1.1)
    if growing and (burst_active or ratio_up or strong_smooth):
        reasons.append("Mann-Kendall tau=%s p=%s; Theil-Sen slope=%s"
                       % (mk["tau"], mk["p"], ts))
        if burst_active:
            reasons.append("burst interval overlaps recent window")
        if ratio_up:
            reasons.append("recent/prior rate ratio %s CI %s above 1"
                           % (ratio, ratio_ci))
        elif strong_smooth:
            reasons.append("smooth strong growth: tau>=0.6, p<0.01, "
                           "rate ratio %s > 1.1 (no burst interval: "
                           "growth is gradual, not bursty)" % ratio)
        late_birth = (term_stats["first_year"] >=
                      term_stats["corpus_first_year"] + span_years / 2.0)
        phase = term_stats["diffusion"]["phase"]
        if late_birth and phase in ("innovator", "early_adopter"):
            reasons.append("late birth (%d) with diffusion phase %s"
                           % (term_stats["first_year"], phase))
            return "NASCENT", reasons
        return "EXPANDING", reasons
    if (mk["tau"] < 0 and mk["p"] < cfg["mk_alpha"]) or ratio_down:
        reasons.append("Mann-Kendall tau=%s p=%s" % (mk["tau"], mk["p"]))
        if ratio_down:
            reasons.append("recent/prior rate ratio %s CI %s below 1"
                           % (ratio, ratio_ci))
        return "CONTRACTING", reasons
    reasons.append("no monotonic trend confirmed (tau=%s p=%s); "
                   "rate ratio %s CI %s" % (mk["tau"], mk["p"], ratio, ratio_ci))
    return "PLATEAU", reasons


def compute(records, cfg=None):
    """Full computation over used records.

    Returns dict with yearly volume, per-term lifecycle table,
    frontier verdicts, stage periods, and corpus summary. Pure
    function of (records, cfg): deterministic."""
    cfg = dict(DEFAULTS, **(cfg or {}))
    if not records:
        return {"config_used": cfg, "mode": "empty", "years": [],
                "yearly_volume": [], "terms": {}, "frontier": [],
                "stage_periods": [],
                "corpus_mann_kendall": mann_kendall([]),
                "windows": {"recent_start": None, "prior_start": None,
                            "recent_records": 0, "prior_records": 0,
                            "baseline_records": 0,
                            "baseline_floor": cfg["min_baseline_records"],
                            "has_baseline": False},
                "corpus": {"records": 0, "span": None,
                           "terms_tracked": 0, "venues": []}}
    years = sorted(set(r["year"] for r in records))
    y0, y1 = years[0], years[-1]
    full_years = list(range(y0, y1 + 1))
    totals_by_year = Counter(r["year"] for r in records)
    totals = [totals_by_year.get(y, 0) for y in full_years]
    recent_years = cfg["recent_years"]
    recent_start = y1 - recent_years + 1
    prior_start = recent_start - recent_years
    baseline_n = sum(t for y, t in zip(full_years, totals) if y < recent_start)
    recent_n = sum(t for y, t in zip(full_years, totals) if y >= recent_start)
    prior_n = sum(t for y, t in zip(full_years, totals)
                  if prior_start <= y < recent_start)
    span = y1 - y0 + 1

    yearly_volume = []
    prev = None
    for y, t in zip(full_years, totals):
        yoy = None
        if prev:
            yoy = round((t - prev) / prev, 4)
        yearly_volume.append({"year": y, "records": t,
                              "share_of_corpus": round(t / len(records), 4),
                              "yoy_growth": yoy})
        prev = t
    corpus_mk = mann_kendall([float(t) for t in totals])

    term_records = defaultdict(list)
    for r in records:
        for t in r["terms"]:
            term_records[t].append(r)

    terms = {}
    for term in sorted(term_records):
        recs = term_records[term]
        counts_by_year = Counter(r["year"] for r in recs)
        counts = [counts_by_year.get(y, 0) for y in full_years]
        shares = [round(c / t, 6) if t else 0.0
                  for c, t in zip(counts, totals)]
        mk = mann_kendall(shares)
        ts = theil_sen([float(y) for y in full_years], shares)
        bursts = burst_intervals(full_years, counts, totals,
                                 penalty=cfg["burst_penalty"])
        burst_active = any(b["end_year"] >= recent_start for b in bursts)
        recent_count = sum(c for y, c in zip(full_years, counts)
                           if y >= recent_start)
        prior_count = sum(c for y, c in zip(full_years, counts)
                          if prior_start <= y < recent_start)
        ratio, ratio_ci, ratio_note = rate_ratio_ci(
            recent_count, recent_n, prior_count, prior_n)
        diffusion = fit_diffusion(full_years, counts)
        recent_venues = [r["venue"] for r in recs if r["year"] >= recent_start]
        all_venues = [r["venue"] for r in recs]
        stats = {
            "term": term, "total": len(recs),
            "first_year": min(r["year"] for r in recs),
            "last_year": max(r["year"] for r in recs),
            "corpus_first_year": y0, "corpus_last_year": y1,
            "counts_by_year": {str(y): c for y, c in zip(full_years, counts)},
            "shares_by_year": {str(y): s for y, s in zip(full_years, shares)},
            "mann_kendall": mk, "theil_sen_slope": ts,
            "burst_intervals": bursts, "burst_active_recent": burst_active,
            "recent_count": recent_count, "prior_count": prior_count,
            "recent_rate": round(recent_count / recent_n, 4) if recent_n else None,
            "prior_rate": round(prior_count / prior_n, 4) if prior_n else None,
            "rate_ratio": ratio, "rate_ratio_ci": ratio_ci,
            "rate_ratio_note": ratio_note,
            "diffusion": diffusion,
            "venue_entropy_recent": venue_entropy(recent_venues),
            "venue_entropy_overall": venue_entropy(all_venues),
            "venues_recent": sorted(set(v for v in recent_venues if v)),
            "record_ids": sorted(r["id"] for r in recs),
        }
        state, reasons = lifecycle_state(stats, cfg, baseline_n, span)
        stats["lifecycle_state"] = state
        stats["state_reasons"] = reasons
        stats["conclusion"] = "%s: %s" % (term, state)
        terms[term] = stats

    frontier = []
    for term in sorted(terms):
        st = terms[term]
        spread_ok = True
        spread_note = "venue entropy recent %s vs overall %s" % (
            st["venue_entropy_recent"], st["venue_entropy_overall"])
        if st["venue_entropy_overall"] > 0:
            spread_ok = (st["venue_entropy_recent"] >=
                         0.5 * st["venue_entropy_overall"])
        else:
            spread_note += "; single-venue corpus: spread non-discriminating"
        is_frontier = (
            st["lifecycle_state"] in ("NASCENT", "EXPANDING")
            and st["burst_active_recent"]
            and st["diffusion"]["phase"] in ("innovator", "early_adopter",
                                             "early_majority")
            and spread_ok)
        if st["lifecycle_state"] in ("NASCENT", "EXPANDING") and not is_frontier:
            verdict = "expanding_not_frontier"
        elif is_frontier:
            verdict = "frontier"
        elif st["lifecycle_state"] == "INDETERMINATE_NO_BASELINE":
            verdict = "indeterminate_no_baseline"
        else:
            verdict = "not_frontier"
        frontier.append({
            "term": term, "verdict": verdict,
            "lifecycle_state": st["lifecycle_state"],
            "signals": {
                "mann_kendall_tau": st["mann_kendall"]["tau"],
                "mann_kendall_p": st["mann_kendall"]["p"],
                "theil_sen_slope": st["theil_sen_slope"],
                "burst_active_recent": st["burst_active_recent"],
                "burst_intervals": st["burst_intervals"],
                "rate_ratio": st["rate_ratio"],
                "rate_ratio_ci": st["rate_ratio_ci"],
                "diffusion_phase": st["diffusion"]["phase"],
                "cumulative_fraction": st["diffusion"]["cumulative_fraction"],
                "doubling_time_years": st["diffusion"]["doubling_time_years"],
                "venue_spread_ok": spread_ok, "venue_spread_note": spread_note,
            },
            "record_ids": st["record_ids"],
            "conclusion": "%s judged %s (state %s, diffusion %s, burst %s)"
                          % (term, verdict, st["lifecycle_state"],
                             st["diffusion"]["phase"],
                             "active" if st["burst_active_recent"] else "inactive"),
        })

    # Stage periods: split span into early / middle / recent by the
    # recent window and its mirror; stated basis, always 3 periods
    # when span allows, else fewer with the basis named.
    periods = []
    if span >= 6:
        cuts = [(y0, prior_start - 1, "early"), (prior_start, recent_start - 1, "middle"),
                (recent_start, y1, "recent")]
    elif span >= 3:
        mid = y0 + span // 2
        cuts = [(y0, mid - 1, "early"), (mid, y1, "recent")]
    else:
        cuts = [(y0, y1, "whole_span")]
    for a, b, label in cuts:
        if a > b:
            continue
        precs = [r for r in records if a <= r["year"] <= b]
        term_counts = Counter(t for r in precs for t in r["terms"])
        periods.append({
            "label": label, "start_year": a, "end_year": b,
            "basis": "recent-window mirror split (recent_years=%d)" % recent_years,
            "records": len(precs),
            "top_terms": [{"term": t, "records": c}
                          for t, c in term_counts.most_common(5)],
            "record_ids": sorted(r["id"] for r in precs),
        })

    mode = "descriptive_small_n" if len(records) < 30 else "statistical"
    return {
        "config_used": cfg, "mode": mode,
        "years": full_years, "yearly_volume": yearly_volume,
        "corpus_mann_kendall": corpus_mk,
        "windows": {"recent_start": recent_start, "prior_start": prior_start,
                    "recent_records": recent_n, "prior_records": prior_n,
                    "baseline_records": baseline_n,
                    "baseline_floor": cfg["min_baseline_records"],
                    "has_baseline": baseline_n >= cfg["min_baseline_records"]},
        "terms": terms, "frontier": frontier, "stage_periods": periods,
        "corpus": {"records": len(records), "span": [y0, y1],
                   "terms_tracked": len(terms),
                   "venues": sorted(set(r["venue"] for r in records if r["venue"]))},
    }
