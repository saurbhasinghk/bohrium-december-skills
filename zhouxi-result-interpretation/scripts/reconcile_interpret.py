#!/usr/bin/env python3
"""reconcile_interpret.py — zhouxi result-interpretation skill driver.

Method (nonparametric-first reconciliation pipeline, stdlib only):
  1. RECONCILE  every reported statistic is recomputed from raw rows and
     judged MATCH / MISMATCH under a rounding-aware tolerance.
  2. EFFECTS    Hodges-Lehmann shift + Cliff's delta + Mann-Whitney
     permutation p (exact enumeration when feasible, else seeded Monte
     Carlo) + seeded bootstrap CI; Welch t / Hedges g as cross-check.
  3. INFLUENCE  leave-one-out diagnostics: a point is anomalous when
     Grubbs / Dixon Q / MAD modified-z fire, and *influential* when
     removing it flips the permutation verdict or moves the shift >25%.
     Every flagged point gets a keep/exclude conclusion + sensitivity.
  4. NEGATIVES  non-significant comparisons go through TOST equivalence
     against a stated SESOI: "evidence of no meaningful effect" is
     separated from "inconclusive (underpowered)" with a required-n.
  5. DESIGN GATE claim strength is capped by design facts (randomized?
     concurrent control? replication? blinding?); causal wording in
     agent claims is linted against the cap and downgraded in output.

Subcommands:
  auto   --case --task --input-dir --out --work   provisional full set
  build  --case --task --input-dir --out --work --notes <flat agent file>
  verify --out --case
Exit codes: 0 whenever result.json is written; 1 only on verify FAIL;
2 when the output directory is unwritable. A wrong --input-dir never
overwrites an existing complete result for a different case_id.
"""
import argparse, csv, hashlib, io, itertools, json, math, os, random, re, sys
from collections import defaultdict

VERSION = "zhouxi-1.0"
SEED = 20261209
CAUSAL_WORDS = ["导致", "引起", "造成", "证明了", "证明", "证实", "使得", "促使",
                "cause", "caused", "causes", "prove", "proves", "proven",
                "demonstrates that", "drives", "leads to", "results in"]
ASSOC_REWRITE = "与…相关/伴随（关联性表述）"

# ------------------------------------------------------------- statistics
def mean(v): return sum(v) / len(v) if v else None
def median(v):
    s = sorted(v); n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2
def sd(v):
    if len(v) < 2: return 0.0
    m = mean(v); return math.sqrt(sum((x - m) ** 2 for x in v) / (len(v) - 1))
def quantile(v, q):
    s = sorted(v); n = len(s)
    if n == 1: return s[0]
    pos = q * (n - 1); lo = int(math.floor(pos)); hi = min(lo + 1, n - 1)
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)
def mad(v):
    m = median(v); return median([abs(x - m) for x in v])
def trimmed_mean(v, p=0.2):
    s = sorted(v); k = int(len(s) * p)
    core = s[k:len(s) - k] if len(s) - 2 * k > 0 else s
    return mean(core)

def betainc_reg(x, a, b):
    """Regularized incomplete beta via continued fraction (Numerical Recipes)."""
    if x <= 0: return 0.0
    if x >= 1: return 1.0
    lbeta = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
    front = math.exp(lbeta + a * math.log(x) + b * math.log(1 - x))
    def cf(a, b, x):
        qab, qap, qam = a + b, a + 1, a - 1
        c = 1.0; d = 1 - qab * x / qap
        if abs(d) < 1e-30: d = 1e-30
        d = 1 / d; h = d
        for m in range(1, 200):
            m2 = 2 * m
            aa = m * (b - m) * x / ((qam + m2) * (a + m2))
            d = 1 + aa * d;  d = 1e-30 if abs(d) < 1e-30 else d
            c = 1 + aa / c;  c = 1e-30 if abs(c) < 1e-30 else c
            d = 1 / d; h *= d * c
            aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
            d = 1 + aa * d;  d = 1e-30 if abs(d) < 1e-30 else d
            c = 1 + aa / c;  c = 1e-30 if abs(c) < 1e-30 else c
            d = 1 / d; delta = d * c; h *= delta
            if abs(delta - 1) < 3e-12: break
        return h
    if x < (a + 1) / (a + b + 2):
        return front * cf(a, b, x) / a
    return 1 - front * cf(b, a, 1 - x) / b

def t_p_two_sided(t, df):
    if df <= 0: return None
    x = df / (df + t * t)
    return betainc_reg(x, df / 2, 0.5)

def t_crit_975(df):
    # bisection on t_p_two_sided
    lo, hi = 0.0, 100.0
    for _ in range(60):
        mid = (lo + hi) / 2
        if t_p_two_sided(mid, df) > 0.05: lo = mid
        else: hi = mid
    return (lo + hi) / 2

def ranks_with_ties(vals):
    order = sorted(range(len(vals)), key=lambda i: vals[i])
    r = [0.0] * len(vals); i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and vals[order[j + 1]] == vals[order[i]]: j += 1
        avg = (i + j) / 2 + 1
        for k in range(i, j + 1): r[order[k]] = avg
        i = j + 1
    return r

def mann_whitney(a, b):
    """U statistic + two-sided permutation p (exact if combos<=200k)."""
    na, nb = len(a), len(b)
    pooled = list(a) + list(b)
    r = ranks_with_ties(pooled)
    u_obs = sum(r[:na]) - na * (na + 1) / 2
    u_min = min(u_obs, na * nb - u_obs)
    total = math.comb(na + nb, na)
    def u_of(idx):
        return sum(r[i] for i in idx) - na * (na + 1) / 2
    if total <= 200000:
        cnt = 0
        for idx in itertools.combinations(range(na + nb), na):
            u = u_of(idx)
            if min(u, na * nb - u) <= u_min + 1e-9: cnt += 1
        return u_obs, cnt / total, f"exact permutation ({total} combos)"
    rng = random.Random(SEED)
    reps, cnt = 20000, 0
    idx_all = list(range(na + nb))
    for _ in range(reps):
        rng.shuffle(idx_all)
        u = u_of(idx_all[:na])
        if min(u, na * nb - u) <= u_min + 1e-9: cnt += 1
    return u_obs, (cnt + 1) / (reps + 1), f"Monte Carlo permutation ({reps} reps, seed {SEED})"

