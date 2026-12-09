# Self-test — zhouxi span-first nanopublication (real runs)

All runs below were executed on this package's own fictional
sample (`sample/paper.md`, a perovskite solar-cell paper
invented for this test; none of its "results" are real
findings). The sample plants the trap classes the platform
rubric stresses: negation flip, substring trap, cited-year
provenance, UTF-8 mojibake damage, a compound sentence,
association vs causation, an explicit unknown, a Chinese
compound, and an exact duplicate.

## Three differences from the sibling (biwangxuque) package

1. **Core method / entry angle.** The sibling package is
   record-first: the agent hand-authors structured claim
   records (`claims.json`) and its script validates and
   serializes them. This package is **span-first**: the script
   itself mines assertions from raw paper text — bilingual
   sentence segmentation, cue-lexicon candidate scoring,
   verb-frame subject-predicate-object generation, negation
   polarity and hedge analysis on the evidence clause,
   compound splitting, minimal-clause evidence binding with
   char-offset locators, and cited-year/paper-year provenance
   separation. The agent reviews and corrects through one flat
   file instead of authoring records from scratch. Verdicts
   are concluded for every candidate (publishable / excluded
   with reason / merged duplicate); there is no pending
   bucket, and quotes are mechanically verified to occur in
   the source text.
2. **Code structure.** Sibling: one validator/serializer
   (`nanopub.py`) plus a claim-record template. This package:
   three modules with separated duties — `spanmine.py`
   (extraction engine), `ledger.py` (dedup by normalized
   triple fingerprint, conflict pairing, provenance-chain
   scoring, JSON-LD/TriG/TSV serialization, quote
   verification), `nanopub_zx.py` (CLI with
   run/init/build/verify, input discovery, output-contract
   assembly with alias mapping and honest-null MISSING list,
   partial-fallback product set). The primary serialization is
   JSON-LD with a TSV assertion ledger for non-RDF reviewers;
   TriG is emitted for interop.
3. **Example data.** Sibling fixtures: a fictional microbiology
   excerpt (KX-7 / E. coli) with hand-built claim records
   exercising validator flag classes, plus a 20-claim set.
   This package: a fictional **perovskite solar-cell** paper
   (PEAI interface passivation) run end-to-end from raw text,
   including a Chinese compound sentence, a cited-work claim
   (Chen et al. 2021 vs paper year 2024), a mojibake-damaged
   paragraph (UTF-8 mojibake, no illegal bytes), and a
   substring trap (cell/cellular) — all mined by the script,
   not hand-authored.

## Main run (clean directory, platform layout)

```
$ python3 nanopub_zx.py run --input-dir sample --work-dir /tmp/zx_clean/work --out-dir /tmp/zx_clean/out
INIT case_id=sample-nanopub-zx-001 candidates=14 publishable=11 status=成功
MISSING: mystery_field_xyz
BUILD case_id=sample-nanopub-zx-001 publishable=11 excluded=3 status=成功 overrides=0
MISSING: mystery_field_xyz
$ python3 nanopub_zx.py verify --input-dir sample --work-dir /tmp/zx_clean/work --out-dir /tmp/zx_clean/out
VERIFY PASS case_id=sample-nanopub-zx-001 contract_fields=8 nanopubs=11
```

Result: 14 candidates mined → 11 publishable nanopublications,
1 exact duplicate merged (zx012), 2 mojibake claims excluded
(zx013/zx014). `result.json` carries `case_id` and all 8
contract fields; the deliberately unfillable
`mystery_field_xyz` is `null` with its reason in
`_unfilled_reasons` and named in the MISSING list.

Ledger highlights (real output):

```
zx001 publishable PEAI treatment | increases | power conversion efficiency | positive
zx002 publishable same treatment | decreases | trap density | positive
zx003 publishable same treatment | improves | fill factor | positive
zx004 publishable Humidity exposure | associated_with | faster degradation… | positive
zx005 publishable additive | inhibits | ion migration | positive
zx006 publishable control coating | improves | open-circuit voltage (p = 0.21) | negative
zx008 publishable grain boundary passivation | improves | device lifetime | positive
zx010 publishable 器件效率 | improves | 1.6% | positive
zx011 publishable 湿度稳定性 | improves | 湿度稳定性 | negative
zx012 merged_duplicate …
zx013/14 excluded_encoding_damaged …
```

## Trap checks (all asserted in sample/selftest.py, 35/35 PASS)

- **Negation flip**: "did not significantly improve (p=0.21)"
  → negative polarity, not-significant wording preserved,
  never rewritten as "no effect". Chinese "未显著改善" →
  negative polarity on its own split assertion (zx011).
- **Compound split**: "reduced trap density … and improved
  fill factor" → two assertions (zx002/zx003); quotes remain
  verbatim source spans (an early version prepended the
  carried subject into the quote and failed quote
  verification — fixed by separating assertion basis from
  source span, locked by the verify check).
- **Association ≠ causation**: "associated with faster
  degradation" → `associated_with` (zx004); hedged "may
  inhibit" → `inhibits` with hedge kept (zx005; base-form
  verb "inhibit" was initially missing from the lexicon —
  fixed).
- **Year provenance**: "Chen et al. (2021) reported…" →
  cited-work claim attributed to Chen/2021 (zx008); paper
  year stayed 2024, DOI 10.1234/zx.sample.2024.001 extracted.
- **Substring trap**: `boundary_contains("cell", "Cellular…")`
  is False; `"solar cell"` grounds in "solar cell stability".
- **Encoding damage**: mojibake paragraph (ThÃ©rmal…) → both
  claims `excluded_encoding_damaged`, concluded; a flat-file
  override revived one with an audit entry.
- **Explicit unknown**: "remains unknown" kept as its own
  claim (zx009), low confidence.
- **Flat file**: verdict revival + `__add__` claim assembled
  by `build`, overrides recorded in `agent_override_audit`.
- **Determinism**: rerun TriG byte-identical.
- **Partial fallback**: empty input dir → contract-complete
  result with status 无法判断， case_id and contract fields
  present.
- **Foreign cwd**: run from `/` passes (absolute-path safe).

## What this does not prove

- The fixture is small and fictional; it exercises the mining
  engine and contract assembly, not extraction recall on
  real multi-paper cases. Verb-frame parsing is rule-based:
  unusual sentence shapes yield `excluded_unsupported`
  candidates the agent must revive via the flat file — by
  design, a concluded exclusion beats a silent wrong triple.
- Figure/table-only evidence is bound through captions and
  textual statements when present in the material text; the
  engine does not read chart pixels.
- Local URIs are placeholders, not minted trusty URIs, and
  the outputs say so.
