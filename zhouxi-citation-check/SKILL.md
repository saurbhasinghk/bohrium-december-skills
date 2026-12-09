---
name: claim-source-entailment-ledger
description: Verify citations and factual claims in a scientific manuscript with a claim-source entailment ledger — bibliographic forensics (broken DOI, year impersonation, encoding damage, misattributed authorship), claim atomization with polarity and modality rungs, and token-boundary span alignment that grades every claim entails / partially_entails / contradicts / misattributed / not_in_cited_source / source_not_provided with a recomputable evidence span. Use when a manuscript's references and facts must be audited claim-by-claim against the sources actually provided.
---

# Claim–Source Entailment Ledger — 引用与事实核验

## Do this first — one command runs the whole pipeline

```
python3 /skills/weekly-skill/claim_source_ledger.py auto --input-dir /input --out-dir /app/output --work-dir /app/work
```

`auto` discovers the manuscript and sources under `/input`,
runs bibliographic forensics, atomizes every cited claim,
aligns each claim to evidence spans in the cited sources,
grades every claim, and writes a complete, contract-filled
artifact set to `/app/output` (every claim already has a
verdict; `result.json` carries `case_id` and every
`output_contract` field). A deliverable exists from this
moment — improve it, never start over.

Step 2 — review one flat file. Read
`/app/work/review_checklist.md`; where you disagree with a
script verdict, edit only that row of
`/app/work/agent_notes.tsv` (`claim_id`, `agent_verdict`,
`evidence_span`, `source_anchor`, `note`). Verbatim spans
only; never invent a reference, DOI, page or quotation.

Step 3 — build and verify:

```
python3 /skills/weekly-skill/claim_source_ledger.py build --case /input/case.json --out-dir /app/output --work-dir /app/work
python3 /skills/weekly-skill/claim_source_ledger.py verify --out-dir /app/output --case /input/case.json
```

Finish when `verify` prints PASS. `MISSING: <fields>` names
contract fields with no honest source — they stay `null` and
force `status=partial`; that is a correct finish, not a gap
to fill by invention. Budget: 64 model requests / 900 s;
spend them on the checklist, abstract/results/conclusions
first.

## Method — three layers (what the script really does)

1. **Bibliographic forensics (书目取证).** Each bibliography
   entry is fingerprinted (authors, year, title tokens, DOI)
   and checked for: DOI syntax and split/truncated suffixes;
   in-text years that appear inside the source only as a
   data-collection or cited-within year while the source was
   published in another year (**year impersonation**);
   mojibake/encoding damage (matching uses repaired text,
   damage is reported); dangling markers; uncited entries;
   duplicate title fingerprints, including same-title /
   disjoint-author pairs (**misattributed authorship**).
2. **Claim atomization (主张原子化).** Every sentence with a
   citation marker, a number+direction pair, or significance
   wording becomes a claim row anchored `MS §<section> ¶<p>
   S<s>`, decomposed into numeric / direction / quotation /
   significance atoms, each with polarity (negated or not,
   direction up/down) and a modality rung
   (may 1 < associated 2 < causes 3 < proves 4). Citation
   markers are stripped before numeric extraction, so `[1]`
   is never read as the number 1.
3. **Span entailment grading (引文跨度核验).** Each claim is
   aligned to the best evidence span in its cited source by
   **token-boundary** matching — substring containment scores
   zero, so `insignificant` can never support `significant`
   and `improve` never triggers `prove`. Negation scope,
   direction, numbers (recomputed against the span),
   quotation-span coverage, modality excess and population
   scope are compared atom-by-atom. A cross-source search
   detects **misattribution**: the claim's span lives in a
   different source than the one cited. Verdicts:
   `entails` (grade A/B), `partially_entails` (C; excess
   named in `basis`), `contradicts` (D; polarity, direction,
   significance, numeric or quotation conflict),
   `misattributed` (D), `not_in_cited_source` (D;
   `searched_scope` recorded), `source_not_provided` (D;
   `missing_material` named). There is no pending bucket:
   every claim leaves with a verdict, a basis and, unless it
   entails, a correction.

Severity follows consequence: `critical` (contradicted or
unresolvable load-bearing claim in abstract/results/
conclusions), `major` (contradiction, misattribution,
modality/scope excess, dangling or year-impersonating
citation), `minor` (partial excess, uncited entry, encoding
damage), `none` (entails).

