---
name: evidence-card-tournament-screening
description: Screen and rank a candidate literature set by evidence cards and a pairwise tournament instead of a single composite score — build a quoted, polarity-aware evidence card per record (population/intervention/outcome/design slots with the exact supporting sentence, negated evidence marked as negated, missing slots marked cannot-judge), dedup by bibliographic fingerprint (canonical DOI + title shingles + first author + year, so preprint/published pairs merge once), conclude every record's verdict from its card (borderline records get a concluded provisional verdict in an uncertainty queue, never an undecided bucket), rank the included set by head-to-head pairwise comparison on card dimensions aggregated with a Bradley-Terry rating, and report the naive title-keyword seed order next to the tournament order so every displacement, false include and missed include is checkable. Use when a candidate set must be screened reproducibly and the ranking must be defensible pair by pair, not just score by score.
---

# 文献筛选与智能排序 — Evidence Cards + Pairwise Tournament

## Do this first — the whole mandatory path (2 commands + 1 flat file)

The skill is installed at `/skills/weekly-skill`. Always call the script by
that absolute path; your working directory will not contain it.

**Step 1 — one command runs everything and writes a complete product set.**

```bash
python3 /skills/weekly-skill/screen_tourney.py --auto --input-dir /input --work-dir /app/work --out-dir /app/output
```

This scans `/input` (`case.json`, `task.md`, candidate records in
JSON/JSONL/CSV/TSV with English or Chinese headers), drafts
`/app/work/criteria.json` — a script-generated **read-only draft** (dimension
facets with bilingual concept expansion; standards stated in the task text —
exclude animal/in-vitro/editorial, year bounds, top-k — transcribed into
rules quoting their source sentence). Read it to check the standard; never
edit it (build re-drafts the base and ignores hand edits to it — corrections
go through `review_flat.json`, Step 2). It then fingerprints and dedups the
records, builds an evidence card per
record, concludes a verdict for **every** record, runs the pairwise
tournament, and writes the full product set to `/app/output/`
(`result.json` with `case_id` and every `output_contract` field,
`ranked_records.json`, `excluded_records.json`, `evidence_cards.json`,
`tournament.json`, `flow_counts.json`, `evidence_ledger.md`). It prints a
`MISSING:` line naming the review-queue ids and any unfilled contract
fields, plus `SELF_CHECK: PASS/FAIL`. After this step the deliverable is
already complete: queue entries carry concluded provisional verdicts, not
blanks.

**Step 2 — review only the queue, by editing ONE flat file:
`/app/work/review_flat.json`. That is the only file you ever edit.**

Open `/app/work/review.md` (queue ordered by priority) and read
`/app/work/criteria.json` to sanity-check the drafted standard against the
case's labeling standard — facets, rules, threshold, `top_k`. `criteria.json`
is a script-generated read-only draft: **do not edit it**, and never edit
output JSON. Both kinds of correction go into the one flat file
`review_flat.json`, a flat `{"<record_id>": "include"|"exclude"}` map
prefilled with the current verdicts plus one reserved key:

- **Verdict flip**: for queue records where the provided materials settle
  the verdict, flip that record's value. Read the record's evidence card
  first: slot quotes show exactly which sentence supports or negates each
  dimension. If the materials do not settle it, leave the concluded
  provisional verdict standing.
