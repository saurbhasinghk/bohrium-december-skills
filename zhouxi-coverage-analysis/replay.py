#!/usr/bin/env python3
"""Query-replay engine for search-coverage auditing.

Core idea (distinct from metadata-comparison audits): the audited search is
treated as an executable program. Boolean query blocks, field restrictions,
NOT exclusions and date/language gates are parsed once, then REPLAYED
deterministically against every record of a local corpus snapshot. A
reference item is "retrieved" iff replay says a source query returns its
record. Misses are later attributed by ablation (see ablate.py): relax one
component, replay, and see whether the item flips to retrieved — causation
proven by execution, not inferred from metadata tables.

Text handling is token-based, never substring-based:
  - exact term  "fall"    matches token "fall" only (not "falls", not
                          "waterfall");
  - truncation  "fall*"   prefix-matches tokens ("falls" yes, "waterfall"
                          no — the token must START with the stem);
  - phrase      "case report" matches consecutive tokens only ("cases
                          reported" no);
  - CJK text is tokenised into character bigrams so Chinese terms match
    without a segmenter.
Mojibake (UTF-8 bytes mis-decoded as Latin-1, e.g. "cafÃ©", "â€œ") is
detected, a repair is attempted for matching, and the damage flag is kept —
repaired text is never presented as pristine.

Standard library only. Deterministic.
"""

import re
import unicodedata

VERSION = "1.0.0"

FIELDS = ("ti", "ab", "kw", "ct", "ft")
FIELD_ALIASES = {
    "ti": "ti", "title": "ti", "标题": "ti",
    "ab": "ab", "abstract": "ab", "摘要": "ab",
    "kw": "kw", "keywords": "kw", "keyword": "kw", "关键词": "kw",
    "ct": "ct", "controlled_terms": "ct", "mesh": "ct", "emtree": "ct",
    "主题词": "ct", "受控词": "ct",
    "ft": "ft", "fulltext": "ft", "full_text": "ft", "全文": "ft",
    "any": "any", "all": "any", "任意": "any",
}

# ---------------------------------------------------------------------------
# Text normalisation / tokenisation / mojibake
# ---------------------------------------------------------------------------

_MOJIBAKE_HINTS = ("Ã", "â€", "Â", "æ", "ç", "è", "å", "ï¼", "ã€", "�")


def detect_mojibake(text):
    """Heuristic: classic UTF-8-as-Latin1 artefacts or replacement chars."""
    if not text:
        return False
    if "�" in text:
        return True
    hits = sum(text.count(h) for h in _MOJIBAKE_HINTS)
    return hits >= 2


def repair_mojibake(text):
    """Best-effort repair: re-encode as Latin-1, decode as UTF-8.

    Returns (repaired_text, repaired_bool). Only accepted when the round
    trip succeeds and reduces artefact count."""
    if not text:
        return text, False
    try:
        fixed = text.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return text, False
    before = sum(text.count(h) for h in _MOJIBAKE_HINTS)
    after = sum(fixed.count(h) for h in _MOJIBAKE_HINTS)
    if after < before:
        return fixed, True
    return text, False


def prepare_text(text):
    """Return (matchable_text, damage_flag). Damage stays flagged even when
    repair succeeds, so downstream tiers can withhold full confidence."""
    if text is None:
        return "", False
    t = str(text)
    damaged = detect_mojibake(t)
    if damaged:
        t, _ = repair_mojibake(t)
    return t, damaged


def _is_cjk(ch):
    return "一" <= ch <= "鿿" or "぀" <= ch <= "ヿ" or "가" <= ch <= "힯"


def tokenize(text):
    """Latin words (accent-folded, lowercased) + CJK bigrams, in order."""
    if not text:
        return []
    t = unicodedata.normalize("NFKD", str(text))
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = t.lower()
    tokens = []
    buf = []

    def flush():
        if buf:
            tokens.append("".join(buf))
            buf.clear()

    prev_cjk = ""
    for ch in t:
        if _is_cjk(ch):
            flush()
            if prev_cjk:
                tokens.append(prev_cjk + ch)
            prev_cjk = ch
        elif ch.isalnum():
            buf.append(ch)
            prev_cjk = ""
        else:
            flush()
            prev_cjk = ""
    flush()
    return tokens


