# Self-test — zhouxi-kb-qa

## 与二号线 kb-qa 的三处不同

1. **核心方法/切入角度**：二号线是 BM25 + 概念扩展检索、槽位感知句子结算（slot-aware settling）。zhouxi 版走**三路证据图 + 反证搜索**：问题拆命题后，三路候选生成（R1 字符三元组词面索引、R2 数值/实体锚点索引、R3 版本图谱展开），句子-命题对判型为 SUPPORTS/CONTRADICTS/MENTIONS/ABSENCE 四类边，每个被支持的值再做全库反证搜索（同限定词、同单位族、异值、独立来源才构成反证；保存温度与水温靠区分性修饰词守卫分离）。极性用概念感知否定绑定（否定须绑定命题概念/谓词，`showed no contamination` 不否定温度值），而非二号线的分段邻近规则。裁决纪律也不同：版本纪律仅当全部反证边都是旧版本链成员时才成立，非版本备忘录与最新协议冲突保持为活冲突。
2. **代码结构**：二号线是单体 `kb_qa.py`（run-case/assemble）。zhouxi 版是四模块：`run.py`（发现、临时产物集、起草、契约填充、build/verify）、`ledger.py`（六维盘点、版本图谱、分块）、`mine.py`（PDF/Office/文本抽取）、`graph.py`（命题、三路、边判型、极性、反证搜索、裁决）。Agent 编辑面也不同：只改一个扁平文件 `agent_edits.jsonl`，build 派生其余字段。
3. **示例数据**：二号线是土壤酶活协议（样本量 150、孵育 30°C）。zhouxi 版是湿地水质监测（溶解氧阈值、更正通知裁决 6.0 mg/L、实际采集 97 vs 计划 100、水温 18 vs 17 冲突、保存温度 4°C 分离、站点湖滨湿地站、溶解氧饱和度缺证），陷阱样本全部自建。

四类真实缺陷的覆盖（用本包自己的实现与样本）：极性双向失效（U6–U10：`水温未达到18°C` 判否定、`无菌采样条件下水温为18°C` 判肯定、`was not 18` 否定、`no contamination` 不否定温度、异分句否定不阻断）；中文 ≥3 字概念（U11：溶解氧饱和度子串/三元组匹配；U12：停用词切分后 实际采集+样本 命中）；PDF TJ 数组丢字（U1–U3：多元素 TJ 保留早期字面量、词内切分重组、奇数长度十六进制补零；U5：CMap 数组形 bfrange）；ASCII85+Flate 整篇丢失（U4：按声明过滤器解码链，ASCII85→Flate 还原全文）。另含子串陷阱（U13/U14：candidate/sometimes 不误判 date）、年份出处（U15/U16：2026 年/表3 不结算数值槽、年份答 date 槽）、标题上下文值（T15）、XLSX 表头标注（T16）、最新版不可读暂定回退（T17）。

## 真实运行输出

```
$ python3 sample/selftest.py
PASS U1 TJ multi-element keeps early literals — Dissolved oxygen is 6.5 mg/L
PASS U2 TJ word split rejoins — Hello world
PASS U3 odd-length hex padded, not dropped — 'Hello'
PASS U4 ASCII85+Flate stream decoded — Dissolved oxygen threshold is 6.0
PASS U5 CMap array-form bfrange + bfchar — {1: 'A', 2: 'B', 3: 'C', 4: 'D', 5: 'E'}
PASS U6 未达到 negates (no false settle)
PASS U7 无菌 does not negate
PASS U8 'was not 18' negates
PASS U9 'no contamination' does not negate temperature
PASS U10 negation in another clause does not block
PASS U11 >=3-char CJK concept matches — ['溶解氧饱和度', '溶解氧']
PASS U12 stop-segmented CJK concepts match — ['实际采集', '样本']
PASS U13 'candidate'/'sometimes' not date kind
PASS U14 real date question is date kind
PASS U15 year/table numbers do not settle numeric slot
PASS U16 year answers date kind
PASS U17 status longest-first
PASS U18 storage vs water temperature qualifier guard
PASS T1 run completes with SELF_CHECK PASS
PASS T2 Q1 answered, correction governs 6.0
PASS T3 Q2 answered with synthesized differ-by-3
PASS T4 Q3 not_in_kb (0.05 level does not settle p-value)
PASS T5 Q4 conflicting_evidence (18 vs 17, storage 4 excluded)
PASS T6 Q5 answered entity 湖滨湿地站
PASS T7 Q6 not_in_kb with absence evidence
PASS T8 Q7 answered storage 4°C
PASS T9 contract: only journal_submission_id unfilled
PASS T10 camelCase + Chinese contract fields carry content
PASS T11 scan stub named as coverage gap
PASS T12 every citation carries a locator
PASS T13 build SELF_CHECK PASS
PASS T14 rerun deterministic
PASS T15 heading-context value settles (150例 under 样本量 heading)
PASS T16 XLSX header-labelled row settles with sheet locator
PASS T17 searchable-latest fallback is provisional (partially_answered, v2 gap named)

35/35 passed
```

