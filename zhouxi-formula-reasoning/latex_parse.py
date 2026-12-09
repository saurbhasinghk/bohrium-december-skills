#!/usr/bin/env python3
"""latex_parse.py — text-first formula parsing for the formula-probe skill.

Parses formulas *as written in documents* — LaTeX ($...$, \\frac, \\sqrt,
sub/superscripts, Greek commands, juxtaposition) and plain infix text
(``k = A*exp(-Ea/(R*T))``) — into an AST, renders the AST back to LaTeX
for a transcription cross-check, evaluates it numerically, and reduces
it to a canonical rational-function form so that two expressions can be
tested for algebraic identity mechanically (derivation-step checking).

Stdlib only. AST nodes are dicts:
  {"op":"num","value":2.5}            {"op":"sym","name":"E_a"}
  {"op":"add"|"sub"|"mul"|"div","args":[A,B,...]}
  {"op":"pow","args":[base,exponent]} {"op":"neg","args":[A]}
  {"op":"func","name":"exp","args":[A]}
  {"op":"sum","var":"i","lo":A,"hi":B,"body":C}
  {"op":"eq"|"approx","args":[LHS,RHS]}
"""

import math
import re
from fractions import Fraction

GREEK = {
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ε",
    "varepsilon": "ε", "zeta": "ζ", "eta": "η", "theta": "θ", "iota": "ι",
    "kappa": "κ", "lambda": "λ", "mu": "μ", "nu": "ν", "xi": "ξ", "pi": "π",
    "rho": "ρ", "sigma": "σ", "tau": "τ", "upsilon": "υ", "phi": "φ",
    "varphi": "φ", "chi": "χ", "psi": "ψ", "omega": "ω", "Gamma": "Γ",
    "Delta": "Δ", "Theta": "Θ", "Lambda": "Λ", "Xi": "Ξ", "Pi": "Π",
    "Sigma": "Σ", "Phi": "Φ", "Psi": "Ψ", "Omega": "Ω",
}
FUNCS = {"exp", "ln", "log", "sin", "cos", "tan", "arcsin", "arccos",
         "arctan", "sinh", "cosh", "tanh", "abs", "sqrt", "min", "max"}
# single-letter function names in plain mode that must not be split
PLAIN_FUNCS = FUNCS


class ParseError(Exception):
    pass


class EvalError(Exception):
    pass


# --------------------------------------------------------------------------
# Tokenizer
# --------------------------------------------------------------------------

TOKEN_RE = re.compile(r"""
    (?P<ws>\s+)
  | (?P<num>\d+(?:\.\d*)?(?:[eE][+-]?\d+)?|\.\d+(?:[eE][+-]?\d+)?)
  | (?P<cmd>\\[a-zA-Z]+)
  | (?P<name>[A-Za-z][A-Za-z0-9]*)
  | (?P<greek>[α-ωΑ-Ω])
  | (?P<op><=|>=|!=|≈|≤|≥|·|×|÷|−|.)
""", re.VERBOSE)


def tokenize(text):
    toks, pos = [], 0
    text = text.replace("\\left", "").replace("\\right", "")
    text = text.replace("\\,", " ").replace("\\;", " ").replace("\\!", "")
    text = text.replace("\\ ", " ").replace("~", " ")
    for m in TOKEN_RE.finditer(text):
        kind = m.lastgroup
        if kind == "ws":
            continue
        toks.append((kind, m.group()))
    toks.append(("end", ""))
    return toks


