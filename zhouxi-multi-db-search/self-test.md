# Self-test — zhouxi multi-database federation (identity-graph)

Sample data is self-constructed (not a formal case): 14 records in four
payload shapes — Crossref JSON (`message.items`), OpenAlex JSON
(`results` + authorships + inverted-index abstracts), arXiv JSONL, and a
WoS-style RIS export — over perovskite solar-cell stability, with
planted traps: a DOI case/prefix duplicate, a preprint/published
version pair, a same-title different-author distinct work, a retracted
record, lead vs lead-free exclusion polarity, a negated facet
("without perovskite"), an `instability` substring trap, a UTF-8
mojibake title (expressed as mojibake text, not illegal bytes), an
online-first vs issue-year conflict (2012 vs 2013), an out-of-window
year, and an off-topic LED paper.

## Three differences from the sibling (line-B) package

The sibling package (`multi-db-search/`, scored 74.0) decomposes the
question into concept blocks, translates one master strategy into four
syntax families with stated losses, normalizes via per-source field
maps, deduplicates by an ordered rule ladder (DOI → PMID → title+author
→ Jaccard), merges field-by-field by longest/modal value, and reports
unique contributions and saturation while explicitly refusing to screen
(the merged set stays a candidate set). This package differs in all
three required dimensions:

1. **Core method / angle.** Identity resolution is a graph problem:
   weighted identity edges (DOI 1.0, PMID 0.98, arXiv 0.97,
   title-fingerprint+author 0.9) with author/year vetoes, clusters as
   connected components. Field merging is authority-weighted election
   (per-field source authority: registry > index > aggregator >
   preprint, inverted for PMID/arXiv id) with concluded values and
   listed dissent — not longest/modal wins. Coverage adds
   capture-recapture estimation (Chapman pairwise + Chao lower bound)
   so "what was probably missed" is a number with stated assumptions,
   not only unique-contribution counts. And where the sibling stops at
   an unscreened candidate set, this package adds the screening layer
   the task asks for: polarity-aware facet evidence → concluded
   relevant/not_relevant verdicts + ranking, layered on the federation
   record without deleting anything. Query planning is capability-
   checked pushdown vs post-filter per source rather than syntax
   translation with a loss table.
2. **Code structure.** Three modules with separate responsibilities —
   `fedgraph.py` (ingest sniffers incl. RIS/BibTeX/CSV, normalization,
   identity graph), `elect.py` (field election, capture-recapture,
   screening), `fedsearch.py` (CLI `--auto`/`build`/`verify`, plan
   drafting, contract filling, one-flat-file adjudication) — versus the
   sibling's single `multi_db_search.py` with `translate`/`merge`
   subcommands. The agent-facing contract also differs: `--auto` writes
   a complete provisional product set first, the agent edits exactly one
   flat file (`adjudicate_flat.json`, including a `__plan__` standards
   override), and `build` re-drafts the read-only plan and audits every
   change.
3. **Example data.** Perovskite solar-cell stability (materials
   science) with Crossref/OpenAlex/arXiv/RIS payloads and
   materials-specific traps (lead vs lead-free polarity, instability
   substring trap, version pair via arXiv DOI, mojibake RIS record),
   versus the sibling's type-2-diabetes PICO example with
   PubMed/Scopus/Europe PMC JSON records. No sample record, query spec,
   or scoring recipe is shared.

## Commands run

```bash
python3 sample/selftest.py
python3 /skills/weekly-skill/fedsearch.py --auto --input-dir /input --work-dir /app/work --out-dir /app/output
python3 /skills/weekly-skill/fedsearch.py verify /app/output/result.json
```

(`selftest.py` runs the same main path in a temp directory, plus unit
checks, a flat-file build round-trip, tamper detection, an empty-input
partial run, and a platform-layout run from a foreign cwd.)

## Real run output (clean directory, platform layout)

```
federated 14 records -> 11 distinct works (5 relevant)
MISSING: adjudication_queue=['C001', 'C002', 'C004', 'C005', 'C007', 'C009', 'C011'] unfilled_contract_fields=['mystery_field_xyz']
SELF_CHECK: PASS {'case_id_present': True, 'contract_fields_present': True, 'every_work_concluded': True, 'every_field_has_provenance': True, 'counts_consistent': True, 'ranking_matches_verdicts': True}
VERIFY: PASS
```

