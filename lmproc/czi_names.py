"""Zeiss .czi files that Bio-Formats confuses because of their names.

Bio-Formats (8.0.0 to 9.0.0, ZeissCZIReader.initFile) goes by the names of the files in the folder and not by what they hold:
  "Exp (control).czi", "Exp (1).czi": when "Exp.czi" is in the same folder, that file is opened instead;
  "Exp.czi" is read as one image with every file whose name begins with "Exp (" or "Exp(" and whose last brackets hold a whole
  number: "Exp (1).czi", "Exp(2).czi", also "Exp (3) 63x.czi" and "Exp (1).czi.part".
The second rule is right for a recording that ZEN divided into several files. For different recordings the output holds the pixels
of another file, or of both, and every later check compares with this reading. So Source refuses such a file.

Of two files with one number, such as "Exp (1).czi" and "Exp(1).czi", Bio-Formats reads the one that the folder lists last.

A later file of a divided recording is opened alone when its name is not that of the first file with a number behind it: "Exp (1) 63x.czi", "Exp  (1).czi", or
"Exp (63x)(1).czi" beside "Exp (63x).czi". Its image lacks what the first file holds, so it is refused, too (since 1.4.1). The image of the first file lacks
"Exp  (1).czi" with two spaces, so it is refused as well (known issue 351).

Usage:   reason = other_recording(path, used)      used: the files that Bio-Formats read, Source.used_files()
Returns: "" when the image is that of `path`: it was read alone, or with all the parts of its own recording that are there, or with
         exact copies that do not change it; else what is wrong and what to do.

The files are taken as parts of one recording unless
  - their metadata state another time or another size of the image, or
  - two of them hold a tile of the same plane (Z, C, T, scene ...) with the same number, or at the same place. ZEN numbers the tiles of a
    plane through all the parts; the tiles of a mosaic overlap, but by much less than half. Or
  - one of them cannot be read here.
An exact copy adds nothing, but Bio-Formats decides by the number of blocks how the tiles belong together, and draws a tile over the earlier
ones. So a copy that it reads beside several parts is refused, and beside a single file in these cases, in some of which the image would
have been right:
  - a tile is stored in another size than it has (PALM), or
  - the file holds no smaller copies of its image (pyramid), and some scenes or planes have fewer tiles than others, or a block holds
    several planes, or the numbers of an axis have gaps or do not begin at 0.
A part whose number an exact copy has taken is found by its name in the folder, unless it cannot be read; then it alone is refused.
Not seen: two files that hold nothing but smaller copies are compared by time and size alone; and beside an exact copy the times of the
planes can change places when the blocks of a time series do not state them.

missing_parts(path) tells lmproc.complete whether files of a recording that ZEN divided are not there, and which others are (since 1.4.1).

Format: segments ZISRAWFILE, ZISRAWDIRECTORY and ZISRAWMETADATA as in lmproc/complete.py; an entry of the directory is 32 bytes and 20
bytes for each axis (name, start, size, a number, stored size). Only the heads are read, no pixels, except to find copies.
"""
from __future__ import annotations

import contextlib
import filecmp
import functools
import io
import itertools
import math
import os
import re
import struct
import time
import xml.etree.ElementTree as ET

TIMES = "AcquisitionDateAndTime", "CreationDate"     # what tells one recording from another, the better one first
PLACE = b"X", b"Y", b"M"                             # the axes that say where a tile is; M is its number
CHANNELS = "Metadata/Information/Image/Dimensions/Channels/Channel"
TRACKS = "Metadata/Experiment/ExperimentBlocks/AcquisitionBlock/MultiTrackSetup/TrackSetup"
JPEG_XR = 4                                          # how the pixels of a block are stored: its number in the list of the blocks
AXES = {b"B": "acquisition", b"V": "view", b"H": "phase", b"I": "illumination", b"R": "rotation"}
NUMBER = re.compile(r"\([+-]?\d+\)[^()]*$")             # the whole number in the last brackets of a name
WHAT_TO_DO = "Give the files names without brackets, or move each into a folder of its own"
ONE_COPY = "Take the exact copy out of the folder and leave the other names as they are"


def metadata_xml(f, at: int, size: int) -> str:
    """The XML in the segment ZISRAWMETADATA at byte `at` of an open file of `size` bytes, or ""."""
    if not 0 < at < size:
        return ""
    f.seek(at + 32)
    n = struct.unpack("<i", f.read(4))[0]
    f.seek(at + 32 + 256)
    return f.read(max(0, n)).decode("utf-8", "replace")


