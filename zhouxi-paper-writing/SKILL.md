---
name: slot-smith-paper-writing
description: Write or complete an academic manuscript from provided research materials (protocol, results tables, records, references, venue requirements) by assembling typed evidence atoms into rhetorical slots and then auditing the finished draft backwards. Materials are extracted into atoms (quantities in a single value registry with recomputed derived values, outcome atoms ranked primary-first with null results retained, citation atoms bound to their evidence with polarity, method/limitation/declaration atoms), the manuscript is assembled slot by slot in declared section order so every number is printed from the registry and every citation sits only on content its bound evidence supports, and an independent backward audit re-extracts every number, citation and outcome from the delivered text and requires each to resolve back to the materials. Use when drafting a manuscript or manuscript sections from materials, where the main risks are invented or drifted numbers, decorative or contradicted citations, dropped negative results, missing sections, and conclusions stronger than the design earns.
---

# Slot-Smith Paper Writing — 原子组装成稿，反向审计验真

Manuscript defects that cost authors are mechanical: an abstract number
no result supports, a citation whose source says the opposite, a null
secondary outcome quietly dropped, a section inserted in the wrong
place. This skill removes those defect classes by construction and
then proves it: assembly can only print registry values and
evidence-bound citations, and the backward audit trusts nothing the
assembler claims — it re-reads the delivered text and requires every
number, citation and outcome to resolve back to a material atom.

Four working principles, mirroring what reviewers check:

- **写得实 (grounded)**: every number comes from the value registry,
  derived values are recomputed from their inputs, conflicts are
  reported with both values, and null results are first-class content.
- **引得对 (citations earn their place)**: a citation is emitted only
  on a sentence derived from its bound evidence, at the polarity that
  evidence earns; contradicted material claims are replaced by the
  evidence wording and the replacement is recorded.
- **全得起来 (complete)**: sections are emitted from a fixed slot
  list in declared order — a missing section is a bounded statement in
  the right place plus a checklist item, never a misplaced insertion.
- **改得动 (editable)**: the agent improves prose through one flat
  file; the build re-audits every edited number and citation, so
  editing cannot silently reintroduce drift.

## Main path (three steps — do exactly this)

The skill is installed at `/skills/weekly-skill`. Always call the
driver by that absolute path. Never set or rely on shell variables:
each command below is self-contained and works in a fresh shell from
any working directory.

**Step 1 — Run the full pipeline:**

```bash
python3 /skills/weekly-skill/scripts/driver.py --auto --case /input/case.json --task /input/task.md --input-dir /input --out /app/output --work /app/work
```

`--auto` first writes a complete provisional deliverable set (every
`output_contract` field present, so a timed-out run still leaves an
honest partial), then extracts atoms from all materials under
`/input` (text/Markdown, CSV tables, BibTeX and reference lists,
JSON, PDF text streams, DOCX; images registered as figures;
encoding-damaged files quarantined with a concluded verdict),
assembles the manuscript slot by slot, runs the backward audit, and
writes the deliverable set to `/app/output`: `result.json` (every
`output_contract` field filled from the artifacts; fields with no
honest source stay `null` with a recorded reason), `manuscript.md`,
`atoms.json`, `audit_report.json/.md`, `provenance.json` (sentence →
atom/quantity/reference mapping), `coverage.json`,
`review_checklist.md`, and `change_log.md`. It prints the audit
summary and a `MISSING` list — every item already carries its
conclusion and next step. `/app/work/fill.json` is created as the
one flat file you edit in Step 2.

**Step 2 — Improve the prose through the one flat file:**

Read `/app/output/review_checklist.md` and `/app/output/manuscript.md`.
Edit **only** `/app/work/fill.json` (flat keys, no nesting):

- `"title"`: replace the working title.
- `"slot:<section>"`: replace that section's prose with your fluent
  rewrite (e.g. `"slot:discussion"`). Keep every number identical to
  the registry values in `/app/output/atoms.json`, cite only provided
  references, and match claim strength to the design.
