#!/usr/bin/env python3
"""Literature tracking as an event ledger — zhouxi build.

Main path (one absolute-path command, no placeholders):
  python3 /skills/weekly-skill/watch_ledger.py --auto --input-dir /input --work-dir /app/work --out-dir /app/output
Agent then edits ONE flat file /app/work/review_flat.json and runs:
  python3 /skills/weekly-skill/watch_ledger.py build --input-dir /input --work-dir /app/work --out-dir /app/output
  python3 /skills/weekly-skill/watch_ledger.py verify /app/output/result.json

The script does the core work itself: input discovery, baseline /
window split, fingerprint dedup, three-clock event adjudication,
TF-IDF novelty + coupling proximity scoring, token-bucket alert
allocation, watermark decision, contract filling and self-check.
Every window record leaves with exactly one concluded ledger
event — there is no undecided bucket.
"""
import argparse, csv, hashlib, io, json, os, re, sys, traceback
from collections import Counter
from datetime import timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ledger import (fingerprint, match_kind, version_level, three_clocks,
                    parse_instant, year_with_provenance, encoding_damaged,
                    fold, tokens, norm_doi)
from novelty import (tfidf_vectors, centroid, cosine, doc_tokens,
                     concept_relevance, coupling_proximity, priority_score,
                     allocate_alerts)

# ---------------- input discovery ----------------

def read_text(path):
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        return f.read()


def load_json_any(path):
    return json.loads(read_text(path))


def iter_input_files(input_dir):
    out = []
    for root, dirs, files in os.walk(input_dir):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for fn in sorted(files):
            out.append(os.path.join(root, fn))
    return out


def normalize_record(r, idx, source_file):
    if not isinstance(r, dict):
        return None
    rec = dict(r)
    rec["_source_file"] = source_file
    rec["_idx"] = idx
    rid = rec.get("id") or rec.get("record_id") or rec.get("pmid") or rec.get("uid")
    rec["id"] = str(rid) if rid is not None else f"R{idx + 1}"
    # Chinese header aliases
    alias = {"标题": "title", "作者": "authors", "年份": "year", "摘要": "abstract",
             "期刊": "journal", "发表日期": "published_date", "入库日期": "indexed_date",
             "收录日期": "indexed_date", "来源": "source", "类型": "type",
             "参考文献": "references"}
    for zh, en in alias.items():
        if en not in rec and zh in rec:
            rec[en] = rec[zh]
    if isinstance(rec.get("authors"), str):
        rec["authors"] = [a.strip() for a in re.split(r"[;；,，]", rec["authors"]) if a.strip()]
    return rec


def extract_records_from_obj(obj, source_file):
    """Returns list of records found in a parsed JSON object."""
    recs = []
    if isinstance(obj, list):
        for i, r in enumerate(obj):
            nr = normalize_record(r, i, source_file)
            if nr:
                recs.append(nr)
    elif isinstance(obj, dict):
        for key in ("records", "results", "items", "papers", "文献", "候选集", "window_records", "update", "baseline", "snapshot"):
            v = obj.get(key)
            if isinstance(v, list):
                for i, r in enumerate(v):
                    nr = normalize_record(r, i, source_file)
                    if nr:
                        nr["_collection"] = key
                        recs.append(nr)
        if obj.get("title") and not recs:
            nr = normalize_record(obj, 0, source_file)
            if nr:
                recs.append(nr)
    return recs


def extract_records_from_table(text, source_file):
    delim = "\t" if "\t" in text.splitlines()[0] else ","
    reader = csv.DictReader(io.StringIO(text), delimiter=delim)
    recs = []
    for i, row in enumerate(reader):
        nr = normalize_record(dict(row), i, source_file)
        if nr:
            recs.append(nr)
    return recs


def discover(input_dir):
    case = {}
    task_text = ""
    records = []
    files = iter_input_files(input_dir)
    for p in files:
        name = os.path.basename(p)
        low = name.lower()
        try:
            if low == "case.json":
                case = load_json_any(p)
                records.extend(extract_records_from_obj(case, name))
            elif low.endswith(".json"):
                obj = load_json_any(p)
                records.extend(extract_records_from_obj(obj, name))
            elif low.endswith(".jsonl"):
                for i, line in enumerate(read_text(p).splitlines()):
                    line = line.strip()
                    if line:
                        nr = normalize_record(json.loads(line), i, name)
                        if nr:
                            records.append(nr)
            elif low.endswith((".csv", ".tsv")):
                records.extend(extract_records_from_table(read_text(p), name))
            elif low.endswith((".md", ".txt")):
                task_text += "\n" + read_text(p)
        except Exception as e:
            records.append({"id": f"UNPARSED-{name}", "title": "", "_parse_error": str(e),
                            "_source_file": name, "_idx": 0})
    # de-dup exact same record objects re-read from case.json copies
    seen = set()
    uniq = []
    for r in records:
        key = (r.get("id"), fold(r.get("title", ""))[:80], r.get("_collection", ""))
        if key in seen and r.get("_source_file") == "case.json":
            continue
        seen.add(key)
        uniq.append(r)
    return case, task_text, uniq, [os.path.basename(p) for p in files]


