# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
lmproc.render - STEP 3. Projections -> 8-bit RGB PNGs for viewing.

INPUT   meta/<base>.proj.npz written by STEP 2 from the SAME decoded pixels
        that were verified into the OME-TIFF:
          t0    per-channel maximum-intensity projection (MIP) over Z at the
                first time point
          tmax  (time series only) per-channel MIP over Z and T
          bin   integer block-average factor applied for very large planes

DISPLAY (identical for every variant of one image, so a channel looks the
        same in a merge and on its own)
        For each channel: lo, hi = percentiles of its projection
        (render.fl_percentiles for FL/UNKNOWN, render.tl_percentiles for TL);
        v = clip((x - lo) / (hi - lo), 0, 1); linear, no gamma.
        Merge = additive RGB of v * colour (green (0,1,0), red (1,0,0),
        magenta (1,0,1), blue (0,0,1), cyan (0,1,1), yellow (1,1,0), grey
        (1,1,1)), clipped to [0, 1], x255. lo/hi and the fraction of pixels
        at or above hi (saturated in the PNG) are written to
        display_ranges.csv and into each PNG's text chunks.
        PNGs are for viewing and figures. They are NOT for quantification:
        by default auto-scaled per image, so brightness is not comparable
        between images. Quantify on the OME-TIFF.

DISPLAY GROUPS (config render.display_groups; since 1.2.0)
        A set of series rendered on one display range per channel, for
        example a labelled sample and its unlabelled control. Each group
        names its members by "<out_folder>/<out_base>" (the output names the
        catalogue gives a series; stable while the sources and the
        configuration are unchanged) and sets each channel's range either
        from a reference member (the reference's own percentiles, as above,
        applied to every member) or as fixed grey values. Channels are
        matched by name and role. A member that lacks a channel of the
        group, has a channel the group does not set, has another pixel type
        than the reference (or, without a reference, the first member), is
        a colour-camera image, or has a maximum-over-time projection that
        the reference lacks is NOT rendered: it gets one row in
        png_skipped.csv (variant "all (display group)") with the reason, and
        the render step ends with exit code 1. A series in no group is
        rendered as before, byte for byte.
        Every row of display_ranges.csv states how its range was set:
        range_source (own percentiles, reference or fixed), range_reference,
        display_group, and the image's own range (own_lo, own_hi,
        own_percentiles), so that a reader sees what a member would have
        looked like on its own. PNGs of a group member carry the same in the
        text chunk DisplayRange, and their Note says that they are not
        auto-scaled. render.label_display_range: true (default false) burns
        a short label into the top-left corner of every display copy (own
        range, range of the reference, or fixed range) and stores its text
        in DisplayRange_label.

VARIANTS (config render.merges; skipped with a recorded reason when the
        required channels are absent)
        merge_all          all FL channels + transmitted light
        merge_noTL         all FL channels
        green_red, green_magenta, green_magenta_red, red_magenta
        chNN_<name>_<colour> and chNN_<name>_grey   every FL channel alone
        chNN_<name>_grey   transmitted light / unrecognised channels alone
        rgb                colour-camera images: 8-bit values as they are, more bits on the full range of the bits
        rgb_c1, rgb_c2     the further channels of an image that has several colour channels
        FLIM_AUX channels (Leica TauContrast-gated intensity, mean arrival
        time) are kept in the OME-TIFF only.
        cs_projection (cellSens *_Maximum_Z.vsi): channel names are absent
        in these files, so every channel is UNKNOWN and only grey single-
        channel PNGs are written (no colours, no merges are guessed). Names
        proven to match the parent (lmproc/csmip.py) are used in file names;
        role stays UNKNOWN, so the PNGs stay grey.

SCALE BAR (every PNG; lmproc.scalebar, config render.scale_bar)
        Burned into the display copy from the OME physical pixel size X x the
        block-averaging factor; length, pixels and um/px are stored in the PNG
        text chunks and in scale_bars.csv. Uncalibrated images get no bar and
        are listed in scale_bar_missing.csv with the reason.
        The pixel size is the value that STEP 2 wrote into the OME-XML
        (lmproc.verify.pixel_sizes_written, saved in proj.npz with its
        source). The source (bioformats, vendor or none) is named in the PNG
        text (PixelSize_source, ScaleBar_calibration) and in the column
        physical_size_x_source of scale_bars.csv and scale_bar_missing.csv.
        A projection written by 1.1.0 or earlier records no source: the
        source then reads "not recorded".
