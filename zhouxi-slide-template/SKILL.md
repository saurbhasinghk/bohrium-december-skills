---
name: zhouxi-slide-template
description: Compile an academic paper into a template-conforming, editable .pptx by narrative compilation — the agent authors ONE flat slide script (claim, evidence bullets, figure slots, source locators, speaker notes per slide) and a stdlib compiler turns it into a real OOXML presentation (hand-written pptx, no python-pptx dependency) that inherits the venue template's geometry, theme fonts/colors, footer and numbering by construction; afterwards the produced file is re-opened and audited at XML level (title/body/caption sizes, theme fonts, footer, slide numbers, figure aspect preservation, caption format and numbering, overflow estimate from real box geometry, per-slide evidence locators in notes) with a pass/fail conclusion for every check on every slide. Use when a paper or research material must become a group-meeting/conference deck that truly fits a specified template and the fit must be demonstrated, not asserted.
---

# Academic Slide Template Adaptation — 叙事编译，文件自证

## 主路径（先跑这一条，再谈别的）

```bash
python3 /skills/weekly-skill/scripts/deckforge.py auto --case /input/case.json --task /input/task.md --input-dir /input --out /app/output --work /app/work
```

`--auto` 立即写出契约齐全的临时完整产物集（`result.json` 含
`case_id` 与全部契约字段、`deck.pptx`、`template.pptx`、
`evidence_map.json`、`compliance_audit.json/.md`、`speaker_notes.md`），
然后 Agent 只编辑**一个扁平文件** `/app/work/slides_flat.md`
（改主张、要点、图位、来源定位、讲稿），再跑：

```bash
python3 /skills/weekly-skill/scripts/deckforge.py build --case /input/case.json --task /input/task.md --input-dir /input --out /app/output --work /app/work
python3 /skills/weekly-skill/scripts/deckforge.py verify --case /input/case.json --task /input/task.md --input-dir /input --out /app/output --work /app/work
```

`build` 组装 pptx 并自检：契约字段缺失逐项打印 `MISSING <field>`；
`result.json` 写出即 exit 0，仅 `verify` 审计 FAIL 时非零退出。
误指输入目录（无材料）时不覆盖已有好产物（guard 生效并打印说明）。

## 方法：叙事编译 + 文件自证

1. **主线先行**：从材料提取研究问题→方法→结果→限制，页级主张
   一页一个；每页在扁平文件里写 `SRC` 来源定位（章节/图/表），
   编译进该页备注，证据映射由此生成、逐字可查。
2. **真生成 pptx**：编译器以 zipfile 手写 OOXML（presentation、
   master、layout、theme、slides、notesSlides、media），模板的
   16:9 几何、主题字体/颜色、页脚与页码由构造继承——不是先做
   spec 再声称有文件。图表以真实 PNG 部件嵌入，按源宽高比等比
   放置（`cy = cx / src_aspect`），不拉伸。
3. **格式适配逐项核对**：`verify` 重读 deck.pptx 的 XML 抽取
   版式属性，与模板规则逐项对账：标题字号、Body 形状内字号
   下限（14pt）、主题字体集合、页脚文本、页码、图宽高比偏差
   （≤2%）、图注 `Fig. N.` 格式与编号连续性、按真实框宽与字号
   估算的溢出行数、每页备注的 `Source:` 定位。**每条检查都有
   pass/fail 结论**，无待定桶；失败项写明页号与实测值。
4. **溢出处置**：溢出不靠缩字号——在扁平文件里精简要点、拆页
   或移入讲稿后重跑 `build`，审计复核到通过为止。

## 扁平文件格式（Agent 只填这一个文件）

```
## <页标题> role=title|content|conclusions
- 要点（数字与源材料逐字一致）
FIG values=62,74,81,88 aspect=1.6 caption=Fig. 1. 图注（数据来源）
SRC §3 Results, Table 1
NOTE 讲稿：这一页讲什么、指哪张图
```

## 输出契约

`/app/output/result.json`：`case_id`（抄输入）、`status`
（completed/partial 如实）、`editable_presentation`（页级结构、
主张、图表、讲稿/备注、模板结果）、`evidence_map`（每页对应
论文图/表/章节/数据定位）、`render_version_record`（源文件、
导出件、字体/模板、修改记录）、`uncertainties`、`sources`。
另交付可编辑 `deck.pptx` + `template.pptx`、审计报告与讲稿。

## 失败处置

- 材料缺失/无法判断：`status=partial` 并在 `uncertainties` 写明，
  不编造内容；无图数据时图位以源数据重绘的条形图呈现并在图注
  注明来源，不凭空造图。
- 审计 FAIL：按报告页号修扁平文件后重跑，不改审计规则迁就产物。
- 运行时无渲染器：XML 级审计为记录在案的替代，PDF 对比标为待办，
  不声称已做渲染核对。

## 资源

- `scripts/deckforge.py` — stdlib 编译器+审计器（auto/build/verify）。
- `sample/` — 示例论文、case、task、扁平文件样例与真实审计输出。
- `self-test.md` — 真实自测记录（含埋违规被抓证据）。
