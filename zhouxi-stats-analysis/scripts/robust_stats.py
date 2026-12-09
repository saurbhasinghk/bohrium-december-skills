#!/usr/bin/env python3
"""Robust-first statistical analysis engine (zhouxi-stats-analysis).

Route: estimation-first, distribution-free by default.
  Stage L (ledger)   : exact-token data accounting, no silent repair.
  Stage E (estimate) : descriptives + effect sizes with bootstrap CIs.
  Stage P (permute)  : seeded permutation p-values are the headline
                       inference; parametric tests are sensitivity rows.
  Stage V (verdict)  : three-way verdict per analysis
                       (difference_supported / equivalence_supported /
                       inconclusive_precision_limited / not_run) using
                       TOST equivalence against a declared meaningful
                       threshold, plus a leave-one-out fragility index.
  Stage A (assemble) : result.json with case_id + every output_contract
                       field, MISSING self-check, verify gate.

Stdlib only. Deterministic: every resampling path uses a recorded seed.
"""
import argparse, csv, hashlib, json, math, os, random, re, sqlite3, sys
from collections import Counter, defaultdict

SEED = 20261209
ALPHA_DEFAULT = 0.05
N_PERM = 20000
N_BOOT = 2000

MISSING_TOKENS = {"", "na", "n/a", "null", "none", "nan", "-", "--",
                  "未检测", "未测", "缺失", "无数据", "not measured",
                  "not detected", "nd", "-999", "-9999", "9999"}
CENSORED_RE = re.compile(r"^\s*[<≤]\s*([0-9]*\.?[0-9]+)\s*$")
CENSORED_TOKENS = {"未检出", "below limit", "below lod", "<lod", "≤lod"}

# ---------------------------------------------------------------- math core
def mean(xs): return sum(xs) / len(xs) if xs else float("nan")
def variance(xs, ddof=1):
    n = len(xs)
    if n <= ddof: return float("nan")
    m = mean(xs)
    return sum((x - m) ** 2 for x in xs) / (n - ddof)
def sd(xs): 
    v = variance(xs); return math.sqrt(v) if v == v else float("nan")
def quantile(sorted_xs, q):
    n = len(sorted_xs)
    if n == 0: return float("nan")
    if n == 1: return sorted_xs[0]
    pos = q * (n - 1); lo = int(math.floor(pos)); hi = min(lo + 1, n - 1)
    return sorted_xs[lo] + (sorted_xs[hi] - sorted_xs[lo]) * (pos - lo)
def median(xs): return quantile(sorted(xs), 0.5)
def skewness(xs):
    n = len(xs); m = mean(xs); s = sd(xs)
    if n < 3 or not s or s != s: return float("nan")
    return (n / ((n - 1) * (n - 2))) * sum(((x - m) / s) ** 3 for x in xs)
def kurtosis_excess(xs):
    n = len(xs); m = mean(xs); s = sd(xs)
    if n < 4 or not s or s != s: return float("nan")
    m4 = sum(((x - m) / s) ** 4 for x in xs)
    return ((n * (n + 1)) / ((n - 1) * (n - 2) * (n - 3))) * m4 - \
           (3 * (n - 1) ** 2) / ((n - 2) * (n - 3))
def jarque_bera(xs):
    n = len(xs); sk = skewness(xs); ku = kurtosis_excess(xs)
    if sk != sk or ku != ku: return (float("nan"), float("nan"))
    jb = n / 6.0 * (sk * sk + ku * ku / 4.0)
    return jb, math.exp(-jb / 2.0)  # chi2(2) survival

