---
name: invariant-ledger-rewrite
description: Rewrite editor-flagged passages (E01–E08) of a scientific manuscript by first extracting a per-sentence semantic invariant ledger (numbers+units, negation polarity and scope, citations, entities, modality/status class, direction, conditions, exceptions), locating AI-style spans, then letting the agent rewrite sentence by sentence under those locks while a script validates every candidate, falls back to the original sentence when a hard lock breaks, and assembles drop-in replacements plus a fidelity checklist under case_id/result/evidence/status/uncertainties. Use when the passages to fix are already marked and the rewrite must genuinely improve expression without changing any fact, condition, citation placement, evidence relation or claim strength.
---

# 保真改写：语义不变量账本（zhouxi）

## 主路径（先跑这一条命令）

```bash
python3 /skills/weekly-skill/invariant_ledger.py pipeline --input-dir /input --workdir /app/work --outdir /app/output
```

这一条命令不需要替换任何占位符：脚本从 `/input/case.json`
读取 `case_id`、`output_contract` 与目标信息（兼容
`caseId`/`outputFields`/`targetIds` 等常见字段写法），并自动
发现 `/input` 下的文稿材料（`.docx`/`.txt`/`.md`/`.json`；
`case.json`/`task.md` 明示的文件优先，其次 `/input` 下的文稿
文件，多个文件的目标会合并）。结果直接写到
`/app/output/result.json`。

1. 首跑即产出契约齐全的产物集：`/app/work/invariants.json`
   （逐句不变量账本）、`/app/work/ai_spans.json`（AI 特征定位）、
   `/app/work/rewrite.tsv`（已用原句预填）、
   `/app/output/result.json` 与 `/app/output/fidelity_checklist.md`
   （逐句已有结论，`result.json` 含 `case_id` 与每个
   `output_contract` 字段）。自这一刻起已有一份可交付稿——
   改善它，不要推倒重来。
2. Agent 只改一个扁平文件：`/app/work/rewrite.tsv` 的
   `rewrite_sentence` 列（逐句改写，规则见下）；原句已清楚、
   无 AI 特征时保留原句并在 `note` 列写明保留理由（以
   `RETAIN:` 开头）。不要改其他文件、不要增删行。
3. 重跑同一条命令：脚本逐句校验锁、破锁句自动回退原文并记录，
   组装最终 `result.json` 并直接写到 `/app/output/result.json`，
   打印 `MISSING:` 行说明仍缺什么。最后校验：

```bash
python3 /skills/weekly-skill/invariant_ledger.py verify --workdir /app/work --outdir /app/output
```

`verify` 按 `--outdir` 定位结果并打印 `VERIFY: PASS`。
`status=成功` 才算完成；`部分完成` 时按逐句结论修复候选句后
重跑，不要手工改 result.json。无诚实来源的契约字段保持
`null`、被 `MISSING:` 点名并强制 `部分完成`——那是正确收尾，
不是靠虚构填补的缺口。

## 方法：账本先行，句级受限改写

改写不从"感觉"出发，而从账本出发。脚本对每句抽取并锁定：

- **数字/单位锁**：数字 token 按整词多重集比对（`12` ≠ `120`，
  `mg/L` ≠ `g/L`，区间与中文数词一并锁定），候选句必须逐项相等。
- **否定锁**：否定标记（未观察到/未/无/不…、not/no/never…）的
  极性与辖域；`未来/不仅/未必` 等子串陷阱已排除，不误判为否定。
- **引用锁**：作者—年份、`[12]`、`2020年` 等引用 token 逐字保留
  且不得离开原句（移位即破锁）。
- **实体锁**：图/表编号、引号内术语、拉丁专名必须在候选句中出现。
- **状态/情态锁**：planned（拟/待/尚未）不得抹除或升级为
  completed（已完成/已确定）；tentative（可能）不得升级为 strong
  （必然/证明）；相关不得写成因果；构造示例不得写成观测。
- **方向/条件/例外锁**：增减方向类、条件标记、例外标记逐句保留。

同时脚本定位每句的 AI 特征：套话（值得注意的是/综上所述/
it is worth noting…）、重复片段、无数量支撑的空泛强化词
（显著/大幅…且句中无数字）、过长过载句。改写必须让套话/重复
实际减少，否则结论为「需修复：改善不足」。

## 句级改写规则（Agent 填 rewrite.tsv 时遵守）

- 以句为单位改：重组句内信息（论断前置、条件贴回其论断）、
  压缩重复（同一命题只说一次，第二次折叠或删除）、把抽象表态
  落到原文已有的具体命题（数量、方向、已命名的机制）；
  拆过载长句、并碎片短句。换近义词不算改善。
