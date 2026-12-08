#!/usr/bin/env python3
"""Assemble + validate the triage deliverable from ledger + judgments.

v4 signal-derived contract: signal_triage.py first derives a
mechanical provisional judgment per candidate (citation<->
reference-list matching, causal wording vs study design, scope,
baseline, significance/p-value consistency, disclosure, style).
The agent's job in <work>/judgments.json is review-and-override:
  * agree with the provisional -> leave the 3 fields blank (or
    copy them); the provisional stands, derivation=signal_based;
  * override -> fill verdict (+ one-sentence reason in
    evidence); the agent judgment wins, derivation=agent, and
    the override is recorded;
  * strengthen evidence -> replace evidence with a more specific
    quote + check outcome.
Items with an agent verdict/severity keep v3 normalization
(aliases, numeric severities, list/dict evidence, legacy v2
9-field judgments take precedence). Unfilled items take the
signal provisional — real verdicts with traceable mechanical
findings, never an empty "未核查" shell. Every result item
carries derivation, confidence and the full signal_provisional
block so the derivation is auditable either way.

Reads  <work>/ledger.json, <work>/manuscript.txt and
<work>/judgments.json (falls back to judgments.template.json).
Writes <output>/result.json, triage-report.md, checklist.md,
evidence-list.md.

Exit 0 = deliverable written (check self_check in result.json);
2 = ledger unreadable. Stdlib only.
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

# Evidence keyword -> risk hit (agent-filled items). Negated
# mentions ("无虚构引用") are filtered by a short look-behind.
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
    if not feats:
        feats.append(f"候选表达「{span}」" if span else "脚本标记的候选表达")
    return "；".join(dict.fromkeys(feats))


def derive_function(cand, evidence=""):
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
    sent = cand.get("sentence", "") or ""
    anchors = re.findall(
        r"\d+(?:\.\d+)?\s*(?:%|％|倍|例|mm|cm|kg|mg|°C|年)?", sent)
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
    if anchors:
        out += f"；句中数值锚点（{', '.join(anchors[:4])}）"
    return out


def derive_direction(verdict, severity, hits, function, mnl,
                     signal_conflict=False):
    if verdict == "应保留":
        if signal_conflict:
            return (f"疑点保留待复核：信号冲突未定修改，保护"
                    f"{function.split('：')[0]}不作修改；复核者须回查"
                    f"冲突信号（不可损失：{mnl}）")
        return (f"保护{function.split('：')[0]}：不作修改；"
                f"不得删除或削弱其承担的功能（不可损失：{mnl}）")
    labels = "、".join(RISK_LABEL[h] for h in hits) or "已确认的编辑缺陷"
    if severity == "S1":
        return (f"轻处理：只清理包装元素（{labels}）；"
                f"不可损失：{mnl}")
    if severity == "S3":
        return (f"实质修改（需作者澄清）：{labels}缺陷成立，但事实修复须"
                f"作者提供真实来源或设计依据，编辑只清理越界断言、"
                f"不代拟事实；不可损失：{mnl}")
    return (f"实质修改：清理{labels}缺陷元素；不可损失：{mnl}")


def main(argv):
    work_dir, output_dir = "/app/work", "/app/output"
    args = argv[1:]
    for i, a in enumerate(args):
        if a == "--work" and i + 1 < len(args): work_dir = args[i + 1]
        elif a == "--output" and i + 1 < len(args): output_dir = args[i + 1]
    ledger, _lerr = load(os.path.join(work_dir, "ledger.json"))
    if not ledger:
        print("error: ledger.json unreadable; run extract_candidates.py first",
              file=sys.stderr)
        return 2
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
        provisionals = signal_triage.analyze_all(ledger, paragraphs)
        sig_ctx = signal_triage.context_summary(ledger, paragraphs)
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
    uncertainties.extend(format_issues)
    for c in cands:
        cid = c["candidate_id"]
        j = judgments.get(cid, {})
        prov = provisionals.get(cid) or {
            "verdict": "应保留", "severity": "S0", "confidence": "low",
            "risk_hits": [], "conflict": True, "signals": [],
            "checks": {}, "evidence_text": "信号引擎未运行，待复核",
            "protective_function": ""}
        agent_verdict = norm_verdict(j.get("verdict"))
        agent_severity = norm_severity(j.get("severity"))
        evidence_agent = as_text(j.get("evidence"))
        legacy_hits = risk_hits_from_checks(j.get("risk_checks", {}))
        agent_committed = bool(agent_verdict or agent_severity
                               or legacy_hits)
        sent = c.get("sentence", "") or ""

        if agent_committed:
            derivation = "agent"
            agent_items.append(cid)
            verdict = agent_verdict or (
                "应保留" if agent_severity == "S0" else "应修改")
            hits = legacy_hits or (
                risk_hits_from_evidence(evidence_agent)
                if evidence_agent else [])
            severity = agent_severity
            if not severity:
                if verdict == "应保留":
                    severity = "S0"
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
            if severity == "S0" and verdict == "应修改":
                verdict = "应保留"
                uncertainties.append(f"{cid}: S0 与应修改矛盾 -> 应保留")
            if severity in ("S2", "S3") and verdict == "应保留":
                verdict = "应修改"
                uncertainties.append(
                    f"{cid}: {severity} 与应保留矛盾 -> 应修改")
            function = as_text(j.get("contextual_function")) or \
                derive_function(c, evidence_agent or prov["evidence_text"])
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
            if evidence_agent:
                evidence = (f"候选句（段 {c.get('paragraph_index', -1)}）："
                            f"「{sent}」判定依据：{evidence_agent}"
                            if sent else
                            f"anchor unreadable — 判定依据：{evidence_agent}")
            else:
                evidence = (f"候选句（段 {c.get('paragraph_index', -1)}）："
                            f"「{sent}」执行者已判定（{verdict}/{severity}）"
                            f"但未填写依据；信号核查：{prov['evidence_text']}"
                            if sent else
                            f"anchor unreadable — 执行者已判定"
                            f"（{verdict}/{severity}）但未填写依据；"
                            f"信号核查：{prov['evidence_text']}")
                uncertainties.append(
                    f"{cid}: 执行者判定未填写 evidence，依据取信号核查记录")
        else:
            derivation = "signal_based"
            signal_based_items.append(cid)
            verdict = prov["verdict"]
            severity = prov["severity"]
            hits = list(prov["risk_hits"])
            confidence = prov["confidence"]
            signal_conflict = bool(prov.get("conflict"))
            function = derive_function(c, prov["evidence_text"])
            ev_text = prov["evidence_text"]
            if evidence_agent:
                ev_text += f"；执行者补充依据：{evidence_agent}"
            evidence = (f"候选句（段 {c.get('paragraph_index', -1)}）："
                        f"「{sent}」信号初判依据：{ev_text}" if sent else
                        f"anchor unreadable — 信号初判依据：{ev_text}")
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
                             signal_conflict)
        result.append({
            "candidate_id": cid, "observed_features": feats,
            "verdict": verdict, "severity": severity,
            "contextual_function": function,
            "risk_hits": hits, "evidence": evidence,
            "handling_direction": direc, "must_not_lose": mnl,
            "derivation": derivation, "confidence": confidence,
            "signal_conflict": signal_conflict,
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
        "format_valid": not format_issues,
    }
    passed = all(checks.values())
    status = "成功" if passed else (
        f"部分完成：{len(format_issues)} 项格式问题、"
        f"{len(uncertainties)} 条待复核（见 uncertainties）")
    if not result:
        status = "失败：未提取到任何候选（见 extraction_notes）"

    out = {"case_id": case_id, "result": result,
           "summary": {"total": len(result), "revise": n_rev,
                       "keep": n_keep, "severity_counts": sev,
                       "manuscript_grade": grade,
                       "derivation_counts": {
                           "agent": len(agent_items),
                           "signal_based": len(signal_based_items)},
                       "agent_overrides": override_items},
           "evidence": {"judgments_source": jsrc,
                        "extraction_notes": ledger.get("extraction_notes", []),
                        "inventory": inv_summary,
                        "signal_engine": {
                            "description": ("signal_triage.py 机械核查：引用↔"
                                            "参考文献表对应、因果措辞与设计"
                                            "匹配、推广范围、比较基线、显著性"
                                            "/p 值一致性、披露完整性、文风"
                                            "信号；硬伤信号→应修改，信号冲突"
                                            "→应保留 S1 待复核，文风/无信号"
                                            "→应保留 S0"),
                            "context": sig_ctx},
                        "derived_fields": ["observed_features",
                                           "contextual_function",
                                           "risk_hits", "must_not_lose",
                                           "handling_direction", "summary",
                                           "derivation", "confidence",
                                           "signal_provisional"],
                        "files": ["result.json", "triage-report.md",
                                  "checklist.md", "evidence-list.md"]},
           "status": status,
           "uncertainties": uncertainties,
           "self_check": {"passed": passed, "checks": checks,
                          "missing_judgments": [],
                          "signal_based_items": signal_based_items,
                          "agent_reviewed_items": agent_items,
                          "agent_overrides": override_items}}
    with open(os.path.join(output_dir, "result.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)

    with open(os.path.join(output_dir, "triage-report.md"), "w",
              encoding="utf-8") as f:
        f.write(f"# 编辑判定报告 — {case_id}\n\n候选 {len(result)} 项："
                f"应修改 {n_rev}，应保留 {n_keep}。"
                f"整稿分级（次级汇总，不替代逐项二元判定）：{grade}。"
                f"判定来源：执行者判定 {len(agent_items)} 项、信号初判 "
                f"{len(signal_based_items)} 项"
                + (f"、执行者推翻信号初判 {len(override_items)} 项"
                   if override_items else "") + "。\n\n")
        for r in result:
            src = ("执行者判定" if r["derivation"] == "agent"
                   else f"信号初判（置信度 {r['confidence']}）")
            sig_lines = "；".join(
                s["detail"] for s in r["signal_provisional"]["signals"]) \
                or "无硬伤/冲突信号"
            f.write(f"## {r['candidate_id']} — {r['verdict']}（{r['severity']}）\n"
                    f"- 判定来源：{src}\n"
                    f"- 观察特征：{r['observed_features']}\n"
                    f"- 语境功能：{r['contextual_function']}\n"
                    f"- 风险命中：{', '.join(r['risk_hits']) or '无'}\n"
                    f"- 信号核查：{sig_lines}\n"
                    f"- 依据：{r['evidence']}\n"
                    f"- 处理方向：{r['handling_direction']}\n"
                    f"- 不可损失：{r['must_not_lose'] or '—'}\n\n")
    with open(os.path.join(output_dir, "checklist.md"), "w",
              encoding="utf-8") as f:
        f.write(f"# 逐项核查表 — {case_id}\n\n| 编号 | 判定 | 等级 | 来源 | "
                "置信度 | 语境功能 | 风险命中 | 段落 |\n"
                "|---|---|---|---|---|---|---|---|\n")
        for r in result:
            src = "执行者" if r["derivation"] == "agent" else "信号初判"
            if r["candidate_id"] in override_items:
                src = "执行者（推翻信号）"
            f.write(f"| {r['candidate_id']} | {r['verdict']} | {r['severity']} | "
                    f"{src} | {r['confidence']} | "
                    f"{r['contextual_function'].split('：')[0]} | "
                    f"{', '.join(r['risk_hits']) or '无'} | "
                    f"{r['paragraph_index']} |\n")
    with open(os.path.join(output_dir, "evidence-list.md"), "w",
              encoding="utf-8") as f:
        f.write(f"# 证据清单 — {case_id}\n\n")
        for r in result:
            f.write(f"- {r['candidate_id']}（段 {r['paragraph_index']}）："
                    f"{r['sentence']}\n  依据：{r['evidence']}\n")
            for s in r["signal_provisional"]["signals"]:
                f.write(f"  信号[{s['code']}]：{s['detail']}\n")
    print(json.dumps({"status": status, "self_check_passed": passed,
                      "total": len(result), "revise": n_rev, "keep": n_keep,
                      "grade": grade,
                      "signal_based": len(signal_based_items),
                      "agent_reviewed": len(agent_items),
                      "agent_overrides": override_items,
                      "uncertainties": len(uncertainties)},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
