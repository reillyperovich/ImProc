# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
lmproc.catalog - STEP 1. Discover, classify and describe every image file.

Reads the source folders (read-only) and writes, into <work_dir>:
    catalog_files.csv    one row per file found (every extension), with its
                         class and the reason for it
    catalog_series.csv   one row per image series: dimensions, dtype, pixel
                         size, channel table, dates, action (convert / skip:...
                         / hold:NODATE / hold:PATH_TOO_LONG), output folder
                         and file names
    access_denied.csv    folders that could not be listed (e.g. ACL denied);
                         recorded, never treated as absent
    excluded_paths.csv   folders pruned by exclude_paths / exclude_dir_names
    duplicates.csv       content-identical copies (and same-relative-path
                         copies across roots) with the canonical copy used
    derived_not_reprocessed.csv  edited TIFFs + LAS X derived series, listed
                         with their parent acquisition, NOT converted
    folder_date_issues.csv folder-name dates matching no image + NODATE series
    path_too_long.csv    series that are not converted because their output
                         paths would be too long for Windows, and by how much
    sessions.csv         (in config_dir) proposed (session folder, date) ->
                         organism code + description; a human confirms/edits
                         this file and re-runs `catalog`, which keeps the edits.
                         What was confirmed up to 1.4.0 goes to the day that
                         Zeiss .lsm images have since 1.4.1 (lsm_names.py); the
                         table as it was stays as sessions_up_to_1.4.0.csv, and
                         lsm_names_up_to_1.4.0.csv lists the images
    date_crosscheck: name_date_agrees column of catalog_series.csv

