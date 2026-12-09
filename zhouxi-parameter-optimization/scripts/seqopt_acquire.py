#!/usr/bin/env python3
"""Constraint-aware sequential design: acquisition, batch, decisions.

Pipeline: disposition every historical run -> fit kernel-ridge surrogate
-> build a feasible candidate pool (LHS + local probes + candidate plans)
-> score by Expected Improvement with cost and constraint-slack penalties
-> select the next batch by greedy sequential hallucination (each pick is
fantasized into the training set before the next pick, so the batch
spreads instead of collapsing on one point) -> per-parameter conclusions
and per-candidate verdicts, every one of them decided, none left pending
-> stopping decision against thresholds fixed before the batch runs.
"""

import math
import random

from seqopt_kernel import KernelRidge, lhs_points, replicate_noise, sensitivity, interaction_screen, snap, encode

EPS = 1e-9


def _phi(z):
    return math.exp(-0.5 * z * z) / math.sqrt(2 * math.pi)


def _Phi(z):
    return 0.5 * (1 + math.erf(z / math.sqrt(2)))


def run_cost(settings, state):
    b = state["budget"]
    cm = b.get("cost_model")
    if cm:
        total = cm.get("base") or 0.0
        for name, coef in (cm.get("coeffs") or {}).items():
            v = settings.get(name)
            if isinstance(v, (int, float)):
                total += coef * v
        return round(total, 6)
    if b.get("per_run") is not None:
        return b["per_run"]
    return None


def constraint_slacks(settings, state):
    out = []
    for c in state["constraints"]:
        lhs = 0.0
        ok = True
        for name, coef in c["terms"].items():
            v = settings.get(name)
            if not isinstance(v, (int, float)):
                ok = False
                break
            lhs += coef * v
        if not ok:
            out.append({"text": c["text"], "slack": None, "satisfied": None, "safety": c["safety"]})
            continue
        slack = (c["rhs"] - lhs) if c["op"] == "<=" else (lhs - c["rhs"])
        out.append({"text": c["text"], "lhs": round(lhs, 6), "rhs": c["rhs"],
                    "slack": round(slack, 6), "satisfied": slack >= -1e-9, "safety": c["safety"]})
    return out


def feasibility(settings, state):
    """Return (feasible, violations list)."""
    violations = []
    for p in state["params"]:
        name = p["name"]
        v = settings.get(name)
        if v is None or v == "":
            violations.append({"parameter": name, "kind": "missing_value", "detail": "no value given"})
            continue
        if p["kind"] == "categorical":
            if p["levels"] and str(v) not in [str(x) for x in p["levels"]]:
                violations.append({"parameter": name, "kind": "unknown_level",
                                   "detail": "level '%s' not in declared levels %s" % (v, p["levels"])})
            elif str(v) in [str(x) for x in (p["excluded_levels"] or [])]:
                violations.append({"parameter": name, "kind": "excluded_level",
                                   "detail": "level '%s' excluded by a negation constraint in the material" % v})
        else:
            if not isinstance(v, (int, float)):
                violations.append({"parameter": name, "kind": "unparseable_value",
                                   "detail": "value %r is not numeric" % (v,)})
            elif p["min"] is not None and v < p["min"] - EPS:
                violations.append({"parameter": name, "kind": "below_domain_min",
                                   "detail": "%s < domain min %s" % (v, p["min"])})
            elif p["max"] is not None and v > p["max"] + EPS:
                violations.append({"parameter": name, "kind": "above_domain_max",
                                   "detail": "%s > domain max %s" % (v, p["max"])})
    for s in constraint_slacks(settings, state):
        if s["satisfied"] is False:
            violations.append({"parameter": None, "kind": "linear_constraint",
                               "detail": "%s violated: lhs %s vs rhs %s" % (s["text"][:80], s.get("lhs"), s["rhs"]),
                               "safety": s["safety"]})
    return (len(violations) == 0), violations


