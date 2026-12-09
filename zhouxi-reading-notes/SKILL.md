---
name: zhouxi-reading-notes
description: Turn scattered reading annotations (PDF highlights/underlines/margin notes, scanned marks, web clips, document comments, annotation exports) and messy document libraries (duplicate downloads, aliases, versions, incomplete metadata) into reusable knowledge via 主张—证据—问题三联批注 (claim-evidence-question triads), a basis-gated concept graph, and spaced recall cards （间隔复述卡）. One stdlib command inventories and hashes the library, extracts annotations per carrier, anchors every quote with negation- and substring-trap-aware verification (page/year provenance kept), merges duplicates, gives every triad a closed verdict and conclusion (no pending bucket), builds the concept graph and recall cards, answers case questions from triads and computed library facts, fills every output_contract field, and self-verifies. Use when reading products must survive leaving the original files and enter later research, writing, review, or handover.
---

# 阅读批注与知识沉淀 — 三联批注 · 概念图 · 间隔复述卡

## Main path — one command, then one flat file

**Step 1 — run the full pipeline (absolute path, one command):**

```bash
python3 /skills/weekly-skill/triad_build.py run-case --input-dir /input --work /app/work --out-dir /app/output --case /input/case.json
```

`run-case` is auto-complete by default (`init` is an alias): it writes
the full artifact set under `/app/output` immediately — `result.json`
(with `case_id` and every `output_contract` field), `triads.json`,
`concept-graph.json` + `concept-graph.md`, `recall-cards.json`,
`knowledge-cards.json`, `annotations.json`, `case-questions.json`,
`operation-log.json`, `digest.md` — plus work files under `/app/work`
(`state.json`, `sources/<doc>.txt`, `agent_flat.json`). Every triad
already carries a closed verdict and a conclusion; the output is
deliverable as-is. It prints `MISSING:` lines for any contract field
without an honest source and ends with `SELF_CHECK: PASS/FAIL`.

**Step 2 — refine through the single flat file (only if needed).**
Edit only `/app/work/agent_flat.json`: it is a flat `items` list
naming each contested/unlocated triad and each partial/unanswerable
case answer. Fill `agent_value` to override that conclusion/answer
wording after re-reading the material. Never invent annotations,
quotes, page numbers, or years the material does not contain.

**Step 3 — rebuild and verify:**

```bash
python3 /skills/weekly-skill/triad_build.py build --work /app/work --out-dir /app/output --case /input/case.json
python3 /skills/weekly-skill/triad_build.py verify --out-dir /app/output --case /input/case.json
```

On `SELF_CHECK: FAIL`, fix the named `MISSING:` items and rebuild
(at most two loops; then ship the partial set with failures named —
never claim a check that did not pass).

## Core method — three linked products

1. **三联批注 (claim–evidence–question triads).** Every annotation
   becomes one triad: *Claim* — the assertion the reader marked, with
   detected direction （肯定/否定/条件性）, conditions and numbers;
   *Evidence* — the verbatim anchored sentence with doc, page, year
   and locator provenance; *Question* — the follow-up that makes the
   claim reusable (reader's own question when present, else generated
   from the claim's metric/number/direction). Each triad ends in a
   closed verdict — `采纳-证据充分` / `采纳-条件限定` / `存疑-证据冲突`
   / `驳回-与原文矛盾` / `无法定位-已结案` — with a conclusion sentence.
   There is no pending bucket: unlocatable annotations are closed as
   `无法定位-已结案` with the reason, not left dangling.
2. **概念图 (concept graph).** Concepts come from explicit
   definitions, quoted terms, measured nouns and organism terms;
   each carries an anchored definition or an honest
   `not_stated_in_source`. Edges require a stated basis — a relation
   cue in the same evidence sentence （促进/抑制/导致/影响…, with
   `X受Y影响` read as Y→X) or co-evidence in one triad. Keyword
   overlap alone never creates an edge. Delivered as JSON + Mermaid.
3. **间隔复述卡 (spaced recall cards).** Each adopted triad becomes
   a card: question front + cloze front (the key number or metric
   blanked), claim+evidence+conclusion back, review intervals
   Day 1/3/7/16/35. Rejected and unlocated triads never become cards.
   Concept knowledge cards summarize definition, evidence triads, an
   open question and a conclusion per concept.

## What the script does mechanically

- **Inventory** — hashes every input file; records directory
  hierarchy, file-type counts, permissions (mode/readable/writable),
  exact-duplicate groups (same sha256), version groups (same stem),
  metadata sidecars and administrative alias statements (`alias:`
  lines, 又名/别名 statements); alias documents are consolidated into
  their canonical document with provenance; unreadable files are
  recorded, never fatal.
- **Extract per carrier** — PDF (stdlib: annotation layer with
  kind/rect/contents, text runs, covered text mapped under each
  rect, margin marks to the nearest line); DOCX comments; HTML
  `<mark>` (including nested) + title; JSON/CSV/TSV annotation
  exports (Zotero/Chinese field names, BOM/GB18030); Markdown/TXT
  `==highlight==` and `[批注 p.N]` margin lines; page markers
  `[p.3]`/`第3页` give per-sentence pages; DOI/year/authors recovered
  from stated text with provenance when sidecars lack them.
