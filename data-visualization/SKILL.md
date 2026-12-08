---
name: research-data-visualization
description: Turn research datasets into publication-ready figures whose every visual element can be re-derived from the source data — choose the chart type from data structure and message (distribution / comparison / relationship / trend / composition), enforce honest encoding (zero-based bars, justified-and-aligned dual axes only, labelled log scales, colorblind-safe palettes, uncertainty whenever replicates exist), annotate only with values recomputed from the data (n and error definition on the figure), record a figure-spec JSON that fully determines the figure, render SVG with a stdlib script, and verify the rendered figure against the data before delivery. Use for 科研数据可视化 / research data visualization tasks.
---

# Research Data Visualization — 科研数据可视化

## Runtime contract (read this first)

Inputs: `/input/case.json`, `/input/task.md`, and the dataset files
(CSV / SQLite / tables as provided) under `/input/`.
Outputs: `/app/output/`. Work: `/app/work/`.
Budget: 64 requests / 900 s.

Step 0: `ls -R /input`, read `task.md` and `case.json`. Extract
`case_id`, the `output_contract` fields, the dataset file(s), the
question the figure must answer, and any stated export requirements
(journal, column width, format). Write a provisional
`/app/output/result.json` (case_id + all contract fields, status
`"in_progress"`) **immediately**, then replace it at the end.

Deliverables in `/app/output/`:

- `figure.svg` — the figure (vector; doubles as the preview). If the
  contract asks for raster, also export `figure.png` at ≥300 dpi at
  the stated physical width (convert the SVG; never upscale a small
  raster).
- `figure-spec.resolved.json` — the figure-spec record: the complete
  data→visual mapping actually used (columns, chart type and why,
  scales, transforms, exclusions, corrections), so anyone can
  regenerate the identical figure.
- `caption.txt` — a caption that reads standalone without the paper.
- `verification.json` / `verification.md` — the figure-vs-data checks.
- `result.json` — case_id + all `output_contract` fields, honest
  status, finalized **last**.

The bundled script produces all of these:

```
python3 render_chart.py <dataset.csv> <figure-spec.json> <output_dir>
```

Your job is to (1) inspect the data and choose the chart honestly,
(2) write the figure-spec JSON, (3) run the script, (4) verify the
rendered figure against the data yourself, and (5) finalize
result.json. If the input is a SQLite database or a wide table, first
export the exact plotting table to `/app/work/plot-data.csv` with the
query/selection recorded, then run the script on that CSV — the
export step is part of the audit trail, never a silent reshape.

## Core idea

A research figure is a claim encoded in geometry. Every mark must be
recomputable from the source data, and the mapping from data to
geometry must be written down. So: **choose the chart from the data
structure and the message, encode values with position/length before
color/area, draw uncertainty whenever the data carry it, generate
every annotation from the data (never hand-type a number into a
figure), record the mapping in a figure-spec JSON, and re-read the
rendered figure against the data before delivering.** A pretty figure
whose bar lengths, axis, or error bars misstate the data is a failed
figure, however polished.

## Procedure

1. **Read the task and inventory the data.** What question must the
   figure answer, for which audience, at what size? List the dataset
   columns with types (numeric continuous / count / ordinal /
   nominal / datetime), units, missing-value tokens, duplicate rows,
   and the replicate structure (which rows are independent
   observations, which are repeated measurements). Read the data
   dictionary if provided; if a column's meaning or unit is unknown,
   say so in the caption/record instead of guessing a unit.
2. **Clean with a record, never silently.** Decide and write down:
   missing-value handling (exclude + count; never impute for a
   figure), outlier handling (keep and show unless a stated rule
   excludes; an excluded outlier is named), duplicate handling,
   category ordering (a meaningful order — dose, time, severity —
   beats alphabetical). The script counts exclusions; your record
   explains them.
3. **Choose the chart type from structure + message** (decision
   table below). State the choice and the rejected alternatives with
   reasons in the figure-spec record. If the task names a chart type
   that violates an honest-encoding rule (e.g. truncated bars, pie
   for many categories), follow the task's intent with the honest
   form and record the substitution.
4. **Write the figure-spec JSON** (schema below): columns, chart
   type, labels **with units**, error definition, scale, category
   order, export width. Labels come from the data dictionary/task,
   not from raw column names when a proper name exists.
5. **Render** with `render_chart.py`. The script enforces the
   honest-encoding rules structurally (zero bar baseline, dual-axis
   gate, log labelling, colorblind palette + shapes, n and error
   definition on the figure) and computes every annotation from the
   data. Read its `verification.md`; a FAIL is a stop, not a warning
   to wave through.
6. **Verify the rendered figure against the data yourself** (below),
   independent of the script's own checks.
