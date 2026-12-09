#!/usr/bin/env python3
"""trace_audit.py — conclusion-first reverse trace audit of methods & statistics.

Zhouxi line, Bohrium December challenge #33 (challenge-9e7302fd). Stdlib only.

Route (deliberately different from a forward inventory audit): start from
every result/conclusion claim in the manuscript and trace it BACKWARDS —
claim -> reported statistic -> analysis choice -> variable definition ->
design conduct — while reverse-reconstructing the analysis the numbers
imply: df -> implied N, CI width -> implied SE -> implied p, log-scale
symmetry for ratio measures, GRIM granularity for integer-scale means,
sample-flow arithmetic, and statistic -> p recomputation. A claim whose
backward chain breaks (no statistic, statistic does not recompute,
analysis structure contradicts the design fingerprint, design label
contradicts conduct) becomes a finding with both colliding anchors.

Text scanning is Hanzi-aware and polarity-aware:
- short sentences are kept ("p=0.032。" / "无显著差异。" are audit units);
- numbers glued to Hanzi are read (共3组, 每组30人, 第3组), Chinese
  numerals are parsed (三组, 每组三十二人), full-width digits normalized;
- negation is resolved BEFORE positive substrings, so 无显著差异 is
  never read as significant, 非随机 never as randomized, 未校正 never
  as corrected, insignificant never as significant;
- citation markers [1] / [3-5] are stripped before numeric scanning.

Commands:
  auto/init  scan /input, run the full audit, write a complete
             contract-filled artifact set to --out-dir immediately
             (honest partial if anything is unfillable), plus one flat
             agent file --work-dir/agent_notes.tsv
  build      apply agent_notes.tsv overrides, re-derive everything,
             self-check and print the MISSING contract-field list
  verify     re-check result.json against the case contract

Every checklist item and every extracted statistic leaves with a verdict
(pass / problem / cannot_judge / not_checked). There is no pending
bucket: cannot_judge names the exact material that would decide it.
On any internal failure a partial artifact set is still written.
"""

import argparse
import json
import math
import re
import subprocess
import sys
import zlib
from collections import Counter
from pathlib import Path

# --------------------------------------------------------------------------
# Distribution functions (stdlib only): regularized incomplete beta / gamma.
# --------------------------------------------------------------------------

def _beta_cf(a, b, x):
    tiny = 1e-300
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < tiny:
        d = tiny
    d = 1.0 / d
    h = d
    for m in range(1, 300):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < tiny:
            d = tiny
        c = 1.0 + aa / c
        if abs(c) < tiny:
            c = tiny
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < tiny:
            d = tiny
        c = 1.0 + aa / c
        if abs(c) < tiny:
            c = tiny
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 3e-14:
            break
    return h


def betainc(a, b, x):
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    bt = math.exp(math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
                  + a * math.log(x) + b * math.log(1.0 - x))
    if x < (a + 1.0) / (a + b + 2.0):
        return bt * _beta_cf(a, b, x) / a
    return 1.0 - bt * _beta_cf(b, a, 1.0 - x) / b


def gammaincc(a, x):
    if x < 0.0 or a <= 0.0:
        return float("nan")
    if x == 0.0:
        return 1.0
    if x < a + 1.0:
        ap, total, delta = a, 1.0 / a, 1.0 / a
        for _ in range(600):
            ap += 1.0
            delta *= x / ap
            total += delta
            if abs(delta) < abs(total) * 1e-15:
                break
        p = total * math.exp(-x + a * math.log(x) - math.lgamma(a))
        return 1.0 - p
    tiny = 1e-300
    b, c = x + 1.0 - a, 1.0 / tiny
    d = 1.0 / b
    h = d
    for i in range(1, 600):
        an = -i * (i - a)
        b += 2.0
        d = an * d + b
        if abs(d) < tiny:
            d = tiny
        c = b + an / c
        if abs(c) < tiny:
            c = tiny
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 1e-15:
            break
    return math.exp(-x + a * math.log(x) - math.lgamma(a)) * h


def t_two_sided_p(t, df):
    if df <= 0:
        return float("nan")
    x = df / (df + t * t)
    return betainc(df / 2.0, 0.5, x)


def f_upper_p(f, d1, d2):
    if f < 0 or d1 <= 0 or d2 <= 0:
        return float("nan")
    x = d2 / (d2 + d1 * f)
    return betainc(d2 / 2.0, d1 / 2.0, x)


def chi2_upper_p(x, df):
    if x < 0 or df <= 0:
        return float("nan")
    return gammaincc(df / 2.0, x / 2.0)


def z_two_sided_p(z):
    return math.erfc(abs(z) / math.sqrt(2.0))


def t_crit(df, alpha=0.05):
    """Two-sided t critical value by bisection on the CDF (via p)."""
    lo, hi = 0.0, 100.0
    for _ in range(80):
        mid = (lo + hi) / 2.0
        if t_two_sided_p(mid, df) > alpha:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0


# --------------------------------------------------------------------------
# Text ingestion: discovery, PDF fallback, mojibake repair, normalization.
# --------------------------------------------------------------------------

MOJIBAKE_HINTS = ["Ã", "Â", "â€", "æ", "ç", "å", "ï¼", "ã€", "�"]


def looks_mojibake(text):
    if not text:
        return False
    hits = sum(text.count(h) for h in MOJIBAKE_HINTS)
    return hits >= 3 and hits / max(1, len(text)) > 0.005


def _repair_chunk(chunk):
    for enc in ("latin-1", "cp1252"):
        try:
            fixed = chunk.encode(enc).decode("utf-8")
            if fixed and not looks_mojibake(fixed):
                return fixed
        except Exception:
            continue
    return None


def repair_mojibake(text):
    """UTF-8 bytes mis-decoded as latin-1/cp1252: re-encode and decode.
    Repair is per line: a mixed document (clean Hanzi lines beside
    mojibake lines) cannot be re-encoded whole, because clean Hanzi
    is not latin-1 encodable."""
    whole = _repair_chunk(text)
    if whole is not None:
        return whole, True
    lines, repaired_any = [], False
    # split("\n") only: splitlines() also breaks on \x85, which occurs inside mojibake bytes
    for line in text.split("\n"):
        if looks_mojibake(line):
            fixed = _repair_chunk(line)
            if fixed is not None:
                lines.append(fixed)
                repaired_any = True
                continue
        lines.append(line)
    return "\n".join(lines), repaired_any


def pdf_text(path):
    try:
        out = subprocess.run(["pdftotext", "-layout", str(path), "-"],
                             capture_output=True, timeout=60)
        if out.returncode == 0 and out.stdout.strip():
            return out.stdout.decode("utf-8", "replace")
    except Exception:
        pass
    # zlib stream fallback: pull text-showing operators from Flate streams.
    try:
        raw = Path(path).read_bytes()
    except Exception:
        return ""
    parts = []
    for m in re.finditer(rb"stream\r?\n(.*?)endstream", raw, re.S):
        blob = m.group(1)
        try:
            dec = zlib.decompress(blob)
        except Exception:
            continue
        for tm in re.finditer(rb"\((?:[^()\\]|\\.)*\)\s*Tj", dec):
            s = tm.group(0)
            inner = s[1:s.rfind(b")")]
            inner = inner.replace(b"\\(", b"(").replace(b"\\)", b")").replace(b"\\\\", b"\\")
            parts.append(inner.decode("latin-1", "replace"))
        for tm in re.finditer(rb"\[(.*?)\]\s*TJ", dec, re.S):
            for sm in re.finditer(rb"\((?:[^()\\]|\\.)*\)", tm.group(1)):
                inner = sm.group(0)[1:-1]
                parts.append(inner.decode("latin-1", "replace"))
    return " ".join(parts)


def read_any(path):
    p = Path(path)
    if p.suffix.lower() == ".pdf":
        return pdf_text(p)
    for enc in ("utf-8", "utf-8-sig", "gb18030", "latin-1"):
        try:
            return p.read_text(encoding=enc)
        except Exception:
            continue
    return p.read_bytes().decode("utf-8", "replace")


def discover(input_dir):
    root = Path(input_dir)
    docs = []
    if not root.exists():
        return docs
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        if p.name in ("case.json", "task.md"):
            continue
        if p.suffix.lower() in (".txt", ".md", ".pdf", ".tex", ".csv", ".tsv", ".json"):
            docs.append(p)
    return docs


def case_embedded_text(case):
    """Some cases embed manuscript text inside case.json fields."""
    chunks = []
    def walk(v, key=""):
        if isinstance(v, str) and len(v) > 200 and key not in ("output_contract",):
            chunks.append(v)
        elif isinstance(v, dict):
            for k, vv in v.items():
                walk(vv, k)
        elif isinstance(v, list):
            for vv in v:
                walk(vv, key)
    for k, v in (case or {}).items():
        if k in ("output_contract", "case_id"):
            continue
        walk(v, k)
    return "\n".join(chunks)


# --------------------------------------------------------------------------
# Hanzi-aware numeric scanning.
# --------------------------------------------------------------------------

CN_DIGITS = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
             "六": 6, "七": 7, "八": 8, "九": 9}
CN_UNITS = {"十": 10, "百": 100, "千": 1000, "万": 10000}
CN_NUM_RE = re.compile(r"[零一二两三四五六七八九十百千万]+")


def cn_to_int(s):
    if not s or any(ch not in CN_DIGITS and ch not in CN_UNITS for ch in s):
        return None
    total, section, last = 0, 0, 0
    for ch in s:
        if ch in CN_DIGITS:
            last = CN_DIGITS[ch]
        else:
            unit = CN_UNITS[ch]
            if unit == 10000:
                section = (section + last) * unit
                total += section
                section, last = 0, 0
            else:
                section += (last or 1) * unit
                last = 0
    return total + section + last


FULLWIDTH = str.maketrans("０１２３４５６７８９．，％＝＜＞≤≥－—～±（）",
                          "0123456789.,%=<>≤≥--~±()")


def normalize(text):
    t = text.translate(FULLWIDTH)
    t = t.replace("χ²", "χ2").replace("χ^2", "χ2").replace("X²", "χ2")
    return t


CITE_MARKER_RE = re.compile(r"\[\s*\d+(?:\s*[-,，]\s*\d+)*\s*\]")


def strip_citations(text):
    return CITE_MARKER_RE.sub(" ", text)


def find_counts(text, patterns):
    """patterns: list of regexes with one group = arabic int, or CN numeral."""
    out = []
    for pat in patterns:
        for m in re.finditer(pat, text):
            g = m.group(1)
            if g is None:
                continue
            if re.fullmatch(r"[零一二两三四五六七八九十百千万]+", g):
                v = cn_to_int(g)
            else:
                try:
                    v = int(g)
                except ValueError:
                    continue
            if v is not None:
                out.append((v, m.group(0)))
    return out


# --------------------------------------------------------------------------
# Polarity-aware wording detectors (negation resolved first).
# --------------------------------------------------------------------------

SIG_NEG = [r"无统计学意义", r"无显著", r"未达显著", r"未达到显著", r"不显著",
           r"差异无", r"无差异", r"未见显著", r"没有显著",
           r"not\s+significant", r"non[-\s]?significant", r"insignificant",
           r"no\s+significant", r"not\s+statistically\s+significant"]
SIG_POS = [r"差异有统计学意义", r"有统计学意义", r"显著", r"statistically\s+significant",
           r"\bsignificant\b"]


def sig_polarity(sentence):
    s = sentence.lower()
    for pat in SIG_NEG:
        if re.search(pat, s):
            return "negated"
    for pat in SIG_POS:
        if re.search(pat, s):
            return "asserted"
    return None


RAND_NEG = [r"非随机", r"未随机", r"无随机", r"自愿选择", r"自愿报名", r"按意愿",
            r"自行选择", r"non[-\s]?random", r"not\s+random", r"self[-\s]?selected"]
RAND_POS = [r"随机对照", r"随机分组", r"随机分配", r"随机数字表", r"randomi[sz]ed",
            r"randomly\s+(assigned|allocated)"]
BLIND_NEG = [r"未设盲", r"未盲", r"非盲", r"无盲法", r"开放标签", r"unblind",
             r"open[-\s]?label", r"no\s+blinding"]
BLIND_POS = [r"双盲", r"单盲", r"三盲", r"盲法", r"设盲", r"double[-\s]?blind",
             r"single[-\s]?blind", r"\bblinded\b"]
CORR_NEG = [r"未[^。；;]{0,12}校正", r"未进行多重", r"没有[^。；;]{0,12}校正",
            r"uncorrected", r"no\s+(multiplicity\s+)?correction",
            r"without\s+correction"]
CORR_POS = [r"bonferroni", r"holm", r"\bfdr\b", r"benjamini", r"多重比较校正",
            r"多重校正", r"校正后", r"corrected\s+for\s+multiple"]


def polarity_of(sentence, neg_pats, pos_pats):
    s = sentence.lower()
    for pat in neg_pats:
        if re.search(pat, s):
            return "negated"
    for pat in pos_pats:
        if re.search(pat, s):
            return "asserted"
    return None


CAUSAL_RE = re.compile(
    r"证明|证实|导致|引起|降低了|提高了|改善了|显著降低|显著提高|显著改善|"
    r"促进了|抑制了|proves?\b|causes?\b|caused\b|reduces?\b|improves?\b|"
    r"leads?\s+to\b|resulted\s+in\b", re.I)
ASSOC_RE = re.compile(r"相关|关联|associated|association|correlation", re.I)


# --------------------------------------------------------------------------
# Manuscript segmentation: sections, sentences (short ones kept), anchors.
# --------------------------------------------------------------------------

SECTION_KEYS = [
    ("abstract", ["摘要", "abstract"]),
    ("methods", ["方法", "材料与方法", "对象与方法", "methods", "methodology"]),
    ("results", ["结果", "results"]),
    ("discussion", ["讨论", "discussion"]),
    ("conclusion", ["结论", "conclusion", "conclusions"]),
    ("limitations", ["局限", "不足", "limitation"]),
    ("references", ["参考文献", "references"]),
]


