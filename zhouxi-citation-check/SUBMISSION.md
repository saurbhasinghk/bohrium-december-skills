# 引用与事实核验 — Claim–Source Entailment Ledger (zhouxi #32)

- Challenge: `challenge-cbe96f01`（引用与事实核验：论文质量审查）
- Slug: `zhouxi-citation-check`
- GitHub (+5 applies — the topic awards up to 5 points for a public
  GitHub link): https://github.com/saurbhasinghk/bohrium-december-skills/tree/main/zhouxi-citation-check
  (also in `GITHUB_URL.txt`; verify the link opens without login before
  submitting.)

## 好任务

A citation existing is not a citation supporting. Reviewers routinely
accept manuscripts whose references are real but whose sentences
overstate, reverse, misattribute or fabricate what those references say —
and a second reviewer cannot recompute the verdict because the evidence
span was never recorded. This Skill makes every claim–citation pair
auditable: each verdict points to a verbatim evidence span, a recomputed
number, or an explicitly named missing material.

## 好作品

One command runs the whole pipeline:

```
python3 /skills/weekly-skill/claim_source_ledger.py auto --input-dir /input --out-dir /app/output --work-dir /app/work
```

Three layers, all mechanical and recomputable:

1. **Bibliographic forensics** — DOI syntax/damage, year impersonation
   (a data-collection year cited as the publication year), encoding
   damage with repair, dangling/uncited markers, duplicate and
   same-title/disjoint-author entries.
2. **Claim atomization** — every cited sentence becomes a claim row
   decomposed into numeric/direction/quotation/significance atoms with
   polarity and a modality rung (may<associated<causes<proves).
3. **Span entailment grading** — token-boundary span alignment
   (substring traps such as `insignificant`⊃`significant` score zero),
   negation-scope polarity, numeric recomputation, quotation-span
   coverage, modality/scope excess, and cross-source misattribution
   search. Verdicts: `entails`, `partially_entails`, `contradicts`,
   `misattributed`, `not_in_cited_source`, `source_not_provided`, each
   with an A–D conclusion grade, severity and correction. No pending
   bucket.

`auto` writes a complete artifact set immediately (`result.json` with
`case_id` and every `output_contract` field, `ledger.json`,
`verification_report.md`, `findings.md`, `corrections.md`). The agent
reviews `/app/work/review_checklist.md` and edits exactly one flat file,
`/app/work/agent_notes.tsv`; `build` merges overrides, enforces verdict
gates (evidence span required, `searched_scope`/`missing_material`
required, corrections may not cite DOIs), prints `MISSING:` for
contract fields with no honest source, and `verify` independently
recomputes counts and contract presence. Unparseable or missing
material degrades to honest `partial`, never to invented verdicts.
Python 3 standard library only.

Inputs: `/input/case.json`, `/input/task.md`, manuscript and source
materials under `/input/` (PDF/text). Applicable to numeric and
author–year citation styles in English or Chinese manuscripts.

## 好效果

On the bundled fictional sample (13 claims, green-roof manuscript;
`sample/selftest.py`, recorded in `self-test.md`): 5 entails, 4
contradicts, 2 partially_entails, 1 misattributed, 1
source_not_provided, plus 7 forensic findings. Every planted trap is
caught with its mechanism named: negation reversal ("did reduce" vs
"did not reduce"), the `insignificant`/`significant` substring trap,
Park 2019 year impersonation, a space-split DOI, mojibake author name,
a runoff claim cited to the wrong source, a fabricated quotation
(span coverage 0.50), a 5.0 °C vs 0.4 °C numeric mismatch, and
same-title/disjoint-author bibliography entries. Compared with a
prose-only review, each verdict is recomputable from its recorded span
by a second reviewer, the build gates reject unsupported verdicts and
invented citations mechanically, and the flat-file override path keeps
agent judgment auditable in `change_records`. The sample contract's
deliberately unfillable field stays `null` with `status=partial`
rather than being papered over. Platform fixed-case performance is
for the evaluator to measure; no benchmark scores are claimed here.
