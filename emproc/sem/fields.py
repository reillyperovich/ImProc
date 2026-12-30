# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
emproc.sem.fields -- normalise vendor metadata to the core fields of micrographs.csv.

Purpose
    One table row per micrograph with the same columns for every vendor (CORE_FIELDS, spec 5.1).
    Every value is copied from a vendor key and converted from the unit stored with it (Zeiss) or
    from the documented Hitachi unit (see emproc.sem.hitachi). Nothing is inferred: a value that
    is absent, empty, has an undocumented unit or an unreadable format is left blank and listed
    in missing_fields (absent | empty | unit_unknown:<key> | format_unknown:<key>). Fields a vendor
    never records are blank and listed in missing_fields.csv as not_recorded_by_vendor (not in the
    micrographs.csv column). The pixel size is never derived from the magnification.

    Conventional choices (documented in docs/emproc/sem/WORKFLOW.md):
      * Zeiss pixel size: "Image Pixel Size" (ap_image_pixel_size), else "Pixel Size" (ap_pixel_size);
        SmartSEM stores one pixel size, so pixel_size_y_nm = pixel_size_x_nm (square pixels).
        ap_pixel_size is defined for a 1024-pixel raster, so on a frame of another width the pixel size of
        the stored image is that value x 1024 / columns (changed after 1.1.0; 1.1.0 used the value as stored).
        The column pixel_size_scaling then reads "ap_pixel_size x 1024 / <columns>"; it is empty when the
        value is used as stored (ap_image_pixel_size, Hitachi PixelSize).
      * Zeiss "Serial No." holds the model and the serial number in one value, e.g.
        "<model> <model number>-<serial>". serial_raw keeps it verbatim. The serial number is NN-NN or ten digits
        (394 of 394 public SmartSEM headers of 40 instruments), so "Crossbeam 340-47-38" is a Crossbeam 340 with the serial
        number 47-38; up to 1.4.0 it was split at the LAST '-' into "Crossbeam 340-47" and "38". Any other value is
        still split there. A value without '-' leaves instrument blank (format_unknown:sv_serial_number) and serial =
        the whole value.
      * Zeiss landing_energy_kv only when "Beam deceleration" (dp_stage_bias_high) is On, or (since 1.5) "Tandem
        deceleration" (dp_tandem_deceleration). No public picture with either was found; without them the landing energy equals the
        accelerating voltage in 273 of 273 public headers. Cryo stage
        temperatures only when "Cryo stage fitted" is Yes (otherwise not_applicable).
      * Zeiss line/frame averaging counts are reported as stored. SmartSEM keeps both, but only the one of the
        noise_reduction_mode took effect; averaging_applied names it (since 1.5). In 312 public headers the frame time is that
        of the lines alone in the line and pixel modes, whatever the frame count is, and N times as long in the frame modes.
      * Zeiss dp_dwell_time (dwell_time_ns) is 100 ns or 50 ns in every public header, at scan speeds from 1 to 12, so it is not the time
        that the beam spends on a pixel. pixel_time_us is an upper limit of it (since 1.5; the line time contains the fly-back and, with dp_mains_sync, waiting for the mains, up to 53 % more in public pictures): line time / columns of the raster (all passes of a line together),
        times the frames in a frame mode, confirmed by the frame time; empty where the two are more than 10 % apart.
      * Zeiss ap_iprobe "200.0 nA" is no measured probe current (since 1.5): every picture of 10 of 25 instruments, 110 of 312 public headers, holds exactly this number, at 1 to
        20 kV and with every aperture, and instruments of one model have 240 pA with the same voltage and aperture when it is computed. The largest probe
        current in the data sheets of SUPRA and ULTRA is 20 or 100 nA. Why it is written is not known. probe_current_a is left blank (placeholder:ap_iprobe).
        So is a current below 1 pA (known issue 419): the manual of the Sigma series names 3 pA as the smallest one, and all 8 public pictures of one Sigma 300 hold 0.1 pA
        with a 60 um aperture.
      * Zeiss ap_actualkv 0 is the state after the high voltage was switched off, not that of the picture: blank (beam_off:ap_actualkv, since 1.5).
      * Zeiss ap_scanrotation keeps its angle when the scan rotation is off (dp_scan_rot; 23 of 312 public headers): blank then
        (not_applicable:dp_scan_rot, since 1.5).
      * Hitachi pixels are square (one PixelSize key): pixel_size_y_nm = pixel_size_x_nm.
      * Hitachi StagePositionT without a unit is kept in stage_tilt_stored (since 1.5), so that the methods text can name it.
      * Hitachi StagePositionX and Y of 0 with blank Z, T and R (a tabletop microscope without a motor stage), and a probe current of 0 are
        no values: blank (placeholder:<key>, since 1.5).
      * Hitachi Vacuum blank = high vacuum; a number = variable pressure, chamber_pressure_pa = it. Of a tabletop
        model (TM...) the word High, or a number below 6 Pa, is given as the setting that it is (since 1.5).
      * Hitachi StagePositionX/Y/Z numbers: TODO nm assumed (undocumented); StagePositionT/R,
        RasterRotation have no unit -> unit_unknown (raw value kept in metadata_long.csv).
      * Hitachi Date is MM/DD/YYYY: 11 of 16 public instruments have a day above 12 in the second place, and for a 12th the authors
        name the day (doi 10.5281/zenodo.24407607); three can be either. A first field above 12 is a format_unknown. One TM3000 writes DD-MM-YYYY (not read):
        tabletop microscopes follow the setting of Windows. Where one microscope has a first field above 12, its other dates
        that can be read in both orders are left blank, too (ambiguous:Date, since 1.5).
    Calibration cross-check: pixel size x columns (rows) against the stored field width (height);
    calibration_check = mismatch if they differ by more than the tolerance (configuration key
    catalog.calibration_tolerance, default CALIBRATION_TOLERANCE = 0.005 = 0.5 %; the value used is written
    to the column calibration_tolerance). The column calibration_basis names the second value. Where no field
    width and height are stored (since 1.4.1):
      * Zeiss: the fourth unnamed value of the tag (pixel size in metres on a 1024-pixel raster, full precision)
        x 1024 is the field width, or, without it, ap_pixel_size x 1024;
      * Hitachi: PixelSize x the columns of DataSize is the field width, and it must be 127 mm / Magnification
        (TM3000: 164 mm), the photograph width for which Hitachi defines the magnification. The pixel size is
        compared with it and never derived from it. The width was measured on public files of the models in
        HITACHI_PHOTO_WIDTH_OF_MODEL (since 1.4.1). For one of these, values that are more than HITACHI_CONTRADICTION
        (5 %) apart read mismatch. A smaller difference reads not_checked: the three TM3000 of the public files have
        162, 164 and 170 mm. For another model it is not known whether 127 mm is right: not_checked, too.
    A SmartSEM header may write "Image Pixel Size" with too few digits ("0.9 nm" for 0.918 nm). Where the size reads mismatch for that reason
    alone (unrounded_size), the fourth unnamed value is used, and checked against the field width like any size (since 1.5).
    A SmartSEM header without any name gives the fourth value, too, and reads not_checked (since 1.5).
    A frame whose columns differ from the raster that the header names (dp_image_store, DataSize) was cropped or
    resized after it was saved, so its pixel size reads mismatch. An ap_pixel_size in a header that names no raster
    is never ok (not_checked for 512, 1024, 2048, ... columns, no size for any other number). When none of these values exists the row reads
    not_checked, and the catalog step says so in a warning: a cross-check against the data bar would need the
    bar's label read from the pixels, which needs text recognition, a dependency the package does not have (TODO).
    What happens to a mismatch is decided by apply_calibration_policy() from the configuration key
    catalog.on_calibration_mismatch: by default the micrograph is treated as uncalibrated (no pixel size is passed
    on), because the two values in the file contradict each other and the software cannot know which one holds.
