---
name: figure-text-bilingual-fix
description: Correct text labels in scientific figures and produce the required Chinese, English or bilingual version — replace label text exactly with the provided correct text or confirmed Chinese–English glossary, fix spelling/symbol/unit errors, and lay out labels legibly without changing any non-target graphics or relationships. Use when a figure's labels contain typos, missing symbols or nonstandard units, or when a figure must be re-typeset in another language version.
---

# Figure Text Correction & Bilingual Typesetting

## Task

Each case provides: the original figure, the target labels and where
they sit (or which object each belongs to), the exact replacement text
or a confirmed Chinese–English对照表 (glossary), font requirements,
and the required output language version （中文 / 英文 / 中英双语）.
Inputs are in `/input/case.json` and `task.md` / materials.

Your job: use the image-generation/editing tool available in the
environment to produce the figure with corrected labels, plus a label
check record and a `result.json` satisfying the case output contract.
Deliver actually generated files — never a description of what the
figure "would" look like.

## Non-negotiable rules

1. **Use the provided text verbatim.** Replacement text and glossary
   entries given in the input are authoritative. Do not re-translate,
   shorten, or "improve" them. Do not decide scientific term
   translations yourself; if a needed term is missing from the
   glossary, keep the original wording and flag it in the check
   record instead of guessing.
2. **Respect the required language version strictly.**
   - 中文版： all target labels in Chinese (numbers, units, symbols
     and proper nouns/instrument names stay as-is).
   - 英文版： all target labels in English — even if the task prompt
     is written in Chinese, do NOT convert an English-required figure
     to Chinese.
   - 双语版： every target label carries both languages (see layout
     rules). Generate only the required version(s); do not produce
     extra unrequested language versions.
3. **Change only target text.** Data curves, bars, points, axes,
   gridlines, colors, panel structure, arrows and indicator
   relationships must remain identical. If the editing tool alters
   non-target graphics, regenerate with a stricter instruction
   (e.g. mask/edit only the label regions) until only text differs.
4. **Numbers and symbols are sacred.** Tick values, data labels,
   error bars and annotations keep their exact numeric values.
   Scientific symbols must render correctly: µ, °, ×10⁻³-style
   superscripts, Greek letters (α, β, λ), subscripts (e.g. H₂O,
   CO₂). Fix missing/wrong symbols per the input; never drop a
   symbol to save space.
5. **Never delete a scientific qualifier to shorten a label.** If a
   bilingual label is long, wrap it or expand margins — do not cut
   words like "（室温）", "in vitro", or unit qualifiers.

## Procedure

1. **Inventory.** List every target label: current text, location /
   attached object, required replacement text (or glossary pair),
   required language version. Note font requirements from the input.
2. **Plan layout per label.**
   - Short labels （图例/legend entries, panel tags): single line;
     bilingual format "中文 English" or "English 中文" following the
     glossary order convention in the input; keep original order and
     colors of legend entries.
   - Axis titles: bilingual on one line if it fits ("温度
     Temperature (°C)" — unit once, at the end), otherwise two lines
     (primary language line 1, second language line 2, unit on line
     1). Keep the title centered on its axis.
   - Figure title: one line per language, second line slightly
     smaller; keep original position.
   - Long labels: wrap at phrase boundaries (never mid-term, never
     between a number and its unit); increase line spacing rather
     than shrinking font below readability (≥7 pt equivalent at
     final size).
   - Placement: keep each label at its original anchor; if the new
     text is wider, expand canvas/margins or shift the label along
     its axis — never overlap data, other labels, or panel borders.
3. **Generate.** Call the image tool with an explicit instruction
   listing each label's exact final text and position, and stating
   that all non-text elements must stay pixel-identical. Prefer
   localized text editing over full regeneration when the tool
   supports it.
4. **Verify label by label.** Compare the output against the
   inventory: every target label present, text character-exact
   (including symbols/units), language version correct, no overlap,
   no clipping, non-target graphics unchanged. If any label is
   wrong, garbled or missing, regenerate that figure (budget: 64
   requests / 900 s per run — verify early, iterate on failures
   only).
5. **If reliable editing is impossible** for a label (tool keeps
   corrupting it), deliver the best achievable figure and state the
   limitation honestly in the check record — never fake completion.

## Deliverables (per case output contract)

- The corrected figure image file(s) in `/app/output/`, in the
  required language version only.
- A label check record （标签核对结果）: for each target label —
  original text → final text, language version applied, position,
  and verification result (exact / corrected / limitation note).
- `/app/output/result.json` containing `case_id` and every field the
  case's `output_contract` requires (read it from the case input;
  include the check record and output file list in the fields it
  specifies).
- Honest status: if any label could not be reliably fixed, say so
  in the record and in `result.json` status/uncertainty fields.

## Layout quality checklist

- No two labels overlap; no label covers data or arrows.
- Consistent font family across labels (CJK sans for Chinese,
  matching Latin sans for English); consistent sizes per role
  (titles > axis titles > tick/legend text).
- Units formatted uniformly: space before parenthesized unit,
  e.g. "Wavelength (nm)", "浓度 Concentration (mg/L)".
- Panel labels (a)/(b)/(c) unchanged and unobstructed.
- Margins expanded rather than text shrunk when bilingual labels
  grow; figure edges never clip text.
