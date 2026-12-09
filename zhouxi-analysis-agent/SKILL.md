---
name: event-sourced-analysis-notebook
description: "Run a multi-step research data analysis as an event-sourced notebook executed over an explicit DAG plan: one absolute-path command inventories CSV/TSV/TXT/XLSX/SQLite/JSON inputs, aligns fields and joins tables on evidenced keys, cleans with conservation accounting, profiles distributions and statistical assumptions, runs Holm/BH-corrected group tests and correlations, CV-selected OLS/ridge regression with VIF/Cook/Breusch-Pagan/log-transform diagnostics, stratified-CV classification, and date-provenance time trends, generates SVG+PNG charts with selection rationale, and projects every conclusion from a SHA-256 hash-chained event log so each number traces to the exact DAG node events and source rows that produced it. Failed DAG steps automatically take declared recovery branches (rank-test fallback, single-predictor regression, chart-data fallback, encoding recovery) and are recorded as events instead of aborting the chain. Use for multi-step tabular/SQLite research-data tasks: import, field alignment, cleaning, statistics, modeling, visualization, and report generation in one reproducible chain."
---

# Event-Sourced Analysis Notebook — 多步骤数据分析 Agent

## Do this first — one command runs the whole DAG

```bash
python3 /skills/weekly-skill/scripts/notebook_runner.py --auto --case /input/case.json --input-dir /input --out /app/output --work /app/work
```

`--auto` (alias `init`/`run`) is not a shell and never writes an empty
provisional result: it declares the DAG plan as the first event, then
executes all 17 nodes — ingest → dictionary → align/join → clean →
profile → describe → assumptions → group tests → correlations →
regression → classification → time trend → charts → sensitivity →
conclusions → task coverage → report — writing a hash-chained event
for every start, completion, failure, and recovery, then builds a
contract-complete `result.json` (case_id + every `output_contract`
field filled with derived content, or honest `null` named in
`unfilled_contract_fields`) and self-verifies. **If you run nothing
else, the deliverable is already a genuine, recomputable analysis.**

**Misdirect guard**: before touching `/app/output` or `/app/work`,
`--auto` preflights the inputs (case file exists/parses/has
`case_id`+contract, input dir holds at least one data file). If the
preflight fails but a previous deliverable with conclusions exists in
`--out`, the run refuses with `GUARD:` lines and exit 3, changing
nothing — fix `--case`/`--input-dir` and rerun (or move the old
`result.json` aside to force overwrite). With no prior deliverable,
broken inputs still produce an honest partial `result.json` (exit 0)
with every gap named in `limitations`.

**Input isolation**: the input dir may carry this skill's own earlier
outputs (a stale `result.json`, `artifacts/cleaned_*.csv`, a previous
`report.md`). Ingest inventories files matching this skill's own
output signatures as `prior_product` and never parses them as data
tables or dictionary sources, so a stale cleaned table can never
outrank the real input as the fact table; signatures fingerprint the
skill's outputs specifically, so legitimate current-case files (a QC
JSON with `checks`/`verdict` keys, a data file named `result.json`)
are still ingested, and if isolation would leave zero tables the
isolated files are reconsidered as data with disclosure. Rerunning
into the same `--out` also purges stale `cleaned_*.csv`/chart files
from the previous run before writing new ones.

## Then verify (mandatory gate)

```bash
python3 /skills/weekly-skill/scripts/notebook_runner.py verify --case /input/case.json --input-dir /input --out /app/output --work /app/work
```

