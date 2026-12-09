---
name: eligibility-as-code-systematic-review
description: Run a systematic literature review with eligibility-as-code — compile PEO eligibility criteria into executable predicates, screen every record twice with two independent script screeners (strict-literal vs concept-expanded) reporting Cohen's kappa and a disagreement queue whose entries already carry concluded provisional verdicts, apply full-text predicates (outcome actually measured, setting matches; not-retrieved concluded and counted, never pending), extract evidence by script with a source anchor per value, appraise quality on an 8-item points rubric (0/1/2 per item, tier A/B/C), synthesize with SWiM effect-direction harvest by quality tier plus a conflict matrix and per-outcome certainty (significance vote-counting prohibited), audit the search with seed-recall and concept-block coverage, and keep PRISMA counts mechanically conserved with an independent verify. Use when a review must be re-runnable to the same included set and every inclusion/exclusion must carry a checkable reason, not when a narrative summary suffices.
---

# 系统性文献综述 — Eligibility-as-Code Systematic Review

## Do this first — the whole mandatory path (2 commands + 1 flat file)

The skill is installed at `/skills/weekly-skill`. Always call the script by
that absolute path; your working directory will not contain it.

**Step 1 — one command runs the entire review and writes a complete,
contract-filled product set.**

```bash
python3 /skills/weekly-skill/reviewpipe.py --auto --case /input/case.json --task /input/task.md --input-dir /input --work-dir /app/work --out-dir /app/output
```

This scans `/input` (`case.json`, `task.md`, candidate records in
JSON/JSONL/CSV/TSV with English or Chinese headers, or records embedded in
`case.json`), drafts an executable PEO protocol (concept blocks with
bilingual core/expanded vocabularies; standards stated in the task text —
year bounds, exclude review/lab/animal/editorial, language limits —
transcribed into hard rules quoting their source sentence) at
`/app/work/protocol_draft.json`, deduplicates by bibliographic fingerprint,
screens every record twice (Screener A strict-literal, Screener B
concept-expanded; Cohen's kappa reported), applies full-text predicates,
extracts anchored evidence, appraises on the points rubric, synthesizes by
SWiM direction harvest, audits seed recall and concept-block coverage, and
writes the full product set to `/app/output/` (`result.json` with `case_id`
and every `output_contract` field, `protocol.json`, `screening_ledger.json`,
`flow.json`, `extraction_table.json`, `appraisal.json`, `agreement.json`,
`synthesis.md`, `report.md`). It prints a `MISSING:` line naming the
adjudication queue, not-retrieved records, lost seeds and any unfilled
contract fields, plus `SELF_CHECK: PASS/FAIL`. After this step the
deliverable is already complete: every record carries a concluded verdict —
queue entries hold provisional verdicts, not blanks.

**Step 2 — adjudicate only the queue, by editing ONE flat file:
`/app/work/adjudication_flat.json`. That is the only file you ever edit.**

Open `/app/work/review.md` (queue with both screeners' decisions and facet
evidence anchors) and read `/app/work/protocol_draft.json` to sanity-check
the drafted standard against the case. `protocol_draft.json` is a
script-generated read-only draft: **do not edit it**, and never edit output
JSON. All corrections go into the one flat file:

- **Verdict flip**: change a queue record's value to `"include"` or
  `"exclude"` only when the provided materials settle it. If they do not,
  leave the concluded provisional verdict standing.
- **Standard correction**: put it in the reserved `"__protocol__"` object —
  e.g. `{"__protocol__": {"year_min": 2010, "facet_keywords_add":
  {"exposure": ["rain garden"]}, "rules_remove": ["E-lab"]}}`. Supported
  keys: `facet_keywords`, `facet_keywords_add`, `facet_keywords_remove`,
  `rules_remove`, `rules_add`, `year_min`.
- **Seed declaration**: list known-relevant record ids in `"__seeds__"` so
  the seed-recall audit can test the search blocks.

**Step 3 — rebuild and verify.**

```bash
python3 /skills/weekly-skill/reviewpipe.py build --case /input/case.json --task /input/task.md --input-dir /input --work-dir /app/work --out-dir /app/output
python3 /skills/weekly-skill/reviewpipe.py verify --case /input/case.json --task /input/task.md --input-dir /input --work-dir /app/work --out-dir /app/output
```

`build` re-runs the whole pipeline applying the flat file and records every
replaced decision in `change_record`. `verify` recomputes the PRISMA
conservation equations and kappa independently and fails on any tampered
or stale count. Deliver `/app/output/result.json` plus the artifacts.

## Principle

A systematic review is correct when (1) every included and excluded record
carries a checkable reason produced by a rule declared before screening,
(2) every synthesis claim links back to an extracted value with a source
anchor, and (3) re-running the same inputs reproduces the same included
set. This skill enforces the three mechanically: eligibility is code, not
ad-hoc judgement; screening is duplicated by two independent vocabularies
so vocabulary sensitivity is measured (kappa), not hidden; counts conserve
by construction and are re-derived by `verify`. Five failure modes are
banned by design: criteria drift (rules are drafted before screening and
changed only through the audited `__protocol__` channel), orphan exclusions
(every exclusion names exactly one primary reason code), unanchored claims
(claims are generated from extraction rows and carry their anchors),
quality theatre (appraisal is 8 scored items with anchors, summed to a
tier that visibly weights the synthesis), and significance vote-counting
(synthesis tallies effect *directions* by quality tier under SWiM;
p-values are quoted as reported, never counted).

Material facts, reasoned inferences and indeterminable points are reported
as three distinct classes. A conclusion may not outrun the included
evidence; an empty included set with a documented reproducible screen is a
valid result.

## Runtime contract

- Inputs: `/input/case.json` and `/input/task.md`, plus candidate records
  and any full-text material provided. Read the actual files; never infer
  record content, hit counts or study results from labels or filenames.
- Work under `/app/work`; deliver under `/app/output/` as listed in Step 1.
  `result.json` carries `case_id` and every `output_contract` field;
  contract fields are filled by semantic alias matching (English and
  Chinese names). A field that cannot be filled from real products stays
  `null`, is named in `unfilled_fields`, and downgrades status to
  `partial` — nothing is fabricated to fill a field.
- Honest status always: `completed`, or `partial` with named limits. On
  any unexpected failure the pipeline still writes a contract-complete
  partial result naming the failure. Material missing, judgement
  impossible, and run failure are three different states, reported
  separately.
- The engine is five Python 3 standard-library modules: `records.py`
  (ingest/normalise/dedup), `eligibility.py` (protocol drafting, dual
  screeners, pass-2 predicates, flow), `evidence.py` (extraction, rubric
  appraisal, SWiM synthesis, audits), `contract.py` (result assembly +
  independent verify), `reviewpipe.py` (CLI). The script performs the
  mechanical core — dedup, screening, extraction, counting — itself; the
  agent's judgement enters through the flat file (queue adjudication and
  standard correction) and through checking the conflict matrix anchors.

