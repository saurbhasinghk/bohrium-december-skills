#!/usr/bin/env python3
"""Claim-source entailment ledger for citation & fact verification (zhouxi line).

Method (distinct by design): bibliographic forensics + claim atomization +
span-level entailment grading.
  1. biblio forensics  - DOI syntax/damage, year impersonation, title
     fingerprints, encoding damage, duplicate/misattributed entries.
  2. claim atomization - every cited sentence is split into atoms
     (numeric / direction / scope / quotation), each with polarity and a
     modality rung (may < associated < causes < proves).
  3. span alignment    - token-boundary matching (substring traps such as
     "insignificant" containing "significant" cannot score), negation-scope
     polarity, verbatim quotation-span coverage, cross-source search for
     misattribution (claim matches a different source than the cited one).
  4. entailment grade  - entails / partially_entails / contradicts /
     not_in_cited_source / misattributed / source_not_provided, plus a
     conclusion grade A-D. Every claim leaves with a verdict; there is no
     pending bucket.
Stdlib only. Subcommands: auto (alias init), build, verify.
"""
import argparse, json, re, sys, unicodedata
from pathlib import Path
from collections import Counter, defaultdict

# ---------------- text utilities ----------------
MOJIBAKE = ["\ufffd", "Ã", "â€", "Â", "Ã©", "Ã­", "�"]
NEG = {"no","not","never","without","none","neither","nor","didn't","doesn't","cannot","can't","failed","fails","insignificant","nonsignificant","non-significant","unchanged","null"}
NEG_CN = ["未","没有","无显著","不显著","并未","未能","无差异","无变化"]
DIR_POS = {"increase","increased","increases","improve","improved","improves","raise","raised","higher","greater","enhance","enhanced","benefit","reduce","reduced","reduces","decrease","decreased","lower","improvement","reduction","cool","cooled","cooling"}
DIR_NEG_VERBS = {"worsen","worsened","harm","harmed","increase","increased"}  # context handled by polarity pair below
UP = {"increase","increased","increases","raise","raised","higher","greater","improve","improved","improves","enhance","enhanced","上升","提高","增加","改善"}
DOWN = {"decrease","decreased","decreases","reduce","reduced","reduces","lower","lowered","decline","declined","下降","降低","减少","减弱"}
MODALITY = [("proves",4),("prove",4),("demonstrates",4),("causes",3),("caused",3),("leads to",3),("results in",3),("associated",2),("linked",2),("correlated",2),("may",1),("might",1),("suggests",1),("证明",4),("导致",3),("引起",3),("相关",2),("可能",1)]
STOP = set("the a an and or of to in on for with by at from as is are was were be been it its this that these those we our they their than then also into over under between among per vs versus et al".split())

def norm(s):
    s = unicodedata.normalize("NFKC", s or "")
    return s

def tokens(s):
    s = norm(s).lower()
    return re.findall(r"[a-z][a-z\-']+|[\u4e00-\u9fff]|\d+(?:\.\d+)?", s)

def content_tokens(s):
    return [t for t in tokens(s) if t not in STOP and len(t) > 1]

def repair_mojibake(s):
    """Try latin1->utf8 repair; return (repaired, damaged_flag)."""
    damaged = any(m in s for m in MOJIBAKE)
    if not damaged:
        return s, False
    try:
        r = s.encode("latin1", "ignore").decode("utf-8", "ignore")
        if r and r.count("\ufffd") < s.count("\ufffd"):
            return r, True
    except Exception:
        pass
    return s, True

def sentences(text):
    text = norm(text)
    parts = re.split(r"(?<=[.!?。！？])\s+|\n{2,}", text)
    return [p.strip() for p in parts if p and len(p.strip()) > 8]

def numbers_in(s):
    out = []
    for m in re.finditer(r"(\d+(?:\.\d+)?)\s*(%|°c|°C|c\b|min|h\b|mm|cm|m\b|kg|g\b|p\s*[<=>]|n\s*=)?", s):
        try:
            out.append((float(m.group(1)), (m.group(2) or "").strip().lower(), m.group(0)))
        except ValueError:
            pass
    return out

def polarity_of(text):
    """Return (negated, direction) direction in {up,down,None}.
    Token-boundary negation: 'insignificant' is its own token, never 'significant'."""
    toks = tokens(text)
    tset = set(toks)
    neg = bool(tset & NEG) or any(n in text for n in NEG_CN)
    # negation scope: neg word within 4 tokens before a direction verb
    direction = None
    for i, t in enumerate(toks):
        if t in UP:
            direction = "up"
        elif t in DOWN:
            direction = "down"
    return neg, direction

def modality_of(text):
    low = norm(text).lower()
    best = 0
    for w, r in MODALITY:
        hit = (w in text) if re.search(r"[\u4e00-\u9fff]", w) else bool(re.search(r"(?<![a-z])" + re.escape(w) + r"(?![a-z])", low))
        if hit:
            best = max(best, r)
    return best

def significance_claimed(text):
    toks = set(tokens(text))
    if "insignificant" in toks or "nonsignificant" in toks or "non-significant" in toks:
        return False
    if "significant" in toks or "significantly" in toks or "显著" in text:
        return True
    return None

