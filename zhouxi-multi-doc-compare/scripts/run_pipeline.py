#!/usr/bin/env python3
"""zhouxi multi-document comparison pipeline: claim graph + timeline + lineage.

One command runs the whole pipeline:
  python3 /skills/weekly-skill/scripts/run_pipeline.py --auto \
      --case /input/case.json --work /app/work --out /app/output

--auto first writes a contract-complete provisional artifact set, then
builds from /app/work/claims.jsonl (the ONE flat file the agent fills)
when it exists. --build forces a build; --verify independently re-checks
the delivered artifacts. Any failure still leaves a partial artifact set
with the cause named; exit 2 only when the output dir is unwritable.
"""
import argparse, csv, io, json, os, re, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import graph_core as gc

ARTIFACTS = ["result.json", "claim-graph.json", "claim-graph.md",
             "slot-matrix.csv", "timeline.json", "timeline.md",
             "lineage.json", "slot-conclusions.json", "synthesis.md",
             "coverage.md", "claims.jsonl"]

# ------------------------------------------------------------ case / contract
def load_case(path):
    case = {}
    if path and os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                case = json.load(f)
        except Exception:
            case = {}
    case_id = case.get("case_id") or case.get("id") or "unknown-case"
    contract = case.get("output_contract") or case.get("outputContract") or []
    fields = []
    if isinstance(contract, dict):
        fields = list(contract.keys())
    elif isinstance(contract, list):
        for item in contract:
            if isinstance(item, str):
                fields.append(item)
            elif isinstance(item, dict):
                fields.append(item.get("field") or item.get("name") or item.get("key") or "")
    fields = [f for f in fields if f]
    if not fields:
        fields = ["claim_graph", "timeline_differences", "lineage",
                  "conflict_severity", "slot_conclusions", "silence_report",
                  "coverage", "synthesis", "evidence", "uncertainties", "status"]
    return case_id, fields, case

def load_workorder(case_path):
    wo = {}
    if case_path:
        cand = os.path.join(os.path.dirname(os.path.abspath(case_path)),
                            "comparison-workorder.json")
        if os.path.exists(cand):
            try:
                with open(cand, encoding="utf-8") as f:
                    wo = json.load(f)
            except Exception:
                wo = {}
    return wo

# ------------------------------------------------------------ flat file parsing
def parse_claims(path):
    """Parse the one flat file. Bad lines are quarantined with conclusions,
    never abort the build."""
    docs, claims, gaps, quarantined = {}, [], [], []
    if not path or not os.path.exists(path):
        return docs, claims, gaps, quarantined
    with open(path, encoding="utf-8", errors="replace") as f:
        lines = f.read().splitlines()
    for n, line in enumerate(lines, 1):
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except Exception as e:
            quarantined.append({"line": n, "conclusion": f"quarantined:unparseable_json:{e.__class__.__name__}"})
            continue
        rtype = (rec.get("record_type") or "claim").lower()
        if rtype == "doc":
            did = rec.get("doc_id")
            if not did:
                quarantined.append({"line": n, "conclusion": "quarantined:doc_record_missing_doc_id"})
                continue
            docs[did] = rec
            continue
        if rtype == "gap":
            gaps.append(rec)
            continue
        cid = rec.get("claim_id") or f"line{n}"
        rec["claim_id"] = cid
        problems = []
        if not rec.get("doc_id"):
            problems.append("missing_doc_id")
        if not rec.get("paragraph_id"):
            problems.append("missing_paragraph_id")
        if not rec.get("slot_family"):
            problems.append("missing_slot_family")
        quote = rec.get("quote") or ""
        if "�" in quote or "�" in (rec.get("claim_text") or ""):
            problems.append("encoding_damaged_replacement_char")
        if problems:
            quarantined.append({"line": n, "claim_id": cid,
                                "conclusion": "quarantined:" + ",".join(problems)})
            continue
        claims.append(rec)
    # claims pointing at undeclared docs: keep, synthesize a doc stub with flag
    for c in claims:
        if c["doc_id"] not in docs:
            docs[c["doc_id"]] = {"doc_id": c["doc_id"], "record_type": "doc",
                                 "date": "not reported", "version_label": "not reported",
                                 "task": c.get("task") or "not reported",
                                 "conclusion": "doc_record_missing:stub_from_claim"}
    return docs, claims, gaps, quarantined

