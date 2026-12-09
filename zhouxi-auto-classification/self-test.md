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
