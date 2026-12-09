# Self-test — slot-smith-paper-writing (zhouxi line, challenge-308a6fdc)

All sample materials are constructed for this self-test (a fictional
community-hypertension cohort study). They are illustrative only and
are not case answers. Outputs below are real runs of
`scripts/driver.py` and `sample/selftest.py` (stdlib only, Python 3).

## Three differences from the sibling (second-line) package

The sibling package (`paper-writing/`, v4 = 67.0, v5 scoring) mines
materials into a manifest + evidence index + claim ledger, generates
the draft from the ledger, and gates delivery with a pattern checker
plus an in-place repair loop. This package is a different work on all
three axes:

1. **Core method / angle — atom-and-slot assembly with a backward
   audit, vs ledger generation with forward pattern checking.**
   Materials become *typed evidence atoms* (value registry, outcome
   atoms ranked primary-first with nulls retained, citation atoms
   bound to evidence with polarity verdicts, method/limitation/
   declaration atoms), each carrying a concluded verdict. The
   manuscript is assembled by filling rhetorical slots in declared
   order, printing numbers only from the registry and citations only
   on evidence-bound sentences. Verification then runs *backwards*:
   the audit independently re-extracts every number, citation and
   outcome from the delivered text and requires each to resolve to
   an atom. Defect classes are removed by construction (sections
   cannot be inserted out of order because slots are emitted in
   order; numbers cannot drift because they are printed from one
   registry; citations cannot decorate because unbound references
   stay uncited with a recorded reason), and the audit proves it on
   the delivered text rather than trusting the generator.
2. **Code structure — four modules split by pipeline direction.**
   `atoms.py` (extraction: registry, references, citation binding,
   design/strength, declarations, mojibake quarantine),
   `assemble.py` (slot filling + token-level safe fixes for agent
   prose), `audit.py` (backward re-extraction audit), `driver.py`
   (provisional-first `--auto`, one-flat-file `build`, independent
   `verify`, dynamic contract filling). The sibling's split
   (mine / check / driver with a repair loop that splices repairs
   into the draft) is not reused: here repairs are single-pass token
   substitutions scoped by label+group anchoring, and the audit is
   a separate re-extraction, not a re-run of the generator's checks.
3. **Sample data — Chinese observational cohort with different
   traps.** Fictional community-hypertension follow-up study
   (protocol + CSV results + BibTeX + notes + a UTF-8-mojibake
   file), author–year citations, 11 required sections including
   four declarations. Planted traps differ from the sibling's
   photocatalyst sample: sample-size conflict across two prose
   sources (468 vs 486), a null secondary outcome that must survive
   into the abstract, a material sentence contradicting its bound
   reference's null evidence, a caption number (62.9%) unsupported
   by its table (62.4%), a mojibake file carrying a fake 99.9%, and
   Chinese author–year traps （陈等（2021） vs year prose 于（2023）年）.

Design choices that avoid the sibling v5 defect classes at the
source: citation contradiction is a polarity verdict on the atom
before assembly (the manuscript never contains the contradicted
claim); decorative-citation checks have no number exemption (a
number only supports a citation if it appears in the bound
evidence); Chinese author–year parsing is surname-anchored with
prose-year exclusion; one canonicalization function serves both
section requirements and headings, so Chinese gates cannot silently
miss; sections are emitted in declared order from a slot list, so
there is no insertion step to misplace; numeric repair is
single-pass token substitution scoped by label+group (no stale
offsets); null outcomes are atoms with a coverage gate, so they
cannot be dropped silently.

## Sample run (lazy path, one command)

```
python3 scripts/driver.py --auto --case /tmp/pw/input/case.json \
  --task /tmp/pw/input/task.md --input-dir /tmp/pw/input \
  --out /tmp/pw/output --work /tmp/pw/work
```

Real output:

```
status: partial
audit: errors=0 warnings=1 placeholders=1
MISSING (4):
  MISSING title — no title in materials; working title generated...
  MISSING quantity conflict Q1 — materials disagree on sample size
    (468 vs 486); both values reported, author adjudicates via
    fill.json key adjudicate:Q1
  MISSING declaration data_availability — no strong-pattern
    declaration in materials; author placeholder kept
  MISSING uncited reference li2019 — not bound to any
    content-bearing sentence; left uncited rather than decoratively
    cited
  UNFILLED journal_submission_id — no honest source... left null
verify: PASS (status=partial)
```

