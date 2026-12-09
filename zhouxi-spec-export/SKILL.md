---
name: spec-compiled-artwork-export
description: Export a scientific figure to a journal production spec (TIFF/PDF/EPS exact physical size, dpi, color mode incl. CMYK/grayscale conversion, compression, embedded fonts, minimum line widths and font sizes, transparency) by compiling the requirements into a typed spec, auditing and repairing the figure before export, rendering through a closed repair loop, and preflighting the delivered file with two independent readers per format (Pillow vs stdlib TIFF IFD; PDF object/ToUnicode parser vs raw stream scan; EPS DSC vs operator scanner). Every check in preflight.json carries required/measured/pass plus a verdict and a fix; failures that cannot be repaired honestly (missing font, low-resolution raster source, EPS transparency) are concluded as failures, never edited into passes. Use when a figure script plus a requirements JSON must become a spec-exact artwork file with a truthful preflight report.
---

# 规范导出与文件检查 — Spec-Compiled Export with Dual-Reader Preflight

## Do this first — the whole mandatory path (2 commands + 1 flat file)

The skill is installed at `/skills/weekly-skill`. Always call the
script by that absolute path; your working directory will not
contain it.

**Step 1 — one command compiles the spec, exports, repairs, and
preflights.** It writes the complete product set immediately.

```bash
python3 /skills/weekly-skill/spec_export_pipeline.py --auto --case /input/case.json --task /input/task.md --input-dir /input --out /app/output --work /app/work
```

This inventories every file under `/input` (each dispositioned
exactly once: used_as_requirements / used_as_figure_source /
case_metadata / task_description / rejected with reason), compiles
the requirements JSON into a typed spec (units normalized to mm,
synonyms mapped, every default and ignored key recorded), audits
the figure (font availability, per-character glyph coverage,
stroked line widths incl. gridlines/ticks/errorbar caps/legend
handles, text-clipping overflow per side, embedded-raster
effective dpi), repairs it at the exact physical size, renders
into staging, measures the staged file with two independent
readers, and loops diagnose→fix→re-render (max 3 rounds, best
round delivered). It writes to `/app/output/`: the exported file
named by `file_name` (TIFF/PDF/EPS), `preflight.json` (every
applicable check with required/measured/pass, a verdict and a fix
per check, `all_pass`, dual-reader agreement, repair history),
and `result.json` (`case_id` verbatim + every `output_contract`
field verbatim; unfillable fields are null, listed in
`unfilled_contract_fields`, and force status `partial`). It
prints `MISSING: [...]` and `SELF_CHECK: PASS/FAIL`. After this
step the deliverable is already complete. The platform's
positional entry also works:
`python3 /skills/weekly-skill/export_artwork.py <requirements.json> <figure_script.py> <output_dir>`.

**Step 2 — adjudicate by editing ONE flat file:
`/app/work/review_flat.json`. That is the only file you ever edit.**

Read `/app/work/review.md` and work its checklist: (1) if the
wrong figure source was picked, set `__figure_script__`; (2) if
`font_family` failed because the required font is not installed,
either approve a substitute in `__font_substitute__` (recorded as
an approved substitution) or leave the honest failure standing;
(3) spec overrides go in `__spec_overrides__` only with a reason
in `__notes__` — never override a measured value; (4) failed
checks that are not honestly repairable (low-resolution raster
source, EPS transparency) stay failed with their remediation
text. Never edit `preflight.json` or `result.json` by hand.

**Step 3 — build applies adjudications; verify re-measures.**

```bash
python3 /skills/weekly-skill/spec_export_pipeline.py build --case /input/case.json --task /input/task.md --input-dir /input --out /app/output --work /app/work
python3 /skills/weekly-skill/spec_export_pipeline.py verify --case /input/case.json --out /app/output --work /app/work
```

Build re-runs the full export with your adjudications and prints
`MISSING:` / `SELF_CHECK:` again. Verify re-measures the
delivered files from disk, compares every preflight pass/measured
against the fresh measurement, and checks `case_id` plus contract
completeness. Deliver when `SELF_CHECK: PASS` and verify prints
`VERIFY: PASS`. Status is `completed` only when `all_pass` is
true and no contract field is unfilled; otherwise `partial` with
the failed checks named. At most 2 extra edit/build rounds.

That is the whole path. Everything below is reference.

## Runtime contract

- Inputs: `/input/case.json`, `/input/task.md`, a requirements
  JSON (embedded in the case, referenced by the case, or found by
  scanning `/input`), and a figure source: a Python script
  providing `make_figure()` (a module-level `fig` or plain pyplot
  state also works) or a raster image file. Multiple
  figure/requirements pairs (`figures: [...]` in the case) are
  exported as separate jobs.
- Outputs under `/app/output/`: the exported file(s) named by
  `file_name`, `preflight.json`, `result.json`. Canonical English
  keys are always present whatever language the contract uses.
