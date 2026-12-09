#!/usr/bin/env python3
"""Evidence-atom extraction for the slot-compiler discussion drafter.

Parses case materials (research record + source-tagged outline) into
typed evidence atoms. Each atom carries: kind (finding / negative /
boundary / limitation / suggestion / question / locked / damaged),
its number tokens, negation polarity, and the design features needed
to compute a Claim Strength Index (CSI). Pure stdlib, no network.
"""
import re

# ---------------------------------------------------------------- lexicons
HEDGES_ZH = ["在某种程度上", "某种程度上", "一定程度上", "某种意义上",
             "相对而言", "总体而言", "或多或少", "不排除", "未必", "可能",
             "或许", "也许", "大概", "似乎", "大致", "倾向于", "初步",
             "尚不", "不一定", "某种"]
HEDGES_EN = ["to some extent", "in some sense", "tends to", "possibly",
             "potentially", "perhaps", "somewhat", "relatively", "seems",
             "appears", "suggests", "likely", "might", "could", "may"]

EMPTY_ZH = ["非常显著地", "极其", "非常", "十分", "极大", "巨大", "关键发现",
            "重要发现", "显著地", "明显地", "毫无疑问", "毋庸置疑", "众所周知",
            "极大地", "深远影响"]
EMPTY_EN = ["highly significant", "crucial finding", "key finding",
            "clearly demonstrates", "undoubtedly", "extremely", "remarkably",
            "very"]

DISCLAIMER_PATTERNS = [
    (r"敬请.{0,6}谅解", "self_evaluative_apology"),
    (r"存在诸多不足", "self_evaluative_framing"),
    (r"只是初步尝试", "self_evaluative_framing"),
    (r"遗憾的是", "self_evaluative_framing"),
    (r"不排除.{0,30}可能性", "speculative_disclaimer_chain"),
    (r"当然.{0,40}(并不|并非|不是)", "inflate_then_deny"),
    (r"保持谨慎", "vague_caution_urging"),
    (r"仍需.{0,10}谨慎(对待|解读)", "vague_caution_urging"),
    (r"we (do not|don't) (claim|believe|argue)", "inflate_then_deny"),
    (r"cannot be ruled out", "speculative_disclaimer_chain"),
    (r"should be interpreted with caution", "vague_caution_urging"),
    (r"please forgive|we apologize", "self_evaluative_apology"),
]

CAUSAL_ZH = ["导致", "引起", "造成", "促使", "使得", "决定了"]
CAUSAL_EN = ["causes", "caused", "causing", "leads to", "led to",
             "resulted in", "drives", "drove"]

DEFECT_MARKERS = ["缺陷", "不足", "未控制", "未测量", "未纳入", "主要问题",
                  "defect", "shortcoming", "failed to control"]

LIMITATION_TERMS = ["单中心", "多中心", "非随机", "随机", "盲法", "样本量",
                    "随访", "混杂", "单点", "单一样地", "样方数", "观测期",
                    "饮食", "季节", "放牧", "降水", "single-center",
                    "non-randomized", "blinding", "sample size", "follow-up",
                    "confounding", "diet", "season", "single site"]

# Substring traps: these contain negation-looking characters but are NOT
# finding negation. Stripped before polarity detection.
NEG_TRAPS_ZH = ["未来", "未必", "不仅", "不但", "不论", "无论", "不得不",
                "不排除", "未雨绸缪", "不言而喻", "不可或缺", "非凡",
                "非常", "无疑", "无可", "毫无疑问"]
NEG_PATTERNS_ZH = ["无统计学意义", "未观察到", "未发现", "未见", "没有",
                   "不显著", "无显著", "未达到", "未出现", "不存在",
                   "差异无", "无差异", "不相关", "未改变", "未影响"]
NEG_PATTERNS_EN = ["no significant", "not significant", "no difference",
                   "did not", "does not", "not observed", "no effect",
                   "failed to", "no association"]

PVALUE_RE = re.compile(r"p\s*[<=>]\s*0?\.\d+", re.I)
NUM_RE = re.compile(r"-?\d+(?:\.\d+)?\s*(?:%|℃|°C|mmHg|mg/L|g/L|kg|cm|mm|m|g|h|d|年|周|天|例|个|倍)?")
SENT_SPLIT_RE = re.compile(r"(?<=[。！？.!?])\s*")
MOJIBAKE_RE = re.compile(r"(?:Ã.|æ.|ç.|å.|ï¼|â€|�)")


def split_sentences(text):
    text = re.sub(r"\s+", " ", (text or "").strip())
    if not text:
        return []
    text = re.sub(r"(\d)\.(\d)", r"\1<DEC>\2", text)
    return [s.strip().replace("<DEC>", ".")
            for s in SENT_SPLIT_RE.split(text) if s.strip()]


def extract_numbers(text):
    """Number+unit tokens, normalized (spaces removed, p-values kept)."""
    out = []
    for m in NUM_RE.finditer(text or ""):
        tok = m.group(0).replace(" ", "")
        if tok and re.search(r"\d", tok):
            out.append(tok)
    return out