- `"adjudicate:<Qid>"`: resolve a quantity conflict to the value the
  materials support (the Qid is named in the MISSING item).

Resolve each MISSING item this way, or leave it: an honest partial
with named gaps is a correct deliverable. Never invent numbers,
references, ethics/grant numbers, or results — author-only items
stay `[AUTHOR: ...]` placeholders.

**Step 3 — Rebuild and verify:**

```bash
python3 /skills/weekly-skill/scripts/driver.py build --case /input/case.json --task /input/task.md --input-dir /input --out /app/output --work /app/work
python3 /skills/weekly-skill/scripts/driver.py verify --case /input/case.json --task /input/task.md --input-dir /input --out /app/output --work /app/work
```

`build` reassembles with your fill file, applies token-level safe
fixes to edited prose (phantom citation tokens removed, numbers that
mismatch the quantity their sentence names substituted with the
registry value, causal verbs softened under non-causal designs —
each fix recorded in `change_records`), re-runs the backward audit,
and prints the updated MISSING list. `verify` independently re-checks
the delivered set: `case_id` matches, every contract field is present
with no silent nulls, the manuscript hash matches, a fresh re-audit
agrees with the recorded summary, and `status: complete` is earned
(zero errors, no unfilled fields, no placeholders, no missing
items). **Do not finish on a verify FAIL** — fix the named cause and
re-run Step 3. If budget runs out, run `build` + `verify` on the
current state: a verified partial beats an unverified "complete".

## Runtime contract

- Inputs: `/input/case.json` (carries `case_id` and
  `output_contract`), `/input/task.md`, and the research materials
  under `/input` (any files; the extractor discovers them).
- Work directory: `/app/work` (atoms snapshot + the one flat
  `fill.json`). Deliverables: `/app/output`.
- `status: complete` is set only when audit errors = 0, every
  contract field is filled, no placeholders remain, no section is
  evidence-empty, and the MISSING list is empty — otherwise
  `partial`, with reasons in `uncertainties`, `missing_items`, and
  `review_checklist.md`. The driver never exits with zero
  deliverables: unreadable case files and pipeline failures still
  produce a provisional honest partial set.
- Contract fields are filled by semantic bucket (manuscript / fact-
  source mapping / consistency / placeholders / uncertainties /
  status / checklist / version-and-boundary / structure / coverage /
  abstract / references, in English or Chinese naming). A field with
  no honest source is `null` plus a reason in
  `unfilled_contract_fields` — never fabricated.

## Method: atoms → slots → backward audit

**Atoms** (`scripts/atoms.py`). Each material sentence or table cell
becomes a typed atom with a verbatim quote, a source location, and a
concluded verdict (`used`, `excluded` with reason, `conflict`,
`contradicted`, `synthesized`):

- *Value registry*: quantities (percentages, p-values per comparison,
  sample sizes, mean±SD, CIs, unit values) keyed by label+unit+group.
  The same label with two values is a conflict — both values are
  reported until adjudicated. Treatment/control percentage pairs
  yield a derived relative change that the audit recomputes.
  Decimal points and abbreviation periods never split sentences, so
  `62.4%` and `(Wang et al., 2020)` survive tokenization intact.
- *Outcome atoms*: sentences carrying p-values or group percentages,
  ranked primary-first (significant before null, then by p). Every
  outcome — including null results — must appear in Results; nulls
  are worded as non-significance with the p-value, never as absence
  of effect, and never dropped. When an existing draft sits in
  /input, each outcome also carries a support classification:
  registry-supported (a material source carries the value; printed
  as a finding), conflict (draft and materials disagree; both
  values dual-reported with a disagreement note), or draft_claim
  (only in the draft, no material registry source; concluded in
  Results as an unverified draft claim with a checklist item, and
  the abstract/discussion/conclusion withhold conclusions from it).
  Numbers take the last group cue before them and a
  clause-normalized label, so a draft sentence and a results table
  register the same quantity; material values outrank draft values
  as the registry primary, and a reported relative change registers
  as a derived claim verified against recomputation.
