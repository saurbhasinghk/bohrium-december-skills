---
name: multi-db-federation-graph
description: Federate literature results from several databases into one auditable, screened candidate set — ingest heterogeneous payloads (Crossref/OpenAlex/Europe PMC/PubMed JSON, JSONL, CSV/TSV exports, RIS, BibTeX) with format sniffers, normalize every record onto one canonical schema with raw provenance preserved, resolve paper identity as a graph (weighted identity edges from DOI/PMID/arXiv/title-fingerprint+author, with author/year vetoes that keep distinct same-title works separate), elect each merged field by per-field source authority (registry vs index vs aggregator vs preprint) with dissenting values listed as conflicts and every field concluded, estimate what the search probably missed with Chapman/Chao capture-recapture over the source-overlap structure, and screen every work against the question facets with polarity-aware evidence (negated mentions and substring traps handled) into concluded relevant/not_relevant verdicts plus a ranking. Use when one question must be searched across several databases and the deliverable must be one non-duplicated, field-traceable, screened record set with an explicit omission statement.
---

# 多数据库联合检索 — Identity-Graph Federation

## Do this first — the whole mandatory path (2 commands + 1 flat file)

The skill is installed at `/skills/weekly-skill`. Always call the script by
that absolute path; your working directory will not contain it.

**Step 1 — one command runs the full federation and writes a complete
product set.**

```bash
python3 /skills/weekly-skill/fedsearch.py --auto --input-dir /input --work-dir /app/work --out-dir /app/output
```

This scans `/input` (`case.json`, `task.md`, and every database payload
the case supplies — JSON/JSONL/CSV/TSV/RIS/BibTeX, plus records embedded
in `case.json`), drafts `/app/work/plan.json` (facets, transcribed year
window and exclusions, per-source query cards; a **read-only draft** —
never edit it, build re-drafts it), ingests and normalizes all records,
builds the identity graph, elects merged fields, screens and ranks every
work, estimates coverage, and writes the full product set to
`/app/output/` (`result.json` with `case_id` and every `output_contract`
field, `merged_records.json`, `search_plan.json`, `execution_log.json`,
`dedup_audit.json`, `coverage.json`, `ranking.json`,
`federation_ledger.md`). It prints a `MISSING:` line naming the
adjudication-queue cluster ids and any unfilled contract fields, plus
`SELF_CHECK: PASS/FAIL`. After this step the deliverable is already
complete: every work carries a concluded verdict, every field a concluded
value with provenance, and queue entries are concluded actions awaiting
optional review — never blanks.

**Step 2 — review only the queue, by editing ONE flat file:
`/app/work/adjudicate_flat.json`. That is the only file you ever edit.**

Open `/app/work/review.md` (flagged clusters: version pairs, field
conflicts, retractions, encoding damage, low-confidence verdicts) and
check `/app/work/plan.json` against the case's stated standard. Then, in
`adjudicate_flat.json` only:

- `"C###": "keep"` (prefilled default) or `"split"` to break a cluster
  the graph wrongly merged;
- `"C###": {"verdict": "relevant"|"not_relevant"}` to flip a verdict the
  materials settle differently;
- `"C###": {"field_overrides": {"year": 2024}}` to override an elected
  field (e.g. online-first vs issue year, when the case standard says
  which year counts);
- `"__merge__": [["C001", "C002"]]` to force-merge two clusters;
- `"__plan__": {"facets": {...}, "facet_keywords_add": {...},
  "year_min": 2020, "year_max": 2026, "exclude_terms_add": [...],
  "authority_overrides": {"year": {"openalex": 12}}}` to correct the
  drafted standard.

If the materials do not settle a queue entry, leave the concluded action
standing. Never edit output JSON, never edit `plan.json`.

**Step 3 — build applies adjudications and re-checks.**

```bash
python3 /skills/weekly-skill/fedsearch.py build --input-dir /input --work-dir /app/work --out-dir /app/output
python3 /skills/weekly-skill/fedsearch.py verify /app/output/result.json
```

Build re-drafts the base plan (so `plan.json` stays a read-only draft),
applies your `__plan__` override and adjudications, re-runs the whole
federation, and records every change in `result.json` `change_records`
(replaced value + new value). `verify` re-checks counts, verdict
conclusion, and ranking/verdict consistency against `merged_records.json`.
Deliver `/app/output/result.json` plus the artifacts. If `SELF_CHECK`
fails or the pipeline errors, a partial product set is still written with
named limits — report that honest partial state, never invented records.

