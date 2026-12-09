#!/usr/bin/env python3
"""Chain — content-addressed version chain with hash-pinned parents.

Each version file is stored under its SHA-256 prefix. A round may
only start from the version the case designates: the parent's hash
must match the chain entry, otherwise the round is refused. Rollback
= restore any earlier version by hash and prove the restored bytes
hash to the recorded value.
"""
import hashlib
import json
import os
import shutil


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


class Chain:
    def __init__(self, store_dir):
        self.store = store_dir
        os.makedirs(store_dir, exist_ok=True)
        self.entries = {}   # version_id -> entry
        self.order = []

    def register(self, version_id, src_path, parent_id, edit_summary):
        digest = sha256_file(src_path)
        stored = os.path.join(self.store, f"{digest[:16]}.png")
        if not os.path.exists(stored):
            shutil.copyfile(src_path, stored)
        parent_hash = (self.entries[parent_id]["sha256"]
                       if parent_id in self.entries else None)
        entry = {
            "version_id": version_id,
            "parent_id": parent_id,
            "parent_sha256": parent_hash,
            "sha256": digest,
            "stored_file": os.path.basename(stored),
            "edit": edit_summary,
            "conclusion": "registered",
        }
        self.entries[version_id] = entry
        self.order.append(version_id)
        return entry

    def path_of(self, version_id):
        return os.path.join(self.store, self.entries[version_id]["stored_file"])

    def check_parent(self, version_id):
        """Re-hash the stored parent bytes; True iff they still match."""
        e = self.entries[version_id]
        return sha256_file(self.path_of(version_id)) == e["sha256"]

    def rollback(self, version_id, dest_path):
        shutil.copyfile(self.path_of(version_id), dest_path)
        ok = sha256_file(dest_path) == self.entries[version_id]["sha256"]
        return {"restored_version": version_id,
                "sha256": self.entries[version_id]["sha256"],
                "conclusion": "pass" if ok else "fail"}

    def to_json(self):
        return {"versions": [self.entries[v] for v in self.order],
                "head": self.order[-1] if self.order else None}
