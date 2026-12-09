# Self-test record — claim-source-entailment-ledger (zhouxi #32)

All runs below are real executions (Python 3, standard library only) on the
bundled fictional sample (`sample/input/`: a green-roof cooling manuscript,
13 cited claims, 2 provided sources, 4 bibliography entries). No official
case material was used. The sample is not a formal case answer.

## Differentiation from the sibling package (citation-check)

This is an independent work, not a rename. Three structural differences:

1. **Core method / angle.** The sibling package centers on mechanical
   judgment via number recomputation, quotation verbatim search and p/CI
   coherence with provisional verdicts. This package is organized as a
   **claim–source entailment ledger** in three layers the sibling does not
   have: (a) **bibliographic forensics** — DOI damage detection, *year
   impersonation* (an in-text year that exists inside the source only as a
   data/cited-within year), encoding-damage repair, title-fingerprint
   containment for same-title/disjoint-author entries; (b) **claim
   atomization** — each claim decomposes into numeric/direction/quotation/
   significance atoms carrying polarity and a modality rung
   (may<associated<causes<proves); (c) **span entailment grading** —
   token-boundary span alignment (substring containment scores zero),
   negation-scope polarity, quotation-span coverage ratio, cross-source
   misattribution search, and an A–D conclusion grade per claim. Verdict
   vocabulary differs accordingly (`entails / partially_entails /
   contradicts / misattributed / not_in_cited_source /
   source_not_provided`).
2. **Code structure.** Single-file driver `claim_source_ledger.py`
   (`auto`/`init` → flat `agent_notes.tsv` review → `build` → `verify`)
   versus the sibling's two-module `verify_citations.py` +
   `citation_audit.py` with `overrides.json`, `ledger.template.json` and
   extract/audit subcommands. The agent edits exactly one flat TSV file;
   `build` prints `MISSING:` for unfillable contract fields and enforces
   verdict gates plus an invented-DOI ban on corrections.
3. **Example data.** A fictional urban-climate manuscript (green roofs,
   street cooling, runoff) with a disjoint trap set — negation reversal,
   `insignificant`/`significant` substring trap, Park 2019 year
   impersonation, space-split DOI, mojibake author name, runoff claim
   cited to the wrong source — versus the sibling's sleep/screen-time
   manuscript (count-as-percent, 42→60 min, dangling [7], tampered
   quotation). No sentences, sources, authors or numbers are shared.

## Run 1 — clean-directory platform-layout run (real output)

Driver copied to a fresh `skills/weekly-skill/`, sample input to `input/`,
run from `/` with absolute paths, exactly as SKILL.md prescribes:

```
$ python3 /tmp/z32clean/skills/weekly-skill/claim_source_ledger.py auto --input-dir /tmp/z32clean/input --out-dir /tmp/z32clean/app/output --work-dir /tmp/z32clean/app/work
AUTO: claims=13 verdicts={'entails': 5, 'contradicts': 4, 'partially_entails': 2, 'source_not_provided': 1, 'misattributed': 1} biblio_findings=7 status=partial
MISSING: journal_submission_id
Artifacts written to /tmp/z32clean/app/output; review /tmp/z32clean/app/work/review_checklist.md, edit /tmp/z32clean/app/work/agent_notes.tsv only.
$ python3 ... build --case /tmp/z32clean/input/case.json --out-dir /tmp/z32clean/app/output --work-dir /tmp/z32clean/app/work
MISSING: journal_submission_id
SELF_CHECK: PASS status=partial claims=13 verdicts={'entails': 5, 'contradicts': 4, 'partially_entails': 2, 'source_not_provided': 1, 'misattributed': 1} unfilled=['journal_submission_id']
$ python3 ... verify --out-dir /tmp/z32clean/app/output --case /tmp/z32clean/input/case.json
VERIFY: PASS claims=13 status=partial contract_fields=12
```

Artifacts: `result.json`, `ledger.json`, `verification_report.md`,
`findings.md`, `corrections.md`. All 12 sample `output_contract` fields are
present in `result.json`; `journal_submission_id` is deliberately
unfillable and stays `null`, forcing honest `partial`. Coverage resolves
all six classes (`citation_support`, `factual_verification`,
`method_design`, `statistical_reporting`, `argument_chain`,
`academic_norms`) as `checked` with scopes recorded.

## Run 2 — planted-trap truth set (real verdicts)