class Parser:
    """Recursive-descent parser. latex_mode=True: single letters are
    symbols and juxtaposition is implicit multiplication (LaTeX style).
    latex_mode=False: multi-letter names are single symbols."""

    def __init__(self, text, latex_mode=True):
        self.toks = tokenize(text)
        self.i = 0
        self.latex = latex_mode
        self.notes = []

    def peek(self):
        return self.toks[self.i]

    def next(self):
        t = self.toks[self.i]
        self.i += 1
        return t

    def expect_op(self, ch):
        k, v = self.next()
        if v != ch:
            raise ParseError(f"expected {ch!r}, got {v!r}")

    def parse(self):
        node = self.parse_relation()
        if self.peek()[0] != "end":
            raise ParseError(f"trailing tokens from {self.peek()[1]!r}")
        return node

    def parse_relation(self):
        left = self.parse_expr()
        k, v = self.peek()
        rel = {"=": "eq", "≈": "approx", "\\approx": "approx",
               "\\simeq": "approx", "\\propto": "propto"}
        if v in rel or (k == "cmd" and v in rel):
            op = rel[v]
            sides = [left]
            while self.peek()[1] in rel or \
                    (self.peek()[0] == "cmd" and self.peek()[1] in rel):
                self.next()
                sides.append(self.parse_expr())
            if len(sides) == 2:
                return {"op": op, "args": sides}
            return {"op": "chain", "args": sides}
        if v in ("<", ">", "≤", "≥", "<=", ">=", "\\leq", "\\geq", "\\le", "\\ge"):
            self.next()
            right = self.parse_expr()
            return {"op": "ineq", "rel": v, "args": [left, right]}
        return left

    def parse_expr(self):
        node = self.parse_term()
        while self.peek()[1] in ("+", "-", "−"):
            op = self.next()[1]
            rhs = self.parse_term()
            node = {"op": "add" if op == "+" else "sub", "args": [node, rhs]}
        return node

    def _starts_factor(self):
        k, v = self.peek()
        if k in ("num", "greek"):
            return True
        if k == "name":
            return True
        if k == "cmd":
            return v[1:] in GREEK or v[1:] in FUNCS or v in (
                "\\frac", "\\dfrac", "\\tfrac", "\\sqrt", "\\sum", "\\prod",
                "\\mathrm", "\\text", "\\operatorname", "\\infty")
        return v in ("(", "{", "|")

    def parse_term(self):
        node = self.parse_factor()
        while True:
            k, v = self.peek()
            if v in ("*", "·", "×", "\\cdot", "\\times"):
                self.next()
                rhs = self.parse_factor()
                node = {"op": "mul", "args": [node, rhs]}
            elif v in ("/", "÷", "\\div"):
                self.next()
                rhs = self.parse_factor()
                node = {"op": "div", "args": [node, rhs]}
            elif self._starts_factor():
                rhs = self.parse_factor()
                node = {"op": "mul", "args": [node, rhs]}
                if "implicit multiplication (juxtaposition)" not in self.notes:
                    self.notes.append("implicit multiplication (juxtaposition)")
            else:
                return node

    def parse_factor(self):
        node = self.parse_unary()
        if self.peek()[1] == "^":
            self.next()
            exp = self.parse_exponent()
            node = {"op": "pow", "args": [node, exp]}
        return node

    def parse_exponent(self):
        if self.peek()[1] == "{":
            self.next()
            node = self.parse_expr()
            self.expect_op("}")
            return node
        return self.parse_unary()

    def parse_unary(self):
        if self.peek()[1] in ("-", "−"):
            self.next()
            return {"op": "neg", "args": [self.parse_unary()]}
        if self.peek()[1] == "+":
            self.next()
            return self.parse_unary()
        return self.parse_atom()

    def _subscript(self):
        """Consume _x or _{...}; return suffix string like '_a' / '_1'."""
        self.next()  # '_'
        if self.peek()[1] == "{":
            self.next()
            parts = []
            depth = 1
            while depth:
                k, v = self.next()
                if k == "end":
                    raise ParseError("unterminated subscript")
                if v == "{":
                    depth += 1
                elif v == "}":
                    depth -= 1
                    if depth == 0:
                        break
                parts.append(v)
            return "_" + "".join(parts)
        k, v = self.next()
        if k == "cmd" and v[1:] in GREEK:
            return "_" + GREEK[v[1:]]
        return "_" + v

    def parse_atom(self):
        k, v = self.next()
        if k == "num":
            return {"op": "num", "value": float(v)}
        if k == "greek":
            name = v
            # ΔT convention: a capital Greek letter fused with one letter
            # is a single symbol (temperature difference, increment).
            if name in ("Δ", "δ") and self.peek()[0] == "name" \
                    and len(self.peek()[1]) == 1:
                name += self.next()[1]
            if self.peek()[1] == "_":
                name += self._subscript()
            return {"op": "sym", "name": name}
        if k == "name":
            if v in PLAIN_FUNCS and self.peek()[1] == "(":
                self.next()
                arg = self.parse_expr()
                self.expect_op(")")
                return {"op": "func", "name": v, "args": [arg]}
            if self.latex and len(v) > 1 and v not in PLAIN_FUNCS:
                # LaTeX: a run of letters is a product of symbols.
                self.i -= 1
                node = None
                for ch in v:
                    self.i += 0  # consume letters one by one below
                    sym = {"op": "sym", "name": ch}
                    node = sym if node is None else {"op": "mul", "args": [node, sym]}
                self.next()  # consume the whole name token once
                self.notes.append(f"letter run {v!r} read as product of symbols")
                if self.peek()[1] == "_":
                    # subscript binds to the last letter only
                    sub = self._subscript()
                    if node["op"] == "mul":
                        node["args"][1] = {"op": "sym",
                                           "name": node["args"][1]["name"] + sub}
                    else:
                        node = {"op": "sym", "name": node["name"] + sub}
                return node
            name = v
            if self.peek()[1] == "_":
                name += self._subscript()
            return {"op": "sym", "name": name}
        if k == "cmd":
            c = v[1:]
            if c in GREEK:
                name = GREEK[c]
                if name in ("Δ", "δ") and self.peek()[0] == "name" \
                        and len(self.peek()[1]) == 1:
                    name += self.next()[1]
                if self.peek()[1] == "_":
                    name += self._subscript()
                return {"op": "sym", "name": name}
            if c in ("frac", "dfrac", "tfrac"):
                num = self._braced()
                den = self._braced()
                return {"op": "div", "args": [num, den]}
            if c == "sqrt":
                if self.peek()[1] == "[":
                    self.next()
                    root = self.parse_expr()
                    self.expect_op("]")
                    arg = self._braced()
                    return {"op": "pow", "args": [arg,
                            {"op": "div", "args": [{"op": "num", "value": 1.0}, root]}]}
                return {"op": "func", "name": "sqrt", "args": [self._braced()]}
            if c in FUNCS:
                if self.peek()[1] == "(":
                    self.next()
                    arg = self.parse_expr()
                    self.expect_op(")")
                elif self.peek()[1] == "{":
                    arg = self._braced()
                else:
                    arg = self.parse_factor()
                return {"op": "func", "name": c, "args": [arg]}
            if c in ("sum", "prod"):
                lo = hi = None
                var = "i"
                if self.peek()[1] == "_":
                    self.next()
                    if self.peek()[1] == "{":
                        self.next()
                        lo_node = self.parse_relation()
                        self.expect_op("}")
                    else:
                        lo_node = self.parse_unary()
                    if lo_node["op"] == "eq":
                        var = lo_node["args"][0].get("name", "i")
                        lo = lo_node["args"][1]
                    else:
                        lo = lo_node
                if self.peek()[1] == "^":
                    self.next()
                    hi = self._braced() if self.peek()[1] == "{" else self.parse_unary()
                body = self.parse_factor()
                return {"op": "sum" if c == "sum" else "prod", "var": var,
                        "lo": lo, "hi": hi, "body": body}
            if c in ("bar", "hat", "tilde", "vec", "dot", "ddot",
                     "overline", "underline", "widehat", "widetilde"):
                inner = self._braced()
                if inner["op"] == "sym":
                    name = inner["name"] + "_" + c
                else:
                    name = to_latex(inner) + "_" + c
                if self.peek()[1] == "_":
                    name += self._subscript()
                return {"op": "sym", "name": name}
            if c in ("mathrm", "text", "operatorname", "mathbf", "mathit"):
                inner = self._braced_raw()
                name = inner.strip()
                if self.peek()[1] == "_":
                    name += self._subscript()
                return {"op": "sym", "name": name}
            if c == "infty":
                return {"op": "sym", "name": "inf"}
            if c in ("cdot", "times"):
                raise ParseError("multiplication operator without left operand")
            raise ParseError(f"unsupported LaTeX command \\{c}")
        if v == "(":
            node = self.parse_expr()
            self.expect_op(")")
            return node
        if v == "{":
            node = self.parse_expr()
            self.expect_op("}")
            return node
        if v == "|":
            node = self.parse_expr()
            self.expect_op("|")
            return {"op": "func", "name": "abs", "args": [node]}
        raise ParseError(f"unexpected token {v!r}")

    def _braced(self):
        if self.peek()[1] == "{":
            self.next()
            node = self.parse_expr()
            self.expect_op("}")
            return node
        return self.parse_unary()

    def _braced_raw(self):
        if self.peek()[1] != "{":
            raise ParseError("expected { after text command")
        self.next()
        parts, depth = [], 1
        while depth:
            k, v = self.next()
            if k == "end":
                raise ParseError("unterminated braced text")
            if v == "{":
                depth += 1
            elif v == "}":
                depth -= 1
                if depth == 0:
                    break
            parts.append(v)
        return "".join(parts)


