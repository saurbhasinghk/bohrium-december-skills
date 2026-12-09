# Self-test — 文献知识图谱构建（zhouxi 证据锚定三元组版）

## 与二号线包（knowledge-graph）的三处不同

1. **核心方法/切入角度不同**：二号线以"实体+claim 实体+置信度分级+merge_decisions"为中心，claim 是带 conditions/values 的实体节点，关系带 confidence/evidence_strength 机械填充。本包以**证据锚定三元组**为中心：结论是三元组（主体-谓词-指标+数值+条件），不设 claim 实体、不填置信度；脚本真做**证据跨度绑定**（引文在段落原文中定位字符跨度）、**否定翻转**（否定证据把正向谓词结论为 no_effect_on）、**子串陷阱守卫**（规范名互为子串自动 keep_separate）、**矛盾边结论**（同条件异值确认矛盾、条件不同不融合）、**年份出处**（转述标 cited_prior_work）、**路径解释查询**（逐跳证据）。每条三元组/实体都有 conclusion，无候选待定桶。
2. **代码结构不同**：二号线是 `kg_build.py`（--init/--build/--verify）+ 独立 `graph_check.py`，Agent 写嵌套 `graph.json`（entities/relations/merges/merge_decisions）+ 独立 `queries.json`。本包是单脚本 `scripts/kg_evidence_path.py`（--auto/--build/--run/--verify），Agent 只填**一个扁平文件** `fill.json`（entity_rows/alias_rows/triple_rows/decision_rows/query_rows 五行表）；语料索引（corpus_index.json）由脚本从材料文件自动生成，实体聚类用并查集只合并证据可绑定的别名行；产物以 triples.csv/entities.csv/path_explanations.md 为主，无 JSON-LD/Mermaid。
3. **示例数据不同**：二号线示例是光催化降解甲基橙（TiO2、attention 同名异物、pH 条件差异）。本包示例换**锂电正极材料**领域：石墨烯包覆磷酸铁锂（G-LFP）与三元 NMC811 两篇虚构论文，植入否定关系（石墨烯包覆并未提高倍率性能）、子串陷阱（NMC⊂NMC811、锂离子⊂磷酸铁锂）、别名（磷酸铁锂/LiFePO4/LFP）、年份出处（2021 年 Wang 等人转述）、同条件矛盾（G-LFP 容量保持率 91.2 vs 85.4）、编码损坏段落（b1-p06 含 U+FFFD）。

## 自测样本

`sample/`：`case.json`（14 个契约字段）、`input/corpus-manifest.json` + `input/material.json`（两篇虚构论文 11 段）、`fill.json`（19 实体行、4 别名行、12 三元组行、4 查询行）、`fill-defects.json`（另植入 5 类缺陷）。预生成产物在 `sample/out/`。

## 真实运行（主路径，干净目录模拟平台布局）

```
$ python3 /tmp/weekly-skill/scripts/kg_evidence_path.py --run --case /tmp/weekly-skill/sample/case.json --input-dir /tmp/weekly-skill/sample/input --work /tmp/kgz-clean-work --out /tmp/kgz-clean-out --fill /tmp/weekly-skill/sample/fill.json
AUTO: indexed 11 paragraphs from 2 sources; provisional field-complete artifacts in /tmp/kgz-clean-out (status=partial)
NOTE: encoding damage (U+FFFD) in paragraphs: b1-p06
BUILD: 15 entities, 13 triples accepted, 1 rejected/downgraded, 10 decisions, 1 conflicts, 4 queries, FLAGS 0, status=ok
MISSING: triple t004 evidence/conclusion=rejected_negated (evidence quote is negated; positive predicate improves_metric does not hold)
... 13 项检查全 PASS ...
VERIFY: PASS
```

真实结果要点：

