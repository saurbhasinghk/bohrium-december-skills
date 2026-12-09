---
name: zhouxi-kb-qa
description: Answer questions from a research knowledge base (mixed-format file collection with duplicates, historical versions, aliases and administrative notes) by building a three-route evidence graph — trigram lexical index, numeric/entity anchor index, version-graph expansion — typing every sentence-proposition pair as SUPPORTS/CONTRADICTS/MENTIONS/ABSENCE with subject+facet+value-clause support binding, unit-normalized values, bound/detection-limit semantics, operation propositions (sum/mean/ratio/difference/share/percent-change/timeline) computed over cited operands, correction-chain and premise discipline, then running a backward contradiction search over every supported value. One command inventories the corpus across six dimensions, drafts per-proposition verdicts with verbatim quotes and locators (page, table/row, sheet/row, slide, paragraph, json_path), adjudicates conflicts only on cited warrants and otherwise presents both sides with a conflict basis, classifies uncertainty （证据不足/证据冲突/不可读/权限受限）, and writes a contract-complete result.json whose citations pass a support re-check, not mere presence. Use when answers must be verifiable against a specific corpus, including honest not-in-KB verdicts.
---

# Research Knowledge-Base QA — 科研知识库问答 (zhouxi)

## Main path — 3 steps (do these first, in order)

### Step 1 — Run the one-command pipeline

```bash
python3 /skills/weekly-skill/run.py run --case /input/case.json --task /input/task.md --input-dir /input --out-dir /app/output --work-dir /app/work --auto
```

Exit-code semantics: exit 0 whenever `result.json` is written and the
built-in verify passes (a partial result with honest MISSING items
included); exit 1 only on verify FAIL; exit 2 on bad input. Guard:
if a good result already exists in `/app/output` and the input paths
look mispointed (unreadable case, missing/empty input dir, no
questions, different case_id), the run refuses to overwrite it,
prints `GUARD: …`, and exits 2 with the previous result untouched.

This writes a contract-complete provisional set to `/app/output` first
(so a deliverable exists even if you stop here), then: discovers the
corpus, manifest, questions and operation requests under `/input`;
inventories every file across six dimensions (file type, metadata
fields with sources, directory hierarchy, duplicates by SHA-256 +
normalized text, version chains with supersession edges, permissions
+ provenance); extracts text from text/CSV/JSON/HTML/XML (UTF-8,
GB18030 and UTF-16 decoding, delimiter-sniffed CSV), PDF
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

Build applies the flat edits, re-derives proposition statuses and
verdicts from the claims that remain (dropping every support
unsettles the proposition; dropping every counter-claim settles it),
re-derives direct answers, proposition tables, gaps, follow-ups,
confidence (written rules, auditable basis) and the baseline
comparison, refills the contract, prints the MISSING list, and must
print `SELF_CHECK: PASS`. Build first cross-checks the existing
output set: a drifted or tampered `result.json` fails with
`FAIL: pre-existing output drift: …` and is never silently
overwritten — re-run Step 1 to regenerate from input. Exit codes: 0
whenever `result.json` is written and verify passes (partial results
included), 1 verify FAIL, 2 bad input / guard refusal. A standalone
cross-check is also available at any time:

```bash
python3 /skills/weekly-skill/run.py verify --case /input/case.json --out-dir /app/output --work-dir /app/work
```

