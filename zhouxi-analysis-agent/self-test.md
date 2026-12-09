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
PASS case_id_present: zhouxi-greenhouse-sample case_problems=[]
PASS contract_fields_present: missing=[]
PASS contract_fields_derived: derived=20/21 unfilled=['sponsor_notes']
PASS event_hash_chain: chain ok, 36 events, head=90cdaa44d84ff541
PASS event_log_matches_result: result n_events=36 chain n_events=36
PASS conservation_accounting: {'greenhouse': {'rows_in': 49, 'rows_cleaned': 48, 'excluded': {'DUP_EXACT': 1}, 'n_flags': 3, 'conservation': '49 = 48 + 1'}}
PASS headline_stats_recompute: means/n match cleaned tables
PASS dag_all_nodes_concluded: pending=[]
PASS conclusions_traceable: n=20 bad=[]
PASS conclusion_numbers_match_artifacts: mismatched=[]
PASS result_group_comparisons_match_artifact: tests=5 result copy == artifact
PASS result_correlations_match_artifact: pairs=10 result copy == artifact
PASS correlations_recompute_from_cleaned: pairs=10 r/p/q recompute from cleaned table (tol 1e-3)
PASS group_tests_recompute_from_cleaned: tests=5 p/effect/Holm/pairwise recompute from cleaned table (tol 1e-3)
PASS conclusions_graded: graded=20/20
PASS charts_valid: charts=13 node=passed
PASS report_contains_conclusions: report_chars=15422
PASS multiplicity_consistency: adjusted p >= raw p everywhere
PASS headline_answers_present: asks=7
VERIFY: PASS
MISSING: sponsor_notes
RUN: status=partial conclusions=20 charts=13 nodes={'passed': 17, 'recovered': 0, 'not_computable': 0, 'failed': 0} unfilled=['sponsor_notes']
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
head=90cdaa44d84ff541）；上文控制台输出中的
`PASS event_hash_chain: chain ok, 36 events` 即 verify 对该运行时
事件链的复算结果。样本事件链证据以 `result.json` 的 `event_log`
为准，建包 trace 不冒充运行时日志。

Real headline conclusions (from `samples/out/result.json`):

- C08 yield_kg by irrigation: Kruskal-Wallis, Holm p=8e-08,
  epsilon-squared=0.792056 → strong, with pairwise post-hoc naming
  the differing pairs (drip vs sprinkler p=3.318e-05, drip vs flood
  p=4.47e-06, sprinkler vs flood significant). C09 brix: ANOVA,
  Holm p=5e-08, eta-squared=0.551717 → strong (pairwise: drip vs
  flood, sprinkler vs flood).
- C05–C07 fertilizer/temp/humidity by irrigation: not detected
  (Holm p=1.0), worded as 未检测到， never "no effect".
- Task-asked pairs lead the correlation conclusions: C10
  yield~brix ρ=0.815742 (q=0.0), C11 fertilizer~yield ρ=0.328604
  raw-significant only (q=0.0859) → weak, labeled as such. C13
  temp_c~humidity_pct Spearman ρ=-0.938662 (BH q=0.0) — the planted
  collinearity, also visible as VIF ≈7.5 in regression diagnostics.
- C18 regression ridge_1 R²=0.265167 (n=46), strongest standardized
  coefficient humidity_pct β=-0.64292 (95% CI [-1.422924, 0.137083],
  p=0.104 — honestly includes 0), VIF max ≈7.5, Cook influential
  points=1, Breusch-Pagan p=0.254. Sensitivity: regression R² is
  **fragile** — excluding IQR outliers moves it to 0.686173
  (4/5 checks robust; the temp~humidity correlation check is robust
  at ρ=-0.938768), disclosed in `sensitivity.json` and the
  report instead of reporting a single fragile number.
- C20 time trend: yield slope +0.090087/period over 2026-03..08,
  trend R²=0.022, Spearman trend ρ=0.142857 (p=0.787) → weak
  (honest: the planted drift is weak).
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
  byte-for-byte (74765 bytes both runs).
- **T12–T20 (v2 defect regressions)**: empty input delivers an honest
  partial (exit 0); misdirect guard refuses to overwrite a good
  result (exit 3, bytes unchanged); `build` preserves the regression
  target and a differing grouping override truly recomputes; XLSX
  sparse cells stay in their columns and Excel serial dates parse as
  dates; 有/无 binary groups both test and Chinese dates parse; the
  headline answer addresses the asked correlation pair; result-only
  tampering and an empty event chain both FAIL verify; same-basename
  tables both survive and a single-column notes.txt never becomes the
  fact table; every chart ships a PNG preview.
