# SUBMISSION — 文献文档解析（zhouxi 线）

## 好任务

科研 PDF 解析的真实痛点不是"提不出文字"，而是提出来之后没人敢用：
双栏串行、页眉混进正文、表格单元格归属错位、公式符号失真、乱码行被
静默吞掉、参考文献年份对不上。下游的翻译、问答、知识提取一旦吃到
拼接错的句子或丢了行的文本，错误会一路放大且无从追溯。本题要求把
一份 PDF 解析成可复核的结构化结果：提得全、排得对、拆得清、核得回。
本作品把"核得回"做成可证明的：每一行源文本都有台账记录和结论，
完整性由回环证明（源行集合 = 已记账行集合）当场验证，而不是靠
自述保证。

## 好作品

Skill 安装于 `/skills/weekly-skill`，主路径两条绝对路径命令：

1. `python3 /skills/weekly-skill/parse_main.py --auto` — 读取
   `/input/case.json` + `/input/task.md` 与 `/input/` 中的真实材料
   （PDF 本体，或提取文本/版面 JSON），完成解析并写出契约齐全的
   临时完整产物集：`/app/output/result.json`（case_id + 全部
   output_contract 字段 + status/evidence/uncertainties）、
   `/app/output/ledger.json`（完整解析与行台账）、
   `/app/output/document.md`（带锚点的阅读顺序渲染），同时打印
   `MISSING:` 清单并生成唯一扁平复核文件
   `/app/work/review_flat.json`。
2. Agent 只编辑这一个扁平文件（行结论修正、乱码修复接受/拒绝、
   单元格修正、契约字段覆盖），再运行
   `python3 /skills/weekly-skill/parse_main.py --build` 组装终版、
   自检并打印 `VERIFY PASS/FAIL` 与 `MISSING:` 清单。

核心方法（脚本真做核心动作，Agent 只做复核裁决）：

- **行台账 + 编码审计**：每行先过编码审计（替换字符、控制字符、
  C1 控制、UTF-8 误解码 mojibake、符号汤），损坏行保留逐字原文、
  给出修复候选与置信度、结论为 damaged，绝不静默丢弃；修复仅在
  Agent 于扁平文件接受后生效。非严格 UTF-8 文件逐行标损并大声
  声明。
- **XY-cut 递归切分定阅读顺序**：版面输入按 x 投影最宽空白谷切栏、
  y 投影切带，跨栏行作分隔符，每次切分记入 cut_log 可复核。
- **表格栅格重建**：题注锚定的行块重建为单元格栅格——列数取最宽
  行、短行中超宽单元格推断 colspan（规则明示、标记
  span_inferred）、缺失尾格以 empty_in_source_row 结案不编造文本、
  多层表头与表头单位、跨页续表按列签名拼接裁决；表注按子句做
  否定优先的显著性极性判定（"不显著"不被读成"显著"）。
- **公式分词保真**：希腊字母带名（α→alpha）、上下标成 token、
  输出 LaTeX 式重构与符号清单，编号公式与正文"式（n）"互链。
- **参考文献溯源**：年份必须逐字出现在条目原文中并注明出处；
  正文引用年份与条目年份不一致时结案为 year_mismatch_flagged。
- **回环完整性证明**：源行 id 集合与已记账行 id 集合逐一对账，
  缺失/多余即 VERIFY FAIL 并点名行号。每个元素带
  {page, line_start, line_end} 锚点，锚点覆盖率实测报告。
- **失败兜底**：任何失败都写出 partial 产物集（status
  unable-to-judge、原因、契约字段诚实 null 并注明），stdout 大声
  打印 PARTIAL，绝不静默吞错。扫描页报 empty_page 并声明需 OCR，
  不编造文字。

适用条件：双栏/多栏论文、含表格公式的科研 PDF、提取文本或版面
JSON；Python 3 标准库即可，无安装步骤、无网络依赖。限制明示：
PDF 提取器不做 OCR、行宽近似；文本模式的跨列推断为明示启发式，
可用锚点快速抽查；公式为 token 级重构而非完整 LaTeX。

## 好效果

自测（`sample/selftest.py`，干净目录按平台布局真跑，52/52 PASS，
详见 `self-test.md`）：

- 文本样本（中文钙钛矿论文，含缺页、mojibake 行、子串陷阱、年份
  陷阱）：36 行源文本回环证明成立、锚点覆盖率 1.0；表1 四列与
  单位正确、合计行 colspan=3 推断成立、表注双极性（不显著/显著）
  分子句判对；公式 (1) 希腊字母 α/β 分词与 LaTeX 重构正确；
  参考文献 [2] 正文引用 2022 与条目 2023 不一致被标记；
  "试图1次"未误判为图引用、含"参考文献"的正文句未误判为标题；
  契约 11 字段中 10 个由解析填充、1 个源中不存在的字段诚实 null
  并注明原因，MISSING 清单如实打印。
- 版面样本（右栏行在文件中先于左栏存储）：XY-cut 还原左栏先于
  右栏，切分日志含 vertical cut 记录。
- 扁平文件复核：接受 mojibake 修复后损坏行恢复为正文且审计留痕；
  契约覆盖生效；重复运行 result.json 逐字节一致。
- 异常样本：损坏 JSON 输入走 partial 路径，status
  unable-to-judge、case_id 正确、PARTIAL 大声打印。

与基础 Agent（无 Skill）相比，增益在于：阅读顺序由算法切分而非
模型猜测、完整性由行级对账证明而非自述、编码损坏逐行审计而非
静默丢失、表格归属与公式符号结构化输出而非压成散文、每个结论
可指回页码与行号复核。以上均为可复跑的运行证据（selftest 输出），
非文字自述。
