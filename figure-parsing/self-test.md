# Self-test — scientific-figure-parsing

All samples are constructed for validation (labelled as such in the
records); they are not case answers. Script: `validate_figure_record.py`
(stdlib only). Commands run from the package root.

## 1. Clean record — `sample/clean-record.json`

Two-panel constructed figure: (a) bar chart, viability vs dose,
y ticks 0–120 step 20, baseline 0, SD error bars, n=4, significance
mark with named test; (b) scatter, signal vs time, y log10 ticks
1/10/100/1000, two series distinguished by colour+marker, SEM, n=3.
Caption references a and b; both exist. Two derived quantities
declared (ratio, difference).

Command:
```
python3 validate_figure_record.py sample/clean-record.json \
    --out sample/clean-report.json --md sample/clean-report.md
```
Real output (`sample/clean-report.md`): status **ok**, major 0,
minor 0, no findings. Derived:
- `viability_ratio_10uM_vs_control` = **0.42 ± 0.058307**
- `signal_difference_24h` = **755.0 ± 72.725511**

Hand check (independent arithmetic):
- Ratio: a=42, σa=√(1.5²+5²)=5.220; b=100, σb=√(1.5²+6²)=6.185.
  r=0.42; σr=0.42·√((5.220/42)²+(6.185/100)²)=0.42·0.13885=0.05832. ✓
- Difference: 850−95=755; σa=√(40²+60²)=72.11, σb=√(5²+8²)=9.43;
  σ=√(72.11²+9.43²)=72.73. ✓
- Log axis (ticks 1,10,100,1000) correctly accepted as geometric;
  category x-axis on panel a not faulted for missing numeric spacing.

Exit code 0.

## 2. Defective record — `sample/defective-record.json`

Constructed figure with planted defects:
- caption references panel **c** (micrograph) that is not in the record;
- panel a y-axis ticks 0.01/0.1/1/10 declared `linear` (geometric
  spacing — a log axis misread), unit missing;
- series "strain Y" absent from legend, both series colour-only;
- one reading without `reading_uncertainty`;
- panel b bars with baseline 20 / range [20,60] (truncation);
- error bars with no `error_definition` and no `n`;
- significance star with no named test.

Real output (`sample/defective-report.md`): status **defects_found**,
**major 5, minor 6** — every planted defect caught:
major = caption→missing panel c; geometric ticks declared linear;
unlabelled series strain Y; bar baseline 20; undefined error bars.
minor = missing unit; 2× colour-only; missing reading uncertainty;
missing n; unnamed-test star. Derived ratio still computed with
propagated error (1.5 ± 0.193473) and labelled as chart readings.
Exit code 1.

## 3. Determinism and bad input

- Re-running both commands reproduces byte-identical reports
  (no randomness, no timestamps in output).
- Non-JSON input and JSON without `panels` exit 2 with a named error
  (verified by code path; the validator refuses to emit a report).

## Limits of this validation

- The validator checks the *record*, not the pixels: it catches
  inconsistencies in what the agent transcribed (scale vs tick
  spacing, references, definitions), not transcription errors that
  are internally consistent (e.g. a tick value misread in a way that
  preserves spacing). The SKILL.md procedure therefore pairs it with
  caption/text cross-checks and per-reading source locations.
- Uncertainty propagation is first-order Gaussian; on log axes the
  record stores reading uncertainty in data units at the read value,
  which the procedure requires the agent to widen appropriately.
- Samples exercise bar/scatter/line records; spectrum peak lists and
  micrograph scale-bar conversion follow the same record shape but
  are not separately sample-tested.