def disposition_runs(state):
    ledger = []
    for r in state["runs"]:
        entry = {"run_id": r["run_id"], "source": r["source"], "settings": r["settings"],
                 "response": r["response"], "conditions": r["conditions"], "cost": r.get("cost")}
        if r.get("encoding_damaged"):
            entry["disposition"] = "excluded_encoding_damaged"
            entry["reason"] = "row contains replacement characters; key fields unreadable"
        elif r["response"] is None:
            entry["disposition"] = "excluded_missing_response"
            entry["reason"] = "response value absent or unparseable (%s)" % r["conditions"].get("_response_raw", "empty")
        else:
            unparseable = [p["name"] for p in state["params"]
                           if p["kind"] == "numeric" and r["settings"].get(p["name"]) is not None
                           and not isinstance(r["settings"].get(p["name"]), (int, float))]
            missing = [p["name"] for p in state["params"] if r["settings"].get(p["name"]) in (None, "")]
            if unparseable:
                entry["disposition"] = "excluded_unparseable"
                entry["reason"] = "non-numeric value for numeric parameter(s) %s" % unparseable
            elif missing:
                entry["disposition"] = "excluded_missing_settings"
                entry["reason"] = "missing setting(s) %s" % missing
            else:
                feas, viol = feasibility(r["settings"], state)
                if feas:
                    entry["disposition"] = "used"
                    entry["reason"] = "inside declared domain and all constraints"
                else:
                    entry["disposition"] = "excluded_infeasible"
                    entry["reason"] = "; ".join(v["detail"] for v in viol)
                    entry["violations"] = viol
        ledger.append(entry)
    return ledger


def _expected_improvement(mu, sd, best, direction, xi):
    if sd is None or sd <= 0:
        return 0.0
    imp = (mu - best - xi) if direction == "maximize" else (best - mu - xi)
    z = imp / sd
    return max(0.0, imp * _Phi(z) + sd * _phi(z))


def _nearest_runs(settings, used_runs, params, k=3):
    if not used_runs:
        return []
    x = encode(settings, params)
    scored = []
    for r in used_runs:
        xi = encode(r["settings"], params)
        d = math.sqrt(sum((a - b) ** 2 for a, b in zip(x, xi)))
        scored.append((d, r["run_id"], r["source"]))
    scored.sort()
    return [{"run_id": rid, "source": src, "normalized_distance": round(d, 6)} for d, rid, src in scored[:k]]


def _conflict_analysis(state, rng):
    """Least-violating point and joint relaxation amounts."""
    pool = lhs_points(state["params"], 20000, rng)
    best, best_pen = None, None
    for s in pool:
        pen = 0.0
        for p in state["params"]:
            if p["kind"] != "numeric":
                continue
            v = s.get(p["name"])
            span = (p["max"] - p["min"]) or 1.0
            if v < p["min"]:
                pen += (p["min"] - v) / span
            if v > p["max"]:
                pen += (v - p["max"]) / span
        for sl in constraint_slacks(s, state):
            if sl["slack"] is not None and sl["slack"] < 0:
                pen += abs(sl["slack"]) / max(1.0, abs(sl["rhs"]))
        if best_pen is None or pen < best_pen:
            best, best_pen = s, pen
    relax = []
    for sl in constraint_slacks(best, state):
        if sl["slack"] is not None and sl["slack"] < 0:
            relax.append({"constraint": sl["text"], "relax_by_at_least": round(abs(sl["slack"]), 6),
                          "safety": sl["safety"],
                          "note": "safety constraint: relaxation requires expert confirmation, never automatic"
                                  if sl["safety"] else "relaxation is a researcher decision"})
    for p in state["params"]:
        if p["kind"] == "categorical":
            allowed = [lv for lv in (p["levels"] or []) if lv not in (p["excluded_levels"] or [])]
            if not allowed:
                relax.append({"constraint": "parameter %s has no allowed level" % p["name"],
                              "relax_by_at_least": None, "safety": False,
                              "note": "every declared level is excluded; a level must be re-admitted by the researcher"})
    return {"least_violating_point": best, "joint_relaxations": relax,
            "samples_searched": 20000}