def hodges_lehmann(a, b):
    diffs = sorted(x - y for x in a for y in b)
    return median(diffs)

def cliffs_delta(a, b):
    gt = sum(1 for x in a for y in b if x > y)
    lt = sum(1 for x in a for y in b if x < y)
    return (gt - lt) / (len(a) * len(b))

def bootstrap_hl_ci(a, b, reps=4000):
    rng = random.Random(SEED + 7)
    stats = []
    for _ in range(reps):
        sa = [rng.choice(a) for _ in a]; sb = [rng.choice(b) for _ in b]
        stats.append(hodges_lehmann(sa, sb))
    stats.sort()
    return stats[int(0.025 * reps)], stats[int(0.975 * reps) - 1]

def welch(a, b):
    na, nb = len(a), len(b)
    ma, mb, va, vb = mean(a), mean(b), sd(a) ** 2, sd(b) ** 2
    se = math.sqrt(va / na + vb / nb)
    if se == 0: return ma - mb, None, None, None
    t = (ma - mb) / se
    df = (va / na + vb / nb) ** 2 / ((va / na) ** 2 / (na - 1) + (vb / nb) ** 2 / (nb - 1))
    p = t_p_two_sided(abs(t), df)
    tc = t_crit_975(df)
    return ma - mb, p, (ma - mb - tc * se, ma - mb + tc * se), df

def hedges_g(a, b):
    na, nb = len(a), len(b)
    sp = math.sqrt(((na - 1) * sd(a) ** 2 + (nb - 1) * sd(b) ** 2) / (na + nb - 2))
    if sp == 0: return 0.0
    d = (mean(a) - mean(b)) / sp
    j = 1 - 3 / (4 * (na + nb) - 9)
    return d * j

def grubbs(v):
    n = len(v)
    if n < 4: return None
    m, s = mean(v), sd(v)
    if s == 0: return None
    i = max(range(n), key=lambda k: abs(v[k] - m))
    g = abs(v[i] - m) / s
    tc = t_crit_975(n - 2)  # approx: alpha/(2n) via Bonferroni-ish use
    # Grubbs critical (two-sided, alpha=0.05) approximation
    t_b = None
    lo, hi = 0.0, 100.0
    target = 0.05 / (2 * n)
    for _ in range(60):
        mid = (lo + hi) / 2
        if t_p_two_sided(mid, n - 2) / 2 > target: lo = mid
        else: hi = mid
    t_b = (lo + hi) / 2
    gcrit = (n - 1) / math.sqrt(n) * math.sqrt(t_b ** 2 / (n - 2 + t_b ** 2))
    return {"index": i, "G": round(g, 4), "Gcrit": round(gcrit, 4), "fires": g > gcrit}

DIXON_Q95 = {3: 0.970, 4: 0.829, 5: 0.710, 6: 0.625, 7: 0.568, 8: 0.608, 9: 0.564, 10: 0.530}
def dixon_q(v):
    n = len(v)
    if n < 3 or n > 10: return None
    s = sorted(v); rng = s[-1] - s[0]
    if rng == 0: return None
    q_lo = (s[1] - s[0]) / rng; q_hi = (s[-1] - s[-2]) / rng
    crit = DIXON_Q95[n]
    if q_hi >= q_lo:
        return {"side": "high", "Q": round(q_hi, 4), "Qcrit95": crit, "fires": q_hi > crit, "value": s[-1]}
    return {"side": "low", "Q": round(q_lo, 4), "Qcrit95": crit, "fires": q_lo > crit, "value": s[0]}

def spearman(xs, ys):
    n = len(xs)
    if n < 3: return None
    rx, ry = ranks_with_ties(xs), ranks_with_ties(ys)
    mx, my = mean(rx), mean(ry)
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    den = math.sqrt(sum((a - mx) ** 2 for a in rx) * sum((b - my) ** 2 for b in ry))
    return num / den if den else None

def required_n_per_group(sesoi, pooled_sd, alpha=0.05, power=0.8):
    if sesoi <= 0 or pooled_sd <= 0: return None
    za, zb = 1.959964, 0.841621
    n = 2 * ((za + zb) * pooled_sd / sesoi) ** 2
    return int(math.ceil(n))

# ------------------------------------------------------------- io helpers
def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f: return json.load(f)
    except Exception:
        return default

def write_json(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)

ALIASES = {
    "condition": ["condition", "group", "treatment", "arm", "组别", "条件", "处理"],
    "replicate": ["replicate", "sample", "id", "rep", "样本", "重复", "编号"],
    "value": ["value", "reading", "result", "measurement", "读数", "数值", "结果"],
    "batch": ["batch", "lot", "plate", "批次", "板"],
    "order": ["order", "run_order", "time", "顺序", "时间"],
    "source_ref": ["source_ref", "source", "ref", "来源"],
}
def parse_table(text):
    sample = text[:4096]
    delim = max([",", ";", "\t"], key=lambda d: sample.count(d))
    rows = list(csv.reader(io.StringIO(text), delimiter=delim))
    if not rows: return [], []
    header = [h.strip().lower() for h in rows[0]]
    colmap = {}
    for canon, names in ALIASES.items():
        for i, h in enumerate(header):
            if h in names: colmap[canon] = i; break
    notes = []
    if "condition" not in colmap or "value" not in colmap:
        return [], [f"cannot locate condition/value columns in header {rows[0]}"]
    out = []
    for r_i, row in enumerate(rows[1:], start=2):
        def get(k):
            i = colmap.get(k)
            return row[i].strip() if i is not None and i < len(row) else ""
        raw = get("value")
        val, censored = None, None
        if raw:
            m = re.match(r"^([<>≤≥])?\s*(-?[\d,]*\.?\d+(?:[eE][+-]?\d+)?)\s*([A-Za-zµ%°/]*)?$", raw)
            if m:
                val = float(m.group(2).replace(",", ""))
                if m.group(1): censored = m.group(1)
                if m.group(3): notes.append(f"row {r_i}: unit suffix '{m.group(3)}' stripped, value kept as recorded")
            else:
                notes.append(f"row {r_i}: non-numeric value '{raw}' treated as missing")
        rec = {"condition": get("condition"), "replicate": get("replicate") or f"row{r_i}",
               "value": val, "batch": get("batch"), "order": get("order"),
               "source_ref": get("source_ref") or f"csv_row:{r_i}", "csv_row": r_i,
               "censored": censored}
        if rec["condition"]: out.append(rec)
    return out, notes

