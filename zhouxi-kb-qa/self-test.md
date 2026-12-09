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

## v3 核心深度迭代（2026-12-09，本轮）

方法：v2 分数 66.6667（健壮性修复仅 +0.33），瓶颈在核心问答深度。自造 32 组对抗案例（A/B/C 三轮探针）逐项复现 v2 的答错/答空/引用错位/幻觉补全，先有复现证据再修；只在既有 answers/claims/citations/conflicts/gaps/uncertainties 产物内加固，不新增产物类型；判定口径改动逐项用对抗案例验不误杀（C 轮 18 组合法改写/同义/标题/表格/值在前/区间/历史版本用例全过）。样本 7 问结论与 v2 一致（Q1 6.0 更正治理 / Q2 实际 97、计划 100、相差 3 / Q3 未确立 / Q4 冲突 17 vs 18 / Q5 湖滨湿地站 / Q6 未确立 / Q7 4°C），差异仅完整性：Q1 直答新增"旧值 6.5 已被更正，见 correction_notice"、Q2 直答新增推导句"相差为 3 份（由实际 97 份、计划 100 份计算）"、Q3/Q6 直答点名缺哪类文档、Q4 直答给双方文件+版本与裁决尝试。

| # | 缺陷（v2 复现证据） | v3 修复 | 复测（期望=v3 行为） |
|---|---|---|---|
| 1 | 实测值冒充阈值：只有"溶解氧为6.8 mg/L"时阈值问答 6.8（B1）；"总氮阈值为1.0"答溶解氧阈值 1.0（B2）；"溶解氧报告共12页，阈值见附件"答 12（A2） | SUPPORTS 四维绑定：主体概念必中、区分性 facet（阈值/饱和度/保存/浓度…）必中、facet 须在值所在分句（或标题）、极性/阶段/版本兼容；弱支持降为 MENTIONS 并在 why 点名失败维度；反证搜索候选同样须同主体同 facet（实测值不反证阈值）。阶段 facet（实际/计划）改由阶段兼容治理，不重复卡 facet（"采集了97份"仍结算实际问） | T31/T32/T33/C1–C6 PASS：三例均诚实 not_in_kb 且缺口点名 facet 缺失；合法改写（DO limit 英文、标准值、标题 facet、表格行、值在前）全结算 |
| 2 | 单位等价误判冲突：6.0 mg/L vs 6000 μg/L 判冲突（A3）；问 mg/L 答 6000 μg/L 不换算（A4）；64.4°F 答 "64.4 degrees"（A19） | 值抽取带规范化值（浓度→mg/L、温度→°C 含华氏、长度/体积/质量/时长/剂量）；兼容性按规范化值带容差比较；问句明示单位时答案换算并注原文 | T34/T35/U31 PASS；A19 答 18 °C（原文 64.4 degrees fahrenheit） |
| 3 | 检出限误答：铅未检出+检出限 0.01 → not_in_kb 且缺口称无候选句（A5）；"不得低于6.0"→ not_in_kb（A7）；"未超过0.5"→ not_in_kb（B8） | 界值语义：不得低于/至少→≥、不超过/未超过→≤、未检出+检出限→<限值（检出限运行化浓度 facet）；界值断言按肯定极性处理；直答读作"不低于/不超过/未检出，低于检出限"，p<0.05 读作"小于"不混检出限；兼容性按界值语义（点满足界不冲突） | T36/T38/T50/U32/U33 PASS；B8 答不超过 0.5 |
| 4 | 例外条款误答：除河口站外均 18°C → 河口站问答 18（A6） | 例外绑定：命题点名被除方时边降 MENTIONS 并点名；一般问答结算但直答注"（注：除河口站外）" | T37 PASS |
| 5 | 诱导性错误前提顺答：协议 v3 不存在仍答 v2 的 6.5（A8）；预设 9.9 mg/L 顺答 6.0 不纠正（B9）；问 v1 却答 v2 值并称旧值已被更正（C9） | 前提纪律：所问版本不在库→前提纠正+命题 absent+缺口点名缺该版本文件；版本在库→只用该版本句子作答；问句预设数值与证据矛盾→直答先纠正前提；问"哪份文件"→直答点名依据文件 | T39/T49 PASS；B9 答"前提纠正…证据值为 6.0…依据文件：a" |
| 6 | 综合题答空/答错：三站合计→not_in_kb（A9）；几倍→答 100（A10）；百分点/增幅→not_in_kb（A10）；占比→not_in_kb（B4）；平均→答首值 18（B3）；哪个更高→not_in_kb（A20）；时间线→not_in_kb（A14）；英文合计→冲突（C18） | 运算命题：合计/平均/相差/几倍/占比/百分点/增幅/极值/时间线从分句绑主体的操作数计算（按站点/阶段/由X到Y/序次标注、副本去重、单位归一化）；直答明说推导结果+操作数；同标签操作数冲突阻断计算；占比须有明示总计；百分点与增幅分开；日期按问粒度裁剪（哪一年→2026、几月→2026-11） | T40/T41/T44/T51/U34/U35 PASS；B3 平均 20、B4 占比 25%、A20 湖滨站更高 |
| 7 | 条件/阶段静默取首值：夏季28/冬季8→答 28（A11）；计划100/实际97 问"样本量"→答 100（A15）；同 chunk 两句互不反证（反证搜索跳同 anchor） | 条件复合（夏季 28、冬季 8 按条件区分）；阶段复合（计划 100、实际 97 并列，命题点名阶段时该阶段治理）；反证搜索只跳支持句本身（同 chunk 异句可反证）；条件相异不互反证 | T42/T45 PASS；样本 Q2 两命题结论不变 |
| 8 | 更正链取旧更正：两次更正答第一次的 6.0（A12）；更正早于新版治理文件仍静默取更正值高置信（B5）；直答不标注旧值已被更正 | 更正链按文档日期/版本取最新更正，链与被取代值入裁决记录、直答标注"旧值 X 已被更正，见 <doc>"；治理新版晚于更正且异值→重开冲突并给依据；更正边按 anchor 去重 | T43 PASS（5.5，旧值 6.0、6.5 已被更正）；B5 判冲突并列双方日期/版本 |
| 9 | 冲突呈现无取舍依据：直答只有"证据冲突（17 与 18，见 claims）" | 冲突依据：双方值+文件+版本+日期+阶段/条件，裁决尝试逐项（更正链/版本/阶段/条件为何不成立）；直答明说无依据可裁决、双方并列 | T47 PASS；样本 Q4 直答含双方文件与 v2 标注 |
| 10 | 分别对应错位：溶解氧与总氮阈值分别为 6.0 和 1.0 → 总氮答 6.0（B10） | 分别绑定：主体序位对应值序位，覆盖距离排序；build 重派生共用同一绑定 | T46 PASS（6.0 / 1.0） |
| 11 | 跨文档列表答空：4 文档各列一站→not_in_kb（A16，单项"包括X"不抽取、supports 只留 3 条致引用对不齐） | 包括/包含后单项亦为列表成员；列表命题按值覆盖选 supports（至 8 条）保证每项可引用 | T20/A16 PASS（四站全列） |
| 12 | 副本重复计数：同文三副本（标题不同）3 条相同 claim、置信按 3 来源计（A17）；同句既 support 又 counter 重复 claim（A3/B5） | 副本判定按正文句子哈希（标题差异不算新证据）；claim 按 (命题，层，引用) 去重；证据独立性按规范化句子+副本组去重计数并在答案注明副本数；置信度以独立证据数计 | A17 单 claim；样本 Q1/Q5 注明"另有重复副本 1 份不重复计数" |
| 13 | 中英混合漏检：英文文档答中文日期问→not_in_kb（A13 Q2）；英文问中文文档双漏（B12）；"几月"误判 numeric kind（B7） | 同义词扩充（叶绿素/chlorophyll、采样/sampling、日期/date、总氮、检出限、保存温度、元素名铅汞砷镉…）；多词短语单概念（dissolved oxygen）；铅浓度→铅+浓度主体拆分；kind 判定日期标记（几月/哪一年）先于 numeric 的"几" | T49–T51/B7/B12 PASS；U36 PASS |
| 14 | 引用核查只有存在性：逐字引用但不支持命题的 claim 可过 verify；手改冲突裁决（双文件一致改 settled）可过 | 支持性复算：verify 把每条引用句对命题重新判型（MENTIONS 即 FAIL 并点名失败维度）、复算运算算术、结算值按规范化/界值/复合/换算溯源、settled 带反证须有裁决凭据、直答须与命题+claim 派生逐字一致；build 按剩余 claim 主值集合重派生（删操作数→运算命题未结算；复合按剩余值重组） | T48 PASS；T13/T14/T23–T25 保持 PASS |
| 15 | 缺口笼统英文：gaps 为英文模板、直答只说未确立 | 缺口四类命名（证据不足/证据冲突/不可读/权限受限）+缺哪类文档（按 kind）+最近证据与未结算原因；每题 uncertainty 分类；gaps/follow_ups/置信依据/answers.md 随问句语言中文化 | 样本 Q3 缺口点名"含统计检验 p 值的结果表或报告"；Q4 不确定性=[证据冲突，不可读] |

