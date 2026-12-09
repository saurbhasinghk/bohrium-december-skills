# Self-test — evidence-card-tournament-screening (zhouxi build, #1 文献筛选与智能排序）

## 与二号线作品（lit-screening）的三处不同

二号线包 `lit-screening/` 的做法是：单文件 `screen_rank.py`（约 3062 行）内完成分面判据矩阵 + 相关性优先纳排阶梯 + 四因素加权综合分排序 + 朴素基线决策对照。本包是独立实现，三处明显不同：

1. **核心方法/切入角度不同**：二号线以「判据矩阵（逐规则满足/不满足）+ 加权综合分」为核心，排序是综合分的降序。本包以「证据卡 + 成对比较锦标赛/不确定性队列」为主线：每条记录先抽成结构化证据卡（维度槽位 + 支持原句 + 极性 present/negated/absent/cannot_judge + 设计/样本量/效应报告/缺失与编码标记），裁决由卡片阶梯得出；纳入集不用综合分排序，而是两两正面对决（卡片维度边距，缺失维度中性、|边距|≤0.03 判平）喂入 Bradley-Terry 评级得全局序。标题关键词顺序只作「种子序」与锦标赛序对照，逐条报种子位移与爆冷对决。边界记录进入不确定性队列时已带结论裁决（临时纳入/排除 + 不确定性分 + 复核优先级），无待定桶。
2. **代码结构不同**：二号线是单文件引擎 + `init/build/verify` 三模式。本包拆为三个模块、不同入口与内部接口：`evidcard.py`（书目指纹去重 + 证据卡抽取，含双向否定与词边界匹配）、`tournament.py`（成对比较 + Bradley-Terry + 权重扰动稳健性）、`screen_tourney.py`（标准起草、卡片裁决阶梯、不确定性队列、契约填充、CLI `--auto/build/run/verify`）。Agent 复核面也不同：二号线写 `adjudications.json`（嵌套对象含理由），本包只填一个扁平文件 `review_flat.json`（id → "include"/"exclude" 字符串；标准纠正写入同一文件的保留键 `__criteria__`，脚本起草的 `criteria.json` 为只读草稿、Agent 不编辑）。
3. **示例数据不同**：二号线样本是 RAG 生物医学问答（12 条）+ 针灸腰痛真值集（16 条）。本包样本换领域为戒烟聊天机器人干预（15 条，Z01–Z15），植入陷阱按本方法设计：DOI 解析器变体重复、medRxiv 预印本对、烹饪标题陷阱、「without a chatbot」对照研究、仅摘要相关 RCT、缺摘要、社论、动物研究（含 responder rate / abstinence rates 子串陷阱）、队列研究、编码损坏+缺年份、2013 里程碑、结局被后置否定、缺标题行。中文懒路径夹具亦为戒烟领域（C01–C04）。

## 真实运行（2026-12-09，本机执行，输出为实测）

### 样本全管线

命令：

```bash
cd ~/workspace/bohrium-challenge/zhouxi-lit-screening
python3 screen_tourney.py run --case sample/case.json --records sample/records.json --criteria sample/criteria.json --out-dir /tmp/zx_final
python3 screen_tourney.py verify /tmp/zx_final/result.json
```

关键输出（原文）：

```
{"identified": 15, "unprocessable": 1, "duplicates_removed": 2, "after_dedup": 12, "included": 6, "excluded": 6, "provisional_concluded": 4, "primary_exclusion_reasons": {"negated_core_slot": 2, "hard_exclusion:E-editorial": 1, "hard_exclusion:E-animal": 1, "soft_exclusion:E-year": 1, "outcome_negated": 1}, "primary_reasons_sum": 6, "conservation": {...all true}}
ranking: [(1, 'Z01', 3.817), (2, 'Z07', 3.817), (3, 'Z03', 3.817), (4, 'Z11', 0.7185), (5, 'Z12', 0.2824), (6, 'Z08', 0.0886)]
MISSING: review_queue=['Z08', 'Z05', 'Z14', 'Z06'] unfilled_contract_fields=[]
SELF_CHECK: PASS status=completed
VERIFY: PASS
```

锦标赛表（名次 / id / BT 评级 / 战绩 W-L-D / 层级 / 种子名次 / 位移）：

- 1 Z01 3.817 3-0-2 core_evidence 种子1 位移0
- 2 Z07 3.817 3-0-2 core_evidence 种子12 位移+10（仅摘要相关 RCT 被种子埋没、锦标赛浮现）
- 3 Z03 3.817 3-0-2 core_evidence 种子4 位移+1（荟萃分析；「abstinence rates」未误触发动物词）
- 4 Z11 0.7185 2-3-0 supporting 种子7 位移+3
- 5 Z12 0.2824 1-4-0 supporting 种子3 位移−2（编码损坏、缺年份，队列 high）
- 6 Z08 0.0886 0-5-0 pending_review 种子2 位移−4（缺摘要临时纳入）

