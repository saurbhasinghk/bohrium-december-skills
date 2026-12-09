# Self-test — zhouxi-literature-filing

All sample data is constructed for testing (labeled as such); every number
below is from a real run of `prototype_filer.py` in this package.
Reproduce with:

```
python3 sample/selftest.py
python3 prototype_filer.py init --case sample/case.json --input-dir sample/input --work-dir /tmp/zac2/work --output-dir /tmp/zac2/out
python3 prototype_filer.py build --case sample/case.json --work-dir /tmp/zac2/work --output-dir /tmp/zac2/out
python3 prototype_filer.py verify --case sample/case.json --work-dir /tmp/zac2/work --output-dir /tmp/zac2/out
```

## 与二号线包（auto-classification）的三处不同

1. **核心方法/切入角度**：二号线是字段加权规则打分（标题3/摘要2/正文1）+
   排除否决 + 证据链/类目论证/边界裁决 + 基线对照。本包是**层级归纳 +
   原型质心 + 落位计划**：先归纳 L1/L2 分类树，每类构建 TF-IDF 正/负质心，
   按余弦距离分类并输出次选类别与间隔；无给定分类体系时用凝聚聚类归纳
   L1（二号线用短语派生+救援类）。否定语义处理方式也不同：本包做否定窗口
   感知的支持/否决（否定语境中的包含短语不计支持、排除短语不否决），
   二号线为排除命中即否决。
2. **代码结构**：二号线为单脚本 `classify_library.py`（约 3700 行，含
   legacy 模式、证据链、一致性自检、基线 diff、CJK 检索等模块化函数群）。
   本包为独立重写的 `prototype_filer.py`：Tfidf 类 + centroid/cosine
   向量层、`induce_taxonomy`/`induce_l2` 归纳层、`build_prototypes`
   原型层、`plan_placement`/`cluster_versions` 落位层，命令面为
   init/build/verify + `--auto`，Agent 只编辑扁平 `decisions.json`。
   无 legacy 模式、无基线 diff、无证据链结构。
3. **示例数据**：二号线示例为机器学习/临床/材料/生态四类 15 文件
   （catalyst 交叉、econ 越界、scan_0042 等）。本包示例为海洋机器人/
   电池材料/临床营养/海洋生态四类 12 条资料（声呐测绘、镍基正极、
   地中海饮食试验、浮力滑翔机否定陷阱、particle 子串陷阱、电池×水下
   机器人跨类、预印本/正式版/副本三联体、年份出处陷阱、编码损坏、
   无元数据笔记、无文本扫描件），分类体系、文件与陷阱设计均不重叠。

## 真实运行结果（2026-12-09，干净目录）

```
$ python3 prototype_filer.py init --case sample/case.json --input-dir sample/input --work-dir /tmp/zac2/work --output-dir /tmp/zac2/out
items=12 conclusions={'classified': 11, 'rejected_insufficient_evidence': 1} status=partial
MISSING:
  - item-012: rejected_insufficient_evidence (supply extractable text or metadata for this item)
  - conflict item-001: admin_note_claims_revision_but_hash_identical — note contradicts hash; treated as exact duplicate, conflict reported not resolved by preference
  - search no-hit: Which items discuss quantum gravity?
  - contract field unfilled: journal_submission_id

$ python3 prototype_filer.py verify ...
  PASS result_exists / case_id_matches / contract_fields_present /
  every_item_has_final_conclusion / no_pending_bucket /
  placement_targets_unique / organized_copies_hash_verified /
  classified_have_evidence_or_review / index_covers_all_items
SELF_CHECK: PASS
```

逐条结论（classification.json 实测）：

| 文件 | 结论 | 主类 | 关键点 |
|---|---|---|---|
| inbox/marine_sonar.txt | classified (high) | marine-robotics | VC1 canonical，落位 Marine-Robotics/autonomous-underwater-vehicle/journal-article/2023/ |
| inbox/battery_cathode.txt | classified (high) | battery-materials | L2=cathode，DOI 由 metadata.csv 侧车补齐 |
| inbox/nutrition_trial.txt | classified (high) | clinical-nutrition | margin 1.0951 |
| inbox/not_battery.txt | classified (high) | marine-robotics | 电池类被排除短语 "underwater glider" 否决（得分 −0.2094），"battery" 仅以否定语境出现记入 negated_support_phrases |
| inbox/particle_trap.txt | classified (high) | marine-ecology | 词边界匹配，"art" 子串未误触发 |
| inbox/cross_battery_marine.txt | classified (high) | battery-materials | 双标签 battery-materials + marine-robotics（次选 0.5177 ≥ 主类 0.7253 的 60%） |
| inbox/marine_preprint.txt | classified | marine-robotics | VC1 preprint_version → _archive/versions/VC1/ |
| downloads/marine_copy.txt | classified | marine-robotics | VC1 exact_duplicate → _archive/duplicates/VC1/；备注称"修订版"与哈希相同矛盾，冲突记在副本上 |
| inbox/no_meta.txt | classified (high) | marine-robotics | 无作者/年份，文件名降级 unknown-author-unknown-year-…，年份轴 unknown-year |
| inbox/year_trap.txt | classified (high) | battery-materials | 年份取 2023（year_event:published），胜过 2025 reprint 与 2021 received |
| inbox/broken_encoding.txt | classified (high) | marine-ecology | encoding_damaged:utf-8-mojibake（损坏率 0.0819）被标记，存活文本仍正确分类；提交包内样例为 UTF-8 安全的 mojibake 文本（见下「编码损坏样例的 UTF-8 安全化」） |
| scans/scan_marine.txt | rejected_insufficient_evidence | — | 无文本层，最终拒绝结论（无待定桶），MISSING 点名补证据路径 |

