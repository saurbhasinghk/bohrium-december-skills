# Self-Test — AI 特征语境判别

## v5 迭代实测（2026-12-09，针对 v4 attempt 151151 = 55.0）

平台反馈：v4 attempt 151151 = 55.0（v1–v3 均 0.0），
全平台最高 76.6667。scoringDetails.summary 仅分档文案
「Partial credit — push your agent for a more complete,
genuinely-derived solution」，execLog 为空，resultsJson
仅 harbor_reward 0.55，无逐项诊断。封顶归因来自题面
评分结构（T=0.4R+0.2V+0.4S；严重误伤封顶
R=min(40, R2+R3+R4)）+ v4 代码审计，五处病灶与修复
见 SUBMISSION.md v5 节。

v5 自测（合成真值集 + 行为路径，全部真实运行）：

批次一（三体裁真值集 + 行为路径）28 项断言全 PASS：
- 医学（C01 型 8 候选）：未来年份+无对应条目引用→
  应修改 S3；阴性结果「未观察到…显著差异（p=0.42）」
  →应保留（基线豁免生效）；RCT 语境汇总结果→应保留；
  「高级别证据…全部人群」→应修改（scope_generalization）；
  「值得注意的是，这一发现至关重要」→应修改 S1
  （零信息包装）；显著配 p=0.08、非显著配 p=0.03
  双向→应修改；对冲三重堆叠→应修改 S1；14 项自检
  全过。
- 生态（C02 型 4 候选）：比较句分层基线同节命中
  （412/268/155 g/m²）→应保留；测量互证→应保留且
  功能识别为测量互证；「全国各地…全面推广」→应修改
  （scope_generalization）；图2 无图注→应修改
  （factual_error）。
- 社会学（C03 型 6 候选）：核心命题→应保留；伦理
  边界→应保留且锁定标记正确；受访者归因→应保留
  （不误报模糊归因）；「社会资本就是指日常交往频率」
  与原定义漂移→应修改；「所有社区都应当强制推行」
  与自述伦理边界冲突→应修改；样本限定→应保留；
  体裁挖掘=sociology。
- 行为路径：推翻 C03-4→derivation=agent 且记入
  agent_overrides；补证据 C03-5→agent 且判定不变；
  推翻阴性载体为应修改→方向为「只清理缺陷元素…
  否定范围载体原样保留」，severe_harm_guard_passed
  为真；执行者写入删除型方向→守卫改写并记
  severe_harm_guard_rewrites；judgments 写坏→回退
  信号初判、覆盖完整；重跑 build 逐字节一致；五件
  产物齐全。

批次二（鲁棒性）10 项断言全 PASS：docx 黄色高亮
提取 2 候选且观察性语境因果越界判改、阴性句保留；
锁定候选被推翻为应修改→方向约束为「需作者澄清
（锁定范围）…」，locked_directions_constrained 为真；
v4 worked example（judgments.example.json）回归：
三项判定/等级与样例一致、整稿建议拒稿、自检全过；
纯文本 [CANDIDATE] 输入提取 1 候选且 span 去前缀
锚定；空输入→status 如实标失败、无假产物。

平台布局模拟（独立 weekly-skill 目录、SKILL.md 原文
命令）：路径一 extract 输出 candidates: 3、五件产物
齐全（初判版 status=部分完成），build 输出
self_check_passed: true, revise: 2, keep: 1,
grade: 建议拒稿, signal_based: 3；路径二
agent_reviewed: 3, agent_overrides: []，与 SKILL.md
预期一致。

测试中发现并修复的真实缺陷（修复后全绿）：
1. 阴性显著性识别窗 {0,12} 过窄：「未观察到两组在
   不良事件发生率上存在显著差异」间隔 13 字漏检，
   误判显著性矛盾 S3——正是严重误伤模式。已扩窗至
   {0,24} 并补「不存在显著/无统计学意义」。
2. 图注识别误吞正文：CAPTION_RE 把「图2显示…」段
   注册为图注，图2 引用永不报缺。已加动词排除。
3. 术语提取尾字污染：「社会资本就是指」提取为
   「社会资本就」，与注册定义不匹配，漂移永不触发。
   已去尾字并改用内容二元组重叠判漂移。
