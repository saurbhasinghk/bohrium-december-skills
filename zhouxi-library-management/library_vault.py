#!/usr/bin/env python3
"""Research-library vault: scan real files, build the work graph, place
files into a content-verified vault tree, rebuild the retrieval index,
answer the case's search questions, and emit a contract-complete
result.json. Every input record ends with exactly one concluded
disposition; failures produce a partial product set, never silence.

Usage (platform layout; always absolute paths):
  python3 /skills/weekly-skill/library_vault.py --auto \
      --case /input/case.json --input-dir /input \
      --work-dir /app/work --out-dir /app/output
  python3 /skills/weekly-skill/library_vault.py build \
      --case /input/case.json --input-dir /input \
      --work-dir /app/work --out-dir /app/output
  python3 /skills/weekly-skill/library_vault.py verify /app/output/result.json

--auto writes the complete product set immediately (result.json with
case_id and every output_contract field, vault tree, manifest, work
graph, alias report, orphan report, search answers, operation log) plus
ONE flat file for Agent review: <work-dir>/decisions_flat.json.
build re-runs with those decisions applied and prints a MISSING list.
verify re-checks the written artifacts independently.
"""
import argparse
import datetime
import hashlib
import json
import os
import shutil
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from vault_scan import scan_tree, sha256_file, slugify_tokens, parse_name_markers
from work_graph import build_graph, build_index, answer_questions, family_of

TIER = {
    "PLACED_CURRENT": "current",
    "PLACED_HISTORY": "history",
    "PLACED_ASSET": "assets",
}


def _load_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _find(case, keys, default=None):
    for k in keys:
        if isinstance(case, dict) and case.get(k) not in (None, "", [], {}):
            return case[k]
    return default


def extract_case(case):
    """Pull library inputs out of case.json in whatever shape they arrive."""
    files = _find(case, ["files", "inventory", "documents", "library", "file_list"], []) or []
    if isinstance(files, dict):
        files = files.get("files") or list(files.values())
    metadata = _find(case, ["metadata", "metadata_table", "index", "catalog"], {}) or {}
    aliases = _find(case, ["aliases", "alias_map", "alias"], {}) or {}
    if isinstance(aliases, list):
        aliases = {a.get("alias"): a.get("target") or a.get("path")
                   for a in aliases if isinstance(a, dict) and a.get("alias")}
    notes = _find(case, ["admin_notes", "administrative_notes", "version_notes", "notes"], []) or []
    questions = _find(case, ["questions", "searches", "search_questions", "queries"], []) or []
    contract = _find(case, ["output_contract", "output_fields", "required_fields"], None)
    case_id = _find(case, ["case_id", "id", "caseId"], None)
    # Per-file embedded metadata/aliases/admin hints.
    meta_by_rel = {}
    if isinstance(metadata, dict):
        for k, v in metadata.items():
            if isinstance(v, dict):
                meta_by_rel[str(k)] = v
    elif isinstance(metadata, list):
        for row in metadata:
            if isinstance(row, dict):
                p = row.get("path") or row.get("file") or row.get("rel_path")
                if p:
                    meta_by_rel[str(p)] = row
    inv_records = []
    for f in files:
        if not isinstance(f, dict):
            continue
        p = f.get("path") or f.get("rel_path") or f.get("file") or f.get("name")
        if not p:
            continue
        meta = dict(f.get("metadata") or {})
        for k, v in f.items():
            if k not in ("path", "rel_path", "file", "name", "metadata"):
                meta.setdefault(k, v)
        meta_by_rel[str(p)] = {**meta_by_rel.get(str(p), {}), **meta}
        for a in (meta.get("aliases") or []):
            aliases.setdefault(a, str(p))
        if meta.get("supersedes") or meta.get("current"):
            notes.append({"file": str(p), "supersedes": meta.get("supersedes"),
                          "current": meta.get("current"), "note": meta.get("admin_note", "")})
        inv_records.append({"rel_path": str(p), "name": os.path.basename(str(p)),
                            "ext": os.path.splitext(str(p))[1].lower(),
                            "size": f.get("size"), "sha256": f.get("hash") or f.get("sha256"),
                            "mtime_epoch": None, "kind": "inventory-only",
                            "head_text": str(meta.get("text") or meta.get("title") or ""),
                            "is_task_material": False})
    return {"case_id": case_id, "contract": contract, "meta_by_rel": meta_by_rel,
            "aliases": aliases, "notes": notes, "questions": questions,
            "inventory_records": inv_records}


