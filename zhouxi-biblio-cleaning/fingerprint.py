"""Bibliographic fingerprints and paper clustering.

Identity is decided by *fingerprints*, not by a single key:
  * canonical DOI (resolver prefix stripped, lowercased, syntax-checked);
  * title shingle fingerprint (normalised token 2-shingles, Jaccard);
  * first-author surname across the format variants extraction tools emit;
  * condition fingerprint with numeric normalisation, so ``pH 7`` and
    ``pH=7.0`` fingerprint identically while ``10 mg`` and ``20 mg`` do not.

Records are clustered into papers with union-find: an edge needs either
the same valid canonical DOI, or title similarity >= threshold AND the
same first-author surname AND compatible years.  Every edge records its
basis, so a cluster merge is auditable edge by edge.  Clustering alone
never merges records — record-level merging additionally requires the
same indicator, substance, condition fingerprint and equal converted
value (decided by the caller), which is what keeps a DOI-less
re-extraction mergeable only on multi-evidence agreement.

Stdlib only.  Deterministic.
"""

import re
import unicodedata

DOI_RE = re.compile(r"^10\.\d{4,9}/\S+$")
_PREFIXES = ("https://doi.org/", "http://doi.org/", "https://dx.doi.org/",
             "http://dx.doi.org/", "doi.org/", "doi:", "doi ")


def canonical_doi(raw):
    """Return (canonical_or_None, valid_bool, note).  Never invents a DOI."""
    if raw is None:
        return None, False, "missing"
    s = str(raw).strip()
    if not s:
        return None, False, "missing"
    low = s.lower()
    for p in _PREFIXES:
        if low.startswith(p):
            s = s[len(p):].strip()
            low = s.lower()
            break
    s = s.strip().rstrip(".,;)")
    if any(ch.isspace() for ch in s):
        return None, False, "contains_whitespace"
    canon = s.lower()
    if DOI_RE.match(canon):
        return canon, True, "valid"
    return None, False, "syntax_invalid"


def _strip_accents(s):
    return "".join(ch for ch in unicodedata.normalize("NFKD", s)
                   if not unicodedata.combining(ch))


