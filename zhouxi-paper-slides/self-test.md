# Self-test — zhouxi-paper-slides

以下数字均为本机真实运行输出（Python 3.12，LibreOffice 24.2 在 PATH，python-pptx 未安装——走手写 OOXML 标准库路线）。示例论文为合成 RCT 节选（`sample/input/materials/paper.md`，已标注 synthetic），不是正式案例答案。二进制产物（deck.pptx / deck.pdf）按提交包文本规则移除，用 SKILL.md 主路径命令可再生；`sample/outputs/build_report.json` 保留 pptx 哈希 a5e09dc405e52122…。

## 与二号线 paper-to-slides 的三处不同

1. **核心方法/切入角度不同**：二号线是"事实库先行 + 按论证权重分配页数 + 断言标题"；本包是**听众问题阶梯倒推**——先定听众会问的 8 个问题，每页只回答一个问题，页标题即答案；且把**阴性结果强制成页**作为方法核心（账本自动识别 p>0.05/无统计学意义，规划器必出阴性页，对账检查"阴性值被写成显著发现"），二号线无此机制。
2. **代码结构不同**：二号线是单脚本 `build_deck.py`（inspect/validate/build 三合一，模板注入）；本包是**五模块管线**——`ledger.py`（账本抽取）→ `qladder.py`（问题阶梯规划/auto 填充）→ `render_pptx.py`（手写 OOXML）→ `reconcile.py`（回读 pptx 对账）→ `slides.py`（auto/build/verify/run 入口，staging 组装后替换产物，误指输入目录不覆盖好产物）。验证方式也不同：二号线在生成前校验 spec；本包在生成后**回读 pptx 文本**与账本逐项对账。
3. **示例数据不同**：二号线示例是光催化 ZnO–g-C3N4（87.3% 去除率）；本包示例是临床 RCT（运动干预与 2 型糖尿病 HbA1c，248 例，主要终点差异 0.54%、p=0.003，阴性结局空腹血糖 p=0.41），领域、数字、图/表结构与缺陷埋点均不同。

## 账本抽取（真实输出）

`auto` 从合成论文抽出账本：15 条记录（quantity 12、negative 2、limitation 1），图 2（Fig. 1/2）、表 2（Table 1/2）。阴性条目 E011（空腹血糖差异 0.21 mmol/L，p=0.41，无统计学意义）与 E015（结论句"未见显著改善"）均标 must_include；主要终点 E008（0.62%/0.08%/差异 0.54%，p=0.003）标 must_include。每条记录带 kind 与 verdict，无待定桶。

## auto 临时产物与精修产物

- `auto`（零精修）：7 页，reconcile PASS 10/10，status=completed，契约字段 editable_presentation / evidence_mapping / render_record 齐全，case_id=sample-rct-001。
- 精修 `sample/work/fill.json` 后 `build`：**8 页**（预算 10 页内），证据映射 22 行，LibreOffice 渲染 PDF 成功（pdfinfo 页数与页数一致），`verify` 输出 10 项全 PASS：pptx_openable（zip testzip 通过、41 个部件 XML 全解析）、slide_budget 8/10、numbers_match_ledger、figure_refs_resolve、figure_source_captions、slide_titles_and_evidence、notes_present_not_repeated、negative_results_preserved（2 条阴性结果带非显著措辞）、must_include_quantities、negative_strength_honest。verify 退出码 0。

## 故意埋漂移被抓（真实输出）

把精修 fill 中"下降 0.62%"改成"下降 0.26%"后 build：打印 `MISSING: reconcile numbers_match_ledger: slide 4 Body: number 0.26% not in ledger`，status=partial，build 退出码 0（result.json 已写出）；随后 verify 输出 `FAIL numbers_match_ledger`，verdict=FAIL（9 pass / 1 fail），退出码 1。漂移数字被回读对账抓获，未被静默放行。

## 误指输入目录保护（真实输出）

对已有好产物目录以空输入目录运行 build：输出 `ABORT: case file not found … existing outputs preserved`，退出码 0；事后 `sha256sum -c` 核对 deck.pptx 与 result.json 哈希均 OK，好产物未被覆盖。

## 干净目录复跑（模拟评测布局）

把脚本复制到独立目录模拟 `/skills/weekly-skill`、输入模拟 `/input`，一条 `run` 命令（显式 --case/--task/--input-dir/--out/--work）跑通：7 页、reconcile PASS 10/10、result.json 含 case_id 与全部契约字段、pptx zip 校验通过、LibreOffice PDF 7 页。

## 自测中发现并修复的两个真缺陷

1. 中文分句正则要求句号后有空白，导致整段合并、阴性误吞主要终点——改为中文标点后可零空白切分，并把局限判定改为"章节+措辞"双信号（"单中心"不再单独触发局限）。
2. 阴性强度检查初版按"阴性条目任意数字出现在页上"判定，通用数字（12 周、2 型）造成大面积误报——改为逐要点检查：同一要点内出现阴性特征值且使用"显著降低/改善"类阳性措辞才判 FAIL。

## 诚实边界

- 图表以"编号+图注要点+来源标注"引用框呈现，未嵌入论文原图（示例无图片资产）；有图片资产时可替换为真图，来源行与对账规则不变。证据映射保留原文定位供复核。
- 数字对账是"值+单位 ∈ 账本"级：能抓改写与漂移，抓不住"真数字挂错主张"——靠证据映射逐页人工复核与讲稿预答兜底。
- 模板套用：本版用手写 OOXML 母版；单位模板的母版注入未在本包实现，SKILL.md 已写明降级与记录方式。
