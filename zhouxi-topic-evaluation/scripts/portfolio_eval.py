#!/usr/bin/env python3
"""Research-topic portfolio decision engine (zhouxi line).

Distinct method: topics are treated as a *portfolio of bets*, not as
rows in a weighted-score ledger. For every candidate topic the engine
computes (a) novelty against the closest provided prior work with
token-containment coverage and year provenance, (b) resource premises
and numeric gaps, (c) a three-scenario expected value (EV) whose
pessimistic loss is capped by explicit kill criteria, (d) milestone
gates with observable kill/pivot thresholds, and (e) a portfolio
selection under a resource budget with a diversification discount for
correlated bets. Every topic ends in exactly one decision:
advance / revise / abandon. There is no pending bucket.

Pipeline (stdlib only):
  auto   mine materials -> draft fill.tsv -> build full artifact set
  init   same as auto (writes a contract-complete provisional set)
  build  re-read the agent-edited flat fill.tsv, recompute, verify
  verify recompute from delivered report.json, check invariants, and
         cross-check every derived field of result.json (EV, ranking,
         selected portfolio, disposition counts, decisions, case_id)
         against the recomputation — a hand edit to result.json fails

The agent edits exactly ONE flat file: <work-dir>/fill.tsv with lines
  topic_id<TAB>field<TAB>value
"""
import argparse, csv, io, json, math, os, re, sys, zipfile
from pathlib import Path

# ---------------------------------------------------------------- text utils
STOP = set("""the a an and or of to in for on with is are was were be been by at from as it its
this that these those we our their they he she his her not no than then into over under between
using used use via per each all any can could should would may might will shall do does did
have has had having but if when while where which who whom what how why also more most other
some such only own same so too very just about after before during out up down off again
further once here there both few nor show shows result results study studies paper""".split())
CJK = re.compile(r"[\u4e00-\u9fff]")
YEAR_RE = re.compile(r"\b(19|20)\d{2}\b")
NEG_CUES = ["不采用", "不涉及", "不使用", "未采用", "未使用", "并非", "不是新", "不提出",
            "无创新", "仅复现", "只复现", "仅重复", "not novel", "no novelty", "does not propose",
            "do not propose", "without proposing", "merely replicates", "only replicates",
            "no new method", "not a new", "is not new", "未提出", "不做创新", "no innovation"]

def stem(w):
    for suf in ("ing", "edly", "ed", "ies", "es", "s"):
        if len(w) > len(suf) + 3 and w.endswith(suf):
            return w[: -len(suf)] + ("y" if suf == "ies" else "")
    return w

SYN = {"prediction": "predict", "predictive": "predict", "forecast": "predict",
       "estimation": "estimate", "improvement": "improve", "enhance": "improve",
       "enhancement": "improve", "detection": "detect", "classification": "classify",
       "screening": "screen", "utilization": "use", "utilisation": "use"}

def latin_tokens(text):
    """Word-boundary latin tokens (substring traps cannot fire: 'art'
    never matches inside 'part', 'ai' never inside 'said'). A small
    synonym map folds common research-verb variants (prediction ->
    predict) so a reworded duplicate cannot evade coverage on a
    morphological technicality alone."""
    out = []
    for m in re.finditer(r"[A-Za-z][A-Za-z0-9\-]*", text or ""):
        w = m.group(0).lower().strip("-")
        if len(w) >= 2 and w not in STOP and stem(w) not in STOP:
            out.append(SYN.get(stem(w), stem(w)))
    return out

def cjk_bigrams(text):
    chars = [c for c in (text or "") if CJK.match(c)]
    return [chars[i] + chars[i + 1] for i in range(len(chars) - 1)]

def token_set(text):
    return set(latin_tokens(text)) | set(cjk_bigrams(text))

def para_token_set(text):
    """Paraphrase signal: stemmed latin + CJK unigrams and bigrams."""
    chars = [c for c in (text or "") if CJK.match(c)]
    return set(latin_tokens(text)) | set(chars) | set(cjk_bigrams(text))

def containment(needle, hay):
    """Fraction of needle tokens present in hay token set (exact token
    equality only — no substring matching anywhere in this engine)."""
    if not needle:
        return 0.0
    return len(needle & hay) / len(needle)

def split_sentences(text):
    # a decimal point between digits (27.5%, p=0.03) is not a
    # sentence boundary; protect it before splitting
    protected = re.sub(r"(\d)\.(\d)", lambda m: m.group(1) + "\x00" + m.group(2), text or "")
    parts = re.split(r"(?<=[。！？；.!?;])\s*|\n+", protected)
    return [p.replace("\x00", ".").strip() for p in parts if p and len(p.strip()) >= 4]

def has_negation(sentence):
    s = (sentence or "").lower()
    return any(c.lower() in s for c in NEG_CUES)

def years_in(text):
    return [int(m.group(0)) for m in YEAR_RE.finditer(text or "")]

def first_year(text):
    ys = years_in(text)
    return ys[0] if ys else None

def record_year(body):
    """Year provenance = the record's own year: the year on its title
    line if present, else the first year in text order. Never the
    minimum year mentioned (a 2024 paper citing a 2019 baseline is a
    2024 source)."""
    lines = (body or "").splitlines()
    if lines:
        ys = years_in(lines[0])
        if ys:
            return ys[0]
    return first_year(body)

def cue_hit(sentence, cues):
    """Cue match with latin word boundaries; CJK cues match as phrases."""
    s = sentence or ""
    low = s.lower()
    for c in cues:
        if CJK.search(c):
            if c in s:
                return True
        elif re.search(r"\b" + re.escape(c.lower()) + r"(?:s|es|ed|ing|d)?\b", low):
            return True
    return False

# ---------------------------------------------------------------- file mining
def read_text_file(path):
    """Return (text, encoding_damaged). Damaged = high replacement /
    control-char ratio after tolerant decoding; never crash."""
    raw = Path(path).read_bytes()
    damaged = False
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("utf-8-sig", errors="replace")
        damaged = True
    if text:
        bad = sum(1 for ch in text if ch == "\ufffd" or (ord(ch) < 9))
        if bad / max(len(text), 1) > 0.02:
            damaged = True
    return text, damaged

