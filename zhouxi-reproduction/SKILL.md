---
name: paper-reproduction-dualpath-audit
description: Reproduce and verify a paper's reported results by dual-path arithmetic audit — ledger every numeric claim with a file:line anchor, a unit tag, and a tolerance declared before judging; check each claim forward (recompute from the provided data) and inverse (back-solve what the paper's own companion numbers imply: CI width implies SE, t implies p, percent times n implies count, rates imply RR); run a scale-rescue scan (percent vs proportion, per-100 vs per-1000 person-years, mmHg vs kPa) before calling anything a mismatch; execute every provided candidate method and fingerprint its actual formula with designed probe inputs (SD convention, unit system, classification threshold); attribute every discrepancy to a specific cause backed by checks that were actually run; and deliver a graded verdict (reproduced / partially reproduced / not reproduced / cannot judge) with a re-runnable artifact set. Use for paper-reproduction and method-verification tasks over provided papers, appendices, code, logs, and datasets.
---

# Paper Reproduction — Dual-Path Audit（论文复现与方法验证）

## Main path (run this first, literally)

```bash
python3 /skills/weekly-skill/repro_audit.py run --case /input/case.json --input-dir /input --work-dir /app/work --out-dir /app/output
```

One command runs the whole pipeline: it ledgers every numeric claim in the
provided paper (anchor, unit, pre-declared tolerance), recomputes each claim
forward from the provided data, back-solves the inverse consistency checks,
executes every provided candidate method and fingerprints it with probe
inputs, attributes discrepancies, and writes a complete artifact set to
`/app/output` (including `result.json` with `case_id` and every
`output_contract` field). It prints a `MISSING:` list naming everything that
still needs your work.

Then read `/app/work/review_checklist.md`, do the named work, record it in
the ONE flat file `/app/work/agent_notes.json`, and re-run:

```bash
python3 /skills/weekly-skill/repro_audit.py build --case /input/case.json --input-dir /input --work-dir /app/work --out-dir /app/output
python3 /skills/weekly-skill/repro_audit.py verify --case /input/case.json --input-dir /input --work-dir /app/work --out-dir /app/output
```

Hard rules:

- Absolute paths only; never rely on shell variables across commands.
- A complete provisional artifact set exists after the first command. If you
  run out of budget, deliver it — it is field-complete and honest about what
  is missing.
- Never hand-edit `result.json`. Corrections go through `agent_notes.json`
  and land in `change_records`.
- Never fabricate a reproduced value, a parameter, or a dataset. A claim that
  cannot be attempted says so and names the missing material.

## Why dual-path

A reproduction mismatch has three very different meanings that a single
recomputation cannot tell apart: **the paper contradicts itself** (its CI
implies an SE different from the one it prints), **the provided data differ
from the paper's data** (stated denominators exceed the rows supplied, yet
ratios still confirm), and **the units or scale differ** (a candidate reports
kPa where the paper reports mmHg). This skill separates them mechanically:

- **Forward path** — recompute the quantity from the provided data
  (rates, RR, ARR, NNT, mean difference with sample- and population-SD
  standard errors, t and p via an incomplete-beta t CDF, incidence per
  100/1000 person-years, threshold proportions).
- **Inverse path** — back-solve the paper's own numbers against each other:
  percent × n must be a near-integer count; a 95% CI's width implies an SE
  and its centre must equal the reported difference; a t statistic implies a
  p-value (and a reported p implies a |t|); reported rates imply the RR and
  ARR; an ARR implies the NNT under both ceil and nearest rounding. A failed
  inverse check indicts the pair; the member whose forward recomputation
  also fails is the inconsistent one.
- **Scale-rescue scan** — before any mismatch verdict, test declared scale
  hypotheses (×100 / ÷100 percent↔proportion, ×10 / ÷10 per-100↔per-1000
  person-years, mmHg↔kPa, mg/dL↔mmol/L glucose, complements). A rescued
  mismatch is reported as `confirmed_after_scale` with the hypothesis named —
  explained, never silently rescaled.
- **Probe fingerprinting** — candidates are not only run on the case data;
  they are run on designed probe inputs that reveal their actual formula: a
  3-per-arm dataset whose sample- vs population-SD standard errors differ by
  ~22%, a dataset with a known −4.0 mmHg difference (kPa output is
  −0.533), and follow-up values between 130 and 140 (a 100% vs 0% controlled
  proportion reveals the threshold actually used). Output matching alone
  cannot distinguish these; probes can.

## Tolerances (declared before judging)

`init` writes `tolerance_ledger.json` before any verdict: half a rounding
unit of the printed precision by default; ratios accept half a rounding unit
or 1% relative, whichever is larger; p-values are judged on order of
magnitude (log10 band 0.5) plus an absolute floor; NNT is accepted when it
equals ceil or nearest of 1/ARR; CI endpoints use half a rounding unit with
a 0.15 floor. Widening a tolerance after seeing a result requires a
correction entry with a stated basis in `agent_notes.json`.