# ---------------- watch drafting ----------------

STOP_Q = set("""the a an of for and or in on to with new latest recent literature papers
paper research tracking track discovery update updates study studies""".split())


def draft_concepts(case, task_text):
    q = (case.get("tracking_question") or case.get("question") or case.get("topic")
         or case.get("research_question") or case.get("主题") or "")
    concepts = []
    raw = case.get("concepts") or case.get("facets") or case.get("keywords")
    if isinstance(raw, list):
        for i, c in enumerate(raw):
            if isinstance(c, dict):
                terms = c.get("terms") or c.get("keywords") or [c.get("name", "")]
                concepts.append({"name": c.get("name", f"concept_{i}"),
                                 "terms": [str(t) for t in terms if t],
                                 "required": bool(c.get("required", i == 0))})
            elif isinstance(c, str):
                concepts.append({"name": c, "terms": [c], "required": i == 0})
    if not concepts:
        qtoks = [t for t in tokens(q) if t not in STOP_Q and len(t) > 2]
        # group adjacent tokens into phrase concepts of <=3 terms
        seen = []
        for t in qtoks:
            if t not in seen:
                seen.append(t)
        for i, t in enumerate(seen[:6]):
            concepts.append({"name": t, "terms": [t], "required": i < 2})
    if not concepts:
        concepts = [{"name": "topic", "terms": [], "required": True}]
    return q, concepts


def draft_watch(case, task_text):
    q, concepts = draft_concepts(case, task_text)
    tz = case.get("timezone_offset_hours", 8)
    ws = case.get("window_start") or case.get("watermark") or case.get("since")
    we = case.get("window_end") or case.get("until")
    # transcribe window bounds from task text when not structured
    if not ws or not we:
        m = re.search(r"(\d{4}-\d{2}-\d{2})\s*(?:to|至|—|–|-)\s*(\d{4}-\d{2}-\d{2})", task_text)
        if m:
            ws = ws or m.group(1); we = we or m.group(2)
    sources = case.get("sources") or []
    if isinstance(sources, str):
        sources = [sources]
    succeeded = case.get("sources_succeeded")
    watch = {
        "tracking_question": q,
        "concepts": concepts,
        "window_start": ws, "window_end": we,
        "timezone_offset_hours": tz,
        "sources_declared": [str(s) for s in sources],
        "sources_succeeded": [str(s) for s in succeeded] if isinstance(succeeded, list) else None,
        "bucket_tokens": int(case.get("bucket_tokens", 5)),
        "digest_floor": float(case.get("digest_floor", 0.25)),
        "backfill_lag_days": int(case.get("backfill_lag_days", 14)),
        "dedup": {"title_shingle_jaccard_min": 0.8, "author_block": True, "year_tolerance": 1},
        "cadence": case.get("cadence", "per window as provided"),
    }
    return watch


def apply_watch_override(watch, override):
    audit = []
    if not isinstance(override, dict):
        return watch, audit
    allowed = {"bucket_tokens", "digest_floor", "backfill_lag_days",
               "window_start", "window_end", "timezone_offset_hours", "cadence"}
    for k, v in override.items():
        if k in allowed:
            audit.append({"field": k, "replaced": watch.get(k), "new": v})
            watch[k] = v
        elif k == "concepts":
            audit.append({"field": "concepts", "replaced": watch.get("concepts"), "new": v})
            watch["concepts"] = v
        elif k == "concept_terms_add" and isinstance(v, dict):
            for c in watch["concepts"]:
                if c["name"] in v:
                    audit.append({"field": f"concept_terms_add:{c['name']}",
                                  "replaced": list(c["terms"]), "new": list(c["terms"]) + list(v[c["name"]])})
                    c["terms"] = list(c["terms"]) + [str(t) for t in v[c["name"]]]
        else:
            audit.append({"field": k, "replaced": None, "new": v, "ignored": True})
    return watch, audit