Flow counts: 14 records ingested (crossref 4, openalex 5, arxiv 1,
wos 4) → 11 distinct works, 3 duplicates removed, 5 relevant /
6 not_relevant, 1 retracted flagged. Ranking: C001 (version pair,
corroborated by 2 sources) > C002 > C010 > C008 > C009 (mojibake work,
relevant at low confidence). The contract field `mystery_field_xyz`
(no honest mapping) is `null` and listed in
`unfilled_contract_fields` with its reason; the Chinese contract field
`检索策略` is filled via the alias table. `case_id` =
`SAMPLE-ZX-MDB-01`.

## Key mechanism evidence (from the run)

- **DOI duplicate**: Crossref `10.1000/psc.2024.001` × OpenAlex
  `https://doi.org/10.1000/PSC.2024.001` merged by identical normalized
  DOI; journal elected to the registry's full name over the
  aggregator's abbreviation, dissent listed.
- **Version pair**: arXiv 2023 (`10.48550/arXiv.2305.00001`) × Crossref
  2024 (`10.1000/psc.2024.002`) merged by title fingerprint + same
  first author; elected year 2024 and published DOI (registry
  authority), arXiv id retained, 2023 year listed as conflict dissent.
- **Author veto**: the WoS RIS record with the identical title
  "Encapsulation strategies for stable perovskite solar cells" but
  first author Garcia was kept separate from the Chen work; the veto
  ("identical title but different first authors (chen|W vs garcia|M)")
  is in `dedup_audit.json`. Result: 2 distinct works share that title.
- **Retraction**: the OpenAlex `is_retracted` work is flagged
  `retracted`, screened not_relevant with the retraction reason, and
  kept in every output. Its "lead-free" title does **not** trigger the
  `lead` exclusion (hyphen-negated polarity), while the "Lead halide…"
  work is excluded by positive lead evidence — both asserted.
- **Negated facet**: "Silicon solar cells without perovskite
  absorbers" → material facet present only negated → not_relevant with
  the negation reason.
- **Substring trap**: "Understanding instability mechanisms…" does not
  evidence the `stability` facet (word-boundary guard) → initially
  not_relevant; after a `__plan__` override adding `instability` to
  the property facet, `build` re-concludes it relevant (6 relevant)
  with the override audited in `change_records`.
- **Mojibake**: RIS title `Ã©tude of damp-heat ageing` detected,
  repaired to `étude…`, member flagged; the work is relevant at **low**
  confidence and queued.
- **Year provenance**: the 2012 (Crossref, registry) vs 2013 (OpenAlex)
  conflict elects 2012, lists 2013 as dissent, and the work is
  excluded by the 2015–2026 window with that reason.
- **Coverage estimation**: capture frequencies f1=8, f2=3 → Chao lower
  bound 21.7, estimated missed ≈10.7 beyond the 11 observed;
  Chapman crossref×openalex (n1=4, n2=5, overlap 2) = 9.0; zero-overlap
  pairs report "estimator undefined" instead of a number. Assumptions
  (approximate independence; shared indexing feeds violate it, so
  lower-bound guidance) are stated in `coverage.json` and the ledger.
- **Determinism**: re-running `--auto` on the same inputs produces a
  byte-identical `result.json`.
- **Verify**: passes on the real output; flipping
  `flow_counts.relevant` to 99 in a copy makes `verify` FAIL with
  "flow relevant count != verdicts in merged_records".
- **Empty input**: a case with no records yields `status: partial`,
  empty `candidate_records`, correct `case_id`, and no fabricated
  records.

## Defects found and fixed during the build

1. First self-test run: only 3 relevant works instead of 5 — the
   word-boundary pattern for `solar cell` did not match the plural
   `solar cells`. Fixed with plural tolerance for multiword/long terms
   only (short tokens like `lead` still cannot fire on `leads`); two
   unit checks lock both directions.
2. `result.json` initially omitted `change_records` unless the contract
   named it; the always-carried core field set now includes
   `change_records`, `dedup_audit`, `execution_log`,
   `screening_basis`, `uncertainties`, and `queries`.

## Self-test conclusion

`sample/selftest.py`: **45/45 checks PASS**, exit 0. Clean-directory
platform-layout run: `--auto` SELF_CHECK PASS, `verify` PASS,
contract fields complete with `case_id` correct, three differences
from the sibling package as stated above. Known limits: the sample is
self-constructed to exercise the federation logic, not evidence about
real database coverage; capture-recapture estimates assume approximate
source independence and are reported as lower-bound guidance; facet
drafting from a bare question (no explicit facets in the case) is a
keyword draft the agent is expected to correct via `__plan__`.