def section_of(line):
    low = line.strip().lstrip("#").strip().lower()
    if len(low) > 40:
        return None
    for name, keys in SECTION_KEYS:
        for k in keys:
            if low.startswith(k) or low == k or re.match(rf"^\d+[\.、\s]*{re.escape(k)}", low):
                return name
    if re.match(r"^(表|table)\s*\d+", low):
        return "table"
    return None


# Split on sentence punctuation but NEVER on a decimal point between digits
# ("23.48", "p=0.019" must stay intact); a '.' followed by a digit is numeric.
SENT_SPLIT_RE = re.compile(r"(?<=[。！？；;])\s*|(?<=[.!?])(?!\d)\s*")


def segment(text):
    """Return sentence records with anchors. Short sentences are kept:
    a 3-character sentence like 'p=0.032。' is an audit unit."""
    records = []
    section = "preamble"
    para = 0
    for raw_line in text.split("\n"):
        line = raw_line.strip()
        if not line:
            continue
        sec = section_of(line)
        if sec:
            section = sec
            para = 0
            if len(line) <= 40:
                continue
        para += 1
        is_table_row = line.startswith("|") or ("\t" in line and len(line) < 300)
        if is_table_row:
            records.append({"text": line, "section": section, "para": para,
                            "sent": 1, "table_row": True,
                            "anchor": f"MS §{section} ¶{para} (table row)"})
            continue
        parts = [p.strip() for p in SENT_SPLIT_RE.split(line) if p.strip()]
        if not parts:
            parts = [line]
        for i, p in enumerate(parts, 1):
            records.append({"text": p, "section": section, "para": para,
                            "sent": i, "table_row": False,
                            "anchor": f"MS §{section} ¶{para} S{i}"})
    return records


# --------------------------------------------------------------------------
# Statistic extraction (sentence / table-row level pairing).
# --------------------------------------------------------------------------

T_RE = re.compile(r"(?<![A-Za-z])t\s*\(\s*(\d+(?:\.\d+)?)\s*\)\s*=\s*(-?\d+\.\d+)")
F_RE = re.compile(r"(?<![A-Za-z])F\s*\(\s*(\d+)\s*,\s*(\d+)\s*\)\s*=\s*(\d+\.\d+)")
CHI2_RE = re.compile(r"(?:χ2|chi[-\s]?square)\s*(?:\(\s*(\d+)\s*(?:,\s*n\s*=\s*\d+)?\s*\))?\s*=\s*(\d+\.\d+)", re.I)
R_RE = re.compile(r"(?<![A-Za-z])r\s*=\s*(-?0?\.\d+)")
P_RE = re.compile(r"(?<![A-Za-z])p\s*([<>=≤≥])\s*(0?\.\d+)")
MEAN_SD_RE = re.compile(r"(-?\d+\.\d+)\s*±\s*(\d+\.\d+)")
CI_RE = re.compile(r"95\s*%\s*CI\s*[\[\(]?\s*(-?\d+\.\d+)\s*[,，~～\-–]\s*(-?\d+\.\d+)")
RATIO_RE = re.compile(r"(?<![A-Za-z])(OR|HR|RR)\s*=\s*(\d+\.\d+)")
EST_SE_RE = re.compile(r"(?:β|beta|B)\s*=\s*(-?\d+\.\d+)[^。；;]{0,30}?(?:SE|标准误)\s*=\s*(\d+\.\d+)", re.I)
PCT_COUNT_RE = re.compile(r"(\d+)\s*/\s*(\d+)\s*[（(]?\s*(\d+(?:\.\d+)?)\s*%")
COUNT_PCT_RE = re.compile(r"(\d+)\s*(?:例|人|名)\s*[（(]\s*(\d+(?:\.\d+)?)\s*%\s*[）)]")
N_EQ_RE = re.compile(r"(?<![A-Za-z])n\s*=\s*(\d+)", re.I)


def decimals(s):
    return len(s.split(".")[1]) if "." in s else 0


def rounds_to(recomputed, reported_str):
    try:
        rep = float(reported_str)
    except ValueError:
        return False
    d = decimals(reported_str)
    return round(recomputed, d) == rep


def p_decision(p_value, alpha=0.05):
    return p_value < alpha


def parse_p(reported):
    """reported like ('<','0.001') or ('=','0.032') -> (value, is_bound)."""
    op, val = reported
    try:
        v = float(val)
    except ValueError:
        return None, False
    return v, op in ("<", "≤", ">", "≥")


def p_matches(recomputed_p, reported, alpha=0.05):
    """Return (verdict, detail). verdict: ok / mismatch / decision_error."""
    op, val = reported
    v, is_bound = parse_p(reported)
    if v is None or math.isnan(recomputed_p):
        return "cannot_recompute", "p not parseable"
    if op in ("<", "≤"):
        ok = recomputed_p < v or (op == "≤" and recomputed_p <= v)
        if not ok:
            dec_rep, dec_rec = True, p_decision(recomputed_p, alpha)
            return ("decision_error" if dec_rep != dec_rec else "mismatch",
                    f"reported p{op}{val} but recomputed p={recomputed_p:.4f}")
        return "ok", f"recomputed p={recomputed_p:.4f} satisfies p{op}{val}"
    if op in (">", "≥"):
        ok = recomputed_p > v or (op == "≥" and recomputed_p >= v)
        if not ok:
            return ("decision_error" if p_decision(recomputed_p, alpha) else "mismatch",
                    f"reported p{op}{val} but recomputed p={recomputed_p:.4f}")
        return "ok", f"recomputed p={recomputed_p:.4f} satisfies p{op}{val}"
    if rounds_to(recomputed_p, val):
        return "ok", f"recomputed p={recomputed_p:.4f} rounds to {val}"
    dec_rep = v < alpha
    dec_rec = p_decision(recomputed_p, alpha)
    if dec_rep != dec_rec:
        return "decision_error", (f"reported p={val} "
                                  f"({'significant' if dec_rep else 'not significant'}) "
                                  f"but recomputed p={recomputed_p:.4f} "
                                  f"({'significant' if dec_rec else 'not significant'} at alpha={alpha})")
    return "mismatch", f"reported p={val} but recomputed p={recomputed_p:.4f}"


def extract_stats(records):
    stats = []
    sid = 0
    for rec in records:
        text = strip_citations(rec["text"])
        p_hits = [(m.group(1), m.group(2)) for m in P_RE.finditer(text)]
        p_rep = p_hits[0] if p_hits else None
        mean_sds = [(m.group(1), m.group(2)) for m in MEAN_SD_RE.finditer(text)]
        ns = [int(m.group(1)) for m in N_EQ_RE.finditer(text)]
        ci_m = CI_RE.search(text)
        ci = (ci_m.group(1), ci_m.group(2)) if ci_m else None
        base = {"anchor": rec["anchor"], "section": rec["section"],
                "sentence": rec["text"], "p_reported": p_rep,
                "ci_reported": ci}
        for m in T_RE.finditer(text):
            sid += 1
            stats.append({**base, "stat_id": f"S{sid:03d}", "kind": "t",
                          "df": float(m.group(1)), "value": m.group(2),
                          "mean_sds": mean_sds, "ns": ns})
        for m in F_RE.finditer(text):
            sid += 1
            stats.append({**base, "stat_id": f"S{sid:03d}", "kind": "F",
                          "df": (int(m.group(1)), int(m.group(2))),
                          "value": m.group(3), "mean_sds": mean_sds, "ns": ns})
        for m in CHI2_RE.finditer(text):
            sid += 1
            stats.append({**base, "stat_id": f"S{sid:03d}", "kind": "chi2",
                          "df": int(m.group(1)) if m.group(1) else None,
                          "value": m.group(2), "mean_sds": mean_sds, "ns": ns})
        for m in R_RE.finditer(text):
            if "r=" in text.replace(" ", "") or True:
                sid += 1
                stats.append({**base, "stat_id": f"S{sid:03d}", "kind": "r",
                              "value": m.group(1), "mean_sds": mean_sds, "ns": ns})
        for m in RATIO_RE.finditer(text):
            sid += 1
            stats.append({**base, "stat_id": f"S{sid:03d}", "kind": "ratio",
                          "ratio_name": m.group(1), "value": m.group(2),
                          "mean_sds": mean_sds, "ns": ns})
        for m in EST_SE_RE.finditer(text):
            sid += 1
            stats.append({**base, "stat_id": f"S{sid:03d}", "kind": "est_se",
                          "value": m.group(1), "se": m.group(2),
                          "mean_sds": mean_sds, "ns": ns})
        for m in PCT_COUNT_RE.finditer(text):
            sid += 1
            stats.append({**base, "stat_id": f"S{sid:03d}", "kind": "percentage",
                          "count": int(m.group(1)), "base_n": int(m.group(2)),
                          "value": m.group(3), "mean_sds": [], "ns": []})
        for m in COUNT_PCT_RE.finditer(text):
            sid += 1
            stats.append({**base, "stat_id": f"S{sid:03d}", "kind": "percentage_bare",
                          "count": int(m.group(1)), "value": m.group(2),
                          "mean_sds": [], "ns": []})
        if mean_sds and not any(s["anchor"] == rec["anchor"] and s["kind"] in ("t", "F")
                                for s in stats):
            for (mean_s, sd_s) in mean_sds:
                sid += 1
                stats.append({**base, "stat_id": f"S{sid:03d}", "kind": "mean_sd",
                              "value": mean_s, "sd": sd_s, "mean_sds": mean_sds, "ns": ns})
        if p_rep and not any(s["anchor"] == rec["anchor"] for s in stats):
            sid += 1
            stats.append({**base, "stat_id": f"S{sid:03d}", "kind": "p_only",
                          "value": p_rep[1], "mean_sds": mean_sds, "ns": ns})
    return stats


# --------------------------------------------------------------------------
# Reverse reconstruction: what the reported numbers imply.
# --------------------------------------------------------------------------

def welch_t(m1, s1, n1, m2, s2, n2):
    se = math.sqrt(s1 * s1 / n1 + s2 * s2 / n2)
    if se == 0:
        return float("nan"), float("nan"), float("nan")
    t = (m1 - m2) / se
    num = (s1 * s1 / n1 + s2 * s2 / n2) ** 2
    den = (s1 * s1 / n1) ** 2 / (n1 - 1) + (s2 * s2 / n2) ** 2 / (n2 - 1)
    df = num / den if den else float("nan")
    return t, df, se


def student_t(m1, s1, n1, m2, s2, n2):
    sp2 = ((n1 - 1) * s1 * s1 + (n2 - 1) * s2 * s2) / (n1 + n2 - 2)
    se = math.sqrt(sp2 * (1.0 / n1 + 1.0 / n2))
    if se == 0:
        return float("nan"), float("nan"), float("nan")
    return (m1 - m2) / se, float(n1 + n2 - 2), se


def grim_check(mean_str, n):
    """GRIM: for integer-valued data, mean*n must hit an integer within
    the rounding interval implied by the reported decimals."""
    try:
        mean = float(mean_str)
    except ValueError:
        return None
    if n is None or n <= 0:
        return None
    d = decimals(mean_str)
    half = 0.5 * (10 ** (-d))
    lo, hi = (mean - half) * n, (mean + half) * n
    k = math.ceil(lo - 1e-9)
    possible = k < hi - 1e-9 or abs(k - hi) < 1e-9
    return {"possible": bool(possible), "interval": (round(lo, 3), round(hi, 3)),
            "nearest_integer": k, "product": round(mean * n, 3)}


