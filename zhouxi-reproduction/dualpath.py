"""Dual-path arithmetic verification for paper reproduction.

Every reported number is checked twice, independently:
  * forward path  -- recompute the quantity from the provided data / stated inputs;
  * inverse path  -- back-solve what the paper's own companion numbers imply
                     (a CI width implies an SE, a t statistic implies a p-value,
                      a percentage times n implies a count, rates imply an RR).
A claim can fail the forward path yet pass the inverse path (the paper is
self-consistent but the provided data differ), or fail the inverse path
(the paper contradicts itself regardless of any data).  A third, separate
test -- the scale-rescue scan -- asks whether a mismatch disappears under a
declared scale or unit hypothesis (percent vs proportion, per-100 vs
per-1000 person-years, mmHg vs kPa, ...).  Scale rescues are reported as
explanations, never silently applied.

Stdlib only.  Deterministic: no clocks, no randomness.
"""
import csv
import math

# --------------------------------------------------------------------------
# distributions (t CDF via regularized incomplete beta, normal via erf)
# --------------------------------------------------------------------------

def _betacf(a, b, x):
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < 1e-300:
        d = 1e-300
    d = 1.0 / d
    h = d
    for m in range(1, 300):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < 1e-300:
            d = 1e-300
        c = 1.0 + aa / c
        if abs(c) < 1e-300:
            c = 1e-300
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < 1e-300:
            d = 1e-300
        c = 1.0 + aa / c
        if abs(c) < 1e-300:
            c = 1e-300
        d = 1.0 / d
        de = d * c
        h *= de
        if abs(de - 1.0) < 3e-12:
            break
    return h


def betainc(a, b, x):
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    lbeta = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
    front = math.exp(lbeta + a * math.log(x) + b * math.log(1.0 - x))
    if x < (a + 1.0) / (a + b + 2.0):
        return front * _betacf(a, b, x) / a
    return 1.0 - front * _betacf(b, a, 1.0 - x) / b


def t_two_sided_p(t, df):
    if df <= 0:
        return None
    x = df / (df + t * t)
    return betainc(df / 2.0, 0.5, x)


def implied_abs_t(p, df):
    """Back-solve |t| from a two-sided p-value by bisection (inverse path)."""
    if p is None or p <= 0 or p >= 1 or df <= 0:
        return None
    lo, hi = 0.0, 100.0
    for _ in range(80):
        mid = (lo + hi) / 2.0
        if t_two_sided_p(mid, df) > p:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0


def norm_two_sided_p(z):
    return math.erfc(abs(z) / math.sqrt(2.0))


# --------------------------------------------------------------------------
# descriptive helpers
# --------------------------------------------------------------------------

def mean(xs):
    return sum(xs) / len(xs) if xs else None


def var(xs, population=False):
    n = len(xs)
    if n == 0 or (not population and n < 2):
        return None
    m = mean(xs)
    ss = sum((x - m) ** 2 for x in xs)
    return ss / n if population else ss / (n - 1)


def sd(xs, population=False):
    v = var(xs, population)
    return math.sqrt(v) if v is not None else None


def rounding_unit(reported_text):
    """One unit of the last printed decimal place ('12.9' -> 0.1)."""
    t = str(reported_text).strip().rstrip('%')
    if '.' in t:
        dec = len(t.split('.')[1].strip())
        return 10 ** (-dec)
    return 1.0


# --------------------------------------------------------------------------
# forward recomputation from a provided dataset
# --------------------------------------------------------------------------

def load_rows(path):
    with open(path, newline='', encoding='utf-8', errors='replace') as fh:
        return list(csv.DictReader(fh))


def _f(row, key):
    try:
        return float(row[key])
    except (KeyError, TypeError, ValueError):
        return None


