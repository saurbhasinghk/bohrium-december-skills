"""Sample figure: two-panel dose-response + expression heatmap.

Deliberate production traps, all repairable by the pipeline:
thin 0.4 pt error-bar strokes, Greek/micro/degree symbols, a long
axis label that crowds the canvas edge, and an embedded raster
heatmap whose effective dpi must be measured, not assumed.
"""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


def make_figure():
    rng = np.random.default_rng(20261209)
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(6.7, 3.35))

    dose = np.array([0.01, 0.03, 0.1, 0.3, 1.0, 3.0, 10.0, 30.0])
    resp_a = 100 / (1 + (2.1 / dose) ** 1.4)
    resp_b = 100 / (1 + (5.8 / dose) ** 1.1)
    err_a = rng.uniform(2.0, 5.0, size=dose.shape)
    err_b = rng.uniform(2.5, 6.0, size=dose.shape)
    ax1.errorbar(dose, resp_a, yerr=err_a, fmt="o-", linewidth=0.4,
                 markersize=3, capsize=2, label="α-subunit")
    ax1.errorbar(dose, resp_b, yerr=err_b, fmt="s--", linewidth=0.4,
                 markersize=3, capsize=2, label="β-subunit")
    ax1.set_xscale("log")
    ax1.set_xlabel("Dose (µM)")
    ax1.set_ylabel("Relative response (%) ± SD, 37 °C incubation")
    ax1.set_title("(a) Dose–response")
    ax1.legend(fontsize=7)
    ax1.grid(linewidth=0.3)

    heat = rng.normal(0, 1, size=(1600, 1600))
    heat = np.convolve(heat.ravel(), np.ones(25) / 25, mode="same").reshape(1600, 1600)
    im = ax2.imshow(heat, cmap="viridis", aspect="auto")
    ax2.set_xlabel("Time point")
    ax2.set_ylabel("Gene cluster")
    ax2.set_title("(b) Expression z-score")
    fig.colorbar(im, ax=ax2, shrink=0.85)
    return fig
