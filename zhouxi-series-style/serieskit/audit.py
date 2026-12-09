"""Pixel audit: re-measure rendered PNGs and compare to the DNA.

Checks per figure: exact pixel size, non-background pixel share
(blank-figure guard), background dominance, and the Delta-E distance
from each measured dominant color to the nearest fingerprint color.
Pairwise: the same object kind must keep the same glyph area and
the same snapped color in every figure it appears in.
"""
import os

from .dna import measure_dominant_colors, delta_e, hex_to_rgb


def audit_png(png_path, dna):
    from PIL import Image
    img = Image.open(png_path).convert("RGB")
    w, h = img.size
    bg = hex_to_rgb(dna.palette.get("background", "#ffffff"))
    small = img.resize((200, 200))
    px = list(small.getdata())
    non_bg = sum(1 for p in px
                 if abs(p[0] - bg[0]) + abs(p[1] - bg[1]) + abs(p[2] - bg[2]) > 30)
    non_bg_ratio = round(non_bg / len(px), 4)
    dominant = measure_dominant_colors(png_path, top_n=6)
    de_list = []
    for hexv, share in dominant:
        if share < 0.003:
            continue
        nearest = min(delta_e(hexv, v) for v in dna.palette.values())
        de_list.append({"color": hexv, "share": share,
                        "nearest_delta_e": round(nearest, 2)})
    max_de = max((d["nearest_delta_e"] for d in de_list), default=0.0)
    size_ok = (w == dna.canvas["w"] and h == dna.canvas["h"])
    blank_ok = 0.02 <= non_bg_ratio <= 0.75
    color_ok = max_de <= dna.delta_e_tol + 4.0  # antialiasing allowance
    return {
        "file": os.path.basename(png_path), "width": w, "height": h,
        "size_ok": size_ok, "non_bg_ratio": non_bg_ratio,
        "blank_ok": blank_ok, "dominant_colors": de_list,
        "max_delta_e": max_de, "color_ok": color_ok,
        "conclusion": "PASS" if (size_ok and blank_ok and color_ok) else "FAIL",
    }


def audit_series(render_records, png_paths, dna):
    figures = {}
    all_pass = True
    for rec, png in zip(render_records, png_paths):
        a = audit_png(png, dna)
        figures[rec["figure"]] = a
        all_pass = all_pass and a["conclusion"] == "PASS"
    # Cross-figure: same object name -> same color + same glyph area.
    seen = {}
    cross = []
    for rec in render_records:
        for o in rec["objects"]:
            key = o["object"]
            if key in seen:
                prev = seen[key]
                same = (prev["color_hex"] == o["color_hex"]
                        and prev["glyph_area"] == o["glyph_area"])
                cross.append({"object": key,
                              "figures": [prev["figure"], rec["figure"]],
                              "same_color": prev["color_hex"] == o["color_hex"],
                              "same_area": prev["glyph_area"] == o["glyph_area"],
                              "conclusion": "PASS" if same else "FAIL"})
                all_pass = all_pass and same
            else:
                seen[key] = dict(o, figure=rec["figure"])
    return {"figures": figures, "cross_figure": cross,
            "all_pass": all_pass,
            "conclusion": "PASS" if all_pass else "FAIL"}
