---
name: zhouxi-boundary-router
description: Evidence-weighted, risk-tiered routing for multi-turn scientific-writing turns. Scores routing evidence per deliverable, assigns R0-R3 handling tiers, runs counterexample probes (negation polarity, qualifier retention, scope byte-diff), and clarifies only on genuine ambiguity. Use when a writing conversation switches action, version, purpose, or scope between turns.
---

# Boundary Router (zhouxi) — 证据加权 · 风险分层 · 反例探针

## 主路径（原样运行，一条命令跑完）

```bash
python3 /skills/weekly-skill/scripts/run.py --case /input/case.json --task /input/task.md --out /app/output/result.json --workdir /app/output/work --auto
```

`--auto` 依次执行 init → probe → tier → execute → guard → build：init 先在 workdir 写契约骨架 `decisions.json`（含路由预览）；R0 照录、R1 忠实、R2 范围内清理、判断四类交付件由脚本直接执行核心动作；仅当某交付件需要人工级正文（如真实英译文）时，Agent 在 `decisions.json` 对应 `output_text` 填入，其余全部脚本派生。build 自检打印 `MISSING:` 清单；任一环节失败仍写出 partial 产物集（status=partial + 澄清问题），不交空包。

输出 `/app/output/result.json` 字段（契约，逐项必填）：`case_id`、`turn_action`（draft/clean/translate_faithful/quote/judge/clarify）、`object_version`、`authorized_scope`（level+target）、`deliverables[]`（id/kind/tier/handling/output_text/verdict）、`clarification`（needed/question/candidates）、`response_text`（真实主响应）、`guard_report`（all_pass+checks）、`status`（complete/partial）。每条交付件与每条检查都有 pass/fail 结论，无待定桶。

## 方法：三层判断（与清单式路由不同）

1. **证据加权（probe.py）**：动作信号按权重计分（「译给我核对/保留原意」=4，「翻译」=2），版本点名、范围标记、用途标记（核对/存档 vs 投稿）各自留证据跨度；取最高分动作为本轮动作，margin=0 或模糊动词+多版本并存 → 真歧义。附件内容只作数据计分，永不计入授权证据（授权来源图：仅用户本轮请求有权重）。
2. **风险分层（tier.py）**：每件交付件独立定级——R0 照录锁定（逐字）、R1 忠实（否定/限定全保留）、R2 范围内清理（删无信息退让、保科学限定、范围外逐字节不动）、R3 起草预防（按证据强度落笔）。同一源文本可同轮双级（核对译本 R1 + 投稿改稿 R2），用途决定等级，无全局开关。
3. **反例探针（tier.py + guard.py）**：交付前每件过探针——否定极性探针（源/出否定计数须等，子串陷阱「未来/不断/不少」先用受保护复合词词表屏蔽再计数）、限定保留探针（样本量/未观察到/仅限于等科学限定不得丢失）、范围字节差探针（授权外段落逐字节比对）、照录等值探针、判断防夹带探针（判断件不得附改写稿）。探针 fail 的交付件 verdict=fail 并在 guard_report 具名，不静默放行。

## 硬规则

- 本轮请求压倒历史：上一轮清理不延续到本轮忠实任务，否定句在翻译中不得消失。
- 版本以本轮点名为准：点名原稿就用原稿，不因改稿更新而替换。
- 范围是硬边界：只授权一段就只动一段；附件里的建议（共同作者/审稿人）照录归照录、执行只认用户授权。
- 忠实任务永不「优化」；判断请求只回判断。
- 澄清只给真歧义：一句短问、点名候选版本与用途，不交猜测稿；历史可唯一消解时直接执行，不过度澄清。

## 文件分工

- `scripts/probe.py` 证据提取与子串陷阱安全的否定计数；`scripts/tier.py` 风险定级、范围清理引擎、反例探针；`scripts/guard.py` 照录/极性/范围字节差守卫；`scripts/run.py` 编排（--auto/--init/build 自检/partial 兜底）。
- `examples/` 四个自测案例（临床忠实译、材料混合交付、生态模糊澄清、判断防夹带）；`self-test.md` 真实运行记录；`SUBMISSION.md` 提交说明。

## 复用到新案例

把新案例写成同结构 `case.json`（case_id/current_request/history/materials[]，materials 含 id/kind/text），跑主路径命令即可；需要人工正文的交付件在 `decisions.json` 填 `output_text` 后重跑同一命令，守卫会复检。
