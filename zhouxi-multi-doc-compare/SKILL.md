---
name: multi-document-claim-graph-compare
description: Compare multiple research documents on one question through a claim graph rather than a field matrix alone — decompose every document into flat claim slots (subject value, polarity, modality, scope, exact source_document_id + paragraph_id anchor), link claims across documents as consistent / conflict / partial / elaboration / superseded-version / cited-repeat / noncomparable edges, score every conflict's severity (numeric relative difference or polarity flip, banded minor/moderate/major/critical), order each lineage's versions on a timeline to expose value drift and claim softening between preprint, published and corrected versions, and build a source-lineage graph so cited repetitions never count as independent corroboration. Every claim, edge, slot and doc×slot silence cell ends with a recorded conclusion; a single driver command writes a contract-complete provisional set first, builds all artifacts from one flat claims file, self-checks printing MISSING lines, and verifies. Use when several papers (including multiple versions of the same paper and reviews citing them) must be integrated and the answer must show what changed over versions, which sources are truly independent, and how severe each disagreement is — without pooling unlike datasets, counting a review's repetition as a second source, or treating a superseded preprint value as a live conflict.
---

# 多文档比较与整合 — 主张图 + 版本时间线 + 来源谱系

## Main path (run exactly this)

```bash
python3 /skills/weekly-skill/scripts/run_pipeline.py --auto --case /input/case.json --work /app/work --out /app/output
```

1. Run the command once. It writes a contract-complete provisional
   artifact set to `/app/output` (status `partial`, every
   `output_contract` field present) and a template at
   `/app/work/claims.template.jsonl`. A valid partial deliverable now
   exists no matter what happens later.
2. Read `/input/case.json`, `/input/task.md`,
   `/input/comparison-workorder.json` (when present) and **all** corpus
   documents. Fill the **one flat file** `/app/work/claims.jsonl`:
   one JSON object per line — `doc` records (date, version_label,
   supersedes, cites), `claim` records (one claim slot each, anchored),
   `gap` records (unreadable material). Nothing else is hand-written.
3. Re-run the same command. It builds the claim graph, scores conflict
   severity, builds version timelines and the lineage graph, writes
   every artifact, self-checks, and prints `MISSING …` lines for
   anything unfilled or quarantined. Fix the flat file (never the
   outputs) and re-run until the MISSING list is understood.
4. Verify: `python3 /skills/weekly-skill/scripts/run_pipeline.py --verify --case /input/case.json --work /app/work --out /app/output`
   → `VERIFY: PASS` ships; `FAIL` names the cause — fix the flat file,
   rebuild, re-verify (max 3 rounds, then ship the honest partial set).
5. Report `status` from `/app/output/result.json` (`ok`, or `partial`
   + the named reasons). Open conflicts are findings, not defects.

## Runtime contract

- Inputs under `/input/`: `case.json`, `task.md`,
  `comparison-workorder.json` when present, all corpus documents
  (PDF/XML/text). Read the actual files; never infer content, dates,
  versions or citation relations from file names or labels.
- Work under `/app/work/`; deliver under `/app/output/` (all written
  by the driver): `result.json` (`case_id` + every `output_contract`
  field + `status`/`evidence`/`uncertainties`), `claim-graph.json` /
  `claim-graph.md`, `slot-matrix.csv`, `timeline.json` / `timeline.md`,
  `lineage.json`, `slot-conclusions.json`, `synthesis.md`,
  `coverage.md`, and the shipped `claims.jsonl` copy so a reviewer can
  re-run and reproduce everything.
- **Never fabricate** values, paragraph IDs, dates, versions or
  citation links the material does not contain. Missing stays missing
  and is named; a partial result lists its limits per claim and slot.

## The one flat file — `claims.jsonl`

One JSON object per line, flat keys only. Three record types:

```json
{"record_type":"doc","doc_id":"doc-P2","date":"2024-01-20","version_label":"published v2","supersedes":"doc-P1","cites":[],"task":"lithium-sulfur cathode cycling","title":"…"}
{"record_type":"claim","claim_id":"P2-01","doc_id":"doc-P2","paragraph_id":"p-003","quote":"verbatim fragment","claim_text":"claim in the document's own terms","slot_family":"cycle_retention","kind":"numeric","value":74,"unit":"%","polarity":"","modality":"asserted","scope":"200 cycles","attribution":"own","cites_doc":"","task":"…","material":"…","dataset":"…","metric_definition":"exact definition","budget":"laboratory scale"}
{"record_type":"gap","doc_id":"doc-Q1","slot_family":"impedance_growth","reason":"appendix figure scan illegible"}
```

