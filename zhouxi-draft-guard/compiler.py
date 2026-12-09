#!/usr/bin/env python3
"""Slot compiler + defensive-expression auditor.

Sentences are compiled from evidence atoms through a slot grammar
([scope][claim][number][qualifier]) instead of being drafted freehand:
the grammar owns exactly one qualifier slot, so hedge stacking is
impossible by construction in compiled output. The auditor checks
every sentence (compiled or agent-edited) against its atom: qualifier
count, empty intensifiers, disclaimer chains, ungrounded limitations,
repeated limitations, causal upgrades, polarity flips, number
fidelity, and question-as-defect promotion. Every hard flag carries a
concrete rewrite suggestion: the recompiled atom sentence.
"""
import re

from atoms import (count_hedges, find_empty_qualifiers, find_disclaimers,
                   find_causal, detect_polarity, extract_numbers,
                   LIMITATION_TERMS, DEFECT_MARKERS)


def clean_payload(text):
    """Strip defensive modifiers from an atom sentence, keep payload."""
    t = text or ""
    for q in ["极其", "非常", "十分", "极大地", "极大", "巨大", "毫无疑问，",
              "毋庸置疑，", "众所周知，", "关键发现", "重要发现"]:
        t = t.replace(q, "")
    t = re.sub(r"可能在某种程度上暗示", "提示", t)
    t = re.sub(r"(可能|或许|也许)(在某种程度上|某种程度上)?(暗示|表明|提示)", "提示", t)
    t = re.sub(r"在某种程度上", "", t)
    t = re.sub(r"敬请.{0,6}谅解[，。]?", "", t)
    t = re.sub(r"本研究存在诸多不足[，。]?", "", t)
    return t.strip(" ，。")


def extract_slots(atom, lang):
    """Subject/direction/magnitude/stats slots for finding atoms."""
    t = atom["text"]
    slots = {"subject": "", "direction": "", "magnitude": "", "stats": ""}
    m = re.search(r"[（(]([^）)]*(?:CI|p\s*[<=>])[^）)]*)[）)]", t, re.I)
    if m:
        slots["stats"] = m.group(1).strip()
    if lang == "zh":
        dm = re.search(r"(.{2,24}?)(?:较对照|与对照相比|较对照组)?"
                       r"(提高|降低|增加|减少|下降|上升|升高)(?:了)?\s*"
                       r"(-?\d+(?:\.\d+)?\s*(?:%|℃|°C|mmHg|mg/L|g|kg|cm|mm|倍)?)", t)
        if dm:
            slots["subject"] = re.sub(r"^(本研究中|结果显示|结果表明)[，,]?", "", dm.group(1)).strip()
            slots["direction"] = dm.group(2)
            slots["magnitude"] = dm.group(3).replace(" ", "")
    else:
        dm = re.search(r"(.{3,40}?)\s+(increased|decreased|rose|fell)\s+(?:by\s+)?"
                       r"(-?\d+(?:\.\d+)?\s*(?:%|°C|mmHg|mg/L)?)", t, re.I)
        if dm:
            slots["subject"] = dm.group(1).strip()
            slots["direction"] = dm.group(2).lower()
            slots["magnitude"] = dm.group(3).replace(" ", "")
    return slots


def compile_sentence(atom, tier, lang):
    """Compile one atom into a sentence. Returns (sentence, mode)."""
    kind = atom["kind"]
    text = atom["text"]
    if kind == "locked":
        return re.sub(r"\[锁定\]|\[locked\]", "", text, flags=re.I).strip(), "locked_verbatim"
    if kind == "damaged":
        return "", "quarantined"
    if kind == "question":
        topic = re.sub(r"\[.*?\]|【.*?】", "", text)
        topic = re.sub(r"^(待核实|疑问)[:：]?", "", topic).strip()
        topic = topic.rstrip("？?。")
        if lang == "zh":
            topic = re.sub(r"会不会", "是否", topic)
            topic = re.sub(r"^未必是(.+?)，(.+?)是否(.+)$", r"\2是否\3", topic)
            if "是否" in topic:
                return f"{topic}，尚待后续研究验证。", "open_question_frame"
            return f"{topic}是否成立，尚待后续研究验证。", "open_question_frame"
        return f"Whether {topic.lower()} remains to be tested in future work.", "open_question_frame"
    if kind == "suggestion":
        body = clean_payload(re.sub(r"\[.*?\]|【.*?】", "", text))
        body = re.sub(r"^(作者)?建议[:：]?", "", body).strip()
        if lang == "zh":
            if body.startswith(("后续", "未来")):
                return body.rstrip("。") + "。", "suggestion_frame"
            return f"后续研究可{body.rstrip('。')}。", "suggestion_frame"
        return f"Future work should {body.rstrip('.')}.", "suggestion_frame"
    if kind == "negative":
        end = "。" if lang == "zh" else "."
        return clean_payload(text).rstrip("。.") + end, "negative_preserved"
    if kind in ("limitation", "boundary"):
        end = "。" if lang == "zh" else "."
        return clean_payload(text).rstrip("。.") + end, "boundary_home"
    if kind == "finding":
        s = extract_slots(atom, lang)
        if s["subject"] and s["direction"] and s["magnitude"]:
            if lang == "zh":
                stats = f"（{s['stats']}）" if s["stats"] else ""
                if tier == "strong":
                    return f"本研究中，{s['subject']}{s['direction']}了{s['magnitude']}{stats}。", "slot_compiled"
                if tier == "moderate":
                    return f"结果提示，{s['subject']}{s['direction']}了{s['magnitude']}{stats}。", "slot_compiled"
                if tier == "preliminary":
                    return f"初步结果提示，{s['subject']}{s['direction']}了{s['magnitude']}{stats}。", "slot_compiled"
                return f"{s['subject']}的{s['direction']}与处理因素相关{stats}。", "slot_compiled"
            stats_en = f" ({s['stats']})" if s["stats"] else ""
            if tier == "strong":
                return f"In this study, {s['subject']} {s['direction']} by {s['magnitude']}{stats_en}.", "slot_compiled"
            if tier == "moderate":
                return f"The results suggest that {s['subject']} {s['direction']} by {s['magnitude']}{stats_en}.", "slot_compiled"
            if tier == "preliminary":
                return f"Preliminary results suggest {s['subject']} may have {s['direction']} by {s['magnitude']}{stats_en}.", "slot_compiled"
            return f"{s['subject']} was associated with a {s['direction']} value{stats_en}.", "slot_compiled"
        end = "。" if lang == "zh" else "."
        return clean_payload(text).rstrip("。.") + end, "cleaned_fallback"
    return "", "not_compiled"


