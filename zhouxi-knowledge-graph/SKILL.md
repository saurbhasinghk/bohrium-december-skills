---
name: evidence-triple-knowledge-graph
description: Build a literature knowledge graph as evidence-anchored triples — every quote is bound to a character span inside its source paragraph, entity aliases merge only over evidence-verified definitions (substring containment never merges), negated evidence flips positive claims to concluded no-effect records, ontology-lite predicate constraints reject ill-typed triples, same-metric/same-conditions value clashes conclude as confirmed contradictions while different conditions stay unfused, attributed claims keep their year provenance, and path-explanation queries answer with per-hop evidence. Use when papers must become a queryable graph where every node, edge and rejection carries a traceable verdict.
---

# 文献知识图谱构建（证据锚定三元组版）

## 主路径（先跑这三步，其余都是展开）

技能安装在 `/skills/weekly-skill`。全程只用一个脚本、只填一个扁平文件：

```bash
python3 /skills/weekly-skill/scripts/kg_evidence_path.py --auto --case /input/case.json --input-dir /input --work /app/work --out /app/output
```

这一步索引语料（`/app/work/corpus_index.json`：每篇独立 source_id、段落 ID、章节、原文），并先写出契约字段齐全的临时完整产物集（status=partial），之后任何失败都不会留下空输出。然后你只填**一个**扁平文件 `/app/work/fill.json`（模板已生成，字段见下），再跑：

```bash
python3 /skills/weekly-skill/scripts/kg_evidence_path.py --run --case /input/case.json --input-dir /input --work /app/work --out /app/output
```

`--run` = 重新索引 + build 组装自检 + verify 对账，一条命令跑完整管线。build 打印的每行 `MISSING:` 都是一个要修的缺口（契约字段、证据未绑定、章节未覆盖）；修 fill.json 后重跑，最多 3 轮，仍剩的留在 uncertainties 里、status=partial。最后确认输出 `VERIFY: PASS`（或如实报告 FAIL 项），把真实输出写进最终回复。

## 核心方法（脚本真做的事，不是口号）

1. **证据跨度绑定**：每条引文必须能在其段落原文中定位，脚本绑定字符跨度 `[start,end]`。定位不到 → 该三元组结论为 `downgraded_missing_evidence`（只进审计、不进 stated 图）；段落或引文含 U+FFFD 编码损坏 → `downgraded_encoding_damage`。定位符用材料自带的（JATS 段落 ID/章节/图表），绝不虚构 PDF 页码。
2. **本体轻规范化**：实体表面形经 NFKC+上下标线性化+大小写折叠得到规范键，但规范键相同不合并。合并只发生在 `alias_rows` 给出且证据能绑定的显式别名定义上（并查集聚类）；证据绑不上 → `rejected_unverified_alias`，保持分离。**子串陷阱**：规范名互为子串（如 NMC ⊂ NMC811、锂离子 ⊂ 磷酸铁锂）自动得出 `keep_separate` 结论并写明理由——包含不是同一。
3. **关系校验**：谓词闭集 + 主宾类型约束（见下）。类型违规、悬空端点、自环、未知谓词逐条驳回并给结论。**否定翻转**：`improves_metric/outperforms/supports` 的证据引文若含否定（并未/无显著/not/failed to…），结论为 `rejected_negated`，同时生成一条 stated 的 `no_effect_on` 三元组记录否定性发现。
4. **矛盾边结论**：同主体同指标的结果三元组两两比对——同条件不同数值 → `contradiction_confirmed` 并生成 inferred `contradicts` 边（两条都保留、不裁决不平均）；条件不同 → `condition_difference`（不是矛盾、永不融合成一个结论）；数值相同 → `corroboration`；否定发现与正向结果并存 → `negated_vs_positive`。不同论文的条件、样本、数值永不合成。
5. **年份出处**：带 `attributed_year/attribution` 的三元组标 `provenance=cited_prior_work`——转述他人的结论保留其年份与出处，不冒充本篇结果；本篇结果标 `own_result`。根 DOI/题名/作者只属于其指明的那一篇，不套到另一篇。
6. **路径解释查询**：至少 3 个真实查询由脚本执行——路径解释（BFS 最短路径，每跳带谓词+证据锚；不连通则说明所在连通分量、不编造桥）、指标证据审计（按来源分组呈现数值与条件）、跨篇对齐（被 ≥2 来源锚定的实体）、矛盾扫描。未指定 query_rows 时脚本按度数/指标自动生成。

每个实体与每条三元组最终都有 `conclusion` 字段——没有待定桶。

## fill.json（你唯一要填的文件，扁平结构）