Extraction rules:

- **Anchor or quarantine.** Every claim carries its own document's
  exact `paragraph_id` (or section/table locator the material
  provides) + a short verbatim `quote`. No anchor → the driver
  quarantines the line with a named conclusion; it never enters the
  graph. Never copy a locator or value from another document.
- **One claim slot per line.** Split compound sentences: a numeric
  result and its stability claim are two lines. Record `polarity`
  (`present/absent/reduced/stable/unstable/supports/opposes/mixed`)
  for claim-kind lines, `modality` (`asserted/hedged`), and `scope`
  (cycle range, time window, population) exactly as stated.
- **Conditions travel with the value.** `task`, `material`, `dataset`,
  `metric_definition`, `budget` are recorded per claim; unstated ones
  are `"not reported"` — never borrowed from another document.
- **Versions and lineage are data, not commentary.** A published
  version that replaces a preprint gets `"supersedes":"<preprint id>"`
  on its `doc` record; a review's repeated value is a claim with
  `"attribution":"cited","cites_doc":"<source id>"`. Dates come from
  the document itself; an undated document keeps `"not reported"`.
- **Same document, two values** (abstract vs results) → two claim
  lines; the driver flags the intra-document conflict. Do not pick one.
- Encoding-damaged text (replacement characters, mojibake) is left
  as-is in the quote; the driver quarantines it by name. Do not
  "repair" damaged numbers by guessing.

## How the graph decides (driver, `scripts/graph_core.py`)

1. **Slots by exact definition.** Claims group by exact `slot_family`
   + metric-definition fingerprint. Same family, different definitions
   → homonym split （同名异义： e.g. capacity per gram vs per area),
   kept separate with a recorded conclusion. Substring similarity
   never merges slots.
2. **Polarity cross-check.** The driver re-reads `claim_text` with
   word-boundary negation/antonym rules (`unstable` ≠ `stable`,
   `no … observed` = absent) and flags any mismatch with the recorded
   `polarity` as `polarity_text_mismatch`; the flag travels with the
   claim and forces status `partial` until the extraction is fixed.
3. **Comparability gate before severity.** Cross-document pairs are
   tested on `task`, `material`, `dataset`, `metric_definition`,
   `budget` and unit family. A mismatch — or a key unreported on one
   side — makes the edge `noncomparable`: retained, never pooled,
   severity not scored. Unlike datasets/dyes/materials are never
   combined into one number.
4. **Edges + severity.** Comparable pairs become `consistent`,
   `conflict`, `partial_conflict` (softened/mixed polarity) or
   `elaboration` (disjoint scopes). Numeric severity = relative
   difference, banded: ≤5% none, ≤15% minor, ≤35% moderate, ≤60%
   major, else critical; polarity flips score major. Same-lineage
   version pairs are `superseded_version_pair`; cited claims are
   `cited_repeat`. Only current independent pairs (own, not
   superseded) drive a slot's integrated conclusion — superseded and
   cited edges stay visible but are excluded from the current verdict,
   and the exclusion count is stated in the basis.