def reverse_stat(stat, ctx):
    """Recompute / reverse-reconstruct one statistic. Returns a record
    with verdict + arithmetic. Never guesses missing inputs."""
    out = {"stat_id": stat["stat_id"], "kind": stat["kind"],
           "anchor": stat["anchor"], "sentence": stat["sentence"],
           "reported": {}, "recomputed": {}, "arithmetic": "",
           "verdict": "cannot_recompute", "warnings": []}
    alpha = ctx["alpha"]
    kind = stat["kind"]
    p_rep = stat.get("p_reported")
    if p_rep:
        out["reported"]["p"] = f"{p_rep[0]}{p_rep[1]}"

    if kind == "t":
        df, val = stat["df"], float(stat["value"])
        out["reported"].update({"t": stat["value"], "df": df})
        p_rec = t_two_sided_p(abs(val), df)
        out["recomputed"]["p_from_t_df"] = round(p_rec, 6)
        out["recomputed"]["implied_n_student"] = int(df) + 2
        out["recomputed"]["implied_n_paired"] = int(df) + 1
        arith = f"t={val}, df={df:g} -> two-sided p={p_rec:.4f}; df implies n1+n2={int(df)+2} (Student) or n={int(df)+1} pairs (paired)"
        verdicts = []
        if p_rep:
            v, det = p_matches(p_rec, p_rep, alpha)
            verdicts.append(v)
            arith += f"; {det}"
        # summary -> t reconstruction when two mean±SD + two ns available
        ms, ns = stat.get("mean_sds") or [], stat.get("ns") or []
        pair_ns = ns if len(ns) >= 2 else (ctx["per_group_ns"][:2] if len(ctx["per_group_ns"]) >= 2 else [])
        if len(ms) >= 2 and len(pair_ns) >= 2:
            m1, s1 = float(ms[0][0]), float(ms[0][1])
            m2, s2 = float(ms[1][0]), float(ms[1][1])
            n1, n2 = pair_ns[0], pair_ns[1]
            ts, dfs, ses = student_t(m1, s1, n1, m2, s2, n2)
            tw, dfw, sew = welch_t(m1, s1, n1, m2, s2, n2)
            out["recomputed"].update({
                "t_student_from_summaries": round(ts, 4), "df_student": dfs,
                "p_student": round(t_two_sided_p(abs(ts), dfs), 6),
                "t_welch_from_summaries": round(tw, 4), "df_welch": round(dfw, 2),
                "p_welch": round(t_two_sided_p(abs(tw), dfw), 6)})
            arith += (f"; from summaries {m1}±{s1} (n={n1}) vs {m2}±{s2} (n={n2}): "
                      f"Student t={ts:.4f} (df={dfs:g}, p={t_two_sided_p(abs(ts), dfs):.4f}), "
                      f"Welch t={tw:.4f} (df={dfw:.1f}, p={t_two_sided_p(abs(tw), dfw):.4f})")
            if rounds_to(ts, stat["value"]) or rounds_to(tw, stat["value"]):
                verdicts.append("ok")
            else:
                p_best = t_two_sided_p(abs(ts), dfs)
                dec_rep = p_rep and parse_p(p_rep)[0] is not None and parse_p(p_rep)[0] < alpha
                verdicts.append("decision_error" if (p_rep and bool(dec_rep) != p_decision(p_best, alpha)) else "mismatch")
                arith += f"; reported t={stat['value']} matches neither Student nor Welch reconstruction"
            if abs(dfs - df) > 0.51 and abs(dfw - df) > 0.51:
                verdicts.append("mismatch")
                arith += f"; reported df={df:g} matches neither Student df={dfs:g} nor Welch df={dfw:.1f} for n={n1}/{n2}"
        out["arithmetic"] = arith
        out["verdict"] = _worst(verdicts) if verdicts else "cannot_recompute"

    elif kind == "F":
        d1, d2 = stat["df"]
        val = float(stat["value"])
        out["reported"].update({"F": stat["value"], "df": [d1, d2]})
        p_rec = f_upper_p(val, d1, d2)
        out["recomputed"].update({"p_from_F": round(p_rec, 6),
                                  "implied_k": d1 + 1, "implied_N": d2 + d1 + 1})
        arith = f"F({d1},{d2})={val} -> p={p_rec:.4f}; df implies k={d1+1} groups, N={d2+d1+1} (one-way layout)"
        verdicts = []
        if p_rep:
            v, det = p_matches(p_rec, p_rep, alpha)
            verdicts.append(v)
            arith += f"; {det}"
        if ctx["analyzed_n"]:
            exp_d2 = ctx["analyzed_n"] - (d1 + 1)
            if exp_d2 != d2:
                verdicts.append("mismatch")
                arith += f"; analyzed N={ctx['analyzed_n']} with k={d1+1} implies df_within={exp_d2}, not {d2}"
        if ctx["group_count"] and ctx["group_count"] != d1 + 1:
            verdicts.append("mismatch")
            arith += f"; stated group count={ctx['group_count']} implies df_between={ctx['group_count']-1}, not {d1}"
        out["arithmetic"] = arith
        out["verdict"] = _worst(verdicts) if verdicts else "ok"

    elif kind == "chi2":
        val = float(stat["value"])
        out["reported"].update({"chi2": stat["value"], "df": stat.get("df")})
        if stat.get("df"):
            p_rec = chi2_upper_p(val, stat["df"])
            out["recomputed"]["p_from_chi2"] = round(p_rec, 6)
            arith = f"chi2={val}, df={stat['df']} -> p={p_rec:.4f}"
            verdicts = []
            if p_rep:
                v, det = p_matches(p_rec, p_rep, alpha)
                verdicts.append(v)
                arith += f"; {det}"
            out["arithmetic"] = arith
            out["verdict"] = _worst(verdicts) if verdicts else "ok"
        else:
            out["arithmetic"] = "chi-square reported without df; p cannot be reverse-checked"
            out["verdict"] = "cannot_recompute"
            out["warnings"].append("df missing for chi-square")

    elif kind == "r":
        val = float(stat["value"])
        out["reported"]["r"] = stat["value"]
        n = (stat.get("ns") or [None])[0] or ctx["analyzed_n"]
        if n and n > 2 and abs(val) < 1:
            t = val * math.sqrt((n - 2) / (1 - val * val))
            p_rec = t_two_sided_p(abs(t), n - 2)
            out["recomputed"].update({"n_used": n, "t_from_r": round(t, 4),
                                      "p_from_r": round(p_rec, 6)})
            arith = f"r={val}, n={n} -> t={t:.4f} (df={n-2}), p={p_rec:.4f}"
            verdicts = []
            if p_rep:
                v, det = p_matches(p_rec, p_rep, alpha)
                verdicts.append(v)
                arith += f"; {det}"
            out["arithmetic"] = arith
            out["verdict"] = _worst(verdicts) if verdicts else "ok"
        else:
            out["arithmetic"] = "r reported without a usable n in its sentence or flow; significance cannot be reverse-checked"
            out["verdict"] = "cannot_recompute"

    elif kind == "ratio":
        val = float(stat["value"])
        out["reported"][stat["ratio_name"]] = stat["value"]
        ci = stat.get("ci_reported")
        if ci:
            lo, hi = float(ci[0]), float(ci[1])
            out["reported"]["ci95"] = [ci[0], ci[1]]
            if lo > 0 and hi > 0 and val > 0:
                mid_log = (math.log(lo) + math.log(hi)) / 2.0
                implied_est = math.exp(mid_log)
                se_log = (math.log(hi) - math.log(lo)) / (2 * 1.959964)
                z = math.log(val) / se_log if se_log else float("nan")
                p_rec = z_two_sided_p(z)
                out["recomputed"].update({
                    "implied_estimate_from_ci_midpoint": round(implied_est, 4),
                    "implied_se_log": round(se_log, 4),
                    "implied_z": round(z, 4), "implied_p": round(p_rec, 6)})
                arith = (f"{stat['ratio_name']}={val}, 95%CI [{lo}, {hi}]: log-midpoint implies estimate "
                         f"{implied_est:.3f}; CI width implies SE(log)={se_log:.4f}, z={z:.3f}, p={p_rec:.4f}")
                verdicts = []
                if not rounds_to(implied_est, stat["value"]):
                    verdicts.append("mismatch")
                    arith += f"; reported {stat['ratio_name']}={stat['value']} is not the CI log-midpoint (asymmetric on log scale)"
                includes_null = lo <= 1.0 <= hi
                if p_rep:
                    v, det = p_matches(p_rec, p_rep, alpha)
                    verdicts.append(v)
                    arith += f"; {det}"
                    pv, _ = parse_p(p_rep)
                    if pv is not None and (pv < alpha) == includes_null and p_rep[0] == "=":
                        verdicts.append("decision_error" if pv < alpha else "mismatch")
                        arith += f"; CI {'includes' if includes_null else 'excludes'} null 1.0 while reported p={p_rep[1]}"
                out["arithmetic"] = arith
                out["verdict"] = _worst(verdicts) if verdicts else "ok"
            else:
                out["arithmetic"] = "ratio CI has non-positive bound; log reconstruction impossible"
                out["verdict"] = "cannot_recompute"
        else:
            out["arithmetic"] = f"{stat['ratio_name']} reported without CI; precision cannot be reverse-checked"
            out["verdict"] = "cannot_recompute"
            out["warnings"].append("ratio estimate without CI")

    elif kind == "est_se":
        est, se = float(stat["value"]), float(stat["se"])
        out["reported"].update({"estimate": stat["value"], "se": stat["se"]})
        z = est / se if se else float("nan")
        p_rec = z_two_sided_p(z)
        lo, hi = est - 1.959964 * se, est + 1.959964 * se
        out["recomputed"].update({"z": round(z, 4), "p_from_est_se": round(p_rec, 6),
                                  "ci95_from_se": [round(lo, 4), round(hi, 4)]})
        arith = f"estimate={est}, SE={se} -> z={z:.3f}, p={p_rec:.4f}, 95%CI [{lo:.3f}, {hi:.3f}]"
        verdicts = []
        if p_rep:
            v, det = p_matches(p_rec, p_rep, alpha)
            verdicts.append(v)
            arith += f"; {det}"
        ci = stat.get("ci_reported")
        if ci:
            if rounds_to(lo, ci[0]) and rounds_to(hi, ci[1]):
                verdicts.append("ok")
            else:
                verdicts.append("mismatch")
                arith += f"; reported CI [{ci[0]}, {ci[1]}] does not match estimate±1.96*SE"
        out["arithmetic"] = arith
        out["verdict"] = _worst(verdicts) if verdicts else "ok"

    elif kind == "percentage":
        pct = 100.0 * stat["count"] / stat["base_n"]
        out["reported"].update({"count": stat["count"], "base": stat["base_n"],
                                "percent": stat["value"]})
        out["recomputed"]["percent"] = round(pct, 4)
        out["arithmetic"] = f"100*{stat['count']}/{stat['base_n']} = {pct:.2f}% (reported {stat['value']}%)"
        out["verdict"] = "ok" if rounds_to(pct, stat["value"]) else "mismatch"

    elif kind == "percentage_bare":
        out["reported"].update({"count": stat["count"], "percent": stat["value"]})
        bases = []
        for cand in [ctx["analyzed_n"], ctx["enrolled_n"]] + ctx["per_group_ns"] + ctx.get("table_ns", []):
            if cand and cand >= stat["count"]:
                bases.append(cand)
        matched = [b for b in set(bases) if rounds_to(100.0 * stat["count"] / b, stat["value"])]
        if matched:
            out["recomputed"]["matching_base"] = matched[0]
            out["arithmetic"] = f"{stat['count']}/{matched[0]} = {100.0*stat['count']/matched[0]:.2f}% matches reported {stat['value']}%"
            out["verdict"] = "ok"
        elif bases:
            b = bases[0]
            out["recomputed"]["percent_on_first_base"] = round(100.0 * stat["count"] / b, 4)
            out["arithmetic"] = (f"no stated base reproduces {stat['value']}% for count {stat['count']}; "
                                 f"on base {b}: {100.0*stat['count']/b:.2f}%")
            out["verdict"] = "mismatch"
        else:
            out["arithmetic"] = "percentage reported with count but no stated base anywhere; base cannot be verified"
            out["verdict"] = "cannot_recompute"
            out["warnings"].append("percentage without verifiable base")

    elif kind == "mean_sd":
        out["reported"].update({"mean": stat["value"], "sd": stat["sd"]})
        n = (stat.get("ns") or [None])[0] or ctx["analyzed_n"]
        integer_cue = bool(re.search(r"量表|总分|得分|评分|score|scale", stat["sentence"], re.I))
        if integer_cue and n:
            g = grim_check(stat["value"], n)
            out["recomputed"]["grim"] = g
            if g and not g["possible"]:
                out["arithmetic"] = (f"GRIM: integer-scale mean {stat['value']} with n={n} implies total in "
                                     f"{g['interval']}, which contains no integer (mean*n={g['product']})")
                out["verdict"] = "mismatch"
            else:
                out["arithmetic"] = f"GRIM: mean {stat['value']} x n={n} = {g['product']}; integer total {g['nearest_integer']} inside rounding interval {g['interval']}"
                out["verdict"] = "ok"
        else:
            out["arithmetic"] = "mean±SD recorded; no integer-scale cue + n pair in scope for GRIM, and no paired statistic to reconstruct"
            out["verdict"] = "cannot_recompute"

    elif kind == "p_only":
        out["reported"]["p"] = stat["value"]
        pol = sig_polarity(stat["sentence"])
        pv, _ = parse_p(p_rep) if p_rep else (None, False)
        if pol and pv is not None and p_rep[0] == "=":
            sig = pv < alpha
            if pol == "negated" and sig:
                out["arithmetic"] = f"wording is negated (no-significance) but reported p={stat['value']} < {alpha}"
                out["verdict"] = "decision_error"
            elif pol == "asserted" and not sig:
                out["arithmetic"] = f"wording asserts significance but reported p={stat['value']} >= {alpha}"
                out["verdict"] = "decision_error"
            else:
                out["arithmetic"] = f"significance wording ({pol}) coheres with p={stat['value']} at alpha={alpha}; no statistic/df to reverse-check further"
                out["verdict"] = "ok"
                out["warnings"].append("p reported without test statistic/df")
        else:
            out["arithmetic"] = "bare p-value without statistic, df or significance wording to reverse-check"
            out["verdict"] = "cannot_recompute"
            out["warnings"].append("p reported without test statistic/df")

    # significance-wording coherence for any stat carrying an exact p
    if kind in ("t", "F", "chi2", "r", "ratio", "est_se") and p_rep and p_rep[0] == "=":
        pol = sig_polarity(stat["sentence"])
        pv, _ = parse_p(p_rep)
        if pol and pv is not None:
            sig = pv < alpha
            if (pol == "negated" and sig) or (pol == "asserted" and not sig):
                out["verdict"] = "decision_error"
                out["arithmetic"] += (f"; significance wording is '{pol}' but reported p={p_rep[1]} "
                                       f"is {'significant' if sig else 'not significant'} at alpha={alpha} — wording/polarity collision")
    return out


def _worst(verdicts):
    order = {"decision_error": 3, "mismatch": 2, "cannot_recompute": 1, "ok": 0}
    return max(verdicts, key=lambda v: order.get(v, 0))


# --------------------------------------------------------------------------
# Design fingerprint + flow context (Hanzi-aware counts).
# --------------------------------------------------------------------------

GROUP_PATTERNS = [r"共\s*(\d+)\s*组", r"分为\s*(\d+)\s*组", r"(\d+)\s*组(?:间|学生|患者|受试者|样本)",
                  r"共\s*([零一二两三四五六七八九十]+)\s*组", r"分为\s*([零一二两三四五六七八九十]+)\s*组",
                  r"\b(\d+)\s*groups?\b"]
PER_GROUP_PATTERNS = [r"每组\s*(\d+)\s*(?:人|例|名)?", r"各组\s*(\d+)\s*(?:人|例|名)?",
                      r"每组\s*([零一二两三四五六七八九十百]+)\s*(?:人|例|名)",
                      r"n\s*=\s*(\d+)\s*(?:per group|/group|每组)"]
ENROLLED_PATTERNS = [r"共纳入\s*(\d+)", r"共入选\s*(\d+)", r"共招募\s*(\d+)", r"共选取\s*(\d+)",
                     r"共\s*(\d+)\s*(?:例|人|名)(?:学生|患者|受试者|参与者)?(?:纳入|入选|参加|参与)",
                     r"共纳入\s*([零一二两三四五六七八九十百千]+)",
                     r"\b(\d+)\s+(?:participants|patients|students)\s+(?:were\s+)?(?:enrolled|recruited)"]
