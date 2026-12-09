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

## v2 — conservative defect-fix round (2026-12-09)

v1 scored 66.0 (platform best 73.0). This round fixed only defects
reproduced against the v1 code with adversarial inputs; no product
types, decision vocabulary, sample data or sample conclusions were
changed. The 70-assertion sample self-test still passes with
identical results (18 identified, 7 included {R01,R04,R13,R14,R15,
R16,R18}, kappa 0.875, tiers R01 14A / R04 9B / R13 13A / R14 14A /
R15 11B / R16 14A / R18 6C).

### Defects reproduced on v1 → fix → retest

1. **verify only compared `flow` and overwrote the deliverable.**
   Tampering `included_ids` + 综述结论 in result.json passed VERIFY;
   verify re-ran the pipeline in place, replacing the file it checked.
   Fix: verify recomputes into a temp dir (never writes to the output
   dir) and cross-checks flow, included/excluded lists, per-record
   verdicts/reasons, kappa, conflicts, appraisal tiers, extraction
   directions, synthesis text, every contract field, stored-internal
   conservation, and artifact files vs result.json. Retest: tampered
   included_ids/conclusion, tampered flow.json, and a flipped ledger
   verdict all FAIL; clean sample PASSes; stored bytes unchanged by
   verify.
2. **Abstract-only corpora collapsed to an empty review.** Two
   eligible abstracts reporting measured effects → included 0, both
   not-retrieved. Fix: when no record carries full-text material,
   pass-2 predicates assess at abstract level (labelled per record,
   limit named); mixed corpora keep not-retrieved. Retest: included
   2/2; sample unchanged (R12 still not-retrieved).
