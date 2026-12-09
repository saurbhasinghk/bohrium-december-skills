#!/usr/bin/env python3
"""Self-test: run the tournament on the synthetic sample and assert traps."""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DRIVER = ROOT / "research_tournament.py"


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    print("$ " + " ".join(cmd))
    print(r.stdout.strip())
    if r.stderr.strip():
        print("STDERR:", r.stderr.strip()[:2000])
    return r


def main():
    checks = []
    def check(name, ok, detail=""):
        checks.append(ok)
        print(("PASS " if ok else "FAIL ") + name + (f" :: {detail}" if detail else ""))

    with tempfile.TemporaryDirectory() as td:
        work, out = Path(td) / "work", Path(td) / "out"
        r = run([sys.executable, str(DRIVER), "run", "--case", str(HERE / "case.json"),
                 "--task", str(HERE / "task.md"), "--input-dir", str(HERE / "materials"),
                 "--work-dir", str(work), "--out-dir", str(out)])
        check("run exit 0", r.returncode == 0)
        result = json.loads((out / "result.json").read_text(encoding="utf-8"))
        check("case_id correct", result.get("case_id") == "ZR-SAMPLE-001", str(result.get("case_id")))
        case = json.loads((HERE / "case.json").read_text(encoding="utf-8"))
        missing_keys = [k for k in case["output_contract"] if k not in result]
        check("all contract fields present", not missing_keys, str(missing_keys))
        check("only unfillable field unfilled", result.get("unfilled_contract_fields") == ["journal_submission_id"],
              str(result.get("unfilled_contract_fields")))
        ev = result.get("evidence", [])
        check("evidence mined", len(ev) >= 5, f"n={len(ev)}")
        # year provenance: paper A published 2023, cited 2019 never promoted
        a_ev = [e for e in ev if e["file"] == "paper-a-2023.md"]
        check("publication year 2023 not cited 2019", bool(a_ev) and all(e["publication_year"] == 2023 for e in a_ev),
              str([(e["publication_year"], e["cited_years"]) for e in a_ev]))
        check("cited year recorded separately", bool(a_ev) and any(2019 in e["cited_years"] for e in a_ev))
        # substring trap: 不稳定 sentence must contradict, never support
        b_ev = [e for e in ev if e["file"] == "paper-b-2024.md"]
        unstable = [e for e in b_ev if "不稳定" in e["quote"]]
        check("substring trap 不稳定 -> contradicts", bool(unstable) and all(e["direction"] == "contradicts" for e in unstable),
              str([(e["direction"], e["direction_basis"]) for e in unstable]))
        neg = [e for e in b_ev if "未观察到显著提升" in e["quote"]]
        check("negation sentence not supports", bool(neg) and all(e["direction"] != "supports" for e in neg),
              str([(e["direction"], e["direction_basis"]) for e in neg]))
        # impedance-down supports (object-aware polarity)
        imp = [e for e in a_ev if "阻抗降低" in e["quote"]]
        check("impedance decrease supports", bool(imp) and all(e["direction"] == "supports" for e in imp),
              str([(e["direction"], e["direction_basis"]) for e in imp]))
        # vendor D-tier never usable
        vend = [e for e in ev if e["file"] == "vendor-claim.md"]
        check("vendor evidence unusable", all(not e["usable"] for e in vend), f"n={len(vend)}")
        # conflict adjudication: 4.2V vs 4.5V disjoint -> condition_scoped, H2 survives_scoped
        conf = result.get("conflicts") or {}
        check("conflict condition_scoped", conf.get("resolution") == "condition_scoped", str(conf.get("resolution")))
        verdicts = (result.get("metrics") or {}).get("hypothesis_verdicts", {})
        check("H2 survives_scoped", verdicts.get("H2") == "survives_scoped", str(verdicts))
        check("H1 eliminated (unconditional)", verdicts.get("H1") == "eliminated", str(verdicts))
        # screening: duplicate + excluded present, counts reconcile
        scr = (out / "screening-ledger.csv").read_text(encoding="utf-8")
        check("duplicate screened", "duplicate" in scr)
        check("off-topic excluded", "excluded" in scr)
        check("mojibake repaired or concluded", "mojibake-note.md" in scr)
        metrics = result.get("metrics") or {}
        check("screening reconciled", metrics.get("screening_reconciled") is True, str(metrics))
        # every evidence/hypothesis/gap has conclusion
        check("all evidence concluded", all(e.get("conclusion") for e in ev))
        hyps = json.loads((out / "hypotheses.json").read_text(encoding="utf-8"))["hypotheses"]
        check("all hypotheses concluded", all(h.get("conclusion") and h.get("verdict") for h in hyps),
              str([(h["id"], h["verdict"]) for h in hyps]))
        gaps = result.get("research_gaps") or []
        check("all gaps concluded", all(g.get("conclusion") for g in gaps), f"n={len(gaps)}")
        # verbatim quotes
        mats = {p.name: p.read_text(encoding="utf-8", errors="ignore") for p in (HERE / "materials").glob("*.md")}
        sys.path.insert(0, str(ROOT))
        from zresearch import ingest as _ing
        bad = []
        for e in ev:
            text = mats.get(e["file"], "")
            fixed, _ = _ing.try_repair_mojibake(text)
            if e["quote"] not in text and e["quote"] not in fixed:
                bad.append(e["id"])
        check("quotes verbatim (after declared repair)", not bad, str(bad))
        # build prints MISSING, verify passes
        rb = run([sys.executable, str(DRIVER), "build", "--case", str(HERE / "case.json"),
                  "--work-dir", str(work), "--out-dir", str(out)])
        check("build prints MISSING list", "MISSING:" in rb.stdout and "journal_submission_id" in rb.stdout)
        rv = run([sys.executable, str(DRIVER), "verify", "--case", str(HERE / "case.json"), "--out-dir", str(out)])
        check("verify PASS", rv.returncode == 0 and "VERIFY PASS" in rv.stdout)
        # determinism: rerun into second dir, compare result.json evidence ids
        out2, work2 = Path(td) / "out2", Path(td) / "work2"
        run([sys.executable, str(DRIVER), "run", "--case", str(HERE / "case.json"),
             "--task", str(HERE / "task.md"), "--input-dir", str(HERE / "materials"),
             "--work-dir", str(work2), "--out-dir", str(out2)])
        r2 = json.loads((out2 / "result.json").read_text(encoding="utf-8"))
        check("deterministic verdicts", (r2.get("metrics") or {}).get("hypothesis_verdicts") == verdicts)
        print("\nKEY OUTPUTS:")
        print("verdicts:", verdicts)
        print("conflict:", conf.get("resolution"), "|", conf.get("note", "")[:200])
        print("metrics:", json.dumps(metrics, ensure_ascii=False))
        print("evidence:", [(e["id"], e["file"], e["direction"], e["usable"], e["publication_year"], e["cited_years"]) for e in ev])
    print(f"\n{sum(checks)}/{len(checks)} passed")
    return 0 if all(checks) else 1


if __name__ == "__main__":
    sys.exit(main())