Key numbers from the delivered set (`sample/result.json`,
`sample/manuscript.md`): 13 registry quantities, 2 derived values
（血压达标率 relative change 29.73%, recomputed 29.7297 from
62.4/48.1; 住院率 −8.89%); abstract and Results carry identical
primary numbers （干预组 62.4% vs 对照组 48.1%, p = 0.002); the null
outcome is retained in abstract, results and conclusion as
未见显著差异（p = 0.42）; the Wang citation carries the evidence
wording ("随访管理组与对照组住院率未见显著差异（p = 0.42）(Wang
et al., 2020)"), not the material's contradicted claim, with a
`citation_contradiction_replaced` change record; Table 1's caption
was regenerated from registry supports (62.4%/48.1%, the planted
62.9% gone) with a `caption_regenerated` record; the mojibake
file's 99.9% and 777 appear nowhere in the manuscript and its
coverage verdict is `excluded` (encoding damage); ethics/funding/
conflicts declarations were mined from strong patterns, data
availability stays an honest placeholder. Contract fields given in
Chinese （目标产物/事实与来源映射/版本与边界/待核清单） are all
filled; `journal_submission_id` is null with a recorded reason.

Complete-the-draft layout (the sample manuscript also placed in
/input beside the materials), same command, real output:

```
status: partial
audit: errors=0 warnings=2 placeholders=2
MISSING (3):
  MISSING title — no title in materials; working title generated...
  MISSING quantity conflict Q1 — materials disagree on sample size
    (468 vs 486); both values reported, author adjudicates via
    fill.json key adjudicate:Q1
  MISSING uncited reference li2019 — not bound to any
    content-bearing sentence; left uncited rather than decoratively
    cited
  UNFILLED journal_submission_id — no honest source... left null
```

Results carries 干预组住院率为8.2% and 对照组住院率为9% as findings
(they agree with the results table), one regenerated Table 1
caption, and no `outcome_not_reported` findings; the honest partial
is the same title/sample-size/uncited-reference set as the flat
layout.

## Self-test suite (`python3 sample/selftest.py`)

Real run: **66 passed, 0 failed.**

- T1–T2 lazy path: contract complete (incl. Chinese-named fields),
  honest null, audit errors=0, derived 29.73% matches recomputation,
  abstract=results numbers.
- T3–T5 traps: null outcome retained with no absence overclaim;
  conflict surfaced with both values + disagreement note; mojibake
  quarantined (fake numbers absent, verdict concluded).
- T6–T8 citations/caption: 于（2023）年 not flagged, 陈等（2021）
  resolved; contradicted claim replaced by evidence wording and
  recorded; caption regenerated and recorded.
- T9 agent-prose defects planted through the one flat fill file
  (wrong number 62.9, phantom `[zhao2099]`, causal 导致， decorative
  citation with a stray year number): build substitutes 62.4 with
  surrounding text intact ("为62.4%，对照组为48.1%"), removes the
  phantom token, softens the causal verb, and the audit flags the
  decorative citation despite the stray number; every fix is in
  `change_records`.
- T10 adjudication: `adjudicate:Q1 = 486` clears the conflict
  MISSING and the audit stays at 0 errors.
- T11 audit unit checks on planted variants: missing section,
  dropped null outcome, section disorder, significance misreport,
  citation contradiction, numeric mismatch, and a sourceless
  property assertion are each caught by name.
- T12–T16: two runs byte-identical; platform layout (skill under
  `skills/weekly-skill`, fresh shells, cwd `/`) auto + verify PASS;
  tampering with the delivered manuscript makes verify FAIL;
  empty-materials run still delivers a complete-contract honest
  partial; an English RCT case runs with 0 audit errors and its
  numbers present.