Verify independently recomputes from the delivered files: contract
presence and derived content, event hash-chain integrity, that the
delivered `event_log` describes this exact chain (a stale result or
empty chain fails), cleaning conservation
(`rows_in = rows_cleaned + excluded`), headline means/n from the
cleaned CSVs, DAG node conclusion (no pending nodes), conclusion
traceability (cited event seqs must exist) and grading, conclusion
numbers against the artifacts (a hand-edited claim or p-value in
`result.json` fails), the statistics copies embedded in `result.json`
against the artifact files, group-test and correlation statistics
recomputed from the delivered cleaned table (Pearson/Spearman r and
p, BH q, group p/effect/Holm — editing either copy, or both copies
consistently, fails), chart SVG/PNG validity, report conclusion
coverage, and multiplicity consistency (adjusted p ≥ raw p). It must
print `VERIFY: PASS`. Fix table:

| Failure | Fix |
|---|---|
| `contract_fields_*` | Re-run `--auto`; a still-unfilled field has no honest source — leave it `null` and named, or supply it via the flat agent file (below) and run `build` |
| `case_id_present` | The `--case` path is wrong or the case file is broken (see `case_problems` in the check detail) — point `--case` at the real `/input/case.json` and re-run `--auto` |
| `event_hash_chain` / `event_log_matches_result` | The event log was edited, `--work` points elsewhere, or `result.json` is stale from an earlier run — re-run `--auto` to replay the DAG from scratch |
| `conclusion_numbers_match_artifacts` | A conclusion number in `result.json` disagrees with the artifacts — never hand-edit; re-run `--auto` |
| `result_group_comparisons_match_artifact` / `result_correlations_match_artifact` | The statistics copy embedded in `result.json` drifted from the artifact file (or either structure is malformed) — never hand-edit either copy; re-run `--auto` |
| `group_tests_recompute_from_cleaned` / `correlations_recompute_from_cleaned` | Artifact statistics no longer recompute from the delivered cleaned table — a cleaned table or statistic was edited; re-run `--auto` |
| `conservation_accounting` / `headline_stats_recompute` | A delivered cleaned table was edited — re-run `--auto`; never hand-edit cleaned tables |
| `dag_all_nodes_concluded` | A node is pending — re-run `--auto` |
| `charts_valid` | Re-run `--auto` to regenerate charts |
| `report_contains_conclusions` | Report is stale — re-run `--auto` |

At most 2 repair rounds; after that deliver the honest partial result
with the failing check disclosed in `limitations`.

## Optional agent input — exactly one flat file

The only file an agent may fill is `/app/work/agent_notes.json`, a flat
JSON object. Recognized keys: `grouping_override` and
`target_override` (exact column names, boundary-matched — substrings
never cross-match), plus any contract field name mapped to a string
value for fields the driver honestly cannot derive. After editing it,
rebuild the projection without recomputing statistics:

```bash
python3 /skills/weekly-skill/scripts/notebook_runner.py build --case /input/case.json --input-dir /input --out /app/output --work /app/work
```

`build` prints `MISSING: ...` listing every contract field still
unfilled, then re-run `verify`. If `grouping_override` /
`target_override` differs from the grouping/target the statistics were
computed with, `build` automatically falls through to a full `--auto`
recompute (printed as `BUILD: ... 自动全量重跑`) so an override is
never a silent no-op; `build` otherwise preserves the run's target,
grouping, limitations, and verification record. Never edit artifacts,
cleaned tables, or `result.json` by hand — they are projections of
the event log.

## Check task coverage

Read `/app/output/artifacts/task_coverage.json` (also in
`result.json`). Every extracted task ask is `answered`, `partial`, or
`not_computable` with evidence conclusion ids. For a `partial` ask the
driver genuinely cannot compute (a named domain model, a specific
calculation it did not perform): compute it yourself from the
delivered artifacts with the same discipline (named inputs, declared
checks, reason-coded exclusions), write the artifact under
`/app/output/artifacts/`, add its text value to the flat agent file
under the relevant contract field, then run `build` and `verify`. If
the task names a column that is not in the table, report the actual
column list from `profile.json` in limitations — do not substitute a
similar column (exact/boundary matching is deliberate: `response`
never matches `response_time`).

## How the notebook works (declared rules)

