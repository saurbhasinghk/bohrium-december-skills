---
name: claim-anchored-patent-search
description: Answer patent and technical-literature search questions on two tracks instead of dumping keywords — Track N locates seed patent numbers with a jurisdiction-aware number grammar (publication vs application vs grant roles kept apart, role confusion flagged) and expands along a typed priority graph (shared-priority / PCT-parent / continuation / citation edges with field-level provenance, extended-family clusters with simple-family subsets stated); Track T decomposes a reference claim into elements and gives every candidate record an element-evidence card (per element the strongest quoted sentence with polarity present/negated/absent, word-boundary bilingual matching so 'patch' never fires inside 'dispatch' and 非侵入式 never negates 心电). Legal status is reconstructed as a dated event timeline per record (latest register-tier event decides, aggregator values stay labelled secondary, silence stays unknown), claim versions are diffed element by element, merged-OCR boundaries are retained and never attributed across, and every record exits with a concluded include/exclude verdict — borderline records carry a concluded provisional verdict in an uncertainty queue naming the confirming evidence. Use for novelty search, patent-family and legal-status verification, and topic landscape work where numbers, families, statuses and claim scope must survive re-checking against official registers.
---

# 专利与技术文献检索 — Claim-Anchored Dual-Track Search

## Do this first — the whole mandatory path (2 commands + 1 flat file)

The skill is installed at `/skills/weekly-skill`. Always call the script by
that absolute path; your working directory will not contain it.

**Step 1 — one command runs everything and writes a complete product set.**

```bash
python3 /skills/weekly-skill/patsearch.py --auto --input-dir /input --work-dir /app/work --out-dir /app/output
```

This scans `/input` (`case.json`, `task.md`, record files in
JSON/JSONL/CSV/TSV with English or Chinese headers, text materials and
facsimile PDFs), drafts `/app/work/strategy.json` — a script-generated
**read-only draft** (seed numbers parsed from the case, cutoff/as-of dates
and jurisdictions transcribed with their source, the reference claim split
into elements with bilingual keywords) — then normalizes every record,
audits every number's role, dedups, builds the priority graph and status
timelines, cards every record element by element, concludes a verdict for
**every** record, ranks on both tracks, and writes the full product set to
`/app/output/` (`result.json` with `case_id` and every `output_contract`
field, `ranked_candidates.json`, `excluded_records.json`,
`verdict_cards.json`, `priority_graph.json`, `status_timelines.json`,
`execution_log.json`, `flow_counts.json`, `search_report.md`). It prints a
`MISSING:` line naming the review-queue ids and any unfilled contract
fields, plus `SELF_CHECK: PASS/FAIL`. After this step the deliverable is
already complete: queue entries carry concluded provisional verdicts, not
blanks.

**Step 2 — review only the queue, by editing ONE flat file:
`/app/work/review_flat.json`. That is the only file you ever edit.**

Open `/app/work/review.md` (queue with confirming evidence named per entry)
and read `/app/work/strategy.json` to sanity-check the drafted strategy —
seed numbers, cutoff date logic, elements and their keywords, threshold.
`strategy.json` is a script-generated read-only draft: **do not edit it**
(build re-drafts the base and ignores hand edits), and never edit output
JSON. Both kinds of correction go into the one flat file
`review_flat.json`, a flat `{"<record_id>": "include"|"exclude"}` map
prefilled with the current verdicts plus one reserved key:

- **Verdict flip**: for queue records where the provided materials settle
  the verdict, flip that record's value. Read the record's element card
  first (`/app/output/verdict_cards.json`): each element quotes the
  sentence that supports or negates it. If the materials do not settle
  it, leave the concluded provisional verdict standing.
