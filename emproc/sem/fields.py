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
        "<model> <model number>-<serial>". serial_raw keeps it verbatim; instrument = the text
        before the LAST '-', serial = the text after it (TODO: unconfirmed convention). A value
        without '-' leaves instrument blank (format_unknown:sv_serial_number) and serial = the
        whole value.
      * Zeiss landing_energy_kv only when "Beam deceleration" (dp_stage_bias_high) is On; cryo stage
        temperatures only when "Cryo stage fitted" is Yes (otherwise not_applicable).
      * Zeiss line/frame averaging counts are reported as stored; whether they took effect depends
        on noise_reduction_mode (reported beside them).
      * Hitachi pixels are square (one PixelSize key): pixel_size_y_nm = pixel_size_x_nm.
      * Hitachi Vacuum blank = high vacuum; a number = variable pressure, chamber_pressure_pa = it.
      * Hitachi StagePositionX/Y/Z numbers: TODO nm assumed (undocumented); StagePositionT/R,
        RasterRotation have no unit -> unit_unknown (raw value kept in metadata_long.csv).
      * Hitachi Date is MM/DD/YYYY (TODO: confirm against Hitachi documentation); a first field
        above 12 is a format_unknown.
    Calibration cross-check: pixel size x columns (rows) against the stored field width (height);
    calibration_check = mismatch if they differ by more than the tolerance (configuration key
    catalog.calibration_tolerance, default CALIBRATION_TOLERANCE = 0.005 = 0.5 %; the value used is written
    to the column calibration_tolerance). Without a stored field width or height the row reads not_checked:
    a cross-check against the data bar would need the bar's label read from the pixels, which needs text
    recognition, a dependency the package does not have (TODO). What happens to a mismatch is decided
    by apply_calibration_policy() from the configuration key catalog.on_calibration_mismatch: by default
    the micrograph is treated as uncalibrated (no pixel size is passed on), because the two values in the
    file contradict each other and the software cannot know which one holds.
Inputs
    vendor ("zeiss" | "hitachi"), the reader's entries, image rows and columns
Outputs
    normalise(...) -> (values: dict field -> value, missing: list of (field, reason))
Parameters
    CALIBRATION_TOLERANCE = 0.005 (default of catalog.calibration_tolerance). TODO: the reason for 0.5 % is
        not recorded. Rounding of the stored values is far smaller (in the public case of paper/README.md,
        5.825 nm and 5.965 um, the last digit is at most 0.009 % of the value); whether 0.5 % separates sound
        from faulty micrographs is what brief 10, step 4 of the 1.2.0 plan is to measure, with the tool
        emproc.sem.tools.calibration_agreement (not yet run on instrument data).
    RASTER_OF_AP_PIXEL_SIZE = 1024 (columns of the raster for which SmartSEM defines ap_pixel_size). The scaling
        rests today on one public micrograph (512 columns, 5.825 nm in the header, a stored field width of
        5.965 um: 11.65 nm after scaling agrees with the field width; paper/README.md). TODO: micrographs of other
        SmartSEM instruments, software versions and frame widths (emproc.sem.tools.calibration_agreement).
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import re

from emproc.sem import units
from emproc.sem.zeiss import split_value

CALIBRATION_TOLERANCE = 0.005
RASTER_OF_AP_PIXEL_SIZE = 1024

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
    "operator_text",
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
}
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
                        "noise_reduction_mode", "cryo_stage_fitted", "cryo_stage_set_c", "cryo_stage_actual_c"]

_MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep",
                                       "oct", "nov", "dec"], start=1)}
_TRUE = {"on", "yes", "true"}
_FALSE = {"off", "no", "false"}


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
    m = re.fullmatch(r"(\d{1,2})\s+([A-Za-z]{3})\w*\s+(\d{4})", raw.strip())
    if not m or m.group(2).lower() not in _MONTHS:
        return None
    return f"{int(m.group(3)):04d}-{_MONTHS[m.group(2).lower()]:02d}-{int(m.group(1)):02d}"


def _hitachi_date(raw: str) -> str | None:
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", raw.strip())
    if not m:
        return None
    month, day, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if not (1 <= month <= 12 and 1 <= day <= 31):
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


