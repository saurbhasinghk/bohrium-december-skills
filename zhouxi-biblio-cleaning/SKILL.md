---
name: verdict-ledger-biblio-cleaning
description: Clean and standardise literature-extraction records by fingerprint clustering, compositional unit algebra and a concluded verdict ledger — map cross-tool columns to canonical fields, repair encoding damage, canonicalise and syntax-validate DOIs without inventing them, catch year impersonation (sample sizes masquerading as years), unify journals and substance/indicator synonyms through explicit tables only, parse intervals/± uncertainties/censored bounds, convert units by parsing them into dimension vectors (compound units compose; mass↔amount concentration only via a known molar mass; HbA1c %↔mmol/mol via the affine IFCC relation), cluster records into papers by DOI + title-shingle + author + year fingerprints, and conclude EVERY record's verdict (KEEP / KEEP_WITH_FLAGS / MERGED into a named survivor / QUARANTINE with reason) under machine-checked conservation (input = kept + merged + quarantined), with per-cell lineage back to input row and source location. Value conflicts are concluded with a designated primary by evidence hierarchy, alternates preserved — never an undecided bucket. Use for batches of extracted literature data and extraction-result standardisation.
---

# 文献数据清洗与标准化 — Fingerprints + Unit Algebra + Verdict Ledger

## Do this first — the whole mandatory path (2 commands + 1 flat file)

The skill is installed at `/skills/weekly-skill`. Always call the script by
that absolute path; your working directory will not contain it.

**Step 1 — one command runs everything and writes a complete product set.**

```bash
python3 /skills/weekly-skill/clean_ledger.py --auto --input-dir /input --work-dir /app/work --out-dir /app/output
```

This scans `/input` (`case.json`, `task.md`, extraction records embedded in
`case.json` or in sibling CSV/TSV/JSON/JSONL files, English or Chinese
headers; organiser-provided `field_map` / `synonym_map` / `journal_map` /
`molar_mass` tables in `case.json` are adopted as authoritative vocabulary).
It maps fields, repairs text, canonicalises identity, converts values with
unit algebra, clusters papers by fingerprint, concludes a verdict for
**every** record, and writes the full product set to `/app/output/`
(`result.json` with `case_id` and every `output_contract` field,
`cleaned_records.csv`, `analysis_records.csv` — conflict primaries only,
ready to analyse, `verdict_ledger.json`, `lineage.jsonl`,
`quality_report.json`). It prints a `MISSING:` line naming flagged records
and unfilled contract fields, plus `SELF_CHECK: PASS/FAIL`. After this step
the deliverable is already complete: flagged records carry concluded
handlings, not blanks. If the records exist only inside paper PDFs/text,
extract them first into a CSV with the canonical columns below and re-run
with `--records /app/work/records_input.csv` added to the same command.

**Step 2 — review only the flagged records, by editing ONE flat file:
`/app/work/overrides_flat.json`. That is the only file you ever edit.**

Open `/app/work/review.md` (flagged records with their concluded verdicts and
reasons) and check them against the provided materials. Never edit output
JSON or the cleaned CSV. All corrections go into the one flat file:

- **Verdict override**: `{"C18": "KEEP"}` or `{"C18": "QUARANTINE"}` or
  `{"C06": "MERGED_INTO:C05"}` — use only when the materials settle it.
- **Vocabulary correction** under the reserved `"__vocab__"` key:
  `{"__vocab__": {"synonym_add": {"indicator": {"空腹血糖值": "fasting glucose"}},
  "journal_add": {"J. X": "Journal of X"}, "molar_mass_add": {"lactate": 90.08},
  "conflict_primary": {"CG1": "C04"}}}`. Supported: `synonym_add`
  (substance/indicator), `journal_add`, `molar_mass_add`, `unit_atom_add`,
  `conflict_primary`. Anything else is audited as ignored, never silently
  applied.

**Step 3 — build applies overrides and re-checks.**

```bash
python3 /skills/weekly-skill/clean_ledger.py build --input-dir /input --work-dir /app/work --out-dir /app/output
python3 /skills/weekly-skill/clean_ledger.py verify /app/output/result.json
```

