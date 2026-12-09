#!/usr/bin/env python3
"""Claim-graph core for zhouxi multi-document comparison.

Main line (distinct from a field-matrix driver):
  claim slots -> claim graph edges (consistent / conflict / elaboration /
  superseded / noncomparable) -> conflict severity scoring ->
  version/timeline drift -> source-lineage independent corroboration.

Pure standard library. No value is invented here: every conclusion is
derived from the flat claims file the agent filled, and every record
(claim, edge, slot, silence cell) leaves this module with a conclusion.
"""
import re

# ---------------------------------------------------------------- polarity
# Word-boundary negation / antonym checks. Substring matching is forbidden:
# "unstable" must never count as "stable", "no" inside "noted" is not negation.
_NEG_WORDS = ["no", "not", "never", "without", "absent", "none", "failed"]
_ANTONYM_PAIRS = [
    ("stable", "unstable"), ("present", "absent"), ("observed", "unobserved"),
    ("increased", "decreased"), ("improved", "worsened"),
    ("retained", "lost"), ("eliminated", "persisted"),
]

def _has_word(text, word):
    return re.search(r"\b" + re.escape(word) + r"\b", text, re.I) is not None

def polarity_signal(claim_text):
    """Return (negated: bool, antonym_hits: list) from verbatim text."""
    t = claim_text or ""
    negated = any(_has_word(t, w) for w in _NEG_WORDS)
    hits = []
    for a, b in _ANTONYM_PAIRS:
        if _has_word(t, a) and not _has_word(t, b):
            hits.append(a)
        elif _has_word(t, b):
            hits.append(b)
    return negated, hits

def cross_check_polarity(claim):
    """Compare agent-supplied polarity against the verbatim text signal.

    Returns a conclusion string. A mismatch is a finding, never silently
    'fixed': the claim is kept but flagged polarity_text_mismatch so the
    synthesis cannot lean on it without the flag travelling with it.
    """
    if (claim.get("kind") or "").lower() == "numeric":
        return "polarity_consistent_with_text"  # polarity applies to claim-kind only
    text = claim.get("claim_text") or claim.get("quote") or ""
    pol = (claim.get("polarity") or "").strip().lower()
    negated, hits = polarity_signal(text)
    if not pol:
        return "polarity_missing_flagged"
    if negated and pol in ("present", "supports", "observed", "stable"):
        return "polarity_text_mismatch:negation_in_text"
    if "unstable" in hits and pol == "stable":
        return "polarity_text_mismatch:unstable_not_stable"
    if "absent" in hits and pol == "present":
        return "polarity_text_mismatch:absent_not_present"
    return "polarity_consistent_with_text"

# ---------------------------------------------------------------- units
# (from_unit, to_family) -> (factor, canonical_unit)
_UNIT_RULES = {
    "fraction": (100.0, "%"), "ratio": (100.0, "%"), "%": (1.0, "%"),
    "percent": (1.0, "%"),
    "mah/g": (1.0, "mAh/g"), "ah/kg": (1.0, "mAh/g"),
    "mah/cm2": (1.0, "mAh/cm2"), "mah/cm²": (1.0, "mAh/cm2"),
    "mg/cm2": (1.0, "mg/cm2"), "g/l": (1000.0, "mg/L"), "mg/l": (1.0, "mg/L"),
    "ohm": (1.0, "ohm"), "ω": (1.0, "ohm"),
}

def normalize_value(value, unit):
    """Return (normalized_value, canonical_unit, conversion_note|None)."""
    if value is None:
        return None, unit, None
    key = (unit or "").strip().lower()
    if key in _UNIT_RULES:
        factor, canon = _UNIT_RULES[key]
        nv = float(value) * factor
        note = None if factor == 1.0 and canon == unit else f"{value} {unit} -> {nv} {canon}"
        return nv, canon, note
    return float(value), unit, None

def unit_family(unit):
    key = (unit or "").strip().lower()
    if key in _UNIT_RULES:
        return _UNIT_RULES[key][1]
    return key or "unitless"

