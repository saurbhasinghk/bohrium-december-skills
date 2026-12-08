---
name: bilingual-terminology-library
description: Build, audit and maintain a Chinese–English terminology library for a declared scientific domain — collect candidate terms from provided sources, verify Chinese–English concept correspondence against original usage, merge duplicate word forms, and output terms.json/pending.json/sources.json/evidence.json/changes.json/run-log.json/summary.md with per-term evidence (literature identifier, short original quote, locator). Terms without sufficient evidence go to the pending table with a stated reason, never guessed or padded.
---

# Bilingual Terminology Library — 中英术语库建设与维护

## Scope declaration (fill per task)

- Declared domain/sub-field: state it explicitly in summary.md
  (e.g. 多孔材料的气体吸附与孔结构表征）. A domain skill answers only
  within its declared scope; out-of-scope requests are recorded as
  out_of_scope, not improvised.
- Quantity target is a planning figure, never a quota to fill by
  invention. Fewer verified terms beat a padded table.

## Inputs

Per case (`/input/case.json`, materials): target domain, concept
range, quantity target, usable sources and network conditions;
maintenance cases add an existing table and change requests. Source
cards and sources.json are the same material in two forms — never
double-count them as two sources.

Status vocabulary for source handling (use exactly):
- `missing`: not provided.
- `unread`: provided but not yet read.
- `access_failed`: access attempted and failed.
- `concept_mismatch`: only when the concepts genuinely do not
  correspond.

## Core workflow

1. **Read the task** — domain, concept list/range, target count,
   source constraints, output directory.
2. **Collect candidates** — from the provided sources only (offline
   cases: no network claims). Extract candidate terms with their
   original-language form, the sentence/context they appear in, and
   the source locator (section / page / table / figure).
3. **Verify concept correspondence** — for each candidate:
   - Does the Chinese expression and the English expression denote
     the same concept (same definition scope, same boundary
     conditions)? Check definitions, not just word overlap.
   - Keyword occurrence alone never establishes a definition.
   - If two word forms denote one concept, merge them: keep the
     standard form as the term, list the other as alias, and record
     the merge justification.
   - If one word form covers two concepts in different sources,
     split into separate entries with distinct scope notes.
4. **Grade the evidence** — an entry enters terms.json only with:
   stable ID, Chinese term, English term, sub-field, brief
   definition, usage boundary (where it applies / where it does
   not), aliases, evidence ID(s), collection status. Evidence must
   include literature identifier, a short genuine quote from the
   source, its specific locator, and the actual reading scope.
5. **Pending table** — anything unconfirmed goes to pending.json
   with a reason: insufficient evidence / concept correspondence
   disputed / source inaccessible / definition boundary unclear.
   Never promote a pending entry by guessing.
6. **Cross-check relations** — every evidence ID referenced by a
   term exists in evidence.json; every evidence item points to a
   source in sources.json; IDs are stable across versions.
7. **Record the run** — run-log.json: public input, raw output,
   modifications, execution conditions, tools actually used,
   unfinished parts. changes.json for maintenance: before/after
   values, merge destinations, reasons. Human edits keep the raw
   output plus an edit record.

## Case modes

- **Audit (C01-style)**: given an existing table + evidence + source
  cards, verify each row against its evidence; output the cleaned
  table, pending items, per-item problems and revision basis. A
  simulated legacy table is material to audit, never presented as
  one's own accumulated result.
- **Build (C02-style)**: from domain scope + concept themes + source
  materials (no ready-made answer table), determine standard
  expressions, concept boundaries and evidence links; state the
  actual collection scope completed. Offline building must not
  claim online retrieval.
- **Maintain (C03-style)**: apply change requests to the existing
  table preserving stable IDs and the original version; output the
  new version, pending items and changes.json with merge
  destinations and before/after values. Access limits never justify
  fabricated quotes or silent deletions.

## Output contract (per case output directory)

- `terms.json` — verified entries (fields above).
- `pending.json` — unconfirmed entries with reasons (may be empty).
- `sources.json` — source list with identifiers and reading scope.
- `evidence.json` — per-evidence quote, locator, linked term IDs.
- `changes.json` — maintenance diffs (empty for pure builds).
- `run-log.json` — inputs, raw outputs, edits, conditions, tools,
  unfinished parts.
- `summary.md` — declared scope, counts (verified/pending/merged),
  method notes, limitations.
- `collected` means the compiler included the entry; review status
  is recorded separately. Passing structural checks is not academic
  verification — say so in summary.md.

## Hard rules

- No fabricated terms, definitions, quotes or locators. A quote must
  be copied from the source actually read; if only an abstract or
  source card was read, the reading scope says exactly that.
- Existing lexicons used as resources must cite version, source and
  usage mode, distinguishing pre-existing, evidence-supplemented
  and newly added content.
- Budget: at most 40 agent steps / 20 minutes per case in the
  reference configuration; on exceeding, deliver current results
  plus an unfinished-parts note.
- Save outputs incrementally: write terms.json/pending.json as soon
  as the first verified batch exists, then refine.