- **别名归一**：19 个表面形经 4 条证据可绑定的别名行合并为 15 个实体（磷酸铁锂/LiFePO4/LFP 一簇、石墨烯包覆磷酸铁锂/G-LFP 一簇、镍钴锰酸锂/NMC811 一簇）。
- **子串陷阱**：自动得出 keep_separate 结论——NMC 与 NMC811（统称 vs 配比，以 part_of 连接）、锂离子与磷酸铁锂、锂离子扩散系数与锂离子、磷酸铁锂与石墨烯包覆磷酸铁锂、石墨烯包覆与石墨烯包覆磷酸铁锂，共 10 条决策全部有结论。
- **否定关系**：t004「石墨烯包覆 improves_metric 倍率性能」证据含"并未提高…无显著差异"，结论 rejected_negated，并生成 stated 的 no_effect_on 三元组 t004n。
- **年份出处**：t003 碳包覆结论标 provenance=cited_prior_work、attributed_year=2021、attribution=Wang等人，不冒充本篇结果。
- **矛盾边结论**：t001（G-LFP 91.2%，paper-B1）与 t008（G-LFP 85.4%，paper-B2）同指标同条件（2C、1000次循环）异值 → contradiction_confirmed + inferred contradicts 边 c001，两值保留不平均；铝掺杂 88.0% 主体不同不误判矛盾。
- **路径解释**：石墨烯包覆磷酸铁锂 →[has_result] 容量保持率 →[measures] 循环稳定性，found_stated，每跳带 paper-B1/b1-p03 证据引文与跨度。
- **跨篇对齐**：2 个实体被 ≥2 来源锚定（石墨烯包覆磷酸铁锂、容量保持率，含三元组证据来源）。
- **契约**：14 个契约字段全填（knowledge_graph/nodes/edges/query_results/merge_records/conflicts/statistics/coverage/key_paths/rejected_triples/sources/status/evidence/uncertainties）；覆盖率两源 1.0；重跑产物逐字节一致（diff 无差异）。

## 缺陷样本（真实运行）

植入：编码损坏段落上的缺失证据三元组、authored_by 类型违规（material→metric）、悬空端点（神秘材料）、未知谓词 magically_boosts、无依据别名（引文不存在）。

```
$ python3 kg_evidence_path.py --build --case sample/case.json --input-dir sample/input --work /tmp/kgz-clean-work --out /tmp/kgz-clean-def --fill sample/fill-defects.json
BUILD: 15 entities, 13 triples accepted, 5 rejected/downgraded, 11 decisions, 1 conflicts, 4 queries, FLAGS 4, status=partial
FLAG: triple t013: evidence encoding_damage
FLAG: triple t014: type violation authored_by (material -> metric)
FLAG: triple t015: dangling endpoint (神秘材料 -> 容量保持率)
FLAG: triple t016: unknown predicate magically_boosts
MISSING: triple t013 evidence/conclusion=downgraded_encoding_damage (...)
MISSING: triple t014 evidence/conclusion=rejected_type_violation (...)
MISSING: triple t015 evidence/conclusion=rejected_dangling_endpoint (...)
MISSING: triple t016 evidence/conclusion=rejected_unknown_predicate (...)
```

无依据别名得 rejected_unverified_alias 决策（第 11 条决策），磷酸铁锂与石墨烯包覆未被误合并。5 类缺陷全部逐条结论、无静默通过。

## 其他实测

- 未知契约字段 mystery_field_xyz：build 打印 `MISSING: contract field mystery_field_xyz`、status 降 partial，verify 对应项 FAIL（其余 12 项 PASS）——诚实留空不编造。
- fill.json 损坏（坏 JSON）：build 走兜底写出 9 件 partial 产物（exit 0），uncertainties 写明原因。
- 干净目录模拟：技能复制到独立 weekly-skill 目录、按 SKILL.md 原文命令运行，VERIFY: PASS（见上）。
- 确定性：同一输入重跑 build，产物与 sample/out 逐字节一致。

诚实边界：脚本校验证据存在性（跨度绑定）、类型约束、否定词表与机械一致性，不判断实体语义真伪与关系方向是否符合原文——方向与语义仍由执行者对照引文复核；否定检测是声明式词表，复杂双重否定需人工甄别；契约填充按字段名语义映射，完全陌生的字段名诚实 MISSING；子串守卫基于规范名，字面无关的语义同义别名仍靠执行者写 alias_rows 并给证据。

## 包完整性复核（trace / 文件集 / 编码）

- trace 文件 `trace-zhouxi-knowledge-graph.jsonl`：每行含 `type/title/body/duration_s`（type 取 thought/tool_call/artifact），共 8 行，逐行 JSON 校验通过；源包与提交包同名同内容，记录读题与二号线对照、证据锚定三元组设计、主路径自测（15 entities、13 triples、VERIFY: PASS）、缺陷样本与兜底、干净目录复跑、提交包就绪（未提交）。
- 文件集：源包与提交包各 20 个文件（≤50），除目录名外文件集与内容一致（`diff -r` 无差异）；无 `__pycache__`、无 `.pyc`；全包逐文件 UTF-8 校验通过。
- 干净目录复跑（`--auto` → 填 `sample/fill.json` → `--run`）：`AUTO: indexed 11 paragraphs from 2 sources`，随后 `BUILD: 15 entities, 13 triples accepted, 1 rejected/downgraded, 10 decisions, 1 conflicts, 4 queries, FLAGS 0, status=ok`，13 项检查全 PASS、`VERIFY: PASS`；`result.json` 中 14 个契约字段全部非空、`_missing_contract_fields` 为空；复跑产物与 `sample/out/` 逐字节一致。
