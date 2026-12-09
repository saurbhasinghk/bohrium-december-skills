# Self-test — query-replay-coverage-audit

## 与二号线版（coverage-analysis）的三处不同

1. **核心方法/切入角度不同**：二号线是「冻结参考集 + 分级标识匹配（精确 ID/DOI、题名+作者+年份近似、候选裁决队列）+ 元数据对照式 M1–M10 证据门控分类 + Chapman 捕获-重捕获界 + 单序饱和曲线」。本版把被审计检索当作可执行程序：查询解析为块（块间 AND、块内 OR、NOT、字段、日期/语言门）后在语料快照上**逐条重放**；漏检归因靠**消融翻转证明**（逐一放宽一个组成部分并重放，能翻转者即因果，含否定语境标记）；补检靠**反事实编辑搜索**（候选编辑逐个全语料重放计量增益与代价，禁止跨块借词）；来源归因用**顺序无关的 Shapley 值**而非单序饱和/留一；未知不确定性用参考集自举 CI 而非捕获-重捕获。身份处理也不同：有独立记录的参考项只认自身记录重放（禁止同作者相似论文「身份救援」），裸条目才走分数化二部身份分配且已占用记录预锁定产生碰撞证据。
2. **代码结构不同**：二号线为单文件 `coverage_analysis.py`（组合 JSON 输入、`INPUT --out --md` 与 `--sources/--seeds` 两种调用）。本版为三模块——`replay.py`（词元级匹配/乱码修复/查询解析/重放执行/身份分配）、`ablate.py`（消融归因/编辑搜索/Shapley/自举）、`coverage_audit.py`（输入发现/参考集冻结/契约填充/CLI）；主路径为 `--auto` 一条绝对路径命令写出完整产物集并打印 `MISSING:`，Agent 只编辑一个扁平文件 `review_flat.json`（裁决翻转 + 保留键 `__query__` 查询修正，翻转按与上轮裁决快照的差集生效且跨 build 持久化），`build` 应用并留审计轨迹，`audit_draft.json` 为只读草稿（build 重新生成），另有 `verify` 子命令做守恒与算术复核。
3. **示例数据不同**：二号线样本为「模拟训练改善临床技能」（18 条原始种子、PubMed/Embase/Scholar、S01–S18 编号）。本版样本为「可穿戴传感器预测社区老年人跌倒」（17 条参考项 K01–K16 含 K12a/K12b 双版本、Scopus/WebOfScience/CINAHL 三源字段差异、IEEE Xplore 未检索源、19 条语料记录含 4 条干扰记录），植入陷阱不同：NOT 排除词在否定语境命中（"Unlike a prior case report…"）、子串陷阱（waterfall/sensory/单数 older adult 对短语 older adults）、UTF-8 mojibake 摘要、年份缺失判 cannot_judge、年份出处（期刊年 2024 vs 在线优先 2023）、身份弱匹配与身份碰撞各一、仅关键词字段命中（WoS 题名/摘要漏检）。

## 样本与运行

样本在 `sample/`（构造数据，明确合成）：参考集 17 条（K01–K16，含 K12a/K12b），三源 Scopus（ti/ab/kw）/ WebOfScience（ti/ab）/ CINAHL（ti/ab/kw），均 2015–2026、英文；查询三块 population/intervention/outcome + NOT "case report"。植入：命中 K01（全源）、K02（仅 Scopus/CINAHL 关键词字段）、K03（仅 WoS）、K10、K12a、K15（乱码摘要）、K16（年份缺失）；漏检 8 条各一类原因（K04 术语缺口 accelerometer、K05 排除词否定语境、K06 2013 时间窗、K07 德语、K08 仅 IEEE Xplore、K09 词只在全文、K11 身份弱匹配、K12b 身份碰撞）；分母陷阱 K13 撤稿、K14 重复导出（解析前缀 DOI）；干扰记录 D01–D04 + X11（身份候选）。

干净目录平台布局复跑（技能复制到 `skills/weekly-skill`、输入置于 `input/`、异地 cwd、绝对路径调用）真实输出：

```
$ python3 /tmp/zx_clean/skills/weekly-skill/coverage_audit.py --auto --input-dir /tmp/zx_clean/input --work-dir /tmp/zx_clean/app/work --out-dir /tmp/zx_clean/app/output
MISSING: review_queue=['K11', 'K12b', 'K15', 'K16']; evidence_needed_for=['K11', 'K12b']
{"case_id": "sample-coverage-zx-001", "status": "completed", "eligible_denominator": 15, "combined_hits": 7, "combined_recall": 0.4667, "missed": ["K04", "K05", "K06", "K07", "K08", "K09", "K11", "K12b"]}
SELF_CHECK: PASS
$ python3 /tmp/zx_clean/skills/weekly-skill/coverage_audit.py verify /tmp/zx_clean/app/output/result.json
VERIFY: PASS
```