def _betacf(a, b, x):
    MAXIT, EPS, FPMIN = 200, 3e-14, 1e-300
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c = 1.0; d = 1.0 - qab * x / qap
    if abs(d) < FPMIN: d = FPMIN
    d = 1.0 / d; h = d
    for m in range(1, MAXIT + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < FPMIN: d = FPMIN
        c = 1.0 + aa / c
        if abs(c) < FPMIN: c = FPMIN
        d = 1.0 / d; h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < FPMIN: d = FPMIN
        c = 1.0 + aa / c
        if abs(c) < FPMIN: c = FPMIN
        d = 1.0 / d; de = d * c; h *= de
        if abs(de - 1.0) < EPS: break
    return h
def betainc(a, b, x):
    if x <= 0: return 0.0
    if x >= 1: return 1.0
    bt = math.exp(math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
                  + a * math.log(x) + b * math.log(1 - x))
    if x < (a + 1) / (a + b + 2): return bt * _betacf(a, b, x) / a
    return 1 - bt * _betacf(b, a, 1 - x) / b
def t_p_two_sided(t, df):
    if df <= 0 or t != t: return float("nan")
    x = df / (df + t * t)
    return betainc(df / 2.0, 0.5, x)
def f_p(f, d1, d2):
    if f != f or d1 <= 0 or d2 <= 0: return float("nan")
    return betainc(d2 / 2.0, d1 / 2.0, d2 / (d2 + d1 * f))
def norm_cdf(z): return 0.5 * (1 + math.erf(z / math.sqrt(2)))
def norm_ppf(p):
    if p <= 0: return -float("inf")
    if p >= 1: return float("inf")
    a = [-3.969683028665376e+01, 2.209460984245205e+02, -2.759285104469687e+02,
         1.383577518672690e+02, -3.066479806614716e+01, 2.506628277459239e+00]
    b = [-5.447609879822406e+01, 1.615858368580409e+02, -1.556989798598866e+02,
         6.680131188771972e+01, -1.328068155288572e+01]
    c = [-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e+00,
         -2.549732539343734e+00, 4.374664141464968e+00, 2.938163982698783e+00]
    d = [7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e+00,
         3.754408661907416e+00]
    plow, phigh = 0.02425, 1 - 0.02425
    if p < plow:
        q = math.sqrt(-2 * math.log(p))
        return (((((c[0]*q+c[1])*q+c[2])*q+c[3])*q+c[4])*q+c[5]) / \
               ((((d[0]*q+d[1])*q+d[2])*q+d[3])*q+1)
    if p > phigh:
        q = math.sqrt(-2 * math.log(1 - p))
        return -(((((c[0]*q+c[1])*q+c[2])*q+c[3])*q+c[4])*q+c[5]) / \
                ((((d[0]*q+d[1])*q+d[2])*q+d[3])*q+1)
    q = p - 0.5; r = q * q
    return (((((a[0]*r+a[1])*r+a[2])*r+a[3])*r+a[4])*r+a[5])*q / \
           (((((b[0]*r+b[1])*r+b[2])*r+b[3])*r+b[4])*r+1)
def t_ppf(p, df):
    lo, hi = -100.0, 100.0
    for _ in range(200):
        mid = (lo + hi) / 2
        cdf = 1 - t_p_two_sided(mid, df) / 2 if mid >= 0 else t_p_two_sided(mid, df) / 2
        if cdf < p: lo = mid
        else: hi = mid
    return (lo + hi) / 2
def chi2_p(x, df):
    if x != x or df <= 0: return float("nan")
    # regularized upper incomplete gamma via series/continued fraction
    a = df / 2.0; xx = x / 2.0
    if xx < a + 1:
        s = 1.0 / a; term = s
        for n in range(1, 500):
            term *= xx / (a + n); s += term
            if abs(term) < abs(s) * 1e-14: break
        return 1 - s * math.exp(-xx + a * math.log(xx) - math.lgamma(a)) if xx > 0 else 1.0
    tiny = 1e-300; b = xx + 1 - a; c = 1 / tiny; d = 1 / b; h = d
    for i in range(1, 500):
        an = -i * (i - a); b += 2; d = an * d + b
        if abs(d) < tiny: d = tiny
        c = b + an / c
        if abs(c) < tiny: c = tiny
        d = 1 / d; de = d * c; h *= de
        if abs(de - 1) < 1e-14: break
    return math.exp(-xx + a * math.log(xx) - math.lgamma(a)) * h

def ranks(xs):
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    r = [0.0] * len(xs); i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and xs[order[j + 1]] == xs[order[i]]: j += 1
        avg = (i + j) / 2.0 + 1
        for k in range(i, j + 1): r[order[k]] = avg
        i = j + 1
    return r
def tie_counts(xs):
    return [c for c in Counter(xs).values() if c > 1]

# ------------------------------------------------------------- resampling
def _adaptive_perm(n, base=N_PERM):
    return base if n <= 250 else (5000 if n <= 600 else 2000)
def perm_p_two_group(a, b, stat_fn=None, seed=SEED, n_perm=None):
    """Permutation p on the rank-sum (Mann-Whitney) statistic: ranks are
    computed once, labels permuted. O(n) per rep, exact under ties.
    Reps adapt to n (recorded in output) to bound runtime at scale."""
    if n_perm is None: n_perm = _adaptive_perm(len(a) + len(b))
    pooled = list(a) + list(b); n1 = len(a); n = len(pooled)
    r = ranks(pooled); obs = sum(r[:n1]); expect = n1 * (n + 1) / 2.0
    rng = random.Random(seed); cnt = 0
    dev = abs(obs - expect)
    for _ in range(n_perm):
        s = sum(rng.sample(r, n1))
        if abs(s - expect) >= dev - 1e-12: cnt += 1
    return obs, (cnt + 1) / (n_perm + 1)
def _kw_h_from_ranks(r, sizes, tie_corr):
    n = len(r); pos = 0; s = 0.0
    for sz in sizes:
        s += sum(r[pos:pos + sz]) ** 2 / sz; pos += sz
    h = 12 / (n * (n + 1)) * s - 3 * (n + 1)
    return h / tie_corr if tie_corr > 0 else h
def perm_p_k_group(groups, stat_fn=None, seed=SEED, n_perm=None):
    pooled = [x for g in groups for x in g]; sizes = [len(g) for g in groups]
    if n_perm is None: n_perm = _adaptive_perm(len(pooled))
    r = ranks(pooled); n = len(pooled)
    tc = tie_counts(pooled)
    tie_corr = 1 - sum(t ** 3 - t for t in tc) / (n ** 3 - n) if tc else 1.0
    obs = _kw_h_from_ranks(r, sizes, tie_corr)
    rng = random.Random(seed); cnt = 0; idx = list(range(n))
    for _ in range(n_perm):
        rng.shuffle(idx)
        pr = [r[i] for i in idx]
        if _kw_h_from_ranks(pr, sizes, tie_corr) >= obs - 1e-12: cnt += 1
    return obs, (cnt + 1) / (n_perm + 1)
def boot_ci(values_fn, samples, seed=SEED, n_boot=N_BOOT, level=0.95):
    """samples: tuple of lists resampled independently (stratified)."""
    rng = random.Random(seed); stats = []
    for _ in range(n_boot):
        rs = []
        for s in samples:
            rs.append([s[rng.randrange(len(s))] for _ in range(len(s))])
        v = values_fn(*rs)
        if v == v and abs(v) != float("inf"): stats.append(v)
    if len(stats) < 50: return (float("nan"), float("nan"), len(stats))
    stats.sort(); a = (1 - level) / 2
    return (quantile(stats, a), quantile(stats, 1 - a), len(stats))

# ------------------------------------------------------------- estimators
def hedges_g(a, b):
    n1, n2 = len(a), len(b)
    if n1 < 2 or n2 < 2: return float("nan")
    sp2 = ((n1 - 1) * variance(a) + (n2 - 1) * variance(b)) / (n1 + n2 - 2)
    if sp2 <= 0: return float("nan")
    d = (mean(a) - mean(b)) / math.sqrt(sp2)
    j = 1 - 3 / (4 * (n1 + n2) - 9)
    return j * d
def cliffs_delta(a, b):
    gt = lt = 0
    for x in a:
        for y in b:
            if x > y: gt += 1
            elif x < y: lt += 1
    return (gt - lt) / (len(a) * len(b)) if a and b else float("nan")
def hl_diff(a, b):
    diffs = sorted(x - y for x in a for y in b)
    return median(diffs)
def welch_t(a, b):
    n1, n2 = len(a), len(b); m1, m2 = mean(a), mean(b)
    v1, v2 = variance(a), variance(b)
    se2 = v1 / n1 + v2 / n2
    if se2 <= 0: return (float("nan"), float("nan"), float("nan"))
    t = (m1 - m2) / math.sqrt(se2)
    df = se2 ** 2 / ((v1 / n1) ** 2 / (n1 - 1) + (v2 / n2) ** 2 / (n2 - 1))
    return t, df, t_p_two_sided(t, df)
def anova_f(groups):
    k = len(groups); n = sum(len(g) for g in groups)
    gm = mean([x for g in groups for x in g])
    ssb = sum(len(g) * (mean(g) - gm) ** 2 for g in groups)
    ssw = sum(sum((x - mean(g)) ** 2 for x in g) for g in groups)
    if ssw <= 0 or n <= k: return (float("nan"), k - 1, n - k, float("nan"), (float("nan"), float("nan")))
    f = (ssb / (k - 1)) / (ssw / (n - k))
    eta2 = ssb / (ssb + ssw)
    omega2 = (ssb - (k - 1) * ssw / (n - k)) / (ssb + ssw + ssw / (n - k))
    return f, k - 1, n - k, f_p(f, k - 1, n - k), (eta2, omega2)
def kw_h(groups):
    pooled = [x for g in groups for x in g]; r = ranks(pooled); n = len(pooled)
    pos = 0; s = 0.0
    for g in groups:
        rg = r[pos:pos + len(g)]; pos += len(g)
        s += sum(rg) ** 2 / len(g)
    h = 12 / (n * (n + 1)) * s - 3 * (n + 1)
    tc = tie_counts(pooled)
    if tc:
        corr = 1 - sum(t ** 3 - t for t in tc) / (n ** 3 - n)
        if corr > 0: h /= corr
    k = len(groups)
    eps2 = h / (n - 1) if n > 1 else float("nan")
    return h, k - 1, chi2_p(h, k - 1), eps2
def pearson(xs, ys):
    n = len(xs); mx, my = mean(xs), mean(ys)
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    sxx = sum((x - mx) ** 2 for x in xs); syy = sum((y - my) ** 2 for y in ys)
    if sxx <= 0 or syy <= 0: return (float("nan"),) * 3
    r = sxy / math.sqrt(sxx * syy)
    if abs(r) >= 1: return r, n - 2, 0.0
    t = r * math.sqrt((n - 2) / (1 - r * r))
    return r, n - 2, t_p_two_sided(t, n - 2)
def fisher_z_ci(r, n, level=0.95):
    if n <= 3 or abs(r) >= 1: return (float("nan"), float("nan"))
    z = 0.5 * math.log((1 + r) / (1 - r)); se = 1 / math.sqrt(n - 3)
    zc = norm_ppf(1 - (1 - level) / 2)
    lo, hi = z - zc * se, z + zc * se
    return (math.tanh(lo), math.tanh(hi))
def chi2_table(table):
    rows = len(table); cols = len(table[0])
    rt = [sum(r) for r in table]; ct = [sum(table[i][j] for i in range(rows)) for j in range(cols)]
    n = sum(rt); chi = 0.0; min_exp = float("inf")
    for i in range(rows):
        for j in range(cols):
            e = rt[i] * ct[j] / n if n else 0
            min_exp = min(min_exp, e)
            if e > 0: chi += (table[i][j] - e) ** 2 / e
    df = (rows - 1) * (cols - 1)
    return chi, df, chi2_p(chi, df), min_exp, n
def fisher_exact_2x2(a, b, c, d):
    n = a + b + c + d; r1, c1 = a + b, a + c
    def prob(x):
        return math.exp(math.lgamma(r1 + 1) - math.lgamma(x + 1) - math.lgamma(r1 - x + 1)
                        + math.lgamma(n - r1 + 1) - math.lgamma(c1 - x + 1)
                        - math.lgamma(n - r1 - c1 + x + 1)
                        - (math.lgamma(n + 1) - math.lgamma(c1 + 1) - math.lgamma(n - c1 + 1)))
    p_obs = prob(a); p = 0.0
    for x in range(max(0, c1 - (n - r1)), min(r1, c1) + 1):
        if prob(x) <= p_obs + 1e-12: p += prob(x)
    return min(p, 1.0)
def wilson_ci(k, n, level=0.95):
    if n == 0: return (float("nan"), float("nan"))
    z = norm_ppf(1 - (1 - level) / 2); p = k / n
    den = 1 + z * z / n; ctr = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return (max(0.0, ctr - half), min(1.0, ctr + half))

# OLS via normal equations with HC3
def mat_solve(A, b):
    n = len(A); M = [row[:] + [b[i]] for i, row in enumerate(A)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(M[r][col]))
        if abs(M[piv][col]) < 1e-12: return None
        M[col], M[piv] = M[piv], M[col]
        pv = M[col][col]
        M[col] = [v / pv for v in M[col]]
        for r in range(n):
            if r != col and M[r][col] != 0:
                f = M[r][col]; M[r] = [v - f * w for v, w in zip(M[r], M[col])]
    return [M[i][n] for i in range(n)]
def mat_inv(A):
    n = len(A); cols = []
    for j in range(n):
        e = [1.0 if i == j else 0.0 for i in range(n)]
        s = mat_solve([row[:] for row in A], e)
        if s is None: return None
        cols.append(s)
    return [[cols[j][i] for j in range(n)] for i in range(n)]
def ols(X, y):
    n = len(y); p = len(X[0])
    XtX = [[sum(X[k][i] * X[k][j] for k in range(n)) for j in range(p)] for i in range(p)]
    Xty = [sum(X[k][i] * y[k] for k in range(n)) for i in range(p)]
    inv = mat_inv(XtX)
    if inv is None: return None
    beta = [sum(inv[i][j] * Xty[j] for j in range(p)) for i in range(p)]
    fitted = [sum(X[k][j] * beta[j] for j in range(p)) for k in range(n)]
    resid = [y[k] - fitted[k] for k in range(n)]
    df = n - p; sse = sum(r * r for r in resid)
    ybar = mean(y); sst = sum((v - ybar) ** 2 for v in y)
    r2 = 1 - sse / sst if sst > 0 else float("nan")
    sigma2 = sse / df if df > 0 else float("nan")
    # leverage + HC3 meat
    lev = []
    for k in range(n):
        h = sum(X[k][i] * inv[i][j] * X[k][j] for i in range(p) for j in range(p))
        lev.append(min(h, 0.999999))
    meat = [[0.0] * p for _ in range(p)]
    for k in range(n):
        w = (resid[k] / (1 - lev[k])) ** 2
        for i in range(p):
            for j in range(p): meat[i][j] += w * X[k][i] * X[k][j]
    hc3 = [[sum(inv[i][a] * meat[a][b] * inv[b][j] for a in range(p) for b in range(p))
            for j in range(p)] for i in range(p)]
    cooks = []
    for k in range(n):
        cooks.append((resid[k] ** 2 / (p * sigma2)) * (lev[k] / (1 - lev[k]) ** 2)
                     if sigma2 == sigma2 and sigma2 > 0 else float("nan"))
    return {"beta": beta, "fitted": fitted, "resid": resid, "df": df, "r2": r2,
            "adj_r2": 1 - (1 - r2) * (n - 1) / df if df > 0 else float("nan"),
            "sigma2": sigma2, "inv": inv, "hc3": hc3, "lev": lev, "cooks": cooks,
            "n": n, "p": p}

# ------------------------------------------------------------- data ledger
def classify_cell(raw):
    """Exact-token classification. Returns (kind, value)."""
    if raw is None: return ("missing_blank", None)
    if isinstance(raw, (int, float)):
        if isinstance(raw, float) and math.isnan(raw): return ("missing_blank", None)
        return ("numeric", float(raw))
    s = str(raw).strip()
    low = s.lower()
    if low in MISSING_TOKENS: return ("missing_token", None)
    if low in CENSORED_TOKENS: return ("censored", None)
    m = CENSORED_RE.match(s)
    if m: return ("censored", float(m.group(1)))
    try: return ("numeric", float(s.replace(",", "")))
    except ValueError: return ("text", s)

def load_table(input_dir):
    """Discover dataset: prefer SQLite largest table, else largest CSV/TSV."""
    files = []
    for root, _, names in os.walk(input_dir):
        for nm in names: files.append(os.path.join(root, nm))
    dbs = [f for f in files if f.lower().endswith((".db", ".sqlite", ".sqlite3"))]
    csvs = [f for f in files if f.lower().endswith((".csv", ".tsv"))]
    best = None
    for db in dbs:
        try:
            con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
            tabs = [r[0] for r in con.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")]
            for t in tabs:
                cnt = con.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
                if best is None or cnt > best[0]: best = (cnt, db, t)
            con.close()
        except Exception:
            continue
    if best:
        _, db, t = best
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        cur = con.execute(f'SELECT * FROM "{t}"')
        cols = [d[0] for d in cur.description]
        rows = [dict(zip(cols, r)) for r in cur.fetchall()]
        con.close()
        return rows, cols, {"source": os.path.basename(db), "table": t, "kind": "sqlite"}
    if csvs:
        path = max(csvs, key=os.path.getsize)
        delim = "\t" if path.lower().endswith(".tsv") else ","
        with open(path, encoding="utf-8-sig", newline="") as f:
            rdr = csv.DictReader(f, delimiter=delim)
            cols = list(rdr.fieldnames or [])
            rows = [dict(r) for r in rdr]
        return rows, cols, {"source": os.path.basename(path), "table": None, "kind": "csv"}
    return [], [], {"source": None, "table": None, "kind": "none"}

ID_HINTS = {"id", "subject_id", "patient_id", "record_id", "编号", "受试者编号", "序号"}
CLASS_HINTS = {"class", "label", "species", "类别", "种类", "品种", "group", "分组", "arm", "组别"}
OUTCOME_HINTS = {"strength", "强度", "outcome", "结局", "score", "得分", "result", "结果"}

def profile_columns(rows, cols):
    prof = {}
    for c in cols:
        kinds = Counter(); nums = []; texts = []
        miss_tokens = Counter()
        for r in rows:
            kind, val = classify_cell(r.get(c))
            kinds[kind] += 1
            if kind == "numeric": nums.append(val)
            elif kind == "text": texts.append(val)
            elif kind.startswith("missing"): miss_tokens[str(r.get(c)).strip()] += 1
        n = len(rows)
        distinct_num = len(set(nums)); distinct_txt = len(set(texts))
        low = c.lower()
        is_id_name = low in ID_HINTS or low.endswith("_id")
        sequential = bool(nums) and distinct_num == len(nums) == n and \
            all(v == int(v) for v in nums) and min(nums) >= 0 and \
            max(nums) - min(nums) == n - 1
        if is_id_name or sequential:
            role = "id"
        elif nums and len(nums) >= 0.8 * max(1, len(nums) + len(texts)):
            role = "numeric_discrete" if 3 <= distinct_num <= 12 else "numeric"
            if low in CLASS_HINTS: role = "categorical"
        elif texts:
            role = "categorical"
        elif nums:
            role = "numeric"
        else:
            role = "empty"
        prof[c] = {"role": role, "n_rows": n, "n_numeric": len(nums),
                   "n_text": len(texts), "n_missing": kinds.get("missing_token", 0) + kinds.get("missing_blank", 0),
                   "n_censored": kinds.get("censored", 0),
                   "missing_tokens": dict(miss_tokens),
                   "distinct_numeric": distinct_num, "distinct_text": distinct_txt,
                   "values_numeric": nums,
                   "values_text": texts}
    return prof

def numeric_values(rows, col, prof):
    out = []
    for r in rows:
        kind, val = classify_cell(r.get(col))
        if kind == "numeric": out.append(val)
    return out
def grouped_values(rows, value_col, group_col):
    groups = defaultdict(list); excluded = Counter()
    for r in rows:
        gkind, gval = classify_cell(r.get(group_col))
        vkind, vval = classify_cell(r.get(value_col))
        if gkind == "text": g = gval
        elif gkind == "numeric": g = ("%g" % gval)
        else: excluded["group_missing"] += 1; continue
        if vkind == "numeric": groups[g].append(vval)
        elif vkind == "censored": excluded["value_censored"] += 1
        else: excluded["value_missing"] += 1
    def gkey(g):
        try: return (0, float(g))
        except ValueError: return (1, g)
    return {g: groups[g] for g in sorted(groups, key=gkey)}, dict(excluded)
def paired_values(rows, col_a, col_b):
    xs, ys = [], []; excluded = Counter()
    for r in rows:
        ka, va = classify_cell(r.get(col_a)); kb, vb = classify_cell(r.get(col_b))
        if ka == "numeric" and kb == "numeric": xs.append(va); ys.append(vb)
        else: excluded["pair_incomplete"] += 1
    return xs, ys, dict(excluded)

# ------------------------------------------------------------- verdicts
def holm_adjust(pvals):
    m = len(pvals); order = sorted(range(m), key=lambda i: pvals[i])
    adj = [1.0] * m; running = 0.0
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (m - rank) * pvals[i])); adj[i] = running
    return adj
