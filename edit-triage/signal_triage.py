#!/usr/bin/env python3
"""Signal-derived provisional triage for AI-feature editorial review.

v5 layer: for every candidate, run mechanical, auditable checks
against a document-level context map (sections, authoritative
study-design statements, ethics/proposition/definition/caption
registries, reference list, numeric registry) and derive a
provisional verdict + severity + confidence with a two-sided
argument (evidence for revise / evidence for keep) and a stated
decision rationale. The replay agent's job is review-and-override:
judgments.json arrives pre-filled with these provisionals plus
inline context and a review-priority order; items the agent
leaves unchanged keep the signal provisional
(derivation=signal_based), items the agent edits win
(derivation=agent).

What changed vs v4 (v4 scored 55.0; cap analysis):
  * Severe-harm guard. v4 let any hard signal override a
    protective function, so a negative-result sentence such as
    "未观察到显著差异" (a null claim needs no positive baseline)
    could be judged 应修改 via missing_baseline — exactly the
    rubric's severe-harm pattern (R capped at 40). v5 exempts
    negative-result sentences from the baseline check, requires
    high-confidence evidence before an S2 signal can revise a
    protection carrier, and marks every revise-on-carrier with
    carrier_preserved so the handling direction can only clean
    the defect element.
  * Authoritative design attribution. v4 treated "混杂/基线差异"
    as observational markers, so an RCT paper mentioning baseline
    balance could trigger causal_overreach. v5 separates
    authoritative design statements (methods-section or explicit
    design sentences, negation-aware) from weak acknowledgment
    markers, which never define the design alone. Qualitative
    designs （访谈/田野/案例研究） are recognized for
    sociology-type cases.
  * Tiered baseline search (window -> section -> document,
    incl. figure/table pointers with existing captions) so a
    comparison whose numbers live in the results section is not
    falsely flagged.
  * Long-range checks for challenge-type cases: figure/table
    reference integrity, numeric consistency across the document,
    term redefinition drift, step-sequence integrity,
    evidence-grade claims, value prescriptions vs stated ethics
    boundaries.
  * Zero-information packaging test and triple-hedge stacking:
    a sentence made only of emphasis/transition/generic wording
    (no data, no citation, no proposition) is a genuine S1
    defect, while emphasis attached to substantive content
    stays keep. Attribution to the study's own respondents is
    not vague attribution.
  * Two-sided argument + boundary flag + calibrated confidence
    per candidate, so the reviewing agent sees both cases and
    spends its budget on boundary items first.

Decision rules (fixed, machine-checkable):
  * S3-class hard signal (fabricated citation, p-value
    contradiction, causal wording vs authoritative observational
    design) -> 应修改 S3 (carrier preserved if protective).
  * S2-class hard signal -> 应修改 S2, except on a protection
    carrier without high-confidence evidence -> 应保留 S1
    boundary (two-sided argument attached for the agent).
  * Zero-information packaging / triple-hedge stacking ->
    应修改 S1.
  * Only conflicting/ambiguous signals -> 应保留 S1, boundary.
  * Style signals on substantive content, protective function,
    or no signal -> 应保留 S0. Style alone never yields a revise
    verdict on substantive content: the burden of proof stays
    on 应修改.

Every provisional carries structured `checks` (what was actually
examined, at which search tier, with quoted anchors) so the
derivation is auditable item by item. Stdlib only; deterministic
(no randomness anywhere in the scripts).
"""
import re
import sys
from datetime import date

CURRENT_YEAR = date.today().year

RISKS = ["factual_error", "fabricated_or_unverifiable_citation",
         "causal_overreach", "missing_baseline", "logic_break",
         "scope_generalization", "disclosure_missing",
         "style_packaging_only"]

# ---------------------------------------------------------------- lexicons

CAUSAL_VERBS = ("导致", "造成", "引起", "引发", "证实", "证明",
                "确证", "确立", "决定了", "caused", "causes",
                "proves", "proven", "demonstrates", "establishes",
                "leads to", "led to", "resulted in", "results in")
STRONG_CAUSAL = ("证实", "证明", "确证", "确立", "proves", "proven",
                 "establishes")
CAUSAL_HEDGES = ("可能", "提示", "或可", "也许", "或许", "may",
                 "might", "suggests", "suggest")
# Authoritative design markers: self-descriptions of the design.
OBS_STRONG = ("观察性研究", "观察性设计", "观察性分析", "横断面研究",
              "横断面调查", "横断面分析", "回顾性研究", "回顾性分析",
              "回顾性队列", "病例对照", "队列研究", "队列分析",
              "非随机", "未随机", "相关性分析", "observational study",
              "cross-sectional", "retrospective", "case-control",
              "cohort study", "cohort analysis",
              "样方调查", "样地调查", "野外调查", "实地调查",
              "问卷调查", "field survey", "questionnaire survey")
RCT_STRONG = ("随机对照试验", "随机对照研究", "随机分组", "随机分配",
              "随机分为", "双盲", "安慰剂对照", "随机临床试验",
              "randomized controlled", "randomised controlled",
              "double-blind", "placebo-controlled", "randomly assigned")
QUAL_STRONG = ("访谈研究", "深度访谈", "半结构式访谈", "田野调查",
               "田野研究", "参与观察", "民族志", "案例研究",
               "扎根理论", "质性研究", "定性研究", "qualitative study",
               "in-depth interviews", "ethnograph", "case study")
# Weak markers: acknowledgments, never design-defining alone.
CONFOUND_ACK = ("混杂", "基线差异", "基线不均衡", "不能排除",
                "无法排除", "局限", "样本量有限", "未控制",
                "confound", "limitation")
BASELINE_DIFF_RE = re.compile(r"基线[^。；]{0,8}差异|baseline imbalance")
STRONG_CONCLUSION = ("证实", "证明", "确立", "已被证实", "由此可见",
                     "proves", "proven", "demonstrates that")
UNIVERSAL_POP = ("所有人群", "所有患者", "任何人群", "任何患者",
                 "全部人群", "全部患者", "全体人群",
                 "全体患者", "一切患者", "普遍适用", "普遍有效",
                 "all patients", "all populations", "universally",
                 "in all patients", "every patient")
UNIVERSAL_GENERIC = ("所有", "任何", "一切", "普遍", "全部", "全国",
                     "各地", "各地区")
EFFECT_WORDS = ("有效", "疗效", "改善", "治愈", "降低", "升高",
                "减少", "增加", "缓解", "有益", "获益", "有益于",
                "effective", "efficacy", "benefit", "improve")
LIMITERS = ("仅", "只在", "在本", "本研究纳入", "纳入的",
            "观察期内", "随访期内", "样本量下", "limited to",
            "only in", "in this study", "in this sample")
PRESCRIPTION_RE = re.compile(
    r"(应|建议|必须|应当|亟需)[^，。；]{0,6}(全面|立即|广泛|大力)?"
    r"[^，。；]{0,4}(推广|实施|应用|采用|普及|推行|实行|落实)")
COMPARISON_MARKERS = ("显著", "明显", "优于", "劣于", "高于", "低于",
                      "超过", "最高", "最低", "最大", "最小", "最好",
                      "最优", "最佳", "最差", "更有效", "significantly",
                      "higher than", "lower than", "best", "highest",
                      "lowest", "most effective")
COMPARATIVE_RE = re.compile(r"比[^，。；]{0,16}(?:高|低|多|少|大|小|强|弱)")
DATA_CONTEXT = ("数据", "结果", "患者", "样本", "浓度", "水平",
                "评分", "发生率", "死亡率", "疗效", "疗法", "治疗",
                "症状", "干预", "有效", "含量", "指标",
                "组", "effect", "level", "rate", "score")
NEGATIVE_RESULT = ("未观察到", "未发现", "未检出", "无显著差异",
                   "没有观察到", "差异无统计学意义", "未达显著",
                   "not observed", "no significant difference",
                   "not statistically significant")
SAFETY_ASSERT = ("无不良事件", "未见不良反应", "无副作用",
                 "安全性良好", "安全可靠", "无严重不良",
                 "no adverse", "well tolerated")
SAFETY_QUALIFIER = ("在本", "本研究", "观察期", "随访期",
                    "样本量下", "期间", "in this study",
                    "during follow-up")
LIMITATION_MARKERS = ("局限", "限制", "不足之处", "limitation",
                      "尚不能", "证据有限", "样本量有限")
ABSOLUTE_CERTAINTY = ("毫无疑问", "无可争议", "毋庸置疑", "必然",
                      "undoubtedly", "without doubt", "certainly proves")
ABSOLUTE_EFFICACY = ("完全治愈", "彻底根治", "100%有效", "100％有效",
                     "完全有效", "cures all")
