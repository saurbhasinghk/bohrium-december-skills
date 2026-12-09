#!/usr/bin/env python3
"""Generate the self-test sample library: REAL files on disk plus a
case.json carrying metadata, aliases, administrative version notes and
search questions. The scenario is a materials-lab handover batch.

Planted situations (each is asserted in selftest.py):
- Manuscript chain v9 -> "final" -> v10 where the file NAMED final has
  the newest mtime but an administrative note says v10 supersedes it
  (admin evidence beats mtime; v10 > v9 numerically, not lexicographically).
- Two rendered PDFs of the same work whose marker-stripped names collide
  in the vault (collision must be hash-suffixed, never overwritten).
- Exact duplicate CSV under two names (one carries a _copy marker).
- Substring trap: finalized_batch07.csv contains "final" inside a word;
  it is its own work, not a version of batch07.
- Year trap: annual_report2024 vs annual_report2025 are distinct works.
- Mojibake filename: UTF-8 bytes of 测试数据 mis-decoded as latin-1,
  written as ordinary UTF-8 text (no illegal bytes anywhere).
- Orphans both ways: metadata references figures/fig3_sem.png (absent);
  field_notes_orphan.txt exists with no metadata record.
- Alias drift: alias 终稿 points at the superseded "final" file.
- Existing layout: works/annual-report2025/current/... already conforms.
- Broken symlink -> HOLD_UNREADABLE, never silently skipped.
"""
import json
import os
import sys

MOJI_NAME = "测试数据".encode("utf-8").decode("latin-1") + "_calibration.csv"


def build(root):
    os.makedirs(root, exist_ok=True)

    def put(rel, text, mtime=None):
        path = os.path.join(root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        if mtime:
            os.utime(path, (mtime, mtime))
        return path

    put("drafts/catalyst_paper_v9.md",
        "# Catalyst paper\n\nDraft nine: activity 41%.\n", 1700000000)
    put("drafts/catalyst_paper_final.md",
        "# Catalyst paper\n\nSo-called final: activity 43% (pre-review).\n", 1750000000)
    put("drafts/catalyst_paper_v10.md",
        "# Catalyst paper\n\nPost-review: activity 44%, error bars added.\n", 1720000000)
    put("exports/catalyst_paper.pdf", "%PDF-1.4 fake-render v9 export\n", 1701000000)
    put("exports/catalyst_paper_final.pdf", "%PDF-1.4 fake-render final export\n", 1751000000)

    batch = "sample,activity\nA1,41\nA2,43\n"
    put("data/batch07.csv", batch, 1710000000)
    put("backup/batch07_copy.csv", batch, 1710500000)
    put("data/finalized_batch07.csv", "sample,activity,locked\nA1,41,yes\nA2,43,yes\n", 1711000000)

    put("reports/annual_report2024.md", "# Annual report 2024\n", 1730000000)
    put("works/annual-report2025/current/annual-report2025.md",
        "# Annual report 2025\n", 1740000000)

    put(f"data/{MOJI_NAME}", "sensor,offset\nS1,0.02\nS2,-0.01\n", 1712000000)
    put("field_notes_orphan.txt", "Field notes: reactor B noise at 03:00.\n", 1713000000)
    put("figures/fig1_xrd.png", "\x89PNG\r\n\x1a\nfake-xrd-figure", 1714000000)

    link = os.path.join(root, "broken_link.md")
    if os.path.lexists(link):
        os.remove(link)
    os.symlink(os.path.join(root, "no_such_target.md"), link)

    case = {
        "case_id": "sample-lib-001",
        "output_contract": ["资料结果", "操作证据", "失败与恢复", "运行状态", "不确定性"],
        "metadata": {
            "drafts/catalyst_paper_v10.md": {"title": "Catalyst paper", "author": "Li Na"},
            "data/batch07.csv": {"title": "Batch 07 activity", "instrument": "GC-2014"},
            "figures/fig3_sem.png": {"title": "SEM figure 3", "status": "expected"},
        },
        "aliases": {
            "终稿": "drafts/catalyst_paper_final.md",
            "校准数据": f"data/{MOJI_NAME}",
        },
        "admin_notes": [
            {"file": "drafts/catalyst_paper_v10.md",
             "supersedes": "drafts/catalyst_paper_final.md", "current": True,
             "note": "post-review version; the file named final predates review"},
            "catalyst_paper_final.md supersedes catalyst_paper_v9.md",
        ],
        "questions": [
            {"id": "Q1", "question": "What is the current version of the catalyst paper?"},
            {"id": "Q2", "question": "终稿 是哪个文件"},
            {"id": "Q3", "question": "find calibration sensor offset data"},
            {"id": "Q4", "question": "which file superseded catalyst_paper_final.md"},
            {"id": "Q5", "question": "find files about quantum entanglement"},
        ],
    }
    with open(os.path.join(root, "case.json"), "w", encoding="utf-8") as fh:
        json.dump(case, fh, ensure_ascii=False, indent=2)
    with open(os.path.join(root, "task.md"), "w", encoding="utf-8") as fh:
        fh.write("# Task\nRepair this library: place every file, rebuild the "
                 "index, resolve aliases, answer the search questions.\n")
    return case


if __name__ == "__main__":
    build(sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.abspath(__file__)))
    print("sample built")