def analyze(state, batch_size=6, seed=11):
    rng = random.Random(seed)
    params = state["params"]
    direction = state["response"]["direction"]
    ledger = disposition_runs(state)
    used = [e for e in ledger if e["disposition"] == "used"]
    used_runs = [{"run_id": e["run_id"], "settings": e["settings"],
                  "response": e["response"], "source": e["source"]} for e in used]

    noise_sd, rep_groups = replicate_noise(used_runs, params) if used_runs else (None, [])
    model = KernelRidge(params)
    min_runs = max(6, 2 * len(params) + 2)
    if len(used_runs) >= min_runs:
        model.fit(used_runs)
    noise_for_gates = noise_sd or model.loo_rmse
    if model.quality != "unfit":
        model.noise_var = (noise_sd ** 2) if noise_sd else 0.25 * (model.loo_mse or 0.0)

    best_run = None
    if used_runs:
        best_run = (max if direction == "maximize" else min)(used_runs, key=lambda r: r["response"])
    best_val = best_run["response"] if best_run else None
    incumbent_val = best_val
    if model.quality == "usable" and used_runs:
        post = []
        for r in used_runs:
            mu, _, _ = model.predict(r["settings"])
            if mu is not None:
                post.append(mu)
        if post:
            incumbent_val = max(post) if direction == "maximize" else min(post)
    context = dict(best_run["settings"]) if best_run else _domain_center(params)

    sens = sensitivity(model, params, context)
    inter = interaction_screen(model, params, context, noise_for_gates)

    # ---- feasible pool
    pool = lhs_points(params, 6000, rng)
    if best_run:
        for _ in range(800):
            s = {}
            for p in params:
                if p["kind"] == "categorical":
                    s[p["name"]] = best_run["settings"].get(p["name"])
                else:
                    span = p["max"] - p["min"]
                    v = best_run["settings"][p["name"]] + rng.gauss(0, 0.08 * span)
                    s[p["name"]] = snap(v, p)
            pool.append(s)
    feas_pool = []
    seen_keys = set()
    for s in pool:
        feas, _ = feasibility(s, state)
        if not feas:
            continue
        key = tuple(str(s.get(p["name"])) for p in params)
        if key in seen_keys:
            continue
        seen_keys.add(key)
        feas_pool.append(s)

    mode = "sequential_design"
    conflict = None
    if not feas_pool:
        mode = "constraint_conflict"
        conflict = _conflict_analysis(state, rng)
    elif model.quality != "usable":
        mode = "sequential_explore"

    resp_range = None
    if used_runs:
        ys = [r["response"] for r in used_runs]
        resp_range = max(ys) - min(ys)

    # ---- acquisition scoring
    def score_point(s, mdl, incumbent=None):
        mu, sd, dist = mdl.predict(s)
        cost = run_cost(s, state)
        entry = {"settings": s, "predicted_mean": None, "predicted_sd": None,
                 "min_distance_to_runs": round(dist, 6) if dist is not None else None,
                 "expected_improvement": None, "ucb": None, "cost": cost,
                 "constraint_slacks": constraint_slacks(s, state)}
        if mu is None:
            return entry
        extrap = (dist is not None and dist > 0.45) or (sd is not None and model.loo_rmse and sd > 0.95 * model.loo_rmse and dist and dist > 0.3)
        entry["extrapolation"] = bool(extrap)
        if extrap and mdl.quality != "usable":
            entry["prediction_withheld"] = "outside surrogate support (min normalized distance %s); value not quoted" % entry["min_distance_to_runs"]
            return entry
        entry["predicted_mean"] = round(mu, 6)
        entry["predicted_sd"] = round(sd, 6) if sd is not None else None
        if best_val is not None and resp_range:
            xi = 0.01 * resp_range
            _, sd_latent, _ = mdl.predict(s, latent=True)
            entry["latent_sd"] = round(sd_latent, 6) if sd_latent is not None else None
            ei = _expected_improvement(mu, sd_latent, incumbent if incumbent is not None else incumbent_val, direction, xi)
            entry["expected_improvement"] = round(ei, 6)
            entry["ucb"] = round(mu + 2.0 * sd, 6) if direction == "maximize" else round(mu - 2.0 * sd, 6)
            score = ei / resp_range
            # cost penalty: at most 5% of the normalized EI scale
            if cost is not None and state["budget"]["total"]:
                score -= 0.05 * (cost / state["budget"]["total"]) * batch_size
            # boundary soft penalty: sitting on a constraint edge is risky
            tight = [sl for sl in entry["constraint_slacks"]
                     if sl["slack"] is not None and abs(sl["slack"]) <= 0.02 * max(1.0, abs(sl["rhs"]))]
            if tight:
                score *= 0.9
                entry["boundary_note"] = "within 2% of a constraint boundary; score discounted 10%"
            entry["_score"] = score
        return entry

    scored = [score_point(s, model) for s in feas_pool]
    max_ei = max([e["expected_improvement"] or 0 for e in scored], default=0.0)
    max_sd = max([e["predicted_sd"] or 0 for e in scored], default=0.0)

    # ---- batch selection
    budget = state["budget"]
    spent = sum((e["cost"] or 0) for e in ledger if e["disposition"] == "used")
    if budget["per_run"] is not None or budget["cost_model"]:
        spent = sum(run_cost(e["settings"], state) or 0 for e in ledger if e["disposition"] == "used")
    remaining = (budget["total"] - spent) if budget["total"] is not None else None

    # stopping thresholds are fixed before the batch is chosen
    ei_threshold = max(0.25 * noise_for_gates, 0.005 * resp_range) if (noise_for_gates and resp_range) else None
    budget_exhausted = remaining is not None and remaining <= 0
    converged = (ei_threshold is not None and max_ei < ei_threshold and model.quality == "usable")

    batch = []
    if mode == "constraint_conflict" or budget_exhausted:
        batch = []
    elif converged:
        # confirmation batch only: replicate the predicted optimum and the incumbent
        cand = [e for e in scored if e.get("predicted_mean") is not None]
        if cand:
            o = (max if direction == "maximize" else min)(cand, key=lambda c: c["predicted_mean"])
            e = dict(o)
            e.pop("_score", None)
            e["role"] = "confirm_predicted_optimum"
            e["batch_index"] = 1
            batch.append(e)
        if best_run:
            e = score_point(dict(best_run["settings"]), model)
            e.pop("_score", None)
            e["role"] = "incumbent_control"
            e["batch_index"] = len(batch) + 1
            batch.append(e)
    elif model.quality == "usable" and scored:
        # shortlist: rescoring the full pool every slot is wasteful; the
        # shortlist keeps the EI/UCB/mean/sd leaders, hallucination then
        # re-ranks only these
        def _key(s):
            return tuple(str(s.get(p["name"])) for p in params)
        short = {}
        for e in sorted(scored, key=lambda c: -(c.get("_score") or -1e18))[:300]:
            short[_key(e["settings"])] = e["settings"]
        for e in sorted(scored, key=lambda c: -(c.get("predicted_sd") or 0))[:120]:
            short[_key(e["settings"])] = e["settings"]
        for e in sorted([c for c in scored if c.get("predicted_mean") is not None],
                        key=lambda c: -c["predicted_mean"] if direction == "maximize" else c["predicted_mean"])[:120]:
            short[_key(e["settings"])] = e["settings"]
        shortlist = list(short.values())
        work_runs = list(used_runs)
        work_model = model
        remaining_budget = remaining
        picked_keys = set()
        picked_vecs = []
        cur_incumbent = incumbent_val
        for slot in range(batch_size):
            cand = [score_point(s, work_model, cur_incumbent) for s in shortlist
                    if _key(s) not in picked_keys]
            cand = [c for c in cand if c.get("_score") is not None]
            if picked_vecs:
                spaced = [c for c in cand if all(
                    math.sqrt(sum((a - b) ** 2 for a, b in zip(encode(c["settings"], params), pv))) >= 0.05
                    for pv in picked_vecs)]
                if spaced:
                    cand = spaced
            if not cand:
                break
            slot_max_ei = max(c["expected_improvement"] or 0 for c in cand)
            if slot == 0:
                pick = (max if direction == "maximize" else min)(cand, key=lambda c: c["predicted_mean"])
                role = "exploit_predicted_optimum"
            elif ei_threshold is not None and slot_max_ei < ei_threshold:
                far = [c for c in cand if all(
                    math.sqrt(sum((a - b) ** 2 for a, b in zip(encode(c["settings"], params), pv))) >= 0.15
                    for pv in picked_vecs)] or cand
                pick = max(far, key=lambda c: (c["predicted_sd"] or 0))
                role = "explore_max_uncertainty"
            elif slot == batch_size - 1 and max_sd > 2 * (noise_for_gates or 0) and batch_size >= 3:
                pick = max(cand, key=lambda c: (c["predicted_sd"] or 0))
                role = "explore_max_uncertainty"
            else:
                pick = max(cand, key=lambda c: c["_score"])
                role = "acquisition_ei"
            if remaining_budget is not None and pick["cost"] is not None and pick["cost"] > remaining_budget:
                affordable = [c for c in cand if (c["cost"] or 0) <= remaining_budget]
                if not affordable:
                    break
                pick = max(affordable, key=lambda c: c["_score"])
                role = "acquisition_ei_budget_limited"
            pick = dict(pick)
            pick.pop("_score", None)
            pick["role"] = role
            pick["batch_index"] = slot + 1
            batch.append(pick)
            picked_keys.add(_key(pick["settings"]))
            picked_vecs.append(encode(pick["settings"], params))
            if remaining_budget is not None and pick["cost"] is not None:
                remaining_budget -= pick["cost"]
            if pick["predicted_mean"] is not None:
                work_runs = work_runs + [{"run_id": "HALLUC-%d" % (slot + 1), "settings": pick["settings"],
                                          "response": pick["predicted_mean"], "source": "fantasized"}]
                work_model = _refit_fixed(work_runs, params, model.ell, model.lam, model.noise_var)
    else:
        picks = _maximin_subset(feas_pool, params, batch_size, used_runs, rng)
        for i, s in enumerate(picks):
            e = score_point(s, model)
            e.pop("_score", None)
            e["role"] = "explore_coverage"
            e["batch_index"] = i + 1
            batch.append(e)

    # enrich batch entries
    for e in batch:
        e["nearest_runs"] = _nearest_runs(e["settings"], used_runs, params)
        e["evidence_anchors"] = [n["run_id"] + " (" + n["source"] + ")" for n in e["nearest_runs"]]
        risks = []
        if e.get("extrapolation"):
            risks.append("extrapolation: prediction rests on kernel support far from observed runs")
        if e.get("boundary_note"):
            risks.append("constraint boundary: small execution error could violate a hard constraint")
        if e.get("predicted_sd") and noise_for_gates and e["predicted_sd"] > 2 * noise_for_gates:
            risks.append("high predictive uncertainty (sd %s vs noise %s)" % (e["predicted_sd"], round(noise_for_gates, 6)))
        if model.quality == "weak":
            risks.append("surrogate graded weak (LOO/SD above 0.6); treat predicted values as ordering hints only")
        if not risks:
            risks.append("standard run-to-run noise; confirmation replicates in the validation design arbitrate")
        e["risks"] = risks
        if e.get("predicted_mean") is not None and best_val is not None:
            gain = (e["predicted_mean"] - best_val) if direction == "maximize" else (best_val - e["predicted_mean"])
            e["expected_gain"] = {
                "value": round(gain, 6), "basis": "surrogate_band",
                "band": [round(e["predicted_mean"] - (e["predicted_sd"] or 0), 6),
                         round(e["predicted_mean"] + (e["predicted_sd"] or 0), 6)],
                "gain_vs_noise": ("above_noise" if noise_for_gates and gain > noise_for_gates else "within_noise_or_band"),
            }
        else:
            e["expected_gain"] = {"value": None, "basis": "coverage_information",
                                  "note": "no numeric gain claimed; this run buys information in an unsampled region"}
        e["validation_design"] = {
            "replicates": 2 if e["role"] in ("exploit_predicted_optimum", "confirm_predicted_optimum") else 1,
            "decision_rule": ("adopt this setting as the new incumbent if the mean of replicates beats "
                              "the best observed response by more than the replicate noise sd; otherwise "
                              "refit the surrogate with the new runs and re-run acquisition"),
            "refit_trigger": "after the full batch is measured, append runs and rebuild",
        }

    # ---- predicted optimum + stopping
    optimum = None
    if scored and model.quality == "usable":
        cand = [e for e in scored if e.get("predicted_mean") is not None]
        if cand:
            o = (max if direction == "maximize" else min)(cand, key=lambda c: c["predicted_mean"])
            optimum = {"settings": o["settings"], "predicted_mean": o["predicted_mean"],
                       "predicted_sd": o["predicted_sd"],
                       "band": [round(o["predicted_mean"] - (o["predicted_sd"] or 0), 6),
                                round(o["predicted_mean"] + (o["predicted_sd"] or 0), 6)]}
    stopping = _stopping(state, mode, max_ei, optimum, noise_for_gates, resp_range, remaining, batch)

    decisions = _parameter_decisions(state, model, sens, used_runs, optimum, context, noise_for_gates, direction)
    verdicts = _candidate_verdicts(state, model, best_val, direction, batch, mode, noise_for_gates)

    batch_cost = sum((e["cost"] or 0) for e in batch)
    cost_estimate = {
        "spent_on_used_runs": round(spent, 6) if (budget["per_run"] is not None or budget["cost_model"]) else None,
        "batch_cost": round(batch_cost, 6) if batch else 0,
        "budget_total": budget["total"],
        "remaining_after_batch": round(remaining - batch_cost, 6) if remaining is not None else None,
        "per_run_basis": "cost_model" if budget["cost_model"] else ("per_run" if budget["per_run"] is not None else "unknown_no_cost_model_in_material"),
        "arithmetic": "spent %s + batch %s = %s of budget %s" % (
            round(spent, 6), round(batch_cost, 6), round(spent + batch_cost, 6), budget["total"]),
    }

    return {
        "mode": mode, "ledger": ledger, "used_runs": used_runs,
        "noise": {"replicate_pooled_sd": round(noise_sd, 6) if noise_sd is not None else None,
                  "replicate_groups": rep_groups,
                  "gate_noise_sd": round(noise_for_gates, 6) if noise_for_gates else None,
                  "gate_basis": "replicate_pooled" if noise_sd else "surrogate_loo"},
        "surrogate": model.report(), "sensitivity": sens, "interactions": inter,
        "incumbent_posterior": round(incumbent_val, 6) if incumbent_val is not None else None,
        "best_observed": ({"run_id": best_run["run_id"], "settings": best_run["settings"],
                           "response": best_run["response"], "source": best_run["source"]} if best_run else None),
        "predicted_optimum": optimum, "next_batch": batch,
        "parameter_decisions": decisions, "candidate_verdicts": verdicts,
        "stopping": stopping, "cost_estimate": cost_estimate, "conflict": conflict,
        "pool": {"feasible_candidates_scored": len(feas_pool), "max_expected_improvement": round(max_ei, 6)},
    }