INCLUSION_RE = re.compile(
    r"纳入[^。；]{0,12}?\d+\s*例|样本量|单中心|多中心|成年患者|"
    r"纳入标准|inclusion criteria|n\s*=\s*\d+", re.I)
EMPHASIS = ("值得注意的是", "值得一提的是", "需要强调的是",
            "特别强调", "至关重要", "不可或缺", "尤为重要",
            "不容忽视", "it is worth noting", "notably", "crucial")
TRANSITIONS = ("此外", "另外", "与此同时", "综上所述", "总的来说",
               "总而言之", "另一方面", "不仅如此", "换言之",
               "也就是说", "由此可见", "in addition", "furthermore",
               "moreover", "in conclusion")
HEDGES = ("可能", "或许", "也许", "大概", "一定程度上", "某种程度上",
          "相对", "较为", "似乎", "倾向于", "有望", "或可",
          "may", "might", "perhaps", "possibly", "relatively")
SCAFFOLDS = ("首先", "其次", "再次", "最后", "一是", "二是", "三是",
             "firstly", "secondly", "thirdly")
GENERIC_SIGNIFICANCE = ("具有重要意义", "意义重大", "至关重要",
                        "不可或缺", "尤为重要", "不容忽视",
                        "具有重要价值", "影响深远")
GENERIC_NOUNS = ("这一发现", "该发现", "这一现象", "该现象", "这一点",
                 "上述内容", "本研究", "这一结果", "该结果", "此项研究")
VAGUE_ATTR = ("研究表明", "有研究指出", "有研究表明", "研究显示",
              "众所周知", "普遍认为", "学界认为", "已有研究",
              "studies show", "research shows", "it is well known")
OWN_DATA_ATTR = ("受访者", "参与者", "被访者", "受访对象",
                 "访谈显示", "访谈记录", "调查显示本研究", "本研究调查")
EVIDENCE_GRADE = ("I级证据", "Ⅰ级证据", "II级证据", "Ⅱ级证据",
                  "强推荐", "弱推荐", "指南推荐", "证据等级",
                  "高级别证据", "高等级证据", "高质量证据", "确凿证据",
                  "level I evidence", "strongly recommend")
NORMATIVE = ("应当", "必须", "亟需", "理应", "应该")
SOCIAL_GROUPS = ("社会", "群体", "阶层", "性别", "民族", "社区",
                 "公众", "弱势", "老年人", "青少年", "女性", "农民")
ETHICS_KEYWORDS = ("伦理", "知情同意", "伦理审批", "审查委员会",
                   "保密", "匿名", "自愿", "不伤害", "ethics",
                   "informed consent", "confidential")
PROTECTIVE_RULES = [
    (("定义为", "是指", "称为", "界定为", "defined as", "refers to"),
     "正式定义：术语界定或操作性定义"),
    (("未观察到", "未发现", "未检出", "无显著", "没有观察到",
      "not observed", "no significant"),
     "否定范围与证据限定：阴性结果的样本范围声明"),
    (("仅适用于", "仅当", "适用于", "条件下", "范围内",
      "不在本研究范围", "limited to", "only applies"),
     "适用条件与结论边界：结论的适用范围限定"),
    (("两种方法", "互证", "排序相同", "趋势一致", "consistent"),
     "测量互证：两条独立证据链的一致性声明"),
    (("伦理", "知情同意", "价值边界", "不应", "ethic"),
     "伦理或价值边界：命题的规范性约束"),
    (("在本样本", "样本量下", "局限", "证据有限", "尚不能",
      "仅观察到", "limitation"),
     "证据限定：样本与证据强度的边界声明"),
    (("旨在", "本研究提出", "命题", "假设", "hypothes"),
     "命题陈述：研究命题或论证锚点"),
]
SECTION_NAMES = (
    ("摘要", "abstract"), ("引言", "前言", "绪论", "introduction"),
    ("文献综述", "研究背景", "理论框架", "理论基础"),
    ("研究命题", "研究问题", "研究假设"),
    ("方法", "材料与方法", "研究方法", "研究设计", "调查方法",
     "实验方法", "methods", "methodology"),
    ("结果", "results"), ("讨论", "discussion"),
    ("结论", "conclusion", "conclusions"), ("局限", "limitations"),
    ("伦理", "ethics"), ("参考文献", "references", "bibliography"),
    ("致谢", "附录", "数据", "分析", "案例", "发现", "findings"))
METHODS_SECTION_KEYS = ("方法", "材料与方法", "研究方法", "研究设计",
                        "调查方法", "实验方法", "methods", "methodology")

# ---------------------------------------------------------------- regexes

SENT_RE = re.compile(r"(?<=[。！？；.!?;])\s*")
YEAR_RE = re.compile(r"(?:19|20)\d{2}")
PAREN_GROUP_RE = re.compile(r"[（(]([^）)]{1,120})[）)]")
NARRATIVE_RE = re.compile(
    r"([A-Z][A-Za-z\-']+(?:\s+et\s+al\.?)?|[\u4e00-\u9fff]{2,4}等?)"
    r"\s*[（(]((?:19|20)\d{2})[）)]")
NUMERIC_CITE_RE = re.compile(r"\[(\d+(?:\s*[-–,，]\s*\d+)*)\]")
DOI_RE = re.compile(r"10\.\d{4,9}/[^\s）)】\]，。]+")
DOI_BAD_RE = re.compile(r"10\.(?:\d{1,3}|[xX]{2,})/")
PVAL_RE = re.compile(
    r"[Pp]\s*(=|<|>|＜|＞|≤|≥)\s*(0?\.\d+|\d+(?:\.\d+)?)")
NUMBER_UNIT_RE = re.compile(
    r"\d+(?:\.\d+)?\s*(?:%|％|倍|例|mm|cm|kg|mg|g|°C|℃|分|岁|年|月|周|天)")
CI_RE = re.compile(r"95\s*%?\s*(?:CI|置信区间)|置信区间|confidence interval", re.I)
TESTSTAT_RE = re.compile(r"\b[tF]\s*=|χ|chi-square|卡方", re.I)
REF_HEADER_RE = re.compile(r"参考文献|参考资料|References|Bibliography", re.I)
REF_SPLIT_RE = re.compile(r"(?=\[\d+\])")
LATIN_NAME_RE = re.compile(r"[A-Z][A-Za-z\-']+")
CJK_RE = re.compile(r"[\u4e00-\u9fff]+")
FIGREF_RE = re.compile(r"(图|表|Figure|Table|Fig\.)\s*(\d+)", re.I)
CAPTION_RE = re.compile(r"^\s*(图|表|Figure|Table|Fig\.)\s*(\d+)", re.I)
DEF_RE = re.compile(
    r"([\u4e00-\u9fff]{2,10}|[A-Za-z][A-Za-z\- ]{2,30}?)"
    r"\s*[」』\"']?\s*(是指|定义为|界定为|称为|defined as|refers to)")
STEP_RE = re.compile(r"[（(](\d+)[）)]")
HEADING_RE = re.compile(
    r"^\s*(第[一二三四五六七八九十\d]+[章节部分]|[一二三四五六七八九十]+、|"
    r"\d+(?:\.\d+)*[.、\s])\s*\S{1,30}$")
N_VALUE_RE = re.compile(
    r"(样本量|总例数|纳入(?:患者|受试者|样本)?|受试者|患者|样本|"
    r"n)\s*(?:为|共|=|:|：)?\s*(\d+)\s*(?:例|人|名)?", re.I)
DESIGN_SENT_RE = re.compile(
    r"(本研究|本调查|本试验|本项目|本课题|该研究|此项研究)[^。；]{0,24}"
    r"(观察性|回顾性|横断面|病例对照|队列|随机对照|随机分组|双盲|"
    r"访谈|田野|问卷调查|实验研究|案例研究|质性|定性)")


def _definition_term(sent):
    """Term being defined in a sentence, robust to quotes/prefixes."""
    m = DEF_RE.search(sent or "")
    if not m:
        return ""
    term = m.group(1).strip()
    for prefix in ("本文将", "本研究将", "我们将", "本文把", "本研究把",
                   "将", "把"):
        if term.startswith(prefix) and len(term) > len(prefix) + 1:
            term = term[len(prefix):]
            break
    term = re.split(r"[，。；：、\s]", term)[-1]
    term = term.rstrip("就即便")
    return term.strip("「」『』\"'")


def _sentences(para):
    protected = para or ""
    for abbr in ("et al.", "Fig.", "fig.", "No.", "Dr.", "Mr.", "Ms.",
                 "vs.", "e.g.", "i.e.", "approx."):
        protected = protected.replace(abbr, abbr[:-1] + "\u0001")
    # Decimal points (0.08, 3.4) are not sentence boundaries.
    protected = re.sub(r"(?<=\d)\.(?=\d)", "\u0001", protected)
    return [s.replace("\u0001", ".").strip()
            for s in SENT_RE.split(protected) if s.strip()]


