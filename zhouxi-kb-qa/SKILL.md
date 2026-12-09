---
name: zhouxi-kb-qa
description: Answer questions from a research knowledge base (mixed-format file collection with duplicates, historical versions, aliases and administrative notes) by building a three-route evidence graph — trigram lexical index, numeric/entity anchor index, version-graph expansion — typing every sentence-proposition pair as SUPPORTS/CONTRADICTS/MENTIONS/ABSENCE with concept-aware polarity binding, then running a backward contradiction search over every supported value. One command inventories the corpus across six dimensions, drafts per-proposition verdicts with verbatim quotes and locators (page, table/row, sheet/row, slide, paragraph, json_path), adjudicates conflicts only on cited warrants, and writes a contract-complete result.json. Use when answers must be verifiable against a specific corpus, including honest not-in-KB verdicts.
---

# Research Knowledge-Base QA — 科研知识库问答 (zhouxi)

## Main path — 3 steps (do these first, in order)

### Step 1 — Run the one-command pipeline

```bash
python3 /skills/weekly-skill/run.py run --case /input/case.json --task /input/task.md --input-dir /input --out-dir /app/output --work-dir /app/work --auto
```

Exit-code semantics: exit 0 whenever `result.json` is written (a partial
result with honest MISSING items included); nonzero only when no result
could be written or the built-in verify fails.

This writes a contract-complete provisional set to `/app/output` first
(so a deliverable exists even if you stop here), then: discovers the
corpus, manifest, questions and operation requests under `/input`;
inventories every file across six dimensions (file type, metadata
fields with sources, directory hierarchy, duplicates by SHA-256 +
normalized text, version chains with supersession edges, permissions
+ provenance); extracts text from text/CSV/JSON/HTML/XML, PDF
(operator-stack Tj/TJ parsing, Flate/ASCII85/ASCIIHex stream decoding
by declared filter, block-scoped ToUnicode CMaps incl. array-form
bfrange, page locators), DOCX (paragraphs, tables, footnotes,
headers/footers), XLSX (sheet/row, data rows labelled `header=value`),
PPTX (slide) and ODT; auto-applies supplied recovered texts and
alias decisions, recording every operation; decomposes each question
into propositions and builds the evidence graph (below); drafts
answers, writes `/app/work/review_checklist.md` with every MISSING
item, finalizes `result.json` with `case_id` + every
`output_contract` field, and prints the MISSING list and
`SELF_CHECK: PASS/FAIL`.

### Step 2 — Review; edit only the one flat file

Read `/app/work/review_checklist.md`. Verify each SUPPORTS sentence
really answers its proposition (value, polarity, stage, version) —
the checker verifies presence, you verify support. To change
anything, edit only `/app/work/agent_edits.jsonl` (one flat file,
one JSON object per line): set a claim's `action` to `drop`, or to
`reword` with a `text` field (quotes and locators stay verbatim).
Every other field is derived by the build command.

### Step 3 — Build and verify

```bash
python3 /skills/weekly-skill/run.py build --case /input/case.json --work-dir /app/work --out-dir /app/output
```

Build applies the flat edits, honestly downgrades verdicts the
remaining evidence cannot support, re-derives direct answers,
proposition tables, gaps, follow-ups, confidence (written rules,
auditable basis) and the baseline comparison, refills the contract,
prints the MISSING list, and must print `SELF_CHECK: PASS`. Exit
codes: 0 complete, 1 partial deliverable written (limits named in
`result.json`), 2 bad input.

## Method — three-route evidence graph + backward contradiction search

1. **Propositions.** Each question splits into propositions
   (multi-quantity questions on 和/与/及/， with 分别 or dual markers;
   leading context fragments merge into their proposition). Each
   proposition carries a requested kind (numeric, p-value, status,
   entity, date, list, comparison, method, reason, general) —
   ASCII kind markers match on word boundaries, so `candidate` and
   `sometimes` never read as date/time.
2. **Three candidate routes.** R1: character-trigram lexical index
   (CJK concepts segmented on stop substrings — 实际采集了多少样本 →
   实际采集 + 样本 — and matched by substring/trigram overlap, so
   concepts of ≥3 chars like 溶解氧饱和度 are findable). R2:
   numeric/entity anchor index (sentences carrying an answer-bearing
   value for the kind). R3: version-graph expansion (latest-only by
   default; history questions see all versions labelled; a
   searchable-latest fallback answers provisionally from the newest
   readable version when the true latest is unreadable, and the
   verdict is downgraded to `partially_answered` with the gap named).
