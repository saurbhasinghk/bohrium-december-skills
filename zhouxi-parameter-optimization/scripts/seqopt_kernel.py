#!/usr/bin/env python3
"""Kernel-ridge surrogate with predictive uncertainty (stdlib only).

The surrogate is a Gaussian-kernel ridge regression over normalized
parameter space (categorical parameters enter as scaled one-hot blocks).
Length-scale and ridge strength are selected by closed-form leave-one-out
error. Predictive variance uses the kernel-ridge posterior approximation
sigma^2(x) = max(0, 1 - k(x)^T (K + lambda I)^-1 k(x)) * LOO_MSE, so
uncertainty grows away from observed runs and shrinks near replicates —
that uncertainty is what the acquisition step trades against predicted
gain. Predictions are never quoted where the model has no support.
"""

import math
import random


def snap(value, p):
    if p["kind"] == "categorical":
        return value
    lo, hi, step = p["min"], p["max"], p.get("step")
    v = min(max(value, lo), hi)
    if step:
        v = lo + round((v - lo) / step) * step
        v = min(max(v, lo), hi)
    return round(v, 10)


def encode(settings, params):
    vec = []
    for p in params:
        name = p["name"]
        v = settings.get(name)
        if p["kind"] == "categorical":
            levels = [lv for lv in (p["levels"] or [])]
            for lv in levels:
                vec.append(0.7 if str(v) == str(lv) else 0.0)
        else:
            lo, hi = p["min"], p["max"]
            span = (hi - lo) if hi and lo is not None and hi > lo else 1.0
            x = float(v) if v is not None else (lo + hi) / 2.0
            vec.append((x - lo) / span)
    return vec


def decode(vec, params, template=None):
    out = {}
    i = 0
    for p in params:
        name = p["name"]
        if p["kind"] == "categorical":
            levels = p["levels"] or []
            block = vec[i:i + len(levels)]
            i += len(levels)
            if levels:
                best = max(range(len(levels)), key=lambda k: block[k])
                out[name] = levels[best]
        else:
            lo, hi = p["min"], p["max"]
            out[name] = snap(lo + vec[i] * (hi - lo), p)
            i += 1
    return out


def _rbf(a, b, ell):
    s = 0.0
    for x, y in zip(a, b):
        d = x - y
        s += d * d
    return math.exp(-s / (2.0 * ell * ell))


def _invert(A):
    n = len(A)
    M = [row[:] + [1.0 if i == j else 0.0 for j in range(n)] for i, row in enumerate(A)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(M[r][col]))
        if abs(M[piv][col]) < 1e-12:
            return None
        M[col], M[piv] = M[piv], M[col]
        d = M[col][col]
        M[col] = [x / d for x in M[col]]
        for r in range(n):
            if r != col and M[r][col] != 0.0:
                f = M[r][col]
                M[r] = [x - f * y for x, y in zip(M[r], M[col])]
    return [row[n:] for row in M]


class KernelRidge:
    def __init__(self, params):
        self.params = params
        self.X = []
        self.y = []
        self.y_mean = 0.0
        self.ell = 0.8
        self.lam = 0.01
        self.alpha = []
        self.Ainv = None
        self.loo_rmse = None
        self.loo_mse = None
        self.y_sd = None
        self.quality = "unfit"
        self.noise_var = 0.0

    def fit(self, runs):
        """runs: list of dicts with numeric 'response' and 'settings'."""
        self.X = [encode(r["settings"], self.params) for r in runs]
        self.y = [float(r["response"]) for r in runs]
        n = len(self.y)
        if n < 4:
            self.quality = "unfit"
            return self
        self.y_mean = sum(self.y) / n
        var = sum((v - self.y_mean) ** 2 for v in self.y) / max(1, n - 1)
        self.y_sd = math.sqrt(var) if var > 0 else 0.0
        yc = [v - self.y_mean for v in self.y]
        best = None
        for ell in (0.35, 0.5, 0.7, 1.0, 1.4, 2.0):
            K = [[_rbf(self.X[i], self.X[j], ell) for j in range(n)] for i in range(n)]
            for lam in (1e-3, 3e-3, 1e-2, 3e-2, 0.1):
                A = [[K[i][j] + (lam if i == j else 0.0) for j in range(n)] for i in range(n)]
                Ainv = _invert(A)
                if Ainv is None:
                    continue
                alpha = [sum(Ainv[i][j] * yc[j] for j in range(n)) for i in range(n)]
                # closed-form LOO residuals: e_i = alpha_i / Ainv_ii
                loo = []
                ok = True
                for i in range(n):
                    if abs(Ainv[i][i]) < 1e-12:
                        ok = False
                        break
                    loo.append(alpha[i] / Ainv[i][i])
                if not ok:
                    continue
                mse = sum(e * e for e in loo) / n
                if best is None or mse < best[0]:
                    best = (mse, ell, lam, alpha, Ainv)
        if best is None:
            self.quality = "unfit"
            return self
        self.loo_mse, self.ell, self.lam, self.alpha, self.Ainv = best
        self.loo_rmse = math.sqrt(self.loo_mse)
        ratio = (self.loo_rmse / self.y_sd) if self.y_sd else 1.0
        self.quality = "usable" if ratio <= 0.6 else "weak"
        return self

    def predict(self, settings, latent=False):
        """Return (mean, sd, min_dist) or (None, None, min_dist) if unfit."""
        x = encode(settings, self.params)
        if not self.X:
            return None, None, None
        dists = [math.sqrt(sum((a - b) ** 2 for a, b in zip(x, xi))) for xi in self.X]
        min_dist = min(dists)
        if self.quality == "unfit" or self.Ainv is None:
            return None, None, min_dist
        k = [_rbf(x, xi, self.ell) for xi in self.X]
        mean = self.y_mean + sum(ki * ai for ki, ai in zip(k, self.alpha))
        Ak = [sum(self.Ainv[i][j] * k[j] for j in range(len(k))) for i in range(len(k))]
        leverage = sum(ki * ai for ki, ai in zip(k, Ak))
        var = max(0.0, 1.0 - leverage) * self.loo_mse
        if not latent:
            var += getattr(self, "noise_var", 0.0)
        return mean, math.sqrt(var), min_dist

    def report(self):
        return {
            "model": "gaussian_kernel_ridge",
            "n_training_runs": len(self.y),
            "length_scale": self.ell,
            "ridge_lambda": self.lam,
            "loo_rmse": round(self.loo_rmse, 6) if self.loo_rmse is not None else None,
            "response_sd": round(self.y_sd, 6) if self.y_sd is not None else None,
            "loo_over_sd": round(self.loo_rmse / self.y_sd, 6) if (self.loo_rmse and self.y_sd) else None,
            "quality": self.quality,
            "uncertainty_method": "kernel-ridge posterior approximation: "
                                  "sigma^2 = max(0, 1 - k^T(K+lambdaI)^-1 k) * LOO_MSE",
        }


