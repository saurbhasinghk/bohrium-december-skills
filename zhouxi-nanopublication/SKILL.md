---
name: nanopublication-span-first
description: Turn a research paper's key conclusions into nanopublications with a span-first mining engine — the script itself segments sentences, scores claim-bearing candidates with a bilingual cue lexicon, parses subject-predicate-object triples from verb frames, preserves negation polarity and hedges, binds each assertion to a minimal verbatim evidence span with paragraph/sentence/char-offset locators, separates cited-work years from the paper year, deduplicates by normalized triple fingerprint, pairs contradictions, and serializes JSON-LD + TriG nanopublications plus a TSV assertion ledger. Use when paper claims must become atomic, falsifiable, machine-readable knowledge units traceable to the exact source fragment.
---

# Nanopublication — span-first assertion mining (zhouxi build)

## Main path (run this first, exactly as written)

The skill is installed at `/skills/weekly-skill`. Inputs are
`/input/case.json` and `/input/task.md` plus the material files
they reference. One command runs the whole pipeline — input
discovery, assertion mining, triple generation, evidence
binding, provenance annotation, contract assembly, self-check:

```
python3 /skills/weekly-skill/nanopub_zx.py run
```

This writes a contract-complete product set to `/app/output/`
(`result.json` with `case_id` and every `output_contract`
field, `nanopubs.jsonld`, `nanopubs.trig`,
`assertion_ledger.tsv`, `review_sheet.md`) and prints a
`MISSING:` list for any contract field it could not honestly
fill. It also writes `/app/work/review_flat.json` — the ONE
flat file you may edit.

Then review the mined assertions against the material and fix
only what is wrong, in that one file: per claim id you may
change `verdict`, `subject`, `predicate`, `object`,
`assertion_text`; under `__source__` correct paper metadata;
under `__add__` add claims the miner missed (each needs a
verbatim `quote`). Reassemble and verify:

```
python3 /skills/weekly-skill/nanopub_zx.py build && python3 /skills/weekly-skill/nanopub_zx.py verify
```

`build` prints the `MISSING:` list again; `verify` must print
`VERIFY PASS`. If a contract field stays in `MISSING`, it is
`null` in `result.json` with the reason in `_unfilled_reasons`
— never invent a value to clear it. If the pipeline errors, it
still writes a partial product set naming its limits; report
that status honestly.

## What the engine does (so you review, not re-extract)

`spanmine.py` performs the extraction itself; you do not
hand-write claim records:

- **Segmentation**: EN+ZH sentence splitting (abbreviation-
  guarded), paragraph and page-marker tracking.
- **Candidate scoring**: bilingual cue lexicon — result verb
  frames, numbers with units, significance markers, comparisons,
  association/causal language, explicit unknowns ("remains
  unknown" is itself a claim).
- **Polarity**: pre- and post-posed negation ("did not
  significantly improve", "was not significant", "未显著提高")
  sets negative polarity. "Not significant" is preserved
  verbatim and never rewritten as "no effect".
- **Strength fidelity**: hedges ("may", "suggests", "可能")
  travel into the assertion; association cues map to
  `associated_with` and are never upgraded to `causes`; a
  hedged causal verb is downgraded.
- **Triple generation**: verb-frame parsing (EN+ZH) yields
  subject/predicate/object. Terms are grounded with
  word-boundary (EN) / phrase (ZH) matching — a term that only
  appears as a substring of another word ("cell" in "cellular")
  does not count as grounded; a subject not found as a whole
  term in its evidence is excluded (subject-confusion guard).
- **Compound splitting**: two verb-frame findings joined by a
  conjunction become two candidates; the carried-over subject
  appears in the assertion text, but the evidence quote is
  always the verbatim source span.
- **Evidence binding**: the quote is the minimal clause
  carrying the cue (plus an adjacent numeric clause when
  needed), with locator `para-NNN/sNN` or the source's own
  paragraph IDs, page prefix when page markers exist, and a
  character offset.
- **Provenance**: paper title/authors/year/DOI come from the
  material header. Cited-work sentences ("Chen et al. (2021)
  reported…") become cited-work claims attributed to the cited
  authors/year — a cited year is never promoted to the paper
  year, and one paper's metadata is never copied to another.
- **Encoding damage**: paragraphs with UTF-8 mojibake yield
  claims concluded as `excluded_encoding_damaged`; revive one
  only by setting its verdict in `review_flat.json` after
  checking the original.
- **Concluded verdicts only**: every candidate ends as
  `publishable`, `excluded_unsupported`,
  `excluded_encoding_damaged`, or `merged_duplicate` (exact
  normalized-triple duplicates merge evidence). There is no
  pending bucket. Contradictory pairs both stay publishable,
  linked as conflicts, never averaged or silently resolved.

`ledger.py` deduplicates, pairs conflicts, scores each
claim's provenance chain (assertion → quote → locator →
source → authors/year → DOI; missing links are named), and
serializes. `verify` mechanically checks that every shipped
quote really occurs in its source text.

## Your review duties (the flat file)

1. Read `review_sheet.md` and spot-check publishable claims
   against the material: subject correct? direction correct?
   strength no stronger than the fragment? Fix via the flat
   file, not by editing outputs.
2. Revive `excluded_unsupported` claims only by supplying a
   real triple (and quote if missing) in the flat file.
3. Add missed claims under `__add__` with verbatim quotes and
   locators. A claim without a quote is excluded by `build`.
4. Correct `__source__` metadata only from the material
   itself; leave truly absent fields empty (they are reported
   as missing provenance links, not filled by guesswork).

## Output contract

`result.json` carries `case_id`, `status`
（成功/部分完成/无法判断/失败） with reason, `summary`,
`nanopublications` (JSON-LD records: head/assertion/
provenance/publication_info), `assertion_ledger` (every
candidate with its concluded verdict), `excluded_claims`,
`conflicts`, `sources`, `counts`, `evidence` (method, locator
scheme, quote-verification result), `validation`,
`uncertainties`, `agent_override_audit`, and every field the
case's `output_contract` names (filled by alias mapping where
honest, else `null` + reason). Local URIs
(`urn:nanopub:zx:…`) are placeholders, not minted trusty URIs.

## Failure handling

- **No readable material / no candidates** → status 无法判断，
  contract fields present, limits named. Never fabricate
  claims to fill the set.
- **Scanned PDF without a text layer** → noted in
  `uncertainties`; claims are mined only from readable text.
  Never reconstruct "probably" text as a quote.
- **Assertion–evidence conflict** → fix the assertion to what
  the fragment says via the flat file, or keep both readings
  as a conflict pair.
- **Missing metadata** → empty + named as a missing
  provenance link.
- **Pipeline error** → partial fallback product set is
  written automatically; report its status and `MISSING` list.

## Files

- `nanopub_zx.py` — CLI (`run`/`init`/`build`/`verify`),
  input discovery, contract assembly, partial fallback
- `spanmine.py` — segmentation, candidate mining, triple
  generation, polarity/hedge analysis, evidence binding
- `ledger.py` — dedup, conflict pairing, provenance chains,
  JSON-LD/TriG/TSV serialization, quote verification
- `sample/` — fictional perovskite paper with planted traps
  (negation flip, substring trap, cited-year provenance,
  mojibake, compound, duplicate) and `selftest.py` (35 checks)
- `self-test.md` — recorded real runs and the three
  differences from the sibling package
