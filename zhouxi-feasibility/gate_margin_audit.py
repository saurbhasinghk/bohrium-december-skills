#!/usr/bin/env python3
"""Gate-and-margin feasibility audit for an experiment plan.

Unlike a checklist review that trusts the plan's own totals, this
auditor treats the plan as a bundle of *quantitative claims* and
re-derives every number from the plan text itself:

  1. CLAIM LEDGER   - every number the plan states (budget lines,
     step durations, sample counts, parameters, equipment) is
     extracted with a file:line anchor and recomputed by an
     independent path (cross-footing: parts vs stated totals,
     groups x replicates vs stated N, DAG longest path vs window).
  2. GATES + MARGINS - each resource dimension is a gate with a
     quantitative margin: margin >= 10% -> PASS, 0..10% -> TIGHT,
     < 0 -> FAIL. The feasibility verdict is *derived* from gate
     outcomes, never assigned by impression.
  3. STRESS TEST    - durations x1.20, prices x1.15, attrition
     +10pp are applied and gates recomputed; a plan that only
     passes at face value is reported as fragile, with the gates
     that break named.
  4. REACHABILITY   - samples are checked as a funnel: independent
     n required by the stated effect size (normal approximation)
     vs planned independent n (repeated measures do NOT count as
     independent samples), attrition-inflated demand vs source
     pool, and throughput x window vs demand. Equipment is checked
     as interval scheduling: concurrent demand vs unit count.
  5. DECISIONS      - every gate and every risk leaves with a
     conclusion and a decision (proceed / condition / stop /
     supply-evidence). There is no pending bucket: missing
     evidence is itself a FAIL conclusion naming what to supply.

Subcommands:
  auto   --case --task --input-dir --out --work
         Extract, audit, and immediately write a complete,
         contract-filled artifact set (result.json + report +
         ledger). Refuses to overwrite a good artifact set when
         the input directory is wrong (missing/unparseable
         case.json, or a case_id that does not match the
         existing result while extraction finds no plan).
  build  --case --out --work
         Merge the agent's one flat judgment file
         (work/agent_judgments.tsv) into the artifacts and
         re-run the contract self-check, printing MISSING lines.
  verify --case --out
         Exit 0 iff artifacts are complete and consistent;
         exit 1 on FAIL. This is the only nonzero exit path
         once result.json exists.

Stdlib only, Python 3.8+. No network.
"""
import argparse
import json
import math
import os
import re
import sys

PASS_MARGIN = 0.10          # >=10% headroom -> PASS
STRESS_DURATION = 1.20
STRESS_PRICE = 1.15
STRESS_ATTRITION_PP = 0.10
Z = {0.05: 1.959964, 0.01: 2.575829, 0.10: 1.644854}
Z_POWER = {0.80: 0.841621, 0.90: 1.281552, 0.70: 0.524401}