4. 词表缺口：全部人群/高级别证据/全国各地/有益
   未入词表，证据等级与全称推广漏检；处方核查缺
   质性设计与有限样本分支，生态强处方只到冲突级。
   已补齐。
5. 执行者推翻保护载体为应修改时，派生方向未带
   载体保留措辞，自检 severe_harm_guard_passed 为
   假。已改为保护功能一律载体保留方向，守卫改写
   条件同步加强。
6. 输入目录中的 expected/answer/scoring 类文件会被
   案例语境挖掘误读（样例 expected.json 的设计自述
   被当权威语境）。已排除此类文件并记入 notes。

仍存边界：合成真值集为自备短文本，未覆盖真实长稿
的全部语境形态（远距离指代、隐喻命题、表格图片
数值）；词表启发式以中文为主；S2 落保护载体的高
置信门槛为保守取向，个别真实缺陷会降为边界案例
等待复核——严重误伤封顶下的有意权衡。平台固定
案例表现以评测为准。

## v4 迭代实测（2026-12-08，针对 v3 回放仍 0 分）

v3 失效诊断：v3 attempt 150969 grader 评语仍为
"did not find a complete, genuinely-derived solution"。
v3 的保守默认（未填→应保留/S0/「未核查」）是隐患：
回放 Agent 若未认真填写 judgments，产物是「全部保留
+ 未核查」的空壳——形式完整但无真实判定内容，grader
判非 genuinely-derived。平台最高 76.67，说明路径可通，
问题在产物内容而非包结构。

v4 改动（「信号派生判定」）：新增 `signal_triage.py`
信号引擎，提取时即对每项候选做机械核查并派生带
置信度的初判（derivation: signal_based）：引用抽取
（作者-年份括号式/叙述式、编号式、DOI）与稿内参考
文献表逐条对应；因果措辞×研究设计自述匹配；显著性
断言与 p 值一致性；逻辑断裂（强结论与相邻段自承
混杂并存）；推广范围；比较基线（引用只有通过对应
核验才算基线）；披露完整性；处方越界；绝对确定性；
文风信号与保护功能识别。判定规则写死：硬伤信号→
应修改 S2/S3（按类型定级）；仅文风→应保留 S0；信号
冲突→应保留 S1 待复核；无信号→应保留 S0。SKILL.md
Step 2 改为复核清单（同意不填 / 推翻填 verdict+一句
理由 / 补证据换原文引句），30 秒判定法保留。build
合并规则：执行者填了判定的项以执行者为准
（derivation: agent，推翻初判记入 agent_overrides 与
uncertainties），未填项采用信号初判（evidence 含候选
句引句与命中细节），不再产出「未核查」空壳；每项
产物含 derivation/confidence/signal_provisional 完整
核查记录。自检新增 signal_coverage_complete /
derivation_marked / evidence_traceable。

真实运行结果（合成样本，非固定案例成绩；测试电池
36 项断言全 PASS）：

1. **零填写 worked example**：extract 输出
   `candidates: 3, signal_provisional: {revise: 2,
   keep: 1}`，临时产物已带真实初判（status=部分完成）；
   build 输出 `self_check_passed: true, revise: 2,
   keep: 1, grade: 建议拒稿, signal_based: 3`。
   DEMO-1 应修改 S3 high（引用「Smith et al. 2099」
   未来年份 + 全称推广「所有人群」+ 显著无基线）；
   DEMO-2 应修改 S3 high（因果措辞「导致/证实」而
   段 2 自述观察性 + 强结论与基线差异并存）；
   DEMO-3 应保留 S0 high（仅强调语，保护功能=否定
   范围与证据限定）。evidence 均含候选句引句与具体
   命中细节（年份、段号、措辞原文）。
2. **执行者推翻一项**：DEMO-2 改判应保留/S0 并写复核
   理由 → derivation=agent、agent_overrides 含
   DEMO-2、uncertainties 记录「推翻信号初判（应修改
   /S3）」，其余两项保持 signal_based，信号核查
   记录保留可回溯。
3. **执行者全填（judgments.example.json）**：全项
   derivation=agent、revise 2 / keep 1 / 建议拒稿，
   与 v3 结论一致，agent_overrides 为空。
