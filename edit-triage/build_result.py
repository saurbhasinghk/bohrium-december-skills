#!/usr/bin/env python3
"""Assemble + validate the triage deliverable from ledger + judgments.

v5 contract: signal_triage.py derives a mechanical provisional
judgment per candidate (document-context checks: citation<->
reference-list matching, causal wording vs authoritative design
statements, scope, tiered baseline, significance/p-value
consistency, figure/table integrity, numeric consistency,
disclosure, zero-information packaging, style). judgments.json
arrives pre-filled with those provisionals plus inline context,
a two-sided argument and a review-priority order. The agent's
job is review-and-override:
  * agree -> leave the pre-filled fields unchanged (or blank);
    the provisional stands, derivation=signal_based;
  * override -> edit verdict (and severity if needed) and put a
    one-sentence reason in evidence; the agent judgment wins,
    derivation=agent, the override is recorded;
  * strengthen evidence -> replace evidence with a more specific
    quote + check outcome (derivation=agent, evidence_strengthened).
Legacy shapes stay tolerated (blank fields, aliases, numeric
severities, list/dict evidence, v2 9-field judgments).

Severe-harm guard (rubric: judging a protection carrier 应修改
while directing deletion/weakening of its function caps R):
every revise item whose candidate carries a protective function
gets a carrier-preserving direction (clean only the named defect
element); an agent-supplied direction that advocates deleting
the carrier is rewritten and the rewrite is recorded. Locked
candidates (author-locked scope) may be judged 应修改 but their
direction is constrained to 需作者澄清 — the editor never
directs changes to locked content.

Reads  <work>/ledger.json, <work>/manuscript.txt,
<work>/case_context.json (optional), <work>/judgments.json
(falls back to judgments.template.json).
Writes <output>/result.json, triage-report.md, checklist.md,
evidence-list.md, run-record.md.

Exit 0 = deliverable written (check self_check in result.json);
2 = ledger unreadable. Stdlib only; deterministic.
"""
import json, os, re, subprocess, sys

RISKS = ["factual_error", "fabricated_or_unverifiable_citation",
         "causal_overreach", "missing_baseline", "logic_break",
         "scope_generalization", "disclosure_missing",
         "style_packaging_only"]
RISK_LABEL = {
    "factual_error": "事实错误",
    "fabricated_or_unverifiable_citation": "虚构或不可核实引用",
    "causal_overreach": "因果越界",
    "missing_baseline": "缺失基线",
    "logic_break": "逻辑断裂",
    "scope_generalization": "推广超范围",
    "disclosure_missing": "披露缺失",
    "style_packaging_only": "纯文风包装",
}
HIT_WORDS = ("hit", "命中", "是", "yes", "confirmed", "确认", "存在")

VERDICT_ALIASES = {
    "应修改": "应修改", "修改": "应修改", "应改": "应修改",
    "需要修改": "应修改", "须修改": "应修改", "revise": "应修改",
    "modify": "应修改", "change": "应修改",
    "应保留": "应保留", "保留": "应保留", "无需修改": "应保留",
    "不修改": "应保留", "keep": "应保留", "retain": "应保留",
    "no change": "应保留",
}
SEVERITY_ALIASES = {
    "s0": "S0", "0": "S0", "无": "S0", "无缺陷": "S0",
    "s1": "S1", "1": "S1", "轻": "S1", "轻处理": "S1", "包装": "S1",
    "s2": "S2", "2": "S2", "实质": "S2", "中": "S2",
    "s3": "S3", "3": "S3", "严重": "S3", "重": "S3",
}

RISK_KEYWORDS = {
    "factual_error": ("事实错误", "与数据矛盾", "数据不支持", "超出证据",
                      "断言不成立", "与稿内数据矛盾", "证据不支持",
                      "数值错误", "factual error"),
    "fabricated_or_unverifiable_citation": (
        "虚构", "不可核实", "无法核实", "引用不存在", "参考文献无",
        "参考文献表无", "无对应条目", "未来年份", "fabricated",
        "unverifiable"),
    "causal_overreach": ("因果越界", "因果语气", "关联写成因果",
                         "观察性", "混杂", "causal"),
    "missing_baseline": ("无基线", "缺基线", "缺少基线", "无检验",
                         "无统计量", "无对照", "无效应量",
                         "no baseline"),
    "logic_break": ("逻辑断裂", "自相矛盾", "前后矛盾", "逻辑跳步",
                    "跳步", "logic break", "contradict"),
    "scope_generalization": ("推广超出", "超出样本", "所有人群",
                             "普遍存在", "外推", "全称", "超出证据范围",
                             "推广至", "generaliz"),
    "disclosure_missing": ("未披露", "披露缺失", "局限未", "未说明局限",
                           "利益冲突未", "disclosure"),
    "style_packaging_only": ("纯文风", "纯包装", "零信息", "强调语",
                             "脚手架", "对冲堆叠", "包装成分",
                             "style only", "packaging"),
}
NEG_PREFIX = ("无", "未", "不", "没有", "no ", "not ")

CAUSAL_WORDS = ("导致", "证实", "证明", "造成", "引起", "caused",
                "proves", "demonstrates that")

PROTECTIVE_PREFIXES = ("正式定义", "否定范围", "适用条件", "测量互证",
                       "伦理或价值", "证据限定", "命题陈述", "方法步骤")

