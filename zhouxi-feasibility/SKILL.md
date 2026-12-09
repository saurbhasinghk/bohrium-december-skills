---
name: zhouxi-feasibility
description: Assess whether an experiment plan can actually be executed as written with a gate-and-margin audit — the plan is treated as a bundle of quantitative claims, every number is extracted from the plan text with file:line anchors and cross-footed by an independent path (budget parts vs claimed totals, groups x replicates vs stated N, DAG critical path vs window, equipment interval conflicts, sample-reachability funnel with attrition inflation and a normal-approximation power check), each resource dimension is a gate whose PASS/TIGHT/FAIL verdict comes from a quantitative margin (>=10% / 0-10% / <0) plus a stress test, and the feasibility verdict is derived from gate outcomes with a numerically computed minimal fix per failed gate. Use whenever a task asks to evaluate the feasibility of an experiment plan （实验方案可行性评估）.
---

# Gate-and-Margin Feasibility Audit — 实验方案可行性评估

## Do this first — one command runs the whole pipeline

```
python3 /skills/weekly-skill/gate_margin_audit.py auto --case /input/case.json --task /input/task.md --input-dir /input --out /app/output --work /app/work
```

`auto` discovers the plan and constraint materials under
`/input`, extracts every quantitative claim with a file:line
anchor, cross-foots each claim by an independent path, scores
every resource gate by its quantitative margin, stress-tests
the gates, and immediately writes a complete, contract-filled
artifact set to `/app/output` (`result.json` with `case_id` and
every `output_contract` field, `feasibility_report.md`,
`gate_ledger.json`). A deliverable exists from this moment —
improve it, never start over. `auto` refuses to overwrite a
good artifact set when the input directory is wrong.

Step 2 — review one flat file. Read `/app/work/review_checklist.md`;
where you disagree with a script gate verdict, edit only that
row of `/app/work/agent_judgments.tsv` (`gate_id`,
`script_verdict`, `agent_verdict`, `anchor`, `note`). Overrides
require a verbatim anchor and a note. Never invent prices,
equipment specs, lead times, sample availability or approvals.

Step 3 — build and verify:

```
python3 /skills/weekly-skill/gate_margin_audit.py build --case /input/case.json --task /input/task.md --input-dir /input --out /app/output --work /app/work
python3 /skills/weekly-skill/gate_margin_audit.py verify --case /input/case.json --task /input/task.md --input-dir /input --out /app/output --work /app/work
```

Finish when `verify` prints PASS. `MISSING: <fields>` names
contract fields with no honest source — they stay `null`, are
listed in `unfilled_contract_fields`, and force
`status=partial`; that is a correct finish, not a gap to fill
by invention. `result.json` written means exit 0; only a
`verify` FAIL exits nonzero. Budget: 64 model requests / 900 s;
spend them on the judgment gates, not on re-doing arithmetic.

## Method — gates and margins, not impressions

A plan that "reads reasonably" can still be unexecutable:
totals that do not add up, a critical path longer than the
window, a sample pool smaller than attrition-inflated demand,
one instrument booked by two parallel steps, an approval that
was never obtained. This skill therefore never scores a plan
by impression. It treats the plan as quantitative claims and
derives the verdict:

1. **Claim ledger （声明台账）.** Budget lines, step durations
   and dependencies, sample structure, parameters with finite
   domains, and equipment with status/units/lead times are
   extracted from the plan text (tables and key-value lines),
   each with a `file:line` anchor and the verbatim quote. Every
   claim is recomputed by an independent path: line totals vs
   claimed totals, groups × replicates vs stated N, DAG longest
   path vs window. A mismatch is itself a FAIL gate
   (`G-ARITH-*`): a self-contradictory plan cannot be approved
   on either reading.
2. **Gates with margins （门槛-裕量）.** Each dimension is a gate:
   `G-BUDGET`, `G-TIME`, `G-EQUIP*`, `G-POWER`,
   `G-SAMPLE-REACH`, `G-PARAM`, `G-DESIGN`, `G-RISK`,
   `G-ETHICS`. Where a margin exists, the verdict is
   mechanical: headroom ≥ 10% → `PASS`, 0–10% → `TIGHT`,
   < 0 → `FAIL`. Missing evidence is a `FAIL` conclusion with
   decision `supply-evidence` — "not written" is never
   "satisfied", and there is no pending bucket: every gate and
   every risk leaves with a conclusion and a decision
   (`proceed` / `condition` / `stop` / `supply-evidence`).
3. **Stress test （压力测试）.** All gates are recomputed with
   durations ×1.20, prices ×1.15 and attrition +10pp. A gate
   that passes at face value but breaks under stress is named
   fragile; fragility alone caps the verdict at
   `FEASIBLE_WITH_CONDITIONS`.
4. **Reachability, not just totals （可达性）.** Samples are a
   funnel: independent n required by the stated effect size
   (normal approximation, `n = ceil(2(zα/2+zβ)²/d²)`; repeated
   measures do **not** count as independent samples) vs planned
   replicates; attrition-inflated demand vs source pool;
   throughput × window vs demand. Equipment is interval
   scheduling: steps sharing one unit whose earliest-start
   intervals overlap are double-booked, and lead times are
   placed on the same timeline as first use.
