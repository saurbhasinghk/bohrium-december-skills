# Self-test — claim-anchored dual-track patent search (zhouxi-patent-search)

Sample: `sample/case.json` + `sample/records.json` +
`sample/wo_merged_ocr.txt` — 18 **synthetic** records constructed for
this test (numbers, names, statuses and texts are invented; they are
not real register data). Domain: novelty search for a flexible
wearable ECG patch, seed `CN114000001A`, cutoff 2023-12-31, as-of
2024-06-01. Encoding damage in S09 is expressed as UTF-8 mojibake
text (valid UTF-8 file, no illegal bytes).

## Three differences vs the sibling package (patent-search, 二号线）

1. **Core method / angle.** The sibling is a purpose-first landscape
   statistics engine: four search purposes, concept→IPC/CPC mapping,
   three-axis queries, family-level counting with timelines and
   frequency tables, A–D evidence grades. This package is a
   **dual-track query-answering engine anchored on claim elements**:
   Track N locates seed numbers with a jurisdiction-aware grammar
   and expands along a typed priority graph; Track T decomposes a
   reference claim into elements and concludes every candidate by
   element coverage with quoted polarity evidence. Legal status is
   reconstructed as a dated event timeline (latest register event
   decides, conflicts kept visible with a concluded status) instead
   of a static status table graded D-and-withheld; families are an
   extended-family graph with simple-family subsets stated alongside
   instead of simple-family counting; claim versions are diffed
   element by element. There is no landscape frequency/timeline
   statistics product here, and no element cards, graph edges or
   status timelines there.
2. **Code structure.** The sibling is one file (`patent_search.py`,
   `analyze` subcommand, UnionFind grouping). This package is three
   modules with a different CLI and different data structures:
   `numparse.py` (per-office number grammars with role classification
   and role-mismatch flags, date-provenance rules, CJK-preserving
   fingerprints, mojibake detection), `claimmatch.py` (claim-element
   splitter with expect=absent handling, word-boundary bilingual
   matcher with pre/post-posed negation, claim-version diff), and
   `patsearch.py` (input scan incl. facsimile PDF text extraction,
   strategy drafting, typed-edge graph builder, status-timeline
   reconstructor, verdict ladder, dual-track ranking, contract
   filling, `--auto`/`build`/`run`/`verify` CLI with the
   one-flat-file correction path and partial fallback).
3. **Sample data.** The sibling sample is 13 lithium-battery (H01M
   silicon-carbon anode) records planting a four-jurisdiction family,
   a status-conflict duplicate, a provisional title+inventor group
   and a same-title guard. This sample is a different domain
   (flexible wearable ECG patch, A61B) with different planted
   mechanisms the sibling sample does not contain: a WO merged-OCR
   blob whose second document (rigid housing) must not be attributed
   across an uncertain boundary; a claim amendment adding a
   temperature-sensor element; a CIP continuation that belongs to
   the extended family but not the simple family; substring traps
   (`patch` in `dispatch`, `signal` in `signaling`); Chinese
   polarity traps （非侵入式 must not negate; 不含刚性外壳 satisfies a
   negative element); UTF-8 mojibake damage; year-provenance traps
   (2024 publication / 2022 priority included; 2024 issue / 2023
   online-first paper included); a status timeline where a 2024
   register annuity event overrides a 2023 aggregator "lapsed".

## Commands (real runs)

```bash
cd /skills/weekly-skill   # clean-dir copy used /tmp/zx_clean/skills/weekly-skill
python3 patsearch.py run --case sample/case.json --records sample/records.json --out-dir /tmp/zx_patent_out
python3 patsearch.py verify /tmp/zx_patent_out/result.json
python3 sample/selftest.py
# platform layout, foreign cwd:
python3 /tmp/zx_clean/skills/weekly-skill/patsearch.py --auto --input-dir /tmp/zx_clean/input --work-dir /tmp/zx_clean/work --out-dir /tmp/zx_clean/output
python3 /tmp/zx_clean/skills/weekly-skill/patsearch.py build --input-dir /tmp/zx_clean/input --work-dir /tmp/zx_clean/work --out-dir /tmp/zx_clean/output
python3 /tmp/zx_clean/skills/weekly-skill/patsearch.py verify /tmp/zx_clean/output/result.json
```

## Real output (console, clean-directory platform run)

