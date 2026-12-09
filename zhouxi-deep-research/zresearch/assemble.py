"""Assemble: contract filling, report, matrices, metrics, verification, partial fallback."""
import csv
import hashlib
import io
import json
import re
from pathlib import Path

ALIASES = {
    "research_question": ["research_question", "question", "研究问题", "问题"],
    "research_product": ["research_product", "product", "综述", "研究产物", "主要结论", "main_answer", "结论"],
    "decomposition": ["decomposition", "sub_questions", "拆解", "子问题", "问题拆解", "hypotheses", "假设"],
    "retrieval_coverage": ["retrieval_coverage", "search_coverage", "检索覆盖", "检索规划", "coverage", "筛选"],
    "evidence_matrix": ["evidence_matrix", "证据矩阵", "证据表", "evidence"],
    "conflicts": ["conflicts", "冲突证据", "冲突", "冲突裁定", "adjudication"],
    "conclusions": ["conclusions", "综合结论", "结论", "claims", "主要结论"],
    "research_gaps": ["research_gaps", "gaps", "研究空白", "空白", "后续检索"],
    "uncertainty": ["uncertainty", "不确定性", "limitations", "限制", "uncertainties"],
    "metrics": ["metrics", "指标", "证据强度", "数值综合"],
}


def norm(s):
    return re.sub(r"[^a-z0-9一-鿿]+", "_", str(s).lower()).strip("_")


def fill_contract(fields, pool):
    """Return (values dict, missing list). Exact -> alias -> token overlap."""
    values, missing = {}, []
    pool_by_norm = {norm(k): v for k, v in pool.items()}
    for f in fields:
        nf = norm(f)
        if nf in pool_by_norm:
            values[f] = pool_by_norm[nf]
            continue
        hit = None
        for key, aliases in ALIASES.items():
            if nf in [norm(a) for a in aliases] and key in pool:
                hit = pool[key]
                break
        if hit is None:
            ftoks = set(re.findall(r"[a-z0-9]+|[一-鿿]{2}", str(f).lower()))
            best, best_score = None, 0
            for k, v in pool.items():
                ktoks = set(re.findall(r"[a-z0-9]+|[一-鿿]{2}", k.lower()))
                score = len(ftoks & ktoks)
                if score > best_score:
                    best, best_score = v, score
            if best_score >= 1:
                hit = best
        if hit is None or hit == "" or hit == [] or hit == {}:
            values[f] = None
            missing.append(f)
        else:
            values[f] = hit
    return values, missing


def sha256_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def write_json(path, obj):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def evidence_csv(evidence):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["id", "sub_question", "source", "locator", "direction", "quality", "tier", "usable", "publication_year", "cited_years", "values", "quote", "conclusion"])
    for e in evidence:
        w.writerow([e["id"], e["sub_question"], e["source"], e["locator"], e["direction"], e["quality"], e["tier"], e["usable"], e["publication_year"], ";".join(map(str, e["cited_years"])), json.dumps(e["values"], ensure_ascii=False), e["quote"], e["conclusion"]])
    return buf.getvalue()


def screening_csv(records):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["record_id", "file", "title", "disposition", "reason_code", "publication_year", "cited_years", "encoding_repaired", "conclusion"])
    for r in records:
        w.writerow([r["record_id"], r["file"], r["title"], r["disposition"], r["reason_code"], r["publication_year"], ";".join(map(str, r["cited_years"])), r["encoding_repaired"], r["conclusion"]])
    return buf.getvalue()


def report_md(ctx):
    L = []
    L.append(f"# 深度研究报告（竞争假设淘汰赛）\n\n案例：{ctx['case_id']}  状态：{ctx['status']}\n")
    L.append(f"## 综合结论\n\n研究问题：{ctx['question']}\n")
    for c in ctx["claims"]:
        L.append(f"- [{c['id']}/{c['status']}] {c['text']} 证据：{', '.join(c['evidence_ids']) or '无'}")
    L.append("\n## 问题拆解\n")
    for h in ctx["hypotheses"]:
        L.append(f"- {h['conclusion']} 预测：{h['prediction']} 证伪条件：{h['falsifier']}")
    for sq in ctx["sub_questions"]:
        L.append(f"- {sq['id']} {sq['question']}（依赖 {sq['depends_on'] or '无'}；证据要求：{sq['evidence_requirement']}）")
    L.append("\n## 检索覆盖\n")
    for p in ctx["plan"]:
        L.append(f"- 顺序 {p['order']} {p['sub_question']} 判别力 {p['discriminating_power']} 检索式 {p['queries']} 停止规则：{p['stopping_rule']}")
    L.append(f"- 筛选：共 {len(ctx['records'])} 条；" + "；".join(f"{r['record_id']}={r['disposition']}" for r in ctx["records"]))
    L.append("\n## 证据回链\n")
    for e in ctx["evidence"]:
        L.append(f"- {e['id']} [{e['locator']}] {e['direction']} 可用={e['usable']} 发表年={e['publication_year']} 被引年={e['cited_years']} 「{e['quote']}」 结论：{e['conclusion']}")
    if not ctx["evidence"]:
        L.append("- 无证据条目（结论：本材料集未挖出可回链证据）。")
    L.append("\n## 冲突证据\n")
    if ctx["adjudication"]:
        a = ctx["adjudication"]
        L.append(f"- 裁定 {a['resolution']}：{a['note']} 定案证据：{a['settling_evidence']}")
    else:
        L.append("- 无可用双向冲突（结论：冲突检查已执行，未发现需裁定的对立证据）。")
    for s in ctx["synthesis"]:
        L.append(f"- 数值综合：{s['conclusion']}")
    L.append("\n## 研究空白\n")
    for g in ctx["gaps"]:
        L.append(f"- {g['id']} [{g['basis']}] {g['detail']} 下一步：{g['next_action']} {g['conclusion']}")
    if not ctx["gaps"]:
        L.append("- 无未关闭空白（结论：各假设均已定案）。")
    L.append(f"\n## 不确定性与限制\n\n- 状态 {ctx['status']}；缺失契约字段：{ctx['missing'] or '无'}。\n- {ctx['limits']}\n")
    return "\n".join(L) + "\n"


def build_pool(ctx):
    return {
        "research_question": ctx["question"],
        "research_product": ctx["report_text"],
        "decomposition": {"hypotheses": ctx["hypotheses"], "sub_questions": ctx["sub_questions"]},
        "retrieval_coverage": {"plan": ctx["plan"], "screening": [{k: r[k] for k in ("record_id", "file", "disposition", "reason_code", "conclusion")} for r in ctx["records"]]},
        "evidence_matrix": "evidence-matrix.csv",
        "conflicts": ctx["adjudication"] or {"resolution": "none", "conclusion": "无可用双向冲突，冲突检查已执行。"},
        "conclusions": ctx["claims"],
        "research_gaps": ctx["gaps"],
        "uncertainty": {"status": ctx["status"], "missing_contract_fields": ctx["missing"], "limits": ctx["limits"],
                        "gaps": ctx["gaps"]},
        "metrics": ctx["metrics"],
        "hypotheses": ctx["hypotheses"],
        "evidence": ctx["evidence"],
        "synthesis": ctx["synthesis"],
    }
