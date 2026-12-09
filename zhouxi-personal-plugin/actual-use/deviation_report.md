# RunLedger deviation audit — ledger.jsonl

Protocol: **Bohrium December Skill submission pack protocol (field-trial protocol)** (`bohrium-skill-pack-v1`) · Runs audited: **36** · Ledger chain: chain ok, 36 entries, head=82692acaa4e5d0e4

## Conclusions (every run concluded, no pending bucket)

| Run | Conclusion | Deviations |
|---|---|---|
| zhouxi-analysis-agent-out | reproducible | none |
| zhouxi-auto-classification-out | reproducible | none |
| zhouxi-biblio-cleaning-out | reproducible | none |
| zhouxi-boundary-router-out | reproducible | none |
| zhouxi-citation-check-out | reproducible | none |
| zhouxi-coverage-analysis-out | reproducible | none |
| zhouxi-data-cleaning-out | reproducible | none |
| zhouxi-deep-research-out | reproducible | none |
| zhouxi-doc-parsing-out | reproducible | none |
| zhouxi-draft-guard-out | reproducible | none |
| zhouxi-feasibility-out | not_reproducible | PARAM_OUT_OF_RANGE (n_files: 0 outside [1, 50]); ARTIFACT_MISSING (required artifact absent: SKILL.md); ARTIFACT_MISSING (required artifact absent: SUBMISSION.md); ARTIFACT_MISSING (required artifact absent: self-test.md); ARTIFACT_MISSING (required artifact absent: GITHUB_URL.txt) |
| zhouxi-fidelity-rewrite-out | reproducible | none |
| zhouxi-formula-reasoning-out | reproducible | none |
| zhouxi-kb-qa-out | reproducible | none |
| zhouxi-knowledge-graph-out | reproducible | none |
| zhouxi-library-management-out | reproducible | none |
| zhouxi-lit-screening-out | reproducible | none |
| zhouxi-lit-tracking-out | reproducible | none |
| zhouxi-logic-review-out | reproducible | none |
| zhouxi-methods-stats-review-out | reproducible | none |
| zhouxi-multi-db-search-out | reproducible | none |
| zhouxi-multi-doc-compare-out | reproducible | none |
| zhouxi-nanopublication-out | reproducible | none |
| zhouxi-paper-writing-out | reproducible_with_deviations | ARTIFACT_NOT_UTF8 (artifact not valid UTF-8: scripts/__pycache__/assemble.cpython-312.pyc); ARTIFACT_NOT_UTF8 (artifact not valid UTF-8: scripts/__pycache__/atoms.cpython-312.pyc); ARTIFACT_NOT_UTF8 (artifact not valid UTF-8: scripts/__pycache__/audit.cpython-312.pyc) |
| zhouxi-parameter-optimization-out | reproducible | none |
| zhouxi-patent-search-out | reproducible | none |
| zhouxi-reading-notes-out | reproducible | none |
| zhouxi-reproduction-out | reproducible | none |
| zhouxi-series-style-out | reproducible_with_deviations | ARTIFACT_NOT_UTF8 (artifact not valid UTF-8: serieskit/__pycache__/__init__.cpython-312.pyc); ARTIFACT_NOT_UTF8 (artifact not valid UTF-8: serieskit/__pycache__/audit.cpython-312.pyc); ARTIFACT_NOT_UTF8 (artifact not valid UTF-8: serieskit/__pycache__/dna.cpython-312.pyc); ARTIFACT_NOT_UTF8 (artifact not valid UTF-8: serieskit/__pycache__/glyphs.cpython-312.pyc); ARTIFACT_NOT_UTF8 (artifact not valid UTF-8: serieskit/__pycache__/render.cpython-312.pyc) |
| zhouxi-slide-gen-out | not_reproducible | PARAM_OUT_OF_RANGE (n_files: 0 outside [1, 50]); ARTIFACT_MISSING (required artifact absent: SKILL.md); ARTIFACT_MISSING (required artifact absent: SUBMISSION.md); ARTIFACT_MISSING (required artifact absent: self-test.md); ARTIFACT_MISSING (required artifact absent: GITHUB_URL.txt) |
| zhouxi-slide-template-out | reproducible | none |
| zhouxi-spec-export-out | not_reproducible | PARAM_OUT_OF_RANGE (n_files: 0 outside [1, 50]); ARTIFACT_MISSING (required artifact absent: SKILL.md); ARTIFACT_MISSING (required artifact absent: SUBMISSION.md); ARTIFACT_MISSING (required artifact absent: self-test.md); ARTIFACT_MISSING (required artifact absent: GITHUB_URL.txt) |
| zhouxi-stats-analysis-out | reproducible | none |
| zhouxi-systematic-review-out | reproducible | none |
| zhouxi-topic-evaluation-out | reproducible | none |
| zhouxi-trend-analysis-out | reproducible | none |

Conclusion counts: `{"reproducible": 31, "not_reproducible": 3, "reproducible_with_deviations": 2}`
Deviation code counts: `{"ARTIFACT_MISSING": 12, "ARTIFACT_NOT_UTF8": 8, "PARAM_OUT_OF_RANGE": 3}`

## Comparability groups (compare directly only within a group)

- **G1** (3 runs): zhouxi-feasibility-out, zhouxi-slide-gen-out, zhouxi-spec-export-out
  - signature: `crit[ARTIFACT_MISSING] `
- **G2** (33 runs): zhouxi-analysis-agent-out, zhouxi-auto-classification-out, zhouxi-biblio-cleaning-out, zhouxi-boundary-router-out, zhouxi-citation-check-out, zhouxi-coverage-analysis-out, zhouxi-data-cleaning-out, zhouxi-deep-research-out, zhouxi-doc-parsing-out, zhouxi-draft-guard-out, zhouxi-fidelity-rewrite-out, zhouxi-formula-reasoning-out, zhouxi-kb-qa-out, zhouxi-knowledge-graph-out, zhouxi-library-management-out, zhouxi-lit-screening-out, zhouxi-lit-tracking-out, zhouxi-logic-review-out, zhouxi-methods-stats-review-out, zhouxi-multi-db-search-out, zhouxi-multi-doc-compare-out, zhouxi-nanopublication-out, zhouxi-paper-writing-out, zhouxi-parameter-optimization-out, zhouxi-patent-search-out, zhouxi-reading-notes-out, zhouxi-reproduction-out, zhouxi-series-style-out, zhouxi-slide-template-out, zhouxi-stats-analysis-out, zhouxi-systematic-review-out, zhouxi-topic-evaluation-out, zhouxi-trend-analysis-out
  - signature: `crit[] `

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
