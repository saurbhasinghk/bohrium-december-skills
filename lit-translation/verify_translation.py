#!/usr/bin/env python3
"""verify_translation.py — mechanical fidelity checks for a translation pair.

Checks (stdlib only):
  1. Number token preservation (multiset comparison) and unit tokens.
  2. Citation marker counts (bracket [12] / [13,14] and author-year).
  3. Glossary consistency: source-term occurrences vs locked rendering
     occurrences; forbidden drift renderings are defects.
  4. Paragraph alignment (counts must match) and per-paragraph sentence
     counts.
  5. Hedge and negation retention at sentence level (aligned by paragraph
     and sentence index when counts allow; global counts otherwise).

Exit codes: 0 = pass (no defects), 1 = defects found, 2 = input/usage error.
Warnings (e.g. sentence-count differences, hedge count drift) do not fail
the run but are reported for human review.
"""

import argparse
import json
import re
import sys
from collections import Counter

EN_HEDGES = [
    "may", "might", "could", "suggest", "suggests", "suggested", "suggesting",
    "appear", "appears", "appeared", "seem", "seems", "seemed",
    "likely", "possibly", "probably", "approximately", "about", "roughly",
    "tend", "tends", "tended", "preliminary", "tentative", "tentatively",
    "presumably", "perhaps",
]
ZH_HEDGES = [
    "可能", "或许", "也许", "提示", "似乎", "大约", "约", "倾向于",
    "初步", "很可能", "大概", "推测", "有望",
]
EN_NEGATIONS = [
    "not", "no", "never", "without", "cannot", "can't", "doesn't", "didn't",
    "isn't", "aren't", "wasn't", "weren't", "none", "neither", "nor",
]
ZH_NEGATIONS = ["未", "不", "无", "没有", "并非", "不能", "未曾", "毫不"]

UNITS = [
    "m²/g", "m2/g", "cm²/g", "°C", "℃", "K", "%", "‰",
    "mg", "kg", "g", "µg", "μg", "ng", "mL", "ml", "L", "µL", "μL",
    "mm", "cm", "nm", "µm", "μm", "km", "m", "MPa", "GPa", "kPa", "Pa",
    "mol", "mmol", "µmol", "μmol", "h", "min", "s", "ms",
    "毫克", "千克", "克", "毫升", "升", "毫米", "厘米", "纳米", "微米",
    "米", "小时", "分钟", "秒",
]

ABBREV = ["et al.", "Fig.", "fig.", "Eq.", "e.g.", "i.e.", "vs.", "Dr.",
          "Mr.", "Mrs.", "Prof.", "approx.", "ca.", "No.", "vol.", "pp."]


def split_paragraphs(text):
    paras = [p.strip() for p in re.split(r"\n\s*\n", text.strip())]
    return [p for p in paras if p]


def split_sentences(paragraph):
    p = paragraph
    placeholders = {}
    for i, ab in enumerate(ABBREV):
        ph = f"\x00{i}\x00"
        if ab in p:
            placeholders[ph] = ab
            p = p.replace(ab, ph)
    parts = re.split(r"(?<=[。！？])\s*|(?<=[.!?])\s+", p)
    out = []
    for part in parts:
        for ph, ab in placeholders.items():
            part = part.replace(ph, ab)
        part = part.strip()
        if part:
            out.append(part)
    return out


