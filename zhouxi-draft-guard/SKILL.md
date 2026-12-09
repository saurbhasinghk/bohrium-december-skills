---
name: slot-compiler-draft-guard
description: Draft a scientific discussion from a research record and a source-tagged outline by compiling sentences from typed evidence atoms instead of writing freehand — materials are parsed into atoms (finding/negative/boundary/limitation/suggestion/question/locked/damaged) with number tokens and negation polarity, a Claim Strength Index computed from design features (randomization, control, sites, sample size, directness, observational/pilot penalties) selects the verb tier, a slot grammar with exactly one qualifier slot generates each sentence so hedge stacking is impossible by construction, outline questions compile only into open-question frames (never defects), limitations live in one home paragraph, and every agent-edited sentence is audited against its atom (numbers, polarity, causal tier, hedge count, disclaimer chains, ungrounded/repeated limitations, locked text) with automatic fallback to the compiled sentence on any hard fidelity break. Use when drafting (not revising) a discussion from materials, where over-cautious prose must be prevented at generation time.
---

# 讨论起草防御预防：证据原子槽位编译器（zhouxi）

## 主路径（先跑这一条命令）

```bash
python3 /skills/weekly-skill/draft_compile.py --auto --input-dir /input --work-dir /app/work --out-dir /app/output
```

这一条命令不需要替换任何占位符：脚本从 `/input/case.json` 读取
`case_id` 与 `output_contract`（字段名兼容 `caseId`/`outputFields`
等常见写法），自动发现研究记录、来源状态提纲与文体/字数要求
（`case.json` 结构化字段优先，其次 `/input/task.md` 与
`/input/materials/` 下的文本文件）。结果直接写到
`/app/output/result.json`。

1. 首跑即产出契约齐全的临时完整产物集：`/app/work/atoms.json`
   （证据原子与设计特征、CSI）、`/app/work/slots.tsv`（逐原子槽位
   表，已用编译句预填）、`/app/work/audit.json`（逐句审计）、
   `/app/output/result.json`（含 `case_id` 与每个
   `output_contract` 字段）与 `/app/output/discussion.txt`。
   脚本打印 `MISSING:` 行点名未填契约字段与
   `SELF_CHECK: PASS/FAIL`。自这一刻起已有一份可交付讨论稿——
   改善它，不要推倒重来。
2. Agent 只改一个扁平文件：`/app/work/slots.tsv` 的
   `agent_sentence` 列（可润色编译句）、`paragraph` 列（段落归属）
   与 `decision` 列（`include`/`omit`；预填值已是结论，改动须在
   `note` 列写理由）。不要改 `atoms.json`、不要改输出 JSON、
   不要增删行。润色规则见下「改句规则」。
3. 组装并校验：

```bash
python3 /skills/weekly-skill/draft_compile.py build --input-dir /input --work-dir /app/work --out-dir /app/output
python3 /skills/weekly-skill/draft_compile.py verify --input-dir /input --out-dir /app/output
```

`build` 逐句把 Agent 句与所属原子对照审计：硬保真破裂（数字缺失/
虚构、极性翻转、因果升级、堆叠 hedging、免责链、待核实问题写成
缺陷、无据限制、锁定文本被改）自动回退编译句并记录结论；软标记
（空洞强化词、限制重复）保留但记入审计。组装后打印 `MISSING:`
与 `SELF_CHECK:`。交付条件：`verify` 打印 `VERIFY: PASS`。
`status=completed` 才算完成；`partial` 时按 `status_reason`
修复后重跑（至多 2 轮），不要手工改 `result.json`。无诚实来源
的契约字段保持 `null`、被 `MISSING:` 点名并强制 `partial`——
那是正确收尾，不是靠虚构填补的缺口。

以上就是全部主路径。以下为参考。

## 方法：原子先行，句子编译生成

防御性表达不在成稿后删除，而在生成时无处安放：

- **证据原子**（`atoms.py`）：记录逐句分类为
  finding / negative / boundary / limitation / suggestion /
  locked / damaged / context，每原子携带数字 token（整词多重集）、
  否定极性（子串陷阱「未来/未必/不仅/不排除」先剥离再判极性）、
  限制术语。提纲按来源状态分类：事实 / 待核实问题 / 建议；
  状态不明一律按待核实问题处理；提纲事实的数字与记录不符记为
  冲突（记录胜出）；提纲建议与记录建议重叠者去重。编码损坏
  （mojibake）原子隔离，永不进正文。
- **主张强度指数 CSI**（公式，非查表）：随机 +2、对照 +2、多点
  +1、直接测量 +1、n≥100 +1、n<30 −1、观察性 −2、探索性 −1；
  ≥4 strong、2–3 moderate、0–1 preliminary、<0 association。
  动词档位由 CSI 决定：strong 直陈（「本研究中，X 提高了
  18.6%」）、moderate「结果提示」、preliminary「初步结果提示」
  （恰一个限定词）、association 只用相关表述、因果动词被审计
  判为升级。
