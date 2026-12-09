# Self-test — literature-watch-ledger (zhouxi build, #3 最新文献发现与追踪）

## 与二号线作品（lit-tracking）的三处不同

二号线包 `lit-tracking/` 的做法是：单文件 `track_update.py` 内完成水位快照差分 + DOI/arXiv/标题 Jaccard≥0.9 去重与版本链 + 关键词块相关性预筛（high/medium/low/noise）+ immediate/digest/suppressed 分级提醒 + watch spec。本包是独立实现，三处明显不同：

1. **核心方法/切入角度不同**：二号线以「快照差分 + 分诊类别 + 关键词块分级」为核心，增量判定是集合差。本包以「事件账本 + 三时钟」为主线：每条记录按发表/入库/快照水位三时钟判定恰好一个结论事件（first_seen_new / backfill_arrival（带发表→入库滞后天数）/ version_promotion / version_revision / retraction_event / already_ledgered / duplicate_arrival / outside_window）；评分不用关键词块分级，而用三轴——概念极性相关性（词边界 + 前后置否定 + 证据片段）、TF-IDF 新颖度（与基线质心距离）、引文邻近度（书目耦合/共同作者/同期刊）；提醒不用固定分级，而用令牌桶预算（每窗口令牌数封顶即时提醒、撤稿绕过且绕过留痕）。年份带出处（published_date 优先于 year 字段）是本包的判定规则，二号线无此机制。
2. **代码结构不同**：二号线是单文件引擎 + `--baseline/--update/--spec` 参数式调用。本包拆为三个模块、不同入口与内部接口：`ledger.py`（指纹：标题词二元组/CJK 二元组 shingle + 作者块 + 撤稿标题包含匹配；三时钟；概念极性）、`novelty.py`（TF-IDF 新颖度、耦合邻近度、令牌桶分配）、`watch_ledger.py`（输入发现、基线/窗口划分、事件判定阶梯、契约填充、CLI `--auto/build/run/verify`）。Agent 复核面也不同：二号线无扁平复核文件，本包只填一个扁平文件 `review_flat.json`（id → "immediate"/"digest"/"suppress"；订阅纠正写入同一文件的保留键 `__watch__`，脚本起草的 `watch.json` 为只读草稿、Agent 不编辑）。
3. **示例数据不同**：二号线样本是生物医学 RAG 问答（基线 4 条 B1–B4、窗口 8 条 U1–U8）。本包样本换领域为固态电池硫化物电解质界面追踪（基线 5 条 S1–S5、窗口 12 条 W01–W12），植入陷阱按本方法设计：预印本→正式版晋升、DOI 解析器/大小写变体重复、「without a solid-state electrolyte」+「was not assessed」否定对照研究、基线转载、online-first 2025 年发表/2026 年期年 + 滞后 383 天的回填、撤稿通知（标题包含匹配目标）、「Consolidated」子串陷阱、UTF-8 mojibake 编码损坏 + 缺 year 字段、中文记录、窗外记录、缺摘要记录。契约字段为中文（检索结果/证据记录/状态说明/提醒计划/遗漏说明）+ 一个故意不可填的 mystery_field_xyz。

## 真实运行（2026-12-09，本机执行，输出为实测）

### 干净目录平台布局复跑

技能复制到独立 `weekly-skill` 目录、cwd=/、绝对路径 `--auto`：

```
run ca89fa9d01117cb0: baseline=5 window=12 events={'version_promotion': 1, 'first_seen_new': 6, 'duplicate_arrival': 1, 'already_ledgered': 1, 'backfill_arrival': 1, 'retraction_event': 1, 'outside_window': 1} alerts={'immediate': 4, 'suppress': 5, 'digest': 3} watermark_advance=True
MISSING: review_queue=['W04', 'W09', 'W12'] unfilled_contract_fields=['mystery_field_xyz']
SELF_CHECK: PASS status=partial
VERIFY: PASS
```

计数守恒：12 窗口记录 = 6 first_seen_new + 1 version_promotion + 1 backfill_arrival + 1 retraction_event + 1 already_ledgered + 1 duplicate_arrival + 1 outside_window。提醒：immediate 4（令牌桶花 3/3 + 撤稿 W07 绕过留痕）、digest 3、suppress 5。水位推进（crossref/openalex 均成功）。

逐条结论（id / 事件 / 提醒 / 优先级 / 相关性 / 新颖度 / 邻近度）：