def metadata_root(path: str):
    """The metadata of a .czi. ValueError when the file is not whole or its metadata cannot be read."""
    with open(path, "rb") as f:
        head = f.read(112)
        if not head.startswith(b"ZISRAWFILE") or len(head) < 112:
            raise ValueError("not a whole .czi file")
        xml = metadata_xml(f, struct.unpack_from("<q", head, 92)[0], os.path.getsize(path))
    try:
        return ET.fromstring(xml.strip("\0 \r\n"))
    except ET.ParseError as e:
        raise ValueError(f"the metadata are no XML: {e}") from e


def channel_elements(path: str) -> list:
    """The elements <Channel> of the image in the metadata of a .czi, in the order of the channels. ValueError as metadata_root."""
    return metadata_root(path).findall(CHANNELS)


def light_of_channels(path: str) -> list:
    """For each channel of a .czi: ([wavelengths of the light in nm], where the file states them), or ([], ""). ZEN writes the best wavelength of the dye into
    ExcitationWavelength, which Bio-Formats passes on: 353 nm where a laser of 405 nm or a lamp of 385 nm was used (known issue 475). The light is in the settings of the light
    sources (lasers) and, for lamps with several colours, in IlluminationWavelength. Older versions of ZEN state the lasers only with the track, in the settings
    of the experiment (known issue 475). They are taken when one track names the channel and one of its lasers has the ExcitationWavelength of the channel."""
    def number(text):
        try:
            x = round(float(text), 2)                            # 488.00000000000006
        except (TypeError, ValueError):
            return None
        return x if 0 < x < 1e5 else None

    def metres(text):                                            # 5.1400000000000008e-007; also a share of the light, 0.04
        try:
            x = float(text)
        except (TypeError, ValueError):
            return None
        return x if 0 < x <= 1 else None
    out = []
    root = metadata_root(path)
    for c in root.findall(CHANNELS):
        lasers = sorted({x for e in c.iterfind("LightSourcesSettings/LightSourceSettings/Wavelength") if (x := number(e.text))})
        peak, ranges = number(c.findtext("IlluminationWavelength/SinglePeak")), (c.findtext("IlluminationWavelength/Ranges") or "").strip()
        out.append((lasers, "czi LightSourceSettings") if lasers else ([peak], "czi IlluminationWavelength" + (f" ({ranges} nm)" if ranges else "")) if peak else ([], ""))
        if not out[-1][0] and (given := number(c.findtext("ExcitationWavelength"))):
            tracks = [t for t in root.iterfind(TRACKS) if c.get("Name") and c.get("Name") in [d.findtext("ImageChannelName") for d in t.iterfind("Detectors/Detector")]]
            on = sorted({round(x * 1e9, 2) for a in tracks[0].iterfind("Attenuators/Attenuator") if metres(a.findtext("Transmission")) and (x := metres(a.findtext("Wavelength")))}) if len(tracks) == 1 else []
            if any(abs(x - given) < 1 for x in on):
                out[-1] = on, "czi TrackSetup"
    return out


def entries(f, directory: int):
    """(the first 32 bytes, {axis: (start, size)}, {axis: stored size}) of each block in the list at this byte of an open .czi."""
    f.seek(directory)
    if f.read(16).rstrip(b"\0") != b"ZISRAWDIRECTORY":      # zeros in place of the end of a file would look like a file without blocks
        raise ValueError("the list of its blocks is not where the file names it")
    f.seek(directory + 32)
    count = struct.unpack("<i", f.read(4))[0]
    f.seek(directory + 32 + 128)
    for _ in range(count):
        entry = f.read(32)
        if len(entry) < 32 or entry[:2] != b"DV":
            raise ValueError("the list of its blocks is not whole")
        axes, stored = {}, {}
        for _ in range(struct.unpack_from("<i", entry, 28)[0]):
            b = f.read(20)
            start, n, _, stored_size = struct.unpack("<iifi", b[4:])
            axes[b[:4].rstrip(b"\0")], stored[b[:4].rstrip(b"\0")] = (start, n), stored_size
        yield entry, axes, stored


def holds_jpeg_xr(path: str) -> bool:
    """Whether a .czi stores a block of its pixels as JPEG XR, by the whole list of its blocks (one file can hold several ways of storing them): a damaged block of this kind can end Java, and Python with it (known issue 257)."""
    if not is_czi(path):
        return False
    try:
        with open(path, "rb") as f:
            directory = struct.unpack_from("<q", f.read(112), 32 + 48 + 4)[0]
            return any(struct.unpack_from("<i", entry, 18)[0] == JPEG_XR for entry, *_ in entries(f, directory))
    except (OSError, ValueError, struct.error):
        return False