def _refit_fixed(runs, params, ell, lam, noise_var=0.0):
    m = KernelRidge(params)
    m.X = [encode(r["settings"], params) for r in runs]
    m.y = [float(r["response"]) for r in runs]
    n = len(m.y)
    m.y_mean = sum(m.y) / n
    var = sum((v - m.y_mean) ** 2 for v in m.y) / max(1, n - 1)
    m.y_sd = math.sqrt(var) if var > 0 else 0.0
    from seqopt_kernel import _rbf, _invert
    K = [[_rbf(m.X[i], m.X[j], ell) for j in range(n)] for i in range(n)]
    A = [[K[i][j] + (lam if i == j else 0.0) for j in range(n)] for i in range(n)]
    m.Ainv = _invert(A)
    m.ell, m.lam = ell, lam
    if m.Ainv is None:
        m.quality = "unfit"
        return m
    yc = [v - m.y_mean for v in m.y]
    m.alpha = [sum(m.Ainv[i][j] * yc[j] for j in range(n)) for i in range(n)]
    loo = [m.alpha[i] / m.Ainv[i][i] for i in range(n)]
    m.loo_mse = sum(e * e for e in loo) / n
    m.loo_rmse = math.sqrt(m.loo_mse)
    m.quality = "usable"
    m.noise_var = noise_var
    return m