- W01 version_promotion / immediate / 0.807 / 1.0 / 0.457 / 0.85（S1 预印本正式版，DOI+arXiv 双键命中，链 [S1 preprint → W01 published]，不重复计数）
- W02 first_seen_new / immediate / 0.833 / 1.0 / 0.709 / 0.6（新颖度排序第 1；与种子共享参考文献+同期刊 Joule）
- W03 duplicate_arrival / suppress（DOI 解析器前缀+大小写变体、标题标点变体，被 W02 吸收）
- W04 first_seen_new / suppress / 相关性 0.1（「without a solid-state sulfide electrolyte」前置否定 +「was not assessed」后置否定，必需概念被否定封顶，进复核队列）
- W05 already_ledgered / suppress（基线 S2 转载，DOI 精确命中）
- W06 backfill_arrival / digest / 0.649（2025-11-18 online-first 发表、2026-12-06 入库，滞后 383 天；year=2025 出处 published_date，覆盖记录自带 year=2026）
- W07 retraction_event / immediate（标题包含匹配撤稿目标 S3；绕过令牌桶，bucket_log 记录 bypassed_retractions=['W07']）
- W08 first_seen_new / suppress / 相关性 0.0（「Consolidated」子串陷阱：solid 不命中 consolidated）
- W09 first_seen_new / digest / 0.749（摘要 UTF-8 mojibake → encoding_damaged_fields=["abstract"]；无 year 字段、年份由 published_date 给出并注明出处）
- W10 first_seen_new / immediate / 0.8（中文记录：固态/硫化物电解质/界面三概念中文命中，相关性 1.0）
- W11 outside_window / suppress（入库 2026-11-20 在窗口外，审计列出）
- W12 first_seen_new / digest / 0.738（缺摘要：标题相关性结论、暂定标记进复核队列，不留待定桶）

新颖度排序（new_items，仅提醒合格者）：W02 0.8328 > W10 0.8 > W09 0.7488 > W12 0.7379 > W06 0.6495。令牌桶：bucket_tokens=3、spent=3、remaining=0。契约：检索结果/证据记录/状态说明/提醒计划/遗漏说明全部填充；mystery_field_xyz 诚实 null → status=partial 且 MISSING 点名。

### 植入真值自测套件

命令：`python3 sample/selftest.py` → **43/43 checks PASS**。覆盖：

- **否定/极性**：前置否定「without a solid-state…」、后置否定「was not assessed」、中文「未使用固态…」单测全过；样本 W04 因必需概念被否定相关性封顶 0.1 并被抑制。
- **子串陷阱**：「solid」不命中「Consolidated」、命中「solid-state」单测全过；W08 相关性 0.0 被抑制。
- **重复/版本**：W03（https://doi.org/ 前缀 + 大写 DOI + 标题标点变体）判 duplicate_arrival 吸收；W01 预印本→正式版判 version_promotion 且匹配 S1；W07 撤稿以标题包含关系匹配 S3 并即时提醒。
- **编码损坏**：W09 摘要含 UTF-8 mojibake（Ã© 等，以合法 UTF-8 字符表达、不用非法字节）→ encoding_damaged_fields=["abstract"] 并进复核队列；单测锁定 mojibake 检测与干净文本不误报。
- **年份出处**：W06 记录 year=2026 但 published_date=2025-11-18 → 年份判 2025、出处 published_date（online-first 优先）；缺年份单测判 missing 不推断。
- **回填/窗外**：W06 滞后 383 天判 backfill_arrival 补回；W11 入库在窗外判 outside_window。
- **中文路径**：中文契约字段别名填充（检索结果/提醒计划等非空）、W10 中文概念命中相关性 ≥0.5、神秘字段 null 降 partial。
- **一扁平文件**：review_flat.json 为扁平 id→字符串映射；`__watch__` 覆盖 bucket_tokens 3→1 生效、未知字段 bogus_field 审计为 ignored 并打印 WATCH_OVERRIDE；翻转 W12 后 build 审计轨迹保留被替换决策。
- **健壮性**：来源失败（openalex 失败）→ 水位保持、sources_failed 点名；verify 抓篡改计数（reconciles 改 False → FAIL）；干净目录平台布局复跑 PASS；同输入 run_id 稳定（ca89fa9d01117cb0）、提醒键 12 个全唯一。

## 样本未覆盖

实时检索执行（引擎消费记录 JSON；订阅规格给出概念/窗口/来源供操作者执行实时查询）、前向引文追踪的图遍历（本包以书目耦合邻近度近似种子邻近关系，案例提供 references 时生效）、跨窗口多轮状态持久化（每轮以所给基线快照为准，watch_spec 携带下一轮所需的全部状态）。