def extract_numbers(text):
    raw = re.findall(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?", text)
    return Counter(x.replace(",", "") for x in raw)


def extract_units(text):
    counts = Counter()
    # Latin units: require a non-letter boundary on both sides so that
    # e.g. "g" does not fire inside words.
    latin = [u for u in UNITS if re.search(r"[A-Za-z°%‰]", u)]
    zh = [u for u in UNITS if u not in latin]
    for u in sorted(latin, key=len, reverse=True):
        pat = r"(?<![A-Za-z])" + re.escape(u) + r"(?![A-Za-z])"
        n = len(re.findall(pat, text))
        if n:
            counts[u] += n
    for u in sorted(zh, key=len, reverse=True):
        n = text.count(u)
        if n:
            counts[u] += n
    return counts


def extract_citations(text):
    bracket = re.findall(r"\[\d+(?:\s*[,，\-–]\s*\d+)*\]", text)
    author_year = re.findall(
        r"\([A-Z][A-Za-z\-]+(?:\s+et al\.)?,?\s*\d{4}[a-z]?\)", text)
    author_year += re.findall(r"（[^）]{1,30}?，?\s*\d{4}[a-z]?）", text)
    return {"bracket": bracket, "author_year": author_year,
            "total": len(bracket) + len(author_year)}


def count_term(text, term):
    if re.search(r"[A-Za-z]", term):
        pat = r"(?<![A-Za-z])" + re.escape(term) + r"s?(?![A-Za-z])"
        return len(re.findall(pat, text, flags=re.IGNORECASE))
    return text.count(term)


def count_forbidden(text, forbidden, locked):
    """Count a drift rendering, ignoring occurrences that are part of the
    locked rendering itself (e.g. 比表面 inside 比表面积)."""
    masked = text
    if locked:
        masked = masked.replace(locked, "\x01" * len(locked))
    return count_term(masked, forbidden)


def marker_hits(sentence, markers):
    hits = []
    low = sentence.lower()
    for m in markers:
        if re.search(r"[A-Za-z]", m):
            if re.search(r"(?<![A-Za-z])" + re.escape(m) + r"(?![A-Za-z])", low):
                hits.append(m)
        elif m in sentence:
            hits.append(m)
    return hits


def load_glossary(path):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if isinstance(data, dict) and "terms" in data:
        return data["terms"]
    if isinstance(data, dict):
        return [{"source": k, "target": v} for k, v in data.items()]
    if isinstance(data, list):
        return data
    raise ValueError("glossary must be {\"terms\":[...]}, a list, or a mapping")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--source", required=True, help="source text file")
    ap.add_argument("--target", required=True, help="translation text file")
    ap.add_argument("--glossary", required=True, help="glossary JSON file")
    ap.add_argument("--out", help="write JSON report to this path")
    ap.add_argument("--hedges-extra", default="",
                    help="comma-separated extra hedge markers")
    ap.add_argument("--negations-extra", default="",
                    help="comma-separated extra negation markers")
    args = ap.parse_args(argv)

    try:
        with open(args.source, encoding="utf-8") as f:
            source = f.read()
        with open(args.target, encoding="utf-8") as f:
            target = f.read()
        terms = load_glossary(args.glossary)
    except (OSError, ValueError, json.JSONDecodeError) as e:
        print(f"input error: {e}", file=sys.stderr)
        return 2

    hedges = EN_HEDGES + ZH_HEDGES + [x.strip() for x in
                                      args.hedges_extra.split(",") if x.strip()]
    negations = EN_NEGATIONS + ZH_NEGATIONS + [
        x.strip() for x in args.negations_extra.split(",") if x.strip()]

    defects, warnings = [], []
    checks = {}

    # 1. Numbers and units
    s_num, t_num = extract_numbers(source), extract_numbers(target)
    missing = sorted((s_num - t_num).elements())
    extra = sorted((t_num - s_num).elements())
    checks["numbers"] = {"source_total": sum(s_num.values()),
                         "target_total": sum(t_num.values()),
                         "missing_in_target": missing, "extra_in_target": extra}
    if missing or extra:
        defects.append(
            f"numbers: missing in target {missing}, extra in target {extra}")
    s_unit, t_unit = extract_units(source), extract_units(target)
    unit_diff = {u: (s_unit.get(u, 0), t_unit.get(u, 0))
                 for u in set(s_unit) | set(t_unit)
                 if s_unit.get(u, 0) != t_unit.get(u, 0)}
    checks["units"] = {"source": dict(s_unit), "target": dict(t_unit),
                       "differences": {k: list(v) for k, v in unit_diff.items()}}
    if unit_diff:
        warnings.append(f"units differ (source,target): {unit_diff}")

    # 2. Citations
    s_cit, t_cit = extract_citations(source), extract_citations(target)
    checks["citations"] = {"source": s_cit, "target": t_cit}
    if s_cit["total"] != t_cit["total"]:
        defects.append(
            f"citations: source has {s_cit['total']} markers, "
            f"target has {t_cit['total']}")

    # 3. Glossary consistency
    gloss_rows = []
    for term in terms:
        src, tgt = term.get("source", ""), term.get("target", "")
        s_n = count_term(source, src)
        t_n = count_term(target, tgt)
        for alias in term.get("target_aliases", []):
            t_n += count_term(target, alias)
        row = {"source": src, "target": tgt, "source_count": s_n,
               "target_count": t_n, "forbidden_hits": {}}
        if s_n > 0 and t_n < s_n:
            defects.append(
                f"glossary: '{src}' occurs {s_n}x in source but locked "
                f"rendering '{tgt}' only {t_n}x in target")
        for bad in term.get("forbidden", []):
            n = count_forbidden(target, bad, tgt)
            if n:
                row["forbidden_hits"][bad] = n
                defects.append(
                    f"glossary: forbidden drift rendering '{bad}' for "
                    f"'{src}' occurs {n}x (locked: '{tgt}')")
        gloss_rows.append(row)
    checks["glossary"] = gloss_rows

    # 4. Alignment
    s_paras, t_paras = split_paragraphs(source), split_paragraphs(target)
    checks["alignment"] = {"source_paragraphs": len(s_paras),
                           "target_paragraphs": len(t_paras),
                           "per_paragraph": []}
    if len(s_paras) != len(t_paras):
        defects.append(
            f"alignment: source has {len(s_paras)} paragraphs, target has "
            f"{len(t_paras)} (dropped or duplicated paragraph)")

    # 5. Hedge / negation retention (sentence level when aligned)
    hedge_defects, negation_defects = [], []
    s_hedge_total = t_hedge_total = 0
    for pi, (sp, tp) in enumerate(zip(s_paras, t_paras), start=1):
        s_sents, t_sents = split_sentences(sp), split_sentences(tp)
        checks["alignment"]["per_paragraph"].append(
            {"paragraph": pi, "source_sentences": len(s_sents),
             "target_sentences": len(t_sents)})
        if len(s_sents) != len(t_sents):
            warnings.append(
                f"alignment: paragraph {pi} sentence counts differ "
                f"({len(s_sents)} vs {len(t_sents)})")
        s_hedge_total += sum(len(marker_hits(s, hedges)) for s in s_sents)
        t_hedge_total += sum(len(marker_hits(s, hedges)) for s in t_sents)
        if len(s_sents) == len(t_sents):
            for si, (ss, ts) in enumerate(zip(s_sents, t_sents), start=1):
                anchor = f"P{pi:03d}.S{si}"
                sh = marker_hits(ss, hedges)
                if sh and not marker_hits(ts, hedges):
                    hedge_defects.append(
                        f"{anchor}: source hedge(s) {sh} lost in translation")
                sn = marker_hits(ss, negations)
                if sn and not marker_hits(ts, negations):
                    negation_defects.append(
                        f"{anchor}: source negation(s) {sn} lost in translation")
    checks["hedges"] = {"source_total": s_hedge_total,
                        "target_total": t_hedge_total,
                        "sentence_level_defects": hedge_defects}
    checks["negations"] = {"sentence_level_defects": negation_defects}
    defects.extend(hedge_defects)
    defects.extend(negation_defects)
    if s_hedge_total > 0 and t_hedge_total == 0 and not hedge_defects:
        defects.append("hedges: source hedges present but none in target")

    verdict = "pass" if not defects else "fail"
    report = {"source_file": args.source, "target_file": args.target,
              "glossary_file": args.glossary, "checks": checks,
              "defects": defects, "warnings": warnings, "verdict": verdict}

    print(f"verdict: {verdict}")
    print(f"numbers: source {checks['numbers']['source_total']} tokens, "
          f"target {checks['numbers']['target_total']} tokens")
    print(f"citations: source {s_cit['total']}, target {t_cit['total']}")
    print(f"paragraphs: source {len(s_paras)}, target {len(t_paras)}")
    for row in gloss_rows:
        print(f"glossary: {row['source']} -> {row['target']}: "
              f"{row['source_count']} vs {row['target_count']}")
    for d in defects:
        print(f"DEFECT: {d}")
    for w in warnings:
        print(f"warning: {w}")

    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
    return 0 if verdict == "pass" else 1


if __name__ == "__main__":
    sys.exit(main())
