# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
emproc.vem.steps.versions -- list every saved version of a Dragonfly session found on disk.

Purpose
    A segmentation usually exists as many dated working copies spread over several folders.
    This step lists the distinct versions (same file name, byte size and, since 1.5, the same index and end of the file = one version), where
    their copies are, and the container magic and format number in each file header, so that
    later steps can choose which versions to decode. File contents beyond the first 12 bytes
    are not read, except where two files have the same name and size: then 64 KiB at the index and at the end of each.

Inputs (configuration section `versions`)
    roots            list of folders to walk (read-only). A root that is not a readable directory
                     makes the step return 1; folders below a root that cannot be read are listed
                     in versions_errors.csv and do not fail this step (the step `inventory`
                     fails on them)
    name_contains    substring (case-insensitive) that a session file name must contain;
                     only files ending in ".ORSSession" are considered
    backup_marker    optional; folders whose path contains this text are counted as backup
                     copies (columns copies_outside_backup, only_in_backup)
    damaged_marker   optional; folders whose path contains this text are flagged in the column
                     in_corrupt_folder
Outputs (<work_dir>/versions/)
    session_history.csv   one row per distinct version, oldest first: name, GiB, modified
                          (earliest modification time among the copies), copies,
                          copies_outside_backup, only_in_backup, in_corrupt_folder, magic,
                          format, read_from. The copies are files, not paths (since 1.5): a file that two roots hold, or that a
                          link leads to, is one copy, in the backup when it lies there itself and not only a link to it
    versions_errors.csv   one row per root or folder that could not be walked: path, error
                          (the OS message); written on every run, empty when nothing failed. Since 1.4.1
                          also a link to a folder outside the roots, which is not followed, and a session file that cannot
                          be read (a link whose target is gone); a WARNING gives their number
Notes
    "modified" is the file-system time and can be the time of a copy, not of the last save.
    Header layout: see emproc.vem.caifz.read_caifz_index. A magic other than CAIFZ, ORSZ and ORSD means the
    reader (step `session_read`) cannot open that version; for ORSZ and ORSD the column format holds no version number. The header is read from a copy outside the
    backup folders when one exists.
How to run
    python -m emproc.vem --config <yaml> --steps versions
Runtime: scales with the number of files under the roots (metadata plus 12 bytes per session).
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import datetime as dt
import hashlib
import os

import pandas as pd

from emproc.vem.caifz import describe_magic
from emproc.vem.steps.inventory import file_key, left_out_link, printable

HISTORY_COLUMNS = ["name", "GiB", "modified", "copies", "copies_outside_backup", "only_in_backup",
                   "in_corrupt_folder", "magic", "format", "read_from"]


def read_header(path: str) -> tuple[str, str]:
    """Return (magic, format) from the first 12 bytes.

    The magic is "CAIFZ" (5 bytes), "ORSZ" or "ORSD" (4 bytes; the fifth byte of such a file is data, not
    part of the magic, and it holds no format number); any other start is shown with non-printable bytes as \\xNN."""
    try:
        with open(path, "rb") as fh:
            h = fh.read(12)
    except OSError as e:
        return "UNREADABLE", type(e).__name__
    if h[:5] == b"CAIFZ" or h[:4] in (b"ORSZ", b"ORSD"):
        magic = h[:5].decode("ascii") if h[:5] == b"CAIFZ" else h[:4].decode("ascii")
    else:
        magic = describe_magic(h[:5].split(b"\0")[0])
    ver = h[5:12].lstrip(b"\0") if magic == "CAIFZ" else h[8:12]
    return magic, ver.decode("ascii") if ver.isdigit() else "0x" + ver.hex()


def index_and_end(path: str) -> str:
    """SHA-256 of 64 KiB at the start of the file, at the start of its object index (which holds the time of saving) and at its end. Two sessions that
    were saved at different times differ here even when they have the same number of bytes; so does a copy that was stopped (zeros at its end)."""
    block, digest = 1 << 16, hashlib.sha256()
    try:
        with open(path, "rb") as fh:
            head = fh.read(block)
            size = fh.seek(0, os.SEEK_END)
            older = head[:4] in (b"ORSZ", b"ORSD")           # their index is at the end of the file; that of CAIFZ follows the header
            for at in (0, min(int.from_bytes(head[4:12], "little"), size) if older else 0, max(0, size - block)):
                fh.seek(at)
                digest.update(fh.read(block))
    except OSError as e:
        return f"unreadable: {type(e).__name__}"
    return digest.hexdigest()


