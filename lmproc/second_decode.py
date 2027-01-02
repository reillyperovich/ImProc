# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""Second decode of Zeiss .czi and .lsm and of Olympus .oib, .oif, .oir and .vsi (added after 1.4.2).

PURPOSE
    `lmproc.convert` decodes every plane of a source with Bio-Formats and compares what it wrote with that reading. A
    plane that Bio-Formats itself reads wrongly passes that comparison. For Leica .lif, Nikon .nd2 and Imaris .ims a
    second reader decodes the source again (lmproc/verify.py); this module does it for the formats of Zeiss and Olympus:
        .czi   czifile        .lsm   tifffile        .oib, .oif   oiffile        .oir   read here
        .vsi   read here, the tiles decoded by imagecodecs
    Each plane must give the SHA-256 that Bio-Formats gave. A difference fails the conversion. What cannot be compared is
    "not compared", with the reason, and is never counted as passed.

FUNCTIONS (inputs, outputs)
    second_decode(path, ext, info, zct, bf_hashes, max_listed=20, **pairing) -> record
        One series. info: the series description of lmproc.bf.Source.series_info; zct: (z, c, t) of each plane, in the
        order of Bio-Formats; bf_hashes: SHA-256 (hex) of each plane, C order, native byte order, RGB samples
        interleaved. The record is described at the function. Called by lmproc.verify.second_decoder_check.
    how_to_install(library) -> str
        The command for a package that is missing or too old, "" when it can be used (for the end of `convert`).
    source_facts(src, ext) -> dict
        What the pairing needs beside that from the open source (.oir, .czi, .vsi), as keywords for second_decode.
    SecondReader and its subclasses OirReader, OifReader, LsmReader, CziReader, VsiReader; READERS: extension -> class; TiffReader: a TIFF file named .nd2
        One series as the second reader gives it: which place of the file belongs to each plane, its pixels in bands of
        rows (bounded memory), what the file does not hold, and what is known of the cause of a difference.
    Reads the source file only; writes nothing. Needs NumPy, and the reader of the format when it is installed.

HOW THE PLANES ARE PAIRED
    By their place in the file, never by their content: a comparison that looks for a plane with the same digest would
    not see planes in the wrong order. The place follows from what the file states (names of the blocks of an .oir,
    file names and settings in an .oib, order of the directories of an .lsm, coordinates of the blocks of a .czi and of the tiles of an .ets). When
    that does not give exactly the sizes of Bio-Formats, the series is "not compared".
    The planes are put together here from the blocks that the library decodes, not by its own function for a whole image:
    those fill what is missing with zeros without a word, or paint overlapping tiles in another order.

READERS (what they share with Bio-Formats and with each other; checked 2026-12-25 with Bio-Formats 8.0.0 and 9.0.0, Linux
x86-64; Windows and macOS: TODO)
    czifile 2026.12.12, oiffile 2026.10.15 and tifffile 2026.12.12: Python, Christoph Gohlke, BSD-3-Clause. No code of
        Bio-Formats (Java, GPL-2.0-or-later). The three share an author and helpers, and decode with imagecodecs 2026.11.11
        (same author, C).
    .oir   The pixels are not compressed. The blocks are found, named and read by the code below, which has nothing in common
           with Bio-Formats. There is no public description of the format: Bio-Formats and this code rest on files that were
           examined, so a misreading that both make is not found. Which block belongs to which channel is taken from the
           identifiers in the original metadata of Bio-Formats: a wrong identifier there is not found either. The planes were
           compared with those of oirfile 2026.12.16 (Christoph Gohlke, BSD-3-Clause) too; it is not needed to run this.
    .oib   TIFF files in a compound file (OLE 2), .oif: the same TIFF files in a folder. Bio-Formats: Apache POI (as
           ome-poi) and its own TIFF and LZW code in Java. Here: the compound file reader of oiffile, tifffile, and the
           LZW decoder of imagecodecs in C. Nothing is shared.
    .lsm   A TIFF file. Bio-Formats: its own TIFF code; here: tifffile. Nothing is shared with Bio-Formats, but tifffile
           also writes the OME-TIFF and reads it back; a fault in its reading of TIFF directories could touch both checks,
           and the read-back with Bio-Formats covers the output without it. All public .lsm files seen are uncompressed.
    .vsi   The table of the tiles in the .ets file and the names of the axes in the .vsi are read by the code below and by lmproc/vsi_pixel_size.py, which
           have nothing in common with Bio-Formats. There is no public description: what is said of .oir holds here too. Which .ets file belongs to which series
           is taken from the order in which Bio-Formats lists its files. Not compressed: no codec. JPEG: as for a .czi. JPEG 2000: JJ2000 in Java, OpenJPEG in C;
           with loss the two differ by one grey value here and there, and the image is "not compared" with this reason, and fails when they differ by more than 3 (8 bits) or 8 (16 bits).
           PNG and lossless JPEG: Java, C. Pictures inside the .vsi: its TIFF pages, read by tifffile, paired by their size.
    .czi   Not compressed, LZW, Zstandard: no shared code (Zstandard: aircompressor in Java, zstd in C).
           JPEG: imagecodecs uses libjpeg-turbo, Bio-Formats the library of the Java that runs it. The Java of conda-forge
           is linked to libjpeg-turbo, so in the environment of this repository BOTH use it.
           JPEG XR: BOTH use jxrlib of Microsoft.
           For these two an error of the library is not found; what is compared is the reading of the file and the place of
           every tile. The record says so ("codec_shared_with_bioformats").

WHAT IS NOT FOUND
    Changed pixels in a file without checksums (none of these formats has one for its pixels): both readers give the
    changed values. Wrong metadata (pixel size, names of channels, times). Smaller copies of an image (pyramid levels),
    labels and overview pictures are not compared. Where a file contradicts itself, or states more than it holds, the record
    has a warning.

Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import contextlib
import copy
import filecmp
import functools
import hashlib
import importlib
import itertools
import logging
import os
import re
import struct
import time
import warnings as _warnings

import numpy as np

from .complete import oir_parts
from .czi_planes import FEW

BF_NUMPY_DTYPES = {"uint8": "uint8", "int8": "int8", "uint16": "uint16", "int16": "int16", "uint32": "uint32",
                   "int32": "int32", "float": "float32", "double": "float64"}
LISTED = 6                             # a warning names this many planes, then "and N more"
MESSAGES = 5                           # log messages of a library that a record keeps
EXPLAINED = 5                          # the cause is looked for in the first planes that differ
TEXT = 300                             # characters of the text of an exception that a record keeps
NOT_THE_FILE = (MemoryError, ImportError, OSError)       # while a block is decoded: these do not say that its data are damaged


class NotCompared(Exception):
    """The planes of this series, or one of them, cannot be compared; the text is the reason that the record gives. warnings:
    what the user should look at, because the output can be wrong. wrong: {SHA-256 of a plane: cause}, what Bio-Formats is known
    to give in such a case and what is not the recorded plane; with one of these digests the plane has failed."""

    def __init__(self, reason: str, warnings=(), wrong=None):
        super().__init__(reason)
        self.warnings, self.wrong = list(warnings), dict(wrong or {})


class Disagrees(Exception):
    """Bio-Formats gives another image than the file states; the text says how. The series fails."""


class Unreadable(Exception):
    """A plane that is in the file and that the second reader cannot decode, because its data are damaged; the text says
    where. The other planes are compared, and the series is "not compared" when they are equal."""


def _said(err: BaseException) -> str:
    return f"{type(err).__name__}: {err}"[:TEXT]


def _some(texts, n: int | None = None) -> str:
    """The first LISTED of a list of texts, then "and N more"."""
    texts = list(texts)
    more = (len(texts) if n is None else n) - LISTED
    return ", ".join(texts[:LISTED]) + (f" and {more:,} more" if more > 0 else "")


def _ranges(numbers) -> str:
    """"0 to 4, 7" for 0, 1, 2, 3, 4, 7."""
    runs = []
    for k in sorted(set(numbers)):
        if runs and runs[-1][1] == k - 1:
            runs[-1][1] = k
        else:
            runs.append([k, k])
    return _some(str(a) if a == b else f"{a} to {b}" for a, b in runs)


def _name(zct) -> str:
    """"Z 0 C 1 T 2", counted from 0 as in the records."""
    return "Z {} C {} T {}".format(*(int(v) for v in zct))


# ---------------------------------------------------------------------------------------------------------------
# The comparison, the same for every format
# ---------------------------------------------------------------------------------------------------------------
class SecondReader:
    """One series of a source file, as a reader that is not Bio-Formats gives it. open() opens the file, reads its settings and
    pairs the planes of Bio-Formats (`zct`) with what the file holds (ImportError: the library is not installed; NotCompared:
    the two readers do not cut the file into the same planes). A subclass per format."""
    library = ""                       # the Python package that decodes, which is also the name of its logger
    loggers = ()                       # further packages whose messages the record keeps
    needs = ""                         # how to install it, for the reason when it is missing
    must_have = "__name__"             # what the package has when it is not too old
    dtype = None                       # data type of the planes, native byte order
    fill_byte = 0                      # what Bio-Formats gives where the file holds nothing
    fill_pixel = None                  # the same as the bytes of one pixel, when it is not one value for all bytes
    elsewhere = ""                     # the file holds the image, but not the pixels of this series: in words, how

    def __init__(self, path: str, info: dict, zct: list):
        self.path, self.info = path, info
        self.zct = [tuple(int(v) for v in p) for p in zct]
        self.empty = ""                # what stands where the file holds nothing, in words, when it is not zeros or white
        self.facts = {}                # what the record says beside the result (sizes, compression)
        self.warnings = []             # what the file lacks and what to look at, in words

    def open(self, **pairing):
        """pairing: what source_facts() gives for this format."""
        raise NotImplementedError

    def order(self):
        """The indices of the planes in the order in which they are read: that of the file, where another one costs time."""
        return range(len(self.zct))

    def rows(self, i: int):
        """The pixels of plane i as arrays of whole rows from the first to the last, C order, RGB samples interleaved;
        None when the file holds nothing of this plane. Unreadable: its data are damaged. NotCompared: this plane cannot be
        compared, the others can."""
        raise NotImplementedError

    def gap(self, i: int) -> str:
        """The part of plane i that the file does not hold, in words ("" when it holds the whole plane)."""
        return ""

    def left_out(self) -> tuple:
        """([names of whole planes of this series that the file holds and that Bio-Formats does not give], [the same for
        planes that the file holds only in part])."""
        return [], []

    def explain(self, i: int, bf_sha256: str) -> str:
        """What is known of the cause when plane i differs, or when Bio-Formats gives pixels for a plane that the file does not
        hold ("" when nothing is). NotCompared: the difference does not say that Bio-Formats is wrong."""
        return ""

    def displaced(self, i: int, bf_sha256: str) -> str:
        """When plane i has the pixels that Bio-Formats gives, and only its place beside the other planes is another one, by a few pixels:
        by how many, in words; "" for every other difference."""
        return ""

    def rounded(self, i: int) -> str:
        """When plane i can differ only because two decoders round the numbers of a compression with loss differently, and does so: that, in words, and the
        plane is "not compared"; "" for every other difference."""
        return ""

    def close(self):
        pass


class _Messages(logging.Handler):
    """The messages of a library's logger from WARNING on, each text once."""

    def __init__(self):
        super().__init__(logging.WARNING)
        self.texts = []

    def emit(self, record):
        try:
            text = record.getMessage()[:TEXT]
        except Exception:
            return
        if text not in self.texts:
            self.texts.append(text)


@contextlib.contextmanager
def _messages_of(*libraries: str):
    """Keeps what libraries log or warn of (that a block is missing or cannot be read, for example)."""
    logs, got = [logging.getLogger(k) for k in libraries], _Messages()
    for log in logs:
        log.addHandler(got)
    try:
        with _warnings.catch_warnings(record=True) as w:
            _warnings.simplefilter("always")
            yield got
    finally:
        for log in logs:
            log.removeHandler(got)
        for x in w:
            if set(libraries) & set(str(x.filename).replace("\\", "/").split("/")) and str(x.message)[:TEXT] not in got.texts:
                got.texts.append(str(x.message)[:TEXT])


