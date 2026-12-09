"""Tournament: hypothesis survival rounds, conflict adjudication, claims, gaps.

Each hypothesis ends with a conclusion: survives / survives_scoped /
eliminated / insufficient_evidence. No hypothesis is left pending.
Conflict rule: disjoint numeric condition ranges -> both sides survive
scoped; same conditions -> quality-weighted vote, loser eliminated as a
general claim but retained as a scoped minority note.
"""
import statistics

QUALITY_W = {"high": 3, "moderate": 2, "low": 1}
TIER_W = {"A": 3, "B": 2, "C": 1, "D": 0, "U": 0}


def weight(ev):
    return QUALITY_W.get(ev["quality"], 0) + TIER_W.get(ev["tier"], 0)


def ranges_disjoint(a_vals, b_vals):
    if not a_vals or not b_vals:
        return False
    return max(a_vals) < min(b_vals) or max(b_vals) < min(a_vals)


def adjudicate(evidence):
    supports = [e for e in evidence if e["usable"] and e["direction"] == "supports"]
    contras = [e for e in evidence if e["usable"] and e["direction"] == "contradicts"]
    mixed = [e for e in evidence if e["usable"] and e["direction"] == "mixed"]
    if not supports or not contras:
        return None
    s_conds, c_conds = {}, {}
    for e in supports:
        for k, v in e["conditions"].items():
            if isinstance(v, list) and v and isinstance(v[0], (int, float)):
                s_conds.setdefault(k, []).extend(v)
    for e in contras:
        for k, v in e["conditions"].items():
            if isinstance(v, list) and v and isinstance(v[0], (int, float)):
                c_conds.setdefault(k, []).extend(v)
    disjoint_keys = [k for k in set(s_conds) & set(c_conds) if ranges_disjoint(s_conds[k], c_conds[k])]
    s_w = sum(weight(e) for e in supports)
    c_w = sum(weight(e) for e in contras)
    if disjoint_keys:
        resolution = "condition_scoped"
        note = f"条件参数 {disjoint_keys} 区间不重叠：支持侧 { {k: sorted(set(s_conds[k])) for k in disjoint_keys} }，反驳侧 { {k: sorted(set(c_conds[k])) for k in disjoint_keys} }；双侧各保留为带条件范围的子结论。"
        settling = f"在 {disjoint_keys[0]} 的中间区间重复同一指标测量，定位分层边界。"
    elif s_w != c_w:
        resolution = "quality_leaning"
        lean = "supports" if s_w > c_w else "contradicts"
        note = f"同等条件（无不重叠参数）下质量加权支持 {s_w} vs 反驳 {c_w}，倾向 {lean}；弱侧保留为少数意见，不删除。"
        settling = "同条件独立重复实验（预注册指标与样本量）可定案。"
    else:
        resolution = "unresolved"
        note = f"同等条件且加权势均力敌（{s_w} vs {c_w}），裁定为未决；双方证据均保留。"
        settling = "需要同条件大样本重复或原始数据再分析；当前不得取一方为定论。"
    return {"resolution": resolution, "support_ids": [e["id"] for e in supports],
            "contra_ids": [e["id"] for e in contras], "mixed_ids": [e["id"] for e in mixed],
            "support_weight": s_w, "contra_weight": c_w,
            "disjoint_condition_keys": disjoint_keys, "note": note,
            "settling_evidence": settling,
            "conclusion": f"冲突裁定={resolution}。"}


def numeric_synthesis(evidence):
    by_ind = {}
    for e in evidence:
        if not e["usable"]:
            continue
        for v in e["values"]:
            key = (v["indicator"], v["unit"], e["direction"])
            by_ind.setdefault(key, []).append(v["value"])
    out = []
    for (ind, unit, direction), vals in sorted(by_ind.items()):
        out.append({"indicator": ind, "unit": unit, "direction": direction,
                    "n": len(vals), "min": min(vals), "max": max(vals),
                    "median": statistics.median(vals),
                    "conclusion": f"{ind}（{direction}）{len(vals)} 个数值：{min(vals)}–{max(vals)}{unit}，中位 {statistics.median(vals)}{unit}。"})
    return out


