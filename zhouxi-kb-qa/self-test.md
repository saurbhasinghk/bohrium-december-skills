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

## 诚实边界

边判型是词面/机械的：极性绑定是分句级概念感知、非句法分析，同分句内指向其他名词的否定仍可能误导，Step 2 回读不可省。三元组检索对长 CJK 概念优于二元分词，但同义距离远的改写仍可能只落为 MENTIONS 最近证据。冲突限定词是词面的：仅靠远距离修饰词区分的量仍可能合并（保存/孵育守卫覆盖常见情形）。PDF 覆盖 Flate/ASCII85/ASCIIHex + Tj/TJ + ToUnicode CMap；LZW 流与纯图扫描留作已记录的覆盖缺口。最新版不可读时的回退答案按构造即暂定，缺口已命名但最新版可能给出不同值。
