# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
lmproc.qc.guards -- checks that the QC steps run before they write or build on anything.

Purpose
    refuse_inside_repository()
        Every output folder of a QC step must lie outside the code repository (the folder that holds the lmproc
        package), as the main command line (python -m lmproc) already requires for its own outputs. A folder inside
        the repository is refused with ConfigError, which python -m lmproc.qc reports as exit code 2 before anything
        is written.
    intensity_hard_checks()
        intensity-report writes <intensity folder>/qa_checks.json with the hard checks that failed. The steps that
        build on the intensity tables (consolidate, review-select, review-sheets, avg-thumbnails, avg-build, avg-summary)
        call this function and refuse to run (exit code 1, one line) when that record lists a failed hard check. Since
        1.4.1 they refuse as well when intensity-metrics recorded a failed comparison (verification_summary.json), and when
        the record of intensity-report was made from other tables than the present ones (SHA-256 in checked_tables). When
        the record does not exist the steps run as before and print that the tables were used without that check.
    flags_of_other_tables()
        intensity-flags and flim-flags keep the cells of tables 03 and 04 that decide their flags in inputs_of_flags.csv. When one of
        them was changed since, intensity_hard_checks() refuses, and consolidate does so for the lifetime flags, too.
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import re

from lmproc.qc.config import ConfigError
from lmproc.qc.steps import run_again


def repository_root() -> str:
    """The folder that contains the lmproc package (the root of the code repository in a clone)."""
    import lmproc
    return os.path.dirname(os.path.dirname(os.path.abspath(lmproc.__file__)))


def refuse_inside_repository(folders: dict) -> None:
    """folders: {argument label: output folder}. Raises ConfigError naming every folder that lies inside the
    code repository; empty or missing values are ignored (the step's own argument checks deal with them)."""
    from lmproc.cli import _inside      # the same test the main command line applies to its output folders
    repo = repository_root()
    bad = [f"{label} ({path})" for label, path in folders.items()
           if isinstance(path, str) and path.strip() and _inside(path, repo)]
    if bad:
        raise ConfigError(f"output folder inside the code repository ({repo}): {'; '.join(bad)}; "
                          "choose a folder outside it")


def pixel_size_for_bar(tif: str, stated) -> float:
    """The pixel size in um that a scale bar of this image may be drawn with. `stated`: pixel_size_um_xyz of table 01
    ('x;y;z') or its first value. ValueError, with the reason, when there is none, when the pixels are not square within
    1 % (a bar would be right in one direction only), when the table and the OME-TIFF differ by more than 1 %, when the OME-TIFF states
    no size (convert leaves out one that is no length, and `render` draws no bar either: the number in the table is then one that nothing
    confirms), or when an earlier version of ImProc wrote the OME-TIFF and nothing has compared its size with the source file since
    (lmproc.qc.earlier_sizes)."""
    import math
    import tifffile
    from lmproc.qc.earlier_sizes import why_no_bar
    from lmproc.verify import ome_xml_facts
    if why := why_no_bar(tif):
        raise ValueError(why)
    part = [] if stated is None else [p.strip() for p in str(stated).split(";")]
    num = [None if p.lower() in ("", "nan", "none") else float(p) for p in part[:2]]
    x, y = (num + [None, None])[:2]
    with tifffile.TiffFile(tif) as tf:
        xml = tf.ome_metadata
    size = ome_xml_facts(xml)["physical_um"] if xml else {}
    fx, fy = size.get("x"), size.get("y")
    for ax, a, b in (("X", x, fx), ("Y", y, fy)):
        if a is not None and b is not None and not math.isclose(a, b, rel_tol=0.01):
            raise ValueError(f"table 01 gives the pixel size {ax} {a:g} um, the OME-TIFF {b:g} um")
    if fx is None and x is not None:
        raise ValueError(f"the OME-TIFF states no pixel size, so nothing confirms the {x:g} um of table 01")
    x, y = fx if x is None else x, fy if y is None else y
    if x is None or not math.isfinite(x) or x <= 0:
        raise ValueError(f"no usable pixel size ({stated})")
    if y is not None and not math.isclose(x, y, rel_tol=0.01):
        raise ValueError(f"the pixels are not square ({x:g} x {y:g} um)")
    return x


