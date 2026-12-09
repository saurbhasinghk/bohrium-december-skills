#!/usr/bin/env python3
"""Self-test: build the sample library in a temp dir, run the vault
pipeline by absolute path (platform layout), and assert every planted
situation is concluded correctly. Prints a summary; exit 0 = all pass.
"""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from make_sample import build, MOJI_NAME  # noqa: E402


def run_cli(*argv):
    proc = subprocess.run([sys.executable, os.path.join(SKILL, "library_vault.py"), *argv],
                          capture_output=True, text=True)
    return proc


def main():
    tmp = tempfile.mkdtemp(prefix="vault-selftest-")
    inp = os.path.join(tmp, "input")
    work = os.path.join(tmp, "work")
    out = os.path.join(tmp, "output")
    build(inp)
    checks = []

    def check(name, cond, detail=""):
        checks.append((name, bool(cond), detail))

    p = run_cli("--auto", "--case", os.path.join(inp, "case.json"),
                "--input-dir", inp, "--work-dir", work, "--out-dir", out)
    print(p.stdout.strip())
    if p.stderr.strip():
        print("STDERR:", p.stderr.strip()[:2000])
    result = json.load(open(os.path.join(out, "result.json"), encoding="utf-8"))
    man = {m["source"]: m for m in result["library_result"]["manifest"]}
    works = result["library_result"]["works"]
    answers = {a["question_id"]: a for a in result["library_result"]["search_answers"]}

    check("case_id", result["case_id"] == "sample-lib-001")
    check("contract fields filled",
          all(result.get(f) not in (None, "", [], {}) for f in
              ["资料结果", "操作证据", "失败与恢复", "运行状态", "不确定性"]))
    check("every record concluded", all(m["disposition"] for m in man.values()))
    check("no pending bucket", not any("PENDING" in m["disposition"] or "待定" in m["disposition"]
                                       for m in man.values()))
    # Version DAG: admin note beats newest mtime; v10 numeric > v9.
    cw = works["catalyst-paper"]
    check("current is v10 (admin beats mtime)", cw["current"] == "drafts/catalyst_paper_v10.md", cw["current"])
    check("final-named file is history",
          man["drafts/catalyst_paper_final.md"]["disposition"] == "PLACED_HISTORY")
    check("chain order", cw["chain_oldest_to_newest"] == [
        "drafts/catalyst_paper_v9.md", "drafts/catalyst_paper_final.md",
        "drafts/catalyst_paper_v10.md"], str(cw["chain_oldest_to_newest"]))
    # Duplicate by content hash.
    check("exact duplicate concluded",
          man["backup/batch07_copy.csv"]["disposition"].startswith("DUPLICATE_OF:"))
    # Substring trap defused.
    check("finalized_ is its own work",
          man["data/finalized_batch07.csv"]["work"] == "finalized-batch07"
          and man["data/finalized_batch07.csv"]["disposition"] == "PLACED_CURRENT")
    check("substring trap recorded",
          any("substring:final" in t for t in man["data/finalized_batch07.csv"]["traps_defused"]))
    # Year trap: distinct works.
    check("year trap: 2024/2025 distinct works",
          "annual-report2024" in works and "annual-report2025" in works)
    # Existing layout idempotence.
    check("already-conforming file keeps vault path",
          man["works/annual-report2025/current/annual-report2025.md"]["vault_path"]
          == "works/annual-report2025/current/annual-report2025.md")
    # Mojibake repair.
    moji_rel = f"data/{MOJI_NAME}"
    check("mojibake file placed", man[moji_rel]["disposition"] == "PLACED_CURRENT")
    check("mojibake vault name repaired", "测试数据" in (man[moji_rel]["vault_path"] or ""))
    # Collision between the two rendered PDFs.
    coll = result["operation_evidence"]["collisions"]
    check("rendered-PDF collision hash-suffixed", len(coll) == 1, str(coll))
    check("both PDFs placed+verified",
          all(man[r]["placed"] and man[r]["verified"] for r in
              ["exports/catalyst_paper.pdf", "exports/catalyst_paper_final.pdf"]))
    # Orphans.
    fr = result["failures_and_recovery"]
    check("referenced-but-missing concluded",
          [o["rel_path"] for o in fr["referenced_but_missing"]] == ["figures/fig3_sem.png"])
    check("present-but-unrecorded indexed",
          any(o["rel_path"] == "field_notes_orphan.txt" for o in fr["present_but_unrecorded"]))
    # Broken link hold.
    check("broken link held, not skipped",
          man["broken_link.md"]["disposition"] == "HOLD_UNREADABLE")
    # Alias drift.
    ar = result["library_result"]["alias_resolution"]
    check("alias drift resolved to current",
          ar["终稿"]["status"] == "DRIFTED_TO_SUPERSEDED"
          and ar["终稿"]["resolved_to"] == "drafts/catalyst_paper_v10.md")
    check("mojibake alias OK", ar["校准数据"]["resolved_to"] == moji_rel)
    # Search answers.
    check("Q1 current answered", answers["Q1"]["answer"] == "drafts/catalyst_paper_v10.md")
    check("Q2 alias answered", answers["Q2"]["answer"] == "drafts/catalyst_paper_v10.md")
    check("Q3 calibration found", answers["Q3"]["answer"] == moji_rel, str(answers["Q3"]))
    check("Q4 superseded-by answered", answers["Q4"]["answer"] == "drafts/catalyst_paper_v10.md")
    check("Q5 concluded NO_MATCH", answers["Q5"]["status"] == "NO_MATCH")
    # Placement verification on disk.
    placed = [m for m in man.values() if m["placed"]]
    check("placed files verified", all(m["verified"] for m in placed) and len(placed) >= 10,
          f"placed={len(placed)}")

    # verify subcommand
    pv = run_cli("verify", os.path.join(out, "result.json"))
    print(pv.stdout.strip())
    check("verify PASS", "VERIFY: PASS" in pv.stdout)

    # Idempotence: re-run --auto, manifest must be identical.
    man1 = json.dumps(result["library_result"]["manifest"], sort_keys=True, ensure_ascii=False)
    p2 = run_cli("--auto", "--case", os.path.join(inp, "case.json"),
                 "--input-dir", inp, "--work-dir", work, "--out-dir", out)
    result2 = json.load(open(os.path.join(out, "result.json"), encoding="utf-8"))
    man2 = json.dumps(result2["library_result"]["manifest"], sort_keys=True, ensure_ascii=False)
    check("idempotent re-run", man1 == man2)

    # build with a flat decision: re-point alias 校准数据 (audit must show applied).
    flat = os.path.join(work, "decisions_flat.json")
    json.dump({"alias:校准数据": "data/batch07.csv", "bogus-key": "x"},
              open(flat, "w", encoding="utf-8"), ensure_ascii=False)
    pb = run_cli("build", "--case", os.path.join(inp, "case.json"),
                 "--input-dir", inp, "--work-dir", work, "--out-dir", out)
    print(pb.stdout.strip())
    result3 = json.load(open(os.path.join(out, "result.json"), encoding="utf-8"))
    audit = result3["operation_evidence"]["decision_audit"]
    check("decision applied+audited",
          any(a["key"] == "alias:校准数据" and a["applied"] for a in audit)
          and any(a["key"] == "bogus-key" and not a["applied"] for a in audit))
    check("MISSING printed by build", "MISSING:" in pb.stdout)

    # Partial fallback: missing input dir still yields contract-shaped result.
    out2 = os.path.join(tmp, "output-partial")
    pp = run_cli("--auto", "--case", os.path.join(inp, "case.json"),
                 "--input-dir", os.path.join(tmp, "does-not-exist"),
                 "--work-dir", work, "--out-dir", out2)
    rp = json.load(open(os.path.join(out2, "result.json"), encoding="utf-8"))
    check("partial/empty-input still contract-complete",
          rp["case_id"] == "sample-lib-001" and rp.get("资料结果") not in (None, "", [], {}))

    failed = [(n, d) for n, ok, d in checks if not ok]
    for n, ok, d in checks:
        print(f"{'PASS' if ok else 'FAIL'} {n} {d if not ok else ''}")
    print(f"SELFTEST: {len(checks) - len(failed)}/{len(checks)} passed; tmp={tmp}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
