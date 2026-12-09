#!/usr/bin/env python3
"""Truth-set assertions for the zhouxi citation-check sample. Real runs only."""
import json, subprocess, sys, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DRIVER = ROOT / "claim_source_ledger.py"

def run(*args):
    r = subprocess.run([sys.executable, str(DRIVER), *args], capture_output=True, text=True)
    return r

def main():
    tmp = Path(tempfile.mkdtemp())
    out, work = tmp / "out", tmp / "work"
    inp = str(HERE / "input")
    r = run("auto", "--input-dir", inp, "--out-dir", str(out), "--work-dir", str(work))
    assert r.returncode == 0, r.stdout + r.stderr
    r = run("build", "--case", str(HERE / "input" / "case.json"), "--out-dir", str(out), "--work-dir", str(work))
    assert r.returncode == 0 and "SELF_CHECK: PASS" in r.stdout, r.stdout
    assert "MISSING: journal_submission_id" in r.stdout, r.stdout
    r = run("verify", "--out-dir", str(out), "--case", str(HERE / "input" / "case.json"))
    assert r.returncode == 0 and "VERIFY: PASS" in r.stdout, r.stdout

    res = json.loads((out / "result.json").read_text(encoding="utf-8"))
    case = json.loads((HERE / "input" / "case.json").read_text(encoding="utf-8"))
    assert res["case_id"] == case["case_id"]
    assert all(f in res for f in case["output_contract"]), "contract field absent"
    led = {x["claim_id"]: x for x in res["ledger"]}
    assert all(x["verdict"] for x in led.values()), "claim without verdict"

    # planted traps
    assert led["C001"]["verdict"] == "entails" and led["C001"]["conclusion_grade"] == "A"   # 3.2C correct
    assert led["C003"]["verdict"] == "entails"                                            # 8.5C correct
    assert led["C004"]["verdict"] == "contradicts"                                        # significant vs insignificant (substring trap)
    assert led["C006"]["verdict"] == "contradicts"                                        # did reduce vs did not reduce (polarity)
    assert led["C007"]["verdict"] == "entails"                                            # 24% correct
    assert led["C008"]["verdict"] == "contradicts"                                        # fabricated quotation span
    assert led["C009"]["verdict"] == "source_not_provided"                                # dangling [9]
    assert led["C010"]["verdict"] == "contradicts" and "5.0" in led["C010"]["basis"]      # night 5.0 vs 0.4
    assert led["C011"]["verdict"] == "misattributed"                                      # runoff claim cited to [1], lives in [2]
    assert led["C013"]["verdict"] == "partially_entails"                                  # prove/every city modality excess

    types = {f["type"] for f in res["findings"]}
    for t in ("doi_damaged", "encoding_damage", "dangling_marker", "year_impersonation",
              "duplicate_reference", "title_author_mismatch"):
        assert t in types, f"missing forensic finding {t}: {types}"

    # override path: agent downgrades C005 to contradicts via the flat file only
    notes = work / "agent_notes.tsv"
    lines = notes.read_text(encoding="utf-8").splitlines()
    lines = [("\t".join([p[0], "contradicts", p[2], p[3], "source denies city-wide causal effect"]) if (p := l.split("\t"))[0] == "C005" else l) for l in lines]
    notes.write_text("\n".join(lines), encoding="utf-8")
    r = run("build", "--case", str(HERE / "input" / "case.json"), "--out-dir", str(out), "--work-dir", str(work))
    assert r.returncode == 0, r.stdout
    res = json.loads((out / "result.json").read_text(encoding="utf-8"))
    c5 = [x for x in res["ledger"] if x["claim_id"] == "C005"][0]
    assert c5["verdict"] == "contradicts" and c5["verdict_basis"] == "agent_override"
    assert res["change_records"], "override not recorded"

    # determinism
    out2 = tmp / "out2"
    run("auto", "--input-dir", inp, "--out-dir", str(out2), "--work-dir", str(tmp / "work2"))
    a = (out2 / "ledger.json").read_bytes()
    run("auto", "--input-dir", inp, "--out-dir", str(out2), "--work-dir", str(tmp / "work2"))
    assert a == (out2 / "ledger.json").read_bytes(), "non-deterministic ledger"

    # failure fallback: empty input still yields a complete partial artifact set
    empty = tmp / "empty"; empty.mkdir()
    (empty / "case.json").write_text(json.dumps({"case_id": "EMPTY-1", "output_contract": ["summary", "status", "ledger"]}), encoding="utf-8")
    eo, ew = tmp / "eo", tmp / "ew"
    r = run("auto", "--input-dir", str(empty), "--out-dir", str(eo), "--work-dir", str(ew))
    assert r.returncode == 0, r.stdout + r.stderr
    res = json.loads((eo / "result.json").read_text(encoding="utf-8"))
    assert res["status"] == "partial" and res["uncertainties"], "empty input must stay honest partial"
    print("SELFTEST: PASS (traps, forensics, override, determinism, fallback)")
    return 0

if __name__ == "__main__":
    sys.exit(main())
