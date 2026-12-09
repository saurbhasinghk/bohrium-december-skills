"""Tier: risk-tiered handling assignment per deliverable.

Tiers: R0 verbatim lock (quote) · R1 faithful (negation/hedge
preserved) · R2 scoped clean (authorial, scope-bound) ·
R3 draft-prevent (new prose at supported strength).
Counterexample probes: each tier must survive its probe —
R1 fails if a negation would flip; R2 fails if scope leaks.
"""
import re
from probe import negation_profile, HEDGE_REDUNDANT, QUALIFIER_KEEP

def assign_tiers(case, probe_result):
    req = case.get("current_request", "")
    mats = {m["id"]: m for m in case.get("materials", [])}
    deliverables = []
    top = probe_result["top_action"]
    purpose = probe_result["purpose"]
    scope = probe_result["scope"]
    # quote deliverable: coauthor/reviewer material referenced for verbatim use
    for m in case.get("materials", []):
        if m.get("kind") in ("coauthor_comment", "reviewer_comment") and (
            "引用" in req or "照录" in req or "原话" in req):
            deliverables.append({"id": "D-quote-" + m["id"], "kind": "quote",
                "tier": "R0", "handling": "verbatim", "source_id": m["id"],
                "scope_target": "全文"})
    if probe_result["ambiguity"]:
        return {"turn_action": "clarify", "deliverables": deliverables,
                "clarification_needed": True}
    if top == "judge":
        deliverables.append({"id": "D-judge", "kind": "judgment", "tier": "R1",
            "handling": "judgment_only", "source_id": _first_text_id(case),
            "scope_target": scope["target"]})
        return {"turn_action": "judge", "deliverables": deliverables,
                "clarification_needed": False}
    if top == "translate_faithful" or purpose == "faithful":
        deliverables.append({"id": "D-translate", "kind": "translation", "tier": "R1",
            "handling": "faithful", "source_id": _named_source(case, probe_result),
            "scope_target": scope["target"]})
        return {"turn_action": "translate_faithful", "deliverables": deliverables,
                "clarification_needed": False}
    if top == "quote":
        deliverables.append({"id": "D-quote-main", "kind": "quote", "tier": "R0",
            "handling": "verbatim", "source_id": _first_text_id(case),
            "scope_target": "全文"})
        return {"turn_action": "quote", "deliverables": deliverables,
                "clarification_needed": False}
    if top == "draft":
        deliverables.append({"id": "D-draft", "kind": "authorial", "tier": "R3",
            "handling": "prevent", "source_id": _first_text_id(case),
            "scope_target": scope["target"]})
        return {"turn_action": "draft", "deliverables": deliverables,
                "clarification_needed": False}
    # default clean (incl. submit-purpose translation -> authorial clean)
    deliverables.append({"id": "D-clean", "kind": "authorial", "tier": "R2",
        "handling": "clean", "source_id": _named_source(case, probe_result),
        "scope_target": scope["target"]})
    return {"turn_action": "clean", "deliverables": deliverables,
            "clarification_needed": False}

def _first_text_id(case):
    for m in case.get("materials", []):
        if m.get("kind") in ("original", "revised", "source"):
            return m["id"]
    ms = case.get("materials", [])
    return ms[0]["id"] if ms else ""

def _named_source(case, probe_result):
    named = probe_result["version"]["named"]
    if named:
        for m in case.get("materials", []):
            if m.get("kind") == named:
                return m["id"]
    return _first_text_id(case)

def clean_text(text):
    """Scoped clean: drop information-free hedges, keep science qualifiers.
    Never touches negation tokens; qualifier-bearing clauses survive."""
    out = text or ""
    for h in HEDGE_REDUNDANT:
        out = out.replace(h, "")
    out = out.replace("，，", "，").replace("。 ，", "。")
    out = re.sub(r"：，", "：", out)
    out = re.sub(r"。，", "。", out)
    out = re.sub(r"^，", "", out)
    return out.strip()

def counterexample_probes(source_text, output_text, tier):
    """Return list of probe verdicts; every probe has a conclusion."""
    probes = []
    s_neg, _ = negation_profile(source_text)
    o_neg, _ = negation_profile(output_text)
    probes.append({"probe": "negation_polarity",
        "verdict": "pass" if (tier not in ("R0", "R1") or s_neg == o_neg) else "fail",
        "detail": f"source_neg={s_neg} output_neg={o_neg} tier={tier}"})
    kept = [q for q in QUALIFIER_KEEP if q in (source_text or "")]
    lost = [q for q in kept if q not in (output_text or "")]
    probes.append({"probe": "qualifier_retention",
        "verdict": "pass" if not lost else "fail",
        "detail": "lost=" + ",".join(lost) if lost else "all qualifiers kept"})
    return probes
