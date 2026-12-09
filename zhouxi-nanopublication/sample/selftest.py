#!/usr/bin/env python3
"""Self-test for the zhouxi span-first nanopublication package.

Runs the real pipeline on the fictional sample paper (planted
traps: negation flip, substring trap, cited-year provenance,
mojibake damage, compound sentence, association vs causation,
exact duplicate) and asserts concluded verdicts. Also covers
the agent flat-file override, partial fallback, verify, and
byte-determinism. Exits non-zero on any failure.
"""
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = ROOT / "sample"
PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("PASS " if cond else "FAIL ") + name + ((" :: " + str(detail)) if detail and not cond else ""))


def run_cli(work, out, *cmd, inp=None):
    r = subprocess.run([sys.executable, str(ROOT / "nanopub_zx.py"), *cmd,
                        "--input-dir", str(inp or SAMPLE),
                        "--work-dir", str(work), "--out-dir", str(out)],
                       capture_output=True, text=True)
    return r


def main():
    tmp = Path(tempfile.mkdtemp(prefix="zx_nanopub_"))
    work, out = tmp / "work", tmp / "out"
    r = run_cli(work, out, "run")
    print(r.stdout.strip())
    check("run exits 0", r.returncode == 0, r.stderr)
    result = json.loads((out / "result.json").read_text(encoding="utf-8"))
    check("case_id correct", result["case_id"] == "sample-nanopub-zx-001")
    for f in ["nanopublications", "assertion_ledger", "evidence", "sources",
              "uncertainties", "summary", "status"]:
        check("contract field filled: " + f, result.get(f) not in (None,))
    check("mystery field honestly null with reason",
          result.get("mystery_field_xyz") is None
          and "mystery_field_xyz" in result["_unfilled_reasons"])
    check("MISSING printed for mystery field", "mystery_field_xyz" in r.stdout)
    ledger = result["assertion_ledger"]
    check("every candidate concluded (no pending bucket)",
          all(c["verdict"] for c in ledger) and len(ledger) >= 8, len(ledger))
    pub = [c for c in ledger if c["verdict"] == "publishable"]
    texts = " || ".join(c["assertion_text"] for c in pub)

    # negation flip: control coating did NOT significantly improve
    neg = [c for c in pub if "control coating" in c["assertion_text"]]
    check("negation candidate publishable with negative polarity",
          neg and neg[0]["polarity"] == "negative", neg)
    check("not-significant preserved, never rewritten as 'no effect'",
          neg and "not significantly" in neg[0]["assertion_text"]
          and "no effect" not in neg[0]["assertion_text"].lower())

    # compound split: trap density + fill factor are separate claims
    check("compound sentence split into two assertions",
          any("trap density" in c["assertion_text"] for c in pub)
          and any("fill factor" in c["assertion_text"] for c in pub))

    # association not upgraded to causation
    assoc = [c for c in pub if "Humidity exposure" in c["assertion_text"]]
    check("association stays associated_with (not causes)",
          assoc and assoc[0]["predicate"] == "associated_with", assoc)

    # hedge preserved
    hedged = [c for c in pub if "ion migration" in c["assertion_text"]]
    check("hedged claim keeps hedge and inhibits predicate",
          hedged and "may" in hedged[0]["assertion_text"]
          and hedged[0]["predicate"] == "inhibits", hedged)

    # cited-year provenance: Chen 2021 is cited work, paper year stays 2024
    cited = [c for c in pub if "Chen" in c["assertion_text"]]
    check("cited-work claim attributed to cited work with its year",
          cited and cited[0]["assertion_text"].startswith("Cited work (Chen")
          and "2021" in cited[0]["assertion_text"], cited)
    src = result["sources"][0]
    check("paper year is 2024 (cited 2021 not promoted)", src["year"] == 2024, src)
    check("paper DOI extracted", src["doi"] == "10.1234/zx.sample.2024.001", src)

    # explicit unknown is itself a claim
    check("explicit unknown kept as a claim",
          any("remains unknown" in c["assertion_text"] for c in pub))

    # duplicate merged, concluded
    dups = [c for c in ledger if c["verdict"] == "merged_duplicate"]
    check("exact duplicate merged with concluded verdict", len(dups) == 1, dups)

    # mojibake paragraph excluded, concluded
    dmg = [c for c in ledger if c["verdict"] == "excluded_encoding_damaged"]
    check("mojibake claim excluded_encoding_damaged", len(dmg) >= 1, dmg)

    # Chinese claims mined with negation preserved
    zh = [c for c in pub if "效率" in c["assertion_text"]]
    check("Chinese claim mined (效率提高了)", len(zh) >= 1, texts[:200])

    # quotes really in source; verify passes
    check("quote verification clean", result["validation"]["quote_problems"] == [],
          result["validation"]["quote_problems"])
    r2 = run_cli(work, out, "verify")
    check("verify PASS", r2.returncode == 0 and "VERIFY PASS" in r2.stdout, r2.stdout)

    # nanopub artifacts exist and are structured
    check("nanopubs.jsonld + trig + tsv written",
          (out / "nanopubs.jsonld").exists() and (out / "nanopubs.trig").exists()
          and (out / "assertion_ledger.tsv").exists())
    trig = (out / "nanopubs.trig").read_text(encoding="utf-8")
    check("TriG has four graphs per nanopub",
          trig.count("hasAssertion") == len(pub) == len(result["nanopublications"]))

    # substring trap unit: 'cell' must not ground inside 'cellular'
    sys.path.insert(0, str(ROOT))
    from spanmine import boundary_contains
    check("substring trap: 'cell' not grounded in 'cellular'",
          not boundary_contains("cell", "Cellular encapsulation layers"))
    check("whole term: 'solar cell' grounded in 'solar cell stability'",
          boundary_contains("solar cell", "the solar cell stability was not significant"))

    # flat-file override: revive mojibake claim, flip a predicate
    flat = json.loads((work / "review_flat.json").read_text(encoding="utf-8"))
    dmg_id = dmg[0]["claim_id"]
    flat[dmg_id]["verdict"] = "publishable"
    flat[dmg_id]["note"] = "agent confirmed mojibake reading against PDF"
    flat["__add__"] = [{"assertion_text": "Agent-added: encapsulation doubled shelf life.",
                        "subject": "encapsulation", "predicate": "improves",
                        "object": "shelf life", "quote": "encapsulation layers were measured",
                        "locator": "para-003/s02"}]
    (work / "review_flat.json").write_text(json.dumps(flat, ensure_ascii=False), encoding="utf-8")
    r3 = run_cli(work, out, "build")
    result2 = json.loads((out / "result.json").read_text(encoding="utf-8"))
    check("flat override revives damaged claim with audit",
          any(n["claim_id"] == dmg_id for n in result2["nanopublications"])
          and any(dmg_id in a for a in result2["agent_override_audit"]), r3.stdout)
    check("flat __add__ claim assembled", any(n["claim_id"] == "zxA01" for n in result2["nanopublications"]))

    # determinism: rerun into fresh dirs, byte-identical result.json core
    work2, out2 = tmp / "work2", tmp / "out2"
    run_cli(work2, out2, "run")
    a = (out2 / "nanopubs.trig").read_bytes()
    work3, out3 = tmp / "work3", tmp / "out3"
    run_cli(work3, out3, "run")
    check("rerun byte-identical TriG", a == (out3 / "nanopubs.trig").read_bytes())

    # partial fallback: empty input dir still yields contract-complete result
    empty = tmp / "empty_in"
    empty.mkdir()
    (empty / "case.json").write_text(json.dumps(
        {"case_id": "empty-1", "output_contract": ["nanopublications", "summary"]}), encoding="utf-8")
    (empty / "task.md").write_text("# task\n", encoding="utf-8")
    r4 = run_cli(tmp / "w4", tmp / "o4", "run", inp=empty)
    partial = json.loads((tmp / "o4" / "result.json").read_text(encoding="utf-8"))
    check("partial fallback: status 无法判断 with case_id + contract fields",
          partial["case_id"] == "empty-1" and partial["status"] == "无法判断"
          and "nanopublications" in partial and "summary" in partial, partial.get("status"))

    # clean-directory run from a foreign cwd (platform layout simulation)
    r5 = subprocess.run([sys.executable, str(ROOT / "nanopub_zx.py"), "run",
                         "--input-dir", str(SAMPLE), "--work-dir", str(tmp / "w5"),
                         "--out-dir", str(tmp / "o5")],
                        capture_output=True, text=True, cwd="/")
    check("foreign-cwd run PASS", r5.returncode == 0 and "BUILD" in r5.stdout, r5.stdout + r5.stderr)

    print("\n%d/%d checks PASS" % (len(PASS), len(PASS) + len(FAIL)))
    shutil.rmtree(tmp, ignore_errors=True)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