Build re-runs the whole pipeline with your overrides; every applied override
is recorded in `quality_report.json` (`override_audit`) and in the lineage.
`verify` independently re-checks conservation and verdict completeness from
the written artifacts.

## Why this skill exists

Extraction batches are dirty in paper-specific ways: the same paper arrives
from two tools with `https://doi.org/10.2337/DC23-0001` and bare lowercase
DOI; HbA1c is `7.2 %` in one extraction and `55.2 mmol/mol` in another —
the same measurement across an affine unit relation; glucose is `126 mg/dL`
here and `7.0 mmol/L` there; a year cell contains `n=2020`, a sample size
impersonating a year; a title carries `Î²` where β used to be; Table 2 says
HbA1c 7.2 while the text says 7.6 for the same arm. The typical agent
failure is silent plausible repair: merge anything similar (deleting the
2000 mg arm), convert without formula or original, "fix" a broken DOI by
guessing, average the conflict away, and park everything hard in a
"pending" bucket nobody resolves.

This skill answers 规得齐 / 换得准 / 合得对 / 追得回 with three mechanisms
instead of a pending bucket: **fingerprints** decide paper identity from
multiple evidence, **unit algebra** decides convertibility from dimension
vectors (not string lookup), and a **verdict ledger** concludes every
record's fate under conservation accounting — so nothing is silently
dropped, silently kept, or left undecided.

## The method (stages S1–S6)

Each stage is a pure transform over records; every changed cell appends a
lineage entry (record, field, before, after, transform, formula, source
paper + location). Raw input is never modified; its SHA-256 is stamped
into `result.json` sources.

**S1 Field mapping.** Source columns map to canonical fields (`record_id,
source_paper, source_location, doi, title, authors, year, journal,
substance, indicator, value, unit, condition, extraction_tool,
sample_size`) through a bilingual alias table plus any organiser-provided
`field_map`. Unmapped columns are carried through as extras and listed;
two columns claiming one canonical field keep both (second carried as
extra) and the collision is reported — never silently picked.

**S2 Text repair.** HTML entities unescaped, LaTeX escapes mapped
(`\mu`→µ, `\beta`→β), UTF-8 mojibake repaired by cp1252 round-trip only
when suspicion markers strictly decrease; otherwise the text stays and is
counted. Each repair step logs its own before/after.

**S3 Identity.** DOI: resolver prefixes stripped, lowercased,
syntax-validated `^10\.\d{4,9}/\S+$`; invalid DOIs become `doi=null` with
the original preserved and flag `invalid_doi` — never repaired into a
plausible DOI. Authors normalise to `Surname I.; …` across `Wang, Wei` /
`Wei Wang` / `Wang W.` forms (original preserved; first-author surname
feeds fingerprints). Year: validated as a 4-digit year in range;
5-digit strings, `n=2020` sample-size impersonation, future years and
unparsable text become `year=null` + `year_suspect_*` flags (original
preserved). Journals unify through the explicit journal table only
(exact or punctuation/case-normalised); unmapped journals are kept and
listed. Missing tokens (`未报告`, `NR`, blank…) stay missing with the token
recorded — never filled.

**S4 Vocabulary.** Substance/indicator synonyms unify through explicit
tables only (二氧化钛→TiO2, 糖化血红蛋白→hba1c…). Unmapped variants are kept
verbatim and listed in the quality report so tables grow deliberately via
`__vocab__` overrides. Near-synonyms with different definitions must not
share an entry; the table owner decides.

**S5 Value + unit algebra.** Values parse into typed forms: scalar,
interval (`128-135`, stays an interval, bounds convert separately),
uncertainty (`27.4 ± 3.1` splits into value + uncertainty), censored
(`<0.5` → bound + direction, value empty — a detection limit is not a
measurement), missing, unparsed. Units are **parsed**, not looked up:
each atom carries a dimension vector (mass/length/time/amount/pressure/
activity/count) and a scale; `mg·m^-2·d^-1` composes without a table
entry. Conversion happens iff dimension vectors match — cross-dimension
conversion is refused by construction. Two evidence-gated bridges:
mass↔amount concentration via the analyte's molar mass (glucose 180.156:
`126 mg/dL = 6.99394 mmol/L`; unknown analyte → stays in mg/L, no guess),
and HbA1c NGSP % ↔ IFCC mmol/mol via `(x − 2.15) × 10.929` (canonical
target mmol/mol). Unknown units (`clicks/day`) leave the value untouched,
flagged `unknown_unit`. Originals (`value_original`, `unit_original`)
always sit beside converted values; formulas are in the lineage.
Converted numbers format with significant digits so `0.1 µg/L` never
collapses to `0`.