def pdf_text(path):
    """Stdlib PDF text-layer extraction: literal + hex strings, TJ
    spacing, UTF-16BE, simple ToUnicode bfchar. Scanned PDFs yield ''."""
    raw = Path(path).read_bytes()
    # ToUnicode bfchar map
    cmap = {}
    for m in re.finditer(rb"beginbfchar(.*?)endbfchar", raw, re.S):
        for a, b in re.findall(rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", m.group(1)):
            try:
                cmap[int(a, 16)] = bytes.fromhex(b.decode()).decode("utf-16-be", "ignore")
            except Exception:
                pass
    out = []
    for m in re.finditer(rb"stream\r?\n(.*?)endstream", raw, re.S):
        data = m.group(1)
        try:
            import zlib
            data = zlib.decompress(data)
        except Exception:
            pass
        s = data.decode("latin-1", "ignore")
        for lit in re.findall(r"\((?:\\.|[^()\\])*)\)", s):
            lit = lit.replace("\\(", "(").replace("\\)", ")").replace("\\\\", "\\")
            lit = re.sub(r"\\([0-7]{1,3})", lambda mm: chr(int(mm.group(1), 8) & 0xFF), lit)
            out.append(lit)
        for hx in re.findall(r"<([0-9A-Fa-f]{4,})>", s):
            try:
                b = bytes.fromhex(hx)
                if b.startswith(b"\xfe\xff"):
                    out.append(b[2:].decode("utf-16-be", "ignore"))
                elif cmap:
                    txt = "".join(cmap.get(int.from_bytes(b[i:i+2], "big"), "")
                                  for i in range(0, len(b) - 1, 2))
                    if txt:
                        out.append(txt)
                elif all(32 <= c < 127 or c in (10, 13) for c in b):
                    out.append(b.decode("latin-1"))
            except Exception:
                pass
    text = "\n".join(out)
    if not text.strip():
        return "", "no_text"
    printable = sum(1 for c in text if c.isprintable() or c in "\n\t")
    if printable / len(text) < 0.6:
        return "", True
    return text, False

def docx_text(path):
    try:
        with zipfile.ZipFile(path) as z:
            xml = z.read("word/document.xml").decode("utf-8", "ignore")
        xml = re.sub(r"</w:p>", "\n", xml)
        return re.sub(r"<[^>]+>", "", xml), False
    except Exception:
        return "", True

def html_text(path):
    t, d = read_text_file(path)
    t = re.sub(r"(?is)<(script|style).*?</\1>", " ", t)
    t = re.sub(r"<[^>]+>", " ", t)
    return re.sub(r"\s+", " ", t), d

def load_materials(case_path, exclude_dirs):
    """Discover and read every material under the case directory."""
    base = Path(case_path).resolve().parent
    files, problems, damaged_files = [], [], []
    texts = {}   # relpath -> text
    for p in sorted(base.rglob("*")):
        if not p.is_file():
            continue
        rp = str(p.resolve())
        if any(rp.startswith(str(Path(d).resolve())) for d in exclude_dirs if d):
            continue
        rel = str(p.relative_to(base))
        ext = p.suffix.lower()
        try:
            if ext in (".md", ".txt", ".csv", ".json", ".tsv", ".yaml", ".yml"):
                if p.name == "case.json" and p.parent == base:
                    t, d = read_text_file(p)
                else:
                    t, d = read_text_file(p)
            elif ext == ".pdf":
                t, d = pdf_text(p)
            elif ext == ".docx":
                t, d = docx_text(p)
            elif ext in (".html", ".htm"):
                t, d = html_text(p)
            else:
                problems.append(f"unsupported format skipped: {rel}")
                continue
        except Exception as e:
            problems.append(f"unreadable file {rel}: {e}")
            continue
        if d == "no_text":
            problems.append(f"no extractable text layer (scanned or image-only PDF): {rel}")
        elif d:
            damaged_files.append(rel)
            problems.append(f"encoding damaged (tolerant decode used): {rel}")
        texts[rel] = t
        files.append(rel)
    return texts, files, problems, damaged_files

# ---------------------------------------------------------------- dimensions
DIM_CUES = {
    "task": ["task", "objective", "aim", "goal", "任务", "目标", "研究问题", "旨在", "研究对象", "探讨", "观察", "该研究", "study of", "predicting", "预测"],
    "method": ["method", "approach", "model", "algorithm", "propose", "framework", "方法", "模型", "算法", "提出", "框架", "采用",
               "随机分为", "干预", "移植", "screening", "筛选", "updates", "更新"],
    "data": ["data", "dataset", "sample", "cohort", "records", "数据", "样本", "数据集", "队列", "纳入", "随访", "admissions", "extract"],
    "evaluation": ["evaluation", "metric", "accuracy", "auc", "measured", "评价", "指标", "评估", "准确率", "验证", "评分", "比较", "sensitivity"],
    "conclusion": ["results show", "conclusion", "findings", "improved", "结论", "结果表明", "结果显示", "发现", "显著", "showed", "reached"],
}
GENERIC = token_set("study research topic method data model analysis evaluation results paper work 研究 方法 数据 模型 分析 评估 结果 工作 课题 选题")

def best_sentence(sentences, cues):
    best, best_score = "", -1
    for s in sentences:
        sc = sum(1 for c in cues if cue_hit(s, [c]))
        if sc > best_score:
            best, best_score = s, sc
    return best if best_score > 0 else ""

def _heading_level(line):
    m = re.match(r"(#{1,4})\s", line or "")
    return len(m.group(1)) if m else 99

def mine_records(texts):
    """Split materials into source records (headed chunks, reference
    entries, JSON array items, CSV rows, literature-table rows,
    BibTeX entries). Mining is section-aware: records nested under a
    literature/reference section heading are mined even when their
    own heading is an author-year line, and a record absorbs its
    deeper-level subheading chunks (methods/results subsections)
    instead of losing them."""
    records = []
    for rel, text in texts.items():
        if rel.endswith("case.json"):
            continue
        if rel.endswith(".json"):
            try:
                obj = json.loads(text)
            except Exception:
                continue
            if isinstance(obj, list):
                items = obj
            elif isinstance(obj, dict):
                items = obj.get("records") or obj.get("sources") or obj.get("literature") or []
            else:
                items = []
            for it in items if isinstance(items, list) else []:
                body = json.dumps(it, ensure_ascii=False) if not isinstance(it, str) else it
                records.append((rel, body))
            continue
        if rel.endswith(".csv"):
            try:
                rows = list(csv.reader(io.StringIO(text)))
                for r in rows[1:]:
                    records.append((rel, " ".join(r)))
            except Exception:
                pass
            continue
        # BibTeX entries are records wherever they appear
        for m in re.finditer(r"@\w+\s*\{[^@]*?\n\}", text, re.S):
            entry = m.group(0)
            title = re.search(r"title\s*=\s*[\{\"]([^}\"]+)", entry, re.I)
            year = re.search(r"year\s*=\s*[\{\"']?(\d{4})", entry, re.I)
            body = (title.group(1) if title else "bibtex record") + (f" ({year.group(1)})" if year else "") + "\n" + re.sub(r"\s+", " ", entry)
            if len(body) >= 40:
                records.append((rel, body))
        # literature-table rows: | S3 | Wang 2024 | method | result |
        table_bodies = []
        for ln in text.splitlines():
            ln = ln.strip()
            if not (ln.startswith("|") and ln.endswith("|")):
                continue
            cells = [c.strip() for c in ln.strip("|").split("|")]
            if len(cells) < 3 or all(set(c) <= set("-: ") for c in cells):
                continue
            joined = " ".join(cells)
            if re.search(r"(编号|作者|年份|方法|结果|title|author|year|method|result)", joined, re.I) and not years_in(joined):
                continue  # header row
            if years_in(joined) or re.match(r"S\d+\b", cells[0]):
                table_bodies.append(joined)
        chunks = re.split(r"\n(?=#{1,4}\s)|\n(?=\[\d+\]\s*[A-Z\u4e00-\u9fff])", text)
        section_is_source = False
        merged = []
        for ch in chunks:
            ch = ch.strip()
            if len(ch) < 10 and not ch.startswith("#"):
                continue
            head = ch.splitlines()[0] if ch.splitlines() else ""
            lvl = _heading_level(head)
            if lvl <= 2 and re.search(r"(source|record|文献|参考|prior|已有工作|来源记录|文献综述|纳入文献|references|bibliography)", head, re.I) \
               and not re.match(r"#{1,4}\s*S\d+\b", head):
                section_is_source = True
            elif lvl <= 2 and head.startswith("#"):
                section_is_source = bool(re.search(r"(source|record|文献|参考|prior|已有工作|来源记录|references|bibliography)", head, re.I))
            is_rec_head = bool(re.match(r"\[\d+\]", head) or re.match(r"#{1,4}\s*S\d+\b", head)
                               or (head.startswith("#") and years_in(head) and section_is_source))
            if merged and merged[-1][3] and not is_rec_head and lvl > merged[-1][1] and head.startswith("#") \
               and not re.match(r"#{1,4}\s*T\d+\b", head):
                # deeper subheading of the previous record: absorb
                merged[-1] = (merged[-1][0] + "\n" + ch, merged[-1][1], merged[-1][2], True)
                continue
            merged.append((ch, lvl, section_is_source, is_rec_head))
        for ch, lvl, in_src_section, _rh in merged:
            if len(ch) < 40:
                continue
            head = ch.splitlines()[0] if ch.splitlines() else ""
            if rel.endswith("task.md") and not in_src_section:
                if not (re.match(r"\[\d+\]", head) or re.match(r"#{1,4}\s*S\d+\b", head)
                        or re.search(r"(source|record|文献|参考|prior|已有工作|来源记录)", head, re.I)
                        or (head.startswith("#") and years_in(head))):
                    continue
            # a chunk that is a literature table yields one record per
            # row (below), not one blob record for the whole table
            _trows = [ln for ln in ch.splitlines() if ln.strip().startswith("|") and years_in(ln)]
            if len(_trows) >= 2:
                continue
            if re.match(r"#{1,4}\s*T\d+\b", head) or re.search(r"(candidate topics|候选选题)", head, re.I):
                continue
            if re.search(r"(candidate|proposal|选题|候选|方案|task|任务说明)", head, re.I) and \
               not re.search(r"(source|record|文献|参考|prior)", head, re.I):
                continue
            if lvl <= 2 and re.search(r"(source records|文献记录|来源记录|references|bibliography|文献综述|纳入文献)", head, re.I) \
               and not (re.match(r"\[\d+\]", head) or re.match(r"#{1,4}\s*S\d+\b", head)):
                continue  # the section heading + protocol intro, not a record
            sents = split_sentences(ch)
            dims = sum(1 for cues in DIM_CUES.values() if best_sentence(sents, cues))
            author_year = bool(head.startswith("#") and years_in(head) and re.search(r"[A-Za-z\u4e00-\u9fff]", head))
            if dims >= 3 or re.match(r"\[\d+\]", head) or re.match(r"#{1,4}\s*S\d+\b", head) \
               or (in_src_section and (dims >= 2 or author_year)) or (author_year and dims >= 2):
                records.append((rel, ch))
        for tb in table_bodies:
            # skip a table row already covered by a headed chunk record
            tt = token_set(tb)
            if any(containment(tt, token_set(b)) > 0.8 for _r, b in records if _r == rel):
                continue
            records.append((rel, tb))
    return [build_record(i, rel, body) for i, (rel, body) in enumerate(records, 1)]

def build_record(i, rel, body):
    sents = [x for x in split_sentences(body) if not x.strip().startswith("#")]
    title = (body.splitlines()[0].strip("# ").strip() if body.splitlines() else f"record {i}")[:120]
    return {
        "id": f"S{i}", "source_file": rel, "title": title,
        "year": record_year(body), "sentences": sents,
        "dimensions": {d: best_sentence(sents, cues) for d, cues in DIM_CUES.items()},
        "tokens": token_set(body), "para_tokens": para_token_set(body),
        "body": body,
    }

def mine_case_records(case, existing):
    """Source records carried inline in case.json (sources / records /
    literature lists) are real evidence; mine them like file records."""
    out = []
    seen_titles = [token_set(r["title"]) for r in existing]
    containers = [case] + [v for v in case.values() if isinstance(v, dict)]
    lists = []
    for cont in containers:
        for key in ("sources", "records", "literature", "prior_work", "references"):
            if isinstance(cont.get(key), list):
                lists.append(cont[key])
    for v in lists:
        for it in v:
            if isinstance(it, dict):
                title = str(it.get("title") or it.get("name") or "inline record")
                body = title + "\n" + ". ".join(f"{k}: {x}" for k, x in it.items() if k not in ("title", "name"))
            else:
                body = str(it); title = body[:80]
            if len(body.strip()) < 40:
                continue
            tt = token_set(title)
            if any(containment(tt, st) > 0.85 for st in seen_titles):
                continue
            seen_titles.append(tt)
            out.append(build_record(len(existing) + len(out) + 1, "case.json", body))
    return out

CN_NUM = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
TOPIC_KEYS = ("topics", "candidates", "candidate_topics", "proposals", "选题", "候选选题", "research_topics",
              "research_idea", "idea", "proposal", "topic", "选题构想", "研究构想", "课题构想")
EXPLICIT_MARKER = re.compile(
    r"^#{1,4}\s*T\d+\b|^#{1,4}\s*(?:选题|候选|方案|Topic|Candidate|Proposal)\s*(?:[一二三四五六七八九十]|\d+)\s*[:：]"
    r"|^(?:选题|候选|方案)\s*(?:[一二三四五六七八九十]|\d+)\s*[:：]"
    r"|^\*{0,2}T\d+\b[^\n]*\*{0,2}\s*$"
    r"|^(?:Topic|Candidate|Proposal)\s*\d+\s*[:：]", re.I)
NUMBERED_ITEM = re.compile(r"(?:\d{1,2}[.、)]|[(（]\d{1,2}[)）]|[一二三四五六七八九十]、)\s*\S")

def _topics_from_container(cont, topics, add):
    for key in TOPIC_KEYS:
        v = cont.get(key)
        if isinstance(v, list):
            for i, it in enumerate(v, 1):
                if isinstance(it, dict):
                    add(str(it.get("id") or f"T{i}"), it.get("title") or it.get("name") or "",
                        " ".join(str(x) for x in it.values()))
                else:
                    add(f"T{i}", str(it)[:60], str(it))
        elif isinstance(v, dict):
            for k, val in v.items():
                add(str(k), str(val)[:60] if isinstance(val, str) else str(k),
                    val if isinstance(val, str) else json.dumps(val, ensure_ascii=False))
        elif isinstance(v, str) and len(v.strip()) >= 40:
            add(f"T{len(topics)+1}", v.strip()[:60], v)

def mine_topics(case, texts):
    topics = []
    def add(tid, title, body):
        body = (body or "").strip()
        if not body and not title:
            return
        topics.append({"id": tid, "title": (title or body[:60]).strip(), "body": body or title})
    containers = [case] + [v for v in case.values() if isinstance(v, dict)]
    for cont in containers:
        _topics_from_container(cont, topics, add)
        if topics:
            break
    if topics:
        return topics
    # mine from materials, explicit markers first: numbered research
    # steps inside an explicit topic's body are content, never topics
    for rel, text in texts.items():
        if rel.endswith("case.json"):
            continue
        lines = text.splitlines()
        file_topics = []
        i = 0
        while i < len(lines):
            ln = lines[i].strip()
            if EXPLICIT_MARKER.search(ln):
                title = re.sub(r"^#{1,4}\s*", "", ln).strip("* ")
                title = re.sub(r"^(选题|候选|方案|Topic|Candidate|Proposal)\s*([一二三四五六七八九十]|\d+)\s*[:：]\s*", "", title, flags=re.I)
                body_lines = [ln]
                j = i + 1
                while j < len(lines) and not EXPLICIT_MARKER.search(lines[j].strip()) \
                      and not re.match(r"#{1,4}\s", lines[j].strip()):
                    body_lines.append(lines[j]); j += 1
                tid = f"T{len(topics)+len(file_topics)+1}"
                mm = re.search(r"\b(T\d+)\b", ln)
                if mm:
                    tid = mm.group(1)
                file_topics.append((tid, title, "\n".join(body_lines)))
                i = j
                continue
            i += 1
        if file_topics:
            for tid, title, body in file_topics:
                add(tid, title, body)
            continue
        # fallback: bare numbered items, only when the file carries no
        # explicit topic markers at all
        i = 0
        while i < len(lines):
            ln = lines[i].strip()
            if NUMBERED_ITEM.match(ln):
                body_lines = [ln]
                j = i + 1
                while j < len(lines) and not NUMBERED_ITEM.match(lines[j].strip()) \
                      and not re.match(r"#{1,4}\s", lines[j].strip()):
                    body_lines.append(lines[j]); j += 1
                body_text = "\n".join(body_lines)
                if len(body_text) >= 80:
                    add(f"T{len(topics)+1}", re.sub(r"^(?:\d{1,2}[.、)]|[(（]\d{1,2}[)）]|[一二三四五六七八九十]、)\s*", "", ln), body_text)
                i = j
                continue
            i += 1
    # dedupe by title token overlap
    seen, uniq = [], []
    for t in topics:
        ts = token_set(t["title"] + t["body"][:80])
        if any(containment(ts, s) > 0.85 for s in seen):
            continue
        seen.append(ts); uniq.append(t)
    return uniq

# ---------------------------------------------------------------- sharpening
SHARP_CUES = {
    "object": ["object", "population", "cohort", "samples of", "研究对象", "对象是", "对象为", "样本为", "针对",
               "招募", "纳入", "为研究对象", "patients with", "patients", "inpatients", "recruit", "enroll", "participants",
               "screen", "筛选", "研究人群", "受试者", "研究", "study", "investigate", "candidates"],
    "variables": ["variable", "outcome", "endpoint", "measure", "变量", "结局", "指标为", "指标", "测量", "predict", "预测",
                  "评分", "变化", "为结局", "为指标", "主要结局", "outcome is", "measured by",
                  "主要终点", "次要终点", "primary endpoint", "因变量", "自变量", "观察指标", "达标率"],
    "baseline": ["baseline", "compare against", "compared with", "versus", "vs.", "基线", "对照", "相比", "比较对象",
                 "对照组", "安慰剂", "比较", "compare", "against the", "与既往", "现有方法", "standard",
                 "参照组", "常规治疗", "常规随访", "usual care", "standard care", "现行方法"],
    "falsifiable": ["fails if", "falsif", "reject if", "below", "at least", "可证伪", "失败条件", "若未", "不低于", "至少",
                    "不成立", "无效", "则假设", "若", "如果", "p≥", "p>", "效应量", "差异小于", "低于",
                    "成功标准", "判定标准", "预设阈值", "判定为失败", "success criterion", "counts as failure"],
}
DELTA_CUES = ["novel", "new method", "new approach", "first to", "unlike existing", "propose a",
              "创新", "新方法", "首次", "区别于", "不同于", "增量", "提出一种", "提出新的",
              "区别在于", "不同之处", "与既往", "与以往", "率先", "填补", "尚无研究", "未见报道",
              "新理论", "新机制", "新设计", "core difference", "whereas existing", "unlike",
              "应用", "引入", "移植", "推广", "apply", "introduce", "transfer",
              "提出", "拟采用", "构建", "建立", "开发", "设计", "develop", "design", "establish", "propose"]
TRANSFER_CUES = ["应用到", "应用于", "应用至", "引入到", "引入", "移植到", "移植", "推广到", "推广至",
                 "迁移到", "迁移至", "场景迁移", "apply", "transfer", "introduce"]
VALUE_CUES = {
    "beneficiaries": ["patients", "clinicians", "users", "engineers", "farmers", "benefit", "受益", "患者", "用户", "工程师", "农户", "临床",
                      "医生", "人群", "医院", "planners", "operators", "need", "缺乏", "需要", "急需", "基层"],
    "cost": ["cost", "burden", "loss", "waste", "误诊", "成本", "损失", "负担", "浪费", "效率低", "无法指导", "无法", "空白",
             "患病率", "发病率", "死亡率", "每年新增", "疾病负担", "未满足需求", "prevalence", "incidence", "mortality",
             "unmet need", "affects", "每年约", "高发"],
    "change": ["would enable", "would allow", "improve", "reduce", "可实现", "将使", "降低", "提高", "改善", "指导", "预测工具"],
}

def draft_topic(topic, records, constraint_sents, other_premise_tokens=None):
    body_wo_head = "\n".join(ln for ln in topic["body"].splitlines()
                             if not ln.strip().startswith("#") and not EXPLICIT_MARKER.search(ln.strip()))
    sents = split_sentences(body_wo_head)
    sharp = {}
    for f, cues in SHARP_CUES.items():
        s = best_sentence(sents, cues)
        if f == "baseline" and s and cue_hit(s, ["standard deviation", "标准差"]):
            s = ""
        if f == "falsifiable" and s:
            # a falsifiable condition needs a conditional or an explicit
            # threshold/failure shape; a bare "若" in a methods sentence
            # is not one
            cond = re.search(r"(若|如果|fails if|if\b|reject if|当.+时)", s, re.I)
            failshape = re.search(r"(不成立|无效|失败|fails|reject|below|低于|小于|不显著|未达|at least|不低于|至少|≥|≤|p\s*[<>≥]|高于|优于|达到)", s, re.I)
            criterion = re.search(r"(成功标准|判定标准|预设阈值|判定为失败|判定失败|success criterion|counts as failure|would refute|判定标准为)", s, re.I)
            if not (cond and failshape) and not (criterion and re.search(r"\d|显著|高于|低于|优于|达到", s)) \
               and not re.search(r"(可证伪|falsif|失败条件)", s, re.I):
                s = ""
        if f in ("object", "variables") and s and len(s) < 8:
            s = ""
        sharp[f] = s
    # delta: cue sentence, negation-aware
    delta_sent, delta_negated, delta_grounded = "", False, False
    STRONG_DELTA = ["首次", "新方法", "新理论", "新机制", "区别于", "不同于", "区别在于", "提出一种", "提出新的",
                    "novel", "first to", "unlike", "core difference", "new method", "new approach"]
    cands = [(i, s) for i, s in enumerate(sents) if cue_hit(s, DELTA_CUES)]
    _WEAK2 = ["predict", "预测", "classify", "分类", "detect", "识别", "forecast", "估计"]
    _METHOD_CO = ["模型", "算法", "方法", "采用", "使用", "基于", "model", "using", "based", "method", "algorithm", "boosting", "框架"]
    for _i2, _s2 in enumerate(sents):
        if (_i2, _s2) not in cands and cue_hit(_s2, _WEAK2) and cue_hit(_s2, _METHOD_CO):
            cands.append((_i2, _s2))
    ordered = [c for c in cands if cue_hit(c[1], STRONG_DELTA)] + [c for c in cands if not cue_hit(c[1], STRONG_DELTA)]
    for idx, s in ordered:
        if has_negation(s):
            delta_negated = True
            continue
        delta_sent = s; delta_grounded = True
        # a delta claim often spans two adjacent sentences; join a
        # following cue-bearing sentence so coverage sees the whole claim
        if idx + 1 < len(sents) and cue_hit(sents[idx + 1], DELTA_CUES) and not has_negation(sents[idx + 1]):
            delta_sent = s + " " + sents[idx + 1]
        break
    if not delta_sent and not delta_negated:
        cand = [s for s in sents if s not in sharp.values() and len(s) > 20]
        delta_sent = max(cand, key=len) if cand else ""
    # novelty: containment of delta tokens in source sentences.
    # Claim scaffolding ("同时我们提出采用…作为干预子研究", "we propose
    # using...") is stripped from the needle first: framing tokens
    # must not dilute a covered core below the coverage threshold.
    _SCAF_CHARS = set("同时我们提出采用作为干预子研究本课题拟计划旨在通过进行开展的了方法")
    _SCAF_LATIN = {"propose", "using", "use", "via", "approach", "proposed", "present", "introduce"}
    def _core_tokens(sent):
        toks = token_set(sent) - GENERIC
        return {t for t in toks if not (len(t) == 2 and CJK.match(t[0]) and (t[0] in _SCAF_CHARS or t[1] in _SCAF_CHARS))
                and t not in _SCAF_LATIN}
    dtok = _core_tokens(delta_sent) or (token_set(delta_sent) - GENERIC)
    dpara = para_token_set(delta_sent) - GENERIC
    closest = []
    for r in records:
        best_c, best_s, best_p = 0.0, "", 0.0
        GAP_CUES = ["future work", "remains unknown", "remains unclear", "remains unaddressed", "remains an open",
                    "open question", "limitation", "未来工作", "仍属空白", "尚待", "仍未解决", "空白", "局限", "无法确定",
                    "should model", "应采用", "尚无研究", "未见报道", "缺乏证据", "证据不足", "仍属未知"]
        cover_sents = [s for s in r["sentences"] if not cue_hit(s, GAP_CUES)]
        for s in cover_sents:
            c = containment(dtok, token_set(s))
            if c > best_c:
                best_c, best_s = c, s
            best_p = max(best_p, containment(dpara, para_token_set(s)))
        for i2 in range(len(cover_sents) - 1):
            pair = cover_sents[i2] + " " + cover_sents[i2 + 1]
            c = containment(dtok, token_set(pair))
            if c > best_c:
                best_c, best_s = c, pair
        overall = containment(token_set(topic["body"]) - GENERIC, r["tokens"])
        closest.append({"source_id": r["id"], "title": r["title"], "year": r["year"],
                        "source_file": r["source_file"], "delta_containment": round(best_c, 4),
                        "para_containment": round(best_p, 4), "topic_containment": round(overall, 4),
                        "covering_sentence": best_s})
    closest.sort(key=lambda x: (-x["delta_containment"], -x["topic_containment"]))
    closest = closest[:3]
    covered = bool(closest and closest[0]["delta_containment"] >= 0.60)
    possible = bool(closest and not covered and
                    (closest[0]["delta_containment"] >= 0.45 or closest[0]["para_containment"] >= 0.50))
    # per-claim coverage: every distinct innovation claim in the topic
    # is judged against the closest work, not only the primary delta.
    # A topic bundling one covered claim with one novel claim is
    # "mixed": the covered claim must be named and re-scoped, neither
    # silently abandoned as a whole nor priced as fully novel.
    GAP_CUES_ALL = ["future work", "remains unknown", "remains unclear", "remains unaddressed", "remains an open",
                    "open question", "limitation", "未来工作", "仍属空白", "尚待", "仍未解决", "空白", "局限", "无法确定",
                    "should model", "应采用", "尚无研究", "未见报道", "缺乏证据", "证据不足", "仍属未知"]
    def _claim_type(sent):
        if cue_hit(sent, ["new question", "新问题", "首次提出问题"]):
            return "new_question"
        if cue_hit(sent, ["首次建立", "首次构建", "新建", "建立多中心", "建立数据库", "建立队列", "建立样本库",
                          "new dataset", "new database", "first cohort", "establish a", "建立.*数据库", "建立.*队列"]) or \
           (cue_hit(sent, ["数据库", "数据集", "样本库", "队列", "database", "dataset", "cohort", "registry"]) and
            cue_hit(sent, ["首次", "新建", "建立", "构建", "填补", "first", "new", "establish"])):
            return "data_innovation"
        if cue_hit(sent, TRANSFER_CUES):
            return "scenario_transfer"
        if cue_hit(sent, ["combine", "结合", "组合", "融合"]):
            return "new_combination"
        if cue_hit(sent, ["revise", "contradict", "修正", "推翻", "质疑"]):
            return "conclusion_revision"
        return "new_method"
    claims = []
    seen_claim_toks = []
    for _i, _sent in ordered:
        if has_negation(_sent):
            continue
        _toks = _core_tokens(_sent) or (token_set(_sent) - GENERIC)
        if any(containment(_toks, _st) > 0.8 for _st in seen_claim_toks):
            continue
        seen_claim_toks.append(_toks)
        _best = {"source_id": None, "year": None, "containment": 0.0, "para": 0.0, "sentence": ""}
        for r in records:
            _cs = [x for x in r["sentences"] if not cue_hit(x, GAP_CUES_ALL)]
            for x in _cs:
                _c = containment(_toks, token_set(x))
                if _c > _best["containment"]:
                    _best = {"source_id": r["id"], "year": r["year"], "containment": round(_c, 4),
                             "para": _best["para"], "sentence": x}
                _best["para"] = max(_best["para"], round(containment(para_token_set(_sent) - GENERIC, para_token_set(x)), 4))
            for _k in range(len(_cs) - 1):
                _pair = _cs[_k] + " " + _cs[_k + 1]
                _c = containment(_toks, token_set(_pair))
                if _c > _best["containment"]:
                    _best = {"source_id": r["id"], "year": r["year"], "containment": round(_c, 4),
                             "para": _best["para"], "sentence": _pair}
        _verdict = "covered" if _best["containment"] >= 0.60 else \
            "possible" if (_best["containment"] >= 0.45 or _best["para"] >= 0.50) else "clear"
        claims.append({"claim": _sent, "claim_type": _claim_type(_sent), "verdict": _verdict,
                       "closest_source_id": _best["source_id"], "closest_year": _best["year"],
                       "containment": _best["containment"], "para_containment": _best["para"],
                       "covering_sentence": _best["sentence"]})
        if len(claims) >= 4:
            break
    covered_claims = [c for c in claims if c["verdict"] == "covered"]
    clear_claims = [c for c in claims if c["verdict"] == "clear"]
    covered_all = bool(claims) and len(covered_claims) == len(claims)
    mixed_coverage = bool(covered_claims and clear_claims)
    if claims:
        covered = covered_all
        possible = possible or any(c["verdict"] == "possible" for c in claims)
    # delta type: negation claims no delta only when no grounded delta
    # sentence follows it; type follows the primary claim
    if (delta_negated and not delta_grounded) or not delta_sent:
        dtype = "none_found"
    elif covered_all:
        dtype = "none_found"
    elif claims:
        dtype = claims[0]["claim_type"]
    else:
        dtype = _claim_type(delta_sent)
    # premises
    premises = draft_premises(topic, sents, constraint_sents, other_premise_tokens or {})
    # value: beneficiaries prefer need/benefit semantics; a bare
    # population sentence ("研究对象为…患者") is the object, not a
    # beneficiary case, unless nothing stronger exists
    value = {k: best_sentence(sents, cues) for k, cues in VALUE_CUES.items()}
    _strong_ben = ["benefit", "受益", "需要", "缺乏", "急需", "need", "would enable", "可实现", "指导", "operators", "planners"]
    _ben = best_sentence(sents, _strong_ben)
    if _ben and cue_hit(_ben, VALUE_CUES["beneficiaries"]):
        value["beneficiaries"] = _ben
    quantified = bool(value["cost"] and re.search(r"\d+(\.\d+)?\s*(%|percent|倍|万|亿|元|美元|hours|小时|天|个月|例|名|人次|million|billion)", value["cost"]))
    stated_gap = bool(value["cost"] and cue_hit(value["cost"], ["空白", "无法", "缺乏", "gap", "cannot", "lack"]))
    theory_claim = bool(any(cue_hit(s, ["新理论", "理论创新", "new theory", "theoretical"]) for s in sents))
    # boundary delineation vs the closest prior work, dimension by
    # dimension: topic dimension sentence vs source dimension sentence,
    # so the innovation boundary is drawn line by line, not asserted
    boundary = []
    if closest:
        top = next((r for r in records if r["id"] == closest[0]["source_id"]), None)
        if top is not None:
            dim_fallback = {"task": sharp.get("object", ""), "method": delta_sent,
                            "data": sharp.get("object", ""), "evaluation": sharp.get("falsifiable", "") or sharp.get("variables", ""),
                            "conclusion": ""}
            for dim, cues in DIM_CUES.items():
                t_sent = best_sentence(sents, cues) or dim_fallback.get(dim, "")
                s_sent = top["dimensions"].get(dim, "")
                if not s_sent:
                    verdict, sim = "source_not_reported", None
                elif not t_sent:
                    verdict, sim = "topic_not_stated", None
                else:
                    _tt, _st = token_set(t_sent) - GENERIC, token_set(s_sent) - GENERIC
                    sim = round(2 * len(_tt & _st) / max(len(_tt) + len(_st), 1), 4)
                    verdict = "covered" if sim >= 0.5 else "partially_overlapping" if sim >= 0.25 else "distinct"
                _reason = ""
                if not (t_sent and s_sent):
                    if not s_sent:
                        _others = [r["id"] for r in records if r["id"] != top["id"] and r["dimensions"].get(dim)]
                        _reason = "closest source does not report this dimension" + \
                            (f"; reported by {', '.join(_others)} within scope" if _others else "; no provided record reports it")
                    else:
                        _reason = "topic does not state this dimension"
                boundary.append({"dimension": dim, "topic_statement": t_sent,
                                 "closest_source_id": top["id"], "closest_year": top["year"],
                                 "source_statement": s_sent, "similarity": sim, "verdict": verdict,
                                 "comparable": bool(t_sent and s_sent),
                                 "incomparability_reason": _reason})
    return {"sharp": sharp, "delta_sentence": delta_sent, "theory_claim": theory_claim, "boundary": boundary,
            "delta_claims": claims, "mixed_coverage": mixed_coverage, "covered_all": covered_all,
            "delta_negated": bool(delta_negated and not delta_grounded),
            "delta_grounded": delta_grounded,
            "delta_type": dtype, "closest": closest, "covered": covered, "possible_coverage": possible,
            "premises": premises, "value": value, "cost_quantified": quantified, "stated_gap": stated_gap}

PREMISE_DEFS = {
    "data_access": (["data", "dataset", "database", "registry", "数据", "数据集", "数据库", "登记库", "样本库", "样本", "采集", "ehr", "extract", "labs"],
                    ["available", "public", "download", "accessible", "可获取", "公开", "可下载", "已获批",
                     "已采集", "已收集", "已完成", "已有", "extract is available", "approved", "hold", "access is approved",
                     "已签署", "协议已签署", "已入库", "已脱敏", "已获得数据", "使用协议", "样本已入库"],
                    ["not open", "cannot obtain", "unavailable", "no access", "不对外开放", "无法获得", "不可获取", "未获批", "拒绝", "尚未获得", "未开放",
                     "尚未共享", "数据未开放", "样本量不足", "招募困难", "尚未招募", "数据尚未"]),
    "compute": (["gpu", "compute", "cluster", "算力", "计算资源", "服务器", "机时", "工作站", "云平台"],
                ["available", "allocated", "provided", "可用", "已分配", "提供", "allocation", "approved", "core-hours",
                 "已获批", "机时已获批", "已开通", "算力已落实"],
                ["unavailable", "no gpu", "insufficient", "无算力", "算力不足", "不可用", "没有gpu", "无gpu", "机时未获批", "排期已满", "算力未落实"]),
    "equipment": (["equipment", "instrument", "device", "设备", "仪器", "装置", "合作", "中心", "平台", "vendor", "实验室"],
                  ["available", "installed", "可用", "已安装", "具备", "已达成", "已签约", "contract exists",
                   "已购置", "平台可用", "实验室可完成", "本院可完成", "可在本院", "检测平台"],
                  ["unavailable", "broken", "no equipment", "设备不可用", "无设备", "损坏", "未达成", "尚未合作", "尚未达成", "未落实", "no vendor", "not been obtained",
                   "尚未购置", "设备排期"]),
    "time_window": (["month", "deadline", "timeline", "时间", "期限", "个月", "周期"],
                    ["within", "months available", "个月内", "周期充足", "window is", "窗口为", "周期为", "months", "个月", "window",
                     "随访已完成", "招募窗口", "时间窗"],
                    ["insufficient time", "时间不足", "来不及", "窗口已过"]),
    "skills": (["team", "expertise", "skills", "团队", "技能", "人员", "资质", "经验", "课题组", "多学科"],
               ["experienced", "expertise in", "具备", "熟悉", "有经验", "实施经验", "已发表", "data scientists", "engineers", "研究人员", "课题组", "团队有",
                "已组建", "团队已组建", "多学科团队"],
               ["no expertise", "lacks", "缺乏", "无相关经验", "不会", "无资质", "不具备", "无经验", "操作资质"]),
    "ethics_compliance": (["ethics", "approval", "consent", "伦理", "审批", "知情同意", "同意"],
                          ["approved", "approval obtained", "已获批", "已通过", "not required", "无需审批", "无需伦理", "不需伦理", "不需要伦理", "免伦理", "审批已获批", "ethics board approved",
                           "豁免知情同意", "伦理豁免", "已备案", "exempt", "irb approved"],
                          ["not approved", "rejected", "未获批", "未通过", "被拒", "未落实", "尚未取得", "未取得", "not been obtained", "has not been",
                           "伦理未备案", "尚未备案", "伦理尚未"]),
    "budget": (["budget", "funding", "经费", "预算", "资金"],
               ["funded", "budget allocated", "经费已落实", "预算充足", "budget is", "预算为", "经费充足", "已预留", "经费已预留",
                "已到账", "经费已到账", "经费已获批", "依托课题", "自筹经费", "经费已批"],
               ["no funding", "unfunded", "无经费", "经费未落实", "预算不足", "经费未", "经费尚未到账", "经费未到账"]),
}
ALL_TYPE_TOKENS = set()
for _tc, _ok, _bad in PREMISE_DEFS.values():
    ALL_TYPE_TOKENS |= token_set(" ".join(_tc))
GLOBAL_SCOPE_MARKERS = ["all topics", "every topic", "each topic", "portfolio", "this cycle",
                        "the project", "overall", "currently", "所有选题", "全部选题", "每个选题",
                        "本周期", "本项目", "整体", "组合预算", "项目预算", "目前", "现阶段"]
def draft_premises(topic, topic_sents, constraint_sents, other_premise_tokens=None):
    topic_tokens = token_set(topic.get("body", "")) - GENERIC
    other_premise_tokens = other_premise_tokens or {}
    out = {}
    all_sents = topic_sents + constraint_sents
    for name, (type_cues, ok_cues, bad_cues) in PREMISE_DEFS.items():
        status, evidence, note = "assumed", "", "not mentioned in materials; unverified assumption"
        premise_tokens = set()
        for ts in topic_sents:
            if cue_hit(ts, type_cues):
                premise_tokens |= token_set(ts) - GENERIC
        type_tokens = token_set(" ".join(type_cues))
        for s in all_sents:
            if not cue_hit(s, type_cues):
                continue
            in_topic = s in topic_sents
            overlap = (token_set(s) - GENERIC) & premise_tokens
            if cue_hit(s, bad_cues):
                if status == "evidenced" and not in_topic:
                    # the topic's own materials already evidence this
                    # premise; a generic contradiction elsewhere (sharing
                    # only premise-type vocabulary, e.g. another topic's
                    # unapproved ethics) must not override it
                    if len(overlap - type_tokens) < 2:
                        continue
                # A contradiction ("missing") is fatal, so it binds only
                # when it is about THIS topic. Specificity wins first:
                # if the sentence's distinctive tokens belong to OTHER
                # topics' premise vocabulary (>=2 shared), it is their
                # contradiction, not this topic's — even when phrased
                # with a global-sounding marker ("GPU unavailable this
                # cycle" is about the GPU topic). Otherwise it binds
                # when stated in the topic's own body, sharing >=2
                # distinctive tokens with the topic's premise-mentioning
                # sentences, phrased at global scope, or generic (<=2
                # distinctive tokens beyond the premise type itself,
                # e.g. 无经费 / 时间不足).
                distinctive = token_set(s) - GENERIC
                extra = distinctive - type_tokens
                others = other_premise_tokens.get(name, set())
                # subject-matter tokens exclude every premise type's own
                # vocabulary: sharing only 伦理/审批 with a sentence about
                # another topic's procedure does not make it this topic's
                subject = distinctive - ALL_TYPE_TOKENS
                specific_to_others = len(distinctive & others) >= 2 and len(overlap) < 2 and len(subject & topic_tokens) < 3
                global_scope = any(m in s.lower() for m in GLOBAL_SCOPE_MARKERS)
                if not specific_to_others and (in_topic or len(overlap) >= 2 or global_scope or len(extra) <= 2):
                    status, evidence, note = "missing", s, "materials contradict availability"
                    break
                continue
            if cue_hit(s, ok_cues):
                # availability statements for resource-specific premises
                # still need the >=2-token relevance link
                if not in_topic and name in ("data_access", "compute", "equipment") and len(overlap) < 2:
                    continue
                status, evidence, note = "evidenced", s, "availability stated in materials"
        if status == "assumed" and premise_tokens:
            note = "mentioned in materials but availability not stated; unverified assumption"
        out[name] = {"status": status, "evidence": evidence, "note": note,
                     "verification": f"Confirm {name} in writing (access letter / allocation / approval) before milestone M1."}
    return out

def parse_number_near(text, cues):
    for s in split_sentences(text):
        if cue_hit(s, cues):
            m = re.search(r"(\d[\d,]*\.?\d*)", s)
            if m:
                return float(m.group(1).replace(",", "")), s
    return None, ""

# ---------------------------------------------------------------- EV engine
def compute_topic(tid, topic, d, fill):
    def f(field, default=""):
        return fill.get((tid, field), default)
    sharp = {k: (f(k) or d["sharp"].get(k, "")) for k in SHARP_CUES}
    gaps = [k for k, v in sharp.items() if not v]
    testability = 5 if not gaps and re.search(r"\d|至少|不低于|below|at least", sharp["falsifiable"]) else \
                  4 if not gaps else max(1, 4 - len(gaps))
    dtype = f("delta_type") if f("delta_type") in ("new_question", "new_method", "scenario_transfer",
                                                   "new_combination", "conclusion_revision", "none_found",
                                                   "data_innovation") else d["delta_type"]
    covered = d["covered"]
    claims = [dict(c) for c in d.get("delta_claims", [])]
    if f("covers_delta").lower() in ("false", "no", "0"):
        covered = False
        if claims:
            claims[0]["verdict"] = "clear"
    if f("covers_delta").lower() in ("true", "yes", "1"):
        covered = True
        if claims:
            claims[0]["verdict"] = "covered"
    if f("delta_statement") and claims:
        _ftoks = token_set(f("delta_statement")) - GENERIC
        for c in claims:
            if c["verdict"] == "covered" and containment(token_set(c["claim"]) - GENERIC, _ftoks) < 0.5:
                c["verdict"] = "superseded_by_agent"
    mixed_coverage = bool(any(c["verdict"] == "covered" for c in claims)
                          and any(c["verdict"] == "clear" for c in claims) and not covered)
    # novelty 0-5
    if not d["closest"]:
        novelty = None
    elif dtype == "none_found" or covered:
        novelty = 0 if dtype == "none_found" and not d["delta_sentence"] else 1
        if covered:
            novelty = min(novelty, 1)
    elif d["possible_coverage"]:
        novelty = 2
    else:
        c0 = d["closest"][0]["delta_containment"]
        novelty = 5 if c0 < 0.15 else 4 if c0 < 0.30 else 3 if c0 < 0.45 else 2
        if dtype in ("scenario_transfer", "new_combination") and novelty > 3 and not f("nonobvious_argument"):
            novelty = 3
        if mixed_coverage and novelty > 3:
            novelty = 3  # part of the claimed innovation is already covered; the surviving part prices at most 3 until re-scoped
        if not d.get("delta_grounded") and not f("delta_statement"):
            novelty = min(novelty, 2)  # no grounded delta claim in materials: novelty stays weak until agent grounds it
    if f("novelty") and d["closest"]:
        # with zero source records novelty stays cannot_assess; an
        # override must not invent a novelty verdict from nothing
        try:
            nv = float(f("novelty"))
            if math.isfinite(nv):
                novelty = max(0, min(5, nv))
        except ValueError:
            pass
    # significance
    val = d["value"]
    sig = 2
    if val["beneficiaries"]:
        sig = 3
        if val["cost"] or val["change"] or d.get("stated_gap"):
            sig = 4
        if val["cost"] and d["cost_quantified"]:
            sig = 5
    if f("significance"):
        try:
            sv = float(f("significance"))
            if math.isfinite(sv):
                sig = max(0, min(5, sv))
        except ValueError: pass
    sig_basis_parts = []
    if val["beneficiaries"]:
        sig_basis_parts.append(f"beneficiaries/population stated: {val['beneficiaries'][:80]}")
    if val["cost"]:
        sig_basis_parts.append(f"status-quo cost/gap stated: {val['cost'][:80]}" + (" (quantified)" if d["cost_quantified"] else " (not quantified)"))
    if val["change"]:
        sig_basis_parts.append(f"expected change stated: {val['change'][:80]}")
    if not sig_basis_parts:
        sig_basis_parts.append("no beneficiary, cost or change sentence in materials; significance rests at the floor")
    significance_basis = f"significance={sig}: " + "; ".join(sig_basis_parts)
    # feasibility from premises (agent may override statuses in fill)
    premises = {}
    for name, p in d["premises"].items():
        st = f(f"premise_{name}") if f(f"premise_{name}") in ("evidenced", "assumed", "missing") else p["status"]
        premises[name] = {**p, "status": st}
    n_missing = sum(1 for p in premises.values() if p["status"] == "missing")
    n_assumed = sum(1 for p in premises.values() if p["status"] == "assumed")
    feas = 0 if n_missing >= 2 else 1 if n_missing == 1 else 5 if n_assumed == 0 else 4 if n_assumed <= 2 else 3
    if f("feasibility"):
        try:
            fv = float(f("feasibility"))
            if math.isfinite(fv):
                feas = max(0, min(5, fv))
        except ValueError: pass
    # risk: scoop / dead_end / method with numeric expected loss
    risks = []
    c0 = d["closest"][0]["delta_containment"] if d["closest"] else 0.0
    scoop_p = 0.8 if covered else 0.6 if d["possible_coverage"] else 0.3 if c0 >= 0.3 else 0.15
    risks.append({"type": "scoop", "probability": scoop_p, "impact": 4,
                  "description": "closest prior work covers or scoops the delta",
                  "mitigation": f("mitigation_scoop") or "Re-run coverage check against the closest source before M2; pivot delta if containment rises.",
                  "trigger": "new source with delta containment >= 0.60 appears",
                  "fallback": "pivot to the uncovered dimension or abandon at gate M2"})
    dead_p = 0.85 if n_missing else 0.4 if n_assumed >= 3 else 0.2
    risks.append({"type": "dead_end", "probability": dead_p, "impact": 5 if n_missing else 3,
                  "description": "a required resource premise cannot be secured",
                  "mitigation": f("mitigation_dead_end") or "Secure written premise confirmations at M1; kill criteria cap sunk cost.",
                  "trigger": "M1 premise confirmation not obtained by its date",
                  "fallback": "switch to the portfolio fallback topic"})
    meth_p = 0.5 if gaps else 0.25
    risks.append({"type": "method", "probability": meth_p, "impact": 3,
                  "description": "baseline comparison fails to show the claimed effect",
                  "mitigation": f("mitigation_method") or "Reproduce the baseline first (M2) before building the new method.",
                  "trigger": "interim effect below the falsifiable threshold at M3",
                  "fallback": "report the negative result as a conclusion revision or stop"})
    for r in risks:
        r["expected_loss"] = round(r["probability"] * r["impact"], 3)
    risk_loss = sum(r["expected_loss"] for r in risks)
    risk_manage = 5 if risk_loss < 1.5 else 4 if risk_loss < 2.5 else 3 if risk_loss < 3.5 else 2 if risk_loss < 5 else 1
    extreme_risk = any(r["probability"] >= 0.8 and r["impact"] >= 5 for r in risks)
    # resource cost (units: person-months-ish, transparent estimate)
    cost = None
    if f("resource_cost"):
        try:
            cv = float(f("resource_cost"))
            if math.isfinite(cv) and cv > 0:
                cost = cv
        except ValueError: pass
    if cost is None:
        cost = round(2.0 + 0.5 * n_assumed + 1.0 * n_missing + (0.5 if gaps else 0.0), 2)
    # scenario EV
    nov = novelty if novelty is not None else 2.0
    p_succ = 0.50 + 0.08 * (feas - 3) - 0.05 * risk_loss + 0.04 * (nov - 3)
    if f("p_success"):
        try:
            pv = float(f("p_success"))
            if math.isfinite(pv):
                p_succ = pv
        except ValueError: pass
    p_succ = max(0.05, min(0.90, p_succ))
    value = sig * (1.0 + nov / 5.0)  # value-if-success on a 0..10 scale
    kill_cap = 0.6  # kill criteria cap pessimistic loss at 60% of cost
    scenarios = [
        {"name": "optimistic", "probability": round(p_succ * 0.4, 4),
         "payoff": round(value * 1.4 - cost * 0.8, 3), "basis": "effect exceeds threshold, premises land early"},
        {"name": "base", "probability": round(p_succ * 0.6, 4),
         "payoff": round(value - cost, 3), "basis": "effect meets threshold, premises land as assumed"},
        {"name": "pessimistic", "probability": round(1 - p_succ, 4),
         "payoff": round(-cost * kill_cap, 3), "basis": "killed at a milestone gate; loss capped by kill criteria"},
    ]
    ev = round(sum(s["probability"] * s["payoff"] for s in scenarios), 4)
    ev_per_cost = round(ev / cost, 4) if cost else 0.0
    # milestones + kill criteria
    thr = sharp["falsifiable"] or "the pre-registered effect threshold (to be fixed at M1)"
    _assumed_list = [k for k, v in premises.items() if v["status"] == "assumed"]
    _c0 = d["closest"][0] if d["closest"] else None
    _eval_excerpt = ""
    if _c0:
        _ev_b = next((b for b in d.get("boundary", []) if b["dimension"] == "evaluation"), None)
        _eval_excerpt = (_ev_b or {}).get("source_statement", "")
    milestones = [
        {"gate": "M1", "name": "premise lock", "metric": "all missing/assumed premises confirmed in writing",
         "threshold": "0 missing premises; assumed premises (" + (", ".join(_assumed_list) if _assumed_list else "none") + ") each have a named verifier",
         "kill_criterion": "any premise still missing at M1 -> abandon or switch to fallback",
         "kill_action": "abandon"},
        {"gate": "M2", "name": "baseline reproduction",
         "metric": "baseline reproduced on the topic's data" + (f"; closest prior work {_c0['source_id']} ({_c0['year'] or 'year n/a'}) evaluation: {_eval_excerpt[:100]}" if _c0 and _eval_excerpt else ""),
         "threshold": "baseline metric within 10% of the closest prior work's reported value" + (f" ({_c0['source_id']}, {_c0['year'] or 'year n/a'})" if _c0 else ""),
         "kill_criterion": "baseline cannot be reproduced -> revise design before spending on the new method",
         "kill_action": "revise"},
        {"gate": "M3", "name": "interim effect", "metric": thr,
         "threshold": "effect direction correct and >= 50% of the claimed threshold at interim",
         "kill_criterion": "interim effect < 50% of threshold -> kill; sunk cost capped at the pessimistic scenario",
         "kill_action": "abandon"},
        {"gate": "M4", "name": "full evaluation", "metric": thr,
         "threshold": "full falsifiable condition evaluated on held-out data",
         "kill_criterion": "condition not met -> publish as conclusion revision or stop; do not extend silently",
         "kill_action": "revise"},
    ]
    # decision: exactly one of advance / revise / abandon; reasons cite
    # the specific evidence (source id/year, premise, sentence) so the
    # verdict can be re-checked without trusting the engine
    _txt_all = topic.get("body", "") + topic.get("title", "")
    _cjk_n = len(CJK.findall(_txt_all)); _lat_n = len(re.findall(r"[A-Za-z]+", _txt_all))
    zh = _cjk_n >= 30 and _cjk_n > _lat_n
    def R(en, cn):
        return cn if zh else en
    reasons = []
    closest0 = d["closest"][0] if d["closest"] else None
    missing_names = [k for k, v in premises.items() if v["status"] == "missing"]
    assumed_names = [k for k, v in premises.items() if v["status"] == "assumed"]
    if covered or dtype == "none_found":
        decision = "abandon"
        if covered and closest0:
            reasons.append(R(
                f"delta covered by {closest0['source_id']} ({closest0['year'] or 'year n/a'}): containment {closest0['delta_containment']} >= 0.60; covering sentence: {closest0['covering_sentence'][:120]}",
                f"增量被 {closest0['source_id']}（{closest0['year'] or '年份未标注'}）覆盖：包含度 {closest0['delta_containment']} ≥ 0.60；覆盖句：{closest0['covering_sentence'][:120]}"))
        elif d["delta_negated"]:
            reasons.append(R("topic explicitly claims no new delta (negated delta sentence); novelty 0 as stated",
                             "选题明确声明不提出新增量（否定句），按其自述创新性为 0"))
        else:
            reasons.append(R("no grounded delta claim found in the topic text; nothing to price as innovation",
                             "选题文本中未找到有依据的增量主张，无可评估的创新点"))
    elif n_missing >= 1:
        decision = "abandon"
        for mn in missing_names:
            reasons.append(R(
                f"premise {mn} contradicted/missing in materials: {premises[mn]['evidence'][:120]}",
                f"前提 {mn} 被材料否定/缺失：{premises[mn]['evidence'][:120]}"))
        reasons.append(R("EV cannot be realized as stated until the premise is secured; re-scope or secure it, then re-evaluate",
                         "前提落实前期望值无法兑现；须先落实前提或缩小选题范围后重评"))
        for mn in missing_names:
            reasons.append(R(f"unblock {mn}: {premises[mn]['verification']}",
                             f"解除 {mn} 的路径：{premises[mn]['verification']}"))
    elif mixed_coverage:
        decision = "revise"
        for c in claims:
            if c["verdict"] == "covered":
                reasons.append(R(
                    f"mixed coverage: claim '{c['claim'][:80]}' is covered by {c['closest_source_id']} ({c['closest_year'] or 'year n/a'}, containment {c['containment']}); drop or relabel that claim as prior work and re-scope the topic around the surviving claim(s)",
                    f"混合覆盖：创新陈述「{c['claim'][:80]}」已被 {c['closest_source_id']}（{c['closest_year'] or '年份未标注'}，包含度 {c['containment']}）覆盖；须删除该陈述或将其改述为已有工作，围绕未被覆盖的陈述重新界定选题"))
        reasons.append(R(f"novelty capped at 3 while a covered claim is bundled as innovation (EV={ev})",
                         f"被覆盖陈述仍打包为创新点期间创新性上限为 3（EV={ev}）"))
    elif extreme_risk and ev <= 0:
        decision = "abandon"; reasons.append(R("extreme risk (p>=0.8, impact>=5) with non-positive expected value",
                                                "极端风险（p≥0.8 且影响≥5）且期望值非正"))
    elif gaps:
        decision = "revise"; reasons.append(R(
            f"sharpened question incomplete: missing {', '.join(gaps)}; supply the grounding sentence(s) from the materials before scoring",
            f"研究问题未拆解完整：缺 {', '.join(gaps)}；须先从材料中补齐对应表述再评分"))
    elif ev <= 0:
        decision = "revise"
        _top_risk = max(risks, key=lambda r: r["expected_loss"])
        reasons.append(R(
            f"expected value non-positive (EV={ev} = scenarios on value {round(value,2)}, cost={cost}, p_success={round(p_succ,4)}, risk_loss={round(risk_loss,3)} driven by {_top_risk['type']} p={_top_risk['probability']}ximpact {_top_risk['impact']}); redesign, raise significance/novelty evidence, or cut cost before advancing",
            f"期望值为非正（EV={ev}：成功价值 {round(value,2)}、成本={cost}、成功概率={round(p_succ,4)}、风险期望损失={round(risk_loss,3)}，主导风险 {_top_risk['type']} p={_top_risk['probability']}×影响 {_top_risk['impact']}）；须重新设计、补强重要性/创新性证据或压缩成本后再推进"))
    elif n_assumed >= 3:
        decision = "revise"; reasons.append(R(
            f"{n_assumed} unverified premises ({', '.join(assumed_names)}); lock premises at M1 first",
            f"{n_assumed} 项前提未经证实（{', '.join(assumed_names)}）；须先在 M1 锁定前提"))
    elif novelty is None:
        decision = "revise"; reasons.append(R("no source records to judge novelty against; novelty is cannot_assess (not zero)",
                                                "无文献记录可比对创新性；创新性为无法评估（非 0）"))
    elif novelty <= 2:
        decision = "revise"
        if d["possible_coverage"] and closest0:
            reasons.append(R(
                f"possible coverage by {closest0['source_id']} ({closest0['year'] or 'year n/a'}): containment {closest0['delta_containment']} / paraphrase {closest0['para_containment']} in the review band; resolve covers_delta against the covering sentence before advancing",
                f"可能被 {closest0['source_id']}（{closest0['year'] or '年份未标注'}）覆盖：包含度 {closest0['delta_containment']} / 改写信号 {closest0['para_containment']} 落入复核带；推进前须对覆盖句作出 covers_delta 判定"))
        else:
            reasons.append(R(f"novelty weak (novelty={novelty}); strengthen or re-scope the delta against the closest work",
                             f"创新性偏弱（novelty={novelty}）；须对照最近工作强化或重新界定增量"))
    else:
        decision = "advance"
        if closest0:
            _distinct = [b["dimension"] for b in d.get("boundary", []) if b["verdict"] in ("distinct", "partially_overlapping")]
            reasons.append(R(
                f"positive EV ({ev} on value {round(value,2)}, cost {cost}, p_success {round(p_succ,4)}); delta separated from closest work {closest0['source_id']} ({closest0['year'] or 'year n/a'}, containment {closest0['delta_containment']})" + (f" on dimensions {', '.join(_distinct)}" if _distinct else "") + f"; {significance_basis}; feasibility {feas} with no missing premise; proceed under milestone gates",
                f"期望值为正（{ev}：成功价值 {round(value,2)}、成本 {cost}、成功概率 {round(p_succ,4)}）；增量与最近工作 {closest0['source_id']}（{closest0['year'] or '年份未标注'}，包含度 {closest0['delta_containment']}）已拉开" + (f"（维度：{', '.join(_distinct)}）" if _distinct else "") + f"；{significance_basis}；可行性 {feas} 且无缺失前提；在里程碑门下推进"))
        else:
            reasons.append(R("positive EV, no missing premise; proceed under milestone gates",
                             "期望值为正且无缺失前提；在里程碑门下推进"))
    if dtype == "scenario_transfer" and d.get("theory_claim"):
        reasons.append(R("reclassified: the claimed 'new theory' is a scenario transfer of an existing method; novelty capped at 3 unless a non-obvious argument is supplied",
                         "已重新归类：所称“新理论”实为既有方法的场景迁移；除非补非显然论证，创新性上限为 3"))
    elif dtype == "scenario_transfer":
        reasons.append(R("delta type is scenario transfer (existing method, new setting), not method/theory innovation; novelty capped at 3 without a non-obvious argument",
                         "增量类型为场景迁移（既有方法换场景），非方法/理论创新；无非显然论证时创新性上限为 3"))
    return {
        "id": tid, "title": topic["title"], "sharpened_question": sharp, "sharpening_gaps": gaps,
        "testability": testability, "delta_statement": f("delta_statement") or d["delta_sentence"],
        "delta_type": dtype, "delta_negated": d["delta_negated"], "covered": covered,
        "delta_grounded": bool(d.get("delta_grounded") or f("delta_statement")),
        "theory_claim": bool(d.get("theory_claim")),
        "transfer_dressed_as_theory": bool(dtype == "scenario_transfer" and d.get("theory_claim")),
        "boundary_vs_closest": d.get("boundary", []),
        "possible_coverage": d["possible_coverage"], "closest_prior_work": d["closest"],
        "novelty": novelty, "novelty_status": "assessed" if novelty is not None else "cannot_assess",
        "significance": sig, "significance_basis": significance_basis,
        "value_case": {**d["value"], "cost_quantified": d["cost_quantified"], "significance_basis": significance_basis},
        "delta_claims": claims, "mixed_coverage": mixed_coverage,
        "feasibility": feas, "premises": premises, "risks": risks, "risk_loss": round(risk_loss, 3),
        "risk_manageability": risk_manage, "extreme_risk": extreme_risk,
        "resource_cost": cost, "p_success": round(p_succ, 4), "scenarios": scenarios,
        "expected_value": ev, "ev_per_cost": ev_per_cost, "milestones": milestones,
        "decision": decision, "decision_reasons": reasons,
        "kill_criteria": [m["kill_criterion"] for m in milestones],
    }

def portfolio(topics, budget):
    """Rank by EV per cost; select advance topics under budget with a
    15% diversification discount for correlated bets (same closest
    source + same delta type as an already-selected topic)."""
    ranked = sorted(topics, key=lambda t: (-t["ev_per_cost"], -t["expected_value"], t["id"]))
    for i, t in enumerate(ranked, 1):
        t["rank"] = i
    selected, spent, seen_keys = [], 0.0, set()
    for t in ranked:
        adj_ev = t["expected_value"]
        key = (t["closest_prior_work"][0]["source_id"] if t["closest_prior_work"] else None, t["delta_type"])
        corr = key in seen_keys and key[0] is not None
        if corr:
            adj_ev = round(adj_ev * 0.85, 4)
        t["portfolio_adjusted_ev"] = adj_ev
        t["correlated_with_selected"] = bool(corr)
        if t["decision"] == "advance" and spent + t["resource_cost"] <= budget:
            selected.append(t["id"]); spent += t["resource_cost"]; seen_keys.add(key)
            t["portfolio_status"] = "selected"
        elif t["decision"] == "advance":
            t["portfolio_status"] = "advance_but_over_budget"
        elif t["decision"] == "revise":
            t["portfolio_status"] = "hold_for_revision"
        else:
            t["portfolio_status"] = "excluded_abandoned"
    fallback = next((t["id"] for t in ranked if t["decision"] == "advance" and t["id"] not in selected), None) or \
               next((t["id"] for t in ranked if t["decision"] == "revise"), None)
    return {"ranking": [t["id"] for t in ranked], "budget": budget, "budget_spent": round(spent, 2),
            "selected": selected, "fallback_topic": fallback,
            "note": "selection = advance topics in EV-per-cost order until the resource budget is exhausted; "
                    "correlated bets (same closest source and delta type) carry a 15% EV discount in portfolio_adjusted_ev"}

# ---------------------------------------------------------------- contract
ALIASES = {
    "topic_evaluations": ["选题评估", "评估结果", "topics", "evaluations", "综合评估", "综合评分"], "ranking": ["排名", "排序", "rank", "选题排名"],
    "novelty_assessment": ["新颖性评估", "创新点判定", "创新性评估", "novelty", "innovation_claims", "创新点识别", "创新性评分", "创新评分", "新颖性评分"],
    "feasibility_assessment": ["可行性评估", "可行性结论", "可行性核查", "feasibility", "premise_checks", "可行性评分", "可行性前提", "前提核查"],
    "risk_registers": ["风险登记", "风险", "risks", "风险评估"], "decision_summary": ["决策结论", "决策摘要", "推荐结论", "结论", "decision"],
    "research_gaps": ["研究空白", "空白", "gaps"], "uncertainties": ["不确定性", "uncertainty"],
    "evidence_matrix": ["证据矩阵", "证据表", "evidence", "文献证据"], "comparison": ["比较矩阵", "已有工作比较", "差异对照", "prior_work_comparison", "文献比较", "文献对照", "已有工作对照", "创新边界", "边界对照"],
    "question_decomposition": ["问题拆解", "研究问题拆解", "sharpened_questions", "问题定义", "选题定义", "研究问题", "研究问题定义"],
    "search_scope": ["检索范围", "检索协议", "search_protocol", "证据范围", "筛选标准", "纳排规则", "纳排标准", "检索覆盖"],
    "conflicting_evidence": ["冲突证据", "冲突"], "status": ["状态"],
    "portfolio": ["组合", "选题组合", "portfolio_selection"], "expected_value": ["期望值", "情景期望值", "scenario_ev"],
    "milestones": ["里程碑", "milestone_plan"], "kill_criteria": ["杀死标准", "终止标准", "kill"],
    "alternatives": ["备选方案", "备选"], "decision_rationale": ["决策依据", "依据"],
    "value_case": ["价值论证", "价值", "重要性", "重要性评估", "重要性评分"], "evidence_chain": ["证据链", "证据回链", "证据定位"],
    "resource_gaps": ["资源缺口", "资源", "premises", "资源前提"], "scenarios": ["情景", "情景分析"],
    "recommendation": ["推荐", "推进建议", "决策建议"], "conclusions": ["综合结论"],
    "topic_evaluations_extra": [],
}
def norm_key(s):
    s = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", str(s))
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "_", s.lower()).strip("_")