复测汇总：`python3 sample/selftest.py` 87/87（v2 的 60 项全保留、断言未删改放宽；新增 U31–U36、T31–T51）。对抗探针三轮 32 组（A1–A20、B1–B12、C1–C18）v3 行为全部符合期望（C 轮为误杀防护：合法改写、同义、标题/表格/值在前、区间包含、历史版本、损坏文件并存、嵌套目录均正确结算）。样本 7 问结论与 v2 逐项一致，差异仅 Q1/Q2/Q3/Q4/Q6 直答完整性（见上）。验收（干净目录）：主路径 run+build+verify 三 PASS、契约仅 journal_submission_id 诚实 null 且在 unfilled 命名、case_id 一致；guard 空目录+异 case 双拒字节不变；埋错三类（篡改答案数值、伪造逐字但不支持命题的引用、手改冲突裁决）verify/build 均 FAIL 并点名；trace validate valid；提交包 ≤50 文件全 UTF-8、源包与 -out 包逐文件一致。

### v3 验收打回修复：result.json 直答文本交叉核对（2026-12-09）

**缺口（验收实测复现）**：干净目录 run --auto + build 后，只篡改 `out/result.json` 的 `directAnswers[0].direct_answer`（6.0→9.9 mg/L，answers.json 与 claims 不动），`run.py verify` 仍 PASS（exit 0）。result.json 是评分器读的契约文件，其直答文本与 answers.json/claim 派生答案不一致必须被抓；v3 的 verify 核对了 answers.json 侧的派生一致性（`direct_answer drift vs derived answer`、settled 值溯源），漏了 result.json 侧 directAnswers 与 answers 契约字段的逐题交叉核对。一致性伪造（answers+result+引用句全改 9.9）当时能被抓（quote not verbatim 等），单改 result 侧则漏过。

