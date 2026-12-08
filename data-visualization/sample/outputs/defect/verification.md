# Verification report — enzyme-activity.csv

Chart type: `bar_points` (chart_type given in spec)
Rows: 26 in CSV, 24 plotted, excluded {'missing_x': 0, 'missing_y': 2, 'nonpositive_log': 0}

| Check | Pass | Detail |
|---|---|---|
| bar_zero_baseline | PASS | y axis lower bound = 0; corrections: spec y_min=5 would truncate bar lengths; corrected to 0 (bar length must encode value from zero) |
| all_points_within_axes | PASS | y range [0, 30] covers all 24 plotted values |
| annotations_recomputed_from_data | PASS | every annotated n / center / fit value recomputes exactly from the CSV |
| log_scale_labelled | PASS | y label: Enzyme activity (µmol·min⁻¹·mg⁻¹) |
| colorblind_safe_palette | PASS | Okabe-Ito palette + distinct marker shapes + direct labels; groups never distinguished by color alone |
| missing_data_accounted | PASS | rows in CSV=26, plotted=24, excluded={'missing_x': 0, 'missing_y': 2, 'nonpositive_log': 0} |
| uncertainty_shown_when_replicates_exist | PASS | error kind=sd; box_strip shows full distribution |
| no_dual_axis_without_justification | PASS | dual axis refused: spec requested a second y-axis ('replicate') without a written dual_axis_justification; refused — plotted 'activity_umol_min_mg' only. Dual axes invite false alignment readings; prefer faceting or normalisation. |
| svg_well_formed | PASS | SVG 8280 bytes |

## Corrections applied
- spec y_min=5 would truncate bar lengths; corrected to 0 (bar length must encode value from zero)

## Warnings
- spec requested a second y-axis ('replicate') without a written dual_axis_justification; refused — plotted 'activity_umol_min_mg' only. Dual axes invite false alignment readings; prefer faceting or normalisation.

## Annotations (all recomputed from data)

```json
{
  "Control": {
    "n": 6,
    "mean": 12.633333333333333,
    "error": 0.6022181221672648,
    "error_kind": "sd"
  },
  "Low dose": {
    "n": 6,
    "mean": 18.683333333333334,
    "error": 0.6177917664283545,
    "error_kind": "sd"
  },
  "High dose": {
    "n": 6,
    "mean": 24.583333333333332,
    "error": 0.8471520918150808,
    "error_kind": "sd"
  },
  "Inhibitor": {
    "n": 6,
    "mean": 7.05,
    "error": 0.403732584763727,
    "error_kind": "sd"
  }
}
```
