#!/usr/bin/env python3
"""nanopub_zx.py — span-first nanopublication pipeline (zhouxi build).

Commands:
  run    Full pipeline in one invocation: discover inputs under
         /input, mine assertions, write a contract-complete
         provisional product set, then build final outputs.
  init   Mine assertions and write the provisional product set
         plus /app/work/review_flat.json (the ONE flat file an
         agent may edit: per-claim verdict/triple/text overrides,
         __add__ claims, __source__ metadata corrections).
  build  Apply review_flat.json, reassemble nanopublications,
         self-check, and print a MISSING list for anything the
         output contract still lacks.
  verify Re-check /app/output/result.json against the contract
         and mechanically verify quotes against source texts.

Defaults follow the platform runtime contract: skill installed
at /skills/weekly-skill, inputs /input/case.json + /input/task.md,
work under /app/work, deliverables under /app/output including
result.json with case_id and every output_contract field.
Local testing may override --input-dir/--work-dir/--out-dir.

Failure handling: any stage that cannot complete still writes a
partial product set (result.json with status 部分完成/无法判断,
named limits, MISSING list) instead of crashing empty-handed.
"""
import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from spanmine import mine_source, boundary_contains  # noqa: E402
import ledger as L  # noqa: E402

DOI_RE = re.compile(r"10\.\d{4,9}/[^\s\"'<>]+")
YEAR_RE = re.compile(r"\b(19|20)\d{2}\b")


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path, obj):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(obj, ensure_ascii=False, indent=2),
                          encoding="utf-8")


def contract_fields(case):
    oc = case.get("output_contract") or case.get("outputContract") or []
    fields = []
    def add(x):
        if isinstance(x, str) and x not in fields:
            fields.append(x)
    if isinstance(oc, list):
        for item in oc:
            if isinstance(item, str):
                add(item)
            elif isinstance(item, dict):
                for k in ("field", "name", "key"):
                    if item.get(k):
                        add(item[k])
    elif isinstance(oc, dict):
        for k, v in oc.items():
            add(k)
            if isinstance(v, dict):
                for sub in v.get("fields", []):
                    add(sub if isinstance(sub, str) else sub.get("field", ""))
    return [f for f in fields if f]


def discover_sources(input_dir, case):
    """Return (sources, source_texts, notes). Sources are real
    material files under /input or embedded text in case.json."""
    input_dir = Path(input_dir)
    sources, texts, notes = [], {}, []
    skip = {"case.json", "task.md"}
    candidates = []
    for p in sorted(input_dir.rglob("*")):
        if p.is_file() and p.name not in skip and p.suffix.lower() in (
                ".md", ".txt", ".xml", ".json", ".pdf", ".html", ".htm"):
            candidates.append(p)
    for p in candidates:
        sid = "src-" + re.sub(r"[^A-Za-z0-9]+", "-", p.stem).strip("-").lower()
        text = ""
        if p.suffix.lower() == ".pdf":
            text = extract_pdf_text(p)
            if not text:
                notes.append("PDF %s yielded no text layer (scanned?); "
                             "claims from it cannot be quoted" % p.name)
        else:
            try:
                text = p.read_text(encoding="utf-8", errors="replace")
            except Exception as e:
                notes.append("unreadable material %s: %s" % (p.name, e))
        if text.strip():
            sources.append({"source_id": sid, "file": p.name})
            texts[sid] = text
    # embedded text fields in case.json
    for key in ("paper_text", "source_text", "material", "content",
                "abstract", "text", "excerpt"):
        v = case.get(key)
        if isinstance(v, str) and len(v) > 120:
            sid = "src-embedded-" + key
            sources.append({"source_id": sid, "file": "case.json:" + key})
            texts[sid] = v
    if not sources:
        notes.append("no readable material found under input dir")
    return sources, texts, notes


def extract_pdf_text(path):
    for mod_name in ("pypdf", "PyPDF2", "fitz"):
        try:
            mod = __import__(mod_name)
        except Exception:
            continue
        try:
            if mod_name == "fitz":
                doc = mod.open(str(path))
                return "\n\n".join(page.get_text() for page in doc)
            reader = mod.PdfReader(str(path))
            return "\n\n".join((pg.extract_text() or "") for pg in reader.pages)
        except Exception:
            continue
    return ""