def read_heads(file, blocks=True) -> dict:
    """What a .czi (its path, or its bytes) says of itself: {"part": its number in a recording of several files, "recording": the identifier of that
    recording, "times", "sizes": from the metadata, "channels": how many its list of channels has, "tiles": {plane: [(x, y, width, height), ...]}
    and "numbers": {plane: {the number of
    each tile}} without smaller copies, "pyramid": whether there are smaller copies, "resampled": whether a tile is stored in another size than
    it has, "stored": {(width, height, stored width, stored height)} of all tiles, "blocks": the number of blocks in this
    file, with the smaller copies, "others": the numbers of the other parts in which it names blocks, "stacked": whether a block holds several
    planes}. blocks=False: without the list of the blocks, which can be long; this is enough for one_recording."""
    inside = isinstance(file, bytes)
    size = len(file) if inside else os.path.getsize(file)
    with io.BytesIO(file) if inside else open(file, "rb") as f:
        head = f.read(32 + 80)
        if not head.startswith(b"ZISRAWFILE") or len(head) < 112:
            raise ValueError("not a whole .czi file")
        part, directory, metadata = struct.unpack_from("<iqq", head, 32 + 48)
        out = {"part": part, "recording": head[32 + 16: 32 + 32], "times": {}, "sizes": {}, "tiles": {}, "numbers": {},
               "channels": 0, "pyramid": False, "resampled": False, "stored": set(), "blocks": 0, "others": set(), "stacked": False}
        xml = metadata_xml(f, metadata, size)
        if xml:
            image = re.search(r"<Information>.*?<Image>(.*?)</Image>", xml, re.DOTALL)      # another, empty <Image> can come before
            text = re.sub(r"<Dimensions>.*?</Dimensions>", "", image[1], flags=re.DOTALL) if image else ""
            out["sizes"] = dict(re.findall(r"<Size([A-Z])>(\d+)</Size", text))
            listed = re.search(r"<Dimensions>.*?<Channels>(.*?)</Channels>", image[1], re.DOTALL) if image else None
            out["channels"] = len(re.findall(r"<Channel\b", listed[1])) if listed else 0
            out["times"] = {k: v.strip() for k, v in reversed(re.findall(rf"<({'|'.join(TIMES)})>([^<]+)</", xml))}
        for entry, axes, stored in entries(f, directory) if blocks else ():
            its_part = struct.unpack_from("<i", entry, 14)[0]
            if its_part not in (0, part):                        # it is in another file of the recording, whose own list names it, too
                out["others"].add(its_part)
                continue
            out["blocks"] += 1
            out["pyramid"] |= entry[22] != 0
            if entry[22] == 0:                                   # not a smaller copy (pyramid)
                (x, w), (y, h) = axes.get(b"X", (0, 1)), axes.get(b"Y", (0, 1))
                out["resampled"] |= any(stored.get(a, 0) not in (0, n) for a, n in ((b"X", w), (b"Y", h)))
                out["stored"].add((w, h, stored.get(b"X", 0) or w, stored.get(b"Y", 0) or h))
                others = sorted((a, v) for a, v in axes.items() if a not in PLACE and v != (0, 1))
                planes = math.prod(max(1, n) for _, (_, n) in others)
                out["stacked"] |= planes > 1
                if planes > 10 ** 6:                                                             # each plane takes memory here
                    raise ValueError("a block states more planes than an image has")
                for at in itertools.product(*(range(start, start + max(1, n)) for _, (start, n) in others)):       # a block can hold several planes
                    plane = tuple((a, k) for (a, _), k in zip(others, at) if k)
                    out["tiles"].setdefault(plane, []).append((x, y, w, h))
                    out["numbers"].setdefault(plane, set()).add(axes.get(b"M", (0, 1))[0])
    return out


def phases(head: dict, points: int) -> int:
    """The number of phases (axis H, for example of structured illumination or an Airyscan) of a file, from read_heads. Bio-Formats counts them as time points,
    up to the largest H of all files of the recording. points: the number of time points in Bio-Formats. The other files are not read: the metadata of each
    state all phases. So can those of a calculated image, which has one: the stated number counts only when it makes that number of time points.
    Bio-Formats 8.0.0 counts from phase 0, 9.0.0 from the lowest phase that there is: a file with phase 2 alone has three phases, or one."""
    h, t = (int(head["sizes"].get(axis, 1)) for axis in "HT")
    of_blocks, in_time = ([dict(plane).get(axis, 0) for plane in head["tiles"]] or [0] for axis in (b"H", b"T"))
    from_0, from_lowest, times = 1 + max(of_blocks), 1 + max(of_blocks) - min(of_blocks), 1 + max(in_time) - min(in_time)
    if from_lowest * times == points != from_0 * times:
        return from_lowest
    return max(from_0, h if h * t == points else 1)


def phases_and_times(path: str, points: int) -> tuple:
    """(phases of the file, whether its blocks state time points too). The list of the blocks is read once for all images of a file."""
    st = os.stat(path)
    return _phases_and_times(path, st.st_size, st.st_mtime_ns, points)


