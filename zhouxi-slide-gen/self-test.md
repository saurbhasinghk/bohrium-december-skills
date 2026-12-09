# Self-Test — zhouxi-slide-gen (#50 学术 PPT 生成与编辑, zhouxi 补提)

All outputs below are real runs of `scripts/slideforge.py` (Python
stdlib only; `python3 -c "import pptx"` fails in this build
environment, so the .pptx is produced by slideforge's hand-written
OOXML writer and re-read with zipfile + ElementTree). Sample
materials are constructed for this test and labelled as samples;
they are not formal case results.

## 与二号线包（slide-generation）的三处不同

1. **核心方法/切入角度不同**：二号线是「先写 deck-spec.json 规格、
   再用校验器验规格」（spec-first，pptx 组装依赖运行时工具且未实测）。
   本包是「台账驱动 + 回读证明」：材料先被挖成扁平证据台账，台账
   编译成真实 .pptx，校验对象是交付文件本身——verify 把 pptx 的
   XML 部件重新解析，逐页比对标题/要点/图注并核对每个数字是否
   逐字存在于源材料。编辑走台账 OP 行（增删页/改标题/换要点/
   改图注）+ 回滚副本 + 逐页 diff，二号线只有 spec 层面的 diff。
2. **代码结构不同**：二号线是 `scripts/deck_check.py`（校验器）
   + `templates/deck-spec.template.json`（规格模板），生成侧靠
   Agent 按 SKILL.md 手工组装。本包是单文件 `scripts/slideforge.py`
   （862 行）内含 OOXML 写出器、OOXML 回读器、台账挖掘、编辑引擎、
   SVG 预览渲染与契约组装，子命令 `--auto / build / edit / verify /
   diff`；无 templates 目录，模板以台账 TEMPLATE 行声明。
3. **示例数据不同**：二号线样例是光催化论文的 4 页 deck（干净版/
   缺陷版/编辑前后 JSON）。本包样例是钙钛矿太阳能电池界面钝化
   （`samples/input/materials/paper.txt` + `table1.csv`，效率
   21.6%→24.8%、1000 小时保持率 92.4% 等），流程为 auto 挖台账 →
   精修台账（6 keep + 1 backup + 1 drop）→ build 7 页 → OP 编辑
   （删备查页、改标题、插入机理页）→ 埋数字漂移被抓。

## 真实运行记录

### 1. --auto（挖台账 + 临时完整产物）

```
ledger mined -> /tmp/sf-test/work/ledger.txt
deck -> /tmp/sf-test/out/deck.pptx (7 slides), verify=PASS
result.json written; edit work/ledger.txt then run build to refine.
exit=0
```

产物齐全：deck.pptx、previews/slide-01..07.svg、evidence_map.md/.json、
speaker_notes.md、change_log.md、deck_check_report.json、result.json。
result.json 含 case_id `sample-ppt-50-zhouxi` 与 output_contract 三个
逐字字段（可编辑演示文件 / 页级证据映射 / 渲染与版本记录）。

### 2. 精修台账 build + verify（生成页数与回读结论）

精修台账 `samples/ledger-refined.txt`：8 行，verdict 为 6 keep +
1 backup + 1 drop（每行有结论，drop 行记录在证据映射中）。

```
deck -> /tmp/sf-test/out/deck.pptx (7 slides), verify=PASS
build exit=0
VERIFY PASS
verify exit=0
zip ok, bad= None parts= 39
```

生成 7 页（6 正稿 + 1 备查），角色序列
title/method/result/result/result/limits/closing；pptx 共 39 个
OOXML 部件，zipfile testzip 无损坏，全部 XML 可解析。回读逐页
核对：标题/要点/图注与台账逐字一致、备注非空、页上数字
（24.8%、25.3%、92.4%、61.7%、986 ns 等）全部逐字见于
paper.txt/table1.csv。对比度 #1A1A1A on #FFFFFF = 17.4:1。
报告见 `samples/verify-report-pass.json`。