@functools.lru_cache(maxsize=8)
def _plane_sha256(n: int, value: int | bytes = 0) -> str:
    """SHA-256 of n bytes of one value, or of one pixel again and again: of an empty plane."""
    pixel = value if isinstance(value, bytes) else bytes([value])
    many = pixel * (2 ** 20 // len(pixel))
    h = hashlib.sha256()
    for k in range(0, n, len(many)):
        h.update(many[: min(len(many), n - k)])
    return h.hexdigest()


def second_decode(path: str, ext: str, info: dict, zct: list, bf_hashes: list, max_listed: int = 20, kind=None, **pairing) -> dict:
    """Decode the planes of one series again with the reader of READERS[ext] (or `kind`, a SecondReader) and compare their SHA-256 with `bf_hashes`
    (the digests of the same planes as Bio-Formats decodes them, C order, RGB samples interleaved; zct: the (z, c, t) of
    each). `pairing`: what a reader needs beside that to pair the planes (source_facts, for .oir and .czi).

    Returns {"decoder", "status", "passed", "reason", "match", "planes", "n_mismatched", "mismatched_planes", "seconds"}
    and, where they apply, "warning", "planes_not_recorded", "planes_incomplete", "planes_displaced", "planes_unreadable",
    "planes_left_out_by_bioformats", "library_messages", "exception" and the facts of the reader ("compression",
    "codec_shared_with_bioformats" and others):
      status "identical", passed True: every plane that the file holds gives the same digest, with the same data type;
      status "MISMATCH", passed False: a plane differs (each listed with its index, Z, C, T and both digests, at most
          `max_listed`), Bio-Formats gives pixels for a plane that the file does not hold, it leaves out a whole plane that
          the file holds, or the image is not the one that the file states (its size, its place, its scene);
      status "not compared", passed None, with the reason: the library is not installed or cannot open or decode the
          file, the planes cannot be paired with certainty, or the readers give other data types. The planes that can be
          compared are compared all the same, and a disagreement among them fails.
    A plane or a part of a plane that the file does not hold (never recorded, or lost) is named in "warning". A plane without
    any data is not among "planes"; as a rule it is zeros with both readers."""
    t0 = time.time()
    reader = (kind or READERS[ext])(path, info, zct)
    lib, broken = reader.library, None
    try:
        version = getattr(importlib.import_module(lib), "__version__", "unknown version")
    except ImportError:
        version = "not installed"
    except Exception as err:                       # installed, but a package that it needs is too old, for example
        version, broken = f"cannot be loaded ({type(err).__name__})", err
    rec = {"decoder": f"{lib} {version}", "status": "not compared", "passed": None, "reason": "",
           "match": "none", "planes": 0, "n_mismatched": 0, "mismatched_planes": []}
    doing = "open the file"
    with _messages_of(lib, *reader.loggers) as messages:
        try:
            if broken:
                raise ImportError(_said(broken), name=lib)
            reader.open(**pairing)
            doing = "decode this series"
            result = _compare(reader, rec, bf_hashes, max_listed)
        except NotCompared as why:
            reader.warnings += why.warnings
            result = {"reason": str(why)}
        except Disagrees as why:
            result = {"status": "MISMATCH", "passed": False, "reason": f"the output is not the recorded image: {why}"}
        except ImportError as err:
            result = {"reason": f"{getattr(err, 'name', None) or lib} is not installed or cannot be loaded, so the {ext} is not decoded a "
                                f"second time ({reader.needs}; {_said(err)})"}
        except Exception as err:
            text = str(err)[:TEXT] if isinstance(err, Unreadable) else _said(err)
            result = {"reason": f"{lib} cannot {doing}: {text}"[:TEXT], "exception": text}
        finally:
            with contextlib.suppress(Exception):
                reader.close()
    rec.update({**reader.facts, **result})         # some facts are only known when the planes were decoded
    if messages.texts:
        rec["library_messages"] = messages.texts[:MESSAGES]
    if reader.warnings:
        rec["warning"] = "; ".join(dict.fromkeys(reader.warnings))
    rec["seconds"] = round(time.time() - t0, 3)
    return rec


ZEROS = {"JPEG": 512, "JPEG 2000": 512, "LZW": 512}          # bytes, a sector of a disk; the others: MORE_ZEROS, a block of a disk (see zeros_in)
MORE_ZEROS = 4096


def zeros_in(data: bytes, codec: str) -> str:
    """Why these compressed data are damaged: they hold so many zero bytes in a row, as a part that was not written or not copied has; "" when they do not.
    A decoder can give pixels for them without an error, and with the codec that Bio-Formats uses too, both readers give the same wrong ones (known issue 365).
    Zeros at the end are not counted: they can fill up the data. Not for "lossless JPEG", where a flat area is many zeros, not for PNG, which has checksums, and not for a JPEG whose
    Huffman table 0 of the AC coefficients has the end of a block as its first code, where they can be a flat area too. In the good tiles of public
    files the longest run was 91 (JPEG XR), 17 (Zstandard), 10 (JPEG 2000) and 8 (JPEG). In 4,500 made-up tiles with noise beside black it was 1,320
    (JPEG XR), 1,025 (Zstandard), 251 (JPEG 2000) and 0 (LZW, JPEG)."""
    limit = ZEROS.get(codec, MORE_ZEROS)
    if codec in ("lossless JPEG", "PNG") or (codec == "JPEG" and _first_ac_code(data) == 0):
        return ""
    at = data.find(b"\0" * limit)
    return f"{limit:,} or more zeros in a row from byte {at:,} of its compressed data on: this part was lost" if 0 <= at and data[at:].strip(b"\0") else ""


def _first_ac_code(data: bytes) -> int | None:
    """What the shortest code of the Huffman table 0 for AC coefficients of a JPEG means (0: the end of a block); None when there is no such table."""
    i, found = 2, None
    while data[i:i + 1] == b"\xff" and data[i + 1:i + 2] != b"\xda" and i + 4 <= len(data):
        end = i + 2 + int.from_bytes(data[i + 2:i + 4], "big")
        j = i + 4
        while data[i + 1] == 0xC4 and j + 17 < min(end, len(data)):
            if data[j] == 0x10:
                found = data[j + 17]
            j += 17 + sum(data[j + 1:j + 17])
        i = max(end, i + 2)
    return found


def _compare(reader, rec: dict, bf_hashes: list, max_listed: int) -> dict:
    """The planes of an open SecondReader against the digests of Bio-Formats: what second_decode puts into its record."""
    lib, info, zct = reader.library, reader.info, reader.zct
    if len(zct) != len(bf_hashes):
        return {"reason": f"{len(zct)} plane(s) named but {len(bf_hashes)} Bio-Formats digest(s) given"}
    want = np.dtype(BF_NUMPY_DTYPES.get(info.get("pixel_type"), str(info.get("pixel_type"))))
    if np.dtype(reader.dtype).newbyteorder("=") != want:
        reader.warnings.append(f"look at the image: the file holds {np.dtype(reader.dtype)} as {lib} reads it, and Bio-Formats gives {want}")
        return {"reason": (f"the two readers give other data types (Bio-Formats {want}, {lib} {np.dtype(reader.dtype)}), so "
                           "the planes are not paired")}
    rec["match"] = "position"
    samples = int(info.get("rgb_channel_count") or 1)
    plane_bytes = int(info["size_y"]) * int(info["size_x"]) * samples * want.itemsize
    # by the index of a plane. bad: (its digest or None, cause); undecided: why it cannot be compared
    bad, absent, gaps, damaged, undecided, n, error, other = {}, [], {}, {}, {}, 0, "", ""
    beside = {}                                    # planes of the same pixels that lie a few pixels beside the others
    blank = _plane_sha256(plane_bytes, reader.fill_pixel or reader.fill_byte)

    def digest(i):
        """SHA-256 of plane i as the second reader gives it, None when the file holds nothing of it."""
        bands = reader.rows(i)
        if bands is None:
            return None
        h, size = hashlib.sha256(), 0
        for a in bands:
            a = np.ascontiguousarray(a)
            a = a.astype(a.dtype.newbyteorder("="), copy=False)
            if a.dtype != want:
                raise NotCompared(f"{lib} gives {a.dtype} for {_name(zct[i])}, Bio-Formats {want}",
                                  [f"look at the image: the file holds {_name(zct[i])} as {a.dtype}, and Bio-Formats gives every plane as {want}"])
            h.update(a.data if a.size else b"")
            size += a.nbytes
        if size != plane_bytes:
            raise NotCompared(f"{lib} gives {size:,} bytes for {_name(zct[i])}, Bio-Formats {plane_bytes:,}",
                              [f"look at the image: {_name(zct[i])} has another size in the file than Bio-Formats gives it"])
        return h.hexdigest()

    def cause(i, got):
        """Why plane i differs, for the first EXPLAINED of them. The disagreement stands when its cause cannot be looked for."""
        if len(bad) >= EXPLAINED:
            return ""
        if got and bf_hashes[i] == blank:
            return f"Bio-Formats gives an empty plane for {_name(zct[i])}, and the file holds its pixels"
        try:
            return reader.explain(i, bf_hashes[i])
        except NotCompared:
            raise
        except Exception:
            return ""
    try:
        for i in reader.order():
            try:
                got = digest(i)
                if got is None:
                    absent.append(i)
                    if bf_hashes[i] != blank:
                        bad[i] = (None, cause(i, None))
                    continue
                lacks = reader.gap(i)
                if lacks:
                    gaps[i] = lacks
                if got != bf_hashes[i]:
                    by, near = reader.displaced(i, bf_hashes[i]), reader.rounded(i)
                    if by:
                        beside[i] = by
                    elif near:
                        undecided[i] = near
                        continue
                    else:
                        bad[i] = (got, cause(i, got))
                n += 1
            except Unreadable as why:
                damaged[i] = str(why)
            except NotCompared as why:
                if bf_hashes[i] in why.wrong:
                    bad[i] = (None, why.wrong[bf_hashes[i]])
                    n += 1
                    continue
                undecided[i] = str(why)
                reader.warnings += [w for w in why.warnings if w not in reader.warnings]
    except Disagrees as why:                       # what was found before stays in the record
        other = f"the output is not the recorded image: {why}"
    except Exception as err:
        rec["exception"] = _said(err)
        error = f"{lib} cannot decode this series: {_said(err)}"[:TEXT]

    def named(planes, text=lambda i: ""):
        return _some((_name(zct[i]) + text(i) for i in sorted(planes)[:LISTED]), len(planes)) + " (counted from 0)"
    empty = reader.empty or ("zeros" if reader.fill_byte == 0 else "white")
    if absent:
        rec["planes_not_recorded"], rec["planes_not_recorded_list"] = len(absent), sorted(absent)
        reader.warnings.append(f"{len(absent):,} of the {len(zct):,} planes are not in the file: {named(absent)}"
                               + ("" if any(i in bad for i in absent) else f". They are {empty} in the output"))
    if beside:                                     # converted, as `catalog` and `source_check_note` say of such a file, too
        rec["planes_displaced"] = len(beside)
        reader.warnings.append(f"{len(beside):,} of the {len(zct):,} planes hold the recorded pixels at another place: Bio-Formats draws them at the upper "
                               f"left corner of the image, and the file {named(beside, lambda i: f' ({beside[i]})')}")
    if gaps:
        rec["planes_incomplete"], rec["planes_incomplete_list"] = len(gaps), sorted(gaps)
        reader.warnings.append(f"{len(gaps):,} of the {len(zct):,} planes are only partly in the file: "
                               + named(gaps, lambda i: f" ({gaps[i]})")
                               + ("" if any(i in bad for i in gaps) else f". What is missing is {empty} in the output"))
    not_done = []
    if damaged:
        rec["planes_unreadable"] = len(damaged)
        rec["exception"] = damaged[min(damaged)][:TEXT]
        black = sum(bf_hashes[i] == blank for i in damaged)
        reader.warnings.append(f"look at the image: the data of {len(damaged):,} of the {len(zct):,} planes are damaged in the file, as {lib} reads them: "
                               f"{named(damaged)}. Bio-Formats gives pixels for them without an error, and they can be wrong")
        not_done.append(f"{len(damaged):,} of the {len(zct):,} planes cannot be decoded by {lib}, their data are damaged: {named(damaged)} "
                        f"({rec['exception']})" + (f"; Bio-Formats gives an empty plane for {black:,} of them" if black else ""))
    if undecided:
        first = undecided[min(undecided)]
        not_done.append(first if len(undecided) + len(absent) == len(zct) else
                        f"{len(undecided):,} of the {len(zct):,} planes cannot be compared: {named(undecided)}: {first}")
    not_done = "; then: ".join(not_done + ([error] if error else []))
    out, partly = reader.left_out()
    if partly:
        reader.warnings.append(f"{len(partly):,} plane(s) that were recorded only in part are left out by Bio-Formats: {_some(partly)}")
    rec.update(planes=n, n_mismatched=len(bad), mismatched_planes=[
        dict({"plane": i, "zct": list(zct[i]), "bioformats_sha256": bf_hashes[i], f"{lib}_sha256": bad[i][0]},
             **({"cause": bad[i][1]} if bad[i][1] else {})) for i in sorted(bad)[:max_listed]])
    made_up = [i for i in bad if i in absent]
    why = [other] if other else []
    if len(bad) > len(made_up):
        why.append(f"{len(bad) - len(made_up)} of {n} plane(s) decode differently in Bio-Formats and {lib}")
    if made_up:
        why.append(f"Bio-Formats gives pixels for {len(made_up)} plane(s) that the file does not hold")
    if out:
        rec["planes_left_out_by_bioformats"] = len(out)
        why.append(f"Bio-Formats leaves out {len(out)} whole plane(s) that the file holds: {_some(out)}")
    if why:                                        # a disagreement stands, also when other planes cannot be compared
        causes = list(dict.fromkeys(bad[i][1] for i in sorted(bad) if bad[i][1]))
        return {"status": "MISMATCH", "passed": False, "reason": "; ".join(why + causes[:1] + ([f"then: {not_done}"] if not_done else []))}
    if not_done:
        return {"reason": not_done}
    if not n and reader.elsewhere:
        return {"status": "MISMATCH", "passed": False, "reason": f"the output is an empty image: {reader.elsewhere}"}
    if not n:
        return {"reason": "the file holds no pixels of this series"}
    return {"status": "identical", "passed": True}


# ---------------------------------------------------------------------------------------------------------------
# Olympus .oir (read here)
# ---------------------------------------------------------------------------------------------------------------
# There is no public description of the format. What is used here was found by reading public files, whose blocks agree with it
# without exception; no code of Bio-Formats or oirfile is used. Bio-Formats does not use the offset of a block in its plane:
#   head     96 bytes, little endian: "OLYMPUSRAWFORMAT"; at 32 the size of the file (u64), at 40 the position of the
#            block index (u64), at 48 the number of its entries (u64). All three are FF ... FF in a file that was not closed.
#   blocks   from byte 96 to the index, one behind the other: u32 length, u32 type, then `length` bytes
#   type 0   XML texts, among them <lsmimage:imageProperties>, the settings of the acquisition
#   type 1   XML text of a frame: its width, height, bytes per pixel and the identifiers (GUID) of its channels
#   type 3   names the block of pixels that follows: u32 offset of that block in its plane, u32 its length, u32 n, then n
#            characters "[l###][z###][t###]_0_1_<GUID of the channel>_<number of the block>", counted from 1
#   type 4   pixels, not compressed, whole rows of one plane of one channel
#   index    FF FF FF FF, then the position of every block (u64)
OIR_HEAD, OIR_SETTINGS, OIR_FRAME, OIR_NAME, OIR_PIXELS, OIR_EMPTY = 96, 0, 1, 3, 4, 5
OIR_NOT_CLOSED = 2 ** 64 - 1
OIR_TEXT = 48                          # bytes from the begin of a block of type 0 or 1 to its text
OIR_UID = re.compile(r"^((?:[lzt]\d+)*)(?:_(\d+)_(\d+))?_([0-9A-Za-z-]+)_(\d+)$")
OIR_AXES = {"TIMELAPSE": 0, "LAMBDA": 1, "ZSTACK": 2}      # axis of the settings -> place in the name of a plane
OIR_DTYPE = {1: "uint8", 2: "uint16"}                      # bytes per pixel; no public file has 4, whose type is not known
OIR_BAND_BYTES = 8 * 2 ** 20                               # what the file does not hold is given in pieces of this size


def oir_channel_ids(global_metadata: dict, names: list) -> list:
    """The GUID of each Bio-Formats channel of an .oir, from the original metadata of Bio-Formats: "- Channel <name> ID",
    with " #1", " #2" ... when channels share a name (then in the order of the channels). names: the channel names of
    series_info; a lambda scan has the name of its one channel and then None."""
    def key(v):
        for x in ("&lt;", "&gt;", "&amp;", "<", ">", "&"):         # Bio-Formats leaves these out of its keys, not of the names
            v = v.replace(x, "") if v is not None else v
        return f"- Channel {'null' if v is None else v} ID"

    def same(v):
        k = key(v)
        return sorted((x for x in global_metadata if x == k or re.fullmatch(re.escape(k) + r" #\d+", x)), key=lambda x: int(x[len(k) + 2:] or 0))
    if len(names) > 1 and names[0] is not None and not any(names[1:]) and not same(None) and not same(""):
        names = names[:1]
    out, taken = [], {}
    for v in names:
        found, k = same(v), taken.get(key(v), 0)
        taken[key(v)] = k + 1
        if k >= len(found):
            return []
        out.append(str(global_metadata[found[k]]))
    return out


def oir_blocks(f, size: int, facts: dict):
    """The blocks of one open file of an .oir: yields (type, position, length) in file order, each found from the end of the one
    before; behind a damaged place the next one that the block index names or, in a file without an index, the next text (XML).
    Fills facts: "size", "stated" (the size that the head gives), "holes" (places where no block stands)."""
    head = f.read(OIR_HEAD)
    if len(head) < OIR_HEAD or not head.startswith(b"OLYMPUSRAWFORMAT"):
        raise NotCompared(f"{os.path.basename(f.name)} does not begin as an .oir file")
    stated, index, n = struct.unpack_from("<QQQ", head, 32)
    facts.update(size=size, stated=stated, holes=[])
    listed = []
    if OIR_HEAD <= index <= size - 4:
        f.seek(index)
        b = f.read(min(4 + 8 * n, size - index))
        if b[:4] == b"\xff" * 4:
            listed = sorted(k for k, in struct.iter_unpack("<Q", b[4: 4 + (len(b) - 4) // 8 * 8]) if OIR_HEAD <= k < index)
    end = index if OIR_HEAD <= index <= size else size
    last = end if stated == OIR_NOT_CLOSED else max(end, stated)   # a file that was cut can end inside a block

    def block(at):
        if at + 8 > end:
            return None
        f.seek(at)
        length, kind = struct.unpack("<II", f.read(8))
        ok = kind <= OIR_EMPTY and (length or kind == OIR_EMPTY) and at + 8 + length <= last
        return (kind, at, length) if ok else None

    def next_text(at):
        """The first block behind byte `at` that holds a text: "<?xml" stands 40 bytes behind its length and type."""
        while at < end:
            f.seek(at)
            chunk = f.read(2 ** 20)
            k = chunk.find(b"<?xml")
            if k >= 0 and (block(at + k - OIR_TEXT) or (OIR_PIXELS,))[0] in (OIR_SETTINGS, OIR_FRAME):
                return at + k - OIR_TEXT
            if k < 0 and len(chunk) < 2 ** 20:
                break
            at += k + 5 if k >= 0 else len(chunk) - 4
        return end
    at, k = OIR_HEAD, 0
    while at < end:
        b = block(at)
        if b:
            yield b
            at += 8 + b[2]
            continue
        while k < len(listed) and (listed[k] <= at or not block(listed[k])):
            k += 1
        after = listed[k] if k < len(listed) else end if listed else next_text(at + OIR_TEXT + 1)
        facts["holes"].append((at, after))
        at = after


def oir_planes(paths: list) -> tuple:
    """(planes, facts) of an .oir and its further parts. planes: {(t, l, z, GUID): [(offset in the plane, length, bytes that
    the file holds, number of the block, index of the file, position in the file)]}, sorted, with the t, l, z of the names (0
    when a name has none). facts: per file, as oir_blocks, and "frame" (the text of the first frame), "settings" (the texts of
    type 0 as (position, length)). Reference images are left out, as Bio-Formats leaves them out."""
    planes, facts, areas = {}, [], set()
    for k, p in enumerate(paths):
        fact = {"frame": b"", "settings": []}
        facts.append(fact)
        named, size = None, os.path.getsize(p)
        with open(p, "rb", buffering=512) as f:                    # the head of a block and its name are one read
            for kind, at, length in oir_blocks(f, size, fact):
                if kind == OIR_NAME:
                    f.seek(at + 8)
                    b = f.read(min(length, 4096))
                    offset, bytes_, n = struct.unpack_from("<III", b)
                    named = (b[12: 12 + n].decode("ascii", "replace"), offset, bytes_)
                    continue
                if kind == OIR_PIXELS and named and not named[0].startswith("REF_"):
                    text, offset, bytes_ = named
                    m = OIR_UID.match(text)
                    if not m:
                        raise NotCompared(f"a block of pixels has the name {text!r}, which is not known")
                    if bytes_ != length:
                        raise NotCompared(f"the block {text} has {length:,} bytes and should give {bytes_:,}: compressed pixels are "
                                          "not known in this format")
                    axes = {a: int(v) for a, v in re.findall(r"([lzt])(\d+)", m[1])}
                    areas.add((m[2], m[3]))
                    planes.setdefault((axes.get("t", 0), axes.get("l", 0), axes.get("z", 0), m[4]), []).append(
                        (offset, length, max(0, min(length, size - at - 8)), int(m[5]), k, at + 8))
                elif kind == OIR_FRAME and not fact["frame"]:
                    f.seek(at + 8)
                    fact["frame"] = f.read(length)
                elif kind == OIR_SETTINGS:
                    fact["settings"].append((at + 8, length))
                named = None
    if len(areas) > 1:
        raise NotCompared(f"the names of its planes have {len(areas)} different area numbers, which Bio-Formats puts together",
                          [f"look at the image: the file holds planes of {len(areas)} areas, and Bio-Formats gives them as one image, in which "
                           "planes are missing"])
    for v in planes.values():
        v.sort()
    return planes, facts


class OirReader(SecondReader):
    """The blocks of pixels are found, named and read here. A block is put at the offset that the file states for it.
    Bio-Formats sets the blocks of a plane one behind the other: when one is lost in the middle, it moves the rows below it
    up."""
    library = "lmproc"

    def open(self, channel_ids=()):
        self.fh, info = [], self.info
        parts = oir_parts(self.path)
        self.files = [self.path, *parts]
        numbers = [int(p[-5:]) for p in parts]
        if numbers != list(range(1, len(numbers) + 1)):
            self.warnings.append(f"parts of the .oir are missing: of the files with a number behind the name there are only {_ranges(numbers)}")
        self.planes, facts = oir_planes(self.files)
        for p, fact in zip(self.files, facts):
            name = os.path.basename(p)
            if fact["stated"] == OIR_NOT_CLOSED:
                self.warnings.append(f"{name} was not closed by the program that recorded it: its last planes can be missing")
            elif fact["stated"] > fact["size"]:
                self.warnings.append(f"{name} is cut short: it should have {fact['stated']:,} bytes and has {fact['size']:,}")
            if fact["holes"] and (fact["stated"] == OIR_NOT_CLOSED or fact["stated"] <= fact["size"]):
                self.warnings.append(f"{name} is damaged: no block stands at byte {fact['holes'][0][0]:,}")
        if not self.planes:
            raise NotCompared("the file holds no blocks of pixels")
        self.fh = [open(p, "rb") for p in self.files]
        frame = next((f["frame"] for f in facts if f["frame"]), b"")

        def stated(name):
            m = re.search(rb"<(?:\w+:)?" + name + rb">(\d+)<", frame)
            return int(m[1]) if m else 0
        if stated(b"depth") not in OIR_DTYPE:
            raise NotCompared(f"the file states {stated(b'depth') or 'no number of'} bytes per pixel, whose data type is not known")
        self.dtype = np.dtype(OIR_DTYPE[stated(b"depth")])
        if stated(b"width") != int(info["size_x"]):
            raise Disagrees(f"the planes in the file are {stated(b'width'):,} pixels wide, and Bio-Formats gives {int(info['size_x']):,}")
        self._pair(info, list(channel_ids or ()))
        self._settings(facts[0]["settings"])
        lost = set(re.findall(rb'channelImageDefinition channelId="([^"]+)"', frame)) - {k[3].encode() for k in self.planes}
        if lost:
            self.warnings.append(f"the settings in the file name {len(lost)} channel(s) of which it holds no pixels: "
                                 + _some(sorted(x.decode("ascii", "replace")[:8] for x in lost)))
        self.facts["oir_planes"] = {"T": len({k[0] for k in self.planes}), "L": len({k[1] for k in self.planes}),
                                    "Z": len({k[2] for k in self.planes}), "C": len({k[3] for k in self.planes})}

    def _pair(self, info, ids):
        """self.keys: for each plane of Bio-Formats the key of the plane in the file."""
        in_file = {k[3] for k in self.planes}
        lam, has_z, has_t = (any(k[a] for k in self.planes) for a in (1, 2, 0))
        if len(in_file) == 1 and not in_file <= set(ids):
            ids = list(in_file)                                    # one channel: nothing to choose
        if lam and len(in_file) > 1:
            n = len({k[1] for k in self.planes})
            if n > 1:                                              # OIRReader: "We suppose there's no multichannel + lambda"
                raise Disagrees(f"a lambda scan of {len(in_file)} channels with {n} wavelengths: Bio-Formats gives several of its planes the same "
                                "place, so that planes are mixed and others are missing")
            raise NotCompared("a lambda scan of several channels with one wavelength, which is not known")
        n_c = int(info["size_c"])
        if not lam and (len(ids) != n_c or len(set(ids)) != n_c):
            raise NotCompared(f"the {n_c} channel(s) of Bio-Formats cannot be paired with the {len(in_file)} of the file")
        # Bio-Formats counts Z and T from the lowest number that a plane with its last block has (OIRReader, minZ and minT)
        last = max(b[3] for v in self.planes.values() for b in v)
        counted = [k for k, v in self.planes.items() if any(b[3] == last for b in v)]
        z0, t0 = min(max(k[2], 1) for k in counted), min(max(k[0], 1) for k in counted)
        self.keys = [(t + t0 if has_t else 0, c + 1 if lam else 0, z + z0 if has_z else 0, ids[0] if lam else ids[c])
                     for z, c, t in self.zct]
        self.row_bytes = int(info["size_x"]) * self.dtype.itemsize
        self.plane_bytes = self.row_bytes * int(info["size_y"])
        self.n_rows = max(b[0] + b[1] for v in self.planes.values() for b in v) // self.row_bytes
        if self.n_rows > int(info["size_y"]):
            raise Disagrees(f"the planes in the file have {self.n_rows:,} rows, and Bio-Formats gives the first {int(info['size_y']):,}")

    def _settings(self, texts):
        """A warning when the settings in the file ask for more planes than it holds (an acquisition that was stopped), or for fewer."""
        from xml.etree import ElementTree
        try:
            asked = {}
            for at, length in texts:
                self.fh[0].seek(at)
                m = re.search(rb"<lsmimage:imageProperties\b.*?</lsmimage:imageProperties>", self.fh[0].read(length), re.DOTALL)
                for e in ElementTree.fromstring(m[0]).iter() if m else ():
                    if e.tag.rsplit("}", 1)[-1] == "axis" and e.get("enable") == "true" and e.get("paramEnable", "true") == "true":
                        v = {c.tag.rsplit("}", 1)[-1]: (c.text or "").strip() for c in e}
                        if v.get("axis") in OIR_AXES and v.get("maxSize", "").isdigit():
                            asked[v["axis"]] = int(v["maxSize"])
        except Exception:
            return                                                 # settings that cannot be read say nothing about the planes
        for axis, n in asked.items():
            held = len({k[OIR_AXES[axis]] for k in self.planes})
            if held == 1 and n in (self.n_rows, int(self.info["size_y"])):
                continue                                           # the rows of a line scan, or of an XZ image, are this axis
            if n > held:
                self.warnings.append(f"the settings in the file ask for {n:,} planes of {axis}, and it holds {held:,}: the acquisition was "
                                     "stopped, or a part of the file is missing")
            elif n < held and len(self.files) > 1:
                self.warnings.append(f"the settings in the file ask for {n:,} planes of {axis}, and the {len(self.files)} files hold {held:,}: one "
                                     "of the files with a number behind the name can belong to another recording")

    def order(self):
        return sorted(range(len(self.keys)), key=lambda i: self.planes.get(self.keys[i], [(0,) * 6])[0][4:])

    def _holes(self, key) -> list:
        """[(first, end) byte of the plane that no block holds]."""
        at, holes = 0, []
        for offset, _, held, *_ in self.planes[key]:
            if offset > at:
                holes.append((at, offset))
            at = max(at, offset + held)
        if at < self.plane_bytes:
            holes.append((at, self.plane_bytes))
        return holes

    def rows(self, i):
        blocks = self.planes.get(self.keys[i])
        if blocks is None:
            return None
        for a, b in zip(blocks, blocks[1:]):
            if b[0] < a[0] + a[1]:
                raise NotCompared(f"two blocks of pixels have the same place in {_name(self.zct[i])}",
                                  ["planes stand in two files of the recording: one of the files with a number behind the name can belong to "
                                   "another recording"] if a[4] != b[4] else [])
        return self._bands(blocks, self._holes(self.keys[i]))

    def _bands(self, blocks, holes):
        """The pieces of a plane in their order: the blocks, and zeros for the holes. A hole can begin inside a pixel."""
        pieces = sorted([(a, b, None) for a, b in holes] + [(b[0], b[0] + b[2], b) for b in blocks if b[2]], key=lambda x: x[:2])
        rest = b""
        for a, b, block in pieces:
            if block:
                self.fh[block[4]].seek(block[5])
            for at in range(a, b, OIR_BAND_BYTES):
                n = min(OIR_BAND_BYTES, b - at)
                data = rest + (self.fh[block[4]].read(n).ljust(n, b"\0") if block else bytes(n))
                whole = len(data) // self.dtype.itemsize * self.dtype.itemsize
                rest = data[whole:]
                yield np.frombuffer(data[:whole], self.dtype.newbyteorder("<"))

    def gap(self, i):
        holes = self._holes(self.keys[i])
        return f"rows {_ranges(y for a, b in holes for y in range(a // self.row_bytes, -(-b // self.row_bytes)))} missing" if holes else ""

    def explain(self, i, bf_sha256):
        holes = self._holes(self.keys[i]) if self.keys[i] in self.planes else []
        if holes and holes[0][1] < self.plane_bytes:               # the plane with its blocks one behind the other
            h, n = hashlib.sha256(), 0
            for b in self.planes[self.keys[i]]:
                self.fh[b[4]].seek(b[5])
                h.update(self.fh[b[4]].read(b[2]))
                n += b[2]
            h.update(bytes(self.plane_bytes - n))
            if h.hexdigest() == bf_sha256:
                return (f"a block of pixels is missing in the middle of a plane, and Bio-Formats moves the rows below it up "
                        f"({_name(self.zct[i])}, from row {holes[0][0] // self.row_bytes})")
        return ""

    def left_out(self):
        whole, partly = [], []
        for k in sorted(set(self.planes) - set(self.keys)):
            name = "".join(f"{a} {v} " for a, v in zip("TLZ", k) if v) + f"of channel {k[3][:8]}"
            (partly if self._holes(k) else whole).append(name)
        note = " (as the file counts them, from 1)"
        return [x + note for x in whole[:1]] + whole[1:], [x + note for x in partly[:1]] + partly[1:]

    def close(self):
        for f in self.fh:
            f.close()


# ---------------------------------------------------------------------------------------------------------------
# Olympus .oib and .oif (oiffile for the container and the settings, tifffile for the planes)
# ---------------------------------------------------------------------------------------------------------------
# An .oif is a text file (INI) with the folder <name>.oif.files beside it; an .oib is one OLE compound file that holds
# the same files. Every plane is a TIFF file of one page, "<name>_C001Z002.tif", with a settings file .pty beside it that
# repeats its numbers. The main file gives the axes in their order (AxisOrder), the size of each (MaxSize) and the names.
# The planes are asked for by their names: OifFile.asarray() puts zeros for a plane that is missing and says nothing.
OIF_NUMBERS = re.compile(r"_((?:[A-Z]\d+)+)\.tif$", re.IGNORECASE)
OIF_REFERENCE = re.compile(r"-R\d{3}\.(?:pty|tif)$", re.IGNORECASE)
OIF_IN_CHANNELS = "ALPQ"               # angle, lambda, point and an unknown axis: Bio-Formats counts them in C, C itself fastest
OIF_COMPRESSION = {1: "none", 5: "LZW", 8: "Deflate", 32946: "Deflate"}


def _last(path) -> str:
    """The last part of a path with either kind of slash."""
    return re.split(r"[\\/]", str(path))[-1]


class _OifFolder:
    """The files of an .oif: those of the folder <name>.oif.files beside it, or, when an .oif was renamed without its folder,
    of the folder that the main file names. (oiffile.OifFile knows the first only, lists nothing when the path holds one of
    [ ] * ?, and finds no file when the .oif lies in the root folder of a drive.)"""

    def __init__(self, path, settings_file):
        with open(path, "rb") as fh:
            self.mainfile = settings_file(fh, os.path.basename(path))
        here = os.path.dirname(os.path.abspath(path))
        self.stated = next((re.split(r"[\\/]", str(v))[0] for k, v in (self.mainfile.get("ProfileSaveInfo") or {}).items()
                            if (k == "PtyFileNameS" or k.startswith("IniFileName")) and re.search(r"[\\/]", str(v))), "")
        folders = {f.lower(): f for f in sorted(os.listdir(here)) if f.lower().endswith(".files") and os.path.isdir(os.path.join(here, f))}
        own = os.path.basename(path) + ".files"
        self.folder = own if own in folders.values() else folders.get(own.lower()) or folders.get(self.stated.lower())
        if self.folder is None:
            raise NotCompared(f"the folder {own} with the planes is not beside the .oif")
        self.other = folders.get(self.stated.lower(), self.folder)     # what Bio-Formats reads, when it is another folder
        self.folder, self.name = os.path.join(here, self.folder), self.folder
        self.owner = self.name[:-6] if self.name.lower() != own.lower() and os.path.exists(os.path.join(here, self.name[:-6])) else ""
        self.names = [f for f in os.listdir(self.folder) if not f.startswith(".")]

    def open_file(self, name):
        return open(os.path.join(self.folder, name), "rb")

    def close(self):
        pass


class OifReader(SecondReader):
    """oiffile opens the container and reads the settings; each TIFF is read strip by strip with tifffile, so that a strip
    that the file does not hold is known. Series 0 is the image, series 1 the reference images."""
    library, loggers, needs, must_have = "oiffile", ("tifffile",), "pip install oiffile", "SettingsFile"

    def open(self):
        import oiffile
        import tifffile
        self._settings_file, self._tiff, info = oiffile.SettingsFile, tifffile.TiffFile, self.info
        self.compressions = set()
        self.last = (None, None)                                   # the TIFF that was read last: (name, (array, gap))
        if self.path.lower().endswith(".oif"):
            self.file = _OifFolder(self.path, oiffile.SettingsFile)
            names = self.file.names
        else:
            self.file = oiffile.OifFile(self.path)
            names = self.file.filesystem.files()
        self.main = self.file.mainfile
        if getattr(self.file, "owner", ""):
            self.warnings.append(f"look at the image: the .oif has no folder of its own, and the pixels are those of the folder {self.file.name}, which "
                                 f"belongs to {self.file.owner} beside it")
        self.files = {_last(f).lower(): f for f in names}
        self.frame = None                                          # (rows, columns) of every TIFF, where the main file states it
        if int(info["series"]) == 0:
            self._pair(info)
        elif int(info["series"]) == 1:
            self._pair_references(info)
        else:
            raise NotCompared("a third series is not known in this format")
        self.dtype = self._first_dtype()

    def _first_dtype(self):
        """The data type of the first plane that can be read (rows() names those that cannot)."""
        why = None
        for name in filter(None, self.names):
            try:
                return self._tif(name)[0].dtype
            except (NotCompared, Unreadable) as err:
                why = err if why is None or isinstance(why, Unreadable) else why
        if isinstance(why, Unreadable):           # every plane is damaged: rows() names each, and the series fails (known issue 612)
            return np.dtype(BF_NUMPY_DTYPES.get(self.info.get("pixel_type"), str(self.info.get("pixel_type"))))
        if why:
            raise why
        return np.dtype("uint16")

    # --- which TIFF file is which plane ----------------------------------------------------------------------
    def _saved(self) -> dict:
        return self.main.get("ProfileSaveInfo") or {}

    def _references(self) -> list:
        """The names (.pty) of the reference images that Bio-Formats gives, in its order: it knows such a file by the first "-R"
        of its path, and does not find the images of a recording that has "-R" in its own name. For an .oif it looks for them only in
        the folder that the main file names, so not in one that was renamed."""
        named = {}
        for key, value in self._saved().items():
            for p in ("PtyFileNameReference", "IniFileName"):
                if key.startswith(p) and key[len(p):].isdigit() and OIF_REFERENCE.search(str(value)):
                    named[int(key[len(p):])] = str(value)
        here = os.path.dirname(os.path.abspath(self.path))

        def there(value):
            if isinstance(self.file, _OifFolder):
                return os.path.exists(os.path.join(here, *re.split(r"[\\/]", value)))
            return _last(value).lower() in self.files
        return [named[k] for k in sorted(named) if named[k].find("-R") == len(named[k]) - 9 and there(named[k])]

    def _pair_references(self, info):
        given = self._references()
        if (int(info["size_c"]), int(info["size_z"]), int(info["size_t"])) != (len(given), 1, 1):
            raise NotCompared(f"the file names {len(given)} reference images, and Bio-Formats gives {len(self.zct)} planes")
        self.names = [self.files.get(_last(given[c]).lower()[:-4] + ".tif") for _, c, _ in self.zct]
        self.beyond = []
        for name in filter(None, self.names):
            with contextlib.suppress(Unreadable):
                shape = self._tif(name)[0].shape
                if shape != (int(info["size_y"]), int(info["size_x"])):
                    raise Disagrees(f"the reference image {_last(name)} has {shape[1]} x {shape[0]} pixels, and Bio-Formats gives it as "
                                    f"{info['size_x']} x {info['size_y']}")

    def _axes(self, info):
        """The axes of the main file: self.axes ("XYZC" for example), self.size, self.extra (the axes that Bio-Formats
        counts in C) and self.want (the sizes that Bio-Formats must give)."""
        self.axes = str((self.main.get("Axis Parameter Common") or {}).get("AxisOrder", ""))
        axis = [self.main.get(f"Axis {k} Parameters Common") or {} for k in range(9)]
        self.codes = [str(a.get("AxisCode", "")) for a in axis]
        size = {c: int(a.get("MaxSize") or 0) for c, a in zip(self.codes, axis) if c}
        o = self.axes
        if len(o) < 2 or o[0] != "X" or o[1] not in "YZT" or len(set(o)) != len(o) or any(size.get(a, 0) < 1 for a in o) \
                or any(n > 1 and a not in o for a, n in size.items()):
            raise NotCompared(f"the main file states the axes {o!r} with the sizes {size}, which are not known")
        self.size = {a: size[a] if a in o[2:] else 1 for a in "CZT" + OIF_IN_CHANNELS}
        self.extra = [a for a in self.codes if a in OIF_IN_CHANNELS and self.size[a] > 1]
        self.frame = (size[o[1]], size["X"])
        n_c = self.size["C"] * int(np.prod([self.size[a] for a in self.extra], dtype=int))
        self.want = {"X": self.frame[1], "Y": self.frame[0], "Z": self.size["Z"], "C": n_c, "T": self.size["T"]}

    def _numbers(self) -> dict:
        """{place of a plane along the axes of self.axes[2:], from 0: name of its TIFF file}, from the numbers in the names,
        each compared with the settings file (.pty) of the plane."""
        saved, axes = self._saved(), self.axes[2:]
        listed = {_last(v).lower()[:-4] for k, v in saved.items() if k.startswith("IniFileName") and k[11:].isdigit()
                  and not OIF_REFERENCE.search(str(v))}
        first = _last(saved.get("PtyFileNameS", ""))                # else: the name of the first plane gives the form of all
        m = OIF_NUMBERS.search(first[:-4] + ".tif")
        if not listed and not m:
            raise NotCompared("the main file names no plane")
        ours = (lambda f: f[:-4] in listed) if listed else re.compile(
            re.escape(first[:m.start()].lower()) + r"_(?:[a-z]\d+)+\.tif").fullmatch
        out, others, lost = {}, [], []
        given = {_last(v).lower()[:-4] for v in self._references()}
        for low, name in self.files.items():
            if not low.endswith(".tif") or OIF_REFERENCE.search(low):
                if low.endswith(".tif") and low[:-4] not in given:
                    lost.append(_last(name))
                continue
            if not ours(low):
                others.append(_last(name))
                continue
            m = OIF_NUMBERS.search(low)
            pairs = re.findall(r"([a-z])(\d+)", m[1]) if m else []
            at = {a.upper(): int(n) for a, n in pairs}
            if not m or len(at) != len(pairs) or any(n != 1 for a, n in at.items() if a not in axes) \
                    or any(self.size.get(a, 1) > 1 and a not in at for a in axes) \
                    or any(not 1 <= at.get(a, 1) <= self.size[a] for a in axes):
                raise NotCompared(f"the numbers in the name {_last(name)} do not fit the axes {self.axes} and their sizes")
            pty = self.files.get(low[:-4] + ".pty")
            if pty:
                with contextlib.closing(self.file.open_file(pty)) as fh:
                    p = self._settings_file(fh, pty)
                states = {c: int((p.get(f"Axis {k} Parameters") or {}).get("Number", 1)) for k, c in enumerate(self.codes) if c}
                if any(states.get(a, 1) != n for a, n in at.items()) or _last((p.get("File Info") or {}).get("DataName", low)).lower() != low:
                    raise NotCompared(f"the settings file {_last(pty)} gives other numbers than its name, or names another plane")
            key = tuple(at.get(a, 1) - 1 for a in axes)
            if key in out:
                raise NotCompared(f"two files for one plane: {_last(out[key])} and {_last(name)}")
            out[key] = name
        if not out and others:
            raise NotCompared(f"none of the {len(others)} .tif file(s) has a name that the main file gives")
        if others:
            self.warnings.append(f"{len(others)} .tif file(s) of the folder that the main file does not name are in no image: {_some(others)}")
        if lost:
            self.warnings.append(f"{len(lost)} reference image(s) that the file holds are in no image of the output: {_some(lost)}. Bio-Formats does "
                                 'not give them (it does not find them when the name of the recording holds "-R", when the .oif and its folder were '
                                 "renamed, or when their .pty is missing)")
        return out

    def _pair(self, info):
        self._axes(info)
        have = self._numbers()
        got, want = {a: int(info["size_" + a.lower()]) for a in "XYZCT"}, self.want
        if any(got[a] != want[a] for a in "XYC") or got["Z"] > want["Z"] or got["T"] > want["T"]:
            raise Disagrees("Bio-Formats gives an image of X {X}, Y {Y}, Z {Z}, C {C}, T {T}".format(**got)
                            + ", the file states X {X}, Y {Y}, Z {Z}, C {C}, T {T}".format(**want))
        self.names, asked = [], set()
        for z, c, t in self.zct:
            at, rest = {"Z": z, "T": t, "C": c % self.size["C"]}, c // self.size["C"]
            for a in self.extra:
                rest, at[a] = divmod(rest, self.size[a])
            key = tuple(at.get(a, 0) for a in self.axes[2:])
            asked.add(key)
            self.names.append(have.get(key))
        self.beyond = [_last(have[k]) for k in sorted(set(have) - asked)]
        n = int(np.prod([self.size[a] for a in self.axes[2:]], dtype=int))
        if len(have) < n:
            self.warnings.append(f"the settings in the file ask for {n:,} planes, and it holds {len(have):,}: the acquisition was stopped, or "
                                 "planes are missing")
        self.facts["oif_axes"] = {a: (self.size[a] if a in self.axes[2:] else self.frame["YX".index(a) if a in "YX" else 0])
                                  for a in self.axes}

    # --- the pixels ------------------------------------------------------------------------------------------
    def _tif(self, name) -> tuple:
        """(array, [row that the file does not hold, or only in part]) of one TIFF file, read strip by strip."""
        if self.last[0] == name:
            return self.last[1]
        with contextlib.closing(self.file.open_file(name)) as fh:
            try:
                with self._tiff(fh, name=_last(name)) as tif:
                    got = self._page(tif, fh, _last(name))
            except (NotCompared, Disagrees, Unreadable, *NOT_THE_FILE):
                raise
            except Exception as err:
                raise Unreadable(f"{_last(name)}: {_said(err)}") from err
        self.last = (name, got)
        return got

    def _page(self, tif, fh, name) -> tuple:
        if len(tif.pages) != 1:
            raise NotCompared(f"{name} has {len(tif.pages)} pages")
        p = tif.pages[0]
        if self.frame and p.ndim == 2 and p.shape != self.frame:   # FV1000Reader.openBytes: one row for each plane
            raise Disagrees(f"{name} holds {p.shape[1]} x {p.shape[0]} pixels, and the main file states {self.frame[1]} x {self.frame[0]}: "
                            "Bio-Formats does not give such a plane as it was recorded")
        rows, per = p.shape[0], min(int(p.rowsperstrip), p.shape[0])
        if p.is_tiled or p.ndim != 2 or int(p.photometric) != 1 or len(p.dataoffsets) != -(-rows // per) \
                or len(p.databytecounts) != len(p.dataoffsets):
            raise NotCompared(f"{name} is not a plane as this format is known to have it: shape {p.shape}")
        self.compressions.add(int(p.compression))
        plain, row_bytes = int(p.compression) == 1, p.shape[1] * p.dtype.itemsize
        out, gaps, size = np.zeros(p.shape, p.dtype.newbyteorder("=")), [], fh.seek(0, os.SEEK_END)
        for k, (at, n) in enumerate(zip(p.dataoffsets, p.databytecounts)):
            y0, y1 = k * per, min((k + 1) * per, rows)
            held = max(0, min(n, size - at)) if at > 0 else 0
            if plain:
                need = (y1 - y0) * row_bytes
                fh.seek(max(0, at))
                b = fh.read(min(held, need)).ljust(need, b"\0")
                out[y0: y1] = np.frombuffer(b, p.dtype.newbyteorder(tif.byteorder)).reshape(y1 - y0, -1)
                if held < need:
                    gaps += range(y0 + held // row_bytes, y1)
                continue
            if held == 0:
                gaps += range(y0, y1)
                continue
            strip = f"{name}: the strip of the rows {y0} to {y1 - 1}"
            if held < n:
                raise Unreadable(f"{strip} is cut short")
            fh.seek(at)
            with _messages_of("tifffile") as said:                 # it fills up a strip that ends early, with a message only
                a = p.decode(fh.read(n), k)[0]
            if said.texts:
                raise Unreadable(f"{strip}: {said.texts[-1]}")
            if a is None or np.asarray(a).size != (y1 - y0) * p.shape[1]:
                raise Unreadable(f"{strip} cannot be decoded")
            out[y0: y1] = np.asarray(a).reshape(y1 - y0, -1)
        return out, gaps

    def rows(self, i):
        if self.names[i] is None:
            return None
        a = self._tif(self.names[i])[0]
        self.facts["compression"] = sorted(OIF_COMPRESSION.get(c, str(c)) for c in self.compressions)
        return [a]

    def gap(self, i):
        gaps = self._tif(self.names[i])[1]
        return f"rows {_ranges(gaps)} missing" if gaps else ""

    def explain(self, i, bf_sha256):
        """Is the plane that Bio-Formats gives another plane of the file? Then its place (Z, C or T) is wrong."""
        other = getattr(self.file, "other", None)
        if other and other != self.file.name:
            return (f"the main file names the folder {other}, which Bio-Formats reads, and the .oif has a folder of its own, {self.file.name}: "
                    "convert the .oif and its folder from a place of their own")
        if int(self.info["series"]):
            return ""
        if not hasattr(self, "by_digest"):
            self.by_digest = {}
            for name in filter(None, self.names):
                with contextlib.suppress(Exception):
                    self.by_digest.setdefault(hashlib.sha256(self._tif(name)[0].tobytes()).hexdigest(), _last(name))
        other = self.by_digest.get(bf_sha256)
        return f"what Bio-Formats gives for {_name(self.zct[i])} is the plane {other} of the file: its place is wrong" if other else ""

    def left_out(self):
        return self.beyond, []

    def close(self):
        self.file.close()


# ---------------------------------------------------------------------------------------------------------------
# Zeiss .lsm (tifffile)
# ---------------------------------------------------------------------------------------------------------------
# An .lsm is a TIFF file whose directories come in pairs: an image, then its thumbnail. The images stand one behind the other,
# Z first, then T, then the positions, and both readers count them the same way; so a plane of Bio-Formats is paired by the
# number of its directory. The sizes along Z, T and the positions are in the Zeiss block (tag 34412) of the first directory.
# The file is opened as a plain TIFF (is_lsm=False), so that no version of tifffile corrects positions or lengths by its own
# rules, and the strips are read one by one: TiffPage.asarray reads the head of the file as pixels when the position of a strip
# is 0, and fails for every channel when one is cut.
LSM_BAND_BYTES = 32 * 2 ** 20
LSM_COMPRESSION = {1: "none", 5: "LZW", 8: "Deflate", 32946: "Deflate"}
LSM_ROW_AXIS = {1: "Z", 2: "T", 4: "Z", 5: "T", 8: "Z", 9: "Z", 10: "T"}   # kinds of scan whose images have Z or T as rows


def lsm_positions(raw: list, lengths: list, size: int, m: int, p: int, t: int) -> list | None:
    """The positions of the strips of an .lsm of 4 GiB or more, which gives only the lower 32 bits of each. raw, lengths: per
    directory, those of its strips; m, p, t: numbers of tiles, positions and time points. Going through the images in the order in
    which they were recorded, a number that is lower than the one before lies 2 ** 32 bytes further. Two orders are known: that of the
    directories, and for several positions or tiles T first, then P, M. None when not exactly one result has all strips side by side
    inside the file. A position of 0 (never written) stays 0."""
    n = len(raw) // 2 * 2
    pairs = np.arange(n).reshape(-1, 2)
    orders = [pairs]
    if sum(v > 1 for v in (m, p, t)) > 1 and len(pairs) % (m * p * t) == 0:
        orders.append(pairs.reshape(m, p, t, -1, 2).transpose(2, 1, 0, 3, 4).reshape(-1, 2))
    found = []
    for order in orders:
        if raw[0] and raw[1] and raw[0][0] > raw[1][0]:            # the thumbnail stands before its image
            order = order[:, ::-1]
        beyond, last, out, seen = 0, 0, [[] for _ in raw], []
        for k in [*order.flat, *range(n, len(raw))]:
            for at, length in zip(raw[k], lengths[k]):
                if at > 0:
                    beyond += 2 ** 32 if at < last else 0
                    last = at
                    seen.append((at + beyond, at + beyond + length))
                out[k].append(at + beyond if at > 0 else 0)
        seen.sort()
        if seen and seen[-1][1] <= size and all(a[1] <= b[0] for a, b in zip(seen, seen[1:])) and out not in found:
            found.append(out)
    return found[0] if len(found) == 1 else None


class LsmReader(SecondReader):
    library, needs = "tifffile", "pip install tifffile"
    completed = (None, None)           # the positions of the strips of the last large file, for its next series

    def open(self):
        import tifffile
        self.size, self.lost, self.kept, self.table = os.path.getsize(self.path), {}, (None, None), None
        self.tf = tifffile.TiffFile(self.path, is_lsm=False)
        self._pair(self.tf.pages, self.info)

    @staticmethod
    def _kind(p):
        return (int(p.imagelength), int(p.imagewidth), int(p.samplesperpixel), int(p.compression), int(p.planarconfig),
                p.bitspersample, int(p.photometric), int(p.rowsperstrip or 0), int(p.predictor or 1))

    def _strip_table(self, k) -> list:
        """[(position, length)] of the strips of directory k, as the file states them."""
        p = self.tf.pages[k]
        return [(int(a), int(n)) for a, n in zip(self.table[k] if self.table else p.dataoffsets, p.databytecounts)]

    def _pair(self, pages, info):
        n, tag = len(pages), pages[0].tags.get(34412)
        if tag is None or self.tf.byteorder != "<" or not isinstance(tag.value, dict):
            raise NotCompared("the file has no Zeiss block (TIFF tag 34412), or its numbers are not little endian")
        if n < 2:
            raise NotCompared("the file has one directory, without a thumbnail: Bio-Formats opens it as a plain TIFF file")
        meta = tag.value

        def planned(name):
            return max(1, int(meta.get(name, 1) or 1))
        m, p, z, t = (planned("Dimension" + k) for k in ("M", "P", "Z", "Time"))
        positions = m * p if int(meta.get("DimensionM", 0)) * int(meta.get("DimensionP", 0)) > 0 else 1
        axis = LSM_ROW_AXIS.get(int(meta.get("ScanType", 0)))
        z, t = 1 if axis == "Z" else z, 1 if axis == "T" else t    # images of one position, not rows of an image
        s, images = int(info["series"]), n // 2
        if s >= positions or images < positions:
            raise NotCompared(f"the file holds {images} image(s) for {positions} position(s)")
        self.per = images // positions                             # what Bio-Formats gives each position
        first = pages[0]
        kind = self._kind(first)
        self.height, self.width, self.samples, self.codec = kind[:4]
        self.planar = self.samples == 1 or kind[4] == 2
        if first.is_tiled:
            raise NotCompared("its images are stored in tiles, which .lsm files are not known to have")
        if self.codec not in LSM_COMPRESSION:
            raise NotCompared(f"the TIFF compression {self.codec}, which .lsm files are not known to have")
        if kind[6] not in (1, 2, 3):
            raise NotCompared(f"the file states the TIFF photometric interpretation {kind[6]}, which .lsm files are not known to have",
                              ["look at the image: Bio-Formats inverts the values of such a file"] if kind[6] == 0 else [])
        self.strip_rows = self.height if not 0 < kind[7] <= self.height else kind[7]
        self.n_strips = -(-self.height // self.strip_rows)
        self.facts.update(compression=[LSM_COMPRESSION[self.codec]], images=images, positions=positions)
        if self.size >= 2 ** 32:
            self._complete_positions(pages, m, p, planned("DimensionTime"))
        # images that Bio-Formats does not give: it takes every second directory, and drops the rest of a division
        self.dropped, self.partly = [], []
        for k in [2 * k for k in range(self.per * positions, images)] + ([n - 1] if n % 2 else []):
            self._leave(k, kind)
        self.first = 2 * s * self.per
        for k in range(self.first, self.first + 2 * self.per, 2):
            image, small = pages[k], pages[k + 1]
            if image.is_reduced:
                raise NotCompared(f"TIFF directory {k} is a thumbnail, and an image is expected there",
                                  ["look at the images: Bio-Formats takes every second directory of the file, and one is missing, so thumbnails can "
                                   "stand among the images"])
            if self._kind(image) != kind:
                raise NotCompared(f"TIFF directory {k} has another size or kind than the first one",
                                  ["look at the images: Bio-Formats gives every image the size and the kind of the first one"])
            if not small.is_reduced:
                if self._kind(small) != kind:
                    raise NotCompared(f"TIFF directory {k + 1} is not marked as a thumbnail",
                                      ["look at the images: Bio-Formats takes every second directory of the file, and images can be missing"])
                self._leave(k + 1, kind)
        self._types(first, info)
        sizes = {a: int(info["size_" + a.lower()]) for a in "XYZCT"}
        if (sizes["X"], sizes["Y"]) != (self.width, self.height):
            raise NotCompared(f"the images have {sizes['X']} x {sizes['Y']} pixels in Bio-Formats and {self.width} x {self.height} in the file")
        n_c = self.samples if self.samples > 1 else 1
        if self.samples > 1 and sizes["C"] != n_c or self.per * n_c != sizes["Z"] * sizes["C"] * sizes["T"] or len(self.zct) != self.per * n_c:
            raise NotCompared(f"{self.per} image(s) with {self.samples} channel(s) in the file do not make the Z {sizes['Z']} C {sizes['C']} "
                              f"T {sizes['T']} of Bio-Formats",
                              ["look at the images: the file holds another number of images than Bio-Formats gives, so images can be missing or stand "
                               "at a wrong place"])
        if positions > 1 and images != positions * z * t and not self.dropped:
            text = (f"the file holds {images:,} images and tells of {positions} positions with Z {z} and T {t}: Bio-Formats gives every "
                    "position the same number of images, so the position of an image is not known")
            raise NotCompared(text, [f"look at the positions: {text}, and images can stand in a wrong series"])
        if z * t > self.per:
            self.warnings.append(f"the recording was planned with Z {z} and T {t}, {z * t:,} images, and the file holds {self.per:,}: it was "
                                 "stopped, or a part of the file is missing")
        if max(int(v) for v in meta.get("DimensionsReserved", [0])) <= 1:
            if any((v[0], v[2]) != (i // n_c % z, i // n_c // z) for i, v in enumerate(self.zct)):
                self.warnings.append(f"look at the numbers of Z and T: Bio-Formats gives Z {sizes['Z']}, T {sizes['T']}, and the images follow each "
                                     f"other in the file as Z {z}, T {-(-self.per // z)}, Z first. The pixels are compared by the number of the "
                                     "image")
        self._overlaps(pages)

    def _leave(self, k, kind):
        """Notes directory k, which Bio-Formats does not give, when it holds an image."""
        page = self.tf.pages[k]
        if page.is_reduced or self._kind(page) != kind:
            return
        held = [at > 0 and n > 0 and at < self.size for at, n in self._strip_table(k)]
        whole = all(held) and (self.codec != 1 or all(at + n <= self.size for at, n in self._strip_table(k)))
        if whole or any(held):
            (self.dropped if whole else self.partly).append(f"the image of TIFF directory {k}" + (", the last one" if k == len(self.tf.pages) - 1 else ""))
        else:
            self.warnings.append(f"TIFF directory {k} has no pixels: the recording was stopped")

    def _types(self, first, info):
        bits = first.bitspersample
        self.bits, self.float = None, False
        if isinstance(bits, tuple) and len(set(bits)) > 1:         # tifffile has no data type for such a directory
            self.bits = [int(b) for b in bits]
            if not self.planar or self.codec != 1 or self.n_strips != 1 or not set(self.bits) <= {8, 16, 32} or 339 in first.tags or any(
                    n != self.height * self.width * b // 8 for (_, n), b in zip(self._strip_table(0), self.bits)):
                raise NotCompared(f"the channels have several data types ({bits} bits), and the lengths of their data do not agree with them",
                                  ["look at the image: Bio-Formats reads every channel with the data type of the first"])
            self.dtype = np.dtype(f"uint{self.bits[0]}")
            return
        bits = bits[0] if isinstance(bits, tuple) else bits
        if first.dtype is None or np.dtype(first.dtype).itemsize * 8 != bits:
            raise NotCompared(f"pixels of {bits} bits are not known in this format")
        self.dtype = np.dtype(first.dtype).newbyteorder("=")
        if self.dtype == np.uint32 and info.get("pixel_type") == "float" and 339 not in first.tags:
            self.dtype, self.float = np.dtype("float32"), True     # the file does not say what its 32 bits are; the format has floats only

    def _complete_positions(self, pages, m, p, t):
        look = ["look at the images: Bio-Formats completes the positions by a rule of its own, and planes can be black or wrong"]
        if self.codec != 1:
            raise NotCompared("a compressed file of 4 GiB or more: the positions of its strips cannot be checked", look)
        key = (os.path.abspath(self.path), self.size, os.stat(self.path).st_mtime_ns, m, p, t)
        if self.completed[0] != key:                               # for hundreds of positions this takes longer than their pixels
            raw = [[int(a) % 2 ** 32 for a in q.dataoffsets] for q in pages]
            LsmReader.completed = (key, lsm_positions(raw, [[int(n) for n in q.databytecounts] for q in pages], self.size, m, p, t))
        self.table = self.completed[1]
        if self.table is None:
            raise NotCompared("a file of 4 GiB or more, which gives only 32 bits of the position of each strip: however they are completed, strips "
                              "overlap or lie behind the end. The file is cut short, or its order is not known", look)

    def _overlaps(self, pages):
        """A warning when pixels of this series stand at the same place as others, or on a directory: the file is damaged."""
        used = []
        for k in range(self.first, self.first + 2 * self.per):
            used.append((pages[k].offset, pages[k].offset + 6 + 12 * len(pages[k].tags)))
            used += [(at, at + (n if self.codec == 1 else 1)) for at, n in self._strip_table(k) if at > 0 and n > 0]
        used.sort()
        twice = sum(a[1] > b[0] for a, b in zip(used, used[1:]))
        if twice:
            self.warnings.append(f"the file is damaged: {twice} strip(s) of pixels stand at the same place as other data, so planes can be wrong or "
                                 "stand twice")

    def _strips(self, i):
        """(channel, [(number, position, length, rows)]) of plane i. The length that a compressed .lsm states is that before the
        compression, so as much is read as LZW or Deflate can need."""
        k, c = divmod(i, self.samples)
        table = self._strip_table(self.first + 2 * k)
        base, out = c * self.n_strips if self.planar else 0, []
        for j in range(base, base + self.n_strips):
            rows, (at, n) = min(self.strip_rows, self.height - (j - base) * self.strip_rows), table[j]
            if self.codec != 1 and n > 0:
                n = 2 * rows * self.width * (1 if self.planar else self.samples) * self.dtype.itemsize + 64
            out.append((j, at, n, rows))
        return c, out

    def rows(self, i):
        c, strips = self._strips(i)
        if all(at <= 0 or n <= 0 or at >= self.size for _, at, n, _ in strips):
            return None
        return self._bands(i, c, strips)

    def _bands(self, i, c, strips):
        samples, fh = 1 if self.planar else self.samples, self.tf.filehandle
        stored = np.dtype(f"uint{self.bits[c]}") if self.bits else self.dtype
        line, first, lacks = self.width * samples * stored.itemsize, 0, []
        for j, at, n, rows in strips:
            if at <= 0 or n <= 0 or at >= self.size:
                lacks += range(first, first + rows)
                yield np.zeros((rows, self.width), self.dtype)
            elif self.codec == 1:
                lacks += range(first + min(rows, (self.size - at) // line), first + rows)
                step = max(1, LSM_BAND_BYTES // line)
                for r in range(0, rows, step):
                    k = min(step, rows - r) * line
                    fh.seek(min(at + r * line, self.size))
                    data = fh.read(max(0, min(k, self.size - at - r * line)))
                    a = np.frombuffer(data.ljust(k, b"\0"), stored.newbyteorder("<")).reshape(-1, self.width, samples)
                    yield a[..., 0 if self.planar else c].astype(self.dtype)
            else:
                if self.kept[0] != at:                             # RGB pixels: one strip holds all channels
                    self.kept = (at, self._decode(j, at, n))
                a = self.kept[1].reshape(rows, self.width, samples)[..., 0 if self.planar else c]
                yield a.view(self.dtype) if self.float else a
            first += rows
        if lacks:
            self.lost[i] = f"rows {_ranges(lacks)} missing"

    def _decode(self, j, at, n):
        fh = self.tf.filehandle
        fh.seek(at)
        data = fh.read(min(n, self.size - at))
        with _messages_of(self.library) as said:                   # some versions fill up what is cut, with a message only
            try:
                a = self.tf.pages[0].decode(data, j)[0]
            except NOT_THE_FILE:
                raise
            except Exception as err:
                raise Unreadable(f"the strip at byte {at:,}: {_said(err)}") from err
        if said.texts:
            raise Unreadable(f"the strip at byte {at:,}: {said.texts[-1]}")
        return a

    def explain(self, i, bf_sha256):
        c = i % self.samples
        if self.bits and self.bits[c] != self.bits[0]:
            return f"channel {c} has {self.bits[c]} bits in the file, and Bio-Formats reads every channel with the {self.bits[0]} bits of the first"
        if any(at <= 0 for _, at, _, _ in self._strips(i)[1]):
            return "the file gives no position for these pixels (it was not completed), and Bio-Formats gives the first bytes of the file"
        return ""

    def gap(self, i):
        return self.lost.get(i, "")

    def left_out(self):
        return self.dropped, self.partly

    def close(self):
        self.kept = (None, None)
        self.tf.close()


# ---------------------------------------------------------------------------------------------------------------
# Zeiss .czi (czifile)
# ---------------------------------------------------------------------------------------------------------------
# A .czi holds its pixels in blocks. The directory of the file gives for each its place (start and size) along the axes X
# and Y (pixels of the whole image), Z C T, R rotation, I illumination, H phase, S scene, B acquisition block, V view and
# M (number of a mosaic tile), its data type, its compression and its position in the file. czifile gives this list and
# decodes the blocks. They are put together here, not by czifile: where tiles overlap, Bio-Formats paints them in the
# order of the file and czifile in the order of M, and both images are right.
CZI_AXES = "ZCTRIH"                    # the axes that Bio-Formats folds into Z, C and T: Z with R, C with I, T with H
CZI_SERIES = "SBV"                     # the axes along which it cuts the file into series
CZI_COMPRESSION = {0: "none", 1: "JPEG", 2: "LZW", 4: "JPEG XR", 5: "Zstandard", 6: "Zstandard", 7: "chunked"}
CZI_SHARED = {1: "JPEG: in the conda environment both readers decode it with libjpeg-turbo, because the Java there is linked to it",
              4: "JPEG XR: both readers decode it with Microsoft's jxrlib"}
CZI_STATED = {"Z": "planes along Z", "T": "time points", "S": "scenes", "M": "tiles"}
CZI_TIMES = "AcquisitionDateAndTime", "CreationDate"      # what tells one recording from another, the better one first
CZI_BAND_BYTES = 64 * 2 ** 20          # a plane is put together in bands of rows of at most this size
CZI_HELD_BYTES = 2 ** 30               # decoded blocks that are kept for the next band
CZI_MAX_AXES = 100                     # an entry has about ten; czifile needs gigabytes for a damaged number


class _CziBlock:
    """One entry of the directory: place, size and kind of a block."""
    __slots__ = ("entry", "file", "at", "x", "y", "w", "h", "whole", "stored_w", "stored_h", "level", "axes", "tile", "kind", "code")

    def __init__(self, entry, file):
        at = {str(a): (int(s), int(n), int(k)) for a, s, n, k in zip(entry.dims, entry.start, entry.shape, entry.stored_shape)}
        (self.x, self.w, w), (self.y, self.h, h) = at.get("X", (0, 1, 1)), at.get("Y", (0, 1, 1))
        self.entry, self.file, self.at, self.stored_w, self.stored_h = entry, file, int(entry.file_position), w, h
        self.level = int(entry.pyramid_type) != 0
        self.whole = self.full_size() and not self.level           # else a smaller copy (pyramid), or resized by Zeiss' software
        self.axes = {a: v[:2] for a, v in at.items() if a not in "XYS"}
        if int(entry.scene_index) >= 0:
            self.axes["S"] = (int(entry.scene_index), 1)
        self.tile, self.kind, self.code = int(entry.mosaic_index), entry.pixel_type, int(entry.compression)

    def full_size(self):
        return (self.stored_w, self.stored_h) == (self.w, self.h)

    def start(self, a):
        return self.axes.get(a, (0, 1))[0]

    def last(self, a):
        s, n = self.axes.get(a, (0, 1))
        return s + n - 1

    def scene(self):
        return tuple(self.start(a) for a in CZI_SERIES)

    def place(self):
        return self.x, self.y, self.w, self.h

    def planes(self):
        """((Z, C, T, R, I, H), index in the block) of each plane that the block holds a part of."""
        if all(self.axes.get(a, (0, 1))[1] == 1 for a in CZI_AXES):
            return [(tuple(self.start(a) for a in CZI_AXES), (0,) * len(CZI_AXES))]
        return [(tuple(self.start(a) + k for a, k in zip(CZI_AXES, at)), at)
                for at in np.ndindex(*(self.axes.get(a, (0, 1))[1] for a in CZI_AXES))]


def czi_file_order(paths: list) -> list:
    """The files that Bio-Formats puts together, in its order: "name.czi", then those whose name goes on with a number in brackets,
    by the last such number: "name(1).czi", "name (2).czi", "name(3) b.czi" ..."""
    master = min(paths, key=lambda p: len(os.path.basename(p)))

    def number(p):
        m = p != master and re.search(r"\(([+-]?\d+)\)[^()]*$", os.path.basename(p))
        return (1, int(m[1])) if m else (0, 0)
    return sorted(paths, key=lambda p: (number(p), p))


def _czi_entry(f, at: int):
    """The entry of a block, as the directory has it and as the block itself carries it 48 bytes behind its begin: (type of the
    pixels, compression, pyramid type, number of axes, {axis: (start, size, stored size)}). None when no entry stands there."""
    f.seek(at)
    head = f.read(32)
    if len(head) < 32 or head[:2] != b"DV":
        return None
    n = max(0, struct.unpack_from("<i", head, 28)[0])
    raw = f.read(20 * min(n, 100))
    return (*struct.unpack_from("<i12xiB", head, 2), n,
            {raw[k: k + 4]: struct.unpack_from("<ii4xi", raw, k + 4) for k in range(0, len(raw) - 19, 20)})


def _czi_segments(f, size: int):
    """The position of every block of pixels in an open .czi, going from the head of a segment to the next as Bio-Formats does,
    which does not read the directory."""
    at = 0
    while at + 32 <= size:
        f.seek(at)
        name, length = struct.unpack("<16sq", f.read(24))
        if not name.startswith((b"ZISRAW", b"DELETED")) or length < 0:
            return
        if name.rstrip(b"\0") == b"ZISRAWSUBBLOCK":
            yield at
        at += 32 + -(-length // 32) * 32


def _czi_directory(f, size: int):
    """The entries of the directory in an open .czi (see _czi_entry), up to the first that is none."""
    f.seek(32 + 52)                                                # in the head of the file, behind its two identifiers and its number
    at, = struct.unpack("<q", f.read(8).ljust(8, b"\0"))
    if not 0 < at < size:
        return
    f.seek(at + 32)
    n, at = struct.unpack("<i", f.read(4).ljust(4, b"\0"))[0], at + 32 + 128
    for _ in range(n):
        e = _czi_entry(f, at)
        if e is None:
            return
        yield e
        at += 32 + 20 * e[3]


@functools.lru_cache(maxsize=1)
def _czi_layout(files: tuple) -> dict:
    """What the directories of the files say, kept for the next series of the same source. files: (path, size, time of the
    last change) of each. {"blocks", "notes", "stale": blocks that no directory lists, "length", "order": see _series_of,
    "stated": sizes that the metadata of the first file give, "says": what each file says of itself, see _one_recording}"""
    import czifile
    if not hasattr(czifile, CziReader.must_have):
        raise NotCompared(f"czifile {getattr(czifile, '__version__', '')} is too old: {CziReader.needs}")
    blocks, notes, stale, names, says, further = [], [], 0, [], [], []
    for k, (path, size, _) in enumerate(files):
        with open(path, "rb") as f:                                # by its position: what each block says of itself
            carried = {at: _czi_entry(f, at + 48) for at in _czi_segments(f, size)}
            if any(e and not 0 < e[3] <= CZI_MAX_AXES for e in (*carried.values(), *_czi_directory(f, size))):
                text = f"{os.path.basename(path)} is damaged: the entry of a block has a number of axes that cannot be"
                raise NotCompared(text, [f"look at the image: {text}"])
        with czifile.CziFile(path) as czi, open(path, "rb") as f:
            part = int(czi.header.file_part)
            entries, elsewhere = list(czi.subblock_directory), []
            if czi.header.directory_position:                      # czifile leaves out the blocks of the other files of a recording
                every = getattr(czifile.CziSegment(czi, czi.header.directory_position).data(), "entries", ())
                elsewhere = [e for e in every if int(e.file_part) not in (0, part)]
                further += elsewhere
            here, gone, other = [], [], 0
            for b, listed in zip([_CziBlock(e, k) for e in entries], [_czi_entry(f, int(e.offset)) for e in entries]):
                f.seek(b.at if b.at >= 0 else size)
                if f.read(16).rstrip(b"\0") == b"ZISRAWSUBBLOCK":
                    here.append(b)
                    other += _czi_entry(f, b.at + 48) != listed
                else:
                    gone.append(listed)
            unlisted = set(carried) - {b.at for b in here}
            if unlisted and (gone or elsewhere):                   # entries with a wrong position, or a wrong number of the file
                lost = [*gone, *(_czi_entry(f, int(e.offset)) for e in elsewhere)]
                other += sum(carried[at] in lost for at in unlisted)
            if other:                                          # Bio-Formats goes by the blocks, czifile by the directory
                text = f"{os.path.basename(path)} is damaged: its directory and {other:,} of its {len(entries) + len(elsewhere):,} blocks contradict each other"
                raise NotCompared(text, [f"look at the image: {text}"])
            if gone:
                notes.append(f"{len(gone):,} of the {len(entries):,} blocks that the directory of {os.path.basename(path)} lists are not in "
                             "the file, or were deleted from it")
            stale += len(unlisted)
            here.sort(key=lambda b: b.at)
            if sum(any(b.start(a) for b in here) for a in CZI_SERIES) > 1:       # the order of the axes in the entries matters
                names += [[str(a) for a in b.entry.read_dimension_entries(czi) if str(a) in CZI_SERIES] for b in here]
            else:
                names += [CZI_SERIES] * len(here)
            blocks += here
            says.append({"part": part, "recording": str(czi.header.primary_file_guid), "sizes": {}, "times": {}})
            with contextlib.suppress(Exception):
                xml = czi.metadata() or ""
                m = re.search(r"<Image>(.*?)</Image>", xml, re.DOTALL)
                text = re.sub(r"<Dimensions>.*?</Dimensions>", "", m[1], flags=re.DOTALL) if m else ""
                says[k]["sizes"] = {a: int(v) for a, v in re.findall(r"<Size([A-Z])>(\d+)</Size", text)}
                says[k]["times"] = {a: v.strip() for a, v in reversed(re.findall(rf"<({'|'.join(CZI_TIMES)})>([^<]+)</", xml))}
    if not blocks:
        raise NotCompared("the file holds no blocks of pixels", notes)
    if not any(b.whole for b in blocks):
        for b in blocks:
            b.whole = b.full_size()

    def spot(e):
        return tuple(str(a) for a in e.dims), tuple(e.start), tuple(e.shape)
    found = {spot(b.entry) for b in blocks} if further else ()
    lost = [e for e in further if spot(e) not in found]
    if lost:
        notes.append(f"{len(lost):,} blocks that the directory lists are in other files of the recording, which were not found: planes or tiles are missing")
    scenes = [b.start("S") for b in blocks if "S" in b.axes] or [0]
    length = {"S": max(scenes) - min(scenes) + 1, "B": max(b.last("B") for b in blocks) + 1, "V": max(b.last("V") for b in blocks) + 1}
    if len({b.scene() for b in blocks}) == 1:                      # one view of several that has a file of its own, for example
        length = dict.fromkeys(length, 1)
    # the axis whose number rises first, going through the file, is the one that runs fastest in the series of Bio-Formats
    order, before = [], dict.fromkeys(CZI_SERIES, 0)
    for b, axes in zip(blocks, names):
        for a in axes:
            if b.start(a) > before[a] and a not in order:
                order.append(a)
            before[a] = b.start(a)
    return {"blocks": blocks, "notes": notes, "stale": stale, "length": length, "order": order, "first_scene": min(scenes), "says": says,
            "stated": {a: v for a, v in says[0]["sizes"].items() if a in CZI_STATED}}


def _one_recording(a: dict, b: dict):
    """Whether two files are parts of one recording, by what they say of themselves (_czi_layout: "says"): True, False, or None when
    they do not say it. ZEN gives the parts of a mosaic the same metadata, or the same identifier and numbers of their own.
    The same rule as in lmproc/czi_names.py, which looks at the files before the conversion and is stricter in one point: parts that each
    count their tiles from 0 are refused there, and no such file reaches this reader through `convert`."""
    if a["part"] != b["part"] and a["recording"] == b["recording"] and a["recording"].strip("0-"):
        return True
    one = next((a["times"][k] == b["times"][k] for k in CZI_TIMES if k in a["times"] and k in b["times"]), None)
    sizes = {k for k in a["sizes"].keys() & b["sizes"].keys() if not one or k in "XY"}      # with one time, each part may count its own tiles
    return False if any(a["sizes"][k] != b["sizes"][k] for k in sizes) else one


@functools.lru_cache(maxsize=1)
def _czi_together(files: tuple) -> tuple:
    """What several files are to each other that Bio-Formats puts together into one image. files: as for _czi_layout.
    -> (why they are different recordings, or ""; the blocks that are copies of a block of another file, as (file, position))."""
    import czifile
    layout, digests, czis = _czi_layout(files), {}, {}
    says, blocks = layout["says"], layout["blocks"]
    known = {(j, k): _one_recording(says[j], says[k]) for k in range(len(files)) for j in range(k)}
    if False in known.values():
        j, k = next(pair for pair, one in known.items() if one is False)
        return " and ".join(os.path.basename(files[i][0]) for i in (j, k)) + " are different recordings by their metadata", frozenset()

    def pixels(b):
        """What tells whether two blocks hold the same: compression, type, and the SHA-256 of the data as they are stored."""
        if (b.file, b.at) not in digests:
            path = files[b.file][0]
            if b.file not in czis:
                czis[b.file] = czifile.CziFile(path)
            data = b.entry.read_segment_data(czis[b.file])
            with open(path, "rb") as f:
                f.seek(data.data_offset)
                digests[b.file, b.at] = b.code, int(b.kind), hashlib.sha256(f.read(data.data_size)).hexdigest()
        return digests[b.file, b.at]

    def same_tile(places, b):
        """Which of `places` (x, y, w, h) have more than half of the smaller of the two areas in common with block b. The tiles of a
        mosaic overlap by much less."""
        x, y, w, h = b.place()
        across = np.minimum(places[:, 0] + places[:, 2], x + w) - np.maximum(places[:, 0], x)
        down = np.minimum(places[:, 1] + places[:, 3], y + h) - np.maximum(places[:, 1], y)
        return 2 * across.clip(0) * down.clip(0) > np.minimum(places[:, 2] * places[:, 3], w * h)
    # {(scene, plane): the blocks of the files before this one}, and the same with the number of the tile
    copies, before, numbered = set(), {}, {}
    try:
        for _, group in itertools.groupby(blocks, key=lambda b: b.file):
            group = [b for b in group if b.whole or not b.level]
            places = {}
            for b in group:
                for key, _ in b.planes():
                    others = before.get((b.scene(), key))
                    if not others:
                        continue
                    if (b.scene(), key) not in places:
                        places[b.scene(), key] = np.array([a.place() for a in others], np.int64)
                    over = same_tile(places[b.scene(), key], b)
                    rivals = [others[i] for i in np.flatnonzero(over)]
                    # two tiles with numbers of their own in files of one recording are two tiles, wherever they are
                    rivals = [a for a in rivals if not (known[a.file, b.file] and a.tile != b.tile and min(a.tile, b.tile) >= 0)]
                    rivals += [a for a in numbered.get((b.scene(), key, b.tile), ()) if not known[a.file, b.file] and a not in rivals]
                    if any(a.place() == b.place() and pixels(a) == pixels(b) for a in rivals):
                        copies.add((b.file, b.at))
                        break
                    if rivals:
                        return "They hold different pixels of the same planes", frozenset()
            for b in group:
                for key, _ in b.planes():
                    before.setdefault((b.scene(), key), []).append(b)
                    if b.tile >= 0:
                        numbered.setdefault((b.scene(), key, b.tile), []).append(b)
    finally:
        for czi in czis.values():
            czi.close()
    return "", frozenset(copies)


class CziReader(SecondReader):
    library, loggers, must_have = "czifile", ("imagecodecs",), "CziSegment"
    needs = "pip install czifile (version 2026.12.12 was tested; it needs Python 3.12 or later)"
    alpha = "czifile replaces the fourth sample (alpha) of the pixels"

    def open(self, used_files=(), n_series=None, thumbnails=(), pyramid=None):
        import czifile
        self.czi, self.held, self.lacks, self.kept, self.skip, self.mixed = [], {}, {}, (None, None), set(), ""
        info, s = self.info, int(self.info["series"])
        files = self._files(list(used_files or [self.path]))
        if s in set(thumbnails):
            raise NotCompared("a picture of the label or an overview that is stored as an attachment: it is not among the recorded planes")
        self.layout = _czi_layout(files)
        self.warnings += self.layout["notes"]
        for p, _, _ in files:
            self.czi.append(czifile.CziFile(p))
        n = int(info.get("rgb_channel_count") or 1)
        many = int(info.get("resolution_count") or 1) > 1 if pyramid is None else pyramid
        self.fill_byte = 255 if n > 1 and many else 0              # ZeissCZIReader.getFillColor
        stale = self.layout["stale"]
        if stale:
            self.facts["blocks_not_in_directory"] = stale
        try:
            self._pair(info, n, n_series)
        except NotCompared as why:
            if stale:
                why.warnings.append(f"look at the image: the file holds {stale:,} block(s) that its directory does not list any more (replaced or "
                                    "deleted), and Bio-Formats uses them")
            if self.mixed and str(why) != self.alpha:              # not the image of this file: it does not even have its planes
                raise Disagrees(f"{self.mixed}. {str(why)[:1].upper()}{str(why)[1:]}") from why
            raise
        if self.mixed and self.dtype != BF_NUMPY_DTYPES.get(info.get("pixel_type"), self.dtype):
            raise Disagrees(f"{self.mixed}. This file holds {self.dtype}, and Bio-Formats gives {info['pixel_type']}")
        if self.mixed and self._too_large(info, n):
            raise Disagrees(f"{self.mixed}. {self._too_large(info, n)}")
        self._stated()
        self._codecs()

    def _own(self, path) -> bool:
        if os.path.normcase(os.path.abspath(path)) == os.path.normcase(os.path.abspath(self.path)):
            return True
        with contextlib.suppress(OSError):                         # one file by two names (a link); some network drives number every file 0
            return os.stat(path).st_ino != 0 and os.path.samefile(path, self.path)
        return False

    @staticmethod
    def _is_czi(path) -> bool:
        with open(path, "rb") as f:
            return f.read(10) == b"ZISRAWFILE"

    def _files(self, used) -> tuple:
        """The files whose blocks make up the image, as _czi_layout wants them. Bio-Formats goes by the names of the files in the folder,
        and not by what they hold: for "name (anything).czi" it opens "name.czi" when there is one, and it reads "name.czi",
        "name(1).czi", "name (2).czi" ... as one image. When no two of them hold the same tile of a plane, they can be parts of
        one mosaic. When they do, and the pixels are the same, one is a copy. Else the files are different recordings, and the
        output must be the image of this file alone."""
        def seen(paths):
            return tuple((p, os.path.getsize(p), os.stat(p).st_mtime_ns) for p in paths)
        files = czi_file_order(used)
        if not any(self._own(p) for p in files):
            twin = next((p for p in files if filecmp.cmp(p, self.path, shallow=False)), None)
            if twin:                                               # "name (copy).czi" beside "name.czi": the image is that of this file too
                self.warnings.append(f"Bio-Formats opened {os.path.basename(twin)} instead of {os.path.basename(self.path)}, because of the name: "
                                     "one is a copy of the other")
                self.path = twin
        alone = [next((p for p in used if self._own(p)), self.path)]
        if not any(self._own(p) for p in files):
            self.mixed = (f"Bio-Formats opened {_some(map(os.path.basename, files))} instead of {os.path.basename(self.path)}, because of the name: "
                          "the output is made from that. Give this file another name, or convert it from a folder of its own")
            self.warnings.append(self.mixed)
            return seen(alone)
        strange = [p for p in files if not self._own(p) and not self._is_czi(p)]
        if strange:                                                # "name(1).tif" beside "name.czi"
            self.warnings.append(f"Bio-Formats also opened {_some(map(os.path.basename, strange))}, because of the name; that is not a .czi file")
            files = [p for p in files if p not in strange]
        if len(files) == 1:
            return seen(files)
        text = f"Bio-Formats puts {len(files)} files together into one image, because of their names: {_some(map(os.path.basename, files))}. "
        differ, self.skip = _czi_together(seen(files))
        if differ:
            self.mixed = f"{text}{differ}. Convert each from a folder of its own"
            self.warnings.append(self.mixed)
            return seen(alone)
        if self.skip:
            self.warnings.append(text + "They hold the same planes with the same pixels: one is a copy")
        else:
            self.warnings.append(text + "They hold different tiles or planes. If they do not belong together, convert each from a folder of its own")
        return seen(files)

    def _too_large(self, info, samples) -> str:
        """For an image to which another recording gives its size: whether that is more than the blocks of this file make up."""
        blocks, scenes = self.layout["blocks"], {}
        z, r, c, i = (max(b.last(a) for b in blocks) + 1 for a in "ZRCI")
        for b in blocks:
            scenes.setdefault(b.scene(), []).append(b)
        w, h = (max(max(getattr(b, at) + getattr(b, size) for b in v) - min(getattr(b, at) for b in v) for v in scenes.values()) for at, size in ("xw", "yh"))
        has = [z * r, c * i, w, h]
        gives = [int(info["size_z"]), int(info["size_c"]) // samples, int(info["size_x"]), int(info["size_y"])]
        if self.resized or "size_in_the_file" in self.facts or not any(g > n for g, n in zip(gives, has)):
            return ""
        return "This file holds {} planes along Z, {} channels, {:,} x {:,} pixels, and Bio-Formats gives {}, {}, {:,} x {:,}".format(*has, *gives)

    def _series_of(self, b, first_scene=0) -> int:
        """The series number that Bio-Formats gives a block. It counts as many scenes as there are numbers from the first to the last one, but
        takes the number of a scene as if they began at 0, and 0 for a number that is too large. first_scene: the number that is counted from."""
        n, step = 0, 1
        for a in self.layout["order"]:
            size = self.layout["length"][a]
            k = b.start(a) - (first_scene if a == "S" else 0)
            n += (k if 0 <= k < size else 0) * step
            step *= size
        return n

    def _scene_of(self, s) -> int:
        """The scene of series s when the scenes are counted from the first one of the file, as Bio-Formats names them."""
        for a in self.layout["order"]:
            if a == "S":
                break
            s //= self.layout["length"][a]
        return s % self.layout["length"]["S"] + self.layout["first_scene"]

    def _pair(self, info, samples, n_series):
        blocks, s = self.layout["blocks"], int(info["series"])
        whole = [b for b in blocks if b.whole and (b.file, b.at) not in self.skip]
        kinds = list(dict.fromkeys(b.kind for b in whole or blocks))
        n = int(np.prod(list(self.layout["length"].values())))
        first_c, stored = 0, self._stored_size(info)
        if n == 1 and stored:
            mine = [stored]
        elif n == 1 and len(kinds) > 1:                              # one series for each data type, its channels counted from 0
            if n_series not in (None, len(kinds)) or s >= len(kinds):
                raise NotCompared(f"the channels have {len(kinds)} data types, and Bio-Formats gives {n_series} series",
                                  ["look at the image: Bio-Formats can leave channels of another data type empty"])
            mine, first_c = [b for b in whole if b.kind == kinds[s]], s
        else:
            # when another recording brings more scenes, those of this file keep their numbers, as long as only one axis is counted
            more = self.mixed and n_series and n_series > n and len(self.layout["order"]) < 2
            if n_series not in (None, n) and not more:
                raise NotCompared(f"the numbers of the scenes, views and acquisition blocks in the file make {n} series, and Bio-Formats gives "
                                  f"{n_series}", [f"look at the images: they are not cut into {n} as the numbers in the file say"])
            mine = [b for b in whole if self._series_of(b) == s]
        here = [b for b in blocks if self._series_of(b) == s and (b.file, b.at) not in self.skip]
        placed, mine = mine, mine or [b for b in here if not b.level]      # else all its blocks are stored in another size: see rows()
        first = self.layout["first_scene"]
        why = f"its scenes are numbered from {first}, and Bio-Formats puts them into the images as if they were numbered from 0"
        if not mine:
            if here:
                self.elsewhere = "the file holds this image only as smaller copies (a pyramid), not in its full size"
            elif not self.mixed and any(self._series_of(b, first) == s for b in blocks):
                raise Disagrees(f"Bio-Formats gives an empty image for scene {self._scene_of(s)}, which the file holds: {why}")
            elif not self.mixed:
                self.warnings.append("the numbers of the scenes, views or acquisition blocks in the file have a gap: for a number that the file does "
                                     "not hold, Bio-Formats gives an empty image")
            self.dtype, self.keys, self.parts, self.resized = np.dtype(blocks[0].kind.dtype), [None] * len(self.zct), {}, {}
            return
        together = sorted({b.start("S") for b in mine})
        if len(together) > 1 and first:
            raise Disagrees(f"series {s} holds the scenes {', '.join(map(str, together))} of the file in one image: {why}")
        if len({b.scene() for b in mine}) > 1:
            raise NotCompared("Bio-Formats puts several scenes, views or acquisition blocks into one series",
                              ["look at the image: pixels of several scenes, views or acquisition blocks are in it"])
        if self.layout["length"]["S"] > 1 and mine[0].start("S") != self._scene_of(s):
            raise Disagrees(f"series {s} holds scene {mine[0].start('S')} of the file, whose scenes are numbered from {self.layout['first_scene']}, and "
                            f"Bio-Formats gives it the name and the place of scene {self._scene_of(s)}")
        if len({b.kind for b in mine}) > 1:
            raise NotCompared("the channels of this series have several data types",
                              ["look at the image: Bio-Formats can leave channels of another data type empty"])
        kind = mine[0].kind
        dtype = np.dtype(kind.dtype)
        if int(kind.samples) != samples:
            raise NotCompared(f"the pixels have {int(kind.samples)} samples in the file, and Bio-Formats gives {samples}")
        if samples == 4:
            raise NotCompared(self.alpha)
        # 32-bit integers: the format does not say whether they have a sign; the bytes are compared
        self.dtype = np.dtype("uint32") if dtype == np.dtype("int32") and info.get("pixel_type") == "uint32" else dtype
        self.samples, self.height, self.width = samples, int(info["size_y"]), int(info["size_x"])
        times = sorted({t for b in blocks for t in range(b.start("T"), b.last("T") + 1)})
        if n == 1 and len(kinds) > 1:
            n_c = len({c for b in mine for c in range(b.start("C"), b.last("C") + 1)})
        else:
            n_c = max(b.last("C") for b in blocks) + 1
        n_z, r0 = self._folded("Z", "R", int(info["size_z"]), max(b.last("Z") for b in blocks) + 1)
        n_c, i0 = self._folded("C", "I", int(info["size_c"]) // samples, n_c)
        n_t, h0 = self._folded("T", "H", int(info["size_t"]), len(times))
        if stored:                                                 # one plane, whatever the file calls it
            first_c = stored.start("C")
        self.keys = [(z % n_z, c % n_c + first_c, times[t % n_t], z // n_z + r0, c // n_c + i0, t // n_t + h0) for z, c, t in self.zct]
        self.parts = {}
        for b in placed:
            for key, at in b.planes():
                self.parts.setdefault(key, []).append((b, at))
        self.resized = {}                                          # blocks that are stored in another size and are no smaller copy
        for b in () if stored else here:
            if not b.whole and not b.level:
                for key, at in b.planes():
                    self.resized.setdefault(key, []).append((b, at))
        self.origin = min(b.x for b in mine), min(b.y for b in mine)
        axes = {a: len({key[k] for key in self.parts}) for k, a in enumerate(CZI_AXES)}
        self.facts["czi_blocks"] = {a: k for a, k in {**axes, "M": len({b.tile for b in mine}), "S": len({b.start("S") for b in blocks})}.items()
                                    if k > 1 or a in "ZCT"}
        numbers = {a: mine[0].start(a) for a in CZI_SERIES if self.layout["length"][a] > 1 or mine[0].start(a)}
        if numbers:
            self.facts["czi_scene"] = numbers
        if self.layout["length"]["S"] == 1 and numbers.get("S") and self.layout["stated"].get("S", 1) > 1:
            self.warnings.append(f"the file holds scene {numbers['S']} (counted from 0) of the {self.layout['stated']['S']} that its metadata state: "
                                 "Bio-Formats can give it the name and the stage position of the first one")
        if placed and not stored:
            self._places(placed, times)

    def _folded(self, axis, outer, size, inner):
        """Bio-Formats counts a second axis in Z, C and T: R in Z, I in C, H in T. -> (number of planes along `axis` for one number
        of the outer axis, lowest number of that). Versions 8.0 to 8.4 count R, I and H from 0, later ones from the lowest number
        in the file. inner: the number of planes along `axis` that the file states."""
        blocks = self.layout["blocks"]
        top, low = max(b.last(outer) for b in blocks), min(b.start(outer) for b in blocks)
        for start in dict.fromkeys((0, low)):
            n, rest = divmod(size, top - start + 1)
            if not rest and (n == inner or low == 0 and axis != "T"):
                return n, start
        raise NotCompared(f"{size} planes along {axis} cannot be paired with the {inner} of the file and its {outer} from {low} to {top}")

    def _places(self, mine, times):
        """Warnings on the places and numbers of the blocks: what both readers do in the same way, and what a user should know."""
        if times != list(range(len(times))):
            self.warnings.append(f"the time points of the file are numbered {_ranges(times)}, and Bio-Formats numbers them 0 to {len(times) - 1}")
        w, h = max(b.x + b.w for b in mine) - self.origin[0], max(b.y + b.h for b in mine) - self.origin[1]
        single = all(len(v) == 1 and v[0][0].place()[2:] == (self.width, self.height) for v in self.parts.values())
        if single:
            spots = {key: (v[0][0].x, v[0][0].y) for key, v in self.parts.items()}
            if len(set(spots.values())) > 1:
                by = {}
                for (z, c, *rest), at in spots.items():
                    by.setdefault((z, *rest), set()).add(at)
                self.warnings.append(f"the planes were recorded at {len(set(spots.values())):,} places, up to {w - self.width:,} pixels apart in X and "
                                     f"{h - self.height:,} in Y{', also the channels of one image' if any(len(v) > 1 for v in by.values()) else ''}: the "
                                     "output lays them on each other")
        elif self.width > w or self.height > h:
            if (self.width, self.height) in {(b.w, b.h) for b in self.layout["blocks"] if b.whole and b.scene() != mine[0].scene()}:
                raise Disagrees(f"the tiles of this image span {w} x {h} pixels, and Bio-Formats gives it {self.width} x {self.height}, the size of a tile "
                                "of another scene, view or acquisition block")
            self.warnings.append(f"the image has {self.width:,} x {self.height:,} pixels, and the tiles in the file span {w:,} x {h:,}: the rest was "
                                 "not recorded")
        covered = {(b.file, b.at): b for v in self.parts.values() for b in self._under(v)}
        if covered:
            self.warnings.append(f"{len(covered):,} tile(s) stand at the same place as another one, at pixel "
                                 + _some(f"({b.x - self.origin[0]}, {b.y - self.origin[1]})" for b in covered.values())
                                 + ": the output has one of them")

    @staticmethod
    def _under(parts) -> list:
        """The blocks of a plane that a later one at the same place covers."""
        at = {}
        for b in sorted((b for b, _ in parts), key=lambda b: (b.file, b.at)):
            at.setdefault(b.place(), []).append(b)
        return [b for v in at.values() for b in v[:-1]]

    def _stated(self):
        """A warning when the metadata of the file state more planes, scenes or tiles than its blocks hold. (Not for C and H: processed
        files were seen that state more channels than they were written with.)"""
        blocks, places = self.layout["blocks"], {}
        for b in blocks:
            if b.whole:
                places.setdefault(b.scene(), set()).add((b.x, b.y))
        held = {a: len({k for b in blocks for k in range(b.start(a), b.last(a) + 1)}) for a in "ZTS"}
        held["M"] = max(map(len, places.values()), default=0)
        lack = [f"{n:,} {CZI_STATED[a]} (the file holds {held[a]:,})" for a, n in self.layout["stated"].items() if n > held[a] > 0]
        if lack:
            self.warnings.append(f"parts of the recording are not in the file: its metadata state {', '.join(lack)}")

    def _stored_size(self, info):
        """The block of an image that is stored in another size than the file gives it (super-resolution images: the picture of
        the molecules is finer than the camera's). Bio-Formats gives such an image as it is stored, in a series of its own."""
        images = [b for b in self.layout["blocks"] if not b.level and (b.file, b.at) not in self.skip]
        fits = [b for b in images if (b.stored_w, b.stored_h) == (int(info["size_x"]), int(info["size_y"]))]
        if len(images) > 2 or all(b.whole for b in images) or len(fits) != 1 or len(self.zct) != 1:
            return None
        b = copy.copy(fits[0])
        self.facts["size_in_the_file"] = [b.w, b.h]
        b.w, b.h, b.whole = b.stored_w, b.stored_h, True
        return b

    def _codecs(self):
        """What compresses the blocks; a compression that czifile does not decode ends the comparison."""
        blocks = {}
        for b in (b for parts in (*self.parts.values(), *self.resized.values()) for b, _ in parts):
            blocks.setdefault(b.code, b)
        self.facts["compression"] = sorted({CZI_COMPRESSION.get(c, f"number {c}") for c in blocks})
        shared = [text for code, text in CZI_SHARED.items() if code in blocks]
        if shared:
            self.facts["codec_shared_with_bioformats"] = "; ".join(shared)
        for code, b in blocks.items():
            if code in CZI_COMPRESSION:
                continue
            data, notes = b.entry.read_segment_data(self.czi[b.file]), []
            n = data.data_size / max(1, b.stored_w * b.stored_h * self.samples * self.dtype.itemsize)
            text = data.metadata() or ""
            name = re.search(r"<DecoderId>([^<]+)</DecoderId>", text)
            if n == int(n) and n > 1:
                notes.append(f"look at the image: each block holds {int(n)} images of the size of a plane, and Bio-Formats gives one of them"
                             + (" (raw images of a Zeiss ApoTome, from which Zeiss' software computes the optical section; what Bio-Formats "
                                "gives shows the grid)" if name and name[1] == "ApoTomeRaw" else ""))
            elif code in (104, 504):
                notes.append(f"compression {code}: 12-bit pixels as a camera packs them. Bio-Formats unpacks them, czifile does not")
            else:
                notes.append(f"look at the image: Bio-Formats does not know the compression {code} either and gives the bytes as they are")
            raise NotCompared(f"czifile cannot decode the compression {code}" + (f" ({name[1]})" if name else ""), notes)

    # --- the pixels ------------------------------------------------------------------------------------------
    def order(self):
        """By the position of the first block: a block that holds several planes is decoded once."""
        return sorted(range(len(self.zct)), key=lambda i: min(((b.file, b.at) for b, _ in self.parts.get(self.keys[i], ())), default=(0, 0)))

    def _block(self, b, at):
        """The part of a plane that a block holds: (rows, columns, samples)."""
        if self.kept[0] is not b:
            name = f"the block at byte {b.at:,}"
            czi = self.czi[b.file]
            try:
                data = b.entry.read_segment_data(czi)
                if data.data_offset + data.data_size > czi.filesize:
                    raise Unreadable(f"{name} is cut short by the end of the file")
                if b.code:
                    lost = zeros_in(bytes(data.data(raw=True)), CZI_COMPRESSION.get(b.code, ""))
                    if lost:
                        raise Unreadable(f"{name} has {lost}")
                a = data.data(copy=False)
            except (Unreadable, *NOT_THE_FILE):
                raise
            except Exception as err:
                raise Unreadable(f"{name}: {_said(err)}") from err
            if a.shape != tuple(b.entry.stored_shape):
                raise Unreadable(f"{name} gives {a.shape}, and its entry says {tuple(b.entry.stored_shape)}")
            self.kept = (b, a)
        a, dims = self.kept[1], [str(d) for d in b.entry.dims]
        a = a[tuple(at[CZI_AXES.index(d)] if d in CZI_AXES else slice(None) if d in "XYS" else 0 for d in dims)]
        return a.reshape(b.stored_h, b.stored_w, self.samples)

    def _place(self, parts):
        """Where the plane begins, as the file counts pixels: a plane of one block that has the size of the image is taken as it is
        (its place differs when the stage moved or when channels were aligned)."""
        b = parts[0][0]
        return (b.x, b.y) if len(parts) == 1 and (b.w, b.h) == (self.width, self.height) else self.origin

    def _bands(self, i, parts, x0, y0):
        """The plane in bands of rows. The blocks are painted in the order of the file, each is decoded once as a rule."""
        blank, twice = 0, 0
        parts = sorted(parts, key=lambda p: (p[0].file, p[0].at))
        row = self.width * self.samples * self.dtype.itemsize
        step = max(1, CZI_BAND_BYTES // row)
        self.held = {}
        for top in range(0, self.height, step):
            end = min(self.height, top + step)
            band = np.empty((end - top, self.width, self.samples), self.dtype)
            band.view(np.uint8)[...] = self.fill_byte
            covered = np.zeros((end - top, self.width), bool)
            for k, (b, at) in enumerate(parts):
                y, x = b.y - y0, b.x - x0
                ya, yb, xa, xb = max(top, y), min(end, y + b.h), max(0, x), min(self.width, x + b.w)
                if ya >= yb or xa >= xb:
                    continue
                a = self.held.pop(k, None)
                if a is None:
                    a = self._block(b, at)
                band[ya - top: yb - top, xa: xb] = a[ya - y: yb - y, xa - x: xb - x]
                if len(parts) > 1 or (b.w, b.h) != (self.width, self.height):
                    c = covered[ya - top: yb - top, xa: xb]
                    twice += int(np.count_nonzero(c))
                    c[...] = True
                else:
                    covered[...] = True
                if y + b.h > end and sum(v.nbytes for v in self.held.values()) + a.nbytes <= CZI_HELD_BYTES:
                    self.held[k] = a
            blank += int(covered.size - np.count_nonzero(covered))
            yield band
        self.held = {}
        self.lacks[i] = blank
        for key, v in (("pixels_in_no_block", blank), ("pixels_in_several_blocks", twice)):
            if v:
                self.facts[key] = max(v, self.facts.get(key, 0))

    @staticmethod
    def _uncovered(blocks, places) -> list:
        """Those of `places` (x, y, w, h) whose centre lies in none of the blocks."""
        a = np.array([b.place() for b in blocks]).reshape(-1, 4)
        x0, y0, x1, y1 = a[:, 0], a[:, 1], a[:, 0] + a[:, 2], a[:, 1] + a[:, 3]
        return [(x, y, w, h) for x, y, w, h in places
                if not ((x0 <= x + w // 2) & (x + w // 2 < x1) & (y0 <= y + h // 2) & (y + h // 2 < y1)).any()]

    def _other_size(self, i, b, at) -> NotCompared:
        """For a plane that is stored in another size than the file gives it (Zeiss' software enlarges or reduces it). Bio-Formats does
        not: it gives an empty plane when there are too few pixels, else it cuts the stored rows into rows of another length."""
        text = f"{_name(self.zct[i])} has {b.w} x {b.h} pixels in the image and is stored as {b.stored_w} x {b.stored_h}"
        n, wrong = self.width * self.height * self.samples * self.dtype.itemsize, {}
        with contextlib.suppress(Unreadable):
            pixels = self._block(b, at)
            one_value = pixels.min() == pixels.max()
            if not one_value or (pixels[:1, :1].copy().view(np.uint8) != self.fill_byte).any():
                wrong[_plane_sha256(n, self.fill_byte)] = f"{text}: Bio-Formats does not resize it and gives an empty plane"
            if pixels.nbytes >= n and not one_value and (b.stored_w, b.stored_h) != (self.width, self.height):
                wrong[hashlib.sha256(pixels.tobytes()[:n]).hexdigest()] = f"{text}: Bio-Formats does not resize it and cuts its rows wrongly"
        return NotCompared(text, [f"look at the image: {text}, and Bio-Formats is not known to resize it"], wrong)

    def rows(self, i):
        key = self.keys[i]
        parts, resized = self.parts.get(key), self.resized.get(key, ())
        if not parts:
            if resized:
                raise self._other_size(i, *resized[0])
            return None
        lost = self._uncovered([b for b, _ in parts], [b.place() for b, _ in resized]) if resized else []
        if lost:
            raise Disagrees(f"{len(lost)} tile(s) of {_name(self.zct[i])} are stored in another size than they have, and Bio-Formats leaves their "
                            f"place empty, the first at pixel ({lost[0][0] - self.origin[0]}, {lost[0][1] - self.origin[1]})")
        x0, y0 = self._place(parts)
        if (x0, y0) == self.origin:
            w, h = (max(getattr(b, a) + getattr(b, n) for b, _ in parts) - o for a, n, o in (("x", "w", x0), ("y", "h", y0)))
            if w > self.width or h > self.height:
                raise Disagrees(f"the tiles of {_name(self.zct[i])} span {w} x {h} pixels, and Bio-Formats gives an image of {self.width} x "
                                f"{self.height}")
        return self._bands(i, parts, x0, y0)

    def gap(self, i):
        """The places where other planes of the series have a tile and this one has nothing. (Pixels in no tile of any plane are normal
        where the tiles of a mosaic do not fill a rectangle: "pixels_in_no_block".)"""
        if not self.lacks.get(i):
            return ""
        if not hasattr(self, "tiles"):
            self.tiles = {b.place() for v in self.parts.values() for b, _ in v}
        blocks = [b for b, _ in self.parts[self.keys[i]]]
        lost = sorted(self._uncovered(blocks, self.tiles - {b.place() for b in blocks}), key=lambda p: (p[1], p[0]))
        return f"{len(lost)} tile(s) missing, at pixel " + _some(f"({x - self.origin[0]}, {y - self.origin[1]})" for x, y, *_ in lost) if lost else ""

    def _digest(self, i, parts, x0, y0):
        """SHA-256 of plane i, drawn from its blocks `parts` with the pixel (x0, y0) of the slide at its upper left corner."""
        h = hashlib.sha256()
        for band in self._bands(i, parts, x0, y0):
            h.update(np.ascontiguousarray(band).data)
        return h.hexdigest()

    def displaced(self, i, bf_sha256):
        """ZEN can record one channel of a mosaic a few pixels further to the right or below (lmproc.czi_names.moved_planes names it in a WARNING, and
        lmproc.czi_planes refuses the file from a tenth of a tile on). Here the same limit holds, and no pixel may lie outside the image."""
        parts = self.parts.get(self.keys[i], [])
        if self.mixed or len(parts) < 2:
            return ""
        x0, y0 = min(b.x for b, _ in parts), min(b.y for b, _ in parts)
        right, down = x0 - self._place(parts)[0], y0 - self._place(parts)[1]
        if (not (right or down) or right * FEW > min(b.w for b, _ in parts) or down * FEW > min(b.h for b, _ in parts)
                or max(b.x + b.w for b, _ in parts) - x0 > self.width or max(b.y + b.h for b, _ in parts) - y0 > self.height):
            return ""
        facts = dict(self.facts)
        try:
            return f"{right} pixels to the right and {down} down" if self._digest(i, parts, x0, y0) == bf_sha256 else ""
        finally:
            self.facts = facts

    def explain(self, i, bf_sha256):
        def digest(parts, x0, y0):
            return self._digest(i, parts, x0, y0)
        if self.mixed:
            return self.mixed
        parts, facts = self.parts.get(self.keys[i], []), dict(self.facts)
        try:
            if parts:
                x0, y0 = min(b.x for b, _ in parts), min(b.y for b, _ in parts)
                if (x0, y0) != self._place(parts) and digest(parts, x0, y0) == bf_sha256:
                    return (f"Bio-Formats puts {_name(self.zct[i])} at the upper left corner of the image, and the file {x0 - self.origin[0]} pixels to "
                            f"the right and {y0 - self.origin[1]} down")
            if self.parts and self.samples == 3 and any(b.code == 1 for b, _ in parts):
                h = hashlib.sha256()
                for band in self._bands(i, parts, *self._place(parts)):
                    h.update(np.ascontiguousarray(band[..., ::-1]).data)
                if h.hexdigest() == bf_sha256:
                    raise NotCompared("a colour image compressed with JPEG: the two readers give the same pixels with red and blue exchanged, and "
                                      "the file does not say which is right", ["look at the colours: red and blue can be exchanged"])
            if self._under(parts):                                 # one place twice: Bio-Formats takes the first or the last
                firsts = {}
                for b, at in sorted(parts, key=lambda p: (p[0].file, p[0].at)):
                    firsts.setdefault(b.place(), (b, at))
                if digest(list(firsts.values()), *self._place(parts)) == bf_sha256:
                    raise NotCompared(f"the file holds pixels of {_name(self.zct[i])} twice with different values, and Bio-Formats gives the first")
        finally:
            self.facts = facts
        if self.layout["stale"]:
            return (f"the file holds {self.layout['stale']} block(s) that its directory does not list any more (replaced or deleted), and "
                    "Bio-Formats uses them")
        return ""

    def left_out(self):
        return [" ".join(f"{a} {v}" for a, v in zip(CZI_AXES, key) if v or a in "ZCT") + " (as the file counts them)"
                for key in sorted(set(self.parts) - set(self.keys))], []

    def close(self):
        self.held, self.kept = {}, (None, None)
        for f in self.czi:
            f.close()


# ---------------------------------------------------------------------------------------------------------------
# Olympus / Evident cellSens .vsi (tiles read here, decoded by imagecodecs)
# ---------------------------------------------------------------------------------------------------------------
# The pixels lie in _<name>_/stack<number>/frame_t.ets. There is no public description of the format: this code rests on files that were
# examined, as Bio-Formats does; none of its code is used. Little endian:
#   head     64 bytes: "SIS" and a zero, at 12 the number of numbers of a place (int32), at 16 the position of the second head (int64), at 32 that of the table
#            of the tiles (int64), at 40 how many there are (int32)
#   second   "ETS" and a zero, version, data type, samples, colour space, compression, quality, width, height and depth of a tile (int32 each);
#            at 108 the background, one value per sample in the data type; at 148 the order of the samples (1: blue first), at 152 whether
#            there are smaller copies; from version 6 on at 184 the number of the sizes, then the sizes, width and height first
#   table    per tile: int32, the place (column, row, one number per further axis, the level of the copy: 0 is the image), position (int64), length
#            (int32), int32
# Which further axis is Z, time or channel says the .vsi (lmproc.vsi_pixel_size): field 2023 of the axis, 1, 2 and 4.
VSI_DTYPES = {1: "int8", 2: "uint8", 3: "int16", 4: "uint16", 5: "int32", 6: "uint32", 9: "float32", 10: "float64"}
VSI_COMPRESSION = {0: "none", 2: "JPEG", 3: "JPEG 2000", 5: "lossless JPEG", 8: "PNG"}
VSI_DECODERS = {2: "jpeg8_decode", 3: "jpeg2k_decode", 5: "ljpeg_decode", 8: "png_decode"}         # of imagecodecs
VSI_SHARED = {2: CZI_SHARED[1]}
VSI_PAGE_CODECS = {5: "LZW", 7: "JPEG"}                                     # of a page of the .vsi, by its TIFF number: those that zeros_in() judges
VSI_AXES = {1: "Z", 2: "T", 4: "C"}
# grey values that two decoders of JPEG 2000 with loss may differ by, by the bytes of a pixel. Seen with Bio-Formats 9.0.0 and imagecodecs: 1 in the planes of a public
# slide; in 120 made-up tiles 1 for grey, 2 for colour, and 3 for bright tiles of 16 bits that use the whole range (known issue 362)
VSI_ROUNDING = {1: 3, 2: 8}


def loses_by_rounding(data: bytes) -> bool:
    """Whether a JPEG 2000 codestream uses the wavelet of real numbers (9-7, marker COD, transformation 0), for which the standard does not fix the last digit of a
    pixel. The other one (5-3) uses whole numbers, and every decoder must give the same."""
    k = data.find(b"\xff\x52")
    return 0 <= k < len(data) - 13 and data[k + 13] == 0


def ets_layout(path: str) -> dict:
    """The head and the tiles of the image (not of its smaller copies) of an .ets file: {"samples", "dtype", "compression", "tile": (width, height),
    "background": bytes, "blue_first", "size": (width, height) or None, "axes": how many further axes a place has, "tiles": {(further axes): {(column,
    row): (position, length)}}, "twice": the further axes of the places that stand twice,
    "shared": the positions of tiles that have bytes in common with another tile, or are the same bytes, or have some in common with the table, which no public file has}. NotCompared: a head that is not known."""
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        head = f.read(64).ljust(64, b"\0")
        ndim, at = struct.unpack("<iq", head[12:24])
        table, count = struct.unpack("<qi", head[32:44])
        # without a tile the table begins where the file ends (known issue 703)
        if head[:4] != b"SIS\0" or not 2 <= ndim < 32 or not 0 <= at < size or not 0 <= table < size + (count == 0) or not 0 <= count <= size // 28:
            raise NotCompared("the head of the .ets file is not known")
        f.seek(at)
        second = f.read(196).ljust(196, b"\0")
        version, kind, samples, _, compression, _, width, height, depth = struct.unpack("<H2x8i", second[4:40])
        if second[:4] != b"ETS\0" or ndim < 2 + bool(struct.unpack("<i", second[152:156])[0]) or kind not in VSI_DTYPES or not 1 <= samples <= 4 or not (0 < width <= 65536 and 0 < height <= 65536) or depth > 1:
            raise NotCompared(f"the second head of the .ets file is not known (data type {kind}, {samples} samples, tiles of {width} x {height} x {depth})")
        dtype = np.dtype("<" + np.dtype(VSI_DTYPES[kind]).str[1:])
        order, pyramid = struct.unpack("<2i", second[148:156])
        dims, across, down = struct.unpack("<3i", second[184:196])
        f.seek(table)
        row = np.dtype([("a", "<i4"), ("place", "<i4", (ndim,)), ("at", "<i8"), ("n", "<i4"), ("b", "<i4")])
        rows = np.frombuffer(f.read(row.itemsize * count), row, count=count)
    tiles, twice = {}, set()
    parts = sorted([*((at, n) for at, n in zip(rows["at"].tolist(), rows["n"].tolist()) if n), (table, row.itemsize * count)])
    shared = {p[0] for a, b in zip(parts, parts[1:]) if a[0] + a[1] > b[0] for p in (a, b)}
    for place, at, n in zip(rows["place"].tolist(), rows["at"].tolist(), rows["n"].tolist()):
        if pyramid and place[-1] != 0:
            continue
        further = tuple(place[2:-1] if pyramid else place[2:])
        its = tiles.setdefault(further, {})
        if tuple(place[:2]) in its:
            twice.add(further)
        its[tuple(place[:2])] = (at, n)
    return dict(samples=samples, dtype=dtype, compression=compression, tile=(width, height), background=second[108:148], blue_first=order == 1,
                size=(across, down) if version >= 6 and 2 <= dims < 32 and across > 0 and down > 0 else None, axes=ndim - 2 - bool(pyramid), tiles=tiles, twice=twice, shared=shared)


class VsiReader(SecondReader):
    """An image whose pixels lie in an .ets file, tile by tile; or a picture inside the .vsi, which is a TIFF file, page by page (tifffile)."""
    library, loggers, must_have = "imagecodecs", ("tifffile",), "jpeg8_decode"
    needs = "pip install imagecodecs"

    def open(self, pixel_files=(), plane_rows=None):
        """plane_rows(series, z, c, t, first row, rows): pixels as Bio-Formats decodes them, for rounded()."""
        self.page = self.fh = self.tif = None
        self.plane_rows, self.real_numbers = plane_rows, False
        s, files = int(self.info["series"]), list(pixel_files)
        if s < len(files):
            self._image(files[s])
        else:
            self._picture()

    def _image(self, ets):
        from .vsi_pixel_size import further_axes, stack_number
        info, its = self.info, ets_layout(ets)
        self.its, self.size, self.dtype = its, os.path.getsize(ets), its["dtype"].newbyteorder("=")
        name = VSI_COMPRESSION.get(its["compression"])
        self.facts.update(pixel_file=os.path.join(os.path.basename(os.path.dirname(ets)), os.path.basename(ets)), compression=[name or str(its["compression"])])
        if name is None:
            raise NotCompared(f"the compression {its['compression']} of the .ets file is not known")
        if its["compression"] in VSI_SHARED:
            self.facts["codec_shared_with_bioformats"] = [VSI_SHARED[its["compression"]]]
        self.width, self.height, samples = int(info["size_x"]), int(info["size_y"]), int(info.get("rgb_channel_count") or 1)
        if samples != its["samples"]:
            raise NotCompared(f"the file holds {its['samples']} sample(s) per pixel, and Bio-Formats gives {samples}")
        if its["size"] and its["size"] != (self.width, self.height):
            raise Disagrees(f"it has {self.width} x {self.height} pixels, and the .ets file states {its['size'][0]} x {its['size'][1]}")
        tx, ty = its["tile"]
        self.columns, self.lines = -(-self.width // tx), -(-self.height // ty)
        names = {k: VSI_AXES.get(v, str(v)) for k, v in further_axes(self.path, stack_number(ets)).items()}
        used = [k for k in range(its["axes"]) if any(place[k] for place in its["tiles"])]
        unknown = [k for k in used if names.get(k) not in ("Z", "C", "T")]
        if unknown or len({names[k] for k in used}) < len(used):
            raise NotCompared("the .vsi does not say which axis is Z, channel or time: " + ", ".join(f"axis {k + 1} is {names.get(k, 'not named')}" for k in used))
        self.at = {names[k]: k for k in used}
        sizes = {"Z": int(info["size_z"]), "C": int(info["size_c"]) // samples, "T": int(info["size_t"])}
        for a, n in sizes.items():
            there = 1 + max((place[self.at[a]] for place in its["tiles"]), default=0) if a in self.at else 1
            if there != n and its["tiles"]:                      # without any tile, every plane is absent (known issue 703)
                raise NotCompared(f"the file holds {there} plane(s) along {a}, and Bio-Formats gives {n}",
                                  ["look at the image: planes can be missing, or stand at a wrong place"])
        beyond = {(c, r) for tiles in its["tiles"].values() for c, r in tiles if c >= self.columns or r >= self.lines}
        if beyond:                                               # in 1 of 17 public images of version 3
            self.facts["tiles_outside_the_image"] = len(beyond)
        self.fh = open(ets, "rb")
        pixel = its["samples"] * its["dtype"].itemsize
        self.fill = np.frombuffer(its["background"][:pixel], its["dtype"]).astype(self.dtype)
        self.fill_pixel = self.fill.tobytes()    # so Bio-Formats gives a plane without any tile
        self.empty = f"the background that the file states ({', '.join(f'{v:g}' for v in self.fill)})"

    def _picture(self):
        import tifffile
        info = self.info
        self.tif = tifffile.TiffFile(self.path)
        size = int(info["size_y"]), int(info["size_x"]), int(info.get("rgb_channel_count") or 1)
        same = [p for p in self.tif.pages if (int(p.imagelength), int(p.imagewidth), int(p.samplesperpixel)) == size]
        if len(same) != 1 or len(self.zct) != 1:
            raise NotCompared(f"a picture inside the .vsi, and {len(same)} of its pages have {size[1]} x {size[0]} pixels: which one it is, is not known")
        self.page, self.dtype = same[0], np.dtype(same[0].dtype).newbyteorder("=")
        self.facts.update(tiff_page=int(same[0].index) + 1, compression=[str(getattr(same[0].compression, "name", same[0].compression))])

    def _tiles(self, i):
        place = [0] * self.its["axes"]
        for a, v in zip("ZCT", self.zct[i]):
            if a in self.at:
                place[self.at[a]] = v
        if tuple(place) in self.its["twice"]:
            raise NotCompared("a tile stands twice in the table of the .ets file")
        return {k: v for k, v in self.its["tiles"].get(tuple(place), {}).items() if k[0] < self.columns and k[1] < self.lines}

    def rows(self, i):
        if self.page is not None:
            return iter([self._page()])
        return self._bands(self._tiles(i)) if self._tiles(i) else None

    def _page(self):
        """The picture of a page, when its strips stand in the file and no part of them was lost (known issue 365)."""
        page, tables = self.page, self.page.jpegtables or b""
        codec = VSI_PAGE_CODECS.get(int(page.compression))
        for at, n in zip(page.dataoffsets, page.databytecounts):
            if n and not 8 <= at <= self.tif.filehandle.size - n:
                raise Unreadable(f"the picture should stand at byte {at:,} of the .vsi, with {n:,} bytes, and that is not a place for it")
            if n and codec:
                self.tif.filehandle.seek(at)
                data = self.tif.filehandle.read(n)
                lost = "" if codec == "JPEG" and _first_ac_code(tables) == 0 else zeros_in(data, codec)
                if lost:
                    raise Unreadable(f"the picture at byte {at:,} of the .vsi has {lost}")
        return page.asarray()

    def _bands(self, tiles):
        (tx, ty), samples = self.its["tile"], self.its["samples"]
        for r in range(self.lines):
            high = min(ty, self.height - r * ty)
            band = np.empty((high, self.width, samples), self.dtype)
            band[:] = self.fill
            for c in range(self.columns):
                if (c, r) in tiles:
                    wide = min(tx, self.width - c * tx)
                    band[:, c * tx:c * tx + wide] = self._tile(*tiles[c, r])[:high, :wide]
            yield band

    def _tile(self, at, n):
        (tx, ty), samples, kind = self.its["tile"], self.its["samples"], self.its["compression"]
        if at in self.its["shared"]:
            raise Unreadable(f"the tile at byte {at:,} has bytes in common with another one: its position or its length is wrong")
        self.fh.seek(max(at, 0))
        data = self.fh.read(n) if at > 0 else b""
        whole = tx * ty * samples * self.dtype.itemsize
        if len(data) < (whole if kind == 0 else n) or not data:
            raise Unreadable(f"the tile at byte {at:,} has {len(data):,} bytes in the file, and should have {whole if kind == 0 else n:,}")
        if kind == 0:
            a = np.frombuffer(data, self.its["dtype"], tx * ty * samples)
        else:
            import imagecodecs
            lost = zeros_in(data, VSI_COMPRESSION[kind])
            if lost:
                raise Unreadable(f"the tile at byte {at:,} has {lost}")
            self.real_numbers = self.real_numbers or (kind == 3 and loses_by_rounding(data))
            try:
                a = getattr(imagecodecs, VSI_DECODERS[kind])(data)
            except NOT_THE_FILE:
                raise
            except Exception as err:
                raise Unreadable(f"the tile at byte {at:,}: {_said(err)}") from err
            if a.dtype.newbyteorder("=") != self.dtype or a.size != tx * ty * samples:
                raise Unreadable(f"the tile at byte {at:,} is a picture of {a.shape} {a.dtype}")
        a = a.reshape(ty, tx, samples)
        return a[:, :, ::-1] if kind == 0 and samples == 3 and self.its["blue_first"] else a

    def gap(self, i):
        if self.page is not None:
            return ""
        lacks = self.columns * self.lines - len(self._tiles(i))
        return f"{lacks:,} of {self.columns * self.lines:,} tiles missing" if lacks else ""

    def rounded(self, i):
        if self.page is not None or not self.real_numbers or self.plane_rows is None:
            return ""
        first, most, limit = 0, 0, VSI_ROUNDING.get(self.dtype.itemsize, 0)
        for band in self.rows(i):
            other = np.asarray(self.plane_rows(self.info["series"], *self.zct[i], first, len(band))).reshape(band.shape)
            most = max(most, int(np.abs(other.astype(np.int64) - band.astype(np.int64)).max()))
            if most > limit:
                return ""
            first += len(band)
        self.facts["largest_difference_by_rounding"] = max(most, self.facts.get("largest_difference_by_rounding", 0))
        return (f"JPEG 2000 with loss: the two decoders round differently, by at most {limit} grey values. Every tile stands at its place, and only the "
                "last digits of the pixels rest on Bio-Formats alone")

    def close(self):
        for f in (self.fh, self.tif):
            if f is not None:
                f.close()


# file extension -> reader
# ---------------------------------------------------------------------------------------------------------------
# A TIFF file under the name of another format (tifffile)
# ---------------------------------------------------------------------------------------------------------------
# ImageJ keeps the name of the file that it opened when it saves an image as TIFF, so some files with the ending .nd2 are TIFF files (known issue 440).
# Bio-Formats goes by the first bytes. Its planes are the directories of the file, one behind the other, and so they are paired. Nothing is shared with Bio-Formats.
def is_tiff(path: str) -> bool:
    """Whether the first bytes of a file are those of a TIFF file."""
    try:
        with open(path, "rb") as fh:
            return fh.read(4) in (b"II*\0", b"MM\0*", b"II+\0", b"MM\0+")
    except OSError:
        return False


def tiff_directories(path: str) -> int:
    """The number of directories of a TIFF file (classic or BigTIFF), counted from one to the next. NotCompared when the file names one that is not in it as a whole:
    tifffile and Bio-Formats both end their list there without an error, so that a file that was cut looks like a shorter one."""
    size, seen = os.path.getsize(path), set()
    with open(path, "rb") as fh:
        head = fh.read(16)
        order, big = "<" if head[:2] == b"II" else ">", 43 in head[2:4]
        place, count, entry = ("Q", "Q", 20) if big else ("I", "H", 12)
        wide, short = struct.calcsize(order + place), struct.calcsize(order + count)
        start = 8 if big else 4
        at = struct.unpack(order + place, head[start:start + wide])[0] if len(head) >= start + wide else size
        while at:
            if at in seen:
                raise NotCompared("the TIFF directories of the file form a loop", ["get the original file again"])
            seen.add(at)
            fh.seek(at)
            raw = fh.read(short)
            entries = struct.unpack(order + count, raw)[0] if len(raw) == short else 0
            after = at + short + entries * entry
            fh.seek(min(after, size))
            raw = fh.read(wide)
            if not entries or len(raw) < wide:
                raise NotCompared(f"the file is cut or damaged: TIFF directory {len(seen) - 1} should stand at byte {at:,}, and the file has {size:,} bytes. The planes from "
                                  "there on are missing, and no reader says so", ["copy the file again from the microscope or the archive"])
            at = struct.unpack(order + place, raw)[0]
    return len(seen)


class TiffReader(SecondReader):
    library, needs = "tifffile", "pip install tifffile"

    def open(self, n_series=None):
        import tifffile
        self.size = os.path.getsize(self.path)
        self.tf = tifffile.TiffFile(self.path)
        pages, info, whole = self.tf.pages, self.info, tiff_directories(self.path)
        first, n, samples = pages[0], len(pages), int(info.get("rgb_channel_count") or 1)
        self.facts.update(file_is="a TIFF file under the name of another format")
        if whole != n:
            raise NotCompared(f"the file has {whole} TIFF directories, and tifffile gives {n}")
        if int(info["series"]) or (n_series or 1) != 1 or n != len(self.zct):
            raise NotCompared(f"the file is a TIFF file with {n} directories, and Bio-Formats gives {n_series or 1} image(s), this one with {len(self.zct)} plane(s)")
        for k in range(n):
            p = pages[k]
            if (int(p.imagewidth), int(p.imagelength), int(p.samplesperpixel), p.dtype) != (int(info["size_x"]), int(info["size_y"]), samples, first.dtype):
                raise NotCompared(f"TIFF directory {k} has {p.imagewidth} x {p.imagelength} pixels with {p.samplesperpixel} sample(s) of {p.dtype}, and Bio-Formats "
                                  f"gives {info['size_x']} x {info['size_y']} with {samples}", ["look at the image: the file holds pictures of several sizes or kinds"])
            if int(p.photometric) not in (1, 2, 3) or samples > 1 and int(p.planarconfig) != 1:
                raise NotCompared(f"TIFF directory {k} has the photometric interpretation {int(p.photometric)} and the planar configuration {int(p.planarconfig)}, "
                                  "for which the two readers have different rules")
        stated = {k: int(v) for k, v in (self.tf.imagej_metadata or {}).items() if k in ("channels", "slices", "frames")} if samples == 1 else {}
        given = dict(channels=int(info["size_c"]), slices=int(info["size_z"]), frames=int(info["size_t"]))
        if len(stated) and any(given[k] != v for k, v in stated.items()):
            raise NotCompared(f"ImageJ wrote {stated} into the file, and Bio-Formats gives {given}", ["look at the numbers of channels, Z and T"])
        self.dtype = np.dtype(first.dtype).newbyteorder("=")

    def rows(self, i):
        p = self.tf.pages[i]
        strips = list(zip(p.dataoffsets, p.databytecounts))
        if not strips or any(at <= 0 or k <= 0 or at + k > self.size for at, k in strips):
            raise Unreadable(f"the file ends before the end of the pixels of TIFF directory {i}, or gives no position for them")
        with _messages_of(self.library) as said:                   # some versions fill up what is cut, with a message only
            try:
                a = p.asarray()
            except NOT_THE_FILE:
                raise
            except Exception as err:
                raise Unreadable(f"TIFF directory {i}: {_said(err)}") from err
        if said.texts:
            raise Unreadable(f"TIFF directory {i}: {said.texts[-1]}")
        return [a.astype(self.dtype, copy=False)]

    def close(self):
        self.tf.close()


READERS = {".czi": CziReader, ".lsm": LsmReader, ".oib": OifReader, ".oif": OifReader, ".oir": OirReader, ".vsi": VsiReader}


def how_to_install(library: str) -> str:
    """How to get a package that reads a format a second time, when it is missing, too old or cannot be loaded; "" when it can be
    used."""
    reader = next(r for r in READERS.values() if r.library == library)
    with contextlib.suppress(Exception):
        if hasattr(importlib.import_module(library), reader.must_have):
            return ""
    return reader.needs


def source_facts(src, ext: str) -> dict:
    """What a reader needs to know of the source as Bio-Formats has it open (src: an open lmproc.bf.Source), as keywords for
    second_decode: for an .oir the identifiers of the channels, for a .czi the files that Bio-Formats put together, the number of
    its series without attached pictures, the numbers of these, and whether a series has smaller copies."""
    if ext.lower() not in (".oir", ".czi", ".vsi"):
        return {}
    if ext.lower() == ".vsi":
        from .vsi_pixel_size import pixel_files_of_series
        return {"pixel_files": pixel_files_of_series(src),
                "plane_rows": lambda s, z, c, t, first, n: src.read_plane(s, src.plane_index(s, z, c, t), 0, first, None, n)}
    if ext.lower() == ".oir":
        return {"channel_ids": oir_channel_ids(src.global_metadata(), src.series_info(0)["ome_channel_names"])}
    r, thumbnails, pyramid = src.reader, [], False
    for s in range(int(src.series_count)):
        r.setSeries(s)
        if r.isThumbnailSeries():
            thumbnails.append(s)
        pyramid = pyramid or int(r.getResolutionCount()) > 1
    return {"used_files": src.used_files(), "n_series": int(src.series_count) - len(thumbnails), "thumbnails": thumbnails,
            "pyramid": pyramid}
