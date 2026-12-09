# 科研资料库与文件管理 — Work-Graph Library Vault

## 好任务

科研资料库的真实故障不是「文件放错文件夹」，而是断链：名叫 final 的
文件其实是评审前旧稿、大家引用的别名指向已被替代的版本、元数据
清单里有图在盘上却找不到、盘上有文件清单里却没记录、文件名被
Windows 拷贝弄成乱码、子串搜索把 finalized 数据集误判成 final
版本。半年后这批资料要能被找到、被信任、被交接，靠的是内容证据
与可复跑的记录，而不是一次自信的批量改名。本题的组织方案例正是
真实文件库修复：真实文件、别名、行政版本注记、元数据、检索问题
与索引恢复操作——本作品逐项对准这些故障。

## 好作品

一条绝对路径命令跑完整管线：
`python3 /skills/weekly-skill/library_vault.py --auto --case /input/case.json --input-dir /input --work-dir /app/work --out-dir /app/output`。
脚本真扫描真实文件（SHA-256 按字节计算、魔数嗅探真实类型）、按
token 边界解析文件名标记（子串陷阱逐条记录）、修复乱码文件名、
把文件聚成逻辑作品并按「行政注记 > 版本号 > final 标记 > mtime」
重建版本 DAG、修复别名漂移、双向结论孤儿（引用缺失/在盘无记录）、
把文件真复制进 `works/<work>/{current,history,assets}/` 保险库树
并逐件复核哈希（碰撞哈希后缀、永不覆盖）、从文件本身重建倒排
索引并回答检索问题。产物含契约齐全的 `result.json`（case_id +
全部 output_contract 字段）、manifest、作品图谱、别名/孤儿报告、
检索答案、操作日志与落位后的 library 树。每条记录只有一个结论
处置（PLACED_CURRENT/HISTORY/ASSET、DUPLICATE_OF、HOLD_UNREADABLE、
MISSING_REFERENCED、TASK_MATERIAL），没有待定桶。Agent 只改一个
扁平文件 `decisions_flat.json`，`build` 重跑打印 MISSING 清单，
`verify` 从产物独立复核。适用：真实文件库修复、交接归档、索引
恢复、版本链修复、库内检索；仅有 inventory 时自动降级为虚拟
落位并明说。

## 好效果

自测样本（14 个真实文件 + 断链，含行政注记推翻 mtime、渲染 PDF
落位碰撞、finalized/年份子串陷阱、乱码文件名、双向孤儿、别名
漂移、已合规布局、5 个检索问题）32/32 断言通过：16 条记录全部
得出结论，12 件落位逐件哈希复核通过，版本头正确判为 v10（而非
mtime 最新的 final 文件），4/5 问题答对、1 个结论为 NO_MATCH 并
给出检索范围，重复运行 manifest 逐字节一致，verify 独立复核
PASS。与基础 Agent 相比，增益在可核验性：每条结论带证据（哈希、
边 basis、陷阱记录、操作日志），他人可按 manifest 逆向还原并
复跑核对；失败不静默——hold、缺失引用、未答问题全部进 MISSING
清单，管线异常也写契约齐全的 partial 产物集。
