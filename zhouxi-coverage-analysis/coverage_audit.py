#!/usr/bin/env python3
"""Coverage audit CLI: replay-based search coverage & omission analysis.

Pipeline: discover inputs -> freeze reference set -> replay queries on the
corpus (or identity-assign result lists) -> per-item concluded status ->
ablation attribution of every miss -> counterfactual repair search ->
Shapley source attribution + bootstrap CI -> contract-complete result.json.

CLI:
  coverage_audit.py --auto --input-dir /input --work-dir /app/work \
      --out-dir /app/output
  coverage_audit.py build --input-dir /input --work-dir /app/work \
      --out-dir /app/output
  coverage_audit.py verify /app/output/result.json
  coverage_audit.py run --case sample/case.json --materials \
      sample/materials.json --out-dir /tmp/out [--work-dir /tmp/work]

--auto writes a complete product set immediately and prints MISSING: +
SELF_CHECK:. The agent then reviews only /app/work/review_flat.json (one
flat file: ref_id -> "hit"|"missed" flips plus a reserved "__query__"
object for query corrections) and runs build. audit_draft.json is a
script-generated read-only draft of the parsed queries/reference inventory;
build re-drafts it, hand edits are ignored.

Standard library only. Deterministic.
"""

import argparse
import csv
import hashlib
import io
import json
import os
import re
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ablate as ab
import replay as rp

VERSION = "1.0.0"

# ---------------------------------------------------------------------------
# Alias tables (English + Chinese input keys)
# ---------------------------------------------------------------------------

def _pick(d, aliases, default=None):
    for a in aliases:
        if isinstance(d, dict) and a in d and d[a] not in (None, ""):
            return d[a]
    return default


REF_ALIASES = {
    "id": ["id", "ref_id", "reference_id", "seed_id", "编号", "文献编号"],
    "doi": ["doi", "DOI"],
    "title": ["title", "标题", "题名"],
    "first_author": ["first_author", "author", "authors", "作者", "第一作者"],
    "year": ["year", "年份", "出版年"],
    "language": ["language", "lang", "语言"],
    "status": ["status", "状态", "可用状态"],
    "inclusion_reason": ["inclusion_reason", "reason", "纳入理由"],
    "provenance": ["provenance", "source_list", "from", "来源", "出处"],
    "keywords": ["keywords", "keyword", "关键词"],
    "controlled_terms": ["controlled_terms", "mesh", "主题词", "受控词"],
    "indexed_in": ["indexed_in", "收录", "收录来源"],
    "abstract": ["abstract", "摘要"],
    "fulltext": ["fulltext", "full_text", "全文"],
}

STATUS_MAP = {
    "eligible": "eligible", "included": "eligible", "纳入": "eligible",
    "retracted": "retracted", "withdrawn": "retracted", "撤稿": "retracted",
    "撤回": "retracted", "unavailable": "unavailable",
    "无法获取": "unavailable", "无全文": "unavailable",
}


def norm_ref(raw, idx):
    ref = {}
    for key, aliases in REF_ALIASES.items():
        ref[key] = _pick(raw, aliases)
    ref["id"] = str(ref["id"] or f"ref#{idx}")
    if isinstance(ref.get("first_author"), list):
        ref["first_author"] = ref["first_author"][0] if ref["first_author"] else ""
    ref["status"] = STATUS_MAP.get(str(ref.get("status") or "eligible").lower(),
                                   str(ref.get("status") or "eligible").lower())
    if isinstance(ref.get("keywords"), str):
        ref["keywords"] = [k.strip() for k in re.split(r"[;；,，]", ref["keywords"]) if k.strip()]
    if isinstance(ref.get("controlled_terms"), str):
        ref["controlled_terms"] = [k.strip() for k in re.split(r"[;；,，]", ref["controlled_terms"]) if k.strip()]
    if isinstance(ref.get("indexed_in"), str):
        ref["indexed_in"] = [k.strip() for k in re.split(r"[;；,，]", ref["indexed_in"]) if k.strip()]
    if ref.get("year") is not None:
        try:
            ref["year"] = int(str(ref["year"])[:4])
        except (ValueError, TypeError):
            ref["year"] = None
    ref["_raw"] = raw
    return ref


def norm_record_raw(raw, idx):
    if isinstance(raw, str):
        return {"id": raw}
    rec = dict(raw)
    rec["id"] = str(_pick(rec, ["id", "record_id", "记录编号"]) or f"rec#{idx}")
    rec["title"] = _pick(rec, ["title", "标题", "题名"]) or ""
    rec["abstract"] = _pick(rec, ["abstract", "摘要"]) or ""
    rec["first_author"] = _pick(rec, ["first_author", "author", "authors", "作者"]) or ""
    if isinstance(rec["first_author"], list):
        rec["first_author"] = rec["first_author"][0] if rec["first_author"] else ""
    kw = _pick(rec, ["keywords", "keyword", "关键词"])
    if isinstance(kw, str):
        kw = [k.strip() for k in re.split(r"[;；,，]", kw) if k.strip()]
    rec["keywords"] = kw or []
    ct = _pick(rec, ["controlled_terms", "mesh", "主题词", "受控词"])
    if isinstance(ct, str):
        ct = [k.strip() for k in re.split(r"[;；,，]", ct) if k.strip()]
    rec["controlled_terms"] = ct or []
    rec["fulltext"] = _pick(rec, ["fulltext", "full_text", "全文"]) or ""
    rec["doi"] = _pick(rec, ["doi", "DOI"]) or ""
    yr = _pick(rec, ["year", "年份", "出版年"])
    if yr is not None:
        try:
            rec["year"] = int(str(yr)[:4])
        except (ValueError, TypeError):
            rec["year"] = None
    else:
        rec["year"] = None
    rec["year_source"] = _pick(rec, ["year_source", "年份来源"]) or \
        ("stated" if rec["year"] is not None else "missing")
    rec["language"] = str(_pick(rec, ["language", "lang", "语言"]) or "").lower()
    idx_in = _pick(rec, ["indexed_in", "收录", "收录来源"])
    if isinstance(idx_in, str):
        idx_in = [k.strip() for k in re.split(r"[;；,，]", idx_in) if k.strip()]
    rec["indexed_in"] = idx_in or []
    single_source = _pick(rec, ["source", "database", "来源库", "数据库"])
    if single_source and not rec["indexed_in"]:
        rec["indexed_in"] = [str(single_source)]
    rec["ref_id"] = _pick(rec, ["ref_id", "reference_id", "对应参考编号"])
    return rec


# ---------------------------------------------------------------------------
# Input discovery
# ---------------------------------------------------------------------------

def _read_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _read_table(path):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".jsonl":
        rows = []
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    rows.append(json.loads(line))
        return rows
    if ext in (".csv", ".tsv"):
        delim = "\t" if ext == ".tsv" else ","
        with open(path, encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f, delimiter=delim))
    return None


