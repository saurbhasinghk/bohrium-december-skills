"""Design-of-experiments engine: factorial matrices, D-efficiency, aliasing.

Builds 2^k full factorials and 2^(k-p) fractional factorials from
generator strings (e.g. "D=ABC"), computes the D-efficiency of the
main-effects model matrix, and reports the design resolution and
alias chains for main effects. Compares against one-factor-at-a-time
(OFAT) on runs needed for the same effect precision.
Stdlib only; determinant by Gaussian elimination with partial pivoting.
"""
import itertools
import math


def det(matrix):
    n = len(matrix)
    a = [row[:] for row in matrix]
    d = 1.0
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(a[r][col]))
        if abs(a[piv][col]) < 1e-12:
            return 0.0
        if piv != col:
            a[col], a[piv] = a[piv], a[col]
            d = -d
        d *= a[col][col]
        for r in range(col + 1, n):
            f = a[r][col] / a[col][col]
            for c in range(col, n):
                a[r][c] -= f * a[col][c]
    return d


def full_factorial(k):
    return [list(row) for row in itertools.product([-1, 1], repeat=k)]


def fractional_factorial(k, generators):
    """generators: dict {factor_index: [base indices]} e.g. {3:[0,1,2]}."""
    base = [i for i in range(k) if i not in generators]
    rows = []
    for combo in itertools.product([-1, 1], repeat=len(base)):
        row = [0] * k
        for idx, val in zip(base, combo):
            row[idx] = val
        for g_idx, parents in generators.items():
            v = 1
            for p in parents:
                v *= row[p]
            row[g_idx] = v
        rows.append(row)
    return rows


def d_efficiency(rows):
    """D-efficiency (%) of the intercept+main-effects model."""
    x = [[1.0] + [float(v) for v in row] for row in rows]
    n = len(x)
    p = len(x[0])
    xtx = [[sum(x[r][i] * x[r][j] for r in range(n)) for j in range(p)]
           for i in range(p)]
    d = det(xtx)
    if d <= 0:
        return 0.0
    return round(100.0 * (d ** (1.0 / p)) / n, 2)


def alias_report(k, generators, names):
    """Main-effect alias chains induced by the defining relation."""
    if not generators:
        return {"resolution": "full (no aliasing of main effects)",
                "main_effect_aliases": {n: [] for n in names}}
    words = []
    for g_idx, parents in generators.items():
        word = set(parents) | {g_idx}
        words.append(word)
    # Defining relation closure under symmetric difference.
    closure = [set()]
    for w in words:
        closure += [c ^ w for c in list(closure)]
    min_len = min(len(c) for c in closure if c)
    aliases = {}
    for i, name in enumerate(names):
        chain = []
        for c in closure:
            if not c:
                continue
            aliased = {i} ^ c
            if aliased != {i}:
                chain.append("".join(names[j][0].upper() for j in sorted(aliased)))
        aliases[name] = sorted(set(chain))
    return {"resolution": min_len, "main_effect_aliases": aliases}


def ofat_comparison(k, replicates):
    """Runs for OFAT to estimate k main effects vs factorial."""
    ofat_runs = (k + 1) * replicates
    fact_runs = (2 ** k) * replicates
    return {
        "ofat_runs": ofat_runs,
        "factorial_runs": fact_runs,
        "conclusion": (
            "Factorial estimates all %d main effects plus interactions from "
            "%d runs; OFAT uses %d runs, cannot estimate any interaction, "
            "and each OFAT effect rests on only 2 of %d conditions, so its "
            "effect standard error is larger by a factor of about %.2f."
            % (k, fact_runs, ofat_runs, k + 1,
               math.sqrt(fact_runs / (2 * replicates)) if replicates else 0)),
    }
