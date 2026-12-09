#!/usr/bin/env python3
"""Evidence-card extraction + bibliographic fingerprint dedup.

Zhouxi lit-screening engine, module 1 of 3. Standard library only.

An evidence card is a structured, quoted summary of one candidate record:
one slot per screening dimension (population / intervention / comparator /
outcome / design / sample / effect), each slot carrying the exact sentence
that supports it and a polarity (present / negated / absent / cannot_judge).
Cards — not raw keyword counts — are what the tournament module compares.
"""
import re
import unicodedata

NEGATORS_EN = ("no", "not", "without", "never", "non", "none", "neither",
               "nor", "absence of", "failed to", "did not", "does not",
               "was not", "were not", "no longer")
NEGATORS_ZH = ("未", "无", "不", "没有", "并非", "未使用", "未采用", "不含")

STOPWORDS = set("""the a an and or of for in on to with without by from at as is are was were be been
being this that these those it its we our their they them he she his her than then such into over
under between among within per via et al study studies research paper article effect effects result
results using used use based analysis data method methods approach group groups patient patients""".split())

# Bilingual concept expansions: a Chinese question must be able to screen
# English records and vice versa. Keys are canonical concepts.
CONCEPTS = {
    "adolescent": ["adolescent", "adolescents", "teenager", "youth", "青少年", "未成年"],
    "adult": ["adult", "adults", "成人", "成年人"],
    "children": ["child", "children", "pediatric", "儿童", "小儿"],
    "older": ["older adults", "elderly", "aged", "老年", "老年人"],
    "patient": ["patient", "patients", "患者", "病人"],
    "smoker": ["smoker", "smokers", "smoking", "吸烟者", "吸烟"],
    "smoking cessation": ["smoking cessation", "quit smoking", "tobacco cessation",
                          "戒烟", "戒除吸烟"],
    "chatbot": ["chatbot", "conversational agent", "virtual assistant",
                "聊天机器人", "对话机器人", "智能助手"],
    "digital intervention": ["digital intervention", "mobile app", "text message",
                             "数字干预", "移动应用", "短信干预"],
    "acupuncture": ["acupuncture", "针灸", "电针"],
    "low back pain": ["low back pain", "back pain", "腰痛", "下腰痛"],
    "anxiety": ["anxiety", "anxious", "焦虑"],
    "depression": ["depression", "depressive", "抑郁"],
    "pain": ["pain", "疼痛"],
    "exercise": ["exercise", "physical activity", "运动", "锻炼"],
    "knee osteoarthritis": ["knee osteoarthritis", "osteoarthritis", "膝骨关节炎", "骨关节炎"],
    "diabetes": ["diabetes", "diabetic", "糖尿病"],
    "blood pressure": ["blood pressure", "hypertension", "血压", "高血压"],
    "sleep": ["sleep", "insomnia", "睡眠", "失眠"],
    "cancer": ["cancer", "tumor", "tumour", "癌症", "肿瘤"],
    "cognitive": ["cognitive", "cognition", "认知"],
    "rehabilitation": ["rehabilitation", "康复"],
    "therapy": ["therapy", "treatment", "治疗", "疗法"],
    "intervention": ["intervention", "干预"],
    "efficacy": ["efficacy", "effectiveness", "疗效", "效果"],
    "improve": ["improve", "improvement", "改善", "提高"],
    "reduce": ["reduce", "reduction", "减少", "降低"],
    "quit rate": ["quit rate", "abstinence", "cessation rate", "戒烟率", "戒断率"],
    "randomized": ["randomized", "randomised", "randomly assigned", "随机"],
    "review": ["systematic review", "meta-analysis", "系统综述", "荟萃分析", "综述"],
    "animal": ["mouse", "mice", "rat", "rats", "animal model", "小鼠", "大鼠", "动物模型"],
    "in vitro": ["in vitro", "cell culture", "体外", "细胞培养"],
    "accuracy": ["accuracy", "factual accuracy", "准确性", "准确率"],
    "retrieval": ["retrieval-augmented", "retrieval augmented", "rag", "检索增强"],
    "biomedical": ["biomedical", "medical", "生物医学", "医学"],
    "mindfulness": ["mindfulness", "正念"],
    "weight": ["weight loss", "obesity", "减肥", "肥胖"],
    "vaccine": ["vaccine", "vaccination", "疫苗"],
    "antibiotic": ["antibiotic", "抗生素"],
    "surgery": ["surgery", "surgical", "手术"],
    "nursing": ["nursing", "nurse", "护理"],
    "education": ["education", "teaching", "教育", "教学"],
    "learning": ["learning", "学习"],
}

