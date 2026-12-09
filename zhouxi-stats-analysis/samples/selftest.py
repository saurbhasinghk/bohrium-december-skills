#!/usr/bin/env python3
"""Runnable truth checks for robust_stats (zhouxi-stats-analysis).
Run: python3 samples/selftest.py  (from the skill root or anywhere)."""
import itertools, json, os, random, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))
import robust_stats as R

fails = []
def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (" — " + str(detail) if detail else ""))
    if not cond: fails.append(name)

# 1. permutation rank-sum vs exact enumeration (no ties, n=4+4)
a, b = [1.1, 2.3, 3.0, 4.2], [5.1, 6.0, 7.4, 8.9]
_, p = R.perm_p_two_group(a, b, seed=1, n_perm=20000)
pooled = sorted(a + b); rk = {v: i + 1 for i, v in enumerate(pooled)}
cnt = sum(1 for c in itertools.combinations(pooled, 4)
          if abs(sum(rk[v] for v in c) - 18) >= 8 - 1e-12)
exact = cnt / 70
check("perm MWU matches exact enumeration", abs(p - exact) < 0.01, "perm=%.4f exact=%.4f" % (p, exact))

# 2. TOST three-way verdicts
rng = random.Random(5)
x = [rng.gauss(10, 1) for _ in range(200)]; y = [rng.gauss(10.05, 1) for _ in range(200)]
r = R.analyze_two_group(x, y, ["A", "B"], 0.05, bound=0.4)
check("large-n tiny effect -> equivalence_supported", r["verdict"] == "equivalence_supported", r["verdict"])
x2 = [rng.gauss(10, 1) for _ in range(8)]; y2 = [rng.gauss(10.1, 1) for _ in range(8)]
r2 = R.analyze_two_group(x2, y2, ["A", "B"], 0.05, bound=0.4)
check("small-n tiny effect -> inconclusive", r2["verdict"] == "inconclusive_precision_limited", r2["verdict"])
x3 = [rng.gauss(10, 1) for _ in range(60)]; y3 = [rng.gauss(12, 1) for _ in range(60)]
r3 = R.analyze_two_group(x3, y3, ["A", "B"], 0.05, bound=0.4)
check("clear effect -> difference_supported", r3["verdict"] == "difference_supported", r3["verdict"])
check("HL CI excludes 0 for clear effect", r3["effect"]["ci95"][1] < 0 or r3["effect"]["ci95"][0] > 0, r3["effect"]["ci95"])

# 3. exact-token traps
check("NA-07 is text not missing", R.classify_cell("NA-07")[0] == "text")
check("Non-responder is text", R.classify_cell("Non-responder")[0] == "text")
check("NA is missing_token", R.classify_cell("NA")[0] == "missing_token")
check("<2.0 is censored", R.classify_cell("<2.0")[0] == "censored")
check("未检出 is censored", R.classify_cell("未检出")[0] == "censored")
check("-999 is missing_token", R.classify_cell("-999")[0] == "missing_token")
check("measured 0 stays numeric", R.classify_cell("0") == ("numeric", 0.0))

# 4. zero variance -> not_run with reason
r4 = R.analyze_two_group([1, 1, 1, 1], [1, 1, 1, 1], ["A", "B"], 0.05, 0.4)
check("zero variance -> not_run", r4["status"] == "not_run" and bool(r4.get("reason")), r4.get("reason"))

# 5. Welch t known values
t, df, pw = R.welch_t([2, 4, 4, 4, 5, 5, 7, 9], [1, 2, 3, 4])
check("Welch t recomputable", abs(t - 2.515) < 0.01 and abs(df - 9.341) < 0.05, "t=%.3f df=%.3f" % (t, df))

# 6. Holm/BH monotonic sanity
adj = R.holm_adjust([0.01, 0.04, 0.03])
check("Holm adjusts upward", all(a >= p0 for a, p0 in zip(adj, [0.01, 0.04, 0.03])) and adj[0] == 0.03, adj)

# 7. OLS recovers planted coefficients
rng = random.Random(9)
X, yv = [], []
for _ in range(300):
    x1, x2 = rng.uniform(0, 10), rng.uniform(0, 5)
    X.append([1.0, x1, x2]); yv.append(3 + 2 * x1 - 1.5 * x2 + rng.gauss(0, 0.5))
fit = R.ols(X, yv)
check("OLS beta1 CI covers 2", abs(fit["beta"][1] - 2) < 0.15, fit["beta"][1])
check("OLS beta2 covers -1.5", abs(fit["beta"][2] + 1.5) < 0.2, fit["beta"][2])
check("OLS R2 high", fit["r2"] > 0.95, round(fit["r2"], 4))

print("ALL PASS" if not fails else "FAILURES: %s" % fails)
sys.exit(1 if fails else 0)