## How the federation works (what the script does, so you can defend it)

### Ingest: payloads as they arrive, provenance preserved

Format sniffers dispatch on extension and content: Crossref
(`message.items`), OpenAlex (`results`, authorships, inverted-index
abstracts), Europe PMC (`resultList.result`), generic JSON lists, JSONL,
CSV/TSV with English or Chinese headers, RIS, and BibTeX. Each record
keeps its source name, file reference, raw id, and payload shape. Records
embedded in `case.json` are found by walking for record-like objects.
Unparseable files and files with no records appear in the ingest log —
they are never silently skipped.

### Normalization: one schema, semantics kept distinct

Canonical fields: `title, authors[{surname, initials}], journal, year,
doi, pmid, arxiv_id, abstract, type, volume, pages, retracted,
encoding_damage`. DOI resolver prefixes and case are normalized
(`https://doi.org/10.1000/PSC.2024.001` ≡ `10.1000/psc.2024.001`);
arXiv DOIs (`10.48550/arXiv.…`) yield the arXiv id. Titles get a
Unicode-folded key plus word-3-gram shingles for fingerprinting; the
display title keeps its original form. UTF-8 mojibake (e.g. `Ã©tude`)
is detected, repair is attempted, and damaged members are flagged —
their works screen at low confidence rather than pretending clean
evidence. A field absent from a record is listed in its
`missing_fields`; absence of a retraction flag is reported as
"no_retraction_flag_reported", never as "verified clean".

### Identity graph: edges with weights, vetoes with reasons

Records are nodes. A pair earns an identity edge from, in evidence
strength: identical DOI (1.0), identical PMID (0.98), identical arXiv id
(0.97), or title-fingerprint match (exact folded title or shingle
Jaccard ≥ 0.9) **plus** same first author (0.9). Two vetoes block edges
that would destroy real records: identical/near-identical titles with
**different first authors** stay separate (same-title distinct works
exist), and title+author matches with a year gap > 3 stay separate.
Clusters are connected components of the accepted edges. Every edge and
every veto is written to `dedup_audit.json` with its reason — the audit
trail is the arbitration queue, and your adjudications in the flat file
are how arbitration concludes.

A cluster holding ≥2 distinct DOIs is a **version pair** (preprint +
published, or online-first + issue): it stays one work, all versions are
listed, and field election (below) picks the version of record.

### Field election: authority-weighted, dissent listed, nothing undecided

Each candidate value is scored by its source's **per-field authority**:
a registry (Crossref/publisher) outranks an index (PubMed/Scopus/WoS),
which outranks an aggregator (OpenAlex/Semantic Scholar), which outranks
a preprint server — for DOI, year, journal, volume, pages. PMID authority
inverts toward indexes; arXiv id toward preprint servers. Completeness
adds a small bonus (longer author lists, longer abstracts). The winner
is the concluded value; every dissenting value stays in `conflicts` with
its source and score, and exact ties are recorded as
`elected_tie_broken_by_record_order`. This is deliberately **not**
"longest value wins": a preprint's longer title never outvotes the
published record, and a 2023 preprint year never beats the 2024 year of
record — while the spread remains visible for the case standard to
adjudicate via `field_overrides`. A retraction flag from any member
propagates to the whole work: retracted works stay in the record,
flagged, and screen as not_relevant with the reason stated.

### Query cards: capability-checked pushdown vs post-filter

For each source, the plan emits a query card: the query string in that
source's syntax family, which facets are **pushed** to the source, which
are enforced **post-retrieval** by the screening layer, and every
degradation (no phrase search → facet enforced post-retrieval; no
truncation → variants enumerated or caught post-retrieval; no controlled
vocabulary → thesaurus terms degrade to free text; date limit not
pushable → year window enforced post-retrieval). Execution honesty: when
the case supplies a source's responses, they are the execution evidence
and no live coverage beyond them is claimed; when it supplies none, the
execution log says `execution_pending_no_responses_supplied` and hit
counts are never fabricated. A source that errors or is absent gets a
log row saying so — gaps are results, silence is a defect.

### Coverage: what did we probably miss, as a number

