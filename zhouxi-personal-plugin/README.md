# RunLedger — 实验运行台账与方案偏离审计（个人科研插件）

把一批实验运行记入**防篡改台账**，按**协议模板**逐条审计参数
偏离、步骤缺漏与产物完整性，给每条运行一个**复现结论**，把运行
按**可比性签名分组**，并把头条统计拆成「全运行」与「仅可复现」
两个口径——偏离方案的运行再也不能静默污染论文数字。

- 解决的困难：一批运行跑完后，哪些真正按方案执行、哪些结果可
  直接合并、头条数字是否被偏离运行带偏，原做法靠逐条翻记录本
  抽查，漏检即污染结论（样例：14 次运行中 6 次临界偏离，合并
  均值 11.978571 vs 可复现口径 12.3625）。
- 插件形态：一个 Skill（`SKILL.md`，供 Agent 在科学空间本地任务
  中调用）+ 本地零依赖工具（`scripts/`，Python 标准库）。工具也
  可脱离 Agent 在命令行独立使用（log/scan/audit 三条命令）。

## 测试环境与安装状态（据实说明）

- 本包在构建环境中以 **Python 3.12.3** 完整实测（27 项自动化
  自测全过，见 `self-test.md`）。
- **尚未在玻尔科学空间桌面客户端中安装实测**：构建环境无法
  访问插件协议的飞书文档，因此未按客户端源码打包流程生成
  `.tgz`，本包以 Skill 形态交付（Skill 包 + 工具源码 + 样例 +
  实际产物 + 试用包）。路演前请按 `trial-kit/TRIAL_GUIDE.md`
  在桌面客户端安装启用、用随包样例复跑，并据实填写客户端版本
  （本文不预填未验证的版本号）。
- 安装/配置需求：Python ≥ 3.9（仅标准库，无第三方依赖）；无需
  网络、无需账号。Skill 形态使用时把本文件夹作为 Skill 包交给
  Agent；命令行形态直接运行脚本。

## 从哪里启动

1. **Skill 入口（推荐）**：在科学空间新建本地任务，把本 Skill 包
   交给 Agent，说明任务（例如「审计这批运行，告诉我哪些可
   复现、哪些可以直接比较」）。Agent 按 `SKILL.md` 主路径一条
   命令完成审计并自检。
2. **命令行入口**：
   `python3 scripts/runner.py log|scan|audit ...`（逐批录入与
   审计），或完整管线
   `python3 scripts/runner.py --auto --case ... --task ... --input-dir ... --out ... --work ...`。

## 用样例跑完核心任务（约 2 分钟）

样例为构造的脱敏数据（淀粉酶活性测定 14 次运行，埋入 7 类
偏离），在 `samples/` 下：

```bash
cd zhouxi-personal-plugin
mkdir -p /tmp/rl-in /tmp/rl-out /tmp/rl-work
cp samples/case.json samples/task.md samples/protocol_enzyme.json samples/runs_enzyme.csv /tmp/rl-in/
python3 scripts/runner.py --auto --case /tmp/rl-in/case.json --task /tmp/rl-in/task.md --input-dir /tmp/rl-in --out /tmp/rl-out --work /tmp/rl-work
python3 scripts/runner.py verify --case /tmp/rl-in/case.json --task /tmp/rl-in/task.md --input-dir /tmp/rl-in --out /tmp/rl-out --work /tmp/rl-work
```

核对结果：`RUN: status=complete runs=14`，结论分布 reproducible
4 / reproducible_with_deviations 4 / not_reproducible 6，verify
输出 `VERIFY: PASS`。随包 `samples/out/` 是同一命令的真实产物，
可逐文件对照。

## 实际使用产物（非样例）

`actual-use/` 是本插件在真实工作中的现场试用记录：2026-12-09
用插件扫描审计了 36 个真实提交包目录，检出 3 个空目录与 2 个
包混入的 `.pyc` 缓存（`deviation_report.md` 为插件输出，
`ledger.jsonl` 为哈希台账，`run_log.txt` 为逐字运行日志，
`field_trial_notes.md` 说明背景与复现命令）。这是开发者现场
试用；桌面客户端实测与独立真实材料使用仍待完成，步骤与证据
清单在 `trial-kit/`。

## 文件一览

| 文件 | 说明 |
|---|---|
| `SKILL.md` | Skill 本体：主路径一条命令、verify 门、审计规则、失败处理 |
| `scripts/runner.py` | 管线入口（--auto/build/verify）+ 独立命令 log/scan/audit |
| `scripts/protocol.py` | 协议模板校验与容差区间 |
| `scripts/ledger.py` | 哈希链台账、运行导入、目录扫描 |
| `scripts/audit.py` | 偏离检测、复现结论、可比性分组、结果拆分 |
| `samples/` | 脱敏构造样例：协议、14 条运行、自测、真实产物 out/ |
| `actual-use/` | 真实使用产物：36 个真实包的台账、偏离报告、运行日志 |
| `trial-kit/` | 真实使用试用包：试用说明、记录模板、证据清单 |
| `self-test.md` | 测试记录与真实输出（含与二号线包的三处不同） |
| `SUBMISSION.md` | 按评分维度组织的提交说明（含证据缺口与待办） |

## 复用与改进说明

本插件为本次参赛新作，未复用已有作品。时长异常采用稳健的
中位±3.5·MAD 规则（通用稳健统计判据）；其余判定（容差区间、
临界分级、签名分组、结论拆分）为本插件的协议设计。相对「记录
本/表格逐条翻查」的原做法，改进点是：运行只录入一次进防篡改
台账，之后合规判定、可比性分组与头条统计拆分全部机械化且可
独立复算。

## 已知限制

- 未被记录的偏离无法检出：台账保证记录后防篡改，不保证录入
  时真实；录入仍需研究者/Agent 如实记录一次。
- 时长异常需 ≥5 条带时长的运行；可比性分组只按协议声明的
  关键参数；结果统计为描述拆分，不做推断检验。
- 桌面客户端安装实测待路演前按 trial-kit 完成（见上）。