def replicate_noise(runs, params):
    """Pooled within-replicate SD from exact-duplicate settings groups."""
    groups = {}
    for r in runs:
        key = tuple(str(r["settings"].get(p["name"])) for p in params)
        groups.setdefault(key, []).append(float(r["response"]))
    ss, df, used = 0.0, 0, []
    for key, ys in groups.items():
        if len(ys) >= 2:
            m = sum(ys) / len(ys)
            ss += sum((y - m) ** 2 for y in ys)
            df += len(ys) - 1
            used.append({"settings_key": list(key), "n": len(ys),
                         "values": ys, "mean": round(m, 6)})
    if df == 0:
        return None, used
    return math.sqrt(ss / df), used


def lhs_points(params, n, rng):
    """Latin-hypercube sample over the declared domain (pre-feasibility)."""
    dims = []
    for p in params:
        if p["kind"] == "categorical":
            levels = [lv for lv in (p["levels"] or []) if lv not in (p["excluded_levels"] or [])]
            dims.append(("cat", levels))
        else:
            dims.append(("num", p))
    cols = []
    for kind, spec in dims:
        if kind == "num":
            perm = list(range(n))
            rng.shuffle(perm)
            cols.append([snap(spec["min"] + (perm[i] + rng.random()) / n * (spec["max"] - spec["min"]), spec)
                         for i in range(n)])
        else:
            if not spec:
                cols.append([None] * n)
            else:
                cols.append([spec[rng.randrange(len(spec))] for _ in range(n)])
    out = []
    for i in range(n):
        out.append({p["name"]: cols[j][i] for j, p in enumerate(params)})
    return out


def sensitivity(model, params, context):
    """Surrogate sweep importance per parameter at the context point."""
    out = []
    for p in params:
        name = p["name"]
        if model.quality == "unfit":
            out.append({"parameter": name, "importance": None, "basis": "no_surrogate"})
            continue
        preds = []
        if p["kind"] == "categorical":
            for lv in (p["levels"] or []):
                if lv in (p["excluded_levels"] or []):
                    continue
                s = dict(context)
                s[name] = lv
                mu, _, _ = model.predict(s)
                if mu is not None:
                    preds.append(mu)
        else:
            for i in range(21):
                s = dict(context)
                s[name] = snap(p["min"] + i / 20.0 * (p["max"] - p["min"]), p)
                mu, _, _ = model.predict(s)
                if mu is not None:
                    preds.append(mu)
        imp = (max(preds) - min(preds)) if len(preds) >= 2 else None
        out.append({"parameter": name, "importance": round(imp, 6) if imp is not None else None,
                    "basis": "surrogate_sweep_at_best_observed"})
    total = sum(x["importance"] for x in out if x["importance"])
    for x in out:
        x["importance_share"] = round(x["importance"] / total, 6) if (x["importance"] and total) else 0.0
    out.sort(key=lambda x: -(x["importance"] or 0))
    return out


def interaction_screen(model, params, context, noise_sd):
    """2D-sweep interaction strength for the top numeric pairs."""
    if model.quality == "unfit":
        return []
    nums = [p for p in params if p["kind"] == "numeric"]
    results = []
    for i in range(len(nums)):
        for j in range(i + 1, len(nums)):
            a, b = nums[i], nums[j]
            grid = []
            for ia in range(5):
                row = []
                for ib in range(5):
                    s = dict(context)
                    s[a["name"]] = snap(a["min"] + ia / 4.0 * (a["max"] - a["min"]), a)
                    s[b["name"]] = snap(b["min"] + ib / 4.0 * (b["max"] - b["min"]), b)
                    mu, _, _ = model.predict(s)
                    row.append(mu if mu is not None else 0.0)
                grid.append(row)
            grand = sum(sum(r) for r in grid) / 25.0
            rowm = [sum(r) / 5.0 for r in grid]
            colm = [sum(grid[r][c] for r in range(5)) / 5.0 for c in range(5)]
            resid = [grid[r][c] - rowm[r] - colm[c] + grand for r in range(5) for c in range(5)]
            strength = math.sqrt(sum(x * x for x in resid) / 25.0)
            results.append({"pair": [a["name"], b["name"]],
                            "interaction_strength": round(strength, 6),
                            "notable": bool(noise_sd and strength > 0.5 * noise_sd),
                            "basis": "surrogate_2d_sweep_residual"})
    results.sort(key=lambda x: -x["interaction_strength"])
    return results[:3]
