# Self-Test — zhouxi 保真改写（不变量账本路线）真实运行记录

环境：本机 Python 3 标准库，无第三方依赖。样例为自拟方法/结果
段落，不含任何固定案例内容。以下命令与输出均为真实运行结果
（exit code 一并记录），trace 见 `trace-zhouxi-fidelity-rewrite.jsonl`。

## 与二号线作品的三处不同

1. **核心方法/切入角度**：二号线是「两遍法」——Pass A 激进改写、
   Pass B 对照双锚命题清单修复，靠操作菜单与双锚引文核对。
   本作品是「账本先行、锁内改写」——脚本先把每句的不变量
   （数字/单位、否定极性与辖域、引用、实体、状态类、方向、
   条件、例外）抽成结构化账本并定位 AI 特征，Agent 只能在
   锁内逐句改写，脚本逐句 diff 审计、破锁自动回退原文。
   改善与保真不靠两遍时序分离，而靠「先锁后改 + 机器审计」。
2. **代码结构**：二号线是单个比对脚本 `check_fidelity.py`
   （输入两份 txt、输出 flags，定位为辅助网）。本作品是单管线
   脚本 `invariant_ledger.py` 的 pipeline/auto/build/verify
   四子命令：读 docx/txt/json 输入 → 分句抽账本 → 产出唯一
   扁平填写文件 rewrite.tsv → 逐句校验与回退 → 组装
   result.json 与核对表并打印 MISSING。脚本承担组装与兜底，
   不是只报 flags。
3. **示例数据**：二号线样例是可行性报告三句 + 生态趋势段 +
   英文 may/constructed 两句。本作品样例是方法/结果段落
   E01–E08 共 10 句，陷阱换成：12 与 120 子串、未来/不仅
   伪否定、（李华，2019）与 [12] 双引用、干旱条件句、
   0.05 mg/L 单位、8.5% 差异值；另有独立陷阱线测引文移位、
   编码损坏与缺失目标。

## 主案例：平台布局三跑（新主路径，真实运行）

平台布局：脚本复制到 `/skills/weekly-skill/invariant_ledger.py`；
`/input/manuscript.txt` 为样例文稿（E01–E08、10 句）；
`/input/case.json` 为
`{"case_id":"P01","output_contract":["case_id","result","evidence","status","uncertainties"],"targets":["E01",…,"E08"],"input_file":"manuscript.txt"}`；
`/input/task.md` 明示 manuscript.txt。真实命令（无占位符）：

```bash
python3 /skills/weekly-skill/invariant_ledger.py pipeline --input-dir /input --workdir /app/work --outdir /app/output
```

### 第 1 跑（首跑，契约齐全产物集）

真实输出：

```
AUTO done: case=P01 targets=['E01', 'E02', 'E03', 'E04', 'E05', 'E06', 'E07', 'E08'] sentences=10 -> /app/work/rewrite.tsv (outdir=/app/output)
BUILD done: status=部分完成 result=/app/output/result.json verdicts=Counter({'通过（原样保留）': 6, '需修复：未改善': 4})
```

exit 2。产物：`/app/output/result.json`、`fidelity_checklist.md`、
`invariants.json`、`ai_spans.json` 与 `/app/work/rewrite.tsv`
（原句预填）。result.json 的 case_id=P01，统一契约五字段
（case_id/result/evidence/status/uncertainties）齐全，
evidence.discovered_files=['manuscript.txt']；含套话/重复的
4 句（E01、E02 句0、E05、E08）因候选=原文被判未改善，
无待定桶。

### 第 2 跑（故意改坏 8 个候选，验锁）

改坏 `/app/work/rewrite.tsv` 中 8 个候选后重跑同一命令。
真实输出：`BUILD done: status=部分完成 … verdicts=Counter({'已回退原文（保真兜底）': 8, '通过（原样保留）': 2})`，exit 2。
逐句真实理由（result.json evidence.diff_audit）：

- E01「已完成…已确定…12 例」→ 数字/单位锁破裂（原文含
  120例，候选 12例）、planned 抹除、completed 新增。
- E02 句0「显著减少」→ 方向锁破裂 up≠down。
- E03「12 例…观察到显著差异」→ 数字锁破裂（120例→12例）、
  否定极性翻转（原文未观察到、候选无否定）；原文「未来/不仅」
  未被误判为否定或条件。
- E04（李华，2021）/[21] → 引用锁与数字锁双破。
- E05「温度导致生长速率上升」→ causal 新增、方向新增、
  过度删改（长度比 0.37<0.45）。
- E06「处理组存活率更高」→ 8.5% 丢失、方向丢失、干旱条件
  丢失、长度比 0.30。
- E07「实测数据表明…必然」→ tentative 丢失、strong 新增、
  构造示例标记丢失、observed 新增。
