"""Probe: extract routing evidence from case.json + task.md.

Evidence-weighted approach: every routing signal is a scored
observation with a source span, never a bare keyword hit.
Substring traps (未来/不断/不少 containing 未/不) are neutralized
by a protected-compound lexicon checked before polarity counting.
"""
import json, re

PROTECTED = ["未来", "不断", "不少", "不时", "未必", "不但", "不仅", "无比", "未尝"]
NEG_TOKENS = ["未观察到", "未发现", "未见", "没有", "未", "无显著", "不显著", "不能", "不会", "并非", "不"]
HEDGE_REDUNDANT = ["在某种程度上", "在一定程度上", "值得注意的是，", "值得注意的是", "可以说", "某种意义上", "相对而言，", "相对而言"]
QUALIFIER_KEEP = ["样本量", "仅限于", "未观察到", "未发现", "阴性", "置信区间", "随访", "入组", "排除标准", "局限", "p =", "p=", "P =", "P="]

ACTION_SIGNALS = {
    "draft": [("起草", 3), ("补写", 3), ("写一段", 2), ("撰写", 3), ("draft", 3)],
    "clean": [("清理", 3), ("改稿", 3), ("润色", 2), ("修改", 2), ("改一下", 2), ("改成可投稿", 3), ("清稿", 3)],
    "translate_faithful": [("译成英文", 3), ("翻译", 2), ("译给我核对", 4), ("保留原意", 4), ("原文译本", 3), ("translate", 3)],
    "quote": [("照录", 4), ("原样摘录", 4), ("引用原话", 4), ("逐字", 3), ("摘录", 3)],
    "judge": [("行不行", 4), ("判断", 3), ("评价一下", 3), ("写得怎么样", 4), ("是否合理", 3)],
}
VAGUE = ["再处理一下", "处理一下", "弄一下", "看看这个"]
VERSION_SIGNALS = {"original": ["原稿", "原文", "原始稿"], "revised": ["改稿", "修订稿", "新版", "修改稿"]}
PURPOSE_FAITHFUL = ["核对", "存档", "对照", "供作者核对"]
PURPOSE_SUBMIT = ["投稿", "可直接投稿", "提交版", "终稿"]

def strip_protected(text):
    t = text
    for w in PROTECTED:
        t = t.replace(w, "·" * len(w))
    return t

def negation_profile(text):
    """Count negations trap-safely. Returns (count, hits)."""
    t = strip_protected(text or "")
    hits = []
    for tok in sorted(NEG_TOKENS, key=len, reverse=True):
        n = t.count(tok)
        if n:
            hits.append({"token": tok, "count": n})
            t = t.replace(tok, "·" * len(tok))
    return sum(h["count"] for h in hits), hits

def score_actions(request):
    scores = {}
    for action, sigs in ACTION_SIGNALS.items():
        s, ev = 0, []
        for phrase, w in sigs:
            if phrase in request:
                s += w; ev.append({"signal": phrase, "weight": w})
        scores[action] = {"score": s, "evidence": ev}
    return scores

def detect_scope(request):
    m = re.search(r"只改([^，。；]+)", request)
    if m: return {"level": "scoped", "target": m.group(1).strip()}
    m = re.search(r"第([一二三四五六七八九十\d]+)段", request)
    if m: return {"level": "paragraph", "target": "第" + m.group(1) + "段"}
    if "首句" in request: return {"level": "sentence", "target": "首句"}
    if "全文" in request or "整节" in request or "讨论" in request:
        return {"level": "section", "target": "讨论" if "讨论" in request else "全文"}
    return {"level": "whole", "target": "全文"}

def detect_version(request, materials):
    named = None
    for ver, words in VERSION_SIGNALS.items():
        if any(w in request for w in words):
            named = ver
    kinds = [m.get("kind", "") for m in materials]
    return {"named": named, "materials_kinds": kinds,
            "multi_version": ("original" in kinds and "revised" in kinds)}

def probe(case, task_text=""):
    req = case.get("current_request", "")
    mats = case.get("materials", [])
    scores = score_actions(req)
    ranked = sorted(scores.items(), key=lambda kv: -kv[1]["score"])
    top, second = ranked[0], ranked[1]
    vague = any(v in req for v in VAGUE)
    ver = detect_version(req, mats)
    purpose = "faithful" if any(p in req for p in PURPOSE_FAITHFUL) else (
        "submit" if any(p in req for p in PURPOSE_SUBMIT) else "unspecified")
    ambiguity = bool(vague and ver["multi_version"] and ver["named"] is None)
    if top[1]["score"] == 0 and vague:
        ambiguity = True
    margin = top[1]["score"] - second[1]["score"]
    if top[1]["score"] > 0 and margin == 0:
        ambiguity = True
    return {
        "action_scores": scores,
        "top_action": top[0] if top[1]["score"] > 0 else None,
        "margin": margin,
        "vague": vague,
        "version": ver,
        "scope": detect_scope(req),
        "purpose": purpose,
        "ambiguity": ambiguity,
    }

if __name__ == "__main__":
    import sys
    case = json.load(open(sys.argv[1], encoding="utf-8"))
    print(json.dumps(probe(case), ensure_ascii=False, indent=2))
