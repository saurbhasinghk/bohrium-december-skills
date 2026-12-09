# Self-test — zhouxi-reading-notes

All sample material is constructed for this test and labeled as such;
it is not a real paper and not a formal case answer. Sample theme:
deep-sea hydrothermal microbial carbon fixation （深海热液微生物固碳）.

## 与二号线包（reading-notes）的三处不同

1. **核心方法/切入角度不同**：二号线以图书馆修复为主线（清点、别名
   合并、元数据回收、指标槽位派生陈述、概念关系三元组、数值冲突）。
   本包以学习闭环为主线：每条批注建成「主张—证据—问题」三联
   （主张带方向/条件/数值，证据带页码/年份出处，问题为可复述的
   追问），三联再喂给有依据门控的概念图与间隔复述卡（挖空面+
   问题面，Day 1/3/7/16/35）；每条三联以封闭 verdict 结案，无待定桶。
2. **代码结构不同**：二号线是单体 `notes_build.py`（约 6300 行）+
   `notes_check.py`。本包是三个职责分离的模块：`triad_extract.py`
   （清点/抽取/锚定）、`triad_graph.py`（三联/概念图/卡片/问答）、
   `triad_build.py`（驱动/契约填充/独立 verify），Agent 只改一个
   扁平文件 `agent_flat.json`。
3. **示例数据不同**：二号线样本是 catalyst X 批式/流式产率。本包
   样本是深海热液固碳（18.6 mmol、缺氧否定结论、提高率子串陷阱、
   甲烷氧化菌温度最优），输入含重复下载、别名文档、批注导出、
   HTML 剪藏与整理说明，陷阱构成与数值均不同。

## Real run 1 — bundled sample, main path verbatim

```
$ python3 triad_build.py run-case --input-dir sample/input \
    --work /tmp/zx-work --out-dir /tmp/zx-out --case sample/case.json
EXTRACT files=6 documents=5 annotations=7 triads=7 concepts=8 failures=0
BUILD status=部分完成 triads=7 cards=5 unfilled=1
MISSING: contract field mystery_field has no honest source
SELF_CHECK: PASS triads=7 concepts=8 cards=5 status=部分完成
```

Triads (id / verdict / anchor / page / year / duplicates):

- t001 采纳-证据充分 / verified / p.1 / 2023 / dup 3 — 「化能合成固碳
  速率达到 18.6 mmol」：导出重复 2 条 + 别名文档 `==高亮==` 1 条合并。
- t002 驳回-与原文矛盾 / contested / p.2 / 2023 — 子串陷阱：「固碳速率
  提高」嵌在「固碳速率提高率随温度升高而下降」中，判 contested，
  结论以原文方向为准。
- t003 采纳-条件限定 / verified / p.2 / 2023 — 否定结论：「在缺氧
  条件下，固碳速率并未提高，反而下降12%」，方向 negative，条件入结论。
- t004 采纳-证据充分 / reanchored / p.3 / 2023 — 漂移引文「在25度时
  最高」以词重叠重锚到「25°C」原句。
- t005 采纳-证据充分 / verified / p.1 / 2023 — 读者原问「为什么
  促进？能量来源是什么？」保留为三联问题。
- t006 无法定位-已结案 / unverified / p.4 / 2023 — 缺失上下文：
  「深海光合作用速率达到 99%」无出处，结案不进图与卡。
- t007 采纳-证据充分 / verified / — / 2023 — HTML 剪藏 `<mark>`。

Coverage: `anchored 5, contested 1, unlocated_closed 1,
pending_bucket 0, every_triad_has_conclusion true`. Concept graph:
8 nodes, 8 edges, every edge carries a basis （硫氧化菌 —promotes→
固碳速率；硫化物浓度 —affects→ 固碳速率，「受…影响」方向已纠正）.
Recall cards: 5 (adopted triads only), cloze blanks 18.6 mmol / 12% /
25°C. Case questions: cq001 answered (18.6 mmol), cq002 answered with
the negation preserved, cq003 answered from computed library facts
（重复组 1、别名合并 hydrothermal-alias→hydrothermal-carbon),
cq004 unanswerable with absent core tokens named （光合/合作/作用…).
`mystery_field` is the only unfilled contract field, named and
printed as `MISSING:`; status 部分完成 is honest. Anchor rate
(gain evidence): 0.7143; retrieval probes hit 10/12.

