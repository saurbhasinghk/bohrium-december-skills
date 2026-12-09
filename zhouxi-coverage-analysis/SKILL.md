---
name: query-replay-coverage-audit
description: Audit how complete a literature search really is by REPLAYING it — parse the audited queries into executable blocks (AND across blocks, OR within, NOT exclusions, field restrictions, date/language gates), replay them deterministically on a corpus snapshot against a frozen reference set of known-relevant items, conclude every reference item as hit or missed, prove each miss's cause by single-component ablation (relax one block/exclusion/field/gate, replay, watch the item flip), synthesize repairs by counterfactual edit search whose gain is replay-measured on the full corpus, and attribute sources by order-free Shapley value with a bootstrap recall interval. Use when a search must demonstrate coverage against known items, explain each omission to the exact query component that caused it, and show that supplementary searching actually reduces omission.
---

# 检索覆盖率与遗漏分析 — Query Replay + Ablation Audit

## Do this first — the whole mandatory path (2 commands + 1 flat file)

The skill is installed at `/skills/weekly-skill`. Always call the script by
that absolute path; your working directory will not contain it.

**Step 1 — one command runs everything and writes a complete product set.**

```bash
python3 /skills/weekly-skill/coverage_audit.py --auto --input-dir /input --work-dir /app/work --out-dir /app/output
```

This discovers `/input` (`case.json`, `task.md`, reference items, corpus
records, per-source queries or result lists in JSON/JSONL/CSV/TSV with
English or Chinese keys), freezes the reference set (duplicates merged,
retracted items excluded from the denominator but listed), parses each
source query into executable blocks, **replays** every query on the corpus,
concludes **every** reference item (hit, or missed with an ablation-proven
cause — there is no pending bucket), runs the counterfactual repair search,
and writes the full product set to `/app/output/` (`result.json` with
`case_id` and every `output_contract` field, `coverage_report.md`,
`evidence_ledger.md`, `item_status.json`). It prints a `MISSING:` line
naming the review-queue ids and any unfilled contract fields, plus
`SELF_CHECK: PASS/FAIL`. After this step the deliverable is already
complete: queue entries carry concluded provisional verdicts, not blanks.

**Step 2 — review only the queue, by editing ONE flat file:
`/app/work/review_flat.json`. That is the only file you ever edit.**

Open `/app/work/review.md` (queue ordered by priority) and read
`/app/work/audit_draft.json` — the script-generated **read-only draft** of
the parsed queries and frozen reference inventory. Never edit it (build
re-drafts it and ignores hand edits). `review_flat.json` is prefilled with
every eligible item's concluded verdict (`"<ref_id>": "hit"|"missed"`) plus
one reserved key:

- **Verdict flip**: for queue items where the provided materials settle
  the verdict (e.g. the identity candidate really is this reference item),
  flip that item's value. Only values you change count as flips; an
  untouched prefill never fights a query correction. Flips persist across
  builds and keep an audit trail (replaced conclusion recorded).
- **Query correction**: if the draft mis-parses a query, put the
  correction in the reserved `"__query__"` object in that same file —
  e.g. `{"__query__": {"add_terms": {"intervention": ["accelerometer"]},
  "exclusions_remove": ["case report"], "date_range": [2013, 2026],
  "languages": ["en", "de"], "fields_searched": ["ti", "ab", "kw", "ft"]},
  "K12b": "hit"}`. Use `"per_source": {"Scopus": {...}}` to scope a
  correction to one source. Supported fields are exactly those five;
  anything else is ignored, never silently applied.

**Step 3 — build applies flips/corrections and re-checks.**

```bash
python3 /skills/weekly-skill/coverage_audit.py build --input-dir /input --work-dir /app/work --out-dir /app/output
python3 /skills/weekly-skill/coverage_audit.py verify /app/output/result.json
```

Build re-drafts the base audit, applies your `__query__` corrections and
your flips, and re-runs the pipeline (replay → ablation → repair search),
printing `FLIPS_APPLIED:` / `QUERY_OVERRIDE:` audit lines, then `MISSING:`
again. Deliver when `SELF_CHECK: PASS` and verify prints `VERIFY: PASS`.
Status is `completed` only then and with no unfilled contract field;
otherwise `partial` with the limits named — never paper over it. At most
2 extra flip/build rounds.

That is the whole path. Everything below is reference.

## Runtime contract