def norm_doi(doi):
    if not doi:
        return ""
    d = str(doi).strip().lower()
    for prefix in ("https://doi.org/", "http://doi.org/", "doi.org/", "doi:"):
        if d.startswith(prefix):
            d = d[len(prefix):]
    return d.strip().strip(".,;)")


def surname(author):
    toks = tokenize(author)
    return toks[0] if toks else ""


# ---------------------------------------------------------------------------
# Term matching (token-based; truncation = token-prefix)
# ---------------------------------------------------------------------------

class Term:
    __slots__ = ("raw", "tokens", "truncated", "field")

    def __init__(self, raw, field="any"):
        self.raw = str(raw)
        self.field = FIELD_ALIASES.get(str(field).lower(), "any")
        s = self.raw.strip().strip('"').strip("'")
        self.truncated = s.endswith("*")
        if self.truncated:
            s = s[:-1]
        self.tokens = tokenize(s)

    def __repr__(self):
        return f"Term({self.raw!r}, field={self.field})"


def _token_match(term_tok, doc_tok, truncated_last):
    if truncated_last:
        return doc_tok.startswith(term_tok)
    return doc_tok == term_tok


def term_matches_tokens(term, doc_tokens):
    """Phrase = consecutive tokens; last token may be prefix-matched when
    the term carries '*'. Single token without '*' is exact-token."""
    tt = term.tokens
    if not tt or not doc_tokens:
        return False
    n = len(tt)
    for i in range(len(doc_tokens) - n + 1):
        ok = True
        for j in range(n):
            trunc = term.truncated and j == n - 1
            if not _token_match(tt[j], doc_tokens[i + j], trunc):
                ok = False
                break
        if ok:
            return True
    return False


def term_match_positions(term, doc_tokens):
    """All start indices where the term matches (for negation-context)."""
    tt = term.tokens
    out = []
    if not tt:
        return out
    n = len(tt)
    for i in range(len(doc_tokens) - n + 1):
        if all(_token_match(tt[j], doc_tokens[i + j],
                            term.truncated and j == n - 1)
               for j in range(n)):
            out.append(i)
    return out


_NEG_CUES = {"not", "no", "never", "without", "unlike", "excluding",
             "non", "nor", "neither", "isnt", "wasnt", "arent", "werent"}


def occurrence_negated(doc_tokens, pos, window=4):
    """True when a negation cue appears shortly before the occurrence —
    e.g. "not a case report" still trips a NOT exclusion in a real
    database, but the audit must say the hit was in negated context."""
    lo = max(0, pos - window)
    return any(t in _NEG_CUES for t in doc_tokens[lo:pos])


# ---------------------------------------------------------------------------
# Record model
# ---------------------------------------------------------------------------

class Record:
    """One corpus record with per-field token streams."""

    def __init__(self, raw, idx=0):
        self.raw = raw if isinstance(raw, dict) else {"id": str(raw)}
        self.id = str(self.raw.get("id") or f"rec#{idx}")
        self.doi = norm_doi(self.raw.get("doi"))
        self.title = str(self.raw.get("title") or "")
        self.first_author = str(self.raw.get("first_author")
                                or self.raw.get("author") or "")
        self.year = self.raw.get("year")
        self.year_source = str(self.raw.get("year_source") or
                               ("stated" if self.year is not None else "missing"))
        self.language = str(self.raw.get("language") or "").lower()
        self.indexed_in = [str(x) for x in (self.raw.get("indexed_in") or [])]
        self.ref_id = self.raw.get("ref_id")  # set when record IS a reference item
        self.fields = {}
        self.damage = {}
        field_texts = {
            "ti": self.title,
            "ab": self.raw.get("abstract") or "",
            "kw": " ".join(self.raw.get("keywords") or [])
                  if isinstance(self.raw.get("keywords"), list)
                  else str(self.raw.get("keywords") or ""),
            "ct": " ".join(self.raw.get("controlled_terms") or [])
                  if isinstance(self.raw.get("controlled_terms"), list)
                  else str(self.raw.get("controlled_terms") or ""),
            "ft": self.raw.get("fulltext") or self.raw.get("full_text") or "",
        }
        for f, txt in field_texts.items():
            prepared, damaged = prepare_text(txt)
            self.fields[f] = tokenize(prepared)
            if damaged:
                self.damage[f] = True
        self.title_tokens = set(self.fields["ti"])

    def tokens_for(self, field, searched_fields):
        """Tokens visible to a term restricted to `field` under a source
        that searches `searched_fields`. Returns (tokens, visible_bool)."""
        if field == "any":
            toks = []
            for f in FIELDS:
                if f in searched_fields:
                    toks.extend(self.fields[f])
            return toks, bool(toks) or True
        if field in searched_fields:
            return self.fields[field], True
        return [], False

    def term_present_anywhere(self, term):
        """Fields (searched or not) where the term occurs — field-blind
        evidence."""
        return [f for f in FIELDS
                if term_matches_tokens(term, self.fields[f])]


