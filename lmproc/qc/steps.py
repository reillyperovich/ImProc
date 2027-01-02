# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
lmproc.qc.steps -- which QC steps have to run again after a change (used by the messages of all steps).

Purpose
    Up to 1.4.2 each message held its own list of steps, and some lists lacked one: who did what the message said got the flag of the image before, or an
    old scale bar, from steps that all ended with 0 (known issues 644 to 647). Here each step names once the steps whose tables it reads (READS). run_again()
    follows them from what was changed to the last document, and leaves out what the study does not have (duplicates, FLIM images).
    Whether something was changed is not decided here: each table keeps its own record of what it was made from (lmproc.qc.guards, averages_thumbnails, averages_build).
How to use
    run_again(qc, "image")                  an OME-TIFF was replaced, or table 04 names another one
    run_again(qc, "intensity-metrics")      this step and all that read its tables
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import os

# {step, in the order in which they run: the steps whose tables it reads}. "image": convert and analyse of lmproc.
READS = {
    "dup-hash": ("image",),
    "dup-apply": ("dup-hash",),
    "intensity-metrics": ("image",),
    "intensity-flags": ("intensity-metrics", "dup-apply"),
    "intensity-report": ("intensity-flags",),
    "flim-flags": ("image", "dup-apply"),
    "consolidate": ("intensity-report", "flim-flags"),
    "avg-thumbnails": ("image", "consolidate"),
    "avg-build": ("avg-thumbnails",),
    "avg-summary": ("avg-build",),
}
WRITTEN = {"flim-flags": "flim-flags (all, reference and sensitivity)"}       # three calls of one step


def not_in_the_study(qc: str) -> set:
    """The steps that this study does not need: no image was ever looked at for duplicates, no FLIM image in table 04."""
    import pandas as pd
    out = set()
    if not any(os.path.exists(os.path.join(qc, "duplicates", n)) for n in ("pixel_hashes.csv", "duplicate_sets.csv")):
        out |= {"dup-hash", "dup-apply"}
    table = os.path.join(qc, "04_control_assignment.csv")
    if os.path.exists(table):
        t = pd.read_csv(table, dtype=str, usecols=lambda c: c == "flim")
        if "flim" not in t or not (t["flim"] == "y").any():
            out.add("flim-flags")
    return out


def steps_after(first: str) -> list:
    """`first` and all steps that read its tables, or the tables of a step that does, in the order in which they run."""
    found = {first}
    for step, reads in READS.items():                # in this order a step stands behind all that it reads
        if found & set(reads):
            found.add(step)
    return [s for s in READS if s in found]


def run_again(qc: str, first: str) -> str:
    """'Run A, B and C again, in this order': first and what follows from it, for the study in the folder qc."""
    without = not_in_the_study(qc) - {first}
    steps = [WRITTEN.get(s, s) for s in steps_after(first) if s not in without]
    text = ", ".join(steps[:-1]) + (" and " if len(steps) > 1 else "") + steps[-1]
    return f"Run {'the step analyse of lmproc, then ' if first == 'image' else ''}{text} again{', in this order' if len(steps) > 1 else ''}"


# The code of an image depends on all images of its draw: with another set of images, every code can be another one (known issue 650)
SCORE_AGAIN = ("Run review-select and review-sheets again for round 1, then the same for round 2, which has to be drawn after round 1. A new draw can give other codes: have all images "
               "of the new sheets scored, or, where the new review_key_UNBLINDED.csv has the same code for every item_id as the one before, only the images named here")