# ---------------------------------------------------------------- utilities
def read_text(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def load_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def num(s):
    if s is None:
        return None
    s = str(s).replace(",", "").replace("，", "").strip()
    m = re.search(r"-?\d+(?:\.\d+)?", s)
    return float(m.group()) if m else None


def fmt(x, nd=2):
    if x is None:
        return "n/a"
    if abs(x - round(x)) < 1e-9:
        return str(int(round(x)))
    return f"{x:.{nd}f}".rstrip("0").rstrip(".")


def margin_verdict(margin):
    """margin = headroom fraction (available-required)/required-ish."""
    if margin is None:
        return "FAIL"
    if margin < 0:
        return "FAIL"
    if margin < PASS_MARGIN:
        return "TIGHT"
    return "PASS"


# ---------------------------------------------------------------- extraction
class Doc:
    """One material file, lines kept for anchors."""

    def __init__(self, path, root):
        self.rel = os.path.relpath(path, root)
        self.text = read_text(path)
        self.lines = self.text.splitlines()

    def anchor(self, idx):
        return f"{self.rel}:L{idx + 1}"

    def quote(self, idx, limit=140):
        s = self.lines[idx].strip()
        return s[:limit]


def discover(input_dir):
    docs = []
    for dirpath, _dirs, files in os.walk(input_dir):
        for fn in sorted(files):
            if fn.lower().endswith((".md", ".txt", ".json", ".csv", ".tsv")):
                p = os.path.join(dirpath, fn)
                if os.path.basename(p) in ("case.json", "task.md"):
                    continue
                docs.append(Doc(p, input_dir))
    return docs


def table_rows(doc):
    """Yield (line_idx, cells) for markdown table body rows."""
    for i, line in enumerate(doc.lines):
        s = line.strip()
        if not (s.startswith("|") and s.endswith("|")):
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if all(re.fullmatch(r":?-{2,}:?", c or "-") for c in cells):
            continue
        yield i, cells


def extract_budget(docs):
    lines, cap, claimed_total = [], None, None
    cap_anchor = total_anchor = None
    for doc in docs:
        for i, cells in table_rows(doc):
            joined = " ".join(cells)
            if re.search(r"预算上限|budget\s*cap|cap\b", joined, re.I) and len(cells) >= 2:
                v = num(cells[-1])
                if v is not None:
                    cap, cap_anchor = v, doc.anchor(i)
                continue
            if re.search(r"合计|总计|total", joined, re.I) and len(cells) >= 2:
                v = num(cells[-1])
                if v is not None:
                    claimed_total, total_anchor = v, doc.anchor(i)
                continue
            if len(cells) >= 4 and not re.fullmatch(r"[A-Za-z]{1,3}\d+", cells[0] or ""):
                pure = lambda c: re.fullmatch(r"[\d,]+(?:\.\d+)?", (c or "").strip()) is not None
                if pure(cells[-3]) and pure(cells[-2]) and pure(cells[-1]):
                    qty, price, claimed = num(cells[-3]), num(cells[-2]), num(cells[-1])
                    if qty is not None and price is not None and cells[0]:
                        lines.append({
                            "item": cells[0], "quantity": qty, "unit_price": price,
                            "claimed_line_total": claimed,
                            "anchor": doc.anchor(i), "quote": doc.quote(i),
                        })
        for i, line in enumerate(doc.lines):
            m = re.search(r"(?:预算上限|budget cap)[^\d]*([\d,]+(?:\.\d+)?)", line, re.I)
            if m and cap is None:
                cap, cap_anchor = num(m.group(1)), doc.anchor(i)
            m = re.search(r"(?:总预算|预算合计|claimed total)[^\d]*([\d,]+(?:\.\d+)?)", line, re.I)
            if m and claimed_total is None:
                claimed_total, total_anchor = num(m.group(1)), doc.anchor(i)
    return {"lines": lines, "cap": cap, "cap_anchor": cap_anchor,
            "claimed_total": claimed_total, "total_anchor": total_anchor}


def extract_schedule(docs):
    steps, window_h, window_anchor = [], None, None
    for doc in docs:
        for i, cells in table_rows(doc):
            joined = " ".join(cells)
            if re.search(r"窗口|window|总工期|deadline", joined, re.I) and len(cells) >= 2:
                v = num(cells[-1])
                if v is not None:
                    unit = "d" if re.search(r"天|day|d\b", cells[-1], re.I) else "h"
                    window_h = v * 24 if unit == "d" else v
                    window_anchor = doc.anchor(i)
                continue
            # step row: id | name | duration | depends | equipment?
            if len(cells) >= 4 and re.fullmatch(r"[A-Za-z]{1,3}\d+", cells[0] or ""):
                dur = num(cells[2])
                if dur is None:
                    continue
                unit = "d" if re.search(r"天|day", cells[2]) else "h"
                deps = [d.strip() for d in re.split(r"[,，、\s]+", cells[3]) if d.strip() and d.strip() not in ("-", "无", "none")]
                steps.append({
                    "id": cells[0], "name": cells[1],
                    "duration_h": dur * 24 if unit == "d" else dur,
                    "depends_on": deps,
                    "equipment": cells[4] if len(cells) >= 5 else "",
                    "anchor": doc.anchor(i), "quote": doc.quote(i),
                })
        for i, line in enumerate(doc.lines):
            m = re.search(r"(?:时间窗|窗口|window)[^\d]*([\d.]+)\s*(天|days?|h|小时)", line, re.I)
            if m and window_h is None:
                v = float(m.group(1))
                window_h = v * 24 if m.group(2) in ("天", "day", "days") else v
                window_anchor = doc.anchor(i)
    return {"steps": steps, "window_h": window_h, "window_anchor": window_anchor}


def extract_samples(docs):
    s = {"groups": None, "replicates": None, "repeats": None,
         "stated_total": None, "pool": None, "attrition": None,
         "throughput_per_day": None, "effect_d": None, "alpha": None,
         "power": None, "anchors": {}}
    pats = [
        ("groups", r"(?:组数|groups?)[^\d]*(\d+)"),
        ("replicates", r"(?:每组重复|独立重复|replicates?(?:\s*per\s*group)?)[^\d]*(\d+)"),
        ("repeats", r"(?:重复测量|测量轮次|repeats?|批次)[^\d]*(\d+)"),
        ("stated_total", r"(?:共\s*(\d+)\s*(?:个|件|只|例|片)|(?:样本总量|总样本)[^\d]*(\d+)|total\s*(?:samples?|n)\s*[:=]?\s*(\d+))"),
        ("pool", r"(?:可用样本池|样本来源池|库存样本|pool|available)[^\d]*(\d+)"),
        ("throughput_per_day", r"(?:制备通量|招募速率|throughput|per\s*day)[^\d]*(\d+(?:\.\d+)?)"),
        ("effect_d", r"(?:效应量|effect\s*size|Cohen'?s\s*d)[^\d]*(\d+(?:\.\d+)?)"),
        ("alpha", r"(?:α|alpha|显著性水平)[^\d]*(\d+(?:\.\d+)?)"),
        ("power", r"(?:检验效能|power|把握度)[^\d]*(\d+(?:\.\d+)?)"),
    ]
    for doc in docs:
        for i, line in enumerate(doc.lines):
            m = re.search(r"(?:损耗率|脱落率|attrition|损耗)[^\d]*(\d+(?:\.\d+)?)\s*%", line, re.I)
            if m and s["attrition"] is None:
                s["attrition"] = float(m.group(1)) / 100.0
                s["anchors"]["attrition"] = doc.anchor(i)
            for key, pat in pats:
                if s[key] is not None:
                    continue
                m = re.search(pat, line, re.I)
                if m:
                    v = next((g for g in m.groups() if g), None)
                    if v is not None:
                        s[key] = float(v)
                        s["anchors"][key] = doc.anchor(i)
    for k in ("groups", "replicates", "repeats", "stated_total", "pool"):
        if s[k] is not None:
            s[k] = int(s[k])
    if s["alpha"] is not None and s["alpha"] > 1:
        s["alpha"] = s["alpha"] / 100.0
    if s["power"] is not None and s["power"] > 1:
        s["power"] = s["power"] / 100.0
    return s


def extract_parameters(docs):
    params = []
    for doc in docs:
        for i, cells in table_rows(doc):
            if len(cells) >= 3:
                m = re.search(r"\[?\s*(-?\d+(?:\.\d+)?)\s*[,，~\-–]\s*(-?\d+(?:\.\d+)?)\s*\]?", cells[-1])
                v = num(cells[-2])
                if m and v is not None and cells[0] and not re.search(r"参数|parameter", cells[0], re.I):
                    params.append({
                        "name": cells[0], "value": v,
                        "domain": [float(m.group(1)), float(m.group(2))],
                        "unit": cells[-2].split()[-1] if len(cells[-2].split()) > 1 else "",
                        "anchor": doc.anchor(i), "quote": doc.quote(i),
                    })
    return params


def extract_equipment(docs):
    eq = []
    status_map = [("available", r"已具备|在位|available"), ("outsourcable", r"可外协|外协|outsourc"),
                  ("needs_purchase", r"需采购|待采购|purchase"), ("unavailable", r"不具备|无此设备|unavailable")]
    for doc in docs:
        for i, cells in table_rows(doc):
            if len(cells) >= 3 and re.search(r"EQ|设备", cells[0], re.I) or (
                    len(cells) >= 4 and any(re.search(p, " ".join(cells), re.I) for _s, p in status_map)):
                joined = " ".join(cells)
                status = "unknown"
                for st, pat in status_map:
                    if re.search(pat, joined, re.I):
                        status = st
                        break
                lead = None
                m = re.search(r"(?:交期|lead)[^\d]*(\d+(?:\.\d+)?)\s*(天|days?|h|小时)?", joined, re.I)
                if m:
                    lead = float(m.group(1)) * (24 if m.group(2) in ("天", "day", "days") else 1)
                units = 1
                m = re.search(r"(\d+)\s*台", joined)
                if m:
                    units = int(m.group(1))
                name = cells[1] if len(cells) > 1 and re.search(r"EQ", cells[0], re.I) else cells[0]
                if name and not re.search(r"设备|equipment", name, re.I):
                    eq.append({"name": name, "status": status, "units": units,
                               "lead_h": lead, "anchor": doc.anchor(i), "quote": doc.quote(i)})
    # de-dup by name
    seen, out = set(), []
    for e in eq:
        if e["name"] not in seen:
            seen.add(e["name"])
            out.append(e)
    return out


def scan_text(docs, patterns):
    hits = []
    for doc in docs:
        for i, line in enumerate(doc.lines):
            for label, pat in patterns:
                if re.search(pat, line, re.I):
                    hits.append({"label": label, "anchor": doc.anchor(i), "quote": doc.quote(i)})
    return hits


# ---------------------------------------------------------------- core audit
def critical_path(steps):
    """Return (hours, path_ids, earliest_start dict, cycle or None)."""
    by_id = {s["id"]: s for s in steps}
    state, stack = {}, []

    def visit(sid):
        if state.get(sid) == 2:
            return None
        if state.get(sid) == 1:
            return stack[stack.index(sid):] + [sid]
        state[sid] = 1
        stack.append(sid)
        for d in by_id[sid]["depends_on"]:
            if d in by_id:
                c = visit(d)
                if c:
                    return c
        stack.pop()
        state[sid] = 2
        return None

    for s in steps:
        c = visit(s["id"])
        if c:
            return None, [], {}, c
    memo = {}

    def longest(sid):
        if sid in memo:
            return memo[sid]
        s = by_id[sid]
        best, best_path = 0.0, []
        for d in s["depends_on"]:
            if d in by_id:
                h, p = longest(d)
                if h > best:
                    best, best_path = h, p
        memo[sid] = (best + s["duration_h"], best_path + [sid])
        return memo[sid]

    total, path = 0.0, []
    for s in steps:
        h, p = longest(s["id"])
        if h > total:
            total, path = h, p
    start = {}
    for sid in path:
        start[sid] = sum(by_id[x]["duration_h"] for x in path[:path.index(sid)])
    # earliest start for all steps (for equipment intervals)
    es = {}

    def earliest(sid):
        if sid in es:
            return es[sid]
        s = by_id[sid]
        es[sid] = max([earliest(d) + by_id[d]["duration_h"] for d in s["depends_on"] if d in by_id] or [0.0])
        return es[sid]

    for s in steps:
        earliest(s["id"])
    return total, path, es, None


def required_n_per_group(d, alpha, power):
    if not d:
        return None
    za = Z.get(round(alpha or 0.05, 2), 1.959964)
    zb = Z_POWER.get(round(power or 0.80, 2), 0.841621)
    return math.ceil(2 * (za + zb) ** 2 / (d * d))


def gate(gid, title, verdict, margin, finding, anchors, fix, decision):
    return {"gate_id": gid, "title": title, "verdict": verdict,
            "margin": None if margin is None else round(margin, 4),
            "finding": finding, "anchors": anchors,
            "minimal_fix": fix, "decision": decision}


def audit(budget, sched, samples, params, equipment, docs, stress=False):
    gates, ledger = [], []
    dmult = STRESS_DURATION if stress else 1.0
    pmult = STRESS_PRICE if stress else 1.0
    attr = samples["attrition"]
    if stress and attr is not None:
        attr = min(0.95, attr + STRESS_ATTRITION_PP)

    # ---- budget gate
    total = sum(l["quantity"] * l["unit_price"] * pmult for l in budget["lines"])
    for l in budget["lines"]:
        recomputed = l["quantity"] * l["unit_price"]
        ok = l["claimed_line_total"] is None or abs(l["claimed_line_total"] - recomputed) <= 0.51
        ledger.append({"claim": f"budget line '{l['item']}' = {fmt(l['quantity'])} x {fmt(l['unit_price'])}",
                       "stated": l["claimed_line_total"], "recomputed": round(recomputed, 2),
                       "consistent": ok, "anchor": l["anchor"], "quote": l["quote"]})
    if budget["lines"] and budget["cap"] is not None:
        margin = (budget["cap"] - total) / total if total else None
        v = margin_verdict(margin)
        over = total - budget["cap"]
        fix = "none needed"
        if over > 0:
            biggest = max(budget["lines"], key=lambda l: l["unit_price"])
            cut = math.ceil(over / biggest["unit_price"])
            fix = (f"cut >= {fmt(over)}: e.g. reduce '{biggest['item']}' by {cut} unit(s) "
                   f"(-{fmt(cut * biggest['unit_price'])}), or raise cap by {fmt(over)}")
        elif v == "TIGHT":
            fix = f"headroom only {fmt(budget['cap'] - total)} ({fmt(margin * 100)}%); freeze quantities or add contingency line"
        gates.append(gate("G-BUDGET", "Budget vs cap", v, margin,
                          f"recomputed total {fmt(total)} vs cap {fmt(budget['cap'])} "
                          f"(headroom {fmt(budget['cap'] - total)}, {fmt((margin or 0) * 100)}%)",
                          [budget["cap_anchor"]] + [l["anchor"] for l in budget["lines"][:3]],
                          fix, "proceed" if v == "PASS" else ("condition" if v == "TIGHT" else "stop")))
    else:
        gates.append(gate("G-BUDGET", "Budget vs cap", "FAIL", None,
                          "budget lines or cap not found in materials; cost cannot be verified",
                          [], "supply priced budget lines and the cap with anchors", "supply-evidence"))
    if budget["claimed_total"] is not None and budget["lines"]:
        base_total = sum(l["quantity"] * l["unit_price"] for l in budget["lines"])
        ok = abs(budget["claimed_total"] - base_total) <= 0.51
        ledger.append({"claim": "budget claimed total", "stated": budget["claimed_total"],
                       "recomputed": round(base_total, 2), "consistent": ok,
                       "anchor": budget["total_anchor"], "quote": ""})
        if not ok:
            gates.append(gate("G-ARITH-BUDGET", "Budget arithmetic integrity", "FAIL", None,
                              f"claimed total {fmt(budget['claimed_total'])} != recomputed {fmt(base_total)} "
                              f"(difference {fmt(budget['claimed_total'] - base_total)}); plan numbers are self-contradictory",
                              [budget["total_anchor"]], "correct the claimed total to the recomputed sum and re-approve",
                              "stop"))

    # ---- schedule gate
    steps = [dict(s, duration_h=s["duration_h"] * dmult) for s in sched["steps"]]
    cp, path, es, cycle = critical_path(steps)
    if cycle:
        gates.append(gate("G-TIME", "Schedule vs window", "FAIL", None,
                          f"dependency cycle {' -> '.join(cycle)}; plan can never start as written",
                          [s["anchor"] for s in steps[:2]], "remove one dependency in the cycle and re-sequence", "stop"))
    elif steps and sched["window_h"]:
        margin = (sched["window_h"] - cp) / cp
        v = margin_verdict(margin)
        fix = "none needed"
        if v == "FAIL":
            over = cp - sched["window_h"]
            longest_step = max((s for s in steps if s["id"] in path), key=lambda s: s["duration_h"])
            fix = (f"critical path exceeds window by {fmt(over)}h: shorten/parallelize step "
                   f"{longest_step['id']} '{longest_step['name']}' ({fmt(longest_step['duration_h'])}h) "
                   f"or extend window by {fmt(over)}h")
        elif v == "TIGHT":
            fix = f"slack only {fmt(sched['window_h'] - cp)}h on path {'->'.join(path)}; protect the binding step"
        gates.append(gate("G-TIME", "Schedule vs window", v, margin,
                          f"critical path {'->'.join(path)} = {fmt(cp)}h vs window {fmt(sched['window_h'])}h "
                          f"(slack {fmt(sched['window_h'] - cp)}h)",
                          [sched["window_anchor"]] + [s["anchor"] for s in steps if s["id"] in path][:3],
                          fix, "proceed" if v == "PASS" else ("condition" if v == "TIGHT" else "stop")))
    else:
        gates.append(gate("G-TIME", "Schedule vs window", "FAIL", None,
                          "steps or window not found in materials; schedule cannot be verified",
                          [], "supply step durations with dependencies and the time window", "supply-evidence"))

    # ---- equipment gates (interval conflicts + lead time + status)
    eq_by_name = {e["name"]: e for e in equipment}
    conflicts = []
    if steps and not cycle:
        usage = {}
        for s in steps:
            eqname = (s.get("equipment") or "").strip()
            if eqname and eqname not in ("-", "无", "none"):
                usage.setdefault(eqname, []).append(
                    (es[s["id"]], es[s["id"]] + s["duration_h"], s["id"]))
        for eqname, ivs in usage.items():
            units = eq_by_name.get(eqname, {}).get("units", 1)
            for a in range(len(ivs)):
                for b in range(a + 1, len(ivs)):
                    (s1, e1, id1), (s2, e2, id2) = ivs[a], ivs[b]
                    if s1 < e2 and s2 < e1:
                        concurrent = sum(1 for (x, y, _i) in ivs if x < max(s1, s2) + 1e-9 and y > max(s1, s2))
                        if concurrent > units:
                            conflicts.append((eqname, id1, id2, units))
    if conflicts:
        desc = "; ".join(f"'{n}': steps {a} and {b} overlap but only {u} unit(s)" for n, a, b, u in conflicts)
        gates.append(gate("G-EQUIP-CONFLICT", "Equipment interval conflicts", "FAIL", None,
                          f"double-booked equipment: {desc}",
                          [eq_by_name[n]["anchor"] for n, _a, _b, _u in conflicts if n in eq_by_name],
                          "serialize the overlapping steps (recompute critical path) or add a unit / book a second slot",
                          "stop"))
    lead_issues, unknown_eq = [], []
    for e in equipment:
        if e["status"] == "unknown":
            unknown_eq.append(e)
        if e["lead_h"] is not None and steps and not cycle:
            first_use = min([es[s["id"]] for s in steps if (s.get("equipment") or "").strip() == e["name"]] or [None])
            if first_use is not None and e["lead_h"] > first_use:
                lead_issues.append((e, first_use))
        if e["status"] == "unavailable":
            lead_issues.append((e, None))
    if lead_issues:
        desc = "; ".join(
            (f"'{e['name']}' lead {fmt(e['lead_h'])}h > first use at {fmt(fu)}h" if fu is not None
             else f"'{e['name']}' status unavailable") for e, fu in lead_issues)
        gates.append(gate("G-EQUIP-LEAD", "Equipment lead time / availability", "FAIL", None, desc,
                          [e["anchor"] for e, _fu in lead_issues],
                          "order/book before day 0, move first use after delivery, or substitute with named preserved capability",
                          "stop"))
    if unknown_eq:
        gates.append(gate("G-EQUIP-STATUS", "Equipment status evidence", "FAIL", None,
                          "status unstated for: " + ", ".join(e["name"] for e in unknown_eq) +
                          " ('not written' is not 'available')",
                          [e["anchor"] for e in unknown_eq],
                          "supply equipment-list status (available/outsourcable/needs_purchase/unavailable) per item",
                          "supply-evidence"))
    if equipment and not conflicts and not lead_issues and not unknown_eq:
        gates.append(gate("G-EQUIP", "Equipment readiness", "PASS", None,
                          f"all {len(equipment)} equipment items have stated status, no interval conflicts, lead times fit",
                          [e["anchor"] for e in equipment[:3]], "none needed", "proceed"))
    if not equipment:
        gates.append(gate("G-EQUIP", "Equipment readiness", "FAIL", None,
                          "no equipment list found in materials", [],
                          "supply equipment list with status, units and lead times", "supply-evidence"))

    # ---- sample gates (funnel + power + cross-foot)
    g, r, rep = samples["groups"], samples["replicates"], samples["repeats"] or 1
    if g and r:
        independent_n = g * r
        measured = independent_n * rep
        if samples["stated_total"] is not None:
            ok = samples["stated_total"] in (independent_n, measured)
            ledger.append({"claim": "sample total = groups x replicates (x repeats)",
                           "stated": samples["stated_total"],
                           "recomputed": independent_n, "consistent": ok,
                           "anchor": samples["anchors"].get("stated_total"), "quote": ""})
            if not ok:
                gates.append(gate("G-ARITH-SAMPLE", "Sample arithmetic integrity", "FAIL", None,
                                  f"stated total {samples['stated_total']} != groups x replicates = {g} x {r} = {independent_n} "
                                  f"(x repeats {rep} = {measured}); plan contradicts itself",
                                  [samples["anchors"].get("stated_total")],
                                  "correct the stated total or the group/replicate structure; downstream budget/time must be recomputed",
                                  "stop"))
        # power gate: independent n per group vs required
        req_n = required_n_per_group(samples["effect_d"], samples["alpha"], samples["power"])
        if req_n is not None:
            margin = (r - req_n) / req_n
            v = margin_verdict(margin)
            gates.append(gate("G-POWER", "Statistical power (independent n)", v, margin,
                              f"required independent n/group = {req_n} (d={samples['effect_d']}, alpha={samples['alpha'] or 0.05}, "
                              f"power={samples['power'] or 0.80}, normal approx.) vs planned {r} independent replicates/group; "
                              f"repeated measures (x{rep}) do not add independent n",
                              [samples["anchors"].get("effect_d")],
                              ("none needed" if v == "PASS" else
                               f"raise independent replicates/group to >= {req_n} (recompute budget/time), or restate effect size with pilot evidence"),
                              "proceed" if v == "PASS" else ("condition" if v == "TIGHT" else "stop")))
        # reachability funnel
        demand = independent_n
        inflated = math.ceil(demand / (1 - attr)) if attr else demand
        funnel_notes, funnel_fail = [], False
        if samples["pool"] is not None:
            funnel_notes.append(f"attrition-inflated demand {inflated} (demand {demand}, attrition {fmt((attr or 0) * 100)}%) vs pool {samples['pool']}")
            if inflated > samples["pool"]:
                funnel_fail = True
        if samples["throughput_per_day"] and sched["window_h"]:
            producible = samples["throughput_per_day"] * (sched["window_h"] / 24)
            funnel_notes.append(f"throughput {fmt(samples['throughput_per_day'])}/day x {fmt(sched['window_h'] / 24)}d = {fmt(producible)} producible")
            if producible < inflated:
                funnel_fail = True
        if funnel_notes:
            margin = None
            if samples["pool"]:
                margin = (samples["pool"] - inflated) / inflated
            v = "FAIL" if funnel_fail else margin_verdict(margin)
            gap = inflated - samples["pool"] if samples["pool"] and inflated > samples["pool"] else 0
            gates.append(gate("G-SAMPLE-REACH", "Sample reachability funnel", v, margin,
                              "; ".join(funnel_notes),
                              [samples["anchors"].get("pool"), samples["anchors"].get("attrition")],
                              ("none needed" if v == "PASS" else
                               (f"close a gap of {gap} samples: enlarge pool, cut attrition with named measures, or reduce demand and re-check G-POWER" if gap else
                                "raise throughput or window; demand cannot be produced in time")),
                              "proceed" if v == "PASS" else ("condition" if v == "TIGHT" else "stop")))
        else:
            gates.append(gate("G-SAMPLE-REACH", "Sample reachability funnel", "FAIL", None,
                              "no sample pool or throughput stated; reachability cannot be verified",
                              [], "supply source pool size, attrition rate and production/recruitment throughput", "supply-evidence"))
    else:
        gates.append(gate("G-SAMPLE-REACH", "Sample reachability funnel", "FAIL", None,
                          "group/replicate structure not found in materials", [],
                          "supply groups, independent replicates per group, repeats, pool and attrition", "supply-evidence"))

    # ---- parameter gates
    if params:
        bad, tight = [], []
        for p in params:
            lo, hi = p["domain"]
            if not (lo <= p["value"] <= hi):
                bad.append(p)
            else:
                span = hi - lo
                edge = min(p["value"] - lo, hi - p["value"]) / span if span else 1
                if edge < 0.05:
                    tight.append(p)
        if bad:
            desc = "; ".join(f"'{p['name']}' = {fmt(p['value'])} outside [{fmt(p['domain'][0])}, {fmt(p['domain'][1])}]" for p in bad)
            gates.append(gate("G-PARAM", "Parameter domains", "FAIL", None, desc,
                              [p["anchor"] for p in bad],
                              "move each value inside its domain (state the value) or supply a domain basis that covers it",
                              "stop"))
        elif tight:
            gates.append(gate("G-PARAM", "Parameter domains", "TIGHT", None,
                              "values within 5% of a domain edge: " + ", ".join(p["name"] for p in tight),
                              [p["anchor"] for p in tight],
                              "state tolerance and out-of-range handling for edge parameters", "condition"))
        else:
            gates.append(gate("G-PARAM", "Parameter domains", "PASS", None,
                              f"all {len(params)} parameters inside declared domains with >=5% edge margin",
                              [p["anchor"] for p in params[:3]], "none needed", "proceed"))
    else:
        gates.append(gate("G-PARAM", "Parameter domains", "FAIL", None,
                          "no parameter/domain pairs found in materials", [],
                          "supply parameter values with finite domains and their basis (SOP/manual/contract)",
                          "supply-evidence"))

    # ---- design-integrity gates (controls / readout / randomization)
    ctrl = scan_text(docs, [("control", r"对照组|control\s*group|空白对照|阴性对照|阳性对照"),
                            ("randomization", r"随机|randomi[sz]"),
                            ("blinding", r"盲法|blind"),
                            ("readout", r"判读标准|判定阈值|readout|主要终点|primary\s*endpoint"),
                            ("hypothesis", r"假设|hypothesis")])
    have = {h["label"] for h in ctrl}
    missing_design = [x for x in ("hypothesis", "control", "readout") if x not in have]
    soft_missing = [x for x in ("randomization", "blinding") if x not in have]
    if missing_design:
        gates.append(gate("G-DESIGN", "Design integrity (hypothesis/control/readout)", "FAIL", None,
                          "not stated in materials: " + ", ".join(missing_design) +
                          "; a plan without these cannot answer its question even if resources suffice",
                          [], "add the missing element(s) with the confound/artifact each control excludes and a pre-set readout threshold",
                          "stop"))
    elif soft_missing:
        gates.append(gate("G-DESIGN", "Design integrity (hypothesis/control/readout)", "TIGHT", None,
                          "hypothesis/control/readout present; not stated: " + ", ".join(soft_missing),
                          [h["anchor"] for h in ctrl[:3]],
                          "state randomization/blinding or mark not-applicable with a reason", "condition"))
    else:
        gates.append(gate("G-DESIGN", "Design integrity (hypothesis/control/readout)", "PASS", None,
                          "hypothesis, control, readout, randomization and blinding all stated",
                          [h["anchor"] for h in ctrl[:3]], "none needed", "proceed"))

    # ---- risk gate
    risks = scan_text(docs, [("risk", r"风险|risk|失败模式|failure\s*mode"),
                             ("mitigation", r"缓解|应对|降级|mitigat|fallback|替代方案"),
                             ("stop_rule", r"止损|停止条件|stop\s*(rule|point)|终止标准")])
    rlabels = {h["label"] for h in risks}
    if "risk" not in rlabels:
        gates.append(gate("G-RISK", "Risk & anomaly handling", "FAIL", None,
                          "no risk/failure-mode discussion found in materials", [],
                          "add a risk register: failure mode, early indicator, mitigation, stop rule", "stop"))
    elif "stop_rule" not in rlabels or "mitigation" not in rlabels:
        gates.append(gate("G-RISK", "Risk & anomaly handling", "TIGHT", None,
                          "risks named but " + ("no stop rule" if "stop_rule" not in rlabels else "no mitigation") +
                          " stated; risks without a stop rule cannot trigger a decision",
                          [h["anchor"] for h in risks[:3]],
                          "add observable stop rules and a degradation path per risk", "condition"))
    else:
        gates.append(gate("G-RISK", "Risk & anomaly handling", "PASS", None,
                          "risks, mitigations and stop rules all stated",
                          [h["anchor"] for h in risks[:3]], "none needed", "proceed"))

    # ---- ethics / safety gate
    triggers = scan_text(docs, [("animal", r"动物|小鼠|大鼠|animal|mouse|rat\b"),
                                ("human", r"人体|受试者|患者样本|human\s*(subject|sample)|临床样本"),
                                ("hazmat", r"危险试剂|有毒|hazard|含铅|铅废|重金属|易燃|腐蚀"),
                                ("pii", r"个人数据|身份证|personal\s*data|隐私数据")])
    approval = scan_text(docs, [("approved", r"已获批|审批通过|approved|伦理批件"),
                                ("submitted", r"已提交审批|审批中|submitted|待审批"),
                                ("path", r"伦理审查|伦理委员会|安全审批|ethics|危废处置|废液处理")])
    alabels = {h["label"] for h in approval}
    if not triggers:
        gates.append(gate("G-ETHICS", "Ethics & safety path", "PASS", None,
                          "no animal/human/hazmat/personal-data trigger found in materials",
                          [], "none needed; re-check if materials change", "proceed"))
    elif "approved" in alabels:
        gates.append(gate("G-ETHICS", "Ethics & safety path", "PASS", None,
                          "trigger(s) " + ", ".join(sorted({t['label'] for t in triggers})) + " with approval stated as granted",
                          [h["anchor"] for h in approval[:2]], "none needed; keep approval document on file", "proceed"))
    elif "path" in alabels or "submitted" in alabels:
        gates.append(gate("G-ETHICS", "Ethics & safety path", "TIGHT", None,
                          "trigger(s) " + ", ".join(sorted({t['label'] for t in triggers})) +
                          "; approval path named but approval not stated as granted; start is conditional on the grant",
                          [h["anchor"] for h in approval[:2]] + [t["anchor"] for t in triggers[:2]],
                          "obtain approval before the triggered step; place approval lead time on the schedule and re-check G-TIME",
                          "condition"))
    else:
        gates.append(gate("G-ETHICS", "Ethics & safety path", "FAIL", None,
                          "trigger(s) " + ", ".join(sorted({t['label'] for t in triggers})) +
                          " present but no approval path or state stated; this review cannot certify compliance",
                          [t["anchor"] for t in triggers[:3]],
                          "name the approval level, required materials and timeline; do not start the triggered step before grant",
                          "stop"))
    return gates, ledger


def derive_verdict(gates, stress_gates):
    fails = [g for g in gates if g["verdict"] == "FAIL"]
    tights = [g for g in gates if g["verdict"] == "TIGHT"]
    base = {g["gate_id"]: g["verdict"] for g in gates}
    fragile = [g["gate_id"] for g in stress_gates
               if g["verdict"] == "FAIL" and base.get(g["gate_id"]) in ("PASS", "TIGHT")]
    if fails:
        verdict = "NOT_FEASIBLE_AS_WRITTEN"
        conditions = [f"{g['gate_id']}: {g['minimal_fix']}" for g in fails]
    elif tights or fragile:
        verdict = "FEASIBLE_WITH_CONDITIONS"
        conditions = [f"{g['gate_id']}: {g['minimal_fix']}" for g in tights]
        conditions += [f"{gid}: breaks under stress test (durations x{STRESS_DURATION}, prices x{STRESS_PRICE}, "
                       f"attrition +{int(STRESS_ATTRITION_PP * 100)}pp); add margin or accept fragility explicitly"
                       for gid in fragile]
    else:
        verdict = "FEASIBLE"
        conditions = []
    return verdict, conditions, fragile


def risk_register(gates, docs):
    """One concluded risk row per non-PASS gate, anchored to plan text."""
    rows = []
    for i, g in enumerate([g for g in gates if g["verdict"] != "PASS"], 1):
        rows.append({
            "risk_id": f"R-{i:02d}", "source_gate": g["gate_id"],
            "risk": g["finding"], "anchors": g["anchors"],
            "conclusion": "blocking" if g["verdict"] == "FAIL" else "conditional",
            "decision": g["decision"], "mitigation": g["minimal_fix"],
        })
    return rows


# ---------------------------------------------------------------- artifacts
def contract_fields(case):
    oc = case.get("output_contract") if isinstance(case, dict) else None
    fields = []
    if isinstance(oc, dict):
        fields = list(oc.keys())
    elif isinstance(oc, list):
        for item in oc:
            if isinstance(item, str):
                fields.append(item)
            elif isinstance(item, dict):
                for k in ("field", "name", "key"):
                    if item.get(k):
                        fields.append(str(item[k]))
                        break
    return fields


def tokens(s):
    return set(re.findall(r"[a-z0-9]+|[\u4e00-\u9fff]", str(s).lower()))


def fill_contract(case, content):
    """Fill every contract field by exact name, alias, or token overlap."""
    fields = contract_fields(case)
    filled, missing = {}, []
    aliases = {
        "实验方案": ["experiment_plan", "plan", "design"],
        "依据与风险": ["evidence_and_risks", "risks", "evidence"],
        "确认项": ["confirmations", "confirmation_items", "open_confirmations"],
        "主结果": ["verdict", "main_result", "feasibility_verdict"],
        "运行状态": ["status"],
        "不确定性": ["uncertainty", "uncertainties"],
        "证据": ["sources", "evidence_sources"],
        "来源定位": ["sources"],
        "输入标识": ["case_id"],
    }
    for f in fields:
        if f in content:
            filled[f] = content[f]
            continue
        hit = None
        for canon, al in aliases.items():
            if f == canon or f in al or canon in f or f in canon:
                for k in [canon] + al:
                    if k in content:
                        hit = content[k]
                        break
            if hit is not None:
                break
        if hit is None:
            ft = tokens(f)
            best, best_score = None, 0.0
            for k, v in content.items():
                kt = tokens(k)
                if not kt or not ft:
                    continue
                score = len(ft & kt) / max(len(ft), 1)
                if score > best_score:
                    best, best_score = v, score
            if best_score >= 0.5:
                hit = best
        if hit is None:
            filled[f] = None
            missing.append(f)
        else:
            filled[f] = hit
    return filled, missing


def build_content(case_id, gates, ledger, verdict, conditions, fragile, risks,
                  budget, sched, samples, docs, judgments):
    plan_summary = {
        "materials_reviewed": [d.rel for d in docs],
        "budget_lines": len(budget["lines"]),
        "steps": [s["id"] for s in sched["steps"]],
        "sample_structure": {k: samples[k] for k in
                             ("groups", "replicates", "repeats", "stated_total", "pool", "attrition")},
    }
    content = {
        "case_id": case_id,
        "status": "complete" if verdict != "NOT_FEASIBLE_AS_WRITTEN" or gates else "partial",
        "verdict": verdict,
        "feasibility_verdict": verdict,
        "main_result": verdict,
        "conditions": conditions,
        "fragile_under_stress": fragile,
        "gates": gates,
        "claim_ledger": ledger,
        "risk_register": risks,
        "experiment_plan": plan_summary,
        "实验方案": plan_summary,
        "evidence_and_risks": {"gates": gates, "risk_register": risks, "claim_ledger": ledger},
        "依据与风险": {"gates": gates, "risk_register": risks, "claim_ledger": ledger},
        "confirmations": [f"{g['gate_id']}: {g['minimal_fix']}" for g in gates
                          if g["decision"] in ("supply-evidence", "condition")],
        "确认项": [f"{g['gate_id']}: {g['minimal_fix']}" for g in gates
                  if g["decision"] in ("supply-evidence", "condition")],
        "sources": sorted({a for g in gates for a in g["anchors"] if a} |
                          {l["anchor"] for l in ledger if l.get("anchor")}),
        "uncertainty": ("Gate margins use stated contract values; durations/prices without a stated basis "
                        "are taken at face value and stress-tested (x1.20 / x1.15). Power uses the normal "
                        "approximation. Missing evidence is reported as a FAIL gate, never assumed satisfied."),
        "不确定性": "见 uncertainty：无依据的时长/价格按面值并做压力测试；缺失证据一律判 FAIL 并点名待补材料。",
        "agent_judgments_applied": judgments,
        "method": "gate-and-margin audit: claim ledger cross-footing, quantitative gates (>=10% PASS, 0-10% TIGHT, <0 FAIL), "
                  "stress test, sample-reachability funnel, equipment interval scheduling",
    }
    return content


def render_report(case_id, gates, ledger, verdict, conditions, fragile, risks):
    L = [f"# 实验方案可行性评估 — 门槛-裕量审计报告", "",
         f"- case_id: `{case_id}`", f"- 总体结论（由门槛推出）: **{verdict}**",
         f"- 压力测试下脆弱的门: {', '.join(fragile) if fragile else '无'}", "",
         "## 1. 门槛总表（第一屏）", "",
         "| 门 | 结论 | 裕量 | 发现 | 决策 |", "|---|---|---|---|---|"]
    for g in gates:
        m = "n/a" if g["margin"] is None else f"{g['margin'] * 100:.1f}%"
        L.append(f"| {g['gate_id']} {g['title']} | {g['verdict']} | {m} | {g['finding']} | {g['decision']} |")
    L += ["", "判定规则：裕量 ≥10% 为 PASS，0–10% 为 TIGHT，<0 为 FAIL；任一 FAIL → NOT_FEASIBLE_AS_WRITTEN；"
              "无 FAIL 但有 TIGHT 或压力测试破门 → FEASIBLE_WITH_CONDITIONS；全 PASS 且压力测试不破门 → FEASIBLE。", "",
          "## 2. 条件清单（FEASIBLE_WITH_CONDITIONS 的「条件」/ 不可行项的最小修复）", ""]
    L += [f"- {c}" for c in conditions] or ["- 无条件项。"]
    L += ["", "## 3. 声明台账（复算 vs 声称）", "",
          "| 声明 | 声称值 | 复算值 | 一致 | 锚点 |", "|---|---|---|---|---|"]
    for l in ledger:
        L.append(f"| {l['claim']} | {fmt(l['stated'])} | {fmt(l['recomputed'])} | "
                 f"{'是' if l['consistent'] else '否'} | {l.get('anchor') or ''} |")
    L += ["", "## 4. 风险登记（每条有结论与决策）", "",
          "| id | 来源门 | 风险 | 结论 | 决策 | 缓解/修复 | 锚点 |", "|---|---|---|---|---|---|---|"]
    for r in risks:
        L.append(f"| {r['risk_id']} | {r['source_gate']} | {r['risk']} | {r['conclusion']} | {r['decision']} | "
                 f"{r['mitigation']} | {'; '.join(a for a in r['anchors'] if a)} |")
    L += ["", "## 5. 逐门依据", ""]
    for g in gates:
        L += [f"### {g['gate_id']} {g['title']} — {g['verdict']}", "",
              f"- 发现：{g['finding']}",
              f"- 锚点：{'; '.join(a for a in g['anchors'] if a) or '材料中未找到（本身即发现）'}",
              f"- 最小修复：{g['minimal_fix']}", f"- 决策：{g['decision']}", ""]
    L += ["## 6. 确认项（未确认前不得写成可执行事实）", ""]
    conf = [g for g in gates if g["decision"] in ("supply-evidence", "condition")]
    L += [f"- {g['gate_id']}: {g['minimal_fix']}" for g in conf] or ["- 无。"]
    L += ["", "## 7. 复跑记录", "",
          "- 方法：gate-and-margin audit（声明台账交叉复算 + 量化门槛 + 压力测试 + 样本可达漏斗 + 设备区间排程）",
          "- 压力测试参数：时长 x1.20、价格 x1.15、损耗率 +10pp",
          "- 功效复算：正态近似 n = ceil(2(zα/2+zβ)²/d²)，重复测量不计独立样本",
          "- 本报告每条判断均带方案原文锚点（文件:行）；缺失证据判 FAIL 并点名待补材料，不默认满足。", ""]
    return "\n".join(L)


def write_artifacts(out_dir, case, case_id, gates, ledger, verdict, conditions, fragile, risks,
                    budget, sched, samples, docs, judgments):
    os.makedirs(out_dir, exist_ok=True)
    content = build_content(case_id, gates, ledger, verdict, conditions, fragile, risks,
                            budget, sched, samples, docs, judgments)
    filled, missing = fill_contract(case, content)
    result = dict(content)
    result.update({k: v for k, v in filled.items() if k not in result or result[k] is None})
    for k, v in filled.items():
        result[k] = v
    result["case_id"] = case_id
    result["unfilled_contract_fields"] = missing
    if missing:
        result["status"] = "partial"
    tmp = os.path.join(out_dir, ".result.json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    os.replace(tmp, os.path.join(out_dir, "result.json"))
    with open(os.path.join(out_dir, "feasibility_report.md"), "w", encoding="utf-8") as f:
        f.write(render_report(case_id, gates, ledger, verdict, conditions, fragile, risks))
    with open(os.path.join(out_dir, "gate_ledger.json"), "w", encoding="utf-8") as f:
        json.dump({"gates": gates, "claim_ledger": ledger, "risk_register": risks,
                   "verdict": verdict, "conditions": conditions, "fragile_under_stress": fragile},
                  f, ensure_ascii=False, indent=2)
    return result, missing


def write_judgment_file(work_dir, gates):
    os.makedirs(work_dir, exist_ok=True)
    path = os.path.join(work_dir, "agent_judgments.tsv")
    rows = ["gate_id\tscript_verdict\tagent_verdict\tanchor\tnote"]
    for g in gates:
        rows.append(f"{g['gate_id']}\t{g['verdict']}\t\t{';'.join(a for a in g['anchors'] if a)}\t")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(rows) + "\n")
    with open(os.path.join(work_dir, "review_checklist.md"), "w", encoding="utf-8") as f:
        f.write("# Review checklist\n\nScript verdicts are in `agent_judgments.tsv`. "
                "Override a verdict only with a verbatim anchor and a note; "
                "judgment gates (G-DESIGN, G-RISK, G-ETHICS) deserve a human read of the cited lines. "
                "Never invent prices, specs, approvals or sample availability.\n\n")
        for g in gates:
            f.write(f"- {g['gate_id']} [{g['verdict']}] {g['finding']} "
                    f"(anchors: {'; '.join(a for a in g['anchors'] if a) or 'none'})\n")
    return path


def load_judgments(work_dir, gates):
    path = os.path.join(work_dir, "agent_judgments.tsv")
    applied, errors = [], []
    if not os.path.exists(path):
        return applied, errors
    by_id = {g["gate_id"]: g for g in gates}
    for ln, line in enumerate(read_text(path).splitlines()[1:], 2):
        parts = line.split("\t")
        if len(parts) < 5:
            continue
        gid, _sv, av, anchor, note = [p.strip() for p in parts[:5]]
        if not av:
            continue
        if gid not in by_id:
            errors.append(f"line {ln}: unknown gate {gid}")
            continue
        if av not in ("PASS", "TIGHT", "FAIL"):
            errors.append(f"line {ln}: agent_verdict must be PASS/TIGHT/FAIL")
            continue
        if not anchor or not note:
            errors.append(f"line {ln}: override of {gid} requires anchor and note")
            continue
        old = by_id[gid]["verdict"]
        by_id[gid]["verdict"] = av
        by_id[gid]["decision"] = "proceed" if av == "PASS" else ("condition" if av == "TIGHT" else "stop")
        by_id[gid]["finding"] += f" [agent override {old}->{av}: {note} ({anchor})]"
        applied.append({"gate_id": gid, "from": old, "to": av, "anchor": anchor, "note": note})
    return applied, errors


# ---------------------------------------------------------------- commands
def run_audit(input_dir):
    docs = discover(input_dir)
    budget = extract_budget(docs)
    sched = extract_schedule(docs)
    samples = extract_samples(docs)
    params = extract_parameters(docs)
    equipment = extract_equipment(docs)
    gates, ledger = audit(budget, sched, samples, params, equipment, docs, stress=False)
    sgates, _ = audit(budget, sched, samples, params, equipment, docs, stress=True)
    verdict, conditions, fragile = derive_verdict(gates, sgates)
    risks = risk_register(gates, docs)
    return docs, budget, sched, samples, gates, ledger, verdict, conditions, fragile, risks


def cmd_auto(args):
    case = load_json(args.case)
    existing = load_json(os.path.join(args.out, "result.json"))
    if case is None or not isinstance(case, dict) or not case.get("case_id"):
        if existing and existing.get("case_id"):
            print("REFUSED: input case.json missing/unparseable; existing good artifacts preserved")
            return 0
        os.makedirs(args.out, exist_ok=True)
        result = {"case_id": "unknown", "status": "failed-input",
                  "verdict": "NOT_FEASIBLE_AS_WRITTEN",
                  "uncertainty": "case.json missing or unparseable at the given path; no plan was audited.",
                  "unfilled_contract_fields": []}
        with open(os.path.join(args.out, "result.json"), "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
        print("result.json written (failed-input)")
        return 0
    case_id = str(case["case_id"])
    docs, budget, sched, samples, gates, ledger, verdict, conditions, fragile, risks = run_audit(args.input_dir)
    if existing and existing.get("case_id") and existing["case_id"] != case_id and not docs:
        print("REFUSED: no plan materials found and existing artifacts belong to another case; preserved")
        return 0
    write_judgment_file(args.work, gates)
    _result, missing = write_artifacts(args.out, case, case_id, gates, ledger, verdict,
                                       conditions, fragile, risks, budget, sched, samples, docs, [])
    for m in missing:
        print(f"MISSING: {m}")
    print(f"verdict={verdict} gates={len(gates)} fail={sum(1 for g in gates if g['verdict'] == 'FAIL')} "
          f"tight={sum(1 for g in gates if g['verdict'] == 'TIGHT')}")
    print("result.json written")
    return 0


def cmd_build(args):
    case = load_json(args.case)
    if case is None or not case.get("case_id"):
        print("REFUSED: case.json missing/unparseable; artifacts untouched")
        return 0
    case_id = str(case["case_id"])
    input_dir = args.input_dir or os.path.dirname(os.path.abspath(args.case))
    docs, budget, sched, samples, gates, ledger, verdict, conditions, fragile, risks = run_audit(input_dir)
    applied, errors = load_judgments(args.work, gates)
    for e in errors:
        print(f"JUDGMENT-ERROR: {e}")
    if applied:
        sgates, _ = audit(budget, sched, samples, extract_parameters(docs),
                          extract_equipment(docs), docs, stress=True)
        verdict, conditions, fragile = derive_verdict(gates, sgates)
        risks = risk_register(gates, docs)
    _result, missing = write_artifacts(args.out, case, case_id, gates, ledger, verdict,
                                       conditions, fragile, risks, budget, sched, samples, docs, applied)
    for m in missing:
        print(f"MISSING: {m}")
    print(f"build done: verdict={verdict} overrides={len(applied)} missing={len(missing)}")
    print("result.json written")
    return 0


def cmd_verify(args):
    case = load_json(args.case)
    result = load_json(os.path.join(args.out, "result.json"))
    problems = []
    if result is None:
        problems.append("result.json missing or unparseable")
    else:
        if case and result.get("case_id") != str(case.get("case_id")):
            problems.append(f"case_id mismatch: result={result.get('case_id')} case={case.get('case_id')}")
        for f in contract_fields(case or {}):
            if f not in result:
                problems.append(f"contract field absent: {f}")
            elif result[f] is None and f not in (result.get("unfilled_contract_fields") or []):
                problems.append(f"contract field null but not declared MISSING: {f}")
        gates = result.get("gates") or []
        if not gates:
            problems.append("no gates in result.json")
        for g in gates:
            if g.get("verdict") not in ("PASS", "TIGHT", "FAIL"):
                problems.append(f"gate {g.get('gate_id')} has no concluded verdict")
            if not g.get("decision"):
                problems.append(f"gate {g.get('gate_id')} has no decision")
        for r in result.get("risk_register") or []:
            if not r.get("conclusion") or not r.get("decision"):
                problems.append(f"risk {r.get('risk_id')} lacks conclusion/decision")
        if result.get("verdict") not in ("FEASIBLE", "FEASIBLE_WITH_CONDITIONS", "NOT_FEASIBLE_AS_WRITTEN"):
            problems.append("verdict missing or not gate-derived")
    if not os.path.exists(os.path.join(args.out, "feasibility_report.md")):
        problems.append("feasibility_report.md missing")
    if problems:
        for p in problems:
            print(f"FAIL: {p}")
        return 1
    print("PASS")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("auto", "build", "verify"):
        p = sub.add_parser(name)
        p.add_argument("--case", default="/input/case.json")
        p.add_argument("--task", default="/input/task.md")
        p.add_argument("--input-dir", default="/input")
        p.add_argument("--out", default="/app/output")
        p.add_argument("--work", default="/app/work")
        # tolerate alternate spellings
        p.add_argument("--out-dir", dest="out_dir", default=None)
        p.add_argument("--work-dir", dest="work_dir", default=None)
    args = ap.parse_args()
    if getattr(args, "out_dir", None):
        args.out = args.out_dir
    if getattr(args, "work_dir", None):
        args.work = args.work_dir
    return {"auto": cmd_auto, "build": cmd_build, "verify": cmd_verify}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
