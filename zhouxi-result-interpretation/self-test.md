# Self-test — zhouxi-result-interpretation

全部数字为 `scripts/reconcile_interpret.py`（stdlib only）的真实运行输出。示例数据为示意构造（抗生素抑菌圈直径 mm），埋点全部披露，可逐项核对检出。

## 与二号线包（result-interpretation）的三处不同

1. **核心方法/切入角度不同**：二号线以"条件清点 + 13 类异常分类学（IQR/z/MAD 阈值）+ 四层原因工作表 + 噪声门控趋势"为核心，效应以 Welch CI/Hedges g 为主。二号线没有的东西本包作为主线：① **报告值对账台账**——每个报告统计量按舍入容差判 MATCH/MISMATCH；② **非参数优先效应**——Hodges-Lehmann 位移、Cliff's δ、Mann-Whitney 置换 p（精确枚举/种子 Monte Carlo）；③ **留一影响诊断**——异常处置由"剔除是否翻转判定/位移变化 >25%"决定，而非仅阈值分级；④ **TOST 等效检验**区分阴性结果的"等效"与"证据不足"并给出所需 n；⑤ **设计门控 + 因果措辞审查**——随机化等设计事实封顶结论强度，过度因果句被脚本拦截降级。异常检出判据也换为 Grubbs + Dixon Q + MAD-z 组合。
2. **代码结构不同**：二号线为 `analyze_results.py` 的 init/run/verify 三段 + expectations.json + cause-worksheet.json + exclusions.json 多文件输入。本包为单脚本 `reconcile_interpret.py` 的 auto/build/verify，主路径一条绝对路径命令；Agent 只填**一个扁平文件** `agent_notes.json`；产物为 `reconciliation-ledger.json` + `influence-table.csv` + `interpretation-report.md` + `result.json`；含误指输入目录守卫（GUARD 拒绝覆盖已有完整结果）。
3. **示例数据不同**：二号线示例为荧光 RFU 剂量反应（control/dose_1–3，批次 A/B/C，饱和与批次漂移埋点）。本包示例为抗生素抑菌圈直径（vehicle/low/mid/high/combo，平板 P1/P2），埋点换为：报告均值与复算不符、报告 p 值与复算不符、阴性结果等效、单位因子点（cm 记为 mm）、未随机化设计下的因果过度结论、重复行与缺失。

## 1. 埋点与检出（sample/，真实输出）

埋点：mid 报告均值 10.8（真值约 9.49）；low 报告 p=0.032 声称显著（实际与对照几乎无差）；high 组 h6=18.5 孤立高点、h7=0.98 单位因子点；combo 组 c6=11.0、c7 缺失、c3 重复行；孔位按剂量固定排布（未随机化），结论草稿含"导致…证明…"因果句。

```
$ python3 scripts/reconcile_interpret.py auto --case sample/case.json --task sample/task.md --input-dir sample --out /tmp/zx-final/out --work /tmp/zx-final/work
MISSING: anomaly A1 (high/h6) has no cause candidate in agent notes
MISSING: anomaly A2 (high/h7) has no cause candidate in agent notes
MISSING: anomaly A3 (combo/c6) has no cause candidate in agent notes
MISSING: provisional auto set: agent notes not yet applied
status=partial anomalies=5 mismatches=0 overclaims=0 missing=4   (exit 0)

$ python3 scripts/reconcile_interpret.py build ... --notes sample/agent_notes.filled.json
status=complete anomalies=5 mismatches=2 overclaims=1 missing=0   (exit 0)

$ python3 scripts/reconcile_interpret.py verify --out /tmp/zx-final/out --case sample/case.json
VERIFY: PASS   (exit 0)
```

对账台账（复算数字）：

| ID | 报告值 | 复算值 | 判定 |
|---|---|---|---|
| R1 vehicle mean | 6.1 | 6.0875 | MATCH |
| R2 mid mean | 10.8 | 9.4875 | MISMATCH（差 1.3125 > 容差） |
| R3 low p_value | 0.032 | 0.243978（置换检验） | MISMATCH |

效应判定：low → `NO_MEANINGFUL_EFFECT`（HL=0.1，95% CI [−0.1, 0.3]，TOST 90% CI 落入 ±SESOI 1.0 mm——阴性成立，报告"显著"被对账推翻）；mid → `EFFECT_SUPPORTED`（HL=3.4，CI [3.2, 3.6]，p=0.000155）；high → `EFFECT_SUPPORTED`（剔除单位因子点 A2 后 HL=3.8，CI [3.6, 4.1]，p=0.000311，全点对照已保留）；combo → `EFFECT_SUPPORTED`（HL=0.4，CI [0.2, 0.9]，p=0.006061）。

异常逐点结论：A1 high/h6=18.5 → keep（留一诊断：p 变化不翻转、HL 变化 1.33%，HL 稳健故主结论不受其支配）；A2 high/h7=0.98 → exclude（单位因子 ratio≈0.1，剔除后 p=0.000311，敏感性已量化，确证后可恢复）；A3 combo/c6=11.0 → keep（HL 变化 0%）；A4 缺失值集中 combo；A5 combo/c3 重复行。趋势步长：vehicle→low 平台（HL 0.1，CI 跨 0）、low→mid 增加（3.3）、mid→high 增加（0.35），结论逐级限定、不外推。

设计门控：随机化=no → 最高强度 associational；结论草稿"高剂量药物导致…证明…"被判 `OVERCLAIM`（命中因果词 导致/证明），降级为关联性表述并进入校准段。

## 2. 干净数据与守卫（真实输出）

- 干净两组数据（vehicle 5.9–6.2 vs treated 8.9–9.2，各 n=4）：`anomalies=0`，treated `EFFECT_SUPPORTED` p=0.028571（精确置换）——不制造异常。
- 误指输入目录守卫：对已 complete 的输出目录以 case_id=OTHER-999 重跑 auto，输出 `GUARD: existing complete result for case SAMPLE-ZX-RI-001 preserved … refusing to overwrite.`，退出码 0，`result.json` 的 md5 前后一致（7a52e702…）。
- 篡改检出：将台账中 low 效应 n 改为 99 后 `verify` 输出 `VERIFY FAIL: effect n mismatch for low: summary 8 - excluded 0 != 99`，退出码 1。
- 确定性：置换 Monte Carlo 与自助 CI 均用固定种子 20261209，复跑数字一致（示例组合数小，走精确枚举）。

## 3. 诚实边界

- 脚本验证结构、算术与一致性；原因候选的语义正确性仍靠 Agent 按支持/排除证据填写，脚本只强制字段与逐点结论存在。
- 小样本自助 CI 偏乐观，已并列置换 p 与 Cliff's δ；n<4 的条件不做离群统计。
- SESOI 缺省（0.5×对照 SD）是假设而非材料事实，台账标注来源并列入确认项。
- 因果词表为中文/英文常见词清单，未命中的隐含因果表述仍需 Agent 自查；门控只封顶、不放行。
- 本包只解析 csv/tsv 表格；曲线/图谱须先按设计规则提取特征入表，提取规则由 Agent 在报告中声明。