主路径原样复跑（SKILL.md 示例命令，本地路径替换）：

```
$ python3 run.py run --case /tmp/zxkb/input/case.json --task /tmp/zxkb/input/task.md --input-dir /tmp/zxkb/input --out-dir /tmp/zxkb/out --work-dir /tmp/zxkb/work --auto
MISSING: contract field unfilled: journal_submission_id
MISSING: unreadable file: corpus/scanned_report.pdf (no_text_layer)
MISSING: Q3 P1 unsettled: 叶绿素a的p值是多少
MISSING: Q4 P1 conflicting: 监测期间水温是多少
MISSING: Q6 P1 unsettled: 溶解氧饱和度是多少
SELF_CHECK: PASS
{"files_seen": 7, "indexed": 6, "questions": 7, "status": "部分完成"}

Q1 answered high | 溶解氧阈值: 6.0
Q2 answered high | 实际采集 97，计划 100（合成相差 3）
Q3 not_in_kb none
Q4 conflicting_evidence low
Q5 answered medium | 湖滨湿地站
Q6 not_in_kb none
Q7 answered high | 保存温度 4
baseline false_answered 3, version_errors 1（朴素基线同输入误答 3 问，证据图管线 0）
```

样本扫描桩 PDF 与全部测试 PDF 均在运行时于临时目录生成，提交包不含任何二进制文件；样本编码为干净 UTF-8（无非法字节，mojibake 情形以 UTF-8 文本表达）。

## v2 保守缺陷修复（2026-12-09，本轮）

方法：拉题面判据（challenge-80dd5ddc）→ 代码审计 → 25 项探针复现（每项先复现再修）→ 只修可确证真缺陷，不新增产物类型、不改决策词表与样本结论（样本 7 问结论与 v1 一致：Q1 6.0 / Q2 相差3 / Q3 not_in_kb / Q4 冲突 / Q5 湖滨湿地站 / Q6 not_in_kb / Q7 4°C；直接答案新增单位与冲突值列示，属完整性修复）。