def run_tournament(hypotheses, evidence, adj):
    supports = [e for e in evidence if e["usable"] and e["direction"] == "supports"]
    contras = [e for e in evidence if e["usable"] and e["direction"] == "contradicts"]
    mech = [e for e in evidence if e["direction"] == "descriptive"]
    s_src = {e["record_id"] for e in supports}
    c_src = {e["record_id"] for e in contras}
    rounds = []
    verdicts = {}
    # Round 1: direction census
    rounds.append({"round": 1, "name": "方向普查",
                   "conclusion": f"可用支持 {len(supports)} 条/{len(s_src)} 来源，可用反驳 {len(contras)} 条/{len(c_src)} 来源，机制描述 {len(mech)} 条。"})
    # Round 2: condition stratification
    if adj and adj["resolution"] == "condition_scoped":
        verdicts["H1"] = ("eliminated", "无条件肯定被淘汰：支持证据只在特定条件区间成立。")
        verdicts["H2"] = ("survives_scoped", "条件分层假设存活：冲突由条件参数不重叠解释。")
        verdicts["H3"] = ("eliminated", "全面否定被淘汰：低条件区间的支持证据未被同条件反驳。")
    elif adj and adj["resolution"] == "quality_leaning":
        lean_sup = adj["support_weight"] > adj["contra_weight"]
        verdicts["H1"] = ("survives_scoped" if lean_sup else "eliminated",
                          "质量加权倾向支持，肯定假设以受限强度存活。" if lean_sup else "质量加权倾向反驳，肯定假设淘汰。")
        verdicts["H3"] = ("eliminated" if lean_sup else "survives_scoped",
                          "全面否定被淘汰（弱侧保留为少数意见）。" if lean_sup else "否定假设以受限强度存活。")
        verdicts["H2"] = ("insufficient_evidence", "无不重叠条件参数，条件分层假设证据不足。")
    elif adj and adj["resolution"] == "unresolved":
        verdicts["H1"] = ("insufficient_evidence", "同条件双向势均力敌，肯定假设不能定案。")
        verdicts["H3"] = ("insufficient_evidence", "同条件双向势均力敌，否定假设不能定案。")
        verdicts["H2"] = ("insufficient_evidence", "无条件分层证据。")
    elif supports and not contras:
        verdicts["H1"] = ("survives" if len(s_src) >= 2 else "survives_scoped",
                          "无可用反驳，肯定假设存活。" if len(s_src) >= 2 else "仅单来源支持，肯定假设受限存活。")
        verdicts["H3"] = ("eliminated", "无反驳证据支撑全面否定。")
        verdicts["H2"] = ("insufficient_evidence", "无反驳证据可检验条件分层。")
    elif contras and not supports:
        verdicts["H1"] = ("eliminated", "无可用支持，肯定假设淘汰。")
        verdicts["H3"] = ("survives" if len(c_src) >= 2 else "survives_scoped", "反驳证据占优，否定假设存活。")
        verdicts["H2"] = ("insufficient_evidence", "无支持侧可做条件分层。")
    else:
        for h in ("H1", "H2", "H3"):
            verdicts[h] = ("insufficient_evidence", "无可用方向性证据，假设均不能定案（结论为证据不足，非待定）。")
    # H4 mechanism
    mech_src = {e["record_id"] for e in mech}
    if len(mech_src) >= 2:
        verdicts["H4"] = ("survives_scoped", f"机制描述来自 {len(mech_src)} 个来源，替代机制假设保留待判别性实验。")
    elif mech:
        verdicts["H4"] = ("insufficient_evidence", "机制证据仅单来源，不足以区分替代机制。")
    else:
        verdicts["H4"] = ("insufficient_evidence", "无机制描述证据，替代机制假设证据不足。")
    rounds.append({"round": 2, "name": "条件分层与淘汰",
                   "conclusion": "；".join(f"{k}={v[0]}" for k, v in sorted(verdicts.items()))})
    for h in hypotheses:
        status, why = verdicts.get(h["id"], ("insufficient_evidence", "无判定依据，结论为证据不足。"))
        h["verdict"], h["verdict_basis"] = status, why
        h["conclusion"] = f"{h['id']} {status}：{why}"
    return rounds


def build_claims(hypotheses, evidence, adj, synthesis):
    claims = []
    syn_text = "；".join(s["conclusion"] for s in synthesis[:4]) or "无可用数值综合"
    for h in hypotheses:
        ev_ids = [e["id"] for e in evidence if e["usable"]][:6]
        if h["id"] == "H2" and adj:
            ev_ids = adj["support_ids"] + adj["contra_ids"]
        status = {"survives": "established", "survives_scoped": "established",
                  "eliminated": "unknown", "insufficient_evidence": "unknown"}[h["verdict"]]
        if adj and adj["resolution"] in ("unresolved", "quality_leaning") and h["id"] in ("H1", "H3"):
            status = "contested"
        claims.append({
            "id": "C-" + h["id"], "hypothesis": h["id"],
            "text": f"{h['statement']} 判定：{h['verdict']}。数值综合：{syn_text}。",
            "status": status, "scope_bounded": h["verdict"] == "survives_scoped",
            "evidence_ids": ev_ids,
            "needed_evidence": "" if status == "established" else (adj["settling_evidence"] if adj else "同条件多来源方向性证据"),
            "conclusion": f"结论状态={status}（假设 {h['id']} {h['verdict']}）。"})
    return claims


def build_gaps(hypotheses, evidence, records, terms, question_conditions):
    gaps = []
    usable = [e for e in evidence if e["usable"]]
    covered_conds = set()
    for e in usable:
        covered_conds.update(e["conditions"].keys())
    for cond in question_conditions:
        if cond not in covered_conds:
            gaps.append({"id": f"G{len(gaps)+1}", "basis": "condition_not_covered",
                         "detail": f"题面/材料提及条件「{cond}」，但无可用证据覆盖该条件。",
                         "next_action": f"检索式：{terms[0] if terms else ''} {cond}；目标 A/B 层来源；同指标重复测量。",
                         "conclusion": "空白结论：该条件未覆盖，不得外推。"})
    for h in hypotheses:
        if h["verdict"] == "insufficient_evidence":
            gaps.append({"id": f"G{len(gaps)+1}", "basis": "insufficient_evidence",
                         "detail": f"假设 {h['id']} 证据不足：{h['verdict_basis']}",
                         "next_action": f"判别性检索：优先找能区分 {h['id']} 与其对手的证据（同条件、带数值、A/B 层）。",
                         "conclusion": "空白结论：证据不足，已给出下一步检索动作。"})
    srcs = {e["record_id"] for e in usable}
    if len(srcs) == 1:
        gaps.append({"id": f"G{len(gaps)+1}", "basis": "single_source",
                     "detail": "全部可用证据来自单一来源，结论强度受限。",
                     "next_action": "检索独立来源复现同一指标。",
                     "conclusion": "空白结论：单来源，结论已降级为受限。"})
    if not usable:
        gaps.append({"id": f"G{len(gaps)+1}", "basis": "searched_empty",
                     "detail": "已执行筛选与挖掘，无可用证据（A/B 层且质量达标）。",
                     "next_action": "扩大来源范围或降低问题粒度后重检；不得声称现实中无证据。",
                     "conclusion": "空白结论：本材料集内无可用证据。"})
    return gaps