3. **Typed edges.** A sentence SUPPORTS a proposition only with
   concept coverage ≥ 0.5, a compatible value (unit-family guard: a
   temperature never settles a count; years, date parts and 表3-style
   reference numbers are not values unless a date is asked), a
   relation cue or concept-value adjacency (a short value sentence
   inherits its heading's concepts), affirmed polarity, and
   stage/version compatibility. Polarity is concept-aware negation
   binding scoped to the value-bearing clause: `水温未达到18°C` is
   negated, `无菌采样条件下水温为18°C` stays affirmed (compound
   exclusions), `showed no contamination` does not negate a
   temperature value because `no` binds `contamination`, not a
   proposition concept. Status values match longest-marker-first on
   word boundaries (`not available` → unavailable, `incomplete` →
   incomplete). Topical sentences without the requested value are
   MENTIONS with `why` reasons; passages stating the value is not
   yet available are ABSENCE edges — positive evidence for
   `not_in_kb`. A p-value proposition accepts only explicit
   `p = …`, so a 0.05 significance level never settles it.
4. **Backward contradiction search.** Every SUPPORTS value is
   re-searched against the whole corpus: same quantity qualifier,
   same unit family, different value, independent source (duplicates
   and superseded versions excluded) creates a CONTRADICTS edge. A
   distinguishing-modifier guard keeps 保存温度 (storage, 4 °C) from
   contradicting 水温 (water temperature).
5. **Verdicts read off the graph.** `answered` (every proposition
   settled), `partially_answered`, `not_in_kb` (no settling
   evidence; nearest evidence cited with why-not reasons and the
   document that would settle it named), `conflicting_evidence`
   (both sides cited). Conflicts adjudicate only on a warrant in
   the materials: an explicit correction/supersession passage
   governs; a planned-vs-actual stage contrast is presented with
   stage labels; version discipline settles only when every
   contradicting edge is an older version-chain member — a
   non-versioned memo contradicting the newest protocol stays a
   live conflict. Every proposition ends settled, conflicting,
   weak or absent — there is no pending bucket.

Outputs in `/app/output`: `result.json` (case_id + all contract
fields; unfillable fields stay `null`, are listed in
`unfilled_contract_fields`, and force status 部分完成）, `answers.md`
(direct answer first, each sentence mapped to claim_ids),
`answers.json`, `kb-index.json`, `evidence-graph.json` (typed edges
with why-reasons), `qa-log.json`, `citation-check.json` (verbatim
quotes, numbers present or arithmetically derived, locators),
`conflicts.json`, `baseline-comparison.json` (naive top-coverage
baseline vs the graph pipeline on the same input).

## Failure handling

- **Scan without text layer / unsupported binary** → inventoried
  with status, excluded visibly, named in affected gaps; supply
  extracted text under `recovered/` and re-run Step 1 (the repair
  is recorded as `text_recovered` + `index_rebuilt` operations).
- **Permission denied** → path and error recorded; access controls
  are never bypassed; answers state the file was not searchable.
- **Empty corpus / no questions found** → inventory plus honest
  `not_in_kb`/partial result naming what is missing.
- **Version conflict** (note vs filename chain) → both sides
  presented labelled; no silent pick.
- **Tool failure mid-run** → the provisional set written at Step 1
  start is the deliverable; `uncertainties` names the failed step.

## Worked example (sample corpus, verbatim commands)

The sample (constructed, labelled as such) is a wetland
water-quality corpus: protocol v1 (80 samples, DO threshold
5.0 mg/L, 16 °C), protocol v2 (100, 6.5 mg/L, 18 °C, storage 4 °C,
site 湖滨湿地站）, a byte-identical v2 copy, a monitoring memo (97
collected, water 17 °C, p-values pending), a correction notice
(DO threshold corrected to 6.0 mg/L), and a budget distractor with
year/table-number traps. Seven questions cover correction
adjudication, multi-hop comparison, not-in-KB, conflict, entity,
CJK ≥3-char absence, and storage-vs-water separation.

```bash
mkdir -p /tmp/zxkb/input/corpus
cp /skills/weekly-skill/sample/corpus/* /tmp/zxkb/input/corpus/
python3 -c "open('/tmp/zxkb/input/corpus/scanned_report.pdf','wb').write(b'%PDF-1.4\n% stub scan, no text layer\n')"
cp /skills/weekly-skill/sample/case.json /tmp/zxkb/input/case.json
cp /skills/weekly-skill/sample/task.md /tmp/zxkb/input/task.md
cp /skills/weekly-skill/sample/manifest.json /tmp/zxkb/input/manifest.json
python3 /skills/weekly-skill/run.py run --case /tmp/zxkb/input/case.json --task /tmp/zxkb/input/task.md --input-dir /tmp/zxkb/input --out-dir /tmp/zxkb/out --work-dir /tmp/zxkb/work --auto
cat /tmp/zxkb/work/review_checklist.md
python3 /skills/weekly-skill/run.py build --case /tmp/zxkb/input/case.json --work-dir /tmp/zxkb/work --out-dir /tmp/zxkb/out
```

Expected: Q1 answered (correction governs 6.0 mg/L), Q2 answered
with a synthesized "differ by 3" claim, Q3 not_in_kb (0.05 level
does not settle a p-value), Q4 conflicting_evidence (18 vs 17 °C;
storage 4 °C excluded by the modifier guard), Q5 answered
（湖滨湿地站）, Q6 not_in_kb with absence evidence （溶解氧饱和度
matched), Q7 answered (storage 4 °C); contract fills 11 of 12
fields (`journal_submission_id` deliberately unfillable → status
部分完成）; `SELF_CHECK: PASS`. `sample/selftest.py` (35/35)
additionally locks in the trap classes: PDF TJ/hex/CMap/
ASCII85+Flate variants generated at runtime (the package ships no
PDF), polarity binding both ways, CJK ≥3-char matching, substring
and year traps, heading-context values, XLSX header labelling, and
the searchable-latest provisional fallback.

## Tool reference

Stdlib-only, deterministic. Modules: `run.py` (discovery,
provisional set, drafting, contract filling, build/verify),
`ledger.py` (six-dimension inventory, version graph, chunking),
`mine.py` (PDF/Office/text extraction), `graph.py` (propositions,
three routes, typed edges, polarity, backward search, verdicts).

```
python3 run.py run   --case case.json --task task.md --input-dir DIR --out-dir DIR --work-dir DIR [--auto]
python3 run.py build --case case.json --work-dir DIR --out-dir DIR
```

## Configuration

Recorded in `result.json` evidence and adaptable per run: chunk
granularity (paragraph default; CSV/JSON/XLSX record-level),
settling thresholds (coverage ≥ 0.5 + compatible value + relation +
affirmed polarity + stage/version compatibility), version policy
(latest-only default; history questions use all versions),
duplicate handling (canonical-cite; a duplicate is excluded only
while its canonical copy is searchable), answer language (match
the question; claims stay quote-anchored in the corpus language).
Configuration may tune retrieval but never relaxes verbatim
quotes, polarity binding, the backward contradiction search, the
not-in-KB rule, or the verify gate.

## Honest limits

- Edge typing is lexical/mechanical: polarity binding is
  clause-scoped and concept-aware, not syntactic — a negation aimed
  at a different noun inside the same clause can still mislead, so
  the Step 2 read-back remains mandatory. Draft claims are
  extractive quotes; the checker verifies presence and arithmetic,
  not full semantic support.
- Trigram retrieval beats bigram tokenization for long CJK
  concepts, but synonym-distant paraphrases can still miss and
  surface only as MENTIONS nearest evidence rather than hidden.
- Conflict qualifiers are lexical: quantities distinguished only by
  a distant modifier can still merge despite the
  storage/incubation modifier guard; absence of a CONTRADICTS edge
  is not proof of consistency.
- PDF extraction covers Flate/ASCII85/ASCIIHex streams with
  operator-stack Tj/TJ parsing and ToUnicode CMaps; LZWDecode
  streams and image-only scans yield recorded coverage gaps, not
  text. DOCX tracked changes are not read; XLSX/PPTX/ODT
  extraction is cell/paragraph-level.
- Version detection from filenames is a heuristic; manifest
  declarations override it, and chains the tool cannot justify are
  left unmerged for the agent to record as conflicts.
