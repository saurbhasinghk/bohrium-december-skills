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
   / `驳回-与原文矛盾` / `无法定位-已结案` — with a conclusion sentence
   that restates the claim with its key numbers, conditions and
   evidence provenance (locator, page, year, document). Annotation
   kind, color and tags are carried into every triad, never flattened
   away. There is no pending bucket: unlocatable annotations are
   closed as `无法定位-已结案` with the reason, not left dangling.
   `存疑-证据冲突` is triggered mechanically only when two adopted
   triads assert opposite directions on the same metric *within the
   same scope* — same conditions, same subjects, same temperature
   context (both are downgraded with the opposing triad and locator
   named). Opposite findings under different conditions, organisms
   or temperatures are two scoped findings: both stay adopted
   (`采纳-条件限定`) and each conclusion cross-references the other
   with the distinguishing scope named. A quote occurring on several
   pages is `ambiguous` only when the occurrences materially
   disagree (direction or numbers differ); agreeing occurrences
   verify at the hinted/earliest page with the candidate pages kept
   in the anchor reason.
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
  recorded, never fatal. Each version group is delivered with member
  detail (year, hash, sentence count, anchored annotations), the
  current version (newest year, then highest version number) with
  its basis, and per-metric numeric changes across versions
  (e.g. 固碳速率 22.4 mmol → 24.1 mmol). Authors are recovered from
  stated text （作者张三 / by Li Si / X et al.) with provenance when
  sidecars lack them.
- **Extract per carrier** — PDF (stdlib, page-aware: page order from
  the `/Kids` list, each annotation keeps the page whose `/Annots`
  references it, covered text mapped from that page's runs under the
  rect, margin marks to the nearest line, Tj/TJ/hex strings with
  ToUnicode maps); DOCX comments with their ranged quote
  (`commentRangeStart/End`); HTML `<mark>` (including nested, script/
  style excluded) + title; JSON/CSV/TSV annotation exports
  (Zotero/Chinese field names, nested annotation lists flattened,
  BOM/UTF-16/GB18030); text-bearing JSON treated as a document, not a
  sidecar; Markdown/TXT `==highlight==` and `[批注 p.N]` margin lines
  (a margin note anchors to the nearest preceding sentence); page
  markers `[p.3]`/`第3页` give per-sentence pages; DOI/year/authors
  recovered from stated text with provenance when sidecars lack them.
  `doc_id` stays unique across versions and duplicate downloads (the
  stem is only the version-grouping key).
- **Anchor with traps guarded** — every verbatim occurrence is
  evaluated: a clean later occurrence beats a trapped first one, the
  annotation's page hint breaks ties, and a quote spanning a sentence
  boundary anchors to the joined sentences (never a verified anchor
  with an empty sentence). A quote embedded in a compound （固碳速率
  提高 inside 提高率…下降） or whose sentence asserts the opposite
  direction （并未提高/未提高， negation-prefix aware) is `contested`,
  never silently verified; a quote occurring on several pages is
  `ambiguous` → `存疑-证据冲突` only when the occurrences assert
  different directions or numbers — agreeing occurrences verify with
  all candidate pages named in the anchor reason. A document hint
  naming a work whose versions differ anchors to the version that
  actually carries the quote. Drifted quotes re-anchor by token
  overlap ≥0.60 (CJK bigrams + EN tokens + format-normalized numeric
  tokens, so 22.40 matches 22.4; ties broken by page hint, then by
  assertion agreement); below threshold the triad closes as
  unlocated with the best score named. Duplicates merge by
  (document sha256, normalized quote) keeping every locator, so a
  duplicate download never splits one annotation into two.
