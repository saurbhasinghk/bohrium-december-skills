# Figure-record validation — Fig. 5 (sample, constructed with planted defects)
Status: **defects_found** (major 5, minor 6)

## Findings
- [major] `caption` — caption references panel 'c' which is not in the figure record
- [minor] `a.y` — unit not recorded (unit magnitude errors, e.g. mV read as V, start here)
- [major] `a.y` — ticks are geometrically spaced but scale is declared linear — probable log axis misread as linear
- [minor] `a.series[strain X]` — series distinguished by colour only (fails in greyscale / colour-vision deficiency)
- [minor] `a.series[strain X].readings[0]` — reading has no reading_uncertainty — a chart reading without an error estimate overstates precision
- [major] `a.series[strain Y]` — series is neither in the legend nor directly labelled
- [minor] `a.series[strain Y]` — series distinguished by colour only (fails in greyscale / colour-vision deficiency)
- [major] `b.y` — bar baseline is 20, not 0 — bar lengths misrepresent ratios
- [major] `b.series[yield]` — error bars plotted but error_definition is missing (SD? SEM? 95% CI? — comparisons are uninterpretable)
- [minor] `b.series[yield]` — error bars present but replicate count n not recorded
- [minor] `b` — significance mark '*' without a named statistical test

## Derived quantities (from chart readings)
- yield_ratio_B_vs_A (ratio): 1.5 ± 0.193473 (1σ, reading+plotted error combined)

_All readings are estimates read off the chart image with stated reading uncertainty; they are not the underlying source data._