- *Citation atoms*: citations found in the materials (bracket keys,
  numbered, English and Chinese author–year) bound to reference
  entries. Chinese author–year parsing is surname-anchored: 陈等
  （2021） resolves, year prose like 于（2023）年 is never a citation,
  and Latin surnames with 等 (Wang等（2020）) resolve. Each atom
  carries sentence polarity vs bound-evidence polarity; a mismatch
  marks the atom `contradicted` and assembly uses the evidence
  wording instead of the material's claim.
- *Design & strength*: explicit design statements win, else cue
  scoring; causal wording is allowed only for experimental designs
  without observational signals. Outcomes carry a strength grade
  (causal / associational / null / descriptive) and sentences are
  generated at or below that grade.
- *Declarations*: ethics/funding/conflicts/data-availability are
  `provided` only on strong patterns (approval + committee/number,
  funding + grant/number, explicit no-conflict, access route); weak
  cues become checklist candidates for author confirmation, never
  silently counted as provided.
- *Encoding damage*: files whose text matches UTF-8-mojibake
  patterns are quarantined — no atom is extracted, the verdict and
  reason are recorded, and their numbers can never enter the draft.

**Slots** (`scripts/assemble.py`). The manuscript is emitted from a
fixed slot list in the declared section order (title, abstract,
introduction, methods, results, discussion, conclusion, declarations,
references). Abstract = design + research question + primary result
(same registry values as Results) + retained null outcome +
conclusion. Results opens with the primary comparison (both group
values, recomputed derived change, primary p-value), then one
sentence per outcome, then remaining outcome quantities with group
labels, then figure/table mentions with captions regenerated from
registry supports when the material caption reports an unsupported
number. Citations appear only on sentences derived from bound
citation atoms; references that bind to nothing stay uncited with
the reason recorded — decorative citation is impossible by
construction. Section-name canonicalization uses one function for
both requirements and headings, so a Chinese heading can never
silently miss its gate. Numbers are printed from the registry, so
cross-section drift cannot occur in generated text; agent prose is
repaired by single-pass token substitution (a quantity may only
claim a number in a sentence naming its label and, for grouped
quantities, its group cue), never by offset splicing.

**Backward audit** (`scripts/audit.py`). Independently re-extracts
from the delivered manuscript: every number token must resolve to a
registry value (citation-internal digits, years, figure numbers and
identifier digits like grant numbers are whitelisted by context);
per-quantity cross-section agreement via label+group anchoring;
derived recomputation; outcome coverage including nulls; citation
resolution in both directions, support polarity vs bound evidence
(contradiction is checked regardless of any number in the sentence —
there is no number exemption), decorative-citation detection via
content overlap (CJK bigrams + Latin tokens); causal/absence/
significance wording gates; sourceless property-assertion
inventory; section presence/order/evidence-emptiness; abstract
elements; research-question stated and answered; caption support;
word limit; placeholders. Every finding carries a concluded
disposition — the fix applied, the author action named, or the
honest limitation — never a pending bucket.

## Finding → conclusion table