- **槽位语法**（`compiler.py`）：finding 原子抽取
  主体/方向/幅度/统计量槽位后按档位模板编译；语法只有一个
  qualifier 槽位，堆叠 hedging 在编译产物中结构上不可能。
  negative 原子原样保留极性与数字（阴性结果是发现，不是
  弱点）；limitation/boundary 原子只进归宿段（第 3 段），全稿
  只出现一次；question 原子只编译为开放问题框架（「X 是否…，
  尚待后续研究验证」）或按结论省略，缺陷措辞（缺陷/未控制…）
  被审计判为 question_as_defect；suggestion 进结尾段；
  locked 原子逐字通过并排在段末。槽位抽取失败时回退到
  「去防御修饰的原子句」并在结论中标注 `cleaned_fallback`。
- **逐句审计与改写建议**：每句（编译句与 Agent 句同等）对原子
  审计——限定词计数（最长优先非重叠跨度）、空洞强化词
  （带 p 值的统计「显著」豁免）、免责链（自评致歉/先扩大再
  否认/不排除…可能性/空洞谨慎呼吁）、数字保真（原子数字必须
  存活、不得虚构新数字）、极性保真、因果档位、无据限制
  （限制术语不在记录中）、限制重复、锁定文本逐字。硬标记的
  改写建议就是该原子的重编译句，写在 `audit.json` 与
  `evidence.sentence_audit` 中。
- **逐原子结论，无待定桶**：每个原子恰有一种结论——已写入-编译
  句 / 已写入-Agent 句通过校验 / 已回退编译句（保真兜底：原因）
  / 已省略-提纲与记录冲突 / 已省略-事实已由记录原子承载 /
  已省略-背景句不进讨论 / 编码损坏-隔离。

## 改句规则（Agent 填 slots.tsv 时遵守）

- 只能润色表达：调整语序、衔接词、段落归属；原子数字逐字
  保留（`18.6%` 不得变 `25%`、CI 与 p 值不得丢），极性不得
  翻转（「无统计学意义」不得改成「显著提高」）。
- 每句至多一个限定词；不得加入记录没有的限制、混杂因素或
  疑虑（饮食/季节等未报告因素一律不写）；观察性档位不得用
  导致/引起等因果动词。
- 待核实问题只能保持开放问题措辞或省略，不得改写成缺陷、
  不足或「未控制」。
- 真实设计边界、阴性结果、量化不确定性、适用条件、作者的
  后续建议是必要科学限定，永不视为防御性表达，不得为压缩
  字数删除；超字数时先删冗余衔接，永不删边界与阴性结果。
- 锁定句逐字保留；输出语言与材料一致（中文材料中文稿，
  英文材料英文稿），不借起草翻译。
- 提纲与记录冲突时以记录为准，冲突记入 uncertainties，
  不得把提纲数字写进正文。

## 失败兜底

- 材料缺失某类信息（如无样本量）：只编译有据原子，缺口写入
  `uncertainties`，绝不补 plausible 数值或通用限制。
- 字数要求无法在不删边界的前提下满足：保留边界、最小幅度
  超限并在 `status_reason` 说明。
- 管线异常：脚本捕获后仍写出 `partial` 的 `result.json`
  （含 case_id、空正文、失败原因），不虚构正文。
- 脚本不可用时不得声称做过机械审计：按上述审计清单人工逐句
  核对并在 uncertainties 中声明。

## 输入与输出契约

输入（主路径自动发现）：`/input/case.json`（`case_id`、
`output_contract`、研究记录、提纲、要求；兼容常见字段别名）、
`/input/task.md`、`/input/materials/` 下 `.txt/.md/.json`。
提纲可为结构化列表（text+status）或带标签文本（事实/待核实/
建议、疑问句式）；状态不明按待核实处理。

输出直接写到 `--out-dir`（默认 `/app/output`）：`result.json`
含 `case_id` 与运行时 `output_contract` 的**每个**字段——
统一外层为 `case_id`；`result`（`text` 完整讨论正文、仅含
可编辑散文不附来源表/自评表，`word_count`，`language`）；
`evidence`（设计特征、CSI 与档位、逐原子结论、逐句审计含
改写建议）；`status`（completed/partial）与 `status_reason`；
`uncertainties`。契约其他字段按诚实别名填充（text/discussion/
正文、evidence/drafting_notes、summary、word_count、checklist
等），无诚实来源者保持 `null`、列入 `unfilled_contract_fields`
并打印 `MISSING:`。另产出人读版 `discussion.txt`。

## 配置与限制

可调项记入 evidence：`--input-dir/--work-dir/--out-dir`（默认
`/input`、`/app/work`、`/app/output`）；CSI 权重与词表在
`atoms.py` 顶部（单一调整点），槽位模板在 `compiler.py`。
依赖：Python 3 标准库，无第三方包、无联网、无凭据。已知
限制：槽位抽取覆盖常见科研句式（主体+方向+幅度+统计量），
生僻句式回退到去修饰原子句；词表为中英科研写作常用集，
未收录的防御性说法靠 Agent 按改句规则自查。复用：换案例
只换 `/input` 内容，主路径命令不变。