def is_mojibake(text):
    if not text:
        return False
    hits = len(MOJIBAKE_RE.findall(text))
    return hits >= 3 or "�" in text


def detect_polarity(text):
    """'negative' if the sentence asserts a null / no-effect result."""
    t = text or ""
    probe = t
    for trap in NEG_TRAPS_ZH:
        probe = probe.replace(trap, "")
    low = probe.lower()
    for p in NEG_PATTERNS_ZH:
        if p in probe:
            return "negative"
    for p in NEG_PATTERNS_EN:
        if p in low:
            return "negative"
    return "positive"


def count_hedges(text):
    """Non-overlapping longest-first hedge spans (qualifier-slot count)."""
    hits = []
    rest = text or ""
    for h in sorted(HEDGES_ZH, key=len, reverse=True):
        while h in rest:
            hits.append(h)
            rest = rest.replace(h, "", 1)
    low = rest.lower()
    for h in sorted(HEDGES_EN, key=len, reverse=True):
        for _ in re.finditer(r"\b" + re.escape(h) + r"\b", low):
            hits.append(h)
    return hits


def find_empty_qualifiers(text):
    hits = []
    has_p = bool(PVALUE_RE.search(text or ""))
    for q in EMPTY_ZH:
        if q in (text or ""):
            if has_p and q in ("显著地", "非常显著地"):
                continue
            hits.append(q)
    low = (text or "").lower()
    for q in EMPTY_EN:
        if re.search(r"\b" + re.escape(q) + r"\b", low):
            hits.append(q)
    return hits


def find_disclaimers(text):
    return [label for pat, label in DISCLAIMER_PATTERNS
            if re.search(pat, text or "", re.I)]


def find_causal(text):
    hits = [c for c in CAUSAL_ZH if c in (text or "")]
    low = (text or "").lower()
    hits += [c for c in CAUSAL_EN if re.search(r"\b" + re.escape(c) + r"\b", low)]
    return hits


def detect_language(text):
    cjk = len(re.findall(r"[一-鿿]", text or ""))
    latin = len(re.findall(r"[A-Za-z]", text or ""))
    return "zh" if cjk >= latin else "en"


# ------------------------------------------------------------ design / CSI
def extract_design(record_text):
    t = record_text or ""
    low = t.lower()
    n = None
    for pat in [r"n\s*=\s*(\d+)", r"(\d+)\s*(?:例|个样方|个样地|名|个样本)",
                r"sample size of\s*(\d+)", r"(\d+)\s*participants"]:
        m = re.search(pat, t, re.I)
        if m:
            n = int(m.group(1))
            break
    return {
        "randomized": ("随机" in t and not any(k in t for k in ["非随机", "未随机", "未进行随机", "无随机"]))
                      or ("randomized" in low and "non-randomized" not in low and "not randomized" not in low),
        "controlled": ("对照" in t) or "control" in low,
        "multi_site": any(k in t for k in ["多中心", "多个样地", "多点"]) or "multi" in low,
        "single_site": any(k in t for k in ["单中心", "单点", "单一样地"]) or "single" in low,
        "observational": any(k in t for k in ["观察性", "横断面", "相关分析", "回顾性"]) or "observational" in low or "cross-sectional" in low,
        "pilot": any(k in t for k in ["预实验", "探索性", "试点"]) or "pilot" in low,
        "direct": any(k in t for k in ["测量", "观测", "检测", "记录"]) or "measured" in low,
        "n": n,
    }


def claim_strength(design):
    """CSI score -> tier. Formula, not a lookup table."""
    s = 0
    if design.get("randomized"):
        s += 2
    if design.get("controlled"):
        s += 2
    if design.get("multi_site"):
        s += 1
    if design.get("direct"):
        s += 1
    n = design.get("n")
    if n is not None:
        if n >= 100:
            s += 1
        elif n < 30:
            s -= 1
    if design.get("observational"):
        s -= 2
    if design.get("pilot"):
        s -= 1
    if s >= 4:
        tier = "strong"
    elif s >= 2:
        tier = "moderate"
    elif s >= 0:
        tier = "preliminary"
    else:
        tier = "association"
    return s, tier


# ------------------------------------------------------------ outline parse
FACT_TAGS = ["事实", "FACT", "已证实", "确定"]
QUESTION_TAGS = ["待核实", "QUESTION", "疑问", "未核实", "待验证"]
SUGGEST_TAGS = ["建议", "SUGGESTION", "未来", "后续", "展望"]


def classify_outline_item(text):
    t = text or ""
    for tag in QUESTION_TAGS:
        if tag in t:
            return "question"
    for tag in SUGGEST_TAGS:
        if tag in t and ("建议" in t or "SUGGESTION" in t):
            return "suggestion"
    if "？" in t or "?" in t or "会不会" in t or "是否" in t:
        return "question"
    for tag in FACT_TAGS:
        if tag in t:
            return "fact"
    if any(k in t for k in ["延长", "增设", "开展", "验证长期", "扩大样本"]):
        return "suggestion"
    return "question"  # unclear status -> question (never a defect)


