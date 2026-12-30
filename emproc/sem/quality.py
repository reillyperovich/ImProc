# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
emproc.sem.quality -- descriptive image-quality measures of an SEM frame region.

Purpose
    Generic, documented measures computed on the valid region (rows above any data bar):
      histogram          exact count of every grey value present (uint8: all 256 values)
      saturated_fraction fraction of pixels equal to the dtype maximum (255, 65535)
      zero_fraction      fraction of pixels equal to 0
      white_level        since 1.5: the grey value at which bright pixels are clipped or crushed (by the microscope or by
                         a later change of contrast), and white_count / white_fraction,
      black_level        the pixels at or above it; the same for dark pixels (at or below it). Microscopes do not always
                         clip at 0 and 255: of 445 public Zeiss and Hitachi pictures 49 clip white at 254 (255 is then the
                         colour of lines and text) and two clip black at 1 and 6. None when no value is found: a level is one of
                         the two outermost grey values present that holds PILE_FACTOR times as many pixels as the next three
                         values on average, and PILE_FRACTION of all pixels (at least PILE_PIXELS). An empty level is no proof
                         that nothing is clipped: a few clipped pixels can hide among bright ones
      noise_sigma        robust noise standard deviation: residual r of the 3 x 3 high-pass kernel
                         [[1,-2,1],[-2,4,-2],[1,-2,1]] (Immerkaer 1996; for white noise of standard
                         deviation s, std(r) = 6 s), sigma = 1.4826 x MAD(r) / 6, over the 3 x 3
                         windows that touch no zero or saturated pixel, and none that is clipped at another level
                         (since 1.5: such pixels are all equal, and the edges of clipped areas are not noise, so the value was
                         too low or too high). Assumes spatially white
                         noise; scan-correlated noise is underestimated. With many clipped pixels it is too low, too, because
                         the windows that are left are the quiet ones: 1 % at 0.2 % clipped, 6 % at 3 %, 21 % at 17 %, 34 % at
                         35 % (made-up white noise of 10 grey levels). Fine texture is counted as noise. The grey values are whole
                         numbers, so the median is one and sigma goes in steps of 0.247 grey levels: below about
                         1.2 it can be more than 10 % off
      sharpness          variance of the 4-neighbour Laplacian (grey levels^2), and the same divided
                         by the region's grey-level variance (sharpness_rel). Noise adds to it: white noise of standard
                         deviation s adds 20 s^2, so a noisy blurred picture can have a larger value than a sharp quiet
                         one. Compare only pictures of like noise
      stripe_index       row-stripe (charging / scan-line) index: row means m, linear trend removed,
                         Hann window, power spectrum P(f) of rfft; index = sum P(f >= STRIPE_FMIN) /
                         sum P(f > 0) (0..1). It is a share, not an amount: noise without any stripes has about 0.8, because
                         0.8 of the frequencies are >= 0.1. Compare it only between pictures of like content, and read it
                         with stripe_hf_std; 0 for a constant picture. stripe_hf_std = std of m (trend removed) minus its 9-row running mean;
                         stripe_peak_period_rows = 1 / argmax_f P(f >= STRIPE_FMIN)
      drift              slope of the row means against the row index (grey levels per row) and
                         (mean of bottom 10 % rows - mean of top 10 % rows) / mean of the region
    These are descriptive; they are validated on synthetic ground truth only.
Inputs
    2-D integer numpy array
Outputs
    histogram(region) -> list[(value, count)];  measures(region) -> dict
Parameters
    STRIPE_FMIN = 0.1 cycles per row; RUNNING_MEAN_ROWS = 9; PILE_FACTOR = 3; PILE_FRACTION = 1e-4; PILE_PIXELS = 10;
    PILE_LEVELS = 20 (an image with fewer grey values has no level)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import numpy as np

STRIPE_FMIN = 0.1
RUNNING_MEAN_ROWS = 9
FLAT = 1e-11               # row means this near to a straight line, relative to their size, hold no stripes (the smallest real step, 1/65,536 of a level, is larger)
PILE_FACTOR, PILE_FRACTION, PILE_PIXELS, PILE_LEVELS = 3.0, 1e-4, 10, 20
MAD_TO_SIGMA = 1.482602218505602


BAND_ROWS = 512            # rows that are taken at a time from a picture of whole numbers, for the memory only


def _small_whole(region) -> bool:
    """8 or 16 bits: all sums below are then exact in whole numbers, so they can be made band by band (since 1.5; 42 bytes for each pixel before)."""
    return region.dtype.kind in "ui" and region.dtype.itemsize <= 2


