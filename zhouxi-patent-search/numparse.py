#!/usr/bin/env python3
"""Jurisdiction-aware patent-number grammar, date provenance, text hygiene.

Part of the claim-anchored patent search skill (zhouxi-patent-search).
Standard library only. Deterministic.

Core idea: a patent number is not a string to be cleaned, it is a small
grammar. The same invention carries different numbers at application,
publication and grant, and each office encodes the distinction
differently (CN 12-digit application vs 9-digit publication with kind
code A/B/U; US YYYY+7-digit A1 publication vs 7-8 digit B1/B2 grant vs
series/serial application; PCT/CN2021/078001; EP application with check
digit). parse_number() therefore classifies the ROLE of a number
(publication / application / grant / priority / pct) from its shape,
keeps jurisdiction + serial + kind code apart, and flags role confusion
(an application-shaped number sitting in a publication_number field)
instead of silently normalizing it away.

Dates get the same treatment: priority, filing, publication, grant and
status dates are separate fields with separate legal meaning. parse_date
accepts the formats real corpora use (ISO, slashes, Chinese 年月日,
compact YYYYMMDD), validates ranges, and never guesses a missing part.
date_order_checks() flags impossible provenance (publication before
filing, grant before publication, status event before filing).

Text hygiene helpers cover the failure modes that silently corrupt
matching: UTF-8 mojibake (valid UTF-8 text that was decoded through the
wrong codec upstream), replacement characters, and title fingerprints
that keep CJK bigrams instead of discarding non-Latin text.
"""

import re
import unicodedata
from datetime import date

# ---------------------------------------------------------------------------
# Kind-code semantics (document type is carried by the kind code)
# ---------------------------------------------------------------------------

KIND_DOC_TYPE = {
    # (jurisdiction, kind) -> document type; falls back to kind prefix rules
    ("CN", "A"): "published_application",
    ("CN", "B"): "granted_patent",
    ("CN", "U"): "utility_model",
    ("CN", "S"): "design",
    ("US", "A1"): "published_application",
    ("US", "A2"): "published_application",
    ("US", "B1"): "granted_patent",
    ("US", "B2"): "granted_patent",
    ("US", "S1"): "design",
    ("EP", "A1"): "published_application",
    ("EP", "A2"): "published_application",
    ("EP", "B1"): "granted_patent",
    ("EP", "B2"): "granted_patent",
    ("WO", "A1"): "pct_publication",
    ("WO", "A2"): "pct_publication",
    ("JP", "A"): "published_application",
    ("JP", "B1"): "granted_patent",
    ("JP", "B2"): "granted_patent",
    ("JP", "U"): "utility_model",
    ("KR", "A"): "published_application",
    ("KR", "B1"): "granted_patent",
}

GRANT_KINDS = {"B", "B1", "B2"}
PUBLICATION_KINDS = {"A", "A1", "A2", "U", "S", "S1"}


def doc_type_of(jurisdiction, kind_code):
    """Kind-code aware document type. Grants are never pooled with
    publications, and an unknown kind stays unknown."""
    if not kind_code:
        return "unknown_type"
    hit = KIND_DOC_TYPE.get(((jurisdiction or "").upper(), kind_code.upper()))
    if hit:
        return hit
    k = kind_code.upper()
    if k in GRANT_KINDS:
        return "granted_patent"
    if k == "U":
        return "utility_model"
    if k in ("S", "S1"):
        return "design"
    if k in PUBLICATION_KINDS:
        return "pct_publication" if (jurisdiction or "").upper() == "WO" \
            else "published_application"
    return "unknown_type"


# ---------------------------------------------------------------------------
# Number grammar
# ---------------------------------------------------------------------------