def bar_length(width_um: float):
    """The largest round length (um) up to 30 % of the width of the picture; ValueError when none fits."""
    fit = [v for v in (0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000, 5000, 10000, 20000,
                       50000) if v <= 0.3 * width_um]
    if not fit or fit[-1] < 0.1 * width_um:
        raise ValueError(f"no round length suits a picture {width_um:g} um wide")
    return fit[-1]


CHECKED_TABLES = ("intensity_flags.csv", "per_image_channel_metrics.csv")    # their SHA-256 goes into qa_checks.json


NOT_FINISHED = ("intensity-metrics was stopped, or could not write one of its tables, so the tables can be those of earlier images: "
                "run intensity-metrics and the steps after it again")


def begin_metrics(out: str) -> None:
    """Say in verification_summary.json that intensity-metrics has begun: it writes the whole record at its end. Up to 1.4.2 a run that could not write
    its table (open in a spreadsheet program) left the record of the run before, and the next steps used the old numbers (known issue 626)."""
    with open(os.path.join(out, "verification_summary.json"), "w", encoding="utf8") as fh:
        json.dump({"unfinished": True}, fh)


def metrics_not_verified(intensity_dir: str):
    """What the comparison of intensity-metrics with the tables of lmproc found wrong (verification_summary.json), in words,
    or None: nothing, or no such file. The step that found it ended with exit code 1."""
    p = os.path.join(intensity_dir, "verification_summary.json")
    if not os.path.exists(p):
        return None
    try:
        with open(p, encoding="utf8") as fh:
            v = json.load(fh)
        if v.get("unfinished"):
            return NOT_FINISHED
        found = [f"{v[k]} {what}" for k, what in (("n_errors", "item(s) failed"), ("n_mismatch", "statistic(s) differ from lmproc")) if v.get(k)]
        if v.get("other_status"):
            found.append(f"rows not compared {v['other_status']}")
        if v.get("items_not_compared") or v.get("n_items_compared") != v.get("n_items_done"):
            found.append("item(s) of which nothing was compared")
    except (OSError, ValueError, AttributeError, TypeError) as e:
        return f"{p} cannot be read ({type(e).__name__}: {e})"
    return f"{'; '.join(found)} ({p})" if found else None


def same_place(a, b) -> bool:
    """Whether two paths of an OME-TIFF have the same session folder, `tif` and name, for paths of Windows as well: these stay when a whole archive is
    moved. The name alone says too little: two session folders can hold files of one name (known issue 658)."""
    a, b = (re.split(r"[\\/]+", os.path.normcase(str(p)))[-3:] for p in (a, b))
    n = min(len(a), len(b))                         # one of them can be a shorter, relative path
    return a[-n:] == b[-n:]


def no_copies(t) -> list:
    """Items that dup-apply marked as identical to another image, and whose pixels are not, by the two conversion records: the right file took the place of a
    wrong copy, and dup-hash was left out (known issue 646). t: table 04."""
    from lmproc.qc.averages_thumbnails import image_of
    from lmproc.qc.duplicates import _ROLE
    if not {"unit_role", "parent_item"} <= set(t):
        return []
    tif, out = dict(zip(t["item_id"], t["tif_path"])), []
    for item, role, parent in zip(t["item_id"], t["unit_role"], t["parent_item"]):
        if isinstance(role, str) and re.fullmatch(_ROLE, role) and parent in tif:
            a, b = image_of(tif[item]), image_of(tif[parent])
            if a and b and a != b:
                out.append(f"{item} of {parent}")
    return out


def other_settings(qc: str, item: str, measured: dict, acq) -> bool:
    """Whether a name, an emission class or an exposure time of table 03 (acq: its fluorescence channels) is not the one that intensity-metrics used."""
    from lmproc.qc.intensity_metrics import of_another_table_03, table_03
    now = table_03(acq[acq["item_id"] == item])
    if "table_03" not in measured:                  # 1.3.1 or earlier
        return of_another_table_03(measured, now, measured["source_identity"]["stats_csv_path"])
    rows = lambda t: {c: [plain(v or "", column) for v, column in zip(cells, ("name", "em_class", "exposure_s"))] for c, cells in t.items()}      # the exposure with 6 digits: a spreadsheet program can save fewer than were there
    return rows(measured["table_03"]) != rows(now)


