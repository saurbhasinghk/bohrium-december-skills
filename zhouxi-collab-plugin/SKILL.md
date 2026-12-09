---
name: figure-provenance-collaboration
description: >-
  Build and operate a research-collaboration plugin for pre-submission
  figure verification — a figure maker registers each manuscript panel
  (e.g. Fig 2B) against its shared raw source image with an exact crop
  rectangle; the tool extracts the crop pixels and hashes them, so a
  co-author can verify the panel really comes from the claimed region,
  detect when a source file changed after the panel was made, and raise
  doubts as annotation threads anchored to the panel instead of
  exchanging screenshots and prose locations. Multi-user safety:
  role permissions (owner/maker/reviewer/viewer), optimistic-concurrency
  panel edits, a reviewer-closes rule, three-way merge of diverged
  workspace copies with explicit conflicts, and an append-only
  hash-chained audit log. Use when a team must hand a figure set from
  maker to reviewer with verifiable provenance, or when building a
  similar maker/reviewer research collaboration tool.
---

# FigureTrace — 配图溯源与裁剪核对协作插件

## 主路径（先跑这一条）

```bash
python3 /skills/weekly-skill/scripts/figlink.py --auto --case /input/case.json --task /input/task.md --input-dir /input --out /app/output --work /app/work
```

`--auto` 先写契约齐全的临时产物集（`result.json` status=partial 及全部
契约字段），再真跑双角色模拟核对管线（生成样例原图、注册配图小图、
审稿批注、裁剪像素哈希校验、双副本三方合并），最后组装正式产物并
自检打印 `MISSING:`。Agent 只需在 `/app/work/agent_fill.json` 一个扁平
文件里补协作场景描述与能力清单（已有完整默认值）。输入路径缺失时
拒绝覆盖已有好产物。`result.json` 写出即 exit 0，仅 `verify` 子命令
校验不通过时非零退出。

## 协作问题

题面第二个真实环节：PERIKLES 团队用 OMERO.figure 制显微图时把配图
与原始切片链接保存在一起；交稿前合作者要核对「图 2B 截的是原图的
哪一块」。没有工具时流程是：制图者发截图、口头描述位置、审稿者
在共享目录里翻原图逐块比对。三个可核实的摩擦：

1. **位置靠描述**：截图 +「左上那块」无法精确复现裁剪区域，审稿者
   找到的可能不是制图者截的那一块。
2. **原图会变**：共享目录里的原图被重新导出/覆盖后，已排版的小图
   可能已不对应任何现存原图区域，而无人察觉——这是配图可信度事故。
3. **疑问无锚点**：微信/邮件里的「图 2B 有个亮斑」无法定位到小图
   的具体裁剪，也无法追踪是否已解决、谁确认的。

FigureTrace 把每幅小图登记为 (原图, 精确裁剪矩形, 裁剪像素哈希)，
审稿者在同一登记上核对与批注；原图一变，校验立刻报
`STALE_SOURCE_CHANGED`。

## 运行时契约

- 输入：`/input/case.json`（读 `case_id` 与全部契约字段）、`task.md`，
  及共享原图与配图登记信息。
- 工作目录 `/app/work`；产物 `/app/output`：`result.json`（含
  `case_id` 与全部契约字段：status / plugin_name /
  collaboration_scenario / capabilities / verification_summary /
  real_use_evidence / trial_kit / artifacts / limitations /
  next_steps）、`panel_manifest.csv`、`verification_report.md`、
  `verification.json`、`merge_summary.json`、`simulated_run_log.txt`。
- 每幅小图必有结论（VERIFIED / VERIFIED_WITH_OPEN_QUESTIONS /
  BLOCKED_BY_REVIEW / STALE_SOURCE_CHANGED / CROP_MISMATCH /
  CROP_INVALID / SOURCE_MISSING），无待定桶。
- **严禁伪造真实使用证据**：双角色运行标注为自测模拟；真实合作者
  试用未完成时 `real_use_evidence.status=not_yet_obtained` 并随包
  提供试用包。

## 宿主平台说明（玻尔科学空间）

本题面向玻尔科学空间桌面客户端本地任务，接受 Skill/Agent/工作台
形态。本包以 Skill + 可运行核心引擎交付：`scripts/figlink.py`
（标准库实现，宿主无关），Skill 是本地任务中的 Agent 入口。官方
插件协议与兼容清单在题面飞书链接中；**声称桌面客户端兼容前须先
查兼容清单核对入口与接口（本地文件、命令执行、结果展示），并在
README 记录实测客户端版本**；若兼容清单要求打包形态（源码 .tgz
或导出插件 ZIP），以同一核心打包，引擎/测试/数据格式不变。

