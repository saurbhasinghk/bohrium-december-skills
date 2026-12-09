# RunLedger deviation audit — zhouxi-enzyme-sample

Protocol: **Amylase activity assay (sample protocol)** (`amylase-assay-v2`) · Runs audited: **14** · Ledger chain: chain ok, 14 entries, head=d91b0db27c83122b

## Conclusions (every run concluded, no pending bucket)

| Run | Conclusion | Deviations |
|---|---|---|
| R01 | reproducible | none |
| R02 | reproducible | none |
| R03 | not_reproducible | PARAM_OUT_OF_RANGE_CRITICAL (temperature_c: 39.5 outside [36.0, 38.0]) |
| R04 | not_reproducible | PARAM_OUT_OF_RANGE_CRITICAL (ph: 6.2 outside [6.8, 7.2]) |
| R05 | not_reproducible | STEP_MISSING (required step not done: calibrate) |
| R06 | not_reproducible | ARTIFACT_MISSING (required artifact absent: calibration_curve.csv) |
| R07 | reproducible_with_deviations | PARAM_OUT_OF_RANGE (incubation_min: 36 outside [28.0, 32.0]) |
| R08 | reproducible_with_deviations | STEP_EXTRA (undeclared step done: freeze_thaw) |
| R09 | reproducible | none |
| R10 | not_reproducible | PARAM_MISSING_CRITICAL (temperature_c: not recorded (expected within [36.0, 38.0])) |
| R11 | reproducible_with_deviations | DURATION_ANOMALY (duration_min=95 vs median 43.5 (MAD 1.0, threshold 3.5*MAD)) |
| R12 | reproducible_with_deviations | PARAM_OUT_OF_RANGE (incubation_min: 25 outside [28.0, 32.0]); PARAM_OUT_OF_RANGE (substrate_mg_ml: 6.2 outside [4.5, 5.5]) |
| R13 | reproducible | none |
| R14 | not_reproducible | PARAM_OUT_OF_RANGE_CRITICAL (temperature_c: 35.0 outside [36.0, 38.0]) |

Conclusion counts: `{"reproducible": 4, "not_reproducible": 6, "reproducible_with_deviations": 4}`
Deviation code counts: `{"ARTIFACT_MISSING": 1, "DURATION_ANOMALY": 1, "PARAM_MISSING_CRITICAL": 1, "PARAM_OUT_OF_RANGE": 3, "PARAM_OUT_OF_RANGE_CRITICAL": 3, "STEP_EXTRA": 1, "STEP_MISSING": 1}`

## Comparability groups (compare directly only within a group)

- **G1** (1 runs): R06
  - signature: `crit[ARTIFACT_MISSING] temperature_c=in_range ph=in_range`
- **G2** (1 runs): R10
  - signature: `crit[PARAM_MISSING_CRITICAL] temperature_c=unrecorded ph=in_range`
- **G3** (1 runs): R14
  - signature: `crit[PARAM_OUT_OF_RANGE_CRITICAL] temperature_c=35.0 ph=in_range`
- **G4** (1 runs): R03
  - signature: `crit[PARAM_OUT_OF_RANGE_CRITICAL] temperature_c=39.5 ph=in_range`
- **G5** (1 runs): R04
  - signature: `crit[PARAM_OUT_OF_RANGE_CRITICAL] temperature_c=in_range ph=6.2`
- **G6** (1 runs): R05
  - signature: `crit[STEP_MISSING] temperature_c=in_range ph=in_range`
- **G7** (8 runs): R01, R02, R07, R08, R09, R11, R12, R13
  - signature: `crit[] temperature_c=in_range ph=in_range`

## Result statistics by conclusion

```json
{
  "not_reproducible": {
    "n": 6,
    "mean": 11.466667,
    "min": 8.3,
    "max": 15.8
  },
  "reproducible": {
    "n": 4,
    "mean": 12.425,
    "min": 12.1,
    "max": 12.7
  },
  "reproducible_with_deviations": {
    "n": 4,
    "mean": 12.3,
    "min": 10.8,
    "max": 13.9
  },
  "headline": {
    "mean_all_runs": 11.978571,
    "mean_reproducible_only": 12.3625,
    "n_excluded_not_reproducible": 6
  }
}
```

Headline: mean over all runs = 11.978571; mean over reproducible runs only = 12.3625 (6 not_reproducible run(s) excluded). Reporting the all-runs mean without this split would mix protocol-violating runs into the result.

## How to re-check any row

Open `artifacts/ledger.jsonl` (hash-chained run records), find the run_id, and compare its recorded parameters/steps/artifacts against `artifacts/protocol.json`. `runner.py verify` recomputes every conclusion from those two files and fails if any delivered conclusion disagrees.

## Limitations

- The audit checks recorded parameters, steps and artifacts against the protocol; it cannot detect a deviation that was never recorded (the ledger makes records tamper-evident after logging, not truthful at entry).
- Duration anomalies use a robust median/MAD rule and need at least 5 runs with durations; with fewer runs no duration conclusion is drawn.
- Comparability grouping is only as good as the declared comparability keys and critical flags in the protocol; undeclared confounders are not grouped on.
- Result statistics are descriptive splits by conclusion; the plugin does not run inferential tests on the result field.

## Evidence gaps (honest)

- Desktop-client installation not yet verified: this package was built and run in a Python environment; installing it in the Bohr science-space desktop client and re-running the bundled sample there is still pending (see trial-kit/TRIAL_GUIDE.md for the exact steps and evidence to return).
- No independent third-party user trial has been completed yet; the actual-use evidence bundled here is a developer-run field trial on real project artifacts plus automated self-tests, and is labeled as such — it is not presented as an independent user's usage.
