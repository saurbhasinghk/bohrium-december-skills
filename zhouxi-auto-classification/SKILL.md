---
name: zhouxi-literature-filing
description: File a mixed research library into a three-level hierarchy by prototype-centroid classification — induces an L1 domain / L2 subtopic taxonomy tree (or keeps a supplied one at L1 and induces L2 subtopics from phrase co-occurrence), builds a TF-IDF centroid prototype plus a negative centroid per category from seed documents, scores every item by cosine distance to the prototypes with negation-aware vetoes and word-boundary anti-substring matching, gives every item a final placement conclusion (target folder L1/L2/doc-type/year, collision-free filename, duplicate/version/name-collision conflict verdict), writes hash-verified organized copies without touching originals, and emits a contract-complete result.json with a searchable index and library-only search answers. Use when a batch of papers/materials must actually be organized into folders with defensible category decisions — not merely tagged with suggested labels.
---

# 文献与资料自动分类 — 层级归纳 + 原型质心 + 落位计划 (zhouxi)

## Do this first — 3 commands (the whole mandatory path)

```bash
python3 /skills/weekly-skill/prototype_filer.py init --case /input/case.json --input-dir /input --work-dir /app/work/classify --output-dir /app/output
# Read the MISSING list init prints. Edit ONLY /app/work/classify/decisions.json
# (one flat file) for items it names: set primary_category (add a rationale and
# an evidence_quote copied from the item when you can — grounds upgrade the
# audit trail to review_confirmed), or decision:"reject". If MISSING names
# nothing you can settle from the materials, skip the edit — init already stands.
python3 /skills/weekly-skill/prototype_filer.py build --case /input/case.json --work-dir /app/work/classify --output-dir /app/output
python3 /skills/weekly-skill/prototype_filer.py verify --case /input/case.json --work-dir /app/work/classify --output-dir /app/output
```

One-command alternative: append `--auto` to the init command to run
init → build → verify in a single invocation. Each command is self-contained
(absolute paths, no shell variables).

`init` alone already delivers a complete, honest result set in `/app/output`:
`result.json` (case_id + every output_contract field; unfillable fields null
and listed), `classification.json`, `placement_plan.json`,
`library_index.json`/`.csv`, `search_results.json`, `INDEX.md`,
`audit_report.md`, and hash-verified organized copies under `library/`.
`build` re-assembles after your decisions edits and prints the final
`MISSING:` list. `verify` must print `SELF_CHECK: PASS`; if it FAILs, fix the
named check (usually a decisions edit that broke coverage) and re-run
build + verify. Never hand-edit output JSONs — corrections go through
`decisions.json` so they stay auditable.

Misdirection guard: if `--input-dir` yields no literature items while
`--output-dir` already holds a non-empty result set, the run refuses
(non-zero exit, existing outputs untouched) instead of overwriting good
results with an empty set; an output dir inside the input tree is refused
the same way. A refusal means re-check `--input-dir`, not re-run blindly.

## Method (three stages, all mechanical)

1. **Taxonomy induction into a tree.** A supplied taxonomy is kept verbatim
   at L1 (domain); L2 subtopics are induced per category by clustering its
   inclusion phrases on co-occurrence across the batch. With no supplied
   taxonomy, L1 domains are induced by TF-IDF agglomerative clustering
   (centroid cosine ≥ 0.18) and labeled by their top centroid terms.
   Doc-type and year are facets below L2. The full tree — definitions,
   inclusion/exclusion phrases, L2 subtopics, prototype terms, member
   counts — is emitted as `taxonomy_tree`.