EXCLUDED_PATTERNS = [r"剔除\s*(\d+)", r"排除\s*(\d+)", r"excluded\s*(\d+)"]
LOST_PATTERNS = [r"失访\s*(\d+)", r"脱落\s*(\d+)", r"退出\s*(\d+)", r"lost\s*(?:to follow-up\s*)?(\d+)"]
ANALYZED_PATTERNS = [r"最终纳入分析\s*(\d+)", r"纳入分析\s*(\d+)", r"完成(?:研究|干预|随访)?\s*(\d+)",
                     r"有效样本\s*(\d+)", r"analy[sz]ed\s*(\d+)"]


def first_count(text, patterns):
    hits = find_counts(text, patterns)
    return hits[0][0] if hits else None


def build_context(records, full_text):
    clean = strip_citations(full_text)
    alpha = 0.05
    m = re.search(r"(?:α|alpha|检验水准|显著性水平)\s*=\s*(0\.\d+)", clean, re.I)
    if m:
        alpha = float(m.group(1))
    per_group = []
    for rec in records:
        for v, _ in find_counts(strip_citations(rec["text"]), PER_GROUP_PATTERNS):
            if v not in per_group:
                per_group.append(v)
    # explicit per-group n= in results tables also count as group sizes
    group_ns_table = []
    for rec in records:
        if rec["section"] in ("results", "table") or rec["table_row"]:
            for mm in N_EQ_RE.finditer(rec["text"]):
                group_ns_table.append(int(mm.group(1)))
    ctx = {
        "alpha": alpha,
        "group_count": first_count(clean, GROUP_PATTERNS),
        "per_group_ns": per_group,
        "table_ns": group_ns_table,
        "enrolled_n": first_count(clean, ENROLLED_PATTERNS),
        "excluded_n": first_count(clean, EXCLUDED_PATTERNS),
        "lost_n": first_count(clean, LOST_PATTERNS),
        "analyzed_n": first_count(clean, ANALYZED_PATTERNS),
    }
    if ctx["analyzed_n"] is None and ctx["group_count"] and per_group:
        ctx["analyzed_n"] = ctx["group_count"] * per_group[0]
        ctx["analyzed_derived"] = f"{ctx['group_count']} groups x {per_group[0]} per group"
    return ctx


def find_sentences(records, regex, sections=None):
    out = []
    for rec in records:
        if sections and rec["section"] not in sections:
            continue
        if regex.search(rec["text"]):
            out.append(rec)
    return out


def polarity_sentences(records, neg_pats, pos_pats, sections=None):
    neg, pos = [], []
    for rec in records:
        if sections and rec["section"] not in sections:
            continue
        pol = polarity_of(rec["text"], neg_pats, pos_pats)
        if pol == "negated":
            neg.append(rec)
        elif pol == "asserted":
            pos.append(rec)
    return pos, neg


# --------------------------------------------------------------------------
# Checklist: 5 faces + argument chain. Every item resolves to a verdict.
# --------------------------------------------------------------------------