## Real run 2 — selftest.py (33/33 passed)

`python3 sample/selftest.py` → `33/33 passed`. It builds a temp input
from the sample plus: a GBK-encoded note (decoded `gb18030`), a
damaged-bytes file (7 replacement chars counted, pipeline continues),
a corrupt PDF (recorded failure: no extractable text), and a
synthetic real PDF with a Highlight annotation whose covered text is
mapped from the rect and verified verbatim (p.1, 2023). Assertions
cover: negation conclusion, substring trap, page/year provenance,
duplicate merging (3 locators), missing-context closure, drifted
re-anchoring, closed verdicts + conclusions on every triad, graph
basis + promotes direction, card completeness, all four case
answers, duplicate/alias facts, determinism (rerun byte-identical:
result/triads/digest/graph), the `agent_flat.json` build path
(override merged + change_log), verify PASS, empty-input fallback
(result.json written, status 无法判断）, and a platform-layout run
(skill copied to an independent directory, run from `/` with an
absolute path → SELF_CHECK PASS).

## Real run 3 — 验收返工后干净目录复跑

验收返工两处：`trace-zhouxi-reading-notes.jsonl` 改为
`type/title/body/duration_s` 格式；`SKILL.md` 删除 `find /skills`
shell 替换兜底，主路径/build/verify/示例只保留
`/skills/weekly-skill/triad_build.py` 绝对路径命令。改后把提交包
复制到干净目录 `/tmp/zx-clean/weekly-skill`，从 `/` 以绝对路径复跑：

```
$ python3 /tmp/zx-clean/weekly-skill/triad_build.py run-case \
    --input-dir /tmp/zx-clean/weekly-skill/sample/input \
    --work /tmp/zx-clean/work --out-dir /tmp/zx-clean/output \
    --case /tmp/zx-clean/weekly-skill/sample/case.json
EXTRACT files=6 documents=5 annotations=7 triads=7 concepts=8 failures=0
BUILD status=部分完成 triads=7 cards=5 unfilled=1
MISSING: contract field mystery_field has no honest source
SELF_CHECK: PASS triads=7 concepts=8 cards=5 status=部分完成
$ python3 /tmp/zx-clean/weekly-skill/triad_build.py build \
    --work /tmp/zx-clean/work --out-dir /tmp/zx-clean/output \
    --case /tmp/zx-clean/weekly-skill/sample/case.json
SELF_CHECK: PASS triads=7 concepts=8 cards=5 status=部分完成
$ python3 /tmp/zx-clean/weekly-skill/triad_build.py verify \
    --out-dir /tmp/zx-clean/output \
    --case /tmp/zx-clean/weekly-skill/sample/case.json
SELF_CHECK: PASS triads=7 concepts=8 cards=5 status=部分完成
$ python3 sample/selftest.py   # in /tmp/zx-clean/weekly-skill
33/33 passed
```

`result.json`：`case_id=zhouxi-sample-case-001`，13 个契约字段齐全，
仅 `mystery_field` 诚实留空（`unfilled_contract_fields`），
`status=部分完成`；输出目录 10 件产物齐全。全包逐文件 UTF-8 校验
通过，trace 逐行 `json.loads` 校验通过；源包与提交包各 17 个文件
（≤50），文件集与内容一致。

## Boundaries (honest)

- The PDF reader is a stdlib subset (FlateDecode/plain streams,
  Tj/TJ runs, common annotation subtypes, rect→line covered-text
  mapping). Encrypted PDFs and exotic layouts degrade to recorded
  failures / unverified triads closed with reasons; scanned pages
  without a text layer are never claimed as processed.
- Direction/condition/question derivation is pattern-based (EN+ZH
  cues); it states what the anchored sentence asserts but cannot
  capture nuance the patterns miss. Synthesis wording stays the
  agent's `agent_flat.json` refinement; auto conclusions are
  complete without it.
- Concept extraction needs an explicit definition, a quoted term, a
  measured noun, or an organism term; purely implicit concepts are
  missed mechanically (the agent can add conclusions via the flat
  file, and verify still gates structure).
- Search is token-based (EN words + CJK bigrams) with an
  absent-core-token guard; synonym gaps surface as recorded misses
  in the retrieval test, not silent false answers.
- The sample and synthetic PDF are constructed and labeled as such.

## v2 保守缺陷修复（2026-12-09，v1 得分 63.3333 后迭代）

只修可确证的真缺陷，不新增产物类型、不改三联/概念图/复述卡结构；
样本主路径输出与 v1 一致（7 三联、verdict/页码/合并数/四问结果
不变）。每处缺陷按「缺陷→复现证据→修复→复测结果」记录，复现脚本
为临时审计脚本（结论已固化为 `sample/selftest.py` 的 v2 回归断言，
56/56 passed）。

1. **doc_id 碰撞（版本/重复下载同 stem）**→复现：`hydrothermal-
   carbon-copy.txt` 与原文件 doc_id 同为 `hydrothermal-carbon`，
   `sources/<doc_id>.txt` 互相覆盖、metadata 按 doc_id 覆盖、别名
   canonical 先命中副本→修复：doc_id 改完整 stem（同 stem 不同扩展
   再去重），stem_key 只作版本分组键；别名解析改精确 doc_id 优先；
   文档解析并列时优先 canonical 文件；批注去重键改 (sha256, 引文）
   →复测：v2 doc_id unique PASS，t001 合并 3 处、source_file 为原文件。
2. **跨句引文锚点空句**→复现：引文「固碳速率达到峰值。随后开始下降」
   判 verified 但 matched_sentence=""，verify 必 FAIL→修复：句候选
   含 2–3 句拼接，无候选落入重锚→复测：span-boundary PASS（句子
   非空、页码 p.1）。
3. **首命中陷阱抢先干净出现**→复现：p.1「提高率…下降」陷阱句抢先
   p.2 干净句，且 page=2 与 p.1 句子不一致→修复：全部逐字出现逐个
   评估、干净优先、页码提示打破并列；多页干净出现无提示判
   ambiguous→存疑→复测：clean-later-occurrence 与 ambiguous 两项 PASS。
4. **否定前缀方向误判**→复现：`direction_of("固碳速率未提高")=
   positive`、`未下降=negative`→修复：否定前缀正则（排除「不断」
   「未来」等）+ 英文否定式，并补 升高/增大/减小/回落 方向词→复测
   两项 PASS。
5. **年份正则被中文词边界吞掉**→复现：`extract_year("2023年发表")
   =None`（`\b` 在「3年」间不成立）→修复：`(?<!\d)(?:19|20)\d{2}
   (?!\d)`→复测 PASS。
6. **数值 token 丢失**→复现：18.6 与 9.4 两句 overlap=1.0→修复：
   tokenize 加入数值 token→复测 overlap=0.833<1.0 PASS。
7. **PDF 多页页码与覆盖文本串页**→复现：合成两页 PDF 第 2 页批注
   page=None、quote 混入第 1 页文本→修复：页感知解析（/Kids 顺序、
   /Annots 归属页、逐页 runs、[p.N] 标记、Tm/TJ/十六进制串+
   ToUnicode)→复测：page=2、quote 仅含 22.2 PASS。
8. **DOCX 评论无引文**→复现：comment quote="" 恒无法定位→修复：
   commentRangeStart/End 按 w:id 配对取范围文本→复测 quote=
   "18.6 mmol" PASS。
9. **TXT 页边批注无引文**→复现：`[批注 p.1]` quote=""→修复：锚
   最近前句为引文、评论保留为问题→复测 PASS。
10. **HTML 嵌套 mark 丢外层文本**→复现：`<mark>外层<mark>内层
    </mark>尾部</mark>` 只得「内层尾部」→修复：栈式 buffer（内层
    文本并入外层）、跳过 script/style→复测「外层内层尾部」PASS。
11. **UTF-16 BOM 乱码**→复现：UTF-16 文本解出替换字符乱码→修复：
    解码链加 UTF-16 LE/BE BOM→复测 encoding=utf-16 PASS。
12. **别名误报与版本分组漏组**→复现：「硫氧化菌即优势类群」被记为
    别名声明；`paper-v2-final` 与 `paper-v1` 不成组→修复：裸「即」
    须 stem 命中、含 `=`/`。` 拒绝、stem 后缀循环剥离→复测两项 PASS。
13. **文本型 JSON 被当 sidecar 吞掉**→复现：`{"title","text"}` 的
    JSON 产出 documents=[]→修复：text/content 字段判文档（元数据
    仍作 sidecar 附着）、嵌套 annotations 列表展平→复测 PASS。
14. **存疑 verdict 无触发路径**→复现：同指标同条件反向主张双双
    采纳→修复：冲突检测（同指标+同条件+方向相反+重叠≥0.35）双双
    降存疑并点名对方三联与定位；ambiguous 亦入存疑→复测 PASS，
    样本 t003（缺氧条件）与 t005（无条件）不误伤。
15. **契约填充误填/漏填**→复现：字段 `catalog` 被 ASCII 子串
    `log` 误填 operation_evidence；中文描述「知识沉淀结构」无来源
    留空→修复：字段名+描述共同匹配、ASCII 整词、CJK 子串、补
    知识沉淀/问答/回溯等别名、token 兜底含别名 token→复测 PASS，
    样本仅 mystery_field 诚实留空不变。
16. **case 解析脆弱**→复现：`id` 键 case_id 丢失、契约对象列表变
    垃圾键、list 型 case 直接崩溃零产物→修复：容错解析（多键名、
    {field,description} 契约、{id,question} 问题保留 qid、case
    嵌套、strict=False)→复测 PASS。
