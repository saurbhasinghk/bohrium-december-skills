# Self-test — 文献文档解析 (zhouxi 线，ledger 版)

All samples are synthetic, built for this package. They are interface
demonstrations with planted truths, not formal-case results. Commands
were run from the package root and from clean temporary directories
laid out like the platform (skill dir / input / work / output);
outputs below are real.

## Three differences vs the sibling (line-2) package

The sibling package (`doc-parsing/`) is a general structured parser:
gutter-median column detection, margin stripping, a document-tree
output (`document.structured.json` per `templates/document-schema.json`),
scripts `parse_document.py` + `pdf_text_extract.py` + `make_sample_pdf.py`,
and an English photocatalysis sample. This zhouxi package differs in
all three required places:

1. **Core method / angle.** The organizing principle is a *line ledger
   with a completeness proof*, not a document tree: every source line
   gets a per-line encoding audit (mojibake repair candidates with
   confidence, verbatim always kept) and exactly one concluded verdict,
   and a round-trip proof reconciles source line ids against accounted
   line ids. Reading order uses recursive **XY-cut partitioning** with a
   recorded cut log (sibling: gutter-median clustering). Tables are
   rebuilt as **cell grids** with span inference, multi-level headers,
   cross-page stitching verdicts and clause-level negation-aware
   significance polarity; formulas are **tokenized** (Greek names,
   subscript/superscript roles, LaTeX-like reconstruction). References
   carry **year provenance** plus in-text citation year cross-checks.
   The PDF extractor additionally decodes ToUnicode CMaps for CID fonts.
2. **Code structure.** Three modules with a `--auto` / flat-file /
   `--build` / `--verify` CLI (`parse_main.py` contract mapping and
   verification, `ledger.py` ingest/audit/XY-cut/classification/proof,
   `gridform.py` table grids and formula tokens), contract fields mapped
   from `/input/case.json` at runtime with a printed `MISSING:` list,
   and a loud partial-result fallback on any failure. No template
   schema file, no sample-PDF generator.
3. **Sample data.** A Chinese perovskite-photovoltaics paper (pages
   1/2/4, page 3 absent) with planted traps: a UTF-8 mojibake line, a
   table with a spanning summary row and a dual-polarity footnote
   （不显著/显著）, a numbered formula with α/β, substring traps
   (`试图1次`, a body sentence containing `参考文献`), and a reference
   whose in-text citation year (2022) disagrees with the entry year
   (2023); plus a two-column layout JSON whose right-column lines are
   stored before the left-column lines. The sibling sample is an
   English titania photocatalysis paper with a generated PDF.

## Sample 1 — paged text end-to-end (clean directory)

```
$ python3 parse_main.py --run --input-dir /tmp/cleanrun/input \
    --work-dir /tmp/cleanrun/work --output-dir /tmp/cleanrun/output
AUTO mode=text pages=3 sections=9 tables=1 figures=1 formulas=1 refs=3
roundtrip_proof_holds=True damage=2 anchor_coverage=1.000
MISSING: journal_impact_factor
VERIFY PASS case_id=zhouxi-doc-parsing-sample-001 contract_fields=11
MISSING: journal_impact_factor
BUILD status=partial changes=0
```

Verified in the outputs:

- Contract: `case_id=zhouxi-doc-parsing-sample-001`; 10 of 11 contract
  fields filled from the parse; `journal_impact_factor` (absent from
  the source by design) is `null` with its reason in
  `missing_reasons`, and is named on the `MISSING:` line. Status
  `partial` because damage exists — stated, not hidden.
- Ledger: 36 source lines, 36 accounted, round-trip proof holds
  (`missing=[]`, `extra=[]`); stripped running headers L0001/L0010/
  L0028 logged; anchor coverage 1.0; every line has a concluded
  verdict (no pending bucket).
- Encoding damage: the mojibake line L0027 is concluded `damaged`
  (reasons `c1_control`, `mojibake_pattern`, `symbol_soup`), verbatim
  kept, repair candidate `钙钛矿太阳能电池效率达到百分之二十五`
  proposed at confidence 0.9 via `utf8-as-latin1`. Page 3 absence is
  `missing_page` damage. Nothing was dropped or reconstructed.
