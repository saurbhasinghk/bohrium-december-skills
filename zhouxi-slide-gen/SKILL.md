---
name: zhouxi-slide-gen
description: Build or edit an academic slide deck from provided research materials with a ledger-driven, round-trip-proven pipeline — materials are mined into one flat evidence ledger, the ledger is compiled into a real editable .pptx by a hand-written OOXML writer (stdlib only, no python-pptx needed), and the finished deck is re-read from its own XML parts to prove slide by slide that titles, bullets, and captions match the ledger and that every number on a slide exists verbatim in the source materials. Existing decks are edited through ledger OP rows (add/delete/retitle/replace bullets/set caption) with a rollback copy and a per-slide diff. Use when turning a paper or research materials into a presentation, or revising an existing academic deck, where the main risks are mis-copied numbers, invented chart values, lost evidence mapping, and edits that silently break other slides.
---

# zhouxi-slide-gen — 台账驱动，生成与编辑都用回读证明

## 主路径（先跑这一条，再谈别的）

```bash
python3 /skills/weekly-skill/scripts/slideforge.py --auto --case /input/case.json --task /input/task.md --input-dir /input --out /app/output --work /app/work
```

这一条命令完成四件事：扫描 `/input` 下的真实材料（论文、结果段落、
数据表、模板说明、待编辑的起始 deck）；把含数字的证据句、方法句、
限制句与图表引用挖成一个扁平台账 `/app/work/ledger.txt`；立刻用台账
编译出一套契约齐全的临时完整产物（`deck.pptx`、逐页 SVG 预览、
`evidence_map.md/.json`、`speaker_notes.md`、`change_log.md`、
`deck_check_report.json`、`result.json`）；并对刚生成的 pptx 做回读
校验。超时被杀也留下一版真实可用的稿子，而不是空白。

随后 Agent 只做一件事：**编辑 `/app/work/ledger.txt` 这一个扁平文件**
（改断言式标题、压缩要点、补图注与证据定位、给每行定 verdict），
再跑 build 组装定稿：

```bash
python3 /skills/weekly-skill/scripts/slideforge.py build --case /input/case.json --task /input/task.md --input-dir /input --out /app/output --work /app/work
python3 /skills/weekly-skill/scripts/slideforge.py verify --case /input/case.json --task /input/task.md --input-dir /input --out /app/output --work /app/work
```

编辑已有 deck（生成任务的后半程或独立的修订任务）走同一文件：
在台账末尾追加 `OP|` 行，再跑 edit：

```bash
python3 /skills/weekly-skill/scripts/slideforge.py edit --case /input/case.json --task /input/task.md --input-dir /input --out /app/output --work /app/work
```

退出码约定：`result.json` 一旦写出，auto/build/edit 一律 exit 0
（不完整项以 `MISSING` 行打印并写进 `uncertainties`）；**只有
verify 在 FAIL 时非零退出**，供调用方当硬门使用。

## 方法：为什么先挖台账、再编译、最后回读

学术 deck 的高价失败不是配色，而是：某页数字材料里根本没有、图注
与原文对不上、改一页时顺手改坏别的页、导出后才发现溢出。本 skill
把顺序倒过来防这四件事：

1. **证据先行**：任何一页的内容只能来自台账行，而台账行必须带
   evidence 定位（论文章节/图/表/数据文件）。挖不到证据的主张进不了
   台账，自然上不了页。
2. **单文件决策**：取舍（哪页讲、哪页备查、哪页舍弃）、页序、每页
   主张、讲稿与时长全部收敛到台账一行的 verdict 与字段里。每行必须
   有结论（`keep` / `backup` / `drop`），不存在「待定」桶——未决行
   会被 build 打印为 MISSING。
3. **真生成、真回读**：pptx 由手写 OOXML 写出（zipfile + XML，
   仅标准库），随后 verify 把 pptx 当陌生文件重新解析：按
   presentation 的页序读回每页标题/要点/图注/备注，与台账逐字比对，
   并逐个核对页上每个数字是否逐字存在于源材料文本（防漂移门）。
   校验对象是交付文件本身，不是中间规格。
4. **编辑可回滚**：edit 先把原 deck 存入 `work/rollback/`，按 OP 行
   顺序应用增删页/改标题/换要点/改图注，重写后回读两版生成
   `edit_diff.json` 逐页 diff，再跑一遍 verify。

## 台账格式（Agent 唯一要填的文件）

```
TEMPLATE|font=Microsoft YaHei|title_pt=28|body_pt=18|caption_pt=11|fg=#1A1A1A|bg=#FFFFFF|accent=#0B5394|footer=zhouxi-slide-gen
SLIDE|n|role|title|bullet1;;bullet2|caption|evidence|notes|source|minutes|verdict
OP|delete_slide|7
OP|retitle|3|新标题
OP|replace_bullets|3|要点一;;要点二
OP|set_caption|4|图 4：原文图注
OP|add_slide|after_n|role|title|bullets|caption|evidence|notes|minutes
```

- `role`：title / method / result / figure / limits / closing / backup 等
  叙事角色；一页一个角色，两角色拆两页。
