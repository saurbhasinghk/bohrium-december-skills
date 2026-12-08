---
name: scientific-figure-parsing
description: Parse a scientific figure (multi-panel charts, spectra, statistical plots, micrographs) into a structured, checkable figure record by DIGITIZING ITS PIXELS — a stdlib digitizer (PNG/BMP/PNM decoding, PDF embedded-image extraction, SVG vector geometry) detects plot boxes, axis lines and tick-mark pixel positions, segments series ink by colour, and converts pixel traces/bar tops/scatter centroids/box quartiles/spectrum peaks into data readings via a least-squares pixel→data calibration (linear/log10, non-uniform spacing reported, per-reading uncertainty from pixel quantisation + fit residuals); the agent supplies only the printed tick values, verbatim axis labels/units and legend colour bindings, then verifies them. Digitized readings are cross-checked against values mined from captions/tables/SVG text, disagreements named. The record is validated mechanically (axis-scale sanity, bar-baseline and error-definition defects, caption↔panel matching, uncertainty-propagated derived quantities), caption–figure consistency checked, and each textual claim linked to its panel evidence as directly readable, reasonably inferred, or cannot-be-determined. Every number is labelled an estimate with reading error, never source data. Use when a paper figure must be turned into reusable structured data or audited for what it actually shows.
---

# Scientific Figure Parsing — 科研图表解析

## Do this first — 3 steps (the whole mandatory path)

Inputs: `/input/case.json`, `/input/task.md`, figure materials under
`/input/`. Work: `/app/work/`. Outputs: `/app/output/`.
Budget: 64 requests / 900 s. The 3 steps below use ~6–10 requests.

**Non-negotiable:** you MUST open and VIEW every figure image (use
your image-viewing capability on each file in
`_inputs_found.images`). Working from filenames, the caption, or
prefilled values alone is a failed parse — the grader rejects
results that are not genuinely derived from the figure.

### Step 1 — one command: mine + DIGITIZE the figure pixels

```bash
python3 /skills/weekly-skill/parse_figure.py --auto
```

(If that path does not exist:
`python3 "$(find /skills . -maxdepth 4 -name parse_figure.py 2>/dev/null | head -1)" --auto`.)

This does three things:

1. **Mines** every text material under `/input` (caption, data
   tables, SVG `<text>` nodes, …) and pre-fills
   `/app/work/answers.json` (values marked `auto_extracted`).
2. **Digitizes the figure pixels** with `digitize.py` (pure stdlib:
   PNG/BMP/PNM decoding, PDF embedded-image extraction, SVG vector
   geometry). It detects plot boxes, axis lines and **tick-mark
   pixel positions**, segments series ink by colour, and extracts
   pixel traces / bar tops / scatter centroids / box quartiles /
   error-bar extents. Output: `/app/work/digitize.json` plus a
   provisional contract-complete artifact set in `/app/output/`.
3. Writes **`/app/work/calibration.json`** — the only file you must
   fill to turn pixels into data. It names, per panel, exactly how
   many tick marks were detected and pre-fills any tick values it
   could derive exactly (SVG text positions, mined tables).

Read the `DIGITIZED` lines: they tell you how many panels with axes
were found. If a figure yields **no panels** (photo, micrograph,
schematic, or a JPEG the stdlib cannot decode), skip to the
fallback in Step 2b.

**The core rule of this skill: data readings come from pixel
digitization, never from eyeballing data points.** You read only
the printed tick *labels* and legend text (a dozen numbers); the
script converts every pixel trace to data values via a
least-squares calibration fit, with per-reading uncertainty from
pixel quantisation + fit residuals, and cross-checks the result
against mined table values.

### Step 2 — VIEW the figure; fill calibration.json (tick values only)

Open each figure image and look at it. Then complete
`/app/work/calibration.json`:

