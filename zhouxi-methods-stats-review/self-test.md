# Self-test record — reverse-trace-methods-statistics-audit (zhouxi, 2026-12-09)

All samples are fictional and were written for workflow
verification only (`sample/`). No official case material was
used. Every output below is a real execution of the bundled
`trace_audit.py` (Python 3, stdlib only), reproduced by
`python3 sample/selftest.py` → `SELFTEST: PASS`.

## How this package differs from the B-line package (methods-stats-review, 76.3333)

1. **Core method / angle.** The B-line audits forwards: it
   inventories design facts and statistics, has the agent
   transcribe recomputable rows into a structured JSON, and
   recomputes them. This package audits **backwards**: every
   abstract/results/conclusion claim is traced to the
   statistic, analysis structure, variable definition, and
   design conduct that should support it, and the reported
   numbers are **reverse-reconstructed** — df → implied N,
   CI width → implied SE → implied p, log-midpoint for
   ratio measures, GRIM granularity for integer-scale means,
   statistic → p — then collided with what the manuscript
   states. Design conduct is fingerprinted with
   negation-polarity rules （非随机 ≠ randomized, 未校正 ≠
   corrected), which the B-line script does not perform.
2. **Code structure.** The B-line is a passive recomputer
   (`stats_recheck.py <stats-input.json>`) fed by
   hand-transcribed JSON, with the review itself done by the
   agent following prose steps. This package is a single
   text-first driver (`trace_audit.py auto/build/verify`)
   that discovers and segments the manuscript itself,
   extracts statistics from sentences and table rows
   (Hanzi-glued numbers, Chinese numerals, decimals kept
   intact, short sentences kept as audit units), resolves a
   fixed 24-item checklist to verdicts, fills the runtime
   `output_contract` dynamically, and leaves the agent
   exactly one flat file (`agent_notes.tsv`) to override.
   No B-line code was copied or renamed; the distribution
   functions are re-derived and the architecture, item set,
   and verdict logic are new.
3. **Example data.** The B-line self-test uses an English
   sleep-intervention excerpt (PSQI outcomes, BMI cutpoint
   conflict, self-selected "randomized trial"). This
   package uses a Chinese nursing-education manuscript with
   a full section/table layout （共3组/每组三十二人， cluster
   sampling by class, pre–post design analyzed as
   independent, SAS cutpoint conflict, post-hoc power, a
   GRIM-impossible mean, an F whose df implies N=92 against
   a stated 90), a fully consistent clean control, and a
   UTF-8-mojibake case. The trap set is disjoint: Hanzi-
   glued numerals, Chinese numerals, negation polarity
   （无统计学意义 with p=0.032), substring traps （未进行
   多重比较校正）, and mojibake repair.

## 1. Planted case — laid-out manuscript with planted defects

Input: `sample/planted-case/` — a Chinese manuscript with
abstract/methods/results/discussion/conclusion sections and
a markdown table, carrying planted defects across all five
faces. Contract includes one deliberately unfillable field
(`journal_submission_id`) to exercise the honest-MISSING
path.

Real output:

```
AUTO: items=24 verdicts={'problem': 21, 'pass': 3} stats=12 recomputation={'ok': 5, 'decision_error': 4, 'mismatch': 3} findings=28 status=partial
MISSING: journal_submission_id
MISSING: journal_submission_id
SELF_CHECK: PASS status=partial items=24 verdicts={'problem': 21, 'pass': 3} findings=28 unfilled=['journal_submission_id']
VERIFY: PASS items=24 stats=12 status=partial contract_fields=9
```

What the reverse reconstruction showed (real arithmetic):

| stat | verdict | reconstruction |
|---|---|---|
| S002 t | decision_error | Reported t(58)=2.41, p=0.019 is internally coherent (t→p=0.0191), but the manuscript's own summaries 23.48±3.10 vs 22.10±3.30 (n=30/30) reconstruct to Student t=1.6694, p=0.1004 — the significance claim flips |
| S003 F | mismatch | F(2,89)=4.62 → p=0.0123 matches, but df implies k=3, N=92; analyzed N=90 implies df_within=87, not 89 |
| S005 r | decision_error | r=0.18, n=40 → t=1.128, p=0.2664 (reported p=0.04) |
| S006 OR | decision_error | OR=1.85, 95%CI [0.92, 2.10]: log-midpoint implies 1.390; CI width implies SE(log)=0.2105, z=2.922, p=0.0035 (reported 0.031); CI includes null 1.0 while p<0.05 |
| S007 % | mismatch | 100×27/32 = 84.38% (reported 81.3%) |
| S011 mean | mismatch (GRIM) | Integer-scale mean 23.48 with n=30 implies a total in (704.25, 704.55) — no integer exists |
| S004 p-only | decision_error | Wording 无统计学意义 (negated) paired with p=0.032 — polarity collision, caught because negation is resolved before substring matching |
| S010 χ² | ok | χ²(1)=4.02 → p=0.0450 rounds to reported 0.045 (control: a faithful report is not flagged) |