# ------------------------------------------------------------ build
def build(case_path, claims_path, out_dir):
    case_id, contract_fields, case = load_case(case_path)
    workorder = load_workorder(case_path)
    docs, claims, gaps, quarantined = parse_claims(claims_path)
    uncertainties = []
    for q in quarantined:
        uncertainties.append(f"quarantined line {q['line']}: {q['conclusion']}")
    for did, d in sorted(docs.items()):
        if d.get("conclusion"):
            uncertainties.append(f"doc {did}: {d['conclusion']}")
        if not d.get("date") or str(d.get("date")).lower() in ("not reported", "unknown"):
            uncertainties.append(f"doc {did}: date_not_reported (timeline order flagged)")

    # normalize + polarity cross-check + slot assignment
    for c in claims:
        nv, nu, note = gc.normalize_value(c.get("value"), c.get("unit")) \
            if c.get("kind") == "numeric" else (None, c.get("unit"), None)
        c["_nvalue"], c["_nunit"], c["_conversion"] = nv, nu, note
        c["_polarity_check"] = gc.cross_check_polarity(c)
        if c["_polarity_check"] != "polarity_consistent_with_text":
            uncertainties.append(f"claim {c['claim_id']}: {c['_polarity_check']}")
    slots, homonym_notes = gc.build_slots(claims)
    for c in claims:
        fam, mdef = gc.slot_key(c)
        for key, s in slots.items():
            if s["slot_family"] == fam and s["metric_definition"] == mdef:
                c["_slot"] = key
                break
    # workorder-named fields with no claims become silence-only slots
    wo_fields = workorder.get("fields") or workorder.get("comparison_fields") or []
    for wf in wo_fields:
        name = wf if isinstance(wf, str) else (wf.get("field") or wf.get("name") or "")
        if name and name not in slots and all(s["slot_family"] != name for s in slots.values()):
            slots[name] = {"slot": name, "slot_family": name, "metric_definition": "",
                           "claim_ids": [], "conclusion": "workorder_field:no_claims_extracted"}
            uncertainties.append(f"workorder field {name}: no claims extracted (silence)")

    roots = gc.lineage_roots(docs)
    by_id = {c["claim_id"]: c for c in claims}
    for c in claims:
        c["_superseded_by"] = gc.superseded_by(c, by_id, docs)
        c["_evidence_root"] = gc.evidence_root(c, docs, roots)
        if c["_superseded_by"]:
            c["_conclusion"] = f"superseded_by:{c['_superseded_by']}"
        elif (c.get("attribution") or "").lower() == "cited":
            c["_conclusion"] = f"cited_evidence:root={c['_evidence_root']}:not_independent"
        else:
            c["_conclusion"] = "included_as_independent_evidence"
        if c["_polarity_check"] != "polarity_consistent_with_text":
            c["_conclusion"] += f";{c['_polarity_check']}"

    edges = []
    for i in range(len(claims)):
        for j in range(i + 1, len(claims)):
            a, b = claims[i], claims[j]
            if a["_slot"] != b["_slot"]:
                continue
            if a["doc_id"] == b["doc_id"]:
                continue  # intra-document handled separately
            edges.append(gc.make_edge(a, b, docs, roots))
    intra = gc.intra_document_edges(claims)
    for e in intra:
        if e["verdict"] == "intra_document_conflict":
            uncertainties.append(f"intra-document conflict {e['pair']} in {e['doc_id']}: {e['conclusion']}")
    timeline = gc.build_timeline(claims, docs, roots)
    cells = gc.silence_cells(docs, slots, claims, gaps)
    conclusions = [gc.slot_conclusion(k, [by_id[i] for i in s["claim_ids"]], edges, docs, roots)
                   for k, s in sorted(slots.items())]
    for sc in conclusions:
        if sc["conclusion"].startswith("contested"):
            uncertainties.append(f"slot {sc['slot']}: {sc['conclusion']} ({sc['basis']})")

    # lineage summary
    lineage = {"roots": roots,
               "docs": [{"doc_id": d, "date": (docs[d] or {}).get("date"),
                         "version_label": (docs[d] or {}).get("version_label"),
                         "supersedes": (docs[d] or {}).get("supersedes"),
                         "cites": (docs[d] or {}).get("cites") or [],
                         "lineage_root": roots.get(d, d),
                         "conclusion": "lineage_recorded"} for d in sorted(docs)],
               "independent_roots_per_slot": {sc["slot"]: sc["independent_roots"] for sc in conclusions}}

    counts = {"documents": len(docs), "claims": len(claims),
              "quarantined": len(quarantined), "slots": len(slots),
              "edges": len(edges), "intra_document_pairs": len(intra),
              "timeline_chains": len(timeline),
              "verdicts": {v: sum(1 for e in edges if e["verdict"] == v)
                           for v in sorted({e["verdict"] for e in edges})},
              "silence_cells": {v: sum(1 for c in cells if c["conclusion"].split(":")[0] == v)
                                for v in sorted({c["conclusion"].split(":")[0] for c in cells})}}
    provenance = [{"claim_id": c["claim_id"], "doc_id": c["doc_id"],
                   "paragraph_id": c.get("paragraph_id"), "quote": c.get("quote"),
                   "slot": c["_slot"], "conclusion": c["_conclusion"]} for c in claims]
    conflicts = [e for e in edges if e["verdict"] in ("conflict", "partial_conflict")]
    statements = []
    for n, sc in enumerate(conclusions, 1):
        statements.append({"statement_id": f"S-{n:02d}", "slot": sc["slot"],
                           "text": f"[{sc['slot']}] {sc['conclusion']} — {sc['basis']}",
                           "claim_ids": sc["current_claim_ids"] + sc["superseded_claim_ids"],
                           "independent_roots": sc["independent_roots"]})
    coverage = {"cells": cells, "total_cells": len(cells),
                "reported": sum(1 for c in cells if c["conclusion"] == "reported"),
                "conclusion": "every_doc_slot_cell_has_conclusion"}
    terminology = {"homonym_splits": homonym_notes,
                   "slots": [{"slot": k, "slot_family": s["slot_family"],
                              "metric_definition": s["metric_definition"],
                              "conclusion": s["conclusion"]} for k, s in sorted(slots.items())]}

    canonical = {
        "claim_graph": {"nodes": [{"claim_id": c["claim_id"], "doc_id": c["doc_id"],
                                   "slot": c["_slot"], "kind": c.get("kind"),
                                   "value": c["_nvalue"], "unit": c["_nunit"],
                                   "polarity": c.get("polarity"),
                                   "evidence_root": c["_evidence_root"],
                                   "conclusion": c["_conclusion"]} for c in claims],
                        "edges": edges, "intra_document": intra},
        "comparison_table": {"slots": sorted(slots), "docs": sorted(docs), "cells": cells},
        "agreement_conflict_matrix": edges,
        "timeline_differences": timeline,
        "lineage": lineage,
        "conflict_severity": conflicts,
        "conflict_analysis": conflicts,
        "slot_conclusions": conclusions,
        "field_relations": conclusions,
        "consensus": [s for s in conclusions if s["conclusion"].startswith("consensus")],
        "silence_report": [c for c in cells if c["conclusion"] != "reported"],
        "coverage": coverage,
        "terminology_table": terminology,
        "statements": statements,
        "synthesis": "\n".join(s["text"] for s in statements),
        "provenance": provenance,
        "documents": lineage["docs"],
        "counts": counts,
    }
    status = "ok"
    if quarantined or len(docs) < 2 or not claims:
        status = "partial"
    if any("date_not_reported" in u or "doc_record_missing" in u
           or "polarity_text_mismatch" in u or "polarity_missing" in u
           for u in uncertainties):
        status = "partial"
    result, unfilled = assemble_result(case_id, contract_fields, canonical, status,
                                       uncertainties, counts, claims)
    if unfilled:
        status = "partial"
        result["status"] = "partial"
    write_artifacts(out_dir, result, canonical, claims, docs, slots, cells,
                    timeline, lineage, conclusions, statements, claims_path)
    # self-check: print MISSING lines
    missing = []
    for f in unfilled:
        missing.append(f"MISSING contract_field:{f}")
    for q in quarantined:
        missing.append(f"MISSING quarantined_line_{q['line']}:{q['conclusion']}")
    no_concl = [c["claim_id"] for c in claims if not c.get("_conclusion")]
    for cid in no_concl:
        missing.append(f"MISSING claim_conclusion:{cid}")
    print(f"documents: {len(docs)} claims: {len(claims)} slots: {len(slots)} edges: {len(edges)}")
    print(f"verdict counts: {json.dumps(counts['verdicts'], ensure_ascii=False)}")
    print(f"timeline chains: {len(timeline)} quarantined: {len(quarantined)}")
    for m in missing:
        print(m)
    print("SELF_CHECK: " + ("PASS" if not no_concl else "FAIL"))
    print(f"status: {result['status']}")
    print(f"outputs written to {out_dir}")
    return result