def parse_formula(text, latex_mode=None):
    """Parse a formula string. Returns (ast, notes). Raises ParseError."""
    cleaned = text.strip().strip("$").strip()
    cleaned = cleaned.replace("\\[", "").replace("\\]", "")
    cleaned = cleaned.replace("\\(", "").replace("\\)", "")
    if latex_mode is None:
        latex_mode = ("\\" in cleaned) or ("$" in text)
    p = Parser(cleaned, latex_mode=latex_mode)
    ast = p.parse()
    return ast, p.notes


# --------------------------------------------------------------------------
# Symbol inventory + LaTeX rendering (transcription cross-check)
# --------------------------------------------------------------------------

def symbols_of(node, acc=None):
    if acc is None:
        acc = {}
    if not isinstance(node, dict):
        return acc
    if node.get("op") == "sym":
        acc[node["name"]] = acc.get(node["name"], 0) + 1
    for key in ("args",):
        for a in node.get(key, []) or []:
            symbols_of(a, acc)
    for key in ("lo", "hi", "body"):
        if node.get(key):
            symbols_of(node[key], acc)
    return acc


_GREEK_REV = {v: "\\" + k for k, v in GREEK.items() if len(k) > 1}


def _sym_latex(name):
    if "_" in name:
        base, sub = name.split("_", 1)
        return f"{_sym_latex(base)}_{{{sub}}}"
    if name in _GREEK_REV:
        return _GREEK_REV[name]
    if len(name) > 1:
        return f"\\mathrm{{{name}}}"
    return name


