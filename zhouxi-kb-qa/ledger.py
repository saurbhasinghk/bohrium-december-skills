#!/usr/bin/env python3
"""ledger.py — corpus inventory, version graph, chunking for zhouxi-kb-qa.

Six-dimension inventory (type / metadata / hierarchy / duplicates /
versions / permissions+provenance), version chains with searchable-latest
fallback, stable chunk anchors with locators, decimal-safe sentence
splitting that keeps short CJK sentences.
"""
import hashlib
import os
import re
import stat as statmod

import mine

SENT_SPLIT = re.compile(r"(?<=[。！？!?])\s*|(?<=\.)\s+(?=[A-Z0-9\u4e00-\u9fff])|(?<=[；;])\s*|\n+")
VERSION_PATTERNS = [
    re.compile(r"(?i)[_\-\s]?v(\d+)(?:[_\-\s]?(?:final|rev|修正|终版))?$"),
    re.compile(r"第(\d+)版$"),
    re.compile(r"(?i)[_\-\s]version[_\-\s]?(\d+)$"),
    re.compile(r"\((\d+)\)$"),
    re.compile(r"[_\-\s](\d{1,3})$"),
]


def norm_ws(text):
    return re.sub(r"\s+", " ", text or "").strip()


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def normalized_hash(text):
    t = re.sub(r"[^0-9A-Za-z\u4e00-\u9fff]+", "", (text or "").lower())
    return hashlib.sha256(t.encode("utf-8")).hexdigest()


def parse_version(stem):
    """Return (base, version_int_or_None). Handles protocol_v2,
    protocol_v2_final, 协议第2版, 协议v2, name (2)."""
    s = stem
    m = re.search(r"第(\d+)版$", s)
    if m:
        return s[:m.start()].rstrip("_- "), int(m.group(1))
    m = re.search(r"(?i)(?:^|(?<=[\u4e00-\u9fff])|[\s_\-])v(\d+)(?:[\s_\-]?(?:final|rev\d*|终版|修正版?|修订版?|更新版?))?$", s)
    if m:
        return s[:m.start()].rstrip("_- "), int(m.group(1))
    m = re.search(r"(?i)[\s_\-]version[\s_\-]?(\d+)$", s)
    if m:
        return s[:m.start()].rstrip("_- "), int(m.group(1))
    m = re.search(r"\((\d+)\)$", s)
    if m:
        return s[:m.start()].rstrip("_- "), int(m.group(1))
    return s, None


def split_sentences(text):
    text = (text or "").replace("\r\n", "\n")
    parts = []
    for chunk in SENT_SPLIT.split(text):
        s = norm_ws(chunk)
        if not s:
            continue
        # keep short CJK/digit sentences; drop only tiny ASCII fragments
        if len(s) < 3:
            continue
        if len(s) < 8 and not re.search(r"[\u4e00-\u9fff0-9]", s):
            continue
        parts.append(s)
    return parts


def _metadata_from_text(text, meta):
    out = dict(meta or {})
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    if "title" not in out:
        for ln in lines[:5]:
            if ln.startswith("#"):
                out["title"] = ln.lstrip("# ").strip()
                out["title_source"] = "heading"
                break
        else:
            if lines:
                out["title"] = lines[0][:120]
                out["title_source"] = "first_line"
    if "date" not in out:
        m = re.search(r"(20\d{2})[-/年](\d{1,2})[-/月](\d{1,2})", text or "")
        if m:
            out["date"] = "%s-%02d-%02d" % (m.group(1), int(m.group(2)), int(m.group(3)))
            out["date_source"] = "text"
    if "author" not in out:
        m = re.search(r"(?i)(?:author|作者|编制)[:：]\s*([^\n,，;；]{2,40})", text or "")
        if m:
            out["author"] = m.group(1).strip()
            out["author_source"] = "text"
    return out


def _chunk_segments(doc_id, segments):
    chunks = []
    n = 0
    for locator, text in segments:
        # paragraph-level chunking; keep heading context for short chunks
        paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
        heading = ""
        for para in paras:
            lines = [ln.strip() for ln in para.splitlines() if ln.strip()]
            body_lines = []
            for ln in lines:
                if ln.startswith("#"):
                    heading = ln.lstrip("# ").strip()
                else:
                    body_lines.append(ln)
            body = norm_ws(" ".join(body_lines)) if body_lines else norm_ws(para)
            if not body:
                continue
            n += 1
            loc = dict(locator)
            # every chunk carries a locator: paragraph ordinal at minimum,
            # so citations always resolve to a place in the file
            loc.setdefault("paragraph", n)
            if heading:
                loc["heading"] = heading
            chunks.append({
                "anchor": "%s#p%03d" % (doc_id, n),
                "doc_id": doc_id,
                "text": body,
                "heading": heading,
                "locator": loc,
                "sentences": split_sentences(body),
            })
    return chunks