def other_images(qc: str, intensity_dir: str) -> str:
    """A text that begins with "refused" when the measurements are not those of tables 03 and 04 as they are now, so that a flag would be that of another image or
    channel; "" otherwise. (1) The image of table 04 is not the one that intensity-metrics measured: it was converted again from another file, or replaced, or the
    table names another one (known issues 623 and 645). Compared are the planes that the conversion record names and those of <intensity>/_cache/<item>.json; for an
    image without a record, and a cache of an earlier version, the size of the OME-TIFF, and session folder and name when the path is another one. An archive that was
    moved has the same planes, sizes, session folders and names. (2) Table 03 has another name, class or exposure for a channel (known issue 644). (3) A copy is no copy (known issue 646)."""
    import pandas as pd
    from lmproc.qc.averages_thumbnails import IMAGE_MEASURED, image_of
    from lmproc.qc.schema import FL_CLASSES, ID_DTYPES
    table, other, settings = os.path.join(qc, "04_control_assignment.csv"), [], []
    if not os.path.exists(table):
        return ""
    t = pd.read_csv(table, low_memory=False, dtype=ID_DTYPES)
    if not {"item_id", "tif_path"} <= set(t):
        return ""
    three, acq = os.path.join(qc, "03_acquisition_settings_per_channel.csv"), None
    if os.path.exists(three):
        acq = pd.read_csv(three, low_memory=False, dtype=ID_DTYPES)
        acq = acq[acq["em_class"].isin(FL_CLASSES)] if "em_class" in acq else None
    without = t["assessability"].astype(str).str.contains("not converted") if "assessability" in t else [False] * len(t)     # intensity-metrics leaves these out
    for item, tif, left_out in zip(t["item_id"], t["tif_path"], without):
        if left_out:
            continue
        try:
            with open(os.path.join(intensity_dir, "_cache", f"{item}.json"), encoding="utf8") as fh:
                measured = json.load(fh)
            size = measured["source_identity"].get("tif_size")
            moved = os.path.normcase(str(measured.get("tif_path"))) != os.path.normcase(str(tif))
            renamed = moved and not same_place(measured.get("tif_path"), tif)
            if not os.path.exists(tif):
                is_other = renamed                  # the archive is not here: only the paths can be compared
            else:
                was, now = measured.get(IMAGE_MEASURED), image_of(tif)
                is_other = was != now if was and now else renamed or size not in (None, os.path.getsize(tif))
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue                                # not measured: nothing to compare
        if is_other:
            other.append(str(item))
            continue
        try:
            if acq is not None and other_settings(qc, item, measured, acq):
                settings.append(str(item))
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
    some = lambda v: f"{', '.join(v[:12])}{', ...' if len(v) > 12 else ''}"
    if other:
        return (f"refused: {len(other)} image(s) are not those that intensity-metrics measured (converted again, replaced, or another tif_path in table 04): {some(other)}. "
                f"{run_again(qc, 'image')}")
    if settings:
        return (f"refused: the name, the emission class or the exposure time of a channel in table 03 was changed after intensity-metrics measured {len(settings)} image(s): "
                f"{some(settings)}. {run_again(qc, 'intensity-metrics')}")
    if copies := no_copies(t):
        return (f"refused: table 04 marks image(s) as identical to another one, and their pixels are not (one of the two was replaced, or the decision in duplicates/duplicate_sets.csv is wrong): {some(copies)}. "
                f"{run_again(qc, 'image')}")
    return ""


# What decides the flags, of the two tables that the study writes: {step: {table: columns}}. Names, dates and labels that are only copied are not
# here: consolidate takes them from table 04 as it is now. INPUTS_OF_FLAGS is written beside the flags (known issue 477).
INPUTS_OF_FLAGS = "inputs_of_flags.csv"
DECIDE = {
    "intensity-flags": {
        "04_control_assignment.csv": ("series_class", "parent_item", "unit_role", "ch_family", "reference_class", "expected_colour", "expected_channels",
                                      "secondary_channels", "channel_map_status", "assessability", "control_tier", "control_items"),
        "03_acquisition_settings_per_channel.csv": ("name", "em_class", "exposure_s", "sig_strict", "sig_relaxed")},
    "flim-flags": {
        "04_control_assignment.csv": ("flim", "flim_no_stored_decay", "parent_item", "unit_role", "treatment", "reference_class", "expected_channels", "assessability"),
        "03_acquisition_settings_per_channel.csv": ("em_class", "excitation", "detector", "acq_date", "band_begin_nm", "band_end_nm", "objective")}}