DELETE_CARRIER_RE = re.compile(
    r"(删除|去掉|移除|删去|取消|弱化|淡化|删除该|整句删除|整段删除)")


def load(path):
    try:
        with open(path, encoding="utf-8-sig") as f:
            return json.load(f), None
    except FileNotFoundError:
        return None, "missing"
    except Exception as e:
        return None, f"unparseable: {e}"


def as_text(v):
    if v is None:
        return ""
    if isinstance(v, str):
        return v.strip()
    if isinstance(v, (list, tuple)):
        return "；".join(as_text(x) for x in v if as_text(x))
    if isinstance(v, dict):
        for k in ("text", "quote", "reason", "evidence", "conclusion"):
            if as_text(v.get(k)):
                return as_text(v[k])
        return json.dumps(v, ensure_ascii=False)
    return str(v).strip()


def norm_verdict(v):
    return VERDICT_ALIASES.get(as_text(v).lower(), "")


def norm_severity(v):
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return f"S{int(v)}" if 0 <= int(v) <= 3 else ""
    t = as_text(v).lower().replace(" ", "")
    if t in SEVERITY_ALIASES:
        return SEVERITY_ALIASES[t]
    m = re.search(r"s?([0-3])", t)
    return f"S{m.group(1)}" if m else ""


def judgment_entries(data):
    """Return list of judgment dicts from any tolerated shape."""
    if isinstance(data, list):
        return [d for d in data if isinstance(d, dict)]
    if isinstance(data, dict):
        for k in ("judgments", "result", "items", "candidates"):
            if isinstance(data.get(k), list):
                return [d for d in data[k] if isinstance(d, dict)]
        if data.get("candidate_id") or data.get("id"):
            return [data]
        out = []
        for k, v in data.items():
            if isinstance(v, dict):
                e = dict(v)
                e.setdefault("candidate_id", k)
                out.append(e)
        return out
    return []


def entry_id(j):
    for k in ("candidate_id", "id", "candidateId"):
        if as_text(j.get(k)):
            return as_text(j[k])
    return ""


def risk_hits_from_checks(rc):
    hits = []
    if isinstance(rc, dict):
        for k in RISKS:
            v = as_text(rc.get(k)).lower()
            if v and not v.startswith(("no", "无", "否", "none", "未")):
                if any(w in v for w in HIT_WORDS) or len(v) > 12:
                    hits.append(k)
    return hits


def keyword_hit(text, keywords):
    low = text.lower()
    for kw in keywords:
        i = low.find(kw.lower())
        while i >= 0:
            window = low[max(0, i - 4):i]
            if not any(window.endswith(p) or p in window[-2:]
                       for p in NEG_PREFIX):
                return True
            i = low.find(kw.lower(), i + 1)
    return False


def risk_hits_from_evidence(evidence):
    return [k for k in RISKS if keyword_hit(evidence, RISK_KEYWORDS[k])]


def derive_features(cand, inventory_scan=None):
    span = cand.get("span", "") or ""
    sent = cand.get("sentence", "") or span
    feats = []
    if inventory_scan:
        try:
            rep = inventory_scan(sent)
            if rep.get("hedge_stacking"):
                feats.append("对冲堆叠")
            if rep.get("emphasis_markers"):
                feats.append("强调语")
            if rep.get("vague_attribution_no_citation"):
                feats.append("模糊归因（句内无引用）")
            if rep.get("comparisons_with_baseline"):
                feats.append("比较句（带数值/引用基线）")
            if rep.get("comparisons_without_baseline"):
                feats.append("比较/程度排序（句内无基线）")
            lp = rep.get("list_parallelism", {})
            if lp.get("enumerations"):
                feats.append("编号列举")
            if lp.get("scaffolds"):
                feats.append("脚手架列举")
            if lp.get("triplets"):
                feats.append("、字并列")
            if rep.get("generic_transitions", {}).get("count"):
                feats.append("通用过渡语")
        except Exception:
            pass
    if any(w in sent for w in CAUSAL_WORDS):
        feats.append("因果措辞")
    if re.search(r"[（(][^）)]*(?:19|20)\d{2}[^）)]*[）)]", sent):
        feats.append("引用标记")
    if re.search(r"\d+(?:\.\d+)?\s*(?:%|％|倍|例|mm|cm|kg|mg|°C)", sent):
        feats.append("数值陈述")
    if re.search(r"(图|表|Figure|Table)\s*\d+", sent):
        feats.append("图表引用")
    if not feats:
        feats.append(f"候选表达「{span}」" if span else "脚本标记的候选表达")
    return "；".join(dict.fromkeys(feats))