- **Event sourcing**: every fact enters as an immutable event in
  `work/events.jsonl` (`seq, type, node, payload, prev_hash, hash`).
  Conclusions carry `traceability.event_seqs`; the report and
  `result.json` are projections rebuilt from artifacts, and `verify`
  checks the hash chain, so post-hoc number editing is detectable.
- **DAG execution with recovery branches**: each node declares
  dependencies and a completion criterion (`artifacts/dag_plan.json`).
  Declared recoveries run automatically: ingest falls back to latin-1
  re-read on encoding failure; group tests fall back to rank tests,
  then to a disclosed empty result; multi-predictor regression
  failure (singular design, too few complete cases) degrades to a
  single-predictor regression on the strongest Spearman correlate;
  chart failure delivers chart data tables instead of graphics. A
  failed node blocks only its dependents, which conclude
  `not_computable` with the upstream reason — every analysis question
  ends with a conclusion, never a pending bucket.
- **Ingest**: recursive inventory with SHA-256 per file; CSV/TSV/TXT/
  DAT/SSV with delimiter sniffing and UTF-8 → GB18030 → latin-1
  decoding (encoding and corrupt-char count recorded); semicolon
  files parse decimal commas as decimals, and quoted decimal-comma
  cells (`"12,5"`) in comma/TSV files parse as decimals too
  (thousands groups `1,000` stay thousands; conversions disclosed);
  XLSX all sheets; SQLite
  tables+views read-only with schema and a `SELECT` reconciliation
  log; JSON records/columnar JSON/JSONL flattened, including wrapper
  objects holding a record list under any key
  (`{"measurements": [...]}`) and dict-of-dicts keyed by record id
  (a lone flat JSON config object is a document, not a table, and is
  reconsidered as a single-row table only if no real table exists).
  Unit-suffixed numbers
  (`12.3 kg`, `5%`) parse as measurements. `case.json` itself is the
  contract carrier, never ingested as a data table; prior skill
  outputs in the input dir are isolated as `prior_product`.
- **Dictionary, roles, alignment**: dictionary documents are matched
  line-by-line to columns by exact name (unit, valid range, key flag,
  source line kept; a range is accepted only with a range keyword or
  unit on the line; the unit is read from the token after the column
  name or a unit keyword, never from the column name itself).
  Declared missing-value sentinels (`-999 表示缺失`, `missing code
  -999`) and declared units are recorded per column and enforced in
  cleaning (below). Roles (identifier / datetime / categorical /
  measurement / text) keep IDs and dates out of measurement
  statistics; identifier-named columns stay identifiers even when
  keys repeat (repeated measures). The fact table is scored by
  multi-column eligibility, having measurement columns, a
  task-mention gate (≥2 columns named in the task, counting
  data-dictionary Chinese aliases such as 含水率 → `moisture_pct`),
  then row count — so a wide-but-short dimension/lookup table never
  outranks the observation table. The grouping factor may be a
  categorical column, a unit-suffixed dose column (`5mg`/`10mg`/
  `20mg`, kept numeric for dose-response modeling), or a
  low-cardinality integer-coded factor (`001`/`1`/`2` stay distinct
  groups). Cross-table joins match keys by exact, normalized, or
  synonym names (`sample_id` = `SampleID` = `样本编号`) with pure
  numeric key canonicalization (`001` = `1`; decorated keys like
  `5mg` vs `5g` compare exactly and never merge), require ≥50%
  value containment, never join on missing keys, reject joins whose
  duplicate dimension keys disagree on the joined values (a
  first-match graft would be arbitrary), left-join onto the fact
  table, and report matched/unmatched/duplicate-key counts plus
  rejected join candidates.