前三名两两互平（边距均 ≤0.03），评级相同，靠写明的同分链（评级→胜场→直接性→id）分序——产物中战绩与逐对边距可复核，不冒充硬差距。

排除结论：Z05 negated_core_slot（烹饪陷阱：对象槽位「enrolled no smokers」被否定）；Z06 negated_core_slot + background_comparator（「without a chatbot」）；Z09 hard_exclusion:E-editorial；Z10 hard_exclusion:E-animal（真大鼠研究）；Z13 soft_exclusion:E-year 且进 recall_audit（2013 里程碑，directness 0.97）；Z14 outcome_negated（「smoking cessation was not an outcome」后置否定）。主原因和 = 6 = 排除数。

不确定性队列（均已结论）：Z12 include 0.26 high、Z08 include 0.25 high、Z05 exclude 0.5075 medium、Z14 exclude 0.3875 low、Z06 exclude 0.225 low。种子对照：top-5 误纳 = Z13（年份排除）；漏纳 = Z07（种子12→锦标赛2）、Z11（种子7→4）。稳健性：8 组权重扰动 top-k 平均 Jaccard 1.0、无边界记录。爆冷对决示例：Z07（种子12）正面击败 Z08（种子2，边距 0.32）与 Z11（种子7，边距 0.05）。

### 植入真值自测套件

命令：`python3 sample/selftest.py` → **51/51 checks PASS, ALL PASS**（原 47 项语义保留，新增 4 项 `__criteria__` 覆盖检查）。覆盖：

- **否定/极性**：前置否定「without a chatbot」、后置否定「was not an outcome」「was not assessed」、中文「未使用聊天机器人」四组单测全过；样本中 Z05/Z06/Z14 的排除结论均由极性驱动。
- **子串陷阱**：「rat」不命中「quit rate」「abstinence rates」、命中「Rats were exposed」三组单测全过（首跑曾因复数 es 规则误命中 rates 使 Z03/Z11 被动物规则误杀，已修为仅 s 复数并加单测锁定）。
- **重复版本**：Z02（https://doi.org/ 前缀 DOI）与 Z04（medRxiv 预印本，同题名同作者年份差 1）并入 Z01，簇冲突列出。
- **编码损坏/缺失字段**：Z12 摘要含替换字符 → encoding_damaged_fields=["abstract"]、层级降 supporting、队列 high；年份缺失注明「not inferred」；Z08 缺摘要临时纳入；Z15 缺标题计不可处理且审计表有行；Z07 type 空白按「randomly assigned」推断 rct 并引信号。
- **年份出处**：年份规则对 Z13 引用 record.year=2013；对 Z12（年份缺失）判 cannot_judge 而非推断。
- **中文懒路径**：中文问题 + 中文契约字段（排序结果/排除理由/流程计数/证据卡/不确定性/遗漏说明/状态）+ 任务文本标准转录（2015 年以来、排除动物、top5）：C01（中文）与 C02（英文）双语卡片同纳入；C03 动物排除；C04 年份排除并进召回审计；神秘字段如实 unfilled 降 partial 且 MISSING 点名；`review_flat.json` 为扁平 id→字符串映射（另带保留键 `__criteria__`），翻转 C04 后 build 裁定纳入、审计轨迹保留被替换的 soft_exclusion:E-year。
- **一扁平文件标准覆盖（新增 4 项）**：`__criteria__` 单测（threshold/top_k/facet_keywords_add 生效、未知字段审计为 ignored、基准 criteria 不被改动）；集成 `top_k: 2` 后基线 top-k 与 tournament_top_k_ids 同步变 2、`criteria_override_audit` 记录 5→2、标准哈希改变、stdout 打印 CRITERIA_OVERRIDE；`rules_remove: [E-year]` 后 C04 按规则纳入（reason_code 非 adjudicated）；手改只读草稿 `criteria.json`（top_k 改 99）被 build 忽略并在审计轨迹点名、生效 top_k 仍为起草值 5。
- **健壮性**：空输入 exit 0 且计数全零守恒；平台布局（技能复制到独立 weekly-skill 目录、cwd=/ 绝对路径 `--auto`）PASS；记录路径不存在时写 partial result.json 且 exit 1；重跑逐字节一致；verify 抓篡改的 flow 计数（included 改 99 → FAIL）。

### 干净临时目录验收

