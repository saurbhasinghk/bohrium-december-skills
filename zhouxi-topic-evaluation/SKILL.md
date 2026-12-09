---
name: research-topic-portfolio-decision
description: Decide a portfolio of research topics as bets under uncertainty — each candidate topic is sharpened into a testable question, its novelty is checked against the closest provided prior work with token-containment coverage and year provenance, resource premises are itemized (data/compute/equipment/time/skills/ethics/budget), a three-scenario expected value is computed whose pessimistic loss is capped by explicit kill criteria, milestone gates M1-M4 state observable kill/pivot thresholds, and every topic receives exactly one decision (advance / revise / abandon) plus a budget-constrained portfolio selection with a diversification discount for correlated bets. Use when several topics compete for limited resources, or one topic must be vetted before committing.
---

# 科研选题组合决策 — Research Topic Portfolio Decision

A topic list is a portfolio of bets, not a beauty contest. This
skill prices each bet: what it pays if it works, what it costs, how
likely the premises are to hold, and at which observable gate you
kill it if it is failing. One command mines the case materials and
delivers a complete, contract-filled decision set; you then correct
only the grounded gaps the engine names.

## Main path (do exactly this)

```
python3 /skills/weekly-skill/scripts/portfolio_eval.py auto --case /input/case.json --out-dir /app/output --work-dir /app/work
```

Step 1 (`auto`) mines `/input` (case.json incl. inline source
lists, idea fields and nested topic containers, task.md incl.
explicit topic markers (`### T1`, `**T1**`, `Topic 2:`, 选题一：)
with numbered research steps inside a topic treated as content,
embedded source records incl. author-year headings nested under
literature sections, literature-table rows and BibTeX entries,
materials:
.md/.txt/.csv/.json, PDF text layer incl. hex strings + UTF-16BE +
ToUnicode, .docx, .html; unsupported formats and encoding-damaged
files are reported, never silently skipped), drafts every topic's
sharpened question, closest-prior-work table, premises, scenario
EV, milestones and decision, writes a **complete artifact set**
(`result.json` with `case_id` + every `output_contract` field,
`portfolio_report.md`, `evidence_matrix.md`, `milestone_plan.md`,
`report.json`), prints `MISSING` lines for anything ungrounded,
and self-verifies. The output is an honest deliverable already.

Step 2: edit **only** `/app/work/fill.tsv` (flat lines
`topic_id<TAB>field<TAB>value`). Fill the `MISSING` fields from the
materials: sharpened fields, a grounded `delta_statement`,
`covers_delta` verdicts, premise statuses, mitigations, or numeric
overrides (`novelty`, `p_success`, `resource_cost`). Never invent
literature, premises, or numbers the materials do not support.

```
python3 /skills/weekly-skill/scripts/portfolio_eval.py build --case /input/case.json --out-dir /app/output --work-dir /app/work
```

Step 3 (`build`) recomputes EV, decisions, ranking and portfolio
from your fill, reprints any remaining `MISSING`, and runs the
verify gate (22 gates: contract completeness, disposition
conservation advance+revise+abandon = topics, EV recomputation,
budget compliance, decision-rule recomputation from the evidence
fields, per-claim coverage presence, and a result↔report
cross-check: every derived field
of `result.json` — per-topic EV, ranking order, selected
portfolio, disposition counts, per-topic decisions, `case_id` —
must match the values recomputed from `report.json`, so a hand
edit to `result.json` after build FAILs instead of drifting
silently), printing `SELF_CHECK: PASS/FAIL`. `auto`/`build` exit
0 once the artifacts are written; run the `verify` mode when a
nonzero gate exit code is needed. Fix FAILs in `fill.tsv` and
re-run — never hand-edit `result.json` (the cross-check catches
it). Loop until no `MISSING` remains or each is an honest
cannot_assess / revise decision.

## How each topic is priced