- **Standards correction**: if the draft misreads the standard, put the
  correction in the reserved `"__criteria__"` object in that same file —
  e.g. `{"__criteria__": {"top_k": 3, "threshold": 0.4,
  "facet_keywords": {"intervention": ["chatbot", "conversational agent"]},
  "facet_keywords_add": {"population": ["older adults"]},
  "rules_remove": ["E-year"],
  "rules_add": [{"id": "E-confabs", "kind": "exclude", "hard": true,
  "description": "exclude conference abstracts",
  "condition": {"keywords": ["conference abstract"]}}]}, "Z13": "include"}`.
  Supported fields are exactly what the engine reads: `threshold`, `margin`,
  `top_k`, `recency_matters`, `reference_year`, `facet_keywords` (replace a
  facet's keywords), `facet_keywords_add`, `facet_weights`, `facet_core`,
  `facets` (full replacement), `rules` (full replacement), `rules_add`,
  `rules_remove`. Anything else is audited as ignored, never silently
  applied.

**Step 3 — build applies flips and re-checks.**

```bash
python3 /skills/weekly-skill/screen_tourney.py build --input-dir /input --work-dir /app/work --out-dir /app/output
python3 /skills/weekly-skill/screen_tourney.py verify /app/output/result.json
```

Build re-drafts the base criteria (so `criteria.json` stays a read-only
draft), applies your `__criteria__` override and your flips, and re-runs
the pipeline. Each flip keeps an audit trail (replaced decision + reason
code) and each standards override is recorded in
`result.json: criteria_override_audit` (field, replaced value, new value)
with a `CRITERIA_OVERRIDE:` line printed; the effective criteria hash
changes accordingly, so the correction is as checkable as a flip. Build
then prints `MISSING:` again and verifies.
Deliver when `SELF_CHECK: PASS` and verify prints `VERIFY: PASS`. Status
is `completed` only then and with no unfilled contract field; otherwise
`partial` with the limits named — never paper over it. At most 2 extra
flip/build rounds.

That is the whole path. Everything below is reference.

## Runtime contract

- Inputs: `/input/case.json` and `task.md`, plus the candidate records and
  any materials the case provides. Read the actual files; never infer
  record content from labels or filenames.
- Outputs under `/app/output/`: `result.json` (`case_id` + every
  `output_contract` field verbatim; unfillable fields are present as null,
  listed in `unfilled_contract_fields`, and force status `partial`), plus
  the artifact files named in Step 1. Canonical English artifact keys are
  also present in `result.json` whatever language the contract uses.
- The engine is three Python-3 standard-library modules:
  `evidcard.py` (fingerprint dedup + evidence-card extraction),
  `tournament.py` (pairwise comparison + Bradley-Terry rating),
  `screen_tourney.py` (criteria drafting, card verdicts, uncertainty
  queue, contract filling, CLI). Run them; do not hand-simulate the
  arithmetic.
- Never fabricate records, abstracts, scores or full-text findings.
  Missing metadata is reported as missing (a missing year is never
  inferred; its source is stated per record).
- Budget: 64 requests / 900 s. The mechanical pass is two script runs;
  spend the rest on Step 2.

## How a verdict is concluded (evidence-card ladder)

1. **Fingerprint dedup**: canonical DOI (resolver prefixes stripped), else
   title-shingle Jaccard ≥ 0.85 (Latin tokens + CJK bigrams) + same first
   author + year within 1. Canonical per cluster: published over preprint,
   then richer metadata. Cluster metadata conflicts are listed, never
   silently resolved. Malformed rows (missing title, non-object, duplicate
   id) are counted and named, never dropped, never a crash.
2. **Evidence card**: one slot per facet dimension. Each slot quotes the
   strongest supporting sentence and records polarity — `present`,
   `negated`, `absent`, or `cannot_judge` (e.g. abstract missing).
   Matching is word-boundary and polarity-aware in both directions:
   "without a chatbot" is negated intervention evidence; "smoking
   cessation was not an outcome" is a negated outcome (post-posed
   negation); the animal keyword "rat" does not fire inside "quit rate"
   or "abstinence rates". Slot strength: multi-sentence abstract evidence
   1.0, single abstract sentence 0.75, title-only 0.6 — a title hit is
   weaker than studied evidence, by design. The card also carries design
   (stated or inferred with its signal quoted), sample size, an
   effect-reporting quote (%, CI, p, OR/RR/HR), missing fields, and
   encoding-damage flags. Card completeness counts title-only slots at
   half weight.