**修复**（`run.py`，只加核对、不动判定口径与样本结论）：新增 `_result_answer_problems`，verify 对 result.json 中一切承载逐题答案的字段逐题交叉核对——字段发现双路：契约别名解析（canonical `directAnswers`/`direct_answers`/`answers` 及别名如直接答案/问答结果）+ 结构扫描（顶层列表条目含 question_id+direct_answer，或含 propositions/claims），token 层匹配的字段名同样覆盖。核对项：每条 direct_answer 与 answers.json 对应题 direct_answer 一致、且与 `derive_direct_answer` 由命题+claim 派生的答案一致（不一致点名题号与字段，如 `FAIL: Q1 result directAnswers direct_answer drift vs answers.json`）；answer_sentences 映射（句子+claim_ids）同样双核；answers 承载字段另核 verdict、命题 status/answer_value/answer_unit/conflicting_values、claim 文本与引用；条目缺失/多余/重复/畸形均 FAIL 点名。answers.md 在场时每题直答须逐字出现。build 受同一门约束：既有 drift 门以新 verify 核对既存产物集（篡改集拒绝覆盖、exit 1），finalize 写出后 build 再跑同一 verify（写出后不一致 exit 1，不静默产出不一致产物）。**归一化口径**（`_norm_answer_text`，代码注释同此）：仅空白——首尾空白去除、内部空白连串（空格/制表/换行/全角空格 U+3000/不换行空格 U+00A0）折叠为单个空格；数值格式（6 与 6.0）、单位写法（mg/L 与 mg/l）、标点、大小写、全半角与措辞差异一律算 drift，不放宽。