Verify compares `result.json` against `answers.json`,
`citation-check.json`, `conflicts.json` and `kb-index.json`,
recomputes citation support from the work ledger by re-typing every
cited quote against its proposition (a verbatim quote that does not
support the proposition fails), recomputes operation arithmetic
from the cited operands, checks that every settled value is
traceable to its cited quotes under unit normalization (bounds,
composites and conversions included), that a settled proposition
carrying counter-evidence has an adjudication warrant, that the
direct answer is exactly what the propositions and claims derive,
and that verdicts match proposition statuses. Because `result.json`
is the contract file a scorer reads, verify also cross-checks its
own answer payloads entry by entry: every `directAnswers` entry
(canonical key, contract alias, or any field carrying the same
shape) must carry the same `direct_answer` and `answer_sentences`
as `answers.json` and as the propositions+claims derive, and every
answers-carrying contract field must agree on verdict, proposition
settled values and claim text+citations — editing `result.json`
alone (e.g. 6.0 → 9.9 mg/L) fails with a named drift such as
`Q1 result directAnswers direct_answer drift vs answers.json`.
Text comparison normalizes whitespace only (trim + collapse runs);
numeric formatting, units, punctuation and wording differences are
drift. Build is bound by the same gate: its drift check runs this
verify on the existing output set before overwriting, and the
freshly written set must pass it too (exit 1 otherwise). Build re-derives
proposition statuses from the remaining claims by value set:
dropping an operand unsettles its operation, dropping one side of
a stage/condition composite collapses it honestly.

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
3. **Typed edges with support strength.** A sentence SUPPORTS a
   proposition only when four bindings hold together: the subject
   concept is matched, every discriminating facet concept （阈值/
   饱和度/保存/浓度…) is matched, the value sits in a clause that
   names the facet (or inherits a heading, or follows a facet clause
   with a relation cue — 阈值经修订后，现为6.0 — or answers a
   subject+facet binding from a sibling sentence in the same chunk —
   溶解氧阈值见表1。表1列出溶解氧6.0 / 溶解氧阈值已更新。该值为6.0),
   and polarity/stage/version are compatible. Within one sentence
   the facet-clause value governs （溶解氧浓度为6.8，阈值为6.0 → 6.0).
   A measured value therefore never settles
   a threshold （溶解氧为6.8 does not answer 溶解氧阈值）, another
   quantity's threshold never settles this one （总氮阈值 ≠ 溶解氧阈值）,
   and a bare page number in another clause settles nothing
   （溶解氧报告共12页，阈值见附件）. Weak matches stay MENTIONS with
   `why` reasons naming the failed binding. Values are
   unit-normalized before comparison (6000 μg/L == 6.0 mg/L,
   64.4 °F == 18 °C; an answer asked in mg/L is converted and the
   original noted); years, date parts, 表3-style reference numbers
   and version numbers like `v2` are not values unless a date is
   asked; ranges are single values and a point inside a range does
   not contradict it; bound assertions keep their semantics
   （不得低于6.0 → ≥6.0, 未超过0.5 → ≤0.5, 未检出 with a stated limit
   → below the detection limit, never the limit value and never
   zero; two different same-direction bounds — ≥6.0 vs ≥6.5 — are
   different standards and conflict, while a measured point
   satisfying a bound does not contradict it); p-value propositions accept `p=`, `p值为`, `p<` and
   `p-value was` forms but never a bare significance level.
   `A与B分别为X和Y` binds values positionally to their subjects;
   an exception clause （除河口站外其余…) does not answer a question
   about the excepted party and is noted on general answers.
   Concepts are facet-deduped （溶解氧阈值 = 溶解氧 + 阈值）, multiword
   phrases are single concepts (`dissolved oxygen`), a facet-
   suffixed compound yields its analyte subject （铅浓度 → 铅 + 浓度）,
   and the asked unit family never comes from a single CJK char
   （饱和度 asks the ratio family). Polarity is concept-aware
   negation binding scoped to the value-bearing clause:
   `水温未达到18°C` is negated, `无菌采样条件下水温为18°C` and
   `未破损的样品水温为18°C` stay affirmed, `showed no
   contamination` does not negate a temperature value. Stage is
   read per value from its own clause （计划样本量为100份，实际采集97份
   settles both stages); stage facets are governed by stage
   compatibility, not facet presence （采集了97份 states an actual
   collection). Status values match longest-marker-first on word
   boundaries. List propositions collect every enumerated item
   across documents (one item per document included) and are never
   contradicted by another list item. Passages stating the value
   is not yet available are ABSENCE edges — positive evidence for
   `not_in_kb`.