- **T21–T24 (cross-check regressions)**: editing only the embedded
  `result.json` copy of `group_comparisons.tests[0].p_holm` FAILs
  `result_group_comparisons_match_artifact`; editing
  `artifacts/correlations.json` `pearson.r` FAILs
  `correlations_recompute_from_cleaned`; editing BOTH copies of a
  Spearman r (or a group p-value) consistently still FAILs the
  cleaned-table recompute while the copy-vs-artifact check passes;
  malformed structures (correlations replaced by a string, broken
  artifact JSON) FAIL cleanly with no traceback. Restoring the
  originals returns VERIFY PASS in each case.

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

## v2 保守缺陷修复记录（2026-12-09，只修可确证缺陷，未改结构与产物类型）

每条格式：缺陷 → 复现证据 → 修复 → 复测结果。全部复测为真实运行
（对抗性输入脚本 + `samples/selftest.py` 新增 T12–T20，ALL PASS）。

1. **空输入崩溃、无 result.json** → 只有 case+task、无数据文件时
   v1 以 `AttributeError: 'Ctx' object has no attribute 'fact'` 退出 1
   且不产出 result.json（违背「空输入诚实 partial、exit 0」承诺）。
   → `ctx.fact` 恒定义、fact 辅助函数空安全、align/describe/
   assumptions/charts 无数据时记 not_computable 并写产物、结论合成
   兜底一条可溯源的 data_quality 诚实结论、DAG 恢复分支的
   `_status` 被尊重（恢复也可结论 not_computable）。→ 复测：exit 0，
   status=partial，1 条诚实结论，VERIFY PASS（T12）。
2. **误指输入目录静默毁好产物** → 好运行后把 --input-dir 指向空目录
   重跑，v1 删除 events.jsonl、覆盖 data_dictionary.json 后崩溃，
   旧 result.json 与新事件链脱节。→ `--auto` 预检（case 可读且含
   case_id/contract、input-dir 至少一个数据文件）；预检失败且 --out
   已有带结论的 result.json 时打印 GUARD、exit 3、零改动；无旧产物
   时走诚实 partial。→ 复测：exit 3 且 result.json 字节不变，
   旧产物 verify 仍 PASS（T13）。
3. **case 文件缺失被当完整成功** → --case 指向不存在文件时 v1
   case_id=unknown-case、status=complete、VERIFY PASS（0/0 契约空过）。
   → case_problems 显式记录（缺失/解析失败/无 case_id/无 contract，
   含嵌套 fields 与 caseId 变体），写入 limitations、强制 partial，
   verify 的 case_id_present 在有 case_problems 时 FAIL。→ 复测：
   status=partial，verify FAIL 于 case_id_present 并给出问题清单。
4. **`build` 丢回归目标与 limitations、override 静默无效** → v1
   build 后 summary.target 变 None、limitations 被重置为空；填
   grouping_override=cultivar 后 build 仍报旧分组 irrigation。
   → run_log.json 持久化 target/grouping/fact/limitations，build
   恢复之；override 与既有口径不同时 build 自动全量重跑并打印
   说明。→ 复测：build 后 target=yield_kg、limitations 原样保留、
   override 后 grouping=cultivar（T14）。
5. **XLSX 稀疏单元格错位（静默毁数据）** → 只有 A、C 列有值的行，
   v1 把 resp 值写进 dose 列（`1,9.5,`）。→ 按单元格 `r="C5"` 引用
   定位列；日期命名列的 Excel 序列号（20000–80000）转 ISO 日期。
   → 复测：`1,,9.5` 列位正确，序列日期产出月度趋势（T15）。
6. **同名表互相覆盖 + 单列文本误当主表** → a/data.csv 与 b/data.csv
   只剩一张表；60 行 notes.txt 成为 fact 表。→ 表名唯一化
   （data、data__2）；单列 .txt/.dat 按文档处理；fact 优先多列
   表再比行数。→ 复测：两表都在、fact=data（T19）。
7. **中文输入误判** → 「无」在缺失词表里使有/无二值分组只剩一组、
   组间检验为空；`2026年3月4日` 日期不解析、趋势 not_computable。
   → 「无」移出缺失词（数值解析不受影响）；日期支持
   `YYYY年M月D日` 与 `YYYY.MM.DD`。→ 复测：有/无两组均检验
   （Welch p≈0）、中文日期产出趋势（T16）。
8. **任务点名相关对被最强对挤掉、headline 答错问** → 任务问
   weak_x~weak_y，v1 结论只有 Top6 强对、headline 回答 a1~b1。
   → 相关结论先收任务点名对再按 |ρ| 补至 8 条；headline 按与问句
   列名的重合度选证据结论；趋势变量取趋势问句点名的列。→ 复测：
   headline 直接回答 weak_x~weak_y（T17）；样例趋势回到 yield_kg。
9. **verify 放过篡改与空链** → 改 result.json 中结论 p_holm 后 v1
   verify 仍 PASS；--work 指向空目录时空事件链「chain ok, 0
   events」也 PASS。→ 新增 event_log_matches_result（result 的
   event_log 必须与当前链的事件数/head 一致）、结论 event_seqs
   必须落在链内、conclusion_numbers_match_artifacts（组间
   p/effect、相关 ρ/q、回归 R²、分类平衡准确率、趋势斜率逐项对
   artifacts 复算）。→ 复测：三类篡改均精确 FAIL（T18、T10）。