Inputs
    vendor ("zeiss" | "hitachi"), the reader's entries, image rows and columns
Outputs
    normalise(...) -> (values: dict field -> value, missing: list of (field, reason))
Parameters
    CALIBRATION_TOLERANCE = 0.005 (default of catalog.calibration_tolerance). In 816 readable public micrographs
        the values of a file that agree differ by at most 0.13 %, and those of the four refused files by 0.97 % or
        more (measured with emproc.sem.tools.calibration_agreement, 1.4.1): 0.5 % lies between the two groups.
    RASTER_OF_AP_PIXEL_SIZE = 1024 (columns of the raster for which SmartSEM defines ap_pixel_size). In 398
        public headers (frames of 512 to 3072 columns) the stored field width divided by the fourth unnamed value
        of the tag, which is the same size with more digits, is 1023.6 to 1024.4. One public micrograph has
        ap_pixel_size only (512 columns, 5.825 nm, field width 5.965 um: 11.65 nm after scaling agrees).
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import calendar
import math
import re

from emproc.sem import drawn_scale, units
from emproc.sem.zeiss import split_value

CALIBRATION_TOLERANCE = 0.005
RASTER_OF_AP_PIXEL_SIZE = 1024
UNNAMED_PIXEL_SIZE_KEY = "_unnamed_03"      # fourth unnamed line of the CZ_SEM tag: metres, 1024-pixel raster
UNNAMED_PIXEL_SIZE_AGAIN = "_unnamed_11"    # the same value once more
PIXEL_SIZE_RANGE_NM = (1e-3, 1e6)           # 1 pm to 1 mm; anything else is no pixel size of an SEM image
HITACHI_PHOTO_WIDTH_MM = 127.0              # width of the photograph for which Hitachi defines the magnification
TABLETOP_LEAST_PA = 6.0          # the least pressure that Hitachi names for the low-vacuum modes of the TM models; public TM4000 files hold "1", too
# InstructName -> the width measured in public files (127.0 mm within 0.06 %; TM3000: one instrument has 163.97 to 164.10 mm)
HITACHI_PHOTO_WIDTH_OF_MODEL = {"TM3000": 164.0, **dict.fromkeys(
    ("S-3400", "S-3600N", "S-4800", "SU-70", "SU3500", "SU3800", "SU6600", "SU8000", "SU8200", "SU8600", "TM4000"),
    HITACHI_PHOTO_WIDTH_MM)}
HITACHI_CONTRADICTION = 0.05                # PixelSize and Magnification of such a model further apart: mismatch
PHOTO_WIDTH = "mm / Magnification, the field width of a"   # in calibration_basis: the width follows from the magnification, and the file stores none
SMARTSEM_RASTER_STEP = 512                  # SmartSEM stores rasters of 512, 1024, 2048, 3072, 4096, ... columns
NO_SIZE_TEXT = {"absent": "the header holds none", "empty": "the header entry is empty",
                "out_of_range": "the header entry is zero, negative or not between 1 pm and 1 mm",
                "raster_unknown:ap_pixel_size": "ap_pixel_size is for a 1024-pixel raster, the header does not name the "
                "raster of this image, and its columns are not those of a SmartSEM raster: the image was cropped or resized"}

CORE_FIELDS = [
    "id", "vendor", "instrument", "serial", "software_version", "file", "sha256", "rows", "cols", "dtype",
    "date", "time", "pixel_size_x_nm", "pixel_size_y_nm", "field_width_um", "field_height_um",
    "magnification", "accelerating_voltage_kv", "landing_energy_kv", "working_distance_mm", "detector",
    "detector_b", "mixing", "vacuum_mode", "chamber_pressure_pa", "probe_current_a", "dwell_time_ns",
    "line_averaging", "frame_averaging", "noise_reduction_mode", "scan_rotation_deg", "stage_x_mm",
    "stage_y_mm", "stage_z_mm", "stage_tilt_deg", "stage_rotation_deg", "cryo_stage_fitted",
    "cryo_stage_set_c", "cryo_stage_actual_c", "user_text", "sample_id", "operator_text",
    "databar_present", "databar_first_row", "databar_rows", "valid_rows", "twin_of", "duplicate_of",
    "missing_fields",
]
# Columns added after the specification's core fields (documented in WORKFLOW.md).
EXTRA_FIELDS = [
    "serial_raw", "pixel_sha256", "source_index", "relpath", "folder", "n_vendor_keys", "metadata_parser",
    "metadata_encoding", "pixel_size_source_key", "calibration_check", "calibration_rel_diff",
    "pixel_size_header_nm", "pixel_size_field_width_nm", "calibration_decision",
    "status", "message", "calibration_tolerance", "pixel_size_scaling",
    "calibration_basis", "source_format", "drawn_scale_px", "drawn_scale_um", "drawn_scale_check",
    "sidecar_file", "sidecar_sha256", "tilt_correction", "tilt_correction_deg",
    "averaging_applied", "pixel_time_us", "stage_tilt_stored", "beam_deceleration",
]
MICROGRAPH_COLUMNS = CORE_FIELDS + EXTRA_FIELDS

# The metadata fields that come from vendor keys (all CORE_FIELDS except file/geometry/catalog ones).
METADATA_FIELDS = [
    "instrument", "serial", "software_version", "date", "time", "pixel_size_x_nm", "pixel_size_y_nm",
    "field_width_um", "field_height_um", "magnification", "accelerating_voltage_kv", "landing_energy_kv",
    "working_distance_mm", "detector", "detector_b", "mixing", "vacuum_mode", "chamber_pressure_pa",
    "probe_current_a", "dwell_time_ns", "line_averaging", "frame_averaging", "noise_reduction_mode",
    "scan_rotation_deg", "stage_x_mm", "stage_y_mm", "stage_z_mm", "stage_tilt_deg", "stage_rotation_deg",
    "cryo_stage_fitted", "cryo_stage_set_c", "cryo_stage_actual_c", "user_text", "sample_id",
    "operator_text", "tilt_correction", "tilt_correction_deg",
]

# field -> (key or keys tried in order, kind, quantity, target unit). kind: number | text | bool | count
ZEISS_MAP: dict[str, tuple] = {
    "software_version": ("sv_version", "text"),
    "pixel_size_x_nm": (("ap_image_pixel_size", "ap_pixel_size"), "number", "length", "nm"),
    "field_width_um": ("ap_width", "number", "length", "um"),
    "field_height_um": ("ap_height", "number", "length", "um"),
    "magnification": ("ap_mag", "number", "magnification", "X"),
    "accelerating_voltage_kv": ("ap_actualkv", "number", "voltage", "kV"),
    "working_distance_mm": ("ap_wd", "number", "length", "mm"),
    "detector": ("dp_detector_channel", "text"),
    "detector_b": ("dp_implied_detector", "text"),
    "mixing": ("dp_mixing", "bool"),
    "vacuum_mode": ("dp_vac_mode", "text"),
    "chamber_pressure_pa": ("ap_chamber_pressure", "number", "pressure", "Pa"),
    "probe_current_a": ("ap_iprobe", "number", "current", "A"),
    "dwell_time_ns": ("dp_dwell_time", "number", "time", "ns"),
    "line_averaging": ("ap_line_average_count", "count"),
    "frame_averaging": ("ap_frame_average_count", "count"),
    "noise_reduction_mode": ("dp_noise_reduction", "text"),
    "scan_rotation_deg": ("ap_scanrotation", "number", "angle", "deg"),
    "stage_x_mm": ("ap_stage_at_x", "number", "length", "mm"),
    "stage_y_mm": ("ap_stage_at_y", "number", "length", "mm"),
    "stage_z_mm": ("ap_stage_at_z", "number", "length", "mm"),
    "stage_tilt_deg": ("ap_stage_at_t", "number", "angle", "deg"),
    "stage_rotation_deg": ("ap_stage_at_r", "number", "angle", "deg"),
    "cryo_stage_fitted": ("dp_cryo_stage_fitted", "bool"),
    "cryo_stage_set_c": ("ap_cryo_stage_set_t", "number", "temperature", "C"),
    "cryo_stage_actual_c": ("ap_cryo_stage_actual_t", "number", "temperature", "C"),
    "user_text": ("sv_user_text", "text"),
    "sample_id": ("sv_sample_id", "text"),
    "operator_text": ("sv_operator", "text"),
    "tilt_correction": ("dp_tilt_correction", "bool"),
    "tilt_correction_deg": ("ap_tilt_angle", "number", "angle", "deg"),        # filled in too when the correction is off
}
ZEISS_SERIAL = re.compile(r"(.*\S)\s*-\s*(\d\d-\d\d|\d{10})")      # the two forms of the serial number in SmartSEM files
ZEISS_SPECIAL = {"instrument": "sv_serial_number", "serial": "sv_serial_number", "date": "ap_date",
                 "time": "ap_time", "landing_energy_kv": "ap_landing_energy"}

