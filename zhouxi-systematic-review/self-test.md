# Self-test — eligibility-as-code-systematic-review

All runs below are real executions of the bundled pipeline (Python 3,
standard library only) on the constructed sample in `sample/input/`.
The 18 sample studies are fictional and labelled as such in
`sample/input/case.json`; they exercise the mechanics with planted
ground truth, they are not review evidence.

## How this package differs from the line-B package (`systematic-review/`)

The line-B package is a *protocol-freeze + agent-judgement + checker*
design: the agent freezes a PICO/PECO protocol, judges each record
itself, assembles a review JSON by hand, and a single checker script
validates flow arithmetic, extraction anchors, RoB-2 derived-overall
consistency and pooling readiness. This zhouxi package differs in
three declared ways:

1. **Core method / review route.** Eligibility is compiled into
   *executable predicates* and the script itself screens — twice,
   with two independent vocabularies (strict-literal Screener A vs
   concept-expanded Screener B), reporting Cohen's kappa and sending
   disagreements to an adjudication queue with concluded provisional
   verdicts. Quality appraisal is an 8-item *points rubric* (0/1/2
   per item → tier A/B/C) instead of RoB domains with derived
   overall. Synthesis is a *SWiM effect-direction harvest by quality
   tier* with a conflict matrix instead of pooling-readiness gating.
   Two audits have no counterpart in line B: seed-recall (declared
   known-relevant records must survive screening; a lost seed names
   its killing rule) and concept-block coverage. Pass 2 is a
   predicate gate (outcome actually measured in results, setting
   matches), and not-retrieved is a terminal counted conclusion.
2. **Code structure.** Line B is one checker script
   (`systematic_review.py`) plus JSON templates, validating an
   agent-assembled review document. This package is five modules —
   `records.py` (ingest/dedup), `eligibility.py` (protocol drafting,
   dual screeners, pass-2 predicates, flow), `evidence.py`
   (extraction, rubric, SWiM synthesis, audits), `contract.py`
   (result assembly + independent verify), `reviewpipe.py` (CLI) —
   running the whole review end-to-end from one absolute-path
   command. The agent edits exactly one flat file
   (`adjudication_flat.json`); the drafted protocol is read-only and
   corrected only through its audited `__protocol__` key.
3. **Example data.** Line B's sample is a clinical sepsis-bundle
   miniature (14 records, 5 included, planted flow imbalance). This
   package's sample is an environmental/public-health corpus —
   urban green infrastructure and heat (18 records, 7 included) —
   with a different trap set: substring traps ("heat" inside
   "heather", "green" inside "greenhouse gas", industrial cooling
   towers), a polarity trap ("without tree canopy"), DOI-resolver
   and preprint/journal duplicate pairs, a UTF-8 mojibake record
   (expressed as mojibake text, never illegal bytes), a
   mentioned-but-not-measured outcome caught at pass 2, a Chinese
   record, and a seed record killed by the year bound.

## Sample design

Question: does urban green infrastructure reduce air temperature and
improve thermal comfort in cities? Task text states the standard
（纳入2015年以来，排除综述，排除实验室研究） and declares seeds R01, R11.

Planted truth: identified 18 → duplicates removed 2 (R02 DOI-resolver
variant of R01; R03 preprint of journal R04) → screened 16 → pass-1
excluded 7 (R05 heather substring → outcome absent; R06 greenhouse-gas
→ outcome absent; R07 without-canopy polarity → exposure negated; R08
cooling tower → exposure absent; R09 review → E-review; R10 growth
chamber → E-lab; R11 year 2011 → E-year-min) → sought 9 →
not-retrieved 1 (R12, no abstract/full text) → assessed 8 → pass-2
excluded 1 (R17, outcome mentioned but not measured) → **included 7**
(R01, R04, R13 mojibake, R14 conflict study, R15 thermal comfort,
R16 Chinese, R18 NDVI disagreement). R18 is the single screener
disagreement (A: exposure absent on core vocabulary; B: include on
expanded NDVI/microclimate). R14 (new plantings raise night-time
temperature, tier A) conflicts with R01/R13/R16 on air_temperature.

## Run 1 — `--auto` on the sample

```
$ python3 reviewpipe.py --auto --case sample/input/case.json --task sample/input/task.md --input-dir sample/input --work-dir /tmp/sr-demo/work --out-dir /tmp/sr-demo/out
case_id=sample-sr-urban-heat-01 identified=18 screened=16 included=7 kappa=0.875
MISSING: adjudication_queue:R18; not_retrieved:R12; seed_lost:R11
SELF_CHECK: PASS
```

Flow (all five conservation equations balance):

```
identified 18 = unprocessable 0 + duplicates_removed 2 + screened 16
screened 16 = pass1_excluded 7 + sought 9
sought 9 = not_retrieved 1 + assessed 8
assessed 8 = pass2_excluded 1 + included 7
exclusion_reasons {E-outcome-absent:2, E-exposure-negated:1,
  E-exposure-absent:1, E-review:1, E-lab:1, E-year-min:1,
  NR-full-text-unavailable:1, E2-outcome-not-measured:1} sum 9
```