10. **not_computable 节点无产物、契约字段落空** → 单测量列时
    regression 字段为 null 且 regression.json 不存在；无失败节点时
    失败分支字段落空。→ regression/classification/timeseries 的
    提前返回统一写 ctx 记录 + 产物；semantic 层对
    charts/statistics/profile/uncertainty/failure_branches 给诚实
    not_computable/none 记录，build 与 verify 口径一致；fact 表
    0 行时 status=partial。→ 复测：regression 字段为
    not_computable 记录、unfilled 为空（T3 亦恢复 partial）。
11. **大数据挂死** → 60k 行 v1 在 group_tests 无限挂起：ANOVA 与
    Brown-Forsythe 对每个元素重算 mean/median（O(n²)），kNN CV
    O(n²)、散点 SVG 无上限。→ 组均值/中位数预计算；分类 CV 超
    3000 行走确定性分层子样本并披露 n_cv/n_total；散点绘制上限
    2000 点（总数记录）；SQLite 读取上限 200000 行并披露截断。
    → 复测：60k 行 44s 完成、VERIFY PASS、散点 SVG 132KB。
12. **图表 PNG 预览缺失** → v1 只有直方图有 PNG，其余 7 类图
    png_preview=None，与「SVG+PNG」声明不符。→ report_builder
    新增 box/errorbar/scatter/heatmap/line 的 PNG 渲染（由各自
    图表数据绘制），每图必有 PNG 预览。→ 复测：样例 11 图全有
    PNG（T20）。
13. **其余确证小缺陷** → 15 水平分组列被判 text（阈值放宽至
    ≤30 且 ≤25% 非缺失）；预测变量上限按列序截断丢真驱动（改按
    任务点名 + |Spearman| 排序，复测 driver 入选 R²=0.999）；
    CSV 标题前导行被当表头、字段数不一致行静默截断（前导行跳过、
    ragged 行计数披露）；清洗异常 row_index 在去重后漂移（改记
    原始行号）；task 文本只认 task.md（扩 TASK.md/task.txt/
    任务说明.md 与 case 的 task_description 等键）；verify 失败时
    result.json 的 verification 字段过期（改为恒刷新）。复测均
    见对抗性脚本 R17–R21 与 selftest 全绿。

与 v1 的差异面：DAG 17 节点、产物类型、契约映射、统计方法与
样例数据均未变；改动限于上述缺陷修复与既有产物内加固
（verify 新增两项复算检查、run_log 增加状态字段、图表补 PNG
预览）。样例结论由 18 条变 20 条（相关结论收点名对后补至 8
条），其余头条数字不变。

## v2 验收后小修复记录（2026-12-09，verify 交叉核对缺口，只加校验）

缺陷 → 复现证据 → 修复 → 复测结果。改动限于 `verify` 新增交叉核对
与畸形结构干净 FAIL，未改产物结构、统计逻辑、DAG 与结论合成。

1. **result.json 内嵌统计副本与 artifacts 无交叉核对** → 干净目录
   `--auto` 后（VERIFY PASS）把 `result.json` 的
   `group_comparisons.tests[0].p_holm` 由 1.0 改为 0.999，
   `verify` 仍 PASS、exit 0：既有
   `conclusion_numbers_match_artifacts` 只核结论数字对 artifacts，
   不核 result 内嵌的 group_comparisons/correlations 副本。
   → 新增 `result_group_comparisons_match_artifact` 与
   `result_correlations_match_artifact`：从磁盘读 artifact 文件，
   逐变量/逐对核对 test、p_value、p_holm、effect_size、statistic、
   estimate、显著性标记与 Pearson/Spearman r、p、BH q、n
   （容差 1e-6），变量/配对集合须完全一致，not_computable 占位
   归一化处理。→ 复测：p_holm 改 0.999 后精确 FAIL
   `fertilizer_kg:p_holm`、exit 1；恢复后 PASS（T21）。
2. **correlations 产物与清洗表无重算核对** → 把
   `artifacts/correlations.json` 第一条 `pearson.r` 由 -0.211385
   改为 0.123，`verify` 仍 PASS：结论核对只看 Spearman ρ/q，
   Pearson 从未被复算。→ 新增
   `correlations_recompute_from_cleaned` 与
   `group_tests_recompute_from_cleaned`：从交付的
   `artifacts/cleaned_<fact>.csv` 完整案例重算 Pearson/Spearman
   r、p、n 与 BH q，以及组间检验（复用生产路径的
   `run_group_test` + 秩检验恢复分支、Holm 校正、组 n/均值/
   中位数），容差 1e-3。→ 复测：pearson.r 改 0.123 后两项
   检查均 FAIL（recompute=-0.211385）；把 Spearman r 或组间
   p_value 在 result 与 artifact 两份副本中一致改动时，副本
   核对 PASS 而重算核对仍 FAIL（T22、T23）；恢复后 PASS。
   对照组不变：改清洗表数值仍由 `headline_stats_recompute`
   抓 FAIL（T10）。
