#!/usr/bin/env python3
"""formula_probe.py — pipeline for the formula-probe skill.

Text-first formula verification: extract formulas from the case
material as written (LaTeX / plain infix / MathML-linearised), parse
them to ASTs, ground every symbol in the document's own definitions,
then try to *falsify* the document's claims mechanically —
dimensional homogeneity (fractional exponents), canonical-form
identity checks for derivation steps, seeded randomized probing with
counterexample exhibits, numeric recomputation of claimed values,
and limit probing at stated boundaries. Every formula exits with a
concluded verdict; nothing is left in an undecided bucket.

CLI:
  formula_probe.py --auto  --input-dir /input --work-dir /app/work --out-dir /app/output
  formula_probe.py build   --input-dir /input --work-dir /app/work --out-dir /app/output
  formula_probe.py verify  /app/output/result.json

--auto writes a complete product set immediately and prefills the ONE
file the agent edits, /app/work/adjudicate_flat.json (symbol
definitions/units/ranges, numeric tests, derivation steps, limit
claims, verdict overrides). build re-runs with that file applied,
prints the MISSING list, and self-checks. Stdlib only.
"""

import argparse
import hashlib
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from latex_parse import (EvalError, ParseError, canonical_str, evaluate,
                         identity_check, parse_formula, symbols_of, to_latex)
from probe import (dimension_check, dims_str, limit_probe, parse_unit,
                   probe_claim, probe_identity)

VERDICTS = {"verified", "claim_falsified", "dimension_mismatch",
            "cannot_verify"}
MOJIBAKE_RE = re.compile(r"Ã|Â|Î|â€|�|Ð|Ñ|æ|ç|è|é|ï¼|ã€")
NUM_RE = r"[-+]?\d[\d,]*(?:\.\d+)?(?:\s*[×x]\s*10\^?\{?[-+]?\d+\}?|[eE][-+]?\d+)?"


def parse_number(s):
    s = s.replace(",", "").replace(" ", "")
    m = re.match(r"^([-+]?\d+(?:\.\d+)?)[×x]10\^?\{?([-+]?\d+)\}?$", s)
    if m:
        return float(m.group(1)) * 10 ** int(m.group(2))
    return float(s)


# --------------------------------------------------------------------------
# Input loading
# --------------------------------------------------------------------------

def load_case(input_dir):
    case = {}
    case_path = os.path.join(input_dir, "case.json")
    if os.path.exists(case_path):
        with open(case_path, encoding="utf-8", errors="replace") as f:
            case = json.load(f)
    task = ""
    task_path = os.path.join(input_dir, "task.md")
    if os.path.exists(task_path):
        with open(task_path, encoding="utf-8", errors="replace") as f:
            task = f.read()
    materials = []  # (name, text)
    for root, _dirs, files in os.walk(input_dir):
        for fn in sorted(files):
            path = os.path.join(root, fn)
            rel = os.path.relpath(path, input_dir)
            if rel in ("case.json", "task.md"):
                continue
            if os.path.splitext(fn)[1].lower() in (".txt", ".md", ".json",
                                                    ".xml", ".csv", ".tex"):
                with open(path, encoding="utf-8", errors="replace") as f:
                    materials.append((rel, f.read()))
    # string fields inside case.json can carry the material too
    def walk_strings(obj, prefix):
        if isinstance(obj, str) and len(obj) > 40:
            materials.append((f"case.json:{prefix}", obj))
        elif isinstance(obj, dict):
            for k, v in obj.items():
                walk_strings(v, f"{prefix}.{k}")
        elif isinstance(obj, list):
            for i, v in enumerate(obj):
                walk_strings(v, f"{prefix}[{i}]")
    for key in ("material", "materials", "content", "text", "document",
                "documents", "source", "passage", "article"):
        if key in case:
            walk_strings(case[key], key)
    contract = case.get("output_contract") or {}
    if isinstance(contract, list):
        contract = {k: None for k in contract}
    case_id = case.get("case_id") or case.get("id") or "unknown-case"
    return case, case_id, task, materials, contract


# --------------------------------------------------------------------------
# Formula extraction
# --------------------------------------------------------------------------

def _mathml_linearise(xml):
    toks = re.findall(r"<m[ion][^>]*>([^<]*)</m[ion]>", xml)
    return " ".join(t.strip() for t in toks if t.strip())


