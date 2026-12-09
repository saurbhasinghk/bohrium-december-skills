---
name: series-style-fingerprint
description: Unify a series of scientific figures by measuring a pixel style fingerprint (exact dominant colors, canvas size, type scale, glyph geometry) from the reference style, snapping every drifted color/scale/font value to that fingerprint with CIE76 Delta-E distances, rendering all figures with locked matplotlib glyphs (PNG + SVG), and closing the loop with a pixel audit that re-measures the rendered files. Use when related figures must look like one series, when a new or replaced figure must inherit confirmed style rules, or when drafts disagree in palette, font size, or icon scale.
---

# Series Style Fingerprint — 系列图风格指纹统一

## Main path (run exactly this)

```bash
python3 /skills/weekly-skill/pipeline.py --auto --case /input/case.json --task /input/task.md --work /app/work --out /app/output
```

This writes a contract-complete partial set to `/app/output`
(result.json with case_id + every output_contract field, draft
figures, style_dna.json, asset_map.json, audit_report.json) and a
flat draft at `/app/work/agent_fill.json`. Then:

1. Read `/input/task.md` and `/input/case.json` fully. Note every
   figure, its objects, verbatim labels, node counts, arrows, and
   the reference style (palette roles, canvas, type sizes). Copy
   `case_id` verbatim — the pipeline already does.
2. Edit ONLY `/app/work/agent_fill.json`: set `series_name`,
   `palette` (role → hex), `canvas`, `fonts`, and per figure the
   `objects` list (name, kind, label verbatim, color_role; add
   `color_hex`/`scale`/`font_pt` only when a draft value must be
   measured and corrected), `arrows`, and `expected_labels` copied
   verbatim from the case inventory. If reference PNGs exist under
   `/input`, list them in `reference_pngs` so the fingerprint is
   measured from pixels.
3. Build:

```bash
python3 /skills/weekly-skill/pipeline.py --build --case /input/case.json --task /input/task.md --fill /app/work/agent_fill.json --work /app/work --out /app/output
```

4. Read the printed `MISSING:` list. Fix causes in agent_fill.json
   (never edit outputs by hand) and re-run step 3 until it prints
   `MISSING: []`. Deliver `/app/output`: one PNG + one SVG per
   figure, `style_dna.json`, `asset_map.json`, `audit_report.json`,
   `result.json`.

## Method: measure → snap → render → re-measure

Consistency is enforced by measurement, not by declaration:

- **Fingerprint (StyleDNA).** Palette roles, canvas pixels, type
  scale, glyph scale and stroke width form the fingerprint. When
  reference PNGs are supplied, dominant colors are counted exactly
  from pixels (flat fills keep their true hex) and recorded in
  `style_dna.json` under `measured_from`.
- **Snap.** Every declared object color is compared to the
  fingerprint with CIE76 Delta-E in Lab space and snapped to the
  nearest fingerprint color; declared glyph scales and label font
  sizes are normalized to the fingerprint values. Each snap is
  recorded as a `CORRECTED` conclusion with its Delta-E — drift is
  fixed and reported, never silently copied.
- **Render.** All figures render through one locked renderer:
  same canvas pixels and DPI, same rcParams, one glyph drawing
  function per object kind at locked unit size. The same object
  therefore has identical geometry and color in every figure.
- **Re-measure.** The pixel audit re-opens each rendered PNG and
  checks exact size, non-background pixel share (blank guard),
  dominant-color Delta-E to the fingerprint, and cross-figure
  sameness (same object → same color, same glyph area). A figure
  that fails stays in `MISSING` with its numbers in
  `audit_report.json`.

## Fill schema (the one flat file the agent edits)

- `palette`: role → `#rrggbb` (primary/secondary/accent/background/text/muted).
- `canvas`: `{"w": 1200, "h": 800, "dpi": 150}` — locked for all figures.
- `fonts`: `{"title": 13, "label": 9, "annotation": 7.5}` points.
- `figures[]`: `id`, `title`, `objects[]` (`name`, `kind`, `label`,
  `color_role`, optional `annotation`, `color_hex`, `scale`,
  `font_pt`), `arrows` (pairs of object names), `expected_labels`.
- Glyph kinds: `cell`, `dna`, `guide`, `cas9`, `scissors`, `flask`,
  `vial`, `reactor`, `machine`, `sequencer`, `chart`, `drop`,
  `sample`, `protein`, `box` (fallback for unknown kinds).

## Hard rules

- Preserve scientific content: labels verbatim, node counts and
  arrow structure from the case inventory; `expected_labels`
  mismatch is a FAIL conclusion, not an edit opportunity.
- One object, one fingerprint color and glyph, in every figure.
  The cross-figure audit fails the build otherwise.
- No hand-edited outputs. All fixes go through agent_fill.json
  and a rebuild, so style_dna.json stays the reusable rule set
  for future added/replaced figures.
- Every object and figure record ends in PASS, CORRECTED, or
  FAIL with a reason. There is no pending state.
- On any exception the pipeline still writes a partial set
  (result.json + contract fields + whatever rendered) and prints
  the reason under MISSING. Report that honestly.

## Outputs

Per figure `<id>.png` (exact canvas pixels) and `<id>.svg`
(editable, same render). `style_dna.json` is the reusable style
configuration; `asset_map.json` maps each object to its glyph,
color and figures; `audit_report.json` carries render records and
pixel-audit numbers; `result.json` contains `case_id` plus every
field named by the case `output_contract`.

## Limits

Diagrammatic figures are regenerated with locked glyphs;
photographic or freehand style transfer is out of scope — for
such cases deliver the fingerprint, mapping and audit of what
was rendered, and say so in result.json limitations. The pixel
audit verifies size, blankness and color distance; it does not
judge aesthetic quality.
