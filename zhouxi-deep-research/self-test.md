# Self-test — zhouxi-deep-research（竞争假设淘汰赛）

## 与二号线同题包（deep-research/）的三处不同

1. **核心方法/切入角度不同。** 二号线走「证据台账」路线：实体感知分面拆解（总体结论/机制因素/条件边界/比较/空白）→ 逐子问题筛选协议 → 逐字锚定台账 → 跨来源数值综合（中位/区间）驱动结论句 → 条件参数裁定 → 主答推断。本版走「竞争假设淘汰赛」路线：先立 4 个互为对手的假设（肯定/条件分层/否定/替代机制），每个假设带预测与证伪条件；检索按判别力排序（先找能区分对手的证据）；证据的作用是淘汰或限定假设，结论是假设存活状态而非台账强度分档；冲突裁定服务于淘汰判定（双侧受限存活=无条件假设被淘汰）。数值综合保留为辅助描述，不驱动结论句。
2. **代码结构不同。** 二号线是单文件驱动 `research_ledger.py`（约 3680 行，init/build/verify/run-case 四模式，台账为中心数据结构，Agent 修订 ledger.json）。本版是多模块包 `zresearch/`（ingest 摄取与年份/编码、decompose 假设与计划、evidence 挖掘与判定、tournament 淘汰与裁定、assemble 组装与验证）+ 入口 `research_tournament.py`（run/init/build/verify）；Agent 只填一个扁平文件 `agent_notes.json`（扁平键：hypothesis_wording_H* / direction_override_E* / claim_note），不编辑结构化台账。未复制二号线脚本改名：判定逻辑（谓词性「稳定」、指标窗口绑定、否定翻转）、年份分离、mojibake 修复均为本版独立实现。
3. **示例数据不同。** 二号线样本主题为磁性纳米颗粒吸附磷酸盐（pH 分层冲突、真实水体空白）。本版样本主题为硫化物固态电解质高电压界面稳定性，陷阱集不同：电压条件冲突（4.2V 支持 vs 4.5V 反驳）、年份出处陷阱（2023 年论文内被引 Chen (2019)，被引年不得冒充发表年）、子串陷阱（「不稳定」含「稳定」、「unstable」含「stable」、「稳定性」名词不投谓词票、「容量保持率」不投「保持」票）、指标极性陷阱（阻抗降低=支持 vs 保持率下降=反驳，且下降须绑定到指标窗口、不得跨指标继承）、编码损坏陷阱（UTF-8 mojibake 文本样本，检测+修复）、重复文件与离题液态体系记录、厂商 D 层宣称。

## 自测方法

样本全部为合成材料并已标注（sample/materials/，7 条记录：2 篇期刊研究、1 篇机制预印本、1 篇厂商宣称、1 篇离题简报、1 个重复文件、1 个 mojibake 文件；样本编码损坏用 UTF-8 mojibake 文本表达，不用非法字节）。自测脚本 sample/run_selftest.py 真跑完整管线并断言 25 项，含证据冲突、年份出处、子串、编码损坏、重复/离题筛选、逐字引文、契约字段、MISSING 打印、verify 与确定性复跑。

## 真实运行输出

