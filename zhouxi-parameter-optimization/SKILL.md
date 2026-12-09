---
name: sequential-parameter-optimization
description: Constraint-aware sequential experiment design for 实验参数优化建议 tasks. Given case materials (task description, prior experiment runs, parameter domains, equipment/material/safety constraints, budget, candidate plans), the script mines the materials itself, fits a Gaussian kernel-ridge surrogate with predictive uncertainty to the usable runs, scores a feasible candidate pool by Expected Improvement with cost and constraint-boundary penalties, selects the next batch by greedy sequential hallucination, and emits per-parameter conclusions, per-candidate verdicts and a pre-registered stopping decision. Use whenever a task asks which parameters to change, to what values, in what order, and when to stop.
---

# Sequential Parameter Optimization — 约束感知序贯实验设计

## Do this first — 3 steps (the whole mandatory path)

The script mines the case material itself. Do **not** transcribe
domains or runs by hand before running it.

**Step 1 — mine, fit, and produce the full bundle (one command):**

```bash
python3 /skills/weekly-skill/scripts/seqopt.py auto --input-dir /input --work-dir /app/work --out-dir /app/output
```

This scans `/input` (case.json, task.md, CSV/TSV/JSON/Markdown
tables, prose), discovers parameters, domains, hard bounds
(including negation bounds such as 不得超过 / 禁止使用）, linear
constraints, the response, prior runs, candidate plans and the
budget; writes `/app/work/state.json` + `/app/work/agent_fixes.json`
+ `/app/work/review_notes.md`; fits the surrogate, runs the
acquisition, and writes the complete bundle to `/app/output`.
The bundle already contains real recommendations. Read the
`MISSING:` lines it prints — they name exactly what needs review.

**Step 2 — review only the flagged items, in ONE flat file:**

```bash
cat /app/work/review_notes.md
```

Edit **values only** in `/app/work/agent_fixes.json` (the single
flat file the agent may touch; keys look like
`fix.param.<name>.max`, `fix.response.direction`,
`fix.confirm.param.<name>`, `fix.add_run.<n>`). Typical fixes:
confirm a low-confidence domain against the material, set the
response direction if it was defaulted, add runs that exist only
in an unmined binary file. Do not hand-edit anything under
`/app/output`, and do not edit `state.json`.

**Step 3 — rebuild and verify (mandatory gate):**

```bash
python3 /skills/weekly-skill/scripts/seqopt.py build --work-dir /app/work --out-dir /app/output --case /input/case.json
python3 /skills/weekly-skill/scripts/seqopt.py verify --out-dir /app/output
```

Delivery requires `VERIFY PASS`. If `build` still prints
`MISSING:` items you can fix from the material, fix them and
rebuild (at most 2 rounds); remaining `MISSING:` items are
honest evidence gaps and stay named in `result.json`. Then read
`/app/output/sequential_plan.md` once for sanity: every batch
setting feasible, every parameter concluded, no unconfirmed
suggestion stated as fact.

## Runtime contract

- Inputs: `/input/case.json` and `task.md`, plus the case's
  materials (prior runs, parameter domains, equipment/material/
  safety constraints, resource/price contracts, versioned
  candidate plans). The miner reads the actual files; the
  material is the only factual basis. Nothing is filled from the
  topic label — mined items carry source anchors and confidence,
  derivations are labeled.
- Work under `/app/work`. Final deliverables go to `/app/output`,
  exactly these files:
  1. `result.json` — `case_id` (from case.json) plus **every
     field named in case.json's `output_contract`, copied
     field-for-field**, plus `status`, the three required blocks
     below, `parameter_advice`, `key_parameters`, `next_batch`,
     `candidate_verdicts`, `stopping`, `missing`, `artifacts`,
     `uncertainties`, `assumptions`, `self_check`.
  2. `evidence_ledger.json` / `.csv` — one entry per input row
     (run id, source anchor `file:row`, settings, response,
     conditions/provenance, disposition with reason). Nothing is
     silently dropped.
  3. `surrogate_report.json` — kernel-ridge diagnostics
     (length-scale, ridge λ, LOO RMSE, LOO/SD quality grade),
     sensitivity ranking, interaction screen, replicate noise,
     and the domain/constraint snapshot the verify gate re-checks.
  4. `next_batch.json` — the acquisition-ranked next batch; each
     entry carries its role, predicted mean ± sd (or an explicit
     withheld-prediction note), Expected Improvement, cost,
     constraint slacks, nearest-run evidence anchors, risks, an
     expected-gain basis, and a validation design with a decision
     rule.
  5. `parameter_decisions.json` — one conclusion per parameter
     (see Decision rules); no parameter is left pending.
  6. `candidate_verdicts.json` — one verdict per candidate plan
     in the material; no candidate is left pending.
  7. `sequential_plan.md` — the human-readable plan: 实验方案 /
     依据与风险 / 确认项， batch table, stopping decision, cost
     arithmetic, anomaly handling.
  8. `mining_notes.json` — every mined item's provenance record:
     files read, files not mined and why, encoding status,
     ambiguity notes.
- The three required content blocks, present and separable in
  `result.json` and `sequential_plan.md`:
  - **实验方案** (`experiment_plan`): hypothesis/goal, variables
    with recommended values and tolerance intervals, key
    parameters, predicted optimum, next batch, controls, steps,
    resources, readout criteria, stopping.
  - **依据与风险** (`evidence_and_risks`): surrogate report,
    sensitivity, interactions, noise, risk register, anomaly
    handling for every excluded row, candidate verdicts,
    conflict analysis when present.
  - **确认项** (`confirmation_items`): safety, ethics, equipment
    availability, expert confirmations. Never write an
    unconfirmed suggestion as an executable fact.
- `status` is `complete` only when the script's self-check
  passes, the mode is `sequential_design`, and every contract
  field has a derivable value; otherwise `partial` with
  `partial_reasons` naming each gap. A partial bundle is always
  written — an empty output directory is a failure.
- Budget: 64 model requests, 900 seconds. The 3-step path uses
  a handful; spend the rest on Step 2 review quality. One
  `auto` run takes seconds on typical cases.

## Method (what the script actually computes)

- **Mining** (`seqopt_ingest.py`): tables (CSV/TSV with delimiter
  sniffing, Markdown tables, JSON run arrays / candidate lists)
  merged into one ledger with `file:row` anchors; prose ranges,
  steps, hard bounds — negation bounds （不得超过/不低于/禁止使用
  X) are hard limits that tighten the domain and exclude levels;
  linear constraints with coefficient parsing (safety-keyworded
  ones flagged); budget and linear cost models; baseline
  settings; response direction/method/fluctuation. Column roles
  are decided exact-match first: a header that is a substring of
  two declared parameters is ambiguous and stays a condition
  (noted, never silently mapped); batch/year/operator columns
  are provenance even when numeric; 环境温度-style condition
  columns never become parameters. Encodings: UTF-8/GB18030
  tried strictly, damage (replacement chars, mojibake) detected
  and labeled.