def _counts(region: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(values present, their counts), as np.unique gives them."""
    if not _small_whole(region) or not region.size:
        return np.unique(region, return_counts=True)
    low = int(np.iinfo(region.dtype).min)
    c = np.zeros(1 << (8 * region.dtype.itemsize), np.int64)
    for r in range(0, region.shape[0], BAND_ROWS):
        c += np.bincount(region[r:r + BAND_ROWS].ravel().astype(np.intp) - low, minlength=len(c))
    at = np.flatnonzero(c)
    return (at + low).astype(region.dtype), c[at]


def _median(values: np.ndarray, counts: np.ndarray) -> float:
    """Median of sorted values that occur `counts` times."""
    upto, n = np.cumsum(counts), int(counts.sum())
    return (float(values[np.searchsorted(upto, (n - 1) // 2, "right")]) + float(values[np.searchsorted(upto, n // 2, "right")])) / 2


def _mean_var(values: np.ndarray, counts: np.ndarray) -> tuple[float, float]:
    """Mean and variance of whole numbers that occur `counts` times, without a rounding error before the last division."""
    pairs = [(int(v), int(c)) for v, c in zip(values, counts)]
    n, s1, s2 = sum(c for _v, c in pairs), sum(v * c for v, c in pairs), sum(v * v * c for v, c in pairs)
    return s1 / n, (n * s2 - s1 * s1) / (n * n)


def _row_means(region: np.ndarray) -> np.ndarray:
    return region.mean(axis=1, dtype=np.float64) if _small_whole(region) else region.astype(np.float64).mean(axis=1)


def _value(v) -> int | float:
    """A grey value as a Python number: the value itself for a float image, a whole number for every other."""
    return float(v) if isinstance(v, np.floating) else int(v)


def histogram(region: np.ndarray) -> list[tuple[int | float, int]]:
    """Exact histogram: (value, count) for every value (uint8: all 256; otherwise values present)."""
    if region.dtype.kind == "f" and not np.isfinite(region).all():
        raise ValueError("the image holds pixels that are infinite or not a number: no histogram, no measures")
    if region.dtype == np.uint8:
        c = np.zeros(256, np.int64)
        v, n = _counts(region)
        c[v] = n
        return [(int(v), int(n)) for v, n in enumerate(c)]
    vals, cnt = _counts(region)
    return [(_value(v), int(n)) for v, n in zip(vals, cnt)]


def dtype_max(dtype) -> int | None:
    """Largest value of an integer dtype (None for floats)."""
    dt = np.dtype(dtype)
    return int(np.iinfo(dt).max) if dt.kind in "ui" else None


def _span(dtype) -> int:
    """Largest difference of two values of an integer dtype."""
    return int(np.iinfo(dtype).max) - int(np.iinfo(dtype).min)


def clipping_levels(region: np.ndarray) -> tuple[int | None, int | None]:
    """(black_level, white_level) of the module header: the grey values at which an image of whole numbers is clipped, or None."""
    if region.dtype.kind not in "ui":
        return None, None
    values, counts = _counts(region)
    if len(values) < PILE_LEVELS:
        return None, None
    least = max(PILE_PIXELS, PILE_FRACTION * region.size)

    def level(v, n):
        for i in (0, 1):
            if n[i] >= least and n[i] >= PILE_FACTOR * n[i + 1:i + 4].mean():
                return int(v[i])
        return None
    return level(values, counts), level(values[::-1], counts[::-1])


def noise_sigma(region: np.ndarray) -> float | None:
    """Robust noise sigma (see module header); None if fewer than 100 usable windows."""
    if region.shape[0] < 3 or region.shape[1] < 3:
        return None
    if _small_whole(region):
        return _noise_sigma_whole(region)
    I = region.astype(np.float64)
    r = (I[:-2, :-2] - 2 * I[:-2, 1:-1] + I[:-2, 2:]
         - 2 * I[1:-1, :-2] + 4 * I[1:-1, 1:-1] - 2 * I[1:-1, 2:]
         + I[2:, :-2] - 2 * I[2:, 1:-1] + I[2:, 2:])
    mx = dtype_max(region.dtype)
    clip = (region == 0) | ((region == mx) if mx is not None else False)
    black, white = clipping_levels(region)
    if black is not None:
        clip |= region <= black
    if white is not None:
        clip |= region >= white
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


def _residual(I: np.ndarray) -> np.ndarray:
    """The 3 x 3 high-pass kernel of the module header."""
    return (I[:-2, :-2] - 2 * I[:-2, 1:-1] + I[:-2, 2:]
            - 2 * I[1:-1, :-2] + 4 * I[1:-1, 1:-1] - 2 * I[1:-1, 2:]
            + I[2:, :-2] - 2 * I[2:, 1:-1] + I[2:, 2:])


def _noise_sigma_whole(region: np.ndarray) -> float | None:
    """noise_sigma for 8 and 16 bits: the residuals are whole numbers, so their counts give the same medians with little memory."""
    mx = dtype_max(region.dtype)
    black, white = clipping_levels(region)
    most = 8 * _span(region.dtype)                          # no residual is larger: the weights of each sign add up to 8
    c = np.zeros(2 * most + 1, np.int64)
    for r0 in range(0, region.shape[0] - 2, BAND_ROWS):
        a = region[r0:r0 + BAND_ROWS + 2]                   # two rows of the next band: the windows are 3 rows high
        clip = (a == 0) | (a == mx)
        if black is not None:
            clip |= a <= black
        if white is not None:
            clip |= a >= white
        r = _residual(a.astype(np.int32))
        if clip.any():
            rows = clip[:-2] | clip[1:-1] | clip[2:]
            r = r[~(rows[:, :-2] | rows[:, 1:-1] | rows[:, 2:])]
        c += np.bincount(r.ravel() + most, minlength=len(c))
    at = np.flatnonzero(c)
    if c.sum() < 100:
        return None
    med = _median(at - most, c[at])
    off = np.abs(at - most - med)
    order = np.argsort(off, kind="stable")
    return float(MAD_TO_SIGMA * _median(off[order], c[at][order]) / 6.0)


def sharpness(region: np.ndarray) -> tuple[float | None, float | None]:
    """(variance of the Laplacian, that divided by the region variance)."""
    if region.shape[0] < 3 or region.shape[1] < 3:
        return None, None
    if _small_whole(region):
        most = 4 * _span(region.dtype)                      # no Laplacian is larger
        c = np.zeros(2 * most + 1, np.int64)
        for r0 in range(0, region.shape[0] - 2, BAND_ROWS):
            a = region[r0:r0 + BAND_ROWS + 2].astype(np.int32)
            c += np.bincount((a[:-2, 1:-1] + a[2:, 1:-1] + a[1:-1, :-2] + a[1:-1, 2:] - 4 * a[1:-1, 1:-1]).ravel() + most, minlength=len(c))
        at = np.flatnonzero(c)
        v, var = _mean_var(at - most, c[at])[1], _mean_var(*_counts(region))[1]
        return v, (v / var if var > 0 else None)
    I = region.astype(np.float64)
    lap = I[:-2, 1:-1] + I[2:, 1:-1] + I[1:-1, :-2] + I[1:-1, 2:] - 4 * I[1:-1, 1:-1]
    v = float(lap.var())
    var = float(I.var())
    return v, (v / var if var > 0 else None)


def stripe(region: np.ndarray) -> dict:
    """Row-stripe measures (see module header); None values for fewer than 16 rows."""
    out = {"stripe_index": None, "stripe_hf_std": None, "stripe_peak_period_rows": None}
    m = _row_means(region)
    n = m.size
    if n < 16:
        return out
    x = np.arange(n, dtype=np.float64)
    coef = np.polyfit(x, m, 1)
    d = m - np.polyval(coef, x)
    if np.abs(d).max() <= FLAT * np.abs(m).max():           # constant rows or an even slope: what is left is rounding, not stripes
        d = np.zeros(n)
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
    rows = region.shape[0]
    m = _row_means(region)
    if _small_whole(region):
        average, variance = _mean_var(*_counts(region))
        deviation = variance ** 0.5
    else:
        I = region.astype(np.float64)
        average, deviation = float(I.mean()), float(I.std())
    out = {"rows_analysed": rows, "cols": region.shape[1], "min": _value(region.min()), "max": _value(region.max()),
           "mean": average, "std": deviation,
           "saturated_count": int(np.count_nonzero(region == mx)) if mx is not None else None,
           "zero_count": int(np.count_nonzero(region == 0))}
    out["saturated_fraction"] = out["saturated_count"] / n if mx is not None else None
    out["zero_fraction"] = out["zero_count"] / n
    black, white = clipping_levels(region)
    for name, level, found in (("white", white, region >= white if white is not None else None),
                               ("black", black, region <= black if black is not None else None)):
        count = int(np.count_nonzero(found)) if level is not None else 0
        out.update({f"{name}_level": level, f"{name}_count": count, f"{name}_fraction": count / n} if mx is not None else {})
    out["noise_sigma"] = noise_sigma(region)
    out["sharpness_laplacian_var"], out["sharpness_rel"] = sharpness(region)
    out.update(stripe(region))
    if rows >= 2:
        out["drift_slope_per_row"] = float(np.polyfit(np.arange(rows, dtype=np.float64), m, 1)[0])
        t = max(1, rows // 10)
        mean = average
        out["drift_top_bottom_rel"] = float((m[-t:].mean() - m[:t].mean()) / mean) if mean else None
    else:
        out["drift_slope_per_row"] = out["drift_top_bottom_rel"] = None
    return out
