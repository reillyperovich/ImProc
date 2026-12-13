# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
emproc.vem -- vEmProc, the volume electron microscopy arm of emproc.

Purpose
    Open-source Python readers for the files a FIB-SEM "slice and view" project leaves on disk
    (MRC volumes, true-Z interpolation sidecars, Dragonfly session containers, binary STL
    meshes) and a small set of processing steps built on them. The steps are run from one
    command line and take every data-specific name from one YAML configuration file:

        python -m emproc.vem --config config/emproc/vem/pipeline.example.yaml --steps all
        python -m emproc.vem --list-steps

    Until 0.1.0 this code was the top-level package emproc; `python -m emproc` still runs it as a
    deprecated alias (see emproc.__main__). The two-dimensional SEM arm, SEmProc (emproc.sem), is
    added separately.

Layout
    emproc.vem.mrc, emproc.vem.fibics, emproc.vem.noise, emproc.vem.caifz, emproc.vem.stl
                                                    readers and measures
    emproc.vem.config                               configuration loader
    emproc.vem.cli                                  command line
    emproc.vem.steps.<name>                         one module per step, each with run(cfg)

Nothing in this package names a dataset: paths, object titles, class names and thresholds are
read from the configuration.

Requires: Python >= 3.11, numpy, pandas, pyyaml; scipy, scikit-image, zstandard and tifffile for
the steps that need them (imported where used).
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from emproc import __version__  # noqa: F401  (one version for the whole package)
