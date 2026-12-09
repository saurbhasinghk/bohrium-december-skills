---
name: zhouxi-paper-slides
description: Turn a research paper into an editable academic PPT by reverse-outlining from the audience's questions — build a verbatim evidence ledger from the actual paper (quantities, figures, tables, negative results, limitations), allocate one slide per listener question with the answer as the slide claim, preserve negative results on a mandatory slide, generate a real .pptx with speaker notes, and round-trip reconcile every slide number, figure reference and source caption against the ledger before delivery. Use when converting a paper or research material into a group-meeting/conference talk where number drift, dropped negative results, phantom figure references and paragraph dumping are the main risks.
---

# Zhouxi Paper Slides — 按听众问题倒推的论文转 PPT

## 主路径（照此执行，不要改道）

```bash
python3 /skills/weekly-skill/scripts/slides.py auto --case /input/case.json --task /input/task.md --input-dir /input --out /app/output --work /app/work
```

`auto` 先从论文原文抽证据账本，写出契约齐全的临时完整产物集（deck.pptx、证据映射、大纲、讲稿、result.json），并生成待精修的扁平文件 `/app/work/fill.json`。然后只编辑这一个文件：逐页改 `title`（断言式标题）、`bullets`、`evidence_ids`、`figure_ref`/`table_ref`、`caveat`、`speaker_notes`、`transition`、`qa`。数字只能抄账本（`/app/work/ledger.json`）里已有的值与单位；阴性结果页不得删除。改完运行：

```bash
python3 /skills/weekly-skill/scripts/slides.py build --case /input/case.json --task /input/task.md --input-dir /input --out /app/output --work /app/work
python3 /skills/weekly-skill/scripts/slides.py verify --case /input/case.json --task /input/task.md --input-dir /input --out /app/output --work /app/work
```

`build` 组装 pptx 并自检，逐条打印 `MISSING:`（证据缺失、数字漂移、阴性结果未覆盖等）；有 MISSING 就回 `fill.json` 修，不要改脚本。`verify` 回读 pptx 与账本对账，FAIL 时退出码非零。零精修兜底（一条命令跑完）：

```bash
python3 /skills/weekly-skill/scripts/slides.py run --case /input/case.json --task /input/task.md --input-dir /input --out /app/output --work /app/work
```

## 方法：问题阶梯 + 证据账本 + 回读对账

论文是连续叙述，汇报是听众的一串问题。本 Skill 反向组织：

1. **证据账本先行**（`scripts/ledger.py`）：读 `/input` 下真实论文材料（.md/.txt，PDF 经 pdftotext），逐句抽取数量（值+单位+原文句+章节定位）、图/表清单、阴性结果（p>0.05 或"无统计学意义"等措辞）、自述局限。账本之外的数字不许上页；每条账本记录都有结论（kind + verdict），无"待定"桶。
2. **问题阶梯规划**（`scripts/qladder.py`）：按听众问题排页——一句话结论→为什么值得做→怎么做/可信吗→主要发现→支持性结果→什么没起作用（阴性结果专页，强制）→边界→带走结论。每页只回答一个问题，页标题就是答案（断言句），要点是支撑，页脚证据行给出账本条目与定位。
3. **单文件精修**：Agent 只填 `/app/work/fill.json` 一个扁平文件（slides 列表）。讲稿与页面分离生成：讲稿写过渡、强调点与预答 Q&A，不复述要点。
4. **真生成 pptx**（`scripts/render_pptx.py`，纯标准库手写 OOXML）：16:9 可编辑文件，每页含标题/要点/图表框（带"来源：论文 Fig. N"图注）/证据页脚/页码，备注页嵌入讲稿。有 LibreOffice 时渲染 PDF 预览并记录；无则给 SVG 预览并如实记录。
5. **回读对账**（`scripts/reconcile.py`）：重读 pptx 抽取逐页文本，与账本逐项对账——每个数字须在账本中、图/表引用须存在、图表框须有来源标注、阴性结果须出现且带非显著措辞、阴性值不得被写成显著发现、主要终点数量须齐全、备注不得复述页面。10 项检查全过才算完成。

## 输入与输出

- 输入：`/input/case.json`（含 case_id、output_contract、约束如 slide_budget/talk_minutes/audience）、`/input/task.md`、论文材料（`/input/materials/` 或 /input 下的 .md/.txt/.pdf）。先读真实文件，不凭文件名猜内容。
- 输出（`/app/output/`）：`result.json`（含 case_id 与 output_contract 全部字段、status、uncertainties、sources）、`deck.pptx`、`evidence_map.json`/`.csv`（页→问题→主张→账本条目→原文定位→结论）、`outline.md`、`speaker_notes.md`、`build_report.json`（模板/字体/渲染记录/pptx 哈希/变更记录）、`reconcile_report.json`、`previews/`（SVG + 可用时的 LibreOffice PDF）。
- 退出码：result.json 写出即 0；仅 `verify` FAIL 非零。`--input-dir` 误指（case 缺失或 case_id 与已有产物不一致）时中止且不覆盖已有好产物。

## 硬性规则

- 数字、单位、方法名、结论强度逐字对账本；示意图不得当数据，他人结果不得当本文结果。
- 阴性结果强制成页并保留"无统计学意义"类措辞；对账会抓"阴性值被写成显著发现"。
- 每张图表框带来源标注（论文图/表编号）；引用不存在的图/表会被对账判 FAIL。
- 页数守 case 的 slide_budget；标题用断言句不用章节名（"结果"类标题不合格）。
- 材料缺失/不可读（加密 PDF、无文本层）如实写入 uncertainties 与 status: partial，不编造内容。

## 异常处理

- 模板 .pptx 若 case 提供：本版以手写 OOXML 母版生成并在 build_report 记录；如需套用单位模板，保留其母版/页脚规则时先在 fill 中约束页数与标题长度，交付说明中注明模板来源。占位符不足时降级为本母版并在 uncertainties 说明，不静默改主题。
- 图表无法提取：图表框以编号+图注要点+来源标注呈现（诚实标注为引用框），证据映射记录原文定位；有图片资产时可替换为真图，图注与来源行保留。
- 公式为图片：只转录可辨认部分，不可辨认则用文字说明其角色并标注不确定。
- 字体：主题字体 Calibri / Microsoft YaHei；渲染机缺字体时预览会替换，build_report 记录渲染状态。

## 资源

- `scripts/slides.py` — 入口（auto/build/verify/run）；`scripts/ledger.py` 账本抽取；`scripts/qladder.py` 问题阶梯与 auto 填充；`scripts/render_pptx.py` OOXML 生成；`scripts/reconcile.py` 回读对账。纯 Python 3 标准库，PDF 抽取可选依赖 pdftotext，渲染预览可选依赖 LibreOffice。
- `sample/` — 合成 RCT 示例（标注为合成）：输入、auto 填充、精修填充与文本产物；二进制 pptx/PDF 不进提交包，用主路径命令再生。真实运行数字见 `self-test.md`。
