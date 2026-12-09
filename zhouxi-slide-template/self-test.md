# Self-test — zhouxi-slide-template

真实运行记录（stdlib only；环境无 python-pptx，pptx 由 deckforge.py
以 zipfile 手写 OOXML 生成，zipfile 校验通过）。

## 与二号线（slide-templates）的三处不同

1. **核心方法/切入角度**：二号线是「spec 校验」——写 template-spec 与
   deck-spec 两份 JSON，checker 对 spec 做规则核对，不生成 pptx
   （其 self-test 明说 python-pptx 不可用、只校验 specs）。
   zhouxi 版是「叙事编译 + 文件自证」：Agent 写一个扁平叙事脚本，
   编译器真生成 .pptx 模板与成稿，再重读 pptx 的 XML 抽取版式
   属性逐项对账——被审计的是文件本身，不是自报的 spec。
2. **代码结构**：二号线单脚本 `check_adaptation.py`（模板 spec +
   deck spec → 合规报告，exit 0/1/2）。zhouxi 版单脚本
   `deckforge.py` 三子命令 auto/build/verify，内含 OOXML 写出器
   （presentation/master/layout/theme/slides/notes/media）、stdlib
   PNG 生成器、扁平脚本解析器、XML 审计器与误指目录 guard；
   `--auto` 先写契约齐全的临时产物集，Agent 只填一个扁平文件。
3. **示例数据**：二号线用 "Institute Seminar Template 2026" 与
   合规/违规两份 deck spec。zhouxi 版用钙钛矿太阳能电池湿度稳定性
   论文（sample/paper.md，含 21.4%→12.1%、19.8% vs 9.6% 等真实
   数字链），模板为 Materials Institute 组会模板（16:9、页脚
   "Materials Institute Group Meeting"、Fig. N. 图注）。

## Run 1 — auto 全流程（干净目录）

命令：`python3 scripts/deckforge.py auto --case sample/case.json --task sample/task.md --input-dir <input> --out <out> --work <work>`

真实输出：`slides=7 audit_checks=55 fails=0 status=completed`，exit 0。
产物：deck.pptx（39 个部件，zipfile testzip=None）、template.pptx
（2 页模板：标题版式 + 内容+图版式）、result.json（case_id=
sample-ppt-001，契约字段齐全）、evidence_map.json（7 页逐页定位）、
compliance_audit.md（55 项检查全 pass）、speaker_notes.md。
审计覆盖：16:9 几何、逐页标题字号、Body 字号下限、主题字体、
页脚、页码、溢出估算、图宽高比、图注格式/字号、图编号连续、
每页备注 Source 定位、zip 完整性。

## Run 2 — verify 复跑

`verify` 同参数复跑：exit 0，55/55 pass。pptx 可由 zipfile 打开，
slide XML 含真实字号（sz=2800/1800/1200）与主题字体。

## Run 3 — 埋的格式违规被抓

把 deck.pptx 第 4 页 XML 篡改：Body 首个字号 18pt→9pt、图注
"Fig. 1."→"Figure one -"。审计真实输出两条 fail：
`body_floor S04 body_sizes=[9.0, 18.0, 18.0]`、
`caption_format S04 caption=Figure one - Main result trend…`。
其余 53 项仍 pass——违规定位到页、定位到项。

## Run 4 — 误指输入目录 guard

以不存在的 input-dir 对已有 completed 产物重跑 auto：打印
`GUARD: input dir empty/wrong; keeping existing good result`，
exit 0，原 result.json 未被覆盖（status 仍 completed）。

## 修复记录

1. body_floor 初版把图注 12pt 误计入正文下限导致误报；改为只查
   Body 形状内的字号后 55/55 通过。
2. caption_format 初版读编译期元数据而非文件；改为从 slide XML
   的 Caption 形状抽取图注文本核对，篡改图注即被抓（Run 3）。

## Limits

- 溢出为按框宽/字号的保守行数估算，最终以渲染为准；无渲染器时
  PDF 对比标待办，XML 审计为记录在案的替代。
- 图以源数据重绘的条形 PNG 呈现（真实部件、等比放置）；源材料
  给原图文件时应在扁平文件 FIG 行注明来源并替换 values。

## 验收修复（2026-12-09，协调员复测）

- 缺陷：guard 原要求旧 case_id 与当前 case_id 相等才拒绝覆盖；输入目录为空（case.json 缺失）时当前 case_id=unknown-case，guard 未触发，好产物被覆盖（slides 7→6）。
- 修复：无有效输入（case 缺失/不可解析或输入目录无文件）且 out 有既有好结果（status completed/partial、case_id 非 unknown）时一律拒绝覆盖，打印 GUARD、exit 0、文件不动。
- 复测：正常 auto（slides=7, audit_checks=55, fails=0）→ 空目录 auto 打印 GUARD、exit 0、deck.pptx 与 result.json md5 不变 → verify exit 0。