| Finding | Conclusion / next step |
|---|---|
| `numeric_mismatch` | Manuscript value disagrees with the registry. Build substitutes the registry value at token level; if the registry is wrong, correct the materials and rebuild. |
| `untraceable_number` | Number matches no registry quantity. Remove it, or add its material source and rebuild. |
| `derived_mismatch` | Declared derived value ≠ recomputed formula. Adopt the recomputed value; check input quantities. |
| `conflict_not_surfaced` | Conflicted quantity reported as settled. Report both values with a disagreement note, or adjudicate via `adjudicate:<Qid>`. |
| `outcome_not_reported` | An outcome atom (including a null result or a draft claim) has no concluding Results sentence. Restore it — outcomes are reported and concluded, not dropped. |
| `draft_claim_unmarked` | A draft-only outcome is printed in Results as an established finding. Report it as an unverified draft claim with its missing source named, or back it with a material source. |
| `unresolved_citation` | Citation not in the provided list. Remove it or replace with a provided reference that supports the sentence. Never invent a reference. |
| `citation_support_contradicted` | Sentence polarity contradicts its bound evidence. Replace the claim with the evidence wording or remove the citation. |
| `decorative_citation` / `citation_support_weak` | Citation sits in filler or shares no content with its evidence. Write a content-bearing claim it supports, or leave the reference uncited with the reason recorded. |
| `phantom_reference_entry` / `citation_missing_from_list` | Reference list and citations disagree. Rebuild regenerates the list from cited refs; delete phantom entries. |
| `reference_field_missing` | The materials lack a bibliographic field. Leave it missing and flagged — never reconstruct. |
| `causal_language` | Causal verb under a non-causal design. Rewrite associationally; build softens known causal verbs automatically. |
| `absence_overclaim` | "No effect" without equivalence evidence. Rewrite as non-significance with the p-value. |
| `significance_misreported` | Significance claimed with p ≥ 0.05. Correct the wording or verify the p-value. |
| `unanchored_assertion` | Property assertion with no number/citation anchor. Anchor it to a registry quantity or citation, or remove it. |
| `missing_section` / `section_out_of_order` / `evidence_empty_section` | Required slot absent, misordered, or bounded-only. Assembly emits slots in declared order; supply content via `slot:<section>`. |
| `abstract_no_quantities` / `abstract_no_conclusion` | Abstract lacks the primary numbers or a conclusion. Add them at earned strength; abstract numbers must equal Results. |
| `rq_not_stated` / `rq_not_answered` | Research question missing from introduction/conclusion. State it, then answer it at earned strength. |
| `caption_number_mismatch` / `caption_number_not_supported` | Caption number unsupported. Assembly regenerates captions from registry supports; correct or move the number. |
| `undeclared_figure_table` / `unmentioned_figure_table` | Text cites an undeclared item, or a declared item is never mentioned. Supply the item in the materials or remove the citation; undeclared items are never registered as real. |
| `word_limit` | Over the venue limit. Cut interpretation before results; never cut numbers. |
| `placeholder` | Author-only input (ethics/grant numbers, contributions). The author supplies it; the skill never invents it. |

## Worked example (package sample, runnable verbatim)

The sample is a fictional Chinese community-hypertension cohort study
with planted traps: a sample-size conflict (468 vs 486), a null
secondary outcome (hospitalization, p = 0.42), a material sentence
contradicting its bound reference, a caption reporting 62.9% where
the table says 62.4%, a mojibake file carrying a fake 99.9%, Chinese
author–year traps （陈等（2021） resolves; 于（2023）年 is prose), and
one deliberately unfillable contract field. From the package root:

