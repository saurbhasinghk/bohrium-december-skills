"""Evidence: sentence mining, boundary/negation-aware direction judging,
verbatim anchoring, numeric extraction, source tiering.

Substring traps handled explicitly:
- 'unstable' must not vote as 'stable'; '不稳定' must not vote as '稳定'.
- Negation in a 6-char window before a cue flips the vote.
- Indicator polarity: impedance/resistance DOWN supports stability claims,
  capacity/retention/efficiency DOWN contradicts them (object-aware).
"""
import re

from .decompose import extract_conditions
from .ingest import token_present

SUPPORT_CUES = ["支持", "证实", "有效", "保持良好", "保持稳定", "提升", "改善", "优于", "显著提高",
                "supports", "effective", "improved", "retained"]
CONTRA_CUES = ["反驳", "无效", "不稳定", "衰减", "失效", "劣于", "未观察到",
               "contradicts", "unstable", "degraded", "failed", "no significant"]
DECREASE_RE = re.compile(r"(降低|下降|减小|衰减|decreas|reduc|lower)", re.I)
MECHANISM_CUES = ["机制", "因为", "由于", "导致", "形成", "界面", "反应", "迁移", "扩散",
                  "mechanism", "because", "leads to", "interface"]
NEGATIONS = ["不", "未", "无", "非", "没", "not", "no ", "never"]
DOWN_GOOD = ["阻抗", "电阻", "内阻", "impedance", "resistance", "衰减率"]
DOWN_BAD = ["容量", "保持率", "效率", "去除率", "capacity", "retention", "efficiency", "电导率", "conductivity"]
VALUE_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(%|mAh/g|mS/cm|S/cm|Ω|ohm|次|h|V|°C|℃)?")
INDICATOR_WORDS = ["保持率", "容量", "效率", "去除率", "阻抗", "电阻", "电导率", "衰减", "retention", "capacity", "efficiency", "impedance", "conductivity"]


def split_sentences(text):
    out = []
    for lineno, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if len(line) < 8:
            continue
        for sent in re.split(r"(?<=[。！？.!?])\s+", line):
            sent = sent.strip()
            if len(sent) >= 10:
                out.append((lineno, sent))
    return out


def cue_vote(sentence):
    """Return (direction, basis). Negation flips; substrings never vote."""
    low = sentence.lower()
    votes = {"supports": 0, "contradicts": 0}
    basis = []
    # object-aware numeric-direction first: decrease must attach to the
    # indicator within a short window (a capacity noun elsewhere in the
    # sentence must not inherit an impedance decrease, and vice versa)
    def decrease_attached(word):
        idx = low.find(word.lower())
        if idx < 0:
            return False
        end = idx + len(word) + 12
        for other in DOWN_GOOD + DOWN_BAD:
            if other.lower() == word.lower():
                continue
            j = low.find(other.lower(), idx + len(word))
            if 0 <= j < end:
                end = j
        return bool(DECREASE_RE.search(low[idx:end]))
    for word in DOWN_GOOD:
        if decrease_attached(word):
            votes["supports"] += 2
            basis.append(f"{word}下降→支持（该指标越低越好）")
    for word in DOWN_BAD:
        if decrease_attached(word):
            votes["contradicts"] += 2
            basis.append(f"{word}下降→反驳（该指标越高越好）")
    # '稳定' votes support only as a predicate: not inside 不稳定, not the
    # noun 稳定性, not english 'unstable'
    idx = 0
    while True:
        i = sentence.find("稳定", idx)
        if i < 0:
            break
        before = sentence[i - 1] if i > 0 else ""
        after = sentence[i + 2] if i + 2 < len(sentence) else ""
        if before not in ("不", "未", "非") and after != "性":
            votes["supports"] += 1
            basis.append("支持线索:稳定（谓词）")
            break
        idx = i + 2
    if token_present("stable", low):
        votes["supports"] += 1
        basis.append("支持线索:stable")
    for cue in SUPPORT_CUES:
        if cue.lower() in low:
            votes["supports"] += 1
            basis.append(f"支持线索:{cue}")
    for cue in CONTRA_CUES:
        if cue.lower() in low:
            votes["contradicts"] += 1
            basis.append(f"反驳线索:{cue}")
    # negation flip on support cues
    for cue in ("显著", "有效", "稳定", "提高", "effective", "stable"):
        idx = low.find(cue.lower())
        if idx > 0:
            window = low[max(0, idx - 6):idx]
            if any(n in window for n in NEGATIONS):
                votes["supports"] = max(0, votes["supports"] - 1)
                votes["contradicts"] += 1
                basis.append(f"否定翻转:{window.strip()}…{cue}")
    if votes["supports"] and votes["contradicts"]:
        return "mixed", "; ".join(basis) or "双向线索并存"
    if votes["supports"]:
        return "supports", "; ".join(basis)
    if votes["contradicts"]:
        return "contradicts", "; ".join(basis)
    if any(c.lower() in low for c in MECHANISM_CUES):
        return "descriptive", "仅机制描述，无方向线索"
    return "descriptive", "无方向线索"


