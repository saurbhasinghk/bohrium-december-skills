# Self-test — paper-reproduction-dualpath-audit (zhouxi line)

## How this package differs from the sibling line's reproduction package

The sibling (line B) package at `~/workspace/bohrium-challenge/reproduction/`
mines claims, mechanically recomputes statistics, executes candidates and
binds their labelled outputs to targets, and routes agent work through a
multi-document `overrides.json`. This package is a different work on all
three axes:

1. **Core method / angle — dual-path arithmetic audit instead of
   mine-and-bind.** Every claim is checked twice, independently: forward
   (recompute from the provided data) and inverse (back-solve the paper's
   own companion numbers — CI width → implied SE, t → implied p and p →
   implied |t|, percent × n → implied count, rates → implied RR/ARR,
   ARR → implied NNT). A failed inverse check indicts the pair; the member
   whose forward recomputation also fails is the inconsistent one, so a
   correct t-statistic is not blamed for a wrong p-value. A declared
   **scale-rescue scan** (percent↔proportion, per-100↔per-1000
   person-years, mmHg↔kPa, glucose mg/dL↔mmol/L, complements) runs before
   any mismatch verdict, and candidates are **fingerprinted with designed
   probe inputs** (SD convention, unit system, classification threshold)
   rather than merely output-matched. Tolerances are half a rounding unit,
   written to `tolerance_ledger.json` before any verdict.
2. **Code structure — three single-responsibility modules + one flat agent
   file.** `ledger.py` (claims/parameters/materials with anchors, unit
   tags, mojibake flags), `dualpath.py` (forward recomputation, inverse
   checks, scale rescue, incomplete-beta t CDF), `repro_audit.py` (CLI
   `init`/`build`/`verify`/`run`, candidate execution, probes, contract
   filling). The agent edits exactly one flat file, `agent_notes.json`
   (extra claims, corrections, centrality overrides, attribution notes);
   there are no template documents to author. The main path is a single
   `run` command that already writes a complete provisional artifact set.
3. **Example data — a clinical two-arm study instead of a threshold
   classifier.** The bundled case is a constructed salt-reduction RCT:
   462-row dataset (231/arm) against a paper stating n=480 (240/arm), with
   planted traps of each class the audit exists to separate — denominator
   (data-version) discrepancies in rates/ARR while RR confirms, a reported
   SE (0.61) contradicted by the paper's own CI (implies 0.867), a reported
   p (0.004) contradicted by its own t (−5.07 → p≈5.8e-07), incidence
   reported per 100 person-years, a 140 mmHg / 2019-guideline control
   threshold, an external-cohort RR with no data, a mojibake table cell
   (UTF-8 mojibake glyphs, no illegal bytes), and two candidates: X correct;
   Y reporting kPa, proportion-scale ARR, population-SD SE, and a 130 mmHg
   threshold.

## Truth-based self-test (real run)

`python3 sample/selftest.py` — **50/50 PASS**. It copies the skill into an
isolated `weekly-skill` directory, runs it by absolute path from a foreign
cwd on the bundled case, and asserts the planted ground truth. Main-path
output (verbatim):

```
init: provisional artifact set written for case SELFTEST-ZR-001 (16 claims, grade=partially_reproduced)
MISSING:
  - C10 (risk_ratio): not attemptable — declared materials missing
  - contract field 'sponsor_notes': no honest source in the provided materials
  - C16: source line has encoding damage (mojibake); confirm the transcription at paper.md:L31
build: grade=partially_reproduced status=partial self_check=PASS
verify: PASS (0 fail(s))
```

Key numbers asserted:

- 16 claims ledgered, all anchored in `paper.md`; the mojibake table claim
  flagged `encoding_damage`.
- Forward recomputation from the 462-row data: control rate 13.42% vs
  reported 12.9% and intervention 8.23% vs 7.9% → `discrepant`; RR 0.6129
  vs 0.61 → `confirmed`; ARR 5.19 vs 5.0 pp → `discrepant`; NNT ceil(19.25)
  = 20 → `confirmed`; SBP difference −4.413 vs −4.4 mmHg → `confirmed`;
  CI [−6.12, −2.71] vs [−6.1, −2.7] → `confirmed`; incidence 11.72 vs 11.7
  per 100 PY → `confirmed`; controlled 48.92% vs 48.9% → `confirmed`.
- Inverse path: CI width implies SE = 0.867 ≠ reported 0.61 → SE
  `internally_inconsistent`; t(460) = −5.07 implies p = 5.78e-07 ≠ reported
  0.004 (which implies |t| = 2.89) → p `internally_inconsistent` while t
  itself `confirmed`; percent × n, rates → RR, rates → ARR, ARR → NNT all
  consistent.
- Attribution: rates/ARR resolved to `data_version` (stated 480 vs actual
  462 rows; event counts 31/19 match exactly and RR confirms, refuting a
  formula error); SE/p resolved to `reporting_inconsistency`; external RR
  0.68 `not_attemptable` with the missing cohort named. Grade
  `partially_reproduced`.
- Candidates: X matches recomputation on every compared quantity; probes
  fingerprint X as `sample_sd+mmhg` + `threshold_140`. Y's SBP difference
  (−0.588) and ARR (0.0519) are `explained_by_scale` (kPa→mmHg ×7.50062;
  proportion→percent ×100), its controlled proportion (22.51% vs 48.92%)
  differs and probes fingerprint Y as `population_sd+kpa` + `kpa` +
  `threshold_130`.
- Contract: Chinese fields （复现结论/对照表/归因/复算表） filled;
  `sponsor_notes` honestly null and listed unfilled; status `partial`.
- Determinism: two clean runs produce identical verdict sets. Overrides
  path: correcting the planted SE to 0.87 flips its verdict to `confirmed`,
  records the change, verify PASS. Degraded input: an empty case still
  yields a field-complete partial set with grade `cannot_judge`.

Defects the self-test caught during development (all fixed and locked by
assertions): the external-cohort RR was initially back-solved against
internal rates (now inverse checks pair internal claims only); zero-variance
probe datasets crashed candidates that divide by their SE (probes are now
jittered); the mean-difference pattern minted garbage claims from `t(460)`
and from `t(460) = -5.07` (pattern now requires a decimal value with no
`=` in the gap); the rerun manifest hashed `result.json` before it was
rewritten (manifest now excludes files written after it).

## Limits

- Claim ledgering is pattern-based over common English/Chinese statistical
  phrasings (rates with count pairs, RR/ARR/NNT, mean differences, CIs, SE,
  t/p, incidence, threshold proportions). Unusual phrasings and figure-only
  claims can be missed; every claim carries its anchor sentence and the
  checklist asks the agent to add missed claims via `extra_claims`.
- Forward recomputation covers two-arm tabular quantities derivable from
  provided CSVs; model retraining and arbitrary author code remain agent
  work recorded through `agent_notes.json`.
- Probe fingerprinting assumes candidates read `data.csv` from their
  working directory or accept it as argv; candidates with other interfaces
  fail with a recorded diagnosis and remain agent work.
- PDF input is not text-extracted by this package; papers provided as PDF
  need the agent to supply extracted text claims via `extra_claims` with
  page anchors.