# Hitachi: field -> (key, kind, quantity, target unit, documented unit for number-only values or None)
HITACHI_MAP: dict[str, tuple] = {
    "instrument": ("InstructName", "text"),
    "serial": ("SerialNumber", "text"),
    "software_version": ("SemVersion", "text"),
    "pixel_size_x_nm": ("PixelSize", "number", "length", "nm", "nm"),
    "field_width_um": ("FOV", "number", "length", "um", None),
    "magnification": ("Magnification", "number", "magnification", "X", "X"),
    "accelerating_voltage_kv": ("AcceleratingVoltage", "number", "voltage", "kV", None),
    "working_distance_mm": ("WorkingDistance", "number", "length", "mm", None),
    "detector": ("SignalName", "text"),
    "detector_b": ("SubSignalName", "text"),
    "probe_current_a": ("ProbeCurrent", "number", "current", "A", None),
    "dwell_time_ns": ("DwellTime", "number", "time", "ns", None),
    "scan_rotation_deg": ("RasterRotation", "number", "angle", "deg", None),
    "stage_x_mm": ("StagePositionX", "number", "length", "mm", "nm"),      # TODO nm assumed
    "stage_y_mm": ("StagePositionY", "number", "length", "mm", "nm"),      # TODO nm assumed
    "stage_z_mm": ("StagePositionZ", "number", "length", "mm", "nm"),      # TODO nm assumed
    "stage_tilt_deg": ("StagePositionT", "number", "angle", "deg", None),
    "stage_rotation_deg": ("StagePositionR", "number", "angle", "deg", None),
    "user_text": ("Comment", "text"),
    "sample_id": ("SampleName", "text"),
    "operator_text": ("UserName", "text"),
}
HITACHI_NOT_RECORDED = ["field_height_um", "landing_energy_kv", "mixing", "line_averaging", "frame_averaging",
                        "noise_reduction_mode", "cryo_stage_fitted", "cryo_stage_set_c", "cryo_stage_actual_c",
                        "tilt_correction", "tilt_correction_deg"]

_MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep",
                                       "oct", "nov", "dec"], start=1)}
# SmartSEM writes the month in the language of its user interface. "Mai", "M\u00e4r", "Avr", "Juin" and "Mars" are in public files, the
# others of the two languages follow from them. "Jui" alone is not known: it can be June or July (known issue 425).
_MONTHS_LONG = {"m\u00e4r": 3, "mrz": 3, "mai": 5, "okt": 10, "dez": 12,                                            # German
                "f\u00e9v": 2, "fev": 2, "avr": 4, "juin": 6, "juil": 7, "ao\u00fb": 8, "aou": 8, "d\u00e9c": 12}      # French
LEAST_PROBE_CURRENT_A = 1e-12                           # Zeiss: less than this was not measured (0.1 pA): see the module header
NO_PROBE_CURRENT_A = 2e-7                                # "200.0 nA" of SmartSEM: see the module header
_TRUE = {"on", "yes", "true", "ein", "ja", "oui"}               # SmartSEM writes them in the language of its user interface
_FALSE = {"off", "no", "false", "aus", "nein", "non"}


def _seconds(text: str | None) -> float | None:
    """A time of SmartSEM ("23.65 ms", "36.4 Secs", "1.2  Mins", German "19.7 Sek.") in seconds, or None."""
    number, unit = split_value(text or "")
    factor = {"ns": 1e-9, "µs": 1e-6, "us": 1e-6, "ms": 1e-3, "s": 1.0, "sec": 1.0, "secs": 1.0, "sek": 1.0, "min": 60.0, "mins": 60.0,
              "hr": 3600.0, "hrs": 3600.0, "hour": 3600.0, "hours": 3600.0}.get((unit or "").strip().rstrip(".").lower())
    return float(number) * factor if number is not None and factor else None


def scan_facts(values_by_key: dict[str, str], line_count, frame_count, raster) -> tuple[str | None, float | None]:
    """(averaging that took effect: "line 12", "frame 50", "none" or None; time in us that the beam spent on a pixel in all passes) of a
    SmartSEM header. See "Conventional choices" in the module header for the evidence."""
    mode = (values_by_key.get("dp_noise_reduction") or "").strip().lower()
    kind = next((k for k in ("line", "frame", "pixel") if mode.startswith(k)), None)
    count = {"line": line_count, "frame": frame_count}.get(kind)
    if mode.startswith("frame int") and "busy" in mode:     # saved before the frames were complete: ap_frame_int_count (1, 13, 155) is 0 once they are
        return None, None
    applied = "none" if kind == "pixel" else f"{kind} {count}" if kind and count else None
    if not raster or applied is None:
        return applied, None
    cols, rows = raster
    passes = count if kind == "frame" else 1
    line, frame = _seconds(values_by_key.get("ap_line_time")), _seconds(values_by_key.get("ap_frame_time"))
    if line and frame and abs(line * rows * passes / frame - 1) > 0.1:         # the two readings contradict each other
        return applied, None
    if any(values_by_key.get(k) and not t for k, t in (("ap_line_time", line), ("ap_frame_time", frame))):
        return applied, None                                                    # a time in an unknown unit: the check was not made
    if frame and not line:                                  # "1.9 Mins" can be 1.95: the time is given as an upper limit (known issue 493)
        printed = re.match(r"\s*\d+(?:[.,](\d+))?", values_by_key["ap_frame_time"])
        value = float(split_value(values_by_key["ap_frame_time"])[0])
        frame *= 1 + 0.5 * 10.0 ** -len(printed[1] or "") / value if printed and value else 1
    total = line * passes / cols if line else frame / (cols * rows) if frame else None
    return applied, total * 1e6 if total else None


def _bool(text: str) -> bool | None:
    t = text.strip().lower()
    return True if t in _TRUE else False if t in _FALSE else None


def _convert_number(raw: str, key: str, quantity: str, target: str, default_unit: str | None,
                    missing: list) -> float | None:
    """Number of `raw` in `target`; records unit_unknown / format_unknown in `missing`."""
    number, unit = split_value(raw)
    if number is None:
        missing.append(f"format_unknown:{key}")
        return None
    if not unit:
        if default_unit is None:
            missing.append(f"unit_unknown:{key}")
            return None
        unit = default_unit
    try:
        return units.convert(number, unit, quantity, target)
    except units.UnknownUnit:
        missing.append(f"unit_unknown:{key}")
        return None


