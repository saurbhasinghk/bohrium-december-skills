# Self-test — zhouxi-formula-reasoning

All outputs below are real runs (Python 3, stdlib only) executed
2026-12-09. Reproduce with:

```bash
cd zhouxi-formula-reasoning
python3 sample/selftest.py
```

Result: **49/49 checks PASS**, covering the parser, canonical
identity, randomized probing, limit probing, dimensional algebra,
the full `--auto` → flat-file → `build` → `verify` pipeline on the
bundled sample, a clean mini-case (status `completed`), a
no-formula case (honest `partial` / `insufficient_evidence`), a
platform-layout run (`/skills/weekly-skill` shape, foreign cwd),
and rerun determinism (identical result digest).

## How this work differs from the sibling package (formula-reasoning)

1. **Core method / angle — falsification by counterexample, not
   audit by checklist.** The sibling package transcribes formulas
   into hand-built JSON expression trees (or MathML trees) and then
   checks dimensions and a few hand-supplied test points. This
   package parses formulas *as written in the document text*
   (LaTeX/plain infix) and tries to *falsify* the document's
   claims: derivation steps are reduced to canonical
   rational-function normal form (exact identity proof for
   rearrangements, structural exposure of dropped factors), and
   independently probed with 200 seeded random assignments that
   return a concrete counterexample when a step does not follow.
   Claimed numbers are recomputed with section-scoped environments,
   and boundary claims are checked by geometric limit sequences.
   A step is therefore `holds` (proven), `holds_under_probing`
   (no counterexample found — labelled as evidence, not proof),
   `does_not_follow` (counterexample exhibited), or `cannot_check`
   — never merely "looks right".
2. **Code structure — three modules with a one-flat-file pipeline.**
   The sibling is a single `formula_check.py` driven by an
   eight-step prose procedure in which the agent hand-builds trees.
   Here the engine is `latex_parse.py` (recursive-descent
   LaTeX/plain parser + AST→LaTeX renderer + evaluator + canonical
   normalizer), `probe.py` (fractional-exponent dimensional
   algebra, randomized probing, limit probing), and
   `formula_probe.py` (extraction with span masking, symbol
   grounding with notation-conflict handling, verdict ladder,
   contract filling, `--auto`/`build`/`verify` CLI). One absolute
   command writes a complete product set immediately; the agent
   edits exactly one flat file (`adjudicate_flat.json`) and
   `build` re-runs everything and prints the MISSING list.
3. **Example data — kinetics/optics/heat-transfer with planted
   traps.** The sibling samples use kinetic energy `E_k = ½mv²`, a
   dropped-square variant, Reynolds number, and an arithmetic mean.
   This sample uses an Arrhenius law with a wrong claimed value
   (37562 claimed; 19674.89 recomputed) and a sign error inside a
   derivation chain, a damped oscillator whose spring constant is
   given the wrong unit (kg/s instead of N/m, caught via the
   fractional dimension T^-1/2), Beer–Lambert absorbance next to
   convective heat transfer (substring traps `A` vs `A_s`, `c` vs
   `c_p`, and a genuine cross-section notation conflict on `A`
   itself), a plain-text flattened-subscript ambiguity (`v2`), a
   pressure-drop formula with an undefined symbol (ζ), and a
   UTF-8-mojibake formula that must conclude `cannot_verify`
   instead of being read by guesswork.

## Real pipeline output on the bundled sample (`--auto`)

```
FORMULAS: 9  SYMBOLS: 25  DERIVATIONS: 2
STATUS: partial
SELF_CHECK: PASS

F1 claim_falsified | claimed value 37562.0 does not recompute: computed 19674.88662 (rel. diff 0.4762) at {'A': 10000000000000.0, 'E_a': 50000.0, 'R': 8.314, 'T': 300.0}
F2 verified | dimensionally homogeneous (T^-1); no claimed numeric value in the material to recompute; verification scope is dimensional
F3 dimension_mismatch | dimension_mismatch_equation at /
F4 verified | dimensionally homogeneous (dimensionless); 1 claimed value(s) recompute within tolerance
F5 verified | dimensionally homogeneous (M L^2 T^-3); no claimed numeric value in the material to recompute; verification scope is dimensional
F6 verified | dimensionally homogeneous (M L^2 T^-2); no claimed numeric value in the material to recompute; verification scope is dimensional
F7 verified | 1 claimed value(s) recompute within tolerance
F8 cannot_verify | dimension unknown (some symbol has no unit in the material, or its unit conflicts across sections); no claimed numeric value to recompute
F9 cannot_verify | encoding damage (UTF-8 mojibake) in the formula text; symbols cannot be read reliably, so no check was run on a guessed reading
F2-chain1 definition_link | a bare symbol is linked to its defining expression; this is a definition, not an algebraic step
F2-chain2 does_not_follow | counterexample at {'A': 0.3762445137, 'E_a': 3.442990794, 'R': 0.561180843, 'T': 393.272422079}: left side 0.3704204449 vs right side 0.3821601535 (rel. diff 0.03072)
RESULT_DIGEST: 60e6ac9c25cde773
VERIFY: PASS
```

