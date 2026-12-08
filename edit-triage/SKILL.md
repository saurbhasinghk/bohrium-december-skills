---
name: ai-feature-editorial-triage
description: Judge, candidate by candidate, whether a script-flagged AI-like expression in a scientific manuscript is a genuine editorial problem in its actual context or a normal academic expression that must be kept. A deterministic document-context signal engine first derives a provisional verdict per candidate (citation-to-reference-list matching, causal wording vs authoritative study-design statements, generalization scope, tiered comparison baselines with negative-result exemption, significance/p-value consistency, figure/table reference integrity, cross-section numeric consistency, term-redefinition drift, step-sequence integrity, evidence-grade claims, disclosure, zero-information packaging, style); the executing agent then reviews each provisional in boundary-first order — agreeing, overriding with a reason, or strengthening the evidence with a verbatim quote. Every item carries a two-sided argument (evidence for revise and for keep), a decision rationale, misjudgment risk and a human-review trigger; a severe-harm guard keeps every revise direction on a protection carrier carrier-preserving, and author-locked candidates can only be directed to author clarification. Outputs a strict binary verdict （应修改 / 应保留） with observed features, contextual function, traceable evidence and a handling direction — never a rewrite, never beyond the given candidate list. Use when an editor or a deterministic script has already flagged candidate expressions (highlighted spans with ids) and the job is contextual triage — separating "sounds AI-written" from "is actually wrong".
---

# AI 特征的语境判别 — 编辑判定（v5）

确定性脚本圈出疑似 AI 式表达，本技能逐项判断：该候选在
**当前语境**中是否构成**编辑问题**。形式命中 ≠ 编辑问题；
文风像 AI ≠ 有问题；文风自然 ≠ 没问题。判定只认具体编辑
风险，绝不凭文风下结论。

v5 的工作方式是**文档级信号初判 + 执行者按序复核**：
脚本先把整稿建成语境图（章节、权威设计自述、伦理/命题/
局限/纳入自述、术语定义登记、图/表注登记、数值登记），
再对每项候选做跨段机械核查，派生带置信度的初判、双向
论证（支持修改的证据 / 支持保留的证据）与判定理由；
执行者按「边界与冲突优先」的顺序逐项复核——同意则不动，
推翻则改判定并写一句理由，补证据则换更具体的原文引句。
**先做完下面 3 步再考虑任何其他事**：第 1 步结束时五件
产物已带真实初判契约完整，第 2 步是唯一的语义复核环节，
第 3 步组装交付。

## 3 步必做路径

### Step 1 — 一条命令提取候选并生成信号初判

```bash
mkdir -p /app/work /app/output
python3 /skills/weekly-skill/extract_candidates.py --input /input --work /app/work --output /app/output
```

脚本自动识别输入（JSON 候选清单 / docx 黄色高亮 / docx
批注锚点 / 文本标记），并挖掘案例语境（体裁画像、作者
锁定候选、案例说明中的设计自述），生成：

- `/app/work/ledger.json` — 每项候选的原文句、前后句、
  段落定位、锁定标记；
- `/app/work/manuscript.txt`、`/app/work/case_context.json`
  — 原稿文本与案例语境（体裁/锁定/语境来源）；
- `/app/work/judgments.json` — **已预填信号初判**的复核
  清单：每项 verdict / severity / evidence 已填好，附
  `_review` 块（候选句、前后句、所在章节、锁定状态、
  置信度、命中信号、双向论证、判定理由、核查提示），
  顶层 `_review_order` 给出复核顺序（边界案例与信号
  冲突优先）；
- `/app/output` 五件产物已带信号初判的真实判定
  （status=部分完成，待复核；字段与正式构建一致）。

看 stdout 的 `candidates`：大于 0 直接进 Step 2；为 0
时才看附录 A 的人工整理路径。禁止在候选为 0 时直接结束。

### Step 2 — 按序复核清单（唯一的语义判断环节）

打开 `/app/work/judgments.json`，按 `_review_order` 的
顺序逐项复核（边界与冲突项最先——它们决定成败）。每项
只做三件事之一：

1. **同意初判** → 本项不动。组装时采用初判，产物标注
   `derivation: signal_based` 并在 uncertainties 中
   点名待复核。