def merge_records(scanned, inventory):
    """Real scanned files win; inventory-only entries fill the gaps."""
    by_rel = {r["rel_path"]: r for r in scanned}
    for inv in inventory:
        rel = inv["rel_path"]
        if rel in by_rel:
            if not by_rel[rel].get("sha256") and inv.get("sha256"):
                by_rel[rel]["sha256"] = inv["sha256"]
                by_rel[rel]["hash_source"] = "provided-inventory"
            continue
        # Inventory path may be a suffix of a scanned path. The suffix
        # must sit on a path boundary: inventory "a.csv" must not be
        # swallowed by a scanned "data/xa.csv" (bare endswith dropped
        # the inventory record silently).
        suffix = [p for p in by_rel if p.endswith("/" + rel)]
        if suffix:
            continue
        inv = dict(inv)
        inv["hash_source"] = "provided-inventory" if inv.get("sha256") else "none"
        by_rel[rel] = inv
    for r in by_rel.values():
        r.setdefault("hash_source", "computed-from-bytes" if r.get("sha256") else "none")
    return sorted(by_rel.values(), key=lambda r: r["rel_path"])


def resolve_meta_keys(meta_by_rel, records):
    """Re-key provided metadata onto scanned rel_paths where a key names
    a present file by basename or path suffix (unique match only), so
    index enrichment and orphan detection see the same identity.
    Unresolvable keys keep their original spelling and are reported as
    referenced-but-missing by the graph builder."""
    rels = [r["rel_path"] for r in records]
    resolved = {}
    for key, meta in (meta_by_rel or {}).items():
        if key in rels:
            resolved[key] = meta
            continue
        cands = [p for p in rels
                 if p.endswith("/" + str(key)) or os.path.basename(p) == os.path.basename(str(key))]
        resolved[cands[0] if len(cands) == 1 else key] = meta
    return resolved


def vault_path(record, disp, work):
    """Content-addressed placement: works/<work>/<tier>/<name>."""
    name = record.get("repaired_name") or record.get("name") or os.path.basename(record["rel_path"])
    info = parse_name_markers(name)
    stem, ext = os.path.splitext(name)
    base = slugify_tokens(info["base_tokens"])
    chain = work["chain_oldest_to_newest"] if work else []
    rel = record["rel_path"]
    if disp == "PLACED_HISTORY" and rel in chain:
        vpart = f"__v{chain.index(rel) + 1:02d}"
    elif disp == "PLACED_CURRENT" and len(chain) > 1:
        vpart = f"__v{len(chain):02d}"
    else:
        vpart = ""
    tier = TIER.get(disp, "assets")
    return f"works/{work['fingerprint'] if work else 'unfiled'}/{tier}/{base}{vpart}{ext.lower()}"