4. **参考文献表对应四情形**：对应条目（Chen 2021）
   不报；缺条目（Wang 2020）S3；编号 [9] 超 3 条
   S3；作者在表年份差 1 年（Li 2019 vs 表中 2018）
   → 应保留 S1、signal_conflict=true。
5. **p 值一致性**：「差异显著（P=0.08）」→ S3
   factual_error；「无显著差异（P=0.03）」→ S3
   factual_error；「差异显著（P=0.01，95% CI）」→
   应保留。测试中发现并修复真实缺陷：句子切分曾把
   小数点（0.08）误作句界、破坏 p 值匹配，现已保护
   数字间小数点。
6. **因果×设计**：因果措辞且设计未明 → 应保留 S1
   冲突待复核；随机对照语境下因果措辞不误报越界；
   观察性自述下因果措辞 S3（DEMO-2、docx 回归）。
7. **跨体裁合成**：生态学式「两种独立测量排序相同、
   互为印证」→ 应保留（测量互证）；「观察性样地调查
   后应立即在所有保护区全面推广」→ 应修改（处方
   越界）。社会学式命题陈述、伦理边界（知情同意）
   → 应保留（无严重误伤）；「毫无疑问必然适用于
   一切社会形态」→ 绝对确定性冲突标记。
8. **坏 JSON judgments**：回退信号初判（DEMO-1 仍
   应修改 S3）、format_valid=false、status=部分完成，
   四件产物字段齐全。
9. **docx 回归**：合成 docx 两处黄色高亮正确提取；
   观察性语境下「治疗导致评分下降，已被证实有效」
   → 应修改；「在本样本量下未观察到严重不良事件」
   → 应保留 S0。
10. **平台布局模拟**：包复制到真实 /skills/weekly-skill，
    用 SKILL.md 原文命令（/input、/app/work、
    /app/output）跑通双路径：零填写 signal_based: 3、
    样例填写 agent_reviewed: 3，两路自检均 true；
    附录 C 命令逐字重跑一致。build 重跑 result.json
    逐字节一致（确定性）。
11. **兼容与回归**：v2 旧 9 字段 judgments（risk_checks
    子表、revise/keep 别名、数字等级）归一化正确、
    derivation=agent；extract 重跑不覆盖已填
    judgments；inventory_signals 对 sample-clean /
    sample-defects 输出与 v1 记录一致。

仍存边界：信号词表为启发式（因果/设计/推广以中文
为主，英文仅覆盖显著性与部分设计词；引用/DOI/p 值
模式与语言无关）；比较基线窗口为候选段内 ±2 句，
数值只在表格或远处段落时可能误报缺失基线（以
S2/medium 呈现，靠执行者复核推翻）；参考文献表解析
依赖表头与条目形态，异形排版可能漏检对应关系；
多段长程回溯（C03 型命题链）靠设计标记全稿扫描 +
相邻段窗口，未做命题级语义追踪。信号初判是机械
派生的下限保障，语境误读的纠正仍依赖执行者复核
质量。平台固定案例表现以评测为准。

## v3 迭代实测（2026-12-08，针对 v2 回放仍 0 分）

v2 失效诊断：v2 attempt 150920 grader 评语仍为「未找到
完整、真正推导出的解」。v2 虽有提取+组装脚本与兜底，
但回放路径对 Agent 仍太重：judgments 模板每项要求填
9 个字段（含 8 项 risk_checks 子表），SKILL.md 主路径
含 Step 0–5 与长篇判定框架；Agent 在有限步数预算内
容易中途耗尽或填错格式，产物完整性仍靠 Agent 手工
拼装的字段齐全度。另发现三个交付层缺陷：extract 只
写 result.json 一件临时产物（停在中途即不完整）且
status 用英文 partial；句子切分误切 "et al." 导致候选
句截断；docx 相邻高亮合并成一项。

