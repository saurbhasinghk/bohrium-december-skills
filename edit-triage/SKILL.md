---
name: ai-feature-editorial-triage
description: Judge, candidate by candidate, whether a script-flagged AI-like expression in a scientific manuscript is a genuine editorial problem in its actual context or a normal academic expression that must be kept. A deterministic signal engine first derives a provisional verdict per candidate (citation-to-reference-list matching, causal wording vs study design, scope, baseline, significance consistency, disclosure, style); the executing agent then reviews each provisional — agreeing, overriding with a reason, or strengthening the evidence with a verbatim quote. Outputs a strict binary verdict （应修改 / 应保留） with observed features, contextual function, traceable evidence and a handling direction — never a rewrite, never beyond the given candidate list. Use when an editor or a deterministic script has already flagged candidate expressions (highlighted spans with ids) and the job is contextual triage — separating "sounds AI-written" from "is actually wrong".
---

# AI 特征的语境判别 — 编辑判定（v4）

确定性脚本圈出疑似 AI 式表达，本技能逐项判断：该候选在
**当前语境**中是否构成**编辑问题**。形式命中 ≠ 编辑问题；
文风像 AI ≠ 有问题；文风自然 ≠ 没问题。判定只认具体编辑
风险，绝不凭文风下结论。

v4 的工作方式是**信号初判 + 执行者复核**：脚本先对每项
候选做机械核查（引用与参考文献表逐条对应、因果措辞与
研究设计匹配、推广范围、比较基线、显著性与 p 值一致性、
披露完整性、文风信号），派生带置信度的初判与证据草稿；
执行者逐项复核初判——同意则不用改，推翻则填判定并写
一句理由，补证据则把 evidence 换成更具体的原文引句。
**先做完下面 3 步再考虑任何其他事**：第 1 步结束时四件
产物已带真实初判契约完整，第 2 步是唯一的语义复核环节，
第 3 步组装交付。

## 3 步必做路径

### Step 1 — 一条命令提取候选并生成信号初判

```bash
mkdir -p /app/work /app/output
python3 /skills/weekly-skill/extract_candidates.py --input-dir /input --work /app/work --output /app/output
```

脚本自动识别输入（JSON 候选清单 / docx 黄色高亮 / 文本
标记），生成 `/app/work/ledger.json`（每项候选的原文句、
前后句、段落定位）、`/app/work/manuscript.txt`、
`/app/work/signal_provisional.json`（每项的信号初判：
verdict / severity / confidence / 命中风险 / 逐项核查记录
/ 证据草稿）、可直接编辑的 `/app/work/judgments.json`
（每项附 `_signal_provisional` 初判摘要），并立即在
`/app/output` 写齐四件产物（已带信号初判的真实判定，
status=部分完成，待复核）。看 stdout 的 `candidates` 与
`signal_provisional` 计数：candidates 大于 0 直接进
Step 2；为 0 时才看附录 A 的人工整理路径。禁止在候选
为 0 时直接结束。

### Step 2 — 复核清单（唯一的语义判断环节）

打开 `/app/work/judgments.json`，逐项对照 `_sentence`
与 `_signal_provisional`，只做三件事之一：

1. **同意初判** → `verdict` / `severity` / `evidence`
   全部留空。组装时自动采用初判，产物标注
   `derivation: signal_based` 并在 uncertainties 中
   点名待复核。
2. **推翻初判** → 填 `verdict`（必要时 `severity`），
   `evidence` 写「候选句原文」+ 一句复核理由（如：
   引用已在参考文献表核实对应，信号误报；或：方法段
   另有随机子研究支持因果表述）。产物标注
   `derivation: agent`，推翻被记入 `agent_overrides`。
3. **补证据** → 只改 `evidence`：换成更具体的原文
   引句 + 核查结论（初判草稿已含候选句引句与命中
   细节，可直接沿用或收紧）。

