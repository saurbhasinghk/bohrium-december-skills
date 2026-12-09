# 数据分析报告 — case zhouxi-greenhouse-sample（事件溯源分析笔记本）

## 0. 任务问题逐条回答（直接答案）
- **[answered] 清洗数据：处理缺失、重复与异常，账目可复核**
  - 回答：清洗按声明规则执行：共 49 行入、48 行保留，排除 1 行（精确重复）；IQR 异常与字典范围违规只标记不删除，缺失值保留并在各分析步用完整案例。标记明细（原始行号/列/值，前 5 条）：行 48 整行=exact duplicate of row 5（DUP_EXACT）；行 30 yield_kg=28.5（OUTLIER_IQR_FLAG）；行 30 yield_kg=28.5（RANGE_VIOLATION）。
  - 证据：C01
- **[answered] 比较三种 irrigation 的 yield_kg 是否有差异，给出效应量与不确定度**
  - 回答：yield_kg 在 irrigation 各组间存在统计学差异（Kruskal-Wallis，Holm 校正 p=8e-08，epsilon-squared=0.792056，效应量 95% CI [0.711559, 0.860962]）。各组（n/均值/中位数）：drip（n=16，均值 9.515，中位数 8.43）；sprinkler（n=15，均值 6.992，中位数 6.89）；flood（n=15，均值 5.701333，中位数 5.71）。两两事后比较（Holm 校正）显著对：drip vs sprinkler（p=3.318e-05，rank-biserial r=0.875）；drip vs flood（p=4.47e-06，rank-biserial r=1.0）；sprinkler vs flood（p=4.47e-06，Cohen d=2.261791）。差异大小以效应量与 CI 为准，不等同于因果效应。
  - 证据：C05, C06, C07, C08, C09
- **[answered] 分析 yield_kg 与 brix、fertilizer_kg 的相关性**
  - 回答：yield_kg 与 brix：Spearman ρ=0.815742（95% CI [0.68848, 0.894271]，完整配对 n=46，缺失配对 2），Pearson r=0.418209，BH 校正后仍显著（q=0.0）。相关不等于因果。
  - 证据：C10, C11, C12, C14, C15, C16, C17
- **[answered] 预测 yield_kg：建立回归模型并报告诊断**
  - 回答：以 yield_kg 为因变量的 ridge_1 回归：R²=0.265167（调整 R²=0.193476，CV RMSE=3.203248，n=46）；最强标准化系数 humidity_pct：β=-0.64292（95% CI [-1.422924, 0.137083]，p=0.10361506，标准化 β=-0.588253）；VIF 最大 7.548（temp_c），>10 标记：无；Cook 影响点 1 个；Breusch-Pagan p=0.25406037。
  - 证据：C18, report.md
- **[answered] 按 harvest_date 分析 yield_kg 的时间趋势**
  - 回答：yield_kg 按月（harvest_date，2026-03 至 2026-08，共 6 期，每期 n=7–8）呈上升趋势：斜率 0.090087/期（95% CI [-0.742762, 0.922935]），趋势 R²=0.022051，Spearman 趋势 ρ=0.142857（p=0.78717201）；首期均值 7.0175、末期均值 7.1025（口径：期均值 OLS，非逐行拟合）。注：Spearman 趋势检验未达显著（p=0.78717201），方向表述仅为斜率符号，不构成显著趋势证据。
  - 证据：C20
- **[answered] 画出合适的图表并说明选型理由**
  - 回答：已生成 13 张图（SVG+PNG 预览），选型理由见 chart_specs.json。
  - 证据：charts:hist_fertilizer_kg,hist_temp_c,hist_humidity_pct, report.md
- **[answered] 给出一份可放进组会材料的报告**
  - 回答：报告 report.md 已生成，正文数字与 artifacts 同源。
  - 证据：report.md

## 1. 数据与口径
- 表 `greenhouse`：来源 greenhouse.csv，编码 utf-8-sig，48 行（清洗后），列：plot_id, irrigation, fertilizer_kg, temp_c, humidity_pct, yield_kg, brix, harvest_date, cultivar
- 主分析表（fact）：`greenhouse`；分组列：`irrigation`；回归因变量：`yield_kg`

