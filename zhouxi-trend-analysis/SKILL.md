---
name: lifecycle-trend-frontier-analysis
description: Judge where a research direction stands, where it is heading, and where the real openings are, from a defined literature corpus — mine the case materials mechanically (JSON/JSONL/CSV/TSV/BibTeX/RIS/Markdown/PDF incl. hex-encoded text, cue-anchored publication years, mojibake repair), place every topic in a lifecycle state machine driven by nonparametric trend tests (Mann-Kendall + Theil-Sen), Kleinberg-style burst intervals, logistic diffusion phase and recent/prior rate ratios, verdict frontiers only when expansion, an active burst, early diffusion and venue spread agree, pick representatives by role (originator/bridge/consolidator/challenger) with explicit tie-breaks, separate true renames from successions with IDF-weighted distinctive-token similarity plus bridge-record evidence, and claim research gaps only with documented exclusion evidence. Every record and every topic receives a concluded disposition; a corpus without a baseline window yields INDETERMINATE_NO_BASELINE, never a fabricated emergence. Use when a direction must be judged from cross-year literature with re-checkable numbers.
---

# 研究前沿与趋势分析 — Lifecycle State Machine

## Do this first — the whole mandatory path (2 commands + 1 flat file)

The skill is installed at `/skills/weekly-skill`. Always call the
script by that absolute path; your working directory will not
contain it.

**Step 1 — one command mines, computes, and writes a complete
product set.**

```bash
python3 /skills/weekly-skill/trend_pipeline.py --auto --case /input/case.json --task /input/task.md --input-dir /input --work-dir /app/work --out-dir /app/output
```

This mines every material under `/input` into records (JSON/JSONL/
CSV/TSV with English or Chinese headers incl. Scopus/WoS/CNKI
exports and BOM handling, BibTeX, RIS, Markdown
tables and reference lists, PDF text layers with literal **and
hex-encoded** string operands in compressed or uncompressed
streams), anchors each publication year to
its cue (explicit field > copyright line > published/accepted line
> title block; cited years, narrative-citation years,
Received/submission years and References-section years never
win), repairs UTF-8 mojibake where a round-trip improves it,
dispositions **every** record exactly once (used /
duplicate_merged / rejected_with_reason — no pending bucket),
computes the lifecycle table, frontier verdicts, role
representatives, rename/succession classification and gap
candidates, and writes the full product set to `/app/output/`
(`result.json` with `case_id` and every `output_contract` field
verbatim, `trend_report.md`, `evidence_matrix.json`,
`lifecycle_tables.json`) plus work files (`records.json`,
`mining.json`, `review.md`, `review_flat.json`). It prints
`MISSING: [...]` and `SELF_CHECK: PASS/FAIL`. After this step the
deliverable is already complete.

**Step 2 — adjudicate by editing ONE flat file:
`/app/work/review_flat.json`. That is the only file you ever edit.**

Read `/app/work/review.md` and work its checklist in order:
(1) unmined files — transcribe them into `/input` as JSON/CSV and
re-run Step 1, or record in `__notes__` why they cannot be mined;
(2) rename candidates — confirm a merge in `__aliases__`
(`{"<canonical>": ["<variant>"]}`) **only** with material evidence
(a record using both names, a review noting the rename); otherwise
leave them unmerged — both readings already stand in the report;
(3) gap candidates — complete `__gap_evidence__` per `gap_key`
(search_sources, query, search_date, near_misses with why each
does not fill the gap, claim_boundary) to upgrade a candidate to a
supported gap; incomplete evidence leaves it a candidate;
(4) verify mined years against `year_basis` and mined terms
(`term_source=mined_title_text`) against their records; log
protocol deviations and judgment notes in `__notes__`. Never edit
output JSON or work records by hand.

**Step 3 — build applies adjudications and re-checks.**

```bash
python3 /skills/weekly-skill/trend_pipeline.py build --case /input/case.json --task /input/task.md --input-dir /input --work-dir /app/work --out-dir /app/output
python3 /skills/weekly-skill/trend_pipeline.py verify --case /input/case.json --out-dir /app/output
```

Build re-mines from `/input` (so Step-1 repairs are picked up),
applies `__aliases__` merges and `__gap_evidence__` upgrades with
change records, recomputes everything, and prints `MISSING:` and
`SELF_CHECK:` again. Re-running Step 1 preserves an existing
`review_flat.json` — adjudications are never wiped by a re-mine.
Deliver when `SELF_CHECK: PASS` and verify
prints `VERIFY: PASS`. Verify independently recomputes every
statistic (Mann-Kendall, Theil-Sen, bursts, rate ratios, diffusion,
states, frontier verdicts) from the delivered counts and cross-
checks conservation, record ids and evidence drift, so a tampered
or drifted result fails. Status is `completed` only then and with no
unfilled contract field; otherwise `partial` with the limits named
in uncertainties — never paper over it. At most 2 extra
edit/build rounds.

That is the whole path. Everything below is reference.

## Runtime contract

