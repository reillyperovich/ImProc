# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
emproc -- generic readers and processing steps for electron microscopy data, in two arms.

Arms (each a subpackage with its own command line)
    emproc.vem   vEmProc   volume EM: FIB-SEM "slice and view" projects (8-bit MRC volumes, true-Z
                           interpolation sidecars, Dragonfly session containers, binary STL meshes)
                               python -m emproc.vem --config config/emproc/vem/pipeline.example.yaml --steps all
                               python -m emproc.vem --list-steps
    emproc.sem   SEmProc   two-dimensional scanning EM; added separately and absent from an
                           installation that does not include it
    python -m emproc --arms   lists the arms and whether each is installed.
    python -m emproc ...      deprecated alias of `python -m emproc.vem` (prints one line on stderr).

This module only defines the version shared by the arms. It imports neither arm, so importing
emproc never requires the dependencies of an arm that is not used.

Nothing in this package names a dataset: paths, object titles, class names and thresholds are
read from the configuration of each arm.

Requires: Python >= 3.12; the dependencies of each arm are listed in its package docstring.
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
__version__ = "1.5.0.dev0"
version = __version__   # the same value; `python -c "import emproc; print(emproc.version)"` also works
