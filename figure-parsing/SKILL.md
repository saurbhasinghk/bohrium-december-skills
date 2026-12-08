---
name: scientific-figure-parsing
description: Parse a scientific figure (multi-panel charts, spectra, statistical plots, micrographs) into a structured, checkable figure record — per panel: chart type, axes with scale type (linear/log/category), tick values, units and baseline, legend-to-series binding, readings with explicit reading uncertainty, error-bar definition and replicate count, significance marks with their named test, scale bars — then validate the record mechanically (axis-scale sanity from tick spacing, bar-baseline and error-definition defects, caption↔panel reference matching, uncertainty-propagated derived ratios/differences), check caption–figure consistency, and link each textual claim to the panel evidence that supports it, separating what is directly readable, what is reasonably inferred, and what cannot be determined. Every number read off a chart is labelled an estimate with its reading error, never source data. Use when a paper figure must be turned into reusable structured data or audited for what it actually shows.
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

### Step 1 — one command: mine the inputs + write the fill-in template

```bash
python3 /skills/weekly-skill/parse_figure.py --auto
```

(If that path does not exist:
`python3 "$(find /skills . -maxdepth 4 -name parse_figure.py 2>/dev/null | head -1)" --auto`.)

This mines every text material under `/input` (caption text,
case.json strings and structured data, CSV/TSV data files, markdown
tables, same-stem text files, SVG `<text>` nodes) and **pre-fills**
`/app/work/answers.json`: caption, figure_id, one panel skeleton per
caption panel reference, error definition / n / named tests / scale
bar from caption statements, readings from data tables (each marked
`auto_extracted` with its source file+row), tick candidates from SVG
text. It also immediately writes a contract-complete artifact set
carrying that mined content to `/app/output/`. Read the `MINED`
lines and the `_auto_extracted` block in answers.json to see what
was prefilled and from where.

### Step 2 — VIEW the figure, verify prefills, fill the mandatory checklist

Open each figure image and look at it. Then complete **every** item
below in `/app/work/answers.json` (only this file):

**0. Verify the prefills.** For every auto-extracted value, check it
against the image: correct wrong values, delete values the figure
does not show, keep correct ones. When every prefill has been
checked, set `"auto_verified": true`. Until then the build keeps
the result `partial` and names the unverified readings — that is
deliberate.

**Per panel, all of these are mandatory:**

1. `chart_type`: bar / line / scatter / box / spectrum / micrograph
   / heatmap — as seen in the image.
2. `x_label` / `y_label` and `x_unit` / `y_unit` **verbatim as
   printed** (mV ≠ V, µg ≠ mg). `x_ticks` / `y_ticks`: **every**
   tick value printed on the axis (category axes: the category
   labels, e.g. `["0","1","5","10"]`).
3. `x_scale` / `y_scale` from the tick **values**: equal steps →
   `linear`; equal ratios (1, 10, 100…) → `log10`; named groups →
   `category`. `y_baseline`: where the y-axis starts (0 for honest
   bars; record the printed start if truncated).
4. `series[]`: one entry per legend entry / ink group. `name` =
   legend text; `encoding` = how it looks ("red circles");
   `error_definition` = `SD` / `SEM` / `95% CI` / `IQR` **only if
   the caption or text states it**, else `null`; `n` = replicate
   count if stated, else `null`.
5. **Readings — at least 3 per series, or every visible mark; on
   a category axis, one reading per category (the build names any
   uncovered category):**
   `{"x": <category label or x value>, "y": <value read off the y axis>, "y_err": <error-bar half-length, if plotted>}`.
   Read y by calibrating between two tick marks (Appendix A).
   Fewer than 3 obvious points? Read the **peak, the endpoints and
   the zero-crossings** of a curve; **every bar top** of a bar
   chart; **median/Q1/Q3/whiskers** of a box plot; **every peak
   position+height** of a spectrum. `reading_uncertainty` is
   optional (script fills half the smallest tick interval);
   supply your own wider value when ink is thick or marks overlap.
   `source_loc` optional ("panel a, bar 4 top edge").
6. `significance[]`: one entry per star/mark —
   `{"mark": "**", "comparison": "10 µM vs 0", "test": "one-way ANOVA + Dunnett"}`.
   If the figure names no test, `test: null` — never invent a p-value.
7. `scale_bar` (micrographs): `{"value": 10, "unit": "µm"}` as
   printed, else `null`. No scale bar → sizes stay in pixels.
8. `answers`: answer **every** question in the template, from your
   readings. Each answer:
   `{"answer": "...", "strength": "directly_readable | reasonable_inference | cannot_determine", "evidence": [{"panel": "a", "series": "viability", "x": "10"}]}`.
   A derived ratio whose interval includes 1 (difference includes 0)
   is "not distinguishable from no effect at reading precision",
   never a trend.
9. `derived` (optional): ratios/differences the task needs —
   `{"name": "...", "type": "ratio", "a": {"panel": "a", "series": "viability", "x": "10"}, "b": {"panel": "a", "series": "viability", "x": "0"}}`.
   The script propagates uncertainty; never hand-compute.
10. `figure_id`, `caption`, `caption_panel_refs` (panel letters the
    caption mentions). One `panels[]` object per subfigure. A panel
    the caption mentions but the image lacks: list it in
    `caption_panel_refs` only — never invent it.