# ---------------------------------------------------------------- slots
def slot_key(claim):
    """Canonical slot = exact slot_family + metric-definition fingerprint.

    Exact matching only: 'capacity' never substring-matches
    'areal_capacity'. Same family with different metric definitions is a
    homonym split (同名异义), decided here with a recorded conclusion.
    """
    fam = (claim.get("slot_family") or "").strip()
    mdef = re.sub(r"\s+", " ", (claim.get("metric_definition") or "").strip().lower())
    return fam, mdef

def build_slots(claims):
    """Group claims into slots; record homonym splits with conclusions."""
    slots = {}
    homonym_notes = []
    by_family = {}
    for c in claims:
        fam, mdef = slot_key(c)
        by_family.setdefault(fam, {}).setdefault(mdef, []).append(c["claim_id"])
    for fam, defs in sorted(by_family.items()):
        if len(defs) > 1:
            homonym_notes.append({
                "slot_family": fam,
                "conclusion": "homonym_split:kept_separate_by_metric_definition",
                "definitions": {d: ids for d, ids in sorted(defs.items())},
            })
        for mdef, ids in sorted(defs.items()):
            key = fam if len(defs) == 1 else f"{fam}::{mdef[:48]}"
            slots[key] = {"slot": key, "slot_family": fam,
                          "metric_definition": mdef, "claim_ids": ids,
                          "conclusion": "slot_formed"}
    return slots, homonym_notes

# ---------------------------------------------------------------- comparability
BLOCKING_KEYS = ["task", "material", "dataset", "metric_definition", "budget"]
_MISSING = {"", "not reported", "not_reported", "nr", "unknown", "n/a", "none"}

def _norm(v):
    return re.sub(r"\s+", " ", str(v).strip().lower()) if v is not None else ""

def comparability(a, b):
    """Return (verdict, blocking_reasons). Missing blocking key blocks too."""
    reasons = []
    for k in BLOCKING_KEYS:
        va, vb = _norm(a.get(k)), _norm(b.get(k))
        if va in _MISSING or vb in _MISSING:
            reasons.append(f"{k}:unreported_on_one_side")
        elif va != vb:
            reasons.append(f"{k}:{va} != {vb}")
    if a.get("kind") == "numeric" and b.get("kind") == "numeric":
        if unit_family(a.get("unit")) != unit_family(b.get("unit")):
            reasons.append(f"unit_family:{a.get('unit')} != {b.get('unit')}")
    return ("noncomparable" if reasons else "comparable"), reasons

# ---------------------------------------------------------------- scopes
def parse_scope(scope):
    """Parse '[1,5]' / 'cycles 1-5' / '200 cycles' into (lo, hi) or None."""
    if scope is None:
        return None
    s = str(scope)
    m = re.search(r"(\d+(?:\.\d+)?)\s*[-–~,]\s*(\d+(?:\.\d+)?)", s)
    if m:
        return float(m.group(1)), float(m.group(2))
    m = re.search(r"(\d+(?:\.\d+)?)", s)
    if m:
        v = float(m.group(1))
        return v, v
    return None

def scopes_disjoint(a, b):
    sa, sb = parse_scope(a.get("scope")), parse_scope(b.get("scope"))
    if sa is None or sb is None:
        return False
    return sa[1] < sb[0] or sb[1] < sa[0]

# ---------------------------------------------------------------- lineage
def lineage_roots(docs):
    """Map doc_id -> lineage root via supersedes chains (cycle-safe)."""
    roots = {}
    def root(doc_id, seen):
        if doc_id in roots:
            return roots[doc_id]
        if doc_id in seen:
            return doc_id
        seen.add(doc_id)
        parent = (docs.get(doc_id) or {}).get("supersedes")
        r = root(parent, seen) if parent and parent in docs else doc_id
        roots[doc_id] = r
        return r
    for d in docs:
        root(d, set())
    return roots

def evidence_root(claim, docs, roots):
    """Root that actually produced this claim's evidence.

    A cited claim's evidence root is the cited document's root, so a
    review repeating a value never counts as independent corroboration.
    """
    cited = (claim.get("cites_doc") or "").strip()
    if (claim.get("attribution") or "").lower() == "cited" and cited in docs:
        return roots.get(cited, cited)
    return roots.get(claim["doc_id"], claim["doc_id"])