def forward_from_table(rows, cols):
    """Recompute the standard two-arm quantities a paper typically reports.

    cols maps roles to column names: arm, event, baseline, followup,
    person_years.  Returns a dict of named quantities (None when a role is
    unavailable).  Both sample-SD and population-SD standard errors are
    returned so a candidate's SD convention can be fingerprinted.
    """
    out = {'n_rows': len(rows)}
    arm_c, ev_c = cols.get('arm'), cols.get('event')
    base_c, foll_c, py_c = cols.get('baseline'), cols.get('followup'), cols.get('person_years')
    if not arm_c:
        return out
    arms = {}
    for r in rows:
        a = r.get(arm_c)
        arms.setdefault(a, []).append(r)
    keys = sorted(arms.keys(), key=lambda k: str(k))
    out['arms'] = {str(k): len(v) for k, v in arms.items()}
    if len(keys) != 2:
        return out
    g0, g1 = arms[keys[0]], arms[keys[1]]  # control, intervention by sorted label
    if ev_c:
        e0 = sum(1 for r in g0 if _f(r, ev_c) == 1)
        e1 = sum(1 for r in g1 if _f(r, ev_c) == 1)
        n0, n1 = len(g0), len(g1)
        out.update(events_control=e0, events_intervention=e1,
                   n_control=n0, n_intervention=n1,
                   rate_control=e0 / n0, rate_intervention=e1 / n1)
        if e0 > 0:
            out['risk_ratio'] = (e1 / n1) / (e0 / n0)
        out['arr'] = e0 / n0 - e1 / n1
        if out['arr'] > 0:
            out['nnt_exact'] = 1.0 / out['arr']
            out['nnt_ceil'] = math.ceil(out['nnt_exact'])
            out['nnt_nearest'] = round(out['nnt_exact'])
        if py_c:
            py = sum(_f(r, py_c) or 0.0 for r in rows)
            if py > 0:
                out['incidence_per_1000py'] = (e0 + e1) / py * 1000.0
                out['incidence_per_100py'] = (e0 + e1) / py * 100.0
                out['person_years_total'] = py
    if base_c and foll_c:
        ch0 = [(_f(r, foll_c) - _f(r, base_c)) for r in g0
               if _f(r, foll_c) is not None and _f(r, base_c) is not None]
        ch1 = [(_f(r, foll_c) - _f(r, base_c)) for r in g1
               if _f(r, foll_c) is not None and _f(r, base_c) is not None]
        if ch0 and ch1:
            m0, m1 = mean(ch0), mean(ch1)
            diff = m1 - m0
            se_s = math.sqrt(var(ch0) / len(ch0) + var(ch1) / len(ch1))
            se_p = math.sqrt(var(ch0, True) / len(ch0) + var(ch1, True) / len(ch1))
            df = len(ch0) + len(ch1) - 2
            out.update(mean_change_control=m0, mean_change_intervention=m1,
                       sd_change_control=sd(ch0), sd_change_intervention=sd(ch1),
                       diff=diff, se_sample=se_s, se_population=se_p, df=df,
                       t_stat=diff / se_s if se_s else None)
            out['p_value'] = t_two_sided_p(out['t_stat'], df) if se_s else None
            out['ci95'] = [diff - 1.96 * se_s, diff + 1.96 * se_s]
            for thr in (130, 140):
                f1 = [_f(r, foll_c) for r in g1 if _f(r, foll_c) is not None]
                if f1:
                    out[f'controlled_pct_{thr}'] = 100.0 * sum(1 for v in f1 if v < thr) / len(f1)
    return out


# --------------------------------------------------------------------------
# inverse (back-solve) consistency checks on the paper's own numbers
# --------------------------------------------------------------------------

