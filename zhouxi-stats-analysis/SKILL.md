---
name: robust-first-statistical-analysis
description: "Analyse research data estimation-first and distribution-free by default: an exact-token data ledger accounts for missing values, censored values, duplicates and outliers without silent repair; every group comparison and association headlines an effect size with a bootstrap confidence interval and a seeded permutation p-value, with parametric tests (Welch t, ANOVA, Pearson) reported as labelled sensitivity rows rather than gatekeepers; each analysis ends in a closed three-way verdict — difference_supported, equivalence_supported (TOST against a declared meaningful-effect bound), or inconclusive_precision_limited — so negative results are retained with precision statements instead of being dropped or over-claimed; a leave-one-out fragility index states how many single observations would flip the verdict; multiplicity is controlled within families (Holm for group/categorical screens, BH for the correlation screen) with raw and adjusted p both reported; OLS regression headlines HC3 robust inference with influence diagnostics and a sensitivity refit. One command runs the whole case and writes a contract-complete result.json. Use for descriptive statistics, two-group and k-group comparisons, categorical associations, correlations, regression, and chart selection on research datasets (CSV/TSV/SQLite)."
---

# Robust-First Statistical Analysis — 统计分析与结果解读

## Main path — one command

The platform installs this skill at `/skills/weekly-skill`. Use that
absolute path in every command; never a shell variable.

```
python3 /skills/weekly-skill/scripts/robust_stats.py run-case --case /input/case.json --task /input/task.md --input-dir /input --out /app/output --work /app/work
```

This writes a contract-complete provisional `result.json` immediately,
discovers the dataset (SQLite largest table, else largest CSV/TSV),
builds the plan, runs the full pipeline, assembles `result.json` with
`case_id` and **every** `output_contract` field, prints any `MISSING`
line, and runs the verify gate. Read `/app/output/results.md` — the
verdict list retains negative results with their precision statements.

If the plan misidentifies the grouping variable, outcome, alpha, or
meaningful-effect bound, edit **only** the one flat file
`/app/work/agent_plan.json` (keys: `alpha`, `group_var`, `outcome`,
`meaningful_effect_std`, `causal_claims_allowed`) with values taken
from `task.md` / the data dictionary, then re-run:

```
python3 /skills/weekly-skill/scripts/robust_stats.py run-case --case /input/case.json --task /input/task.md --input-dir /input --out /app/output --work /app/work
```

`status: complete` requires verify PASS and no unfilled contract
fields. Otherwise deliver the honest `partial` — never edit numbers
by hand. `init` alone writes the provisional artifact + flat file;
`build` re-checks the contract and prints the `MISSING` list;
`verify` recomputes the gates from the delivered files.

## Method: estimate first, permute for inference, verdict in three ways

1. **Ledger before statistics.** Every cell is classified by **exact
   token**, never substring: `NA-07` is a valid batch ID, not an NA
   token; `Non-responder` is not `Responder`. Missing mechanisms
   (blank, NA token, 未检测， `-999`), censored values (`<2.0`, 未检出 —
   counted separately, never read as 0 or as ordinary missing),
   duplicates on the id column (flagged and retained; dedupe needs a
   stated survivor rule), and IQR outliers (flagged, retained) are
   accounted per field, and every analysis reconciles its own n.
   Nothing is imputed, ever.
2. **Effect size is the headline.** Two-group: Hodges–Lehmann median
   difference + Hedges g + Cliff's delta, each with a bootstrap 95%
   CI. k-group: epsilon-squared with bootstrap CI and pairwise HL
   differences. Categorical: Cramér's V, 2×2 odds ratio / risk
   difference / Wilson proportion CIs. Association: Spearman rho
   with Fisher-z CI. Regression: coefficients with HC3 CIs, R².
3. **Permutation inference, parametric sensitivity.** The headline
   p-value is a seeded permutation test (20,000 reps, seed recorded)
   on a rank/mean statistic — valid under ties, skew and small n
   without a normality gate deciding the method. Welch t, ANOVA and
   Pearson r are always computed and reported as labelled
   sensitivity rows, with Jarque–Bera and Brown–Forsythe diagnostics
   beside them, so a reader can see whether the parametric story
   agrees. Fisher exact headlines sparse 2×2 tables (min expected
   < 5). No test is ever chosen because it gives significance.
4. **Three-way verdict (TOST logic).** Each inferential analysis
   ends as exactly one of: `difference_supported` (permutation p <
   alpha and CI excludes 0), `equivalence_supported` (whole CI
   inside ±meaningful bound), `inconclusive_precision_limited`
   (neither — absence of evidence, stated as such), or `not_run`
   with a reason. The meaningful bound defaults to 0.2 pooled SD
   and is labelled a convention until the case states one; override
   it in the flat file. Negative results are retained with CI width
   and a minimum-detectable-effect precision statement.