def norm_title(title):
    s = _strip_accents(str(title or "")).lower()
    s = re.sub(r"[^a-z0-9\u4e00-\u9fff ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def title_shingles(title):
    toks = norm_title(title).split()
    if len(toks) < 2:
        return set(toks)
    return {" ".join(toks[i:i + 2]) for i in range(len(toks) - 1)}


def jaccard(a, b):
    if not a and not b:
        return 0.0
    return len(a & b) / len(a | b)


def _surname_of(author):
    """Surname from one author string in any common extraction format."""
    a = str(author or "").strip()
    if not a:
        return ""
    if re.search(r"[\u4e00-\u9fff]", a):
        return a.split()[0][:1]  # Chinese name: family name is first char
    a = _strip_accents(a)
    if "," in a:  # "Wang, Wei" / "Wang, W."
        return re.sub(r"[^A-Za-z'-]", "", a.split(",")[0]).lower()
    parts = a.split()
    if len(parts) == 1:
        return re.sub(r"[^A-Za-z'-]", "", parts[0]).lower()
    # "Wei Wang" (given first) vs "Wang W" (surname first + initial):
    # a trailing single-letter/initial token means surname-first.
    last = parts[-1].strip(".")
    if len(last) <= 2 and last.isalpha() and len(parts) >= 2:
        return re.sub(r"[^A-Za-z'-]", "", parts[0]).lower()
    return re.sub(r"[^A-Za-z'-]", "", parts[-1]).lower()


def split_authors(authors):
    s = str(authors or "").strip()
    if not s:
        return []
    parts = re.split(r";|\band\b|&|、|，(?=[^,]*$)", s)
    return [p.strip() for p in parts if p and p.strip()]


def first_author_surname(authors):
    parts = split_authors(authors)
    return _surname_of(parts[0]) if parts else ""


def normalize_authors(authors):
    """Canonical 'Surname I.; ...' form.  Returns (canonical, surnames)."""
    out, surnames = [], []
    for a in split_authors(authors):
        sur = _surname_of(a)
        if not sur:
            continue
        surnames.append(sur)
        if re.search(r"[\u4e00-\u9fff]", a):
            out.append(a.replace(" ", ""))
            continue
        a_ascii = _strip_accents(a)
        if "," in a_ascii:
            given = a_ascii.split(",", 1)[1]
        else:
            toks = a_ascii.split()
            if len(toks) >= 2 and len(toks[-1].strip(".")) <= 2:
                given = toks[-1]
            else:
                given = " ".join(toks[:-1])
        initials = "".join(w[0].upper() + "." for w in
                           re.findall(r"[A-Za-z]+", given) if w)
        out.append(f"{sur.capitalize()} {initials}".strip())
    return "; ".join(out), surnames


def _norm_number(tok):
    try:
        v = float(tok)
    except ValueError:
        return tok
    if v == int(v):
        return str(int(v))
    return ("%g" % v)


def condition_fingerprint(condition):
    """Dose-sensitive, format-insensitive fingerprint of condition text.

    ``pH 7.0, 25 °C`` and ``pH=7, 25C`` fingerprint the same; ``10 mg``
    vs ``20 mg`` differ.  Tokens are sorted so word order never matters.
    """
    s = _strip_accents(str(condition or "")).lower()
    s = s.replace("°", " ").replace("=", " ")
    s = re.sub(r"[^a-z0-9\u4e00-\u9fff./ ]+", " ", s)
    toks = []
    for t in s.split():
        t = t.strip("./")
        if not t:
            continue
        if re.fullmatch(r"\d+(\.\d+)?", t):
            toks.append(_norm_number(t))
        elif re.fullmatch(r"\d+(\.\d+)?[a-zµ%]+", t):
            m = re.fullmatch(r"(\d+(?:\.\d+)?)([a-zµ%]+)", t)
            toks.append(_norm_number(m.group(1)) + m.group(2))
        else:
            toks.append(t)
    return " ".join(sorted(toks))


def years_compatible(y1, y2):
    """Compatible if equal, or either is unknown/suspect (None)."""
    if y1 is None or y2 is None:
        return True
    return int(y1) == int(y2)


class UnionFind:
    def __init__(self, items):
        self.parent = {x: x for x in items}

    def find(self, x):
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[max(ra, rb)] = min(ra, rb)


def cluster_papers(records, title_threshold=0.85):
    """Cluster record dicts into papers.

    Each record needs: record_id, doi_canon (or None), title,
    first_surname, year (int or None).  Returns (clusters, edges) where
    clusters maps cluster_id -> [record_id...] and edges lists the basis
    of every union: {a, b, basis, similarity}.
    """
    ids = [r["record_id"] for r in records]
    uf = UnionFind(ids)
    edges = []
    by_doi = {}
    for r in records:
        if r.get("doi_canon"):
            by_doi.setdefault(r["doi_canon"], []).append(r["record_id"])
    for doi, members in sorted(by_doi.items()):
        for other in members[1:]:
            uf.union(members[0], other)
            edges.append({"a": members[0], "b": other, "basis": "same_doi",
                          "similarity": 1.0, "doi": doi})
    shingles = {r["record_id"]: title_shingles(r.get("title")) for r in records}
    for i, r1 in enumerate(records):
        for r2 in records[i + 1:]:
            if uf.find(r1["record_id"]) == uf.find(r2["record_id"]):
                continue
            sim = jaccard(shingles[r1["record_id"]], shingles[r2["record_id"]])
            if sim < title_threshold:
                continue
            if not r1.get("first_surname") or \
                    r1["first_surname"] != r2.get("first_surname"):
                continue
            if not years_compatible(r1.get("year"), r2.get("year")):
                continue
            uf.union(r1["record_id"], r2["record_id"])
            edges.append({"a": r1["record_id"], "b": r2["record_id"],
                          "basis": "title+author+year",
                          "similarity": round(sim, 4)})
    clusters = {}
    for rid in ids:
        clusters.setdefault(uf.find(rid), []).append(rid)
    # stable cluster ids by smallest member
    ordered = sorted(clusters.values(), key=lambda ms: sorted(ms)[0])
    out = {}
    for n, members in enumerate(ordered, 1):
        out[f"P{n:02d}"] = sorted(members)
    return out, edges