7. **Caption and export.** The script drafts `caption.txt`; edit it
   so it stands alone: what is plotted, n and what n counts, error
   definition, exclusions, and the one-sentence takeaway the data
   actually support. Check export: vector SVG (or ≥300 dpi PNG at
   final width), fonts embedded/standard, minimum font ≥7 pt at
   final size, no clipped labels, readable at single-column width.
8. **Deliver.** Finalize `result.json` last: case_id + all contract
   fields + honest status (`complete` / `complete_with_flags` /
   `partial` with the reason), the chart-choice rationale, exclusion
   counts, and verification outcome.

## Chart-type decision table

| Message | Data structure | Use | Avoid (and why) |
|---|---|---|---|
| Distribution | 1 numeric var, n≥5/group | box_strip (box + every point), histogram for large n | bar of mean alone (hides shape, bimodality, outliers) |
| Distribution | 1 numeric var, n<5/group | bar_points or dot/strip with every point | box plot (quartiles meaningless at n<5) |
| Comparison | categories × numeric | bar_points (zero baseline) or dot plot with CI | pie/donut for >4 slices or unordered categories (angle/area poorly judged); 3D bars (distort length) |
| Relationship | 2 numeric vars | scatter, optional fit **only** if a linear model is defensible; state r/R² and n | connecting unordered points with a line (implies order/continuity that does not exist) |
| Trend | numeric ordered x (time/dose) with replicates | line_ci (mean + CI band + raw points) | grouped bars for time (hides continuity); smoothing that erases features |
| Trend | ordered x, no replicates | line + points, no invented band | CI band fabricated from a single series |
| Composition | parts of a whole, few parts, one total | stacked bar (100% if shares matter) or table | pie for comparing two compositions (use paired stacked bars) |
| Many categories (>8) | categories × numeric | horizontal bar sorted by value, or small multiples | one crowded vertical bar chart with rotated unreadable labels |
| Many numeric features × class (e.g. Iris/Wine-style tables) | class column + many measurements | one box_strip or scatter per feature pair, faceted; never all features in one axes | radar charts (area encodes nothing readable); parallel-coordinates without a stated reason |

## Honest encoding rules (non-negotiable)

- **Bar length starts at zero.** A bar axis that starts elsewhere
  exaggerates differences by construction. Dot/line axes may start
  above zero only when no length is being read, and the range must
  still contain every point and error bar in full.
- **Position and length before area, angle, color.** Encode the key
  quantity on an axis; use color for grouping, never as the sole
  carrier of a quantitative value that an axis could carry.
- **Dual axes only with a written justification, and aligned.**
  Two y-axes invite the reader to see alignment where none exists.
  Prefer faceting, normalising to a stated baseline, or two panels.
  If a dual axis is truly needed (e.g. capacity + efficiency over
  cycles), both axes share one gridline set, the 100%/reference line
  is drawn, and the justification is printed in the record. The
  script refuses an unjustified second axis.
- **Log scales are labelled and decade-ticked.** Say "log10 scale"
  on the axis, tick at powers of ten in original units, and never
  log-transform data containing zeros/negatives silently — those
  rows are excluded and counted, or another scale is chosen.
- **Uncertainty is drawn when the data have it.** Replicates ⇒ error
  bars or bands, with the definition on the figure: SD (spread of
  observations), SEM (precision of the mean — smaller by √n, never
  substituted silently), or 95% CI (state the method). n=1 ⇒ no
  error bar exists; say so. The caption repeats the definition.
- **n is on the figure, and n counts independent observations.**
  Technical replicates are aggregated first or shown as such; n is
  never the raw row count when rows repeat the same unit.
- **Colorblind-safe, grayscale-safe.** Okabe-Ito palette; groups
  also differ by marker shape and direct labels, so the figure
  survives color-vision deficiency and grayscale printing. No
  rainbow/jet scales for ordered data.
- **Direct labels over legends** where feasible: label series at
  their data (line ends, group centroids, category axis), so the
  reader never has to shuttle between legend and marks.
- **Every annotation is recomputable.** Means, n, fit coefficients,
  percentages printed on the figure come from the same computation
  that drew the marks. If a number cannot be recomputed from the
  delivered data + spec, it does not go on the figure.
- **No 3D, no exploded pies, no area/angle exaggeration, no
  cherry-picked ranges.** Axis ranges cover the data; subsets are
  named as subsets.

## Figure-spec schema (configuration)

`figure-spec.json` fields read by `render_chart.py`
(see `figure-spec.template.json`):

- `chart_type`: `bar_points` | `scatter` | `line_ci` | `box_strip` |
  `auto` (auto records its rationale in the resolved spec).
- `x`, `y`: column names (required). `group` (alias `color_by`):
  grouping column for scatter/line_ci.
- `x_label`, `y_label`: axis labels **including units**;
  `title`, `caption_title`.