def find_data_file(input_dir, work):
    cands = []
    for base in [work, input_dir]:
        if base and os.path.isdir(base):
            for fn in sorted(os.listdir(base)):
                if fn.lower().endswith((".csv", ".tsv")):
                    cands.append(os.path.join(base, fn))
    # prefer a file literally named data/results in work, else first parseable
    for p in cands:
        if os.path.basename(p).lower() in ("data.csv", "results.csv", "data.tsv"): return p
    for p in cands:
        try:
            recs, _ = parse_table(open(p, encoding="utf-8", errors="replace").read())
            if recs: return p
        except Exception: pass
    return cands[0] if cands else None

def contract_fields(case):
    c = case.get("output_contract") or case.get("contract") or []
    if isinstance(c, dict): return list(c.keys())
    return [str(x) for x in c]

# ------------------------------------------------------------- core analysis
def analyze(records, notes):
    """notes: flat agent dict (may be {} in auto mode). Returns ledger dict."""
    by_cond = defaultdict(list)
    missing = []
    for r in records:
        if r["value"] is None: missing.append(r)
        else: by_cond[r["condition"]].append(r)
    conds = []
    for r in records:
        if r["condition"] in by_cond and r["condition"] not in conds: conds.append(r["condition"])
    ctrl_hints = ("control", "vehicle", "placebo", "blank", "对照", "空白", "溶媒", "阴性")
    auto_ctrl = next((c for c in conds if any(h in c.lower() for h in ctrl_hints)), None)
    control = notes.get("control_condition") or auto_ctrl or (conds[0] if conds else None)
    sesoi_in = notes.get("sesoi")
    summaries = {}
    for c in conds:
        vals = [r["value"] for r in by_cond[c]]
        m = mad(vals)
        summaries[c] = {
            "n": len(vals), "mean": round(mean(vals), 6), "median": round(median(vals), 6),
            "sd": round(sd(vals), 6), "mad": round(m, 6),
            "q1": round(quantile(vals, 0.25), 6), "q3": round(quantile(vals, 0.75), 6),
            "trimmed_mean_20": round(trimmed_mean(vals), 6),
            "min": min(vals), "max": max(vals),
            "conclusion": f"{c}: n={len(vals)}, median={median(vals):.4g}, mean={mean(vals):.4g}±SD {sd(vals):.4g} (descriptive, recomputed from raw rows)",
        }
    # --- reconciliation of reported statistics
    recon = []
    for i, rep in enumerate(notes.get("reported") or []):
        cond, stat = rep.get("condition"), (rep.get("stat") or "").lower()
        rv = rep.get("value"); dec = rep.get("decimals")
        if dec is None and isinstance(rv, (int, float)):
            s = repr(rv); dec = len(s.split(".")[1]) if "." in s else 0
        entry = {"id": f"R{i+1}", "condition": cond, "stat": stat, "reported": rv,
                 "source": rep.get("source", "agent_notes.reported")}
        if cond not in summaries or stat not in ("mean", "median", "sd", "n", "p_value", "effect"):
            entry.update({"recomputed": None, "verdict": "NOT_RECOMPUTABLE",
                          "conclusion": "报告统计量缺少可复算的原始数据或统计类型未声明；结论：不可核验，不得作为结论依据。"})
            recon.append(entry); continue
        if stat == "p_value" or stat == "effect":
            a = [r["value"] for r in by_cond[cond]]; b = [r["value"] for r in by_cond[control]] if control in by_cond else []
            if not b or cond == control:
                entry.update({"recomputed": None, "verdict": "NOT_RECOMPUTABLE",
                              "conclusion": "无对照组原始数据可复算该比较；结论：不可核验。"})
                recon.append(entry); continue
            if stat == "p_value":
                _, p, how = mann_whitney(a, b); rec_v = round(p, 6); entry["method"] = how
            else:
                rec_v = round(hodges_lehmann(a, b), 6); entry["method"] = "Hodges-Lehmann shift vs control"
        elif stat == "n":
            rec_v = summaries[cond]["n"]
        else:
            rec_v = summaries[cond][stat]
        tol = 0.5 * 10 ** (-(dec or 0)) + 0.005 * max(abs(rec_v), 1e-9) if stat != "n" else 0
        if stat == "p_value": tol = max(tol, 0.01)  # permutation vs parametric slack, stated
        diff = abs((rv or 0) - rec_v)
        verdict = "MATCH" if diff <= tol else "MISMATCH"
        entry.update({"recomputed": rec_v, "abs_diff": round(diff, 6), "tolerance": round(tol, 6),
                      "verdict": verdict,
                      "conclusion": (f"报告值 {rv} 与复算值 {rec_v} 在舍入容差 {tol:.4g} 内一致；结论：可采信复算值。"
                                     if verdict == "MATCH" else
                                     f"报告值 {rv} 与复算值 {rec_v} 相差 {diff:.4g}，超出容差 {tol:.4g}；结论：报告值不可采信，以复算值为准并须回查报告来源。")})
        recon.append(entry)
    # --- effects vs control
    effects = []
    if control in by_cond:
        bvals = [r["value"] for r in by_cond[control]]
        sesoi = float(sesoi_in) if sesoi_in else round(0.5 * sd(bvals), 6)
        sesoi_basis = "agent-stated SESOI" if sesoi_in else "assumed SESOI = 0.5×control SD (材料未给出最小有意义效应，须专家确认)"
        for c in conds:
            if c == control: continue
            a = [r["value"] for r in by_cond[c]]
            u, p, how = mann_whitney(a, bvals)
            hl = hodges_lehmann(a, bvals)
            lo, hi = bootstrap_hl_ci(a, bvals)
            dmean, wp, wci, wdf = welch(a, bvals)
            eff = {"condition": c, "vs": control, "n": [len(a), len(bvals)],
                   "hl_shift": round(hl, 6), "hl_ci95": [round(lo, 6), round(hi, 6)],
                   "cliffs_delta": round(cliffs_delta(a, bvals), 6),
                   "mw_U": u, "perm_p": round(p, 6), "perm_method": how,
                   "welch_diff": round(dmean, 6), "welch_p": (round(wp, 6) if wp is not None else None),
                   "welch_ci95": ([round(wci[0], 6), round(wci[1], 6)] if wci else None),
                   "hedges_g": round(hedges_g(a, bvals), 6)}
            # verdict + negative-result handling
            if p < 0.05 and (lo > 0 or hi < 0):
                eff["verdict"] = "EFFECT_SUPPORTED"
                eff["conclusion"] = (f"{c} vs {control}: HL shift {hl:.4g} (95% CI [{lo:.4g}, {hi:.4g}]), "
                                     f"置换 p={p:.4g}；结论：效应方向有数据支持，强度表述受设计门控约束（见 design_gate）。")
            elif p < 0.05:
                eff["verdict"] = "SUGGESTED_ONLY"
                eff["conclusion"] = (f"{c} vs {control}: 置换 p={p:.4g} 但 HL 95% CI [{lo:.4g}, {hi:.4g}] 跨 0；"
                                     "结论：仅为提示性信号，不得写成已确立效应。")
            else:
                # TOST on HL shift CI (90% CI inside ±SESOI => equivalence)
                rng = random.Random(SEED + 11); stats = []
                for _ in range(4000):
                    sa = [rng.choice(a) for _ in a]; sb = [rng.choice(bvals) for _ in bvals]
                    stats.append(hodges_lehmann(sa, sb))
                stats.sort(); ci90 = (stats[int(0.05 * 4000)], stats[int(0.95 * 4000) - 1])
                pooled = math.sqrt(((len(a) - 1) * sd(a) ** 2 + (len(bvals) - 1) * sd(bvals) ** 2) / (len(a) + len(bvals) - 2))
                reqn = required_n_per_group(sesoi, pooled)
                eff["tost"] = {"sesoi": sesoi, "sesoi_basis": sesoi_basis,
                               "hl_ci90": [round(ci90[0], 6), round(ci90[1], 6)],
                               "equivalent": bool(ci90[0] > -sesoi and ci90[1] < sesoi),
                               "required_n_per_group_80pct": reqn, "current_n": [len(a), len(bvals)]}
                if eff["tost"]["equivalent"]:
                    eff["verdict"] = "NO_MEANINGFUL_EFFECT"
                    eff["conclusion"] = (f"{c} vs {control}: p={p:.4g} 不显著，且 HL 90% CI [{ci90[0]:.4g}, {ci90[1]:.4g}] 完全落在 "
                                         f"±SESOI({sesoi:.4g}) 内；结论：有证据表明无有意义效应（阴性结果成立），不得写成'趋势向好'。")
                else:
                    eff["verdict"] = "INCONCLUSIVE_UNDERPOWERED"
                    eff["conclusion"] = (f"{c} vs {control}: p={p:.4g} 不显著，HL 90% CI [{ci90[0]:.4g}, {ci90[1]:.4g}] 未落入 ±SESOI({sesoi:.4g})；"
                                         f"结论：证据不足（非'无效应'），检出 SESOI 需每组约 n={reqn}，当前 n={len(a)}/{len(bvals)}。")
            effects.append(eff)
    # --- anomalies: Grubbs / Dixon / MAD-z + LOO influence
    anomalies = []
    aid = 0
    for c in conds:
        recs = by_cond[c]; vals = [r["value"] for r in recs]
        if len(vals) < 4:
            aid += 1
            anomalies.append({"id": f"A{aid}", "type": "insufficient_replicates", "condition": c,
                              "severity": "major", "rule": "n<4: outlier statistics not applicable",
                              "conclusion": f"{c} 仅 n={len(vals)}；结论：只报告范围与中位数，该条件一切效应表述降级为提示性。"})
            continue
        m_med, m_mad = median(vals), mad(vals)
        g = grubbs(vals); dq = dixon_q(vals)
        flagged = {}
        for r in recs:
            mz = 0.6745 * (r["value"] - m_med) / m_mad if m_mad else 0.0
            rules = []
            if abs(mz) > 3.5: rules.append(f"MAD modified z={mz:.2f} (>3.5)")
            if g and g["fires"] and vals[g["index"]] == r["value"] and recs[g["index"]] is r:
                rules.append(f"Grubbs G={g['G']} > Gcrit={g['Gcrit']}")
            if dq and dq["fires"] and r["value"] == dq["value"]:
                rules.append(f"Dixon Q={dq['Q']} > Qcrit95={dq['Qcrit95']} ({dq['side']})")
            # unit-factor suspicion
            ratio = r["value"] / m_med if m_med else None
            unit = None
            if ratio:
                for f in (10, 100, 1000, 0.1, 0.01, 0.001):
                    if abs(ratio / f - 1) < 0.02: unit = f
            if unit: rules.append(f"value/median ratio {ratio:.4g} ≈ {unit}× (suspected unit factor)")
            if r.get("censored"): rules.append(f"censored marker '{r['censored']}' in source")
            if rules: flagged[id(r)] = (r, rules, mz, unit)
        # LOO influence for flagged points (and all points if condition vs control exists)
        base_eff = next((e for e in effects if e["condition"] == c), None)
        for r, rules, mz, unit in flagged.values():
            aid += 1
            loo = None
            if base_eff and control in by_cond:
                a2 = [x["value"] for x in recs if x is not r]
                bvals = [x["value"] for x in by_cond[control]]
                if len(a2) >= 2:
                    _, p2, _ = mann_whitney(a2, bvals)
                    hl2 = hodges_lehmann(a2, bvals)
                    flips = (base_eff["perm_p"] < 0.05) != (p2 < 0.05)
                    shift_pct = abs(hl2 - base_eff["hl_shift"]) / max(abs(base_eff["hl_shift"]), 1e-9) * 100
                    loo = {"p_without": round(p2, 6), "hl_without": round(hl2, 6),
                           "verdict_flips": flips, "hl_change_pct": round(shift_pct, 2),
                           "mean_with": round(mean(vals), 6), "mean_without": round(mean(a2), 6),
                           "median_with": round(median(vals), 6), "median_without": round(median(a2), 6)}
            influential = bool(loo and (loo["verdict_flips"] or loo["hl_change_pct"] > 25))
            severity = "critical" if (influential or abs(mz) > 7) else ("major" if abs(mz) > 5 or unit else "minor")
            # default decision: exclude only with a stated mechanical basis; else keep+flag
            if unit:
                decision, basis = "exclude", f"单位因子嫌疑（ratio≈{unit}×）：剔除出主分析并保留敏感性；须回查原始导出确认单位后方可恢复。"
            elif r.get("censored"):
                decision, basis = "keep", "删失读数（≥/≤ 界值）：保留但按删失处理，中位数结论可用、均值结论降级。"
            elif influential:
                decision, basis = "keep", "影响点但无机械性剔除依据：保留并报告敏感性；结论须标注'依赖单点'脆弱性，不得靠剔除制造显著。"
            else:
                decision, basis = "keep", "统计异常但影响有限且无机械性依据：保留，敏感性已量化。"
            anomalies.append({"id": f"A{aid}", "type": "outlier_point", "condition": c,
                              "replicate": r["replicate"], "value": r["value"],
                              "source_ref": r["source_ref"], "batch": r.get("batch", ""),
                              "rules_fired": rules, "modified_z": round(mz, 4),
                              "severity": severity, "influential": influential,
                              "loo_sensitivity": loo, "decision": decision,
                              "conclusion": f"{c}/{r['replicate']}={r['value']} 触发 {'; '.join(rules)}；处置结论：{decision}。依据：{basis}" +
                                            (f" 敏感性：剔除后 p {base_eff['perm_p']}→{loo['p_without']}，HL {base_eff['hl_shift']}→{loo['hl_without']}。" if loo else "")})
    # missingness pattern
    if missing:
        mc = defaultdict(int)
        for r in missing: mc[r["condition"]] += 1
        top = max(mc.items(), key=lambda kv: kv[1])
        aid += 1
        anomalies.append({"id": f"A{aid}", "type": "missing_values", "severity": "major" if top[1] / len(missing) >= 0.6 else "minor",
                          "detail": dict(mc),
                          "conclusion": f"共 {len(missing)} 个缺失值，集中于 {top[0]}（{top[1]} 个）；结论：" +
                                        ("缺失呈模式性，本身是证据（可能与条件/批次相关），相关条件结论降级并须复核缺失原因。" if top[1] / len(missing) >= 0.6 else "缺失较分散；结论：记录位置后按可用数据分析，n 已在汇总中如实反映。")})
    # duplicates
    seen = {}
    for r in records:
        key = (r["condition"], r["replicate"], r["value"])
        if key in seen and r["value"] is not None:
            aid += 1
            anomalies.append({"id": f"A{aid}", "type": "duplicate_row", "condition": r["condition"],
                              "replicate": r["replicate"], "value": r["value"], "severity": "major",
                              "conclusion": f"{r['condition']}/{r['replicate']}={r['value']} 与 {seen[key]} 行完全重复；结论：疑似重复录入，须回查源表，复算时已按原始行计入并在此标注影响（重复会虚增 n）。"})
        seen[key] = r["source_ref"]
    # --- primary effects recomputed without mechanically-excluded points
    excluded_ids = {(a["condition"], a.get("replicate")) for a in anomalies if a.get("decision") == "exclude"}
    if excluded_ids and control in by_cond:
        bvals = [r["value"] for r in by_cond[control]]
        for e in effects:
            c = e["condition"]
            ex = [a for a in anomalies if a.get("decision") == "exclude" and a["condition"] == c]
            if not ex: continue
            a_clean = [r["value"] for r in by_cond[c] if (c, r["replicate"]) not in excluded_ids]
            if len(a_clean) < 2: continue
            e["all_points"] = {"perm_p": e["perm_p"], "hl_shift": e["hl_shift"], "verdict": e["verdict"]}
            u, p, how = mann_whitney(a_clean, bvals)
            hl = hodges_lehmann(a_clean, bvals); lo, hi = bootstrap_hl_ci(a_clean, bvals)
            e.update({"n": [len(a_clean), len(bvals)], "hl_shift": round(hl, 6),
                      "hl_ci95": [round(lo, 6), round(hi, 6)], "perm_p": round(p, 6),
                      "excluded_points": [a["id"] for a in ex]})
            if p < 0.05 and (lo > 0 or hi < 0):
                e["verdict"] = "EFFECT_SUPPORTED"
                e["conclusion"] = (f"{c} vs {control}（主分析，剔除机械性异常 {[a['id'] for a in ex]} 后）: HL shift {hl:.4g} "
                                   f"(95% CI [{lo:.4g}, {hi:.4g}]), 置换 p={p:.4g}；结论：效应方向有数据支持，强度受设计门控约束。"
                                   f"含全部点时 p={e['all_points']['perm_p']}、HL={e['all_points']['hl_shift']}（敏感性对照）。")
            else:
                e["conclusion"] += f"（剔除 {[a['id'] for a in ex]} 后 p={p:.4g}、HL={hl:.4g}，主结论以剔除后为准。）"
                e["verdict"] = "SUGGESTED_ONLY" if p < 0.05 else e["verdict"]
    # --- trend (ordinal conditions if numeric suffix / declared order)
    order = notes.get("trend_order") or conds
    order = [c for c in order if c in summaries]
    trend = {"order": order}
    if len(order) >= 3:
        meds = [summaries[c]["median"] for c in order]
        rho = spearman(list(range(len(order))), meds)
        steps = []
        for i in range(len(order) - 1):
            a = [r["value"] for r in by_cond[order[i + 1]]]; b = [r["value"] for r in by_cond[order[i]]]
            hl = hodges_lehmann(a, b); lo, hi = bootstrap_hl_ci(a, b)
            verdict = "increase" if lo > 0 else ("decrease" if hi < 0 else "plateau_or_unresolved")
            steps.append({"from": order[i], "to": order[i + 1], "hl_step": round(hl, 6),
                          "ci95": [round(lo, 6), round(hi, 6)], "verdict": verdict,
                          "conclusion": f"{order[i]}→{order[i+1]}: HL 步长 {hl:.4g} (CI [{lo:.4g}, {hi:.4g}])；结论：{verdict}。"})
        trend.update({"medians": {c: summaries[c]["median"] for c in order},
                      "spearman_rho": (round(rho, 4) if rho is not None else None), "steps": steps,
                      "conclusion": f"按 {order} 顺序，中位数 Spearman ρ={rho:.3f}" if rho is not None else "趋势不可判定"})
        trend["conclusion"] += "；结论：" + ("整体单调趋势有步长 CI 支持（逐级见 steps）。" if all(s["verdict"] == "increase" for s in steps)
                                             else "非严格单调：存在平台/未决步长，趋势表述须逐级限定，不得外推至测量范围外。")
    else:
        trend["conclusion"] = "条件数 <3；结论：不作趋势判定，仅报告两两效应。"
    # --- design gate + causal lint
    randomized = str(notes.get("design_randomized", "unknown")).lower()
    blinded = str(notes.get("design_blinded", "unknown")).lower()
    has_control = control in by_cond and len(by_cond.get(control, [])) >= 2
    min_n = min((summaries[c]["n"] for c in conds), default=0)
    score = (2 if randomized in ("yes", "true", "是") else 0) + (1 if has_control else 0) + \
            (1 if min_n >= 4 else 0) + (1 if blinded in ("yes", "true", "是") else 0)
    max_strength = "causal" if (randomized in ("yes", "true", "是") and has_control and min_n >= 3) else \
                   ("associational" if has_control else "descriptive")
    gate = {"randomized": randomized, "blinded": blinded, "concurrent_control": control if has_control else None,
            "min_replicates": min_n, "design_score_0_5": score, "max_claim_strength": max_strength,
            "conclusion": f"设计门控：随机化={randomized}，同期对照={control if has_control else '无'}，最小重复 n={min_n}；结论：本数据最高可支撑 '{max_strength}' 级表述。" +
                          ("因果措辞（导致/证明等）不被允许，须改关联性表述。" if max_strength != "causal" else "随机对照成立时可使用因果措辞，但仍须带效应量与 CI。")}
    lint = []
    for i, claim in enumerate(notes.get("claims") or []):
        hits = [w for w in CAUSAL_WORDS if w.lower() in str(claim).lower()]
        if hits and max_strength != "causal":
            lint.append({"claim_index": i, "claim": claim, "causal_words": hits, "verdict": "OVERCLAIM",
                         "conclusion": f"结论句含因果词 {hits}，超出设计可支撑强度（{max_strength}）；结论：降级改写为{ASSOC_REWRITE}，原句不得进入正式结论。"})
        elif hits:
            lint.append({"claim_index": i, "claim": claim, "causal_words": hits, "verdict": "OK_CAUSAL_DESIGN",
                         "conclusion": "因果措辞与随机对照设计相容；结论：可保留，但须同时给出效应量与 CI。"})
        else:
            lint.append({"claim_index": i, "claim": claim, "causal_words": [], "verdict": "OK",
                         "conclusion": "措辞强度未超设计门控；结论：可保留（仍须核对数字与复算一致）。"})
    return {"control_condition": control, "summaries": summaries, "reconciliation": recon,
            "effects": effects, "anomalies": anomalies, "trend": trend,
            "design_gate": gate, "claim_lint": lint,
            "missing_count": len(missing), "conditions": conds}