def run_checklist(records, full_text, stats, rev, ctx):
    items = []
    rev_by_kind = {}
    for r in rev:
        rev_by_kind.setdefault(r["kind"], []).append(r)

    def add(item_id, face, title, verdict, basis, anchors, fix="",
            missing="", severity="none", finding_type=""):
        items.append({"item_id": item_id, "face": face, "title": title,
                      "verdict": verdict, "basis": basis, "anchors": anchors,
                      "fix": fix, "missing_material": missing,
                      "severity": severity, "finding_type": finding_type})

    def sev_for(anchors, default="major"):
        secs = {a.split("§")[1].split(" ")[0] if "§" in a else "" for a in anchors}
        if secs & {"abstract", "conclusion"}:
            return "critical"
        return default

    has_methods = any(r["section"] == "methods" for r in records)
    has_results = any(r["section"] in ("results", "table") for r in records)

    # --- F1 design fingerprint: label vs conduct ---
    rand_pos, rand_neg = polarity_sentences(records, RAND_NEG, RAND_POS)
    label_rand = [r for r in rand_pos if r["section"] in ("abstract", "preamble", "conclusion")]
    conduct_neg = [r for r in rand_neg if r["section"] in ("methods", "limitations", "results")]
    if label_rand and conduct_neg:
        a = [label_rand[0]["anchor"], conduct_neg[0]["anchor"]]
        add("D1", "F1_design", "Design label vs conduct (randomization)",
            "problem",
            f"Label asserts randomization (\"{label_rand[0]['text'][:90]}\") but conduct text negates it (\"{conduct_neg[0]['text'][:90]}\"); polarity-aware scan: 非随机/自愿选择 is not randomization.",
            a, "Relabel the design to match conduct (self-selected / non-randomized comparison) and soften causal claims, or supply the actual randomization procedure.",
            severity=sev_for(a), finding_type="factual_error")
    elif rand_pos and not conduct_neg:
        add("D1", "F1_design", "Design label vs conduct (randomization)", "pass",
            "Randomization asserted and no conduct text negates it (polarity-aware scan).",
            [rand_pos[0]["anchor"]])
    elif conduct_neg and not rand_pos:
        add("D1", "F1_design", "Design label vs conduct (randomization)", "pass",
            "Non-random allocation is disclosed in conduct text and no randomization label is claimed.",
            [conduct_neg[0]["anchor"]])
    elif not has_methods:
        add("D1", "F1_design", "Design label vs conduct (randomization)", "cannot_judge",
            "No Methods section text was extractable, so label-conduct fit cannot be judged.",
            [], missing="Methods section text describing allocation")
    else:
        add("D1", "F1_design", "Design label vs conduct (randomization)", "cannot_judge",
            "Neither a randomization claim nor an allocation procedure was found; absence of reporting is not proof of failed randomization.",
            [], missing="allocation procedure statement in Methods")

    # --- F1 blinding conduct ---
    blind_pos, blind_neg = polarity_sentences(records, BLIND_NEG, BLIND_POS)
    blind_label = [r for r in blind_pos if r["section"] in ("abstract", "preamble")]
    blind_conduct_neg = [r for r in blind_neg if r["section"] in ("methods", "limitations")]
    if blind_label and blind_conduct_neg:
        a = [blind_label[0]["anchor"], blind_conduct_neg[0]["anchor"]]
        add("D2", "F1_design", "Blinding label vs conduct", "problem",
            f"Blinding label (\"{blind_label[0]['text'][:80]}\") collides with conduct text (\"{blind_conduct_neg[0]['text'][:80]}\").",
            a, "Correct the blinding label to match conduct or supply the blinding procedure.",
            severity="major", finding_type="factual_error")
    elif blind_neg and not blind_label:
        add("D2", "F1_design", "Blinding label vs conduct", "problem",
            f"Assessors/participants are stated unblinded (\"{blind_neg[0]['text'][:80]}\") with no blinding or bias-mitigation account; outcome assessment bias cannot be excluded.",
            [blind_neg[0]["anchor"]],
            "State who was blinded and how, or acknowledge unblinded assessment as a limitation with mitigation (e.g. blinded scoring).",
            severity="minor", finding_type="insufficient_evidence")
    elif blind_pos:
        add("D2", "F1_design", "Blinding label vs conduct", "pass",
            "Blinding is described and not contradicted by conduct text.",
            [blind_pos[0]["anchor"]])
    elif not has_methods:
        add("D2", "F1_design", "Blinding label vs conduct", "cannot_judge",
            "No Methods text extractable.", [], missing="Methods section text on blinding")
    else:
        add("D2", "F1_design", "Blinding label vs conduct", "cannot_judge",
            "Blinding is neither claimed nor described; cannot judge assessment bias from the record.",
            [], missing="blinding statement (who was blinded, how) or explicit unblinded declaration")

    # --- F1 comparator ---
    comp = find_sentences(records, re.compile(r"对照组|控制组|control\s+group|对照|comparator|安慰剂|placebo", re.I))
    comparative_claim = find_sentences(records, re.compile(r"优于|高于|低于|better than|superior|compared (with|to)", re.I),
                                       sections=("abstract", "conclusion", "results"))
    if comparative_claim and not comp:
        a = [comparative_claim[0]["anchor"]]
        add("D3", "F1_design", "Comparator for comparative claims", "problem",
            f"Comparative claim (\"{comparative_claim[0]['text'][:80]}\") but no comparator/control condition is described anywhere.",
            a, "Describe the comparator condition, or rewrite the claim as non-comparative.",
            severity=sev_for(a), finding_type="insufficient_evidence")
    elif comp:
        add("D3", "F1_design", "Comparator for comparative claims", "pass",
            "A comparator/control condition is described.", [comp[0]["anchor"]])
    elif not has_methods:
        add("D3", "F1_design", "Comparator for comparative claims", "cannot_judge",
            "No Methods text extractable.", [], missing="Methods description of groups/comparator")
    else:
        add("D3", "F1_design", "Comparator for comparative claims", "pass",
            "No comparative claim found that lacks a described comparator (scan of abstract/results/conclusion).", [])

    # --- F1 primary endpoint & outcome switching (claim tracing) ---
    primary = find_sentences(records, re.compile(r"主要(结局|终点|指标|结果)|primary\s+(outcome|endpoint)", re.I))
    abstract_claims = [r for r in records if r["section"] in ("abstract", "conclusion")
                       and (sig_polarity(r["text"]) == "asserted" or CAUSAL_RE.search(r["text"]))]
    if primary:
        ptxt = primary[0]["text"]
        # outcome name: text after 主要结局/主要指标 up to punctuation
        m = re.search(r"主要(?:结局|终点|指标|结果)(?:指标)?(?:为|是|:|：)?\s*([^，。；;]{2,20})", ptxt)
        outcome_name = m.group(1).strip() if m else ""
        primary_null = False
        for s in stats:
            if outcome_name and outcome_name[:4] in s["sentence"]:
                pv = s.get("p_reported")
                if pv and pv[0] == "=" and float(pv[1]) >= ctx["alpha"]:
                    primary_null = True
        core = re.sub(r"(量表)?(总分|评分|得分|指数)$", "", outcome_name) if outcome_name else ""
        headline_other = [r for r in abstract_claims
                          if core and core not in r["text"]]
        headline_same = [r for r in abstract_claims
                         if core and core in r["text"]]
        if primary_null and (headline_other or headline_same):
            head = (headline_same or headline_other)[0]
            a = [primary[0]["anchor"], head["anchor"]]
            kind = ("headlines the same construct as improved/significant" if headline_same
                    else "headlines a different outcome")
            add("D4", "F1_design", "Primary endpoint discipline / outcome switching", "problem",
                f"Prespecified primary outcome \"{outcome_name}\" is null in Results (p>=alpha), while the abstract/conclusion {kind} (\"{head['text'][:80]}\") — the headline contradicts or bypasses the null primary result (undisclosed outcome switching / selective emphasis).",
                a, "Report the primary outcome as the headline result with its null p; label other outcomes secondary/exploratory and remove significance language the primary test does not support.",
                severity="critical", finding_type="norm_issue")
        else:
            add("D4", "F1_design", "Primary endpoint discipline / outcome switching", "pass",
                f"Primary outcome stated (\"{outcome_name or ptxt[:60]}\") and no null-primary/positive-headline switch detected by claim tracing.",
                [primary[0]["anchor"]])
    elif abstract_claims and has_methods:
        add("D4", "F1_design", "Primary endpoint discipline / outcome switching", "problem",
            "Abstract/conclusion makes significance/causal claims but no primary outcome or hypothesis is prespecified in Methods; outcome-switching risk cannot be excluded.",
            [abstract_claims[0]["anchor"]],
            "Prespecify the primary outcome and hypothesis in Methods; mark all other outcomes secondary/exploratory.",
            severity="major", finding_type="insufficient_evidence")
    elif not has_methods:
        add("D4", "F1_design", "Primary endpoint discipline / outcome switching", "cannot_judge",
            "No Methods text extractable.", [], missing="Methods statement of primary outcome/hypothesis")
    else:
        add("D4", "F1_design", "Primary endpoint discipline / outcome switching", "cannot_judge",
            "No primary-outcome statement and no abstract significance claim found to trace.",
            [], missing="primary outcome statement, or confirmation the study is exploratory")

    # --- F1 unit of analysis / clustering ---
    cluster_cues = find_sentences(records, re.compile(r"整群|以班级为单位|以学校为单位|以病房为单位|cluster|班级为单位|按班级", re.I))
    cluster_handled = find_sentences(records, re.compile(r"混合效应|多水平|广义估计|GEE|mixed[-\s]?effects?|cluster[-\s]?robust|组内相关|ICC", re.I))
    indiv_tests = [s for s in stats if s["kind"] in ("t", "F", "chi2")]
    if cluster_cues and indiv_tests and not cluster_handled:
        a = [cluster_cues[0]["anchor"], indiv_tests[0]["anchor"]]
        add("D5", "F1_design", "Unit-of-analysis integrity (clustering)", "problem",
            f"Allocation/sampling is clustered (\"{cluster_cues[0]['text'][:80]}\") but analysis uses individual-level tests with no cluster handling (no mixed model/GEE/robust SE found); effective sample size is overstated.",
            a, "Re-analyze with cluster-appropriate methods (mixed model, GEE, or cluster-robust SE) and report the ICC/design effect.",
            severity="critical", finding_type="factual_error")
    elif cluster_cues and cluster_handled:
        add("D5", "F1_design", "Unit-of-analysis integrity (clustering)", "pass",
            "Clustering is present and a cluster-appropriate analysis is named.",
            [cluster_cues[0]["anchor"], cluster_handled[0]["anchor"]])
    elif not cluster_cues:
        add("D5", "F1_design", "Unit-of-analysis integrity (clustering)", "pass",
            "No clustering cue (整群/班级为单位/cluster) found in design text; individual-level analysis is not contradicted on this point.", [])
    else:
        add("D5", "F1_design", "Unit-of-analysis integrity (clustering)", "cannot_judge",
            "Clustering cue present but no analyzable test extracted to check handling.",
            [cluster_cues[0]["anchor"]], missing="analysis description for clustered data")

    # --- F2 variable definitions & cutpoint consistency ---
    cutpoints = {}
    for rec in records:
        # Latin variable token first (SAS>=50), else a Hanzi variable bounded
        # by punctuation/space -- the variable key must be identical across
        # locations or a real cutpoint conflict is missed.
        found = [(m.group(1), m.group(2)) for m in re.finditer(
            r"([A-Za-z][A-Za-z0-9\-]{1,11})\s*(?:≥|>=|>|＞)\s*(\d+(?:\.\d+)?)", rec["text"])]
        if not found:
            found = [(m.group(1), m.group(2)) for m in re.finditer(
                r"(?:^|[，。；;、\s（(])([\u4e00-\u9fff]{2,8}?)\s*(?:≥|>=|>|＞)\s*(\d+(?:\.\d+)?)", rec["text"])]
        for var, val in found:
            cutpoints.setdefault(var, []).append((val, rec["anchor"], rec["text"]))
    conflict = None
    for var, lst in cutpoints.items():
        vals = {v for v, _, _ in lst}
        if len(vals) > 1:
            conflict = (var, lst)
            break
    var_defs = find_sentences(records, re.compile(r"定义为|界定为|阳性标准|诊断标准|评分标准|量表|问卷|measured (with|by)|defined as", re.I))
    if conflict:
        var, lst = conflict
        a = [lst[0][1], lst[-1][1]]
        add("V1", "F2_variables", "Variable definition consistency (cutpoints)", "problem",
            f"Variable \"{var}\" carries two different cutpoints: " +
            "; ".join(f"≥{v} at {anc}" for v, anc, _ in lst) +
            ". Group membership — and any result stratified by it — differs under the two definitions.",
            a, "State one cutpoint everywhere, recompute affected entries, and note the correction.",
            severity="major", finding_type="factual_error")
    elif var_defs:
        add("V1", "F2_variables", "Variable definition consistency (cutpoints)", "pass",
            "Variable definitions/cutpoints found and no conflicting cutpoint for the same variable detected.",
            [var_defs[0]["anchor"]])
    elif not has_methods:
        add("V1", "F2_variables", "Variable definition consistency (cutpoints)", "cannot_judge",
            "No Methods text extractable.", [], missing="variable definitions (instrument, unit, coding, cutpoints)")
    else:
        add("V1", "F2_variables", "Variable definition consistency (cutpoints)", "cannot_judge",
            "No explicit variable definition (定义为/量表/defined as) found in Methods; definitions cannot be verified.",
            [], missing="definition, instrument, unit and coding for exposure/outcome/covariates")

    # --- F2 type-model match (ordinal outcome into t-test) ---
    ordinal_cues = find_sentences(records, re.compile(r"五级|四级|等级评分|李克特|Likert|满意度评分|序数|ordinal", re.I))
    t_stats = rev_by_kind.get("t", [])
    ordinal_t = [r for r in ordinal_cues if re.search(r"t\s*检验|t[-\s]?test", r["text"], re.I)] or \
                [s for s in stats if s["kind"] == "t" and re.search(r"满意度|等级|五级|Likert", s["sentence"], re.I)]
    if ordinal_cues and (ordinal_t or t_stats):
        anchor_src = ordinal_t[0]["anchor"] if ordinal_t else ordinal_cues[0]["anchor"]
        add("V2", "F2_variables", "Variable type vs model match", "problem",
            f"An ordinal outcome is present (\"{ordinal_cues[0]['text'][:80]}\") and is analyzed with a t-test, which treats ordered categories as interval data without justification.",
            [anchor_src],
            "Analyze ordinal outcomes with rank-based or ordinal models (e.g. Mann-Whitney / ordinal regression), or justify interval treatment explicitly.",
            severity="major", finding_type="factual_error")
    elif ordinal_cues:
        add("V2", "F2_variables", "Variable type vs model match", "pass",
            "Ordinal outcome present; no t-test applied to it detected.", [ordinal_cues[0]["anchor"]])
    else:
        add("V2", "F2_variables", "Variable type vs model match", "pass",
            "No ordinal-outcome cue found that is forced into an interval model.", [])

    # --- F2 missing data ---
    missing_cues = find_sentences(records, re.compile(r"缺失|missing|多重插补|插补|imputation|完整病例|complete[-\s]?case", re.I))
    flow_loss = (ctx["excluded_n"] or 0) + (ctx["lost_n"] or 0)
    if flow_loss > 0 and not missing_cues:
        add("V3", "F2_variables", "Missing-data handling", "problem",
            f"Flow shows {flow_loss} excluded/lost participants but no missing-data handling (mechanism, imputation, sensitivity) is described.",
            [], "Report missingness per variable/group, the assumed mechanism, and the handling method with a sensitivity analysis.",
            severity="minor", finding_type="insufficient_evidence")
    elif missing_cues:
        add("V3", "F2_variables", "Missing-data handling", "pass",
            "Missing-data handling is described.", [missing_cues[0]["anchor"]])
    elif ctx["enrolled_n"] is None:
        add("V3", "F2_variables", "Missing-data handling", "cannot_judge",
            "No enrollment/flow numbers extracted, so missingness cannot be assessed.",
            [], missing="participant flow counts and missing-data statement")
    else:
        add("V3", "F2_variables", "Missing-data handling", "pass",
            "No losses in the extracted flow and no missing-data contradiction detected.", [])

    # --- F3 test-structure match (paired vs independent) ---
    paired_cues = find_sentences(records, re.compile(r"干预前后|自身对照|配对|前后测|前测.*后测|pre[-\s]?post|paired|重复测量|repeated", re.I))
    indep_cues = find_sentences(records, re.compile(r"独立样本\s*t|两独立样本|independent[-\s]?samples?\s*t|组间比较采用.*t\s*检验", re.I))
    paired_test_cues = find_sentences(records, re.compile(r"配对\s*t|paired\s*t|重复测量方差分析|repeated[-\s]?measures\s*ANOVA|Wilcoxon", re.I))
    if paired_cues and indep_cues and not paired_test_cues:
        a = [paired_cues[0]["anchor"], indep_cues[0]["anchor"]]
        add("S1", "F3_methods", "Test-structure match (paired vs independent)", "problem",
            f"Design is paired/repeated (\"{paired_cues[0]['text'][:80]}\") but analysis names an independent-samples test (\"{indep_cues[0]['text'][:80]}\"); within-subject correlation is ignored and df/SE are wrong for the structure.",
            a, "Re-analyze with a paired/repeated-measures method (paired t, repeated-measures ANOVA, or mixed model) and report the within-subject correlation.",
            severity="critical", finding_type="factual_error")
    elif paired_cues and paired_test_cues:
        add("S1", "F3_methods", "Test-structure match (paired vs independent)", "pass",
            "Paired/repeated structure is matched by a paired/repeated analysis.",
            [paired_cues[0]["anchor"], paired_test_cues[0]["anchor"]])
    elif paired_cues and t_stats:
        # df fingerprint: paired df should be n-1, independent n1+n2-2
        add("S1", "F3_methods", "Test-structure match (paired vs independent)", "cannot_judge",
            "Paired/repeated design cue present and t statistics exist, but the test variant (paired vs independent) is not named; df fingerprint alone cannot settle it without per-analysis n.",
            [paired_cues[0]["anchor"]], missing="named test variant per analysis (paired vs independent) with per-analysis n")
    else:
        add("S1", "F3_methods", "Test-structure match (paired vs independent)", "pass",
            "No paired/repeated structure cue contradicted by an independent-samples analysis.", [])

    # --- F3 assumptions ---
    assump = find_sentences(records, re.compile(r"正态性|方差齐性|Shapiro|Levene|normality|homogeneity|假设检验|残差", re.I))
    if t_stats or rev_by_kind.get("F"):
        if assump:
            add("S2", "F3_methods", "Assumption checks", "pass",
                "Assumption diagnostics are reported.", [assump[0]["anchor"]])
        else:
            add("S2", "F3_methods", "Assumption checks", "problem",
                "Parametric tests (t/F) are reported with no normality/variance diagnostics or robustness check anywhere in the record; the assumption basis is unverifiable.",
                [t_stats[0]["anchor"]] if t_stats else [],
                "Report assumption diagnostics (e.g. Shapiro-Wilk/Levene or residual checks) or a nonparametric/robust sensitivity analysis.",
                severity="minor", finding_type="insufficient_evidence")
    else:
        add("S2", "F3_methods", "Assumption checks", "not_checked",
            "No parametric t/F statistic extracted, so assumption checking has nothing to attach to.", [])

    # --- F3 multiplicity ---
    p_count = sum(1 for s in stats if s.get("p_reported"))
    corr_pos, corr_neg = polarity_sentences(records, CORR_NEG, CORR_POS)
    if p_count >= 4 and corr_neg:
        a = [corr_neg[0]["anchor"]]
        add("S3", "F3_methods", "Multiplicity control", "problem",
            f"{p_count} p-values are reported and the text states no correction was applied (\"{corr_neg[0]['text'][:80]}\"; polarity-aware: 未校正 is not corrected). Highlighted borderline results carry inflated false-positive risk.",
            a, "Prespecify a primary test family or apply a stated correction (Bonferroni/Holm/FDR); label uncorrected tests exploratory.",
            severity="major", finding_type="norm_issue")
    elif p_count >= 4 and corr_pos:
        add("S3", "F3_methods", "Multiplicity control", "pass",
            f"{p_count} p-values reported with a named multiplicity correction.",
            [corr_pos[0]["anchor"]])
    elif p_count >= 4:
        add("S3", "F3_methods", "Multiplicity control", "problem",
            f"{p_count} p-values are reported with no multiplicity strategy named anywhere; confirmatory reading of the highlighted results is not supported.",
            [], "Name a multiplicity strategy (primary family / correction) or label the tests exploratory.",
            severity="major", finding_type="insufficient_evidence")
    elif p_count > 0:
        add("S3", "F3_methods", "Multiplicity control", "pass",
            f"Only {p_count} p-value(s) extracted; multiplicity exposure is low and no uncorrected-highlight pattern detected.", [])
    else:
        add("S3", "F3_methods", "Multiplicity control", "not_checked",
            "No p-values extracted; multiplicity cannot be assessed.", [])

    # --- F3 statistic -> p reverse reconstruction ---
    stat_kinds = [r for r in rev if r["kind"] in ("t", "F", "chi2", "r", "est_se")]
    dec_errs = [r for r in stat_kinds if r["verdict"] == "decision_error"]
    mism = [r for r in stat_kinds if r["verdict"] == "mismatch"]
    if dec_errs:
        r0 = dec_errs[0]
        add("S4", "F3_methods", "Statistic-to-p reverse reconstruction", "problem",
            f"{len(dec_errs)} statistic(s) reverse to a p on the opposite side of alpha={ctx['alpha']} from the reported claim. First: {r0['stat_id']} at {r0['anchor']}: {r0['arithmetic']}",
            [r["anchor"] for r in dec_errs],
            "Correct the statistic/p pair to the recomputed values, or supply the analysis output that produced the reported pair; withdraw any significance claim the recomputation does not support.",
            severity=sev_for([r["anchor"] for r in dec_errs]), finding_type="factual_error")
    elif mism:
        r0 = mism[0]
        add("S4", "F3_methods", "Statistic-to-p reverse reconstruction", "problem",
            f"{len(mism)} statistic(s) do not reverse to their reported p/df within rounding tolerance. First: {r0['stat_id']} at {r0['anchor']}: {r0['arithmetic']}",
            [r["anchor"] for r in mism],
            "Correct the mismatched statistic/p/df values to the recomputed ones or supply the originating output.",
            severity="major", finding_type="factual_error")
    elif stat_kinds:
        ok_n = sum(1 for r in stat_kinds if r["verdict"] == "ok")
        add("S4", "F3_methods", "Statistic-to-p reverse reconstruction", "pass",
            f"{ok_n}/{len(stat_kinds)} statistic(s) reverse to their reported p/df within rounding tolerance; none flips a significance decision.",
            [stat_kinds[0]["anchor"]])
    else:
        add("S4", "F3_methods", "Statistic-to-p reverse reconstruction", "not_checked",
            "No t/F/chi-square/r statistic with df was extracted to reverse-check.", [])

    # --- F3 summary -> statistic reconstruction ---
    summ = [r for r in rev if r["kind"] == "t" and "t_student_from_summaries" in r.get("recomputed", {})]
    summ_bad = [r for r in summ if r["verdict"] in ("mismatch", "decision_error")]
    if summ_bad:
        r0 = summ_bad[0]
        add("S5", "F3_methods", "Summary-to-statistic reconstruction (means/SD/n -> t)", "problem",
            f"Reported t does not reconstruct from the manuscript's own means/SDs/ns. {r0['stat_id']} at {r0['anchor']}: {r0['arithmetic']}",
            [r["anchor"] for r in summ_bad],
            "Correct t (and p) to the value reconstructed from the reported summaries, or supply the analysis output; do not keep a significance claim the summaries contradict.",
            severity=sev_for([r["anchor"] for r in summ_bad]), finding_type="factual_error")
    elif summ:
        add("S5", "F3_methods", "Summary-to-statistic reconstruction (means/SD/n -> t)", "pass",
            f"{len(summ)} t statistic(s) reconstruct from reported means/SDs/ns (Student or Welch) within rounding tolerance.",
            [summ[0]["anchor"]])
    else:
        add("S5", "F3_methods", "Summary-to-statistic reconstruction (means/SD/n -> t)", "not_checked",
            "No t statistic co-occurs with two mean±SD pairs and group ns, so summary-level reconstruction has no input.", [])

    # --- F4 a priori sample size ---
    ss_cues = find_sentences(records, re.compile(r"样本量估算|样本量计算|样本量确定|效能分析|把握度|power\s*analysis|sample\s*size\s*(calculation|estimation)|G\*Power|PASS\s*软件", re.I))
    ss_weak = find_sentences(records, re.compile(r"样本量根据经验|根据经验确定|经验确定样本|recruited as many|尽可能多", re.I))
    posthoc = find_sentences(records, re.compile(r"事后.*(效能|power)|观察效能|post[-\s]?hoc\s*power|observed\s*power", re.I))
    if posthoc:
        add("N1", "F4_sample", "A priori sample-size justification", "problem",
            f"Post-hoc/observed power is used as justification (\"{posthoc[0]['text'][:80]}\"); observed power is a monotone transform of the p-value and cannot validate the sample size.",
            [posthoc[0]["anchor"]],
            "Remove the post-hoc power argument; report the a priori calculation (effect source, alpha, power, attrition) or frame interpretation by CI precision.",
            severity="major", finding_type="factual_error")
    elif ss_cues:
        add("N1", "F4_sample", "A priori sample-size justification", "pass",
            "An a priori sample-size/power calculation is described.", [ss_cues[0]["anchor"]])
    elif ss_weak:
        add("N1", "F4_sample", "A priori sample-size justification", "problem",
            f"Sample size rests on experience/convenience (\"{ss_weak[0]['text'][:80]}\") with no effect-size basis, alpha/power settings, or attrition allowance; adequacy cannot be judged and precision claims are unsupported.",
            [ss_weak[0]["anchor"]],
            "Report the a priori calculation inputs (effect size + source, alpha, power, allocation, attrition) or declare the study exploratory and interpret by CI width.",
            severity="minor", finding_type="insufficient_evidence")
    elif has_methods:
        add("N1", "F4_sample", "A priori sample-size justification", "problem",
            "No sample-size calculation or power basis is reported in Methods; 'not reported' is graded as a reporting gap, not as proof the size is wrong.",
            [], "Report the sample-size basis (effect source, alpha, power, attrition) or state the exploratory framing.",
            severity="minor", finding_type="insufficient_evidence")
    else:
        add("N1", "F4_sample", "A priori sample-size justification", "cannot_judge",
            "No Methods text extractable.", [], missing="sample-size calculation statement")

    # --- F4 flow arithmetic ---
    enr, exc, lost, ana = ctx["enrolled_n"], ctx["excluded_n"], ctx["lost_n"], ctx["analyzed_n"]
    if enr is not None and ana is not None and (exc is not None or lost is not None):
        expected = enr - (exc or 0) - (lost or 0)
        if expected == ana:
            add("N2", "F4_sample", "Sample-flow arithmetic", "pass",
                f"Flow reconciles: enrolled {enr} - excluded {exc or 0} - lost {lost or 0} = {expected} = analyzed {ana}.", [])
        else:
            add("N2", "F4_sample", "Sample-flow arithmetic", "problem",
                f"Flow does not reconcile: enrolled {enr} - excluded {exc or 0} - lost {lost or 0} = {expected}, but analyzed N is reported as {ana} (difference {ana - expected}).",
                [], "Reconcile the flow numbers (per-group enrolled/excluded/lost/analyzed) so the arithmetic closes, and explain any remaining difference.",
                severity="major", finding_type="factual_error")
    elif ctx["group_count"] and ctx["per_group_ns"] and ana is not None:
        total = ctx["group_count"] * ctx["per_group_ns"][0]
        if total == ana:
            add("N2", "F4_sample", "Sample-flow arithmetic", "pass",
                f"Group arithmetic reconciles: {ctx['group_count']} groups x {ctx['per_group_ns'][0]} = {total} = analyzed N.", [])
        else:
            add("N2", "F4_sample", "Sample-flow arithmetic", "problem",
                f"Group arithmetic does not reconcile: {ctx['group_count']} groups x {ctx['per_group_ns'][0]} per group = {total}, but analyzed N is {ana}.",
                [], "Reconcile per-group and total Ns across text, flow and tables.",
                severity="major", finding_type="factual_error")
    elif enr is None and ana is None:
        add("N2", "F4_sample", "Sample-flow arithmetic", "cannot_judge",
            "No enrollment or analyzed-N statement could be extracted (Hanzi-glued and Chinese-numeral counts were scanned).",
            [], missing="participant flow counts (enrolled / excluded / lost / analyzed, per group)")
    else:
        add("N2", "F4_sample", "Sample-flow arithmetic", "cannot_judge",
            f"Partial flow only (enrolled={enr}, excluded={exc}, lost={lost}, analyzed={ana}); the chain cannot be closed from the record.",
            [], missing="complete flow counts so enrolled - excluded - lost = analyzed can be checked")

    # --- F4 df-implied N vs reported N ---
    df_conflicts = []
    for r in rev:
        recd = r.get("recomputed", {})
        if r["kind"] == "F" and ana is not None and recd.get("implied_N") not in (None, ana):
            df_conflicts.append((r, f"F df implies N={recd['implied_N']} but analyzed N={ana}"))
        if r["kind"] == "t" and ana is not None:
            implied = {recd.get("implied_n_student"), recd.get("implied_n_paired")}
            # only flag when neither reading can be a subset analysis of ana
            if implied and ana not in implied and all(v and v > ana for v in implied if v):
                df_conflicts.append((r, f"t df implies n={sorted(v for v in implied if v)} exceeding analyzed N={ana}"))
    if df_conflicts:
        r0, det = df_conflicts[0]
        add("N3", "F4_sample", "df-implied N vs reported N", "problem",
            f"Degrees of freedom reverse to a sample size the manuscript does not report: {det} ({r0['stat_id']} at {r0['anchor']}: {r0['arithmetic']})",
            [r["anchor"] for r, _ in df_conflicts],
            "Correct the df (or the reported N) so df-implied and stated sample sizes agree; if a subset analysis explains it, state the subset n.",
            severity="major", finding_type="factual_error")
    elif ana is not None and any(r["kind"] in ("t", "F") for r in rev):
        add("N3", "F4_sample", "df-implied N vs reported N", "pass",
            f"No df-implied N contradicts the analyzed N={ana} (subset analyses remain possible where df implies a smaller n).", [])
    else:
        add("N3", "F4_sample", "df-implied N vs reported N", "not_checked",
            "No analyzed N or no df-bearing statistic extracted; df fingerprint has nothing to compare against.", [])

    # --- F5 CI reverse reconstruction (width -> SE -> p; log symmetry) ---
    ci_stats = [r for r in rev if r["kind"] in ("ratio", "est_se")]
    ci_bad = [r for r in ci_stats if r["verdict"] in ("mismatch", "decision_error")]
    ci_coherence_bad = []
    for s in stats:
        ci = s.get("ci_reported")
        pv = s.get("p_reported")
        if ci and pv and pv[0] == "=" and s["kind"] not in ("ratio", "est_se"):
            lo, hi = float(ci[0]), float(ci[1])
            null = 0.0
            includes = lo <= null <= hi
            sig = float(pv[1]) < ctx["alpha"]
            if sig == includes:
                ci_coherence_bad.append(s)
    if ci_bad or ci_coherence_bad:
        parts, anchors = [], []
        if ci_bad:
            parts.append(f"{ci_bad[0]['stat_id']} at {ci_bad[0]['anchor']}: {ci_bad[0]['arithmetic']}")
            anchors += [r["anchor"] for r in ci_bad]
        if ci_coherence_bad:
            s0 = ci_coherence_bad[0]
            parts.append(f"{s0['stat_id']} at {s0['anchor']}: 95%CI {s0['ci_reported']} and p={s0['p_reported'][1]} disagree on the null")
            anchors.append(s0["anchor"])
        add("R1", "F5_reporting", "CI reverse reconstruction & p/CI coherence", "problem",
            "CI does not reverse to its reported estimate/p: " + " | ".join(parts),
            anchors,
            "Identify which of estimate/CI/p is wrong and correct it (CI width, log-midpoint and implied p are shown); if CI and p come from different methods, state both methods.",
            severity=sev_for(anchors), finding_type="factual_error")
    elif ci_stats or any(s.get("ci_reported") for s in stats):
        add("R1", "F5_reporting", "CI reverse reconstruction & p/CI coherence", "pass",
            "Reported CIs reverse to their estimates/p-values within rounding tolerance (width->SE->p and, for ratios, log-midpoint).",
            [ci_stats[0]["anchor"]] if ci_stats else [])
    else:
        add("R1", "F5_reporting", "CI reverse reconstruction & p/CI coherence", "not_checked",
            "No CI-bearing statistic extracted; CI reconstruction has no input.", [])

    # --- F5 effect/CI/exact-p completeness ---
    bare_p = [r for r in rev if r["kind"] == "p_only"]
    ratio_no_ci = [r for r in rev if r["kind"] == "ratio" and r["verdict"] == "cannot_recompute"]
    if bare_p or ratio_no_ci:
        anchors = [r["anchor"] for r in (bare_p + ratio_no_ci)[:4]]
        add("R2", "F5_reporting", "Effect size + CI + exact p completeness", "problem",
            f"{len(bare_p)} bare p-value(s) without statistic/df and {len(ratio_no_ci)} ratio estimate(s) without CI; readers cannot verify magnitude, precision, or the test behind the p.",
            anchors,
            "Report each result as effect estimate + 95%CI + named test with statistic and df + exact p.",
            severity="minor", finding_type="norm_issue")
    elif stats:
        add("R2", "F5_reporting", "Effect size + CI + exact p completeness", "pass",
            "Extracted results carry statistic/df or CI information sufficient for reverse checking.", [stats[0]["anchor"]])
    else:
        add("R2", "F5_reporting", "Effect size + CI + exact p completeness", "not_checked",
            "No statistics extracted; reporting completeness cannot be assessed.", [])

    # --- F5 percentages ---
    pct = [r for r in rev if r["kind"] in ("percentage", "percentage_bare")]
    pct_bad = [r for r in pct if r["verdict"] == "mismatch"]
    if pct_bad:
        add("R3", "F5_reporting", "Percentage / count recomputation", "problem",
            f"{len(pct_bad)} percentage(s) do not recompute from their counts. First: {pct_bad[0]['stat_id']} at {pct_bad[0]['anchor']}: {pct_bad[0]['arithmetic']}",
            [r["anchor"] for r in pct_bad],
            "Correct the percentages to the recomputed values and always print count/base beside a percentage.",
            severity="minor", finding_type="factual_error")
    elif pct:
        add("R3", "F5_reporting", "Percentage / count recomputation", "pass",
            f"{len(pct)} percentage(s) recompute from their counts/bases within rounding tolerance.", [pct[0]["anchor"]])
    else:
        add("R3", "F5_reporting", "Percentage / count recomputation", "not_checked",
            "No count-percentage pair extracted.", [])

    # --- F5 GRIM granularity ---
    grim = [r for r in rev if r["kind"] == "mean_sd" and "grim" in r.get("recomputed", {})]
    grim_bad = [r for r in grim if r["verdict"] == "mismatch"]
    if grim_bad:
        add("R4", "F5_reporting", "Mean granularity (GRIM)", "problem",
            f"Integer-scale mean(s) are arithmetically impossible for the stated n: {grim_bad[0]['stat_id']} at {grim_bad[0]['anchor']}: {grim_bad[0]['arithmetic']}",
            [r["anchor"] for r in grim_bad],
            "Correct the mean (or the n); an integer total must exist inside the rounding interval — supply the raw totals if the scale is not integer-valued.",
            severity="major", finding_type="factual_error")
    elif grim:
        add("R4", "F5_reporting", "Mean granularity (GRIM)", "pass",
            f"{len(grim)} integer-scale mean(s) pass GRIM granularity for their n.", [grim[0]["anchor"]])
    else:
        add("R4", "F5_reporting", "Mean granularity (GRIM)", "not_checked",
            "No integer-scale mean with a usable n extracted; GRIM has no input.", [])

    # --- F5 significance wording polarity ---
    wording_bad = [r for r in rev if r["verdict"] == "decision_error" and "wording" in r.get("arithmetic", "")]
    if wording_bad:
        add("R5", "F5_reporting", "Significance wording vs p (polarity)", "problem",
            f"Significance wording contradicts its own p-value (negation resolved before substring matching): {wording_bad[0]['stat_id']} at {wording_bad[0]['anchor']}: {wording_bad[0]['arithmetic']}",
            [r["anchor"] for r in wording_bad],
            "Make the wording match the p-value (or correct the p); never pair 无统计学意义 with p<alpha or 显著 with p>=alpha.",
            severity=sev_for([r["anchor"] for r in wording_bad]), finding_type="factual_error")
    elif any(s.get("p_reported") for s in stats):
        add("R5", "F5_reporting", "Significance wording vs p (polarity)", "pass",
            "Significance wording (including negated forms 无显著/不显著) coheres with reported p-values at the stated alpha.", [])
    else:
        add("R5", "F5_reporting", "Significance wording vs p (polarity)", "not_checked",
            "No p-bearing sentence extracted for wording coherence.", [])

    # --- F5 cross-location numeric collisions (abstract vs results totals) ---
    totals_by_section = {}
    for rec in records:
        for v, _ in find_counts(strip_citations(rec["text"]), ENROLLED_PATTERNS + ANALYZED_PATTERNS):
            totals_by_section.setdefault(rec["section"], set()).add(v)
    distinct_totals = set()
    for vs in totals_by_section.values():
        distinct_totals |= vs
    if len(distinct_totals) > 2:
        add("R6", "F5_reporting", "Cross-location numeric consistency", "problem",
            f"Total-N statements across locations disagree beyond an enrolled/analyzed pair: {sorted(distinct_totals)} by section { {k: sorted(v) for k, v in totals_by_section.items()} }.",
            [], "Make every total-N statement (abstract, flow, text, tables) refer to the same defined population, or label enrolled vs analyzed explicitly at each location.",
            severity="major", finding_type="factual_error")
    elif distinct_totals:
        add("R6", "F5_reporting", "Cross-location numeric consistency", "pass",
            f"Total-N statements form a coherent set {sorted(distinct_totals)} (enrolled/analyzed pair at most).", [])
    else:
        add("R6", "F5_reporting", "Cross-location numeric consistency", "not_checked",
            "No total-N statements extracted across locations.", [])

    # --- F5 norms: ethics / registration statements ---
    ethics = find_sentences(records, re.compile(r"伦理|ethics|IRB|知情同意|informed consent", re.I))
    registration = find_sentences(records, re.compile(r"注册号|临床试验注册|ChiCTR|ClinicalTrials|注册中心|trial registration", re.I))
    trial_like = bool(rand_pos or label_rand)
    if trial_like and not ethics and not registration:
        add("R7", "F5_reporting", "Reporting norms (ethics / registration)", "problem",
            "The study presents as a trial/intervention but no ethics-approval, informed-consent, or trial-registration statement was found in the provided text.",
            [], "Add the ethics approval (committee + number), informed-consent statement, and trial registration identifier, or state why registration does not apply.",
            severity="minor", finding_type="norm_issue")
    elif ethics or registration:
        add("R7", "F5_reporting", "Reporting norms (ethics / registration)", "pass",
            "Ethics/consent/registration statements are present.",
            [(ethics or registration)[0]["anchor"]])
    else:
        add("R7", "F5_reporting", "Reporting norms (ethics / registration)", "cannot_judge",
            "No trial presentation detected and no ethics/registration statement found; applicability cannot be judged from the record.",
            [], missing="ethics/consent statement, or confirmation the design needs none")

    # --- Argument chain: causal / scope calibration via claim tracing ---
    causal_claims = [r for r in records if r["section"] in ("abstract", "conclusion", "discussion")
                     and CAUSAL_RE.search(r["text"])]
    design_weak = bool(conduct_neg) or not rand_pos
    absence_claims = [r for r in records if re.search(r"无影响|没有影响|无效|no effect|no difference|证明.*无", r["text"], re.I)]
    wide_ci_absence = []
    for s in stats:
        ci = s.get("ci_reported")
        if ci and absence_claims:
            lo, hi = float(ci[0]), float(ci[1])
            if lo <= 0 <= hi and (hi - lo) > 0:
                wide_ci_absence.append(s)
    if causal_claims and design_weak:
        a = [causal_claims[0]["anchor"]]
        if conduct_neg:
            a.append(conduct_neg[0]["anchor"])
        add("A1", "argument_chain", "Causal & scope calibration of conclusions", "problem",
            f"Causal conclusion language (\"{causal_claims[0]['text'][:80]}\") rests on a design whose conduct does not support causal identification (non-randomized / no randomization basis found). Claim tracing: the headline claim has no valid backward chain to a causal design.",
            a, "Rewrite conclusions in associational language scoped to the studied population, or supply a design basis that supports causation.",
            severity="critical", finding_type="factual_error")
    elif absence_claims and wide_ci_absence:
        add("A1", "argument_chain", "Causal & scope calibration of conclusions", "problem",
            f"Absence claim (\"{absence_claims[0]['text'][:80]}\") rests on a non-significant result whose CI still includes meaningful effects; absence of evidence is stated as evidence of absence.",
            [absence_claims[0]["anchor"], wide_ci_absence[0]["anchor"]],
            "Replace with 'no statistically significant effect was detected' plus the CI bound on effects not excluded.",
            severity="major", finding_type="factual_error")
    elif causal_claims and rand_pos:
        add("A1", "argument_chain", "Causal & scope calibration of conclusions", "pass",
            "Causal language is backed by a randomized design basis in the record (scope/population wording still read against Methods by the agent).",
            [causal_claims[0]["anchor"], rand_pos[0]["anchor"]])
    elif not causal_claims and not absence_claims:
        add("A1", "argument_chain", "Causal & scope calibration of conclusions", "pass",
            "No causal or absence-of-effect overclaim detected in abstract/discussion/conclusion by claim tracing.", [])
    else:
        add("A1", "argument_chain", "Causal & scope calibration of conclusions", "cannot_judge",
            "Causal/absence wording present but design basis is ambiguous in the extracted record.",
            [causal_claims[0]["anchor"]] if causal_claims else [],
            missing="design conduct details needed to judge causal warrant")

    # --- Six coverage classes ---
    coverage = {
        "method_design": {"status": "checked", "scope": "D1-D5 design fingerprint + S1 structure match"},
        "statistical_reporting": {"status": "checked", "scope": "S3-S5 + R1-R6 reverse reconstruction"},
        "argument_chain": {"status": "checked", "scope": "A1 claim tracing from abstract/conclusion backwards"},
        "factual_verification": {"status": "checked", "scope": "numeric facts recomputed (percentages, flow, GRIM, df fingerprints)"},
        "citation_support": {"status": "not_applicable" if not re.search(r"\[\d+\]|参考文献|references", full_text, re.I) else "checked",
                             "scope": "citations checked only where a cited basis carries a methods claim (e.g. effect-size source); full claim-source audit is out of this skill's scope and is not silently passed"},
        "academic_norms": {"status": "checked", "scope": "R7 ethics/registration + D4 endpoint discipline + S3 multiplicity norms"},
    }
    return items, coverage


