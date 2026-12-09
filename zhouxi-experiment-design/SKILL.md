---
name: zhouxi-experiment-design
description: Simulation-verified DOE experiment planner — turns a research goal plus constraints into an executable experiment design whose sample size is computed by formula and verified by seeded Monte Carlo, whose factorial design matrix carries a computed D-efficiency, whose randomization is actually generated and balance-checked (SMD + run-order correlation), whose confounds each receive a quantified verdict, and whose optimization is a cost–power Pareto comparison. Use whenever a task asks to generate, compare, optimize, or revise an experiment plan （实验方案生成/优化/修订）.
---

# zhouxi-experiment-design — 模拟验证的 DOE 实验方案生成与优化

## 主路径（先跑这一条命令，再读下文）

```bash
python3 /skills/weekly-skill/scripts/plan.py --auto --case /input/case.json --task /input/task.md --input-dir /input --out /app/output --work /app/work
```

`--auto` 立刻写出一套契约齐全的完整产物（`result.json` 含 `case_id` 与 output_contract 全部字段、`design.md`、`computations.json`、`power_sensitivity.csv`、`doe_matrix.csv`、`randomization.csv`），数值由脚本真算，材料未钉死处用显式标注的假设填充并给出结论，绝不留空、绝不留待定桶。然后 Agent 只编辑**一个扁平文件** `/app/work/fill.json`（键见下文），再运行：

```bash
python3 /skills/weekly-skill/scripts/plan.py build --case /input/case.json --task /input/task.md --input-dir /input --out /app/output --work /app/work
python3 /skills/weekly-skill/scripts/plan.py verify --case /input/case.json --task /input/task.md --input-dir /input --out /app/output --work /app/work
```

`build` 对每个未填的扁平键打印 `MISSING <key>` 并保留 `--auto` 值（标注为假设）；`verify` 复算功效、均衡性与契约，仅在真实 FAIL 时非零退出，其余路径写出 `result.json` 后 exit 0。输入目录误指（找不到可读 `case.json`）时脚本打印 `GUARD` 且不覆盖 `/app/output` 已有好产物。

## 方法（与清单式校验路线的区别）

本 Skill 不以「逐项打勾」为核心，而以**可复算的实验设计计算**为核心：

1. **功效双路验证**：t 修正闭式公式算所需样本量，再用种子固定的 Monte Carlo 模拟（4000 次）实测同一检验的功效；两路偏差 >0.05 即在结论中标明。附参数敏感性网格（delta ×{0.5,0.75,1,1.5} × sd ×{0.8,1,1.25}），每格给出所需 n、计划 n 下功效与结论。
2. **析因设计矩阵**：生成 2^k 全因子矩阵（`doe_matrix.py` 另支持 2^(k-p) 分数因子与别名/分辨率报告），由 det(X'X) 真算 D-效率，并与单因子轮换（OFAT）在运行数、交互作用可估性、效应标准误倍数上量化对比。
3. **随机化真生成 + 均衡诊断**：分层置换区组生成实际分配序列与随机运行顺序，逐层算 SMD（阈值 0.10），并算运行顺序与处理的最坏相关（时间漂移泄漏检查）；每项诊断都带结论。
4. **混杂逐项裁决**：每个混杂给出控制手段与假定效应量；未控者明确标 `UNCONTROLLED` 并量化偏差风险（效应量以 SD 为单位），不假装已排除。
5. **优化是 Pareto 计算**：候选设计（原计划 / 公式定容 / 公式定容+区组 / 精简 / 稳健）逐个算模拟功效、总成本、D-效率与预算可行性，推荐「达到目标功效的最便宜设计」并量化区组省下的金额；无可行设计时明说缺口与三条出路（加预算 / 富集样本放大 delta / 明示接受低功效）。

脚本结构：`scripts/plan.py`（编排、混杂审计、Pareto 优化、产物组装）、`scripts/power_sim.py`（公式+模拟+敏感性）、`scripts/doe_matrix.py`（因子矩阵/D-效率/别名）、`scripts/randomize.py`（分层区组+均衡诊断）。纯标准库，无安装步骤。

## Agent 只填一个扁平文件

`/app/work/fill.json`，全部键为标量或字符串列表，无嵌套：

`goal, hypothesis, primary_endpoint, endpoint_unit, factor1_name, factor1_levels（逗号分隔）, factor2_name, factor2_levels, delta, sd, alpha, target_power, planned_n_per_group, unit_cost, budget_cap, currency, controls[], confounds[]（"名称|控制手段|效应量SD" 三元组）, strata[]（"层名:数量"）, equipment[], materials[], step_minutes[], risks[], confirmations[]`

填写原则：只填案例材料中真实存在的事实；材料没给的数值宁可不填（`build` 会打印 `MISSING` 并保留标注假设的 `--auto` 值），不得编造参数、价格、设备规格、文献值或安全批准。假设必须可检验（方向+可观测后果）；每个对照写明排除哪类混杂；安全/伦理/设备可用性/专家确认只列确认项，不写成既定事实。

## 输出契约

- `result.json`：`case_id` + output_contract 全部字段（逐字复制字段名），并固定包含「实验方案」（假设、变量、对照、步骤、参数、资源、判读标准）、「依据与风险」（依据、混杂逐项结论、风险处置、敏感性、不确定性）、「确认项」；另含 `status`、`sources`、`uncertainty`。
- `design.md`：可排期的完整方案文本，每个数字与 `computations.json` 对应。
- `computations.json`：全部复算数字（功效、敏感性、D-效率、均衡诊断、Pareto 表），每条记录带 `conclusion`。
- `power_sensitivity.csv` / `doe_matrix.csv` / `randomization.csv`：可直接执行的敏感性表、设计矩阵与随机分配表。

## 边界与失败处理

- 适用：给定研究目标与约束（可含草案计划、参数域、预算）生成、比较或优化实验方案。不适用：文献综述、数据分析建模、论文写作、替代安全与伦理审查。
- 材料缺失数值：保留 `--auto` 假设值并在参数 `basis` 中标注，敏感性网格覆盖其不确定性；结论按情景给出，不给脆弱的单点断言。
- 草案样本量不足或混杂未控：脚本直接检出并量化（功效数值、所需补样数、未控混杂的偏差风险），推荐设计给出量化依据，不给模板话。
- 输入目录误指：`GUARD` 保护已有产物不被覆盖；无已有产物时写出 case_id=unknown-case 的诚实兜底产物。
- 预算内无可行设计：明确结论 + 量化缺口，不静默运行低功效方案。