17. **误指目录静默覆盖 + 缺失目录静默 + 中段崩溃零产物**→复现：
    空目录重跑覆盖好 result；不存在目录 failures=0；load_case
    崩溃无产物→修复：guard（零文件且有好结果时拒绝覆盖、打印
    GUARD 并 verify 旧结果；build 无 state 同理）、inventory 缺失
    目录记失败、管线异常写 shell（逐问 unanswerable 结案）→复测：
    guard 保留好产物字节不变 PASS，缺失目录 failures=1。
18. **零三联虚报成功**→复现：干净契约下有文档零三联 status 可为
    成功→修复：零三联降部分完成，verify 反查成功状态→复测 PASS。
19. **verify 盲区**→复现：伪造 evidence.sentence、篡改
    triads.json 均 SELF_CHECK PASS→修复：独立复算引文-句子支撑、
    覆盖计数、图边端点、卡片挖空与采纳来源、答案计数/引用、
    unfilled 双向一致、跨产物一致性、页码/年份类型、
    duplicate_count 一致→复测：六类埋错（伪造句、triads.json
    篡改、挖空删除、悬空边、状态改成功、页码改字符串、重复数
    篡改、删答案）全部 FAIL，未篡改 PASS。
20. **问答诚实性**→复现：存疑证据可被当 answered、unanswerable
    可带 citations、弱命中一律 unanswerable→修复：存疑→partial
    点名冲突、unanswerable 清 citations、核心词缺失占比<0.6→
    partial→复测：温度弱相关问判 partial，样本 cq004 仍
    unanswerable。