def _contract_fields(case):
    oc = case.get("output_contract") or case.get("contract") or []
    fields = []
    if isinstance(oc, dict):
        fields = list(oc.keys())
    elif isinstance(oc, list):
        for item in oc:
            if isinstance(item, str):
                fields.append(item)
            elif isinstance(item, dict):
                name = _pick(item, ["name", "field", "key", "字段"])
                if name:
                    fields.append(str(name))
    return fields


def _looks_like_refs(rows):
    if not rows or not isinstance(rows[0], dict):
        return False
    keys = set(rows[0].keys())
    return bool(keys & {"inclusion_reason", "纳入理由", "provenance", "出处",
                        "status", "状态", "ref_id", "seed_id"})


def _looks_like_records(rows):
    if not rows or not isinstance(rows[0], dict):
        return False
    keys = set(rows[0].keys())
    return bool(keys & {"abstract", "摘要", "keywords", "关键词",
                        "indexed_in", "收录", "record_id"})


def discover(input_dir, case_path=None, materials_path=None):
    """Return model dict: case, refs_raw, corpus_raw, sources, queries,
    question, contract_fields, input_files, task_text."""
    model = {"refs_raw": [], "corpus_raw": [], "sources": [], "queries": [],
             "input_files": [], "task_text": "", "case": {}}
    case = {}
    if case_path and os.path.exists(case_path):
        case = _read_json(case_path)
        model["input_files"].append(case_path)
    elif input_dir and os.path.exists(os.path.join(input_dir, "case.json")):
        case = _read_json(os.path.join(input_dir, "case.json"))
        model["input_files"].append(os.path.join(input_dir, "case.json"))
    model["case"] = case if isinstance(case, dict) else {}

    blobs = []
    if isinstance(case, dict):
        blobs.append(case)
    if materials_path and os.path.exists(materials_path):
        blobs.append(_read_json(materials_path))
        model["input_files"].append(materials_path)
    if input_dir and os.path.isdir(input_dir):
        for name in sorted(os.listdir(input_dir)):
            path = os.path.join(input_dir, name)
            if not os.path.isfile(path) or name == "case.json":
                continue
            if name.lower() == "task.md":
                with open(path, encoding="utf-8") as f:
                    model["task_text"] = f.read()
                model["input_files"].append(path)
                continue
            ext = os.path.splitext(name)[1].lower()
            try:
                if ext == ".json":
                    blobs.append(_read_json(path))
                    model["input_files"].append(path)
                elif ext in (".jsonl", ".csv", ".tsv"):
                    rows = _read_table(path)
                    model["input_files"].append(path)
                    lname = name.lower()
                    if any(h in lname for h in ("reference", "seed", "known", "参考")) \
                            or _looks_like_refs(rows):
                        model["refs_raw"].extend(rows or [])
                    elif any(h in lname for h in ("corpus", "record", "文献", "记录")) \
                            or _looks_like_records(rows):
                        model["corpus_raw"].extend(rows or [])
                    else:
                        model["corpus_raw"].extend(rows or [])
            except Exception:
                model.setdefault("unreadable_files", []).append(name)

    for blob in blobs:
        if not isinstance(blob, dict):
            continue
        refset = _pick(blob, ["reference_set", "reference_items", "seeds",
                              "known_items", "参考集", "已知文献"])
        if isinstance(refset, dict):
            model["refs_raw"].extend(refset.get("items") or refset.get("seeds") or [])
            model["ref_version"] = refset.get("version")
            model["ref_source"] = refset.get("source")
        elif isinstance(refset, list):
            model["refs_raw"].extend(refset)
        corpus = _pick(blob, ["corpus", "records", "candidate_records", "语料", "记录集"])
        if isinstance(corpus, list):
            model["corpus_raw"].extend(corpus)
        sources = _pick(blob, ["sources", "databases", "来源", "数据库"])
        if isinstance(sources, list):
            model["sources"].extend(sources)
        elif isinstance(sources, dict):
            for sname, spec in sources.items():
                if isinstance(spec, list):
                    model["sources"].append({"name": sname, "result_ids": spec})
                elif isinstance(spec, dict):
                    spec = dict(spec)
                    spec.setdefault("name", sname)
                    model["sources"].append(spec)
        queries = _pick(blob, ["queries", "search_queries", "查询", "检索式"])
        if isinstance(queries, list):
            model["queries"].extend(queries)
        elif isinstance(queries, dict):
            model["queries"].append(queries)

    case_d = model["case"]
    model["case_id"] = str(_pick(case_d, ["case_id", "id", "案例编号"]) or "unspecified")
    model["contract_fields"] = _contract_fields(case_d)
    question = _pick(case_d, ["research_question", "question", "task",
                              "研究问题", "任务"])
    if not question and model["task_text"]:
        m = re.search(r"[^\n]*[？?][^\n]*", model["task_text"])
        question = m.group(0).strip() if m else model["task_text"].split("\n")[0][:200]
    model["question"] = str(question or "")
    # queries embedded per-source
    for s in model["sources"]:
        if isinstance(s, dict) and (s.get("query") or s.get("query_string")):
            q = s.get("query")
            if isinstance(q, dict):
                q = dict(q)
                q.setdefault("source", s.get("name"))
                model["queries"].append(q)
            else:
                model["queries"].append({"source": s.get("name"),
                                          "query": str(q)})
    return model


# ---------------------------------------------------------------------------
# Reference-set freezing
# ---------------------------------------------------------------------------

def freeze_reference_set(refs_raw):
    refs = [norm_ref(r, i) for i, r in enumerate(refs_raw)]
    seen, kept, dupes = {}, [], []
    for ref in refs:
        doi = rp.norm_doi(ref.get("doi"))
        if doi:
            key = f"doi:{doi}"
        else:
            toks = sorted(set(rp.tokenize(ref.get("title") or "")))
            key = "title:" + " ".join(toks) + "|" + rp.surname(ref.get("first_author") or "")
        if key in seen and key != "title:|":
            dupes.append({"id": ref["id"], "duplicate_of": seen[key], "key": key})
        else:
            seen[key] = ref["id"]
            kept.append(ref)
    eligible = [r for r in kept if r["status"] not in ("retracted",)]
    excluded = [r for r in kept if r["status"] == "retracted"]
    return kept, eligible, excluded, dupes


# ---------------------------------------------------------------------------
# Core audit
# ---------------------------------------------------------------------------