def _find_markers(text, lexicon):
    low = (text or "").lower()
    return [m for m in lexicon if m.lower() in low]


def _surname_key(author_text):
    """Normalize an author string to a comparable surname key."""
    t = (author_text or "").strip()
    t = re.sub(r"et\s*al\.?", "", t, flags=re.I).strip(" ,，、&;；")
    m = LATIN_NAME_RE.search(t)
    if m:
        return m.group(0).lower()
    m = CJK_RE.search(t)
    if m:
        name = m.group(0).rstrip("等")
        return name[:4]
    return ""


def _surname_match(a, b):
    if not a or not b:
        return False
    if a == b:
        return True
    if CJK_RE.fullmatch(a) and CJK_RE.fullmatch(b):
        return a[:2] == b[:2] and (a.startswith(b) or b.startswith(a)
                                   or a[:2] == b[:2])
    return False


# ---------------------------------------------------------------- references

def parse_references(paragraphs):
    """Locate and parse the manuscript reference list, if present."""
    header_idx = -1
    for i, p in enumerate(paragraphs):
        s = (p or "").strip()
        if len(s) <= 30 and REF_HEADER_RE.search(s):
            header_idx = i
            break
    entries_raw = []
    if header_idx >= 0:
        for p in paragraphs[header_idx + 1:]:
            for chunk in REF_SPLIT_RE.split(p or ""):
                chunk = chunk.strip()
                if len(chunk) >= 8:
                    entries_raw.append(chunk)
    else:
        numbered = [p for p in paragraphs
                    if re.match(r"^\s*\[\d+\]", p or "")]
        if len(numbered) >= 3:
            entries_raw = [p.strip() for p in numbered]
    entries = []
    for raw in entries_raw:
        body = re.sub(r"^\s*\[\d+\]\s*", "", raw)
        body_nodoi = DOI_RE.sub(" ", body)
        ym = YEAR_RE.search(body_nodoi)
        year = int(ym.group(0)) if ym else None
        head = body_nodoi[:ym.start()] if ym else body_nodoi[:40]
        surname = _surname_key(head)
        entries.append({"raw": raw[:160], "surname": surname,
                        "year": year,
                        "doi": (DOI_RE.search(body).group(0)
                                if DOI_RE.search(body) else "")})
    return {"found": bool(entries), "entries": entries,
            "count": len(entries)}


def extract_citations(sentence):
    """All citations in a sentence: author-year, numeric, DOI."""
    text = sentence or ""
    cites, seen = [], set()
    for gm in PAREN_GROUP_RE.finditer(text):
        group = gm.group(1)
        if not YEAR_RE.search(group):
            continue
        for part in re.split(r"[；;]", group):
            ym = YEAR_RE.search(part)
            if not ym:
                continue
            author = part[:ym.start()]
            surname = _surname_key(author)
            if not surname:
                continue
            key = (surname, int(ym.group(0)))
            if key in seen:
                continue
            seen.add(key)
            cites.append({"kind": "author_year", "raw": part.strip(),
                          "author": author.strip().strip(" ,，"),
                          "surname": surname, "year": int(ym.group(0))})
    for nm in NARRATIVE_RE.finditer(text):
        surname = _surname_key(nm.group(1))
        year = int(nm.group(2))
        key = (surname, year)
        if surname and key not in seen:
            seen.add(key)
            cites.append({"kind": "author_year", "raw": nm.group(0),
                          "author": nm.group(1), "surname": surname,
                          "year": year})
    for num in NUMERIC_CITE_RE.finditer(text):
        ids = []
        for tok in re.split(r"[,，]", num.group(1)):
            tok = tok.strip()
            rm = re.match(r"(\d+)\s*[-–]\s*(\d+)$", tok)
            if rm:
                lo, hi = int(rm.group(1)), int(rm.group(2))
                if 0 < hi - lo <= 50:
                    ids.extend(range(lo, hi + 1))
            elif tok.isdigit():
                ids.append(int(tok))
        for i in ids:
            key = ("num", i)
            if key not in seen:
                seen.add(key)
                cites.append({"kind": "numeric", "raw": f"[{i}]",
                              "numeric_id": i})
    for dm in DOI_RE.finditer(text):
        cites.append({"kind": "doi", "raw": dm.group(0), "doi": dm.group(0)})
    for bm in DOI_BAD_RE.finditer(text):
        cites.append({"kind": "doi_malformed", "raw": bm.group(0)})
    return cites


def _check_citations(cites, refs):
    """Return (signals, findings) for the citation check."""
    signals, findings = [], []
    entries = refs["entries"]
    for cit in cites:
        if cit["kind"] == "doi_malformed":
            signals.append({
                "code": "doi_malformed",
                "risk": "fabricated_or_unverifiable_citation",
                "severity": "S2", "confidence": "high", "kind": "hard",
                "element": cit["raw"],
                "detail": f"DOI 格式异常（{cit['raw']}…），引用不可核实"})
            findings.append(f"DOI 格式异常：{cit['raw']}…")
            continue
        if cit["kind"] == "doi":
            findings.append(f"DOI {cit['doi']} 格式合法")
            continue
        if cit["kind"] == "numeric":
            n = cit["numeric_id"]
            if refs["found"]:
                if n > refs["count"]:
                    signals.append({
                        "code": "numeric_citation_out_of_range",
                        "risk": "fabricated_or_unverifiable_citation",
                        "severity": "S3", "confidence": "high",
                        "kind": "hard", "element": f"[{n}]",
                        "detail": (f"引用编号 [{n}] 超出参考文献表条目数"
                                   f"（共 {refs['count']} 条），无对应条目")})
                    findings.append(f"[{n}] 超出参考文献表条目数 {refs['count']}")
                else:
                    findings.append(f"[{n}] 在参考文献表范围内")
            else:
                signals.append({
                    "code": "citation_no_reflist",
                    "risk": "fabricated_or_unverifiable_citation",
                    "severity": "S2", "confidence": "medium",
                    "kind": "hard", "element": f"[{n}]",
                    "detail": (f"编号引用 [{n}]：所给材料未检出参考文献表，"
                               "无从对应核实")})
                findings.append(f"[{n}] 无参考文献表可对应")
            continue
        # author-year
        year, surname = cit["year"], cit["surname"]
        label = f"{cit['author']} {year}".strip()
        if year > CURRENT_YEAR:
            signals.append({
                "code": "citation_future_year",
                "risk": "fabricated_or_unverifiable_citation",
                "severity": "S3", "confidence": "high", "kind": "hard",
                "element": label,
                "detail": (f"引用「{label}」年份 {year} 为未来年份"
                           f"（当前 {CURRENT_YEAR}），引用不可核实")})
            findings.append(f"「{label}」为未来年份引用")
            continue
        if refs["found"]:
            exact = [e for e in entries
                     if _surname_match(surname, e["surname"])
                     and e["year"] == year]
            lenient = [e for e in entries
                       if e["year"] == year and surname
                       and surname in (e["raw"] or "").lower()]
            same_author = [e for e in entries
                           if _surname_match(surname, e["surname"])]
            if exact or lenient:
                hit = (exact or lenient)[0]
                findings.append(
                    f"「{label}」与参考文献表条目对应（「{hit['raw'][:60]}」）")
            elif same_author and any(
                    e["year"] and abs(e["year"] - year) == 1
                    for e in same_author):
                signals.append({
                    "code": "citation_year_off_by_one",
                    "risk": "fabricated_or_unverifiable_citation",
                    "severity": "S1", "confidence": "low",
                    "kind": "conflict", "element": label,
                    "detail": (f"引用「{label}」作者在参考文献表中存在，"
                               f"但年份相差 1 年（表中 "
                               f"{[e['year'] for e in same_author]}），"
                               "疑笔误或张冠李戴，待复核")})
                findings.append(f"「{label}」年份与参考文献表相差 1 年")
            else:
                signals.append({
                    "code": "citation_not_in_reflist",
                    "risk": "fabricated_or_unverifiable_citation",
                    "severity": "S3", "confidence": "high",
                    "kind": "hard", "element": label,
                    "detail": (f"引用「{label}」在稿内参考文献表"
                               f"（共 {refs['count']} 条）中无对应条目，"
                               "引用不可核实")})
                findings.append(f"「{label}」参考文献表无对应条目")
        else:
            signals.append({
                "code": "citation_no_reflist",
                "risk": "fabricated_or_unverifiable_citation",
                "severity": "S2", "confidence": "medium", "kind": "hard",
                "element": label,
                "detail": (f"引用「{label}」：所给材料未检出参考文献表，"
                           "无从对应核实")})
            findings.append(f"「{label}」无参考文献表可对应")
    return signals, findings