# ------------------------------------------------------------- assembly
def build_blocks(ledger, notes, case, sources):
    s = ledger["summaries"]; eff = ledger["effects"]; an = ledger["anomalies"]
    trend_txt = ledger["trend"]["conclusion"]
    an_txt = "\n".join(f"- [{a['id']}] {a['conclusion']}" for a in an) or "未检出异常点（在声明判据下）；结论：按可用数据解释，判据见方法。"
    causes = notes.get("anomaly_causes") or {}
    cause_lines = []
    for a in an:
        c = causes.get(a["id"]) or {}
        if c.get("cause"):
            cause_lines.append(f"- [{a['id']}] 候选原因：{c['cause']}；支持证据：{c.get('evidence_for','未提供')}；排除证据：{c.get('evidence_against','未提供')}；结论：{c.get('conclusion','该候选为待检验假设，须经复核步骤区分，不得写成已确立原因。')}")
        else:
            cause_lines.append(f"- [{a['id']}] 材料中无可区分原因的证据；结论：原因未定，候选假设须经复核步骤检验后方可排序，禁止单因猜测。")
    recheck = []
    for r in ledger["reconciliation"]:
        if r["verdict"] == "MISMATCH":
            recheck.append(f"- 回查 {r['source']} 中 {r['condition']} 的 {r['stat']} 报告值 {r['reported']}：用原始行复算得 {r['recomputed']}；预期：若源表公式/筛选有误，修正后应与复算一致。")
    for a in an:
        c = causes.get(a["id"]) or {}
        if c.get("recheck"):
            recheck.append(f"- [{a['id']}] {c['recheck']}")
        elif a["type"] == "outlier_point":
            recheck.append(f"- [{a['id']}] 回查 {a.get('source_ref')} 原始记录与同批次邻近读数：若邻近点同步偏移则指向批次/通道原因，若孤立则指向单点事件；两种结果分别对应保留敏感性与机械性剔除。")
    if not recheck:
        recheck.append("- 按 reconciliation-ledger.json 逐条复算全部汇总数字（脚本可复跑）；预期：与台账一致，否则以复算为准。")
    nxt = []
    for e in eff:
        if e["verdict"] == "INCONCLUSIVE_UNDERPOWERED":
            nxt.append(f"- {e['condition']}：证据不足，下一轮每组重复数提高至约 n={e['tost']['required_n_per_group_80pct']}（SESOI={e['tost']['sesoi']}，80% 功效）；预期：可区分'无效应'与'效应小于检出限'。")
        elif e["verdict"] == "NO_MEANINGFUL_EFFECT":
            nxt.append(f"- {e['condition']}：已达等效结论；下一轮不建议重复同一比较，应改参数范围或终点；预期：避免在已排除的效应量级上重复消耗。")
        elif e["verdict"] == "EFFECT_SUPPORTED":
            nxt.append(f"- {e['condition']}：效应已获支持；下一轮加密效应转折区间的采样点并保持随机化与同期对照；预期：定位拐点并排除批次混杂。")
    for n in (notes.get("next_steps") or []):
        nxt.append(f"- {n}")
    if not nxt:
        nxt.append("- 补齐同期对照与随机化后再作效应判定；预期：设计门控可由描述级升至关联/因果级。")
    calib = []
    for e in eff:
        calib.append(f"- {e['conclusion']}")
    calib.append(f"- {ledger['design_gate']['conclusion']}")
    for l in ledger["claim_lint"]:
        if l["verdict"] == "OVERCLAIM": calib.append(f"- 过度结论已拦截：{l['conclusion']}")
    inventory_txt = "\n".join(f"- {v['conclusion']}" for v in s.values()) or "无可用数据行；结论：无法清点。"
    blocks = {
        "trend_summary": trend_txt, "结果趋势": trend_txt,
        "anomaly_points": an_txt, "异常点": an_txt,
        "possible_causes": "\n".join(cause_lines) or "无异常点需归因；结论：不作原因推测。",
        "可能原因": "\n".join(cause_lines) or "无异常点需归因；结论：不作原因推测。",
        "recheck_steps": "\n".join(recheck), "复核步骤": "\n".join(recheck),
        "next_experiment_recommendations": "\n".join(nxt), "后续实验建议": "\n".join(nxt),
        "result_inventory": inventory_txt,
        "expectation_comparison": "\n".join(f"- [{r['id']}] {r['conclusion']}" for r in ledger["reconciliation"]) or "材料未提供报告统计量；结论：无对账对象，全部数字以原始行复算为准。",
        "exclusions_ledger": "\n".join(f"- [{a['id']}] {a['conclusion']}" for a in an if a.get("decision") == "exclude") or "无剔除；结论：全部异常点均保留并已量化敏感性（见台账）。",
        "conclusion_calibration": "\n".join(calib),
        "实验方案": (f"假设与变量：以 {ledger['control_condition']} 为对照，比较各条件读数差异（变量定义以材料为准，未声明处不臆造）；"
                     f"对照：{ledger['control_condition']}；判读标准：置换检验 p<0.05 且 HL 95% CI 不跨 0 方可称效应获支持，阴性结果经 TOST（SESOI 见台账）区分等效与证据不足；"
                     f"步骤：原始行复算→对账→非参数效应→留一影响诊断→设计门控措辞。结论：实验人员可据此复算全部数字；缺失的设计事实（随机化={ledger['design_gate']['randomized']} 等）已在确认项列明。"),
        "依据与风险": (f"依据：原始数据行复算（见 reconciliation-ledger.json，含每条结论）、置换检验与自助 CI（种子 {SEED} 可复现）；"
                      f"风险与异常处置：异常点逐点结论见异常点段，剔除均带敏感性；相关不写因果由设计门控强制执行。结论：假设与边界可复核。"),
        "确认项": ("须专家/实验人员确认：(1) 设计事实——是否随机化、是否盲法、对照是否同期（当前记录："
                   f"随机化={ledger['design_gate']['randomized']}，盲法={ledger['design_gate']['blinded']}）；"
                   "(2) SESOI（最小有意义效应）数值是否可接受；(3) 单位因子嫌疑点的原始单位；"
                   "(4) 任何涉及安全/伦理/设备可用性的后续实验改动。结论：未确认项一律不写成可执行事实。"),
        "uncertainties": "；".join([f"设计门控最高强度={ledger['design_gate']['max_claim_strength']}",
                                   f"缺失值 {ledger['missing_count']} 个",
                                   "小样本下自助 CI 偏乐观，已同时报告置换 p 与 Cliff δ",
                                   "SESOI 来源见台账 tost.sesoi_basis"]),
        "sources": sources,
    }
    return blocks