_PCT_RE = re.compile(r"^PCT/([A-Z]{2})(\d{4})/(\d{4,6})$")
_CN_APP_RE = re.compile(r"^CN(\d{12})\.?(\d|X)?$")
_CN_PUB_RE = re.compile(r"^CN(\d{9})([A-Z])$")
_US_PUB_RE = re.compile(r"^US(\d{4})(\d{7})(A\d)$")
_US_GRANT_RE = re.compile(r"^US(\d{7,8})(B\d|S\d)$")
_US_APP_RE = re.compile(r"^(?:US)?(\d{2})/(\d{6})$")
_EP_PUB_RE = re.compile(r"^EP(\d{7})([A-Z]\d?)$")
_EP_APP_RE = re.compile(r"^EP(\d{8})\.?(\d)?$")
_WO_PUB_RE = re.compile(r"^WO(\d{4})(\d{6})(A\d)$")
_JP_APP_RE = re.compile(r"^JP(\d{4})-(\d{6})$")
_JP_PUB_RE = re.compile(r"^JP(\d{4})(\d{6})([A-Z]\d?)$")
_KR_RE = re.compile(r"^KR(\d{4})(\d{7})([A-Z]\d?)$")
_GENERIC_RE = re.compile(r"^([A-Z]{2})(\d{4,})([A-Z]\d?)?$")


def _result(raw, jurisdiction, serial, kind, role, warnings):
    key = None
    if jurisdiction and serial:
        key = f"{jurisdiction}{serial}{kind or ''}"
    return {
        "raw": raw,
        "jurisdiction": jurisdiction,
        "serial": serial,
        "kind_code": kind,
        "role": role,
        "key": key,
        "parseable": key is not None,
        "doc_type": doc_type_of(jurisdiction, kind) if kind else None,
        "warnings": warnings,
    }


def parse_number(raw, field_role=None):
    """Parse a patent number into jurisdiction/serial/kind/role.

    field_role: the role the containing field claims ('publication',
    'application', 'priority', 'grant'). When the number's shape says a
    different role, a 'role_mismatch' warning is attached — the classic
    publication-number-quoted-as-grant-number failure, caught mechanically.
    The display form is never altered; `key` is a match key only.
    """
    if raw is None or str(raw).strip() == "":
        return _result(raw, None, None, None, "unknown", ["empty_number"])
    text = str(raw).strip().upper()
    compact = re.sub(r"\s+", "", text)
    warnings = []

    m = _PCT_RE.match(compact)
    if m:
        return _finish(raw, "WO", f"{m.group(2)}{m.group(3)}", None,
                       "pct_application", field_role, warnings,
                       office=m.group(1))
    m = _CN_APP_RE.match(compact)
    if m:
        serial = m.group(1)
        # CN application: YYYY + type digit (1 invention, 2 utility,
        # 3 design) + 7-digit serial + check digit
        return _finish(raw, "CN", serial, None, "application",
                       field_role, warnings)
    m = _CN_PUB_RE.match(compact)
    if m:
        return _finish(raw, "CN", m.group(1), m.group(2), "publication",
                       field_role, warnings)
    m = _US_PUB_RE.match(compact)
    if m:
        return _finish(raw, "US", m.group(1) + m.group(2), m.group(3),
                       "publication", field_role, warnings)
    m = _US_GRANT_RE.match(compact)
    if m:
        return _finish(raw, "US", m.group(1), m.group(2), "grant",
                       field_role, warnings)
    m = _US_APP_RE.match(compact)
    if m:
        return _finish(raw, "US", f"{m.group(1)}/{m.group(2)}", None,
                       "application", field_role, warnings)
    m = _WO_PUB_RE.match(compact)
    if m:
        return _finish(raw, "WO", m.group(1) + m.group(2), m.group(3),
                       "publication", field_role, warnings)
    m = _EP_PUB_RE.match(compact)
    if m:
        role = "grant" if m.group(2) in GRANT_KINDS else "publication"
        return _finish(raw, "EP", m.group(1), m.group(2), role,
                       field_role, warnings)
    m = _EP_APP_RE.match(compact)
    if m:
        return _finish(raw, "EP", m.group(1), None, "application",
                       field_role, warnings)
    m = _JP_APP_RE.match(compact)
    if m:
        return _finish(raw, "JP", f"{m.group(1)}-{m.group(2)}", None,
                       "application", field_role, warnings)
    m = _JP_PUB_RE.match(compact)
    if m:
        role = "grant" if m.group(3) in GRANT_KINDS else "publication"
        return _finish(raw, "JP", m.group(1) + m.group(2), m.group(3),
                       role, field_role, warnings)
    m = _KR_RE.match(compact)
    if m:
        role = "grant" if m.group(3) in GRANT_KINDS else "publication"
        return _finish(raw, "KR", m.group(1) + m.group(2), m.group(3),
                       role, field_role, warnings)
    m = _GENERIC_RE.match(compact)
    if m:
        kind = m.group(3)
        role = "publication" if kind else "unknown"
        if kind in GRANT_KINDS:
            role = "grant"
        warnings.append("generic_grammar_match")
        return _finish(raw, m.group(1), m.group(2), kind, role,
                       field_role, warnings)
    warnings.append("unparseable_number")
    return _result(raw, None, None, None, "unknown", warnings)