- Table 1: columns `[钝化条件, 效率 (%), 填充因子, 稳定性 (h)]`, units
  `{%: %, h: h}` read from headers; the summary row's over-wide cell
  spans 3 columns (`span_inferred`), expanded row
  `[合计（…）, '', '', 21.2]`; footnote yields two clause-level flags —
  `not_significant` （效率差异不显著） and `significant` （稳定性差异显著） —
  negation correctly not read as positive.
- Formula (1): tokens include Greek `alpha`/`beta` (and `Φ`), LaTeX-like
  reconstruction `J = \alpha · Φ · ( 1 − exp ( − \beta · d ) )`, symbol
  inventory `[Φ, α, β]`, linked from the in-text `式（1）`.
- References: [1] 2024 `consistent`; [2] 2023
  `year_mismatch_flagged` (in-text citation states 2022 — planted);
  [3] 2021 `no_in_text_citation_found`. DOI of [1] parsed as
  `10.1234/pv.2024.001`; every year carries `year_provenance`.
- Substring traps: `试图1次` in the introduction is not treated as a
  figure reference; the abstract sentence containing `参考文献` stays
  `body`, while the standalone `参考文献` line is the heading.
- Metadata: title, authors `[张伟, 李娜, 王强]`, affiliation, abstract,
  keywords `[钙钛矿, 界面钝化, 稳定性]` all extracted with anchors.

## Sample 2 — two-column layout JSON (XY-cut order)

Input `sample/layout.json` stores RIGHT-column lines before LEFT-column
lines in file order. Resulting body order (verbatim):

1. `双栏排版顺序测试标题`
2. `LEFT 第一行：钙钛矿吸收层厚度影响光吸收，α 为吸收系数。`
3. `LEFT 第二行：界面复合是主要损失来源，需要钝化处理。`
4. `RIGHT 第一行：钝化器件效率达到 23.8%，稳定性显著提高。`
5. `RIGHT 第二行：960 小时后仍保持初始效率的 92%。`

Cut log records `horizontal` then `vertical` cuts with gap ranges;
running header and page numbers stripped on both pages. A generated
FlateDecode PDF (title + two columns) was also run through the bundled
extractor: after converting PDF's bottom-origin y-axis to top origin,
order is title, LEFT, RIGHT.

## Flat-file review loop

Accepting the mojibake repair in `review_flat.json`
(`repair_decisions: {L0027: accept}`) and overriding
`journal_impact_factor` via `contract_overrides`, then `--build`:
the line text becomes the repaired Chinese sentence with verdict
`body`, both changes appear in `change_records`, `VERIFY PASS` prints,
and `MISSING: none`. Re-running `--build` produces byte-identical
`result.json` (SHA-256 equal).

## Negative tests

- Malformed layout JSON (`{not json`) → partial path: `PARTIAL: parse
  failed: JSONDecodeError…`, `result.json` written with
  `status=unable-to-judge`, correct `case_id`, every contract field
  null with reasons. No silent failure, no crash without output.
- Defects found and fixed during this self-test (all locked by
  checks): formula tokenizer crashed on CJK characters (`isalpha`
  without an ASCII match); table header rows without digits were
  misclassified as body; a two-cell summary row was missed, breaking
  both span inference and footnote collection; citation-year windows
  leaked a neighbouring citation's year (false mismatch on [1]) —
  fixed with clause-segment windows; CJK characters polluted the
  formula symbol inventory; spanned rows now expand to full column
  width.

## Full check suite

```
$ python3 sample/selftest.py
...
SELFTEST 52/52 PASS
```

52 checks cover: contract completeness and honest nulls, metadata,
round-trip proof, anchor coverage, concluded verdicts, missing-page
and mojibake damage with repair proposal, table columns/units/spans/
polarity/in-text refs, figure linking, both substring traps, formula
numbering/Greek tokens/LaTeX/in-text refs, reference DOI and year
provenance/mismatch, section hierarchy, header stripping, flat-file
repair acceptance and contract override with audit, determinism,
XY-cut order and cut log, and loud partial failure on bad input.

## Known limits exercised / not exercised

Exercised: mojibake audit and repair loop, XY-cut with separators,
table span inference and dual-polarity footnotes, formula tokenization
with Greek letters, year-provenance mismatch, substring traps,
missing-page damage, partial fallback. Not exercised: scanned-page OCR
(reported as `empty_page` by design — no OCR in stdlib), object-stream
PDFs, three-column layouts beyond recursive cuts, rowspan tables
(rowspan is emitted as 1 with grid anchors for spot-checking).