def _field_name(f):
    if isinstance(f, dict):
        for k in ("name", "field", "key", "title", "id"):
            if f.get(k):
                return str(f[k])
        return None
    return str(f)

def fill_contract(case, facts):
    oc = case.get("output_contract") or case.get("contract") or {}
    if isinstance(oc, dict):
        raw = oc.get("fields") or oc.get("required") or [k for k in oc.keys() if k not in ("fields", "required")]
    elif isinstance(oc, list):
        raw = oc
    else:
        raw = []
    fields = [n for n in (_field_name(f) for f in raw) if n]
    if not fields:
        fields = ["topic_evaluations", "ranking", "novelty_assessment", "feasibility_assessment",
                  "risk_registers", "decision_summary", "research_gaps", "uncertainties", "status"]
    alias_to_fact = {}
    for fact, names in ALIASES.items():
        alias_to_fact[norm_key(fact)] = fact
        for n in names:
            alias_to_fact[norm_key(n)] = fact
    result, unfilled = {}, []
    for fld in fields:
        nf = norm_key(fld)
        if nf in facts:
            result[fld] = facts[nf]; continue
        if nf in alias_to_fact and alias_to_fact[nf] in facts:
            result[fld] = facts[alias_to_fact[nf]]; continue
        # token-overlap fallback (CJK bigrams + latin tokens) against
        # fact keys AND their alias names, so a Chinese contract field
        # can reach the fact that carries its content
        ftok = token_set(str(fld))
        best, best_sc = None, 0.0
        candidates = [(fk, token_set(fk.replace("_", " "))) for fk in facts]
        for fact, names in ALIASES.items():
            if fact in facts:
                candidates += [(fact, token_set(n)) for n in names]
        for fk, ctoks in candidates:
            sc = containment(ftok, ctoks)
            if sc > best_sc:
                best, best_sc = facts[fk], sc
        if best is not None and best_sc >= 0.5:
            result[fld] = best
        else:
            result[fld] = None; unfilled.append(fld)
    return result, unfilled, fields

