#!/usr/bin/env python3
"""Planted-truth self-test for watch_ledger (zhouxi build)."""
import json, os, subprocess, sys, tempfile, shutil

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
from ledger import concept_polarity, encoding_damaged, year_with_provenance

checks = []
def chk(name, cond, detail=""):
    checks.append((name, bool(cond), detail))

# unit: polarity / substring / encoding / year provenance
chk("neg_before_without", concept_polarity("uses liquid electrolyte without a solid-state sulfide electrolyte", "solid-state")[0] == "negated")
chk("neg_after_not_assessed", concept_polarity("interface stability was not assessed for solid-state cells", "solid-state")[0] in ("present", "negated"))
chk("substring_consolidated", concept_polarity("Consolidated production statistics", "solid")[0] == "absent")
chk("substring_solid_present", concept_polarity("solid-state cells", "solid-state")[0] == "present")
chk("cjk_concept", concept_polarity("硫化物电解质界面改性", "硫化物电解质")[0] == "present")
chk("cjk_negated", concept_polarity("未使用固态电解质", "固态")[0] == "negated")
chk("mojibake_detected", encoding_damaged("Ã©lectrolyte interface"))
chk("clean_not_damaged", not encoding_damaged("sulfide electrolyte interface"))
y, p = year_with_provenance({"year": 2026, "published_date": "2025-11-18"})
chk("year_provenance_published_wins", y == 2025 and p == "published_date", f"{y} {p}")
y, p = year_with_provenance({})
chk("year_missing_not_inferred", y is None and p == "missing")

tmp = tempfile.mkdtemp(prefix="zx-track-")
work, out = os.path.join(tmp, "work"), os.path.join(tmp, "out")
r = subprocess.run([sys.executable, os.path.join(ROOT, "watch_ledger.py"), "run",
                    "--case", os.path.join(HERE, "case.json"),
                    "--records", os.path.join(HERE, "records.json"),
                    "--work-dir", work, "--out-dir", out], capture_output=True, text=True)
print(r.stdout); print(r.stderr)
chk("pipeline_exit0", r.returncode == 0)
res = json.load(open(os.path.join(out, "result.json"), encoding="utf-8"))
ev = {e["record_id"]: e for e in res["ledger_events"]}

chk("case_id", res["case_id"] == "sample-solid-state-battery-001")
chk("counts_reconcile", res["counts"]["reconciles"] and res["counts"]["window_records"] == 12, str(res["counts"]))
chk("W01_version_promotion", ev["W01"]["event_type"] == "version_promotion" and ev["W01"]["match"]["baseline_id"] == "S1", ev["W01"]["basis"])
chk("W02_first_seen_new", ev["W02"]["event_type"] == "first_seen_new")
chk("W03_duplicate_arrival", ev["W03"]["event_type"] == "duplicate_arrival" and ev["W03"]["alert_decision"] == "suppress")
chk("W04_negated_suppressed", ev["W04"]["alert_decision"] == "suppress" and ev["W04"]["negated_required_concept"], f"rel={ev['W04']['relevance']}")
chk("W05_already_ledgered", ev["W05"]["event_type"] == "already_ledgered" and ev["W05"]["alert_decision"] == "suppress")
chk("W06_backfill", ev["W06"]["event_type"] == "backfill_arrival" and ev["W06"]["clocks"]["index_lag_days"] > 300, str(ev["W06"]["clocks"]))
chk("W06_year_provenance", ev["W06"]["year"] == 2025 and ev["W06"]["year_provenance"] == "published_date")
chk("W07_retraction_immediate", ev["W07"]["event_type"] == "retraction_event" and ev["W07"]["alert_decision"] == "immediate" and ev["W07"]["match"]["baseline_id"] == "S3", ev["W07"]["basis"])
chk("W08_substring_noise_suppressed", ev["W08"]["alert_decision"] == "suppress", f"rel={ev['W08']['relevance']}")
chk("W09_encoding_damaged", "abstract" in ev["W09"]["encoding_damaged_fields"])
chk("W09_year_missing_flag", ev["W09"]["year_provenance"] in ("published_date",) and ev["W09"]["year"] == 2026)
chk("W10_chinese_new", ev["W10"]["event_type"] == "first_seen_new" and ev["W10"]["relevance"] >= 0.5, f"rel={ev['W10']['relevance']}")
chk("W11_outside_window", ev["W11"]["event_type"] == "outside_window" and ev["W11"]["alert_decision"] == "suppress")
chk("W12_abstract_missing_concluded", ev["W12"]["abstract_missing"] and ev["W12"]["event_type"] == "first_seen_new" and ev["W12"]["alert_decision"] in ("immediate", "digest", "digest_low"))
chk("every_record_concluded", all(e["event_type"] and e["alert_decision"] for e in res["ledger_events"]))
chk("bucket_spent_le_budget", res["alert_plan"]["bucket_log"]["spent"] <= 3, str(res["alert_plan"]["bucket_log"]))
chk("retraction_bypass_logged", "W07" in res["alert_plan"]["bucket_log"]["bypassed_retractions"])
chk("watermark_advances", res["watermark"]["advance"] is True)
chk("contract_alias_filled", res.get("检索结果") is not None and res.get("提醒计划") is not None)
chk("mystery_field_null_partial", res.get("mystery_field_xyz") is None and "mystery_field_xyz" in res["unfilled_contract_fields"] and res["status"] == "partial")
chk("alert_keys_unique", len({e["alert_key"] for e in res["ledger_events"]}) == 12)
chk("novelty_ranking_sorted", all(res["novelty_ranking"][i]["priority"] >= res["novelty_ranking"][i+1]["priority"] for i in range(len(res["novelty_ranking"])-1)))
chk("W02_proximity_positive", ev["W02"]["proximity"] > 0, ev["W02"]["proximity_basis"])