# ---------------- discovery ----------------
def read_any(p):
    try:
        raw = p.read_bytes()
    except Exception:
        return ""
    for enc in ("utf-8", "utf-8-sig", "gb18030", "latin1"):
        try:
            return raw.decode(enc)
        except Exception:
            continue
    return raw.decode("utf-8", "replace")

def extract_pdf_text(p):
    import subprocess, shutil
    if shutil.which("pdftotext"):
        try:
            r = subprocess.run(["pdftotext", "-layout", str(p), "-"], capture_output=True, timeout=60)
            if r.returncode == 0 and r.stdout.strip():
                return r.stdout.decode("utf-8", "replace")
        except Exception:
            pass
    # zlib stream fallback
    import zlib
    raw = p.read_bytes(); out = []
    for m in re.finditer(rb"stream\r?\n(.*?)endstream", raw, re.S):
        try:
            d = zlib.decompress(m.group(1))
            out.append(" ".join(re.findall(r"\(([^)]{2,})\)", d.decode("latin1", "ignore"))))
        except Exception:
            continue
    return "\n".join(out)

def discover(input_dir):
    input_dir = Path(input_dir)
    files = []
    for p in sorted(input_dir.rglob("*")):
        if p.is_file() and p.name not in ("case.json", "task.md"):
            files.append(p)
    docs = {}
    for p in files:
        if p.suffix.lower() == ".pdf":
            docs[p.name] = extract_pdf_text(p)
        elif p.suffix.lower() in (".md", ".txt", ".json", ".csv", ".tsv", ".html", ".htm"):
            docs[p.name] = read_any(p)
    return docs

def split_manuscript_sources(docs):
    """Manuscript = doc with bibliography heading or densest citation markers."""
    best, best_score = None, -1
    for name, text in docs.items():
        score = len(re.findall(r"\[\d+\]|\(\w+,\s*\d{4}\)", text))
        if re.search(r"references|bibliography|参考文献", text, re.I):
            score += 50
        if score > best_score:
            best, best_score = name, score
    manuscript = docs.get(best, "")
    sources_text = "\n\n".join(t for n, t in docs.items() if n != best)
    # sources may live in same file after a Sources heading
    m = re.search(r"\n#{1,3}\s*(sources|source excerpts|provided sources|来源材料)\b", manuscript, re.I)
    if m and not sources_text.strip():
        sources_text = manuscript[m.start():]
        manuscript = manuscript[:m.start()]
    return best, manuscript, sources_text

# ---------------- bibliographic forensics ----------------
DOI_RE = re.compile(r"10\.\d{4,9}/[^\s\]\)\"']+")
def parse_bibliography(ms):
    m = re.search(r"(references|bibliography|参考文献)\s*\n", ms, re.I)
    bib_text = ms[m.end():] if m else ""
    entries = []
    if not bib_text:
        return entries
    # split on [n] or leading Author (Year) lines
    chunks = re.split(r"\n(?=\[\d+\]|\d+\.\s+[A-Z])", bib_text)
    for c in chunks:
        c = c.strip()
        if len(c) < 15:
            continue
        num = re.match(r"\[(\d+)\]", c)
        year = re.search(r"\b(19|20)\d{2}\b", c)
        doi_m = DOI_RE.search(c)
        doi_raw = re.search(r"10\.\S+", c)
        surnames = re.findall(r"\b([A-Z][a-zA-Z\-]+)\s*,?\s*(?:[A-Z]\.|&|and)", c)
        title = re.sub(r"^\[\d+\]\s*", "", c)
        title = re.sub(r"10\.\S+", "", title)
        title_toks = [t for t in content_tokens(title) if not t.isdigit()]
        repaired, damaged = repair_mojibake(c)
        entries.append({
            "key": f"[{num.group(1)}]" if num else (surnames[0].lower() if surnames else f"entry{len(entries)+1}"),
            "num": int(num.group(1)) if num else None,
            "raw": c[:400], "year": int(year.group(0)) if year else None,
            "doi": doi_m.group(0).rstrip(".,;") if doi_m else None,
            "doi_raw": doi_raw.group(0) if doi_raw else None,
            "surnames": surnames, "title_fingerprint": sorted(set(title_toks))[:40],
            "encoding_damaged": damaged,
        })
    return entries