def _apply_map(fmap: dict, values_by_key: dict[str, str], vendor: str, out: dict, missing_codes: dict) -> None:
    """Fill `out` for every field of `fmap`; missing_codes[field] = reason code."""
    for field, spec in fmap.items():
        keys = spec[0] if isinstance(spec[0], tuple) else (spec[0],)
        kind = spec[1]
        key = next((k for k in keys if k in values_by_key), None)
        if key is None:
            missing_codes[field] = "absent"
            continue
        raw = values_by_key[key].strip()
        if field == "pixel_size_x_nm":
            out["pixel_size_source_key"] = key
        if raw == "":
            missing_codes[field] = "empty"
            continue
        codes: list[str] = []
        if kind == "text":
            out[field] = raw
        elif kind == "bool":
            b = _bool(raw)
            if b is None:
                codes.append(f"format_unknown:{key}")
            out[field] = b
        elif kind == "count":
            if re.fullmatch(r"[-+]?\d+", raw):
                out[field] = int(raw)
            else:
                codes.append(f"format_unknown:{key}")
        else:
            quantity, target = spec[2], spec[3]
            default = spec[4] if vendor == "hitachi" else None
            out[field] = _convert_number(raw, key, quantity, target, default, codes)
        if codes:
            missing_codes[field] = codes[0]
            out[field] = None


def _zeiss_date(raw: str) -> str | None:
    m = re.fullmatch(r"(\d{1,2})\s+([^\W\d_]{3,})\.?\s+(\d{4})", raw.strip())
    if not m:
        return None
    name = m.group(2).lower()
    month = _MONTHS.get(name[:3]) or _MONTHS_LONG.get(name[:3]) or _MONTHS_LONG.get(name[:4])
    day, year = int(m.group(1)), int(m.group(3))
    if not month or not 1 <= year <= 9999 or not 1 <= day <= calendar.monthrange(year, month)[1]:       # "45 Mai 2020" is no day
        return None
    return f"{year:04d}-{month:02d}-{day:02d}"


def _hitachi_date(raw: str) -> str | None:
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", raw.strip())
    if not m:
        return None
    month, day, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if not (1 <= month <= 12 and 1 <= year <= 9999 and 1 <= day <= calendar.monthrange(year, month)[1]):
        return None
    return f"{year:04d}-{month:02d}-{day:02d}"


def _time(raw: str) -> str | None:
    m = re.fullmatch(r"(\d{1,2}):(\d{2}):(\d{2})", raw.strip())
    return f"{int(m.group(1)):02d}:{m.group(2)}:{m.group(3)}" if m else None


def _special(field: str, key: str, values_by_key: dict, parse, out: dict, missing_codes: dict) -> None:
    """Fields parsed by a dedicated function (date, time)."""
    if key not in values_by_key:
        missing_codes[field] = "absent"
        return
    raw = values_by_key[key].strip()
    if not raw:
        missing_codes[field] = "empty"
        return
    v = parse(raw)
    if v is None:
        missing_codes[field] = f"format_unknown:{key}"
    out[field] = v


def stored_raster(vendor: str, values_by_key: dict[str, str]) -> tuple[int, int] | None:
    """(columns, rows) of the raster that the header names (Zeiss dp_image_store "1024 * 768", Hitachi DataSize
    "1280x960"), or None when it names none."""
    text = values_by_key.get("dp_image_store" if vendor == "zeiss" else "DataSize") or ""
    m = re.fullmatch(r"\s*(\d+)\s*[*xX]\s*(\d+)\s*", text)
    return (int(m.group(1)), int(m.group(2))) if m and int(m.group(1)) and int(m.group(2)) else None


def second_field_width_um(vendor: str, values_by_key: dict[str, str], px: float | None, raster_cols: int | None,
                          cols: int, tolerance: float) -> tuple[float | None, str]:
    """(field width in um, words for it) from the second value of a header that stores no field width; (None, reason)
    when there is none. See "Calibration cross-check" in the module header."""
    if vendor == "zeiss":
        number, unit = split_value(values_by_key.get(UNNAMED_PIXEL_SIZE_KEY) or "")
        metres = float(units.to_decimal(number)) if number is not None and not unit else 0.0
        if metres > 0:
            return metres * RASTER_OF_AP_PIXEL_SIZE * 1e6, "fourth unnamed value of the tag x 1024"
        number, unit = split_value(values_by_key.get("ap_pixel_size") or "")
        try:
            nm = units.convert(number, unit, "length", "nm") if number is not None else 0.0
        except units.UnknownUnit:
            nm = 0.0
        if nm > 0 and values_by_key.get("ap_image_pixel_size") is not None:
            return nm * RASTER_OF_AP_PIXEL_SIZE / 1000.0, "ap_pixel_size x 1024"
        if raster_cols and raster_cols != cols and px is not None:         # cropped or resized, as for Hitachi below
            return px * raster_cols / 1000.0, "pixel size x columns of the Store resolution"
        return None, "no field width in the header"
    if not raster_cols or px is None:
        return None, "no readable FOV and no DataSize in the sidecar"
    width = px * raster_cols / 1000.0
    number, unit = split_value(values_by_key.get("Magnification") or "")
    try:
        mag = units.convert(number, unit or "X", "magnification", "X") if number is not None else 0.0
    except units.UnknownUnit:
        mag = 0.0
    model = (values_by_key.get("InstructName") or "").strip()
    photo_mm = HITACHI_PHOTO_WIDTH_OF_MODEL.get(model, HITACHI_PHOTO_WIDTH_MM)
    photo = photo_mm * 1000.0 / mag if mag > 0 else None
    if photo and abs(width - photo) / photo <= tolerance:
        # The width of the magnification, so that calibration_rel_diff is the real difference (up to 1.4.1 the size was compared
        # with itself: 0). Of a frame that was cropped or resized it is the width of PixelSize x DataSize: that is a mismatch, and
        # no size is taken from a magnification (apply_calibration_policy).
        return photo if raster_cols == cols else width, f"PixelSize x DataSize = {photo_mm:g} mm / Magnification"
    if raster_cols != cols:                        # cropped or resized: a mismatch, whatever the magnification says
        return width, "PixelSize x DataSize"
    if photo and model in HITACHI_PHOTO_WIDTH_OF_MODEL and abs(width - photo) / photo > max(HITACHI_CONTRADICTION, tolerance):
        return photo, f"{photo_mm:g} {PHOTO_WIDTH} {model}"
    said = (values_by_key.get("Magnification") or "").strip()
    return None, ("no readable FOV in the sidecar, and " + (f"the Magnification {said!r} cannot be read" if said and number is None or mag == 0 and unit
                                                            else "no readable Magnification") if photo is None else
                  f"no readable FOV in the sidecar, and PixelSize x DataSize is {width / photo:.4g} times {photo_mm:g} mm / Magnification"
                  + ("" if model in HITACHI_PHOTO_WIDTH_OF_MODEL else f", a rule not tested for the model {model or '(not named)'}"))


def decimal_comma(values_by_key: dict[str, str]) -> str | None:
    """PixelSize of a Hitachi sidecar such as "16,60" with a point, or None. The software writes the comma of the computer's language. It could
    also part thousands, so it is read as a decimal sign only where the magnification of a model whose photograph width was measured gives the
    same size within HITACHI_CONTRADICTION; read the other way, the size would be 10 to 1000 times another one."""
    raw, raster = (values_by_key.get("PixelSize") or "").strip(), stored_raster("hitachi", values_by_key)
    photo_mm = HITACHI_PHOTO_WIDTH_OF_MODEL.get((values_by_key.get("InstructName") or "").strip())
    mag = (values_by_key.get("Magnification") or "").strip()
    if not re.fullmatch(r"\d+,\d+", raw) or not raster or not photo_mm or not re.fullmatch(r"\d+(\.\d+)?", mag) or not float(mag):
        return None
    size, expected = raw.replace(",", "."), photo_mm * 1e6 / float(mag) / raster[0]
    return size if abs(float(size) - expected) <= HITACHI_CONTRADICTION * expected else None


def smartsem_fourth_value(values_by_key: dict[str, str]) -> float | None:
    """The fourth unnamed value of the tag in nm (pixel size on a 1024-pixel raster, 7 digits), or None. SmartSEM writes it a second time as the
    twelfth value; without this repetition the lines are not those of the known layout."""
    first, second = (split_value(values_by_key.get(k) or "") for k in (UNNAMED_PIXEL_SIZE_KEY, UNNAMED_PIXEL_SIZE_AGAIN))
    if first[0] is None or first != second or first[1]:
        return None
    nm = float(units.to_decimal(first[0])) * 1e9
    return nm if PIXEL_SIZE_RANGE_NM[0] <= nm <= PIXEL_SIZE_RANGE_NM[1] else None


