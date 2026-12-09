#!/usr/bin/env python3
"""Atom extraction for slot-smith paper writing.

Turns research materials into typed evidence atoms. Every atom carries a
verbatim quote, a source location, and a concluded verdict (used /
excluded-with-reason / conflict). Numbers go into a single value registry
so the manuscript can only ever print registry values. Stdlib only.
"""
import csv
import io
import json
import os
import re
import zipfile
import zlib

# ---------------------------------------------------------------- utilities

MOJIBAKE_CHARS = set("ÃÂâæçèéêëìíîïðñòóôõö×øùúûüýþÿ�")
MOJIBAKE_SEQ = ["Ã¦", "Ã§", "â€", "æœ", "çš", "åŒ", "ï¼", "ã€"]


def mojibake_score(text):
    """Fraction of characters that look like UTF-8-decoded-as-Latin1 damage."""
    if not text:
        return 0.0
    bad = sum(1 for ch in text if ch in MOJIBAKE_CHARS)
    bad += 3 * sum(text.count(s) for s in MOJIBAKE_SEQ)
    return bad / max(len(text), 1)


def is_damaged(text):
    return mojibake_score(text) > 0.02 or text.count("�") >= 3


def split_sentences(text):
    """Split prose into sentences; decimal points never split (62.4 stays
    one token), which is the single most damaging split error for
    numeric manuscripts."""
    text = re.sub(r"\s+", " ", text.replace("\r", "\n"))
    text = re.sub(r"(\d)\.(\d)", r"\1<dot>\2", text)
    # abbreviation periods never end a sentence (et al., e.g., Fig., No.)
    text = re.sub(r"\b(et al|e\.g|i\.e|Fig|No|Dr|vs|approx)\.", r"\1<dot>", text)
    parts = re.split(r"(?<=[。！？.!?；;])\s*", text)
    out = []
    for p in parts:
        p = p.replace("<dot>", ".").strip(" \t\n-*>#")
        if len(p) >= 4:
            out.append(p)
    return out


def fmt_value(v):
    if v is None:
        return ""
    if isinstance(v, float):
        if v == int(v) and abs(v) < 1e15:
            return str(int(v))
        s = ("%.4f" % v).rstrip("0").rstrip(".")
        return s
    return str(v)


def canon_section(name):
    """Canonical section key. One function used for requirements AND
    headings so a Chinese heading can never silently miss its gate."""
    n = re.sub(r"[\s\d\.、:：#\*]+", "", (name or "").strip().lower())
    table = [
        ("abstract", ["abstract", "摘要"]),
        ("introduction", ["introduction", "引言", "绪论", "背景", "前言"]),
        ("methods", ["methods", "method", "方法", "研究方法", "材料与方法", "资料与方法", "对象与方法"]),
        ("results", ["results", "result", "结果", "研究结果"]),
        ("discussion", ["discussion", "讨论"]),
        ("conclusion", ["conclusion", "conclusions", "结论", "结语", "小结"]),
        ("references", ["references", "reference", "参考文献", "文献"]),
        ("data_availability", ["dataavailability", "数据可得性", "数据可用性", "数据共享"]),
        ("funding", ["funding", "基金", "基金信息", "资助"]),
        ("ethics", ["ethics", "伦理", "伦理声明"]),
        ("conflicts", ["conflict", "利益冲突", "竞争性利益"]),
        ("acknowledgements", ["acknowledgement", "acknowledgment", "致谢"]),
        ("keywords", ["keyword", "关键词", "关键字"]),
        ("title", ["title", "标题", "题目"]),
    ]
    for key, aliases in table:
        for a in aliases:
            if a in n:
                return key
    return n or "other"


SECTION_ORDER = ["title", "abstract", "keywords", "introduction", "methods",
                 "results", "discussion", "conclusion", "data_availability",
                 "funding", "ethics", "conflicts", "acknowledgements",
                 "references"]
SECTION_LABEL = {
    "zh": {"title": "标题", "abstract": "摘要", "keywords": "关键词",
           "introduction": "引言", "methods": "方法", "results": "结果",
           "discussion": "讨论", "conclusion": "结论",
           "data_availability": "数据可得性声明", "funding": "基金信息",
           "ethics": "伦理声明", "conflicts": "利益冲突声明",
           "acknowledgements": "致谢", "references": "参考文献"},
    "en": {"title": "Title", "abstract": "Abstract", "keywords": "Keywords",
           "introduction": "Introduction", "methods": "Methods",
           "results": "Results", "discussion": "Discussion",
           "conclusion": "Conclusion",
           "data_availability": "Data availability", "funding": "Funding",
           "ethics": "Ethics statement",
           "conflicts": "Conflicts of interest",
           "acknowledgements": "Acknowledgements",
           "references": "References"},
}

# ---------------------------------------------------------------- file reading

def read_pdf_text(path):
    try:
        data = open(path, "rb").read()
    except OSError:
        return ""
    out = []
    for m in re.finditer(rb"stream\r?\n(.*?)endstream", data, re.S):
        raw = m.group(1)
        try:
            dec = zlib.decompress(raw)
        except Exception:
            dec = raw
        for t in re.findall(rb"\((?:[^()\\]|\\.)*\)\s*Tj", dec):
            s = t[1:t.rindex(b")")]
            s = s.replace(b"\\(", b"(").replace(b"\\)", b")").replace(b"\\\\", b"\\")
            out.append(s.decode("utf-8", "replace"))
        for arr in re.findall(rb"\[(.*?)\]\s*TJ", dec, re.S):
            parts = re.findall(rb"\((?:[^()\\]|\\.)*\)", arr)
            line = ""
            for p in parts:
                s = p[1:-1].replace(b"\\(", b"(").replace(b"\\)", b")")
                line += s.decode("utf-8", "replace")
            if line:
                out.append(line)
    return "\n".join(out)