3. **Pass-2 "measured" required the literal word.** Results
   "Air temperature decreased by 2.3 °C (95% CI…)" → E2-outcome-not-
   measured. Fix: numeric-effect and direction signals also satisfy
   measurement; setting evidence counts from title/abstract/full
   text. Retest: included; R17 ("No temperature outcome was
   analysed") still E2.
4. **Null-effect studies were excluded as negated.** "no significant
   effect on air temperature … was not significant (p=0.42)" →
   excluded (bare "was not" was an after-negator). Fix: measurement-
   negation only; null-effect sentences rescue facet presence at
   both passes (excluding null studies biases synthesis). Retest:
   included and synthesized as a null result; R07 "without tree
   canopy" still E-exposure-negated.
5. **Lexicon misfire emptied non-urban reviews.** English fever
   question ("body temperature") triggered the urban-green lexicon →
   every record E-exposure-absent, included 0, coverage flags "ok",
   `MISSING: none`. Fix: lexicon coverage requires an exposure hit
   or two facet hits; fallback strict screener requires ≥2 distinct
   question terms so disagreements queue; coverage audit flags
   zero-retrieval blocks even with an empty included set; MISSING
   names `empty_included_set` + the `__protocol__` remedy. Retest:
   fever RCT included, review excluded; Chinese-question/English-
   records case prompts correction and, after a `__protocol__`
   vocabulary addition, includes both trials with a favourable
   body_temperature synthesis.
6. **Silent ingest loss.** GBK-encoded Chinese CSV → identified 0;
   records in a subdirectory → identified 0; unparseable files
   skipped silently. Fix: utf-8-sig → gb18030 decoding, recursive
   discovery, delimiter sniffing (semicolon CSV), unreadable files
   named in MISSING + `ingest.unreadable_files`, broader embedded-
   list and field aliases (content/text/正文 etc.). Retest: GBK CSV
   and nested records identified and included.
7. **Dedup false-merge risk.** Two journal articles with different
   DOIs and near-identical titles (Beijing vs Shanghai) could merge
   on title Jaccard. Fix: distinct-DOI journal pairs never title-
   merge; preprint/journal merging preserved. Retest: both studies
   screened and included; sample R03→R04 merge intact.
8. **Protocol drafting missed common standards.** "from 2010 to
   2024" drafted no year-max; "不纳入综述" drafted no E-review;
   Chinese-only limits unhandled; records with no year silently
   passed year bounds at high confidence. Fix: range patterns
   (CN/EN, 19xx/20xx), 不纳入… phrases, zh-only rule with language
   inference from text, missing-year → low-confidence queue entry.
   Retest: rules drafted correctly; missing-year record queued.
9. **Design misclassification by citation.** A primary field study
   opening "Previous systematic reviews suggest…" was classified
   review → E-review. Fix: review/editorial/animal designs require
   a type/title signal or a self-describing sentence. Retest:
   included; R09 (declared systematic review) still E-review.
10. **Flat-file silent failures.** Malformed JSON silently ignored
    (flips believed applied, were not); `--auto` overwrote agent
    edits; invalid flip values/unknown ids vanished; malformed
    `rules_add` crashed the pipeline (KeyError). Fix: parse errors
    named in MISSING + change_record; `--auto` preserves edited
    flat files; flips normalized and ignored flips audited; override
    rules validated and rejected with an audit entry. Retest: all
    four paths surface explicit signals; no crash.
11. **Guard hole + exit codes.** Deleting case.json and re-running
    overwrote the good result with an `unknown-case` result (rc 0);
    a written partial result exited 1. Fix: guard refuses on missing
    case file / case_id mismatch / empty or missing input dir when
    a prior non-empty result exists (bytes unchanged); written
    results exit 0, only verify FAIL and guard refusals exit
    non-zero. Retest: empty-dir, nonexistent-dir and missing-case
    reruns all refuse with bytes identical.
12. **Chinese contract-field variants fell null.** 质量评估 /
    文献筛选记录 / 证据综合 / PRISMA流程图 → all unfilled, status
    partial. Fix: extended aliases + longest-alias substring
    fallback. Retest: all four filled, status completed.
13. **Non-urban synthesis/appraisal blindness.** `other_outcomes`
    always reported "no clear direction"; rubric signals were
    sensor-only (a placebo RCT scored tier C); sample-size units
    missed children/patients; effect patterns missed OR/HR/MD.
    Fix: direction harvest + direction conflicts for other_outcomes,
    body_temperature outcome group, domain-generic rubric signals
    and sample units, generic effect patterns. Retest: fever trials
    synthesize as favourable body_temperature evidence (2 tier A/B);
    sample tiers byte-identical to v1.
14. **Search-strategy product lacked date/databases.** Added
    `search_date` (case-provided, else "not stated in provided
    materials" — no wall clock, determinism preserved) and an
    explicit `databases` statement naming the provided corpus files.

### v2 acceptance runs (all real executions)

- Clean-directory main path (skill copied to a fresh
  `skills/weekly-skill`, sample in `input/`): `--auto` → SELF_CHECK
  PASS, identified 18 / screened 16 / included 7 / kappa 0.875;
  `build` PASS; `verify` PASS; all 10 contract fields filled,
  case_id correct, `unfilled_fields: []`, status completed.
- Guard: empty-dir, nonexistent-dir and missing-case reruns refuse
  (rc 1) with the prior result.json byte-identical.
- Tamper: included_ids, 综述结论， flow.json count and a ledger
  verdict each make verify FAIL with the mismatch named; verify
  leaves stored bytes untouched.
- Adversarial: abstract-only corpus (2 included), null-effect
  study (included), numeric-only results (included), GBK CSV +
  Chinese headers (included), nested input dir (included),
  semicolon CSV with duplicate-id row + missing-title row +
  title-only record + Beijing/Shanghai near-duplicate pair
  (identified 5 = unprocessable 2 + screened 3, included 2,
  not-retrieved 1, all conservation equations balance, no crash,
  no silent record loss), clinical fever corpus in English and in
  Chinese-question/English-records form (second via the prompted
  `__protocol__` correction), malformed flat file and malformed
  `rules_add` (explicit signals, no crash).
- Sample ground truth unchanged: `sample/selftest.py` 70 checks,
  0 failures, including byte-identical rerun determinism.

## v3 — last-point depth round (2026-12-09)

v2 scored 69.0 (platform best 73.0; 2/5 attempts used). v3 keeps the
v2 structure and all 14 v2 fixes, and hardens only inside existing
products (no new product types). Defects below were reproduced on
the v2 code with adversarial real-style cases before fixing.

### Defects reproduced on v2 → fix → retest

1. **Design-inclusion and population standards were never
   transcribed.** An RCT-only/adults-only task included a cohort
   study and a children trial (8/8 included). Fix: "仅纳入随机对照
   试验"/"RCTs only" drafts a hard design-inclusion rule and
   adults-only/children-only drafts a population rule. Mis-kill
   guards verified: a trial whose design is unstated is queued
   (low confidence, provisional include), not excluded; an adult
   study mentioning excluded children is not population-excluded.
   Retest: cohort excluded E-design-inclusion, children trial
   E-population, unstated-design trial queued and included.
2. **Fallback drafting left the outcome facet empty.** A clinical
   question produced outcome=not_reported for every study and an
   outcome block that retrieved nothing. Fix: outcome concepts
   named in the question (mortality, length of stay, pain, …)
   bring their full bilingual vocabularies; population concepts
   fill the setting facet; bilingual intervention synonyms ride as
   expanded exposure terms (a Chinese RCT of an English question
   now queues as a screener disagreement and is provisionally
   included instead of silently excluded); the ≥2-distinct-terms
   strictness guards only the exposure facet. Retest: Chinese RCT
   included via queue; pain-only study excluded E-outcome-absent
   under a mortality/LOS protocol.
3. **Direction was read DOWN-before-UP over the whole body.** A
   trial whose mortality increased (HR 1.15) was extracted as
   decreases_outcome because its length-of-stay sentence said
   "reduced"; the sample's own R15 (comfort votes increased 38%)
   was read decreases/unfavourable from a secondary "PET fell"
   clause. Fix: direction comes from the best-scoring outcome-
   effect sentence (results outrank abstract; outcome term +
   effect numeric required; nearest direction to the estimate
   wins within a sentence). Retest: mortality trial increases/
   unfavourable; R15 increases/favourable (the one sample
   conclusion v3 changes, a v2 misread).
4. **Measured nulls lost their direction.** "Mortality was not
   reduced (RR 1.02, p=0.81)" and "No reduction … p=0.62" both
   extracted direction=not_reported. Fix: negated directions and
   null markers extract as no_clear_effect with the sentence as
   anchor. Retest: both nulls synthesized as null results.
5. **Baseline percentages posed as effects; restatements
   duplicated.** "45% of participants were female" was quoted as
   an effect; abstract+results restatements of one estimate
   appeared twice. Fix: effect sentences require an effect-bearing
   numeric, baseline-marker sentences are excluded, fragments are
   deduplicated by parsed numeric signature, and a structured
   estimate (measure/estimate/CI/p/CI-crosses-null) plus numeric
   sample_n and population are extracted per study.
6. **All non-temperature outcomes shared one bucket.** Mortality,
   pain and length of stay synthesized as "other_outcomes" with
   favourability unjudged and certainty "high" on a conflicted
   set. Fix: grouping by actual outcome concept with a
   favourability map (mortality/LOS/pain/readmission decreases
   favourable; survival/QoL/comfort increases favourable);
   unknown families keep the honest direction-only path.
7. **Certainty ignored imprecision and magnitude spread.** Effects
   −0.2 °C (CI −0.1 to 0.5) through −3.5 °C graded like precise
   consistent effects. Fix: per-outcome heterogeneity is derived
   from the parsed estimates — direction consistency, range/median
   per measure family (descriptive, never pooled), tier A/B
   CI-crossing-null share, total sample size, design/setting
   spread, rubric-zero bias concerns — and certainty is downgraded
   for quantified imprecision/magnitude inconsistency with named
   reasons. Retest: urban case certainty low with reasons named;
   mortality case RR range 0.80–1.02 stated in the claim.
8. **Pass-2 measured signal did not need to co-occur with the
   outcome.** "Station temperature averaged 31.2 °C" + an unrelated
   growth effect passed outcome-measured and manufactured a false
   conflict. Fix: direction/comparative/ratio-CI-p/measurement
   signal must appear in the outcome's own results sentence.
   Retest: covariate study excluded E2-outcome-not-measured;
   sample R17 still E2, all 7 sample includes unchanged.
9. **Multi-database exports were silently lost.** RIS and BibTeX
   files were ignored, one damaged JSONL line killed its whole
   file, and a quoted multi-line CSV abstract broke its row
   (identified 3 of 9). Fix: RIS/BibTeX/NBIB parsers, StringIO CSV
   reading, per-line JSONL tolerance (bad line counted
   unprocessable). Retest: identified 9 = 1 unprocessable + 8
   screened, 5 included, 3 abstract-only exports concluded
   not-retrieved, conservation balances.
10. **Contract variants still fell null.** 效应汇总 / 纳入研究特征
    were unfilled. Fix: outcome_syntheses aliases （效应汇总/异质性/
    effect_summary…) and characteristics aliases （研究特征/特征表）.
    Chinese seed declarations （种子文献 A1) are now recognised.