- Inputs: `/input/case.json` and `task.md`, plus the case materials
  (research question, literature records/exports, source papers,
  protocols, constraints). Read the actual files; never infer
  record content from labels or filenames.
- Outputs under `/app/output/`: `result.json` (`case_id` + every
  `output_contract` field verbatim; unfillable fields are present
  as null, listed in `unfilled_contract_fields`, and force status
  `partial`), `trend_report.md`, `evidence_matrix.json`,
  `lifecycle_tables.json`. Canonical English keys are also present
  whatever language the contract uses.
- The engine is three Python-3 standard-library modules:
  `mine_records.py` (ingest, year anchoring, encoding repair,
  token-boundary matching, dedupe/conservation),
  `lifecycle_stats.py` (Mann-Kendall/Theil-Sen, burst scan,
  diffusion fit, state machine, frontier rule),
  `roles_gaps.py` (role representatives, rename/succession,
  question lineage, gap candidates), driven by
  `trend_pipeline.py` (contract filling, CLI, verify). Run them;
  do not hand-simulate the arithmetic.
- Never fabricate records, years, terms or citation counts. A
  missing year is reported missing with its basis; it is never
  inferred from a cited work.
- Budget: 64 requests / 900 s. The mechanical pass is two script
  runs; spend the rest on Step 2.

## Method (exact definitions)

- **Yearly volume**: counts and shares per year, YoY growth, and a
  Mann-Kendall test on the count series.
- **Nonparametric trend** per term on yearly **shares**:
  Mann-Kendall tau with tie-corrected normal-approximation p;
  Theil-Sen slope (median pairwise slope). Robust to one-year
  spikes; corpus growth alone cannot create a share trend.
- **Burst intervals** (Kleinberg-style): every contiguous interval
  of >=2 years is scored by binomial log-likelihood ratio against
  the term's corpus-wide rate; intervals beating penalty 4.0 with
  interval rate above the global rate are burst intervals (dated
  intervals, not window differences). `burst_active_recent` means
  an interval overlaps the recent window.
- **Rate ratio**: recent-window rate / prior-window rate (windows
  of `recent_years`=3) with log-method 95% CI; undefined when the
  prior window has no presence — stated, not faked.
- **Diffusion phase**: logistic curve grid-fit to cumulative
  counts (K = observed total, corpus-bounded); phase from the
  fitted inflection's position in the span: >=0.85 innovator,
  >=0.65 early_adopter, >=0.50 early_majority, >=0.35
  late_majority, else saturation. Doubling time = ln2/r.
- **Lifecycle states** (exactly one per term, each a conclusion):
  `INSUFFICIENT_SUPPORT` (support < 4); `INDETERMINATE_NO_BASELINE`
  (baseline window < 10 records — presence reported, direction not
  asserted); `EXTINCT_CANDIDATE` (absent recently, last seen >=3y
  before corpus end); `NASCENT` (expanding criteria + late birth
  + innovator/early diffusion); `EXPANDING` (MK tau>0, p<0.10,
  Theil-Sen>0, and active burst or ratio CI above 1 or smooth
  strong growth tau>=0.6/p<0.01/ratio>1.1); `CONTRACTING` (MK
  tau<0 p<0.10 or ratio CI below 1); else `PLATEAU`.
- **Frontier rule**: state NASCENT/EXPANDING **and** active burst
  **and** diffusion in innovator/early_adopter/early_majority
  **and** venue spread not collapsing (recent venue entropy >=
  half the overall entropy; single-venue corpora declared
  non-discriminating). Expanding without the full rule is
  `expanding_not_frontier`; every verdict lists its signals.
- **Representatives by role** per state and per period:
  originator (earliest record carrying the anchor term),
  consolidator (highest citation velocity, then coverage; with no
  citation counts velocity is declared non-discriminating and
  coverage carries the pick), bridge (co-terms spanning early and
  late vocabularies), challenger (limitation/negative-result
  record), frontier_marker (latest year; **highest velocity wins
  same-year ties**), latest_activity for contracting lines
  (prefers records carrying no expanding term; never narrated as a
  frontier marker). Each pick quotes a verbatim sentence from the
  record's own text mentioning the term (token-boundary match),
  falling back to the title with the source marked.
- **Rename vs succession**: temporal complementarity (early term
  <=1 record after the late term's first year; combined span >=60%
  of corpus span; >=2 records each side) plus substantive overlap:
  IDF-weighted distinctive-token similarity (tokens shared by most
  terms — generic head nouns like "electrolyte" — carry near-zero
  weight) >=0.35, or co-term Jaccard >=0.30 with similarity >=0.20;
  and strength: a bridge record using both names, or Jaccard>=0.30
  with similarity>=0.35. Complementary pairs failing substantive
  overlap with shared authors/venues are **successions** (same
  community, new topic), never renames. Candidates stay unmerged
  until Step-2 material confirmation.
