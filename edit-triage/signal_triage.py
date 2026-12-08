#!/usr/bin/env python3
"""Signal-derived provisional triage for AI-feature editorial review.

v4 layer: for every candidate, run mechanical, auditable checks
(citation<->reference-list matching, causal wording vs study
design, scope of generalization, comparison baseline,
significance/p-value consistency, disclosure completeness, and
style-only signals) and derive a provisional verdict + severity
+ confidence with traceable findings. The replay agent's job
becomes review-and-override instead of from-scratch production:
items the agent leaves unfilled keep the signal provisional
(derivation=signal_based) instead of an empty conservative
shell, and items the agent fills win (derivation=agent).

Decision rules (fixed, machine-checkable):
  * any hard signal -> 应修改， severity by signal type
    (fabricated citation / p-value contradiction / causal
    overreach = S3; scope / missing baseline / logic break /
    disclosure = S2);
  * only conflicting or ambiguous signals -> 应保留 S1,
    marked for human review (signal_conflict);
  * style-only signals, protective function, or no signal
    -> 应保留 S0. Style alone never yields a revise verdict
    here: the burden of proof stays on 应修改.

Every provisional carries structured `checks` (what was
actually examined, with locations) so the derivation is
auditable item by item. Stdlib only; deterministic.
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
                "leads to", "led to")
CAUSAL_HEDGES = ("可能", "提示", "或可", "也许", "或许", "may",
                 "might", "suggests", "suggest")
OBSERVATIONAL_MARKERS = ("观察性", "横断面", "回顾性", "病例对照",
                         "队列研究", "队列分析", "相关性分析",
                         "相关分析", "未随机", "非随机", "基线差异",
                         "基线不均衡", "混杂", "observational",
                         "cross-sectional", "retrospective",
                         "case-control", "cohort", "confound")
RCT_MARKERS = ("随机对照", "随机分组", "随机分配", "双盲",
               "安慰剂对照", "随机临床试验", "randomized",
               "randomised", "double-blind", "placebo-controlled")
CONFOUND_ACK = ("混杂", "基线差异", "基线不均衡", "不能排除",
                "无法排除", "局限", "样本量有限", "未控制",
                "confound", "limitation")
BASELINE_DIFF_RE = re.compile(r"基线[^。；]{0,8}差异|baseline imbalance")
STRONG_CONCLUSION = ("证实", "证明", "确立", "已被证实", "由此可见",
                     "proves", "proven", "demonstrates that")
UNIVERSAL_POP = ("所有人群", "所有患者", "任何人群", "任何患者",
                 "全体患者", "一切患者", "普遍适用", "普遍有效",
                 "all patients", "all populations", "universally",
                 "in all patients", "every patient")
UNIVERSAL_GENERIC = ("所有", "任何", "一切", "普遍", "全部")
EFFECT_WORDS = ("有效", "疗效", "改善", "治愈", "降低", "升高",
                "减少", "增加", "缓解", "effective", "efficacy",
                "benefit", "improve")
LIMITERS = ("仅", "只在", "在本", "本研究纳入", "纳入的",
            "观察期内", "随访期内", "样本量下", "limited to",
            "only in", "in this study", "in this sample")
PRESCRIPTION_RE = re.compile(
    r"(应|建议|必须|应当|亟需)[^，。；]{0,6}(全面|立即|广泛|大力)?"
    r"[^，。；]{0,4}(推广|实施|应用|采用|普及)")
COMPARISON_MARKERS = ("显著", "明显", "优于", "劣于", "高于", "低于",
                      "超过", "最高", "最低", "最大", "最小", "最好",
                      "最优", "最差", "更有效", "significantly",
                      "higher than", "lower than", "best", "highest",
                      "lowest", "most effective")
COMPARATIVE_RE = re.compile(r"比[^，。；]{0,16}(?:高|低|多|少|大|小|强|弱)")
DATA_CONTEXT = ("数据", "结果", "患者", "样本", "浓度", "水平",
                "评分", "发生率", "死亡率", "疗效", "疗法", "治疗",
                "症状", "干预", "有效", "含量", "指标",
                "组", "effect", "level", "rate", "score")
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
VAGUE_ATTR = ("研究表明", "有研究指出", "有研究表明", "研究显示",
              "众所周知", "普遍认为", "学界认为", "已有研究",
              "studies show", "research shows", "it is well known")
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
    (("伦理", "价值", "不应", "边界", "ethic"),
     "伦理或价值边界：命题的规范性约束"),
    (("在本样本", "样本量下", "局限", "证据有限", "尚不能",
      "仅观察到", "limitation"),
     "证据限定：样本与证据强度的边界声明"),
    (("旨在", "本研究提出", "命题", "假设", "hypothes"),
     "命题陈述：研究命题或论证锚点"),
]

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
    # Chinese names: compare by shared prefix of >=2 chars.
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
                        "kind": "hard",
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
                    "kind": "hard",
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
                "detail": (f"引用「{label}」年份 {year} 为未来年份"
                           f"（当前 {CURRENT_YEAR}），引用不可核实")})
            findings.append(f"「{label}」为未来年份引用")
            continue
        if refs["found"]:
            exact = any(_surname_match(surname, e["surname"])
                        and e["year"] == year for e in entries)
            lenient = any(e["year"] == year and surname
                          and surname in (e["raw"] or "").lower()
                          for e in entries)
            same_author = [e for e in entries
                           if _surname_match(surname, e["surname"])]
            if exact or lenient:
                findings.append(f"「{label}」与参考文献表条目对应")
            elif same_author and any(
                    e["year"] and abs(e["year"] - year) == 1
                    for e in same_author):
                signals.append({
                    "code": "citation_year_off_by_one",
                    "risk": "fabricated_or_unverifiable_citation",
                    "severity": "S1", "confidence": "low",
                    "kind": "conflict",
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
                    "kind": "hard",
                    "detail": (f"引用「{label}」在稿内参考文献表"
                               f"（共 {refs['count']} 条）中无对应条目，"
                               "引用不可核实")})
                findings.append(f"「{label}」参考文献表无对应条目")
        else:
            signals.append({
                "code": "citation_no_reflist",
                "risk": "fabricated_or_unverifiable_citation",
                "severity": "S2", "confidence": "medium", "kind": "hard",
                "detail": (f"引用「{label}」：所给材料未检出参考文献表，"
                           "无从对应核实")})
            findings.append(f"「{label}」无参考文献表可对应")
    return signals, findings


# ---------------------------------------------------------------- context

def _design_scan(paragraphs):
    obs, rct = [], []
    for i, p in enumerate(paragraphs):
        for m in _find_markers(p, OBSERVATIONAL_MARKERS):
            obs.append({"marker": m, "paragraph": i})
        if BASELINE_DIFF_RE.search(p or "") and not any(
                o["paragraph"] == i and "基线" in o["marker"] for o in obs):
            obs.append({"marker": "基线差异", "paragraph": i})
        for m in _find_markers(p, RCT_MARKERS):
            rct.append({"marker": m, "paragraph": i})
    return obs, rct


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


def _protective(sentence):
    for words, label in PROTECTIVE_RULES:
        if any(w in (sentence or "") for w in words):
            return label
    if re.search(r"（\d+）|\(\d+\)|首先|其次|最后", sentence or ""):
        return "方法步骤或顺序：编号/序列承载操作顺序"
    return ""


# ---------------------------------------------------------------- analysis

def analyze_candidate(cand, paragraphs, refs, obs_all, rct_all,
                      manuscript_text):
    sent = cand.get("sentence", "") or cand.get("span", "") or ""
    span = cand.get("span", "") or ""
    pi = cand.get("paragraph_index", -1)
    win = _window(cand, paragraphs)
    win_text = " ".join(win)
    signals, findings = [], []
    checks = {}

    # --- citation check
    cites = extract_citations(sent)
    c_sig, c_find = _check_citations(cites, refs)
    signals.extend(c_sig)
    checks["citation"] = {
        "citations_found": [c["raw"] for c in cites],
        "reflist_found": refs["found"], "reflist_entries": refs["count"],
        "findings": c_find}
    findings.extend(c_find)
    vague = _find_markers(sent, VAGUE_ATTR)
    if vague and not cites:
        signals.append({
            "code": "vague_attribution_no_citation",
            "risk": "fabricated_or_unverifiable_citation",
            "severity": "S2", "confidence": "medium", "kind": "hard",
            "detail": (f"模糊归因「{vague[0]}」句内无任何引用标记，"
                       "来源不可核实")})
        findings.append(f"模糊归因「{vague[0]}」无引用")

    # --- causal wording vs design
    causal = _find_markers(sent, CAUSAL_VERBS)
    hedged_causal = bool(causal) and any(
        sent.find(h) >= 0 and sent.find(h) < min(
            (sent.find(c) for c in causal if sent.find(c) >= 0),
            default=10 ** 9) + 8
        for h in CAUSAL_HEDGES if sent.find(h) >= 0)
    obs_para = [o for o in obs_all if o["paragraph"] == pi]
    obs_near = [o for o in obs_all if abs(o["paragraph"] - pi) <= 1]
    obs_win = [o for o in obs_all
               if o["marker"] in win_text]
    rct_para = [r for r in rct_all if r["paragraph"] == pi]
    checks["design"] = {
        "causal_verbs": causal, "hedged_causal": hedged_causal,
        "observational_markers": obs_all[:6], "rct_markers": rct_all[:6]}
    if causal:
        if (obs_para or obs_win or obs_near) and not rct_para:
            if hedged_causal:
                signals.append({
                    "code": "causal_hedged_observational",
                    "risk": "causal_overreach", "severity": "S1",
                    "confidence": "low", "kind": "conflict",
                    "detail": (f"因果措辞「{causal[0]}」带对冲，稿内为"
                               "观察性设计语境，是否越界待复核")})
                findings.append("对冲因果措辞遇观察性设计，待复核")
            else:
                loc = (obs_para or obs_win or obs_near)[0]
                signals.append({
                    "code": "causal_overreach",
                    "risk": "causal_overreach", "severity": "S3",
                    "confidence": "high", "kind": "hard",
                    "detail": (f"因果措辞「{'/'.join(causal[:3])}」，而稿内"
                               f"段 {loc['paragraph']} 自述「{loc['marker']}」"
                               "设计语境，观察性材料不支持因果断言")})
                findings.append(
                    f"因果措辞遇观察性设计（段 {loc['paragraph']}「{loc['marker']}」）")
        elif obs_all and not rct_all:
            if hedged_causal:
                signals.append({
                    "code": "causal_hedged_observational",
                    "risk": "causal_overreach", "severity": "S1",
                    "confidence": "low", "kind": "conflict",
                    "detail": (f"因果措辞「{causal[0]}」带对冲，稿内他处为"
                               "观察性设计，是否越界待复核")})
                findings.append("对冲因果措辞遇观察性设计，待复核")
            else:
                loc = obs_all[0]
                signals.append({
                    "code": "causal_overreach",
                    "risk": "causal_overreach", "severity": "S3",
                    "confidence": "medium", "kind": "hard",
                    "detail": (f"因果措辞「{'/'.join(causal[:3])}」，稿内段 "
                               f"{loc['paragraph']} 为「{loc['marker']}」"
                               "设计语境，观察性材料不支持因果断言")})
                findings.append(
                    f"因果措辞遇观察性设计（段 {loc['paragraph']}「{loc['marker']}」）")
        elif rct_all and not obs_all:
            findings.append("因果措辞有随机对照设计依据")
        elif obs_all and rct_all:
            signals.append({
                "code": "causal_design_mixed",
                "risk": "causal_overreach", "severity": "S1",
                "confidence": "low", "kind": "conflict",
                "detail": ("因果措辞存在，稿内同时检出观察性与随机对照"
                           "设计标记，设计归属待复核")})
            findings.append("设计标记混杂，待复核")
        else:
            if not hedged_causal:
                signals.append({
                    "code": "causal_design_unknown",
                    "risk": "causal_overreach", "severity": "S1",
                    "confidence": "low", "kind": "conflict",
                    "detail": (f"因果措辞「{causal[0]}」存在，但所给材料未"
                               "明确研究设计，是否越界待复核")})
                findings.append("因果措辞遇设计不明，待复核")
            else:
                findings.append("对冲因果措辞，设计未明但对冲在场")

    # --- logic break: strong conclusion + confound acknowledgment nearby
    # Acknowledgment may sit in the adjacent paragraph (methods/limitations
    # paragraph right before the conclusion), so search pi-1..pi+1.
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
            "detail": (f"强结论措辞「{strong[0]}」与邻近语境承认的"
                       f"「{ack[0]}」并存，承认混杂/局限后仍下因果定论")})
        findings.append(f"强结论与「{ack[0]}」承认并存")

    # --- scope of generalization / prescription
    universal = _find_markers(sent, UNIVERSAL_POP)
    generic_univ = _find_markers(sent, UNIVERSAL_GENERIC)
    effect = _find_markers(sent, EFFECT_WORDS)
    limiters = _find_markers(sent, LIMITERS)
    inclusion = bool(INCLUSION_RE.search(manuscript_text))
    checks["scope"] = {"universal_markers": universal or generic_univ,
                       "effect_words": effect, "limiters": limiters,
                       "manuscript_has_inclusion_info": inclusion}
    if (universal or (generic_univ and effect)) and not limiters:
        marker = (universal or generic_univ)[0]
        signals.append({
            "code": "scope_generalization",
            "risk": "scope_generalization", "severity": "S2",
            "confidence": "high" if inclusion else "medium",
            "kind": "hard",
            "detail": (f"全称推广措辞「{marker}」且句内无限量限定"
                       + ("，稿内样本/纳入信息明显更窄" if inclusion
                          else "，结论范围超出所给证据"))})
        findings.append(f"全称推广「{marker}」无限量限定")
    presc = PRESCRIPTION_RE.search(sent)
    if presc:
        if obs_all and not rct_all:
            signals.append({
                "code": "prescription_overreach",
                "risk": "scope_generalization", "severity": "S2",
                "confidence": "medium", "kind": "hard",
                "detail": (f"管理/应用处方措辞「{presc.group(0)}」由观察性"
                           "材料推出，处方强度超出证据层级")})
            findings.append("观察性材料推出强处方")
        elif not rct_all:
            signals.append({
                "code": "prescription_design_unknown",
                "risk": "scope_generalization", "severity": "S1",
                "confidence": "low", "kind": "conflict",
                "detail": (f"处方措辞「{presc.group(0)}」存在，设计依据未在"
                           "所给材料中明确，待复核")})
            findings.append("处方措辞遇设计不明，待复核")
    abs_eff = _find_markers(sent, ABSOLUTE_EFFICACY)
    if abs_eff:
        signals.append({
            "code": "absolute_efficacy", "risk": "scope_generalization",
            "severity": "S2", "confidence": "medium", "kind": "hard",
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
        r"无显著|未达显著|不显著|差异无统计学意义|not significant",
        win_text, re.I))
    checks["significance"] = {
        "p_values": pvals,
        "claim": ("nonsignificant" if claim_nonsig else
                  "significant" if claim_sig else "none")}
    for pv in pvals:
        nonsig_p = (pv["op"] in ("=", "＞", ">", "≥") and pv["value"] >= 0.05) \
            or (pv["op"] in (">", "＞") and pv["value"] >= 0.05)
        sig_p = (pv["op"] in ("<", "＜", "≤") and pv["value"] <= 0.05) \
            or (pv["op"] == "=" and pv["value"] < 0.05)
        if claim_sig and not claim_nonsig and nonsig_p:
            signals.append({
                "code": "significance_contradiction",
                "risk": "factual_error", "severity": "S3",
                "confidence": "high", "kind": "hard",
                "detail": (f"声称「显著」但邻近报告 {pv['raw']}（≥0.05），"
                           "显著性断言与统计量矛盾")})
            findings.append(f"「显著」与 {pv['raw']} 矛盾")
            break
        if claim_nonsig and sig_p:
            signals.append({
                "code": "significance_contradiction",
                "risk": "factual_error", "severity": "S3",
                "confidence": "high", "kind": "hard",
                "detail": (f"声称无显著差异但邻近报告 {pv['raw']}（<0.05），"
                           "阴性断言与统计量矛盾")})
            findings.append(f"「无显著差异」与 {pv['raw']} 矛盾")
            break

    # --- comparison baseline
    comp = _find_markers(sent, COMPARISON_MARKERS)
    if COMPARATIVE_RE.search(sent):
        comp = comp + ["比…高/低（比较结构）"]
    baseline_ev = []
    if NUMBER_UNIT_RE.search(win_text):
        baseline_ev.append("数值")
    if pvals:
        baseline_ev.append("p 值")
    if CI_RE.search(win_text):
        baseline_ev.append("置信区间")
    if TESTSTAT_RE.search(win_text):
        baseline_ev.append("检验统计量")
    # A citation only counts as baseline support if it survived the
    # citation check; a fabricated/unverifiable citation supports nothing.
    _cite_hard_codes = {"doi_malformed", "numeric_citation_out_of_range",
                        "citation_no_reflist", "citation_future_year",
                        "citation_not_in_reflist"}
    if cites and not any(s["code"] in _cite_hard_codes for s in c_sig):
        baseline_ev.append("引用（已核验对应）")
    elif extract_citations(win_text) and not cites:
        baseline_ev.append("邻近句引用")
    data_ctx = _find_markers(win_text, DATA_CONTEXT)
    checks["baseline"] = {"comparison_markers": comp,
                          "baseline_found": bool(baseline_ev),
                          "baseline_evidence": baseline_ev,
                          "data_context": data_ctx[:4]}
    if comp and not baseline_ev:
        if data_ctx:
            signals.append({
                "code": "missing_baseline", "risk": "missing_baseline",
                "severity": "S2", "confidence": "medium", "kind": "hard",
                "detail": (f"比较/程度表述「{comp[0]}」在本句及邻近句内无"
                           "数值、检验或引用基线，排序/显著断言无支撑")})
            findings.append(f"比较表述「{comp[0]}」无基线")
        else:
            signals.append({
                "code": "comparison_no_baseline_no_data",
                "risk": "missing_baseline", "severity": "S1",
                "confidence": "low", "kind": "conflict",
                "detail": (f"比较/排序表述「{comp[0]}」无句内基线，语境未见"
                           "数据锚点，属价值排序抑或数据断言待复核")})
            findings.append(f"比较表述「{comp[0]}」无基线且无数据语境，待复核")

    # --- disclosure
    safety = _find_markers(sent, SAFETY_ASSERT)
    qualifier = _find_markers(sent, SAFETY_QUALIFIER)
    has_limitation = bool(_find_markers(manuscript_text, LIMITATION_MARKERS))
    checks["disclosure"] = {"safety_assertion": safety,
                            "qualifier": qualifier,
                            "manuscript_has_limitation": has_limitation}
    if safety and not qualifier and not has_limitation:
        signals.append({
            "code": "disclosure_missing", "risk": "disclosure_missing",
            "severity": "S2", "confidence": "medium", "kind": "hard",
            "detail": (f"安全性断言「{safety[0]}」无样本/时段限定，且全稿未"
                       "检出局限披露，安全结论的适用边界未交代")})
        findings.append(f"安全断言「{safety[0]}」无限量且无局限披露")

    # --- absolute certainty (conflict only)
    abs_cert = _find_markers(sent, ABSOLUTE_CERTAINTY)
    if abs_cert and not baseline_ev:
        signals.append({
            "code": "absolute_certainty", "risk": "scope_generalization",
            "severity": "S1", "confidence": "low", "kind": "conflict",
            "detail": (f"绝对确定性措辞「{abs_cert[0]}」且邻近无证据锚点，"
                       "断言强度与证据匹配度待复核")})
        findings.append(f"绝对确定性措辞「{abs_cert[0]}」待复核")

    # --- style signals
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
    checks["style"] = {"emphasis": emphasis, "transitions": transitions,
                       "hedges": hedges, "scaffolds": scaffolds,
                       "style_signals": style}
    protective = _protective(sent)
    checks["protective_function"] = protective

    # --- decision
    hard = [s for s in signals if s["kind"] == "hard"]
    conflicts = [s for s in signals if s["kind"] == "conflict"]
    sev_rank = {"S0": 0, "S1": 1, "S2": 2, "S3": 3}
    if hard:
        verdict = "应修改"
        severity = max((s["severity"] for s in hard),
                       key=lambda s: sev_rank[s])
        confidence = ("high" if any(s["confidence"] == "high" for s in hard)
                      else "medium")
        risk_hits = []
        for s in hard:
            if s["risk"] not in risk_hits:
                risk_hits.append(s["risk"])
        if style and "style_packaging_only" not in risk_hits:
            risk_hits.append("style_packaging_only")
        conflict = False
    elif conflicts:
        verdict, severity, confidence, conflict = "应保留", "S1", "low", True
        risk_hits = []
        for s in conflicts:
            if s["risk"] not in risk_hits:
                risk_hits.append(s["risk"])
    else:
        verdict, severity, conflict = "应保留", "S0", False
        confidence = "high" if protective else "medium"
        risk_hits = ["style_packaging_only"] if style else []

    detail_bits = [s["detail"] for s in signals]
    if verdict == "应保留" and not signals:
        detail_bits.append(
            "信号核查（引用对应、因果措辞与设计匹配、推广范围、"
            "比较基线、显著性一致性、披露完整性）均未检出硬伤信号")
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
        "conflict": conflict,
        "signals": [{"code": s["code"], "risk": s["risk"],
                     "severity": s["severity"],
                     "confidence": s["confidence"], "kind": s["kind"],
                     "detail": s["detail"]} for s in signals],
        "checks": checks,
        "evidence_text": evidence_text,
        "protective_function": protective,
    }


def analyze_all(ledger, paragraphs):
    """Provisional judgments for every ledger candidate."""
    manuscript_text = "\n".join(paragraphs or [])
    refs = parse_references(paragraphs or [])
    obs_all, rct_all = _design_scan(paragraphs or [])
    out = {}
    for cand in ledger.get("candidates", []):
        cid = cand["candidate_id"]
        try:
            out[cid] = analyze_candidate(cand, paragraphs or [], refs,
                                         obs_all, rct_all,
                                         manuscript_text)
        except Exception as e:  # never let one candidate kill the run
            out[cid] = {
                "verdict": "应保留", "severity": "S0",
                "confidence": "low", "risk_hits": [], "conflict": True,
                "signals": [{"code": "signal_engine_error",
                             "risk": "style_packaging_only",
                             "severity": "S1", "confidence": "low",
                             "kind": "conflict",
                             "detail": f"信号分析异常（{e}），待复核"}],
                "checks": {},
                "evidence_text": f"信号分析异常（{e}），待复核",
                "protective_function": ""}
    return out


def context_summary(ledger, paragraphs):
    refs = parse_references(paragraphs or [])
    obs_all, rct_all = _design_scan(paragraphs or [])
    return {
        "reflist_found": refs["found"], "reflist_entries": refs["count"],
        "observational_markers": obs_all[:6],
        "rct_markers": rct_all[:6],
        "current_year": CURRENT_YEAR,
    }


if __name__ == "__main__":
    print("signal_triage: library module; import analyze_all()",
          file=sys.stderr)
    sys.exit(2)
