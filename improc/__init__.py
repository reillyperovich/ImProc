# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
improc -- shared, arm-independent parts of ImProc.

    improc.provenance   the disclosed provenance record: improc_manifest.json per output folder and
                        the record in PNG, OME-TIFF and PDF metadata (docs/PROVENANCE.md)
    improc.resources    where the configuration templates and the Dragonfly export macro are found
                        (the repository copy, else the copy installed with the package)
    python -m improc provenance --show | --reset | --explain
    python -m improc templates --list | <name> --out <file>
    python -m improc check-update   is a newer release published? (improc.check_update; the only network
                                    access, and only when this command is run)

The arms are separate packages: lmproc (light microscopy), emproc.vem (volume EM), emproc.sem (2-D SEM).
improc uses the Python standard library only; tifffile and pypdf are imported when a TIFF or PDF is
handled. Nothing in improc opens a network connection, except `python -m improc check-update` when the
user runs it; no other command, run or import loads its module.
Credit: Reilly J. Perovich, https://orcid.org/0009-0002-2767-9060
"""
__version__ = "1.5.0.dev0"
version = __version__   # the same value; `python -c "import improc; print(improc.version)"` also works
