---
name: formula-probe-verification
description: Verify formulas in scientific documents by trying to falsify them mechanically — parse LaTeX/plain-text formulas straight from the material into ASTs, ground every symbol in the document's own definitions (notation conflicts reported, never merged), check dimensional homogeneity with fractional exponents, audit derivation steps by canonical rational-function identity plus seeded randomized probing that returns concrete counterexamples, recompute claimed numeric values, and probe stated limits/boundaries with geometric sequences. Use when a task asks to transcribe, explain, or check formulas, derivations, or claimed numbers in a paper or document — and report honestly (cannot_verify / insufficient_evidence) when the material lacks a formula representation, a definition, or a unit.
---

# 公式解析与数学推理 — Formula Probe Verification

## Do this first — the whole mandatory path (2 commands + 1 flat file)

The skill is installed at `/skills/weekly-skill`. Always call the
script by that absolute path; your working directory will not contain it.

**Step 1 — one command runs everything and writes a complete product set.**

```bash
python3 /skills/weekly-skill/formula_probe.py --auto --input-dir /input --work-dir /app/work --out-dir /app/output
```

This scans `/input` (`case.json`, `task.md`, and the case materials),
extracts every formula as written (LaTeX display/inline, plain
equations, MathML linearised), parses each to an AST, grounds every
symbol in the document's own definition/unit/range mentions, runs the
dimensional check, recomputes every claimed numeric value it can
scope, audits equation-chain steps, and writes the full product set
to `/app/output/` (`result.json` with `case_id` and every
`output_contract` field, `formulas.json`, `symbol_table.json`,
`verification.json`, `derivation_audit.json`, `report.md`). It
prints a `MISSING:` line (undefined symbols, unknown/conflicting
units, `cannot_verify` formulas, unfilled contract fields) plus
`SELF_CHECK: PASS/FAIL`. After this step the deliverable is already
complete: every formula carries a concluded verdict
(`verified` / `claim_falsified` / `dimension_mismatch` /
`cannot_verify` with the reason named) — there is no undecided bucket.

**Step 2 — adjudicate only what the script flagged, by editing ONE
flat file: `/app/work/adjudicate_flat.json`. That is the only file
you ever edit.**

Read `/app/work/review.md` (the MISSING queue) and the relevant
material passages. The flat file is prefilled with the drafted
symbol table and auto-extracted derivation steps. You may:

- `symbols`: fill `definition` / `unit` / `range` / `source_class`
  (`document` only when the material states it — quote the locator;
  `inferred` with its basis; `external` for standard knowledge,
  labelled as such). Never invent a document definition: a symbol
  the material leaves undefined stays undefined, and that is a
  finding, not a gap to paper over.
- `tests`: add numeric recomputations the extractor could not scope:
  `{"formula": "F1", "values": {...}, "claimed": <number>, "label": "..."}`.
  Include boundary values the document claims (zero, a stated limit);
  a singularity (e.g. division by zero at T=0) is reported as
  `cannot_evaluate`, which is itself a finding.
- `derivations`: add derivation steps to audit:
  `{"id": "D1", "from": "<LaTeX or plain>", "to": "<...>", "operation": "..."}`.
  Steps whose two sides share a symbol set are checked by canonical
  identity and randomized probing; steps that assert a physical
  relation (different symbol sets) are labelled `assertion_link` and
  covered by the dimension/numeric checks instead — do not force an
  identity reading onto them.
- `limits`: add boundary probes:
  `{"formula": "F1", "variable": "T", "approach": "zero_plus"|"infinity"|"point", "claim": "...", "base_values": {...}}`.
- `verdicts`: override a formula verdict only when material evidence
  the script cannot see settles it; the script verdict is preserved
  in `verdict_override` as an audit trail.

**Step 3 — build applies the flat file and re-checks.**

```bash
python3 /skills/weekly-skill/formula_probe.py build --input-dir /input --work-dir /app/work --out-dir /app/output
python3 /skills/weekly-skill/formula_probe.py verify /app/output/result.json
```

Build re-runs the whole pipeline with your flat file applied, prints
`MISSING:` again, and self-checks. Deliver when `SELF_CHECK: PASS`
and verify prints `VERIFY: PASS`. Status is `completed` only when
every contract field is filled and every formula reached a verdict
other than `cannot_verify`; otherwise `partial` with the limits
named — never paper over it. At most 2 extra adjudicate/build rounds.

That is the whole path. Everything below is reference.

## Runtime contract

