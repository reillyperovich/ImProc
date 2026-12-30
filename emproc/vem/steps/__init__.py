# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
emproc.vem.steps -- the processing steps of the vEmProc command line, one module per step.

Purpose
    Registry of the steps in their natural order. Each module exposes
        run(cfg) -> int      0 = success, 1 = the step ran and found a failure it reports,
                             NOT_VERIFIED (3) = a checking step that had nothing to check
    takes every data-specific value from the section of the configuration that carries the
    module's name, and writes only into <work_dir>/<module name>/.
    On the command line the names are written with hyphens (session-index); underscores are
    accepted as well.

Order
    inventory -> mrc -> truez        survey of the files on disk (mrc and truez read the table
                                     written by inventory)
    session_index -> session_read -> export_compare
                                     what a Dragonfly session holds, decoding and its validation
    morpho, traced, versions, mesh   measurements and provenance built on the reader

Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import datetime
import importlib
import os

from improc import provenance as _prov

NOT_VERIFIED = 3     # return value of a checking step that compared nothing: never reported as success

STEP_ORDER = ["inventory", "mrc", "truez", "session_index", "session_read", "export_compare",
              "morpho", "traced", "versions", "mesh"]


def load_step(name: str):
    """Import and return the module of one step (name with underscores)."""
    if name not in STEP_ORDER:
        raise KeyError(name)
    return importlib.import_module(f"emproc.vem.steps.{name}")


def move_aside(table) -> str:
    """Move a table of an earlier run to _superseded/ of its folder, so that it does not stay beside a run that makes none.
    Returns its new name, or '' when there was none."""
    if not table.exists():
        return ""
    aside = table.parent / "_superseded" / f"{datetime.datetime.now(datetime.timezone.utc):%Y%m%dT%H%M%SZ}__{table.name}"
    aside.parent.mkdir(exist_ok=True)
    os.replace(table, aside)
    _prov.note_moved(table, aside)
    return f"_superseded/{aside.name}"


def cli_name(name: str) -> str:
    """Step name as written on the command line (hyphens)."""
    return name.replace("_", "-")