def _normalize_manifest(manifest):
    """Accept dict form {files:{rel:{...}}, aliases:{}, notes:[]} or list form."""
    files_meta, aliases, notes = {}, {}, []
    if isinstance(manifest, dict):
        files_meta = manifest.get("files") or manifest.get("documents") or {}
        if isinstance(files_meta, list):
            files_meta = {f.get("path") or f.get("file") or "": f for f in files_meta if isinstance(f, dict)}
        aliases = manifest.get("aliases") or {}
        notes = manifest.get("notes") or manifest.get("version_notes") or []
    elif isinstance(manifest, list):
        files_meta = {f.get("path") or f.get("file") or "": f for f in manifest if isinstance(f, dict)}
    return files_meta, aliases, notes


def _meta_for(rel, base, files_meta):
    norm = {}
    for k, v in (files_meta or {}).items():
        if isinstance(v, dict):
            norm[str(k).replace("\\", "/").lstrip("./")] = v
    for key in (rel, base, str(rel).replace("\\", "/")):
        if key in norm:
            return dict(norm[key])
        if key in (files_meta or {}) and isinstance(files_meta[key], dict):
            return dict(files_meta[key])
    return {}


def build_ledger(input_dir, corpus_files, manifest=None, recovered_map=None):
    """corpus_files: list of absolute paths. recovered_map: relpath -> text."""
    files_meta, aliases, notes = _normalize_manifest(manifest)
    recovered_map = recovered_map or {}
    docs = []
    operations = []
    seen_ids = {}
    for abspath in sorted(corpus_files):
        rel = os.path.relpath(abspath, input_dir)
        base = os.path.basename(abspath)
        stem = os.path.splitext(base)[0]
        doc_id = stem
        if doc_id in seen_ids:
            seen_ids[doc_id] += 1
            doc_id = "%s__%d" % (stem, seen_ids[doc_id])
        else:
            seen_ids[doc_id] = 1
        doc = {
            "doc_id": doc_id,
            "path": rel,
            "directory": os.path.dirname(rel) or ".",
            "file_type": os.path.splitext(base)[1].lstrip(".").lower() or "unknown",
            "status": "unreadable",
            "chunks": [],
        }
        try:
            st = os.stat(abspath)
            doc["size_bytes"] = st.st_size
            doc["permissions"] = oct(statmod.S_IMODE(st.st_mode))
            doc["readable"] = bool(st.st_mode & statmod.S_IRUSR)
            with open(abspath, "rb") as fh:
                data = fh.read()
            doc["sha256"] = sha256_bytes(data)
        except PermissionError:
            doc["status"] = "permission_denied"
            doc["sha256"] = None
            doc["recovery"] = "grant read permission or supply recovered text; access controls are never bypassed"
            docs.append(doc)
            continue
        except OSError as exc:
            doc["status"] = "error:%s" % type(exc).__name__
            doc["sha256"] = None
            docs.append(doc)
            continue
        meta = _meta_for(rel, base, files_meta)
        doc["provenance"] = meta.get("provenance") or meta.get("source") or "input corpus"
        segments, status = mine.extract_segments(rel, data)
        doc["status"] = status
        if rel in recovered_map:
            rtext = recovered_map[rel]
            segments = [({"recovered": True}, rtext)]
            doc["status"] = "indexed"
            doc["recovered"] = True
            operations.append({
                "type": "text_recovered", "doc_id": doc_id, "path": rel,
                "before_status": status, "after_status": "indexed",
                "recovered_sha256": sha256_bytes(rtext.encode("utf-8")),
            })
            operations.append({"type": "index_rebuilt", "doc_id": doc_id, "path": rel})
        if segments:
            full_text = "\n\n".join(t for _, t in segments)
            doc["chunks"] = _chunk_segments(doc_id, segments)
            # duplicate detection keys on body sentences, not headings:
            # the same content under a different title is still one
            # piece of evidence, not two independent sources
            body_text = "\n".join(sent for ch in doc["chunks"] for sent in ch["sentences"])
            doc["normalized_hash"] = normalized_hash(body_text or full_text)
            doc["metadata"] = _metadata_from_text(full_text, meta)
        else:
            doc["metadata"] = _metadata_from_text("", meta)
            doc["recovery"] = ("supply extracted text under recovered/ or run OCR; "
                               "file stays a named coverage gap until then")
        base_name, version = parse_version(stem)
        doc["version_base"] = meta.get("version_base") or base_name
        mv = meta.get("version", version)
        if mv is not None:
            try:
                mv = int(mv)
            except Exception:
                mv = version
        doc["version"] = mv
        docs.append(doc)

    # duplicates: exact sha + normalized-text near duplicates
    by_sha, by_norm = {}, {}
    for d in docs:
        if d.get("sha256"):
            by_sha.setdefault(d["sha256"], []).append(d)
        if d.get("normalized_hash"):
            by_norm.setdefault(d["normalized_hash"], []).append(d)
    dup_groups = []
    for kind, groups in (("exact", by_sha), ("normalized_text", by_norm)):
        for h, members in groups.items():
            if len(members) < 2:
                continue
            members_sorted = sorted(members, key=lambda d: (-(d.get("version") or 0), d["path"]))
            canonical = members_sorted[0]
            for m in members_sorted[1:]:
                if not m.get("duplicate_of"):
                    m["duplicate_of"] = canonical["doc_id"]
            dup_groups.append({"kind": kind, "hash": h,
                               "canonical": canonical["doc_id"],
                               "members": [m["doc_id"] for m in members_sorted]})
    # searchable-canonical rule: a duplicate is excluded only while its
    # canonical copy is actually searchable; otherwise the duplicate is searched.
    by_id = {d["doc_id"]: d for d in docs}
    for d in docs:
        d["searchable"] = d["status"] == "indexed" and bool(d["chunks"])
        if d.get("duplicate_of"):
            canon = by_id.get(d["duplicate_of"])
            d["excluded_as_duplicate"] = bool(canon and canon["status"] == "indexed" and canon["chunks"])
            if d["excluded_as_duplicate"]:
                d["searchable"] = False

    # version chains
    chains = {}
    for d in docs:
        if d.get("version") is not None:
            chains.setdefault(d["version_base"], []).append(d)
    version_relations = []
    supersession = []
    for base_name, members in chains.items():
        members_sorted = sorted(members, key=lambda d: (d["version"], d["path"]))
        if len(members_sorted) < 2:
            continue
        latest = members_sorted[-1]
        readable = [m for m in members_sorted if m["status"] == "indexed" and m["chunks"]]
        searchable_latest = readable[-1] if readable else None
        for m in members_sorted:
            m["is_latest"] = m is latest
            m["is_searchable_latest"] = searchable_latest is not None and m is searchable_latest
            m["superseded"] = m is not latest
        for prev, cur in zip(members_sorted, members_sorted[1:]):
            supersession.append({"supersedes": cur["doc_id"], "superseded": prev["doc_id"],
                                 "base": base_name})
        version_relations.append({
            "base": base_name,
            "chain": [{"doc_id": m["doc_id"], "version": m["version"], "status": m["status"]} for m in members_sorted],
            "latest": latest["doc_id"],
            "searchable_latest": searchable_latest["doc_id"] if searchable_latest else None,
            "latest_unreadable": latest["status"] != "indexed",
        })
    # manifest notes -> supersession edges / conflicts
    note_conflicts = []
    note_edges = []
    for note in notes if isinstance(notes, list) else []:
        text = note if isinstance(note, str) else str(note.get("text", ""))
        m = re.search(r"(\S+)\s+(?:supersedes|replaces|替代|取代)\s+(\S+)", text, re.I)
        if m:
            edge = {"supersedes": m.group(1), "superseded": m.group(2), "source": "manifest_note", "note": text}
            supersession.append(edge)
            note_edges.append(edge)

    def _resolve_doc(name):
        if not name:
            return None
        name = str(name).strip().strip(",，。;；")
        for d in docs:
            stem = os.path.splitext(os.path.basename(d["path"]))[0]
            if name in (d["doc_id"], d["path"], os.path.basename(d["path"]), stem):
                return d
        low = name.lower()
        for d in docs:
            stem = os.path.splitext(os.path.basename(d["path"]))[0]
            if low in (d["doc_id"].lower(), stem.lower(), os.path.basename(d["path"]).lower()):
                return d
        return None

    def _searchable(d):
        return d["status"] == "indexed" and bool(d["chunks"])

    # apply note supersession: the superseded file leaves the searchable
    # latest set (mutual supersession is a recorded conflict, not applied)
    pair_set = {(e["supersedes"], e["superseded"]) for e in note_edges}
    for e in note_edges:
        if (e["superseded"], e["supersedes"]) in pair_set:
            note_conflicts.append({"type": "mutual_supersession", "note": e["note"],
                                    "disposition": "both sides presented; no silent pick"})
            continue
        newer, older = _resolve_doc(e["supersedes"]), _resolve_doc(e["superseded"])
        if not newer or not older or newer is older:
            continue
        older["superseded"] = True
        older["is_latest"] = False
        # searchable-latest fallback: if the newer file is unreadable the
        # older one stays searchable but answers provisionally
        older["is_searchable_latest"] = _searchable(older) and not _searchable(newer)
        newer["is_latest"] = True
        newer["is_searchable_latest"] = _searchable(newer)
        operations.append({"type": "supersession_applied", "supersedes": newer["doc_id"],
                           "superseded": older["doc_id"], "source": "manifest_note"})
        if not any(newer["doc_id"] in [c["doc_id"] for c in rel["chain"]] and
                   older["doc_id"] in [c["doc_id"] for c in rel["chain"]] for rel in version_relations):
            version_relations.append({
                "base": newer.get("version_base") or newer["doc_id"],
                "chain": [{"doc_id": older["doc_id"], "version": older.get("version"), "status": older["status"]},
                          {"doc_id": newer["doc_id"], "version": newer.get("version"), "status": newer["status"]}],
                "latest": newer["doc_id"],
                "searchable_latest": (newer["doc_id"] if _searchable(newer)
                                      else (older["doc_id"] if _searchable(older) else None)),
                "latest_unreadable": newer["status"] != "indexed",
                "source": "manifest_note",
            })
    # apply alias decisions: the alias target governs current-value
    # questions; same-base version siblings become history
    if isinstance(aliases, dict):
        for alias_name, target in aliases.items():
            tdoc = _resolve_doc(target)
            if not tdoc:
                operations.append({"type": "alias_unresolved", "alias": alias_name, "target": str(target)})
                continue
            tdoc["alias_target"] = True
            tdoc["is_latest"] = True
            if _searchable(tdoc):
                tdoc["is_searchable_latest"] = True
            for d in docs:
                if d is not tdoc and d.get("version") is not None and \
                        d.get("version_base") == tdoc.get("version_base") and d.get("version") != tdoc.get("version"):
                    d["superseded"] = True
                    d["is_latest"] = False
                    d["is_searchable_latest"] = False
            operations.append({"type": "alias_applied", "alias": alias_name, "target": tdoc["doc_id"]})
    # version diffs: numeric facts changed between chain neighbours (filled by graph later if needed)
    hierarchy = {}
    for d in docs:
        hierarchy.setdefault(d["directory"], []).append(d["doc_id"])
    ledger = {
        "documents": docs,
        "duplicate_groups": dup_groups,
        "version_relations": version_relations,
        "supersession_edges": supersession,
        "aliases": aliases if isinstance(aliases, dict) else {},
        "operations": operations,
        "directory_hierarchy": hierarchy,
        "note_conflicts": note_conflicts,
        "six_dimensions": {
            "file_types": sorted({d["file_type"] for d in docs}),
            "metadata_fields": sorted({k for d in docs for k in (d.get("metadata") or {}).keys()}),
            "directory_hierarchy": hierarchy,
            "duplicate_groups": len(dup_groups),
            "version_chains": len(version_relations),
            "permissions_and_provenance": [
                {"doc_id": d["doc_id"], "permissions": d.get("permissions"),
                 "provenance": d.get("provenance"), "readable": d.get("readable")} for d in docs],
        },
    }
    return ledger


def resolve_alias(ledger, name):
    aliases = ledger.get("aliases") or {}
    if name in aliases:
        target = aliases[name]
        for d in ledger["documents"]:
            if d["doc_id"] == target or d["path"] == target or os.path.basename(d["path"]) == target:
                return d
    low = (name or "").lower()
    for d in ledger["documents"]:
        if d["doc_id"].lower() == low or d["path"].lower() == low:
            return d
    return None
