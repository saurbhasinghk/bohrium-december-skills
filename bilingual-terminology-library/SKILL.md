---
name: bilingual-terminology-library
description: Build, audit and maintain a Chinese–English terminology library for a declared scientific domain. Collect candidate terms from provided sources, verify Chinese–English concept correspondence against original usage and definitions, merge duplicate word forms with justification, route unverified entries to a pending table with reasons, and output terms.json/pending.json/sources.json/evidence.json/changes.json/run-log.json/summary.md with per-term traceable evidence (literature identifier, short original quote, specific locator, reading scope). Run scripts/validate.py before delivery; never guess or pad terms to reach a quantity target.
---

# Bilingual Terminology Library — 中英术语库建设与维护 (v2)

## 0. Non-negotiables

- No fabricated terms, definitions, quotes, locators or sources. A quote is copied
  from a source actually read; the reading scope states exactly what was read
  (abstract / definition entries / named sections), never "full text" by default.
- Quantity targets are planning figures, never quotas. Fewer verified terms beat
  a padded table. Offline cases make no network-retrieval claims.
- A simulated legacy table is audit material, never presented as one's own result.
- Source cards and sources.json are the same material in two forms; never
  double-count them as two independent sources. The same paper reached through
  two entries (different URLs/IDs) is ONE source: deduplicate by DOI, else by
  normalized title+authors+year, and record the duplicate entry in run-log.
- `collected` means the compiler included the entry; review status is separate.
  Passing structural checks is not academic verification — say so in summary.md.

## 1. Scope declaration (per task, in summary.md and input echo)

Declare: domain/sub-field, concept range, quantity target, usable sources,
network conditions, output directory. A domain skill answers only inside its
declared scope; out-of-scope requests are recorded as `out_of_scope` in
run-log, not improvised.

Source-handling status vocabulary (use exactly):
`missing` (not provided) · `unread` (provided, not yet read) ·
`access_failed` (access attempted, failed) · `concept_mismatch` (only when
concepts genuinely do not correspond).

## 2. Output contract — exact schemas

Write all seven files into the case output directory (from input.json
`output_dir`, else `./output/<case_id>/`). Field names below are mandatory;
extra fields are allowed, missing mandatory fields fail validation.

### terms.json — array of verified entries
```json
{"id":"T001","zh":"比表面积","en":"specific surface area",
 "subfield":"气体吸附表征",
 "definition_zh":"单位质量固体所具有的表面积，吸附法中由等温线按模型计算。",
 "definition_en":"Surface area per unit mass of solid, evaluated from an isotherm with a stated model.",
 "usage_boundary":"模型依赖量（须注明 BET 等模型）；与几何表面积不可直接等同。",
 "aliases":[{"form":"SSA","lang":"en","note":"abbreviation","status":"accepted"}],
 "correspondence":{"verdict":"exact","basis":"中英定义范围一致：均指单位质量表面积且均须注明评估模型。"},
 "evidence_ids":["E002"],"status":"collected","review_status":"compiler_checked"}
```
- `correspondence.verdict` ∈ `exact` | `partial` | `mismatch` | `uncertain`.
  Only `exact` (or `partial` with the difference written into usage_boundary)
  may enter terms.json. `uncertain`/`mismatch` go to pending.json.
- Alias `status` ∈ `accepted` | `deprecated` (旧称不推荐) | `abbreviation`.
  Every merged alias needs a `note` stating the merge justification.
- IDs are stable across versions; never renumber existing entries.

### pending.json — array of unconfirmed entries
```json
{"id":"P002","zh":"比孔容","en_candidate":"specific pore volume",
 "reason":"与孔容的归一区分在中文来源中不一致","needed_evidence":"一篇明确区分 pore volume 与 specific pore volume 的中文来源原文",
 "status":"pending"}
```
`reason` is mandatory and specific; `needed_evidence` states what would resolve it.

### sources.json — array
```json
{"id":"S001","identifier":"Thommes et al., Pure Appl. Chem. 2015, 87(9-10), 1051-1069","doi":"10.1515/pac-2014-1117",
 "title":"Physisorption of gases, with special reference to the evaluation of surface area and pore size distribution (IUPAC Technical Report)",
 "type":"standard","reading_scope":"公开摘要、术语定义条目与孔分类/等温线分类章节；未通读全文实验细节。","status":"read"}
```
`status` ∈ `read` | `unread` | `access_failed` | `missing`. Existing lexicons
used as resources add `version` and `usage_mode` and distinguish
pre-existing / evidence-supplemented / newly-added content.

### evidence.json — array
```json
{"id":"E001","source_id":"S001","quote":"micropores are pores with widths not exceeding about 2 nm; mesopores have widths between about 2 nm and 50 nm; macropores exceed about 50 nm",
 "locator":"IUPAC 2015 §2 孔分类定义（pore classification）","linked_terms":["T003","T004","T008","T009"],
 "supports":"T003/T004/T008 的宽度界限与 T009 孔宽的形状相关定义语境"}
```
Locator must name a section/page/table/figure, never just "正文". Quote ≥ a
full definitional clause; keyword occurrence alone never establishes a definition.

