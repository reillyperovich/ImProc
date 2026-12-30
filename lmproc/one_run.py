# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""Keeps a second run out of a work_dir while a run writes there (known issue 367).

Up to 1.4.2 two runs with one work_dir wrote the same tables: the last one won, the reports of the first held the images of the second, and both ended with
exit code 0.

    held = hold(work_dir)     lock <work_dir>/_unfinished/lmproc.lock. Raises InUse when another run holds it. A drive without locks, or a folder that cannot
                              be made, gives an empty list and a NOTE: such a run is not protected.
    release(held)             end it: the lock file is deleted, and `_unfinished` when nothing else is in it

The lock belongs to the operating system: it ends with the process, however that ends, so a run that was killed blocks nobody. Two runs with a work_dir and a
config_dir of their own can write into one output_root at the same time when no two of their files get the same output name: a run knows only the names of its
own catalogue (known issue 462).

Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import contextlib
import errno
import os
import sys
import time

from improc.provenance import NOTES_DIR

from .naming import lp


class InUse(Exception):
    """Another run is writing to the same work_dir."""


NO_LOCKS = {getattr(errno, name) for name in ("ENOLCK", "ENOSYS", "ENOTSUP", "EOPNOTSUPP") if hasattr(errno, name)}


def _lock(fh) -> None:
    """Lock an open file without waiting. BlockingIOError: another process holds it; any other OSError: the drive has no locks."""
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


def hold(work_dir: str) -> list:
    path = lp(os.path.join(work_dir, NOTES_DIR, "lmproc.lock"))
    why = "it was deleted at each attempt"
    for attempt in range(100):                               # one second at most
        if attempt:
            time.sleep(0.01)
        fh = None
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            fh = open(path, "a+b")
            _lock(fh)
            if os.path.samestat(os.fstat(fh.fileno()), os.stat(path)):
                return [(path, fh)]
            fh.close()                                       # the run that held it has deleted it: once more
        except BlockingIOError:
            fh.close()
            raise InUse(f"another run is writing to work_dir {work_dir} at this moment. Two runs at once would mix their tables. Wait until it has ended, or give "
                        "this one a work_dir and a config_dir of its own. Nothing was run") from None
        except OSError as err:
            why = err
            if fh:
                fh.close()
            # Another run deletes the file and the folder when it ends. Between two steps of the lines above this gives FileNotFoundError, FileExistsError
            # (makedirs), PermissionError on Windows, and another error on macOS: once more. Only a drive that says that it has no locks is not asked again.
            if err.errno in NO_LOCKS:
                break
    print(f"lmproc: NOTE: work_dir {work_dir} cannot be locked ({why}): do not start a second run with it before this one has ended", file=sys.stderr)
    return []


def release(held: list) -> None:
    while held:
        path, fh = held.pop()
        if os.name == "nt":                                  # an open file cannot be deleted there
            fh.close()
        with contextlib.suppress(OSError):
            os.unlink(path)
        fh.close()
        with contextlib.suppress(OSError):                   # not empty
            os.rmdir(os.path.dirname(path))