def parse_outline_items(outline_text, structured=None):
    items = []
    if structured:
        for it in structured:
            if isinstance(it, dict):
                txt = str(it.get("text") or it.get("content") or it.get("title") or "")
                status = str(it.get("status") or it.get("source_status") or it.get("type") or "")
                kind = classify_outline_item(status + " " + txt)
                if status:
                    kind = classify_outline_item(status) if any(
                        k in status for k in QUESTION_TAGS + FACT_TAGS + ["建议", "SUGGESTION"]) else kind
                items.append({"text": txt, "kind": kind, "status_raw": status})
            elif isinstance(it, str):
                items.append({"text": it, "kind": classify_outline_item(it), "status_raw": ""})
        return [i for i in items if i["text"].strip()]
    for line in re.split(r"[；;\n]", outline_text or ""):
        line = line.strip(" ①②③④⑤⑥⑦⑧⑨⑩-·、")
        if len(line) >= 4:
            items.append({"text": line, "kind": classify_outline_item(line), "status_raw": ""})
    return items


# ------------------------------------------------------------ atom building
LIMIT_HINTS = ["单中心", "单点", "单一样地", "非随机", "样本量", "随访", "观测期",
               "局限", "限制", "未纳入", "未控制", "未测量", "盲法",
               "single-center", "single site", "limitation", "small sample"]
BOUNDARY_HINTS = ["适用于", "适用范围", "仅限", "条件下", "推广性", "范围限于",
                  "applies to", "limited to", "scope"]
SUGGEST_HINTS = ["建议", "后续", "未来研究", "应延长", "应开展", "应增设",
                 "future work", "future studies", "should extend"]
FINDING_HINTS = ["提高", "降低", "增加", "减少", "下降", "上升", "升高",
                 "差异", "相关", "increased", "decreased", "higher", "lower",
                 "associated", "effect"]


DESIGN_HINTS = ["设置", "采用随机", "区组设计", "连续观测", "纳入标准",
                "randomized controlled", "study design", "we recruited"]
DIR_VERBS = ["提高", "降低", "增加", "减少", "下降", "上升", "升高",
             "increased", "decreased"]


def classify_record_sentence(sent):
    if is_mojibake(sent):
        return "damaged"
    if any(k in sent for k in DESIGN_HINTS) and not any(k in sent for k in DIR_VERBS):
        return "context"
    if "[锁定]" in sent or "[locked]" in sent.lower() or "锁定文本" in sent:
        return "locked"
    pol = detect_polarity(sent)
    if pol == "negative" and any(k in sent for k in FINDING_HINTS + ["无", "未"]):
        return "negative"
    if any(k in sent for k in SUGGEST_HINTS):
        return "suggestion"
    if any(k in sent for k in LIMIT_HINTS):
        return "limitation"
    if any(k in sent for k in BOUNDARY_HINTS):
        return "boundary"
    if extract_numbers(sent) or any(k in sent for k in FINDING_HINTS):
        return "finding"
    return "context"


def build_atoms(record_text, outline_items):
    atoms = []
    seq = 0
    record_numbers = set(extract_numbers(record_text))
    for sent in split_sentences(record_text):
        sent = re.sub(r"^研究记录[:：]", "", sent).strip()
        kind = classify_record_sentence(sent)
        if kind == "context" and len(sent) < 12:
            continue
        seq += 1
        atoms.append({
            "id": f"A{seq:02d}", "source": "record", "kind": kind,
            "text": sent, "numbers": extract_numbers(sent),
            "polarity": detect_polarity(sent),
            "limitation_terms": [t for t in LIMITATION_TERMS if t in sent],
        })
    for item in outline_items:
        seq += 1
        nums = extract_numbers(item["text"])
        conflict = bool(nums) and item["kind"] == "fact" and not set(nums) <= record_numbers
        atoms.append({
            "id": f"A{seq:02d}", "source": "outline",
            "kind": {"fact": "outline_fact", "question": "question",
                     "suggestion": "suggestion"}[item["kind"]],
            "text": item["text"], "numbers": nums,
            "polarity": detect_polarity(item["text"]),
            "limitation_terms": [t for t in LIMITATION_TERMS if t in item["text"]],
            "conflict": conflict,
        })
    # outline suggestions already carried by a record suggestion -> covered
    def bigrams(t):
        t = re.sub(r"[^一-鿿A-Za-z0-9]", "", t or "")
        return {t[i:i+2] for i in range(len(t) - 1)}
    rec_sugg = [bigrams(a["text"]) for a in atoms
                if a["source"] == "record" and a["kind"] == "suggestion"]
    for a in atoms:
        if a["source"] == "outline" and a["kind"] == "suggestion" and rec_sugg:
            bg = bigrams(a["text"])
            if bg and max(len(bg & r) / len(bg) for r in rec_sugg) >= 0.3:
                a["covered"] = True
    return atoms