# The columns that hold numbers. All others are text: 001 is not 1, and the plant lines 2_11 and 21_1, or the clones 1E3 and 10E2, are two, though Python
# reads each pair as one number (known issue 659).
NUMBERS = ("channel", "expected_channels", "secondary_channels", "exposure_s", "band_begin_nm", "band_end_nm")
ID_COLUMNS = ("parent_item", "control_items")


def plain(v, column) -> str:
    """A cell of a table in one way, however a program has written it: see deciding_cells()."""
    parts = [p.strip() for p in str(v).split(";")]
    if column == "control_tier":                # the words behind the code decide nothing
        return parts[0].split(" ")[0].rstrip(":")
    if column == "acq_date":                    # 2000-01-01 and the 1/1/2000 or 01.01.2000 of a spreadsheet, where only one day can be meant
        m = re.fullmatch(r"(\d{4})-(\d\d?)-(\d\d?)(?: 00:00(?::00)?)?", parts[0]) or re.fullmatch(r"(?P<a>\d\d?)[/.](?P<b>\d\d?)[/.](?P<y>\d{4})", parts[0])
        if m and "y" in m.groupdict():
            a, b = int(m["a"]), int(m["b"])
            return f"{m['y']}-{'-'.join(f'{x:02d}' for x in ((a, b) if a == b else (b, a) if a > 12 else (a, b) if b > 12 else (0, 0)))}" if a == b or max(a, b) > 12 else parts[0]
        return "-".join(f"{int(x):02d}" for x in m.groups()) if m else parts[0]
    for k, p in enumerate(parts if column not in ID_COLUMNS else ()):
        try:
            if column not in NUMBERS or "_" in p:
                raise ValueError
            x = float(p)
            parts[k] = f"{x:.12g}" if x.is_integer() else f"{x:.6g}"
        except ValueError:                      # 5.0 for 5: pandas and spreadsheets write a column of whole numbers with an empty cell so
            parts[k] = p.lower() if p.lower() in ("true", "false") else re.sub(r"^(\d+)\.0+$", r"\1", p)
    return ";".join(parts)


def deciding_cells(qc: str, step: str) -> dict:
    """{(table, item, channel or "", column): text} of the cells of tables 03 and 04 from which `step` makes its flags. Only filled cells, so
    that an empty column that is added or removed is no change; numbers are written in one way (0, 0.0 and " 0" are the same channel), decimal
    ones with 6 digits, and true and false in small letters: a spreadsheet writes FALSE for False and fewer digits. For flim-flags only the FLIM
    images, and the images that they were made from (`parent_item`), which tell whether two references are one acquisition. The order of
    control_items counts: of two copies whose original is not in the list, the first stands for it."""
    import pandas as pd
    from lmproc.qc.schema import ID_DTYPES
    out, flim, parents = {}, None, set()
    for table, columns in DECIDE[step].items():
        t = pd.read_csv(os.path.join(qc, table), low_memory=False, dtype={**{c: str for c in columns}, **ID_DTYPES, "channel": str})
        if step == "flim-flags":
            if flim is None:                        # table 04 comes first
                flim = set(t.loc[t["flim"] == "y", "item_id"])
                above, todo = dict(zip(t["item_id"], t["parent_item"])) if "parent_item" in t else {}, set(flim)
                while todo:                         # also over several steps: a copy of a crop of an image
                    todo = {above.get(i) for i in todo} & set(above) - flim - parents
                    parents |= todo
                out.update({(table, i, "", "item_id"): "listed" for i in parents})
                out.update({(table, i, "", "parent_item"): plain(above[i], "parent_item") for i in parents if above[i] == above[i]})
            t = t[t["item_id"].isin(flim)]
        channel = [plain(c, "channel") for c in t["channel"]] if "channel" in t else [""] * len(t)
        out.update({(table, i, c, "item_id"): "listed" for i, c in zip(t["item_id"], channel)})
        for column in columns:
            if column == "name" and {"name", "em_class"} <= set(t):        # only the name of a fluorescence channel is compared with that of another image
                t = t.assign(name=t["name"].where(t["em_class"].notna()))
            if column in t:
                out.update({(table, i, c, column): plain(v, column) for i, c, v in zip(t["item_id"], channel, t[column]) if v == v and str(v).strip()})
    return out


