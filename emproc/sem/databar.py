# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
emproc.sem.databar -- detect a burned-in information bar at the bottom of an SEM frame.

Purpose
    Both vendor families store the full scan frame and, when the operator saves an annotated
    image, mostly draw an information bar over the bottom rows of that frame (some Hitachi models,
    and SmartSEM in some pictures, draw the text straight into the image; tick_bar looks for the
    scale of the Hitachi models). The bar height is never
    assumed. Three layouts are recognised, from row statistics only, tried in this order:

    1. framed_panel (Zeiss SmartSEM data zone): a light panel bounded above and below by
       full-width DARK frame lines; a few image rows may follow below the lower line.
       Anchored on the two frame lines, not on what is above the panel, because image content
       directly above the zone may be clipped to the same grey value as the line (black) or as the
       panel (near white) and then merges with it.
    2. translucent_overlay (Hitachi SU series): the bottom rows are darkened by a
       semi-transparent overlay (image texture shows through, at about half its intensity) and
       carry near-white text and a tick scale bar. Anchored on a one-row, full-width drop of the
       row median that lasts to the bottom of the frame.
    3. opaque_band (generic, version 0.1.0 rule): a near-uniform band (exact modal grey value)
       with high-contrast text and a sharp upper edge.

    Rows from the returned first row to the bottom of the frame are recorded as the invalid
    region (never removed: conversion stays lossless).

Algorithm (all thresholds fixed here, documented in docs/emproc/sem/WORKFLOW.md, tested)
    Search window: the bottom SEARCH_FRACTION of the rows. grey range = frame max - frame min,
    d = frame minimum.
    framed_panel
      * frame line: a row with >= FRAME_LINE_FRACTION of its pixels equal to d;
      * a pair of frame lines t < b with b - t - 1 >= MIN_ROWS panel rows and at most
        BELOW_MAX_FRACTION of the rows below b;
      * the first and last panel rows (t+1, b-1) have the same modal value v covering
        >= PANEL_EDGE_UNIFORM of the row, with v - d >= PANEL_CONTRAST x grey range;
      * v is the mode of >= BAND_COVER of the panel rows; >= TEXT_MIN of the panel pixels
        differ from v by more than TEXT_CONTRAST x grey range (text);
      * the lowest such pair wins; first_row = t (the upper frame line).
    translucent_overlay
      * candidate edge e: with M(rows) the median of the pixels of those rows,
        M(e..e+W-1) / M(e-W..e-1) <= OVERLAY_RATIO_MAX and M(row e) / M(row e-1) <= OVERLAY_RATIO_MAX
        (a one-row step), W = OVERLAY_WINDOW, M(e-W..e-1) >= OVERLAY_MIN_LEVEL x grey range;
      * full width: of OVERLAY_BLOCKS equal column blocks, those whose median above the edge is
        >= OVERLAY_MIN_LEVEL x grey range are informative (blocks that are black above the edge
        cannot show a darkening); at least OVERLAY_MIN_INFORMATIVE of all blocks must be
        informative and >= OVERLAY_BLOCK_SHARE of the informative blocks must have a block ratio
        <= OVERLAY_BLOCK_RATIO_MAX;
      * the overlay lasts to the bottom: no later row r at which >= OVERLAY_BLOCK_SHARE of the
        informative blocks brighten by >= 1 / OVERLAY_RATIO_MAX, measured on the
        OVERLAY_END_QUANTILE-th percentile of each block over W rows below / above r (a low
        percentile, so that text lines, which cover less than three quarters of a block, do not
        count as the end of the overlay); and H - e >= MIN_ROWS;
      * text: >= TEXT_MIN of the pixels of rows e..H-1 are >= frame max - OVERLAY_TEXT_MARGIN x
        grey range (text is drawn at full white; darkened content cannot reach it);
      * the uppermost qualifying edge wins; first_row = e.
    opaque_band (unchanged from 0.1.0)
      * a row is band-like if the fraction f_r of pixels equal to its mode is >= ROW_UNIFORM;
        runs separated by <= max(2, 1 % of rows) other rows are merged; height >= MIN_ROWS;
        one band value covering >= BAND_COVER; text as above; straight upper edge (each of the
        EDGE_ROWS rows above has < EDGE_MAX_FRACTION pixels equal to the band value) and a step
        of mean or standard deviation >= EDGE_STEP x grey range; the lowest block wins.
    MIN_ROWS = max(8, 2 % of the rows); a single black last scan line never qualifies.
    tick_bar (since 1.4.1) is no bar of the three kinds: some Hitachi models draw their legend straight into the image,
    without a bar behind it. Its scale is eleven upright strokes at equal distances, at full white, at the lower right.
    The step render asks for it in Hitachi pictures only.
    These rows are image and stay valid; the place is only used so that ImProc does not draw its own scale bar over them.
      * in the lowest TICK_SEARCH of the rows, in bands of rows / TICK_ROWS rows: a stroke = columns that are white
        (>= frame max - TICK_MARGIN x grey range) in all rows of the band, at most cols / TICK_WIDTH wide. When nothing is
        found with the first TICK_MARGIN, the second is tried: a picture that was a JPEG once has no even white;
      * two strokes of one width, TICK_SPAN of the columns apart, the second right of TICK_LAST of the columns (public
        pictures of six models: 0.24 to 0.43 apart, the second at 0.98), with white at all nine places between them and with a
        stroke of the same width at TICK_MIN or more of the eleven places (over a saturated image a stroke has no edge).
        A place may be off by cols / TICK_OFF, because some models round it to four pixels. Less than half of the columns
        from the first to the last stroke is white, in at most TICK_RUNS runs: the eleven strokes, and room for two specks.
        Only strokes that are so near in the list of strokes are paired, so that noise and gratings take no time;
      * no stroke of the same width one step before the first or one step after the last: a row of lines or dots of the
        specimen goes on. A row of eleven that stands alone at this place cannot be told from a scale;
      * the strokes end: four bands higher, fewer than TICK_MIN of the eleven places are white. Lines that go on upwards
        are a pattern of the specimen;
      * the most strokes win, then the longer distance.