@functools.lru_cache(maxsize=256)
def _phases_and_times(path: str, size: int, changed: int, points: int) -> tuple:
    head = read_heads(path)
    return phases(head, points), any(axis == b"T" for plane in head["tiles"] for axis, _ in plane)


def one_recording(a: dict, b: dict):
    """Whether two files are parts of one recording by their heads: True, False, or None when they do not say it."""
    if a["part"] != b["part"] and a["recording"] == b["recording"] and any(a["recording"]):
        return True
    one = next((a["times"][k] == b["times"][k] for k in TIMES if k in a["times"] and k in b["times"]), None)
    sizes = {k for k in a["sizes"].keys() & b["sizes"].keys() if not one or k in "XY"}      # with one time, each part may count its own tiles
    return False if any(a["sizes"][k] != b["sizes"][k] for k in sizes) else one


def same_tile(a: dict, b: dict) -> bool:
    """Whether a tile of one file and one of the other show the same plane and have one number, or have more than half of the smaller area
    in common."""
    import numpy as np
    for plane in a["tiles"].keys() & b["tiles"].keys():
        if a["numbers"][plane] & b["numbers"][plane]:
            return True
        p = np.array(a["tiles"][plane], np.int64)
        for x, y, w, h in b["tiles"][plane]:
            across = np.minimum(p[:, 0] + p[:, 2], x + w) - np.maximum(p[:, 0], x)
            down = np.minimum(p[:, 1] + p[:, 3], y + h) - np.maximum(p[:, 1], y)
            if (2 * across.clip(0) * down.clip(0) > np.minimum(p[:, 2] * p[:, 3], w * h)).any():
                return True
    return False


def changed_by_a_copy(h: dict) -> bool:
    """Whether Bio-Formats can put the tiles of a file together wrongly when it reads an exact copy with it (see the head of this module)."""
    if h["resampled"] or h["pyramid"]:
        return h["resampled"]
    planes = [dict(plane) for plane in h["numbers"]]
    axes = [{p.get(a, 0) for p in planes} for a in {a for p in planes for a in p}] + [set().union(*h["numbers"].values())]
    uneven = len(axes[-1]) > 1 and sum(map(len, h["tiles"].values())) != math.prod(map(len, axes))
    return h["stacked"] or uneven or any(v != set(range(len(v))) for v in axes)


def is_czi(path: str) -> bool:
    """By the name or by the first bytes: Bio-Formats reads "Exp (1).czi.part" with "Exp.czi" too."""
    if str(path).lower().endswith(".czi"):
        return True
    try:
        with open(path, "rb") as f:
            return f.read(10) == b"ZISRAWFILE"
    except OSError:
        return False


def _same_file(a: str, b: str) -> bool:
    if os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b)):
        return True
    try:
        return os.stat(a).st_ino != 0 and os.path.samefile(a, b)  # one file by two names (a link); some network drives number every file 0
    except OSError:
        return False


def _asked(files) -> tuple:
    """((path, size, time of the last change), ...), sorted: a run looks once at each group of files, not once for each file of it."""
    return tuple(sorted((p, at.st_size, at.st_mtime_ns) for p, at in ((p, os.stat(p)) for p in files)))


@functools.lru_cache(maxsize=8)
def _look(files: tuple) -> tuple:
    """files: see _asked. (how many there are without exact copies, whether these are different recordings, whether a copy among them can
    change the image). ValueError (not kept) names a file that cannot be read."""
    heads, alike = [], {}
    for p, size, _ in files:
        try:
            with open(p, "rb") as f:
                same = alike.setdefault((size, f.read(4096)), [])           # only these are compared as a whole
            if not any(_same_file(p, q) or filecmp.cmp(p, q, shallow=False) for q in same):
                same.append(p)
                heads.append(read_heads(p))
        except (OSError, ValueError, struct.error) as e:
            raise ValueError(f"{os.path.basename(p)}: {e}") from e
    different = any(one_recording(a, b) is False or same_tile(a, b) for k, b in enumerate(heads) for a in heads[:k])
    return len(heads), different, len(heads) < len(files) and (len(heads) > 1 or changed_by_a_copy(heads[0]))


def _another_part(path: str, files: tuple) -> bool:
    """Whether a file that Bio-Formats did not read is one more part of the recording of `files`."""
    try:
        parts, different, _ = _look(_asked([path, *(p for p, _, _ in files)]))
    except (OSError, ValueError):
        return False
    return parts > _look(files)[0] and not different


def _passed_over(used: list) -> list:
    """The .czi files in the folder that belong to the used ones by their names and were not read, because another one has their number, or because there is more
    than one space before it."""
    first = min(used, key=lambda p: len(os.path.basename(p)))
    folder, name = os.path.split(os.path.abspath(first))
    begin, read = os.path.splitext(name)[0], {os.path.normcase(os.path.basename(p)) for p in used}
    return [os.path.join(folder, n) for n in sorted(os.listdir(folder)) if NUMBER.search(n)
            and n[:n.rindex("(")].rstrip() == begin.rstrip() and os.path.normcase(n) not in read and is_czi(os.path.join(folder, n))]


