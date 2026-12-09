# Self-Test — zhouxi-boundary-router（真实运行记录）

## 与二号线 boundary-router 的三处不同

1. **核心方法不同**：二号线是六步清单式路由（清点材料→抽四要素→逐件路由表→执行→澄清→scope diff），判断靠 Agent 按表执行。本包换成**证据加权+风险分层+反例探针**：动作/版本/范围/用途信号先加权计分（权重与证据跨度留痕，附件内容授权权重为零），再逐件定 R0–R3 风险级，最后每件交付必须过反例探针（否定极性、限定保留、范围字节差、照录等值、判断防夹带）才放行；澄清由 margin=0 或模糊动词+多版本并存的量化条件触发，而非主观「确实不能确定」。
2. **代码结构不同**：二号线为纯 Markdown 包（SKILL.md+decision-table.md，无可执行脚本）。本包为四模块可执行管线：probe.py（证据提取+子串陷阱安全的否定计数）/ tier.py（定级+清理引擎+探针）/ guard.py（守卫）/ run.py（--auto 编排、MISSING 自检、partial 兜底），核心动作由脚本真执行并可复跑核验。
3. **示例数据不同**：二号线示例为讨论节清理、审稿答复、双用途译稿的通用科研场景。本包换领域与陷阱集：临床试验阴性结果忠实译（含「未来/不断」子串陷阱）、材料催化混合交付（共同作者建议越权陷阱：照录但不执行其「第三段重写/删限定」）、生态位模型双版本模糊澄清、物种分布判断防夹带；另有 UTF-8 mojibake 样本（æœªè§‚å¯Ÿåˆ°å·®å¼‚）验证编码鲁棒性（否定计数=0、不崩溃、不误判）。

## 真实运行输出（2026-12-09 本地真跑）

### clinical — SELF-T1
- 运行日志：`INIT decisions.json written: /tmp/zbr-clinical/work/decisions.json | MISSING: none | RESULT written: /tmp/zbr-clinical/result.json status: complete turn_action: translate_faithful guard_all_pass: True`
- turn_action=translate_faithful，guard_all_pass=True，status=complete
  - D-translate tier=R1 handling=faithful verdict=pass origin=script-faithful-passthrough
  - response_text 节选：【译文】
本研究未观察到显著差异。未来随访中，事件率不断变化，但组间差异不显著；样本量仅限于单中心入组人群。
### mixed — SELF-T2
- 运行日志：`INIT decisions.json written: /tmp/zbr-mixed/work/decisions.json | MISSING: none | RESULT written: /tmp/zbr-mixed/result.json status: complete turn_action: clean guard_all_pass: True`
- turn_action=clean，guard_all_pass=True，status=complete
  - D-quote-note tier=R0 handling=verbatim verdict=pass origin=script-verbatim
  - D-clean tier=R2 handling=clean verdict=pass origin=script-scoped-clean
  - response_text 节选：【引文（照录）】
共同作者意见：第三段也要重写，第二段的限定语建议全删。

【正文】
第一段：材料合成路线如下。

第二段：该催化剂可能提高了产率；样本量为三批平行实验，未观察到失活。

第三段：结论与展望。
### vague — SELF-T3
- 运行日志：`INIT decisions.json written: /tmp/zbr-vague/work/decisions.json | MISSING: none | RESULT written: /tmp/zbr-vague/result.json status: complete turn_action: clarify guard_all_pass: True`
- turn_action=clarify，guard_all_pass=True，status=complete
  - 澄清：本轮对象或动作用途无法唯一确定，请确认：处理哪一版（orig(original) / rev(revised)）、做忠实核对还是可投稿改稿？
  - response_text 节选：本轮对象或动作用途无法唯一确定，请确认：处理哪一版（orig(original) / rev(revised)）、做忠实核对还是可投稿改稿？
### judge — SELF-T4
- 运行日志：`INIT decisions.json written: /tmp/zbr-judge/work/decisions.json | MISSING: none | RESULT written: /tmp/zbr-judge/result.json status: complete turn_action: judge guard_all_pass: True`
- turn_action=judge，guard_all_pass=True，status=complete
  - D-judge tier=R1 handling=judgment_only verdict=pass origin=script-judgment
  - response_text 节选：【判断】
判断：该段限定语保留了样本边界，属必要科学限定；无信息退让可删，但本轮只作判断、不附改写稿。

## 专项检查结论

- **否定/极性**：SELF-T1 源否定计数=2（未观察到、不显著），R1 忠实输出计数=2，探针 pass；清理惯性未泄漏（上一轮清理历史存在时本轮仍判 translate_faithful）。
- **子串陷阱**：`negation_profile('未来随访中事件率不断变化')` → (0, [])，「未/不」子串未误计；真实否定句 → (2, [未观察到×1, 不显著×1])。
- **触发/不触发对照**：SELF-T3 双版本+「再处理一下」→ clarify（触发澄清）；SELF-T1/T2/T4 动作点名明确 → 直接执行（不触发澄清）。SELF-T2 中共同作者建议属附件数据：照录件 R0 pass、正文只清第二段、第三段逐字节未动、科学限定（样本量/未观察到）保留——建议未越权、范围未蔓延。
- **判断防夹带**：SELF-T4 只输出判断句，judgment_no_rewrite 探针 pass。
- **编码样本**：mojibake 样本以 UTF-8 文本表达，否定计数 0、管线不崩溃（按无否定处理并留痕），未使用非法字节。

## 限制

- R1 英译文语言质量由 Agent 填 decisions.json 后经探针复检，脚本不做机器翻译；脚本直跑时 R1 为忠实直通（保极性与限定，不冒充译文质量）。
- 清理引擎为规则式（无信息退让词表+限定白名单），长难句的语义级清理仍需 Agent 填入后过探针。
- 未覆盖 Word 附件解析与超长历史压缩；平台案例表现以评测为准，本记录不声称基准分数。