Inputs
    2-D numpy array (one frame, any integer dtype; a float picture whose values are not all whole is counted in FLOAT_LEVELS steps, since 1.5)
Outputs
    detect(frame) -> dict(present, kind, first_row, band_last_row, rows, valid_rows, band_value, reason)
    tick_bar(region) -> (first_row, first_col) of the legend, which reaches to the lower right corner; None without one
    eleven_strokes(region) -> the same and the columns from the first stroke to the last (used by emproc.sem.drawn_scale)
Parameters
    the constants below (method "row_stats_v2")
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import numpy as np

METHOD = "row_stats_v2"
FLOAT_LEVELS = 65535                # steps in which the grey values of a float picture that are no whole numbers are counted
SEARCH_FRACTION = 0.40
MIN_FRACTION, MIN_ROWS = 0.02, 8
# framed_panel
FRAME_LINE_FRACTION = 0.98
FRAME_LINE_ROWS_PER_1024_COLS = 1   # frame-line thickness: 1 row per 1024 columns (1/2/6 rows at 1024/2048/6144 px)
PANEL_EDGE_UNIFORM = 0.90
PANEL_CONTRAST = 0.50
BELOW_MAX_FRACTION = 0.10
# translucent_overlay
BAND_ROWS = 512                # rows that are taken at a time, for the memory only
OVERLAY_WINDOW = 6
OVERLAY_RATIO_MAX = 0.75
OVERLAY_MIN_LEVEL = 0.015
OVERLAY_BLOCKS = 16
OVERLAY_BLOCK_RATIO_MAX = 0.85
OVERLAY_BLOCK_SHARE = 0.90
OVERLAY_MIN_INFORMATIVE = 0.50
OVERLAY_END_QUANTILE = 25
OVERLAY_TEXT_MARGIN = 0.05
# opaque_band and shared
ROW_UNIFORM = 0.50
GAP_FRACTION, GAP_MIN = 0.01, 2
BAND_COVER = 0.60
TEXT_CONTRAST = 0.25
TEXT_MIN = 0.002
EDGE_ROWS = 3
EDGE_MAX_FRACTION = 0.35
EDGE_STEP = 0.10
# tick_bar
TICK_SEARCH = 0.25
TICK_ROWS, TICK_WIDTH, TICK_OFF = 120, 150, 600
TICK_MARGIN = (0.01, 0.08)
TICK_SPAN = (0.20, 0.90)
TICK_LAST = 0.80
TICK_MIN = 8
TICK_RUNS = 13