def build_queries(model, query_overrides=None):
    """Source name -> Query. Sources without explicit queries inherit the
    first query's blocks with their own fields/gates."""
    sources_meta = {}
    for s in model["sources"]:
        if not isinstance(s, dict):
            continue
        name = str(_pick(s, ["name", "source", "数据库"]) or "source")
        dr = _pick(s, ["date_range", "years", "时间范围"])
        if isinstance(dr, dict):
            dr = [dr.get("from"), dr.get("to")]
        sources_meta[name] = {
            "date_range": dr,
            "languages": _pick(s, ["languages", "language_limits", "语言限制"]),
            "fields_searched": _pick(s, ["fields_searched", "fields", "检索字段"]),
            "result_ids": _pick(s, ["result_ids", "results", "hits", "结果"]) or [],
            "records": _pick(s, ["records", "结果记录"]) or [],
        }
    queries = {}
    for qd in model["queries"]:
        if not isinstance(qd, dict):
            continue
        q = rp.query_from_dict(qd)
        src = q.source or (next(iter(sources_meta)) if sources_meta else "source")
        meta = sources_meta.get(src, {})
        if q.date_range is None:
            q.date_range = meta.get("date_range")
        if q.languages is None:
            q.languages = [str(x).lower() for x in meta["languages"]] \
                if meta.get("languages") else None
        if meta.get("fields_searched"):
            q.fields_searched = [rp.FIELD_ALIASES.get(str(f).lower(), f)
                                 for f in meta["fields_searched"]]
        queries[src] = q
    if queries:
        template = next(iter(queries.values()))
        for name, meta in sources_meta.items():
            if name not in queries and (meta.get("result_ids") or meta.get("records")):
                continue  # list-mode source, no query to replay
            if name not in queries:
                q = template.clone()
                q.id = f"Q-{name}"
                q.source = name
                if meta.get("date_range"):
                    q.date_range = meta["date_range"]
                if meta.get("languages"):
                    q.languages = [str(x).lower() for x in meta["languages"]]
                if meta.get("fields_searched"):
                    q.fields_searched = [rp.FIELD_ALIASES.get(str(f).lower(), f)
                                         for f in meta["fields_searched"]]
                queries[name] = q
    if query_overrides:
        apply_query_overrides(queries, query_overrides)
    return queries, sources_meta


def apply_query_overrides(queries, overrides):
    """__query__ reserved-key corrections from the flat review file."""
    audit = []
    if not isinstance(overrides, dict):
        return audit
    targets = overrides.get("per_source") or {"*": overrides}
    for src_key, spec in targets.items():
        if not isinstance(spec, dict):
            continue
        names = list(queries.keys()) if src_key == "*" else [src_key]
        for name in names:
            q = queries.get(name)
            if q is None:
                continue
            for bname, terms in (spec.get("add_terms") or {}).items():
                for b in q.blocks:
                    if b.name == bname:
                        for t in terms:
                            b.terms.append(rp.Term(str(t), b.field))
                        audit.append({"source": name, "field": f"add_terms.{bname}",
                                      "new_value": terms})
            for ex in spec.get("exclusions_remove") or []:
                q.exclusions = [t for t in q.exclusions if t.raw != str(ex)]
                audit.append({"source": name, "field": "exclusions_remove",
                              "new_value": ex})
            if spec.get("date_range") is not None:
                q.date_range = spec["date_range"]
                audit.append({"source": name, "field": "date_range",
                              "new_value": spec["date_range"]})
            if spec.get("languages") is not None:
                q.languages = [str(x).lower() for x in spec["languages"]]
                audit.append({"source": name, "field": "languages",
                              "new_value": spec["languages"]})
            if spec.get("fields_searched"):
                q.fields_searched = [rp.FIELD_ALIASES.get(str(f).lower(), f)
                                     for f in spec["fields_searched"]]
                audit.append({"source": name, "field": "fields_searched",
                              "new_value": spec["fields_searched"]})
    return audit