def _named(folder: str, stem: str) -> str:
    """The path of the .czi with this name in the folder, or "". Its ending can be in capitals, which are other letters on Linux."""
    return next((p for p in (os.path.join(folder, stem + end) for end in (".czi", ".CZI", ".Czi")) if os.path.exists(p)), "")


def _names_with_later_files(folder: str) -> frozenset:
    """The names without the number of all files in the folder that end with a number in brackets: "Exp" for "Exp (3) 63x.czi". Known issue 295: up to 1.4.1
    only the numbers 1 and 2 were looked for."""
    changed = os.stat(folder).st_mtime
    # a folder with thousands of files is listed once, not once for each of them; one that changed in this moment can change again within the same tick of its clock
    return _later_files_in(folder, changed) if time.time() - changed > 5 else _later_files_in.__wrapped__(folder, changed)


@functools.lru_cache(maxsize=32)
def _later_files_in(folder: str, changed: float) -> frozenset:
    return frozenset(n[:n.rindex("(")].rstrip() for n in os.listdir(folder) if NUMBER.search(n))


def _first_file(path: str) -> str:
    """The path of the file beside "Exp (1).czi" that has the name without the number, "Exp.czi", or "" when there is none."""
    folder, name = os.path.split(os.path.abspath(path))
    stem = os.path.splitext(name)[0]
    return _named(folder, NUMBER.sub("", stem).rstrip()) if NUMBER.search(stem) else ""


def _read_without_the_first(path: str) -> str:
    """Why the image of a .czi that Bio-Formats read alone is only a part of its recording, or "": the first file is beside it, but the name of this one goes on after
    the number ("Exp (1) 63x.czi"), or has two spaces or other brackets before it ("Exp (63x)(1).czi")."""
    first, name = _first_file(path), os.path.basename(path)
    if not first or not _another_part(first, _asked([path])):
        return ""
    stem, ending = os.path.splitext(os.path.basename(first))
    first = stem + ending
    whole = f"The image of {first} holds this part, too. " if name.startswith((stem + "(", stem + " (")) else ""
    return (f"because of its name, Bio-Formats reads this file without {first}, the first file of the same recording. {whole}"
            "Give the files of the recording names such as Exp.czi and Exp (1).czi, without other brackets, with nothing after the number and with the ending in small letters")


def _read_without_a_later(used: list, files: tuple) -> str:
    """Why the image made of the used files lacks one more part of the recording that is beside them, or "". files: _asked(used)."""
    folder, first = os.path.split(os.path.abspath(min(used, key=lambda p: len(os.path.basename(p)))))
    stem = os.path.splitext(first)[0]
    if stem.rstrip() not in _names_with_later_files(folder):
        return ""
    for p in _passed_over(used):
        if _another_part(p, files):
            name = os.path.basename(p)
            if len(used) > 1 and name.startswith((stem + "(", stem + " (")):
                return f"without {name}, another part of it, because two files have one number in brackets. {ONE_COPY}"
            return (f"without {name}, another part of it, because of its name. Give the files of the recording names such as Exp.czi and Exp (1).czi, "
                    "with one space before the number and the ending in small letters")
    return ""


def parts_not_read(path: str, used: list):
    """The paths of the files beside a .czi that are one more part of its recording, by their names and by what they hold. used: the files of which an
    earlier image was made. Bio-Formats would read most of them with this file now: they were copied there since (known issues 162 and 240)."""
    used = [p for p in used if os.path.exists(p) and is_czi(p)]
    try:
        if used:
            files = _asked(used)
            yield from (p for p in filter(None, [_first_file(path), *_passed_over(used)]) if _another_part(p, files))
    except (OSError, ValueError):
        return                                                   # one of them cannot be read