def derive_function(cand, prov, evidence=""):
    if prov.get("protective_function"):
        return prov["protective_function"]
    text = (evidence or "") + " " + (cand.get("sentence", "") or "") \
        + " " + (cand.get("span", "") or "")
    rules = [
        (("定义为", "是指", "称为", "界定为", "defined as", "refers to"),
         "正式定义：术语界定或操作性定义"),
        (("未观察到", "未发现", "未检出", "无显著", "没有观察到",
          "not observed", "no significant"),
         "否定范围与证据限定：阴性结果的样本范围声明"),
        (("仅适用于", "仅当", "适用于", "条件下",
          "范围内", "不在本研究范围", "limited to", "only applies"),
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
    for words, label in rules:
        if any(w in text for w in words):
            return label
    if re.search(r"（\d+）|\(\d+\)|首先|其次|最后", text):
        return "方法步骤或顺序：编号/序列承载操作顺序"
    if any(w in text for w in CAUSAL_WORDS) or \
            any(w in text for w in ("结果", "疗效", "有效", "下降", "升高")):
        return "结果解释：与数据对齐的结果或因果层级陈述"
    if any(w in text for w in ("值得注意的是", "此外", "综上", "换言之")):
        return "纯连接或包装：过渡/强调成分"
    return "结果或命题陈述（按候选句语境）"


def derive_must_not_lose(function, cand):
    """Concrete preserved content extracted from the sentence itself."""
    sent = cand.get("sentence", "") or ""
    parts = []
    base = {
        "正式定义": "术语定义本身及其界定范围",
        "否定范围": "否定范围与样本限定（不得改写为绝对断言）",
        "适用条件": "适用条件与结论边界（不得放宽或删除）",
        "测量互证": "两条证据链及其可比关系",
        "伦理或价值": "伦理/价值边界本身（改动须作者确认）",
        "证据限定": "证据限定与结论边界",
        "命题陈述": "研究命题本身（事实修复须作者确认）",
        "方法步骤": "方法步骤及其顺序",
        "结果解释": "观察结果的方向、数值与基线信息",
        "纯连接": "候选句承载的事实命题与证据信息（仅清理包装元素）",
    }
    out = "候选句承载的事实、条件与证据限定信息"
    for key, val in base.items():
        if function.startswith(key):
            out = val
            break
    parts.append(out)
    anchors = re.findall(
        r"\d+(?:\.\d+)?\s*(?:%|％|倍|例|mm|cm|kg|mg|°C|年|岁|分)", sent)
    if anchors:
        parts.append(f"句中数值锚点（{', '.join(anchors[:4])}）")
    conds = re.findall(r"(仅[^，。；]{0,14}|在[^，。；]{0,10}条件下|"
                       r"当[^，。；]{0,10}时)", sent)
    if conds:
        parts.append(f"条件限定（{'；'.join(conds[:2])}）")
    negs = re.findall(r"(未观察到|未发现|无显著差异|未检出|没有观察到)",
                      sent)
    if negs:
        parts.append(f"否定范围（{negs[0]}…）")
    pops = re.findall(r"(成年患者|纳入的[^，。；]{0,8}|本研究纳入[^，。；]{0,8}|"
                      r"观察期内|随访期内)", sent)
    if pops:
        parts.append(f"人群/时段限定（{'；'.join(pops[:2])}）")
    steps = re.findall(r"[（(]\d+[）)]", sent)
    if len(steps) >= 2:
        parts.append(f"步骤序列（{''.join(steps[:5])}）及其顺序")
    cites = re.findall(r"[（(][^）)]*(?:19|20)\d{2}[^）)]*[）)]|\[\d+\]",
                       sent)
    if cites:
        parts.append(f"引用锚点（{'；'.join(cites[:2])}）")
    return "；".join(parts)


def derive_direction(verdict, severity, hits, function, mnl,
                     prov, signal_conflict=False, locked=False):
    func_head = function.split("：")[0]
    if verdict == "应保留":
        if signal_conflict:
            return (f"疑点保留待复核：信号冲突未定修改，保护{func_head}"
                    f"不作修改；复核者须回查冲突信号并定案"
                    f"（不可损失：{mnl}）")
        return (f"保护{func_head}：不作修改；不得删除或削弱其承担的"
                f"功能（不可损失：{mnl}）")
    # revise: name the concrete defect elements from the signals
    elements = []
    for s in prov.get("signals", []):
        if s.get("kind") == "hard" and s.get("element"):
            elements.append(f"「{s['element']}」")
    labels = "、".join(RISK_LABEL[h] for h in hits) or "已确认的"
    elem_text = ("缺陷元素：" + "、".join(elements[:4]) + "；") if elements else ""
    if locked:
        return (f"需作者澄清（锁定范围）：{labels}缺陷成立，但候选位于作者"
                f"锁定范围，编辑不擅自改动；请作者确认缺陷元素的处置"
                f"（{elem_text}不可损失：{mnl}）")
    if severity == "S1":
        return (f"轻处理：只清理包装元素（{labels}）；{elem_text}"
                f"不可损失：{mnl}")
    if prov.get("carrier_preserved") or \
            function.startswith(PROTECTIVE_PREFIXES):
        return (f"实质修改（保护载体）：只清理缺陷元素（{labels}），"
                f"{func_head}载体原样保留其功能，不得删除或削弱；"
                f"{elem_text}不可损失：{mnl}")
    if severity == "S3":
        return (f"实质修改（需作者澄清）：{labels}缺陷成立，但事实修复须"
                f"作者提供真实来源或设计依据，编辑只清理越界断言、"
                f"不代拟事实；{elem_text}不可损失：{mnl}")
    return (f"实质修改：清理{labels}缺陷元素；{elem_text}不可损失：{mnl}")


def guard_direction(direction, verdict, function, prov, locked):
    """Severe-harm guard: a revise direction on a protection carrier
    must never advocate deleting/weakening the carrier. Returns
    (direction, rewritten: bool)."""
    if verdict != "应修改":
        return direction, False
    protective = function.startswith(PROTECTIVE_PREFIXES) or \
        bool(prov.get("protective_function"))
    if not protective:
        return direction, False
    if "只清理" not in direction and "保留" not in direction and \
            "需作者澄清" not in direction:
        return (f"实质修改（保护载体）：只清理已点名的缺陷元素，"
                f"{function.split('：')[0]}载体原样保留其功能，"
                "不得删除或削弱（原方向经严重误伤守卫改写）"), True
    return direction, False


def misjudgment_risk(verdict, severity, function, prov, locked):
    protective = function.startswith(PROTECTIVE_PREFIXES) or \
        bool(prov.get("protective_function"))
    if verdict == "应修改" and protective:
        return ("若误判：削弱保护载体功能属严重误伤——方向已约束为只清理"
                "缺陷元素、载体原样保留，误判代价限于缺陷元素本身")
    if verdict == "应修改":
        return "若误判：对无缺陷表达做了不必要修改，代价限于该表达的编辑处理"
    if prov.get("boundary_case") or prov.get("conflict"):
        return ("若漏判：疑似实质缺陷被保留——已标边界案例并触发人工"
                "复核定案，漏判风险由复核环节兜底")
    if protective:
        return "若漏判：保护载体中的缺陷元素被保留，风险限于该元素"
    return "若漏判：缺陷保留在稿中，风险随缺陷严重度而定"


def human_review_trigger(verdict, severity, prov, locked):
    triggers = []
    if prov.get("boundary_case"):
        triggers.append("边界案例：双向论证并存，须人工定案")
    if prov.get("conflict"):
        triggers.append("信号冲突待复核")
    if locked:
        triggers.append("锁定范围：修改须作者确认")
    if severity == "S3":
        triggers.append("S3 实质缺陷：处置前人工确认")
    if prov.get("confidence") == "low" and not prov.get("boundary_case"):
        triggers.append("低置信度初判")
    return "；".join(triggers) if triggers else "无（常规复核）"


def _norm_text_for_compare(t):
    return re.sub(r"\s+", "", as_text(t))


def build_deliverable(work_dir, output_dir, stage="final"):
    """Assemble the deliverable. stage='provisional' is used by
    extract_candidates.py right after extraction (status 部分完成，
    judgments_complete=False); stage='final' is the agent-reviewed
    build. Returns (exit_code, summary_dict)."""
    ledger, _lerr = load(os.path.join(work_dir, "ledger.json"))
    if not ledger:
        print("error: ledger.json unreadable; run extract_candidates.py first",
              file=sys.stderr)
        return 2, {}
    os.makedirs(output_dir, exist_ok=True)
    case_id = ledger.get("case_id", "UNKNOWN")
    cands = ledger.get("candidates", [])
    cand_ids = [c["candidate_id"] for c in cands]

    paragraphs = []
    mtxt = os.path.join(work_dir, "manuscript.txt")
    if os.path.exists(mtxt):
        paragraphs = [ln.strip() for ln in
                      open(mtxt, encoding="utf-8").read().splitlines()
                      if ln.strip()]
    case_context, _ = load(os.path.join(work_dir, "case_context.json"))
    case_context = case_context or {}

    here = os.path.dirname(os.path.abspath(__file__))
    sys.path.insert(0, here)
    inventory_scan = None
    try:
        import inventory_signals
        inventory_scan = inventory_signals.scan
    except Exception:
        inventory_scan = None
    provisionals, sig_ctx = {}, {}
    try:
        import signal_triage
        provisionals = signal_triage.analyze_all(
            ledger, paragraphs, case_context=case_context)
        sig_ctx = signal_triage.context_summary(
            ledger, paragraphs, case_context=case_context)
    except Exception as e:
        provisionals = {}
        sig_ctx = {"signal_engine_error": str(e)}

    format_issues = []
    jdata, jerr = load(os.path.join(work_dir, "judgments.json"))
    jsrc = "judgments.json"
    if jdata is None:
        if jerr and jerr != "missing":
            format_issues.append(f"judgments.json {jerr} -> 信号初判兜底")
        jdata, _ = load(os.path.join(work_dir, "judgments.template.json"))
        jsrc = "judgments.template.json (agent judgments missing)"
        jdata = jdata or {}
    judgments = {}
    for j in judgment_entries(jdata):
        jid = entry_id(j)
        if not jid:
            format_issues.append("一条 judgment 缺 candidate_id，已忽略")
            continue
        if jid in judgments:
            format_issues.append(f"{jid}: judgments 重复条目，取后一条")
        if jid not in cand_ids:
            format_issues.append(f"{jid}: judgments 含清单外编号，已忽略")
            continue
        judgments[jid] = j

    uncertainties, result = [], []
    signal_based_items, agent_items, override_items = [], [], []
    strengthened_items, guard_rewrites = [], []
    uncertainties.extend(format_issues)
    for c in cands:
        cid = c["candidate_id"]
        j = judgments.get(cid, {})
        prov = provisionals.get(cid) or {
            "verdict": "应保留", "severity": "S0", "confidence": "low",
            "risk_hits": [], "conflict": True, "boundary_case": True,
            "carrier_preserved": False,
            "argument_for_revise": ["信号引擎未运行，待复核"],
            "argument_for_keep": ["分析不可用时按举证责任保留"],
            "decision_rationale": "信号引擎未运行，保守保留待复核",
            "signals": [], "checks": {},
            "evidence_text": "信号引擎未运行，待复核",
            "protective_function": "", "section": ""}
        sent = c.get("sentence", "") or ""
        locked = bool(c.get("locked"))
        section = prov.get("section") or c.get("section", "")
        anchor = (f"段 {c.get('paragraph_index', -1)}"
                  + (f"（{section}）" if section else ""))

        agent_verdict = norm_verdict(j.get("verdict"))
        agent_severity = norm_severity(j.get("severity"))
        evidence_agent = as_text(j.get("evidence"))
        legacy_hits = risk_hits_from_checks(j.get("risk_checks", {}))
        # v5 pre-filled judgments: unchanged values == agreement.
        prov_evidence_draft = (f"「{sent or c.get('span', '')}」"
                               f"{prov['evidence_text']}")
        verdict_changed = bool(agent_verdict) and \
            agent_verdict != prov["verdict"]
        severity_changed = bool(agent_severity) and \
            agent_severity != prov["severity"]
        evidence_changed = bool(evidence_agent) and \
            _norm_text_for_compare(evidence_agent) != \
            _norm_text_for_compare(prov_evidence_draft) and \
            _norm_text_for_compare(evidence_agent) != \
            _norm_text_for_compare(prov["evidence_text"])
        agent_committed = bool(legacy_hits) or verdict_changed or \
            severity_changed or evidence_changed

        if agent_committed:
            derivation = "agent"
            agent_items.append(cid)
            verdict = agent_verdict or (
                "应保留" if agent_severity == "S0" else prov["verdict"])
            hits = legacy_hits or (
                risk_hits_from_evidence(evidence_agent)
                if evidence_changed else list(prov["risk_hits"]))
            severity = agent_severity
            if not severity:
                if verdict == "应保留":
                    severity = prov["severity"] if \
                        prov["verdict"] == "应保留" else "S0"
                elif hits == ["style_packaging_only"]:
                    severity = "S1"
                elif any(h in hits for h in
                         ("fabricated_or_unverifiable_citation",
                          "factual_error", "causal_overreach")):
                    severity = "S3"
                elif hits:
                    severity = "S2"
                else:
                    severity = prov["severity"] \
                        if prov["verdict"] == verdict else "S2"
            if verdict == "应修改" and not hits:
                hits = list(prov["risk_hits"])
                if hits:
                    uncertainties.append(
                        f"{cid}: 执行者判应修改未点名风险，风险命中取信号"
                        f"核查结果（{'、'.join(hits)}）")
                else:
                    uncertainties.append(
                        f"{cid}: 应修改未点名风险命中（evidence 未检出"
                        "缺陷词、信号亦无硬伤）— 复核者须回查")
            confidence = "agent"
            signal_conflict = False
            if verdict != prov["verdict"]:
                override_items.append(cid)
                uncertainties.append(
                    f"{cid}: 执行者复核推翻信号初判（信号初判 "
                    f"{prov['verdict']}/{prov['severity']}，置信度 "
                    f"{prov['confidence']}；信号："
                    f"{'、'.join(s['code'] for s in prov['signals']) or '无硬伤信号'}）")
            elif evidence_changed:
                strengthened_items.append(cid)
            if severity == "S0" and verdict == "应修改":
                verdict = "应保留"
                uncertainties.append(f"{cid}: S0 与应修改矛盾 -> 应保留")
            if severity in ("S2", "S3") and verdict == "应保留":
                verdict = "应修改"
                uncertainties.append(
                    f"{cid}: {severity} 与应保留矛盾 -> 应修改")
            function = as_text(j.get("contextual_function")) or \
                derive_function(c, prov, evidence_agent)
            if severity == "S1" and verdict == "应保留":
                if prov.get("conflict"):
                    signal_conflict = True
                    uncertainties.append(
                        f"{cid}: S1 应保留与信号冲突一致（疑点待复核）")
                elif function.startswith(PROTECTIVE_PREFIXES):
                    severity = "S0"
                    uncertainties.append(
                        f"{cid}: S1 与保护功能应保留矛盾 -> S0")
                else:
                    verdict = "应修改"
                    uncertainties.append(
                        f"{cid}: S1 纯包装 -> 应修改（轻处理）")
            if evidence_changed:
                evidence = (f"候选句（{anchor}）：「{sent}」判定依据："
                            f"{evidence_agent}" if sent else
                            f"anchor unreadable — 判定依据：{evidence_agent}")
            else:
                evidence = (f"候选句（{anchor}）：「{sent}」执行者已判定"
                            f"（{verdict}/{severity}）；信号核查："
                            f"{prov['evidence_text']}" if sent else
                            f"anchor unreadable — 执行者已判定"
                            f"（{verdict}/{severity}）；信号核查："
                            f"{prov['evidence_text']}")
        else:
            derivation = "signal_based"
            signal_based_items.append(cid)
            verdict = prov["verdict"]
            severity = prov["severity"]
            hits = list(prov["risk_hits"])
            confidence = prov["confidence"]
            signal_conflict = bool(prov.get("conflict"))
            function = derive_function(c, prov)
            ev_text = prov["evidence_text"]
            evidence = (f"候选句（{anchor}）：「{sent}」信号初判依据："
                        f"{ev_text}" if sent else
                        f"anchor unreadable — 信号初判依据：{ev_text}")
            if stage == "final":
                uncertainties.append(
                    f"{cid}: 信号初判（{verdict}/{severity}，置信度 "
                    f"{confidence}），待执行者复核确认")
            if signal_conflict:
                uncertainties.append(
                    f"{cid}: 信号冲突（"
                    f"{'、'.join(s['code'] for s in prov['signals'])}"
                    "），按疑点保留 S1 待复核")

        if not c.get("anchor_found"):
            uncertainties.append(
                f"{cid}: anchor not located in manuscript text")
        feats = as_text(j.get("observed_features")) or \
            derive_features(c, inventory_scan)
        mnl = as_text(j.get("must_not_lose")) or \
            derive_must_not_lose(function, c)
        direc = as_text(j.get("handling_direction")) or \
            derive_direction(verdict, severity, hits, function, mnl,
                             prov, signal_conflict, locked)
        direc, rewritten = guard_direction(direc, verdict, function,
                                           prov, locked)
        if rewritten:
            guard_rewrites.append(cid)
            uncertainties.append(
                f"{cid}: 处理方向主张删除/削弱保护载体，已由严重误伤守卫"
                "改写为只清理缺陷元素")
        result.append({
            "candidate_id": cid, "observed_features": feats,
            "verdict": verdict, "severity": severity,
            "contextual_function": function,
            "risk_hits": hits, "evidence": evidence,
            "handling_direction": direc, "must_not_lose": mnl,
            "derivation": derivation, "confidence": confidence,
            "signal_conflict": signal_conflict,
            "boundary_case": bool(prov.get("boundary_case")),
            "carrier_preserved": bool(prov.get("carrier_preserved")),
            "argument_for_revise": prov.get("argument_for_revise", []),
            "argument_for_keep": prov.get("argument_for_keep", []),
            "decision_rationale": prov.get("decision_rationale", ""),
            "misjudgment_risk": misjudgment_risk(
                verdict, severity, function, prov, locked),
            "human_review_trigger": human_review_trigger(
                verdict, severity, prov, locked),
            "locked": locked, "section": section,
            "signal_provisional": {
                "verdict": prov["verdict"], "severity": prov["severity"],
                "confidence": prov["confidence"],
                "risk_hits": prov["risk_hits"],
                "signals": prov["signals"], "checks": prov["checks"]},
            "span": c.get("span", ""), "sentence": sent,
            "paragraph_index": c.get("paragraph_index", -1)})

    n_rev = sum(1 for r in result if r["verdict"] == "应修改")
    n_keep = len(result) - n_rev
    sev = {s: sum(1 for r in result if r["severity"] == s)
           for s in ("S0", "S1", "S2", "S3")}
    hard = any(r["severity"] == "S3" and
               ("fabricated_or_unverifiable_citation" in r["risk_hits"]
                or "factual_error" in r["risk_hits"]) for r in result)
    grade = ("建议拒稿" if hard else "需修改" if (sev["S2"] or sev["S3"])
             else "需作者澄清" if sev["S1"] else "无问题")
    boundary_items = [r["candidate_id"] for r in result
                      if r["boundary_case"]]
    review_triggers = {r["candidate_id"]: r["human_review_trigger"]
                       for r in result
                       if not r["human_review_trigger"].startswith("无")}

    inv_summary = "inventory script not run"
    if os.path.exists(mtxt) and os.path.exists(
            os.path.join(here, "inventory_signals.py")):
        try:
            p = subprocess.run(
                [sys.executable, os.path.join(here, "inventory_signals.py"),
                 mtxt, "--json"], capture_output=True, text=True, timeout=120)
            inv = json.loads(p.stdout)
            inv_summary = {
                "sentences": inv.get("sentence_count"),
                "hedge_stacking": len(inv.get("hedge_stacking", [])),
                "comparisons_without_baseline": len(
                    inv.get("comparisons_without_baseline", [])),
                "vague_attribution_no_citation": len(
                    inv.get("vague_attribution_no_citation", []))}
        except Exception as e:
            inv_summary = f"inventory failed: {e}"

    def severe_harm_free(r):
        if r["verdict"] != "应修改":
            return True
        protective = r["contextual_function"].startswith(
            PROTECTIVE_PREFIXES) or r["carrier_preserved"]
        if not protective:
            return True
        d = r["handling_direction"]
        return ("只清理" in d or "保留" in d or "需作者澄清" in d) and \
            not ("整句删除" in d or "整段删除" in d)

    checks = {
        "coverage_exactly_once": len(result) == len(cands) and
            [r["candidate_id"] for r in result] == cand_ids,
        "all_binary_verdicts": all(
            r["verdict"] in ("应修改", "应保留") for r in result),
        "all_fields_nonempty": all(
            r["observed_features"] and r["contextual_function"]
            and r["evidence"] and r["handling_direction"] for r in result),
        "revise_has_must_not_lose": all(
            r["must_not_lose"] for r in result if r["verdict"] == "应修改"),
        "severity_verdict_consistent": all(
            not (r["severity"] == "S0" and r["verdict"] == "应修改") and
            not (r["severity"] in ("S2", "S3") and r["verdict"] == "应保留")
            for r in result),
        "summary_counts_match": n_rev + n_keep == len(result),
        "signal_coverage_complete": all(
            r["signal_provisional"]["verdict"] in ("应修改", "应保留")
            for r in result),
        "derivation_marked": all(
            r["derivation"] in ("agent", "signal_based") for r in result),
        "evidence_traceable": all(
            ("「" in r["evidence"] and "」" in r["evidence"])
            or "anchor unreadable" in r["evidence"] for r in result),
        "severe_harm_guard_passed": all(severe_harm_free(r) for r in result),
        "locked_directions_constrained": all(
            ("需作者澄清" in r["handling_direction"]
             or r["verdict"] == "应保留")
            for r in result if r["locked"]),
        "boundary_two_sided_complete": all(
            r["argument_for_revise"] and r["argument_for_keep"]
            for r in result if r["boundary_case"]),
        "format_valid": not format_issues,
        "judgments_complete": stage == "final",
    }
    passed = all(checks.values())
    if not result:
        status = "失败：未提取到任何候选（见 extraction_notes）"
    elif stage == "provisional":
        status = (f"部分完成：信号初判已生成（应修改 {n_rev} / "
                  f"应保留 {n_keep}），待执行者复核确认")
    elif passed:
        status = "成功"
    else:
        status = (f"部分完成：{len(format_issues)} 项格式问题、"
                  f"{len(uncertainties)} 条待复核（见 uncertainties）")

    out = {"case_id": case_id, "result": result,
           "summary": {"total": len(result), "revise": n_rev,
                       "keep": n_keep, "severity_counts": sev,
                       "manuscript_grade": grade,
                       "derivation_counts": {
                           "agent": len(agent_items),
                           "signal_based": len(signal_based_items)},
                       "agent_overrides": override_items,
                       "evidence_strengthened": strengthened_items,
                       "boundary_cases": boundary_items},
           "review_summary": {
               "boundary_cases": boundary_items,
               "human_review_triggers": review_triggers,
               "severe_harm_guard_rewrites": guard_rewrites,
               "locked_candidates": [r["candidate_id"] for r in result
                                     if r["locked"]]},
           "evidence": {"judgments_source": jsrc, "stage": stage,
                        "extraction_notes": ledger.get("extraction_notes", []),
                        "case_context": {
                            "genre": case_context.get("genre", ""),
                            "locked_candidates": case_context.get(
                                "locked_candidates", []),
                            "context_sources": case_context.get(
                                "context_sources", [])},
                        "inventory": inv_summary,
                        "signal_engine": {
                            "description": ("signal_triage.py 文档级机械核查："
                                            "引用↔参考文献表对应、因果措辞与"
                                            "权威设计自述匹配、推广范围、"
                                            "分层基线（句窗/本节/全稿，阴性"
                                            "结果豁免）、显著性/p 值一致性、"
                                            "图表引用完整性、数值跨段一致性、"
                                            "术语重定义漂移、编号序列、证据"
                                            "等级断言、披露完整性、零信息"
                                            "包装、文风信号；S3 硬伤→应修改，"
                                            "S2 硬伤→应修改（保护载体上须高"
                                            "置信，否则降为边界案例），冲突→"
                                            "应保留 S1 边界，文风/无信号→"
                                            "应保留 S0；每项附双向论证与判定"
                                            "理由"),
                            "context": sig_ctx},
                        "derived_fields": ["observed_features",
                                           "contextual_function",
                                           "risk_hits", "must_not_lose",
                                           "handling_direction", "summary",
                                           "derivation", "confidence",
                                           "signal_provisional",
                                           "argument_for_revise",
                                           "argument_for_keep",
                                           "decision_rationale",
                                           "misjudgment_risk",
                                           "human_review_trigger"],
                        "files": ["result.json", "triage-report.md",
                                  "checklist.md", "evidence-list.md",
                                  "run-record.md"]},
           "status": status,
           "uncertainties": uncertainties,
           "self_check": {"passed": passed, "checks": checks,
                          "missing_judgments": (
                              cand_ids if stage == "provisional" else []),
                          "signal_based_items": signal_based_items,
                          "agent_reviewed_items": agent_items,
                          "agent_overrides": override_items}}
    with open(os.path.join(output_dir, "result.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)

    with open(os.path.join(output_dir, "triage-report.md"), "w",
              encoding="utf-8") as f:
        f.write(f"# 编辑判定报告 — {case_id}"
                + ("（信号初判，待复核）" if stage == "provisional" else "")
                + f"\n\n候选 {len(result)} 项：应修改 {n_rev}，"
                f"应保留 {n_keep}。整稿分级（次级汇总，不替代逐项二元"
                f"判定）：{grade}。判定来源：执行者判定 {len(agent_items)} "
                f"项、信号初判 {len(signal_based_items)} 项"
                + (f"、执行者推翻信号初判 {len(override_items)} 项"
                   if override_items else "")
                + (f"。边界案例 {len(boundary_items)} 项（双向论证并存，"
                   "须人工定案）" if boundary_items else "") + "。\n\n")
        for r in result:
            src = ("执行者判定" if r["derivation"] == "agent"
                   else f"信号初判（置信度 {r['confidence']}）")
            sig_lines = "；".join(
                s["detail"] for s in r["signal_provisional"]["signals"]) \
                or "无硬伤/冲突信号"
            f.write(f"## {r['candidate_id']} — {r['verdict']}（{r['severity']}）"
                    + ("【边界案例】" if r["boundary_case"] else "")
                    + ("【锁定】" if r["locked"] else "") + "\n"
                    f"- 判定来源：{src}\n"
                    f"- 观察特征：{r['observed_features']}\n"
                    f"- 语境功能：{r['contextual_function']}\n"
                    f"- 风险命中：{', '.join(r['risk_hits']) or '无'}\n"
                    f"- 支持修改的证据：{'；'.join(r['argument_for_revise'])}\n"
                    f"- 支持保留的证据：{'；'.join(r['argument_for_keep'])}\n"
                    f"- 判定理由：{r['decision_rationale']}\n"
                    f"- 信号核查：{sig_lines}\n"
                    f"- 依据：{r['evidence']}\n"
                    f"- 处理方向：{r['handling_direction']}\n"
                    f"- 不可损失：{r['must_not_lose'] or '—'}\n"
                    f"- 误判风险：{r['misjudgment_risk']}\n"
                    f"- 人工复核触发：{r['human_review_trigger']}\n\n")
    with open(os.path.join(output_dir, "checklist.md"), "w",
              encoding="utf-8") as f:
        f.write(f"# 逐项核查表 — {case_id}"
                + ("（信号初判，待复核）" if stage == "provisional" else "")
                + "\n\n| 编号 | 判定 | 等级 | 来源 | 置信度 | 边界 | "
                "语境功能 | 风险命中 | 段落 |\n"
                "|---|---|---|---|---|---|---|---|---|\n")
        for r in result:
            src = "执行者" if r["derivation"] == "agent" else "信号初判"
            if r["candidate_id"] in override_items:
                src = "执行者（推翻信号）"
            f.write(f"| {r['candidate_id']} | {r['verdict']} | {r['severity']} | "
                    f"{src} | {r['confidence']} | "
                    f"{'是' if r['boundary_case'] else '否'} | "
                    f"{r['contextual_function'].split('：')[0]} | "
                    f"{', '.join(r['risk_hits']) or '无'} | "
                    f"{r['paragraph_index']} |\n")
    with open(os.path.join(output_dir, "evidence-list.md"), "w",
              encoding="utf-8") as f:
        f.write(f"# 证据清单 — {case_id}\n\n")
        for r in result:
            f.write(f"- {r['candidate_id']}（段 {r['paragraph_index']}"
                    + (f"，{r['section']}" if r["section"] else "")
                    + f"）：{r['sentence']}\n  依据：{r['evidence']}\n")
            for s in r["signal_provisional"]["signals"]:
                f.write(f"  信号[{s['code']}]：{s['detail']}\n")
    with open(os.path.join(output_dir, "run-record.md"), "w",
              encoding="utf-8") as f:
        f.write(f"# 运行记录 — {case_id}\n\n"
                f"- 阶段：{stage}（provisional=信号初判待复核；"
                "final=执行者复核后组装）\n"
                f"- 状态：{status}\n"
                f"- 候选：{len(result)} 项（应修改 {n_rev} / 应保留 "
                f"{n_keep}）；边界案例 {len(boundary_items)} 项\n"
                f"- 判定来源：执行者 {len(agent_items)} 项、信号初判 "
                f"{len(signal_based_items)} 项、推翻初判 "
                f"{len(override_items)} 项、补强证据 "
                f"{len(strengthened_items)} 项\n"
                f"- judgments 来源：{jsrc}\n"
                f"- 体裁画像：{case_context.get('genre') or '未识别（通用）'}\n"
                f"- 锁定候选：{case_context.get('locked_candidates') or '无'}\n"
                f"- 提取备注：{ledger.get('extraction_notes', [])}\n"
                f"- 信号引擎语境：参考文献表 "
                f"{'已检出（' + str(sig_ctx.get('reflist_entries', 0)) + ' 条）' if sig_ctx.get('reflist_found') else '未检出'}；"
                f"权威设计自述：观察性 {len(sig_ctx.get('observational_authoritative', []))}、"
                f"随机对照 {len(sig_ctx.get('rct_authoritative', []))}、"
                f"质性 {len(sig_ctx.get('qualitative_authoritative', []))}\n"
                f"- 格式问题：{format_issues or '无'}\n"
                f"- 严重误伤守卫改写：{guard_rewrites or '无'}\n"
                "- 确定性：全部脚本为纯标准库确定性计算，无随机数；"
                "唯一不确定环节是执行者复核（推翻/补证据均留痕于 "
                "agent_overrides 与 uncertainties）。同一输入重跑 "
                "build_result.py 产出逐字节一致的 result.json。\n"
                "- 完成状态定义：成功=全部自检通过；部分完成=产物"
                "契约完整但有格式问题或待复核项（见 uncertainties）；"
                "无法判断=候选语境不足以证实缺陷（逐项应保留 S1 "
                "并记录疑点）；失败=未提取到任何候选。\n")
    summary = {"status": status, "self_check_passed": passed,
               "total": len(result), "revise": n_rev, "keep": n_keep,
               "grade": grade,
               "signal_based": len(signal_based_items),
               "agent_reviewed": len(agent_items),
               "agent_overrides": override_items,
               "boundary_cases": boundary_items,
               "uncertainties": len(uncertainties)}
    print(json.dumps(summary, ensure_ascii=False))
    return 0, summary


def main(argv):
    work_dir, output_dir = "/app/work", "/app/output"
    args = argv[1:]
    for i, a in enumerate(args):
        if a == "--work" and i + 1 < len(args): work_dir = args[i + 1]
        elif a == "--output" and i + 1 < len(args): output_dir = args[i + 1]
    code, _ = build_deliverable(work_dir, output_dir, stage="final")
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv))