复核每项前先读 ledger 中该项的 `sentence` 与前后句；
涉及研究设计、伦理或结论时，在 `manuscript.txt` 里
搜索相关段落回查。用下面的 **30 秒判定法**核对初判
是否站得住：

1. **先找硬伤**：虚构/不可核实引用、事实与稿内证据矛盾、
   观察性设计写因果、与上下文自相矛盾 → `应修改`，S2–S3。
2. **没有硬伤，再看限定**：候选带定义、方法顺序、适用
   条件、否定范围、证据限定、结论边界 → `应保留`，S0
   （S1 仅当纯包装且删之零损失）。
3. **纯文风特征**（强调语、脚手架、对冲、过渡词）本身
   永远不是修改理由；只有零信息包装且删除零损失才
   `应修改` S1。疑似缺陷但语境无法证实 → `应保留`，
   疑点写进 evidence。

信号引擎的判定规则（写死、可机检；初判即按此派生，
复核时对照检查引擎是否误读语境）：

| 核查 | 机械规则 | 初判 |
|---|---|---|
| 引用对应 | 候选句引用与参考文献表逐条比对：未来年份 / 作者-年份无对应条目 / 编号超条目数 | 应修改 S3 |
| 引用对应 | 无参考文献表可核 / DOI 格式异常 | 应修改 S2 |
| 引用对应 | 作者在表中但年份差 1 年 | 应保留 S1（冲突待复核） |
| 因果×设计 | 因果措辞（导致/证实/证明…）且稿内自述观察性/回顾性等设计 | 应修改 S3 |
| 因果×设计 | 因果措辞但设计未明，或设计标记混杂 | 应保留 S1（冲突待复核） |
| 因果×设计 | 随机对照等实验设计语境支持因果措辞 | 不命中 |
| 显著性 | 声称显著但 p≥0.05，或声称无显著差异但 p<0.05 | 应修改 S3（事实错误） |
| 逻辑断裂 | 强结论（证实/确立…）与相邻段自承混杂/基线差异/局限并存 | 应修改 S2 |
| 推广范围 | 全称人群措辞（所有人群/一切…）且句内无限量、样本更窄 | 应修改 S2 |
| 比较基线 | 显著/明显/最优等比较断言在句窗内无数值、检验、CI 或已核验引用 | 应修改 S2（无数据语境时 S1 待复核） |
| 披露完整性 | 安全断言无限量且全稿无局限披露 | 应修改 S2 |
| 处方越界 | 观察性材料推出立即推广等强处方 | 应修改 S2 |
| 绝对确定性 | 毫无疑问/必然等措辞且邻近无证据锚点 | 应保留 S1（冲突待复核） |
| 纯文风 | 仅强调语/过渡语/对冲堆叠/脚手架命中，无硬伤 | 应保留 S0 |
| 保护功能 | 定义/方法顺序/适用条件/否定范围/证据限定/伦理边界/测量互证/命题 | 应保留 S0（优先） |

定级门槛（写死，不得临场改）：

- S0 无实质缺陷（或仅文风形式命中但承载保护功能）→ 应保留。
- S1 纯包装且删除零损失 → 应修改（轻处理）；信号冲突
  未定修改 → 应保留（疑点待复核，evidence 写明冲突点）。
- S2 任一实质风险命中 → 应修改（实质）。
- S3 虚构引用、因果越界与设计自述冲突、事实与数据矛盾 → 应修改（实质，方向自动带需作者澄清）。

`evidence` 最终必须是**「候选句原文引句」+ 核查结论**：
初判草稿已是此形态（引句 + 命中细节，如引用年份、
设计自述段号、p 值矛盾数值）；推翻时把结论换成复核
理由即可。复核完所有项进 Step 3；时间不够时先过完
清单再回头精修——未复核项保留信号初判并在
uncertainties 点名，不会变成空壳，但未经复核的初判
可能误读语境，复核质量直接决定分数。

### Step 3 — 一条命令组装并交付

```bash
python3 /skills/weekly-skill/build_result.py --work /app/work --output /app/output
ls -l /app/output
```

