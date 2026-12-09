#!/usr/bin/env python3
"""Audience-question ladder planning + auto fill.

Zhouxi route: reverse-outline from the audience's questions, not from the
paper's paragraph order. Each slide answers exactly one listener question;
the claim on the slide is the answer, ledger entries are its evidence, and
negative results get a mandatory slide of their own.
"""
import re

LADDER = [
    ("title", "这项研究一句话讲了什么？"),
    ("background", "为什么这个问题值得做？"),
    ("method", "他们是怎么做的？可信吗？"),
    ("primary", "主要发现是什么？"),
    ("secondary", "还有哪些支持性结果？"),
    ("negative", "什么没有起作用？（阴性结果）"),
    ("limits", "结论的边界在哪里？"),
    ("takeaway", "所以听众应该带走什么？"),
]


def _short(text, n=90):
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= n else text[:n - 1] + "…"


def _pick(entries, kinds, limit, used):
    out = []
    for e in entries:
        if e["kind"] in kinds and e["id"] not in used:
            out.append(e)
            used.add(e["id"])
            if len(out) >= limit:
                break
    return out


def _slide(role, question, claim, picked, notes_seed, fig=None, caveat=""):
    bullets = [_short(e["text"]) for e in picked]
    ev = "；".join("%s %s" % (e["id"], e["locator"] or e["source"]) for e in picked)
    sl = {"role": role, "question": question, "claim": claim,
          "title": claim, "bullets": bullets,
          "evidence_ids": [e["id"] for e in picked],
          "evidence_line": "证据：" + (ev or "见证据映射"),
          "caveat": caveat,
          "speaker_notes": notes_seed,
          "transition": "", "qa": []}
    if fig:
        sl["figure_ref"] = fig["id"]
        sl["figure_caption"] = _short(fig["caption"], 120)
    return sl


def auto_fill(ledger, case):
    entries = ledger["entries"]
    used = set()
    title = case.get("paper_title") or "论文汇报"
    primary = [e for e in entries if e.get("must_include") and e["kind"] == "quantity"]
    rest_q = [e for e in entries if e["kind"] == "quantity" and e not in primary]
    negatives = [e for e in entries if e["kind"] == "negative"]
    limits = [e for e in entries if e["kind"] == "limitation"]
    claims = [e for e in entries if e["kind"] == "claim"]
    figs = ledger["figures"]
    tabs = ledger["tables"]
    slides = []

    slides.append(_slide(
        "title", LADDER[0][1], title,
        _pick(claims, ["claim"], 1, used) or _pick(entries, ["quantity"], 1, used),
        "开场：一句话给出论文贡献，说明汇报路线按听众问题展开。"))
    bg = _pick(claims, ["claim"], 3, used)
    if bg:
        slides.append(_slide("background", LADDER[1][1],
                             "研究问题与缺口", bg,
                             "背景：讲清现有证据缺口，避免把他人结果说成本文结果。"))
    meth = [e for e in entries if any(w in e["text"] for w in
            ("随机", "纳入", "分组", "随访", "方法", "random", "enrolled"))
            and e["id"] not in used][:3]
    for e in meth:
        used.add(e["id"])
    if meth:
        slides.append(_slide("method", LADDER[2][1], "研究设计与可信度", meth,
                             "方法：交代设计要点与样本量，后续结果的可信度由此而来。",
                             fig=figs[0] if figs else None))
    if primary:
        for e in primary:
            used.add(e["id"])
        slides.append(_slide("primary", LADDER[3][1],
                             "主要终点结果", primary[:3],
                             "主要结果：先报效应量与不确定性，再报显著性；数字逐字来自账本。",
                             fig=figs[1] if len(figs) > 1 else (figs[0] if figs else None)))
    sec = _pick(rest_q, ["quantity"], 3, used)
    if sec:
        sl = _slide("secondary", LADDER[4][1], "次要与支持性结果", sec,
                    "次要结果：与主要终点分开讲，不夸大为主要结论。")
        if tabs:
            sl["table_ref"] = tabs[-1]["id"]
            sl["figure_caption"] = _short(tabs[-1]["caption"], 120)
        slides.append(sl)
    if negatives:
        for e in negatives:
            used.add(e["id"])
        slides.append(_slide(
            "negative", LADDER[5][1],
            "阴性结果：未达显著的结局如实呈现", negatives[:3],
            "阴性结果：明确说清未达显著，避免听众误读为有效；这页不可删。",
            caveat="阴性结果不得改写为阳性表述"))
    if limits:
        for e in limits:
            used.add(e["id"])
        slides.append(_slide("limits", LADDER[6][1], "局限与适用边界", limits[:3],
                             "边界：逐条对应论文自述局限，结论强度不得超出此边界。"))
    take_src = (primary[:1] + negatives[:1] + limits[:1])
    slides.append(_slide(
        "takeaway", LADDER[7][1], "带走结论：效应、阴性结果与边界并列",
        take_src,
        "收尾：阳性效应、阴性结果、适用边界三件并列复述，不做超出证据的推广。"))
    return {"paper_title": title,
            "talk_minutes": case.get("talk_minutes", 10),
            "auto_generated": True,
            "slides": slides}