```
MISSING: review_queue=['S01', 'S02', 'S03', 'S04', 'S09', 'S11', 'T03'] unfilled_contract_fields=['自由实施结论']
SELF_CHECK: PASS status=partial
MISSING: review_queue=['S01', 'S02', 'S03', 'S04', 'S09', 'S11', 'T03'] unfilled_contract_fields=['自由实施结论']
SELF_CHECK: PASS status=partial
VERIFY: PASS
```

`sample/selftest.py`: **73/73 checks PASS** (24 unit checks on number
grammar / date provenance / polarity / substring / mojibake / claim
splitting; 39 pipeline checks on planted truths; 8 platform-layout
checks incl. flat-file flip + `__strategy__` override with audit and
hand-edited `strategy.json` ignored; 2 empty-input fallback checks).

## Verified behaviour (key numbers)

Flow: `identified=18, unprocessable=1, duplicates_merged=2,
screened=15, included=10, excluded=5, provisional=3`;
exclusion reasons `{substring_only_match: 2, negated_core_element: 1,
after_cutoff: 1, margin_band_provisional: 1}` sum to 5.

Ranking (rank, record, tier, coverage, reason):
1 S01 core 1.0 seed_located_track_n · 2 S04 core 1.0
family_member via shared_priority · 3 S02 supporting 0.85 · 4 S05
supporting 0.85 via continuation · 5 S13 supporting 0.85 (seed
displacement +7) · 6 S08 supporting 0.85 · 7 S11 supporting 0.85 ·
8 S09 supporting 0.7625 provisional (mojibake) · 9 T01 supporting
0.7625 · 10 S03 supporting 0.65 provisional (OCR boundary).

| Check | Expected | Observed |
|---|---|---|
| Number roles | spaced `CN 114000001 A` ≡ `CN114000001A`; application-shaped number in publication field flagged; EP B1 quoted as grant | exactly as expected |
| Dedup | S10→S01 (publication key), T04→T01 (canonical DOI) | 2 merges, conflicts retained |
| Graph 口径 | extended cluster {S01–S05}; simple subset {S01–S04}; pct_parent S02–S03; continuation S01–S05; citation S01–S13 | exactly as expected, every edge carries basis |
| Title guard | S11 same title as S01, different inventor/priority → not_linked | candidate concluded not_linked, queued |
| Element polarity | S07 rigid housing + "without dry electrodes" → negated_core_element; S08 非侵入式 not negated, 不含刚性外壳 satisfies E5 | exactly as expected |
| Substring traps | S06/T02 dispatch/signaling/cellular → substring_only_match (naive hits named) | exactly as expected |
| OCR boundary | S03 second-document rigid-housing text withheld; S03 included provisional, E5 satisfied by silence | exactly as expected |
| Mojibake | S09 damaged flag, provisional, core tier withheld | exactly as expected |
| Date provenance | S12 excluded by 2024 priority; S13 included by 2022 priority despite 2024 publication; T01 included by 2023 online date despite 2024 issue | exactly as expected, deciding field named per record |
| Status timelines | S01 granted (register 2022) with aggregator pending conflict; S02 granted via 2024 annuity over aggregator lapsed 2023; S03/S09/S11 unknown | exactly as expected |
| Claim versions | S04 v2 adds temperature-sensor element → diff reports added | exactly as expected |
| Contract | case_id `sample-patent-ecg-001`; all 9 contract fields present; 自由实施结论 null (out of scope) → status partial | exactly as expected |
| Determinism | re-run byte-identical (`result.json`, ranked, graph, report) | clean across two runs |
| Tamper | verify FAILs on altered flow counts | FAIL as expected |
| Flat file | T03 flip + `__strategy__` threshold 0.45 applied with audit; hand-edited strategy.json (0.99) ignored | exactly as expected |

## Limits of this test

The sample demonstrates mechanics only. It does not validate
real-register behaviour: live number formats beyond the covered
grammars (e.g. design numbers, older national series), long
priority chains, assignee name-variant merging, and scanned-image
facsimiles without a text layer (reported `facsimile_unread`, OCR
tooling is outside this stdlib engine) are exercised only at the
level the sample reaches. Element keywords are auto-extracted from
the reference claim and expanded through a small bilingual term map;
a single generic keyword shared by two elements (e.g. "electrodes"
in E2 and E3) can satisfy both — the flat-file `__strategy__`
correction path exists for exactly this, and coverage should be read
with the quoted evidence, not as a bare score. Legal-status
confidence reflects the synthetic sources named in the records
(`sample-*-register`, `sample-aggregator`).
