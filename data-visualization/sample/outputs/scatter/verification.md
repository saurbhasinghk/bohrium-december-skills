# Verification report — concrete-strength.csv

Chart type: `scatter` (chart_type given in spec)
Rows: 34 in CSV, 34 plotted, excluded {'missing_x': 0, 'missing_y': 0, 'nonpositive_log': 0}

| Check | Pass | Detail |
|---|---|---|
| bar_zero_baseline | PASS | y axis lower bound = 10 |
| all_points_within_axes | PASS | y range [10, 70] covers all 34 plotted values |
| annotations_recomputed_from_data | PASS | every annotated n / center / fit value recomputes exactly from the CSV |
| log_scale_labelled | PASS | y label: Compressive strength (MPa) |
| colorblind_safe_palette | PASS | Okabe-Ito palette + distinct marker shapes + direct labels; groups never distinguished by color alone |
| missing_data_accounted | PASS | rows in CSV=34, plotted=34, excluded={'missing_x': 0, 'missing_y': 0, 'nonpositive_log': 0} |
| uncertainty_shown_when_replicates_exist | PASS | error kind=sd; box_strip shows full distribution |
| no_dual_axis_without_justification | PASS | single axis |
| svg_well_formed | PASS | SVG 9532 bytes |

## Annotations (all recomputed from data)

```json
{
  "fit": {
    "slope": 0.09837252475247525,
    "intercept": 5.799028101339545,
    "r": 0.5308155998973354,
    "r2": 0.2817652010943681,
    "n": 34
  },
  "A": {
    "n": 14
  },
  "B": {
    "n": 20
  },
  "x_range": [
    238.0,
    462.0
  ]
}
```