- **Cleaning**: exact duplicates removed (`DUP_EXACT`); IQR outliers
  and dictionary range violations flagged and kept; missing values
  kept and handled per-step by complete cases, with counts disclosed.
  Conservation holds per table and is re-verified. Declared-value
  repairs run before statistics, each reason-coded in the ledger:
  dictionary-declared sentinel codes (`-999` etc.) become missing
  (`SENTINEL_MISSING`, never averaged as data), and a column mixing
  units of one dimension (`1.2 kg` beside `1200 g`) is unified to the
  dictionary unit, or the most frequent unit when none is declared
  (`UNIT_CONVERTED`; mass mg/g/kg, length mm/cm/m/km, volume ml/l).
  Join-key and identifier columns are never rewritten by unit
  conversion — decorated keys (`5mg` vs `5g`) keep their identity.
  Cross-dimension mixes stay unconverted with a stated limitation.
- **Statistics**: normality heuristic (|skew| ≤ 1, |excess kurtosis|
  ≤ 2, Jarque-Bera alongside) selects Welch t vs Mann-Whitney and
  ANOVA vs Kruskal-Wallis; Brown-Forsythe variance homogeneity and
  per-comparison MDE (Cohen d at 80% power) are measured, and each
  conclusion's `method_rationale` cites them. Multi-group tests add
  pairwise post-hoc comparisons (Holm within the variable) so the
  conclusion names exactly which groups differ — including the pairs
  that do not; Mann-Whitney carries a Hodges-Lehmann estimate with
  CI; descriptive means carry t CIs. Every group test also carries an
  effect-size 95% CI (Cohen d: Hedges–Olkin; rank-biserial: Fisher z;
  eta²: noncentral-F inversion with a deterministic-bootstrap
  fallback at near-zero F; epsilon² and Cramér V: deterministic
  bootstrap, fixed seed, N ≤ 2000). Levels with n < 2 cannot be
  tested and are named in the conclusion as excluded, never silently
  dropped. Grouping factors are identified by column name/alias
  mentions **or by ≥2 mentioned level values** ("treatment 与 control
  两组" identifies `arm` even when the column name never appears);
  rate-framed outcome columns （治愈率 → `cured`) are penalized as
  grouping candidates so an outcome never hijacks the grouping.
  Additional task-named groupings (e.g. `cultivar` beside
  `irrigation`) are tested in their own Holm family over the
  measurements their asks name. Categorical and binary outcomes get
  contingency-table tests (chi-square, or Fisher exact when a 2×2
  expected count < 5) with per-group proportions and Wilson CIs,
  2×2 odds ratios and Newcombe risk differences. Paired designs are
  detected and tested as paired: wide pre/post column pairs
  (`pre_score`/`post_score`, 治疗前/治疗后， baseline/follow-up) and
  long repeated-measures layouts (identifier repeated across exactly
  two grouping levels with ≥5 complete pairs covering ≥80% of
  subjects) use paired t / Wilcoxon signed-rank with Cohen dz —
  never an independent-samples test on paired rows. Group tests get
  Holm correction within each declared family (primary /
  secondary:<grouping> / categorical / paired; families never share
  a correction pool); correlations (Pearson + Spearman) get
  Benjamini-Hochberg q-values over all pairs (capped at 24
  measurement columns with disclosure), and subgroup asks （亚组/
  分层/"分 X 看…相关") get within-level correlations under their own
  BH family. Every result carries effect size, 95% CI where defined,
  and n. Non-significant results say "未检测到…差异" (not detected)
  with the CI — never "no effect". Repeated identifier keys raise an
  independence warning that downgrades conclusion grades (paired
  conclusions are exempt — the pairing is the design), and duplicate
  keys with conflicting values are disclosed as `DUP_KEY_CONFLICT`.