"""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import math
import os

import numpy as np
from PIL import Image
from PIL.PngImagePlugin import PngInfo

from . import naming as nm
from . import scalebar as sbar
from .channels import classified_again, colour_samples
from improc import provenance as _prov   # disclosed provenance record in metadata (docs/PROVENANCE.md)

RGB = {"green": (0, 1, 0), "red": (1, 0, 0), "magenta": (1, 0, 1), "blue": (0, 0, 1),
       "cyan": (0, 1, 1), "yellow": (1, 1, 0), "grey": (1, 1, 1)}


# Text for the source of the pixel size (proj.npz "physical_size_x_source", written by lmproc.convert).
SOURCE_NOT_RECORDED = "not recorded"        # a projection written by 1.1.0 or earlier
PIXEL_SIZE_SOURCE_TEXT = {
    "bioformats": "value of the source as given by Bio-Formats",
    "bioformats_corrected": "value worked out from what the source states, in place of a wrong one that Bio-Formats gives "
                            "(known issues 126, 128, 147 and 156)",
    "vendor": "vendor metadata value, written into the empty OME-XML field",
    "vendor_on_mismatch": "vendor metadata value, written over the Bio-Formats value after a mismatch "
                          "(convert.on_pixel_size_mismatch: vendor)",
    "none": "no pixel size in micrometres in the OME-XML",
    SOURCE_NOT_RECORDED: "source not recorded (projection written by 1.1.0 or earlier)",
}


def display_range(img: np.ndarray, pct):
    """(lo, hi): the percentiles of the pixels that have a finite number. One NaN would make both NaN (known issue 137)."""
    ok = np.isfinite(img)
    if not ok.all():
        img = img[ok] if ok.any() else np.zeros(1)
    lo, hi = np.percentile(img, pct)
    if not hi > lo:
        hi = lo + 1.0
    return float(lo), float(hi)


def scale(img, lo, hi):
    """0 to 1 over the display range; a pixel without a number (NaN) is 0, black."""
    return np.nan_to_num(np.clip((img.astype(np.float32) - lo) / (hi - lo), 0.0, 1.0), copy=False, nan=0.0)


RANGE_NATIVE = "native values (colour camera)"
BITS_NOT_READ = "original_metadata.json could not be read, so the bits that the file states are not known"


def colour_range(row: dict, img: np.ndarray) -> tuple:
    """(hi, how it was set) of a colour-camera image: 0 to hi is drawn as 0 to 255, for red, green and blue alike.

    8 bits per sample: 255, the values as they are. More: 2^bits - 1, so that nothing is cut at 255 (known issue 138). The bits are
    those that analyse takes for the saturation value (analysis.saturation_value). Where the file states none, a camera of 12 bits
    is stored like one of 16, and its picture would be almost black: then the fewest of 8, 10, 12, 14 and 16 bits that hold the
    image. When the metadata that `convert` saved cannot be read, the text says that the bits are not those of the file (known issue
    282). Floating-point samples: up to the highest one."""
    from .analysis import STATES_BITS, bits_of_the_file, file_type, saturation_value
    from .convert import recorded_conversion
    rec = recorded_conversion(row)[1]
    kind = (rec.get("series_info") or {}).get("pixel_type") or "uint8"
    if kind == "uint8":
        return 255.0, RANGE_NATIVE
    fin = img[np.isfinite(img)]
    top = max(float(fin.max()), 0.0) if fin.size else 0.0
    if kind in ("float", "double"):
        return top or 1.0, "0 to the highest value (colour camera, floating-point values)"
    unread = ""
    try:
        stated = bits_of_the_file(row, 1) if file_type(row) in STATES_BITS else None
    except (OSError, ValueError):
        stated, unread = None, f"; {BITS_NOT_READ}"
    facts = ((rec.get("verification") or {}).get("checks") or {}).get("pixel_facts") or {}
    hi = saturation_value(kind, (facts.get("significant_bits") or {}).get("read_back"), stated, top)[0]
    if hi == np.iinfo(kind).max and stated != np.iinfo(kind).bits:
        hi = next((2.0 ** b - 1 for b in (8, 10, 12, 14, 16) if top <= 2 ** b - 1), hi)
        hi = min(hi, float(np.iinfo(kind).max))              # signed samples hold one bit less (known issue 335)
    return float(hi), (RANGE_NATIVE if hi == 255 else f"full range of {int(hi).bit_length()} bits (colour camera)") + unread


# ---- display groups (render.display_groups) -------------------------------------------------------------------
RANGE_OWN, RANGE_REFERENCE, RANGE_FIXED = "own percentiles", "reference", "fixed"
GROUP_SKIP_VARIANT = "all (display group)"     # `variant` of the png_skipped.csv row of a member not rendered
GROUP_KEYS = {"members", "reference", "fixed"}
RANGE_ROLES = ("FL", "TL", "UNKNOWN")           # roles whose channels get a display range (RGB: native values)


def member_id(row) -> str:
    """How a display group names a series: "<out_folder>/<out_base>" of the catalogue."""
    return f"{row['out_folder']}/{row['out_base']}"


def check_display_groups(groups) -> list:
    """Problems of render.display_groups (refused with exit code 2 before anything runs); [] when valid."""
    if groups is None or groups == {}:
        return []
    if not isinstance(groups, dict):
        return ["'render.display_groups' must be a mapping of group names to groups"]
    out, seen = [], {}
    for g, spec in groups.items():
        w = f"render.display_groups.{g}"
        if not isinstance(spec, dict):
            out.append(f"'{w}' must be a mapping with 'members' and 'reference' and/or 'fixed'")
            continue
        out += [f"'{w}.{k}' is not a known key (known: {', '.join(sorted(GROUP_KEYS))})" for k in spec
                if k not in GROUP_KEYS]
        mem = spec.get("members")
        if not (isinstance(mem, list) and len(mem) >= 2 and all(isinstance(m, str) and "/" in m for m in mem)):
            out.append(f"'{w}.members' must list two or more series as \"<out_folder>/<out_base>\"")
            mem = [m for m in mem if isinstance(m, str)] if isinstance(mem, list) else []
        if len(set(mem)) != len(mem):
            out.append(f"'{w}.members' names a series twice")
        for m in mem:
            if m in seen and seen[m] != g:
                out.append(f"series {m!r} is a member of the groups '{seen[m]}' and '{g}'; one range per image")
            seen.setdefault(m, g)
        ref, fixed = spec.get("reference"), spec.get("fixed")
        if ref is not None and ref not in mem:
            out.append(f"'{w}.reference' ({ref!r}) is not one of its members")
        if fixed is not None:
            if not isinstance(fixed, dict) or not fixed:
                out.append(f"'{w}.fixed' must map channel names to [lo, hi] grey values")
            else:
                for name, v in fixed.items():
                    ok = (isinstance(v, (list, tuple)) and len(v) == 2
                          and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in v) and v[0] < v[1])
                    if not ok:
                        out.append(f"'{w}.fixed.{name}' must be [lo, hi] with lo < hi (grey values), not {v!r}")
        if ref is None and not fixed:
            out.append(f"'{w}' needs a 'reference' member or 'fixed' grey values for its channels")
    return out


class Projections(dict):
    """Arrays by name, with `files` as an .npz has it."""
    files = property(list)


def _projection(row: dict):
    """(npz, projection meta) of a converted series (meta/<base>.proj.npz). A file that is not the one that `convert`
    wrote with the OME-TIFF is refused: its picture would not show the image that was verified (KNOWN_ISSUES 87)."""
    from .convert import projection_changed, projection_of_an_earlier_version, recorded_conversion
    meta_dir = os.path.join(os.path.dirname(os.path.dirname(row["out_tif"])), "meta")
    path = os.path.join(meta_dir, row["out_base"] + ".proj.npz")
    if not os.path.exists(nm.lp(path)):
        raise ValueError(f"{os.path.basename(path)} is not in meta/ any more: run convert, with the source file in its place")
    with open(nm.lp(path), "rb") as fh:           # read once: what is compared is what is drawn
        data = fh.read()
    rec = recorded_conversion(row)[1]
    why = projection_changed(rec, hashlib.sha256(data).hexdigest())
    if why:
        raise ValueError(f"{os.path.basename(path)} is not the file that convert wrote ({why}): run convert")
    d = np.load(io.BytesIO(data))
    why = projection_of_an_earlier_version(rec, d)
    if why:
        raise ValueError(f"{os.path.basename(path)}: {why}: run convert, with the source file in its place")
    meta = json.loads(bytes(d["meta"]).decode())
    meta["channels"] = classified_again(meta["channels"], row.get("channels"))
    rgb = colour_samples(meta["channels"])
    if rgb and d["t0"].ndim == 3:                 # one colour picture that Bio-Formats gives as three channels (known issue 456)
        d = Projections({k: np.stack([d[k][c] for c in rgb], axis=-1)[None] if k in ("t0", "tmax") else d[k] for k in d.files})
        meta["channels"] = [dict(index=0, name="RGB", role="RGB", colour=None, rule=meta["channels"][0]["rule"])]
    if d["t0"].ndim == 4 and not any(c.get("role") == "RGB" for c in meta["channels"]):
        # channel, Y, X, sample: an image in colour, of which `catalog` of 1.4.0 and earlier took the samples of a .lif for channels
        meta["channels"] = [dict(index=i, name="RGB", role="RGB", colour=None, rule="rgb-camera") for i in range(len(d["t0"]))]
    return d, meta


def pixel_type(row: dict):
    """Pixel type of the converted series as STEP 2 recorded it (conversion.json series_info.pixel_type), or None."""
    meta_dir = os.path.join(os.path.dirname(os.path.dirname(row["out_tif"])), "meta")
    try:
        with open(os.path.join(meta_dir, row["out_base"] + ".conversion.json"), encoding="utf8") as fh:
            return (json.load(fh).get("series_info") or {}).get("pixel_type")
    except (OSError, ValueError):
        return None


TIME_MODES = ("first_and_max", "first")        # render.time_mode; the first is the default


def averaged_otherwise(rec: dict, max_px) -> bool:
    """True when `convert` averaged the image for its PNGs by another factor than render.max_png_px asks for now (rec: its
    conversion record). `render` cannot change that: the projection holds the averaged pixels."""
    info, f = rec.get("series_info") or {}, (rec.get("projection") or {}).get("bin_factor")
    try:
        sides = int(info["size_x"]), int(info["size_y"])
        return int(f) != max(1, min(math.ceil(max(sides) / int(max_px)), *sides))
    except (KeyError, TypeError, ValueError):     # not in the record, or no max_png_px in the configuration
        return False


def _range_channels(chans):
    return [c for c in chans if c.get("role") in RANGE_ROLES]


def _slots(chans) -> dict:
    """{channel index: (name, role, k)} of the channels that have a display range; k = 0, 1, ... counts those of one
    name and role in the order of the file. Two channels can carry one name (unnamed channels, one dye on two
    detectors), and each needs its own range (KNOWN_ISSUES 30)."""
    out, n = {}, {}
    for c in sorted(_range_channels(chans), key=lambda c: c["index"]):
        key = (c["name"], c["role"])
        n[key] = n.get(key, -1) + 1
        out[c["index"]] = (*key, n[key])
    return out


def _slot_name(slot) -> str:
    """How a channel is named in a message: "name (role)", with its number when it is not the first of that name."""
    name, role, k = slot
    return f"{name} ({role})" if k == 0 else f"{name} ({role}) no. {k + 1}"


def members_of_another_folder(groups: dict, rows: dict) -> dict:
    """{member of a display group that is no image of the catalogue: the images of the catalogue with its name in other folders}. The folder of an image
    changes with its date or with a name in sessions.csv, and render.display_groups still names the earlier one: the group is lost then (known issue 570)."""
    members, names = {m for spec in (groups or {}).values() for m in spec["members"]}, {}
    for m in set(rows) - members:
        names.setdefault(m.rsplit("/", 1)[-1], []).append(m)
    lost = members - set(rows)
    return {m: sorted(names[m.rsplit("/", 1)[-1]]) for m in sorted(lost) if m.rsplit("/", 1)[-1] in names}


def plan_display_groups(groups: dict, rows: dict, cfg_render: dict) -> dict:
    """Resolve render.display_groups against the converted series.
    `rows`: {member_id: catalogue row} of every series to convert (not only those selected for this run).
    Returns {member_id: plan}; a plan is a dict with 'group', 'reference' (member id or None), 'fixed'
    ({channel name: (lo, hi)}), 'ranges' ({projection tag: {(name, role, k): (lo, hi, percentiles)}} of the
    reference; k: see _slots), 'channels' (the (name, role, k) the group sets), 'pixel_type' (that of the reference
    or of the first member) and, when the member cannot be rendered on the group's range, 'skip' (the reason)."""
    plans = {}
    for g, spec in (groups or {}).items():
        members, ref = list(spec["members"]), spec.get("reference")
        fixed = {str(k): (float(v[0]), float(v[1])) for k, v in (spec.get("fixed") or {}).items()}
        base = dict(group=g, reference=ref, fixed=fixed, ranges={}, channels=None, pixel_type=None, skip=None)
        why = None
        basis = ref or members[0]
        if basis not in rows:
            why = f"the {'reference' if ref else 'first member'} {basis} is not a series to convert in the catalogue"
        elif conversion_status(rows[basis]) != "ok":
            why = f"the {'reference' if ref else 'first member'} {basis} has no verified conversion"
        else:
            base["pixel_type"] = pixel_type(rows[basis])
            if base["pixel_type"] is None:
                why = f"the pixel type of {basis} is not recorded (meta/<base>.conversion.json)"
        if why is None and ref:
            try:
                d, pm = _projection(rows[ref])
            except (OSError, ValueError, KeyError) as e:
                d, pm = None, None
                why = f"the projection of the reference {ref} cannot be used ({e})"
        if why is None and ref:
            if any(c.get("role") == "RGB" for c in pm["channels"]):
                why = f"the reference {ref} is a colour-camera image (native values, no display range)"
            else:
                chans, slots = _range_channels(pm["channels"]), _slots(pm["channels"])
                base["channels"] = list(slots.values())
                for tag in ("t0", "tmax"):
                    if tag not in d.files:
                        continue
                    P = d[tag]
                    rng_ = {}
                    for c in chans:
                        if c["index"] < P.shape[0]:
                            pct = cfg_render["tl_percentiles"] if c["role"] == "TL" else cfg_render["fl_percentiles"]
                            lo, hi = display_range(P[c["index"]], pct)
                            rng_[slots[c["index"]]] = (lo, hi, list(pct))
                    base["ranges"][tag] = rng_
                unknown = [n for n in fixed if n not in {slot[0] for slot in base["channels"]}]
                if unknown:
                    why = f"fixed grey values for channel(s) {unknown} that the reference {ref} does not have"
        for m in members:
            plans[m] = dict(base, skip=why if why else (None if m in rows else
                                                         f"{m} is not a series to convert in the catalogue"))
    return plans


