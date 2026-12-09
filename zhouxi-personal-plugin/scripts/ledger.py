#!/usr/bin/env python3
"""Run ledger for RunLedger: append-only, hash-chained run records.

Each run is one JSON object per line in a .jsonl ledger. Every entry
carries prev_hash and hash (SHA-256 over the canonical entry without
the hash field), so editing a past run record is detectable. Runs can
be imported from CSV/JSON files or produced by scanning directories
(each subdirectory = one run; file presence, size, UTF-8 validity and
SHA-256 are recorded mechanically).
"""

import csv
import hashlib
import json
import os

GENESIS = "0" * 64


def canonical(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def entry_hash(entry):
    body = {k: v for k, v in entry.items() if k != "hash"}
    return hashlib.sha256(canonical(body).encode("utf-8")).hexdigest()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def is_utf8_file(path):
    try:
        with open(path, "rb") as f:
            f.read().decode("utf-8")
        return True
    except (UnicodeDecodeError, OSError):
        return False


class Ledger:
    def __init__(self, path):
        self.path = path
        self.entries = []
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line:
                        self.entries.append(json.loads(line))

    def append(self, run):
        run_id = run.get("run_id")
        if not run_id:
            raise ValueError("run without run_id")
        if any(e.get("run_id") == run_id for e in self.entries):
            return None  # idempotent: same run_id already recorded
        entry = dict(run)
        entry["seq"] = len(self.entries) + 1
        entry["prev_hash"] = self.entries[-1]["hash"] if self.entries else GENESIS
        entry["hash"] = entry_hash(entry)
        self.entries.append(entry)
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(canonical(entry) + "\n")
        return entry

    def verify_chain(self):
        prev = GENESIS
        for i, e in enumerate(self.entries, 1):
            if e.get("seq") != i:
                return False, f"seq gap at entry {i}"
            if e.get("prev_hash") != prev:
                return False, f"prev_hash mismatch at seq {i}"
            if entry_hash(e) != e.get("hash"):
                return False, f"hash mismatch at seq {i} (record edited after logging)"
            prev = e["hash"]
        return True, f"chain ok, {len(self.entries)} entries, head={prev[:16]}"


def _coerce(value):
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return value
    s = str(value).strip()
    if s == "":
        return None
    try:
        return int(s)
    except ValueError:
        pass
    try:
        return float(s)
    except ValueError:
        return s


def _split_list(value):
    if value is None:
        return []
    if isinstance(value, list):
        return [str(x).strip() for x in value if str(x).strip()]
    return [x.strip() for x in str(value).split(";") if x.strip()]


def normalize_run(raw):
    """Normalize a raw run mapping into the ledger run shape."""
    run = {"run_id": str(raw.get("run_id", "")).strip()}
    if not run["run_id"]:
        raise ValueError("run record missing run_id")
    run["operator"] = str(raw.get("operator", "")).strip()
    run["started_at"] = str(raw.get("started_at", "")).strip()
    params = {}
    if isinstance(raw.get("parameters"), dict):
        for k, v in raw["parameters"].items():
            params[k] = _coerce(v)
    for k, v in raw.items():
        if k.startswith("param_"):
            params[k[len("param_"):]] = _coerce(v)
    run["parameters"] = params
    run["steps_done"] = _split_list(raw.get("steps_done"))
    artifacts = {}
    if isinstance(raw.get("artifacts"), dict):
        artifacts = dict(raw["artifacts"])
    for name in _split_list(raw.get("artifacts_present")):
        artifacts.setdefault(name, {})
    run["artifacts"] = artifacts
    for k, v in raw.items():
        if k not in run and k not in ("parameters",) and not k.startswith("param_"):
            run[k] = _coerce(v) if not isinstance(v, (dict, list)) else v
    return run


def import_runs(path):
    """Import runs from a .csv, .json (list) or .jsonl file."""
    runs = []
    if path.endswith(".csv"):
        with open(path, encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                runs.append(normalize_run(row))
    elif path.endswith(".jsonl"):
        with open(path, encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    runs.append(normalize_run(json.loads(line)))
    elif path.endswith(".json"):
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and "runs" in data:
            data = data["runs"]
        for row in data:
            runs.append(normalize_run(row))
    else:
        raise ValueError(f"unsupported runs file: {path}")
    return runs


def scan_run_dir(root, run_id=None):
    """Mechanically record one directory as a run: every file with its
    SHA-256, size and UTF-8 validity. Subdirectories are walked."""
    run_id = run_id or os.path.basename(os.path.abspath(root))
    artifacts = {}
    n_files = 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        for fn in sorted(filenames):
            full = os.path.join(dirpath, fn)
            rel = os.path.relpath(full, root)
            artifacts[rel] = {
                "sha256": sha256_file(full),
                "bytes": os.path.getsize(full),
                "utf8": is_utf8_file(full),
            }
            n_files += 1
    return {
        "run_id": run_id,
        "operator": "directory-scan",
        "started_at": "",
        "parameters": {"n_files": n_files},
        "steps_done": [],
        "artifacts": artifacts,
        "source_dir": os.path.abspath(root),
    }


def scan_runs(root, pattern_suffix=""):
    """Each immediate subdirectory of root is one run."""
    runs = []
    for name in sorted(os.listdir(root)):
        full = os.path.join(root, name)
        if os.path.isdir(full) and (not pattern_suffix or name.endswith(pattern_suffix)):
            runs.append(scan_run_dir(full, run_id=name))
    return runs