def bh_adjust(pvals):
    m = len(pvals); order = sorted(range(m), key=lambda i: pvals[i])
    adj = [1.0] * m; running = 1.0
    for rank in range(m - 1, -1, -1):
        i = order[rank]; running = min(running, pvals[i] * m / (rank + 1)); adj[i] = min(1.0, running)
    return adj
def tost_verdict(effect, ci_lo, ci_hi, bound, p_headline, alpha):
    """Three-way verdict. bound: meaningful-effect half-width (raw units)."""
    if effect != effect: return "not_run"
    if ci_lo >= -bound and ci_hi <= bound:
        return "equivalence_supported"
    if p_headline == p_headline and p_headline < alpha and (ci_lo > 0 or ci_hi < 0):
        return "difference_supported"
    return "inconclusive_precision_limited"
def fragility_two_group(a, b, alpha, seed=SEED):
    """Leave-one-out: fraction of single deletions flipping the permutation
    verdict at alpha (uses Welch t as fast LOO proxy, labelled as such)."""
    _, _, p0 = welch_t(a, b)
    if p0 != p0: return {"loo_flip_fraction": None, "note": "base test undefined"}
    base_sig = p0 < alpha; flips = 0; total = 0
    for i in range(len(a)):
        aa = a[:i] + a[i + 1:]
        if len(aa) >= 2:
            _, _, p = welch_t(aa, b); total += 1
            if (p < alpha) != base_sig: flips += 1
    for i in range(len(b)):
        bb = b[:i] + b[i + 1:]
        if len(bb) >= 2:
            _, _, p = welch_t(a, bb); total += 1
            if (p < alpha) != base_sig: flips += 1
    return {"loo_flip_fraction": (flips / total if total else None),
            "loo_flips": flips, "loo_total": total,
            "note": "Welch-t LOO proxy for the permutation headline"}