# ---------------------------------------------------------------------------
# Query model + parser
# ---------------------------------------------------------------------------

class Block:
    def __init__(self, name, terms, field="any"):
        self.name = str(name)
        self.terms = [t if isinstance(t, Term) else Term(t, field)
                      for t in terms]
        self.field = FIELD_ALIASES.get(str(field).lower(), "any")

    def to_dict(self):
        return {"name": self.name, "field": self.field,
                "terms": [t.raw for t in self.terms]}


class Query:
    """blocks: AND across blocks, OR within a block. exclusions: NOT terms.
    gates: date_range [lo,hi] | None, languages list | None."""

    def __init__(self, qid, source, blocks, exclusions=None,
                 date_range=None, languages=None, fields_searched=None,
                 verbatim=""):
        self.id = str(qid)
        self.source = str(source)
        self.blocks = blocks
        self.exclusions = [t if isinstance(t, Term) else Term(t)
                           for t in (exclusions or [])]
        self.date_range = date_range
        self.languages = [str(x).lower() for x in languages] if languages else None
        self.fields_searched = [FIELD_ALIASES.get(str(f).lower(), f)
                                for f in (fields_searched or ["ti", "ab"])]
        self.verbatim = verbatim

    def to_dict(self):
        return {"id": self.id, "source": self.source,
                "blocks": [b.to_dict() for b in self.blocks],
                "exclusions": [t.raw for t in self.exclusions],
                "date_range": self.date_range, "languages": self.languages,
                "fields_searched": self.fields_searched,
                "verbatim": self.verbatim}

    def clone(self):
        import copy
        return copy.deepcopy(self)


def _split_top(text, keyword):
    """Split on a top-level (paren-depth 0) keyword."""
    parts, depth, cur, i = [], 0, [], 0
    up = text.upper()
    kw = f" {keyword} "
    while i < len(text):
        ch = text[i]
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if depth == 0 and up.startswith(kw, i):
            parts.append("".join(cur))
            cur = []
            i += len(kw)
            continue
        cur.append(ch)
        i += 1
    parts.append("".join(cur))
    return [p.strip() for p in parts if p.strip()]


def _strip_outer_parens(s):
    s = s.strip()
    while s.startswith("(") and s.endswith(")"):
        depth = 0
        wraps = True
        for i, ch in enumerate(s):
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0 and i < len(s) - 1:
                    wraps = False
                    break
        if not wraps:
            break
        s = s[1:-1].strip()
    return s


_FIELD_TAG = re.compile(r"\[([A-Za-z]{2,4})\]\s*$")


def _parse_term_group(group, default_field="any"):
    """'(a OR b)[ti]' or 'a OR b' or single term -> (terms, field)."""
    g = _strip_outer_parens(group)
    field = default_field
    m = _FIELD_TAG.search(g)
    if m and m.group(1).lower() in FIELD_ALIASES:
        field = FIELD_ALIASES[m.group(1).lower()]
        g = _strip_outer_parens(g[:m.start()])
    parts = _split_top(g, "OR")
    terms = []
    for p in parts:
        p = _strip_outer_parens(p)
        m2 = _FIELD_TAG.search(p)
        f2 = field
        if m2 and m2.group(1).lower() in FIELD_ALIASES:
            f2 = FIELD_ALIASES[m2.group(1).lower()]
            p = p[:m2.start()].strip()
        p = p.strip().strip('"').strip("'").strip()
        if p:
            terms.append(Term(p, f2))
    return terms, field