提交包组装后，把提交包的三个模块复制到干净临时目录 `/tmp/zx_accept/weekly-skill/`，以样本 case/records + 一份任务文本（排除动物与社论、2015 年以来、top 5）组装 `/input` 布局，从异 cwd（`/tmp`）依次运行主路径 `--auto`、`build`、`verify`。首轮验收发现一处真缺陷：槽位证据优先级让标题命中盖过摘要否定，烹饪陷阱 Z05 在自动起草标准下被纳入（7 纳入/5 排除）。已修为「摘要 present > 摘要 negated > 标题 present > 标题 negated」并加单测锁定（第 47 项检查）。复验输出：

```
INIT: identified=15 included=6 excluded=6 status=completed
MISSING: review_queue=['Z08', 'Z05', 'Z06', 'Z14'] unfilled_contract_fields=[]
SELF_CHECK: PASS
VERIFY: PASS
case_id: zhouxi-synthetic-case | status: completed | contract all present: True | unfilled: []
ranked: [(1, 'Z01'), (2, 'Z03'), (3, 'Z07'), (4, 'Z11'), (5, 'Z12'), (6, 'Z08')]
excluded: [('Z05', 'negated_core_slot'), ('Z06', 'outcome_negated'), ('Z09', 'hard_exclusion:E-editorial'), ('Z10', 'hard_exclusion:E-animal'), ('Z13', 'soft_exclusion:E-year'), ('Z14', 'outcome_negated')]
```

自动起草标准路径与显式标准路径给出相同的 6/6 纳排划分；result.json 含 case_id 与样本契约 14 字段全部（unfilled 为空）。

### 一扁平文件返工复验（2026-12-09，干净目录 `/tmp/zx_rework/`）

返工内容：`criteria.json` 改为脚本生成的只读草稿（`build` 重起草基准、手改被忽略并留痕）；标准纠正与裁决翻转统一写入同一个扁平文件 `review_flat.json`（保留键 `__criteria__` 承载分面关键词/规则/阈值/top_k 等覆盖，`build` 应用并写 `criteria_override_audit`）。把三模块复制到干净目录组装 `/input`（样本 case/records + 任务文本：排除动物与社论、2015 年以来、top 5），从异 cwd 依次运行 `--auto`、只改 `review_flat.json`（`__criteria__: {top_k: 3}` + 翻转 Z13 为 include）、`build`、`verify`，真实输出：

```
INIT: identified=15 included=6 excluded=6 status=completed
MISSING: review_queue=['Z08', 'Z05', 'Z06', 'Z14'] unfilled_contract_fields=[]
SELF_CHECK: PASS
CRITERIA_OVERRIDE: top_k: 5 -> 3
MISSING: review_queue=['Z08', 'Z05', 'Z06', 'Z14'] unfilled_contract_fields=[]
SELF_CHECK: PASS status=completed
VERIFY: PASS
case_id: zhouxi-synthetic-case | status: completed | unfilled: []
criteria_override_audit: [{'field': 'top_k', 'from': 5, 'to': 3, 'source': 'review_flat.json __criteria__'}]
top_k applied: 3 | baseline top_k: 3 | tournament_top_k: ['Z01', 'Z03', 'Z07']
ranked: [(1, 'Z01', 'card_directness'), (2, 'Z03', 'card_directness'), (3, 'Z07', 'card_directness'), (4, 'Z13', 'adjudicated'), (5, 'Z11', 'card_directness'), (6, 'Z12', 'card_directness'), (7, 'Z08', 'insufficient_info_title_card')]
flow: 15 identified, 7 included, 5 excluded
```

样本显式标准路径复跑结论不变：15 识别 → 6 纳入 / 6 排除，锦标赛序 Z01、Z07、Z03、Z11、Z12、Z08，`SELF_CHECK: PASS`、`VERIFY: PASS`，契约 14 字段齐全；自测 51/51 ALL PASS。

## 已知限制

- 分面起草是线索词表 + 双语概念扩展 + 语料佐证，词表外的对象/干预表述可能漏检；卡片以 cannot_judge 点名、队列兜底，Step 2 经 `__criteria__` 的标准核对与纠正仍是主要防线。
- 直接性是词面证据的深度加权而非语义证明；逐项提及每个维度的记录仍可能高分，纠正路径是双向证据 + 扁平文件翻转。
- Bradley-Terry 评级对互平集团只靠同分链分序；产物明示战绩、逐对边距与稳健性名次区间，边界记录应与邻居视为可互换。
- 种子对照的一致率以卡片管线为参照（案例不提供金标准），产物中已明示；稳健性只覆盖维度权重 ±0.1，不覆盖标准内容误读。
- 否定检测覆盖常见中英否定词（前置 40 字符窗 + 后置 was/is not、not assessed 等模式）；长距离或反讽否定仍需人工裁定。