def mde_two_group(a, b, alpha=0.05, power=0.8):
    n1, n2 = len(a), len(b)
    if n1 < 2 or n2 < 2: return None
    sp = math.sqrt(((n1 - 1) * variance(a) + (n2 - 1) * variance(b)) / (n1 + n2 - 2))
    z = norm_ppf(1 - alpha / 2) + norm_ppf(power)
    d = z * math.sqrt(1 / n1 + 1 / n2)
    return {"mde_standardized_d": d, "mde_raw_units": d * sp,
            "note": "normal approximation, 80% power, two-sided"}

# ------------------------------------------------------------- analyses
def describe_numeric(vals):
    s = sorted(vals); n = len(s)
    if n == 0: return {"n": 0}
    q1, q3 = quantile(s, 0.25), quantile(s, 0.75); iqr = q3 - q1
    out = [x for x in s if x < q1 - 1.5 * iqr or x > q3 + 1.5 * iqr]
    jb, jbp = jarque_bera(vals)
    return {"n": n, "mean": mean(vals), "sd": sd(vals) if n > 1 else None,
            "median": quantile(s, 0.5), "q1": q1, "q3": q3,
            "min": s[0], "max": s[-1], "skewness": skewness(vals),
            "jarque_bera": jb, "jarque_bera_p": jbp,
            "iqr_outliers": out, "n_iqr_outliers": len(out),
            "zero_variance": (n > 1 and variance(vals) == 0)}

def analyze_two_group(a, b, labels, alpha, bound, seed=SEED):
    na, nb = len(a), len(b)
    base = {"kind": "two_group", "groups": labels, "n": [na, nb]}
    if na < 3 or nb < 3:
        base.update({"status": "not_run", "reason": "group n < 3",
                     "verdict": "not_run"}); return base
    if variance(a) == 0 and variance(b) == 0:
        base.update({"status": "not_run", "reason": "zero variance in both groups",
                     "verdict": "not_run"}); return base
    hl = hl_diff(a, b)
    _, p_perm = perm_p_two_group(a, b, seed=seed)
    if na * nb <= 40000:
        lo, hi, nb_used = boot_ci(lambda x, y: hl_diff(x, y), (a, b), seed=seed)
        ci_method = "bootstrap percentile CI for HL difference"
    else:
        lo, hi, nb_used = boot_ci(lambda x, y: median(x) - median(y), (a, b), seed=seed)
        ci_method = "bootstrap percentile CI for median difference (large-n guard; HL point estimate retained)"
    g = hedges_g(a, b); cd = cliffs_delta(a, b)
    glo, ghi, _ = boot_ci(lambda x, y: hedges_g(x, y), (a, b), seed=seed + 1)
    t, df, p_welch = welch_t(a, b)
    jb_a = jarque_bera(a); jb_b = jarque_bera(b)
    # Brown-Forsythe (median Levene) via ANOVA on |x - median|
    da = [abs(x - median(a)) for x in a]; db = [abs(x - median(b)) for x in b]
    bf = anova_f([da, db])
    # sensitivity trio: outlier-excluded (IQR rule per group)
    def drop_iqr(xs):
        s = sorted(xs); q1, q3 = quantile(s, 0.25), quantile(s, 0.75)
        iqr = q3 - q1
        return [x for x in xs if q1 - 1.5 * iqr <= x <= q3 + 1.5 * iqr]
    a2, b2 = drop_iqr(a), drop_iqr(b)
    sens = {}
    if len(a2) >= 3 and len(b2) >= 3:
        _, p2 = perm_p_two_group(a2, b2, seed=seed + 2)
        sens["outlier_excluded"] = {"hl_diff": hl_diff(a2, b2), "p_perm": p2,
                                    "n": [len(a2), len(b2)]}
    verdict = tost_verdict(hl, lo, hi, bound, p_perm, alpha)
    base.update({
        "status": "complete",
        "effect": {"name": "Hodges-Lehmann median difference (%s - %s)" % (labels[0], labels[1]),
                   "estimate": hl, "ci95": [lo, hi], "bootstrap_reps_used": nb_used},
        "standardized_effect": {"name": "Hedges g", "estimate": g, "ci95": [glo, ghi]},
        "cliffs_delta": cd,
        "headline_test": {"name": "permutation rank-sum test (seeded, tie-exact)",
                          "p": p_perm, "n_perm": _adaptive_perm(na + nb), "seed": seed,
                          "ci_method": ci_method},
        "sensitivity_parametric": {"name": "Welch t", "statistic": t, "df": df, "p": p_welch},
        "diagnostics": {"jarque_bera": {labels[0]: {"stat": jb_a[0], "p": jb_a[1]},
                                        labels[1]: {"stat": jb_b[0], "p": jb_b[1]}},
                        "brown_forsythe": {"F": bf[0], "df": [bf[1], bf[2]], "p": bf[3]}},
        "sensitivity": sens,
        "fragility": fragility_two_group(a, b, alpha),
        "mde": mde_two_group(a, b, alpha),
        "equivalence_bound_raw": bound,
        "verdict": verdict,
        "conclusion": verdict_text(verdict, hl, lo, hi, p_perm, bound)})
    return base

def verdict_text(verdict, eff, lo, hi, p, bound):
    if verdict == "difference_supported":
        return ("Effect %.4g (95%% CI %.4g to %.4g), permutation p=%.4g: a difference "
                "is supported at the declared alpha. Statistical detectability is not "
                "practical importance — compare the CI with the meaningful bound ±%.4g."
                % (eff, lo, hi, p, bound))
    if verdict == "equivalence_supported":
        return ("Effect %.4g (95%% CI %.4g to %.4g) lies entirely inside the meaningful "
                "bound ±%.4g: equivalence within that bound is supported (TOST logic). "
                "This is evidence of absence of a meaningful effect, within the bound."
                % (eff, lo, hi, bound))
    if verdict == "inconclusive_precision_limited":
        return ("Effect %.4g (95%% CI %.4g to %.4g), permutation p=%.4g: inconclusive. "
                "The CI neither excludes 0 nor fits inside ±%.4g — absence of evidence, "
                "not evidence of absence. The negative result is retained with its "
                "precision statement." % (eff, lo, hi, p, bound))
    return "Not run; see reason."

def analyze_k_group(groups, alpha, seed=SEED):
    labels = list(groups.keys()); gs = [groups[g] for g in labels]
    base = {"kind": "k_group", "groups": labels, "n": [len(g) for g in gs]}
    if any(len(g) < 3 for g in gs):
        base.update({"status": "not_run", "reason": "a group has n < 3", "verdict": "not_run"})
        return base
    h, df, p_kw, eps2 = kw_h(gs)
    _, p_perm = perm_p_k_group(gs, seed=seed)
    n_tot = sum(len(g) for g in gs)
    n_boot_k = N_BOOT if n_tot <= 300 else 600
    lo, hi, _ = boot_ci(lambda *gg: kw_h(list(gg))[3], tuple(gs), seed=seed + 1, n_boot=n_boot_k)
    f = anova_f(gs)
    pairwise = []
    for i in range(len(gs)):
        for j in range(i + 1, len(gs)):
            _, pp = perm_p_two_group(gs[i], gs[j], seed=seed + 3, n_perm=2000)
            pairwise.append({"pair": [labels[i], labels[j]],
                             "hl_diff": hl_diff(gs[i], gs[j]), "p_perm": pp})
    adj = holm_adjust([pw["p_perm"] for pw in pairwise]) if pairwise else []
    for pw, ap in zip(pairwise, adj): pw["p_holm"] = ap
    verdict = "difference_supported" if p_perm < alpha else "inconclusive_precision_limited"
    base.update({"status": "complete",
        "effect": {"name": "epsilon-squared (Kruskal-Wallis)", "estimate": eps2, "ci95": [lo, hi]},
        "headline_test": {"name": "permutation Kruskal-Wallis (seeded)", "statistic_H": h,
                          "df": df, "p": p_perm, "p_chi2_approx": p_kw, "n_perm": _adaptive_perm(n_tot), "seed": seed},
        "sensitivity_parametric": {"name": "one-way ANOVA", "F": f[0], "df": [f[1], f[2]],
                                   "p": f[3], "eta2": f[4][0], "omega2": f[4][1]},
        "pairwise": pairwise, "pairwise_family": "Holm within this omnibus family",
        "verdict": verdict,
        "conclusion": ("Omnibus permutation p=%.4g, epsilon-squared=%.4g (95%% CI %.4g to %.4g): %s. "
                       "Pairwise HL differences are Holm-adjusted within the family."
                       % (p_perm, eps2, lo, hi,
                          "group differences supported" if verdict == "difference_supported"
                          else "no omnibus difference detected; retained as a negative result with pairwise precision in the table"))})
    return base