- **Models**: regression compares OLS and ridge (λ=1/10/100) by
  deterministic 5-fold CV, so collinear designs degrade to ridge;
  coefficients carry SE, 95% CI, p, and standardized β; diagnostics
  include VIF (inverse correlation matrix; a singular design says
  "VIF 不可算" with the reason, never "no collinearity"), Cook's
  distance influence points, Breusch-Pagan, residual Jarque-Bera,
  and a log1p transform screen for right-skewed predictors (adopted
  as a sensitivity headline only on ≥2% CV-RMSE improvement).
  Adjustment asks （校正/控制…后/协方差/ANCOVA) add the grouping
  factor as dummy terms (reference = first level) and report the
  adjusted coefficient of the asked predictor; interaction asks add
  dummy×numeric products and state whether the interaction is
  significant. Classification compares centroid / kNN-3 / kNN-5 /
  GaussianNB by stratified 5-fold CV (accuracy, balanced accuracy,
  confusion matrix, per-class recall, ANOVA-F feature ranking) with
  the regression target excluded from features as a leakage guard.
  Time trends aggregate by period from parsed dates only —
  `year_provenance` records the source column and years seen; years
  are never taken from file metadata or outside information — monthly
  first, falling back to daily aggregation when fewer than 3 monthly
  periods exist (a within-month daily series is still a trend), with
  a slope 95% CI from the period-means OLS residuals and a Spearman
  monotonic-trend check beside the OLS slope; a non-significant
  Spearman check is stated as such, so a slope sign is never dressed
  up as an established trend. All JSON deliverables serialize
  non-finite numbers as `null` — `Infinity`/`NaN` tokens never reach
  `result.json`, so strict JSON parsers always succeed.
- **Synthesis**: conclusions carry a magnitude band (Cohen d / eta² /
  epsilon² / |ρ| / R² / balanced-accuracy cutoffs), a strength grade
  (strong / moderate / weak) from declared rules combining adjusted
  significance, independence warnings, and model strength, plus what
  evidence would change the grade. `chart_conclusion_map.json` links
  each chart to the conclusions it directly evidences vs distribution
  context. `headline_answers.json` answers each task ask directly
  with numbers inline. Coverage is column-specific: an ask counts as
  answered only when a conclusion addresses a column the ask names
  (by name, alias, or ≥2 mentioned level values) — an irrigation
  comparison never answers a cultivar question, and a subgroup ask
  needs a subgroup conclusion. Asks naming a column absent from the
  table stay `partial` with the actual column list named; the closest
  existing conclusion may be shown only labeled as not directly
  answering the ask. Descriptive asks （描述 X 的分布） are answered
  from the describe artifact for the named column even when it is not
  among the headline descriptive conclusions, and extreme asks
  （找出 X 最高的行） are computed from the cleaned table naming the
  identifier value. Sensitivity recomputes headline group tests,
  regression R², and the strongest BH-significant correlation under
  exclude-IQR and median-impute policies and labels each check
  robust or fragile. Charts include the task-asked correlation pair
  and task-asked grouping variable beside the strongest-pair and
  target charts.
- **Deliverables** under `/app/output`: `result.json` (`case_id` +
  every contract field; Chinese and English names map by
  longest-alias, boundary-safe matching), `report.md` (opens with
  per-ask direct answers, then data/caliber, cleaning ledger, DAG
  plan and node outcomes, conclusions with grades and supporting
  charts, chart rationale, sensitivity/uncertainty, failure branches
  and limitations, reproduction command), and `artifacts/` (profile,
  dictionary, field alignment, cleaned tables, anomalies, describe,
  assumptions, group comparisons, correlations, regression +
  diagnostics, classification, time series, SQL reconciliation,
  conclusions, chart specs + SVG/PNG, chart-conclusion map,
  uncertainty summary, sensitivity, task coverage, headline answers,
  DAG plan, lineage, verification). Charts: histograms for
  distribution shape, boxplots for group distributions, mean±95% CI
  error bars for effect precision, scatter for the strongest pair,
  correlation heatmap for collinearity blocks, residuals-vs-fitted
  for regression diagnostics, class scatter for separability, line
  for time trends, per-group proportion bars with Wilson CIs for
  categorical outcomes, a boxplot for task-named secondary groupings,
  and a pre-vs-post scatter for wide paired designs — each spec
  records its selection rationale. The verify gate (20 checks)
  recomputes group tests by declared design and family, correlations
  (pooled and subgroup BH families separately), and every chart's
  data (histogram bins, box/error-bar group statistics, scatter and
  residual counts, heatmap matrix, trend points, proportion bars)
  from the cleaned table and artifacts, so a chart can never quietly
  disagree with the conclusions it evidences.
