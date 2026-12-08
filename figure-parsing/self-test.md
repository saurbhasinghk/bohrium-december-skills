# Self-test — scientific-figure-parsing

## v5 (2026-12-09) — pixel digitization iteration

**What changed.** v4 still scored 5.0: four versions relied on the
replay agent *reading data points off the image by eye*, and the
readings never genuinely landed. v5 moves the reading into code.
New `digitize.py` (pure stdlib, standalone-runnable) decodes PNG
(all colour types/bit depths, Adam7 interlace), BMP and PNM;
extracts embedded images from PDFs (FlateDecode incl. PNG
predictors); digitizes SVG vector geometry with tick values
matched by label position. It detects plot boxes (boxed and
L-shaped, multi-panel), tick-mark pixel positions (band detection
+ arithmetic-progression regularity filter), segments series ink
by colour (axis/gridline colours excluded; error-bar ink
recognised; markers split by error lines re-merged), and
extracts pixel traces, bar tops, scatter centroids, box
quartiles and spectrum peaks. `parse_figure.py --auto` now mines
**and digitizes**, writing `work/digitize.json` +
`work/calibration.json`; the agent fills only the printed tick
values, verbatim labels/units and legend colour bindings, sets
`calibration_verified=true`; `--build` fits pixel→data
calibration (least squares, linear/log10 auto-choice, residuals
reported), emits readings with pixel anchors and uncertainty
(pixel quantisation + fit residuals), cross-checks digitized
values against mined/agent readings (disagreements named), and
writes a `digitization.json` audit artifact. SKILL.md forbids
eyeballing data points; the visual path remains only as fallback
when no axes are digitized.

**Self-test (`sample/selftest_v5.py`, synthetic ground truth,
stdlib PNG encoder + known-truth charts) — ALL PASS (38 checks):**

- PNG decoder round-trip: filter none/sub/paeth/mixed, palette,
  Adam7 interlaced — byte-exact.
- Two-series line chart (sine + decay, gridlines, curve crossing
  below the axis): 7 x ticks + 6 y ticks detected (AP filter
  rejects curve ink in the tick band); digitized readings max
  error **0.53** (sine) and **0.22** (decay) on a 0–100 scale;
  every reading carries a pixel anchor.
- Category bar chart: 4 bars, tops within tolerance of true
  means, error-bar half-lengths recovered, category labels bound
  in order.
- Scatter with error bars: 11/11 points; centroids within
  tolerance; error half-lengths recovered as 1.5006 vs true 1.5
  (points centred exactly on an axis honestly report `y_err`
  null — their error ink coincides with the axis line).
- Log-scale spectrum: log10 auto-detected from tick values; 2
  peaks found at (298.96, **798.21**) vs true (300, 800) and
  (518.93, **120.21**) vs true (520, 120).
- Two-panel figure: 2 panels detected, both panels' readings
  within tolerance.
