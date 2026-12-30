# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
lmproc/source_change.py -- a source file that is changed or replaced between two steps (since 1.4.1).

Purpose
    The steps can run at different times. Names, channels, dates and output names of an image come from the catalogue, its pixels from
    the source file at the time of `convert`, and PNGs, figures and reports from what `convert` wrote. When a source file is changed in
    between (images added to a .lif, or a file replaced under its name), these do not belong together any more. Up to 1.4.0 nothing asked for it.

What is asked
    while `convert` reads a file    Is it the file of the SHA-256 in the record from the first byte to the last (Unchanged; since 1.5.0)? If not, the image that
                                    is being read and those after it fail: their pixels can come from two states of the file.
    before `convert` opens a file   Does it still have the size and the time of change that `catalog` saw (stamp, column source_stamp of
                                    catalog_series.csv)? And has the image the name and the size that the catalogue gives (other_image)?
                                    If not, its images fail: `catalog` has to run first.
    before the steps after it       Is it still the file that was converted, by the SHA-256 in the conversion record (replaced_sources)? If
                                    not, the images count as not converted (RECORD_OF_ANOTHER_SOURCE) until `convert` has run. This also finds
                                    a file of the same relative path in another source folder.
    A file that is not there now cannot be compared; what was made of it stays in use.

Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import os

REPLACED = "source_replaced"          # column that replaced_sources gives the rows; read by convert.names_another_series
AT_REST = "Wait until nothing writes to it (a copy that still runs?), then run catalog and convert again"
RUN_CATALOG = "Its names, channels and dates in the catalogue can be those of the earlier file: run catalog, then this step again"


def stamp(path: str) -> str:
    """"<bytes>@<time of change in ns>" of a source file; for a .vsi or .oif also "+<files>:<bytes>@<latest time>" of its folder of pixel
    files, and for an .oir of the files in which it goes on (since 1.4.2; "+0:0@0" when there are none, so that a stamp of 1.4.1, which
    did not look at them, can be told from it). "" when it cannot be read."""
    from .complete import oir_parts
    def one(p):
        st = os.stat(p)
        return st.st_size, st.st_mtime_ns
    try:
        size, time = one(path)
        text, stem = f"{size}@{time}", os.path.splitext(path)[0]
        folder = {".vsi": os.path.join(os.path.dirname(path), f"_{os.path.basename(stem)}_"), ".oif": path + ".files"}.get(
            os.path.splitext(path)[1].lower(), "")
        further = path.lower().endswith(".oir")
        if further or folder and os.path.isdir(folder):
            all_ = [one(p) for p in oir_parts(path)] if further else [one(os.path.join(d, f)) for d, _, names in os.walk(folder) for f in names]
            text += f"+{len(all_)}:{sum(s for s, _ in all_)}@{max((t for _, t in all_), default=0)}"
        return text
    except OSError:
        return ""


class SourceChanged(RuntimeError):
    """A source file is not the same from its opening to the last reading of an image."""


class Unchanged:
    """Whether the files of a source are still those whose SHA-256 goes into the conversion records, while `convert` reads them (KNOWN_ISSUES 270).

    Made BEFORE the source is opened, so that what the reader takes from the head of the file belongs to the same state. hashed(path, sha256)
    is told each file and its SHA-256; check() raises SourceChanged. The size and the time of a file are looked at each time, which costs
    nothing. Only when one of them is another, the file is read once more: with the same SHA-256 it is the same file, and some network drives give a new
    time to a file that nobody wrote."""

    def __init__(self, path: str, sha256_of):
        self.path, self.sha256_of = path, sha256_of          # sha256_of(path) reads the file now
        self.at_opening = stamp(path)
        self.files = {}                                      # {path: [size and time, SHA-256]}

    @staticmethod
    def _state(path):
        st = os.stat(path)
        return st.st_size, st.st_mtime_ns

    def about_to_hash(self, path: str) -> None:
        """Before the SHA-256 of the file is asked for: a change during that reading shows afterwards."""
        self.files[path] = [self._state(path), None]

    def hashed(self, path: str, sha256: str) -> None:
        self.files[path][1] = sha256

    def opened(self) -> None:
        """After the opening and all SHA-256: the reader and the SHA-256 have seen the same file."""
        if stamp(self.path) != self.at_opening:
            raise SourceChanged(f"the source file {self.path} changed while it was converted: its size or time is another one than when it was opened. {AT_REST}")

    def check(self) -> None:
        for path, (state, sha256) in self.files.items():
            try:
                now = self._state(path)
                if now == state:
                    continue
                same = self.sha256_of(path) == sha256 and self._state(path) == now
            except OSError as e:
                raise SourceChanged(f"the source file {path} changed while it was converted: it cannot be read any more ({e.strerror or e}). {AT_REST}") from e
            if not same:
                raise SourceChanged(f"the source file {path} changed while it was converted ({state[0]} bytes before, {now[0]} now, another content). {AT_REST}")
            self.files[path][0] = now


def changed_since_catalog(path: str, then) -> str:
    """Why the source file is not the one that `catalog` read, or "". then: its stamp in the catalogue (none: written by 1.4.0 or earlier).

    The time counts to 2 seconds, and a difference of one hour is none: that is what some disks and network folders give, and FAT disks when the
    clock is changed for summer."""
    now = stamp(path)
    if not isinstance(then, str) or "@" not in then or not now or now == then:
        return ""

    def parts(text):
        return [[int(n) for n in x.replace("@", ":").split(":")] for x in text.split("+")]
    try:
        a, b = parts(then), parts(now)
    except ValueError:
        return ""
    if path.lower().endswith(".oir") and len(a) == 1:      # a catalogue of 1.4.1: it says nothing of the further files
        b = b[:1]
    if [x[:-1] for x in a] == [x[:-1] for x in b] and all(min(abs(abs(x[-1] - y[-1]) - h * 10 ** 9) for h in (0, 3600)) <= 2 * 10 ** 9
                                                         for x, y in zip(a, b)):
        return ""
    return f"the source file was changed after the step catalog read it. {RUN_CATALOG}"