def run_audit(model, flips=None, query_overrides=None):
    flips = flips or {}
    refs_all, eligible, excluded_refs, dupes = freeze_reference_set(model["refs_raw"])
    refs_by_id = {r["id"]: r for r in refs_all}
    eligible_ids = [r["id"] for r in eligible]

    corpus = [rp.Record(norm_record_raw(r, i), i)
              for i, r in enumerate(model["corpus_raw"])]
    # reference items with their own bibliographic fields join the corpus
    # when no corpus record carries them (so replay can test them).
    corpus_ref_ids = {str(c.ref_id) for c in corpus if c.ref_id}
    corpus_dois = {c.doi for c in corpus if c.doi}
    for ref in refs_all:
        if ref["id"] in corpus_ref_ids:
            continue
        if rp.norm_doi(ref.get("doi")) and rp.norm_doi(ref.get("doi")) in corpus_dois:
            continue
        # A bare bibliography entry (title/DOI only) is NOT a corpus
        # record: it must be linked by identity assignment, not replayed
        # as if the audit possessed its full record.
        if ref.get("title") and (ref.get("abstract") or ref.get("keywords")
                                 or ref.get("fulltext")):
            synth = norm_record_raw({
                "id": f"refrec-{ref['id']}", "ref_id": ref["id"],
                "doi": ref.get("doi"), "title": ref.get("title"),
                "abstract": ref.get("abstract") or "",
                "keywords": ref.get("keywords") or [],
                "controlled_terms": ref.get("controlled_terms") or [],
                "fulltext": ref.get("fulltext") or "",
                "first_author": ref.get("first_author") or "",
                "year": ref.get("year"), "language": ref.get("language") or "",
                "indexed_in": ref.get("indexed_in") or [],
            }, len(corpus))
            synth_rec = rp.Record(synth, len(corpus))
            synth_rec.from_ref_synthesis = True
            corpus.append(synth_rec)
    records_by_ref, records_by_id = {}, {}
    for c in corpus:
        records_by_id[c.id] = c
        if c.ref_id:
            records_by_ref[str(c.ref_id)] = c
        elif c.doi:
            for ref in refs_all:
                if rp.norm_doi(ref.get("doi")) == c.doi:
                    records_by_ref[ref["id"]] = c
                    c.ref_id = ref["id"]
                    break

    queries, sources_meta = build_queries(model, query_overrides)
    override_audit = apply_query_overrides(queries, {})  # placeholder no-op
    if query_overrides:
        # build_queries already applied; record audit by re-diffing is
        # unnecessary — overrides are echoed verbatim in the result.
        override_audit = [{"applied": query_overrides}]
    searched_sources = sorted(set(list(queries.keys()) +
                                  [n for n, m in sources_meta.items()
                                   if m.get("result_ids") or m.get("records")]))
    replay_sources = [s for s in searched_sources if s in queries
                      and queries[s].blocks]

    # ---- replay: per-source retrieved record ids + per-ref hits ----------
    retrieved_by_source = {}
    replay_log = []
    hits_by_source = {s: set() for s in searched_sources}
    for src in replay_sources:
        q = queries[src]
        got = []
        for rec in corpus:
            if rec.indexed_in and src not in rec.indexed_in:
                continue
            res = rp.execute(q, rec)
            if res["retrieved"]:
                got.append(rec.id)
                if rec.ref_id and str(rec.ref_id) in eligible_ids:
                    hits_by_source[src].add(str(rec.ref_id))
        retrieved_by_source[src] = got
        replay_log.append({
            "source": src, "query_id": q.id, "mode": "replay",
            "blocks": [b.to_dict() for b in q.blocks],
            "exclusions": [t.raw for t in q.exclusions],
            "fields_searched": q.fields_searched,
            "date_range": q.date_range, "languages": q.languages,
            "records_retrieved": len(got),
        })

    # ---- list-mode sources: identity assignment over listed records ------
    list_records_by_source = {}
    for name, meta in sources_meta.items():
        recs = []
        for i, r in enumerate(meta.get("records") or []):
            recs.append(rp.Record(norm_record_raw(r, i), i))
        for rid in meta.get("result_ids") or []:
            if str(rid) in records_by_id:
                recs.append(records_by_id[str(rid)])
            else:
                recs.append(rp.Record({"id": str(rid)}, len(recs)))
        if recs:
            list_records_by_source[name] = recs
            retrieved_by_source.setdefault(name, [r.id for r in recs])
            replay_log.append({"source": name, "mode": "list_audit",
                               "records_listed": len(recs)})

    # identity assignment for refs not hit via own-record replay
    retrieved_records = []
    seen_rec = set()
    for src in replay_sources:
        for rid_ in retrieved_by_source.get(src, []):
            if rid_ not in seen_rec:
                seen_rec.add(rid_)
                retrieved_records.append(records_by_id[rid_])
    for name, recs in list_records_by_source.items():
        for r in recs:
            if r.id not in seen_rec:
                seen_rec.add(r.id)
                retrieved_records.append(r)
    replay_hits = set().union(*hits_by_source.values()) if hits_by_source else set()
    # List-mode own-record hits: a ref whose own record appears in a
    # source's result list is hit by that source (no replay needed).
    list_hits = set()
    for src, recs in list_records_by_source.items():
        for rec in recs:
            if rec.ref_id and str(rec.ref_id) in eligible_ids:
                hits_by_source.setdefault(src, set()).add(str(rec.ref_id))
                list_hits.add(str(rec.ref_id))
    base_hits = replay_hits | list_hits
    # Identity assignment is ONLY for refs without an independent corpus
    # record (bare bibliography entries, or refs represented solely by a
    # record synthesised from their own fields). A ref WITH an independent
    # record stands or falls by replay/list presence of that record —
    # identity matching must never rescue it via a similar paper by the
    # same author. In pure list mode (nothing replayable) every unhit ref
    # is an identity candidate. Records claimed by own-record hits are
    # pre-claimed, so rivals competing for them yield collision evidence.
    independent_refs = {
        rid for rid, rec in records_by_ref.items()
        if not getattr(rec, "from_ref_synthesis", False)}
    retrieved_ids = {r.id for r in retrieved_records}
    preclaimed = {rec.id: rid for rid, rec in records_by_ref.items()
                  if rid in base_hits and rec.id in retrieved_ids}
    candidates = [refs_by_id[r] for r in eligible_ids
                  if r not in base_hits
                  and (not replay_sources or r not in independent_refs)]
    assignment, collisions = rp.assign_identities(
        candidates, retrieved_records, preclaimed=preclaimed)
    identity_hits = {}
    for rid, a in assignment.items():
        identity_hits[rid] = a
        # attribute the hit to sources that retrieved that record
        for src, got in retrieved_by_source.items():
            if a["record_id"] in got:
                hits_by_source.setdefault(src, set()).add(rid)

    # ---- per-item concluded status ---------------------------------------
    item_status, missed_diags, review_queue = [], [], []
    flip_audit = []
    for ref in refs_all:
        rid = ref["id"]
        rec = records_by_ref.get(rid)
        entry = {
            "ref_id": rid, "doi": ref.get("doi") or "",
            "title": ref.get("title") or "",
            "status_in_reference_set": ref["status"],
            "in_eligible_denominator": rid in eligible_ids,
            "inclusion_reason": ref.get("inclusion_reason"),
            "provenance": ref.get("provenance"),
        }
        if rid not in eligible_ids:
            entry["conclusion"] = "excluded_from_denominator"
            entry["reason"] = ("retracted/withdrawn: reported, not counted "
                               "in the eligible denominator")
            item_status.append(entry)
            continue
        hit_sources = sorted(s for s, hs in hits_by_source.items() if rid in hs)
        is_hit = bool(hit_sources)
        basis = None
        if rid in replay_hits:
            basis = "own_record_retrieved_by_replay"
        elif rid in list_hits:
            basis = "own_record_in_result_list"
        elif rid in identity_hits:
            basis = f"identity_assignment(score={identity_hits[rid]['score']}, " \
                    f"{identity_hits[rid]['basis']})"
        if rid in flips:
            want = flips[rid]
            if (want == "hit") != is_hit:
                flip_audit.append({"ref_id": rid,
                                   "replaced_conclusion": "hit" if is_hit else "missed",
                                   "new_conclusion": want,
                                   "via": "review_flat.json"})
                is_hit = want == "hit"
                basis = "agent_flip_via_review_flat"
                if is_hit:
                    hit_sources = hit_sources or ["agent_flip"]
                else:
                    hit_sources = []
        entry["hit"] = is_hit
        entry["hit_sources"] = hit_sources
        entry["hit_basis"] = basis
        flags = []
        if rec is not None and rec.damage:
            flags.append(f"encoding_damage_in_fields:{sorted(rec.damage)}")
        if rec is not None and rec.year is None:
            flags.append("year_missing:date_gate_cannot_judge")
        entry["flags"] = flags
        if is_hit:
            entry["conclusion"] = "hit"
            if flags:
                review_queue.append({
                    "ref_id": rid, "concluded_verdict": "hit",
                    "priority": "medium",
                    "reason": "; ".join(flags),
                    "confirming_evidence": "inspect the damaged/missing "
                                           "field in the source record; "
                                           "flip in review_flat.json if "
                                           "the hit does not stand",
                })
        else:
            entry["conclusion"] = "missed"
            if rid in collisions and rid not in base_hits:
                c = collisions[rid]
                diag = {
                    "ref_id": rid, "cause": c["kind"],
                    "detail": (f"best identity candidate {c['best_record_id']} "
                               f"score {c['best_score']} ({c['basis']})"
                               + (f" assigned to {c['record_assigned_to']}"
                                  if c["record_assigned_to"] else
                                  " below assignment threshold "
                                  f"{rp.ASSIGN_THRESHOLD}")),
                    "evidence": [f"identity score {c['best_score']} vs "
                                 f"threshold {rp.ASSIGN_THRESHOLD}"],
                    "evidence_needed": ["adjudicate the candidate record "
                                        "against the reference item "
                                        "(DOI/author/journal)"],
                    "ablation": [],
                }
                review_queue.append({
                    "ref_id": rid, "concluded_verdict": "missed",
                    "priority": "high", "reason": diag["detail"],
                    "confirming_evidence": "materials showing the candidate "
                                           "record is this reference item; "
                                           "then flip to hit",
                })
            elif replay_sources:
                diag = ab.attribute_miss(ref, rec, queries, replay_sources)
            else:
                diag = _list_mode_diagnosis(ref, rec, sources_meta,
                                            searched_sources)
            entry["miss_diagnosis"] = diag
            missed_diags.append(diag)
            if diag["cause"] in ("combined_query_barriers", "not_replayable",
                                 "corpus_absent"):
                review_queue.append({
                    "ref_id": rid, "concluded_verdict": "missed",
                    "priority": "medium", "reason": diag["detail"],
                    "confirming_evidence": "; ".join(diag.get("evidence_needed") or [])
                                           or "confirm the stacked barriers "
                                              "in the source materials",
                })
        item_status.append(entry)

    # recompute hits after flips for coverage arithmetic
    final_hits = {e["ref_id"] for e in item_status
                  if e.get("in_eligible_denominator") and e.get("hit")}
    final_missed = sorted(set(eligible_ids) - final_hits)
    missed_diags = [d for d in missed_diags if d["ref_id"] in final_missed]
    n_elig = len(eligible_ids)
    combined_recall = round(len(final_hits) / n_elig, 4) if n_elig else None
    hit_flags = [1 if r in final_hits else 0 for r in eligible_ids]
    ci = ab.bootstrap_recall_ci(hit_flags)

    per_source = {}
    for src in searched_sources:
        hs = hits_by_source.get(src, set()) & final_hits
        per_source[src] = {
            "records_retrieved": len(retrieved_by_source.get(src, [])),
            "reference_hits": len(hs),
            "reference_recall": round(len(hs) / n_elig, 4) if n_elig else None,
            "mode": "replay" if src in replay_sources else "list_audit",
        }

    shapley = ab.shapley_attribution(
        {s: (hits_by_source.get(s, set()) & final_hits)
         for s in searched_sources}, eligible_ids) if searched_sources else {}
    if shapley:
        attributable = set().union(
            *[hits_by_source.get(s, set()) & final_hits
              for s in searched_sources]) if searched_sources else set()
        shapley["hits_not_attributable_to_sources"] = sorted(
            final_hits - attributable)
        shapley["note"] = ("Shapley values sum to source-attributable hits; "
                           "identity/flip hits are listed separately and "
                           "never credited to a source")

    repairs = {"plan": [], "note": "no replayable queries; repair search "
                                   "requires query blocks + corpus"}
    if replay_sources:
        repairs = ab.search_repairs(
            missed_diags, refs_by_id, records_by_ref, queries,
            replay_sources, sorted(set(replay_sources) |
                                   {s for c in corpus for s in c.indexed_in}),
            corpus, eligible_ids,
            fixed_hits={r for r in identity_hits if r in final_hits})

    cause_counts = {}
    for d in missed_diags:
        cause_counts[d["cause"]] = cause_counts.get(d["cause"], 0) + 1

    retrieved_candidates = []
    for rec in retrieved_records:
        srcs = sorted(s for s, got in retrieved_by_source.items()
                      if rec.id in got)
        retrieved_candidates.append({
            "record_id": rec.id, "doi": rec.doi, "title": rec.title,
            "first_author": rec.first_author, "year": rec.year,
            "year_source": rec.year_source, "language": rec.language,
            "retrieved_by": srcs,
            "is_reference_item": str(rec.ref_id) if rec.ref_id else None,
            "encoding_damage": sorted(rec.damage) or None,
        })

    anomalies = []
    if dupes:
        anomalies.append({"kind": "duplicate_reference_items",
                          "detail": dupes})
    if excluded_refs:
        anomalies.append({"kind": "retracted_reference_items",
                          "detail": [r["id"] for r in excluded_refs]})
    damaged = [c.id for c in corpus if c.damage]
    if damaged:
        anomalies.append({"kind": "encoding_damaged_records",
                          "detail": damaged})
    if not eligible_ids:
        anomalies.append({"kind": "empty_reference_set",
                          "detail": "no eligible reference items; coverage "
                                    "cannot be computed"})
    if not searched_sources:
        anomalies.append({"kind": "no_sources",
                          "detail": "no searched source with query or "
                                    "result list was provided"})

    canonical = {
        "case_id": model["case_id"],
        "research_question": model["question"],
        "reference_set": {
            "version": model.get("ref_version") or "v1-frozen",
            "source": model.get("ref_source") or "provided materials",
            "items_raw": len(model["refs_raw"]),
            "duplicates_removed": dupes,
            "items_deduped": len(refs_all),
            "eligible_denominator": n_elig,
            "excluded_from_denominator": [
                {"id": r["id"], "status": r["status"],
                 "reason": "retracted/withdrawn: reported, excluded from "
                           "eligible denominator"} for r in excluded_refs],
            "denominator_note": "Coverage is computed only against this "
                                "frozen reference set, built independently "
                                "of the audited search results. Relevant "
                                "items absent from it are invisible to "
                                "this measurement; the bootstrap CI "
                                "quantifies reference-set sampling "
                                "uncertainty, not world completeness.",
        },
        "coverage": {
            "combined_reference_hits": len(final_hits),
            "combined_recall": combined_recall,
            "omission_rate_vs_reference": (round(1 - combined_recall, 4)
                                           if combined_recall is not None else None),
            "recall_ci95_bootstrap": ci,
            "per_source": per_source,
            "numerator_denominator": f"{len(final_hits)}/{n_elig}",
        },
        "item_status": item_status,
        "missed_items": missed_diags,
        "miss_cause_counts": cause_counts,
        "source_attribution": shapley,
        "repair_plan": repairs,
        "residual_omission": {
            "missed_count": len(final_missed),
            "missed_ids": final_missed,
            "causes": cause_counts,
            "after_repair_plan": repairs.get("residual_missed_after_plan"),
            "statement": "Residual omission is reported against the frozen "
                         "reference set only. Items relevant to the "
                         "question but absent from the reference set are "
                         "not counted here and cannot be bounded without "
                         "an independent second reference source.",
        },
        "retrieval_results": {
            "candidate_records": retrieved_candidates,
            "ranking_basis": "candidates are ordered by reference-hit "
                             "status then record id; screening basis per "
                             "record is its replay outcome (block passes, "
                             "exclusion hits, gates) in evidence_records",
            "reference_hits": sorted(final_hits),
        },
        "evidence_records": {
            "replay_log": replay_log,
            "ablation_evidence": [d for d in missed_diags if d.get("ablation")],
            "identity_assignments": identity_hits,
            "identity_collisions": collisions,
            "method": "queries replayed deterministically on the corpus; "
                      "misses attributed by single-component ablation "
                      "flips; repairs proven by counterfactual replay",
        },
        "status_notes": {
            "empty_results": [s for s, v in per_source.items()
                              if v["records_retrieved"] == 0],
            "conflicts_and_anomalies": anomalies,
            "permission_or_interface_issues": model.get("unreadable_files") or [],
            "completed": ["reference set frozen", "per-item status concluded",
                          "miss attribution", "source attribution"],
            "not_completed": ([] if replay_sources else
                              ["query replay (no replayable query blocks "
                               "provided)"]),
        },
        "review_queue": review_queue,
        "flips_audit": flip_audit,
        "query_override_audit": override_audit,
        "uncertainties": [
            "Recall is relative to the frozen reference set; its own "
            "completeness is a stated limitation, not measured here.",
            "Replay assumes the corpus snapshot faithfully represents "
            "what each source indexes; indexing claims beyond the "
            "provided materials are not asserted.",
            "Identity assignment below threshold is concluded as missed "
            "with the candidate named; adjudication flips go through "
            "review_flat.json with an audit trail.",
        ],
        "reproducibility": {
            "script": "coverage_audit.py", "version": VERSION,
            "replay_version": rp.VERSION, "ablate_version": ab.VERSION,
            "input_files": model["input_files"],
            "input_sha256": _hash_inputs(model["input_files"]),
            "thresholds": {"identity_assign": rp.ASSIGN_THRESHOLD,
                           "identity_weak": rp.WEAK_THRESHOLD},
            "note": "same inputs -> byte-identical outputs",
        },
    }
    return canonical


