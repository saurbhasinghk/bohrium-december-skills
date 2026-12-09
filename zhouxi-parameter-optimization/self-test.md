# Self-test — sequential-parameter-optimization (zhouxi)

Ground-truth battery: `examples/selftest_seq.py` — **46 checks, ALL PASS**
(real run, ~28 s). Every scenario drives the real CLI
(`auto`/`build`/`verify`) on generated inputs whose true response
surface is known to the test and withheld from the skill.

Build trace: `trace-zhouxi-parameter-optimization.jsonl` (package
root, identical in the source and submission packages) records how
this package was built — one JSON object per line with
`type` (`thought`/`tool_call`/`artifact`), `title`, `body`, and
`duration_s`: reading the task and contrasting the sibling line,
the sequential-design method, authoring the four modules, the
self-test run, trap coverage, and package readiness (not yet
submitted).

## How this work differs from the sibling response-surface approach

1. **Core method** — constraint-aware *sequential design*: a Gaussian
   kernel-ridge surrogate with LOO-selected length-scale/ridge and
   posterior predictive uncertainty; the next batch is chosen by
   Expected Improvement over a denoised incumbent with cost and
   constraint-boundary penalties, selected greedily with sequential
   hallucination (each pick fantasized and the surrogate refit before
   the next pick). Stopping is a pre-registered EI-threshold decision;
   when it fires, the batch collapses to a confirmation pair instead
   of more search points. (A static quadratic response-surface +
   grid-argmax approach has no acquisition function, no uncertainty-
   driven exploration, and no batch-spreading mechanism.)
2. **Code structure** — four modules with separate concerns
   (`seqopt_ingest.py` mining, `seqopt_kernel.py` surrogate,
   `seqopt_acquire.py` acquisition/decisions/verdicts,
   `seqopt_contract.py` contract assembly + verify gate) behind a
   thin CLI (`seqopt.py auto|build|verify`). The agent edits exactly
   one flat file, `agent_fixes.json` (dotted keys), instead of
   maintaining separate domain/run tables.
3. **Example data** — a perovskite solar-cell annealing process
   （退火温度/退火时间/前驱体浓度/旋涂转速/溶剂体系 → PCE), with a
   categorical solvent, a negation safety bound tighter than the
   stated range, a linear thermal-budget constraint, and a linear
   cost model — a different experimental system from a chemical
   reactor yield case, exercising categorical handling and
   negation constraints that a purely numeric reactor case cannot.

## Ground truth (withheld from the script)

```
PCE = 22 − 0.0012(T−140)² − 0.004(t−25)² − 18(c−1.25)²
      − 3e-7(s−4000)² + solvent_bonus(DMSO +0.8, DMF 0)
      + 0.0006(T−140)(t−25)
```

True optimum: T=140 °C, t=25 min, c=1.25 mol/L, s=4000 rpm, DMSO →
22.8. Domains: T∈[80,180] step 5 with negation bound T≤160
（基底耐温）, t∈[5,60] step 5, c∈[0.8,1.6] step 0.05,
s∈[2000,6000] step 250, solvent ∈ {DMF, DMSO, 氯苯} with
禁止使用氯苯. Linear safety constraint T + 0.5t ≤ 175. Cost model
120 + 3t + 200c, budget 20000. Noise σ=0.15 (seeded). 33 historical
rows split across a CSV (20) and a Markdown table (13), with batch/
year/ambient-temperature provenance columns, 3 replicate runs at the
optimum, and planted traps: T=190 (over the negation bound), a
missing response, an `abc` concentration, and a 氯苯 run.

## Verified results (real executions)

### T1 — main case (lazy-agent path: `auto` only, zero review)

```
python3 scripts/seqopt.py auto --input-dir examples/case_input --work-dir /tmp/zpo-work --out-dir /tmp/zpo-out
# status: complete, mode: sequential_design, used runs: 29/33, batch: 2, self_check: PASS
python3 scripts/seqopt.py verify --out-dir /tmp/zpo-out
# VERIFY PASS: status=complete, artifacts=9, batch=2, decisions=5, verdicts=3
```

| Check | Script output | Ground truth | Verdict |
|---|---|---|---|
| Negation bound mining | 退火温度 effective max 160 (range stated [80,180]) | bound 160 < range max 180 | correct |
| Solvent exclusion | levels [DMF, DMSO, 氯苯], excluded [氯苯] | 禁止使用氯苯 | correct |
| Linear constraint | {退火温度：1, 退火时间：0.5} ≤ 175, safety | T + 0.5t ≤ 175 | correct |
| Cost model | base 120, coeffs {退火时间：3, 前驱体浓度：200} | 120 + 3t + 200c | correct |
| Ledger dispositions | 29 used; PV-90 infeasible (190>160), PV-91 missing response, PV-92 unparseable, PV-93 infeasible （氯苯 excluded) | exactly the 4 planted traps | correct |
| Provenance columns | 批次/年份/环境温度 kept as conditions, never parameters | batch/year/ambient are not parameters | correct |
| Surrogate | kernel ridge ℓ=1.4, λ=0.001, LOO RMSE 0.508, LOO/SD 0.319 → usable | σ=0.15 with OFAT-ish design | plausible, reported |
| Replicate noise | pooled SD 0.166 from the optimum replicates | σ=0.15 | correct |
| Predicted optimum | (145, 25, 1.25, 4000, DMSO) → 22.72 ± 0.17, band [22.56, 22.89] | true PCE there 22.77; true optimum 22.8 | brackets truth |
| Denoised incumbent | posterior incumbent 22.714 vs best observed 23.15 (a +0.35 noise replicate) | true max 22.8 | correct — search not frozen by a lucky replicate |
| Stopping | `stop_converged` (max EI < threshold 0.0415); batch = confirm optimum + incumbent control | optimum already bracketed | correct |
| Parameter decisions | T tune [130,155], t tune [20,30], c tune [1.15,1.35], s tune [3250,4750], solvent fix DMSO | true optimum inside every interval | correct |
| Candidate verdicts | plan_v2 infeasible_reject (170>160 and 190>175); plan_v1 feasible, predicted 22.34 vs true 22.36; plan_v3 feasible_dominated, predicted 12.84 vs true 11.31 | plan_v2 truly infeasible | correct |
| Cost arithmetic | spent 12950 + batch 1920 = 14870 ≤ 20000, remaining 5130 | recomputed from cost model | matches |
| Sensitivity | 退火温度 0.327 > 退火时间 0.280 > 前驱体浓度 0.229 > 旋涂转速 0.108 > 溶剂体系 0.056 | true effect sizes in that order | correct |

