# Self-test — robust-first-statistical-analysis (zhouxi-stats-analysis)

## How this pack differs from the sibling pack `stats-analysis/` (biwangxuque line, 70.0)

1. **Core method / angle — inverted inference ladder.** The sibling
   pack is assumption-gated: normality/variance gates choose between
   Welch t / Mann–Whitney / ANOVA / Kruskal–Wallis, and the gated
   parametric test headlines when gates pass. This pack is
   **robust-first**: a seeded permutation test (rank-sum / KW-H /
   Spearman, tie-exact) headlines *every* group and association
   analysis, effect sizes with bootstrap CIs lead, and parametric
   tests (Welch t, ANOVA, Pearson) are always-reported sensitivity
   rows next to Jarque–Bera / Brown–Forsythe diagnostics. The verdict
   is a closed **three-way** TOST classification
   (`difference_supported` / `equivalence_supported` /
   `inconclusive_precision_limited`) against a declared
   meaningful-effect bound, plus a leave-one-out **fragility index**
   — neither exists in the sibling pack, whose verdicts are
   significance-based with conclusion-strength labels.
2. **Code structure — staged pipeline, flat agent file.** The sibling
   is a single 207KB engine driven by a hand-reviewable spec/plan
   JSON with a task-text requirement parser. This pack is a staged
   pipeline (Ledger → Estimate → Permute → Verdict → Assemble) in
   `scripts/robust_stats.py` with `init` / `run-case` / `build` /
   `verify` subcommands; the agent edits exactly **one flat file**
   (`/app/work/agent_plan.json`: alpha, group_var, outcome,
   meaningful_effect_std, causal_claims_allowed) and everything else
   is derived. `build` prints the `MISSING` list; `init` writes a
   contract-complete provisional artifact before any analysis.