**复测（实测输出）**：

1. 单文件篡改：只改 result.directAnswers[0] 6.0→9.9 → `SELF_CHECK: FAIL / FAIL: Q1 result directAnswers direct_answer drift vs answers.json`（exit 1，带与不带 --work-dir 均抓）；连其 answer_sentences 一并改 → 两条 drift 点名；只改 result.answers[0].propositions[0].answer_value→9.9 → `FAIL: Q1 P1 result answers answer_value drift vs answers.json`，build 以 pre-existing output drift 拒绝（exit 1）；删 Q7 条目 → `FAIL: Q7 result directAnswers missing entry vs answers.json`；数值格式 6.0→6 → FAIL（不做数值归一化）；中文别名字段直接答案单改 → `FAIL: Q1 result 直接答案 direct_answer drift vs answers.json`；仅空白改动（双空格+尾随换行）→ PASS（归一化口径内）。
2. 干净目录：run --auto / build / verify 三 PASS（exit 0/0/0），样本 7 问结论与 v3 逐项一致：Q1 6.0 mg/L（旧值 6.5 已被更正，见 correction_notice）/ Q2 97 份、相差为 3 份（由实际 97 份、计划 100 份计算）/ Q3 未确立（缺：含统计检验 p 值的结果表或报告）/ Q4 证据冲突 17 °C（monitoring_memo）与 18 °C（wetland_protocol_v2，v2）无依据可裁决 / Q5 湖滨湿地站 / Q6 未确立（缺口点名）/ Q7 4 °C。
3. `python3 sample/selftest.py` 88/88（v3 的 87 项全保留、断言未删改放宽；新增 T52：result-only directAnswers 篡改 6.0→9.9 使 verify+build 双 FAIL 并点名 Q1 drift、build 不覆盖篡改字节、空白-only 改动 PASS）。
4. guard 与一致性伪造：误指空目录 run → GUARD exit 2、旧 result sha256 不变；一致性伪造（answers.json+result.json 的 direct_answer/answer_sentences/answer_value/claim 文本/引用句全改 9.9）→ verify FAIL（citation-check drift / quote not verbatim in correction_notice#p002）。

## v4 版本对照修复（2026-12-09，本轮）

方法：v3 反降（66.6667→64.6667）归因到深度加固修过头。以 v2 判定口径为基线，用 41 组对抗探针双向验证 v3 四项改动（四维支持绑定、单位归一、运算命题真计算、更正链取最新）及前提纪律：每项先用 v2 缺陷复现组确认修复价值（F1/F2/U1/C1/B2 等全保留），再用合法改写组找误杀。结论：四项改动方向都对、实现各有一处过紧，v4 只修确证的过紧点，不回退防护、不新增产物类型、不加严门槛；样本 7 问结论与 v2/v3 逐项一致。

