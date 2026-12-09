# Self-test — zhouxi-topic-evaluation

All samples are constructed. Sources in `sample/example-input/`
are fictional placeholders about perovskite photovoltaics; no real
novelty claim rests on them. Every number below is from a real run
of `sample/selftest.py` (40 assertions, all passing) plus the
engine's own 12-gate verify.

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
