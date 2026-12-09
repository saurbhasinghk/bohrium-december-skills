#!/usr/bin/env python3
"""MaskForge — build the binary edit-authority mask for one round.

The mask IS the contract: pixels inside it may change, pixels outside
it are guaranteed untouched by compositing. Two mask flavours:
- rect mask   : the whole bbox (label / shape / asset rounds)
- cluster mask: pixels inside the bbox whose colour is near the
  round's source colour (recolor / texture rounds), dilated by 1 px
  so anti-aliased rims are included; never extends past the bbox.
"""
import numpy as np


def hex_to_rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def rect_mask(shape, bbox):
    h, w = shape[:2]
    x0, y0, x1, y1 = [int(v) for v in bbox]
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(w, x1), min(h, y1)
    m = np.zeros((h, w), dtype=bool)
    m[y0:y1, x0:x1] = True
    return m


def dilate(mask, iters=1):
    m = mask.copy()
    for _ in range(iters):
        p = np.pad(m, 1)
        m = (p[1:-1, 1:-1] | p[:-2, 1:-1] | p[2:, 1:-1]
             | p[1:-1, :-2] | p[1:-1, 2:])
    return m


def cluster_mask(arr, bbox, from_color=None, tol=70):
    """Pixels inside bbox near from_color; falls back to non-background."""
    box = rect_mask(arr.shape, bbox)
    rgb = arr[:, :, :3].astype(np.int32)
    if from_color:
        target = np.array(hex_to_rgb(from_color), dtype=np.int32)
        dist = np.sqrt(((rgb - target) ** 2).sum(axis=2))
        m = box & (dist <= tol)
    else:
        # background = median colour of the bbox border ring
        x0, y0, x1, y1 = [int(v) for v in bbox]
        ring = np.concatenate([
            rgb[y0, x0:x1], rgb[y1 - 1, x0:x1],
            rgb[y0:y1, x0], rgb[y0:y1, x1 - 1]])
        bg = np.median(ring, axis=0)
        dist = np.sqrt(((rgb - bg) ** 2).sum(axis=2))
        m = box & (dist > 30)
    m = dilate(m, 1) & box
    return m


def build_mask(arr, kind, bbox, from_color=None, tol=70):
    if kind in ("recolor", "texture"):
        return cluster_mask(arr, bbox, from_color, tol)
    return rect_mask(arr.shape, bbox)