def members_on_another_range(groups: dict, rows: dict, drawn: set, ranges: list) -> dict:
    """{group: ["<member>: <channel> <lo> to <hi>, not <lo> to <hi>", ...]} of the display groups of which this run drew a
    member: the members whose PNGs of an earlier run are still there and have another display range than those of this run
    (a setting or the reference was changed, or the group is new, and only some of its members were rendered again).
    `rows`: {member_id: catalogue row}; `drawn`: the member ids of this run; `ranges`: the rows of display_ranges.csv."""
    found = {}                                    # (member, "t0" or "tmax") -> {channel index: (name, role, lo, hi)}
    for x in ranges:
        m, lo, hi = f"{x.get('out_folder')}/{x.get('base')}", _num_or_none(x.get("lo")), _num_or_none(x.get("hi"))
        if m not in rows or x.get("role") not in RANGE_ROLES or lo is None or hi is None:
            continue
        fn = str(x.get("png")).replace("\\", "/").rsplit("/", 1)[-1]
        if os.path.exists(nm.lp(os.path.join(rows[m]["out_png_dir"], fn))):          # `convert` can have moved it aside
            tag = "tmax" if str(x["variant"]).endswith("__Tmax") else "t0"
            found.setdefault((m, tag), {})[int(float(x["channel"]))] = (_text_or_empty(x.get("name")), x["role"], lo, hi)
    out = {}
    for g, spec in groups.items():
        now = {}
        for m, tag in sorted((k for k in found if k[0] in spec["members"]), key=lambda k: k[0] not in drawn):
            chans = found[m, tag]
            for c, slot in _slots([dict(index=c, name=v[0], role=v[1]) for c, v in chans.items()]).items():
                lo, hi = chans[c][2:]
                if m in drawn:
                    now[tag, slot] = lo, hi
                    continue
                a, b = now.get((tag, slot), (lo, hi))
                if max(abs(a - lo), abs(b - hi)) > 1e-6 * (b - a):            # more than the rounding of a number
                    out.setdefault(g, {}).setdefault(m, f"{m}: {_slot_name(slot)} {lo:g} to {hi:g}, not {a:g} to {b:g}")
    return {g: list(x.values()) for g, x in out.items()}


