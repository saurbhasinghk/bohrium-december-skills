# self-test.md — zhouxi-logic-review 真实运行记录

## 与二号线 logic-review（81.0）的三处不同

1. **核心方法/切入角度**：二号线走「钢人重构＋论证图＋八类缺陷测试」，脚本 `logic_inventory.py` 明确只是盘点工具、不下判定，判定全靠评审按 SKILL.md 手工执行。本包改走 **Toulmin 承重审计**：主张先分解为 claim/grounds/warrant/backing/qualifier/rebuttal 六槽位，脚本真建 grounds→claim 承重图，用可测量距离下判定——情态阶梯 rung 差（推测1<相关2<因果3<证明4）、范围格放大（全称量词 vs 实际 n）、数字重算、否定极性、方向反转、循环检测，外加承诺账本与术语登记；判定由脚本产出、Agent 只在扁平 TSV 覆盖分歧行。
2. **代码结构**：二号线为盘点脚本＋`argument-map.template.json` 模板＋手工填图；本包为单文件驱动 `warrant_audit.py`（auto/init→agent_notes.tsv→build→verify），auto 先写契约齐全的完整产物集，build 组装并打印 MISSING 清单，verify 做契约与无待定桶门禁；output_contract 运行时动态读取、全字段回填，不写死字段名。
3. **示例数据**：二号线样例为英文 RecallLoop 学习 App（25 句）。本包样例为中文《校园夜跑打卡与体测成绩》（12 条主张），陷阱集不同：汉字前数值 320名 vs 32名、短句「无显著差异。」、p=0.21 对「显著改善」的极性冲突、英文 insignificant 子串陷阱、等动机对照承诺未兑现、「体测成绩」两义漂移（1000米用时 vs 综合总分）、用时下降的结果极性、转述批评与假设句的防误报护栏。

## 真实运行（2026-12-09，本机执行）

命令：`python3 sample/selftest.py`（内含 auto→build→verify→真值断言）。

```
AUTO case_id=sample-logic-001 claims=12 findings=8 status=partial
MISSING: unfillable_probe_field
BUILD case_id=sample-logic-001 status=partial contract_fields=4
MISSING: unfillable_probe_field
PASS claims=12 contract_fields=4 status=partial
jump_causal_on_correlation OK
numeric_320_vs_32 OK
polarity_significance OK
scope_universal OK
commitment_unfulfilled OK
term_drift OK
short_sentence_claim OK
substring_guard OK
reported_view_guard OK
no_pending OK
contract OK
findings: [('F01', 'overclaimed', 'critical'), ('F02', 'contradicted', 'critical'), ('F03', 'contradicted', 'major'), ('F04', 'overclaimed', 'critical'), ('F05', 'overclaimed', 'critical'), ('F06', 'unfulfilled_commitment', 'major'), ('F07', 'term_drift', 'major'), ('F08', 'circularity', 'major')]
SELFTEST: PASS
```

要点：F02 一条同时命中数字矛盾（320名 vs n=32）、极性冲突（显著改善 vs p=0.21/无显著差异）、warrant gap（rung3 vs grounds rung2）——多违规并列记录、不被首个命中遮蔽；F01/F04/F05 为证明级主张（rung4）对相关性证据的承重缺口＋「所有/全体」范围放大；F06 承诺账本抓出等动机对照在方法与结果中均未出现；F07 术语漂移 Jaccard=0.0；F08 结论逐字复述摘要且无新数字判循环。短句「无显著差异。」被入账为独立主张（#16 教训：审计认短句、数字扫描认汉字前数值，均有用例覆盖）。转述句「有研究认为夜跑无效」与假设句未被误报；英文 insignificant 句未触发 significant 误判（词界匹配）。status=partial 仅因样例契约含故意不可填的 unfillable_probe_field，MISSING 如实打印。

附加真测：
- **已有稿件布局**：稿件置于 `papers/draft.txt`（非默认名/路径）＋UTF-8 mojibake 字符（Ã© 以 UTF-8 文本表达、非非法字节）：`AUTO case_id=layout-002 claims=2 findings=1`，正确发现稿件并完成，case_id 正确。
- **Agent 覆盖**：在 agent_notes.tsv 把 C001 改为 supported 后 build，result.json 中 C001 verdict=supported 且 change_records 记录 from=overclaimed/to=supported，覆盖机制真生效；随后重跑 selftest 恢复干净状态。

## 已知限制

- 情态阶梯、范围与方向测量是词汇层的：无情态词的强主张、隐喻式因果、跨句 warrant 依赖 Agent 按复核清单覆盖；脚本沉默不等于通过，SKILL.md 已明示。
- 方向判定含结果极性表（用时下降=改善），未覆盖的结局极性（如疼痛评分下降）可能误报方向反转，复核清单要求 Agent 核对。
- 样例为短中文虚构稿；扫描 PDF、表格密集稿、超长全文的端到端表现未在本自测覆盖，平台三案以评测为准。