3. **Example data & trap set — clinical follow-up, not synthetic
   arms / Concrete.** The sibling sample is a two-arm synthetic trial
   (outcome_effect/clean/null, pre/post, dose correlation). This
   pack's sample is a **3-arm dose trial** (121 rows) with a
   different trap set: integer pain scores with heavy ties, a
   mojibake column header (UTF-8 mojibake string, valid UTF-8),
   censored biomarker values (`<2.0`, 未检出）, substring traps
   (`NA-07` batch IDs, `Non-responder` vs `Responder`), a
   zero-variance-within-arm flag, an exact duplicate subject row, a
   `-999` sentinel and a planted true-null outcome that must be
   retained as a negative result.

## Sample run (real output)

```
python3 scripts/robust_stats.py run-case --case samples/case.json \
  --task samples/task.md --input-dir samples --out <out> --work <work>
BUILD OK contract fields=13 unfilled=0 status=complete
VERIFY PASS contract fields=13 analyses=13 status=complete
```

(12.5 s wall on this VM; the flat file set `outcome` to the
mojibake pain column, demonstrating the override path.)

Planted truth: pain change means 0 / −1.2 / −2.5 (placebo/low/high),
null_outcome identical across arms, biomarker independent of arm,
response = pain ≤ −2. Recovered (from `analysis_log.json`):

| Analysis | Verdict | Key numbers |
|---|---|---|
| pain_by_arm | difference_supported | perm KW p=5.0e-05, ε²=0.2955 [0.181, 0.438]; pairwise HL high−placebo −2.0 (Holm p=1.5e-04), low−placebo −2.0 (1.5e-04), high−low −1.0 (0.038) |
| null_outcome_by_arm | inconclusive_precision_limited | perm p=0.218, ε²=0.0263 [0.0023, 0.119] — negative result retained with CI |
| biomarker_by_arm | inconclusive_precision_limited | perm p=0.647, ε²=0.0089; 22 censored + 1 未检出 counted, excluded per-analysis |
| device_flag_by_arm | difference_supported | ε²=1.0 (zero within-arm variance handled, no forced parametric test) |
| response_by_arm | difference_supported | Cramér's V=0.490, χ² p=4.9e-07 |
| batch_by_arm | inconclusive_precision_limited | p≈1.0 — `NA-07` batch IDs correctly treated as categories, not missing |
| corr pain~null_outcome | inconclusive_precision_limited | Spearman ρ=0.007, perm p=0.948 — planted independence respected |
| corr pain~biomarker | inconclusive after BH | raw perm p=0.043 → BH-adjusted 0.130; conclusion states the adjustment kills it |

Ledger facts verified in the run: duplicate subject `S006` flagged
(1 duplicate row, retained with policy stated); pain column 1
missing （未检测）; null_outcome 2 missing (blank + `-999`); biomarker
22 censored + 1 未检出； batch column 0 missing (substring trap
defeated).

## Independent recomputation (separate code path, `statistics` module)

- Group pain medians: placebo 0.0, low −1.0, high −2.0; means
  0.375 / −1.625 / −2.100 — matches engine descriptives.
- HL high−placebo by brute-force pairwise differences: **−2.0** —
  matches engine pairwise HL −2.0.
- Overall pain mean: manual −1.1167 (n=120) = engine −1.1167.
- Response rates: placebo 3/41=0.073, low 16/40=0.400, high
  26/40=0.650 — consistent with χ² p=4.9e-07.
- Note: a naive recomputation that reads `-999` as a number gives
  Pearson r=0.113 for pain~null; excluding the sentinel per the
  ledger gives the engine's ρ≈0.007. The sentinel handling is the
  difference, and it is documented in the ledger.

## Truth suite (`samples/selftest.py`, real output)

```
PASS perm MWU matches exact enumeration — perm=0.0316 exact=0.0286
PASS large-n tiny effect -> equivalence_supported
PASS small-n tiny effect -> inconclusive
PASS clear effect -> difference_supported
PASS HL CI excludes 0 for clear effect — [-2.449, -1.821]
PASS NA-07 is text not missing / Non-responder is text / NA is missing_token
PASS <2.0 is censored / 未检出 is censored / -999 is missing_token / measured 0 stays numeric
PASS zero variance -> not_run — zero variance in both groups
PASS Welch t recomputable — t=2.515 df=9.341
PASS Holm adjusts upward — [0.03, 0.06, 0.06]
PASS OLS beta1 CI covers 2 — 1.9927 / beta2 covers -1.5 — -1.5097 / R2 0.993
ALL PASS
```

The permutation p is checked against full enumeration of all 70
assignments (exact p=2/70=0.0286; permutation 0.0316 within Monte
Carlo error at 20,000 reps).

## Scale check (Concrete-shaped SQLite, 1030 rows × 9 cols)

Planted `strength = 4 + 0.08·cement − 0.12·water + 11·log1p(age) +
N(0,4)` with the real 9 age levels. Full run: **86 s**, 45 analyses,
`VERIFY PASS`. Regression R²=0.734; cement β=0.0765 HC3 CI
[0.0711, 0.0819] covers planted 0.08; water β=−0.1227 CI
[−0.1409, −0.1045] covers −0.12; age kept as numeric predictor
(β=0.1343) and as grouping factor (strength_by_age ε²=0.718,
perm p=5.0e-04). Permutation reps adapt to n (20,000 ≤250 rows,
5,000 ≤600, 2,000 above; pairwise 2,000) and the reps used are
recorded per analysis.

## Honest boundaries

- Bootstrap CIs are percentile intervals (2,000 reps; 600 for large
  k-group), not BCa.
- The fragility index uses a Welch-t leave-one-out proxy for the
  permutation headline (labelled in output); it is a stability
  diagnostic, not a second headline test.
- The default meaningful-effect bound (0.2 pooled SD) is a
  convention, labelled as such everywhere it is used; equivalence
  verdicts are only as meaningful as the bound — the flat file is
  where a case-stated bound belongs.
- MDE values are normal-approximation (labelled).
- Group/outcome auto-detection is heuristic (class-named columns,
  outcome-named columns); the flat override exists precisely for
  when it guesses wrong, and the plan used is written to
  `/app/work/plan_used.json`.
- Clustered/repeated-measures designs beyond independent rows are
  downgraded to descriptive + stated limitation, not modelled.
- Censored values are counted and excluded per analysis (not
  modelled with survival methods); the exclusion count is always
  reported so the cost is visible.
