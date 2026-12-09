# Self-test — zhouxi-feasibility (gate-and-margin audit)

All outputs below are real runs of `sample/selftest.py`, which drives
`gate_margin_audit.py` (stdlib-only Python 3) on the bundled sample.
Example values are illustrative, not formal case answers.

## How this package differs from the line-2 `feasibility-review` package

1. **Core method / angle.** Line-2 runs a seven-category checklist
   mapped onto six prose-judged dimensions, with verdicts
   `feasible / feasible-with-changes / infeasible /
   cannot-judge-from-materials` argued by the reviewer. This package
   runs a **gate-and-margin audit**: each dimension is a gate whose
   PASS/TIGHT/FAIL verdict is mechanical (headroom ≥10% / 0–10% / <0),
   all gates are re-scored under a stress test (durations ×1.20,
   prices ×1.15, attrition +10pp), and the overall verdict
   (`FEASIBLE / FEASIBLE_WITH_CONDITIONS / NOT_FEASIBLE_AS_WRITTEN`)
   is *derived* from gate outcomes. It adds checks line-2 does not
   compute: a normal-approximation power gate that refuses to count
   repeated measures as independent samples, a sample-reachability
   funnel (attrition-inflated demand vs pool, throughput × window),
   equipment interval-conflict detection (double-booked units), and
   `G-ARITH-*` gates that fail a plan whose own stated totals
   contradict its parts.
2. **Code structure.** Line-2 splits work between the agent (who
   hand-transcribes a `review-input.json` from templates) and a
   checker script that only recomputes that transcription. Here one
   script (`gate_margin_audit.py`, `auto`/`build`/`verify`) extracts
   the quantitative skeleton directly from the plan text with
   file:line anchors, writes a complete contract-filled artifact set
   immediately, and leaves the agent exactly one flat judgment file
   (`agent_judgments.tsv`) for control-adequacy / risk-quality /
   compliance-path overrides (anchor + note required). It also
   refuses to overwrite good artifacts when pointed at a wrong input
   directory.
3. **Example data.** Line-2's examples are a cell-culture assay
   (culture medium, plate reader, incubation temperature). This
   package's sample is a perovskite solar-cell damp-heat stability
   plan with a different defect set: abstract-vs-methods sample
   contradiction (120 vs 4×8=32), underpowered independent replicates
   (8 < required 11 at d=1.2), attrition-inflated demand 40 vs pool
   38, a 42-day aging step pushing the critical path to 57 d against
   a 35 d window, budget lines summing to 86600 against a claimed
   78000 and an 80000 cap, annealing at 160 °C outside the SOP domain
   [100, 150], a single solar simulator double-booked by parallel
   steps, a chamber arriving at day 30 for first use at day 10, a
   risk section with no stop rule, and lead-waste handling named but
   not granted — plus a repaired variant whose verdict must improve.

## Real run output

Command: `python3 sample/selftest.py` (exit 0)

```
verdict=NOT_FEASIBLE_AS_WRITTEN gates=12 fail=9 tight=2
result.json written
verdict: NOT_FEASIBLE_AS_WRITTEN
  G-ARITH-BUDGET: FAIL - claimed total 78000 != recomputed 86600 (difference -8600); plan numbers are self-contradictory
  G-ARITH-SAMPLE: FAIL - stated total 120 != groups x replicates = 4 x 8 = 32 (x repeats 3 = 96); plan contradicts itself
  G-BUDGET: FAIL - recomputed total 86600 vs cap 80000 (headroom -6600, -7.62%)
  G-DESIGN: PASS - hypothesis, control, readout, randomization and blinding all stated
  G-EQUIP-CONFLICT: FAIL - double-booked equipment: '太阳模拟器': steps S3 and S6 overlap but only 1 unit(s)
  G-EQUIP-LEAD: FAIL - '湿热试验箱' lead 720h > first use at 240h
  G-ETHICS: TIGHT - trigger(s) hazmat; approval path named but approval not stated as granted; start is conditional on the grant
  G-PARAM: FAIL - '退火温度' = 160 outside [100, 150]
  G-POWER: FAIL - required independent n/group = 11 (d=1.2, alpha=0.05, power=0.8, normal approx.) vs planned 8 independent replicates/group; repeated measures (x3) do not add independent n
  G-RISK: TIGHT - risks named but no stop rule stated; risks without a stop rule cannot trigger a decision
  G-SAMPLE-REACH: FAIL - attrition-inflated demand 40 (demand 32, attrition 20%) vs pool 38; throughput 4/day x 35d = 140 producible
  G-TIME: FAIL - critical path S1->S2->S3->S4->S5->S7 = 1368h vs window 840h (slack -528h)
build done: verdict=NOT_FEASIBLE_AS_WRITTEN overrides=0 missing=0
result.json written
verify: PASS
wrong-dir: REFUSED: input case.json missing/unparseable; existing good artifacts preserved
repaired: verdict=FEASIBLE_WITH_CONDITIONS gates=9 fail=0 tight=1
result.json written
  G-BUDGET: PASS - recomputed total 64200 vs cap 80000 (headroom 15800, 24.61%)
  G-DESIGN: PASS - hypothesis, control, readout, randomization and blinding all stated
  G-EQUIP: PASS - all 3 equipment items have stated status, no interval conflicts, lead times fit
  G-ETHICS: PASS - trigger(s) hazmat with approval stated as granted
  G-PARAM: PASS - all 3 parameters inside declared domains with >=5% edge margin
  G-POWER: TIGHT - required independent n/group = 11 (d=1.2, alpha=0.05, power=0.8, normal approx.) vs planned 12 independent replicates/group; repeated measures (x3) do not add independent n
  G-RISK: PASS - risks, mitigations and stop rules all stated
  G-SAMPLE-REACH: PASS - attrition-inflated demand 60 (demand 48, attrition 20%) vs pool 80; throughput 4/day x 65d = 260 producible
  G-TIME: PASS - critical path S1->S2->S3->S4->S5->S7 = 1368h vs window 1560h (slack 192h)
SELFTEST PASS
```

## What the self-test shows

- Every buried defect is detected by a named gate with recomputed
  numbers (86600 vs claimed 78000 vs cap 80000; 120 vs 32; 1368 h vs
  840 h; required n 11 vs planned 8; demand 40 vs pool 38; 160 °C vs
  [100, 150]; S3/S6 interval overlap on one simulator; 720 h lead vs
  240 h first use), and the two soft defects land as TIGHT with
  conditions rather than being rounded up to PASS.
- The verdict is derived, not assigned: repairing the defects flips
  the same plan to `FEASIBLE_WITH_CONDITIONS` (one TIGHT gate —
  power margin 9.1% — keeps it conditional, which is the honest
  outcome), and `verify` passes on both runs.
- The wrong-input guard preserves good artifacts (`REFUSED` line
  above); `result.json` carries `case_id` and all six sample
  contract fields; every gate and risk row has a conclusion and a
  decision (asserted in the test).
- Development note: the first self-test run caught two extraction
  bugs in this package's own script (schedule rows leaking into the
  budget table; a sample-total regex shadowed by its first
  alternative). Both were fixed in the extractor, not in the
  assertions, and the rerun above is the post-fix output.

The formal comparison on the platform's 3 fixed cases (base agent
vs skill-loaded agent) is run by the organizer; this package
contains no prepared case answers and no self-reported scores.
