# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
lmproc.qc.cli -- command line of the QC steps.

Purpose
    One entry point for every step, each with its own options:

        python -m lmproc.qc <step> [options]       (python -m lmproc.qc <step> --help lists the options)
        python -m lmproc.qc --list-steps
        python -m lmproc.qc <step> --identical-bytes [options]
                    no run id or time in the record embedded in PNG and PDF outputs, so that two runs write the
                    same bytes (also IMPROC_IDENTICAL_BYTES=1; docs/PROVENANCE.md). The option is taken by this
                    entry point, before the step's own options are read, and may stand anywhere after <step>.

    Typical order: validate; intensity-metrics; dup-hash; (the study writes duplicates/duplicate_sets.csv);
    dup-apply; intensity-flags; intensity-report; flim-flags all (and reference, sensitivity); review-select and
    review-sheets (round 1; blinded scoring; round 2); consolidate; avg-thumbnails; avg-build; avg-summary.
    references is independent of the image data.
Options common to most steps
    --qc DIR        QC folder with the input tables (lmproc.qc.schema) and the outputs of earlier steps
    --config YAML   decision rules, seeds and report wording (lmproc.qc.config); required where a step needs a value
                    that has no generic default (review seeds, flim.rng_seed, averages.seed)
Run manifest (since 1.2.0)
    Every step writes improc_manifest.json (docs/PROVENANCE.md) in each folder given with --qc (--qc-dir), --out,
    --out-dir or --work that holds a file the step created or changed, listing those files with their SHA-256;
    avg-build also writes one in each <root>/<session>/analysis_AVG folder it writes into (never at --root
    itself, where the manifest of the lmproc run lies). A step that stops with an error still lists what it wrote.
    Check a folder later with `python -m improc verify <folder>`.
Exit code
    0 success; 1 the step reported a failure, an input table holds a word that the steps do not know (since 1.4.1:
    lmproc.qc.schema.WORDS; the message names table, column, item and row, and nothing is computed), or a run manifest could not be written; 2 wrong command line or
    configuration (including an output folder inside the code repository, an option that is not written in full, or a
    value of IMPROC_IDENTICAL_BYTES other than 0 or 1). Every step function returns an
    explicit exit code; a step that returns None is treated as a failure (1), so a forgotten return value can
    never be reported as success.
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import argparse
import importlib
import os
import sys

from improc import provenance as _prov   # run manifest (docs/PROVENANCE.md)
from lmproc.qc import __version__
from lmproc.qc.config import ConfigError, load_config

# options of the steps that name a folder the step writes into (each step's own parser checks them)
OUTPUT_OPTIONS = ("--qc", "--qc-dir", "--out", "--out-dir", "--work")
# steps that also write below --root (the session folders of an lmproc output root): the folder name they write
# into in every session folder. Each such folder gets its own manifest, so the lmproc manifest of the output root
# itself is never replaced by a QC manifest.
ROOT_OUTPUTS = {"avg-build": "analysis_AVG"}

# step name -> (module, function, one-line description); functions take argv and return an exit code
STEPS = {
    "validate": ("lmproc.qc.schema", "main", "check the input tables of a QC folder (files, columns, ids, vocabulary)"),
    "intensity-metrics": ("lmproc.qc.intensity_metrics", "main", "per-image, per-channel metrics, tissue mask, exact histograms"),
    "dup-hash": ("lmproc.qc.duplicates", "main_hash", "SHA-1 of the pixel array of every OME-TIFF; sets of identical images"),
    "dup-apply": ("lmproc.qc.duplicates", "main_apply", "apply the duplicate decisions to table 04 (repeatable)"),
    "intensity-flags": ("lmproc.qc.intensity_flags", "main", "thresholds from assigned references, flags, leave-one-out, alternatives"),
    "intensity-report": ("lmproc.qc.intensity_report", "main", "consistency checks and INTENSITY_METHODS.md"),
    "flim-flags": ("lmproc.qc.lifetime", "main", "FLIM evidence, baseline, shift, reference consistency, flags (sub-step first)"),
    "review-select": ("lmproc.qc.review_select", "main", "draw the coded sets of the blinded visual review (round 1 or 2)"),
    "review-sheets": ("lmproc.qc.review_sheets", "main", "render the blinded contact sheets (round 1 or 2)"),
    "consolidate": ("lmproc.qc.consolidate", "main", "one row per item with every flag and the visual score"),
    "avg-thumbnails": ("lmproc.qc.averages_thumbnails", "main", "cache small per-channel projections"),
    "avg-build": ("lmproc.qc.averages_build", "main", "averaged-analysis PDF and CSV per date x family x treatment"),
    "avg-summary": ("lmproc.qc.averages_summary", "main", "cross-date summary report and workflow model"),
    "references": ("lmproc.qc.references", "main", "tables of published lifetimes and spectra (offline by default)"),
}