def place_files(records, dispositions, works, out_dir, do_copy=True):
    """Copy real files into the vault tree with hash verification.

    Never overwrites: a colliding target with different content gets a
    hash-prefix suffix; identical content concludes as duplicate. Returns
    (manifest, collisions, log_lines).
    """
    manifest, collisions, log = [], [], []
    taken = {}
    vault_root = os.path.join(out_dir, "library")
    for r in records:
        rel = r["rel_path"]
        d = dispositions.get(rel, {"disposition": "PLACED_ASSET", "reason": "default asset placement"})
        disp = d["disposition"]
        work = works.get(d.get("work")) if d.get("work") else None
        entry = {"source": rel, "disposition": disp, "reason": d["reason"],
                 "sha256": r.get("sha256"), "hash_source": r.get("hash_source"),
                 "size": r.get("size"), "work": d.get("work"),
                 "family": d.get("family"), "traps_defused": d.get("traps_defused", []),
                 "vault_path": None, "placed": False, "verified": None}
        if disp in TIER:
            target = vault_path(r, disp, work)
            # Suffix until the target is genuinely free: a single suffix
            # pass left the resolved name itself colliding on the third
            # same-name file, and the dest-exists branch then overwrote
            # an earlier placed file.
            attempt = 0
            while target.lower() in taken and taken[target.lower()] != rel:
                attempt += 1
                suffix = f"__{(r.get('sha256') or 'nohash')[:8]}" if attempt == 1 \
                    else f"__{(r.get('sha256') or 'nohash')[:8]}-{attempt}"
                stem, ext = os.path.splitext(vault_path(r, disp, work))
                resolved = f"{stem}{suffix}{ext}"
                collisions.append({"proposed": target, "conflicts_with": taken[target.lower()],
                                   "resolved_as": resolved, "source": rel})
                target = resolved
            taken[target.lower()] = rel
            entry["vault_path"] = target
            src = r.get("abs_path")
            if do_copy and src and os.path.isfile(src):
                # A record whose scan-time hash failed still gets a
                # verified placement: hash the source now; only a real
                # read failure leaves it unverified.
                if not r.get("sha256"):
                    try:
                        r["sha256"] = sha256_file(src)
                        r["hash_source"] = "computed-from-bytes"
                        entry["sha256"], entry["hash_source"] = r["sha256"], r["hash_source"]
                    except OSError:
                        pass
                dest = os.path.join(vault_root, target)
                try:
                    os.makedirs(os.path.dirname(dest), exist_ok=True)
                    n = 0
                    while os.path.exists(dest) and sha256_file(dest) != r.get("sha256"):
                        n += 1
                        stem, ext = os.path.splitext(os.path.join(vault_root, target))
                        dest = f"{stem}__{(r.get('sha256') or 'x')[:8]}" + (f"-{n}" if n > 1 else "") + ext
                        entry["vault_path"] = os.path.relpath(dest, vault_root)
                        taken[entry["vault_path"].lower()] = rel
                    if os.path.exists(dest):
                        entry["placed"], entry["verified"] = True, True
                        log.append(f"already-placed {rel} -> {entry['vault_path']}")
                    else:
                        shutil.copyfile(src, dest)
                        entry["placed"] = True
                        entry["verified"] = sha256_file(dest) == r.get("sha256")
                        log.append(f"placed {rel} -> {entry['vault_path']} verified={entry['verified']}")
                except OSError as exc:
                    # One bad destination must not sink the whole run
                    # into a partial overwrite of a good product set:
                    # conclude this record's placement as failed, name
                    # the recovery, and keep going.
                    entry["placed"], entry["verified"] = False, False
                    entry["placement_error"] = f"{type(exc).__name__}: {exc}"
                    log.append(f"placement-failed {rel} -> {target}: {entry['placement_error']}")
            else:
                entry["placed"] = False
                entry["verified"] = None
                log.append(f"virtual-placement {rel} -> {target} (no real bytes)")
        manifest.append(entry)
    return manifest, collisions, log


def apply_decisions(decisions, works, dispositions, alias_resolution):
    """Apply the Agent's flat decisions file. Keys:
    current:<fingerprint> -> rel_path   (override version-DAG head)
    alias:<alias> -> rel_path           (re-point an alias)
    disposition:<rel_path> -> DISPOSITION
    Unknown keys are audited as ignored, never silently applied.
    """
    audit = []
    for k, v in sorted((decisions or {}).items()):
        if k.startswith("current:"):
            fp = k.split(":", 1)[1]
            if fp in works and v in {m["rel_path"] for m in works[fp]["members"]}:
                old = works[fp]["current"]
                works[fp]["current"] = v
                if old and old in dispositions:
                    dispositions[old] = {**dispositions[old], "disposition": "PLACED_HISTORY",
                                         "reason": "demoted by Agent decision (current override)"}
                dispositions[v] = {**dispositions[v], "disposition": "PLACED_CURRENT",
                                   "reason": "promoted by Agent decision (current override)"}
                audit.append({"key": k, "applied": True, "effect": f"current {old} -> {v}"})
            else:
                audit.append({"key": k, "applied": False, "effect": "unknown work or member"})
        elif k.startswith("alias:"):
            a = k.split(":", 1)[1]
            alias_resolution[a] = {"status": "AGENT_FIXED", "target": v, "resolved_to": v,
                                   "note": "re-pointed by Agent decision"}
            audit.append({"key": k, "applied": True, "effect": f"alias {a} -> {v}"})
        elif k.startswith("disposition:"):
            rel = k.split(":", 1)[1]
            if rel in dispositions and isinstance(v, str) and v:
                dispositions[rel] = {**dispositions[rel], "disposition": v,
                                     "reason": "Agent decision override"}
                audit.append({"key": k, "applied": True, "effect": f"{rel} -> {v}"})
            else:
                audit.append({"key": k, "applied": False, "effect": "unknown record"})
        else:
            audit.append({"key": k, "applied": False, "effect": "unrecognised key form"})
    return audit