- T17 existing manuscript in /input (complete-the-draft layout):
  with materials plus the sample manuscript in the input directory,
  the lazy path ends at audit errors=0 and both hospitalization
  outcomes （干预组住院率为8.2% / 对照组住院率为9%) are reported in
  Results; combined-sentence group values are not misregistered as
  conflicts, Table 1 is captioned once with the planted 62.9% gone,
  and the reported 29.73% relative change is verified against
  recomputation. Draft-only input (no materials) concludes every
  outcome as an unverified draft claim （草稿主张/待核实） with the
  conclusion withheld, still errors=0. A conflicting draft
  （住院率 11.5% vs material 8.2%, relative change 35.00% vs
  recomputed 29.73%) is dual-reported with disagreement notes and
  stays errors=0, including after adjudication to 8.2. Audit-strength
  locks: deleting a reported draft outcome still raises
  `outcome_not_reported`, and stripping the draft-claim disposition
  markers raises `draft_claim_unmarked`.

## Defects found by the self-test during development (fixed)

- Sentence splitting broke on decimal points (62.4 → "62." + "4")
  and on "et al." — both now protected; this was the root cause of
  most first-run audit noise (64 errors → 0 after the fix class).
- Distinct p-values collapsed into one registry quantity and the
  second was misreported as a conflict; p quantities are now keyed
  per comparison.
- CSV p-values living in the row label were missed; data rows were
  initially pasted as prose sentences — now only p-rows become
  sentences and data flows through the registry.
- A reference-list parser initially turned an in-text citation
  sentence into a bogus reference entry; author-segment guards now
  reject sentence-like "authors".
- Numeric safe-fixes initially claimed numbers via shared topic
  words and corrupted an unrelated sentence; substitution now
  requires the quantity's label (and group cue) in the sentence.
- Polarity judged "显著降低（p = 0.42）" as null because the
  p-value rule ran first; explicit significance wording is now a
  positive claim, which is exactly the contradiction shape.
- A caption line merged with the following ethics sentence and the
  merged sentence was skipped as a caption; captions and headings
  are now stripped from prose before sentence splitting.
- Existing-draft layout (manuscript in /input beside the materials)
  ended the lazy path with two `outcome_not_reported` ERRORs on the
  draft's hospitalization sentences. Root causes, all fixed: the
  audit's outcome-coverage test counted whole CJK runs as keywords,
  so a short outcome sentence （干预组住院率为8.2%。) could never reach
  its two-keyword threshold even when reported verbatim — coverage is
  now content-based (the atom's numbers plus label bigrams in one
  Results sentence, adjudicated values accepted); the audit's number
  scanner treated any digit after a CJK character as part of an
  identifier, blinding it to most reported quantities — only ASCII
  letters now mark identifiers; quantity extraction attributed every
  number in a combined sentence to the first group cue and kept
  group/verb fragments in labels, so draft values misregistered as
  conflicts under garbage labels — numbers now take the last group
  cue before them and a clause-normalized label, so draft and table
  values merge into one registry quantity, material values outrank
  draft values as the registry primary, and reported relative
  changes register as derived claims verified by recomputation.
  Outcome atoms now carry a support classification (registry /
  conflict / draft_claim): consistent values print as findings,
  conflicts dual-report both values with a disagreement note in the
  same sentence, and draft-only outcomes conclude in Results as
  unverified draft claims with a checklist item — never printed as
  findings and never left unreported. Duplicate Table 1 captions
  from draft + protocol merge into one figure whose unsupported
  number still triggers caption regeneration. Locked by T17.

## Honest boundaries

- Extraction is pattern-based; figure-image numbers are registered
  not OCR'd, scanned PDFs without text streams yield an excluded
  verdict, and unusual phrasings can be missed — coverage
  reconciliation and MISSING items surface the gaps.
- Citation support beyond binding/polarity/overlap (and all
  cross-language support) remains a reading judgment for the
  agent's Step 2; contradiction detection catches significant-vs-
  null shapes, not paraphrased contradictions.
- The audit verifies consistency with the registry, not the truth
  of the materials; a mis-typed source value passes, with
  conflicts named for human verification.
- Generated prose is an evidence-bound scaffold — structurally
  complete and audit-clean, stylistically plain. The flat-file
  rewrite is where voice is won, and it is re-audited, so quality
  work cannot reintroduce drift.
