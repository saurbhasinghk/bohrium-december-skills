---
name: literature-document-parsing-ledger
description: Parse a research PDF or extracted document text into faithful, auditable structure via a line ledger with per-line encoding audit and a round-trip completeness proof. Reading order is reconstructed by recursive XY-cut partitioning with a recorded cut log; tables are rebuilt as cell grids with inferred spans, multi-level headers, units, cross-page stitching and negation-aware significance flags; formulas are tokenized with Greek-letter names and sub/superscript roles; references are parsed with year-provenance and in-text citation year cross-checks. Every source line receives a concluded verdict (body/heading/caption/table_row/formula/footnote/reference/stripped/damaged) -- nothing is silently dropped and damaged text is kept verbatim with repair candidates. Use when a paper must become machine-usable structure whose completeness can be proved line by line and whose every element anchors back to page and lines.
---

# Literature Document Parsing (Ledger Edition) — 文献文档解析

## Main path (run exactly this)

The skill is installed at `/skills/weekly-skill`. Input is
`/input/case.json` + `/input/task.md` plus the document material in
`/input/` (the actual PDF, or extracted text / layout JSON as provided).
Output goes to `/app/output/result.json`.

Step 1 — parse and write a contract-complete provisional deliverable set:

```
python3 /skills/weekly-skill/parse_main.py --auto
```

This writes `/app/output/result.json` (case_id + every `output_contract`
field from `/input/case.json` + status/evidence/uncertainties),
`/app/output/ledger.json` (full parse with the line ledger), and
`/app/output/document.md` (reading-order rendering with anchors). It
prints a `MISSING:` line naming every contract field it could not fill
from the source, and creates the single flat review file
`/app/work/review_flat.json`.

Step 2 — inspect, then edit ONLY `/app/work/review_flat.json` if needed:
`line_verdict_overrides` (ledger line id -> corrected verdict),
`repair_decisions` (damaged line id -> `accept`/`reject` for the
proposed mojibake repair), `cell_text_overrides`
(`T<n>:r<row>c<col>` -> corrected cell text), `contract_overrides`
(contract field -> final value). Read `/app/output/document.md` and the
damage list in `/app/output/ledger.json` before deciding. Do not edit
`result.json` by hand.

Step 3 — rebuild, self-check, and finalize:

```
python3 /skills/weekly-skill/parse_main.py --build
```

`--build` re-parses, applies the flat file with an audit trail in
`change_records`, verifies contract completeness, case_id, concluded
verdicts and the round-trip proof, and prints `MISSING:` plus
`VERIFY PASS`/`VERIFY FAIL`. If nothing needs correction, steps 1+3
still both run; `--run` does both in one invocation. Done when
`VERIFY PASS` prints and every `MISSING` field is either filled or
honestly null with its reason recorded.

## Contract

1. **No silent loss.** Every non-empty source line enters the ledger
   and leaves with exactly one concluded verdict. The round-trip proof
   compares source line ids against accounted line ids; any missing or
   extra id fails verification loudly. Stripped headers/footers/page
   numbers are logged with page, kind and reason.
2. **Encoding damage is audited, never dropped.** Each line is checked
   for replacement characters, control characters, C1 controls,
   mojibake patterns (UTF-8 mis-decoded as latin1/cp1252/GBK) and
   symbol soup. A damaged line keeps its verbatim text, is concluded
   `damaged`, and carries repair candidates with method and confidence.
   Repairs apply only when the agent accepts them in the flat file.
   A file that is not strict UTF-8 is decoded with replacement and the
   affected lines are flagged -- the failure is stated, not hidden.
3. **Reading order by XY-cut, with evidence.** Layout input is ordered
   by recursive XY-cut partitioning: the widest whitespace valley on
   the x projection splits columns, the widest y valley splits bands,
   and gutter-crossing lines (titles, abstracts) act as separators.
   Every cut is recorded in `validation.cut_log`. Text input has no
   coordinates; order is taken as file order and the validation block
   says so.
4. **Tables are grids, not prose.** Caption-anchored row blocks become
   cell grids: column count from the widest row, colspan inferred for
   short rows with an over-wide cell (rule stated in code and marked
   `span_inferred`), missing trailing cells emitted as concluded
   `empty_in_source_row` (text never invented), multi-level headers
   from leading non-numeric rows, units from header parentheses.
   `表N（续）`/`Table N (continued)` stitches onto table N with a
   column-signature verdict. Table footnotes yield clause-level
   significance flags with negation checked first, so `不显著` is
   never read as `显著`.
5. **Formulas keep their symbols.** Numbered formulas are tokenized:
   Greek letters carry names (α -> alpha), unicode and `_`/`^` scripts
   become subscript/superscript tokens, operators and numbers keep
   roles, and a LaTeX-like reconstruction plus symbol inventory is
   emitted next to the verbatim line. In-text `式（n）`/`Eq. (n)`
   references link back to the formula.
6. **Captions vs mentions.** Captions must start the line and (for
   tables) be followed by a row block or carry title text; mid-sentence
   `见表1`/`如图1` are in-text references. Substring traps are handled:
   `试图1次` is not a figure reference, and a body sentence containing
   `参考文献` is not a heading (headings are whole-line matches).