USAGE = "usage: python -m lmproc.qc <step> [options]   |   python -m lmproc.qc --list-steps   |   python -m lmproc.qc <step> --help"


def list_steps() -> str:
    w = max(len(k) for k in STEPS)
    return "\n".join(f"  {k:{w}}  {v[2]}" for k, v in STEPS.items())


def run_folders(step: str, step_argv: list) -> tuple[list, str | None]:
    """(folders the step may write into, --config value) read from the step's options; unknown options are
    ignored here (the step's own parser reports them; it takes no shortened option, which would be ignored here). The folders are the roots of the run manifests: the
    folders of OUTPUT_OPTIONS and, for a step of ROOT_OUTPUTS, <root>/<session>/<folder> for every session folder
    below --root (a folder that does not exist yet is a root too: everything the step writes there is new); with --group, for
    the session folder that it names."""
    ap = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    for opt in OUTPUT_OPTIONS:
        ap.add_argument(opt, dest=opt.lstrip("-").replace("-", "_"), default=None)
    ap.add_argument("--config", default=None)
    ap.add_argument("--root", default=None)
    ap.add_argument("--group", nargs="*", default=[])
    known, _rest = ap.parse_known_args(step_argv)
    roots = []
    for opt in OUTPUT_OPTIONS:
        v = getattr(known, opt.lstrip("-").replace("-", "_"))
        if v and v not in roots:
            roots.append(v)
    if step in ROOT_OUTPUTS and known.root and os.path.isdir(known.root):
        for session in known.group[:1] or sorted(os.listdir(known.root)):
            if os.path.isdir(os.path.join(known.root, session)) and not session.startswith(("_", ".")):
                roots.append(os.path.join(known.root, session, ROOT_OUTPUTS[step]))
    return roots, known.config


def refused_words(step: str, step_argv: list, config) -> list:
    """lmproc.qc.schema.refuse_words() for the QC folder of this step; nothing for validate, which lists them itself, and for --help."""
    ap = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    ap.add_argument("--qc", "--qc-dir", dest="qc", default=None)
    qc = ap.parse_known_args([x for x in step_argv if x not in ("-h", "--help")])[0].qc
    if step == "validate" or not qc or {"-h", "--help"} & set(step_argv):
        return []
    from lmproc.qc.schema import refuse_words
    return refuse_words(qc, step, config)


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    _prov.show_every_name()
    if not argv or argv[0] in ("-h", "--help"):
        print(USAGE); print(f"lmproc.qc {__version__}; steps:"); print(list_steps())
        return 0 if argv else 2
    if argv[0] == "--list-steps":
        print(list_steps()); return 0
    if argv[0] == "--version":
        print(__version__); return 0
    step = argv[0].replace("_", "-")
    if step not in STEPS:
        print(f"unknown step '{argv[0]}'. Steps:", file=sys.stderr); print(list_steps(), file=sys.stderr)
        return 2
    step_argv = [x for x in argv[1:] if x != _prov.IDENTICAL_BYTES_OPTION]   # the switch of every ImProc command
    try:                                                                       # line; the steps do not know it
        _prov.identical_bytes_switch(len(step_argv) < len(argv) - 1)
    except ValueError as e:
        print(f"lmproc.qc: {e}", file=sys.stderr)
        return 2
    mod, fn, _ = STEPS[step]
    func = getattr(importlib.import_module(mod), fn)
    roots, config = run_folders(step, step_argv)
    _prov.start_run(config)
    _prov.note_settings(lambda: load_config(config), [step, *step_argv])
    before = _prov.snapshot_roots(roots, "lmproc", f"qc.{step}")

    def write_manifests():       # a file that only other steps have listed is not one of this step; dup-apply notes all that it writes
        return _prov.write_run_manifests(roots, before, "lmproc", f"qc.{step}",
                                         lambda _rel, steps: step == "dup-apply" or f"qc.{step}" not in steps)
    try:
        words = refused_words(step, step_argv, config)     # words typed by hand in the input tables (since 1.4.1)
        for line in words:
            print(f"refused: {line}", file=sys.stderr)
        rc = 1 if words else func(step_argv)
    except ConfigError as e:
        print(f"configuration error: {e}", file=sys.stderr)
        rc = 2
    except (Exception, SystemExit):     # the step stopped: list what it wrote before stopping, then stop as before
        write_manifests()
        raise
    else:
        if rc is None:                  # never turn a missing exit code into success
            print(f"step '{step}' returned no exit code; treated as a failure (exit code 1)", file=sys.stderr)
            rc = 1
    manifests = write_manifests()
    for line in manifests.lines():
        print(line, flush=True)
    if manifests.failed and int(rc) == 0:    # a run without its manifest is not a complete run
        print(f"exit code 1: {len(manifests.failed)} run manifest(s) not written (reason above)", file=sys.stderr)
        return 1
    return int(rc)


if __name__ == "__main__":
    sys.exit(main())
