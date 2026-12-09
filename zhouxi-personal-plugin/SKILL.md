---
name: run-ledger-deviation-audit
description: "Audit a batch of research runs against a protocol template and decide, mechanically, which runs are reproducible and which may be compared directly: log every run once into an append-only SHA-256 hash-chained ledger (CSV/JSON import or mechanical directory scan with per-file hashes), check each run's recorded parameters against tolerance intervals, required/optional steps, required artifacts and expected hashes, UTF-8/file-count rules and a robust median/MAD duration-anomaly rule, give every run exactly one conclusion (reproducible / reproducible_with_deviations / not_reproducible), group runs by comparability signature (critical deviation codes + comparability-key bins) so direct comparison is claimed only within a group, and split result statistics by conclusion so protocol-violating runs cannot silently move the headline mean. Use when a researcher has many experiment/training/collection runs and must know which ones deviated from the protocol, which results may be pooled, and whether a reported number survives excluding the deviating runs."
---

# RunLedger — 实验运行台账与方案偏离审计

## Do this first — one command runs the whole audit

```bash
python3 /skills/weekly-skill/scripts/runner.py --auto --case /input/case.json --task /input/task.md --input-dir /input --out /app/output --work /app/work
```

`--auto` inventories `/input` (case.json + task.md + a `protocol*.json`
+ a `runs*.csv/json/jsonl`, or a `scan` spec in case.json), immediately
writes a contract-complete provisional artifact set, then does the real
work: imports or scans the runs into a hash-chained ledger, audits
every run against the protocol, groups runs by comparability
signature, splits result statistics by conclusion, and builds
`result.json` (case_id + every `output_contract` field) and
`report.md`. **If you run nothing else, the deliverable is already a
genuine, recomputable audit.** A mis-pointed `--input-dir` never
overwrites an existing good `result.json` (it prints
`MISPOINT_GUARD` and exits 0).

## Then verify (mandatory gate)

```bash
python3 /skills/weekly-skill/scripts/runner.py verify --case /input/case.json --task /input/task.md --input-dir /input --out /app/output --work /app/work
```

Verify independently recomputes from the delivered files: contract
presence and derived content, ledger hash-chain integrity, every run
conclusion recomputed from `artifacts/ledger.jsonl` +
`artifacts/protocol.json`, comparability groups recomputed,
result statistics recomputed, and every run_id present in the report.
It must print `VERIFY: PASS`. Fix table:

| Failure | Fix |
|---|---|
| `contract_fields_*` | Re-run `--auto`; a still-unfilled field has no honest source — leave it `null` (it is named in `unfilled_contract_fields`) or supply it via the flat agent file and run `build` |
| `ledger_hash_chain` | A delivered ledger record was edited — re-run `--auto` to rebuild the ledger from the inputs; never hand-edit the ledger |
| `conclusions_recompute` / `groups_recompute` | Delivered audit disagrees with ledger+protocol — re-run `--auto` |
| `result_statistics_recompute` | Re-run `--auto` |
| `report_contains_runs` | Report is stale — re-run `--auto` |

At most 2 repair rounds; after that deliver the honest partial result
with the failing check disclosed in `limitations`.

## Optional agent input — exactly one flat file

The only file an agent may fill is `/app/work/agent_notes.json`, a flat
JSON object of string values. Recognized keys: `run_note_<run_id>`
(a human note attached to that run's reproducibility entry — it never
changes the mechanical conclusion) and any contract field name mapped
to a string for fields the driver honestly cannot derive. After
editing it, rebuild without re-auditing:

```bash
python3 /skills/weekly-skill/scripts/runner.py build --case /input/case.json --task /input/task.md --input-dir /input --out /app/output --work /app/work
```

`build` prints `MISSING: ...` listing every contract field still
unfilled, then re-run `verify`. Never edit the ledger, artifacts, or
`result.json` by hand.

## Check task coverage

Read `/app/output/artifacts/task_coverage.json` (also in
`result.json`). Every extracted task ask is `answered` or `partial`
with its evidence artifact. For a `partial` ask the driver genuinely
cannot compute (e.g., an inferential test on the result field — the
plugin deliberately reports descriptive splits only): compute it
yourself from the delivered ledger with the same discipline (named
inputs, declared checks), write the artifact under
`/app/output/artifacts/`, add its text value to the flat agent file
under the relevant contract field, then run `build` and `verify`.

## How the audit works (declared rules)

- **Ledger**: append-only JSONL; each entry carries `seq`,
  `prev_hash`, and `hash` = SHA-256 over the canonical entry, so
  editing a past run record breaks the chain and `verify`/`audit`
  refuse it. Appending an existing `run_id` is idempotent. Runs enter
  by CSV/JSON/JSONL import (`param_<name>` columns, `steps_done` and
  `artifacts_present` as `;`-lists) or by directory scan (each
  subdirectory is one run; every file's SHA-256, size and UTF-8
  validity are recorded mechanically).
