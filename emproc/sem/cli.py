# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
emproc.sem.cli -- command line of SEmProc (`python -m emproc.sem`).

Purpose
    Validate the configuration, then run the requested steps in their fixed order:

        python -m emproc.sem --list-steps
        python -m emproc.sem --config <pipeline.yaml> --steps catalog,convert,render,analyse,report
        python -m emproc.sem --config <pipeline.yaml> --steps all

Options
    --config PATH   YAML configuration (emproc.sem.config; template config/emproc/sem/pipeline.example.yaml)
    --steps LIST    comma-separated step names or "all" (default "all"); unknown names are refused.
                    Steps always run in the order catalog, convert, render, analyse, report.
    --list-steps    print the step names with a one-line description and exit 0
    --version       print the version and exit
    --identical-bytes  no run id or time in the record embedded in OME-TIFF, PNG and PDF outputs (they stay in
                    improc_manifest.json), so that two runs write the same bytes; also IMPROC_IDENTICAL_BYTES=1
                    (docs/PROVENANCE.md)
Behaviour
    * Every configuration problem (unknown key, placeholder, wrong value, work_dir inside the
      repository or overlapping a source) and every unknown step name stops the run before any
      step starts (exit 2).
    * A step that reports a failed item (returns 1) or raises is reported; the remaining steps
      still run; the exit code is then 1.
    * No later step runs when `catalog` raises (since 1.4.1), for example because one of its tables is open in
      another program: they could take the pixel sizes that the catalogue of an earlier run holds.
Exit code
    0  every requested step succeeded
    1  at least one item of a step failed, or the run manifest (improc_manifest.json) could not be
       written (since 1.2.0)
    2  wrong command line or configuration (including a value of IMPROC_IDENTICAL_BYTES other than 0 or 1);
       or another run is writing to the same work_dir (since 1.5)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import argparse
import sys
import time
import traceback

from emproc.outputs import InUse, begin, finish, hold, release, unfinished
from emproc.sem import __version__
from emproc.sem.config import ConfigError, load_config
from emproc.sem.steps import STEP_ORDER, StepInputError, load_step
from improc import provenance as _prov


def step_summary(name: str) -> str:
    """First line of a step module's docstring, after the '--'."""
    first = (load_step(name).__doc__ or "").strip().splitlines()[0]
    return first.split("--", 1)[1].strip() if "--" in first else first


def parse_steps(text: str) -> list[str]:
    """Step names of --steps in the fixed order; ValueError names any unknown step."""
    if text.strip().lower() == "all":
        return list(STEP_ORDER)
    names = [s.strip().lower() for s in text.split(",") if s.strip()]
    if not names:
        raise ValueError("no step named in --steps")
    unknown = [s for s in names if s not in STEP_ORDER]
    if unknown:
        raise ValueError(f"unknown step(s) {unknown}; known steps: {', '.join(STEP_ORDER)}")
    return [s for s in STEP_ORDER if s in names]


def build_parser() -> argparse.ArgumentParser:
    """argparse parser of `python -m emproc.sem`."""
    ap = argparse.ArgumentParser(prog="python -m emproc.sem",
                                 description="SEmProc: catalogue, convert, render and analyse 2-D SEM micrographs.")
    ap.add_argument("--config", help="YAML configuration file (outside the repository)")
    ap.add_argument("--steps", default="all", help='comma-separated step names or "all" (default)')
    ap.add_argument("--list-steps", action="store_true", help="list the steps and exit")
    ap.add_argument("--version", action="version", version=f"emproc.sem {__version__}")
    _prov.add_identical_bytes_argument(ap)
    return ap


def main(argv: list[str] | None = None) -> int:
    """Entry point; returns the exit code (see the module header)."""
    ap = build_parser()
    try:
        args = ap.parse_args(argv)
    except SystemExit as err:                      # argparse error -> 2, --help/--version -> 0
        return int(err.code or 0)
    _prov.show_every_name()
    try:                                           # --identical-bytes / IMPROC_IDENTICAL_BYTES
        _prov.identical_bytes_switch(args.identical_bytes)
    except ValueError as err:
        print(f"error: {err}", file=sys.stderr)
        return 2
    if args.list_steps:
        for name in STEP_ORDER:
            print(f"{name:<10s} {step_summary(name)}")
        return 0
    if not args.config:
        ap.print_usage(sys.stderr)
        print("error: --config is required (or use --list-steps)", file=sys.stderr)
        return 2
    try:
        steps = parse_steps(args.steps)
        cfg = load_config(args.config)
    except (ConfigError, ValueError) as err:
        print(f"error: {err}", file=sys.stderr)
        return 2
    try:                                           # a second run into the same work_dir mixed its files with this one (up to 1.4.2)
        held = hold([(cfg.work_dir, "run")])
    except InUse as err:
        print(f"error: {err}", file=sys.stderr)
        return 2
    try:
        return run_steps(args, cfg, steps, argv)
    finally:
        release(held)