- Inputs: `/input/case.json` and `task.md`, plus the case materials
  they reference (documents, PDFs' text layers, publisher XML,
  MathML). Read the actual files; never assume content from labels.
- Outputs under `/app/output/`: `result.json` (`case_id` + every
  `output_contract` field verbatim; unfillable fields are present as
  null, listed in `unfilled_contract_fields`, and force status
  `partial`), plus the artifact files named in Step 1. Canonical
  English keys are also present in `result.json` whatever language
  the contract uses.
- The engine is three Python-3 standard-library modules:
  `latex_parse.py` (LaTeX/plain recursive-descent parser, AST→LaTeX
  rendering, numeric evaluator, canonical rational-function
  normalizer), `probe.py` (fractional-exponent dimensional algebra,
  seeded randomized probing with counterexamples, limit probing),
  `formula_probe.py` (extraction, symbol grounding, verdicts,
  contract filling, CLI). Run them; do not hand-simulate the
  arithmetic.
- Never fabricate a formula, definition, unit, derivation, or
  numeric value. If the material contains no formula representation,
  do not reconstruct one from prose or back-derive one from
  aggregates: verify what is explicitly stated and report `partial`
  / `insufficient_evidence` for anything requiring the missing
  object, naming exactly what is missing.
- Budget: 64 requests / 900 s. The mechanical pass is two script
  runs; spend the rest on Step 2.

## How a verdict is concluded

1. **Extraction & parsing （认得准）.** Formulas are taken from the
   material as written: `$$...$$`, `\[...\]`, `\(...\)`, `$...$`
   (spans masked in priority order so inline matching can never
   swallow prose between display spans), MathML linearised, and
   plain equation lines (accepted only if they parse as plain infix
   and contain no prose words — an assignment sentence is not a
   formula). The parser preserves subscripts (`E_a`, `x_i` — never
   flattened), superscripts, fractions, summation bounds, Greek
   letters, accents (`\bar{x}` → `x_bar`), the fused-symbol
   convention (`\Delta T` → `ΔT`), implicit multiplication, and
   equation chains (`A = B = C`). Each AST is re-rendered to LaTeX
   as a transcription cross-check. Ambiguities are flagged, not
   silently resolved: a plain-text `v2` is reported as possibly a
   flattened subscript (`v_2`) or power (`v^2`). Encoding-damaged
   formula text (UTF-8 mojibake such as `Î³`) is concluded
   `cannot_verify` with the damage as evidence — no check is run on
   a guessed reading.
2. **Symbol grounding （讲得清）.** Every symbol in every AST gets one
   table row: occurrence count, formulas, definition, unit, range —
   each with a locator (`file:line`) when the document states it.
   Matching is word-boundary and substring-safe (`A` never matches
   inside `A_s`; `c` never inside `c_p`), and definitions that wrap
   lines are found. Source classes: `document` (stated, locator
   given), `inferred`, `external`, `undefined` (listed as undefined
   — an explicit "undefined in the document" is a result, a silent
   guess is a defect). **Notation conflicts are first-class**: if
   one glyph carries two definitions or two units across sections,
   both are kept, the conflict is stated in the symbol's conclusion,
   and each formula's checks resolve the unit section-locally
   (mentions between neighbouring formulas win; a globally unique
   unit is the fallback; a conflict resolves to unknown rather than
   a silent pick).
3. **Dimensional homogeneity.** Dimensions are exact `Fraction`
   vectors over the SI bases (M, L, T, I, Θ, N, J), so
   `sqrt(k_s/m)` with `k_s` in kg/s yields T^-1/2 and is caught
   against ω in 1/s. Checked: all sides of an equation/chain share
   one dimension; added terms share one dimension; exponents and
   exp/log/trig arguments are dimensionless. Unknown units
   propagate as unknown — never guessed.
4. **Derivation audit （推得顺）.** Each step is classified before it
   is judged: `definition_link` (a bare symbol linked to its
   defining expression), `assertion_link` (different symbol sets —
   a physical assertion, covered by dimension/numeric checks), or
   an algebraic step (same symbol set). Algebraic steps are checked
   two independent ways: **canonical identity** — both sides are
   reduced to rational-function normal form over exact rational
   coefficients, so `(x+1)^2 ≡ x^2+2x+1` is proven and a dropped
   factor ½ is exposed structurally; and **randomized probing** —
   200 seeded assignments (respecting stated ranges) evaluate both
   sides, and any mismatch returns a concrete counterexample
   assignment. Verdicts: `holds` (canonical identity),
   `holds_under_probing` (no counterexample in N probes — supporting
   evidence, explicitly not a proof), `does_not_follow`
   (counterexample exhibited), `cannot_check` (reason named).