- The engine is five Python modules: `spec_compiler.py` (spec
  compilation + case loading + applicability matrix),
  `figure_audit.py` (inventory, glyph/linewidth/clipping/raster
  audit, in-place repairs), `renderers.py` (TIFF finish, PDF/EPS
  rendering, PDF/EPS colorspace conversion), `readers.py` (dual
  readers + check assembly), `repair_loop.py` (closed-loop
  export), driven by `spec_export_pipeline.py` (CLI, contract
  filling, verify) and `export_artwork.py` (positional shim).
  Run them; do not hand-simulate measurements.
- Exit codes: `--auto`/`build` exit 0 whenever `result.json` was
  written (honest partial included); only `verify` FAIL exits
  nonzero (1); 2 means the output directory is unwritable.
- A mis-pointed input directory (missing/unparseable case or no
  figure source) never overwrites an existing completed output
  set: the pipeline prints `PRESERVED_EXISTING_GOOD_OUTPUT` and
  exits 0.
- Budget: 64 requests / 900 s. The mechanical pass is two script
  runs; spend the rest on Step 2.

## Method (exact definitions)

- **Spec compilation**: raw requirements are normalized to
  canonical fields (`file_name`, `format`, `width_mm/height_mm`,
  `dpi`, `color_mode`, `compression`, `font`, `transparent`,
  `min_linewidth_pt`, `min_font_size_pt`, `max_file_size_kb`,
  `embed_fonts`, `preserve_vector`, `min_raster_dpi`). Field-name
  synonyms and units (mm/cm/in/px/pt) are mapped; `source_fields`
  records which raw key supplied each field, `defaults_applied`
  lists every default with its reason, `ignored_raw_keys`
  dispositions every unrecognized key. Tolerances: size 1.0 mm,
  pixels 2, dpi 1.0, linewidth 0.02 pt. The applicability matrix
  decides which checks apply per format; non-applicable checks
  are concluded in `not_applicable_checks` with a reason — no
  check is ever left pending.
- **Figure audit (pre-export)**: every text artist is inventoried
  (expected label strings, families, sizes). Glyph coverage is
  measured per character with FT2Font char-index lookup; text
  whose glyphs are missing in the required font is routed to a
  glyph-complete fallback and the routing is logged.
  `font_family` passes when the required family is actually used
  in the export; a missing font fails honestly with install /
  approve-substitute remediation. Stroked line widths are
  measured over lines, gridlines, tick lines, spines, patches,
  collections, errorbar data/caps/bars and legend handles
  (handles are created at draw time, so the audit draws once and
  raises handle artists too); anything below the minimum is
  raised. Clipping is measured as per-side text overflow in
  renderer pixels and repaired side-aware: tight layout, then
  layout-rect insets on exactly the overflowing sides, then
  font shrink (never below the minimum font size) — the physical
  size never changes. Embedded rasters get an effective dpi =
  array pixels / placed inches at final size.
- **Rendering**: TIFF renders at exact size×dpi then Pillow
  finishes mode (RGB/RGBA/CMYK/grayscale), compression
  (none/lzw/zip/packbits/jpeg) and the dpi tag. PDF renders with
  `pdf.fonttype=42`, EPS with `ps.fonttype=42`. When the spec
  demands CMYK or grayscale for PDF/EPS, content-stream color
  operators are converted (`rg/RG`→`k/K` or `g/G`, image
  XObjects re-encoded DeviceRGB→DeviceCMYK/DeviceGray; EPS
  `setrgbcolor`→`setcmykcolor`/`setgray`) and the PDF xref is
  rebuilt — a real colorspace change, measured afterwards.
  Raster sources are converted honestly: resampling below the
  required resolution is disclosed in the render notes and the
  `raster_effective_dpi` check reports the source resolution;
  interpolation is never presented as native detail.
- **Dual readers (post-export)**: TIFF is measured by Pillow and
  by a stdlib IFD parser; PDF by a stdlib object/stream parser
  (MediaBox, font dictionaries + FontFile/Type3 scan, image
  XObjects, ToUnicode-decoded text strings, stroked-width census)
  and by an independent raw stream scan, plus a poppler
  render-back pixel check when `pdftoppm` exists; EPS by a DSC
  parser (HiResBoundingBox, Type42 embedding) and by an operator
  scanner (setlinewidth→stroke census, glyphshow text
  reconstruction). `dual_reader_agreement` fails when the two
  readers disagree. Minimum line width is measured over
  *actually stroked* paths (a `w` set before a fill-only path is
  not a visible stroke). Text presence compares the figure's
  expected labels against text extracted from the exported file
  (ToUnicode CMaps for subset TrueType; glyph names for EPS).
