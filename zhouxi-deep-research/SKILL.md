---
name: zhouxi-deep-research
description: Deep research as a rival-hypothesis tournament — turn the research question into competing hypotheses with predictions and falsifiers, screen every material with boundary-aware matching and publication/cited-year separation, mine verbatim-anchored evidence, eliminate or scope hypotheses by discriminating evidence and condition stratification, adjudicate conflicts numerically, and ship a contract-complete, hash-verified result where every record, evidence entry, hypothesis and gap carries an explicit conclusion. Use when a literature/research task needs auditable decomposition, retrieval planning and evidence synthesis rather than a one-shot answer.
---

# Deep Research — 竞争假设淘汰赛（zhouxi 版）

## 主路径（3 步，顺序执行）

**第 1 步 — 一条命令跑完整管线（先出临时完整产物集，再真挖掘）。**

```
python3 /skills/weekly-skill/research_tournament.py run --case /input/case.json --task /input/task.md --input-dir /input --work-dir /app/work --out-dir /app/output
```

该命令先写契约齐全的临时完整产物集（`init` 语义，`/app/output` 永不为空），随后真做核心动作：从题面与材料语料挖关键术语（无硬编码领域词表）；把研究问题转成 4 个竞争假设（肯定 / 条件分层 / 否定 / 替代机制），每个假设带预测与证伪条件，并派生 4 个子问题与按判别力排序的检索计划（含停止规则）；逐条筛选全部材料（纳入 / 排除 / 重复 / 不可读，每条有结论，计数可对账）；边界感知匹配（子串不算命中）、否定翻转、指标极性感知（阻抗下降=支持、容量下降=反驳）地挖掘逐字锚定证据（引文必须是原文子串、定位=file:line）；发表年份只认文首/元数据区，被引年份单列、永不冒充发表年份；编码损坏（mojibake）检测并尝试修复、结果写进记录结论；冲突按条件参数数值裁定（区间不重叠→双侧条件限定存活，同条件→质量加权倾向或未决，弱侧保留）；假设逐轮淘汰/受限存活/证据不足，每条都有结论、无待定桶；空白按 basis 分类并给判别性下一步检索式。

**第 2 步 — 只填一个扁平文件。** 阅读 `/app/output/research-report.md` 与 `/app/work/agent_notes.json`，只编辑这一个扁平文件：`hypothesis_wording_H1..H4` 修订假设措辞，`direction_override_E*` 覆写方向判定（填 supports/contradicts/mixed/descriptive，留空=不覆写），`claim_note`/`gap_note` 补注记。禁止手改生成产物；覆写会记入 change_log 且原判定依据保留。任务若授权活检索，在此步执行并把新材料放回 `/input` 后重跑第 1 步（同一筛选/证据路径）。

**第 3 步 — 组装自检并验证（PASS 才交付）。**

```
python3 /skills/weekly-skill/research_tournament.py build --case /input/case.json --work-dir /app/work --out-dir /app/output
python3 /skills/weekly-skill/research_tournament.py verify --case /input/case.json --out-dir /app/output
```

build 组装全部产物并打印 `MISSING:` 清单（契约字段缺失逐项点名，无缺失打印 `MISSING: none`）；verify 复查 case_id、全部 output_contract 字段、六个必需章节（问题拆解 / 检索覆盖 / 证据回链 / 冲突证据 / 综合结论 / 研究空白）、每条证据有结论、产物齐全。任一失败：按 PROBLEM 行修 agent_notes 或输入后重跑第 1 步，不得手改 result.json。

交付物（`/app/output`）：`result.json`（case_id + 全部 output_contract 字段 + status + evidence + uncertainties）、`research-report.md`、`evidence-matrix.csv`、`screening-ledger.csv`、`hypotheses.json`、`metrics.json`、`tool-log.jsonl`、`verification.json`。

## 运行契约

