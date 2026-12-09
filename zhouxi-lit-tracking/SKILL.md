---
name: literature-watch-ledger
description: Track new literature as an append-only event ledger over three clocks (published, indexed, snapshot-seen) instead of a repeated search — fingerprint each incoming record (canonical DOI, arXiv, title word-2-shingle/CJK-bigram Jaccard inside author-year blocks), adjudicate exactly one concluded ledger event per record (first-seen new, backfill arrival with index-lag days, version promotion/revision, retraction, already-ledgered, duplicate arrival, outside window), score it on concept polarity, TF-IDF novelty against the baseline centroid and citation-neighbourhood proximity to seeds, allocate alerts from a per-window token bucket with a logged retraction bypass, advance the watermark only on full source coverage, and emit a replayable watch specification. Use when "what is new since last time" must be provable event by event, with duplicate and false-alert volume budgeted rather than hoped away.
---

# 最新文献发现与追踪 — Event Ledger + Three Clocks

## Do this first — the whole mandatory path (2 commands + 1 flat file)

The skill is installed at `/skills/weekly-skill`. Always call the script by
that absolute path; your working directory will not contain it.

**Step 1 — one command runs everything and writes a complete product set.**

```bash
python3 /skills/weekly-skill/watch_ledger.py --auto --input-dir /input --work-dir /app/work --out-dir /app/output
```

This scans `/input` (`case.json`, `task.md`, baseline/window records in
JSON/JSONL/CSV/TSV with English or Chinese headers), drafts
`/app/work/watch.json` — a script-generated **read-only draft** (tracking
question, concepts with required flags, window bounds transcribed from the
case or task text, declared sources, token-bucket size). Read it to check
the watch; never edit it (build re-drafts it and ignores hand edits —
corrections go through `review_flat.json`, Step 2). The script then splits
baseline vs window records, fingerprints and dedups them, adjudicates one
concluded ledger event per window record, scores novelty/proximity,
allocates alerts from the token bucket, decides the watermark, and writes
the full product set to `/app/output/` (`result.json` with `case_id` and
every `output_contract` field, `ledger_events.json`, `alert_plan.json`,
`watch_spec.json`, `tracking_digest.md`). It prints a `MISSING:` line
naming the review-queue ids and any unfilled contract fields, plus
`SELF_CHECK: PASS/FAIL`. After this step the deliverable is already
complete: every record carries a concluded event and alert decision.

**Step 2 — review only the queue, by editing ONE flat file:
`/app/work/review_flat.json`. That is the only file you ever edit.**

Open `/app/work/review.md` (queue: missing-date, encoding-damaged,
abstract-missing, negated-concept and borderline-relevance events) and
read `/app/work/watch.json` to sanity-check the drafted watch against the
case — concepts, window, sources, bucket size. `watch.json` is a
script-generated read-only draft: **do not edit it**, and never edit
output JSON. Both kinds of correction go into the one flat file
`review_flat.json`, a flat `{"<record_id>": "immediate"|"digest"|"suppress"}`
map prefilled with the current alert decisions plus one reserved key:

- **Alert flip**: for queue records where the provided materials settle
  the alert decision, flip that record's value. Read the event's
  `relevance_detail` (per-concept polarity with evidence fragments),
  clocks and basis first. If the materials do not settle it, leave the
  concluded decision standing.
- **Watch correction**: if the draft misreads the case, put the
  correction in the reserved `"__watch__"` object in that same file —
  e.g. `{"__watch__": {"bucket_tokens": 3, "window_end": "2026-12-08",
  "concept_terms_add": {"solid_state": ["固态电解质"]}}, "W12": "immediate"}`.
  Supported fields are exactly what the engine reads: `bucket_tokens`,
  `digest_floor`, `backfill_lag_days`, `window_start`, `window_end`,
  `timezone_offset_hours`, `cadence`, `concepts` (full replacement),
  `concept_terms_add`. Anything else is audited as ignored, never
  silently applied.

**Step 3 — build applies flips and re-checks.**