def extract_formulas(materials):
    found = []  # dicts: raw, kind, locator, line_no, source
    for name, text in materials:
        lines = text.splitlines()
        consumed = [False] * len(lines)
        # LaTeX spans in priority order; each matched span is masked out
        # (newlines preserved) so the inline-$ pass can never re-match
        # the leftover dollars of a $$...$$ display span across prose.
        masked = list(text)
        for pat, kind in ((r"\$\$(.+?)\$\$", "latex-display"),
                          (r"\\\[(.+?)\\\]", "latex-display"),
                          (r"\\\((.+?)\\\)", "latex-inline"),
                          (r"\$(.+?)\$", "latex-inline")):
            view = "".join(masked)
            for m in re.finditer(pat, view, re.S):
                raw = m.group(1).strip()
                if not raw:
                    continue
                line_no = view[:m.start()].count("\n") + 1
                found.append({"raw": raw, "kind": kind, "source": name,
                              "line": line_no,
                              "locator": f"{name}:{line_no}"})
                for ln in range(line_no - 1, min(len(lines),
                                 view[:m.end()].count("\n") + 1)):
                    consumed[ln] = True
                for i in range(m.start(), m.end()):
                    if masked[i] != "\n":
                        masked[i] = " "
        for m in re.finditer(r"<math[^>]*>(.*?)</math>", text, re.S):
            line_no = text[:m.start()].count("\n") + 1
            found.append({"raw": _mathml_linearise(m.group(1)),
                          "kind": "mathml-linearised", "source": name,
                          "line": line_no, "locator": f"{name}:{line_no}"})
        # plain equation lines outside LaTeX spans
        for i, line in enumerate(lines):
            if consumed[i]:
                continue
            s = line.strip().strip("`").strip()
            if "=" not in s or len(s) > 220 or len(s) < 3:
                continue
            if s.count(" ") > 14:
                continue
            lhs = s.split("=")[0].strip()
            if not re.fullmatch(r"[A-Za-z_][\w]*(?:\s*\([^)]*\))?", lhs) and \
               not re.fullmatch(r"[A-Za-zα-ωΑ-Ω][\wα-ωΑ-Ω_]*", lhs):
                continue
            if not re.search(r"[0-9+\-*/^()]", s):
                continue
            # prose guard: an assignment sentence ("R = 8.314 and
            # T = 300, and reports k ≈ ...") is not a formula line.
            if re.search(r"\b(and|or|the|for|with|reports|gives|using|"
                         r"where|is|are|to|of|in|at|by|from|these|this|"
                         r"that|values?)\b", s):
                continue
            try:
                parse_formula(s, latex_mode=False)
            except ParseError:
                continue
            found.append({"raw": s, "kind": "plain-equation",
                          "source": name, "line": i + 1,
                          "locator": f"{name}:{i + 1}"})
    # dedupe identical raw at same locator
    seen, out = set(), []
    for f in found:
        key = (f["locator"], f["raw"])
        if key not in seen:
            seen.add(key)
            out.append(f)
    out.sort(key=lambda f: (f["source"], f["line"]))
    for i, f in enumerate(out, 1):
        f["id"] = f"F{i}"
    return out


# --------------------------------------------------------------------------
# Symbol grounding from the document text
# --------------------------------------------------------------------------

def _sentences(text):
    parts = re.split(r"(?<=[。.!?；;])\s+|\n", text)
    return [p.strip() for p in parts if p.strip()]


def _sym_pats(s):
    pats = [re.escape(s)]
    if "_" in s:
        b, sub = s.split("_", 1)
        pats.append(re.escape(b) + r"_\{?" + re.escape(sub) + r"\}?")
    return pats


def _trim_definition(text):
    text = " ".join(text.split())
    # cut at the next symbol's definition or a sentence end
    text = re.split(r",?\s+(?:and\s+)?[A-Za-zα-ωΑ-ΩΔ][\wα-ωΑ-Ω]*(?:_\{?[\w]+\}?)?\s+(?:is|denotes|represents)\b", text)[0]
    text = re.split(r"[。.]\s", text)[0]
    return text.strip(" ,;:")[:200]


def ground_symbols(symbols, materials):
    """Collect ALL definition/unit/range mentions per symbol from the
    full material text (definitions may wrap lines). Word-boundary
    matching (substring traps: A must not match inside A_s; c must
    not match inside c_p). Multiple distinct units/definitions for
    one glyph are kept as a notation conflict, never silently merged;
    per-formula checks resolve units section-locally."""
    info = {s: {"definitions": [], "units": [], "ranges": []}
            for s in symbols}
    for name, text in materials:
        flat_text = text.replace("\n", " ")
        line_starts = [0]
        for i, ch in enumerate(text):
            if ch == "\n":
                line_starts.append(i + 1)

        def line_of(pos):
            lo, hi = 0, len(line_starts) - 1
            while lo < hi:
                mid = (lo + hi + 1) // 2
                if line_starts[mid] <= pos:
                    lo = mid
                else:
                    hi = mid - 1
            return lo + 1

        for s in symbols:
            for pat in _sym_pats(s):
                for m in re.finditer(
                        r"(?<![\w])" + pat + r"(?![\w])\s*(?:is|denotes|represents|stands for|表示|为|是|指)\s+(.{3,220})",
                        flat_text):
                    d = _trim_definition(m.group(1))
                    if d:
                        ln = line_of(m.start())
                        info[s]["definitions"].append(
                            {"definition": d, "source": name, "line": ln,
                             "locator": f"{name}:{ln}"})
                for m in re.finditer(
                        r"(?<![\w])" + pat + r"(?![\w])\s*(?:in|的单位为|单位为|单位是|\(|\[)\s*([A-Za-z0-9Ωµ][\wΩµ/^*()·.\-]*)",
                        flat_text):
                    cand = m.group(1).rstrip(".")
                    if parse_unit(cand) is not None:
                        ln = line_of(m.start())
                        info[s]["units"].append(
                            {"unit": cand, "source": name, "line": ln,
                             "locator": f"{name}:{ln}"})
                for m in re.finditer(
                        r"(?<![\w])" + pat + r"(?![\w])\s*(?:∈|in)\s*[\[\(]\s*(" + NUM_RE + r")\s*,\s*(" + NUM_RE + r")\s*[\]\)]",
                        flat_text):
                    try:
                        ln = line_of(m.start())
                        info[s]["ranges"].append(
                            {"range": [parse_number(m.group(1)),
                                       parse_number(m.group(2))],
                             "source": name, "line": ln,
                             "locator": f"{name}:{ln}"})
                    except ValueError:
                        pass
    return info


