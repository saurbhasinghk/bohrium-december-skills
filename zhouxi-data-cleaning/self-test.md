# Self-test — contract-gate-data-cleaning (zhouxi #35)

Synthetic catalysis-experiment case (not a formal case; formal cases
are supplied by the platform). All numbers below are real output from
running the skill in a clean directory laid out like the platform
(skill copied to `skills/weekly-skill`, inputs under `input/`).

## How this work differs from the sibling package (data-cleaning)

1. **Core method / angle**: schema contract + three quality gates
   (G0 schema / G1 value / G2 consistency) + reversible transform
   lineage. The sibling package is organised around dictionary
   mining + three-tier dedupe + adjudication matrices + a naive
   baseline comparison; this package has no baseline/sensitivity
   artifacts and instead makes every transform invertible
   (`before`/`after`/`inverse`) and every cell end in a closed
   disposition with no pending bucket.
2. **Code structure**: single `scripts/gate_clean.py` with modes
   `run-case|init|auto|build|verify`, contract mining into
   `schema_contract.json`, one flat agent edit file
   (`agent_overrides.json`), gate report `gate_report.json`, and a
   10-check verify gate (incl. lineage chain continuity). Different
   module layout, function set and artifact names from the sibling's
   `clean_data.py` pipeline.
3. **Example data**: catalysis lab-experiment table
   (`samples/lab_experiment.csv`, run/batch/group/temperature/
   conversion/concentration) instead of the sibling's glucose and
   published-aggregate clinical samples.

## Commands run (real)

```
python3 /tmp/z35/skills/weekly-skill/scripts/gate_clean.py run-case --input-dir /tmp/z35/input --outdir /tmp/z35/output --workdir /tmp/z35/work
→ INIT/AUTO status=complete rows_in=23 kept=19 quarantined=4 lineage=55
→ VERIFY PASS 10/10
→ RUN-CASE status=complete verify=PASS

python3 .../gate_clean.py build --input-dir /tmp/z35/input --outdir /tmp/z35/output --workdir /tmp/z35/work
→ BUILD status=complete, VERIFY PASS 10/10; rerun byte-identical
  (md5sum -c OK for cleaned.csv and lineage.json)

empty-input failure test (case.json only, no table):
→ FAILURE: no data table found under input dir; partial result.json
  written with status=partial and the failure named (exit 1)
```

## Ground-truth traps and real outcomes

- **Negation / missing encodings**: `未检测` (R-008 conversion) →
  missing `not_measured`; `未检出` (R-009 product) → censored
  `below_detection_limit<LOD`; true `0` (R-009 conversion) retained
  as 0; `<0.5` → censored with limit; `-999` → sentinel missing;
  `pending` in numeric `residual` → missing + `non_numeric`, original
  preserved in lineage. No cell imputed.
- **Substring traps**: batch `NA-01`/`NA-02` retained as valid IDs
  (exact-token missing check, not substring); group `Non-treatment`
  accepted as its own allowed category, not collapsed into
  `Treatment`; `Treatmnt` → retained + `unknown_category`; unit
  `mg/L` matched before `g/L` (0.0128 g/L → 12.8 mg/L ×1000).
- **Date-year provenance**: `2026/12/2 08:30` → `2026-12-02T08:30:00`
  (time kept); `2026年12月2日` → ISO; `02/12/2026` retained +
  `unparseable_date` (day/month order not guessed); `26-12-02`
  retained + `year_provenance_ambiguous` (century not guessed).
- **Encoding damage**: mojibake `Î¼g/mL` → `μg/mL` then converted
  ×1 to mg/L (R-016); full-width `８５.０` → 85.0; decimal comma
  `12,5` → 12.5; scientific `1.25e1` → 12.5 (not split as unit).
- **Unit mixing**: embedded `12.9mg/L`, sibling-column g/L and
  μg/mL all converted to dictionary target mg/L with factors in the
  lineage; sibling unit column updated to mg/L.
- **Duplicates**: exact duplicate R-010 → quarantine `dup_exact`
  (survivor row 11); `r-012 ` vs `R-012` → `dup_near` (survivor 13);
  same key R-013 with conversion 145.0 vs 71.5 → both kept +
  `key_conflict`; footnote + repeated-header rows → `non_data_row`.
- **Outliers**: conversion 145.0 → `invalid_out_of_range` (declared
  [0,100]) retained; product 25600 / 12500 mg/L →
  `outlier_consensus` retained; compound `88.4 ± 1.2` split to
  value 88.4 + `conversion_pct_sd` 1.2 under declared mean_sd.
  Control-group 60 °C / ~18% values flag `outlier_single_method`
  against the pooled distribution — retained with scores logged
  (bimodal-by-design sample; flagged, not deleted).

Conservation: `rows_in 23 = rows_kept 19 + rows_quarantined 4`
(`non_data_row` 2, `dup_exact` 1, `dup_near` 1), equation holds.
Contract: all 14 self-test contract fields filled, `unfilled=[]`,
status `complete`, verify 10/10 PASS. Contract evidence mined with
file:line citations for key, both ranges, target unit, both factors,
compound kind, allowed categories and ND-censored declaration.

## Limits of this self-test

Small synthetic table (23 rows). Unproven here: very large tables
(in-memory), dictionary phrasings outside the mining patterns
(surface as named MISSING items for `agent_overrides.json` by
design), Excel-serial dates (flagged only), multi-table contract
synthesis (primary table fills the contract; per-table artifacts
are complete).