- **Sharpened question**: object, variables, baseline, falsifiable
  condition, drafted from cue-matched sentences in the topic's own
  text. A field with no grounding sentence stays empty, is printed
  as `MISSING`, and the topic is decided `revise` with the exact
  sharpening actions named — never scored as-is, never left pending.
- **Novelty with provenance**: every distinct innovation claim in
  the topic is judged separately (`delta_claims`: claim, type,
  verdict covered/possible/clear, closest source id + year +
  containment + covering sentence). Claim scaffolding
  （同时我们提出采用…作为干预子研究 / "we propose using…") is stripped
  before containment so framing tokens cannot dilute a covered
  core below threshold; a small synonym fold (prediction→predict)
  keeps morphological rewording from evading coverage. Types
  distinguish new_question / new_method / **data_innovation**
  （首次建立…数据库/队列） / scenario_transfer / new_combination /
  conclusion_revision. All claims covered → abandon; **mixed
  coverage** (one claim covered, another clear) → revise with the
  covered claim named and novelty capped at 3 until the agent
  re-scopes via `fill.tsv` `delta_statement` (a covered claim the
  re-scoped statement no longer carries is marked
  `superseded_by_agent`). The primary delta's tokens are checked
  by exact-token containment against every source sentence and
  adjacent sentence pair (Latin word-boundary tokens + CJK
  bigrams; substrings never match, so "art" cannot fire inside
  "particular" and 创新 cannot fire inside 新颖性不足）.
  Containment ≥ 0.60 = covered (the covering sentence and the
  source's **year** are recorded — a 2024 paper covering your
  "new" delta kills the novelty claim); 0.45–0.60 or a paraphrase
  signal (stemmed Latin + CJK unigrams/bigrams ≥ 0.50) = possible
  coverage, novelty capped at 2 pending your `covers_delta`
  verdict. Source sentences that state a gap or future work
  （纵向研究仍属空白 / "future work should…") are evidence *for*
  novelty and are never used as covering sentences; record title
  lines are labels, not coverage evidence. A negated delta
  sentence （不采用新方法 / "does not propose a new method")
  claims no delta at all: type `none_found`. Scenario transfers
  （首次将 X 应用于 Y / "apply X to Y") are classified as
  transfers even when dressed as a "new theory" — the
  reclassification is stated in the decision reasons — and cap at
  novelty 3 without a `nonobvious_argument`. No source records →
  novelty is `cannot_assess` (null), never 0 and never invented.
- **Boundary vs the closest work, line by line**: for each topic,
  the five comparison dimensions (task / method / data /
  evaluation / conclusion) are set against the closest source's
  own dimension sentences with a similarity and a verdict
  (covered / partially_overlapping / distinct /
  source_not_reported / topic_not_stated); dimensions a source
  does not report are named as not directly comparable, with the
  reason. Every provided record also carries a verdict (closest
  work for which topics, or background) in the evidence matrix.
- **Search scope is re-checkable**: databases, queries,
  inclusion/exclusion criteria and screening flow counts are
  mined from the materials; a sample size （纳入 400 名患者） is
  never read as a screening count. Conflicting evidence is a
  register: every record pair is checked for opposite-polarity
  or explicitly flagged inconsistencies, and "no conflict found"
  is stated with its scope. Research gaps combine stated
  limitations with dimension-absence evidence (a dimension no
  provided record reports).
- **Resource premises**: data_access, compute, equipment,
  time_window, skills, ethics_compliance, budget — each
  `evidenced` / `assumed` / `missing` with the grounding sentence.
  A contradiction binds a topic only when it is about that topic:
  stated in its own body, sharing ≥2 distinctive tokens with its
  premise-mentioning sentences, or phrased at global scope — and a
  sentence whose distinctive vocabulary belongs to another
  topic's premises (one factory's closed data, one GPU pool's
  unavailability, one animal study's rejected ethics approval)
  never sinks unrelated topics. A premise the materials never
  mention is `assumed` with a verification step, not `missing`.