7. **References carry provenance.** Each entry keeps its verbatim raw
   string plus authors/year/title/DOI where extractable and a
   `parse_status` (`full`/`partial`/`raw_only`). The year must appear
   verbatim in the raw entry (`year_provenance`); in-text citations are
   cross-checked and a citation year that disagrees with the entry
   year is concluded `year_mismatch_flagged`, never silently aligned.
8. **Anchors everywhere.** Sections, paragraphs, tables, figures,
   formulas, footnotes and references carry `{page, line_start,
   line_end}` (paragraphs also carry their XY-cut block). Anchor
   coverage is computed and reported.
9. **Honest partials.** Missing pages, empty (scanned) pages and
   damaged lines are reported in `damage[]` with anchors. Any pipeline
   failure still writes a partial `result.json` with status
   `unable-to-judge`, the reason, and every contract field null with
   its reason -- plus a loud `PARTIAL:` line on stdout. Unreadable
   material is never reconstructed by guessing; scanned pages state
   that OCR is required.

## Output

- `/app/output/result.json` — `case_id`, every `output_contract` field
  (filled from the parse; unfillable fields are `null` with the reason
  in `missing_reasons` and `uncertainties`), `status`
  (success/partial/unable-to-judge), `evidence` (anchors), `sources`,
  `change_records`, and the full `parse` payload.
- `/app/output/ledger.json` — source info, metadata, sections, table
  grids, figures, formulas, references, footnotes, stripped log,
  damage list, validation (required fields, anchor coverage, reference
  parse rate, round-trip proof, cut log), reading-order full text, and
  the complete line ledger.
- `/app/output/document.md` — human-readable rendering with anchor
  comments, tables as Markdown, formulas with LaTeX-like forms, and a
  damage section.

Contract fields are mapped by name (English and Chinese aliases:
title/标题， authors/作者， abstract/摘要， sections/章节， tables/表格，
figures/图， formulas/公式， references/参考文献， evidence/证据， ...).
A field with no mapping or no source content stays `null` with its
reason; the agent may fill it only through `contract_overrides` in the
flat file, which is audited.

## Method notes

- **Ingest.** PDF: bundled stdlib extractor (FlateDecode streams,
  Tj/TJ operators, Tm/Td positioning, ToUnicode CMap decoding for CID
  fonts; PDF y-axis converted to top origin). Encrypted PDFs and
  image-only PDFs fail loudly into the partial path. Layout JSON:
  `{pages:[{page,width,height,lines:[{x0,y0,x1,y1,size,text}]}]}`.
  Paged text: `=== PAGE n ===` markers. Material discovery is
  deterministic (case.json references first, then sorted `/input/`
  listing; PDF before layout JSON before text).
- **Classification.** Margin lines (top/bottom 8% in layout mode,
  first/last line in text mode) that repeat across pages after digit
  normalization are stripped as header/footer; margin page-number
  patterns are stripped as page numbers. Numbered headings set level
  by dot count; named headings （引言/方法/参考文献/Introduction/...)
  are level 1 whole-line matches. Paragraph assembly breaks on verdict
  changes and XY-cut block switches; hyphenated line breaks join with
  the join logged, and CJK line wraps join without a space.
- **Metadata.** Title from the largest font on page 1 (layout) or the
  first front-matter line (text); authors from a name-list line before
  affiliations (institution keywords); abstract and keywords from
  their labels.
- **Determinism.** Re-running `--build` on unchanged inputs produces
  byte-identical `result.json` (sorted keys, stable ordering).

## Failure handling

| Situation | Behaviour |
|---|---|
| No material in `/input/` | partial result, `unable-to-judge`, reason printed |
| Malformed layout JSON / unreadable file | partial result naming the parse error; `PARTIAL:` on stdout |
| Encrypted PDF | extractor raises; partial result states the blocker |
| Scanned / image-only pages | `empty_page` damage per page; OCR requirement stated; no text fabricated |
| Mojibake / garbled lines | `damaged` verdict, verbatim kept, repair proposed; applies only on agent acceptance |
| Missing page in sequence | `missing_page` damage; parse continues on present pages |
| Table caption without rows | table emitted with `caption_only_no_rows_in_source`; cells never invented |
| Contract field absent from source | `null` + reason in `missing_reasons`; listed on the `MISSING:` line |
| Round-trip proof failure | `VERIFY FAIL` with the offending line ids; fix via flat-file overrides and rebuild |

## Files and limits

`parse_main.py` (CLI, contract mapping, verification), `ledger.py`
(ingest, encoding audit, XY-cut, classification, references, proof),
`gridform.py` (table grids, significance polarity, formula tokens).
Python 3 standard library only; no install step, no configuration
files, no network. Limits, stated plainly: the PDF extractor does not
OCR and approximates line widths; table span inference in text mode is
a stated heuristic (over-wide cell in a short row) and should be
spot-checked against the anchor; formula reconstruction is token-level,
not full LaTeX; author detection is heuristic with anchors for review.
`sample/selftest.py` runs the whole pipeline in a clean directory
against planted-truth samples (see `self-test.md`).