def superseded_by(claim, claims_by_id, docs):
    """If a newer doc in the same supersedes chain re-reports this slot,
    return the newer claim id; else None."""
    newer_docs = [d for d, rec in docs.items()
                  if (rec.get("supersedes") or "") == claim["doc_id"]]
    for nd in newer_docs:
        for c in claims_by_id.values():
            if c["doc_id"] == nd and slot_key(c) == slot_key(claim) \
                    and (c.get("attribution") or "").lower() != "cited":
                return c["claim_id"]
    return None

# ---------------------------------------------------------------- edges & severity
TOLERANCE = 0.05

def severity_band(score):
    if score is None:
        return "not_scored_noncomparable"
    if score <= TOLERANCE:
        return "none_consistent"
    if score <= 0.15:
        return "minor"
    if score <= 0.35:
        return "moderate"
    if score <= 0.60:
        return "major"
    return "critical"

def make_edge(a, b, docs, roots):
    """One cross-document (or same-chain) claim pair -> edge with conclusion."""
    edge = {"pair": f"{a['claim_id']}|{b['claim_id']}",
            "slot": a["_slot"], "docs": [a["doc_id"], b["doc_id"]]}
    # version chain first: same lineage, newer supersedes older
    if roots.get(a["doc_id"]) == roots.get(b["doc_id"]) and a["doc_id"] != b["doc_id"]:
        edge.update(verdict="superseded_version_pair", severity_score=None,
                    severity_band="version_drift_scored_in_timeline",
                    conclusion="same_lineage_versions:not_independent_evidence")
        return edge
    if a["doc_id"] == b["doc_id"]:
        edge.update(verdict="intra_document_pair", severity_score=None,
                    severity_band="intra_document",
                    conclusion="same_document:see_intra_document_check")
        return edge
    edge["independent_pair"] = (
        (a.get("attribution") or "").lower() != "cited"
        and (b.get("attribution") or "").lower() != "cited"
        and not a.get("_superseded_by") and not b.get("_superseded_by"))
    if (a.get("attribution") or "").lower() == "cited" or \
            (b.get("attribution") or "").lower() == "cited":
        edge.update(verdict="cited_repeat", severity_score=None,
                    severity_band="cited_not_scored",
                    conclusion="cited_claim:not_independent_evidence")
        return edge
    comp, reasons = comparability(a, b)
    edge["comparability"] = comp
    edge["blocking_reasons"] = reasons
    if comp == "noncomparable":
        edge.update(verdict="noncomparable", severity_score=None,
                    severity_band="not_scored_noncomparable",
                    conclusion="retained_not_pooled:" + ";".join(reasons))
        return edge
    if scopes_disjoint(a, b):
        edge.update(verdict="elaboration", severity_score=0.0,
                    severity_band="none_consistent",
                    conclusion="disjoint_scopes:complementary_coverage")
        return edge
    if a.get("kind") == "numeric" and b.get("kind") == "numeric":
        va, vb = a["_nvalue"], b["_nvalue"]
        denom = max(abs(va), abs(vb), 1e-9)
        rel = abs(va - vb) / denom
        edge["abs_diff"] = round(abs(va - vb), 6)
        edge["rel_diff"] = round(rel, 6)
        edge["ratio"] = round(va / vb, 6) if vb else None
        edge["severity_score"] = round(rel, 6)
        edge["severity_band"] = severity_band(rel)
        if rel <= TOLERANCE:
            edge.update(verdict="consistent",
                        conclusion=f"values_agree_within_tolerance:{rel:.3f}")
        else:
            concl = f"numeric_conflict:rel_diff={rel:.3f}"
            if not edge.get("independent_pair"):
                concl += ";superseded_side:excluded_from_current_verdict"
            edge.update(verdict="conflict", conclusion=concl)
        return edge
    # claim-polarity edge
    pa, pb = _norm(a.get("polarity")), _norm(b.get("polarity"))
    if pa and pa == pb:
        edge.update(verdict="consistent", severity_score=0.0,
                    severity_band="none_consistent",
                    conclusion=f"same_polarity:{pa}")
    elif "mixed" in (pa, pb) or "reduced" in (pa, pb) or "partial" in (pa, pb):
        edge.update(verdict="partial_conflict", severity_score=0.4,
                    severity_band="moderate",
                    conclusion=f"polarity_softened_or_mixed:{pa}_vs_{pb}")
    else:
        concl = f"polarity_flip:{pa}_vs_{pb}"
        if not edge.get("independent_pair"):
            concl += ";superseded_side:excluded_from_current_verdict"
        edge.update(verdict="conflict", severity_score=0.8,
                    severity_band="major", conclusion=concl)
    return edge

