#!/usr/bin/env python3
"""PixelOps — the actual pixel surgery, one op per edit kind.

Every op edits a COPY of the base array; run.py then composites
    out = where(mask, edited, base)
so protection outside the mask holds by construction and is
re-verified on the saved files afterwards.
"""
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from maskforge import hex_to_rgb


def _font(size):
    for path in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                 "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(path, size)
        except Exception:
            continue
    return ImageFont.load_default()


def _border_bg(arr, bbox):
    x0, y0, x1, y1 = [int(v) for v in bbox]
    rgb = arr[:, :, :3]
    ring = np.concatenate([
        rgb[y0, x0:x1], rgb[y1 - 1, x0:x1],
        rgb[y0:y1, x0], rgb[y0:y1, x1 - 1]])
    return tuple(int(v) for v in np.median(ring, axis=0))


def op_recolor(arr, mask, to_color):
    """Swap hue toward to_color while keeping per-pixel luminance shading."""
    out = arr.copy()
    rgb = arr[:, :, :3].astype(np.float32)
    target = np.array(hex_to_rgb(to_color), dtype=np.float32)
    lum = rgb.mean(axis=2, keepdims=True)
    # target colour modulated by original luminance (keeps shading,
    # lands on the requested hue instead of a muddy mix)
    shaded = np.clip(target * (0.72 + 0.5 * (lum / 255.0)), 0, 255)
    out[:, :, :3] = np.where(mask[:, :, None], shaded, rgb).astype(np.uint8)
    return out


def op_texture(arr, mask, to_color, pattern="stripes"):
    out = arr.copy()
    rgb = arr[:, :, :3].astype(np.float32)
    target = np.array(hex_to_rgb(to_color), dtype=np.float32)
    h, w = mask.shape
    yy, xx = np.mgrid[0:h, 0:w]
    if pattern == "dots":
        pat = ((xx % 10) < 5) & ((yy % 10) < 5)
    else:
        pat = ((xx + yy) % 12) < 6
    tinted = np.clip(rgb * 0.45 + target * 0.55, 0, 255)
    plain = np.clip(rgb * 0.75 + target * 0.25, 0, 255)
    blended = np.where(pat[:, :, None], tinted, plain)
    out[:, :, :3] = np.where(mask[:, :, None], blended, rgb).astype(np.uint8)
    return out


def op_label(arr, bbox, label_text, text_color="#111111"):
    img = Image.fromarray(arr[:, :, :3].astype(np.uint8), "RGB")
    d = ImageDraw.Draw(img)
    x0, y0, x1, y1 = [int(v) for v in bbox]
    d.rectangle([x0, y0, x1 - 1, y1 - 1], fill=_border_bg(arr, bbox))
    size = max(10, int((y1 - y0) * 0.62))
    font = _font(size)
    tb = d.textbbox((0, 0), label_text, font=font)
    tw, th = tb[2] - tb[0], tb[3] - tb[1]
    d.text((x0 + (x1 - x0 - tw) / 2 - tb[0], y0 + (y1 - y0 - th) / 2 - tb[1]),
           label_text, fill=hex_to_rgb(text_color), font=font)
    out = arr.copy()
    out[:, :, :3] = np.asarray(img)
    return out


def op_shape(arr, bbox, shape="circle", to_color="#e07a3f"):
    img = Image.fromarray(arr[:, :, :3].astype(np.uint8), "RGB")
    d = ImageDraw.Draw(img)
    x0, y0, x1, y1 = [int(v) for v in bbox]
    d.rectangle([x0, y0, x1 - 1, y1 - 1], fill=_border_bg(arr, bbox))
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    r = min(x1 - x0, y1 - y0) * 0.38
    fill = hex_to_rgb(to_color)
    if shape == "triangle":
        d.polygon([(cx, cy - r), (cx - r, cy + r * 0.8), (cx + r, cy + r * 0.8)], fill=fill)
    elif shape == "square":
        d.rectangle([cx - r, cy - r, cx + r, cy + r], fill=fill)
    elif shape == "diamond":
        d.polygon([(cx, cy - r), (cx + r, cy), (cx, cy + r), (cx - r, cy)], fill=fill)
    else:
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=fill)
    out = arr.copy()
    out[:, :, :3] = np.asarray(img)
    return out


def op_asset(arr, bbox, asset_path):
    img = Image.fromarray(arr[:, :, :3].astype(np.uint8), "RGB")
    x0, y0, x1, y1 = [int(v) for v in bbox]
    asset = Image.open(asset_path).convert("RGB").resize((x1 - x0, y1 - y0))
    img.paste(asset, (x0, y0))
    out = arr.copy()
    out[:, :, :3] = np.asarray(img)
    return out


def apply_op(arr, mask, rnd, input_dir):
    kind = rnd.get("kind", "recolor")
    bbox = rnd["bbox"]
    if kind == "recolor":
        return op_recolor(arr, mask, rnd.get("to_color", "#e07a3f"))
    if kind == "texture":
        return op_texture(arr, mask, rnd.get("to_color", "#3f7fe0"),
                          rnd.get("pattern", "stripes"))
    if kind == "label":
        return op_label(arr, bbox, rnd.get("label_text", ""),
                        rnd.get("text_color", "#111111"))
    if kind == "shape":
        return op_shape(arr, bbox, rnd.get("shape", "circle"),
                        rnd.get("to_color", "#e07a3f"))
    if kind == "asset":
        import os
        return op_asset(arr, bbox, os.path.join(input_dir, rnd["asset"]))
    raise ValueError(f"unknown edit kind: {kind}")