def fill_contract(case, blocks):
    fields = contract_fields(case)
    filled, unfilled = {}, []
    keys = list(blocks.keys())
    for f in fields:
        if f in blocks: filled[f] = blocks[f]; continue
        low = f.lower()
        hit = next((k for k in keys if k.lower() in low or low in k.lower()), None)
        if hit: filled[f] = blocks[hit]
        else:
            filled[f] = f"材料未提供可支撑字段「{f}」的证据；结论：该字段无诚实来源，标记为未填，不臆造。"
            unfilled.append(f)
    return filled, unfilled

def render_report(ledger, blocks, case_id, status):
    L = [f"# 实验结果解释与异常分析报告（zhouxi 对账管线）", "", f"case_id: {case_id} | status: {status}", "",
         "## 结果清点（复算）", blocks["result_inventory"], "",
         "## 报告值对账", blocks["expectation_comparison"], "",
         "## 结果趋势", blocks["trend_summary"], "",
         "## 效应与阴性结果判定", blocks["conclusion_calibration"], "",
         "## 异常点（逐点结论）", blocks["anomaly_points"], "",
         "## 可能原因", blocks["possible_causes"], "",
         "## 复核步骤", blocks["recheck_steps"], "",
         "## 后续实验建议", blocks["next_experiment_recommendations"], "",
         "## 实验方案", blocks["实验方案"], "",
         "## 依据与风险", blocks["依据与风险"], "",
         "## 确认项", blocks["确认项"], "",
         "## 不确定性", blocks["uncertainties"], ""]
    return "\n".join(L)

