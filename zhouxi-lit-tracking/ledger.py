#!/usr/bin/env python3
"""Event-ledger core for literature tracking (stdlib only).

Distinct design (zhouxi build): tracking is modelled as an
append-only EVENT LEDGER over three clocks (published /
indexed / snapshot-seen), not as a snapshot set-difference.
Every incoming record emits exactly one typed ledger event with
a concluded alert disposition. Fingerprinting uses canonical
identifiers plus title word-2-shingle / CJK-bigram Jaccard
inside author-year blocks.
"""
import re, unicodedata
from datetime import datetime, timezone, timedelta

PREPRINT_TYPES = {"preprint", "posted-content", "posted_content"}
RETRACTION_TYPES = {"retraction", "retraction-notice", "retracted"}
CORRECTION_TYPES = {"correction", "erratum", "corrigendum", "correction-notice"}

NEG_BEFORE = ["without", "not a", "not an", "no ", "non-", "non ", "never",
              "excluded", "excludes", "未", "无", "不使用", "不涉及", "非"]
NEG_AFTER = ["was not", "were not", "is not", "are not", "not assessed",
             "not an outcome", "not used", "not included", "未被", "不作为"]


def fold(s):
    s = unicodedata.normalize("NFKD", str(s or ""))
    s = "".join(c for c in s if not unicodedata.combining(c))
    return s.lower()


def tokens(text):
    t = fold(text)
    latin = re.findall(r"[a-z0-9][a-z0-9\-]*", t)
    cjk = re.findall(r"[\u4e00-\u9fff]", t)
    bigrams = ["".join(cjk[i:i + 2]) for i in range(len(cjk) - 1)]
    return latin + bigrams


def shingles(text):
    toks = re.findall(r"[a-z0-9]+", fold(text))
    sh = set()
    for i in range(len(toks) - 1):
        sh.add(toks[i] + " " + toks[i + 1])
    cjk = re.findall(r"[\u4e00-\u9fff]", fold(text))
    for i in range(len(cjk) - 1):
        sh.add(cjk[i] + cjk[i + 1])
    if not sh and toks:
        sh = set(toks)
    return sh


def jaccard(a, b):
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def norm_doi(d):
    if not d:
        return None
    d = fold(d).strip()
    d = re.sub(r"^(https?://)?(dx\.)?doi\.org/", "", d)
    d = re.sub(r"^doi:\s*", "", d)
    return d or None


def norm_arxiv(a):
    if not a:
        return None
    a = fold(a).strip()
    a = re.sub(r"^arxiv:\s*", "", a)
    m = re.match(r"(\d{4}\.\d{4,5})(v\d+)?$", a)
    if m:
        return m.group(1), (m.group(2) or "")
    return re.sub(r"v\d+$", "", a), ""


def surname(rec):
    authors = rec.get("authors") or rec.get("author") or []
    if isinstance(authors, str):
        authors = [authors]
    if not authors:
        return ""
    name = fold(authors[0])
    parts = [p for p in re.split(r"[\s,]+", name.strip()) if p]
    # "Li Wei" -> wei is given name in CN order; use last token but also
    # keep first token as alternate handled by caller via surname_set
    return parts[-1] if parts else ""


def surname_set(rec):
    authors = rec.get("authors") or rec.get("author") or []
    if isinstance(authors, str):
        authors = [authors]
    out = set()
    for a in authors[:6]:
        parts = [p for p in re.split(r"[\s,]+", fold(a).strip()) if p]
        if parts:
            out.add(parts[0]); out.add(parts[-1])
    return out


def parse_instant(s, tz_hours=8):
    if not s:
        return None
    s = str(s).strip()
    try:
        if re.fullmatch(r"\d{4}", s):
            dt = datetime(int(s), 1, 1, tzinfo=timezone(timedelta(hours=tz_hours)))
            return dt.astimezone(timezone.utc)
        if re.fullmatch(r"\d{4}-\d{2}", s):
            dt = datetime.fromisoformat(s + "-01")
            return dt.replace(tzinfo=timezone(timedelta(hours=tz_hours))).astimezone(timezone.utc)
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
            dt = datetime.fromisoformat(s)
            return dt.replace(tzinfo=timezone(timedelta(hours=tz_hours))).astimezone(timezone.utc)
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone(timedelta(hours=tz_hours)))
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def year_with_provenance(rec, tz_hours=8):
    """Year + where it came from. Never inferred silently."""
    pd = parse_instant(rec.get("published_date") or rec.get("publication_date"), tz_hours)
    if pd:
        return pd.year, "published_date"
    y = rec.get("year")
    if isinstance(y, int) and 1900 <= y <= 2100:
        return y, "year_field"
    if isinstance(y, str) and re.fullmatch(r"\d{4}", y.strip()):
        return int(y), "year_field"
    ix = parse_instant(rec.get("indexed_date") or rec.get("created_date"), tz_hours)
    if ix:
        return ix.year, "indexed_date_fallback"
    return None, "missing"


