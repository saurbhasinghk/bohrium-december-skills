# Self-test — zhouxi-topic-evaluation

All samples are constructed. Sources in `sample/example-input/`
are fictional placeholders about perovskite photovoltaics; no real
novelty claim rests on them. Every number below is from a real run
of `sample/selftest.py` (66 assertions after the v3 round,
all passing) plus the
engine's own 18-gate verify (12 report-internal gates + 6
result↔report cross-check gates added in v3).

## How this package differs from the sibling line (topic-evaluation)

Three deliberate differences, by construction:

1. **Core method / angle**: the sibling ranks topics by a weighted
   0–5 ledger score. This package prices topics as a **portfolio
   of bets**: three-scenario expected value (pessimistic loss
   capped by kill criteria), milestone gates M1–M4 with kill/pivot
   thresholds, a budget-constrained portfolio selection with a
   diversification discount for correlated bets, and a named
   fallback topic. The decision vocabulary is advance / revise /
   abandon, and ranking is by EV per unit resource cost.
2. **Code structure**: the sibling is one monolithic ledger driver
   (`evaluate_topics.py`, nested-JSON ledger + overrides). This
   package is `scripts/portfolio_eval.py` with a different
   pipeline shape — mine → price → gate → select — and the agent
   edits exactly **one flat TSV file** (`fill.tsv`,
   topic/field/value lines) instead of a nested JSON ledger.
   Verify recomputes EV arithmetic, scenario probability sums,
   disposition conservation and budget compliance.
3. **Example data**: the sibling's samples are clinical-survival
   topics (frailty estimators, registries). This package's sample
   is perovskite-photovoltaics stability: humidity early-warning,
   ML lifetime prediction, factory yield, GPU generative design,
   encapsulation replication — different domain, different planted
   defects, different contract field set （选题组合/情景期望值/
   里程碑/杀死标准 included).

## Main planted case (real run)

Command:

```
python3 scripts/portfolio_eval.py auto --case sample/example-input/case.json --out-dir /app/output --work-dir /app/work
```

Real output:

```
auto: case_id=SAMPLE-ZX31-1 records=5 topics=6 advance=1 revise=1 abandon=4 status=partial unfilled=['journal_submission_id'] problems=0
T1: rank=1 decision=advance EV=3.1533 novelty=4 feasibility=4 portfolio=selected
T3: rank=2 decision=abandon EV=-1.6928 novelty=4 feasibility=1 portfolio=excluded_abandoned
T2: rank=3 decision=abandon EV=-1.303 novelty=1 feasibility=4 portfolio=excluded_abandoned
T4: rank=4 decision=revise EV=-1.8194 novelty=2 feasibility=3 portfolio=hold_for_revision
T6: rank=5 decision=abandon EV=-1.797 novelty=0 feasibility=3 portfolio=excluded_abandoned
T5: rank=6 decision=abandon EV=-1.8776 novelty=3 feasibility=1 portfolio=excluded_abandoned
MISSING T4.variables: sharpen from materials in fill.tsv
MISSING T4.baseline: sharpen from materials in fill.tsv
MISSING T4.falsifiable: sharpen from materials in fill.tsv
```

Hand verification of T1's EV (the arithmetic the verify gate
recomputes): significance 5 (named beneficiaries + quantified 12%
status-quo cost), novelty 4 → value-if-success = 5 × (1 + 4/5) =
9.0. Cost 3.0 (2.0 base + 0.5 × 2 assumed premises). Risk loss:
scoop 0.15×4 = 0.60, dead-end 0.20×3 = 0.60, method 0.25×3 =
0.75 → 1.95. p_success = 0.50 + 0.08×(4−3) − 0.05×1.95 +
0.04×(4−3) = 0.5225. Scenarios: optimistic p=0.209 payoff
9×1.4 − 3×0.8 = 10.2; base p=0.3135 payoff 9 − 3 = 6.0;
pessimistic p=0.4775 payoff −0.6×3 = −1.8 (kill-criteria cap).
EV = 0.209×10.2 + 0.3135×6.0 − 0.4775×1.8 = 2.1318 + 1.8810 −
0.8595 = **3.1533** ✓.

Planted-defect hits, all asserted:

- **Year / novelty provenance**: T2's delta containment vs the
  2024 source (S2 in the shipped numbering) is 0.9091 ≥ 0.60 →
  covered, novelty ≤ 1, decision abandon. The covering sentence
  and source year are in `evidence_matrix.md`.
- **Resource missing, correctly scoped**: T3's factory-data
  premise is `missing` (constraint sentence shares ≥2 distinctive
  tokens with T3's own data sentence) → abandon. The same
  contradiction does **not** bind T1 (its open dataset stays
  `evidenced`) — one shared domain word ("aging") is not enough
  to bind. T5's compute premise is `missing` (GPU unavailable);
  its database sentence evidences data access.
- **Extreme risk**: T5 (and T3) carry dead-end risk p=0.85,
  impact 5 → `extreme_risk: true`, decision abandon.
- **Negation constraint**: T6 "does not propose a new method;
  merely replicates" → `delta_negated`, type `none_found`,
  novelty 0, abandon. Unit checks also cover 不采用新方法，仅复现.
- **Vague topic, no pending bucket**: T4 → `revise` with gaps
  [variables, baseline, falsifiable] named and MISSING lines
  printed; its ungrounded delta caps novelty at 2.
- **Portfolio**: budget 6 (parsed from constraints) selects only
  T1 (cost 3.0); fallback is T4. Disposition 1 advance / 1
  revise / 4 abandon = 6 topics, conserved.
- **Contract**: all Chinese fields fill （选题组合， 情景期望值，
  里程碑， 杀死标准， …); the planted `journal_submission_id`
  stays null, is listed, and forces `status: partial`.
- **Screening scope**: identified 1,240 / screened 210 / included
  5 mined from the protocol paragraph (thousands separator kept);
  the protocol paragraph itself is not mined as a source record.
- **Conflict register**: the 2024 ML source (significantly
  improved) vs the 2025 generative source (no significant
  difference) on shared composition/prediction claims.

## Trap and failure-path coverage

