---
name: ai-feature-editorial-triage
description: Judge, candidate by candidate, whether a script-flagged AI-like expression in a scientific manuscript is a genuine editorial problem in its actual context or a normal academic expression that must be kept. Outputs a strict binary verdict （应修改 / 应保留） with observed features, contextual function, traceable evidence and a handling direction — never a rewrite, never beyond the given candidate list. Use when an editor or a deterministic script has already flagged candidate expressions (highlighted spans with ids) and the job is contextual triage: separating "sounds AI-written" from "is actually wrong".
---

# AI-Feature Editorial Triage — AI 特征的语境判别

## The one distinction this skill exists to make

A deterministic script can locate formal patterns — comparison
sentences, numbered structures, emphasis phrases, hedge stacks,
parallel lists. It cannot tell whether any of them is a problem
*here*. A comparison sentence may be empty degree-ranking, or it
may be the sentence that carries the study's baseline. A numbered
list may be mechanical scaffolding, or it may encode a method
sequence that must not be disturbed. An emphasis phrase may be
filler, or it may mark the boundary of what the evidence supports.

This skill makes that judgment, per candidate, in context. Its
core discipline:

- **"Sounds AI-written" is not an editorial defect.** Style
  resemblance alone never justifies 应修改. A revise verdict must
  name a concrete defect that exists in this context: factual
  risk, meaning distortion, a venue/reporting-norm violation, or
  readability harm that buries the claim.
- **Human-sounding text can still be wrong.** A naturally phrased
  candidate that over-claims causality from observational data,
  ranks without a baseline, or generalizes past its sample is a
  defect however fluent it reads. Fluency is not evidence.
- **Protective expressions are load-bearing.** Formal
  definitions, method order, conditions, negation scope,
  evidence limits, conclusion boundaries, ethics boundaries and
  measurement-corroboration statements carry scientific content.
  Judging one of these 应修改 and proposing to delete or weaken
  it is the single most damaging error this task allows. When in
  doubt between "packaging" and "protection", the burden of
  proof is on 应修改.

This is a triage skill, not a rewriter. It never produces
replacement text, never adds candidates of its own, and never
comments on unflagged passages as editing targets.

## Runtime contract

- **Inputs**: `/input/case.json` (case metadata and the candidate
  list: candidate ids, anchor spans, the manuscript text or a
  reference to it, author editing scope and lock requirements)
  and `task.md` (the case task statement). Where the manuscript
  arrives as a Word file, work from its extracted text; the
  candidate anchors (highlighted spans / candidate ids such as
  `C01-1`) in the input are the authoritative candidate set.
- **Work directory**: `/app/work` for intermediate files (candidate
  ledger, script inventory output, drafts of the verdict list).
- **Deliverable**: `/app/output/result.json` with the unified
  outer fields — `case_id`, `result`, `evidence`, `status`,
  `uncertainties` — and, inside `result`, one object per
  candidate carrying every output-contract field (see Delivery
  contract). No candidate may be missing, duplicated, or renamed.
- **Provisional result early**: as soon as the candidate ledger
  is built, write a provisional `result.json` listing every
  candidate with a placeholder verdict and `status: 部分完成`,
  then overwrite it as judgments are completed. A run that dies
  mid-way must still leave a parseable, complete-coverage file.
- **Honest status**: `status` is one of 成功 / 部分完成 /
  无法判断 / 失败 with the reason. `uncertainties` records
  anything unreported, conflicting, or outside the candidate
  scope that a reviewer should know. Never fabricate manuscript
  content, candidate anchors, script output, or checks that did
  not happen. If the inventory script cannot run, say so in
  `evidence` and proceed manually.

## Scope: the candidate list is the whole job

- Judge **only** the candidates given in the input. Text outside
  the candidate list is context to read, never a target to
  judge. A genuine defect spotted outside the list is recorded
  in `uncertainties` as an observation — it is never promoted
  into a candidate and never given a verdict.
- The verdict is **strictly binary**: `应修改` or `应保留`. There
  is no third verdict. Gradation lives in the severity grade and
  the handling direction, not in the verdict.
- **No rewriting.** The handling direction describes *what* to
  clean, *what must not be lost*, and *which way* to move — in
  plain operational language. It must not supply paste-ready
  replacement sentences.
- Output language matches the manuscript and task (Chinese cases
  are judged in Chinese; feature descriptions may use plain
  language, not jargon labels).

