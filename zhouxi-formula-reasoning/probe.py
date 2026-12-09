#!/usr/bin/env python3
"""probe.py — falsification-oriented verification for parsed formulas.

Three mechanical probes, all stdlib:

1. Dimensional homogeneity with *fractional* exponents (Fraction over
   the SI bases M, L, T, I, Θ, N, J): equation sides, added terms,
   exponents and transcendental arguments are checked; unknown units
   propagate as "unknown", never guessed.
2. Randomized numeric probing (property-based): seeded random
   assignments are drawn for the free symbols and both sides of a
   claimed identity / a claimed numeric value are evaluated. A
   mismatch returns a concrete counterexample assignment — the claim
   is falsified by exhibit, not by opinion. Agreement over N probes
   is reported as "no counterexample in N probes", never as proof.
3. Limit probing: geometric sequences approach a boundary (0+, ∞, or
   a stated point from either side) and the trend is classified
   (tends to zero / grows unbounded / approaches a value / fails),
   so boundary claims in the document can be checked against
   behaviour, including singularities where evaluation breaks.
"""

import math
import random
from fractions import Fraction

from latex_parse import EvalError, evaluate, symbols_of

BASES = ("M", "L", "T", "I", "Θ", "N", "J")

UNIT_DIMS = {
    "kg": {"M": 1}, "g": {"M": 1}, "mg": {"M": 1},
    "m": {"L": 1}, "cm": {"L": 1}, "mm": {"L": 1}, "km": {"L": 1},
    "nm": {"L": 1}, "um": {"L": 1}, "µm": {"L": 1}, "Å": {"L": 1},
    "s": {"T": 1}, "ms": {"T": 1}, "min": {"T": 1}, "h": {"T": 1},
    "A": {"I": 1}, "K": {"Θ": 1}, "mol": {"N": 1}, "cd": {"J": 1},
    "J": {"M": 1, "L": 2, "T": -2}, "kJ": {"M": 1, "L": 2, "T": -2},
    "cal": {"M": 1, "L": 2, "T": -2}, "eV": {"M": 1, "L": 2, "T": -2},
    "W": {"M": 1, "L": 2, "T": -3}, "N": {"M": 1, "L": 1, "T": -2},
    "Pa": {"M": 1, "L": -1, "T": -2}, "Hz": {"T": -1},
    "C": {"I": 1, "T": 1}, "V": {"M": 1, "L": 2, "T": -3, "I": -1},
    "ohm": {"M": 1, "L": 2, "T": -3, "I": -2},
    "Ω": {"M": 1, "L": 2, "T": -3, "I": -2},
    "S": {"M": -1, "L": -2, "T": 3, "I": 2},
    "F": {"M": -1, "L": -2, "T": 4, "I": 2},
    "H": {"M": 1, "L": 2, "T": -2, "I": -2},
    "T": {"M": 1, "T": -2, "I": -1}, "Wb": {"M": 1, "L": 2, "T": -2, "I": -1},
    "lm": {"J": 1}, "lx": {"J": 1, "L": -2},
    "1": {}, "-": {}, "dimensionless": {}, "无量纲": {}, "rad": {},
    "%": {}, "ppm": {},
}

_DIMLESS_FUNCS = {"exp", "ln", "log", "sin", "cos", "tan", "arcsin",
                  "arccos", "arctan", "sinh", "cosh", "tanh"}


def _dims(d=None):
    out = {b: Fraction(0) for b in BASES}
    if d:
        for k, v in d.items():
            out[k] = Fraction(v)
    return out


def dims_str(d):
    if d is None:
        return "unknown"
    parts = []
    for b in BASES:
        e = d[b]
        if e == 0:
            continue
        parts.append(b if e == 1 else f"{b}^{e}")
    return " ".join(parts) if parts else "dimensionless"