# ---------------------------------------------------------------- pipeline
KNOWN_FILL_FIELDS = {"object", "variables", "baseline", "falsifiable", "delta_statement", "delta_type",
                     "covers_delta", "nonobvious_argument", "novelty", "significance", "feasibility",
                     "p_success", "resource_cost", "mitigation_scoop", "mitigation_dead_end", "mitigation_method"}
def parse_fill(path):
    fill = {}
    if path and Path(path).exists():
        for ln in Path(path).read_text(encoding="utf-8-sig", errors="replace").splitlines():
            if not ln.strip() or ln.startswith("#"):
                continue
            parts = ln.split("\t")
            if len(parts) >= 3:
                fill[(parts[0].strip(), parts[1].strip())] = "\t".join(parts[2:]).strip()
                continue
            # whitespace-separated fallback: "T1 novelty 4" must not be
            # silently ignored when an agent writes spaces for tabs
            wp = ln.split(None, 2)
            if len(wp) == 3 and re.match(r"^[A-Za-z]\w*$", wp[0]) and \
               (wp[1] in KNOWN_FILL_FIELDS or wp[1].startswith("premise_")):
                fill[(wp[0], wp[1])] = wp[2].strip()
    return fill

def write_fill(path, topics, drafts, existing):
    lines = ["# fill.tsv — the ONLY file the agent edits. Format: topic_id<TAB>field<TAB>value",
             "# Fields: object variables baseline falsifiable delta_statement delta_type covers_delta",
             "#         nonobvious_argument novelty significance feasibility p_success resource_cost",
             "#         premise_<name> (evidenced|assumed|missing) mitigation_scoop mitigation_dead_end mitigation_method",
             "# Empty value = keep the mechanical draft. Delete a MISSING marker by supplying the value."]
    for t, d in zip(topics, drafts):
        tid = t["id"]
        lines.append(f"# --- {tid}: {t['title']}")
        for fld in ("object", "variables", "baseline", "falsifiable"):
            v = existing.get((tid, fld), d["sharp"].get(fld, ""))
            if not v:
                lines.append(f"# MISSING {tid}.{fld}: sharpen from materials, then fill the next line")
            lines.append(f"{tid}\t{fld}\t{v}")
        dv = existing.get((tid, "delta_statement"), d["delta_sentence"] if d.get("delta_grounded") else "")
        if not dv:
            lines.append(f"# MISSING {tid}.delta_statement: no grounded delta claim in materials; state the delta or leave empty (novelty stays capped)")
        lines.append(f"{tid}\tdelta_statement\t{dv}")
        lines.append(f"{tid}\tdelta_type\t{existing.get((tid,'delta_type'), d['delta_type'])}")
        lines.append(f"{tid}\tcovers_delta\t{existing.get((tid,'covers_delta'), str(d['covered']).lower())}")
        for name, p in d["premises"].items():
            lines.append(f"{tid}\tpremise_{name}\t{existing.get((tid,'premise_'+name), p['status'])}")
        # re-emit every other agent-supplied field (numeric overrides,
        # mitigations, nonobvious_argument): the fill round-trip must
        # never silently drop an override the agent already wrote
        emitted = {"object", "variables", "baseline", "falsifiable", "delta_statement", "delta_type", "covers_delta"} | {f"premise_{n}" for n in d["premises"]}
        for (t2, f2), v in sorted(existing.items()):
            if t2 == tid and f2 not in emitted:
                lines.append(f"{tid}\t{f2}\t{v}")
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")