### changes.json — array (maintenance diffs; `[]` only for pure builds)
```json
{"term_id":"T004","change":"merge_alias","before":"中孔为独立条目","after":"中孔降为 T004 别名（deprecated）","reason":"同概念异词形，IUPAC 规范词为 mesopore/介孔","merge_destination":"T004"}
```

### run-log.json — object
Keys: `task`, `input_echo` (domain, concepts, target, network), `steps`
(array of {step, action, result}), `tools_used` (only tools actually used),
`raw_output`, `edits` (human edits keep raw output + edit record),
`validator` ({command, result}), `unfinished` (array), `conditions`.

### summary.md
Declared scope; counts table (verified/pending/merged/split); per-term table
(id, zh, en, evidence ids); method notes; correspondence decisions worth
flagging; limitations (reading scope, single-source risk, offline limits);
validator result line.

## 3. Workflow (all modes)

1. **Read the task** — domain, concept list/range, target, source constraints,
   output directory. Echo them into run-log.input_echo.
2. **Collect candidates** — from provided sources only. For each: original
   form, sentence/context, locator (section/page/table/figure).
3. **Verify concept correspondence** — compare definitions, not word overlap:
   same definition scope and boundary conditions?
   - Same concept, two word forms → merge: standard form is the term, other
     form becomes an alias with merge justification (changes.json in maintain mode).
   - One word form, two concepts → split into entries with distinct scope notes.
   - Shape-/model-dependent dimensions (e.g. pore width = diameter for
     cylindrical pores, wall separation for slit pores) → one entry whose
     definition and usage_boundary state the shape rule explicitly; do not
     leave it pending when the governing standard defines it.
   - Correspondence unproven → pending.json with reason + needed_evidence.
4. **Grade evidence** — an entry enters terms.json only with ≥1 evidence item
   carrying identifier, genuine short quote, specific locator, reading scope.
   Two independent sources preferred for contested correspondences; one
   governing standard (e.g. IUPAC) suffices for definitional entries, and the
   single-source limit is then stated in summary.md.
5. **Pending discipline** — insufficient evidence / disputed correspondence /
   inaccessible source / unclear boundary → pending. Never promote by guessing;
   never silently delete: access limits are recorded, entries stay pending.
6. **Cross-check relations** — every term.evidence_ids entry exists in
   evidence.json AND that evidence item's linked_terms contains the term
   (bidirectional); every evidence.source_id exists in sources.json; IDs stable.
7. **Validate, then deliver** — run `python3 scripts/validate.py <output_dir>`;
   fix every FAIL; paste the final validator output into run-log.validator.
   Save incrementally: write terms/pending as soon as the first verified batch
   exists, then refine (protects against step/time budget exhaustion).
8. **Record the run** — run-log.json per schema; changes.json for maintenance.

Budget guard: at most 40 agent steps / 20 minutes per case in the reference
configuration; on exceeding, deliver current results + unfinished-parts note.

## 4. Case modes

- **Audit (C01-style)**: given existing table + evidence + source cards, verify
  each row against its evidence; output cleaned table, pending items, per-item
  problems and revision basis (changes.json). Rows lacking academic sources
  (e.g. legacy notes) go to pending, not into the verified table.
- **Build (C02-style)**: from domain scope + concept themes + source materials
  (no ready-made answer table), determine standard expressions, boundaries and
  evidence links; state the actual collection scope completed.
- **Maintain (C03-style)**: apply change requests preserving stable IDs and the
  original version; output new version, pending items, changes.json with merge
  destinations and before/after values. Typical requests and handling:
  verify a correspondence (re-check definitions, update verdict+basis);
  merge duplicate word forms (alias + justification, destination recorded);
  same paper via two entries (deduplicate source, keep one source_id, note in
  run-log); check a boundary (state the governing definition and its
  conditions); add a new term (full evidence grading, else pending);
  explain missing full text (reading_scope downgraded, affected entries
  flagged, no fabricated quotes).

## 5. Efficiency & reuse

- Start from `templates/` (blank schemas + example input.json); copy, fill, validate.
- Batch candidates by sub-field; verify correspondence in one pass per source
  so each source is read once and all its evidence extracted together.
- New domain = new input.json (scope, concepts, sources); workflow, schemas
  and validator are domain-independent. Domain-specific decision rules (like
  the pore-width shape rule) belong in the entry's usage_boundary, not in code.

## 6. Gain claims discipline

Claim quality/efficiency gains only with a same-input, same-model, same-tools,
same-budget baseline comparison recorded in self-test.md (what the baseline
did wrong, what the skill fixed, validator output as the reproducible check).
Without a comparison, report results and capability only — never claim gains.