2. **推翻初判** → 改 `verdict`（必要时 `severity`），
   `evidence` 写一句复核理由（如：引用已在参考文献表
   核实对应，信号误报；或：方法段另有随机子研究支持
   因果表述）。产物标注 `derivation: agent`，推翻被
   记入 `agent_overrides`，初判与信号留痕可回查。
3. **补证据** → 只改 `evidence`：换成更具体的原文
   引句 + 核查结论（初判草稿已含候选句引句与命中
   细节，可直接沿用或收紧）。

复核每项前先读该项 `_review` 块（句、前后句、章节、
双向论证已内嵌，无需另开文件）；涉及研究设计、伦理或
结论时，在 `manuscript.txt` 里搜索相关段落回查远上下文
（社会学案例的命题/伦理/理论须回看全文）。用下面的
**30 秒判定法**核对初判是否站得住：

1. **先找硬伤**：虚构/不可核实引用、事实与稿内证据矛盾、
   观察性/质性设计写因果、显著性与 p 值矛盾、术语重
   定义漂移、图表引用不存在、数值跨段冲突 → `应修改`，
   S2–S3。
2. **没有硬伤，再看限定**：候选带定义、方法顺序、适用
   条件、否定范围、证据限定、结论边界、伦理边界、命题
   → `应保留`，S0（S1 仅当纯包装且删之零损失，或信号
   冲突未定修改）。
3. **纯文风特征**（强调语、脚手架、对冲、过渡词）本身
   永远不是修改理由；只有零信息包装（去除包装词后无
   数据、无引用、无具体命题）或对冲三重堆叠才
   `应修改` S1。疑似缺陷但语境无法证实 → `应保留`
   S1，疑点写进 evidence 并触发人工复核。

信号引擎的判定规则（写死、可机检；初判即按此派生，
复核时对照检查引擎是否误读语境）：

| 核查 | 机械规则 | 初判 |
|---|---|---|
| 引用对应 | 候选句引用与参考文献表逐条比对：未来年份 / 作者-年份无对应条目 / 编号超条目数 | 应修改 S3 |
| 引用对应 | 无参考文献表可核 / DOI 格式异常 | 应修改 S2 |
| 引用对应 | 作者在表中但年份差 1 年 | 应保留 S1（冲突待复核） |
| 模糊归因 | 「研究表明/普遍认为」等归因无引用；本研究自身材料归因（受访者/访谈显示）豁免 | 应修改 S2 / 豁免不命中 |
| 因果×设计 | 因果措辞（导致/证实/证明…）且权威设计自述为观察性/质性（方法节或显式设计句；弱标记如基线差异永不单独定设计） | 应修改 S3 |
| 因果×设计 | 因果措辞但设计未明，或设计标记混杂 | 应保留 S1（冲突待复核） |
| 因果×设计 | 随机对照等实验设计自述支持因果措辞 | 不命中 |
| 显著性 | 声称显著但 p≥0.05，或声称无显著差异但 p<0.05（阴性表述含「未观察到…显著」宽窗识别） | 应修改 S3（事实错误） |
| 逻辑断裂 | 强结论（证实/确立…）与相邻段自承混杂/基线差异/局限并存 | 应修改 S2 |
| 推广范围 | 全称措辞（所有人群/全部人群/全国各地…）且句窗无限量，稿内纳入/样本自述更窄 | 应修改 S2 |
| 比较基线 | 比较断言（显著/明显/最高…）按三层找基线：句窗 → 本节 → 全稿同比较对象数值；阴性结果（未观察到…差异）豁免 | 应修改 S2（无数据语境时 S1 待复核） |
| 证据等级 | I级证据/高级别证据/指南推荐等等级断言句内无可核验引用 | 应修改 S2 |
| 图表引用 | 候选引图N/表N 而稿内图注/表注无对应编号（正文「图2显示」不算图注） | 应修改 S2（无任何图注可核时 S1 待复核） |
| 数值一致性 | 同一指标（样本量/总例数等）稿内跨段数值冲突 | 应修改 S2 |
| 术语漂移 | 术语在后文重新界定且与原定义内容零重叠（精确术语+零重叠为高置信） | 应修改 S2（保护载体保留） |
| 编号序列 | 段内（1）（2）…编号非从 1 起连续递增 | 应修改 S2 |
| 处方越界 | 观察性/质性材料推出强处方，或全称处方超出有限样本自述 | 应修改 S2 |
| 价值×伦理 | 价值处方指向社会群体且与自述伦理边界（不应干预/价值选择等）直接冲突 | 应修改 S2（伦理自述泛泛时 S1 待复核） |
| 披露完整性 | 安全断言无限量且全稿无局限披露 | 应修改 S2 |
| 绝对确定性 | 毫无疑问/必然等措辞与全称范围并存 | 应修改 S2（单独出现 S1 待复核） |
| 零信息包装 | 候选句仅由强调/过渡/泛化意义词构成，去除包装词后无实质命题 | 应修改 S1（轻处理） |
| 对冲堆叠 | 对冲词三重堆叠且无数值/引用锚点、非保护功能 | 应修改 S1（轻处理） |
| 纯文风 | 仅强调语/过渡语/脚手架命中且附着于实质内容 | 应保留 S0 |
| 保护功能 | 定义/方法顺序/适用条件/否定范围/证据限定/伦理边界/测量互证/命题 | 应保留 S0（优先）；S2 信号落在保护载体且未达高置信 → 降为边界案例应保留 S1，S3 硬伤判改但方向只清理缺陷元素、载体保留 |

