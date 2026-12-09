# 多文档比较与整合（zhouxi 版：主张图 + 版本时间线 + 来源谱系）

GitHub 公开链接（+5 分）：https://github.com/saurbhasinghk/bohrium-december-skills/tree/main/zhouxi-multi-doc-compare

## 好任务

同一研究问题下读多篇论文时，最容易被结构化比较掩盖的三类错误是：
同一篇论文的预印本与正式版数值不同（82% 被更正为 74%），被当成
两篇独立论文「冲突」或被平均掉；综述转引了某篇的数值，被数成
第二个独立来源，制造虚假共识；结论从「未观察到」软化成「减弱但
未消除」，被读成前后一致。本题要求对得齐、填得准、说得清、查得回，
而版本漂移与来源独立性正是「说得清」里最常被漏掉的两层：差异
来自版本更正、条件不同还是真冲突，支撑结论的到底是几个独立
来源。把这三层做成可复核的图结构，值得单独做一套工作流。

## 好作品

本 Skill 以**主张图**为主线（不是字段矩阵驱动）：

- **主张槽位抽取**：Agent 只填一个扁平文件 `claims.jsonl`——
  doc 记录（日期、版本、supersedes、cites）、claim 记录（槽位、
  数值/极性/情态/范围、精确锚点 source_document_id+paragraph_id+
  原文短引、任务/材料/数据集/指标定义/预算条件）、gap 记录
  （不可读材料）。无锚、编码损坏的行被隔离并点名结论，不入图。
- **主张图边与冲突严重度**：脚本 `graph_core.py` 按精确槽位+
  指标定义指纹分组（同名异义拆槽、子串永不合并），词边界极性
  复核（unstable≠stable、「no … observed」判 absent，误标打
  polarity_text_mismatch 旗），合成前先测 task/material/dataset/
  metric_definition/budget/单位族可比性（不过关记 noncomparable、
  永不池化），可比对生成 consistent/conflict/partial_conflict/
  elaboration 边并按相对差分级严重度（minor/moderate/major/
  critical，极性翻转记 major）。
- **版本/时间线差异**：supersedes 链把同一谱系的版本按日期排序，
  输出数值漂移（如 82%→74%，−8 点）与极性软化（absent→reduced）；
  被新版取代的主张标 superseded、排除出当前裁决但保留可见，
  不冒充独立冲突。
- **来源谱系与独立佐证**：转引主张的证据根是被引文档的谱系根，
  槽位结论数独立谱系根而非文档数（consensus_independent /
  contested / partially_contested / single_lineage /
  noncomparable_only / insufficient_independent_evidence）；
  多数投票永不用作真相。
- **无待定桶**：每条主张、每条边、每个槽位、每个 doc×slot
  沉默单元格（reported / silent_not_reported / silent_unreadable /
  silent_out_of_scope）都有结论字符串；「无法判断」以命名结论
  表达。一条命令 `--auto` 先写契约齐全的临时产物集再构建，
  自检打印 MISSING 清单，`--verify` 独立复算并拦截手改单元格。

输入：/input/case.json + task.md + comparison-workorder.json +
全部语料；输出：/app/output/result.json（case_id +
output_contract 全部字段）+ claim-graph.json/.md、slot-matrix.csv、
timeline.json/.md、lineage.json、slot-conclusions.json、
synthesis.md、coverage.md 及随包 claims.jsonl（可复跑）。
适用：含多版本（预印本/正式版/更正）与综述转引的论文集整合；
限制：不可通约的文档只交付 noncomparable 图与原因，不强行合成。

## 好效果

自测（四篇虚构锂硫电池文档，见 self-test.md）真实运行结果：

- **版本漂移与真冲突被分开**：预印本 82%→正式版 74% 判为
  时间线漂移 −8 点并排除出当前裁决；74% vs 独立复现 45%
  （相对差 0.39）判 major 冲突、槽位 contested——基础 Agent
  最容易把前者当冲突、把后者平均掉。
- **转引不算独立来源**：2025 综述重复 74% 被判 cited_repeat
  （6 条转引边），槽位独立根仍为 2 而非 3，虚假共识被堵住。
- **极性陷阱被词边界复核拦截**：「unstable」不被读成 stable；
  故意误标极性的场景测试被打 polarity_text_mismatch 旗并降
  partial；「no shuttle effect」→「reduced but not eliminated」
  被识别为版本间软化，当前裁决为 partially_contested。
- **同名异义拆槽**：capacity 按「每克硫」与「每电极面积」拆为
  两个槽位分别结论，不跨定义比较；预算不同（lab vs pilot）
  的场景对判 noncomparable 并注明阻断键。
- **坏输入不零产物**：编码损坏行与缺 paragraph_id 行被隔离
  点名，其余 16 条主张照常建图，SELF_CHECK PASS、VERIFY PASS；
  未知契约字段诚实 unfilled；CSV 手改被 verify 点名拦截；
  重跑逐字节一致。

正式效果以平台 3 个固定案例的基础 Agent / Skill Agent 对照
运行为准；本包不预制答案，自测材料为虚构示例并已标注，
计数均为真实运行输出（16 主张、18 边、3 条时间线链、
隔离 2 行）。

## 与二号线作品的区别

核心方法不同：二号线以共同字段矩阵+两两判定为中心，本版以
主张图边+冲突严重度+版本时间线漂移+来源谱系独立根为中心，
版本更正与转引重复是头等公民而非注释。代码结构不同：二号线
为根目录单脚本按篇抽取 JSON 驱动，本版为 scripts/ 双模块
（run_pipeline 入口 + graph_core 图核心），Agent 只填一个扁平
JSONL。示例数据不同：二号线为 TiO2 光催化染料四文档，本版为
锂硫电池 S@CNT 预印本→正式版→独立复现→综述四文档。