- **Checks**: format, readable, dual_reader_agreement,
  physical_width_mm, physical_height_mm, pixel_width/height
  (raster), dpi (TIFF tag; effective raster dpi for vector),
  color_mode, compression (TIFF), file_size_kb, fonts_embedded,
  font_family, glyph_coverage, min_linewidth_pt,
  min_font_size_pt, vector_preserved, transparency,
  text_presence, text_clipping (renderer overflow 0 and no
  border ink), content_nonblank, raster_effective_dpi. Each
  carries required/measured/pass, a verdict sentence, and on
  failure a concrete remediation; `conclusions` restates every
  check as PASS/FAIL + fix. `all_pass` is the AND of applicable
  checks.
- **Repair loop**: render→measure→diagnose→fix→re-render, max 3
  rounds from a freshly loaded figure each round (fixes never
  stack on a mutated artist tree); the best round (most checks
  passed, then smallest file) is delivered and re-measured in
  place. File-size failures switch TIFF compression to zip only
  when the spec does not mandate a compression. Unrepairable
  failures (missing font, low-resolution raster, EPS
  transparency, blank figure) stop the loop and stand as
  concluded failures.
- **Verify**: re-measures delivered files, compares preflight
  pass values against fresh measurements (a tampered preflight
  fails), and checks `case_id` and contract completeness.

## Failure handling

- **Missing/unparseable case or figure**: with no existing good
  output, `--auto` writes a field-complete partial set naming
  what is missing and exits 0; with an existing completed set,
  it preserves it untouched (`PRESERVED_EXISTING_GOOD_OUTPUT`).
- **Figure script shapes**: `make_figure()` returning a Figure
  or (fig, axes), module-level `fig`/`figure`, or pyplot state
  are all accepted; a script producing no figure is a concluded
  `figure_source` failure, not a crash loop.
- **Required font unavailable**: export proceeds with installed
  fonts, `font_family` fails with the measured families and an
  install/approve-substitute remediation; glyph routing still
  guarantees no missing-glyph boxes.
- **EPS transparency**: EPS has no alpha channel; the
  transparency check fails honestly and recommends PDF/TIFF.
- **CMYK/grayscale PDF**: converted at the operator level and
  re-measured; if conversion cannot parse a stream, the
  color_mode check reports the measured result honestly.
- **No external-software claims**: preflight states only what
  the bundled readers measured; it never claims Illustrator or
  journal-system compatibility.
- **Pipeline failure**: a render round that raises is recorded
  in `repair_history` with its error and concluded; if every
  round fails, a partial set naming the failure is delivered.

## Configuration

Tolerances are fixed conventions echoed in the compiled spec
(size 1.0 mm, pixels 2, dpi 1.0, linewidth 0.02 pt). Repair
rounds cap at 3. They are not agent-editable at runtime; use
`review_flat.json` adjudications instead of retuning.

## Worked example (synthetic, mechanics only)

Verbatim commands against the bundled sample (run from the
package root; in production use the main-path commands):

```bash
mkdir -p /tmp/se-in /tmp/se-work /tmp/se-out
cp sample/case.json sample/requirements_tiff.json sample/dose_heatmap_figure.py /tmp/se-in/
printf 'Export the figure to the journal spec and preflight it.\n' > /tmp/se-in/task.md
python3 spec_export_pipeline.py --auto --case /tmp/se-in/case.json --task /tmp/se-in/task.md --input-dir /tmp/se-in --out /tmp/se-out --work /tmp/se-work
python3 spec_export_pipeline.py verify --case /tmp/se-in/case.json --out /tmp/se-out --work /tmp/se-work
python3 sample/selftest.py
```

Real output on the synthetic two-panel dose-response + heatmap
sample (CMYK TIFF, 170×85 mm, 600 dpi, Liberation Sans):
`MISSING: []`, `SELF_CHECK: PASS`, status completed,
`all_pass=true` — measured 4015×2007 px, dpi 600, CMYK, LZW,
3.7 MB; the audit found 253.6 px of text clipping (log-axis
minor tick labels) and repaired it to 0.0 px with side-aware
layout insets; 10 sub-minimum strokes (0.4 pt error bars, 0.3 pt
grid) raised to 0.75 pt; heatmap effective dpi measured 848.
PDF (RGB, DejaVu Sans) and EPS (grayscale) exports also reach
`all_pass=true` with embedded Type42/TrueType fonts, ToUnicode /
glyphshow text-presence proof, and stroked minimum linewidth
0.75 pt; a CMYK PDF conversion passes with measured DeviceCMYK
operators. The self-test suite (40 assertions) additionally
proves detection of a wrong-size 72-dpi RGB JPEG TIFF, a Type3
PDF, a missing font, a 20×20 tiny raster (effective dpi 5.2),
a clipped edge label, a tampered preflight (verify FAIL), and
honest upscale disclosure for a low-resolution raster source.
Full record in `self-test.md`. The sample is synthetic and
evidences mechanics only.
