---
name: zhouxi-result-interpretation
description: Interpret a finished experiment by reconciliation, not narration — every reported statistic is recomputed from raw rows and judged MATCH/MISMATCH under rounding-aware tolerance; effects are estimated nonparametric-first (Hodges-Lehmann shift, Cliff's delta, Mann-Whitney permutation p, seeded bootstrap CI, Welch/Hedges cross-check); anomalies are detected by Grubbs/Dixon-Q/MAD-z and judged by leave-one-out influence (does removing the point flip the verdict or move the shift >25%), each with a keep/exclude conclusion and computed sensitivity; non-significant results go through TOST equivalence against a stated SESOI so "evidence of no meaningful effect" is separated from "inconclusive, underpowered" with a required-n; and claim strength is capped by a design gate (randomization, concurrent control, replication, blinding) that lints causal wording ("导致/证明/cause/prove") and downgrades overclaims. Outputs the five required sections （结果趋势/异常点/可能原因/复核步骤/后续实验建议） plus 实验方案/依据与风险/确认项， with every record carrying a conclusion and every number recomputable. Use whenever a task asks to interpret experiment results, analyze anomalies/outliers, check reported statistics, explain deviations, or decide what to recheck or rerun （实验结果解释/异常分析/结果判读/复算对账）.
---

# 实验结果解释与异常分析 — 对账管线 (zhouxi)

## 主路径（先跑这一条命令）

```bash
mkdir -p /app/work /app/output
python3 /skills/weekly-skill/scripts/reconcile_interpret.py auto --case /input/case.json --task /input/task.md --input-dir /input --out /app/output --work /app/work
```

`--auto` 立即写出契约齐全的临时完整产物集（`result.json` 含 `case_id` 与全部 `output_contract` 字段、`reconciliation-ledger.json`、`influence-table.csv`、`interpretation-report.md`），状态诚实标注 `partial` 并打印 `MISSING:` 清单。随后你只需：

1. 读材料，把数据整理为 `/app/work/data.csv`（列：`condition,replicate,value,batch,order,source_ref`；值按原文记录，不换算单位、不删行，缺失留空），或确认 `--input-dir` 中已有可解析的 csv/tsv。
2. 只填**一个扁平文件** `/app/work/agent_notes.json`（模板见 `templates/agent_notes.template.json`）：对照组名、设计事实（随机化/盲法）、SESOI、材料中报告的统计量、你的结论草稿句、每个异常点的原因候选与复核动作。
3. 组装并自检：

```bash
python3 /skills/weekly-skill/scripts/reconcile_interpret.py build --case /input/case.json --task /input/task.md --input-dir /input --out /app/output --work /app/work --notes /app/work/agent_notes.json
python3 /skills/weekly-skill/scripts/reconcile_interpret.py verify --out /app/output --case /input/case.json
```

`build` 打印 `MISSING:` 即自检未过项（逐项补 agent_notes 后重跑）；`verify` 输出 `VERIFY: PASS` 方可交付。只要 `result.json` 已写出，`auto/build` 退出码恒为 0；仅 `verify` FAIL 时非零。误指 `--input-dir`（case 不可读或 case_id 与已有完整结果不一致）时脚本拒绝覆盖已有好产物并打印 `GUARD:`。

## 方法（脚本真算，Agent 不手算数字）

1. **对账（reconciliation）**：材料报告的每个均值/中位数/SD/n/p 值/效应量都从原始行复算，按"报告小数位舍入容差 + 0.5% 相对容差"（p 值另加 0.01 置换/参数法差容差，写明）判 `MATCH / MISMATCH / NOT_RECOMPUTABLE`，每条带结论。`MISMATCH` 的报告值一律以复算为准并生成回查步骤。
2. **效应（非参数优先）**：Hodges-Lehmann 位移 + Cliff's δ + Mann-Whitney 置换 p（组合数 ≤20 万精确枚举，否则种子 Monte Carlo 20000 次）+ 自助 95% CI（种子 20261209，可复现）；Welch t 与 Hedges g 作交叉核对。判据：p<0.05 且 CI 不跨 0 → `EFFECT_SUPPORTED`；p<0.05 但 CI 跨 0 → 仅提示性。
3. **异常与影响（influence）**：Grubbs、Dixon Q（n≤10）、MAD 修正 z、单位因子（比值≈10/100/1000×）、删失标记、缺失模式、重复行逐项检测；每个异常点做**留一影响诊断**：剔除后 p 是否翻转 0.05、HL 位移变化是否 >25%。处置结论逐点给出：仅机械性依据（单位因子等）可 `exclude` 并以剔除后为主分析（同时保留全点敏感性对照）；影响点无机械依据时 `keep` 并标注"结论依赖单点"的脆弱性——禁止靠剔除制造显著。
4. **阴性结果（TOST）**：不显著的比较做等效检验：HL 90% CI 完全落入 ±SESOI → "有证据表明无有意义效应"（阴性成立，不得写成趋势向好）；否则 → "证据不足"，并给出检出 SESOI 所需每组 n（80% 功效正态近似）。SESOI 未由材料给出时默认 0.5×对照 SD 并标注为假设、列入确认项。
5. **趋势**：按声明顺序逐级算 HL 步长及 CI，步长 CI 跨 0 记平台/未决；Spearman ρ 概括整体；禁止外推至测量范围外。
6. **设计门控与措辞审查**：随机化、同期对照、最小重复、盲法决定最高可支撑强度（causal / associational / descriptive）。结论草稿中的因果词（导致/证明/证实/cause/prove 等）在非因果设计下被判 `OVERCLAIM` 并降级为关联性表述，拦截记录进入报告校准段。相关永远不写因果；阴性结果如实报。

每条记录（对账、效应、异常、趋势步长、措辞审查）都带 `conclusion` 字段——不存在"待定"桶；证据不足时结论就是"证据不足 + 需要什么"。

## 输入与输出

- 输入：`/input/case.json`（`case_id`、`output_contract` 逐字为准）、`/input/task.md`、材料文件（结果表、日志、设计文档）。脚本自动在 `--work` 与 `--input-dir` 中寻找可解析的 csv/tsv（分隔符与列名别名容错，解析决定记入台账 `parse_notes`）；非表格材料（曲线/图谱）由 Agent 按设计定义提取特征写入 `data.csv` 并在报告中声明提取规则。
- 输出（`/app/output`）：`result.json`（case_id + 全部契约字段 + status + self_check + change_log）、`reconciliation-ledger.json`（全部复算与逐条结论）、`influence-table.csv`（异常点影响与敏感性）、`interpretation-report.md`（五段结论 + 实验方案/依据与风险/确认项）。
- 契约字段无诚实来源时填明"材料未提供…不臆造"并列入 `unfilled_contract_fields`，`status` 降为 `partial`。

## 失败处理

- 无数据行/文件不可读：仍写出契约齐全的 `partial` 产物集，失败原因记入 `self_check`，退出码 0。
- 无对照组：效应段结论为"不可判定"，设计门控降为 descriptive，补对照列为首要建议。
- n<4：不做离群统计，只报范围与中位数并降级表述。
- 单位不一致：永不静默换算；单位因子嫌疑点按上述规则处置，确证须回查原始导出。
- 报告值与复算不符：以复算为准，`MISMATCH` 自动生成回查步骤。

## 硬规则

- 不编造读数、重复、机制、阈值或文献值；材料未声明的设计事实记为 unknown 并列入确认项。
- 不静默删点；每个剔除带依据与敏感性数字。
- 效应表述必带效应量与 CI；阴性结果区分"等效"与"证据不足"。
- 结论强度不超过设计门控；因果措辞须过审查。
- 复核步骤必须可执行（指明文件/字段/动作与两种结果的预期），禁止"检查数据质量"式空话。
- 安全/伦理/设备可用性/专家确认项永不写成已定事实。

## 示例（示意，非正式案例）

`sample/` 为抑菌圈示例：埋点包括 mid 组报告均值 10.8 与复算 9.4875 不符、low 组报告 p=0.032 与复算 0.244 不符（且 TOST 判等效）、单位因子点 0.98、孤立高点 18.5、重复行与模式缺失、未随机化设计下的因果过度结论。运行：

```bash
python3 /skills/weekly-skill/scripts/reconcile_interpret.py build --case /skills/weekly-skill/sample/case.json --task /skills/weekly-skill/sample/task.md --input-dir /skills/weekly-skill/sample --out /tmp/zx-sample-out --work /tmp/zx-sample-work --notes /skills/weekly-skill/sample/agent_notes.filled.json
python3 /skills/weekly-skill/scripts/reconcile_interpret.py verify --out /tmp/zx-sample-out --case /skills/weekly-skill/sample/case.json
```

预期：`status=complete … mismatches=2 overclaims=1 missing=0` 与 `VERIFY: PASS`。真实数字见 `self-test.md`。

## 资源

- `scripts/reconcile_interpret.py` — stdlib-only 驱动（auto/build/verify）。
- `templates/agent_notes.template.json` — 唯一 Agent 填写文件模板。
- `sample/` — 示例输入与已填 notes；`self-test.md` — 真实自测记录。
