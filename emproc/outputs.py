# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
emproc.outputs -- what both arms do with the outputs of a run that did not finish, or of an earlier run (since 1.5).

Purpose
    A step that is stopped, or that ends with an error, leaves tables that are missing, cut short or of an earlier run. The mark
    says so to the steps that read them. It is <folder of the step>/_unfinished/<name>.txt: a folder of this name is in no
    manifest, and `python -m improc verify` does not take it for an output (improc.provenance.SKIP_DIRS).
Functions
    begin(folder, name)      write the mark, before the first table
    finish(folder, name)     take it away, after the last table
    unfinished(folder, name) True while it is there
    hold(places)             keep a second run out of the same outputs while this one works; release(held) ends it
    move_aside(path)         move a file of an earlier run to _superseded/ of its folder (from emproc.vem.steps, 1.4.1)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import contextlib
import datetime
import errno
import os
import time
import uuid
from pathlib import Path

from improc import provenance as _prov
from improc.provenance import NOTES_DIR, again


def _mark(folder, name: str) -> Path:
    return Path(folder) / NOTES_DIR / f"{name}.txt"


def begin(folder, name: str) -> None:
    """Write the mark; an OSError goes on to the caller, whose step then fails."""
    mark = _mark(folder, name)
    mark.parent.mkdir(parents=True, exist_ok=True)
    mark.write_text(f"The step {name} has not finished: its tables in this folder can be missing, cut short or of an earlier run. "
                    "Run it again.\n", encoding="utf-8")


def finish(folder, name: str) -> None:
    """Take the mark away, and the folders that then hold nothing (a step that compared nothing makes no folder)."""
    mark = _mark(folder, name)
    again(lambda: mark.unlink(missing_ok=True))
    with contextlib.suppress(OSError):              # not empty
        mark.parent.rmdir()
        Path(folder).rmdir()


def unfinished(folder, name: str) -> bool:
    """True when the last run of the step did not finish."""
    return _mark(folder, name).is_file()


class InUse(Exception):
    """Another run is writing to the same outputs."""


NO_LOCKS = {getattr(errno, name) for name in ("ENOLCK", "ENOSYS", "ENOTSUP", "EOPNOTSUPP") if hasattr(errno, name)}


def _lock(fh) -> None:
    """Lock an open file without waiting. The operating system takes the lock away when the process ends, however it ends, so a run that was killed
    blocks nobody. BlockingIOError: another process holds it; any other OSError: this drive has no locks."""
    if os.name == "nt":
        import msvcrt
        try:
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as err:
            if err.errno in (errno.EACCES, errno.EDEADLK, getattr(errno, "EDEADLOCK", errno.EDEADLK)):
                raise BlockingIOError(err.errno, "locked") from err
            raise
    else:
        import fcntl
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


def hold(places) -> list:
    """Lock <folder>/_unfinished/<name>.lock for each (folder, name). Raises InUse, with nothing held, when another run has one of them. A place that
    cannot be locked, because the drive has no locks or cannot be written, is named and passed over: the run is then not protected."""
    held = []
    for folder, name in places:
        path = Path(folder) / NOTES_DIR / f"{name}.lock"
        made = not Path(folder).exists()                 # only then release() takes it away again
        for attempt in range(100):
            fh = None
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                fh = open(path, "a+b")
                _lock(fh)
                same = os.path.exists(path) and os.path.samestat(os.fstat(fh.fileno()), os.stat(path))
            except BlockingIOError:
                fh.close()
                release(held)
                raise InUse(f"another run is writing to {folder} at this moment: wait until it has ended, or give another work_dir. Two runs at once "
                            "would mix their tables and pictures. Nothing was started") from None
            except OSError as err:
                if fh:
                    fh.close()
                # A run that ends at this moment takes the folder away (FileNotFoundError, FileExistsError: between two looks at it; PermissionError: Windows;
                # another error on macOS). Only a drive that says that it has no locks is not asked again.
                if err.errno not in NO_LOCKS and attempt < 99:
                    time.sleep(0.01)
                    continue
                print(f"NOTE: {folder} cannot be locked ({err}): do not start a second run into the same work_dir before this one has ended")
                break
            if same:
                held.append((path, fh, made))
                break
            fh.close()                                   # the run that held it has deleted it: once more
        else:
            print(f"NOTE: {folder} could not be locked: do not start a second run into the same work_dir before this one has ended")
    return held


def release(held: list) -> None:
    """End hold(): delete the lock files, and the folders that hold() made if they hold nothing."""
    while held:
        path, fh, made = held.pop()
        if os.name == "nt":                              # an open file cannot be deleted there
            fh.close()
        with contextlib.suppress(OSError):
            path.unlink()
        fh.close()
        with contextlib.suppress(OSError):               # not empty
            path.parent.rmdir()
            if made:
                path.parent.parent.rmdir()


def move_aside(path) -> str:
    """Move an output of an earlier run to _superseded/ of its folder, so that it does not stay beside a run that makes none. Nothing is
    deleted. Returns its new name, or '' when there was none; an OSError (the file is open in another program) goes on to the caller."""
    path = Path(path)
    if not path.exists():
        return ""
    aside = path.parent / "_superseded" / f"{datetime.datetime.now(datetime.timezone.utc):%Y%m%dT%H%M%SZ}__{path.name}"
    if aside.exists():                               # twice in one second
        aside = aside.with_name(aside.name.replace("__", f"_{uuid.uuid4().hex[:6]}__", 1))
    aside.parent.mkdir(exist_ok=True)
    again(lambda: os.replace(path, aside))
    _prov.note_moved(path, aside)
    return f"_superseded/{aside.name}"


def printable(path) -> str:
    """The path with the bytes of a name that is not UTF-8 written as \\udcNN, so that it can be printed and put into a table."""
    return str(path).encode("utf-8", "backslashreplace").decode("utf-8")


def file_key(path: str, st) -> str:
    """The same text for every path that leads to one file: roots that lie inside each other, a link to the file, a hard link. Such paths are no
    copies: they hold the same bytes on the same drive, so a damaged file is damaged under all of them (since 1.5). A file system that numbers no files gives 0; then the resolved path decides."""
    return f"{st.st_dev}:{st.st_ino}" if st.st_ino else os.path.normcase(os.path.realpath(path))
