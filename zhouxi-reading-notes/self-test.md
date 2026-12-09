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