def to_latex(node):
    op = node["op"]
    if op == "num":
        v = node["value"]
        return str(int(v)) if v == int(v) and abs(v) < 1e15 else repr(v)
    if op == "sym":
        return _sym_latex(node["name"])
    if op == "neg":
        return "-" + to_latex(node["args"][0])
    if op in ("add", "sub"):
        sign = " + " if op == "add" else " - "
        return sign.join(to_latex(a) for a in node["args"])
    if op == "mul":
        return " \\cdot ".join(
            f"\\left({to_latex(a)}\\right)" if a["op"] in ("add", "sub")
            else to_latex(a) for a in node["args"])
    if op == "div":
        return f"\\frac{{{to_latex(node['args'][0])}}}{{{to_latex(node['args'][1])}}}"
    if op == "pow":
        base, exp = node["args"]
        b = f"\\left({to_latex(base)}\\right)" if base["op"] in ("add", "sub", "mul", "div") else to_latex(base)
        return f"{{{b}}}^{{{to_latex(exp)}}}"
    if op == "func":
        if node["name"] == "sqrt":
            return f"\\sqrt{{{to_latex(node['args'][0])}}}"
        return f"\\{node['name']}\\left({to_latex(node['args'][0])}\\right)"
    if op in ("sum", "prod"):
        cmd = "\\sum" if op == "sum" else "\\prod"
        lo = to_latex(node["lo"]) if node.get("lo") else ""
        hi = to_latex(node["hi"]) if node.get("hi") else ""
        return f"{cmd}_{{{node['var']}={lo}}}^{{{hi}}} {to_latex(node['body'])}"
    if op in ("eq", "approx", "ineq", "propto"):
        rel = {"eq": "=", "approx": "\\approx", "propto": "\\propto"}.get(op, node.get("rel", "="))
        return f"{to_latex(node['args'][0])} {rel} {to_latex(node['args'][1])}"
    return "?"


# --------------------------------------------------------------------------
# Numeric evaluation
# --------------------------------------------------------------------------

