---
name: battery-cycling-plots
description: Produce publication-grade battery charge/discharge and cycling-performance figures from raw cycler CSV exports — segment charge/discharge/rest steps by current sign, compute per-cycle capacity, specific capacity, coulombic efficiency and retention strictly per the JSON config definitions, handle missing rows and partial cycles honestly, and render an SVG figure whose annotations are generated from the same computed metrics. Use for 电池充放电与循环性能作图 tasks.
---

# Battery Cycling Plots — 电池充放电与循环性能作图

## Runtime contract (read this first)

Inputs: `/input/case.json`, `/input/task.md`, battery test data files
(CSV) and the plotting config (JSON) under `/input/`.
Outputs: `/app/output/`. Work: `/app/work/`.
Budget: 64 requests / 900 s.

Step 0: `ls -R /input`, read task.md and case.json. Extract `case_id`,
the CSV data file(s), the config JSON (active mass + unit, target
cycles, retention baseline, capacity type, CE definition, figure
width), and `output_contract` fields. Write a provisional
`/app/output/result.json` (case_id + contract fields, status
"in_progress") immediately, then replace it with the final one.

Deliverables: `figure.svg` (the plot; SVG doubles as preview),
`result.json` (case_id + all output_contract fields + headline
metrics), `metrics.json` (full per-cycle table), and
`processing_record.md` (column mapping, formulas, assumptions,
missing-data handling, warnings). The bundled script writes all four;
finalize result.json last, after verification.

## Core idea

Battery figures go wrong in four places: steps mis-segmented (rest
counted as cycling, charge/discharge swapped by sign convention),
capacities computed on the wrong basis (per gram vs per cm² vs per
cell silently mixed), metrics computed against the wrong definition
(retention vs cycle 1 when the config said cycle 3; CE inverted), and
annotations that disagree with the plotted data. All four are
prevented structurally: **segment by current sign, compute every
derived quantity by script from the raw columns with the formula
recorded, take every definition from the config verbatim, and
generate figure annotations from the same metrics object that is
written to metrics.json** — never hand-type a number into the figure.

## Procedure

Run the bundled script — do not re-implement it ad hoc:

```
python3 plot_cycles.py <data.csv> <config.json> <output_dir>
```

Then verify (below) and copy outputs to `/app/output/`. If the script
fails on an unrecognized column layout, extend its alias table (step
2) rather than writing a one-off parser, and record the extension in
processing_record.md.

1. **Inventory inputs.** Identify the CSV and config. If several
   CSVs exist, process each separately; never merge cells into one
   figure unless the config says so.
2. **Map columns and units.** Recognize column-name variants
   (English/Chinese, with or without unit suffixes like
   `Current(mA)`, `时间(min)`) for time, current, voltage, cycle,
   step, capacity. Extract units from headers or config; convert to
   s / mA / V / mAh. Record the mapping. Required: current +
   voltage, plus time or capacity. If a required column is truly
   absent, stop with an honest failure status — do not invent data.
3. **Segment steps by current sign.** |I| ≤ rest threshold (default
   0.5% of max |I|, or config value) = rest; sign gives
   charge/discharge under the config's `current_sign`
   (`charge_positive` default only when config is silent, and then
   record the assumption as a warning). A cycle is one charge step +
   one discharge step (order flipped only if config says
   `discharge_first`). Cross-check against a CSV cycle column when
   present; on mismatch, segmentation wins and the mismatch is
   reported.
4. **Compute per-step capacity from raw columns.** Primary:
   Q = ∫|I| dt (trapezoidal). If a capacity column exists, compute
   its per-step span as a cross-check; >2% disagreement is flagged
   in the record (integration still used). Capacity-column span is
   the primary source only when time/current integration is
   impossible. Record which source produced every number.
5. **Compute per-cycle metrics strictly per config:**
   - specific capacity = Q / active mass (config value + unit;
     areal = Q / area, absolute = Q — one basis per figure, stated
     in the figure footnote, never mixed silently);
   - CE = config's `ce_definition` (default discharge/charge ×
     100%); never invert it to make numbers prettier;
   - retention(n) = Q_type(n) / Q_type(baseline) × 100%, with
     `capacity_type` and `retention_baseline` (first discharge /
     max / explicit cycle) taken verbatim from config. If the
     named baseline cycle is missing or partial, fall back to the
     first complete cycle **and record the fallback** — never
     silently substitute.
6. **Handle imperfections explicitly:**
   - rows with missing current/voltage/time are dropped and
     counted; measurements are never imputed or interpolated;
   - rest steps contribute zero capacity and are counted per cycle;
   - a cycle missing its charge or discharge step is *partial*:
     listed in metrics, excluded from CE/retention headlines and
     from the cycling panel;
   - CE > 100% is flagged in metrics, marked on the figure, and
     annotated — never clipped to 100;
   - first-cycle irreversibility stays visible: cycle 1 CE is
     always in the headline metrics even when target_cycles
     excludes cycle 1 from the V–Q panel.