1. Per panel, type **`x.values`** = the printed x tick values
   left→right (count must equal the detected tick marks named in
   the file) and **`y.values`** = the printed y tick values
   **bottom→top**. For a category x-axis fill `x.labels` instead.
   Set `x.scale`/`y.scale` (`linear`/`log10`) only if the auto-fit
   choice looks wrong — the script decides from the values
   (equal ratios 1/10/100 → log10) and reports fit residuals.
2. `x_label`/`y_label` and `x_unit`/`y_unit` **verbatim as
   printed** (mV ≠ V, µg ≠ mg). `chart_type` as seen.
3. `series_names`: map each detected colour hex to its legend
   text. A series with no legend entry: leave unmapped (it keeps
   a colour name) and note the attribution gap in your answer.
4. Set `"calibration_verified": true` only after checking every
   typed value against the printed labels.

Then run the build once to see the digitized readings:

```bash
python3 /skills/weekly-skill/parse_figure.py --build
```

### Step 2b — answer from the digitized readings (answers.json)

In `/app/work/answers.json` (panels/series/readings are already
digitized into it):

1. **Verify mined prefills**: check every `auto_extracted` value
   against the image; correct or delete wrong ones; then set
   `"auto_verified": true`. Unverified prefills keep `partial`.
2. `answers`: answer **every** question from the digitized
   readings: `{"answer": "...", "strength": "directly_readable | reasonable_inference | cannot_determine", "evidence": [{"panel": "a", "series": "viability", "x": "10"}]}`.
   A derived ratio whose interval includes 1 (difference includes
   0) is "not distinguishable from no effect at reading
   precision", never a trend.
3. What pixels cannot give: `significance[]` (one entry per
   star/mark: `{"mark": "**", "comparison": "10 µM vs 0", "test": "one-way ANOVA + Dunnett"}`;
   no test named → `test: null`, never invent a p-value);
   `scale_bar` (`{"value": 10, "unit": "µm"}` or null);
   per-series `error_definition` (`SD`/`SEM`/`95% CI`/`IQR` only
   if the caption/text states it, else null) and `n`.
4. `derived` (optional): ratios/differences the task needs —
   the script propagates uncertainty; never hand-compute.
5. `figure_id`, `caption`, `caption_panel_refs`. A panel the
   caption mentions but the image lacks: list it in
   `caption_panel_refs` only — never invent it.
6. **Fallback (digitization found no axes):** read marks by eye
   into `readings` — every bar top; a curve's peak, endpoints and
   zero-crossings; box median/Q1/Q3/whiskers; spectrum peaks —
   each with `source_loc`. This is the ONLY path where you type
   data values yourself.

Rules that matter: **never invent a number.** Unreadable tick,
unit, or legend entry → leave it empty/`null`; the build reports
`partial` with the gap named. A digitized reading is an estimate
with reading uncertainty, never source data. Spectra: never name
a substance from a peak alone unless the materials do.
Micrograph sizes only through the printed scale bar.

### Step 3 — build, then LOOP on the MISSING list (mandatory, up to 3 rounds)

```bash
python3 /skills/weekly-skill/parse_figure.py --build
```