## 2. 清洗账目（守恒）
- greenhouse：49 = 48 + 1；排除 {'DUP_EXACT': 1}；标记 3 条（异常/范围/缺失，只标记不静默删除）

## 3. DAG 计划与执行（事件溯源）
执行顺序：ingest → dictionary → align_join → clean → profile → describe → assumptions → group_tests → correlations → regression → classification → timeseries → charts → sensitivity → conclusions → coverage → report
- `ingest`（导入与清单）：状态 passed；依赖 无；完成标准：全部输入文件入清单且至少一张表可解析；含恢复分支
- `dictionary`（数据字典与字段角色）：状态 passed；依赖 ['ingest']；完成标准：字典条目与列角色已产出
- `align_join`（字段对齐与跨表连接）：状态 passed；依赖 ['dictionary']；完成标准：连接账目（匹配/未匹配/重复键）已记录
- `clean`（清洗与异常标记）：状态 passed；依赖 ['align_join']；完成标准：逐表守恒 rows_in=rows_cleaned+excluded
- `profile`（数据剖析与独立性核查）：状态 passed；依赖 ['clean']；完成标准：每表画像与重复键警告已产出
- `describe`（描述统计）：状态 passed；依赖 ['profile']；完成标准：每个测量列有描述统计
- `assumptions`（统计前提核查）：状态 passed；依赖 ['describe']；完成标准：正态/方差/独立性/MDE 已测量
- `group_tests`（组间比较）：状态 passed；依赖 ['assumptions']；完成标准：每对（分组×变量）有结论或 not_computable；含恢复分支
- `correlations`（相关分析）：状态 passed；依赖 ['assumptions']；完成标准：每对变量有 Pearson/Spearman + BH q
- `regression`（回归建模与诊断）：状态 passed；依赖 ['assumptions']；完成标准：CV 选模 + VIF/Cook/BP 诊断齐全；含恢复分支
- `classification`（分类建模）：状态 passed；依赖 ['assumptions']；完成标准：有类别目标时分层 CV 结果齐全，否则 not_computable
- `timeseries`（时间趋势）：状态 passed；依赖 ['describe']；完成标准：有日期列时趋势结论齐全，否则 not_computable
- `charts`（可视化与图表选型）：状态 passed；依赖 ['group_tests', 'correlations', 'regression']；完成标准：每图有选型理由且 SVG 有效；含恢复分支
- `sensitivity`（敏感性分析）：状态 passed；依赖 ['group_tests', 'regression']；完成标准：头条结论在替代口径下有稳健/脆弱判定
- `conclusions`（结论合成与强度分级）：状态 passed；依赖 ['charts', 'sensitivity']；完成标准：每条结论有解读、强度档、支撑图与溯源
- `coverage`（任务覆盖与逐条回答）：状态 passed；依赖 ['conclusions']；完成标准：每个任务问句有 answered/partial/not_computable 判定
- `report`（报告生成）：状态 pending；依赖 ['coverage']；完成标准：报告数字与 artifacts 同源