定级门槛（写死，不得临场改）：

- S0 无实质缺陷（或仅文风形式命中但承载保护功能）→ 应保留。
- S1 纯包装且删除零损失 → 应修改（轻处理）；信号冲突
  或边界案例未定修改 → 应保留（疑点待复核，双向论证
  已随项给出，evidence 写明冲突点）。
- S2 任一实质风险命中 → 应修改（实质）。
- S3 虚构引用、因果越界与设计自述冲突、事实与数据矛盾 → 应修改（实质，方向自动带需作者澄清）。

`evidence` 最终必须是**「候选句原文引句」+ 核查结论**：
初判草稿已是此形态（引句 + 命中细节，如引用年份、
设计自述段号、p 值矛盾数值、原定义引句）；推翻时把
结论换成复核理由即可。复核完所有项进 Step 3；时间
不够时先按 `_review_order` 过完边界项再回头精修——
未复核项保留信号初判并在 uncertainties 点名，不会
变成空壳，但未经复核的初判可能误读语境，复核质量
直接决定分数。

### Step 3 — 一条命令组装并交付

```bash
python3 /skills/weekly-skill/build_result.py --work /app/work --output /app/output
ls -l /app/output
```

脚本合并复核结果：与初判不一致的项以执行者判定为准
（`derivation: agent`，推翻记 `agent_overrides`，只改
证据记 `evidence_strengthened`），未改项采用信号初判
（`derivation: signal_based`，uncertainties 点名待
复核）；自动派生 observed_features、
contextual_function、risk_hits、must_not_lose（从候选句
抽具体锚点：数值/条件/否定/人群时段/步骤序列/引用）、
handling_direction（点名缺陷元素）、misjudgment_risk、
human_review_trigger、汇总与整稿分级，写齐五件产物并
自检（覆盖、二元、字段齐全、等级一致、汇总复算、信号
覆盖、来源标注、证据可回溯、**严重误伤守卫、锁定方向
约束、边界双向论证完整**）。看 stdout 的
`self_check_passed`：`true` 即完成；`false` 时读输出
里的失败检查项（格式问题先修 judgments.json），只补
那些项后重跑本步一次；仍为 false 也保留当前产物
（已契约完整、status 如实标部分完成）并结束，禁止
删产物重来。

## 硬边界（违反任一即交付不合格）

- 只判输入给定的候选清单；清单外文本只作语境，清单外
  发现只记 uncertainties，永不新增候选。
- 逐项判定严格二元：`应修改` 或 `应保留`，无第三值。
- 不改写原文：处理方向只写清理什么、保留什么、往哪个
  方向，不给可粘贴的替换句（组装脚本派生的方向已守此界）。
- **严重误伤守卫**：把承担正式定义/方法步骤/适用条件/
  否定范围/证据边界的候选判应修改、且方向主张删除或
  削弱其关键功能，是最严重误伤。组装脚本对保护载体的
  应修改方向一律约束为「只清理缺陷元素、载体原样保留」，
  执行者写入的删除型方向会被守卫改写并留痕
  （`severe_harm_guard_rewrites`）。反向同理：把无信息
  包装判必须保留且理由显示未审语境亦属误伤——零信息
  包装与对冲堆叠已由引擎判 S1，推翻它必须写出该句
  承载的实质信息。