def unrounded_size(values_by_key: dict[str, str], px: float, cols: int, rows: int, width_um: float | None, height_um: float | None,
                   tolerance: float) -> float | None:
    """The size in nm with all its digits where ap_image_pixel_size is it with too few ("0.9 nm" for 0.918 nm), else None. Both must hold: the
    fourth unnamed value for the stored raster lies within half of the last digit written, and it agrees with the stored field width
    (and height, where there is one) within the tolerance."""
    fourth = smartsem_fourth_value(values_by_key)
    number, unit = split_value(values_by_key.get("ap_image_pixel_size") or "")
    if fourth is None or number is None or not width_um or re.search("[eE]", number):
        return None
    fine = fourth * RASTER_OF_AP_PIXEL_SIZE / cols
    half_digit = units.convert("0.5", unit, "length", "nm") * 10.0 ** -len(number.partition(".")[2])
    near = [abs(fine * n / 1000.0 - um) / um <= tolerance for n, um in ((cols, width_um), (rows, height_um)) if um]
    return fine if all(near) and abs(fine - px) <= half_digit * (1 + 1e-6) else None


def normalise(vendor: str, values_by_key: dict[str, str], rows: int, cols: int,
              tolerance: float = CALIBRATION_TOLERANCE) -> tuple[dict, list[tuple[str, str]]]:
    """Normalised metadata fields of one micrograph.

    values_by_key: vendor key -> raw value text (Zeiss: lower-case keys, value text as written incl.
    unit; Hitachi: keys as written). tolerance: relative difference above which the calibration
    cross-check reads mismatch (catalog.calibration_tolerance). Returns (values, missing) where
    missing is a sorted list of (field, reason) with reason absent | empty | unit_unknown:<key> |
    format_unknown:<key> | ambiguous:<key> | not_recorded_by_vendor | not_applicable:<why>.
    """
    out: dict = {f: None for f in METADATA_FIELDS}
    out["pixel_size_source_key"] = None
    out["pixel_size_scaling"] = None
    out["calibration_basis"] = None
    out["serial_raw"] = None
    codes: dict[str, str] = {}
    if vendor == "zeiss":
        _apply_map(ZEISS_MAP, values_by_key, vendor, out, codes)
        sn = values_by_key.get("sv_serial_number")
        if sn is None:
            codes["instrument"] = codes["serial"] = "absent"
        elif not sn.strip():
            codes["instrument"] = codes["serial"] = "empty"
        else:
            raw = sn.strip()
            out["serial_raw"] = raw
            known = ZEISS_SERIAL.fullmatch(raw)
            model, sep, serial = (known[1], "-", known[2]) if known else raw.rpartition("-")
            if sep and model.strip() and serial.strip():
                out["instrument"], out["serial"] = model.strip(), serial.strip()
            else:
                out["serial"] = raw
                codes["instrument"] = "format_unknown:sv_serial_number"
        model = (values_by_key.get("dp_sem") or "").strip()
        if out["instrument"] is None and model:             # the serial number is blank or without a model, and the header names the model
            out["instrument"] = model                       # a second time (since 1.5, known issue 424)
            codes.pop("instrument", None)
        _special("date", "ap_date", values_by_key, _zeiss_date, out, codes)
        _special("time", "ap_time", values_by_key, _time, out, codes)
        decel = _bool(values_by_key.get("dp_stage_bias_high", ""))
        decel = True if _bool(values_by_key.get("dp_tandem_deceleration", "")) else decel      # a second switch of newer microscopes (since 1.5)
        out["beam_deceleration"] = True if decel else None
        if decel:
            le = values_by_key.get("ap_landing_energy")
            if le is None or not le.strip():
                codes["landing_energy_kv"] = "absent" if le is None else "empty"
            else:
                c: list[str] = []
                out["landing_energy_kv"] = _convert_number(le, "ap_landing_energy", "voltage", "kV", None, c)
                if c:
                    codes["landing_energy_kv"] = c[0]
        else:
            codes["landing_energy_kv"] = ("not_applicable:beam_deceleration_off" if decel is False
                                          else "format_unknown:dp_stage_bias_high"
                                          if "dp_stage_bias_high" in values_by_key else "absent")
        if out.get("cryo_stage_fitted") is not True:
            for f in ("cryo_stage_set_c", "cryo_stage_actual_c"):
                out[f] = None
                codes[f] = "not_applicable:cryo_stage_not_fitted"
    elif vendor == "hitachi":
        with_point = decimal_comma(values_by_key)
        if with_point:
            values_by_key = {**values_by_key, "PixelSize": with_point}
        _apply_map(HITACHI_MAP, values_by_key, vendor, out, codes)
        if with_point:
            out["pixel_size_source_key"] = "PixelSize (decimal comma)"
        out["serial_raw"] = values_by_key.get("SerialNumber", "").strip() or None
        _special("date", "Date", values_by_key, _hitachi_date, out, codes)
        _special("time", "Time", values_by_key, _time, out, codes)
        vac = values_by_key.get("Vacuum")
        if vac is None:
            codes["vacuum_mode"] = codes["chamber_pressure_pa"] = "absent"
        elif not vac.strip() and _tabletop(values_by_key):          # no public file has this; a high vacuum would be a guess (known issue 508)
            codes["vacuum_mode"] = codes["chamber_pressure_pa"] = "ambiguous:Vacuum"
        elif not vac.strip():
            out["vacuum_mode"] = "high vacuum"
            codes["chamber_pressure_pa"] = "not_applicable:high_vacuum"
        elif _tabletop(values_by_key) and (vac.strip().lower() == "high" or str(split_value(vac)[1] or "Pa").lower() == "pa" and 0 <= float(split_value(vac)[0] or -1) < TABLETOP_LEAST_PA):
            # known issue 508: these models have modes and no high vacuum, so the word, or a number that is no pressure of theirs, is given as it is
            out["vacuum_mode"] = f"setting {vac.strip()} (pressure not recorded)"
            codes["chamber_pressure_pa"] = "ambiguous:Vacuum"
        elif vac.strip().lower() in ("high", "low"):        # some models write a word and no pressure (since 1.5, known issue 493)
            out["vacuum_mode"] = f"{vac.strip().lower()} vacuum"
            codes["chamber_pressure_pa"] = "not_applicable:high_vacuum" if vac.strip().lower() == "high" else "not_recorded_by_vendor"
        else:
            c = []
            out["chamber_pressure_pa"] = _convert_number(vac, "Vacuum", "pressure", "Pa", "Pa", c)
            if c:
                codes["chamber_pressure_pa"] = c[0]
                codes["vacuum_mode"] = c[0]
            else:
                out["vacuum_mode"] = "variable pressure"
        for f in HITACHI_NOT_RECORDED:
            out[f] = None
            codes[f] = "not_recorded_by_vendor"
    else:
        raise ValueError(f"unknown vendor {vendor!r}")

    # A length of zero or below is none, and neither is a pixel outside 1 pm to 1 mm ("2.23 m" for a lost micro sign):
    # up to 1.4.0 such pixel sizes reached the OME-XML, and a negative field width agreed with every pixel size.
    for f, (least, most) in (("pixel_size_x_nm", PIXEL_SIZE_RANGE_NM), ("field_width_um", (0.0, math.inf)),
                             ("field_height_um", (0.0, math.inf))):
        if out.get(f) is not None and not (0 < out[f] < math.inf and least <= out[f] <= most):
            out[f] = None
            codes[f] = "out_of_range"
    raster = stored_raster(vendor, values_by_key)
    raster_cols = raster[0] if raster else None
    # SmartSEM defines ap_pixel_size for a 1024-pixel raster: the pixel of the stored image is that value
    # x 1024 / columns (e.g. 5.825 nm on a 512-column frame = 11.65 nm). ap_image_pixel_size is per stored pixel.
    # The columns are those of the raster that the header names (dp_image_store), where it names one: scaled with the
    # columns of a frame that was cropped later, the size would follow the crop and agree with the field width.
    # Without a named raster the frame is taken as the whole raster, if it can be one, and the size never reads ok:
    # scaled in this way it agrees with the field width of any frame.
    assumed_raster = False
    if (vendor == "zeiss" and out["pixel_size_source_key"] == "ap_pixel_size" and out["pixel_size_x_nm"] is not None
            and cols):
        n = raster_cols or cols
        assumed_raster = not raster_cols
        if assumed_raster and cols % SMARTSEM_RASTER_STEP:
            out["pixel_size_x_nm"] = None
            codes["pixel_size_x_nm"] = "raster_unknown:ap_pixel_size"
        else:
            out["pixel_size_x_nm"] = out["pixel_size_x_nm"] * RASTER_OF_AP_PIXEL_SIZE / n
            out["pixel_size_scaling"] = f"ap_pixel_size x {RASTER_OF_AP_PIXEL_SIZE} / {n}"
    nameless, rounded = False, ""
    if vendor == "zeiss" and cols:
        if out["pixel_size_source_key"] is None and all(k.startswith("_unnamed_") for k in values_by_key):
            # A header of unnamed values only (since 1.5; up to 1.4.1 such a picture had no size). Nothing in it can confirm the value.
            fourth = smartsem_fourth_value(values_by_key)
            if fourth is not None and cols % SMARTSEM_RASTER_STEP == 0:
                nameless = True
                out["pixel_size_x_nm"], out["pixel_size_source_key"] = fourth * RASTER_OF_AP_PIXEL_SIZE / cols, UNNAMED_PIXEL_SIZE_KEY
                out["pixel_size_scaling"] = f"{UNNAMED_PIXEL_SIZE_KEY} x {RASTER_OF_AP_PIXEL_SIZE} / {cols}"
                codes.pop("pixel_size_x_nm", None)
        elif out["pixel_size_source_key"] == "ap_image_pixel_size" and out["pixel_size_x_nm"] is not None and raster_cols == cols:
            px, width, height = out["pixel_size_x_nm"], out.get("field_width_um"), out.get("field_height_um")
            if width and abs(px * cols / 1000.0 - width) / width > tolerance:
                fine = unrounded_size(values_by_key, px, cols, rows, width, height, tolerance)
                if fine is not None:
                    out["pixel_size_x_nm"], out["pixel_size_source_key"] = fine, UNNAMED_PIXEL_SIZE_KEY
                    out["pixel_size_scaling"] = f"{UNNAMED_PIXEL_SIZE_KEY} x {RASTER_OF_AP_PIXEL_SIZE} / {cols}"
                    rounded = (f"; the size is the fourth unnamed value of the tag, of which ap_image_pixel_size "
                               f"({values_by_key['ap_image_pixel_size'].strip()}) is the same with fewer digits")
    # Square pixels: both vendors store one pixel size.
    out["pixel_size_y_nm"] = out["pixel_size_x_nm"]
    if out["pixel_size_x_nm"] is None:
        codes["pixel_size_y_nm"] = codes.get("pixel_size_x_nm", "absent")
    # Calibration cross-check against the stored field width / height, or the second value of the header.
    px = out["pixel_size_x_nm"]
    width, height = out.get("field_width_um"), out.get("field_height_um")
    basis = " and ".join(t for t, v in (("stored field width", width), ("stored field height", height)) if v) + rounded
    if not basis:
        width, basis = second_field_width_um(vendor, values_by_key, px, raster_cols, cols, tolerance)
    diffs = []
    if px is not None and width and cols:
        diffs.append(abs(px * cols / 1000.0 - width) / width)
    if px is not None and height and rows:
        diffs.append(abs(px * rows / 1000.0 - height) / height)
    if diffs and not width and raster_cols and cols and abs(cols / raster_cols - 1) > tolerance:
        diffs.append(abs(cols / raster_cols - 1))            # a stored height says nothing about columns that were cut off or squeezed
        basis += f"; the header names {raster_cols} columns and the image has {cols}"
    out["calibration_tolerance"] = tolerance
    if nameless:
        out["calibration_rel_diff"], out["calibration_check"] = None, "not_checked"
        width, basis = None, ("the header holds values without names; the size is its fourth value, which SmartSEM defines for 1024 columns, "
                              f"and {cols} columns are taken as the whole raster")
    elif diffs:
        out["calibration_rel_diff"] = max(diffs)
        out["calibration_check"] = "mismatch" if max(diffs) > tolerance else "ok"
        if assumed_raster and out["calibration_check"] == "ok":
            out["calibration_check"] = "not_checked"
            basis = (f"the header does not name the raster (no Store resolution), so {cols} columns are taken as the whole "
                     "raster; a copy that was cropped or resized would look the same")
        elif (out["calibration_check"] == "ok" and not height and raster_cols == cols and rows
              and abs(raster[1] / rows - 1) > tolerance):
            out["calibration_check"] = "not_checked"
            basis = (f"the header names {raster[1]} rows and the image has {rows}: rows were cut off, or the image was squeezed, "
                     "and then the size holds for X only")
    else:
        # TODO: no second value. A cross-check against the data bar would need the bar's label (e.g. "1 um") read
        # from the pixels; that needs text recognition, which is not a dependency.
        out["calibration_rel_diff"] = None
        out["calibration_check"] = "not_checked"
    # A FIB-SEM stores the pixel sizes of both beams in every file. No public file made with the ion beam was found, so it is
    # not known whether ap_image_pixel_size, or the field width, holds for one: such an image is never "ok".
    beam = (values_by_key.get("dp_fib_imaging") or "").strip() if vendor == "zeiss" else ""
    if beam and beam.upper() != "SEM":
        ion = (f"{ION_IMAGE} (FIB Imaging = {beam}), and it is not known whether the pixel size and the field width of the header "
               "hold for such an image" + ("; the header has another pixel size for that beam, ap_fib_pixel_size"
                                           if values_by_key.get("ap_fib_pixel_size") else ""))
        basis = ion if out["calibration_check"] == "ok" or not basis else f"{basis}; {ion}"
        out["calibration_check"] = "not_checked" if out["calibration_check"] == "ok" else out["calibration_check"]
    code = codes.get("pixel_size_x_nm", "absent")
    out["calibration_basis"] = basis if px is not None else NO_SIZE_TEXT.get(
        code, f"the header entry {code.split(':')[1]} is no number that can be read, for example one with a decimal comma"
        if code.startswith("format_unknown:") else f"pixel size {code}")
    # Both candidate values are kept, whatever is decided: the value of the header key, and the value that the
    # field width (or, without it, the field height) implies for the stored raster.
    out["pixel_size_header_nm"] = px
    if width and cols:
        out["pixel_size_field_width_nm"] = width * 1000.0 / cols
    elif height and rows:
        out["pixel_size_field_width_nm"] = height * 1000.0 / rows
    else:
        out["pixel_size_field_width_nm"] = None
    out["calibration_decision"] = "vendor" if px is not None else "missing"
    out["averaging_applied"] = out["pixel_time_us"] = out["stage_tilt_stored"] = None
    if out.get("probe_current_a") == 0:                     # no picture is made without a current: the value was not filled in
        out["probe_current_a"] = None
        codes["probe_current_a"] = f"placeholder:{'ap_iprobe' if vendor == 'zeiss' else 'ProbeCurrent'}"
    if vendor == "hitachi":
        tilt = split_value(values_by_key.get("TiltCompensation") or "")[0]              # newer models; 0 in every public file
        if tilt is not None and float(tilt):                # a switch, an angle or a mode: no public file shows it
            codes["tilt_correction"] = codes["tilt_correction_deg"] = "ambiguous:TiltCompensation"
        elif tilt is not None:
            out["tilt_correction"] = False
            codes.pop("tilt_correction", None)
            codes["tilt_correction_deg"] = "not_applicable:tilt_correction_off"
        slowed, unread = values_by_key.get("DecelerationVoltage") or "", []                # in the text files of most models
        volts = _convert_number(slowed, "DecelerationVoltage", "voltage", "V", "V", unread) if slowed.strip() else None
        if unread:
            codes["landing_energy_kv"] = unread[0]
        elif volts is not None:                             # whether AcceleratingVoltage is that before or after it, no public file shows
            codes["landing_energy_kv"] = "ambiguous:DecelerationVoltage" if volts else "not_applicable:beam_deceleration_off"
            out["beam_deceleration"] = True if volts else None
        if codes.get("stage_tilt_deg", "").startswith("unit_unknown"):       # said in the methods text with these words, not taken as degrees
            number, _unit = split_value(values_by_key["StagePositionT"])
            out["stage_tilt_stored"] = float(number)
        if out.get("stage_x_mm") == out.get("stage_y_mm") == 0 and not any((values_by_key.get(f"StagePosition{k}") or "").strip() for k in "ZTR"):
            for f in ("stage_x_mm", "stage_y_mm"):          # tabletop microscopes without a motor stage write 0 for X and Y and nothing for the rest
                out[f], codes[f] = None, "placeholder:StagePosition" + f[6].upper()
    if vendor == "zeiss":
        current = out.get("probe_current_a")
        if current is not None and (math.isclose(current, NO_PROBE_CURRENT_A, rel_tol=1e-9) or current < LEAST_PROBE_CURRENT_A):
            out["probe_current_a"] = None
            codes["probe_current_a"] = "placeholder:ap_iprobe"
        if out.get("accelerating_voltage_kv") == 0:
            out["accelerating_voltage_kv"] = None           # saved after the high voltage was switched off
            codes["accelerating_voltage_kv"] = "beam_off:ap_actualkv"
        if out.get("scan_rotation_deg") and _bool(values_by_key.get("dp_scan_rot") or "") is False:
            out["scan_rotation_deg"] = None                 # SmartSEM keeps the angle when the rotation is switched off
            codes["scan_rotation_deg"] = "not_applicable:dp_scan_rot"
        out["averaging_applied"], out["pixel_time_us"] = scan_facts(values_by_key, out.get("line_averaging"), out.get("frame_averaging"), raster)
    missing = sorted((f, r) for f, r in codes.items())
    return out, missing