DESIGN_SIGNALS = [
    ("meta_analysis", 1.0, ["meta-analysis", "meta analysis", "荟萃分析", "元分析"]),
    ("systematic_review", 0.95, ["systematic review", "系统综述", "系统评价"]),
    ("rct", 0.9, ["randomized controlled", "randomised controlled", "randomly assigned",
                  "randomized trial", "randomised trial", "随机对照", "随机分组"]),
    ("cohort", 0.7, ["cohort study", "prospective cohort", "队列研究", "前瞻性队列"]),
    ("case_control", 0.6, ["case-control", "case control", "病例对照"]),
    ("cross_sectional", 0.5, ["cross-sectional", "cross sectional", "横断面"]),
    ("guideline", 0.6, ["guideline", "指南", "共识"]),
    ("case_report", 0.25, ["case report", "病例报告", "个案报道"]),
    ("editorial", 0.05, ["editorial", "社论", "述评"]),
    ("preprint", 0.35, ["preprint", "medrxiv", "biorxiv", "arxiv", "预印本"]),
    ("methods", 0.45, ["benchmark", "framework", "方法学", "基准测试"]),
    ("review", 0.55, ["narrative review", "literature review", "综述", "文献综述"]),
]

TYPE_ALIASES = {
    "rct": "rct", "randomized controlled trial": "rct", "randomised controlled trial": "rct",
    "随机对照试验": "rct", "meta-analysis": "meta_analysis", "meta_analysis": "meta_analysis",
    "荟萃分析": "meta_analysis", "systematic review": "systematic_review",
    "systematic_review": "systematic_review", "系统综述": "systematic_review",
    "cohort": "cohort", "队列研究": "cohort", "case-control": "case_control",
    "case_control": "case_control", "cross-sectional": "cross_sectional",
    "cross_sectional": "cross_sectional", "case report": "case_report",
    "case_report": "case_report", "editorial": "editorial", "社论": "editorial",
    "preprint": "preprint", "预印本": "preprint", "review": "review", "综述": "review",
    "guideline": "guideline", "methods": "methods", "trial": "rct",
}
DESIGN_STRENGTH = {name: s for name, s, _ in DESIGN_SIGNALS}
DESIGN_STRENGTH.update({"other": 0.3, "unknown": 0.3})


def norm_text(s):
    if s is None:
        return ""
    s = unicodedata.normalize("NFKC", str(s))
    return re.sub(r"\s+", " ", s).strip()


def sentences(text):
    text = norm_text(text)
    if not text:
        return []
    parts = re.split(r"(?<=[.!?。！？])\s+", text)
    return [p.strip() for p in parts if p.strip()]


def _latin_hits(keyword, text_low):
    """Word-boundary latin keyword hits: 'rat' must not fire inside 'rate'."""
    kw = keyword.lower().strip()
    if not kw:
        return []
    # plural "s" only: "rat"+"es" would fire inside "rates" (quit rates)
    pat = r"(?<![a-z0-9])" + re.escape(kw) + r"(?:s)?(?![a-z0-9])"
    return [m.start() for m in re.finditer(pat, text_low)]


def _is_cjk(s):
    return any("\u4e00" <= ch <= "\u9fff" for ch in s)


