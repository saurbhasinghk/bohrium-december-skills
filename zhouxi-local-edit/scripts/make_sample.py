#!/usr/bin/env python3
"""Generate the self-test sample: a 2x2 fluorescence-microscopy composite.

Panels: A scatter control | B blue colony cluster | C green cells +
scale bar label | D orange triangle markers. Rounds:
  r1 recolor panel B colonies blue -> orange          (base v0)
  r2 relabel panel C scale text "50 um" -> "20 um"    (base v1, inherits r1)
  r3 shape panel D marker triangle -> circle          (base v1, BRANCH:
     must keep r1 recolor, must NOT contain r2 label change)
Usage: make_sample.py <input_dir>
"""
import json
import os
import random
import sys

from PIL import Image, ImageDraw, ImageFont

W, H = 800, 600
PW, PH = W // 2, H // 2


def font(size):
    try:
        return ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", size)
    except Exception:
        return ImageFont.load_default()


def main():
    out = sys.argv[1]
    os.makedirs(out, exist_ok=True)
    random.seed(41)
    img = Image.new("RGB", (W, H), (18, 18, 24))
    d = ImageDraw.Draw(img)
    # panel frames + letters
    for i, letter in enumerate("ABCD"):
        x0, y0 = (i % 2) * PW, (i // 2) * PH
        d.rectangle([x0 + 4, y0 + 4, x0 + PW - 5, y0 + PH - 5], outline=(90, 90, 100), width=2)
        d.text((x0 + 14, y0 + 10), letter, fill=(230, 230, 230), font=font(26))
    # A: grey scatter control dots
    for _ in range(60):
        x = random.randint(30, PW - 30); y = random.randint(50, PH - 30)
        r = random.randint(2, 4)
        d.ellipse([x - r, y - r, x + r, y + r], fill=(170, 170, 175))
    # B: blue colony cluster (recolor target)
    for _ in range(26):
        x = random.randint(PW + 60, W - 60); y = random.randint(70, PH - 60)
        r = random.randint(9, 18)
        shade = random.choice([(36, 86, 200), (30, 70, 175), (48, 100, 220)])
        d.ellipse([x - r, y - r, x + r, y + r], fill=shade)
    d.text((PW + 16, PH - 34), "WT colonies", fill=(230, 230, 230), font=font(18))
    # C: green cells + scale bar + label (relabel target)
    for _ in range(20):
        x = random.randint(40, PW - 40); y = random.randint(PH + 60, H - 80)
        r = random.randint(6, 12)
        d.ellipse([x - r, y - r, x + r, y + r], fill=(60, 200, 110))
    d.rectangle([30, H - 44, 130, H - 36], fill=(240, 240, 240))
    d.text((140, H - 52), "50 um", fill=(240, 240, 240), font=font(22))
    # D: orange triangle markers (shape target, marker at fixed spot)
    for _ in range(8):
        x = random.randint(PW + 40, W - 40); y = random.randint(PH + 50, H - 40)
        r = 9
        d.polygon([(x, y - r), (x - r, y + r), (x + r, y + r)], fill=(224, 122, 63))
    mx, my = PW + 200, PH + 150
    d.polygon([(mx, my - 26), (mx - 26, my + 20), (mx + 26, my + 20)], fill=(224, 122, 63))
    img.save(os.path.join(out, "figure.png"))

    case = {
        "case_id": "sample-local-edit-41",
        "base_image": "figure.png",
        "output_contract": {
            "edited_image": "final edited figure file name",
            "comparison_image": "before/after comparison file name",
            "edit_record": "edit record file name",
            "version_chain": "version chain file name",
            "rounds": "per-round records with conclusions",
            "verification": "pixel verification report",
            "status": "complete or partial"
        },
        "rounds": [
            {"round_id": "r1", "base_version": "v0", "kind": "recolor",
             "bbox": [PW + 30, 50, W - 30, PH - 50],
             "from_color": "#2456c8", "to_color": "#e07a3f",
             "target": "panel B colony cluster",
             "description": "Recolor blue WT colonies to orange; all other panels protected."},
            {"round_id": "r2", "base_version": "v1", "kind": "label",
             "bbox": [138, H - 56, 232, H - 26], "label_text": "20 um",
             "text_color": "#f0f0f0",
             "target": "panel C scale-bar label",
             "description": "Scale label 50 um -> 20 um; inherits r1 recolor."},
            {"round_id": "r3", "base_version": "v1", "kind": "shape",
             "bbox": [PW + 168, PH + 118, PW + 232, PH + 182],
             "shape": "circle", "to_color": "#e07a3f",
             "target": "panel D highlighted marker",
             "description": "Branch from v1: triangle marker -> circle; keeps r1, excludes r2."}
        ],
        "protected": "everything outside each round's bbox/mask"
    }
    with open(os.path.join(out, "case.json"), "w", encoding="utf-8") as fh:
        json.dump(case, fh, ensure_ascii=False, indent=2)
    with open(os.path.join(out, "task.md"), "w", encoding="utf-8") as fh:
        fh.write("# Local edit task\n\nThree rounds on figure.png (2x2 fluorescence composite):\n"
                 "r1 recolor panel B colonies blue->orange (base v0);\n"
                 "r2 scale label 50 um->20 um (base v1);\n"
                 "r3 branch from v1: panel D marker triangle->circle.\n"
                 "Protect everything else; prove it at pixel level.\n")
    print(f"sample written to {out}: figure.png {W}x{H}, 3 rounds")


if __name__ == "__main__":
    main()
