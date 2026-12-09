---
name: reverse-trace-methods-statistics-audit
description: Audit a manuscript's research methods and statistics by tracing every result and conclusion claim backwards — claim to reported statistic to analysis structure to variable definition to design conduct — while reverse-reconstructing what the reported numbers imply (df to implied N, CI width to implied SE and p, log-midpoint for ratio measures, GRIM granularity, sample-flow arithmetic, statistic-to-p recomputation), with Hanzi-aware numeric scanning and negation-polarity wording checks. Use when a manuscript must be reviewed across study design, variable definitions, statistical methods, sample size/power, and results reporting, and every finding must carry a manuscript anchor, recomputed evidence, a severity, and a concrete fix an author can answer point by point.
---

# Reverse-Trace Methods & Statistics Audit — 研究方法与统计审查

## Do this first — one command runs the whole pipeline

```
python3 /skills/weekly-skill/trace_audit.py auto --case /input/case.json --task /input/task.md --input-dir /input --out-dir /app/output --work-dir /app/work
```

`auto` discovers the manuscript and materials under `/input`,
segments them into anchored audit units, extracts every
statistic, reverse-reconstructs each one, traces every
abstract/results/conclusion claim backwards to its design
basis, resolves all 24 checklist items, and writes a complete,
contract-filled artifact set to `/app/output` (`result.json`
carries `case_id` and every `output_contract` field). A
deliverable exists from this moment — improve it, never start
over.

Step 2 — review one flat file. Read
`/app/work/review_checklist.md`; where you disagree with a
script verdict, edit only that row of
`/app/work/agent_notes.tsv` (`item_id`, `agent_verdict`,
`severity`, `basis`, `fix`). Quote a manuscript anchor or
recomputed arithmetic in `basis`; never invent data, analyses,
references, or replacement numbers beyond recomputation from
the manuscript's own reported values.

Step 3 — build and verify:

```
python3 /skills/weekly-skill/trace_audit.py build --case /input/case.json --task /input/task.md --input-dir /input --out-dir /app/output --work-dir /app/work
python3 /skills/weekly-skill/trace_audit.py verify --case /input/case.json --out-dir /app/output
```

Finish when `verify` prints PASS. `MISSING: <fields>` names
contract fields with no honest source — they stay `null`, are
listed in `unfilled_contract_fields`, and force
`status=partial`; that is a correct finish, not a gap to fill
by invention. Budget: 64 model requests / 900 s; spend them
on the checklist — abstract claims, the primary analysis, and
conclusions first.

## Method — conclusion-first reverse trace (what the script really does)

The audit runs **backwards**, from claims to conduct, not
forwards from a methods inventory:

1. **Claim tracing.** Every sentence in the abstract,
   results, discussion, and conclusion that asserts
   significance, a direction, or causation becomes a claim to
   be traced: claim → the statistic that should support it →
   the analysis structure behind that statistic → the
   variable definitions it uses → the design conduct that
   licenses it. A claim whose chain breaks (null primary
   outcome under a positive headline, causal verbs over a
   self-selected design, an absence claim over a wide CI) is
   a finding quoting both colliding anchors.
2. **Reverse reconstruction.** Reported numbers are run in
   reverse to recover the analysis they imply, then compared
   with what the manuscript states:
   - statistic + df → p (t, F, χ², r, estimate/SE), under
     rounding tolerance, with a significance-decision check
     at the manuscript's stated alpha (default two-sided
     0.05);
   - means/SD/n → t under **both** Student and Welch; a
     reported t matching neither is a mismatch, and the
     df fingerprint (Student n1+n2−2 vs Welch) is checked;
   - df → implied N (F df_within + k, t df + 2 / + 1) vs
     the stated analyzed N;
   - CI width → implied SE → implied z/p; for OR/HR/RR the
     log-midpoint must reproduce the reported estimate, and
     CI-vs-null must cohere with the reported p;
   - GRIM granularity: an integer-scale mean × n must
     contain an integer inside its rounding interval;
   - percentages from counts/bases; sample-flow arithmetic
     (enrolled − excluded − lost = analyzed; groups ×
     per-group n = total).