Agreement: 15/16 agree, Cohen's kappa = 0.875 (almost perfect);
the one disagreement is R18, provisionally included by the declared
tie-break and queued with both screeners' reasons.

Synthesis (from `synthesis.md`, real output):

```
## Outcome: air_temperature (n=5, certainty: moderate)
Evidence for air_temperature conflicts: 3 tier A/B studies favourable
vs 1 unfavourable; see conflict matrix before concluding.
- R01 [field_measurement, tier A]: decreases_outcome (favourable);
  effect as reported: Air temperature was reduced by 1.8 °C
  (95% CI 1.2 to 2.4) on tree-lined streets compared with control…
  anchor: "Air temperature was reduced by 1.8 °C (95% CI 1.2 to 2.4)
  on tree-lined streets compared with control streets."
- R14 [field_measurement, tier A]: increases_outcome (unfavourable);
  effect as reported: Night-time air temperature increased by 0.6 °C…
## Conflicting evidence
- air_temperature: favourable ['R01','R13','R16','R18'] vs
  unfavourable ['R14'] — unexplained until the agent checks the anchors.
## Research gaps
- protocol outcome 'heat_island_intensity' has no included study
- no randomized or quasi-experimental evidence in the included set
```

Appraisal tiers: R01 14/16 A, R13 13 A, R14 14 A, R16 14 A, R04 9 B,
R15 11 B, R18 6 C. Seed audit: R01 retrieved; **R11 seed_lost,
killed_by E-year-min** ("published 2011 before 2015 bound") — the
audit correctly surfaces that the task-stated year bound excludes a
declared seed, leaving the adjudication to the agent.

Contract: all 10 declared fields filled, including the Chinese
field names （综述结论/证据矩阵/不确定性/筛选记录/流程计数/检索式/质量评价/冲突证据）;
status `completed`, `unfilled_fields: []`, case_id correct.

## Run 2 — ground-truth self-test (`sample/selftest.py`)

70 assertions, all passing (`70 checks, 0 failures / ALL CHECKS
PASS`). Coverage beyond Run 1's headline numbers:

- substring traps: R05 outcome polarity `absent` ("heat" never fires
  inside "heather"); R06/R08 excluded on the correct facet;
- polarity: R07 `E-exposure-negated`; R17 pass-2
  `E2-outcome-not-measured` (its results sentence "No temperature
  outcome was analysed" is negation-aware);
- mojibake: R13 `encoding_damage: true`, named in indeterminable
  points, still included on surviving facet evidence;
- Chinese record R16: facets matched on CJK terms, sample size
  extracted from "36个监测站", direction favourable;
- determinism: rerun produces byte-identical `result.json`;
- flat-file flip: setting `"R11": "include"` then `build` moves R11
  into the included set and records the replaced decision in
  `change_record`;
- protocol override: `__protocol__: {"year_min": 2010}` re-screens
  R11 as include by rule (not by flip);
- tamper detection: editing `flow.included` to 99 in the stored
  result makes `verify` fail with the mismatch named;
- partial fallback: adding an unfillable contract field
  (`funding_statement`) yields status `partial` with the field named
  in `unfilled_fields` and `null`, everything else still filled;
- empty corpus: contract-complete result with zero counts and an
  honest empty synthesis, no crash.

## Defects found by this self-test and fixed

1. Sentence anchoring split on decimal points ("1.8 °C" truncated
   anchors at "1.") — boundary detection now treats a digit-flanked
   '.' as a decimal point; effect-pattern regexes use the same
   tempered class.
2. Direction reading let a secondary "negligible" override the
   primary effect — direction is now read from effect-bearing
   sentences first, null only when no directional signal exists.
3. Favourability cancelled out when a body mentioned both
   temperature and comfort — favourability is now judged against
   the study's own outcome family.
4. The task-text phrase "排除综述与实验室研究" did not contain the
   contiguous trigger for the lab rule, so E-lab was silently not
   drafted (R10 fell through to not-retrieved). The sample task text
   now states the standards contiguously; the drafting limitation —
   standards must be stated in recognisable phrasing, else corrected
   via `__protocol__` — is documented in SKILL.md.

## Honest limits of this self-test

- The sample exercises the full mechanical pipeline (ingest, dedup,
  dual screening, pass-2 predicates, extraction, rubric, SWiM
  synthesis, audits, contract filling, verify) against planted
  truth, but the PEO lexicon is tuned to environment/health-style
  questions; other domains rely on the question-word fallback plus
  `__protocol__` correction, which the self-test covers only through
  the year-min override path.
- Screening predicates are lexical (word-boundary + negation
  windows), not semantic: a record expressing a facet in vocabulary
  outside core+expanded terms will be missed by Screener A and
  possibly both screeners — the disagreement queue, seed-recall
  audit and concept-block coverage flag exist to surface exactly
  that, and the agent's flat-file correction is the remedy.
- Sample studies are constructed; real-case behaviour (hundreds of
  records, PDF full texts without methods/results fields) follows
  the same ledger contract, but records whose full text arrives as
  unstructured PDF text will exercise the `full_text` path rather
  than the methods/results split tested here.
