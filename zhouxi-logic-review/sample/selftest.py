#!/usr/bin/env python3
import json,subprocess,sys,pathlib
root=pathlib.Path(__file__).resolve().parent.parent
def run(*args):
    r=subprocess.run([sys.executable,str(root/"warrant_audit.py"),*args],capture_output=True,text=True)
    print(r.stdout.strip()); assert r.returncode==0, r.stderr
run("auto","--input-dir","sample/input","--out-dir","sample/out","--work-dir","sample/work")
run("build","--case","sample/input/case.json","--out-dir","sample/out","--work-dir","sample/work")
run("verify","--out-dir","sample/out","--case","sample/input/case.json")
r=json.load(open(root/"sample/out/result.json",encoding="utf-8"))
claims=r["claims"]; finds=r["findings"]
texts=" ".join(f["basis"]+f["type"] for f in finds)
checks={
 "jump_causal_on_correlation": any(f["type"]=="overclaimed" for f in finds),
 "numeric_320_vs_32": any("320" in f["basis"] or "sample-size" in f["basis"] for f in finds),
 "polarity_significance": any("polarity" in f["basis"] for f in finds),
 "scope_universal": any("scope" in f["basis"] for f in finds),
 "commitment_unfulfilled": any(f["type"]=="unfulfilled_commitment" for f in finds),
 "term_drift": any(f["type"]=="term_drift" for f in finds),
 "short_sentence_claim": any(c["text_verbatim"]=="无显著差异。" for c in claims),
 "substring_guard": all(not (c["verdict"]=="contradicted" and "insignificant" in c["text_verbatim"]) for c in claims),
 "reported_view_guard": all(c["verdict"]=="supported" for c in claims if c["attribution"]=="reported_view"),
 "no_pending": all(c["verdict"] for c in claims),
 "contract": r["case_id"]=="sample-logic-001" and "审查报告" in r and "结果状态" in r,
}
for k,v in checks.items(): print(k, "OK" if v else "FAIL")
print("findings:", [(f["finding_id"],f["type"],f["severity"]) for f in finds])
print("SELFTEST:", "PASS" if all(checks.values()) else "FAIL")
sys.exit(0 if all(checks.values()) else 1)
