---
name: toulmin-warrant-audit
description: Audit a scientific paper's logic with a Toulmin warrant audit — decompose every checkable claim into claim/grounds/warrant/backing/qualifier/rebuttal, build a warrant graph, measure modality-rung and scope-lattice distance between grounds and claim, recompute numeric direction and negation polarity, and keep a commitment ledger of introduction promises vs delivery. Every claim leaves as supported / overclaimed / contradicted / unsupported with a verbatim anchor and an executable repair. Use when a manuscript's reasoning must be checked claim-by-claim against its own evidence.
---

# Toulmin Warrant Audit — 论文逻辑与论证审查

## Do this first — one command runs the whole pipeline

```
python3 /skills/weekly-skill/warrant_audit.py auto --input-dir /input --out-dir /app/output --work-dir /app/work
```

`auto` discovers the manuscript under `/input` (any layout),
parses sections and sentences (short sentences count),
decomposes every checkable claim into Toulmin slots, builds
the warrant graph, grades every claim, and writes a complete
contract-filled artifact set to `/app/output` (`result.json`
carries `case_id` and every `output_contract` field). A
deliverable exists from this moment — improve it, never
start over.

Step 2 — review one flat file. Read
`/app/work/review_checklist.md`; where you disagree with a
script verdict, edit only that row of
`/app/work/agent_notes.tsv` (`claim_id`, `agent_verdict`,
`warrant_note`, `repair`, `note`). Verbatim anchors only;
never invent manuscript text, numbers or quotations.

Step 3 — build and verify:

```
python3 /skills/weekly-skill/warrant_audit.py build --case /input/case.json --out-dir /app/output --work-dir /app/work
python3 /skills/weekly-skill/warrant_audit.py verify --out-dir /app/output --case /input/case.json
```

Finish when `verify` prints PASS. `MISSING: <fields>` names
contract fields with no honest source — they stay `null` and
force `status=partial`; that is a correct finish, not a gap
to fill by invention. Budget: 64 model requests / 900 s;
spend them on the checklist, abstract/results/conclusion
first.

## Method — Toulmin warrant audit (what the script really does)

1. **Slot decomposition (槽位分解).** Every checkable
   sentence becomes a claim row anchored
   `MS §<section> ¶<p> S<s>`, split into Toulmin slots:
   claim, grounds (results anchor + values), warrant
   (the inference licence, measured as modality rung
   speculative 1 < associational 2 < causal 3 < proof 4),
   backing, qualifier (scoped vs universal), rebuttal
   presence. Attribution (author claim / reported view /
   hypothetical / control-or-design) is fixed first —
   reported views and hypotheticals are never judged as
   author assertions.
2. **Warrant-graph grading (承重图判定).** The script
   builds a grounds→claim graph and grades each claim by
   measured distances, accumulating *all* violations:
   warrant gap (claim rung exceeds grounds rung, e.g.
   proof/causal wording on correlational grounds);
   scope widening (universal quantifiers on narrow
   grounds, with the actual n); numeric mismatch
   (numbers are extracted including values directly
   before Hanzi units — `320名` vs grounds `32名` —
   citation markers stripped first); polarity conflict
   (significance asserted while grounds report
   non-significance; negation-aware and token-boundary
   matched, so `insignificant` never supports
   `significant`); direction reversal (with outcome
   polarity, e.g. shorter time = improvement);
   circularity (conclusion restates an abstract claim
   with no intervening grounds). Verdicts: `supported`,
   `overclaimed`, `contradicted`, `unsupported` — no
   pending bucket; every claim carries basis + repair.
3. **Commitment ledger + term registry (承诺账本).**
   Introduction/abstract promises (将考察/将检验/aims to…)
   are ledgered and checked for delivery in
   methods+results (promised variables such as 等动机对照
   must actually appear); term definitions are registered
   and divergent redefinitions flagged by token Jaccard.
   Coverage resolves all six classes every run:
   argument_chain, factual_verification,
   citation_support, method_design, statistical_reporting,
   academic_norms — each checked / routed /
   not_applicable with a reason, never silent.