def parse_unit(unit):
    """Parse 'kg/m^3', 'Pa*s', 'J/(mol*K)', 's^-1' → dims dict or None."""
    if unit is None:
        return None
    s = str(unit).strip()
    if s in UNIT_DIMS:
        return _dims(UNIT_DIMS[s])
    # tokenize compound units
    toks = []
    i = 0
    while i < len(s):
        ch = s[i]
        if ch.isspace():
            i += 1
        elif ch in "*/()^":
            toks.append(ch)
            i += 1
        elif ch in "+-0123456789.":
            j = i
            while j < len(s) and s[j] in "+-0123456789.":
                j += 1
            toks.append(("num", s[i:j]))
            i = j
        else:
            j = i
            while j < len(s) and (s[j].isalpha() or s[j] in "ΩÅµ"):
                j += 1
            if j == i:
                return None
            toks.append(("unit", s[i:j]))
            i = j
    pos = [0]

    def peek():
        return toks[pos[0]] if pos[0] < len(toks) else None

    def factor():
        t = peek()
        if t == "(":
            pos[0] += 1
            d = expr()
            if peek() != ")":
                raise ValueError("unit paren")
            pos[0] += 1
            return d
        if isinstance(t, tuple) and t[0] == "num":
            pos[0] += 1
            return _dims()
        if isinstance(t, tuple) and t[0] == "unit":
            pos[0] += 1
            if t[1] not in UNIT_DIMS:
                raise ValueError(f"unknown unit {t[1]}")
            return _dims(UNIT_DIMS[t[1]])
        raise ValueError("unit factor")

    def powered():
        d = factor()
        if peek() == "^":
            pos[0] += 1
            t = peek()
            if isinstance(t, tuple) and t[0] == "num":
                pos[0] += 1
                e = Fraction(t[1])
            elif t == "(":
                pos[0] += 1
                t2 = peek()
                if not (isinstance(t2, tuple) and t2[0] == "num"):
                    raise ValueError("unit exponent")
                pos[0] += 1
                e = Fraction(t2[1])
                if peek() != ")":
                    raise ValueError("unit exponent paren")
                pos[0] += 1
            else:
                raise ValueError("unit exponent")
            return {b: d[b] * e for b in BASES}
        return d

    def expr():
        d = powered()
        while peek() in ("*", "/"):
            op = peek()
            pos[0] += 1
            d2 = powered()
            sgn = 1 if op == "*" else -1
            d = {b: d[b] + sgn * d2[b] for b in BASES}
        return d

    try:
        out = expr()
        if pos[0] != len(toks):
            return None
        return out
    except (ValueError, ZeroDivisionError):
        return None