MEASURED = ("per_image_channel_metrics.csv", "per_image_channel_ratios.csv", "per_image_mask.csv")     # the tables of intensity-metrics from which the flags are made


def measured_tables(step: str, folder: str) -> dict:
    """{(table, "", "", "cells"): SHA-256} of the tables of MEASURED in `folder`, in the form of deciding_cells(); {} for the lifetime flags."""
    return {(t, "", "", "cells"): cells_sha256(os.path.join(folder, t)) for t in MEASURED if step == "intensity-flags"}


IMAGE_READ = "image_sha256"


def images_read(qc: str, step: str) -> dict:
    """{(table 04, item, "", IMAGE_READ): SHA-256 of its planes} of the FLIM images whose conversion record says it, for the lifetime flags (known issue 648); {} for
    those of intensity, of which other_images() asks the measurements."""
    import pandas as pd
    from lmproc.qc.averages_thumbnails import image_of
    from lmproc.qc.schema import ID_DTYPES
    if step != "flim-flags":
        return {}
    t = pd.read_csv(os.path.join(qc, TABLE_04), low_memory=False, dtype=ID_DTYPES)
    if not {"flim", "tif_path"} <= set(t):
        return {}
    t = t[t["flim"] == "y"]
    return {(TABLE_04, i, "", IMAGE_READ): sha for i, p in zip(t["item_id"], t["tif_path"]) if (sha := image_of(p))}


def write_inputs_of_flags(qc: str, step: str, folder: str) -> None:
    """Keep the cells and the measurements from which the flags in `folder` were made, for flags_of_other_tables()."""
    import pandas as pd
    rows = [(*k, v) for k, v in sorted({**deciding_cells(qc, step), **measured_tables(step, folder), **images_read(qc, step)}.items())]
    pd.DataFrame(rows, columns=["table", "item_id", "channel", "column", "value"]).to_csv(os.path.join(folder, INPUTS_OF_FLAGS), index=False)


def flags_of_other_tables(qc: str, step: str, folder: str):
    """(refusal, note): the refusal names the cells of tables 03 and 04 that were changed since `step` made the flags in `folder`: a
    reference that was marked as not assessable would still set the threshold beside a table that excludes it. The note says that nothing
    can be compared (flags of an earlier version, or no tables in `qc`)."""
    import pandas as pd
    p = os.path.join(folder, INPUTS_OF_FLAGS)
    if any(not os.path.exists(os.path.join(qc, t)) for t in DECIDE[step]):
        return None, None
    if not os.path.exists(p):
        return None, (f"note: {p} is missing (the flags are those of an earlier version), so it is not known whether tables 03 and 04 were changed "
                      f"after {step}: run {step} and the steps after it again if they were")
    t = pd.read_csv(p, dtype=str, keep_default_na=False)
    was, now = {tuple(r[:4]): r[4] for r in t.itertuples(index=False, name=None)}, deciding_cells(qc, step)
    seen, there = {k: was.pop(k) for k in list(was) if k[3] == IMAGE_READ}, images_read(qc, step)
    if other := [k[1] for k, v in seen.items() if there.get(k, v) != v]:       # an archive that is not here, and flags of an earlier version, show nothing
        return (f"refused: {len(other)} FLIM image(s) are not those that {step} read (converted again, or replaced): {', '.join(other[:12])}"
                f"{', ...' if len(other) > 12 else ''}. {run_again(qc, 'image')}"), None
    new = [k[0] for k, v in measured_tables(step, folder).items() if was.pop(k, v) != v]       # a file of an earlier version does not hold them
    if new:
        return (f"refused: {', '.join(new)} changed after {step} made the flags from it. {run_again(qc, step)}"), None
    changed = [k for k in sorted(set(was) | set(now)) if was.get(k) != now.get(k)]
    new = {k[:3] for k in changed if k[3] == "item_id"}              # a row that is new or gone is named once, not for each of its cells
    changed = [k for k in changed if k[3] == "item_id" or k[:3] not in new]
    if not changed:
        return None, None

    # a new image, and the columns of table 03 on which the measurements depend (intensity_metrics.table_03), need intensity-metrics first (known issue 644)
    first = "intensity-metrics" if step == "intensity-flags" and any(k[3] in ("item_id", "name", "em_class", "exposure_s") for k in changed) else step

    def say(k):
        table, item, channel, column = k
        where = f"{item}{f' channel {channel}' if channel else ''} in table {table[:2]}"
        if column == "item_id":
            return f"{where}: {'new' if k in now else 'gone'}"
        return f"{where}, {column}: '{was.get(k, '')}' then, '{now.get(k, '')}' now"
    return (f"refused: {len(changed)} cell(s) that decide the flags were changed after {step} made them: {'; '.join(map(say, changed[:6]))}"
            f"{'; ...' if len(changed) > 6 else ''}. {run_again(qc, first)}"), None