Beyond per-source unique contributions and pairwise overlaps, the
overlap structure feeds two estimators: **Chapman capture-recapture**
per source pair, and a **Chao lower bound** over capture frequencies.
`coverage.json` reports observed distinct works, the estimates, the
estimated missed count, and the assumptions (approximate independence
of source captures — bibliographic sources share indexing feeds, so
treat estimates as lower-bound guidance). Zero-overlap pairs report
"estimator undefined" rather than a fake number. Systematic field gaps
(fields present in <50% of a source's records) predict which merged
fields needed another source. All of this feeds the `omissions`
statement in `result.json`.

### Screening: concluded verdicts with polarity-aware evidence

Every merged work is screened against the plan facets over title +
abstract. Matching is word-boundary based with plural tolerance for
multiword/long terms only, so `stability` does not fire inside
`instability`, `lead` does not fire on the verb `leads`, and `solar
cell` does match `solar cells`. Negation is polarity-aware: `without
perovskite`, `perovskite was not used`, and hyphen-negated compounds
(`lead-free` negates `lead`) mark evidence as negated, and a facet
present only in negated form concludes `not_relevant` with that reason.
Exclusion terms, the year window, and retraction each conclude
`not_relevant` with their reason; otherwise all facets positively
evidenced concludes `relevant`. There is no pending bucket: borderline
works carry a concluded verdict plus a confidence (high/medium/low;
encoding damage forces low) and enter the adjudication queue. Relevant
works are ranked by facet coverage, then source corroboration, then
recency, with the basis stated per rank. Screening is layered on the
federation record — not_relevant works remain in `merged_records.json`
with their provenance; deleting them would falsify the search record.

## Outputs

`/app/output/result.json` carries `case_id`, every `output_contract`
field (Chinese contract names are mapped through an alias table; a field
with no honest mapping is `null` and listed in
`unfilled_contract_fields` with its reason — never fabricated), plus
`status`/`status_limits`, `candidate_records` (each with verdict,
confidence, reasons, rank, per-field provenance, conflicts), `ranking`,
`coverage`, `omissions`, `flow_counts`, `change_records`, and `method`.
Companion artifacts: `merged_records.json` (full elections + screening),
`search_plan.json`, `execution_log.json`, `dedup_audit.json`,
`coverage.json`, `ranking.json`, and `federation_ledger.md` (human-
readable: question, facets, query cards, execution log, per-work
verdicts and conflicts, coverage, omissions, dedup summary, re-run
command). Another researcher with the same inputs must be able to re-run
from the ledger alone.

## Failure degradation

| Failure | Handling |
|---|---|
| Source responses absent / source unavailable | Execution-log row `execution_pending_no_responses_supplied`; plan + query cards delivered; status `partial` when no records at all; coverage stated unknown, not zero |
| Unparseable payload / schema drift | Ingest log names the file and error; mappable fields mapped, the rest listed; affected works flagged, not guessed |
| Identifier conflicts (two DOIs, DOI vs PMID mismatch) | Version-pair cluster with all identifiers retained; election picks version of record; dissent listed |
| Encoding damage (mojibake) | Repair attempted, member flagged, work screens at low confidence and enters the queue |
| Retracted / corrected records | Flag propagates to the work; kept in every output, marked, screened not_relevant with reason |
| Zero records from a source | Reported as zero with the exact query — a zero is evidence about the strategy |
| Pipeline exception | Partial product set written (`status: partial`, named limits, contract fields present as null where unfillable); exit code 1 |

## Configuration

All knobs live in the drafted plan (`/app/work/plan.json`, corrected via
`__plan__` in the flat file): facets and their terms, year window,
exclusion terms, per-field authority overrides. Matching thresholds
(shingle Jaccard 0.9, year-gap veto 3) and the authority table live in
`fedgraph.py`/`elect.py`. `sample/` is a worked example: 14 records in
four payload shapes (Crossref, OpenAlex, arXiv JSONL, WoS RIS) over
perovskite solar-cell stability, federating to 11 works with planted
traps (see `self-test.md`). Same inputs → byte-identical outputs.

## Hard rules

- No fabricated records, hit counts, identifiers, or coverage.
  Execution pending is stated, never papered over.
- No silent gap: every unexecuted source, unmapped field, vetoed pair,
  and field conflict appears in the outputs.
- Every merged field traces to a member record; every identity decision
  carries its reason; every work carries a concluded verdict.
- The federation record is never edited by screening: verdicts layer on
  top, records are not deleted.
- Deterministic: same inputs produce byte-identical `result.json`.