def other_recording(path: str, used: list) -> str:
    """See the head of this module."""
    used = [p for p in used if is_czi(p)]
    name = os.path.normcase(os.path.abspath(path))
    itself = not used or any(os.path.normcase(os.path.abspath(p)) == name for p in used) or any(_same_file(path, p) for p in used)
    if itself and len(used) < 2:
        try:
            why = _read_without_the_first(path) or _read_without_a_later([path], _asked([path]))
        except (OSError, ValueError):
            return ""                                            # it cannot be read here: the opening and the later checks say so
        return why if not why.startswith("without ") else f"Bio-Formats reads this file {why}"
    names = [os.path.basename(p) for p in used if os.path.basename(p) != os.path.basename(path)]
    names = ", ".join(names[:4]) + (" ..." if len(names) > 4 else "")
    as_one = f"because of the names, Bio-Formats reads this file and {names} as one image"
    try:
        files = _asked(used)
        alike = [] if itself else [filecmp.cmp(path, p, shallow=False) for p in used]
        if not all(alike):
            part = NUMBER.search(os.path.basename(path)) and _another_part(path, files)
            return (f"because of its name, Bio-Formats reads {names} instead of this file. "
                    + (ONE_COPY if any(alike) else f"Two files have one number in brackets. {ONE_COPY}" if part else WHAT_TO_DO))
        if len(used) < 2:
            return ""                                                                            # an exact copy instead of this file
        _, different, changed = _look(files)
        if different:
            return (f"{as_one}, but they are different recordings, by their metadata or by the places and numbers of their tiles. "
                    f"{WHAT_TO_DO}")
        if changed:
            return f"{as_one}, but with an exact copy among them it can put the tiles together wrongly. {ONE_COPY}"
        if why := _read_without_a_later(used, files):
            return f"{as_one} {why}"
    except (OSError, ValueError) as e:
        return (f"{as_one}, and one of them is damaged or could not be read ({e}). Copy that file again. If they are different recordings: "
                f"{WHAT_TO_DO}")
    return ""


NEVER_RECORDED = "Bio-Formats gives black planes for the other"          # looked for by lmproc.verify.never_recorded
MOVED = "the tiles of a mosaic do not begin at the same place in all channels, Z positions and time points"       # looked for by lmproc.report


def moved_planes(heads: list) -> str:
    """Which planes of a mosaic lie some pixels beside the others in the image, or "". ZEN can record one channel with its tiles a few pixels further to the right
    or below (2 of 805 public files, 3 pixels). Bio-Formats draws each plane from its own first corner, so that the channels no longer fit on each other.
    (More than a tenth of a tile: lmproc.czi_planes refuses the file.) heads: of the files of one recording."""
    tiles, said = {}, []                                         # tiles: of each scene {(channel, Z, time point): its tiles}
    for h in heads:
        for plane, its in h["tiles"].items():
            at, scene = dict(plane), tuple(v for v in plane if v[0] not in (b"C", b"Z", b"T"))
            tiles.setdefault(scene, {}).setdefault(tuple(at.get(a, 0) for a in (b"C", b"Z", b"T")), []).extend(its)
    for planes in tiles.values():
        if max(map(len, planes.values())) < 2:                   # single pictures: each of them has the size of the image, and is drawn whole
            continue
        corners = {p: (min(t[0] for t in its), min(t[1] for t in its)) for p, its in planes.items()}
        left, top = (min(c[k] for c in corners.values()) for k in (0, 1))
        for k, what in enumerate(("channel", "Z position", "time point")):
            by = {}
            for p, (x, y) in corners.items():
                by.setdefault(p[k], set()).add((x - left, y - top))
            if all(len(v) == 1 for v in by.values()):            # the place depends on this axis alone
                said += [f"{what} {n + 1} lies " + " and ".join(f"{d} pixel{'s' * (d > 1)} too {where}" for d, where in zip(*v, ("far to the left", "high")) if d)
                         for n, v in sorted(by.items()) if v != {(0, 0)}]
                break
        else:
            said.append(f"{sum(c != (left, top) for c in corners.values()):,} of {len(corners):,} planes lie up to "
                        f"{max(max(x - left, y - top) for x, y in corners.values())} pixels too far to the left or too high")
    said = list(dict.fromkeys(said))
    return said and (f"{MOVED}, and Bio-Formats draws all from one corner: "
                     f"in the images, against the others, {', '.join(said[:8])}{', ...' if len(said) > 8 else ''} (counted from 1). Move them back before channels are "
                     "compared pixel by pixel, or export the images from ZEN") or ""


def stated_number(heads: list, axis: str, held: int) -> int:
    """How many channels ("C"), Z positions ("Z") and so on the metadata of these files state; 0: nothing. held: how many the files hold. A processing such as Airyscan
    leaves channels out: SizeC can still count them, but the list of the channels has only those that are left (Zenodo 15490555)."""
    return held if axis == "C" and held == max(h["channels"] for h in heads) else max(int(h["sizes"].get(axis, 0)) for h in heads)


