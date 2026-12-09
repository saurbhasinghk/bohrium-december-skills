# 研究前沿与趋势分析 — Lifecycle State Machine Skill

## 好任务

科研人员判断一个方向"现在做到哪、往哪走、哪里还空着"，靠的是把同一主题下跨年份、跨子领域的文献放到一起看：产出在哪些年份抬升或回落，主题如何出现、合并、分裂和衰退，各阶段的代表作是谁，哪些问题被反复提出却始终没有可靠答案。现有工具的常见失败是把检索前若干条当"前沿"、把关键词热度当"趋势"、把术语换说法当"新兴主题"、把总被引最高当"代表作"、把"没检索到"当"研究空白"。本题的价值在于把这五种失败变成可检查的缺陷：趋势必须由可核对的年度分布支撑，演化必须说清何时因何变化，代表作必须覆盖各阶段且口径可说明，空白必须有排除证据而非检索遗漏。

## 好作品

本 Skill 用一条生命周期状态机路线交付四类可检查产物。`--auto` 一条绝对路径命令机械挖掘案例材料（JSON/JSONL/CSV/TSV/BibTeX/RIS/Markdown/PDF，含十六进制编码文本层；发表年份按线索锚定，被引年份与参考文献区年份不冒充发表年；UTF-8 乱码可修复则修复、不可修复则标记不丢弃），每条记录恰好一个结论（used / duplicate_merged / rejected_with_reason，守恒可验），随即真算趋势指标：Mann-Kendall + Theil-Sen 非参数趋势、Kleinberg 式突发区间扫描、logistic 扩散阶段、近/前期速率比，合成七态生命周期（NASCENT / EXPANDING / PLATEAU / CONTRACTING / EXTINCT_CANDIDATE / INSUFFICIENT_SUPPORT / INDETERMINATE_NO_BASELINE）。前沿判定要求扩张态、活跃突发、早期扩散与期刊扩散四信号齐备；无基线窗的语料一律 INDETERMINATE_NO_BASELINE，绝不凭近期存在判新兴。代表作按角色选取（originator / bridge / consolidator / challenger / frontier_marker / latest_activity），最新平局取最高被引速度，衰退线最新作只报"最新活动"不冒充前沿标记，无被引数据时明说速度不可判别。更名与继任用 IDF 加权的特征词相似度加桥接记录证据区分，共享通用词根的假更名被拦下。研究空白只产候选，须经 Agent 在唯一扁平文件 `review_flat.json` 中补齐排除证据（来源、检索式、日期、近失文献、主张边界）才升级为受支持空白。`build` 组装并打印 MISSING 清单自检，`verify` 从交付文件独立复算生命周期状态。`result.json` 含 case_id 与全部 output_contract 字段，填不了的字段为 null 并列入 unfilled、状态 partial，绝不编造。

## 好效果

与基础 Agent 的对照点在于可复算性：每条趋势结论都带 tau/p 值、突发区间、速率比区间与扩散阶段，评审可独立复算；守恒账目保证没有文献被静默吞掉；假更名、被引年份冒充、无基线判新兴、代表作平局取反、十六进制 PDF 静默丢失五类已知缺陷都有等价陷阱用例覆盖。自测 36/36 通过（`sample/selftest.py` 真跑）：合成固态电池语料 223 条中卤化物电解质判 NASCENT 且为唯一前沿（突发 2023–2025 LLR 6.752），枝晶抑制判 EXPANDING 但因无突发区间不判前沿，石榴石电解质判 CONTRACTING，聚合物电解质呈现绝对量持平而份额收缩的背离，nasicon 更名候选被正确识别（相似度 0.512、桥接记录 S221/S222）而 nasicon→卤化物只判继任；干净目录按主路径复跑 MISSING/SELF_CHECK/VERIFY 全过，两次运行逐字节一致。合成数据只证明机制，不证明任何真实领域的事实；真实案例的结论以平台固定案例的实际运行为准。
