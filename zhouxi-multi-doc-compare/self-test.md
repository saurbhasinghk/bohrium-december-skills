# Self-test — zhouxi multi-document comparison (claim graph + timeline + lineage)

Synthetic samples only (not formal case material). Four short
documents about S@CNT lithium-sulfur cathodes, written for this test
with paragraph IDs (`samples/docs/doc-P1.md` … `doc-R1.md`), one flat
claims file (`samples/claims.jsonl`, 23 lines: 4 doc records, 18
claim lines, 1 gap record), and `samples/case.json` (21-field
output_contract). Planted truths:

- **Version drift, not conflict**: doc-P1 (preprint v1, 2023-03-10)
  retention 82% → doc-P2 (published v2, 2024-01-20, supersedes P1)
  74%. Expected: `superseded_version_pair` edge, timeline drift
  −8.0 %, P1-01 conclusion `superseded_by:P2-01`, excluded from the
  slot's current verdict.
- **True major conflict**: doc-P2 74% vs doc-Q1 45% (independent
  replication, same task/material/dataset/metric/budget) →
  rel_diff 0.392, severity `major`, slot `cycle_retention`
  conclusion `contested:major_conflict_among_independent_sources`.
- **Polarity softening across versions**: P1 "No shuttle effect was
  observed" (absent) → P2 "reduced but not eliminated" (reduced);
  timeline conclusion `polarity_or_modality_softened_across_versions`;
  current pair P2-03|Q1-05 (reduced vs present) =
  `partial_conflict` moderate → slot `partially_contested`.
- **Substring trap**: Q1-06 "the interface was unstable" must not
  read as stable. Word-boundary check keeps polarity `unstable`;
  P2-04|Q1-06 = polarity_flip major → `interface_stability`
  contested.
- **Homonym split （同名异义）**: `capacity` per gram of sulfur
  (1180/1050/720 mAh/g) vs per electrode area (3.2 mAh/cm2) →
  two slots `capacity::discharge capacity per gram of sulfur` and
  `capacity::discharge capacity per electrode area`, homonym
  conclusion `homonym_split:kept_separate_by_metric_definition`;
  specific-capacity current pair 1050 vs 720 = moderate (0.314).
- **Cited repetition is not corroboration**: doc-R1 (2025 review)
  repeats 74% and "stable interface" citing doc-P2 → 6
  `cited_repeat` edges; `cycle_retention` independent roots stay
  {doc-P1, doc-Q1}, never 3.
- **Intra-document conflict**: doc-Q1 abstract 52% (p-001) vs
  results 45% (p-005) → `intra_document_conflict`, rel_diff 0.135,
  both anchors retained.
- **Silence, two kinds**: doc-Q1 `impedance_growth` =
  `silent_unreadable:appendix impedance figure scan illegible`
  (gap record); other absences `silent_not_reported`. Coverage:
  24 cells = 15 reported + 8 silent_not_reported + 1
  silent_unreadable.
- **Encoding damage + missing field**: line X-01 quote contains
  replacement characters → `quarantined:encoding_damaged_replacement_char`;
  line X-02 has no paragraph_id → `quarantined:missing_paragraph_id`.
  Build continues with 16 claims, status partial.

## Worked example (real run)

```bash
cp samples/claims.jsonl /tmp/w/claims.jsonl
python3 scripts/run_pipeline.py --auto --case samples/case.json --work /tmp/w --out sample-output
python3 scripts/run_pipeline.py --verify --case samples/case.json --work /tmp/w --out sample-output
```

Real build stdout (provisional MISSING block omitted):

```
documents: 4 claims: 16 slots: 6 edges: 18
verdict counts: {"cited_repeat": 6, "conflict": 8, "partial_conflict": 1, "superseded_version_pair": 3}
timeline chains: 3 quarantined: 2
MISSING quarantined_line_22:quarantined:encoding_damaged_replacement_char
MISSING quarantined_line_23:quarantined:missing_paragraph_id
SELF_CHECK: PASS
status: partial
outputs written to sample-output
```

`VERIFY: PASS`. `status: partial` is the honest result (2
quarantined lines); all 21 contract fields are filled
(`unfilled_contract_fields: []`), `result.json.case_id` =
`sample-case-zhouxi-mdc-01`.

Edge-level truths (from `sample-output/claim-graph.json`):

- Current independent conflicts: P2-01|Q1-02 major (0.392),
  P2-01|Q1-01 moderate (0.297), P2-02|Q1-03 moderate (0.314),
  P2-04|Q1-06 polarity_flip major, P2-03|Q1-05 partial moderate.
- Superseded-side edges (P1 vs Q1) keep verdict `conflict` with
  conclusion suffix `superseded_side:excluded_from_current_verdict`
  and `independent_pair: false`; slot bases state the exclusion
  counts (cycle_retention: 7 superseded/cited edges excluded).
- Timeline (`sample-output/timeline.md`): retention drift −8.0 %,
  specific capacity drift −130.0 mAh/g, shuttle absent→reduced.
- Slot conclusions: cycle_retention contested; interface_stability
  contested; capacity (per gram) partially_contested; shuttle_effect
  partially_contested; capacity (per area) single_lineage;
  impedance_growth single_lineage. Every claim node, edge, slot and
  silence cell carries a conclusion (checked by --verify).