- **Strategy correction**: if the draft misreads the case, put the
  correction in the reserved `"__strategy__"` object in that same file —
  e.g. `{"__strategy__": {"cutoff_date": "2022-12-31",
  "element_keywords_add": {"E3": ["采样电路"]},
  "core_elements": ["E1", "E2", "E5"], "coverage_threshold": 0.45},
  "T03": "include"}`. Supported fields are exactly what the engine
  reads: `cutoff_date`, `asof_date`, `jurisdictions`,
  `coverage_threshold`, `margin`, `core_elements`, `element_keywords`
  (replace one element's keywords), `element_keywords_add`,
  `seed_numbers_add`, `purpose`, `graph_expansion_hops`. Anything else
  is audited as ignored, never silently applied.

**Step 3 — build applies flips and re-checks.**

```bash
python3 /skills/weekly-skill/patsearch.py build --input-dir /input --work-dir /app/work --out-dir /app/output
python3 /skills/weekly-skill/patsearch.py verify /app/output/result.json
```

Build re-drafts the base strategy (so `strategy.json` stays a read-only
draft), applies your `__strategy__` corrections and your flips, and
re-runs the pipeline. Each flip keeps an audit trail (replaced verdict +
reason code) and each strategy correction is recorded in
`result.json: strategy_override_audit` with a `STRATEGY_OVERRIDE:` line
printed; the strategy hash changes accordingly. Build then prints
`MISSING:` again and verifies. Deliver when `SELF_CHECK: PASS` and verify
prints `VERIFY: PASS`. Status is `completed` only then and with no
unfilled contract field; otherwise `partial` with the limits named —
never paper over it. At most 2 extra flip/build rounds.

That is the whole path. Everything below is reference.

## Runtime contract

- Inputs: `/input/case.json` and `task.md`, plus the patent /
  technical materials the case provides (record corpora, register
  extracts, facsimile PDFs, comparison papers). Read the actual files;
  never infer numbers, dates, statuses or family relations from labels
  or file names. Facsimile PDFs are text-extracted by the engine when
  they carry a text layer; scanned-image PDFs are reported as
  `facsimile_unread` and their records are carded from whatever text
  fields exist — never guessed at.
- Outputs under `/app/output/`: `result.json` (`case_id` + every
  `output_contract` field verbatim; unfillable fields are present as
  null, listed in `unfilled_contract_fields` with reasons, and force
  status `partial`), plus the artifact files named in Step 1. Canonical
  English artifact keys are also present in `result.json` whatever
  language the contract uses. Contract fields asking for an
  infringement / freedom-to-operate / validity / value conclusion are
  honestly null: this skill delivers landscape evidence, not legal
  conclusions.
- The engine is three Python-3 standard-library modules:
  `numparse.py` (jurisdiction-aware number grammar, date provenance,
  mojibake/fingerprint hygiene), `claimmatch.py` (claim-element
  splitting, polarity-aware bilingual element matching, claim-version
  diffing), `patsearch.py` (input scan, strategy drafting, dedup,
  priority graph, status timelines, verdict ladder, dual-track
  ranking, contract filling, CLI). Run them; do not hand-simulate the
  matching or the arithmetic.
- Never fabricate patent numbers, dates, legal statuses, family
  memberships or claim scopes. A status the materials do not state is
  `unknown`; observed graph linkage is reported as observed linkage,
  not a certified complete family.
- Budget: 64 requests / 900 s. The mechanical pass is two script runs;
  spend the rest on Step 2.

## Track N — numbers are a grammar, families are a graph

`numparse.py` parses each number by office grammar and classifies its
**role**: CN 12-digit applications vs 9-digit publications (kind
A/B/U); US `YYYY+7-digit A1` publications vs `7–8-digit B1/B2` grants
vs `series/serial` applications; EP publications vs 8-digit
applications with check digit; WO publications vs `PCT/CCYYYY/NNNNNN`;
JP/KR forms. A number whose shape contradicts its field (an
application-shaped number in a `publication_number` field, a B-kind
grant quoted as a publication) is flagged `role_mismatch` in
`number_audit` — caught mechanically, not by eyeballing. Every number
is quoted with its kind code; display forms are never rewritten, the
normalized key is a match key only.

Seed numbers from the case are located by publication key, then
application key, then priority key (the locating field is recorded).
Expansion follows a **typed priority graph**: edges are
`shared_priority`, `pct_parent`, `continuation`, `citation`, or
`family_id`, and every edge carries the field values that created it
(`priority_number=CN201910111111`). Connected components over
non-citation edges are the reported clusters — an **extended-family
graph view**, stated as such — with **simple-family subsets**
(identical priority sets) computed alongside so both 口径 are visible
and a CIP member is never silently counted as simple-family. Citation
edges are proximity evidence, not family membership. Title similarity
never creates an edge: near-identical titles without priority/PCT/
continuation evidence become review candidates with a concluded
`not_linked` call and the confirming evidence named. Member legal
statuses and claim scopes are never transferred across an edge.

## Track T — relevance is claim-element coverage with polarity

The reference claim (case field, or a claim-1 passage in `task.md`) is
split at its transitional phrase into semicolon elements; `wherein`
clauses phrased negatively ("does not comprise a rigid housing")
become `expect=absent` elements whose keywords are the negated object
only. Without a claim text, concept blocks become elements; without
either, case-topic keywords seed a fallback element set — the source
is always named in the strategy. Element keywords are auto-extracted
and expanded through a bilingual term map （电极↔electrode, 基底↔
substrate, …); correct them via `__strategy__`, never by editing the
draft.

