# Verification report — growth-curve.csv

Chart type: `line_ci` (chart_type given in spec)
Rows: 24 in CSV, 24 plotted, excluded {'missing_x': 0, 'missing_y': 0, 'nonpositive_log': 0}

| Check | Pass | Detail |
|---|---|---|
| bar_zero_baseline | PASS | y axis lower bound = -0.2 |
| all_points_within_axes | PASS | y range [-0.2, 1.2] covers all 24 plotted values |
| annotations_recomputed_from_data | PASS | every annotated n / center / fit value recomputes exactly from the CSV |
| log_scale_labelled | PASS | y label: OD600 |
| colorblind_safe_palette | PASS | Okabe-Ito palette + distinct marker shapes + direct labels; groups never distinguished by color alone |
| missing_data_accounted | PASS | rows in CSV=24, plotted=24, excluded={'missing_x': 0, 'missing_y': 0, 'nonpositive_log': 0} |
| uncertainty_shown_when_replicates_exist | PASS | error kind=ci95; box_strip shows full distribution |
| no_dual_axis_without_justification | PASS | single axis |
| svg_well_formed | PASS | SVG 7989 bytes |

## Annotations (all recomputed from data)

```json
{
  "all": [
    {
      "x": 0.0,
      "mean": 0.051666666666666666,
      "error": 0.008724709055957746,
      "n": 3
    },
    {
      "x": 1.0,
      "mean": 0.12166666666666666,
      "error": 0.010040333333333342,
      "n": 3
    },
    {
      "x": 2.0,
      "mean": 0.287,
      "error": 0.03171790696646504,
      "n": 3
    },
    {
      "x": 3.0,
      "mean": 0.5146666666666667,
      "error": 0.045084635584395946,
      "n": 3
    },
    {
      "x": 4.0,
      "mean": 0.7673333333333333,
      "error": 0.05422083554112554,
      "n": 3
    },
    {
      "x": 5.0,
      "mean": 0.9163333333333333,
      "error": 0.049333560863213936,
      "n": 3
    },
    {
      "x": 6.0,
      "mean": 0.9873333333333333,
      "error": 0.04099785353866445,
      "n": 3
    },
    {
      "x": 7.0,
      "mean": 1.0126666666666668,
      "error": 0.0372926666666667,
      "n": 3
    }
  ]
}
```