- **Failure behavior**: exit 0 with an honest partial deliverable for
  missing case file, empty tables, encoding corruption, and
  unparseable inputs (a missing/broken case file is named in
  `limitations`, forces `status: partial`, and fails `verify` on
  `case_id_present` so a wrong `--case` path cannot pass silently);
  `status` is `partial` when a contract field is honestly unfillable,
  a DAG node failed without recovery, the case file is broken, no
  table was analyzable, any task ask in the coverage ledger is not
  fully answered, or the self-verification gate failed (the
  failed checks are named in `limitations` — a deliverable never
  claims `complete` while its own verify says FAIL). The only
  nonzero `--auto` exit is the misdirect guard (exit 3, nothing
  written). Large tables stay tractable: classification CV uses a
  disclosed deterministic stratified subsample above 1200 rows,
  scatter plots cap plotted points at 2000 (totals recorded),
  correlations cap at 24 measurement columns with disclosure,
  SQLite reads cap at 200000 rows with the truncation disclosed,
  and every chart ships a PNG preview rendered from its own data
  alongside the SVG.

## Worked example (bundled sample)

`samples/` holds a greenhouse tomato irrigation trial
(`greenhouse.csv`, 49 rows: 3 irrigation regimes, fertilizer,
collinear temp/humidity, yield, brix, harvest dates, plus a planted
exact duplicate, 2 missing yields, and one 28.5 kg outlier against a
dictionary range of 0–15), its `dictionary.md`, `case.json` (21
contract fields including an intentionally unfillable
`sponsor_notes`), and `task.md`. Running `--auto` on it produces:
conservation `49 = 48 + 1`, yield-by-irrigation significant after
Holm correction (Kruskal-Wallis p=8e-08, ε²=0.792056, effect 95% CI
[0.711559, 0.860962]) with pairwise post-hoc naming the differing
pairs (drip vs sprinkler, drip vs flood, sprinkler vs flood) and any
non-significant pair, temp/humidity
VIF ≈ 7.5 recorded in diagnostics, sensitivity checks 4/5 robust
(regression R² fragile under outlier exclusion: 0.265 → 0.686,
disclosed; the temp~humidity correlation is robust), 13 charts
(each with a PNG preview, including the task-asked yield~brix
scatter), 20 graded conclusions, all 7 task asks answered,
`VERIFY: PASS`, status `partial` solely for `sponsor_notes`. `samples/selftest.py` verifies on synthetic
ground-truth cases: Concrete-shaped collinearity (VIF slag/ash
> 1000) and log(age) screen, null-effect wording, empty-table
partial delivery, the `response`/`response_time` substring trap,
date-year provenance (2024/2025/2026 from the column only), GBK +
SQLite + Chinese contract fields, DAG regression recovery to a
single predictor (R²=0.994) with failure/recovery events logged,
Iris-shaped classification (balanced accuracy 1.0), Wine-shaped BH
correction (raw 4 → BH 2, true pair survives), tamper detection on
an edited cleaned table, and byte-identical reruns — plus, for the
declared v5 rules: secondary-grouping asks answered by their own
family, cure-rate contingency tests with the grouping identified by
level values, wide and long paired designs, sentinel and unit-mix
repairs, daily-granularity trends, n=1 level disclosure, strict-JSON
deliverables under perfect collinearity, ask extraction for
统计/描述/极值 phrasings, categorical×categorical association,
effect-CI and chart-data tamper detection, missing-column coverage
honesty, ANCOVA adjustment, subgroup correlations, and Fisher exact
on small expected counts.