- **Answer** — case questions are answered from triads (negation
  preserved: a "did it increase?" question over a 并未提高 sentence
  answers with the negation) and from computed library facts
  (duplicates, aliases/versions with member detail and numeric
  changes, metadata gaps, permissions, coverage, failures). An
  answered question leads with the triad conclusion (claim, key
  numbers, conditions, provenance) and lists parallel adopted
  evidence on the same question; a top hit whose verdict is
  `存疑-证据冲突` yields a `partial` answer naming the conflict
  with the parallel evidence still listed; a question whose core
  tokens are mostly absent from the triad index is `unanswerable`
  with the absent tokens named and no citations — weak generic hits
  never pose as answers. Retrieval entrances are delivered as an
  index by concept / tag / source document / year / annotation kind,
  each probed in the retrieval test (misses recorded, never
  silent), plus a same-input gain comparison (raw grep baseline vs
  triad index, anchor rate). Concept terms are cut by walking left
  from metric/organism suffixes over noun characters only, so
  context never glues into junk concepts; relation edges require
  the actor concept adjacent to the relation cue （高温抑制酶活性
  never hangs an edge on a concept from an earlier clause), and
  cloze blanks prefer measured values (22.4 mmol) over temperatures
  (35°C). Knowledge cards carry each concept's key adopted claims
  with numbers, conditions and locators.
- **Contract** — `result.json` fills every `output_contract` field
  from an artifact pool (exact → alias matched against field name
  *and* description, ASCII aliases as whole tokens so `log` never
  fires inside `catalog` → token overlap); case parsing tolerates
  `case_id`/`id` keys, contract lists of `{field, description}`
  objects and questions as `{id, question}` objects (provided qids
  are preserved). Fields without an honest source stay `null`, are
  named in `unfilled_contract_fields`, print as `MISSING:`, and
  downgrade status to 部分完成 (a run with documents but zero triads
  never claims 成功）. Verify independently recomputes contract
  completeness and unfilled-list consistency, evidence-quote support
  inside its sentence, page/year types, duplicate-count consistency,
  coverage counts, graph endpoints and basis, card cloze integrity
  and adopted-only sourcing, answer counts and citation validity,
  status honesty, and cross-artifact consistency (tampering with
  `triads.json` or fabricating an evidence sentence fails).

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
  never an outcome; an unexpected pipeline exception also degrades
  to the shell (every case question closed as `unanswerable` with
  the failure named), and a missing input directory is recorded as
  an inventory failure, never silent.
- Mispointed rerun guard — when the input has no files and the
  output directory already holds a good result, `run-case` (and
  `build` without work state) refuses to overwrite it, prints a
  `GUARD:` line, and verifies the preserved result instead.

## Schemas (summary)

`triads.json`: `{triads: [{triad_id, annotation_id, annotation_kind,
annotation_color, annotation_tags, claim, claim_direction,
claim_conditions, claim_numbers, evidence{quote, sentence, doc_id,
source_file, page, year, locator, anchor_status, anchor_reason,
anchor_score}, question, verdict, conclusion, duplicate_count,
locators}]}`. `concept-graph.json`: `{nodes,
edges[{source, relation, target, basis, triad_ref}], edge_rule}`.
`recall-cards.json`: `{cards: [{card_id, triad_ref, front_question,
front_cloze, cloze_answer, back_claim, back_evidence,
back_conclusion, review_intervals_days, review_schedule}]}`.
`knowledge-cards.json` adds `key_claims` (adopted claims with
numbers/conditions/locators) and `conflict_triads` per concept.
`result.json` embeds all of the above plus inventory, metadata,
version/alias relations (with `version_groups_detail`: members,
current version, numeric changes), the retrieval index
(by_concept/by_tag/by_source/by_year/by_kind), operation evidence
(hashes/logs), failures, coverage (by verdict/kind/tag/color),
uncertainty, change log, and every contract field.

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
(69 assertions) adds GBK/damaged encodings, a corrupt PDF, a
synthetic annotated PDF, determinism, the agent-flat build, the
empty-input fallback, a platform-layout run, the v2 regression set
(negation prefixes, multi-page PDF provenance, DOCX ranged quotes,
same-scope conflict verdicts, the overwrite guard, verify tamper
detection) and the v3 set (scoped conflicts keep different-organism
findings adopted, agreeing multi-page occurrences verify,
version-carrying anchoring, tag/color preservation, clean concept
terms, adjacent-actor relation edges, author recovery, version
detail with numeric changes, measured-value cloze, retrieval
index). See `self-test.md`.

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