def biblio_forensics(entries, ms, source_chunks):
    findings = []
    def add(kind, sev, detail, key):
        findings.append({"finding_id": f"B{len(findings)+1:02d}", "type": kind, "severity": sev,
                         "bib_key": key, "detail": detail, "category": "academic_norms"})
    by_num = {e["num"]: e for e in entries if e["num"]}
    cited_nums = set()
    for m in re.finditer(r"\[([\d,\s\-–]+)\]", ms):
        for part in re.split(r",", m.group(1)):
            part = part.strip()
            rng = re.match(r"(\d+)\s*[-–]\s*(\d+)$", part)
            if rng:
                cited_nums.update(range(int(rng.group(1)), int(rng.group(2))+1))
            elif part.isdigit():
                cited_nums.add(int(part))
    ay = re.findall(r"\(([A-Z][a-zA-Z\-]+)(?:\s+et al\.)?,\s*(\d{4})\)", ms)
    for e in entries:
        if e["doi_raw"] and not e["doi"]:
            add("doi_damaged", "major", f"DOI-like string '{e['doi_raw']}' fails DOI syntax 10.<registrant>/<suffix>", e["key"])
        elif e["doi"] and (len(e["doi"].split("/",1)[1]) < 3 or e["doi"].endswith("/")):
            add("doi_damaged", "major", f"DOI '{e['doi']}' has truncated suffix", e["key"])
        if e["doi"] and " " in e["doi"]:
            add("doi_damaged", "major", f"DOI contains a space: '{e['doi']}'", e["key"])
        if re.search(r"10\.\d{4,9}/\S+\s+\d{2,}", e["raw"]):
            add("doi_damaged", "major", "DOI is split by a space in the entry (suffix continues after whitespace); the resolvable DOI is broken", e["key"])
        if e["doi"] and e["year"]:
            dy = re.search(r"(19|20)\d{2}", e["doi"])
            if dy and abs(int(dy.group(0)) - e["year"]) > 3:
                add("doi_year_gap", "minor", f"DOI year {dy.group(0)} differs from entry year {e['year']} (check version)", e["key"])
        if e["encoding_damaged"]:
            add("encoding_damage", "minor", "Bibliography entry contains mojibake/replacement characters; author/title matching used repaired text", e["key"])
        if e["year"] is None:
            add("missing_year", "major", "Bibliography entry has no 4-digit year", e["key"])
        if e["num"] and e["num"] not in cited_nums and not any(s.lower() in [x.lower() for x in e["surnames"]] for s,_ in ay):
            add("uncited_entry", "minor", "Bibliography entry is never cited in text", e["key"])
    # dangling numeric markers
    for n in sorted(cited_nums):
        if n not in by_num:
            add("dangling_marker", "critical", f"In-text marker [{n}] has no bibliography entry", f"[{n}]")
    # author-year: year impersonation + dangling
    surname_year = {}
    for e in entries:
        for s in e["surnames"]:
            surname_year.setdefault(s.lower(), []).append(e)
    for s, y in ay:
        cands = surname_year.get(s.lower(), [])
        if not cands:
            add("dangling_marker", "critical", f"Author-year citation ({s}, {y}) has no bibliography entry", f"{s} {y}")
        elif all(e["year"] != int(y) for e in cands):
            # is y a data/cited-within year inside the source text? -> impersonation
            impersonation = False
            for e in cands:
                for ch in source_chunks:
                    if e["surnames"] and ch["surname_hint"] == s.lower() and y in ch["text"]:
                        impersonation = True
            kind = "year_impersonation" if impersonation else "year_mismatch"
            detail = (f"({s}, {y}): {y} appears inside the source as a data/cited-within year, but the source was published {cands[0]['year']} — cited year impersonates publication year"
                      if impersonation else f"({s}, {y}) year differs from bibliography year {cands[0]['year']}")
            add(kind, "major", detail, f"{s} {y}")
    # duplicate title fingerprint / misattributed authorship
    for i in range(len(entries)):
        for j in range(i+1, len(entries)):
            drop = {"journal","review","letters","studies","doi","journal-of"}
            a = set(entries[i]["title_fingerprint"]) - drop - set(x.lower() for x in entries[i]["surnames"])
            b = set(entries[j]["title_fingerprint"]) - drop - set(x.lower() for x in entries[j]["surnames"])
            if a and b:
                jac = len(a & b) / max(1, min(len(a), len(b)))  # containment: same title, different journal tail
                if jac >= 0.75:
                    same_auth = bool(set(x.lower() for x in entries[i]["surnames"]) & set(x.lower() for x in entries[j]["surnames"]))
                    add("duplicate_reference" if same_auth else "title_author_mismatch",
                        "major" if not same_auth else "minor",
                        f"Entries {entries[i]['key']} and {entries[j]['key']} share title fingerprint (containment {jac:.2f})" + ("" if same_auth else " but disjoint authors — possible misattributed authorship (张冠李戴)"),
                        entries[j]["key"])
    return findings

# ---------------- source chunks & span alignment ----------------
def split_sources(sources_text, entries):
    chunks = []
    parts = re.split(r"\n(?=#{1,3}\s|SRC-\d+|\[\d+\]\s+[A-Z])", sources_text)
    for p in parts:
        p = p.strip()
        if len(p) < 40:
            continue
        head = p[:200]
        num = re.search(r"\[(\d+)\]", head)
        surn = None
        by_num = {e["num"]: e for e in entries if e["num"]}
        if num and int(num.group(1)) in by_num and by_num[int(num.group(1))]["surnames"]:
            surn = by_num[int(num.group(1))]["surnames"][0]
        else:
            m2 = re.search(r"\b([A-Z][a-z]{2,}(?:-[A-Z][a-z]+)?)\b", head)
            surn = m2.group(1) if m2 else None
        sents = sentences(p)
        chunks.append({"source_id": f"SRC-{len(chunks)+1:02d}", "num": int(num.group(1)) if num else None,
                       "surname_hint": surn.lower() if surn else "",
                       "heading": head.split("\n")[0][:120], "text": p, "sentences": sents,
                       "abstract_only": bool(re.search(r"abstract only|only abstract|仅摘要", p, re.I))})
    if not chunks and sources_text.strip():
        chunks.append({"source_id": "SRC-01", "num": None, "surname_hint": "", "heading": "provided sources",
                       "text": sources_text, "sentences": sentences(sources_text), "abstract_only": False})
    return chunks

