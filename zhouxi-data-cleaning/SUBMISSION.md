# SUBMISSION — 科研数据清洗与处理 (#35, zhouxi)

GitHub: https://github.com/saurbhasinghk/bohrium-december-skills/tree/main/zhouxi-data-cleaning

## 好任务

科研数据进入分析前要走一段脏路：缺失写成空格、`-999` 或「未检测」，
「未检出」和真值 0 混在一起，同一实验重复三行且大小写空格不一，
单位一处 mg/L 一处 g/L，异常值不知是真实高值还是录入失误，质量
报告的数字和清洗后的表对不上。典型 Agent 失败不是慢，而是静默
不可审计的修复：均值填补、只删整行重复、换算不留系数、覆盖原
文件。本题要求把缺失/异常/重复/格式转换/质量报告五类处理做成
可复跑、逐字段可核对的 Skill。

## 好作品

`contract-gate-data-cleaning`：模式契约 + 三道质量门禁 + 可逆
变换谱系。

- 调用：一条命令
  `python3 /skills/weekly-skill/scripts/gate_clean.py run-case --input-dir /input --outdir /app/output --workdir /app/work`
  发现案例材料，从数据字典/工单挖掘模式契约（字段类型、目标
  单位、换算系数、有效范围、复合值类型、允许类别、去重主键，
  每条带 file:line 证据），依次跑 G0 模式门（编码/存储修复、
  非数据行隔离）、G1 值门（逐字段类型/单位/范围校验）、G2
  一致性门（重复与异常处置、行数守恒），输出契约齐全的
  `result.json` 并跑 verify 门。
- 关键规则：缺失按精确词元分类（`NA-01` 不是 NA，`Non-treatment`
  不是 Treatment），「未检出」是删失而非 0 或普通缺失；哨兵值
  结合声明范围确认（范围内 999 是测量值）；单位最长优先匹配
  换算、未知单位保留数值并标记排除统计；复合值按声明类型拆分、
  未声明 ± 拆为 dispersion 并标记、绝不销毁；日期只按声明格式
  转 ISO、两位年份与 Excel 序列号标记不猜；重复分精确/近似/
  主键冲突三类，冲突全保留；异常以声明范围为主、IQR/z/MAD
  投票并记录全部检验分数，标记保留不删除。
- 谱系与处置：每次变换记录 before/after/inverse/理由/契约引用，
  可逐格还原原值；隔离区带闭集 reason_code；每行每字段有闭集
  处置结论（PASS/REPAIRED/FLAGGED_RETAINED/CENSORED_RETAINED/
  QUARANTINED），无待定桶。
- 输入输出：输入 `/input/case.json`（case_id + output_contract）
  与案例材料；输出 cleaned.csv、quarantine.csv、lineage.json、
  gate_report.json、schema_contract.json、manual_review.json、
  cleaning_report.md、verify.json 与 result.json。Agent 只需编辑
  一个扁平文件 `agent_overrides.json` 补字典值后跑 `build`。
- 适用条件：CSV/TSV 科研表与已发表汇总表转录（含长表
  metric/value/unit 自动识别）；不做统计建模与假设检验、不填补
  缺失/无效源值、不推断总体统计。

## 好效果

自测（合成催化实验案例，23 行，含否定/缺失编码、子串陷阱、
日期年份出处、编码损坏、单位混杂、重复行、异常值）：守恒
23 = 19 + 4，契约 14/14 字段填满，verify 10/10 PASS，重跑
字节一致；空输入失败兜底产出诚实 partial。详见 self-test.md。
与基础处理对照的增益体现在结构上：朴素处理会把 `NA-01` 当
缺失、把 0.0128 g/L 当 0.0128、把「未检出」当 0、漏掉大小写
近似重复、把 145% 当普通数值——本 Skill 逐项以契约规则处置
并留下可逆谱系与门禁报告，报告数字由 verify 门从交付文件
重算核对。