3. **Design fingerprinting.** Labels (随机对照， 双盲，
   prospective…) are checked against conduct cues
   (自愿选择， 按报名顺序， 回顾性， 未设盲…) with
   **negation resolved before substring matching**: 非随机
   is not randomization, 未设盲 is not blinding, 未校正 is
   not corrected, 无显著差异 is not significant,
   `insignificant` never supports `significant`. Structure
   fingerprints follow: paired/repeated cues vs an
   independent-samples test, cluster allocation （整群/以
   班级为单位） vs individual-level tests with no cluster
   handling, ordinal outcomes forced into t-tests, one
   variable carrying two cutpoints, post-hoc power used as
   a sample-size justification.
4. **Hanzi-aware scanning.** Audit units are sentences —
   short ones included (`p=0.032。`, `无显著差异。` are
   units, never dropped by a length filter) — and decimals
   are never split (`23.48` stays intact). Numbers glued to
   Hanzi are read （共3组， 每组30人， 第3组）, Chinese
   numerals are parsed （三组， 每组三十二人）, full-width
   digits are normalized, Latin statistics glued to Hanzi
   are extracted （比较F(2,89)=…), citation markers `[1]`
   are stripped before numeric scanning, and UTF-8 mojibake
   is repaired per line for matching while the damage itself
   is reported.

Every one of the 24 checklist items and every extracted
statistic leaves with a verdict — `pass`, `problem`,
`cannot_judge` (deciding material named), or `not_checked`
(reason named). There is no pending bucket.

## Runtime contract

- Inputs: `/input/case.json`, `/input/task.md`, and the
  manuscript/materials under `/input/` in whatever form the
  case provides (text, markdown with tables, PDF). Read the
  actual files `auto` names in `sources`; never infer
  methods or numbers from filenames or labels. PDF text via
  `pdftotext` with a zlib stream fallback; text embedded in
  `case.json` is used when no manuscript file is present.
- Deliver under `/app/output/` (script-written):
  `result.json` (`case_id`, honest `status`, **every**
  `output_contract` field — filled by exact name, alias, or
  token overlap, else `null` + listed in
  `unfilled_contract_fields` and printed as `MISSING`),
  `review_report.md` (the author-answerable sheet),
  `findings.md`, `recomputation_record.json`,
  `author_action_list.md`.
- Coverage resolves all six classes every run:
  `method_design`, `statistical_reporting`,
  `argument_chain`, `factual_verification`,
  `citation_support` (checked where a cited basis carries a
  methods claim, e.g. an effect-size source; a full
  claim-source audit is out of scope and is never silently
  passed), `academic_norms`.
- Build gates: a `problem` verdict needs a basis and a
  concrete fix; `cannot_judge` needs the deciding material
  named; every statistic needs a recomputation verdict
  (including an explicit `cannot_recompute` with the missing
  input named). A gate failure downgrades to `partial` and
  names the failure — it never edits a verdict to pass.
- On any internal failure the script still writes a partial
  artifact set (`status=partial`, failure named in
  `uncertainties`, items `cannot_judge` with the deciding
  material). An honest partial sheet beats a
  complete-looking one with guessed verdicts.

## Your review step — where judgment is needed

The script settles everything arithmetic and structural. Use
`agent_notes.tsv` for the judgments that need reading:

- **Load-bearing severity.** Script severities are
  mechanical (decision errors and abstract/conclusion
  findings start high). Re-grade by consequence: name the
  conclusion sentence that falls if the finding stands; if
  none falls, lower it. A wrong baseline percentage is
  minor; the same mismatch under the headline claim is
  critical.
- **Scope and population calibration.** Conclusions scoped
  wider than the studied population/setting/duration,
  subgroup results promoted to whole-population claims, and
  surrogate outcomes carrying clinical conclusions — quote
  the conclusion anchor and the Methods anchor in `basis`.
- **Guideline fit.** Judge reporting elements against the
  guideline for the design **as conducted** (CONSORT for
  trials, STROBE for observational, STARD for diagnostic
  accuracy, ARRIVE for animal studies), never against the
  manuscript's self-label or a guideline for another
  design.
- **"Not reported" vs "done wrong."** Keep the script's
  distinction: an absent randomization procedure is a
  reporting gap with `cannot_judge` on conduct, not an
  accusation. Override only with a quoted anchor.
- **Statistics the script cannot reach** (medians without
  raw data, adjusted estimates without the model, survival
  curves): they stay `cannot_recompute` with the missing
  input named. Apply the coherence checks that remain
  (CI/p coherence, df vs n, direction vs wording) through
  your checklist notes — never approximate a verdict.