- `title` 必须是断言句（「平均效率由 21.6% 提升至 24.8%」），不是
  主题词（「结果」）。写不出断言的页还没想清楚。
- `bullets` 以 `;;` 分隔，上限 6 条；段落级文字进 notes，不进要点。
- `caption`：引用图的页必须有，图注逐字沿用材料（编号、单位不改）。
- `evidence`：该页内容的材料定位（章节/图号/表号/数据文件），必填。
- `verdict`：keep（正稿）/ backup（收束页后备查）/ drop（明确舍弃，
  记录在证据映射里）。每行必有结论。
- OP 行按书写顺序依次应用，页码指应用当刻的页序。

## build 的自检（MISSING 即修复清单）

build 组装前逐行检查并打印 `MISSING`：无断言标题、无要点、要点超
6 条、无证据定位、无讲稿、引用图却无图注、verdict 不在三值内。
MISSING 不阻断产出（result.json 照写、exit 0），但会进入
`uncertainties`——修完台账重跑 build 即可，产物原地更新。

误指输入目录守卫：若 `--input-dir` 扫不到任何材料而 `--out` 里已有
完好 `deck.pptx`，脚本打印 `GUARD:` 并拒绝覆盖，exit 0。先核对
`--input-dir` 再重跑，好产物不会被一次手滑清掉。

## verify 的回读证明（硬门）

verify 独立重读 pptx 的 XML 部件（不信任 build 的内存状态）：

- zip 完整性与全部 XML 部件可解析（文件真能打开的最低证据）；
- 页数与台账正稿行数一致；
- 每页标题/要点/图注与台账逐字一致，备注非空；
- **数字防漂移**：页上每个数字 token 必须逐字出现在源材料文本中，
  否则报 `number 'X' not found verbatim in source materials (drift)`
  并 FAIL。凭印象取整、抄错一位、编造数值都会在这里被抓；
- 前景/背景对比度 ≥ 4.5:1（WCAG 相对亮度）。

报告写 `deck_check_report.json`，逐页列出通过的检查项。

## 图表与模板

- 有数据表：要点与图注中的数值逐字取自数据表；图表页的数值绑定
  记录在 evidence_map 中（数值 → 数据文件）。
- 只有图片、无数据：引用原图并在图注标明为材料原图，绝不凭空
  重绘曲线；图片无法取数时数值不进要点。
- 模板：TEMPLATE 行声明字体、字号层级、配色与页脚，写出时逐 run
  应用；给了模板 deck 时，先用 `diff`/回读盘点其页数与标题结构再
  决定沿用方式，替换决定写进 change_log。字体缺失时用声明的
  字体族并在渲染记录里注明，溢出靠缩短要点/拆页解决，不降字号
  地板（正文 ≥14pt，默认 18pt）。

## 产物（/app/output）

- `result.json`：`case_id`（抄自输入）+ output_contract 三字段
  逐字键名——`可编辑演示文件`（pptx 路径/页数/角色/预览/回读结论）、
  `页级证据映射`（逐页证据定位与数值清单）、`渲染与版本记录`
  （源文件、导出件、字体/模板、对比度、修改记录）；另含 `status`、
  `sources`、`uncertainties`、`verify_errors`。
- `deck.pptx`：真实 OOXML 演示文件（标题/要点/图注/页脚形状 +
  notesSlides 讲稿），可打开、可播放、可继续编辑。
- `previews/slide-NN.svg`：逐页渲染预览（由 slideforge 从页模型
  渲染）；PDF 导出需运行时渲染器（LibreOffice/PowerPoint），缺失时
  在渲染记录里明说，不冒充已导出。
- `evidence_map.md` / `.json`、`speaker_notes.md`（含总时长）、
  `change_log.md`（版本与回滚记录）、`deck_check_report.json`；
  编辑后另有 `edit_diff.json`，原稿在 `work/rollback/`。

## 异常处理

- 材料缺图/图为位图无法取数：引用原图+图注，数值不进页，缺口写
  uncertainties。
- 材料数字互相冲突：页上用结果段/任务指定源的数值，冲突双方与
  来源都记进 evidence_map，不静默二选一。
- 页数/时长超限：低优先行改 verdict=backup 或 drop（有结论的
  取舍），不靠塞满页面解决。
- 输入目录指错：GUARD 拒绝覆盖（见上）。
- 材料不足以支撑任务要求的讲述：交付材料能支撑的稿，缺口逐项
  列入 uncertainties，status=partial。

## 最小调用示例（samples/，已标注为示例）

```bash
python3 /skills/weekly-skill/scripts/slideforge.py --auto --case samples/input/case.json --task samples/input/task.md --input-dir samples/input --out /tmp/out --work /tmp/work
cp samples/ledger-refined.txt /tmp/work/ledger.txt
python3 /skills/weekly-skill/scripts/slideforge.py build --case samples/input/case.json --task samples/input/task.md --input-dir samples/input --out /tmp/out --work /tmp/work
python3 /skills/weekly-skill/scripts/slideforge.py verify --case samples/input/case.json --task samples/input/task.md --input-dir samples/input --out /tmp/out --work /tmp/work
```

真实运行结果（页数、编辑 diff、埋漂移被抓证据）见 `self-test.md`。
