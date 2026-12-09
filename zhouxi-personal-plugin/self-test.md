# Self-test — RunLedger （实验运行台账与方案偏离审计）

Environment: Python 3.12.3, stdlib only. All outputs below are real
runs of the shipped code in this workspace (2026-12-09). Sample and
actual-use artifacts were produced by the tool itself, not
hand-written.

## 与二号线包（personal-plugin / 数值证据卡）的三处不同

1. **核心方法/插件定位不同**：二号线解决「写综述时引用数值要回原文
   核对」——把数值+单位+出处捕获成证据卡，做单位归一比较表与稿件
   数字核验。本包解决另一个具体困难：**一批实验运行跑完后，哪些
   运行真正按方案执行、哪些结果可以直接合并比较、头条数字是否被
   偏离方案的运行带偏**。核心方法是协议模板容差审计（参数区间/
   必备步骤/必备产物与哈希/时长异常）+ 每条运行一个复现结论 +
   可比性签名分组 + 结果统计按结论拆分，与证据卡的捕获-归一-核数
   机制没有重叠。
2. **代码结构不同**：二号线是单文件 `evidence_cards.py`（卡片库
   JSON、卡片永不删除靠 retire）。本包拆为三个职责模块 + 入口：
   `protocol.py`（协议校验与容差区间）、`ledger.py`（哈希链
   append-only 台账、CSV/JSON 导入、目录扫描记哈希）、`audit.py`
   （偏离检测、结论、可比性分组、结果拆分统计），`runner.py` 只
   做管线编排（--auto/build/verify）与独立命令（log/scan/audit）。
   数据模型也不同：协议 JSON + 哈希链 JSONL 台账（篡改可检出），
   而非卡片库。
3. **示例数据与问题不同**：二号线样例是光催化降解效率的文献数值
   比较（构造论文卡片 + 投稿草稿核数）。本包样例是淀粉酶活性测定
   的 14 次运行（温度/pH/孵育/底物参数、步骤清单、产物文件、时长
   与活性结果，埋入温度超限、pH 偏离、漏校准、缺产物、温度未记
   录、时长异常、额外步骤等 7 类偏离），任务问句覆盖台账、偏离
   审计、可比性分组、头条平均拆分与组会报告。

## Automated tests — 27/27 pass

`python3 samples/selftest.py`（合成真值夹具，非正式案例结果），
末行 `SELFTEST: ALL PASS`。覆盖：

- 协议校验（无容差参数被拒、target±tol 区间计算）；
- 14 条样例运行的结论与埋入真值逐条一致（4 reproducible /
  4 reproducible_with_deviations / 6 not_reproducible），且偏离码
  逐类命中（临界温度、漏步骤、缺产物、额外步骤、临界参数缺失、
  时长异常）；
- 可比性分组：无临界偏离的 8 条运行同组、R03 被排除、每条运行
  恰属一组；
- 头条统计拆分：全运行均值 11.978571 vs 仅可复现 12.3625，
  排除 6 条 not_reproducible，且可复现均值可独立复算；
- 台账哈希链：链校验通过、重复 append 幂等、篡改一条记录
  （把 R03 温度改回 37.0 掩盖偏离）被精确检出；
- 目录扫描：完整包判 reproducible、缺文件包判 not_reproducible；
- 管线端到端：--auto 退出 0、result.json 契约齐全且 complete、
  verify PASS、误指输入目录时 MISPOINT_GUARD 保住已有好产物、
  篡改交付台账后 verify 精确 FAIL（哈希链 + 统计复算双失败）。

真实控制台输出（样例管线）：

```
RUN: status=complete runs=14 conclusions={"reproducible": 4, "not_reproducible": 6, "reproducible_with_deviations": 4} groups=7 chain=ok
PASS case_id_present: result case_id=zhouxi-enzyme-sample
PASS contract_fields_present: missing=[]
PASS contract_fields_derived: unfilled=[]
PASS ledger_hash_chain: chain ok, 14 entries, head=d91b0db27c83122b
PASS conclusions_recompute: delivered=14 recomputed=14
PASS every_run_concluded: 14/14 runs concluded
PASS groups_recompute: groups=7
PASS result_statistics_recompute: split-by-conclusion statistics match recompute
PASS report_contains_runs: missing=[]
VERIFY: PASS
```

## Sample run （构造样例，标注 sample)

` samples/runs_enzyme.csv` 14 条运行对协议 `amylase-assay-v2`
审计（产物在 `samples/out/`）：

| 结论 | 运行 |
|---|---|
| reproducible (4) | R01 R02 R09 R13 |
| reproducible_with_deviations (4) | R07（孵育 36min 超限） R08（额外步骤 freeze_thaw) R11（时长 95min 异常，中位 43.5/MAD 1.0) R12（孵育+底物双超限） |
| not_reproducible (6) | R03（39.5°C) R04(pH 6.2) R05（漏 calibrate) R06（缺 calibration_curve.csv) R10（温度未记录） R14(35.0°C) |

头条活性：全 14 条均值 11.978571，仅可复现 8 条均值 12.3625——
若不做审计直接合并，头条数字被 6 条偏离运行拉低 0.38 且混入
R03 的 15.8（高温虚高）与 R04 的 8.3（酸性虚低）。

## Actual-use field trial （真实产物，2026-12-09)

用插件审计工作区内 36 个真实 zhouxi 提交包目录（协议
`actual-use/protocol_pack.json`)：31 个 reproducible、3 个
not_reproducible（feasibility/slide-gen/spec-export 三个空目录，
0 文件）、2 个 reproducible_with_deviations(paper-writing 与
series-style 混入 8 个 `__pycache__/*.pyc`)。台账
`actual-use/ledger.jsonl`（哈希链 head `82692acaa4e5d0e4`)、
报告与运行日志在 `actual-use/`，说明见
`actual-use/field_trial_notes.md`。这是开发者在真实项目产物上的
现场试用，**不是**独立用户使用，也不是桌面客户端实测——缺口与
待办见 SUBMISSION.md 与 trial-kit/。

## Determinism and safety checks

- 同一输入重跑 --auto：result.json 与报告字节一致（无时间戳/随机
  进入生成物；台账哈希链由记录内容决定）。
- 误指输入目录：已有好 result.json 原样保留（T7e 实测）。
- 台账记录被改：verify 精确 FAIL（T5c/T7f 实测）。
- 每条运行必有结论：14/14、36/36 均无待定桶。

## Stated limits

- 未被记录的偏离无法检出：台账保证记录后防篡改，不保证录入时
  真实（录入仍靠研究者/Agent 如实记录一次）。
- 时长异常需 ≥5 条带时长的运行；不足时不下时长结论并披露。
- 可比性分组只按协议声明的关键参数与临界标记；未声明的混杂
  因素不分组。
- 结果统计为按结论拆分的描述统计，不做推断检验。
