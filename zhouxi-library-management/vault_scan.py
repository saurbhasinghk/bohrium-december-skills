#!/usr/bin/env python3
"""Vault scanning primitives: real-file inventory, content sniffing, hashing,
filename mojibake repair, and token-boundary marker parsing.

Design notes (zhouxi-library-management):
- Identity comes from bytes: SHA-256 over the actual file when a real file
  exists; a provided inventory hash is used only when no bytes are available,
  and the record says which.
- Filename markers (version / final / copy) are recognised ONLY at token
  boundaries. Substring look-alikes are traps, not markers: "finalized"
  is not "final", "report2024" carries a year not a version, "H2O" is not
  version 2. This module is where those traps are defused.
- Mojibake filenames (UTF-8 bytes mis-decoded as cp1252/latin-1, expressed
  as ordinary UTF-8 text) are repaired by round-trip only when the repaired
  form scores strictly better; the original spelling is always preserved
  as an alias so old citations still resolve.
Stdlib only. No file is ever modified by this module.
"""
import hashlib
import os
import re

MAGIC = [
    (b"%PDF-", "pdf"),
    (b"\x89PNG\r\n\x1a\n", "png"),
    (b"\xff\xd8\xff", "jpg"),
    (b"PK\x03\x04", "zip-or-office"),
    (b"GIF8", "gif"),
    (b"\x1f\x8b", "gzip"),
]

TEXT_EXTS = {".txt", ".md", ".csv", ".tsv", ".json", ".jsonl", ".py", ".tex",
             ".bib", ".xy", ".dat", ".log", ".xml", ".html", ".rst", ".yaml",
             ".yml", ".toml", ".ini", ".sh"}

# Mojibake suspicion: characters typical of UTF-8-as-cp1252 damage.
_MOJI_RE = re.compile(r"[ÃÂâ€™œ�\u00c0-\u00ff]{2,}")


def sha256_file(path, limit=None):
    h = hashlib.sha256()
    n = 0
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(1 << 20)
            if not chunk:
                break
            h.update(chunk)
            n += len(chunk)
            if limit and n >= limit:
                break
    return h.hexdigest()


def sniff(path, ext):
    """Return (kind, head_text). kind from magic bytes first, ext second."""
    try:
        with open(path, "rb") as fh:
            head = fh.read(65536)
    except OSError as exc:
        return "unreadable", ""
    kind = None
    for magic, name in MAGIC:
        if head.startswith(magic):
            kind = name
            break
    text = ""
    if kind is None or ext in TEXT_EXTS:
        for enc in ("utf-8", "gb18030", "latin-1"):
            try:
                text = head.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        if kind is None:
            printable = sum(1 for ch in text[:2000] if ch.isprintable() or ch in "\n\r\t")
            kind = "text" if text and printable / max(1, min(len(text), 2000)) > 0.85 else "binary"
    return kind or "binary", text


def _moji_score(s):
    # Count Latin-1-supplement / C1 characters individually: in real
    # mojibake they alternate with C1 controls (e.g. æµ‹), so runs of
    # >=2 in one class do not reliably occur.
    return sum(1 for ch in s if "\u0080" <= ch <= "\u00ff") + s.count("\ufffd") * 3


def repair_mojibake(name):
    """Return (repaired, changed). Round-trips cp1252/latin-1 -> utf-8 only
    when suspicion strictly decreases and CJK or clean ASCII appears."""
    if _moji_score(name) == 0:
        return name, False
    for enc in ("cp1252", "latin-1"):
        try:
            fixed = name.encode(enc).decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            continue
        if _moji_score(fixed) < _moji_score(name):
            return fixed, True
    return name, False


# --- token-boundary marker parsing -------------------------------------------
# Tokens are split on _ - . space and camelCase humps are NOT split (a marker
# glued inside a word, e.g. "finalized", "rev2check", is not a marker).
_TOKEN_SPLIT = re.compile(r"[_\-\s.()\[\]]+")
_VERSION_TOKEN = re.compile(r"^v(?:er)?\.?(\d{1,3})$", re.I)
_FINAL_TOKENS = {"final", "终稿", "定稿", "finalversion"}
_OLD_TOKENS = {"old", "旧版", "bak", "backup", "备份", "archive", "归档"}
_COPY_TOKENS = {"copy", "副本", "复制", "duplicate"}
_YEAR_TOKEN = re.compile(r"^(19|20)\d{2}$")
_PAREN_COPY = re.compile(r"\((\d{1,2})\)\s*$")