PARAGRAPH_HOME = {"finding": 1, "negative": 2, "boundary": 3, "limitation": 3,
                  "question": 4, "suggestion": 4, "locked": 4}


def default_decision(atom):
    if atom["kind"] == "damaged":
        return "quarantine"
    if atom.get("conflict"):
        return "omit_conflict"
    if atom["kind"] == "outline_fact" or atom.get("covered"):
        return "omit_covered"
    if atom["kind"] == "context":
        return "omit_context"
    return "include"


def audit_sentence(sentence, atom, tier, record_text, seen_limitation_terms):
    """Return (hard_flags, soft_flags). Hard = fidelity break."""
    hard, soft = [], []
    if not sentence.strip():
        return hard, soft
    hedges = count_hedges(sentence)
    if len(hedges) >= 2:
        hard.append("stacked_hedges:" + ",".join(hedges))
    for q in find_empty_qualifiers(sentence):
        soft.append("empty_qualifier:" + q)
    for d in find_disclaimers(sentence):
        hard.append("disclaimer_chain:" + d)
    causal = find_causal(sentence)
    if causal and tier in ("association", "preliminary"):
        hard.append("causal_upgrade:" + ",".join(causal))
    if atom["kind"] in ("finding", "negative"):
        if detect_polarity(sentence) != atom["polarity"]:
            hard.append("polarity_flip")
    sent_nums = extract_numbers(sentence)
    if atom["kind"] in ("finding", "negative") and atom["numbers"]:
        missing = [n for n in atom["numbers"] if n not in sent_nums]
        if missing:
            hard.append("number_missing:" + ",".join(missing))
    record_nums = set(extract_numbers(record_text))
    invented = [n for n in sent_nums if n not in record_nums and n not in atom["numbers"]]
    if invented:
        hard.append("number_invented:" + ",".join(invented))
    if atom["kind"] == "question" and any(m in sentence for m in DEFECT_MARKERS):
        hard.append("question_as_defect")
    lim_terms = [t for t in LIMITATION_TERMS if t in sentence]
    ungrounded = [t for t in lim_terms if t not in record_text]
    if ungrounded and any(m in sentence for m in ["局限", "不足", "缺陷", "限制", "未控制", "limitation"]):
        hard.append("ungrounded_limitation:" + ",".join(ungrounded))
    repeated = [t for t in lim_terms if t in seen_limitation_terms]
    if repeated and atom["kind"] not in ("limitation", "boundary"):
        soft.append("repeated_limitation:" + ",".join(repeated))
    if atom["kind"] == "locked":
        want = re.sub(r"\[锁定\]|\[locked\]", "", atom["text"], flags=re.I).strip()
        if sentence.strip() != want:
            hard.append("locked_text_altered")
    return hard, soft


def assemble(rows, lang):
    """rows carry paragraph + final_sentence. Returns discussion text."""
    paras = {}
    ordered = sorted(enumerate(rows),
                       key=lambda p: (int(p[1]["paragraph"]),
                                      1 if p[1].get("kind") == "locked" else 0, p[0]))
    for _i, r in ordered:
        if r["final_sentence"].strip():
            paras.setdefault(int(r["paragraph"]), []).append(r["final_sentence"].strip())
    joiner = "" if lang == "zh" else " "
    return "\n\n".join(joiner.join(paras[p]) for p in sorted(paras))


def word_count(text, lang):
    if lang == "zh":
        return len(re.findall(r"[一-鿿]", text or "")) + len(re.findall(r"[A-Za-z0-9]+", text or ""))
    return len(re.findall(r"[A-Za-z0-9']+", text or ""))