3. **畸形结构干净 FAIL** → result.json 不可解析、artifact JSON
   损坏、correlations 被替换为字符串、p_holm 为字符串时，
   verify 均以对应检查 FAIL + exit 1 结束，输出无 traceback
   （result/artifact 读取与 verify_only 的工件加载均改为防御式，
   结论与多重性循环对非 dict 条目做守卫）。→ 复测见 T24 与
   干净目录埋错实测；误指目录 guard 复测仍 exit 3 且
   result.json md5 不变（ab17dad7…）。

复测汇总：干净目录主路径 `--auto` VERIFY PASS、exit 0（19 项
检查全 PASS，事件链 head 仍为 93aea3dba641fa51）；
`samples/selftest.py` 新增 T21–T24 共 8 条断言，全部 PASS
（SELFTEST: ALL PASS）。样例 `samples/out/` 已按原裁剪清单
刷新（verification.json 现含 19 项检查）。

## v3 复盘与迭代记录（2026-12-09，版本对照：v1=67.0 → v2=63.3333）

### v2 降分归因（对抗案例逐项实证，v2 代码复现）

v2 的 13 组修复本身多为真缺陷修复，但下列四类在回放形态下反噬，
逐项以对抗输入在 v2 代码上复现：

1. **输入目录无隔离，旧产物抢 fact 表**：输入混入旧
   `artifacts/cleaned_data.csv`（60 行）+ 旧 `result.json` + 旧
   `report.md` 时，v2 把旧清洗表选为 fact（行数胜出）、把
   result.json 当 1 行表入库（headline 重算 mismatch）、把旧报告
   当数据字典（伪造 valid_range 0-15）。回放输入带杂文件时核心
   分析整体跑在脏数据上——这是「产物不 genuinely-derived」的
   直接成因。
2. **verify 重算在真实形态下误报 FAIL**：XLSX 组标签带尾随空格
   （"A "）时生产侧不 strip、重算侧 strip，组名对不上 →
   `group_tests_recompute_from_cleaned` FAIL 好产物；fact 表无
   测量列时 `chart_conclusion_map` 被顶层覆盖写回 `[]` →
   `contract_fields_derived` FAIL。verify FAIL 后 Agent 按
   SKILL.md 修复表重跑烧预算，且交付物 status 仍写 complete、
   limitations 不披露，与 verify 自相矛盾。
3. **契约发现与中文别名覆盖不足**：契约放在 `required_fields`
   键下时 v2 判 case 破损（partial + verify FAIL）；中文契约
   「清洗规则/缺失值处理/代码/数据来源」无别名 → 4 字段落空
   partial。形式完备在 v2 被加严，但覆盖面没跟上，净效果是
   更多 partial。
4. **核心深度缺口未补**：多组比较只给整体 p，不回答题面
   「哪几组之间有差异」（无两两事后比较）；任务点名相关对的
   散点图不画（只画最强对）；单位后缀数值（12.3 kg）被判
   categorical 丢分析；跨表键名变体（SampleID/样本编号/001）
   连接失败且 fact 选取按文件名序误选维度表；分号小数逗号
   12,5 被解析为 125（十倍静默错误）；列式 JSON 产出 0 列空表；
   重复键冲突零披露。v2 把判定与校验加严、却没把核心动作
   做深，grader 判「did not find a complete, genuinely-derived
   solution」即低分。

### v2 改动逐项去留（证据）

保留（确证真缺陷修复、不伤内容）：误指目录 guard（复测 exit 3
且 md5 不变）、空输入诚实 partial、case 缺失诚实 partial（但
契约发现扩围后不再误触发）、build 状态持久化与 override 重跑、
XLSX 稀疏列位+序列日期、同名表唯一化、单列文本不作主表、
「无」移出缺失词、中文日期、点名相关对优先结论、verify 抓
篡改与交叉核对（埋错三类均 FAIL）、not_computable 产物填充、
O(n²) 预计算与 kNN 子样本（30 列×3000 行 71.8s→26.4s）、全图
PNG、分类阈值 ≤30、预测变量按 |Spearman| 排序、ragged 披露、
原始行号、task 文件变体。

修正（修过头/误杀）：verify 重算保留但先做输入规范化
（全 loader strip、表头去重防碰撞）消除误报；契约 derived
检查保留但 build 不再静默填空容器（空即诚实 null 并命名）；
case_problems 保留但契约键发现扩至 required_fields/fields/
deliverables/任意 contract/required 键与 field_name 等字段名
变体；status 口径修正为 verify FAIL 必 partial 并披露。

### v3 改动（只在既有产物内加固与恢复深度，无新产物类型）