Every planted defect is caught by the channel designed for it:

- **Wrong claimed value (F1)**: the extractor scoped the
  environment to F1's section (A = 1.0×10^13, E_a = 50000,
  R = 8.314, T = 300) and recomputed 19674.88662 against the
  claimed 37562 (the value at T = 310) — relative difference
  47.62%. The formula itself is dimensionally sound; only the
  number is wrong, and the verdict says exactly that.
- **Sign error in a chain (F2-chain2)**: `A·exp(-E_a/(RT)) =
  A·exp(E_a/(RT))` shares one symbol set, so it is an algebraic
  step. Canonical forms differ, and probing exhibits a
  counterexample (0.37042 vs 0.38216 at the assignment above,
  respecting the stated range T ∈ [200, 400]). The first chain
  link (`k = ...`) is correctly classified `definition_link`, not
  judged as algebra.
- **Wrong unit (F3)**: with `k_s` in kg/s, `sqrt(k_s/m)` has
  dimension T^-1/2 against ω in 1/s (T^-1) — a fractional-exponent
  mismatch that integer-only dimension systems would round away.
  The same formula with the correct unit N/m passes (unit check in
  the self-test).
- **Substring traps & notation conflict (F4–F6)**: `A`, `A_s`, `c`,
  `c_p` are four distinct symbol rows. `A` itself is defined twice
  (pre-exponential factor, 1/s; absorbance, dimensionless): the
  symbol table reports the conflict instead of merging, and each
  formula's dimension check uses its section-local unit, so F1
  checks against 1/s and F4 against dimensionless. F4's claimed
  A = 1000 recomputes exactly.
- **Flattened subscript (F7)**: `v2 = v0 + a*t` verifies
  numerically (11) while carrying the explicit ambiguity note that
  `v2` may be a flattened `v_2` or `v^2` — flagged, not silently
  resolved, and not allowed to block a check the material supports.
- **Undefined symbol (F8)**: ζ has no definition or unit anywhere;
  the row concludes "undefined in the supplied material; no
  definition was invented" and F8 concludes `cannot_verify` with
  the blocking reason and the flat-file remedy named.
- **Mojibake (F9)**: the damaged glyphs conclude `cannot_verify`
  on encoding grounds; no check ran on a guessed reading.
- **Contract honesty**: the sample contract's `同行评审意见` field
  maps to nothing in the material; it is present as null, listed
  in `unfilled_contract_fields`, and forces status `partial` —
  alongside the two `cannot_verify` formulas, whose reasons are
  recorded per formula. `SELF_CHECK: PASS` and `VERIFY: PASS`
  confirm the product set is internally consistent.

## Flat-file round (build) — real outcomes

The self-test then edits only `adjudicate_flat.json` (two added
derivation steps, one limit probe, one boundary test) and runs
`build`:

- `D-valid` (`nRT/V → RTn/V`): **holds** — canonical forms
  identical.
- `D-factor` (`½mv² → mv²`): **does_not_follow** — dropped factor
  exposed.
- Limit probe on F1 (T→0+): **tends_to_zero**, with the sampled
  sequence recorded; the companion unit check confirms `1/T`
  **grows_unbounded** on the same machinery.
- Boundary test T=0: **cannot_evaluate** (division by zero at the
  singularity) — reported as a finding, not a crash.
- Rerunning `build` reproduces the identical result digest
  (seeded probing, sorted outputs).

## Defects found and fixed during this build (real, from first runs)

1. Inline-`$` extraction re-matched the leftover dollars of
   `$$...$$` spans across prose, inventing formulas out of
   definition sentences. Fixed by masking matched spans (newlines
   preserved) in priority order.
2. Equation chains (`A = B = C`) failed to parse (single-relation
   parser). The parser now returns a `chain` node; dimension
   checking covers all sides.
3. Claimed-value environments leaked across sections (the
   Beer–Lambert `A = 1000` overwrote the Arrhenius `A = 1.0×10^13`,
   computing 1.97e-06). Environments are now scoped to the
   formula's section and bounded by the claim's line.
4. The glyph `A` carried two units across sections and the first
   match silently won, producing a false dimension mismatch.
   Symbol grounding now collects all mentions, reports conflicts,
   and resolves units section-locally.
5. An assignment sentence (`R = 8.314 and T = 300, and reports
   k ≈ ...`) was extracted as a plain formula. Plain candidates
   must now parse as plain infix and contain no prose words.
6. `\bar{x}` and `\sum_{i=1}^{n}` initially failed to parse
   (unsupported accent; `=` inside a braced bound). Both are now
   supported, with the summation bound parsed as a relation.
7. The `grows_unbounded` limit classification required |value| >
   1e8, missing `1/T` reaching 1e7 over the sampled sequence.
   The criterion is now growth-ratio based.