def run(cfg) -> int:
    """Write session_history.csv and versions_errors.csv. Returns 1 if a configured root cannot be walked, else 0."""
    key = cfg.require("versions", "name_contains").lower()
    backup = cfg.get("versions", "backup_marker")
    damaged = cfg.get("versions", "damaged_marker")
    rows, errors, bad_roots = [], [], []
    roots = cfg.require("versions", "roots")
    for root in roots:
        if not os.path.isdir(root):
            errors.append((root, "root is not a readable directory"))
            bad_roots.append(root)
            continue
        # onerror records unreadable folders instead of dropping them; one that is the root itself fails the step
        def on_error(e, root=root):
            errors.append((str(e.filename), str(e)))
            if os.path.normcase(os.path.abspath(str(e.filename))) == os.path.normcase(os.path.abspath(root)):
                bad_roots.append(root)
        for dirpath, dirs, files in os.walk(root, onerror=on_error):
            for name in dirs:                               # up to 1.4.0 such a folder was passed over without a word
                if left_out_link(os.path.join(dirpath, name), roots):
                    errors.append((os.path.join(dirpath, name), "link to a folder: not followed; name the folder itself in "
                                                                "versions.roots"))
            for name in files:
                if name.lower().endswith(".orssession") and key in name.lower():
                    full = os.path.join(dirpath, name)
                    if printable(full) != full:             # up to 1.4.0 one such name stopped the step
                        errors.append((full, "the name is not UTF-8 text, so no table can hold it: rename it"))
                        continue
                    try:
                        st = os.stat(full)
                    except OSError as e:                    # a link whose target is gone ended the step up to 1.4.0
                        errors.append((full, str(e)))
                        continue
                    rows.append(dict(path=full, key=file_key(full, st), numbered=bool(st.st_ino), link=os.path.islink(full), name=name, bytes=st.st_size,
                                     modified=dt.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
                                     in_backup=bool(backup) and backup in dirpath,
                                     in_corrupt=bool(damaged) and damaged in dirpath))
    files = pd.DataFrame(rows, columns=["path", "key", "numbered", "link", "name", "bytes", "modified", "in_backup", "in_corrupt"])
    out_rows = []
    # Same name and size: also the same index and end? Read only where two files could be copies of each other (since 1.5).
    files["content"] = ""
    for (name, size), g in files.groupby(["name", "bytes"]):
        if g.key.nunique() > 1:
            paths = dict(g.drop_duplicates("key")[["key", "path"]].itertuples(index=False))
            of_file = {k: index_and_end(p) for k, p in paths.items()}
            read = {k: c for k, c in of_file.items() if not c.startswith("unreadable")}
            of_file.update({k: f"{c} {k}" for k, c in of_file.items() if k not in read})       # a file of its own: never called a copy (known issue 540)
            files.loc[g.index, "content"] = g.key.map(of_file)
            if len(read) < len(of_file):
                print(f"WARNING: {len(of_file) - len(read)} of {len(of_file)} files named {name!r} with {size} bytes could not be read, so it is not known whether they are "
                      "copies: each has a row of its own")
            if len(set(read.values())) > 1:
                print(f"WARNING: {len(read)} files are named {name!r} and have {size} bytes, but they are {len(set(read.values()))} different versions (their indexes "
                      "or their ends differ): each has a row of its own")
    itself = set(files.key[~files.link.astype(bool)])
    listed = files[~(files.link.astype(bool) & files.key.isin(itself))]       # a link with another name is no further version of the file that is listed, too
    shown = listed[listed.link.astype(bool)].drop_duplicates("key").index      # links alone, of several names, to one file outside the roots: one version
    listed = listed[~listed.link.astype(bool) | listed.index.isin(shown)]
    for (name, size, _content), g in listed.groupby(["name", "bytes", "content"]):
        # One path for each file: not a link where the file itself was found, too, and one outside the backup folders if there is one.
        # The header is read from a copy outside the backup folders if one exists.
        g = g.sort_values(["link", "in_backup", "path"]).drop_duplicates("key").sort_values(["in_backup", "path"])
        in_backup = g.in_backup.astype(bool)
        magic, fmt = read_header(g.path.iloc[0])
        if magic == "UNREADABLE":
            errors.append((g.path.iloc[0], f"the file could not be read ({fmt})"))
        out_rows.append(dict(name=name, GiB=round(size / 2**30, 2), modified=g.modified.min(), copies=len(g),
                             copies_outside_backup=int((~in_backup).sum()), only_in_backup=bool(in_backup.all()),
                             in_corrupt_folder=bool(g.in_corrupt.any()), magic=magic, format=fmt, read_from=g.path.iloc[0]))
    hist = pd.DataFrame(out_rows, columns=HISTORY_COLUMNS).sort_values(["modified", "name"]).reset_index(drop=True)
    out = cfg.out_dir("versions")
    hist.to_csv(out / "session_history.csv", index=False)
    pd.DataFrame([(printable(p), printable(e)) for p, e in errors], columns=["path", "error"]).to_csv(out / "versions_errors.csv", index=False)
    print(f"session files {files.key.nunique()}; distinct versions {len(hist)}; only in backup folders {int(hist.only_in_backup.sum())}")
    print("magic / format counts:", hist.groupby(["magic", "format"]).size().to_dict())
    if len(hist):
        print("modified from", hist.modified.min(), "to", hist.modified.max())
    print(f"wrote {out / 'session_history.csv'} and versions_errors.csv ({len(errors)} row(s))")
    if files.key.nunique() < len(files):
        print(f"WARNING: {len(files) - files.key.nunique()} further path(s) lead to a session file that is counted already (roots inside each other, or "
              "links). They are no copies and are not counted as such")
    if not files.numbered.all():
        print(f"WARNING: {int((~files.numbered.astype(bool)).sum())} session file(s) lie on a drive that gives files no number. Copies there may be one and the same "
              "file under two names, such as a drive letter and a network path: look before you delete one")
    if backup and len(files) and not files.in_backup.any():
        print(f"WARNING: no session file lies in a folder whose path contains versions.backup_marker {backup!r} (upper and lower case count), so every "
              "copy is counted as one outside the backup folders")
    if damaged and len(files) and not files.in_corrupt.any():
        print(f"WARNING: no session file lies in a folder whose path contains versions.damaged_marker {damaged!r} (upper and lower case count), so none is marked as damaged")
    if len(errors) > len(bad_roots):
        print(f"WARNING: {len(errors) - len(bad_roots)} folder(s) or file(s) below the roots were not read, so versions can be "
              "missing: versions_errors.csv")
    if not len(files) and not bad_roots:                     # nothing was read: no success (ok up to 1.4.0)
        print(f"FAILED: no session file (.ORSSession) whose name contains {key!r} was found below the roots")
        return 1
    if bad_roots:
        print(f"FAILED: {len(bad_roots)} configured root(s) could not be walked: {bad_roots}")
        return 1
    return 0