def _finish(raw, jurisdiction, serial, kind, role, field_role, warnings,
            office=None):
    out = _result(raw, jurisdiction, serial, kind, role, warnings)
    if office:
        out["pct_office"] = office
    if field_role:
        # A priority number is an application number of the priority
        # office; a grant number in a publication field is the classic
        # confusion. Compatibility sets, not string equality.
        compatible = {
            "publication": {"publication", "grant"},
            "application": {"application", "pct_application"},
            "priority": {"application", "pct_application"},
            "grant": {"grant"},
        }
        allowed = compatible.get(field_role, set())
        if role not in allowed:
            out["warnings"].append(
                f"role_mismatch:field={field_role},shape={role}")
        elif field_role == "publication" and role == "grant":
            out["warnings"].append(
                "grant_number_in_publication_field:quote_as_grant")
    return out


def same_document(a, b):
    """True when two parsed numbers denote the same document
    (jurisdiction + serial + kind code)."""
    if not a or not b:
        return False
    return bool(a.get("key")) and a["key"] == b.get("key")


# Patent-number-shaped tokens inside free text (seed extraction, OCR
# document-header detection). Deliberately conservative: jurisdiction
# prefix + enough digits + optional kind code.
_NUMBER_TOKEN_RE = re.compile(
    r"\b(?:PCT/[A-Z]{2}\d{4}/\d{4,6}"
    r"|(?:CN|US|EP|WO|JP|KR)\s?\d[\d\s\-./]{5,}\d\s?(?:[A-Z]\d?)?)\b",
    re.IGNORECASE)


def extract_numbers_from_text(text):
    """Return parsed, parseable patent numbers mentioned in text,
    in first-appearance order, deduplicated by key."""
    seen = {}
    for m in _NUMBER_TOKEN_RE.finditer(text or ""):
        token = m.group(0)
        parsed = parse_number(token)
        if parsed["parseable"] and parsed["key"] not in seen:
            seen[parsed["key"]] = parsed
    return list(seen.values())


# ---------------------------------------------------------------------------
# Dates with provenance
# ---------------------------------------------------------------------------

_DATE_PATTERNS = [
    (re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})$"), "iso"),
    (re.compile(r"^(\d{4})/(\d{1,2})/(\d{1,2})$"), "slash"),
    (re.compile(r"^(\d{4})年(\d{1,2})月(\d{1,2})日$"), "zh"),
    (re.compile(r"^(\d{4})(\d{2})(\d{2})$"), "compact"),
    (re.compile(r"^(\d{4})-(\d{1,2})$"), "year_month"),
    (re.compile(r"^(\d{4})$"), "year_only"),
]


def parse_date(value):
    """Parse a date value. Returns dict(iso, year, precision, warnings).
    Unparseable or out-of-range values return iso=None with a warning;
    a missing month/day is reported as precision, never invented."""
    if value is None or str(value).strip() == "":
        return {"iso": None, "year": None, "precision": None,
                "warnings": ["missing_date"]}
    text = str(value).strip()
    for pattern, fmt in _DATE_PATTERNS:
        m = pattern.match(text)
        if not m:
            continue
        groups = [int(g) for g in m.groups()]
        year = groups[0]
        month = groups[1] if len(groups) > 1 else None
        day = groups[2] if len(groups) > 2 else None
        if not (1900 <= year <= 2100):
            return {"iso": None, "year": None, "precision": None,
                    "warnings": [f"year_out_of_range:{year}"]}
        if month is not None and not (1 <= month <= 12):
            return {"iso": None, "year": year, "precision": None,
                    "warnings": [f"month_out_of_range:{month}"]}
        if day is not None:
            try:
                d = date(year, month, day)
            except ValueError:
                return {"iso": None, "year": year, "precision": None,
                        "warnings": [f"invalid_day:{text}"]}
            return {"iso": d.isoformat(), "year": year,
                    "precision": "day", "warnings": []}
        if month is not None:
            return {"iso": f"{year:04d}-{month:02d}", "year": year,
                    "precision": "month",
                    "warnings": ["day_not_stated"]}
        return {"iso": f"{year:04d}", "year": year, "precision": "year",
                "warnings": ["month_day_not_stated"]}
    return {"iso": None, "year": None, "precision": None,
            "warnings": [f"unparseable_date:{text[:40]}"]}