def analyze_categorical(rows, row_col, col_col, alpha, seed=SEED):
    table_map = defaultdict(Counter); excluded = 0
    for r in rows:
        ka, va = classify_cell(r.get(row_col)); kb, vb = classify_cell(r.get(col_col))
        def lab(k, v):
            if k == "text": return v
            if k == "numeric": return "%g" % v
            return None
        la, lb = lab(ka, va), lab(kb, vb)
        if la is None or lb is None: excluded += 1; continue
        table_map[la][lb] += 1
    rlabels = sorted(table_map.keys())
    clabels = sorted({c for m in table_map.values() for c in m})
    table = [[table_map[r][c] for c in clabels] for r in rlabels]
    base = {"kind": "categorical", "row_var": row_col, "col_var": col_col,
            "row_labels": rlabels, "col_labels": clabels, "table": table,
            "n_excluded": excluded}
    if len(rlabels) < 2 or len(clabels) < 2:
        base.update({"status": "not_run", "reason": "fewer than 2 levels on an axis",
                     "verdict": "not_run"}); return base
    chi, df, p_chi, min_exp, n = chi2_table(table)
    k = min(len(rlabels) - 1, len(clabels) - 1)
    cramers_v = math.sqrt(chi / (n * k)) if n and k else float("nan")
    headline = {"name": "Pearson chi-square", "statistic": chi, "df": df, "p": p_chi}
    if len(rlabels) == 2 and len(clabels) == 2:
        a, b = table[0][0], table[0][1]; c, d = table[1][0], table[1][1]
        p_f = fisher_exact_2x2(a, b, c, d)
        if min_exp < 5:
            headline = {"name": "Fisher exact (min expected < 5)", "p": p_f,
                        "chi2_p_sensitivity": p_chi}
        or_ = (a * d) / (b * c) if b * c else float("inf")
        rd = a / (a + b) - c / (c + d) if (a + b) and (c + d) else float("nan")
        base["odds_ratio"] = or_; base["risk_difference"] = rd
        base["row_proportions"] = [
            {"label": rlabels[0], "k": a, "n": a + b, "p": a / (a + b), "wilson95": wilson_ci(a, a + b)},
            {"label": rlabels[1], "k": c, "n": c + d, "p": c / (c + d), "wilson95": wilson_ci(c, c + d)}]
    verdict = "difference_supported" if headline["p"] < alpha else "inconclusive_precision_limited"
    base.update({"status": "complete", "min_expected_count": min_exp,
        "effect": {"name": "Cramer's V", "estimate": cramers_v},
        "headline_test": headline, "verdict": verdict,
        "conclusion": ("Association %s x %s: Cramer's V=%.4g, %s p=%.4g (min expected %.3g). %s"
                       % (row_col, col_col, cramers_v, headline["name"], headline["p"], min_exp,
                          "Association supported." if verdict == "difference_supported"
                          else "No association detected; retained as a negative result."))})
    return base

def analyze_correlation(xs, ys, names, alpha, seed=SEED):
    base = {"kind": "correlation", "variables": names, "n": len(xs)}
    if len(xs) < 5:
        base.update({"status": "not_run", "reason": "n < 5 complete pairs", "verdict": "not_run"})
        return base
    r, df, p_r = pearson(xs, ys)
    rho, _, p_rho = pearson(ranks(xs), ranks(ys))
    lo, hi = fisher_z_ci(rho, len(xs))
    # permutation p for Spearman: ranks fixed, permute y-ranks; Pearson on
    # ranks reduces to a dot product because rank means/variances are fixed.
    rx = ranks(xs); ry = ranks(ys); n = len(xs)
    mx = mean(rx); my = mean(ry)
    cx = [v - mx for v in rx]
    denom = math.sqrt(sum(v * v for v in cx) * sum((v - my) ** 2 for v in ry))
    n_perm = N_PERM if n <= 250 else 2000
    rng = random.Random(seed); cnt = 0; idx = list(range(n))
    for _ in range(n_perm):
        rng.shuffle(idx)
        num = sum(cx[i] * (ry[idx[i]] - my) for i in range(n))
        rr = num / denom if denom > 0 else 0.0
        if abs(rr) >= abs(rho) - 1e-12: cnt += 1
    p_perm = (cnt + 1) / (n_perm + 1)
    verdict = "difference_supported" if p_perm < alpha else "inconclusive_precision_limited"
    base.update({"status": "complete",
        "effect": {"name": "Spearman rho", "estimate": rho, "ci95_fisher_z": [lo, hi]},
        "headline_test": {"name": "permutation Spearman (seeded)", "p": p_perm, "seed": seed},
        "sensitivity_parametric": {"name": "Pearson r", "estimate": r, "df": df, "p": p_r,
                                   "ci95_fisher_z": list(fisher_z_ci(r, len(xs)))},
        "verdict": verdict,
        "conclusion": ("Spearman rho=%.4g (95%% CI %.4g to %.4g), permutation p=%.4g: %s. "
                       "Pearson r=%.4g reported as sensitivity; association is not causation."
                       % (rho, lo, hi, p_perm,
                          "monotone association supported" if verdict == "difference_supported"
                          else "no monotone association detected; retained as a negative result", r))})
    return base

def analyze_regression(rows, outcome, predictors, alpha):
    X, y, used = [], [], 0
    for r in rows:
        vals = []
        ok = True
        ko, vo = classify_cell(r.get(outcome))
        if ko != "numeric": continue
        for p in predictors:
            kp, vp = classify_cell(r.get(p))
            if kp != "numeric": ok = False; break
            vals.append(vp)
        if ok:
            X.append([1.0] + vals); y.append(vo); used += 1
    base = {"kind": "regression", "outcome": outcome, "predictors": predictors, "n": used}
    if used < len(predictors) + 5:
        base.update({"status": "not_run", "reason": "insufficient complete cases",
                     "verdict": "not_run"}); return base
    fit = ols(X, y)
    if fit is None:
        base.update({"status": "not_run", "reason": "singular design matrix", "verdict": "not_run"})
        return base
    names = ["(intercept)"] + predictors
    coefs = []
    for j, nm in enumerate(names):
        se_hc3 = math.sqrt(max(fit["hc3"][j][j], 0))
        se_cl = math.sqrt(max(fit["sigma2"] * fit["inv"][j][j], 0))
        t_h = fit["beta"][j] / se_hc3 if se_hc3 > 0 else float("nan")
        tc = t_ppf(1 - alpha / 2, fit["df"])
        coefs.append({"term": nm, "estimate": fit["beta"][j],
                      "se_hc3": se_hc3, "se_classical": se_cl,
                      "ci95_hc3": [fit["beta"][j] - tc * se_hc3, fit["beta"][j] + tc * se_hc3],
                      "t_hc3": t_h, "p_hc3": t_p_two_sided(t_h, fit["df"])})
    jb, jbp = jarque_bera(fit["resid"])
    # Breusch-Pagan style screen: corr(|resid|, fitted)
    bp_r, _, bp_p = pearson([abs(r) for r in fit["resid"]], fit["fitted"])
    cook_thresh = 4 / fit["n"]
    influential = [i for i, c in enumerate(fit["cooks"]) if c == c and c > cook_thresh]
    sens = {}
    if influential and fit["n"] - len(influential) > fit["p"] + 5:
        keep = [i for i in range(fit["n"]) if i not in set(influential)]
        fit2 = ols([X[i] for i in keep], [y[i] for i in keep])
        if fit2:
            sens["influence_excluded"] = {"n_excluded": len(influential),
                "r2": fit2["r2"],
                "beta": {names[j]: fit2["beta"][j] for j in range(len(names))}}
    # overall F test for the model verdict
    p_all = fit["p"]; n_all = fit["n"]
    if fit["r2"] == fit["r2"] and fit["r2"] < 1 and p_all > 1:
        f_all = (fit["r2"] / (p_all - 1)) / ((1 - fit["r2"]) / fit["df"])
        p_all_p = f_p(f_all, p_all - 1, fit["df"])
    else:
        f_all, p_all_p = float("nan"), float("nan")
    reg_verdict = "difference_supported" if (p_all_p == p_all_p and p_all_p < alpha) \
        else "inconclusive_precision_limited"
    base.update({"status": "complete", "coefficients": coefs,
        "r2": fit["r2"], "adj_r2": fit["adj_r2"], "df_residual": fit["df"],
        "overall_F": {"F": f_all, "df": [p_all - 1, fit["df"]], "p": p_all_p},
        "headline_inference": "HC3 robust standard errors",
        "diagnostics": {"residual_jarque_bera": {"stat": jb, "p": jbp},
                        "heteroscedasticity_screen": {"abs_resid_fitted_r": bp_r, "p": bp_p},
                        "cooks_distance_threshold": cook_thresh,
                        "n_influential": len(influential)},
        "sensitivity": sens,
        "verdict": reg_verdict,
        "conclusion": ("OLS %s ~ %s: R2=%.4g (adj %.4g), n=%d. HC3 inference headlines; "
                       "residual JB p=%.4g; %d influential point(s) by Cook's D > 4/n with a "
                       "sensitivity refit reported, none silently dropped. Coefficients are "
                       "associations conditional on the model, not causal effects unless the "
                       "design licenses them." % (outcome, " + ".join(predictors), fit["r2"],
                       fit["adj_r2"], fit["n"], jbp, len(influential)))})
    return base