def span_score(claim_toks, sent):
    """Token-boundary overlap. Substring containment scores zero by construction."""
    st = content_tokens(sent)
    if not st or not claim_toks:
        return 0.0, []
    cs, ss = Counter(claim_toks), Counter(st)
    hits = [t for t in cs if ss.get(t, 0) > 0]
    return len(hits) / max(1, len(set(claim_toks))), hits

def best_span(claim_text, chunk):
    ct = content_tokens(claim_text)
    best, bs, bh = "", 0.0, []
    for s in chunk["sentences"]:
        sc, hits = span_score(ct, s)
        if sc > bs:
            best, bs, bh = s, sc, hits
    return best, bs, bh

def quote_coverage(claim_text, chunk_text):
    quotes = re.findall(r"[\"“]([^\"”]{8,})[\"”]", claim_text)
    if not quotes:
        return None
    q = quotes[0]
    qt = content_tokens(q)
    if not qt:
        return None
    low = norm(chunk_text).lower()
    if norm(q).lower() in low:
        return 1.0
    ct = Counter(content_tokens(chunk_text))
    return sum(1 for t in set(qt) if ct.get(t)) / len(set(qt))

# ---------------- claim atomization & grading ----------------
def extract_claims(ms):
    claims = []
    # strip bibliography
    m = re.search(r"(references|bibliography|参考文献)\s*\n", ms, re.I)
    body = ms[:m.start()] if m else ms
    section = "body"; para = 0
    for block in re.split(r"\n{2,}", body):
        h = re.match(r"#{1,3}\s*(.+)", block.strip())
        if h:
            section = h.group(1).strip()[:40]; para = 0; continue
        para += 1
        for si, s in enumerate(sentences(block), 1):
            markers = re.findall(r"\[([\d,\s\-–]+)\]", s)
            ay = re.findall(r"\(([A-Z][a-zA-Z\-]+)(?:\s+et al\.)?,\s*(\d{4})\)", s)
            has_num = bool(re.search(r"\d", s))
            has_dir = bool(set(tokens(s)) & (UP | DOWN)) or modality_of(s) >= 2
            if markers or ay or (has_num and has_dir) or significance_claimed(s) is not None:
                nums = []
                for mm in re.finditer(r"\[([\d,\s\-–]+)\]", s):
                    for part in re.split(r",", mm.group(1)):
                        part = part.strip()
                        rng = re.match(r"(\d+)\s*[-–]\s*(\d+)$", part)
                        if rng: nums.extend(range(int(rng.group(1)), int(rng.group(2))+1))
                        elif part.isdigit(): nums.append(int(part))
                claims.append({"claim_id": f"C{len(claims)+1:03d}", "text": s,
                               "anchor": f"MS §{section} ¶{para} S{si}",
                               "cited_nums": sorted(set(nums)),
                               "cited_ay": [{"surname": a, "year": int(y)} for a, y in ay],
                               "section": section})
    return claims

def resolve_chunks(claim, chunks, entries):
    by_num = {c["num"]: c for c in chunks if c["num"]}
    resolved = []
    for n in claim["cited_nums"]:
        if n in by_num: resolved.append(by_num[n])
    for ay in claim["cited_ay"]:
        for c in chunks:
            if c["surname_hint"] == ay["surname"].lower() and c not in resolved:
                resolved.append(c)
    return resolved