**Filled example (one panel — copy this shape):**

```json
{"panel_id": "a", "chart_type": "bar",
 "x_label": "Dose", "x_unit": "µM", "x_scale": "category",
 "x_ticks": ["0", "1", "5", "10"],
 "y_label": "Viability", "y_unit": "% of control", "y_scale": "linear",
 "y_ticks": [0, 20, 40, 60, 80, 100, 120], "y_baseline": 0, "y_range": [0, 120],
 "series": [{"name": "viability", "encoding": "steel blue bars",
             "error_definition": "SD", "n": 4,
             "readings": [{"x": "0", "y": 100.0, "y_err": 6.0},
                          {"x": "1", "y": 84.0, "y_err": 5.0},
                          {"x": "5", "y": 63.0, "y_err": 7.0},
                          {"x": "10", "y": 42.0, "y_err": 5.0}]}],
 "significance": [{"mark": "**", "comparison": "10 µM vs 0",
                   "test": "one-way ANOVA + Dunnett"}],
 "scale_bar": null}
```

Rules that matter: **never invent a number.** Unreadable tick, unit,
or legend entry → leave it empty/`null`; the build reports it as
partial with the gap named. A reading is an estimate with reading
uncertainty, never source data. Spectra: peak positions/heights the
same way; never name a substance from a peak alone unless the
materials do. Micrograph sizes only through the printed scale bar.

### Step 3 — build, then LOOP on the MISSING list (mandatory, up to 3 rounds)

```bash
python3 /skills/weekly-skill/parse_figure.py --build
```

Read the last lines. If the **MISSING / TO IMPROVE** list is
non-empty, each item names the exact gap AND what to look at in the
image (e.g. "panel b: y_ticks empty — read every number printed
along the left vertical axis of panel b"). **Go back to the image,
fill every named gap in answers.json, and re-run `--build`.**
Repeat up to 3 rounds. **Do not finish while MISSING lists fillable
items** — an incomplete result scores zero. The only items allowed
to remain are things the figure itself genuinely lacks (cropped
axis, unreadable labels, unanswered-by-the-figure questions); for
those, record the gap honestly (leave the field empty, answer
`cannot_determine` naming the missing information) — the build
then reports `partial` with the reason named, which is acceptable.

`SELF_CHECK: PASS` with an empty MISSING list → done (optionally
confirm with `--verify`). **Never edit result.json by hand** — it
is assembled by the script (case_id + every output_contract field
injected verbatim).

**Deliverables (all seven, always, in `/app/output/`):**
`result.json` (case_id + every contract field + status + summary +
self_check + missing_items), `figure_record.json`, `readings.csv`,
`elements.csv`, `claim_linkage.json`, `validation_report.json` /
`.md`. Status is honest: `ok` only when every in-scope panel was
parsed, validated, and the self-check passed; `partial` names its
reasons; `cannot_determine` for a question the figure does not
answer.

---

## Appendix A — reading method (calibration)

Calibrate each axis from two tick marks: pixel positions p0, p1 with
tick values v0, v1. Linear axis:
`value = v0 + (px − p0)·(v1 − v0)/(p1 − p0)`. Log10 axis:
`value = 10^(l0 + (px − p0)·(l1 − l0)/(p1 − p0))`, l = log10(tick).
Reading uncertainty: at least half the smallest tick interval in
data units, widened for thick ink and overlapping marks; on log
axes multiplicative — `u ≈ value · (10^(0.5·Δl) − 1)` at that value.
The script fills this floor when you omit `reading_uncertainty`
(marked `computed_floor` in the change log); on a decade log axis
the floor is half a decade, so supply your own tighter estimate
when the mark position allows it. Derived ratios/differences
propagate reading uncertainty + plotted error in quadrature
(first-order Gaussian), reported separately and combined.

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
- **answers.json malformed**: the build salvages code fences and
  trailing commas; if still unreadable it emits the partial set,
  names the parse error, and writes a fresh
  `answers.template.json` to copy.

| Build output | Repair (in answers.json, then re-run `--build`) |
|---|---|
| `auto-extracted reading(s) not yet verified` | view the image, check each prefilled value against the plotted marks, correct wrong ones, set `"auto_verified": true` |
| `panel X: y_ticks empty` / `x_ticks empty` | read every number printed along that axis of panel X in the image and list them |
| `panel X: y_label empty` / `y_unit empty` | read the axis title + unit printed in the image verbatim |
| `series 'S': only N reading(s)` | read at least 3 marks of that series (peak/endpoints/crossings, bar tops, box quartiles, spectrum peaks) |
| `contract field filled: X` FAIL | field X has no honest source yet: parse the missing element, or fill `direct_contract_fills.X` with the honest value |
| `readings within axis range` FAIL | a reading sits outside its axis range: re-read that mark; if the axis range was mis-transcribed, fix `y_ticks`/`y_range` |
| `claim linkage rows carry anchors` FAIL | add `evidence` (panel/series/x) to the answers |
| `panel X: no readings yet` | add `series[].readings` for that panel |
| `question unanswered: …` | fill that entry in `answers` (or answer `cannot_determine` with the missing information named) |
| major validation finding | re-read the figure element named in `validation_report.md`; if the figure itself is defective, keep the finding — it is carried as a figure defect with `partial` status |

## Appendix D — formats & resources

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
the build detects it.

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