def extract_values(sentence):
    vals = []
    for m in VALUE_RE.finditer(sentence):
        unit = m.group(2) or ""
        if not unit and float(m.group(1)) in (0, 1):
            continue
        ind = ""
        for w in INDICATOR_WORDS:
            if w.lower() in sentence.lower():
                ind = w
                break
        vals.append({"indicator": ind or "未命名指标", "value": float(m.group(1)), "unit": unit})
    # from->to: keep outcome value only
    m = re.search(r"(\d+(?:\.\d+)?)\s*%?\s*(?:下降至|降至|to|→)\s*(\d+(?:\.\d+)?)", sentence)
    if m and vals:
        outcome = float(m.group(2))
        vals = [v for v in vals if v["value"] == outcome] or [{"indicator": vals[0]["indicator"], "value": outcome, "unit": "%"}]
    return vals[:4]


def source_tier(text, title):
    low = (title + " " + text[:1500]).lower()
    if any(k in low for k in ("厂商", "vendor", "产品宣传", "marketing", "公司宣称")):
        return "D", "厂商/营销来源"
    if any(k in low for k in ("荟萃", "meta-analysis", "系统综述", "systematic review")):
        return "A", "系统综述/荟萃分析"
    if any(k in low for k in ("预印本", "preprint", "arxiv")):
        return "B", "预印本（需佐证）"
    if any(k in low for k in ("期刊", "journal", "doi", "同行评审", "peer-reviewed", "实验研究", "研究报告")):
        return "A", "同行评审/期刊研究"
    if any(k in low for k in ("数据库", "机构报告", "dataset", "registry")):
        return "B", "机构/数据集来源"
    if any(k in low for k in ("综述", "review", "会议摘要", "abstract")):
        return "C", "叙述性综述/会议摘要"
    return "U", "来源类型未明（按不可用处理直至分类）"


def quality_of(sentence, full_text):
    score, basis = 0, []
    if re.search(r"\d", sentence):
        score += 1
        basis.append("含数值")
    if any(k in full_text for k in ("方法", "methods", "样本", "n=", "对照", "重复")):
        score += 1
        basis.append("全文含方法/样本信息")
    if extract_conditions(sentence):
        score += 1
        basis.append("含条件参数")
    if len(sentence) >= 40:
        score += 1
        basis.append("句长充分")
    grade = "high" if score >= 3 else ("moderate" if score == 2 else "low")
    return grade, "；".join(basis) or "无质量信号"


def mine_evidence(records, terms):
    evidence, eid = [], 0
    for rec in records:
        if rec["disposition"] != "included":
            continue
        tier, tier_basis = source_tier(rec["text"], rec["title"])
        rec["tier"], rec["tier_basis"] = tier, tier_basis
        for lineno, sent in split_sentences(rec["text"]):
            if not any(token_present(t, sent) or t.lower() in sent.lower() for t in terms[:8]):
                continue
            direction, basis = cue_vote(sent)
            vals = extract_values(sent)
            if direction == "descriptive" and not vals and not any(c in sent for c in MECHANISM_CUES):
                continue
            eid += 1
            grade, qbasis = quality_of(sent, rec["text"])
            usable = tier in ("A", "B") and grade in ("high", "moderate") and direction != "descriptive"
            sq = "SQ3" if (direction == "descriptive" or any(c in sent for c in MECHANISM_CUES)) else ("SQ2" if extract_conditions(sent) else "SQ1")
            evidence.append({
                "id": f"E{eid}", "record_id": rec["record_id"], "source": rec["title"],
                "file": rec["file"], "locator": f"{rec['file']}:{lineno}",
                "quote": sent, "direction": direction, "direction_basis": basis,
                "quality": grade, "quality_basis": qbasis, "tier": tier,
                "usable": usable, "values": vals,
                "conditions": extract_conditions(sent),
                "sub_question": sq,
                "publication_year": rec["publication_year"], "cited_years": rec["cited_years"],
                "conclusion": f"{direction}（{basis}）；可用={usable}。",
            })
    return evidence


def verify_quotes(evidence, records):
    by_id = {r["record_id"]: r["text"] for r in records}
    bad = []
    for ev in evidence:
        if ev["quote"] not in by_id.get(ev["record_id"], ""):
            bad.append(ev["id"])
    return bad