def _list_mode_diagnosis(ref, rec, sources_meta, searched_sources):
    """Concluded diagnosis when no query can be replayed."""
    rid = str(ref.get("id"))
    year, lang = ref.get("year"), (ref.get("language") or "").lower()
    indexed = ref.get("indexed_in") or []
    if indexed and not (set(indexed) & set(searched_sources)):
        return {"ref_id": rid, "cause": "source_absent",
                "detail": f"indexed only in {indexed}; searched "
                          f"{searched_sources}",
                "evidence": [f"indexed_in={indexed}"],
                "evidence_needed": [], "ablation": []}
    ranges = [(n, m["date_range"]) for n, m in sources_meta.items()
              if m.get("date_range")]
    if year is not None and ranges and all(
            not (lo <= int(year) <= hi) for _, (lo, hi) in ranges):
        return {"ref_id": rid, "cause": "date_gate",
                "detail": f"year {year} outside every source date range "
                          f"{ranges}",
                "evidence": [f"year={year}"], "evidence_needed": [],
                "ablation": []}
    lang_sets = [(n, [str(x).lower() for x in m["languages"]])
                 for n, m in sources_meta.items() if m.get("languages")]
    if lang and lang_sets and all(lang not in ls for _, ls in lang_sets):
        return {"ref_id": rid, "cause": "language_gate",
                "detail": f"language '{lang}' excluded by all sources",
                "evidence": [f"language={lang}"], "evidence_needed": [],
                "ablation": []}
    return {"ref_id": rid, "cause": "not_replayable",
            "detail": "no query blocks were provided, so query-side "
                      "attribution cannot be proven by replay; list-level "
                      "evidence does not explain the miss",
            "evidence": [],
            "evidence_needed": ["verbatim query (blocks/fields/limits) "
                                "for a searched source",
                                "the item's record in a searched source"],
            "ablation": []}