# ---------------------------------------------------------------- doc context

def _section_of(paragraphs):
    """Map paragraph index -> nearest preceding section label."""
    sections, current = [], "正文"
    for p in paragraphs:
        s = (p or "").strip()
        if s and len(s) <= 40:
            low = s.lower()
            named = ""
            for group in SECTION_NAMES:
                for name in group:
                    if name in low:
                        named = name
                        break
                if named:
                    break
            if named and (HEADING_RE.match(s) or len(s) <= 20):
                current = named
            elif HEADING_RE.match(s):
                current = s[:30]
        sections.append(current)
    return sections


def _is_methods_section(label):
    low = (label or "").lower()
    return any(k in low for k in METHODS_SECTION_KEYS)


def build_doc_context(paragraphs, extra_texts=None):
    """Document-level context map mined from manuscript + case notes."""
    paragraphs = paragraphs or []
    sections = _section_of(paragraphs)
    all_paras = list(paragraphs)
    extra_paras = []
    for t in (extra_texts or []):
        for p in str(t).splitlines():
            if p.strip():
                extra_paras.append(p.strip())
    refs = parse_references(all_paras)

    def scan_design(paras, sec_list, source):
        obs, rct, qual = [], [], []
        for i, p in enumerate(paras):
            sec = sec_list[i] if sec_list and i < len(sec_list) else ""
            authoritative_ctx = _is_methods_section(sec) or \
                source == "case_notes"
            for sent in _sentences(p):
                is_design_sent = bool(DESIGN_SENT_RE.search(sent))
                low = sent.lower()
                for lex, bucket in ((OBS_STRONG, obs), (RCT_STRONG, rct),
                                    (QUAL_STRONG, qual)):
                    for m in lex:
                        pos = low.find(m.lower())
                        if pos < 0:
                            continue
                        # Negated mentions ("未进行随机分组") do not
                        # assert the design.
                        before = sent[max(0, pos - 5):pos]
                        if any(n in before for n in
                               ("未", "非", "没有", "不", "无")):
                            continue
                        bucket.append({
                            "marker": m, "paragraph": i,
                            "section": sec, "source": source,
                            "authoritative": bool(authoritative_ctx
                                                  or is_design_sent),
                            "quote": sent[:120]})
        return obs, rct, qual

    obs, rct, qual = scan_design(all_paras, sections, "manuscript")
    if extra_paras:
        o2, r2, q2 = scan_design(extra_paras, None, "case_notes")
        obs += o2
        rct += r2
        qual += q2
    obs_auth = [o for o in obs if o["authoritative"]]
    rct_auth = [r for r in rct if r["authoritative"]]
    qual_auth = [q for q in qual if q["authoritative"]]

    ethics, propositions, limitations, inclusions = [], [], [], []
    definitions, captions = {}, {"图": set(), "表": set()}
    numeric_registry = {}
    for i, p in enumerate(all_paras):
        for sent in _sentences(p):
            if _find_markers(sent, ETHICS_KEYWORDS):
                ethics.append({"paragraph": i, "quote": sent[:140]})
            if any(w in sent for w in ("命题", "研究问题", "研究假设",
                                       "旨在探讨", "旨在考察")):
                propositions.append({"paragraph": i, "quote": sent[:140]})
            if _find_markers(sent, LIMITATION_MARKERS):
                limitations.append({"paragraph": i, "quote": sent[:140]})
            if INCLUSION_RE.search(sent):
                inclusions.append({"paragraph": i, "quote": sent[:140]})
            if DEF_RE.search(sent):
                term = _definition_term(sent)
                if 2 <= len(term) <= 14 and term not in definitions:
                    definitions[term] = {"paragraph": i,
                                         "quote": sent[:160]}
            for nm in N_VALUE_RE.finditer(sent):
                label = nm.group(1).lower()
                label = "样本量" if label in ("n", "样本", "样本量") else label
                numeric_registry.setdefault(label, []).append(
                    {"value": int(nm.group(2)), "paragraph": i,
                     "quote": sent[:120]})
        cm = CAPTION_RE.match((p or "").strip())
        if cm:
            rest = (p or "").strip()[cm.end():].lstrip(" ：:．.、")
            # "图2显示…" is a body reference, not a caption.
            if not rest.startswith(("显示", "表明", "指出", "可见", "为",
                                    "中", "呈现", "shows", "show")):
                kind = "图" if cm.group(1) in ("图", "Figure", "Fig.") else "表"
                captions[kind].add(int(cm.group(2)))
    numeric_conflicts = {}
    for label, vals in numeric_registry.items():
        distinct = sorted({v["value"] for v in vals})
        if len(distinct) > 1:
            numeric_conflicts[label] = vals
    return {
        "sections": sections, "refs": refs,
        "obs": obs, "rct": rct, "qual": qual,
        "obs_auth": obs_auth, "rct_auth": rct_auth,
        "qual_auth": qual_auth,
        "ethics": ethics[:8], "propositions": propositions[:8],
        "limitations": limitations[:8], "inclusions": inclusions[:8],
        "definitions": definitions,
        "captions": {k: sorted(v) for k, v in captions.items()},
        "numeric_registry": numeric_registry,
        "numeric_conflicts": numeric_conflicts,
    }


def _window(cand, paragraphs):
    """Candidate sentence ±2 sentences within its paragraph."""
    pi = cand.get("paragraph_index", -1)
    sent = cand.get("sentence", "") or ""
    if 0 <= pi < len(paragraphs):
        sents = _sentences(paragraphs[pi])
        for i, s in enumerate(sents):
            if sent and (s == sent or sent[:24] in s or s[:24] in sent):
                return sents[max(0, i - 2):i + 3]
        if sents:
            return sents[:5]
    win = [x for x in (cand.get("prev_sentence", ""), sent,
                       cand.get("next_sentence", "")) if x]
    return win or ([sent] if sent else [])


def _section_texts(ctx, paragraphs, label):
    return [paragraphs[i] for i, s in enumerate(ctx["sections"])
            if s == label]


def _protective(sentence, ctx, cand):
    sent = sentence or ""
    for words, label in PROTECTIVE_RULES:
        if any(w in sent for w in words):
            return label
    if re.search(r"（\d+）|\(\d+\)", sent) and \
            len(STEP_RE.findall(sent)) >= 2:
        return "方法步骤或顺序：编号/序列承载操作顺序"
    if _find_markers(sent, NEGATIVE_RESULT):
        return "否定范围与证据限定：阴性结果的样本范围声明"
    pi = cand.get("paragraph_index", -1)
    sec = ctx["sections"][pi] if 0 <= pi < len(ctx["sections"]) else ""
    if "伦理" in sec or "ethic" in sec:
        return "伦理或价值边界：命题的规范性约束"
    for term, d in ctx["definitions"].items():
        if term in sent and d["paragraph"] == pi:
            return "正式定义：术语界定或操作性定义"
    return ""


def _zero_information(sentence):
    """Sentence carries only packaging/generic wording, no content."""
    s = sentence or ""
    residue = s
    for lex in (EMPHASIS, TRANSITIONS, HEDGES, SCAFFOLDS,
                GENERIC_SIGNIFICANCE, GENERIC_NOUNS):
        for w in lex:
            residue = residue.replace(w, "")
    residue = re.sub(r"[\s，。；：、,.!?！？;:'\"“”‘’（）()\[\]【】\-—/\\]",
                     "", residue)
    if NUMBER_UNIT_RE.search(s) or extract_citations(s):
        return False
    if len(residue) <= 8:
        return True
    # Generic significance claim with no specific proposition.
    if _find_markers(s, GENERIC_SIGNIFICANCE) and len(residue) <= 16:
        return True
    return False


# ---------------------------------------------------------------- analysis