## 操作流程

### 1. 建工作区与角色
```bash
python3 scripts/figlink.py --workspace <ws> init --owner lin
python3 scripts/figlink.py --workspace <ws> add-user --as lin --user zhou --role reviewer
```
角色：owner（全权）、maker（登记原图/小图、回复批注）、reviewer
（批注、关闭批注、核对）、viewer（只读）。

### 2. 登记原图与小图（制图者）
```bash
python3 scripts/figlink.py --workspace <ws> add-source --as lin --id sliceA --file raw_slice_A.pgm
python3 scripts/figlink.py --workspace <ws> add-panel --as lin --panel Fig2B --source sliceA --x 12 --y 8 --w 20 --h 16 --label "treated field"
```
登记时真提取裁剪像素并哈希；裁剪越界/过小被拒；与已有小图重叠
给出像素级重叠警告；原图在登记后被改动则拒绝继续登记。

### 3. 审稿批注（合作者）
```bash
python3 scripts/figlink.py --workspace <ws> annotate --as zhou --panel Fig2B --severity concern --text "亮斑在原图里吗？"
python3 scripts/figlink.py --workspace <ws> respond --as lin --annotation A001 --text "在原图 (20,15)，已复验哈希"
python3 scripts/figlink.py --workspace <ws> close --as zhou --annotation A001 --verdict confirmed_ok
```
制图者不能关闭自己小图上的批注（reviewer 关闭）；blocking 批注
未关闭时该小图结论为 BLOCKED_BY_REVIEW。

### 4. 改裁剪（并发安全）
```bash
python3 scripts/figlink.py --workspace <ws> move-panel --as lin --panel Fig2B --x 14 --y 9 --w 20 --h 16 --expect-version 1
```
版本过期被拒并给出 CONFLICT 报告，绝不静默覆盖。

### 5. 双副本合并（各自改完再汇合）
```bash
python3 scripts/figlink.py --workspace <ws> merge --base <base> --a <copyA> --b <copyB> --out-dir <merged>
```
三方合并：无冲突改动并集；同一小图被两边不同改动 → 显式冲突
（保留基线、列入 merge_conflicts.json 待人裁决），不替任何一方
做主。

### 6. 校验与导出
```bash
python3 scripts/figlink.py --workspace <ws> verify
python3 scripts/figlink.py --workspace <ws> export --out-dir <out>
```
校验逐幅重提取裁剪像素比哈希、查原图哈希、汇总开放批注，给出
结论；导出 manifest CSV、核对报告 MD、校验 JSON。审计日志
`audit.jsonl` 哈希链，篡改在载入时检出。

## 设计规则

1. **溯源是像素级证据**：小图 ↔ (原图哈希, 裁剪矩形, 裁剪哈希)
   三元组，审稿者核对的是可复算的哈希，不是截图印象。
2. **原图变更即报警**：源文件字节变化 → STALE_SOURCE_CHANGED，
   不静默沿用旧登记。
3. **批注有锚点、有归属、有终局**：每条批注挂小图、署名、分级
   （question/concern/blocking），关闭须 reviewer 给 verdict。
4. **不静默覆盖**：小图编辑乐观并发；双副本合并冲突显式化。
5. **权限响亮失败**：越权拒绝并点名所需角色；viewer 只读。
6. **无锁定**：原图 PGM/PPM、登记 JSON、导出 CSV/MD/JSON，
   工作区为文本文件交接。

## 失败处理

| 情形 | 行为 |
|---|---|
| 裁剪越界 / 小于 4x4 | 拒绝登记，点名坐标与原图尺寸 |
| 原图登记后被改动 | 登记拒绝 / 校验报 STALE_SOURCE_CHANGED |
| 过期版本改裁剪 | CONFLICT 拒绝，不覆盖 |
| 制图者关自己小图的批注 | 拒绝，须 reviewer 关闭 |
| 双副本同小图分歧 | 合并冲突清单，保留基线待人裁决 |
| 审计日志被改 | 载入即报 chain broken，不提供状态 |
| 原图文件缺失 | 结论 SOURCE_MISSING（有结论，不悬空） |

## 效果评估

- 核对劳动：审稿者一条 `verify` 得到逐幅结论，不再逐块翻原图；
  疑问直接挂小图，省去截图往返与位置描述。
- 可信度：每幅小图可复算到原图区域；原图被覆盖当天即暴露，
  而非投稿后被问起。
- 成本：登记一幅小图一条命令；无服务维护；限制：核心仅
  PGM/PPM（TIFF/PNG 需转换步）、文件交接非实时多写。
