---
name: literature-quality-appraisal
description: Produce a reproducible, evidence-anchored quality appraisal of scientific literature — decompose quality into checkable dimensions (study design, sampling, measurement/outcomes, statistics, reporting completeness, risk of bias), anchor every judgment to a locatable evidence fragment (section/sentence/table), grade risk with explicit thresholds, and abstain where evidence is insufficient instead of inventing a judgment. Use when a paper must be appraised dimension-by-dimension with a traceable audit trail rather than a generic summary.
---

# Literature Quality Appraisal — 文献研究质量评价

## Principle

An appraisal is only as good as its evidence trail. Every judgment
must answer three questions: **which dimension, what evidence (exact
location), what grade and why**. A grade without locatable evidence
is not a judgment — it is a guess, and this skill abstains instead.

## Inputs

Case input (`/input/case.json`, `task.md`, provided materials and
artifacts, including actual PDFs and organizer-provided
Crossref/EuropePMC/publisher responses where supplied). Read the
actual files; never infer source content from labels. Work only
from provided materials: no live remote coverage claims, no
fabricated full-text/citation/status claims. Save results under
`/app/output/` with `result.json` carrying `case_id` and every
field of the case output_contract.

## Step 1 — Fix the appraisal frame

1. Identify the research question and the literature type of each
   document (RCT, cohort, case-control, cross-sectional, systematic
   review/meta-analysis, methods paper, preprint, …). The type
   determines which checkpoints apply.
2. Declare the dimension set before reading for judgments:
   - **D1 Study design** — design matches the question; comparison
     groups defined; temporality clear.
   - **D2 Sampling** — population, sampling method, sample size and
     its justification, attrition/exclusions reported.
   - **D3 Measurement & outcomes** — instruments valid/reliable;
     outcomes pre-specified; blinding where relevant.
   - **D4 Statistical analysis** — methods fit the design and data
     type; effect estimates with uncertainty (CI), not p-values
     alone; multiplicity and missing data handled; analysis
     population stated.
   - **D5 Reporting completeness** — protocol/registration,
     funding/conflicts, ethics, data/code availability, limitations
     section present and specific.
   - **D6 Risk of bias** — domains chosen per literature type
     (selection, confounding, measurement, missing data, selective
     reporting, …), each judged in the paper's concrete context.
3. For each dimension, write down in advance what evidence would
   count as adequate, inadequate, or not assessable.

## Step 2 — Evidence-anchored extraction

For every dimension judgment, record:
- `judgment`: adequate / concerns / inadequate / not_assessable;
- `evidence`: the shortest verbatim fragment that supports it,
  with locator — section, page, table/figure number, or sentence
  position; quote exactly, never paraphrase into a quote;
- `basis`: one sentence linking evidence to judgment;
- `missing`: what the paper does not report that this dimension
  needs (absence of reporting is itself recorded, not filled in).

Bias domains use a four-state scale, kept distinct:
**明确存在 (clearly present) / 可能存在 (possibly present) /
未见迹象 (no sign found) / 证据不足 (insufficient evidence)**.
"未见迹象" requires that the relevant methods text was actually
read; if it could not be read, the state is 证据不足.

## Step 3 — Grading with thresholds

- Dimension grades come only from Step 2 records.
- Overall risk grade (low / some concerns / high / not assessable):
  - **high**: any core dimension (D1, D4, or a bias domain central
    to the design) judged inadequate with evidence;
  - **some concerns**: no inadequate core dimension, but ≥1 core
    dimension at concerns, or several non-core concerns;
  - **low**: all core dimensions adequate and no bias domain above
    未见迹象；
  - **not assessable**: core dimensions cannot be judged from the
    available text (e.g. abstract-only) — state which and why.
- The grade must be reproducible from the table: list the dimension
  results that drove it. Never output a bare grade label.

## Step 4 — Retrieval/screening record (when the case asks for it)

Keep a traceable candidate set: query/scope definition, each
candidate's source and relevance basis, screening decision with
reason, ordering basis, and an omission note (what may have been
missed and why). Counts never substitute for basis. Empty results,
conflicts, missing metadata and permission problems are reported
as-is; never fabricate a reference to fill a gap.

## Step 5 — Abstention and anomaly handling

- Full text unavailable / abstract only → appraise only what the
  abstract supports; mark full-text dimensions not_assessable.
- Unparseable tables/figures → record the affected judgments as
  evidence-insufficient; do not reconstruct numbers.
- Preprint or special status → appraise the text as-is and flag
  the status; do not penalize or credit beyond the evidence.
- Conflicting statements inside the paper → record both fragments
  with locators and judge the dimension on the more specific
  (methods/results) statement, noting the conflict.
- Language or terminology ambiguity → quote the original wording
  and state the interpretation used.

## Output (per case, follow output_contract fields)

Structured result containing: input identifiers; the
dimension–judgment–evidence–grade table; overall grade with its
derivation; retrieval/screening record where required; evidence
records sufficient for a second reviewer to reproduce each
judgment; run status (completed/partial + limits); uncertainties.
Write `result.json` early with an honest partial appraisal, then
improve incrementally within budget (64 requests / 900 s).

## Hard rules

- No judgment without a locatable evidence fragment or an explicit
  not_assessable mark.
- No invented quotations, page numbers, statistics or references.
- Appraisal covers design and reporting quality only — it does not
  replace peer review, fact-checking, or clinical/policy decisions,
  and says so in the output.
- Distinguish "not reported" from "done badly": the first is a
  reporting finding, the second needs positive evidence.