## Scenario tests (real runs)

- **T1 unknown contract field**: contract extended with
  `quantum_entanglement_index` → build prints
  `MISSING contract_field:quantum_entanglement_index`, field left
  null in `unfilled_contract_fields`, status partial, all 21 real
  fields still filled, `VERIFY: PASS`.
- **T2 tamper gate**: clean output `VERIFY: PASS`; after editing
  one CSV cell 74.0 % → 55.0 % →
  `VERIFY: FAIL - CSV cell cycle_retention value 55.0 % does not
  match any claim value (tampered?)`, exit 1.
- **T3 polarity mislabel**: claim text "the interface was unstable
  throughout" with agent polarity `stable` →
  `claim A1: polarity_text_mismatch:unstable_not_stable` in
  uncertainties, claim conclusion carries the flag, status partial
  (the word-boundary check catches what substring matching misses).
- **T4 budget blocking**: 80% at "lab scale" vs 79% at "pilot
  scale" → edge `noncomparable`,
  `retained_not_pooled:budget:lab scale != pilot scale`, severity
  not scored, slot `noncomparable_only:no_quantitative_synthesis`.
- **T5 consensus path**: two independent docs 80% vs 79% (all
  blocking keys equal) → `consistent` edge, slot
  `consensus_independent:multiple_lineages_agree` with 2 roots,
  `status: ok`, `VERIFY: PASS`.
- **T6 missing claims file**: `--auto` with an empty work dir
  writes the full 11-artifact provisional set (all contract fields
  present, listed MISSING), prints the fill-the-flat-file next step,
  exit 0, `VERIFY: PASS` on the provisional set.
- **T7 determinism**: rebuild into a second directory; `diff -r`
  against `sample-output/` is empty (byte-identical).
- **T8 clean-room layout**: package copied to a fresh directory,
  run from a clean temp work/out with only `samples/claims.jsonl`
  copied in → identical verdict counts, `SELF_CHECK: PASS`,
  `VERIFY: PASS` (this is how `sample-output/` was produced).

## Three differences from the 二号线 work (multi-doc-compare)

1. **Core method / angle**: 二号线 centers a common-field matrix
   with pairwise verdicts and alignment decisions. This work centers
   a **claim graph**: edges carry severity bands, same-lineage
   version pairs are scored as timeline drift (value change +
   polarity softening), and slot conclusions count **independent
   lineage roots** after cited repetitions are folded back to their
   evidence root. Version correction and review repetition are
   first-class objects, not annotations.
2. **Code structure**: 二号线 is one root-level `compare_docs.py`
   driven by per-document extraction JSONs plus alignment/
   disposition files. This work is `scripts/run_pipeline.py` +
   `scripts/graph_core.py`, driven by **one flat JSONL** (doc /
   claim / gap records); graph construction, severity, timeline and
   lineage live in the core module.
3. **Sample data**: 二号线 uses four TiO2 P25 photocatalytic dye
   documents. This work uses four S@CNT lithium-sulfur documents
   (preprint v1 → published v2 → independent replication → citing
   review) with planted version drift, softening, homonym capacity,
   intra-document inconsistency and encoding damage.

## What the self-test does and does not show

It shows the mechanical layer: flat-file parsing with quarantine,
exact slot grouping and homonym splits, word-boundary polarity
cross-checks, comparability blocking (including budget), severity
banding, superseded/cited exclusion from current verdicts, timeline
drift, lineage-root corroboration, silence reconciliation, contract
filling with honest MISSING reporting, and a tamper-evident verify.
It does not by itself show extraction quality on real papers — that
is exercised by the Skill procedure (per-document reading into claim
slots, version/citation recording from the documents themselves) on
the platform's fixed cases. Severity bands and the 5% tolerance are
recorded in `result.json.evidence`; a contract field with no honest
graph source is left null and named, never fabricated.

## Revalidation (2026-12-09, post-acceptance fix)

Acceptance-sweep fixes applied to this package: removed
`scripts/__pycache__/` bytecode from the submission bundle, changed
the two `decision` trace lines to `thought` in
`trace-zhouxi-multi-doc-compare.jsonl` (now present identically in
the source package and the `-out` bundle), and added the GitHub
link to `SUBMISSION.md`. Package file count after the fix: 24
files in both the source package and the `-out` bundle (within the
50-file limit), no `__pycache__` or `.pyc` anywhere.

Clean-room rerun from the `-out` bundle with
`PYTHONDONTWRITEBYTECODE=1` (fresh work dir holding only
`samples/claims.jsonl`):

```
python3 scripts/run_pipeline.py --auto --case samples/case.json --work <work> --out <out>
python3 scripts/run_pipeline.py --verify --case samples/case.json --work <work> --out <out>
```

Real output: `documents: 4 claims: 16 slots: 6 edges: 18`,
verdict counts `{"cited_repeat": 6, "conflict": 8,
"partial_conflict": 1, "superseded_version_pair": 3}`,
`timeline chains: 3 quarantined: 2`, `SELF_CHECK: PASS`,
`status: partial` (the two planted quarantined lines), exit 0;
`VERIFY: PASS`, exit 0. `diff -r` against `sample-output/` is
empty (byte-identical), and no bytecode cache was regenerated.