| # | v3 过紧缺陷（探针复现） | v4 修复 | 复测 |
|---|---|---|---|
| 1 | facet 在前置分句被误杀：「溶解氧阈值经修订后，现为6.0」→ weak（F3） | clause 绑定放宽：facet 在紧邻前置分句且值分句带关系词即绑定（A2 型「报告共12页，阈值见附件」facet 在后置分句，仍不结算） | T53 PASS；F2/G3 防护保持 |
| 2 | 同句实测+阈值选错值：「溶解氧浓度为6.8，阈值为6.0」→ weak（F9，值排序先挑主体分句的 6.8 再被 clause 门挡下） | 值排序 facet 分句优先：faceted 命题先挑 facet 分句的值 | T54 PASS；F10 保持 |
| 3 | 跨句指表/指代答空：「阈值见表1。表1列出溶解氧6.0」「阈值已更新。该值为6.0」→ weak（F7/F11，路由与绑定双漏） | 同 chunk 主体+facet 跨句绑定：兄弟句绑定主体+facet 时，本句命名主体或指代（该值…）即绑定；facet 已在本句出现时仍走分句规则（F2 不放行）；绑定 chunk 内的值句补路由（R3 chunk 路） | T55 PASS；T56/G1/G2 异主体借用防护 PASS |
| 4 | 前提纪律误触发：「第3次监测的水温」「第2组样本量」「第2章规定」被误判版本不存在、已答打成 absent（P1/P3/P4） | 版本指称只认第N版/vN版/协议vN/版本N，或 KB 有版本文件时的裸 vN；序数不再触发前提纠正与版本过滤 | T57 PASS；P2/G7/G8 真版本前提保持 |
| 5 | 运算操作数绑定过严：「湖滨站采集30份…」合计问算不出（O1/O4/O6，操作数分句不重复主体词） | 操作数资格放宽：分句命名主体，或带实体/阶段标签且单位族匹配（阶段资格同样过族过滤，溶解氧 mg/L 不进样本差值——样本 Q2 曾因此污染操作数致 SELF_CHECK FAIL，族过滤后修复） | T59 PASS；样本 Q2 相差 3 保持 |
| 6 | 明示聚合被复算覆盖：「平均水温17.5。夏季28，冬季8」算出 17.83（O2，明示值被当操作数） | 聚合句（平均/合计/共+无标签）不作操作数；文档明示聚合值优先于分项复算，复算值记入 adjudication；合成 claim 引用明示句、直答读作「源文件明示」，verify 溯源与 build 重派生同步认明示值 | T58 PASS（含 SELF_CHECK PASS）；O3/O8 明示总计保持 |
| 7 | 比值方向反转：「溶解氧是总氮的几倍」答 0.167（O7，操作数按收集序） | ratio/diff 按主体在问句中的提及序排序（阶段标签优先于通用主体词）；差值符号按少多少/多多少语义（O6 曾得 -3） | T60 PASS（6 倍）；T41 保持 1.25 |
| 8 | 阶段聚合混算：「实际合计」把计划份数算入得 98（G4） | 阶段命名聚合只算该阶段；站点标签剥离计划/实际前缀使同站同标签 | T63 PASS（68） |
| 9 | 同向界值吞冲突：≥6.0 与 ≥6.5 判兼容、静默取 ≥6.0（U2） | 同向界值等值才兼容（p 值界例外）；点满足界不冲突的语义保留 | T61 PASS（冲突）；G9/G10 保持 |
| 10 | 无日期更正被静默压掉：有日期更正 6.0 + 无日期再次更正 5.5 → 答 6.0（C2） | 无日期更正与有日期链不一致时报冲突（顺序不可确立）；更正明文指向新版（更正v2版…）时由更正治理、不重开冲突 | T62 PASS；C1/C3b 保持 |

四项改动去留结论：**四维支持绑定保留并放宽绑定距离**（主体+facet 必中不变，facet 位置从「值所在分句」放宽到前置分句/同 chunk 跨句，防护组 F1/F2/G1/G2/G3 无回归）；**单位归一保留**（等价换算无缺陷，仅同向界值兼容改为等值才兼容）；**运算命题真计算保留并补明示优先**（操作数资格放宽+族过滤+明示聚合治理，计算不再覆盖文档自述总计）；**更正链取最新保留**（日期序不变，补无日期冲突与指名新版治理）。前提纪律（v3 第 5 项）保留但收窄触发面。

复测汇总：对抗探针 41/41（修复组 F3/F7/F9/F11/U2/O1/O2/O4/O6/O7/O8/C2/C3b/P1/P3/P4/G4 全过，防护组 F1/F2/F8/F10/U1/U3/U4/C1/P2/B1/B2/K2/S1/G1/G2/G3/G5/G7/G8/G9/G10 无回归）；`python3 sample/selftest.py` 99/99（v3 的 88 项全保留、断言未删改放宽；新增 T53–T63）。验收（干净目录）：主路径 run+build+verify 三 PASS（exit 0/0/0）、契约仅 journal_submission_id 诚实 null 且在 unfilled 命名、case_id 一致；guard 空目录 exit 2 字节不变；result 直答篡改 verify exit 1 点名 Q1 drift；明示聚合案例 run/build/verify 三 PASS；trace validate valid（16 events）。

## v5 最后一次机会修复（2026-12-09，本轮）