def run_pipeline(args, notes, provisional=False):
    os.makedirs(args.work, exist_ok=True)
    try: os.makedirs(args.out, exist_ok=True)
    except Exception as e:
        print(f"ERROR: output dir unwritable: {e}", file=sys.stderr); return 2
    case = read_json(args.case, {}) or {}
    case_id = case.get("case_id", "UNKNOWN")
    # --- guard: wrong input dir must not overwrite a good complete result
    existing = read_json(os.path.join(args.out, "result.json"), None)
    case_file_ok = os.path.isfile(args.case)
    if existing and existing.get("status") == "complete" and (not case_file_ok or existing.get("case_id") != case_id):
        print(f"GUARD: existing complete result for case {existing.get('case_id')} preserved; "
              f"input case ({case_id}, readable={case_file_ok}) does not match — refusing to overwrite.", file=sys.stderr)
        return 0
    data_path = find_data_file(args.input_dir, args.work)
    records, parse_notes, sources = [], [], []
    if data_path:
        try:
            records, parse_notes = parse_table(open(data_path, encoding="utf-8", errors="replace").read())
            sources.append(f"data: {data_path} ({len(records)} rows)")
        except Exception as e:
            parse_notes.append(f"cannot read data file {data_path}: {e}")
    else:
        parse_notes.append("no tabular data file (.csv/.tsv) found in work/input dirs")
    if args.task and os.path.isfile(args.task): sources.append(f"task: {args.task}")
    if args.case and case_file_ok: sources.append(f"case: {args.case}")
    ledger = analyze(records, notes)
    ledger["parse_notes"] = parse_notes
    ledger["data_file"] = data_path
    blocks = build_blocks(ledger, notes, case, "; ".join(sources) or "无可用来源文件")
    filled, unfilled = fill_contract(case, blocks)
    # MISSING self-check
    missing = []
    causes = notes.get("anomaly_causes") or {}
    for a in ledger["anomalies"]:
        if a["severity"] in ("critical", "major") and a["type"] == "outlier_point":
            c = causes.get(a["id"]) or {}
            if not c.get("cause"): missing.append(f"anomaly {a['id']} ({a['condition']}/{a.get('replicate')}) has no cause candidate in agent notes")
    if not records: missing.append("no data rows parsed")
    if provisional: missing.append("provisional auto set: agent notes not yet applied")
    for m in missing: print(f"MISSING: {m}", file=sys.stderr)
    status = "complete" if (not missing and not unfilled and records) else "partial"
    result = {"case_id": case_id, "status": status, "skill": "zhouxi-result-interpretation",
              "version": VERSION, **filled,
              "unfilled_contract_fields": unfilled,
              "self_check": {"missing": missing, "parse_notes": parse_notes,
                             "anomalies": len(ledger["anomalies"]),
                             "reconciliation_mismatches": sum(1 for r in ledger["reconciliation"] if r["verdict"] == "MISMATCH"),
                             "overclaims_blocked": sum(1 for l in ledger["claim_lint"] if l["verdict"] == "OVERCLAIM")},
              "change_log": [f"{'auto provisional' if provisional else 'build'} run: data={data_path} rows={len(records)}"],
              "ledger_ref": "reconciliation-ledger.json"}
    write_json(os.path.join(args.out, "reconciliation-ledger.json"),
               {"case_id": case_id, "version": VERSION, **ledger})
    with open(os.path.join(args.out, "influence-table.csv"), "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["anomaly_id", "condition", "replicate", "value", "severity", "influential", "decision",
                    "p_with", "p_without", "hl_with", "hl_without", "conclusion"])
        effmap = {e["condition"]: e for e in ledger["effects"]}
        for a in ledger["anomalies"]:
            if a["type"] != "outlier_point": continue
            loo = a.get("loo_sensitivity") or {}
            e = effmap.get(a["condition"], {})
            w.writerow([a["id"], a["condition"], a.get("replicate"), a.get("value"), a["severity"],
                        a.get("influential"), a.get("decision"), e.get("perm_p"), loo.get("p_without"),
                        e.get("hl_shift"), loo.get("hl_without"), a["conclusion"]])
    with open(os.path.join(args.out, "interpretation-report.md"), "w", encoding="utf-8") as f:
        f.write(render_report(ledger, blocks, case_id, status))
    write_json(os.path.join(args.out, "result.json"), result)
    print(f"status={status} anomalies={len(ledger['anomalies'])} mismatches={result['self_check']['reconciliation_mismatches']} "
          f"overclaims={result['self_check']['overclaims_blocked']} missing={len(missing)}", file=sys.stderr)
    return 0

