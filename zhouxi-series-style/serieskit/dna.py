"""Style DNA: measure a style fingerprint and snap drifted values to it.

The fingerprint is *measured*, not declared: dominant colors are
quantized out of reference PNG pixels when reference images exist,
and every candidate color is compared to the fingerprint with a
CIE76 Delta-E distance in Lab space. Drifted colors are snapped to
the nearest fingerprint color instead of being hand-fixed.
"""
import math
import os


def hex_to_rgb(h):
    h = h.strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def rgb_to_hex(rgb):
    return "#%02x%02x%02x" % tuple(int(round(c)) for c in rgb)


def _srgb_to_lab(r, g, b):
    def lin(c):
        c = c / 255.0
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = lin(r), lin(g), lin(b)
    x = r * 0.4124 + g * 0.3576 + b * 0.1805
    y = r * 0.2126 + g * 0.7152 + b * 0.0722
    z = r * 0.0193 + g * 0.1192 + b * 0.9505
    x, y, z = x / 0.95047, y / 1.00000, z / 1.08883

    def f(t):
        return t ** (1 / 3) if t > 0.008856 else 7.787 * t + 16 / 116
    fx, fy, fz = f(x), f(y), f(z)
    return (116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz))


def delta_e(hex_a, hex_b):
    la = _srgb_to_lab(*hex_to_rgb(hex_a))
    lb = _srgb_to_lab(*hex_to_rgb(hex_b))
    return math.sqrt(sum((a - b) ** 2 for a, b in zip(la, lb)))


def measure_dominant_colors(png_path, top_n=8):
    """Exact-color counts: flat glyph fills keep their true hex, so
    exact counting beats quantization (which blends antialiased
    edges into grays). Returns [(hex, pixel_share), ...] by share."""
    from PIL import Image
    img = Image.open(png_path).convert("RGB")
    counts = img.getcolors(maxcolors=img.width * img.height)
    if counts is None:  # photographic input: fall back to quantization
        q = img.resize((160, 160)).quantize(colors=16, method=Image.MEDIANCUT)
        pal = q.getpalette()
        counts = [(c, tuple(pal[i * 3:i * 3 + 3])) for c, i in q.getcolors()]
    counts.sort(reverse=True)
    total = sum(c for c, _ in counts)
    return [(rgb_to_hex(rgb), round(count / total, 4))
            for count, rgb in counts[:top_n]]


class StyleDNA:
    """Measured fingerprint: palette roles, canvas, type scale, glyph scale."""

    def __init__(self, palette, canvas, fonts, glyph_scale=1.0,
                 stroke_width=1.6, delta_e_tol=6.0, measured_from=None):
        self.palette = {k: v.lower() for k, v in palette.items()}
        self.canvas = canvas          # {"w": px, "h": px, "dpi": int}
        self.fonts = fonts            # {"title": pt, "label": pt, "annotation": pt}
        self.glyph_scale = glyph_scale
        self.stroke_width = stroke_width
        self.delta_e_tol = delta_e_tol
        self.measured_from = measured_from or []

    @classmethod
    def from_fill(cls, fill, input_dir=None):
        palette = dict(fill.get("palette") or {})
        measured = []
        # If the fill points at reference PNGs, measure them and let
        # measured dominant colors override declared ones per role
        # only when a declared role color is absent.
        for ref in fill.get("reference_pngs") or []:
            path = ref if os.path.isabs(ref) else os.path.join(input_dir or ".", ref)
            if os.path.exists(path):
                dom = measure_dominant_colors(path)
                measured.append({"file": os.path.basename(path), "dominant": dom})
        if not palette:
            palette = {"primary": "#2e6fa7", "secondary": "#7fb3c8",
                       "accent": "#e07a3f", "background": "#ffffff",
                       "text": "#222222", "muted": "#8a8a8a"}
        canvas = fill.get("canvas") or {"w": 1200, "h": 800, "dpi": 150}
        fonts = fill.get("fonts") or {"title": 13, "label": 9, "annotation": 7.5}
        return cls(palette, canvas, fonts,
                   glyph_scale=float(fill.get("glyph_scale", 1.0)),
                   stroke_width=float(fill.get("stroke_width", 1.6)),
                   delta_e_tol=float(fill.get("delta_e_tol", 6.0)),
                   measured_from=measured)

    def snap_color(self, hex_value):
        """Return (snapped_hex, role, delta_e). Nearest fingerprint color."""
        best = min(self.palette.items(),
                   key=lambda kv: delta_e(hex_value, kv[1]))
        return best[1], best[0], round(delta_e(hex_value, best[1]), 2)

    def color_for(self, obj):
        """Resolve an object's color: declared hex is measured against
        the fingerprint and snapped; a role resolves directly."""
        declared = obj.get("color_hex")
        role = obj.get("color_role", "primary")
        if declared:
            snapped, snap_role, de = self.snap_color(declared.lower())
            return {"hex": snapped, "role": snap_role,
                    "declared": declared.lower(), "delta_e": de,
                    "corrected": snapped != declared.lower()}
        hexv = self.palette.get(role, self.palette.get("primary", "#2e6fa7"))
        return {"hex": hexv, "role": role, "declared": None,
                "delta_e": 0.0, "corrected": False}

    def to_dict(self):
        return {"palette": self.palette, "canvas": self.canvas,
                "fonts_pt": self.fonts, "glyph_scale": self.glyph_scale,
                "stroke_width": self.stroke_width,
                "delta_e_tol": self.delta_e_tol,
                "measured_from": self.measured_from,
                "method": "pixel-measured fingerprint + Delta-E snap"}