def resolve_unit(symbol, mentions, formula, flat_unit=None):
    """Section-local unit resolution: mentions between the neighbouring
    formulas of the same source win; otherwise a globally unique unit;
    conflicting distinct units resolve to None (unknown, conflict
    reported) rather than a silent pick."""
    if flat_unit:
        return flat_unit, "adjudicate_flat"
    if not mentions:
        return None, None
    lo = formula.get("_prev_line", 0)
    hi = formula.get("_next_line", 10 ** 9)
    local = [m for m in mentions if m["source"] == formula["source"]
             and lo < m["line"] < hi]
    pool = local or mentions
    distinct = {m["unit"] for m in pool}
    if len(distinct) == 1:
        return pool[0]["unit"], pool[0]["locator"]
    return None, None


def extract_assignments_and_claims(materials, formula_spans):
    """Collect SYM = number pairs from prose (outside formula spans).
    Returns list of {symbol, value, locator, line}."""
    pairs = []
    pat = re.compile(r"(?<![\w])([A-Za-zα-ωΑ-Ω][\wα-ωΑ-Ω]*(?:_\{?[\w]+\}?)?)\s*(?:=|≈)\s*(" + NUM_RE + r")")
    for name, text in materials:
        for i, line in enumerate(text.splitlines()):
            clean = re.sub(r"\$[^$]*\$", " ", line)
            for m in pat.finditer(clean):
                sym = m.group(1).replace("{", "").replace("}", "")
                try:
                    val = parse_number(m.group(2))
                except ValueError:
                    continue
                pairs.append({"symbol": sym, "value": val, "source": name,
                              "line": i + 1, "locator": f"{name}:{i + 1}"})
    return pairs


# --------------------------------------------------------------------------
# Core pipeline
# --------------------------------------------------------------------------