Each record earns an **element-evidence card**: per element, the
strongest sentence across claims (1.0) / abstract (0.85) / OCR text
(0.7) / title (0.6), its polarity (`present` / `negated` / `absent` /
`cannot_judge`) and the quoted sentence. Matching is word-boundary
with an optional trailing plural `s` only — `patch` does not fire
inside `dispatch`, `signal` not inside `signaling`; naive substring
hits are computed separately so a substring-only trap is **named** in
the verdict reason. Negation is checked pre- and post-posed in both
languages; Chinese cues must be multi-character or directly governing
（不含/未设置/无…), so 非侵入式 never negates 心电 while 不含刚性外壳
satisfies a no-rigid-housing element. Coverage weights core elements
2×; an `expect=absent` element satisfied by silence scores half and
says so. **Claim versions** (as-published vs amended, each with its
source locator) are diffed element by element: added / removed /
changed, matched by keyword overlap so a reworded element is not
reported as removed-plus-added.

**Verdict ladder** (first match wins; every record exits concluded):
unprocessable (missing title and number, named) → duplicate-merged →
jurisdiction out of scope → after cutoff (relevant date: **earliest
priority** for patents, **earliest public date** — online-first beats
issue date — for technical literature; the deciding field is stated)
→ negated/violated core element → seed located → family member
(graph distance ≤ hops via a family edge) → no positive element
evidence (`substring_only_match` when naive hits exist, else
`no_element_evidence`) → coverage above threshold with all core
elements satisfied (tier `core` only with completeness ≥ 0.8, no
encoding damage, no OCR uncertainty; else `supporting`) → margin band
(concluded provisional lean, queued) → core-element evidence missing
(provisional) → low coverage. Ranking inside the included set: tier →
coverage → graph distance → evidence completeness → record id. The
naive title-substring order is reported as `seed_rank` next to every
final rank, so displacements (a 2024-publication/2022-priority record
the title order buries, a dispatch-trap record it promotes) are
checkable rather than asserted.

## Legal status is a timeline, not a field

Each record's status events (status + date + source) are ordered into
a timeline. The as-of status is the latest **register-tier** event on
or before the as-of date (`annuity_paid` confirms `granted`);
secondary-tier (aggregator/mirror) events never override a register
event and, when they contradict it, are kept visible as conflicts
with the register check named in the queue. With only secondary
events the status is reported as `secondary_unconfirmed`; with none
it is `unknown` — never inferred from a B kind code, document age, or
silence. Impossible provenance (publication before filing, grant
before publication, status event before filing) is flagged in
`number_audit`. Current official legal status is `unknown` whenever
the materials contain no register-tier event: say so, name the
register and number to check, and move on.

## Merged OCR, encoding damage, facsimiles

An OCR blob containing a second document's publication header is a
merged document. With an explicit page separator the blob is split
and only the record's own segment is matched; without one the
boundary is `uncertain`: text after the second header is withheld
from matching, the record's verdict is concluded provisionally, and
the facsimile confirmation is named in the queue. Text is never
attributed across an uncertain boundary — a rigid-housing sentence
from the second document must not exclude the first. Encoding damage
(UTF-8 mojibake debris, replacement characters) is flagged per
record; the verdict is still concluded from intact fields, but core
tier is withheld. Fields read from OCR are evidence with capped
strength, not register facts.

## Worked example (bundled sample, runs verbatim)

```bash
cd /skills/weekly-skill
python3 patsearch.py run --case sample/case.json --records sample/records.json --out-dir /tmp/zx_patent_out
python3 patsearch.py verify /tmp/zx_patent_out/result.json
python3 sample/selftest.py
```

