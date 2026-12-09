# SUBMISSION — Nanopublication (zhouxi span-first build)

## 好任务 (the real problem)

A paper's conclusions are only reusable when each one is an
atomic, falsifiable assertion bound to the exact evidence
fragment that supports it, with a provenance chain back to
paper, authors, year and identifier. Free-form summaries fail
this: compound sentences hide two findings in one field,
"not significant" quietly becomes "no effect", association
becomes causation, and nobody can re-check the claim without
re-reading the paper. This skill turns paper text into
nanopublications a reviewer or a downstream program can
verify claim by claim.

## 好作品 (the work)

A span-first mining engine, not a template filler:

- `spanmine.py` does the extraction itself: bilingual sentence
  segmentation, claim-bearing candidate scoring, verb-frame
  subject-predicate-object generation (EN+ZH), negation
  polarity (including post-posed "was not significant"),
  hedge preservation with association→causation upgrade
  blocking, compound splitting, minimal-clause evidence
  binding with paragraph/sentence/char-offset locators,
  cited-year vs paper-year provenance separation, and UTF-8
  mojibake damage detection.
- `ledger.py` deduplicates by normalized triple fingerprint
  (whole-token, never substring), pairs contradictions without
  adjudicating them, scores provenance-chain completeness per
  claim with missing links named, serializes JSON-LD + TriG +
  a TSV assertion ledger, and mechanically verifies every
  shipped quote against its source text.
- `nanopub_zx.py` runs the whole pipeline with one command
  (`run`), writes a contract-complete provisional product set
  plus a single flat review file, and reassembles on `build`
  with a printed MISSING list. Every candidate carries a
  concluded verdict (publishable / excluded with reason /
  merged duplicate) — no pending bucket. Failures degrade to
  an honest partial product set.

The agent's job shrinks to reviewing mined assertions and
correcting the one flat file; the script performs assertion
extraction, triple generation and provenance annotation.

## 好效果 (evidence)

Self-test on a fictional perovskite paper with planted traps
(`sample/selftest.py`, 35/35 checks PASS; full record in
`self-test.md`):

- 14 candidates mined, 11 publishable, 3 excluded with
  concluded reasons (1 exact duplicate merged, 2 mojibake
  claims excluded); status 成功 with the mystery
  contract field honestly null + reason.
- Negation trap: "did not significantly improve (p = 0.21)"
  kept negative polarity and the not-significant wording —
  never rewritten as "no effect".
- Compound trap: "reduced trap density … and improved fill
  factor" split into two assertions, quotes verbatim.
- Association trap: "associated with faster degradation"
  stayed `associated_with`, not upgraded to `causes`.
- Provenance trap: "Chen et al. (2021) reported…" attributed
  to the cited work; paper year stayed 2024, DOI extracted.
- Substring trap: "cell" does not ground inside "cellular"
  (word-boundary check), "solar cell" grounds correctly.
- Flat-file override revived the mojibake claim with an audit
  trail; an agent-added claim assembled; reruns are
  byte-identical; empty input yields a contract-complete
  无法判断 partial result; `verify` passes quote-in-source
  checks for every publishable claim.

Versus a baseline agent summarizing freely, the gain is
mechanical: every shipped assertion is atomic, evidence-bound,
strength-faithful, and re-checkable by script.