def name_earlier_pictures(cfg) -> None:
    """A WARNING when OME-TIFFs or pictures of an earlier run hold another pixel size than the catalogue has now, or no row in it: `report` finds
    them, but it was not asked for in this run (since 1.5)."""
    from emproc.sem.steps._common import optional_table
    from emproc.sem.steps.report import different_sizes
    try:
        tables = [optional_table(cfg, *t) for t in (("catalog", "micrographs.csv"), ("convert", "conversion.csv"), ("render", "scale_bars.csv"))]
        rows = different_sizes(*tables) if tables[0] else []
    except (OSError, KeyError, ValueError) as err:       # a table of an earlier version, or one that is open in another program
        print(f"\nNOTE: the pixel sizes of earlier OME-TIFFs and pictures were not compared with the catalogue: {err}")
        return
    if rows:
        print(f"\nWARNING: {len(rows)} OME-TIFF(s) or picture(s) with scale bar in {cfg.work_dir} are of an earlier run and do not fit the catalogue as it is now. "
              f"Do not use them; run all steps again. The first: {rows[0]['message']}" + (f" ({rows[0]['file']})" if rows[0]["file"] else ""))


def run_steps(args, cfg, steps: list[str], argv) -> int:
    """Run the steps of a checked configuration; returns the exit code."""
    cfg.requested_steps = steps
    cfg.argv = list(sys.argv if argv is None else argv)
    # Provenance: one run manifest per run (see docs/PROVENANCE.md). Records only what this run
    # wrote; never alters pixel data or table values.
    _prov.start_run(args.config)
    _prov.note_settings({**cfg.data, **cfg.sections}, steps)         # with the default values (up to 1.4.2 as written)
    prov_roots = [cfg.work_dir]
    prov_before = _prov.snapshot_roots(prov_roots)
    results: list[tuple[str, str]] = []
    cfg.failed_steps = []                          # (step, error with which it ended, or ""), for summary.md
    for name in steps:
        print(f"\n=== step {name} ===")
        t0 = time.time()
        old_tables, ended_with, marked = False, "", unfinished(cfg.work_dir / name, name)
        try:
            if name != "catalog":                  # catalog writes its own mark, after its inputs are checked
                begin(cfg.work_dir / name, name)   # stays when the step is stopped by an error (since 1.5)
            code = load_step(name).run(cfg)
            if name != "catalog":
                finish(cfg.work_dir / name, name)
        except StepInputError as err:              # a table is missing or of an earlier version: one sentence, before anything was written
            if name != "catalog" and not marked:   # so the tables of the run before are as whole as they were (known issue 505)
                finish(cfg.work_dir / name, name)
            print(f"error: {err}", file=sys.stderr)
            code, ended_with = 1, str(err)
        except Exception as err:                   # report, then go on with the remaining steps, but not without a catalogue
            traceback.print_exc()
            code, ended_with = 1, f"{type(err).__name__}: {err}"
            old_tables = name == "catalog"
        status = "ok" if code == 0 else "FAILED"
        print(f"--- step {name}: {status}; elapsed {time.time() - t0:.1f} s")
        results.append((name, status))
        if code:
            cfg.failed_steps.append((name, ended_with))
        if old_tables:                             # a new picture with the scale bar of the earlier run (up to 1.4.0)
            print("catalog did not finish (reason above): its tables in catalog/ can be missing, cut short or those of an earlier run. No later "
                  "step runs without them, because it could take the pixel sizes of an earlier run. If a table is open in another program, for "
                  "example Excel, close it there; then run the same steps again, with catalog. A later step that is run alone "
                  "stops until then.")
            results += [(s, "NOT RUN") for s in steps if s != name]
            break
    if "report" not in steps and not any(r == "NOT RUN" for _n, r in results):
        name_earlier_pictures(cfg)
    print("\nsummary: " + ", ".join(f"{n} {r}" for n, r in results))
    manifests = _prov.write_run_manifests(prov_roots, prov_before, "sem", ",".join(steps),
                                          status={cfg.work_dir: dict(results)})
    if manifests.failed:                           # since 1.2.0: a run without its manifest is not a complete run
        print(f"FAILED: {len(manifests.failed)} run manifest(s) not written (reason above); exit code 1")
        return 1
    return 1 if any(r == "FAILED" for _n, r in results) else 0


if __name__ == "__main__":
    sys.exit(main())
