# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
emproc.sem.synthetic -- synthetic SEM micrographs (no real data) for the quick start and the SEmProc tests.

Purpose
    Build small files that follow the vendor layouts SEmProc reads, with synthetic values only:
      * czsem_bytes / write_zeiss: a TIFF whose tag 34118 holds CZ_SEM text in the SmartSEM layout
        (unnamed leading numbers, then KEY / "Label = value unit" line pairs, CRLF, cp1252, a
        terminating NUL) that tifffile's sem_metadata parser accepts; optional SmartSEM-like data
        zone (light panel framed by dark lines, dark text, image rows below it, black last row).
      * add_hitachi_overlay: the Hitachi SU layout (translucent darkening of the bottom rows,
        full-white text, a dense text line, a tick scale bar); add_smartsem_zone(clip_above=...):
        the SmartSEM zone with clipped near-white or black content directly above it.
      * sidecar_text / write_hitachi: an image TIFF plus a "[SemImageFile]" sidecar (UTF-16 LE with
        BOM by default) with about 40 keys, including a Condition value that contains '=';
        variable-pressure (Vacuum=50) and high-vacuum (Vacuum blank) variants, a _raw twin
        (same acquisition keys, different enhancement keys and pixels) and an optional dark band
        with light text at the bottom.
      * content / noise / stripe helpers with known ground truth for the analyse tests.
      * build_tree / write_config: the standard synthetic source tree (Zeiss SmartSEM and Hitachi SU
        look-alikes, a duplicate, a stack, files that are not micrographs) and a configuration for it, as
        `python -m improc quickstart` and the tests use them.
    Every value (names, serial numbers, dates, comments) is invented.
History
    Until 1.2.0 this code lay in the test folder (tests/emproc/sem/synth.py and _helpers.py), so the quick start
    needed a clone. It is part of the package since 1.2.0; the tests import it from here, and
    the two test files keep their names for code that loads them by path.
Inputs / outputs
    see each function; files are written into the folder given (a temporary folder in the tests, the quick-start
    folder otherwise). Nothing else is read or written; no network.
Needs
    numpy and tifffile (core dependencies); write_config also PyYAML (core).
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import shutil
from pathlib import Path

import numpy as np

ROWS, COLS = 256, 320
PIXEL_NM = 12.5                    # 320 x 12.5 nm = 4.000 um wide, 256 x 12.5 nm = 3.200 um high

# (KEY, label, value text) in SmartSEM layout; micro sign and degree sign are cp1252 bytes 0xB5 / 0xB0.
ZEISS_ENTRIES = [
    ("DP_DETECTOR_CHANNEL", "Signal A", "SE2"),
    ("DP_IMPLIED_DETECTOR", "Signal B", "InLens"),
    ("DP_MIXING", "Mixing", "Off"),
    ("DP_VAC_MODE", "Vacuum Mode", "High Vacuum"),
    ("DP_NOISE_REDUCTION", "Noise Reduction", "Line Avg"),
    ("DP_DWELL_TIME", "Dwell Time", "100 ns"),
    ("DP_IMAGE_STORE", "Store resolution", f"{COLS} * {ROWS}"),
    ("DP_STAGE_BIAS_HIGH", "Beam deceleration", "Off"),
    ("DP_CRYO_STAGE_FITTED", "Cryo stage fitted", "No"),
    ("AP_IMAGE_PIXEL_SIZE", "Image Pixel Size", "12.50 nm"),
    ("AP_PIXEL_SIZE", "Pixel Size", "3.906 nm"),          # on a 1024-pixel raster: 4.000 um / 1024
    ("AP_WIDTH", "Width", "4.000 \u00b5m"),
    ("AP_HEIGHT", "Height", "3.200 \u00b5m"),
    ("AP_MAG", "Mag", "1.00 K X"),
    ("AP_ACTUALKV", "EHT", "2.00 kV"),
    ("AP_LANDING_ENERGY", "Landing energy", "1.50 kV"),
    ("AP_WD", "WD", "5.100 mm"),
    ("AP_CHAMBER_PRESSURE", "Chamber", "0.0 Pa"),
    ("AP_IPROBE", "I Probe", "250.0 pA"),
    ("AP_LINE_AVERAGE_COUNT", "Line Avg.Count", "4"),
    ("AP_FRAME_AVERAGE_COUNT", "Frames to average", "1"),
    ("AP_SCANROTATION", "Scan Rotation", "  0.0 \u00b0"),
    ("AP_STAGE_AT_X", "Stage at X", "12.345 mm"),
    ("AP_STAGE_AT_Y", "Stage at Y", "-6.500 mm"),
    ("AP_STAGE_AT_Z", "Stage at Z", "20.000 mm"),
    ("AP_STAGE_AT_T", "Stage at T", " 54.0 \u00b0"),
    ("DP_TILT_CORRECTION", "Tilt Corrn.", "Off"),
    ("AP_TILT_ANGLE", "Tilt Angle", " 36.0 \u00b0"),        # real headers hold an angle when the correction is off, too
    ("AP_STAGE_AT_R", "Stage at R", "-10.5 \u00b0"),
    ("AP_CRYO_STAGE_SET_T", "Cryo stage set T", "  0.0 \u00b0C"),
    ("AP_CRYO_STAGE_ACTUAL_T", "Cryo stage actual T", "  0.0 \u00b0C"),
    ("AP_TEST_1_8V", "TEST 1.8V", "1.80 V"),        # upper-case label line: tifffile misreads it
    ("AP_DATE", "Date", ": 03 Feb 2021"),          # "Label: value" form, as SmartSEM writes dates
    ("AP_TIME", "Time", ": 09:08:07"),
    ("SV_VERSION", "Version", "V00.00.00.01 : 01-Jan-20"),
    ("SV_SERIAL_NUMBER", "Serial No.", "TestModel 000-0000000042"),
    ("SV_USER_TEXT", "User Text", "synthetic sample"),
    ("SV_OPERATOR", "Operator", ""),
    ("SV_SAMPLE_ID", "Sample ID", ""),
]
UNNAMED = ["0", "0", "0", "3.906250e-09", "1.000000e+02"]      # the fourth: metres per pixel of a 1024-pixel raster