- Inputs: `/input/case.json` and `task.md`, plus whatever the case
  provides: reference lists (seed papers, guideline bibliographies, prior
  review included studies), per-source queries and/or result lists, corpus
  records with title/abstract/keywords/controlled terms/full-text
  snippets. Read the actual files; never infer record content, hit counts,
  or indexing from labels or filenames.
- Outputs under `/app/output/`: `result.json` (`case_id` + every
  `output_contract` field verbatim; unfillable fields present as null,
  listed in `unfilled_contract_fields`, forcing status `partial`), plus
  `coverage_report.md`, `evidence_ledger.md`, `item_status.json`.
  Canonical keys (`coverage`, `missed_items`, `repair_plan`,
  `retrieval_results`, `evidence_records`, `status_notes`, …) are always
  present whatever language the contract uses; Chinese contract fields
  （检索结果/证据记录/状态说明/覆盖率/漏检清单/补检计划/残余遗漏…)
  are filled through the alias table.
- The engine is three Python-3 standard-library modules: `replay.py`
  (tokenisation, mojibake handling, query parser, replay executor,
  identity assignment), `ablate.py` (ablation attribution, counterfactual
  repair search, Shapley attribution, bootstrap CI), `coverage_audit.py`
  (input discovery, reference freezing, contract filling, CLI). Run them;
  do not hand-simulate the arithmetic.
- Never fabricate records, hit counts, indexing claims, or query text.
  Missing metadata is reported as missing: a missing year makes the date
  gate `cannot_judge` (it never excludes on guesswork) and its provenance
  (`year_source`: stated / issue-vs-online-first / missing) is carried per
  record.
- Budget: 64 requests / 900 s. The mechanical pass is two script runs;
  spend the rest on Step 2.

## How coverage is measured (replay, not metadata comparison)

1. **Freeze the denominator.** Reference items are built independently of
   the audited search's results (prior-review included studies, guideline
   bibliographies, expert lists, the case-provided seed list). Duplicates
   merge by normalised DOI (resolver prefixes stripped), else title-token
   fingerprint + first author; merges are logged. Retracted/withdrawn
   items are excluded from the eligible denominator but listed (retrieving
   one earns nothing; missing one costs nothing). Items without obtainable
   full text **stay** in the denominator — a search can find the
   bibliographic record. The set is versioned (`v1-frozen`); coverage is
   always reported against a named version.
2. **Replay.** Each source query is parsed into blocks (AND across blocks,
   OR within a block), NOT exclusions, searched fields, and date/language
   gates — from structured blocks or from a verbatim string
   (`(a OR b) AND c[ti] NOT d`). Replay executes the query on every corpus
   record indexed in that source. Matching is token-based, never
   substring: exact `fall` ≠ `falls`; truncation `fall*` prefix-matches
   tokens (`falls` yes, `waterfall` no); phrases need consecutive tokens
   (`case report` ≠ `cases reported`); CJK text matches by character
   bigrams. Mojibake (UTF-8 mis-decoded as Latin-1) is detected, repaired
   for matching, and the damage flag is kept — repaired text is never
   presented as pristine. A reference item is hit iff replay retrieves
   its own record in ≥1 searched source (per-source hits and the exact
   matched terms are logged), or — list mode — its own record appears in
   a source's result list.
3. **Identity assignment (bare entries only).** Reference items without
   an independent corpus record (bare bibliography entries) are linked to
   retrieved records by score-based bipartite assignment (DOI exact = 100;
   else title-token Jaccard ×60 + surname 20 + year closeness 20/12/0;
   assign ≥70, weak 50–70). Each record goes to at most one item; records
   already claimed by own-record hits are pre-claimed, so a rival yields
   `identity_collision` evidence instead of stealing the record. Items
   **with** an independent record stand or fall by replay of that record —
   identity matching never rescues them via a similar paper by the same
   author. Weak/collision items are concluded **missed** with the
   candidate named and queued for adjudication flips; coverage never
   counts them as hits on a guess.
4. **Coverage arithmetic.** Combined recall = eligible reference hits /
   eligible denominator, always with numerator/denominator shown
   (`7/15 = 0.4667`), plus a bootstrap 95% CI over reference items
   (sampling uncertainty of the reference set itself). Per-source recall,
   records retrieved, and mode (replay vs list_audit) are reported side
   by side.

## How every miss is attributed (ablation proof)

For a missed item with a corpus record, the engine relaxes **one query
component at a time** — drop one exclusion, drop one block, widen searched
fields, widen the date gate, drop the language gate — and replays. The
cheapest relaxation that flips the item to retrieved is the proven cause,
with the flip recorded as evidence:

| Cause | Proven by | Repair direction |
|---|---|---|
| `exclusion_hit` | dropping that NOT term flips replay; negated context ("not a case report") flagged when the term occurs after a negation cue | drop or narrow the exclusion |
| `block_term_gap` | dropping that block flips replay and its terms occur nowhere in the record | add the item's own vocabulary to that block |
| `field_blind` | widening fields flips replay; terms occur only in unsearched fields (named) | search more fields or add a field-specific query |
| `date_gate` | widening the date gate flips replay; year + year_source stated | extend window or report as out-of-scope by protocol |
| `language_gate` | dropping the language gate flips replay | allow the language or add a language-specific search |
| `source_absent` | record indexed only in sources never searched (named) | add an indexing source |
| `corpus_absent` | no corpus record carries the item; replay cannot test it | obtain the item's record/export first |
| `identity_weak` / `identity_collision` | best identity candidate below threshold / claimed by a rival (scores shown) | adjudicate via review flip with materials |
| `combined_query_barriers` | no single relaxation flips; combined relaxation does | repair the stack, cheapest first |
| `query_unreachable` | even fully relaxed, a block shares no vocabulary with the record | the record's own terms must enter the query |
| `not_replayable` | no query blocks provided; list-level evidence (date/language/source) does not explain the miss | supply the verbatim query |

Every missed item exits with exactly one cause, its evidence chain, and
an evidence-needed list when proof is impossible. Nothing is left in a
pending bucket: queue entries are concluded verdicts awaiting optional
adjudication, not blanks.

## How repairs are proven (counterfactual edit search)

Candidate edits are generated from the missed items themselves: add the
missed item's own term (title/keyword vocabulary, **never borrowed from
another block** — adding an outcome phrase to the intervention block
would game the AND logic) to the block that lost it; drop the exclusion
that killed it; widen fields; extend the date window to include its year;
allow its language; add a source that indexes it. Every candidate edit is
**replayed on the full corpus**: gain = new reference hits, cost = new
non-reference records retrieved. Edits apply greedily by (gain desc, cost
asc); the plan reports each edit's proven gain, cost, and recall
before→after. A repair is recommended only with its replay-measured
gain — an edit that gains nothing is not in the plan, and "omission
decreased" is never claimed from a cosmetic re-run. **Stopping rule:**
stop when no edit in the searched space gains a new reference hit, or
all residual misses are source/corpus/identity-caused (not
query-repairable). Residual omission is reported as count + causes, with
the explicit limit that items absent from the reference set are invisible
to this measurement.

## Source attribution (Shapley, order-free)

Each source is credited its **exact Shapley value**: its average marginal
reference-hit contribution over all source orderings (sampled
permutations when >6 sources). Shapley values sum to the
source-attributable hits; identity/flip hits are listed separately and
never credited to a source. Unique hits and leave-one-out loss accompany
each Shapley value, so "which source is irreplaceable" does not depend on
an arbitrary source order or on raw record counts.

## Worked example (bundled sample, runs verbatim)

```bash
cd /skills/weekly-skill
python3 coverage_audit.py run --case sample/case.json --materials sample/materials.json --out-dir /tmp/zx_out --work-dir /tmp/zx_work
python3 coverage_audit.py verify /tmp/zx_out/result.json
python3 sample/selftest.py
```

`sample/materials.json`: 17 reference items for "Do wearable sensors
predict falls in community-dwelling older adults?", audited against
Scopus / WebOfScience / CINAHL (2015–2026, English, ti/ab/kw vs ti/ab).
Verified outcome: 17 raw → 16 deduped (K14 resolver-DOI duplicate merged)
→ **15 eligible** (K13 retracted excluded but listed); combined recall
**7/15 = 0.4667** (Scopus 0.4, WebOfScience 0.4, CINAHL 0.2667; bootstrap
CI95 [0.2, 0.7333]). Eight misses, eight ablation-proven causes: K04
`block_term_gap` (accelerometer vocabulary absent), K05 `exclusion_hit`
in negated context ("Unlike a prior case report…"), K06 `date_gate`
(2013), K07 `language_gate` (de), K08 `source_absent` (IEEE Xplore only),
K09 `field_blind` (terms only in full text), K11 `identity_weak`
(candidate X11 score 62 < 70), K12b `identity_collision` (record claimed
by K12a, DOI-exact 100 vs 92). K02 is hit only via the keyword field
(WebOfScience ti/ab misses it); K15's mojibake abstract is repaired,
flagged, and still hit; K16's missing year makes the date gate
`cannot_judge` — hit, flagged, queued; K10's year provenance (issue 2024,
online-first 2023) is preserved. Substring traps D01 (`waterfall`), D02
(`sensory`), D04 (singular `older adult` vs phrase `older adults`) are
correctly not retrieved; D03 is retrieved as non-reference precision
cost. Repair search: 6 replay-proven edits (add `accelerometer`, drop
`case report` exclusion, widen fields, extend date to 2013, allow `de`,
add IEEE Xplore), recall 0.4667 → **0.8667**, residual = the identity pair
K11/K12b. Shapley: WebOfScience 3.0 > Scopus 2.5 > CINAHL 1.5 (sum 7).
`SELF_CHECK: PASS`, `VERIFY: PASS`. `sample/selftest.py` runs 67
planted-truth checks (token/polarity/substring units, query parser,
sample verdicts and causes, repair proof, platform-layout `--auto` from
a foreign cwd, flat-file flip + `__query__` override with audit trail,
read-only draft re-drafting, Chinese lazy path with honest unfilled
field, list-mode audit, empty/unreadable inputs, verify tamper
detection, determinism).