# The tables that `consolidate` joins into treatment_flags.csv, and the file in which it keeps their SHA-256 (known issue 577)
JOINED = ("intensity/intensity_flags.csv", "flim/flim_flags.csv", "flim/flim_flags_sensitivity.csv", "visual_review/visual_review_unblinded.csv",
          "visual_review/visual_review_round2_unblinded.csv")
INPUTS_OF_CONSOLIDATE = "inputs_of_consolidate.csv"


def cells_sha256(path: str) -> str:
    """SHA-256 of the cells of a table; "" when it is not there. Not of the bytes: see joined_tables()."""
    if not os.path.exists(path):
        return ""
    with open(path, encoding="utf-8-sig", newline="") as fh:
        rows = [r for r in csv.reader(line for line in fh if not line.startswith("#")) if any(c.strip() for c in r)]
    return hashlib.sha256(json.dumps(rows).encode()).hexdigest()


# The columns that consolidate copies from table 04 and that decide no flag: names, dates and labels by which images are counted (known issue 631)
COPIED = ("acq_date", "session_folder", "image_name", "organism", "instrument", "ch_family", "series_class", "unit_role", "parent_item", "treatment", "reference_class",
          "treatment_source", "expected_colour", "expected_channels", "expected_channel_names", "expected_band_nm", "channel_map_status", "assessability", "control_tier", "flim")
TABLE_04 = "04_control_assignment.csv"


def copied_sha256(qc: str) -> str:
    """SHA-256 of the columns COPIED of table 04, item by item in the order of their ids; "" without the table. An empty column that is added or removed
    is no change, nor is TRUE for True or 1.0 for 1."""
    import pandas as pd
    p = os.path.join(qc, TABLE_04)
    if not os.path.exists(p):
        return ""
    t = pd.read_csv(p, dtype=str, keep_default_na=False, low_memory=False)

    def plain(v):
        v = " ".join(v.split())
        return v.lower() if v.lower() in ("true", "false") else re.sub(r"^(\d+)\.0+$", r"\1", v)
    rows = sorted([i, [[c, plain(v)] for c, v in zip(COPIED, cells) if v.strip()]] for i, *cells in zip(t["item_id"], *(t[c] if c in t else [""] * len(t) for c in COPIED)))
    return hashlib.sha256(json.dumps(rows).encode()).hexdigest()


def joined_tables(qc: str) -> dict:
    """{table: SHA-256 of its cells} of the tables of JOINED as they are now; "" for one that is not there. Not of the bytes: a spreadsheet that
    saves a table again writes other ends of lines, and the lines with # at the head of a table name the version. Of table 04 the columns COPIED."""
    return {**{t: cells_sha256(os.path.join(qc, *t.split("/"))) for t in JOINED}, TABLE_04: copied_sha256(qc)}


def write_joined_tables(qc: str, joined: dict) -> None:
    """Keep what consolidate has read, for consolidate_left_out()."""
    import pandas as pd
    pd.DataFrame(list(joined.items()), columns=["table", "sha256_of_cells"]).to_csv(os.path.join(qc, INPUTS_OF_CONSOLIDATE), index=False)