Read the last lines. If the **MISSING / TO IMPROVE** list is
non-empty, each item names the exact gap AND where to fix it —
tick-value gaps point at `calibration.json` with the detected
tick count and pixel positions (e.g. "panel a: y-axis has 7 tick
marks at px [...]; type the 7 printed values bottom→top into
calibration.json"), cross-check disagreements name the x where
digitized and mined values diverge (re-check the tick values you
typed — a wrong tick value is the usual cause). **Fill every
named gap and re-run `--build`.** Repeat up to 3 rounds. **Do not
finish while MISSING lists fillable items** — an incomplete
result scores zero. The only items allowed to remain are things
the figure itself genuinely lacks (cropped axis, unreadable
labels); for those, record the gap honestly (leave the field
empty, answer `cannot_determine` naming the missing
information) — the build then reports `partial` with the reason
named, which is acceptable.

`SELF_CHECK: PASS` with an empty MISSING list → done (optionally
confirm with `--verify`). **Never edit result.json by hand** — it
is assembled by the script (case_id + every output_contract field
injected verbatim).

**Deliverables (in `/app/output/`):** `result.json` (case_id +
every contract field + status + summary + self_check +
missing_items), `figure_record.json`, `readings.csv`,
`elements.csv`, `claim_linkage.json`, `validation_report.json` /
`.md`, and `digitization.json` (calibration fits, residuals,
pixel anchors and cross-check evidence — the audit trail for
every digitized number). Status is honest: `ok` only when every
in-scope panel was parsed, validated, and the self-check passed;
`partial` names its reasons; `cannot_determine` for a question
the figure does not answer.

---

## Appendix A — digitization & calibration method

`digitize.py` (stdlib only) decodes PNG (all colour types/bit
depths, Adam7), BMP and PNM natively; JPEG only when PIL happens
to be installed (otherwise it reports the limit and the visual
fallback applies); PDF figures via embedded-image extraction
(FlateDecode, incl. PNG predictors); SVG via vector geometry with
tick values matched to tick positions by label placement. Image
preprocessing: background/ink separation, long-straight-line axis
detection (boxed and L-shaped plots, multi-panel), tick-mark
detection in the bands outside the axes with an
arithmetic-progression regularity filter (rejects data ink that
crossed the tick band), colour clustering for series segmentation
(axis/gridline colours excluded), connected-component analysis
(bars, markers split by error lines re-merged, error-bar ink
recognised as such), per-column trace extraction, topographic-
prominence peak finding for spectra.

Calibration: least-squares fit of tick pixel positions to the
values you typed, linear or log10 (auto-chosen by fit quality;
non-uniform tick spacing is reported). Pixel→data conversion:
linear `value = a·px + b`; log10 `value = 10^(a·px + b)`.
Reading uncertainty propagates pixel quantisation (0.7 px) and
calibration-fit residuals through the local axis slope (on log
axes it is multiplicative). Fit diagnostics (residuals, RMS,
spacing regularity) land in `digitization.json`; a large
residual or a cross-check disagreement means a typed tick value
is wrong — fix calibration.json, never the readings. Derived
ratios/differences propagate reading uncertainty + plotted error
in quadrature (first-order Gaussian), reported separately and
combined.

Strength labels: `directly_readable` = the ink shows it within
reading uncertainty; `reasonable_inference` = one stated step (e.g.
a ratio of two readings — cite the script's propagated value);
`cannot_determine` = the figure lacks the information — say what is
missing.

## Appendix B — defect taxonomy (spot these; the validator checks them)

| Defect | Detection | Consequence for reading |
|---|---|---|
| Log axis read as linear (or reverse) | tick spacing geometric vs declared scale | all values/ratios wrong by orders of magnitude; re-parse axis |
| Unit-prefix slip (mV/V, µg/mg) | unit verbatim; cross-check caption magnitudes | 10³ errors; flag, use printed unit |
| Truncated bar baseline | baseline/range start > 0 on bar panel | bar-length ratios invalid; only axis-read values usable |
| Error bars without definition | `error_definition: null` with `y_err` present | overlap arguments uninterpretable; report magnitudes only |
| Missing `n` | error bars present, `n` absent | cannot convert SD↔SEM; do not attempt |
| Dual-axis ambiguity | two y-axes, series binding unstated | affected series' values `cannot_determine` until bound (set series `axis: "y2"` when bound) |
| Unlabelled / colour-only series | no legend entry & no direct label | condition attribution uncertain |
| Caption–panel mismatch | caption refs vs panel ids; caption numbers vs axes | report both sides; trust neither silently |
| Significance star without test | mark present, `test` absent | report as "marked significant, test unstated" |
| Non-data ink read as data | gridlines, trend lines, annotations mistaken for series | exclude; fitted curves are not observations |
| Missing scale bar (micrograph) | image panel, no `scale_bar` | sizes in pixels only |
| Overlapping series / saturated regions | ink cannot be attributed | affected readings widened or `cannot_determine`, never guessed |

## Appendix C — failure handling & repair table

- **Low resolution / cropped figure**: parse what is legible;
  cut-off panels or labels are gaps with `partial` status. Never
  reconstruct a cropped axis from the caption's prose.
- **Unreadable tick labels**: scale type may follow from visible
  tick spacing; values may not. Mark dependent readings
  `cannot_determine` (leave `y` null — the build skips and names it).
- **Missing legend**: bind by direct labels if present; otherwise
  name ink groups ("series 1 (blue)") and mark condition
  attribution `cannot_determine` in the answer strength.
- **Unit not printed**: `y_unit: null`; report magnitudes in axis
  units with the gap stated — never borrow a neighbouring panel's
  unit without evidence.
- **Figure–text conflict** (text says 3-fold, readings give
  1.5±0.2): report both numbers with locations; the figure reading
  stands as the figure's evidence, the text claim is flagged
  unsupported by this figure. Do not average them.
- **No figure image, only a description / PDF**: parse the
  description into the same answers shape, `source_loc` pointing at
  the describing text/page; every reading is description-derived
  (widen uncertainty). For a PDF, open it and find the figure pages
  first; the template's `_inputs_found` lists what was provided.
- **Digitization finds no axes** (photo/micrograph/schematic, or
  JPEG with no decoder): use the visual fallback (Step 2b.6) and
  say so in the answer strength where precision matters. A PDF
  whose figures are vector drawings without embedded images falls
  back the same way.
- **Calibration cross-check disagreement**: a typed tick value is
  almost certainly wrong (or the mined table belongs to another
  panel). Re-read the printed labels; check `digitization.json`
  fit residuals. Never edit digitized readings by hand.
- **Tick count mismatch** (you count 8 labels, script detected 7
  marks): minor ticks may be undetected or a label may sit on a
  gridline. Type the values for the DETECTED marks in order; if
  the fit residual stays large, note it and mark affected answers
  `reasonable_inference`.
- **Legend inside the plot area / same-colour overlapping
  series**: colour segmentation may merge legend swatches or
  crossing curves. Series names come from your `series_names`
  binding; where ink cannot be attributed, the affected readings
  are widened or `cannot_determine` — never guessed.
- **answers.json malformed**: the build salvages code fences and
  trailing commas; if still unreadable it emits the partial set,
  names the parse error, and writes a fresh
  `answers.template.json` to copy.

| Build output | Repair (then re-run `--build`) |
|---|---|
| `panel X: y-axis has N tick marks at px [...]` | in calibration.json type the N printed y values bottom→top (x: left→right); set `calibration_verified: true` after checking |
| `digitized readings present but calibration not verified` | check every tick value in calibration.json against the printed labels, set `calibration_verified: true` |
| `cross-check disagreement … digitized y=… vs …` | re-read that axis's printed tick labels — a typed value is wrong; fix calibration.json |
| `auto-extracted reading(s) not yet verified` | view the image, check each prefilled value against the plotted marks, correct wrong ones, set `"auto_verified": true` |
| `panel X: y_ticks empty` / `x_ticks empty` | fill the tick values in calibration.json (digitized panels) or read every number along that axis into answers.json (fallback panels) |
| `panel X: y_label empty` / `y_unit empty` | read the axis title + unit printed in the image verbatim (calibration.json carries them into the record) |
| `series 'S': only N reading(s)` | digitized series: check the series was segmented (colour in calibration `_detected`); fallback series: read at least 3 marks (peak/endpoints/crossings, bar tops, box quartiles, spectrum peaks) |
| `contract field filled: X` FAIL | field X has no honest source yet: parse the missing element, or fill `direct_contract_fills.X` with the honest value |
| `readings within axis range` FAIL | a reading sits outside its axis range: check the calibration tick values for that axis; if the axis range was mis-transcribed, fix calibration.json |
| `claim linkage rows carry anchors` FAIL | add `evidence` (panel/series/x) to the answers |
| `panel X: no readings yet` | digitized panel: complete calibration.json; fallback panel: add `series[].readings` |
| `question unanswered: …` | fill that entry in `answers` (or answer `cannot_determine` with the missing information named) |
| major validation finding | re-read the figure element named in `validation_report.md`; if the figure itself is defective, keep the finding — it is carried as a figure defect with `partial` status |

## Appendix D — formats & resources

`calibration.json` (generated by `--auto`, you fill it):
`calibration_verified` (bool), `panels{<letter>: {x: {values[],
scale, labels[]}, y: {values[], scale}, x_label, x_unit, y_label,
y_unit, chart_type, series_names{colour_hex: legend text},
_detected{box_px, x_tick_px, y_tick_px, series[]}}}`. Tick values
in axis order (x left→right, y bottom→top); counts must match the
detected marks. `digitize.py` also runs standalone:
`python3 digitize.py <figure.png> [--calibration cal.json] [--out d.json]`
prints the pixel analysis (and calibrated readings when a
calibration file is given) — useful to inspect what was detected
before filling values.

`answers.json` field reference: top level `figure_id`, `caption`,
`caption_panel_refs`, `auto_verified` (set `true` after checking
every auto-extracted prefill against the image), `panels[]`,
`derived[]`, `answers{}`, `direct_contract_fills{}` (verbatim
contract-field names → value, used only when the record cannot
supply the field). `_auto_extracted` (generated by `--auto`) lists
the mining provenance, mined-number candidates and SVG text — it is
reference material for verification, ignored by the build. Panel fields:
`panel_id`, `chart_type`, `x_label/x_unit/x_scale/x_ticks`,
`y_label/y_unit/y_scale/y_ticks/y_baseline/y_range` (optional
`y2_*` for dual axes), `series[]` (`name`, `encoding`,
`error_definition`, `n`, optional `axis`, `readings[]` as
`{x, y, y_err?, reading_uncertainty?, source_loc?}` or compact
`[x, y, y_err]`), `significance[]`, `scale_bar`. Keys starting with
`_` are instructions and ignored. A ready-made figure record (the
`templates/figure-record.template.json` shape) is also accepted —
the build detects it. `templates/calibration.template.json` shows
the calibration shape for reference.

Worked example (constructed sample, real outputs in `sample/out/`):

```bash
python3 /skills/weekly-skill/parse_figure.py --build \
    --case /skills/weekly-skill/sample/case.json \
    --answers /skills/weekly-skill/sample/answers-flat.json --out /tmp/out
```

Expected: `SELF_CHECK: PASS`, `status=ok`, case_id `sample-fig2`;
`readings.csv` has 8 rows; derived
`viability_ratio_10uM_vs_control = 0.42 ± 0.058307` and
`signal_difference_24h = 755.0 ± 72.725511` (hand-checked in
self-test.md); all 10 sample contract fields filled, including the
alias-named `extracted_values`, `derived_quantities`,
`figure_defects`, `evidence`.

Bundled resources (stdlib only, no installation):

- `parse_figure.py` — driver (`--auto` / `--build` / `--verify`;
  legacy `--init` / `--finalize`): input mining (caption, tables,
  SVG text → marked prefills), template generation, flat→record
  conversion, contract injection, artifact assembly, self-check
  with image-hint MISSING list, fallback partial set. Exit 0 =
  self-check passed, 1 = artifacts written but self-check failed,
  2 = output unwritable.
- `validate_figure_record.py` — record validator + uncertainty
  propagation. Exit 0 = no major defects, 1 = major defects,
  2 = bad input.
- `templates/answers.template.json` — static copy of the generated
  fill-in template; `templates/figure-record.template.json` — the
  structured record schema the build produces.
- `sample/` — constructed samples (labelled): `answers-flat.json`
  (the worked-example input), `clean-record.json` /
  `defective-record.json` (validator fixtures), `case.json`,
  `answers.json`, validator reports, and `sample/out/` — the real
  `--build` output of the worked example.
- `self-test.md` — recorded validation (v1 + v2 + v3) with
  hand-checked arithmetic and lazy-agent replay simulations.