| # | 缺陷（v1 复现证据） | 修复 | 复测 |
|---|---|---|---|
| 1 | 误指输入目录静默覆盖好产物：空目录重跑 exit 0 SELF_CHECK PASS、好 result 被冲 | run/build guard：已有好结果且输入不可读/空目录/无问题/异 case_id 时拒绝覆盖（exit 2，字节不变）；build 前 drift 门 | T22 PASS；验收 A1 空目录+异 case 双拒、哈希不变 |
| 2 | verify 抓不到篡改：改 result 数值后 build 静默覆盖 PASS；reword 伪造 999 仅 partially_supported 仍 PASS | verify 重写：result↔产物交叉核对、ledger 独立复算引用支持、settled 值溯源对账、verdict↔命题一致性；非 supported 一律 FAIL；新增 verify 子命令 | T23/T25 PASS；双文件一致篡改亦 FAIL（quote not verbatim） |
| 3 | build 删光支持 claim 后命题仍 settled、not_in_kb 却直答 6.0 | build 按剩余 claim 重派生命题状态与 verdict（阶段对比凭据保留 settled） | T24 PASS；T14 确定性保持 |
| 4 | 契约字段 case_id/sources 冲毁保留键：result.case_id=None、SELF_CHECK FAIL | pool 补 case_id/sources/directAnswers 等；保留键后置恢复；token 层去泛化词（id 不再误填 journal_submission_id）；中文别名扩充+二元组匹配 | T26/T9 PASS；验收 A5 中文变体字段全填 |
| 5 | 无标题纯文本引用 locator={} → 已答却 SELF_CHECK FAIL | chunk 恒带 paragraph 定位 | T30/T12 PASS |
| 6 | 版本号误结算：「现行协议v2的溶解氧阈值见附件」答 2；日期成分可作数值 | 数值抽取屏蔽日期跨度、vN/版本/第N版/标识符片段 | U19/U20 PASS |
| 7 | 更正取旧值：「由5.0更正为6.0」答 5.0 | 更正标记后取值（更正为优先于尾随以此为准），边排序与裁决共用 | U25/T18 PASS |
| 8 | 同分句无关否定误判：未破损的样品水温18 → negated（中英双向） | 极性绑定收紧：概念紧邻/谓词宾语为值或概念/否定邻接值 | U21/U6–U10 PASS |
| 9 | p 值形态缺失：p值为0.03、p<0.05、p-value was 0.04 全漏 | p 值多形态（显著性水平仍不结算）；p< 兼容性进反证搜索 | U22/T4 PASS |
| 10 | 列表题判 entity 且枚举漏答：列出全部站点 → not_in_kb | kind 顺序 list 先于 entity；枚举抽取；列表值全列示且不互斥 | T20 PASS |
| 11 | 阶段混合句全错：计划100/实际97 同句 → 计划问 not_in_kb、实际问答 100 | 阶段按值所在分句判定；值排序阶段优先 | T19 PASS |
| 12 | 饱和度族误判：「度」触发温度族，85% 永不结算（v1 靠误过滤偶然答对 Q6） | 族判定去单字 CJK 单位、饱和度→ratio；概念 facet 去重（溶解氧阈值=溶解氧+阈值） | U26/T21/T7 PASS |
| 13 | GBK 语料整篇乱码 → not_in_kb | UTF-8→GB18030→UTF-16 解码链；CSV 分隔符嗅探；JSON 标量列表入索引 | U27/T21 验收 A5 PASS |
| 14 | 别名/注释取代未接线：final vs draft 无版本号时判冲突；YAML manifest 被丢弃 | alias 与 note supersession 应用到版本图并记 operation；YAML 子集解析 | T28 PASS |
| 15 | manifest version 字符串致 TypeError 整跑崩溃（仅剩临时产物） | 版本值 int 强制转换；run 分阶段 try、单题隔离 | P18 复测 exit 0 answered |
| 16 | 问题发现漏检：Questions 段编号无提示词问题 0 问 | 标题段编号行/Qn: 前缀/字符串型 questions 字段；提示词扩充；归一去重 | T29 PASS |
| 17 | 空语料报「完成」 | 完成须有已索引文档；MISSING 明示无索引文档 | T27 PASS |
| 18 | 直接答案无单位、冲突不列值；合成 claim 无 proposition_id 且英文混入中文答 | answer_unit 入直答；冲突值列示；合成 claim 本地化并挂命题 | 验收 A0：6.0 mg/L、证据冲突（17 与 18） |
| 19 | PDF 嵌套字典流丢失、/Contents 数组页丢失 | 流字典回溯取 /Filter；Contents 数组解析 | U28 PASS |
| 20 | DOCX 表格段落重复计数；XLSX 表名按序错位、日期序列号作数值；PPTX 幻灯乱序 | 表内段落去重；rels 表名映射+日期列序列号转 ISO+布尔值；幻灯数值排序 | U29/U30 PASS |
| 21 | 日期形态缺失：2026年11月只答年份、英文日期漏检；区间只答下限 | 年月/英文日期；区间单值+包含兼容性；日期答最具体值 | U23/U24 PASS |
| 22 | 实体题漏检：负责人是谁、监测站是什么 → not_in_kb | entity 标记与抽取扩充（负责人/作者/机构/由X负责/英文多词名） | P21 复测双答 |
| 23 | 候选上限 40 与锚点路不独立，长文档真句可被截断 | 上限 200；锚点+三元组≥0.15 入选 | 验收 A6：400 干扰段后仍命中（0.4s，paragraph 402） |
| 24 | 写出非原子、崩溃留半截文件；临时产物缺 uncertainties | tmp+replace 原子写；provisional 补齐字段形状 | 全量复跑 PASS |
| 25 | SKILL Step 3 出口码与代码矛盾（0 complete/1 partial） | 文档与代码统一：写出+verify 过=0、verify FAIL=1、坏输入/guard=2 | 文档同步 |

复测汇总：`python3 sample/selftest.py` 60/60（v1 35 项全保留，U11 改为 facet 断言；新增 U19–U30、T18–T30）。验收（干净目录）：主路径 run+build+verify 三 PASS、契约仅 journal_submission_id 诚实 null 且与 unfilled 一致、case_id 一致；guard 双拒字节不变；埋错（单改 result、双改一致伪造引用）verify/build 双 FAIL；对抗输入 5 组（空 KB、无答案、中文+GBK+中文契约、400 段长文档、纯扫描件）均产出 result.json、无编造引用、诚实 partial/not_in_kb。

## 诚实边界

边判型是词面/机械的：极性绑定是分句级概念感知、非句法分析，同分句内指向其他名词的否定仍可能误导，Step 2 回读不可省。三元组检索对长 CJK 概念优于二元分词，但同义距离远的改写仍可能只落为 MENTIONS 最近证据。冲突限定词是词面的：仅靠远距离修饰词区分的量仍可能合并（保存/孵育守卫覆盖常见情形）。PDF 覆盖 Flate/ASCII85/ASCIIHex + Tj/TJ + ToUnicode CMap；LZW 流与纯图扫描留作已记录的覆盖缺口。最新版不可读时的回退答案按构造即暂定，缺口已命名但最新版可能给出不同值。
