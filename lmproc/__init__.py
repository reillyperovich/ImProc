# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
lmproc -- light-microscopy arm of ImProc: lossless vendor-to-OME-TIFF conversion with
verification, documented PNG renders with calibrated scale bars, per-micrograph intensity,
spectral-metadata and FLIM analysis, and run reports.

Run:      python -m lmproc --config <pipeline.yaml>   (from the repository root; see lmproc/cli.py)
Template: config/lmproc/pipeline.example.yaml; analysis/FLIM blocks in config/lmproc/blocks/.
Tests:    python -m unittest discover -s tests/lmproc
Credit:   Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
__version__ = "1.5.0.dev0"
version = __version__   # the same value; `python -c "import lmproc; print(lmproc.version)"` also works
