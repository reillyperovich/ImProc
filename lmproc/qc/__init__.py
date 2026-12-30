# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
lmproc.qc -- second-level quality control of an lmproc-processed light-microscopy archive.

Purpose
    For every catalogue item: does the channel that should carry a stain or fluorescent protein hold more signal
    than the reference images acquired for comparison (intensity flags)? For FLIM acquisitions: is the lifetime
    different from the autofluorescence baseline and consistent with a published lifetime of the expected
    fluorophore (lifetime flags)? A blinded visual review checks the intensity rule on the images; the flags are
    consolidated into one table; averaged documents per sampling date, instrument family and treatment and a
    cross-date summary are written. Pixel-identical duplicates are found and removed from the counts.
    What an item is (treatment, expected channel, reference images) is decided by the study in three input tables
    (lmproc.qc.schema; docs/lmproc/qc/INPUT_SCHEMA.md). Decision rules, seeds and report wording are configuration
    (lmproc.qc.config; config/lmproc/qc/qc.example.yaml).
Layout
    lmproc.qc.cli                 command line: python -m lmproc.qc <step> ...
    lmproc.qc.config, .schema     configuration loader; input tables and their validator (step validate)
    lmproc.qc.duplicates          dup-hash, dup-apply
    lmproc.qc.intensity_metrics   intensity-metrics
    lmproc.qc.intensity_flags     intensity-flags
    lmproc.qc.intensity_report    intensity-report
    lmproc.qc.lifetime            flim-flags (sub-steps evidence ... sensitivity, selftest)
    lmproc.qc.review_select       review-select
    lmproc.qc.review_sheets       review-sheets
    lmproc.qc.consolidate         consolidate
    lmproc.qc.averages_thumbnails avg-thumbnails
    lmproc.qc.averages_build      avg-build
    lmproc.qc.averages_summary    avg-summary
    lmproc.qc.references          references (tables of published lifetimes and spectra; data in lmproc/qc/references/)
Requires: Python >= 3.12, numpy, pandas, scipy, tifffile, matplotlib, pillow, pyyaml; liffile (flim-flags evidence:
per-pixel phasor maps); requests (references --online only).
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
__version__ = "1.5.0.dev0"