### 3. 编辑半程（增删页/改标题 + 编辑前后 diff）

在台账追加 OP 行（`samples/ledger-with-edit-ops.txt`）：删第 7 页
备查、改第 3 页标题、在第 4 页后插入机理页。edit 先把原稿存入
`work/rollback/deck-before-edit.pptx`，应用后回读两版：

```
delete_slide 7: removed '缺陷态密度下降（备查）'
retitle 3: '平均效率由 21.6% 提升至 24.8%' -> '钝化后平均效率 24.8%，最高 25.3%'
add_slide after 4: inserted '稳定性差距来自缺陷抑制' at position 5
slides: 7 -> 7
removed title: 平均效率由 21.6% 提升至 24.8%
removed title: 缺陷态密度下降（备查）
added title: 钝化后平均效率 24.8%，最高 25.3%
added title: 稳定性差距来自缺陷抑制
edited deck -> /tmp/sf-test/out/deck.pptx, verify=PASS
```

编辑后 verify 仍 PASS（新页数字 412/986 逐字见于材料）。diff 明细
见 `samples/edit-diff.json`。OP 按书写顺序应用、页码指应用当刻
页序——先删后插避免了删错页，顺序语义在 SKILL.md 中写明。

### 4. 埋的数字漂移被抓（证据）

把精修台账中两处 `92.4%` 改成材料中不存在的 `95.0%` 后 build
（exit 0，result.json 照写）再 verify：

```
deck -> /tmp/sf-drift/out/deck.pptx (7 slides), verify=FAIL
  "slide 4: number '95.0%' not found verbatim in source materials (drift)",
  "slide 6: number '95.0%' not found verbatim in source materials (drift)"
VERIFY FAIL
drift verify real exit=1
```

漂移在回读阶段被抓（校验的是 pptx 里的实际文本），且只有
verify 非零退出。报告见 `samples/verify-report-drift.json`。

### 5. 误指输入目录守卫

对已有好产物的 out 目录以空输入目录跑 --auto：

```
GUARD: input dir yielded no materials but a good deck.pptx already exists in --out; refusing to overwrite it. Check --input-dir.
guard exit=0
```

运行前后 deck.pptx 的 md5 不变（9a6c63e35115600c884408af86f9dd20）。

## 最小调用示例

```bash
python3 scripts/slideforge.py --auto --case samples/input/case.json --task samples/input/task.md --input-dir samples/input --out /tmp/out --work /tmp/work
cp samples/ledger-refined.txt /tmp/work/ledger.txt
python3 scripts/slideforge.py build --case samples/input/case.json --task samples/input/task.md --input-dir samples/input --out /tmp/out --work /tmp/work
python3 scripts/slideforge.py verify --case samples/input/case.json --task samples/input/task.md --input-dir samples/input --out /tmp/out --work /tmp/work
```

## 已知限制（明说，不隐藏）

- pptx 由手写 OOXML 生成：单一空白版式 + 命名形状（Title/Body/
  Caption/Footer），不继承外部模板 deck 的母版；给了模板时需按
  SKILL.md 先盘点再决定沿用方式。编辑为页模型级重写（文本/图注/
  备注保留，母版由 slideforge 重新生成），原稿保留为回滚点。
- 预览为 slideforge 渲染的 SVG；PDF 导出依赖运行时渲染器
  （LibreOffice/PowerPoint），本环境无渲染器，未冒充已导出——
  渲染记录中明说。
- 数字防漂移按 token 逐字匹配源材料：能抓抄错/取整/编造，
  但「数字对、挂错主张」仍需 Agent 对照 evidence_map 复核。
- auto 挖台账是启发式骨架（证据句分组），断言标题与取舍由
  Agent 在台账上完成；骨架阶段产物已契约齐全但标题为占位文案。