_FUNC_IMPL = {
    "exp": math.exp, "ln": math.log, "log": math.log10, "sin": math.sin,
    "cos": math.cos, "tan": math.tan, "arcsin": math.asin,
    "arccos": math.acos, "arctan": math.atan, "sinh": math.sinh,
    "cosh": math.cosh, "tanh": math.tanh, "abs": abs, "sqrt": math.sqrt,
}


def evaluate(node, env, path="/"):
    op = node["op"]
    try:
        if op == "num":
            return float(node["value"])
        if op == "sym":
            if node["name"] not in env:
                raise EvalError(f"no value for symbol {node['name']!r} at {path}")
            return float(env[node["name"]])
        if op == "neg":
            return -evaluate(node["args"][0], env, path + "/neg")
        if op == "add":
            return sum(evaluate(a, env, f"{path}/add[{i}]") for i, a in enumerate(node["args"]))
        if op == "sub":
            return evaluate(node["args"][0], env, path + "/sub[0]") - \
                   evaluate(node["args"][1], env, path + "/sub[1]")
        if op == "mul":
            out = 1.0
            for i, a in enumerate(node["args"]):
                out *= evaluate(a, env, f"{path}/mul[{i}]")
            return out
        if op == "div":
            den = evaluate(node["args"][1], env, path + "/div[1]")
            if den == 0:
                raise EvalError(f"division by zero at {path}/div")
            return evaluate(node["args"][0], env, path + "/div[0]") / den
        if op == "pow":
            base = evaluate(node["args"][0], env, path + "/pow[0]")
            exp = evaluate(node["args"][1], env, path + "/pow[1]")
            val = base ** exp
            if isinstance(val, complex):
                raise EvalError(f"complex result at {path}/pow")
            return val
        if op == "func":
            arg = evaluate(node["args"][0], env, path + "/func")
            fn = _FUNC_IMPL.get(node["name"])
            if fn is None:
                raise EvalError(f"unsupported function {node['name']} at {path}")
            return fn(arg)
        if op in ("sum", "prod"):
            lo = int(round(evaluate(node["lo"], env, path + "/lo")))
            hi = int(round(evaluate(node["hi"], env, path + "/hi")))
            if hi - lo > 100000:
                raise EvalError(f"sum range too large at {path}")
            acc = 0.0 if op == "sum" else 1.0
            for i in range(lo, hi + 1):
                e2 = dict(env)
                e2[node["var"]] = i
                v = evaluate(node["body"], e2, path + "/body")
                acc = acc + v if op == "sum" else acc * v
            return acc
        raise EvalError(f"cannot evaluate op {op} at {path}")
    except (ValueError, OverflowError, ZeroDivisionError) as exc:
        raise EvalError(f"{exc} at {path}")


# --------------------------------------------------------------------------
# Canonical rational-function form (identity checking)
# A polynomial is {monomial: Fraction coeff}; a monomial is a tuple of
# (atom_key, Fraction exponent) sorted by atom_key. A rational function
# is (num_poly, den_poly) with den a single monomial or a general poly.
# Atoms: symbols, function calls keyed by canonical argument, sums, and
# powers that cannot be expanded.
# --------------------------------------------------------------------------

_MAX_TERMS = 400


def _mono_mul(m1, m2):
    d = dict(m1)
    for k, e in m2:
        d[k] = d.get(k, Fraction(0)) + e
        if d[k] == 0:
            del d[k]
    return tuple(sorted(d.items()))


def _poly_add(p1, p2, sign=1):
    out = dict(p1)
    for m, c in p2.items():
        out[m] = out.get(m, Fraction(0)) + sign * c
        if out[m] == 0:
            del out[m]
    if len(out) > _MAX_TERMS:
        raise EvalError("canonical form too large")
    return out


def _poly_mul(p1, p2):
    out = {}
    for m1, c1 in p1.items():
        for m2, c2 in p2.items():
            m = _mono_mul(m1, m2)
            out[m] = out.get(m, Fraction(0)) + c1 * c2
            if out[m] == 0:
                del out[m]
    if len(out) > _MAX_TERMS:
        raise EvalError("canonical form too large")
    return out


def _atom_key(node):
    return to_latex(node)