def find_conflicts_and_gaps(records):
    conflicts, gaps = [], []
    for r in records:
        for s in r["sentences"]:
            if cue_hit(s, ["limitation", "future work", "open question", "局限", "未来工作", "仍未解决", "尚待", "空白", "未涉及", "无法确定",
                           "未见报道", "尚无研究", "证据不足", "缺乏证据", "证据有限", "remains unknown", "remains unclear"]):
                gaps.append({"gap": s, "source_id": r["id"], "source_file": r["source_file"], "basis": "stated limitation / future-work sentence in the source"})
    # dimension-absence gaps: a comparison dimension no provided record
    # reports is a real, checkable research gap within this scope
    if records:
        for dim in DIM_CUES:
            present = [r["id"] for r in records if r["dimensions"].get(dim)]
            if not present:
                gaps.append({"gap": f"no provided record reports the '{dim}' dimension; comparisons on it are not possible within this scope",
                             "source_id": None, "source_file": None, "basis": "dimension absent from every provided record"})
            elif len(present) < len(records) / 2:
                gaps.append({"gap": f"the '{dim}' dimension is reported by only {len(present)} of {len(records)} provided records ({', '.join(present)}); evidence on it is thin",
                             "source_id": None, "source_file": None, "basis": "dimension reported by a minority of provided records"})
    pos = ["improved", "significantly", "优于", "显著提高", "outperform", "显著低于", "显著高于", "显著改善",
           "显著相关", "显著差异", "higher", "lower", "benefit", "明显改善", "明显优于", "统计学显著", "显著优于"]
    neg = ["no difference", "no significant", "did not significantly", "not significant", "无显著差异", "未见差异",
           "无显著", "不显著", "无差异", "未达显著", "no association", "not associated",
           "无统计学意义", "差异无统计学意义", "未达到统计学显著", "未达统计学显著", "no statistically"]
    explicit = ["结论不一致", "结论相反", "不一致", "相矛盾", "冲突", "inconsistent", "contradict", "conflicting"]
    pairs_checked = 0
    seen_pairs = set()
    for i, a in enumerate(records):
        for b in records[i + 1:]:
            pairs_checked += 1
            shared = (a["tokens"] & b["tokens"]) - GENERIC
            def _pol(sent):
                if cue_hit(sent, neg):
                    return "neg"
                if re.search(r"p\s*[>≥]\s*0\.05|p\s*=\s*0\.(?:[1-9]\d*|0[5-9])", sent, re.I):
                    return "neg"
                if cue_hit(sent, pos) or re.search(r"p\s*[<≤]\s*0\.05|p\s*=\s*0\.0[0-4]", sent, re.I):
                    return "pos"
                return ""
            pa = any(_pol(s) == "pos" for s in a["sentences"])
            na = any(_pol(s) == "neg" for s in a["sentences"])
            pb = any(_pol(s) == "pos" for s in b["sentences"])
            nb = any(_pol(s) == "neg" for s in b["sentences"])
            exp_ab = any(cue_hit(s, explicit) for s in a["sentences"] + b["sentences"])
            if ((pa and nb) or (pb and na)) and len(shared) >= 2:
                def _n(rec):
                    ns = [int(x.replace(",", "")) for x in re.findall(r"(\d[\d,]*)\s*(?:名|例|patients|participants|admissions|样本|cells|个电池|个样本)", rec["body"])]
                    return max(ns) if ns else None
                _na, _nb = _n(a), _n(b)
                if _na and _nb and _na != _nb:
                    _strong, _weak = (a, b) if _na > _nb else (b, a)
                    _basis = (f"both conclusions are reported; scoring follows {_strong['id']} ({_strong['year'] or 'year n/a'}, n={max(_na,_nb)}) "
                              f"over {_weak['id']} ({_weak['year'] or 'year n/a'}, n={min(_na,_nb)}) on sample size; "
                              f"novelty claims relying on the weaker side are flagged, neither side is hidden")
                else:
                    _basis = "both conclusions are reported; scoring follows the larger / more direct source and novelty claims relying on the weaker side are flagged, neither side is hidden"
                conflicts.append({"source_a": a["id"], "source_b": b["id"],
                                  "conflict": "opposite-polarity conclusions on shared claims",
                                  "shared_terms": sorted(shared)[:8],
                                  "resolution_basis": _basis})
                seen_pairs.add((a["id"], b["id"]))
            elif exp_ab and len(shared) >= 2 and (a["id"], b["id"]) not in seen_pairs:
                conflicts.append({"source_a": a["id"], "source_b": b["id"],
                                  "conflict": "sources explicitly flag inconsistent conclusions on shared claims",
                                  "shared_terms": sorted(shared)[:8],
                                  "resolution_basis": "the inconsistency is registered as stated by the sources; conclusions depending on the contested claim carry an uncertainty note"})
                seen_pairs.add((a["id"], b["id"]))
    register = {"entries": conflicts, "pairs_checked": pairs_checked,
                "statement": ("opposite-polarity and explicitly-flagged inconsistencies were checked across every pair of provided records; "
                              "'no conflict found' below means none within the provided records, not that the literature agrees")}
    return register, gaps[:12]