| Trap | Planted defect | Outcome |
|---|---|---|
| Correct claim | 3.2 °C street cooling [1] | C001 `entails` grade A |
| Year impersonation | (Park, 2019); 2019 is the data-collection year inside Park & Kim 2022 | B04 `year_impersonation` major — "2019 appears inside the source as a data/cited-within year, but the source was published 2022" |
| Correct claim | 8.5 °C rooftop cooling [1] | C003 `entails` grade A |
| Substring trap | "significant" comfort benefit [2]; source: "insignificant (p = 0.31)" | C004 `contradicts` — significance_reversed; token-boundary matching never lets `insignificant` support `significant` |
| Modality excess | "caused city-wide … in every district" [2]; source reports association only | C005 `partially_entails` major, modality rung 3 vs 0 |
| Negation / polarity reversal | "did reduce runoff volume" [2]; source: "did not reduce runoff volume during the largest summer storms" | C006 `contradicts` critical — polarity_reversed |
| Correct claim | soil moisture +24% [1] | C007 `entails` grade A |
| Fabricated quotation | "green roofs cut peak runoff by half in all climates" [2] | C008 `contradicts` critical — quotation_span_coverage=0.50 |
| Dangling citation | 61% survey statistic [9] | C009 `source_not_provided` + B03 `dangling_marker` critical |
| Numeric mismatch | night-time cooling 5.0 °C [1]; source: 0.4 °C | C010 `contradicts` critical — numeric_mismatch recomputed |
| Misattribution （张冠李戴） | peak-runoff claim cited to [1]; span lives in [2] (score 0.80 vs 0.20) | C011 `misattributed` major, correction re-points to SRC-02 |
| Modality excess | "prove … every city worldwide" [2] | C013 `partially_entails` major, rung 4 vs 0 |
| Broken DOI | [2] `10.1002/hydl 2021.88` split by a space | B01 `doi_damaged` major |
| Encoding damage | [2] author "GarcÃ­a" mojibake | B02 `encoding_damage` minor; matching used repaired text |
| Duplicate reference | [1] = [3] verbatim | B05 `duplicate_reference` (containment 1.00) |
| Misattributed authorship | [4] Chen carries [1]'s exact title | B06/B07 `title_author_mismatch` major (containment 0.88, disjoint authors) |

Every one of the 13 claims carries a verdict (no pending bucket);
conclusion grades A3/B2/C2/D6.

## Run 3 — assertion suite, override path, fallback (real output)

```
$ python3 sample/selftest.py
SELFTEST: PASS (traps, forensics, override, determinism, fallback)
```

The suite asserts: all trap verdicts above; all six forensic finding
types present; `result.json` carries `case_id` and all 12 contract fields;
`build` prints `MISSING: journal_submission_id`; the flat-file override
path (agent downgrades C005 `partially_entails` → `contradicts` in
`agent_notes.tsv` only) records `verdict_basis: agent_override` plus a
`change_records` entry and verify still PASSes; two `auto` runs produce
byte-identical ledgers; and the failure fallback (empty input directory)
still writes the full artifact set with `status=partial` and named
uncertainties instead of crashing or claiming completion.

Defects caught and fixed during testing (real): citation markers `[1]`
were initially read as the number 1 by numeric extraction (fixed by
stripping markers before recomputation); substring modality matching let
"improve" trigger the `prove` rung (fixed by token-boundary matching —
the same trap class the package exists to catch); source surname hints
picked up the `SRC-01` heading token, hiding the year impersonation
(fixed by resolving surnames through the bibliography); title fingerprints
were diluted by journal tokens, hiding the same-title/disjoint-author
pair (fixed with containment scoring); an empty input initially reported
`completed` (fixed: extraction failure forces `partial`).

## Rework re-verification (trace format + cache cleanup, real run)

Acceptance rework, method and conclusions unchanged: the package
trace was rewritten to the shared `type/title/body/duration_s`
structure (types: thought/tool_call/artifact) and now lives in
both the source package and the submission package with identical
content; `__pycache__/claim_source_ledger.cpython-312.pyc` was
deleted from the source package and the submission package was
confirmed free of `__pycache__`/`.pyc` files. Clean-directory
re-run in a fresh platform layout (`/tmp/z32clean2/`, driver at
`skills/weekly-skill/`, sample input at `input/`, run from `/`):

```
$ python3 /tmp/z32clean2/skills/weekly-skill/claim_source_ledger.py auto --input-dir /tmp/z32clean2/input --out-dir /tmp/z32clean2/app/output --work-dir /tmp/z32clean2/app/work
AUTO: claims=13 verdicts={'entails': 5, 'contradicts': 4, 'partially_entails': 2, 'source_not_provided': 1, 'misattributed': 1} biblio_findings=7 status=partial
MISSING: journal_submission_id
$ python3 ... build --case /tmp/z32clean2/input/case.json --out-dir /tmp/z32clean2/app/output --work-dir /tmp/z32clean2/app/work
SELF_CHECK: PASS status=partial claims=13 unfilled=['journal_submission_id']
$ python3 ... verify --out-dir /tmp/z32clean2/app/output --case /tmp/z32clean2/input/case.json
VERIFY: PASS claims=13 status=partial contract_fields=12
$ python3 sample/selftest.py
SELFTEST: PASS (traps, forensics, override, determinism, fallback)
```

All four exit codes 0; artifacts `result.json`, `ledger.json`,
`verification_report.md`, `findings.md`, `corrections.md`
regenerated; all 12 contract fields present, verdict counts and
7 forensic findings identical to Run 1/Run 2 above. Trace JSON
was validated line by line (every line parses and carries
`type`/`title`/`body`/`duration_s`). Package file counts after
sync: source 11 files, submission package 11 files (limit 50),
no binary or cache files.

## Known limits

- Span alignment is lexical (token-boundary overlap), not semantic proof:
  a heavily paraphrased supporting passage can land in
  `not_in_cited_source`; the recorded `searched_scope` and best span make
  the miss visible, and the agent review step exists to override with the
  verbatim span.
- Polarity/modality lexicons cover common English and Chinese scientific
  phrasings; unusual constructions can misgrade and are correctable via
  the flat file with the span recorded.
- Bibliographic forensics is heuristic (fingerprint containment ≥ 0.75,
  DOI syntax, year presence); reworded duplicate titles can evade it.
- The sample is short fictional English text; scanned PDFs and
  table-dense manuscripts were not exercised end-to-end (the zlib PDF
  fallback degrades affected claims to `source_not_provided` rather than
  guessing). Platform case performance is for the evaluator to measure.