v3 改动（「最短路径优先」）：SKILL.md 开头即 3 步必做
路径——Step 1 一条命令提取（脚本写齐四件临时产物并
生成可直接编辑的 judgments.json）；Step 2 Agent 只填
verdict/severity/evidence 三个字段（30 秒判定法 + 八项
风险速查表 + 4 行定级门槛，细则移附录）；Step 3 一条
命令组装。build_result.py 自动派生 observed_features
（盘点词表）、contextual_function（语境规则）、risk_hits
（evidence 缺陷词，含否定过滤）、must_not_lose（功能
载体+数值锚点）、handling_direction（分级模板）、
汇总与整稿分级；归一化 verdict/severity 别名、数字
等级、evidence 列表/字典形态、judgments 裸列表/映射
形态，连 judgments.json 不可解析也产出四件契约完整
产物并逐条点名缺项。extract 修复句子切分（保护
et al. 等缩写）、docx 相邻高亮按句拆分、临时产物
四件齐全且 status 中文化、重跑不覆盖已填 judgments。
真实运行结果（合成样本，非固定案例成绩）：

1. **worked example（3 字段样例）**：extract 输出
   `candidates: 3` 且 /app/output 已有四件临时产物；
   build 输出 `self_check_passed: true, revise: 2,
   keep: 1, grade: 建议拒稿, missing_judgments: []`；
   DEMO-1 应修改 S3（派生命中 factual_error /
   fabricated_or_unverifiable_citation / missing_baseline
   / scope_generalization）、DEMO-2 应修改 S3
   （causal_overreach / logic_break）、DEMO-3 应保留
   S0（仅 style_packaging_only，功能派生为否定范围
   与证据限定）；派生特征/功能/方向/不可损失均与
   v2 手工判定一致。
2. **懒 Agent 模拟**：只填 1/3 项 → 四件产物齐全、
   `missing_judgments: [DEMO-2, DEMO-3]`、未填项保守
   应保留/S0 且 evidence 标「未核查」；完全不填 →
   3 项全点名、契约字段无一为空；judgments.json 写成
   坏 JSON → 仍产四件产物，uncertainties 首条点名
   unparseable。三种情形 result.json 五顶层字段与逐项
   必备字段均完整。
3. **格式容错**：裸列表 judgments + verdict="revise" +
   severity=3（数字）+ evidence 列表/字典形态 + 清单外
   编号 XX-9 → 前两项正确归一化为应修改 S3 并派生
   风险命中，XX-9 被忽略并点名，缺项 DEMO-3 保守
   默认。部分字段情形（只填 verdict / 只填 severity /
   只填 evidence）→ 按已填字段派生其余（应修改 S2 /
   应修改 S3 / 应保留 S0），缺项与「应修改未点名风险」
   均逐条写入 uncertainties。
4. **docx 回归**（/tmp 合成 docx，3 处黄色高亮含同段
   相邻两句）：extract 输出 `case_id: C09, candidates: 3`，
   相邻高亮正确拆为 C09-1/C09-2，句子上下文完整
   （et al. 不再截断）；不填判定 build 仍产四件产物。
5. **平台布局模拟**（包复制到独立 weekly-skill 目录、
   SKILL.md 原文命令）：extract+build 全 PASS，四件
   产物齐全，result.json 可解析且候选数一致；build
   重跑逐字节一致（确定性）。
6. **兼容回归**：v2 旧格式 judgments（9 字段+
   risk_checks）仍被接受且自检通过，旧字段优先于
   派生；extract 重跑不覆盖已填 judgments.json；
   inventory_signals.py 对 v1 两样本输出与 v1 记录
   一致（clean 对冲堆叠 0；defects 对冲堆叠 1、强调 1、
   模糊归因 1）。

v3 仍存边界：语义判定（硬伤识别）仍由回放 Agent 在
Step 2 完成，脚本保证产物完整、派生字段机械一致与
缺项点名，不保证判定正确；risk_hits 由 evidence 缺陷
词派生，evidence 若把命中写成否定式长句可能漏计
（自检以「应修改未点名风险命中」标记待复核）；
contextual_function 为规则派生，罕见语境功能可能
归类粗糙（Agent 可在 judgments 中自愿补填该字段
覆盖派生）；docx 锚点依赖 highlight/shading 标记，
批注式锚定走附录 A 人工整理；引用核实限于稿内
参考文献表对应，外部数据库核查不在脚本范围。

---

## v2 迭代实测（2026-12-08，针对 v1 回放 0 分）

v1 失效诊断：v1 只有散文式流程与信号盘点脚本，没有解析
固定案例输入（Word 黄色高亮 / input.json 候选清单）的提取
脚本，也没有产物组装与机械自检；回放 Agent 须临场 improvisation
提取候选与拼 result.json，产物不完整即被判「未找到完整解」。

