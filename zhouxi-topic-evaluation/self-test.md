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