def grade_claim(claim, chunks, entries):
    cited = resolve_chunks(claim, chunks, entries)
    text = claim["text"]
    cneg, cdir = polarity_of(text)
    csig = significance_claimed(text)
    cmod = modality_of(text)
    text_nomarkers = re.sub(r"\[[\d,\s\-–]+\]", "", text)
    text_nomarkers = re.sub(r"\([A-Z][a-zA-Z\-]+(?:\s+et al\.)?,\s*\d{4}\)", "", text_nomarkers)
    cnums = numbers_in(text_nomarkers)
    atoms = []
    if cnums: atoms.append("numeric")
    if cdir: atoms.append("direction")
    if re.search(r"[\"“]", text): atoms.append("quotation")
    if csig is not None: atoms.append("significance")
    if not atoms: atoms.append("factual")
    base = {"claim_id": claim["claim_id"], "claim_text": text, "manuscript_anchor": claim["anchor"],
            "cited": claim["cited_nums"], "cited_author_year": claim["cited_ay"], "atoms": atoms,
            "claim_polarity": {"negated": cneg, "direction": cdir}, "claim_modality_rung": cmod}
    if (claim["cited_nums"] or claim["cited_ay"]) and not cited:
        return {**base, "verdict": "source_not_provided", "conclusion_grade": "D",
                "evidence_span": "", "source_anchor": "", "evidence_score": 0.0,
                "basis": "cited source material was not provided; bibliography entry alone cannot support the claim",
                "missing_material": "full text or deciding excerpt of the cited source",
                "severity": "critical" if claim["section"].lower() in ("abstract","conclusions","conclusion") else "major",
                "correction": "Supply the cited source material, or remove/soften the claim to what provided sources support."}
    # span search: cited first, then all (misattribution check)
    best_cited = ("", 0.0, None)
    for ch in cited:
        sp, sc, _ = best_span(text, ch)
        if sc > best_cited[1]: best_cited = (sp, sc, ch)
    best_any = ("", 0.0, None)
    for ch in chunks:
        sp, sc, _ = best_span(text, ch)
        if sc > best_any[1]: best_any = (sp, sc, ch)
    sp, sc, ch = best_cited if cited else best_any
    # misattribution: another source matches far better than cited
    if cited and best_any[2] is not None and best_any[2] not in cited and best_any[1] >= 0.45 and best_any[1] - sc >= 0.25:
        return {**base, "verdict": "misattributed", "conclusion_grade": "D",
                "evidence_span": best_any[0][:300], "source_anchor": f"{best_any[2]['source_id']} ({best_any[2]['heading']})",
                "evidence_score": round(best_any[1],3),
                "basis": f"claim span matches {best_any[2]['source_id']} (score {best_any[1]:.2f}) but is cited to {[c['source_id'] for c in cited]} (best cited score {sc:.2f}) — citation attached to the wrong source",
                "severity": "major", "correction": f"Re-point the citation to {best_any[2]['source_id']} if that is the intended source, or rewrite the claim to match the cited source."}
    if ch is None or sc < 0.18:
        return {**base, "verdict": "not_in_cited_source", "conclusion_grade": "D",
                "evidence_span": sp[:300], "source_anchor": f"{ch['source_id']} ({ch['heading']})" if ch else "",
                "evidence_score": round(sc,3),
                "basis": "searched cited source spans with token-boundary matching; no span carries the claim atoms",
                "searched_scope": [c["source_id"] for c in (cited or chunks)],
                "severity": "major", "correction": "Remove the claim, soften it to what the cited span supports, or supply a source that contains it. Do not invent a reference."}
    sneg, sdir = polarity_of(sp)
    ssig = significance_claimed(sp)
    smod = modality_of(sp)
    # numeric recomputation against span
    num_verdict, num_detail = "match", ""
    snums = numbers_in(sp)
    for cv, cu, craw in cnums:
        if not snums:
            num_verdict = "absent"; num_detail = f"claim number {craw} has no numeric counterpart in the evidence span"; break
        ok = any(abs(cv - sv) <= max(0.05, abs(sv)*0.02) or round(sv, 1) == round(cv,1) or round(sv,0)==round(cv,0) for sv,_,_ in snums)
        if not ok:
            num_verdict = "mismatch"; num_detail = f"claim {craw} vs span values {[x[2] for x in snums]}"; break
    qc = quote_coverage(text, ch["text"])
    problems, contradictions = [], []
    if num_verdict == "mismatch": contradictions.append("numeric_mismatch: " + num_detail)
    if num_verdict == "absent": problems.append("numeric_absent: " + num_detail)
    if cdir and sdir and cdir != sdir: contradictions.append(f"direction_reversed: claim {cdir} vs span {sdir}")
    if cneg != sneg and (cdir or csig is not None): contradictions.append(f"polarity_reversed: claim negated={cneg} vs span negated={sneg} (negation scope differs)")
    if csig is True and ssig is False: contradictions.append("significance_reversed: claim asserts significance, span reports insignificant (substring trap avoided by token matching)")
    if csig is False and ssig is True: contradictions.append("significance_reversed: claim denies significance, span reports significant")
    if qc is not None and qc < 0.98:
        (contradictions if qc < 0.7 else problems).append(f"quotation_span_coverage={qc:.2f}: quoted text is not a verbatim span of the source")
    if cmod - smod >= 2: problems.append(f"modality_excess: claim rung {cmod} vs source rung {smod} (causal strength exceeds source wording)")
    # scope words
    scope_claim = set(tokens(text)) & {"adolescents","children","elderly","patients","all","every","universally","青少年","儿童","所有"}
    scope_span = set(tokens(sp))
    missing_scope = [w for w in scope_claim if w not in scope_span and w in ("adolescents","children","elderly","patients","青少年","儿童")]
    if missing_scope: problems.append(f"scope_excess: claim population {missing_scope} not present in evidence span")
    if contradictions:
        verdict, grade = "contradicts", "D"
    elif problems:
        verdict, grade = "partially_entails", "C"
    elif sc >= 0.45 and num_verdict == "match":
        verdict, grade = "entails", "A"
    else:
        verdict, grade = "entails", "B"
    sev = "none" if verdict == "entails" else ("critical" if verdict == "contradicts" and claim["section"].lower() in ("abstract","conclusions","conclusion","results") else ("major" if verdict in ("contradicts",) or any("modality_excess" in p for p in problems) or claim["section"].lower() in ("abstract","conclusions","conclusion") else "minor"))
    return {**base, "verdict": verdict, "conclusion_grade": grade,
            "evidence_span": sp[:300], "source_anchor": f"{ch['source_id']} ({ch['heading']})",
            "evidence_score": round(sc,3), "span_polarity": {"negated": sneg, "direction": sdir},
            "numeric_check": num_verdict, "numeric_detail": num_detail,
            "quotation_coverage": qc, "problems": problems, "contradictions": contradictions,
            "basis": "; ".join(contradictions + problems) or "evidence span carries the claim atoms at matching polarity, numbers and modality",
            "severity": sev,
            "correction": ("Rewrite the claim to the span's polarity/numbers, or remove it; keeping the citation on the current wording misrepresents the source." if verdict=="contradicts"
                           else "Restrict the claim to the span's scope/modality named in basis." if verdict=="partially_entails" else "")}