## Failure handling

- **Script run fails**: a field-complete `partial` result.json is written
  with the error named; fix the input and re-run, else deliver that
  partial with limits stated.
- **No replayable queries** (result lists only): list-audit mode —
  own-record list presence + identity assignment; query-side causes that
  cannot be proven conclude as `not_replayable` with the exact evidence
  needed; status `partial`. Never invent query text.
- **No reference set provided and none constructible**: coverage cannot
  be computed (denominator 0, recall null — never 0.0 by fiat). Deliver
  the source/retrieval inventory and a reference-set construction plan;
  status `partial`. Never manufacture seeds from the search's own top
  results — that defines the denominator from the results.
- **Reference item without a corpus record**: concluded `corpus_absent`
  (or identity-assigned when a retrieved record matches); kept in the
  denominator, never silently dropped.
- **Retracted / duplicate / unavailable items**: retracted excluded from
  the denominator and listed; duplicates merged with the merge logged;
  unavailable-full-text items stay in the denominator.
- **Missing year / language**: gates return `cannot_judge` for that
  record — missing evidence never excludes; the item is flagged and
  queued with its year provenance.
- **Encoding-damaged text**: flagged per field, repair attempted for
  matching, verdict still concluded from intact fields; damaged hits are
  queued at medium priority.
- **Empty source / zero retrieved**: reported as a real zero (a finding
  about the query or source), never imputed.
- **Contract field cannot be filled**: present as null, listed in
  `unfilled_contract_fields` with the reason, status `partial`, named in
  `MISSING:`.
- **Unreadable input file**: named in `status_notes`, pipeline continues
  on the readable materials.

## Configuration

Knobs live in the materials, not in hand-edited drafts: per-source
`fields_searched`, `date_range`, `languages`; query `blocks` (or
`concept_blocks`), `exclusions`, verbatim query strings; reference items
with `status`, `inclusion_reason`, `provenance`, `indexed_in`. Identity
thresholds (assign ≥70, weak ≥50) and ablation costs are constants in
`replay.py`/`ablate.py`, echoed in every output's reproducibility block
with the input hash. Corrections at run time go only through the one flat
review file (`review_flat.json`, query corrections under its reserved
`__query__` key); `audit_draft.json` is a read-only draft that build
re-drafts. Changing thresholds means changing the script version and
re-reporting.

## Hard rules

- No denominator derived from the search's own results; the reference set
  is frozen and versioned before coverage is computed.
- No reference item without a concluded status: hit, missed-with-cause,
  or excluded-from-denominator with reason — exactly one each, always
  counted; conservation (hits + misses = eligible) is machine-checked.
- No cause without its ablation flip (or named structural evidence);
  `not_replayable`/`corpus_absent` with an evidence-needed list beats a
  confident guess.
- No repair claimed without replay-measured gain on the full corpus,
  cost included; residual omission always stated with causes.
- No identity rescue for items with an independent record; weak/collision
  candidates are concluded missed and adjudicated only via audited flips.
- No fabricated records, hit counts, indexing, or query text; missing
  years stay missing (`cannot_judge`), mojibake stays flagged.
- Verdict flips and query corrections go only through the one flat review
  file; replaced conclusions and applied overrides stay in the audit
  trail. `SELF_CHECK: PASS` and `VERIFY: PASS` before delivery as
  `completed`.