def consolidate_left_out(qc: str) -> str:
    """Why treatment_flags.csv is not that of the flags and scores of now, as a text that begins with "refused"; "" when it is. Of one that an earlier
    version made, which kept no INPUTS_OF_CONSOLIDATE, the intensity flags themselves are compared, and so are the flags of FLIM."""
    import pandas as pd
    p = os.path.join(qc, INPUTS_OF_CONSOLIDATE)
    if not os.path.exists(p):
        joined, other = os.path.join(qc, "treatment_flags.csv"), []
        if not os.path.exists(joined):
            return ""
        was = pd.read_csv(joined, dtype=str, keep_default_na=False)
        for table, column, copy in ((JOINED[0], "flag", "intensity_flag"), (JOINED[1], "flim_flag", "flim_flag")):
            f = os.path.join(qc, *table.split("/"))
            if os.path.exists(f) and copy in was:
                now = pd.read_csv(f, dtype=str, keep_default_na=False, comment="#")
                if {"item_id", column} <= set(now) and any(dict(zip(was["item_id"], was[copy])).get(i, "") != v for i, v in zip(now["item_id"], now[column])):
                    other.append(table)
        return "" if not other else (f"refused: {', '.join(other)} holds other flags than treatment_flags.csv, which an earlier version made. "
                                     f"{run_again(qc, 'consolidate')}")
    t = pd.read_csv(p, dtype=str, keep_default_na=False)
    was, now = dict(zip(t["table"], t["sha256_of_cells"])), joined_tables(qc)
    changed = [k for k in (*JOINED, TABLE_04) if k in was and was[k] != now[k]]
    return "" if not changed else (f"refused: {', '.join(changed)} changed after consolidate joined them, so treatment_flags.csv holds the flags, scores or names "
                                   f"of before. {run_again(qc, 'consolidate')}")


def intensity_hard_checks(intensity_dir: str):
    """Result of the hard checks of intensity-report for the tables in intensity_dir.

    Returns (refusal, note). refusal is a one-line text when <intensity_dir>/qa_checks.json lists a failed hard
    check, cannot be read, does not state the result or was made from other tables, or when intensity-metrics recorded a
    failed comparison, or when tables 03 or 04 were changed after the flags were made; the calling step prints it and exits with 1. Otherwise
    refusal is None and note says whether the checks passed or the record does not exist."""
    refusal, note = _hard_checks(intensity_dir)
    if refusal:
        return refusal, note
    refusal, more = flags_of_other_tables(os.path.dirname(os.path.abspath(intensity_dir)), "intensity-flags", intensity_dir)
    return (refusal, None) if refusal else (None, f"{note}\n{more}" if more else note)


def _hard_checks(intensity_dir: str):
    """intensity_hard_checks() without the comparison of tables 03 and 04."""
    p = os.path.join(intensity_dir, "qa_checks.json")
    wrong = metrics_not_verified(intensity_dir)
    if wrong and not os.path.exists(p):
        return (f"refused: the check of the measurements by intensity-metrics failed: {wrong}; correct the cause and run "
                "intensity-metrics and the steps after it again"), None
    if not os.path.exists(p):
        return None, (f"note: intensity-report check record not found ({p}); the intensity tables are used "
                      "without the intensity-report hard checks")
    try:
        with open(p, encoding="utf8") as fh:
            record = json.load(fh)
        failed, checked = record.get("hard_checks_failed"), record.get("checked_tables")
    except (OSError, ValueError, AttributeError) as e:
        return f"refused: intensity-report check record {p} cannot be read ({type(e).__name__}: {e})", None
    if failed is None:
        return f"refused: intensity-report check record {p} does not state the result of the hard checks", None
    if failed:
        return (f"refused: intensity-report hard checks failed ({', '.join(sorted(failed))}; {p}); "
                "correct the cause and re-run intensity-report before building on these intensity tables"), None
    if wrong:                                       # the record that says "passed" is one of earlier tables
        return (f"refused: the check of the measurements by intensity-metrics failed: {wrong}; correct the cause and run "
                "intensity-metrics and the steps after it again"), None
    if not isinstance(checked, dict):               # written by 1.4.0 or earlier
        return None, (f"intensity-report hard checks passed ({p}); this record does not say which tables were checked: run "
                      "intensity-report again if intensity-metrics or intensity-flags has run since")
    from improc.provenance import file_sha256
    other = [n for n, sha in checked.items() if not os.path.exists(os.path.join(intensity_dir, n))
             or file_sha256(os.path.join(intensity_dir, n)) != sha]
    if other:
        return (f"refused: {', '.join(other)} changed after intensity-report checked it ({p}): run intensity-report again"), None
    return None, f"intensity-report hard checks passed ({p})"
