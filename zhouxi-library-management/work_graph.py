#!/usr/bin/env python3
"""Work graph: logical-work fingerprinting, version DAG, alias resolution,
orphan detection, and the retrieval index that answers search questions.

The organising unit is the *logical work* (a manuscript, a dataset, a
figure set), not the folder a file happened to sit in and not its project
label. Files join a work by fingerprint evidence; inside a work they form
a version DAG whose edges carry their evidence (administrative note >
explicit version number > final marker > mtime). A PDF exported from a
DOCX is a derivation edge, not a version. Every file receives exactly one
concluded disposition; there is no pending bucket.
"""
import os
import re
from collections import defaultdict

from vault_scan import parse_name_markers, slugify_tokens

# Format families: same work + same family = version candidates;
# same work + different family = derivation (e.g. docx -> pdf export).
FAMILIES = {
    "manuscript": {".docx", ".doc", ".md", ".tex", ".rtf", ".odt", ".txt"},
    "rendered": {".pdf"},
    "data": {".csv", ".tsv", ".xlsx", ".xls", ".xy", ".dat", ".json", ".jsonl"},
    "figure": {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".svg", ".gif"},
    "code": {".py", ".r", ".m", ".ipynb", ".sh"},
    "archive": {".zip", ".tar", ".gz"},
}
EXT_FAMILY = {ext: fam for fam, exts in FAMILIES.items() for ext in exts}

ROLE_BY_FAMILY = {
    "manuscript": "manuscript", "rendered": "rendered-copy", "data": "dataset",
    "figure": "figure", "code": "code", "archive": "archive",
}


def family_of(ext):
    return EXT_FAMILY.get((ext or "").lower(), "other")


def family_of_record(record):
    """Format family from sniffed content kind first, extension second.

    A .pdf whose bytes are plain text is a manuscript, not a rendered
    derivation; a .md whose bytes start %PDF- is rendered. Magic-byte
    kinds override the extension family; plain-text bytes override an
    extension that claims a binary family. Inventory-only records (no
    bytes sniffed) keep the extension family.
    """
    kind = record.get("kind")
    extfam = family_of(record.get("ext"))
    if kind == "pdf":
        return "rendered"
    if kind in ("png", "jpg", "gif"):
        return "figure"
    if kind == "gzip":
        return "archive"
    if kind == "zip-or-office":
        return extfam if extfam in ("manuscript", "data", "archive") else "archive"
    if kind == "text" and extfam in ("rendered", "figure", "archive"):
        return "manuscript"
    return extfam


def work_fingerprint(record):
    """Stable logical-work key from marker-stripped name tokens.

    Years stay in the key (annual reports are different works). A leading
    date token (yyyymmdd / yyyy-mm-dd pieces) is dropped so a dated export
    still joins its work.
    """
    name = record.get("repaired_name") or record.get("name") or os.path.basename(record["rel_path"])
    info = parse_name_markers(name)
    tokens = [t for t in info["base_tokens"]
              if not re.fullmatch(r"(19|20)\d{6}", t)]
    key = slugify_tokens(tokens)
    return key, info


def _admin_edges(admin_notes, by_rel):
    """Parse supersedes/current statements from administrative notes.

    Accepts dicts ({file, supersedes, current, note}) and free-text lines
    in Chinese or English. Returns (supersedes_pairs, current_votes, log).
    Matching is by exact rel_path first, then unique basename.
    """
    pairs, votes, log = [], {}, []
    basenames = defaultdict(list)
    for rel in by_rel:
        basenames[os.path.basename(rel)].append(rel)

    def resolve(ref):
        ref = str(ref or "").strip().strip("`'\"").rstrip("。.,;；:：")
        if ref in by_rel:
            return ref
        cands = basenames.get(os.path.basename(ref), [])
        return cands[0] if len(cands) == 1 else None

    for note in admin_notes or []:
        if isinstance(note, dict):
            f = resolve(note.get("file") or note.get("path") or "")
            sup = resolve(note.get("supersedes") or "")
            if f and sup:
                pairs.append((f, sup, "admin-note-dict"))
                log.append(f"admin: {f} supersedes {sup}")
            if f and note.get("current"):
                votes[f] = votes.get(f, 0) + 2
            text = str(note.get("note") or "")
        else:
            text = str(note)
        if not text:
            continue
        # finditer, not search: one task.md / note may carry several
        # supersedes statements; every one is evidence.
        for m in re.finditer(r"([^\s,;，；]+)\s*(?:supersedes|replaces|替代|取代)\s*([^\s,;，；]+)", text):
            a, b = resolve(m.group(1)), resolve(m.group(2))
            if a and b:
                pairs.append((a, b, "admin-note-text"))
                log.append(f"admin: {a} supersedes {b}")
        for m in re.finditer(
                r"(?:current version is|current|现行版是|现行版本是|现行|以)\s*[:：]?\s*"
                r"([^\s,;，；]+?)(?:为准|为现行版)?(?=[\s,;，；。]|$)", text):
            a = resolve(m.group(1))
            if a:
                votes[a] = votes.get(a, 0) + 2
                log.append(f"admin: current vote {a}")
    return pairs, votes, log


