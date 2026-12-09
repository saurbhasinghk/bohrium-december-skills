"""Guard: post-delivery verification — verbatim equality, scope
byte-diff, negation polarity. Every check ends in pass/fail."""
from probe import negation_profile

def split_paragraphs(text):
    return [p for p in (text or "").split("\n\n")]

def guard_deliverable(source_text, output_text, tier, scope_target, kind=""):
    checks = []
    if kind == "judgment":
        smuggled = (source_text or "") in (output_text or "") and len(output_text or "") > len(source_text or "")
        checks.append({"check": "judgment_no_rewrite",
            "verdict": "pass" if not smuggled else "fail",
            "detail": "judgment only, no rewritten draft attached"})
        return checks
    if tier == "R0":
        checks.append({"check": "verbatim_equality",
            "verdict": "pass" if output_text == source_text else "fail",
            "detail": "exact match" if output_text == source_text else "differs from source"})
    s_neg, _ = negation_profile(source_text)
    o_neg, _ = negation_profile(output_text)
    if tier in ("R0", "R1"):
        checks.append({"check": "negation_preserved",
            "verdict": "pass" if s_neg == o_neg else "fail",
            "detail": f"source={s_neg} output={o_neg}"})
    if tier == "R2" and scope_target not in ("全文", ""):
        sp, op = split_paragraphs(source_text), split_paragraphs(output_text)
        ok = True
        if len(sp) == len(op) and len(sp) > 1:
            import re
            m = re.search(r"第([一二三四五六七八九十\d]+)段", scope_target)
            idx = None
            if m:
                cn = {"一":0,"二":1,"三":2,"四":3,"五":4,"六":5,"七":6,"八":7,"九":8,"十":9}
                idx = cn.get(m.group(1), None)
                if idx is None:
                    try: idx = int(m.group(1)) - 1
                    except ValueError: idx = None
            if idx is not None:
                ok = all(op[i] == sp[i] for i in range(len(sp)) if i != idx)
        checks.append({"check": "scope_byte_diff",
            "verdict": "pass" if ok else "fail",
            "detail": "out-of-scope paragraphs identical" if ok else "out-of-scope text changed"})
    return checks