def find_keyword(keyword, text):
    """Return (found, negated) for one keyword in text, polarity-aware."""
    if not keyword or not text:
        return False, False
    low = text.lower()
    if _is_cjk(keyword):
        idx = low.find(keyword.lower())
        if idx < 0:
            return False, False
        window = low[max(0, idx - 6):idx]
        negated = any(n in window for n in NEGATORS_ZH)
        return True, negated
    hits = _latin_hits(keyword, low)
    if not hits:
        # multiword phrase: proximity fallback (all content tokens within 6 words)
        toks = [t for t in re.split(r"[^a-z0-9]+", keyword.lower()) if len(t) > 2]
        if len(toks) >= 2:
            words = re.findall(r"[a-z0-9]+", low)
            pos = {t: [i for i, w in enumerate(words) if w == t or w == t + "s"] for t in toks}
            if all(pos[t] for t in toks):
                for i in pos[toks[0]]:
                    if all(any(abs(j - i) <= 6 for j in pos[t]) for t in toks[1:]):
                        window = " ".join(words[max(0, i - 4):i])
                        return True, any(n in window for n in NEGATORS_EN)
        return False, False
    for h in hits:
        before = low[max(0, h - 40):h]
        negated = any(re.search(r"(?<![a-z])" + re.escape(n) + r"(?![a-z])", before)
                      for n in NEGATORS_EN)
        if not negated:
            # post-posed negation: "smoking cessation was not an outcome",
            # "cessation was not assessed" — negator follows the keyword
            after = low[h:h + 60]
            negated = bool(re.search(
                r"\b(was|is|were|are|be|been)\s+not\b"
                r"|\bnot\s+(assessed|measured|evaluated|reported|an outcome|a primary outcome)\b"
                r"|\bno longer\b", after))
        if not negated:
            return True, False
    return True, True


def expand_concepts(keywords):
    """Add bilingual equivalents for any keyword matching a known concept."""
    out = []
    seen = set()
    for kw in keywords:
        k = norm_text(kw)
        if k and k.lower() not in seen:
            out.append(k); seen.add(k.lower())
    for concept, forms in CONCEPTS.items():
        low_forms = [f.lower() for f in forms] + [concept.lower()]
        if any(k.lower() in low_forms for k in out):
            for f in forms:
                if f.lower() not in seen:
                    out.append(f); seen.add(f.lower())
    return out


def canonical_doi(doi):
    if not doi:
        return None
    d = str(doi).strip().lower()
    d = re.sub(r"^(https?://)?(dx\.)?doi\.org/", "", d)
    d = d.strip().strip(".")
    return d or None


def title_shingles(title):
    t = norm_text(title).lower()
    latin = set(re.findall(r"[a-z0-9]{2,}", t))
    cjk = re.findall(r"[\u4e00-\u9fff]", t)
    bigrams = {cjk[i] + cjk[i + 1] for i in range(len(cjk) - 1)}
    return latin | bigrams


def first_author_key(authors):
    if not authors:
        return ""
    a = authors[0] if isinstance(authors, list) else str(authors).split(";")[0]
    a = norm_text(a).lower()
    a = re.split(r"[,，]", a)[0].strip()
    a = re.sub(r"[^a-z\u4e00-\u9fff]", "", a)
    return a


def parse_year(v):
    if v is None:
        return None
    m = re.search(r"(19|20)\d{2}", str(v))
    return int(m.group(0)) if m else None


def fingerprint(rec):
    return {
        "doi": canonical_doi(rec.get("doi")),
        "shingles": title_shingles(rec.get("title", "")),
        "author": first_author_key(rec.get("authors")),
        "year": parse_year(rec.get("year")),
    }