def assemble_result(case_id, contract_fields, canonical, status, uncertainties, counts, claims):
    aliases = {"comparison_matrix": "comparison_table", "matrix": "comparison_table",
               "conflicts": "conflict_severity", "conflict": "conflict_severity",
               "timeline": "timeline_differences", "version_differences": "timeline_differences",
               "source_lineage": "lineage", "provenance_index": "provenance",
               "evidence_index": "provenance", "silence": "silence_report",
               "conclusions": "slot_conclusions", "integrated_conclusions": "slot_conclusions",
               "graph": "claim_graph", "claim_graph_edges": "claim_graph"}
    result = {"case_id": case_id}
    unfilled = []
    evidence = {"method": "claim_graph+timeline+lineage",
                "claims_used": [c["claim_id"] for c in claims],
                "conversions": [c["_conversion"] for c in claims if c.get("_conversion")],
                "tolerance": gc.TOLERANCE, "blocking_keys": gc.BLOCKING_KEYS,
                "counts": counts}
    for f in contract_fields:
        if f == "case_id":
            continue
        if f == "status":
            result[f] = status
        elif f == "evidence":
            result[f] = evidence
        elif f == "uncertainties":
            result[f] = uncertainties
        elif f in canonical:
            result[f] = canonical[f]
        elif f in aliases and aliases[f] in canonical:
            result[f] = canonical[aliases[f]]
        else:
            hit = None
            for k in canonical:
                if f in k or k in f:
                    hit = k
                    break
            if hit:
                result[f] = canonical[hit]
            else:
                result[f] = None
                unfilled.append(f)
    result["status"] = status
    result["evidence"] = evidence
    result["uncertainties"] = uncertainties
    result["unfilled_contract_fields"] = unfilled
    return result, unfilled