def build_graph(records, metadata_by_rel, admin_notes, aliases):
    """Group records into works; build version DAGs; conclude dispositions.

    records: scan records (real or inventory-only). metadata_by_rel:
    rel_path -> provided metadata dict. aliases: alias -> rel_path.
    Returns (works, dispositions, edges, alias_resolution, orphans, log).
    """
    log = []
    by_rel = {r["rel_path"]: r for r in records}
    pairs, votes, admin_log = _admin_edges(admin_notes, by_rel)
    log.extend(admin_log)
    admin_supersedes = defaultdict(set)
    for a, b, _basis in pairs:
        admin_supersedes[a].add(b)

    # --- group into works by fingerprint -----------------------------------
    works_map = defaultdict(list)
    rec_info = {}
    for r in records:
        key, info = work_fingerprint(r)
        rec_info[r["rel_path"]] = info
        works_map[key].append(r)

    # Exact-duplicate groups by content hash (real bytes beat provided).
    by_hash = defaultdict(list)
    for r in records:
        if r.get("sha256"):
            by_hash[r["sha256"]].append(r["rel_path"])
    dup_of = {}
    for h, rels in by_hash.items():
        if len(rels) > 1:
            def canon_rank(rel):
                info = parse_name_markers(os.path.basename(rel))
                return (1 if info["is_copy"] else 0,
                        1 if "backup" in rel.lower() or "备份" in rel else 0,
                        len(rel), rel)
            canonical = sorted(rels, key=canon_rank)[0]
            for rel in rels:
                if rel != canonical:
                    dup_of[rel] = canonical

    works, dispositions, edges = {}, {}, []
    for key in sorted(works_map):
        members = works_map[key]
        # Split by family: versions live inside a family; cross-family
        # members are derivations/assets of the same work.
        fam_groups = defaultdict(list)
        for r in members:
            fam_groups[family_of_record(r)].append(r)
        # Primary family = the one holding the manuscript if present,
        # else the largest group (ties broken by family name, stable).
        primary_fam = "manuscript" if "manuscript" in fam_groups else \
            sorted(fam_groups, key=lambda f: (-len(fam_groups[f]), f))[0]

        def rank(r):
            rel = r["rel_path"]
            info = rec_info[rel]
            return (
                votes.get(rel, 0),                       # admin current vote
                1 if rel in admin_supersedes else 0,     # admin supersedes edge
                info["version"] if info["version"] is not None else -1,
                1 if info["is_final"] else 0,
                r.get("mtime_epoch") or 0,
                rel,
            )

        primary_members = [r for r in fam_groups[primary_fam]
                           if r["rel_path"] not in dup_of]
        ordered = sorted(primary_members, key=rank)
        # An explicit old/backup marker disqualifies a file from heading
        # the DAG when any non-old candidate exists; the old file stays
        # in the chain as history. (Previously the head was demoted to
        # HISTORY after selection, leaving work.current pointing at a
        # history file and the work with no PLACED_CURRENT at all.)
        eligible = [r for r in ordered if not rec_info[r["rel_path"]]["is_old"]]
        pool = eligible or ordered
        current = pool[-1]["rel_path"] if pool else None
        # Admin supersedes edges override ranking contradictions: the head
        # is an admin-edge source that is not itself admin-superseded.
        admin_superseded = {o for olds in admin_supersedes.values() for o in olds}
        chain_set = {r["rel_path"] for r in ordered}
        heads = [r["rel_path"] for r in pool
                 if r["rel_path"] in admin_supersedes
                 and r["rel_path"] not in admin_superseded]
        if heads:
            current = heads[-1]
        chain = [r["rel_path"] for r in ordered]
        for i in range(len(chain) - 1):
            newer, older = chain[i + 1], chain[i]
            basis = "admin-note" if older in admin_supersedes.get(newer, set()) \
                else "version/mtime ranking"
            edges.append({"type": "supersedes", "from": newer, "to": older,
                          "basis": basis, "work": key})
        for a, olds in admin_supersedes.items():
            for old in olds:
                if a in chain and old in chain and not any(
                        e["from"] == a and e["to"] == old for e in edges):
                    edges.append({"type": "supersedes", "from": a, "to": old,
                                  "basis": "admin-note", "work": key})

        work = {
            "work_id": f"W-{abs(hash(key)) % 100000:05d}",
            "fingerprint": key,
            "primary_family": primary_fam,
            "current": current,
            "chain_oldest_to_newest": chain,
            "members": [],
        }
        for r in sorted(members, key=lambda x: x["rel_path"]):
            rel = r["rel_path"]
            fam = family_of_record(r)
            info = rec_info[rel]
            if r.get("is_task_material"):
                disp, why = "TASK_MATERIAL", "case/task input, not library content"
            elif r.get("kind") in ("unreadable", "unreadable-dir", "broken-link"):
                disp, why = "HOLD_UNREADABLE", r.get("error") or "cannot be read"
            elif rel in dup_of:
                disp, why = f"DUPLICATE_OF:{dup_of[rel]}", "identical SHA-256 content"
            elif fam == primary_fam and rel == current:
                disp, why = "PLACED_CURRENT", "head of version DAG"
            elif fam == primary_fam:
                disp, why = "PLACED_HISTORY", "superseded version, retained in history"
            elif fam == "rendered":
                disp, why = "PLACED_ASSET", "rendered derivation of the work"
                edges.append({"type": "derived_from", "from": rel, "to": current,
                              "basis": "same work fingerprint, rendered family", "work": key})
            else:
                disp, why = "PLACED_ASSET", f"{ROLE_BY_FAMILY.get(fam, fam)} asset of the work"
            if info["is_old"] and disp == "PLACED_CURRENT":
                # Reachable only when every primary member is old-marked
                # (head selection already prefers non-old candidates):
                # keep the head concluded as current and say why.
                why = "head of version DAG (old/backup marker noted; no non-old alternative)"
            dispositions[rel] = {"disposition": disp, "reason": why,
                                 "work": key, "family": fam,
                                 "traps_defused": info["traps"]}
            work["members"].append({"rel_path": rel, "disposition": disp,
                                    "family": fam, "sha256": r.get("sha256")})
        works[key] = work

    # --- alias resolution ---------------------------------------------------
    alias_resolution = {}
    for alias, target in (aliases or {}).items():
        rel = target if target in by_rel else None
        if rel is None:
            cands = [p for p in by_rel if os.path.basename(p) == os.path.basename(str(target))]
            rel = cands[0] if len(cands) == 1 else None
        if rel is None:
            alias_resolution[alias] = {"status": "DANGLING", "target": target,
                                       "resolved_to": None,
                                       "note": "alias target not in library; concluded dangling"}
            continue
        disp = dispositions.get(rel, {}).get("disposition", "")
        if disp == "PLACED_HISTORY":
            work = works[dispositions[rel]["work"]]
            alias_resolution[alias] = {"status": "DRIFTED_TO_SUPERSEDED", "target": rel,
                                       "resolved_to": work["current"],
                                       "note": "alias pointed at a superseded version; resolved to current"}
        elif disp.startswith("DUPLICATE_OF:"):
            alias_resolution[alias] = {"status": "POINTS_AT_DUPLICATE", "target": rel,
                                       "resolved_to": disp.split(":", 1)[1],
                                       "note": "alias pointed at a duplicate copy; resolved to canonical"}
        else:
            alias_resolution[alias] = {"status": "OK", "target": rel,
                                       "resolved_to": rel, "note": "alias resolves directly"}

    # --- orphans -------------------------------------------------------------
    # Metadata may key a file by basename or path suffix rather than its
    # full rel_path; resolve keys the same way aliases are resolved so a
    # present file is not falsely concluded MISSING_REFERENCED (and then
    # double-counted as present-but-unrecorded).
    on_disk = set(by_rel.keys())
    referenced = set()
    for key in metadata_by_rel.keys():
        if key in on_disk:
            referenced.add(key)
            continue
        cands = [p for p in on_disk
                 if p.endswith("/" + str(key)) or os.path.basename(p) == os.path.basename(str(key))]
        if len(cands) == 1:
            referenced.add(cands[0])
        else:
            referenced.add(key)
    orphans = {
        "referenced_but_missing": [
            {"rel_path": p, "disposition": "MISSING_REFERENCED",
             "reason": "named in provided metadata/index but no such file in the library"}
            for p in sorted(referenced - on_disk)],
        "present_but_unrecorded": [
            {"rel_path": p, "disposition": dispositions.get(p, {}).get("disposition", "PLACED_ASSET"),
             "reason": "file present with no provided metadata record; indexed from content"}
            for p in sorted(on_disk - referenced)
            if not by_rel[p].get("is_task_material")],
    }
    return works, dispositions, edges, alias_resolution, orphans, log