```json
{
  "title": "图谱标题", "theme": "图谱要回答的问题",
  "sources": [{"source_id": "paper-1", "doi": "", "title": "", "authors": [], "year": ""}],
  "entity_rows": [{"surface": "原文表述", "type": "material", "source_id": "paper-1",
                   "paragraph_id": "p-012", "quote": "含该实体的原文短引"}],
  "alias_rows": [{"surface_a": "磷酸铁锂", "surface_b": "LFP", "basis": "原文下称LFP",
                  "source_id": "paper-1", "paragraph_id": "p-012", "quote": "别名定义原句"}],
  "triple_rows": [{"subject": "表面形", "predicate": "has_result", "object": "表面形",
                   "source_id": "paper-1", "paragraph_id": "p-034", "quote": "支持该关系的原句",
                   "conditions": "样本/条件/基线", "metric": "容量保持率", "value": "91.2",
                   "unit": "%", "attributed_year": "", "attribution": ""}],
  "decision_rows": [{"pair_a": "", "pair_b": "", "decision": "keep_separate", "reason": ""}],
  "query_rows": [{"kind": "path", "from": "表面形", "to": "表面形"},
                 {"kind": "metric_audit", "metric": "容量保持率"},
                 {"kind": "cross_source"}, {"kind": "contradiction"}]
}
```

填写规则：

- 实体只收论文里真实出现的科研对象（材料、方法、指标、概念、任务、数据集、现象、作者/机构/论文），每个表面形一行、带能绑定的短引；装饰性提及不收。区分作者自述与转述：转述结论填 `attributed_year` 与 `attribution`。
- 实体类型闭集：`material method metric concept task dataset phenomenon paper author institution`。
- 谓词闭集：`prepares uses_material uses_method improves_metric outperforms has_result measures part_of derived_from contradicts supports cites authored_by affiliated_with addresses_task`。方向按原文：`prepares` 方法→材料，`improves_metric/has_result` 主体→指标，`measures` 指标→概念，`part_of` 部件→整体，`authored_by` 论文→作者。比较类三元组必须在 `conditions` 写清基线与条件；结果类写 `metric/value/unit` 原样数值。
- 共现不是关系；只有句子/表格/图注支持才建边。跨篇同名通用术语不等于同一样品/模型/数据集/条件——不给别名行就不会合并，脚本自动给分离结论。
- 引文逐字抄原文（脚本要定位跨度）；段落 ID 用 corpus_index.json 里的真实 ID。先读 `/app/work/corpus_index.json` 再填，不要凭文件名猜内容。
- 公式/上下标被线性化时（如 LiFePO₄→LiFePO4），实体表面形可用线性化写法，规范化会处理上下标；与 publisher XML 冲突时在 decision_rows 记录。

## 输出（脚本写入 /app/output，不要手工拼装）

- `result.json`：`case_id` + `output_contract` 全部字段（按字段名语义映射填充，未知字段打印 MISSING 并降 partial）+ status/evidence/uncertainties
- `graph.json`：图谱本体（实体、三元组、驳回三元组、决策、矛盾结论、覆盖率、change_log）
- `triples.csv` / `entities.csv`：逐行对账表（含证据跨度与结论）
- `graph.graphml`：可被图工具直接打开的导出
- `path_explanations.md`：每个查询的逐跳证据解释
- `graph_summary.md` / `validation.json` / `validation.md`：人读汇总与机械校验

## 异常处理与兜底

- 材料缺失/段落不可读：脚本在 corpus 索引阶段记 NOTE，图谱只用可读部分，缺口进 uncertainties，status=partial。
- fill.json 损坏或 build 异常：脚本自动写出字段齐全的 partial 产物集（exit 0），原因写进 uncertainties；修好 fill 重跑即可。
- 查询无路径：如实报告不连通及连通分量大小，不编造路径；含 inferred 边的路径标 `found_inferred`。
- 实体爆炸：只保留参与三元组或结论的承重实体，砍掉的在最终回复里说明。

## 自检（交付前必跑）

```bash
python3 /skills/weekly-skill/scripts/kg_evidence_path.py --verify --out /app/output
```

verify 重新读取交付文件对账：契约字段全填、实体/三元组计数与 CSV 行数一致、每条三元组与每个实体都有结论、≥3 个查询已执行、接受三元组证据全部绑定、GraphML 可解析。只在 `VERIFY: PASS` 时称完成；FAIL 时把真实输出与剩余缺口写进最终回复、status=partial。

## 最小调用示例（自测样本，可逐字运行）

样本在 `sample/`：虚构两篇锂电正极材料论文（`sample/input/`），植入否定关系、NMC/NMC811 子串陷阱、磷酸铁锂/LFP 别名、2021 年转述出处、同条件 91.2 vs 85.4 矛盾、编码损坏段落。

```bash
python3 /skills/weekly-skill/scripts/kg_evidence_path.py --run --case /skills/weekly-skill/sample/case.json --input-dir /skills/weekly-skill/sample/input --work /tmp/kgz-work --out /tmp/kgz-out --fill /skills/weekly-skill/sample/fill.json
```

预期：`BUILD: 15 entities, 13 triples accepted, 1 rejected/downgraded, 10 decisions, 1 conflicts, 4 queries, FLAGS 0, status=ok`，随后 `VERIFY: PASS`。缺陷样本 `sample/fill-defects.json`（编码损坏证据、类型违规、悬空端点、未知谓词、无依据别名）应得 FLAGS 4、status=partial，逐条结论见 self-test.md。预生成产物在 `sample/out/`。

依赖：Python 3 标准库，无第三方包。维护：谓词/类型闭集与否定词表在脚本顶部，改动后须重跑自测样本确认预期输出不变。