5. **Verdict derived, fixes computed （结论推出、修复算出）.**
   Any `FAIL` → `NOT_FEASIBLE_AS_WRITTEN`; else any `TIGHT` or
   fragile gate → `FEASIBLE_WITH_CONDITIONS` with the conditions
   spelled out; else `FEASIBLE`. Each failed gate carries a
   numerically computed minimal fix (cut ≥ X from the largest
   budget line, extend the window by Y h or shorten the binding
   step, raise replicates to ≥ n, close a sample gap of Z), or
   `supply-evidence` naming exactly what to supply. Risk rows
   are seeded from non-PASS gates and anchored to plan text;
   each risk gets a conclusion (`blocking` / `conditional`), a
   decision and a mitigation.

Judgment gates (`G-DESIGN`, `G-RISK`, `G-ETHICS`) start from
text evidence (hypothesis/control/readout/randomization/
blinding presence; risk + mitigation + stop rule; animal/
human/hazmat/personal-data triggers vs approval state) and are
the agent's review surface via the one flat judgment file.
This skill flags compliance paths; it never grants or
substitutes for ethics or safety approval, and never writes an
unconfirmed item as an executable fact.

## Runtime contract

- Inputs: `/input/case.json`, `/input/task.md`, and the plan
  plus constraint materials under `/input/` (equipment lists,
  price/booking contracts, SOPs, sample records, approval
  forms) as the case provides them. Read the actual files
  `auto` names; never infer content from labels.
- Deliver under `/app/output/` (script-written):
  `result.json` (`case_id`, honest `status`, **every**
  `output_contract` field filled by exact name, alias or
  token-overlap, else `null` + listed in
  `unfilled_contract_fields` and printed as `MISSING`; plus
  `verdict`, `conditions`, `gates`, `claim_ledger`,
  `risk_register`, `sources`, `uncertainty`, and the three
  content blocks **实验方案** / **依据与风险** / **确认项** kept
  separable), `feasibility_report.md` (gate table first screen,
  condition list, claim ledger, risk register, per-gate
  anchors, confirmations, re-run record), `gate_ledger.json`
  (machine-readable gates/ledger/risks for re-running).
- Coverage every run: hypothesis & variables, controls,
  equipment & materials, time & cost, parameter ranges, risk &
  anomaly, ethics & safety — an empty category is a FAIL gate
  naming the missing evidence, not a skipped section.
- Wrong-input guard: if `case.json` is missing/unparseable, or
  no plan materials are found while existing artifacts belong
  to another case, `auto`/`build` print `REFUSED` and leave
  existing artifacts untouched.

## Your review step — where judgment is needed

The script owns arithmetic; you own three judgments, recorded
in `/app/work/agent_judgments.tsv` only:

1. **Control adequacy** — does each stated control actually
   exclude the confound it claims to, and does the readout
   measure the dependent variable? Override `G-DESIGN` with
   the plan lines as anchor.
2. **Risk quality** — are the named mitigations real (a
   fallback needing the same unavailable equipment is not a
   fallback) and are stop rules observable? Override
   `G-RISK` with anchors.
3. **Compliance path** — is the approval level/materials/
   timeline the material implies actually the right path?
   Override `G-ETHICS` with anchors; never upgrade an
   unstated approval to granted.

If the plan's numbers cannot be extracted because they are
absent (no budget lines, no durations, no sample structure),
that absence is the finding: the corresponding gates FAIL
with `supply-evidence`, and the report names exactly what a
re-review needs. If the plan is internally contradictory,
both anchors are reported and the stricter reading governs
the gate. Versioned candidate plans: run the pipeline once
per version (separate `--out`/`--work`), never merge facts
across versions, and compare gate tables side by side in
your final message.

## Failure handling

- **Materials missing/unparseable**: gates FAIL with
  `supply-evidence`; `result.json` is still written with
  honest `status` and the missing inputs named.
- **Extraction finds partial structure** (e.g. budget lines
  but no cap): computable gates still run; uncomputable ones
  FAIL naming the missing input — never priced or timed by
  invention.
- **Dependency cycle**: `G-TIME` FAILs with the cycle spelled
  out; the plan as written can never start.
- **Overlong plan**: extraction is table/line-based and
  linear; if model budget runs short, the `auto` artifact set
  already stands — spend remaining requests on judgment
  gates for load-bearing sections and say which sections
  were not judgment-reviewed.

## Configuration

- `gate_margin_audit.py` — stdlib-only Python 3.8+, no
  network, writes only under `--out`/`--work`. Thresholds:
  PASS margin 10%; stress durations ×1.20, prices ×1.15,
  attrition +10pp; power via normal approximation
  (z for α ∈ {0.10, 0.05, 0.01}, power ∈ {0.70, 0.80, 0.90},
  defaults α=0.05, power=0.80 when unstated).
- `sample/` — runnable example: a perovskite stability plan
  with buried defects (self-contradictory totals, over-window
  critical path, underpowered replicates, unreachable sample
  pool, out-of-domain parameter, double-booked instrument,
  late equipment, missing stop rule) plus a repaired variant;
  `python3 sample/selftest.py` asserts every defect is
  detected and the repaired plan's verdict improves.

## Hard rules

- The verdict is derived from gates; never override the
  derived verdict directly — override a gate with anchor +
  note, or not at all.
- Every number in the report is recomputed; claimed totals
  are evidence to check, not facts to repeat.
- "Not written" is a FAIL with `supply-evidence`, never a
  pass and never a pending bucket.
- Every gate, claim and risk carries a plan-text anchor
  (`file:line`); unanchored judgments are not findings.
- No invented prices, specs, lead times, timelines, sample
  availability or approvals. Unknowns become named missing
  inputs.
- Confirmation items (safety, ethics, availability, expert)
  are never written as settled facts.