def _domain_center(params):
    out = {}
    for p in params:
        if p["kind"] == "categorical":
            allowed = [lv for lv in (p["levels"] or []) if lv not in (p["excluded_levels"] or [])]
            out[p["name"]] = allowed[0] if allowed else None
        else:
            out[p["name"]] = snap((p["min"] + p["max"]) / 2.0, p) if p["min"] is not None else None
    return out


def _maximin_subset(pool, params, k, used_runs, rng):
    if not pool:
        return []
    chosen = []
    existing = [encode(r["settings"], params) for r in used_runs]
    candidates = list(pool)
    rng.shuffle(candidates)
    while len(chosen) < k and candidates:
        best, best_d = None, -1
        for s in candidates[:400]:
            x = encode(s, params)
            refs = existing + [encode(c, params) for c in chosen]
            d = min((math.sqrt(sum((a - b) ** 2 for a, b in zip(x, r))) for r in refs), default=1.0)
            if d > best_d:
                best, best_d = s, d
        chosen.append(best)
        candidates.remove(best)
    return chosen


def _stopping(state, mode, max_ei, optimum, noise_sd, resp_range, remaining, batch):
    ei_threshold = None
    if noise_sd and resp_range:
        ei_threshold = max(0.25 * noise_sd, 0.005 * resp_range)
    crit = {
        "ei_stop_threshold": round(ei_threshold, 6) if ei_threshold else None,
        "max_expected_improvement_in_pool": round(max_ei, 6),
        "rule": "stop when max EI over the feasible pool falls below max(0.25*noise_sd, 0.005*response_range), "
                "or the remaining budget cannot fund the cheapest informative run; thresholds are fixed before the batch runs",
    }
    if mode == "constraint_conflict":
        decision, why = "stop_no_feasible_region", "feasible region is empty; optimization cannot proceed until a constraint is relaxed by the researcher"
    elif remaining is not None and remaining <= 0:
        decision, why = "stop_budget_exhausted", "remaining budget %s cannot fund another run" % remaining
    elif ei_threshold is not None and max_ei < ei_threshold and optimum is not None:
        decision, why = "stop_converged", "max EI %s is below the pre-set threshold %s; further runs are expected to move the response by less than noise" % (round(max_ei, 6), round(ei_threshold, 6))
    elif optimum is not None and optimum["predicted_sd"] and noise_sd and optimum["predicted_sd"] > 2 * noise_sd:
        decision, why = "continue_confirmation", "uncertainty at the predicted optimum (sd %s) exceeds twice the noise sd (%s); run the confirmation batch before adopting" % (optimum["predicted_sd"], round(noise_sd, 6))
    elif mode == "sequential_explore":
        decision, why = "continue_exploration", "surrogate is not yet usable; the coverage batch must land before exploitation is defensible"
    else:
        decision, why = "continue_exploitation", "max EI %s remains above the stop threshold; the next batch is expected to improve on the best observed run" % round(max_ei, 6)
    return {"decision": decision, "rationale": why, "criteria": crit,
            "batch_size_proposed": len(batch)}