def _what_is_missing(heads: list, first: str, later: str, names=()) -> tuple:
    """missing_parts for the heads of the files of one recording; first: the name of the file that holds its part 0, later: how those of the others begin,
    names: of the files that are there."""
    def called(k):                                               # a file can have another number in its name than in its head
        name = f"{later}{k}).czi"
        return f"part {k}" if name in names else name

    there = {h["part"] for h in heads}
    if 0 not in there:
        return f"it is part {heads[0]['part']} of a recording that was divided into several files, and the first of them, {'part 0' if first in names else first}, is not beside it", ""
    gone = set(itertools.islice((k for k in range(max(there)) if k not in there), 9))              # the first ones: a damaged head can name any number
    gone = sorted(gone.union(*(h["others"] for h in heads)) - there)
    if gone:
        return (f"the recording was divided into several files, and {'more than 8' if gone[8:] else len(gone)} of them {'are' if gone[1:] else 'is'} not there: "
                f"{', '.join(map(called, gone[:8]))}{', ...' if gone[8:] else ''}"), ""
    short = []
    for axis, what in ("C", "channels"), ("Z", "Z positions"), ("T", "time points"), ("S", "scenes"):
        held = {dict(plane).get(axis.encode(), 0) for h in heads for plane in h["tiles"]}
        said = stated_number(heads, axis, len(held))
        if 0 < len(held) < said:
            short.append(f"{len(held)} of the {said} {what}")
    numbers = {}                    # of each scene, acquisition, view, phase ... {plane: the numbers of its tiles}; ZEN counts them from 0 in the scene
    for h in heads:
        for plane, its in h["numbers"].items():
            numbers.setdefault(tuple(v for v in plane if v[0] not in (b"C", b"Z", b"T")), {}).setdefault(plane, set()).update(its)
    tiles = set().union(*(its for planes in numbers.values() for its in planes.values()))
    stated = max(int(h["sizes"].get("M", 0)) for h in heads)     # of the scene that has the most
    scenes = {s: set().union(*planes.values()) for s, planes in sorted(numbers.items())}
    gaps = [(s, max(its) + 1, min(set(range(len(its))) - its) + 1) for s, its in scenes.items() if len(its) <= max(its) and len(its) < stated]
    # no gap when the tiles are numbered on from scene to scene, or from one acquisition, view ... to the next. When each phase or view of a scene has the numbers of
    # the scene once more, it stays one: a file that held a whole phase could be missing, and nothing would show it
    numbered_on = gaps and 0 in next(iter(scenes.values())) and [m for its in sorted(scenes.values(), key=min) for m in sorted(its)] == list(range(len(tiles)))
    gaps = [] if numbered_on else gaps
    gap = gaps and "scene {}{} holds tile {}, but not tile {} (counted from 1)".format(
        dict(gaps[0][0]).get(b"S", 0) + 1, "".join(f", {AXES.get(a, a.decode())} {k + 1}" for a, k in gaps[0][0] if a != b"S"), *gaps[0][1:])
    if gaps and len(heads) > 1:                                  # one file alone can be a tile that was exported by itself
        return ("the recording was divided into several files, and one is not there: " + (gap if len(scenes) > 1 else
                f"the {len(heads)} that are there hold {len(tiles)} of the {stated} tiles that their metadata state, and tile {gaps[0][2]} (counted from 1) "
                "is in none of them") + f". If these are tiles that were exported one by one: {WHAT_TO_DO}"), ""
    if 0 < len(tiles) < stated:
        short.append(f"{len(tiles)} of the {stated} tiles")
    look = [f"the file holds {', '.join(short)} that its metadata state. The others can be in another file of the same recording "
            f"({next(n for n in map(called, itertools.count(1)) if n.endswith('.czi'))}, ...), or the recording was stopped, or only a part of it was exported"] if short else []
    if numbered_on and len(heads) > 1 and there == {0}:          # files that do not state their numbers: what is left can look so when one is missing
        look.append("the tiles are numbered on from scene to scene, or the first tiles of a scene are missing: see that all files of the recording are there")
    if gaps and len(tiles) >= stated:                            # tiles that another scene has
        look.append(f"the numbers of its tiles have a gap: {gap}. The image can be black or cut off there. A file of the recording is missing, or only a part of it was "
                    "exported, or the file was merged from others")
    # single pictures beside a mosaic are not counted
    fewer = [len(its) < len(scenes[s]) for s, planes in numbers.items() if len(scenes[s]) > 1 for its in planes.values()]
    if any(fewer):
        look.append(f"in {sum(fewer):,} of the {len(fewer):,} planes of its mosaics tiles are missing that other planes of the scene have: they are black "
                    "there (white in a colour picture). The recording was stopped, or a file of it is missing")
    planes = {}                                                  # of each scene: its planes, as (channel, Z, time point)
    for plane in {plane for h in heads for plane in h["tiles"]}:
        at = dict(plane)
        planes.setdefault(tuple(v for v in plane if v[0] not in (b"C", b"Z", b"T")), set()).add(tuple(at.get(a, 0) for a in (b"C", b"Z", b"T")))
    held, all_of_them = sum(map(len, planes.values())), sum(math.prod(len({at[k] for at in v}) for k in range(3)) for v in planes.values())
    if held < all_of_them:
        look.append(f"the file holds {held:,} of the {all_of_them:,} planes that its channels, Z positions and time points make: {NEVER_RECORDED} "
                    f"{all_of_them - held:,}. The recording was stopped, or a channel was recorded less often than another")
    look.append(moved_planes(heads))
    return "", ". ".join(filter(None, look))