方法：v4=69.0 为本题最佳、全平台最高 71.6667，本轮是最后一次提交机会。铁律不变：只修可确证真缺陷，先在 v4 上复现（答错/答空/SELF_CHECK 误 FAIL）才修，每项修复配防护探针双向验证，selftest 99 项断言不删改放宽，样本 7 问结论与 v4 逐项一致。探针共 86 组（缺陷组 48 + 防护组 38），全部在 v4 上先跑出缺陷证据再动手。

答错组（v4 复现 → v5 修复 → 复测）：

| # | v4 复现 | 修复 | 复测 |
|---|---|---|---|
| 1 | 「水温为-5°C」答 5°C（负号被值正则丢弃）；「铅浓度1.2e-3」答 1（指数截断） | FACT_RE 补负号与 e 记数法；×10 科学记数（含上标）整值抽取；区间正则补负值与摄氏度单位 | T67/T68 PASS；防护：范围 5.0-6.0、-5~-1 区间、H3 标识符不抽值均保持 |
| 2 | 「第1组18、第2组20」问第2组答 18（组别错位）；问湖滨站答河口站行值类错位同源 | 值分句抽实体/组别标签（站名/第N组/A组/第N次，中文数词序数归一），问句点名标签时值分句必须携带同标签；无标签问题得标签复合呈现 | T69 PASS；防护：问不存在的站 not_in_kb、无标签候选不冲突已标签支持、plain 问题组别复合 |
| 3 | 「处理后溶解氧提高了多少」答 5.0（处理前值被单值结算）；「提高到多少」答 5.0（取错侧） | 变化量问法（提高了多少等）入 diff 模式；处理前/后作操作数标签与位置门；运算检出但算不出时 weak 诚实答空，不再单值结算 | T70 PASS；防护：仅陈述「提高了1.0」靠明示聚合、单操作数诚实答空、比值方向 1.2、降低了多少 0.5 |
| 4 | 「进水20/出水22」问出水判冲突（进水/出水未区分） | 修饰词分组（storage/incubation/inlet/outlet/ambient/air/body/oil/oven）分句级比较，进水/出水作条件标签复合；命题点名修饰词时值分句必须携带 | T71 PASS；防护：plain 水温得进水/出水复合、保存 4°C 同句不入水温冲突 |

SELF_CHECK 误 FAIL 组（答对但自检红，v4 复现）：

| # | v4 复现 | 修复 | 复测 |
|---|---|---|---|
| 5 | 同 chunk 指代答 6.0 但 SELF_CHECK FAIL；「冷藏保存，其温度4°C」答对但 FAIL | 根因：verify 复算边时未传 chunk 绑定上下文，合法跨句支持被复算成 MENTIONS。`_recompute_edge` 改用与 graph 相同的 `chunk_context_for` 重建上下文 | T64/T66 PASS（含 SELF_CHECK PASS）；防护：篡改跨段落支持的直答 verify 仍 FAIL、删 claim 后诚实 unsettle |

答空组（召回损失，v4 复现）：

| # | v4 复现 | 修复 | 复测 |
|---|---|---|---|
| 6 | 跨段落指代「阈值见附表说明。¶该值为6.0」not_in_kb | 前一 chunk 的主体+facet 绑定仅对指代型值句（该值/此值/其值等）生效，裸实测值句不借位 | T64 PASS；防护：异主体指代、裸实测值借位、隔两段指代、中间插入他主体绑定均保持 not_in_kb |
| 7 | 「溶解氧为6.8」问浓度答空（浓度 facet 须显式出现） | 浓度 facet 可由浓度族单位隐含满足，前提是值分句无竞争 facet（阈值/饱和/检出限等） | T72 PASS；防护：实测值不结算阈值、饱和度 85% 不结算浓度、阈值值不结算浓度 |
| 8 | 「不是18而是17」「not 18 but 17」整句否定答空 | 对比否定：而是/but 之后的值判肯定，否定绑前段值；值排序对比后优先 | T73 PASS；防护：裸否定 was not 18 仍否定、未达到 18 仍不结算 |
| 9 | 同义漏检：溶氧量下限、含氧量、冷藏保存、标本、冷藏温度全答空 | 只补能复现漏检的同义对（溶氧量/含氧量/溶氧、标本、冷藏温度、下限/上限/不得少于/不得多于/不高于）；保存类同义词在问句概念展开时补形，不污染概念抽取（曾致 Q7 回归已回退） | T79 PASS；防护：冷藏保存期限 30 天不结算保存温度、DO 实测不结算阈值 |
| 10 | 上午/下午合计答空（操作数无标签）；「三次水温」平均被中文数词污染 | 时段标签（上午/下午等）入操作数标签；中文数词+量词抽值（九十七份→97，一个/第N 排除）；计数族补次/组/人等，操作数族过滤去掉 other 豁免 | T76/T78/T80 PASS；防护：一个样品不结算 1、第三组不抽 3 |
| 11 | 复合界值「不低于6.0且不高于8.0」只答 ≥6.0；大写 P<0.05 答空；Markdown 表格行双答空 | 同分句同主体双界合并为区间值；p 值概念显式补入问句概念；Markdown 管道表转表头标注行段（`站点=湖滨站 样本量=30`），无单位表值按问族规范单位入操作数 | T74/T75/T77 PASS；防护：不同主体双界不合并、表格缺站 not_in_kb、表格平均 19 |