def do_verify(args):
    fails = []
    case = read_json(args.case, {}) or {}
    result = read_json(os.path.join(args.out, "result.json"), None)
    ledger = read_json(os.path.join(args.out, "reconciliation-ledger.json"), None)
    if result is None: fails.append("result.json absent or unreadable")
    if ledger is None: fails.append("reconciliation-ledger.json absent or unreadable")
    if result is not None:
        if result.get("case_id") != case.get("case_id"):
            fails.append(f"case_id mismatch: result {result.get('case_id')} vs case {case.get('case_id')}")
        for f in contract_fields(case):
            if f not in result: fails.append(f"contract field absent: {f}")
        if result.get("status") == "complete" and (result.get("self_check", {}).get("missing") or result.get("unfilled_contract_fields")):
            fails.append("status=complete but missing/unfilled items remain")
    if ledger is not None:
        for sec in ("reconciliation", "effects", "anomalies"):
            for rec in ledger.get(sec, []):
                if not rec.get("conclusion"): fails.append(f"{sec} record {rec.get('id', rec.get('condition'))} has no conclusion")
        # recompute one summary from ledger-stored conditions? summaries must match effects' n
        for e in ledger.get("effects", []):
            s = ledger["summaries"].get(e["condition"], {})
            expect_n = (s.get("n") or 0) - len(e.get("excluded_points") or [])
            if expect_n != e["n"][0]: fails.append(f"effect n mismatch for {e['condition']}: summary {s.get('n')} - excluded {len(e.get('excluded_points') or [])} != {e['n'][0]}")
        for a in ledger.get("anomalies", []):
            if a.get("decision") == "exclude" and not a.get("loo_sensitivity"):
                fails.append(f"anomaly {a['id']} excluded without sensitivity")
    if fails:
        for f in fails: print(f"VERIFY FAIL: {f}", file=sys.stderr)
        return 1
    print("VERIFY: PASS")
    return 0

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["auto", "build", "verify"])
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--task", default="/input/task.md")
    ap.add_argument("--input-dir", default="/input")
    ap.add_argument("--out", default="/app/output")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--notes", default=None, help="flat agent notes JSON (build mode)")
    args = ap.parse_args()
    if args.cmd == "verify": return do_verify(args)
    notes = {}
    if args.cmd == "build":
        notes = read_json(args.notes or os.path.join(args.work, "agent_notes.json"), {}) or {}
        return run_pipeline(args, notes, provisional=False)
    return run_pipeline(args, {}, provisional=True)

if __name__ == "__main__":
    sys.exit(main())