# ------------------------------------------------------------- plan + run
def read_case(case_path):
    with open(case_path, encoding="utf-8") as f: return json.load(f)
def read_task(task_path):
    if task_path and os.path.exists(task_path):
        with open(task_path, encoding="utf-8", errors="replace") as f: return f.read()
    return ""
def parse_alpha(task_text):
    m = re.search(r"(?:alpha|α|显著性水平)\s*[=＝:：]?\s*(0\.\d+)", task_text, re.I)
    if m:
        v = float(m.group(1))
        if 0 < v < 1: return v, "task-stated"
    return ALPHA_DEFAULT, "default two-sided 0.05"

def build_plan(rows, cols, prof, task_text, overrides):
    alpha, alpha_src = parse_alpha(task_text)
    if "alpha" in overrides: alpha, alpha_src = float(overrides["alpha"]), "agent override"
    numerics = [c for c in cols if prof[c]["role"] in ("numeric", "numeric_discrete")]
    cats = [c for c in cols if prof[c]["role"] == "categorical"]
    discretes = [c for c in cols if prof[c]["role"] == "numeric_discrete"]
    group_var = overrides.get("group_var")
    if not group_var:
        class_like = [c for c in cats if c.lower() in CLASS_HINTS]
        group_var = (class_like or cats or discretes or [None])[0]
    outcome = overrides.get("outcome")
    if not outcome:
        named = [c for c in numerics if any(h in c.lower() for h in OUTCOME_HINTS)]
        outcome = (named or [c for c in numerics if c != group_var] or [None])[0]
    bound_std = float(overrides.get("meaningful_effect_std", 0.2))
    plan = {"alpha": alpha, "alpha_source": alpha_src, "group_var": group_var,
            "outcome": outcome, "meaningful_effect_std": bound_std,
            "meaningful_effect_source": ("agent override" if "meaningful_effect_std" in overrides
                else "convention: 0.2 pooled SD (small-effect bound); override in agent_plan.json"),
            "causal_claims_allowed": bool(overrides.get("causal_claims_allowed", False)),
            "seed": SEED, "n_perm": N_PERM, "n_boot": N_BOOT}
    return plan

def run_analyses(rows, cols, prof, plan):
    alpha = plan["alpha"]; analyses = []; descriptives = {}
    for c in cols:
        p = prof[c]
        if p["role"] in ("numeric", "numeric_discrete"):
            d = describe_numeric(p["values_numeric"])
            d.update({"n_missing": p["n_missing"], "n_censored": p["n_censored"],
                      "missing_tokens": p["missing_tokens"]})
            descriptives[c] = d
        elif p["role"] == "categorical":
            cnt = Counter(p["values_text"]); n = sum(cnt.values())
            descriptives[c] = {"n": n, "levels": [
                {"level": lv, "count": k, "base": n, "proportion": k / n if n else None,
                 "wilson95": wilson_ci(k, n)} for lv, k in sorted(cnt.items())],
                "n_missing": p["n_missing"]}
    group_var = plan["group_var"]
    numerics = [c for c in cols if prof[c]["role"] in ("numeric", "numeric_discrete")]
    cats = [c for c in cols if prof[c]["role"] == "categorical"]
    # group comparisons: outcome first (core), then every other numeric (core screen)
    if group_var:
        ordered = ([plan["outcome"]] if plan["outcome"] in numerics else []) + \
                  [c for c in numerics if c != plan["outcome"] and c != group_var]
        for var in ordered:
            groups, excluded = grouped_values(rows, var, group_var)
            labels = list(groups.keys())
            if len(labels) < 2:
                analyses.append({"id": "%s_by_%s" % (var, group_var), "kind": "group",
                                 "status": "not_run", "reason": "fewer than 2 groups observed",
                                 "verdict": "not_run", "excluded": excluded})
                continue
            pooled = [x for g in groups.values() for x in g]
            bound = plan["meaningful_effect_std"] * (sd(pooled) if len(pooled) > 1 else 1.0)
            if len(labels) == 2:
                a = analyze_two_group(groups[labels[0]], groups[labels[1]], labels, alpha, bound)
            else:
                a = analyze_k_group(groups, alpha)
            a["id"] = "%s_by_%s" % (var, group_var); a["variable"] = var
            a["group_var"] = group_var; a["excluded"] = excluded
            a["tier"] = "core" if var == plan["outcome"] else "core_screen"
            a["family"] = "group_screen"
            analyses.append(a)
        # categorical x group
        for var in cats:
            if var == group_var: continue
            a = analyze_categorical(rows, var, group_var, alpha)
            a["id"] = "%s_by_%s" % (var, group_var); a["tier"] = "core_screen"
            a["family"] = "categorical_screen"
            analyses.append(a)
    # correlations: all numeric pairs (exploratory screen, BH)
    corr_ids = []
    for i in range(len(numerics)):
        for j in range(i + 1, len(numerics)):
            xs, ys, excluded = paired_values(rows, numerics[i], numerics[j])
            a = analyze_correlation(xs, ys, [numerics[i], numerics[j]], alpha)
            a["id"] = "corr_%s_%s" % (numerics[i], numerics[j])
            a["tier"] = "exploratory"; a["family"] = "correlation_screen"
            a["excluded"] = excluded
            analyses.append(a); corr_ids.append(a["id"])
    # regression when a continuous outcome + >=2 numeric predictors exist
    if plan["outcome"] and len(numerics) >= 3:
        preds = [c for c in numerics if c != plan["outcome"]]
        a = analyze_regression(rows, plan["outcome"], preds, alpha)
        a["id"] = "regression_%s" % plan["outcome"]; a["tier"] = "core"
        a["family"] = "regression"
        analyses.append(a)
    # multiplicity within families
    for fam, method in (("group_screen", "holm"), ("categorical_screen", "holm"),
                        ("correlation_screen", "bh")):
        members = [a for a in analyses if a.get("family") == fam and a.get("status") == "complete"]
        if not members: continue
        ps = [a["headline_test"]["p"] for a in members]
        adj = holm_adjust(ps) if method == "holm" else bh_adjust(ps)
        for a, ap in zip(members, adj):
            a["p_adjusted"] = ap; a["adjustment"] = {"method": method, "family": fam,
                                                     "family_size": len(members)}
            if a.get("verdict") == "difference_supported" and ap >= alpha:
                a["verdict_after_adjustment"] = "inconclusive_precision_limited"
                a["conclusion"] += (" After %s adjustment within %s (adjusted p=%.4g) the "
                                    "difference is no longer supported at alpha; both values "
                                    "are reported." % (method, fam, ap))
            else:
                a["verdict_after_adjustment"] = a.get("verdict")
    return analyses, descriptives

def data_ledger(rows, cols, prof, source_info):
    id_col = next((c for c in cols if prof[c]["role"] == "id"), None)
    dup = {"id_column": id_col, "duplicate_ids": [], "n_duplicate_rows": 0}
    if id_col:
        cnt = Counter(str(r.get(id_col)).strip() for r in rows)
        dup["duplicate_ids"] = sorted([k for k, v in cnt.items() if v > 1])
        dup["n_duplicate_rows"] = sum(v - 1 for v in cnt.values() if v > 1)
        dup["policy"] = "flagged and retained; no dedupe without a stated survivor rule"
    fields = {}
    for c in cols:
        p = prof[c]
        fields[c] = {"role": p["role"], "n_rows": p["n_rows"], "n_numeric": p["n_numeric"],
                     "n_missing": p["n_missing"], "missing_tokens": p["missing_tokens"],
                     "n_censored": p["n_censored"], "unit": "unstated in dictionary (as stored)"}
    return {"source": source_info, "n_rows": len(rows), "n_columns": len(cols),
            "fields": fields, "duplicates": dup,
            "missing_policy": "exact-token classification; missing excluded per analysis with n reconciliation; never imputed, never read as 0; censored (<x / 未检出) counted separately",
            "outlier_policy": "IQR-flagged, retained in headline; outlier-excluded sensitivity reported"}