# ---------------- baseline / window split ----------------

def split_records(records, watch):
    tz = watch["timezone_offset_hours"]
    win_start = parse_instant(watch["window_start"], tz)
    win_end = parse_instant(watch["window_end"], tz)
    baseline, window, unprocessable = [], [], []
    for r in records:
        if r.get("_parse_error") or not (r.get("title") or "").strip():
            unprocessable.append({"id": r.get("id"), "reason": r.get("_parse_error") or "missing title",
                                  "source_file": r.get("_source_file")})
            continue
        coll = fold(r.get("_collection") or "")
        flag = fold(r.get("snapshot") or r.get("set") or r.get("partition") or "")
        fname = fold(r.get("_source_file") or "")
        is_base = (coll in ("baseline", "snapshot") or flag in ("baseline", "snapshot", "seed", "prior")
                   or "baseline" in fname or "snapshot" in fname or "seed" in fname)
        is_win = (coll in ("window_records", "update") or flag in ("window", "update", "new")
                  or "update" in fname or "window" in fname)
        if is_base and not is_win:
            baseline.append(r)
        elif is_win:
            window.append(r)
        else:
            idx = parse_instant(r.get("indexed_date") or r.get("created_date"), tz)
            if idx is not None and win_start is not None:
                (window if idx > win_start else baseline).append(r)
            elif win_start is None:
                # no window known: everything is window batch, baseline empty
                window.append(r)
            else:
                window.append(r)
    return baseline, window, unprocessable, win_start, win_end


# ---------------- ledger run ----------------