3. **Directness** = facet-weighted slot strength (population 0.30 /
   intervention 0.35 / outcome 0.20 / design 0.15 by default). Grades:
   `direct` (all core slots present and directness ≥ 0.55), `indirect`
   (≥ 0.25), `none`.
4. **Verdict ladder** (first match wins; every record exits concluded):
   hard exclusion rule → negated core slot (concluded exclude, tier
   `background_comparator` — a no-intervention study is comparator
   evidence, not intervention evidence) → negated outcome slot →
   include-rule not met → soft (metadata) exclusion → missing abstract
   (concluded from the title card, provisional) → core-slot gap →
   directness margin band (±0.08 of the 0.35 threshold, provisional lean)
   → directness threshold. Provisional verdicts enter the ranking flagged
   and join the uncertainty queue with two-sided evidence and the exact
   evidence that would change them.
5. **Tiers**: `core_evidence` (confirmed include, direct, design strength
   ≥ 0.85, no encoding damage), `supporting`, `pending_review`
   (provisional includes), `background_comparator`, `excluded`.
6. **Recall audit**: excluded records that are direct, soft-excluded, or
   directness ≥ 0.55 are listed with the excluding criterion and what
   would change the call — a year window burying a landmark paper is
   surfaced, not hidden.
7. **Conservation**: `identified = unprocessable + duplicates + after_dedup`,
   `after_dedup = included + excluded`, primary exclusion reasons sum to
   the excluded count. `verify` recomputes all of it from the numbers.

## How the ranking is produced (pairwise tournament)

Included records are **not** ordered by one composite score. Every pair
meets head-to-head on the card dimensions — directness (0.40), design
strength (0.25), card completeness (0.15), effect reporting (0.10),
sample size (0.05), recency (0.05, neutral unless the question asks for
currency). A pair's margin is the weighted dimension difference; |margin|
≤ 0.03 is a draw. A dimension missing on either side (no sample size, no
year) is neutral in that pair, never scored as zero — a meta-analysis
without a participant count is not a tiny study. Wins/draws feed a
Bradley-Terry rating (MM iteration, +0.5 smoothing); the rating order is
the ranking. Tie-break chain: rating → wins → directness → record id.

The naive title-keyword order is computed as the **seed** and reported
next to the tournament order: per-record seed displacement, upsets (a
lower seed beating a higher seed head-to-head, with margin), seed false
includes in the top-k, and seed missed includes (relevant records the
title order buries). Robustness: each dimension weight perturbed ±0.1
(8 runs) — per-record rank ranges, top-k Jaccard, boundary records named.
Agreement is measured against this pipeline's card verdicts, honestly not
against gold labels, which the case does not supply.

## Worked example (bundled sample, runs verbatim)

```bash
cd /skills/weekly-skill
python3 screen_tourney.py run --case sample/case.json --records sample/records.json --criteria sample/criteria.json --out-dir /tmp/zx_out
python3 screen_tourney.py verify /tmp/zx_out/result.json
python3 sample/selftest.py
```

`sample/records.json`: 15 synthetic records on "Do chatbot interventions
improve smoking cessation rates in adult smokers?" with planted traps.
Verified outcome: 15 identified → 1 unprocessable (Z15, missing title) →
2 fingerprint duplicates (Z02 DOI-resolver variant and Z04 medRxiv
preprint merged into Z01) → 12 screened → 6 included, 6 excluded, 4
concluded provisionally. Tournament order: Z01, Z07, Z03 (mutually drawn,
rating 3.817 each, 3-0-2 — separated only by the tie-break chain), Z11,
Z12, Z08. Z07 (abstract-only RCT, no title keyword) moves from seed rank
12 to tournament rank 2 — the seed's missed include, named with its card
evidence. Z05 (cooking-chatbot title trap) and Z06 ("without a chatbot"
comparator) are concluded excludes via negated core slots; Z14 (alcohol
study) via negated outcome; Z13 (2013 landmark) is year-excluded and
named in the recall audit; Z12 (encoding-damaged abstract, missing year)
is included as supporting and queued at high priority. Primary exclusion
reasons {negated_core_slot: 2, hard_exclusion:E-editorial: 1,
hard_exclusion:E-animal: 1, soft_exclusion:E-year: 1, outcome_negated: 1}
sum to 6. `SELF_CHECK: PASS`, `VERIFY: PASS`. `sample/selftest.py` runs
51 planted-truth checks (polarity/substring units, sample verdicts,
Chinese lazy path with bilingual cards and transcribed standards,
flat-file flip adjudication, `__criteria__` override paths — top_k and
rules_remove taking effect with audit trail, hand-edited `criteria.json`
ignored as a read-only draft — empty input, platform-layout run from a
foreign cwd, failure fallback, verify tamper detection, determinism).