CONTRACT_FILLERS = [
    (("资料结果", "library_result", "result", "目录", "清单", "元数据", "版本关系", "知识结构"),
     lambda ctx: ctx["library_result"]),
    (("操作证据", "operation_evidence", "evidence", "哈希", "来源", "权限", "日志", "变更"),
     lambda ctx: ctx["operation_evidence"]),
    (("失败", "恢复", "failure", "recovery", "跳过", "冲突", "重复"),
     lambda ctx: ctx["failures_and_recovery"]),
    (("状态", "status"), lambda ctx: ctx["status"]),
    (("不确定", "uncertainty"), lambda ctx: ctx["uncertainty"]),
    (("来源", "sources"), lambda ctx: ctx["sources"]),
]


def fill_contract(result, contract, ctx):
    """Ensure every output_contract field exists and is non-empty."""
    fields = []
    if isinstance(contract, dict):
        fields = list(contract.keys())
    elif isinstance(contract, list):
        fields = [str(f.get("field") or f.get("name") or f) if isinstance(f, dict) else str(f)
                  for f in contract]
    missing = []
    for f in fields:
        if f in result and result[f] not in (None, "", [], {}):
            continue
        filled = False
        for needles, filler in CONTRACT_FILLERS:
            if any(n in f for n in needles):
                result[f] = filler(ctx)
                filled = True
                break
        if not filled:
            result[f] = {"note": "no case-specific data maps to this field; "
                                 "see library_result / operation_evidence / failures_and_recovery",
                         "status": ctx["status"]}
        if result[f] in (None, "", [], {}):
            missing.append(f)
    return fields, missing


def _existing_good_result(out_dir):
    """Return the previous result dict if out_dir already holds a real
    product set (named case, non-empty manifest), else None."""
    path = os.path.join(out_dir, "result.json")
    if not os.path.isfile(path):
        return None
    try:
        prev = _load_json(path)
    except (OSError, ValueError):
        return None
    manifest = (prev.get("library_result") or {}).get("manifest") or []
    if prev.get("case_id") not in (None, "", "unknown-case") and manifest:
        return prev
    return None