### v3 acceptance runs (all real executions)

- Clean-directory main path (fresh `skills/weekly-skill`, sample in
  `input/`, absolute-path commands): `--auto` → SELF_CHECK PASS,
  identified 18 / screened 16 / included 7 / kappa 0.875; `build`
  PASS; `verify` PASS (rc 0); all 10 contract fields filled,
  case_id correct, `unfilled_fields: []`, status completed.
- Guard: empty-dir, nonexistent-dir and missing-case reruns refuse
  (rc 1) with the prior result.json md5-identical.
- Tamper: included_ids+flow tampering fails verify naming flow,
  included_ids, stored-size and artifact mismatches; flow.json
  count + 综述结论 tampering fails verify naming both; rebuild
  restores VERIFY PASS.
- Adversarial suite: case A (clinical) included 5/8 with the three
  exclusions reason-coded; case B (urban traps) included 4/5 with
  the covariate trap excluded at pass 2; case C (mixed exports)
  identified 9, included 5; case D mis-kill checks queued/not
  excluded as designed; case E abstract-only corpus included 2/2.
- Sample ground truth: `sample/selftest.py` 70 checks, 0 failures.
  Versus v2 on the sample: flow, included set, kappa, tiers and
  conflicts identical; one conclusion corrected (R15 direction
  increases/favourable — v2 misread its primary comfort outcome);
  statements gained effect-range/heterogeneity sentences and
  certainties are unchanged (air_temperature moderate,
  surface_temperature low, thermal_comfort low).