def _iso_key(parsed):
    """Sortable key for a parsed date; partial dates sort at period start
    and carry their precision so comparisons can stay honest."""
    if not parsed or not parsed.get("iso"):
        return None
    iso = parsed["iso"]
    if len(iso) == 4:
        return iso + "-01-01"
    if len(iso) == 7:
        return iso + "-01"
    return iso


def date_order_checks(record):
    """Impossible-provenance flags for one normalized record.

    Legal order: earliest priority <= filing <= publication <= grant;
    status events not before filing. Violations are provenance errors
    to surface, never values to silently swap."""
    flags = []
    prio = [parse_date(d) for d in (record.get("priority_dates") or [])]
    prio_keys = [k for k in (_iso_key(p) for p in prio) if k]
    filing = _iso_key(parse_date(record.get("filing_date")))
    pub = _iso_key(parse_date(record.get("publication_date")))
    grant = _iso_key(parse_date(record.get("grant_date")))
    earliest_prio = min(prio_keys) if prio_keys else None
    if earliest_prio and filing and earliest_prio > filing:
        flags.append("priority_after_filing")
    if filing and pub and pub < filing:
        flags.append("publication_before_filing")
    if pub and grant and grant < pub:
        flags.append("grant_before_publication")
    if filing and grant and grant < filing:
        flags.append("grant_before_filing")
    for ev in record.get("status_events") or []:
        ev_key = _iso_key(parse_date(ev.get("date")))
        if filing and ev_key and ev_key < filing:
            flags.append("status_event_before_filing")
            break
    return flags


def relevant_date(record):
    """The date that decides prior-art / cutoff questions, with its
    provenance named. Patents: earliest priority date (falling back to
    filing, stated as fallback). Technical literature: earliest public
    date (online-first beats issue date). Publication date of a patent
    is NOT its prior-art date — that confusion is the trap this guards.
    Returns dict(iso, year, field, precision, warnings)."""
    rtype = (record.get("source_type") or "patent").lower()
    if rtype == "patent":
        prio = [parse_date(d) for d in (record.get("priority_dates") or [])]
        prio = [p for p in prio if p["iso"]]
        if prio:
            best = min(prio, key=_iso_key)
            return {"iso": best["iso"], "year": best["year"],
                    "field": "earliest_priority_date",
                    "precision": best["precision"],
                    "warnings": best["warnings"]}
        filing = parse_date(record.get("filing_date"))
        if filing["iso"]:
            return {"iso": filing["iso"], "year": filing["year"],
                    "field": "filing_date_fallback_no_priority_stated",
                    "precision": filing["precision"],
                    "warnings": filing["warnings"]}
        pub = parse_date(record.get("publication_date"))
        if pub["iso"]:
            return {"iso": pub["iso"], "year": pub["year"],
                    "field": "publication_date_last_resort",
                    "precision": pub["precision"],
                    "warnings": pub["warnings"] + [
                        "no_priority_or_filing_date_stated"]}
        return {"iso": None, "year": None, "field": None,
                "precision": None, "warnings": ["no_usable_date"]}
    # technical literature
    online = parse_date(record.get("online_date"))
    pub = parse_date(record.get("publication_date"))
    issue = parse_date(record.get("issue_date"))
    candidates = [(online, "online_first_date"),
                  (pub, "publication_date"),
                  (issue, "issue_date")]
    usable = [(p, f) for p, f in candidates if p["iso"]]
    if usable:
        best, field = min(usable, key=lambda pf: _iso_key(pf[0]))
        warns = list(best["warnings"])
        if field == "issue_date":
            warns.append("only_issue_date_stated_online_date_unknown")
        return {"iso": best["iso"], "year": best["year"], "field": field,
                "precision": best["precision"], "warnings": warns}
    return {"iso": None, "year": None, "field": None, "precision": None,
            "warnings": ["no_usable_date"]}