# --- retrieval ---------------------------------------------------------------
_TOKEN_RE = re.compile(r"[a-z0-9]+|[\u4e00-\u9fff]")


def tokens_of(text):
    return _TOKEN_RE.findall((text or "").lower())


def build_index(records, metadata_by_rel, dispositions):
    index = defaultdict(set)
    docs = {}
    for r in records:
        if r.get("is_task_material"):
            continue  # case.json/task.md contain the questions themselves
        rel = r["rel_path"]
        meta = metadata_by_rel.get(rel, {})
        blob = " ".join([rel, r.get("repaired_name") or "",
                         " ".join(str(v) for v in meta.values()),
                         (r.get("head_text") or "")[:2000]])
        toks = set(tokens_of(blob))
        docs[rel] = {"tokens": sorted(toks), "disposition": dispositions.get(rel, {}).get("disposition")}
        for t in toks:
            index[t].add(rel)
    return {t: sorted(v) for t, v in index.items()}, docs


def answer_questions(questions, records, works, dispositions, edges,
                     alias_resolution, index, docs):
    """Answer each search question from the rebuilt index/graph.

    Every question is concluded: ANSWERED, NO_MATCH (with searched scope),
    or RESOLVED_VIA_CURRENT (ambiguous name settled by the version DAG).
    """
    answers = []
    by_rel = {r["rel_path"]: r for r in records}
    for q in questions or []:
        qtext = q if isinstance(q, str) else str(q.get("question") or q.get("text") or q)
        qid = q.get("id") if isinstance(q, dict) else None
        low = qtext.lower()
        ans = {"question": qtext, "question_id": qid}
        # Alias lookup first: exact alias mention wins.
        hit_alias = next((a for a in alias_resolution if a and a in qtext), None)
        if hit_alias:
            res = alias_resolution[hit_alias]
            ans.update(status="ANSWERED" if res["resolved_to"] else "NO_MATCH",
                       answer=res["resolved_to"], evidence=f"alias {hit_alias!r}: {res['note']}")
            answers.append(ans)
            continue
        # Current-version intent.
        if any(w in low for w in ("current", "latest", "现行", "最新", "当前版本", "which version")):
            qtoks = set(tokens_of(qtext)) - {"current", "latest", "version", "which", "the", "of"}
            best, best_score = None, 0
            for key, work in works.items():
                score = len(qtoks & set(tokens_of(key)))
                if score > best_score:
                    best, best_score = work, score
            if best and best["current"]:
                ans.update(status="ANSWERED", answer=best["current"],
                           evidence=f"head of version DAG for work {best['fingerprint']!r}; "
                                    f"chain={best['chain_oldest_to_newest']}")
            else:
                ans.update(status="NO_MATCH", answer=None,
                           evidence="no work fingerprint matched the question terms")
            answers.append(ans)
            continue
        # Superseded-by intent.
        if any(w in low for w in ("supersed", "replaced", "替代", "被谁")):
            named = next((p for p in by_rel if os.path.basename(p) in qtext or p in qtext), None)
            if named:
                newer = [e["from"] for e in edges if e["type"] == "supersedes" and e["to"] == named]
                ans.update(status="ANSWERED" if newer else "NO_MATCH",
                           answer=newer[0] if newer else None,
                           evidence=f"supersedes edges into {named}: {newer}")
            else:
                ans.update(status="NO_MATCH", answer=None,
                           evidence="question names no file present in the library")
            answers.append(ans)
            continue
        # Generic keyword retrieval over the inverted index.
        qtoks = [t for t in tokens_of(qtext) if len(t) > 1 or "\u4e00" <= t <= "\u9fff"]
        scored = defaultdict(int)
        for t in qtoks:
            for rel in index.get(t, []):
                scored[rel] += 1
        ranked = sorted(scored.items(), key=lambda kv: (-kv[1], kv[0]))
        if ranked:
            top = ranked[0][1]
            hits = [rel for rel, s in ranked if s == top]
            if len(hits) == 1:
                ans.update(status="ANSWERED", answer=hits[0],
                           evidence=f"index match score {top} on terms {qtoks}")
            else:
                currents = [h for h in hits if dispositions.get(h, {}).get("disposition") == "PLACED_CURRENT"]
                pick = currents[0] if currents else hits[0]
                ans.update(status="RESOLVED_VIA_CURRENT", answer=pick,
                           evidence=f"tie among {hits}; settled by version-DAG current pointer")
            ans["also_matched"] = [rel for rel, _s in ranked[:5]]
        else:
            ans.update(status="NO_MATCH", answer=None,
                       evidence=f"searched rebuilt index over {len(docs)} documents; no term matched")
        answers.append(ans)
    return answers