def run_ledger(baseline, window, watch, win_start, win_end):
    tz = watch["timezone_offset_hours"]
    watermark = win_start
    base_fps = [(r, fingerprint(r)) for r in baseline]
    # novelty vectors
    base_docs = [doc_tokens(r) for r in baseline]
    win_docs = [doc_tokens(r) for r in window]
    vecs, _idf = tfidf_vectors(base_docs + win_docs)
    base_cent = centroid(vecs[:len(baseline)]) if baseline else {}
    win_vecs = vecs[len(baseline):]
    seeds = baseline

    events = []
    window_canonical = []  # (rec, fp) accepted as canonical so far
    for wi, rec in enumerate(window):
        fp = fingerprint(rec)
        clocks = three_clocks(rec, watermark, win_start, win_end, tz)
        level, level_name = version_level(rec)
        y, yprov = year_with_provenance(rec, tz)
        damaged = [f for f in ("title", "abstract") if encoding_damaged(rec.get(f))]
        rel, rel_detail, neg_req = concept_relevance(rec, watch["concepts"])
        novelty = round(1.0 - cosine(win_vecs[wi], base_cent), 4) if baseline else 0.5
        prox, prox_basis = coupling_proximity(rec, seeds)
        prio = priority_score(rel, novelty, prox)

        # match against baseline
        base_match, base_kind, base_score = None, "none", 0.0
        for br, bfp in base_fps:
            kind, score = match_kind(fp, bfp)
            if kind != "none" and score >= base_score:
                base_match, base_kind, base_score = br, kind, score
        # retraction notices often prefix the target title: containment match
        if level_name == "retraction" and base_match is None:
            for br, bfp in base_fps:
                if bfp["shingles"] and bfp["shingles"] <= fp["shingles"]:
                    base_match, base_kind, base_score = br, "title_containment", 0.9
                    break
        # match against earlier window canonicals (duplicate arrival)
        dup_of, dup_kind = None, "none"
        for cr, cfp in window_canonical:
            kind, score = match_kind(fp, cfp)
            if kind != "none":
                dup_of, dup_kind = cr, kind
                break

        pub_dt = parse_instant(rec.get("published_date") or rec.get("publication_date"), tz)
        idx_dt = parse_instant(rec.get("indexed_date") or rec.get("created_date"), tz)

        # ---- event adjudication (every record concluded) ----
        chain = []
        if dup_of is not None and base_match is None:
            etype = "duplicate_arrival"
            basis = f"same ledger item as window record {dup_of['id']} via {dup_kind}; absorbed, not double-counted"
        elif level_name == "retraction":
            etype = "retraction_event"
            target = base_match["id"] if base_match else (dup_of["id"] if dup_of else "unmatched target")
            basis = f"retraction notice touching {target} via {base_kind if base_match else dup_kind}"
            if base_match:
                chain = [{"id": base_match["id"], "level": "retracted_target"}]
        elif clocks["indexed_in_window"] is False:
            etype = "outside_window"
            basis = f"indexed {clocks['indexed']} outside (window_start, window_end]; listed for audit"
        elif base_match is not None:
            blevel, bname = version_level(base_match)
            if level > blevel:
                etype = "version_promotion" if (bname == "preprint" and level_name == "published") else "version_revision"
                basis = f"{level_name} version of baseline {base_match['id']} ({bname}) via {base_kind}; one chain, not a new discovery"
                chain = [{"id": base_match["id"], "level": bname}, {"id": rec["id"], "level": level_name}]
            elif level == blevel and fp.get("arxiv_version") and fp.get("arxiv_version") != fingerprint(base_match).get("arxiv_version"):
                etype = "version_revision"
                basis = f"new arXiv version {fp.get('arxiv_version')} of baseline {base_match['id']} via arxiv"
                chain = [{"id": base_match["id"], "level": bname}, {"id": rec["id"], "level": level_name}]
            else:
                etype = "already_ledgered"
                basis = f"matches baseline {base_match['id']} via {base_kind} at same version level; suppressed"
        elif dup_of is not None:
            etype = "duplicate_arrival"
            basis = f"same ledger item as window record {dup_of['id']} via {dup_kind}; absorbed"
        else:
            if pub_dt is not None and watermark is not None and pub_dt <= watermark:
                etype = "backfill_arrival"
                basis = (f"published {clocks['published']} at/before watermark but indexed inside window; "
                         f"index lag {clocks['index_lag_days']}d — database backfill, recovered not dropped")
            elif clocks["date_missing"]:
                etype = "first_seen_new"
                basis = "no baseline match; indexed date missing — concluded as new with date_missing flag, grade provisional"
            else:
                etype = "first_seen_new"
                basis = "no baseline match by DOI/arXiv/title-shingle; indexed inside window"

        if etype != "duplicate_arrival":
            window_canonical.append((rec, fp))

        ev = {
            "record_id": rec["id"],
            "title": rec.get("title", ""),
            "authors": rec.get("authors") or [],
            "year": y, "year_provenance": yprov,
            "doi": norm_doi(rec.get("doi")), "arxiv_id": rec.get("arxiv_id"),
            "venue": rec.get("journal") or rec.get("venue"),
            "source": rec.get("source"), "source_file": rec.get("_source_file"),
            "event_type": etype, "basis": basis,
            "match": {"kind": base_kind if base_match else dup_kind,
                      "baseline_id": base_match["id"] if base_match else None,
                      "duplicate_of": dup_of["id"] if dup_of else None,
                      "score": base_score},
            "version_chain": chain,
            "clocks": clocks,
            "relevance": rel, "relevance_detail": rel_detail,
            "negated_required_concept": neg_req,
            "novelty": novelty, "proximity": prox, "proximity_basis": prox_basis,
            "priority": prio,
            "encoding_damaged_fields": damaged,
            "abstract_missing": not bool((rec.get("abstract") or "").strip()),
            "alert_key": None, "alert_decision": None, "alert_reason": None,
        }
        events.append(ev)

    decisions, bucket_log = allocate_alerts(events, watch["bucket_tokens"], watch["digest_floor"])
    win_end_s = watch["window_end"] or "open"
    for ev in events:
        dec, reason = decisions[ev["record_id"]]
        ev["alert_decision"] = dec
        ev["alert_reason"] = reason
        key_src = ev["doi"] or ev["arxiv_id"] or ev["record_id"]
        ev["alert_key"] = hashlib.sha256(f"{key_src}|{ev['event_type']}|{win_end_s}".encode()).hexdigest()[:16]

    counts = Counter(e["event_type"] for e in events)
    alert_counts = Counter(e["alert_decision"] for e in events)
    return events, dict(counts), dict(alert_counts), bucket_log


def watermark_decision(watch, window):
    declared = watch["sources_declared"]
    succeeded = watch["sources_succeeded"]
    present = sorted({str(r.get("source")) for r in window if r.get("source")})
    if succeeded is None:
        succeeded = present
        basis_src = "inferred from window records (case did not declare per-source status)"
    else:
        basis_src = "declared in case"
    failed = [s for s in declared if s not in succeeded]
    if not declared:
        advance = True
        basis = "no declared source list; window treated as fully covered as provided"
    elif failed:
        advance = False
        basis = f"sources failed: {', '.join(failed)} — watermark holds, interval stays open for re-cover"
    else:
        advance = True
        basis = "all declared sources succeeded; watermark advances to window end"
    return {"advance": advance,
            "watermark_before": watch["window_start"],
            "watermark_after": watch["window_end"] if advance else watch["window_start"],
            "sources_declared": declared, "sources_succeeded": succeeded,
            "sources_present_in_window": present, "sources_failed": failed,
            "basis": basis, "basis_source": basis_src}