**S6 Fingerprint clustering + verdicts.** Papers cluster by union-find:
an edge needs the same valid DOI, or title-shingle Jaccard ≥ 0.85 **and**
same first-author surname **and** compatible years (suspect years are
unknown, hence compatible). Every edge records its basis. Within a
cluster, records group by (indicator, substance, **condition
fingerprint**) — condition text numerically normalised so `pH 7` ≡
`pH=7.0` but `1000 mg` ≠ `2000 mg`; different conditions are different
experiments and never merge. Then every record gets exactly one verdict:

- **MERGED** — same group and converted values equal within 0.5% relative
  tolerance (kind-aware: intervals/censored compare as their own types).
  Survivor = most complete, then best evidence rank, then lowest id;
  the merge names survivor, group key and value.
- **Conflict** — same group, different values: all records stay, a
  conflict group forms, and a **primary is concluded** by evidence
  hierarchy (table > figure > text > abstract, then completeness, then
  id). Alternates are preserved with role `alternate`;
  `analysis_records.csv` carries primaries only. The designation is
  reversible via `conflict_primary` — a conclusion, not a parking lot.
- **QUARANTINE** — narrow and concluded: value unparseable (no numeric
  content recoverable), or identity impossible (no valid DOI, title or
  source paper). Quarantined records stay in the ledger with reasons.
- **KEEP / KEEP_WITH_FLAGS** — everything else; flags list each defect
  and its concluded handling.

Conservation is checked in `SELF_CHECK` and by `verify`:
`input = keep + keep_with_flags + merged + quarantined`. Kept-separate
condition groups are reported as positive evidence of non-over-merging.
The quality report carries defect counts before/after, per-field
completeness, merges, conflicts, unmapped vocabularies, and an explicit
`not_done` list (no invented values, no cross-dimension conversion, DOI
existence not verified online).

## Failure handling

- **No records found / pipeline error** → a partial product set is still
  written (`status: partial`, error named in `quality_report.json`,
  contract fields present with honest nulls). Never fabricate rows.
- **Empty table** → zeroed counts, `SELF_CHECK` still computed.
- **Undecodable file** → UTF-8-SIG, UTF-8, then GB18030 tried; failure is
  reported, other inputs continue.
- **Unknown unit / unmapped synonym / invalid DOI / suspect year** →
  value preserved, flag concluded, listed for deliberate table growth.
- **Contract field the materials cannot determine** → `null` plus
  `unfilled_note` naming it. A null with a reason beats an invented value.

## Hard rules

- Raw input never modified; hash stamped into outputs.
- No silent fixes: every changed cell and every verdict has a lineage
  entry with transform name and source location.
- No merging across different condition fingerprints, ever.
- No invented identifiers, values or enrichments; missing stays missing.
- No cross-dimension conversion; bridges need evidence (molar mass,
  HbA1c relation), otherwise the value stays in its own dimension.
- Every record concluded; conservation machine-checked before delivery.
- Deterministic: identical input + overrides → byte-identical outputs.

## Bundled resources

- `clean_ledger.py` — pipeline + CLI (`--auto`/`init`/`build`/`verify`).
- `unit_algebra.py` — compositional unit parser/converter (dimension
  vectors, molar-mass + HbA1c bridges, canonical target composition).
- `fingerprint.py` — DOI canonicalisation, title shingles, author
  normalisation, condition fingerprints, union-find paper clustering.
- `sample/` — planted-truth clinical sample (20 records: cross-unit
  duplicates, dose-arm separation, Table-vs-text conflict, broken DOI,
  year impersonation ×2, mojibake, interval, kPa→mmHg, censored bound,
  ± uncertainty, unknown unit, missing tokens, DOI-less re-extraction,
  unparseable value) with `case.json` and `selftest.py` (47 checks).
- `self-test.md` — real run outputs, conservation numbers, and the three
  deliberate differences from the sibling biblio-cleaning package.