def inverse_checks(claims):
    """claims: list of dicts with kind/value fields. Returns check records."""
    checks = []
    by_kind = {}
    for c in claims:
        by_kind.setdefault(c['kind'], []).append(c)

    def rec(name, ok, detail, claim_ids):
        checks.append({'check': name, 'consistent': ok, 'detail': detail,
                       'claim_ids': claim_ids})

    # percentage x denominator must be a near-integer count
    for c in by_kind.get('rate_pct', []):
        num, den = c.get('count_num'), c.get('count_den')
        if num is not None and den:
            implied = c['value'] / 100.0 * den
            ok = abs(implied - num) <= 0.5 + 1e-9
            rec('pct_times_n_is_count', ok,
                f"{c['value']}% of {den} implies {implied:.2f} events; stated {num}",
                [c['id']])
    # CI width implies SE
    for ci in by_kind.get('ci95', []):
        lo, hi = ci['value']
        implied_se = (hi - lo) / (2 * 1.96)
        for se in by_kind.get('se', []):
            tol = max(0.5 * rounding_unit(se.get('reported_text', se['value'])), 0.02 * implied_se)
            ok = abs(se['value'] - implied_se) <= tol
            rec('ci_width_implies_se', ok,
                f"CI [{lo}, {hi}] implies SE={implied_se:.3f}; reported SE={se['value']}",
                [ci['id'], se['id']])
        # CI centre should equal the reported difference
        for d in by_kind.get('mean_diff', []):
            centre = (lo + hi) / 2.0
            tol = 0.5 * rounding_unit(d.get('reported_text', d['value'])) + 0.05
            ok = abs(centre - d['value']) <= tol
            rec('ci_centre_equals_diff', ok,
                f"CI centre {centre:.2f} vs reported difference {d['value']}",
                [ci['id'], d['id']])
    # t statistic implies p-value (and vice versa)
    for tc in by_kind.get('t_stat', []):
        for pc in by_kind.get('p_value', []):
            p_fwd = t_two_sided_p(tc['value'], tc.get('df'))
            t_inv = implied_abs_t(pc['value'], tc.get('df'))
            ok = (p_fwd is not None and abs(math.log10(max(p_fwd, 1e-300)) -
                  math.log10(max(pc['value'], 1e-300))) <= 0.5)
            rec('t_implies_p', bool(ok),
                f"t({tc.get('df')})={tc['value']} implies p={p_fwd:.3g}; reported "
                f"p={pc['value']} implies |t|={t_inv:.2f}" if t_inv else
                f"t implies p={p_fwd}; reported p={pc['value']}",
                [tc['id'], pc['id']])
    # rates imply RR and ARR (internal claims only: an external-cohort RR
    # must never be back-solved against internal rates)
    rates = {c.get('arm'): c for c in by_kind.get('rate_pct', [])
             if not c.get('external_cohort')}
    if 'control' in rates and 'intervention' in rates:
        rc, ri = rates['control']['value'], rates['intervention']['value']
        for rr in [c for c in by_kind.get('risk_ratio', []) if not c.get('external_cohort')]:
            implied = ri / rc if rc else None
            tol = max(0.5 * rounding_unit(rr.get('reported_text', rr['value'])), 0.01 * implied)
            rec('rates_imply_rr', abs(implied - rr['value']) <= tol,
                f"reported rates imply RR={implied:.3f}; reported RR={rr['value']}",
                [rates['control']['id'], rates['intervention']['id'], rr['id']])
        for ar in by_kind.get('arr_pp', []):
            implied = rc - ri
            tol = 0.5 * rounding_unit(ar.get('reported_text', ar['value'])) + 0.1
            rec('rates_imply_arr', abs(implied - ar['value']) <= tol,
                f"reported rates imply ARR={implied:.2f} pp; reported {ar['value']} pp",
                [rates['control']['id'], rates['intervention']['id'], ar['id']])
            for nn in by_kind.get('nnt', []):
                exact = 100.0 / ar['value'] if ar['value'] else None
                ok = exact is not None and nn['value'] in (math.ceil(exact), round(exact))
                rec('arr_implies_nnt', bool(ok),
                    f"ARR {ar['value']} pp implies NNT={exact:.2f} "
                    f"(ceil {math.ceil(exact) if exact else '-'}, nearest "
                    f"{round(exact) if exact else '-'}); reported {nn['value']}",
                    [ar['id'], nn['id']])
    return checks


# --------------------------------------------------------------------------
# scale-rescue scan
# --------------------------------------------------------------------------

SCALE_HYPOTHESES = [
    ('percent_vs_proportion', 100.0),
    ('proportion_vs_percent', 0.01),
    ('per100_vs_per1000', 10.0),
    ('per1000_vs_per100', 0.1),
    ('mmhg_to_kpa', 0.133322),
    ('kpa_to_mmhg', 7.50062),
    ('mgdl_glucose_to_mmol', 0.0555),
    ('mmol_glucose_to_mgdl', 18.016),
]


def scale_rescue(obtained, reported, tol):
    """Return the first scale hypothesis under which obtained matches reported."""
    if obtained is None or reported is None:
        return None
    for name, factor in SCALE_HYPOTHESES:
        if abs(obtained * factor - reported) <= tol:
            return {'hypothesis': name, 'factor': factor,
                    'rescaled': obtained * factor}
    # complement hypothesis for proportions/percents
    for cand, label in ((1.0 - obtained, 'complement_proportion'),
                        (100.0 - obtained, 'complement_percent')):
        if abs(cand - reported) <= tol:
            return {'hypothesis': label, 'factor': None, 'rescaled': cand}
    return None