def run_pipeline(input_dir, work_dir, out_dir, flat=None):
    case, case_id, task, materials, contract = load_case(input_dir)
    os.makedirs(work_dir, exist_ok=True)
    os.makedirs(out_dir, exist_ok=True)
    flat = flat or {}
    flat_symbols = flat.get("symbols") or {}
    flat_tests = flat.get("tests") or []
    flat_derivs = flat.get("derivations") or []
    flat_limits = flat.get("limits") or []
    flat_verdicts = flat.get("verdicts") or {}

    formulas = extract_formulas(materials)
    pairs = extract_assignments_and_claims(materials, formulas)

    records = []
    all_symbols = {}
    for f in formulas:
        rec = {"id": f["id"], "raw": f["raw"], "kind": f["kind"],
               "locator": f["locator"], "source": f["source"],
               "line": f["line"], "parse_notes": [], "checks": {},
               "verdict": None, "verdict_reason": None}
        if MOJIBAKE_RE.search(f["raw"]):
            rec["verdict"] = "cannot_verify"
            rec["verdict_reason"] = ("encoding damage (UTF-8 mojibake) in the "
                                     "formula text; symbols cannot be read "
                                     "reliably, so no check was run on a "
                                     "guessed reading")
            rec["checks"]["encoding"] = {"damaged": True,
                                         "evidence": f["raw"][:120]}
            records.append(rec)
            continue
        latex_mode = f["kind"].startswith("latex") or "\\" in f["raw"]
        try:
            ast, notes = parse_formula(f["raw"], latex_mode=latex_mode)
        except ParseError as exc:
            rec["verdict"] = "cannot_verify"
            rec["verdict_reason"] = f"formula could not be parsed: {exc}"
            rec["checks"]["parse"] = {"ok": False, "error": str(exc)}
            records.append(rec)
            continue
        rec["ast"] = ast
        rec["parse_notes"] = notes
        rec["latex"] = to_latex(ast)
        rec["symbols"] = sorted(symbols_of(ast))
        for s in rec["symbols"]:
            all_symbols.setdefault(s, []).append(f["id"])
        # flattened-subscript ambiguity in plain text (v2 vs v_2 / v^2)
        if not latex_mode:
            for s in rec["symbols"]:
                if re.fullmatch(r"[A-Za-z]\d+", s):
                    rec["parse_notes"].append(
                        f"ambiguous glyph: {s!r} may be a flattened subscript "
                        f"({s[0]}_{s[1:]}) or a flattened power ({s[0]}^{s[1:]}); "
                        "read as one symbol, flagged not silently resolved")
        # equation chains A = B = C give derivation steps
        rec["chain_steps"] = []
        raw_parts = re.split(r"(?<![<>!])=(?!=)", f["raw"])
        if len(raw_parts) >= 3:
            for a, b in zip(raw_parts, raw_parts[1:]):
                rec["chain_steps"].append({"from": a.strip(), "to": b.strip(),
                                           "operation": "equation chain link"})
        records.append(rec)

    # section windows per formula (neighbouring formulas in same source)
    by_source = {}
    for rec in records:
        by_source.setdefault(rec["source"], []).append(rec)
    for src, recs in by_source.items():
        recs.sort(key=lambda r: r["line"])
        for i, rec in enumerate(recs):
            rec["_prev_line"] = recs[i - 1]["line"] if i else 0
            rec["_next_line"] = recs[i + 1]["line"] if i + 1 < len(recs) else 10 ** 9

    # symbol grounding: document mentions first, flat file overrides/adds
    grounded = ground_symbols(sorted(all_symbols), materials)
    symbol_table = []
    for s in sorted(all_symbols):
        g = grounded.get(s, {"definitions": [], "units": [], "ranges": []})
        fs = flat_symbols.get(s) or {}
        defs = g["definitions"]
        distinct_defs = []
        for d in defs:
            if d["definition"] not in distinct_defs:
                distinct_defs.append(d["definition"])
        distinct_units = sorted({m["unit"] for m in g["units"]})
        entry = {
            "symbol": s,
            "occurrences": len(all_symbols[s]),
            "formulas": all_symbols[s],
            "definition": fs.get("definition",
                                 defs[0]["definition"] if defs else None),
            "definition_locator": fs.get(
                "definition_locator", defs[0]["locator"] if defs else None),
            "all_definitions": defs,
            "source_class": fs.get("source_class",
                                   "document" if defs else "undefined"),
            "unit": fs.get("unit",
                           distinct_units[0] if len(distinct_units) == 1 else None),
            "unit_mentions": g["units"],
            "unit_conflict": distinct_units if len(distinct_units) > 1 else None,
            "range": fs.get("range",
                            g["ranges"][0]["range"] if g["ranges"] else None),
            "range_locator": g["ranges"][0]["locator"] if g["ranges"] else None,
        }
        if entry["definition"] is None:
            entry["conclusion"] = ("undefined in the supplied material; "
                                   "no definition was invented")
        elif len(distinct_defs) > 1:
            entry["conclusion"] = (
                f"notation conflict: the document defines {s} "
                f"{len(distinct_defs)} different ways "
                f"({'; '.join(distinct_defs)}); each formula's checks use "
                "its section-local reading and the conflict is reported, "
                "not merged")
        elif entry["source_class"] == "document":
            entry["conclusion"] = "defined in the document (locator given)"
        else:
            entry["conclusion"] = f"definition supplied as {entry['source_class']}"
        if entry["unit_conflict"]:
            entry["conclusion"] += (
                f"; unit conflict across sections: {entry['unit_conflict']}")
        symbol_table.append(entry)
    sym_info = {e["symbol"]: e for e in symbol_table}
    ranges = {s: tuple(e["range"]) for s, e in sym_info.items() if e["range"]}

    def formula_unit_dims(rec):
        dims = {}
        for s in rec.get("symbols", []):
            fs = flat_symbols.get(s) or {}
            unit, _loc = resolve_unit(
                s, grounded.get(s, {}).get("units", []), rec,
                flat_unit=fs.get("unit"))
            dims[s] = parse_unit(unit)
        return dims

    # per-formula checks
    derivations = []
    for rec in records:
        if rec["verdict"] is not None:
            continue
        ast = rec["ast"]
        dims, problems = dimension_check(ast, formula_unit_dims(rec))
        hard = [p for p in problems if p["kind"] in (
            "dimension_mismatch_equation", "dimension_mismatch_addition",
            "dimensioned_exponent", "dimensioned_function_argument")]
        rec["checks"]["dimension"] = {
            "overall": dims_str(dims), "problems": problems,
            "hard_problems": hard}
        # numeric tests: extracted claims + flat tests
        tests = []
        lhs_sym = None
        if ast["op"] in ("eq", "approx", "chain") and ast["args"][0]["op"] == "sym":
            lhs_sym = ast["args"][0]["name"]
        if lhs_sym:
            # environment scoped to this formula's section: assignments
            # stated after the formula and no later than the claim, so a
            # same-named symbol in another section cannot leak in.
            for p in pairs:
                if p["symbol"] == lhs_sym and p["source"] == rec["source"] \
                        and rec["line"] <= p["line"] < rec["_next_line"]:
                    env = {}
                    for q in pairs:
                        if q["symbol"] != lhs_sym \
                                and q["symbol"] in rec["symbols"] \
                                and q["source"] == rec["source"] \
                                and rec["line"] <= q["line"] <= p["line"]:
                            env[q["symbol"]] = q["value"]
                    tests.append({"label": f"document claim at {p['locator']}",
                                  "values": env, "claimed": p["value"],
                                  "origin": "extracted"})
        for t in flat_tests:
            if t.get("formula") == rec["id"]:
                tests.append({"label": t.get("label", "agent-supplied test"),
                              "values": t.get("values") or {},
                              "claimed": t.get("claimed"),
                              "origin": "adjudicate_flat"})
        test_results = []
        for t in tests:
            if t["claimed"] is None:
                continue
            res = probe_claim(ast, t["values"], float(t["claimed"]),
                              tol=float(t.get("tolerance", 1e-6)))
            res["label"] = t["label"]
            res["origin"] = t["origin"]
            test_results.append(res)
        rec["checks"]["numeric"] = test_results
        # Note: the two sides of a defining equation use different symbol
        # sets, so identity probing does not apply to the equation
        # itself; it is reserved for derivation steps (same symbol set).
        # limit probes from flat file
        lim_results = []
        for lm in flat_limits:
            if lm.get("formula") == rec["id"]:
                base = {s: (ranges[s][0] + ranges[s][1]) / 2 if s in ranges
                        else 1.0 for s in rec["symbols"]}
                base.update(lm.get("base_values") or {})
                approach = lm.get("approach", "zero_plus")
                if approach == "point":
                    approach = ("point", float(lm["point"]),
                                lm.get("side", "right"))
                res = limit_probe(ast, lm["variable"], approach, base)
                res["claim"] = lm.get("claim")
                res["label"] = lm.get("label", "limit probe")
                lim_results.append(res)
        if lim_results:
            rec["checks"]["limits"] = lim_results
        # verdict (concluded, precedence-ordered)
        mismatches = [t for t in test_results if t["verdict"] == "mismatch"]
        matches = [t for t in test_results if t["verdict"] == "match"]
        if hard:
            rec["verdict"] = "dimension_mismatch"
            rec["verdict_reason"] = "; ".join(
                f"{p['kind']} at {p.get('path', '/')}" for p in hard)
        elif mismatches:
            m0 = mismatches[0]
            rec["verdict"] = "claim_falsified"
            rec["verdict_reason"] = (
                f"claimed value {m0['claimed']} does not recompute: "
                f"computed {m0['computed']:.10g} (rel. diff "
                f"{m0['rel_diff']:.4g}) at {m0['env']}")
        elif dims is not None or matches:
            rec["verdict"] = "verified"
            scope = []
            if dims is not None:
                scope.append(f"dimensionally homogeneous ({dims_str(dims)})")
            if matches:
                scope.append(f"{len(matches)} claimed value(s) recompute "
                             "within tolerance")
            if not test_results:
                scope.append("no claimed numeric value in the material to "
                             "recompute; verification scope is dimensional")
            rec["verdict_reason"] = "; ".join(scope)
        else:
            rec["verdict"] = "cannot_verify"
            reasons = []
            if dims is None:
                reasons.append("dimension unknown (some symbol has no unit "
                               "in the material, or its unit conflicts "
                               "across sections)")
            if not test_results:
                reasons.append("no claimed numeric value to recompute")
            rec["verdict_reason"] = ("; ".join(reasons) +
                                     " — transcription and symbol inventory "
                                     "are delivered; supply units/values in "
                                     "adjudicate_flat.json to extend the check")
        if rec["id"] in flat_verdicts:
            rec["verdict_override"] = {
                "script_verdict": rec["verdict"],
                "agent_verdict": flat_verdicts[rec["id"]]}
            rec["verdict"] = flat_verdicts[rec["id"]]
        # chain steps → derivation audit entries
        for i, st in enumerate(rec.get("chain_steps", []), 1):
            derivations.append({"id": f"{rec['id']}-chain{i}",
                                "from": st["from"], "to": st["to"],
                                "operation": st["operation"],
                                "origin": f"equation chain in {rec['locator']}"})

    seen_deriv_ids = {d["id"] for d in derivations}
    for d in flat_derivs:
        did = d.get("id", f"D{len(derivations) + 1}")
        if did in seen_deriv_ids:
            continue  # chain steps prefilled into the flat file by --auto
        seen_deriv_ids.add(did)
        derivations.append({"id": did,
                            "from": d.get("from"), "to": d.get("to"),
                            "operation": d.get("operation", ""),
                            "origin": "adjudicate_flat"})

    derivation_audit = []
    for d in derivations:
        entry = dict(d)
        try:
            a_ast, _ = parse_formula(d["from"])
            b_ast, _ = parse_formula(d["to"])
        except (ParseError, TypeError) as exc:
            entry["verdict"] = "cannot_check"
            entry["reason"] = f"step could not be parsed: {exc}"
            derivation_audit.append(entry)
            continue
        entry["from_latex"] = to_latex(a_ast)
        entry["to_latex"] = to_latex(b_ast)
        syms_a, syms_b = set(symbols_of(a_ast)), set(symbols_of(b_ast))
        if a_ast["op"] == "sym" or b_ast["op"] == "sym":
            entry["verdict"] = "definition_link"
            entry["reason"] = ("a bare symbol is linked to its defining "
                               "expression; this is a definition, not an "
                               "algebraic step, and is checked by the "
                               "dimension/numeric probes on the formula")
            derivation_audit.append(entry)
            continue
        if syms_a != syms_b:
            entry["verdict"] = "assertion_link"
            entry["reason"] = (
                f"the two sides use different symbol sets "
                f"({sorted(syms_a)} vs {sorted(syms_b)}): the step asserts "
                "a physical relation rather than an algebraic rearrangement, "
                "so identity probing does not apply; it is covered by the "
                "formula's dimension and numeric checks")
            derivation_audit.append(entry)
            continue
        try:
            identical = identity_check(a_ast, b_ast)
            entry["canonical"] = {"from": canonical_str(a_ast),
                                  "to": canonical_str(b_ast),
                                  "identical": identical}
        except EvalError as exc:
            identical = None
            entry["canonical"] = {"identical": None, "note": str(exc)}
        if identical:
            entry["verdict"] = "holds"
            entry["reason"] = ("canonical rational-function forms are "
                               "identical; the step is an algebraic identity")
        else:
            probe = probe_identity(a_ast, b_ast, ranges=ranges)
            entry["probe"] = probe
            if probe["verdict"] == "falsified":
                entry["verdict"] = "does_not_follow"
                ce = probe["counterexample"]
                entry["reason"] = (
                    f"counterexample at {ce['env']}: left side "
                    f"{ce['lhs_value']:.10g} vs right side "
                    f"{ce['rhs_value']:.10g} (rel. diff {ce['rel_diff']:.4g})")
            elif probe["verdict"] == "no_counterexample":
                entry["verdict"] = "holds_under_probing"
                entry["reason"] = (f"no counterexample in "
                                   f"{probe['probes_evaluated']} seeded random "
                                   "probes (supporting evidence, not a proof); "
                                   "canonical identity was not established")
            else:
                entry["verdict"] = "cannot_check"
                entry["reason"] = probe.get("reason", "probing failed")
        derivation_audit.append(entry)

    # missing list
    missing = []
    for e in symbol_table:
        if e["definition"] is None:
            missing.append(f"symbol {e['symbol']}: no definition in material "
                           f"(formulas {', '.join(e['formulas'])})")
        if e["unit"] is None and e.get("unit_conflict"):
            missing.append(f"symbol {e['symbol']}: unit conflicts across "
                           f"sections {e['unit_conflict']}; resolved "
                           "section-locally per formula, global unit unknown")
        elif e["unit"] is None:
            missing.append(f"symbol {e['symbol']}: no unit in material; "
                           "dimension unknown")
    for rec in records:
        if rec["verdict"] == "cannot_verify":
            missing.append(f"{rec['id']} ({rec['locator']}): cannot_verify — "
                           f"{rec['verdict_reason']}")
    if not records:
        missing.append("no formula representation found in the supplied "
                       "material; derivation/recomputation requests are "
                       "insufficient_evidence, not reconstructed from prose")

    # contract filling
    formula_public = []
    for rec in records:
        pub = {k: rec[k] for k in ("id", "raw", "kind", "locator", "verdict",
                                   "verdict_reason") if k in rec}
        pub["latex"] = rec.get("latex")
        pub["symbols"] = rec.get("symbols", [])
        pub["parse_notes"] = rec.get("parse_notes", [])
        pub["checks"] = rec.get("checks", {})
        if "verdict_override" in rec:
            pub["verdict_override"] = rec["verdict_override"]
        formula_public.append(pub)

    verdict_counts = {}
    for rec in records:
        verdict_counts[rec["verdict"]] = verdict_counts.get(rec["verdict"], 0) + 1
    summary = (
        f"{len(records)} formula(s) extracted; verdicts: " +
        (", ".join(f"{k}={v}" for k, v in sorted(verdict_counts.items()))
         or "none") +
        f"; {len(symbol_table)} symbol(s) inventoried, "
        f"{sum(1 for e in symbol_table if e['definition'])} defined in the "
        f"document; {len(derivation_audit)} derivation step(s) audited.")
    evidence = [{"formula": r["id"], "locator": r["locator"],
                 "raw": r["raw"]} for r in records]
    evidence += [{"symbol": e["symbol"], "locator": e["definition_locator"],
                  "definition": e["definition"]}
                 for e in symbol_table if e["definition_locator"]]

    canonical = {
        "formulas": formula_public,
        "formula_transcription": [
            {"id": r["id"], "locator": r["locator"], "raw": r["raw"],
             "latex": r.get("latex"), "parse_notes": r.get("parse_notes", [])}
            for r in records],
        "symbol_table": symbol_table,
        "derivation_audit": derivation_audit,
        "numeric_verification": [
            {"formula": r["id"], "tests": r["checks"].get("numeric", []),
             "identity_probe": r["checks"].get("identity_probe")}
            for r in records if "ast" in r],
        "dimension_checks": [
            {"formula": r["id"], "overall": r["checks"]["dimension"]["overall"],
             "problems": r["checks"]["dimension"]["problems"]}
            for r in records if "dimension" in r.get("checks", {})],
        "limit_checks": [
            {"formula": r["id"], "limits": r["checks"]["limits"]}
            for r in records if "limits" in r.get("checks", {})],
        "evidence_locators": evidence,
        "summary": summary,
        "uncertainty": missing,
        "limits": [
            "Randomized probing can falsify an identity with a concrete "
            "counterexample; agreement over probes is supporting evidence, "
            "not a proof. Canonical-form identity is exact for rational "
            "functions of the supported operations.",
            "Symbols without a document definition or unit are reported "
            "undefined/unknown; no definition or unit is invented.",
            "Formulas in images without a text/MathML representation "
            "cannot be parsed by this pipeline and are reported as "
            "cannot_verify with the missing representation named.",
        ],
        "sources": sorted({r["source"] for r in records}) or
                   [m[0] for m in materials],
        "status": None,  # filled below
        "missing": missing,
        "verdict_counts": verdict_counts,
    }

    aliases = [
        (("公式转写", "转写", "transcription", "latex", "公式识别"), "formula_transcription"),
        (("变量表", "符号表", "symbol", "变量"), "symbol_table"),
        (("推导", "derivation"), "derivation_audit"),
        (("数值", "复算", "numeric", "核验"), "numeric_verification"),
        (("量纲", "dimension", "单位"), "dimension_checks"),
        (("边界", "极限", "limit"), "limit_checks"),
        (("证据", "定位", "evidence", "locator", "来源"), "evidence_locators"),
        (("公式", "formula"), "formulas"),
        (("不确定", "uncertainty"), "uncertainty"),
        (("限制", "limits", "局限"), "limits"),
        (("结论", "摘要", "summary", "结果"), "summary"),
        (("状态", "status"), "status"),
    ]
    result = {"case_id": case_id}
    result.update(canonical)
    unfilled = []
    for field in contract:
        if field in result and field != "status":
            continue
        target = None
        low = str(field).lower()
        for keys, canon in aliases:
            if any(k.lower() in low for k in keys):
                target = canon
                break
        if target is not None:
            result[field] = canonical[target]
        else:
            result[field] = None
            unfilled.append(field)
    result["unfilled_contract_fields"] = unfilled
    if unfilled:
        missing.append("unfilled contract fields (no evidence in material "
                       "maps to them): " + ", ".join(unfilled))
        result["uncertainty"] = missing
        result["missing"] = missing

    cannot = [r for r in records if r["verdict"] == "cannot_verify"]
    if not records:
        status = "partial"
        status_reason = ("no formula representation in the supplied material; "
                         "only explicitly stated metrics/conditions can be "
                         "checked — derivation and recomputation requests "
                         "are insufficient_evidence")
    elif unfilled or cannot:
        status = "partial"
        bits = []
        if unfilled:
            bits.append(f"{len(unfilled)} contract field(s) unfilled")
        if cannot:
            bits.append(f"{len(cannot)} formula(s) cannot_verify (reasons "
                        "recorded per formula)")
        status_reason = "; ".join(bits)
    else:
        status = "completed"
        status_reason = ("every formula reached a concluded verdict and "
                         "every contract field is filled")
    result["status"] = status
    result["status_reason"] = status_reason
    if "status" in contract:
        result["status"] = status

    # self-check
    problems = []
    if result.get("case_id") != case_id:
        problems.append("case_id mismatch")
    for field in contract:
        if field not in result:
            problems.append(f"contract field missing: {field}")
    for rec in records:
        if rec["verdict"] not in VERDICTS:
            problems.append(f"{rec['id']} verdict not concluded: {rec['verdict']}")
    for e in symbol_table:
        if "conclusion" not in e:
            problems.append(f"symbol {e['symbol']} has no conclusion")
    self_check = "PASS" if not problems else "FAIL"
    result["self_check"] = {"result": self_check, "problems": problems}

    # write artifacts
    def dump(name, obj):
        with open(os.path.join(out_dir, name), "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, indent=2)

    dump("result.json", result)
    dump("formulas.json", formula_public)
    dump("symbol_table.json", symbol_table)
    dump("verification.json", {
        "numeric": canonical["numeric_verification"],
        "dimensions": canonical["dimension_checks"],
        "limits": canonical["limit_checks"]})
    dump("derivation_audit.json", derivation_audit)

    report = [f"# Formula verification report — case {case_id}", "",
              f"Status: **{status}** — {status_reason}", "", summary, ""]
    for rec in records:
        report.append(f"## {rec['id']} ({rec['locator']}) — {rec['verdict']}")
        report.append(f"- Raw: `{rec['raw']}`")
        if rec.get("latex"):
            report.append(f"- LaTeX (re-rendered from AST): `{rec['latex']}`")
        report.append(f"- Verdict reason: {rec['verdict_reason']}")
        dim = rec.get("checks", {}).get("dimension")
        if dim:
            report.append(f"- Dimension: {dim['overall']}; "
                          f"{len(dim['problems'])} problem(s)")
            for p in dim["problems"]:
                report.append(f"  - {p['kind']} at {p.get('path', '/')}: {p.get('note', '')}")
        for t in rec.get("checks", {}).get("numeric", []):
            report.append(f"- Numeric [{t['label']}]: {t['verdict']}"
                          + (f" computed {t.get('computed')} vs claimed "
                             f"{t.get('claimed')} (rel. diff {t.get('rel_diff')})"
                             if "computed" in t else f" — {t.get('error', '')}"))
        ip = rec.get("checks", {}).get("identity_probe")
        if ip:
            report.append(f"- Identity probe: {ip['verdict']} "
                          f"({ip['probes_evaluated']} evaluated, "
                          f"{ip['probes_failed']} failed)")
        for n in rec.get("parse_notes", []):
            report.append(f"- Parse note: {n}")
        report.append("")
    report.append("## Symbol table")
    report.append("| Symbol | Definition (source) | Unit | Conclusion |")
    report.append("|---|---|---|---|")
    for e in symbol_table:
        report.append(f"| {e['symbol']} | {e['definition'] or '—'} "
                      f"({e['source_class']}) | {e['unit'] or 'unknown'} | "
                      f"{e['conclusion']} |")
    report.append("")
    report.append("## Derivation audit")
    for d in derivation_audit:
        report.append(f"- **{d['id']}** `{d.get('from')}` → `{d.get('to')}`: "
                      f"**{d['verdict']}** — {d.get('reason', '')}")
    report.append("")
    report.append("## Missing / uncertainty")
    for m in missing:
        report.append(f"- {m}")
    with open(os.path.join(out_dir, "report.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(report) + "\n")

    review = ["# Review queue — what needs the agent's judgement", "",
              "Edit ONLY adjudicate_flat.json (same directory), then run build.",
              ""]
    for m in missing:
        review.append(f"- {m}")
    review.append("")
    review.append("Formulas by verdict:")
    for rec in records:
        review.append(f"- {rec['id']} [{rec['verdict']}] {rec['locator']}: "
                      f"{rec['verdict_reason']}")
    with open(os.path.join(work_dir, "review.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(review) + "\n")

    print(f"FORMULAS: {len(records)}  SYMBOLS: {len(symbol_table)}  "
          f"DERIVATIONS: {len(derivation_audit)}")
    print("MISSING: " + ("; ".join(missing) if missing else "none"))
    print(f"STATUS: {status}")
    print(f"SELF_CHECK: {self_check}" + (f" — {'; '.join(problems)}" if problems else ""))
    return result, records, symbol_table, derivations


def write_flat(work_dir, records, symbol_table, derivations):
    flat = {
        "_how_to_use": ("The ONE file you edit. symbols: fill definition/unit/"
                        "range/source_class (document|inferred|external) for "
                        "symbols the material leaves undefined — never invent "
                        "a document definition. tests: numeric recomputations "
                        "{formula, values, claimed, label}. derivations: steps "
                        "to audit {id, from, to, operation} (LaTeX or plain). "
                        "limits: boundary probes {formula, variable, approach: "
                        "zero_plus|infinity|point, claim}. verdicts: override "
                        "a formula verdict only with material evidence; the "
                        "script verdict is kept in the audit trail."),
        "symbols": {e["symbol"]: {"definition": e["definition"],
                                  "unit": e["unit"], "range": e["range"],
                                  "source_class": e["source_class"]}
                    for e in symbol_table},
        "tests": [],
        "derivations": [{"id": d["id"], "from": d["from"], "to": d["to"],
                         "operation": d.get("operation", "")}
                        for d in derivations],
        "limits": [],
        "verdicts": {},
    }
    with open(os.path.join(work_dir, "adjudicate_flat.json"), "w",
              encoding="utf-8") as f:
        json.dump(flat, f, ensure_ascii=False, indent=2)
    return flat


def partial_fallback(out_dir, case_id, contract, error):
    os.makedirs(out_dir, exist_ok=True)
    result = {"case_id": case_id, "status": "partial",
              "status_reason": f"pipeline error: {error}",
              "formulas": [], "symbol_table": [], "derivation_audit": [],
              "numeric_verification": [], "evidence_locators": [],
              "summary": "The pipeline failed before completing; this "
                         "partial product set records the failure honestly.",
              "uncertainty": [str(error)], "missing": [str(error)],
              "unfilled_contract_fields": []}
    unfilled = []
    for field in contract:
        if field not in result:
            result[field] = None
            unfilled.append(field)
    result["unfilled_contract_fields"] = unfilled
    result["self_check"] = {"result": "FAIL", "problems": [str(error)]}
    with open(os.path.join(out_dir, "result.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(f"MISSING: pipeline error — {error}")
    print("SELF_CHECK: FAIL")


def cmd_verify(path):
    with open(path, encoding="utf-8") as f:
        result = json.load(f)
    problems = []
    if not result.get("case_id"):
        problems.append("case_id missing")
    out_dir = os.path.dirname(os.path.abspath(path))
    for name in ("formulas.json", "symbol_table.json", "verification.json",
                 "derivation_audit.json", "report.md"):
        if not os.path.exists(os.path.join(out_dir, name)):
            problems.append(f"artifact missing: {name}")
    formulas = result.get("formulas") or []
    if os.path.exists(os.path.join(out_dir, "formulas.json")):
        with open(os.path.join(out_dir, "formulas.json"), encoding="utf-8") as f:
            if len(json.load(f)) != len(formulas):
                problems.append("formulas.json count != result.json count")
    for rec in formulas:
        if rec.get("verdict") not in VERDICTS:
            problems.append(f"{rec.get('id')} verdict not concluded")
    for e in result.get("symbol_table") or []:
        if "conclusion" not in e:
            problems.append(f"symbol {e.get('symbol')} lacks conclusion")
    digest = hashlib.sha256(json.dumps(
        {k: result.get(k) for k in ("case_id", "formulas", "symbol_table",
                                     "derivation_audit")},
        ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]
    print(f"RESULT_DIGEST: {digest}")
    if problems:
        print("VERIFY: FAIL — " + "; ".join(problems))
        return 1
    print("VERIFY: PASS")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("command", nargs="?", default="auto",
                    choices=["auto", "build", "verify"])
    ap.add_argument("--auto", action="store_true")
    ap.add_argument("--input-dir", default="/input")
    ap.add_argument("--work-dir", default="/app/work")
    ap.add_argument("--out-dir", default="/app/output")
    ap.add_argument("target", nargs="?")
    args = ap.parse_args(argv)
    cmd = "auto" if args.auto else args.command
    if cmd == "verify":
        return cmd_verify(args.target or os.path.join(args.out_dir, "result.json"))
    case_id, contract = "unknown-case", {}
    try:
        _case, case_id, _task, _m, contract = load_case(args.input_dir)
    except Exception:
        pass
    try:
        flat = None
        if cmd == "build":
            flat_path = os.path.join(args.work_dir, "adjudicate_flat.json")
            if os.path.exists(flat_path):
                with open(flat_path, encoding="utf-8") as f:
                    flat = json.load(f)
        result, records, symbol_table, derivations = run_pipeline(
            args.input_dir, args.work_dir, args.out_dir, flat=flat)
        if cmd == "auto":
            write_flat(args.work_dir, records, symbol_table, derivations)
            print(f"FLAT_FILE: {os.path.join(args.work_dir, 'adjudicate_flat.json')}")
        return 0
    except Exception as exc:  # failure fallback: partial product set
        partial_fallback(args.out_dir, case_id, contract, exc)
        return 0


if __name__ == "__main__":
    sys.exit(main())