## Runtime contract

- Inputs: `/input/case.json`, `/input/task.md`, materials
  under `/input/` (manuscript + sources as PDF/text/tables).
  Read the actual files `auto` names; never infer source
  content from labels. PDF text via `pdftotext` with a zlib
  stream fallback.
- Deliver under `/app/output/` (script-written):
  `result.json` (`case_id`, honest `status`, **every**
  `output_contract` field — filled by exact name, alias, or
  token-overlap, else `null` + listed in
  `unfilled_contract_fields` and printed as `MISSING`),
  `ledger.json`, `verification_report.md`, `findings.md`,
  `corrections.md`.
- Coverage resolves all six classes every run:
  `citation_support`, `factual_verification`,
  `method_design` (modality ladder), `statistical_reporting`
  (significance polarity + numeric recomputation),
  `argument_chain` (direction/scope excess),
  `academic_norms` (forensics + ethics/funding/conflict/
  data-availability statement scan; absence recorded, never
  assumed).
- Build gates: `entails` needs an evidence span;
  `not_in_cited_source` needs `searched_scope`;
  `source_not_provided` needs `missing_material`; a
  correction citing any DOI fails the build (corrections
  soften, restrict, re-point to a provided source, or
  delete — they never invent citations).

## Your review step — where judgment is needed

The script is evidence search, not semantic proof. On the
checklist: (a) `entails` grade B — does the span support
*this sentence*, or only the same topic? Related is not
entailed; downgrade in `agent_notes.tsv`. (b)
`not_in_cited_source` — lexical search can miss a
paraphrase; search the cited source yourself and, if you
find the deciding passage, override with its verbatim span.
(c) `partially_entails` — confirm the named excess is real.
(d) Source reliability — a strong causal claim resting only
on an abstract-only or preprint source is graded by
consequence; version/retraction facts count only when the
provided materials evidence them. Overrides are recorded in
`change_records` with `verdict_basis: agent_override`.

## Failure handling

- **Unparseable/scanned PDF, missing source, abstract-only
  source** — affected claims come out
  `source_not_provided` / `not_in_cited_source` with the
  reason named; the run still writes the full artifact set
  with `status=partial`. Never reconstruct text from a
  title or judge from a bibliography entry.
- **Ambiguous/duplicate references** — recorded as forensic
  findings; judge under the plausible reading and say so in
  the override note.
- **Budget exhaustion** — the `auto` artifacts are already
  a complete honest deliverable; run `build` once and stop.

## Worked example (bundled fictional sample)

```
python3 /skills/weekly-skill/claim_source_ledger.py auto --input-dir sample/input --out-dir sample/out --work-dir sample/work
python3 /skills/weekly-skill/claim_source_ledger.py build --case sample/input/case.json --out-dir sample/out --work-dir sample/work
python3 /skills/weekly-skill/claim_source_ledger.py verify --out-dir sample/out --case sample/input/case.json
python3 sample/selftest.py
```

Expected (13 claims, green-roof manuscript): entails 5 /
contradicts 4 / partially_entails 2 / misattributed 1 /
source_not_provided 1; 7 forensic findings (split DOI,
encoding damage, dangling [9], year impersonation
Park 2019→2022, duplicate [1]/[3], title-author mismatch
[1]/[4] and [3]/[4]); verify PASS, status `partial` only
because the sample contract contains a deliberately
unfillable field. The sample is fictional, not a formal
case answer. See `self-test.md`.

## Hard rules

- No verdict without an evidence span + anchor, or an
  explicit `source_not_provided` naming the missing
  material. "Citation exists" never counts as "citation
  supports".
- Verification is limited to provided sources; never judge
  from memory of the literature.
- Never invent references, DOIs, pages, quotations, source
  status or replacement numbers.
- Distinguish error / insufficient evidence / advisory in
  every finding. This audit judges claim–evidence fit; it
  does not replace peer review, and says so in the output.

## Bundled resources

- `claim_source_ledger.py` — single-file driver (`auto`/
  `init`, `build`, `verify`). Python 3 standard library
  only; no installation.
- `sample/input/` — fictional self-test case (manuscript,
  sources, case.json, task.md); `sample/selftest.py` —
  truth-set assertions over the planted traps.
- `self-test.md` — recorded real runs, trap-by-trap
  outcomes, differentiation note, known limits.
