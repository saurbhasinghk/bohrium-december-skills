"""Decompose: rival-hypothesis generation + discriminating retrieval plan.

Route (distinct from facet decomposition): the research question is turned
into competing hypotheses that make different predictions. Retrieval is
ordered by discriminating power — evidence that separates rivals first —
with an explicit stopping rule (two consecutive non-discriminating rounds).
"""
import re
from collections import Counter

STOP_CJK = set("的了是在和与及对为以中上个一不有被把将从到也而或但如其这那之等可")
COMPARE_MARKERS = ["是否", "能否", "优于", "相比", "比较", "影响", "vs", "versus", "compared"]
CONDITION_PATTERNS = [
    (r"pH\s*[=<>≤≥]?\s*(\d+(?:\.\d+)?)", "pH"),
    (r"(\d+(?:\.\d+)?)\s*(?:°C|℃|摄氏度)", "温度"),
    (r"(\d+(?:\.\d+)?)\s*V(?![A-Za-z])", "电压"),
    (r"(\d+(?:\.\d+)?)\s*(?:mg/L|mmol/L|mol/L|g/L|ppm|%)", "浓度/占比"),
    (r"(\d+(?:\.\d+)?)\s*(?:h|小时|天|周|次循环|次)", "时长/循环"),
    (r"(\d+(?:\.\d+)?)\s*(?:MPa|kPa|GPa)", "压力"),
]


def key_terms(question, corpus_text, top=14):
    """Mine distinctive terms: question segments split on function words,
    plus corpus-frequent 3-4 grams selected greedily without substring junk."""
    terms = []
    for m in re.findall(r"[A-Za-z][A-Za-z0-9\-]{2,}", question):
        if m not in terms:
            terms.append(m)
    segments = []
    for run in re.findall(r"[一-鿿]{2,}", question):
        for seg in re.split(r"[在的下是否足以支持什么如何哪些与和及对为以中上个一不有被把将从到也而或但如其这那之等可了是]+", run):
            if len(seg) >= 2:
                segments.append(seg)
    for seg in segments:
        if seg not in terms:
            terms.append(seg)
    grams = Counter()
    for seg in segments:
        for n in (4, 3):
            for i in range(len(seg) - n + 1):
                g = seg[i:i + n]
                grams[g] = corpus_text.count(g)
    for g, c in sorted(grams.items(), key=lambda kv: (-kv[1], -len(kv[0]))):
        if c < 2 or len(terms) >= top:
            continue
        if any(g in t or t in g for t in terms):
            continue
        terms.append(g)
    return terms[:top]


def extract_conditions(text):
    found = {}
    for pat, name in CONDITION_PATTERNS:
        vals = []
        for m in re.finditer(pat, text):
            try:
                vals.append(float(m.group(1)))
            except ValueError:
                pass
        if vals:
            found[name] = sorted(set(vals))
    for kw in ("真实水体", "实际工况", "高温", "低温", "高压", "长循环", "高电压", "酸性", "碱性", "中性"):
        if kw in text:
            found.setdefault("定性条件", []).append(kw)
    return found


def build_hypotheses(question, terms, corpus_text):
    """Create rival hypotheses H1..H4 with predictions and falsifiers."""
    core = terms[0] if terms else "研究对象"
    conditions = extract_conditions(question + "\n" + corpus_text[:20000])
    cond_names = list(conditions.keys()) or ["关键条件"]
    hyps = [
        {"id": "H1", "stance": "affirmative",
         "statement": f"{core}相关效应总体成立：在题面条件下结论方向为肯定。",
         "prediction": "多数可用证据方向一致支持，且数值落在同一量级区间。",
         "falsifier": "同等条件下出现高质量反驳证据且无法被条件差异解释。",
         "depends_on": []},
        {"id": "H2", "stance": "conditional",
         "statement": f"效应有条件成立：结论随{'、'.join(cond_names[:3])}变化而反转或衰减。",
         "prediction": "支持与反驳证据按条件参数分层，条件区间不重叠。",
         "falsifier": "同条件区间内仍出现同等强度双向证据。",
         "depends_on": ["H1"]},
        {"id": "H3", "stance": "null_or_opposite",
         "statement": "效应不成立或方向相反：肯定结论是条件/测量/选择偏倚的产物。",
         "prediction": "反驳证据在同等条件下占优，或支持证据质量系统性偏弱。",
         "falsifier": "多来源高质量支持证据在同等条件下一致。",
         "depends_on": ["H1"]},
        {"id": "H4", "stance": "mechanism_alternative",
         "statement": "表观效应真实但机制解释不同：需机制层证据区分。",
         "prediction": "效应数值一致，但机制描述互相矛盾或缺失。",
         "falsifier": "机制证据与效应证据同向闭合且无替代解释残留。",
         "depends_on": ["H1", "H2"]},
    ]
    subqs = [
        {"id": "SQ1", "question": f"{core}的效应方向与量级是什么？", "hypotheses": ["H1", "H3"],
         "depends_on": [], "evidence_requirement": "带数值与定位的方向性证据（支持/反驳均可）。"},
        {"id": "SQ2", "question": f"效应随{'、'.join(cond_names[:3])}如何变化，边界在哪里？",
         "hypotheses": ["H2"], "depends_on": ["SQ1"],
         "evidence_requirement": "带条件参数（数值或定性）的证据，可与 SQ1 证据比对条件区间。"},
        {"id": "SQ3", "question": "机制解释是否闭合，是否存在替代机制？", "hypotheses": ["H4"],
         "depends_on": ["SQ1", "SQ2"],
         "evidence_requirement": "机制描述句（因果/路径/界面/反应等）且可回链原文。"},
        {"id": "SQ4", "question": "哪些条件/人群/场景尚无可用证据覆盖？", "hypotheses": ["H1", "H2", "H3", "H4"],
         "depends_on": ["SQ1", "SQ2", "SQ3"],
         "evidence_requirement": "覆盖矩阵缺口本身即结论；每缺口须给下一步判别性检索式。"},
    ]
    plan = []
    for i, sq in enumerate(subqs, 1):
        plan.append({
            "order": i, "sub_question": sq["id"],
            "discriminating_power": "high" if i <= 2 else "medium",
            "queries": [f"{core} {t}" for t in terms[1:4]] or [core],
            "sources": "题面给定材料全集（无活检索授权时不外扩）",
            "stopping_rule": "连续两轮新增证据不改变任一假设存活状态即停；冲突未裁定前不停。",
            "depends_on": sq["depends_on"],
        })
    return hyps, subqs, plan