## How the pipeline works

1. **Ingest.** Rows are normalised into one schema (id/title/abstract/
   authors/year/doi/type/language/source/full_text/methods/results).
   Unprocessable rows (missing title, duplicate id, non-object) are
   counted and named, never crashed on or silently dropped. UTF-8
   mojibake in record text is flagged as encoding damage; the record is
   still screened on its surviving evidence and the damage is named in
   the uncertainty section.
2. **Dedup.** Canonical DOI (resolver prefix and case stripped) exact
   match, else title-token Jaccard ≥ 0.88 + same first-author surname +
   year within 1 — merging preprint/journal pairs and punctuation
   variants. One representative per cluster (journal over preprint, then
   metadata completeness); cluster members stay listed as one evidence
   unit.
3. **Protocol drafting.** PEO facets (setting, exposure, outcome) get
   bilingual core + expanded vocabularies from a built-in lexicon,
   corroborated against the corpus; outside the lexicon domain the
   question's own content words seed the exposure facet and the agent is
   expected to correct via `__protocol__`. Task-stated standards become
   hard rules quoting their source sentence. The protocol is hashed;
   overrides append to an audit list, never overwrite silently.
4. **Dual pass-1 screening.** Screener A counts a facet present only on a
   non-negated CORE-term hit; Screener B also accepts expanded synonyms.
   Matching is word-boundary based ("heat" does not fire inside
   "heather", "green" not inside "greenhouse") and negation-aware
   ("without tree canopy" is negated exposure evidence, excluded as
   background/comparator material, not counted as presence). Hard rules
   fire first. Disagreements enter the adjudication queue with a declared
   tie-break: hard exclusion wins, otherwise provisional include (pass 1
   errs toward retrieval). Cohen's kappa quantifies agreement.