4. **Operation propositions.** Comparison and synthesis questions
   are computed, not quoted: 合计/平均/相差/几倍/占比/百分点/增幅/
   哪个更高/时间顺序 collect operand values whose own clauses name
   the subject — or carry an entity/stage label with a matching unit
   family （湖滨站采集30份 is a sample-count operand even though the
   clause never repeats 样本； a staged dissolved-oxygen value never
   enters a sample-count diff) — label them by entity/stage/ordinal
   （湖滨站/计划/实际/第一次）, deduplicate duplicate copies, and
   compute over unit-normalized operands. Ratio/difference operands
   order by subject mention order in the question （溶解氧是总氮的几倍
   → 6.0/1.0 = 6); a stage-named aggregate （实际合计） sums only that
   stage. Aggregate statements （共采集97份 / 平均水温17.5) are
   results, not operands: when the source states the aggregate
   itself, the stated value governs and recomputation over parts is
   recorded in adjudication, never silently substituted. The direct
   answer states the derived result with its operands （相差为 3 份
   （由实际 97 份、计划 100 份 计算）; 增幅 12.5% is distinguished from
   10 个百分点； a share needs an explicit total). Same-label operand
   conflicts block computation and surface as conflicts. Date
   answers trim to the asked granularity （哪一年 → 2026, 几月 →
   2026-11).
5. **Backward contradiction search.** Every SUPPORTS value is
   re-searched against the whole corpus: same quantity qualifier,
   same unit family, unit-normalized different value, independent
   source (duplicates and superseded versions excluded) creates a
   CONTRADICTS edge. Candidates must name the subject and, for
   faceted quantities, the facet — a measured dissolved-oxygen
   value does not contradict a threshold. A distinguishing-modifier
   guard keeps 保存温度 (storage, 4 °C) from contradicting 水温；
   distinct stated conditions （夏季 28 vs 冬季 8) are a condition
   contrast, presented with labels, not a contradiction.