def czsem_bytes(overrides: dict | None = None, drop: tuple = (), extra: list | None = None,
                unnamed: tuple | None = None) -> bytes:
    """CZ_SEM tag bytes. overrides: KEY -> value text; drop: KEYs left out; extra: added (KEY, label, value);
    unnamed: the leading unnamed lines (default UNNAMED)."""
    overrides = overrides or {}
    lines = list(UNNAMED if unnamed is None else unnamed)
    for key, label, value in ZEISS_ENTRIES + list(extra or []):
        if key in drop:
            continue
        value = overrides.get(key, value)
        lines += [key, f"{label}{value}" if value.startswith(":") else f"{label} = {value}"]
    return ("\r\n".join(lines) + "\r\n").encode("cp1252") + b"\x00"


def content(rows=ROWS, cols=COLS, bright=False, seed=0, dtype=np.uint8, sigma=6.0) -> np.ndarray:
    """Smooth synthetic texture plus Gaussian noise; mean about 70 (dark) or 180 (bright) of 255."""
    rng = np.random.default_rng(seed)
    y, x = np.mgrid[0:rows, 0:cols].astype(np.float64)
    base = 180.0 if bright else 70.0
    img = base + 25 * np.sin(x / 17.0) * np.cos(y / 23.0) + 10 * np.sin((x + y) / 41.0)
    img = img + rng.normal(0, sigma, size=img.shape)
    if np.dtype(dtype) == np.uint16:
        return np.clip(img * 256, 0, 65535).astype(np.uint16)
    return np.clip(np.round(img), 0, 255).astype(np.uint8)


