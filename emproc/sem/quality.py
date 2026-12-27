# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
emproc.sem.quality -- descriptive image-quality measures of an SEM frame region.

Purpose
    Generic, documented measures computed on the valid region (rows above any data bar):
      histogram          exact count of every grey value present (uint8: all 256 values)
      saturated_fraction fraction of pixels equal to the dtype maximum (255, 65535)
      zero_fraction      fraction of pixels equal to 0
      noise_sigma        robust noise standard deviation: residual r of the 3 x 3 high-pass kernel
                         [[1,-2,1],[-2,4,-2],[1,-2,1]] (Immerkaer 1996; for white noise of standard
                         deviation s, std(r) = 6 s), sigma = 1.4826 x MAD(r) / 6, over the 3 x 3
                         windows that touch no zero or saturated pixel. Assumes spatially white
                         noise; scan-correlated noise is underestimated.
      sharpness          variance of the 4-neighbour Laplacian (grey levels^2), and the same divided
                         by the region's grey-level variance (sharpness_rel)
      stripe_index       row-stripe (charging / scan-line) index: row means m, linear trend removed,
                         Hann window, power spectrum P(f) of rfft; index = sum P(f >= STRIPE_FMIN) /
                         sum P(f > 0) (0..1); stripe_hf_std = std of m minus its 9-row running mean;
                         stripe_peak_period_rows = 1 / argmax_f P(f >= STRIPE_FMIN)
      drift              slope of the row means against the row index (grey levels per row) and
                         (mean of bottom 10 % rows - mean of top 10 % rows) / mean of the region
    These are descriptive; they are validated on synthetic ground truth only.
Inputs
    2-D integer numpy array
Outputs
    histogram(region) -> list[(value, count)];  measures(region) -> dict
Parameters
    STRIPE_FMIN = 0.1 cycles per row; RUNNING_MEAN_ROWS = 9
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import numpy as np

STRIPE_FMIN = 0.1
RUNNING_MEAN_ROWS = 9
MAD_TO_SIGMA = 1.482602218505602


def _value(v) -> int | float:
    """A grey value as a Python number: the value itself for a float image, a whole number for every other."""
    return float(v) if isinstance(v, np.floating) else int(v)


def histogram(region: np.ndarray) -> list[tuple[int | float, int]]:
    """Exact histogram: (value, count) for every value (uint8: all 256; otherwise values present)."""
    if region.dtype.kind == "f" and not np.isfinite(region).all():
        raise ValueError("the image holds pixels that are infinite or not a number: no histogram, no measures")
    if region.dtype == np.uint8:
        c = np.bincount(region.ravel(), minlength=256)
        return [(int(v), int(n)) for v, n in enumerate(c)]
    vals, cnt = np.unique(region, return_counts=True)
    return [(_value(v), int(n)) for v, n in zip(vals, cnt)]


def dtype_max(dtype) -> int | None:
    """Largest value of an integer dtype (None for floats)."""
    dt = np.dtype(dtype)
    return int(np.iinfo(dt).max) if dt.kind in "ui" else None


def noise_sigma(region: np.ndarray) -> float | None:
    """Robust noise sigma (see module header); None if fewer than 100 usable windows."""
    I = region.astype(np.float64)
    if I.shape[0] < 3 or I.shape[1] < 3:
        return None
    r = (I[:-2, :-2] - 2 * I[:-2, 1:-1] + I[:-2, 2:]
         - 2 * I[1:-1, :-2] + 4 * I[1:-1, 1:-1] - 2 * I[1:-1, 2:]
         + I[2:, :-2] - 2 * I[2:, 1:-1] + I[2:, 2:])
    mx = dtype_max(region.dtype)
    clip = (region == 0) | ((region == mx) if mx is not None else False)
    if np.any(clip):
        c = clip.astype(np.int8)
        win = np.zeros(r.shape, dtype=np.int16)
        for dy in range(3):
            for dx in range(3):
                win += c[dy:dy + r.shape[0], dx:dx + r.shape[1]]
        r = r[win == 0]
    else:
        r = r.ravel()
    if r.size < 100:
        return None
    med = np.median(r)
    return float(MAD_TO_SIGMA * np.median(np.abs(r - med)) / 6.0)


def sharpness(region: np.ndarray) -> tuple[float | None, float | None]:
    """(variance of the Laplacian, that divided by the region variance)."""
    I = region.astype(np.float64)
    if I.shape[0] < 3 or I.shape[1] < 3:
        return None, None
    lap = I[:-2, 1:-1] + I[2:, 1:-1] + I[1:-1, :-2] + I[1:-1, 2:] - 4 * I[1:-1, 1:-1]
    v = float(lap.var())
    var = float(I.var())
    return v, (v / var if var > 0 else None)


def stripe(region: np.ndarray) -> dict:
    """Row-stripe measures (see module header); None values for fewer than 16 rows."""
    out = {"stripe_index": None, "stripe_hf_std": None, "stripe_peak_period_rows": None}
    m = region.astype(np.float64).mean(axis=1)
    n = m.size
    if n < 16:
        return out
    x = np.arange(n, dtype=np.float64)
    coef = np.polyfit(x, m, 1)
    d = m - np.polyval(coef, x)
    P = np.abs(np.fft.rfft(d * np.hanning(n))) ** 2
    f = np.fft.rfftfreq(n)
    tot = P[1:].sum()
    hi = f >= STRIPE_FMIN
    if tot > 0:
        out["stripe_index"] = float(P[hi].sum() / tot)
        out["stripe_peak_period_rows"] = float(1.0 / f[hi][np.argmax(P[hi])])
    else:
        out["stripe_index"] = 0.0
    k = RUNNING_MEAN_ROWS
    pad = np.pad(d, (k // 2, k // 2), mode="edge")
    run = np.convolve(pad, np.ones(k) / k, mode="valid")
    out["stripe_hf_std"] = float(np.std(d - run))
    return out


def measures(region: np.ndarray) -> dict:
    """All measures of the module header for one region."""
    n = region.size
    mx = dtype_max(region.dtype)
    I = region.astype(np.float64)
    rows = region.shape[0]
    m = I.mean(axis=1)
    out = {"rows_analysed": rows, "cols": region.shape[1], "min": _value(region.min()), "max": _value(region.max()),
           "mean": float(I.mean()), "std": float(I.std()),
           "saturated_count": int(np.count_nonzero(region == mx)) if mx is not None else None,
           "zero_count": int(np.count_nonzero(region == 0))}
    out["saturated_fraction"] = out["saturated_count"] / n if mx is not None else None
    out["zero_fraction"] = out["zero_count"] / n
    out["noise_sigma"] = noise_sigma(region)
    out["sharpness_laplacian_var"], out["sharpness_rel"] = sharpness(region)
    out.update(stripe(region))
    if rows >= 2:
        out["drift_slope_per_row"] = float(np.polyfit(np.arange(rows, dtype=np.float64), m, 1)[0])
        t = max(1, rows // 10)
        mean = float(I.mean())
        out["drift_top_bottom_rel"] = float((m[-t:].mean() - m[:t].mean()) / mean) if mean else None
    else:
        out["drift_slope_per_row"] = out["drift_top_bottom_rel"] = None
    return out