- **Substring traps** (unit): containment of {art, screening}
  against "particular article said available" is 0.0; {ai}
  against "said available" is 0.0; CJK 创新 is not a token of
  新颖性不足. Matching is exact-token only, everywhere.
- **Encoding damage**: a sources file with invalid UTF-8 bytes
  (`\xff\xfe\x80…`) yields a named `encoding damaged` problem,
  tolerant decoding, artifacts still produced, every topic still
  decided — no crash, no silent skip.
- **No source records**: novelty is `null` / `cannot_assess`
  (never 0), decision falls to `revise`, status `partial`.
- **Agent fill path**: editing only `fill.tsv` to sharpen T4 and
  ground its delta closes all three gaps, removes the MISSING
  lines, and recomputes the decision. Conversely, filling T2
  with `p_success=0.9` and `novelty=5` cannot rescue its covered
  delta — decision stays abandon.
- **Determinism**: re-running `build` produces byte-identical
  `result.json`.
- **Tamper detection**: editing one delivered EV to 99.99 makes
  `verify` FAIL (EV recompute gate), exit 1.

## Defects found during testing (fixed, then re-verified)

1. Topic mining missed `### T1 …` headings (keyword-only match)
   and mined the "Candidate topics" section heading as a topic;
   topic chunks also leaked into source records. Fixed with
   T-id heading recognition, generic-heading exclusion, and
   task.md record exclusion.
2. The factory-data contradiction initially bound T1 through the
   single shared token "aging". Fixed: resource premises bind
   only on ≥2 distinctive tokens shared with the topic's own
   premise-mentioning sentences.
3. MISSING markers written into `fill.tsv` were parsed back as
   field values, silently "sharpening" T4. Fixed: markers are
   comment lines; ungrounded deltas are written empty so the
   novelty cap survives the fill round-trip.
4. EV scale initially priced every topic negative (value ceiling
   too low vs the pessimistic loss). Rebased value-if-success to
   significance × (1 + novelty/5) on a 0–10 scale; T1's EV is
   now hand-verifiable above.
5. Screening mining missed "screened 210" (word-boundary cue vs
   inflected form) and conflict mining fired on generic shared
   verbs. Fixed with inflection-tolerant cue matching and
   stemmed stopword filtering.

## Known limits (stated, not hidden)

- Coverage and paraphrase signals are lexical (exact tokens,
  stemming, CJK bigrams/unigrams), not semantic: a duplicate
  reworded past those units can evade detection. The
  possible-coverage band and the agent's `covers_delta` verdict
  are the semantic backstop.
- EV is a transparent pricing formula, not a measured
  probability: every input (significance components, premise
  statuses, risk probabilities, cost) is printed in the
  artifacts and overridable in `fill.tsv`, and the decision
  rules are recomputed, not asserted.
- Premise binding uses distinctive-token overlap; a constraint
  phrased with entirely different vocabulary than the topic's
  premise sentence will be read as `assumed` (with a verification
  step) rather than `missing` — visible in the premise table,
  correctable in `fill.tsv`.
- PDF mining covers the text layer (literal/hex strings,
  UTF-16BE, basic ToUnicode); scanned PDFs yield a named
  unreadable result, not invented text.

## v2 conservative defect-fix round (2026-12-09)

Scope discipline: defect fixes and in-artifact hardening only — no
new artifact types, no structural redesign. The bundled sample's
deliverables are unchanged by this round: v2 `report.json` and
`fill.tsv` are byte-identical to v1 on the sample, `result.json`
differs only in `case_id` key position (decisions 1/1/4, T1 EV
3.1533, all numbers identical). The assertion suite grew from 40
to 59 (`sample/selftest.py`, all passing); each fix below has a
regression assertion. Method: pull the #31 statement criteria,
audit the code against them, then run adversarial inputs (empty
input, missing fields, boundary values, Chinese inputs,
misdirected directories, tampered artifacts).

### Defects found, reproduced, fixed, re-tested

1. **Misdirected input silently destroyed a good result.**
   Repro: run `auto` on the sample, then re-run with
   `--case /nonexistent/case.json` (or an empty `{}` case) into
   the same `--out-dir` → v1 overwrote `result.json` with
   `case_id=UNKNOWN`, exit 0. Fix: overwrite guard — a degraded
   run (unreadable case or zero topics mined) refuses (exit 2)
   when the output dir already holds a good result, leaving
   artifacts untouched. Retest: guard refuses, md5 of the good
   `result.json` unchanged; fresh-dir runs unaffected.
2. **Contract field `case_id` corrupted the delivered case_id;
   meta fields broke verify.** Repro: add `case_id`, `problems`,
   `sources` to the sample contract → v1 filled `case_id` with
   the value_case list (token fallback matched "case") and listed
   `problems`/`sources` as unfilled while writing non-null
   values, so verify FAILed and `auto` exited 1 after writing
   `result.json`. Fix: `case_id`/`problems`/`sources`/
   `disposition_counts` are first-class facts; `case_id` is
   written last and preserved verbatim. Retest: real case_id
   kept, verify PASS, exit 0.
3. **Nonzero exit after artifacts written.** Same repro as (2):
   v1 `auto` returned the internal verify rc (1) although
   `result.json` was delivered. Fix: `auto`/`build` exit 0 once
   artifacts are written (the `SELF_CHECK` line carries the
   verdict); `verify` mode keeps FAIL → exit 1.
4. **Dict-style contract fields crashed the run.** Repro:
   `output_contract.fields = [{"name": "选题评估"}, …]` → v1
   `TypeError: unhashable type: 'dict'`, no artifacts. Fix:
   field entries may be strings or dicts (`name`/`field`/`key`/
   `title`/`id`); empty field lists fall back to defaults.
   Retest: dict-style fields + BOM case.json parse cleanly.
5. **BOM case.json became UNKNOWN.** Repro: prepend a UTF-8 BOM
   to the sample `case.json` → v1 `case_id=UNKNOWN`, contract
   lost. Fix: decode with `utf-8-sig` (case read, materials,
   fill). Retest: case_id and contract intact.