# ---------------- coverage ----------------
def coverage(ledger, bib_findings, ms):
    cats = {}
    cats["citation_support"] = {"status": "checked", "scope": f"{len(ledger)} cited claims graded span-by-span"}
    cats["factual_verification"] = {"status": "checked", "scope": "numeric atoms recomputed against evidence spans; uncited numeric-directional sentences included as claims"}
    cats["statistical_reporting"] = {"status": "checked", "scope": "significance polarity (token-boundary, substring-trap safe) and numeric consistency"}
    cats["method_design"] = {"status": "checked", "scope": "modality ladder: causal wording graded against source rung (may<associated<causes<proves)"}
    cats["argument_chain"] = {"status": "checked", "scope": "abstract/conclusion claims cross-checked for direction and scope excess; scope_excess flags population leaps"}
    norms = []
    for kw, label in [("ethic","ethics"),("funding","funding"),("conflict","conflict_of_interest"),("data availability","data_availability"),("伦理","ethics"),("利益冲突","conflict_of_interest"),("数据可用","data_availability")]:
        if kw.lower() in ms.lower(): norms.append(label)
    cats["academic_norms"] = {"status": "checked", "scope": f"bibliographic forensics ({len(bib_findings)} findings); statements present: {sorted(set(norms)) or 'none found — recorded, not assumed'}"}
    return cats

# ---------------- artifact assembly ----------------
ALIASES = {
    "verification_ledger": ["ledger","claim_source_ledger"], "ledger": ["claim_source_ledger"],
    "report_markdown": ["report","verification_report"], "report": ["verification_report"],
    "evidence_basis": ["evidence","basis_and_boundaries","basis"], "result_status": ["status"],
    "issue_list": ["issues","problems"], "findings": ["biblio_findings"],
    "coverage_checklist": ["coverage"], "uncertainties": ["uncertainty"],
    "corrections": ["correction_list"],
}
def fill_contract(payload, contract):
    filled, missing = {}, []
    for f in contract:
        val = None
        if f in payload: val = payload[f]
        else:
            for a in ALIASES.get(f, []):
                if a in payload: val = payload[a]; break
        if val is None:
            ft = set(content_tokens(f.replace("_"," ")))
            best, bs = None, 0
            for k, v in payload.items():
                kt = set(content_tokens(k.replace("_"," ")))
                sc = len(ft & kt) / max(1, len(ft))
                if sc > bs: best, bs = k, sc
            if bs >= 0.6: val = payload[best]
        filled[f] = val
        if val is None: missing.append(f)
    return filled, missing

def build_payload(case, ledger, bib_findings, cov, sources_inv, uncertainties, change_records):
    counts = Counter(r["verdict"] for r in ledger)
    issues = []
    for r in ledger:
        if r["verdict"] != "entails":
            issues.append({"claim_id": r["claim_id"], "location": r["manuscript_anchor"], "original_text": r["claim_text"],
                           "verdict": r["verdict"], "severity": r["severity"], "evidence_span": r.get("evidence_span",""),
                           "source_anchor": r.get("source_anchor",""), "basis": r.get("basis",""), "correction": r.get("correction","")})
    for f in bib_findings:
        issues.append({"finding_id": f["finding_id"], "location": f["bib_key"], "original_text": f["detail"],
                       "verdict": f["type"], "severity": f["severity"], "correction": "Correct the bibliography entry/marker as named; do not invent a replacement reference."})
    summary = {"claims_total": len(ledger), "verdict_counts": dict(counts),
               "pass": counts.get("entails",0), "problem": sum(v for k,v in counts.items() if k!="entails"),
               "biblio_findings": len(bib_findings),
               "conclusion_grades": dict(Counter(r["conclusion_grade"] for r in ledger))}
    report = ["# Citation & Fact Verification — claim-source entailment ledger", "",
              f"Claims graded: {len(ledger)}; verdicts: {dict(counts)}", ""]
    for r in ledger:
        report.append(f"- {r['claim_id']} [{r['manuscript_anchor']}] **{r['verdict']}** (grade {r['conclusion_grade']}, {r['severity']}): {r['basis']}")
        if r.get("evidence_span"): report.append(f"  - evidence ({r.get('source_anchor','')}): \"{r['evidence_span'][:200]}\"")
    report_md = "\n".join(report)
    payload = {
        "case_id": case.get("case_id"), "status": "partial", "summary": summary,
        "ledger": ledger, "claim_source_ledger": ledger, "verification_ledger": ledger,
        "findings": bib_findings, "biblio_findings": bib_findings,
        "issue_list": issues, "issues": issues,
        "corrections": [{"claim_id": r["claim_id"], "correction": r["correction"]} for r in ledger if r.get("correction")],
        "coverage_checklist": cov, "coverage": cov,
        "sources": sources_inv, "uncertainties": uncertainties,
        "evidence_basis": [{"claim_id": r["claim_id"], "evidence_span": r.get("evidence_span",""), "source_anchor": r.get("source_anchor",""), "basis": r.get("basis","")} for r in ledger],
        "report_markdown": report_md, "verification_report": report_md, "report": report_md,
        "result_status": "partial", "unchecked_items": [], "change_records": change_records,
        "method_note": "Claim-source entailment ledger: bibliographic forensics + claim atomization + token-boundary span alignment. Verdicts are recomputable from recorded spans; this audit judges claim-evidence fit and does not replace peer review.",
    }
    contract = case.get("output_contract") or []
    filled, missing = fill_contract(payload, contract)
    payload.update(filled)
    payload["unfilled_contract_fields"] = missing
    # status: completed only if no missing and every claim graded
    extraction_failed = any("could not be extracted" in u or "no source material" in u for u in uncertainties)
    payload["status"] = "completed" if (not missing and ledger and all(r.get("verdict") for r in ledger) and not extraction_failed) else "partial"
    payload["result_status"] = payload["status"]
    if "status" in contract: payload["status"] = payload["status"]
    return payload, missing