## The procedure (run it literally, candidate by candidate)

### Step 1 — Build the candidate ledger

List every candidate from the input in order. For each, record:
candidate id, the anchored span (quoted exactly), its sentence,
its paragraph and section, and the formal feature that
presumably triggered the flag (comparison, numbering, emphasis,
hedging, parallelism, transition, vague attribution — a first
guess, to be confirmed in Step 3). Read the whole manuscript
once for context before judging anything: what the study did,
what its evidence can support, where its stated limits are. For
long-range cases (proposition → ethics → methods → claims),
note where each load-bearing statement lives so Step 3 can trace
back to it.

Write the provisional `result.json` now.

### Step 2 — Run the signal inventory (support, not verdict)

Run `inventory_signals.py` on the manuscript text (see below).
It reports candidate AI-feature signals with line anchors:
hedge stacking, generic-transition density, list parallelism,
vague attribution, emphasis markers, comparisons and degree
rankings with/without a numeric baseline. Use it to (a) confirm
which formal features each candidate actually contains, and (b)
notice feature *density* around a candidate. The script's output
is inventory support only: a signal count is never a verdict,
and signals outside the candidate list never create new
candidates. Attach the script's real output (or its failure) to
`evidence`.

### Step 3 — The three tests (the actual judgment)

For each candidate, read its sentence, the adjacent sentences,
and — when the candidate touches a claim, a method, or a limit —
the passage that establishes that claim, method, or limit
elsewhere in the manuscript. Then run three tests in order:

**Test A — Function: what work is this expression doing here?**
Classify the candidate's contextual function, in plain words:
formal definition / method step or sequence / condition or
applicability limit / negation scope / evidence qualification
(sample, population, negative result) / conclusion boundary /
causal limitation / measurement corroboration / result
interpretation / ethics or value boundary / proposition
statement / pure connective or packaging (transition, emphasis,
restatement with no new content). A candidate can carry two
functions (e.g. emphasis wording wrapped around a real limit) —
name both; the protective one governs.

**Test B — Defect: is there a concrete editorial problem?**
A defect must be statable without mentioning AI style:

- *Factual risk* — the expression asserts more than the
  manuscript's own evidence supports: causal language over
  observational data, a management prescription generalized
  past the studied system, "significant" with no test reported.
- *Meaning distortion* — a comparison or ranking with no
  baseline the reader can check; a negation whose scope is
  ambiguous enough to flip the reading; degree words ordering
  things the text never measures.
- *Reporting-norm violation* — the expression breaks a norm of
  the genre (e.g. results announced in the methods, conclusions
  stated before their evidence) in a way that misleads.
- *Readability harm* — zero-information packaging that buries
  the claim: the same result announced twice, emphasis that
  points at nothing, scaffolding ("首先…其次…最后") carrying
  no logical order.

If none of these can be stated concretely for this candidate in
this context, there is no defect, whatever the phrasing resembles.

**Test C — Counterfactual: what breaks if it changes?**
Ask: if this expression were deleted or flattened, what
information or function would be lost? If the answer names real
content (a condition, a boundary, an order, a baseline, a
negation scope) and Test B found no defect, the verdict is
应保留 and the handling direction names what is being protected.
If the answer is "nothing is lost" and Test B found packaging
harm, the verdict is 应修改 with a light-touch direction. If
Test B found a factual defect, the verdict is 应修改 even though
content would change — the direction then specifies the
must-not-lose information that any fix has to preserve.

### Step 4 — Grade severity, assign verdict and direction

Severity grades (recorded per candidate; the verdict stays
binary):

| Grade | Meaning | Verdict |
|---|---|---|
| S0 | Harmless stylistic trait; function intact, no defect | 应保留 |
| S1 | Mild packaging: zero-information wording, removal loses nothing | 应修改 (light touch) — only when loss is demonstrably zero; otherwise 应保留 |
| S2 | Genuine defect: factual risk or meaning distortion in context | 应修改 (substantive) |
| S3 | Severe: evidence-boundary breach, causal overreach, norm violation that misleads | 应修改 (substantive; escalate to author when the fix needs facts only the author holds) |

Decision matrix for the handling direction:

- **应保留** → direction names the protected function and why it
  must stay (definition / condition / method order / evidence
  limit / conclusion boundary …). "Looks fine" is not a reason.