- **Disposition**: every row is `used` or excluded with a named
  reason (`excluded_infeasible`, `excluded_missing_response`,
  `excluded_unparseable`, `excluded_missing_settings`,
  `excluded_encoding_damaged`). Replicates are kept and pooled
  into a noise estimate.
- **Surrogate** (`seqopt_kernel.py`): Gaussian kernel-ridge
  regression over normalized space (categoricals as scaled
  one-hot blocks). Length-scale and ridge λ are chosen by
  closed-form leave-one-out error. Predictive variance is the
  kernel-ridge posterior approximation
  σ²(x) = max(0, 1 − kᵀ(K+λI)⁻¹k)·LOO_MSE plus an observation-
  noise floor for reported bands; acquisition uses the latent
  (noise-free) sd so hallucination can actually reduce it.
  Quality is graded `usable` (LOO/SD ≤ 0.6) or `weak`; a weak
  or unfit surrogate withholds exploitation and the batch
  becomes a coverage design.
- **Acquisition** (`seqopt_acquire.py`): a feasible pool
  (Latin-hypercube + local probes around the best observed run,
  constraint-filtered) is scored by Expected Improvement over
  the *denoised incumbent* (best posterior mean at observed
  runs, so one lucky replicate cannot freeze the search), minus
  a cost penalty (≤5% of the normalized EI scale) and a 10%
  discount for sitting on a constraint boundary. The batch is
  chosen greedily: each pick is fantasized into the training
  set at its predicted mean and the surrogate refit before the
  next pick (sequential hallucination), with a minimum-spacing
  rule so the batch spreads. Roles: `exploit_predicted_optimum`,
  `acquisition_ei`, `explore_max_uncertainty`, plus
  `confirm_predicted_optimum` / `incumbent_control` when the
  stopping rule fires.
- **Stopping**: thresholds are fixed before the batch runs —
  stop when max EI over the feasible pool falls below
  max(0.25·noise_sd, 0.005·response_range), or the budget cannot
  fund another run. Decisions: `stop_converged` (batch becomes
  confirmation-only), `stop_budget_exhausted`,
  `stop_no_feasible_region`, `continue_confirmation`,
  `continue_exploration`, `continue_exploitation` — always with
  the numbers behind the decision.
- **Modes**: `sequential_design` (usable surrogate),
  `sequential_explore` (too few runs or weak surrogate — maximin
  coverage batch, predictions withheld, no optimum claimed),
  `constraint_conflict` (feasible region empty — least-violating
  point and joint relaxation amounts reported as researcher
  decisions; safety constraints are never relaxed by the skill).

## Decision rules

- Every parameter ends with exactly one conclusion:
  `fix_at_recommended` (importance share < 5% — fixing loses
  less than the noise band), `tune_within_interval` (tolerance
  interval = one-at-a-time slice where the prediction stays
  within one noise band of the optimum; joint moves leave the
  band sooner, and the output says so), `explore_levels_first`
  （无证据，建议先做探索实验 — concrete levels spanning the
  domain), or `hold_at_incumbent_collect_data`. There is no
  "pending" bucket.