- **锁定范围**：作者锁定的候选可判应修改，但处理方向
  只能是「需作者澄清」，编辑不主张改动锁定内容（组装
  脚本强制约束，`locked_directions_constrained` 自检）。
- 举证责任在应修改：信号冲突或语境无法证实缺陷时判
  应保留 S1 并触发人工复核，不凭怀疑判改。

## 输出契约

- `result.json` 顶层五字段：`case_id`、`result`、
  `evidence`、`status`（成功/部分完成/无法判断/失败
  及原因）、`uncertainties`；另含 `summary`、
  `review_summary`（边界案例、人工复核触发、守卫改写、
  锁定清单）与 `self_check`。
- `result` 逐候选对象、顺序与输入一致，每项含
  `candidate_id`（逐字一致）、`observed_features`、
  `verdict`、`severity`、`contextual_function`、
  `evidence`（含候选句原文引句）、`handling_direction`、
  `must_not_lose`，以及判定深化字段：
  `argument_for_revise` / `argument_for_keep`（双向
  论证）、`decision_rationale`、`misjudgment_risk`、
  `human_review_trigger`、`boundary_case`、
  `carrier_preserved`、`locked`、`section`。
- 每项另含判定来源三字段：`derivation`
  （agent / signal_based）、`confidence`
  （high / medium / low）、`signal_provisional`
  （信号初判的判定、命中信号与逐项核查记录），使每项
  判定都可回溯到具体核查结果；推翻与补证据均留痕。
- 五件产物落 `/app/output`：`result.json`、
  `triage-report.md`（逐项双向论证与处理方向）、
  `checklist.md`（逐项核查表）、`evidence-list.md`
  （证据清单）、`run-record.md`（运行记录：阶段、判定
  来源计数、语境摘要、确定性与完成状态定义）。
- 绝不编造原文、锚点、引用核查结果或未执行的检查；
  锚点定位不到的候选保留在结果中并标 anchor unreadable。

## 失败兜底（任何一步失败都不许零产物）

- judgments 未改动：信号初判自动填充每项（真实判定 +
  证据草稿 + 双向论证），status=成功但 uncertainties
  逐项点名「信号初判待复核」。
- judgments 填错格式/别名/数字等级：组装脚本归一化；
  JSON 损坏时回退信号初判并标 format_valid=false、
  status=部分完成，产物照常产出。
- 语境不足以证实缺陷：应保留 S1 + 疑点写进 evidence
  + 人工复核触发。
- 稿内自相矛盾：以稿内最强证据判定，冲突入 uncertainties。
- 作者锁定范围内的候选：可判应修改，方向只能是需作者
  澄清，不得主张删除锁定内容。
- 提取为 0：产物如实标失败并附 extraction_notes，
  按附录 A 人工整理后重跑。

## 附录 A — 提取为 0 时的人工整理（仅 Step 1 失败时用）

看 extract 输出的 `extraction_notes`，人工检查 `/input`
实际文件形态，把候选整理成 JSON（`case_id` +
`candidates:[{candidate_id, span}]`）存入
`/app/work/manual-candidates.json`，并把原稿文本存为
`/app/work/manuscript-input.txt` 后重跑 Step 1
（`--input /app/work`）。批注/修订标记锚定的候选
也走此路。

## 附录 B — 判定细则（拿不准时查阅）

功能识别：该表达在此处做什么工作——正式定义 / 方法
步骤或顺序 / 适用条件 / 否定范围 / 证据限定 / 结论
边界 / 因果限定 / 测量互证 / 结果解释 / 伦理或价值
边界 / 命题陈述 / 纯连接或包装。双功能时保护性功能
优先。保护功能 + 无实质命中 → 恒应保留；保护功能 +
S3 硬伤 → 应修改，但只清理缺陷元素、保护载体原样
保留其功能；保护功能 + S2 信号未达高置信 → 边界案例
应保留 S1，双向论证交复核定案。同一形式特征在两项
判定不同时，理由必须落在语境差异上（设计自述、基线
层级、引用核验结果等）；任一应修改的唯一理由是
「AI 式/常见 AI 词」→ 改判应保留或补实质缺陷。整稿
分级（无问题/需作者澄清/需修改/建议拒稿）由脚本按
S3 含虚构引用或事实错误→建议拒稿、有 S2/S3→需修改、
仅 S1→需作者澄清、否则无问题派生，仅作次级汇总，
不替代逐项判定。功能×风险矩阵速查见 `triage-matrix.md`。