def intra_document_edges(claims):
    """Same doc, same slot, disagreeing values -> intra-document conflict."""
    out = []
    by = {}
    for c in claims:
        by.setdefault((c["doc_id"], c["_slot"]), []).append(c)
    for (doc, slot), cs in sorted(by.items()):
        own = [c for c in cs if (c.get("attribution") or "").lower() != "cited"]
        for i in range(len(own)):
            for j in range(i + 1, len(own)):
                a, b = own[i], own[j]
                if a.get("kind") == "numeric" and b.get("kind") == "numeric":
                    denom = max(abs(a["_nvalue"]), abs(b["_nvalue"]), 1e-9)
                    rel = abs(a["_nvalue"] - b["_nvalue"]) / denom
                    verdict = "intra_document_conflict" if rel > TOLERANCE else "intra_document_consistent"
                    out.append({"pair": f"{a['claim_id']}|{b['claim_id']}",
                                "doc_id": doc, "slot": slot, "verdict": verdict,
                                "rel_diff": round(rel, 6),
                                "conclusion": f"same_document_values:rel_diff={rel:.3f}"})
                else:
                    same = _norm(a.get("polarity")) == _norm(b.get("polarity"))
                    out.append({"pair": f"{a['claim_id']}|{b['claim_id']}",
                                "doc_id": doc, "slot": slot,
                                "verdict": "intra_document_consistent" if same else "intra_document_conflict",
                                "conclusion": "same_document_polarity:" + ("same" if same else "differs")})
    return out

# ---------------------------------------------------------------- timeline
def build_timeline(claims, docs, roots):
    """Per lineage chain + slot: ordered versions, drift, softening."""
    entries = []
    chains = {}
    for c in claims:
        if (c.get("attribution") or "").lower() == "cited":
            continue
        chains.setdefault((roots.get(c["doc_id"], c["doc_id"]), c["_slot"]), []).append(c)
    for (root_doc, slot), cs in sorted(chains.items()):
        if len({c["doc_id"] for c in cs}) < 2:
            continue
        def sort_key(c):
            d = docs.get(c["doc_id"]) or {}
            return (d.get("date") or "9999", c["doc_id"])
        ordered = sorted(cs, key=sort_key)
        steps = []
        for c in ordered:
            d = docs.get(c["doc_id"]) or {}
            steps.append({"claim_id": c["claim_id"], "doc_id": c["doc_id"],
                          "date": d.get("date") or "date_not_reported",
                          "version_label": d.get("version_label") or "not reported",
                          "value": c.get("_nvalue"), "unit": c.get("_nunit"),
                          "polarity": c.get("polarity"),
                          "modality": c.get("modality") or "not reported"})
        drift = None
        nums = [s for s in steps if s["value"] is not None]
        if len(nums) >= 2:
            drift = round(nums[-1]["value"] - nums[0]["value"], 6)
        pols = [s["polarity"] for s in steps if s["polarity"]]
        softened = len(set(pols)) > 1
        if drift is not None and drift != 0:
            concl = f"value_drift:{drift:+} {steps[-1]['unit'] or ''} across_versions"
        elif softened:
            concl = "polarity_or_modality_softened_across_versions"
        else:
            concl = "stable_across_versions"
        entries.append({"lineage_root": root_doc, "slot": slot, "steps": steps,
                        "drift_first_to_last": drift, "conclusion": concl})
    return entries

