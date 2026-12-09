---
name: contract-gate-data-cleaning
description: "Clean research data through a schema contract and three quality gates with a reversible transform lineage: G0 schema gate repairs encoding/storage faults and removes non-data rows to quarantine, G1 value gate validates every field against a mined type/unit/range contract (exact-token missing-mechanism classification, range-aware sentinel confirmation, longest-unit-first conversion, compound splitting, provenance-safe date handling), G2 consistency gate adjudicates duplicates and outliers and enforces row conservation. Every transform records before/after/inverse so the cleaning can be undone cell by cell; every row and cell ends with a closed disposition (PASS / REPAIRED / FLAGGED_RETAINED / CENSORED_RETAINED / QUARANTINED). One command runs the whole case, writes a contract-complete result.json, and a verify gate recomputes conservation, lineage continuity and report numbers from the delivered files. Use for CSV/TSV research-table cleaning, aggregate-table transcription repair, unit/encoding repair, duplicate handling and data-quality reporting."
---

# Contract-Gate Data Cleaning — 科研数据清洗与处理

## Main path — one command

The platform installs this skill at `/skills/weekly-skill`. Use that
absolute path in every command; never a shell variable.

```
python3 /skills/weekly-skill/scripts/gate_clean.py run-case --input-dir /input --outdir /app/output --workdir /app/work
```

This discovers `/input/case.json`, `task.md`, data tables, the data
dictionary and any cleaning workorder; mines a **schema contract**
(per-field/per-metric type, target unit, conversion factors, valid
ranges, compound kinds, allowed categories, dedupe key — each with a
`{file, line, quote}` citation); runs gates G0→G1→G2; writes all
artifacts under `/app/output` including `result.json` with `case_id`
and **every** `output_contract` field; then runs the verify gate and
prints any `MISSING` line. Read `/app/output/review_checklist.md`.

If `MISSING` lines appear, edit **only** the one flat file
`/app/work/agent_overrides.json` (keys: `range.<field>`,
`factor.<a>-><b>`, `target_unit.<field>`, `compound.<field>`,
`allowed.<field>`, `key`, `nd_means_censored`) with values taken from
the dictionary, then re-run:

```
python3 /skills/weekly-skill/scripts/gate_clean.py build --input-dir /input --outdir /app/output --workdir /app/work
```

`status: complete` requires verify PASS, no unfilled contract fields
and no unresolved blocking items. Otherwise deliver the honest
`partial` — never edit `verify.json` or report numbers by hand.

## Method: contract first, gates second, lineage always

1. **Schema contract (before touching data).** Rules are mined from
   the dictionary/workorder text, never invented: a factor, range or
   key without a citation does not exist. Unmined parameters surface
   as named `MISSING` items for the flat overrides file.
2. **G0 — schema gate.** Reversible mojibake repair (accepted only on
   a clean decode with all markers gone), storage character repair
   (full-width digits, U+2212 minus, NBSP), header normalisation,
   non-data rows (blank / repeated header / footnote) to quarantine.
3. **G1 — value gate.** Per-field contract validation:
   - Missing values classified by **exact token**, never substring:
     `NA-01` is a valid batch ID, not an NA token; `Non-treatment`
     is not `Treatment`. Mechanisms: `blank`, `na_token`,
     `not_measured` （未检测）, `below_limit` （未检出 / `<0.5` /
     `≤LOD` — censored, not zero, not ordinary missing), `sentinel`,
     `non_numeric`. A measured `0` stays 0.
   - Sentinel confirmation is range-aware: a sentinel-looking token
     inside its declared valid range is retained as a measurement
     (`sentinel_candidate_retained`); declared negative sentinels
     become missing. Nothing is imputed, ever.
   - Units canonicalised then converted with declared factors,
     matching **longest unit first** (`mg/L` before `g/L`) across
     embedded, sibling-column and whole-column storage. Unknown
     units keep their number, get `unknown_unit`, and are excluded
     from statistics — a factor is never guessed.
   - Compound cells split by declared kind (`mean ± SD/SE`,
     `count (pct%)`, `median (Q1-Q3)`); an undeclared `±` splits
     into value + `_dispersion` flagged
     `compound_kind_unconfirmed` — never destroyed to missing.
     Footnote markers are stripped with the marker preserved in the
     lineage. Range cells are retained verbatim + `range_value`.
   - Dates convert to ISO only via declared formats, keeping
     time-of-day. Two-digit years are flagged
     `year_provenance_ambiguous` and Excel serials
     `excel_serial_undeclared` — provenance is never guessed.
   - Numeric storage formats (decimal comma vs thousands separator,
     scientific notation, underscores) are normalised with the quirk
     named; the value never changes.
   - Categories map only through declared allowed sets / maps
     (exact-token); anything else is retained + `unknown_category`.