# ---------------- contract filling ----------------

ALIASES = {
    "检索结果": "new_items", "候选文献": "new_items", "候选集": "new_items",
    "新增清单": "new_items", "新增文献": "new_items", "排序结果": "novelty_ranking",
    "筛选结果": "ledger_events", "证据记录": "evidence_record", "追踪依据": "evidence_record",
    "状态说明": "status_detail", "状态": "status", "运行状态": "status",
    "不确定性": "uncertainties", "遗漏说明": "omissions", "提醒计划": "alert_plan",
    "提醒": "alert_plan", "订阅配置": "watch_spec", "水位": "watermark",
    "窗口": "window", "版本更新": "version_updates", "撤稿": "retractions",
    "计数": "counts", "流程计数": "counts", "来源": "sources_status",
    "search_results": "new_items", "candidates": "new_items", "results": "new_items",
    "evidence": "evidence_record", "alerts": "alert_plan", "ranking": "novelty_ranking",
    "watch": "watch_spec", "subscription": "watch_spec",
}


def contract_fields(case):
    oc = case.get("output_contract") or case.get("output_fields") or []
    fields = []
    if isinstance(oc, dict):
        fields = list(oc.keys())
    elif isinstance(oc, list):
        for f in oc:
            if isinstance(f, dict):
                fields.append(f.get("field") or f.get("name") or "")
            elif isinstance(f, str):
                fields.append(f)
    return [f for f in fields if f]