def extract_metadata(text, case, source_id):
    """Paper metadata from the material header; cited years inside
    body sentences are never promoted to the paper year."""
    head = text[:2500]
    meta = {"source_id": source_id, "title": None, "authors": [],
            "year": None, "doi": None, "version": None}
    m = re.search(r"^#\s+(.+)$", head, re.M) or re.search(r"[Tt]itle[:：]\s*(.+)", head)
    if m:
        meta["title"] = m.group(1).strip()
    m = re.search(r"[Aa]uthors?[:：]\s*(.+)", head)
    if m:
        meta["authors"] = [a.strip() for a in re.split(r"[,;，、]", m.group(1)) if a.strip()]
    m = re.search(r"\b(?:19|20)\d{2}\b", head)
    if m:
        meta["year"] = int(m.group(0))
    m = DOI_RE.search(head)
    if m:
        meta["doi"] = m.group(0).rstrip(".")
    for key, field in (("title", "title"), ("year", "year"), ("doi", "doi")):
        if case.get(key) and not meta.get(field):
            meta[field] = case[key]
    if case.get("authors") and not meta["authors"]:
        meta["authors"] = case["authors"]
    return meta


def mine_all(sources, texts, case):
    all_cands, metas = [], {}
    for s in sources:
        sid = s["source_id"]
        metas[sid] = extract_metadata(texts[sid], case, sid)
        metas[sid]["file"] = s["file"]
        all_cands.extend(mine_source(sid, texts[sid]))
    for i, c in enumerate(all_cands, 1):
        c["id"] = "zx%03d" % i
    L.dedup(all_cands)
    conflicts = L.pair_conflicts(all_cands)
    return all_cands, metas, conflicts


def flat_template(candidates, metas):
    flat = {"__source__": {}, "__add__": []}
    for sid, m in metas.items():
        flat["__source__"][sid] = {k: m.get(k) for k in
                                   ("title", "authors", "year", "doi", "version")}
    for c in candidates:
        flat[c["id"]] = {"verdict": c["verdict"], "subject": c.get("subject"),
                         "predicate": c.get("predicate"), "object": c.get("object"),
                         "assertion_text": c["assertion_text"], "note": ""}
    return flat


def apply_flat(candidates, metas, flat, audit):
    for sid, corr in (flat.get("__source__") or {}).items():
        if sid in metas and isinstance(corr, dict):
            for k, v in corr.items():
                if v not in (None, "", []) and metas[sid].get(k) != v:
                    audit.append("source %s %s: %r -> %r" % (sid, k, metas[sid].get(k), v))
                    metas[sid][k] = v
    by_id = {c["id"]: c for c in candidates}
    for cid, edit in flat.items():
        if cid.startswith("__") or cid not in by_id or not isinstance(edit, dict):
            continue
        c = by_id[cid]
        for k in ("subject", "predicate", "object", "assertion_text"):
            if edit.get(k) and edit[k] != c.get(k):
                audit.append("%s %s overridden by agent" % (cid, k))
                c[k] = edit[k]
                c["triple_status"] = "agent_supplied"
        if edit.get("verdict") and edit["verdict"] != c["verdict"]:
            audit.append("%s verdict %s -> %s (agent)" % (cid, c["verdict"], edit["verdict"]))
            c["verdict"] = edit["verdict"]
            c["verdict_reason"] = edit.get("note") or "agent override in review_flat.json"
    for j, add in enumerate(flat.get("__add__") or [], 1):
        if not isinstance(add, dict) or not add.get("assertion_text"):
            continue
        sid = add.get("source_id") or (next(iter(metas)) if metas else "src-none")
        quote = add.get("quote", "")
        ok = bool(quote) and boundary_contains(
            (add.get("subject") or "x")[:0] or quote[:20], quote)
        c = {"id": "zxA%02d" % j, "source_id": sid,
             "assertion_text": add["assertion_text"],
             "subject": add.get("subject"), "predicate": add.get("predicate"),
             "object": add.get("object"), "triple_status": "agent_supplied",
             "polarity": add.get("polarity", "positive"), "hedge": add.get("hedge"),
             "attribution": "this_paper", "qualifiers": add.get("qualifiers", {}),
             "grounding": {"subject": "source", "object": "source"},
             "evidence": [{"source_id": sid,
                           "locator": add.get("locator", "agent-supplied"),
                           "quote": quote, "evidence_type": "direct",
                           "char_offset": -1}] if quote else [],
             "confidence": {"level": "medium", "basis": "agent-added via review_flat.json"},
             "cues": ["agent_added"],
             "verdict": "publishable" if quote else "excluded_unsupported",
             "verdict_reason": "agent-added claim" if quote else
             "agent-added claim without a quote; excluded",
             "encoding_damaged": False}
        candidates.append(c)
        audit.append("agent added claim %s" % c["id"])
    L.dedup(candidates)
    return L.pair_conflicts(candidates)