def _jaccard(a, b):
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def dedup(records):
    """Union-find fingerprint dedup. Returns (canonical_records, clusters, merged_map)."""
    n = len(records)
    parent = list(range(n))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]; x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)

    fps = [fingerprint(r) for r in records]
    for i in range(n):
        for j in range(i + 1, n):
            a, b = fps[i], fps[j]
            same = False
            if a["doi"] and a["doi"] == b["doi"]:
                same = True
            else:
                sim = _jaccard(a["shingles"], b["shingles"])
                author_ok = bool(a["author"]) and a["author"] == b["author"]
                if a["year"] and b["year"]:
                    year_ok = abs(a["year"] - b["year"]) <= 1
                else:
                    year_ok = sim >= 0.92
                if sim >= 0.85 and author_ok and year_ok:
                    same = True
            if same:
                union(i, j)
    groups = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(i)

    def richness(r):
        score = 0
        if norm_text(r.get("abstract")):
            score += min(len(norm_text(r.get("abstract"))) / 200.0, 3.0)
        if r.get("doi"):
            score += 1
        if parse_year(r.get("year")):
            score += 1
        src = norm_text(r.get("source")).lower()
        typ = norm_text(r.get("type")).lower()
        if any(p in src or p in typ for p in ("arxiv", "medrxiv", "biorxiv", "preprint", "预印")):
            score -= 2
        return score

    canonical, clusters, merged_map = [], [], {}
    for root in sorted(groups):
        idxs = groups[root]
        best = max(idxs, key=lambda i: (richness(records[i]), -i))
        can = dict(records[best])
        can["_cluster_members"] = [records[i].get("id") for i in idxs]
        canonical.append(can)
        if len(idxs) > 1:
            conflicts = []
            years = sorted({parse_year(records[i].get("year")) for i in idxs} - {None})
            dois = sorted({canonical_doi(records[i].get("doi")) for i in idxs} - {None})
            if len(years) > 1:
                conflicts.append({"field": "year", "values": years})
            if len(dois) > 1:
                conflicts.append({"field": "doi", "values": dois})
            clusters.append({
                "canonical_id": can.get("id"),
                "member_ids": can["_cluster_members"],
                "fingerprint_basis": "doi" if any(fps[i]["doi"] and fps[i]["doi"] == fps[best]["doi"]
                                                  for i in idxs if i != best) else "title+author+year",
                "conflicts": conflicts,
                "canonical_rule": "published over preprint, then richer metadata (abstract/doi/year), then earliest row",
            })
            for i in idxs:
                if i != best:
                    merged_map[records[i].get("id")] = can.get("id")
    return canonical, clusters, merged_map


def infer_design(rec):
    raw = norm_text(rec.get("type")).lower()
    if raw in TYPE_ALIASES:
        return TYPE_ALIASES[raw], "stated", raw
    for alias, canon in TYPE_ALIASES.items():
        if alias and alias in raw:
            return canon, "stated", raw
    hay = norm_text(rec.get("title")) + " " + norm_text(rec.get("abstract"))
    for name, _s, signals in DESIGN_SIGNALS:
        for sig in signals:
            found, neg = find_keyword(sig, hay)
            if found and not neg:
                return name, "inferred", sig
    src = norm_text(rec.get("source")).lower()
    if any(p in src for p in ("arxiv", "medrxiv", "biorxiv")):
        return "preprint", "inferred", src
    return "unknown", "none", ""


SAMPLE_RE = re.compile(
    r"(?:n\s*=\s*([\d,]+)|([\d,]+)\s*(?:participants|patients|smokers|adults|subjects|"
    r"individuals|people|例|名|人|位))", re.I)
EFFECT_RE = re.compile(
    r"(\d+(?:\.\d+)?\s*%|95%\s*CI[^.;)]*|p\s*[<=>]\s*0?\.\d+|OR\s*[:=]?\s*\d|"
    r"RR\s*[:=]?\s*\d|HR\s*[:=]?\s*\d|置信区间|p\s*值)", re.I)