# ------------------------------------------------------------ artifact writers
def write_artifacts(out_dir, result, canonical, claims, docs, slots, cells,
                    timeline, lineage, conclusions, statements, claims_path):
    os.makedirs(out_dir, exist_ok=True)
    def wj(name, obj):
        with open(os.path.join(out_dir, name), "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, indent=2, sort_keys=True)
            f.write("\n")
    def wt(name, text):
        with open(os.path.join(out_dir, name), "w", encoding="utf-8") as f:
            f.write(text)
    wj("result.json", result)
    wj("claim-graph.json", canonical["claim_graph"])
    wj("timeline.json", timeline)
    wj("lineage.json", lineage)
    wj("slot-conclusions.json", conclusions)
    # slot matrix CSV: slot x doc, value + anchor
    buf = io.StringIO()
    wr = csv.writer(buf)
    doc_ids = sorted(docs)
    wr.writerow(["slot"] + doc_ids + ["conclusion"])
    concl_map = {c["slot"]: c["conclusion"] for c in conclusions}
    for slot in sorted(slots):
        row = [slot]
        for d in doc_ids:
            cs = [c for c in claims if c["doc_id"] == d and c["_slot"] == slot]
            cell = next((c for c in cells if c["doc_id"] == d and c["slot"] == slot), {})
            if cs:
                parts = []
                for c in cs:
                    v = f"{c['_nvalue']} {c['_nunit']}" if c.get("kind") == "numeric" else str(c.get("polarity"))
                    parts.append(f"{v} [{c['doc_id']} {c.get('paragraph_id')}] ({c['claim_id']})")
                row.append("; ".join(parts))
            else:
                row.append(cell.get("conclusion", "silent_not_reported"))
        row.append(concl_map.get(slot, ""))
        wr.writerow(row)
    wt("slot-matrix.csv", buf.getvalue())
    # claim graph markdown
    lines = ["# Claim graph", "", "## Edges", "",
             "| pair | slot | verdict | severity | conclusion |", "|---|---|---|---|---|"]
    for e in canonical["claim_graph"]["edges"]:
        lines.append(f"| {e['pair']} | {e['slot']} | {e['verdict']} | {e.get('severity_band')} | {e['conclusion']} |")
    lines += ["", "## Intra-document pairs", ""]
    for e in canonical["claim_graph"]["intra_document"]:
        lines.append(f"- {e['pair']} ({e['doc_id']}, {e['slot']}): {e['verdict']} — {e['conclusion']}")
    wt("claim-graph.md", "\n".join(lines) + "\n")
    # timeline markdown
    lines = ["# Version / timeline differences", ""]
    for t in timeline:
        lines.append(f"## {t['slot']} (lineage root {t['lineage_root']})")
        for s in t["steps"]:
            lines.append(f"- {s['date']} {s['doc_id']} ({s['version_label']}): {s['claim_id']} value={s['value']} {s['unit'] or ''} polarity={s['polarity']}")
        lines.append(f"- Conclusion: {t['conclusion']}")
        lines.append("")
    wt("timeline.md", "\n".join(lines) + "\n")
    # synthesis
    lines = ["# Integrated synthesis (claim graph + timeline + lineage)", ""]
    for s in statements:
        lines.append(f"- [{s['statement_id']} · claims {', '.join(s['claim_ids']) or 'none'}] {s['text']}")
    lines += ["", "Every statement above traces to claim IDs; cited claims never "
              "count as independent corroboration; superseded version values are "
              "reported as drift, not as independent conflicts."]
    wt("synthesis.md", "\n".join(lines) + "\n")
    # coverage
    lines = ["# Coverage reconciliation", "",
             f"Cells: {len(cells)} total; reported "
             f"{sum(1 for c in cells if c['conclusion'] == 'reported')}.", ""]
    for c in cells:
        lines.append(f"- {c['doc_id']} × {c['slot']}: {c['conclusion']}")
    wt("coverage.md", "\n".join(lines) + "\n")
    # ship claims copy for re-run / verify
    if claims_path and os.path.exists(claims_path):
        with open(claims_path, encoding="utf-8", errors="replace") as f:
            wt("claims.jsonl", f.read())
    else:
        wt("claims.jsonl", "")

def write_provisional(case_path, out_dir, cause="provisional:claims_not_filled_yet"):
    case_id, contract_fields, _ = load_case(case_path)
    canonical = {"claim_graph": {"nodes": [], "edges": [], "intra_document": []},
                 "comparison_table": {"slots": [], "docs": [], "cells": []},
                 "agreement_conflict_matrix": [], "timeline_differences": [],
                 "lineage": {"roots": {}, "docs": [], "independent_roots_per_slot": {}},
                 "conflict_severity": [], "conflict_analysis": [],
                 "slot_conclusions": [], "field_relations": [], "consensus": [],
                 "silence_report": [], "coverage": {"cells": [], "total_cells": 0, "reported": 0},
                 "terminology_table": {"homonym_splits": [], "slots": []},
                 "statements": [], "synthesis": "", "provenance": [],
                 "documents": [], "counts": {"documents": 0, "claims": 0}}
    result, unfilled = assemble_result(case_id, contract_fields, canonical, "partial",
                                       [cause], canonical["counts"], [])
    result["unfilled_contract_fields"] = contract_fields[:]
    write_artifacts(out_dir, result, canonical, [], {}, {}, [], [], canonical["lineage"], [], [], None)
    print(f"provisional artifact set written to {out_dir} (status partial: {cause})")
    for f in contract_fields:
        print(f"MISSING contract_field:{f} (provisional)")
    return result

# ------------------------------------------------------------ verify
def verify(case_path, out_dir):
    fails = []
    case_id, contract_fields, _ = load_case(case_path)
    rpath = os.path.join(out_dir, "result.json")
    if not os.path.exists(rpath):
        print("VERIFY: FAIL - result.json missing")
        return 1
    with open(rpath, encoding="utf-8") as f:
        result = json.load(f)
    if result.get("case_id") != case_id:
        fails.append(f"case_id mismatch: {result.get('case_id')} != {case_id}")
    for fld in contract_fields:
        if fld not in result:
            fails.append(f"contract field missing from result.json: {fld}")
    claims_path = os.path.join(out_dir, "claims.jsonl")
    docs, claims, gaps, quarantined = parse_claims(claims_path)
    # recompute counts independently and compare with shipped graph
    gpath = os.path.join(out_dir, "claim-graph.json")
    if os.path.exists(gpath):
        with open(gpath, encoding="utf-8") as f:
            graph = json.load(f)
        if len(graph.get("nodes", [])) != len(claims):
            fails.append(f"graph nodes {len(graph.get('nodes', []))} != recomputed claims {len(claims)}")
        for n in graph.get("nodes", []):
            if not n.get("conclusion"):
                fails.append(f"node {n.get('claim_id')} has no conclusion")
        for e in graph.get("edges", []):
            if not e.get("conclusion") or not e.get("verdict"):
                fails.append(f"edge {e.get('pair')} has no verdict/conclusion")
    else:
        fails.append("claim-graph.json missing")
    # CSV cell tamper check: numeric values in CSV must exist in claims
    cpath = os.path.join(out_dir, "slot-matrix.csv")
    if os.path.exists(cpath) and claims:
        vals = set()
        for c in claims:
            if c.get("kind") == "numeric" and c.get("value") is not None:
                nv, _, _ = gc.normalize_value(c["value"], c.get("unit"))
                vals.add(str(nv))
        with open(cpath, encoding="utf-8") as f:
            rows = list(csv.reader(f))
        for row in rows[1:]:
            for cell in row[1:-1]:
                for m in re.finditer(r"(\d+(?:\.\d+)?)\s+(%|mAh/g|mAh/cm2|mg/cm2|mg/L|ohm)", cell):
                    if m.group(1) not in vals and str(float(m.group(1))) not in vals:
                        fails.append(f"CSV cell {row[0]} value {m.group(1)} {m.group(2)} does not match any claim value (tampered?)")
    # synthesis provenance
    spath = os.path.join(out_dir, "synthesis.md")
    if os.path.exists(spath):
        with open(spath, encoding="utf-8") as f:
            synth = f.read()
        ids = {c["claim_id"] for c in claims}
        for m in re.finditer(r"S-\d+", synth):
            pass  # statement ids checked below via slot-conclusions
        sc_path = os.path.join(out_dir, "slot-conclusions.json")
        if os.path.exists(sc_path):
            with open(sc_path, encoding="utf-8") as f:
                scs = json.load(f)
            for sc in scs:
                if not sc.get("conclusion"):
                    fails.append(f"slot {sc.get('slot')} has no conclusion")
                for cid in sc.get("current_claim_ids", []) + sc.get("superseded_claim_ids", []):
                    if cid not in ids:
                        fails.append(f"slot {sc.get('slot')} cites unknown claim {cid}")
    if fails:
        for x in fails:
            print(f"VERIFY: FAIL - {x}")
        return 1
    print("VERIFY: PASS")
    return 0

# ------------------------------------------------------------ main
TEMPLATE = """{"record_type":"doc","doc_id":"doc-1","date":"2024-01-15","version_label":"published v2","supersedes":"doc-0","cites":[],"task":"<task>","title":"<title>"}
{"record_type":"claim","claim_id":"C-01","doc_id":"doc-1","paragraph_id":"p-003","quote":"<verbatim fragment>","claim_text":"<claim in the document's own terms>","slot_family":"<slot>","kind":"numeric","value":0,"unit":"%","polarity":"","modality":"asserted","scope":"200 cycles","attribution":"own","cites_doc":"","task":"<task>","material":"<material>","dataset":"<dataset/pollutant/system>","metric_definition":"<exact definition>","budget":"<budget/scale or not reported>"}
{"record_type":"gap","doc_id":"doc-1","slot_family":"<slot>","reason":"appendix table illegible"}
"""

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--auto", action="store_true")
    ap.add_argument("--init", action="store_true")
    ap.add_argument("--build", action="store_true")
    ap.add_argument("--verify", action="store_true")
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default="/app/output")
    ap.add_argument("--claims", default=None)
    args = ap.parse_args()
    claims_path = args.claims or os.path.join(args.work, "claims.jsonl")
    try:
        os.makedirs(args.out, exist_ok=True)
        os.makedirs(args.work, exist_ok=True)
    except Exception as e:
        print(f"ERROR: output/work dir unwritable: {e}")
        return 2
    if args.verify:
        return verify(args.case, args.out)
    # --auto / --init / default: provisional first, always
    try:
        write_provisional(args.case, args.out)
    except Exception as e:
        print(f"ERROR: cannot write provisional set: {e}")
        return 2
    if args.init and not args.auto and not args.build:
        if not os.path.exists(claims_path):
            with open(claims_path, "w", encoding="utf-8") as f:
                f.write("")
            with open(os.path.join(args.work, "claims.template.jsonl"), "w", encoding="utf-8") as f:
                f.write(TEMPLATE)
        return 0
    # build when claims exist (or forced)
    has_claims = os.path.exists(claims_path) and os.path.getsize(claims_path) > 0
    if not has_claims:
        with open(os.path.join(args.work, "claims.template.jsonl"), "w", encoding="utf-8") as f:
            f.write(TEMPLATE)
        if not os.path.exists(claims_path):
            open(claims_path, "w").close()
        print(f"next: fill the ONE flat file {claims_path} (see claims.template.jsonl), then re-run this same command")
        return 0
    try:
        build(args.case, claims_path, args.out)
    except Exception as e:
        write_provisional(args.case, args.out, cause=f"build_failed:{e.__class__.__name__}:{e}")
        print(f"build failed, partial set kept: {e}")
    return 0

if __name__ == "__main__":
    sys.exit(main())