- **应修改 · light touch** → direction names the exact packaging
  element to clean and the functional carrier that must survive
  untouched (e.g. "清理无信息量的强调语；其后的适用条件是证据边界，须原样保留其功能").
- **应修改 · substantive** → direction names the proposition-level
  problem (what over-claims, what baseline is missing, what
  scope is exceeded) and the must-not-lose information any
  correction must preserve.
- **应修改 · escalate to author** → when the defect is real but
  correcting it requires facts, data, or intent only the author
  holds (data–conclusion mismatch, unclear referent, ethics
  wording). Direction states the question for the author; the
  editor does not silently resolve it.

Tie-breaking rules (apply in this order):

1. Protective function + no concrete defect → 应保留， always.
2. Concrete defect + protective function in the same span →
   应修改， but the direction cleans only the defective element
   and explicitly protects the functional carrier. Never
   propose deleting the carrier.
3. Defect suspected but not demonstrable from the given
   context → 应保留， record the suspicion in `uncertainties`.
   Suspicion is not a defect.
4. Style resemblance with no defect → 应保留 (S0). The feature
   is still listed under observed features — inventory is
   honest even when the verdict is keep.

### Step 5 — Consistency and coverage pass

Before writing the final file:

1. **Coverage**: every candidate id from the input appears
   exactly once, in input order, with all fields filled.
2. **Consistency**: the same formal feature judged differently
   in two candidates must differ for a stated contextual reason
   (different function, different evidence). If no reason can be
   stated, align the verdicts.
3. **No-rewrite audit**: no handling direction contains
   replacement prose; directions are operations, not sentences
   to paste.
4. **Defect audit**: every 应修改 names a Test-B defect in
   context terms. Any verdict whose only justification is
   "AI 式表达 / 常见 AI 词" is reversed to 应保留 or re-justified.
5. **Protection audit**: every 应保留 names its protected
   function; every 应修改 names its must-not-lose information.

## Worked patterns (the distinctions that decide cases)

- **Comparison sentence, two fates.** "与对照组相比，处理组
  生物量高 23%（图 2）" — baseline, quantity, evidence link:
  S0 应保留； the comparison *is* the result. "该方法明显优于
  传统方法" with no baseline, quantity, or citation anywhere in
  the section — S2 应修改： ranking without a checkable
  referent; direction: supply the comparison basis or downgrade
  to what the data show; must-not-lose: the direction of the
  reported difference, if the data support one.
- **Numbering that encodes order.** "（1）清洗样本；（2）称量；
  （3）烘干至恒重" in methods — the numbers carry sequence:
  应保留， protect method order. "首先…其次…最后…" wrapping
  three independent observations with no logical order — S1
  应修改 light touch: scaffolding carries nothing; the three
  observations themselves are must-not-lose.
- **Emphasis wrapped around a limit.** "值得注意的是，本结论
  仅适用于干旱年份的样本" — emphasis wording (packaging) +
  applicability limit (protection). Verdict: 应修改 light touch
  *only* against the emphasis shell, with the limit named as
  must-not-lose; or 应保留 if the emphasis genuinely marks the
  boundary for the reader. What is never acceptable: a
  direction that removes or weakens the limit itself.
- **Hedge stack vs real qualification.** "可能在一定程度上
  或许提示…" triple hedge on a claim the data actually support
  directly — S1/S2: the stack adds fog, not information.
  "在本样本量下未观察到显著差异" — single precise qualifier
  carrying a negative result and its scope: S0 应保留， protect
  negation scope and sample limit.
- **Observational data, causal costume.** "结果表明，施肥
  导致物种丰富度下降" where the design is observational and
  the discussion itself lists confounders — S3 应修改
  substantive: causal verb overruns the design; direction:
  causal strength must come down to association level (or the
  author supplies the causal warrant — escalate if the
  manuscript elsewhere claims a controlled design).
- **Vague attribution.** "研究表明该效应普遍存在" with no
  citation in the paragraph or reference list entry reachable —
  S2 应修改： attribution without a source. Same sentence with
  a citation attached to the claim — S0 应保留.
- **Measurement corroboration.** "两种方法测得的趋势一致"
  stated after both methods' results — this is evidence
  structure, not restatement: 应保留. The same sentence
  repeated verbatim in the conclusion with no new function —
  S1, light touch.

## The inventory script (auxiliary)

`inventory_signals.py` (stdlib only) scans a UTF-8 text file
and reports, with line anchors:

- hedge stacking (sentences with ≥2 hedge markers);
- generic-transition density (count and per-1000-chars rate);
- list parallelism (numbered enumerations, 首先/其次/最后
  scaffolds, 、-joined triplets);
- vague attribution （研究表明 / 有研究指出 / studies show …
  with no citation marker in the same sentence);
- emphasis markers （值得注意的是 / 至关重要 / notably …);
- comparisons and degree rankings, split into those with a
  numeric/citation baseline in-sentence and those without.

Usage: `python3 inventory_signals.py manuscript.txt [--json]`.
Exit code 0 = scan completed (signals may be present); 2 =
input unreadable. The output header states in plain language
that counts are inventory support, not verdicts. The script
cannot judge function or defect; a clean scan does not certify
a manuscript, and a dense scan does not condemn one. Every
verdict still comes from the three tests.

## Delivery contract

`result.json` outer fields:

- `case_id`: the fixed case id from the input.
- `result`: a list with one object per candidate, in input
  order, each containing:
  - `candidate_id` — exactly as given in the input;
  - `observed_features` — the formal features actually present
    in the span, in plain language (e.g. "比较句 + 程度副词，
    句内无数值基线"), never just a stock label;
  - `verdict` — `应修改` or `应保留` (binary, no other value);
  - `severity` — S0 / S1 / S2 / S3 as graded in Step 4;
  - `contextual_function` — what work the expression does here
    (Test A), including dual functions when present;
  - `evidence` — traceable basis: the candidate sentence quoted,
    the adjacent sentence or establishing passage relied on, and
    its location (section / paragraph / line anchor) so a
    reviewer can re-check in the original;
  - `handling_direction` — for 应保留： the protected function
    and why it stays; for 应修改： the exact element to clean,
    the must-not-lose information, and the direction of the fix
    (light touch / substantive / escalate to author). No
    replacement text.
- `evidence` (outer): method record — inputs read, candidate
  coverage check result, the inventory script's real output or
  its recorded failure, and any configuration used.
- `status`: 成功 / 部分完成 / 无法判断 / 失败 + reason.
- `uncertainties`: suspected-but-undemonstrable defects,
  out-of-scope observations, conflicting context, missing
  materials, and applicability limits of the judgments.

## Failure handling

- Candidate anchor missing or unreadable → judge the remaining
  candidates, mark the case 部分完成， name the missing id in
  `uncertainties`. Never invent its content or guess a verdict
  for text that cannot be read; if a verdict field is
  unavoidable, record 应保留 with severity S0 and an explicit
  "anchor unreadable — no judgment made" note in its evidence,
  so coverage stays complete without fabricating a judgment.
- Manuscript context insufficient for Test A/B (e.g. truncated
  input) → apply tie-break rule 3 （应保留 + recorded suspicion)
  and mark 部分完成 if the gap affects more than isolated
  candidates.
- Conflicting statements inside the manuscript (results vs
  discussion disagree) → judge the candidate against the
  manuscript's own strongest evidence, flag the conflict in
  `uncertainties`, and use escalate-to-author where the fix
  depends on resolving it. Triage is not adjudication.
- Script unavailable or failing → proceed with the manual
  three tests and state in `evidence` that the mechanical
  inventory was not run.
- Author scope / lock requirements in the input restrict what
  may be touched → a candidate inside a locked span can still
  receive 应修改 only as an escalate-to-author direction;
  locked protective content is never directed for deletion.

## Configuration

Adaptable per run, recorded in outer `evidence`: manuscript
genre (review / empirical paper / proposal / report), language
(zh / en), venue reporting norms supplied in the input, author
editing scope and locked spans, and any terminology or
study-design notes provided with the case. Defaults are the
rules above. Configuration may add genre-specific defect types
to Test B, but it may never relax the protective categories,
the binary verdict, the no-rewrite rule, or tie-break rule 1.

## Bundled resources

- `inventory_signals.py` — the signal-inventory script
  (stdlib only; inventory support, never a verdict source).
- `triage-matrix.md` — one-page function × defect decision
  matrix with severity mapping and tie-break rules.
- `sample-clean.txt` / `sample-defects.txt` — the two self-test
  samples (a clean academic paragraph set and a defect-laden
  one).
- `self-test.md` — the samples with per-candidate triage
  verdicts, the script's real outputs, and what the exercise
  does and does not establish.