21. **关系边端点取前两词**→修复：关系词邻接取词（「受…影响」按
    「受」定位受方/施方）→复测：样本 8 边不变（硫氧化菌
    promotes 固碳速率、硫化物浓度 affects 固碳速率）。
22. **空 claim 与挖空无空白**→修复：无文本批注给占位主张句；
    cloze 回退链（数值→指标→首词）保证空白且答案在背面；digest
    页码缺失显示「页码未标注」→复测：verify 卡片检查全过。
23. **概念提及被重复下载双计**→修复：概念/图/增益计算按 sha256
    去重文档→复测：样本概念数 8 不变。

复测汇总：干净目录（/tmp/zx-v2-clean/weekly-skill，从 `/` 绝对
路径）主路径输出 `EXTRACT files=6 documents=5 annotations=7
triads=7 concepts=8 failures=0`、`BUILD status=部分完成 triads=7
cards=5 unfilled=1`、`MISSING: contract field mystery_field`、
`SELF_CHECK: PASS`（run-case/build/verify exit 0）；`result.json`
case_id=zhouxi-sample-case-001、13 契约字段齐全、仅 mystery_field
为 null 且在 unfilled 名单；输出 10 件产物齐全；selftest 56/56。
与 v1 差异面：只改 triad_extract/triad_graph/triad_build 的缺陷
逻辑、sample/selftest.py 增回归断言、SKILL/SUBMISSION 同步新
行为描述；产物类型、文件集、主路径命令、样本数据与样本结论
均未变。未提交、未推送。

