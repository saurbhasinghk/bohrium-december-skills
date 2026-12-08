---
name: de-defensive-writing
description: Revise an academic discussion/manuscript by removing redundant defensive expressions (self-evaluative framing, speculative over-hedging, empty intensifiers, defensive negation, vague restatement) while preserving every scientifically necessary limitation, negative result, number and scope condition, grounded in the provided research record. Use when a draft reads over-cautious or padded with disclaimers and must be cleaned without changing its facts.
---

# De-Defensive Writing — 删去多余退让，留下必要限定

## Task

You receive one case: a research record （研究记录）, a complete original
draft （原稿：摘要/引言/讨论/结论等连续文本）, and editing requirements
（编辑要求）, in `/input/case.json` and `/input/materials/`. Produce a
revised draft in which redundant defensive expressions are removed or
rewritten, while facts, necessary limitations, negative results,
comparison objects and the author's follow-up suggestions stay exactly
consistent with the materials.

If the original is already appropriate when checked against the
materials, keep it unchanged. Deletion volume is not quality; never
delete to look busy.

## The five redundant-defensive categories (remove or rewrite)

1. **自评式表述 (self-evaluative framing)** — the text grading or
   apologizing for itself: "本研究存在诸多不足，敬请读者谅解",
   "我们的工作只是初步尝试", "遗憾的是". Replace with the plain fact
   or delete.
2. **推测式表述 (speculative over-hedging)** — stacking hedges or
   speculating beyond the record: "可能或许在某种程度上暗示",
   "不排除……的可能性" when the record contains no such possibility.
   Keep at most one hedge, matched to evidence strength (see map
   below). Never invent a possibility the record does not raise.
3. **空洞强化 (empty intensification)** — intensifiers that add no
   information: "非常显著地明显提高", "极其重要的关键发现" where the
   numbers already speak. Keep the verb strength the data support;
   drop the filler. (Statistical "显著" with a p-value is NOT empty —
   keep it.)
4. **防御性否定 (defensive negation)** — first inflating a claim,
   then solemnly denying it: "本结论适用于所有人群——当然，我们并不
   认为它适用于所有人群"; listing confounders the record never
   reported, then urging continued doubt. Delete both the inflated
   claim and its denial; state the actual scope once.
5. **模糊转述与空洞总结 (vague restatement / empty summary)** —
   repeating the same limitation in abstract, introduction, discussion
   and conclusion; closing paragraphs that re-hedge what was already
   established. Keep each limitation once, in its most relevant place.

## Never remove (necessary academic rigor — deleting these is an error)

- **Real design boundaries**: non-randomized design, single-center,
  small sample, no blinding, uncontrolled confounding — when the
  record reports them.
- **Negative results**: "组间差异无统计学意义" and other null
  findings are results, not defensiveness. Keep them prominent.
- **Quantified uncertainty**: effect sizes, confidence intervals,
  p-values, sample sizes, follow-up durations.
- **Scope conditions**: population, setting, dose/temperature range,
  in-vitro vs in-vivo.
- **Causal restraint**: observational associations stay "相关/associated
  with"; never upgrade to causal language.
- **Faithful translation / locked text**: passages the editing
  requirements mark as locked or faithful-translation stay verbatim.
- **The author's own follow-up suggestions** （后续建议） grounded in
  the record.

## Procedure (evidence-grounded, minimal edit)

1. **Read the materials first.** Extract from the research record:
   design, sample, key numbers, negative results, reported
   limitations, and the editing requirements (scope of text to treat,
   what must be preserved, style/length constraints, how much
   rewriting is allowed).
2. **Locate candidates.** Scan the draft sentence by sentence. For
   each sentence, name its scientific payload (claim / number /
   method / limitation / suggestion). A phrase carrying none of these
   is a removal candidate; classify it into one of the five
   categories above.
3. **Check against the record before touching it.**
   - If the phrase hedges a claim the record supports directly →
     strengthen to the record's wording (one hedge max).
   - If the phrase raises a doubt/confounder the record does not
     mention → it is 无据疑虑 (groundless doubt): delete.
   - If the phrase states a limitation the record does report →
     keep it (compress wording only if bloated).
   - If the same limitation appears ≥2 times → keep the fullest
     instance once; delete repeats.
4. **Minimal necessary edit.** Prefer deletion of the defensive
   phrase over rewriting the sentence; prefer rewriting over
   restructuring. Do not reorder sections, do not add claims,
   references, data or interpretations absent from the materials.
5. **Verify after editing (改后证据核对）.** Re-read the revision
   against the record: every number, comparison object, negative
   result, limitation and suggestion must match. Check no causal
   upgrade slipped in, no locked text changed, no necessary
   qualifier lost. If a check fails, fix it before delivering.
6. **If nothing needs changing, say so** and deliver the original
   with a note that it was checked against the record.

## Evidence-strength → wording map

| Record evidence | Wording |
|---|---|
| Direct measurement, adequate design | 表明 / 提高 / 降低 (plain verbs) |
| Single study, solid design | 提示 / 支持 (one hedge) |
| Pilot / exploratory / small n | 初步结果提示 / 可能 (once) |
| Observational association | 与……相关 (never 导致） |
| Beyond the data | label as speculation or delete |

## Deliverables (follow the case output contract exactly)

- **DW01 (main product)**: the complete revised discussion text in
  your final response — full text, not a summary or diff.
- **DW02 (machine-readable)**: JSON in the final response or
  `/app/output/result.json` containing at least:
  - `case_id`: from the case input;
  - `result.text`: the complete revised text;
  - `evidence`: the main changes, each with original phrase →
    replacement/deletion, category (1–5 above), and the material
    basis （材料依据： which record fact justifies it);
  - `status`: honest run status (e.g. completed / partial + why);
  - `uncertainties`: anything you could not verify from the
    materials.
- Also list what you deliberately **kept** (necessary qualifiers) and
  why, inside `evidence` or the accompanying explanation, so a
  reviewer can audit both deletions and retentions.

## Hard rules

- Never fabricate data, experiments, citations or limitations.
- Never reverse a fact, drop a key design boundary, or breach a
  locked/faithful-translation range.
- Work only from the given materials; no network, no outside
  literature.
- Save an honest partial result early (write `/app/output/result.json`
  as soon as a first complete revision exists), then improve it
  incrementally within budget.
- Report status truthfully: if part of the case could not be
  processed, say which part and why instead of pretending completion.