- **Protocol**: JSON with `parameters` (each `target`+`tolerance` or
  `min`+`max`, optional `critical` flag), `required_steps`,
  `optional_steps`, `required_artifacts`, optional
  `expected_hashes`, `require_utf8_artifacts`, `max_files`,
  `comparability_keys`, `duration_field`, `result_field`. Invalid
  protocols (duplicate names, missing bounds, comparability keys that
  are not declared parameters) are rejected with named errors.
- **Deviations** (each recorded with code + detail): 
  `PARAM_OUT_OF_RANGE(_CRITICAL)`, `PARAM_MISSING(_CRITICAL)`,
  `STEP_MISSING` (critical), `STEP_EXTRA`, `ARTIFACT_MISSING`
  (critical), `ARTIFACT_HASH_MISMATCH` (critical),
  `ARTIFACT_NOT_UTF8`, `FILE_COUNT_OVER_LIMIT`, and
  `DURATION_ANOMALY` (duration beyond median ± 3.5·MAD; needs ≥5
  runs with durations, otherwise no duration conclusion is drawn).
- **Conclusions** — every run gets exactly one, never a pending
  bucket: `not_reproducible` if any critical deviation exists,
  `reproducible_with_deviations` if only non-critical deviations
  exist, else `reproducible`.
- **Comparability**: signature = sorted critical deviation codes +
  binned comparability keys (`in_range`, the actual out-of-range
  value, or `unrecorded`). Direct comparison is claimed only within
  a group; the report says so per group.
- **Result statistics**: when the protocol declares `result_field`,
  values are split by conclusion and the headline reports both the
  all-runs mean and the reproducible-only mean with the excluded
  count — a protocol-violating run cannot silently move the number
  a paper reports.

## Standalone plugin commands (no pipeline needed)

```bash
python3 /skills/weekly-skill/scripts/runner.py log   --ledger ledger.jsonl --runs runs.csv
python3 /skills/weekly-skill/scripts/runner.py scan  --ledger ledger.jsonl --root ./packs --suffix=-out
python3 /skills/weekly-skill/scripts/runner.py audit --ledger ledger.jsonl --protocol protocol.json --out deviation_report.md
```

`log`/`scan` append runs to the ledger (idempotent by run_id);
`audit` verifies the chain, audits, and writes the report (plus
`--json` for the machine-readable audit). These are the commands a
researcher runs per batch in a desktop-client local task.

## Failure handling

| Situation | Required behavior |
|---|---|
| Input dir mis-pointed (no case/protocol/runs) | Existing good `result.json` is preserved (`MISPOINT_GUARD`, exit 0); with no existing result, a `failed` result.json is written naming the reason |
| Protocol invalid | Named validation errors; fix the protocol, never audit against a guessed one |
| Run record edited after logging | Hash chain breaks; `verify` FAILs and `audit` refuses — rebuild the ledger from source inputs |
| Parameter not recorded | `PARAM_MISSING(_CRITICAL)` — absence is a deviation, never imputed |
| Fewer than 5 durations | No duration-anomaly conclusion (disclosed), other checks unaffected |
| Deviation never recorded at entry | Undetectable by design — the ledger makes records tamper-evident after logging, not truthful at entry; stated in limitations |

## Evaluation against the original need

The need: a researcher with dozens of runs cannot tell, from a
notebook or spreadsheet, which runs actually followed the protocol,
which results may be pooled, or whether the headline number depends
on deviating runs — so deviating runs are pooled silently, or good
runs are discarded by gut feeling.

- In the bundled sample (14 amylase-assay runs with planted
  deviations), the audit concluded 4 reproducible / 4 with
  deviations / 6 not reproducible, each with named codes, and showed
  the headline mean moving from 11.978571 (all runs) to 12.3625
  (reproducible only) — the exact distortion the plugin exists to
  expose. Self-test: 27 checks, all pass, including tamper
  detection and the mispoint guard.
- In the bundled field trial on 36 real submission packs, one scan +
  one audit replaced 36 manual inspections and found 3 empty pack
  directories and 2 packs shipping stray `.pyc` caches — findings
  re-checkable from the bundled hash-chained ledger.
- Costs that remain: runs must be recorded once (CSV or directory
  scan) and the protocol's tolerances/critical flags must be
  declared honestly; the plugin removes re-checking, not recording.
- Known limits: unrecorded deviations are undetectable;
  comparability is only as good as the declared keys; result
  statistics are descriptive, not inferential.

## Self-check before delivering

1. `result.json` contains `case_id` and every `output_contract`
   field; `status` matches what actually ran.
2. Every run has exactly one conclusion with named deviation codes;
   no pending bucket.
3. `verify` prints `VERIFY: PASS` (chain, conclusions, groups,
   statistics all recomputed from delivered files).
4. Comparability claims are made only within groups.
5. Evidence gaps are stated honestly (desktop-client verification
   and independent user trial pending — see `trial-kit/`); self-tests
   and the developer field trial are never presented as user usage.