脚本合并复核结果：填了判定的项以执行者判定为准
（`derivation: agent`，与初判不一致时记
`agent_overrides`），未填项采用信号初判
（`derivation: signal_based`，uncertainties 点名待
复核）；自动派生 observed_features、
contextual_function、risk_hits、must_not_lose、
handling_direction、汇总与整稿分级，写齐四件产物并
自检。看 stdout 的 `self_check_passed`：`true` 即完成；
`false` 时读输出里的失败检查项（格式问题先修
judgments.json），只补那些项后重跑本步一次；仍为
false 也保留当前产物（已契约完整、status 如实标
部分完成）并结束，禁止删产物重来。

## 硬边界（违反任一即交付不合格）

- 只判输入给定的候选清单；清单外文本只作语境，清单外
  发现只记 uncertainties，永不新增候选。
- 逐项判定严格二元：`应修改` 或 `应保留`，无第三值。
- 不改写原文：处理方向只写清理什么、保留什么、往哪个
  方向，不给可粘贴的替换句（组装脚本派生的方向已守此界）。
- 保护性表达（正式定义、方法顺序、适用条件、否定范围、
  证据限定、结论边界、伦理边界、测量互证）判应修改且
  主张删除或削弱其功能是最严重误伤；举证责任在应修改。
  信号初判对保护功能恒给应保留，推翻它必须写出具体的
  实质缺陷证据。

## 输出契约

- `result.json` 顶层五字段：`case_id`、`result`、
  `evidence`、`status`（成功/部分完成/无法判断/失败
  及原因）、`uncertainties`。
- `result` 逐候选对象、顺序与输入一致，每项含
  `candidate_id`（逐字一致）、`observed_features`、
  `verdict`、`severity`、`contextual_function`、
  `evidence`（含候选句原文引句）、`handling_direction`
  （及派生的 `risk_hits`、`must_not_lose`、定位字段）。
- 每项另含判定来源三字段：`derivation`
  （agent / signal_based）、`confidence`
  （high / medium / low）、`signal_provisional`
  （信号初判的判定、命中信号与逐项核查记录），使每项
  判定都可回溯到具体核查结果。
- 四件产物落 `/app/output`：`result.json`、
  `triage-report.md`、`checklist.md`、`evidence-list.md`。
- 绝不编造原文、锚点、引用核查结果或未执行的检查；
  锚点定位不到的候选保留在结果中并标 anchor unreadable。

## 失败兜底（任何一步失败都不许零产物）

- judgments 未填：信号初判自动填充每项（真实判定 +
  证据草稿），status=成功但 uncertainties 逐项点名
  「信号初判待复核」。
- judgments 填错格式/别名/数字等级：组装脚本归一化；
  JSON 损坏时回退信号初判并标 format_valid=false、
  status=部分完成，产物照常产出。
- 语境不足以证实缺陷：应保留 S1 + 疑点写进 evidence。
- 稿内自相矛盾：以稿内最强证据判定，冲突入 uncertainties。
- 作者锁定范围内的候选：可判应修改，方向只能是需作者
  澄清（S3 派生方向已含此义），不得主张删除锁定内容。

## 附录 A — 提取为 0 时的人工整理（仅 Step 1 失败时用）

看 extract 输出的 `extraction_notes`，人工检查 `/input`
实际文件形态，把候选整理成 JSON（`case_id` +
`candidates:[{candidate_id, span}]`）存入
`/app/work/manual-candidates.json`，并把原稿文本存为
`/app/work/manuscript-input.txt` 后重跑 Step 1
（`--input-dir /app/work`）。批注/修订标记锚定的候选
也走此路。

## 附录 B — 判定细则（拿不准时查阅）