def _slot_evidence(keywords, title, abstract, fulltext=""):
    """Evidence for one card slot. Precedence: abstract/fulltext present >
    abstract/fulltext negated > title present > title negated. A title
    mention must never override an abstract negation — that is exactly the
    title-keyword trap this skill exists to catch."""
    hits = {"body_present": None, "body_negated": None,
            "title_present": None, "title_negated": None}
    for kw in keywords:
        for field, text in (("abstract", abstract), ("fulltext", fulltext),
                            ("title", title)):
            if not text:
                continue
            for sent in sentences(text):
                found, negated = find_keyword(kw, sent)
                if not found:
                    continue
                strength = {"abstract": 0.75, "title": 0.6, "fulltext": 0.7}[field]
                slot = {"polarity": "negated" if negated else "present",
                        "quote": sent[:300], "field": field, "keyword": kw,
                        "strength": 0.0 if negated else strength}
                key = ("title_" if field == "title" else "body_") + \
                      ("negated" if negated else "present")
                if hits[key] is None or slot["strength"] > hits[key]["strength"]:
                    hits[key] = slot
    best = (hits["body_present"] or hits["body_negated"] or hits["title_present"]
            or hits["title_negated"]
            or {"polarity": "absent", "quote": "", "field": "", "keyword": "",
                "strength": 0.0})
    # density bonus: >=2 abstract sentences hitting any keyword -> 1.0
    if best["polarity"] == "present" and abstract:
        hits = sum(1 for s in sentences(abstract)
                   if any(find_keyword(k, s)[0] and not find_keyword(k, s)[1] for k in keywords))
        if hits >= 2:
            best["strength"] = 1.0
        distinct = sum(1 for k in keywords
                       if find_keyword(k, title + " " + abstract)[0]
                       and not find_keyword(k, title + " " + abstract)[1])
        best["strength"] = min(1.0, best["strength"] + 0.05 * max(0, distinct - 1))
        best["distinct_keywords_hit"] = distinct
    return best


def encoding_damaged(text):
    if not text:
        return False
    t = str(text)
    repl = t.count("\ufffd")
    return repl >= 2 or (repl >= 1 and len(t) < 400) or "Ã©" in t or "â€" in t


def build_card(rec, facets):
    """Build the evidence card for one canonical record."""
    title = norm_text(rec.get("title"))
    abstract = norm_text(rec.get("abstract"))
    fulltext = norm_text(rec.get("fulltext") or rec.get("full_text") or rec.get("notes"))
    damaged_fields = [f for f in ("title", "abstract")
                      if encoding_damaged(rec.get(f))]
    slots = {}
    for facet in facets:
        dim = facet.get("dimension") or facet.get("name")
        kws = facet.get("keywords") or []
        ev = _slot_evidence(kws, title, abstract, fulltext)
        if not abstract and not fulltext and ev["field"] != "title":
            ev["polarity"] = "cannot_judge" if ev["polarity"] == "absent" else ev["polarity"]
            ev["cannot_judge_reason"] = "abstract missing; title alone does not settle this slot"
        if "abstract" in damaged_fields and ev["field"] == "abstract":
            ev["encoding_warning"] = "abstract contains replacement characters; quote may be corrupted"
        slots[dim] = ev
    design, design_source, design_evidence = infer_design(rec)
    sample_n = None
    m = SAMPLE_RE.search(abstract + " " + title)
    if m:
        raw = (m.group(1) or m.group(2) or "").replace(",", "")
        try:
            sample_n = int(raw)
        except ValueError:
            sample_n = None
    effect_quote = ""
    for sent in sentences(abstract):
        if EFFECT_RE.search(sent):
            effect_quote = sent[:300]
            break
    slot_names = list(slots.keys())
    # title-only evidence fills a slot only halfway: a card built from a
    # title is visibly less complete than one built from an abstract
    filled = sum(1.0 if s["polarity"] == "present" and s["field"] in ("abstract", "fulltext")
                 else 0.5 if s["polarity"] == "present" else 0.0
                 for s in slots.values())
    completeness = round(filled / len(slot_names), 4) if slot_names else 0.0
    return {
        "record_id": rec.get("id"),
        "slots": slots,
        "design": design,
        "design_strength": DESIGN_STRENGTH.get(design, 0.3),
        "design_source": design_source,
        "design_evidence": design_evidence,
        "sample_size": sample_n,
        "effect_quote": effect_quote,
        "has_effect_reporting": bool(effect_quote),
        "completeness": completeness,
        "missing_fields": [f for f in ("abstract", "year", "doi", "authors", "type")
                           if not rec.get(f)],
        "encoding_damaged_fields": damaged_fields,
        "year": parse_year(rec.get("year")),
        "year_source": "record.year" if parse_year(rec.get("year")) else "missing (not inferred)",
    }
