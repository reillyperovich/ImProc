# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
emproc.vem.steps -- the processing steps of the vEmProc command line, one module per step.

Purpose
    Registry of the steps in their natural order. Each module exposes
        run(cfg) -> int      0 = success, 1 = the step ran and found a failure it reports,
                             NOT_VERIFIED (3) = a checking step that had nothing to check,
                             NOT_DECIDED (4) = session-read, when nothing shows the order of x and y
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
import importlib

from emproc.outputs import move_aside  # noqa: F401  (used by the steps)

class UnfinishedInventory(RuntimeError):
    """The last run of the step inventory did not finish, so its table can list files that are not there any more."""


NOT_DECIDED = 4      # return value of session-read when nothing showed in which order x and y are stored: no error was found, and no proof
NOT_VERIFIED = 3     # return value of a checking step that compared nothing: never reported as success

STEP_ORDER = ["inventory", "mrc", "truez", "session_index", "session_read", "export_compare",
              "morpho", "traced", "versions", "mesh"]


def load_step(name: str):
    """Import and return the module of one step (name with underscores)."""
    if name not in STEP_ORDER:
        raise KeyError(name)
    return importlib.import_module(f"emproc.vem.steps.{name}")


def cli_name(name: str) -> str:
    """Step name as written on the command line (hyphens)."""
    return name.replace("_", "-")