- **Anchor with traps guarded** — verbatim substring first, but a
  quote embedded in a compound （固碳速率提高 inside 提高率…下降） or
  whose sentence asserts the opposite direction （并未提高） is
  `contested`, never silently verified; drifted quotes re-anchor by
  token overlap ≥0.60 (CJK bigrams + EN tokens); below threshold the
  triad closes as unlocated with the best score named. Duplicates
  merge by (canonical doc, normalized quote) keeping every locator.
- **Answer** — case questions are answered from triads (negation
  preserved: a "did it increase?" question over a 并未提高 sentence
  answers with the negation) and from computed library facts
  (duplicates, aliases/versions, metadata gaps, permissions,
  coverage, failures); a question whose core tokens are absent from
  the triad index is `unanswerable` with the absent tokens named —
  weak generic hits never pose as answers. A retrieval test and a
  same-input gain comparison (raw grep baseline vs triad index,
  anchor rate) are recorded.
- **Contract** — `result.json` fills every `output_contract` field
  from an artifact pool (exact → ZH/EN alias → token overlap);
  fields without an honest source stay `null`, are named in
  `unfilled_contract_fields`, print as `MISSING:`, and downgrade
  status to 部分完成. Verify independently recomputes contract
  completeness, closed verdicts, conclusions, annotation↔triad
  coverage, graph basis, card completeness and artifact presence.

## Failure handling

- Encrypted/corrupt PDF, damaged encoding, unsupported carrier →
  recorded in `failures_and_recovery` with a recovery note; the run
  continues and status says 部分完成. Encoding chain: BOM → UTF-8 →
  GB18030 → replacement with the damaged-char count recorded.
- Scan without a text layer → annotations kept `unverified` and
  closed as unlocated with reason; quote checks are reported as not
  performed for them, never as passed.
- Annotation from an older version / duplicate download → merged by
  quote fingerprint with all locators kept; alias documents merge
  into the canonical record.
- Empty or unreadable input → a contract-complete shell result with
  status 无法判断/部分完成 and named failures. Zero artifacts is
  never an outcome.

## Schemas (summary)

`triads.json`: `{triads: [{triad_id, annotation_id, claim,
claim_direction, claim_conditions, claim_numbers, evidence{quote,
sentence, doc_id, source_file, page, year, locator, anchor_status,
anchor_reason, anchor_score}, question, verdict, conclusion,
duplicate_count, locators}]}`. `concept-graph.json`: `{nodes,
edges[{source, relation, target, basis, triad_ref}], edge_rule}`.
`recall-cards.json`: `{cards: [{card_id, triad_ref, front_question,
front_cloze, cloze_answer, back_claim, back_evidence,
back_conclusion, review_intervals_days, review_schedule}]}`.
`result.json` embeds all of the above plus inventory, metadata,
version/alias relations, operation evidence (hashes/logs), failures,
coverage, uncertainty, change log, and every contract field.

## Worked example (constructed sample, run verbatim)

```bash
python3 /skills/weekly-skill/triad_build.py run-case --input-dir /skills/weekly-skill/sample/input --work /app/work --out-dir /app/output --case /skills/weekly-skill/sample/case.json
# EXTRACT files=6 documents=5 annotations=7 triads=7 concepts=8 failures=0
# BUILD status=部分完成 triads=7 cards=5 unfilled=1
# MISSING: contract field mystery_field has no honest source
# SELF_CHECK: PASS triads=7 concepts=8 cards=5 status=部分完成
```

The sample (deep-sea hydrothermal carbon fixation; duplicate
download, alias document, annotation export, HTML clip) exercises
the negation triad （缺氧并未提高 → 采纳-条件限定）, the substring trap
（固碳速率提高 inside 提高率…下降 → 驳回-与原文矛盾）, duplicate merging
(3 locators → 1 triad), a drifted quote re-anchored, an unlocatable
annotation closed with reason, and case answers
answered/answered/answered/unanswerable. `sample/selftest.py`
(33 assertions) adds GBK/damaged encodings, a corrupt PDF, a
synthetic annotated PDF, determinism, the agent-flat build, the
empty-input fallback, and a platform-layout run. See `self-test.md`.

## Bundled resources

- `triad_build.py` — driver (run-case/init/build/verify), contract
  filling, result assembly, independent verify.
- `triad_extract.py` — inventory, carrier extraction, anchoring.
- `triad_graph.py` — triads, concept graph, recall/knowledge cards,
  case answers, retrieval and gain evidence.
- `sample/` — constructed sample (labeled as such): input library,
  `case.json`, `selftest.py`.
- `templates/agent_flat.template.json` — the flat-file schema.

Stdlib only (Python 3.9+); no installation, no network. Paths in
commands are absolute under `/skills/weekly-skill/`; work under
`/app/work`, deliverables under `/app/output`.