def build_result(case, watch, baseline, window, unprocessable, events, counts,
                 alert_counts, bucket_log, wm, flips, watch_audit, input_files):
    case_id = case.get("case_id") or case.get("id") or "unknown-case"
    new_items = [e for e in events if e["event_type"] in ("first_seen_new", "backfill_arrival")
                 and e["alert_decision"] != "suppress"]
    ranking = sorted(new_items, key=lambda e: (-e["priority"], e["record_id"]))
    ranking = [{"rank": i + 1, "record_id": e["record_id"], "title": e["title"],
                "priority": e["priority"], "relevance": e["relevance"],
                "novelty": e["novelty"], "proximity": e["proximity"],
                "event_type": e["event_type"]} for i, e in enumerate(ranking)]
    alert_plan = {
        "immediate": [{"record_id": e["record_id"], "alert_key": e["alert_key"], "reason": e["alert_reason"]}
                      for e in events if e["alert_decision"] == "immediate"],
        "digest": [{"record_id": e["record_id"], "alert_key": e["alert_key"], "reason": e["alert_reason"]}
                   for e in events if e["alert_decision"] in ("digest", "digest_low")],
        "suppressed": [{"record_id": e["record_id"], "reason": e["alert_reason"]}
                       for e in events if e["alert_decision"] == "suppress"],
        "bucket_log": bucket_log,
    }
    uncertainties = []
    for e in events:
        if e["clocks"]["date_missing"]:
            uncertainties.append(f"{e['record_id']}: indexed date missing — event concluded as {e['event_type']} provisionally, never dated by invention")
        if e["encoding_damaged_fields"]:
            uncertainties.append(f"{e['record_id']}: encoding damage in {e['encoding_damaged_fields']} (mojibake/replacement chars) — text evidence degraded")
        if e["abstract_missing"] and e["event_type"] in ("first_seen_new", "backfill_arrival"):
            uncertainties.append(f"{e['record_id']}: abstract missing — relevance from title only, provisional")
        if e["year_provenance"] == "missing":
            uncertainties.append(f"{e['record_id']}: year missing and not inferred")
    omissions = []
    if wm["sources_failed"]:
        omissions.append(f"sources failed ({', '.join(wm['sources_failed'])}): their interval is NOT covered; watermark held for re-cover")
    if unprocessable:
        omissions.append(f"{len(unprocessable)} record(s) unprocessable (missing title/parse error), listed in unprocessable_records")
    if not baseline:
        omissions.append("no baseline snapshot provided: novelty is relative to an empty baseline and every in-window record is first-seen by construction")
    if not watch["window_start"] or not watch["window_end"]:
        omissions.append("window bounds not fully stated in inputs: out-of-window adjudication limited to stated bounds")

    canonical = {
        "case_id": case_id,
        "tracking_question": watch["tracking_question"],
        "window": {"start_exclusive": watch["window_start"], "end_inclusive": watch["window_end"],
                   "timezone_offset_hours": watch["timezone_offset_hours"]},
        "watermark": wm,
        "baseline": {"count": len(baseline),
                     "ids": [r["id"] for r in baseline]},
        "ledger_events": events,
        "new_items": new_items,
        "novelty_ranking": ranking,
        "version_updates": [e for e in events if e["event_type"] in ("version_promotion", "version_revision")],
        "retractions": [e for e in events if e["event_type"] == "retraction_event"],
        "backfills": [e for e in events if e["event_type"] == "backfill_arrival"],
        "suppressed": [e for e in events if e["alert_decision"] == "suppress"],
        "alert_plan": alert_plan,
        "counts": {"baseline_records": len(baseline), "window_records": len(window),
                   "unprocessable": len(unprocessable), "events_by_type": counts,
                   "alerts_by_decision": alert_counts,
                   "reconciles": sum(counts.values()) == len(window)},
        "unprocessable_records": unprocessable,
        "sources_status": {"declared": wm["sources_declared"], "succeeded": wm["sources_succeeded"],
                           "failed": wm["sources_failed"], "present_in_window": wm["sources_present_in_window"]},
        "watch_spec": watch,
        "watch_override_audit": watch_audit,
        "adjudications": flips,
        "evidence_record": {
            "method": "event ledger over three clocks (published/indexed/snapshot); fingerprint dedup (canonical DOI, arXiv, title 2-shingle Jaccard>=0.8 in author-year blocks); relevance by concept polarity; novelty by TF-IDF distance to baseline centroid; proximity by bibliographic coupling/author/venue; alerts by token bucket with retraction bypass",
            "input_files": input_files,
            "replay": "same baseline + window + watch -> identical events and alert keys (alert_key = sha256(id|event_type|window_end)[:16])",
        },
        "uncertainties": uncertainties,
        "omissions": omissions,
        "status_detail": (f"{len(window)} window records -> {len(events)} ledger events; "
                          f"new={len(new_items)} version_updates={len([e for e in events if e['event_type'] in ('version_promotion','version_revision')])} "
                          f"retractions={len([e for e in events if e['event_type']=='retraction_event'])} "
                          f"backfills={len([e for e in events if e['event_type']=='backfill_arrival'])}; "
                          f"watermark {'advanced to ' + str(wm['watermark_after']) if wm['advance'] else 'held at ' + str(wm['watermark_after'])}; "
                          f"alerts are literature events, not scientific conclusions"),
    }
    # status
    fields = contract_fields(case)
    result = dict(canonical)
    unfilled = []
    for f in fields:
        if f in result:
            continue
        target = ALIASES.get(f) or ALIASES.get(fold(f))
        if target and target in canonical:
            result[f] = canonical[target]
        else:
            result[f] = None
            unfilled.append(f)
    status = "completed"
    if unfilled or unprocessable or wm["sources_failed"] or not canonical["counts"]["reconciles"]:
        status = "partial"
    result["status"] = status
    result["status_detail"] = f"{status}: " + canonical["status_detail"] + f"; unfilled_contract_fields={unfilled}"
    if "状态说明" in result and result["状态说明"] is not None:
        result["状态说明"] = result["status_detail"]
    result["unfilled_contract_fields"] = unfilled
    if unfilled:
        result["unfilled_reasons"] = {f: "no canonical value can be derived from provided materials for this contract field; left null rather than fabricated" for f in unfilled}
    # run hash for replay
    hsrc = json.dumps({"b": [r["id"] for r in baseline], "w": [r["id"] for r in window],
                       "watch": {k: watch[k] for k in ("window_start", "window_end", "bucket_tokens")}},
                      sort_keys=True, ensure_ascii=False)
    result["run_id"] = hashlib.sha256(hsrc.encode()).hexdigest()[:16]
    return result


def self_check(result):
    problems = []
    if not result.get("case_id"):
        problems.append("case_id missing")
    c = result.get("counts", {})
    if not c.get("reconciles"):
        problems.append("event counts do not reconcile with window record count")
    evs = result.get("ledger_events", [])
    ids = [e["record_id"] for e in evs]
    if len(ids) != len(set(ids)):
        problems.append("duplicate ledger events for a record")
    keys = [e["alert_key"] for e in evs if e.get("alert_key")]
    if len(keys) != len(set(keys)):
        problems.append("alert keys not unique")
    for e in evs:
        if not e.get("event_type") or not e.get("alert_decision"):
            problems.append(f"record {e.get('record_id')} lacks concluded event/alert decision")
    return problems