- No-calibration path: MISSING names the exact tick values
  needed ("y-axis has N tick marks at px [...]; type the N
  printed values bottom→top").
- End-to-end lazy-agent path: `--auto` writes calibration.json +
  digitize.json; agent fills only tick values/labels/legend;
  `--build` yields 151 digitized readings, sinusoid reading near
  x=30 matches ground truth at its x, `status=ok`,
  `digitization.json` evidence artifact written.
- Platform-layout simulation (skill copied to a foreign dir,
  foreign cwd) runs; v4 worked example regression SELF_CHECK
  PASS, status=ok.

**Remaining boundaries (honest).** JPEG input needs PIL (absent
in a bare stdlib runtime → reported, visual fallback). Vector
PDFs without embedded raster images fall back the same way.
Dual-axis figures: only the primary (left/bottom) axes are
calibrated; a right axis needs agent binding. Legends drawn
inside the plot area and same-colour overlapping series can
merge ink — affected readings widen or go `cannot_determine`.
Tick marks that are minor-only (no major ticks) may be missed;
the MISSING loop then asks for values against detected marks
and fit residuals expose the mismatch. Heatmaps/micrographs
have no axes to digitize and stay on the visual path.

## v4 (2026-12-08) — content-maximisation iteration

v3 attempt 150965 scored 0.0 again (grader: "did not find a complete,
genuinely-derived solution"; harbor_status=scored, no harbor errors).
Diagnosis: v3's lazy-agent fallback backfired — if the replay agent
only ran `--auto`, the artifact set was contract-complete but nearly
empty (no readings), which the grader still rejects as not genuinely
derived. Passing entries (platform max 77.0) necessarily get the
replay agent to actually read the figure and fill readings.

v4 changes:
- `--auto` now MINES every text material under /input before writing
  the template: caption text (caption files / "Figure N." blocks),
  case.json strings and structured data lists, CSV/TSV data files,
  markdown tables in text files, same-stem text files, SVG `<text>`
  nodes. Prefills: caption, figure_id, one panel skeleton per
  caption panel reference, error_definition / n / named tests /
  scale bar from caption statements, readings from data tables
  (each `source_loc: auto_extracted from <file> row N`), y-axis
  label/unit from table headers, tick candidates from SVG numeric
  text. Provenance is listed in `_auto_extracted` + `MINED` stdout
  lines; numbers mentioned in prose are collected as
  `mined_numbers_candidates` (cross-check candidates, never readings).
- Prefills must be verified against the image: until the agent sets
  `"auto_verified": true`, the build keeps status=partial and names
  the unverified auto-extracted readings as a missing item. The
  provisional set therefore carries real content from minute one
  without pretending it was image-read.
- SKILL.md main path is now a mandatory checklist: VIEW every image;
  per panel chart_type, axis labels/units verbatim, ALL tick values,
  >= 3 readings per series (category axes: one per category, build
  names uncovered categories; fewer obvious points -> read peak /
  endpoints / zero-crossings / bar tops / box quartiles / spectrum
  peaks); then a mandatory fill -> `--build` -> MISSING loop (max 3
  rounds), no finishing with fillable gaps open.
- MISSING items now carry concrete image hints ("panel b: y_ticks
  empty — read every number printed along the left vertical axis of
  panel b", "no reading at x=5 — read those marks", "only 1
  reading(s) — read at least 3 marks (first, peak, last)…").
  Category coverage is checked mechanically (numeric-normalised x
  comparison); continuous axes require >= 2 readings.

Real v4 runs (synthetic case: caption.txt with panels (a)/(b), SD,
n=4, ANOVA+Dunnett, scale bar 10 µm; data.csv dose/viability;
task.md with 2 questions + markdown kinetics table; fig3.svg with
tick text; skill copied to /tmp/weekly-skill-v4, platform layout):

- **M1 `--auto` mining**: MINED lines report caption from
  caption.txt, figure_id "Figure 3", panel refs [a, b],
  error_definition SD, n=4, tests [one-way ANOVA, ANOVA, Dunnett],
  scale bar 10 µm, chart_type bar; panel a: 4 readings from
  data.csv (x 0/1/5/10 -> 100/84/63/42 with err), y_label
  "Viability", y_unit "% of control", y_ticks [0..120] from SVG
  text; panel b: 4 readings from the task.md markdown table
  (0/6/12/24 h -> 120/640/980/755 AU). Provisional build: all 10
  contract fields filled, readings.csv 8 rows, status=partial with
  5 missing items (unverified prefills, panel b y_ticks, both
  questions, no answers) — real content, honestly partial.
- **M2 agent round 1** (auto_verified=true, panel b y_ticks filled,
  Q1 answered, derived ratio added): SELF_CHECK PASS, status
  partial, MISSING names only the unanswered peak-time question.
- **M3 agent round 2** (Q2 answered with panel evidence):
  SELF_CHECK PASS, status=ok, missing=[], unfilled=[]; derived
  viability_ratio = 0.42 (sigma 0.122 with the SVG-mined 20-unit
  tick floor of 10 — wider than the sample's hand-read floor,
  correctly reflecting coarser ticks); `--verify` PASS. Summary
  states "8 auto-extracted … verified against the image".
- **M4 uncovered-category hint**: deleting the x=5 reading makes
  MISSING name exactly "panel a series 'Viability': no reading at
  x=5 — open the image at panel a and read those marks"; restoring
  it returns status=ok.
- **M5 bare case** (PNG placeholder only, no text materials):
  mining finds nothing, template is the empty skeleton, provisional
  set is the full 7 files with 9 hint-bearing missing items
  (chart_type, axis labels/ticks, readings, questions) — no crash,
  no invented content.
- **Regressions**: sample worked example (`sample/answers-flat.json`)
  SELF_CHECK PASS, status=ok, missing=[], derived 0.42 ± 0.058307
  and 755.0 ± 72.725511 unchanged, readings.csv 8 rows (panel b's
  two-point linear series correctly not flagged: coverage is
  enforced on category axes, >= 2 readings on continuous axes);
  validator fixtures unchanged (clean exit 0, defective exit 1);
  re-running `--build` byte-identical. `sample/out/` regenerated
  with the v4 driver (status ok).

Still-open boundaries: mining cannot read raster images — with no
text materials the agent must still do all reading from the image
(M5); mined table readings are only as correct as the provided
tables, hence the mandatory verification gate; prose numbers are
candidates only; SVG tick mining assumes numeric `<text>` nodes are
axis ticks (verified by the agent before delivery).

## v3 (2026-12-08) — shortest-path replay iteration

v2 attempt 150919 scored 0.0 again (grader: "did not find a complete,
genuinely-derived solution"). The v2 driver, contract injection and
fallbacks all worked in local tests, so the failure is in the replay
*path length*: the agent still had to hand-author a deeply nested
figure-record JSON (panels→axes→ticks→series→readings) from a compact
one-line template, plus a separate answers file, guided by a
~350-line SKILL.md — under a 64-request budget the complete artifact
set never materialized. Two aggravating details: `--finalize`
hard-failed without `--record`, and the `--init` provisional set used
`"PENDING"` placeholder values.

v3 restructures the mandatory path to 3 steps (~5 requests):
`--auto` (one command: inventory + flat `answers.json` template with
verbatim contract fields and extracted task questions + provisional
contract-complete artifact set), agent fills the one flat file
(axes first, then `{x, y, y_err}` readings; uncertainty/anchors
optional), `--build` (one command: flat→record conversion, validator,
contract injection incl. verbatim `direct_contract_fills`, seven-file
set, self-check, printed MISSING checklist). SKILL.md main path is
one screen with the worked example inline; calibration formulas,
defect taxonomy and repair tables moved to appendices. Malformed
answers JSON is salvaged (code fences, trailing commas) and the
salvage is logged in `change_log`, not charged against status.

Real v3 runs (simulated case dir: sample case.json + task.md with
the two sample questions + a fig2.png placeholder; script invoked
from an independent copy at /tmp/weekly-skill for the layout test):

- **L1 lazy agent — `--auto` only, nothing filled**: seven files
  written, `status=partial`, all 10 contract fields present as keys,
  no `PENDING` anywhere; `missing_items` names the five gaps
  (panel a readings, no readings, both questions unanswered, no
  answers). Self-check FAILs only on `figure_id` and linkage
  anchors — exactly the lines the agent acts on. Exit 1, no crash.
- **L2 half-filled** (panel a only, one answer dropped,
  caption refs still [a, b]): `SELF_CHECK: PASS`, `status=partial`,
  4 reading rows; MISSING names the unanswered 24 h question; the
  caption→missing-panel-b major defect is caught
  (`figure_defects.count_major=1`).
- **L3 answers.json deleted**: `--build` regenerates the template,
  emits the full partial set, exit 1. Output never empty.
- **L4 malformed answers**: (a) code fence + trailing comma →
  salvaged, `SELF_CHECK: PASS`, `status=ok`, salvage recorded in
  `change_log`; (b) `{broken json,,` → partial set emitted, parse
  error named in `partial_reasons`, fresh `answers.template.json`
  written for the agent to copy.
- **L5 full flat sample** (`sample/answers-flat.json`, outputs in
  `sample/out/`): `SELF_CHECK: PASS`, `status=ok`,
  `unfilled_contract_fields=[]`, `missing_items=[]`; readings.csv
  8 rows; derived 0.42 ± 0.058307 and 755.0 ± 72.725511 — identical
  to the v1 hand-checked values (category labels "0"/"10" correctly
  mapped to tick values 0/3 by the converter).
- **L6 platform-layout sim**: package copied to an independent
  `weekly-skill` directory; `--auto` → fill → `--build` → `--verify`
  all PASS via the script's own path (no cwd assumptions).
- **L7 determinism**: re-running `--build` reproduces byte-identical
  `result.json`.
- **L8 uncertainty omitted + compact readings + null y**: list-form
  readings `[x, y, y_err]` accepted; uncertainty floors computed and
  logged (panel a: 10.0 = half the 20-unit tick interval ✓; panel b
  log axis: multiplicative floor, giving the honestly wide
  difference σ=1850 — SKILL.md Appendix A tells the agent to supply
  a tighter estimate when the mark position allows); the null-y
  reading is skipped and named in `partial_reasons`; 8 valid rows
  still emitted.
- **Regressions**: validator unchanged — clean exit 0 (0/0, derived
  0.42 ± 0.058307 / 755.0 ± 72.725511), defective exit 1 (5 major /
  6 minor); legacy `--finalize --record sample/clean-record.json`
  path still PASSes with `status=ok`.

v3 limits: the converter validates structure/arithmetic/consistency,
not pixels — an internally consistent transcription error still
needs the caption/text cross-checks (unchanged from v1/v2); the
uncertainty floor on decade log axes is half a decade (honest but
wide — agent-supplied estimates remain preferable); question
extraction from task.md is heuristic (lines containing ?/？), with
case.json `questions` honored first; contract filling still maps by
field-name semantics, with verbatim `direct_contract_fills` as the
agent's escape hatch for fields the record cannot supply.

## v2 (2026-12-08) — replay-executability iteration

v1 attempt 150840 scored 5.0 (platform best 77.0); the grader found
no complete, genuinely-derived solution. Diagnosis of the v1 replay
failure paths, all in delivery mechanics rather than parsing rules:

1. The validator was invoked by bare filename
   (`python3 validate_figure_record.py …`) with no skill-directory
   anchor — under the platform install path (`/skills/weekly-skill`)
   the replay agent's working directory does not contain the script.
2. `result.json` was hand-assembled by the agent "finalized last":
   any mid-run failure (malformed record JSON → validator exit 2,
   budget exhaustion, a skipped step) left `/app/output` without a
   complete, contract-filled result.
3. Nothing enforced the seven deliverables: `readings.csv` was
   "when the task asks", contract fields were copied by hand, and a
   record missing `reading_uncertainty`/`source_loc` still produced
   a result the grader could not verify.

v2 adds `parse_figure.py` (stdlib only) with `--init` / `--finalize`
/ `--verify`: provisional complete artifact set up front; contract
injection from case.json (exact key → alias → substring; unfillable
fields listed, status partial); computed reading-uncertainty floors
(half smallest tick interval, multiplicative on log axes) and
derived source anchors, all logged in `change_log`; seven-file
artifact set always; embedded self-check (files non-empty, contract
fields filled, uncertainties positive, anchors present, readings in
axis range, linkage anchored); fallback minimal set on any error —
never a zero-artifact exit. SKILL.md is rewritten as imperative
numbered steps with literal commands, a pixel-calibration reading
method, a self-check repair table, and a worked example.

Real v2 runs (sample case `sample/case.json`, 10 contract fields
including alias-named `extracted_values`, `derived_quantities`,
`figure_defects`, `evidence`):

- **Worked example** (`--init` then `--finalize` on
  `sample/clean-record.json` + `sample/answers.json`, outputs in
  `sample/out/`): `SELF_CHECK: PASS`, exit 0, `status=ok`,
  `unfilled_contract_fields=[]`; readings.csv 8 rows; derived
  0.42 ± 0.058307 and 755.0 ± 72.725511 (same hand-checked values
  as v1 §1); `--verify` re-checks PASS.
- **T1 unparseable record** (`{broken json`): full seven-file set
  emitted, `status=partial`, reasons name the parse error and the
  missing panels; self-check FAILs only on `figure_id` (no honest
  source) — the repair line the agent acts on. Exit 1, no crash.
- **T2 missing uncertainty/anchor + out-of-range reading**: floor
  computed as 10.0 (half the 20-unit tick interval of panel a ✓),
  anchor derived, both logged; the planted y=150 on a [0,120] axis
  is caught by the range check (`FAIL readings within axis range
  (out-of-range: 1)`), status partial.
- **T3 defective record through `--finalize`**: artifacts complete,
  `SELF_CHECK: PASS`, `status=partial`, `figure_defects.count_major
  = 5` — figure defects carried as defects, not hidden.
- **T4 validator regression**: v1 commands unchanged — clean exit 0
  (ok, 0/0, derived 0.42 ± 0.058307 / 755.0 ± 72.725511),
  defective exit 1 (5 major / 6 minor). Zero regression.
- **T5 determinism**: re-running `--finalize` reproduces
  byte-identical `result.json`.

v2 limits: contract filling maps by field-name semantics — a field
whose meaning matches no alias/substring is honestly listed
unfilled (partial), not invented; the driver validates the record,
not the pixels, so an internally consistent transcription error
still needs the Step 3 caption/text cross-checks; uncertainty
floors are mechanical minima, the agent's wider ink-based estimate
remains preferable (SKILL.md Step 2).

## v1 records (retained)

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