def parse_query_string(qid, source, text, date_range=None, languages=None,
                       fields_searched=None):
    """Parse 'A AND B NOT C' style strings into a Query. Block names are
    positional (block_1...) unless a group carries a leading 'name:'."""
    text = str(text or "").strip()
    blocks, exclusions = [], []
    if text:
        for chunk in _split_top(text, "AND"):
            # NOT inside a chunk: 'X NOT Y'
            not_parts = _split_top(chunk, "NOT")
            head = not_parts[0] if not_parts else chunk
            name = f"block_{len(blocks) + 1}"
            m = re.match(r"^([A-Za-z_][\w\- ]{0,30}):\s*(.*)$", head, re.S)
            if m and "OR" in m.group(2).upper() or (m and m.group(2).strip().startswith("(")):
                name = m.group(1).strip()
                head = m.group(2)
            terms, field = _parse_term_group(head)
            if terms:
                blocks.append(Block(name, terms, field))
            for np_ in not_parts[1:]:
                ex_terms, _ = _parse_term_group(np_)
                exclusions.extend(ex_terms)
    return Query(qid, source, blocks, exclusions, date_range, languages,
                 fields_searched, verbatim=text)


def query_from_dict(d):
    """Structured query dict -> Query (accepts blocks/concept_blocks)."""
    qid = d.get("id") or d.get("query_id") or "Q1"
    source = d.get("source") or ""
    raw_blocks = d.get("blocks") or d.get("concept_blocks") or {}
    blocks = []
    if isinstance(raw_blocks, dict):
        for name, spec in raw_blocks.items():
            if isinstance(spec, dict):
                blocks.append(Block(name, spec.get("terms") or [],
                                    spec.get("field", "any")))
            else:
                blocks.append(Block(name, list(spec or [])))
    elif isinstance(raw_blocks, list):
        for i, spec in enumerate(raw_blocks):
            if isinstance(spec, dict):
                blocks.append(Block(spec.get("name") or f"block_{i + 1}",
                                    spec.get("terms") or [],
                                    spec.get("field", "any")))
    if not blocks and (d.get("query") or d.get("query_string") or d.get("verbatim")):
        return parse_query_string(
            qid, source, d.get("query") or d.get("query_string") or d.get("verbatim"),
            d.get("date_range"), d.get("languages"), d.get("fields_searched"))
    return Query(qid, source, blocks, d.get("exclusions") or d.get("not_terms") or [],
                 d.get("date_range"), d.get("languages"),
                 d.get("fields_searched"),
                 verbatim=d.get("verbatim") or d.get("query") or "")


# ---------------------------------------------------------------------------
# Replay execution
# ---------------------------------------------------------------------------