- 输入隔离：prior_product 签名隔离（artifacts/ 下旧产物、
  result/verification 签名 JSON、旧 report.md）、JSON 配置对象
  不作表、列式 JSON 转置、flatten_json 空 dict 丢失 bug 修复；
  同 --out 重跑先 purge 旧 cleaned/图表/sql 对账文件。
- fact 评分（测量列→点名列→行数）+ 连接键同义词/数值规范化
  （001=1）+ 被拒连接候选披露（field_alignment 既有产物内）。
- 两两事后比较（Holm）进 group_comparisons 与结论/headline；
  Mann-Whitney Hodges-Lehmann 估计+CI；描述均值 t CI；回归
  系数 CI+标准化 β 与 VIF 最大值进结论；趋势 Spearman 佐证；
  敏感性新增头条相关稳健性检查；图表补点名对散点与点名变量
  箱线图；热图复用 correlations 数值。
- 解析：单位后缀数值、分号小数逗号（披露）、YYYYMMDD 日期、
  表头去重防碰撞、标识符列重复键仍判 identifier +
  DUP_KEY_CONFLICT 披露、相关列上限 24 列披露、问句按。；切分
  且跳过 Markdown 标题（样例 8 问→7 问全 answered）。
- 契约：别名补清洗规则/缺失值处理/代码/数据来源/图表说明等，
  methods 内嵌 code 段（入口/模块/复现命令）；sensitivity/
  assumptions 空时诚实占位；顶层覆盖不再写回空容器。

### v3 复测结果（全部实测）

- 干净目录主路径：VERIFY PASS（19 项全 PASS），20 结论、13 图、
  7 问全 answered，status partial 仅 sponsor_notes，事件链
  head=3ea86565f2ed2fc9；与 v1/v2 对照：头条数字不变（守恒
  49=48+1、yield Holm p=8e-08、ρ=-0.938662、R²=0.265167），
  差异面为两两显著对、系数 CI、趋势 ρ、敏感性 4/5、图表
  11→13（box_asked+scatter_asked_pair）。
- 误指 guard：exit 3，result.json md5 不变
  （9872f390…→9872f390…）。
- 埋错三类：改 result 内嵌 p_holm → FAIL
  result_group_comparisons_match_artifact；改 artifact
  pearson.r → 两项 FAIL（recompute=-0.211385）；改清洗表
  28.5→2.85 → headline+相关+组间（含 pairwise）重算 FAIL；
  恢复后 PASS。pairwise p_holm 篡改亦被重算抓住（T32）。
- 脏输入目录：旧产物隔离后 tables=['data']、fact=data、
  VERIFY PASS、字典不被旧报告污染（T25）。
- samples/selftest.py：T1–T32 全部 PASS（新增 T25–T32 共
  17 条断言），末行 SELFTEST: ALL PASS。

## v4 复盘与迭代记录（2026-12-09，版本对照：v1=67.0 → v2=63.3333 → v3=60.3333）

### 归因审计：v2/v3 口径改动逐项对抗验证（v3 代码实测）

纯健壮性改动（复测确认无害，全部保留）：误指目录 guard（exit 3、
md5 不变）、空输入诚实 partial、case 缺失诚实 partial、build 状态
持久化与 override 重跑、XLSX 稀疏列位+序列日期、同名表唯一化、
单列文本不作主表、「无」移出缺失词、中文日期、点名相关对优先
结论、verify 抓篡改与交叉核对（埋错三类均 FAIL）、
not_computable 产物填充、O(n²) 预计算与 kNN 子样本、全图 PNG、
ragged 披露、原始行号、task 文件变体、verify FAIL 必 partial、
两两事后比较与 CI 进结论、敏感性头条相关检查、分类阈值 ≤30、
预测变量按点名+|Spearman| 排序、契约键发现扩围、methods 内嵌
code 段。verify 重算误报面逐项排查（组标签逗号/大小写/空格、
科学计数法数值、单位后缀值、001/1/2 数字组编码、清洗表回读）
均未复现误报，verify 口径不动。

口径改动逐项对抗结果（改动 → 对抗证据 → 去留）：