ION_IMAGE = "the header calls this an image of the ion beam"     # start of the note in calibration_basis
CALIBRATION_POLICIES = ("refuse", "field_width", "pixel_size")
CHOSEN_DECISIONS = ("field_width", "pixel_size_accepted")       # a mismatch that the configuration decided


def split_basis(values: dict) -> tuple[str, str]:
    """The column calibration_basis in two parts: the second value that was used, and the note on an ion-beam image."""
    before, mark, after = str(values.get("calibration_basis") or "").partition(ION_IMAGE)
    return before.removesuffix("; "), mark + after


def apply_calibration_policy(values: dict, policy: str) -> str | None:
    """Decide which pixel size a micrograph with calibration_check == mismatch passes on. Changes `values`.

    refuse       (default) none: pixel_size_x_nm and pixel_size_y_nm become None, so the micrograph is converted
                 without a physical pixel size and rendered without a scale bar. Returns the message for the
                 step's error table, which makes the run end with exit code 1.
    field_width  the value implied by the stored field width; the user has stated in the configuration that
                 the field width holds. Refused all the same when the stored field height contradicts the width
                 (since 1.4.1): one pixel size is written for X and Y, and none fits both. Refused, too, when the
                 file stores no field width and only the magnification contradicts the header: no size is taken from it.
    pixel_size   the value of the header key, as before 1.1.0; the user has stated that the key holds.
    A micrograph whose check is ok or not_checked is left as it is. Returns None when nothing was refused.
    """
    if policy not in CALIBRATION_POLICIES:
        raise ValueError(f"unknown calibration policy {policy!r}")
    if values.get("calibration_check") != "mismatch":
        return None
    header, width = values.get("pixel_size_header_nm"), values.get("pixel_size_field_width_nm")
    if policy == "pixel_size":
        values["calibration_decision"] = "pixel_size_accepted"
        return None
    height = values.get("field_height_um")
    height = height * 1000.0 / values["rows"] if height and values.get("rows") else None
    both = width and height and abs(width - height) / height > values["calibration_tolerance"]
    from_magnification = PHOTO_WIDTH in str(values.get("calibration_basis"))
    # "12.7 m" for a lost micro sign: pixels of 9.9 mm. Up to 1.4.1 such a width was taken, and the bar read 2000 mm.
    impossible = bool(width) and not PIXEL_SIZE_RANGE_NM[0] <= width <= PIXEL_SIZE_RANGE_NM[1]
    if policy == "field_width" and width and not both and not from_magnification and not impossible:
        values["pixel_size_x_nm"] = values["pixel_size_y_nm"] = width
        values["calibration_decision"] = "field_width"
        return None
    values["pixel_size_x_nm"] = values["pixel_size_y_nm"] = None
    values["calibration_decision"] = "refused_mismatch"
    return (f"pixel size of the header ({header:g} nm) and pixel size implied by the field width "
            f"({split_basis(values)[0] or 'stored field width'}: {width:g} nm"
            + (f" from the width, {height:g} nm from the height" if height else "") + ") differ by "
            f"{values['calibration_rel_diff']:.2%}: treated as uncalibrated (no physical pixel size, no scale bar). "
            + ("The width and the height give different pixel sizes, so field_width cannot be used; pixel_size holds if the image "
               "was only cropped (its data bar cut off, for example)" if both else
               "The file holds no field width that can be read, and no pixel size is taken from the magnification, so field_width cannot be used; pixel_size "
               "holds if the bar in the picture agrees with the header" if from_magnification else
               f"{width:g} nm is no pixel size of an SEM image (1 pm to 1 mm), so the stored field width is wrong and field_width cannot be "
               "used; pixel_size holds if the bar in the picture agrees with the header" if impossible else
               "State which value holds with catalog.on_calibration_mismatch: field_width or pixel_size")
            + (f" (but {split_basis(values)[1]})" if split_basis(values)[1] else ""))


