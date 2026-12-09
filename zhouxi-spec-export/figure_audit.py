#!/usr/bin/env python3
"""Figure audit: inventory a matplotlib figure and repair it in place.

The audit runs *before* export (so defects are fixed at the source)
and its measurements are carried into preflight as the pre-render
half of checks that a raster file cannot answer by itself
(glyph coverage, clipping overflow, raster effective dpi).  Every
finding is concluded: pass, or fail with the exact fix applied.
"""
import importlib.util
import os


def load_figure(script_path):
    """Load a figure from make_figure(), a fig variable, or pyplot state."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    spec = importlib.util.spec_from_file_location(
        "zhouxi_figure_script", script_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot import figure script {script_path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    fig = None
    if hasattr(mod, "make_figure"):
        out = mod.make_figure()
        fig = out[0] if isinstance(out, (tuple, list)) else out
    if fig is None:
        for name in ("fig", "figure", "FIG", "FIGURE"):
            if hasattr(mod, name):
                fig = getattr(mod, name)
                break
    if fig is None:
        fig = plt.gcf()
        if not fig.axes:
            raise RuntimeError(
                "figure script produced no figure (no make_figure(), "
                "no fig variable, no current pyplot figure)")
    return fig


def _all_texts(fig):
    from matplotlib.text import Text
    return [t for t in fig.findobj(match=lambda a: isinstance(a, Text))
            if t.get_text()]


def _font_available(family):
    from matplotlib import font_manager
    try:
        path = font_manager.findfont(family, fallback_to_default=False)
        return bool(path)
    except Exception:
        return False


def _glyph_missing(text, family):
    """Characters in text with no glyph in family (FT2Font char index 0)."""
    from matplotlib import font_manager
    from matplotlib.ft2font import FT2Font
    try:
        path = font_manager.findfont(family, fallback_to_default=False)
        if not path:
            return sorted(set(text))
        ft = FT2Font(path)
    except Exception:
        return []
    missing = []
    for ch in text:
        if ch in ("\n", "\t", " "):
            continue
        if ch == "$":  # mathtext delimiter, not a glyph
            continue
        try:
            if ft.get_char_index(ord(ch)) == 0:
                missing.append(ch)
        except Exception:
            pass
    return sorted(set(missing))


def _strip_mathtext(s):
    return s.replace("$", "").replace("\\alpha", "α").replace(
        "\\beta", "β").replace("\\mu", "µ").replace("\\pm", "±")


def _stroke_artists(fig):
    """Every artist that can emit a stroked path, with get/set linewidth."""
    artists = []
    for ax in fig.axes:
        artists.extend(ax.get_lines())
        artists.extend(ax.spines.values())
        artists.extend(ax.patches)
        artists.extend(ax.collections)
        for axis in (ax.xaxis, ax.yaxis):
            artists.extend(axis.get_gridlines())
            for tick in axis.get_major_ticks() + axis.get_minor_ticks():
                artists.extend([tick.tick1line, tick.tick2line])
        for container in ax.containers:
            lines = getattr(container, "lines", None)
            if lines:
                data_line, caplines, barcols = lines
                if data_line is not None:
                    artists.append(data_line)
                artists.extend(caplines or [])
                artists.extend(barcols or [])
            artists.extend(getattr(container, "patches", []) or [])
        leg = ax.get_legend()
        if leg is not None:
            artists.append(leg.get_frame())
            artists.extend(leg.get_lines())
            # Legend handle artists (created at draw time; the
            # errorbar handler copies stored elinewidth into them).
            # Walk the legend's own artist tree — attribute names for
            # the handle list differ across matplotlib versions.
            for handle in leg.findobj():
                hlines = getattr(handle, "lines", None)
                if hlines and isinstance(hlines, tuple) and len(hlines) == 3:
                    data_line, caplines, barcols = hlines
                    if data_line is not None:
                        artists.append(data_line)
                    artists.extend(caplines or [])
                    artists.extend(barcols or [])
                elif hasattr(handle, "get_linewidth") or hasattr(
                        handle, "get_linewidths"):
                    artists.append(handle)
    return artists


def _artist_linewidths(artist):
    try:
        lws = artist.get_linewidths()
        return [float(v) for v in lws]
    except Exception:
        pass
    try:
        return [float(artist.get_linewidth())]
    except Exception:
        return []


def inventory(fig, spec):
    """Measure the figure as-is (before fixes)."""
    texts = _all_texts(fig)
    expected = []
    families = {}
    min_font = None
    for t in texts:
        s = _strip_mathtext(t.get_text())
        if s.strip():
            expected.append(s.strip())
        fam = t.get_fontfamily()
        fam = fam[0] if isinstance(fam, (list, tuple)) else str(fam)
        families[fam] = families.get(fam, 0) + len(s)
        size = float(t.get_fontsize())
        min_font = size if min_font is None else min(min_font, size)
    linewidths = []
    for artist in _stroke_artists(fig):
        linewidths.extend(_artist_linewidths(artist))
    # Raster artists and their effective dpi at the final physical size.
    fig_w_in = spec["width_in"]
    rasters = []
    for ax in fig.axes:
        ax_w_in = ax.get_position().width * fig_w_in
        for img in ax.images:
            arr = img.get_array()
            shape = getattr(arr, "shape", None)
            if not shape:
                continue
            px_w = shape[1]
            eff = round(px_w / ax_w_in, 1) if ax_w_in else None
            rasters.append({"pixels": [int(shape[1]), int(shape[0])],
                            "placed_width_in": round(ax_w_in, 3),
                            "effective_dpi": eff})
    return {
        "expected_texts": expected,
        "font_families_before": families,
        "min_font_size_before_pt": min_font,
        "min_linewidth_before_pt": min(linewidths) if linewidths else None,
        "line_count": len(linewidths),
        "rasters": rasters,
        "min_raster_effective_dpi": (
            min(r["effective_dpi"] for r in rasters) if rasters else None),
        "axes_count": len(fig.axes),
    }


def clipping_overflow_px(fig):
    """Max pixels any TEXT extent extends past the canvas.

    Only text-bearing artists count: data lines legitimately extend
    beyond axes limits and are clipped by the axes patch, so their
    raw window extents are not evidence of cropped labels.
    """
    sides, offenders = clipping_sides(fig)
    return round(max(sides.values()), 2), offenders


def clipping_sides(fig):
    """Per-side text overflow in pixels: {left, right, bottom, top}."""
    from matplotlib.text import Text
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    fw, fh = fig.canvas.get_width_height()
    sides = {"left": 0.0, "right": 0.0, "bottom": 0.0, "top": 0.0}
    offenders = []
    for artist in fig.findobj(match=lambda a: isinstance(a, Text)):
        if not artist.get_text():
            continue
        try:
            bb = artist.get_window_extent(renderer=renderer)
        except Exception:
            continue
        if bb.width <= 0 or bb.height <= 0:
            continue
        sides["left"] = max(sides["left"], -bb.x0)
        sides["right"] = max(sides["right"], bb.x1 - fw)
        sides["bottom"] = max(sides["bottom"], -bb.y0)
        sides["top"] = max(sides["top"], bb.y1 - fh)
        if max(-bb.x0, bb.x1 - fw, -bb.y0, bb.y1 - fh) > 0.5:
            offenders.append(artist.get_text()[:24])
    return {k: round(float(v), 2) for k, v in sides.items()}, sorted(set(offenders))


def apply_fixes(fig, spec, inv):
    """Apply spec fixes to the figure; return (audit_after, fix_log)."""
    import matplotlib
    fix_log = []
    fig.set_size_inches(spec["width_in"], spec["height_in"])
    fig.set_dpi(spec["dpi"])
    fix_log.append(f"figure size set to {spec['width_mm']}x{spec['height_mm']} mm "
                   f"at {spec['dpi']} dpi")

    required_font = spec.get("font")
    font_available = _font_available(required_font) if required_font else None
    fallback_family = "DejaVu Sans"
    texts = _all_texts(fig)
    if required_font and font_available:
        for t in texts:
            t.set_fontfamily(required_font)
        matplotlib.rcParams["font.family"] = required_font
        matplotlib.rcParams["font.sans-serif"] = [required_font, "DejaVu Sans"]
        matplotlib.rcParams["font.serif"] = [required_font, "DejaVu Serif"]
        fix_log.append(f"font family set to {required_font} on "
                       f"{len(texts)} text artists")
    elif required_font:
        fix_log.append(f"required font {required_font} not installed; "
                       f"kept figure fonts and disclosed the substitution")

    # Glyph coverage: route texts with missing glyphs to a fallback font.
    glyph_missing = []
    checked = 0
    for t in texts:
        s = _strip_mathtext(t.get_text())
        fam = t.get_fontfamily()
        fam = fam[0] if isinstance(fam, (list, tuple)) else str(fam)
        miss = _glyph_missing(s, fam)
        checked += len([c for c in s if c not in ("\n", "\t", " ")])
        if miss:
            fb_miss = _glyph_missing(s, fallback_family)
            if len(fb_miss) < len(miss):
                t.set_fontfamily(fallback_family)
                fix_log.append(
                    f"text {s[:24]!r}: glyphs {miss} missing in {fam}; "
                    f"routed to {fallback_family}")
                miss = fb_miss
            glyph_missing.extend(miss)
    glyph_missing = sorted(set(glyph_missing))

    min_lw = spec.get("min_linewidth_pt")
    raised = 0
    if min_lw:
        # Draw once so legend handles exist; handlers copy the
        # container's stored elinewidth into handle artists at draw
        # time, so handles must be raised explicitly too.
        try:
            fig.canvas.draw()
        except Exception:
            pass
        for ax in fig.axes:
            for container in ax.containers:
                for attr in ("elinewidth", "_elinewidth", "capthick"):
                    if hasattr(container, attr):
                        try:
                            setattr(container, attr, min_lw)
                        except Exception:
                            pass
        for artist in _stroke_artists(fig):
            lws = _artist_linewidths(artist)
            if lws and min(lws) < min_lw:
                try:
                    artist.set_linewidths([max(v, min_lw) for v in lws])
                except Exception:
                    try:
                        artist.set_linewidth(min_lw)
                    except Exception:
                        continue
                raised += 1
            try:
                mew = artist.get_markeredgewidth()
                if mew is not None and float(mew) < min_lw:
                    artist.set_markeredgewidth(min_lw)
            except Exception:
                pass
        for ax in fig.axes:
            ax.tick_params(width=min_lw)
        fix_log.append(f"raised {raised} sub-minimum strokes to {min_lw} pt "
                       "(lines, gridlines, tick lines, spines, patches, "
                       "collections, errorbar caps/bars, legend)")

    min_fs = spec.get("min_font_size_pt")
    if min_fs:
        n = 0
        for t in texts:
            if float(t.get_fontsize()) < min_fs:
                t.set_fontsize(min_fs)
                n += 1
        if n:
            fix_log.append(f"raised {n} texts to the {min_fs} pt minimum")

    if spec.get("transparent"):
        fig.patch.set_alpha(0)
        for ax in fig.axes:
            ax.patch.set_alpha(0)
        fix_log.append("figure/axes patches set transparent")
    else:
        fig.patch.set_alpha(1)

    # Clipping repair: constrained layout first, then stepwise font
    # shrink, then margin widening — physical size never changes.
    overflow, offenders = clipping_overflow_px(fig)
    overflow_before = overflow
    rounds = 0
    if overflow > 0.5:
        try:
            fig.tight_layout(pad=0.6)
            fig.canvas.draw()
            overflow, offenders = clipping_overflow_px(fig)
            fix_log.append(f"clipping overflow {overflow_before} px: "
                           f"tight_layout applied -> {overflow} px")
        except Exception as exc:
            fix_log.append(f"tight_layout unavailable: {exc}")
    # Side-aware margin repair: inset the layout rect on exactly the
    # sides where text overflows (log-axis minor tick labels and long
    # axis labels overflow on specific sides; a uniform pad cannot
    # fix them without wasting the whole canvas).
    rect = [0.0, 0.0, 1.0, 1.0]
    while overflow > 0.5 and rounds < 8:
        rounds += 1
        sides, offenders = clipping_sides(fig)
        fw, fh = fig.canvas.get_width_height()
        rect[0] += (sides["left"] + 4) / fw
        rect[2] -= (sides["right"] + 4) / fw
        rect[1] += (sides["bottom"] + 4) / fh
        rect[3] -= (sides["top"] + 4) / fh
        rect = [min(max(rect[0], 0.0), 0.45), min(max(rect[1], 0.0), 0.45),
                max(min(rect[2], 1.0), 0.55), max(min(rect[3], 1.0), 0.55)]
        try:
            fig.tight_layout(pad=0.4, rect=rect)
        except Exception as exc:
            fix_log.append(f"rect layout failed: {exc}")
            break
        fig.canvas.draw()
        overflow, offenders = clipping_overflow_px(fig)
        fix_log.append(f"side-aware margin round {rounds}: sides={sides} "
                       f"-> overflow {overflow} px")
    shrink_rounds = 0
    while overflow > 0.5 and shrink_rounds < 6:
        shrink_rounds += 1
        floor = max(5.0, float(spec.get("min_font_size_pt") or 5.0))
        for t in _all_texts(fig):
            t.set_fontsize(max(floor, float(t.get_fontsize()) * 0.93))
        try:
            fig.tight_layout(pad=0.4, rect=rect)
        except Exception:
            pass
        fig.canvas.draw()
        overflow, offenders = clipping_overflow_px(fig)
        fix_log.append(f"font shrink round {shrink_rounds}: overflow {overflow} px")
    if overflow > 0.5:
        try:
            fig.set_layout_engine("none")
            fig.subplots_adjust(left=0.14, right=0.95, bottom=0.16, top=0.90)
            fig.canvas.draw()
            overflow, offenders = clipping_overflow_px(fig)
            fix_log.append(f"subplot margins widened: overflow {overflow} px")
        except Exception as exc:
            fix_log.append(f"margin widening failed: {exc}")

    inv_after = inventory(fig, spec)
    families_actual = sorted(inv_after["font_families_before"].keys())
    audit = {
        "expected_texts": inv["expected_texts"],
        "required_font_available": font_available,
        "font_families_actual": families_actual,
        "glyph_coverage": {"checked": checked, "missing": glyph_missing},
        "min_linewidth_before_pt": inv["min_linewidth_before_pt"],
        "min_linewidth_after_fix_pt": inv_after["min_linewidth_before_pt"],
        "min_font_size_before_pt": inv["min_font_size_before_pt"],
        "min_font_size_after_fix_pt": inv_after["min_font_size_before_pt"],
        "clipping_overflow_before_px": overflow_before,
        "clipping_overflow_after_fix_px": overflow,
        "clipping_offenders": offenders,
        "rasters": inv["rasters"],
        "min_raster_effective_dpi": inv["min_raster_effective_dpi"],
        "axes_count": inv["axes_count"],
    }
    return audit, fix_log


def audit_image_source(path, spec):
    """Audit for a raster source file instead of a figure script."""
    from PIL import Image
    img = Image.open(path)
    img.load()
    eff_w = round(img.width / spec["width_in"], 1)
    eff_h = round(img.height / spec["height_in"], 1)
    audit = {
        "expected_texts": [],
        "required_font_available": None,
        "font_families_actual": [],
        "glyph_coverage": {"checked": 0, "missing": []},
        "min_linewidth_before_pt": None,
        "min_linewidth_after_fix_pt": None,
        "min_font_size_before_pt": None,
        "min_font_size_after_fix_pt": None,
        "clipping_overflow_before_px": 0,
        "clipping_overflow_after_fix_px": 0,
        "clipping_offenders": [],
        "rasters": [{"pixels": [img.width, img.height],
                     "placed_width_in": round(spec["width_in"], 3),
                     "effective_dpi": min(eff_w, eff_h)}],
        "min_raster_effective_dpi": min(eff_w, eff_h),
        "axes_count": 0,
        "source_mode": img.mode,
        "source_pixels": [img.width, img.height],
    }
    return audit
