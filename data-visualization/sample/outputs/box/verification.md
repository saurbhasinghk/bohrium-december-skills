# Verification report — enzyme-activity.csv

Chart type: `box_strip` (chart_type given in spec)
Rows: 26 in CSV, 24 plotted, excluded {'missing_x': 0, 'missing_y': 2, 'nonpositive_log': 0}

| Check | Pass | Detail |
|---|---|---|
| bar_zero_baseline | PASS | y axis lower bound = 2.5 |
| all_points_within_axes | PASS | y range [2.5, 27.5] covers all 24 plotted values |
| annotations_recomputed_from_data | PASS | every annotated n / center / fit value recomputes exactly from the CSV |
| log_scale_labelled | PASS | y label: Enzyme activity (µmol·min⁻¹·mg⁻¹) |
| colorblind_safe_palette | PASS | Okabe-Ito palette + distinct marker shapes + direct labels; groups never distinguished by color alone |
| missing_data_accounted | PASS | rows in CSV=26, plotted=24, excluded={'missing_x': 0, 'missing_y': 2, 'nonpositive_log': 0} |
| uncertainty_shown_when_replicates_exist | PASS | error kind=sd; box_strip shows full distribution |
| no_dual_axis_without_justification | PASS | single axis |
| svg_well_formed | PASS | SVG 9217 bytes |

## Annotations (all recomputed from data)

```json
{
  "Control": {
    "n": 6,
    "median": 12.65,
    "q1": 12.249999999999998,
    "q3": 13.049999999999999,
    "min": 11.8,
    "max": 13.4
  },
  "Low dose": {
    "n": 6,
    "median": 18.700000000000003,
    "q1": 18.225,
    "q3": 19.099999999999998,
    "min": 17.9,
    "max": 19.5
  },
  "High dose": {
    "n": 6,
    "median": 24.45,
    "q1": 23.974999999999998,
    "q3": 25.150000000000002,
    "min": 23.6,
    "max": 25.8
  },
  "Inhibitor": {
    "n": 6,
    "median": 7.0,
    "q1": 6.824999999999999,
    "q3": 7.325000000000001,
    "min": 6.5,
    "max": 7.6
  }
}
```
