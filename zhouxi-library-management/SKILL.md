---
name: work-graph-library-vault
description: Repair and organise a real research file library by content, not by folder habit — scan the actual files, hash their bytes, sniff their true kinds, group them into logical works, rebuild each work's version DAG from administrative notes, version numbers and mtimes (in that evidence order), resolve drifted aliases, conclude orphans in both directions, physically place files into a content-verified vault tree (copy-verify by SHA-256, never overwrite), rebuild a retrieval index from the files themselves, and answer the case's search questions from that index with citations. Every record ends in exactly one concluded disposition (PLACED_CURRENT / PLACED_HISTORY / PLACED_ASSET / DUPLICATE_OF:<path> / HOLD_UNREADABLE / MISSING_REFERENCED / TASK_MATERIAL); there is no pending bucket. Use for library repair, handover/archival packaging, index/metadata recovery, duplicate and version-chain repair, alias drift, and search-over-library tasks.
---

# 科研资料库与文件管理 — Work-Graph Library Vault

## Do this first — the whole mandatory path (2 commands + 1 flat file)

The skill is installed at `/skills/weekly-skill`. Always call the script by
that absolute path; your working directory will not contain it.

**Step 1 — one command scans, decides, places, indexes, answers, and writes
the complete product set.**

```bash
python3 /skills/weekly-skill/library_vault.py --auto --case /input/case.json --input-dir /input --work-dir /app/work --out-dir /app/output
```

This recursively scans the real files under `/input`, hashes their actual
bytes, sniffs content kinds by magic bytes, reads `case.json` (metadata,
aliases, administrative version notes, search questions, `output_contract`)
and `task.md`, groups files into logical works, builds each work's version
DAG, resolves aliases, concludes orphans, **copies files into the vault
tree `/app/output/library/works/<work>/{current,history,assets}/` with
SHA-256 verification after every copy**, rebuilds the retrieval index, and
answers the search questions. It writes the full product set to
`/app/output/` (`result.json` with `case_id` and every `output_contract`
field, `manifest.json`, `work_graph.json`, `alias_report.json`,
`orphan_report.json`, `search_answers.json`, `search_index.json`,
`operation_log.txt`, plus the placed `library/` tree) and prints a
`MISSING:` line (flagged records, unfilled contract fields, unanswered
questions) plus `SELF_CHECK: PASS/FAIL`. After this step the deliverable is
already complete: every record carries a concluded disposition, holds name
their recovery, and unanswered questions are concluded `NO_MATCH` with the
searched scope. If the case supplies only an inventory (no real bytes),
placement is virtual and `result.json` says so
(`complete_plan_only_no_real_bytes`); hashes then come from the inventory
and are labelled `provided-inventory`, never passed off as computed.

**Step 2 — review only the flagged items, by editing ONE flat file:
`/app/work/decisions_flat.json`. That is the only file you ever edit.**

Open `/app/work/review.md` (holds, non-OK aliases, `NO_MATCH` questions —
each already concluded) and check them against the provided materials.
Never edit output JSON or the placed tree. Corrections go into the flat
file, keys are `prefix:target` strings:

- `{"current:catalyst-paper": "drafts/catalyst_paper_v9.md"}` — override a
  work's version-DAG head (only when the materials settle it).
- `{"alias:终稿": "drafts/catalyst_paper_v10.md"}` — re-point an alias.
- `{"disposition:field_notes_orphan.txt": "HOLD_UNREADABLE"}` — override
  one record's disposition.

Unrecognised keys are audited as ignored in `decision_audit`, never
silently applied.

**Step 3 — build applies decisions, re-places, and re-checks.**

```bash
python3 /skills/weekly-skill/library_vault.py build --case /input/case.json --input-dir /input --work-dir /app/work --out-dir /app/output
python3 /skills/weekly-skill/library_vault.py verify /app/output/result.json
```