# ---------------------------------------------------------------- slot conclusions
def slot_conclusion(slot, slot_claims, edges, docs, roots):
    """Aggregate one slot into a single integrated conclusion (no pending)."""
    own = [c for c in slot_claims if (c.get("attribution") or "").lower() != "cited"]
    cited = [c for c in slot_claims if (c.get("attribution") or "").lower() == "cited"]
    indep_roots = sorted({evidence_root(c, docs, roots) for c in own})
    slot_edges = [e for e in edges if e["slot"] == slot]
    # Only current, independent pairs drive the integrated conclusion:
    # superseded-version and cited-repeat edges are retained in the graph
    # but never inflate (or manufacture) a current conflict/consensus.
    current_edges = [e for e in slot_edges if e.get("independent_pair")]
    conflicts = [e for e in current_edges if e["verdict"] in ("conflict", "partial_conflict")]
    hard = [e for e in conflicts if e["severity_band"] in ("major", "critical")]
    noncomp = [e for e in current_edges if e["verdict"] == "noncomparable"]
    consistent = [e for e in current_edges if e["verdict"] == "consistent"]
    superseded = [c for c in own if c.get("_superseded_by")]
    current = [c for c in own if not c.get("_superseded_by")]
    if not own:
        concl, basis = "no_own_evidence:only_cited_or_silent", "no non-cited claim in slot"
    elif hard:
        concl = "contested:major_conflict_among_independent_sources"
        basis = f"{len(hard)} major/critical conflict edge(s); both sides retained"
    elif conflicts:
        concl = "partially_contested:moderate_conflict"
        basis = f"{len(conflicts)} moderate conflict edge(s)"
    elif len(indep_roots) >= 2 and consistent:
        concl = "consensus_independent:multiple_lineages_agree"
        basis = f"{len(indep_roots)} independent lineage roots, {len(consistent)} consistent edge(s)"
    elif len(indep_roots) >= 2 and noncomp and not consistent:
        concl = "noncomparable_only:no_quantitative_synthesis"
        basis = "all cross-document pairs blocked by comparability"
    elif len(indep_roots) == 1:
        concl = "single_lineage:one_independent_source"
        basis = f"evidence root {indep_roots[0]} only"
    else:
        concl = "insufficient_independent_evidence"
        basis = f"{len(indep_roots)} root(s), no consistent comparable edge"
    excluded = len(slot_edges) - len(current_edges)
    if excluded:
        basis += f"; {excluded} superseded/cited edge(s) excluded from current verdict"
    if superseded:
        basis += f"; {len(superseded)} claim(s) superseded by newer version in same lineage"
    if cited:
        basis += f"; {len(cited)} cited claim(s) not counted as independent"
    return {"slot": slot, "conclusion": concl, "basis": basis,
            "independent_roots": indep_roots,
            "current_claim_ids": [c["claim_id"] for c in current],
            "superseded_claim_ids": [c["claim_id"] for c in superseded],
            "cited_claim_ids": [c["claim_id"] for c in cited],
            "edge_counts": {v: sum(1 for e in slot_edges if e["verdict"] == v)
                            for v in sorted({e["verdict"] for e in slot_edges})}}

# ---------------------------------------------------------------- silence
def silence_cells(docs, slots, claims, gaps):
    """Every doc x slot cell gets a conclusion; silence is never agreement."""
    reported = {(c["doc_id"], c["_slot"]) for c in claims}
    gap_map = {(g.get("doc_id"), g.get("slot_family")): g for g in gaps}
    cells = []
    for doc_id in sorted(docs):
        for slot in sorted(slots):
            fam = slots[slot]["slot_family"]
            if (doc_id, slot) in reported:
                cells.append({"doc_id": doc_id, "slot": slot, "conclusion": "reported"})
            elif (doc_id, fam) in gap_map:
                cells.append({"doc_id": doc_id, "slot": slot,
                              "conclusion": "silent_unreadable:" + (gap_map[(doc_id, fam)].get("reason") or "material_unreadable")})
            elif _norm((docs[doc_id] or {}).get("task")) and \
                    all(_norm((docs[doc_id] or {}).get("task")) != _norm(c.get("task"))
                        for c in claims if c["_slot"] == slot):
                cells.append({"doc_id": doc_id, "slot": slot,
                              "conclusion": "silent_out_of_scope:document_task_differs"})
            else:
                cells.append({"doc_id": doc_id, "slot": slot,
                              "conclusion": "silent_not_reported"})
    return cells