def analyze_candidate(cand, paragraphs, ctx, manuscript_text):
    sent = cand.get("sentence", "") or cand.get("span", "") or ""
    pi = cand.get("paragraph_index", -1)
    section = ctx["sections"][pi] if 0 <= pi < len(ctx["sections"]) else ""
    win = _window(cand, paragraphs)
    win_text = " ".join(win)
    signals, findings = [], []
    checks = {}
    keep_evidence = []  # evidence supporting 应保留 (two-sided argument)

    protective = _protective(sent, ctx, cand)
    negative_result = bool(_find_markers(sent, NEGATIVE_RESULT))
    if protective:
        keep_evidence.append(f"承担保护性功能：{protective}")
    limiters_win = _find_markers(win_text, LIMITERS)
    if limiters_win:
        keep_evidence.append(f"语境含限定语「{limiters_win[0]}」")

    # --- citation check
    cites = extract_citations(sent)
    c_sig, c_find = _check_citations(cites, ctx["refs"])
    signals.extend(c_sig)
    checks["citation"] = {
        "citations_found": [c["raw"] for c in cites],
        "reflist_found": ctx["refs"]["found"],
        "reflist_entries": ctx["refs"]["count"],
        "findings": c_find}
    findings.extend(c_find)
    if cites and not c_sig:
        keep_evidence.append("句内引用经参考文献表对应核验无异常")
    vague = _find_markers(sent, VAGUE_ATTR)
    if vague and any(w in sent for w in OWN_DATA_ATTR):
        findings.append(f"归因「{vague[0]}」指向本研究自身材料，非模糊归因")
        keep_evidence.append("归因指向本研究自身访谈/调查材料，来源可回查")
        vague = []
    if vague and not cites:
        signals.append({
            "code": "vague_attribution_no_citation",
            "risk": "fabricated_or_unverifiable_citation",
            "severity": "S2", "confidence": "medium", "kind": "hard",
            "element": vague[0],
            "detail": (f"模糊归因「{vague[0]}」句内无任何引用标记，"
                       "来源不可核实")})
        findings.append(f"模糊归因「{vague[0]}」无引用")

    # --- causal wording vs authoritative design
    causal = _find_markers(sent, CAUSAL_VERBS)
    strong_causal = _find_markers(sent, STRONG_CAUSAL)
    hedged_causal = bool(causal) and any(
        sent.find(h) >= 0 and sent.find(h) < min(
            (sent.find(c) for c in causal if sent.find(c) >= 0),
            default=10 ** 9) + 8
        for h in CAUSAL_HEDGES if sent.find(h) >= 0)
    obs_auth, rct_auth, qual_auth = (ctx["obs_auth"], ctx["rct_auth"],
                                     ctx["qual_auth"])
    checks["design"] = {
        "causal_verbs": causal, "hedged_causal": hedged_causal,
        "observational_authoritative": obs_auth[:4],
        "rct_authoritative": rct_auth[:4],
        "qualitative_authoritative": qual_auth[:4],
        "candidate_section": section}
    if causal:
        if obs_auth and not rct_auth:
            loc = obs_auth[0]
            if hedged_causal:
                signals.append({
                    "code": "causal_hedged_observational",
                    "risk": "causal_overreach", "severity": "S1",
                    "confidence": "low", "kind": "conflict",
                    "element": causal[0],
                    "detail": (f"因果措辞「{causal[0]}」带对冲，稿内设计自述"
                               f"为「{loc['marker']}」（段 {loc['paragraph']}："
                               f"「{loc['quote'][:60]}」），是否越界待复核")})
                findings.append("对冲因果措辞遇观察性设计，待复核")
            else:
                signals.append({
                    "code": "causal_overreach",
                    "risk": "causal_overreach", "severity": "S3",
                    "confidence": "high", "kind": "hard",
                    "element": "/".join(causal[:3]),
                    "detail": (f"因果措辞「{'/'.join(causal[:3])}」，而稿内"
                               f"设计自述为「{loc['marker']}」（段 "
                               f"{loc['paragraph']}："
                               f"「{loc['quote'][:60]}」），观察性材料"
                               "不支持因果断言")})
                findings.append(
                    f"因果措辞遇观察性设计自述（段 {loc['paragraph']}）")
        elif rct_auth and not obs_auth:
            keep_evidence.append(
                f"因果措辞有随机对照设计自述支持（段 "
                f"{rct_auth[0]['paragraph']}「{rct_auth[0]['marker']}」）")
            findings.append("因果措辞有随机对照设计依据")
        elif obs_auth and rct_auth:
            signals.append({
                "code": "causal_design_mixed",
                "risk": "causal_overreach", "severity": "S1",
                "confidence": "low", "kind": "conflict",
                "element": causal[0],
                "detail": ("因果措辞存在，稿内同时检出观察性与随机对照"
                           "设计自述，候选所属子研究的设计归属待复核")})
            findings.append("设计自述混杂，待复核")
        elif qual_auth:
            loc = qual_auth[0]
            if strong_causal:
                signals.append({
                    "code": "causal_overreach_qualitative",
                    "risk": "causal_overreach", "severity": "S2",
                    "confidence": "medium", "kind": "hard",
                    "element": "/".join(strong_causal[:2]),
                    "detail": (f"强因果断言「{'/'.join(strong_causal[:2])}」，"
                               f"而稿内设计自述为质性研究「{loc['marker']}」"
                               f"（段 {loc['paragraph']}），质性材料不支持"
                               "证实级因果断言")})
                findings.append("强因果断言遇质性设计")
            else:
                signals.append({
                    "code": "causal_qualitative_review",
                    "risk": "causal_overreach", "severity": "S1",
                    "confidence": "low", "kind": "conflict",
                    "element": causal[0],
                    "detail": (f"因果措辞「{causal[0]}」存在，稿内为质性设计"
                               f"「{loc['marker']}」，过程性因果表述是否"
                               "成立待复核")})
                findings.append("因果措辞遇质性设计，待复核")
        else:
            if not hedged_causal:
                signals.append({
                    "code": "causal_design_unknown",
                    "risk": "causal_overreach", "severity": "S1",
                    "confidence": "low", "kind": "conflict",
                    "element": causal[0],
                    "detail": (f"因果措辞「{causal[0]}」存在，但所给材料未"
                               "检出权威设计自述，是否越界待复核")})
                findings.append("因果措辞遇设计不明，待复核")
            else:
                findings.append("对冲因果措辞，设计未明但对冲在场")
                keep_evidence.append("因果措辞带对冲限定")

    # --- logic break: strong conclusion + confound acknowledgment nearby
    ext_text = " ".join(
        paragraphs[j] for j in (pi - 1, pi, pi + 1)
        if 0 <= j < len(paragraphs)) or win_text
    strong = _find_markers(sent, STRONG_CONCLUSION)
    ack = _find_markers(ext_text, CONFOUND_ACK)
    if BASELINE_DIFF_RE.search(ext_text) and "基线差异" not in ack:
        ack = ack + ["基线差异"]
    checks["logic"] = {"strong_conclusion": strong,
                       "confound_acknowledgment": ack}
    if strong and ack and causal:
        signals.append({
            "code": "logic_break", "risk": "logic_break",
            "severity": "S2", "confidence": "medium", "kind": "hard",
            "element": strong[0],
            "detail": (f"强结论措辞「{strong[0]}」与邻近语境承认的"
                       f"「{ack[0]}」并存，承认混杂/局限后仍下因果定论")})
        findings.append(f"强结论与「{ack[0]}」承认并存")

    # --- scope of generalization / prescription
    universal = _find_markers(sent, UNIVERSAL_POP)
    generic_univ = _find_markers(sent, UNIVERSAL_GENERIC)
    effect = _find_markers(sent, EFFECT_WORDS)
    inclusion = ctx["inclusions"]
    checks["scope"] = {"universal_markers": universal or generic_univ,
                       "effect_words": effect,
                       "limiters_in_window": limiters_win,
                       "inclusion_statements": inclusion[:3]}
    if (universal or (generic_univ and
                      (effect or PRESCRIPTION_RE.search(sent)))) \
            and not limiters_win:
        marker = (universal or generic_univ)[0]
        detail = f"全称推广措辞「{marker}」且句窗内无限量限定"
        if inclusion:
            detail += (f"，稿内纳入/样本自述明显更窄（段 "
                       f"{inclusion[0]['paragraph']}："
                       f"「{inclusion[0]['quote'][:50]}」）")
        else:
            detail += "，结论范围超出所给证据"
        signals.append({
            "code": "scope_generalization",
            "risk": "scope_generalization", "severity": "S2",
            "confidence": "high" if inclusion else "medium",
            "kind": "hard", "element": marker, "detail": detail})
        findings.append(f"全称推广「{marker}」无限量限定")
    presc = PRESCRIPTION_RE.search(sent)
    if presc:
        sample_limited = bool(ctx["inclusions"] or ctx["limitations"]
                              or ctx["numeric_registry"]) or any(
            w in (manuscript_text or "")
            for w in ("样本", "样地", "受访者", "调查对象", "样方"))
        univ_scope = bool(universal or generic_univ) or any(
            w in sent for w in ("全面", "普遍", "全国", "各地"))
        if (obs_auth or qual_auth) and not rct_auth:
            signals.append({
                "code": "prescription_overreach",
                "risk": "scope_generalization", "severity": "S2",
                "confidence": "medium", "kind": "hard",
                "element": presc.group(0),
                "detail": (f"管理/应用处方措辞「{presc.group(0)}」由观察性"
                           "材料推出，处方强度超出证据层级")})
            findings.append("观察性材料推出强处方")
        elif univ_scope and sample_limited and not rct_auth:
            signals.append({
                "code": "prescription_overreach",
                "risk": "scope_generalization", "severity": "S2",
                "confidence": "medium", "kind": "hard",
                "element": presc.group(0),
                "detail": (f"处方措辞「{presc.group(0)}」带全称范围，"
                           "而稿内样本自述有限（样本/样地/受访者），"
                           "处方范围超出样本可支持的范围")})
            findings.append("全称处方超出有限样本范围")
        elif not rct_auth and not obs_auth and not qual_auth:
            signals.append({
                "code": "prescription_design_unknown",
                "risk": "scope_generalization", "severity": "S1",
                "confidence": "low", "kind": "conflict",
                "element": presc.group(0),
                "detail": (f"处方措辞「{presc.group(0)}」存在，设计依据未在"
                           "所给材料中明确，待复核")})
            findings.append("处方措辞遇设计不明，待复核")
    abs_eff = _find_markers(sent, ABSOLUTE_EFFICACY)
    if abs_eff:
        signals.append({
            "code": "absolute_efficacy", "risk": "scope_generalization",
            "severity": "S2", "confidence": "medium", "kind": "hard",
            "element": abs_eff[0],
            "detail": f"绝对化疗效断言「{abs_eff[0]}」超出可支持的证据表述"})
        findings.append(f"绝对化疗效断言「{abs_eff[0]}」")

    # --- significance / p-value consistency
    pvals = []
    for pm in PVAL_RE.finditer(win_text):
        op, val = pm.group(1), float(pm.group(2))
        pvals.append({"raw": pm.group(0), "op": op, "value": val})
    claim_sig = bool(re.search(r"(?<!无)(?<!未)(?<!不)显著", win_text)) \
        or "significantly" in win_text.lower()
    claim_nonsig = bool(re.search(
        r"无显著|未达显著|不显著|差异无统计学意义|无统计学意义|"
        r"不存在显著|未观察到[^。]{0,24}显著|未发现[^。]{0,24}显著|"
        r"未见[^。]{0,16}显著|not significant", win_text, re.I))
    checks["significance"] = {
        "p_values": pvals,
        "claim": ("nonsignificant" if claim_nonsig else
                  "significant" if claim_sig else "none")}
    for pv in pvals:
        nonsig_p = (pv["op"] in ("=", "＞", ">", "≥") and pv["value"] >= 0.05)
        sig_p = (pv["op"] in ("<", "＜", "≤") and pv["value"] <= 0.05) \
            or (pv["op"] == "=" and pv["value"] < 0.05)
        if claim_sig and not claim_nonsig and nonsig_p:
            signals.append({
                "code": "significance_contradiction",
                "risk": "factual_error", "severity": "S3",
                "confidence": "high", "kind": "hard",
                "element": pv["raw"],
                "detail": (f"声称「显著」但邻近报告 {pv['raw']}（≥0.05），"
                           "显著性断言与统计量矛盾")})
            findings.append(f"「显著」与 {pv['raw']} 矛盾")
            break
        if claim_nonsig and sig_p:
            signals.append({
                "code": "significance_contradiction",
                "risk": "factual_error", "severity": "S3",
                "confidence": "high", "kind": "hard",
                "element": pv["raw"],
                "detail": (f"声称无显著差异但邻近报告 {pv['raw']}（<0.05），"
                           "阴性断言与统计量矛盾")})
            findings.append(f"「无显著差异」与 {pv['raw']} 矛盾")
            break

    # --- comparison baseline (tiered; negative results exempt)
    comp = _find_markers(sent, COMPARISON_MARKERS)
    if COMPARATIVE_RE.search(sent):
        comp = comp + ["比…高/低（比较结构）"]
    _cite_hard_codes = {"doi_malformed", "numeric_citation_out_of_range",
                        "citation_no_reflist", "citation_future_year",
                        "citation_not_in_reflist"}
    cite_bad = any(s["code"] in _cite_hard_codes for s in c_sig)

    def baseline_in(text):
        ev = []
        if NUMBER_UNIT_RE.search(text):
            ev.append("数值")
        if PVAL_RE.search(text):
            ev.append("p 值")
        if CI_RE.search(text):
            ev.append("置信区间")
        if TESTSTAT_RE.search(text):
            ev.append("检验统计量")
        for fm in FIGREF_RE.finditer(text):
            kind = "图" if fm.group(1) in ("图", "Figure", "Fig.") else "表"
            if int(fm.group(2)) in ctx["captions"].get(kind, []):
                ev.append(f"{kind}{fm.group(2)}（图注/表注在稿内）")
        return ev

    baseline_tier, baseline_ev = "", baseline_in(win_text)
    if baseline_ev:
        baseline_tier = "句窗"
    if not baseline_ev and section:
        sec_ev = baseline_in(" ".join(
            _section_texts(ctx, paragraphs, section)))
        if sec_ev:
            baseline_tier, baseline_ev = "本节", sec_ev
    if not baseline_ev:
        doc_ev = baseline_in(manuscript_text)
        subj = [w for w in ("处理组", "对照组", "治疗组", "干预组",
                            "实验组", "生物量", "评分", "发生率")
                if w in sent]
        if doc_ev and subj and any(
                w in s and NUMBER_UNIT_RE.search(s)
                for w in subj for s in _sentences(manuscript_text)):
            baseline_tier, baseline_ev = "全稿（同比较对象数值结果）", doc_ev
    if cites and not cite_bad and baseline_tier == "":
        baseline_tier, baseline_ev = "句窗", ["引用（已核验对应）"]
    elif cites and not cite_bad:
        baseline_ev = baseline_ev + ["引用（已核验对应）"]
    data_ctx = _find_markers(win_text, DATA_CONTEXT)
    checks["baseline"] = {"comparison_markers": comp,
                          "negative_result_exempt": negative_result,
                          "baseline_tier": baseline_tier,
                          "baseline_evidence": baseline_ev,
                          "data_context": data_ctx[:4]}
    if comp and negative_result:
        findings.append("阴性结果陈述：无正向基线属正常，基线核查豁免"
                        "（仅查显著性一致性）")
        keep_evidence.append("阴性结果的否定范围声明，不以正向基线苛求")
    elif comp and not baseline_ev:
        if data_ctx:
            signals.append({
                "code": "missing_baseline", "risk": "missing_baseline",
                "severity": "S2", "confidence": "medium", "kind": "hard",
                "element": comp[0],
                "detail": (f"比较/程度表述「{comp[0]}」在句窗、本节与全稿"
                           "同对象数值结果中均无数值、检验、图注或已核验"
                           "引用基线，排序/显著断言无支撑")})
            findings.append(f"比较表述「{comp[0]}」三层基线均未检出")
        else:
            signals.append({
                "code": "comparison_no_baseline_no_data",
                "risk": "missing_baseline", "severity": "S1",
                "confidence": "low", "kind": "conflict",
                "element": comp[0],
                "detail": (f"比较/排序表述「{comp[0]}」无基线，语境未见"
                           "数据锚点，属价值排序抑或数据断言待复核")})
            findings.append(f"比较表述「{comp[0]}」无基线且无数据语境，待复核")
    elif comp and baseline_ev:
        keep_evidence.append(
            f"比较表述有{baseline_tier}基线支撑（{'、'.join(baseline_ev[:3])}）")

    # --- evidence-grade claims need citation support
    grade_claims = _find_markers(sent, EVIDENCE_GRADE)
    if grade_claims and not (cites and not cite_bad):
        signals.append({
            "code": "evidence_grade_unsupported",
            "risk": "missing_baseline", "severity": "S2",
            "confidence": "medium", "kind": "hard",
            "element": grade_claims[0],
            "detail": (f"证据等级/推荐强度断言「{grade_claims[0]}」句内无"
                       "可核验引用支撑，等级主张无从回查")})
        findings.append(f"证据等级断言「{grade_claims[0]}」无引用支撑")
    checks["evidence_grade"] = {"claims": grade_claims}

    # --- figure/table reference integrity
    figrefs = [(("图" if m.group(1) in ("图", "Figure", "Fig.") else "表"),
                int(m.group(2))) for m in FIGREF_RE.finditer(sent)]
    fig_findings = []
    for kind, num in figrefs:
        if num in ctx["captions"].get(kind, []):
            fig_findings.append(f"{kind}{num} 图注/表注在稿内")
        elif ctx["captions"].get(kind):
            signals.append({
                "code": "figure_reference_missing",
                "risk": "factual_error", "severity": "S2",
                "confidence": "medium", "kind": "hard",
                "element": f"{kind}{num}",
                "detail": (f"候选引用「{kind}{num}」，但稿内{kind}注仅有"
                           f"{ctx['captions'][kind]}，所引{kind}不存在")})
            fig_findings.append(f"{kind}{num} 在稿内无对应{kind}注")
        else:
            signals.append({
                "code": "figure_reference_unverifiable",
                "risk": "factual_error", "severity": "S1",
                "confidence": "low", "kind": "conflict",
                "element": f"{kind}{num}",
                "detail": (f"候选引用「{kind}{num}」，所给材料未检出任何"
                           f"{kind}注（可能提取丢失），待复核")})
            fig_findings.append(f"{kind}{num} 无{kind}注可核，待复核")
    checks["figure_reference"] = {"refs": [f"{k}{n}" for k, n in figrefs],
                                  "captions": ctx["captions"],
                                  "findings": fig_findings}
    findings.extend(fig_findings)

    # --- numeric consistency across the document
    num_findings = []
    for label, vals in ctx["numeric_conflicts"].items():
        cand_vals = [v for v in vals if v["paragraph"] == pi]
        if not cand_vals:
            continue
        others = [v for v in vals if v["paragraph"] != pi]
        if others:
            signals.append({
                "code": "numeric_inconsistency",
                "risk": "factual_error", "severity": "S2",
                "confidence": "medium", "kind": "hard",
                "element": f"{label}={cand_vals[0]['value']}",
                "detail": (f"「{label}」数值稿内不一致：本段为 "
                           f"{cand_vals[0]['value']}，段 "
                           f"{others[0]['paragraph']} 为 "
                           f"{others[0]['value']}（「{others[0]['quote'][:50]}」）")})
            num_findings.append(f"{label} 数值跨段冲突")
    checks["numeric_consistency"] = {
        "conflicts_in_doc": list(ctx["numeric_conflicts"].keys()),
        "findings": num_findings}
    findings.extend(num_findings)

    # --- term redefinition drift
    drift_findings = []
    if DEF_RE.search(sent):
        term = _definition_term(sent)
        reg = ctx["definitions"].get(term)
        if reg and reg["paragraph"] != pi:
            def_chars = "".join(CJK_RE.findall(reg["quote"])).replace(term, "")
            cand_chars = "".join(CJK_RE.findall(sent)).replace(term, "")
            def_bi = {def_chars[i:i + 2] for i in range(len(def_chars) - 1)}
            cand_bi = {cand_chars[i:i + 2]
                       for i in range(len(cand_chars) - 1)}
            overlap = len(def_bi & cand_bi)
            if overlap <= 1:
                signals.append({
                    "code": "term_redefinition_drift",
                    "risk": "logic_break", "severity": "S2",
                    # Exact term + zero content overlap with the
                    # registered definition is strong evidence.
                    "confidence": "high" if overlap == 0 else "medium",
                    "kind": "hard",
                    "element": term,
                    "detail": (f"术语「{term}」在此处重新界定，与段 "
                               f"{reg['paragraph']} 的原定义"
                               f"（「{reg['quote'][:50]}」）内容不一致，"
                               "术语漂移")})
                drift_findings.append(f"术语「{term}」重定义漂移")
    checks["term_drift"] = {"definitions_registered": len(ctx["definitions"]),
                            "findings": drift_findings}
    findings.extend(drift_findings)

    # --- step-sequence integrity (full sequence visible in paragraph)
    step_findings = []
    if 0 <= pi < len(paragraphs):
        steps = [int(x) for x in STEP_RE.findall(paragraphs[pi])]
        if len(steps) >= 3 and steps != list(range(1, len(steps) + 1)):
            signals.append({
                "code": "step_sequence_broken",
                "risk": "logic_break", "severity": "S2",
                "confidence": "medium", "kind": "hard",
                "element": "".join(f"（{s}）" for s in steps[:6]),
                "detail": (f"本段编号序列为 {steps}，非从 1 起的连续递增，"
                           "步骤顺序信息损坏")})
            step_findings.append(f"编号序列 {steps} 非连续递增")
    checks["step_sequence"] = {"findings": step_findings}
    findings.extend(step_findings)

    # --- value prescription vs stated ethics boundary
    normative = _find_markers(sent, NORMATIVE)
    social = _find_markers(sent, SOCIAL_GROUPS)
    if normative and social and ctx["ethics"]:
        ethics_text = " ".join(e["quote"] for e in ctx["ethics"])
        strong_boundary = any(w in ethics_text for w in
                              ("不应", "不得", "价值选择", "伦理边界",
                               "干预", "自主", "强制")) or \
            any(w in sent for w in ("强制", "必须"))
        if strong_boundary:
            signals.append({
                "code": "value_prescription_vs_ethics",
                "risk": "scope_generalization", "severity": "S2",
                "confidence": "medium", "kind": "hard",
                "element": f"{normative[0]}…{social[0]}",
                "detail": (f"价值处方措辞「{normative[0]}」指向社会群体"
                           f"「{social[0]}」，与稿内伦理边界自述（段 "
                           f"{ctx['ethics'][0]['paragraph']}："
                           f"「{ctx['ethics'][0]['quote'][:50]}」）直接"
                           "冲突：处方越过了作者自述的伦理/价值边界")})
            findings.append("价值处方与自述伦理边界冲突")
        else:
            signals.append({
                "code": "value_prescription_vs_ethics",
                "risk": "scope_generalization", "severity": "S1",
                "confidence": "low", "kind": "conflict",
                "element": f"{normative[0]}…{social[0]}",
                "detail": (f"价值处方措辞「{normative[0]}」指向社会群体"
                           f"「{social[0]}」，稿内另有伦理自述（段 "
                           f"{ctx['ethics'][0]['paragraph']}："
                           f"「{ctx['ethics'][0]['quote'][:50]}」），处方与"
                           "伦理边界是否冲突待复核")})
            findings.append("价值处方与伦理边界关系待复核")
    checks["value_ethics"] = {"normative": normative, "social_groups": social,
                              "ethics_statements": ctx["ethics"][:3]}

    # --- disclosure
    safety = _find_markers(sent, SAFETY_ASSERT)
    qualifier = _find_markers(sent, SAFETY_QUALIFIER)
    has_limitation = bool(ctx["limitations"])
    checks["disclosure"] = {"safety_assertion": safety,
                            "qualifier": qualifier,
                            "manuscript_has_limitation": has_limitation}
    if safety and not qualifier and not has_limitation:
        signals.append({
            "code": "disclosure_missing", "risk": "disclosure_missing",
            "severity": "S2", "confidence": "medium", "kind": "hard",
            "element": safety[0],
            "detail": (f"安全性断言「{safety[0]}」无样本/时段限定，且全稿未"
                       "检出局限披露，安全结论的适用边界未交代")})
        findings.append(f"安全断言「{safety[0]}」无限量且无局限披露")
    if safety and has_limitation:
        keep_evidence.append("全稿含局限披露，安全断言的边界有交代")

    # --- absolute certainty (S2 when paired with universals)
    abs_cert = _find_markers(sent, ABSOLUTE_CERTAINTY)
    if abs_cert and (universal or generic_univ):
        signals.append({
            "code": "absolute_universal_assertion",
            "risk": "scope_generalization", "severity": "S2",
            "confidence": "medium", "kind": "hard",
            "element": f"{abs_cert[0]}…{(universal or generic_univ)[0]}",
            "detail": (f"绝对确定性措辞「{abs_cert[0]}」与全称范围"
                       f"「{(universal or generic_univ)[0]}」并存，断言"
                       "强度与范围均超出可支持的证据表述")})
        findings.append("绝对确定性+全称范围并存")
    elif abs_cert and not baseline_ev:
        signals.append({
            "code": "absolute_certainty", "risk": "scope_generalization",
            "severity": "S1", "confidence": "low", "kind": "conflict",
            "element": abs_cert[0],
            "detail": (f"绝对确定性措辞「{abs_cert[0]}」且邻近无证据锚点，"
                       "断言强度与证据匹配度待复核")})
        findings.append(f"绝对确定性措辞「{abs_cert[0]}」待复核")

    # --- style signals + zero-information / hedge-stacking packaging
    emphasis = _find_markers(sent, EMPHASIS)
    transitions = _find_markers(sent, TRANSITIONS)
    hedges = _find_markers(sent, HEDGES)
    scaffolds = _find_markers(sent, SCAFFOLDS)
    style = []
    if emphasis:
        style.append(f"强调语「{emphasis[0]}」")
    if transitions:
        style.append(f"过渡语「{transitions[0]}」")
    if len(hedges) >= 2:
        style.append(f"对冲堆叠「{'/'.join(hedges[:3])}」")
    if scaffolds:
        style.append(f"脚手架列举「{scaffolds[0]}」")
    zero_info = _zero_information(sent)
    checks["style"] = {"emphasis": emphasis, "transitions": transitions,
                       "hedges": hedges, "scaffolds": scaffolds,
                       "style_signals": style,
                       "zero_information": zero_info}
    checks["protective_function"] = protective
    if len(hedges) >= 3 and not protective and \
            not NUMBER_UNIT_RE.search(sent) and not cites:
        signals.append({
            "code": "hedge_stacking_packaging",
            "risk": "style_packaging_only", "severity": "S1",
            "confidence": "medium", "kind": "hard",
            "element": "/".join(hedges[:3]),
            "detail": (f"对冲词三重堆叠（{'/'.join(hedges[:3])}）只增加"
                       "不确定感而不增加信息，读者无法判断主张强度；"
                       "应收敛为一个与证据层级相称的精确限定")})
        findings.append("对冲三重堆叠（包装缺陷）")
    if style and not protective and zero_info:
        signals.append({
            "code": "zero_information_packaging",
            "risk": "style_packaging_only", "severity": "S1",
            "confidence": "medium", "kind": "hard",
            "element": style[0],
            "detail": (f"候选句仅由包装成分构成（{'、'.join(style)}），"
                       "去除包装词后无数据、无引用、无具体命题，"
                       "属零信息包装，删除零损失")})
        findings.append("零信息包装（去除包装词后无实质内容）")
    elif style:
        keep_evidence.append(
            f"文风形式信号（{'、'.join(style)}）附着于实质内容，"
            "形式命中不构成修改理由")

    # --- decision (severe-harm guarded)
    hard = [s for s in signals if s["kind"] == "hard"]
    conflicts = [s for s in signals if s["kind"] == "conflict"]
    hard_s3 = [s for s in hard if s["severity"] == "S3"]
    hard_s2 = [s for s in hard if s["severity"] == "S2"]
    hard_s1 = [s for s in hard if s["severity"] == "S1"]
    carrier_preserved = False
    rationale = ""
    if hard_s3:
        verdict, severity = "应修改", "S3"
        carrier_preserved = bool(protective)
        confidence = "high" if not protective else "medium"
        rationale = ("S3 级硬伤信号成立（"
                     + "、".join(s["code"] for s in hard_s3)
                     + "），按写死规则判应修改"
                     + ("；候选同时承担保护功能，处理方向只清理缺陷"
                        "元素、保护载体" if protective else ""))
    elif hard_s2:
        if protective and not any(s["confidence"] == "high"
                                  for s in hard_s2):
            verdict, severity = "应保留", "S1"
            confidence = "low"
            conflicts = conflicts + hard_s2
            rationale = ("S2 级信号与保护功能并存且证据未达高置信，"
                         "按严重误伤防护降为边界案例：疑点保留 S1，"
                         "双向论证交执行者定案")
        else:
            verdict, severity = "应修改", "S2"
            carrier_preserved = bool(protective)
            confidence = ("high" if any(s["confidence"] == "high"
                                        for s in hard_s2)
                          and not protective else "medium")
            rationale = ("S2 级实质缺陷信号成立（"
                         + "、".join(s["code"] for s in hard_s2)
                         + "），判应修改"
                         + ("；保护载体保留、只清理缺陷元素"
                            if protective else ""))
    elif hard_s1:
        verdict, severity = "应修改", "S1"
        confidence = "medium"
        rationale = "零信息/对冲堆叠包装成立，判应修改（轻处理，只清包装元素）"
    elif conflicts:
        verdict, severity, confidence = "应保留", "S1", "low"
        rationale = ("仅检出冲突/待复核信号（"
                     + "、".join(s["code"] for s in conflicts)
                     + "），缺陷未被语境证实，按举证责任在应修改一侧"
                     "判应保留 S1 并记录疑点")
    else:
        verdict, severity = "应保留", "S0"
        checks_complete = (
            (not causal or obs_auth or rct_auth or qual_auth)
            and (not cites or ctx["refs"]["found"]))
        confidence = "high" if (protective or checks_complete) else "medium"
        rationale = ("全部机械核查（引用对应、因果×设计、推广范围、"
                     "分层基线、显著性一致性、图表引用、数值一致性、"
                     "披露）均未检出硬伤信号"
                     + ("，且候选承担保护性功能" if protective else "")
                     + "，判应保留")
    conflict = bool(conflicts) or (verdict == "应保留" and severity == "S1")
    boundary = bool(conflicts) or (bool(protective) and bool(hard))
    if verdict == "应修改":
        risk_hits = []
        for s in hard:
            if s["risk"] not in risk_hits:
                risk_hits.append(s["risk"])
        if style and "style_packaging_only" not in risk_hits:
            risk_hits.append("style_packaging_only")
    elif severity == "S1":
        risk_hits = []
        for s in conflicts:
            if s["risk"] not in risk_hits:
                risk_hits.append(s["risk"])
    else:
        risk_hits = ["style_packaging_only"] if style else []

    argument_for_revise = [s["detail"] for s in signals] or \
        ["未检出支持修改的信号（全部机械核查无硬伤命中）"]
    argument_for_keep = keep_evidence or \
        ["未检出保护性功能或支持保留的语境证据"]
    detail_bits = [s["detail"] for s in signals]
    if verdict == "应保留" and not signals:
        detail_bits.append(
            "信号核查（引用对应、因果措辞与设计自述匹配、推广范围、"
            "分层基线、显著性一致性、图表引用完整性、数值一致性、"
            "披露完整性）均未检出硬伤信号")
    if style:
        detail_bits.append(
            "文风形式信号：" + "、".join(style)
            + "（形式命中不自动构成编辑问题）")
    if protective:
        detail_bits.append(f"候选承担保护性功能：{protective}")
    evidence_text = "；".join(detail_bits)

    return {
        "verdict": verdict, "severity": severity,
        "confidence": confidence, "risk_hits": risk_hits,
        "conflict": conflict, "boundary_case": boundary,
        "carrier_preserved": carrier_preserved,
        "argument_for_revise": argument_for_revise,
        "argument_for_keep": argument_for_keep,
        "decision_rationale": rationale,
        "signals": [{"code": s["code"], "risk": s["risk"],
                     "severity": s["severity"],
                     "confidence": s["confidence"], "kind": s["kind"],
                     "element": s.get("element", ""),
                     "detail": s["detail"]} for s in signals],
        "checks": checks,
        "evidence_text": evidence_text,
        "protective_function": protective,
        "section": section,
    }