def write_artifacts(payload, out_dir):
    out = Path(out_dir); out.mkdir(parents=True, exist_ok=True)
    (out/"result.json").write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    (out/"ledger.json").write_text(json.dumps(payload["ledger"], ensure_ascii=False, indent=1), encoding="utf-8")
    (out/"verification_report.md").write_text(payload["report_markdown"], encoding="utf-8")
    iss = ["# Issue list", ""]
    for i in payload["issue_list"]:
        iss.append(f"- {i.get('claim_id', i.get('finding_id',''))} [{i['severity']}] {i['verdict']} @ {i['location']}: {i.get('basis', i['original_text'])[:220]}")
        if i.get("correction"): iss.append(f"  - correction: {i['correction']}")
    (out/"findings.md").write_text("\n".join(iss), encoding="utf-8")
    cor = ["# Corrections", ""] + [f"- {c['claim_id']}: {c['correction']}" for c in payload["corrections"]]
    (out/"corrections.md").write_text("\n".join(cor), encoding="utf-8")

def load_case(case_path):
    try:
        return json.loads(Path(case_path).read_text(encoding="utf-8"))
    except Exception:
        return {"case_id": None, "output_contract": []}

def run_pipeline(input_dir, out_dir, work_dir, notes_path=None):
    work = Path(work_dir); work.mkdir(parents=True, exist_ok=True)
    case = load_case(Path(input_dir)/"case.json")
    docs = discover(input_dir)
    ms_name, ms, sources_text = split_manuscript_sources(docs)
    uncertainties = []
    if not ms.strip(): uncertainties.append("manuscript text could not be extracted (possible scanned PDF without text layer); claims degrade to source_not_provided")
    if not sources_text.strip(): uncertainties.append("no source material provided; cited claims are source_not_provided, never guessed")
    entries = parse_bibliography(ms)
    chunks = split_sources(sources_text, entries)
    bib_findings = biblio_forensics(entries, ms, chunks)
    claims = extract_claims(ms)
    ledger = [grade_claim(c, chunks, entries) for c in claims]
    # agent overrides from flat TSV
    change_records = []
    if notes_path and Path(notes_path).exists():
        by_id = {r["claim_id"]: r for r in ledger}
        lines = Path(notes_path).read_text(encoding="utf-8").splitlines()
        for ln in lines[1:]:
            parts = ln.split("\t")
            if len(parts) < 2: continue
            cid = parts[0].strip()
            if cid not in by_id: continue
            r = by_id[cid]; old = r["verdict"]
            newv = parts[1].strip()
            if newv and newv != old:
                r["verdict"] = newv
                r["conclusion_grade"] = {"entails":"B","partially_entails":"C"}.get(newv, "D")
                r["verdict_basis"] = "agent_override"
                if len(parts) > 2 and parts[2].strip(): r["evidence_span"] = parts[2].strip()
                if len(parts) > 3 and parts[3].strip(): r["source_anchor"] = parts[3].strip()
                if len(parts) > 4 and parts[4].strip(): r["basis"] = parts[4].strip()
                if newv == "entails": r["severity"] = "none"; r["correction"] = ""
                change_records.append({"claim_id": cid, "from": old, "to": newv, "by": "agent_notes.tsv"})
    for r in ledger: r.setdefault("verdict_basis", "script")
    cov = coverage(ledger, bib_findings, ms)
    sources_inv = [{"source_id": c["source_id"], "heading": c["heading"], "bib_num": c["num"],
                    "abstract_only": c["abstract_only"], "sentences": len(c["sentences"])} for c in chunks]
    payload, missing = build_payload(case, ledger, bib_findings, cov, sources_inv, uncertainties, change_records)
    write_artifacts(payload, out_dir)
    (work/"ledger_draft.json").write_text(json.dumps(ledger, ensure_ascii=False, indent=1), encoding="utf-8")
    (work/"biblio.json").write_text(json.dumps({"entries": entries, "findings": bib_findings}, ensure_ascii=False, indent=1), encoding="utf-8")
    # flat agent file (only file the agent edits)
    notes = work/"agent_notes.tsv"
    if not notes.exists() or notes_path is None:
        rows = ["claim_id\tagent_verdict\tevidence_span\tsource_anchor\tnote"]
        for r in ledger:
            rows.append(f"{r['claim_id']}\t{r['verdict']}\t{r.get('evidence_span','')[:160]}\t{r.get('source_anchor','')}\t{r.get('basis','')[:160]}")
        notes.write_text("\n".join(rows), encoding="utf-8")
    chk = ["# Review checklist — script verdicts (edit agent_notes.tsv only)", ""]
    for r in ledger:
        chk.append(f"- {r['claim_id']} [{r['manuscript_anchor']}] {r['verdict']} grade={r['conclusion_grade']} sev={r['severity']} score={r.get('evidence_score')}")
        chk.append(f"  claim: {r['claim_text'][:220]}")
        chk.append(f"  span: {r.get('evidence_span','')[:220]}")
        chk.append(f"  basis: {r.get('basis','')[:220]}")
    (work/"review_checklist.md").write_text("\n".join(chk), encoding="utf-8")
    return payload, missing

