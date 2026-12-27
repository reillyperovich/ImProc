# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
emproc.sem.steps -- the steps of the SEmProc command line, one module per step.

Purpose
    Registry of the steps in their dependency order. Each module exposes
        run(cfg) -> int      0 = every item succeeded, 1 = at least one item failed
    takes its parameters from the configuration section of the same name and writes only into
    <work_dir>/<step>/ (report also writes run_info.json there).

Order (the command line always runs requested steps in this order)
    catalog   source tree -> micrographs, duplicates, twins, metadata, data bars
    convert   micrographs -> OME-TIFF, read back and checked
    render    OME-TIFF -> PNG (valid region with scale bar; untouched frame)
    analyse   OME-TIFF -> histogram and image-quality table
    report    all tables -> summary, acquisition table, methods paragraph, run_info.json

Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import importlib

STEP_ORDER = ["catalog", "convert", "render", "analyse", "report"]


class StepInputError(RuntimeError):
    """A table that a step reads is missing, or of an earlier version. The command line prints it as one sentence."""


def load_step(name: str):
    """Import and return the module of one step."""
    if name not in STEP_ORDER:
        raise KeyError(name)
    return importlib.import_module(f"emproc.sem.steps.{name}")