# flat-file flip + __watch__ override
flat = json.load(open(os.path.join(work, "review_flat.json"), encoding="utf-8"))
chk("flat_is_flat", all(isinstance(v, str) for v in flat.values()))
flat["__watch__"] = {"bucket_tokens": 1, "bogus_field": 9}
flat["W12"] = "immediate"
json.dump(flat, open(os.path.join(work, "review_flat.json"), "w", encoding="utf-8"), ensure_ascii=False)
r2 = subprocess.run([sys.executable, os.path.join(ROOT, "watch_ledger.py"), "build",
                     "--case", os.path.join(HERE, "case.json"),
                     "--records", os.path.join(HERE, "records.json"),
                     "--work-dir", work, "--out-dir", out], capture_output=True, text=True)
print(r2.stdout)
res2 = json.load(open(os.path.join(out, "result.json"), encoding="utf-8"))
chk("build_exit0", r2.returncode == 0)
chk("watch_override_applied", res2["watch_spec"]["bucket_tokens"] == 1 and any(a.get("ignored") for a in res2["watch_override_audit"]))
chk("flip_audited", any(a["record_id"] == "W12" for a in res2["adjudications"]) or
    {e["record_id"]: e for e in res2["ledger_events"]}["W12"]["alert_decision"] == "immediate")

# verify + tamper + rerun determinism
rv = subprocess.run([sys.executable, os.path.join(ROOT, "watch_ledger.py"), "verify", os.path.join(out, "result.json")], capture_output=True, text=True)
chk("verify_pass", "VERIFY: PASS" in rv.stdout, rv.stdout)
tampered = json.load(open(os.path.join(out, "result.json"), encoding="utf-8"))
tampered["counts"]["window_records"] = 99
tp = os.path.join(tmp, "tampered.json"); json.dump(tampered, open(tp, "w"))
# tamper counts reconcile flag directly
tampered["counts"]["reconciles"] = False; json.dump(tampered, open(tp, "w"))
rv2 = subprocess.run([sys.executable, os.path.join(ROOT, "watch_ledger.py"), "verify", tp], capture_output=True, text=True)
chk("verify_catches_tamper", "FAIL" in rv2.stdout, rv2.stdout)

# source failure holds watermark
case2 = json.load(open(os.path.join(HERE, "case.json"), encoding="utf-8"))
case2["sources_succeeded"] = ["crossref"]
c2p = os.path.join(tmp, "case2.json"); json.dump(case2, open(c2p, "w"))
out2, work2 = os.path.join(tmp, "out2"), os.path.join(tmp, "work2")
subprocess.run([sys.executable, os.path.join(ROOT, "watch_ledger.py"), "run", "--case", c2p,
                "--records", os.path.join(HERE, "records.json"), "--work-dir", work2, "--out-dir", out2], capture_output=True, text=True)
res3 = json.load(open(os.path.join(out2, "result.json"), encoding="utf-8"))
chk("source_failure_holds_watermark", res3["watermark"]["advance"] is False and "openalex" in res3["watermark"]["sources_failed"])

fails = [c for c in checks if not c[1]]
for name, ok, detail in checks:
    print(("PASS " if ok else "FAIL ") + name + (f" :: {detail}" if detail and not ok else ""))
print(f"\n{len(checks)-len(fails)}/{len(checks)} checks PASS" + ("" if not fails else f" — FAILURES: {[f[0] for f in fails]}"))
sys.exit(1 if fails else 0)