- 输入：`/input/case.json`、`/input/task.md` 及材料文件；读真实文件，不从文件名/标签猜内容。技能装在 `/skills/weekly-skill`，一律用上面的绝对路径命令，参数显式传入，不依赖默认路径猜测、无需手工替换的占位符、无 shell 兜底查找。
- 无活检索授权时，证据全集 = 给定材料；覆盖结论只在该全集与声明停止规则内成立。绝不虚构来源、段落、命中数或结论。
- 失败兜底：挖掘抛错时仍写契约齐全的 partial 产物集并命名限制；材料缺失、无法判断、运行失败分别说明。status：complete=流程完成且契约无缺失；partial=有缺失字段/无可用证据/运行失败（限制已命名）。

## 方法规则（脚本强制）

1. **先立对手再找证据。** H1 肯定、H2 条件分层、H3 否定、H4 替代机制；每假设有预测、证伪条件、依赖。检索按判别力排序：先找能区分对手的证据，连续两轮不改变存活状态即停，冲突未裁定前不停。
2. **每条记录有结论。** 材料 disposition ∈ 纳入/排除/重复/不可读，均带 reason 与 conclusion；证据、假设、空白同样逐条有 conclusion，无待定桶。
3. **子串不算命中。** 拉丁词需词边界（unstable 不投 stable），CJK 否定复合词不投肯定（不稳定 不投 稳定）；否定窗翻转；指标极性感知（越低越好的指标下降=支持）。
4. **年份出处分离。** 发表年份只取元数据/文首 8 行的发表标记；正文被引年份（作者（年份）/引用年份）单列 cited_years，永不冒充发表年份。
5. **逐字锚定。** 证据 quote 必须是材料原文子串（脚本校验，非子串剔除并记 change_log），locator=file:line。
6. **冲突数值裁定。** 条件参数（pH/温度/电压/浓度/时长/压力）区间不重叠→condition_scoped 双侧受限存活；同条件→quality_leaning（倾向点名、弱侧保留）或 unresolved（定案证据具体点名）。不平均、不取一方了事。
7. **来源分层。** A 同行评审/系统综述、B 预印本/机构数据集、C 叙述综述、D 厂商宣称、U 未明；可用证据=A/B 层且质量≥moderate 且有方向；覆盖按不同来源计数，单来源碎片不制造充分性。
8. **空白有 basis 与下一步。** condition_not_covered / insufficient_evidence / single_source / searched_empty / run_failure，每条给判别性检索动作；"本材料集无可用证据"不得写成"现实中无证据"。

## 最小示例（合成样本，已标注）

样本主题：硫化物固态电解质高电压界面稳定性（含条件冲突、年份出处、子串、编码损坏陷阱）。

```
python3 /skills/weekly-skill/research_tournament.py run --case /skills/weekly-skill/sample/case.json --task /skills/weekly-skill/sample/task.md --input-dir /skills/weekly-skill/sample/materials --work-dir /tmp/zr-work --out-dir /tmp/zr-out
python3 /skills/weekly-skill/research_tournament.py verify --case /skills/weekly-skill/sample/case.json --out-dir /tmp/zr-out
```

预期：`RUN ... verdicts={'H1': 'eliminated', 'H2': 'survives_scoped', ...}`、`MISSING: journal_submission_id`（样本故意含一个不可填字段）、`VERIFY PASS`。真实运行输出见 self-test.md。

## 异常处理

- 检索/材料为空→searched_empty 空白 + 检索式点名；PDF 无文本层→unreadable 登记不跳过；编码损坏→检测/修复/结论入记录；证据冲突→裁定记录，弱侧保留；输入损坏→partial 产物集命名错误，输出目录可写时绝不零产物。
- 预算紧张：第 1 步已产出完整产物，剩余预算只花在第 2 步扁平文件修订上。

## 配置

可调（记录于产物）：假设粒度、是否活检索、报告语言（跟随任务）。不可放松：逐字锚定、子串/否定规则、年份分离、每条有结论、契约字段齐全。依赖：Python 3 标准库，无第三方包，无网络要求。
