#!/usr/bin/env python3
"""Hierarchical prototype-centroid filing for research libraries (zhouxi line).

Method (distinct from rule-score classification):
  1. Taxonomy induction into a 3-level tree: L1 domain -> L2 subtopic -> facets
     (document type, year). A supplied taxonomy is kept verbatim at L1; L2
     subtopics are induced from discriminative phrases. Without a supplied
     taxonomy, L1 domains are induced by TF-IDF agglomerative clustering.
  2. Prototype-centroid classification: each category gets a TF-IDF centroid
     built from its seed documents (positive examples / strong title-keyword
     matches) plus its inclusion phrases, and a negative centroid from its
     exclusion phrases / negative examples. Items are scored by cosine to
     the centroid minus a negative-centroid penalty, with negation-aware
     vetoes and word-boundary (anti-substring) term handling.
  3. Placement planning: every item receives a final placement conclusion —
     a target folder (L1/L2/doc-type/year), a collision-free new filename,
     and a conflict verdict (duplicate / version / name collision / none).
     Originals are never moved; organized copies are written and hash-checked.

Commands:
  init   inventory + extract + induce + classify + write a contract-complete
         result set immediately; prints MISSING.
  build  apply the single flat decisions file (decisions.json) and reassemble;
         prints MISSING.
  verify independently re-check coverage, contract, placement and hashes.

Standard library only. Deterministic: same inputs -> byte-identical outputs.
"""
import argparse, csv, hashlib, io, json, math, os, re, shutil, sys, unicodedata, zipfile, zlib
from collections import Counter, defaultdict
from pathlib import Path