# ------------------------------------------------------------- figures
def svg_box_strip(groups, title):
    labels = list(groups.keys()); W, H = 720, 380
    allv = [x for g in groups.values() for x in g]
    if not allv: return None
    lo, hi = min(allv), max(allv); pad = (hi - lo) * 0.08 or 1
    lo -= pad; hi += pad
    def Y(v): return 40 + (hi - v) / (hi - lo) * (H - 110)
    parts = ['<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d">' % (W, H),
             '<rect width="100%%" height="100%%" fill="white"/>',
             '<text x="16" y="24" font-size="15" font-family="sans-serif">%s</text>' % title]
    slot = (W - 80) / max(len(labels), 1)
    for i, lab in enumerate(labels):
        vals = sorted(groups[lab]); cx = 60 + slot * i + slot / 2
        q1, med, q3 = quantile(vals, .25), quantile(vals, .5), quantile(vals, .75)
        bw = min(slot * 0.45, 90)
        parts.append('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" fill="#cfe3f7" stroke="#33608c"/>'
                     % (cx - bw / 2, Y(q3), bw, max(Y(q1) - Y(q3), 1)))
        parts.append('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="#b03030" stroke-width="2"/>'
                     % (cx - bw / 2, Y(med), cx + bw / 2, Y(med)))
        for k, v in enumerate(vals):
            jitter = ((k * 37) % 41 - 20) * bw / 60.0
            parts.append('<circle cx="%.1f" cy="%.1f" r="2.4" fill="#33608c" fill-opacity="0.55"/>'
                         % (cx + jitter, Y(v)))
        parts.append('<text x="%.1f" y="%d" font-size="12" text-anchor="middle" font-family="sans-serif">%s (n=%d)</text>'
                     % (cx, H - 34, lab, len(vals)))
    parts.append('<text x="16" y="%d" font-size="11" font-family="sans-serif">box=IQR, red=median, dots=observations; exclusions in analysis record</text>' % (H - 12))
    parts.append('</svg>')
    return "\n".join(parts)

# ------------------------------------------------------------- contract fill
FIELD_MAP = [
    (("case_id",), "case_id"),
    (("status", "状态"), "status"),
    (("analyses", "analysis", "分析", "检验"), "analyses"),
    (("effect", "效应"), "effect_sizes"),
    (("interpret", "结论", "解读", "conclusion"), "interpretations"),
    (("descriptive", "描述"), "descriptives"),
    (("figure", "chart", "图", "图表"), "figures"),
    (("table", "表"), "results_table"),
    (("quality", "质量", "清洗", "clean"), "data_quality"),
    (("method", "方法", "assumption", "假设"), "methods"),
    (("uncertain", "不确定"), "uncertainties"),
    (("reproduc", "复现", "version", "版本"), "reproducibility"),
    (("sample", "样本"), "sample_sizes"),
    (("recommend", "建议"), "recommendations"),
    (("source", "来源", "evidence", "证据"), "sources"),
]
def fill_contract(case, payload):
    contract = case.get("output_contract") or ["case_id", "status"]
    if isinstance(contract, dict): contract = list(contract.keys())
    result = {}; unfilled = []
    for field in contract:
        if field == "case_id":
            result[field] = case.get("case_id"); continue
        low = str(field).lower(); filled = False
        for keys, src in FIELD_MAP:
            if any(k in low for k in keys) and src in payload:
                result[field] = payload[src]; filled = True; break
        if not filled:
            result[field] = None; unfilled.append(field)
    result["case_id"] = case.get("case_id")
    if "status" not in result: result["status"] = payload.get("status")
    result["unfilled_contract_fields"] = unfilled
    return result, unfilled

def build_payload(case, plan, analyses, descriptives, ledger, figures, task_text):
    complete_core = [a for a in analyses if a.get("tier") in ("core", "core_screen")]
    core_ok = all(a.get("status") == "complete" for a in complete_core) and bool(complete_core)
    payload = {
        "status": "complete" if core_ok else "partial",
        "analyses": analyses,
        "effect_sizes": [{"id": a["id"], "effect": a.get("effect"),
                          "standardized_effect": a.get("standardized_effect"),
                          "cliffs_delta": a.get("cliffs_delta"),
                          "verdict": a.get("verdict_after_adjustment", a.get("verdict"))}
                         for a in analyses],
        "interpretations": [{"id": a["id"], "conclusion": a.get("conclusion"),
                             "verdict": a.get("verdict_after_adjustment", a.get("verdict")),
                             "status": a.get("status")} for a in analyses],
        "descriptives": descriptives,
        "figures": figures,
        "results_table": [{"id": a["id"], "kind": a.get("kind"), "status": a.get("status"),
                           "effect": (a.get("effect") or {}).get("estimate"),
                           "p": (a.get("headline_test") or {}).get("p"),
                           "p_adjusted": a.get("p_adjusted"),
                           "verdict": a.get("verdict_after_adjustment", a.get("verdict"))}
                          for a in analyses],
        "data_quality": ledger,
        "methods": {"route": "robust-first: permutation headline inference, bootstrap effect CIs, "
                             "parametric tests as sensitivity, TOST three-way verdicts, LOO fragility",
                    "plan": plan,
                    "test_selection": "pre-declared: distribution-free headline for every group/correlation "
                                      "analysis; Welch t / ANOVA / Pearson reported as sensitivity rows; "
                                      "Fisher exact headlines sparse 2x2 tables; OLS headlines HC3",
                    "multiplicity": "Holm within group/categorical families; BH within correlation screen; "
                                    "both raw and adjusted p reported with family size",
                    "chart_choice": "box+strip per group comparison (shows distribution + every observation); "
                                    "no bar-of-means for associations"},
        "uncertainties": [
            "sampling variability (quantified by CIs and permutation p)",
            "independence of rows cannot be verified from the table alone",
            "meaningful-effect bound source: " + plan["meaningful_effect_source"],
            "units as stored; dictionary-stated units override via agent_plan.json",
            "bootstrap CIs are percentile intervals (2000 reps, fixed seed)"],
        "reproducibility": {"seed": SEED, "n_perm": N_PERM, "n_boot": N_BOOT,
                            "engine": "scripts/robust_stats.py (stdlib only)",
                            "python": sys.version.split()[0],
                            "input_sha256": ledger.get("input_sha256"),
                            "rerun": "python3 /skills/weekly-skill/scripts/robust_stats.py run-case --case /input/case.json --task /input/task.md --input-dir /input --out /app/output --work /app/work"},
        "sample_sizes": {a["id"]: a.get("n") for a in analyses},
        "recommendations": [
            "Read verdicts as three-way: difference / equivalence within the declared bound / inconclusive-precision-limited.",
            "Negative results are retained with CIs; do not drop them from reports.",
            "Confirm the meaningful-effect bound and units with the domain owner before publication."],
        "sources": {"dataset": ledger["source"], "task_chars": len(task_text),
                    "note": "every number recomputable from delivered ledger + script + seed"},
    }
    return payload

def write_json(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1, default=str)
def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""): h.update(chunk)
    return h.hexdigest()

def provisional_result(case, out_dir, reason):
    payload = {"status": "partial", "analyses": [], "effect_sizes": [],
               "interpretations": [], "descriptives": {}, "figures": [],
               "results_table": [], "data_quality": {"note": reason},
               "methods": {"note": "provisional artifact written before analysis"},
               "uncertainties": [reason], "reproducibility": {"seed": SEED},
               "sample_sizes": {}, "recommendations": [], "sources": {}}
    result, unfilled = fill_contract(case, payload)
    result["status"] = "partial"
    result["partial_reason"] = reason
    result["artifacts"] = ["result.json"]
    os.makedirs(out_dir, exist_ok=True)
    write_json(os.path.join(out_dir, "result.json"), result)
    return result

def do_init(case_path, task_path, input_dir, out_dir, work_dir):
    os.makedirs(out_dir, exist_ok=True); os.makedirs(work_dir, exist_ok=True)
    case = read_case(case_path)
    provisional_result(case, out_dir, "init: contract-complete provisional artifact; analysis pending")
    flat_path = os.path.join(work_dir, "agent_plan.json")
    if not os.path.exists(flat_path):
        write_json(flat_path, {"alpha": ALPHA_DEFAULT, "group_var": "", "outcome": "",
                               "meaningful_effect_std": 0.2, "causal_claims_allowed": False,
                               "_note": "THE one flat file the agent may edit. Empty group_var/outcome = auto-detect. meaningful_effect_std is the TOST bound in pooled-SD units."})
    print("INIT OK provisional result.json written; flat agent file: %s" % flat_path)