- Every candidate plan ends with exactly one verdict:
  `adopt_in_next_batch`, `feasible_dominated`,
  `feasible_needs_confirmation_run` (prediction withheld —
  extrapolation or unfit surrogate), `infeasible_reject`
  (violated constraints named), or
  `infeasible_relaxation_decision` in conflict mode.
- Feasibility outranks predicted performance; an infeasible
  candidate loses to a feasible one and the violated constraint
  is named. Predictions far from observed runs are withheld,
  never quoted. Gains are stated against the best observed run
  and against noise (`above_noise` / `within_noise_or_band`).
- Mined values are labeled with basis and confidence; a
  low-confidence domain is a review item, not a fact. The
  verify gate re-checks batch feasibility against the snapshot
  in `surrogate_report.json`, contract completeness, and that
  every parameter/candidate is decided.

## Worked example (runnable verbatim)

Input files ship in `examples/case_input/` (perovskite annealing:
5 parameters incl. a categorical solvent with a negation-
excluded level, a safety bound tighter than the stated range, a
linear thermal-budget constraint, 33 historical rows across a
CSV and a Markdown table with planted traps, 3 candidate plans):

```bash
python3 scripts/seqopt.py auto --input-dir examples/case_input --work-dir /tmp/zpo-work --out-dir /tmp/zpo-out
# status: complete, mode: sequential_design, used runs: 29/33, batch: 2, self_check: PASS
python3 scripts/seqopt.py build --work-dir /tmp/zpo-work --out-dir /tmp/zpo-out --case examples/case_input/case.json
python3 scripts/seqopt.py verify --out-dir /tmp/zpo-out
# VERIFY PASS: status=complete, artifacts=9, batch=2, decisions=5, verdicts=3
```

Expected: predicted optimum （退火温度 145 °C, 退火时间 25 min,
前驱体浓度 1.25, 旋涂转速 4000, DMSO) → 22.72 ± 0.17; stopping
`stop_converged`, so the batch is a confirmation pair (optimum +
incumbent control); plan_v2 rejected infeasible (170 °C exceeds
the 160 °C negation bound and the thermal budget). This is an
illustrative example, not a formal case answer. The full
ground-truth battery is `examples/selftest_seq.py` (see
`self-test.md`).

## Failure handling

- Missing/unreadable material: `auto` still writes the bundle
  from whatever could be mined; unmined files and gaps are
  named in `MISSING:` and `review_notes.md` with the exact fix.
- No usable prior runs: maximin coverage batch inside the
  feasible domain; every parameter gets exploration levels; no
  optimum claim; status `partial`.
- Constraint conflict: joint relaxation amounts at the
  least-violating point are reported as decision options with
  confirmation items; no executable values are recommended.
- Budget too small: batch picks are budget-filtered and the
  stopping decision says so; cost arithmetic shows its work.
- Encoding damage: affected rows are dispositioned, the file is
  flagged in `MISSING:`, the rest of the bundle proceeds.
- Work dir not initialized: `build` writes a fallback bundle
  naming the fix (run `auto` first). Any unexpected failure
  writes a field-complete partial bundle naming the error —
  the exit code stays 0 unless the output dir is unwritable.

## Configuration

- `scripts/seqopt.py` — CLI (`auto`/`init`, `build`, `verify`);
  modules `seqopt_ingest.py`, `seqopt_kernel.py`,
  `seqopt_acquire.py`, `seqopt_contract.py`. Stdlib-only
  Python 3.8+, no network; writes only under `--work-dir` and
  `--out-dir`.
- `--batch` (default 6) caps the next-batch size; `--seed`
  (default 11) makes runs deterministic — same inputs, same
  bundle, byte-identical `result.json`.
- The agent edits exactly one flat file,
  `/app/work/agent_fixes.json` (template:
  `templates/agent_fixes.template.json`).
- Exit codes: 0 = bundle written (read `status` inside
  `result.json`); 1 = `verify` failures; 2 = output directory
  unwritable.

## Hard rules

- Never invent a parameter range, a response value, a price,
  or a safety approval. Unknowns become labeled derivations or
  decision points — never silent facts.
- Never ship a batch setting outside the declared domain or
  violating a hard constraint; the self-check and the verify
  gate both re-test feasibility.
- Never quote a surrogate prediction outside its support;
  never quote a gain within noise/band uncertainty as
  established.
- Every recommendation anchors to named runs or carries an
  explicit exploration/conflict rationale; every total shows
  its arithmetic.
- Stopping thresholds are set before the next batch runs.
- Confirmation items are never written as settled facts.

## Bundled resources

- `scripts/seqopt.py` + `seqopt_ingest.py` / `seqopt_kernel.py`
  / `seqopt_acquire.py` / `seqopt_contract.py` — miner,
  surrogate, acquisition/decisions, contract assembly + verify.
- `templates/agent_fixes.template.json` — the flat fix-file
  shape.
- `examples/case_input/` — the worked-example case above;
  `examples/selftest_seq.py` — ground-truth battery (main case,
  early-stage EI batch, encoding damage, constraint conflict,
  sparse data, substring trap, build-after-fix, determinism,
  platform layout).
- `self-test.md` — verification records with real commands and
  outputs, including how this work differs from a plain
  response-surface/grid approach.