# ---------------- pipeline ----------------

def pipeline(input_dir, work_dir, out_dir, apply_review=False):
    os.makedirs(work_dir, exist_ok=True)
    os.makedirs(out_dir, exist_ok=True)
    case, task_text, records, input_files = discover(input_dir)
    watch = draft_watch(case, task_text)
    flips, watch_audit = [], []
    flat_path = os.path.join(work_dir, "review_flat.json")
    flat = {}
    if apply_review and os.path.exists(flat_path):
        try:
            flat = load_json_any(flat_path)
        except Exception:
            flat = {}
        if isinstance(flat, dict) and "__watch__" in flat:
            watch, watch_audit = apply_watch_override(watch, flat["__watch__"])
    with open(os.path.join(work_dir, "watch.json"), "w", encoding="utf-8") as f:
        json.dump(watch, f, ensure_ascii=False, indent=2)

    baseline, window, unprocessable, win_start, win_end = split_records(records, watch)
    events, counts, alert_counts, bucket_log = run_ledger(baseline, window, watch, win_start, win_end)

    # apply alert flips from the one flat file
    if apply_review and isinstance(flat, dict):
        for ev in events:
            v = flat.get(ev["record_id"])
            if v in ("immediate", "digest", "suppress") and v != ev["alert_decision"]:
                flips.append({"record_id": ev["record_id"], "replaced_alert_decision": ev["alert_decision"],
                              "new_alert_decision": v, "replaced_reason": ev["alert_reason"]})
                ev["alert_decision"] = v
                ev["alert_reason"] = "agent adjudication via review_flat.json (audit trail in result.adjudications)"
        alert_counts = dict(Counter(e["alert_decision"] for e in events))

    wm = watermark_decision(watch, window)
    result = build_result(case, watch, baseline, window, unprocessable, events, counts,
                          alert_counts, bucket_log, wm, flips, watch_audit, input_files)
    problems = self_check(result)
    if problems:
        result["status"] = "partial"
        result["self_check_problems"] = problems

    with open(os.path.join(out_dir, "result.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    with open(os.path.join(out_dir, "ledger_events.json"), "w", encoding="utf-8") as f:
        json.dump(events, f, ensure_ascii=False, indent=2)
    with open(os.path.join(out_dir, "alert_plan.json"), "w", encoding="utf-8") as f:
        json.dump(result["alert_plan"], f, ensure_ascii=False, indent=2)
    with open(os.path.join(out_dir, "watch_spec.json"), "w", encoding="utf-8") as f:
        json.dump(watch, f, ensure_ascii=False, indent=2)
    with open(os.path.join(out_dir, "tracking_digest.md"), "w", encoding="utf-8") as f:
        f.write(render_digest(result))

    # review queue: uncertain events first, all already concluded
    queue = [e for e in events if e["clocks"]["date_missing"] or e["encoding_damaged_fields"]
             or e["abstract_missing"] or e["negated_required_concept"]
             or 0.1 < e["relevance"] < 0.6]
    queue.sort(key=lambda e: (not e["clocks"]["date_missing"], e["relevance"], e["record_id"]))
    if not apply_review:
        flat_out = {e["record_id"]: e["alert_decision"] for e in events}
        with open(flat_path, "w", encoding="utf-8") as f:
            json.dump(flat_out, f, ensure_ascii=False, indent=2)
    with open(os.path.join(work_dir, "review.md"), "w", encoding="utf-8") as f:
        f.write("# Review queue (every entry already concluded — flip only where materials settle it)\n\n")
        for e in queue:
            f.write(f"- {e['record_id']} [{e['event_type']} -> {e['alert_decision']}] "
                    f"rel={e['relevance']} novelty={e['novelty']} prox={e['proximity']}: {e['basis']}\n")
    missing = [e["record_id"] for e in queue]
    print(f"run {result['run_id']}: baseline={len(baseline)} window={len(window)} "
          f"events={counts} alerts={alert_counts} watermark_advance={wm['advance']}")
    if watch_audit:
        print("WATCH_OVERRIDE: " + json.dumps(watch_audit, ensure_ascii=False))
    print(f"MISSING: review_queue={missing} unfilled_contract_fields={result['unfilled_contract_fields']}")
    print(f"SELF_CHECK: {'PASS' if not problems else 'FAIL ' + str(problems)} status={result['status']}")
    return result


def render_digest(result):
    lines = [f"# Tracking digest — {result.get('tracking_question') or '(question as provided)'}",
             f"\nWindow ({result['window']['start_exclusive']}, {result['window']['end_inclusive']}] "
             f"UTC{result['window']['timezone_offset_hours']:+d}; status {result['status']}; run {result['run_id']}.",
             f"\nWatermark: {result['watermark']['basis']}",
             "\n## New since last snapshot (ranked by priority = 0.5 relevance + 0.3 novelty + 0.2 proximity)\n"]
    for r in result["novelty_ranking"]:
        lines.append(f"{r['rank']}. [{r['record_id']}] {r['title']} — priority {r['priority']} "
                     f"(rel {r['relevance']}, novelty {r['novelty']}, proximity {r['proximity']}, {r['event_type']})")
    lines.append("\n## Version updates & retractions\n")
    for e in result["version_updates"] + result["retractions"]:
        lines.append(f"- [{e['record_id']}] {e['event_type']}: {e['basis']}")
    lines.append("\n## Alert plan\n")
    lines.append(f"- immediate: {[a['record_id'] for a in result['alert_plan']['immediate']]}")
    lines.append(f"- digest: {[a['record_id'] for a in result['alert_plan']['digest']]}")
    lines.append(f"- suppressed: {[a['record_id'] for a in result['alert_plan']['suppressed']]}")
    lines.append(f"- bucket: {result['alert_plan']['bucket_log']}")
    lines.append("\n## Uncertainties & omissions\n")
    for u in result["uncertainties"] + result["omissions"]:
        lines.append(f"- {u}")
    lines.append("\nAlerts report literature events; they are not scientific conclusions.")
    return "\n".join(lines) + "\n"


def partial_fallback(out_dir, case_id, err):
    os.makedirs(out_dir, exist_ok=True)
    result = {"case_id": case_id or "unknown-case", "status": "partial",
              "status_detail": f"partial: pipeline failed ({err}); no records were fabricated",
              "ledger_events": [], "new_items": [], "alert_plan": {"immediate": [], "digest": [], "suppressed": []},
              "counts": {"window_records": 0, "events_by_type": {}, "reconciles": False},
              "uncertainties": [f"pipeline failure: {err}"], "omissions": ["all processing omitted due to failure"],
              "unfilled_contract_fields": []}
    with open(os.path.join(out_dir, "result.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(f"PARTIAL_FALLBACK written: {err}")
    return result


def verify(path):
    result = load_json_any(path)
    problems = self_check(result)
    fields_ok = True
    for f in result.get("unfilled_contract_fields", []):
        if result.get(f) is not None:
            problems.append(f"unfilled field {f} is not null")
    if result.get("status") == "completed" and result.get("unfilled_contract_fields"):
        problems.append("status completed despite unfilled contract fields")
    print("VERIFY: " + ("PASS" if not problems else "FAIL " + json.dumps(problems, ensure_ascii=False)))
    return 0 if not problems else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", nargs="?", default="auto", choices=["auto", "build", "run", "verify"])
    ap.add_argument("--auto", action="store_true")
    ap.add_argument("--input-dir", default="/input")
    ap.add_argument("--work-dir", default="/app/work")
    ap.add_argument("--out-dir", default="/app/output")
    ap.add_argument("--case", default=None)
    ap.add_argument("--records", default=None)
    ap.add_argument("path", nargs="?", default=None)
    args = ap.parse_args()
    if args.mode == "verify":
        return verify(args.path or os.path.join(args.out_dir, "result.json"))
    apply_review = args.mode == "build"
    input_dir = args.input_dir
    # sample convenience: --case/--records assemble a temp input dir
    if args.case or args.records:
        import tempfile, shutil
        tmp = tempfile.mkdtemp(prefix="watchledger-")
        if args.case:
            shutil.copy(args.case, os.path.join(tmp, "case.json"))
        if args.records:
            shutil.copy(args.records, os.path.join(tmp, "records.json"))
        input_dir = tmp
    try:
        pipeline(input_dir, args.work_dir, args.out_dir, apply_review=apply_review)
        return 0
    except Exception as e:
        traceback.print_exc()
        case_id = None
        try:
            case_id = load_json_any(os.path.join(input_dir, "case.json")).get("case_id")
        except Exception:
            pass
        partial_fallback(args.out_dir, case_id, str(e))
        return 1


if __name__ == "__main__":
    sys.exit(main())