Severity follows consequence for the main conclusion:
`critical` (contradicted or proof-level overclaim in
abstract/conclusion), `major` (warrant gap, scope widening,
unfulfilled commitment, term drift), `none` (supported).

## Runtime contract

- Inputs: `/input/case.json`, `/input/task.md`, manuscript
  under `/input/` in any layout (txt/md/PDF; PDF via
  `pdftotext` with a zlib stream fallback). Read the files
  `auto` names; never infer content from labels.
- Deliver under `/app/output/` (script-written):
  `result.json` (`case_id`, honest `status`, **every**
  `output_contract` field — filled by exact name, alias,
  or token overlap, else `null` + `unfilled_contract_fields`
  + printed `MISSING`), `argument_ledger.json`,
  `review_report.md`, `findings.md`, `repairs.md`.
- Short sentences are first-class: a 5-character result
  sentence (「无显著差异。」) is inventoried and graded.
  Numbers before Hanzi units, percentages and p-values
  are extracted; mojibake/encoding damage is counted and
  forces `partial`, never silently repaired into claims.

## Your review step — where judgment is needed

The script measures lexical warrant distance; it cannot
see semantic warrants. On the checklist: (a) `overclaimed`
— is there an unstated but legitimate warrant in the text
(a design feature the markers missed)? If so, override
with the anchor in `warrant_note`. (b) `supported` —
does the grounds span support *this* claim, or only the
same topic? Related is not supported; downgrade.
(c) Alternative explanations — name the strongest
unexcluded alternative for causal claims and check the
repair names it. (d) Cross-section nuance the markers
miss (a qualifier dropped between results and
conclusion). Overrides land in `change_records`.

## Failure handling

- **Unreadable/scanned PDF, missing sections, truncation**
  — affected claims grade `unsupported` with the reason
  named; the full artifact set is still written with
  `status=partial`. Absence findings are re-examined
  against truncation before they stand.
- **No readable manuscript at all** — `auto` still writes
  the contract-complete partial set naming the failure.
- **Budget exhaustion** — the `auto` artifacts are already
  a complete honest deliverable; run `build` once, stop.

## Worked example (bundled fictional sample)

```
python3 /skills/weekly-skill/warrant_audit.py auto --input-dir sample/input --out-dir sample/out --work-dir sample/work
python3 /skills/weekly-skill/warrant_audit.py build --case sample/input/case.json --out-dir sample/out --work-dir sample/work
python3 /skills/weekly-skill/warrant_audit.py verify --out-dir sample/out --case sample/input/case.json
python3 sample/selftest.py
```

Expected (Chinese night-running manuscript, 12 claims):
8 findings — warrant gap + scope widening on the proof
claims, `320名` vs `32名` numeric contradiction with
polarity conflict, unfulfilled 等动机对照 commitment,
「体测成绩」 term drift, circular conclusion; short
sentence 「无显著差异。」 inventoried; reported-view and
`insignificant` substring guards hold; verify PASS,
status `partial` only because the sample contract holds a
deliberately unfillable field. Fictional sample, not a
formal case answer. See `self-test.md`.

## Hard rules

- No verdict without a verbatim anchor + basis; no
  finding without an executable repair (downgrade the
  rung, restrict the scope, correct the number, deliver
  or withdraw the commitment).
- Distinguish error / insufficient evidence / advisory;
  this audit judges claim–grounds fit, it does not
  replace peer review, and says so in the output.
- Never invent manuscript text, numbers, citations or
  replacement results. Unconfirmable items are named
  with the missing material, not filled.

## Bundled resources

- `warrant_audit.py` — single-file driver
  (`auto`/`init`, `build`, `verify`). Python 3 standard
  library only; no installation.
- `sample/input/` — fictional self-test case;
  `sample/selftest.py` — truth-set assertions.
- `self-test.md` — recorded real runs, differentiation
  note, known limits.