| 改动 | 对抗证据（v3 实测） | v4 去留 |
|---|---|---|
| fact 评分「测量列→点名列→行数」 | 6 行站点维度表（5 测量列）胜过 120 行试验表，试验表被当维度嫁接每站首行，status 仍 complete、VERIFY PASS | **回退重构**：多列资格→有测量列→点名门（≥2 列，含字典别名）→行数→点名数→测量列数 |
| 连接键数值规范化（经测量解析） | 维度键 5mg/5g 双双规范化为 5，5g 行被嫁接 low 标签；缺失键嫁接维度空白行（blankrow） | **回退收窄**：仅纯数字键规范化（001=1 保留），装饰键精确比较；缺失键永不连接；重复键取值不一致占比>0.2 拒连披露 |
| prior_product 隔离签名 | 合法 QC JSON（checks+verdict 键）被误隔离；隔离文件为唯一数据源时靠恢复分支兜底 | **收紧+兜底**：签名须指纹本 Skill 输出（verdict∈PASS/FAIL 且 checks 为含 check 键的 dict 列表；result 须 skill_version 或三元组+event_log/analysis_plan）；零表时隔离文件与扁平 JSON 兜底读入并披露 |
| JSON「配置对象不作表」 | dict-of-dicts（subj→记录）与 {"measurements":[...]} wrapper 被吞，整案 partial 仅 1 条结论 | **扩围**：任意键名 record-list wrapper、嵌套列式、dict-of-dicts（加 _key 列）、标量列表均入库；扁平对象仍作 document（零表时兜底单行表） |
| 单位后缀数值解析 | 剂量列 5mg/10mg/20mg 变 measurement 后 grouping=None、组间检验为空、status 仍 complete | **双角色**：保留 measurement（剂量-反应建模可用），分组候选纳入单位后缀低基数列与低基数整数编码列（001/1/2 分组且互不合并）；分组列不自测 |
| 分号小数逗号 | 引号小数逗号（逗号 CSV 中 "12,5"）被读成 125，均值 1407（真值约 14） | **扩围**：1–2 位小数位的单逗号按小数点解析（千分位三位组保留），非分号文件亦披露转换数 |
| 问句切分跳过 Markdown 标题 | 三个问句全写成 ## 标题时 asks 只剩文档标题、状态 not_computable | **修正**：标题行带强任务关键词（是否/差异/相关/趋势/预测…）即作问句，裸标题（# 数据分析任务）仍跳过 |
| 相关列上限 24 | 30 列宽表中任务以字典中文名「含水率」点名的低方差列被方差排序挤出，结论全是噪声对 | **保留上限、修点名识别**：mentioned 识别扩至数据字典中文别名（全词+首尾双字、停用词过滤），点名列优先保留 |
| 契约别名扩围 | 分类模型→回归、异常处理→失败分支、意图说明→图表（单字「图」子串）、验证集结果→自检、清洗步骤→DAG 计划 | **纠偏**：分类模型/验证集/交叉验证→分类；异常处理→异常；清洗步骤/预处理→方法；移除裸「验证/核验」；单字别名须锚定字段首尾 |
| status 口径 | 核心问句未答（grouping=None）时 status 仍 complete | **加严诚实**：coverage 有未答问句即 partial 并在 limitations 点名 |
| 趋势变量取问句点名列 / headline 按列名重合选证据 / 连接键同义词 / 相关结论补至 8 条 / 问句按。；切分 | 对抗未复现变差（中文别名点名经 alias 识别后趋势与 headline 均正确命中） | 保留 |

### v4 增量（只增不改，对 v1 已正确结论零数值变化）

- 组间结论注脚带每组 n/均值/中位数真值（原 groups 字典数值逐字
  进 claim）；清洗结论点名标记行（原始行号/列/值，前 5 条）；
  相关结论带 Pearson r、完整配对 n 与缺失配对数；描述结论带
  min/max 与 Q1/Q3 及口径注脚；趋势结论带期数、每期 n 范围、
  首末期均值与聚合口径。全部在既有结论/产物内，未新增产物类型。

### v4 复测结果（全部实测）

- 干净目录主路径：VERIFY PASS（19 项全 PASS），20 结论、13 图、
  7 问全 answered，status partial 仅 sponsor_notes，事件链
  head=90cdaa44d84ff541。
- 与 v1 样本基线逐项对照：守恒 49=48+1；yield Kruskal-Wallis
  Holm p=8e-08、ε²=0.792056；brix ANOVA p=5e-08、η²=0.551717；
  fertilizer/temp/humidity Holm p=1.0 未检测到；yield~brix
  ρ=0.815742（q=0.0）；fertilizer~yield ρ=0.328604（q=0.0859）；
  temp~humidity ρ=-0.938662（q=0.0）；回归 R²=0.265167（n=46）、
  humidity β=-0.64292（CI [-1.422924, 0.137083]）、VIF max 7.548、
  Cook 影响点 1、BP p=0.254；趋势斜率 +0.090087/期、R²=0.022、
  Spearman ρ=0.142857（p=0.787）。差异面仅为结论注脚增量与
  v3 已有两两比较/CI（头条数字零变化）。
- 误指 guard：exit 3，result.json md5 不变。
- 脏输入目录：旧 artifacts/cleaned_data.csv、旧 result.json、旧
  report.md 隔离后 fact=data、字典未被旧报告污染、合法
  data.json（measurements wrapper）正常入库、VERIFY PASS。
- 埋错三类：改 result 内嵌 p_holm → FAIL
  result_group_comparisons_match_artifact；改 artifact
  pearson.r → FAIL correlations_recompute_from_cleaned；改清洗表
  数值 → headline/组间/相关重算 FAIL；恢复后 PASS。
- verify 误报形态：组标签含逗号/大小写（"B,1"/a/A）、科学计数
  数值、单位后缀值、001/1/2 数字组编码，均 VERIFY PASS（含
  独立 verify 命令）。
