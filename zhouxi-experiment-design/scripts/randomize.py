"""Randomization engine: stratified permuted blocks + balance diagnostics.

Generates an actual allocation sequence (seeded, reproducible), then
verifies it: per-stratum arm counts, standardized mean differences
(SMD) of stratum proportions between arms, and the correlation
between run order and treatment (a time-trend leak check). Every
diagnostic returns a conclusion, never a bare number.
Stdlib only.
"""
import math
import random


def stratified_blocks(strata_sizes, arms, block_size=4, seed=20261209):
    """strata_sizes: {stratum: n_units}. Returns allocation rows."""
    rng = random.Random(seed)
    rows = []
    unit = 0
    for stratum, n in strata_sizes.items():
        seq = []
        while len(seq) < n:
            block = []
            per = max(block_size // len(arms), 1)
            for arm in arms:
                block += [arm] * per
            rng.shuffle(block)
            seq += block
        seq = seq[:n]
        for arm in seq:
            unit += 1
            rows.append({"unit_id": "U%03d" % unit, "stratum": stratum,
                         "arm": arm})
    # Randomized run order across all units (breaks time trends).
    order = list(range(len(rows)))
    rng.shuffle(order)
    for pos, idx in enumerate(order, start=1):
        rows[idx]["run_order"] = pos
    return rows


def balance_report(rows, arms):
    strata = sorted({r["stratum"] for r in rows})
    per_arm = {a: [r for r in rows if r["arm"] == a] for a in arms}
    diagnostics = []
    for s in strata:
        props = []
        for a in arms:
            n_a = len(per_arm[a])
            props.append(sum(1 for r in per_arm[a] if r["stratum"] == s) / n_a
                         if n_a else 0.0)
        if len(arms) == 2:
            p_pool = sum(props) / 2
            denom = math.sqrt(p_pool * (1 - p_pool)) or 1e-9
            smd = abs(props[0] - props[1]) / denom
        else:
            smd = max(props) - min(props)
        diagnostics.append({
            "stratum": s,
            "arm_proportions": [round(p, 3) for p in props],
            "smd": round(smd, 3),
            "conclusion": ("balanced (SMD %.3f <= 0.10)" % smd if smd <= 0.10
                           else "IMBALANCED (SMD %.3f > 0.10): keep stratum "
                                "as a covariate/block in analysis" % smd),
        })
    # Run-order leak: worst per-arm correlation with run order.
    xs = [r["run_order"] for r in rows]
    mx = sum(xs) / len(xs)
    corr = 0.0
    for arm in arms:
        ys = [1 if r["arm"] == arm else 0 for r in rows]
        my = sum(ys) / len(ys)
        num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
        den = math.sqrt(sum((x - mx) ** 2 for x in xs) *
                        sum((y - my) ** 2 for y in ys)) or 1e-9
        if abs(num / den) > abs(corr):
            corr = num / den
    return {
        "arm_counts": {a: len(per_arm[a]) for a in arms},
        "stratum_diagnostics": diagnostics,
        "run_order_correlation": round(corr, 3),
        "run_order_conclusion": (
            "run order is decoupled from treatment (|r|=%.3f <= 0.10), so a "
            "linear time drift cannot masquerade as a treatment effect"
            % abs(corr) if abs(corr) <= 0.10 else
            "run order correlates with treatment (r=%.3f): re-randomize or "
            "model run order as a covariate" % corr),
    }
