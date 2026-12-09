"""Glyph registry: one drawing function per object kind.

Each glyph is drawn with matplotlib patches at a locked unit size,
so the same object kind has identical geometry in every figure.
Unknown kinds fall back to a rounded-box glyph (still locked size).
Glyphs return their bounding box so the audit can verify that the
same kind occupies the same area across figures.
"""
import matplotlib.patches as mpatches
from matplotlib.patches import FancyBboxPatch, Circle, Ellipse, Polygon
import numpy as np

UNIT = 1.0  # glyph unit width in axes coords; height = 0.72 * UNIT


def _box(ax, cx, cy, s, color, edge, lw):
    w, h = UNIT * s, 0.72 * s
    ax.add_patch(FancyBboxPatch((cx - w / 2, cy - h / 2), w, h,
                                boxstyle="round,pad=0.02,rounding_size=0.08",
                                fc=color, ec=edge, lw=lw, zorder=3))
    return (cx - w / 2, cy - h / 2, w, h)


def _cell(ax, cx, cy, s, color, edge, lw):
    ax.add_patch(Ellipse((cx, cy), UNIT * s, 0.72 * s, fc=color, ec=edge, lw=lw, zorder=3))
    ax.add_patch(Circle((cx, cy), 0.16 * s, fc="white", ec=edge, lw=lw * 0.7, zorder=4))
    return (cx - UNIT * s / 2, cy - 0.36 * s, UNIT * s, 0.72 * s)


def _dna(ax, cx, cy, s, color, edge, lw):
    t = np.linspace(0, 2 * np.pi, 60)
    x = cx + 0.32 * s * np.sin(t)
    y = cy + np.linspace(-0.34, 0.34, 60) * s
    ax.plot(x, y, color=color, lw=lw * 1.4, zorder=3)
    ax.plot(cx - 0.32 * s * np.sin(t), y, color=edge, lw=lw * 1.4, zorder=3)
    for i in range(0, 60, 10):
        ax.plot([x[i], cx - 0.32 * s * np.sin(t[i])], [y[i], y[i]],
                color=edge, lw=lw * 0.6, zorder=2)
    return (cx - 0.32 * s, cy - 0.34 * s, 0.64 * s, 0.68 * s)


def _scissors(ax, cx, cy, s, color, edge, lw):
    pts = np.array([[cx - 0.4 * s, cy + 0.3 * s], [cx + 0.42 * s, cy - 0.05 * s],
                    [cx - 0.4 * s, cy - 0.3 * s], [cx + 0.42 * s, cy + 0.05 * s]])
    ax.add_patch(Polygon(pts[[0, 1, 2]], closed=True, fc=color, ec=edge, lw=lw, zorder=3))
    ax.add_patch(Circle((cx - 0.42 * s, cy + 0.28 * s), 0.09 * s, fc="white", ec=edge, lw=lw, zorder=4))
    ax.add_patch(Circle((cx - 0.42 * s, cy - 0.28 * s), 0.09 * s, fc="white", ec=edge, lw=lw, zorder=4))
    return (cx - 0.51 * s, cy - 0.37 * s, 0.93 * s, 0.74 * s)


def _flask(ax, cx, cy, s, color, edge, lw):
    pts = np.array([[cx - 0.12 * s, cy + 0.36 * s], [cx + 0.12 * s, cy + 0.36 * s],
                    [cx + 0.38 * s, cy - 0.3 * s], [cx - 0.38 * s, cy - 0.3 * s]])
    ax.add_patch(Polygon(pts, closed=True, fc=color, ec=edge, lw=lw, zorder=3))
    ax.plot([cx - 0.2 * s, cx + 0.2 * s], [cy - 0.12 * s, cy - 0.12 * s],
            color="white", lw=lw, zorder=4)
    return (cx - 0.38 * s, cy - 0.3 * s, 0.76 * s, 0.66 * s)


def _machine(ax, cx, cy, s, color, edge, lw):
    bb = _box(ax, cx, cy, s, color, edge, lw)
    ax.add_patch(mpatches.Rectangle((cx - 0.34 * s, cy + 0.05 * s), 0.68 * s, 0.2 * s,
                                    fc="white", ec=edge, lw=lw * 0.7, zorder=4))
    for i in range(4):
        ax.plot([cx - 0.27 * s + i * 0.18 * s] * 2, [cy - 0.22 * s, cy - 0.08 * s],
                color=edge, lw=lw * 0.8, zorder=4)
    return bb


def _chart(ax, cx, cy, s, color, edge, lw):
    bb = _box(ax, cx, cy, s, "white", edge, lw)
    xs = np.linspace(cx - 0.4 * s, cx + 0.4 * s, 5)
    ys = cy + np.array([-0.2, -0.05, 0.02, 0.12, 0.22]) * s
    ax.plot(xs, ys, color=color, lw=lw * 1.3, marker="o", ms=3, zorder=4)
    return bb


def _drop(ax, cx, cy, s, color, edge, lw):
    t = np.linspace(0, 2 * np.pi, 80)
    x = cx + 0.26 * s * np.sin(t) * (1 + 0.35 * np.cos(t))
    y = cy + 0.34 * s * np.cos(t)
    ax.fill(x, y, color=color, ec=edge, lw=lw, zorder=3)
    return (cx - 0.35 * s, cy - 0.34 * s, 0.7 * s, 0.68 * s)


GLYPHS = {"box": _box, "cell": _cell, "dna": _dna, "scissors": _scissors,
          "flask": _flask, "machine": _machine, "chart": _chart, "drop": _drop,
          "sequencer": _machine, "reactor": _flask, "vial": _flask,
          "sample": _drop, "protein": _cell, "guide": _dna, "cas9": _scissors}


def draw_glyph(ax, kind, cx, cy, scale, color, edge, lw):
    fn = GLYPHS.get((kind or "box").lower(), _box)
    return fn(ax, cx, cy, scale, color, edge, lw)


def glyph_area(bbox):
    return round(bbox[2] * bbox[3], 4)