## v4 — attribution rollback + pure increments (2026-12-09)

v3 scored 66.6667 (v1 66.0 → v2 69.0 → v3 66.6667; 3/5 attempts
used). v4 is deliberately conservative: every v3 change was
classified and re-proven with adversarial cases before being kept.
No new product types; no sample data changed.

### Attribution audit of the ten v3 changes

Pure-robustness changes (kept as-is; they cannot change a correct
conclusion, only stop silent loss): (9) RIS/BibTeX/NBIB parsers,
StringIO CSV, per-line JSONL tolerance; (10) contract aliases for
效应汇总/纳入研究特征 and Chinese seed declarations; plus the v2
guard/verify/exit-code machinery. Re-verified in the v4 suite:
mixed exports identify 6 = 1 unprocessable (bad JSONL line) + 5
screened, Chinese contract variants fill.

Judgement-changing changes — each re-proven or rolled back:

1. **Design/population hard rules — KEPT, narrowed.** v3's bare
   trigger "纳入随机对照试验" hard-excluded a cohort study from a
   review whose task listed RCTs *and* cohorts as eligible
   (reproduced: included 0). The trigger now requires an explicit
   restriction （仅/只/限于/only) and is cancelled when the same
   sentence names a second eligible design. Population rules now
   fire only on sample-describing evidence (title, sample
   sentence, stated age range): v3 excluded an adult trial (sample
   aged 40–60) because its background mentioned children; that
   case now queues with a provisional include, while a
   children-sample trial is still E-population. Design detection
   reads methods before abstract and requires self-describing
   abstract signals, so a cohort study citing randomized trials
   in its background is E-design-inclusion under an RCT-only task
   (v3 read it as randomized); an unstated-design trial still
   queues and is provisionally included.