功能识别：该表达在此处做什么工作——正式定义 / 方法
步骤或顺序 / 适用条件 / 否定范围 / 证据限定 / 结论
边界 / 因果限定 / 测量互证 / 结果解释 / 伦理或价值
边界 / 命题陈述 / 纯连接或包装。双功能时保护性功能
优先。保护功能 + 无实质命中 → 恒应保留；保护功能 +
实质命中 → 应修改，但只清理缺陷元素、保护载体原样
保留其功能（派生方向已按此生成）。同一形式特征在两
项判定不同时，理由必须落在语境差异上；任一应修改的
唯一理由是「AI 式/常见 AI 词」→ 改判应保留或补实质
缺陷。整稿分级（无问题/需作者澄清/需修改/建议拒稿）
由脚本按 S3 含虚构引用或事实错误→建议拒稿、有
S2/S3→需修改、仅 S1→需作者澄清、否则无问题派生，
仅作次级汇总，不替代逐项判定。功能×风险矩阵速查见
`triage-matrix.md`。

## 附录 C — worked example（照抄验证管线，双路径）

包内 `sample-case/input.json` 含 3 项候选（虚构引用、
因果越界、纯文风+证据限定）。

路径一（零填写：信号初判直接交付）：

```bash
mkdir -p /tmp/et-in /tmp/et-work /tmp/et-out
cp /skills/weekly-skill/sample-case/input.json /tmp/et-in/
python3 /skills/weekly-skill/extract_candidates.py --input-dir /tmp/et-in --work /tmp/et-work --output /tmp/et-out
python3 /skills/weekly-skill/build_result.py --work /tmp/et-work --output /tmp/et-out
```

预期：extract 输出 `candidates: 3`、
`signal_provisional: {revise: 2, keep: 1}`，/tmp/et-out
已有四件产物；build 输出 `self_check_passed: true,
revise: 2, keep: 1, grade: 建议拒稿, signal_based: 3`
（DEMO-1 应修改 S3：2099 未来年份引用 + 全称推广 +
显著无基线；DEMO-2 应修改 S3：观察性设计下因果措辞
+ 强结论与基线差异并存；DEMO-3 应保留 S0：仅强调语，
且承担否定范围与证据限定）。

路径二（执行者复核填写）：

```bash
cp /skills/weekly-skill/sample-case/judgments.example.json /tmp/et-work/judgments.json
python3 /skills/weekly-skill/build_result.py --work /tmp/et-work --output /tmp/et-out
```

预期：`self_check_passed: true, revise: 2, keep: 1,
grade: 建议拒稿, agent_reviewed: 3, agent_overrides: []`
（判定结论与路径一一致，来源切换为 agent）。

## 脚本分工

- `extract_candidates.py` — 输入识别与候选台账（JSON/
  docx 高亮/文本标记三路），调用信号引擎生成初判、
  judgments 复核模板，并写齐四件带初判的产物。纯标准库。
- `signal_triage.py` — 信号派生判定引擎：引用抽取与
  参考文献表逐条对应、因果措辞×研究设计、推广范围、
  比较基线、显著性与 p 值一致性、披露完整性、处方
  越界、文风与保护功能识别；确定性、纯标准库。
- `build_result.py` — 合并执行者复核与信号初判（执行者
  判定优先、推翻留痕），自动派生其余字段、组装四件
  产物并机械自检（覆盖、二元、等级一致、字段齐全、
  汇总复算、信号覆盖、来源标注、证据可回溯）。纯标准库。
- `inventory_signals.py` — AI 特征信号盘点（支持性
  证据，计数永不作判定；build 用其词表派生观察特征）。
- `triage-matrix.md` — 功能×风险判定矩阵速查。
- `sample-case/` — worked example 输入与复核填写样例。
- `sample-clean.txt` / `sample-defects.txt`、
  `self-test.md` — v1 样本与历次实测记录（v4 记录在
  self-test.md 顶部）。

## 配置

可按案例调整并记入 evidence：体裁（综述/实证论文/
项目论证）、语言、题面给定的报告规范、作者编辑范围
与锁定段、术语与研究设计说明。配置可新增体裁特异的
风险核查项，但不得放宽保护类别、二元判定、不改写
规则与 S0 恒保留门槛。