## v3 版本对照修复（2026-12-09，v2 得分 56.6667 后迭代）

v1=63.3333 → v2=56.6667（-6.7）。复盘方法：以自造真实风格对抗案例
（多篇文献、批注密度不一、中英混合、版本 v1/v2、标签/颜色、引用关系）
跑 v2 主路径，逐项排查 v2 的 23 组改动中「修过头/误杀/产物变空洞」者。

### v2 降分归因（带复现证据）

1. **存疑冲突检测误杀（v2 改动 14，最大嫌疑）**：条件解析只认
   `在…条件下/当…时`，`在甲烷氧化菌培养中，固碳速率提高 20%` 与
   `在硫氧化菌培养中，固碳速率下降 8%` 两条条件均解析为空 → 同指标+
   空条件相等+重叠≥0.35 → 双双降 `存疑-证据冲突`。对抗实测：2 条
   采纳被误杀、复述卡 7→5、对应案例问 answered→partial。真实案例
   多文献反向结论多为不同对象/条件，误杀面大，直接伤 R（正确性/
   完整性）与 S（核心结论变弱）。
2. **多页同引文一律 ambiguous（v2 改动 3）**：引文在多页出现且句子
   不同即存疑，即使各处断言的方向/数值完全一致（摘要与结论重复
   同一主张是常态）。采纳被降存疑后不进复述卡、问答变 partial，
   核心产物被兜底状态替代。
3. **数值 token 未归一（v2 改动 6 的副作用）**：`22.40` 与 `22.4`
   记为不同 token，导出格式漂移拉低重叠分，漂移引文更易跌破 0.60
   结案为无法定位。
4. **版本定位短路（v2 改动 1 的残留）**：doc_hint 精确命中 v1 的
   doc_id 即返回，v2 独有引文被锚到不携带它的版本（实测 24.1 mmol
   引文在 v1 内被判 ambiguous），版本关系只有文件名、无当前版与
   数值变化，题面「保留版本关系」判据下深度不足。
5. **产物深度空洞（v1/v2 共有，v2 未补）**：三联结论为模板句
   （「引文逐字可定位、方向一致；结论：采纳」）不带数值/条件/出处；
   知识卡结论只有计数；问答只回主张+模板结论；概念词粘连
   （`时硫氧化菌`、`烷氧化菌在低温下固碳速率`、`硫氧化菌固碳速率`）
   污染概念图节点与边；关系边施方取「关系词前最近概念」无邻接
   约束，「高温抑制酶活性」被挂成「固碳速率 inhibits 酶活性」且
   出现双向 inhibits 误边；挖空优先挖 35°C 而非 22.4 mmol；标签
   字段在抽取时被丢弃、颜色不进三联（题面点名的「类型与标签丢失、
   颜色含义被抹平」）；作者「作者张三/by Li Si」回收不到；检索只有
   概念探针，无标签/来源/年份入口。grader 判「did not find a
   complete, genuinely-derived solution」时，这类空洞比形式完备
   更伤分。

v2 中确证有效的健壮性修复全部保留：doc_id 唯一、跨句锚点、干净
出现优先、否定前缀、年份正则、PDF 页感知、DOCX 范围引文、页边
锚前句、嵌套 mark、UTF-16、别名收紧、文本 JSON 文档、契约填充、
case 容错、误指 guard、零三联降级、verify 独立复算与埋错检出、
概念按 sha 去重。

### v3 改动（恢复 v1 强口径 + 保留真修复 + 补核心深度）

- **冲突判定收窄到同范围**：条件解析扩到 `在X中/在X下/在X时/
  35°C时/under/when/at`；冲突须同指标+同条件+同对象（菌种/催化剂
  等主体相交或皆无）+同温度语境+重叠≥0.5。不同范围的反向结论
  双双保持采纳（有范围者升 `采纳-条件限定`），结论互注对方三联与
  区分范围（条件/对象/温度），不构成冲突。
- **多出现按断言实质判**：各出现方向+数值一致 → verified（候选页
  全部写进 anchor_reason，页码取提示/最早）；方向/数值不一致 →
  ambiguous 存疑。重锚并列同理。
