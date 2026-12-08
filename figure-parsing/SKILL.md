---
name: scientific-figure-parsing
description: Parse a scientific figure (multi-panel charts, spectra, statistical plots, micrographs) into a structured, checkable figure record — per panel: chart type, axes with scale type (linear/log/category), tick values, units and baseline, legend-to-series binding, readings with explicit reading uncertainty, error-bar definition and replicate count, significance marks with their named test, scale bars — then validate the record mechanically (axis-scale sanity from tick spacing, bar-baseline and error-definition defects, caption↔panel reference matching, uncertainty-propagated derived ratios/differences), check caption–figure consistency, and link each textual claim to the panel evidence that supports it, separating what is directly readable, what is reasonably inferred, and what cannot be determined. Every number read off a chart is labelled an estimate with its reading error, never source data. Use when a paper figure must be turned into reusable structured data or audited for what it actually shows.
---

# Scientific Figure Parsing — 科研图表解析

## Runtime contract (read this first)

Inputs: `/input/case.json`, `/input/task.md`, and the case materials
under `/input/` (figure image(s), caption text, surrounding paper text
or tables when provided). Work: `/app/work/`. Outputs: `/app/output/`.
Budget: 64 requests / 900 s.

Step 0: `ls -R /input`; read task.md and case.json. Extract `case_id`,
the task questions, the figure(s) in scope, and `output_contract`
fields. Write a provisional `/app/output/result.json` (case_id +
contract fields, status `in_progress`) immediately, then work the
procedure below, saving the figure record incrementally as each panel
is parsed.

Final deliverables in `/app/output/`:

- `figure_record.json` — the structured record (schema below), one
  entry per panel, every reading carrying `reading_uncertainty` and
  `source_loc`
- `validation_report.json` / `.md` — output of
  `validate_figure_record.py` run on the record
- `readings.csv` — flat table `panel,series,x,y,y_err,reading_uncertainty,source_loc`
  when the task asks for extractable data
- `result.json` — case_id + all output_contract fields, per-question
  answers each tied to panel/reading evidence, claim-linkage table,
  defects found, uncertainty statement; finalized last

Status must be honest: `ok` only when every in-scope panel was parsed
and validated; `partial` when a panel, axis, or series could not be
read (name what and why); `cannot_determine` for a specific question
the figure does not answer. **Never fabricate a value read from a
chart.** A reading is an estimate: it carries a reading uncertainty
derived from tick spacing and ink thickness, and it is never presented
as the authors' source data. If a tick label, unit, or legend entry
cannot be read, record it as unreadable — do not guess it into
existence.

## Core idea

A figure is evidence with a coordinate system. Parsing it means
reconstructing that system faithfully — axis type, ticks, units,
baseline, series binding — before reading any number off it, because
every classic misread (log axis taken as linear, mV taken as V,
truncated bars read as ratios, SD error bars read as SEM) is a
coordinate-system error, not a reading error. So the skill separates
three layers and never mixes them:

1. **Observation** — what the ink shows ("the bar top sits at ≈42 on
   the axis"), with reading uncertainty.
2. **Structure** — the record: axes, series, error definitions,
   caption references, mechanically validated.
3. **Interpretation** — claims linked to observations with a stated
   strength (directly readable / reasonable inference / cannot
   determine). Interpretation never rewrites an observation.

## Procedure

1. **Inventory the figure.** List panels (ids as printed: a, b, c…),
   chart type per panel (bar, line, scatter, box, spectrum,
   micrograph, heatmap…), the caption text, and any in-text references
   to the figure. Panels mentioned in the caption but not visible (or
   vice versa) are recorded as gaps immediately — do not invent the
   missing panel. If the task supplies tables alongside the figure,
   note which quantities appear in both (they cross-check readings).
2. **Parse each axis before any data.** For every axis record: label,
   unit exactly as printed (including prefix: mV ≠ V, µg ≠ mg), scale
   type, tick values with labels, range, baseline, dual-axis binding
   if present. Determine scale type from the ticks, not from habit:
   equally spaced tick *values* → linear; geometrically spaced values
   (1, 10, 100…) → log; named groups → category. Check for broken
   axes (gap marks) and inverted axes. A log axis misread as linear is
   the single most damaging figure error — when tick spacing and axis
   appearance disagree, trust the tick values and flag the conflict.
3. **Bind legend to series.** For each series record its name and its
   encoding (colour, marker, line style, direct label). A series that
   cannot be bound to a legend entry or direct label is recorded as
   unbound — its readings may still be extracted, but any claim about
   *which condition* it represents is `cannot_determine`. Colour-only
   binding is flagged (it fails in greyscale reproduction).
4. **Extract readings with uncertainty.** Read each required value
   against the calibrated axis. Reading uncertainty per reading:
   at minimum half the smallest tick interval expressed in data units,
   widened for thick ink, log axes (uncertainty is multiplicative —
   record it in data units at that value), and overlapping marks.
   Record `source_loc` for every reading ("panel a, bar 3 top edge").
   For spectra, record peak positions and heights the same way (peak
   position uncertainty from axis resolution; never identify a
   substance from a peak alone unless the materials do). For
   micrographs, convert sizes only through the printed scale bar and
   record the bar's stated length; no scale bar → sizes stay in
   pixels, flagged.
5. **Capture the statistical furniture.** Error bars: record presence,
   per-reading magnitude, the stated definition (SD / SEM / 95% CI /
   IQR / range) and replicate count `n` — from caption, methods text,
   or axis/legend annotation, wherever the materials state it. If the
   definition is nowhere stated, record `error_definition: null` and
   treat cross-group comparisons as uninterpretable beyond "the
   plotted intervals overlap / do not". Significance marks: record
   mark, comparison, and the named test; a star without a named test
   is recorded as such, never upgraded to a p-value.
6. **Assemble the record and validate mechanically.** Write
   `figure_record.json` (schema below) and run:

   ```
   python3 validate_figure_record.py figure_record.json \
       --out validation_report.json --md validation_report.md
   ```

   The validator checks axis-scale sanity from tick spacing (catches
   log↔linear misreads), bar baseline ≠ 0, log-scale bars, error bars
   without definition, missing `n`, unlabelled series, colour-only
   encoding, dual-axis ambiguity, caption↔panel reference mismatches,
   readings without uncertainty or location, and propagates reading
   uncertainty into derived ratios/differences. **Fix the record, not
   the report**: a major finding means the parsing (or the figure)
   has a problem — re-read the figure; if the figure itself is
   defective (e.g. truncated bars), keep the finding as a defect of
   the figure and carry it into the interpretation.
7. **Check caption–figure consistency.** Every panel the caption
   describes must exist and show what the caption says (same
   conditions, same comparisons); every panel shown should be
   accounted for. Caption numbers (n, doses, times) are checked
   against axis labels and annotations. Mismatches are reported as
   findings with both locations quoted — never silently harmonized.
8. **Link claims to evidence.** For each task question and each
   textual claim the materials attach to the figure, produce a
   linkage row: claim → panel(s) → readings/derived quantities →
   strength: `directly_readable` (the ink shows it within reading
   uncertainty), `reasonable_inference` (needs one stated step, e.g.
   a ratio of two readings), or `cannot_determine` (the figure does
   not contain the needed information — say what is missing). Derived
   quantities come from the validator's propagation, with the
   reading-uncertainty component visible; a derived ratio whose
   interval includes 1 (or a difference whose interval includes 0) is
   reported as "not distinguishable from no effect at reading
   precision", not as a trend.
9. **Finalize result.json last**: answers per question with evidence
   pointers (panel + reading + source_loc), the claim-linkage table,
   defects of the figure itself, unreadable/undeterminable items,
   and the provenance statement that readings are chart-derived
   estimates.

## Figure-record schema

`templates/figure-record.template.json` is the fillable form. Essentials:

```json
{
  "figure_id": "Fig. 2",
  "caption": "…",
  "caption_panel_refs": ["a", "b"],
  "panels": [{
    "panel_id": "a",
    "chart_type": "bar | line | scatter | box | spectrum | micrograph | …",
    "axes": {
      "x": {"label": "Dose", "unit": "µM", "scale": "category",
            "ticks": [{"value": 0, "label": "0"}]},
      "y": {"label": "Viability", "unit": "% of control", "scale": "linear",
            "baseline": 0, "range": [0, 120], "ticks": [{"value": 0}]}
    },
    "legend": [{"series": "viability"}],
    "series": [{
      "name": "viability",
      "encoding": {"color": "steel blue", "marker": null, "linestyle": null},
      "error_definition": "SD", "n": 4,
      "readings": [{"x": 3, "y": 42.0, "y_err": 5.0,
                    "reading_uncertainty": 1.5,
                    "source_loc": "panel a, bar 4 top edge"}]
    }],
    "significance_marks": [{"mark": "**", "comparison": "10 µM vs 0",
                            "test": "one-way ANOVA + Dunnett"}],
    "scale_bar": {"value": 10, "unit": "µm"}
  }],
  "derived": [{"name": "ratio_10uM_vs_control", "type": "ratio",
               "a": {"panel": "a", "series": "viability", "x": 3},
               "b": {"panel": "a", "series": "viability", "x": 0}}]
}
```

## Defect taxonomy (what to spot, and what it does to interpretation)

| Defect | Detection | Consequence for reading |
|---|---|---|
| Log axis read as linear (or reverse) | tick spacing geometric vs declared scale (validator) | all values and ratios wrong by orders of magnitude; re-parse axis |
| Unit-prefix slip (mV/V, µg/mg) | unit recorded verbatim; cross-check caption/text magnitudes | 10³ errors; flag, use printed unit |
| Truncated bar baseline | baseline/range start > 0 on bar panel | bar-length ratios invalid; only axis-read values usable |
| Error bars without definition | `error_definition: null` with `y_err` present | overlap arguments uninterpretable; report magnitudes only |
| Missing `n` | error bars present, `n` absent | cannot convert SD↔SEM; do not attempt |
| Dual-axis ambiguity | two y-axes, series binding unstated | affected series' values `cannot_determine` until bound |
| Unlabelled / colour-only series | no legend entry & no direct label; encoding = colour only | condition attribution uncertain |
| Caption–panel mismatch | caption refs vs panel ids; caption numbers vs axes | report both sides; trust neither silently |
| Significance star without test | mark present, `test` absent | report as "marked significant, test unstated" |
| Non-data ink read as data | gridlines, trend lines, annotations mistaken for series | exclude; note fitted curves are not observations |
| Missing scale bar (micrograph) | image panel, no `scale_bar` | sizes in pixels only |
| Overlapping series / saturated regions | ink cannot be attributed | affected readings widened or `cannot_determine`, never guessed |

## Failure handling

- **Low resolution / cropped figure**: parse what is legible; panels
  or labels cut off are recorded as gaps with `partial` status. Never
  reconstruct a cropped axis from the caption's prose.
- **Unreadable tick labels**: axis scale type may still be inferable
  from spacing of visible ticks; values are not. Record tick values
  as unreadable and mark dependent readings `cannot_determine`.
- **Missing legend**: bind series by direct labels if present;
  otherwise extract readings per ink group ("series 1 (blue)") and
  mark condition attribution `cannot_determine`.
- **Unit not printed**: record `unit: null`; magnitudes are reported
  in axis units with the gap stated — never borrow a unit from a
  neighbouring panel without evidence it applies.
- **Figure–text conflict** (text says 3-fold, readings give 1.5±0.2):
  report the conflict with both numbers and locations; the figure
  reading stands as the figure's evidence, the text claim is flagged
  unsupported by this figure. Do not average them.
- **No figure image, only a description**: parse the description into
  the same record with `source_loc` pointing at the describing text,
  and mark every reading as description-derived (higher uncertainty,
  stated).

## Configuration

- Reading-uncertainty floor: half the smallest tick interval (widen
  per Step 4). Override per case in the record notes when ink
  thickness dominates.
- Validator tolerances are fixed in the script (tick-spacing relative
  tolerance 1e-4; derived propagation is first-order Gaussian,
  reading uncertainty and plotted error combined in quadrature and
  also reported separately).

## Bundled resources

- `validate_figure_record.py` — record validator + uncertainty
  propagation (stdlib only). Call:
  `python3 validate_figure_record.py <record.json> [--out report.json] [--md report.md]`.
  Exit 0 = no major defects, 1 = major defects, 2 = bad input.
- `templates/figure-record.template.json` — fillable record schema.
- `sample/clean-record.json`, `sample/defective-record.json` —
  constructed samples (labelled as such) with real validator outputs
  in `sample/clean-report.*` and `sample/defective-report.*`.
- `self-test.md` — recorded validation with hand-checked arithmetic.