def read_docx_text(path):
    try:
        z = zipfile.ZipFile(path)
        xml = z.read("word/document.xml").decode("utf-8", "replace")
    except Exception:
        return ""
    xml = re.sub(r"</w:p>", "\n", xml)
    return re.sub(r"<[^>]+>", "", xml)


def read_material(path):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".pdf":
        return read_pdf_text(path), "pdf"
    if ext == ".docx":
        return read_docx_text(path), "docx"
    if ext in (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg"):
        return "", "image"
    try:
        raw = open(path, "rb").read()
    except OSError:
        return "", "unreadable"
    try:
        return raw.decode("utf-8"), "text"
    except UnicodeDecodeError:
        return raw.decode("utf-8", "replace"), "text-damaged-bytes"


# ---------------------------------------------------------------- quantities

P_RE = re.compile(r"(?<![A-Za-z])p\s*[=<为]\s*(0?\.\d+)", re.I)
N_RE = re.compile(r"(?<![A-Za-z])n\s*=\s*(\d+)", re.I)
PCT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*%")
MEANSD_RE = re.compile(r"(\d+(?:\.\d+)?)\s*±\s*(\d+(?:\.\d+)?)")
CI_RE = re.compile(r"95\s*%\s*CI[：:\s]*\(?\s*(\d+(?:\.\d+)?)\s*[-~至,，]\s*(\d+(?:\.\d+)?)", re.I)
UNIT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(mg/L|mmHg|°C|kg/cm|kg|cm|mm|mL|g/L|U/L|mmol/L|次|例|人|天|周|个月|月|年|分钟|小时|岁)")
COUNT_RE = re.compile(r"(?:共|纳入|样本量为?|样本为|total of|enrolled)\s*(\d+)\s*(例|人|名|patients|participants)?")

GROUP_CUES = [("treatment", ["干预组", "治疗组", "实验组", "观察组", "treatment", "intervention"]),
              ("control", ["对照组", "常规组", "control", "placebo"]),
              ("baseline", ["基线", "干预前", "baseline", "before"]),
              ("followup", ["干预后", "随访后", "follow-up", "after"])]


def group_of(text):
    low = text.lower()
    for g, cues in GROUP_CUES:
        if any(c in low for c in cues):
            return g
    return ""


def group_before(text, pos):
    """Group governing a number at pos: the last group cue before it.
    A combined sentence ('干预组…62.4%，对照组为48.1%') attributes each
    number to its own group; whole-sentence attribution would register
    the control value as a treatment conflict."""
    seg = text[:pos]
    low = seg.lower()
    best, best_pos = "", -1
    for g, cues in GROUP_CUES:
        for c in cues:
            p = low.rfind(c.lower())
            if p > best_pos:
                best, best_pos = g, p
    return best or group_of(text)


def clause_label(sent, pos):
    """Outcome label for a number at pos, from its own clause: group cues
    and trailing 为/是 stripped, so a draft sentence ('干预组住院率为8.2%')
    and a results table (column 住院率) register the same quantity.
    Returns '' when the clause carries no label of its own (the caller
    inherits the sentence's running label, e.g. '对照组为48.1%')."""
    seg = sent[:pos]
    parts = [p for p in re.split(r"[，。；：、,;:（）()]", seg) if p.strip()]
    clause = parts[-1] if parts else seg
    lab = clause
    for _g, cues in GROUP_CUES:
        for c in cues:
            lab = lab.replace(c, "")
    lab = re.sub(r"[\d.%\s]", "", lab)
    if re.search(r"[\u4e00-\u9fff]", lab):
        m = re.search(r"[\u4e00-\u9fff]{2,}$", lab.strip("为是达约的"))
        if not m:
            return ""
        lab = m.group(0)
        # relational tails are not part of the outcome label:
        # '血压达标率的改善相关（62.4% vs …' labels 血压达标率, and a bare
        # '高于' clause carries no label of its own
        for suf in ("的改善相关", "改善相关", "的改善", "高于", "低于", "的比较"):
            if lab.endswith(suf):
                lab = lab[:-len(suf)]
        lab = re.sub(r"^(本研究显示|本研究表明|研究显示|干预与|干预|显示|表明|与)+", "", lab)
        lab = lab.strip("为是达约的")
        return lab[-8:] if len(lab) >= 2 else ""
    words = re.findall(r"[A-Za-z]{2,}", clause)
    words = [w for w in words if w.lower() not in
             ("treatment", "control", "intervention", "placebo", "group", "the", "was", "were", "vs", "versus")]
    return " ".join(words[-3:]) if words else ""


DRAFT_NAME_CUES = ["manuscript", "draft", "稿件", "草稿", "成稿"]
IMRAD_KEYS = ("abstract", "introduction", "methods", "results", "discussion",
              "conclusion", "references")


def is_draft_file(rel, text):
    """An existing manuscript/draft supplied in /input (the 'complete the
    draft' layout): named like a draft, or carrying IMRaD section
    structure. Its outcome claims are draft claims until a material
    source supports them."""
    stem = os.path.splitext(os.path.basename(rel))[0].lower()
    if any(c in stem for c in DRAFT_NAME_CUES):
        return True
    heads = set()
    for line in text.splitlines():
        m = re.match(r"^#{1,3}\s+(.+)$", line.strip())
        if m:
            k = canon_section(m.group(1))
            if k in IMRAD_KEYS:
                heads.add(k)
    return len(heads) >= 3


def quantity_material_supported(q, draft_files):
    return any(s.get("source") not in draft_files for s in q.get("sources", []))


def quantity_draft_only(q, draft_files):
    srcs = [s.get("source") for s in q.get("sources", [])]
    srcs += [c.get("source") for c in q.get("conflict_values", [])]
    return bool(srcs) and all(s in draft_files for s in srcs)


def label_keywords(sentence, upto=None):
    """Content keywords from the clause before a number, for occurrence checks."""
    seg = sentence[:upto] if upto else sentence
    seg = re.sub(r"[，。；：、,.();:（）()\[\]《》\"'“”]", " ", seg)
    words = []
    for w in seg.split():
        w = w.strip()
        if len(w) >= 2 and not re.fullmatch(r"[\d.]+", w):
            words.append(w[-12:])
    # CJK runs: take 2-4 char chunks around meaningful nouns
    cjk = re.findall(r"[\u4e00-\u9fff]{2,}", seg)
    for c in cjk:
        words.append(c[-6:])
    seen, out = set(), []
    for w in words:
        if w not in seen:
            seen.add(w)
            out.append(w)
    return out[-6:]


class Registry:
    def __init__(self):
        self.quantities = []   # dicts
        self.by_key = {}
        self.draft_files = set()

    def add(self, label, value, unit, source, sentence, kind="value", keywords=None, group=""):
        key = (label, unit, group)
        q = self.by_key.get(key)
        if q is None:
            q = {"id": "Q%d" % (len(self.quantities) + 1), "label": label,
                 "value": value, "unit": unit, "kind": kind, "group": group,
                 "keywords": keywords or [label], "sources": [],
                 "conflict_values": [], "verdict": "used"}
            self.quantities.append(q)
            self.by_key[key] = q
        if abs(float(q["value"]) - float(value)) > 1e-9:
            # Material values outrank draft values: file order must not let
            # an existing draft's number become the registry primary while
            # the material value is demoted to a conflict alternate.
            existing_all_draft = bool(q["sources"]) and all(
                s["source"] in self.draft_files for s in q["sources"]) and not any(
                c["source"] not in self.draft_files for c in q["conflict_values"])
            if existing_all_draft and source not in self.draft_files:
                draft_src = q["sources"][0]
                if not any(abs(float(c["value"]) - float(q["value"])) < 1e-9 for c in q["conflict_values"]):
                    q["conflict_values"].append({"value": q["value"], "source": draft_src["source"],
                                                 "sentence": draft_src["sentence"]})
                q["value"] = value
                q["sources"] = [{"source": source, "sentence": sentence}]
            elif not any(abs(float(c["value"]) - float(value)) < 1e-9 for c in q["conflict_values"]):
                q["conflict_values"].append({"value": value, "source": source, "sentence": sentence})
            q["verdict"] = "conflict"
        else:
            q["sources"].append({"source": source, "sentence": sentence})
        return q

    def derived_pairs(self):
        """Relative change between treatment/control (or after/before) pairs."""
        derived = []
        pairs = [("treatment", "control"), ("followup", "baseline")]
        for a, b in pairs:
            for q in self.quantities:
                if q["group"] != a or q["unit"] != "%":
                    continue
                for r in self.quantities:
                    if r["group"] == b and r["unit"] == "%" and r["label"] == q["label"]:
                        if float(r["value"]) != 0:
                            val = (float(q["value"]) - float(r["value"])) / float(r["value"]) * 100.0
                            derived.append({
                                "id": "D%d" % (len(derived) + 1),
                                "label": q["label"] + " relative change",
                                "value": round(val, 2), "unit": "%",
                                "formula": "(%s - %s) / %s * 100" % (q["id"], r["id"], r["id"]),
                                "inputs": [q["id"], r["id"]],
                                "recomputed": round(val, 4),
                                "verdict": "used"})
        return derived

    def value_set(self):
        s = set()
        for q in self.quantities:
            s.add(round(float(q["value"]), 4))
            for c in q["conflict_values"]:
                s.add(round(float(c["value"]), 4))
        return s


DERIVED_CLAIM_CUES = ["相对变化", "变化率", "相对改变", "relative change"]


def extract_quantities_from_sentence(sent, source, reg, atoms):
    found = []
    for m in MEANSD_RE.finditer(sent):
        kw = label_keywords(sent, m.start())
        lab = clause_label(sent, m.start()) or (kw[-1] if kw else "mean")
        q = reg.add(lab, float(m.group(1)), "", source, sent,
                    kind="mean", keywords=kw, group=group_before(sent, m.start()))
        reg.add(lab + " SD", float(m.group(2)), "", source, sent,
                kind="sd", keywords=kw, group=group_before(sent, m.start()))
        found.append(q["id"])
    for m in CI_RE.finditer(sent):
        kw = label_keywords(sent, m.start())
        reg.add((kw[-1] if kw else "CI") + " CI low", float(m.group(1)), "", source, sent, kind="ci", keywords=kw)
        reg.add((kw[-1] if kw else "CI") + " CI high", float(m.group(2)), "", source, sent, kind="ci", keywords=kw)
    for m in P_RE.finditer(sent):
        kw = label_keywords(sent, m.start())
        # distinct comparisons get distinct p quantities; collapsing them
        # under one key would misreport the second p-value as a conflict
        ctx = kw[-1] if kw else ""
        q = reg.add("p-value " + ctx, float(m.group(1)), "", source, sent, kind="p",
                    keywords=kw or ["p"], group="")
        found.append(q["id"])
    for m in N_RE.finditer(sent):
        q = reg.add("sample size", float(m.group(1)), "", source, sent, kind="n",
                    keywords=["样本量", "sample", "n ="], group="")
        found.append(q["id"])
    for m in COUNT_RE.finditer(sent):
        q = reg.add("sample size", float(m.group(1)), "", source, sent, kind="n",
                    keywords=["样本量", "sample", "纳入", "共"], group="")
        found.append(q["id"])
    last_label = ""
    vs_m = re.search(r"\bvs\.?\b", sent.lower())
    for m in PCT_RE.finditer(sent):
        if sent[max(0, m.start() - 4):m.start()].strip().endswith("95"):
            continue
        kw = label_keywords(sent, m.start())
        own = clause_label(sent, m.start())
        label = own or last_label or (kw[-1] if kw else "percentage")
        if own:
            last_label = own
        # A reported relative change is a derived claim, not a raw
        # quantity: it is verified against recomputation, never printed
        # as a primary value.
        kind = "derived_claim" if any(c in label.lower() for c in DERIVED_CLAIM_CUES) else "pct"
        grp = group_before(sent, m.start())
        if not grp and vs_m:
            # '62.4% vs 48.1%' with no explicit group cue: first value is
            # the treatment arm, second the control arm
            grp = "treatment" if m.start() < vs_m.start() else "control"
        q = reg.add(label, float(m.group(1)), "%", source, sent, kind=kind,
                    keywords=kw, group=grp)
        found.append(q["id"])
    last_label = ""
    for m in UNIT_RE.finditer(sent):
        if m.group(2) in ("例", "人") and any(k in sent for k in ("纳入", "样本", "共")):
            continue  # already captured as sample size
        kw = label_keywords(sent, m.start())
        own = clause_label(sent, m.start())
        label = own or last_label or (kw[-1] if kw else m.group(2))
        if own:
            last_label = own
        q = reg.add(label, float(m.group(1)), m.group(2), source, sent, kind="unit",
                    keywords=kw, group=group_before(sent, m.start()))
        found.append(q["id"])
    return found


def extract_csv_quantities(text, source, reg):
    rows = list(csv.reader(io.StringIO(text)))
    if len(rows) < 2:
        return []
    header = [c.strip() for c in rows[0]]
    ids = []
    for r in rows[1:]:
        if not r:
            continue
        rowlabel = r[0].strip()
        pm0 = P_RE.search(rowlabel)
        if pm0:
            ctx = rowlabel[:pm0.start()].strip(" ,，") or "comparison"
            q = reg.add("p-value " + ctx, float(pm0.group(1)), "", source, rowlabel, kind="p",
                        keywords=[rowlabel], group="")
            ids.append(q["id"])
        for j, cell in enumerate(r[1:], start=1):
            cell = cell.strip()
            col = header[j] if j < len(header) else "col%d" % j
            sent = "%s %s %s" % (rowlabel, col, cell)
            pm = P_RE.search(cell)
            if pm:
                q = reg.add("p-value " + col, float(pm.group(1)), "", source, sent, kind="p",
                            keywords=[rowlabel, col], group="")
                ids.append(q["id"])
                continue
            nm = re.search(r"(\d+(?:\.\d+)?)\s*(%|mg/L|mmHg|°C|kg|cm|mm|mL|g/L|次|例|人|天|周|月|年|岁)?", cell)
            if nm:
                unit = nm.group(2) or ("%" if "%" in col else "")
                q = reg.add(col, float(nm.group(1)), unit, source, sent,
                            kind="pct" if unit == "%" else "value",
                            keywords=[rowlabel, col], group=group_of(rowlabel))
                ids.append(q["id"])
    return ids


# ---------------------------------------------------------------- references

SURNAMES_ZH = set("王李张刘陈杨黄赵吴周徐孙胡朱高林何郭马罗梁宋郑谢韩唐冯于董萧程曹袁邓许傅沈曾彭吕苏卢蒋蔡贾丁魏薛叶阎余潘杜戴夏钟汪田任姜范方石姚谭廖邹熊金陆郝孔白崔康毛邱秦江史顾侯邵孟龙万段雷钱汤尹黎易常武莫贺赖龚文")


def parse_bibtex(text):
    refs = []
    for m in re.finditer(r"@(\w+)\s*\{\s*([^,]+),(.*?)\n\}", text, re.S):
        key = m.group(2).strip()
        body = m.group(3)
        fields = {}
        for fm in re.finditer(r"(\w+)\s*=\s*\{([^{}]*)\}", body):
            fields[fm.group(1).lower()] = fm.group(2).strip()
        for fm in re.finditer(r'(\w+)\s*=\s*"([^"]*)"', body):
            fields.setdefault(fm.group(1).lower(), fm.group(2).strip())
        refs.append({"key": key, "authors": fields.get("author", ""),
                     "year": fields.get("year", ""), "title": fields.get("title", ""),
                     "venue": fields.get("journal", fields.get("booktitle", "")),
                     "doi": fields.get("doi", ""), "note": fields.get("note", ""),
                     "source": "bibtex"})
    return refs


def parse_ref_lines(text, source):
    refs = []
    for line in text.splitlines():
        line = line.strip(" -*")
        # the tail cap must admit full entries with venue + DOI; the
        # short-author + guard-word checks below are what keep in-text
        # citation sentences from being parsed as reference entries
        m = re.match(r"^(?:\[\d+\]\s*)?(.{2,60}?)[（(](\d{4})[)）][.。]?\s*(.{4,300})$", line)
        # a reference-list entry has a short author segment; an in-text
        # citation sentence ("既往研究显示…，陈等（2021）报告…") must never
        # be parsed as a reference entry
        if m and len(m.group(1)) <= 24 and not re.search(
                r"本研究|于\s*$|显示|报告|发现|表明|指出|认为|既往", m.group(1)):
            authors = m.group(1).strip(" ,，")
            rest = m.group(3)
            title = re.split(r"[.。]", rest)[0].strip()
            venue = ""
            vm = re.search(r"[.。]\s*([^,，.。]{2,40})", rest)
            if vm:
                venue = vm.group(1).strip()
            dm = re.search(r"10\.\d{4,}/\S+", line)
            refs.append({"key": "", "authors": authors, "year": m.group(2),
                         "title": title, "venue": venue,
                         "doi": dm.group(0).rstrip(".") if dm else "",
                         "note": "", "source": source})
    return refs


def surname_of(ref):
    a = (ref.get("authors") or "").strip()
    if not a:
        return ""
    first = re.split(r"[,，、;；]| and |&", a)[0].strip()
    if re.search(r"[\u4e00-\u9fff]", first):
        return first[0]
    parts = first.split()
    return parts[0] if parts else ""


def ref_key(ref, idx):
    if ref.get("key"):
        return ref["key"]
    sn = surname_of(ref)
    base = re.sub(r"[^A-Za-z0-9]", "", sn) or "ref"
    if re.search(r"[\u4e00-\u9fff]", sn):
        base = "ref%d" % (idx + 1)
    return "%s%s" % (base.lower(), ref.get("year", ""))


# ---------------------------------------------------------------- citations

POS_CUES = ["显著提高", "显著降低", "显著改善", "显著增加", "显著减少", "有效", "improved significantly",
            "significantly", "reduced", "increased", "effective", "benefit"]
NULL_CUES = ["无显著差异", "未见显著差异", "差异无统计学意义", "无统计学意义", "no significant",
             "not significant", "no difference", "null"]


def polarity_of(text):
    low = text.lower()
    if any(c in low for c in NULL_CUES):
        return "null"
    # an explicit significance claim is a positive claim even when the
    # sentence also carries p >= 0.05 — that combination is exactly the
    # contradiction shape the audit must catch
    if any(c in low for c in POS_CUES):
        return "positive"
    pm = P_RE.search(text)
    if pm and float(pm.group(1)) >= 0.05:
        return "null"
    if pm and float(pm.group(1)) < 0.05:
        return "positive"
    return "neutral"


def find_citations(text, refs):
    """Resolve citations in text against refs. Returns list of dicts with
    span, raw, ref_key or None, style. Chinese author-year parsing is
    surname-anchored: a bare surname needs 等/et al. or a ref-list surname
    match, and year prose like 于（2023）年 is never a citation."""
    surnames = {}
    for i, r in enumerate(refs):
        sn = surname_of(r)
        if sn:
            surnames.setdefault((sn.lower(), str(r.get("year", ""))), ref_key(r, i))
    found = []
    # bracket keys [key] / [@key]
    for m in re.finditer(r"\[@?([A-Za-z][A-Za-z0-9_:\-]*\d{4}[A-Za-z]?)\]", text):
        k = m.group(1)
        hit = next((ref_key(r, i) for i, r in enumerate(refs) if ref_key(r, i) == k), None)
        found.append({"span": m.span(), "raw": m.group(0), "ref": hit, "style": "bracket"})
    # numbered [n]
    for m in re.finditer(r"\[(\d{1,3})\]", text):
        n = int(m.group(1))
        hit = ref_key(refs[n - 1], n - 1) if 1 <= n <= len(refs) else None
        found.append({"span": m.span(), "raw": m.group(0), "ref": hit, "style": "numbered"})
    # English author-year: Surname et al. (2021) / (Surname, 2021) / Surname and Surname (2021)
    for m in re.finditer(r"\b([A-Z][a-zA-Z\-]+)(?:\s+et al\.?|\s+and\s+[A-Z][a-zA-Z\-]+)?\s*[（(](\d{4})[)）]", text):
        hit = surnames.get((m.group(1).lower(), m.group(2)))
        found.append({"span": m.span(), "raw": m.group(0), "ref": hit, "style": "author-year"})
    for m in re.finditer(r"[（(]([A-Z][a-zA-Z\-]+)(?:\s+et al\.?)?\s*[,，]\s*(\d{4})[)）]", text):
        hit = surnames.get((m.group(1).lower(), m.group(2)))
        found.append({"span": m.span(), "raw": m.group(0), "ref": hit, "style": "author-year"})
    # Chinese author-year: 陈等（2021）/ 陈建国等（2021）/ （陈等，2021）
    for m in re.finditer(r"([\u4e00-\u9fff]{1,3})等\s*[（(](\d{4})[)）]", text):
        sn = m.group(1)[0]
        hit = surnames.get((sn, m.group(2)))
        found.append({"span": m.span(), "raw": m.group(0), "ref": hit, "style": "author-year-zh"})
    for m in re.finditer(r"[（(]([\u4e00-\u9fff]{1,3})等\s*[,，]\s*(\d{4})[)）]", text):
        sn = m.group(1)[0]
        hit = surnames.get((sn, m.group(2)))
        found.append({"span": m.span(), "raw": m.group(0), "ref": hit, "style": "author-year-zh"})
    # Latin surname with Chinese 等: Wang等（2020）/ （Wang等，2020）
    for m in re.finditer(r"\b([A-Z][a-zA-Z\-]+)等\s*[（(](\d{4})[)）]", text):
        hit = surnames.get((m.group(1).lower(), m.group(2)))
        found.append({"span": m.span(), "raw": m.group(0), "ref": hit, "style": "author-year-zh"})
    for m in re.finditer(r"[（(]([A-Z][a-zA-Z\-]+)等\s*[,，]\s*(\d{4})[)）]", text):
        hit = surnames.get((m.group(1).lower(), m.group(2)))
        found.append({"span": m.span(), "raw": m.group(0), "ref": hit, "style": "author-year-zh"})
    # Chinese bare surname（YYYY）only when surname+year is in the ref list
    # and the preceding char is not a prose cue like 于/在/自 (year prose).
    for m in re.finditer(r"([\u4e00-\u9fff])[（(](\d{4})[)）]", text):
        sn = m.group(1)
        prev = text[m.start() - 1] if m.start() > 0 else ""
        if prev in "于在自从到":
            continue
        if any(f["span"][0] <= m.start() < f["span"][1] for f in found):
            continue
        hit = surnames.get((sn, m.group(2)))
        if hit:
            found.append({"span": m.span(), "raw": m.group(0), "ref": hit, "style": "author-year-zh"})
    # de-overlap: keep longest span at each start
    found.sort(key=lambda f: (f["span"][0], -(f["span"][1] - f["span"][0])))
    out, used_end = [], -1
    for f in found:
        if f["span"][0] >= used_end:
            out.append(f)
            used_end = f["span"][1]
    return out


# ---------------------------------------------------------------- design

DESIGN_CUES = [
    ("rct", ["随机对照", "randomized controlled", "randomised", "rct", "随机分组"]),
    ("experimental", ["实验研究", "干预实验", "experiment"]),
    ("cohort", ["队列研究", "cohort", "前瞻性", "回顾性"]),
    ("cross_sectional", ["横断面", "cross-sectional", "cross sectional"]),
    ("case_control", ["病例对照", "case-control", "case control"]),
    ("observational", ["观察性", "observational", "随访研究", "调查研究", "survey"]),
    ("qualitative", ["访谈", "质性", "qualitative", "interview"]),
    ("review", ["综述", "meta分析", "meta-analysis", "系统评价"]),
]


def detect_design(text):
    low = text.lower()
    scores = {}
    for name, cues in DESIGN_CUES:
        s = sum(low.count(c) for c in cues)
        if s:
            scores[name] = s
    explicit = re.search(r"(研究设计|design)[：:\s]*(.{0,30})", text)
    chosen = None
    if explicit:
        seg = explicit.group(2).lower()
        for name, cues in DESIGN_CUES:
            if any(c in seg for c in cues):
                chosen = name
                break
    if not chosen and scores:
        chosen = max(scores.items(), key=lambda kv: kv[1])[0]
    if not chosen:
        chosen = "observational"
    causal = chosen in ("rct", "experimental") and not any(
        k in scores for k in ("cohort", "cross_sectional", "case_control", "observational"))
    return {"type": chosen, "causal_claims_allowed": causal,
            "cue_scores": scores, "explicit": bool(explicit)}


# ---------------------------------------------------------------- declarations

DECL_PATTERNS = {
    "ethics": [r"伦理.{0,20}(批准|批号|审查通过|委员会)", r"ethics.{0,30}(approved|approval|committee)", r"IRB.{0,20}(approved|approval)"],
    "funding": [r"(基金|资助|grant).{0,30}(号|No\.|number|\d{4,})", r"funded by", r" supported by .{0,40}grant"],
    "conflicts": [r"利益冲突.{0,20}(无|声明|不存在)", r"(无|不存在).{0,6}利益冲突", r"声明.{0,10}利益冲突", r"no (conflicts?|competing interests?)", r"declare.{0,20}no conflict"],
    "data_availability": [r"数据.{0,20}(可获取|可得|共享|公开|申请)", r"data.{0,30}(available|availability|repository|request)"],
}
DECL_WEAK = {
    "ethics": ["伦理", "ethics"], "funding": ["基金", "资助", "funding"],
    "conflicts": ["利益冲突", "conflict"], "data_availability": ["数据", "data"],
}


def extract_declarations(sentences):
    decls = {}
    for kind, pats in DECL_PATTERNS.items():
        hit = None
        for s in sentences:
            if any(re.search(p, s, re.I) for p in pats):
                hit = s
                break
        weak = None
        if not hit:
            for s in sentences:
                if any(c in s.lower() for c in DECL_WEAK[kind]):
                    weak = s
                    break
        decls[kind] = {"provided": bool(hit), "text": hit or "",
                       "weak_candidate": weak or ""}
    return decls


# ---------------------------------------------------------------- main extract

CAPTION_RE = re.compile(r"^(图|表|Figure|Table|Fig\.)\s*(\d+)\s*[.。:：、]?\s*(.*)$")
RQ_CUES = ["研究问题", "旨在", "目的是", "目的在于", "research question", "aim", "objective", "探讨", "评估"]
METHOD_CUES = ["纳入", "排除", "随机", "随访", "测量", "问卷", "样本", "方法", "招募", "干预措施",
               "participants", "recruited", "measured", "follow-up", "inclusion", "exclusion", "procedure"]
LIMIT_CUES = ["局限", "不足之处", "limitation", "混杂", "confound", "单中心", "single-center", "外推"]


def extract_all(input_dir, task_text, case):
    """Returns atoms bundle: registry, derived, refs, atoms, design,
    declarations, figures, required sections, materials index, language."""
    reg = Registry()
    atoms = []
    refs = []
    materials = []
    all_sentences = []   # (sentence, source)
    figures = []
    aid = [0]

    def add_atom(type_, text, source, **kw):
        aid[0] += 1
        a = {"id": "A%d" % aid[0], "type": type_, "text": text, "source": source,
             "verdict": "used", "verdict_reason": ""}
        a.update(kw)
        atoms.append(a)
        return a

    files = []
    for root, dirs, names in os.walk(input_dir):
        dirs.sort()
        for n in sorted(names):
            if n in ("case.json", "task.md"):
                continue
            files.append(os.path.join(root, n))

    texts = {}
    for path in files:
        rel = os.path.relpath(path, input_dir)
        text, kind = read_material(path)
        entry = {"file": rel, "kind": kind, "chars": len(text),
                 "damaged": False, "verdict": "used", "verdict_reason": ""}
        if kind == "image":
            entry["verdict"] = "registered-as-figure"
            entry["verdict_reason"] = "image registered as figure; pixel content not OCR'd"
            figures.append({"id": "Figure %d" % (len(figures) + 1), "kind": "figure",
                            "caption": "", "supports": [], "source": rel,
                            "verdict": "caption-missing"})
            materials.append(entry)
            continue
        if not text.strip():
            entry["verdict"] = "excluded"
            entry["verdict_reason"] = "no extractable text"
            materials.append(entry)
            continue
        if is_damaged(text):
            entry["damaged"] = True
            entry["verdict"] = "excluded"
            entry["verdict_reason"] = "encoding damage (UTF-8 mojibake pattern); content quarantined, no atom extracted"
            materials.append(entry)
            add_atom("damaged_material", text[:120], rel, verdict="excluded",
                     verdict_reason="encoding-damaged; quarantined from generation")
            continue
        texts[rel] = text
        materials.append(entry)

    # existing-draft detection before any quantity is registered, so the
    # registry can rank material values above draft values
    draft_files = {rel for rel, text in texts.items() if is_draft_file(rel, text)}
    reg.draft_files = draft_files
    for entry in materials:
        entry["draft"] = entry["file"] in draft_files

    # references first (citation binding needs them)
    for rel, text in texts.items():
        if rel.lower().endswith(".bib"):
            for r in parse_bibtex(text):
                r["source_file"] = rel
                refs.append(r)
        else:
            for r in parse_ref_lines(text, rel):
                r["source_file"] = rel
                refs.append(r)
    # dedupe by key, then by (surname, year) with title overlap: a BibTeX
    # entry and a reference-list line for the same work are one reference.
    uniq_refs = []
    for i, r in enumerate(refs):
        r["key"] = ref_key(r, i)
        r["surname"] = surname_of(r)
        dup = None
        for u in uniq_refs:
            if u["key"] == r["key"]:
                dup = u
                break
            if (u["surname"] and u["surname"] == r["surname"]
                    and str(u.get("year", "")) == str(r.get("year", ""))
                    and u.get("title") and r.get("title")
                    and (u["title"] in r["title"] or r["title"] in u["title"])):
                dup = u
                break
        if dup is not None:
            for f in ("authors", "year", "title", "venue", "doi", "note"):
                if not dup.get(f) and r.get(f):
                    dup[f] = r[f]
            if r.get("key") and not r["key"].startswith("ref") and dup["key"].startswith("ref"):
                dup["key"] = r["key"]
            continue
        r["missing_fields"] = [f for f in ("authors", "year", "title", "venue") if not r.get(f)]
        uniq_refs.append(r)
    for r in uniq_refs:
        r["missing_fields"] = [f for f in ("authors", "year", "title", "venue") if not r.get(f)]
    refs = uniq_refs

    # sentences + quantities
    for rel, text in texts.items():
        if rel.lower().endswith(".csv"):
            extract_csv_quantities(text, rel, reg)
            # only p-value rows become prose sentences; data rows are
            # reported through the registry, never pasted as raw CSV
            for row in text.splitlines()[1:]:
                if row.strip() and P_RE.search(row):
                    all_sentences.append((row.strip(" ,"), rel))
            continue
        if rel.lower().endswith(".bib"):
            continue
        prose_lines = []
        for line in text.splitlines():
            ls = line.strip()
            cm = CAPTION_RE.match(ls)
            if cm:
                kind = "figure" if cm.group(1) in ("图", "Figure", "Fig.") else "table"
                fid = "%s %s" % ("Figure" if kind == "figure" else "Table", cm.group(2))
                cap = cm.group(3).strip()
                # one figure/table per id: a draft and the protocol may both
                # caption Table 1; duplicate captions merge, and an
                # unsupported number in any of them keeps the regeneration
                # verdict instead of printing the table twice
                existing = next((f for f in figures if f["id"] == fid), None)
                if existing is not None:
                    existing.setdefault("alt_captions", []).append(ls)
                    continue
                figures.append({"id": fid, "kind": kind, "caption": cap,
                                "supports": [], "source": rel, "verdict": "used",
                                "caption_sentence": ls, "alt_captions": []})
                continue
            if ls.startswith("#"):
                continue  # headings are structure, not prose sentences
            if ls and parse_ref_lines(ls, rel):
                continue  # reference-list entries are refs, not prose
            prose_lines.append(line)
        for sent in split_sentences("\n".join(prose_lines)):
            if CAPTION_RE.match(sent):
                continue
            all_sentences.append((sent, rel))
            extract_quantities_from_sentence(sent, rel, reg, atoms)

    # figure/table supports: quantities whose value appears in the caption;
    # if the caption number matches nothing, fall back to label support so
    # assembly can regenerate the caption from registry values (the
    # caption-unsupported verdict is kept to record the regeneration).
    for fig in figures:
        caps = [fig.get("caption_sentence") or fig.get("caption") or ""]
        caps += fig.get("alt_captions", [])
        cap = caps[0]
        nums = [float(x) for c in caps for x in re.findall(r"\d+(?:\.\d+)?", c)]
        sup = []
        for q in reg.quantities:
            if any(abs(float(q["value"]) - n) < 1e-9 for n in nums):
                sup.append(q["id"])
        # an unsupported number in ANY caption for this figure/table keeps
        # the regeneration verdict, even when another caption is clean
        unsupported = False
        for c in caps:
            cnums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", c)]
            cnums = [n for n in cnums if abs(n - float(fig["id"].split()[-1])) > 1e-9]
            if cnums and not any(any(abs(float(q["value"]) - n) < 1e-9
                                     for q in reg.quantities) for n in cnums):
                unsupported = True
        if unsupported:
            fig["verdict"] = "caption-unsupported"
            if not sup:
                joined_caps = " ".join(caps)
                for q in reg.quantities:
                    if q["label"] and q["label"] in joined_caps and q["id"] not in sup:
                        sup.append(q["id"])
        elif not cap:
            fig["verdict"] = "caption-missing"
        fig["supports"] = sup

    derived = reg.derived_pairs()

    # sentence atoms by role
    joined = "\n".join(s for s, _ in all_sentences)
    design = detect_design(joined + "\n" + task_text)
    rq = []
    for sent, src in all_sentences:
        if any(c in sent.lower() for c in RQ_CUES) and len(sent) >= 10:
            rq.append(add_atom("research_question", sent, src))
    # a material research question outranks the draft abstract's restatement
    rq.sort(key=lambda a: a["source"] in draft_files)
    if not rq:
        topic = re.search(r"(?:题目|标题|title)[：:\s]*(.+)", task_text)
        base = topic.group(1).strip()[:60] if topic else "the study question stated in the task"
        rq.append(add_atom("research_question",
                           "本研究旨在回答任务所提出的研究问题（%s）。" % base, "task.md",
                           verdict="synthesized",
                           verdict_reason="no explicit research question in materials; synthesized from task and flagged"))

    # outcome atoms: sentences carrying p-values or group percentages
    outcomes = []
    for sent, src in all_sentences:
        has_p = bool(P_RE.search(sent))
        has_pct = bool(PCT_RE.search(sent))
        if has_p or (has_pct and group_of(sent)):
            pol = polarity_of(sent)
            qids = [q["id"] for q in reg.quantities
                    if any(s.get("sentence") == sent for s in q["sources"])
                    or any(c.get("sentence") == sent for c in q["conflict_values"])]
            outcomes.append(add_atom("outcome", sent, src, polarity=pol,
                                     quantity_ids=qids))
    # rank outcomes: p<0.05 with derived involvement first (primary), nulls kept
    def outcome_rank(a):
        pm = P_RE.search(a["text"])
        p = float(pm.group(1)) if pm else 1.0
        return (0 if p < 0.05 else 1, p)
    outcomes.sort(key=outcome_rank)
    for i, a in enumerate(outcomes):
        a["role"] = "primary" if i == 0 else "secondary"
        a["strength"] = ("causal" if design["causal_claims_allowed"] and a["polarity"] == "positive"
                         else "associational" if a["polarity"] == "positive"
                         else "null" if a["polarity"] == "null" else "descriptive")

    # outcome support classification: every outcome atom concludes as
    # registry-supported (emit as a Results fact), conflict (dual-report
    # both values), or draft_claim (only in the existing draft, no
    # material registry source — reported as unverified, never as fact
    # and never left unreported)
    def _label_overlap(q, text):
        lab = q.get("label") or ""
        if lab and lab in text:
            return True
        lb = set(lab[i:i + 2] for i in range(len(lab) - 1))
        tb = set(text[i:i + 2] for i in range(len(text) - 1))
        if lb and lb & tb:
            return True
        lw = set(re.findall(r"[A-Za-z]{3,}", lab.lower()))
        tw = set(re.findall(r"[A-Za-z]{3,}", text.lower()))
        return bool(lw and lw & tw)

    for a in outcomes:
        qs = [q for q in reg.quantities if q["id"] in a.get("quantity_ids", [])]
        a["from_draft"] = a["source"] in draft_files
        mat_supported = any(quantity_material_supported(q, draft_files) for q in qs)
        if not mat_supported:
            nums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", a["text"])]
            for q in reg.quantities:
                if (any(abs(float(q["value"]) - n) < 1e-9 for n in nums)
                        and quantity_material_supported(q, draft_files)
                        and _label_overlap(q, a["text"])):
                    mat_supported = True
                    break
        if any(q["verdict"] == "conflict" for q in qs):
            a["support"] = "conflict"
        elif mat_supported:
            a["support"] = "registry"
        elif a["from_draft"]:
            a["support"] = "draft_claim"
            a["verdict"] = "draft_claim"
            a["verdict_reason"] = ("outcome appears only in the existing draft (%s) with no material "
                                   "registry source; reported as an unverified draft claim pending "
                                   "an author-supplied source" % a["source"])
        else:
            a["support"] = "registry"

    rq_texts = {a["text"] for a in rq}
    for sent, src in all_sentences:
        if sent in rq_texts:
            continue  # the research question belongs to Abstract/Introduction
        if find_citations(sent, refs):
            continue  # citation-bearing sentences belong to Introduction/Discussion, never Methods
        if any(c in sent for c in METHOD_CUES) and not P_RE.search(sent) \
                and not N_RE.search(sent) and not COUNT_RE.search(sent):
            add_atom("method", sent, src)
        if any(c in sent.lower() for c in LIMIT_CUES):
            add_atom("limitation", sent, src)

    # citation atoms from materials (binding + polarity, contradiction check)
    citation_atoms = []
    for sent, src in all_sentences:
        for c in find_citations(sent, refs):
            ref = next((r for r in refs if r["key"] == c["ref"]), None)
            sent_pol = polarity_of(sent)
            ev_pol = "neutral"
            if ref:
                ev_text = (ref.get("note", "") + " " + ref.get("title", ""))
                ev_pol = polarity_of(ev_text)
            verdict, reason = "used", ""
            if not ref:
                verdict, reason = "excluded", "citation does not resolve to the provided reference list"
            elif sent_pol == "positive" and ev_pol == "null":
                verdict = "contradicted"
                reason = "material sentence claims a positive/significant finding but the bound reference evidence is null; manuscript uses the evidence wording instead"
            elif sent_pol == "null" and ev_pol == "positive":
                verdict = "contradicted"
                reason = "material sentence claims a null finding but the bound reference evidence is positive; manuscript uses the evidence wording instead"
            a = add_atom("citation", sent, src, ref=c["ref"], style=c["style"],
                         sentence_polarity=sent_pol, evidence_polarity=ev_pol,
                         verdict=verdict, verdict_reason=reason)
            citation_atoms.append(a)

    declarations = extract_declarations([s for s, _ in all_sentences])

    # required sections
    required = []
    sec_m = re.search(r"(?:章节|sections?)[：:\s]*([^\n]+)", task_text, re.I)
    if sec_m:
        for part in re.split(r"[、,，/]", sec_m.group(1)):
            part = part.strip(" 。.")
            if part:
                required.append(canon_section(part))
    if isinstance(case, dict):
        for s in case.get("required_sections", []) or []:
            required.append(canon_section(str(s)))
    required = [r for r in dict.fromkeys(required) if r not in ("other", "")]
    if not required:
        required = ["abstract", "introduction", "methods", "results",
                    "discussion", "conclusion", "references"]
    required = sorted(set(required), key=lambda k: SECTION_ORDER.index(k) if k in SECTION_ORDER else 99)

    # citation style + word limit from task
    style = "bracket"
    if re.search(r"作者[-\s]?年份|author[-\s]?year", task_text, re.I):
        style = "author-year"
    elif re.search(r"编号引用|numbered|数字引用", task_text, re.I):
        style = "numbered"
    wl = re.search(r"(?:字数|words?)[^\d]{0,8}(\d{3,6})", task_text, re.I)
    word_limit = int(wl.group(1)) if wl else None

    cjk = len(re.findall(r"[\u4e00-\u9fff]", joined + task_text))
    lang = "zh" if cjk >= 20 else "en"

    return {"registry": reg, "derived": derived, "refs": refs, "atoms": atoms,
            "outcomes": outcomes, "rq": rq, "citations": citation_atoms,
            "design": design, "declarations": declarations, "figures": figures,
            "required_sections": required, "citation_style": style,
            "word_limit": word_limit, "materials": materials, "language": lang,
            "sentences": all_sentences, "draft_files": sorted(draft_files)}