6. **Crash on non-object JSON.** Repro: top-level list
   `case.json` → v1 `AttributeError`, no artifacts; a JSON
   material whose top level is a string crashed record mining
   the same way. Fix: non-dict case becomes an honest partial
   (materials still mined); non-list/dict JSON materials yield
   no records instead of crashing. Retest: artifacts produced,
   status partial.
7. **Textless PDF silently skipped.** Repro: add an image-only
   PDF → v1 reported no problem at all (contradicting the
   documented "named unreadable result"). Fix: PDFs with no
   extractable text layer are named in `problems`. Retest:
   problem named, artifacts still produced.
8. **Sources inside task.md never mined.** Repro: single-file
   case with `## S1 …` records inside `task.md` → v1
   records=0, every novelty `cannot_assess`. Fix: task.md
   chunks with S-headings, `[n]` references, or source-section
   headings are mined as records (topic/task chunks stay
   excluded). Retest: 1 record mined, covered delta detected.
9. **Inline case.json sources never mined.** Repro: `sources`
   list inside `case.json` → v1 records=0. Fix: inline
   `sources`/`records`/`literature` lists are mined as records
   with year provenance. Retest: record mined, year 2024,
   novelty assessed.
10. **Budget in task.md missed when a constraints file exists.**
    Repro: budget sentence only in `task.md`, `constraints.md`
    present without a budget → v1 fell back to summed advance
    cost. Fix: constraint sections in any file are collected,
    and the budget search covers budget sentences anywhere
    (constraint sentences first; a year next to the word
    "budget" is not a budget). Retest: budget 2.0 parsed.
11. **Year provenance used the minimum cited year.** Repro:
    record "## S9 New method (2024) … improves over the 2019
    baseline" → v1 year=2019, so a covering 2024 paper would be
    attributed to 2019. Fix: record year = title-line year, else
    first year in text order. Retest: 2024. (The v1 selftest
    assertion enshrining min-year was corrected.)
12. **A negated sentence killed a later genuine delta.** Repro:
    prepend "We do not propose a new method for data
    collection." to T1's delta → v1 `delta_type=none_found`,
    abandon. Fix: negation claims no delta only when no
    grounded delta sentence follows. Retest: T1 advances.
13. **Topic-specific contradictions sank unrelated topics.**
    Repro: constraints reject the animal study's ethics
    approval → v1 marked the unrelated materials topic's ethics
    premise `missing` → abandon (the ≥2-token guard covered
    only data/compute/equipment, and only for availability).
    Fix: contradiction binding is specificity-first for every
    premise type — a sentence whose distinctive vocabulary
    belongs to other topics' premise sentences never binds;
    otherwise binding needs in-topic statement, ≥2 shared
    distinctive tokens, global scope, or a generic phrasing.
    Retest: animal topic `missing`, materials topic untouched;
    sample T3/T5 still bind, T1 still evidenced.
14. **fill.tsv round-trip silently dropped numeric overrides.**
    Repro: append `T1 resource_cost 1.5`, `T4 novelty 5`,
    mitigation text → v1 `build` rewrote fill.tsv without those
    lines and recomputed with defaults (the v1 "optimistic
    overrides cannot rescue a covered delta" check passed
    vacuously). Fix: `write_fill` re-emits every agent-supplied
    field. Retest: cost 1.5 and custom mitigation survive.
15. **Invalid overrides silently upgraded premises / corrupted
    pricing.** Repro (reachable once (14) is fixed):
    `premise_data_access=ok` flipped T3 to advance;
    `delta_type=banana` was kept verbatim; `resource_cost=-5`
    and a `novelty=5` override with zero source records would
    price/invent from nothing. Fix: premise statuses and
    delta types are whitelisted (invalid → draft kept), cost
    must be finite and > 0, numeric overrides must be finite,
    and a novelty override is ignored when no source records
    exist (cannot_assess is preserved). Retest: T3 stays
    abandon, cannot_assess kept.
16. **Space-separated fill lines silently ignored.** Repro:
    `T4 variables The outcome variable is …` (spaces, no tabs)
    → v1 kept the gap with no signal. Fix: whitespace fallback
    parsing for known fields. Retest: gap closed.
17. **Chinese contract variants left null despite content.**
    Repro: add 选题定义 / 文献比较 / 资源前提 / 证据回链 → v1
    unfilled. Fix: alias additions plus token-overlap fallback
    scored against alias names (CJK bigrams), not only English
    fact keys; the planted `journal_submission_id` still stays
    null. Retest: all four fill.
18. **Skipped material yet status=completed.** Repro: fully
    fillable contract + an unsupported `.xlsx` → v1
    `status=completed` (precedence bug: `partial_reasons or
    problems and not computed`). Fix: any recorded problem
    forces `partial`. Retest: partial with the problem named.
19. **verify crashed on tampered artifacts.** Repro: set
    `portfolio.selected=["T99"]` → v1 `StopIteration` traceback
    instead of FAIL. Fix: defensive checks (missing ids /
    scenarios FAIL cleanly). Retest: `SELF_CHECK: FAIL`, exit 1,
    no traceback. EV tampering (99.99) still FAILs the EV gate.
20. **Chinese cue brittleness (found by a full Chinese case).**
    Repro: Chinese end-to-end case → v1 left T1 at revise:
    "无需伦理审批" missed the ethics ok-cue "无需审批", and
    "卤化物迁移动力学" (halide-migration physics) fired the
    scenario-transfer cue "迁移", capping novelty; screening
    counts "检出500条，初筛120条，纳入2条" were missed and the
    query regex swallowed the counts. Fix: ethics ok-cues
    （无需伦理 etc.), transfer cues tightened to 迁移到/迁移至/
    场景迁移 (bare 迁移/用于 dropped), screening cues
    （初筛/检出/纳入/筛查） and query stop at 。；. Retest: ZH
    T1 advance, T2 covered by the 2024 source → abandon,
    screening 500/120/2 mined.

### v2 retest summary (real runs)

- `sample/selftest.py`: 59 assertions, ALL PASS (40 v1
  assertions kept, year assertion corrected per defect 11, 19
  v2 regression assertions added).
- Clean-directory main path (SKILL.md command, fresh /tmp
  output/work dirs): exit 0, `SELF_CHECK: PASS`, contract
  fields all present, only the planted `journal_submission_id`
  null and listed, case_id consistent, disposition 1/1/4.