```
$ python3 sample/run_selftest.py
RUN case=ZR-SAMPLE-001 status=partial evidence=11 usable=6 verdicts={'H1': 'eliminated', 'H2': 'survives_scoped', 'H3': 'eliminated', 'H4': 'survives_scoped'}
PASS run exit 0
PASS case_id correct :: ZR-SAMPLE-001
PASS all contract fields present :: []
PASS only unfillable field unfilled :: ['journal_submission_id']
PASS evidence mined :: n=11
PASS publication year 2023 not cited 2019 :: [(2023, [2019]), (2023, [2019]), (2023, [2019])]
PASS cited year recorded separately
PASS substring trap 不稳定 -> contradicts :: [('contradicts', '保持率下降→反驳（该指标越高越好）; 反驳线索:不稳定; 反驳线索:衰减; 否定翻转:正极下界面不…稳定')]
PASS negation sentence not supports :: [('contradicts', '保持率下降→反驳（该指标越高越好）; 支持线索:提升; 反驳线索:未观察到; 否定翻转:件下未观察到…显著')]
PASS impedance decrease supports :: [('supports', '阻抗下降→支持（该指标越低越好）; 支持线索:保持良好')]
PASS vendor evidence unusable :: n=1
PASS conflict condition_scoped :: condition_scoped
PASS H2 survives_scoped :: {'H1': 'eliminated', 'H2': 'survives_scoped', 'H3': 'eliminated', 'H4': 'survives_scoped'}
PASS H1 eliminated (unconditional) :: {'H1': 'eliminated', 'H2': 'survives_scoped', 'H3': 'eliminated', 'H4': 'survives_scoped'}
PASS duplicate screened
PASS off-topic excluded
PASS mojibake repaired or concluded
PASS screening reconciled :: {'records': 7, 'included': 5, 'excluded': 1, 'duplicate': 1, 'unreadable': 0, 'evidence': 11, 'usable_evidence': 6, 'distinct_usable_sources': 3, 'conflict_resolution': 'condition_scoped', 'key_terms': ['硫化物固态电解质', '高电压正极', '界面稳定性', '长循环'], 'screening_reconciled': True}
PASS all evidence concluded
PASS all hypotheses concluded :: [('H1', 'eliminated'), ('H2', 'survives_scoped'), ('H3', 'eliminated'), ('H4', 'survives_scoped')]
PASS all gaps concluded :: n=0
PASS quotes verbatim (after declared repair) :: []
MISSING: journal_submission_id
BUILD status=partial missing=['journal_submission_id']
PASS build prints MISSING list
VERIFY PASS case=ZR-SAMPLE-001 fields=10 status=partial
PASS verify PASS
PASS deterministic verdicts

KEY OUTPUTS:
conflict: condition_scoped | 条件参数 ['时长/循环', '电压'] 区间不重叠：支持侧 {'时长/循环': [500.0], '电压': [4.2]}，反驳侧 {'时长/循环': [300.0], '电压': [4.5]}；双侧各保留为带条件范围的子结论。
evidence: [('E1', 'mojibake-note.md', 'supports', True, 2023, []), ('E3', 'paper-a-2023.md', 'supports', True, 2023, [2019]), ('E4', 'paper-a-2023.md', 'supports', True, 2023, [2019]), ('E5', 'paper-b-2024.md', 'contradicts', True, 2024, []), ('E6', 'paper-b-2024.md', 'contradicts', True, 2024, []), ('E7', 'paper-b-2024.md', 'contradicts', True, 2024, []), ('E11', 'vendor-claim.md', 'supports', False, 2025, [])]

25/25 passed
```

## 干净目录复跑（按 SKILL.md 主路径原样，路径替换为本地）

把 sample 的 case.json/task.md/materials 拷入干净临时目录 /tmp/zr-clean/input，以本地包路径代替 /skills/weekly-skill 运行主路径命令：

```
MISSING: journal_submission_id
INIT case=ZR-SAMPLE-001 status=partial fields=10
MISSING: journal_submission_id
RUN case=ZR-SAMPLE-001 status=partial evidence=11 usable=6 verdicts={'H1': 'eliminated', 'H2': 'survives_scoped', 'H3': 'eliminated', 'H4': 'survives_scoped'}
VERIFY PASS case=ZR-SAMPLE-001 fields=10 status=partial
case_id ZR-SAMPLE-001 status partial
unfilled ['journal_submission_id']
```

结论：result.json 契约字段齐全（10/10 字段存在，仅故意不可填的 journal_submission_id 为 null 并点名），case_id 正确，status 因该不可填字段诚实为 partial。

## 结论与诚实限制

- 冲突真裁定：4.2V/500 次支持侧与 4.5V/300 次反驳侧条件区间不重叠 → condition_scoped，H1 无条件肯定与 H3 全面否定均被淘汰，H2 条件分层受限存活，定案证据为中间电压重复测量。
- 年份出处：paper-a 发表年恒为 2023，被引 2019 单列 cited_years，未冒充。
- 子串与极性：「不稳定」判反驳、否定句不判支持、阻抗降低判支持、保持率下降判反驳，均有判定依据记录。
- 编码：mojibake 样本被修复后挖出可用支持证据 E1（2023，supports，可用）；修复动作写入记录结论。
- 限制：方向判定为线索式（窗口绑定+否定翻转），未列入词表的指标/措辞可能误判，每条判定保留 basis 供 agent 经扁平文件覆写；条件参数解析覆盖 pH/温度/电压/浓度/时长/压力数值型，定性条件只做字符串比对；数值综合为中位/区间描述而非荟萃分析；PDF 仅读文本层，无文本层登记 unreadable 不猜测；样本无未关闭空白（各假设均已定案），空白路径由代码与 provisional 集覆盖，未在样本中触发 condition_not_covered。