5. **Fragility.** A leave-one-out index reports what fraction of
   single-observation deletions would flip the two-group verdict
   (Welch-t LOO proxy, labelled). Fragile findings are labelled
   fragile, not smoothed over.
6. **Multiplicity within families.** Holm for the group and
   categorical screens, BH for the exploratory correlation screen;
   raw and adjusted p are both reported with family and size, and a
   verdict that dies under adjustment says so in its conclusion.
7. **Regression.** OLS with HC3 robust SEs headlining, residual
   Jarque–Bera, a heteroscedasticity screen, Cook's-distance
   influence diagnostics and an influence-excluded sensitivity
   refit. Few-level numeric quantities (age in days, dose levels)
   keep their numeric role as predictors and may also group.
8. **Charts match structure.** Box+strip per group comparison
   (distribution + every observation, n and exclusions stated);
   never a bar-of-means for an association.

## Runtime contract

- Inputs: `/input/case.json` (`case_id` + `output_contract`),
  `task.md`, datasets (CSV/TSV/SQLite) and any data dictionary.
  Read the actual files; field meanings and units come from the
  dictionary or are labelled unstated — never guess μg vs mg.
- Work under `/app/work`; deliver under `/app/output`: `result.json`
  (case_id + all contract fields + honest status +
  `unfilled_contract_fields` + `artifacts`), `results.md`,
  `analysis_log.json` (plan + ledger + every analysis record),
  `field_dictionary.json`, and `fig_*.svg` figures.
- Contract fields with no honest source stay `null` and are listed
  in `unfilled_contract_fields`; status becomes `partial`.
- An analysis that cannot run (n < 3, zero variance, absent field)
  is recorded `not_run` with its reason and kept in the deliverable.
- Deterministic: permutation/bootstrap use fixed recorded seeds;
  re-runs reproduce the same numbers. Stdlib only, no installation.

## Review checklist (before delivering)

1. Grouping variable and outcome match `task.md`; units match the
   dictionary or are labelled unstated.
2. Every analysis has a closed verdict; no pending bucket; negative
   results carry CI + MDE precision statements.
3. Headlines are effect sizes with CIs; p-values exact; adjusted p
   present with family and size.
4. Fragility and sensitivity rows checked — fragile findings
   labelled fragile.
5. Missing/censored/duplicate counts visible; per-analysis n
   reconciles with the ledger (verify gate recomputes this).
6. No causal verbs unless `causal_claims_allowed` is true.
7. `VERIFY PASS` printed; `MISSING` list empty or honestly declared.

## Failure handling

- **Group n < 3 / zero variance / constant column** → descriptives
  only; analysis `not_run` with reason. No test is forced.
- **All-missing or absent field** → dependent analyses `not_run`;
  core status becomes `partial`.
- **Unit unstated** → analyse as stored, label it, flag for human
  confirmation. Never guess a conversion factor.
- **Dataset discovery fails** → provisional partial `result.json`
  already exists with the reason; never deliver an empty directory.
- **Clustered / repeated-measures structure** beyond independent
  rows → downgrade to descriptive + stated limitation; do not
  flatten into independent rows.

## Hard rules

- Exact-token classification everywhere (missing tokens, group
  labels, category levels); substrings never classify.
- Distribution-free headline inference by pre-declared rule;
  parametric results are sensitivity rows, never swapped in for
  significance.
- Effect + CI first, exact p second, adjusted p always shown.
- Every record ends with a conclusion; negative results retained.
- No silent imputation, no missing-as-zero, no censored-as-zero,
  no silent outlier or duplicate deletion.
- Every number recomputable from ledger + script + recorded seed.

## Worked example (bundled sample)

```
python3 /skills/weekly-skill/scripts/robust_stats.py run-case --case /skills/weekly-skill/samples/case.json --task /skills/weekly-skill/samples/task.md --input-dir /skills/weekly-skill/samples --out /app/work/sample-out --work /app/work/sample-work
```

The sample is a 3-arm dose trial with planted truth (pain change
0 / −1.2 / −2.5, a true null outcome, censored biomarker values,
`NA-07`-style batch IDs, an exact duplicate, one extreme outlier);
`self-test.md` records the real run and independent recomputations.

## Bundled resources

- `scripts/robust_stats.py` — stdlib-only engine (`init` /
  `run-case` / `build` / `verify`).
- `templates/agent-plan.template.json` — the flat override file.
- `samples/clinic_trial.csv`, `samples/case.json`, `samples/task.md`
  — self-test sample with planted ground truth.
- `self-test.md` — real runs, recomputation checks, honest limits.
