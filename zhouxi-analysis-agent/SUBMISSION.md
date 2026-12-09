# SUBMISSION — Event-Sourced Analysis Notebook（#38 多步骤数据分析 Agent，zhouxi 补提）

## 好任务

科研人员交给 Agent 的真实任务不是一道干净编程题，而是一批原始表格加一句需求：缺失和重复怎么处理、分组有没有差异、图该怎么画、最后能不能给一份能进组会材料的说明。现有 Agent 在这条链上常见五类失败：任务边界不清、输入输出不固定、过程不可复核、关键证据缺失（清洗掉多少行、按什么规则筛的说不清）、失败后无法定位或恢复只能重来。本作品把导入→清洗→分析→可视化→报告做成一条可复跑、可核验的多步骤编排，直接对着这五类失败。

## 好作品

一个可被 Agent 调用的 Skill（`SKILL.md` + 5 个 Python 标准库模块），核心是**事件溯源分析笔记本 + DAG 计划执行 + 分支恢复**：

- **一条绝对路径命令跑完整管线**：`notebook_runner.py --auto` 声明 DAG 计划为首个事件后执行 17 个节点（导入、字典、字段对齐/连接、清洗、剖析、描述、前提核查、组间比较、相关、回归、分类、时间趋势、图表、敏感性、结论、任务覆盖、报告），不依赖 shell 变量，`init` 即产出契约齐全的真实分析而非空壳。运行前先预检输入：误指 `--input-dir`/`--case` 时守卫拒绝覆盖既有交付物（exit 3、零改动），无旧产物时则交付诚实 partial 而非崩溃。
- **事件溯源**：每一步的开始/完成/失败/恢复都写成 SHA-256 哈希链事件（运行时写入 `work/events.jsonl`，摘要在 `result.json` 的 `event_log` 字段）；每条结论带 `traceability.event_seqs` 指向产生它的事件与源行，报告与 `result.json` 是从 artifacts 投影组装的，事后改数字会被 `verify` 的哈希链与复算检查抓住。包根目录的 `trace-zhouxi-analysis-agent.jsonl` 是建包 trace（读题对照、设计、写模块、自测与恢复实测的建包轨迹），与运行时事件链是两回事。
- **DAG 分支恢复**：节点声明依赖与完成标准；失败自动走恢复分支（编码 latin-1 重读、秩检验兜底、多预测回归失败退化为单预测稳健回归、图表失败交付数据表），失败节点只阻断其下游并记 `not_computable` 及原因，每个分析问题都有结论、无待定桶。
- **统计纪律**：清洗守恒逐表成立（精确重复删、IQR/范围异常只标记、缺失保留并披露）；正态启发式 + Brown-Forsythe + MDE 测量后选检验族；组间 Holm 校正、相关 BH 校正；回归 OLS/岭 CV 选模 + VIF/Cook/Breusch-Pagan/log 变换诊断；分类分层 CV + 泄漏守卫；时间趋势年份只取自日期列并记录出处；非显著结论一律写“未检测到”而非“无效应”。
- **输入输出**：输入 `/input/case.json` + `task.md` + 数据文件（CSV/TSV/TXT/XLSX/SQLite/JSON，GB18030 回退）；输出 `/app/output/result.json`（`case_id` + 全部 `output_contract` 字段派生填充，中英文字段名最长别名边界匹配）、`report.md`（逐条直接答案开头）、`artifacts/` 全套证据。Agent 只需可选填写一个扁平文件 `/app/work/agent_notes.json`（分组/目标覆盖或诚实补字段），`build` 组装并打印 `MISSING`，`verify` 独立复算把关。
- **适用条件**：表格/SQLite 型科研数据多步骤分析（组织方 3 个固定案例 Concrete/Iris/Wine 形态均已在自测覆盖）；不适用：需要领域专属模型或因果识别的任务（驱动会诚实记 partial 并给出已算部分）。

## 好效果

自测（`samples/selftest.py`，合成真值案例，全部 PASS）给出的对照证据：

- **相对朴素分析的增益可核验**：Wine 形数据上 BH 校正把原始显著对 4 个压到 2 个、真对保留；Concrete 形数据上 VIF 标出 slag/ash 共线性（>1000）、log(age) 筛选改善 CV RMSE；温室样例中回归 R² 在排除异常口径下 0.265→0.686 被敏感性检查标为脆弱并披露，而不是只报一个数字。
- **失败恢复实证**：宽表（14 行 × 12 预测变量）多预测回归必然失败，DAG 自动恢复为单预测回归（R²=0.994），失败与恢复事件均入日志，整条链不中断。
- **防错实证**：子串陷阱（`response` vs `response_time`）精确匹配不串列；空表交付 honest partial；篡改清洗表后 `verify` 精确 FAIL；同输入重跑 `result.json` 字节一致。v2 修复轮新增实证（自测 T12–T20）：空输入不再崩溃、误指目录被守卫拦截且旧产物字节不变、改 `result.json` 结论数字或用空事件链都会被 `verify` 抓住、XLSX 稀疏单元格不再错位、有/无二值分组与中文日期正确解析、任务点名的相关对必被直接回答、60k 行大数据 44 秒完成（修复两处 O(n²) 与 kNN 子样本上限）、每张图都有 PNG 预览。验收后小修复（自测 T21–T24）：`verify` 新增交叉核对——`result.json` 内嵌的组间/相关统计副本须与 artifact 文件逐项一致，且 artifact 统计须从交付清洗表重算（r/p/BH q 与组间 p/效应量/Holm，容差 1e-3），只改一份副本或两份一致改动都会被抓住，畸形结构干净 FAIL 不抛 traceback。
v3 迭代（自测 T25–T32）针对回放环境的真实形态加固：输入目录混入旧产物（旧 result.json、artifacts/cleaned_*.csv、旧 report.md）时隔离为 prior_product、绝不当数据，旧清洗表不再抢 fact 表、旧报告不再污染数据字典；跨表连接支持同义词键名（sample_id=SampleID=样本编号）与数值键规范化（001=1），fact 表按测量列/点名列/行数评分；多组比较新增两两事后比较（Holm 校正）直接回答「哪几组有差异」，Mann-Whitney 给 Hodges-Lehmann 估计与 CI，回归系数带 CI 与标准化 β，趋势加 Spearman 单调检验，图表补任务点名对散点；单位后缀数值（12.3 kg）、分号小数逗号、列式 JSON、YYYYMMDD 日期正确解析；中文契约字段（清洗规则/缺失值处理/代码/数据来源等）与 required_fields 等契约键变体全覆盖；verify 重算在 XLSX 空格标签等形态下不再误报，verify 失败时交付物自动降为 partial 并披露失败项。

- 与基础 Agent 的平台对照由组织方固定案例运行产生，本包不自报对照分数；上述自测是可复跑的增益证据（运行 `python3 samples/selftest.py`）。

## GitHub 公开链接（+5）

https://github.com/saurbhasinghk/bohrium-december-skills/tree/main/zhouxi-analysis-agent

（仓库目录 `zhouxi-analysis-agent` 即本提交包内容；`GITHUB_URL.txt` 第一行同此链接。）
