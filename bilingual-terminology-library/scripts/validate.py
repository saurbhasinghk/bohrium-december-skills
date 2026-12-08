#!/usr/bin/env python3
"""Validate a bilingual terminology library output directory.

Usage: python3 scripts/validate.py <output_dir>
Checks: required files, JSON validity, mandatory fields, ID uniqueness,
bidirectional term<->evidence links, evidence->source links, quote/locator
specificity, status vocabularies, pending reasons, correspondence verdicts.
Exit code 0 = all checks pass; 1 = failures listed. Stdlib only.
"""
import json
import os
import sys

TERM_FIELDS = ["id", "zh", "en", "subfield", "definition_zh", "definition_en",
               "usage_boundary", "aliases", "correspondence", "evidence_ids",
               "status", "review_status"]
VERDICTS = {"exact", "partial", "mismatch", "uncertain"}
SOURCE_STATUS = {"read", "unread", "access_failed", "missing"}
LOCATOR_MARKERS = ["§", "section", "Section", "p.", "page", "Table", "Figure",
                   "节", "页", "表", "图", "chapter", "Chapter"]


def load(d, name, fails):
    p = os.path.join(d, name)
    if not os.path.exists(p):
        fails.append(f"MISSING FILE {name}")
        return None
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:  # noqa: BLE001
        fails.append(f"INVALID JSON {name}: {e}")
        return None


def main():
    if len(sys.argv) != 2:
        print("usage: validate.py <output_dir>")
        return 2
    d = sys.argv[1]
    fails, warns = [], []
    terms = load(d, "terms.json", fails)
    pending = load(d, "pending.json", fails)
    sources = load(d, "sources.json", fails)
    evidence = load(d, "evidence.json", fails)
    changes = load(d, "changes.json", fails)
    runlog = load(d, "run-log.json", fails)
    if not os.path.exists(os.path.join(d, "summary.md")):
        fails.append("MISSING FILE summary.md")
    if any(x is None for x in [terms, pending, sources, evidence, changes, runlog]):
        for f in fails:
            print("FAIL", f)
        return 1

    src_ids = {s.get("id") for s in sources}
    ev_by_id = {e.get("id"): e for e in evidence}
    term_ids = set()
    for t in terms:
        for fld in TERM_FIELDS:
            if fld not in t or t[fld] in ("", None):
                fails.append(f"TERM {t.get('id')} missing field {fld}")
        if t.get("id") in term_ids:
            fails.append(f"DUPLICATE term id {t.get('id')}")
        term_ids.add(t.get("id"))
        corr = t.get("correspondence") or {}
        if corr.get("verdict") not in VERDICTS:
            fails.append(f"TERM {t.get('id')} bad correspondence verdict {corr.get('verdict')}")
        if corr.get("verdict") in ("uncertain", "mismatch"):
            fails.append(f"TERM {t.get('id')} verdict {corr.get('verdict')} must be pending, not verified")
        if not corr.get("basis"):
            fails.append(f"TERM {t.get('id')} correspondence.basis empty")
        if not t.get("evidence_ids"):
            fails.append(f"TERM {t.get('id')} has no evidence_ids")
        for eid in t.get("evidence_ids") or []:
            if eid not in ev_by_id:
                fails.append(f"TERM {t.get('id')} references missing evidence {eid}")
            elif t.get("id") not in (ev_by_id[eid].get("linked_terms") or []):
                fails.append(f"BIDIRECTIONAL LINK BROKEN {t.get('id')} -> {eid} not in linked_terms")
        for a in t.get("aliases") or []:
            if isinstance(a, dict) and not a.get("note"):
                fails.append(f"TERM {t.get('id')} alias {a.get('form')} lacks merge note")

    for e in evidence:
        if e.get("source_id") not in src_ids:
            fails.append(f"EVIDENCE {e.get('id')} references missing source {e.get('source_id')}")
        q = e.get("quote") or ""
        if len(q) < 20:
            fails.append(f"EVIDENCE {e.get('id')} quote too short ({len(q)} chars)")
        loc = e.get("locator") or ""
        if not any(m in loc for m in LOCATOR_MARKERS):
            fails.append(f"EVIDENCE {e.get('id')} locator lacks section/page marker: {loc!r}")
        for tid in e.get("linked_terms") or []:
            if tid not in term_ids:
                fails.append(f"EVIDENCE {e.get('id')} links missing term {tid}")

    for s in sources:
        if s.get("status") not in SOURCE_STATUS:
            fails.append(f"SOURCE {s.get('id')} bad status {s.get('status')}")
        if not s.get("reading_scope"):
            fails.append(f"SOURCE {s.get('id')} reading_scope empty")
        if not (s.get("identifier") or s.get("doi")):
            fails.append(f"SOURCE {s.get('id')} has neither identifier nor doi")

    for p in pending:
        if not p.get("reason"):
            fails.append(f"PENDING {p.get('id')} reason empty")
        if not p.get("needed_evidence"):
            warns.append(f"PENDING {p.get('id')} needed_evidence empty")

    for key in ["task", "input_echo", "steps", "tools_used", "validator", "unfinished"]:
        if key not in runlog:
            fails.append(f"RUN-LOG missing key {key}")

    print(f"terms={len(terms)} pending={len(pending)} sources={len(sources)} "
          f"evidence={len(evidence)} changes={len(changes)}")
    for w in warns:
        print("WARN", w)
    if fails:
        for f in fails:
            print("FAIL", f)
        print(f"RESULT: FAIL ({len(fails)} failures)")
        return 1
    print("RESULT: PASS (all structural, linkage and discipline checks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