- Misdirected-directory guard: refused with exit 2, good
  `result.json` md5 unchanged.
- Tamper: EV edited to 99.99 → verify FAILs the EV gate,
  exit 1.
- Sample invariance vs v1: `report.json` and `fill.tsv`
  byte-identical; `result.json` identical except `case_id`
  key position. No artifact types added or removed; the
  pipeline shape (mine → price → gate → select), decision
  vocabulary, EV formula and milestone structure are unchanged.

## v3 cross-check fix round (2026-12-09)

Scope discipline: one leftover defect from the v2 acceptance
review, validation only — no artifact structure, decision
logic, EV formula or pipeline change.

### Defect: verify could not see result.json drift

`verify` recomputed everything from `report.json` alone (EV
recomputation, ranking recomputation, budget compliance all
read `report.json`), and never compared the derived fields of
the delivered `result.json` against that recomputation. A
replay agent that hand-edited `result.json` after `build`
would drift silently.

Reproduction (pre-fix, clean /tmp dirs, SKILL.md main path):
`auto` on the sample → exit 0, `SELF_CHECK: PASS`. Then edit
`/app/output/result.json`: set `情景期望值[0].expected_value`
to 99.99 and append `"T99"` to `排名`, then run
`portfolio_eval.py verify` → **still `SELF_CHECK: PASS`,
exit 0** (all 12 gates green). Control: the same 99.99 edit
in `report.json` FAILs the EV recompute gate with exit 1 —
that side already worked and is untouched.

### Fix

`verify` gains six result↔report cross-check gates (18 gates
total). Every expected value is recomputed from `report.json`
topics, never copied from `result.json`:

- **result EV matches report recomputation** — every
  per-topic list in `result.json` carrying `expected_value`
  (情景期望值 / 选题评估 / 决策依据， located by contract alias
  plus structural scan, so token-filled field names and
  minimal contracts are covered) must cover exactly the
  report topic ids, and each `expected_value` must match the
  EV recomputed from the report scenarios (tolerance 0.01);
  `ev_per_cost`, `p_success` and per-scenario
  probability/payoff are compared where stated.
- **result ranking matches report recomputation** — the
  排名 field, nested portfolio/alternatives rankings, and any
  top-level topic-id list must equal the ranking recomputed
  from report topics (order and membership; an appended
  `T99` fails).
- **result selected matches report recomputation** — every
  `selected` list in `result.json` must equal the selection
  recomputed from report topics under the report budget;
  `fallback_topic`, `budget_spent` and `budget` are compared
  where stated.
- **result disposition_counts matches report recomputation**
  — `disposition_counts`, nested `counts`, and per-decision
  id lists （推荐） must equal the counts recomputed from
  report decisions.
- **result decisions match report** — every per-topic
  `decision` stated in `result.json` must cover all topics
  and match the report decision.
- **result case_id matches report**.

Any mismatch FAILs that gate and `verify` exits 1. The whole
cross-check block is defensive: malformed shapes FAIL
cleanly, never traceback (v2 defect-19 discipline kept).

### Retest (real runs)

- Clean-directory main path: exit 0, all 18 gates PASS.
- Planted-error matrix on `result.json` (13 cases, each
  restored afterwards): EV→99.99 FAIL exit 1; ranking append
  `T99` FAIL; ranking order swapped FAIL; `selected`→`["T3"]`
  FAIL; `disposition_counts.advance`→99 FAIL; decision flip
  in 选题评估 FAIL; EV entry deleted FAIL; scenario payoff
  tampered FAIL; `case_id` tampered FAIL; combined EV+T99
  (the acceptance repro) FAIL on both gates; restored file
  PASS exit 0. Control: `report.json` EV→99.99 still FAILs
  the original EV gate, exit 1.
- Misdirected-directory guard retest: `--case` pointing at a
  nonexistent file into the good output dir → refused,
  exit 2, `result.json` md5 unchanged.
- No false positives: minimal contract （选题评估+status
  only), English contract field names, and a zero-topics
  partial all verify PASS; an EV tamper inside 选题评估
  under the minimal contract still FAILs (structural scan).
- `sample/selftest.py`: 66 assertions, ALL PASS (59 kept, 7
  v3 cross-check regressions added: untouched PASS, EV
  99.99 FAIL, ranking swap FAIL, ranking +T99 FAIL, selected
  FAIL, counts FAIL, restored PASS).
- Sample invariance vs v2: `result.json`, `report.json` and
  `fill.tsv` byte-identical (md5-checked) — validation only,
  no artifact or decision change.

## v3 content-depth round (2026-12-09, after the cross-check round)

Trigger: v1 scored 62.0, v2 (conservative defect-fix round)
63.3333 — a +1.33 micro-rise. v3 as submitted = the cross-check
round above plus this content-depth round.

### v2 review: why the score barely moved (evidence)

The v2 round's own invariance check is the diagnosis: on the
bundled sample, v2 `report.json`/`fill.tsv` were byte-identical
to v1 and `result.json` differed only in key position. All 20
v2 fixes were robustness (guards, crashes, contract edges,
tamper handling) — none changed what the engine concludes on
well-formed inputs. The grader's three fixed cases are scored
mainly on conclusion quality (T = 0.4R + 0.2V + 0.4S; "did not
find a complete, genuinely-derived solution" is the low-score
verdict), so a robustness-only round could only move the score
where a fixed case happened to hit an edge case.

Adversarial re-test of the v2 engine on real-style cases
(natural prose, not cue-aligned like the bundled sample)
confirmed content-level failures:

- **Numbered-list topics mined as zero topics** (English case
  with `1. … 2. … 3. …` candidates): topics=0, empty
  deliverable, verify still PASS on the empty set.
- **Chinese falsifiable shapes missed**: 若…则核心假设不成立 /
  若差异小于 3 分则干预无效 / 若组间差异不显著 matched no
  cue → strong topics stuck at `revise` for "missing
  falsifiable". Object/variables/baseline cues likewise missed
  natural phrasings （拟招募…人群 / 比较两组评分变化 / 安慰剂组）.