```bash
mkdir -p /tmp/pw/input /tmp/pw/output /tmp/pw/work
cp sample/case.json sample/task.md /tmp/pw/input/
cp sample/materials/* /tmp/pw/input/
python3 scripts/driver.py --auto --case /tmp/pw/input/case.json --task /tmp/pw/input/task.md --input-dir /tmp/pw/input --out /tmp/pw/output --work /tmp/pw/work
# status: partial — audit errors=0 warnings=1 placeholders=1
# MISSING (4): working title to confirm; sample-size conflict 468 vs
# 486 (both reported, adjudicate:Q1); data-availability declaration
# absent (placeholder kept); li2019 uncited (unbound, not decoratively
# cited). UNFILLED journal_submission_id (honest null).
# Manuscript: 干预组血压达标率为62.4%，对照组为48.1%，相对变化为
# 29.73%（p = 0.002）; null outcome retained as 未见显著差异
# （p = 0.42）; Wang citation carries the evidence wording, not the
# material's contradicted claim; caption regenerated to 62.4%/48.1%;
# mojibake 99.9% absent.

python3 scripts/driver.py verify --case /tmp/pw/input/case.json --task /tmp/pw/input/task.md --input-dir /tmp/pw/input --out /tmp/pw/output --work /tmp/pw/work
# verify: PASS (status=partial)

python3 sample/selftest.py
# 50 passed, 0 failed — lazy-path delivery, derived recomputation,
# null retention, conflict surfacing, mojibake quarantine, ZH citation
# traps, contradiction replacement, caption regeneration, agent-prose
# defects planted through fill.json (wrong number substituted without
# text corruption, phantom citation removed, causal verb softened,
# decorative citation flagged despite a stray number), adjudication,
# audit unit checks (missing section, dropped null, section order,
# significance misreport, citation contradiction, numeric mismatch,
# sourceless assertion), determinism, platform layout from a foreign
# cwd, tamper detection, empty-materials partial fallback, and an
# English RCT case.
```

`sample/result.json` and `sample/manuscript.md` are the sample run's
outputs for inspection (illustrative only, not case answers).

## Failure handling

- **Materials missing or unreadable**: each file is recorded in
  `coverage.json` with its verdict and reason; slots without atoms
  emit bounded statements in declared order and MISSING items name
  the author action. Never fill a gap from general knowledge.
- **Case file unreadable**: the provisional set is still written with
  `case_id: null` and the problem recorded in uncertainties.
- **Output directory unwritable** (exit 2 from the shell): fix
  permissions and re-run; do not hand-write a report.
- **Budget nearly exhausted**: stop resolving MISSING items and run
  `build` + `verify` on the current state. A verified partial with
  honest uncertainties is the correct deliverable.
- **Agent prose that breaks the audit**: build applies the safe
  fixes above and re-audits; anything still failing is an audit
  error in the printed list with its conclusion — fix the fill file
  and rebuild. Assembly output itself passes the audit by
  construction, so a clean lazy run is always available by removing
  the offending slot override.

## Boundaries (honest limits)

- Extraction is pattern-based: quantities phrased unusually, numbers
  that exist only inside figure images (registered, not OCR'd),
  scanned PDFs without a text stream, and implicit definitions can
  be missed. Coverage reconciliation accounts for every material
  file and quantity, and misses surface as MISSING items rather
  than disappearing.
- Citation *support* is machine-audited for evidence binding,
  polarity, and content overlap; semantic support beyond that — and
  all cross-language support — remains a reading judgment for
  Step 2. Contradiction detection is polarity-pattern based over
  the bound evidence (reference note, else title): it catches the
  common significant-vs-null shapes, not paraphrased contradictions.
- The audit verifies consistency with the registry, not the truth
  of the materials: a value mis-typed in a source table will pass.
  Conflicts and low-context quantities are named in the checklist
  so a human verifies transcription where it matters.
- Generated prose is an evidence-bound scaffold: argument structure
  (primary comparison first, nulls retained, literature bound by
  evidence, fact-based limitations) is assembled mechanically, but
  sentence craft is plain. Step 2's rewrite through `fill.json` is
  where voice is won; the scaffold alone already passes the audit,
  so rewriting is quality budget, not correctness budget.
- Language gates are mechanical (verb/polarity/hedge patterns in
  Chinese and English). They catch the common overclaim shapes;
  they do not judge argument quality beyond the atom/slot/audit
  structure. Word counting is English tokens + CJK characters,
  excluding references; venue counters may differ slightly.
- PDF extraction covers FlateDecode text streams (Tj/TJ); DOCX
  covers `word/document.xml` text. Other binary materials are
  recorded with an excluded verdict rather than silently ignored.