v2 新增 `extract_candidates.py`（JSON 清单 / docx 高亮 / 文本
标记三路提取 + 临时结果）与 `build_result.py`（组装四件产物 +
覆盖/二元/等级一致/字段齐全自检 + 保守修复兜底），SKILL.md
改祈使式编号命令并加入八项风险核查与写死定级门槛。真实运行
结果如下（合成样本，非固定案例成绩）：

1. **三类合成文本全链路**（`sample-case/`：虚构引用、因果越界、
   纯文风+证据限定）：extract 输出 `candidates: 3`；填入
   `judgments.example.json` 后 build 输出
   `self_check_passed: true, revise: 2, keep: 1, grade: 建议拒稿,
   repairs: 0`；DEMO-1 应修改 S3（命中 factual_error /
   fabricated_or_unverifiable_citation / causal_overreach /
   missing_baseline / scope_generalization）、DEMO-2 应修改 S3
   （factual_error / causal_overreach / logic_break）、DEMO-3
   应保留 S0（仅 style_packaging_only 形式命中，保护证据边界）。
   四件产物齐全，result.json 含统一五字段与逐项全部字段。
2. **docx 高亮提取**（/tmp 合成 docx，2 处黄色高亮）：extract
   输出 `case_id: C09, candidates: 2`（由文件名与高亮正确派生
   C09-1/C09-2，含句子上下文与段落定位）。
3. **兜底路径**（同 docx 案例不填 judgments）：build 仍产出
   四件产物，status=部分完成并逐条列 12 处保守修复，判定
   保守为应保留/S0，无编造、无零产物。
4. **信号脚本回归**：`inventory_signals.py` 对 v1 两样本输出
   与 v1 记录一致（clean 样本 hedge_stacking 0；defects 样本
   检出对冲堆叠等信号）。

v2 仍存边界：语义判定（功能识别、风险命中）仍由回放 Agent
按 Step 2 填写，脚本只保证产物完整与机械一致，不保证判定
正确；docx 高亮识别依赖 highlight/shading 标记，若案例改用
批注或修订标记锚定候选，须走 Step 0 的人工整理路径；引用
核实限于稿内参考文献表对应，外部数据库核查不在脚本范围。

---

两个自备样本各模拟一次完整判别：先跑 `inventory_signals.py`
盘点信号，再按 SKILL.md 的三项测试（功能 / 缺陷 / 反事实）
逐候选给出二元判定。样本为自备文本，不代表平台固定案例
（C01–C03）的成绩。

## 样本 A：干净的学术段落（`sample-clean.txt`）

生态学结果段落，形式特征齐全（编号、比较句、限定语、
互证句、适用边界），但每个特征都承担真实功能。

### 脚本真实输出

```
================================================================
AI-FEATURE SIGNAL INVENTORY (support only — not a verdict)
================================================================
INVENTORY ONLY — signal counts are not verdicts. Whether a flagged expression is an editorial problem is decided by the contextual triage tests in SKILL.md.
characters: 246   sentences: 9

-- hedge stacking (sentences with >=2 hedge markers): 0

-- generic transitions: 0 markers, 0.0 per 1000 chars

-- emphasis markers: 0

-- vague attribution (no citation in sentence): 0

-- comparisons WITH numeric/citation baseline: 2
   L1 ['比…高/低（比较结构）'] :: 处理组地上生物量比对照组高 23%（图 2，n=36，P=0.004）。
   L1 ['低于'] :: 上述结果仅适用于年降水量低于 600 mm 的样地，湿润年份的响应不在本研究范围内。

-- comparisons WITHOUT baseline in sentence: 1
   L1 ['显著'] :: 在本样本量下，未观察到物种丰富度在处理组与对照组之间的显著差异。

-- list parallelism
   enumerations: 1
   L1 :: 本研究在 2019—2023 年对 12 个固定样地进行逐年调查。每个样地的处理流程为：（1）清除地表枯落物；（2）按 1 m × 1 m 样方记录物种组成；（3）采集地上生物量并烘干至恒重后称量。处理组地上生物量比对照组高 23%（图 2，n=36，P=0.004）。在本样本量下，未观察到物种丰富度在处理组与对照组之间的显著差异。样方调查与无人机影像估算得到的生物量变化趋势一致，两种方法的年际排序相同。上述结果仅适用于年降水量低于 600 mm 的样地，湿润年份的响应不在本研究范围内。
   scaffolds （首先/其次/最后…): 0
   、-triplets: 0

Reminder: presence of a signal does not make an expression an editorial problem, and absence does not clear one. Judge function and defect in context.
```