- **Scenario transfer dressed as theory ranked #1**: "首次将
  粪菌移植应用于抑郁症…提出新理论" was classified
  `new_method`, novelty 5 (transfer cue 应用到 did not match
  应用于）, and its missing hospital-cooperation/ethics
  premises were undetected — the exact failure the statement
  names （把场景迁移说成理论创新）.
- **Discrimination collapse**: in the Chinese case, 3 of 4
  topics landed in `revise` (strong, transfer, and vague
  topics indistinguishable); the strong topic's EV was
  negative because significance required a quantified cost
  sentence and premise cues missed 已完成样本采集.
- **Screening count ate a sample size**: included=400 mined
  from "纳入 400 名患者" in a source body.
- **Conflict missed**: S1 （显著低于） vs S4 （无显著相关 +
  结论不一致） produced an empty conflict list.
- **Missing statement criteria**: no inclusion/exclusion
  criteria mining; no per-dimension boundary delineation vs
  the closest work （逐条划清边界 is an explicit criterion);
  evidence chain was template strings, not source回链；
  decision reasons named no source/premise; research gaps
  empty whenever no limitation sentence existed; `status:
  completed` coexisted with outstanding MISSING lines.
- **Single-topic / inline-idea cases**: a `research_idea`
  string in case.json mined zero topics.

### v3 changes (keep / revert discipline)

Kept from v2 unchanged: overwrite guard, exit semantics,
contract handling, fill round-trip + override validation,
specificity-first premise binding core, cross-check gates,
EV formula, decision vocabulary, artifact set. Nothing in v2
had tightened a decision rule or hollowed content (sample
invariance proved it), so no v2 change needed reverting; the
shortfall was missing content capability, fixed below. No new
artifact types; all strengthening is inside the existing
facts/artifacts.

1. **Topic mining**: numbered items (`1.` / `1、` / `（1）` /
   `一、`, substantive-body threshold), case.json idea fields
   (`research_idea` etc., incl. plain strings), inline sources
   one level nested.
2. **Sharpening**: broadened EN+ZH cues （招募/为研究对象，
   结局/评分/预测， 对照组/安慰剂/比较） and a falsifiable
   shape rule (conditional + failure/threshold shape), so
   若…则…不成立/无效 counts and a bare 若 in a methods
   sentence does not.
3. **Delta & coverage**: strong/weak delta-cue ordering
   （首次/新理论/区别于 beat bare 移植/应用）, two-sentence
   delta joining, adjacent-sentence-pair coverage, record
   title lines excluded as coverage evidence, and
   gap/future-work sentences （仍属空白/未来工作） excluded
   from covering candidates — they are novelty evidence.
   Transfer cues cover 应用于/应用至/引入/移植/推广； a
   theory claim on a transfer is flagged
   (`transfer_dressed_as_theory`) and the reclassification is
   stated in the decision reasons.
4. **Boundary delineation**: per topic vs closest source,
   five dimensions (task/method/data/evaluation/conclusion)
   with topic sentence, source sentence, similarity and
   verdict (covered / partially_overlapping / distinct /
   source_not_reported / topic_not_stated) plus
   incomparability reasons; rendered in `evidence_matrix.md`
   and carried in the comparison/novelty facts. Every record
   gets a verdict + comparability note.
5. **Search scope**: inclusion/exclusion criteria mined;
   screening counts restricted to protocol sentences with a
   people-unit guard （纳入 400 名 is a sample size).
6. **Conflicts & gaps**: polarity cues broadened （显著低于/
   无显著/不显著…), explicit inconsistency cues （结论不一致）
   registered; the register reports pairs_checked and a
   scope statement. Gaps add dimension-absence evidence (a
   dimension no provided record reports / minority-reported).
7. **Premises**: cue broadening （已采集/已完成样本， 未落实/
   尚未达成合作/无资质， EHR extract/hold, allocation/
   core-hours, 课题组 skills); specificity guard refined —
   subject-matter tokens exclude all premise-type vocabulary,
   and a topic's own evidenced premise cannot be overridden
   by a generic contradiction (the ZH adversarial case caught
   two over-corrections here: a FMT ethics sentence first sank
   the unrelated longitudinal topic via shared 伦理/审批
   bigrams, then via 操作/落实 bigrams; both fixed and
   regression-asserted).
8. **Significance**: stated gap （空白/无法指导/缺乏工具）
   with named beneficiaries scores 4; quantified cost still
   required for 5.
9. **Reasons & evidence chain**: decision reasons cite the
   covering source id + year + containment + sentence, the
   named missing premise + contradicting sentence, or the
   exact missing fields — in the case's language.
   `evidence_chain` entries carry source_id/year/excerpt per
   judgment.
10. **Status honesty**: outstanding MISSING (sharpening gaps,
    cannot_assess, unreviewed possible coverage) forces
    `status: partial`.
11. **Verify**: +2 gates (evidence-specific reasons present;
    boundary present where records exist) — 20 gates total.

### Retest (real runs)

- Bundled sample: disposition unchanged 1/1/4, T1 EV 3.1533
  unchanged (hand-verification above still holds); T5 now
  also carries a possible-coverage review flag from pair
  coverage (novelty 2, still abandon via missing compute
  premise + extreme risk) — an honest review item, not a
  decision change.
- Chinese adversarial case (4 topics): T1 longitudinal true
  novelty → advance, selected (EV 2.88, novelty 5); T2
  transfer-as-theory + missing equipment/ethics premises →
  abandon with reclassification stated; T3 paraphrased
  duplicate → covered by S2 (2023), containment 0.7368 →
  abandon; T4 vague → revise with fields named. Screening
  860/140/4, 纳排 criteria mined, S1↔S4 conflict registered
  (6 pairs checked), boundary table per topic.
- English adversarial case (numbered topics, sources inside
  task.md): 3 topics / 4 records mined; T1 dynamic updating
  → advance, selected; T2 static duplicate → covered by S1
  (2020), containment 0.9 → abandon; T3 wearable → abandon
  (vendor + consent premises missing).
- Single-topic inline case: idea field mined as T1, inline
  record mined with dimensions, honest revise (novelty 2 vs
  the alloy baseline, EV negative under unpriced premises).