2. **Prototype-centroid classification.** Each category gets a positive
   prototype: the TF-IDF centroid of its seed documents (positive examples
   matched by title, plus items carrying an inclusion phrase in title or
   keywords) blended with its inclusion phrases; and a negative centroid
   from its exclusion phrases and negative examples. An item's score is
   `cosine(item, positive) − 0.5·cosine(item, negative)` plus a small
   bonus for directly matched (verbatim, word-boundary) support phrases
   only. Classification is a single pass over the item's direct content
   tokens — no stemming, no synonym expansion, and no feedback rescoring
   inside the score, so the same batch always produces the same scores.
   A synonym/abbreviation layer (submersible→underwater vehicle, ocean
   floor→seabed, AUV→autonomous underwater vehicle, plus batch-derived
   parenthetical abbreviations) runs as annotation only: an inclusion
   phrase reached only through paraphrase is recorded as
   `synonym_support_phrases` review evidence (and named in the
   boundary note when it belongs to the runner-up), but it adds no
   score — a paraphrased filing is surfaced for your review decision
   instead of being silently flipped. Every conclusion also carries a
   `confidence_basis` mechanically derived from its score table (score
   decomposition, margin vs the published gates, support/veto counts;
   for rejections, the best live score vs the reach threshold). Three
   guards keep the centroid honest:
   - **Negation-aware vetoes**: an exclusion phrase vetoes its category
     only when it occurs outside a negation window ("not a battery
     system", "without batteries", 不是/排除…); inclusion phrases found
     only under negation lose their support bonus instead of counting.
   - **Anti-substring matching**: Latin phrases match on word boundaries
     only, so "art" inside "particle" can never fire; CJK matches on
     bigrams/substrings of spaceless text.
   - **Runner-up accounting**: every item records the runner-up category
     and the margin, plus a `boundary_note` naming the terms that
     discriminate the primary from the runner-up (cross-topic items keep
     their secondary labels at ≥ 60% of the primary score in multi-label
     mode). Confidence: high = score ≥ 0.25 and margin ≥ 0.08; medium =
     ≥ 0.12 / 0.03; otherwise the item is still filed under its nearest
     prototype as `classified_low_confidence` — a final conclusion with
     reasons, never a pending bucket.
   - **Tags**: every classified item also carries up to 8 tags derived
     from the item itself — its keywords field and the inclusion phrases
     it directly matched (verbatim) for its labels — each typed by facet
     (research object / method / material), synonym-merged to a canonical
     form, and anchored to a verbatim sentence quote that actually
     carries the tag (a tag whose quote does not carry it is dropped,
     never shipped). Synonym-reached phrases and single discriminating
     terms are not tagged; synonym reach stays visible as annotation.
     The taxonomy tree aggregates each category's tag vocabulary with
     counts, so granularity is controlled and the vocabulary cannot
     explode.
3. **Placement planning.** Every item ends with exactly one final
   conclusion: `classified`, `classified_low_confidence`,
   `rejected_insufficient_evidence`, or `rejected_by_review`. Filed items
   get a target folder `library/<L1>/<L2>/<doc-type>/<year>/` (L2 chosen by
   the subtopic with most phrase hits in the item) and a filename
   `surname-year-title-slug.ext` (surnames handle `Smith, John`,
   `John Smith`, pinyin family-first `Li Wei`, and CJK names `李 伟`/`李伟`
   → 李）; missing authors/years degrade honestly
   (`unknown-author-unknown-year-…`), never invented — a year-like token
   present only in the filename (`li2021_survey.txt`) is recorded as
   `filename_year_candidate` in metadata and the naming basis but is
   not adopted as the publication year (adopt it via a sourced
   metadata correction if the materials support it). Every placement
   carries a `naming_basis` (surname rule, year provenance, slug
   source). Duplicates and
   versions cluster by SHA-256 → DOI → normalized title+author, each
   link carrying its shared-evidence value (hash prefix / DOI /
   normalized title) plus a per-cluster `dedup_summary`; the
   canonical member (published over preprint among filed members, valid DOI preferred, with the
   choice explained in `canonical_basis`) stays
   filed, exact duplicates archive to `_archive/duplicates/<cluster>/`,
   preprints to `_archive/versions/<cluster>/`, supplements stay filed.
   Name collisions between different contents get deterministic `-v2`
   suffixes — never an overwrite. Every collision, duplicate, and
   note-vs-hash contradiction lands in `conflicts` with its conclusion.
   Organized copies are hash-verified against the inventory; originals are
   never moved or deleted, and rollback is deleting the copies listed in
   the manifest.

## Inventory and extraction (what the prototypes see)

All files under the input dir are inventoried with SHA-256, size, and
permission bits. `case.json`/`task.md` are control files; `metadata.*`
sidecars and admin notes are evidence files (merged by filename or
relative path, named as metadata sources, not filed as literature) —
sidecar detection is name-narrow, so a paper merely containing "admin"
in its filename (e.g. `administrative_reform.txt`) stays an item.
Case/sidecar records outrank PDF Info/XMP metadata and first-line title
guesses; text-labeled fields (Title:/Authors:/…) keep priority over
sidecars, and a sidecar abstract fills a missing abstract but never
replaces extracted body text. Text/metadata extraction is
standard-library only: labeled fields (Title/Authors/Year/Venue/Keywords/
Abstract/DOI/Version, English and Chinese), BibTeX (incl. journal/
keywords/abstract), RIS exports (TI/AU/PY/JO/KW/AB/DO), Office XML (docx,
xlsx shared strings/sheets, pptx slides), and PDF
text (literal and hex Tj/TJ strings including hex inside TJ arrays,
odd-length hex padded, UTF-16BE literals, and CID text decoded through
the font's ToUnicode CMap) plus PDF
Info/XMP metadata — Info values come from the trailer-referenced Info
object only, garbage titles are rejected, and PDF metadata ranks below
case/sidecar records. NUL-bearing binary blobs record `binary_no_text`
and are never classified on decode garbage. Encodings try UTF-8 → GB18030 → Latin-1 fallback;
a damaged-ratio over 0.5% flags `encoding_damaged` but the surviving text
still classifies. UTF-8 mojibake (mis-decoded sequences such as Ã©, â€™,
ï¿½ re-encoded as UTF-8) is detected the same way and flagged
`encoding_damaged:utf-8-mojibake`, so encoding-damage evidence never needs
to carry invalid bytes. Encrypted or textless PDFs record
`pdf-encrypted-no-text` / `pdf-no-text-layer` and classify only on
surviving metadata, else conclude `rejected_insufficient_evidence`.

**Year provenance**: years are extracted as events (published / accepted /
received / reprint / copyright) and the publication year wins — a 2025
reprint of a 2023 paper files under 2023 with `year_source` naming the
event. Version kind (preprint / published / supplement / revised) comes
from labeled fields first, then self-referential text cues: strong
preprint signals ("this preprint", arXiv ID, "not peer reviewed") beat a
passing "revised version" mention, a version-of-record statement beats a
passing preprint mention, and "supplementary information is available
online" marks a published paper pointing at its supplement, not a
supplement. Version kind drives archive placement.

## Search

Case search questions are answered from the library only, ranked by
TF-IDF cosine (CJK via bigrams); below-threshold questions return
`no_hit_in_library` and appear in MISSING rather than being answered from
outside knowledge. "Published version" wording ranks non-preprint members
first. `library_index.json` carries rows plus an inverted index.

## Reviewing MISSING (your only manual step)

`decisions.json` is pre-filled with one flat entry per uncertain item:
`current_primary` shows the machine's filing for reference and
`primary_category` starts `null`, so an untouched `build` can never
masquerade as a review — and any `primary_category` you set is therefore
a deliberate correction that always applies. For each entry: set
`primary_category`, adding a `rationale` and an `evidence_quote` copied
from the item itself when you can (grounds upgrade the filing to
`review_confirmed`; a quote is verified fuzzily, so punctuation-level
paraphrase still counts; an override without grounds applies as
`review_applied` and is logged as unsubstantiated rather than silently
discarded), or set `decision: "reject"` (a rationale strengthens the
record), or leave it — low-confidence filings stay filed and flagged,
and status stays `partial` until resolved. Re-running `init` preserves
edits already made.
Metadata corrections go in
`metadata_corrections` and must cite a `source`. Correcting a field you
cannot source is fabrication — leave it missing.

## Output contract

`result.json` always carries `case_id` and `status` (`completed` only when nothing
is unfilled, low-confidence, rejected, or in conflict; otherwise `partial`
with `missing` naming every limit), and every output_contract field filled
semantically from the generated facts (taxonomy tree with per-category
tag vocabulary, inventory,
classification with verified sentence-level evidence anchors, faceted
tags, boundary notes, confidence bases and full score tables (veto
notes, negated/synonym-annotation phrases, contributing terms),
placement
plan with per-item SHA-256 before/after, naming basis and rollback
inverse, duplicates/versions with per-link dedup evidence, conflicts, search results, index,
uncertainties, change log, prototypes, metadata with year provenance
and per-item missing-field lists, file
types, permissions, tags). The three required blocks are assembled from the
same facts: 资料结果/deliverable = classification + placement + versions +
index; 操作证据/operation_evidence = inventory hashes + manifest +
permissions + change log + prototypes; 失败与恢复/failure_recovery =
uncertainties + conflicts + rejected conclusions + rollback. Filling is exact/alias match first （分类体系→taxonomy
tree, 落位→placement plan, 版本关系→duplicates/versions…), then token
overlap including CJK bigrams. A field with no honest source stays `null`
and is listed in `unfilled_contract_fields`. The three required blocks
map as: 资料结果 = classification + organized `library/`; 操作证据 =
inventory hashes, placement manifest, audit report, index, prototype
terms; 失败与恢复 = uncertainties, conflicts, rejected conclusions, and
rollback via the manifest.

## Failure handling

- **Corrupt/encrypted/textless file**: inventoried with the extraction
  note; classified on surviving metadata or concluded
  `rejected_insufficient_evidence` with the settling evidence named.
- **Encoding damage**: flagged with ratio; classification proceeds on
  surviving text; nothing is silently "repaired" into fake content.
- **Same name, different content**: deterministic `-vN` suffix plus a
  conflict conclusion; no overwrite, no deletion.
- **Admin note contradicts hash** (e.g. "revised version" with identical
  SHA-256): reported in `conflicts` on the claimed-revised file, treated
  as exact duplicate; never resolved by preference.
- **Missing metadata**: names degrade (`unknown-author-unknown-year`),
  years stay null with provenance absent; corrections require a source.
- **Empty batch / bad case JSON**: with no earlier result set to protect,
  init writes a contract-complete partial set naming what is missing and
  verify reports the gap; with a good earlier result set in place, an
  empty input is refused (see the misdirection guard above).

## Hard rules

- Every item gets a final conclusion; there is no pending bucket. Weak
  evidence files under the nearest prototype flagged low-confidence with
  runner-up and margin shown; zero evidence concludes rejected with its
  reason. Nothing is silently forced or dropped.
- No fabricated metadata: missing authors/years/DOIs stay missing.
- Nothing is deleted and originals are never moved; organized copies are
  hash-verified and rollback is manifest-driven.
- Negated evidence never counts as support; substrings never count as
  terms. Both guards are asserted in the self-test.
- Re-running build is byte-identical; verify re-derives coverage,
  contract presence and non-nullness, status consistency, result↔
  classification agreement, manifest↔placement agreement, placement
  uniqueness, and copy hashes from the delivered files — tampering with
  any of them FAILs the check.

## Configuration

Supplied taxonomy shape: `mode` (multi_label/single_label), `categories`
(id, label, definition, boundary_rule, inclusion, exclusion,
positive_examples, negative_examples). Shape variance is tolerated:
categories may omit `id` (derived from name/label), use `keywords`/
`examples`-style field names, or arrive as an id→category mapping; an
unusable taxonomy falls back to induction instead of crashing. When
`case.json` omits search questions or a taxonomy, the sibling `task.md`
is consulted — only genuine library-search questions are recovered
(questions under a search heading, or in "Which items discuss …?" form;
instructional questions in the task text never become search no-hits),
and a fenced JSON block must carry usable categories to be adopted. Thresholds (centroid merge 0.18,
confidence gates, negative weight 0.5, multi-label 60% rule, rejection
reach 0.02) are fixed in
the script and published in every score table and confidence basis. Sample: `sample/case.json`
+ `sample/input/`; truth suite: `sample/selftest.py` (see `self-test.md`).
