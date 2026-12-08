# Self-test — literature-translation

All outputs below are real runs of the bundled script on the bundled
samples (constructed for this test, labelled as samples — not formal case
results). Reproduce with:

```
cd lit-translation
python3 verify_translation.py --source sample/source.txt \
    --target sample/translation-clean.txt --glossary sample/glossary.json \
    --out sample/report-clean.json
python3 verify_translation.py --source sample/source.txt \
    --target sample/translation-defective.txt --glossary sample/glossary.json \
    --out sample/report-defective.json
```

## Samples

- `sample/source.txt` — 3-paragraph English excerpt (carbon aerogel
  characterisation): 9 numeric tokens, 2 citation markers, 6 glossary
  terms, hedges ("approximately", "may", "suggesting", "suggest"), one
  negation ("No significant change … was observed").
- `sample/glossary.json` — 6 locked terms with forbidden drift renderings.
- `sample/translation-clean.txt` — faithful Chinese translation.
- `sample/translation-defective.txt` — same translation with three planted
  defects: (1) number corruption 24.6% → 26.4%; (2) term drift
  比表面积 → 比表面 in paragraph 3; (3) hedge loss "may indicate" → 表明
  (可能 dropped).

## Translated excerpt (clean pair, paragraph 1)

Source: "The specific surface area of the carbon aerogel reached
612 m²/g, and the pore size distribution was centred at approximately
3.8 nm. The adsorption isotherm showed a pronounced hysteresis loop,
which may indicate the presence of ink-bottle pores [12]."

Translation: "该碳气凝胶的比表面积达到 612 m²/g，孔径分布集中于约
3.8 nm。吸附等温线呈现明显的滞后环，这可能表明存在墨水瓶型孔 [12]。"

Fidelity notes: "approximately" → 约 (hedge kept); "may indicate" →
可能表明 (hedge kept at source strength); citation `[12]` and units
`m²/g`, `nm` preserved exactly; all three glossary terms use the locked
renderings.

## Run 1 — clean pair (exit 0)

```
verdict: pass
numbers: source 9 tokens, target 9 tokens
citations: source 2, target 2
paragraphs: source 3, target 3
glossary: specific surface area -> 比表面积: 2 vs 2
glossary: pore size distribution -> 孔径分布: 1 vs 1
glossary: adsorption isotherm -> 吸附等温线: 1 vs 1
glossary: hysteresis loop -> 滞后环: 1 vs 1
glossary: micropore -> 微孔: 1 vs 1
glossary: pore volume -> 孔容: 1 vs 2
clean exit:0
```

No defects, no warnings. (`pore volume` target count 2 > source 1 because
孔容 also occurs inside 微孔孔容 — substring counting; the check flags
only target < source, so this is correctly not a defect.)

## Run 2 — defective pair (exit 1)

```
verdict: fail
numbers: source 9 tokens, target 9 tokens
citations: source 2, target 2
paragraphs: source 3, target 3
glossary: specific surface area -> 比表面积: 2 vs 1
...
DEFECT: numbers: missing in target ['24.6'], extra in target ['26.4']
DEFECT: glossary: 'specific surface area' occurs 2x in source but locked rendering '比表面积' only 1x in target
DEFECT: glossary: forbidden drift rendering '比表面' for 'specific surface area' occurs 1x (locked: '比表面积')
DEFECT: P001.S2: source hedge(s) ['may'] lost in translation
defective exit:1
```

All three planted defects caught, each with actionable evidence: the exact
missing/extra numbers, the term counts plus the named drift rendering, and
the sentence anchor `P001.S2` for the lost hedge. Note the forbidden-term
check correctly ignores 比表面 occurring as part of the locked 比表面积
in paragraph 1 (masking), and fires only on the genuine drift in
paragraph 3.

## Run 3 — edge cases

Dropped paragraphs (target truncated to 2 of 3 paragraphs), exit 1:

```
DEFECT: glossary: 'specific surface area' occurs 2x in source but locked rendering '比表面积' only 1x in target
DEFECT: alignment: source has 3 paragraphs, target has 2 (dropped or duplicated paragraph)
```

Citation marker removed (`[12]` deleted), exit 1:

```
DEFECT: numbers: missing in target ['12'], extra in target []
DEFECT: citations: source has 2 markers, target has 1
```

Missing input file: `input error: [Errno 2] No such file or directory`,
exit 2.

## What this proves, and its limits

- The verifier mechanically catches the four failure classes the challenge
  names — term drift, number corruption, citation loss, dropped
  paragraphs — plus hedge loss at sentence level, with locators a reviewer
  can act on. A fluent-but-wrong translation fails; the clean pair passes
  with zero warnings.
- Limits, stated plainly: the script checks mechanical fidelity, not
  semantic accuracy (a mistranslated connective with all numbers intact
  passes the script; SKILL.md therefore mandates a bilingual read-through
  after the script passes). Sentence-level hedge/negation checks need
  aligned sentence counts; when a translation legitimately splits or merges
  sentences, the script falls back to global counts and reports warnings.
  Hedge/negation lexicons ship for English↔Chinese and are extensible via
  `--hedges-extra` / `--negations-extra`. Numbers inside citation markers
  are counted as numeric tokens (consistent on both sides, so comparisons
  remain valid).
- During development the first run exposed a real bug — Chinese sentence
  splitting required whitespace after 。, silently disabling the
  sentence-level hedge check (reported as alignment warnings). Fixed and
  re-verified; the defective run above is post-fix. This is exactly the
  class of silent failure the warnings channel exists to surface.