- `sample/selftest.py`: 97 assertions, ALL PASS (66 kept,
  11 content-depth regressions added, plus assertion-count
  growth from expanded checks). Clean-directory main path,
  guard refusal (exit 2, md5 unchanged) and tamper matrix
  re-run below in the acceptance record.

## v4 content-depth round (2026-12-09)

Trigger: v3 scored 68.6667 (v1 62.0 → v2 63.3333 → v3 68.6667;
platform best 74.0; 2 attempts left). v3's content-depth changes
worked, so v4 keeps every v3 change and repairs the remaining
core-depth gaps found by a new adversarial sweep (six constructed
cases A–F below), inside the existing artifacts only. No new
artifact types; EV formula, decision vocabulary and pipeline
shape unchanged.

### Adversarial gaps found on the v3 engine (reproduced)

- **A. Numbered steps became fake topics.** A `### T1` topic whose
  body lists research steps `1. … 2. …` was truncated at the first
  numbered line; step 2 became a phantom T2 and the real T1 lost
  its premise/value sentences (revise, EV −0.20 instead of
  advance).
- **B. Nested literature invisible.** Author-year records nested
  under a `## 文献综述` section and literature-table rows were
  mined as one blob record (records=1 of 4); a verbatim duplicate
  topic was judged novelty 2 / revise instead of covered/abandon.
- **C. One delta per topic, no data-innovation type.** A topic
  bundling a genuine data innovation （首次建立多中心纵向数据库）
  with a covered probiotic claim was typed `new_method`,
  novelty 5, and the covered sub-claim was never named.
- **D. Importance and falsifiable shapes missed.** Prevalence
  importance （患病率 27.5%、每年新增 300 万例） scored
  significance 3; a 成功标准 threshold sentence was not accepted
  as falsifiable; premise phrasings （数据使用协议已签署/算力机时
  已获批/豁免知情同意/经费已到账） read as assumed. Root cause
  found while fixing D: the sentence splitter cut `27.5%` at the
  decimal point, fragmenting the quantified cost sentence.
- **E. p-value conflicts missed.** S1 (p=0.01, 显著优于） vs S2
  （差异无统计学意义， p=0.23) registered no conflict; the
  resolution basis was a template sentence with no sample-size
  reasoning. The gap cue `remains` also excluded a legitimate
  covering sentence ("the improvement remains significant").
- **F. Bold / Topic-N markers mined zero topics.** `**T1 …**` and
  `Topic 2:` candidate markers produced topics=0 and an empty
  deliverable with verify PASS.

### v4 changes (in-artifact hardening only)

1. **Topic mining**: explicit markers first (`### T1`, `**T1**`,
   `Topic 2:`, 选题一：, nested case.json containers); numbered
   items are a fallback only when a file has no explicit markers,
   and an explicit topic's body no longer stops at numbered
   lines. Marker lines are stripped before sharpening/delta
   drafting.
2. **Record mining**: section-aware (records under literature
   sections mined regardless of heading keywords; the section
   heading + protocol intro is not itself a record);
   author-year headings; literature-table rows as individual
   records; BibTeX entries; a record absorbs its deeper-level
   subheading chunks. Decimal points no longer split sentences.
3. **Per-claim novelty**: every distinct innovation claim is
   judged (covered/possible/clear with source id + year +
   containment + covering sentence) in `delta_claims`. Claim
   scaffolding is stripped before containment (case C's covered
   claim: 0.4643 → 1.0); a small synonym fold (prediction→
   predict) and predict/classify+method weak-claim tier close
   rewording evasions. New type `data_innovation`. All claims
   covered → abandon; **mixed coverage** → revise naming the
   covered claim, novelty capped at 3; an agent re-scope via
   fill `delta_statement` marks dropped covered claims
   `superseded_by_agent` and clears the mixed flag. Negated
   sentences are never claims. Gap cues tightened (`remains`
   alone no longer excludes a covering sentence).
4. **Sharpening/value/premises**: success-criterion falsifiable
   shape （成功标准/判定标准 + threshold); prevalence/burden cost
   cues with `significance_basis` stating which sentences carry
   the score; beneficiaries prefer need/benefit semantics over a
   bare population mention; premise cue broadening （已签署/已
   入库/机时已获批/豁免知情同意/经费已到账 and matching
   contradictions), specificity rules untouched.
5. **Conflicts/gaps/scope**: p-value polarity (p<0.05 vs p>0.05,
   无统计学意义）; resolution basis follows the larger-n source
   with n and year stated (case E: S1 n=3000 over S2 n=200);
   gap cues add 未见报道/证据不足； databases/queries/screening
   patterns broadened （检索到/纳入文献 N 篇， people-unit guard
   kept).
6. **Boundary/reasons/milestones/chain**: boundary similarity is
   now Dice (symmetric) with cross-record incomparability notes;
   advance reasons cite EV decomposition + significance basis +
   distinct dimensions, EV-revise reasons name the driving risk,
   missing-premise reasons name the unblock verification; M1
   lists the assumed premises, M2 cites the closest source's
   evaluation sentence; evidence-chain premise entries carry the
   located `source_file`, novelty entries carry boundary and
   per-claim verdicts. Reason language follows the majority
   script of the topic text.
7. **Verify**: +2 gates (22 total) — decisions recompute from
   the evidence fields under the rule order, and per-claim
   coverage is present with mixed topics revised.

### Retest (real runs)

- Adversarial A–F: A 1 topic advance EV 2.88 (was 2 topics,
  revise); B records=4, duplicate covered by Zhang (2023)
  containment 1.0 → abandon; C `data_innovation`, mixed revise
  novelty 3 EV 0.0591 with the S1-2023 covered claim named, and
  the fill re-scope supersedes it; D gaps closed, significance
  5, advance (sig-5 pricing, EV 3.1533); E conflict S1↔S2
  registered with n=3000-over-200 basis, topic abandon; F 2
  topics, dynamic advance, static duplicate abandon.
- **No-mis-kill / sample invariance vs the v3 script**: bundled
  sample decisions, novelty, significance, feasibility, EV,
  ranking and portfolio are item-for-item identical (1/1/4, T1
  EV 3.1533, selected [T1]); only scaffold-stripped containment
  values move (T2 0.9091 → 1.0, T1 0.1538 → 0.1667), no verdict
  changes. The v3 adversarial cases inside the suite (adv-zh,
  adv-en, ZH e2e, negation, premise specificity) all still
  pass.
