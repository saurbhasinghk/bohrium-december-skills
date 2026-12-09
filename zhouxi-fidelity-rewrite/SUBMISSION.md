# SUBMISSION — 保真改写（zhouxi）

GitHub 公开链接（+5）：https://github.com/saurbhasinghk/bohrium-december-skills/tree/main/zhouxi-fidelity-rewrite
（同目录 `GITHUB_URL.txt` 第一行同此链接，第二行指定作品文件 `SKILL.md`。）

## 好任务

面向「编辑已圈定段落、作者需要可直接替换的成稿」这一类保真改写任务：
输入是带编号目标（固定案例 E01–E08、公开案例九处）与黄色高亮定位的
科研原稿 Word，产出是逐段可粘贴替换的改写稿加保真核对表。典型失败
有两类：一类是只删套话换近义词、表达没有真正变好；另一类是改得流畅
却悄悄改动事实、状态、否定、引文落点或论断力度。本 Skill 专治这两类：
先把每句「不能动的东西」抽成可机械核验的不变量账本，再在锁内做句级
重组、压缩与具体化，最后逐句审计并给出结论。不处理的情况：未编号
段落的润色（只读上下文）、判断「该不该改」、新增事实或替作者裁决
稿内冲突、借改写翻译语言。这个任务值得做，因为科研稿件的改写错误
代价不对称——一句流畅的误改（计划写成完成、相关写成因果、例外被
压缩掉）比一句套话有害得多，而「改得更好」与「改得不走样」必须
同时可核查，评审才有据可依。

## 好作品

入口 `SKILL.md` 置顶主路径：一条无占位符的绝对路径命令跑完整管线：

```
python3 /skills/weekly-skill/invariant_ledger.py pipeline --input-dir /input --workdir /app/work --outdir /app/output
```脚本从 `/input/case.json` 读取 `case_id`、
`output_contract` 与目标信息（兼容 `caseId`/`outputFields`/
`targetIds` 等常见字段写法），自动发现 `/input` 下的文稿
材料（`.docx`/`.txt`/`.md`/`.json`；case.json/task.md 明示
文件优先），结果直接写到 `/app/output/result.json`，`verify`
按 `--outdir` 定位结果。分工：脚本 `invariant_ledger.py`
（Python 标准库）负责读输入（.docx 以标准库解析段落、
.txt/.md 按 E0x 切分、.json 直读）、分句、抽取逐句不变量
账本（数字/单位整词多重集、否定极性与辖域、引用 token、
实体、状态/情态类、方向、条件、例外）、定位 AI 特征
（套话、重复、无数量支撑的空泛强化词、过载长句）、校验
候选句、破锁回退与组装 `result.json`；Agent 只填一个扁平
文件 `/app/work/rewrite.tsv` 的 `rewrite_sentence` 列做句级
受限改写。首跑即产出契约齐全的产物集（账本、AI 特征、
预填的 rewrite.tsv、逐句已有结论的 result.json 与人读
核对表，result.json 含 case_id 与每个 output_contract
字段），重跑同一命令完成校验组装并打印 `MISSING:`。
判断规则：硬锁破裂（数字/单位变化、否定翻转、引用改动或
移位、实体丢失、状态升级、相关变因果、方向翻转、条件/
例外丢失、过度删改、编码损坏）自动回退原文并记录，套话/
重复未减少判「需修复：改善不足」，每句必有最终结论、
无待定桶；状态按成功/部分完成如实汇总，无诚实来源的契约
字段保持 null 并被点名。复用到新案例只需换 `/input` 内容，
主路径命令不变（旧 `--input` 显式模式保留供自测）。

## 好效果

用自备方法/结果段落样例（`examples/methods_results_input.txt`，
E01–E08、10 句，含拟验证/待冻结、趋势重报与种子质量例外、
12 与 120 子串陷阱、作者—年份与 [12] 引用、相关与证明强度、
干旱条件、构造示例、mg/L 单位）以真实平台布局实测
（`/input/case.json`：case_id=P01、output_contract 为统一
五字段、targets E01–E08；脚本位于 `/skills/weekly-skill/`），
真实记录见 `self-test.md` 与 `trace-zhouxi-fidelity-rewrite.jsonl`：
新主路径首跑产出契约齐全产物集并给出 4 句「需修复：未改善」，
exit 2；故意改坏的 8 个候选（状态升级、方向翻转、否定翻转、
引用年份与编号改动、相关变因果、删条件过度删改、构造示例
变观测、单位 mg/L→g/L）全部被锁抓到并回退原文，exit 2；
填入 `examples/rewrite_filled.tsv` 重跑后 9 句通过、1 句
原样保留成立，status=成功，exit 0，`verify` 输出
`VERIFY: PASS`（result=/app/output/result.json）。自动发现
另测：变体字段写法（caseId/outputFields/targetIds）+ .docx
文稿发现跑通且 summary 契约字段被诚实填充；不可填契约
字段保持 null、打印 MISSING 并强制部分完成；空输入目录
仍产出完整产物集。陷阱线另测：引文移位、编码损坏句、
缺失目标均按预期处理（部分完成、MISSING 打印、不虚构）；
旧 `--input` 显式模式与新主路径的 replacements 逐项一致。
仍会失败或受限的情况：账本词表未覆盖的语义漂移（如同义
改写悄悄改变辖域）脚本判不了，须 Agent 对照原句自查；
生僻术语依赖引号/拉丁实体规则兜底；分句对极端标点混排
可能切错，结论会以逐句 verdict 暴露而非静默通过。未做
任何基准分数宣称，以上均为本机真实运行结果。
