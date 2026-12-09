#!/usr/bin/env python3
"""Self-test for zhouxi-draft-guard (slot-compiler drafter).

Runs the real pipeline on the planted-truth sample in this directory
plus unit checks for traps. Prints PASS/FAIL per check; exit 0 iff all pass.
"""
import csv
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
sys.path.insert(0, PKG)
from atoms import (detect_polarity, count_hedges, is_mojibake,
                   extract_design, claim_strength, classify_outline_item)
from compiler import compile_sentence, audit_sentence

CHECKS = []


def check(name, cond, detail=""):
    CHECKS.append((name, bool(cond), detail))
    print(f"{'PASS' if cond else 'FAIL'}  {name}  {detail}")


def run_cli(args, cwd):
    r = subprocess.run([sys.executable, os.path.join(PKG, "draft_compile.py")] + args,
                       capture_output=True, text=True, cwd=cwd)
    return r


def main():
    tmp = tempfile.mkdtemp(prefix="zxdg-selftest-")
    inp = os.path.join(tmp, "input")
    os.makedirs(inp)
    shutil.copy(os.path.join(HERE, "case.json"), inp)
    shutil.copy(os.path.join(HERE, "task.md"), inp)
    work, out = os.path.join(tmp, "work"), os.path.join(tmp, "output")

    r = run_cli(["--auto", "--input-dir", inp, "--work-dir", work, "--out-dir", out], tmp)
    print(r.stdout.strip())
    check("auto exit 0", r.returncode == 0)
    check("auto prints MISSING naming mystery field", "journal_submission_id" in r.stdout)
    res = json.load(open(os.path.join(out, "result.json"), encoding="utf-8"))
    text = res["result"]["text"]
    ev = res["evidence"]
    verdicts = {v["atom_id"]: v for v in ev["atom_verdicts"]}

    check("case_id copied", res["case_id"] == "ZXDG-SAMPLE-01")
    check("all contract fields present", all(
        k in res for k in ["evidence", "journal_submission_id", "result",
                           "status", "uncertainties", "word_count"]))
    check("mystery field honestly null + partial",
          res["journal_submission_id"] is None and res["status"] == "partial"
          and res["unfilled_contract_fields"] == ["journal_submission_id"])
    check("17 atoms, every atom concluded",
          len(ev["atom_verdicts"]) == 17 and all(v["verdict"] for v in ev["atom_verdicts"]))
    check("CSI formula: randomized+controlled+direct-n<30 = 4 strong",
          ev["claim_strength_index"] == 4 and ev["strength_tier"] == "strong",
          f"csi={ev['claim_strength_index']}")
    check("finding numbers exact in text",
          "18.6%" in text and "p=0.003" in text and "12.4%" in text and "1.8℃" in text)
    check("outline conflict number 30% absent, record wins",
          "30%" not in text and "冲突" in verdicts["A13"]["verdict"])
    check("negative results preserved with polarity",
          "无统计学意义（p=0.47）" in text and "未观察到增温对物种组成的显著改变" in text)
    check("questions compiled as open questions, never defects",
          "降水变化是否也参与了土壤呼吸的提高，尚待后续研究验证" in text
          and "缺陷" not in text and "未控制降水" not in text)
    check("未必 trap: moisture question kept as question",
          "土壤水分下降是否才是主因，尚待后续研究验证" in text)
    check("limitations stated once in home paragraph",
          text.count("单一样地") == 1 and text.count("推广性受限") == 1)
    check("suggestion deduplicated (record+outline -> one sentence)",
          text.count("延长观测") == 1)
    check("locked sentence verbatim at end",
          text.rstrip().endswith("数据可用性声明：本研究数据可向通讯作者索取。"))
    check("mojibake atom quarantined, no mojibake in text",
          "隔离" in verdicts["A11"]["verdict"] and "æ" not in text)
    check("design sentence not dumped into discussion",
          "随机区组设计" not in text)
    check("word count in 200-600", 200 <= res["word_count"] <= 600,
          f"wc={res['word_count']}")
    check("compiled sentences: max 1 hedge each",
          all(len(count_hedges(s)) <= 1 for s in text.replace("\n", "").split("。") if s))
    check("no defensive boilerplate in text",
          all(x not in text for x in ["存在诸多不足", "敬请", "不排除", "保持谨慎", "极其"]))

    # ---- build path: planted bad agent edits must fall back, good edit kept
    slots = os.path.join(work, "slots.tsv")
    rows = list(csv.DictReader(open(slots, encoding="utf-8"), delimiter="\t"))
    for row in rows:
        if row["atom_id"] == "A03":
            row["agent_sentence"] = "结果可能在某种程度上暗示增温或许使土壤呼吸速率提高了25.0%（p=0.003），这一极其重要的关键发现极大提示了增温的价值。"
        if row["atom_id"] == "A05":
            row["agent_sentence"] = "物种丰富度在增温后显著提高（p=0.47）。"
        if row["atom_id"] == "A15":
            row["agent_sentence"] = "未控制降水因素是本研究的主要缺陷。"
        if row["atom_id"] == "A04":
            row["agent_sentence"] = "增温处理地上生物量较对照提高12.4%（p=0.021），与土壤呼吸的提高方向一致。"
    with open(slots, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()), delimiter="\t")
        w.writeheader(); w.writerows(rows)
    r = run_cli(["build", "--input-dir", inp, "--work-dir", work, "--out-dir", out], tmp)
    print(r.stdout.strip())
    res2 = json.load(open(os.path.join(out, "result.json"), encoding="utf-8"))
    v2 = {v["atom_id"]: v for v in res2["evidence"]["atom_verdicts"]}
    t2 = res2["result"]["text"]
    check("build: stacked-hedge+invented-number edit falls back",
          "回退" in v2["A03"]["verdict"] and "stacked_hedges" in v2["A03"]["verdict"]
          and "18.6%" in t2 and "25.0%" not in t2)
    check("build: polarity-flip edit falls back",
          "polarity_flip" in v2["A05"]["verdict"] and "无统计学意义" in t2)
    check("build: question-as-defect edit falls back",
          "question_as_defect" in v2["A15"]["verdict"] and "缺陷" not in t2)
    check("build: faithful agent edit kept",
          "通过校验" in v2["A04"]["verdict"] and "方向一致" in t2)
    audit = {a["atom_id"]: a for a in res2["evidence"]["sentence_audit"]}
    check("build: hard flags carry rewrite suggestion",
          bool(audit["A03"]["suggestion"]) and "18.6%" in audit["A03"]["suggestion"])

    r = run_cli(["verify", "--input-dir", inp, "--out-dir", out], tmp)
    check("verify PASS", r.returncode == 0 and "VERIFY: PASS" in r.stdout)

    # ---- determinism: rerun auto in a second clean dir, byte-identical text
    tmp2 = tempfile.mkdtemp(prefix="zxdg-selftest2-")
    inp2 = os.path.join(tmp2, "input"); os.makedirs(inp2)
    shutil.copy(os.path.join(HERE, "case.json"), inp2)
    shutil.copy(os.path.join(HERE, "task.md"), inp2)
    run_cli(["--auto", "--input-dir", inp2, "--work-dir", os.path.join(tmp2, "w"),
             "--out-dir", os.path.join(tmp2, "o")], "/")
    t_again = json.load(open(os.path.join(tmp2, "o", "result.json"), encoding="utf-8"))["result"]["text"]
    check("deterministic rerun (foreign cwd)",
          hashlib.sha256(t_again.encode()).hexdigest()
          == hashlib.sha256(text.encode()).hexdigest())

    # ---- unit traps
    check("trap: 未来 is not negation", detect_polarity("未来降水格局的影响尚待评估") == "positive")
    check("trap: 未必 is hedge not polarity flip", detect_polarity("未必是温度本身的作用") == "positive")
    check("trap: 不仅 is not negation", detect_polarity("增温不仅提高了呼吸速率") == "positive")
    check("polarity: 未观察到 is negative", detect_polarity("未观察到显著改变") == "negative")
    check("polarity: 无统计学意义 is negative", detect_polarity("差异无统计学意义") == "negative")
    check("hedge span counting non-overlapping",
          count_hedges("可能在某种程度上暗示") == ["在某种程度上", "可能"])
    check("mojibake detected", is_mojibake("æµ‹è¯•è®°å½•ï¼šå¢žæ¸©"))
    check("clean Chinese not mojibake", not is_mojibake("增温处理提高了土壤呼吸速率"))
    check("outline: unclear status -> question",
          classify_outline_item("土壤水分的作用") == "question")
    d = extract_design("观察性横断面研究，纳入200例，未随机分组")
    check("CSI: observational 200 -> association tier",
          claim_strength(d)[1] == "association", f"{claim_strength(d)}")
    # causal upgrade audit on association tier
    atom = {"id": "T1", "kind": "finding", "text": "温度与呼吸速率相关",
            "numbers": [], "polarity": "positive", "limitation_terms": []}
    hard, _ = audit_sentence("温度升高导致呼吸速率上升。", atom, "association", "温度与呼吸速率相关", set())
    check("audit: causal upgrade on association tier is hard flag",
          any(h.startswith("causal_upgrade") for h in hard), ";".join(hard))
    # English compile path
    en_atom = {"id": "T2", "kind": "finding", "polarity": "positive",
               "text": "Soil respiration increased by 18.6% (95%CI 9.2-28.4, p=0.003).",
               "numbers": ["18.6%"], "limitation_terms": []}
    sent, mode = compile_sentence(en_atom, "moderate", "en")
    check("english slot compile", mode == "slot_compiled" and "18.6%" in sent, sent)
    # preliminary tier uses exactly one hedge
    zh_atom = {"id": "T3", "kind": "finding", "polarity": "positive",
               "text": "处理组产量提高9.5%（p=0.04）。", "numbers": ["9.5%"],
               "limitation_terms": []}
    sent, _ = compile_sentence(zh_atom, "preliminary", "zh")
    check("preliminary tier: exactly one hedge", len(count_hedges(sent)) == 1, sent)

    # ---- partial fallback: empty input still leaves an honest result
    tmp3 = tempfile.mkdtemp(prefix="zxdg-selftest3-")
    empty_in = os.path.join(tmp3, "input"); os.makedirs(empty_in)
    run_cli(["--auto", "--input-dir", empty_in, "--work-dir", os.path.join(tmp3, "w"),
             "--out-dir", os.path.join(tmp3, "o")], tmp3)
    d3 = json.load(open(os.path.join(tmp3, "o", "result.json"), encoding="utf-8"))
    check("partial fallback: empty input -> partial, no fabricated text",
          d3["status"] == "partial" and d3["result"]["text"] == "")

    n_fail = sum(1 for _n, ok, _d in CHECKS if not ok)
    print(f"\n{len(CHECKS) - n_fail}/{len(CHECKS)} checks PASS")
    return 1 if n_fail else 0


if __name__ == "__main__":
    sys.exit(main())