def other_image(info: dict, row: dict) -> str:
    """Why the image that the file has now under this number is not the image of the catalogue row, by its name and its size, or ""."""
    try:
        now, then = [[int(x[f"size_{a}"]) for a in "xyzct"] for x in (info, row)]
    except (KeyError, TypeError, ValueError):      # a row without sizes
        now = then = None
    a, b = [x.get("name").strip() if isinstance(x.get("name"), str) else "" for x in (info, row)]
    if now == then and (a == b or not a or not b):
        return ""
    def words(name, size):
        return f"{name!r}" + (f" with X, Y, Z, C, T of {' x '.join(map(str, size))}" if size else "")
    return (f"image {row.get('series')} of the source file is {words(a, now)} now, and {words(b, then)} in the catalogue. {RUN_CATALOG}")


def replaced_sources(rows: list, work_dir: str, log=print, usable: bool | None = None, read: dict | None = None, refused: list | None = None,
                     said=frozenset(), incomplete: list | None = None) -> dict:
    """{(out_folder, out_base): why} for the converted series of `rows` whose source file is not the file that was converted.

    The SHA-256 of a file comes from source_hashes.csv while its size and time are the same. Any other file is read once, and added there.
    usable: what check_hash_table said about that table when `convert` ran in this same run. It must not be asked again: the rows that `convert`
    has just added are not in the last manifest, and would be taken for those of a run that was stopped.
    read, refused: the hashes that `convert` holds in this same run, {(path, bytes, time): SHA-256}, and the tables that took no row then (keep_hash_row):
    no file is read a second time, and no table named a second time.
    said: the (out_folder, out_base) that `convert` has gone through in this run: it has named those whose source file cannot be read. The others are named here,
    for example those that --match left out.
    A source file that is incomplete now (lmproc.complete) replaces nothing: `convert` keeps the image that was made of the whole file. A WARNING
    names these images (known issue 280), and `incomplete` takes their names, <out_folder>/<out_base>."""
    from . import complete
    from .convert import SOURCE_NOT_READ, file_sha256, recorded_sources, source_state
    from .dedupe import check_hash_table, hash_rows, keep_hash_row
    table = os.path.join(work_dir, "source_hashes.csv")
    if usable is None:
        usable = check_hash_table(table, log)
    have = {**(hash_rows(table, ("mtime", float), log) if usable else {}), **(read or {})}
    to_read, refused, not_read = {}, [] if refused is None else refused, {}
    for r in rows:
        for path, (was, _) in recorded_sources(r).items():
            try:
                st = os.stat(path)
            except OSError:
                continue
            if not {(p, st.st_size, st.st_mtime) for p in (path, was)} & have.keys():
                to_read[path] = st.st_size
    if to_read:
        log(f"{len(to_read)} source file(s) ({sum(to_read.values()) / 1e9:.1f} GB) are read once, to see whether they are still the files that were "
            "converted: their path, size or time is another one than then")

    def digest(path):
        st = os.stat(path)
        key = (path, st.st_size, st.st_mtime)
        if key not in have:
            have[key] = file_sha256(path)
            if usable:
                keep_hash_row(table, dict(path=path, bytes=st.st_size, mtime=st.st_mtime, sha256=have[key]), log, refused)
        return have[key]
    found, cut, kept = {}, {}, []
    for r in rows:
        state, why = source_state(r, lambda *key: have.get(key), digest)
        if state == "changed":
            path = r["path"]
            if path not in cut:
                try:
                    cut[path] = complete.check(path)["outcome"] == complete.INCOMPLETE
                except OSError:
                    cut[path] = False
            if not cut[path]:
                found[str(r["out_folder"]), str(r["out_base"])] = why
            else:
                kept.append(f"{r['out_folder']}/{r['out_base']}")
        elif why.startswith(SOURCE_NOT_READ) and (str(r["out_folder"]), str(r["out_base"])) not in said:
            not_read.setdefault(why, []).append(f"{r['out_folder']}/{r['out_base']}")
    for why, names in not_read.items():
        log(not_compared_line(why, names))
    if incomplete is not None:
        incomplete += kept
    if kept:
        log(f"WARNING: the source file of {len(kept)} image(s) is another file now, and an incomplete one. The image of the earlier conversion is used: "
            + ", ".join(kept[:20]) + (f", and {len(kept) - 20} more" if len(kept) > 20 else ""))
    return found


def not_compared_line(why: str, names: list) -> str:
    """The line on images that are taken as done although their source file is there and cannot be read."""
    return (f"WARNING {why}. Whether it is still the file that was converted is not known: {len(names)} image(s) that an earlier run made of it are taken as "
            "they are. When the file can be read again, run the same steps once more: " + ", ".join(names[:20]) + (f", and {len(names) - 20} more" if len(names) > 20 else ""))


def mark(table, found: dict):
    """The catalogue table with the column REPLACED: why the source of a series is another file now (found: replaced_sources), else ""."""
    if not found or "out_folder" not in table.columns:
        return table
    return table.assign(**{REPLACED: [found.get((str(f), str(b)), "") for f, b in zip(table.out_folder, table.out_base)]})