2. **Fallback facet drafting — KEPT, broadened.** Outcome/setting
   facets from question concepts stay (an empty outcome facet
   leaves the outcome untested), with complementary concepts
   added: a body-temperature question now retrieves a
   fever-duration study (v3: E-outcome-absent), and mortality↔
   survival complement each other. Broadening only adds terms, so
   it can only rescue exclusions, never create them.
3. **Direction from the best effect sentence — REBUILT.** v3's
   nearest-to-first-number rule misread two adversarial cases:
   "PET fell by 4.2 °C, and comfort votes increased by 38%" as a
   comfort decrease, and a mortality trial's length-of-stay
   sentence as a mortality decrease (false favourable mortality
   synthesis). Direction is now read clause by clause against the
   study's primary outcome family (numeric clauses outrank
   qualitative ones; the primary outcome's clause wins in either
   clause order). R15's correction (increases/favourable) is
   preserved by this mechanism and now also holds with the clause
   order flipped. Qualitative statements ("mortality was lower in
   the intervention group") and explicitly labelled group rates
   ("8% in the intervention group and 11% in the control group")
   yield a direction; unlabelled "11% versus 8%" is never
   guessed. The structured estimate is parsed from the direction
   clause (CI/p restored from the full sentence), and a
   difference estimate requires the numeric to belong to the
   direction statement ("reduced by 1.8 °C"), so group rates no
   longer pose as difference estimates.
4. **Zero-effect direction — KEPT.** "Mortality was not reduced
   (RR 1.02, p=0.81)" extracts no_clear_effect with the sentence
   as anchor; re-verified.
5. **Baseline exclusion, estimate dedup, structured estimate,
   sample_n/population — KEPT as increments**, plus: sample units
   now include roofs/buildings/trees/streets/visitors and
   屋顶/建筑/访客 (R04 sample_n 30 from "30 roofs"; tier stays B,
   total 9→11), and population falls back to the sample-size
   sentence instead of not_reported when no population sentence
   exists (R15/R16/R18 characteristics now filled).
6. **Outcome grouping by concept — KEPT, re-anchored.** Grouping
   now decides from the direction anchor first, then title, then
   the outcome facet anchor, so a background outcome mention
   cannot pull a study into a group its effect does not report.
   Sample groups unchanged (air 5, surface 1, comfort 1).
7. **Quantified certainty downgrade — ROLLED BACK to the v2
   basis.** Three consistent tier-A studies (effects 0.2/1.5/3.5
   °C, one CI crossing the null) graded high under v2 and low
   under v3: the total-N<100 downgrade counted 66 monitoring
   sites as an imprecise sample, and the magnitude-spread
   downgrade punished expected between-setting variation. The
   thresholds do not transfer across domains, so certainty again
   rests on tier mix, direction consistency and volume with named
   reasons. Heterogeneity stays fully quantified and descriptive:
   effect ranges/medians per measure family, direction
   consistency, tier A/B CI-crossing share (1/3 in the probe),
   total sample size, design/setting spread and bias concerns are
   reported in the product and the statement, without moving the
   grade.
8. **Pass-2 co-occurrence — KEPT, repaired.** v3 blocked three
   genuinely measured outcomes: "Air temperature was 1.8 °C
   lower" (no "lower" in the signal list), "Temperature data were
   collected. Values were 2 °C lower." (signal in the anaphoric
   next sentence), and "Mortality was 8% in the intervention
   group and 11% in the control group" (group-contrast numeric
   report). The signal set now covers comparative adjectives,
   collection verbs, group-contrast numerics and anaphoric
   continuations — while the covariate trap ("station
   temperature averaged 31.2 °C" + unrelated growth effect) and
   the mentioned-not-analysed trap (sample R17) remain
   E2-outcome-not-measured.

### Pure increments (only-add; each verified zero-change on
### already-correct conclusions)

- **PRISMA conservation recheck**: `flow.conservation_recheck`
  stores the numeric lhs/rhs of all five equations recomputed
  from the ledger (sample: 18=18, 16=16, 9=9, 8=8, 9=9);
  `contract.verify` fails on any unbalanced recheck.
- **Structured effect fields** (measure/estimate/CI/p/
  CI-crosses-null) retained from v3, now clause-anchored (above).
- **Included-studies characteristics**: numeric `sample_n` and
  population characteristic truly extracted (above).
- **Heterogeneity descriptive statistics**: retained and stated
  in every outcome statement; certainty basis unchanged from v2.

### Sample conclusions vs the v2 baseline

Identical: included {R01,R04,R13,R14,R15,R16,R18}, kappa 0.875,
flow identified/screened/included 18/16/7, certainties
air_temperature moderate / surface_temperature low /
thermal_comfort low, tier letters R01 A, R04 B, R13 A, R14 A,
R15 B, R16 A, R18 C. The single allowed difference stands: R15
direction increases/favourable (v2 misread decreases/
unfavourable from the secondary PET clause; primary outcome
comfort votes +38%), with its thermal_comfort statement now
favourable and its structured estimate 38%. R04's appraisal
total moved 9→11 (sample_reporting now credits "30 roofs");
tier B and every certainty are unchanged.

### v4 acceptance runs (all real executions)

- Clean-directory main path (fresh `skills/weekly-skill`, sample
  in `input/`, one absolute-path `--auto` command with explicit
  --case/--task/--input-dir/--work-dir/--out-dir): SELF_CHECK
  PASS, identified 18 / screened 16 / included 7 / kappa 0.875;
  `build` PASS; `verify` PASS (rc 0); all 10 contract fields
  filled, case_id correct, `unfilled_fields: []`, no nulls,
  status completed.
- Guard: empty-dir and missing-case reruns refuse (rc 1) with
  the prior result.json md5-identical.
- Tamper: included_ids+flow.included tampering fails verify
  naming flow, included_ids, contract field, stored-size and
  artifact mismatches; flow.json screened=42 fails verify naming
  flow.json; rebuild restores VERIFY PASS.
- Adversarial suite (28 assertions, all pass): design-mention
  cohort included; RCT-background cohort excluded and
  unstated-design trial queued under RCT-only; background-only
  children mention queued while children-sample trial excluded;
  pass-2 measured/lower/anaphoric/group-contrast included with
  covariate and not-analysed traps still blocked; direction
  qualitative/group-rate/null/comfort-flipped/multi-outcome all
  correct with mortality conflict named; certainty high with
  descriptive range + CI-crossing 1/3; RIS/BibTeX/NBIB/JSONL
  bad-line/Chinese record (direction + sample_n 36) and
  效应汇总/纳入研究特征 filled; abstract-only 2/2, GBK CSV and
  nested-dir regressions pass.
- Sample ground truth: `sample/selftest.py` 75 checks, 0
  failures (5 v4 regression guards added: R15 direction/estimate,
  certainties, R04 sample_n, conservation recheck).

## v5 — v2-baseline restoration with per-change re-proof (2026-12-09)

Score trajectory: v1 66.0 (151582) → v2 69.0 (151722, best) →
v3 66.6667 (151788) → v4 65.6667 (151849). v5 is the last attempt
(4/5 used). Method: v2 was recovered from GitHub commit `910f59c`
and every v3/v4 change was re-proven against the v2 code with an
adversarial harness (39 assertions; each encodes the fixed
behaviour). On v2, 22 assertions fail (defects reproduced) and
every guard assertion passes; on v5 all 39 pass. A change was
kept only when its defect reproduced on v2, its fix passed, and
no guard case changed verdict. Two v4 leftovers were found and
fixed in v5 (below). No new product types; no sample data changed.

### v2-restoration audit (v3/v4 change → v2 reproduction → v5 decision)

| Change (origin) | Defect reproduced on v2 | v5 decision |
|---|---|---|
| Design/population hard rules, narrowed (v3 #1, v4 #1) | RCT-only task included the cohort study; adults-only task included the children-sample trial (A1, A3) | KEPT (v4 narrowed form). Guards pass on v2 and v5: task listing RCTs+cohorts includes the cohort (A2); adult trial with background children mention included (A3); unstated-design trial provisionally included (A4) |
| Fallback facet drafting from question concepts + complements (v3 #2, v4 #2) | Mortality protocol left the outcome facet empty (`outcome terms=[]`) and included a pain-only study (B1, M5); Chinese-question/English-record RCT excluded E-exposure-absent (M4) | KEPT. Broadening only adds terms; fever-duration study retrieved under a body-temperature question (M5) |
| Direction from the primary outcome's clause (v3 #3, v4 #3) | "PET fell by 4.2 °C, and comfort votes increased by 38%" read decreases/unfavourable in both clause orders (C1); mortality HR 1.15 trial read decreases from its length-of-stay sentence (C2); sample R15 misread the same way | KEPT (v4 clause mechanism) |
| Zero-effect direction (v3 #4) | "Mortality was not reduced (RR 1.02, p=0.81)" extracted direction=None (D1) | KEPT (no_clear_effect with anchor) |
| Baseline exclusion, estimate dedup, structured estimate (v3 #5, v4 #3/#5) | "45% of participants were female" quoted as the effect; no structured estimate (E1). Dedup guard passes on v2 too (M1) | KEPT (baseline exclusion + clause-anchored structured estimate; dedup retained, zero-change on v2-correct cases) |
| Outcome grouping by concept + favourability map (v3 #6, v4 #6) | Mortality/pain/LOS collapsed into one `other_outcomes` bucket, favourability indeterminate, conflict unnamed (L1) | KEPT (v4 direction-anchor-first grouping; unknown families keep direction-only harvest) |
| Quantified certainty downgrade (v3 #7) | — (v2 grades the I1 probe high/moderate; the v3 thresholds graded it low) | ROLLED BACK (already in v4; v5 keeps the v2 basis — tier mix, direction consistency, volume — with heterogeneity reported descriptively: effect range 0.2–3.5 °C stated, grade unmoved) |
| Pass-2 outcome co-occurrence (v3 #8, v4 #8) | Covariate trap ("station temperature averaged 31.2 °C" + unrelated growth effect) included (F1) | KEPT (v4 repaired signal set). Guards: "1.8 °C lower" and anaphoric continuation included on v2 and v5 (F2) |
| RIS/BibTeX/NBIB parsers, StringIO CSV, per-line JSONL tolerance (v3 #9) | Mixed exports identified 0; damaged JSONL file named unreadable and dropped whole (G1) | KEPT (pure robustness: identified 5 = 1 unprocessable + 4 screened) |
| Contract aliases + Chinese seed declarations (v3 #10) | 效应汇总 unfilled → status partial (H1); "种子文献 A1" unrecognised, seed loss silent (K1) | KEPT |
| PRISMA conservation recheck (v4 increment) | v2 flow carries no numeric recheck (`conservation_recheck` absent) (M3) | KEPT (only-add: numeric lhs/rhs stored; tampering the recheck makes verify FAIL) |
| Sample-size units + population fallback (v4 #5) | "30 roofs" sample missed (`sample_size=not_reported`) (J1); v2 evidence rows carry no population field at all (M2) | KEPT (extraction only; sample tier letters unchanged, R04 total 9→11 tier B) |
| Group-rate direction (v4 #3, partial) | v2: both literal and named-arm group rates read not_reported (F4, F4b, F4c). v4 fixed only literal intervention/control labels: named arms ("8% in the early mobilization group and 11% in the usual care group") still not_reported in both orders (F4, F4b on v4) | KEPT + COMPLETED in v5: any labelled "<rate>% in the <label> group" counts; a label is the comparator only when it names one (control/usual care/placebo/standard care/sham/对照/常规). Unlabelled "11% versus 8%" still never guessed (F5 guard passes on v2, v4, v5) |
| Setting facet filled → pass-2 setting predicate (v3 #2 side effect, tightened in v4) | v2 setting facet was vacuous in fallback drafting, so a setting-silent record was included with no flag (S1 on v2: included, queue empty). v4 made absence an exclusion: the same record is E2-setting-mismatch (S1 on v4) — stricter than every other unverifiable case in the pipeline (year/design/population all queue) | REPAIRED in v5: contradiction excludes (strong opposite-age sample evidence → S2 still excluded; all-negated setting hits exclude); mere absence provisionally includes with `I-pass2-setting-unverified`, confidence low, `setting_unverified: true` in the pass-2 checks, and a queue entry the agent can flip. Restores the v2 conclusion and adds the transparency v2 lacked |

### Sample conclusions vs the v2 baseline (byte-level diff of products)

Identical: included {R01,R04,R13,R14,R15,R16,R18}, kappa 0.875,
flow 18/16/7, certainties air_temperature moderate /
surface_temperature low / thermal_comfort low, tier letters.
Differences, each tied to a reproduced v2 defect above: R15
direction increases/favourable (v2 decreases/unfavourable — the
C1 misread on the sample itself) with structured estimate 38%;
R04 appraisal total 9→11 (sample_reporting now credits
"30 roofs"; tier B unchanged); flow gains the numeric
`conservation_recheck` (18=18, 16=16, 9=9, 8=8, 9=9); synthesis
statements gain descriptive heterogeneity lines; evidence rows
gain `sample_n`, `population` and `effect_estimate` fields.

### v5 acceptance runs (all real executions)

- Adversarial harness (39 assertions): v2 → 22 failures (each a
  reproduced defect above) with all guards passing; v4 → 3
  failures (F4, F4b named-arm group rates; S1 setting-silent
  exclusion); v5 → 39/39 pass.
- Clean-directory main path (fresh `skills/weekly-skill`, sample
  in `input/`, absolute-path commands): `--auto` SELF_CHECK PASS
  (18/16/7, kappa 0.875, MISSING names R18/R12/R11 as in v2);
  `build` PASS; `verify` PASS (rc 0); all 10 contract fields
  filled, `unfilled_fields: []`, status completed.
- Guard: empty-input-dir rerun refuses (rc 1) with the prior
  result.json byte-identical. Tamper: included_ids + flow.included
  tampering fails verify naming flow, included_ids, contract
  field, stored-size and artifact mismatches; rebuild restores
  VERIFY PASS.
- Sample ground truth: `sample/selftest.py` 75 checks, 0
  failures (unchanged from v4; sample conclusions identical to
  v4 and, per the diff above, to v2 except the two documented
  corrections).

### Honest limits added by v5

- Group-rate direction covers Latin-alphabet arm labels
  ("<rate>% in the <label> group"). Chinese label-before-rate
  forms ("干预组死亡率8%，对照组11%") are not parsed; such
  studies keep direction from direction words or stay
  not_reported rather than guessed.
- Setting-contradiction detection is age-sided (strong
  child/adult sample evidence) plus all-negated setting hits.
  A record in a non-age wrong setting that never names the
  protocol setting (e.g. a veterinary study under a human
  question with no animal hard rule in the task) queues as
  setting-unverified instead of excluding — the queue, not
  silence, is the safeguard.