def do_run(case_path, task_path, input_dir, out_dir, work_dir):
    os.makedirs(out_dir, exist_ok=True); os.makedirs(work_dir, exist_ok=True)
    case = read_case(case_path); task_text = read_task(task_path)
    # Guard: a mis-pointed input dir must not destroy a good deliverable.
    # Discover the dataset BEFORE writing any provisional result; if none
    # is found and a prior result with real analyses exists, keep it.
    rows, cols, source_info = load_table(input_dir)
    if not rows:
        prior_path = os.path.join(out_dir, "result.json")
        prior_analyses = 0
        if os.path.isfile(prior_path):
            try:
                prior_analyses = len(json.load(open(prior_path, encoding="utf-8")).get("analyses") or [])
            except Exception:
                prior_analyses = 0
        if prior_analyses > 0:
            print("MISSING dataset: no CSV/TSV/SQLite table discovered under %s; "
                  "prior result with %d analyses kept. Re-run with the correct "
                  "--input-dir." % (input_dir, prior_analyses))
            return 1
        provisional_result(case, out_dir, "no dataset found under input dir; partial deliverable")
        print("MISSING dataset: no CSV/TSV/SQLite table discovered")
        return 1
    provisional_result(case, out_dir, "run-case started; full analysis in progress")
    flat_path = os.path.join(work_dir, "agent_plan.json")
    overrides = {}
    if os.path.exists(flat_path):
        try:
            raw = json.load(open(flat_path, encoding="utf-8"))
            overrides = {k: v for k, v in raw.items() if not k.startswith("_") and v not in ("", None)}
        except Exception as e:
            print("WARN agent_plan.json unreadable (%s); using auto plan" % e)
    src_path = os.path.join(input_dir, source_info["source"]) if source_info.get("source") else None
    prof = profile_columns(rows, cols)
    plan = build_plan(rows, cols, prof, task_text, overrides)
    write_json(os.path.join(work_dir, "plan_used.json"), plan)
    ledger = data_ledger(rows, cols, prof, source_info)
    if src_path and os.path.exists(src_path): ledger["input_sha256"] = sha256_file(src_path)
    analyses, descriptives = run_analyses(rows, cols, prof, plan)
    # figures for group analyses
    figures = []
    if plan["group_var"]:
        for a in analyses:
            if a.get("kind") in ("two_group", "k_group") and a.get("status") == "complete":
                groups, _ = grouped_values(rows, a["variable"], plan["group_var"])
                svg = svg_box_strip(groups, "%s by %s" % (a["variable"], plan["group_var"]))
                if svg:
                    fn = "fig_%s.svg" % a["id"]
                    with open(os.path.join(out_dir, fn), "w", encoding="utf-8") as f: f.write(svg)
                    figures.append({"file": fn, "kind": "box+strip", "analysis": a["id"],
                                    "n": a.get("n"), "excluded": a.get("excluded")})
    payload = build_payload(case, plan, analyses, descriptives, ledger, figures, task_text)
    result, unfilled = fill_contract(case, payload)
    result["status"] = payload["status"] if not unfilled else "partial"
    if unfilled: result["partial_reason"] = "unfilled contract fields: %s" % ", ".join(unfilled)
    artifacts = ["result.json", "results.md", "analysis_log.json", "field_dictionary.json"] + \
                [f["file"] for f in figures]
    result["artifacts"] = artifacts
    write_json(os.path.join(out_dir, "result.json"), result)
    write_json(os.path.join(out_dir, "analysis_log.json"),
               {"plan": plan, "ledger": ledger, "analyses": analyses, "descriptives": descriptives})
    write_json(os.path.join(out_dir, "field_dictionary.json"),
               {c: {k: v for k, v in prof[c].items() if not k.startswith("values_")} for c in cols})
    # results.md
    lines = ["# Statistical analysis — robust-first report", "",
             "case_id: `%s`  status: **%s**" % (case.get("case_id"), result["status"]), "",
             "## Verdicts (negative results retained)", ""]
    for a in analyses:
        lines.append("- **%s** [%s] verdict=%s — %s" % (
            a["id"], a.get("status"), a.get("verdict_after_adjustment", a.get("verdict")),
            a.get("conclusion") or a.get("reason", "")))
    lines += ["", "## Data ledger", "",
              "rows=%d columns=%d source=%s" % (ledger["n_rows"], ledger["n_columns"], source_info),
              "Missing policy: %s" % ledger["missing_policy"],
              "Outlier policy: %s" % ledger["outlier_policy"],
              "Duplicates: %s" % json.dumps(ledger["duplicates"], ensure_ascii=False), "",
              "## Methods", "", payload["methods"]["route"],
              "Test selection: %s" % payload["methods"]["test_selection"],
              "Multiplicity: %s" % payload["methods"]["multiplicity"], "",
              "## Uncertainty", ""] + ["- %s" % u for u in payload["uncertainties"]] + \
             ["", "## Reproducibility", "",
              "seed=%d n_perm=%d n_boot=%d input_sha256=%s" % (SEED, N_PERM, N_BOOT, ledger.get("input_sha256"))]
    with open(os.path.join(out_dir, "results.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return do_build(case_path, out_dir, work_dir, quiet=False)

def do_build(case_path, out_dir, work_dir, quiet=False):
    case = read_case(case_path)
    result_path = os.path.join(out_dir, "result.json")
    missing = []
    if not os.path.exists(result_path):
        missing.append("result.json absent")
        provisional_result(case, out_dir, "build: result.json was absent; provisional written")
    result = json.load(open(result_path, encoding="utf-8"))
    contract = case.get("output_contract") or []
    if isinstance(contract, dict): contract = list(contract.keys())
    for field in contract:
        if field not in result: missing.append("contract field absent: %s" % field)
        elif result[field] is None and field not in (result.get("unfilled_contract_fields") or []):
            missing.append("contract field null but not declared unfilled: %s" % field)
    if result.get("case_id") != case.get("case_id"):
        missing.append("case_id mismatch: %r != %r" % (result.get("case_id"), case.get("case_id")))
    for art in result.get("artifacts") or []:
        if not os.path.exists(os.path.join(out_dir, art)):
            missing.append("artifact absent: %s" % art)
    for m in missing: print("MISSING %s" % m)
    if not missing: print("BUILD OK contract fields=%d unfilled=%d status=%s" % (
        len(contract), len(result.get("unfilled_contract_fields") or []), result.get("status")))
    return 0 if not missing else 1

def do_verify(case_path, out_dir):
    case = read_case(case_path)
    result = json.load(open(os.path.join(out_dir, "result.json"), encoding="utf-8"))
    problems = []
    if result.get("case_id") != case.get("case_id"): problems.append("case_id mismatch")
    contract = case.get("output_contract") or []
    if isinstance(contract, dict): contract = list(contract.keys())
    for f in contract:
        if f not in result: problems.append("missing contract field %s" % f)
    analyses = result.get("analyses") or []
    for a in analyses:
        if a.get("status") == "complete" and not a.get("conclusion"):
            problems.append("analysis %s complete without conclusion" % a.get("id"))
        if a.get("status") == "not_run" and not a.get("reason"):
            problems.append("analysis %s not_run without reason" % a.get("id"))
        if a.get("verdict") not in ("difference_supported", "equivalence_supported",
                                    "inconclusive_precision_limited", "not_run", None):
            problems.append("analysis %s has non-closed verdict %r" % (a.get("id"), a.get("verdict")))
    log_path = os.path.join(out_dir, "analysis_log.json")
    if os.path.exists(log_path):
        log = json.load(open(log_path, encoding="utf-8"))
        led = log.get("ledger", {})
        for c, f in (led.get("fields") or {}).items():
            total = f["n_numeric"] + f["n_missing"] + f["n_censored"]
            # text cells are not in these three buckets for categorical fields
            if f["role"] in ("numeric", "numeric_discrete") and total != f["n_rows"]:
                problems.append("ledger reconciliation fails for %s: %d != %d" % (c, total, f["n_rows"]))
    for p in problems: print("VERIFY FAIL %s" % p)
    if not problems:
        print("VERIFY PASS contract fields=%d analyses=%d status=%s" % (
            len(contract), len(analyses), result.get("status")))
    return 0 if not problems else 1

def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd")
    for name in ("init", "run-case", "build", "verify"):
        s = sub.add_parser(name)
        s.add_argument("--case", required=True)
        s.add_argument("--task", default="")
        s.add_argument("--input-dir", default="/input")
        s.add_argument("--out", default="/app/output")
        s.add_argument("--work", default="/app/work")
    args = ap.parse_args()
    if args.cmd == "init":
        do_init(args.case, args.task, args.input_dir, args.out, args.work); return 0
    if args.cmd == "run-case":
        rc = do_run(args.case, args.task, args.input_dir, args.out, args.work)
        vrc = do_verify(args.case, args.out)
        return rc or vrc
    if args.cmd == "build":
        return do_build(args.case, args.out, args.work)
    if args.cmd == "verify":
        return do_verify(args.case, args.out)
    ap.print_help(); return 2

if __name__ == "__main__":
    sys.exit(main())