def dimension_check(node, unit_dims, path="/"):
    """unit_dims: {symbol: dims dict or None}. Returns (dims or None,
    problems list). None means some needed unit is unknown."""
    problems = []

    def rec(n, p):
        op = n["op"]
        if op == "num":
            return _dims()
        if op == "sym":
            d = unit_dims.get(n["name"], None)
            if d is None:
                problems.append({"kind": "symbol_without_unit",
                                 "symbol": n["name"], "path": p,
                                 "note": "no unit supplied; dimension unknown, not guessed"})
            return d
        if op == "neg":
            return rec(n["args"][0], p + "/neg")
        if op in ("add", "sub"):
            ds = [rec(a, f"{p}/{op}[{i}]") for i, a in enumerate(n["args"])]
            known = [d for d in ds if d is not None]
            if known and any(d != known[0] for d in known[1:]):
                problems.append({"kind": "dimension_mismatch_addition",
                                 "path": p,
                                 "terms": [dims_str(d) for d in ds],
                                 "note": "added/subtracted terms must share one dimension"})
                return None
            return known[0] if known and len(known) == len(ds) else None
        if op == "mul":
            out = _dims()
            for i, a in enumerate(n["args"]):
                d = rec(a, f"{p}/mul[{i}]")
                if d is None:
                    return None
                out = {b: out[b] + d[b] for b in BASES}
            return out
        if op == "div":
            d1 = rec(n["args"][0], p + "/div[0]")
            d2 = rec(n["args"][1], p + "/div[1]")
            if d1 is None or d2 is None:
                return None
            return {b: d1[b] - d2[b] for b in BASES}
        if op == "pow":
            db = rec(n["args"][0], p + "/pow[0]")
            de = rec(n["args"][1], p + "/pow[1]")
            if de is not None and any(de[b] != 0 for b in BASES):
                problems.append({"kind": "dimensioned_exponent", "path": p,
                                 "exponent_dims": dims_str(de),
                                 "note": "an exponent must be dimensionless"})
            exp_node = n["args"][1]
            if db is None:
                return None
            # constant exponent?
            try:
                e = evaluate(exp_node, {})
                fe = Fraction(e).limit_denominator(1000)
                return {b: db[b] * fe for b in BASES}
            except EvalError:
                problems.append({"kind": "nonconstant_exponent", "path": p,
                                 "note": "dimension of a symbolic power cannot be fixed"})
                return None
        if op == "func":
            da = rec(n["args"][0], p + "/func")
            if n["name"] in _DIMLESS_FUNCS:
                if da is not None and any(da[b] != 0 for b in BASES):
                    problems.append({"kind": "dimensioned_function_argument",
                                     "path": p, "function": n["name"],
                                     "argument_dims": dims_str(da),
                                     "note": "exp/log/trig arguments must be dimensionless"})
                return _dims() if da is not None else None
            if n["name"] == "sqrt":
                if da is None:
                    return None
                return {b: da[b] / 2 for b in BASES}
            if n["name"] == "abs":
                return da
            return None
        if op in ("sum", "prod"):
            rec(n["lo"], p + "/lo") if n.get("lo") else None
            rec(n["hi"], p + "/hi") if n.get("hi") else None
            inner = dict(unit_dims)
            inner[n["var"]] = _dims()
            saved = unit_dims.copy()
            unit_dims.clear()
            unit_dims.update(inner)
            try:
                return rec(n["body"], p + "/body")
            finally:
                unit_dims.clear()
                unit_dims.update(saved)
        if op in ("eq", "approx", "ineq", "propto", "chain"):
            ds = [rec(a, f"{p}/side[{i}]") for i, a in enumerate(n["args"])]
            known = [d for d in ds if d is not None]
            if known and any(d != known[0] for d in known[1:]):
                problems.append({"kind": "dimension_mismatch_equation",
                                 "path": p,
                                 "sides": [dims_str(d) for d in ds],
                                 "note": "all sides of an equation/chain must share one dimension"})
                return None
            return known[0] if known and len(known) == len(ds) else None
        return None

    dims = rec(node, path)
    # dedupe symbol_without_unit per symbol
    seen, out = set(), []
    for pr in problems:
        key = (pr["kind"], pr.get("symbol", ""), pr.get("path", ""))
        if pr["kind"] == "symbol_without_unit":
            key = (pr["kind"], pr.get("symbol", ""))
        if key not in seen:
            seen.add(key)
            out.append(pr)
    return dims, out


# --------------------------------------------------------------------------
# Randomized probing
# --------------------------------------------------------------------------

def _sample_env(symbols, ranges, rng):
    env = {}
    for s in symbols:
        lo, hi = ranges.get(s, (0.1, 10.0))
        lo, hi = float(lo), float(hi)
        if lo > 0 and hi > lo:
            env[s] = math.exp(rng.uniform(math.log(lo), math.log(hi)))
        else:
            env[s] = rng.uniform(lo, hi)
    return env