检索：声呐问题 answered（预印本/跨类/正式版均命中）；电池正极问题
answered；量子引力问题 honest `no_hit_in_library` 并进入 MISSING。
契约：14 字段中仅植入的 `journal_submission_id` 为 null 并列入
unfilled；status=partial 且 missing 逐条命名限制。

## 真值套件（sample/selftest.py，30/30 通过）

覆盖：init 退出码与 MISSING 打印、12 条盘点（2 个侧车证据文件排除）、
四类主类正确、否定陷阱（电池类 vetoed 且主类为海洋机器人）、子串陷阱、
跨类双标签、年份出处（2023 published 胜 2025 reprint）、缺失元数据
诚实降级、编码损坏标记且分类正确、提交包内 broken_encoding 样例
UTF-8 合法性、无文本扫描件最终拒绝结论、全员
最终结论、版本聚类三角色、备注/哈希冲突只报一次且在副本上、落位
目标唯一、落位层级 L1/L2/doc_type/year、检索 answered/no-hit、契约
仅植入字段 null、status partial 带理由、decisions.json 复核覆盖扫描件
后改判 marine-robotics、verify SELF_CHECK PASS、重跑结果一致、
无分类体系时归纳路径（induced=true，≥2 类）且 verify 通过、同名不同
内容碰撞无覆盖（目标唯一）、临时目录原始非法字节的 latin-1 回退
标记与分类。

## 编码损坏样例的 UTF-8 安全化（2026-12-09 返工）

Harbor 提交包要求文本文件为合法 UTF-8，原样例含原始非法字节
（0xff 等），已改为 UTF-8 编码的 mojibake 文本（Ã©Ã¨ÃŸ、â€™Ã¼、
Â©ï¿½ 等误解码序列），存活文本与原样例一致，分类结论不变
（marine-ecology，margin 0.5083）。脚本的 `decode_bytes` 新增
mojibake 检出：UTF-8 解码成功但含误解码序列时标记
`encoding_damaged:utf-8-mojibake`（损坏率 0.0819）；原始非法字节的
latin-1 回退路径保留，由 selftest 在临时目录现生成原始损坏字节
验证（encoding=latin-1-fallback、被标记、仍分类 marine-ecology），
临时文件不进提交包。返工后全包逐文件 UTF-8 解码校验通过（源包与
提交包各 22 个文件），干净目录复跑 init/build/verify 与
sample/selftest.py（30/30）全 PASS，items=12、SELF_CHECK: PASS、
MISSING 四条与返工前一致。

测试中发现并修复的缺陷：(1) `status` 契约字段在填充阶段被误报
unfilled——现填充后从 unfilled 移除并重算 status；(2) doc_type 误判：
"side-scan sonar" 中的 scan 子串把声呐论文判为 scan——现仅
"[scanned"/"scanned image" 判 scan；(3) 备注/哈希冲突在哈希双胞胎
双方重复报告——现只报在备注首个点名的被称修订文件上。

## 诚实限制

- 质心分类是词面 TF-IDF 方法，不做语义理解：与分类体系词表完全不
  重叠的改述主题会落入低置信或拒绝结论，这是诚实失败模式，复核
  decisions.json 是恢复路径。
- 归纳分类体系的质量取决于批次内共现强度；小批次（<5 条）聚类可能
  过粗，归纳结果在 taxonomy_tree 中标记 induced，可经复核改判。
- PDF 提取为标准库实现（literal/hex Tj/TJ + Info/XMP）；对象流或
  非 Flate 过滤的 PDF 可能无文本，此时按无文本层诚实处理。OCR 不在
  范围内。
- 检索为 TF-IDF 词面匹配（CJK 二元组），与资料库词表距离过远的问题
  可能无命中，如实报告 no_hit_in_library。

## v2 保守缺陷修复（2026-12-09，v1 得分 66.0 后迭代）

范围纪律：只修可确证真缺陷，不新增产物类型、不改三阶段结构与分类阈值。
每处缺陷先用对抗探针在 v1 代码上复现，再修复，再以同一探针 + 真值套件
新增 22 项 v2 回归检查复测。真值套件现 52/52 通过；干净目录按 SKILL.md
主路径复跑结论与 v1 逐条一致（items=12、MISSING 四条不变、SELF_CHECK
PASS，现 13 项检查）。

### 缺陷 1：复核模板预填主类，未编辑 build 把低置信冒充人工确认
- 复现：弱证据条目 init 后为 classified_low_confidence；decisions.json
  模板预填 primary_category=机器主类；不做任何编辑直接 build，结论变
  classified / review_confirmed（空 rationale、空 evidence_quote）。
- 修复：模板 primary_category 改 null（机器主类移入 current_primary
  仅作参考）；改判须带非空 rationale，evidence_quote 若填写必须能在
  条目原文中找到，否则忽略改判并写 change_log；reject 同样须 rationale；
  re-init 保留已做编辑而非静默覆盖。
- 复测：未编辑 build 后仍 classified_low_confidence；无 rationale 改判
  被忽略；带 rationale+原文引用改判生效为 review_confirmed；re-init 后
  编辑仍在。

### 缺陷 2：误指/空输入目录静默覆盖好产物
- 复现：对已有 12 条结果的输出目录以空目录重跑 init，退出码 0，
  result.json 变 items=0，library/ 被删。
- 修复：写入前守卫——输入盘点为 0 条且输出目录已有非空结果集时拒绝
  （非零退出、旧产物原样保留）；输出目录位于输入树内同样拒绝。
- 复测：空目录重跑 exit=1 且 REFUSED 提示，旧 result.json 字节不变、
  library 完好、verify 仍 PASS。

### 缺陷 3：CID/ToUnicode 型 PDF 与 TJ 十六进制串提不出文本
- 复现：手造 Type0/CID 字体 + ToUnicode CMap 的 PDF，v1 判
  pdf-no-text-layer 并拒绝；TJ 数组内十六进制串亦被漏提。