5. **Timeline drift.** Per lineage + slot, versions are ordered by
   document date; the driver reports first→last value drift and
   polarity/modality softening (e.g. "no shuttle effect" → "reduced
   but not eliminated") as findings, not as independent conflicts.
6. **Lineage & independent corroboration.** `supersedes` chains give
   each document a lineage root; a cited claim's evidence root is the
   cited document's root. Slot conclusions count **independent roots**,
   never documents: `consensus_independent` (≥2 roots agree),
   `contested` (major conflict among current independent pairs),
   `partially_contested`, `single_lineage`, `noncomparable_only`,
   `insufficient_independent_evidence`. Majority vote is never truth.
7. **Silence with conclusions.** Every doc × slot cell concludes
   `reported`, `silent_not_reported`, `silent_unreadable:<reason>` or
   `silent_out_of_scope`. Silence is never agreement, disagreement
   or zero. Workorder-named fields with no claims become silence-only
   slots so coverage stays honest.
8. **No pending bucket.** Every claim, edge, slot, cell and
   quarantined line leaves the driver with a `conclusion` string.
   "Cannot judge" is expressed as a named conclusion
   (`noncomparable:…`, `quarantined:…`, `insufficient_independent_evidence`),
   never as an undecided pile.

## Outputs and contract filling

`result.json` fills each `output_contract` field from the canonical
graph products (exact → alias → substring); a field with no honest
source is left `null`, listed in `unfilled_contract_fields`, printed
as `MISSING contract_field:<name>`, and forces `partial`.
`synthesis.md` statements (`S-01…`) each carry their claim IDs and
independent roots; rewording is allowed only if IDs, numbers with
unit+conditions, open conflicts and single-lineage labels survive —
`--verify` re-checks provenance, recomputes claim counts from the
shipped `claims.jsonl`, and detects hand-edited CSV cells.

## Repair table

| Signal | Fix |
|---|---|
| `MISSING quarantined_line_N:…missing_paragraph_id` | Re-extract with the locator the material actually provides; if none exists, leave quarantined and say so |
| `…encoding_damaged_replacement_char` | Re-read the source region; if truly damaged, keep the quarantine + a `gap` record — never guess the number |
| `polarity_text_mismatch:unstable_not_stable` | The recorded polarity contradicts the verbatim text; correct the extraction's polarity (or the quote) and rebuild |
| `MISSING contract_field:<name>` | No honest source in the graph; check the workorder for a named field you failed to extract, otherwise leave null + partial |
| edge verdict looks wrong | Correct the claim's conditions/`metric_definition` in the flat file and rebuild — never edit outputs |
| `VERIFY: FAIL - CSV cell … tampered?` | An output was hand-edited; rebuild from the flat file |
| slot stuck at `single_lineage` | Check `cites_doc`/`supersedes`: a review repeating a value is one root, not two — that is the correct conclusion, not a bug |

## Worked example (this package's samples, real run)

Four synthetic documents on S@CNT lithium-sulfur cathodes: preprint
doc-P1 (2023, retention 82%, "no shuttle effect"), its published v2
doc-P2 (2024, corrected 74%, "reduced but not eliminated"), an
independent replication doc-Q1 (45%/52% intra-document conflict,
unstable interface, areal-vs-specific capacity homonym, illegible
impedance appendix), and a 2025 review doc-R1 citing doc-P2.

```bash
python3 scripts/run_pipeline.py --auto --case samples/case.json --work /tmp/w --out /tmp/o
python3 scripts/run_pipeline.py --verify --case samples/case.json --work /tmp/w --out /tmp/o
```

Real build stdout (after the provisional block):

```
documents: 4 claims: 16 slots: 6 edges: 18
verdict counts: {"cited_repeat": 6, "conflict": 8, "partial_conflict": 1, "superseded_version_pair": 3}
timeline chains: 3 quarantined: 2
MISSING quarantined_line_22:quarantined:encoding_damaged_replacement_char
MISSING quarantined_line_23:quarantined:missing_paragraph_id
SELF_CHECK: PASS
status: partial
```

`VERIFY: PASS`. `status: partial` is honest: two planted bad lines
are quarantined. Slot conclusions: `cycle_retention` contested
(74% vs 45%, major; the 82% preprint value is timeline drift −8
points, excluded from the current verdict; the review's 74% is a
cited repeat, not a second source), `shuttle_effect` partially
contested (absent→reduced softening across versions, reduced vs
present now), `capacity` split by definition into two slots,
`impedance_growth` single-lineage with doc-Q1 `silent_unreadable`.
Full evidence in `self-test.md`.

## Failure handling

- **Incommensurable set** (different tasks/materials throughout):
  deliver the graph with `noncomparable` edges and slot conclusions
  `noncomparable_only`; a forced common conclusion is a defect.
- **Missing claims file / empty work dir**: the provisional set is
  already on disk; the command prints the next step and exits 0.
- **Malformed lines**: quarantined by name, build continues from the
  rest; exit 2 only when the output directory is unwritable.
- **Same paper, many versions**: never merge versions into one
  column — `supersedes` chains + timeline drift are the deliverable.
- **Off-topic document**: keep its doc record; its cells conclude
  `silent_out_of_scope`/`silent_not_reported`, named in coverage.
- **Undated document**: timeline placement is flagged
  `date_not_reported`, status `partial`; do not invent a date from
  file order.

## Script

`scripts/run_pipeline.py` (entry: `--auto` provisional→build,
`--init`, `--build`, `--verify`) + `scripts/graph_core.py` (slot
grouping, polarity cross-check, comparability, severity, timeline,
lineage, silence). Python 3 standard library only; deterministic —
reruns on the same flat file are byte-identical. Recorded per run in
`result.json.evidence`: tolerance (5%), blocking keys, unit
conversions applied, claims used, counts.
