# 术语表概要（v2）

申报领域：多孔材料的气体吸附与孔结构表征。公开建表任务见 `public-task/input.json`（目标 6 条，离线）。

## 计数

| 类别 | 数量 | 说明 |
|---|---:|---|
| 已核验收录 | 9 | T001–T009 |
| 待补证 | 1 | P002 比孔容 |
| 归并 | 2 | 中孔→介孔别名（deprecated）；滞后环→回滞环别名 |
| 拆分 | 0 | 本轮无同词形异概念需拆分者（孔宽以形状规则单条收录） |
| 来源 | 2 | S001 IUPAC 2015、S002 IUPAC 1985（双来源互证分类界限） |
| 证据 | 5 | E001–E005，term↔evidence 双向闭环 |

## 条目一览

| ID | 中文 | English | 对应判定 | 证据 |
|---|---|---|---|---|
| T001 | 比表面积 | specific surface area | exact | E002 |
| T002 | 吸附等温线 | adsorption isotherm | exact | E002, E004 |
| T003 | 微孔 | micropore | exact | E001, E005 |
| T004 | 介孔 | mesopore | exact | E001, E005 |
| T005 | 孔径分布 | pore size distribution | exact | E003 |
| T006 | 回滞环 | hysteresis loop | exact | E004 |
| T007 | 孔容 | pore volume | partial | E003, E004 |
| T008 | 大孔 | macropore | exact | E001, E005 |
| T009 | 孔宽 | pore width | partial | E001 |

待补证：P002 比孔容（specific pore volume）——与孔容的归一区分在中文来源中不一致，需一篇明确区分两者的来源原文后决定并入 T007 别名或单列。

## 方法

按 Skill v2 流程：候选收集（带语境与定位）→ 概念对应核验（比对定义而非词面；同概念异词形归并并记录理由；形状相关尺寸按形状规则收录）→ 证据分级（无证据不入正式表）→ 待补证分流（附所需证据）→ 双向关联检查 → `scripts/validate.py` 校验。v2 相对 v1 的修复见 changes.json（孔宽提升收录、大孔补全三分法、证据逐条重链、双来源互证）。

## 校验

`python3 scripts/validate.py artifacts/` → terms=9 pending=1 sources=2 evidence=5 changes=5 / RESULT: PASS。

## 限制

证据阅读范围为定义性内容（见 sources.json 的 reading_scope），未声称通读全文；中文侧对应主要依据 IUPAC 定义与领域规范词形，中文原文逐字引文待中文来源补入后补强；未做联网多文献扩充。结构检查通过不等于学术核验通过；`collected` 为整理者收录状态，评审状态单独记录（review_status）。
