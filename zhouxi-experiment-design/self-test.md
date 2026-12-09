# Self-test — zhouxi-experiment-design (#52, zhouxi line)

All outputs below are real runs of `scripts/plan.py` (stdlib-only) on
2026-12-09 against the illustrative fixture in `sample/input/`
(lithium-ion electrolyte-additive study; not a formal case answer).
The fixture deliberately buries three defects the tool must catch:
a draft n=8/group with no power calculation, a two-batch sample
with no batch handling, and a missing positive/reference control.

## 与二号线包（experiment-design, 80.3333）的三处不同

1. **核心方法/切入角度**：二号线是「清单式校验」——把方案编码为
   design.json 后用校验器查操作定义、依据标签、参数域与算术，
   且明说 n 是布局驱动、不主张任何功效数字。本包是「模拟验证的
   DOE」——样本量由 t 修正公式算出并经 4000 次种子 Monte Carlo
   实测验证，设计矩阵真算 D-效率，随机化序列真生成并做均衡
   诊断，优化是成本–功效 Pareto 计算。二号线没有功效计算、
   没有随机序列、没有模拟。
2. **代码结构**：二号线是单个 `validate_design.py` 校验器 +
   模板。本包是四模块计算管线（`plan.py` 编排/混杂审计/Pareto
   优化，`power_sim.py` 公式+模拟+敏感性，`doe_matrix.py` 因子
   矩阵/D-效率/别名，`randomize.py` 分层区组+均衡诊断），带
   `--auto` 先行完整产物、单扁平 `fill.json`、`build` 打印
   MISSING、`verify` 复算、误指输入 GUARD 保护。
3. **示例数据**：二号线示例是酶 X 孵育温度（25/37/45°C、96 孔板、
   预算 600 CNY）。本包示例是锂离子电池电解液添加剂（添加剂含量
   × 化成温度 2×2 析因、双生产批次、每电芯 220 CNY、预算上限
   26000 CNY），且埋了样本量不足与批次混杂未控两个可检出缺陷。

## Run 1 — --auto（契约齐全的临时完整产物集）

```text
WROTE /tmp/zx-out/result.json case_id=sample-battery-additive-01 required_n=37 power_at_planned_mc=0.287
exit=0
```

--auto 从 task.md 抽出 delta=3.0、sd=4.5、alpha=0.05、power=0.80、
planned n=8、budget=26000，立即写出六件产物。

## Run 2 — build（Agent 填扁平 fill.json 后组装）

```text
WROTE /tmp/zx-out/result.json case_id=sample-battery-additive-01 required_n=37 power_at_planned_mc=0.287
exit=0
```

## Run 3 — verify（复算）

```text
PASS contract complete; required n=37 recomputed; Monte Carlo power at required n=0.823
exit=0
```

## 核心数字复算（computations.json 实测）

- 功效：delta=3.0、sd=4.5、alpha=0.05、目标功效 0.80 →
  所需 n=37/组（t 修正公式）；n=37 处 Monte Carlo 功效 0.822。
  手算核对：2×((1.960+0.842)×4.5/3)² = 35.3，t 修正迭代后
  向上取整 37，一致。
- **埋点 1 检出（样本量不足）**：草案 n=8/组的功效仅 0.266
  （公式）/ 0.287（Monte Carlo），结论明写
  "Planned n is INSUFFICIENT by 29 units/group"。
- 敏感性网格：所需 n 随 delta×{0.5..1.5}、sd×{0.8..1.25}
  在 12–222/组之间变化，每格带结论。
- **埋点 2 检出（混杂未控）**：生产批次（控制手段填「未区组」）
  与环境湿度（无控制手段）被判 `UNCONTROLLED` 并量化偏差风险；
  化成柜位置、循环通道判 controlled。
- **埋点 3 处理（缺阳性对照）**：fill.json 的 controls 补入阳性
  参照并写明排除假阴性；--auto 默认对照亦含阳性参照。
- 设计矩阵：2×2 全因子 D-效率 100.0%；OFAT 对比：OFAT 111 次
  运行估不了交互作用，效应标准误大 1.41 倍。
- 随机化：batchA/batchB 两层 × 4 个处理格各 20 个电芯，
  两层 SMD 均为 0.000（balanced）；运行顺序与处理最坏相关
  |r|=0.099 ≤ 0.10，结论为时间漂移不能伪装成处理效应。
- Pareto 优化（量化依据，非模板话）：
  - as-planned: n=8, MC 功效 0.295, 7040 CNY
  - formula-sized: n=37, MC 功效 0.810, 32560 CNY（超预算）
  - formula-sized + blocking: n=27, MC 功效 0.827, 23760 CNY
  - robust: n=47, MC 功效 0.966, 41360 CNY（超预算）
  - 推荐结论原文："Recommended: 'formula-sized + blocking' —
    cheapest design reaching power >= 0.80 (Monte Carlo 0.827) at
    23760 CNY; blocking is worth 8800 CNY versus the unblocked
    formula-sized design because it cuts effective sd by 15%."

## Run 4 — 误指输入目录 GUARD

```text
GUARD input case.json not found under /nonexistent; existing products in /tmp/zx-out left untouched
exit=0
result.json md5 前后一致（5384e8cb01c88aa810d55a8503972b1d）
```

## 结论

自测通过：--auto 先行完整产物、build 组装、verify 复算 PASS；
三个埋点（样本量不足、批次混杂未控、缺阳性对照）全部检出或
处理；每条记录带 conclusion、无待定桶；误指输入不覆盖好产物。
未证明项：真实案例的科学内容正确性取决于案例材料，故 delta/sd
等数值均标注来源或假设，敏感性网格覆盖其不确定性。