def analyze_all(ledger, paragraphs, case_context=None):
    """Provisional judgments for every ledger candidate."""
    paragraphs = paragraphs or []
    manuscript_text = "\n".join(paragraphs)
    extra = []
    if case_context:
        extra = case_context.get("context_texts", []) or []
    ctx = build_doc_context(paragraphs, extra)
    out = {}
    for cand in ledger.get("candidates", []):
        cid = cand["candidate_id"]
        try:
            out[cid] = analyze_candidate(cand, paragraphs, ctx,
                                         manuscript_text)
        except Exception as e:  # never let one candidate kill the run
            out[cid] = {
                "verdict": "应保留", "severity": "S0",
                "confidence": "low", "risk_hits": [], "conflict": True,
                "boundary_case": True, "carrier_preserved": False,
                "argument_for_revise": [f"信号分析异常（{e}），待复核"],
                "argument_for_keep": ["分析异常时按举证责任保留"],
                "decision_rationale": "信号分析异常，保守保留待复核",
                "signals": [{"code": "signal_engine_error",
                             "risk": "style_packaging_only",
                             "severity": "S1", "confidence": "low",
                             "kind": "conflict", "element": "",
                             "detail": f"信号分析异常（{e}），待复核"}],
                "checks": {},
                "evidence_text": f"信号分析异常（{e}），待复核",
                "protective_function": "", "section": ""}
    return out


def context_summary(ledger, paragraphs, case_context=None):
    paragraphs = paragraphs or []
    extra = []
    if case_context:
        extra = case_context.get("context_texts", []) or []
    ctx = build_doc_context(paragraphs, extra)
    return {
        "reflist_found": ctx["refs"]["found"],
        "reflist_entries": ctx["refs"]["count"],
        "observational_authoritative": ctx["obs_auth"][:4],
        "rct_authoritative": ctx["rct_auth"][:4],
        "qualitative_authoritative": ctx["qual_auth"][:4],
        "sections_detected": sorted(set(ctx["sections"])),
        "captions": ctx["captions"],
        "definitions_registered": len(ctx["definitions"]),
        "numeric_conflicts": list(ctx["numeric_conflicts"].keys()),
        "current_year": CURRENT_YEAR,
    }


if __name__ == "__main__":
    print("signal_triage: library module; import analyze_all()",
          file=sys.stderr)
    sys.exit(2)