def mine_search_scope(texts):
    scope = {"databases": [], "queries": [], "screening": {}, "statement": ""}
    blob = "\n".join(texts.values())
    for db in ("PubMed", "Scopus", "Web of Science", "CNKI", "知网", "IEEE", "Embase", "arXiv",
               "Cochrane", "万方", "维普", "Google Scholar", "ClinicalTrials", "medRxiv", "中国生物医学文献"):
        if db.lower() in blob.lower():
            scope["databases"].append(db)
    for m in re.finditer(r'query\s*["“]([^"”]{3,120})["”]|检索式[:：]\s*([^\n。；]{3,120})|检索策略[为是：:]\s*([^\n。；]{3,120})|检索词[为：:]\s*([^\n。；]{3,120})|searched with\s*["“]([^"”]{3,120})["”]', blob, re.I):
        scope["queries"].append(next(g for g in m.groups() if g).strip())
    scope["inclusion_criteria"] = []
    scope["exclusion_criteria"] = []
    for s2 in split_sentences(blob):
        if cue_hit(s2, ["inclusion criteria", "纳入标准", "入选标准", "eligible if", "纳入条件", "入选条件", "eligibility"]):
            scope["inclusion_criteria"].append(s2)
        if cue_hit(s2, ["exclusion criteria", "排除标准", "排除条件", "excluded if", "剔除标准", "不符合纳入"]):
            scope["exclusion_criteria"].append(s2)
    for key, pats in (("identified", [r"identified\s+([\d,]+)", r"检出\s*([\d,]+)", r"检索到\s*([\d,]+)", r"共检索\w*\s*([\d,]+)", r"获得\s*([\d,]+)\s*篇"]),
                      ("screened", [r"screened\s+([\d,]+)", r"初筛\s*([\d,]+)", r"筛选\s*([\d,]+)", r"筛查\s*([\d,]+)"]),
                      ("included", [r"included\s+([\d,]+)", r"纳入\s*([\d,]+)", r"最终纳入\s*([\d,]+)", r"纳入文献\s*([\d,]+)"])):
        for s in split_sentences(blob):
            if cue_hit(s, ["search", "screen", "检索", "筛选", "初筛", "检出", "筛查", "protocol", "协议", "最终纳入", "共检出"]):
                m = next((re.search(p, s, re.I) for p in pats if re.search(p, s, re.I)), None)
                if m:
                    # a count of people (纳入 400 名患者) is a sample size,
                    # never a screening-flow count
                    tail = s[m.end(1):m.end(1) + 6]
                    if re.match(r"\s*(名|例|人|patients|participants)", tail):
                        continue
                    scope["screening"][key] = int(m.group(1).replace(",", "")); break
    scope["statement"] = ("Novelty is judged only against the provided records; "
                          "'not found' means not found in this scope, never 'does not exist'.")
    return scope

class GuardRefusal(Exception):
    pass

def _evidence_chain(t, n_records, sent_file=None):
    """Every judgment traced back to a concrete source position:
    source id + year + the actual sentence, or an explicit
    'not found in the provided records' scope statement."""
    chain = []
    c0 = t["closest_prior_work"][0] if t["closest_prior_work"] else None
    if c0:
        _bnd = "; ".join(f"{b['dimension']}={b['verdict']}" for b in t.get("boundary_vs_closest", []))
        _clm = "; ".join(f"claim[{c['claim_type']}]={c['verdict']} vs {c['closest_source_id']} ({c['closest_year']})" for c in t.get("delta_claims", []))
        chain.append({"judgment": f"novelty={t['novelty']} ({t['novelty_status']})",
                      "basis": f"delta containment {c0['delta_containment']} vs closest source; covered={t['covered']}, possible_coverage={t['possible_coverage']}, mixed_coverage={t.get('mixed_coverage', False)}"
                               + (f"; boundary: {_bnd}" if _bnd else "") + (f"; claims: {_clm}" if _clm else ""),
                      "source_id": c0["source_id"], "year": c0["year"], "source_file": c0["source_file"],
                      "excerpt": c0["covering_sentence"][:200]})
    else:
        chain.append({"judgment": f"novelty={t['novelty']} ({t['novelty_status']})",
                      "basis": f"no source records provided (records mined: {n_records}); novelty cannot be assessed within scope",
                      "source_id": None, "year": None, "source_file": None, "excerpt": ""})
    for name, p in t["premises"].items():
        if p["status"] in ("missing", "evidenced"):
            chain.append({"judgment": f"premise {name}={p['status']}", "basis": p["note"],
                          "source_id": None, "year": None,
                          "source_file": (sent_file or {}).get(p["evidence"]),
                          "excerpt": (p["evidence"] or "")[:200]})
    chain.append({"judgment": f"feasibility={t['feasibility']}",
                  "basis": "premise statuses: " + ", ".join(f"{k}={v['status']}" for k, v in t["premises"].items()),
                  "source_id": None, "year": None, "source_file": None, "excerpt": ""})
    chain.append({"judgment": f"EV={t['expected_value']}",
                  "basis": f"significance={t['significance']}, novelty={t['novelty']}, feasibility={t['feasibility']}, cost={t['resource_cost']}, p_success={t['p_success']}, risk_loss={t['risk_loss']}; scenarios recompute to the stated EV",
                  "source_id": None, "year": None, "source_file": None, "excerpt": ""})
    chain.append({"judgment": f"decision={t['decision']}", "basis": "; ".join(t["decision_reasons"]),
                  "source_id": c0["source_id"] if c0 else None, "year": c0["year"] if c0 else None,
                  "source_file": c0["source_file"] if c0 else None,
                  "excerpt": (c0["covering_sentence"][:200] if c0 else "")})
    return chain