## Checklist (24 items, five faces + argument chain)

| Face | Items |
|---|---|
| F1 design | D1 label vs conduct (randomization) · D2 blinding label vs conduct · D3 comparator for comparative claims · D4 primary-endpoint discipline / outcome switching · D5 unit-of-analysis (clustering) |
| F2 variables | V1 definition & cutpoint consistency · V2 variable type vs model · V3 missing-data handling |
| F3 methods | S1 test-structure match (paired vs independent) · S2 assumption checks · S3 multiplicity · S4 statistic→p reconstruction · S5 summary→statistic reconstruction |
| F4 sample | N1 a priori sample-size basis (post-hoc power flagged) · N2 flow arithmetic · N3 df-implied N vs reported N |
| F5 reporting | R1 CI reconstruction & p/CI coherence · R2 effect+CI+exact-p completeness · R3 percentages · R4 GRIM granularity · R5 significance wording polarity · R6 cross-location numeric consistency · R7 ethics/registration norms |
| Argument chain | A1 causal & scope calibration of conclusions |

Finding types: `factual_error` (the manuscript's own
numbers/text contradict the claim), `insufficient_evidence`
(no checkable basis supplied), `norm_issue` (deviation from
the design family's reporting/method norms), `advisory`.
Severity grades by consequence for the conclusions:
**S1/critical** invalidates a conclusion, **S2/major**
weakens it, **S3/minor** reporting gap (the science may be
sound; the record does not let a reader verify it),
**S4/advisory** precision/transparency improvement. Result
states map to the required 通过 / 问题 / 待复核 / 未检查项
(`pass` / `problem` / `cannot_judge` / `not_checked`).

## Failure handling

- **Manuscript unextractable** (scanned PDF, no text
  layer): every item degrades to `cannot_judge` with the
  deciding material named; `status=partial`. Numbers are
  never reconstructed from the abstract alone.
- **Tables illegible or missing**: statistics that exist
  only there are `cannot_recompute` (input illegible);
  text claims resting on them are flagged unverifiable from
  the provided materials.
- **Methods underspecified**: affected items are
  `cannot_judge`; the design label in the abstract is never
  used to fill the gap.
- **Mojibake / language mix**: damage is repaired per line
  for matching and reported in `uncertainties`; what cannot
  be repaired is matched as-is and the limit is named.
- **Budget exhaustion**: the provisional artifact set from
  `auto` is already complete and honest; finalize it as
  `partial` with unchecked items enumerated rather than
  guessing verdicts.

## Hard rules

- No finding without an anchor and a basis (quoted text,
  recomputed arithmetic, or two colliding anchors); no
  verdict without a check actually performed.
- "Not reported" is never worded as "done wrong";
  `cannot_judge` never silently becomes a pass or a fail.
- Never invent data, analyses, references, guideline
  requirements, or replacement numbers beyond recomputation
  from the manuscript's own reported values.
- Severity follows consequence for conclusions, not error
  category; distinguish factual error / insufficient
  evidence / norm issue / advisory in every finding.
- This audit judges methods–statistics–conclusion fit in
  the provided manuscript. It does not re-run the study and
  does not substitute for domain peer review of the
  underlying science, and the output says so.

## Bundled resources

- `trace_audit.py` — the whole pipeline (discovery,
  segmentation, extraction, reverse reconstruction, design
  fingerprinting, checklist, contract filling, build gates,
  verify). Python 3 standard library only; no installation.
- `sample/` — fictional self-test cases written for workflow
  verification: `planted-case/` (a laid-out manuscript with
  sections and a markdown table carrying planted defects),
  `clean-case/` (a consistent control), `mojibake-case/`
  (UTF-8 mojibake damage), and `selftest.py`.
- `self-test.md` — recorded real runs and conclusions.

## Minimal example (illustrative, not a formal case)

Input: `sample/planted-case/` (`case.json`, `task.md`,
`manuscript.md`). Run the three commands from "Do this
first" with the sample paths substituted. Expected shape of
the result (see `self-test.md` for the recorded run):
`AUTO: items=24 verdicts={'problem': 21, 'pass': 3} …`,
`result.json` with `case_id` and every contract field, the
one unfillable field named under `MISSING`, and findings
such as a t that reconstructs to p=0.100 against a reported
p=0.019, an F whose df implies N=92 against a stated
analyzed N=90, and a GRIM-impossible integer-scale mean.