7. **Render the figure** (script does this): V–Q panel for the
   config's target cycles (discharge solid, charge dashed, one
   color per cycle), cycling panel with capacity on the left axis
   and CE on the right axis. Axis rules: capacity axis starts at 0
   unless config overrides (a truncated axis exaggerates fade);
   CE axis is independent but carries a dashed 100% reference line;
   gridlines follow the left axis only, so the dual axes cannot be
   misread as aligned. Headline annotations (retention at last
   cycle with its baseline, first-cycle CE, CE>100% cycles) are
   generated from the metrics object.
8. **Write the record.** processing_record.md states: column
   mapping, units and scales, rest threshold, capacity source per
   step type, every formula with the config values substituted,
   dropped-row count, per-cycle flags, warnings. A reader must be
   able to recompute every headline number from the raw CSV +
   config + this record.

## Plot-type decision rules

- `combined` (default): V–Q panel + cycling panel side by side.
- `voltage_capacity`: only the V–Q panel (use when the task asks
  for curves of named cycles and no cycling trend).
- `cycling`: only the capacity/CE-vs-cycle panel.
- `rate`: combined layout; when the CSV contains distinct C-rate
  blocks (step current changes between cycle groups), annotate the
  rate per group in the cycling panel instead of inventing a
  separate rate axis the data does not support.
- Target cycles for V–Q come from config; absent config, use up to
  5 evenly spaced complete cycles including cycle 1 and the last
  complete cycle. Never cherry-pick cycles to hide fade: the
  cycling panel always shows **all** complete cycles.

## Defect taxonomy (check the figure against each)

- **Truncated capacity axis** hiding or exaggerating fade — axis
  must start at 0 unless config explicitly overrides.
- **Mixed normalization** — one panel in mAh/g, another in mAh,
  or a footnote basis that disagrees with the axis label.
- **Misaligned dual axes** — CE gridlines or tick alignment
  implying CE and capacity share a scale; keep one grid, one 100%
  reference line, labeled right axis.
- **Cherry-picked cycles** — V–Q shows only flattering cycles
  while the cycling panel (all cycles) tells another story; target
  cycles come from config, and cycle 1 is never silently dropped.
- **Swapped charge/discharge** — sign convention assumed wrong;
  sanity-check: charge branch voltage rises, discharge falls, CE
  near but below 100% after formation.
- **Rest counted as capacity** — rest rows integrated as if
  cycling, or rest voltage relaxation drawn as part of a branch.
- **Smoothed-away features** — filtering that erases plateaus,
  voltage dips, or the first-cycle irreversibility. Plot raw
  points (decimation for file size is allowed; smoothing is not).
- **Annotation drift** — a number in the figure that differs from
  metrics.json. Impossible by construction here; verify anyway.

## Verification (mandatory before delivery)

1. Recompute headline numbers independently from the raw CSV
   (spot-check at least: first-cycle CE, last-cycle retention,
   one mid-cycle specific capacity) and compare with
   metrics.json and the figure annotations. All three must agree.
2. Confirm segmentation sanity: number of complete cycles,
   charge/discharge branch directions, rest steps present where
   expected, cycle-column cross-check result recorded.
3. Confirm every config definition was honored: baseline cycle,
   capacity type, CE direction, normalization basis, target
   cycles, figure width. Quote them from processing_record.md.
4. Confirm missing-data accounting: dropped rows counted,
   partial cycles flagged, no interpolated points in the figure.
5. Open figure.svg and check: axis labels carry units, legend
   matches curves, footnote states basis + baseline + CE
   definition, no clipped curves, CE>100% markers visible if any.

## Failure handling

- Missing required column or unparseable CSV → result.json with
  honest failure status naming the missing piece; deliver the
  processing record of what was found. Never fabricate a figure.
- Config missing active mass while normalization is specific →
  fall back to absolute capacity (mAh), state the fallback in the
  figure footnote and record; do not guess a mass.
- Baseline cycle unavailable → first complete cycle, recorded.
- Script error → fix the alias/config handling, rerun; if still
  failing, deliver partial outputs (metrics if computed) with the
  error recorded. An honest partial result beats a pretty wrong
  figure.

## Hard rules

- Never fabricate, impute, or smooth away measurements. Missing
  data is dropped, counted, and disclosed.
- Never change a config-specified definition (baseline, capacity
  type, CE direction, normalization) — apply it verbatim or record
  a forced fallback.
- Every derived quantity is computed by script from raw columns,
  with its formula recorded. No hand-typed numbers in the figure.
- One normalization basis per figure, stated on the figure.
- CE > 100% and partial cycles are flagged, never hidden or
  clipped.
- Proprietary binary cycler formats are out of scope: CSV exports
  only. If given a binary format, say so in the result instead of
  guessing at its contents.

## Bundled resources

- `plot_cycles.py` — the plotting/metrics script (stdlib only):
  `plot_cycles.py <data.csv> <config.json> <output_dir>` writes
  figure.svg, metrics.json, processing_record.md, result.json.
- `config.template.json` — config schema with every field the
  script reads.
- `sample/` — synthetic datasets with analytically known truth
  (`make_synthetic.py`, `truth.json`), configs, and recorded
  outputs; see `self-test.md`.
- `self-test.md` — verification record: computed metrics vs known
  truth on both synthetic datasets.