def encoding_damaged(text):
    if not text:
        return False
    t = str(text)
    if "\ufffd" in t:
        return True
    # UTF-8 mojibake markers: Ã, â€, æ, ç sequences typical of latin1 misdecode
    return bool(re.search(r"(Ã[\x80-\xbf]|â€|æ[\x80-\xbf]|ç[\x80-\xbf]|ï¼|ã€)", t))


def concept_polarity(text, concept):
    """present / negated / absent for one concept, word-boundary aware.

    Latin concepts match on token boundaries (optional trailing s),
    so 'solid' does not fire inside 'consolidated' and 'rat' does
    not fire inside 'rates'. CJK concepts match as substrings.
    Negation is checked in a window before and after the hit.
    """
    t = fold(text)
    c = fold(concept).strip()
    if not c:
        return "absent", ""
    hits = []
    if re.search(r"[\u4e00-\u9fff]", c):
        start = 0
        while True:
            i = t.find(c, start)
            if i < 0:
                break
            hits.append((i, i + len(c)))
            start = i + len(c)
    else:
        pat = r"(?<![a-z0-9])" + re.escape(c).replace(r"\-", r"[\-\s]") + r"s?(?![a-z0-9])"
        for m in re.finditer(pat, t):
            hits.append((m.start(), m.end()))
    if not hits:
        return "absent", ""
    for (a, b) in hits:
        before = t[max(0, a - 40):a]
        after = t[b:b + 40]
        neg = any(n in before for n in NEG_BEFORE) or any(n in after for n in NEG_AFTER)
        frag = str(text)[max(0, a - 30):b + 30].strip()
        if not neg:
            return "present", frag
    a, b = hits[0]
    return "negated", str(text)[max(0, a - 30):b + 30].strip()


def fingerprint(rec):
    fp = {}
    d = norm_doi(rec.get("doi"))
    if d:
        fp["doi"] = d
    ax = norm_arxiv(rec.get("arxiv_id") or rec.get("arxiv"))
    if ax:
        fp["arxiv"], fp["arxiv_version"] = ax
    fp["shingles"] = shingles(rec.get("title", ""))
    fp["surnames"] = surname_set(rec)
    y, prov = year_with_provenance(rec)
    fp["year"], fp["year_provenance"] = y, prov
    return fp


def match_kind(fp_a, fp_b):
    """Returns (kind, score). kind: doi/arxiv/title_shingle/none."""
    if fp_a.get("doi") and fp_a["doi"] == fp_b.get("doi"):
        return "doi", 1.0
    if fp_a.get("arxiv") and fp_a["arxiv"] == fp_b.get("arxiv"):
        return "arxiv", 1.0
    j = jaccard(fp_a["shingles"], fp_b["shingles"])
    author_ok = bool(fp_a["surnames"] & fp_b["surnames"]) or not fp_a["surnames"] or not fp_b["surnames"]
    ya, yb = fp_a["year"], fp_b["year"]
    year_ok = (ya is None or yb is None or abs(ya - yb) <= 1)
    if j >= 0.8 and author_ok and year_ok:
        return "title_shingle", round(j, 4)
    return "none", round(j, 4)


def version_level(rec):
    t = fold(rec.get("type") or "")
    if t in RETRACTION_TYPES or "retract" in t:
        return 4, "retraction"
    if t in CORRECTION_TYPES or "erratum" in t or "correction" in t:
        return 3, "correction"
    if t in PREPRINT_TYPES or rec.get("arxiv_id"):
        # arxiv alone does not prove preprint if a journal DOI exists
        if rec.get("doi") and (rec.get("journal") or rec.get("venue")):
            return 2, "published"
        return 1, "preprint"
    return 2, "published"


def three_clocks(rec, watermark_dt, win_start, win_end, tz_hours=8):
    pub = parse_instant(rec.get("published_date") or rec.get("publication_date"), tz_hours)
    idx = parse_instant(rec.get("indexed_date") or rec.get("created_date") or rec.get("indexed"), tz_hours)
    lag_days = None
    if pub and idx:
        lag_days = (idx - pub).days
    in_window = None
    if idx is not None and win_start is not None and win_end is not None:
        in_window = (win_start < idx <= win_end)
    return {
        "published": pub.isoformat() if pub else None,
        "indexed": idx.isoformat() if idx else None,
        "snapshot_watermark": watermark_dt.isoformat() if watermark_dt else None,
        "index_lag_days": lag_days,
        "indexed_in_window": in_window,
        "date_missing": idx is None,
    }
