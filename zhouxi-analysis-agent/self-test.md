# Self-test — event-sourced-analysis-notebook (zhouxi #38 补提)

All outputs below are real runs of the bundled driver. Automated suite:
`samples/selftest.py` (synthetic ground-truth fixtures, not formal case
results). Bundled worked example: `samples/greenhouse.csv` →
`samples/out/` (trimmed to key artifacts; PNG previews and dropped
artifacts regenerate at runtime).

## 与二号线包（analysis-agent / checkpointed-analysis-agent）的三处不同

1. **核心方法/切入角度不同**：二号线是 checkpointed 线性管线 +
   五个决策点（options/decide 预计算替代口径）+ 综合层（计划/解读/
   分级）。本包是**事件溯源分析笔记本**：一切事实先写成 SHA-256
   哈希链事件，结论带 `traceability.event_seqs` 指向产生它的事件，
   报告与 result.json 是事件日志的投影，篡改可被哈希链检出；编排
   是显式 **DAG**（节点依赖 + 完成标准），失败步自动走声明的
   **恢复分支**（秩检验兜底、单预测回归、图表数据表、编码重读），
   而不是 checkpoint 停机或决策点重跑。
2. **代码结构不同**：二号线是单体 `analysis_agent.py`（5700+ 行）+
   旧 `pipeline_runner.py`。本包拆为四个职责模块 +
   入口：`event_store.py`（哈希链事件存储）、`dag_engine.py`
   （拓扑执行与恢复语义）、`stats_core.py`（分布/检验/回归/分类）、
   `report_builder.py`（SVG/PNG 图表与选型），`notebook_runner.py`
   只做节点编排、契约组装与自检。Agent 侧接口也不同：本包只允许
   填一个扁平文件 `agent_notes.json`（分组/目标覆盖 + 诚实补字段），
   `build` 打印 MISSING；二号线走 options/decide 命令行决策点。
3. **示例数据与问题不同**：二号线样例是剂量-反应临床试验
   （trial.csv 三组剂量）。本包样例是温室番茄灌溉试验
   （greenhouse.csv：drip/sprinkler/flood 三种灌溉、施肥量、共线
   的温湿度、产量、糖度、采收日期，埋入精确重复 1 行、缺失产量
   2 个、28.5 kg 越界异常 1 个），任务问句覆盖清洗、三灌溉产量
   比较、相关、预测产量、时间趋势、图表与组会报告。

## Bundled sample — real run

Command:

```
python3 scripts/notebook_runner.py --auto --case samples/in_tmp/case.json --input-dir samples/in_tmp --out samples/out --work samples/work
```

Real console output:

```
PASS case_id_present: zhouxi-greenhouse-sample
PASS contract_fields_present: missing=[]
PASS contract_fields_derived: derived=20/21 unfilled=['sponsor_notes']
PASS event_hash_chain: chain ok, 36 events, head=6c2e6cba06ce03c8
PASS conservation_accounting: {'greenhouse': {'rows_in': 49, 'rows_cleaned': 48, 'excluded': {'DUP_EXACT': 1}, 'n_flags': 3, 'conservation': '49 = 48 + 1'}}
PASS headline_stats_recompute: means/n match cleaned tables
PASS dag_all_nodes_concluded: pending=[]
PASS conclusions_traceable: n=18 bad=[]
PASS conclusions_graded: graded=18/18
PASS charts_valid: charts=11
PASS report_contains_conclusions: report_chars=11443
PASS multiplicity_consistency: adjusted p >= raw p everywhere
PASS headline_answers_present: asks=8
VERIFY: PASS
MISSING: sponsor_notes
RUN: status=partial conclusions=18 charts=11 nodes={'passed': 17, 'recovered': 0, 'not_computable': 0, 'failed': 0} unfilled=['sponsor_notes']
```

**建包 trace 与运行时事件链的区别**：包根目录的
`trace-zhouxi-analysis-agent.jsonl` 是**建包 trace**（每行
`type/title/body/duration_s`，记录读题与二号线对照、事件溯源+DAG
设计、写五模块与自测、缺陷/恢复实测、提交包就绪），不是运行时
日志。**运行时事件链**由脚本在每次运行时生成：36 个哈希链事件
（`run_started`、`plan_declared`、17 个节点的 start/completed，
失败时含 `node_failed`/`node_recovered`）写入运行目录的
`work/events.jsonl`，摘要（事件数、head hash、文件清单）在
`samples/out/result.json` 的 `event_log` 字段中（n_events=36，
head=6c2e6cba06ce03c8）；上文控制台输出中的
`PASS event_hash_chain: chain ok, 36 events` 即 verify 对该运行时
事件链的复算结果。样本事件链证据以 `result.json` 的 `event_log`
为准，建包 trace 不冒充运行时日志。

Real headline conclusions (from `samples/out/result.json`):