def _rat(node):
    """Return (num_poly, den_poly). Raises EvalError if unsupported."""
    op = node["op"]
    one = {(): Fraction(1)}
    if op == "num":
        return {(): Fraction(node["value"]).limit_denominator(10 ** 9)}, one
    if op == "sym":
        return {((node["name"], Fraction(1)),): Fraction(1)}, one
    if op == "neg":
        n, d = _rat(node["args"][0])
        return {m: -c for m, c in n.items()}, d
    if op in ("add", "sub"):
        n1, d1 = _rat(node["args"][0])
        n2, d2 = _rat(node["args"][1])
        sign = 1 if op == "add" else -1
        num = _poly_add(_poly_mul(n1, d2), _poly_mul(n2, d1), sign)
        return num, _poly_mul(d1, d2)
    if op == "mul":
        n, d = one, one
        for a in node["args"]:
            n2, d2 = _rat(a)
            n, d = _poly_mul(n, n2), _poly_mul(d, d2)
        return n, d
    if op == "div":
        n1, d1 = _rat(node["args"][0])
        n2, d2 = _rat(node["args"][1])
        return _poly_mul(n1, d2), _poly_mul(d1, n2)
    if op == "pow":
        base, exp = node["args"]
        n, d = _rat(base)
        en, ed = _rat(exp)
        if set(en.keys()) == {()} and set(ed.keys()) == {()}:
            e = en[()] / ed[()]
            if e.denominator == 1 and -6 <= e <= 6:
                e = int(e)
                if e >= 0:
                    rn, rd = one, one
                    for _ in range(e):
                        rn, rd = _poly_mul(rn, n), _poly_mul(rd, d)
                    return rn, rd
                rn, rd = one, one
                for _ in range(-e):
                    rn, rd = _poly_mul(rn, d), _poly_mul(rd, n)
                return rn, rd
            if len(n) == 1 and len(d) == 1:
                (mn, cn), = n.items()
                (md, cd), = d.items()
                mono = tuple(sorted(
                    [(k, ex * e) for k, ex in mn] +
                    [(k, -ex * e) for k, ex in md]))
                mono = tuple((k, ex) for k, ex in mono if ex != 0)
                # coefficient may be irrational; keep only exact roots
                coeff = cn / cd
                if e == Fraction(1, 2) and coeff >= 0:
                    r = math.isqrt(coeff.numerator), math.isqrt(coeff.denominator)
                    if r[0] ** 2 == coeff.numerator and r[1] ** 2 == coeff.denominator:
                        return {mono: Fraction(r[0], r[1])}, one
                if coeff == 1:
                    return {mono: Fraction(1)}, one
        return {((_atom_key(node), Fraction(1)),): Fraction(1)}, one
    if op == "func" and node["name"] == "sqrt":
        return _rat({"op": "pow", "args": [node["args"][0],
                    {"op": "num", "value": 0.5}]})
    # functions, sums, products: opaque atoms keyed by canonical argument
    if op == "func":
        an, ad = _rat(node["args"][0])
        key = f"{node['name']}({_poly_str(an)}/{_poly_str(ad)})"
        return {((key, Fraction(1)),): Fraction(1)}, one
    return {((_atom_key(node), Fraction(1)),): Fraction(1)}, one


def _poly_str(poly):
    if not poly:
        return "0"
    parts = []
    for mono in sorted(poly, key=lambda m: (len(m), m)):
        c = poly[mono]
        factors = [k if e == 1 else f"{k}^{e}" for k, e in mono]
        body = "*".join(factors)
        if body:
            parts.append(body if c == 1 else f"{c}*{body}")
        else:
            parts.append(str(c))
    return " + ".join(parts)


def canonical_str(node):
    n, d = _rat(node)
    if set(d.keys()) == {()} and d[()] == 1:
        return _poly_str(n)
    return f"({_poly_str(n)})/({_poly_str(d)})"


def identity_check(lhs, rhs):
    """True/False if lhs and rhs are algebraically identical as rational
    functions; raises EvalError when the canonical form is unsupported."""
    n1, d1 = _rat(lhs)
    n2, d2 = _rat(rhs)
    diff = _poly_add(_poly_mul(n1, d2), _poly_mul(n2, d1), -1)
    return len(diff) == 0