### 逐候选判别

| 候选 | 观察到的特征 | 判定 | 语境功能与依据 | 处理方向 |
|---|---|---|---|---|
| K-1「（1）清除…（2）记录…（3）采集…烘干至恒重」 | 编号列举（脚本 enumerations 命中） | 应保留（S0） | 方法步骤顺序：清除→记录→采集称量是不可交换的操作序，编号承载顺序信息 | 保护方法顺序；编号不得删除或打乱 |
| K-2「比对照组高 23%（图 2，n=36，P=0.004）」 | 比较句（脚本归入 WITH baseline） | 应保留（S0） | 结果陈述：基线（对照组）、数量（23%）、证据链接（图 2 与 P 值）齐全，比较句本身就是结果 | 保护比较基线与证据链接 |
| K-3「在本样本量下，未观察到…显著差异」 | 限定语+否定（脚本因「显著」归入 WITHOUT baseline） | 应保留（S0） | 阴性结果+样本限定：「未观察到」是否定范围，「在本样本量下」是证据边界；脚本的基线标记是盘点噪声——本句的功能正是声明无显著差异，句内本不应有正向基线 | 保护否定范围与样本限定；不得改写为「无差异」的绝对断言 |
| K-4「两种方法的年际排序相同」 | 互证式陈述 | 应保留（S0） | 测量互证：样方调查与无人机估算两条独立证据链的一致性声明，是证据结构而非复述 | 保护互证关系；两方法须保持并列可比 |
| K-5「仅适用于年降水量低于 600 mm 的样地…不在本研究范围内」 | 条件式比较（脚本归入 WITH baseline） | 应保留（S0） | 适用边界：结论的适用条件与外推禁区，是结论边界的载体 | 保护适用条件；任何润色不得放宽或删除该边界 |

小结：5 个候选全部应保留。样本 A 验证的核心点是
K-3——脚本信号（「显著」无句内基线）与编辑判定
（应保留）方向相反，证明盘点不能代替语境判别；
机械按信号判错会在此造成严重误伤（削弱阴性结果的
限定）。

## 样本 B：缺陷密集段落（`sample-defects.txt`）

走访调查式的观察性材料，却通篇使用因果断言、无基线
排序、模糊归因与全面推广的管理处方；形式特征与真实
缺陷高度重叠，但每个判定仍须落到具体缺陷上。

### 脚本真实输出

```
================================================================
AI-FEATURE SIGNAL INVENTORY (support only — not a verdict)
================================================================
INVENTORY ONLY — signal counts are not verdicts. Whether a flagged expression is an editorial problem is decided by the contextual triage tests in SKILL.md.
characters: 207   sentences: 10

-- hedge stacking (sentences with >=2 hedge markers): 1
   L1 ['可能', '或许', '一定程度上'] :: 该效应可能在一定程度上或许提示了某种潜在的关联。

-- generic transitions: 0 markers, 0.0 per 1000 chars

-- emphasis markers: 1
   L1 ['值得注意的是', '至关重要'] :: 值得注意的是，这一发现至关重要。

-- vague attribution (no citation in sentence): 1
   L1 ['研究表明'] :: 研究表明，这一现象具有广泛的代表性。

-- comparisons WITH numeric/citation baseline: 0

-- comparisons WITHOUT baseline in sentence: 2
   L1 ['显著'] :: 结果表明，施肥导致物种丰富度显著下降，该效应在各类农田中普遍存在。
   L1 ['相比', '明显', '更为', '最好'] :: 与传统方法相比，本研究采用的评估方法明显更为优越，效果最好。

-- list parallelism
   enumerations: 0
   scaffolds （首先/其次/最后…): 3
   L1 ['首先'] :: 首先，施肥改变了土壤环境；

   L1 ['其次'] :: 其次，物种组成随之变化；

   L1 ['最后'] :: 最后，生态系统功能受到影响。

   、-triplets: 0

Reminder: presence of a signal does not make an expression an editorial problem, and absence does not clear one. Judge function and defect in context.
```