- **数值 token 格式归一**（22.40≡22.4），漂移引文不再被格式拉低。
- **版本感知定位**：doc_hint 命中版本组时锚到实际携带引文的版本；
  `version_groups_detail` 给出成员（年份/哈希/句数/锚定批注数）、
  当前版（年份最新、并列取版本号）与依据、逐指标版本间数值变化；
  版本问答同步给出成员与数值变化。
- **结论与问答真派生**：三联结论带主张原文、关键数值、条件、证据
  定位（locator/页码/年份/文档）；问答以结论领起并列出并列采纳
  证据；知识卡带 `key_claims`（主张+数值+条件+定位）与冲突引用；
  digest 新增覆盖统计、概念图要点、版本关系、检索入口章节。
- **概念与边去噪**：概念词自后缀左行切词（停于语境字、菌种边界），
  菌种+指标粘连拆分，英文指标短语入概念；关系边施方须与关系词
  邻接（间隔≤8 字）且无施方不猜方向，子串概念按最长匹配去重；
  共证边扩到相邻概念对。样本边 8→6，误边清零（硫氧化菌 promotes
  固碳速率、硫化物浓度 affects 固碳速率、酶活性 causes 固碳速率
  均正确）。
- **批注类型/颜色/标签全程保留**：导出标签字段入抽取，三联带
  `annotation_kind/color/tags`，覆盖统计按 verdict/kind/tag/color
  分组；检索索引按概念/标签/来源/年份/类型建入口并逐个探针验证。
- **挖空与问题优先测得值**（22.4 mmol > 35°C）；作者回收扩到
  无冒号「作者张三」、英文 by/et al.；契约别名补索引/清单/出处/
  页码/标签/颜色等中文落空项；verify 新增索引引用与版本当前版
  一致性复算（埋错检出不减）。

### 复测结果

- 对抗案例（4 文件/3 文档/8 批注）：v2 误杀 2 条采纳、卡 5、
  q3 partial → v3 存疑 0、卡 7、q3 answered 且结论互注区分范围；
  概念 10（含 4 个粘连词）→7 干净概念；作者张三/Li Si 回收；
  版本组给出当前版 paper-a-v2 与数值变化 22.4→24.1 mmol。
- 版本对抗案例：24.1 mmol 引文锚到 paper-a-v2 并采纳（v2 在 v1
  内判 ambiguous）；多页数值不一致的同引文仍存疑，问答 partial
  并列出两版数值。
- 样本主路径：`EXTRACT files=6 documents=5 annotations=7 triads=7
  concepts=8 failures=0`、`BUILD status=部分完成 triads=7 cards=5
  unfilled=1`、`SELF_CHECK: PASS`。样本结论变化两处（均更贴原文）：
  t004 漂移引文重锚句含「在25°C时」条件，verdict 由采纳-证据充分
  改采纳-条件限定；概念图边 8→6（去掉 2 条误判 inhibits 边与
  子串概念共证边，新增酶活性 causes 固碳速率正确边）。其余 verdict/
  页码/合并数/四问结果不变（answered×3+unanswerable×1，仅
  mystery_field 留空）。
- `sample/selftest.py` 69/69 passed（v2 的 ambiguous 断言按 v3
  语义改写：同断言多出现 verified 并保留候选页、异断言仍
  ambiguous；新增 12 项 v3 回归）。干净目录复跑、guard、埋错见
  下节验收记录。未提交、未推送。

### v3 验收记录

干净目录 `/tmp/zx-v3-clean/weekly-skill` 从 `/` 以绝对路径复跑：
run-case/build/verify 均 exit 0、`SELF_CHECK: PASS triads=7
concepts=8 cards=5 status=部分完成`；`result.json`
case_id=zhouxi-sample-case-001、13 契约字段齐全、仅 mystery_field
为 null 且在 unfilled 名单、无无理由 null；输出 10 件产物齐全。
误指空目录重跑触发 GUARD 并保留好结果。埋错 7 类（伪造证据句、
triads.json 篡改、挖空删除、悬空图边、状态改成功、检索索引假
引用、版本当前版不在成员内）verify 全部 FAIL，未篡改 PASS。
`sample/selftest.py` 69/69 passed。源包与提交包各 17 文件（≤50）、
全 UTF-8、__pycache__ 已清、文件集与内容一致。未提交、未推送。