def apply_drawn_scale(values: dict, scale: tuple[int, str, float] | None, policy: str) -> str | None:
    """Compare the size that is passed on with the scale that the microscope drew into the picture (emproc.sem.drawn_scale; since 1.5).
    Changes `values`; returns the message of a refusal, else None. A contradiction refuses the size: up to 1.4.1 such a picture had the status ok
    and a wrong bar. With the policy pixel_size the size stays, with a warning. An agreement changes nothing: it is told in unchecked_text."""
    px = values.get("pixel_size_x_nm")
    size = px or values.get("pixel_size_header_nm")
    if scale is None or not size:
        return None
    pixels, kind, allowed = scale
    length, _near, _off, agrees = drawn_scale.check(pixels, size, allowed)
    values.update(drawn_scale_px=pixels, drawn_scale_um=length, drawn_scale_check="agrees" if agrees else "contradicts",
                  scale_text=drawn_scale.text(pixels, kind, size, allowed))
    if agrees or not px:
        return None
    if values.get("calibration_check") != "mismatch":           # a contradiction with the field width stays in the table, and is counted (known issue 542)
        values["calibration_check"] = "scale_mismatch"
    if policy == "pixel_size":
        values["calibration_decision"] = "pixel_size_accepted"
        return None
    values["pixel_size_x_nm"] = values["pixel_size_y_nm"] = None
    values["calibration_decision"] = "refused_drawn_scale"
    return (f"{values['scale_text']}. So the pixel size of the file does not belong to this picture (enlarged, made smaller, or another picture "
            "under the same name), or lines of the specimen were taken for the scale: treated as uncalibrated (no physical pixel size, no scale "
            "bar). Read the label in the picture; if the pixel size holds, say so for this file with catalog.on_calibration_mismatch_of")