ALIAS_RULES = [
    (r"nanopub", "nanopublications"),
    (r"claim|assertion", "nanopublications"),
    (r"ledger", "assertion_ledger"),
    (r"evidence|anchor", "evidence"),
    (r"source|provenance|paper|reference", "sources"),
    (r"conflict|contradict", "conflicts"),
    (r"uncertain|limitation|gap", "uncertainties"),
    (r"summary|conclusion|overview", "summary"),
    (r"status", "status"),
    (r"count|statistic", "counts"),
    (r"valid|check|quality", "validation"),
    (r"excluded|unsupported|rejected", "excluded_claims"),
    (r"confiden", "confidence_summary"),
]


def assemble_result(case, candidates, metas, conflicts, texts, notes, audit):
    case_id = str(case.get("case_id") or case.get("id") or "unknown-case")
    pub = [c for c in candidates if c["verdict"] == "publishable"]
    excluded = [c for c in candidates if c["verdict"] != "publishable"]
    nanopubs = [L.nanopub_jsonld(c, metas[c["source_id"]], case_id) for c in pub]
    problems = L.verify_quotes(candidates, texts)
    counts = {"candidates_mined": len(candidates), "publishable": len(pub),
              "excluded": len(excluded),
              "merged_duplicates": sum(1 for c in candidates if c["verdict"] == "merged_duplicate"),
              "encoding_damaged_excluded": sum(1 for c in candidates if c["verdict"] == "excluded_encoding_damaged"),
              "conflict_pairs": len(conflicts),
              "sources": len(metas)}
    uncertainties = list(notes)
    for c in candidates:
        chain = L.provenance_chain(c, metas[c["source_id"]])
        if c["verdict"] == "publishable" and chain["missing_links"]:
            uncertainties.append("%s provenance missing: %s" % (c["id"], ", ".join(chain["missing_links"])))
        if c.get("attribution") == "cited_work" and c["verdict"] == "publishable":
            uncertainties.append("%s is a cited-work claim (attributed, not this paper's finding)" % c["id"])
    for p in problems:
        uncertainties.append("verify: %s %s" % (p["claim_id"], p["code"]))
    if not candidates:
        status, status_reason = "无法判断", "no claim-bearing assertions could be mined from the material"
    elif problems or notes or excluded:
        status, status_reason = "部分完成", "all mined candidates concluded; see uncertainties and excluded_claims"
        if pub and not problems and not notes:
            status, status_reason = "成功", "all candidates concluded; exclusions carry reasons"
    else:
        status, status_reason = "成功", "all candidates concluded publishable"
    summary_lines = ["%d publishable nanopublications from %d mined candidates "
                     "(%d excluded with reasons, %d conflict pairs)."
                     % (len(pub), len(candidates), len(excluded), len(conflicts))]
    for c in pub:
        ev = (c.get("evidence") or [{}])[0]
        summary_lines.append("- [%s] %s (%s @ %s)" % (c["id"], c["assertion_text"],
                                                      c["source_id"], ev.get("locator", "")))
    result = {
        "case_id": case_id, "status": status, "status_reason": status_reason,
        "summary": "\n".join(summary_lines),
        "nanopublications": nanopubs,
        "assertion_ledger": [{"claim_id": c["id"], "verdict": c["verdict"],
                              "verdict_reason": c["verdict_reason"],
                              "subject": c.get("subject"), "predicate": c.get("predicate"),
                              "object": c.get("object"), "polarity": c.get("polarity"),
                              "assertion_text": c["assertion_text"],
                              "evidence": c.get("evidence", []),
                              "confidence": c.get("confidence")}
                             for c in candidates],
        "excluded_claims": [{"claim_id": c["id"], "verdict": c["verdict"],
                             "reason": c["verdict_reason"],
                             "assertion_text": c["assertion_text"]} for c in excluded],
        "conflicts": conflicts,
        "sources": list(metas.values()),
        "counts": counts,
        "evidence": {"method": "span-first mining (spanmine.py) + ledger assembly "
                               "(ledger.py); quotes mechanically verified against source text",
                     "quote_verification_problems": problems,
                     "locator_scheme": "paragraph-id/sentence-index + char offset; page-N prefix when page markers exist",
                     "uri_note": "urn:nanopub:zx: local placeholders, not minted trusty URIs"},
        "validation": {"quote_problems": problems,
                       "all_candidates_concluded": all(c.get("verdict") for c in candidates),
                       "content_hash": L.content_hash(nanopubs)},
        "confidence_summary": {lvl: sum(1 for c in pub if c.get("confidence", {}).get("level") == lvl)
                               for lvl in ("high", "medium", "low")},
        "uncertainties": uncertainties,
        "agent_override_audit": audit,
        "_unfilled_reasons": {},
    }
    # fill every output_contract field
    missing = []
    for field in contract_fields(case):
        if field in result and result[field] not in (None,):
            continue
        filled = False
        for pat, key in ALIAS_RULES:
            if re.search(pat, field, re.I) and key in result:
                result[field] = result[key]
                filled = True
                break
        if not filled:
            result[field] = None
            result["_unfilled_reasons"][field] = (
                "no honest value can be derived from the material for this "
                "contract field; left null rather than fabricated")
            missing.append(field)
    return result, missing