def execute(query, record):
    """Replay one query against one record.

    Returns dict: retrieved, block_results {name: {pass, matched_terms,
    present_in_unsearched_fields}}, exclusion_hits [{term, field, negated}],
    date_gate {pass|fail|cannot_judge}, language_gate likewise."""
    searched = query.fields_searched
    block_results = {}
    all_blocks_pass = True
    for block in query.blocks:
        matched = []
        unsearched_presence = {}
        for term in block.terms:
            toks, _visible = record.tokens_for(term.field, searched)
            if term_matches_tokens(term, toks):
                matched.append(term.raw)
            else:
                present = record.term_present_anywhere(term)
                blind = [f for f in present if f not in searched]
                if blind:
                    unsearched_presence[term.raw] = blind
        passed = bool(matched)
        if not passed:
            all_blocks_pass = False
        block_results[block.name] = {
            "pass": passed,
            "matched_terms": matched,
            "present_only_in_unsearched_fields": unsearched_presence,
        }

    exclusion_hits = []
    for term in query.exclusions:
        for f in FIELDS:
            if f not in searched and term.field != "any":
                continue
            if term.field != "any" and f != term.field:
                continue
            toks = record.fields[f]
            for pos in term_match_positions(term, toks):
                exclusion_hits.append({
                    "term": term.raw, "field": f,
                    "negated_context": occurrence_negated(toks, pos),
                })
                break

    if query.date_range and record.year is not None:
        lo, hi = query.date_range
        date_gate = "pass" if lo <= int(record.year) <= hi else "fail"
    elif query.date_range:
        date_gate = "cannot_judge"  # missing year never excludes on guesswork
    else:
        date_gate = "pass"

    if query.languages and record.language:
        language_gate = "pass" if record.language in query.languages else "fail"
    elif query.languages:
        language_gate = "cannot_judge"
    else:
        language_gate = "pass"

    retrieved = (all_blocks_pass and not exclusion_hits
                 and date_gate != "fail" and language_gate != "fail")
    return {
        "retrieved": retrieved,
        "block_results": block_results,
        "exclusion_hits": exclusion_hits,
        "date_gate": date_gate,
        "language_gate": language_gate,
        "year_used": record.year,
        "year_source": record.year_source,
    }


# ---------------------------------------------------------------------------
# Identity assignment (list-audit mode + collision evidence)
# ---------------------------------------------------------------------------

def identity_score(ref, record):
    """Score 0-100 that `record` is reference item `ref`.

    DOI exact = 100. Else title-token Jaccard (60) + first-author surname
    (20) + year closeness (20 exact / 12 within 1 / 0). Missing year on
    either side scores 6 (neutral-weak, never full)."""
    rd, xd = norm_doi(ref.get("doi")), record.doi
    if rd and xd and rd == xd:
        return 100.0, "doi_exact"
    rt = set(tokenize(ref.get("title") or ""))
    xt = record.title_tokens
    jac = (len(rt & xt) / len(rt | xt)) if rt and xt else 0.0
    score = jac * 60.0
    rs, xs = surname(ref.get("first_author") or ref.get("author") or ""), \
        surname(record.first_author)
    if rs and xs and rs == xs:
        score += 20.0
    ry, xy = ref.get("year"), record.year
    if ry is not None and xy is not None:
        d = abs(int(ry) - int(xy))
        score += 20.0 if d == 0 else (12.0 if d == 1 else 0.0)
    else:
        score += 6.0
    return round(score, 2), f"title_jaccard={jac:.3f}"


ASSIGN_THRESHOLD = 70.0
WEAK_THRESHOLD = 50.0


def assign_identities(refs, records, preclaimed=None):
    """Greedy bipartite assignment by descending score (margin-aware).

    Each record goes to at most one reference item and vice versa.
    `preclaimed` maps record_id -> ref_id for records already claimed by
    an own-record replay hit: candidates competing for them produce
    collision evidence instead of stealing the record. Returns
    {ref_id: {record_id, score, basis}} plus collision evidence."""
    pairs = []
    for ref in refs:
        for rec in records:
            score, basis = identity_score(ref, rec)
            if score >= WEAK_THRESHOLD:
                pairs.append((score, str(ref.get("id")), rec.id, basis))
    pairs.sort(key=lambda p: (-p[0], p[1], p[2]))
    assigned_ref, assigned_rec, assignment = {}, dict(preclaimed or {}), {}
    best_for_ref = {}
    for score, rid, xid, basis in pairs:
        best_for_ref.setdefault(rid, (score, xid, basis))
        if rid in assigned_ref or xid in assigned_rec:
            continue
        if score < ASSIGN_THRESHOLD:
            continue
        assigned_ref[rid] = xid
        assigned_rec[xid] = rid
        assignment[rid] = {"record_id": xid, "score": score, "basis": basis}
    collisions = {}
    for rid, (score, xid, basis) in best_for_ref.items():
        if rid not in assignment:
            winner = assigned_rec.get(xid)
            collisions[rid] = {
                "best_record_id": xid, "best_score": score, "basis": basis,
                "record_assigned_to": winner,
                "kind": ("identity_collision" if winner else "identity_weak"),
            }
    return assignment, collisions