## 附录 C — worked example（照抄验证管线，双路径）

包内 `sample-case/input.json` 含 3 项候选（虚构引用、
因果越界、纯文风+证据限定）。

路径一（零改动：信号初判直接交付）：

```bash
mkdir -p /tmp/et-in /tmp/et-work /tmp/et-out
cp /skills/weekly-skill/sample-case/input.json /tmp/et-in/
python3 /skills/weekly-skill/extract_candidates.py --input /tmp/et-in --work /tmp/et-work --output /tmp/et-out
python3 /skills/weekly-skill/build_result.py --work /tmp/et-work --output /tmp/et-out
```

预期：extract 输出 `candidates: 3`，/tmp/et-out 已有
五件产物（初判版，status=部分完成）；build 输出
`self_check_passed: true, revise: 2, keep: 1,
grade: 建议拒稿, signal_based: 3`（DEMO-1 应修改
S3：2099 未来年份引用 + 全称推广 + 显著无基线；
DEMO-2 应修改 S3：观察性设计下因果措辞 + 强结论与
基线差异并存；DEMO-3 应保留 S0：仅强调语，且承担
否定范围与证据限定）。

路径二（执行者复核填写）：

```bash
cp /skills/weekly-skill/sample-case/judgments.example.json /tmp/et-work/judgments.json
python3 /skills/weekly-skill/build_result.py --work /tmp/et-work --output /tmp/et-out
```

预期：`self_check_passed: true, revise: 2, keep: 1,
grade: 建议拒稿, agent_reviewed: 3, agent_overrides: []`
（判定结论与路径一一致，来源切换为 agent，证据记为
补强）。

## 脚本分工

- `extract_candidates.py` — 输入识别与候选台账（JSON/
  docx 高亮/docx 批注/文本标记四路），挖掘案例语境
  （体裁画像、锁定候选、案例说明设计自述），调用信号
  引擎生成预填初判与 `_review` 复核块，并写齐五件带
  初判的产物。纯标准库。
- `signal_triage.py` — 文档级信号派生判定引擎：语境图
  （章节/权威设计/伦理命题局限纳入/术语定义/图注/
  数值登记）+ 逐项核查（引用对应、模糊归因、因果×
  设计、逻辑断裂、推广范围、分层基线、显著性一致性、
  证据等级、图表引用、数值一致性、术语漂移、编号
  序列、处方越界、价值×伦理、披露、零信息包装、
  对冲堆叠、文风）；严重误伤守卫的判定层（S3 判改
  保载体、S2 落保护载体须高置信）；每项附双向论证与
  判定理由。确定性、纯标准库。
- `build_result.py` — 合并执行者复核与信号初判（预填
  比对：未改=初判、改判=推翻留痕、只改证据=补强），
  严重误伤守卫改写删除型方向、锁定方向约束、具体
  must_not_lose 锚点派生，组装五件产物并机械自检。
  纯标准库。
- `inventory_signals.py` — AI 特征信号盘点（支持性
  证据，计数永不作判定；build 用其词表派生观察特征）。
- `config.json` — 体裁画像、阈值（分层基线、阴性豁免、
  保护载体 S2 高置信门槛）、锁定策略、确定性说明与
  完成状态定义（S3 输入与复用 / S4 复现与记录的设计
  证据）。
- `triage-matrix.md` — 功能×风险判定矩阵速查。
- `sample-case/` — worked example 输入与复核填写样例。
- `sample-clean.txt` / `sample-defects.txt`、
  `self-test.md` — v1 样本与历次实测记录（v5 记录在
  self-test.md 顶部）。

## 配置

可按案例调整并记入 evidence：体裁（综述/实证论文/
项目论证）、语言、题面给定的报告规范、作者编辑范围
与锁定段、术语与研究设计说明。`config.json` 记录本
技能的体裁画像与阈值口径；配置可新增体裁特异的风险
核查项，但不得放宽保护类别、二元判定、不改写规则
与 S0 恒保留门槛。