产物：`result.json`、`coverage_report.md`、`evidence_ledger.md`、`item_status.json`（output）；`audit_draft.json`、`review_flat.json`、`review.md`、`last_verdicts.json`（work）。

## 检查结论（`python3 sample/selftest.py` → 67/67 PASS）

1. **词元级匹配单元**：精确词 `fall` 不匹配 `falls`；截词 `fall*` 匹配 `falls` 但不匹配 `waterfall`；短语 `case report` 须连续词元（`cases reported` 拒绝）；"unlike a prior case report" 否定语境检出、普通命中不误报；mojibake 检出与修复（cafÃ©→café）、干净文本不误报；中文二元组匹配与拒绝；查询字符串解析（3 块、NOT 转排除、[ti] 字段标签）。✔
2. **分母完整性**：17 原始 → DOI 去重 16（K14 并入 K01）→ 合格分母 15（K13 撤稿排除但列示，K13 被 Scopus 检出也不计入召回）。✔
3. **覆盖率**：合并召回 **7/15 = 0.4667**；逐源 Scopus 6/15 = 0.4、WebOfScience 6/15 = 0.4、CINAHL 4/15 = 0.2667；自举 CI95 [0.2, 0.7333] 包裹点估计。✔
4. **消融归因**：8 条漏检全部归到植入原因（block_term_gap / exclusion_hit / date_gate / language_gate / source_absent / field_blind / identity_weak / identity_collision 各一）；K05 带 `negated_context=True` 与 `drop_exclusion` 翻转证据；每条带基线重放明细（块通过状态、排除命中、门状态）。✔
5. **字段与陷阱**：K02 命中来源恰为 [CINAHL, Scopus]（WoS ti/ab 漏检如实呈现）；K03 仅 WoS；D01/D02/D04 未检出、D03 作为非参考记录检出（精度代价基线）；K15 乱码标记保留且命中；K16 年份缺失命中+标记+进队列；K10 年份出处 "issue year 2024 (online-first 2023)" 在候选记录中保留。✔
6. **补检证明**：6 个编辑全部重放证明——add_term `accelerometer`（+K04）、drop_exclusion `case report`（+K05）、widen_fields（+K09）、extend_date 2013（+K06）、add_language de（+K07）、add_source IEEE Xplore（+K08），各自新增非参考记录代价 0；召回 0.4667 → **0.8667**，残余恰为 [K11, K12b]（身份类、非查询可修）。✔
7. **Shapley 归因**：WebOfScience 3.0 > Scopus 2.5 > CINAHL 1.5，合计 7 = 来源可归因命中；WoS 独有 K03、留一损失 1，Scopus/CINAHL 留一损失 0——原始召回并列（0.4/0.4）掩盖的边际价值被算清。✔
8. **契约填充**：样本契约 9 字段（含中文 检索结果/证据记录/状态说明）全部填充，`unfilled_contract_fields=[]`、status=completed；case_id 正确。✔
9. **平台布局与扁平文件**：异地 cwd `--auto` 跑通并打印含队列 id 的 MISSING；扁平文件预填全部已结论裁决 + `__query__`；篡改只读草稿后 build 重新生成；翻转 K12b→hit 与 `__query__` 加 accelerometer 经 build 生效（9/15 = 0.6），翻转审计轨迹保留，build 后 verify PASS。✔
10. **中文懒路径**：中文键名（编号/标题/作者/年份/状态/摘要/收录）与中文契约字段跑通，Z01 命中、Z02 消融归 block_term_gap（1/2）；不可填字段「平台内部评分」诚实 null + status=partial + 点名原因。✔
11. **列表模式**：无查询、仅结果清单时 L01 自有记录在清单中判命中、L02 以列表级证据判 date_gate，status=partial 不崩溃。✔
12. **失败兜底**：空输入 → partial、召回 null（非 0.0）、result.json 仍写出且 case_id 正确；损坏 JSON 材料被点名进 status_notes 且管线存活；verify 检出篡改的召回率（0.99）判 FAIL。✔
13. **确定性**：两次运行 result.json 逐字节一致。✔

## 样本的已知局限

样本小且全合成，只验证机制（重放语义、消融翻转、编辑搜索、身份分配、契约填充），不验证真实数据库导出的表现。重放假设语料快照忠实代表各源收录；真实案例中收录信息常缺失，相应条目会正确落入 corpus_absent/not_replayable 并列待补证据。编辑搜索的代价只在给定语料上计量，语料之外的精度代价是外推、报告中已注明。身份阈值（70/50）为固定常数，弱匹配与碰撞靠复核翻转裁决。