4. **G2 — consistency gate.**
   - Duplicates on the declared key (normalised: trim/case-fold):
     exact duplicates and cleaned-equal near-duplicates (precision
     tolerance = half a unit of the coarsest recorded decimal) go
     to quarantine with the survivor named; same-key/different-value
     conflicts keep **all** rows flagged `key_conflict`. Aggregate
     total rows are kept, flagged, and excluded from dedupe/stats.
   - Outliers adjudicated on correctly-scaled values only: declared
     range test dominates; IQR (1.5×), z (|z|>3) and MAD-z (>3.5)
     vote with an n≥8 guard and degenerate abstention.
     `invalid_out_of_range` / `outlier_consensus` /
     `outlier_single_method` are flagged and **retained** with all
     test scores in the lineage; deletion needs a quoted contract
     criterion.
   - Conservation: `rows_in == rows_kept + rows_quarantined`.
5. **Reversible lineage.** Every transform records
   `{row_id, column, before, after, transform, inverse, reason,
   contract_ref}` in `lineage.json`, so any cell can be restored to
   its raw value by replaying inverses. Quarantine rows carry a
   closed-set `reason_code` (`dup_exact`, `dup_near`,
   `missing_key_field`, `non_data_row`, `unparseable_row`,
   `gate_rejected_by_contract`) plus the survivor row where relevant.
6. **Closed dispositions, no pending bucket.** Every cell ends as
   `PASS`, `REPAIRED`, `FLAGGED_RETAINED`, `CENSORED_RETAINED` or
   `QUARANTINED` with a reason. Uncertainty is expressed as a flag +
   manual-review entry, never as an undecided state.

## Runtime contract

- Inputs: `/input/case.json` (`case_id` + `output_contract` define
  the required `result.json` shape), `task.md`, and the case
  materials (tables, dictionary, workorder). Read actual files;
  never assume content from labels.
- Work under `/app/work`; deliver under `/app/output`:
  `result.json` (case_id + all contract fields + honest status +
  sources + uncertainty + `unfilled_contract_fields` + `artifacts`),
  `cleaned.csv` (with `qc_flag`), `quarantine.csv`, `lineage.json`,
  `gate_report.json` (per-gate results, per-field issue list with
  missing rates, downstream chart/assumption notes),
  `schema_contract.json` (the contract actually used, with
  citations), `manual_review.json` (every retained judgement item
  with decision options), `cleaning_report.md` (rendered from the
  verified numbers), `review_checklist.md`, `verify.json`.
- Long-format aggregate tables (metric/value/unit columns) are
  auto-detected; rules then resolve per metric and adjudication runs
  per metric group. An unknown metric is flagged, never lent another
  metric's range or factor. Tables are never merged.
- **Never impute missing/invalid source values; never infer
  population statistics.** Distribution tests flag only. Descriptive
  summaries describe the delivered table only.
- A provisional contract-complete `result.json` is written before
  cleaning starts, so a mid-run failure still yields an honest
  `partial` naming the failure point. The raw input is never
  modified.
- Verify gate recomputes from delivered files: contract fields,
  conservation, quarantine codes, lineage reversibility and chain
  continuity, report numbers, artifact existence, honest status.

## Failure handling

- Empty/header-only table → profile + report stating zero data
  rows, `partial`.
- All-missing column → kept, 100% missing by mechanism,
  `analysis_ready: false`.
- Undecodable file → encodings tried recorded (UTF-8-SIG, GB18030),
  other files continue, `partial`.
- Unverifiable mojibake → retained + `encoding_suspect`.
- Unknown unit/metric, ambiguous date, key conflict → retained +
  flagged + manual-review entry with options.
- No dictionary evidence mined → profile-based contract, status
  capped at `partial` with the limitation stated.
- Verify failure → fix the contract/overrides and re-run `build`;
  never hand-edit outputs.

## Bundled resources

- `scripts/gate_clean.py` — stdlib-only pipeline (`run-case`,
  `init`, `auto`, `build`, `verify`).
- `samples/lab_experiment.csv` + `samples/dictionary.md` +
  `samples/case.json` — synthetic catalysis-experiment case
  (missing encodings incl. 未检出 vs 未检测 vs true 0, substring
  traps `NA-01` / `Non-treatment` / `mg/L` vs `g/L`, date-year
  provenance traps, mojibake + full-width encoding faults, mixed
  units, exact/near/conflict duplicates, range and distribution
  outliers). `self-test.md` records the real run.