# --------------------------------------------------------------------------
# Payload assembly, contract filling, artifacts, agent flat file.
# --------------------------------------------------------------------------

ALIASES = {
    "review_report": ["audit_report", "report", "report_markdown"],
    "audit_report": ["review_report", "report"],
    "report": ["review_report", "report_markdown"],
    "report_markdown": ["review_report", "report"],
    "findings": ["issue_list", "issues", "review_findings"],
    "issue_list": ["findings", "issues"],
    "issues": ["findings", "issue_list"],
    "review_findings": ["findings"],
    "evidence_basis": ["evidence", "basis_and_boundaries", "evidence_and_boundaries"],
    "evidence_and_boundaries": ["evidence_basis"],
    "basis_and_boundaries": ["evidence_basis"],
    "result_status": ["status"],
    "coverage_checklist": ["coverage"],
    "coverage": ["coverage_checklist"],
    "recomputation_record": ["recomputation", "reverse_reconstruction"],
    "recomputation": ["recomputation_record"],
    "uncertainties": ["uncertainty", "uncertainty_and_limits"],
    "author_action_list": ["corrections", "action_list"],
    "corrections": ["author_action_list"],
    "summary": ["audit_summary"],
    "audit_summary": ["summary"],
    "checklist": ["review_checklist", "checklist_items"],
    "review_checklist": ["checklist"],
    "statistics_inventory": ["statistics_ledger", "stats_ledger"],
    "statistics_ledger": ["statistics_inventory"],
    "unchecked_items": ["not_checked_items"],
    "pending_review_items": ["cannot_judge_items", "items_pending_review"],
}