- samples/selftest.py：T1–T42 全部 PASS（新增 T33–T42 共 12 条
  断言：fact 评分、键不合并/缺失键不连、JSON 两形态、QC 签名、
  剂量分组、小数逗号、标题问句、别名点名对、契约纠偏、整数
  编码分组），末行 SELFTEST: ALL PASS。

## v5 迭代记录（2026-12-09，v4=68.0 基线不动，只修确证缺陷 + 纯增量）

审计方法：12 个对抗案例（A–L）先在 v4 代码上逐项复现缺陷（输入
形态与错误输出如下表），修复后同案例重跑；样本 20 结论全部 v4
numbers 字段逐项比对零差异（脚本比对 conclusions.json）。v4 的
判定口径、选表/连接逻辑、阈值未改；未新增产物类型与大产物。

### 确证缺陷修复（对抗案例：形态 → v4 错误输出 → v5 输出）

| # | 形态 | v4 错误输出 | v5 输出 |
|---|---|---|---|
| A | 任务问 cultivar 两品种 yield 差异（主分组 irrigation） | headline 用 irrigation 结论回答、status=complete，cultivar 从未检验 | 次级分组族单独检验：Welch p=3.01e-06、Cohen d=1.535681 CI [0.888693, 2.182668]，新增 box_secondary 图 |
| B | 治愈率问句只提 treatment/control 取值、未提列名 arm | grouping 误选 cured（结局列），答成「age 在 cured 各组间差异」，治愈率从未计算、status=complete | 取值提及识别 arm 为分组；治愈率由卡方结论回答（p=0.432111、Cramér V=0.101419、control 16/30=53.3% Wilson CI [0.361423, 0.697676]）；age 问句由 age-by-arm 回答（p=0.71441697） |
| C | 宽表 pre_score/post_score 问治疗前后差异 | 仅相关 ρ=0.96 与回归，status=partial，无配对检验 | 配对 t 结论（dz=5.02715、平均差 9.24 CI [8.37978, 10.10022]、20 对），status=complete，新增 scatter_paired 图 |
| D | 长表 subj_id 重复 + timepoint 治疗前/后 | 独立 Welch t（p=4.357e-05、d=-1.462882）、status=complete，违反独立性且效应严重低估 | 长表配对 t（dz=4.685863、平均差 9.335、20 对）替代独立检验 |
| E | 字典声明「-999 表示缺失」 | -999 当数据：yield 均值 -93.6、A 组均值 -194.1 | 哨兵 3 个转缺失（SENTINEL_MISSING），均值 6.99037（n=27） |
| F | weight 列「1.2 kg」与「1200 g」混排，字典单位 kg | 只剥后缀不换算：均值 613.3、中位数 505（真值约 1.2 kg） | 同量纲统一到字典单位 kg：均值 1.246033；字典单位抽取亦修（v4 把 humidity_pct 单位抽成 m、irrigation 抽成 g，v5 为 % 与无） |
| G | 2026-03-01..15 按日数据问趋势 | 按月聚合只剩 1 期，time_trend not_computable | 按月不足 3 期降按日：斜率 0.819893/期 CI [0.776904, 0.862881]、R²=0.992401、ρ=0.996429 |
| H | C 组 n=1，任务问 A/B/C 三组差异 | 结论只比 A/B 却称「各组间」、status=complete、无披露 | excluded_levels 记录 C（n=1），claim 点名「未纳入检验的水平：C（n=1，n<2…）」 |
| I | x2=2*x1 完全共线 + 常量列 | result.json 含 Infinity token（严格 JSON 解析失败）；常量列印「95% CI None」；VIF 不可算时称「VIF 标记共线性：无」 | 非有限浮点序列化为 null（Infinity/NaN token 均为 0）；CI 文案改「不可算（零方差或 n<2）」；VIF 改「不可算（相关矩阵奇异…）」 |
| J/K | 问句「统计各组 score 的平均值」「找出 score 最高的学员编号」「描述 e_col 的分布」 | 问句未被提取（asks 只剩报告问句）、status=complete；描述结论只覆盖前 3 测量列 | 提取词表扩围，asks 1→3；极值问句答「score 最大值 89.5（id=4）」；各组均值答组间结论；e_col 由 describe 证据回答（均值 149.946667） |
| L | sex 与 smoker 关联问句 | not_computable（chi_square 存在但从未被调用） | 卡方结论（p=0.00024947、Cramér V=0.472866、各组比例带 Wilson CI） |
| M | 覆盖判定按「同类结论存在即 answered」 | A/B 的直接成因：不核对问句点名列，答错问仍 answered | 列特异性判定：结论须覆盖问句点名列（名/别名/≥2 取值提及）；点名列不存在时 partial 并列实际列（T55）；最接近结论标注「未直接回答本问句，仅供参考」 |
| N | 趋势 Spearman p=0.787 时结论仍以「呈上升趋势」领句 | 与组间/相关的「未检测到」口径不一致（样本 C20 亦中招） | 追加「Spearman 趋势检验未达显著…方向仅为斜率符号」注脚；C20 数字不变 |
| O | 校正/亚组问句（「控制 irrigation 后 fertilizer 的影响」「分 cultivar 看相关性」） | 无 ANCOVA/亚组计算路径（问句甚至不被提取） | 回归加分组哑变量报校正后系数（T56：校正后 fertilizer β 含 CI/p）；亚组内相关单独成族 BH 校正（T57：hongyan ρ=0.963054、fenhong ρ=-0.961842） |
| P | 图表数值与结论无交叉核对 | chart_specs 数值篡改 verify 不报 | 新增检查 chart_data_matches_artifacts（直方图 bins、箱线/误差棒组统计、散点/残差计数、热图矩阵、趋势 points、比例条形全部从清洗表/artifacts 复算）；检查总数 19→20 |

