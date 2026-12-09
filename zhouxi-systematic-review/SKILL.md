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

This scans `/input` recursively (`case.json`, `task.md`, candidate records in
JSON/JSONL/CSV/TSV/RIS/BibTeX/NBIB with English or Chinese headers — UTF-8,
UTF-8-BOM and GBK-family encodings all read, quoted multi-line CSV fields
intact, one damaged JSONL line counted unprocessable instead of killing its
file; a file that cannot be decoded or parsed is named in `MISSING:` and the
ingest report, never silently dropped — or records embedded in
`case.json`), drafts an executable PEO protocol (concept blocks with
bilingual core/expanded vocabularies; standards stated in the task text —
year bounds and ranges, exclude review/lab/animal/editorial, language
limits, design-inclusion restrictions such as "仅纳入随机对照试验"/"RCTs only"
(only an explicit restriction transcribes — a task merely listing eligible
designs, "纳入随机对照试验和队列研究", restricts nothing), and population
restrictions such as adults-only/children-only — transcribed
into hard rules quoting their source sentence) at
`/app/work/protocol_draft.json`, deduplicates by bibliographic fingerprint,
screens every record twice (Screener A strict-literal, Screener B
concept-expanded; Cohen's kappa reported), applies full-text predicates,
extracts anchored evidence with parsed effect estimates (measure, estimate,
CI, p, CI-crosses-null), appraises on the points rubric, synthesizes by SWiM
direction harvest with quantified heterogeneity (direction consistency,
effect ranges per measure family, tier A/B CI-crossing-null count, total
sample size, bias concerns), audits seed recall and concept-block coverage,
and writes the full product set to `/app/output/` (`result.json` with
`case_id` and every `output_contract` field, `protocol.json`,
`screening_ledger.json`, `flow.json`, `extraction_table.json`,
`appraisal.json`, `agreement.json`, `synthesis.md`, `report.md`). It prints a `MISSING:` line naming the
adjudication queue, not-retrieved records, lost seeds, unfilled contract
fields, unreadable input files, over-narrow concept blocks and an empty
included set (with the `__protocol__` remedy), plus `SELF_CHECK: PASS/FAIL`.
After this step the deliverable is already complete: every record carries a
concluded verdict — queue entries hold provisional verdicts, not blanks. A
written `result.json` always exits 0 (a failed self-check downgrades status
to `partial` and prints `SELF_CHECK: FAIL`); only `verify` failures and
guard refusals (mis-pointed `--input-dir`/`--case` against an existing good
result, which is left byte-identical) exit non-zero.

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
replaced decision in `change_record` (flips naming unknown records or
carrying invalid values are audited as ignored; a malformed flat file is
named in `MISSING:` and its adjudications are NOT applied; re-running
`--auto` preserves an edited flat file instead of overwriting it). `verify`
recomputes the whole review into a temporary directory — it never writes
to `/app/output` — and cross-checks the stored result against the
recomputation (flow, included/excluded lists, per-record verdicts and
reasons, kappa, conflicts, appraisal tiers, extraction directions,
synthesis text, every contract field) plus the artifact files against
`result.json`; any tampered or stale count or conclusion fails. Deliver
`/app/output/result.json` plus the artifacts.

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
   corroborated against the corpus. The lexicon counts as covering the
   question only on an exposure hit or hits in two facets — a single
   shared outcome word (e.g. "temperature" in a fever-trial question)
   must not trigger the whole domain vocabulary. Outside the lexicon
   domain the question is drafted facet by facet: outcome concepts
   named in the question (mortality, pain, length of stay, …) bring
   their full bilingual vocabularies into the outcome facet,
   population concepts into the setting facet, and the remaining
   content words seed the exposure facet (with bilingual intervention
   synonyms as expanded terms, so a Chinese record of an English
   question reaches the disagreement queue instead of being silently
   excluded); the strict screener then requires ≥2 distinct exposure
   terms (or a title hit) while the expanded screener accepts one, so
   vocabulary sensitivity still surfaces as disagreements; the agent
   corrects via `__protocol__`. Task-stated standards (year bounds and
   ranges such as 2010年至2024年 / from 2010 to 2024, type and language
   exclusions, design-inclusion restrictions such as RCT-only, and
   population restrictions such as adults-only) become hard rules
   quoting their source sentence; a record whose year or design is
   unverifiable under such a rule is queued, never silently passed or
   excluded, and population rules fire only on sample-describing
   population evidence (title, sample sentence, or stated age range):
   a background mention of children in an adult trial queues for
   adjudication instead of auto-excluding, and a study mentioning
   both sides is never auto-excluded. Design detection reads the
   methods text before the abstract, and abstract design signals
   must be self-describing, so a cohort study citing randomized
   trials in its background is not reclassified as randomized. The protocol is hashed; overrides append to an
   audit list (malformed override rules are rejected with an audit
   entry), never overwrite silently.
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
   material must show the outcome actually measured: the measurement
   signal (direction statement including "1.8 °C lower", comparative,
   ratio/CI/p-value, measurement verb such as collected/recorded, or
   a group-contrast numeric report such as "mortality was 8% in the
   intervention group and 11% in the control group") must co-occur
   with the outcome in its own results sentence or in an immediately
   following anaphoric sentence ("Temperature data were collected.
   Values were 2 °C lower.") — a covariate mention ("station
   temperature averaged 31.2 °C") plus an unrelated numeric effect
   about a different subject is context, not a measured outcome. A
   measured null effect such as "no reduction … p=0.62" counts as
   measured, while "temperature was not analysed" does not. The
   setting must also match (evidenced in title, abstract or full
   text): a record whose sample-describing evidence contradicts
   the setting (a children-sample trial under an adult setting, or
   setting evidence that is only ever negated) excludes with
   `E2-setting-mismatch`, but a record merely silent on the
   setting is unverifiable, not ineligible — it is provisionally
   included, queued for adjudication with
   `I-pass2-setting-unverified` and named in the queue, exactly
   like an unverifiable year or design under a hard rule. Outcome
   failure excludes with `E2-…` reasons. Records without retrievable full text
   are concluded `NR-full-text-unavailable` — counted in the flow, listed
   as indeterminable on merits, never left pending and never treated as
   excluded on merits. When NO record in the corpus carries full-text
   material, the abstracts are the whole evidence base and the
   predicates are assessed at abstract level instead (each ledger entry
   labelled `assessment_level: abstract`, the limit named in the
   result) — concluding everything not-retrieved would empty the
   review despite eligible abstracts reporting measured effects.
   Null-effect language never excludes at either pass: "no significant
   effect on temperature" is a measured null result, and excluding
   null studies would bias the synthesis.
6. **Extraction.** Per included study: design (declared or signal-inferred
   with the signal quoted), population, setting/exposure/outcome anchor
   sentences, comparator, sample size (text + numeric `sample_n`),
   effect text as reported, and a parsed structured estimate (measure,
   estimate, CI, p-value, whether the CI crosses the null; a
   difference estimate is parsed only when the numeric belongs to
   the direction statement — "reduced by 1.8 °C" — never from a
   group rate quoted later in the sentence). Direction is read
   clause by clause from the study's own primary outcome family:
   numeric effect clauses outrank qualitative statements, and
   within each tier the primary outcome's clause wins wherever it
   sits in the sentence, so a secondary outcome's direction cannot
   override the primary one in either clause order ("PET fell by
   4.2 °C, and comfort votes increased by 38%" is a comfort
   increase) and baseline percentages ("45% were female") never
   pose as effects; qualitative direction statements ("mortality
   was lower in the intervention group") and explicitly labelled
   group rates ("8% in the intervention group and 11% in the
   control group", or with the arm's own name, "8% in the early
   mobilization group and 11% in the usual care group" — a label
   counts as the comparator only when it names one: control,
   usual care, placebo, standard care, sham) also yield a
   direction, while an unlabelled "11% versus 8%" is never
   guessed at; abstract/results
   restatements of one estimate are deduplicated by numeric
   signature. A negated direction ("mortality was not reduced",
   "no reduction was observed") is extracted as a measured null
   (`no_clear_effect`), never as a missing direction.
   Favourability is judged against the study's own outcome family
   (mortality/LOS/pain decreases and survival/QoL increases are
   favourable; comfort increases are favourable). `not_reported` is
   an explicit value; blanks are defects the self-check flags.
7. **Appraisal.** 8 items × 0/1/2 (design appropriateness, comparator,
   confounding control, outcome measurement, sample reporting, temporal
   coverage, selective-reporting guard, directness), each citing its
   anchor or `not_reported → 0`; total /16 → tier A ≥ 12, B 8–11, C < 8.
8. **SWiM synthesis.** Studies grouped by the outcome they actually
   report (mortality, length of stay, pain, temperature families, … —
   distinct outcomes never share a bucket, so cross-outcome
   "conflicts" cannot be manufactured); direction harvest tallied by
   tier (descriptive only, labelled as such); tier A/B direction
   conflicts produce a conflict matrix naming both sides and the
   explanations to check. Heterogeneity is quantified per outcome
   from the parsed estimates: direction consistency, effect range
   and median per measure family (descriptive, never pooled), the
   share of tier A/B confidence intervals crossing the null, total
   sample size, design/setting spread, and the rubric items most
   often scored 0 as named bias concerns. Certainty per outcome is
   graded from tier mix, direction consistency and volume with
   named reasons; the heterogeneity numbers are reported alongside
   the grade for the reader to weigh but do not move it — threshold
   downgrades (magnitude spread, total-N cut-offs) do not transfer
   across domains (66 monitoring sites are not an imprecise sample);
   protocol outcomes with no included study and missing design
   families are listed as research gaps. Every claim carries its
   study ids and anchors. For outcome families outside the script's
   favourability map, favourability is honestly not judged but clear
   effect directions are still harvested and direction conflicts
   named — never reported as "no clear direction" when directions
   are clear. Effect magnitudes are quoted as reported across
   domains (temperatures, percentages, ratio measures, mean
   differences, common units).
9. **Audits.** Seed-recall: declared known-relevant seeds must survive
   dedup + pass 1; a lost seed names the rule that killed it.
   Concept-block coverage: each PEO block must retrieve ≥ 1 included
   study or be flagged as possibly over-narrow. PRISMA conservation:
   identified = unprocessable + duplicates + screened; screened =
   pass-1 excluded + sought; sought = not-retrieved + assessed; assessed
   = pass-2 excluded + included; exclusion reasons sum exactly. The
   flow product carries a `conservation_recheck` with the numeric
   left/right side of every equation recomputed from the ledger, and
   `verify` recomputes all of it independently.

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
| Counts tampered or stale | `verify` recomputes into a temp dir (never overwriting the deliverable) and fails, naming every mismatched count, verdict, conclusion or artifact |
| Corpus is abstract-only (no full text anywhere) | Pass-2 predicates assessed at abstract level, labelled per record; the limit is named in the result instead of an empty included set |
| Included set empty on a non-empty corpus | `MISSING: empty_included_set` + over-narrow concept blocks named; agent corrects vocabulary/standards via `__protocol__` or confirms the empty set is genuine |
| Input file undecodable/unparseable (e.g. damaged export) | File named in `MISSING:` and `ingest.unreadable_files`; GBK/BOM encodings and nested directories are read, not dropped |
| Flat file malformed or flip mistyped | Named in `MISSING:`/`change_record`; adjudications not silently dropped or half-applied |
| Mis-pointed `--input-dir`/`--case` on a rerun | Guard refuses; the prior good `result.json` stays byte-identical |
| Task restricts designs (RCT-only) or population (adults-only) | Transcribed as hard rules; records clearly outside are excluded with the rule named, records whose design/population is unverifiable are queued with a provisional verdict, never silently passed |
| Record silent on the setting/population | Provisionally included and queued (`I-pass2-setting-unverified`, `setting_unverified` in the ledger pass-2 checks); only contradicting sample evidence excludes (`E2-setting-mismatch`) |
| Multi-database exports (RIS/BibTeX/NBIB/CSV mixed) | All parsed into one schema; a damaged JSONL line is counted unprocessable, quoted multi-line CSV fields survive, unreadable files are named |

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