### 逐候选判别

| 候选 | 观察到的特征 | 判定 | 语境功能与依据 | 处理方向 |
|---|---|---|---|---|
| D-1「施肥导致物种丰富度显著下降…普遍存在」 | 因果动词+显著性措辞+全称范围（脚本：比较无基线） | 应修改（S3，实质） | 缺陷：材料是三县走访调查（观察性），「导致」把关联写成因果；「显著」无任何统计量支撑；「普遍存在」把三县观察外推为全称命题。功能本应是结果解释，现为证据边界突破 | 因果强度须降至关联层级并给出统计依据，或由作者补受控设计证据（升级作者确认）；不可损失：观察到的关联方向本身 |
| D-2「研究表明，这一现象具有广泛的代表性」 | 模糊归因（脚本命中且句内无引用） | 应修改（S2，实质） | 缺陷：归因无来源——段内与文末均无可达引用，「广泛的代表性」无从核查 | 补具体引用并使代表性主张与引用范围对齐，或删除该归因句；不可损失：无（该句不承载本研究数据） |
| D-3「明显更为优越，效果最好」 | 程度排序（脚本：比较无基线） | 应修改（S2，实质） | 缺陷：与「传统方法」的比较无基线、无指标、无数值，读者无法核查优越在何处 | 补比较基线与指标数值，或把排序降为数据实际支持的陈述；不可损失：若数据确有方向性差异，保留其方向 |
| D-4「值得注意的是，这一发现至关重要」 | 强调语（脚本命中两标记） | 应修改（S1，轻处理） | 缺陷：强调指向空无——后文并无被强调的具体命题，整句零信息量，删除后论证无任何损失（反事实测试通过） | 清理该强调句；不可损失：无，其后的机制陈述独立成立 |
| D-5「首先…其次…最后…」三段 | 脚手架列举（脚本 scaffolds 命中 3） | 应修改（S1，轻处理） | 功能：三段是机制链断言（土壤→物种→功能），顺序由因果动词本身承载，脚手架词不额外携带顺序信息；缺陷仅在包装层 | 清理脚手架词；不可损失：三个命题及其断言顺序（命题真伪属 D-1 的问题，不在本候选处理） |
| D-6「可能在一定程度上或许提示了某种潜在的关联」 | 三重对冲堆叠（脚本命中 3 标记） | 应修改（S1，轻处理） | 缺陷：三个对冲词叠加只增加雾气不增加信息，读者无法判断主张强度；本材料为观察性，恰当强度是单一精确的关联级限定 | 收敛为一个与观察性证据相称的精确限定；不可损失：关联层级的强度——清理时不得反向加强为因果 |
| D-7「各地应立即全面推广停肥措施」 | 管理处方+全称范围 | 应修改（S3，实质/升级作者） | 缺陷：从三县走访直接推出「各地」「立即」「全面」的处方，处方范围远超证据范围，是观察性研究过度推出的管理推论 | 处方范围须收回至受研究系统并标明外推条件，或由作者补推广依据（升级作者确认）；不可损失：三县范围内的本地发现 |

小结：7 个候选全部应修改，但严重度分三档（S1 轻处理
×3、S2 实质 ×2、S3 实质/升级 ×2），处理方向各不相同。
样本 B 验证的核心点是：即便在缺陷密集文本里，判定
依据也始终是逐候选的语境缺陷（因果越界、无基线、
无来源、零信息），不是「AI 味浓度」；D-5 还演示了
同一跨度内「清理包装、保护命题载体」的分层处理。

## 本次自测说明了什么、没说明什么

- 说明了：盘点脚本在两个样本上均可运行并产出带锚点
  的信号清单（退出码 0；文件缺失时退出码 2 并报错，
  已实测）；三项测试能对同一形式特征（比较句、编号、
  限定语）在不同语境给出相反判定，且每次判定都能
  落到可回查的原文依据。
- 没说明：样本为自备短文本（单行、单段），未覆盖真实
  Word 高亮锚点的解析、多段长程语境（C03 型命题—伦理
  —方法回溯）与英文稿件；脚本词表为启发式，存在已知
  噪声（如 K-3 的基线标记），其作用限于盘点支持。
  平台固定案例的表现以评测为准。