def run_pipeline(args, decisions=None):
    os.makedirs(args.work_dir, exist_ok=True)
    os.makedirs(args.out_dir, exist_ok=True)
    case = _load_json(args.case) if args.case and os.path.isfile(args.case) else {}
    ext = extract_case(case)
    case_id = ext["case_id"] or "unknown-case"
    task_text = ""
    task_path = os.path.join(args.input_dir, "task.md")
    if os.path.isfile(task_path):
        task_text = open(task_path, encoding="utf-8", errors="replace").read()
    notes = list(ext["notes"])
    if task_text:
        notes.append(task_text)

    scanned = scan_tree(args.input_dir) if os.path.isdir(args.input_dir) else []
    records = merge_records(scanned, ext["inventory_records"])
    # Guard: a misdirected --input-dir / --case (no library records at
    # all) must not silently overwrite a good product set with an empty
    # "complete" result. Refuse, keep the old bytes, say so.
    library_records = [r for r in records if not r.get("is_task_material")]
    if not library_records:
        prev = _existing_good_result(args.out_dir)
        if prev is not None:
            print(f"MISSING: guard_refused_overwrite=no valid library input "
                  f"(case={args.case} input_dir={args.input_dir} records=0); "
                  f"existing good result for case {prev.get('case_id')} preserved")
            print("SELF_CHECK: FAIL status=guard_refused_overwrite")
            return 1
    meta_by_rel = resolve_meta_keys(ext["meta_by_rel"], records)
    works, dispositions, edges, alias_resolution, orphans, graph_log = build_graph(
        records, meta_by_rel, notes, ext["aliases"])
    audit = apply_decisions(decisions or {}, works, dispositions, alias_resolution)

    manifest, collisions, place_log = place_files(records, dispositions, works, args.out_dir)
    index, docs = build_index(records, meta_by_rel, dispositions)
    answers = answer_questions(ext["questions"], records, works, dispositions,
                               edges, alias_resolution, index, docs)

    counts = defaultdict(int)
    for m in manifest:
        counts[m["disposition"].split(":")[0]] += 1
    placed = sum(1 for m in manifest if m["placed"])
    verified = sum(1 for m in manifest if m["verified"])
    virtual = sum(1 for m in manifest if m["vault_path"] and not m["placed"])
    holds = [m for m in manifest if m["disposition"].startswith("HOLD")]
    placement_failures = [m for m in manifest if m.get("placement_error")]
    missing_ref = orphans["referenced_but_missing"]
    unanswered = [a for a in answers if a["status"] == "NO_MATCH"]

    library_result = {
        "works": {k: {"current": w["current"], "chain_oldest_to_newest": w["chain_oldest_to_newest"],
                      "primary_family": w["primary_family"], "members": w["members"]}
                  for k, w in sorted(works.items())},
        "manifest": manifest,
        "version_edges": edges,
        "alias_resolution": alias_resolution,
        "search_answers": answers,
        "directory_tree": sorted({m["vault_path"] for m in manifest if m["vault_path"]}),
    }
    operation_evidence = {
        "hashes": {m["source"]: {"sha256": m["sha256"], "hash_source": m["hash_source"],
                                 "vault_path": m["vault_path"], "verified_after_copy": m["verified"]}
                   for m in manifest},
        "placement": {"placed_and_verified": verified, "placed_total": placed,
                      "virtual_placements": virtual,
                      "method": "copy-verify by SHA-256; never overwrite; collisions hash-suffixed"},
        "collisions": collisions,
        "operation_log": graph_log + place_log,
        "decision_audit": audit,
        "index_documents": len(docs),
    }
    failures_and_recovery = {
        "holds": holds,
        "placement_failures": placement_failures,
        "referenced_but_missing": missing_ref,
        "present_but_unrecorded": orphans["present_but_unrecorded"],
        "duplicates": [m for m in manifest if m["disposition"].startswith("DUPLICATE_OF")],
        "unanswered_questions": unanswered,
        "recovery": "manifest is the inverse map (vault_path -> source); "
                    "re-running --auto is idempotent; holds name their recovery in reason",
    }
    status = "complete" if not holds and not missing_ref and not placement_failures \
        else "complete_with_holds"
    if virtual and not placed:
        status = "complete_plan_only_no_real_bytes"
    uncertainty = [
        f"{m['source']}: {m['reason']}" for m in holds
    ] + [f"{m['source']}: placement failed ({m['placement_error']}); "
         f"re-run after fixing the destination" for m in placement_failures] + \
        [f"question concluded NO_MATCH: {a['question']}" for a in unanswered] + \
        [f"{o['rel_path']}: referenced but missing" for o in missing_ref]
    sources = {"case": args.case, "input_dir": args.input_dir,
               "records_scanned": len(scanned), "inventory_records": len(ext["inventory_records"]),
               "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat()}

    result = {
        "case_id": case_id,
        "status": status,
        "summary": f"{len(records)} records concluded across {len(works)} works; "
                   f"dispositions={dict(counts)}; placed_verified={verified}; "
                   f"questions answered={len(answers) - len(unanswered)}/{len(answers)}",
        "library_result": library_result,
        "operation_evidence": operation_evidence,
        "failures_and_recovery": failures_and_recovery,
        "sources": sources,
        "uncertainty": uncertainty or ["none: every record concluded from bytes or provided evidence"],
        "change_records": audit,
        "counts": dict(counts),
    }
    ctx = {"library_result": library_result, "operation_evidence": operation_evidence,
           "failures_and_recovery": failures_and_recovery, "status": status,
           "uncertainty": result["uncertainty"], "sources": sources}
    fields, missing = fill_contract(result, ext["contract"], ctx)
    result["output_contract_fields"] = fields

    # --- write product set ---------------------------------------------------
    def dump(name, obj):
        with open(os.path.join(args.out_dir, name), "w", encoding="utf-8") as fh:
            json.dump(obj, fh, ensure_ascii=False, indent=2)

    dump("result.json", result)
    dump("manifest.json", manifest)
    dump("work_graph.json", {"works": library_result["works"], "edges": edges})
    dump("alias_report.json", alias_resolution)
    dump("orphan_report.json", orphans)
    dump("search_answers.json", answers)
    dump("search_index.json", index)
    with open(os.path.join(args.out_dir, "operation_log.txt"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(graph_log + place_log) + "\n")

    review_lines = ["# Review — concluded dispositions needing a human eye", ""]
    review_lines += [f"- HOLD `{m['source']}` — {m['reason']}" for m in holds] or ["- (no holds)"]
    review_lines += ["", "## Aliases not OK"]
    review_lines += [f"- `{a}` {v['status']}: {v['note']} (resolved_to={v['resolved_to']})"
                     for a, v in alias_resolution.items() if v["status"] != "OK"] or ["- (all aliases OK)"]
    review_lines += ["", "## Unanswered questions (concluded NO_MATCH)"]
    review_lines += [f"- {a['question']} — {a['evidence']}" for a in unanswered] or ["- (none)"]
    review_lines += ["", "To change any conclusion, edit decisions_flat.json in the work dir "
                     "(keys: current:<fingerprint>, alias:<alias>, disposition:<rel_path>), "
                     "then run the build command. Do not edit output JSON directly."]
    with open(os.path.join(args.work_dir, "review.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(review_lines) + "\n")
    flat_path = os.path.join(args.work_dir, "decisions_flat.json")
    if not os.path.exists(flat_path):
        with open(flat_path, "w", encoding="utf-8") as fh:
            json.dump({}, fh, ensure_ascii=False, indent=2)

    # --- self-check ----------------------------------------------------------
    problems = []
    if len(manifest) != len(records):
        problems.append("manifest/record count mismatch")
    seen = [m["source"] for m in manifest]
    if sorted(seen) != sorted(r["rel_path"] for r in records):
        problems.append("not every record accounted exactly once")
    targets = [m["vault_path"].lower() for m in manifest if m["vault_path"]]
    if len(targets) != len(set(targets)):
        problems.append("vault paths not unique (case-insensitive)")
    for m in manifest:
        if m["placed"] and m["verified"] is not True:
            problems.append(f"placed but unverified: {m['source']}")
        if m.get("placement_error"):
            problems.append(f"placement failed: {m['source']} ({m['placement_error']})")
    if missing:
        problems.append(f"contract fields unfilled: {missing}")
    if result.get("case_id") in (None, ""):
        problems.append("case_id missing")
    ok = not problems
    flagged = [m["source"] for m in holds] + [o["rel_path"] for o in missing_ref] + \
        [m["source"] for m in placement_failures]
    print(f"MISSING: flagged_records={flagged} unfilled_contract_fields={missing} "
          f"unanswered_questions={[a['question'] for a in unanswered]}")
    print(f"SELF_CHECK: {'PASS' if ok else 'FAIL'} status={status} "
          f"records={len(records)} works={len(works)} counts={dict(counts)} "
          f"placed_verified={verified} virtual={virtual} problems={problems}")
    # result.json is written: exit 0 even when the self-check names
    # problems (they are printed above and in MISSING:). Only `verify`
    # FAIL and the overwrite guard exit non-zero.
    return 0


def write_partial(args, exc):
    """Failure fallback: a contract-shaped partial product set, always
    (unless the input itself is invalid and a good product set already
    exists — then the guard preserves it instead)."""
    try:
        os.makedirs(args.out_dir, exist_ok=True)
        case = {}
        if args.case and os.path.isfile(args.case):
            case = _load_json(args.case)
        ext = extract_case(case)
        if not ext["case_id"] and _existing_good_result(args.out_dir) is not None:
            print(f"MISSING: guard_refused_overwrite=pipeline failure {exc!r} with "
                  f"invalid case input; existing good result preserved")
            print("SELF_CHECK: FAIL status=guard_refused_overwrite")
            return
        result = {
            "case_id": ext["case_id"] or "unknown-case",
            "status": "partial_failure",
            "summary": f"pipeline failed: {exc!r}; partial product set written",
            "library_result": {"works": {}, "manifest": [], "version_edges": [],
                               "alias_resolution": {}, "search_answers": [], "directory_tree": []},
            "operation_evidence": {"hashes": {}, "operation_log": [f"failure: {exc!r}"]},
            "failures_and_recovery": {"holds": [], "referenced_but_missing": [],
                                      "recovery": "re-run --auto after fixing the named failure"},
            "sources": {"case": args.case, "input_dir": args.input_dir},
            "uncertainty": [f"pipeline failure: {exc!r}"],
            "change_records": [],
        }
        ctx = {"library_result": result["library_result"],
               "operation_evidence": result["operation_evidence"],
               "failures_and_recovery": result["failures_and_recovery"],
               "status": "partial_failure", "uncertainty": result["uncertainty"],
               "sources": result["sources"]}
        fill_contract(result, ext["contract"], ctx)
        with open(os.path.join(args.out_dir, "result.json"), "w", encoding="utf-8") as fh:
            json.dump(result, fh, ensure_ascii=False, indent=2)
        print(f"MISSING: pipeline_failure={exc!r} partial result.json written")
        print("SELF_CHECK: FAIL status=partial_failure")
    except Exception as exc2:  # last resort: still say so on stdout
        print(f"MISSING: partial fallback also failed: {exc2!r}")
        print("SELF_CHECK: FAIL status=partial_failure_fallback_failed")


CONCLUDED_PREFIXES = ("PLACED_CURRENT", "PLACED_HISTORY", "PLACED_ASSET",
                      "DUPLICATE_OF:", "HOLD_UNREADABLE", "MISSING_REFERENCED",
                      "TASK_MATERIAL")


def verify(result_path):
    """Independently re-check the written artifacts: contract fields,
    placed-file hashes, AND result<->artifact cross-checks (counts and
    placement numbers recomputed from the manifest, sibling JSON files
    compared against the embedded copies, work current pointers checked
    against manifest dispositions, edges/answers checked against the
    record set). Tampering with a number or a conclusion in result.json
    must FAIL here."""
    result = _load_json(result_path)
    out_dir = os.path.dirname(os.path.abspath(result_path))
    problems = []
    if not result.get("case_id"):
        problems.append("case_id missing")
    for f in result.get("output_contract_fields") or []:
        if result.get(f) in (None, "", [], {}):
            problems.append(f"contract field empty: {f}")
    lib = result.get("library_result", {}) or {}
    manifest = lib.get("manifest", []) or []
    targets = [m["vault_path"].lower() for m in manifest if m.get("vault_path")]
    if len(targets) != len(set(targets)):
        problems.append("vault paths not unique")
    sources = [m.get("source") for m in manifest]
    if len(sources) != len(set(sources)):
        problems.append("manifest sources not unique")
    source_set = set(sources)
    for m in manifest:
        if m.get("placed"):
            dest = os.path.join(out_dir, "library", m["vault_path"])
            if not os.path.isfile(dest):
                problems.append(f"placed file absent: {m['vault_path']}")
            elif m.get("sha256") and sha256_file(dest) != m["sha256"]:
                problems.append(f"hash mismatch after placement: {m['vault_path']}")
        disp = m.get("disposition") or ""
        if not disp:
            problems.append(f"record without concluded disposition: {m.get('source')}")
        elif not disp.startswith(CONCLUDED_PREFIXES):
            problems.append(f"record with unconcluded disposition {disp!r}: {m.get('source')}")
        if m.get("placement_error"):
            problems.append(f"placement failed: {m.get('source')} ({m['placement_error']})")
    # --- recompute headline numbers from the manifest ------------------
    recomputed_counts = defaultdict(int)
    for m in manifest:
        recomputed_counts[(m.get("disposition") or "").split(":")[0]] += 1
    if result.get("counts") is not None and dict(recomputed_counts) != result["counts"]:
        problems.append(f"counts drift: result={result['counts']} recomputed={dict(recomputed_counts)}")
    placement = (result.get("operation_evidence", {}) or {}).get("placement", {}) or {}
    recomputed_placement = {
        "placed_and_verified": sum(1 for m in manifest if m.get("verified")),
        "placed_total": sum(1 for m in manifest if m.get("placed")),
        "virtual_placements": sum(1 for m in manifest if m.get("vault_path") and not m.get("placed")),
    }
    for k, v in recomputed_placement.items():
        if placement.get(k) is not None and placement[k] != v:
            problems.append(f"placement.{k} drift: result={placement[k]} recomputed={v}")
    hashes = (result.get("operation_evidence", {}) or {}).get("hashes", {}) or {}
    for m in manifest:
        h = hashes.get(m.get("source"))
        if h is not None and h.get("sha256") != m.get("sha256"):
            problems.append(f"hash table drift for {m.get('source')}")
    if lib.get("directory_tree") is not None:
        expected_tree = sorted({m["vault_path"] for m in manifest if m.get("vault_path")})
        if lib["directory_tree"] != expected_tree:
            problems.append("directory_tree drift vs manifest vault paths")
    # --- sibling artifacts must match the embedded copies --------------
    for fname, embedded in (("manifest.json", manifest),
                            ("search_answers.json", lib.get("search_answers"))):
        sib = os.path.join(out_dir, fname)
        if not os.path.isfile(sib):
            problems.append(f"sibling artifact missing: {fname}")
        else:
            try:
                if _load_json(sib) != embedded:
                    problems.append(f"{fname} drift vs result.json embedded copy")
            except (OSError, ValueError) as exc:
                problems.append(f"{fname} unreadable: {exc}")
    wg_path = os.path.join(out_dir, "work_graph.json")
    if os.path.isfile(wg_path):
        try:
            wg = _load_json(wg_path)
            if wg.get("works") != lib.get("works") or wg.get("edges") != lib.get("version_edges"):
                problems.append("work_graph.json drift vs result.json embedded copy")
        except (OSError, ValueError) as exc:
            problems.append(f"work_graph.json unreadable: {exc}")
    else:
        problems.append("sibling artifact missing: work_graph.json")
    # --- work current pointers vs manifest dispositions -----------------
    disp_by_source = {m.get("source"): m.get("disposition") for m in manifest}
    for key, work in (lib.get("works", {}) or {}).items():
        member_rels = [mem.get("rel_path") for mem in work.get("members", [])]
        currents = [r for r in member_rels if disp_by_source.get(r) == "PLACED_CURRENT"]
        if len(currents) > 1:
            problems.append(f"work {key} has {len(currents)} PLACED_CURRENT members")
        cur = work.get("current")
        if currents and cur != currents[0]:
            problems.append(f"work {key} current drift: works.current={cur} "
                            f"manifest PLACED_CURRENT={currents[0]}")
        if cur is not None and cur not in member_rels:
            problems.append(f"work {key} current {cur} is not a member")
        chain = work.get("chain_oldest_to_newest") or []
        if len(chain) != len(set(chain)):
            problems.append(f"work {key} version chain has duplicates")
        for rel in chain:
            if rel not in member_rels:
                problems.append(f"work {key} chain member {rel} not in members")
    # --- edges and answers must reference real records ------------------
    for e in lib.get("version_edges", []) or []:
        for side in ("from", "to"):
            if e.get(side) is not None and e[side] not in source_set:
                problems.append(f"edge {side} references unknown record: {e[side]}")
    for a in lib.get("search_answers", []) or []:
        if a.get("status") not in ("ANSWERED", "NO_MATCH", "RESOLVED_VIA_CURRENT"):
            problems.append(f"question without concluded status: {a.get('question')}")
        if a.get("status") in ("ANSWERED", "RESOLVED_VIA_CURRENT") and a.get("answer") not in source_set:
            problems.append(f"answer references unknown record: {a.get('answer')}")
    print(f"VERIFY: {'PASS' if not problems else 'FAIL'} problems={problems}")
    return 0 if not problems else 1


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("command", nargs="?", default="auto", choices=["auto", "build", "verify"])
    ap.add_argument("--auto", action="store_true")
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--input-dir", default="/input")
    ap.add_argument("--work-dir", default="/app/work")
    ap.add_argument("--out-dir", default="/app/output")
    ap.add_argument("result_path", nargs="?")
    args = ap.parse_args(argv)
    if args.command == "verify":
        return verify(args.result_path or os.path.join(args.out_dir, "result.json"))
    decisions = {}
    if args.command == "build":
        flat = os.path.join(args.work_dir, "decisions_flat.json")
        if os.path.isfile(flat):
            decisions = _load_json(flat)
    try:
        return run_pipeline(args, decisions)
    except Exception as exc:
        write_partial(args, exc)
        # A partial result.json was written (or the guard preserved the
        # good one and said so): exit 0; only verify FAIL is non-zero.
        return 0


if __name__ == "__main__":
    sys.exit(main())
