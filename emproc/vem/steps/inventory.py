# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
emproc.vem.steps.inventory -- inventory every file under the configured data folders.

Purpose
    First step of a data survey. Walks each folder listed in the configuration, records every
    readable file, and records every folder or file that cannot be read (for example "Access
    is denied") instead of skipping it silently. Also flags duplicate copies (same file name
    and byte size). File contents are not read and nothing is modified.
    A configured root that is not a readable directory, an unreadable folder or an unreadable file
    (on Windows: one that cannot be looked at; that it cannot be opened is not found out there) is a failure: it is listed in inventory_errors.csv and the step returns 1, because the
    inventory is then incomplete. So is a link to a folder outside the roots, which is not followed (since 1.4.1).

Inputs (configuration section `inventory`)
    roots      list of folders to walk (read-only)
Outputs (<work_dir>/inventory/)
    inventory.csv           one row per readable file: root, reldir, name, ext, bytes,
                            modified (local time, minute resolution), copies_same_name_size (files, not
                            paths, since 1.5: a file that two roots hold, or that a link leads to, is one)
    inventory_errors.csv    one row per unreadable folder / file: path, error (the OS message)
    inventory_summary.csv   per root and overall: files, GiB, unreadable_folders; and the
                            overall count of files unique by name + size
How to run
    python -m emproc.vem --config <yaml> --steps inventory
Runtime: scales with the number of files (metadata only).
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import datetime as dt
import os

import pandas as pd

from emproc.outputs import file_key, printable  # noqa: F401  (also imported from here by versions)


def left_out_link(path, roots) -> bool:
    """True for a link to a folder that no root holds: os.walk does not follow links, so its files are in no table. A link to
    a folder inside one of the roots leaves nothing out: that folder is walked at its own place."""
    if not os.path.islink(path):
        return False
    target = os.path.normcase(os.path.realpath(path))
    return not any(target == r or target.startswith(r.rstrip(os.sep) + os.sep)
                   for r in (os.path.normcase(os.path.realpath(root)) for root in roots))


INVENTORY_COLUMNS = ["root", "reldir", "name", "ext", "bytes", "modified"]


def run(cfg) -> int:
    """Walk the roots and write the three inventory tables. Returns 1 if anything could not be read, else 0."""
    out = cfg.out_dir("inventory")
    rows, errors, keys, links, unnumbered = [], [], [], [], 0
    roots = cfg.require("inventory", "roots")
    for root in roots:
        if not os.path.isdir(root):
            errors.append((root, "root is not a readable directory"))
            continue
        # onerror collects unreadable folders; os.walk would otherwise hide them.
        for dirpath, _dirs, files in os.walk(root, onerror=lambda e: errors.append((str(e.filename), str(e)))):
            for name in _dirs:                          # up to 1.4.0 such a folder was in neither table
                if left_out_link(os.path.join(dirpath, name), roots):
                    errors.append((os.path.join(dirpath, name), "link to a folder: not followed; name the folder itself in "
                                                                "inventory.roots"))
            for name in files:
                full = os.path.join(dirpath, name)
                if printable(full) != full:             # up to 1.4.0 one such name stopped the step, and nothing was listed
                    errors.append((full, "the name is not UTF-8 text, so no table can hold it and no step reads the file: rename it"))
                    continue
                try:
                    st = os.stat(full)
                except OSError as e:
                    errors.append((full, str(e)))
                    continue
                if os.name != "nt" and not os.access(full, os.R_OK):         # listed as readable up to 1.4.2 (known issue 540)
                    errors.append((full, "no permission to read this file"))
                    continue
                keys.append(file_key(full, st))
                links.append(os.path.islink(full))
                unnumbered += not st.st_ino
                rows.append(dict(root=root, reldir=os.path.relpath(dirpath, root), name=name,
                                 ext=os.path.splitext(name)[1].lower(), bytes=st.st_size,
                                 modified=dt.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M")))

    inv = pd.DataFrame(rows, columns=INVENTORY_COLUMNS).assign(key=keys, link=links).sort_values(["root", "reldir", "name"])
    # A "duplicate" is the same name AND size; content identity must be confirmed by a checksum.
    inv["copies_same_name_size"] = inv.groupby(["name", "bytes"])["key"].transform("nunique")
    once = inv.sort_values("link", kind="stable").drop_duplicates("key")       # under its own name and not that of a link to it; each file once, however many paths lead to it (since 1.5)
    inv = inv.drop(columns=["key", "link"])
    err = pd.DataFrame([(printable(p), printable(e)) for p, e in errors], columns=["path", "error"])
    inv.to_csv(out / "inventory.csv", index=False)
    err.to_csv(out / "inventory_errors.csv", index=False)

    def within(path: str, root: str) -> bool:       # run1 is not the folder of run10/a (up to 1.4.0 it was counted so)
        return path == root or path.startswith(root.rstrip("/\\") + "/") or path.startswith(root.rstrip("/\\") + "\\")

    def gib(b):
        return round(b / 2**30, 1)

    summary = [dict(scope=r, files=len(g), GiB=gib(g.bytes.sum()),       # since 1.4.1 also a root that is empty or missing
                    unreadable_folders=sum(within(p, printable(r)) for p in err.path.astype(str)))
               for r in sorted(set(roots)) for g in [inv[inv.root == r]]]
    uniq = once.drop_duplicates(["name", "bytes"])
    summary.append(dict(scope="ALL ROOTS", files=len(once), GiB=gib(once.bytes.sum()), unreadable_folders=len(err)))
    summary.append(dict(scope="ALL ROOTS, unique by name+size", files=len(uniq), GiB=gib(uniq.bytes.sum()),
                        unreadable_folders=len(err)))
    summ = pd.DataFrame(summary)
    summ.to_csv(out / "inventory_summary.csv", index=False)
    print(summ.to_string(index=False))
    print(f"wrote inventory.csv ({len(inv)} files), inventory_errors.csv ({len(err)}) and inventory_summary.csv in {out}")
    if unnumbered:
        print(f"WARNING: {unnumbered} file(s) lie on a drive that gives files no number. Copies there may be one and the same file under two names, such "
              "as a drive letter and a network path: look before you delete one")
    if len(once) < len(inv):
        print(f"WARNING: {len(inv) - len(once)} row(s) of inventory.csv are further paths to a file that is listed already (roots inside each other, or "
              "links). They are no copies: copies_same_name_size and the lines ALL ROOTS count each file once")
    if len(err):
        print(f"FAILED: {len(err)} root(s), folder(s) or file(s) could not be read; the inventory is incomplete "
              f"(see inventory_errors.csv)")
        return 1
    return 0