# ---------------------------------------------------------------- utilities
def norm(s):
    if not s: return ""
    s = unicodedata.normalize("NFKC", str(s)).casefold()
    s = re.sub(r"[^\w\u4e00-\u9fff]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()

def tokens(s):
    """Latin word tokens + CJK bigrams. Word boundaries are intrinsic, so a
    substring trap ('art' inside 'particle') can never produce a token."""
    t = norm(s); out = []
    for w in t.split():
        if re.search(r"[\u4e00-\u9fff]", w):
            chars = [c for c in w if "\u4e00" <= c <= "\u9fff"]
            lat = re.sub(r"[\u4e00-\u9fff]", " ", w).split()
            out += lat
            out += [chars[i] + chars[i+1] for i in range(len(chars)-1)] or chars
        else:
            out.append(w)
    return [x for x in out if len(x) > 1 or re.search(r"[\u4e00-\u9fff]", x)]

STOP = set("the a an and or of for with in on to from by at is are was were be been this that these those we our it its as using used use based study studies research paper article journal volume pages pp et al".split())

def content_tokens(s):
    return [t for t in tokens(s) if t not in STOP]

def slug(s, maxw=8):
    t = unicodedata.normalize("NFKC", str(s or ""))
    t = re.sub(r"[^\w\u4e00-\u9fff]+", "-", t).strip("-")
    parts = [p for p in t.split("-") if p]
    return "-".join(parts[:maxw]) or "untitled"

def sha256_bytes(b): return hashlib.sha256(b).hexdigest()

def load_json(p, default=None):
    try: return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception: return default

def write_json(p, obj):
    Path(p).parent.mkdir(parents=True, exist_ok=True)
    Path(p).write_text(json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")

DOI_RE = re.compile(r"10\.\d{4,9}/[^\s\"'<>]+")
def clean_doi(d):
    if not d: return None
    d = str(d).strip().casefold()
    for p in ("https://doi.org/", "http://doi.org/", "doi.org/", "doi:"):
        if d.startswith(p): d = d[len(p):]
    d = d.rstrip(".,;)")
    return d or None

# ---------------------------------------------------------------- extraction
MOJIBAKE_RE = re.compile(r"(?:Ã[\u0080-\u00ff]|Â[\u0080-\u00bf]|â€.|ðŸ.|ï¿½|ï»¿|\ufffd)")
def mojibake_ratio(t):
    """Share of characters in UTF-8-misdecoded-as-Latin-1 mojibake sequences
    (e.g. Ã©, â€™, ï¿½ re-encoded as UTF-8). Lets UTF-8-safe shipped samples
    still register as encoding-damaged without carrying invalid bytes."""
    if not t: return 0.0
    return sum(len(m.group(0)) for m in MOJIBAKE_RE.finditer(t)) / len(t)

def decode_bytes(b):
    """Return (text, encoding, damaged_ratio). Tries utf-8, gb18030, latin-1.
    A clean UTF-8 decode that carries mojibake sequences is flagged as
    utf-8-mojibake with the mojibake share as its damaged ratio."""
    for enc in ("utf-8", "gb18030"):
        try:
            t = b.decode(enc)
            bad = sum(1 for c in t if ord(c) == 0xFFFD or (ord(c) < 32 and c not in "\n\t\r"))
            ratio = bad / max(len(t), 1)
            moji = mojibake_ratio(t)
            if moji > ratio:
                return t, f"{enc}-mojibake", moji
            return t, enc, ratio
        except Exception:
            continue
    t = b.decode("latin-1")
    bad = sum(1 for c in t if 0x80 <= ord(c) <= 0x9F)
    return t, "latin-1-fallback", (bad / max(len(t), 1) + 0.02)

def pdf_text(b):
    out = []
    # Info dict (trailer-referenced object only, simplified: last /Info ref)
    info = {}
    m = re.search(rb"/Info\s+(\d+)\s+\d+\s+R", b)
    if m:
        om = re.search(rb"(?m)^" + m.group(1) + rb"\s+\d+\s+obj(.*?)endobj", b, re.S)
        seg = om.group(1) if om else b""
        for key in (b"Title", b"Author", b"Keywords", b"CreationDate"):
            km = re.search(rb"/" + key + rb"\s*\((?:\\.|[^\\()])*\)", seg)
            if km:
                raw = km.group(0)
                inner = raw[raw.find(b"(")+1:-1]
                inner = inner.replace(b"\\(", b"(").replace(b"\\)", b")").replace(b"\\\\", b"\\")
                info[key.decode()] = inner.decode("utf-8", "ignore").strip()
    # XMP
    xm = re.search(rb"<x:xmpmeta.*?</x:xmpmeta>", b, re.S)
    if xm:
        x = xm.group(0).decode("utf-8", "ignore")
        t = re.search(r"<dc:title>.*?<rdf:li[^>]*>(.*?)</rdf:li>", x, re.S)
        if t: info.setdefault("Title", re.sub(r"<[^>]+>", "", t.group(1)).strip())
        d = re.search(r"prism:doi[^>]*>([^<]+)<", x)
        if d: info["DOI"] = d.group(1).strip()
    encrypted = b"/Encrypt" in b
    for sm in re.finditer(rb"stream\r?\n(.*?)endstream", b, re.S):
        data = sm.group(1)
        try: data = zlib.decompress(data)
        except Exception: pass
        for tm in re.finditer(rb"\((?:\\.|[^\\()])*\)\s*Tj|<([0-9A-Fa-f\s]+)>\s*Tj|\[(.*?)\]\s*TJ", data, re.S):
            if tm.group(1):
                hx = re.sub(rb"\s", b"", tm.group(1))
                if len(hx) % 2: hx += b"0"
                try: out.append(bytes.fromhex(hx.decode()).decode("utf-8", "ignore"))
                except Exception: pass
            else:
                seg = tm.group(0)
                for pm in re.finditer(rb"\((?:\\.|[^\\()])*\)", seg):
                    inner = pm.group(0)[1:-1].replace(b"\\(", b"(").replace(b"\\)", b")")
                    out.append(inner.decode("utf-8", "ignore"))
    text = " ".join(out)
    # glyph-noise gate: mostly non-word chars -> no text layer
    if text:
        words = len(re.findall(r"[A-Za-z\u4e00-\u9fff]{2,}", text))
        if words < 3: text = ""
    return text, info, encrypted

def docx_text(b):
    try:
        z = zipfile.ZipFile(io.BytesIO(b))
        xml = z.read("word/document.xml").decode("utf-8", "ignore")
        return re.sub(r"<[^>]+>", " ", xml)
    except Exception:
        return ""

LABEL_RE = {
    "title": re.compile(r"(?im)^[ \t]*(?:title|标题)[ \t]*[:：][ \t]*(.+)$"),
    "authors": re.compile(r"(?im)^[ \t]*(?:authors?|作者)[ \t]*[:：][ \t]*(.+)$"),
    "year": re.compile(r"(?im)^[ \t]*(?:year|年份)[ \t]*[:：][ \t]*(\d{4})"),
    "venue": re.compile(r"(?im)^[ \t]*(?:venue|journal|期刊|会议)[ \t]*[:：][ \t]*(.+)$"),
    "keywords": re.compile(r"(?im)^[ \t]*(?:keywords?|关键词)[ \t]*[:：][ \t]*(.+)$"),
    "abstract": re.compile(r"(?im)^[ \t]*(?:abstract|摘要)[ \t]*[:：][ \t]*(.+)$"),
    "doi": re.compile(r"(?im)^[ \t]*doi[ \t]*[:：][ \t]*(\S+)"),
    "version": re.compile(r"(?im)^[ \t]*(?:version|版本)[ \t]*[:：][ \t]*(.+)$"),
}
YEAR_EVENTS = [
    ("published", re.compile(r"(?i)(?:published(?: online)?|publication date|正式发表)[^\d]{0,20}(\d{4})")),
    ("accepted", re.compile(r"(?i)(?:accepted|录用)[^\d]{0,20}(\d{4})")),
    ("received", re.compile(r"(?i)(?:received|投稿)[^\d]{0,20}(\d{4})")),
    ("reprint", re.compile(r"(?i)(?:reprint|重印)[^\d]{0,20}(\d{4})")),
    ("copyright", re.compile(r"(?i)(?:copyright|©)[^\d]{0,10}(\d{4})")),
]

def extract_year(text, fields):
    """Year with provenance: publication beats accepted/received/reprint."""
    events = {}
    for name, rx in YEAR_EVENTS:
        m = rx.search(text or "")
        if m: events[name] = int(m.group(1))
    if fields.get("year"):
        return int(fields["year"]), "labeled_year_field", events
    for name in ("published", "accepted", "copyright", "received", "reprint"):
        if name in events:
            return events[name], f"year_event:{name}", events
    m = re.search(r"\b(19|20)\d{2}\b", text or "")
    if m: return int(m.group(0)), "bare_year_in_text", events
    return None, None, events

VERSION_CUES = [
    ("preprint", re.compile(r"(?i)\b(preprint|arxiv|not peer[- ]reviewed|预印本)\b")),
    ("supplement", re.compile(r"(?i)\b(supplement(?:ary)? (?:information|material|data)|补充材料)\b")),
    ("revised", re.compile(r"(?i)\b(revised version|revision|修订版)\b")),
    ("published", re.compile(r"(?i)\b(published version|version of record|正式版)\b")),
]
def detect_version(text, fields):
    v = (fields.get("version") or "").casefold()
    for name, rx in VERSION_CUES:
        if rx.search(v): return name, "labeled_version_field"
    for name, rx in VERSION_CUES:
        if rx.search(text or ""): return name, "text_cue"
    return "unknown", None

def parse_fields(text):
    f = {}
    for k, rx in LABEL_RE.items():
        m = rx.search(text or "")
        if m: f[k] = m.group(1).strip()
    if "abstract" not in f and text:
        paras = [p.strip() for p in re.split(r"\n\s*\n", text) if len(p.strip()) > 80]
        if paras: f["abstract"] = paras[0][:1200]
    if "title" not in f and text:
        lines = [l.strip() for l in text.splitlines() if l.strip()]
        if lines and len(lines[0]) < 200 and not lines[0].startswith("["):
            f["title"] = lines[0]; f["_title_source"] = "first_line"
    return f

def bib_fields(text):
    f = {}
    m = re.search(r"title\s*=\s*[{](.+?)[}]", text, re.S | re.I)
    if m: f["title"] = re.sub(r"\s+", " ", m.group(1)).strip()
    m = re.search(r"author\s*=\s*[{](.+?)[}]", text, re.S | re.I)
    if m: f["authors"] = m.group(1).replace(" and ", "; ").strip()
    m = re.search(r"year\s*=\s*[{]?(\d{4})", text, re.I)
    if m: f["year"] = m.group(1)
    m = re.search(r"doi\s*=\s*[{](.+?)[}]", text, re.S | re.I)
    if m: f["doi"] = m.group(1).strip()
    return f

def extract_file(path, rel):
    b = Path(path).read_bytes()
    ext = Path(path).suffix.casefold()
    rec = {"path": rel, "ext": ext, "size": len(b), "sha256": sha256_bytes(b),
           "mode_octal": oct(os.stat(path).st_mode & 0o777),
           "readable": os.access(path, os.R_OK), "writable": os.access(path, os.W_OK)}
    text, enc, damaged, note = "", None, 0.0, None
    info = {}
    try:
        if ext == ".pdf":
            text, info, encrypted = pdf_text(b)
            enc = "pdf"
            if encrypted and not text: note = "pdf-encrypted-no-text"
            elif not text: note = "pdf-no-text-layer"
        elif ext in (".docx",):
            text, enc = docx_text(b), "docx-xml"
        elif ext in (".txt", ".md", ".csv", ".json", ".bib", ".ris", ".tex", ""):
            text, enc, damaged = decode_bytes(b)
        else:
            note = "unsupported_format"
    except Exception as e:
        note = f"extraction_failed:{type(e).__name__}"
    if damaged > 0.005: note = (note + ";" if note else "") + f"encoding_damaged:{enc}"
    fields = {}
    if text:
        fields = bib_fields(text) if ext == ".bib" else parse_fields(text)
    # PDF metadata fills only what text lacks (records outrank it at merge)
    for k, ik in (("title", "Title"), ("authors", "Author"), ("keywords", "Keywords"), ("doi", "DOI")):
        if k not in fields and info.get(ik):
            v = info[ik]
            if k == "title" and (len(v) < 8 or v.casefold().startswith(("microsoft word", "untitled")) or v == Path(rel).stem):
                continue
            fields[k] = v; fields[f"_src_{k}"] = "pdf_metadata"
    if "year" not in fields and info.get("CreationDate"):
        ym = re.search(r"(\d{4})", info["CreationDate"])
        if ym: fields["year"] = ym.group(1); fields["_src_year"] = "pdf_creation_date_fallback"
    year, ysrc, yevents = extract_year(text, fields)
    version, vsrc = detect_version(text, fields)
    doi = clean_doi(fields.get("doi") or (DOI_RE.search(text).group(0) if text and DOI_RE.search(text) else None))
    rec.update({
        "text": text[:20000], "text_available": bool(text.strip()) and len(content_tokens(text)) >= 3,
        "encoding": enc, "damaged_ratio": round(damaged, 4), "extraction_note": note,
        "title": fields.get("title"), "authors": fields.get("authors"),
        "year": year, "year_source": ysrc, "year_events": yevents,
        "venue": fields.get("venue"), "keywords": fields.get("keywords"),
        "abstract": fields.get("abstract"), "doi": doi,
        "doi_valid": bool(doi and re.match(r"^10\.\d{4,9}/\S+$", doi)),
        "version_kind": version, "version_source": vsrc,
        "doc_type": guess_doc_type(rel, text, fields, version),
    })
    return rec

def guess_doc_type(rel, text, fields, version):
    blob = norm((rel + " " + (fields.get("venue") or "") + " " + (text or "")[:600]))
    if version == "supplement" or "supplement" in blob: return "supplement"
    if version == "preprint" or "arxiv" in blob: return "preprint"
    if any(w in blob for w in ("thesis", "dissertation", "学位论文")): return "thesis"
    if any(w in blob for w in ("dataset", "data descriptor", "数据集")): return "dataset"
    if any(w in blob for w in ("conference", "proceedings", "会议")): return "conference-paper"
    if "[scanned" in (text or "").casefold() or "scanned image" in blob: return "scan"
    return "journal-article"

# ---------------------------------------------------------------- TF-IDF core
class Tfidf:
    def __init__(self, docs_tokens):
        self.df = Counter()
        for toks in docs_tokens:
            for t in set(toks): self.df[t] += 1
        n = max(len(docs_tokens), 1)
        self.idf = {t: math.log((n + 1) / (c + 1)) + 1.0 for t, c in self.df.items()}
    def vec(self, toks, boost=None):
        tf = Counter(toks); v = {}
        for t, c in tf.items():
            w = (1 + math.log(c)) * self.idf.get(t, 1.0)
            if boost and t in boost: w *= boost[t]
            v[t] = w
        return v

def cosine(a, b):
    if not a or not b: return 0.0
    dot = sum(w * b.get(t, 0.0) for t, w in a.items())
    na = math.sqrt(sum(w*w for w in a.values())); nb = math.sqrt(sum(w*w for w in b.values()))
    return dot / (na * nb) if na and nb else 0.0

def centroid(vecs):
    if not vecs: return {}
    acc = Counter()
    for v in vecs:
        for t, w in v.items(): acc[t] += w
    return {t: w / len(vecs) for t, w in acc.items()}

def phrase_present(phrase, normed_text):
    """Word-boundary phrase match (anti-substring). CJK: substring on spaceless."""
    p = norm(phrase)
    if not p: return False
    if re.search(r"[\u4e00-\u9fff]", p):
        return p.replace(" ", "") in normed_text.replace(" ", "")
    return re.search(r"(?<![\w])" + re.escape(p) + r"s?(?![\w])", normed_text) is not None

NEG_CUES = re.compile(r"(?i)\b(not|no|never|without|excluding|exclude|excluded|non|isn't|doesn't|does not|is not|rather than|instead of)\b|不是|不含|排除|非|无")
def negated_occurrence(phrase, text):
    """True if every occurrence of phrase sits in a negation window."""
    p = norm(phrase); t = norm(text)
    occ = [m.start() for m in re.finditer(re.escape(p), t)] if p else []
    if not occ: return False
    for pos in occ:
        window = t[max(0, pos-60):pos]
        if not NEG_CUES.search(window):
            return False
    return True

def quote_around(text, term, width=90):
    t = text or ""
    m = re.search(re.escape(norm(term).split()[0]) if norm(term) else r"$^", norm(t))
    if not m: return t[:width].strip()
    # map normalized offset approximately back to raw text by search on raw lower
    raw_m = re.search(re.escape(term.split()[0]), t, re.I)
    pos = raw_m.start() if raw_m else 0
    s = max(0, pos - width // 2); e = min(len(t), pos + width // 2)
    return re.sub(r"\s+", " ", t[s:e]).strip()

# ---------------------------------------------------------------- taxonomy
def induce_l2(category, items, tfidf):
    """L2 subtopics: cluster the category's inclusion phrases by co-occurrence
    in seed items; fall back to one subtopic per strong phrase."""
    incl = category.get("inclusion") or []
    if len(incl) <= 2:
        return [{"id": slug(category["id"] + "-core"), "label": category.get("label", category["id"]) + " — core",
                 "phrases": incl}]
    # phrase co-occurrence across items
    co = defaultdict(Counter)
    for it in items:
        nt = norm(it.get("text", ""))
        present = [p for p in incl if phrase_present(p, nt)]
        for a in present:
            for b in present:
                if a != b: co[a][b] += 1
    used, subs = set(), []
    for p in incl:
        if p in used: continue
        group = [p] + [q for q, c in co[p].most_common() if c >= 1 and q not in used and q != p][:2]
        for g in group: used.add(g)
        subs.append({"id": slug(category["id"] + "-" + p), "label": p, "phrases": group})
    return subs

def induce_taxonomy(items, tfidf, item_vecs):
    """No supplied taxonomy: agglomerative clustering on TF-IDF cosine."""
    idx = [i for i, it in enumerate(items) if it["text_available"]]
    clusters = [[i] for i in idx]
    def sim(a, b):
        return cosine(centroid([item_vecs[i] for i in a]), centroid([item_vecs[i] for i in b]))
    changed = True
    while changed and len(clusters) > 1:
        changed = False; best = (0.18, None, None)
        for x in range(len(clusters)):
            for y in range(x+1, len(clusters)):
                s = sim(clusters[x], clusters[y])
                if s > best[0]: best = (s, x, y)
        if best[1] is not None:
            clusters[best[1]] += clusters[best[2]]; clusters.pop(best[2]); changed = True
    cats = []
    for n, cl in enumerate(sorted(clusters, key=lambda c: -len(c)), 1):
        cen = centroid([item_vecs[i] for i in cl])
        top = [t for t, _ in sorted(cen.items(), key=lambda kv: -kv[1])[:6]]
        cats.append({"id": f"induced-{n:02d}", "label": " / ".join(top[:3]) or f"Induced {n}",
                     "definition": "Induced from TF-IDF clustering of the batch (no supplied taxonomy).",
                     "inclusion": top, "exclusion": [], "positive_examples": [], "negative_examples": [],
                     "seed_items": [items[i]["id"] for i in cl], "induced": True})
    return {"mode": "multi_label", "categories": cats, "induced": True}

def build_prototypes(taxonomy, items, tfidf, item_vecs):
    by_title = {norm(it.get("title") or ""): it for it in items}
    protos = {}
    for cat in taxonomy["categories"]:
        incl = cat.get("inclusion") or []
        seeds = []
        for ex in cat.get("positive_examples") or []:
            it = by_title.get(norm(ex))
            if it: seeds.append(it["id"])
        seeds += cat.get("seed_items") or []
        # strong matches: inclusion phrase in title or keywords
        for it in items:
            if it["id"] in seeds or not it["text_available"]: continue
            head = norm((it.get("title") or "") + " " + (it.get("keywords") or ""))
            if any(phrase_present(p, head) for p in incl): seeds.append(it["id"])
        id2idx = {it["id"]: i for i, it in enumerate(items)}
        seed_vecs = [item_vecs[id2idx[s]] for s in seeds if s in id2idx]
        phrase_vec = tfidf.vec([t for p in incl for t in content_tokens(p) * 3])
        pos = centroid(seed_vecs + ([phrase_vec] if phrase_vec else []))
        neg_phrases = (cat.get("exclusion") or []) + (cat.get("negative_examples") or [])
        neg = tfidf.vec([t for p in neg_phrases for t in content_tokens(p) * 2])
        protos[cat["id"]] = {"positive": pos, "negative": neg, "seeds": seeds,
                             "top_terms": [t for t, _ in sorted(pos.items(), key=lambda kv: -kv[1])[:12]]}
    return protos

# ---------------------------------------------------------------- classify
def classify_item(it, vec, taxonomy, protos):
    nt = norm(it.get("text", ""))
    scored = []
    for cat in taxonomy["categories"]:
        pr = protos[cat["id"]]
        sim = cosine(vec, pr["positive"])
        neg_sim = cosine(vec, pr["negative"]) if pr["negative"] else 0.0
        score = sim - 0.5 * neg_sim
        veto, veto_notes = False, []
        for ex in cat.get("exclusion") or []:
            if phrase_present(ex, nt):
                if negated_occurrence(ex, it.get("text", "")):
                    veto_notes.append(f"exclusion '{ex}' present but negated — not vetoed")
                else:
                    veto = True; veto_notes.append(f"exclusion '{ex}' present")
        # inclusion phrases under negation do not count as support
        support, negated_support = [], []
        for p in cat.get("inclusion") or []:
            if phrase_present(p, nt):
                (negated_support if negated_occurrence(p, it.get("text", "")) else support).append(p)
        if support: score += 0.03 * min(len(support), 4)
        if negated_support and not support: score -= 0.05
        contrib = sorted(((t, w * pr["positive"].get(t, 0.0)) for t, w in vec.items() if t in pr["positive"]),
                         key=lambda kv: -kv[1])[:5]
        scored.append({"category": cat["id"], "label": cat.get("label", cat["id"]),
                       "score": round(score, 4), "centroid_cosine": round(sim, 4),
                       "negative_cosine": round(neg_sim, 4), "vetoed": veto,
                       "veto_notes": veto_notes, "support_phrases": support,
                       "negated_support_phrases": negated_support,
                       "top_contributing_terms": [t for t, _ in contrib]})
    live = [s for s in scored if not s["vetoed"]]
    live.sort(key=lambda s: -s["score"])
    scored_sorted = sorted(scored, key=lambda s: -s["score"])
    if not it["text_available"] or not live or live[0]["score"] <= 0.02:
        return {"conclusion": "rejected_insufficient_evidence", "primary": None, "labels": [],
                "confidence": "none", "runner_up": None, "margin": None,
                "reason": ("no extractable text" if not it["text_available"] else "no category prototype within reach"),
                "scores": scored_sorted}
    top = live[0]; runner = live[1] if len(live) > 1 else None
    margin = round(top["score"] - (runner["score"] if runner else 0.0), 4)
    labels = [top["category"]]
    if taxonomy.get("mode") == "multi_label":
        for s in live[1:]:
            if s["score"] >= 0.6 * top["score"] and s["score"] > 0.08:
                labels.append(s["category"])
    if top["score"] >= 0.25 and margin >= 0.08: conf = "high"
    elif top["score"] >= 0.12 and margin >= 0.03: conf = "medium"
    else: conf = "low"
    conclusion = "classified" if conf in ("high", "medium") else "classified_low_confidence"
    return {"conclusion": conclusion, "primary": top["category"], "labels": labels,
            "confidence": conf, "runner_up": runner["category"] if runner else None,
            "margin": margin, "primary_score": top["score"], "scores": scored_sorted}

def pick_l2(it, cat, subs):
    nt = norm(it.get("text", ""))
    best, bestn = None, -1
    for s in subs:
        n = sum(1 for p in s["phrases"] if phrase_present(p, nt))
        if n > bestn: best, bestn = s, n
    return best or (subs[0] if subs else {"id": "core", "label": "core", "phrases": []})

# ---------------------------------------------------------------- placement
def first_author_surname(authors):
    if not authors: return "unknown-author"
    a = str(authors).split(";")[0].split(",")[0].strip()
    parts = norm(a).split()
    return slug(parts[0]) if parts else "unknown-author"

def plan_placement(records):
    """Assign target folders/names; resolve collisions; return conflicts."""
    taken = {}
    conflicts = []
    for r in records:
        if r["placement"]["folder"] is None: continue
        base = f"{first_author_surname(r['authors'])}-{r['year'] or 'unknown-year'}-{slug(r['title'] or Path(r['path']).stem)}"
        ext = r["ext"] or ".txt"
        name = base + ext
        key = (r["placement"]["folder"], name.casefold())
        if key in taken:
            other = taken[key]
            if other["sha256"] == r["sha256"]:
                r["placement"]["conflict"] = "same_target_same_hash"
                conflicts.append({"item": r["id"], "kind": "same_target_same_hash", "with": other["id"],
                                  "conclusion": "duplicate content at same target; second copy archived as duplicate"})
            else:
                n = 2
                while (r["placement"]["folder"], f"{base}-v{n}{ext}".casefold()) in taken: n += 1
                name = f"{base}-v{n}{ext}"
                r["placement"]["conflict"] = "name_collision_different_content"
                conflicts.append({"item": r["id"], "kind": "name_collision_different_content", "with": other["id"],
                                  "conclusion": f"renamed to {name}; no overwrite"})
                key = (r["placement"]["folder"], name.casefold())
        taken[key] = r
        r["placement"]["filename"] = name
        r["placement"]["target_path"] = f"{r['placement']['folder']}/{name}"
    return conflicts

def cluster_versions(records):
    """Link duplicates/versions by hash -> DOI -> normalized title+author."""
    parent = {r["id"]: r["id"] for r in records}
    def find(x):
        while parent[x] != x: parent[x] = parent[parent[x]]; x = parent[x]
        return x
    def union(a, b, basis):
        ra, rb = find(a), find(b)
        if ra != rb: parent[rb] = ra
        links.append({"a": a, "b": b, "basis": basis})
    links = []
    by_hash, by_doi, by_title = defaultdict(list), defaultdict(list), defaultdict(list)
    for r in records:
        if r["sha256"]: by_hash[r["sha256"]].append(r["id"])
        if r["doi_valid"]: by_doi[r["doi"]].append(r["id"])
        tk = norm(r["title"] or "")
        if tk: by_title[(tk, first_author_surname(r["authors"]))].append(r["id"])
    for basis, groups in (("sha256", by_hash), ("doi", by_doi), ("title+author", by_title)):
        for g in groups.values():
            for other in g[1:]: union(g[0], other, basis)
    clusters = defaultdict(list)
    for r in records: clusters[find(r["id"])].append(r)
    out = []
    rank = {"published": 0, "unknown": 1, "revised": 1, "supplement": 2, "preprint": 3}
    for n, (root, members) in enumerate(sorted([c for c in clusters.items() if len(c[1]) > 1]), 1):
        members_sorted = sorted(members, key=lambda r: (rank.get(r["version_kind"], 1),
                                                         -(1 if r["doi_valid"] else 0), r["id"]))
        canon = members_sorted[0]
        roles = {}
        for r in members:
            if r["id"] == canon["id"]: roles[r["id"]] = "canonical"
            elif r["sha256"] == canon["sha256"]: roles[r["id"]] = "exact_duplicate"
            elif r["version_kind"] == "preprint": roles[r["id"]] = "preprint_version"
            elif r["version_kind"] == "supplement": roles[r["id"]] = "supplement"
            else: roles[r["id"]] = "related_version"
        kind = ("exact_duplicate" if all(r["sha256"] == canon["sha256"] for r in members)
                else "version_cluster" if any(r["version_kind"] == "preprint" for r in members)
                else "related_cluster")
        out.append({"cluster_id": f"VC{n}", "kind": kind, "canonical": canon["id"],
                    "members": [r["id"] for r in members], "roles": roles,
                    "links": [l for l in links if l["a"] in roles and l["b"] in roles]})
    return out

# ---------------------------------------------------------------- case plumbing
def read_case(case_path):
    case = load_json(case_path, {}) or {}
    contract = case.get("output_contract") or case.get("contract") or []
    if isinstance(contract, dict): contract = list(contract.keys())
    contract = [str(c) for c in contract]
    if "case_id" not in contract: contract = ["case_id"] + contract
    return case, contract

def inventory(case, input_dir):
    input_dir = Path(input_dir)
    files = []
    if input_dir.exists():
        for p in sorted(input_dir.rglob("*")):
            if p.is_file(): files.append(p)
    records, sidecars, admin_notes = [], [], []
    sidecar_meta = {}
    for p in files:
        rel = str(p.relative_to(input_dir))
        name = p.name.casefold()
        if name in ("case.json", "task.md"): continue
        if name.startswith("metadata") and p.suffix.casefold() in (".csv", ".json"):
            sidecars.append(rel)
            try:
                if p.suffix.casefold() == ".csv":
                    for row in csv.DictReader(io.StringIO(p.read_text(encoding="utf-8", errors="ignore"))):
                        fn = (row.get("filename") or row.get("file") or "").strip()
                        if fn: sidecar_meta[fn] = {k: v for k, v in row.items() if v}
                else:
                    data = load_json(p, {})
                    if isinstance(data, dict):
                        for fn, meta in data.items():
                            if isinstance(meta, dict): sidecar_meta[fn] = meta
            except Exception: pass
            continue
        if "admin" in name and p.suffix.casefold() in (".md", ".txt"):
            admin_notes.append({"path": rel, "text": p.read_text(encoding="utf-8", errors="ignore")[:4000]})
            sidecars.append(rel); continue
        records.append((p, rel))
    items = []
    for i, (p, rel) in enumerate(records, 1):
        try:
            rec = extract_file(p, rel)
        except Exception as e:
            rec = {"path": rel, "ext": p.suffix.casefold(), "size": 0, "sha256": None,
                   "text": "", "text_available": False, "extraction_note": f"unreadable:{type(e).__name__}",
                   "title": None, "authors": None, "year": None, "year_source": None, "year_events": {},
                   "venue": None, "keywords": None, "abstract": None, "doi": None, "doi_valid": False,
                   "version_kind": "unknown", "version_source": None, "doc_type": "unknown",
                   "mode_octal": None, "readable": False, "writable": False, "damaged_ratio": 0, "encoding": None}
        rec["id"] = f"item-{i:03d}"
        rec["source_path"] = str(p)
        # case-embedded + sidecar metadata outrank PDF metadata
        embedded = {}
        for src in (case.get("items") or case.get("records") or []):
            if isinstance(src, dict) and (src.get("path") == rel or src.get("filename") == p.name):
                embedded = src
        meta = dict(sidecar_meta.get(p.name, {})); meta.update(embedded)
        sources = {}
        for k in ("title", "authors", "venue", "keywords", "abstract"):
            if meta.get(k) and not rec.get(k): rec[k] = meta[k]; sources[k] = "case_or_sidecar_record"
        if meta.get("year") and not rec.get("year"):
            try: rec["year"] = int(meta["year"]); rec["year_source"] = "case_or_sidecar_record"
            except Exception: pass
        if meta.get("doi") and not rec.get("doi"):
            rec["doi"] = clean_doi(meta["doi"]); rec["doi_valid"] = bool(rec["doi"] and re.match(r"^10\.\d{4,9}/\S+$", rec["doi"]))
            sources["doi"] = "case_or_sidecar_record"
        rec["metadata_sources"] = sources
        items.append(rec)
    return items, sidecars, admin_notes

def search_answers(questions, records, tfidf, item_vecs):
    out = []
    filed = [(r, v) for r, v in zip(records, item_vecs) if r["classification"]["conclusion"] != "rejected_insufficient_evidence"]
    for q in questions or []:
        qv = tfidf.vec(content_tokens(q))
        scored = sorted(((cosine(qv, v), r) for r, v in filed), key=lambda x: -x[0])
        hits = [{"item": r["id"], "path": r["path"], "title": r["title"], "score": round(s, 4),
                 "primary_category": r["classification"]["primary"]} for s, r in scored if s >= 0.08][:5]
        # published/preprint wording ranks matching version first
        ql = q.casefold()
        if hits and ("published" in ql or "正式" in q):
            hits.sort(key=lambda h: 0 if next(r for r in records if r["id"] == h["item"])["version_kind"] in ("published", "unknown") else 1)
        out.append({"question": q, "status": "answered" if hits else "no_hit_in_library", "hits": hits})
    return out

ALIASES = {
    "taxonomy_tree": ["taxonomy", "taxonomy_tree", "分类体系", "类目", "层级", "hierarchy"],
    "inventory": ["inventory", "文件清单", "清单", "input_files"],
    "classification": ["classification", "分类结果", "分类", "assignments"],
    "placement_plan": ["placement", "placement_plan", "落位", "目录", "organized", "manifest", "操作记录", "rename", "命名"],
    "duplicates_and_versions": ["duplicates", "versions", "去重", "版本关系", "version_relations"],
    "conflicts": ["conflicts", "冲突"],
    "search_results": ["search", "search_results", "检索", "questions"],
    "index": ["index", "索引", "library_index"],
    "uncertainties": ["uncertainties", "uncertainty", "不确定", "review_queue", "待复核"],
    "change_log": ["change_log", "变更", "日志", "audit"],
    "summary": ["summary", "摘要", "overview"],
    "prototypes": ["prototypes", "原型", "centroid", "质心"],
    "evidence": ["evidence", "证据", "evidence_chain"],
    "metadata": ["metadata", "元数据"],
    "file_types": ["file_types", "文件类型"],
    "permissions": ["permissions", "权限"],
}
def fill_contract(contract, facts):
    result, unfilled = {}, []
    flat = {}
    for k, v in facts.items():
        flat[norm(k).replace(" ", "_")] = v
        for a in ALIASES.get(k, []): flat.setdefault(norm(a).replace(" ", "_"), v)
    for field in contract:
        key = norm(field).replace(" ", "_")
        if key in flat: result[field] = flat[key]; continue
        # token-overlap fallback (CJK bigrams included via tokens())
        ft = set(tokens(field)); best, bestn = None, 0
        for k, v in facts.items():
            overlap = len(ft & set(tokens(k + " " + " ".join(ALIASES.get(k, [])))))
            if overlap > bestn: best, bestn = v, overlap
        if best is not None and bestn >= 1: result[field] = best
        else: result[field] = None; unfilled.append(field)
    return result, unfilled

# ---------------------------------------------------------------- pipeline
def run_pipeline(case, contract, input_dir, work_dir, output_dir, decisions):
    work_dir, output_dir = Path(work_dir), Path(output_dir)
    work_dir.mkdir(parents=True, exist_ok=True); output_dir.mkdir(parents=True, exist_ok=True)
    items, sidecars, admin_notes = inventory(case, input_dir)
    docs_tokens = [content_tokens((it.get("title") or "") + " " + (it.get("keywords") or "") + " " +
                                  (it.get("abstract") or "") + " " + (it.get("text") or "")) for it in items]
    tfidf = Tfidf(docs_tokens)
    item_vecs = []
    for it, toks in zip(items, docs_tokens):
        boost = {t: 3.0 for t in content_tokens(it.get("title") or "")}
        boost.update({t: 2.0 for t in content_tokens(it.get("keywords") or "")})
        item_vecs.append(tfidf.vec(toks, boost))
    taxonomy = case.get("taxonomy") or induce_taxonomy(items, tfidf, item_vecs)
    if not taxonomy.get("categories"):
        taxonomy = induce_taxonomy(items, tfidf, item_vecs)
    taxonomy.setdefault("mode", "multi_label")
    protos = build_prototypes(taxonomy, items, tfidf, item_vecs)
    l2_map = {c["id"]: induce_l2(c, items, tfidf) for c in taxonomy["categories"]}
    cat_by_id = {c["id"]: c for c in taxonomy["categories"]}
    change_log = []
    if taxonomy.get("induced"):
        change_log.append({"event": "taxonomy_induced", "detail": f"{len(taxonomy['categories'])} L1 domains from TF-IDF clustering"})
    # decisions (flat file) application
    dec_by_id = {d.get("id"): d for d in (decisions.get("items") or []) if isinstance(d, dict)}
    records = []
    for it, vec in zip(items, item_vecs):
        cls = classify_item(it, vec, taxonomy, protos)
        d = dec_by_id.get(it["id"]) or {}
        if d.get("primary_category") and d["primary_category"] in cat_by_id:
            cls = {"conclusion": "classified", "primary": d["primary_category"],
                   "labels": d.get("labels") or [d["primary_category"]],
                   "confidence": "review_confirmed", "runner_up": cls.get("runner_up"),
                   "margin": cls.get("margin"), "primary_score": cls.get("primary_score"),
                   "scores": cls["scores"], "review_rationale": d.get("rationale"),
                   "review_evidence_quote": d.get("evidence_quote")}
            change_log.append({"event": "review_override", "item": it["id"], "to": d["primary_category"]})
        elif d.get("decision") == "reject":
            cls = {**cls, "conclusion": "rejected_by_review", "primary": None, "labels": [],
                   "reason": d.get("rationale") or "rejected in review"}
            change_log.append({"event": "review_reject", "item": it["id"]})
        for corr in decisions.get("metadata_corrections") or []:
            if corr.get("id") == it["id"] and corr.get("source"):
                for k in ("title", "authors", "year", "venue", "doi"):
                    if corr.get(k) is not None:
                        it[k] = corr[k]; it.setdefault("metadata_sources", {})[k] = corr["source"]
                change_log.append({"event": "metadata_correction", "item": it["id"], "source": corr["source"]})
        # evidence anchors from top contributing terms
        anchors = []
        if cls.get("primary"):
            top = next((s for s in cls["scores"] if s["category"] == cls["primary"]), None)
            if top:
                for t in top["top_contributing_terms"][:3]:
                    anchors.append({"term": t, "quote": quote_around(it.get("text", ""), t), "locator": f"{it['path']}#body"})
                for p in top["support_phrases"][:2]:
                    anchors.append({"term": p, "quote": quote_around(it.get("text", ""), p), "locator": f"{it['path']}#body"})
        # placement
        if cls["conclusion"] in ("classified", "classified_low_confidence"):
            cat = cat_by_id[cls["primary"]]
            l2 = pick_l2(it, cat, l2_map[cls["primary"]])
            folder = f"library/{slug(cat.get('label', cat['id']))}/{slug(l2['label'])}/{it['doc_type']}/{it['year'] or 'unknown-year'}"
            placement = {"folder": folder, "l1": cat["id"], "l2": l2["id"], "l2_label": l2["label"],
                         "doc_type": it["doc_type"], "year_axis": it["year"], "conflict": None,
                         "filename": None, "target_path": None, "conclusion": "filed"}
        elif cls["conclusion"] == "rejected_by_review":
            placement = {"folder": None, "l1": None, "l2": None, "l2_label": None, "doc_type": it["doc_type"],
                         "year_axis": it["year"], "conflict": None, "filename": None, "target_path": None,
                         "conclusion": "rejected_by_review"}
        else:
            placement = {"folder": None, "l1": None, "l2": None, "l2_label": None, "doc_type": it["doc_type"],
                         "year_axis": it["year"], "conflict": None, "filename": None, "target_path": None,
                         "conclusion": "rejected_insufficient_evidence"}
        rec = {k: it.get(k) for k in ("id", "path", "ext", "size", "sha256", "mode_octal", "readable", "writable",
                                      "title", "authors", "year", "year_source", "year_events", "venue", "keywords",
                                      "doi", "doi_valid", "version_kind", "version_source", "doc_type",
                                      "text_available", "encoding", "damaged_ratio", "extraction_note", "metadata_sources")}
        rec["classification"] = {k: cls.get(k) for k in ("conclusion", "primary", "labels", "confidence", "runner_up", "margin", "primary_score", "reason")}
        rec["scores"] = cls["scores"]
        rec["evidence_anchors"] = anchors
        rec["placement"] = placement
        rec["_source_path"] = it["source_path"]
        records.append(rec)
    # version clusters adjust placement for duplicates/preprints
    clusters = cluster_versions(records)
    role_of = {}
    for c in clusters:
        for mid, role in c["roles"].items(): role_of[mid] = (c["cluster_id"], role)
    for r in records:
        if r["id"] in role_of:
            cid, role = role_of[r["id"]]
            r["version_cluster"] = cid; r["version_role"] = role
            if role == "exact_duplicate" and r["placement"]["folder"]:
                r["placement"]["folder"] = f"library/_archive/duplicates/{cid}"
                r["placement"]["conclusion"] = "archived_duplicate"
            elif role == "preprint_version" and r["placement"]["folder"]:
                r["placement"]["folder"] = f"library/_archive/versions/{cid}"
                r["placement"]["conclusion"] = "archived_preprint"
            elif role == "supplement":
                r["placement"]["conclusion"] = "filed_supplement"
    conflicts = plan_placement(records)
    # admin-note vs hash conflicts
    by_name = {Path(r["path"]).name: r for r in records}
    for note in admin_notes:
        if not re.search(r"(?i)revised|修订", note["text"]): continue
        named = sorted((note["text"].find(name), name) for name in by_name if name in note["text"])
        if not named: continue
        r = by_name[named[0][1]]  # the claimed-revised file is named first
        twins = [o for o in records if o["sha256"] == r["sha256"] and o["id"] != r["id"]]
        if twins:
            conflicts.append({"item": r["id"], "kind": "admin_note_claims_revision_but_hash_identical",
                              "with": twins[0]["id"],
                              "conclusion": "note contradicts hash; treated as exact duplicate, conflict reported not resolved by preference"})
    # organized copies (originals untouched)
    lib_root = output_dir / "library"
    if lib_root.exists(): shutil.rmtree(lib_root)
    manifest = []
    for r in records:
        entry = {"item": r["id"], "source": r["path"], "sha256_before": r["sha256"],
                 "target": r["placement"]["target_path"], "op": "none" if not r["placement"]["target_path"] else "copy",
                 "inverse": "delete the organized copy at target; original untouched",
                 "conclusion": r["placement"]["conclusion"]}
        if r["placement"]["target_path"]:
            dst = output_dir / r["placement"]["target_path"]
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(r["_source_path"], dst)
            entry["sha256_after"] = sha256_bytes(dst.read_bytes())
            entry["hash_verified"] = entry["sha256_after"] == r["sha256"]
        manifest.append(entry)
    # index + search
    questions = case.get("questions") or case.get("search_questions") or []
    search = search_answers(questions, records, tfidf, item_vecs)
    index_rows = [{"item": r["id"], "title": r["title"], "authors": r["authors"], "year": r["year"],
                   "primary_category": r["classification"]["primary"], "labels": r["classification"]["labels"],
                   "target_path": r["placement"]["target_path"], "doi": r["doi"], "doc_type": r["doc_type"]}
                  for r in records]
    inverted = defaultdict(list)
    for r, toks in zip(records, docs_tokens):
        for t in set(toks): inverted[t].append(r["id"])
    taxonomy_tree = {"mode": taxonomy.get("mode"), "induced": bool(taxonomy.get("induced")),
                     "levels": ["L1 domain", "L2 subtopic", "facet: doc_type", "facet: year"],
                     "categories": [{"id": c["id"], "label": c.get("label", c["id"]),
                                     "definition": c.get("definition"), "inclusion": c.get("inclusion") or [],
                                     "exclusion": c.get("exclusion") or [], "boundary_rule": c.get("boundary_rule"),
                                     "l2_subtopics": l2_map[c["id"]],
                                     "prototype_top_terms": protos[c["id"]]["top_terms"],
                                     "prototype_seeds": protos[c["id"]]["seeds"],
                                     "member_count": sum(1 for r in records if r["classification"]["primary"] == c["id"])}
                                    for c in taxonomy["categories"]]}
    counts = Counter(r["classification"]["conclusion"] for r in records)
    uncertainties = [{"item": r["id"], "conclusion": r["classification"]["conclusion"],
                      "confidence": r["classification"]["confidence"],
                      "primary": r["classification"]["primary"], "runner_up": r["classification"]["runner_up"],
                      "margin": r["classification"]["margin"],
                      "settling_evidence": ("confirm or override in decisions.json with a quote from the item"
                                            if r["classification"]["conclusion"] == "classified_low_confidence"
                                            else "supply extractable text or metadata for this item")}
                     for r in records if r["classification"]["conclusion"] in ("classified_low_confidence", "rejected_insufficient_evidence")]
    file_types = {"by_extension": dict(Counter(r["ext"] or "(none)" for r in records)),
                  "by_doc_type": dict(Counter(r["doc_type"] for r in records)),
                  "no_text_layer": [r["id"] for r in records if not r["text_available"]],
                  "encoding_damaged": [r["id"] for r in records if r["damaged_ratio"] and r["damaged_ratio"] > 0.005]}
    facts = {
        "case_id": case.get("case_id"),
        "summary": {"items": len(records), "sidecar_evidence_files": sidecars,
                    "conclusions": dict(counts), "clusters": len(clusters), "conflicts": len(conflicts),
                    "method": "L1/L2 taxonomy induction + TF-IDF prototype-centroid classification + placement planning"},
        "taxonomy_tree": taxonomy_tree,
        "inventory": [{"item": r["id"], "path": r["path"], "sha256": r["sha256"], "size": r["size"],
                       "ext": r["ext"], "readable": r["readable"], "mode_octal": r["mode_octal"],
                       "text_available": r["text_available"], "extraction_note": r["extraction_note"]} for r in records],
        "classification": [{"item": r["id"], "path": r["path"], **r["classification"],
                            "evidence_anchors": r["evidence_anchors"],
                            "scores": [{k: s[k] for k in ("category", "score", "centroid_cosine", "negative_cosine", "vetoed", "support_phrases")} for s in r["scores"]]}
                           for r in records],
        "placement_plan": [{"item": r["id"], "source": r["path"], **r["placement"]} for r in records],
        "duplicates_and_versions": clusters,
        "conflicts": conflicts,
        "search_results": search,
        "index": {"rows": index_rows, "inverted_index_terms": len(inverted)},
        "uncertainties": uncertainties,
        "change_log": change_log,
        "prototypes": {cid: {"top_terms": p["top_terms"], "seeds": p["seeds"]} for cid, p in protos.items()},
        "evidence": [{"item": r["id"], "anchors": r["evidence_anchors"]} for r in records],
        "metadata": [{"item": r["id"], "title": r["title"], "authors": r["authors"], "year": r["year"],
                      "year_source": r["year_source"], "year_events": r["year_events"], "venue": r["venue"],
                      "doi": r["doi"], "doi_valid": r["doi_valid"], "version_kind": r["version_kind"],
                      "sources": r["metadata_sources"]} for r in records],
        "file_types": file_types,
        "permissions": [{"item": r["id"], "mode_octal": r["mode_octal"], "readable": r["readable"], "writable": r["writable"]} for r in records],
    }
    result, unfilled = fill_contract(contract, facts)
    result["case_id"] = case.get("case_id")
    missing = []
    for u in uncertainties: missing.append(f"{u['item']}: {u['conclusion']} ({u['settling_evidence']})")
    for c in conflicts: missing.append(f"conflict {c['item']}: {c['kind']} — {c['conclusion']}")
    for s in search:
        if s["status"] == "no_hit_in_library": missing.append(f"search no-hit: {s['question']}")
    for f in unfilled: missing.append(f"contract field unfilled: {f}")
    status = "completed" if not missing else "partial"
    if "status" in contract:
        result["status"] = status
        if "status" in unfilled:
            unfilled.remove("status")
            missing = [m for m in missing if m != "contract field unfilled: status"]
            status = "completed" if not missing else "partial"
            result["status"] = status
    result["_status"] = status
    result["unfilled_contract_fields"] = unfilled
    result["missing"] = missing
    # write outputs
    for r in records: r.pop("_source_path", None)
    write_json(output_dir / "result.json", result)
    write_json(output_dir / "classification.json", {"taxonomy_tree": taxonomy_tree, "records": records})
    write_json(output_dir / "placement_plan.json", {"manifest": manifest, "conflicts": conflicts, "clusters": clusters})
    write_json(output_dir / "library_index.json", {"rows": index_rows, "inverted_index": {k: v for k, v in sorted(inverted.items())}})
    write_json(output_dir / "search_results.json", search)
    with open(output_dir / "library_index.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["item", "title", "authors", "year", "primary_category", "target_path", "doi", "doc_type"])
        w.writeheader()
        for row in index_rows: w.writerow({k: row.get(k) for k in w.fieldnames})
    (output_dir / "INDEX.md").write_text("# Library index\n\n" + "\n".join(
        f"- {r['id']} · {r['title'] or r['path']} → {r['placement']['target_path'] or r['placement']['conclusion']}" for r in records) + "\n", encoding="utf-8")
    audit = ["# Audit report", "",
             f"Items: {len(records)} · conclusions: {dict(counts)} · clusters: {len(clusters)} · conflicts: {len(conflicts)}",
             f"Status: {status}", "", "## Per-item conclusions"]
    for r in records:
        c = r["classification"]
        audit.append(f"- {r['id']} `{r['path']}` → {c['conclusion']} primary={c['primary']} conf={c['confidence']} "
                     f"margin={c['margin']} target={r['placement']['target_path']}")
    audit += ["", "## Conflicts"] + ([f"- {c['item']}: {c['kind']} — {c['conclusion']}" for c in conflicts] or ["- none"])
    audit += ["", "## Rollback", "Delete organized copies listed in placement_plan.json manifest; originals were never moved."]
    (output_dir / "audit_report.md").write_text("\n".join(audit) + "\n", encoding="utf-8")
    # work files: flat decisions template for the agent
    dec_path = work_dir / "decisions.json"
    if not dec_path.exists() or decisions.get("_regenerate"):
        write_json(dec_path, {"items": [{"id": u["item"], "primary_category": u["primary"],
                                         "rationale": "", "evidence_quote": ""} for u in uncertainties],
                              "metadata_corrections": []})
    write_json(work_dir / "state.json", {"case_id": case.get("case_id"), "items": len(records),
                                         "contract": contract, "input_dir": str(input_dir)})
    return {"records": records, "missing": missing, "status": status, "unfilled": unfilled, "counts": dict(counts)}

def print_missing(out):
    print(f"items={len(out['records'])} conclusions={out['counts']} status={out['status']}")
    if out["missing"]:
        print("MISSING:")
        for m in out["missing"]: print(f"  - {m}")
    else:
        print("MISSING: none")

def verify(case, contract, work_dir, output_dir):
    output_dir = Path(output_dir); checks = []
    result = load_json(output_dir / "result.json", {})
    cls = load_json(output_dir / "classification.json", {})
    plan = load_json(output_dir / "placement_plan.json", {})
    records = cls.get("records") or []
    checks.append(("result_exists", bool(result)))
    checks.append(("case_id_matches", result.get("case_id") == case.get("case_id")))
    checks.append(("contract_fields_present", all(f in result for f in contract)))
    checks.append(("every_item_has_final_conclusion",
                   bool(records) and all(r["classification"]["conclusion"] in
                       ("classified", "classified_low_confidence", "rejected_insufficient_evidence", "rejected_by_review") for r in records)))
    checks.append(("no_pending_bucket", all("needs_human" not in json.dumps(r["classification"]) for r in records)))
    targets = [r["placement"]["target_path"] for r in records if r["placement"]["target_path"]]
    checks.append(("placement_targets_unique", len(targets) == len(set(t.casefold() for t in targets))))
    hashes_ok = True
    for e in plan.get("manifest") or []:
        if e.get("target"):
            p = output_dir / e["target"]
            if not p.exists() or sha256_bytes(p.read_bytes()) != e["sha256_before"]: hashes_ok = False
    checks.append(("organized_copies_hash_verified", hashes_ok))
    checks.append(("classified_have_evidence_or_review", all(
        (r["evidence_anchors"] or r["classification"]["confidence"] == "review_confirmed")
        for r in records if r["classification"]["conclusion"] == "classified")))
    idx = load_json(output_dir / "library_index.json", {})
    checks.append(("index_covers_all_items", len(idx.get("rows") or []) == len(records)))
    failed = [n for n, ok in checks if not ok]
    for n, ok in checks: print(f"  {'PASS' if ok else 'FAIL'} {n}")
    print("SELF_CHECK: PASS" if not failed else f"SELF_CHECK: FAIL ({', '.join(failed)})")
    return 0 if not failed else 1

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("command", nargs="?", choices=["init", "build", "verify"])
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--input-dir", default="/input")
    ap.add_argument("--work-dir", default="/app/work/classify")
    ap.add_argument("--output-dir", default="/app/output")
    ap.add_argument("--auto", action="store_true", help="run init+build+verify in one go")
    args = ap.parse_args()
    case, contract = read_case(args.case)
    work_dir = Path(args.work_dir)
    if args.auto or args.command == "init":
        out = run_pipeline(case, contract, args.input_dir, work_dir, args.output_dir, {"_regenerate": True})
        print_missing(out)
        if args.auto:
            dec = load_json(work_dir / "decisions.json", {})
            out = run_pipeline(case, contract, args.input_dir, work_dir, args.output_dir, dec)
            print_missing(out)
            return verify(case, contract, work_dir, args.output_dir)
        return 0
    if args.command == "build":
        dec = load_json(work_dir / "decisions.json", {})
        state = load_json(work_dir / "state.json", {})
        out = run_pipeline(case, contract, state.get("input_dir") or args.input_dir, work_dir, args.output_dir, dec)
        print_missing(out)
        return 0
    if args.command == "verify":
        return verify(case, contract, work_dir, args.output_dir)
    ap.print_help(); return 2

if __name__ == "__main__":
    sys.exit(main())