def normalise(vendor: str, values_by_key: dict[str, str], rows: int, cols: int,
              tolerance: float = CALIBRATION_TOLERANCE) -> tuple[dict, list[tuple[str, str]]]:
    """Normalised metadata fields of one micrograph.

    values_by_key: vendor key -> raw value text (Zeiss: lower-case keys, value text as written incl.
    unit; Hitachi: keys as written). tolerance: relative difference above which the calibration
    cross-check reads mismatch (catalog.calibration_tolerance). Returns (values, missing) where
    missing is a sorted list of (field, reason) with reason absent | empty | unit_unknown:<key> |
    format_unknown:<key> | not_recorded_by_vendor | not_applicable:<why>.
    """
    out: dict = {f: None for f in METADATA_FIELDS}
    out["pixel_size_source_key"] = None
    out["pixel_size_scaling"] = None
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
            model, sep, serial = raw.rpartition("-")
            if sep and model.strip() and serial.strip():
                out["instrument"], out["serial"] = model.strip(), serial.strip()
            else:
                out["serial"] = raw
                codes["instrument"] = "format_unknown:sv_serial_number"
        _special("date", "ap_date", values_by_key, _zeiss_date, out, codes)
        _special("time", "ap_time", values_by_key, _time, out, codes)
        decel = _bool(values_by_key.get("dp_stage_bias_high", ""))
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
        _apply_map(HITACHI_MAP, values_by_key, vendor, out, codes)
        out["serial_raw"] = values_by_key.get("SerialNumber", "").strip() or None
        _special("date", "Date", values_by_key, _hitachi_date, out, codes)
        _special("time", "Time", values_by_key, _time, out, codes)
        vac = values_by_key.get("Vacuum")
        if vac is None:
            codes["vacuum_mode"] = codes["chamber_pressure_pa"] = "absent"
        elif not vac.strip():
            out["vacuum_mode"] = "high vacuum"
            codes["chamber_pressure_pa"] = "not_applicable:high_vacuum"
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

    # SmartSEM defines ap_pixel_size for a 1024-pixel raster: the pixel of the stored image is that value
    # x 1024 / columns (e.g. 5.825 nm on a 512-column frame = 11.65 nm). ap_image_pixel_size is per stored pixel.
    if (vendor == "zeiss" and out["pixel_size_source_key"] == "ap_pixel_size" and out["pixel_size_x_nm"] is not None
            and cols):
        out["pixel_size_x_nm"] = out["pixel_size_x_nm"] * RASTER_OF_AP_PIXEL_SIZE / cols
        out["pixel_size_scaling"] = f"ap_pixel_size x {RASTER_OF_AP_PIXEL_SIZE} / {cols}"
    # Square pixels: both vendors store one pixel size.
    out["pixel_size_y_nm"] = out["pixel_size_x_nm"]
    if out["pixel_size_x_nm"] is None:
        codes["pixel_size_y_nm"] = codes.get("pixel_size_x_nm", "absent")
    # Calibration cross-check against the stored field width / height.
    diffs = []
    px = out["pixel_size_x_nm"]
    if px is not None and px > 0:
        if out.get("field_width_um"):
            diffs.append(abs(px * cols / 1000.0 - out["field_width_um"]) / out["field_width_um"])
        if out.get("field_height_um"):
            diffs.append(abs(px * rows / 1000.0 - out["field_height_um"]) / out["field_height_um"])
    out["calibration_tolerance"] = tolerance
    if diffs:
        out["calibration_rel_diff"] = max(diffs)
        out["calibration_check"] = "mismatch" if max(diffs) > tolerance else "ok"
    else:
        # TODO: no stored field width or height. A cross-check against the data bar would need the bar's
        # label (e.g. "1 um") read from the pixels; that needs text recognition, which is not a dependency.
        out["calibration_rel_diff"] = None
        out["calibration_check"] = "not_checked"
    # Both candidate values are kept, whatever is decided: the value of the header key, and the value that the
    # stored field width (or, without it, the field height) implies for the stored raster.
    out["pixel_size_header_nm"] = px
    if out.get("field_width_um") and cols:
        out["pixel_size_field_width_nm"] = out["field_width_um"] * 1000.0 / cols
    elif out.get("field_height_um") and rows:
        out["pixel_size_field_width_nm"] = out["field_height_um"] * 1000.0 / rows
    else:
        out["pixel_size_field_width_nm"] = None
    out["calibration_decision"] = "vendor" if px is not None else "missing"
    missing = sorted((f, r) for f, r in codes.items())
    return out, missing


CALIBRATION_POLICIES = ("refuse", "field_width", "pixel_size")


def apply_calibration_policy(values: dict, policy: str) -> str | None:
    """Decide which pixel size a micrograph with calibration_check == mismatch passes on. Changes `values`.

    refuse       (default) none: pixel_size_x_nm and pixel_size_y_nm become None, so the micrograph is converted
                 without a physical pixel size and rendered without a scale bar. Returns the message for the
                 step's error table, which makes the run end with exit code 1.
    field_width  the value implied by the stored field width; the user has stated in the configuration that
                 the field width holds.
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
    if policy == "field_width" and width:
        values["pixel_size_x_nm"] = values["pixel_size_y_nm"] = width
        values["calibration_decision"] = "field_width"
        return None
    values["pixel_size_x_nm"] = values["pixel_size_y_nm"] = None
    values["calibration_decision"] = "refused_mismatch"
    return (f"pixel size of the header ({header:g} nm) and pixel size implied by the stored field width "
            f"({width:g} nm) differ by {values['calibration_rel_diff']:.2%}: treated as uncalibrated (no physical "
            "pixel size, no scale bar). State which value holds with catalog.on_calibration_mismatch: "
            "field_width or pixel_size")


def missing_column(missing: list[tuple[str, str]]) -> str:
    """Text of the micrographs.csv missing_fields cell: field names, or unit_/format_unknown codes.

    not_recorded_by_vendor and not_applicable entries are left out of the cell (they are listed in
    missing_fields.csv).
    """
    items = []
    for field, reason in missing:
        if reason.startswith(("not_recorded", "not_applicable")):
            continue
        items.append(reason if reason.startswith(("unit_unknown", "format_unknown")) else field)
    return ";".join(sorted(set(items)))