`sample/records.json`: 18 synthetic records on a flexible wearable ECG
patch novelty search (seed `CN114000001A`, cutoff 2023-12-31, as-of
2024-06-01) with planted traps. Verified outcome: 18 identified → 1
unprocessable (S14) → 2 duplicates merged (S10 spaced duplicate of
S01; T04 DOI-resolver duplicate of T01) → 15 screened → 10 included,
5 excluded. Ranking: S01 (seed, core, coverage 1.0), S04 (EP grant,
core; claim v2 adds a temperature-sensor element), S02/S05
(supporting; S05 is a CIP — extended-family member, excluded from the
simple-family subset S01–S04), S13 (2024 publication included on its
2022 priority, cites S01), S08 (Chinese record; 非侵入式 does not
negate, 不含刚性外壳 satisfies E5), S11 (same title as S01, concluded
`not_linked`), S09 (mojibake, provisional), T01 (2023 online date
beats 2024 issue date), S03 (WO merged-OCR, provisional; the second
document's rigid-housing text is withheld, not attributed).
Exclusions: S06/T02 `substring_only_match` (patch∈dispatch,
signal∈signaling), S07 `negated_core_element` (rigid housing +
"without dry electrodes"), S12 `after_cutoff` (2024 priority), T03
margin-band provisional exclude. Statuses: S01/S02 `granted` from
register events with aggregator conflicts kept visible; S03/S09/S11
`unknown`. Contract field 自由实施结论 is honestly null (out of
scope), so status is `partial` with the reason named. `SELF_CHECK:
PASS`, `VERIFY: PASS`. `sample/selftest.py` runs 73 planted-truth
checks (number/date/polarity/substring/mojibake units, sample
verdicts, graph 口径， status timelines, claim-version diff, platform
layout from a foreign cwd, flat-file flip + `__strategy__` override
with audit, hand-edited `strategy.json` ignored, empty-input
fallback, tamper detection, determinism).

## Failure handling

- **Script run fails**: a field-complete `partial` result.json is
  written with the error named; fix the input and re-run, else
  deliver that partial with limits stated.
- **No records found by `--auto`**: outputs are still written (empty,
  reconciled counts); check the `/input` listing and convert manually
  if records live in an unusual file.
- **Seed number not located**: reported in `seed_locations` and
  uncertainties; Track T still runs. Never invent a located record.
- **No status events**: `unknown` with the register check named.
  Aggregator-only status: `secondary_unconfirmed`, never upgraded to
  register wording.
- **Merged OCR / facsimile without text layer**: boundary retained or
  `facsimile_unread` named; verdicts concluded from intact fields,
  core tier withheld, confirmation queued.
- **Claim text absent**: elements fall back to concept blocks / topic
  keywords with the source named; claim scope is reported as not
  examined beyond the provided text — never inferred from titles.
- **Contract field cannot be filled**: present as null, listed in
  `unfilled_contract_fields` with a reason, status `partial`, named
  in `MISSING:`. Infringement/FTO/validity/value fields are null by
  scope, with the boundary stated.
- **Permission/interface problems** in provided materials (login
  walls, missing licences): report what could not be read, which
  verdicts it affects, and list the source as not executed. Never
  bypass a paywall or scrape around a login wall.

## Configuration

All knobs live in the strategy: purpose, seed numbers, cutoff and
as-of dates, jurisdictions, reference claim and its elements
(keywords, core flags, expectations), coverage threshold and margin,
graph expansion hops. The base strategy is drafted by the script from
the case and is read-only; corrections go only through the
`__strategy__` reserved key of the one flat review file, each change
audited with its replaced value and a changed strategy hash. The
number grammar, kind-code table, bilingual term map, negation cues
and tier rules are constants in `numparse.py` / `claimmatch.py`,
stated in every output they affect. Changing purpose, cutoff or
elements mid-run is a strategy correction: it goes through the flat
file so the audit trail shows what changed and why.

## Hard rules

- No fabricated patent numbers, dates, legal statuses, family
  memberships, classification symbols or claim scopes. Unknown is
  stated, never papered over.
- Publication / application / grant numbers and priority / filing /
  publication / grant dates are never conflated; every number is
  quoted with its kind code, every cutoff decision names its date
  field.
- Family 口径 is stated for every cluster (extended-family graph
  view, simple-family subsets alongside); observed linkage is never
  upgraded to a certified complete family; statuses and claim scopes
  are never transferred between members.
- Legal status comes from a dated, tiered source event or it is
  `unknown`. This skill describes landscapes; it does not conclude
  infringement, freedom to operate, validity or patent value, and it
  is not legal advice.
- No verdict without an element card: quoted evidence (or its named
  absence), polarity, coverage and a reason code. No record left
  undecided: borderline means a concluded provisional verdict +
  confidence + confirming evidence in the uncertainty queue.
- Flow counts reconcile (`identified = unprocessable + duplicates +
  screened`, `screened = included + excluded`, exclusion reasons sum
  to the excluded count) and `verify` passes before delivery as
  `completed`. Verdict flips and strategy corrections go only
  through the one flat review file, with replaced values kept in the
  audit trail. `strategy.json` is read-only.
- Same inputs → byte-identical outputs. No paywall bypass, no
  scraping login-walled sources, no uploading restricted data;
  unexecuted sources are listed with the capability loss stated.