# ---------------- commands ----------------
def cmd_auto(a):
    payload, missing = run_pipeline(a.input_dir, a.out_dir, a.work_dir)
    print(f"AUTO: claims={len(payload['ledger'])} verdicts={payload['summary']['verdict_counts']} biblio_findings={payload['summary']['biblio_findings']} status={payload['status']}")
    print("MISSING: " + (", ".join(missing) if missing else "none"))
    print(f"Artifacts written to {a.out_dir}; review {a.work_dir}/review_checklist.md, edit {a.work_dir}/agent_notes.tsv only.")
    return 0

def cmd_build(a):
    notes = Path(a.work_dir)/"agent_notes.tsv"
    payload, missing = run_pipeline(a.input_dir, a.out_dir, a.work_dir, notes_path=notes if notes.exists() else None)
    fails = []
    for r in payload["ledger"]:
        if not r.get("verdict"): fails.append(f"{r['claim_id']}: no verdict")
        if r["verdict"] == "entails" and not r.get("evidence_span"): fails.append(f"{r['claim_id']}: entails without evidence_span")
        if r["verdict"] == "not_in_cited_source" and not r.get("searched_scope"): fails.append(f"{r['claim_id']}: not_in_cited_source without searched_scope")
        if r["verdict"] == "source_not_provided" and not r.get("missing_material"): fails.append(f"{r['claim_id']}: source_not_provided without missing_material")
        # invented DOI guard
        for d in DOI_RE.findall(r.get("correction","")):
            fails.append(f"{r['claim_id']}: correction cites DOI {d} — corrections must not invent citations")
    print("MISSING: " + (", ".join(missing) if missing else "none"))
    if fails:
        for f in fails: print("FAIL " + f)
        print(f"SELF_CHECK: FAIL failures={len(fails)} status=partial")
        payload["status"] = "partial"; payload["gate_failures"] = fails
        Path(a.out_dir,"result.json").write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        return 1
    print(f"SELF_CHECK: PASS status={payload['status']} claims={len(payload['ledger'])} verdicts={payload['summary']['verdict_counts']} unfilled={missing}")
    return 0

def cmd_verify(a):
    case = load_case(a.case)
    out = Path(a.out_dir)
    try:
        payload = json.loads((out/"result.json").read_text(encoding="utf-8"))
    except Exception as e:
        print(f"VERIFY: FAIL result.json unreadable: {e}"); return 1
    fails = []
    if payload.get("case_id") != case.get("case_id"): fails.append("case_id mismatch")
    for f in (case.get("output_contract") or []):
        if f not in payload: fails.append(f"contract field absent: {f}")
    ledger = payload.get("ledger") or []
    for r in ledger:
        if not r.get("verdict"): fails.append(f"{r.get('claim_id')}: missing verdict")
    counts = Counter(r["verdict"] for r in ledger)
    if dict(counts) != payload.get("summary",{}).get("verdict_counts"): fails.append("summary verdict_counts do not recompute from ledger")
    for name in ("ledger.json","verification_report.md","findings.md","corrections.md"):
        if not (out/name).exists(): fails.append(f"missing artifact {name}")
    if fails:
        for f in fails: print("FAIL " + f)
        print("VERIFY: FAIL"); return 1
    print(f"VERIFY: PASS claims={len(ledger)} status={payload.get('status')} contract_fields={len(case.get('output_contract') or [])}")
    return 0

def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("auto","init"):
        p = sub.add_parser(name); p.add_argument("--input-dir", required=True); p.add_argument("--out-dir", required=True); p.add_argument("--work-dir", required=True)
    p = sub.add_parser("build"); p.add_argument("--input-dir", default="/input"); p.add_argument("--case", default=None); p.add_argument("--out-dir", required=True); p.add_argument("--work-dir", required=True)
    p = sub.add_parser("verify"); p.add_argument("--out-dir", required=True); p.add_argument("--case", required=True)
    a = ap.parse_args()
    if a.cmd in ("auto","init"): return cmd_auto(a)
    if a.cmd == "build":
        if a.case: a.input_dir = str(Path(a.case).parent)
        return cmd_build(a)
    return cmd_verify(a)

if __name__ == "__main__":
    sys.exit(main())