def unchecked_text(values: dict) -> str:
    """The warning of a micrograph whose pixel size nothing in the file could check, or that has none; '' for a
    checked one. A refused mismatch has its own error text (apply_calibration_policy)."""
    px = values.get("pixel_size_x_nm")
    if str(values.get("calibration_decision")).startswith("refused"):
        return ""
    if px is None:
        return f"no usable pixel size ({values.get('calibration_basis')}): no physical pixel size and no scale bar"
    if values.get("drawn_scale_check") == "contradicts":
        return (f"pixel size {px:g} nm CONTRADICTED by the picture: {values['scale_text']}. It is used all the same, as chosen with "
                "catalog.on_calibration_mismatch: pixel_size")
    if str(values.get("calibration_decision")) in CHOSEN_DECISIONS:
        return (f"the header states {values['pixel_size_header_nm']:g} nm, and the field width implies "
                f"{values['pixel_size_field_width_nm']:g} nm: {px:g} nm is used, as chosen with catalog.on_calibration_mismatch"
                + (f"; {split_basis(values)[1]}" if split_basis(values)[1] else ""))
    if values.get("calibration_check") != "not_checked":
        return ""
    return (f"pixel size {px:g} nm NOT CHECKED: {values.get('calibration_basis') or 'no second value in the file'}. It is "
            "used all the same; compare the scale bar with the data bar of the picture before measuring"
            + (f". Seen in the picture: {values['scale_text']}; that does not exclude a factor of 2, 2.5, 5 or 10"
               if values.get("scale_text") else ""))


def names_text(rows: list[dict], most: int = 10) -> str:
    """The file names of `rows` for one line on the screen, at most `most` of them."""
    names = [re.sub(r"[\x00-\x1f\x7f]", "?", str(r.get("relpath") or r.get("file"))) for r in rows]
    return ", ".join(names[:most]) + (f" and {len(names) - most} more" if len(names) > most else "")


def calibration_lines(rows: list[dict]) -> list[str]:
    """Lines for the screen: how many pixel sizes were confirmed, and by name those that were not, were refused, or
    are missing."""
    read = [r for r in rows if r.get("status") == "ok"]
    refused = [r for r in read if str(r.get("calibration_decision")).startswith("refused")]
    missing = [r for r in read if r.get("calibration_decision") == "missing"]
    chosen = [r for r in read if r.get("calibration_decision") in CHOSEN_DECISIONS]
    unchecked = [r for r in read if r.get("calibration_check") == "not_checked" and r not in refused and r not in missing]
    out = [f"pixel size confirmed by a second reading of the file: "
           f"{len(read) - len(refused) - len(missing) - len(chosen) - len(unchecked)} of {len(read)} image(s)"]
    for group, what in (
            (chosen, "{n} image(s) state pixel sizes that contradict each other; the one chosen with "
                     "catalog.on_calibration_mismatch is used"),
            (unchecked, "the pixel size of {n} image(s) could not be confirmed by a second reading of the file; it is used "
                        "all the same"),
            (refused, "{n} image(s) state pixel sizes that contradict each other: no pixel size, no scale bar"),
            (missing, "{n} image(s) have no usable pixel size: no scale bar")):
        if group:
            out.append(f"WARNING: {what.format(n=len(group))} (reasons in catalog/errors.csv): {names_text(group)}")
    seen = sum(1 for r in read if r.get("drawn_scale_check"))
    if read:
        out.append(f"the scale that the microscope drew into the picture was compared with the pixel size in {seen} of {len(read)} image(s)"
                   + ("" if seen == len(read) else "; in the others none was measured, so there the picture confirms nothing (column drawn_scale_check)"))
    return out


def _tabletop(values_by_key: dict[str, str]) -> bool:
    """True for a Hitachi tabletop microscope (TM1000, TM3000, TM4000 and others)."""
    return (values_by_key.get("InstructName") or "").strip().upper().startswith("TM")


def tilt_correction_text(row: dict) -> str:
    """'' or what a micrograph taken with the tilt correction of the microscope needs to be told (known issue 372). The correction scans Y in
    steps that are smaller by the cosine of its angle, so that a surface tilted by that angle is shown without foreshortening. The one pixel
    size of the header then holds in X, and in Y along such a surface only. A factor within the calibration tolerance is not named."""
    if row.get("tilt_correction") not in (True, "true") or not row.get("pixel_size_x_nm"):
        return ""
    start = "taken with the tilt correction of the microscope on"
    angle = row.get("tilt_correction_deg")
    if angle in (None, "") or not abs(float(angle)) < 90:       # no surface is seen from 90 degrees on
        return f"{start}, and the header gives no usable angle: the pixel size holds in X; the scale in Y is not known"
    factor = math.cos(math.radians(float(angle)))
    if 1 - factor <= CALIBRATION_TOLERANCE:
        return ""
    return (f"{start} ({abs(float(angle)):g} degrees): the pixel size holds in X, and in Y only along a surface that is tilted by this angle "
            f"against the plane across the beam. Lengths in Y across the beam are {factor:.4g} times what the pixel size gives")


def tilt_compensation_text(values_by_key: dict[str, str]) -> str:
    """'' or the warning for a Hitachi micrograph whose TiltCompensation is not 0 (known issue 428)."""
    stored = (values_by_key.get("TiltCompensation") or "").strip()
    number = split_value(stored)[0]
    if number is None or not float(number):
        return ""
    return (f"TiltCompensation={stored}: by its name, the scan in Y was compensated for the tilt of the specimen, as Zeiss microscopes can do. What the number "
            "means is not known. Do not rely on the scale in Y before you have checked it")


def deceleration_text(values_by_key: dict[str, str]) -> str:
    """'' or the warning for a Hitachi micrograph taken with beam deceleration, whose landing energy is not known (known issue 427)."""
    stored = (values_by_key.get("DecelerationVoltage") or "").strip()
    number = split_value(stored)[0]
    if number is None or not float(number):
        return ""
    return (f"taken with beam deceleration (DecelerationVoltage={stored}, AcceleratingVoltage={(values_by_key.get('AcceleratingVoltage') or '').strip()}): the "
            "text file does not say with which energy the beam met the specimen, and the column accelerating_voltage_kv may not be it")


def deceleration_on_text(values: dict) -> str:
    """'' or the warning for a Zeiss micrograph taken with beam deceleration whose header holds no landing energy (known issue 493)."""
    if not values.get("beam_deceleration") or values.get("landing_energy_kv") is not None:
        return ""
    return ("taken with beam deceleration, and the header holds no landing energy: the column accelerating_voltage_kv is not the energy with which the beam "
            "met the specimen")


def old_catalogue_text(rows: list[dict]) -> str:
    """The refusal of a catalog/micrographs.csv written before 1.4.1, or ''. Its sizes were not checked as now."""
    if not rows or "calibration_basis" in rows[0]:
        return ""
    return ("catalog/micrographs.csv was written by a version before 1.4.1, which did not say when nothing confirmed "
            "a pixel size. Nothing is made from it: run all steps again (--steps all), with the source files in their "
            "place, so that the sizes are checked and wrong scale bars are replaced")


def missing_column(missing: list[tuple[str, str]]) -> str:
    """Text of the micrographs.csv missing_fields cell: field names, or unit_unknown, format_unknown and ambiguous codes.

    not_recorded_by_vendor and not_applicable entries are left out of the cell (they are listed in
    missing_fields.csv).
    """
    items = []
    for field, reason in missing:
        if reason.startswith(("not_recorded", "not_applicable")):
            continue
        items.append(reason if reason.startswith(("unit_unknown", "format_unknown", "ambiguous")) else field)
    return ";".join(sorted(set(items)))