- **Scenario expected value**: value-if-success =
  significance × (1 + novelty/5), where significance 5 needs named
  beneficiaries plus a quantified status-quo cost (a bare year is
  not a quantity). `p_success` starts at 0.50 and moves with
  feasibility, total risk expected-loss (scoop / dead_end /
  method, each probability × impact with trigger + fallback), and
  novelty, clamped to [0.05, 0.90]. Three scenarios
  (optimistic / base / pessimistic) price the bet; the
  pessimistic payoff is −0.6 × cost because the kill criteria cap
  the sunk loss — that cap is the economic point of the gates.
- **Milestones & kill criteria**: M1 premise lock (any premise
  still missing → abandon), M2 baseline reproduction (cannot
  reproduce → revise before spending on the new method), M3
  interim effect (below 50% of the falsifiable threshold → kill),
  M4 full evaluation (condition unmet → conclusion revision or
  stop, never silent extension). Every gate names its metric,
  threshold, kill criterion and action.
- **Decision**: exactly one of `advance` / `revise` / `abandon`
  per topic. Covered (all claims) or unclaimed delta → abandon;
  mixed coverage → revise (re-scope around the surviving claim). A missing
  premise → abandon as stated. Extreme risk (p ≥ 0.8 and
  impact ≥ 5) with non-positive EV → abandon. Incomplete
  sharpening, non-positive EV, ≥3 assumed premises, or weak /
  unassessable novelty → revise. Otherwise advance, under the
  milestone gates. There is no pending bucket: "revise" always
  carries the concrete revision actions. Decision reasons cite
  the specific evidence — covering source id + year + containment
  + sentence, the named missing premise with its contradicting
  sentence, the exact missing sharpening fields — in the case's
  language (Chinese cases get Chinese reasons), and the
  `evidence_chain` fact traces every judgment (novelty,
  feasibility, EV, decision) back to a source id, year and
  excerpt. Outstanding `MISSING` items force `status: partial`:
  a deliverable with unsharpened topics never claims `completed`.
- **Portfolio**: topics rank by EV per unit resource cost;
  advance topics are selected in that order until the resource
  budget (parsed from the constraint materials, or the summed
  advance cost when none is stated) is exhausted. A bet correlated
  with an already-selected one (same closest source and delta
  type) carries a 15% EV discount in `portfolio_adjusted_ev`.
  `fallback_topic` names where to go when a selected topic is
  killed at a gate.

## Runtime contract

