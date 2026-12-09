"""Renderer: locked rcParams, one canvas size, PNG + SVG per figure.

Style locks are enforced here, not trusted from the fill: declared
per-object font sizes and scales are measured against the DNA and
normalized (with a recorded correction) before anything is drawn.
"""
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from .glyphs import draw_glyph, glyph_area


def render_figure(fig, dna, out_dir):
    """Render one figure. Returns (png_path, svg_path, render_record)."""
    w_px, h_px, dpi = dna.canvas["w"], dna.canvas["h"], dna.canvas["dpi"]
    plt.rcParams.update({
        "font.family": "DejaVu Sans",
        "font.size": dna.fonts["label"],
        "svg.fonttype": "none",
        "axes.unicode_minus": False,
    })
    fig_mpl, ax = plt.subplots(figsize=(w_px / dpi, h_px / dpi), dpi=dpi)
    fig_mpl.patch.set_facecolor(dna.palette.get("background", "#ffffff"))
    ax.set_facecolor(dna.palette.get("background", "#ffffff"))
    objects = fig.get("objects") or []
    n = max(len(objects), 1)
    ax.set_xlim(0, n * 1.7 + 0.6)
    ax.set_ylim(0, 3.2)
    ax.axis("off")

    ax.text((n * 1.7 + 0.6) / 2, 2.95, fig.get("title", fig.get("id", "")),
            ha="center", va="center", fontsize=dna.fonts["title"],
            fontweight="bold", color=dna.palette.get("text", "#222222"))

    records = []
    centers = {}
    for i, obj in enumerate(objects):
        cx = 1.15 + i * 1.7
        cy = 1.75
        centers[obj.get("name", "obj%d" % i)] = (cx, cy)
        col = dna.color_for(obj)
        declared_scale = float(obj.get("scale", dna.glyph_scale))
        scale_corr = abs(declared_scale - dna.glyph_scale) > 1e-9
        declared_font = obj.get("font_pt")
        font_corr = declared_font is not None and float(declared_font) != float(dna.fonts["label"])
        bbox = draw_glyph(ax, obj.get("kind", "box"), cx, cy, dna.glyph_scale,
                          col["hex"], dna.palette.get("text", "#222222"),
                          dna.stroke_width)
        label = obj.get("label", obj.get("name", ""))
        ax.text(cx, 1.05, label, ha="center", va="center",
                fontsize=dna.fonts["label"],
                color=dna.palette.get("text", "#222222"))
        if obj.get("annotation"):
            ax.text(cx, 0.72, obj["annotation"], ha="center", va="center",
                    fontsize=dna.fonts["annotation"],
                    color=dna.palette.get("muted", "#8a8a8a"))
        verdict = "PASS"
        reasons = []
        if col["corrected"]:
            verdict = "CORRECTED"
            reasons.append("color %s snapped to %s (role %s, dE=%.2f)"
                           % (col["declared"], col["hex"], col["role"], col["delta_e"]))
        if scale_corr:
            verdict = "CORRECTED"
            reasons.append("glyph scale %s normalized to %s" % (declared_scale, dna.glyph_scale))
        if font_corr:
            verdict = "CORRECTED"
            reasons.append("label font %spt normalized to %spt" % (declared_font, dna.fonts["label"]))
        records.append({
            "object": obj.get("name"), "kind": obj.get("kind", "box"),
            "label": label, "color_hex": col["hex"], "color_role": col["role"],
            "declared_color": col["declared"], "delta_e": col["delta_e"],
            "glyph_area": glyph_area(bbox),
            "conclusion": verdict,
            "reason": "; ".join(reasons) if reasons else "matches fingerprint",
        })

    for a, b in fig.get("arrows") or []:
        if a in centers and b in centers:
            (x1, y1), (x2, y2) = centers[a], centers[b]
            ax.annotate("", xy=(x2 - 0.55, y2), xytext=(x1 + 0.55, y1),
                        arrowprops=dict(arrowstyle="->",
                                        color=dna.palette.get("muted", "#8a8a8a"),
                                        lw=dna.stroke_width))

    fid = fig.get("id", "figure")
    png_path = os.path.join(out_dir, fid + ".png")
    svg_path = os.path.join(out_dir, fid + ".svg")
    fig_mpl.savefig(png_path, dpi=dpi, facecolor=fig_mpl.get_facecolor())
    fig_mpl.savefig(svg_path, facecolor=fig_mpl.get_facecolor())
    plt.close(fig_mpl)
    return png_path, svg_path, {"figure": fid, "objects": records,
                                "node_count": len(objects)}
