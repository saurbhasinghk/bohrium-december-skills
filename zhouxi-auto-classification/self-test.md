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