def _parameter_decisions(state, model, sens, used_runs, optimum, context, noise_sd, direction):
    sens_map = {s["parameter"]: s for s in sens}
    decisions = []
    opt_settings = optimum["settings"] if optimum else context
    for p in state["params"]:
        name = p["name"]
        distinct = sorted(set(str(r["settings"].get(name)) for r in used_runs if r["settings"].get(name) not in (None, "")))
        evidence_runs = [r["run_id"] for r in used_runs if r["settings"].get(name) not in (None, "")]
        s = sens_map.get(name, {})
        share = s.get("importance_share") or 0.0
        base = {"parameter": name, "kind": p["kind"], "unit": p.get("unit", ""),
                "domain": ({"min": p["min"], "max": p["max"], "step": p.get("step"),
                            "range_stated": p.get("range_stated"), "hard_bounds": p.get("hard_bounds")}
                           if p["kind"] == "numeric" else
                           {"levels": p["levels"], "excluded_levels": p["excluded_levels"]}),
                "domain_basis": p["basis"], "domain_confidence": p["confidence"],
                "distinct_values_observed": len(distinct),
                "evidence_run_ids": evidence_runs[:12],
                "importance": s.get("importance"), "importance_share": share,
                "current_value": state["baseline"].get(name)}
        cat_has_evidence = False
        if p["kind"] == "categorical" and used_runs:
            allowed_lv = [lv for lv in (p["levels"] or []) if lv not in (p["excluded_levels"] or [])]
            seen_lv = set(str(r["settings"].get(name)) for r in used_runs)
            cat_has_evidence = bool(allowed_lv) and all(str(lv) in seen_lv for lv in allowed_lv) and len(used_runs) >= 4
        if (len(distinct) < 3 and not cat_has_evidence) or not used_runs:
            if p["kind"] == "categorical":
                levels = [lv for lv in (p["levels"] or []) if lv not in (p["excluded_levels"] or [])]
                base.update({"conclusion": "explore_levels_first",
                             "recommended_value": None, "tolerance_interval": None,
                             "exploration_levels": levels,
                             "rationale": "无证据，建议先做探索实验： fewer than 3 distinct values in usable runs, so no effect estimate is defensible; run every allowed level at the incumbent context",
                             "validation_levels": levels})
            else:
                lo, hi = p["min"], p["max"]
                levels = [snap(lo + f * (hi - lo), p) for f in (0.1, 0.3, 0.5, 0.7, 0.9)] if lo is not None else []
                base.update({"conclusion": "explore_levels_first",
                             "recommended_value": None, "tolerance_interval": None,
                             "exploration_levels": levels,
                             "rationale": "无证据，建议先做探索实验： fewer than 3 distinct values in usable runs; the five levels span the feasible domain at the incumbent context",
                             "validation_levels": levels})
            decisions.append(base)
            continue
        if p["kind"] == "categorical":
            level_stats = {}
            for lv in (p["levels"] or []):
                if lv in (p["excluded_levels"] or []):
                    level_stats[lv] = {"verdict": "excluded_by_negation_constraint"}
                    continue
                ys = [r["response"] for r in used_runs if str(r["settings"].get(name)) == str(lv)]
                level_stats[lv] = {"n_runs": len(ys),
                                   "mean_response": round(sum(ys) / len(ys), 6) if ys else None,
                                   "run_ids": [r["run_id"] for r in used_runs if str(r["settings"].get(name)) == str(lv)][:8]}
            allowed = [lv for lv in (p["levels"] or []) if lv not in (p["excluded_levels"] or [])]
            rec = opt_settings.get(name) if opt_settings.get(name) in allowed else None
            if rec is None and allowed:
                scored_lv = [(lv, level_stats[lv]["mean_response"]) for lv in allowed if level_stats[lv]["mean_response"] is not None]
                if scored_lv:
                    rec = (max if direction == "maximize" else min)(scored_lv, key=lambda x: x[1])[0]
            base.update({"conclusion": "fix_at_recommended" if rec else "explore_levels_first",
                         "recommended_value": rec, "tolerance_interval": None,
                         "level_evidence": level_stats,
                         "rationale": "level chosen by surrogate optimum context and observed level means; excluded levels stay excluded",
                         "validation_levels": allowed})
            decisions.append(base)
            continue
        # numeric with evidence: slice at optimum context
        rec = opt_settings.get(name)
        interval = None
        if model.quality == "usable" and rec is not None:
            band = max(noise_sd or 0.0, 0.5 * (model.loo_rmse or 0.0))
            ok_vals = []
            ctx = dict(opt_settings)
            mu_opt, _, _ = model.predict(ctx)
            for i in range(41):
                v = snap(p["min"] + i / 40.0 * (p["max"] - p["min"]), p)
                ctx[name] = v
                mu, _, _ = model.predict(ctx)
                if mu is None or mu_opt is None:
                    continue
                drop = (mu_opt - mu) if direction == "maximize" else (mu - mu_opt)
                if drop <= band:
                    ok_vals.append(v)
            if ok_vals:
                interval = [min(ok_vals), max(ok_vals)]
        if share < 0.05 and model.quality == "usable":
            concl = "fix_at_recommended"
            why = "importance share %.3f below 5%%: fixing at the recommended value loses less than the noise band across the whole domain sweep" % share
        elif interval is not None:
            concl = "tune_within_interval"
            why = "importance share %.3f; inside the tolerance interval the surrogate prediction stays within one noise band of the optimum (one-at-a-time slice; joint moves leave the band sooner)" % share
        else:
            concl = "hold_at_incumbent_collect_data"
            rec = context.get(name)
            why = "surrogate not usable for a defensible interval; hold at the best-observed value and let the coverage batch create the evidence"
        base.update({"conclusion": concl, "recommended_value": rec,
                     "tolerance_interval": interval, "rationale": why,
                     "validation_levels": _validation_levels(p, rec, interval)})
        decisions.append(base)
    return decisions