def _hash_inputs(paths):
    h = hashlib.sha256()
    for p in paths:
        try:
            with open(p, "rb") as f:
                h.update(f.read())
        except OSError:
            pass
    return h.hexdigest()


# ---------------------------------------------------------------------------
# Contract filling
# ---------------------------------------------------------------------------

def _norm_key(k):
    return re.sub(r"[\s_\-]+", "", str(k).lower())


CONTRACT_ALIASES = {
    "caseid": "case_id", "案例编号": "case_id",
    "status": "status", "状态": "status", "运行状态": "status",
    "状态说明": "status_notes", "statusnotes": "status_notes",
    "researchquestion": "research_question", "研究问题": "research_question",
    "referenceset": "reference_set", "参考集": "reference_set",
    "已知集": "reference_set",
    "coverage": "coverage", "覆盖率": "coverage", "覆盖测量": "coverage",
    "覆盖率结果": "coverage",
    "itemstatus": "item_status", "逐条命中状态": "item_status",
    "命中状态": "item_status", "逐条状态": "item_status",
    "misseditems": "missed_items", "漏检清单": "missed_items",
    "漏检": "missed_items", "遗漏文献": "missed_items",
    "misscauses": "miss_cause_counts", "漏检分类": "miss_cause_counts",
    "遗漏分类": "miss_cause_counts",
    "sourceattribution": "source_attribution", "来源贡献": "source_attribution",
    "repairplan": "repair_plan", "补检计划": "repair_plan",
    "补充检索": "repair_plan", "补检": "repair_plan",
    "residualomission": "residual_omission", "残余遗漏": "residual_omission",
    "retrievalresults": "retrieval_results", "检索结果": "retrieval_results",
    "候选文献": "retrieval_results", "候选集": "retrieval_results",
    "evidencerecords": "evidence_records", "证据记录": "evidence_records",
    "证据": "evidence_records", "筛选依据": "evidence_records",
    "uncertainties": "uncertainties", "不确定性": "uncertainties",
    "reviewqueue": "review_queue", "复核队列": "review_queue",
    "reproducibility": "reproducibility", "可复现性": "reproducibility",
    "conclusion": "residual_omission", "结论": "residual_omission",
    "summary": "coverage", "摘要结论": "coverage",
}


def fill_contract(canonical, contract_fields, status):
    result = dict(canonical)
    result["status"] = status
    unfilled = []
    for field in contract_fields:
        if field in result and result[field] is not None:
            continue
        canon = CONTRACT_ALIASES.get(_norm_key(field))
        if canon and canon in canonical and canonical[canon] is not None:
            result[field] = canonical[canon]
        elif field in canonical and canonical[field] is not None:
            result[field] = canonical[field]
        else:
            result[field] = None
            unfilled.append({"field": field,
                             "reason": "no computed value maps to this "
                                       "contract field from the provided "
                                       "materials; left null rather than "
                                       "fabricated"})
    result["unfilled_contract_fields"] = unfilled
    if unfilled:
        result["status"] = "partial"
    result["contract_fields_required"] = contract_fields
    return result


# ---------------------------------------------------------------------------
# Output writing + self-check
# ---------------------------------------------------------------------------