FILE CLASSES
    raw            vendor container with pixel data (.vsi with its .ets
                   folder, .lif, .oif with its '<name>.oif.files' companion
                   folder, .oib, .oir, .czi, .nd2)
    deconvolved    vendor container produced by deconvolution (stem ends with
                   a configured suffix, e.g. _5ADVMLE, _deconvo)
    cs_projection  cellSens projection exported as its own .vsi (stem ends
                   with a configured suffix, default '_Maximum_Z'; pixels are
                   embedded in the .vsi). Converted losslessly, flagged
                   __CSMIP (+ __DECON when the projected image is a
                   deconvolution) and filed with its raw parent.
    header_only    .vsi whose _<stem>_/stack*/ .ets pixel folder is absent or
                   holds no full-resolution image (only the cellSens
                   thumbnail is readable). Listed in missing_pixel_data.csv.
    duplicate      (a) same CONTENT as another container (SHA-256 of every
                   pixel-bearing file; lmproc.dedupe) - e.g. backup copies
                   under the same root; or (b) same relative path under >1
                   source root (the copy with the most pixel bytes is used).
                   Never converted; duplicates.csv names the canonical copy.
                   (c) same PIXEL files, different header (.vsi re-saved by
                   cellSens: identical .ets; .oif: identical .tif planes);
                   (d) every convertible series has identical DECODED pixels
                   in another container (decoded_series_duplicates), or every
                   LIF image is in another .lif (lif_series_duplicates).
                   Column duplicate_relation names the rule ('same-file-through-a-
                   link': no second copy); a container
                   whose copy differs in content but sits at the same session
                   path is KEPT and flagged 'same-session-path-different-
                   content' (or '...-incomplete-copy' when it lacks pixels).
                   So is one with the same pixels and another pixel size
                   ('same-pixels-OTHER-PIXEL-SIZE (kept)').
    Series-level duplicates (action 'skip:duplicate-series', column
                   duplicate_of): images of a LAS X project present in another
                   .lif (pixel memory block SHA-256) and cellSens/FluoView
                   series with identical decoded planes in another container.
    derived_tif    .tif/.tiff already exported/edited by a person; listed,
                   not reprocessed (second-generation images). Classified BY
                   EXTENSION ONLY (never opened with Bio-Formats), except
                   the .tif planes inside a FluoView '<name>.oif.files'
                   folder, which are sidecars of their .oif.
    unreadable     Bio-Formats could not open it (message recorded)
    sidecar        .ets (part of a .vsi), .lifext (part of a .lif), every file
                   of a '<name>.oif.files' folder (part of the .oif)
    other          everything else (.txt, .db, loose .png/.jpg/.bmp exports
                   - by extension, not probed). A file of a microscope format
                   that LmProc does not read (NOT_READ_EXT) is named in run.log.

SESSIONS (column `session`)
    The first path component below the source root, except that components
    matching `session_containers` (regular expressions, e.g. '(?i)^backup_')
    are containers of sessions and are skipped: the session of
    '<root>/backup_2030_01/2030_01_05_experiment_a/x.vsi'
    is '2030_01_05_experiment_a' (session_container records the
    skipped part). `rel_in_session` is the path below the session folder;
    (session, rel_in_session) identifies "the same file" across copies.
    A file that lies directly in a source folder (or directly in a session
    container) has no session folder: `session` stays empty, and the file
    is named as its own session for the output folder (`name_session` =
    the file's stem, rule 'own-file'). Two such files therefore never share
    an output folder unless their stems give the same description.

DATES OF OLYMPUS FLUOVIEW FILES
    FluoView writes no OME AcquisitionDate; '[Acquisition Parameters Common]
    ImageCaputreDate' (sic) is the LOCAL wall-clock time of the acquisition
    PC, without a zone. It is used as the local date directly (date_source
    'metadata(FluoView ImageCaputreDate, local)'); it is never shifted by
    the UTC -> local conversion applied to cellSens / LAS X stamps.

DATES OF ZEISS .lsm FILES (since 1.4.1)
    Sample0Time of the scan settings is the clock of the microscope's
    computer, too: in all nine public records where the names of the files or
    their archive show the clock, it is the local time (known issue 164).
    It is used as the local date directly (date_source
    'metadata(Zeiss Sample0Time, local)'), and acq_utc stays empty.

DATES OF NIKON .nd2 FILES (since 1.5)
    Bio-Formats gives none. NIS-Elements stores the beginning of the recording
    as a Julian day in UTC (lmproc.nd2_facts), which is taken as the time of any other format is (date_source
    'metadata(NIS-Elements, UTC)'). When the text date of the file is another
    time, date_source says so. A file whose Julian day is missing or cannot be
    right is filed under the day of its text, when that can be one day only
    (date_source 'metadata(NIS-Elements text, local); ...').

SERIES CLASSES (column series_class; a .lif file holds many series)
    lasx_derived   LAS X analysis products stored inside a .lif (LISTED, NOT
                   CONVERTED; config `lasx_derived`). Rule, from the
                   LIF XML element tree read with liffile:
                     1. the image element sits BELOW another image element
                        (liffile `parent_image` is not None). LAS X stores FLIM
                        analysis outputs (Intensity, Fast Flim, Standard
                        Deviation, Phasor *, Flim* fit maps, Pattern Matching
                        Scatter Plot, IRF ...) as children of the acquisition's
                        FLIM element; or
                     2. a top-level image whose name matches
                        `lasx_derived.name_patterns` (default ' separated' or
                        ' separated <n>' at the end of the name:
                        LAS X separation output - Gray channels without any
                        detector ChannelProperty).
                   Fallback without liffile structure: a Bio-Formats series
                   name 'A/B/...' whose first component is another series
                   of the same file. Parent acquisition = the top-level
                   ancestor image (rule 1) or the image named by the prefix
                   (rule 2; recorded as not found when absent).
    thumbnail      small overview of a cellSens .vsi, or small picture of the label or the slide of a .czi, beside a full image (skipped)
    otherwise the file class.

LEICA .lif IMAGE NAMES AND TILE SCANS (lmproc.naming.resolve_image)
    The k-th Bio-Formats series of a name is matched to the LAS X image it
    belongs to; names are compared without leading and trailing spaces. A
    LAS X tile scan is one image with a tile dimension that Bio-Formats lists
    as one series per tile. Tile 1 takes the image's channel descriptions as
    any image does; tiles 2 to N inherit the channel descriptions of tile 1 of
    the same scan when the channel counts are equal, and their channel rule
    says so ('lif-tile(t of N; channel descriptions of tile 1)'). Where the
    counts differ, tiles 2 to N are treated as in 1.1.0 (rule
    'lif-xml-mismatch(0 descriptions vs C channels)'). The LIF identifiers
    (lif_uuid, lif_memblock) and the LIF duplicate detection stay with tile 1.
    Columns lif_entry (k-th image of that name) and lif_tile (0 for tile 1)
    record the match for the later steps (lmproc.analysis, lmproc.spectral).
    When liffile finds fewer images of a name than Bio-Formats (it keeps one
    of several images with the same path), none is taken for any of them: the
    channels are UNKNOWN, and lif_entry is -1 (since 1.4.1). liffile 2026.10.3
    and later finds each of them, and each has its own names; the column
    lif_images_of_name, which is there when it is above 1, says how many. lif_name is the
    name in the file, where Bio-Formats spells it otherwise (since after 1.4.2).

UNDATED SERIES (never crash, never invent a date)
    1. LIF child image without AcquisitionDate -> date of its parent
       acquisition (date_source 'lif-parent-acquisition');
    2. otherwise, if every dated series of the same container file has the
       same local date and `undated.inherit_container_date` is true -> that
       date ('container-file-single-date');
    3. otherwise acq_local_date stays empty, the series is NOT converted
       (action 'hold:NODATE' when undated.action = 'hold') and is listed in
       folder_date_issues.csv with status NODATE.
"""
from __future__ import annotations

import contextlib
import errno
import filecmp
import functools
import hashlib
import json
import math
import os
import re
import shutil
import struct
import threading
from collections import defaultdict

import pandas as pd

from improc.provenance import again, note_kept, temporary_name, written_whole
from . import __version__
from . import channels as ch
from . import complete
from . import constructs as cons
from . import dedupe as dd
from . import naming as nm
from .bf import Source, jvm_max_heap, start_jvm, stop_if_jvm_gone
from .bf import out_of_java_heap as _out_of_java_heap
from .czi_photos import cut_photo, photos_not_given
from .czi_tiles import PICTURES
from .lsm_names import IMAGES_FILE, VERSION_COLUMN, Image, carry_the_names, last_catalogue, read_images, true_times
from .lsm_pixel_size import lsm
from .nd2_facts import AGREES, nd2_facts
from .nd2_pixel_size import nd2_pixel_sizes
from .oif_pixel_size import oif
from .oir_pixel_size import oir
from .pixel_size_corrections import OTHER_PIXELS, ims_full_size, ims_level_halvings
from .plane_times import LSM_LATE
from .source_change import stamp
from .tables import SessionsTableError, read_sessions, save_table, with_folder_names
from .verify import NO_UNIT, ims_extent, relative_difference, screen_resolution
from .vsi_pixel_size import vsi_pixel_sizes, with_own_pixels

STATES_COLOURS = {".ims", ".lsm", ".czi", ".oir", ".nd2"}          # a display colour of each channel is read from these (lmproc.channels.with_file_colours)
VENDOR_EXT = {".vsi", ".lif", ".oif", ".oib", ".oir", ".czi", ".nd2", ".lsm", ".ims"}
# formats of microscopes and slide scanners that no step reads: named in catalog_files.csv and run.log since 1.4.1 (known issue 200)
NOT_READ_EXT = {".lof", ".xlef", ".xlif", ".dv", ".r3d", ".zvi", ".stk", ".svs", ".ndpi", ".scn", ".mrxs", ".sld", ".sldy", ".obf", ".msr"}
# loose exported images: classified by extension only, never probed
PICTURE_EXT = {".png", ".jpg", ".jpeg", ".bmp", ".gif"}
OIF_COMPANION = ".oif.files"


def oif_companion_of(path: str) -> str:
    """'<dir>/<name>.oif' when `path` lies inside '<dir>/<name>.oif.files/', else ''."""
    parts = re.split(r"[\\/]", path)
    for i in range(len(parts) - 2, -1, -1):
        if parts[i].lower().endswith(OIF_COMPANION):
            return os.sep.join(parts[:i] + [parts[i][: -len(".files")]])
    return ""


def split_session(rel: str, containers=()) -> tuple:
    """(session, session_container, rel_in_session) for a root-relative path
    (module doc, SESSIONS). Files directly in the root -> ('', '', rel)."""
    parts = [p for p in re.split(r"[\\/]", rel) if p]
    i = 0
    while i < len(parts) - 1 and any(re.search(dd.one_form(rx), dd.one_form(parts[i])) for rx in containers):
        i += 1
    if i >= len(parts) - 1:
        return "", os.sep.join(parts[:i]), os.sep.join(parts[i:])
    return parts[i], os.sep.join(parts[:i]), os.sep.join(parts[i + 1:])
TIF_EXT = {".tif", ".tiff"}


def link_target(path: str) -> str:
    """The folder that a symbolic link or a Windows junction leads to, '' for a folder that is no link."""
    is_link = os.path.islink(path) or getattr(os.path, "isjunction", lambda p: False)(path)      # isjunction: Python 3.12
    return os.path.realpath(path) if is_link else ""


def is_companion(folder: str, files: list) -> bool:
    """Whether `folder` holds the pixel files of a .vsi or .oif that lies beside it."""
    names = {f.lower() for f in files}
    return folder[:1] == folder[-1:] == "_" and folder[1:-1].lower() + ".vsi" in names or \
        folder.lower().endswith(OIF_COMPANION) and folder[:-len(".files")].lower() in names


NO_FILE = "this source folder holds no file. Is it the place of a disk that is not connected? Connect it and run again, or take the folder out of 'sources'"


def shown_name(path: str) -> str:
    """`path` as text that can be written. A name that is not UTF-8 (on Linux, from an archive that was packed on an old Windows system) gets \\xf6 for each byte
    that is no text; every other name is returned as it is."""
    return path.encode("utf8", "surrogateescape").decode("utf8", "backslashreplace")


NOT_TEXT = "its name is not UTF-8 text, so no table can hold it: rename it, and run catalog again"


def inner_sources(roots: list) -> list:
    """[(source, the source in which it lies)] of the configured sources; the same folder given twice counts too."""
    return [(a, b) for i, a in enumerate(roots) for j, b in enumerate(roots) if i != j and dd.is_under(a, b) and (i > j or not dd.is_under(b, a))]


# ---------------------------------------------------------------------------
def walk_sources(roots: list[str], exclude=(), exclude_dir_names=(), exclude_match: str = "components",
                 denied: list | None = None, excluded: list | None = None,
                 session_containers=(), exclude_files=()) -> pd.DataFrame:
    """
    One row per file under the source roots. Directories matched by the
    exclusion rules (lmproc.dedupe.make_excluder: whole-component prefix of
    `exclude`, or a component named in `exclude_dir_names`) are pruned and
    appended to `excluded`. Directories that cannot be listed (ACL 'Access is
    denied', vanished, ...) are appended to `denied` with the OS error - they
    are reported, never silently treated as absent. So is a link to a folder,
    which os.walk does not follow (since 1.4.1); one whose target the scan
    reaches or excludes anyway goes to `excluded`. A link to nothing goes to `denied` too.
    So do a folder and an image file whose name is not UTF-8 text (known issue 356); any other file with such a name goes to `excluded`.
    """
    rows = []
    denied = [] if denied is None else denied
    excluded = [] if excluded is None else excluded
    excl = dd.make_excluder(exclude, exclude_dir_names, exclude_match)
    # single FILES excluded in the configuration (exclude_files; whole-path match,
    # case-insensitive on Windows); recorded in excluded_paths.csv like folders
    xfiles = {dd.norm_parts(dd.one_form(f)): f for f in (exclude_files or []) if f}

    def onerr(e: OSError):
        denied.append(dict(path=getattr(e, "filename", "") or "", error=f"{type(e).__name__}: {e.strerror or e}",
                           winerror=getattr(e, "winerror", None), errno=e.errno))
    # sources that lie inside each other: a file is listed once, under the first of them (known issue 366)
    seen = set() if inner_sources(roots) else None
    for prio, root in enumerate(roots):
        if not os.path.isdir(root):
            denied.append(dict(path=root, error="source root not found / not a directory", winerror=None, errno=None))
            continue
        n_named, any_file = len(denied) + len(excluded), False
        for dp, dn, fn in os.walk(root, onerror=onerr):
            keep, any_file = [], any_file or bool(fn)
            for d in dn:
                why, target = excl(os.path.join(dp, d)), link_target(os.path.join(dp, d))
                if why:
                    excluded.append(dict(path=os.path.join(dp, d), rule=why))
                elif shown_name(d) != d:
                    denied.append(dict(path=os.path.join(dp, d), error=NOT_TEXT, winerror=None, errno=None))
                elif target and is_companion(d, fn):  # read with its .vsi or .oif, through the link; what of it cannot be listed goes to `denied`
                    for _ in os.walk(os.path.join(dp, d), onerror=onerr):
                        pass
                elif target and any(dd.is_under(target, os.path.realpath(x)) for x in (*roots, *exclude) if x):
                    excluded.append(dict(path=os.path.join(dp, d), rule=f"link:{target}"))
                elif target:
                    denied.append(dict(path=os.path.join(dp, d), winerror=None, errno=None,
                                       error=f"a link to {target}, which is not followed: add that folder to 'sources', or this path to "
                                             "'exclude_paths'"))
                else:
                    keep.append(d)
            dn[:] = keep                      # prune excluded trees (output_root lies inside a source)
            for f in fn:
                p = os.path.join(dp, f)
                if seen is not None:
                    n = len(seen)
                    seen.add(dd.norm_parts(p))
                    if len(seen) == n:
                        continue
                if xfiles and dd.norm_parts(dd.one_form(p)) in xfiles:
                    excluded.append(dict(path=p, rule=f"exclude_files:{xfiles[dd.norm_parts(dd.one_form(p))]}"))
                    continue
                if shown_name(f) != f:
                    if os.path.splitext(f)[1].lower() in VENDOR_EXT | TIF_EXT | {".ets", ".lifext"} or oif_companion_of(p):
                        denied.append(dict(path=p, error=NOT_TEXT, winerror=None, errno=None))
                    else:
                        excluded.append(dict(path=p, rule="a name that is not UTF-8 text"))
                    continue
                try:
                    size = os.path.getsize(p)
                except OSError:
                    size = -1
                    if len(os.path.abspath(p)) > LONGEST_PATH and not os.path.islink(p):         # known issue 572
                        denied.append(dict(path=p, winerror=None, errno=None, error=f"the path has {len(os.path.abspath(p))} characters, and this computer cannot open one of "
                                           f"more than {LONGEST_PATH}: copy the folder to a place with a shorter path"))
                        continue
                    # a link to nothing is among the files, also one that led to a folder (of a drive that is not connected). One with
                    # the ending of an image file is unreadable below; .name: the lock files of some editors
                    if os.path.islink(p) and not f.startswith(".") and os.path.splitext(f)[1].lower() not in VENDOR_EXT | TIF_EXT:
                        denied.append(dict(path=p, winerror=None, errno=None,
                                           error=f"a link to {os.readlink(p)}, which is not there (a drive that is not connected?): make it "
                                                 "reachable and give it under 'sources', or name this path in 'exclude_files'"))
                rel = os.path.relpath(p, root)
                sess, cont, ris = split_session(rel, session_containers)
                rows.append(dict(root=root, root_priority=prio, path=p, rel=rel,
                                 name=f, ext=os.path.splitext(f)[1].lower(), bytes=size,
                                 session=sess, session_container=cont, rel_in_session=ris))
        if not any_file and len(denied) + len(excluded) == n_named:         # the empty mount point of a disk, as a rule (known issue 676)
            denied.append(dict(path=root, error=NO_FILE, winerror=None, errno=None))
    for d in (*denied, *excluded):
        d["path"] = shown_name(d["path"])
    for known in (denied, excluded) if seen is not None else ():
        known[:] = {d["path"]: d for d in reversed(known)}.values()
        known.reverse()
    cols = ["root", "root_priority", "path", "rel", "name", "ext", "bytes", "session",
            "session_container", "rel_in_session"]
    return pd.DataFrame(rows, columns=cols)


def vsi_pixel_dir(path: str) -> str:
    stem = os.path.splitext(os.path.basename(path))[0]
    return os.path.join(os.path.dirname(path), f"_{stem}_")


def file_without_its_first(path: str) -> str:
    """The .vsi, .oif or .oir that a file of pixels belongs to and that is not there; "" when it is there, or `path` is no such file (known issue 572).
    Without it nothing can be read: the header stands in it."""
    folder, name = os.path.split(path)
    if name.lower().endswith(".ets"):
        while os.path.dirname(folder) != folder:
            folder, d = os.path.split(folder)
            if len(d) > 2 and d.startswith("_") and d.endswith("_"):
                first = os.path.join(folder, d[1:-1] + ".vsi")
                return "" if os.path.exists(first) or os.path.exists(first[:-4] + ".VSI") else first
        return ""
    m = re.fullmatch(r"(.+)_[0-9]{5}", name)
    if not m:
        first = oif_companion_of(path)
        return "" if not first or os.path.exists(first) else first
    first = os.path.join(folder, m[1] + ".oir")
    if os.path.exists(first) or os.path.exists(first[:-4] + ".OIR"):
        return ""
    try:
        with open(path, "rb") as fh:
            return first if fh.read(16) == b"OLYMPUSRAWFORMAT" else ""
    except OSError:                                # what cannot be read is named elsewhere
        return ""


def name_files_without_their_first(df: pd.DataFrame, log=print) -> None:
    """The reason of such files, and one WARNING for each recording."""
    lost = {}
    for i, r in df[(df.ext == ".ets") | df["name"].astype(str).str.fullmatch(r".+_[0-9]{5}") | (df.file_class == "sidecar") & (df.ext != ".lifext")].iterrows():
        first = file_without_its_first(r.path)
        if first:
            df.at[i, "file_class"], df.at[i, "reason"] = "sidecar", f"a file of {os.path.basename(first)}, which is not there: nothing was read"
            lost.setdefault(first, []).append(r.path)
    if lost:
        log(f"WARNING: {len(lost)} recording(s) are not converted, because their first file is not there and the files with their pixels cannot be read without it: "
            + ", ".join(f"{first} ({len(paths)} file(s))" for first, paths in sorted(lost.items())[:10]) + (f" and {len(lost) - 10} more" if len(lost) > 10 else "")
            + ". Copy it from where it was first saved (catalog_files.csv)")


def dir_bytes(d: str) -> int:
    tot = 0
    for dp, _, fn in os.walk(d):
        for f in fn:
            try:
                tot += os.path.getsize(os.path.join(dp, f))
            except OSError:
                pass
    return tot


def is_deconvolved(stem: str, suffixes: list[str]) -> bool:
    return any(stem.lower().endswith(s.lower()) for s in suffixes)


def raw_parent_stem(stem: str, suffixes: list[str]) -> str:
    for s in suffixes:
        if stem.lower().endswith(s.lower()):
            return stem[: -len(s)]
    return stem


def projection_rule(stem: str, cfg: dict):
    """cellSens projection: (projected stem, projected-is-deconvolution) or None.
    Config cs_projection.suffix_regex (default '(?i)_Maximum_Z$')."""
    pc = cfg.get("cs_projection") or {}
    if pc.get("enabled", True) is False:
        return None
    rx = pc.get("suffix_regex", r"(?i)_Maximum_Z$")
    m = re.search(rx, stem)
    if not m:
        return None
    target = stem[: m.start()]
    return target, is_deconvolved(target, cfg["deconvolved_suffixes"])


def container_class(stem: str, ext: str, cfg: dict) -> str:
    """Class of a vendor container that holds pixels (by name rules)."""
    if ext == ".vsi" and projection_rule(stem, cfg):
        return "cs_projection"
    return "deconvolved" if is_deconvolved(stem, cfg["deconvolved_suffixes"]) else "raw"


PIXEL_CLASSES = ("raw", "deconvolved", "cs_projection", "header_only")
SAME_PIXELS = "same-pixels-different-header"      # duplicate_relation
SAME_CONTENT = "same-content"
LONGEST_PATH = 259                                # characters; Windows opens no file with a longer path, unless it was set up for them
SAME_FILE = "same-file-through-a-link"            # duplicate_relation: no second copy


def say_links(df: pd.DataFrame, j, canonical: str) -> None:
    """Row j is a duplicate of `canonical`. When a link leads to the same file, it is no copy: whoever deletes the other one has nothing left (known issue 366)."""
    n, of = dd.linked_files(df.at[j, "path"], canonical)
    if n and n == of:
        df.at[j, "duplicate_relation"] = SAME_FILE
        df.at[j, "reason"] = f"the same file as {canonical}, reached through a link: this is no second copy"
    elif n:
        df.at[j, "reason"] += f"; {n} of its {of} files are the same files, reached through a link: they are no second copy"
NOT_READ = "a microscope format that LmProc does not read"
OIF_OFF = "olympus_oif.enabled is false"


# ---------------------------------------------------------------------------
def classify_files(df: pd.DataFrame, cfg: dict, cache_csv: str | None = None, log=print) -> pd.DataFrame:
    """File class + reason for every walked file (module doc, FILE CLASSES).
    Loose pictures (.tif/.png/.jpg/...) are classified by EXTENSION ONLY."""
    df = df.copy()
    if "session_container" not in df:
        df["session_container"] = ""
    if "rel_in_session" not in df:
        df["rel_in_session"] = [r.rel[len(r.session) + 1:] if r.session else r.rel for r in df.itertuples()]
    dc = cfg.get("duplicates") or {}
    lifext = dc.get("lif_include_lifext", True)
    oif_on = (cfg.get("olympus_oif") or {}).get("enabled", True)
    df["file_class"], df["reason"], df["payload_bytes"] = "other", "", df["bytes"]
    df["canonical_copy"], df["content_sha256"], df["duplicate_relation"] = "", "", ""
    for i, r in df.iterrows():
        stem = os.path.splitext(r["name"])[0]
        comp = oif_companion_of(r.path)
        if comp:
            # FluoView companion folder: pixel planes (.tif) + .pty/.roi/.lut/.bmp
            df.at[i, "file_class"] = "sidecar"
            df.at[i, "reason"] = f"FluoView companion file of {os.path.basename(comp)}" + (" (read via the .oif)" if oif_on else "")
        elif r.ext == ".vsi":
            pdir = vsi_pixel_dir(r.path)
            pb = dir_bytes(pdir) if os.path.isdir(pdir) else 0
            df.at[i, "payload_bytes"] = r.bytes + pb
            if pb == 0:
                # may still hold embedded pixels (decided when probed)
                df.at[i, "file_class"], df.at[i, "reason"] = "header_only", "no .ets pixel folder"
            else:
                df.at[i, "file_class"] = container_class(stem, r.ext, cfg)
        elif r.ext == ".oif" and not oif_on:      # up to 1.4.0 it was converted all the same
            df.at[i, "reason"] = OIF_OFF
        elif r.ext == ".oif":
            df.at[i, "payload_bytes"] = dd.payload_bytes(r.path, lifext)
            if not os.path.isdir(r.path + ".files"):
                df.at[i, "file_class"], df.at[i, "reason"] = "header_only", "no .oif.files companion folder"
            else:
                df.at[i, "file_class"] = container_class(stem, r.ext, cfg)
                df.at[i, "reason"] = "Olympus FluoView; pixels in the .oif.files companion folder"
        elif r.ext in VENDOR_EXT:
            df.at[i, "payload_bytes"] = dd.payload_bytes(r.path, lifext)
            df.at[i, "file_class"] = container_class(stem, r.ext, cfg)
        elif r.ext in TIF_EXT:
            df.at[i, "file_class"], df.at[i, "reason"] = "derived_tif", "pre-exported/edited TIFF (by extension; not probed)"
        elif r.ext in NOT_READ_EXT:
            df.at[i, "reason"] = NOT_READ
        elif r.ext in PICTURE_EXT:
            df.at[i, "reason"] = "exported/derived picture (by extension; not probed)"
        elif r.ext == ".ets":
            df.at[i, "file_class"], df.at[i, "reason"] = "sidecar", "cellSens pixel file (read via its .vsi)"
        elif r.ext == ".lifext":
            df.at[i, "file_class"], df.at[i, "reason"] = "sidecar", f"LAS X extension file of {stem}.lif"
    name_files_without_their_first(df, log)
    if (df.reason == OIF_OFF).any():
        log(f"{(df.reason == OIF_OFF).sum()} .oif file(s) were left out: {OIF_OFF} (catalog_files.csv names them)")
    not_read = df[df.reason == NOT_READ].ext.value_counts()
    if len(not_read):
        log(f"WARNING: {not_read.sum()} file(s) of microscope formats that LmProc does not read were left out: "
            + ", ".join(f"{n} {ext}" for ext, n in sorted(not_read.items()))
            + f" (catalog_files.csv names them). It reads {', '.join(sorted(VENDOR_EXT))}")
    # --- (a) duplicates by CONTENT (backup copies anywhere under any root) ---
    unhashed = []                    # (path, reason): duplicate check not done -> stated in `reason`
    dup = dd.find_content_duplicates(df, set(PIXEL_CLASSES), dc, cache_csv, log=log, unhashed=unhashed)
    by_path = {p: i for i, p in df.path.items()}
    for r in dup.itertuples():
        j = by_path[r.path]
        df.at[j, "reason"] = (f"same content as {r.canonical} ({df.at[j, 'file_class']}, "
                              f"{r.payload_bytes} B; canonical rule: {r.rule})")
        df.at[j, "file_class"] = "duplicate"
        df.at[j, "duplicate_relation"] = SAME_CONTENT
        say_links(df, j, r.canonical)
        df.at[j, "canonical_copy"], df.at[j, "content_sha256"] = r.canonical, r.content_sha256
        df.at[by_path[r.canonical], "content_sha256"] = r.content_sha256
    oir_that_go_on_otherwise(df, log)
    # --- (a2) same PIXELS, different header (.vsi re-saved, .oif text edited) --
    pdup = dd.find_pixel_duplicates(df, set(PIXEL_CLASSES) - {"header_only"}, dc, cache_csv, log=log,
                                    unhashed=unhashed)
    for p, why in unhashed:           # kept and converted (identity not proven), never without a word
        j = by_path[p]
        df.at[j, "reason"] = ((df.at[j, "reason"] + "; ") if df.at[j, "reason"] else "") + why
    if unhashed:
        log(f"  duplicate check NOT done for {len({p for p, _ in unhashed})} container(s) whose pixel files "
            "could not be hashed (kept; reason in catalog_files.csv)")
    for r in pdup.itertuples():
        j = by_path[r.path]
        df.at[j, "reason"] = (f"same PIXEL files as {r.canonical} ({df.at[j, 'file_class']}, "
                              f"{r.payload_bytes} B of pixel files; canonical rule: {r.rule})")
        df.at[j, "file_class"] = "duplicate"
        df.at[j, "duplicate_relation"] = SAME_PIXELS
        df.at[j, "canonical_copy"], df.at[j, "content_sha256"] = r.canonical, "pixels:" + r.pixel_sha256
        say_links(df, j, r.canonical)
    # --- (b) same file position, different content ----------------------------
    # Key = (session, path below the session folder): the same file seen in two
    # roots or two backups. duplicates.same_rel_path:
    #   'flag'   (default) both copies stay separate containers (different
    #            pixels are never dropped); the non-canonical one is recorded
    #            with duplicate_relation 'same-session-path-different-content'
    #   'legacy' earlier rule, kept to reproduce old runs: keep only the copy with the most pixel bytes
    mode = dc.get("same_rel_path", "flag")
    cand = df[df.file_class.isin(PIXEL_CLASSES)].copy()
    cand["key"] = (cand.session.fillna("") + "|" + cand.rel_in_session.fillna("")).str.lower()
    for key, g in cand.groupby("key"):
        if len(g) < 2:
            continue
        if mode == "legacy":
            g = g.sort_values(["payload_bytes", "root_priority"], ascending=[False, True])
            keep = g.index[0]
            for j in g.index[1:]:
                df.at[j, "reason"] = (f"duplicate of {df.at[keep, 'path']} ({df.at[j, 'file_class']}, "
                                      f"{df.at[j, 'payload_bytes']} B vs {df.at[keep, 'payload_bytes']} B)")
                df.at[j, "file_class"] = "duplicate"
                df.at[j, "duplicate_relation"] = "same-rel-path(legacy)"
                df.at[j, "canonical_copy"] = df.at[keep, "path"]
            continue
        order = dd.canonical_order(list(zip(g.path, g.root_priority)), dc)
        # a copy whose pixel files are missing (header_only) never outranks a
        # copy that has them
        full = [x for x in order if df.at[by_path[x[0]], "file_class"] != "header_only"]
        canon = (full or order)[0][0]
        for p, rule in order:
            if p == canon:
                continue
            j = by_path[p]
            if df.at[j, "file_class"] == "header_only" and full:
                df.at[j, "duplicate_relation"] = "same-session-path-incomplete-copy"
                df.at[j, "canonical_copy"] = canon
                df.at[j, "reason"] = ((df.at[j, "reason"] + "; ") if df.at[j, "reason"] else "") + (
                    f"incomplete copy (pixel files absent) of {canon}")
                continue
            df.at[j, "duplicate_relation"] = "same-session-path-different-content"
            df.at[j, "canonical_copy"] = canon
            df.at[j, "reason"] = ((df.at[j, "reason"] + "; ") if df.at[j, "reason"] else "") + (
                f"same session path as {canon} but DIFFERENT content "
                f"({df.at[j, 'payload_bytes']} B vs {df.at[by_path[canon], 'payload_bytes']} B): both kept")
    return df


def begins_like(path: str, other: str, least: int = 1 << 16) -> bool:
    """Whether a file has the same bytes as another one, or is its beginning (a copy that broke off). `least`: a shorter beginning can be the same in
    two recordings and proves nothing."""
    try:
        size, whole = os.path.getsize(path), os.path.getsize(other)
        if not size or size > whole or (size < whole and size < least):
            return False
        with open(path, "rb") as a, open(other, "rb") as b:
            while part := a.read(1 << 22):
                if part != b.read(len(part)):
                    return False
        return True
    except OSError:
        return False


def converted_copies(files: pd.DataFrame, converted: set) -> list:
    """For each file: the file that is converted in its place, or "" (column converted_copy). For a duplicate it is the canonical copy. For a file without
    pixels, or one that cannot be read, it is the file at the same place of the same session folder, or one of the same name, but only when it has the
    same bytes or begins with them. Name and place alone prove nothing: every session of cellSens has an Image_01.vsi, and two microscopes can have
    session folders of one name (known issue 474)."""
    by_name, by_place = defaultdict(list), {}

    def place(r):
        return (str(r.session).lower(), str(r.rel_in_session).lower()) if isinstance(r.session, str) and r.session else None
    for r in files.itertuples():
        if r.path in converted:
            by_name[r.name.lower()].append(r.path)
            by_place.setdefault(place(r), r.path)
    out = []
    for r in files.itertuples():
        copy = ""
        if r.file_class in ("header_only", "unreadable", "duplicate"):
            copy = r.canonical_copy if r.canonical_copy in converted else by_place.get(place(r), "") if place(r) else ""
            if copy and r.file_class != "duplicate" and not begins_like(r.path, copy):
                copy = ""
            copy = copy or next((p for p in by_name[r.name.lower()] if p != r.path and begins_like(r.path, p)), "")
        out.append(copy)
    return out


def duplicates_csv(files: pd.DataFrame) -> pd.DataFrame:
    """Every non-canonical copy (file_class 'duplicate'), and every copy that is kept and flagged: same-session-path-different-content, and SAME_PIXELS_OTHER_SIZE."""
    keep = ["duplicate_relation", "path", "canonical_copy", "bytes", "payload_bytes", "content_sha256",
            "session", "session_container", "rel_in_session", "reason", "converted_copy"]
    d = files[(files.file_class == "duplicate") | (files.duplicate_relation.fillna("") != "")]
    return d[[c for c in keep if c in d]].sort_values(["duplicate_relation", "path"])


def oir_that_go_on_otherwise(df: pd.DataFrame, log=print) -> None:
    """Long .oir recordings with the same first file whose further files (<name>_00001 ...) are not the same: a copy that lacks some of them, mostly. They are
    no copies of each other by content (find_content_duplicates; equal decoded planes, step a2, can still make one a duplicate); nothing in the first file says how many belong to it, so the user is told."""
    oir = df[(df.ext == ".oir") & df.file_class.isin(PIXEL_CLASSES)]
    for _, same_size in oir.groupby("bytes"):
        if len(same_size) < 2 or not (same_size.payload_bytes > same_size.bytes).any():
            continue
        first = {}                                                           # SHA-256 of the .oir itself -> rows
        for i, r in same_size.iterrows():
            try:
                first.setdefault(dd.file_sha256(r.path), []).append(i)
            except OSError as e:
                log(f"WARNING {r.path}: whether another .oir begins as this one could not be checked: {e!r}"[:400])
        for rows in first.values():
            if len(rows) < 2:
                continue
            with_parts = [f"{df.at[i, 'path']} ({len(complete.oir_parts(df.at[i, 'path']))} further file(s), {int(df.at[i, 'payload_bytes']):,} bytes in all)"
                          for i in sorted(rows, key=lambda i: -df.at[i, "payload_bytes"])]
            log(f"WARNING: {len(rows)} .oir recordings begin with the same file, but the files in which they go on (<name>_00001 and so on) are not the same, so none "
                "counts as a copy of another: " + "; ".join(with_parts) + ". `convert` refuses one that has a file that was cut short. One that lacks a file gives an image with black rows, black planes or fewer planes: "
                "copy it again, or leave it out (exclude_files)")
            for i in rows:
                text = "another .oir begins with the same file and goes on in other files: one of them can be incomplete"
                df.at[i, "reason"] = "; ".join(filter(None, [df.at[i, "reason"], text]))


def why_not_opened(path: str, error: Exception, log) -> str:
    """The reason for a file that Bio-Formats could not open: when the file itself shows that it is incomplete, or can be
    (lmproc/complete.py), that comes first, with a line in the log; then the message of Bio-Formats."""
    from .bf import OtherRecording
    from .jobs import check_source
    said = str(error) if isinstance(error, (OtherRecording, UnfilledFile)) else ""        # what is wrong and what to do: not cut
    # who refused it: Bio-Formats opens the file of an OtherRecording, but would give another picture than the one asked for
    who = ("it was not opened" if isinstance(error, UnfilledFile) else "ImProc refuses it" if said else "Bio-Formats cannot open it")
    found = check_source(path)
    if found["outcome"] == complete.INCOMPLETE:
        why = complete.why_not(found["reason"])
        log(f"INCOMPLETE {path}: {found['reason']}. {who[0].upper() + who[1:]}"
            + ("" if complete.ANOTHER_COPY in found["reason"] else ". Copy the file again from where it was first saved"))
    elif found["outcome"] in complete.TO_LOOK_AT:
        why = f"the source file may be incomplete: {found['warning']}"
        log(f"WARNING {path}: {who}, and {found['warning']}")
    else:
        return said or repr(error)[:300]
    return f"{why}; {said}" if said else f"{why}; Bio-Formats: {repr(error)[:200]}"


@contextlib.contextmanager
def named_when_slow(path: str, log, seconds: float = 60):
    """A line in the log when Bio-Formats is still busy with this file after `seconds`, and again after ten times that: it can
    read a damaged file for ever, and without the line nothing says which one it is (KNOWN_ISSUES 184). It is not ended: a large
    file can take as long, and Java has no safe way to stop a reader."""
    def say(after):
        log(f"still reading {path} after {after / 60:g} minute(s). A large file can take long. If it never ends, the file is damaged: stop "
            "the run with Ctrl+C, copy the file again, or name it under exclude_files")
    timers = [threading.Timer(s, say, (s,)) for s in (seconds, 10 * seconds)]
    for t in timers:
        t.daemon = True
        t.start()
    try:
        yield
    finally:
        for t in timers:
            t.cancel()


def containers_to_open(files: pd.DataFrame, cfg: dict, log=print):
    """(index, row) of every container of `files` to open. When one gives no image, and copies with the same pixel files and another header
    were left out for it (dedupe.find_pixel_duplicates), the first of these copies follows in its place: its images would be missing otherwise,
    although the file is whole (known issue 209). Of a .czi, the first copy with the same content follows too: whether Bio-Formats can read one goes by
    its name and the files beside it as well (known issue 573)."""
    todo = list(files[files.file_class.isin(PIXEL_CLASSES)].iterrows())
    for i, r in todo:                                      # the list grows
        yield i, r
        same = {SAME_PIXELS: "pixel files", **({SAME_CONTENT: "content"} if r.ext == ".czi" else {})}
        copies = files[(files.canonical_copy == r.path) & files.duplicate_relation.isin(list(same))] \
            if files.at[i, "file_class"] in ("unreadable", "header_only") else files.iloc[:0]
        if len(copies):
            order = dd.canonical_order(list(zip(copies.path, copies.root_priority)), cfg.get("duplicates") or {}, dd.is_incomplete)
            other, rules = order[0][0], dict(order)
            for j in copies.index:                         # the reason names the new canonical copy, and the rule that chose it
                why = re.sub(r"canonical rule: .*?(?=; pixel files|\)$|\); )", lambda _: f"canonical rule: {rules[files.at[j, 'path']]}", files.at[j, "reason"])
                files.at[j, "canonical_copy"], files.at[j, "reason"] = other, why.replace(r.path, other, 1)
            j = copies.index[copies.path == other][0]
            files.at[j, "file_class"] = container_class(os.path.splitext(files.at[j, "name"])[0], files.at[j, "ext"], cfg)
            what = same[files.at[j, "duplicate_relation"]]
            files.at[j, "canonical_copy"], files.at[j, "duplicate_relation"] = "", ""
            files.at[j, "reason"] = f"taken in place of {r.path}, which has the same {what} and gives no image"
            log(f"  {other}: {files.at[j, 'reason']}")
            todo.append((j, files.loc[j]))


class UnfilledFile(Exception):
    """An .nd2 whose end was never filled: it is not given to Bio-Formats."""


def closed_pixel_folder(path: str, ext: str, denied: list) -> str:
    """The first folder in `denied` (walk_sources) that holds pixel files of this .vsi or .oif, or "" (known issue 252)."""
    folder = {".vsi": vsi_pixel_dir(path), ".oif": path + ".files"}.get(ext)
    return next((d["path"] for d in denied if d["path"] and dd.is_under(d["path"], folder)), "") if folder else ""


def refuse_unfilled_nd2(path: str, ext: str, cfg: dict) -> None:
    """Raise for an .nd2 that is incomplete and ends in zeros, as a copy leaves it that was stopped: Bio-Formats 8.0.0 can read such
    a file for ever (ND2Reader.iterateIn). It is then `unreadable` with the reason of lmproc/complete.py, as convert refuses it.
    With convert.on_incomplete_source: convert it is opened all the same."""
    if ext != ".nd2" or (cfg.get("convert") or {}).get("on_incomplete_source", "refuse") != "refuse":
        return
    found = complete.check(path)
    if found["outcome"] == complete.INCOMPLETE and found["zero_bytes_at_end"] >= complete.ZERO_RUN:
        raise UnfilledFile("the file was not given to Bio-Formats, which can read an .nd2 without its end for ever")


def missing_pixel_table(files: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    """missing_pixel_data.csv: every header_only container (vendor header present,
    pixel files absent), with the reason, any converted copy elsewhere and the
    free-text note from config `missing_pixel_note` (e.g. whether the pixels
    exist elsewhere)."""
    cols = ["path", "session", "session_container", "bytes", "reason", "converted_copy", "duplicate_relation",
            "canonical_copy", "owner_note"]
    h = files[files.file_class == "header_only"].copy()
    h["owner_note"] = cfg.get("missing_pixel_note", "")
    for c in cols:
        if c not in h:
            h[c] = ""
    return h[cols].sort_values("path")


def duplicate_series_csv(series: pd.DataFrame) -> pd.DataFrame:
    """Series-level duplicates (lif_series_duplicates): one row per series of a
    non-canonical .lif whose pixels are already in the canonical container."""
    cols = ["duplicate_relation", "path", "series", "name", "action", "canonical_copy",
            "series_pixel_sha256", "session", "reason"]
    if series.empty or "duplicate_of" not in series:
        return pd.DataFrame(columns=cols)
    d = series.assign(reason=series["duplicate_check"].fillna("") if "duplicate_check" in series else "")
    d = d[(d.duplicate_of.fillna("").str.len() > 0) | (d.reason != "")].copy()
    d["duplicate_relation"] = ["duplicate-check-not-done (kept)" if not x else
                               "same-series-key-DIFFERENT-pixels (kept)" if x.startswith("DIFFERENT") else
                               SAME_PIXELS_OTHER_SIZE if x.startswith(OTHER_SIZE) else
                               "same-series-pixels-other-container"
                               for x in d.duplicate_of.fillna("")]
    d["canonical_copy"] = d.duplicate_of
    return d[[c for c in cols if c in d]]


def _same_place(a: str, b: str) -> bool:
    """Whether two paths are one file or folder, also when one is written with a drive letter and the other with the name of the share."""
    a, b = dd.one_form(a), dd.one_form(b)
    return dd.norm_parts(a) == dd.norm_parts(b) or dd.norm_parts(os.path.realpath(a)) == dd.norm_parts(os.path.realpath(b))


def excluded_table(excluded: list, cfg: dict) -> pd.DataFrame:
    """excluded_paths.csv: pruned folder, rule, reason (config exclude_reasons:
    key = an exclude_paths entry or an exclude_dir_names name)."""
    reasons = cfg.get("exclude_reasons") or {}
    out_root = cfg.get("output_root", "")
    rows = []
    for e in excluded:
        p, rule = e["path"], e["rule"]
        why = ""
        if rule.startswith("exclude_dir_names:"):
            # folder names match case-insensitively (lmproc.dedupe.make_excluder), so does their reason key
            name = rule.split(":", 1)[1]
            why = reasons.get(name, "") or next(
                (v for kk, v in reasons.items() if dd.one_form(kk).casefold() == dd.one_form(name).casefold()), "")
        elif rule.startswith("exclude_files:"):
            why = next((v for kk, v in reasons.items() if _same_place(kk, p)), "")
        else:
            tgt = rule.split(":", 1)[1] if ":" in rule else ""
            for kk, v in reasons.items():
                if os.sep in kk or "/" in kk:
                    if dd.is_under(p, tgt) and _same_place(kk, tgt):
                        why = v
            if not why and out_root and dd.is_under(p, out_root):
                why = "output_root of this run (always excluded)"
        n, b = 0, 0
        if os.path.isfile(p):
            n, b = 1, os.path.getsize(p)
        for dp_, _, fn in os.walk(p):
            for f in fn:
                n += 1
                try:
                    b += os.path.getsize(os.path.join(dp_, f))
                except OSError:
                    pass
        rows.append(dict(path=p, rule=rule, reason=str(why).strip(), n_files=n, bytes=b))
    return pd.DataFrame(rows, columns=["path", "rule", "reason", "n_files", "bytes"])


# ---------------------------------------------------------------------------
# Leica LIF: channel descriptions and the LAS X element tree (liffile)
# ---------------------------------------------------------------------------
OWN_CHANNELS = "./Data/Image/ImageDescription/Channels/ChannelDescription"


def own_channel_descriptions(xml_element) -> list:
    """
    The image's OWN ChannelDescription entries only:
    Element/Data/Image/ImageDescription/Channels/ChannelDescription.
    (A recursive .iter('ChannelDescription') also collects the descriptions
    of child images nested below the element - e.g. the LAS X FLIM-analysis
    children - which gave 106 entries for a 10-channel acquisition.)
    """
    return list(xml_element.findall(OWN_CHANNELS))


def channel_props_of(xml_element) -> list:
    chans = []
    for cd in own_channel_descriptions(xml_element):
        d = {"LUTName": cd.get("LUTName"), "Unit": cd.get("Unit")}
        for p in cd.findall("ChannelProperty"):           # direct children only
            d[(p.findtext("Key") or "").strip()] = (p.findtext("Value") or "").strip()
        chans.append(d)
    return chans


def xml_image_parents(images, root_xml=None) -> dict:
    """
    {id(image): parent image or None} from the EXACT nesting of the LIF XML
    element tree (each image's nearest ancestor <Element> that is itself an
    image), case-sensitive. liffile 2026.2.16 `parent_image` resolves the
    parent by a CASE-INSENSITIVE path lookup, so in a project holding both
    'A_1' and 'a_1' the children of 'a_1' are attributed to 'A_1'. When the XML
    tree is not available, falls back to the longest EXACT (case-sensitive)
    path prefix 'parent/'.
    """
    by_xml = {id(getattr(im, "xml_element", None)): im for im in images
              if getattr(im, "xml_element", None) is not None}
    out = {}
    if root_xml is not None:
        up = {id(c): p for p in root_xml.iter() for c in p}
        for im in images:
            x = getattr(im, "xml_element", None)
            par = None
            node = up.get(id(x)) if x is not None else None
            while node is not None:
                if id(node) in by_xml and by_xml[id(node)] is not im:
                    par = by_xml[id(node)]
                    break
                node = up.get(id(node))
            out[id(im)] = par
        return out
    by_path = {}
    for im in images:
        by_path.setdefault(im.path, im)
    for im in images:
        parts = im.path.split("/")
        par = None
        for n in range(len(parts) - 1, 0, -1):
            cand = by_path.get("/".join(parts[:n]))
            if cand is not None:
                par = cand
                break
        out[id(im)] = par
    return out


def lasx_derived_rule(im, names_in_file: set, dcfg: dict, parents: dict | None = None) -> tuple:
    """(rule, parent acquisition path or note) for a LAS X derived image, or ('', '').
    `parents` = xml_image_parents(...) (exact nesting); without it liffile's
    own parent_image is used (case-insensitive - see xml_image_parents)."""
    if dcfg.get("enabled", True) is False:
        return "", ""

    def parent_of(x):
        return parents.get(id(x)) if parents is not None else x.parent_image
    if parent_of(im) is not None and dcfg.get("child_of_image", True):
        top = im
        while parent_of(top) is not None:
            top = parent_of(top)
        return f"child of image '{parent_of(im).path}'", top.path
    for pat in dcfg.get("name_patterns", [r"(?i)\s+separated(\s+\d+)?$"]):
        m = re.search(pat, im.name)
        if m:
            stem = im.name[: m.start()]
            prefix = im.path[: len(im.path) - len(im.name)]
            par = prefix + stem
            return (f"name~/{pat}/", par if par in names_in_file
                    else f"(no image named '{par}' in this file)")
    return "", ""


def lif_structure(path: str, cfg: dict | None = None) -> dict:
    """
    {image path: [entry, ...]} for every image of a .lif (liffile), where the
    path is the LAS X element path ('Series001/FLIM/Intensity'), identical to
    the Bio-Formats series name. Each entry: shape, dims, chans (own
    ChannelDescription + ChannelProperty dicts), derived_rule, parent.
    A list because LAS X allows two images with the same path; the k-th
    Bio-Formats series of a name takes the k-th entry (lmproc.naming.resolve_image,
    which also counts the tiles of a tile scan). Each entry also carries `order`
    (position in the file), `path` (exact LAS X path), `tiles` (size of the
    tile dimension 'M', 1 when absent) and `vendor_pixel_size` (X and Y from the
    image's own dimension description, lif_vendor_pixel_size; since after 1.1.0).
    """
    import liffile
    dcfg = (cfg or {}).get("lasx_derived") or {}
    out = {}
    with liffile.LifFile(path) as lf:
        images = list(lf.images)
        names = {im.path for im in images}
        parents = xml_image_parents(images, getattr(lf, "xml_element", None))
        for order, im in enumerate(images):
            rule, parent = lasx_derived_rule(im, names, dcfg, parents)
            mb = getattr(im, "memory_block", None)
            try:
                dims, shape = tuple(im.dims), tuple(im.shape)
            except ValueError:             # liffile refuses the sizes of this image (a colour snapshot with padded rows): the others are read
                dims, shape = (), ()
            tiles = int(shape[dims.index("M")]) if "M" in dims and len(shape) == len(dims) else 1
            out.setdefault(im.path, []).append(dict(
                shape=shape, dims=dims, chans=channel_props_of(im.xml_element),
                name=im.name, derived_rule=rule, parent=parent, uuid=str(getattr(im, "uuid", "") or ""),
                memblock=str(getattr(mb, "id", "") or ""), nbytes=int(getattr(mb, "size", 0) or 0),
                order=order, path=im.path, tiles=max(1, tiles),
                vendor_pixel_size=lif_vendor_pixel_size(im.xml_element)))
    return out


# LAS X stores, per dimension of an image, its number of elements and the physical length from the first to the
# last element ("Length", with "Unit"). The size of one pixel is therefore length / (N - 1): the convention of
# Bio-Formats since 5.3.3 (LIFReader, `physicalLen /= (len - 1)`, checked in the source of version 8.0.0; 9.0.0
# gives the same sizes for the public .lif files) and of
# liffile (LifDimension.length: "Physical length from first to last element"; coordinates by linspace with
# N points). Bio-Formats' option leicalif.old_physical_size uses length / N instead.
# Which dimension gives the image Y also follows Bio-Formats (LIFReader, 8.0.0 and 9.0.0): X is DimID 1; Y is the first of
# DimID 2 (Y), 3 (Z) and 4 (T) in the order the description lists them ("XZ scan - swap Y and Z", "XT scan - swap
# Y and T"). Measured on the public file xz-example.lif (readlif test artifacts, 2026-12-12): for its three XZ
# scans, the image Y that Bio-Formats gives equals the Z dimension's length / (N - 1).
# Units: Bio-Formats multiplies a length in "m" by 10^6 and takes any other unit as micrometres; this reader
# converts every unit in _LIF_UM_PER_UNIT, so a description in mm or nm shows as a mismatch, which it is.
LIF_PIXEL_SIZE_CONVENTION = "length / (N - 1): LAS X Length runs from the first to the last element"
_LIF_UM_PER_UNIT = {"m": 1e6, "mm": 1e3, "um": 1.0, "µm": 1.0, "μm": 1.0, "nm": 1e-3}
_LIF_DIM_NAMES = {1: "X", 2: "Y", 3: "Z", 4: "T"}


def lif_vendor_pixel_size(xml_element) -> dict:
    """The pixel size of a LAS X image read from its own dimension description (DimensionDescription elements:
    DimID, NumberOfElements, Length, Unit), independently of Bio-Formats' pixel-size code:
    {"x_um", "y_um", "source", "convention", "y_dimension", "not_checked": {axis: reason}, "no_length": {axis: reason}}.
    X is DimID 1; Y is the first of DimID 2, 3 and 4 in the listed order, as Bio-Formats assigns it (an XZ scan
    gives its Z as the image Y; "y_dimension" names the one used). Not checked, with the reason: an axis without
    a description, with fewer than two elements or a non-positive length. No length (the value of Bio-Formats is left
    out, see lmproc.verify.check_pixel_size): a Y that is time (an XT scan), and a unit not in _LIF_UM_PER_UNIT.
    Z ("z_um", with "z_planes", its number of elements; since 1.4.1): the dimension that Bio-Formats takes for the image Z, DimID 3
    where Y comes first, and DimID 2 in an XZ scan. Bio-Formats takes its size from the separate entry dblStepSize when that is there."""
    out = {"source": "LAS X DimensionDescription (Length, NumberOfElements, Unit) read with liffile",
           "convention": LIF_PIXEL_SIZE_CONVENTION, "not_checked": {}, "no_length": {}}
    dims, order = {}, []
    for d in (xml_element.findall("./Data/Image/ImageDescription/Dimensions/DimensionDescription")
              if xml_element is not None else []):
        try:
            dim_id = int(d.attrib.get("DimID", "0"))
        except ValueError:
            continue
        if dim_id not in dims:
            dims[dim_id] = d
            order.append(dim_id)
    y_id = next((i for i in order if i in (2, 3, 4)), None)
    if y_id is not None:
        out["y_dimension"] = f"DimID {y_id} ({_LIF_DIM_NAMES[y_id]}" + {2: ")", 3: "; an XZ scan)",
                                                                       4: "; an XT scan)"}[y_id]
    for ax, dim_id in (("x", 1), ("y", y_id)):
        d = dims.get(dim_id) if dim_id is not None else None
        if d is None:
            out["not_checked"][ax] = ("no Y, Z or T dimension description (Bio-Formats takes none as the image Y)"
                                      if ax == "y" else "no X dimension description")
            continue
        if ax == "y" and dim_id == 4:
            out["no_length"][ax] = "an XT scan: the image Y is time (DimID 4), not a length"
            continue
        try:
            n, length, unit = int(d.attrib["NumberOfElements"]), float(d.attrib["Length"]), d.attrib.get("Unit", "")
        except (KeyError, ValueError) as err:
            out["not_checked"][ax] = f"dimension description not readable: {type(err).__name__}: {err}"
            continue
        if n < 2:
            out["not_checked"][ax] = f"{n} element(s): no pixel size from the length"
        elif unit not in _LIF_UM_PER_UNIT:
            # display snapshots state their size in the unit "Pixel"; Bio-Formats 8.0.0 takes every unit but "m" for micrometres
            out["no_length"][ax] = f"the file states the size in the unit {unit!r}, which is no length"
        elif length <= 0:
            out["not_checked"][ax] = f"length {length} {unit} is not positive"
        else:
            out[f"{ax}_um"] = length * _LIF_UM_PER_UNIT[unit] / (n - 1)
    d = dims.get(3 if y_id == 2 else 2) if y_id in (2, 3) else None
    try:
        n, length = int(d.attrib["NumberOfElements"]), abs(float(d.attrib["Length"]))
        unit = d.attrib.get("Unit", "")
    except (AttributeError, KeyError, ValueError):
        out["not_checked"]["z"] = "no Z dimension description that can be read"
    else:
        out["z_planes"] = n
        if n < 2 or unit not in _LIF_UM_PER_UNIT or not length > 0:
            out["not_checked"]["z"] = f"{n} planes, length {length} {unit}: no distance of two planes can be taken from it"
        else:
            out["z_um"] = length * _LIF_UM_PER_UNIT[unit] / (n - 1)
    return out


def lif_size_of_series(stated: dict, info: dict) -> dict:
    """The entry of lif_vendor_pixel_size for a Bio-Formats series: Z only where it describes the planes of this series."""
    out = {k: v for k, v in stated.items() if k != "z_planes"}
    n, planes = stated.get("z_planes"), info["size_z"]
    if "z_um" in out and n != planes:
        del out["z_um"]
        out["not_checked"] = {**out["not_checked"], "z": "a single plane" if planes < 2 else
                              f"the file describes {n} planes, and the image has {planes}"}
    return out


def lif_entry_of_each_series(entries: list, infos: list) -> list:
    """The entry of the .lif for each Bio-Formats series by its place in the file, or [] when this is not certain: a tile scan counts once per tile,
    and at every place the name must be the one that Bio-Formats makes of the name in the file (lmproc.naming.as_bioformats_spells), and the
    width the same. For the pixel size of an image whose name has a letter beyond Latin-1, which is not found by its name (since 1.4.1)."""
    each = [e for e in entries for _ in range(e.get("tiles", 1))]

    def fits(e, info):
        path, dims = e.get("path", e.get("name", "")), list(e["dims"])
        return (nm.name_key(info["name"]) in (nm.name_key(path), nm.name_key(nm.as_bioformats_spells(path)))
                and "X" in dims and int(e["shape"][dims.index("X")]) == int(info["size_x"]))
    return each if len(each) == len(infos) and all(map(fits, each, infos)) else []


def lif_channel_props(path: str) -> dict:
    """Backward-compatible view: {image path: [{shape, dims, chans}]}."""
    return {k: [dict(shape=e["shape"], dims=e["dims"], chans=e["chans"]) for e in v]
            for k, v in lif_structure(path).items()}


_VSI_NUMBER = re.compile(r"[-+]?\d+(?:\.\d*)?(?:[eE][-+]?\d+)?")


def vsi_unit_um(text) -> float | None:
    """Micrometres of one unit as cellSens writes it: 1.0 for "10^-6m^1", 0.001 for "10^-9m^1" (also twice, for X and Y); None when it is
    no length."""
    units = {u.strip() for u in (text or "").split(",")}
    m = re.fullmatch(r"(?:10\^([-+]?\d+)\s*)?m(?:\^1)?", units.pop()) if len(units) == 1 else None
    exponent = int(m.group(1) or 0) + 6 if m else None
    return None if m is None else 1.0 if exponent == 0 else 10.0 ** exponent


def vsi_enrichment(info: dict, smd: dict) -> dict:
    """Vendor values for OME fields Bio-Formats left empty (cellSens), and the vendor pixel size for the check of the
    pixel size against the vendor metadata (key "vendor_pixel_size"; lmproc.verify.check_pixel_size; since after
    1.1.0). `smd` is Bio-Formats' original metadata of the series: the "Calibration" entry is read by Bio-Formats
    (CellSensReader), from the numbers that in Bio-Formats also set its pixel size. Bio-Formats does not look at the unit of
    the entry and takes the number for micrometres; the unit is read here (since 1.4.1)."""
    e = {}
    cal = _VSI_NUMBER.findall(smd.get("Calibration") or "")
    if len(cal) >= 2:
        # since after 1.1.0 the entry is returned whenever it is present, for the independent check of the
        # pixel size (lmproc.verify.check_pixel_size); it still fills the OME fields only when Bio-Formats
        # gives no X value, as before
        units = smd.get("Calibration units", "")
        um, v = vsi_unit_um(units), {"source": f"cellSens 'Calibration' entry (units {units.removesuffix('^1') or 'not given'})",
                                     "convention": "the size of one pixel, as the entry stores it",
                                     "not_checked": {"z": "the Calibration entry holds X and Y only"}, "no_length": {}}
        if um:
            v["x_um"], v["y_um"] = (float(n) * um for n in cal[:2])
            if info["physical_size_x_um"] is None:
                e["physical_size_x_um"], e["physical_size_y_um"] = v["x_um"], v["y_um"]
        else:
            v["no_length"] = dict.fromkeys("xy", f"the unit of the calibration is {units!r}, which is no length")
        step, um = _VSI_NUMBER.findall(smd.get("Z incrementValue") or ""), vsi_unit_um(smd.get("Z incrementUnits"))
        if info["size_z"] > 1 and step and um and float(step[0]):
            v["z_um"] = abs(float(step[0])) * um
            v["not_checked"] = {}
        e["vendor_pixel_size"] = v
    # z step: cellSens stores it as 'Z increment' / 'Z step' in some versions
    for k, v in smd.items():
        if info["size_z"] > 1 and info["physical_size_z_um"] is None and "unit" not in k.lower() and \
                re.search(r"^(Z (increment|step)|Z-Step|z spacing)", k, re.I):
            units = smd.get(re.sub("Value$", "", k) + "Units")
            try:
                e["physical_size_z_um"] = abs(float(re.findall(r"[-+0-9.eE]+", v)[0])) * (vsi_unit_um(units) if units else 1)
                e["physical_size_z_key"] = k
            except (IndexError, ValueError, TypeError):            # no number, or a unit that is no length
                pass
    wl, k = [], 1
    while f"Channel Wavelength Value #{k}" in smd:
        try:
            wl.append(float(smd[f"Channel Wavelength Value #{k}"]))
        except ValueError:
            break
        k += 1
    if wl:
        e["vendor_emission_nm"] = wl
    if smd.get("Creation time (UTC)"):
        e["acquisition_utc"] = smd["Creation time (UTC)"]
    for k in ("Microscope Objective Description", "Microscope Magnification",
              "Microscope Objective Name #01", "Product Name"):
        if k in smd:
            e[k] = smd[k]
    return e


def ims_pixel_size(info: dict, extent: dict, first: dict) -> dict:
    """The pixel size of a series of an .ims, for the check of the pixel size (lmproc.verify.check_pixel_size; after 1.3.1): the length of the
    image that the file states (`extent`: lmproc.verify.ims_extent) / the number of pixels that it states with it. Series 1 and higher are
    smaller resolution levels of the same image, whose size is 2^k times that of the full image (since 1.4.1; ImProc 1.4.0 divided the length by
    the pixels of the level); where the file states no length, that of series 0 (`first`) takes its place, and can only show that a level is wrong, not confirm it. Where the length
    cannot be read (h5py is not installed), it is only named ("expected"): an earlier run can have read it, and Bio-Formats can give the full image a wrong size. A level that
    is not the full image halved has no exact size: one that is more than 5 % from the length / its pixels is wrong, and any other is "not
    checked". An image without a known size has none (ims_unknown_size)."""
    out = {"source": "Imaris DataSetInfo/Image, ExtMin and ExtMax", "convention": "length of the image / number of pixels", "not_checked": {}}
    level, stated, lacks = info["series"] > 0, [], {}
    cannot = "reason" in extent and not extent.get("no_length_unit")               # the length was not read; otherwise the file states none
    for ax in "xyz":
        n, bf, size = info[f"size_{ax}"], info.get(f"physical_size_{ax}_um"), ims_full_size(extent, ax, first[f"size_{ax}"])
        unread = "" if size is not None else extent.get("reason") or "the file states no length for this axis"
        if unread and level and first.get(f"physical_size_{ax}_um"):
            size, lacks[ax] = first[f"physical_size_{ax}_um"], unread
        elif size is not None:
            stated.append(ax)
        k = ims_level_halvings(extent, first, info, ax)
        if ax == "z" and first["size_z"] == 1 and extent.get("um_per_unit", 1) == 1:
            out["not_checked"][ax] = "a single plane"                  # in another unit the thickness is wrong by it
        elif size is None:
            out["not_checked"][ax] = unread
        elif k is not None and unread and cannot and not (bf and relative_difference(size * 2 ** k, bf) > 1e-6):
            out["not_checked"][ax] = unread        # Bio-Formats itself gives another size for the level only where pixel_size_corrections did not put it right: a mismatch
            out.setdefault("expected", {})[ax] = size * 2 ** k
        elif k is not None:
            out[f"{ax}_um"] = size * 2 ** k
            if unread:                             # both are then values of Bio-Formats, which can be wrong together: only a difference says something
                out.setdefault("only_differs", {})[ax] = f"{unread}. It fits the pixel size that Bio-Formats gives for the full image, which was not confirmed either"
        else:
            why = "this smaller copy does not have the pixels of the full image halved, so its size is known to about one pixel of its length"
            about = size * ((extent.get("pixels") or {}).get(ax) or first[f"size_{ax}"]) / n
            if bf and not (unread and cannot and relative_difference(about, bf) <= 0.05):       # only to compare with: it is not exact, and must not fill an empty field
                out[f"{ax}_um"] = about
                out.setdefault("within", {})[ax] = 0.05
                out.setdefault("only_differs", {})[ax] = why
            else:
                out["not_checked"][ax] = why
    if lacks:
        of = "the pixel size that Bio-Formats gives for the full image (series 0)"
        out["source"] = f"{out['source']}; {', '.join(lacks).upper()}: {of}" if stated else f"{of}, because {next(iter(lacks.values()))}"
    other = {ax: n for ax, n in (extent.get("pixels") or {}).items() if n != info[f"size_{ax}"] and f"{ax}_um" in out} if not level else {}
    if other:                                      # then the sizes differ for this reason: the length is that of the stated number of pixels
        out["source"] += f"; {OTHER_PIXELS} in Bio-Formats: " + ", ".join(
            f"{info[f'size_{ax}']} in {ax.upper()}, where the file states {n}" for ax, n in other.items())
    if extent.get("z_step") and "z_um" in out:
        out["source"] += "; Z: ResolutionZ in the settings of Andor Fusion"
    if level:
        out["convention"] = "2, 4, 8 ... x the pixel size of the full image, for a level of half its pixels and so on"
    if extent.get("no_unit"):                      # both readings then rest on the same assumption; convert.pixel_size_lines warns
        out["source"] += f"; {NO_UNIT}"
    unknown = ims_unknown_size(first)
    unsure = {ax: 100 * part for ax, part in (extent.get("unsure") or {}).items() if part >= 5e-4 and ax not in unknown
              and (f"{ax}_um" in out) and not (ax == "z" and extent.get("z_step"))}
    if unsure:                                     # as for the three decimals of an .oif (lmproc.oif_pixel_size); convert.pixel_size_lines warns
        out["source"] += "; the file states its ends with six digits, so the true size can be up to " + ", ".join(
            f"{part:.1f} % larger or smaller in {ax.upper()}" for ax, part in unsure.items())
    if unknown:
        out["no_length"] = {ax: ("a smaller copy of the full image, whose " if level else "") + why for ax, why in unknown.items()}
    if extent.get("no_length_unit"):               # "Pixel": an image that 1.3.1 converted holds the number as micrometres, and is made again
        out["no_length"] = dict.fromkeys("xyz", extent["reason"])
    return out


def ims_unknown_size(first: dict) -> dict:
    """{axis: why its size is no measurement} for the full image of an .ims, {} for one with a size: the resolution of a screen in X or Y
    (lmproc.verify.screen_resolution), or 1 um in X, Y and Z, which is a length equal to the number of pixels: a program that makes an .ims from
    pictures without a size writes it. The length is stored with six digits, so 1e-5 is allowed for. Since 1.4.1."""
    size = {ax: first.get(f"physical_size_{ax}_um") for ax in "xyz"}
    if all(v is not None and relative_difference(v, 1.0) <= 1e-5 for v in size.values()):
        return dict.fromkeys("xyz", "size is 1 um in X, Y and Z: the file states its number of pixels as its length, so no size is known")
    screen = {ax: screen_resolution(v) for ax, v in size.items()}
    return {ax: why for ax, why in screen.items() if why} if screen["x"] or screen["y"] else {}


def is_thumbnail(info: dict) -> bool:
    return info["is_rgb"] and info["pixel_type"] == "uint8" and \
        max(info["size_x"], info["size_y"]) <= 1024 and info["size_z"] == 1 and info["size_t"] == 1


def stated_pixel_size(src: Source, series: int) -> dict | None:
    """The second reading of the pixel size of this series as `catalog` makes it (enrich["vendor_pixel_size"]; None: there is none for
    this format), for `lmproc verify`, which has no catalogue."""
    path = str(src.path)
    row = pd.Series(dict(path=path, name=os.path.basename(path), ext=os.path.splitext(path)[1].lower()))
    cfg = {"lasx_derived": {"enabled": False}, "cs_projection": {"enabled": False}, "deconvolved_suffixes": []}
    try:
        return json.loads(probe_file(row, cfg, src)[0][series]["enrich"]).get("vendor_pixel_size")
    except Exception as err:                       # a file that the second reader refuses
        return {"not_checked": dict.fromkeys("xyz", f"the source could not be read a second time: {type(err).__name__}: {err}"[:300])}


def probe_file(row, cfg, src: Source | None = None) -> tuple[list, dict]:
    """Series rows for one vendor file + file-level facts. src: the file, if it is open already; it stays open."""
    series_rows, facts = [], {}
    lifp = lif_structure(row.path, cfg) if row.ext == ".lif" else {}
    # every LAS X image in file order, for the one name resolver (lmproc.naming.resolve_image)
    lif_flat = sorted((e for v in lifp.values() for e in v), key=lambda e: e.get("order", 0))
    lif_paths = [e.get("path", e.get("name", "")) for e in lif_flat]
    lif_spans = [e.get("tiles", 1) for e in lif_flat]
    lif_seen = defaultdict(int)
    dcfg = cfg.get("lasx_derived") or {}
    with Source(row.path) if src is None else contextlib.nullcontext(src) as src:
        facts["reader"] = src.format_name()
        facts["used_files"] = len(src.used_files())
        infos = [src.series_info(s) for s in range(src.series_count)]
        gmd = src.global_metadata() if row.ext in (".vsi", ".oif", ".oib") else {}
        extent = ims_extent(row.path) if row.ext == ".ims" else {}
        sizes = stated_pixel_sizes(row, src, infos, gmd)
        nikon = nd2_facts(row.path) if row.ext == ".nd2" else {}
        lif_by_place = lif_entry_of_each_series(lif_flat, infos)
        # the overview of a cellSens .vsi, or the picture of the label or the slide of a .czi; in any other file a small colour image is an
        # image of the user, and left out without a word up to 1.4.0 (known issue 194)
        # An image of a .vsi that the user took is small, too, when the camera is binned or a region is small: what has its own pixels is no preview (708)
        own_pixels = with_own_pixels(row.path, src, infos) if row.ext == ".vsi" else set()
        thumbs = [is_thumbnail(i) and (row.ext == ".vsi" and i["series"] not in own_pixels or (row.ext == ".czi" and i["name"] in PICTURES)) for i in infos]
        only_thumbs = all(thumbs)
        bf_names = {i["name"] or "" for i in infos}
        bf_count = defaultdict(int)                   # Bio-Formats series per image name (name_key)
        for i in infos:
            bf_count[nm.name_key(i["name"])] += 1
        for info in infos:
            s = info["series"]
            smd = src.series_metadata(s)
            derived_rule, parent_acq = "", ""
            lif_ids = {}
            if row.ext == ".vsi":
                # cellSens files whose pixels are embedded in the .vsi keep the
                # vendor keys at file level: series keys win, file keys fill gaps
                smd = {**gmd, **smd}
                of_vsi = src.vsi_channels.get(s)
                chans = ch.classify_vsi(info, smd, of_vsi is not None)
                enrich = vsi_enrichment(info, smd)
                if of_vsi and of_vsi["changes"]:       # an image that an earlier version converted is made again (convert.vsi_channels_were_exchanged)
                    enrich["channels_put_right"] = sorted(of_vsi["changes"])
                # since 1.4.1 the size of the pixels is read from the .vsi itself: the numbers in the metadata of Bio-Formats can be those
                # of another image. It also fills an empty X, Y or Z.
                own = enrich["vendor_pixel_size"] = sizes[s]
                for ax in "xyz":                # "x" in not_checked: the list of images in the .vsi could not be read
                    if info[f"physical_size_{ax}_um"] is None and "x" not in own["not_checked"]:
                        enrich.pop(f"physical_size_{ax}_um", None)
                        if own.get(f"{ax}_um"):
                            enrich[f"physical_size_{ax}_um"] = own[f"{ax}_um"]
                if projection_rule(os.path.splitext(row["name"])[0], cfg):
                    for c in chans:                 # cellSens projections: names usually absent
                        c["rule"] += ";cs_projection"
            elif row.ext in (".oif", ".oib"):
                chans = ch.classify_oif(info, gmd)
                enrich = {**oif_enrichment(info, gmd), "vendor_pixel_size": sizes[s]}
            elif row.ext == ".lif":
                nmx = info["name"] or ""
                key = nm.name_key(nmx)
                k = lif_seen[key]
                lif_seen[key] += 1
                hit = nm.resolve_image(lif_paths, nmx, k, lif_spans, bf_count[key])
                named = nm.images_named(lif_paths, nmx)
                held = sum(lif_spans[i] for i in named)
                # more images than series: a Bio-Formats that spells the letters right would need another rule (naming.images_named)
                if 0 < held < bf_count[key] or len(named) > bf_count[key]:   # liffile keeps one of several images of a name, and which one is not known
                    hit = None                # (since 1.4.1): the names, the colours or the pixels of another image otherwise
                    lif_ids = dict(lif_entry=-1, lif_tile=0)               # later steps do not look for it by its name either
                ent, tile = (lif_flat[hit[0]], hit[1]) if hit else (None, 0)
                if ent is not None and tile > 0 and len(ent["chans"]) != info["size_c"]:
                    ent = None                # tiles 2..N with unequal channel counts: as in 1.1.0 (module doc)
                props = ent["chans"] if ent else []
                if ent:
                    derived_rule, parent_acq = ent["derived_rule"], ent["parent"]
                    j = named.index(hit[0])   # k-th image of that name
                    lif_ids = dict(lif_entry=j, lif_tile=tile)
                    if len(named) > 1:        # liffile 2026.10.3 and later finds each (convert.names_of_another_lif_image)
                        lif_ids["lif_images_of_name"] = len(named)
                    if nm.name_key(lif_paths[hit[0]]) != key:
                        lif_ids["lif_name"] = lif_paths[hit[0]]
                    if tile == 0:             # identifiers and LIF duplicate detection stay with tile 1
                        lif_ids.update(lif_uuid=ent.get("uuid", ""), lif_memblock=ent.get("memblock", ""),
                                       lif_block_bytes=ent.get("nbytes", 0), lif_index=j)
                elif dcfg.get("enabled", True) and "/" in nmx and nmx.split("/")[0] in bf_names:
                    # liffile structure unavailable for this name: Bio-Formats path fallback
                    derived_rule, parent_acq = "bf-name-child (no liffile entry)", nmx.split("/")[0]
                if info["is_rgb"]:            # a photo of a colour camera: one image of three samples, as for every other format
                    chans = ch.classify_generic(info)
                elif len(props) != info["size_c"]:
                    chans = ch.classify_generic(info)
                    for c in chans:
                        c["rule"] += f";lif-xml-mismatch({len(props)} descriptions vs {info['size_c']} channels)"
                else:
                    chans = ch.classify_lif(props)
                    if ent and tile > 0:
                        for c in chans:
                            c["rule"] += f";lif-tile({tile + 1} of {ent.get('tiles', 1)}; channel descriptions of tile 1)"
                # no OME field is filled for a .lif; the vendor pixel size is only compared (convert)
                stated = lif_by_place[s] if lif_by_place else ent
                enrich = {"vendor_pixel_size": lif_size_of_series(stated["vendor_pixel_size"], info)
                          if stated and stated.get("vendor_pixel_size") else
                          {"source": "LAS X DimensionDescription (Length, NumberOfElements, Unit) read with liffile", "not_checked": dict.fromkeys(
                              "xyz", f"the file holds {bf_count[key]} image(s) or tile(s) of the name {nmx!r}, and liffile gives {held}, so it is not "
                                     "known which entry belongs to this one")}}
            else:
                chans = ch.classify_generic(info)
                if nikon.get("colour_camera") and info["rgb_channel_count"] == 1:
                    chans = ch.of_a_colour_camera(chans)
                if row.ext in STATES_COLOURS:
                    chans = ch.with_file_colours(chans, src.channel_colours(s))
                enrich = {}
                if row.ext == ".ims":
                    enrich = {"vendor_pixel_size": ims_pixel_size(info, extent, infos[0])}
                elif sizes:                        # with the reason in place of a value where the file states none for the image
                    enrich = {"vendor_pixel_size": sizes[s]}
                    if row.ext == ".nd2":          # an empty field, for example the step in Z of a recording of channels first, then planes
                        enrich.update({f"physical_size_{ax}_um": sizes[s][f"{ax}_um"] for ax in "xyz"
                                       if info[f"physical_size_{ax}_um"] is None and sizes[s].get(f"{ax}_um")})
                        enrich.update({k: nikon[k] for k in ("acquisition_utc", "acquisition_local", "acquisition_check") if nikon[k]} if not info.get("acquisition_date") else {})
                if row.ext == ".nd2":                  # whether a camera made the image (analysis.not_a_camera); [] when the file does not say
                    enrich["modality"] = nikon.get("modality") or []
            if thumbs[s] and not only_thumbs:
                action, sclass = "skip:thumbnail", "thumbnail"
            elif only_thumbs and row.ext == ".vsi":
                action, sclass = "skip:header_only", "header_only"
            elif derived_rule:
                sclass = "lasx_derived"
                action = "convert" if dcfg.get("convert", False) else "skip:lasx_derived"
            else:
                action, sclass = "convert", ""
            # rows that are times or planes have no height: the catalogue does not repeat the value of Bio-Formats (known issue 603). `convert` compares it from the file
            none = (enrich.get("vendor_pixel_size") or {}).get("no_length") or {}
            if "y" in none and "x" not in none:
                info = {**info, "physical_size_y_um": None}
            series_rows.append(dict(**info, channels=json.dumps(chans), enrich=json.dumps(enrich),
                                    action=action, series_class=sclass, derived_rule=derived_rule,
                                    parent_acquisition=parent_acq, **lif_ids))
        undecided = [f"image {s} ({infos[s]['name']}): {v['undecided']}" for s, v in src.vsi_channels.items() if v["undecided"]] if row.ext == ".vsi" else []
        if undecided:
            facts["reason"] = "; ".join(([row["reason"]] if row.get("reason") else []) + undecided)
        if row.ext == ".czi":                      # the photos of the slide: cut, or not given at all
            cut = [f"{c}; no image is made of it" for c in (cut_photo(row.path, i) for i in infos) if c]
            said = cut + photos_not_given(row.path, {i["name"] for i in infos})
            if said:
                facts["reason"] = "; ".join(([row["reason"]] if row.get("reason") else []) + said)
        facts["only_thumbnails"] = only_thumbs and bool(infos)
        facts["n_series"] = len(infos)
    return series_rows, facts


def stated_pixel_sizes(row, src, infos: list, gmd: dict) -> list:
    """The pixel size that a Zeiss, Nikon or Olympus file states for each series, read without Bio-Formats (.czi, .lsm, .nd2, .oir, .vsi) or from the
    text of the file that Bio-Formats passes on (.oif, .oib), as lmproc.verify.check_pixel_size takes it. [] for the other formats, whose
    value is taken with the metadata of the series."""
    if row.ext == ".czi":
        return [src.czi_pixel_sizes.vendor(s) for s in range(src.series_count)]
    if row.ext == ".nd2":
        return nd2_pixel_sizes(row.path, infos)
    if row.ext == ".vsi":
        return vsi_pixel_sizes(row.path, src, infos)
    if row.ext == ".lsm":
        return lsm(row.path, infos)
    if row.ext in (".oif", ".oib"):
        return oif(row.path, infos, gmd)
    return oir(row.path, infos) if row.ext == ".oir" else []


def oif_enrichment(info: dict, gmd: dict) -> dict:
    """Vendor values of an Olympus FluoView image (module doc). The capture
    time is LOCAL (no zone) -> 'acquisition_local', never treated as UTC."""
    e = {}
    t = str(gmd.get("[Acquisition Parameters Common] ImageCaputreDate", "") or "").strip().strip("'\"")
    if t:
        e["acquisition_local"] = t
        e["acquisition_local_key"] = "[Acquisition Parameters Common] ImageCaputreDate"
    for kk in ("ObjectiveLens Name", "Magnification", "ObjectiveLens NAValue"):
        if gmd.get(kk) not in (None, ""):
            e[kk] = str(gmd[kk])
    lasers, n = [], 1
    while f"[Acquisition Parameters Common] LaserWavelength{n:02d}" in gmd:
        lasers.append(str(gmd[f"[Acquisition Parameters Common] LaserWavelength{n:02d}"]))
        n += 1
    if lasers:
        e["laser_wavelengths_nm"] = lasers
    return e


# ---------------------------------------------------------------------------
# Series-level duplicates inside DIFFERENT .lif containers
# ---------------------------------------------------------------------------
def lif_block_sha256(path: str, image_path: str, k: int, chunk: int = 64 << 20) -> str:
    """SHA-256 of the raw pixel memory block of the k-th image named
    `image_path` in a .lif (liffile). Streams blocks stored in the .lif; uses
    liffile's reader for blocks stored as frames (e.g. .lifext / .lof)."""
    import hashlib
    import liffile
    with liffile.LifFile(path) as lf:
        images = list(lf.images)
        ims = [images[i] for i in nm.images_named([im.path for im in images], image_path)]     # same name rule as the catalogue (lmproc.naming)
        mb = ims[k].memory_block
        h = hashlib.sha256()
        if len(getattr(mb, "frames", []) or []) == 0:
            fh = mb.parent.filehandle
            fh.seek(mb.offset)
            left = mb.size
            while left > 0:
                b = fh.read(min(chunk, left))
                if not b:
                    raise OSError(f"short read in {path} block {mb.id}")
                h.update(b)
                left -= len(b)
        else:
            h.update(mb.read())
        return h.hexdigest()


def _other_sizes(here, there) -> str:
    """The pixel sizes that differ between two series (rows of the catalogue), in words, or ""."""
    from .verify import relative_difference
    other = []
    for ax in "xyz":
        a, b = (float(v) if pd.notna(v := r.get(f"physical_size_{ax}_um")) else None for r in (here, there))
        if (a is None) != (b is None) or a is not None and relative_difference(a, b) > 1e-6:       # 1e-6: the same number, stored with fewer digits
            other.append(f"{ax.upper()} {'none' if a is None else f'{a:.6g} um'} here, {'none' if b is None else f'{b:.6g} um'} there")
    return "; ".join(other)


def _other_channels(here, there) -> str:
    """The channels that differ between two series (rows of the catalogue) in name, dye or colour, in words, or ""."""
    def of(r):
        chans = json.loads(r["channels"]) if isinstance(r.get("channels"), str) else []
        return [[c.get(k) or "" for k in ("name", "dye", "colour")] for c in chans]
    a, b = of(here), of(there)
    if len(a) != len(b):
        return f"{len(a)} channel(s) here, {len(b)} there" if a and b else ""
    words = lambda c: ", ".join(dict.fromkeys(filter(None, c))) or "no name"
    return "; ".join(f"channel {k} is {words(x)} here, {words(y)} there" for k, (x, y) in enumerate(zip(a, b)) if x != y)


BOTH_KEPT = ("Both are converted, each with its own size and scale bar, and only one can be right: find out which, leave the other file out (exclude_files), and run "
             "--steps catalog,convert, then the other steps, and delete the images of the file that was left out. exclude_files leaves out every image of a file: when a .lif holds other "
             "images, too, leave it in, and delete only the image with the wrong size, with its pictures and tables, or do not use it. Count the recording once")
WHICH_CHANNELS = ("The names and colours of the channels are those of the converted file: make sure that they are the right ones. If they are not, leave that file out (exclude_files) "
                  "and run --steps catalog,convert, then the other steps. This leaves out every image of that file")
OTHER_SIZE = "SAME-PIXELS-OTHER-SIZE"                 # duplicate_of of a series that is kept because its pixel size is another one
SAME_PIXELS_OTHER_SIZE = "same-pixels-OTHER-PIXEL-SIZE (kept)"      # duplicate_relation


def _series_name(r) -> str:
    return f"{r['path']} series {int(r.get('series', 0))}"


def _other_channels_text(here, there) -> str:
    """Two series with the same pixels and the same size, whose channels differ: the text for the one that is not converted, or ""."""
    channels = _other_channels(here, there)
    return f"same pixels, but other channels than {_series_name(there)}, which is converted: {channels}" if channels else ""


def copy_of(here, kept: list):
    """(the series of `kept` that `here` is a copy of, or None; the text on pixel sizes). kept: series with the same pixels that are converted, the canonical one first.
    Images with the same pixels and another pixel size are no copies of each other (UPGRADING, entry 403): nothing here can tell which size is right, and the one
    that was left out could be the right one (known issues 269 and 353)."""
    for there in kept:
        if not _other_sizes(here, there):
            return there, ""
    return None, f"same pixels, but another pixel size than {_series_name(kept[0])}: {_other_sizes(here, kept[0])}"


def keep_copies_with_another_size(files: pd.DataFrame, srows: list, cfg: dict, log=print) -> list:
    """srows, with the series of every .vsi or .oif that was left out because its pixel files are those of another one (dedupe.find_pixel_duplicates) although it states
    another pixel size (known issue 353): it is converted too. Such a copy is opened for this alone. One with the same size and other channels stays
    a duplicate, and is named (known issue 452). One that cannot be opened is named in the column `reason`."""
    out, kept = list(srows), {}
    copies = files[files.duplicate_relation == SAME_PIXELS]
    for i in sorted(copies.index, key=lambda k: (len(copies.path[k]), copies.path[k])):       # not in the order of the folder, which is another one on each computer
        r = copies.loc[i]
        group = kept.setdefault(r.canonical_copy, [{int(x["series"]): x for x in srows if x["path"] == r.canonical_copy}])
        if not group[0]:
            continue                                         # the other file gives no image, which is said elsewhere
        try:
            seen = stamp(r.path)
            with named_when_slow(r.path, log):
                rows, facts = probe_file(r, cfg)
        except Exception as e:                               # recorded, never fatal: nothing of this file is converted
            stop_if_jvm_gone()
            files.at[i, "reason"] += f"; whether it states the same pixel size and channels is not known: it cannot be opened ({repr(e)[:150]})"
            continue
        rows = [dict(x, path=r.path) for x in rows]
        mine = {int(x["series"]): x for x in rows}
        same = next((g for g in group if not any(_other_sizes(x, g[k]) for k, x in mine.items() if k in g)), None)
        if same is not None:                                 # a copy; of another one than the first, when that has its size
            files.at[i, "canonical_copy"] = next(iter(same.values()))["path"]
            for k, x in mine.items():
                text = _other_channels_text(x, same[k]) if k in same else ""
                if text:
                    files.at[i, "reason"] += f"; series {k}: {text}"
                    log(f"WARNING {r.path} series {k} is not converted: {text}. {WHICH_CHANNELS}")
            continue
        group.append(mine)
        for k_, v in facts.items():
            files.at[i, k_] = v
        files.at[i, "file_class"] = r["file_class"] = container_class(os.path.splitext(r["name"])[0], r.ext, cfg)
        files.at[i, "duplicate_relation"], files.at[i, "reason"] = SAME_PIXELS_OTHER_SIZE, f"same PIXEL files as {r.canonical_copy}, but another pixel size: both kept"
        for k, x in mine.items():
            size = _other_sizes(x, group[0][k]) if k in group[0] else ""
            if size:
                text = f"same pixels, but another pixel size than {_series_name(group[0][k])}: {size}"
                files.at[i, "reason"] += f"; series {k}: {size}"
                log(f"WARNING {r.path} series {k}: {text}. {BOTH_KEPT}")
        out += series_rows(rows, i, r, seen)
    return out


def settle_copies(s: pd.DataFrame, pairs: list, log=print) -> None:
    """Of series with the same pixels, those that are not converted. pairs: (index, index of the canonical one). A series with another pixel size is converted too, with its own
    size, and named in run.log and in the column duplicate_check (also in duplicates.csv); up to 1.4.2 it was left out (known issue 269). One with the same size is a
    duplicate; when its channels have other names, dyes or colours, as after a correction in the program of the microscope, it is named (known issue 452)."""
    kept = {}
    for i, k in pairs:
        group = kept.setdefault(k, [k])
        there, text = copy_of(s.loc[i], [s.loc[j] for j in group])
        if there is None:
            s.at[i, "duplicate_of"] = f"{OTHER_SIZE}: same pixels as {s.at[i, 'duplicate_of']} (kept)"
            group.append(i)
            s.at[i, "duplicate_check"] = text
            log(f"WARNING {_series_name(s.loc[i])}: {text}. {BOTH_KEPT}")
            continue
        s.at[i, "action"] = "skip:duplicate-series"
        if there.name != k:
            s.at[i, "duplicate_of"] = f"{there['path']}::" + (str(name_in_the_file(there)) if there["ext"] == ".lif" else f"s{int(there['series'])}")
        text = _other_channels_text(s.loc[i], there)
        if text:
            s.at[i, "duplicate_check"] = text
            log(f"WARNING {_series_name(s.loc[i])} is not converted: {text}. {WHICH_CHANNELS}")


def lif_series_duplicates(series: pd.DataFrame, files: pd.DataFrame, cfg: dict, log=print) -> pd.DataFrame:
    """
    LAS X project files grow: a later copy of a .lif can hold every image of
    an earlier copy plus new ones (different bytes, so no container-level
    duplicate). Images that exist in more than one .lif container are matched
    on (LAS X image UUID, image path, X, Y, Z, C, T, pixel type, acquisition
    time) and PROVEN identical by the SHA-256 of their raw pixel memory block.
    In the non-canonical container (container canonical rule of
    lmproc.dedupe.canonical_order) such a series gets
        action 'skip:duplicate-series' (if it would have been converted),
        duplicate_of '<canonical .lif>::<image path>', series_pixel_sha256.
    Equal keys with DIFFERENT pixel hashes are kept and flagged
    (duplicate_of 'DIFFERENT-PIXELS:...'), never dropped. A series that could not be compared, because its block or
    that of the canonical image cannot be hashed, is kept too, with the reason in column duplicate_check. So is
    tile 2 to N of a tile scan: only tile 1 is compared (NOT_COMPARED). So is a series with another pixel size than the
    canonical one (settle_copies).
    """
    s = series.copy()
    for c in ("duplicate_of", "series_pixel_sha256", "duplicate_check"):
        s[c] = ""
    if s.empty or "lif_uuid" not in s:
        return s
    dc = cfg.get("duplicates") or {}
    if dc.get("lif_series", True) is False:
        return s
    lif = s[(s.ext == ".lif") & s.file_class.isin(PIXEL_CLASSES)].copy()
    if lif.empty:
        return s
    lif["skey"] = [f"{u}|{n}|{x}x{y}x{z}x{c_}x{t}|{p}|{a}" for u, n, x, y, z, c_, t, p, a in zip(
        lif.lif_uuid.fillna(""), lif["name"].fillna(""), lif.size_x, lif.size_y, lif.size_z, lif.size_c,
        lif.size_t, lif.pixel_type, lif.acquisition_date.fillna(""))]
    prio, cut = dict(zip(files.path, files.root_priority)), functools.lru_cache(None)(dd.is_incomplete)
    n_hashed, copies = 0, []
    for key, g in lif.groupby("skey"):
        if g.path.nunique() < 2:
            continue
        hashes = {}
        for i, r in g.iterrows():
            if pd.isna(r.get("lif_index", 0)):         # probe_file gives it to tile 1 only: nothing to hash
                tile = r.get("lif_tile", 0)
                s.at[i, "duplicate_check"] = NOT_COMPARED + (
                    f"tile {int(tile) + 1} of a tile scan; only tile 1 is compared" if pd.notna(tile) and tile > 0
                    else "no LAS X entry was found for this series")
                continue
            try:
                hashes[i] = lif_block_sha256(r.path, r["name"], int(r.get("lif_index", 0) or 0))
                n_hashed += 1
            except Exception as e:                     # cannot prove identity -> keep
                log(f"  lif series dedupe: cannot hash {r.path}::{r['name']}: {e!r}"[:300])
                s.at[i, "duplicate_check"] = f"not done (kept): the pixel block cannot be hashed: {e!r}"[:300]
        for i, hsh in hashes.items():
            s.at[i, "series_pixel_sha256"] = hsh
        order = dd.canonical_order(sorted({(p, prio.get(p, 0)) for p in g.path}), dc, cut)
        canon_path = order[0][0]
        canon = [i for i in g.index if g.at[i, "path"] == canon_path]
        if not canon or canon[0] not in hashes:
            for i in g.index:
                if i in hashes and i not in canon:
                    s.at[i, "duplicate_check"] = (f"not done (kept): the pixel block of the same image in {canon_path} "
                                                  "cannot be hashed")
            continue
        ch_ = hashes[canon[0]]
        for i in g.index:
            if i in canon or i not in hashes:
                continue
            if hashes[i] == ch_:
                s.at[i, "duplicate_of"] = f"{canon_path}::{g.at[i, 'name']}"
                if s.at[i, "action"] == "convert":
                    copies.append((i, canon[0]))
            else:
                s.at[i, "duplicate_of"] = f"DIFFERENT-PIXELS: same key as {canon_path}::{g.at[i, 'name']} (kept)"
    log(f"  lif series dedupe: {n_hashed} series pixel blocks hashed; "
        f"{int((s.duplicate_of.str.len() > 0).sum())} series in a second container")
    n_not = int(s.duplicate_check.str.startswith(NOT_COMPARED).sum())
    n_open = int((s.duplicate_check != "").sum()) - n_not
    if n_not:
        log(f"  {n_not} series (tile 2 to N of a tile scan, or without a LAS X entry) not compared with those of another "
            ".lif file (kept; column duplicate_check)")
    if n_open:
        log(f"  duplicate check NOT done for {n_open} series of .lif files whose pixels could not be hashed (kept; reason "
            "in catalog_series.csv, column duplicate_check, and in duplicates.csv)")
    settle_copies(s, copies, log)
    return s


# bytes of one sample per Bio-Formats pixel type; an unknown type counts as the largest
_SAMPLE_BYTES = {"bit": 1, "int8": 1, "uint8": 1, "int16": 2, "uint16": 2, "int32": 4, "uint32": 4, "float": 4,
                 "double": 8, "complex": 8, "double-complex": 16}
# share of the Java heap that the planes read at one moment by the decoded-hash pass may fill together
PLANE_HEAP_SHARE = 0.25


def plane_bytes(info: dict) -> int:
    """Bytes of one whole decoded plane of a series (Source.series_info)."""
    return (int(info["size_x"]) * int(info["size_y"]) * max(1, int(info.get("rgb_channel_count") or 1))
            * _SAMPLE_BYTES.get(str(info.get("pixel_type")), 16))


class PlaneGate:
    """Lets threads read planes at the same moment only while their bytes together stay within `budget`.
    A plane larger than the whole budget is read alone. budget <= 0: no limit. The gate decides only WHEN a
    plane is read, never what is read, so a digest does not depend on it."""

    def __init__(self, budget: int):
        import threading
        self.budget = int(budget)
        self.used = 0
        self._cond = threading.Condition()

    def hold(self, n: int):
        import contextlib

        @contextlib.contextmanager
        def held():
            if self.budget <= 0:
                yield
                return
            k = min(max(int(n), 1), self.budget)
            with self._cond:
                while self.used + k > self.budget:
                    self._cond.wait()
                self.used += k
            try:
                yield
            finally:
                with self._cond:
                    self.used -= k
                    self._cond.notify_all()
        return held()


_NO_GATE = PlaneGate(0)
_plane_gate = _NO_GATE                 # set by decoded_series_duplicates for the time of its pass


def decoded_series_sha256(path: str, series: int) -> str:
    """SHA-256 over every DECODED plane (Bio-Formats, native order, exact
    dtype) of one series - format-independent pixel identity. Each plane is
    read under the PlaneGate of the running pass (none outside a pass)."""
    import hashlib
    h = hashlib.sha256()
    gate = _plane_gate
    with Source(path) as src:
        info = src.series_info(series)
        n = plane_bytes(info)
        for i in range(info["image_count"]):
            with gate.hold(n):
                h.update(src.read_plane(series, i).tobytes())
    return h.hexdigest()


def decoded_series_duplicates(series: pd.DataFrame, files: pd.DataFrame, cfg: dict, log=print) -> pd.DataFrame:
    """
    Non-LIF containers (cellSens .vsi, FluoView .oif, ...) that are neither
    byte-identical nor .ets-identical can still hold the SAME pixels: on real
    data a cellSens copy had identical decoded planes but different .ets
    bytes (container bookkeeping rewritten). Series of DIFFERENT containers
    with the same (acquisition time, image name, X, Y, Z, C, T, pixel type)
    are compared by decoded_series_sha256; identical -> the series of the
    non-canonical container (lmproc.dedupe.canonical_order) gets action
    'skip:duplicate-series' and duplicate_of '<canonical>::s<series>', unless
    it states another pixel size (settle_copies);
    different -> kept, duplicate_of 'DIFFERENT-PIXELS: ...'. Series without
    an acquisition time are never matched (no candidate key).

    Java heap: every thread holds one whole plane. The planes read at one
    moment are kept within PLANE_HEAP_SHARE of the heap the JVM may use
    (PlaneGate; a larger plane is read alone), and a series that still ends
    in java.lang.OutOfMemoryError is read once more after the others, with
    nothing else running. The digests are those of a pass with one thread.
    """
    s = series.copy()
    for c in ("duplicate_of", "series_pixel_sha256", "duplicate_check"):
        if c not in s:
            s[c] = ""
    dc = cfg.get("duplicates") or {}
    if s.empty or dc.get("decoded_series", True) is False:
        return s
    cand = s[(s.ext != ".lif") & (s.action == "convert") & s.acquisition_date.notna()
             & (s.acquisition_date.astype(str).str.len() > 0)].copy()
    # file_class is part of the key: a deconvolution and its raw parent share
    # acquisition time and dimensions but are different data by definition
    cand["skey"] = [f"{f}|{a}|{n}|{x}x{y}x{z}x{c_}x{t}|{p}" for f, a, n, x, y, z, c_, t, p in zip(
        cand.file_class, cand.acquisition_date.astype(str), cand["name"].fillna(""), cand.size_x, cand.size_y,
        cand.size_z, cand.size_c, cand.size_t, cand.pixel_type)]
    prio, cut = dict(zip(files.path, files.root_priority)), functools.lru_cache(None)(dd.is_incomplete)
    groups = [g for _, g in cand.groupby("skey") if g.path.nunique() > 1]
    todo = [(i, r.path, int(r.series)) for g in groups for i, r in g.iterrows()]
    log(f"  decoded series dedupe: {len(groups)} candidate groups, {len(todo)} series to decode "
        f"({int(dc.get('decode_threads', 8))} threads)")
    all_h = {}
    from concurrent.futures import ThreadPoolExecutor
    global _plane_gate
    heap = jvm_max_heap() if todo else 0
    _plane_gate = PlaneGate(int(heap * PLANE_HEAP_SHARE))
    again = []

    def job(t_):
        i, p, k_ = t_
        try:
            return i, decoded_series_sha256(p, k_), ""
        except Exception as e:                     # cannot prove identity -> keep
            return i, None, repr(e)[:200]
    def cannot_read(i, err):
        log(f"  decoded series dedupe: cannot read {s.at[i, 'path']} s{s.at[i, 'series']}: {err}")
    try:
        with ThreadPoolExecutor(int(dc.get("decode_threads", 8))) as ex:
            for t_, (i, hsh, err) in zip(todo, ex.map(job, todo)):
                if hsh is not None:
                    all_h[i] = hsh
                elif _out_of_java_heap(err):
                    again.append(t_)
                else:
                    cannot_read(i, err)
        for t_ in again:                               # the pool has ended: nothing else reads now
            i, hsh, err = job(t_)
            if hsh is None:
                cannot_read(i, err)
            else:
                all_h[i] = hsh
                log(f"  decoded series dedupe: {s.at[i, 'path']} s{s.at[i, 'series']} ran out of Java heap "
                    f"beside other series and was read again alone")
    finally:
        _plane_gate = _NO_GATE
    n_h, copies = len(all_h), []
    for g in groups:
        hashes = {i: all_h[i] for i in g.index if i in all_h}
        for i, hsh in hashes.items():
            s.at[i, "series_pixel_sha256"] = "decoded:" + hsh
        order = dd.canonical_order(sorted({(p, prio.get(p, 0)) for p in g.path}), dc, cut)
        canon_path = order[0][0]
        ci = [i for i in g.index if g.at[i, "path"] == canon_path and i in hashes]
        if not ci:
            continue
        for i in g.index:
            if i == ci[0] or i not in hashes or g.at[i, "path"] == canon_path:
                continue
            if hashes[i] == hashes[ci[0]]:
                s.at[i, "duplicate_of"] = f"{canon_path}::s{int(g.at[ci[0], 'series'])}"
                copies.append((i, ci[0]))
            else:
                s.at[i, "duplicate_of"] = (f"DIFFERENT-PIXELS: same key as {canon_path}::s"
                                           f"{int(g.at[ci[0], 'series'])} (kept)")
    settle_copies(s, copies, log)
    log(f"  decoded series dedupe: {n_h} series decoded and hashed; "
        f"{int((s.action == 'skip:duplicate-series').sum())} series now skip:duplicate-series in total")
    return s


def series_rows(rows: list, i, r, seen: str) -> list:
    """The rows of probe_file for the container in row `r` (index i) of the file table, with what every series row holds of its container. seen: source_change.stamp."""
    for x in rows:
        x.update(file_index=i, path=r.path, rel=r.rel, root=r.root, session=r.session, session_container=r.get("session_container", ""),
                 rel_in_session=r.get("rel_in_session", ""), file_class=r.file_class, stem=os.path.splitext(r["name"])[0], ext=r.ext,
                 payload_bytes=r.payload_bytes, source_stamp=seen)
        x["series_class"] = x["series_class"] or r.file_class
    return rows


def mark_duplicate_containers(files: pd.DataFrame, series: pd.DataFrame) -> pd.DataFrame:
    """A container none of whose series is converted any more because every
    convertible series is a duplicate-series becomes file_class 'duplicate'
    (relation 'same-decoded-pixels' / 'lif-images-all-in-other-container')."""
    f = files.copy()
    if series.empty or "duplicate_of" not in series:
        return f
    by_path = {p: i for i, p in f.path.items()}
    for p, g in series.groupby("path"):
        dup = g[g.action == "skip:duplicate-series"]
        if dup.empty or (g.action == "convert").any() or (g.action == "hold:NODATE").any():
            continue
        canon = sorted({x.split("::")[0] for x in dup.duplicate_of})
        j = by_path[p]
        rel = "same-decoded-pixels" if not p.lower().endswith(".lif") else "lif-images-all-in-other-container"
        f.at[j, "reason"] = (f"every convertible series has identical pixels in {';'.join(canon)} "
                             f"({len(dup)} series; was {f.at[j, 'file_class']})")
        f.at[j, "file_class"] = "duplicate"
        f.at[j, "duplicate_relation"] = rel
        f.at[j, "canonical_copy"] = ";".join(canon)
    return f


# ---------------------------------------------------------------------------
def build_catalog(cfg: dict, log=print) -> dict:
    start_jvm(cfg.get("jvm_heap", "1g"))
    wd = cfg["work_dir"]
    os.makedirs(wd, exist_ok=True)
    denied, excluded = [], []
    whole = cfg.get("exclude_match", "components") == "components"     # with 'prefix' the text need not be a whole path
    left, outside = dd.as_in_sources(cfg.get("exclude_paths"), cfg["sources"])
    dup = cfg.get("duplicates") or {}
    if dup.get("prefer"):                       # the same folder in another spelling, as for exclude_paths (known issue 605)
        prefer, apart = dd.as_in_sources(dup["prefer"], cfg["sources"])
        cfg = dict(cfg, duplicates=dict(dup, prefer=prefer))
        if apart:
            log("WARNING: duplicates.prefer names what lies in none of the sources, so it prefers nothing: " + ", ".join(apart))
    left_files, outside_files = dd.as_in_sources(cfg.get("exclude_files"), cfg["sources"])
    walked = walk_sources(cfg["sources"], [cfg["output_root"]] + left,
                          exclude_dir_names=cfg.get("exclude_dir_names") or [],
                          exclude_match=cfg.get("exclude_match", "components"),
                          denied=denied, excluded=excluded,
                          session_containers=cfg.get("session_containers") or [],
                          exclude_files=left_files)
    for inner, outer in inner_sources(cfg["sources"]):
        log(f"catalog: the source {inner} lies in the source {outer}: each file is listed once, under the source that comes first")
    save_table(pd.DataFrame(denied, columns=["path", "error", "winerror", "errno"]), os.path.join(wd, "access_denied.csv"))
    save_table(excluded_table(excluded, cfg), os.path.join(wd, "excluded_paths.csv"))
    left_out = sources_inside_the_output(cfg, excluded, log)
    unused = {dd.one_form(n).casefold(): n for n in cfg.get("exclude_dir_names") or [] if n}
    for e in excluded:
        if e["rule"].startswith("exclude_dir_names:"):
            unused.pop(dd.one_form(e["rule"].split(":", 1)[1]).casefold(), None)
    if unused:
        log("WARNING: exclude_dir_names names what no folder of the sources is called, so it excludes nothing (misspelt? the whole name of a folder is needed; folders inside one that is left out already "
                "are not looked at): "
            + ", ".join(map(str, unused.values())))
    if whole:
        used = {e["rule"].split(":", 1)[-1] for e in excluded}
        for key in ("exclude_paths", "exclude_files"):
            gone = [p for p in cfg.get(key) or [] if p and p not in used and not os.path.lexists(p)]
            if gone:
                log(f"WARNING: {key} names what is not there, so it excludes nothing (misspelt?): " + ", ".join(gone))
        for key, far, wrong, kind in (("exclude_paths", outside, os.path.isfile, "files (name them in exclude_files)"),
                                      ("exclude_files", outside_files, os.path.isdir, "folders (name them in exclude_paths)")):
            far = [p for p in far if os.path.lexists(p)]
            if far:
                log(f"WARNING: {key} names what lies in none of the sources, so it excludes nothing: " + ", ".join(far))
            other = [p for p in cfg.get(key) or [] if p and p not in far and wrong(p)]
            if other:
                log(f"WARNING: {key} names {kind}, so it does not exclude them: " + ", ".join(other))
    if denied:
        log(f"WARNING: {len(denied)} folder(s) or file(s) could not be read (listed in access_denied.csv):")
        for d in denied:
            log(f"   denied: {d['path']}  [{d['error']}]")
    hashes = os.path.join(wd, "content_hashes.csv")
    usable = dd.check_hash_table(hashes, log)
    files = classify_files(walked, cfg, cache_csv=hashes if usable else None, log=log)
    if usable and os.path.exists(hashes):          # it gets a row only for a file that no earlier run hashed
        note_kept(hashes)
    n_todo = files.file_class.isin(PIXEL_CLASSES).sum()
    srows = []
    n_unreadable = 0           # vendor files Bio-Formats could not open (not the documented stubs and headers)
    for n, (i, r) in enumerate(containers_to_open(files, cfg, log), 1):
        closed = closed_pixel_folder(r.path, r.ext, denied)
        if closed:                                # Bio-Formats would give the small preview picture in the .vsi for the image
            files.at[i, "file_class"], files.at[i, "reason"] = "unreadable", f"a folder of its pixel files cannot be read: {closed}"
            log(f"UNREADABLE {r.path}: a folder of its pixel files cannot be read, so it is not opened: {closed}. See that you may open this "
                "folder, and run catalog again")
            n_unreadable += 1
            continue
        try:
            seen = stamp(r.path)                  # before it is opened, so that a change from here on is found (lmproc/source_change.py)
            with named_when_slow(r.path, log):
                refuse_unfilled_nd2(r.path, r.ext, cfg)
                rows, facts = probe_file(r, cfg)
            for k_, v in facts.items():
                files.at[i, k_] = v
            if facts.get("reason"):
                log(f"WARNING {r.path}: {facts['reason']}")
            if not rows:
                # e.g. 1 KB LAS X project stubs with no image element
                files.at[i, "file_class"] = "unreadable"
                files.at[i, "reason"] = f"no image series in the container ({r.bytes} B; {facts.get('reader', '')})"
                continue
            for x in rows[:1]:                                   # the date of an .nd2 on which the file contradicts itself
                said = json.loads(x.get("enrich") or "{}").get("acquisition_check") or ""
                if "is not used" in said:
                    log(f"WARNING {r.path}: {said}. The image is filed under the date of the text, or without one. Look at the date in NIS-Elements")
            if r.ext == ".nd2" and (cfg.get("convert") or {}).get("on_incomplete_source", "refuse") == "refuse" and dd.is_incomplete(r.path) and not any(json.loads(x.get("enrich") or "{}").get(k) for x in rows for k in ("acquisition_utc", "acquisition_local")):
                # cut short: its date was in the part that is missing. It would be held as undated, and nothing would say why (known issue 610)
                files.at[i, "file_class"] = "unreadable"
                files.at[i, "reason"] = why = complete.why_not(complete.check(r.path)["reason"])
                log(f"INCOMPLETE {r.path}: {why}. Its date cannot be read either. Copy the file again from where it was first saved. If no whole copy exists, "
                    "convert.on_incomplete_source: convert with undated.action: convert converts what is there")
                n_unreadable += 1
                continue
            if facts.get("only_thumbnails") and r.payload_bytes > r.bytes and dd.is_incomplete(r.path):
                # a .vsi with its folder of pixel files, of which Bio-Formats gives nothing but the small overview
                files.at[i, "file_class"] = "unreadable"
                files.at[i, "reason"] = f"{complete.why_not(complete.check(r.path)['reason'])}; only its overview picture can be read"
                log(f"INCOMPLETE {r.path}: {complete.check(r.path)['reason']}. Only its overview picture can be read. Copy the file again from "
                    "where it was first saved")
                n_unreadable += 1
                continue
            if facts.get("only_thumbnails"):
                files.at[i, "file_class"] = "header_only"
                files.at[i, "reason"] = (files.at[i, "reason"] or "") + "; only cellSens thumbnail readable"
                continue
            if r.file_class == "header_only":
                # No .ets folder, but the .vsi itself holds a full image (cellSens
                # stores small acquisitions and its own projections inside the
                # .vsi). Classify by name rules now that pixels are proven.
                cls = container_class(os.path.splitext(r["name"])[0], r.ext, cfg)
                files.at[i, "file_class"] = cls
                files.at[i, "reason"] = "pixel data embedded in the .vsi (no .ets folder)"
                r = r.copy()
                r["file_class"] = cls
            srows += series_rows(rows, i, r, seen)
        except Exception as e:  # recorded, never fatal
            stop_if_jvm_gone()                    # Ctrl+C: the file is not at fault
            if r.file_class == "header_only" and r.ext == ".oif":
                files.at[i, "reason"] = f"no .oif.files companion folder; Bio-Formats: {repr(e)[:200]}"
            elif r.ext == ".vsi" and r.payload_bytes == r.bytes:
                files.at[i, "file_class"] = "header_only"
                files.at[i, "reason"] = f"no .ets pixel folder; Bio-Formats: {repr(e)[:200]}"
            elif "No images found" in repr(e):
                files.at[i, "file_class"] = "unreadable"
                files.at[i, "reason"] = (f"no image series in the container ({r.bytes} B; Bio-Formats: "
                                         f"{repr(e)[:120]}) - empty LAS X project stub")
            else:
                files.at[i, "file_class"] = "unreadable"
                files.at[i, "reason"] = why_not_opened(r.path, e, log)
                n_unreadable += 1
        if n % 25 == 0:
            log(f"  probed {n}/{max(n, n_todo)}")
    series = pd.DataFrame(keep_copies_with_another_size(files, srows, cfg, log=log))
    series = lif_series_duplicates(series, files, cfg, log=log)
    series = decoded_series_duplicates(series, files, cfg, log=log)
    files = mark_duplicate_containers(files, series)
    series = assign_dates_and_names(series, cfg, all_sessions=sorted(set(files.session.fillna("")) - {""}), files=files, log=log)
    for r in series[series.action == "convert"].itertuples() if not series.empty else ():
        if nm.no_name(nm.safe(r.stem)) and r.out_base.startswith(nm.stand_in(r.stem)):
            log(f"  {r.path}: its outputs are named {r.out_base}, because the file name has no letter from A to Z and no digit, is a word that Windows keeps for a device (con, com1), "
                "or is a word that a table gives back as missing (NA, for example)")
    say_lost_signs(series, log)
    say_shared_folders(series, log)
    say_coloured_transmitted(series, log)
    files["converted_copy"] = converted_copies(files, set() if series.empty else set(series[series.action == "convert"].path))
    lost = files[(files.file_class == "header_only") & (files.converted_copy == "")]
    if len(lost):
        log(f"  WARNING: {len(lost)} .vsi or .oif file(s) hold no pixels, because the folder with the pixel files is not beside them, and no converted file is a copy of them: "
            + ", ".join(sorted(lost.path)[:10]) + (f" and {len(lost) - 10} more" if len(lost) > 10 else "")
            + ". Look for the folder where the file was first saved (missing_pixel_data.csv)")
    stop_if_jvm_gone()                            # Ctrl+C: what could not be compared would be kept in these tables
    save_table(files, os.path.join(wd, "catalog_files.csv"))
    if len(series):                               # cli.earlier_catalogue: no step draws a scale bar by a catalogue without this column
        series["catalog_version"] = __version__
    save_table(series, os.path.join(wd, "catalog_series.csv"))
    from .report import derived_table, folder_date_issues
    save_table(derived_table(files, series), os.path.join(wd, "derived_not_reprocessed.csv"))
    save_table(missing_pixel_table(files, cfg), os.path.join(wd, "missing_pixel_data.csv"))
    dfile = duplicates_csv(files)
    dser = duplicate_series_csv(series)
    save_table(pd.concat([dfile.assign(level="container"), dser.assign(level="series")], ignore_index=True),
               os.path.join(wd, "duplicates.csv"))
    save_table(folder_date_issues(series), os.path.join(wd, "folder_date_issues.csv"))
    save_table(path_too_long_table(series), os.path.join(wd, "path_too_long.csv"))
    # n_unreadable and the denied folders are failures of the step (lmproc.cli counts them in the exit code).
    # Not counted, because they are documented outcomes of a readable file: a container with no image series
    # (empty LAS X project stub) and a .vsi or .oif header without its folder of pixel files (header_only).
    return dict(files=files, series=series, denied=denied, excluded=excluded, n_unreadable=n_unreadable, n_left_out=left_out)


def name_in_the_file(r) -> str:
    """The name of an image of a .lif as the file states it: Bio-Formats spells a letter beyond Latin-1 as two others, \u0141\u00f3d\u017a as A\u00f3dz (known issue
    606). Without such a letter, and for every other format, the name that Bio-Formats gives. r: a row of the catalogue (an entry of itertuples() or a Series)."""
    given = getattr(r, "lif_name", None)
    return given if isinstance(given, str) and given else r["name"] if isinstance(r, pd.Series) else r.name


def say_lost_signs(series: pd.DataFrame, log=print) -> None:
    """A WARNING for the images whose folder or file name holds a sign or letter that says something and that no output name keeps
    (naming.lost_signs): `-Auxin` and `+Auxin`, `10 µM` and `10 M`, or that was cut (known issue 581). The names stay as they are. The
    description of a session keeps no + and no -, so they are looked for in the names that were made."""
    if series.empty:
        return
    said = {}
    for r in series[series.action == "convert"].itertuples():
        parts = os.path.splitext(str(r.rel))[0].replace("\\", "/").split("/") + ([name_in_the_file(r)] if r.ext == ".lif" and isinstance(r.name, str) else [])
        made, whole = f"{r.out_folder}/{r.out_base}", nm.safe(parts[-1].split("/")[-1], 1000)
        lost = {x for p in parts for x in nm.lost_signs(p)} | {x for p in parts for x in "+-" if nm.marks(p, x) > nm.marks(made, x)}
        if r.ext == ".lif":                         # Bio-Formats gives a letter beyond Latin-1 as two others: \u03b1 as \u00b1, \u03b2 as \u00b2
            lost |= {x for x in parts[-1] if ord(x) > 159 and not x.isalpha()} if name_in_the_file(r) == r.name else set()
        if len(whole) > 30 and whole[:30] in str(r.out_base) and whole not in str(r.out_base):
            lost.add(f"its end '{whole[-15:]}'")
        if lost:
            said[(r.path, r.series)] = (sorted(lost), made, f" image '{name_in_the_file(r)}'" if r.ext == ".lif" else "")
    if said:
        log(f"  WARNING: {len(said)} image(s) have signs or letters in their folder, file or image name that output names cannot hold, or a name that is too long, so the "
            "output name can say less than the source or something else (-Auxin becomes Auxin): "
            + "; ".join(f"{p}{i} -> {m} (without {' '.join(x)})" for (p, _), (x, m, i) in list(said.items())[:10]) + (f"; and {len(said) - 10} more" if len(said) > 10 else "")
            + ". The tables name the source of every image; rename the folders or files if the difference matters")


def say_shared_folders(series: pd.DataFrame, log=print) -> None:
    """A WARNING when session folders with different names give one output folder, such as `L\u00e9a K` and `Lea K` of one day (known issue 607). Names that
    differ only in their dates, in spaces or in the signs between words are one name here. Names that a person confirmed in sessions.csv are meant so."""
    if series.empty:
        return
    shared = {}
    for r in series[series.action == "convert"].itertuples():
        if r.naming_status != "CONFIRMED" and isinstance(r.name_session, str):
            words = re.sub(r"[\W_]+", " ", dd.one_form(nm.without_dates(r.name_session))).strip().casefold()
            shared.setdefault(r.out_folder, {}).setdefault(words, r.name_session)
    shared = {k: list(v.values()) for k, v in shared.items() if len(v) > 1}
    if shared:
        log(f"  WARNING: {len(shared)} output folder(s) take the images of source folders with different names: "
            + "; ".join(f"{k} <- {', '.join(v[:5])}" for k, v in list(shared.items())[:10]) + (f"; and {len(shared) - 10} more" if len(shared) > 10 else "")
            + ". If they are different samples, write different names into description_confirmed of sessions.csv and run all steps again")


def say_coloured_transmitted(series: pd.DataFrame, log=print) -> None:
    """A WARNING for channels that have a word of transmitted light in their name and a colour in the file (channels.with_file_colours)."""
    if series.empty:
        return
    said = [f"{r.path} ({c.get('name')})" for r in series[series.action == "convert"].itertuples() if ch.COLOURED_TL in str(r.channels)
            for c in json.loads(r.channels) if ch.COLOURED_TL in str(c.get("rule"))]
    if said:
        log(f"  WARNING: {len(said)} channel(s) have a name of transmitted light and a colour in the file, so ImProc does not know which of the two they are. They are drawn in grey "
            "and are in no merge: " + ", ".join(said[:10]) + (f" and {len(said) - 10} more" if len(said) > 10 else "") + ". Name the channel by its dye if it is fluorescence")


def sources_inside_the_output(cfg: dict, excluded: list, log=print) -> int:
    """The number of folders of a source that were left out because output_root holds the source folder: the scan never enters
    output_root. Said in the log and counted in the exit code (up to 1.4.0 only excluded_paths.csv had them, KNOWN_ISSUES 184)."""
    out, n = cfg["output_root"], 0
    for src in cfg["sources"]:
        left = [e["path"] for e in excluded if e["rule"].endswith(":" + out) and dd.is_under(e["path"], src)] if dd.is_under(src, out) else []
        if left:
            log(f"catalog FAILED: the source folder {src} lies inside output_root ({out}), which is never searched. {len(left)} folder(s) "
                "of the source were left out with all their images: " + ", ".join(left[:10])
                + (f" and {len(left) - 10} more" if len(left) > 10 else "") + ". Choose an output_root that does not hold a source folder")
        n += len(left)
    return n


def construct_label(r, cfg) -> tuple:
    """
    (label, source) for an image from config['constructs'] DATED WINDOWS
    (lmproc.constructs). Kept for backward compatibility; the full record
    (window, fp_channel) is lmproc.constructs.construct_label.
    """
    d = cons.construct_label(r.rel, r.acq_local_date, cfg.get("constructs") or {},
                             image_name=getattr(r, "name", None) if getattr(r, "ext", "") == ".lif" else None)
    return d["construct"], d["construct_source"]


NODATE = "NODATE"
# action of a series whose output files would have paths longer than naming.MAX_OUTPUT_PATH: it is not converted and is
# listed in path_too_long.csv; the other series are converted (up to 1.3.1 one such series stopped the whole run)
PATH_TOO_LONG = "hold:PATH_TOO_LONG"
# duplicate_check of a series whose place in the .lif file is not known, so that nothing could be read and compared:
# tile 2 to N of a LAS X tile scan (KNOWN_ISSUES 1), or an image that liffile does not name (lif_series_duplicates)
NOT_COMPARED = "not compared (kept): "


def _date_key(d) -> str:
    """Grouping/lookup key for a local date: ISO string, or 'NODATE'.
    (pandas groupby(dropna=False) yields NaN for None while str(None) is
    'None' - the cause of the KeyError crash on undated LAS X series.)"""
    if d is None or (isinstance(d, float) and d != d):
        return NODATE
    return str(d)


def _name_clashes(s: pd.DataFrame) -> list:
    """Indices of action=='convert' rows whose (out_folder, out_base) equals that of another such row when
    compared case-insensitively (casefold): NTFS and most SMB shares treat 'Cell1' and 'cell1' as one file."""
    conv = s[s.action == "convert"]
    if conv.empty:
        return []
    key = conv.out_folder.astype(str).str.casefold() + "/" + conv.out_base.astype(str).str.casefold()
    return sorted(conv.index[key.duplicated(keep=False)])


def unique_out_bases(s: pd.DataFrame) -> pd.DataFrame:
    """Last round of the output-name assignment (after the parent-folder and copy-tag rounds of
    assign_dates_and_names): rows that still share an output name, compared case-insensitively, get
    '__s<series>' appended, and rows that clash after that get '__<first 8 hex digits of SHA-1 of the source
    path>'. Only clashing rows change, so every name that was already unique is kept. Raises ValueError,
    before any conversion, when names are still not unique: two series would otherwise share one OME-TIFF."""
    s = s.copy()
    suffixes = (lambda r: f"__s{int(r['series']):02d}",
                lambda r: "__" + hashlib.sha1(str(r["path"]).encode("utf8")).hexdigest()[:8])
    for suffix in suffixes:
        for i in _name_clashes(s):
            s.at[i, "out_base"] = str(s.at[i, "out_base"]) + suffix(s.loc[i])
    left = _name_clashes(s)
    if left:
        raise ValueError("output names are not unique (case-insensitive) after every renaming round; two series "
                         "would write one OME-TIFF:\n" + "\n".join(
                             f"{s.at[i, 'out_folder']}/{s.at[i, 'out_base']}  <- {s.at[i, 'path']} series "
                             f"{s.at[i, 'series']}" for i in left))
    return s


def output_places(cfg: dict) -> dict:
    """Where the outputs of a run go, as longest_outputs() takes it: output_root, analysis.output_root (None when it is not
    set), analysis.combined_dir and the merges of render."""
    from .analysis import settings
    acfg = settings(cfg)
    return dict(out_root=os.path.abspath(cfg["output_root"]), merges=(cfg.get("render") or {}).get("merges") or {},
                figures_root=os.path.abspath(acfg["output_root"]) if acfg.get("output_root") else None,
                combined_dir=acfg.get("combined_dir") or "analysis_ALL")


def longest_output(r, out_root: str, merges=(), **places) -> int:
    """The larger one of longest_outputs()."""
    return max(longest_outputs(r, out_root, merges, **places))


def longest_outputs(r, out_root: str, merges=(), figures_root=None, combined_dir="analysis_ALL") -> tuple:
    """(characters of the longest path below out_root, the same below figures_root or 0 without one) that render, analyse or
    convert writes for this catalogue row (r.out_folder, r.out_base): the PNG names with the names of its own channels, the
    longest name of an analysis file, and the longest name in meta/. Up to 1.3.1 every channel counted as one with a name
    of 30 characters in a time series. figures_root, combined_dir: analysis.output_root (None: the figures are below
    out_root) and analysis.combined_dir. The two roots can be one folder; each has its own key, so each gets its number."""
    try:
        chans = json.loads(r.channels)
    except (AttributeError, TypeError, ValueError):
        chans = None
    if r.file_class == "cs_projection" or not chans:      # the names can come from the parent image (lmproc/csmip.py)
        chans = [dict(index=0, name="x" * 30, colour="magenta")]
    variants = ["rgb", *map(str, merges)] + [
        f"ch{int(c.get('index') or 0):02d}_{nm.safe(c.get('name') or 'unnamed', 30)}_{c.get('colour') or 'grey'}" for c in chans]
    size_t = getattr(r, "size_t", None)
    end = ".png" if size_t in (0, 1) else "__Tmax.png"    # an unknown number of time points counts as several
    images = [("png", f"__{v}{end}") for v in variants] + [("meta", ".original_metadata.json")]
    figures = [("analysis", "__flim_lasx_components_ch00.json"), (combined_dir, "__analysis_ALL.pdf")]

    def length(root, names):
        return max(len(os.path.join(root, r.out_folder, sub, r.out_base + ending)) for sub, ending in names)
    if not figures_root:
        return length(out_root, images + figures), 0
    return length(out_root, images), length(figures_root, figures)


def how_to_shorten(held: pd.DataFrame, places: dict) -> str:
    """What to do about these series (rows of the catalogue): which folder to shorten, and by how much."""
    below_root, below_figures = map(max, zip(*(longest_outputs(r, **places) for r in held.itertuples())))
    return nm.how_to_shorten([("output_root", places["out_root"], below_root),
                              ("analysis.output_root", places["figures_root"], below_figures)])


def path_too_long_table(series: pd.DataFrame) -> pd.DataFrame:
    """path_too_long.csv: the series that are held because of the length of their output paths."""
    cols = ["session", "path", "series", "name", "out_folder", "out_base", "max_path_len"]
    if series.empty or "action" not in series:
        return pd.DataFrame(columns=cols + ["characters_too_many"])
    held = series[series.action == PATH_TOO_LONG]
    return held.reindex(columns=cols).assign(characters_too_many=held.max_path_len.astype(int) - nm.MAX_OUTPUT_PATH)


# File names that microscope programs give by themselves. Two files of such a name in different folders have nothing to do with each other.
GIVEN_BY_THE_PROGRAM = re.compile(r"(image|img|snap|snapshot|snap[ _-]?image|experiment|exp|series|untitled|new|capture|captured|position|pos|"
                                  r"stack|z[ _-]?stack|time[ _-]?(series|lapse)|scan|tile[ _-]?scan|acquisition|acq|project|process|file|"
                                  r"movie|video|photo|region)?[\s_.()#-]*\d*[\s_.()#-]*", re.I)


class ParentImages:
    """Finds the image that a deconvolved file or a cellSens projection was made of. The files say only its name.

    1. The file of that name in the same folder, or in the folder of an exact copy of the deconvolved file. When it is a duplicate, the
       copy that is in the catalogue stands for it. When it is there and gives no date (unreadable, undated), nothing is looked for elsewhere.
    2. Else, in the same session folder, the file of that name in the nearest folder, when there is only one. Of several of one day the one that lies in the
       folders of the same names as the deconvolved file (raw/slideA for decon/slideA). When the file that lies there cannot be used, none is taken.
    3. Else, in the other session folders, when there is only one, and its name is not one that microscope programs give by themselves.
    For 2 and 3 X and Y must be equal, for 3 also Z (of a deconvolved file), C and T. In no place may it be younger than what was made of it.
    Up to 1.4.0 the first image of that name in the session was taken, or the only one in all sessions, whatever it was."""
    SAME, SESSION, OTHER = "", "(another folder)", "(another session)"

    def __init__(self, rows: pd.DataFrame, files: pd.DataFrame | None):
        self.rows, self.named, self.copy_of, self.copies = defaultdict(list), defaultdict(list), {}, defaultdict(list)
        for r in rows.itertuples():
            self.rows[r.path].append(r)
        there = {}
        if files is not None:
            for r in files.itertuples():
                if r.file_class in ("duplicate", "header_only") and isinstance(r.canonical_copy, str) and r.canonical_copy:
                    self.copy_of[r.path] = r.canonical_copy
                    self.copies[r.canonical_copy].append(r.path)
                if r.file_class in ("raw", "duplicate", "header_only", "unreadable"):
                    there[r.path] = r.session
        there.update((r.path, r.session) for r in rows.itertuples())
        for path, session in there.items():
            self.named[os.path.splitext(os.path.basename(path))[0].lower()].append((path, session if isinstance(session, str) else ""))

    def of_that_name(self, child, stem: str) -> list:
        """The files of that name in the same session folder, else in the others, which find() did not take."""
        session, there = child.session if isinstance(child.session, str) else "", [x for x in self.named.get(stem.lower(), []) if x[0] != child.path]
        return sorted(p for p, s in there if s == session) or sorted(p for p, _ in there)

    def in_the_catalogue(self, path: str) -> str:
        """The path that has the rows of this file: itself, or its canonical copy ("": neither)."""
        for _ in range(8):
            if path in self.rows or path not in self.copy_of:
                break
            path = self.copy_of[path]
        return path if path in self.rows else ""

    @staticmethod
    def _one_image(rows: list, child):
        """The image of a file that has the date: the one with the name of `child`, else one with its X and Y; None when they differ in date."""
        rows = ([r for r in rows if isinstance(r.name, str) and r.name and r.name == child.name]
                or [r for r in rows if (r.size_x, r.size_y) == (child.size_x, child.size_y)] or rows)
        return rows[0] if len({r.acq_local_date for r in rows}) == 1 and rows[0].acq_local_date is not None else None

    @staticmethod
    def _when(r):
        """UTC; for an .lsm, .oif or .oib the clock of the microscope's computer, as if it were UTC."""
        local = json.loads(r.enrich).get("acquisition_local") if isinstance(r.enrich, str) else None
        return nm.parse_utc(r.acq_utc) or nm.parse_utc(r.acquisition_date) or nm.parse_utc(str(local).strip("'\" "))

    @staticmethod
    def _fits(row, child, axes: str) -> bool:
        if any(getattr(row, f"size_{a}") != getattr(child, f"size_{a}") for a in axes):
            return False
        a, b = map(ParentImages._when, (row, child))
        return a is None or b is None or (a - b).total_seconds() < 86400          # a day: the clocks of two computers, and local times

    def find(self, child, stem: str) -> tuple:
        """(row of the image, SAME, SESSION or OTHER), or (None, "")."""
        def folder(p):
            return os.path.normcase(os.path.dirname(os.path.abspath(p)))
        itself = {child.path, *self.copies.get(child.path, ())}
        same_name = [(p, s) for p, s in self.named.get(stem.lower(), []) if p not in itself]
        homes = {folder(p) for p in itself}
        near = [p for p, _ in same_name if folder(p) in homes]
        if near:
            near = [p for p in near if os.path.splitext(p)[1].lower() == child.ext] or near
            found = {q: self._one_image(self.rows[q], child) for q in map(self.in_the_catalogue, near) if q}
            dated = [r for r in found.values() if r is not None]
            one = len(dated) == len(found) and len({r.acq_local_date for r in dated}) == 1 and self._fits(dated[0], child, "")
            return (dated[0], self.SAME) if one else (None, "")
        session = child.session if isinstance(child.session, str) else ""
        own, where = [p for p, s in same_name if s == session], self.OTHER
        if own:                                                                   # the nearest: most folders in common with the child
            def shared(p):
                return len(os.path.commonprefix([folder(p).split(os.sep), folder(child.path).split(os.sep)]))
            deepest = max(map(shared, own))
            own, where, axes = [p for p in own if shared(p) == deepest], self.SESSION, "xy"
        elif not GIVEN_BY_THE_PROGRAM.fullmatch(stem):
            own, axes = [p for p, _ in same_name], "xyct" + ("z" if child.file_class == "deconvolved" else "")
        found = {q for q in map(self.in_the_catalogue, own) if q}
        rows = [self._one_image(self.rows[q], child) for q in sorted(found)]
        if where == self.SESSION and None not in rows and len({r.acq_local_date for r in rows}) == 1:
            def below(p):                                                         # the folders below raw/ or decon/; of a copy its own ones
                return folder(p).split(os.sep)[deepest + 1:]
            like = {self.in_the_catalogue(p) for p in own if below(p) and below(p) == below(child.path)}       # "": there, but it cannot be used
            rows = [r for r in rows if like == {r.path}] if like or len(rows) > 1 else rows
        row = rows[0] if len(rows) == 1 else None
        return (row, where) if row is not None and self._fits(row, child, axes) else (None, "")


def days_up_to_1_4_0(s: pd.DataFrame, tz: str) -> tuple:
    """(the day that 1.4.0 and earlier gave each series, whether it is an .lsm or was made of one): for these, the day of a time 5 hours later, taken as UTC."""
    own = {r.path: nm.local_date(nm.parse_utc(r.acquisition_date) + LSM_LATE, tz) for r in s.itertuples()
           if str(r.path).lower().endswith(".lsm") and not r.raw_parent and nm.parse_utc(r.acquisition_date)}
    made_of = dict(zip(s.path, s.raw_parent))
    days, lsm = [], []
    for r in s.itertuples():
        path = r.path
        while path and path not in own:                                          # a projection of a deconvolution of an .lsm
            path = made_of.get(path, "")
        days.append(own.get(path, r.acq_local_date))
        lsm.append(path in own)
    return days, lsm


def as_shared(path: str, tmp: str) -> None:
    """tmp gets the owner, the group and the rights of sessions.csv: what a group shares stays writable for all of them. Some network disks refuse to change them."""
    if os.path.exists(path):
        was = os.stat(path)
        for owner in (was.st_uid, -1) if hasattr(os, "chown") else ():
            with contextlib.suppress(OSError):
                os.chown(tmp, owner, was.st_gid)
                break
        with contextlib.suppress(OSError, AttributeError):       # the list that a new file gets from its folder (setfacl -d) can give the group less than the table does
            os.removexattr(tmp, "system.posix_acl_access")
        with contextlib.suppress(OSError):
            shutil.copymode(path, tmp)
        with contextlib.suppress(OSError, AttributeError):       # shared with setfacl (Linux): the same list, and in it the person whose file it was
            acl = os.getxattr(path, "system.posix_acl_access")
            entries = {(tag, who): rights for tag, rights, who in struct.iter_unpack("<HHI", acl[4:])}
            if os.stat(tmp).st_uid != was.st_uid:
                entries.setdefault((2, was.st_uid), entries[1, 0xFFFFFFFF])
            os.setxattr(tmp, "system.posix_acl_access", acl[:4] + b"".join(struct.pack("<HHI", tag, r, who) for (tag, who), r in sorted(entries.items())))


def refused(err: OSError) -> bool:
    """The folder takes or replaces no file: the rights, a disk that is only read, or a table that is a mount of its own (a container). Not a full disk."""
    return isinstance(err, PermissionError) or err.errno in (errno.EROFS, errno.EBUSY)


def look_whether_files_can_be_made(folder: str, why: str = "") -> None:
    """Before a run writes the list of the images or a copy of sessions.csv, which can only be made beside it: without them nothing else is written either."""
    trial = temporary_name(os.path.join(folder, IMAGES_FILE))
    try:
        with open(trial, "xb"):
            pass
    except OSError as err:
        if not refused(err):
            raise
        raise SessionsTableError(f"{why}{folder}: because of Zeiss .lsm images, this run has to write files beside sessions.csv ({IMAGES_FILE}, a copy of the table; UPGRADING.md, "
                                 f"entry 100), and you may make no file in that folder ({err.strerror}). sessions.csv and the catalogue are as before: let a person run catalog "
                                 "who may make files there") from err
    with contextlib.suppress(OSError):
        again(lambda: os.remove(trial))


def keep_a_copy(path: str) -> str:
    """Copies sessions.csv, as it is before names go to other rows, to a free name beside it, or finds the copy that is there. Returns the name."""
    stem, ext = os.path.splitext(path)
    for k in ("", *(f"_{n}" for n in range(2, 1000))):
        copy = f"{stem}_up_to_1.4.0{k}{ext}"
        if not os.path.exists(copy):
            try:
                with written_whole(copy) as tmp:
                    shutil.copyfile(path, tmp)
                    as_shared(path, tmp)
            except PermissionError:                   # a folder in which this user can make files, but rename none; one that is cut short is not taken for the copy
                shutil.copyfile(path, copy)
                as_shared(path, copy)
        if filecmp.cmp(path, copy, shallow=False):
            return os.path.basename(copy)
    raise OSError(f"{path}: no free name for a copy")


def keep_the_images(cfg: dict, log=print) -> None:
    """For a run that finds no image, because a disk is not connected for example: it replaces the catalogue of 1.4.0, the only record of which images stood in which
    row of sessions.csv. The list of them is written before (lmproc.lsm_names); sessions.csv stays as it is, and the next run compares."""
    sess_path, seen_path = (os.path.join(cfg["config_dir"], name) for name in ("sessions.csv", IMAGES_FILE))
    last = last_catalogue(os.path.join(cfg["work_dir"], "catalog_series.csv"))
    table = read_sessions(sess_path) if os.path.exists(sess_path) else pd.DataFrame()
    if last is None or not last.old or table.empty:
        return
    table, _, _ = with_folder_names(table, sess_path, {x.before for x in last.images})
    seen = carry_the_names(table, [], last, read_images(seen_path, log), []).seen
    if seen is not None:
        look_whether_files_can_be_made(cfg["config_dir"], "no image series was found in the sources, and the catalogue of the earlier version cannot be replaced yet. ")
        write_list(seen, seen_path, sess_path)


def write_sessions(table: pd.DataFrame, path: str) -> None:
    """sessions.csv holds what a person wrote: a full disk or a run that is stopped leaves the table of before, never a part of the new one. A link stays a link.
    Where this user can write the table but make or replace no file of its folder, it is written in its place, as up to 1.4.0."""
    path = os.path.realpath(path) if os.path.islink(path) else path
    try:
        with written_whole(path) as tmp:
            table.to_csv(tmp, index=False)
            as_shared(path, tmp)
    except OSError as err:
        if not refused(err):
            raise
        in_its_place(table, path)


def in_its_place(table: pd.DataFrame, path: str) -> None:
    """Writes into the file that is there. When that fails, on a full disk for example, it gets its content of before again. The first line is written last: a file that is
    cut all the same, because the run was killed at that moment, has no names of columns, and the next run says so."""
    head, line_end, rows = table.to_csv(index=False).encode("utf-8").partition(b"\n")
    before = b""
    if os.path.exists(path):
        with open(path, "rb") as fh:
            before = fh.read()
    try:
        with open(path, "wb") as fh:
            fh.write(b"#" * len(head) + line_end + rows)
            fh.flush()
            os.fsync(fh.fileno())                     # the rows are on the disk before the first line
            fh.seek(0)
            fh.write(head)
    except BaseException:
        with open(path, "wb") as fh:
            fh.write(before)
        raise


def write_list(seen: pd.DataFrame, path: str, sess_path: str, table: pd.DataFrame | None = None) -> None:
    """IMAGES_FILE, and with table sessions.csv too. The list is whole on the disk, then the table is written, then the list gets its name: from then on the images
    count as compared."""
    ready = False
    try:
        with written_whole(path) as tmp:
            seen.to_csv(tmp, index=False)
            as_shared(sess_path, tmp)
            if table is not None:
                write_sessions(table, sess_path)
            ready = True
    except OSError as err:
        if not ready or not refused(err):
            raise
        in_its_place(seen, path)                      # a folder in which this user can replace no file of another one


def some_rows(rows: dict, n: int = 10) -> str:
    """{(session, date): names of before} for a line of run.log."""
    return ("; ".join(f"{s} on {d} (before: {names})" for (s, d), names in list(rows.items())[:n])
            + (f"; and {len(rows) - n} more (all are in the table)" if len(rows) > n else ""))


ZONE = "timezone"                                 # column of catalog_series.csv


def other_zone(series: pd.DataFrame, cfg: dict) -> str:
    """The time zone by which this catalogue gave the images their day, when it is not that of the configuration; '' otherwise, and for a catalogue
    of a version before 1.5, which did not write it down."""
    found = [z for z in series[ZONE].dropna().astype(str).unique() if z] if ZONE in series else []
    return " and ".join(found) if found and found != [cfg.get("timezone")] else ""


def assign_dates_and_names(series: pd.DataFrame, cfg: dict, all_sessions=(), files: pd.DataFrame | None = None, log=print) -> pd.DataFrame:
    """Dates, output folders and names of the series. files: the table of all files, in which ParentImages finds the copies."""
    tz, sfx = cfg["timezone"], cfg["deconvolved_suffixes"]
    ucfg = cfg.get("undated") or {}
    if series.empty:
        keep_the_images(cfg, log)
        return series
    s = series.copy()
    for col, default in (("series_class", ""), ("derived_rule", ""), ("parent_acquisition", "")):
        if col not in s:
            s[col] = default
    s["series_class"] = [c or f for c, f in zip(s.series_class.fillna(""), s.file_class)]
    # config include_classes: file classes that are converted at all
    inc = cfg.get("include_classes")
    if inc:
        m = (s.action == "convert") & ~s.file_class.isin(inc)
        s.loc[m, "action"] = "skip:class-not-in-include_classes"
    # 1. acquisition timestamp (UTC) -> local date
    def acq(row):
        e = json.loads(row.enrich)
        return e.get("acquisition_utc") or row.acquisition_date
    s["acq_utc"] = s.apply(acq, axis=1)
    s["acq_local_date"] = s.acq_utc.map(lambda t: nm.local_date(nm.parse_utc(t), tz))
    s["acq_local_date"] = s["acq_local_date"].astype(object)
    s[ZONE] = tz                                  # the folder names rest on it; the setting can be changed later (known issue 667)
    # the tiles of a .lif tile scan stay together, also when it was recorded over midnight: each has its own time (known issue 566)
    if "lif_uuid" in s:
        for _, tiles in s[(s.path.astype(str).str.lower().str.endswith(".lif")) & s.lif_uuid.astype("string").str.len().gt(0)].groupby(["path", "lif_uuid", "name"]):
            if len(tiles) > 1:
                s.loc[tiles.index, "acq_local_date"] = tiles.acq_local_date.iloc[0]
    s["date_source"] = [("metadata" if d is not None else "") for d in s.acq_local_date]
    # 1a. vendor LOCAL timestamps (Olympus FluoView ImageCaputreDate, Zeiss
    #     .lsm Sample0Time): used as the local date directly, never shifted
    #     from UTC (module doc)
    for i, r in s.iterrows():
        e = json.loads(r.enrich) if isinstance(r.enrich, str) else {}
        has_ome = isinstance(r.acquisition_date, str) and r.acquisition_date.strip() not in ("", "None", "nan")
        if e.get("acquisition_local") and not e.get("acquisition_utc") and not has_ome:
            d = nm.parse_local_date(e["acquisition_local"])
            if d is not None:
                s.at[i, "acq_local_date"] = d
                s.at[i, "acq_utc"] = ""
                s.at[i, "date_source"] = (f"metadata(NIS-Elements text, local); {e['acquisition_check']}" if str(r.path).lower().endswith(".nd2")
                                          else "metadata(FluoView ImageCaputreDate, local)")
        elif has_ome and str(r.path).lower().endswith(".lsm"):
            d = nm.parse_local_date(r.acquisition_date.strip().rstrip("Z"))
            if d is not None:
                s.at[i, "acq_local_date"] = d
                s.at[i, "acq_utc"] = ""
                s.at[i, "date_source"] = "metadata(Zeiss Sample0Time, local)"
        elif e.get("acquisition_check") and not has_ome and r.acq_local_date is not None:           # a Nikon .nd2 (lmproc.nd2_facts)
            s.at[i, "date_source"] = "metadata(NIS-Elements, UTC)" + ("" if e["acquisition_check"] == AGREES else f"; {e['acquisition_check']}")
    # 1b. undated series: inherit only where defensible (module doc)
    for i in s.index[s.acq_local_date.isna()]:
        r = s.loc[i]
        same = s[(s.path == r.path) & s.acq_local_date.notna()]
        par = same[[bool(nm.images_named([r.parent_acquisition], n)) for n in same["name"]]] if r.parent_acquisition else same.iloc[0:0]
        if len(par) and par.acq_local_date.nunique() == 1:
            s.at[i, "acq_local_date"] = par.acq_local_date.iloc[0]
            s.at[i, "date_source"] = f"lif-parent-acquisition ({r.parent_acquisition})"
        elif ucfg.get("inherit_container_date", True) and len(same) and same.acq_local_date.nunique() == 1:
            s.at[i, "acq_local_date"] = same.acq_local_date.iloc[0]
            s.at[i, "date_source"] = "container-file-single-date"
        else:
            s.at[i, "date_source"] = NODATE + (" (container has several dates)" if len(same) else
                                                " (no dated series in container)")
    # 2. deconvolved -> raw parent's date (ParentImages says which image that is)
    usable = s.action.isin(["convert", "skip:class-not-in-include_classes"])
    raws = ParentImages(s[(s.file_class == "raw") & usable], files)
    s["raw_parent"] = ""
    s["parent_is_decon"] = False
    elsewhere, alone = [], {}                     # (path, path of its parent in another folder); {rel: files of the name of its parent, none of which was taken}
    for r in s[s.file_class == "deconvolved"].itertuples():
        pick, where = raws.find(r, raw_parent_stem(r.stem, sfx))
        if pick is not None:
            s.at[r.Index, "acq_local_date"] = pick.acq_local_date
            s.at[r.Index, "date_source"] = "raw-parent" + where
            s.at[r.Index, "raw_parent"] = pick.path
            elsewhere += [(r.path, pick.path)] * bool(where)
        elif r.acq_local_date is not None:
            s.at[r.Index, "date_source"] = "metadata(deconvolution-time;no-parent)"
            if r.action == "convert":
                alone[r.path] = raws.of_that_name(r, raw_parent_stem(r.stem, sfx))
    # 2b. cellSens projections -> the projected image's date (raw, or the
    #     deconvolution whose own date came from its raw parent in step 2)
    decs = ParentImages(s[(s.file_class == "deconvolved") & usable], files)
    day_of, instead = dict(zip(s.path, s.acq_local_date)), []     # instead: (path, raw image that gave its day, deconvolved files of its name with another day)
    for r in s[s.file_class == "cs_projection"].itertuples():
        target, is_dec = projection_rule(r.stem, cfg) or (r.stem, False)
        s.at[r.Index, "parent_is_decon"] = bool(is_dec)
        pick, where = (decs if is_dec else raws).find(r, target)
        if is_dec and (pick is None or not pick.raw_parent):           # deconvolution not catalogued, or its raw image was not found: that of the projection
            raw, there = raws.find(r, raw_parent_stem(target, sfx))
            others = [p for p in decs.of_that_name(r, target) if day_of.get(p) not in (None, raw.acq_local_date)] if pick is None and raw is not None else []
            if others and r.action == "convert":
                instead.append((r.path, raw.path, others))
            pick, where = (raw, there) if raw is not None else (pick, where)
        if pick is not None:
            s.at[r.Index, "acq_local_date"] = pick.acq_local_date
            s.at[r.Index, "date_source"] = "projected-image-parent" + ("(deconvolution)" if is_dec else "") + where
            s.at[r.Index, "raw_parent"] = pick.path
            elsewhere += [(r.path, pick.path)] * bool(where)
            if pick.file_class == "deconvolved" and not pick.raw_parent and r.action == "convert":       # the day of the deconvolution
                alone[r.path] = raws.of_that_name(r, raw_parent_stem(target, sfx))
        elif r.acq_local_date is not None:
            s.at[r.Index, "date_source"] = "metadata(projection-time;no-parent)"
            if r.action == "convert":
                alone[r.path] = (decs.of_that_name(r, target) if is_dec else []) or raws.of_that_name(r, raw_parent_stem(target, sfx) if is_dec else target)
    if elsewhere:
        elsewhere = list(dict.fromkeys(elsewhere))
        log(f"  WARNING: {len(elsewhere)} deconvolved or projected image(s) have no image of their name beside them. They got the date "
            "of the one of that name in another folder: look whether it is theirs (catalog_series.csv, column raw_parent): "
            + "; ".join(f"{a} of {b}" for a, b in elsewhere[:10]) + (f"; and {len(elsewhere) - 10} more" if len(elsewhere) > 10 else ""))
    if instead:
        log(f"  WARNING: {len(instead)} projection(s) of a deconvolved image got the date of the raw image of their name, because none of the deconvolved images of the name is "
            "certainly the one that they were made of, and one of these is of another day: look whether the date is theirs (catalog_series.csv, column raw_parent): "
            + "; ".join(f"{a} of {b} (there is {', '.join(o[:3])}{', ...' if len(o) > 3 else ''})" for a, b, o in instead[:10])
            + (f"; and {len(instead) - 10} more" if len(instead) > 10 else ""))
    alone = {p: there for p, there in alone.items() if there}
    if alone:
        log(f"  WARNING: {len(alone)} deconvolved or projected image(s) are filed under the day on which they were made themselves, and get the names of that day, because none of the images of "
            "their name is certainly the one that they were made of (another size, a later time, no date, not readable, several that fit, or in another session folder and of a name such as Image_01): "
            + "; ".join(f"{p} (there is {', '.join(there[:3])}{', ...' if len(there) > 3 else ''})" for p, there in list(alone.items())[:10])
            + (f"; and {len(alone) - 10} more" if len(alone) > 10 else ""))
    # 2c. still undated and would be converted -> hold (never invent a date)
    s["date_status"] = [("ok" if d is not None else NODATE) for d in s.acq_local_date]
    if ucfg.get("action", "hold") == "hold":
        m = (s.date_status == NODATE) & (s.action == "convert")
        s.loc[m, "action"] = "hold:" + NODATE
    s["date_key"] = s.acq_local_date.map(_date_key)
    # 3. name cross-check
    s["dates_in_name"] = s.rel.map(lambda t: ";".join(str(d) for d in nm.dates_in_text(t)))
    s["name_date_agrees"] = s.apply(
        lambda r: (str(r.acq_local_date) in r.dates_in_name.split(";"))
        if (r.dates_in_name and r.acq_local_date is not None) else None, axis=1)
    # 4. sessions: (session folder, date) -> organism, description
    sess_path = os.path.join(cfg["config_dir"], "sessions.csv")
    old = read_sessions(sess_path) if os.path.exists(sess_path) else pd.DataFrame()
    # Which session folder's words describe an image?
    #   a) its own folder, if that folder's name carries the acquisition date;
    #   b) if its own folder is dated but with a DIFFERENT date (misfiled or
    #      typo), the one session folder whose name carries the acquisition
    #      date (e.g. images of 2030-02-23 inside '2030_02_17_assay_a' are
    #      described by '2030_02_23_assay_b');
    #   c) undated folders (e.g. 'stained_maps', 'mp') describe their own images.
    sess_dates = {x: nm.dates_in_text(x) for x in set(all_sessions) | set(s.session)}
    def name_session(r, day):
        if not (isinstance(r.session, str) and r.session):    # directly in a source folder (module doc)
            return str(r.stem), "own-file (directly in the source folder; named after the file)"
        own = sess_dates.get(r.session, [])
        if not own or day is None or day in own:
            return r.session, "own-folder"
        hits = sorted({x for x, ds in sess_dates.items() if day in ds})
        if len(hits) == 1:
            return hits[0], f"folder-named-for-date (own folder '{r.session}' dated {';'.join(map(str, own))})"
        return r.session, f"own-folder (dated {';'.join(map(str, own))} != acquisition; {len(hits)} candidate folders)"
    named = s.action.isin(["convert", "hold:" + NODATE]).tolist()
    ns = [name_session(r, r.acq_local_date) if k else ("", "") for k, (_, r) in zip(named, s.iterrows())]
    s["name_session"], s["name_session_rule"] = [a for a, _ in ns], [b for _, b in ns]
    # Rule b) is right for images that lie in the wrong folder, and wrong for the later days of a time course, for work after midnight and for dates
    # with the month first: these images get the name of another experiment. The names do not tell the cases apart, so each one is named (known issue 473).
    elsewhere = s[s["name_session_rule"].str.startswith("folder-named-for-date")]
    for (own, other, day), g in elsewhere.groupby(["session", "name_session", elsewhere["acq_local_date"].astype(str)]):
        files = list(dict.fromkeys(g["rel"].astype(str)))
        log(f"WARNING: {len(g)} image(s) in the folder '{own}' were recorded on {day} and are filed under the name of another folder, '{other}', because it is the only one named for this day: "
            + ", ".join(files[:5]) + (f" and {len(files) - 5} more file(s)" if len(files) > 5 else "") + f". When they belong to '{own}' (a later day of a time course, work after "
            "midnight, a date with the month first), take the date out of the name of that folder and run all steps again. All of them have 'folder-named-for-date' in the column "
            "name_session_rule of catalog_series.csv")
    prop, carried = [], None
    cols = ["session", "date", "organism_proposed", "organism_evidence", "description_proposed", "n_series"]
    conf_cols = ["organism_confirmed", "description_confirmed"]
    seen_path = os.path.join(cfg["config_dir"], IMAGES_FILE)
    if old.empty and os.path.exists(seen_path):
        old = pd.DataFrame(columns=["session", "date"], dtype=str)
    if not old.empty or os.path.exists(seen_path):      # with_folder_names: a folder named as a date or a number, after a spreadsheet program saved the table
        last = last_catalogue(os.path.join(cfg["work_dir"], "catalog_series.csv"))
        images = [Image(str(r.rel), str(r.series), time, (r.name_session, r.date_key), (name_session(r, day)[0], _date_key(day)), lsm, r.file_class != "raw")
                  for (_, r), time, day, lsm in zip(s.iterrows(), true_times(s, late=False), *days_up_to_1_4_0(s, tz)) if r.action == "convert"]
        old, read_as, look = with_folder_names(old, sess_path, {row for i in images for row in (i.now, i.late)} | {x.before for x in (last.images if last else ())})
        if read_as:
            log("sessions.csv: folder names in another form were read and are written back: " + ", ".join(read_as[:10])
                + (f" and {len(read_as) - 10} more" if len(read_as) > 10 else ""))
        if look:
            log("WARNING: sessions.csv has confirmed rows that belong to no folder of the catalogue, perhaps because a spreadsheet program "
                "changed the name. If so, write the name of the folder there and run catalog again: " + ", ".join(look))
        carried = carry_the_names(old, images, last, read_images(seen_path, log), [*cols, "status", "in_current_catalogue"])
        old = carried.table
    # what an earlier catalogue proposed stays, so that an archive keeps its output folders (KNOWN_ISSUES 28)
    proposed_before = set() if old.empty or "description_proposed" not in old else {
        (r.session, r.date) for r in old.itertuples() if r.description_proposed == nm.NO_WORDS}
    conv = s[s.action == "convert"]
    vocab = nm.vocabulary(cfg)            # config section `naming` (lmproc.naming)
    for (sess, d), g in conv.groupby(["name_session", "date_key"]):
        org, ev = nm.propose_organism(" ".join(g.rel), vocab)
        desc = nm.propose_description(sess or "root", org, vocab)
        if len(desc) < 4:            # e.g. 'mp' -> add the shared words of the file names
            agree = g[g.name_date_agrees == True]           # noqa: E712
            use = agree if len(agree) else g
            stems = [nm.propose_description(x, org, vocab).split("_") for x in use.stem.unique()]
            common = []
            for toks in zip(*stems):
                if len(set(toks)) == 1:
                    common.append(toks[0])
                else:
                    break
            desc = "_".join([desc] + common) if common else desc
        if desc == nm.NO_WORDS and (sess, d) not in proposed_before:      # a folder named by a number only
            desc = nm.number_description(sess, dated=d != NODATE) or desc
        prop.append(dict(session=sess, date=d, organism_proposed=org, organism_evidence=ev,
                         description_proposed=desc, n_series=len(g)))
    prop = pd.DataFrame(prop, columns=cols)
    if not old.empty:
        extra = [c for c in old.columns if c not in cols + conf_cols + ["status", "in_current_catalogue", VERSION_COLUMN]]
        keep = old[["session", "date"] + [c for c in conf_cols if c in old] + extra]
        prop = prop.merge(keep, on=["session", "date"], how="left")
        # rows confirmed earlier but absent now (e.g. folder unreadable this
        # run) are KEPT, never dropped: confirmations survive re-runs
        gone = old.merge(prop[["session", "date"]], on=["session", "date"], how="left", indicator=True)
        gone = gone[gone._merge == "left_only"].drop(columns="_merge")
        prop["in_current_catalogue"] = True
        prop[VERSION_COLUMN] = ["" if row in carried.not_compared else __version__ for row in zip(prop.session, prop.date)]
        if len(gone):
            unused = gone[[any(str(r.get(c) or "").strip() for c in conf_cols) and bool(r["session"] or r["date"]) for r in gone.fillna("").to_dict("records")]]
            if len(unused):
                named = [f"{s} on {d}" for s, d in zip(unused.session, unused.date)]
                log(f"WARNING: {len(named)} confirmed row(s) of sessions.csv are not used, because no image of such a session and date "
                    "is converted (the folder was renamed or not read, its images are held, or the time zone or the table was changed): " + ", ".join(named[:10])
                    + (f" and {len(named) - 10} more" if len(named) > 10 else ""))
            mark = gone[VERSION_COLUMN] if VERSION_COLUMN in gone else [""] * len(gone)          # none: a row of 1.4.0, which waits for its images (lmproc.lsm_names)
            gone[VERSION_COLUMN] = [(v or __version__) if row in carried.ours else "" for row, v in zip(zip(gone.session, gone.date), mark)]
            prop = pd.concat([prop, gone.assign(in_current_catalogue=False, n_series=0)], ignore_index=True)
    else:
        prop["in_current_catalogue"], prop[VERSION_COLUMN] = True, __version__
    for c in conf_cols:
        if c not in prop:
            prop[c] = ""
    prop = prop.fillna("")
    # explicit status: anything not confirmed by a person is a TODO in every report
    prop["status"] = ["CONFIRMED" if str(o).strip() else "TODO: organism not confirmed by owner"
                      for o in prop.organism_confirmed]
    order = cols + conf_cols + ["status", "in_current_catalogue", VERSION_COLUMN]
    prop = prop[order + [c for c in prop.columns if c not in order]]
    new_list = carried is not None and carried.seen is not None
    for path in [sess_path] + [seen_path] * new_list:
        if os.path.exists(path):
            open(path, "rb+").close()             # open in another program, or read-only: the run stops before something is written
    if new_list or carried and carried.changed:
        look_whether_files_can_be_made(cfg["config_dir"])
    copy = keep_a_copy(sess_path) if carried and carried.changed else ""
    if new_list:
        write_list(carried.seen, seen_path, sess_path, prop)
    else:
        write_sessions(prop, sess_path)
    if carried and (copy or carried.moved):
        log("sessions.csv: up to 1.4.0 many Zeiss .lsm images stood under the day before or after (known issue 164; UPGRADING.md, entry 100). They stand under the day "
            "of the microscope's clock now, and what was confirmed goes with them where all images of a row had the same names"
            + (f". {copy} is the table as it was" if copy else "") + (f". {IMAGES_FILE} lists the images with their names of before" if carried.seen is not None else "")
            + (f". {len(carried.moved)} row(s) got their names from another day: " + some_rows(carried.moved) if carried.moved else ""))
    if carried and carried.open:
        log(f"WARNING: {len(carried.open)} row(s) of sessions.csv have no confirmed names now, because it is not certain that all images of the row had the same names "
            "up to 1.4.0: they had different names, or some had none, are new or come from another folder, or sessions.csv, "
            f"{IMAGES_FILE} or the catalogue of 1.4.0 was changed or is missing. Look at the images, write organism_confirmed and description_confirmed into these rows and "
            "run all steps again: " + some_rows(carried.open))
    lut = {(r.session, str(r.date)): r for r in prop.itertuples()}
    out_root = cfg["output_root"]

    def folder(r):
        if r.action != "convert":
            return "", ""
        p = lut.get((r.name_session, r.date_key))
        if p is None:                        # cannot happen for converted rows; never crash
            return nm.folder_name(r.acq_local_date, "Xx", nm.safe(r.name_session or "root")), \
                "TODO: no sessions.csv row"
        org = p.organism_confirmed or p.organism_proposed
        desc = p.description_confirmed or p.description_proposed
        return nm.folder_name(r.acq_local_date, org, desc), p.status
    fs = s.apply(folder, axis=1)
    s["out_folder"], s["naming_status"] = [a for a, _ in fs], [b for _, b in fs]
    # sample annotation (construct) from dated config windows; text only, pixels untouched
    ccfg = cfg.get("constructs") or {}
    # .lif: the series (image) name is the most specific level (one file = many samples)
    cl = [cons.construct_label(r.rel, r.acq_local_date, ccfg,
                               image_name=(name_in_the_file(r) if r.ext == ".lif" and isinstance(r.name, str) else None))
          if r.action == "convert" else
          dict(construct="", construct_source="", construct_window="", construct_fp_channel="")
          for r in s.itertuples()]
    # window `no_match_label` (catalog-level extension of lmproc.constructs):
    # a dated series inside a window whose rules match nothing gets that label
    # (e.g. images of a window that carry no construct token = stain-only)
    wl = {w.get("name", ""): w for w in (ccfg.get("windows") or [])}
    for x, r in zip(cl, s.itertuples()):
        w = wl.get(x.get("construct_window", ""))
        if r.action == "convert" and w and not x["construct"] and w.get("no_match_label"):
            x.update(construct=w["no_match_label"], construct_source="window-no-match",
                     construct_fp_channel=w.get("no_match_fp_channel", ""))
    for k_ in ("construct", "construct_source", "construct_window", "construct_fp_channel"):
        s[k_] = [x[k_] for x in cl]
    # 5. output base names, unique inside each output folder (case-insensitive; unique_out_bases)
    def base(r):
        b = nm.safe(r.stem, 100)
        if r.file_class == "deconvolved":
            b += "__DECON"
        if r.file_class == "cs_projection":
            # projection flag; a projection of a deconvolution also carries __DECON
            b += ("__DECON" if r.parent_is_decon else "") + "__CSMIP"
        nconv = ((s.path == r.path) & (s.action == "convert")).sum()
        if nconv > 1:
            b += f"__s{int(r.series):02d}_{nm.safe(name_in_the_file(r) or '', 40)}"
        return b
    s["out_base"] = s.apply(base, axis=1)
    dup = s[s.action == "convert"].groupby(["out_folder", "out_base"]).path.nunique()
    clash = set(dup[dup > 1].index)
    for i, r in s.iterrows():
        if (r.out_folder, r.out_base) in clash:
            parent = os.path.basename(os.path.dirname(r.rel))
            parent = re.sub(r"^Folder_?", "", parent)
            parent = re.sub(r"_?20\d{6}$", "", parent) or "dir"
            s.at[i, "out_base"] = nm.safe(parent, 40) + "__" + r.out_base
    dup = s[s.action == "convert"].groupby(["out_folder", "out_base"]).path.nunique()
    clash = set(dup[dup > 1].index)
    for i, r in s.iterrows():
        if (r.out_folder, r.out_base) in clash:      # same name, different content: copy tag
            tag = r.session_container if isinstance(r.get("session_container", ""), str) and \
                r.get("session_container", "") else os.path.basename(str(r.root))
            s.at[i, "out_base"] = r.out_base + "__" + nm.safe(tag, 30)
    for i in s.index[(s.action == "convert") & s.out_base.map(nm.no_name)]:
        s.at[i, "out_base"] = nm.stand_in(s.at[i, "stem"])
    s = unique_out_bases(s)
    s["out_tif"] = s.apply(lambda r: os.path.join(out_root, r.out_folder, "tif", r.out_base + ".ome.tif")
                           if r.action == "convert" else "", axis=1)
    s["out_png_dir"] = s.apply(lambda r: os.path.join(out_root, r.out_folder, "png")
                               if r.action == "convert" else "", axis=1)
    # Windows MAX_PATH guard (260): longest file this series will produce
    places = output_places(cfg)
    s["max_path_len"] = s.apply(lambda r: longest_output(r, **places) if r.action == "convert" else 0, axis=1)
    too_long = s.max_path_len > nm.MAX_OUTPUT_PATH
    if too_long.any() and too_long.sum() == (s.action == "convert").sum():
        raise nm.OutputPathTooLong(
            f"{int(too_long.sum())} series would write output paths longer than {nm.MAX_OUTPUT_PATH} characters "
            f"(Windows allows 260), which is every series to convert; {how_to_shorten(s[too_long], places)}. "
            "Output base names of these series:\n" + "\n".join(s.out_base[too_long]))
    s.loc[too_long, "action"] = PATH_TOO_LONG             # the names stay, for path_too_long.csv; no output path does
    s.loc[too_long, ["out_tif", "out_png_dir"]] = ""
    return s