- `error`: `sd` | `sem` | `ci95` | `none` (default `sd`).
- `y_scale`: `linear` | `log10` (default linear).
- `fit`: `linear` adds a least-squares line + r/R²/n (scatter only).
- `x_order`, `group_order`: explicit category/group order.
- `y2` + `dual_axis_justification`: second axis, gated (see rules).
- `y_min`: honoured for non-bar charts; for bars a non-zero value is
  corrected to 0 and the correction recorded.
- `case_id`: copied into result.json (patch from case.json).

## Verification (mandatory before delivery)

The script's `verification.json` checks: bar zero baseline, all
points within axes, annotations recomputed from data, log labelling,
palette safety, missing-data accounting, uncertainty presence,
dual-axis gate, SVG well-formedness. Then verify **yourself**:

1. **Spot-check values.** Pick at least two annotated numbers (a
   group mean/median, an n, a fit coefficient) and recompute them
   from the raw data with independent code or by hand. They must
   match the figure and result.json exactly.
2. **Re-read the rendered figure.** Open `figure.svg`: axis labels
   carry units; ticks match the data range; category order is the
   intended order; every category/group in the data appears; no
   point or error bar is clipped; direct labels sit on the right
   series; footnote n/error definition match the caption.
3. **Count the marks.** Number of plotted points = rows plotted in
   the resolved spec; exclusions named in the record add up to
   rows_in_csv − rows_plotted.
4. **Grayscale/legibility check.** Mentally (or by rendering)
   desaturate: groups must still be distinguishable by shape/label;
   text must be legible at final column width.
5. **Regeneration check.** Re-run the script from the resolved spec
   inputs into a scratch dir; the figure must be identical. If not,
   the spec is incomplete — fix the spec, not the figure.

## Defect taxonomy (what this skill prevents)

- **Truncated bars** — bar axis starting above zero, exaggerating
  differences. Prevented structurally (baseline forced to 0,
  correction recorded).
- **Chart–data mismatch** — pie for many/unordered categories, bars
  for a time trend, a line through unordered points, box plots at
  n<5. Prevented by the decision table.
- **Dual-axis manipulation** — two scales aligned to imply a
  correlation. Prevented by the justification gate + shared grid.
- **Log axis passed off as linear** (or vice versa). Prevented by
  mandatory labelling + decade ticks.
- **Missing or mislabelled uncertainty** — error bars absent despite
  replicates, or SEM silently drawn where SD is expected. Prevented
  by on-figure definition + caption repetition.
- **Rainbow palettes / color-only encoding** — unreadable for
  colorblind readers and in grayscale. Prevented by Okabe-Ito +
  shapes + direct labels.
- **3D distortion, area/angle exaggeration** — length/position
  replaced by volume or slice angle. Excluded by the encoding rules.
- **Annotation drift** — a number on the figure that no longer
  matches the data (copied from a draft, recomputed on a subset).
  Prevented by generating annotations from the plotted data and
  recomputing them in verification.
- **Silent data loss** — missing/outlier rows dropped without a
  count, categories vanishing. Prevented by exclusion accounting.
- **Irreproducible figures** — hand-tweaked exports nobody can
  regenerate. Prevented by the figure-spec record + regeneration
  check.

## Failure handling

- **Column missing / unparseable data** → provisional result.json
  with honest failure status naming the missing piece; deliver the
  inventory of what was found. Never fabricate a figure or data.
- **Unknown unit or column meaning** → plot with the column's own
  name, flag the unknown in caption and record; do not invent units.
- **Too few points for the requested chart** (e.g. box at n<5, fit
  at n<3) → fall back to the honest simpler form (points/bar_points,
  no fit), record the fallback.
- **All values identical / zero variance** → draw the points, error
  bar of zero length flagged as such; do not widen axes to fake
  spread.
- **Script error** → read the message, fix the spec or the exported
  CSV (in /app/work, never edit /input), rerun. If still failing,
  deliver partial outputs with the error recorded. An honest partial
  beats a pretty wrong figure.
- **Export problems** (font missing, raster too small) → fall back
  to SVG vector + standard font stack, note the substitution; never
  deliver an upscaled blurry raster as "300 dpi".

## Bundled resources

- `render_chart.py` — stdlib-only renderer + verifier:
  `render_chart.py <dataset.csv> <figure-spec.json> <output_dir>`
  writes figure.svg, figure-spec.resolved.json, caption.txt,
  verification.json/.md, result.json. Supports bar_points, scatter
  (optional linear fit), line_ci, box_strip, and auto selection.
- `figure-spec.template.json` — the spec schema with every field.
- `sample/` — three sample datasets (grouped replicates, a
  concrete-strength-style scatter, a growth-curve time series) with
  specs and recorded outputs, including a defect-demo spec whose
  truncated axis and unjustified dual axis are corrected/refused.
- `self-test.md` — recorded runs with real outputs and independent
  recomputation.