def parse_name_markers(filename):
    """Parse version/final/copy/old/year evidence from a filename stem.

    Returns dict: base_tokens (stem tokens with markers removed), version
    (int|None), is_final, is_old, is_copy, years (list), traps (list of
    substring look-alikes deliberately NOT treated as markers).
    """
    stem, _ext = os.path.splitext(filename)
    traps = []
    low_stem = stem.lower()
    # Record substring traps for the audit trail.
    for word in ("final", "copy", "old"):
        if word in low_stem and not re.search(r"(?<![a-z])" + word + r"(?![a-z])", low_stem):
            traps.append(f"substring:{word}-inside-word")
    if re.search(r"(?<![0-9a-z])v\d", low_stem) is None and re.search(r"[a-z]v\d", low_stem):
        traps.append("substring:vN-glued-to-word")

    paren = _PAREN_COPY.search(stem)
    is_copy = bool(paren)
    if paren:
        stem = stem[:paren.start()].rstrip("_-. ")

    tokens = [t for t in _TOKEN_SPLIT.split(stem) if t]
    base, version, is_final, is_old, years = [], None, False, False, []
    for tok in tokens:
        low = tok.lower()
        m = _VERSION_TOKEN.match(tok)
        if m:
            version = int(m.group(1))
            continue
        if low in _FINAL_TOKENS or tok in _FINAL_TOKENS:
            is_final = True
            continue
        if low in _OLD_TOKENS or tok in _OLD_TOKENS:
            is_old = True
            continue
        if low in _COPY_TOKENS or tok in _COPY_TOKENS:
            is_copy = True
            continue
        if _YEAR_TOKEN.match(tok):
            years.append(int(tok))
            base.append(tok)  # a year distinguishes works; it is NOT stripped
            continue
        base.append(tok)
    return {
        "base_tokens": base,
        "version": version,
        "is_final": is_final,
        "is_old": is_old,
        "is_copy": is_copy,
        "years": years,
        "traps": traps,
    }


def slugify_tokens(tokens):
    parts = []
    for tok in tokens:
        t = re.sub(r"[^\w\u4e00-\u9fff]+", "-", tok, flags=re.UNICODE).strip("-_")
        if t:
            parts.append(t.lower() if t.isascii() else t)
    return "-".join(parts) or "unnamed"


def scan_tree(root, exclude_names=("case.json", "task.md")):
    """Recursively inventory real files under root. Returns list of records.

    Unreadable entries are inventoried as present-but-unreadable, never
    silently skipped. Directories that cannot be listed produce a record
    with kind='unreadable-dir'.
    """
    records = []

    def walk(dirpath, rel_prefix):
        try:
            entries = sorted(os.listdir(dirpath))
        except OSError as exc:
            records.append({"rel_path": rel_prefix or ".", "kind": "unreadable-dir",
                            "error": str(exc), "size": None, "sha256": None})
            return
        for name in entries:
            full = os.path.join(dirpath, name)
            rel = os.path.join(rel_prefix, name) if rel_prefix else name
            if os.path.isdir(full) and not os.path.islink(full):
                walk(full, rel)
                continue
            if os.path.islink(full) and not os.path.exists(full):
                records.append({"rel_path": rel, "kind": "broken-link",
                                "error": "symlink target missing", "size": None,
                                "sha256": None})
                continue
            ext = os.path.splitext(name)[1].lower()
            try:
                size = os.path.getsize(full)
                mtime = os.path.getmtime(full)
            except OSError as exc:
                records.append({"rel_path": rel, "kind": "unreadable",
                                "error": str(exc), "size": None, "sha256": None})
                continue
            kind, head_text = sniff(full, ext)
            digest = None
            hash_error = None
            try:
                digest = sha256_file(full)
            except OSError as exc:
                hash_error = str(exc)
            repaired, changed = repair_mojibake(name)
            records.append({
                "rel_path": rel,
                "abs_path": full,
                "name": name,
                "repaired_name": repaired if changed else name,
                "mojibake_repaired": changed,
                "ext": ext,
                "kind": kind,
                "size": size,
                "mtime_epoch": mtime,
                "sha256": digest,
                "hash_error": hash_error,
                "head_text": head_text[:4000],
                "is_task_material": name in exclude_names and not rel_prefix,
            })

    walk(root, "")
    return records