- 账本中的数字、单位、引用、实体逐字抄入候选句，不改写、不挪句。
- 状态词保持原类：拟验证仍是拟验证，待冻结仍是待冻结，
  可能仍是可能，相关仍是相关，构造示例仍标注构造。
- 不新增事实、数据、引用、机制或结论；具体化只能复用原文
  已有的命题。强度过高是作者判断，保真改写不替作者降格或升级，
  如需提示写入 `note`，组装时进入 uncertainties 的人工复核线索。
- 只改编号目标 E01–E08（公开案例九处时用 `--targets` 传入）；
  未编号段落是只读上下文，衔接调整只在目标段内。
- 输出语言与原稿一致（中文稿中文改，英文稿英文改），不借改写翻译。
- 例外与必要复现不是重复：命名例外、定义、条件、关键数量
  即使出现两次也不得压缩掉。

## diff 审计与失败兜底

`build` 对每句给出最终结论，无待定桶：`通过` /
`通过（原样保留）` / `需修复：未改善|改善不足` /
`已回退原文（保真兜底）` / `编码损坏-回退原文` /
`输入缺失-未虚构`。硬锁破裂（数字、否定、引用、实体、状态、
方向、条件、过度删改、编码损坏）的句子自动以原文组装，
保证交付稿永远完整且保真；`status` 随之记为 `部分完成`
并在 `evidence.diff_audit` 逐句说明。输入缺失的目标不虚构，
记入 uncertainties。脚本不可用时不得声称做过机械校验：
改用人工逐项核对账本并在 uncertainties 中声明。

## 输入与输出契约

输入（主路径自动发现，无需指定文件名）：`/input/case.json`
（`case_id`、`output_contract`、目标信息；字段名兼容
`caseId`/`case_code`、`outputFields`/`required_fields`、
`targetIds`/`expected_targets`/`passages` 等常见写法，目标可
为编号列表、带文本的对象列表或计数）、`/input/task.md`，以及
`/input` 下的文稿材料——Word 原稿（`.docx`，脚本以标准库
解析段落并按 E0x 切分）、含 `E01`… 标记的 `.txt/.md`，或
带 targets 的 `.json`。发现顺序：`case.json`/`task.md` 明示的
文件优先，其次 `.json`/`.docx`/`.txt`/`.md` 文稿；多个文件
的目标合并（同一目标取先发现的非空文本），发现记录写入
`evidence.source` 与 `evidence.discovered_files`。目标集以
`case.json` 的目标信息为准；无目标信息时按文稿中发现的
E0x 编号取连续集；都没有时默认 E01–E08，缺失目标逐个点名。

输出直接写到 `--outdir`（默认 `/app/output`）：`result.json`
含 `case_id` 与运行时 `output_contract` 的**每个**字段——
统一外层字段为 `case_id`（固定案例编号）；`result`
（`replacements`：逐目标可直接替换的改写稿及逐句结论；
`fidelity_checklist`：逐项核对结论）；`evidence`（来源、
发现文件、不变量账本与 AI 特征文件指向、`diff_audit` 逐句
审计、方法说明、契约字段清单）；`status`（成功/部分完成/
无法判断/失败）与 `status_reason`；`uncertainties`（缺失、
冲突、编码损坏与适用边界）。契约中的其他字段按诚实别名
填充（如 `summary`、`report_markdown`、`replacements`），
无诚实来源者保持 `null`、列入
`evidence.unfilled_contract_fields` 并打印 `MISSING:`。
另产出人读版 `fidelity_checklist.md`，账本
`invariants.json`/`ai_spans.json` 随产物集一并写入 outdir。
校验：`python3 /skills/weekly-skill/invariant_ledger.py
verify --workdir /app/work --outdir /app/output`（也支持
`verify --outdir /app/output --case /input/case.json`）。

## 配置与限制

可调项（记入 evidence）：`--targets`（覆盖目标编号集）、
`--case-id`（覆盖 case.json 的编号）、`--workdir`/`--outdir`
（默认 `/app/work` 与 `/app/output`）；体裁与语言由原稿决定
不另设开关。旧显式模式保留供自测（示例为包内自测的真实命令）：
`python3 invariant_ledger.py pipeline --input
examples/methods_results_input.txt --workdir /tmp/zfr-test/work
--case-id P01`，结果写到该 workdir 的 `output/result.json`
（或显式 `--outdir`），与主路径的逐句结论一致。锁的词表为中英科研写作常用集；生僻术语靠实体锁
的引号/拉丁规则兜底，仍建议人工复核 uncertainties。脚本
只做机械可判的锁与特征校验，不判定语义等价本身：账本未
覆盖的语义漂移（如同义改写悄悄改变辖域）须由 Agent 对照
原句自查，结论写入逐句 `note`。依赖：Python 3 标准库，
无第三方包、无联网。复用：换案例只换 `/input` 内容，
主路径命令不变。