def _text_blocks(frame, r0, r1, value, frac_cols=0.35, seed=1):
    """Draw 'text': small rectangles of `value` in rows r0..r1-1 (about 5 % of the band's pixels)."""
    rng = np.random.default_rng(seed)
    h = r1 - r0
    th = max(3, h // 4)
    for k in range(int(frame.shape[1] * frac_cols / 6)):
        c = int(rng.integers(4, frame.shape[1] - 8))
        r = int(rng.integers(r0 + 2, max(r0 + 3, r1 - th - 1)))
        frame[r:r + th, c:c + 2] = value
        frame[r:r + 1, c:c + 4] = value


def add_smartsem_zone(frame: np.ndarray, first_row: int, height: int, below: int = 12,
                      clip_above: str = "", clip_rows: int = 40, seed: int = 6, line_rows: int = 1) -> np.ndarray:
    """SmartSEM-like data zone: dark line, light panel (243 of 255) with dark text, dark line; content below.

    clip_above = "light" or "dark" fills the `clip_rows` rows directly above the zone with content
    clipped to the panel value (90 % of the pixels) or to black (99 %), as in some backscatter
    images, so that the content merges with the panel or with the upper frame line.
    line_rows = thickness of each dark frame line (1 on 1024-px frames; 6 rows on 6144-px SmartSEM frames).
    """
    f = frame.copy()
    mx = 65535 if f.dtype == np.uint16 else 255
    light = int(round(243 / 255 * mx))
    end = first_row + height
    if clip_above:
        rng = np.random.default_rng(seed)
        share, value = (0.90, light) if clip_above == "light" else (0.99, 0)
        region = f[first_row - clip_rows:first_row]
        region[rng.random(region.shape) < share] = value
    n = line_rows
    f[first_row:first_row + n] = 0
    f[first_row + n:end - n] = light
    f[end - n:end] = 0
    _text_blocks(f, first_row + n, end - n, 0)
    assert end + below <= f.shape[0]
    f[-1] = 0                                    # SmartSEM frames often end with a black scan line
    return f


def add_hitachi_band(frame: np.ndarray, height: int) -> np.ndarray:
    """Hitachi-like information bar: dark band (0) with light text (max) over the bottom rows."""
    f = frame.copy()
    mx = 65535 if f.dtype == np.uint16 else 255
    f[-height:] = 0
    _text_blocks(f, f.shape[0] - height, f.shape[0], mx, seed=3)
    return f


def add_hitachi_overlay(frame: np.ndarray, height: int, alpha: float = 0.5, dense_text: bool = True,
                        seed: int = 4) -> np.ndarray:
    """Hitachi SU-like information bar: the bottom `height` rows darkened to `alpha` of their value
    (a translucent overlay, texture shows through) with full-white text, optionally one dense text
    line (80 % white over 5-80 % of the width), and a tick scale bar (horizontal line with vertical ticks)."""
    f = frame.copy()
    mx = 65535 if f.dtype == np.uint16 else 255
    H, W = f.shape
    top = H - height
    f[top:] = np.floor(f[top:].astype(np.float64) * alpha).astype(f.dtype)
    _text_blocks(f, top, H, mx, frac_cols=0.25, seed=seed)
    if dense_text:
        # a dense text line: >= 6 rows in which 80 % of the pixels from 5 % to 80 % of the width are
        # white (about 60 % of each row, more than half, so a row median would turn white)
        th = max(6, height // 3)
        r0 = top + max(1, (height - th) // 3)
        x = np.arange(int(0.05 * W), int(0.80 * W))
        f[r0:r0 + th, x[(x // 2) % 5 != 0]] = mx                 # 'letters' with gaps
    y = H - max(3, height // 5)
    x0, x1 = int(0.75 * W), int(0.95 * W)
    f[y, x0:x1] = mx                                              # scale bar line
    for x in np.linspace(x0, x1 - 1, 6).astype(int):
        f[y - max(2, height // 8):y + 1, x] = mx                  # ticks
    return f


def add_hitachi_legend(frame: np.ndarray, places=None, tall: bool = False) -> tuple[np.ndarray, int, int]:
    """The legend that some Hitachi models draw straight into the image, without a bar behind it: at full white, eleven
    upright strokes at equal distances at the lower right, blocks in the place of the length below them, and blocks of
    text at the lower left. places: first column and distance of the strokes in fractions of the columns (default:
    those of an SU8200, 0.66 and 0.0315); tall: the first, sixth and last stroke are longer (SU8000).
    Returns (frame, first row, first column of the strokes)."""
    f = frame.copy()
    mx = 65535 if f.dtype == np.uint16 else 255
    H, W = f.shape
    x0, step = places or (0.66, 0.0315)
    wide, high = max(2, W // 256), max(4, H // 80)
    y = int(0.935 * H)
    for n in range(11):
        x = int(round((x0 + n * step) * W))
        f[y - (high // 2 if tall and n % 5 == 0 else 0):y + high, x:x + wide] = mx
    t, b = int(0.96 * H), int(0.985 * H)
    for left, right in ((0.02, 0.45), (0.885, 0.98)):              # letters: strokes of several widths with gaps
        x = np.arange(int(left * W), int(right * W))
        f[t:b, x[(x // wide) % 7 < 3]] = mx
        f[(t + b) // 2:(t + b) // 2 + wide, x[(x // wide) % 7 < 5]] = mx
    return f, y - (high // 2 if tall else 0), int(round(x0 * W))


def write_zeiss(path, frame=None, tag: bytes | None = None, pages: int = 1) -> Path:
    """Write a SmartSEM-like TIFF (one page by default) carrying tag 34118."""
    import tifffile

    frame = content() if frame is None else frame
    tag = czsem_bytes() if tag is None else tag
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = frame if pages == 1 else np.stack([frame] * pages)
    tifffile.imwrite(path, data, photometric="minisblack", extratags=[(34118, 2, len(tag), tag, True)],
                     metadata=None)
    return path


HITACHI_KEYS = [
    ("InstructName", "TS0001"), ("SemVersion", "01-02"), ("SerialNumber", "0000-1111-22"),
    ("DataNumber", "TEST 0001"), ("SampleName", "synthetic sample"), ("Format", "tif"),
    ("ImageName", "{image}"), ("Directory", "synthetic_folder\\"), ("Date", "07/25/2023"), ("Time", "14:03:02"),
    ("Media", "Test[Synthetic]"), ("DataSize", f"{COLS}x{ROWS}"), ("PixelSize", "12.50000"),
    ("SignalName", "SE(U)"), ("SubSignalName", ""), ("AcceleratingVoltage", "5000 Volt"),
    ("DecelerationVoltage", "0 Volt"), ("Magnification", "10000"), ("WorkingDistance", "8100 um"),
    ("EmissionCurrent", "10000 nA"), ("LensMode", "NORMAL"), ("FOV", "4.00 \u03bcm"), ("Vacuum", "50"),
    ("MicronMarker", "1000"), ("ScanSpeed", "Test_Scan(1)"), ("DwellTime", ""),
    ("ImgEnhance", "0,0,0"), ("EdgeEnhance", "0,0.00"), ("NoiseRejection", "0,00.00"),
    ("Comment", "synthetic comment"), ("Condition", "Vacc=5.0kV Mag=x10.0k WD=8.1mm"),
    ("StagePositionX", "12345000"), ("StagePositionY", "6500000"), ("StagePositionZ", "8100000"),
    ("StagePositionR", "0.000"), ("StagePositionT", "0.000"), ("RasterRotation", "0.0"),
    ("UserName", "tester"), ("ProbeCurrent", "30 pA"), ("TotalFrameNumber", "1"),
]


def sidecar_text(image: str, overrides: dict | None = None, drop: tuple = ()) -> str:
    """Text of a [SemImageFile] sidecar (CRLF) naming `image`."""
    overrides = overrides or {}
    lines = ["[SemImageFile]"]
    for k, v in HITACHI_KEYS:
        if k in drop:
            continue
        v = overrides.get(k, v)
        lines.append(f"{k}={v.format(image=image) if k == 'ImageName' else v}")
    return "\r\n".join(lines) + "\r\n"


def write_sidecar(path, text: str, encoding: str = "utf-16") -> Path:
    """Write a sidecar: utf-16 -> UTF-16 LE with BOM (as the instrument does), else as named."""
    path = Path(path)
    data = (b"\xff\xfe" + text.encode("utf-16-le")) if encoding == "utf-16" else text.encode(encoding)
    path.write_bytes(data)
    return path


def write_hitachi(folder, stem: str, frame=None, vacuum: str = "50", raw_twin: bool = False,
                  band: int = 0, encoding: str = "utf-16", overrides: dict | None = None, seed: int = 0,
                  overlay: int = 0) -> dict:
    """Write <stem>.tif + <stem>.txt (and <stem>_raw.tif/.txt when raw_twin). Returns the paths.

    band = height of an opaque dark band (annotated image only); overlay = height of a translucent
    information overlay, drawn on both the annotated and the _raw image (as the instrument does).
    """
    import tifffile

    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    frame = content(seed=seed) if frame is None else frame
    ov = {"Vacuum": vacuum, **(overrides or {})}
    if band:
        shown = add_hitachi_band(frame, band)
    elif overlay:
        shown = add_hitachi_overlay(frame, overlay)
    else:
        shown = frame
    out = {"image": folder / f"{stem}.tif", "sidecar": folder / f"{stem}.txt"}
    tifffile.imwrite(out["image"], shown, photometric="minisblack", metadata=None)
    write_sidecar(out["sidecar"], sidecar_text(out["image"].name, ov), encoding)
    if raw_twin:
        raw = np.clip(frame.astype(np.int32) - 3, 0, 255).astype(frame.dtype)     # different pixels
        if overlay:
            raw = add_hitachi_overlay(raw, overlay)
        out["raw_image"] = folder / f"{stem}_raw.tif"
        out["raw_sidecar"] = folder / f"{stem}_raw.txt"
        tifffile.imwrite(out["raw_image"], raw, photometric="minisblack", metadata=None)
        ov_raw = {**ov, "ImgEnhance": "1,0,0", "EdgeEnhance": "1,0.50", "NoiseRejection": "1,10.00"}
        write_sidecar(out["raw_sidecar"], sidecar_text(out["raw_image"].name, ov_raw), encoding)
    return out


def flat_noise(sigma: float, rows=ROWS, cols=COLS, mean=120.0, seed=5) -> np.ndarray:
    """Smooth gradient plus white Gaussian noise of known sigma (uint16 so nothing clips)."""
    rng = np.random.default_rng(seed)
    y, x = np.mgrid[0:rows, 0:cols].astype(np.float64)
    img = mean * 10 + 0.5 * x + 0.3 * y + rng.normal(0, sigma, size=(rows, cols))
    return np.round(img).astype(np.uint16)


def striped(amplitude: float, rows=ROWS, cols=COLS, seed=9) -> np.ndarray:
    """content() plus a per-row offset of `amplitude` x a fixed random sequence (scan-line stripes)."""
    rng = np.random.default_rng(seed)
    off = rng.normal(0, 1, size=rows)[:, None] * amplitude
    base = content(rows, cols, seed=2, sigma=2.0).astype(np.float64)
    return np.clip(np.round(base + off), 0, 255).astype(np.uint8)


# ---------------------------------------------------------------------------------------------
# the standard synthetic source tree (quick start, pipeline tests)
# ---------------------------------------------------------------------------------------------
def build_tree(src) -> dict:
    """Write the standard synthetic source tree into the folder `src`; returns the paths written by name.

    Zeiss SmartSEM look-alikes: plain.tif, zone.tif (with a data zone), sub/copy_of_plain.tif (a byte-identical
    duplicate) and stack.tif (3 pages); Hitachi SU look-alikes with sidecars and _raw twins: vp_0001 (variable
    pressure, dark band) and hv_0002 (high vacuum); and three files that are not micrographs (a sidecar whose image
    is missing, a text file and a plain TIFF). Moved here unchanged from tests/emproc/sem/_helpers.py."""
    import tifffile
    src = Path(src)
    p = {}
    p["zeiss_plain"] = write_zeiss(src / "zeiss" / "plain.tif")
    p["zeiss_zone"] = write_zeiss(src / "zeiss" / "zone.tif", frame=add_smartsem_zone(content(seed=4), 200, 40))
    p["zeiss_copy"] = src / "zeiss" / "sub" / "copy_of_plain.tif"
    p["zeiss_copy"].parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(p["zeiss_plain"], p["zeiss_copy"])
    p["zeiss_stack"] = write_zeiss(src / "zeiss" / "stack.tif", pages=3)
    p["vp"] = write_hitachi(src / "hitachi", "vp_0001", raw_twin=True, band=30)
    p["hv"] = write_hitachi(src / "hitachi", "hv_0002", vacuum="", raw_twin=True, seed=7)
    (src / "hitachi" / "orphan.txt").write_bytes(b"\xff\xfe" + sidecar_text("missing.tif").encode("utf-16-le"))
    (src / "notes.txt").write_text("not a sidecar\n", encoding="utf-8")
    tifffile.imwrite(src / "other.tif", np.zeros((8, 8), np.uint8))
    return p


def write_config(path, sources, work_dir, **sections) -> Path:
    """A SEmProc YAML configuration with the given sources, work_dir and optional sections; returns its path."""
    import yaml
    data = {"sources": [str(s) for s in sources], "work_dir": str(work_dir), **sections}
    Path(path).write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return Path(path)