```bash
python3 /skills/weekly-skill/watch_ledger.py build --input-dir /input --work-dir /app/work --out-dir /app/output
python3 /skills/weekly-skill/watch_ledger.py verify /app/output/result.json
```

Build re-drafts the base watch (so `watch.json` stays a read-only draft),
applies your `__watch__` override and your flips, and re-runs the ledger.
Each flip keeps an audit trail (replaced decision + reason) and each watch
override is recorded in `result.json: watch_override_audit` with a
`WATCH_OVERRIDE:` line printed. Build then prints `MISSING:` again and
verifies. Deliver when `SELF_CHECK: PASS` and verify prints
`VERIFY: PASS`. Status is `completed` only then and with no unfilled
contract field, no unprocessable record and no failed source; otherwise
`partial` with the limits named — never paper over it. At most 2 extra
flip/build rounds.

That is the whole path. Everything below is reference.

## Runtime contract

- Inputs: `/input/case.json` and `task.md`, plus the tracking materials
  the case provides (baseline snapshot, window records, source responses,
  reference lists). Read the actual files; never infer record content
  from labels or filenames.
- Outputs under `/app/output/`: `result.json` (`case_id` + every
  `output_contract` field verbatim; unfillable fields are present as
  null, listed in `unfilled_contract_fields` with reasons, and force
  status `partial`), plus the artifact files named in Step 1. Canonical
  English artifact keys are also present whatever language the contract
  uses.
- The engine is three Python-3 standard-library modules: `ledger.py`
  (fingerprinting, three clocks, concept polarity), `novelty.py`
  (TF-IDF novelty, coupling proximity, token-bucket allocation),
  `watch_ledger.py` (watch drafting, event adjudication, contract
  filling, CLI). Run them; do not hand-simulate the arithmetic.
- Never fabricate papers, dates, DOIs or version relations. "New" means
  new relative to the provided baseline and window; never claim global
  latest-publication or live-remote coverage the materials do not
  contain. Alerts report literature events, not scientific conclusions.
- Budget: 64 requests / 900 s. The mechanical pass is two script runs;
  spend the rest on Step 2.

## How an event is adjudicated (the ledger ladder)

1. **Fingerprint dedup**: canonical DOI (resolver prefixes stripped,
   case-folded), else arXiv id (version kept as metadata), else title
   2-shingle / CJK-bigram Jaccard ≥ 0.8 inside an author block (any
   shared surname token) with year within 1. Retraction notices also
   match by title containment (the target title inside the notice
   title). Year always carries provenance (`published_date` wins over
   the `year` field — online-first vs issue year — then
   `indexed_date_fallback`, else `missing`, never inferred).
2. **Three clocks**: published, indexed, snapshot watermark. Window
   membership is decided on the indexed clock, `(window_start,
   window_end]` by instant after timezone normalization. The
   published↔indexed lag in days is computed for every record.
3. **Exactly one concluded event per window record**, in this order:
   `duplicate_arrival` (same ledger item already canonical in this
   window) → `retraction_event` → `outside_window` →
   `version_promotion` (baseline preprint now published) /
   `version_revision` (correction, erratum, new arXiv version) →
   `already_ledgered` (baseline match at same version level) →
   `backfill_arrival` (published at/before the watermark but indexed
   inside the window — database lag, recovered with lag days, never
   dropped) → `first_seen_new`. A record with no indexed date is
   concluded as `first_seen_new` with `date_missing` flagged and
   provisional grading — concluded, never left in an undecided bucket,
   and never dated by invention.
4. **Three-axis scoring**: relevance = concept polarity (word-boundary
   matching, so `solid` does not fire inside `consolidated`; negation
   checked before and after the hit, so `without a solid-state
   electrolyte` and `was not assessed` read as negated; a negated
   required concept caps relevance at 0.1) with an evidence fragment
   per concept; novelty = 1 − TF-IDF cosine to the baseline corpus
   centroid (how much the record moves the picture); proximity =
   bibliographic coupling + shared-author + shared-venue distance to
   the seed set. Priority = 0.5·relevance + 0.3·novelty + 0.2·proximity.
   The ranking reports all three axes per item — a high-novelty,
   low-proximity item is visible as exactly that.