def _member_problem(plan: dict, chans: list, files, ptype) -> str | None:
    """Why a member cannot be rendered on its group's range (None: it can)."""
    g = plan["group"]
    if any(c.get("role") == "RGB" for c in chans):
        return f"display group {g}: a colour-camera image is rendered with its native values, not on a shared range"
    if ptype != plan["pixel_type"]:
        return (f"display group {g}: pixel type {ptype or 'not recorded'} differs from {plan['pixel_type']} of "
                f"{plan['reference'] or 'the first member'}")
    have = list(_slots(chans).values())
    if plan["channels"] is not None:                       # a reference sets the channels of the group
        missing = [_slot_name(x) for x in plan["channels"] if x not in have]
        extra = [_slot_name(x) for x in have if x not in plan["channels"]]
        if missing:
            return f"display group {g}: lacks channel(s) {', '.join(missing)} of the reference {plan['reference']}"
        if extra:
            return (f"display group {g}: channel(s) {', '.join(extra)} not in the reference {plan['reference']}; "
                    "no stated range for them")
        if "tmax" in files and "tmax" not in plan["ranges"]:
            return (f"display group {g}: the reference {plan['reference']} has no maximum-over-time projection "
                    "(Tmax) to take the range from")
    else:                                                  # fixed grey values only
        names = [slot[0] for slot in have]
        missing = [n for n in plan["fixed"] if n not in names]
        extra = [n for n in names if n not in plan["fixed"]]
        if missing:
            return f"display group {g}: lacks channel(s) {', '.join(missing)} that have fixed grey values"
        if extra:
            return f"display group {g}: channel(s) {', '.join(extra)} have no fixed grey values; no stated range"
    return None