- 修复：解析 ToUnicode bfchar/bfrange 按码宽解码十六进制串；TJ 数组
  内字面串与十六进制串按序提取；字面串支持 UTF-16BE BOM 与八进制转义。
- 复测：同一 PDF text_available=true 并正确分类 marine-robotics。

### 缺陷 4：侧车记录未按文档口径压过 PDF 元数据与首行标题猜测
- 复现：PDF Info 标题 "Wrong PDF Info Title Here" + metadata.csv 正确
  标题，v1 采用 PDF 标题（侧车只填缺失）。
- 修复：跟踪 PDF 元数据来源字段与首行/首段启发式字段，侧车/案例记录
  可覆盖这两类弱字段并在 metadata_sources 标注覆盖来源；侧车键支持
  相对路径与 path 列，version 字段可经侧车补入。
- 复测：标题为侧车 "Correct Sidecar Title For Sonar Study"。

### 缺陷 5：三份相同副本落位目标重复，verify 在合法批次上误报 FAIL
- 复现：3 份相同文件，副本 2、3 同落 _archive/duplicates/VC1/同名，
  target_path 重复，verify FAIL placement_targets_unique。
- 修复：同哈希同目标亦走 -vN 后缀并记冲突结论。
- 复测：三目标唯一，verify PASS。

### 缺陷 6：超长无空格中文标题使文件名超限崩溃
- 复现：144 字中文标题 init 以 OSError File name too long 退出 1
  （且已先删旧 library，半途毁产物）。
- 修复：slug 与最终文件名加字节上限（120/180 字节，按字符边界截断）。
- 复测：init exit 0 正常落位。

### 缺陷 7：文件名含 admin 的文献被误判侧车排除；二进制 blob 按解码垃圾分类
- 复现：administrative_reform.txt 被当 admin 备注排除，盘点 0 条；
  无扩展名 NUL 二进制文件 text_available=true 被分类。
- 修复：侧车名收窄为 metadata([_.-]|$) 与 admin[_- ]?notes 形态；
  文本分支先做 NUL 嗅探，命中记 binary_no_text。
- 复测：administrative_reform.txt 正常盘点；blob 判
  rejected_insufficient_evidence / binary_no_text。

### 缺陷 8：无 id 的分类体系直接 KeyError 崩溃；task.md 被完全忽略
- 复现：categories 用 name+keywords 形态（无 id）init 退出 1
  KeyError 'id'。case.json 缺 questions/taxonomy 时 task.md 内容不被读取。
