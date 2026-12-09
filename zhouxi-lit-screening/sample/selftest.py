#!/usr/bin/env python3
"""Self-test for the zhouxi evidence-card tournament screening skill.

Run: python3 sample/selftest.py   (from the skill directory)
Planted-truth checks on the bundled sample + edge cases + lazy-agent path
(Chinese question/contract) + platform-layout simulation. Exit 1 on failure.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)
sys.path.insert(0, SKILL)
import evidcard as EC  # noqa: E402
import screen_tourney as ST  # noqa: E402

PASS = []
FAIL = []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("PASS " if cond else "FAIL ") + name + (f"  {detail}" if detail and not cond else ""))


def run_cli(args, cwd=None):
    return subprocess.run([sys.executable, os.path.join(SKILL, "screen_tourney.py")] + args,
                          capture_output=True, text=True, cwd=cwd or SKILL)


# ---------- unit: polarity + substring traps ----------
check("substring: 'rat' does not fire in 'quit rate'",
      EC.find_keyword("rat", "The quit rate rose.") == (False, False))
check("substring: 'rat' does not fire in 'abstinence rates'",
      EC.find_keyword("rat", "Abstinence rates were higher.") == (False, False))
check("substring: 'rats' fires as animal evidence",
      EC.find_keyword("rat", "Rats were exposed to cues.") == (True, False))
check("negation pre-posed: 'without a chatbot'",
      EC.find_keyword("chatbot", "support without a chatbot was given") == (True, True))
check("negation post-posed: 'cessation was not an outcome'",
      EC.find_keyword("smoking cessation", "Smoking cessation was not an outcome.") == (True, True))
check("negation post-posed: 'was not assessed'",
      EC.find_keyword("cessation", "Cessation was not assessed in this study.") == (True, True))
check("positive: plain hit is not negated",
      EC.find_keyword("chatbot", "The chatbot arm quit more often.") == (True, False))
check("CJK negation: 未使用聊天机器人",
      EC.find_keyword("聊天机器人", "本组未使用聊天机器人干预。") == (True, True))
_trap_card = EC.build_card(
    {"id": "T1", "title": "Chatbot for smoking cessation: a culinary study",
     "abstract": "The assistant is not a smoking cessation tool and enrolled no smokers.",
     "authors": ["X"], "year": 2024, "type": "cohort"},
    [{"name": "outcome", "dimension": "outcome", "core": False, "weight": 0.2,
      "keywords": ["smoking cessation"]}])
check("title hit does not override abstract negation (title-keyword trap)",
      _trap_card["slots"]["outcome"]["polarity"] == "negated"
      and _trap_card["slots"]["outcome"]["field"] == "abstract")

# ---------- sample planted truth ----------
tmp = tempfile.mkdtemp(prefix="zx_selftest_")
out = os.path.join(tmp, "out")
r = run_cli(["run", "--case", os.path.join(HERE, "case.json"),
             "--records", os.path.join(HERE, "records.json"),
             "--criteria", os.path.join(HERE, "criteria.json"), "--out-dir", out])
check("sample run exit 0", r.returncode == 0, r.stderr[-500:])
res = json.load(open(os.path.join(out, "result.json")))
ranked = {x["record_id"]: x for x in res["ranked_records"]}
excluded = {x["record_id"]: x for x in res["excluded_records"]}
flow = res["flow_counts"]
check("flow: 15 identified, 1 unprocessable, 2 duplicates, 12 after dedup",
      (flow["identified"], flow["unprocessable"], flow["duplicates_removed"],
       flow["after_dedup"]) == (15, 1, 2, 12), str(flow))
check("flow: 6 included / 6 excluded, reasons sum to excluded",
      flow["included"] == 6 and flow["excluded"] == 6
      and flow["primary_reasons_sum"] == 6)
check("dedup: Z02 (DOI resolver variant) and Z04 (preprint) merged into Z01",
      {c["canonical_id"]: set(c["member_ids"]) for c in res["dedup_clusters"]}
      .get("Z01") == {"Z01", "Z02", "Z04"})
check("Z01 top-3 core_evidence", ranked.get("Z01", {}).get("rank", 99) <= 3
      and ranked["Z01"]["tier"] == "core_evidence")
check("Z07 abstract-only RCT surfaced: seed 12 -> tournament top-3",
      ranked.get("Z07", {}).get("seed_rank_title_keyword") == 12
      and ranked["Z07"]["rank"] <= 3)
check("Z07 design inferred rct from 'randomly assigned' (type was blank)",
      ranked["Z07"]["evidence_card"]["design"] == "rct"
      and ranked["Z07"]["evidence_card"]["design_source"] == "inferred")
check("Z03 meta-analysis included core (no 'rates' animal false-fire)",
      ranked.get("Z03", {}).get("tier") == "core_evidence")
check("Z05 cooking title trap excluded (negated core slot)",
      excluded.get("Z05", {}).get("reason_code") == "negated_core_slot")
check("Z06 'without a chatbot' excluded as background comparator",
      excluded.get("Z06", {}).get("reason_code") == "negated_core_slot"
      and excluded["Z06"]["tier"] == "background_comparator")
check("Z08 missing abstract: provisional include, in ranking, queued",
      ranked.get("Z08", {}).get("provisional") is True
      and any(q["record_id"] == "Z08" for q in res["uncertainty_queue"]))
check("Z09 editorial hard-excluded",
      excluded.get("Z09", {}).get("reason_code") == "hard_exclusion:E-editorial")
check("Z10 rat study hard-excluded (animal), 'responder rate' irrelevant",
      excluded.get("Z10", {}).get("reason_code") == "hard_exclusion:E-animal")
check("Z11 cohort included as supporting (design 0.7 < core bar 0.85)",
      ranked.get("Z11", {}).get("tier") == "supporting")
check("Z12 encoding-damaged: included, flagged, queued, not core tier",
      "Z12" in ranked and ranked["Z12"]["tier"] == "supporting"
      and ranked["Z12"]["evidence_card"]["encoding_damaged_fields"] == ["abstract"]
      and any(q["record_id"] == "Z12" for q in res["uncertainty_queue"]))
check("Z12 missing year reported, not inferred",
      ranked["Z12"]["evidence_card"]["year"] is None
      and "not inferred" in ranked["Z12"]["evidence_card"]["year_source"])
check("Z13 2013 landmark year-excluded AND in recall audit",
      excluded.get("Z13", {}).get("reason_code") == "soft_exclusion:E-year"
      and any(a["record_id"] == "Z13" for a in res["recall_audit"]))
check("Z14 alcohol study excluded: outcome explicitly not measured",
      excluded.get("Z14", {}).get("reason_code") == "outcome_negated")
check("Z15 missing title counted unprocessable, audit row present",
      any(u.get("record_id") == "Z15" for u in res["unprocessable_records"])
      and any(a["record_id"] == "Z15" and a["row_kind"] == "unprocessable"
              for a in res["decision_audit"]))
check("audit covers all 15 identified rows", len(res["decision_audit"]) == 15)
check("every canonical record concluded (no undecided bucket)",
      all(x["decision"] in ("include", "exclude") for x in res["decision_audit"]
          if x["row_kind"] == "canonical_decision"))
check("tournament accounting: pairs = 6*5/2 = 15",
      res["tournament"] and json.load(open(os.path.join(out, "tournament.json")))["pairs_played"] == 15)
check("baseline: Z07 named seed-missed include",
      any(x["record_id"] == "Z07" for x in res["baseline_comparison"]["seed_missed_includes"]))
check("contract: all 14 sample fields filled, status completed",
      res["unfilled_contract_fields"] == [] and res["status"] == "completed"
      and res["case_id"] == "zhouxi-synthetic-case")
v = run_cli(["verify", os.path.join(out, "result.json")])
check("verify PASS on sample output", v.returncode == 0 and "VERIFY: PASS" in v.stdout)

# determinism
out2 = os.path.join(tmp, "out2")
run_cli(["run", "--case", os.path.join(HERE, "case.json"),
         "--records", os.path.join(HERE, "records.json"),
         "--criteria", os.path.join(HERE, "criteria.json"), "--out-dir", out2])
check("rerun byte-identical",
      open(os.path.join(out, "result.json"), "rb").read()
      == open(os.path.join(out2, "result.json"), "rb").read())

# verify tamper detection
tampered = json.load(open(os.path.join(out, "result.json")))
tampered["flow_counts"]["included"] = 99
tp = os.path.join(tmp, "tampered.json")
json.dump(tampered, open(tp, "w"))
v = run_cli(["verify", tp])
check("verify catches tampered flow count", v.returncode == 1 and "FAIL" in v.stdout)

# ---------- lazy-agent path: Chinese question + Chinese contract ----------
inp = os.path.join(tmp, "input_zh")
os.makedirs(inp)
json.dump({"case_id": "zh-case",
           "question": "聊天机器人干预能否提高成年吸烟者的戒烟率？",
           "output_contract": ["排序结果", "排除理由", "流程计数", "证据卡", "不确定性",
                               "遗漏说明", "状态", "神秘字段xyz"]},
          open(os.path.join(inp, "case.json"), "w"), ensure_ascii=False)
open(os.path.join(inp, "task.md"), "w").write(
    "任务：筛选候选文献。纳入2015年以来的研究，排除动物研究和社论。给出前5篇。\n")
json.dump([
    {"id": "C01", "title": "聊天机器人干预对成年吸烟者戒烟率的影响",
     "abstract": "将成年吸烟者随机分组，聊天机器人干预组戒烟率21%，对照组11%（95% CI 5-15）。",
     "authors": ["王小明"], "year": 2023, "type": "随机对照试验"},
    {"id": "C02", "title": "Chatbot for smoking cessation in adult smokers",
     "abstract": "Adult smokers were randomly assigned to chatbot support. Quit rate improved.",
     "authors": ["Smith, A"], "year": 2024, "type": "rct"},
    {"id": "C03", "title": "小鼠尼古丁寻求行为研究",
     "abstract": "小鼠暴露于线索后寻求行为增加，属动物模型研究。",
     "authors": ["李雷"], "year": 2023, "type": "other"},
    {"id": "C04", "title": "聊天机器人戒烟干预的早期研究",
     "abstract": "成年吸烟者随机分组接受聊天机器人干预，戒烟率提高。",
     "authors": ["韩梅梅"], "year": 2012, "type": "rct"},
], open(os.path.join(inp, "records.json"), "w"), ensure_ascii=False)
work = os.path.join(tmp, "work_zh")
outz = os.path.join(tmp, "out_zh")
r = run_cli(["--auto", "--input-dir", inp, "--work-dir", work, "--out-dir", outz],
            cwd=tmp)
check("zh lazy --auto exit 0", r.returncode == 0, r.stderr[-800:])
resz = json.load(open(os.path.join(outz, "result.json")))
check("zh contract: Chinese fields filled, mystery field honestly unfilled",
      resz.get("排序结果") and resz.get("证据卡") and resz.get("流程计数")
      and resz["unfilled_contract_fields"] == ["神秘字段xyz"]
      and resz["status"] == "partial")
check("zh: Chinese record C01 and English record C02 both included (bilingual cards)",
      {x["record_id"] for x in resz["排序结果"]} >= {"C01", "C02"})
check("zh: animal record C03 excluded by transcribed rule",
      any(x["record_id"] == "C03" for x in resz["排除理由"]))
check("zh: 2012 record C04 excluded by transcribed year rule + recall audit",
      any(x["record_id"] == "C04" and "E-year" in x["reason_code"] for x in resz["排除理由"])
      and any(a["record_id"] == "C04" for a in resz["recall_audit"]))
_flat0 = json.load(open(os.path.join(work, "review_flat.json")))
check("zh: review_flat.json is one flat file (id -> verdict string, plus reserved __criteria__)",
      all(isinstance(v, str) and v in ("include", "exclude")
          for k, v in _flat0.items() if k != "__criteria__")
      and isinstance(_flat0.get("__criteria__"), dict))
check("zh: MISSING line printed naming the mystery field",
      "MISSING:" in r.stdout and "神秘字段xyz" in r.stdout)

# flip adjudication through the flat file
flat = json.load(open(os.path.join(work, "review_flat.json")))
flat["C04"] = "include"
json.dump(flat, open(os.path.join(work, "review_flat.json"), "w"))
r = run_cli(["build", "--input-dir", inp, "--work-dir", work, "--out-dir", outz], cwd=tmp)
resb = json.load(open(os.path.join(outz, "result.json")))
check("build: flat-file flip adjudicates C04 in with audit trail",
      r.returncode == 0 and any(x["record_id"] == "C04" for x in resb["排序结果"])
      and any(a["record_id"] == "C04" and a["primary_criterion"] == "adjudicated"
              for a in resb["decision_audit"]))

# criteria correction through the SAME flat file: __criteria__ override
_unit_base = json.load(open(os.path.join(HERE, "criteria.json")))
_unit_eff, _unit_audit = ST.apply_criteria_override(
    _unit_base, {"threshold": 0.5, "top_k": 3,
                 "facet_keywords_add": {"intervention": ["智能助手"]},
                 "bogus_field": 1})
check("__criteria__ unit: threshold/top_k/facet keywords applied, unknown field audited as ignored",
      _unit_eff["threshold"] == 0.5 and _unit_eff["top_k"] == 3
      and "智能助手" in next(f for f in _unit_eff["facets"] if f["dimension"] == "intervention")["keywords"]
      and any(a["field"] == "bogus_field" and "ignored" in a["note"] for a in _unit_audit)
      and _unit_base["top_k"] == 5)

flat = json.load(open(os.path.join(work, "review_flat.json")))
flat["__criteria__"] = {"top_k": 2}
json.dump(flat, open(os.path.join(work, "review_flat.json"), "w"))
r = run_cli(["build", "--input-dir", inp, "--work-dir", work, "--out-dir", outz], cwd=tmp)
reso = json.load(open(os.path.join(outz, "result.json")))
check("build: __criteria__ top_k=2 takes effect (baseline + top_k ids) with audit trail",
      r.returncode == 0 and reso["baseline_comparison"]["top_k"] == 2
      and len(reso["baseline_comparison"]["tournament_top_k_ids"]) == 2
      and reso["criteria_applied"]["top_k"] == 2
      and any(a["field"] == "top_k" and a["to"] == 2 and a["from"] == 5
              for a in reso["criteria_override_audit"])
      and reso["criteria_hash"] != resb["criteria_hash"]
      and "CRITERIA_OVERRIDE:" in r.stdout)

flat = json.load(open(os.path.join(work, "review_flat.json")))
flat.pop("C04", None)
flat["__criteria__"] = {"rules_remove": ["E-year"]}
json.dump(flat, open(os.path.join(work, "review_flat.json"), "w"))
# criteria.json is a read-only draft: a hand edit there must NOT take effect
_tampered_criteria = json.load(open(os.path.join(work, "criteria.json")))
_tampered_criteria["top_k"] = 99
json.dump(_tampered_criteria, open(os.path.join(work, "criteria.json"), "w"))
r = run_cli(["build", "--input-dir", inp, "--work-dir", work, "--out-dir", outz], cwd=tmp)
resr = json.load(open(os.path.join(outz, "result.json")))
_c04 = next((x for x in resr["排序结果"] if x["record_id"] == "C04"), {})
check("build: __criteria__ rules_remove E-year includes C04 by rule (not adjudicated), audit kept",
      r.returncode == 0 and _c04.get("reason_code") not in (None, "adjudicated")
      and any(a["field"] == "rules_remove" for a in resr["criteria_override_audit"]))
check("build: hand-edited criteria.json ignored (read-only draft; top_k stays drafted 5)",
      resr["criteria_applied"]["top_k"] == 5
      and any(a["field"] == "criteria.json" and "ignored" in a["note"]
              for a in resr["criteria_override_audit"]))

# ---------- empty input + platform layout ----------
inp2 = os.path.join(tmp, "input_empty")
os.makedirs(inp2)
json.dump({"case_id": "empty-case", "output_contract": ["ranked_records", "flow_counts", "status"]},
          open(os.path.join(inp2, "case.json"), "w"))
r = run_cli(["--auto", "--input-dir", inp2, "--work-dir", os.path.join(tmp, "w2"),
             "--out-dir", os.path.join(tmp, "o2")], cwd=tmp)
rese = json.load(open(os.path.join(tmp, "o2", "result.json")))
check("empty input: exit 0, zero reconciled counts, no fabricated inclusions",
      r.returncode == 0 and rese["flow_counts"]["identified"] == 0
      and rese["ranked_records"] == [])

weekly = os.path.join(tmp, "weekly-skill")
os.makedirs(weekly)
for f in ("screen_tourney.py", "evidcard.py", "tournament.py"):
    shutil.copy(os.path.join(SKILL, f), os.path.join(weekly, f))
r = subprocess.run([sys.executable, os.path.join(weekly, "screen_tourney.py"),
                    "--auto", "--input-dir", inp, "--work-dir", os.path.join(tmp, "w3"),
                    "--out-dir", os.path.join(tmp, "o3")],
                   capture_output=True, text=True, cwd="/")
check("platform layout: absolute-path run from foreign cwd works",
      r.returncode == 0 and "SELF_CHECK: PASS" in r.stdout, r.stderr[-500:])

# failure fallback: nonexistent records path still writes a partial result
outf = os.path.join(tmp, "ofail")
r = run_cli(["run", "--records", os.path.join(tmp, "nope.json"), "--out-dir", outf])
check("failure fallback: partial result.json written, exit 1",
      r.returncode == 1 and json.load(open(os.path.join(outf, "result.json")))["status"] == "partial")

print(f"\n{len(PASS)}/{len(PASS) + len(FAIL)} checks PASS")
if FAIL:
    print("FAILED:", FAIL)
    sys.exit(1)
print("ALL PASS")