## Verdicts and grade

Per claim: `confirmed` (forward recomputation within tolerance),
`confirmed_after_scale` (a named scale hypothesis explains the gap),
`discrepant` (outside tolerance, no rescue), `internally_inconsistent`
(inverse path fails and forward recomputation disagrees),
`not_attemptable` (declared materials missing, named), `not_attempted`
(no recomputation path — agent work, named in MISSING).

Grade (hard rules over the verdict table): `cannot_judge` when no
attemptable claim was attempted; `not_reproduced` when a central claim is
discrepant/inconsistent with attribution `reporting_inconsistency` or
unresolved, or a central claim is not attemptable because declared materials
are missing; `reproduced` when every attemptable claim confirms;
`partially_reproduced` otherwise, with the basis listing exactly which
claims stand and which gaps remain.

## Attribution

Every `discrepant` / `internally_inconsistent` claim gets ranked candidate
causes, each backed by checks that were actually run (status `ran` with a
result, or `cannot_run` with the reason): forward recompute, inverse
consistency, scale-rescue scan, data fingerprint (stated n and denominators
vs actual rows/arms), verbatim anchor check, declared-vs-actual environment
diff, parameter provenance (paper threshold + guideline year vs code
threshold), and probe fingerprints. Causes: `data_version`,
`reporting_inconsistency`, `scale_or_unit`, `parameter_provenance`,
`implementation_formula`, `environment`, `unresolved`. A cause resolves only
when its supporting check ran; `implementation_formula` is refuted when a
ratio recomputed from the same counts confirms while its component rates
discrepant — a formula error would move the ratio too.

## Your review work

`agent_notes.json` is the only file you edit. Flat keys:

```json
{
  "extra_claims": [{"kind": "risk_ratio", "value": 0.74, "anchor": "paper.md:L12",
                    "sentence": "...", "central": true, "basis": "mined by eye"}],
  "claim_corrections": {"C8": {"value": 0.87, "basis": "erratum in appendix"}},
  "candidate_hints": {},
  "attribution_notes": {"C1": "denominators confirmed against registry extract"},
  "centrality_overrides": {"C10": true},
  "missing_acknowledged": []
}
```

Work the checklist top to bottom: confirm each ledgered claim against its
anchor sentence (value, metric, arm, conditions); add claims the patterns
missed; run the method yourself for `not_attempted` claims and record the
value as a correction with its run basis; resolve `unresolved` attributions
by running the named discriminating check; confirm any claim whose source
line carries encoding damage (mojibake is flagged in the ledger, numbers are
still extracted, provenance marked degraded). Then `build` and `verify`
until PASS.

## Runtime contract

- Inputs: `/input/case.json` (`case_id` + every `output_contract` field) and
  `task.md`, plus the case materials: paper text, appendices, candidate
  code, datasets, logs. Read the actual files; organizer-provided synthetic
  experiments are evidence about the provided materials only, never the
  original authors' code or a physical experiment.
- Outputs under `/app/output`: `result.json` (case_id + all contract fields,
  honest `status`, unfilled fields named, `change_records`, MISSING list),
  `claim_ledger.json`, `dualpath_checks.json` (forward recomputations +
  inverse checks + verdicts), `tolerance_ledger.json`,
  `candidate_runs.json`, `probes.json`, `env_snapshot.json`,
  `materials_register.md`, `reproduction_report.md`, `rerun_manifest.json`
  (SHA-256 of artifacts), `self_check.json`.
- Contract fields are filled by exact → alias (incl. Chinese) →
  token-overlap matching over the computed evidence pool; a field with no
  honest source stays null, is listed in `unfilled_contract_fields`, and the
  status is `partial`.

## Failure handling

| Situation | Handling |
|---|---|
| Declared data/code missing (e.g. external cohort) | Materials register entry `missing`; affected claims `not_attemptable` with items named; never substitute similar data |
| Candidate crashes / times out | Run record with exit status and a diagnosis (missing module, missing file); named in MISSING for agent repair |
| Candidate outputs unlabelled | Not bound; values listed as unbound rather than guessed |
| Paper numbers mutually inconsistent | `internally_inconsistent` verdict on the member whose forward recomputation also fails; the confirming member stands |
| Encoding damage in source | Claim flagged `encoding_damage`, number still extracted, checklist asks for transcription confirmation |
| Pipeline failure | A field-complete partial `result.json` is still written naming the failure; never zero artifacts |
| Budget exhausted | Deliver the provisional set from the first command |

## Bundled files

- `repro_audit.py` — pipeline CLI (`init` / `build` / `verify` / `run`), stdlib only.
- `ledger.py` — claim/parameter/materials ledgering with anchors, unit tags, mojibake detection.
- `dualpath.py` — forward recomputation, inverse back-solve checks, scale-rescue scan, t-distribution math.
- `sample/` — constructed two-arm study case (paper, data, two candidates) with `selftest.py` (50 truth-based assertions, all passing; see `self-test.md`).