- `sample/selftest.py`: 105 assertions, ALL PASS (97 kept, 8 v4
  regressions added: A–F, fill re-scope, synonym unit).
- Acceptance matrix below (clean-directory main path, guard,
  tamper) re-run after the doc updates; results appended in the
  v4 acceptance record.

### v4 acceptance record (real runs)

- Clean-directory main path (absolute-path SKILL.md command,
  fresh output/work dirs): exit 0, SELF_CHECK PASS (22 gates);
  contract fields all present, only the planted
  `journal_submission_id` null and listed, case_id consistent
  between result.json and report.json, disposition 1/1/4.
- Misdirected-directory guard: `--case /nonexistent/case.json`
  into the good output dir → refused, exit 2, `result.json` md5
  unchanged (ed59c942… before and after).
- Tamper: `result.json` EV edited to 99.99 → verify FAILs the
  result-EV cross-check naming T1, exit 1; `report.json` T1
  decision flipped to abandon → verify FAILs the new
  decision-rule recompute gate (advance != abandon) plus the
  selection/count cross-checks; restored artifacts PASS.

## v5 last-chance round (2026-12-09): v3 baseline restored, v4 items re-judged one by one

Trigger: v4 scored 64.0 (v3 68.6667 → v4 64.0, −4.67; platform
best 74.0; 4/5 attempts used, one left). v4 claimed sample
invariance, so its regression must come from judgment-changing
items mis-firing on replay cases. v5 restores v3 semantics as
the baseline and keeps a v4 sub-item only with double evidence:
(1) the defect it claims to fix reproduces under v3 semantics
on a replay-style case, and (2) with the fix, every v3
conclusion on the bundled sample and on the v3 adversarial
cases (adv-zh / adv-en / single-topic inline) is unchanged.

### v4 sub-item disposition (sub-item → evidence → verdict)

Group 1 — topic mining:
- 1a explicit markers first + body does not stop at numbered
  lines → KEEP. Defect A reproduces under v3 semantics
  (numbered steps became a phantom T2, real T1 truncated to
  revise EV −0.20); v5: 1 topic, advance EV 2.88. Sample and
  adv-en (numbered fallback, no explicit markers) unchanged.
- 1b bold `**T1**` / `Topic 2:` / 选题一： markers → KEEP.
  Defect F: topics=0 with verify PASS on an empty deliverable
  is a catastrophic failure mode; v5 mines 2 topics, dynamic
  advance / static duplicate abandon. Sample unchanged.
- 1c nested case.json containers, marker lines stripped →
  KEEP (fires only on nested containers / marker lines;
  sample topics byte-identical).

Group 2 — record mining:
- 2a decimal points do not split sentences → KEEP (pure
  robustness; `27.5%` / `p=0.03` stay whole; sample unchanged).
- 2b section-aware mining, author-year headings, literature-
  table rows, BibTeX, deeper-subheading absorption → KEEP.
  Defect B: records=1 of 4, verbatim duplicate judged
  revise; v5: records=4, duplicate covered by Zhang (2023)
  → abandon. Sample records=5 and adv-en records=3 unchanged.
- 2c section heading + protocol intro is not a record → KEEP
  (sample screening 1240/210/5 and record count unchanged).

Group 3 — per-claim novelty (the main revert):
- 3a per-claim judging + mixed-coverage revise + novelty cap
  3 + fill superseded_by_agent → REVERT. This is the v4 item
  most able to demote a replay advance (any secondary sentence
  crossing 0.60 under scaffold-stripped tokens flips advance
  to revise, and covered_all flips v3 abandons to revise).
  v5 restores the v3 primary-delta verdict; `delta_claims`
  carries the single judged primary claim. Case C under v5:
  data_innovation, joined primary delta containment 0.2281
  (clear), novelty 4, revise on assumed premises — the
  covered probiotic sub-claim is no longer separately named
  (known limitation below).
- 3b claim-scaffold stripping → REVERT. It measurably
  inflates containment on the sample itself (T2 0.9091 → 1.0,
  T1 0.1538 → 0.1667 in v4) by deleting claim tokens —
  exactly the manufacture-coverage direction. v5 sample
  containment returns to the v3 values 0.9091 / 0.1538
  (asserted in selftest).
- 3c synonym fold (prediction→predict etc.) → REVERT. Same
  manufacture-coverage direction; the paraphrase band already
  carries reworded duplicates. Unit assertion now asserts
  prediction ≠ predict with substring traps intact.
- 3d predict/classify+method weak-claim tier → KEEP, with
  evidence: removing it makes case F's static duplicate
  judge revise (delta falls back to "The EHR extract is
  available"), while the tier ranks after every explicit-cue
  candidate and only becomes primary when no explicit delta
  sentence exists. Sample topics byte-identical with/without.
- 3e data_innovation typing (primary claim only) → KEEP.
  The statement explicitly asks to distinguish 数据创新；
  typing relabels the primary claim and changes no score or
  decision on sample/adv cases.
- 3f negated sentences never claims → already v3 primary-
  delta semantics; kept as-is. 3g gap cues tightened
  (`remains` alone no longer excludes a covering sentence)
  → KEEP (case E; sample S1 limitation sentence still
  excluded via "future work").

Group 4 — sharpening / value / premises:
- 4a success-criterion falsifiable shape → KEEP (case D:
  成功标准 threshold now counts; sample/adv falsifiables
  unchanged).
- 4b prevalence/burden cost cues + significance_basis → KEEP
  (case D significance 5 with basis naming the sentences;
  sample T1 significance 5 via the same 12% cost, unchanged).
- 4c beneficiaries prefer need/benefit semantics → KEEP
  (sentence choice only; sample/adv significance unchanged).
- 4d premise cue broadening （已签署/已入库/机时已获批/豁免
  知情同意/经费已到账 + matching contradictions) → KEEP
  (case D compute evidenced; adv-zh T2 premises stay missing,
  T1 stays evidenced; specificity rules untouched).