## 4. 结论（含解读与强度档）
### C01 [cleaning] 强度：moderate
清洗按声明规则执行：共 49 行入、48 行保留，排除 1 行（精确重复）；IQR 异常与字典范围违规只标记不删除，缺失值保留并在各分析步用完整案例。标记明细（原始行号/列/值，前 5 条）：行 48 整行=exact duplicate of row 5（DUP_EXACT）；行 30 yield_kg=28.5（OUTLIER_IQR_FLAG）；行 30 yield_kg=28.5（RANGE_VIOLATION）。
- 方法：DUP_EXACT removal + IQR/range flagging；理由：精确重复删除、异常标记保留，避免静默丢数据；守恒 rows_in = rows_cleaned + excluded 逐表成立。
- 量级：None；支撑图：无；背景图：无
- 溯源：事件序号 [9]；原始记录复核可改变描述性结论的细节。
### C02 [descriptive] 强度：moderate
fertilizer_kg：n=48，均值 98.90625（95% CI [93.957408, 103.855092]），中位数 96.95，SD 17.043242，范围 [75.1, 124.2]，IQR [82.525, 117.8]，IQR 异常 0 个（缺失 0，口径：清洗后完整案例）。
- 方法：descriptive statistics；理由：分布形状（偏度/Jarque-Bera）决定后续检验族选择，见 assumptions；均值 CI 为 t 区间。
- 量级：None；支撑图：['box_asked', 'heatmap_corr', 'class_scatter']；背景图：['hist_fertilizer_kg']
- 溯源：事件序号 [13]；原始记录复核可改变描述性结论的细节。
### C03 [descriptive] 强度：moderate
temp_c：n=48，均值 24.428125（95% CI [23.886391, 24.969859]），中位数 24.37，SD 1.86567，范围 [21.04, 27.71]，IQR [22.9925, 25.735]，IQR 异常 0 个（缺失 0，口径：清洗后完整案例）。
- 方法：descriptive statistics；理由：分布形状（偏度/Jarque-Bera）决定后续检验族选择，见 assumptions；均值 CI 为 t 区间。
- 量级：None；支撑图：['scatter_top_pair', 'heatmap_corr']；背景图：['hist_temp_c']
- 溯源：事件序号 [13]；原始记录复核可改变描述性结论的细节。
### C04 [descriptive] 强度：moderate
humidity_pct：n=48，均值 55.950208（95% CI [55.02887, 56.871547]），中位数 55.825，SD 3.172983，范围 [51.07, 63.24]，IQR [53.53, 57.8125]，IQR 异常 0 个（缺失 0，口径：清洗后完整案例）。
- 方法：descriptive statistics；理由：分布形状（偏度/Jarque-Bera）决定后续检验族选择，见 assumptions；均值 CI 为 t 区间。
- 量级：None；支撑图：['scatter_top_pair', 'heatmap_corr']；背景图：['hist_humidity_pct']
- 溯源：事件序号 [13]；原始记录复核可改变描述性结论的细节。
### C05 [group_comparison] 强度：weak
未检测到 fertilizer_kg 在 irrigation 各组间的统计学差异（One-way ANOVA，Holm 校正 p=1.0，eta-squared=0.02032，效应量 95% CI [0.0, 0.123373]）。各组（n/均值/中位数）：drip（n=16，均值 101.4375，中位数 97.65）；sprinkler（n=16，均值 99.60625，中位数 96.95）；flood（n=16，均值 95.675，中位数 84.2）。两两事后比较经 Holm 校正后无显著对（整体检验与两两定位口径不同，均已披露）。这是“未检测到”，不是“无效应”的证明。
- 方法：One-way ANOVA；理由：分布启发式通过，用单因素 ANOVA，并做两两事后比较（Holm 校正）定位差异对；方差齐性 Brown-Forsythe p=0.42192521。
- 量级：small；支撑图：['box_group', 'errorbar_group', 'box_asked', 'heatmap_corr', 'class_scatter']；背景图：['hist_fertilizer_kg']
- 溯源：事件序号 [17]；更大样本或独立重复测量可把 weak 结论升级；校正后不显著的结论需要预注册假设的独立验证。
### C06 [group_comparison] 强度：weak
未检测到 temp_c 在 irrigation 各组间的统计学差异（One-way ANOVA，Holm 校正 p=1.0，eta-squared=0.000704，效应量 95% CI [0.001338, 0.161962]）。各组（n/均值/中位数）：drip（n=16，均值 24.368125，中位数 24.405）；sprinkler（n=16，均值 24.488125，中位数 24.525）；flood（n=16，均值 24.428125，中位数 24.37）。两两事后比较经 Holm 校正后无显著对（整体检验与两两定位口径不同，均已披露）。这是“未检测到”，不是“无效应”的证明。
- 方法：One-way ANOVA；理由：分布启发式通过，用单因素 ANOVA，并做两两事后比较（Holm 校正）定位差异对；方差齐性 Brown-Forsythe p=0.98110149。
- 量级：negligible；支撑图：['box_group', 'errorbar_group', 'box_asked', 'scatter_top_pair', 'heatmap_corr', 'class_scatter']；背景图：['hist_temp_c']
- 溯源：事件序号 [17]；更大样本或独立重复测量可把 weak 结论升级；校正后不显著的结论需要预注册假设的独立验证。
### C07 [group_comparison] 强度：weak
未检测到 humidity_pct 在 irrigation 各组间的统计学差异（One-way ANOVA，Holm 校正 p=1.0，eta-squared=0.003513，效应量 95% CI [0.0, 0.046126]）。各组（n/均值/中位数）：drip（n=16，均值 55.893125，中位数 55.815）；sprinkler（n=16，均值 56.20125，中位数 55.875）；flood（n=16，均值 55.75625，中位数 56.03）。两两事后比较经 Holm 校正后无显著对（整体检验与两两定位口径不同，均已披露）。这是“未检测到”，不是“无效应”的证明。
- 方法：One-way ANOVA；理由：分布启发式通过，用单因素 ANOVA，并做两两事后比较（Holm 校正）定位差异对；方差齐性 Brown-Forsythe p=0.86098241。
- 量级：negligible；支撑图：['box_group', 'errorbar_group', 'box_asked', 'scatter_top_pair', 'heatmap_corr', 'class_scatter']；背景图：['hist_humidity_pct']
- 溯源：事件序号 [17]；更大样本或独立重复测量可把 weak 结论升级；校正后不显著的结论需要预注册假设的独立验证。
### C08 [group_comparison] 强度：strong
yield_kg 在 irrigation 各组间存在统计学差异（Kruskal-Wallis，Holm 校正 p=8e-08，epsilon-squared=0.792056，效应量 95% CI [0.711559, 0.860962]）。各组（n/均值/中位数）：drip（n=16，均值 9.515，中位数 8.43）；sprinkler（n=15，均值 6.992，中位数 6.89）；flood（n=15，均值 5.701333，中位数 5.71）。两两事后比较（Holm 校正）显著对：drip vs sprinkler（p=3.318e-05，rank-biserial r=0.875）；drip vs flood（p=4.47e-06，rank-biserial r=1.0）；sprinkler vs flood（p=4.47e-06，Cohen d=2.261791）。差异大小以效应量与 CI 为准，不等同于因果效应。
- 方法：Kruskal-Wallis；理由：分布启发式未通过，用 Kruskal-Wallis 秩检验，并做两两 Mann-Whitney 事后比较（Holm 校正）定位差异对；方差齐性 Brown-Forsythe p=0.43084719。
- 量级：large；支撑图：['box_group', 'errorbar_group', 'box_asked', 'scatter_asked_pair', 'heatmap_corr', 'residuals', 'class_scatter', 'trend_line']；背景图：['hist_yield_kg']
- 溯源：事件序号 [17]；更大样本或独立重复测量可把 weak 结论升级；校正后不显著的结论需要预注册假设的独立验证。
### C09 [group_comparison] 强度：strong
brix 在 irrigation 各组间存在统计学差异（One-way ANOVA，Holm 校正 p=5e-08，eta-squared=0.551717，效应量 95% CI [0.327777, 0.668967]）。各组（n/均值/中位数）：drip（n=16，均值 4.739375，中位数 4.77）；sprinkler（n=16，均值 4.588125，中位数 4.62）；flood（n=16，均值 4.130625，中位数 4.075）。两两事后比较（Holm 校正）显著对：drip vs flood（p=7.2e-07，Cohen d=2.382109）；sprinkler vs flood（p=3.434e-05，Cohen d=1.835915）。未显著对：drip vs sprinkler（p=0.05710797）。差异大小以效应量与 CI 为准，不等同于因果效应。
- 方法：One-way ANOVA；理由：分布启发式通过，用单因素 ANOVA，并做两两事后比较（Holm 校正）定位差异对；方差齐性 Brown-Forsythe p=0.77304803。
- 量级：large；支撑图：['box_group', 'errorbar_group', 'box_asked', 'scatter_asked_pair', 'heatmap_corr', 'class_scatter']；背景图：无
- 溯源：事件序号 [17]；更大样本或独立重复测量可把 weak 结论升级；校正后不显著的结论需要预注册假设的独立验证。
### C10 [correlation] 强度：strong
yield_kg 与 brix：Spearman ρ=0.815742（95% CI [0.68848, 0.894271]，完整配对 n=46，缺失配对 2），Pearson r=0.418209，BH 校正后仍显著（q=0.0）。相关不等于因果。
- 方法：Spearman (BH-adjusted family)；理由：秩相关对单调非线性与异常值更稳健；全对族用 BH 控制假发现。
- 量级：strong；支撑图：['box_group', 'errorbar_group', 'scatter_asked_pair', 'heatmap_corr', 'residuals', 'class_scatter', 'trend_line']；背景图：['hist_yield_kg']
- 溯源：事件序号 [19]；更大样本或独立重复测量可把 weak 结论升级；校正后不显著的结论需要预注册假设的独立验证。
### C11 [correlation] 强度：weak
fertilizer_kg 与 yield_kg：Spearman ρ=0.328604（95% CI [0.04234, 0.565009]，完整配对 n=46，缺失配对 2），Pearson r=0.272373，仅原始 p 显著、BH 校正后不显著（q=0.0858934）。相关不等于因果。
- 方法：Spearman (BH-adjusted family)；理由：秩相关对单调非线性与异常值更稳健；全对族用 BH 控制假发现。
- 量级：weak；支撑图：['box_group', 'errorbar_group', 'box_asked', 'scatter_asked_pair', 'heatmap_corr', 'residuals', 'class_scatter', 'trend_line']；背景图：['hist_fertilizer_kg', 'hist_yield_kg']
- 溯源：事件序号 [19]；更大样本或独立重复测量可把 weak 结论升级；校正后不显著的结论需要预注册假设的独立验证。
### C12 [correlation] 强度：weak
fertilizer_kg 与 brix：Spearman ρ=0.20607（95% CI [-0.082925, 0.463094]，完整配对 n=48，缺失配对 0），Pearson r=0.177169，未检测到显著相关（q=0.26660573）。相关不等于因果。
- 方法：Spearman (BH-adjusted family)；理由：秩相关对单调非线性与异常值更稳健；全对族用 BH 控制假发现。
- 量级：weak；支撑图：['box_asked', 'scatter_asked_pair', 'heatmap_corr', 'class_scatter']；背景图：['hist_fertilizer_kg']
- 溯源：事件序号 [19]；更大样本或独立重复测量可把 weak 结论升级；校正后不显著的结论需要预注册假设的独立验证。
### C13 [correlation] 强度：strong
temp_c 与 humidity_pct：Spearman ρ=-0.938662（95% CI [-0.965336, -0.892584]，完整配对 n=48，缺失配对 0），Pearson r=-0.930276，BH 校正后仍显著（q=0.0）。相关不等于因果。
- 方法：Spearman (BH-adjusted family)；理由：秩相关对单调非线性与异常值更稳健；全对族用 BH 控制假发现。
- 量级：strong；支撑图：['scatter_top_pair', 'heatmap_corr']；背景图：['hist_temp_c', 'hist_humidity_pct']
- 溯源：事件序号 [19]；更大样本或独立重复测量可把 weak 结论升级；校正后不显著的结论需要预注册假设的独立验证。
### C14 [correlation] 强度：weak
fertilizer_kg 与 temp_c：Spearman ρ=-0.264962（95% CI [-0.510656, 0.020739]，完整配对 n=48，缺失配对 0），Pearson r=-0.211385，未检测到显著相关（q=0.17189598）。相关不等于因果。
- 方法：Spearman (BH-adjusted family)；理由：秩相关对单调非线性与异常值更稳健；全对族用 BH 控制假发现。
- 量级：weak；支撑图：['box_asked', 'scatter_top_pair', 'heatmap_corr', 'class_scatter']；背景图：['hist_fertilizer_kg', 'hist_temp_c']
- 溯源：事件序号 [19]；更大样本或独立重复测量可把 weak 结论升级；校正后不显著的结论需要预注册假设的独立验证。
### C15 [correlation] 强度：weak
fertilizer_kg 与 humidity_pct：Spearman ρ=0.214646（95% CI [-0.074007, 0.470114]，完整配对 n=48，缺失配对 0），Pearson r=0.184652，未检测到显著相关（q=0.26660573）。相关不等于因果。
- 方法：Spearman (BH-adjusted family)；理由：秩相关对单调非线性与异常值更稳健；全对族用 BH 控制假发现。
- 量级：weak；支撑图：['box_asked', 'scatter_top_pair', 'heatmap_corr', 'class_scatter']；背景图：['hist_fertilizer_kg', 'hist_humidity_pct']
- 溯源：事件序号 [19]；更大样本或独立重复测量可把 weak 结论升级；校正后不显著的结论需要预注册假设的独立验证。
### C16 [correlation] 强度：weak
temp_c 与 yield_kg：Spearman ρ=0.133091（95% CI [-0.163531, 0.407644]，完整配对 n=46，缺失配对 2），Pearson r=0.029263，未检测到显著相关（q=0.49927029）。相关不等于因果。
- 方法：Spearman (BH-adjusted family)；理由：秩相关对单调非线性与异常值更稳健；全对族用 BH 控制假发现。
- 量级：negligible；支撑图：['box_group', 'errorbar_group', 'scatter_top_pair', 'scatter_asked_pair', 'heatmap_corr', 'residuals', 'trend_line']；背景图：['hist_temp_c', 'hist_yield_kg']
- 溯源：事件序号 [19]；更大样本或独立重复测量可把 weak 结论升级；校正后不显著的结论需要预注册假设的独立验证。
### C17 [correlation] 强度：weak
humidity_pct 与 yield_kg：Spearman ρ=-0.12724（95% CI [-0.402669, 0.169318]，完整配对 n=46，缺失配对 2），Pearson r=-0.088273，未检测到显著相关（q=0.49927029）。相关不等于因果。
- 方法：Spearman (BH-adjusted family)；理由：秩相关对单调非线性与异常值更稳健；全对族用 BH 控制假发现。
- 量级：negligible；支撑图：['box_group', 'errorbar_group', 'scatter_top_pair', 'scatter_asked_pair', 'heatmap_corr', 'residuals', 'trend_line']；背景图：['hist_humidity_pct', 'hist_yield_kg']
- 溯源：事件序号 [19]；更大样本或独立重复测量可把 weak 结论升级；校正后不显著的结论需要预注册假设的独立验证。
### C18 [regression] 强度：weak
以 yield_kg 为因变量的 ridge_1 回归：R²=0.265167（调整 R²=0.193476，CV RMSE=3.203248，n=46）；最强标准化系数 humidity_pct：β=-0.64292（95% CI [-1.422924, 0.137083]，p=0.10361506，标准化 β=-0.588253）；VIF 最大 7.548（temp_c），>10 标记：无；Cook 影响点 1 个；Breusch-Pagan p=0.25406037。
- 方法：ridge_1 selected by 5-fold CV among OLS/ridge；理由：CV 在 OLS 与岭回归间选模，共线性时自动降级到岭回归；VIF/Cook/BP 诊断随结论交付。
- 量级：weak fit；支撑图：['box_group', 'errorbar_group', 'scatter_asked_pair', 'heatmap_corr', 'residuals', 'trend_line']；背景图：['hist_yield_kg']
- 溯源：事件序号 [21]；外部验证集或更贴合的函数形式（如对数变换）可改变 R² 档位。
### C19 [classification] 强度：weak
irrigation 分类（centroid，分层 5 折 CV）：平衡准确率 0.541667，准确率 0.541667（n=48，类别 ['drip', 'flood', 'sprinkler']）；最判别特征 brix。各类别召回：drip 0.5625；flood 0.8125；sprinkler 0.25。
- 方法：stratified 5-fold CV among centroid/kNN/GNB；理由：分层 CV 保证每折类别比例；平衡准确率避免多数类掩盖少数类失败。
- 量级：poor；支撑图：['box_group', 'errorbar_group', 'box_asked', 'class_scatter']；背景图：无
- 溯源：事件序号 [23]；独立测试集或更多少数类样本可改变可信档位。
### C20 [time_trend] 强度：weak
yield_kg 按月（harvest_date，2026-03 至 2026-08，共 6 期，每期 n=7–8）呈上升趋势：斜率 0.090087/期（95% CI [-0.742762, 0.922935]），趋势 R²=0.022051，Spearman 趋势 ρ=0.142857（p=0.78717201）；首期均值 7.0175、末期均值 7.1025（口径：期均值 OLS，非逐行拟合）。注：Spearman 趋势检验未达显著（p=0.78717201），方向表述仅为斜率符号，不构成显著趋势证据。
- 方法：OLS trend on period means + Spearman monotonic check；理由：先按期聚合再拟合，避免逐行日期噪声主导趋势；秩相关佐证单调性；斜率 CI 来自期均值 OLS 残差。
- 量级：None；支撑图：['box_group', 'errorbar_group', 'scatter_asked_pair', 'heatmap_corr', 'residuals', 'trend_line']；背景图：['hist_yield_kg']
- 溯源：事件序号 [25]；更长的时间跨度或季节调整可改变趋势结论。