def contract_fields(case):
    c = (case or {}).get("output_contract") or []
    fields = []
    if isinstance(c, dict):
        fields = list(c.keys())
    elif isinstance(c, list):
        for f in c:
            if isinstance(f, str):
                fields.append(f)
            elif isinstance(f, dict):
                for k in ("name", "field", "key", "id"):
                    if f.get(k):
                        fields.append(str(f[k]))
                        break
    return fields


def _tokens(s):
    return set(re.findall(r"[a-z0-9]+|[\u4e00-\u9fff]", str(s).lower().replace("_", " ")))


def fill_contract(payload, fields):
    filled, missing = {}, []
    for f in fields:
        val = None
        if f in payload and payload[f] is not None:
            val = payload[f]
        else:
            for a in ALIASES.get(f, []):
                if a in payload and payload[a] is not None:
                    val = payload[a]
                    break
        if val is None:
            ft = _tokens(f)
            best, bs = None, 0.0
            for k, v in payload.items():
                if v is None:
                    continue
                kt = _tokens(k)
                sc = len(ft & kt) / max(1, len(ft))
                if sc > bs:
                    best, bs = k, sc
            if bs >= 0.6:
                val = payload[best]
        filled[f] = val
        if val is None:
            missing.append(f)
    return filled, missing


def load_case(case_path):
    try:
        return json.loads(Path(case_path).read_text(encoding="utf-8"))
    except Exception:
        return {"case_id": None, "output_contract": []}


def build_payload(case, records, stats, rev, items, coverage, ctx,
                  uncertainties, change_records, sources_inv):
    findings = []
    for it in items:
        if it["verdict"] == "problem":
            findings.append({
                "finding_id": f"F-{it['item_id']}", "item_id": it["item_id"],
                "face": it["face"], "title": it["title"],
                "finding_type": it["finding_type"] or "insufficient_evidence",
                "severity": it["severity"], "severity_grade": {"critical": "S1", "major": "S2", "minor": "S3", "advisory": "S4"}.get(it["severity"], "S3"),
                "locations": it["anchors"], "location": it["anchors"][0] if it["anchors"] else "manuscript-wide (see basis)",
                "basis": it["basis"], "evidence": it["basis"],
                "fix": it["fix"], "correction": it["fix"], "suggestion": it["fix"],
                "verdict": "problem"})
    stat_findings = []
    for r in rev:
        if r["verdict"] in ("decision_error", "mismatch"):
            load_bearing = r["section"] in ("abstract", "conclusion") or r["verdict"] == "decision_error"
            stat_findings.append({
                "finding_id": f"F-{r['stat_id']}", "stat_id": r["stat_id"],
                "face": "F3_methods/F5_reporting", "title": f"Reverse reconstruction: {r['kind']} {r['stat_id']}",
                "finding_type": "factual_error",
                "severity": "critical" if load_bearing else "major",
                "severity_grade": "S1" if load_bearing else "S2",
                "locations": [r["anchor"]], "location": r["anchor"],
                "original_text": r["sentence"],
                "basis": r["arithmetic"], "evidence": r["arithmetic"],
                "fix": "Correct the reported value(s) to the recomputed ones shown, or supply the analysis output that produced them.",
                "correction": "Correct the reported value(s) to the recomputed ones shown, or supply the analysis output that produced them.",
                "suggestion": "Correct the reported value(s) to the recomputed ones shown, or supply the analysis output that produced them.",
                "verdict": "problem", "recomputation_verdict": r["verdict"]})
    all_findings = findings + stat_findings
    verdict_counts = Counter(it["verdict"] for it in items)
    stat_counts = Counter(r["verdict"] for r in rev)
    cannot = [{"item_id": it["item_id"], "title": it["title"], "face": it["face"],
               "missing_material": it["missing_material"], "basis": it["basis"]}
              for it in items if it["verdict"] == "cannot_judge"]
    not_checked = [{"item_id": it["item_id"], "title": it["title"], "face": it["face"],
                    "reason": it["basis"]} for it in items if it["verdict"] == "not_checked"]
    passed = [{"item_id": it["item_id"], "title": it["title"], "face": it["face"],
               "basis": it["basis"]} for it in items if it["verdict"] == "pass"]
    face_verdicts = {}
    for face in sorted({it["face"] for it in items}):
        vs = [it["verdict"] for it in items if it["face"] == face]
        if "problem" in vs:
            face_verdicts[face] = "problem"
        elif "cannot_judge" in vs:
            face_verdicts[face] = "cannot_judge"
        elif all(v == "not_checked" for v in vs):
            face_verdicts[face] = "not_checked"
        else:
            face_verdicts[face] = "pass"
    summary = {
        "checklist_items": len(items), "item_verdict_counts": dict(verdict_counts),
        "statistics_extracted": len(stats), "recomputation_counts": dict(stat_counts),
        "findings_total": len(all_findings),
        "severity_counts": dict(Counter(f["severity"] for f in all_findings)),
        "face_verdicts": face_verdicts,
        "pass": verdict_counts.get("pass", 0), "problem": verdict_counts.get("problem", 0),
        "pending_review": verdict_counts.get("cannot_judge", 0),
        "unchecked": verdict_counts.get("not_checked", 0),
        "alpha_applied": ctx["alpha"],
        "flow": {"enrolled_n": ctx["enrolled_n"], "excluded_n": ctx["excluded_n"],
                 "lost_n": ctx["lost_n"], "analyzed_n": ctx["analyzed_n"],
                 "group_count": ctx["group_count"], "per_group_ns": ctx["per_group_ns"]},
    }
    # human-readable review report (author-answerable sheet)
    lines = ["# Methods & Statistics Review — conclusion-first reverse trace audit", "",
             f"Checklist items: {len(items)} ({dict(verdict_counts)}); statistics reverse-checked: {len(rev)} ({dict(stat_counts)}); findings: {len(all_findings)}.",
             f"Alpha applied: {ctx['alpha']} (manuscript-stated or default two-sided 0.05).", "",
             "## Findings (author action list, severity order)"]
    order = {"critical": 0, "major": 1, "minor": 2, "advisory": 3}
    for f in sorted(all_findings, key=lambda x: order.get(x["severity"], 9)):
        lines.append(f"- {f['finding_id']} [{f['severity_grade']}/{f['severity']}] {f['title']} @ {f['location']}")
        lines.append(f"  - basis: {f['basis']}")
        lines.append(f"  - fix: {f['fix']}")
    lines += ["", "## Checklist verdicts (every item resolved; no pending bucket)"]
    for it in items:
        lines.append(f"- {it['item_id']} [{it['face']}] {it['title']}: **{it['verdict']}** — {it['basis']}")
        if it["verdict"] == "cannot_judge":
            lines.append(f"  - deciding material: {it['missing_material']}")
    lines += ["", "## Reverse-reconstruction record"]
    for r in rev:
        lines.append(f"- {r['stat_id']} [{r['kind']}] {r['verdict']} @ {r['anchor']}: {r['arithmetic']}")
    lines += ["", "## Coverage (six classes)"]
    for k, v in coverage.items():
        lines.append(f"- {k}: {v['status']} — {v['scope']}")
    if uncertainties:
        lines += ["", "## Uncertainties & limits"] + [f"- {u}" for u in uncertainties]
    report_md = "\n".join(lines)
    evidence_basis = (
        [{"item_id": it["item_id"], "locations": it["anchors"], "evidence": it["basis"],
          "verdict": it["verdict"]} for it in items] +
        [{"stat_id": r["stat_id"], "locations": [r["anchor"]], "evidence": r["arithmetic"],
          "original_text": r["sentence"], "verdict": r["verdict"]} for r in rev])
    result_status = {
        "status": "partial", "pass_items": passed, "problem_items": [f["finding_id"] for f in all_findings],
        "pending_review_items": cannot, "cannot_judge_items": cannot,
        "unchecked_items": not_checked, "not_checked_items": not_checked,
        "face_verdicts": face_verdicts,
        "note": "通过=pass, 问题=problem, 待复核=cannot_judge (deciding material named), 未检查项=not_checked (reason named). Nothing is filled by invention.",
    }
    payload = {
        "case_id": case.get("case_id"), "status": "partial",
        "summary": summary, "audit_summary": summary,
        "findings": all_findings, "issue_list": all_findings, "issues": all_findings,
        "review_findings": all_findings,
        "review_report": report_md, "audit_report": report_md, "report": report_md,
        "report_markdown": report_md,
        "evidence_basis": evidence_basis, "evidence": evidence_basis,
        "basis_and_boundaries": evidence_basis, "evidence_and_boundaries": evidence_basis,
        "result_status": result_status,
        "coverage_checklist": coverage, "coverage": coverage,
        "checklist": items, "review_checklist": items, "checklist_items": items,
        "recomputation_record": rev, "recomputation": rev, "reverse_reconstruction": rev,
        "statistics_inventory": stats, "statistics_ledger": stats,
        "author_action_list": [{"finding_id": f["finding_id"], "severity": f["severity"],
                                "location": f["location"], "action": f["fix"]}
                               for f in sorted(all_findings, key=lambda x: order.get(x["severity"], 9))],
        "corrections": [{"finding_id": f["finding_id"], "correction": f["fix"]} for f in all_findings],
        "uncertainties": uncertainties, "uncertainty": uncertainties,
        "unchecked_items": not_checked, "pending_review_items": cannot,
        "cannot_judge_items": cannot,
        "sources": sources_inv, "change_records": change_records,
        "method_note": ("Conclusion-first reverse trace audit: every abstract/results/conclusion claim is traced backwards to its statistic, analysis structure, variable definition and design conduct, while reported numbers are reverse-reconstructed (df->N, CI width->SE->p, log-midpoint, GRIM, flow arithmetic, statistic->p). Hanzi-glued and Chinese-numeral counts are scanned; negation polarity is resolved before substring matching. This audit judges methods-statistics-conclusion fit in the provided manuscript; it does not re-run the study or replace domain peer review."),
    }
    fields = contract_fields(case)
    filled, missing = fill_contract(payload, fields)
    payload.update(filled)
    payload["unfilled_contract_fields"] = missing
    extraction_failed = any("could not be extracted" in u or "no manuscript" in u for u in uncertainties)
    resolved = all(it.get("verdict") for it in items) and all(r.get("verdict") for r in rev)
    payload["status"] = "completed" if (not missing and items and resolved and not extraction_failed) else "partial"
    if isinstance(payload.get("result_status"), dict):
        payload["result_status"]["status"] = payload["status"]
    return payload, missing


