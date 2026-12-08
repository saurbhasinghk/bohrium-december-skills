# Self-test — render_chart.py recorded runs

All runs below were executed with the bundled script (Python stdlib
only) on the sample datasets in `sample/`. Outputs are kept under
`sample/outputs/<run>/` (figure.svg, figure-spec.resolved.json,
caption.txt, verification.json/.md, result.json). Sample data are
illustrative, not formal case results.

## Commands

```
python3 render_chart.py sample/enzyme-activity.csv  sample/spec-bar.json     sample/outputs/bar
python3 render_chart.py sample/enzyme-activity.csv  sample/spec-box.json     sample/outputs/box
python3 render_chart.py sample/concrete-strength.csv sample/spec-scatter.json sample/outputs/scatter
python3 render_chart.py sample/growth-curve.csv      sample/spec-line.json    sample/outputs/line
python3 render_chart.py sample/enzyme-activity.csv  sample/spec-defect.json  sample/outputs/defect
```

## Console results (real)

```
OK chart_type=bar_points plotted=24 checks=9/9 pass -> sample/outputs/bar
OK chart_type=box_strip plotted=24 checks=9/9 pass -> sample/outputs/box
OK chart_type=scatter plotted=34 checks=9/9 pass -> sample/outputs/scatter
OK chart_type=line_ci plotted=24 checks=9/9 pass -> sample/outputs/line
OK chart_type=bar_points plotted=24 checks=9/9 pass -> sample/outputs/defect
```

The 9 checks: bar_zero_baseline, all_points_within_axes,
annotations_recomputed_from_data, log_scale_labelled,
colorblind_safe_palette, missing_data_accounted,
uncertainty_shown_when_replicates_exist,
no_dual_axis_without_justification, svg_well_formed.

## Run 1 — bar_points with 95% CI (enzyme-activity.csv)

26 rows in CSV, 24 plotted, excluded `missing_y=2` (one empty cell,
one `NA`) — counted and named, never imputed. Annotations written
into result.json / verification.md:

```json
{
  "Control":   {"n": 6, "mean": 12.633333333333333, "error": 0.6320919679920004, "error_kind": "ci95"},
  "Low dose":  {"n": 6, "mean": 18.683333333333334, "error": 0.6484381639755638, "error_kind": "ci95"},
  "High dose": {"n": 6, "mean": 24.583333333333332, "error": 0.8891762190364746, "error_kind": "ci95"},
  "Inhibitor": {"n": 6, "mean": 7.05,               "error": 0.42376028660080933, "error_kind": "ci95"}
}
```

Verification excerpt (sample/outputs/bar/verification.md):

```
| bar_zero_baseline | PASS | y axis lower bound = 0 |
| all_points_within_axes | PASS | y range [0, 30] covers all 24 plotted values |
| annotations_recomputed_from_data | PASS | every annotated n / center / fit value recomputes exactly from the CSV |
| missing_data_accounted | PASS | rows in CSV=26, plotted=24, excluded={'missing_x': 0, 'missing_y': 2, 'nonpositive_log': 0} |
```

**Independent recomputation** (separate code path, Python
`statistics` module, not the script's own functions):

```
independent Control n,mean,sd = 6 12.633333 0.602218
script annotation = {'n': 6, 'mean': 12.633333333333333, 'error': 0.6320919679920004, 'error_kind': 'ci95'}
independent 95%CI halfwidth= 0.632092 match: True
svg has n=6 labels: 4 | has CI footnote: True | baseline note: True
```

The figure carries `n=6` above each bar, the footnote
"error bars: 95% CI", and "Bar baseline = 0".

## Run 2 — box_strip (same data)

Medians/quartiles in result.json: Control median 12.65 (Q1 12.25,
Q3 13.05, range 11.8–13.4); High dose median 24.45 (Q1 23.97,
Q3 25.15); Inhibitor median 7.0 (Q1 6.82, Q3 7.33). Every one of
the 24 observations is drawn as a strip point; 9/9 checks pass.

## Run 3 — scatter with linear fit (concrete-strength.csv)

Generated caption (sample/outputs/scatter/caption.txt):

```
Compressive strength vs cement content.
Each point is one observation of Compressive strength (MPa) against Cement content (kg/m³).
Dashed line: least-squares fit y = 5.799 + 0.09837·x (Pearson r = 0.5308, R² = 0.2818, n = 34).
Source data: concrete-strength.csv (34 observations plotted). Figure regenerated from figure-spec.resolved.json by render_chart.py.
```

Fit coefficients, r, R² and n are computed from the 34 plotted
points and recomputed in the `annotations_recomputed_from_data`
check. Groups (mix A/B) are distinguished by Okabe-Ito color **and**
marker shape and labelled directly at their centroids with n.

## Run 4 — line_ci (growth-curve.csv)

Mean line over days 0–7 with a 95% CI band from 3 replicates per
day and all 24 raw points drawn. Caption states the band definition
and replicate count. 9/9 checks pass.

## Run 5 — defect demo (spec-defect.json)

The spec deliberately asks for two dishonest encodings:
`y_min: 5` (truncated bars) and a second y-axis (`y2: replicate`)
with no justification. The script corrects/refuses both and records
it in result.json:

```
corrections_applied:
['spec y_min=5 would truncate bar lengths; corrected to 0 (bar length must encode value from zero)']
warnings:
["spec requested a second y-axis ('replicate') without a written dual_axis_justification; refused — plotted 'activity_umol_min_mg' only. Dual axes invite false alignment readings; prefer faceting or normalisation."]
```

All 9 verification checks still pass on the corrected figure.

## Additional probes

- `chart_type: "auto"` on growth-curve.csv → selected `line_ci`
  (numeric ordered x with replicates), rationale recorded in the
  resolved spec; 9/9 checks pass.
- `y_scale: "log10"` on enzyme-activity.csv → axis labelled
  "log10 scale", decade ticks in original units; 9/9 checks pass.

## What is not covered by these tests

- Raster (PNG) export: the script emits vector SVG (which is also
  the preview). PNG conversion at ≥300 dpi is an export step the
  SKILL.md instructs, not something the script performs.
- Faceted multi-panel figures: the script renders one panel per run;
  multi-panel layouts are composed by running it per panel with a
  shared spec (documented in SKILL.md's decision table guidance),
  not automated.
- Datasets beyond a few thousand rows: SVG point counts grow
  linearly; decimation for very large scatters is a manual spec
  decision, not implemented.