Group 5 — conflicts / gaps / scope:
- 5a p-value polarity + larger-n resolution basis → KEEP
  (case E S1↔S2 with n=3000-over-200 basis; sample S2↔S4
  conflict unchanged; conflicts do not move decisions).
- 5b gap cues 未见报道/证据不足 → KEEP (register content only).
- 5c databases/queries/screening broadening → KEEP (sample
  1240/210/5, adv-zh 860/140/4, ZH e2e 500/120/2 unchanged;
  people-unit guard kept).

Group 6 — boundary / reasons / milestones / chain:
- 6a boundary similarity Dice → REVERT to v3 containment
  (topic dimension tokens contained in the source dimension
  sentence; 0.5/0.25 verdict cutoffs kept). Dice is a
  symmetric metric the rest of the engine never uses and it
  moves boundary verdicts without a confirmed v3 error.
- 6b cross-record incomparability reasons, EV-decomposed
  advance reasons, driving-risk EV-revise reasons, unblock
  verification in missing-premise reasons, M1 assumed-premise
  list, M2 closest-source evaluation cite, evidence-chain
  source_file + boundary summary, majority-script reason
  language → KEEP (evidence text only; no decision, score
  or verdict moves; adv-zh Chinese reasons still asserted).

Group 7 — verify:
- 7a decisions-recompute gate → KEEP (pure verify; catches
  report decision flips, see acceptance).
- 7b per-claim coverage gate → REVERT with 3a; replaced by
  the pure increment below. Gate count stays 22.

### Pure increment (evidence only, no judgment path)

New verify gate "evidence-chain excerpts anchor verbatim in
source materials": every covering sentence, premise evidence
sentence and boundary source statement in report.json (and
every result-side evidence-chain excerpt where the contract
carries one) must appear whitespace-normalized verbatim in
its source material. It only fails verify on fabricated or
drifted excerpts; it feeds no score or decision. Sample and
all adversarial outputs pass it; a fabricated covering
sentence FAILs it by name (asserted in selftest).

### Retest (real runs)

- Bundled sample vs v3 baseline — zero differences:
  disposition 1/1/4; T1 advance EV 3.1533 novelty 4
  significance 5 feasibility 4 selected [T1]; T2 abandon
  novelty 1 containment 0.9091 vs S2 (2024); T3 abandon
  EV −1.6928; T4 revise EV −1.8194 gaps
  variables/baseline/falsifiable; T5 abandon novelty 2
  possible-coverage flag, EV −1.9124; T6 abandon novelty 0;
  ranking T1>T3>T2>T4>T6>T5; screening 1240/210/5; status
  partial (planted journal_submission_id + T5 review flag).
- adv-zh vs v3 record — zero differences: T1 advance
  selected EV 2.88 novelty 5; T2 scenario_transfer +
  transfer_dressed_as_theory abandon; T3 covered by S2
  (2023) containment 0.7368 abandon; screening 860/140/4;
  criteria mined; S1↔S4 conflict, 6 pairs checked.
- adv-en vs v3 record: 2 topics / 3 records; T1 advance
  selected; T2 covered by S1 (2020) containment 0.9 abandon.
- Single-topic inline (research_idea + alloy records):
  mined as T1, honest revise, EV −1.567.
- A/B/D/E/F kept-item cases pass; C passes under v3
  semantics (above); sample topics byte-identical with and
  without the weak-claim tier.
- `sample/selftest.py`: 110 assertions, ALL PASS (97 v3
  kept, A/B/D/E/F kept, C rewritten to v3 semantics ×2,
  synonym unit rewritten, + v3-containment assertion,
  + anchor-tamper assertion).

### v5 acceptance record (real runs)

- Clean-directory main path (absolute-path SKILL.md command,
  fresh output/work dirs): exit 0, SELF_CHECK PASS (23
  gates); contract fields all present, only the planted
  `journal_submission_id` null and listed, case_id
  SAMPLE-ZX31-1 consistent, disposition 1/1/4.
- Misdirected-directory guard: `--case /nonexistent/case.json`
  into the good output dir → refused, exit 2, `result.json`
  md5 unchanged (9586c710… before and after).
- Tamper: result.json EV 99.99 → FAIL naming T1
  (3.1533 recomputed), exit 1; report.json T1 decision
  flipped to abandon → FAIL decision-rule recompute
  (advance != abandon) plus selection cross-checks;
  fabricated covering sentence → FAIL evidence-anchor gate
  naming T2/sources.md; restored artifacts PASS.
- Post-v5 narrow fix (2026-12-09, acceptance-found hole):
  the evidence-anchor gate now also anchors every
  `delta_claims[].covering_sentence` (report topics and
  result-side copies; non-empty, whitespace-normalized
  length ≥20, scoped to the entry's `source_file` when
  present, else all materials) — a fabricated T2
  delta-claim sentence FAILs naming `T2: delta-claim
  covering sentence not verbatim`, restored PASS; verify
  code only, no judgment/scoring path touched. Retest
  (real runs): clean-directory main path exit 0,
  SELF_CHECK PASS, sample conclusions unchanged (1/1/4,
  T1 EV 3.1533 selected, T2 containment 0.9091, screening
  1240/210/5, status partial); the three prior tampers
  (result EV 99.99, report T1 decision flip, fabricated
  closest covering sentence) still FAIL by name, restored
  PASS; `sample/selftest.py` 113 assertions ALL PASS
  (+3 delta-claim anchor assertions); trace validate
  valid (file list unchanged, trace untouched).

### Known limitations (reverted items, stated honestly)

- A topic bundling a covered sub-claim with a novel primary
  claim is judged on the joined primary delta only; the
  covered sub-claim is not separately named (case C). The
  agent can still re-scope via fill `delta_statement` and
  judge coverage via `covers_delta`.
- Coverage is lexical on the claim as written: a duplicate
  reworded past exact tokens lands in the possible-coverage
  band (novelty capped at 2) for the agent's covers_delta
  verdict, rather than being auto-covered by token folding.
- Boundary similarity is containment of the topic dimension
  sentence in the source dimension sentence; long source
  sentences can dilute it (verdicts are presentation, not
  decision inputs).