Checklist highlights (21 problem / 3 pass): D1 randomization
label vs self-selected conduct (critical), D4 null primary
outcome (p=0.214) under a positive abstract headline
(critical), D5 cluster sampling analyzed at individual
level (critical), S1 pre–post design with independent-
samples t (critical), A1 causal conclusion over a
non-randomized design (critical), V1 SAS cutpoint ≥50 in
Methods vs ≥45 in the table footnote, S3 seven p-values
with 未进行多重比较校正 (the negated correction statement
is read as *no* correction, not as corrected), N1 post-hoc
power 0.85 used as justification, N3 df-implied N=92 vs
stated 90. The 3 passes are real controls: D3 comparator
described, N2 flow arithmetic 96−2−4=90 reconciles, R6
total-N set {90, 96} coherent. Hanzi scanning read
共3组 → group_count=3 and 每组三十二人 → per-group n=32
(Chinese numeral), which feed the flow and df checks.

## 2. Clean control — consistent manuscript

Input: `sample/clean-case/` — a small consistent RCT report
(random-number-table allocation, blinded scoring, a priori
G\*Power calculation, ethics + registration, Holm
correction, assumption diagnostics, missing-data handling).

```
AUTO: items=24 verdicts={'pass': 24} stats=4 recomputation={'ok': 4} findings=0 status=completed
MISSING: none
SELF_CHECK: PASS status=completed items=24 verdicts={'pass': 24} findings=0 unfilled=[]
VERIFY: PASS items=24 stats=4 status=completed contract_fields=8
```

All four statistics reverse cleanly: t(78)=3.42 → p=0.0010
and reconstructs from 12.4±3.2 vs 10.1±2.8 (n=40/40) to
t=3.4210; GRIM 24.50×40=980.0 inside its interval;
β=1.20, SE=0.50 → z=2.400, p=0.0164, CI [0.220, 2.180];
30/40=75.0%. The audit does not manufacture findings on a
sound record.

## 3. Mojibake case — UTF-8 damage expressed as UTF-8 text

Input: `sample/mojibake-case/` — the results paragraph is
UTF-8 bytes mis-decoded as latin-1 and saved as valid
UTF-8 mojibake text (no illegal bytes in the package). The
script detects the damage, repairs it **per line** (a
whole-text re-encode fails because the clean Hanzi lines
are not latin-1 encodable, and `splitlines()` would break
on the \x85 byte inside mojibake), reports the damage in
`uncertainties`, and recovers the planted defects from the
repaired text:

```
AUTO: items=24 verdicts={'pass': 17, 'cannot_judge': 1, 'problem': 4, 'not_checked': 2} stats=2 recomputation={'decision_error': 1, 'mismatch': 1} findings=6 status=completed
```

S001 t reconstructs to p=0.1004 against the reported
p=0.019 (decision_error) and S002 fails GRIM — both found
only after repair. D2 is `cannot_judge` with the deciding
material named (blinding statement), demonstrating the
no-pending-bucket rule: every item carries a verdict and,
where judgment is impossible, the exact material that
would decide it.

## 4. Trap unit checks, override, determinism, fallback

`python3 sample/selftest.py` → `SELFTEST: PASS` (29 checks).
Unit traps verified directly: short sentences kept
(`差异无统计学意义。p=0.032。` → 2 units), decimals never
split (`23.48±3.10` → 1 unit), 共3组 and 每组三十二人
read as 3 and 32, 一百二十 → 120, 无统计学意义 /
insignificant / 非随机 / 未设盲 / 未进行多重比较校正 all
resolve to negated polarity, citation markers `[12]`/`[3-5]`
stripped before numeric scanning, Hanzi-glued `比较F(2,89)`
extracted (a `\b` anchor would miss it), GRIM both ways,
t→p against a known value, per-line mojibake repair.
End-to-end checks: an agent override through
`agent_notes.tsv` (D3 pass → problem) is applied and
recorded in `change_records`; a fresh rerun reproduces the
identical summary (determinism); an empty input directory
still yields a partial artifact set with `case_id`, the
contract fields present, and `status=partial` (fallback).

## 5. Reproduction

```
cd zhouxi-methods-stats-review
python3 sample/selftest.py
python3 trace_audit.py auto --case sample/planted-case/case.json --task sample/planted-case/task.md --input-dir sample/planted-case --out-dir /tmp/out --work-dir /tmp/work
python3 trace_audit.py build --case sample/planted-case/case.json --task sample/planted-case/task.md --input-dir sample/planted-case --out-dir /tmp/out --work-dir /tmp/work
python3 trace_audit.py verify --case sample/planted-case/case.json --out-dir /tmp/out
```

Conclusion: the pipeline runs end to end on laid-out,
clean, and damaged manuscripts; reverse reconstruction
catches decision errors that a statistic→p check alone
misses (S002 is internally coherent yet contradicted by
its own summaries); polarity-aware scanning avoids both
false passes （未校正 read as corrected) and false alarms
(the faithful χ² and the clean control pass untouched);
and every checklist item and statistic resolves to a
verdict with evidence, with unfillable contract fields
reported as MISSING instead of invented.