- C08 yield_kg by irrigation: Kruskal-Wallis, Holm p=8e-08,
  epsilon-squared=0.792056 → strong. C09 brix: ANOVA, Holm p=5e-08,
  eta-squared=0.551717 → strong.
- C05–C07 fertilizer/temp/humidity by irrigation: not detected
  (Holm p=1.0), worded as 未检测到， never "no effect".
- C10 temp_c~humidity_pct Spearman ρ=-0.938662 (BH q=0.0) — the
  planted collinearity, also visible as VIF ≈7.5 in regression
  diagnostics. C11 yield~brix ρ=0.815742 (q=0.0). C12
  fertilizer~yield ρ=0.328604 is raw-significant only (q=0.0859) →
  weak, labeled as such.
- C16 regression ridge_1 R²=0.265167 (n=46), Cook influential
  points=1, Breusch-Pagan p=0.254. Sensitivity: regression R² is
  **fragile** — excluding IQR outliers moves it to 0.686173
  (3/4 checks robust), disclosed in `sensitivity.json` and the
  report instead of reporting a single fragile number.
- C18 time trend: yield slope +0.090087/period over 2026-03..08,
  trend R²=0.022 → weak (honest: the planted drift is weak).
- Status `partial` solely because `sponsor_notes` has no honest
  source (explicit null + listed); 20/21 contract fields derived.

## Automated suite — `samples/selftest.py` (ALL PASS)

Coverage mandated for this package, each with a ground-truth fixture:

- **T1 Concrete-shaped** (120 rows, slag/ash collinear, log-age
  strength, 1 missing, 1 outlier at 400, 1 exact duplicate):
  VIF slag=1040.35 / ash=1041.2 flagged; log1p(age) screen improves
  CV RMSE (33.54 → 32.57, +2.89%, adopted as sensitivity headline);
  conservation `121 = 120 + 1`; sensitivity checks present; event
  chain 36 events; VERIFY PASS.
- **T2 Null effect (否定/空结果）**: two arms from the same
  distribution → conclusion reads 未检测到…差异 (Welch t, Holm
  p=0.403, Cohen d=-0.267), no manufactured significance.
- **T3 Empty table**: header-only CSV still delivers `result.json`
  with status `partial` and named limits; exit 0.
- **T4 Substring trap**: columns `response` and `response_time` —
  regression target resolves to `response` exactly; planted effect
  detected (Holm p≈0, Cohen d=-7.47).
- **T5 Date-year provenance**: `year_provenance.years_seen =
  {2024:12, 2025:12, 2026:12}` taken only from the parsed
  `visit_date` column; trend direction 上升 with positive slope.
- **T6 Encoding corruption + SQLite + Chinese contract**: GB18030
  Chinese-header CSV and a SQLite database in one case; VERIFY PASS;
  13 Chinese contract fields （分析摘要/清洗数据/统计结果/组间比较/
  图表/报告/异常说明/结论/分析计划/事件日志/逐条回答/图表结论对应/
  不确定性汇总） all filled; SQL reconciliation log produced. (An
  empty-anomalies list initially counted as unfilled — fixed with an
  explicit NONE_DETECTED record; regression-covered by T6.)
- **T7 DAG step-failure recovery**: 14 rows × 12 predictors makes
  multi-predictor regression fail (`complete cases n=14 too few for
  10 predictors`); the DAG automatically recovers to a
  single-predictor regression on x0 (R²=0.993694), node status
  `recovered`, and both `node_failed` and `node_recovered` events
  are in the hash-chained log.
- **T8 Iris-shaped classification**: balanced accuracy 1.0
  (centroid, stratified 5-fold CV).
- **T9 Wine-shaped multiplicity**: 10 features, 1 true pair + noise;
  BH cuts raw-significant pairs 4 → 2 and the true f0~f1 pair
  survives.
- **T10 Tamper detection**: editing one value (400.0 → 40.0) in a
  delivered cleaned CSV makes `verify` FAIL on headline
  recomputation.
- **T11 Determinism**: rerunning T4 reproduces `result.json`
  byte-for-byte (73854 bytes both runs).

Final suite line: `SELFTEST: ALL PASS`.

## Boundaries

Normality selection remains a declared heuristic (|skew|≤1,
|excess kurtosis|≤2) with Jarque-Bera reported alongside; independence
detection covers repeated identifier keys, not unrecorded clustering.
Magnitude bands and strength grades are declared conventions, not
domain truths — raw-unit effect sizes and CIs always accompany them.
The log-transform screen covers right-skewed non-negative predictors
only. Chart-to-conclusion linking is variable matching from the same
dataset, not visual inspection. Classification/regression CV
estimates generalization within the supplied data only. The driver
verifies structure, arithmetic, and consistency; it does not judge
domain semantics (e.g. whether a design variable should be tested
across groups) — such comparisons are reported with statistics and
left to the reader. XLSX reading is a minimal stdlib parser (shared/
inline strings, numeric cells); heavily formatted workbooks with
formulas return cached values only where present.