### T2 — early stage (first 14 runs only, no optimum replicates)

Surrogate usable (LOO RMSE 0.329, LOO/SD 0.258). EI batch of 6,
all feasible and distinct, roles exploit + acquisition_ei,
concentrating on local refinement around the predicted optimum
(140, 25, c≈1.3, s≈4000, DMSO). Best true PCE in batch **22.755**
vs best observed true 22.68 and true optimum 22.8 — one batch
essentially reaches the optimum. Stopping correctly
`continue_exploitation`. (Note: with only 14 runs the surrogate
overshoots the peak — predicted 22.95 vs true max 22.8 — but the
±sd band covers the truth and the batch points test it directly.)

### T3 — encoding damage (GBK bytes + a `�` row)

`auto` completes, ledger still covers ≥30 rows, the damaged row is
never dispositioned `used`, verify PASS. GB18030 decoding recovers
the GBK table; the replacement-character row is excluded with a
named reason.

### T4 — constraint conflict （退火温度不得低于 175 vs T + 0.5t ≤ 175, t≥5)

Mode `constraint_conflict`, status partial, **no executable
batch**, joint relaxation amounts reported at the least-violating
point, stopping `stop_no_feasible_region`, verify PASS. Safety
relaxations are flagged as researcher decisions, never applied.

### T5 — sparse data (3 runs)

Mode `sequential_explore`, `predicted_optimum: null`, every
parameter conclusion is `explore_levels_first`/`hold`, all batch
predictions withheld, candidate plan_v1 verdict
`feasible_needs_confirmation_run`, verify PASS (status partial).
No optimum is invented from 3 runs.

### T6 — substring trap （退火温度 + 基片温度 declared, table has a bare 温度 column)

The bare 温度 column is a substring of two declared parameters:
it is kept as a condition with an explicit mining note
("substring of 2 declared parameters… needs agent fix"), never
silently mapped to either temperature. Both declared temperatures
survive as parameters. Verify PASS.

### T7 — build after fix （旋涂转速 range removed from prose)

`auto` flags the derived domain in `MISSING:`; the agent sets
`fix.param.旋涂转速.min/max` in the flat fix file; `build` applies
them, the MISSING item clears, verify PASS.

### T8 — determinism + platform layout

Two `auto` runs → byte-identical `result.json`. Scripts copied to
a fresh `weekly-skill/` tree and run by absolute path from a
foreign cwd → `self_check: PASS`.

## Defects caught and fixed during testing

- A bare `%` in a regex character class broke `%`-formatting of
  the range pattern (pipeline fell back to the partial bundle;
  fixed and the fallback path itself was thereby exercised).
- Top-level JSON candidate lists were initially read as run
  tables, minting bogus `candidate_id`/`settings` parameters;
  candidate-shaped dicts are now detected, and dict-valued
  columns are skipped in run tables.
- Table-derived domains/levels created before prose mining
  shadowed the prose declarations (file order: `runs_batch2.md`
  before `task.md`); prose ranges/levels now override and merge,
  upgrading basis/confidence.
- The first batch implementation re-picked the same point five
  times: EI was computed against a noise-inflated best-observed
  incumbent and the observation-noise floor kept sd constant.
  Fixed by the denoised posterior incumbent, latent-sd EI (so
  hallucination refits actually reduce local uncertainty), and a
  minimum-spacing rule.
- `_contract_fields` was stripped by the output cleaner (keys
  starting with `_`); renamed to `contract_fields` and the
  verify gate now fails if the list is empty.

## Known limits

- The interaction screen (2D surrogate-sweep residual) is a
  screen, not a significance test: on T1 it ranks 退火时间×
  前驱体浓度 first (0.226) while the planted T×t interaction is
  weaker than surrogate artifacts at this sample size. Factorial
  validation levels in the plan are the arbiter.
- Kernel-ridge variance is a posterior approximation scaled by
  LOO MSE, not a calibrated probability; bands are test targets
  for the confirmation runs, never guarantees.
- Mining is pattern-based: prose domains/constraints in unusual
  phrasings can be missed. Mitigation is structural — anchors +
  confidence on every mined item, `MISSING:` review items, and
  the verify gate re-checking feasibility against whatever
  domains stand after review.
- Binary materials (PDF/DOCX/images) are not mined; they are
  listed with the extraction fix (`fix.add_run.<n>`).
- The feasible pool is a 6000-point LHS plus local probes; a
  feasible region much smaller than ~1/6000 of the domain can be
  missed, in which case the conflict report states the sample
  size searched (20000).