@functools.lru_cache(maxsize=4096)
def _head(path: str, size: int, changed: int) -> dict:
    """read_heads without the list of the blocks. Kept, because each file of a folder looks at all the others (size, changed: see _asked)."""
    return read_heads(path, blocks=False)


def _read_with(head: dict, files: list) -> list:
    """Those of `files`, which belong to a .czi with this head by their names, that Bio-Formats fills one image from, because their heads do not say that they are
    another recording. One that cannot be read is left out: other_recording names it."""
    found = []
    for p in files:
        with contextlib.suppress(OSError, ValueError, struct.error):
            if one_recording(head, _head(*_asked([p])[0])) is not False:
                found.append(p)
    return found


def missing_parts(path: str, others: list | None = None) -> tuple:
    """(why the file is incomplete, what to look at) of a .czi, each "" when there is nothing to say (for lmproc.complete.check). others: a list that gets the
    paths of the other files from which Bio-Formats fills the image of this one. What such a file lacks is black in it, without an error.

    ZEN can divide a recording into several files, "Exp.czi" (part 0), "Exp (1).czi" (part 1) ... Bio-Formats reads the parts that it finds
    by their names. It does not say that others are missing: their planes are left out, or black. A part names itself so in its head.
    The first file alone looks like a recording that was stopped, so its channels, Z positions and time points give only something to look
    at; and so do its scenes and tiles, and planes that the file does not have, as of a recording that was stopped within a stack (known issue
    162). When files of the recording lie beside each other, one is missing if a part number below the highest one is not there, or if a tile of a
    scene is in none of them and a later one is (known issue 240). ZEN counts the tiles of each scene from 0. A scene with as many tiles as the metadata state
    is whole, whatever their numbers are (a merged file, Zenodo 10724935). Tiles that are numbered on from scene to scene have no gap; none of 805 public files is so.
    Not found: files that held only tiles at the end of a scene, when another scene has all of them: the metadata state only the highest number of
    tiles, and scenes can have fewer. The lists of blocks of the files beside it are read only when the file does not hold everything itself."""
    folder, name = os.path.split(os.path.abspath(path))
    stem = os.path.splitext(name)[0]
    first = stem[:stem.rindex("(")].rstrip() if NUMBER.search(stem) else stem
    try:
        heads, beside = [read_heads(path)], []
        sizes = [int(n) for axis, n in heads[0]["sizes"].items() if axis not in "XY"]
        short = sum(map(len, heads[0]["numbers"].values())) < math.prod(sizes) or any(_what_is_missing(heads, first, first))
        # Bio-Formats reads the files whose names begin like this one, or like the first one when that is there: the name up to the last " (", or up to the last "(" in a name
        # without " (", when the name ends with ")" ("Exp (1) 63x.czi" is read alone)
        end = stem.rfind(" (") if " (" in stem else stem.rfind("(")
        begin = stem[:end] if stem.endswith(")") and end > 0 and os.path.exists(os.path.join(folder, stem[:end] + ".czi")) else stem
        if short or begin != stem or begin in _names_with_later_files(folder):
            beside = [n for n in sorted(os.listdir(folder)) if n != name and (os.path.splitext(n)[0] == first and n.lower().endswith(".czi") or NUMBER.search(n) and (
                      n.startswith((first + "(", first + " (")) or n[:n.rindex("(")].rstrip() == first) and is_czi(os.path.join(folder, n)))]
            if others is not None:
                others += _read_with(heads[0], [os.path.join(folder, n) for n in beside if os.path.splitext(n)[0] == begin or n.startswith((begin + "(", begin + " ("))])
        if short or beside:
            parts = {n: _head(*_asked([os.path.join(folder, n)])[0]) for n in beside}
            ours = [n for n, h in parts.items() if one_recording(heads[0], h)]
            if not short and not any(h["part"] and h["recording"] == heads[0]["recording"] and any(h["recording"]) for h in parts.values()):
                ours = []                                        # it holds all that it states, and no file beside it says that it is a later part of it
            # an exact copy is no part of the recording
            heads += [h for h in (read_heads(os.path.join(folder, n)) for n in ours) if h != heads[0]]
            if heads[0]["part"] == 0 and any(n.startswith((stem + "(", stem + " (")) for n in ours):
                first = stem                                     # the first file can have a number itself: "Exp (1).czi", "Exp (1) (1).czi", "Exp (1) (2).czi"
        later = first + ("(" if any(n.startswith(first + "(") for n in (name, *beside)) else " (")
        return _what_is_missing(heads, first + ".czi", later, (name, *beside))
    except (OSError, ValueError, struct.error):
        return "", ""                                            # a damaged file beside it is named by other_recording