# ---------------------------------------------------------------------------
# Text hygiene: mojibake, fingerprints, DOI
# ---------------------------------------------------------------------------

# UTF-8 bytes mis-decoded as Latin-1/CP1252 leave characteristic debris:
# Ã followed by a high char, â€ sequences, CJK text turned into
# å/æ/ç/è/ï¼ clusters, and U+FFFD replacement characters.
_MOJIBAKE_PATTERNS = [
    re.compile(r"�"),
    re.compile(r"Ã[\x80-\xbf]"),
    re.compile(r"â€[™œ”˜]"),
    re.compile(r"[åæçèéêï][\x80-\xbf¼½¾]"),
    re.compile(r"ï¼[Œ�]"),
    re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]"),
]


def mojibake_report(text):
    """Detect encoding-damaged text. Returns dict(damaged, hits, reasons).
    Damaged text still yields a concluded verdict from intact fields,
    but core-evidence tier is withheld and the damage is named."""
    if not text:
        return {"damaged": False, "hits": 0, "reasons": []}
    hits = 0
    reasons = []
    for pat in _MOJIBAKE_PATTERNS:
        found = pat.findall(str(text))
        if found:
            hits += len(found)
            reasons.append(f"pattern:{pat.pattern[:24]}x{len(found)}")
    # A short field with several debris hits is damaged; one stray hit
    # in a long clean abstract is flagged but not fatal. Threshold:
    # >=2 hits, or hit density > 2% of characters.
    density = hits / max(len(str(text)), 1)
    damaged = hits >= 2 or density > 0.02
    return {"damaged": damaged, "hits": hits, "reasons": reasons}


_CJK_RE = re.compile(r"[一-鿿぀-ヿ가-힯]")


def fold_text(text):
    """Match-key folding that PRESERVES CJK: Latin words lowercased and
    accent-folded, CJK kept as characters. (Discarding CJK, as naive
    ASCII folding does, makes every Chinese title fold to empty.)"""
    if not text:
        return ""
    folded = unicodedata.normalize("NFKD", str(text))
    out = []
    for ch in folded:
        if unicodedata.combining(ch):
            continue
        if _CJK_RE.match(ch):
            out.append(ch)
        elif ch.isalnum():
            out.append(ch.lower())
        else:
            out.append(" ")
    return re.sub(r"\s+", " ", "".join(out)).strip()


def title_shingles(text):
    """Fingerprint shingles: Latin word unigrams + CJK character
    bigrams. Two titles in different languages share few shingles by
    design — cross-language sameness is a review candidate, not a
    fingerprint merge."""
    folded = fold_text(text)
    shingles = set()
    for token in folded.split(" "):
        if not token:
            continue
        if _CJK_RE.search(token):
            cjk = "".join(c for c in token if _CJK_RE.match(c))
            if len(cjk) == 1:
                shingles.add(cjk)
            for i in range(len(cjk) - 1):
                shingles.add(cjk[i:i + 2])
            latin = re.sub(r"[^a-z0-9]", "", token)
            if latin:
                shingles.add(latin)
        else:
            shingles.add(token)
    return shingles


def jaccard(a, b):
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def canonical_doi(raw):
    if not raw:
        return None
    text = str(raw).strip().lower()
    text = re.sub(r"^(https?://)?(dx\.)?doi\.org/", "", text)
    text = re.sub(r"^doi:\s*", "", text)
    return text or None


def first_author_key(record):
    authors = record.get("inventors") or record.get("authors") or []
    if not authors:
        return ""
    name = str(authors[0]).strip()
    token = re.split(r"[\s,]+", name)[0]
    return fold_text(token)
