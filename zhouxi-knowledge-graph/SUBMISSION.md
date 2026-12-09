# 文献知识图谱构建 — 证据锚定三元组版（zhouxi）

## 好任务

科研阅读的痛点不是"读不完"，而是"读完的结论回不去"：跨篇比较时，哪个数值属于哪篇、什么条件、是作者自述还是转述他人、两个同名术语是不是同一个对象，靠人工摘录极易串话。本题要求把一批论文转成带证据的节点与边并支持真实查询：抽得准、连得对、对得齐、查得到且回得去。本作品聚焦"证据锚定三元组 + 本体轻规范化 + 路径解释查询"一条主线，把每条结论都钉回原文段落的字符跨度。

## 好作品

一个标准库脚本 `scripts/kg_evidence_path.py` + Agent 只填一个扁平文件：

1. `--auto` 索引语料（每篇独立 source_id、段落 ID、章节、原文进 corpus_index.json），并先写契约字段齐全的临时产物集，失败不留空输出。
2. Agent 填 `/app/work/fill.json`（entity_rows / alias_rows / triple_rows / decision_rows / query_rows 扁平五行表），引文逐字抄原文。
3. `--run` 一条命令完成 build+verify：证据跨度绑定（引文定位不到即降级、编码损坏单独结论）、别名并查集合并（只认证据可绑定的显式定义，子串包含自动 keep_separate）、谓词类型约束、否定翻转（否定证据把正向谓词结论为 no_effect_on）、矛盾边结论（同指标同条件异值=contradiction_confirmed，条件不同=condition_difference 不融合）、年份出处（转述标 cited_prior_work 并保留年份）、路径解释查询（逐跳证据，不连通如实说明）。
4. 产物：result.json（case_id + output_contract 全字段，未知字段打印 MISSING 降 partial）、graph.json、triples.csv、entities.csv、graph.graphml、path_explanations.md、graph_summary.md、validation.json/.md。

适用条件：材料以段落化文本提供（JATS 段落 ID、章节、图表定位均可）；两篇及以上跨篇对齐场景收益最大；单篇亦可（跨篇查询如实报无）。限制：脚本校验的是证据存在性、类型与机械一致性，实体语义真伪与关系方向仍需执行者对照原文复核；否定词表为声明式规则，复杂双重否定靠人工在 fill 阶段甄别。

GitHub 公开链接（+5）：https://github.com/saurbhasinghk/bohrium-december-skills/tree/main/zhouxi-knowledge-graph

## 好效果

与基础 Agent（无 Skill）相比，增益在机械可核验处：基础 Agent 凭语义记忆写图谱时，别名合并无依据、否定句易被读成正向、跨篇数值易被平均、引文无法定位。本作品把这些变成脚本强制结论：自测样本（虚构两篇锂电正极论文）真实运行结果——15 实体、13 条接受三元组、否定三元组被翻转为 no_effect_on、NMC/NMC811 子串陷阱自动分离、91.2 vs 85.4 同条件矛盾确认且不平均、2021 年转述保留出处、4 个查询真实执行、VERIFY: PASS。缺陷样本 5 类植入问题（编码损坏证据、类型违规、悬空端点、未知谓词、无依据别名）全部逐条给出结论、status=partial，无一静默通过。详见 self-test.md 的真实命令与输出。
