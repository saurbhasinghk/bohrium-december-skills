# 示例图谱：锂电正极材料（自测虚构材料）

- 主题：正极材料改性对循环稳定性与热稳定性的证据图谱
- 方法：证据锚定三元组 + 本体轻规范化 + 路径解释查询
- 状态：ok
- 实体 15 · 接受三元组 13 · 驳回/降级 1 · 决策 10 · 冲突结论 1 · 执行查询 4

## 来源

- paper-B1：石墨烯包覆磷酸铁锂的循环性能（虚构）（10.0000/sample-b1，2024）
- paper-B2：三元正极NMC811的热稳定性与循环（虚构）（10.0000/sample-b2，2023）

## 实体（每条均有结论）

- n001 磷酸铁锂 [material] 别名=['LiFePO4', 'LFP'] 来源=['paper-B1'] 结论=accepted
- n002 石墨烯包覆磷酸铁锂 [material] 别名=['G-LFP'] 来源=['paper-B1', 'paper-B2'] 结论=accepted
- n003 水热法 [method] 别名=无 来源=['paper-B1'] 结论=accepted
- n004 碳包覆 [method] 别名=无 来源=['paper-B1'] 结论=accepted
- n005 容量保持率 [metric] 别名=无 来源=['paper-B1', 'paper-B2'] 结论=accepted
- n006 循环稳定性 [concept] 别名=无 来源=['paper-B1'] 结论=accepted
- n007 倍率性能 [metric] 别名=无 来源=['paper-B1'] 结论=accepted
- n008 石墨烯包覆 [method] 别名=无 来源=['paper-B1'] 结论=accepted
- n009 锂离子扩散系数 [metric] 别名=无 来源=['paper-B1'] 结论=accepted
- n010 锂离子 [concept] 别名=无 来源=['paper-B1'] 结论=accepted
- n011 镍钴锰酸锂 [material] 别名=['NMC811'] 来源=['paper-B2'] 结论=accepted
- n012 NMC [concept] 别名=无 来源=['paper-B2'] 结论=accepted
- n013 共沉淀法 [method] 别名=无 来源=['paper-B2'] 结论=accepted
- n014 铝掺杂 [method] 别名=无 来源=['paper-B2'] 结论=accepted
- n015 热失控起始温度 [metric] 别名=无 来源=['paper-B2'] 结论=accepted

## 接受三元组

- t001 石墨烯包覆磷酸铁锂 -[has_result]-> 容量保持率（paper-B1/b1-p03「G-LFP在1000次循环后容量保持率为91.2%」）结论=accepted
- t002 磷酸铁锂 -[has_result]-> 容量保持率（paper-B1/b1-p03「未包覆LFP为78.5%」）结论=accepted
- t003 碳包覆 -[improves_metric]-> 容量保持率（paper-B1/b1-p01「2021年，Wang等人报道碳包覆可将LFP的容量保持率提高至95%（500次循环）」）结论=accepted
- t004n 石墨烯包覆 -[no_effect_on]-> 倍率性能（paper-B1/b1-p04「石墨烯包覆并未提高材料的倍率性能，5C放电容量与对照无显著差异」）结论=accepted_negated_finding
- t005 水热法 -[prepares]-> 石墨烯包覆磷酸铁锂（paper-B1/b1-p02「采用水热法制备石墨烯包覆磷酸铁锂（G-LFP）」）结论=accepted
- t006 容量保持率 -[measures]-> 循环稳定性（paper-B1/b1-p03「以容量保持率表征循环稳定性」）结论=accepted
- t007 锂离子扩散系数 -[measures]-> 锂离子（paper-B1/b1-p05「锂离子扩散系数经GITT测得为2.1×10⁻¹⁰ cm²/s」）结论=accepted
- t008 石墨烯包覆磷酸铁锂 -[has_result]-> 容量保持率（paper-B2/b2-p04「在2C、1000次循环后测得容量保持率85.4%」）结论=accepted
- t009 铝掺杂 -[has_result]-> 容量保持率（paper-B2/b2-p03「铝掺杂NMC811在2C、1000次循环后容量保持率为88.0%」）结论=accepted
- t010 共沉淀法 -[prepares]-> 镍钴锰酸锂（paper-B2/b2-p02「采用共沉淀法制备NMC811」）结论=accepted
- t011 镍钴锰酸锂 -[part_of]-> NMC（paper-B2/b2-p01「NMC811是其中镍含量80%的配比」）结论=accepted
- t012 铝掺杂 -[improves_metric]-> 热失控起始温度（paper-B2/b2-p05「铝掺杂使热失控起始温度由180℃提高至205℃」）结论=accepted
- c001 石墨烯包覆磷酸铁锂 -[contradicts]-> 容量保持率（paper-B1/b1-p03「G-LFP在1000次循环后容量保持率为91.2%」）结论=accepted_derived_contradiction

## 驳回/降级三元组（逐条结论）

- t004 石墨烯包覆 -[improves_metric]-> 倍率性能 结论=rejected_negated 原因=evidence quote is negated; positive predicate improves_metric does not hold

## 归一决策

- ['磷酸铁锂', 'LiFePO4']：merged（原文括号给出化学式并定义简称：磷酸铁锂（LiFePO4，下称LFP））
- ['磷酸铁锂', 'LFP']：merged（原文以“下称LFP”显式定义简称）
- ['石墨烯包覆磷酸铁锂', 'G-LFP']：merged（原文括号定义：石墨烯包覆磷酸铁锂（G-LFP））
- ['镍钴锰酸锂', 'NMC811']：merged（原文括号给出英文缩写：镍钴锰酸锂（NMC811））
- ['磷酸铁锂', '石墨烯包覆磷酸铁锂']：keep_separate（substring trap: normalized '磷酸铁锂' is contained in '石墨烯包覆磷酸铁锂'; containment is not identity, longest-match keeps them apart）
- ['LFP', 'G-LFP']：keep_separate（substring trap: normalized 'lfp' is contained in 'glfp'; containment is not identity, longest-match keeps them apart）
- ['石墨烯包覆磷酸铁锂', '石墨烯包覆']：keep_separate（substring trap: normalized '石墨烯包覆' is contained in '石墨烯包覆磷酸铁锂'; containment is not identity, longest-match keeps them apart）
- ['锂离子扩散系数', '锂离子']：keep_separate（substring trap: normalized '锂离子' is contained in '锂离子扩散系数'; containment is not identity, longest-match keeps them apart）
- ['NMC811', 'NMC']：keep_separate（substring trap: normalized 'nmc' is contained in 'nmc811'; containment is not identity, longest-match keeps them apart）
- ['锂离子', '磷酸铁锂']：keep_separate（锂离子是传输物种，磷酸铁锂是正极材料；名称子串重叠但对象不同）

## 矛盾边结论

- ['t001', 't008'] [contradiction_confirmed] same metric, same recorded conditions, different values; both kept, neither adjudicated nor averaged

## 查询

- 路径解释：石墨烯包覆磷酸铁锂 到 循环稳定性 如何经证据边相连？ → found_stated
- 证据审计：指标 容量保持率 的全部结论（按来源分组）？ → found
- 跨篇对齐：哪些实体被多个来源共同锚定？ → found
- 矛盾边结论：哪些结论互相冲突或条件不同？ → found

## 覆盖率

- paper-B1：1.000（未覆盖：无）
- paper-B2：1.000（未覆盖：无）

## 不确定性

- triple t004 concluded rejected_negated: evidence quote is negated; positive predicate improves_metric does not hold