def write_products(out_dir, result, candidates, metas, case_id):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    write_json(out / "result.json", result)
    write_json(out / "nanopubs.jsonld", {"@context": "urn:nanopub:zx:context",
                                         "nanopublications": result["nanopublications"]})
    trig = ["# Nanopublications (zhouxi span-first build). Local URIs are",
            "# placeholders, not minted trusty URIs.", ""]
    for np_ in result["nanopublications"]:
        trig.append(L.nanopub_trig(np_))
        trig.append("")
    (out / "nanopubs.trig").write_text("\n".join(trig), encoding="utf-8")
    (out / "assertion_ledger.tsv").write_text(
        L.ledger_tsv(candidates, metas), encoding="utf-8")
    md = ["# Nanopublication review sheet", "",
          "Status: %s — %s" % (result["status"], result["status_reason"]), "",
          result["summary"], "", "## Uncertainties"]
    md += ["- " + u for u in result["uncertainties"]] or ["- none"]
    (out / "review_sheet.md").write_text("\n".join(md) + "\n", encoding="utf-8")


def load_case(input_dir):
    p = Path(input_dir) / "case.json"
    if not p.exists():
        return {"case_id": "unknown-case"}, ["case.json not found under input dir"]
    try:
        return read_json(p), []
    except Exception as e:
        return {"case_id": "unknown-case"}, ["case.json unreadable: %s" % e]


def do_init(args):
    case, notes = load_case(args.input_dir)
    sources, texts, dnotes = discover_sources(args.input_dir, case)
    notes += dnotes
    candidates, metas, conflicts = mine_all(sources, texts, case)
    result, missing = assemble_result(case, candidates, metas, conflicts,
                                      texts, notes, [])
    write_products(args.out_dir, result, candidates, metas, result["case_id"])
    work = Path(args.work_dir)
    work.mkdir(parents=True, exist_ok=True)
    write_json(work / "review_flat.json", flat_template(candidates, metas))
    write_json(work / "mined_state.json",
               {"case": case, "candidates": candidates, "metas": metas,
                "texts": texts, "notes": notes})
    print("INIT case_id=%s candidates=%d publishable=%d status=%s"
          % (result["case_id"], len(candidates),
             result["counts"]["publishable"], result["status"]))
    print("MISSING: " + (", ".join(missing) if missing else "none"))
    return 0