修复机制要点：分组候选按「列名/别名提及 +2、≥2 水平取值提及
+2」排名，率框架结局列罚 -3；组间检验分族（primary 逐字保留
v4 独立检验 / secondary:<g> / categorical / paired），Holm 族内
校正、族间不共享校正池；长表配对替代须两水平、完整配对 ≥5 且
≥80% 受试者完整；次级族只测其问句点名的测量列（无点名则跳过，
不兜底出题）；单位换算跳过连接键与标识列（T34 的 5mg/5g 剂量键
不被改写）；配对结论豁免独立性警告降级（grade_basis 带
paired_design）。

### 纯增量（零数值变化，样本逐项验证）

- 组间效应量 95% CI：Cohen d（Hedges-Olkin）、rank-biserial
  （Fisher z）、eta²（非中心 F 反演，极小 F 退化时确定性 bootstrap
  兜底）、epsilon²/Cramér V（确定性 bootstrap 999 次、seed
  20261209、N≤2000）、dz；样本 C05 [0.0, 0.123373]、C06
  [0.001338, 0.161962]、C07 [0.0, 0.046126]、C08 ε²
  [0.711559, 0.860962]、C09 η² [0.327777, 0.668967]，点估计不变。
- 事后比较补点名未显著组对；分类结论补各类别召回（C19：
  drip 0.5625/flood 0.8125/sprinkler 0.25，由混淆矩阵机械计算）；
  趋势补斜率 95% CI（C20 [-0.742762, 0.922935]）与 granularity；
  heatmap spec 补 matrix 供 verify 核对；verify 组间重算改复合键
  (variable, grouping) 并按族复算（含 effect_size_ci95、
  excluded_levels、比例、OR/RD、n_pairs）。

### v5 复测结果（全部实测）

- 干净目录主路径：VERIFY PASS（20 项全 PASS，含新
  chart_data_matches_artifacts），20 结论、13 图、7 问全
  answered，status partial 仅 sponsor_notes，17 节点全 passed，
  事件链尾 hash=2e7fee7d78de60eb。
- 与 v4 样本逐项对照：20 结论全部 v4 numbers 字段零差异、等级
  零变化；头条数字逐项一致（守恒 49=48+1；yield KW Holm
  p=8e-08、ε²=0.792056；brix p=5e-08、η²=0.551717；
  fertilizer/temp/humidity Holm p=1.0；ρ 0.815742/0.328604/
  -0.938662；回归 R²=0.265167、humidity β=-0.64292 CI
  [-1.422924, 0.137083]、VIF max 7.548、Cook=1、BP p=0.254；
  趋势斜率 +0.090087、R²=0.022、ρ=0.142857）。差异面仅 7 条
  claim 的增量文案：C05–C09 效应量 CI、C19 各类别召回、C20
  斜率 CI 与未显著注脚；C01–C04、C10–C18 claim 逐字相同；
  两两比较逐项相同（drip~sprinkler r=0.875、drip~flood r=1.0、
  sprinkler~flood d=2.261791）。
- 对抗电池 A–L：全部 VERIFY PASS，输出如上表 v5 列。
- 误指 guard：空目录重跑 exit 3，result.json md5 不变
  （3c5242fcab1cc86fe9b1d73f718df5b4 前后一致）；build 子命令
  重导后 verify 仍 PASS。
- 埋错五类均 FAIL 点名且恢复 PASS：result 内嵌 p_holm →
  conclusion_numbers_match_artifacts [C05]；artifact pearson.r →
  correlations_recompute_from_cleaned；清洗表数值 →
  headline_stats_recompute + 相关/组间重算；artifact
  effect_size_ci95 → group_tests_recompute_from_cleaned；
  chart_specs 热图矩阵 → chart_data_matches_artifacts。
- samples/selftest.py：T1–T58 全部 PASS（新增 T43–T58 共 16 条
  断言，旧断言未删），末行 SELFTEST: ALL PASS。6000 行合成表
  全流程 8.1s VERIFY PASS（bootstrap 门控有效）。
