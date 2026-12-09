# 最新文献发现与追踪（zhouxi 版）— 事件账本 + 三时钟

## 好任务

科研人员要持续跟踪一个领域的新论文、版本更新与方向变化，但一次性的主题检索覆盖不了增量变化。「新」本身不干净：数据库入库有滞后，同一篇论文先预印本、再正式版、再勘误；同一批结果里混着刚被索引到的旧文献、转载的重复条目与被撤稿的记录。把这些都当新发现推送，订阅很快失去价值：重复让人懒得看，延迟提醒错过时机，误报消耗信任。本题要交付的是一条能被按时执行、可回放复核的追踪链路，而不是一次检索结果。判断做对与否看三件事：每个时间窗口是否真的找出了相对上一次快照新增的文献、重复与误报是否被压住、每一次增量判定是否能拿出可回放的依据。

## 好作品

本 Skill 把追踪建模为**追加式事件账本**而非快照集合差：

- **三时钟判定**：每条记录同时记录发表时钟、入库时钟与快照水位时钟。窗口归属按入库时钟 `(window_start, window_end]` 以时区归一后的时刻判定；发表→入库的滞后天数逐条算出。发表在水位之前、入库在窗口之内的记录判为 `backfill_arrival`（数据库回填），带滞后天数补回，绝不丢弃。
- **指纹去重与版本链**：规范 DOI → arXiv 编号（版本号作元数据）→ 标题词二元组/CJK 二元组 Jaccard ≥ 0.8（作者块 + 年份差 ≤1 内）；撤稿通知另以标题包含关系匹配被撤目标。预印本→正式版判 `version_promotion`，勘误/新 arXiv 版本判 `version_revision`，同链不重复计数。年份永远带出处（`published_date` 优先于 `year` 字段，处理 online-first 与期年不一致），缺失年份不推断。
- **每条记录一个结论事件**：`first_seen_new / backfill_arrival / version_promotion / version_revision / retraction_event / already_ledgered / duplicate_arrival / outside_window` 八类，无待定桶；缺入库日期的记录以 `date_missing` 标记结论为暂定新增并进复核队列，绝不编造日期。
- **三轴评分**：相关性（概念极性：词边界匹配使 `solid` 不命中 `consolidated`；前后置否定使「without a solid-state electrolyte」「was not assessed」判为否定，必需概念被否定则相关性封顶 0.1；每概念附证据片段）、新颖度（与基线语料 TF-IDF 质心的距离，度量「这条记录把图景推动多少」）、引文邻近度（书目耦合 + 共同作者 + 同期刊对种子集的距离）。优先级 = 0.5·相关性 + 0.3·新颖度 + 0.2·邻近度，三轴逐条可见。
- **令牌桶提醒预算**：每窗口 `bucket_tokens` 个即时提醒令牌（默认 5），按优先级花令牌，其余进摘要（低于 `digest_floor` 进摘要附录）；撤稿绕过令牌桶且绕过被记入 `bucket_log`；重复/已入账/窗外/噪声永不耗令牌。每个提醒带幂等键 `sha256(id|event_type|window_end)[:16]`，重跑不重复推送。
- **水位纪律**：仅当全部声明来源成功才推进水位；来源失败则水位保持、缺口在遗漏说明中点名、下一轮重覆盖该区间。空窗口且来源全成功是覆盖而非失败。

调用方式（技能装在 `/skills/weekly-skill`，主路径零占位符）：

```bash
python3 /skills/weekly-skill/watch_ledger.py --auto --input-dir /input --work-dir /app/work --out-dir /app/output
```

`--auto` 一条命令扫描 `/input`（case.json + task.md + 基线/窗口记录，支持 JSON/JSONL/CSV/TSV 与中英文表头）、起草只读 `watch.json`、完成全部账本判定并写出完整产物集（`result.json` 含 case_id 与全部 output_contract 字段、`ledger_events.json`、`alert_plan.json`、`watch_spec.json`、`tracking_digest.md`），打印 `MISSING:` 清单与 `SELF_CHECK:`。Agent 只编辑一个扁平文件 `/app/work/review_flat.json`（id → immediate/digest/suppress；订阅纠正写入保留键 `__watch__`），再运行 `build` 与 `verify`。脚本真做核心动作（去重、三时钟判定、三轴评分、令牌桶分配、水位决策、契约填充），Agent 只做队列复核。失败时仍写出 partial 产物集并点名限制；不可填契约字段诚实 null 并注明原因。

适用条件：案例提供基线快照与窗口记录（或可按入库日期划分的记录集）、追踪问题与窗口界限。无实时检索时对所给记录跑账本、订阅规格标明实时执行为下一步，绝不编造「本应返回」的记录。

## 好效果

与基础 Agent（一次性主题检索改名叫追踪、无状态、无去重键、无提醒预算）相比，本作品在相同主题/窗口/来源下：增量判定逐条可回放（事件类型 + 匹配键 + 三时钟 + 证据片段）；重复与已入账记录被结构性抑制且不耗提醒预算；回填记录带滞后天数补回而非漏检；提醒量由令牌桶封顶、撤稿即时但绕过留痕；重跑幂等（同输入同事件、同提醒键、同 run_id）。植入真值自测（固态电池硫化物电解质追踪，基线 5 条、窗口 12 条，含版本晋升、DOI 变体重复、否定对照研究、online-first 年份出处回填、撤稿、子串陷阱、UTF-8 mojibake 编码损坏、中文记录、窗外记录、缺摘要）**43/43 检查全过**，详见 `self-test.md`。本包与二号线作品（快照差分 + 关键词块预筛 + immediate/digest 分级）在核心方法、代码结构与示例数据三处均明显不同，逐条对照见 `self-test.md`。