def _validation_levels(p, rec, interval):
    if rec is None:
        return []
    step = p.get("step") or ((p["max"] - p["min"]) / 20.0 if p["min"] is not None else 1.0)
    vals = sorted(set(snap(rec + k * step, p) for k in (-2, -1, 0, 1, 2)))
    return vals


def _candidate_verdicts(state, model, best_val, direction, batch, mode, noise_sd):
    verdicts = []
    batch_keys = set(tuple(str(e["settings"].get(p["name"])) for p in state["params"]) for e in batch)
    for c in state["candidates"]:
        settings = {}
        for p in state["params"]:
            v = c["settings"].get(p["name"])
            if v is None:
                # try alias keys in the candidate dict
                for k, vv in c["settings"].items():
                    if k.lower().replace(" ", "") == p["name"].lower().replace(" ", ""):
                        v = vv
                        break
            if p["kind"] == "numeric" and v is not None and not isinstance(v, (int, float)):
                try:
                    v = float(str(v).replace(",", ""))
                except ValueError:
                    pass
            settings[p["name"]] = v
        feas, viol = feasibility(settings, state)
        mu, sd, dist = model.predict(settings) if all(v not in (None, "") for v in settings.values()) else (None, None, None)
        entry = {"candidate_id": c["candidate_id"], "source": c["source"], "settings": settings,
                 "feasible": feas, "violations": viol, "cost": run_cost(settings, state),
                 "constraint_slacks": constraint_slacks(settings, state)}
        extrap = dist is not None and dist > 0.45
        if not feas:
            entry["verdict"] = "infeasible_reject" if mode != "constraint_conflict" else "infeasible_relaxation_decision"
            entry["rationale"] = "violates: " + "; ".join(v["detail"] for v in viol)
            entry["predicted_mean"] = None
        elif mu is None:
            entry["verdict"] = "feasible_needs_confirmation_run"
            entry["rationale"] = "feasible but the surrogate cannot score it (insufficient usable runs); include it as a measured run before adopting"
            entry["predicted_mean"] = None
        elif extrap:
            entry["verdict"] = "feasible_needs_confirmation_run"
            entry["rationale"] = "feasible but far from observed runs (normalized distance %s); prediction withheld, a confirmation run is the evidence" % round(dist, 6)
            entry["predicted_mean"] = None
            entry["min_distance_to_runs"] = round(dist, 6)
        else:
            entry["predicted_mean"] = round(mu, 6)
            entry["predicted_sd"] = round(sd, 6) if sd is not None else None
            gain = (mu - best_val) if (best_val is not None and direction == "maximize") else ((best_val - mu) if best_val is not None else None)
            entry["predicted_gain_vs_best_observed"] = round(gain, 6) if gain is not None else None
            key = tuple(str(settings.get(p["name"])) for p in state["params"])
            if key in batch_keys:
                entry["verdict"] = "adopt_in_next_batch"
                entry["rationale"] = "the acquisition batch already contains this setting"
            elif gain is not None and noise_sd and gain > noise_sd:
                entry["verdict"] = "adopt_in_next_batch"
                entry["rationale"] = "predicted gain %s exceeds the noise sd %s; queue it with the next batch" % (round(gain, 6), round(noise_sd, 6))
            else:
                entry["verdict"] = "feasible_dominated"
                entry["rationale"] = "feasible, but its predicted gain does not beat the batch picks beyond noise; keep as fallback if batch runs fail"
        verdicts.append(entry)
    return verdicts