5. **Token-bucket alerts**: each window gets `bucket_tokens` immediate
   alerts (default 5). Candidates are ranked by priority; tokens are
   spent in rank order; the rest go to digest (below `digest_floor`:
   digest appendix). Retractions bypass the bucket and the bypass is
   logged in `bucket_log`. Duplicates, already-ledgered, outside-window
   and noise-floor records are suppressed and never consume tokens.
   Every alert carries `alert_key = sha256(id|event_type|window_end)[:16]`,
   so re-running the same window reproduces identical keys and a retry
   cannot double-push.
6. **Watermark**: advances to window end only if every declared source
   succeeded; a failed source holds the watermark, names the uncovered
   interval, and the next run re-covers it. An empty window with all
   sources succeeded is coverage, not failure: zero events, watermark
   advances.

## Output (per case, follow output_contract fields)

`result.json`: case_id; tracking question; window and watermark
decision with basis; baseline ids; `ledger_events` (one concluded event
per window record: clocks, match kind and target, version chain,
relevance detail with evidence fragments, novelty/proximity/priority,
alert decision + key + reason); `new_items` and `novelty_ranking`;
version updates, retractions, backfills; `alert_plan` with bucket log;
counts that reconcile (window records = sum of event types, checked);
sources status; maintained `watch_spec` (concepts, window/timezone
rule, dedup thresholds, bucket size, cadence — complete enough that
another agent runs the next window without re-deriving anything);
evidence record with replay rule; uncertainties; omissions;
unprocessable records by id with the parse problem. `tracking_digest.md`
is the same in human-readable form. Coverage is checked, not assumed:
`verify` fails on unreconciled counts, duplicate events, non-unique
alert keys, or any record lacking a concluded event/alert decision.

## Failure handling

- **No live search / fixed responses only**: run the ledger on the
  provided records; the watch spec marks live execution as the
  operator's next step. Never fabricate the records a live search
  "would have" returned.
- **Source failure / rate limit / timeout**: declared failures hold the
  watermark for that source, the gap is named in omissions, and no
  alerts are emitted for the uncovered interval.
- **Missing dates**: concluded with `date_missing`, provisional, listed
  in uncertainties; never invent a date. Missing DOI/arXiv falls back
  to the shingle fingerprint and the weaker key is named in the match.
- **Encoding damage** (UTF-8 mojibake / replacement characters in
  title or abstract): flagged per field, text evidence marked degraded,
  record still concluded and queued for review.
- **Metadata conflicts** inside a matched chain (year, DOI, dates):
  the year provenance rule decides the displayed year and the conflict
  stays visible in the event; nothing is silently resolved.
- **Empty window**: zero events, queries/watch listed, watermark
  advances if all sources succeeded.
- **Pipeline failure**: a partial `result.json` is still written
  (status `partial`, failure named, nothing fabricated) and the run
  exits non-zero.
- **Re-run**: identical inputs → identical events, alert keys and
  `run_id` (hash of baseline ids + window ids + watch core).

## Configuration

All knobs live in the watch JSON drafted by the script and corrected
only via `__watch__`: concepts (terms, required flag), window bounds
and timezone, declared/succeeded sources, `bucket_tokens`,
`digest_floor`, `backfill_lag_days`, dedup thresholds (shingle
Jaccard 0.8, author block, year tolerance 1), cadence. Changing the
topic means a new case/watch — the engine stays fixed. `sample/`
(solid-state battery tracking: baseline 5, window 12 with a version
promotion, a DOI-variant duplicate, a negated control study, a
backfill with online-first year provenance, a retraction, a substring
trap, mojibake, a Chinese record, an out-of-window record and a
missing abstract) is the worked example; see `self-test.md`.

## Hard rules

- No "new" without a baseline, a watermark and a window.
- No fabricated papers, dates, DOIs or version relations.
- Preprint and published version are one chain, never two discoveries.
- Watermark advances only on full source coverage; gaps are named.
- Alert volume is budgeted by the token bucket; retraction bypasses
  are logged, never silent.
- Every alert is keyed and replayable; re-runs never double-push.