6. **Verdicts, adjudication, premises.** `answered`,
   `partially_answered`, `not_in_kb` (nearest evidence cited with
   why-not reasons; the gap names the missing document class, e.g.
   含统计检验 p 值的结果表）, `conflicting_evidence` (both sides
   presented with value, document, version and date, plus a
   conflict basis recording why correction/version/stage/condition
   adjudication did not fire). Adjudication needs a warrant: the
   latest correction in a correction chain governs
   （由5.0更正为6.0, and a correction-of-correction supersedes the
   earlier one; superseded values are annotated in the answer),
   unless a governed newer version postdates the correction, which
   reopens the conflict — a correction that explicitly names that
   newer version （更正v2版阈值…) governs it instead; an undated
   correction clashing with a dated chain cannot be ordered and
   surfaces as a conflict rather than being silently dropped;
   a stage contrast settles the asked stage,
   or presents 计划/实际 as a labeled composite when no stage is
   asked; version discipline settles only when every contradicting
   edge is an older version-chain member. Premise discipline: a
   question presupposing a version the KB does not hold （协议v3…)
   is corrected, not answered from v2 — only genuine version
   references trigger this （第3版/v3版/协议v3/版本3, or a bare vN
   when the KB holds versioned documents); ordinals like 第3次监测,
   第2组 and 第2章 are not versions and answer normally; a version-specific question
   that the KB does hold is answered from that version only; a
   presupposed number the evidence contradicts is corrected in the
   answer. Manifest aliases and note supersessions are applied to
   the version graph and recorded as operations. Every proposition
   ends settled, conflicting, weak or absent — there is no pending
   bucket. Uncertainty is classified per answer into 证据不足 /
   证据冲突 / 不可读 / 权限受限， and evidence independence counts
   duplicate copies once.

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
  `not_in_kb`/partial result naming what is missing (status stays
  部分完成； an empty corpus never reports 完成）.
- **Mispointed input paths** → when a good result already exists,
  run/build refuse to overwrite it (`GUARD: …`, exit 2) instead of
  silently replacing it with an empty or wrong-case result.
- **Tampered or drifted output** → verify/build cross-check
  `result.json` against the artifacts and recompute citation
  support; any drift fails `SELF_CHECK` and the output set is left
  untouched for inspection.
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

Expected: Q1 answered (correction governs 6.0 mg/L, superseded 6.5
annotated with its correction source), Q2 answered with the
difference stated in the direct answer （相差为 3 份， computed from
实际 97 and 计划 100), Q3 not_in_kb (0.05 level does not settle a
p-value; the gap names the missing p-value results table), Q4
conflicting_evidence (17 °C monitoring_memo vs 18 °C
wetland_protocol_v2 v2, both sides with provenance and a conflict
basis; storage 4 °C excluded), Q5 answered （湖滨湿地站）, Q6
not_in_kb with absence evidence, Q7 answered (storage 4 °C);
direct answers carry units; contract fills 11 of 12 fields
(`journal_submission_id` deliberately unfillable → status 部分完成）;
`SELF_CHECK: PASS`. `sample/selftest.py` (116/116) additionally locks
in the trap classes: PDF TJ/hex/CMap/ASCII85+Flate and nested-dict
variants generated at runtime (the package ships no PDF), polarity
binding both ways incl. same-clause unrelated negation, CJK ≥3-char
matching, substring/year/date/version-number traps, p-value forms,
ranges, correction old→new governing, stage-mixed sentences, list
enumeration, GBK decoding, DOCX/XLSX locator fidelity, heading
context values, the searchable-latest provisional fallback, the
mispointed-input guard, tamper/drift detection, honest
re-derivation after claim drops — and the v3 depth classes:
facet/subject/clause support binding (measured values and other
quantities' thresholds never settle), unit-normalized equality and
asked-unit conversion, bound and detection-limit semantics,
exception clauses, false-premise correction, cross-document
sum/ratio/share/percent/timeline computation, condition and stage
composites, correction-of-correction chains, respectively binding,
version-specific questions, hand-settled-conflict tamper
detection, and result-only `directAnswers` tamper detection
(editing the scored answer in `result.json` alone fails verify
and the build drift gate, naming the question and field), and the
v5 last-attempt classes: cross-paragraph anaphora binding that
never borrows another subject's facet or a bare measured value,
verify recomputing edges with the same chunk context the graph
used, negative/exponent/chinese-numeral value forms, compound
two-sided bounds, entity/group/position label binding （第2组，
处理后， 进水/出水）, modifier-group conflict separation,
contrastive negation （不是18而是17), concentration stated by a
bare measured value but never by a threshold or saturation value,
change-amount computation （提高了多少 vs 提高到多少） that never
settles on a lone operand, markdown-table rows as labelled
records and sum operands, and time-of-day operand labels.

## Tool reference

Stdlib-only, deterministic. Modules: `run.py` (discovery,
provisional set, drafting, contract filling, build/verify),
`ledger.py` (six-dimension inventory, version graph, chunking),
`mine.py` (PDF/Office/text extraction), `graph.py` (propositions,
three routes, typed edges, polarity, backward search, verdicts).

```
python3 run.py run    --case case.json --task task.md --input-dir DIR --out-dir DIR --work-dir DIR [--auto]
python3 run.py build  --case case.json --work-dir DIR --out-dir DIR
python3 run.py verify --case case.json --out-dir DIR [--work-dir DIR]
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
  a distant modifier can still merge despite the modifier-group
  guard (storage/incubation/inlet/outlet/ambient/air/body/oil/oven);
  absence of a CONTRADICTS edge is not proof of consistency.
- Anaphora binding crosses at most one paragraph boundary within a
  document, and only for anaphoric value sentences （该值/此值…): a
  facet stated in another file, or two paragraphs away, still
  surfaces as MENTIONS nearest evidence — an honest miss, never a
  borrowed settlement.
- PDF extraction covers Flate/ASCII85/ASCIIHex streams with
  operator-stack Tj/TJ parsing and ToUnicode CMaps; LZWDecode
  streams and image-only scans yield recorded coverage gaps, not
  text. DOCX tracked changes are not read; XLSX/PPTX/ODT
  extraction is cell/paragraph-level.
- Version detection from filenames is a heuristic; manifest
  declarations override it, and chains the tool cannot justify are
  left unmerged for the agent to record as conflicts.