def row_modes(rows: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Modal value and modal fraction of every row of a 2-D integer array (ties -> lowest value)."""
    n, w = rows.shape
    modes = np.empty(n, dtype=np.int64)
    frac = np.empty(n, dtype=np.float64)
    for i in range(n):
        r = rows[i]
        if r.dtype == np.uint8:
            c = np.bincount(r, minlength=256)
            k = int(np.argmax(c))
            modes[i], frac[i] = k, c[k] / w
        else:
            vals, c = np.unique(r, return_counts=True)
            k = int(np.argmax(c))
            modes[i], frac[i] = int(vals[k]), c[k] / w
    return modes, frac


def _blocks(flags: np.ndarray, gap: int) -> list[tuple[int, int]]:
    """Maximal runs of True, merged across gaps of at most `gap` False entries (index pairs)."""
    runs, start = [], None
    for i, f in enumerate(flags):
        if f and start is None:
            start = i
        elif not f and start is not None:
            runs.append((start, i - 1))
            start = None
    if start is not None:
        runs.append((start, len(flags) - 1))
    merged: list[list[int]] = []
    for a, b in runs:
        if merged and a - merged[-1][1] - 1 <= gap:
            merged[-1][1] = b
        else:
            merged.append([a, b])
    return [(a, b) for a, b in merged]


def _result(H, kind, first, last, value, reason) -> dict:
    return {"present": True, "kind": kind, "first_row": int(first), "band_last_row": int(last),
            "rows": int(H - first), "valid_rows": int(first), "band_value": value, "reason": reason}


def _framed_panel(frame, top, modes, frac, lo, grey_range, min_rows, notes):
    """Rule 1 (see module header); None if no pair of frame lines qualifies."""
    H = frame.shape[0]
    at_min = np.mean(frame[top:] == lo, axis=1)
    lines = [top + i for i in np.flatnonzero(at_min >= FRAME_LINE_FRACTION)]
    if len(lines) < 2:
        return None
    line_set = set(lines)
    below_max = int(BELOW_MAX_FRACTION * H)
    for b in sorted(lines, reverse=True):
        if H - 1 - b > below_max:
            continue
        for t in sorted((x for x in lines if x < b - min_rows), reverse=True):
            p0, p1 = t + 1, b - 1
            if p0 in line_set:
                continue
            i0, i1 = p0 - top, p1 - top
            v = int(modes[i0])
            if modes[i1] != v or frac[i0] < PANEL_EDGE_UNIFORM or frac[i1] < PANEL_EDGE_UNIFORM:
                notes.append(f"framed_panel lines {t}/{b}: panel edge rows not uniform")
                break                                   # t is the line directly above the panel
            if v - lo < PANEL_CONTRAST * grey_range:
                notes.append(f"framed_panel lines {t}/{b}: panel not light")
                break
            cover = float(np.mean(modes[i0:i1 + 1] == v))
            text = float(np.mean(np.abs(frame[p0:p1 + 1].astype(np.int64) - v) > TEXT_CONTRAST * grey_range))
            if cover < BAND_COVER or text < TEXT_MIN:
                notes.append(f"framed_panel lines {t}/{b}: cover {cover:.2f}, text {text:.4f}")
                break
            # SmartSEM frame lines are FRAME_LINE_ROWS_PER_1024_COLS row per 1024 columns thick (1 / 2 / 6 rows
            # on 1024 / 2048 / 6144-px frames, measured on real frames). The zone starts at the first row of the
            # upper line and ends at the last row of the lower line; the walk is bounded by that thickness so
            # that black content clipped directly above the zone is not taken as part of the line.
            n_line = max(1, -(-frame.shape[1] * FRAME_LINE_ROWS_PER_1024_COLS // 1024))
            first, last = t, b
            while first - 1 in line_set and t - first + 1 < n_line:
                first -= 1
            while last + 1 in line_set and last - b + 1 < n_line:
                last += 1
            return _result(H, "framed_panel", first, last, v,
                           f"framed_panel: frame lines at rows {first}-{t} and {b}-{last}, panel value {v}, "
                           f"cover {cover:.2f}, text fraction {text:.4f}, {H - 1 - last} image rows below")
    return None


def _translucent_overlay(frame, top, lo, hi, grey_range, min_rows, notes):
    """Rule 2 (see module header); None if no edge qualifies."""
    H, W = frame.shape
    w = OVERLAY_WINDOW
    # Only medians and percentiles are taken of f, and they are the same for whole numbers: no copy with 8 bytes for each pixel (since 1.5).
    f = frame if frame.dtype.kind in "ui" else frame.astype(np.float64)
    med = np.concatenate([np.median(f[r:r + BAND_ROWS], axis=1) for r in range(0, H, BAND_ROWS)])
    cols = np.array_split(np.arange(W), OVERLAY_BLOCKS)
    text_level = hi - OVERLAY_TEXT_MARGIN * grey_range

    def win(a, b):
        return float(np.median(f[a:b]))

    for e in range(max(top, w), H - min_rows + 1):
        above = win(e - w, e)
        if above < OVERLAY_MIN_LEVEL * grey_range or med[e - 1] <= 0:
            continue
        if win(e, min(e + w, H)) / above > OVERLAY_RATIO_MAX or med[e] / med[e - 1] > OVERLAY_RATIO_MAX:
            continue
        ok, informative = 0, []
        for c in cols:
            ab = float(np.median(f[e - w:e, c]))
            if ab < OVERLAY_MIN_LEVEL * grey_range:
                continue
            informative.append(c)
            if float(np.median(f[e:e + w, c])) / ab <= OVERLAY_BLOCK_RATIO_MAX:
                ok += 1
        n_inf = len(informative)
        if n_inf < OVERLAY_MIN_INFORMATIVE * len(cols) or ok < OVERLAY_BLOCK_SHARE * n_inf:
            notes.append(f"translucent_overlay edge {e}: full-width in {ok}/{n_inf} informative blocks")
            continue
        ret = None
        q = OVERLAY_END_QUANTILE
        for r in range(e + w, H - w + 1):
            up = 0
            for c in informative:
                ab = float(np.percentile(f[r - w:r, c], q))
                be = float(np.percentile(f[r:r + w, c], q))
                if be >= (ab if ab > 0 else 1.0) / OVERLAY_RATIO_MAX:
                    up += 1
            if up >= OVERLAY_BLOCK_SHARE * n_inf:
                ret = r
                break
        if ret is not None:
            notes.append(f"translucent_overlay edge {e}: overlay ends at row {ret} before the bottom")
            continue
        text = float(np.mean(frame[e:] >= text_level))
        if text < TEXT_MIN:
            notes.append(f"translucent_overlay edge {e}: text fraction {text:.4f} < {TEXT_MIN}")
            continue
        ratio = win(e, min(e + w, H)) / above
        return _result(H, "translucent_overlay", e, H - 1, None,
                       f"translucent_overlay: one-row drop at row {e}, median ratio {ratio:.3f}, "
                       f"full width in {ok}/{n_inf} informative blocks, text fraction {text:.4f}")
    return None


def _opaque_band(frame, top, modes, frac, grey_range, min_rows, notes):
    """Rule 3 (the 0.1.0 rule, see module header); None if no block qualifies."""
    H = frame.shape[0]
    gap = max(GAP_MIN, int(round(GAP_FRACTION * H)))
    best = None
    for a, b in _blocks(frac >= ROW_UNIFORM, gap):
        A, B = a + top, b + top
        h = B - A + 1
        if h < min_rows:
            notes.append(f"opaque_band rows {A}-{B}: {h} rows < {min_rows}")
            continue
        uni = frac[a:b + 1] >= ROW_UNIFORM
        vals, cnt = np.unique(modes[a:b + 1][uni], return_counts=True)
        v = int(vals[np.argmax(cnt)])
        cover = float(np.mean(modes[a:b + 1] == v))
        if cover < BAND_COVER:
            notes.append(f"opaque_band rows {A}-{B}: band value covers {cover:.2f} < {BAND_COVER}")
            continue
        block = frame[A:B + 1].astype(np.int64)
        text = float(np.mean(np.abs(block - v) > TEXT_CONTRAST * grey_range))
        if text < TEXT_MIN:
            notes.append(f"opaque_band rows {A}-{B}: text fraction {text:.4f} < {TEXT_MIN}")
            continue
        if A - EDGE_ROWS < 0:
            notes.append(f"opaque_band rows {A}-{B}: no rows above the block")
            continue
        above = frame[A - EDGE_ROWS:A].astype(np.float64)
        above_v = np.mean(above == v, axis=1)
        if np.any(above_v >= EDGE_MAX_FRACTION):
            notes.append(f"opaque_band rows {A}-{B}: upper edge not sharp (band value fraction above "
                         f"{float(above_v.max()):.2f} >= {EDGE_MAX_FRACTION})")
            continue
        inside = block[:EDGE_ROWS].astype(np.float64)
        step_mean = abs(inside.mean() - above.mean()) / grey_range
        step_std = abs(inside.std() - above.std()) / grey_range
        if max(step_mean, step_std) < EDGE_STEP:
            notes.append(f"opaque_band rows {A}-{B}: edge step {max(step_mean, step_std):.3f} < {EDGE_STEP}")
            continue
        best = _result(H, "opaque_band", A, B, v,
                       f"opaque_band: rows {A}-{B}, band value {v}, text fraction {text:.4f}, "
                       f"edge step mean {step_mean:.3f} / std {step_std:.3f}")
    return best


def detect(frame: np.ndarray) -> dict:
    """Detect the data bar of one frame (see module header). Never modifies `frame`."""
    if frame.ndim != 2:
        raise ValueError("data-bar detection needs a single 2-D frame")
    if frame.dtype.kind == "f" and np.isfinite(frame).all() and not np.array_equal(frame, np.rint(frame)):
        # The rules count whole grey values. A float picture scaled to 0..1 had two of them, 0 and 1, up to 1.4.1 (known issue 253).
        low, high = float(frame.min()), float(frame.max())
        found = detect(np.rint((frame.astype(np.float64) - low) / ((high - low) or 1.0) * FLOAT_LEVELS).astype(np.int64))
        if found["band_value"] is not None:                 # a grey value of the picture, not of the scale used here
            found["band_value"] = low + found["band_value"] / FLOAT_LEVELS * (high - low)
        found["reason"] += f"; float picture, grey values {low:g} to {high:g} taken as 0 to {FLOAT_LEVELS}"
        return found
    H, W = frame.shape
    lo, hi = int(frame.min()), int(frame.max())
    grey_range = max(hi - lo, 1)
    top = max(int(H * (1 - SEARCH_FRACTION)), EDGE_ROWS, OVERLAY_WINDOW)
    min_rows = max(MIN_ROWS, int(round(MIN_FRACTION * H)))
    modes, frac = row_modes(frame[top:])
    notes: list[str] = []
    for rule in (lambda: _framed_panel(frame, top, modes, frac, lo, grey_range, min_rows, notes),
                 lambda: _translucent_overlay(frame, top, lo, hi, grey_range, min_rows, notes),
                 lambda: _opaque_band(frame, top, modes, frac, grey_range, min_rows, notes)):
        res = rule()
        if res is not None:
            return res
    return {"present": False, "kind": "", "first_row": None, "band_last_row": None, "rows": 0, "valid_rows": H,
            "band_value": None,
            "reason": "no qualifying bar" + (f" ({'; '.join(notes[:12])})" if notes else "")}


def tick_bar(region: np.ndarray) -> tuple[int, int] | None:
    """(first row, first column) of the legend with eleven tick marks that a microscope drew into the image (see module
    header), or None. The legend reaches from there to the lower right corner."""
    found = eleven_strokes(region)
    return found and found[:2]


def eleven_strokes(region: np.ndarray) -> tuple[int, int, int] | None:
    """tick_bar with a third number: the columns from the first stroke to the last."""
    h, w = region.shape
    band = max(4, h // TICK_ROWS)
    start = int(h * (1 - TICK_SEARCH))
    if w == 0 or h - start < 3 * band:
        return None
    hi, lo = float(region.max()), float(region.min())
    if hi <= lo:
        return None
    for margin in TICK_MARGIN:
        found = _eleven_strokes(region[start:] >= hi - margin * (hi - lo), band)
        if found is not None:
            return max(0, start + found[0] - band), found[1], found[2]
    return None


def _eleven_strokes(white: np.ndarray, band: int) -> tuple[int, int, int] | None:
    """(row, column) of the first of the eleven strokes, and the columns to the last one, in the mask of white pixels of the lowest rows, or None."""
    h, w = white.shape
    off = max(1, w // TICK_OFF)
    best = None
    for y in range(0, h - band + 1, max(1, band // 2)):
        c = white[y:y + band].all(axis=0)
        edges = np.flatnonzero(np.diff(np.concatenate([[0], c.astype(np.int8), [0]])))
        first, wide = edges[::2], edges[1::2] - edges[::2]
        above = white[y - 4 * band:y - 3 * band].all(axis=0) if y >= 4 * band else None
        for v in np.unique(wide[wide <= max(3, w // TICK_WIDTH)]):
            x = first[(wide >= v) & (wide <= v + 1)]                   # strokes of one width, or one column more
            if len(x) < TICK_MIN:
                continue
            a = np.repeat(np.arange(len(x)), TICK_RUNS - 1)            # each stroke with the next TICK_RUNS - 1
            b = a + np.tile(np.arange(1, TICK_RUNS), len(x))
            a, b = a[b < len(x)], b[b < len(x)]
            far = (x[b] >= TICK_LAST * w) & (x[b] - x[a] >= TICK_SPAN[0] * w) & (x[b] - x[a] <= TICK_SPAN[1] * w)
            a, b = x[a][far], x[b][far]
            few = np.searchsorted(first, b, "right") - np.searchsorted(first, a) <= TICK_RUNS
            a, b = a[few], b[few]
            at = a[:, None] + (b - a)[:, None] * np.arange(11) / 10.0  # the eleven places of every pair of strokes
            i = np.clip(np.searchsorted(x, at), 1, len(x) - 1)
            n = (np.minimum(np.abs(at - x[i - 1]), np.abs(at - x[i])) <= off).sum(axis=1)
            goes_on = np.zeros(len(a), bool)
            for q in (a - (b - a) / 10.0, b + (b - a) / 10.0):         # a twelfth stroke before the first or after the last
                i = np.clip(np.searchsorted(x, q), 1, len(x) - 1)
                goes_on |= np.minimum(np.abs(q - x[i - 1]), np.abs(q - x[i])) <= off
            for j in np.flatnonzero((n >= TICK_MIN) & ~goes_on):
                score = (int(n[j]), int(b[j] - a[j]))
                places = [c[max(0, int(q) - off):int(q) + off + 1].any() for q in np.rint(at[j])]
                if above is None or sum(above[max(0, int(q) - off):int(q) + off + 1].any() for q in np.rint(at[j])) >= TICK_MIN:
                    continue                                           # the lines go on upwards: a pattern of the specimen
                if all(places) and c[a[j]:b[j]].mean() < 0.5 and (best is None or score > best[0]):
                    best = score, y, int(a[j]), int(b[j] - a[j])
    return best and best[1:]