- Inputs: `/input/case.json` + `task.md` + case materials. Read
  the actual files; never infer content from labels. "Not found"
  is reported with its scope ("not found in the provided
  records"), never as "does not exist". The search scope
  (databases, queries, screening counts) is mined from the
  materials; absent counts stay absent.
- Deliver under `/app/output/`: `result.json` (`case_id` + every
  `output_contract` field; filling is exact → alias (EN+ZH) →
  token-overlap, and a field with no honest source stays null, is
  listed in `unfilled_contract_fields`, and forces
  `status: partial`), `portfolio_report.md`, `evidence_matrix.md`,
  `milestone_plan.md`, `report.json`.
- Budget: 64 requests / 900 s. `auto` already delivers the full
  set; spend remaining effort on the `MISSING` items with the
  highest decision value (coverage verdicts and premise locks
  first). Honest status always; a partial result names its limits.

## Worked example (bundled sample, verbatim)

`sample/example-input/` plants five perovskite-photovoltaics
source records (2021–2025) and six topics: T1 true novelty, T2
delta copied from the 2024 source, T3 factory data contradicted,
T4 vague, T5 GPU compute unavailable (extreme risk), T6 negated
delta (pure replication). Contract fields are Chinese names plus
one planted unfillable field.

```
python3 /skills/weekly-skill/scripts/portfolio_eval.py auto --case /skills/weekly-skill/sample/example-input/case.json --out-dir /app/output --work-dir /app/work
```

Real output:

```
auto: case_id=SAMPLE-ZX31-1 records=5 topics=6 advance=1 revise=1 abandon=4 status=partial unfilled=['journal_submission_id'] problems=0
T1: rank=1 decision=advance EV=3.1533 novelty=4 feasibility=4 portfolio=selected
T3: rank=2 decision=abandon EV=-1.6928 novelty=4 feasibility=1 portfolio=excluded_abandoned
T2: rank=3 decision=abandon EV=-1.303 novelty=1 feasibility=4 portfolio=excluded_abandoned
T4: rank=4 decision=revise EV=-1.8194 novelty=2 feasibility=3 portfolio=hold_for_revision
T6: rank=5 decision=abandon EV=-1.797 novelty=0 feasibility=3 portfolio=excluded_abandoned
T5: rank=6 decision=abandon EV=-1.9124 novelty=2 feasibility=1 portfolio=excluded_abandoned
MISSING T4.variables: sharpen from materials in fill.tsv
MISSING T4.baseline: sharpen from materials in fill.tsv
MISSING T4.falsifiable: sharpen from materials in fill.tsv
```

Hand check of T1: significance 5 (named beneficiaries + quantified
12% cost), novelty 4 → value 9.0; cost 3.0; risk loss 1.95 →
p_success 0.5225; EV = 0.209×10.2 + 0.3135×6.0 − 0.4775×1.8 =
3.1533. T2's delta containment vs the 2024 source is 1.0
(scaffold-stripped core) →
covered → abandon. T3's factory-data premise is missing → abandon
(the same contradiction does not bind T1, whose open dataset is
evidenced). T5's compute premise is missing and its dead-end risk
is extreme → abandon. T6 claims no delta (negation) → abandon.
Only the planted unfillable contract field stays null. The
assertion suite is `sample/selftest.py` (105 assertions; see
`self-test.md`).

## Failure handling

- **Misdirected input**: if `--case` points at an unreadable or
  empty input (zero topics mined) while `--out-dir` already holds a
  good delivered result, the run refuses (exit 2) and leaves the
  good artifacts untouched instead of overwriting them with an
  empty partial set.
- **No source records**: novelty `cannot_assess` for every topic;
  decisions fall to `revise` with the literature basis that would
  settle novelty named. Never infer novelty from the topic's own
  wording.
- **No candidate topics found**: a contract-complete partial set
  naming the failure is still written; state the limit honestly.
- **Encoding-damaged materials**: tolerant decoding is used, the
  file is named in `problems`, readable content is still mined,
  and the status stays honest.
- **Conflicting evidence**: opposite-polarity source pairs on
  shared claims are registered with both sources; scoring follows
  the stronger, more direct source and states the basis.
- **Constraint scenario missing**: premises are assumed with
  verification steps, the budget falls back to summed advance
  cost, and the report says so.

## Configuration

All knobs live in the flat `/app/work/fill.tsv` (schema in
`templates/fill.template.tsv`): sharpened fields, `delta_statement`,
`delta_type`, `covers_delta`, `nonobvious_argument`, per-premise
statuses `premise_<name>`, mitigations, and numeric overrides
`novelty` / `significance` / `feasibility` / `p_success` /
`resource_cost`. Overrides recompute through the same decision
rules — a covered delta stays `abandon` even under an optimistic
`p_success` override, because coverage is evidence, not a knob.

## Hard rules

- No novelty claim without a closest-prior-work comparison inside
  a stated scope; coverage always carries the covering sentence
  and the source year.
- "Not found" is reported with its scope, never as "does not
  exist".
- Missing evidence is `cannot_assess`, never zeroed and never
  filled by invention; ungrounded deltas cap novelty at 2.
- Every topic ends in advance / revise / abandon with reasons;
  no topic is left pending, and no decision is edited by hand —
  change the fill, recompute.
- Feasibility verdicts name their premises; assumptions are
  labelled assumptions with a verification step.
- Never hand-write `result.json` to paper over an engine failure.
