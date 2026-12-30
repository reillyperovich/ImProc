# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
emproc.sem (SEmProc) -- generic processing of single two-dimensional SEM micrographs.

Purpose
    Read single-frame scanning-electron micrographs written by Zeiss SmartSEM (private TIFF tag
    34118, CZ_SEM) and by Hitachi SU-series software (image plus a "[SemImageFile]" sidecar text
    file), normalise their acquisition metadata, convert them losslessly to OME-TIFF with the
    physical pixel size, render PNGs with a scale bar computed from metadata, measure generic
    image-quality descriptors and write a report with a generated methods paragraph.

        python -m emproc.sem --list-steps
        python -m emproc.sem --config <pipeline.yaml outside the repository> --steps all

Layout (self-contained: nothing here imports the volume-EM modules of emproc)
    emproc.sem.units      unit strings -> SI conversion (exact decimal arithmetic)
    emproc.sem.zeiss      CZ_SEM tag reader (tifffile parser plus an independent raw-bytes parser)
    emproc.sem.hitachi    [SemImageFile] sidecar reader (line by line, split at the first '=')
    emproc.sem.fields     normalised core fields (one table row per micrograph)
    emproc.sem.databar    burned-in data-bar detector (row statistics only)
    emproc.sem.ometiff    OME-TIFF writer / read-back check
    emproc.sem.png        deterministic PNG writer, bitmap font, 1-2-5 scale bar
    emproc.sem.quality    image-quality measures
    emproc.sem.tables     deterministic CSV writing
    emproc.sem.config     YAML configuration loader and validator
    emproc.sem.cli        command line;  emproc.sem.steps.<name>  one module per step

Inputs / outputs / parameters
    See each module header, docs/emproc/sem/WORKFLOW.md and config/emproc/sem/pipeline.example.yaml.

Requires: Python >= 3.12, numpy, pyyaml, tifffile (pandas is not needed by this sub-package).
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from emproc import __version__  # noqa: F401  (one version for the whole package, as in emproc.vem)
