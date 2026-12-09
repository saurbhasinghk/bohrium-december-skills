# Field trial notes — RunLedger on real project artifacts (2026-12-09)

**What this is, honestly:** a developer-run field trial. On 2026-12-09 the
plugin was run against the real submission-pack directories of the
Bohrium December challenge production line (36 `zhouxi-*-out` packs in
the workspace), using a pack-completeness protocol
(`protocol_pack.json`: required SKILL.md / SUBMISSION.md / self-test.md /
GITHUB_URL.txt, all artifacts valid UTF-8, at most 50 files). The scan
recorded every file's SHA-256, size and UTF-8 validity mechanically
into the hash-chained ledger (`ledger.jsonl`, head `82692acaa4e5d0e4`);
`deviation_report.md` / `.json` are the plugin's own output, and
`run_log.txt` is the verbatim console log. This is real use on real
artifacts in the author's own research-production workflow. It is
**not** an independent user's trial and **not** a desktop-client
installation test — both gaps are stated in SUBMISSION.md and covered
by the trial kit.

## Results (plugin output, 36 packs)

- 31 packs: `reproducible` (complete, clean).
- 3 packs: `not_reproducible` — `zhouxi-feasibility-out`,
  `zhouxi-slide-gen-out`, `zhouxi-spec-export-out` are **empty
  directories** (0 files; all four required artifacts missing). These
  are wave-4 packs whose workers had not yet delivered at scan time;
  the audit correctly refuses to call an empty pack complete.
- 2 packs: `reproducible_with_deviations` — `zhouxi-paper-writing-out`
  and `zhouxi-series-style-out` contain `__pycache__/*.pyc` files
  (8 non-UTF-8 artifacts), i.e. Python bytecode caches that should
  not ship in a submission pack. The packs are otherwise complete.

## Why this mattered (actual improvement, verifiable)

Before this run, pack completeness was checked pack-by-pack by eye
during each worker's self-check. One scan + one audit command replaced
36 manual directory inspections and surfaced two defect classes that
manual checks had missed in already-finished packs: stray `.pyc`
caches in two submitted-wave packs, and empty output directories that
look "present" in a listing but contain nothing. Every finding is
re-checkable from `ledger.jsonl`: each pack's file list with SHA-256
hashes is recorded, so a reviewer with the repository can recompute
the same conclusions with `runner.py audit`.

## Reproduce it

```bash
python3 scripts/runner.py audit --ledger actual-use/ledger.jsonl \
  --protocol actual-use/protocol_pack.json \
  --out actual-use/deviation_report.md --json actual-use/deviation_report.json
```

Re-running the audit on the bundled ledger reproduces the same
conclusions (the ledger is hash-chained; editing any record breaks
the chain and the audit refuses to run).
