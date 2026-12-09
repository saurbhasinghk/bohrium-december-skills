"""Power engine: closed-form sample size + seeded Monte Carlo verification.

Two independent routes to the same number:
  1. Normal-approximation formula with an iterative t-correction.
  2. Monte Carlo simulation of the actual two-sample test (Welch t
     statistic compared against a normal critical value, seeded RNG).
If the two disagree by more than 0.05 in power, the caller flags it.
Also: two-proportion formula and a sensitivity grid.
Stdlib only.
"""
import math
import random
from statistics import NormalDist

ND = NormalDist()


def z(prob):
    return ND.inv_cdf(prob)


def n_two_sample(delta, sd, alpha=0.05, power=0.80):
    """Per-group n for a two-sided two-sample comparison of means."""
    if delta <= 0 or sd <= 0:
        return None
    za = z(1 - alpha / 2)
    zb = z(power)
    n = 2 * ((za + zb) * sd / delta) ** 2
    # Iterative t-correction: inflate using t critical values approximated
    # by the Cornish-Fisher style correction on the normal quantile.
    for _ in range(5):
        df = max(2 * math.ceil(n) - 2, 2)
        t_a = za + (za ** 3 + za) / (4 * df)
        t_b = zb + (zb ** 3 + zb) / (4 * df)
        n_new = 2 * ((t_a + t_b) * sd / delta) ** 2
        if abs(n_new - n) < 0.01:
            n = n_new
            break
        n = n_new
    return math.ceil(n)


def power_formula(n_per_group, delta, sd, alpha=0.05):
    if n_per_group < 2 or delta <= 0 or sd <= 0:
        return 0.0
    za = z(1 - alpha / 2)
    ncp = delta / (sd * math.sqrt(2.0 / n_per_group))
    return ND.cdf(ncp - za) + ND.cdf(-ncp - za)


def n_two_proportions(p1, p2, alpha=0.05, power=0.80):
    if p1 == p2 or not (0 < p1 < 1 and 0 < p2 < 1):
        return None
    pbar = (p1 + p2) / 2
    za = z(1 - alpha / 2)
    zb = z(power)
    num = (za * math.sqrt(2 * pbar * (1 - pbar)) +
           zb * math.sqrt(p1 * (1 - p1) + p2 * (1 - p2))) ** 2
    return math.ceil(num / (p1 - p2) ** 2)


def power_monte_carlo(n_per_group, delta, sd, alpha=0.05, sims=4000, seed=20261209):
    """Simulate the two-sample z/Welch test; return empirical power."""
    if n_per_group < 2:
        return 0.0
    rng = random.Random(seed)
    crit = z(1 - alpha / 2)
    hits = 0
    for _ in range(sims):
        a = [rng.gauss(0.0, sd) for _ in range(n_per_group)]
        b = [rng.gauss(delta, sd) for _ in range(n_per_group)]
        ma = sum(a) / n_per_group
        mb = sum(b) / n_per_group
        va = sum((x - ma) ** 2 for x in a) / (n_per_group - 1)
        vb = sum((x - mb) ** 2 for x in b) / (n_per_group - 1)
        se = math.sqrt(va / n_per_group + vb / n_per_group)
        if se > 0 and abs(mb - ma) / se > crit:
            hits += 1
    return hits / sims


def sensitivity_grid(delta, sd, planned_n, alpha=0.05, target_power=0.80):
    """Rows: effect scaled; columns: sd scaled. Each cell concludes."""
    rows = []
    for d_scale in (0.5, 0.75, 1.0, 1.5):
        for s_scale in (0.8, 1.0, 1.25):
            d = delta * d_scale
            s = sd * s_scale
            req = n_two_sample(d, s, alpha, target_power)
            pw = power_formula(planned_n, d, s, alpha)
            rows.append({
                "delta": round(d, 4), "sd": round(s, 4),
                "required_n_per_group": req,
                "power_at_planned_n": round(pw, 3),
                "conclusion": ("adequate" if pw >= target_power else
                               "underpowered: raise n to %s/group or accept "
                               "power %.2f" % (req, pw)),
            })
    return rows