Build re-runs the whole pipeline with your decisions; it prints the
`MISSING:` list again so you can see exactly what remains flagged.
`verify` independently re-checks the written artifacts: contract fields
non-empty, vault paths unique, every placed file present with matching
SHA-256, every record concluded — plus result↔artifact cross-checks
(counts and placement numbers recomputed from the manifest, sibling
JSON files compared with the embedded copies, work current pointers
checked against manifest dispositions), so tampering with a number or
a conclusion in `result.json` fails verification. Two safety semantics:
a run pointed at an input with no library records refuses to overwrite
an existing good product set (prints `guard_refused_overwrite`, keeps
the old bytes); once `result.json` is written the pipeline exits 0 and
names any problems in `MISSING:`/`SELF_CHECK:` — only `verify` FAIL
(and the guard) exit non-zero. A single failed file placement is
concluded per-record (`placement_failures`) and never sinks the run.

## Why this skill exists

Libraries break in ways a folder tidy cannot fix: the file *named* "final"
predates peer review while v10 sits in drafts; an alias everyone cites
（终稿） points at a superseded draft; the metadata index lists a figure
that is not on disk and misses three files that are; a filename's UTF-8
bytes were mangled into mojibake by a Windows copy; `finalized_batch07`
looks like a "final" version to a substring search but is a locked dataset
of its own. The typical agent failure is to rename by filename vibes,
overwrite on collision, skip the unreadable file, and report "all
complete". This skill therefore organises by **logical work and content
evidence**: identity from bytes (SHA-256), grouping from marker-stripped
fingerprints, version order from an explicit evidence hierarchy, placement
executed and hash-verified, retrieval rebuilt from the files themselves —
so the result can be re-run and checked by someone else.

## The method

**M1 Scan real bytes.** Recursive inventory of `/input`: SHA-256 computed
from actual bytes, kind sniffed by magic bytes (a `.png` that is really
text is recorded as text), size, mtime, head text for indexing. Unreadable
files, broken links and unlistable directories are inventoried as
present-but-unreadable — never silently skipped. `case.json`/`task.md` are
concluded `TASK_MATERIAL` and excluded from the retrieval index (they
contain the questions themselves).

**M2 Filename evidence, token-boundary only.** Version/final/copy/old
markers are recognised only as whole tokens (`_v10`, `终稿`, `(1)`).
Substring look-alikes are recorded as defused traps, not markers:
`finalized` ≠ final, `report2024` carries a year (kept in the fingerprint,
so annual reports stay distinct works), `H2O` is not version 2, and v10
sorts after v9 numerically. Mojibake names (UTF-8 mis-decoded as
cp1252/latin-1) are repaired by round-trip only when suspicion strictly
decreases; the original spelling is preserved as an alias.

**M3 Works and version DAGs.** Files join a logical work by fingerprint
(marker-stripped name tokens). Inside a work, format families separate
versions from derivations: same family → version candidates; a rendered
PDF of a manuscript is a `derived_from` asset, not a version. The DAG head
(`current`) is decided by evidence order: administrative notes
(supersedes/current statements, dict or free text, Chinese or English) >
explicit version number > final marker > mtime. An admin edge source that
is itself admin-superseded cannot be head. Every edge records its basis.

**M4 Concluded dispositions, no pending bucket.** Each record gets exactly
one: `PLACED_CURRENT`, `PLACED_HISTORY` (superseded, retained),
`PLACED_ASSET`, `DUPLICATE_OF:<canonical>` (identical SHA-256; canonical
prefers non-copy, non-backup, shortest path), `HOLD_UNREADABLE`,
`MISSING_REFERENCED` (in metadata, absent on disk), `TASK_MATERIAL`.
Present-but-unrecorded files are indexed from content and placed, with the
gap named. Aliases resolve to `OK` / `DRIFTED_TO_SUPERSEDED` (re-pointed
to the DAG head) / `POINTS_AT_DUPLICATE` / `DANGLING` — all concluded.