def label_text(how: str, reference: str | None, group: str | None) -> str:
    """The label burned in with render.label_display_range."""
    if how == RANGE_OWN:
        return "own display range"
    if how == RANGE_FIXED:
        return f"fixed display range ({group})"
    if reference is None:                          # a colour-camera image: how is said in words (colour_range)
        return how
    ref = reference if len(reference) <= 48 else "..." + reference[-45:]
    return f"display range of {ref}"


def burn_label(arr: np.ndarray, text: str, cfg_render: dict) -> np.ndarray:
    """Burn `text` into the top-left corner of the display copy, drawn like the scale-bar label (same font,
    size rule and colours: render.scale_bar). Returns an RGB uint8 array.
    A text that is wider than the picture gets smaller letters, down to 8 pixels; when that is not enough, '...' stands for
    its middle, so that the picture shows that something is left out (known issue 205). The PNG text holds all of it."""
    from PIL import ImageDraw
    sb = sbar.settings(cfg_render)
    a = arr if arr.ndim == 3 else np.repeat(arr[..., None], 3, axis=2)
    h, w = a.shape[:2]
    im = Image.fromarray(np.ascontiguousarray(a))
    dr = ImageDraw.Draw(im)
    size = max(int(sb["min_label_px"]), int(round(sb["label_height_fraction"] * h)))
    m = max(int(sb["min_margin_px"]), int(round(sb["margin_fraction"] * w)))
    whole, kept = text, len(text)
    while True:
        f, _fname, _micro = sbar.label_font(sb, size)
        o = max(1, int(round(size * 0.08)))
        bb = dr.textbbox((0, 0), text, font=f, stroke_width=o)
        if bb[2] - bb[0] <= w - 2 * m:
            break
        if size > 8:
            size -= 1
        elif kept > 1:                             # as many characters of the start as of the end
            kept -= 1
            text = whole[:(kept + 1) // 2].rstrip() + "..." + whole[len(whole) - kept // 2:].lstrip()
        else:                                      # a picture of some ten pixels: no label
            return np.asarray(im)
    dr.text((m - bb[0], m - bb[1]), text, font=f, fill=tuple(sb["bar_rgb"]), stroke_width=o,
            stroke_fill=tuple(sb["outline_rgb"]))
    return np.asarray(im)


def compose(layers):
    """layers: list of (v in [0,1] HxW, colour name) -> uint8 HxWx3."""
    h, w = layers[0][0].shape
    out = np.zeros((h, w, 3), np.float32)
    for v, col in layers:
        r, g, b = RGB[col]
        if r:
            out[..., 0] += v * r
        if g:
            out[..., 1] += v * g
        if b:
            out[..., 2] += v * b
    return (np.clip(out, 0, 1) * 255 + 0.5).astype(np.uint8)


def save_png(path, arr, text: dict):
    from .convert import move_aside
    move_aside(nm.lp(path))                 # rule: never overwrite/delete
    info = PngInfo()
    for k, v in text.items():
        info.add_itxt(k, v if isinstance(v, str) else json.dumps(v, default=str))
    with _prov.written_whole(path) as tmp:         # a run that is stopped leaves no part of a picture (known issue 277)
        Image.fromarray(arr).save(tmp, format="PNG", pnginfo=info, compress_level=6)
        _prov.embed_png(tmp, "lmproc", "render", name=nm.lp(path))         # iTXt chunk only; IDAT unchanged


def png_text(path: str) -> dict:
    """The texts in a PNG of any size (render.max_png_px); its pixels are not read."""
    limit, Image.MAX_IMAGE_PIXELS = Image.MAX_IMAGE_PIXELS, None
    try:
        with Image.open(path) as im:
            return dict(im.info)
    finally:
        Image.MAX_IMAGE_PIXELS = limit


def made_of(path: str, say: bool = False) -> str:
    """The file name of the OME-TIFF from which `render` made a PNG, by the text in it; "" for any other file. say: OSError for a file that the
    system does not let us read; what it shows is then not known (a file that is no PNG is "" all the same)."""
    try:
        of = str(png_text(path).get("OME-TIFF") or "")
    except (OSError, SyntaxError, ValueError) as e:          # no PNG that can be read: not known to be of an image
        if say and isinstance(e, OSError) and e.errno is not None and not isinstance(e, (FileNotFoundError, IsADirectoryError)):       # Pillow's own errors have no number
            raise
        return ""
    return of.replace("\\", "/").rsplit("/", 1)[-1]


def channels_of(path: str, tif: str) -> list | None:
    """["name (colour)", ...] of the channels in a PNG that `render` made of the OME-TIFF `tif`, by the text in it; None for any other file, or for none."""
    if made_of(nm.lp(path)) != os.path.basename(tif):
        return None
    try:
        return [f"{u.get('name')} ({u.get('colour')})" for u in json.loads(png_text(nm.lp(path))["Channels"])]
    except (OSError, SyntaxError, ValueError, KeyError, TypeError, AttributeError):
        return None


class EarlierPngs:
    """The PNGs that earlier runs left in the PNG folders. Under the name of a series only the PNGs may stay that this
    run made for it: one of an image that is not verified any more, of a channel or a variant that the series no longer
    has, or on another display range than its group's looks like a current output (KNOWN_ISSUES 31)."""

    def __init__(self):
        self._names = {}                         # folder -> names, read once (a folder can hold thousands)
        self._aside = {}                         # folder -> convert.superseded_names, also read once

    def set_aside(self, row: dict, made=(), look_again: bool = False) -> tuple:
        """Move the PNGs of this series that are not in `made` (paths) to png/_superseded/; nothing is deleted. A PNG
        belongs to the series when it says so: its text "OME-TIFF" names the file of this series. Every other file
        stays. Returns (number moved, [names that could not be moved, or not be read]). A PNG of the series that is not there and lies in
        png/_superseded/ from an earlier run is noted for the manifest of this run: a run that was stopped can have moved
        it (improc.provenance.note_absent). `look_again`: read the folder again, for the PNGs of this run too."""
        from .convert import move_aside, note_absent, superseded_names
        folder = row["out_png_dir"]
        if look_again or folder not in self._names:
            self._names[folder] = dict.fromkeys(os.listdir(nm.lp(folder)) if os.path.isdir(nm.lp(folder)) else ())
            self._aside[folder] = superseded_names(folder)
        made = {os.path.basename(p) for p in made}

        def of_this_series(f, path):
            return (f.startswith(row["out_base"] + "__") and f.lower().endswith(".png") and f not in made
                    and made_of(path, say=True) == os.path.basename(row["out_tif"]))
        n, held = 0, []
        for f in self._names[folder]:
            p = nm.lp(os.path.join(folder, f))
            try:
                if of_this_series(f, p):
                    n += move_aside(p) is not None
            except OSError:                       # on Windows, a file that another program holds open, and also every folder
                if not os.path.isdir(p):
                    held.append(f)
        for f, p in self._aside[folder].items():
            with contextlib.suppress(OSError):    # it lies in _superseded/, where nobody takes it for a current one
                if f not in self._names[folder] and of_this_series(f, nm.lp(p)):
                    note_absent(os.path.join(folder, f), p)
        return n, held


def _num_or_none(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if v == v else None          # NaN (empty CSV cell) -> None


def _text_or_empty(v) -> str:
    """CSV cells come back as NaN when empty; never write 'nan' into a PNG."""
    return "" if v is None or (isinstance(v, float) and v != v) else str(v)


NOT_VERIFIED_VARIANT = "all (conversion not verified)"   # `variant` of the png_skipped.csv row of such a series


def conversion_status(row: dict):
    """Status recorded by STEP 2 in meta/<base>.conversion.json ("ok", "FAILED_VERIFICATION", ...);
    None when the series has no conversion record, "UNREADABLE" when the record cannot be parsed,
    "RECORD_OF_ANOTHER_SOURCE" when it is the record of another source file or series
    (lmproc.convert.recorded_conversion)."""
    from .convert import recorded_conversion
    return recorded_conversion(row)[0]


def render_series(row: dict, cfg: dict, versions: dict, bars: list | None = None,
                  bars_missing: list | None = None, display: dict | None = None,
                  made: list | None = None, other_channels: list | None = None) -> tuple[list, list]:
    """Write all PNG variants for one converted series.
    Returns (png_rows, skipped_rows) for the manifest. When `bars` /
    `bars_missing` lists are given, one row per PNG is appended to them
    (scale_bars.csv / scale_bar_missing.csv). `display`: the plan of the
    series' display group (plan_display_groups), or None for a series in no
    group (rendered on its own percentiles, as before). A member that cannot
    be rendered on its group's range returns no PNG and one skipped row with
    variant GROUP_SKIP_VARIANT. `made`: a list that receives the path of every
    PNG as soon as it is written, also when a later one fails. `other_channels`: a list that receives (variant, before, now) of each merged picture
    that shows other channels or colours than the PNG of an earlier run under the same name (channels_of)."""
    rc = cfg["render"]
    base = row["out_base"]
    # A conversion that failed verification is never rendered: its PNG would look like a good one. STEP 2
    # writes the projection sidecar for it too, so the check is on the conversion record, not on that file.
    cst = conversion_status(row)
    if cst is not None and cst != "ok":
        return [], [dict(base=base, variant=NOT_VERIFIED_VARIANT,
                         reason=f"conversion not verified (status {cst}): no PNG rendered")]
    if cst is None:                               # `convert` was stopped before it wrote the record, or never ran
        raise FileNotFoundError(f"no conversion record of {base}")
    d, pmeta = _projection(row)
    chans = pmeta["channels"]
    tags = [t for t in ("t0", "tmax") if t in d.files and (t == "t0" or rc.get("time_mode") != "first")]
    if display is not None:
        why = display.get("skip") or _member_problem(display, chans, tags, pixel_type(row))
        if why:
            return [], [dict(base=base, variant=GROUP_SKIP_VARIANT, reason=why)]
    label_on = bool(rc.get("label_display_range", False))
    binf = int(d["bin"])
    if not d["t0"].size:
        raise ValueError("the projection that an earlier version wrote for this image has no pixels, because the image has fewer rows or "
                         "columns than were averaged for the display (render.max_png_px): run convert,render for it with --force")
    # Pixel size used for the scale bar: the value written into the OME-TIFF
    # (stored by convert in proj.npz; older npz files lack Y -> catalogue row).
    _e = row.get("enrich")
    enr = json.loads(_e) if isinstance(_e, str) and _e.strip() else (_e if isinstance(_e, dict) else {})
    px = _num_or_none(pmeta.get("physical_size_x_um"))
    py = _num_or_none(pmeta.get("physical_size_y_um", enr.get("physical_size_y_um") or row.get("physical_size_y_um")))
    # where the X value comes from (written with it since the version after 1.1.0; older files: "not recorded")
    px_src = pmeta.get("physical_size_x_source") or SOURCE_NOT_RECORDED
    px_src_txt = PIXEL_SIZE_SOURCE_TEXT.get(px_src, px_src)
    from .convert import recorded_bar_size_check
    size_check, size_note = recorded_bar_size_check(row) or ("", "")         # did a second reading of the file give the same size?
    bars = [] if bars is None else bars
    bars_missing = [] if bars_missing is None else bars_missing
    out_dir = row["out_png_dir"]
    os.makedirs(nm.lp(out_dir), exist_ok=True)
    stacks, timeseries = [(t, d[t]) for t in tags], "tmax" in d.files
    pngs, skipped = [], []
    common = {"Source": row["path"], "Series": str(row["series"]), "OME-TIFF": row["out_tif"],
              "Software": f"lmproc {versions.get('lmproc')} (git {versions.get('git_commit')})",
              "PixelSize_um": f"{px * binf:.6g}" if px else "unknown",             # X; Y apart since known issue 298
              "PixelSize_y_um": f"{py * binf:.6g}" if py else "unknown",
              "PixelSize_source": f"{px_src} ({px_src_txt})",
              "PixelSize_check": f"{size_check}: {size_note}",
              "Construct": _text_or_empty(row.get("construct")),
              "Note": "Display image (auto-scaled, 8-bit). Quantify on the OME-TIFF." if display is None else
                      f"Display image (8-bit) on the display range of group {display['group']} (DisplayRange), "
                      "not auto-scaled. Quantify on the OME-TIFF."}
    extra = {}                  # channel index -> how its range was set (display_ranges.csv, DisplayRange text)

    for tag, P in stacks:
        sfx = "" if not timeseries else ("__t0" if tag == "t0" else "__Tmax")
        proj_txt = ("MIP over Z" if pmeta["size_z"] > 1 else "single plane") + \
            ("" if tag == "t0" else " and T") + (", first time point" if tag == "t0" and timeseries else "")
        if binf > 1:
            proj_txt += f"; {binf}x{binf} block-averaged for display"

        def emit(variant, arr, used):
            fn = os.path.join(out_dir, f"{base}__{variant}{sfx}.png")
            how = [extra.get(u.get("channel"), {}) for u in used]
            more = {}
            if display is not None:
                more["DisplayRange"] = {"group": display["group"], "reference": display["reference"],
                                        "channels": [{"name": u.get("name"), "role": u.get("role"), "lo": u.get("lo"),
                                                      "hi": u.get("hi"), **x} for u, x in zip(used, how)]}
            if label_on:
                srcs = {x.get("range_source") for x in how} - {None}
                if srcs == {RANGE_REFERENCE, RANGE_FIXED}:
                    txt = label_text(RANGE_REFERENCE, display["reference"], None) + " and fixed values"
                elif srcs:
                    txt = label_text(srcs.pop(), (display or {}).get("reference"), (display or {}).get("group"))
                else:
                    txt = RANGE_NATIVE
                arr = burn_label(arr, txt, rc)
                more["DisplayRange_label"] = txt
            # calibrated scale bar on EVERY PNG (or a recorded reason for none)
            arr, rec, why = sbar.bar_for(arr, px, py, binf, rc)
            rec["physical_size_x_source"] = px_src            # scale_bars.csv and scale_bar_missing.csv
            rec["pixel_size_x_check"] = size_check
            if why:
                sb_txt = {"ScaleBar": "none", "ScaleBar_missing_reason": why}
            else:
                sb_txt = {"ScaleBar": "burned in (display copy only)",
                          "ScaleBar_um": f"{rec['scale_bar_um']:g}",
                          "ScaleBar_px": f"{rec['scale_bar_px']:.3f}",
                          "ScaleBar_um_per_px": f"{rec['um_per_px_png']:.6g}",
                          "ScaleBar_calibration": (f"OME PhysicalSizeX {rec['physical_size_x_um']:.6g} um"
                                                   f" ({px_src_txt})"
                                                   f" x bin {binf}" + ("; X/Y anisotropic, X used"
                                                                        if rec.get("anisotropic") else ""))}
            if other_channels is not None and variant in rc["merges"]:
                was, now = channels_of(fn, row["out_tif"]), [f"{u.get('name')} ({u.get('colour')})" for u in used]
                if was is not None and sorted(was) != sorted(now):
                    other_channels.append((variant + sfx, was, now))
            save_png(fn, arr, {**common, "Variant": variant, "Projection": proj_txt,
                               "Channels": used, **sb_txt, **more})
            # after the write: scale_bars.csv and scale_bar_missing.csv have a row only for a PNG that is there
            (bars_missing if why else bars).append(dict(out_folder=row["out_folder"], base=base, variant=variant + sfx,
                                                        png=fn, **({"reason": why} if why else {}), **rec))
            if made is not None:
                made.append(fn)
            sb_cols = dict(scale_bar_um=rec.get("scale_bar_um"), scale_bar_px=rec.get("scale_bar_px"),
                           um_per_px_png=rec.get("um_per_px_png"))
            for u, x in zip(used, how):
                pngs.append(dict(out_folder=row["out_folder"], base=base, variant=variant + sfx,
                                 png=fn, projection=proj_txt, bin=binf, **sb_cols, **u, **x))
            if not used:
                pngs.append(dict(out_folder=row["out_folder"], base=base, variant=variant + sfx,
                                 png=fn, projection=proj_txt, bin=binf, **sb_cols))

        if chans and chans[0].get("role") == "RGB":
            for c in range(P.shape[0]):             # mostly one; a file can hold several colour pictures as channels
                hi, how_ = colour_range(row, stacks[-1][1][c])         # one range for the first time point and the whole series
                hi = int(hi) if hi == int(hi) else hi
                a = np.clip(np.nan_to_num(P[c], nan=0.0) * (255.0 / hi) + 0.5, 0, 255).astype(np.uint8)
                extra[c] = dict(display_group="", range_source=how_, range_reference="", own_lo=0, own_hi=hi, own_percentiles=None)
                emit("rgb" if c == 0 else f"rgb_c{c}", a, [dict(channel=c, name="RGB", colour="native", lo=0, hi=hi,
                     saturated_fraction=float((a >= 255).mean() if hi == 255 else (P[c] >= hi).mean()))])
            continue

        # per-channel display ranges (shared by all variants of this projection): the image's own percentiles,
        # or, for a member of a display group, the range of the group's reference or its fixed grey values
        v, rng, slots = {}, {}, _slots(chans)
        for chn in chans:
            c = chn["index"]
            if chn["role"] in RANGE_ROLES and c < P.shape[0]:
                pct = rc["tl_percentiles"] if chn["role"] == "TL" else rc["fl_percentiles"]
                own_lo, own_hi = display_range(P[c], pct)
                if display is None:
                    lo, hi, used_pct, how_, ref_ = own_lo, own_hi, list(pct), RANGE_OWN, ""
                elif chn["name"] in display["fixed"]:
                    (lo, hi), used_pct, how_, ref_ = display["fixed"][chn["name"]], None, RANGE_FIXED, ""
                else:
                    lo, hi, used_pct = display["ranges"][tag][slots[c]]
                    how_, ref_ = RANGE_REFERENCE, display["reference"]
                v[c] = scale(P[c], lo, hi)
                rng[c] = dict(channel=c, name=chn["name"], role=chn["role"], lo=lo, hi=hi,
                              percentiles=used_pct, saturated_fraction=float((P[c] >= hi).mean()))
                n_not = P[c].size - int(np.isfinite(P[c]).sum())
                if n_not:                        # said only when there are any (display_ranges.csv, text of the PNG)
                    rng[c]["not_finite_px"] = n_not
                fin = P[c][np.isfinite(P[c])]
                if how_ == RANGE_OWN and fin.size and 0 != fin.max() <= lo:        # (nearly) one value: no contrast (known issue 279)
                    rng[c]["all_black_value"] = float(fin.max())
                extra[c] = dict(display_group="" if display is None else display["group"], range_source=how_,
                                range_reference=ref_, own_lo=own_lo, own_hi=own_hi, own_percentiles=list(pct))
        fl = [ch for ch in chans if ch["role"] == "FL" and ch["index"] in v]
        tl = [ch for ch in chans if ch["role"] == "TL" and ch["index"] in v][:1]

        def layer(ch, colour=None):
            col = colour or ch["colour"]
            return (v[ch["index"]], col), {**rng[ch["index"]], "colour": col}

        for mname, spec in rc["merges"].items():
            cols = spec["colours"]
            pick = []
            if "*" in cols:
                pick = list(fl)
                if "TL" in cols:
                    if not tl:
                        skipped.append(dict(base=base, variant=mname + sfx, reason="no transmitted-light channel (would equal merge_noTL)"))
                        continue
                    pick = tl + pick
                if len(fl) < 2 and "TL" not in cols:
                    skipped.append(dict(base=base, variant=mname + sfx, reason=f"{len(fl)} fluorescence channel(s)" + ("; see single-channel PNG" if rc.get("single_channels", True) and fl else "")))
                    continue
                if not fl:
                    skipped.append(dict(base=base, variant=mname + sfx, reason="no fluorescence channel"))
                    continue
            else:
                missing = [col for col in cols if col != "TL" and not any(ch["colour"] == col for ch in fl)]
                if "TL" in cols and not tl:
                    missing.append("TL")
                if missing:
                    skipped.append(dict(base=base, variant=mname + sfx, reason="no channel for " + "+".join(missing)))
                    continue
                pick = (tl if "TL" in cols else []) + [ch for ch in fl if ch["colour"] in cols]
            layers, used = zip(*[layer(ch, "grey" if ch["role"] == "TL" else None) for ch in pick])
            emit(mname, compose(list(layers)), list(used))

        if rc.get("single_channels", True):
            for ch in chans:
                c = ch["index"]
                if c not in v:
                    continue
                stem = f"ch{c:02d}_{nm.safe(ch['name'] or 'unnamed', 30)}"
                if ch["role"] == "FL":
                    (lv, col), u = layer(ch)
                    emit(f"{stem}_{col}", compose([(lv, col)]), [u])
                (lv, _), u = layer(ch, "grey")
                emit(f"{stem}_grey", compose([(lv, "grey")]), [u])
    return pngs, skipped