def write_artifacts(payload, out_dir):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "result.json").write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "review_report.md").write_text(payload["review_report"], encoding="utf-8")
    (out / "findings.md").write_text(
        "# Findings\n\n" + "\n".join(
            f"- {f['finding_id']} [{f['severity_grade']}] {f['title']} @ {f['location']}\n  - {f['basis']}\n  - fix: {f['fix']}"
            for f in payload["findings"]), encoding="utf-8")
    (out / "recomputation_record.json").write_text(
        json.dumps(payload["recomputation_record"], ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "author_action_list.md").write_text(
        "# Author action list (severity order)\n\n" + "\n".join(
            f"- {a['finding_id']} [{a['severity']}] @ {a['location']}: {a['action']}"
            for a in payload["author_action_list"]), encoding="utf-8")


def run_pipeline(input_dir, out_dir, work_dir, case_path=None, notes_path=None):
    work = Path(work_dir)
    work.mkdir(parents=True, exist_ok=True)
    case = load_case(case_path or (Path(input_dir) / "case.json"))
    uncertainties = []
    sources_inv = []
    texts = []
    for p in discover(input_dir):
        raw = read_any(p)
        mojibake = looks_mojibake(raw)
        text, repaired = (repair_mojibake(raw) if mojibake else (raw, False))
        if mojibake:
            uncertainties.append(
                f"{p.name}: UTF-8 mojibake damage detected ({'repaired for matching; damage reported' if repaired else 'repair failed; matched on damaged text'})")
        sources_inv.append({"file": p.name, "chars": len(text), "mojibake": mojibake,
                            "mojibake_repaired": repaired})
        if text.strip():
            texts.append(text)
    embedded = case_embedded_text(case)
    if embedded.strip() and not texts:
        texts.append(embedded)
        sources_inv.append({"file": "case.json (embedded text)", "chars": len(embedded)})
    full = normalize("\n".join(texts))
    if not full.strip():
        uncertainties.append("manuscript text could not be extracted (possible scanned PDF without text layer); all items degrade to cannot_judge with deciding material named")
        records = []
    else:
        records = segment(full)
    ctx = build_context(records, full)
    stats = extract_stats(records)
    rev = []
    for s in stats:
        r = reverse_stat(s, ctx)
        r["section"] = s["section"]
        rev.append(r)
    items, coverage = run_checklist(records, full, stats, rev, ctx)
    # agent overrides from the one flat file
    change_records = []
    if notes_path and Path(notes_path).exists():
        by_id = {it["item_id"]: it for it in items}
        lines = Path(notes_path).read_text(encoding="utf-8").splitlines()
        for ln in lines[1:]:
            parts = ln.split("\t")
            if len(parts) < 2:
                continue
            iid = parts[0].strip()
            if iid not in by_id:
                continue
            it = by_id[iid]
            old = it["verdict"]
            newv = parts[1].strip()
            if newv and newv != old and newv in ("pass", "problem", "cannot_judge", "not_checked"):
                it["verdict"] = newv
                it["verdict_basis"] = "agent_override"
                if len(parts) > 2 and parts[2].strip():
                    it["severity"] = parts[2].strip()
                if len(parts) > 3 and parts[3].strip():
                    it["basis"] = parts[3].strip()
                if len(parts) > 4 and parts[4].strip():
                    it["fix"] = parts[4].strip()
                if newv == "problem" and not it.get("finding_type"):
                    it["finding_type"] = "insufficient_evidence"
                if newv != "problem":
                    it["severity"] = "none" if newv == "pass" else it["severity"]
                change_records.append({"item_id": iid, "from": old, "to": newv, "by": "agent_notes.tsv"})
    for it in items:
        it.setdefault("verdict_basis", "script")
    payload, missing = build_payload(case, records, stats, rev, items, coverage, ctx,
                                     uncertainties, change_records, sources_inv)
    write_artifacts(payload, out_dir)
    # work files: draft + checklist + the ONE flat agent file
    (work / "audit_draft.json").write_text(
        json.dumps({"items": items, "recomputation": rev, "ctx": ctx},
                   ensure_ascii=False, indent=1), encoding="utf-8")
    notes = work / "agent_notes.tsv"
    if not notes.exists() or notes_path is None:
        rows = ["item_id\tagent_verdict\tseverity\tbasis\tfix"]
        for it in items:
            rows.append("\t".join([it["item_id"], it["verdict"], it["severity"],
                                   it["basis"][:200].replace("\t", " "),
                                   it["fix"][:200].replace("\t", " ")]))
        notes.write_text("\n".join(rows), encoding="utf-8")
    chk = ["# Review checklist — script verdicts (edit agent_notes.tsv only)", "",
           "Trace each abstract/results/conclusion claim backwards: claim -> statistic -> analysis -> variable -> design. ",
           "Override a verdict only with a quoted anchor or recomputed arithmetic in the basis column.", ""]
    for it in items:
        chk.append(f"- {it['item_id']} [{it['face']}] {it['title']}: {it['verdict']} sev={it['severity']}")
        chk.append(f"  basis: {it['basis'][:260]}")
        if it["anchors"]:
            chk.append(f"  anchors: {', '.join(it['anchors'])}")
        if it["verdict"] == "cannot_judge":
            chk.append(f"  deciding material: {it['missing_material']}")
    chk += ["", "## Statistics reverse-checked"]
    for r in rev:
        chk.append(f"- {r['stat_id']} [{r['kind']}] {r['verdict']} @ {r['anchor']}: {r['arithmetic'][:260]}")
    (work / "review_checklist.md").write_text("\n".join(chk), encoding="utf-8")
    return payload, missing


def fallback_payload(case, out_dir, error):
    uncertainties = [f"pipeline failure: {error}; partial artifact set written, no verdicts invented"]
    ctx = {"alpha": 0.05, "group_count": None, "per_group_ns": [], "table_ns": [],
           "enrolled_n": None, "excluded_n": None, "lost_n": None, "analyzed_n": None}
    items = [{"item_id": "X1", "face": "F1_design", "title": "Full audit",
              "verdict": "cannot_judge", "basis": f"Pipeline failed before audit: {error}",
              "anchors": [], "fix": "", "missing_material": "a runnable manuscript input; re-run auto",
              "severity": "none", "finding_type": "", "verdict_basis": "fallback"}]
    coverage = {k: {"status": "not_checked", "scope": "pipeline failure"}
                for k in ("method_design", "statistical_reporting", "argument_chain",
                          "factual_verification", "citation_support", "academic_norms")}
    payload, missing = build_payload(case, [], [], [], items, coverage, ctx, uncertainties, [], [])
    payload["status"] = "partial"
    write_artifacts(payload, out_dir)
    return payload, missing


# --------------------------------------------------------------------------
# Commands
# --------------------------------------------------------------------------

def cmd_auto(a):
    case = load_case(a.case)
    try:
        payload, missing = run_pipeline(a.input_dir, a.out_dir, a.work_dir, case_path=a.case)
    except Exception as e:  # partial artifact set is still a deliverable
        payload, missing = fallback_payload(case, a.out_dir, f"{type(e).__name__}: {e}")
    print(f"AUTO: items={payload['summary']['checklist_items']} verdicts={payload['summary']['item_verdict_counts']} "
          f"stats={payload['summary']['statistics_extracted']} recomputation={payload['summary']['recomputation_counts']} "
          f"findings={payload['summary']['findings_total']} status={payload['status']}")
    print("MISSING: " + (", ".join(missing) if missing else "none"))
    print(f"Artifacts written to {a.out_dir}; review {a.work_dir}/review_checklist.md, edit {a.work_dir}/agent_notes.tsv only.")
    return 0


def cmd_build(a):
    case = load_case(a.case)
    notes = Path(a.work_dir) / "agent_notes.tsv"
    try:
        payload, missing = run_pipeline(a.input_dir, a.out_dir, a.work_dir,
                                        case_path=a.case,
                                        notes_path=notes if notes.exists() else None)
    except Exception as e:
        payload, missing = fallback_payload(case, a.out_dir, f"{type(e).__name__}: {e}")
    fails = []
    for it in payload["checklist"]:
        if not it.get("verdict"):
            fails.append(f"{it['item_id']}: no verdict (pending bucket is forbidden)")
        if it["verdict"] == "problem" and not it.get("basis"):
            fails.append(f"{it['item_id']}: problem without basis")
        if it["verdict"] == "problem" and not it.get("fix"):
            fails.append(f"{it['item_id']}: problem without concrete fix")
        if it["verdict"] == "cannot_judge" and not it.get("missing_material"):
            fails.append(f"{it['item_id']}: cannot_judge without deciding material named")
    for f in payload["findings"]:
        if f["severity"] in ("critical", "major") and not f.get("basis"):
            fails.append(f"{f['finding_id']}: S1/S2 finding without basis")
    for r in payload["recomputation_record"]:
        if not r.get("verdict"):
            fails.append(f"{r['stat_id']}: statistic without recomputation verdict")
    print("MISSING: " + (", ".join(missing) if missing else "none"))
    if fails:
        for f in fails:
            print("FAIL " + f)
        print(f"SELF_CHECK: FAIL failures={len(fails)} status=partial")
        payload["status"] = "partial"
        payload["gate_failures"] = fails
        Path(a.out_dir, "result.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        return 1
    print(f"SELF_CHECK: PASS status={payload['status']} items={payload['summary']['checklist_items']} "
          f"verdicts={payload['summary']['item_verdict_counts']} findings={payload['summary']['findings_total']} unfilled={missing}")
    return 0


def cmd_verify(a):
    case = load_case(a.case)
    out = Path(a.out_dir)
    try:
        payload = json.loads((out / "result.json").read_text(encoding="utf-8"))
    except Exception as e:
        print(f"VERIFY: FAIL result.json unreadable: {e}")
        return 1
    fails = []
    if payload.get("case_id") != case.get("case_id"):
        fails.append("case_id mismatch")
    fields = contract_fields(case)
    for f in fields:
        if f not in payload:
            fails.append(f"contract field absent: {f}")
    items = payload.get("checklist") or []
    for it in items:
        if not it.get("verdict"):
            fails.append(f"{it.get('item_id')}: missing verdict")
    counts = Counter(it["verdict"] for it in items)
    if dict(counts) != payload.get("summary", {}).get("item_verdict_counts"):
        fails.append("summary item_verdict_counts do not recompute from checklist")
    for name in ("review_report.md", "findings.md", "recomputation_record.json", "author_action_list.md"):
        if not (out / name).exists():
            fails.append(f"missing artifact {name}")
    if fails:
        for f in fails:
            print("FAIL " + f)
        print("VERIFY: FAIL")
        return 1
    print(f"VERIFY: PASS items={len(items)} stats={len(payload.get('recomputation_record') or [])} "
          f"status={payload.get('status')} contract_fields={len(fields)}")
    return 0


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("auto", "init"):
        p = sub.add_parser(name)
        p.add_argument("--case", required=True)
        p.add_argument("--task", required=True)
        p.add_argument("--input-dir", required=True)
        p.add_argument("--out-dir", required=True)
        p.add_argument("--work-dir", required=True)
    p = sub.add_parser("build")
    p.add_argument("--case", required=True)
    p.add_argument("--task", required=True)
    p.add_argument("--input-dir", required=True)
    p.add_argument("--out-dir", required=True)
    p.add_argument("--work-dir", required=True)
    p = sub.add_parser("verify")
    p.add_argument("--case", required=True)
    p.add_argument("--out-dir", required=True)
    a = ap.parse_args()
    if a.cmd in ("auto", "init"):
        return cmd_auto(a)
    if a.cmd == "build":
        return cmd_build(a)
    return cmd_verify(a)


if __name__ == "__main__":
    sys.exit(main())