- **Gap candidates** (never claims from script output alone):
  repeatedly-raised open questions (limitation/future-work
  sentences clustered on >=2 shared content tokens, cue/function
  words stripped so boilerplate cannot fake repetition),
  unexplored intersections (zero co-occurrence with independence
  expectation >=2.0; weaker absences counted as expected-absent),
  and extinct-candidate directions. Upgrade requires complete
  exclusion evidence via `review_flat.json`.
- **Term matching is token-boundary aware** everywhere (quotes,
  co-occurrence, mining): "ion" never matches inside "function",
  "cell" never inside "cellular"; multi-word terms match as token
  sequences; CJK terms match on bigrams.
- **Conservation**: every mined record is dispositioned exactly
  once; the evidence matrix proves used + duplicate_merged +
  rejected_with_reason = mined_total. Verify recomputes all
  statistics, states and frontier verdicts from the delivered
  counts and fails on any mismatch, tampering or drift.

## Failure handling

- **Empty/near-empty corpus**: `--auto` writes an honest partial
  set naming per-file repair actions; report the inventory and why
  no trend judgment is possible. Never fill with outside knowledge
  presented as corpus findings.
- **Unmined files**: every file yielding no records is named in
  the mining inventory with a repair action. PDF extraction covers
  FlateDecode and uncompressed streams with Tj/TJ operators
  (literal and hex operands, UTF-16BE hex decoded); scanned PDFs,
  object streams and non-Flate filters still yield no text — the
  repair action names the manual route. Cue-anchored years record
  their basis for the Step-2 verification pass.
- **Missing/bad years**: rejected with reason, counted in
  conservation; statistics use the dated subset and state the
  exclusion count. Clustered exclusions bias trends — say how.
- **Encoding corruption**: mojibake score per record; repair kept
  only when it improves the score; unrepaired corruption is
  flagged `corrupted_unrepaired` and the record still receives a
  disposition — corrupted text is never silently dropped.
- **No baseline window**: all states become
  `INDETERMINATE_NO_BASELINE` and frontier verdicts
  `indeterminate_no_baseline`. Do not narrate emergence from
  recent presence alone.
- **Coverage breaks / recent-edge lag**: venue/source composition
  is in the corpus summary; share-based states are preferred when
  coverage shifts; last-1–2-year contractions are provisional
  unless the protocol excludes indexing lag (stated in
  uncertainties).
- **Misdirected input directory**: if a run finds no usable input
  records while `/app/output/result.json` already holds a good
  result for the same case, the run prints `GUARD:` and refuses to
  overwrite it (exit 0, existing bytes unchanged). Fix
  `--input-dir` and re-run; a genuinely empty first run still
  writes an honest partial set.
- **Pipeline failure**: build/auto write a field-complete partial
  set and exit 0 with the reason; exit 2 means the output
  directory is unwritable — fix permissions/path. Once
  `result.json` is written the exit code stays 0; secondary
  product failures are printed as warnings.

## Configuration

Thresholds are fixed conventions echoed as `config_used` in every
output (`recent_years=3`, `min_term_support=4`,
`min_baseline_records=10`, `burst_penalty=4.0`, `mk_alpha=0.10`).
They are not agent-editable at runtime; re-cut judgments from the
reported numbers (tau, p, intervals, CIs) instead of retuning.

## Worked example (synthetic, mechanics only)

Verbatim commands against the bundled sample (run from the package
root; in production use the main-path commands):

```bash
mkdir -p /tmp/lc-in /tmp/lc-work /tmp/lc-out
cp sample/case.json sample/records.json sample/protocol.md /tmp/lc-in/
printf 'Judge electrolyte topic trends.\n' > /tmp/lc-in/task.md
python3 trend_pipeline.py --auto --case /tmp/lc-in/case.json --task /tmp/lc-in/task.md --input-dir /tmp/lc-in --work-dir /tmp/lc-work --out-dir /tmp/lc-out
python3 trend_pipeline.py verify --case /tmp/lc-in/case.json --out-dir /tmp/lc-out
```

Real output on the synthetic solid-state-battery corpus (223
records, 2016–2025): `MISSING: ["journal_submission_id"]`,
`SELF_CHECK: PASS`, status partial (that field is deliberately
unfillable), frontier = halide electrolyte only. Lifecycle:
halide electrolyte NASCENT (MK tau 0.7333, p 0.0021, burst
2023–2025 LLR 6.752, diffusion early_adopter); dendrite
suppression EXPANDING by smooth strong growth (tau 0.9556) but
expanding_not_frontier (no burst interval); garnet electrolyte
CONTRACTING (tau -1.0); polymer electrolyte CONTRACTING on share
with flat absolute counts (the absolute/share divergence case);
nasicon electrolyte EXTINCT_CANDIDATE with a confirmed-shape
rename candidate to nasicon solid electrolyte (IDF similarity
0.512, bridge records S221/S222), while nasicon -> halide reads as
succession, not rename. The moisture-stability limitation sentence
clusters as a repeatedly-raised open question (15 records) and
heads the gap candidates. Full verification in `self-test.md`
(62/62 assertions). The sample is synthetic and evidences
mechanics only, never facts about a real field.