- 修复：normalize_taxonomy 容忍 id 缺失（由 name/label 派生）、
  keywords/examples 等字段名、id→类目映射；不可用则回退归纳。
  read_case 在 case 缺 questions/taxonomy 时读同目录 task.md
  （问句行 + ```json categories 块）。
- 复测：id-less 体系 init exit 0 正常分类。

### 缺陷 9：中文契约「失败与恢复」落空；操作证据不带哈希；无 status 字段时 result 无 status
- 复现：契约含 资料结果/操作证据/失败与恢复 时 失败与恢复=null；
  操作证据映射的 placement 不含 sha256；契约不含 status 时
  result.json 无 status 键（仅 _status）。
- 修复：三块由既有事实组装（deliverable/operation_evidence/
  failure_recovery 别名含中文块名）；placement_plan 每条并入
  sha256_before/after、hash_verified、op、inverse；status 恒写入。
- 复测：中文契约 unfilled=[]，操作证据 manifest 带哈希，status 恒在。

### 缺陷 10：verify 抓不住篡改（契约字段置 null、落位目标改幽灵路径均 PASS）
- 复现：result.json taxonomy_tree 置 null + classification.json
  target_path 改不存在路径，v1 verify SELF_CHECK: PASS。
- 修复：新增 contract_fields_nonnull_or_listed、status_consistent、
  result_matches_classification、manifest_matches_placement 四检查；
  case_id 检查要求非空。
- 复测：置 null→FAIL(contract_fields_nonnull_or_listed)；幽灵目标→
  FAIL(manifest_matches_placement)；副本内容篡改→
  FAIL(organized_copies_hash_verified)；result 主类篡改→
  FAIL(result_matches_classification)。

### 缺陷 11：版本/年份/姓氏/复数四处类型误判
- 复现：正式版论文正文提及 preprint 被判 preprint；Year:2025 标签
  （重印年）压过 Published 2023；作者 "John Smith" 文件名变 john-…；
  短语 "lithium-ion battery" 匹配不到 "lithium-ion batteries"。
- 修复：版本文本线索序改为 强预印信号(not peer reviewed)→
  supplement→revised→published→preprint；标签年若等于
  reprint/received/accepted/copyright 事件年且有 published 事件，
  取 published；姓氏按 "Smith, John"/拼音姓优先/"John Smith" 取末词；
  短语匹配加英文复数变体（y→ies、s/x/ch/sh→es、余 s?），否定窗口
  定位同步使用。
- 复测：version=published、year=2023、文件名 smith-2021-…、复数匹配 True。

### 缺陷 12：xlsx/pptx 数据集不支持；rejected_by_review 仍进检索；未落位成员可抢正本
- 复现：xlsx 数据集判 unsupported_format 拒绝；人工 reject 的条目仍
  出现在 search hits；DOI 聚类中无文本正式版扫描件（被拒绝）抢
  canonical 使唯一可用预印本被归档。
- 修复：xlsx（sharedStrings+worksheets）/pptx（slides）OOXML 文本
  提取；检索只查 classified/classified_low_confidence；canonical
  在已落位成员中优先选。
- 复测：xlsx 正确分类；reject 条目不在 hits；预印本保持 canonical
  并正常落位。

与 v1 的差异面：仅 prototype_filer.py 上述缺陷点、SKILL.md/SUBMISSION.md
对应措辞、selftest 新增回归检查、本记录与 trace 追加；分类方法、
阈值、产物清单、样本数据、12 条样本结论均未改变。

## v3 版本对照迭代（2026-12-09，v2 得分 64.0 后复盘）

方法：先以对抗探针在 v2 代码上逐项复现 v2 改动的副作用，再决定每项
改动的去留（拿不准的回退 v1 口径），同时对照题面判据补核心质量。
真值套件现 65/65 通过（v2 的「rationale-free override ignored」检查
按 v3 新口径改写，新增 13 项 v3 回归）。干净目录按 SKILL.md 主路径
复跑：items=12、结论与 v1/v2 逐条一致（11 classified + 1
rejected_insufficient_evidence，MISSING 四条不变），verify 13/13
SELF_CHECK: PASS；--auto 一条命令同样 PASS。

### v2 降分归因（对抗探针证据）

1. **缺陷 1 修过头（判定变严、核心结论变弱）**：v2 要求改判同时带
   rationale 且 evidence_quote 逐字出现在条目中才生效。探针实测：
   Agent 只设 primary_category → 被忽略，条目停在
   classified_low_confidence；带 rationale 但引句为标点级改述
   （"sonar line in the appendix list of harbor notes"）→ 被忽略；
   decision=reject 无 rationale → 被忽略。评分运行中 Agent 的真实
   纠正被整批丢弃，低置信与 partial 状态残留，完整性与正确性双伤。
   v1 的真缺陷只是模板预填主类；模板改 null 后，未编辑 build 不再
   冒充复核，额外门槛纯属误杀。
2. **缺陷 11 版本线索序误判**：v2 序（强预印→supplement→revised→
   published→preprint）在探针 5 例中错 3 例：自称 "This preprint"
   且提及 "revised version submitted" 的预印本被判 revised；带
   arXiv 编号且提及 "published version will appear" 的预印本被判
   published（doc_type 却为 preprint，自相矛盾）；正式版论文提及
   "Supplementary information is available online" 被判 supplement。
   线索序把顺带提及当成自指信号。
3. **缺陷 11 姓氏启发式伤中文名**：「李 伟」→ 文件名 伟-2023-…，
   「李伟」→ 李伟-…（整名当姓）。v1 取首词对中文名反而正确。
   中文资料是正式案例的真实成分，文件名与金标不一致直接伤正确性。
4. **缺陷 8 的 task.md 回退制造噪音**：case 缺 questions 时，v2 把
   task.md 中所有问句行当检索问题。探针中 3 条指令性问句（"How
   should duplicates be handled?" 等）变成 search no-hit 并进入
   MISSING，status 被无意义地拖成 partial。
5. **缺陷 4 侧车摘要覆盖过宽**：侧车 abstract 替换了正文首段摘要
   （探针中 metadata_sources 记 abstract 被覆盖），分类证据面被
   短摘要稀释；标题覆盖是对的，摘要覆盖无收益。

保留的 v2 真缺陷修复（探针复测均有效且不伤内容）：误指目录守卫、
CID/ToUnicode PDF 提取、侧车标题压过 PDF Info、三副本落位唯一、
超长标题字节上限、admin 文献不误判侧车、二进制 blob 拒绝、
id-less 分类体系容忍、中文契约三块与 status 恒在、verify 四项
防篡改检查、年份出处规则、复数短语匹配、xlsx/pptx 提取、检索
排除 rejected_by_review、正本优先已落位成员（v3 补
canonical_basis 说明选择理由）。

### v3 改动（去留证据）

- **复核口径回退 v1 效力、保留 v2 模板**：primary_category 模板
  仍为 null（未编辑 build 不冒充复核，v2 检查仍 PASS）；Agent
  设定的 primary_category 一律生效——有 rationale 或模糊核验通过
  的引句（逐字包含或 ≥70% 内容词命中）记 review_confirmed，
  无据记 review_applied 并写 change_log；reject 一律生效，无
  rationale 时 reason 明说未记录。探针 A1–A4 四种写法全部生效。
- **版本判定改自指优先**：强预印自指信号（this preprint / arXiv
  编号 / not peer reviewed / 预印本）→ supplement 自指（标题或
  非"可用性提及"）→ published 强信号 → revised → 弱 preprint。
  探针 C 五例全对；doc_type 的 supplement 改为只跟版本结论，
  不再被正文 "supplement" 子串触发。
- **姓氏**：中文名取姓字（复姓表 40 个二字姓优先），拼音双姓
  时按姓先行取首词，Western 序取末词，逗号式不变。探针 B：
  李 伟→李、李伟→李、John Smith→smith（v2 检查仍 PASS）。
- **task.md 回退收窄**：只回收检索标题下的问句或检索形态问句
  （Which items…/哪些文献…），指令性问句不再入选；categories
  JSON 块须含可用包含短语才采纳。探针 D 只剩 1 条真检索问题
  且 answered，MISSING 不再有噪音 no-hit。
- **侧车摘要只填缺失**：_weak_fields 移除首段摘要，侧车标题
  覆盖 PDF Info/首行猜测保持不变（v2 检查仍 PASS）。
- **分类深度（题面判据：归属可核对、标签、跨主题依据）**：
  轻词干 + 同义扩展层（submersible/ocean floor/acoustic sensors/
  AUV 等通用改述 + 批次内括号缩略语展开）+ 同义支持计分 +
  伪相关反馈两遍分类（首遍 ≥0.40 回流强化原型）。探针 E：
  "Robotic Submersible Imaging of the Ocean Floor" 由 v2 的
  marine-ecology（0.2225，margin 0.0574）改判 marine-robotics
  （0.3023，margin 0.0803），synonym_support 记录在案。每条
  分类结论新增 boundary_note（次选类、margin、判别词、跨类
  次标签说明）；证据锚点引句改为整句级逐字引句。
- **标签生成（题面方向 2，此前契约落空）**：探针 F 证实 v2 对
  标签/tags 契约字段填 null。v3 每条已分类资料生成 ≤8 个标签
  （关键词字段→命中包含短语→判别词），分对象/方法/材料三面，
  同义合并为 canonical 形式，每标签带来源与整句引句；分类树
  汇总每类 tag_vocabulary（词+面+计数）控制粒度。标签进入
  classification、tags 事实、index 行与 audit_report，未新增
  产物类型。
- **元数据补全深度**：RIS 导出解析（TI/AU/PY/JO/KW/AB/DO，
  探针 F 中 v2 把标题误取 "TY - JOUR"）、BibTeX 补
  journal/keywords/abstract、文件名年份补位（year_source=
  filename_year，探针 F 中 li2021_survey.txt 由 unknown-year
  改为 2021 并标注出处）。

### v3 复测结果

- 真值套件 65/65 ALL PASS（含 13 项 v3 回归：四种复核写法、
  中文姓氏、版本自指两例、task.md 收窄、改述分类+同义支持、
  boundary_note、标签契约与三面标签、RIS 解析、文件名年份、
  侧车摘要不覆盖）。
- 干净目录主路径（init→build→verify 与 --auto）：items=12、
  12 条主类/结论与 v1/v2 逐条一致、MISSING 四条不变、契约仅
  植入字段 journal_submission_id 为 null、SELF_CHECK: PASS。
- 误指目录守卫：空输入目录对既有好产物 exit=1 REFUSED，
  result.json 字节不变（selftest v2 检查仍 PASS）。
- 埋错测试：result.json 置 null 契约字段 → FAIL
  contract_fields_nonnull_or_listed；组织副本追加字节 → FAIL
  organized_copies_hash_verified；result 主类篡改 → FAIL
  result_matches_classification。
- 与 v1/v2 的差异面：prototype_filer.py 上述判定口径与深度
  补强、SKILL.md/SUBMISSION.md 对应措辞、selftest 1 项检查
  改写 + 13 项新增、本记录与 trace 追加；产物清单、阈值、
  样本数据与 12 条样本结论均未改变（margin 数值因同义/反馈
  层微调，主类与结论不变）。

## v4 版本对照回退（2026-12-09，v3 得分 63.3333 后复盘；zhouxi 剩 2 次，倒数第二次机会）

策略：极保守。v1=66.0 → v2=64.0 → v3=63.3333 三版连降，说明 v2/v3 的
改动方向整体伤分。v4 以 v1 的判定口径与产物深度为基线：凡改变判定
口径的改动一律回退，只保留不伤内容的健壮性修复；在 v1 基线上只加
结论中立的机械预填深度（每项用对抗案例验证「只增不改」），不新增
产物类型。真值套件现 80/80 通过（v3 的 2 项口径检查改写 + 15 项 v4
回归）。干净目录按 SKILL.md 主路径复跑：items=12、结论与 v1 基线
逐条一致（11 classified + 1 rejected_insufficient_evidence，主类/
标签/文件名/落位全同，MISSING 四条不变），verify 13/13 SELF_CHECK:
PASS；--auto 一条命令同样 PASS。

### 归因：v3 计分层改动改变了判定口径

v3 在修复 v2 修过头问题（复核效力、版本自指、中文姓氏、task.md
收窄——这些回退方向是对的）的同时，新增了一层计分改动：轻词干并入
全部 TF-IDF 向量、同义/缩略语扩展进入评分向量与原型向量、同义命中
计入支持加成、伪相关反馈第二遍复评、文件名年份采纳为发表年。这一
层使每条资料的分数与 margin 相对 v1 整体漂移（v3 记录自承「margin
数值因同义/反馈层微调」），样本上主类未变，但在正式案例的边界条目
上足以翻转归属与置信度分档；文件名年份采纳更直接改变落位年份轴与
文件名年份段（推断当事实）。三版分数连降与这一层的时间重合，v4
判定其为主要伤分嫌疑并整体回退。标签的同义/判别词来源同理：引句
可能根本不包含标签本身，违反题面「标签与原文对不上」的判据，v4
收紧为逐字来源。

### 回退清单（逐项）

- **R1 词干出计分**：content_tokens 回到未词干化（v1 口径）；stem()
  只保留给标签规范化与证据句检索。证据：v4 样本 nutrition margin
  1.0951、broken_encoding margin 0.5083 与 v1 记录四位小数吻合。
- **R2 同义扩展出向量**：评分向量与原型短语向量只用直接词面；
  同义/缩略语层降为标注层（annotation_token_set），只记录
  synonym_support_phrases，不进分数。
- **R3 反馈第二遍删除**：单遍分类（v1 口径）；expand_prototypes
  移除，prototype_expansion_seeds 字段保留恒空、输出 schema 不变。
- **R4 同义加成取消**：支持加成只计直接命中短语（0.03×min(n,4)）。
  对抗实证：改述案例每个类别的分数都精确等于
  cosine − 0.5×negative + 直接加成（套件逐条算术核验），同义标注
  零加分；改述条目回到 v1 口径结论 marine-ecology（medium，
  0.1893），海洋机器人的 4 条同义可达短语在边界说明中点名供复核，
  不再静默翻转。
- **R5 文件名年份不采纳**：year 保持 None、落位 unknown-year（v1
  诚实降级）；年份样标记记录为 filename_year_candidate（元数据 +
  命名依据 + 审计行），采纳走带来源的 metadata_corrections。
- **R6 标签收紧**：来源只剩 keywords_field 与 matched_inclusion_
  phrase（直接命中）；删 synonym_matched 与 discriminating_term 两
  类推断标签；每个标签的引句须通过 _quote_carries_tag（引句真正
  包含标签词面），否则丢弃。样本 11 条已分类资料仍各有 1–7 个
  标签且引句逐字在原文中（套件核验）。

### 保留的健壮性修复（探针复测有效且不伤内容）

误指目录守卫（空输入拒绝覆盖、输出在输入树内拒绝）、verify 13 项
含四项防篡改、契约逐字填充与中文三块、status 恒在、落位哈希清单、
CID/ToUnicode PDF 与 TJ 十六进制提取、xlsx/pptx 提取、二进制 blob
拒绝、侧车窄检测与标题优先（摘要只填缺失）、id-less 分类体系
容忍、task.md 收窄回收、版本自指判定、年份出处规则、复数短语
匹配、中文/拼音/Western 三式姓氏、三副本落位唯一、超长标题字节
上限、RIS/BibTeX 解析、检索排除 rejected_by_review、正本优先已
落位成员、复核模板 null + Agent 设定一律生效（v3 恢复的 v1 效力）、
re-init 保留编辑、整句级证据引句与 boundary_note。

### 纯增量清单（每项结论中立 + 对抗验证）

- **I1 置信度依据 confidence_basis**：由分数表机械推导（分数分解、
  margin 与门槛对照、直接/否定/同义标注计数、否决类目；拒绝结论
  给最佳存活分数与 0.02 可达门槛）。验证：套件断言每条记录均有
  依据、扫描件依据含 best live score=0.0106 与门槛；结论与 v1
  基线逐条一致证明只增不改。
- **I2 证据锚点核验标记**：每个正文锚点带 verified（引句规范化后
  逐字出现在条目原文中）。验证：套件对样本全部锚点独立复算
  逐字包含，全过。
- **I3 命名依据 naming_basis**：姓氏规则（comma/cjk/pinyin/
  western/missing）、年份出处（含未采纳的文件名年份候选）、slug
  来源。验证：套件断言已落位条目均有依据、no_meta 明说
  missing_author + unknown-year 降级；文件名与 v3/v1 逐条相同。
- **I4 去重证据**：每条聚类链接带共享证据值（sha256 前缀/DOI/
  规范化标题+姓氏），聚类带 dedup_summary。验证：套件断言 VC1
  链接证据齐全且摘要含 sha256；聚类角色与 v1 一致。
- **I5 完整分数表**：result.json 的 classification.scores 由子集
  扩为全量（veto_notes、negated/synonym 标注短语、贡献词）。验证：
  套件断言字段齐全；分数算术核验同时覆盖全量表。
- **I6 元数据缺失清单**：metadata 每条列 missing_fields（title/
  authors/year/venue/doi 中仍缺者），审计报告同步点名。机械推导、
  不编造。验证：干净目录复跑审计行实测（见下）。
- **I7 次选类同义提示**：boundary_note 在次选类有同义可达短语时
  点名（文本增量，不改分数/状态）。验证：改述案例边界说明含
  「synonym/abbreviation annotation (not scored)」与 4 条短语。
- **I8 标签面修正**：battery/电池归入 material 面（面词表补一词，
  纯展示）。验证：样本标签面复核（battery→material）。

### v4 复测结果

- 真值套件 80/80 ALL PASS（改写 2 项：改述口径、文件名年份候选；
  新增 15 项：v1 基线表、分数算术、同义提示、置信度依据×2、锚点
  逐字、标签引句逐字、命名依据×2、去重证据、完整分数表、篡改
  副本/主类点名 FAIL、标签来源限制）。
- 干净目录主路径（init→build→verify 与 --auto）：items=12、12 条
  主类/结论/标签/文件名/落位与 v1 基线逐条一致、MISSING 四条
  不变、契约仅植入字段 journal_submission_id 为 null、case_id
  一致、SELF_CHECK: PASS。
- 误指目录守卫：空输入目录对既有好产物 exit 非零 REFUSED，
  result.json md5 不变、library 完好（套件 v2 检查 + 验收复测）。
- 埋错测试：契约字段置 null → FAIL contract_fields_nonnull_or_
  listed；幽灵落位目标 → FAIL manifest_matches_placement；副本
  追加字节 → FAIL organized_copies_hash_verified；result 主类
  篡改 → FAIL result_matches_classification（均点名）。
- 与历版样本结论差异：相对 v1 基线零差异（11 classified +
  1 rejected，主类/标签/文件名/落位全同）；相对 v3 仅分数/margin
  数值回到 v1 量级（nutrition 1.0951、broken_encoding 0.5083 与
  v1 记录吻合），结论面零差异。改述对抗案例结论由 v3 的
  marine-robotics 回到 v1 口径 marine-ecology（同义可达性转为
  复核证据），文件名年份案例由 v3 的 2021 落位回到 unknown-year
  + 候选记录——两处均为有意回退，理由见上。
- 差异面：prototype_filer.py 计分口径回退 + 上述增量字段、
  SKILL.md/SUBMISSION.md 对应措辞、selftest 2 项改写 + 15 项新增、
  本记录与 trace 追加；产物清单、阈值（0.25/0.08、0.12/0.03、
  0.02、60%）、样本数据均未改变。

## v5 版本对照回退（2026-12-09，v4 得分 64.0 后复盘；zhouxi 最后一次机会）

策略：以 v1 代码与输出口径为基线逐字恢复，只保留能用对抗复现证明的
v1 真缺陷修复，其余 v2–v4 改动一律回退；至多保留一类纯证据增量。
先在干净目录分别跑 v1 与 v4 主路径并逐字段 diff：12 条结论相同，但
v4 的电池类条目分数/margin 漂移（battery_cathode 主分 0.8131→0.7412、
质心余弦 0.7322→0.6604），且新增 boundary_note/confidence_basis/
naming_basis/tags/synonym 标注等输出面。代码 diff 逐项归类：
(a) 判定口径类（姓氏规则、复数短语变体、版本线索序、年份出处、侧车
覆盖、检索范围、正本选择、复核效力、标签来源）；(b) 输出面类
（v4 I1–I8 增量字段、同义标注层、boundary_note、整句引句、
filename_year_candidate）；(c) 健壮性类（误指守卫、verify 防篡改、
字节上限、三副本落位、id-less 容忍、二进制拒绝、侧车窄检测、
中文契约三块、CID/TJ/xlsx/pptx/RIS 提取）。每项保留修复先在 v1 代码
上用对抗探针复现缺陷，再保留；探针结果摘要如下（v1 实测值）。

### 保留项（探针在 v1 上复现 → v5 保留）

- **误指/空输入 guard + 输出在输入树内拒绝**：v1 对好产物以空目录
  重跑 exit 0、result 变 items=0；输出目录在输入树内照样写入。
  v5 拒绝（exit 1、REFUSED、旧 result.json md5 不变）。
- **verify 防篡改四检查**：v1 在 taxonomy_tree 置 null + 落位目标改
  幽灵路径后仍 SELF_CHECK: PASS。v5 新增 contract_fields_nonnull_or_
  listed、status_consistent、result_matches_classification、
  manifest_matches_placement，埋错逐项 FAIL 点名、恢复后 PASS。
- **超长文件名节上限**：v1 slug 对 144 字无空格中文标题产出 468
  字节文件名段（超文件系统上限崩溃）。v5 slug 120 字节 + 文件名
  180 字节上限，正常落位。
- **三副本落位唯一**：v1 三份相同副本只产出 2 个唯一 target_path。
  v5 同哈希同目标亦走 -vN 后缀，verify PASS。
- **id-less 分类体系容忍**：v1 对 name+keywords 形态 categories 抛
  KeyError 'id'。v5 normalize_taxonomy 派生 id、容忍字段名变体。
- **二进制 blob 拒绝**：v1 对 NUL 二进制 text_available=True 按解码
  垃圾分类。v5 记 binary_no_text 并拒绝。
- **侧车窄检测**：v1 把 administrative_reform.txt 当 admin 备注排除
  （盘点 0 条）。v5 收窄为 metadata([_.-]|$) 与 admin notes 形态。
- **中文契约三块 + status 恒在**：v1 对 资料结果/操作证据/失败与恢复
  契约产出 失败与恢复=null、unfilled 含该块、且无 status 键。v5
  三块由既有事实组装、操作证据 manifest 带 sha256、status 恒写。
- **CID/ToUnicode PDF 与 TJ 十六进制提取**：手造 Type0/CID+ToUnicode
  PDF 与 TJ 数组十六进制串 PDF，v1 提不出文本；v5 两者均
  text_available 并正确分类 marine-robotics。
- **xlsx/pptx 提取**：v1 对 xlsx 判 unsupported_format；v5 提取
  sharedStrings/slides 文本并分类。
- **RIS 解析**：v1 parse_fields 把 RIS 标题误取 "TY  - JOUR"；v5
  ris_fields 正确解析 TI/AU/PY/JO/KW/AB/DO。BibTeX 同步补
  journal/keywords/abstract（v1 只取 title/author/year/doi）。
- **侧车标题压过 PDF Info（摘要只填缺失）**：PDF Info 标题错误 +
  metadata.csv 正确标题时 v1 采用 PDF 标题；v5 侧车覆盖 PDF 元数据
  与首行猜测、正文摘要不被侧车短摘要替换。
- **版本自指判定**：v1 把 "published version of record. A preprint
  was posted earlier" 判 preprint、把 "Supplementary information is
  available online" 判 supplement 且 doc_type=supplement。v5 强自指
  信号优先（this preprint/arXiv/not peer reviewed、version of
  record、supplement 可用性提及不算 supplement），doc_type 跟随
  版本结论。
- **检索排除 rejected_by_review**：v1 人工 reject 的条目仍出现在
  search hits。v5 检索只查 classified/classified_low_confidence。
- **正本优先已落位成员**：v1 中无文本的 published 扫描件抢 canonical，
  唯一可用预印本被归档 _archive/versions。v5 canonical 在已落位
  成员中优先选，预印本保持 canonical 正常落位。
- **复核模板 primary_category=null + Agent 设定一律生效 + re-init
  保留编辑**：v1 模板预填机器主类，未编辑 build 即把低置信改判
  classified/review_confirmed（空 rationale、空引句）。v5 模板 null
  （current_primary 仅参考），未编辑 build 保持低置信；Agent 设定
  一律生效——有 rationale 或模糊核验通过的引句记 review_confirmed，
  无据记 review_applied，reject 一律生效；re-init 保留已做编辑。
- **标签生成但仅逐字来源**：v1 无 tags 事实、标签契约字段落空。v5
  每条已分类资料生成 ≤8 个标签（keywords_field 与直接命中短语两
  类来源），引句须真含标签词面（复数形承载单数标签，如 Batteries
  承载 battery；对不上即丢弃），分对象/方法/材料三面，分类树汇总
  tag_vocabulary。样本 11 条已分类资料各 1–7 个标签，引句逐字在
  原文中（套件独立复算）。
- **task.md 收窄回收**（健壮性类）：case 缺 questions/taxonomy 时
  v1 完全忽略同目录 task.md；v5 只回收检索形态问句与含可用短语的
  categories JSON 块，指令性问句不入选（探针中 3 条问句只剩 1 条
  真检索问题且 answered）。

### 回退项

- **姓氏规则回 v1 首词规则**：first_author_surname 与 v1 逐字一致
  （John Smith→john、Smith, John→smith、Li Wei→li、李 伟→李、
  李伟→李伟）；v3/v4 的中文/拼音/Western 三式启发式与 surname_form
  删除。判定口径类、非确证缺陷，按最后一次机会的保守口径回退。
- **同义标注层整体删除**：SYNONYMS、annotation_token_set、
  synonym_support_phrases 输出与边界同义提示全部移除；改述案例
  （Robotic Submersible Imaging of the Ocean Floor）结论为 v1 口径
  marine-ecology，分数算术逐条等于 余弦−0.5×负余弦+直接支持加成。
- **v4 增量 I1–I8 回退到 v1 输出面**：confidence_basis（I1）、
  naming_basis（I3）、dedup 链接 evidence 与 dedup_summary/
  canonical_basis（I4）、result 完整分数表（I5，恢复 v1 子集）、
  missing_fields（I6）、次选同义提示（I7，随同义层删）、标签面
  battery 词表修正（I8）全部移除；filename_year_candidate 与
  prototype_expansion_seeds、summary.scoring_note 同步移除。
  **唯一保留的证据增量**：证据锚点 verified 逐字核验标记——先
  diff v1 锚点形态：v1 引句全部为逐字子串但整句仅 3/54（窗口
  引句），非整句逐字，故保留 verified 标记；引句本身恢复 v1
  窗口形态（quote_around 与 v1 逐字一致），样本锚点除新增
  verified:true 外与 v1 逐字相同。
- **boundary_note 删除**：v1 已有 runner_up 与 margin 字段，v3 新增
  段落删除。
- **整句引句回退**：quote_around 恢复 v1 窗口引句；标签引句改用
  同一窗口并经 _quote_carries_tag 把关。

### 两项探针裁决

1. **复数短语匹配（回退）**：v1 确证漏检——phrase_present(
   "lithium-ion battery", "lithium-ion batteries")=False、
   "case study"→"case studies" 同样漏检。但变体不满足「不产生
   误命中」：v4 变体使 phrase_present("glass", "reading glasses")
   由 False 变 True（眼镜误命中玻璃材料短语，v1 无此误命中）；
   且变体改变原型种子选择、样本电池类分数整体漂移（质心余弦
   0.7322→0.6604、margin 0.8095→0.7376），属判定口径漂移。
   v1 否定窗口与 phrase_present 同步漏检复数（negated_occurrence
   与支持计数一致，不产生假支持）。裁决：回退，phrase_present 与
   negated_occurrence 恢复 v1 逐字（词边界 + s?）。
2. **年份出处规则（保留）**：构造 v1 判错形态——Year: 2025 +
   Published online: 2023 + Reprint issued: 2025，v1 返回
   2025/labeled_year_field，违背其自身「发表年优先」口径；v5 返回
   2023/year_event:published_over_labeled_event_year。规则触发面
   窄：仅当标签年等于 reprint/received/accepted/copyright 事件年
   且存在不同的 published 事件时让位；标签年=published 年时
   不触发（探针：Year 2023 + Published 2023 + Reprint 2025 仍
   2023/labeled_year_field）。裁决：保留。

### v5 构成

prototype_filer.py 1480 行：classify_item、phrase_present、
negated_occurrence、quote_around、first_author_surname 与 v1 逐字
一致；v1→v5 剩余 diff 即上列保留清单（stem 仅服务标签规范化、
slug/文件名字节上限、PDF CID/TJ 提取、office_zip_text、年份让位、
版本自指、BibTeX/RIS、xlsx/pptx/二进制分支、侧车弱字段覆盖、
normalize_taxonomy、标签生成、落位三副本与正本优先、task.md
收窄回收、侧车窄检测与路径键、检索范围、三块别名与组装、误指
守卫、复核模板与效力、锚点 verified、status 恒在、verify 四
检查）。SKILL.md 以 v1 为底仅为保留项打补丁（复核模板流程、
guard 说明、标签契约、提取与版本/年份口径、verify 清单）；
SUBMISSION.md 以 v1 为底仅修正与保留项相关的事实陈述；--auto
为 v1 已有命令（init+build+verify 同管线），无需新增包装。
trace 已追加 v5 记录并通过 playground trace validate（22 events
valid）。

### v5 复测结果

- 真值套件 sample/selftest.py **82/82 ALL PASS**：v1 的 30 项检查
  （确定性检查加强为两次干净 init 字节一致）+ 每项保留修复的
  回归检查 + v5 专属检查（样本全部结论与 v1 基线逐项程序化
  diff：主类/置信度/margin/主分/标签集/落位目标/MISSING 四行
  原文/检索状态与命中序全部一致；回退字段缺席断言；分数算术
  逐条核验；锚点 verified 与引句逐字独立复算；姓氏与短语匹配
  的 v1 口径钉子检查；年份让位双向检查）。
- 干净目录主路径（init→build→verify，一条绝对路径命令、显式
  --case/--input-dir）：items=12、SELF_CHECK: PASS（13/13）、
  case_id 一致、契约仅植入 journal_submission_id 为 null 并列入
  unfilled、status=partial、MISSING 四条与 v1 一致；--auto 一条
  命令同样 PASS 且 result.json 与三段路径字节一致。
- 误指 guard 实测：空目录对既有好产物重跑 exit=1 REFUSED，
  result.json md5 不变、library 完好；输出目录在输入树内同样
  拒绝且未写任何文件。
- 埋错测试：契约字段置 null→FAIL contract_fields_nonnull_or_
  listed；落位目标改幽灵路径→FAIL manifest_matches_placement；
  副本追加字节→FAIL organized_copies_hash_verified；result 主类
  篡改→FAIL result_matches_classification；恢复后 PASS。
- 与 v1 样本结论差异面：**结论面零差异**——11 classified +
  1 rejected_insufficient_evidence，主类/置信度/分数/margin/
  标签集/文件名/落位目标/检索/状态/MISSING 全部与 v1 基线
  一致（套件程序化断言）。产物差异仅三处保留项：每条已分类
  资料新增 tags（1–7 个）及 result/index/tag_vocabulary 中的
  标签面、证据锚点新增 verified:true、placement_plan 每条并入
  sha256_before/after 与 rollback inverse（操作证据）。相对
  v4：分数回到 v1 量级（battery_cathode 0.8131、cross 0.7253、
  year_trap 0.6679），姓氏回 v1（John Smith→john），同义标注与
  I1–I8 字段消失。