## Failure handling

- **Script run fails**: a field-complete `partial` result.json is written
  with the error named; fix the input and re-run, else deliver that
  partial with limits stated.
- **No records found by `--auto`**: outputs are still written (empty,
  reconciled counts); check the `/input` listing and convert manually if
  records live in an unusual file.
- **Missing abstract**: verdict concluded from the title card, provisional,
  queued with "the missing abstract" as the confirming evidence. Never
  score a title-only card as if it were abstract evidence (completeness
  counts it at half weight).
- **Missing year/DOI/type**: year rules return `cannot_judge` for that
  record; type is inferred from title/abstract signals with the signal
  quoted (`design_source: inferred`), never presented as stated metadata.
- **Encoding-damaged text** (replacement characters): flagged per field on
  the card, uncertainty raised, core-evidence tier withheld; the verdict
  is still concluded from the intact fields.
- **Negated core slot**: concluded exclude as `background_comparator`;
  flip it in only via the flat file with the materials showing the slot
  actually applies.
- **Empty set / all excluded**: deliver flow counts and reasons; state
  plainly that nothing met the criteria. Never relax criteria to
  manufacture inclusions.
- **Contract field cannot be filled**: present as null, listed in
  `unfilled_contract_fields`, status `partial`, named in `MISSING:`.
- **Permission/interface problems** in provided materials: report what
  could not be read and which verdicts it affects.

## Configuration

All knobs live in the criteria: facets (dimension, bilingual keywords,
core flag, weight), include/exclude rules (keyword/type/year conditions,
hard flag, source quote), directness threshold and margin, `top_k`,
recency flag and reference year. Tournament dimension weights and the draw
margin are constants in `tournament.py`, stated in every output. The engine
stays fixed; the criteria are corrected only through the `__criteria__`
reserved key of the one flat review file (Step 2) — `/app/work/criteria.json`
is the script-generated read-only draft of those criteria and is never
hand-edited. `--auto` drafts criteria from the case; `sample/criteria.json`
is a worked example for the explicit `run` mode. The effective criteria
hash is written into every output: any `__criteria__` correction produces a
different hash and a `criteria_override_audit` row per changed field, which
is the audit trail for the standard actually applied.

## Hard rules

- No verdict without an evidence card: quoted slot evidence (or its named
  absence), polarity, and a reason code.
- No record left undecided: borderline means a concluded provisional
  verdict + confidence + two-sided evidence + confirming evidence in the
  uncertainty queue.
- Ranking is pairwise-defensible: every adjacent order can be traced to
  head-to-head margins in `tournament.json`; seed displacement is reported,
  never hidden.
- No fabricated records, abstracts, metadata or full-text claims; inferred
  designs quote their signal; missing years stay missing.
- Flow counts reconcile and `verify` passes before delivery as
  `completed`; verdict flips and standards corrections go only through the
  one flat review file (`review_flat.json`, corrections under its reserved
  `__criteria__` key), with the replaced verdict and every overridden
  criteria field kept in the audit trail. `criteria.json` is read-only.