5. **Pass-2 predicates.** Records carrying full_text/methods/results
   material must show the outcome actually measured (outcome terms in
   results with measurement signals) and a matching setting; failure
   excludes with `E2-…` reasons. Records without retrievable full text
   are concluded `NR-full-text-unavailable` — counted in the flow, listed
   as indeterminable on merits, never left pending and never treated as
   excluded on merits.
6. **Extraction.** Per included study: design (declared or signal-inferred
   with the signal quoted), setting/exposure/outcome anchor sentences,
   comparator, sample size, effect text as reported, effect direction
   read from effect-bearing sentences first (a stray "negligible" about a
   secondary contrast cannot override the primary effect), favourability
   judged against the study's own outcome family. `not_reported` is an
   explicit value; blanks are defects the self-check flags.
7. **Appraisal.** 8 items × 0/1/2 (design appropriateness, comparator,
   confounding control, outcome measurement, sample reporting, temporal
   coverage, selective-reporting guard, directness), each citing its
   anchor or `not_reported → 0`; total /16 → tier A ≥ 12, B 8–11, C < 8.
8. **SWiM synthesis.** Studies grouped by outcome; direction harvest
   tallied by tier (descriptive only, labelled as such); tier A/B
   direction conflicts produce a conflict matrix naming both sides and
   the explanations to check; certainty per outcome graded from tier mix,
   consistency and volume with named reasons; protocol outcomes with no
   included study and missing design families are listed as research
   gaps. Every claim carries its study ids and anchors.
9. **Audits.** Seed-recall: declared known-relevant seeds must survive
   dedup + pass 1; a lost seed names the rule that killed it.
   Concept-block coverage: each PEO block must retrieve ≥ 1 included
   study or be flagged as possibly over-narrow. PRISMA conservation:
   identified = unprocessable + duplicates + screened; screened =
   pass-1 excluded + sought; sought = not-retrieved + assessed; assessed
   = pass-2 excluded + included; exclusion reasons sum exactly. `verify`
   recomputes all of it from the ledger.

## Failure handling

| Situation | Handling |
|---|---|
| Corpus empty / search returns nothing | Contract-complete result with zero counts; synthesis states no claim is supported; check concept blocks for over-constraining terms via `__protocol__` |
| Record rows malformed (missing title, duplicate id) | Counted as unprocessable and named in the ingest report; pipeline continues |
| Full text not provided for a sought record | Concluded not-retrieved (`NR-…`), listed under indeterminable; never decided on the abstract alone for pass-2 predicates |
| Encoding damage (mojibake) in record text | Flagged per record, screened on surviving evidence, named in uncertainty; flip via flat file if the damage hid decisive evidence |
| Screeners disagree | Provisional verdict by declared tie-break + queue entry with both decisions and anchors; kappa reported so vocabulary sensitivity is visible |
| Seed record excluded | Seed-recall audit names the killing rule; agent either corrects the standard via `__protocol__` or records the seed as genuinely out of scope |
| Included evidence conflicts | Conflict matrix per outcome; certainty downgraded; agent checks anchors for design/setting/definition explanations before concluding |
| Contract field cannot be filled | Field stays `null`, named in `unfilled_fields`, status `partial`; never fabricated |
| Pipeline exception | Contract-complete partial result naming the exception; `SELF_CHECK: FAIL-PARTIAL` printed |
| Counts tampered or stale | `verify` recomputes from the ledger and fails, naming the mismatched equation |

## Configuration and limits

- The PEO lexicon ships tuned for environment/health-style questions
  (setting/exposure/outcome vocabularies in English and Chinese); for
  other domains the draft falls back to question content words and the
  agent corrects the vocabulary through `__protocol__` — the correction
  path is part of the method, and the seed-recall audit tells you when
  the vocabulary is wrong.
- Screening predicates operate on the provided title/abstract/full-text
  material. Live database searching is out of scope: where the case
  provides a fixed corpus, the search strategy product documents its
  provenance and year bounds exactly as given and does not claim
  live-database coverage.
- Effect magnitudes are quoted as reported with anchors; no
  meta-analytic pooling is performed from text-mined values. SWiM
  direction harvests are descriptive — they show where the evidence
  points and how strong it is, not a pooled estimate.
- Certainty grading follows GRADE-style logic (tier mix, inconsistency,
  imprecision) but is a script heuristic with named reasons, not a
  guideline panel's evidence-to-decision process.
- `sample/` contains a constructed 18-record urban-heat corpus with
  planted traps and a 70-assertion ground-truth self-test
  (`sample/selftest.py`); `self-test.md` records the real runs.