def probe_identity(lhs, rhs, ranges=None, n_probes=200, tol=1e-9,
                   seed=20261209):
    """Evaluate lhs vs rhs on seeded random assignments.
    Returns dict with verdict: 'no_counterexample' | 'falsified' |
    'cannot_probe' (every sample failed to evaluate)."""
    ranges = ranges or {}
    syms = sorted(set(symbols_of(lhs)) | set(symbols_of(rhs)))
    rng = random.Random(seed)
    worst = None
    evaluated = failed = 0
    for _ in range(n_probes):
        env = _sample_env(syms, ranges, rng)
        try:
            a = evaluate(lhs, env)
            b = evaluate(rhs, env)
        except EvalError:
            failed += 1
            continue
        evaluated += 1
        denom = max(abs(a), abs(b), 1e-300)
        rel = abs(a - b) / denom
        if worst is None or rel > worst["rel_diff"]:
            worst = {"env": {k: round(v, 10) for k, v in env.items()},
                     "lhs_value": a, "rhs_value": b, "rel_diff": rel}
        if rel > tol:
            return {"verdict": "falsified", "probes_evaluated": evaluated,
                    "probes_failed": failed, "counterexample": worst,
                    "tolerance": tol, "seed": seed}
    if evaluated == 0:
        return {"verdict": "cannot_probe", "probes_evaluated": 0,
                "probes_failed": failed,
                "reason": "every sampled assignment failed to evaluate "
                          "(singularity or domain error on both sides)",
                "tolerance": tol, "seed": seed}
    return {"verdict": "no_counterexample", "probes_evaluated": evaluated,
            "probes_failed": failed, "max_rel_diff": worst["rel_diff"],
            "worst_case": worst, "tolerance": tol, "seed": seed}


def probe_claim(ast, env, claimed, tol=1e-6):
    """Evaluate ast (equation RHS if eq) at env; compare with claimed."""
    target = ast["args"][1] if ast["op"] in ("eq", "approx", "chain") else ast
    try:
        value = evaluate(target, env)
    except EvalError as exc:
        return {"verdict": "cannot_evaluate", "error": str(exc),
                "claimed": claimed}
    denom = max(abs(value), abs(claimed), 1e-300)
    rel = abs(value - claimed) / denom
    return {"verdict": "match" if rel <= tol else "mismatch",
            "computed": value, "claimed": claimed, "rel_diff": rel,
            "tolerance": tol, "env": dict(env)}


# --------------------------------------------------------------------------
# Limit probing
# --------------------------------------------------------------------------

def limit_probe(ast, var, approach, base_env=None, steps=8):
    """approach: 'zero_plus' | 'infinity' | ('point', a, 'left'|'right').
    Returns classification + the sampled sequence."""
    target = ast["args"][1] if ast["op"] in ("eq", "approx") else ast
    base_env = dict(base_env or {})
    if approach == "zero_plus":
        xs = [10.0 ** (-k) for k in range(steps)]
    elif approach == "infinity":
        xs = [10.0 ** k for k in range(steps)]
    else:
        _, a, side = approach
        sgn = -1 if side == "left" else 1
        xs = [a + sgn * 10.0 ** (-k) for k in range(steps)]
    seq, failures = [], 0
    for x in xs:
        env = dict(base_env)
        env[var] = x
        try:
            seq.append({"x": x, "value": evaluate(target, env)})
        except EvalError as exc:
            failures += 1
            seq.append({"x": x, "error": str(exc)})
    vals = [s["value"] for s in seq if "value" in s]
    if not vals:
        trend = "fails_everywhere"
    elif abs(vals[-1]) < 1e-8 and abs(vals[-1]) <= abs(vals[0]):
        trend = "tends_to_zero"
    elif abs(vals[-1]) >= abs(vals[0]) * 100 and \
            (len(vals) < 2 or abs(vals[-1]) > abs(vals[-2])):
        trend = "grows_unbounded"
    elif len(vals) >= 3 and abs(vals[-1] - vals[-2]) <= 1e-6 * max(1.0, abs(vals[-1])):
        trend = f"approaches {vals[-1]:.10g}"
    else:
        trend = "no_simple_trend"
    return {"variable": var, "approach": str(approach), "trend": trend,
            "sequence": seq, "evaluation_failures": failures}