def do_build(args):
    work = Path(args.work_dir)
    state_p = work / "mined_state.json"
    if not state_p.exists():
        print("MISSING: mined_state.json (run init first); writing partial fallback")
        return do_partial(args, "build called before init")
    state = read_json(state_p)
    candidates, metas, texts = state["candidates"], state["metas"], state["texts"]
    audit = []
    flat_p = work / "review_flat.json"
    if flat_p.exists():
        try:
            flat = read_json(flat_p)
            conflicts = apply_flat(candidates, metas, flat, audit)
        except Exception as e:
            audit.append("review_flat.json unreadable, ignored: %s" % e)
            conflicts = L.pair_conflicts(candidates)
    else:
        conflicts = L.pair_conflicts(candidates)
    result, missing = assemble_result(state["case"], candidates, metas,
                                      conflicts, texts, state["notes"], audit)
    write_products(args.out_dir, result, candidates, metas, result["case_id"])
    print("BUILD case_id=%s publishable=%d excluded=%d status=%s overrides=%d"
          % (result["case_id"], result["counts"]["publishable"],
             result["counts"]["excluded"], result["status"], len(audit)))
    print("MISSING: " + (", ".join(missing) if missing else "none"))
    return 0


def do_partial(args, reason):
    case, notes = load_case(args.input_dir)
    case_id = str(case.get("case_id") or "unknown-case")
    result = {"case_id": case_id, "status": "部分完成",
              "status_reason": reason, "summary": "Partial fallback: " + reason,
              "nanopublications": [], "assertion_ledger": [],
              "excluded_claims": [], "conflicts": [], "sources": [],
              "counts": {"candidates_mined": 0, "publishable": 0, "excluded": 0},
              "evidence": {"method": "partial fallback", "quote_verification_problems": []},
              "validation": {"quote_problems": [], "all_candidates_concluded": True},
              "confidence_summary": {"high": 0, "medium": 0, "low": 0},
              "uncertainties": notes + [reason], "agent_override_audit": [],
              "_unfilled_reasons": {}}
    missing = []
    for field in contract_fields(case):
        if field not in result:
            result[field] = None
            result["_unfilled_reasons"][field] = "partial fallback: " + reason
            missing.append(field)
    write_products(args.out_dir, result, [], {}, case_id)
    print("PARTIAL case_id=%s reason=%s" % (case_id, reason))
    print("MISSING: " + (", ".join(missing) if missing else "none"))
    return 0


def do_verify(args):
    case, _ = load_case(args.input_dir)
    rp = Path(args.out_dir) / "result.json"
    if not rp.exists():
        print("VERIFY FAIL: result.json missing")
        return 1
    result = read_json(rp)
    problems = []
    if not result.get("case_id"):
        problems.append("case_id missing")
    for f in contract_fields(case):
        if f not in result:
            problems.append("contract field absent: " + f)
    state_p = Path(args.work_dir) / "mined_state.json"
    if state_p.exists():
        state = read_json(state_p)
        qp = L.verify_quotes(state["candidates"], state["texts"])
        pub_ids = {n["claim_id"] for n in result.get("nanopublications", [])}
        qp = [p for p in qp if p["claim_id"] in pub_ids]
        problems += ["quote check %s %s" % (p["claim_id"], p["code"]) for p in qp]
    if problems:
        print("VERIFY FAIL: " + "; ".join(problems))
        return 1
    print("VERIFY PASS case_id=%s contract_fields=%d nanopubs=%d"
          % (result["case_id"], len(contract_fields(case)),
             len(result.get("nanopublications", []))))
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=["run", "init", "build", "verify"])
    ap.add_argument("--input-dir", default="/input")
    ap.add_argument("--work-dir", default="/app/work")
    ap.add_argument("--out-dir", default="/app/output")
    args = ap.parse_args()
    try:
        if args.command == "run":
            do_init(args)
            return do_build(args)
        if args.command == "init":
            return do_init(args)
        if args.command == "build":
            return do_build(args)
        return do_verify(args)
    except Exception as e:
        print("ERROR %s; writing partial fallback" % e)
        try:
            return do_partial(args, "pipeline error: %s" % e)
        except Exception as e2:
            print("FATAL partial fallback failed: %s" % e2)
            return 2


if __name__ == "__main__":
    sys.exit(main())