未复现/不修方向：跨文件指代（facet 在文件 A、指代值句在文件 B）探针在 v4 复现为 not_in_kb，判定为诚实漏答不修——跨文件借位无法确证同主体，修了会打开异主体借用面，违背「宁可少修」铁律。a2 组探针在 v5 保持 not_in_kb 并作为防护记录。运算操作数同值多源低估方向：标签体系（站/组/时段/处理前/后）补齐后探针未再复现低估，未做额外归集改动。

复测汇总：探针 86/86（缺陷组 48 全修复且 SELF_CHECK PASS；防护组 38 全保持，含浓度隐含不借位、标签不串站、对比否定不放宽、跨段落不借位、运算不单值结算、篡改仍被抓）；`python3 sample/selftest.py` 116/116（v4 的 99 项全保留、断言未删改放宽；新增 T64–T80）。验收（干净目录 staging）：run --auto / build / verify 三 PASS（exit 0/0/0）；契约仅 journal_submission_id 诚实 null 且在 unfilled_contract_fields 命名、case_id 一致；guard 误指空目录 exit 2 且 result.json 字节不变（md5 一致）；result.json 直答篡改 verify exit 1 点名 drift。样本 7 问与 v4 逐项对照：Q1–Q7 verdict 与 direct_answer 全部 IDENTICAL（Q1 6.0 更正治理 / Q2 实际97计划100相差3 / Q3 not_in_kb / Q4 冲突17vs18 / Q5 湖滨湿地站 / Q6 not_in_kb / Q7 4°C，零差异）。

## 诚实边界

边判型是词面/机械的：极性绑定是分句级概念感知、非句法分析，同分句内指向其他名词的否定仍可能误导，Step 2 回读不可省。支持强度四维绑定对指代的跨距上限为同文档相邻段落（前一 chunk 绑定的主体+facet 仅对指代型值句生效）；跨文件指代与隔两段以上的指代仍降为 MENTIONS 最近证据（诚实漏答优于幻觉结算，但确为召回损失）。运算命题的操作数靠分句主体绑定+标签（站点/组别/时段/处理前/后/阶段/序次）归集，无标签的同文档多操作数按序次区分，标签缺失且同值多源时可能低估操作数；文档明示聚合值优先于复算，明示值本身写错时答案随文档（复算差异记在 adjudication）。单位归一化覆盖浓度/温度（含华氏）/长度/体积/质量/时长/剂量，ppm 按稀水溶液近似 mg/L；月份/年份时长不换算。更正链按文档日期排序，日期缺失的更正与有日期链不一致时报冲突而非猜序，链外更正（口头更正等）不在材料内则无法裁决。三元组检索对长 CJK 概念优于二元分词，但同义距离远的改写仍可能只落为 MENTIONS 最近证据。冲突限定词是词面的：修饰词分组（保存/孵育/进水/出水/环境/空气/体温/油温/烘箱）覆盖常见情形，分组外的新修饰词区分的量仍可能合并。PDF 覆盖 Flate/ASCII85/ASCIIHex + Tj/TJ + ToUnicode CMap；LZW 流与纯图扫描留作已记录的覆盖缺口。最新版不可读时的回退答案按构造即暂定，缺口已命名但最新版可能给出不同值。