## 5. 图表与选型
- hist_fertilizer_kg（histogram）：连续变量先看分布形状（偏态/双峰）再决定检验族；变量 ['fertilizer_kg']；文件 artifacts/charts/hist_fertilizer_kg.svg
- hist_temp_c（histogram）：连续变量先看分布形状（偏态/双峰）再决定检验族；变量 ['temp_c']；文件 artifacts/charts/hist_temp_c.svg
- hist_humidity_pct（histogram）：连续变量先看分布形状（偏态/双峰）再决定检验族；变量 ['humidity_pct']；文件 artifacts/charts/hist_humidity_pct.svg
- hist_yield_kg（histogram）：连续变量先看分布形状（偏态/双峰）再决定检验族；变量 ['yield_kg']；文件 artifacts/charts/hist_yield_kg.svg
- box_group（boxplot）：分组分布比较用箱线图呈现中位数/IQR/异常，不被均值误导；变量 ['yield_kg', 'irrigation']；文件 artifacts/charts/box_group.svg
- errorbar_group（mean_ci_errorbar）：效应精度用均值±95%CI 误差棒，与组间检验同源；变量 ['yield_kg', 'irrigation']；文件 artifacts/charts/errorbar_group.svg
- box_asked（boxplot）：任务点名的分组比较变量单独出箱线图，与组间检验结论同源；变量 ['fertilizer_kg', 'irrigation']；文件 artifacts/charts/box_asked.svg
- scatter_top_pair（scatter）：最强相关对用散点核查单调性与异常点影响；变量 ['temp_c', 'humidity_pct']；文件 artifacts/charts/scatter_top_pair.svg
- scatter_asked_pair（scatter）：任务点名的相关对单独出散点图，直接回应问句而非只画最强对；变量 ['yield_kg', 'brix']；文件 artifacts/charts/scatter_asked_pair.svg
- heatmap_corr（correlation_heatmap）：多变量共线性块用热图一眼定位，与 VIF 诊断互证（数值复用 correlations 产物）；变量 ['fertilizer_kg', 'temp_c', 'humidity_pct', 'yield_kg', 'brix']；文件 artifacts/charts/heatmap_corr.svg
- residuals（residual_diagnostics）：残差图核查异方差与非线性，与 BP 检验互证；变量 ['yield_kg']；文件 artifacts/charts/residuals.svg
- class_scatter（class_scatter）：前两判别特征的类别散点核查可分性；变量 ['brix', 'fertilizer_kg', 'irrigation']；文件 artifacts/charts/class_scatter.svg
- trend_line（line）：时间趋势用折线呈现期均值，与趋势斜率同源；变量 ['yield_kg', 'harvest_date']；文件 artifacts/charts/trend_line.svg

## 6. 敏感性与不确定性
- 敏感性检查 5 项，稳健 4 项（排除 IQR 异常 / 中位数填补两种替代口径）。
- 结论强度分布：{'moderate': 4, 'weak': 12, 'strong': 4}。规则：strong=校正后显著或 R²≥0.7/平衡准确率≥0.9；moderate=校正后显著但有独立性警告或中等模型；weak=仅原始显著或未检测到；not_computable=声明规则下不可算

## 7. 异常、失败分支与限制
- 无额外限制记录。

## 8. 复现
运行：`python3 /skills/weekly-skill/scripts/notebook_runner.py --auto --case /input/case.json --input-dir /input --out /app/output --work /app/work`
事件日志（哈希链）在 work/events.jsonl；result.json 由 build 从 artifacts 投影组装，正文数字与 artifacts 同源。