**M5 Placement is executed and verified.** Files are copied to
`works/<work>/{current,history,assets}/<base>[__vNN]<ext>` and re-hashed
after copying; a mismatch fails the self-check by name. Collisions (two
rendered PDFs whose stripped names coincide, case-variant targets) are
hash-suffixed and recorded — overwrite is never an option. The manifest is
the inverse map: applying it backwards restores the original layout.
Re-running is idempotent (already-placed files verify in place).

**M6 Retrieval rebuilt, questions answered with citations.** An inverted
index is built from filenames, provided metadata and extracted head text.
Questions are answered by intent: alias lookup, current-version (DAG
head), superseded-by (edge lookup), or keyword retrieval (ties settled by
the current pointer, alternates listed). Unanswerable questions conclude
`NO_MATCH` with the searched scope — never a filename guess.

**M7 Contract-complete output, honest status.** `result.json` carries
`case_id` plus every `output_contract` field from `case.json`, filled from
the library result / operation evidence / failure records by field-name
mapping; a field with no case data gets an explicit note, never a blank.
Status distinguishes `complete`, `complete_with_holds`,
`complete_plan_only_no_real_bytes`, and `partial_failure`. Any pipeline
exception still writes a contract-shaped partial product set naming the
failure — silence is not an outcome.

## Failure handling

| Failure | Handling |
|---|---|
| Unreadable file / broken link / unlistable dir | `HOLD_UNREADABLE` with the OS error and recovery in the reason; excluded from placement, counted in `MISSING:` |
| Referenced in metadata but absent | `MISSING_REFERENCED`; listed in `orphan_report.json`, never invented |
| Vault-path collision (incl. case-insensitive) | Hash-prefix suffix, recorded in `collisions`; overwrite never happens |
| Alias points at superseded/duplicate/missing | Resolved to DAG head / canonical / concluded `DANGLING`, with note |
| Admin note contradicts mtime/version order | Admin evidence wins; edge basis recorded as `admin-note` |
| Mojibake filename | Round-trip repair only on strict improvement; original kept as alias |
| Inventory-only case (no real bytes) | Virtual placement; hashes labelled `provided-inventory`; status says plan-only |
| Search question unanswerable | `NO_MATCH` with searched scope and terms |
| Pipeline exception | Partial contract-shaped `result.json` written, failure named, `SELF_CHECK: FAIL` |

## Hard rules

- Identity and duplicates are judged by content hash, never by filename.
- Every input record is accounted for exactly once, with a concluded
  disposition; "all complete" is written only when the self-check proves it.
- Nothing is deleted and nothing is overwritten; superseded material is
  retained in `history/`, duplicates point at their canonical copy.
- Metadata and hashes carry their source (`computed-from-bytes` vs
  `provided-inventory`); unsourced fields are named as gaps, not filled.
- Placement precedes claims: a file counts as placed only after its copy
  re-hashes to the source SHA-256.

## Bundled resources

- `library_vault.py` — CLI (`--auto` / `build` / `verify`), pipeline,
  placement execution, contract filling, partial-failure fallback.
- `vault_scan.py` — real-file scanning, magic-byte sniffing, SHA-256,
  mojibake repair, token-boundary marker parsing.
- `work_graph.py` — work fingerprinting, version DAG, alias resolution,
  orphan detection, retrieval index and question answering.
- `sample/make_sample.py` — generates the self-test library (real files:
  admin-beats-mtime chain, rendered-PDF collision, substring/year traps,
  mojibake name, both-direction orphans, broken link, conforming layout).
- `sample/selftest.py` — 32 assertions over real runs, incl. idempotence,
  decision audit, and the partial fallback.
- `self-test.md` — real run outputs and the three differences from the
  sibling `library-management` package. `SUBMISSION.md` — 好任务/好作品/好效果.