def render_report(result):
    cov = result.get("coverage") or {}
    ref = result.get("reference_set") or {}
    lines = [f"# Coverage audit report — case {result.get('case_id')}", ""]
    lines.append(f"- Status: {result.get('status')}")
    lines.append(f"- Research question: {result.get('research_question')}")
    lines.append(f"- Reference set: {ref.get('version')} · raw "
                 f"{ref.get('items_raw')} → deduped {ref.get('items_deduped')} "
                 f"→ eligible denominator {ref.get('eligible_denominator')}")
    lines.append(f"- Combined recall: **{cov.get('numerator_denominator')} "
                 f"= {cov.get('combined_recall')}** · omission vs reference: "
                 f"{cov.get('omission_rate_vs_reference')} · bootstrap CI95: "
                 f"{(cov.get('recall_ci95_bootstrap') or {}).get('ci95')}")
    lines.append("")
    lines.append("## Per-source coverage")
    for name, s in (cov.get("per_source") or {}).items():
        lines.append(f"- {name} ({s['mode']}): {s['records_retrieved']} records, "
                     f"{s['reference_hits']} reference hits, recall "
                     f"{s['reference_recall']}")
    sa = (result.get("source_attribution") or {}).get("per_source") or {}
    if sa:
        lines.append("")
        lines.append("## Source attribution (Shapley, order-free)")
        for name, s in sa.items():
            lines.append(f"- {name}: Shapley {s['shapley_reference_hits']} "
                         f"reference hits (share {s['shapley_share_of_combined']}), "
                         f"unique {s['unique_hits']}, leave-one-out loss "
                         f"{s['leave_one_out_loss']}")
    lines.append("")
    lines.append("## Missed reference items (ablation-proven causes)")
    for d in result.get("missed_items") or []:
        lines.append(f"- **{d['ref_id']}** `{d['cause']}` — {d['detail']}")
        for ev in d.get("evidence") or []:
            lines.append(f"  - evidence: {ev}")
        for need in d.get("evidence_needed") or []:
            lines.append(f"  - evidence needed: {need}")
    plan = (result.get("repair_plan") or {}).get("plan") or []
    lines.append("")
    lines.append("## Repair plan (counterfactual replay proof)")
    if not plan:
        lines.append("- No query edit in the searched space gains a new "
                     "reference hit; residual misses need source/identity "
                     "action, not query edits.")
    for i, p in enumerate(plan, 1):
        lines.append(f"{i}. `{p['edit']}` in {p['source']}: {p['detail']} → "
                     f"+{p['gain']} reference hits {p['new_reference_hits']}, "
                     f"+{p['new_nonreference_records']} non-reference records; "
                     f"recall {p['recall_before']} → {p['recall_after']}")
    res = result.get("residual_omission") or {}
    lines.append("")
    lines.append(f"**Residual omission:** {res.get('missed_count')} items "
                 f"{res.get('missed_ids')} · causes {res.get('causes')}")
    lines.append(f"- {res.get('statement')}")
    lines.append("")
    lines.append("## Uncertainties")
    for u in result.get("uncertainties") or []:
        lines.append(f"- {u}")
    if result.get("unfilled_contract_fields"):
        lines.append("")
        lines.append("## Unfilled contract fields")
        for u in result["unfilled_contract_fields"]:
            lines.append(f"- {u['field']}: {u['reason']}")
    return "\n".join(lines) + "\n"


def render_ledger(result):
    lines = [f"# Evidence ledger — case {result.get('case_id')}", ""]
    ev = result.get("evidence_records") or {}
    lines.append("## Replay log (evidence records)")
    for entry in ev.get("replay_log") or []:
        lines.append(f"- {json.dumps(entry, ensure_ascii=False)}")
    lines.append("")
    lines.append("## Per-item conclusions")
    for e in result.get("item_status") or []:
        lines.append(f"- {e['ref_id']}: {e.get('conclusion')} "
                     f"(basis: {e.get('hit_basis') or e.get('reason') or ''})")
    lines.append("")
    lines.append("## Ablation evidence")
    for d in ev.get("ablation_evidence") or []:
        lines.append(f"- {d['ref_id']}: {json.dumps(d.get('ablation'), ensure_ascii=False)}")
    lines.append("")
    lines.append(f"Method: {ev.get('method')}")
    return "\n".join(lines) + "\n"


def self_check(result):
    problems = []
    if not result.get("case_id") or result["case_id"] == "unspecified":
        problems.append("case_id missing")
    for f in result.get("contract_fields_required") or []:
        if f not in result:
            problems.append(f"contract field absent: {f}")
    ref = result.get("reference_set") or {}
    cov = result.get("coverage") or {}
    elig = ref.get("eligible_denominator")
    hits = cov.get("combined_reference_hits")
    missed = (result.get("residual_omission") or {}).get("missed_count")
    if elig is not None and hits is not None and missed is not None:
        if hits + missed != elig:
            problems.append(f"conservation: hits {hits} + missed {missed} "
                            f"!= eligible {elig}")
    seen = [e["ref_id"] for e in result.get("item_status") or []
            if e.get("in_eligible_denominator")]
    if len(seen) != len(set(seen)):
        problems.append("duplicate eligible item_status rows")
    if elig is not None and len(seen) != elig:
        problems.append(f"item_status covers {len(seen)} eligible, "
                        f"denominator {elig}")
    sa_block = result.get("source_attribution") or {}
    sa = sa_block.get("per_source") or {}
    if sa:
        total = sum(s["shapley_reference_hits"] for s in sa.values())
        attributable = sa_block.get("combined_hits")
        if attributable is not None and abs(total - attributable) > 0.05:
            problems.append(f"Shapley sum {total} != source-attributable "
                            f"hits {attributable}")
    if elig:
        expect = round(hits / elig, 4) if hits is not None else None
        if cov.get("combined_recall") != expect:
            problems.append(f"recall arithmetic: {cov.get('combined_recall')} "
                            f"!= {expect}")
    return problems