- E08 0.05 mg/L→g/L → 数字/单位锁破裂（0.05mg/L≠0.05g/L）。

8 句全部回退原文组装，交付稿完整保真。

### 第 3 跑（填入 examples/rewrite_filled.tsv 后重跑）

将 `examples/rewrite_filled.tsv` 内容填入 `/app/work/rewrite.tsv`
（修复要点：E01 保留拟/待冻结/两阶段/120 例并删「值得注意
的是」；E02 句0 压掉重报、句1 例外方向保留、句2 RETAIN
注明理由；E03 保留 12 个/120 例与「未观察到」；E04 引用
逐字保留；E05 保留相关与证明强度、删「综上所述」；E06
保留干旱条件与 8.5%；E07 保留构造示例/当…时/可能/40%；
E08 删「具有重要意义」、保留 0.05 mg/L 与 3 次），重跑
同一命令。真实输出：

```
BUILD done: status=成功 result=/app/output/result.json verdicts=Counter({'通过': 9, '通过（原样保留）': 1})
VERIFY: PASS result=/app/output/result.json fields=['case_id', 'result', 'evidence', 'status', 'uncertainties'] targets=['E01', 'E02', 'E03', 'E04', 'E05', 'E06', 'E07', 'E08'] status=成功
```

pipeline exit 0；`verify --workdir /app/work --outdir
/app/output` 与 `verify --outdir /app/output --case
/input/case.json` 均 PASS、exit 0。替换稿示例：E02「处理组
叶片面积显著增加。种子质量则相反，呈下降趋势。上述结果
与零模型预期一致。」uncertainties 为空。

## 自动发现与契约复验（真实运行）

- **变体字段 + docx 发现**：case.json 用
  `caseId/outputFields/targetIds/manuscript` 写法、文稿为
  标准库构造的最小 docx（E01/E02 两段）、targets 含 E03。
  输出 `AUTO done: case=V01 targets=['E01','E02'] sentences=2`、
  `MISSING: target E03 (input missing)`、status=部分完成，
  exit 2；evidence.source=`input-dir discovery: draft.docx:
  docx paragraphs`；契约字段 summary 被诚实填充
  （`case=V01 status=部分完成 targets=[…] verdicts={…}`）；
  verify PASS（fields 含 summary）。
- **不可填契约字段**：output_contract 增加
  journal_submission_id。两跑均打印 `MISSING: contract
  field journal_submission_id (no honest source)`；候选全部
  通过后 status 仍为部分完成，字段保持 null 并列入
  evidence.unfilled_contract_fields——不虚构。
- **空输入目录兜底**：/input 只有 case.json（targets
  E01/E02、无文稿）。输出两行 `MISSING: target …`、
  status=部分完成、exit 2，完整产物集照常写出，
  verify PASS（契约齐全、逐句结论为空集如实记录）。
- **旧显式模式等价**：`pipeline --input
  examples/methods_results_input.txt --workdir /tmp/z18legacy/work
  --case-id P01` 首跑同为部分完成（6 通过（原样保留）/
  4 未改善）；填入 rewrite_filled.tsv 后 status=成功、
  verify PASS，与平台主路径的 replacements 逐项相等
  （程序比对 True）。

## 陷阱线（独立输入，旧显式模式）

命令：`pipeline --input /tmp/z18trap/trap_input.txt --workdir
/tmp/z18trap/work --case-id C02 --targets E01,E02,E03`，
输入只有 E01（两句，引用在句0）与 E02（含 U+FFFD 编码损坏句）。

- 第 1 跑：`MISSING: target E03 (input missing)`；
  verdicts 为通过（原样保留）2、编码损坏-回退原文 1，
  exit 2；uncertainties 记「E02 句 0 含编码损坏标记」与
  「目标 E03 在输入中缺失，未虚构其内容」。
- 引文移位：把（李华，2019）从句0 挪到句1 后重跑，句0
  引用锁破裂（原文有、候选无）、句1 引用锁破裂（候选新增），
  两句均回退原文，status=部分完成，exit 2。

## 结论与限制

覆盖的真实结论：否定翻转、数字/单位变化、子串陷阱
（12≠120、未来/不仅伪否定）、引用年份出处与移位、编码损坏、
过度删改、状态升级、相关变因果、示例变观测、方向翻转、
条件丢失——均被脚本以逐句结论抓到并回退，未通过时 status
如实为部分完成。限制：脚本只判机械锁与 AI 特征增减，
账本未覆盖的语义漂移（如同义改写改变辖域）需 Agent 自查；
过删下限对含重复句放宽至 0.30 以容纳合法的回声压缩，
其余句子为 0.45。复现：按上文三跑顺序执行即可，填好的
候选见 `examples/rewrite_filled.tsv`。