5. **Numeric recomputation （算得回）.** Claimed values are scoped to
   their formula's section: assignments stated after the formula and
   no later than the claim form the environment, so a same-named
   symbol in another section cannot leak in. Each claim is
   recomputed and reported with computed value, claimed value,
   relative difference, and tolerance. A mismatch is reported as a
   mismatch — the formula is never silently "fixed" to make the
   numbers agree; candidate causes may be listed as hypotheses,
   marked as such.
6. **Limit/boundary probing.** Geometric sequences approach 0+, ∞,
   or a stated point from either side; the trend is classified
   (`tends_to_zero`, `grows_unbounded`, `approaches <value>`,
   `fails_everywhere`) with the sampled sequence recorded, so a
   document's boundary claim is checked against behaviour —
   including singularities where evaluation itself breaks.
7. **Verdict ladder (first match wins; every formula exits
   concluded).** Encoding damage or parse failure →
   `cannot_verify`. Any hard dimensional problem →
   `dimension_mismatch`. Any recomputed claim mismatch →
   `claim_falsified`. Dimension check ran clean and/or claims
   recompute → `verified` (the reason states the verification
   scope, e.g. "dimensional only — no claimed value to recompute").
   Otherwise → `cannot_verify` with the blocking reasons named
   (unknown dimension, no claimed value) and the flat-file remedy
   stated. `cannot_verify` is a concluded verdict, not a pending
   bucket.

## Failure handling

- **No formula representation in the material** (aggregate metrics
  only, image-only formulas without a text/MathML layer): the
  pipeline reports `partial` with `insufficient_evidence` for
  derivation/recomputation requests and names the missing
  representation. It never back-derives a formula from aggregates
  and never fills unknowns with 0.
- **Illegible / encoding-damaged formula**: concluded
  `cannot_verify`, damaged text quoted as evidence; dependent
  conclusions are scoped accordingly. A human would need the
  publisher XML or a clean text layer to resolve it.
- **Symbol defined nowhere**: `undefined` row; dimensional and
  numeric checks depending on it report unknown/cannot-evaluate,
  and the formula's verdict is scoped to what remains checkable.
- **Unit missing or conflicting**: dimension unknown for that
  symbol (section-local resolution first); the conflict is stated
  in the symbol table and the MISSING list.
- **Numeric evaluation fails** (division by zero, sqrt of negative,
  missing value): reported with the node path — a formula that
  cannot be evaluated at the document's own values is itself a
  finding.
- **Canonical form unsupported/too large**: the step falls back to
  probing only, and the verdict says so (`holds_under_probing` is
  never upgraded to `holds`).
- **Pipeline error**: a partial product set is still written
  (`result.json` with the failure recorded, contract fields present
  as null where unfilled, `SELF_CHECK: FAIL`) — the run degrades to
  an honest partial instead of crashing without output.

## Configuration & limits

- Stdlib-only Python 3; no installation, no network. Probing seed
  is fixed (20261209) so reruns are byte-identical (`verify` prints
  a result digest).
- Numeric tolerance: relative, default `1e-6` for claimed values,
  `1e-9` for identity probing; stated in every report.
- The parser covers a LaTeX subset (fractions, roots, powers,
  subscripts, Greek, accents, sums/products, common functions,
  chains) and plain infix. Matrices, cases/piecewise, and exotic
  constructs raise a parse error and conclude `cannot_verify` with
  the unsupported construct named — transcribe those by hand into
  `derivations`/`tests` in the flat file if the material supports
  it, or leave the honest verdict standing.
- Randomized probing can falsify; it cannot prove. Only canonical
  identity proves an algebraic step, and only for rational
  functions of the supported operations (functions and sums are
  treated as atoms keyed by their canonical arguments).

## Bundled resources

- `latex_parse.py`, `probe.py`, `formula_probe.py` — the engine.
- `sample/` — a runnable sample case (`case.json`, `task.md`,
  `materials.md` with planted defects: a wrong claimed value, a
  sign error in a derivation chain, a wrong unit, substring-trap
  symbols `A`/`A_s` and `c`/`c_p`, a flattened-subscript ambiguity,
  an undefined symbol, a mojibake formula) and `selftest.py`
  (49 planted-truth checks).
- `self-test.md` — real run outputs and the three differences from
  the sibling package.