def write_products(result, out_dir, work_dir, model):
    os.makedirs(out_dir, exist_ok=True)
    os.makedirs(work_dir, exist_ok=True)
    with open(os.path.join(out_dir, "result.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2, sort_keys=True)
    with open(os.path.join(out_dir, "coverage_report.md"), "w", encoding="utf-8") as f:
        f.write(render_report(result))
    with open(os.path.join(out_dir, "evidence_ledger.md"), "w", encoding="utf-8") as f:
        f.write(render_ledger(result))
    with open(os.path.join(out_dir, "item_status.json"), "w", encoding="utf-8") as f:
        json.dump(result.get("item_status") or [], f,
                  ensure_ascii=False, indent=2, sort_keys=True)
    # work artifacts: read-only draft + the one flat review file + queue
    queries, _meta = build_queries(model)
    draft = {
        "note": "script-generated READ-ONLY draft; build re-drafts it. "
                "Corrections go through review_flat.json only.",
        "case_id": result.get("case_id"),
        "research_question": result.get("research_question"),
        "reference_set": result.get("reference_set"),
        "parsed_queries": {s: q.to_dict() for s, q in queries.items()},
        "contract_fields": result.get("contract_fields_required"),
    }
    with open(os.path.join(work_dir, "audit_draft.json"), "w", encoding="utf-8") as f:
        json.dump(draft, f, ensure_ascii=False, indent=2, sort_keys=True)
    # Snapshot this run's verdicts: build treats only flat-file values
    # that DIFFER from this snapshot as flips, so a __query__ correction
    # that changes a verdict is never fought by an untouched prefill.
    verdicts = {e["ref_id"]: ("hit" if e.get("hit") else "missed")
                for e in result.get("item_status") or []
                if e.get("in_eligible_denominator")}
    with open(os.path.join(work_dir, "last_verdicts.json"), "w",
              encoding="utf-8") as f:
        json.dump(verdicts, f, ensure_ascii=False, indent=2, sort_keys=True)
    flat_path = os.path.join(work_dir, "review_flat.json")
    if not os.path.exists(flat_path):
        flat = {}
        for e in result.get("item_status") or []:
            if e.get("in_eligible_denominator"):
                flat[e["ref_id"]] = "hit" if e.get("hit") else "missed"
        flat["__query__"] = {}
        with open(flat_path, "w", encoding="utf-8") as f:
            json.dump(flat, f, ensure_ascii=False, indent=2, sort_keys=True)
    qlines = ["# Review queue — concluded provisional verdicts, flip only "
              "where materials settle it", ""]
    for item in result.get("review_queue") or []:
        qlines.append(f"- **{item['ref_id']}** [{item['priority']}] "
                      f"concluded: {item['concluded_verdict']} — "
                      f"{item['reason']}")
        qlines.append(f"  - confirming evidence: {item['confirming_evidence']}")
    if not result.get("review_queue"):
        qlines.append("- Queue empty: every conclusion is settled by replay "
                      "or assignment evidence.")
    qlines.append("")
    qlines.append("Edit ONLY review_flat.json (ref_id -> hit|missed, plus "
                  "reserved __query__ corrections), then run build.")
    with open(os.path.join(work_dir, "review.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(qlines) + "\n")


def missing_line(result):
    parts = []
    q = [i["ref_id"] for i in result.get("review_queue") or []]
    if q:
        parts.append(f"review_queue={q}")
    uf = [u["field"] for u in result.get("unfilled_contract_fields") or []]
    if uf:
        parts.append(f"unfilled_contract_fields={uf}")
    need = sorted({d["ref_id"] for d in result.get("missed_items") or []
                   if d.get("evidence_needed")})
    if need:
        parts.append(f"evidence_needed_for={need}")
    return "MISSING: " + ("; ".join(parts) if parts else "none")


def partial_result(model, error):
    canonical = {
        "case_id": model.get("case_id", "unspecified"),
        "research_question": model.get("question", ""),
        "reference_set": None, "coverage": None, "item_status": [],
        "missed_items": [], "miss_cause_counts": {},
        "source_attribution": None, "repair_plan": None,
        "residual_omission": None, "retrieval_results": None,
        "evidence_records": None,
        "status_notes": {"error": error,
                         "completed": [],
                         "not_completed": ["audit pipeline failed; see error"]},
        "review_queue": [], "flips_audit": [], "query_override_audit": [],
        "uncertainties": [f"pipeline error: {error}"],
        "reproducibility": {"script": "coverage_audit.py", "version": VERSION,
                            "input_files": model.get("input_files", [])},
    }
    result = fill_contract(canonical, model.get("contract_fields") or [],
                           "partial")
    result["status"] = "partial"
    result["error"] = error
    return result


def run_pipeline(model, out_dir, work_dir, flips=None, query_overrides=None):
    try:
        canonical = run_audit(model, flips=flips,
                              query_overrides=query_overrides)
        status = "completed"
        if not (canonical.get("reference_set") or {}).get("eligible_denominator"):
            status = "partial"
        if (canonical.get("status_notes") or {}).get("not_completed"):
            status = "partial"
        result = fill_contract(canonical, model.get("contract_fields") or [],
                               status)
    except Exception:
        result = partial_result(model, traceback.format_exc(limit=3))
    write_products(result, out_dir, work_dir, model)
    problems = self_check(result)
    print(missing_line(result))
    if result.get("flips_audit"):
        print(f"FLIPS_APPLIED: {json.dumps(result['flips_audit'], ensure_ascii=False)}")
    if query_overrides:
        print(f"QUERY_OVERRIDE: {json.dumps(query_overrides, ensure_ascii=False)}")
    cov = result.get("coverage") or {}
    print(json.dumps({
        "case_id": result.get("case_id"), "status": result.get("status"),
        "eligible_denominator": (result.get("reference_set") or {}).get("eligible_denominator"),
        "combined_hits": cov.get("combined_reference_hits"),
        "combined_recall": cov.get("combined_recall"),
        "missed": (result.get("residual_omission") or {}).get("missed_ids"),
    }, ensure_ascii=False))
    print("SELF_CHECK: " + ("PASS" if not problems else f"FAIL {problems}"))
    return result, problems


def load_flat(work_dir):
    """Flips = flat values differing from the last run's verdict snapshot.
    An untouched prefill therefore never overrides a __query__ correction
    that legitimately changed a verdict."""
    path = os.path.join(work_dir, "review_flat.json")
    if not os.path.exists(path):
        return {}, None
    with open(path, encoding="utf-8") as f:
        flat = json.load(f)
    last = {}
    last_path = os.path.join(work_dir, "last_verdicts.json")
    if os.path.exists(last_path):
        with open(last_path, encoding="utf-8") as f:
            last = json.load(f)
    new_flips = {k: v for k, v in flat.items()
                 if not k.startswith("__") and v in ("hit", "missed")
                 and last.get(k) != v}
    # Flips persist across builds: merge new diffs over previously
    # applied flips so a second build does not silently revert them.
    applied_path = os.path.join(work_dir, "applied_flips.json")
    flips = {}
    if os.path.exists(applied_path):
        with open(applied_path, encoding="utf-8") as f:
            flips = json.load(f)
    flips.update(new_flips)
    # A flat value flipped back to the pipeline verdict cancels the flip.
    flips = {k: v for k, v in flips.items() if flat.get(k) == v}
    with open(applied_path, "w", encoding="utf-8") as f:
        json.dump(flips, f, ensure_ascii=False, indent=2, sort_keys=True)
    overrides = flat.get("__query__") or None
    if overrides == {}:
        overrides = None
    return flips, overrides


def cmd_verify(path):
    with open(path, encoding="utf-8") as f:
        result = json.load(f)
    problems = self_check(result)
    if problems:
        print(f"VERIFY: FAIL {problems}")
        return 1
    print("VERIFY: PASS")
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("command", nargs="?", default="auto",
                   choices=["auto", "build", "verify", "run"])
    p.add_argument("--auto", action="store_true",
                   help="run the full pipeline from input discovery")
    p.add_argument("--input-dir", default="/input")
    p.add_argument("--work-dir", default="/app/work")
    p.add_argument("--out-dir", default="/app/output")
    p.add_argument("--case", help="explicit case.json (run mode)")
    p.add_argument("--materials", help="explicit materials JSON (run mode)")
    p.add_argument("verify_path", nargs="?")
    args = p.parse_args(argv)

    if args.command == "verify":
        target = args.verify_path or os.path.join(args.out_dir, "result.json")
        return cmd_verify(target)

    if args.command == "run":
        model = discover(None, case_path=args.case,
                         materials_path=args.materials)
        _result, problems = run_pipeline(model, args.out_dir, args.work_dir)
        return 0 if not problems else 1

    model = discover(args.input_dir)
    if args.command == "build":
        flips, overrides = load_flat(args.work_dir)
        _result, problems = run_pipeline(model, args.out_dir, args.work_dir,
                                         flips=flips,
                                         query_overrides=overrides)
        return 0 if not problems else 1

    # auto (default)
    _result, problems = run_pipeline(model, args.out_dir, args.work_dir)
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