def build_all(case_path, out_dir, work_dir, fill_path=None):
    case_path, out_dir, work_dir = Path(case_path), Path(out_dir), Path(work_dir)
    out_dir.mkdir(parents=True, exist_ok=True); work_dir.mkdir(parents=True, exist_ok=True)
    try:
        case = json.loads(case_path.read_text(encoding="utf-8-sig", errors="replace"))
    except Exception as e:
        case = {"case_id": "UNKNOWN", "_case_error": str(e)}
    if not isinstance(case, dict):
        case = {"case_id": "UNKNOWN", "_case_error": "case.json top level is not a JSON object"}
    case_id = case.get("case_id", case.get("id"))
    if case_id in (None, ""):
        case_id = "UNKNOWN"
    texts, files, problems, damaged = load_materials(case_path, [out_dir, work_dir])
    if case.get("_case_error"):
        problems.append(f"case.json unreadable: {case['_case_error']}")
    records = mine_records(texts)
    records = records + mine_case_records(case, records)
    topics = mine_topics(case, texts)
    # overwrite guard: a degraded run (unreadable case or zero topics
    # mined) must never silently destroy a good delivered result
    if case.get("_case_error") or not topics:
        prev = out_dir / "result.json"
        if prev.exists():
            try:
                prev_res = json.loads(prev.read_text(encoding="utf-8"))
            except Exception:
                prev_res = {}
            prev_good = prev_res.get("case_id") not in (None, "", "UNKNOWN") or \
                (prev_res.get("disposition_counts") or {}).get("topics_total", 0) > 0
            if prev_good:
                raise GuardRefusal(
                    f"refusing to overwrite existing good result in {out_dir} "
                    f"(case_id={prev_res.get('case_id')}) with a degraded run "
                    f"(case_error={case.get('_case_error')!r}, topics_mined={len(topics)}); "
                    f"check --case points at the real input directory")
    constraint_sents = []
    for rel, text in texts.items():
        if "constraint" in rel.lower() or "约束" in rel:
            constraint_sents += split_sentences(text)
    # constraint sections inside any file (e.g. a Constraints heading in
    # task.md) count too, even when a constraints file also exists
    for rel, text in texts.items():
        if rel.endswith("case.json"):
            continue
        for part in re.split(r"\n(?=#{1,4}\s)", text):
            head = part.splitlines()[0] if part.splitlines() else ""
            if re.search(r"(constraint|约束|场景|scenario|资源条件|前提条件)", head, re.I):
                constraint_sents += split_sentences(part)
    if not constraint_sents:
        for text in texts.values():
            constraint_sents += [s for s in split_sentences(text)
                                 if cue_hit(s, ["constraint", "约束", "scenario", "场景", "budget", "预算"])]
    constraint_sents = list(dict.fromkeys(constraint_sents))
    # per-premise distinctive vocabulary of every topic's own premise
    # sentences, so a contradiction can be attributed to the topic it
    # is actually about
    premise_vocab = []
    for t in topics:
        tsents = split_sentences(t["body"])
        vocab = {}
        for pname, (tcues, _ok, _bad) in PREMISE_DEFS.items():
            toks = set()
            for ts in tsents:
                if cue_hit(ts, tcues):
                    toks |= token_set(ts) - GENERIC
            vocab[pname] = toks
        premise_vocab.append(vocab)
    drafts = []
    for i, t in enumerate(topics):
        others = {pname: set().union(*[premise_vocab[j][pname] for j in range(len(topics)) if j != i]) if len(topics) > 1 else set()
                  for pname in PREMISE_DEFS}
        drafts.append(draft_topic(t, records, constraint_sents, others))
    fill_file = Path(fill_path) if fill_path else work_dir / "fill.tsv"
    existing = parse_fill(fill_file)
    write_fill(fill_file, topics, drafts, existing)
    fill = parse_fill(fill_file)
    computed = [compute_topic(t["id"], t, d, fill) for t, d in zip(topics, drafts)]
    # budget: parse from constraints, else default = sum of advance costs (no artificial scarcity) capped
    budget = None
    budget_candidates = list(constraint_sents)
    for text in texts.values():
        budget_candidates += [s for s in split_sentences(text) if re.search(r"budget|预算", s, re.I)]
    for s in dict.fromkeys(budget_candidates):
        m = re.search(r"(?:budget|预算)[^\d]{0,20}(\d[\d,]*\.?\d*)", s, re.I)
        if m:
            v = float(m.group(1).replace(",", ""))
            if 1900 <= v <= 2100 and ("年" in s or "year" in s.lower()):
                continue  # a year next to the word budget is not a budget
            budget = v; break
    if budget is None:
        adv = [t for t in computed if t["decision"] == "advance"]
        budget = round(sum(t["resource_cost"] for t in adv), 2) if adv else round(sum(t["resource_cost"] for t in computed), 2)
        budget_note = "no explicit budget in materials; budget set to the summed cost of advance topics (selection not budget-bound)"
    else:
        budget_note = "budget parsed from constraint materials"
    pf = portfolio(computed, budget)
    pf["budget_note"] = budget_note
    conflict_register, gaps = find_conflicts_and_gaps(records)
    conflicts = conflict_register["entries"]
    scope = mine_search_scope(texts)
    counts = {"topics_total": len(computed),
              "advance": sum(1 for t in computed if t["decision"] == "advance"),
              "revise": sum(1 for t in computed if t["decision"] == "revise"),
              "abandon": sum(1 for t in computed if t["decision"] == "abandon")}
    partial_reasons = []
    if not topics:
        partial_reasons.append("no candidate topics found in case or materials")
    if not records:
        partial_reasons.append("no source records mined; novelty cannot_assess for every topic")
    if damaged:
        partial_reasons.append(f"encoding-damaged materials mined tolerantly: {damaged}")
    missing = []
    for t in computed:
        for g in t["sharpening_gaps"]:
            missing.append(f"MISSING {t['id']}.{g}: sharpen from materials in fill.tsv")
        if t["novelty"] is None:
            missing.append(f"MISSING {t['id']}.novelty: no source records to compare against")
        if t["possible_coverage"]:
            missing.append(f"MISSING {t['id']}.coverage_review: possible delta coverage needs agent review (set covers_delta in fill.tsv)")
    status = "partial" if (partial_reasons or problems or missing) else "completed"
    facts = {
        "topic_evaluations": computed, "ranking": pf["ranking"], "portfolio": pf,
        "novelty_assessment": [{"id": t["id"], "novelty": t["novelty"], "status": t["novelty_status"],
                                "delta_type": t["delta_type"], "covered": t["covered"],
                                "delta_grounded": t["delta_grounded"],
                                "transfer_dressed_as_theory": t["transfer_dressed_as_theory"],
                                "closest_prior_work": t["closest_prior_work"],
                                "delta_claims": t.get("delta_claims", []), "mixed_coverage": t.get("mixed_coverage", False),
                                "boundary_vs_closest": t["boundary_vs_closest"]} for t in computed],
        "feasibility_assessment": [{"id": t["id"], "feasibility": t["feasibility"], "premises": t["premises"]} for t in computed],
        "resource_gaps": [{"id": t["id"], "missing_premises": [k for k, v in t["premises"].items() if v["status"] == "missing"],
                           "assumed_premises": [k for k, v in t["premises"].items() if v["status"] == "assumed"],
                           "resource_cost": t["resource_cost"]} for t in computed],
        "risk_registers": [{"id": t["id"], "risks": t["risks"], "risk_loss": t["risk_loss"], "extreme_risk": t["extreme_risk"]} for t in computed],
        "expected_value": [{"id": t["id"], "expected_value": t["expected_value"], "ev_per_cost": t["ev_per_cost"],
                            "p_success": t["p_success"], "scenarios": t["scenarios"]} for t in computed],
        "scenarios": [{"id": t["id"], "scenarios": t["scenarios"]} for t in computed],
        "milestones": [{"id": t["id"], "milestones": t["milestones"]} for t in computed],
        "kill_criteria": [{"id": t["id"], "kill_criteria": t["kill_criteria"]} for t in computed],
        "decision_summary": {"counts": counts, "portfolio": pf,
                             "decisions": [{"id": t["id"], "decision": t["decision"], "reasons": t["decision_reasons"],
                                            "portfolio_status": t["portfolio_status"]} for t in computed]},
        "decision_rationale": [{"id": t["id"], "decision": t["decision"], "reasons": t["decision_reasons"],
                                "expected_value": t["expected_value"], "rank": t.get("rank")} for t in computed],
        "recommendation": {"selected": pf["selected"], "fallback_topic": pf["fallback_topic"],
                           "advance": [t["id"] for t in computed if t["decision"] == "advance"],
                           "revise": [t["id"] for t in computed if t["decision"] == "revise"],
                           "abandon": [t["id"] for t in computed if t["decision"] == "abandon"]},
        "alternatives": {"fallback_topic": pf["fallback_topic"], "ranking": pf["ranking"],
                         "note": "if a selected topic is killed at a gate, fall back in ranking order among advance topics"},
        "research_gaps": gaps, "conflicting_evidence": conflict_register,
        "evidence_matrix": [{"id": r["id"], "title": r["title"], "year": r["year"], "source_file": r["source_file"],
                             "dimensions": r["dimensions"],
                             "dimensions_present": [d for d, v in r["dimensions"].items() if v],
                             "dimensions_missing": [d for d, v in r["dimensions"].items() if not v],
                             "closest_for_topics": [t["id"] for t in computed if t["closest_prior_work"] and t["closest_prior_work"][0]["source_id"] == r["id"]],
                             "verdict": ("closest prior work for " + ", ".join(t["id"] for t in computed if t["closest_prior_work"] and t["closest_prior_work"][0]["source_id"] == r["id"]))
                             if any(t["closest_prior_work"] and t["closest_prior_work"][0]["source_id"] == r["id"] for t in computed)
                             else "background record within scope; not the closest work for any topic",
                             "comparability_note": ("directly comparable on all five dimensions" if all(r["dimensions"].values())
                                                    else "not directly comparable on: " + ", ".join(d for d, v in r["dimensions"].items() if not v) + " (not reported by this record)")}
                            for r in records],
        "comparison": [{"id": t["id"], "closest_prior_work": t["closest_prior_work"],
                        "delta_statement": t["delta_statement"], "delta_type": t["delta_type"],
                        "boundary_vs_closest": t["boundary_vs_closest"]} for t in computed],
        "question_decomposition": [{"id": t["id"], "sharpened_question": t["sharpened_question"],
                                    "gaps": t["sharpening_gaps"]} for t in computed],
        "search_scope": scope,
        "value_case": [{"id": t["id"], "significance": t["significance"], "value_case": t["value_case"]} for t in computed],
        "evidence_chain": [{"id": t["id"], "chain": _evidence_chain(t, len(records),
                           {s: rel for rel, tx in texts.items() for s in split_sentences(tx)})} for t in computed],
        "uncertainties": {"partial_reasons": partial_reasons, "problems": problems,
                          "cannot_assess": [t["id"] for t in computed if t["novelty"] is None],
                          "possible_coverage_unreviewed": [t["id"] for t in computed if t["possible_coverage"]],
                          "scope_statement": scope["statement"]},
        "conclusions": [{"id": t["id"], "decision": t["decision"], "reasons": t["decision_reasons"]} for t in computed],
        "status": status, "case_id": case_id, "problems": problems,
        "sources": files, "disposition_counts": counts,
    }
    result, unfilled, fields = fill_contract(case, facts)
    if unfilled:
        status = "partial"
        facts["status"] = status
        result, unfilled, fields = fill_contract(case, facts)
    for fld in list(unfilled):
        if norm_key(fld) == "unfilled_contract_fields":
            result[fld] = unfilled; unfilled.remove(fld)
    result_out = {**result, "case_id": case_id, "status": status,
                  "unfilled_contract_fields": unfilled, "disposition_counts": counts,
                  "problems": problems, "sources": files}
    report = {"case_id": case_id, "status": status, "topics": computed, "portfolio": pf,
              "records": facts["evidence_matrix"], "conflicts": conflicts, "conflict_register": conflict_register, "gaps": gaps,
              "search_scope": scope, "counts": counts, "missing": missing,
              "partial_reasons": partial_reasons, "problems": problems, "contract_fields": fields}
    (out_dir / "result.json").write_text(json.dumps(result_out, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    (out_dir / "portfolio_report.md").write_text(render_report(report), encoding="utf-8")
    (out_dir / "evidence_matrix.md").write_text(render_evidence(report), encoding="utf-8")
    (out_dir / "milestone_plan.md").write_text(render_milestones(report), encoding="utf-8")
    return report, result_out, missing, fill_file

def render_report(r):
    lines = [f"# Topic portfolio decision — {r['case_id']}", "",
             f"Status: **{r['status']}**. Scope: {r['search_scope']['statement']}", "",
             "| rank | topic | decision | novelty | feasibility | EV | EV/cost | portfolio |",
             "|---|---|---|---|---|---|---|---|"]
    for t in sorted(r["topics"], key=lambda x: x.get("rank", 99)):
        lines.append(f"| {t.get('rank','-')} | {t['id']} {t['title'][:40]} | {t['decision']} | {t['novelty']} | "
                     f"{t['feasibility']} | {t['expected_value']} | {t['ev_per_cost']} | {t['portfolio_status']} |")
    lines += ["", "## Decisions (every topic has exactly one; no pending bucket)"]
    for t in r["topics"]:
        lines.append(f"- **{t['id']} → {t['decision']}**: {'; '.join(t['decision_reasons'])}")
    lines += ["", "## Portfolio", f"Budget {r['portfolio']['budget']} ({r['portfolio']['budget_note']}); "
              f"spent {r['portfolio']['budget_spent']}; selected {r['portfolio']['selected']}; "
              f"fallback {r['portfolio']['fallback_topic']}.", "",
              "## Scenario expected values"]
    for t in r["topics"]:
        sc = "; ".join(f"{s['name']} p={s['probability']} payoff={s['payoff']}" for s in t["scenarios"])
        lines.append(f"- {t['id']}: EV={t['expected_value']} (p_success={t['p_success']}, cost={t['resource_cost']}); {sc}")
    sc = r["search_scope"]
    lines += ["", "## Search scope and screening (re-checkable)"]
    lines.append(f"- databases: {', '.join(sc.get('databases', [])) or 'not stated in materials'}")
    lines.append(f"- queries: {'; '.join(sc.get('queries', [])) or 'not stated in materials'}")
    lines.append(f"- screening: {sc.get('screening', {}) or 'counts not stated in materials'}")
    for c in sc.get("inclusion_criteria", []):
        lines.append(f"- inclusion: {c[:160]}")
    for c in sc.get("exclusion_criteria", []):
        lines.append(f"- exclusion: {c[:160]}")
    reg = r.get("conflict_register", {})
    lines += ["", "## Conflicting evidence register"]
    lines.append(f"- pairs checked: {reg.get('pairs_checked', 0)}; {reg.get('statement', '')}")
    if r["conflicts"]:
        for cf in r["conflicts"]:
            lines.append(f"- {cf['source_a']} vs {cf['source_b']}: {cf['conflict']}; shared terms {', '.join(cf['shared_terms'][:5])}; basis: {cf['resolution_basis']}")
    else:
        lines.append("- no conflicting pair found within the provided records (scope-limited statement, not a claim that the literature agrees)")
    lines += ["", "## Research gaps (within the provided scope)"]
    if r["gaps"]:
        for g in r["gaps"]:
            lines.append(f"- {g['gap'][:180]} [basis: {g.get('basis','')}; source: {g.get('source_id') or 'scope-level'}]")
    else:
        lines.append("- no gap statement could be derived from the provided records")
    lines += ["", "## Uncertainties"]
    for p in r["partial_reasons"] + r["problems"]:
        lines.append(f"- {p}")
    return "\n".join(lines) + "\n"

def render_evidence(r):
    lines = ["# Evidence matrix (provided records only)", "",
             "| id | year | title | task | method | data | evaluation | conclusion |",
             "|---|---|---|---|---|---|---|---|"]
    for rec in r["records"]:
        d = rec["dimensions"]
        cell = lambda x: (x or "—").replace("|", "/")[:80]
        lines.append(f"| {rec['id']} | {rec['year'] or '—'} | {rec['title'][:50]} | {cell(d['task'])} | {cell(d['method'])} | {cell(d['data'])} | {cell(d['evaluation'])} | {cell(d['conclusion'])} |")
    lines += ["", "## Record verdicts (every provided record has a conclusion)"]
    for rec in r["records"]:
        lines.append(f"- {rec['id']} ({rec['year'] or 'year n/a'}): {rec.get('verdict','')}; {rec.get('comparability_note','')}")
    lines += ["", "## Closest prior work per topic (delta containment, year provenance)"]
    for t in r["topics"]:
        for c in t["closest_prior_work"]:
            lines.append(f"- {t['id']} vs {c['source_id']} ({c['year'] or 'year n/a'}, {c['source_file']}): "
                         f"delta_containment={c['delta_containment']}, para={c['para_containment']}; "
                         f"covering sentence: {c['covering_sentence'][:140]}")
    lines += ["", "## Boundary vs closest prior work (dimension by dimension)"]
    for t in r["topics"]:
        for b in t.get("boundary_vs_closest", []):
            lines.append(f"- {t['id']} · {b['dimension']} vs {b['closest_source_id']} ({b['closest_year'] or 'year n/a'}): "
                         f"{b['verdict']}" + (f" (similarity {b['similarity']})" if b["similarity"] is not None else f" ({b['incomparability_reason']})") +
                         f"; topic: {b['topic_statement'][:100] or '—'}; source: {b['source_statement'][:100] or '—'}")
    return "\n".join(lines) + "\n"

def render_milestones(r):
    lines = ["# Milestone gates and kill criteria", ""]
    for t in r["topics"]:
        lines.append(f"## {t['id']} {t['title'][:60]} — decision: {t['decision']}")
        for m in t["milestones"]:
            lines.append(f"- **{m['gate']} {m['name']}**: metric = {m['metric']}; threshold = {m['threshold']}; "
                         f"kill criterion = {m['kill_criterion']} (action: {m['kill_action']})")
    return "\n".join(lines) + "\n"

def verify(out_dir, case_path):
    out_dir = Path(out_dir)
    checks = []
    def chk(name, ok, detail=""):
        checks.append((name, bool(ok), detail))
    try:
        result = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
        report = json.loads((out_dir / "report.json").read_text(encoding="utf-8"))
    except Exception as e:
        print(f"FAIL load artifacts: {e}"); return 1
    chk("case_id present", bool(result.get("case_id")))
    fields = report.get("contract_fields", [])
    chk("all contract fields present", all(f in result for f in fields),
        f"missing={[f for f in fields if f not in result]}")
    unfilled = result.get("unfilled_contract_fields", [])
    chk("unfilled fields are null", all(result.get(f) is None for f in unfilled))
    chk("status honest (unfilled=>partial)", not unfilled or result.get("status") == "partial")
    topics = report.get("topics", [])
    counts = report.get("counts", {})
    chk("disposition conserved", counts.get("advance", 0) + counts.get("revise", 0) + counts.get("abandon", 0) == counts.get("topics_total", -1) == len(topics),
        str(counts))
    chk("every topic has a decision", all(t.get("decision") in ("advance", "revise", "abandon") for t in topics))
    chk("every topic has milestones+kill criteria", all(t.get("milestones") and t.get("kill_criteria") for t in topics))
    chk("every topic has evidence-specific decision reasons",
        all(t.get("decision_reasons") and all(len(str(x)) >= 20 for x in t["decision_reasons"]) for t in topics))
    chk("boundary vs closest work present where records exist",
        all(t.get("boundary_vs_closest") or not t.get("closest_prior_work") for t in topics))
    def _expected_decision(t):
        _missing = sum(1 for v in (t.get("premises") or {}).values() if v.get("status") == "missing")
        _assumed = sum(1 for v in (t.get("premises") or {}).values() if v.get("status") == "assumed")
        if t.get("covered") or t.get("delta_type") == "none_found":
            return "abandon"
        if _missing >= 1:
            return "abandon"
        if t.get("mixed_coverage"):
            return "revise"
        if t.get("extreme_risk") and (t.get("expected_value") or 0) <= 0:
            return "abandon"
        if t.get("sharpening_gaps"):
            return "revise"
        if (t.get("expected_value") or 0) <= 0:
            return "revise"
        if _assumed >= 3:
            return "revise"
        if t.get("novelty") is None or (t.get("novelty") or 0) <= 2:
            return "revise"
        return "advance"
    chk("decisions recompute from evidence fields (rule order)",
        all(_expected_decision(t) == t.get("decision") for t in topics),
        "; ".join(f"{t.get('id')}: {_expected_decision(t)} != {t.get('decision')}" for t in topics if _expected_decision(t) != t.get("decision")))
    chk("per-claim coverage present and mixed topics revised",
        all((t.get("delta_claims") or t.get("delta_type") == "none_found" or not t.get("delta_grounded")
             or not t.get("closest_prior_work"))
            and (not t.get("mixed_coverage") or t.get("decision") == "revise") for t in topics))
    ok_ev = True
    for t in topics:
        sc = t.get("scenarios") or []
        if not sc or t.get("expected_value") is None:
            ok_ev = False; continue
        try:
            ev = round(sum(s["probability"] * s["payoff"] for s in sc), 4)
            ps = sum(s["probability"] for s in sc)
        except Exception:
            ok_ev = False; continue
        if abs(ev - t["expected_value"]) > 0.01 or abs(ps - 1.0) > 0.01:
            ok_ev = False
    chk("EV recomputes and scenario probabilities sum to 1", ok_ev)
    ranked = sorted(topics, key=lambda x: (-(x.get("ev_per_cost") or 0), -(x.get("expected_value") or 0), x.get("id", "")))
    chk("ranking recomputes", [t.get("id") for t in ranked] == report.get("portfolio", {}).get("ranking"))
    by_id = {t.get("id"): t for t in topics}
    chk("selected are advance topics within budget",
        all(by_id.get(sid, {}).get("decision") == "advance" for sid in report.get("portfolio", {}).get("selected", [])) and
        report.get("portfolio", {}).get("budget_spent", 0) <= report.get("portfolio", {}).get("budget", 0) + 1e-9)
    chk("abandoned topics not selected",
        not (set(report.get("portfolio", {}).get("selected", [])) & {t["id"] for t in topics if t["decision"] == "abandon"}))
    # ---- result <-> report cross-checks ----
    # result.json is the delivered contract surface; report.json is the
    # recomputation basis. A hand edit to result.json after build (the
    # replay-drift failure mode: EV edited, ranking appended, selected
    # or counts rewritten) must FAIL here even when report.json is
    # internally consistent. Every expected value below is recomputed
    # from report topics, never copied from result.json.
    try:
        _pf = report.get("portfolio", {}) or {}
        _budget = _pf.get("budget")
        _ids = [t.get("id") for t in topics]
        _id_set = set(_ids)
        _recomp_ev, _recomp_dec = {}, {}
        for _t in topics:
            try:
                _recomp_ev[_t.get("id")] = round(sum(s["probability"] * s["payoff"] for s in _t["scenarios"]), 4)
            except Exception:
                _recomp_ev[_t.get("id")] = _t.get("expected_value")
            _recomp_dec[_t.get("id")] = _t.get("decision")
        _recomp_ranking = [t.get("id") for t in ranked]
        _recomp_selected, _spent = [], 0.0
        for _t in ranked:
            if _t.get("decision") == "advance" and _budget is not None and _spent + (_t.get("resource_cost") or 0) <= _budget:
                _recomp_selected.append(_t.get("id")); _spent += _t.get("resource_cost") or 0
        _recomp_fallback = next((t.get("id") for t in ranked if t.get("decision") == "advance" and t.get("id") not in _recomp_selected), None) or \
            next((t.get("id") for t in ranked if t.get("decision") == "revise"), None)
        _recomp_counts = {"topics_total": len(topics),
                          "advance": sum(1 for t in topics if t.get("decision") == "advance"),
                          "revise": sum(1 for t in topics if t.get("decision") == "revise"),
                          "abandon": sum(1 for t in topics if t.get("decision") == "abandon")}
        def _num_ok(a, b, tol=0.01):
            return isinstance(a, (int, float)) and isinstance(b, (int, float)) and abs(a - b) <= tol
        def _alias_fields(fact):
            names = {norm_key(fact)} | {norm_key(n) for n in ALIASES.get(fact, [])}
            return [(k, v) for k, v in result.items() if norm_key(k) in names]
        def _dicts_with(obj, key, depth=0):
            if depth > 3:
                return
            if isinstance(obj, dict):
                if key in obj:
                    yield obj
                for v in obj.values():
                    yield from _dicts_with(v, key, depth + 1)
            elif isinstance(obj, list):
                for v in obj:
                    yield from _dicts_with(v, key, depth + 1)
        def _coverage_bad(fld, entries):
            fids = [x.get("id") for x in entries]
            if sorted(map(str, fids)) != sorted(map(str, _ids)) or len(set(fids)) != len(fids):
                return f"{fld}: ids {fids} != topics {_ids}"
            return None
        # EV: alias-mapped EV-bearing fields (checked even when emptied)
        # plus any other top-level per-topic list carrying expected_value
        _ev_bad, _ev_fields = [], {}
        for _fact in ("expected_value", "topic_evaluations", "decision_rationale"):
            for _fld, _val in _alias_fields(_fact):
                if isinstance(_val, list):
                    _ev_fields[_fld] = _val
        for _fld, _val in result.items():
            if isinstance(_val, list) and _val and all(isinstance(x, dict) for x in _val) and any("expected_value" in x for x in _val):
                _ev_fields[_fld] = _val
        for _fld, _val in _ev_fields.items():
            if not all(isinstance(x, dict) for x in _val):
                _ev_bad.append(f"{_fld}: not a per-topic list"); continue
            _cb = _coverage_bad(_fld, _val)
            if _cb:
                _ev_bad.append(_cb)
            for x in _val:
                _tid = x.get("id")
                if _tid not in _id_set:
                    continue
                if not _num_ok(x.get("expected_value"), _recomp_ev.get(_tid)):
                    _ev_bad.append(f"{_fld}.{_tid}: EV {x.get('expected_value')} != recomputed {_recomp_ev.get(_tid)}")
                if "ev_per_cost" in x and not _num_ok(x.get("ev_per_cost"), by_id.get(_tid, {}).get("ev_per_cost")):
                    _ev_bad.append(f"{_fld}.{_tid}: ev_per_cost {x.get('ev_per_cost')} != {by_id.get(_tid, {}).get('ev_per_cost')}")
                if "p_success" in x and not _num_ok(x.get("p_success"), by_id.get(_tid, {}).get("p_success")):
                    _ev_bad.append(f"{_fld}.{_tid}: p_success {x.get('p_success')} != {by_id.get(_tid, {}).get('p_success')}")
                if isinstance(x.get("scenarios"), list):
                    _rep_sc = {s.get("name"): s for s in (by_id.get(_tid, {}).get("scenarios") or [])}
                    for s in x["scenarios"]:
                        _rs = _rep_sc.get(s.get("name")) if isinstance(s, dict) else None
                        if _rs is None or not _num_ok(s.get("probability"), _rs.get("probability")) or not _num_ok(s.get("payoff"), _rs.get("payoff")):
                            _ev_bad.append(f"{_fld}.{_tid}: scenario {s.get('name') if isinstance(s, dict) else s} drifted from report")
        chk("result EV matches report recomputation", not _ev_bad, "; ".join(_ev_bad[:4]))
        # ranking: alias field, nested portfolio/alternatives rankings,
        # and any top-level id list (token-filled contract fields)
        _rank_bad, _rank_occs = [], []
        for _fld, _val in _alias_fields("ranking"):
            if isinstance(_val, list):
                _rank_occs.append((_fld, _val))
            elif _val is not None:
                _rank_bad.append(f"{_fld}: not a list")
        for _d in _dicts_with(result, "ranking"):
            _rank_occs.append(("nested.ranking", _d.get("ranking")))
        for _fld, _val in result.items():
            if isinstance(_val, list) and _val and all(isinstance(x, str) for x in _val) and set(_val) & _id_set:
                _rank_occs.append((_fld, _val))
        for _fld, _val in dict.fromkeys((f, tuple(v) if isinstance(v, list) else repr(v)) for f, v in _rank_occs):
            if not isinstance(_val, tuple) or list(_val) != _recomp_ranking:
                _rank_bad.append(f"{_fld}: {_val} != recomputed {_recomp_ranking}")
        chk("result ranking matches report recomputation", not _rank_bad, "; ".join(_rank_bad[:4]))
        # selected portfolio (+ fallback / budget arithmetic where stated)
        _sel_bad = []
        for _d in _dicts_with(result, "selected"):
            if _d.get("selected") != _recomp_selected:
                _sel_bad.append(f"selected {_d.get('selected')} != recomputed {_recomp_selected}")
            if "fallback_topic" in _d and _d.get("fallback_topic") != _recomp_fallback:
                _sel_bad.append(f"fallback {_d.get('fallback_topic')} != recomputed {_recomp_fallback}")
            if "budget_spent" in _d and not _num_ok(_d.get("budget_spent"), round(_spent, 2)):
                _sel_bad.append(f"budget_spent {_d.get('budget_spent')} != recomputed {round(_spent, 2)}")
            if "budget" in _d and not _num_ok(_d.get("budget"), _budget):
                _sel_bad.append(f"budget {_d.get('budget')} != report {_budget}")
        chk("result selected matches report recomputation", not _sel_bad, "; ".join(_sel_bad[:4]))
        # disposition counts (+ per-decision id lists where stated)
        _cnt_bad, _cnt_occs = [], []
        if isinstance(result.get("disposition_counts"), dict):
            _cnt_occs.append(("disposition_counts", result["disposition_counts"]))
        for _fld, _val in _alias_fields("disposition_counts"):
            if isinstance(_val, dict):
                _cnt_occs.append((_fld, _val))
        for _d in _dicts_with(result, "counts"):
            if isinstance(_d.get("counts"), dict) and "topics_total" in _d["counts"]:
                _cnt_occs.append(("nested.counts", _d["counts"]))
        for _fld, _val in {(f, json.dumps(v, sort_keys=True)): v for f, v in _cnt_occs}.items():
            if {k: _val.get(k) for k in _recomp_counts} != _recomp_counts:
                _cnt_bad.append(f"{_fld[0]}: {_val} != recomputed {_recomp_counts}")
        for _d in _dicts_with(result, "advance"):
            for _dec in ("advance", "revise", "abandon"):
                if isinstance(_d.get(_dec), list):
                    _exp = sorted(t.get("id") for t in topics if t.get("decision") == _dec)
                    if sorted(map(str, _d[_dec])) != sorted(map(str, _exp)):
                        _cnt_bad.append(f"{_dec} list {_d[_dec]} != recomputed {_exp}")
        chk("result disposition_counts matches report recomputation", not _cnt_bad, "; ".join(_cnt_bad[:4]))
        # per-topic decisions wherever result states them
        _dec_bad = []
        _dec_lists = [(f, v) for f, v in result.items()
                      if isinstance(v, list) and v and all(isinstance(x, dict) for x in v) and any("decision" in x for x in v)]
        _dec_lists += [("nested.decisions", _d["decisions"]) for _d in _dicts_with(result, "decisions") if isinstance(_d.get("decisions"), list)]
        for _fld, _val in _dec_lists:
            _cb = _coverage_bad(_fld, _val)
            if _cb:
                _dec_bad.append(_cb)
            for x in _val:
                if x.get("id") in _id_set and x.get("decision") != _recomp_dec.get(x.get("id")):
                    _dec_bad.append(f"{_fld}.{x.get('id')}: decision {x.get('decision')} != report {_recomp_dec.get(x.get('id'))}")
        chk("result decisions match report", not _dec_bad, "; ".join(_dec_bad[:4]))
        chk("result case_id matches report", result.get("case_id") == report.get("case_id"),
            f"result={result.get('case_id')} report={report.get('case_id')}")
    except Exception as e:
        chk("result-report cross-checks run", False, f"{type(e).__name__}: {e}")
    chk("markdown artifacts exist", all((out_dir / f).exists() for f in ("portfolio_report.md", "evidence_matrix.md", "milestone_plan.md")))
    fails = 0
    for name, ok, detail in checks:
        print(f"{'PASS' if ok else 'FAIL'} {name}" + (f" [{detail}]" if detail and not ok else ""))
        fails += 0 if ok else 1
    print("SELF_CHECK: " + ("PASS" if fails == 0 else "FAIL"))
    return 0 if fails == 0 else 1

def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["auto", "init", "build", "run", "verify"])
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--out-dir", default="/app/output")
    ap.add_argument("--work-dir", default="/app/work")
    ap.add_argument("--fill", default=None)
    a = ap.parse_args(argv)
    if a.mode == "verify":
        return verify(a.out_dir, a.case)
    try:
        report, result, missing, fill_file = build_all(a.case, a.out_dir, a.work_dir, a.fill)
    except GuardRefusal as e:
        print(f"REFUSED: {e}", file=sys.stderr)
        return 2
    print(f"{a.mode}: case_id={report['case_id']} records={len(report['records'])} topics={len(report['topics'])} "
          f"advance={report['counts']['advance']} revise={report['counts']['revise']} abandon={report['counts']['abandon']} "
          f"status={report['status']} unfilled={result['unfilled_contract_fields']} problems={len(report['problems'])}")
    for t in sorted(report["topics"], key=lambda x: x.get("rank", 99)):
        print(f"{t['id']}: rank={t.get('rank')} decision={t['decision']} EV={t['expected_value']} "
              f"novelty={t['novelty']} feasibility={t['feasibility']} portfolio={t['portfolio_status']}")
    for m in missing:
        print(m)
    print(f"fill file (agent edits only this): {fill_file}")
    verify(a.out_dir, a.case)
    # artifacts are written: exit 0 (the SELF_CHECK line above carries
    # the gate verdict; `verify` mode is the nonzero-exit gate)
    return 0

if __name__ == "__main__":
    sys.exit(main())
