# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
emproc.vem.cli -- command line of vEmProc, the volume-EM arm of emproc (package emproc.vem).

Purpose
    Run one or more processing steps, in the order given, with one YAML configuration:

        python -m emproc.vem --config config/emproc/vem/pipeline.example.yaml --steps all
        python -m emproc.vem --config my.yaml --steps inventory,mrc,truez
        python -m emproc.vem --config my.yaml --steps session-read --session other.ORSSession --tag other
        python -m emproc.vem --list-steps

Options
    --config PATH     YAML configuration (see emproc.vem.config and config/emproc/vem/pipeline.example.yaml)
    --steps LIST      comma-separated step names, or "all" (default). Names are written with
                      hyphens; underscores are accepted.
    --list-steps      print the step names with a one-line description and exit
    --session PATH    use this session file instead of session.path of the configuration
    --tag NAME        short name used in the output file names of the session steps instead of
                      session.tag (default with --session: derived from the file name)
    --identical-bytes no run id or time in the record embedded in OME-TIFF outputs (they stay in
                      improc_manifest.json), so that two runs write the same bytes; also
                      IMPROC_IDENTICAL_BYTES=1 (docs/PROVENANCE.md)

Behaviour
    * With --steps all, a step whose configuration section is absent is SKIPPED with a message;
      that is not an error. A run in which no step ran at all (the configuration has no step
      section) verified nothing: it is reported as NOT VERIFIED and the exit code is 1.
    * A step named explicitly in --steps whose configuration section is absent is a
      configuration error (exit code 2), reported before anything runs.
      The sections of all requested steps are checked before the first step starts, so a
      missing section or key is reported at once and not after a long run.
    * Every step writes only into <work_dir>/<step name with underscores>/.
    * If a step fails (it returns 1 or raises), the failure is reported and the remaining steps
      still run; the exit code is then 1. A session file that is no container of
      Dragonfly, or one without its index, is reported in one line, not with a traceback.
    * A checking step that had nothing to check (export-compare without an export manifest)
      is reported as NOT VERIFIED, never as ok, and also makes the exit code 1. So is session-read as
      NOT DECIDED when nothing in the session shows that x and y are read in the right order (since 1.5).
    * After each step the elapsed time and the peak memory of the process so far are printed
      (measured, not estimated).
Exit code
    0  every step that ran succeeded (steps skipped under --steps all do not count) and at
       least one step ran
    1  at least one step failed, verified nothing (NOT VERIFIED) or could not decide (NOT DECIDED), or no step ran, or a run manifest
       (improc_manifest.json) could not be written (since 1.2.0)
    2  wrong command line or configuration, including a step named in --steps without its section, or a
       value of IMPROC_IDENTICAL_BYTES other than 0 or 1; or another run is writing the tables of one of the steps (since 1.5)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import argparse
import os
import sys
import time
import traceback

from emproc import __version__
from emproc.vem.config import STEP_KEYS, ConfigError, load_config
from emproc.vem.caifz import UnsupportedSessionFormat
from emproc.vem.steps import NOT_DECIDED, NOT_VERIFIED, UnfinishedInventory, STEP_ORDER, cli_name, load_step
from emproc.outputs import InUse, begin, finish, hold, release, unfinished
from improc import provenance as _prov   # disclosed provenance manifest (docs/PROVENANCE.md)


def peak_memory_gib() -> float | None:
    """Peak resident memory of the current process in GiB, or None if it cannot be read.

    Windows: PeakWorkingSetSize from K32GetProcessMemoryInfo. POSIX: ru_maxrss.
    Used to report a measured memory figure instead of an estimate.
    """
    try:
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes

            class _Counters(ctypes.Structure):
                """PROCESS_MEMORY_COUNTERS structure of the Windows API (field order fixed by Windows)."""

                _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                            ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                            ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]

            counters = _Counters()
            counters.cb = ctypes.sizeof(_Counters)
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.GetCurrentProcess.restype = wintypes.HANDLE
            k32.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(_Counters), wintypes.DWORD]
            k32.K32GetProcessMemoryInfo.restype = wintypes.BOOL
            if not k32.K32GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
                return None
            return counters.PeakWorkingSetSize / 2 ** 30
        import resource

        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss      # kilobytes on Linux, bytes on macOS
        return peak / 2 ** 30 if sys.platform == "darwin" else peak / 2 ** 20
    except Exception:
        return None


def step_summary(name: str) -> str:
    """First paragraph of a step module's docstring (up to the first blank line), without the module name."""
    lines = []
    for line in (load_step(name).__doc__ or "").strip().splitlines():
        if not line.strip():
            break
        lines.append(line.strip())
    first = " ".join(lines)
    return first.split("--", 1)[1].strip() if "--" in first else first


def parse_steps(text: str) -> list[str]:
    """Turn the --steps value into module names; ValueError names any unknown step."""
    if text.strip().lower() == "all":
        return list(STEP_ORDER)
    names = [s.strip().replace("-", "_") for s in text.split(",") if s.strip()]
    unknown = [s for s in names if s not in STEP_ORDER]
    if unknown:
        raise ValueError(f"unknown step(s) {[cli_name(s) for s in unknown]}; "
                         f"known steps: {', '.join(cli_name(s) for s in STEP_ORDER)}")
    if not names:
        raise ValueError("no step named in --steps")
    return names


def build_parser() -> argparse.ArgumentParser:
    """The argparse parser of `python -m emproc.vem` (options: see the module header)."""
    ap = argparse.ArgumentParser(prog="python -m emproc.vem",
                                 description="vEmProc: generic readers and processing steps for volume electron microscopy data.")
    ap.add_argument("--config", help="YAML configuration file")
    ap.add_argument("--steps", default="all", help='comma-separated step names or "all" (default)')
    ap.add_argument("--list-steps", action="store_true", help="list the steps and exit")
    ap.add_argument("--session", default=None, help="session file to use instead of session.path")
    ap.add_argument("--tag", default=None, help="short name for output files instead of session.tag")
    ap.add_argument("--version", action="version", version=f"emproc.vem {__version__}")
    _prov.add_identical_bytes_argument(ap)
    return ap


def main(argv: list[str] | None = None) -> int:
    """Entry point; returns the process exit code (see the module header)."""
    ap = build_parser()
    args = ap.parse_args(argv)
    _prov.show_every_name()
    try:                                         # --identical-bytes / IMPROC_IDENTICAL_BYTES
        _prov.identical_bytes_switch(args.identical_bytes)
    except ValueError as err:
        print(f"error: {err}", file=sys.stderr)
        return 2
    if args.list_steps:
        for name in STEP_ORDER:
            print(f"{cli_name(name):<16s} {step_summary(name)}")
        return 0
    if not args.config:
        ap.print_usage(sys.stderr)
        print("error: --config is required (or use --list-steps)", file=sys.stderr)
        return 2
    try:
        steps = parse_steps(args.steps)
        explicit = args.steps.strip().lower() != "all"      # steps named one by one must all be configured
        cfg = load_config(args.config, session=args.session, tag=args.tag)
        todo = []
        for name in steps:
            if not cfg.has(name):
                if explicit:
                    raise ConfigError(f"step '{cli_name(name)}' is named in --steps but the configuration has no "
                                      f"'{name}' section; add the section or leave the step out of --steps")
                todo.append((name, False))
                continue
            cfg.check_step(name)                 # all problems are reported before anything runs
            todo.append((name, True))
        of_session = [name for name, present in todo if present and STEP_KEYS[name]["session"]]
        if of_session:
            cfg.check_tag(of_session)            # refused when the tag stands for another session (since 1.4.1)
    except (ConfigError, ValueError) as err:
        print(f"error: {err}", file=sys.stderr)
        return 2

    # A second run of the same step mixed its tables with this one (up to 1.4.2). Runs of other steps, or of sessions with other tags, do not meet.
    try:
        held = hold([(cfg.work_dir / name, mark_of(cfg, name)) for name, present in todo if present])
    except InUse as err:
        print(f"error: {err}", file=sys.stderr)
        return 2
    try:
        return run_steps(args, cfg, steps, todo)
    finally:
        release(held)


def mark_of(cfg, name: str) -> str:
    """The name under which a step marks its tables as unfinished: with the tag of the session when they have it, too."""
    return name + cfg.table_suffix if STEP_KEYS[name]["session"] else name


def file_state(path) -> tuple | None:
    """Size and time of the last change of a file; None when it cannot be seen."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    return st.st_size, st.st_mtime_ns


def run_steps(args, cfg, steps: list[str], todo: list) -> int:
    """Run the steps of a checked configuration, (name, in the configuration) each; returns the exit code."""
    # provenance: <work_dir>/<step>/improc_manifest.json per step that ran (work_dir holds step folders only)
    prov_roots = [cfg.work_dir / name for name, present in todo if present]
    _prov.start_run(args.config)
    _prov.note_settings(cfg.data, steps, args.session, args.tag)
    prov_before = _prov.snapshot_roots(prov_roots)
    results: list[tuple[str, str]] = []
    reads_session = any(present and STEP_KEYS[name]["session"] for name, present in todo)
    before = file_state(cfg.session_path) if reads_session else None
    for name, present in todo:
        shown = cli_name(name)
        if not present:
            print(f"\n=== step {shown}: SKIPPED (the configuration has no '{name}' section) ===")
            results.append((shown, "skipped"))
            continue
        print(f"\n=== step {shown} ===")
        t0 = time.time()
        mark = mark_of(cfg, name)
        marked = unfinished(cfg.work_dir / name, mark)
        try:
            begin(cfg.work_dir / name, mark)     # stays when the step ends with an error or is stopped (since 1.5)
            code = load_step(name).run(cfg)
            finish(cfg.work_dir / name, mark)
        except (UnsupportedSessionFormat, UnfinishedInventory) as err:  # a known limitation: one line, no traceback
            print(f"error: {err}")
            code = 1
            if isinstance(err, UnfinishedInventory) and not marked:      # refused before anything was written (known issue 505)
                finish(cfg.work_dir / name, mark)
        except Exception:                        # report, then go on with the remaining steps
            traceback.print_exc()
            code = 1
        status = {0: "ok", NOT_VERIFIED: "NOT VERIFIED", NOT_DECIDED: "NOT DECIDED"}.get(code, "FAILED")
        peak = peak_memory_gib()
        print(f"--- step {shown}: {status}; elapsed {time.time() - t0:.1f} s; peak memory so far "
              + (f"{peak:.2f} GiB" if peak is not None else "NOT MEASURED"))
        results.append((shown, status))
    changed = reads_session and file_state(cfg.session_path) != before
    if changed:                                  # Dragonfly saved it meanwhile: the steps read different states (since 1.5)
        print(f"\nFAILED: the session file {cfg.session_path} was changed while this run read it, so its tables can describe two states of the session: "
              "run the steps again when nobody saves it")
    elif reads_session and (older := cfg.tables_of_earlier_saves()):
        print(f"\nWARNING: the session was saved again after the tables of {', '.join(cli_name(s) for s in older)} had been made. They describe the earlier "
              f"state, and those of this run the present one: run --steps {','.join(cli_name(s) for s in older)} again before you compare them")
    print("\nsummary: " + ", ".join(f"{n} {r}" for n, r in results))
    manifests = _prov.write_run_manifests(prov_roots, prov_before, "vem", ",".join(cli_name(n) for n, _p in todo),
                                          status={cfg.work_dir / n: "FAILED" if changed and r == "ok" and STEP_KEYS[n]["session"] else r
                                                  for (n, _p), (_s, r) in zip(todo, results)})     # its tables describe two states of the session
    if manifests.failed:                         # since 1.2.0: a run without its manifest is not a complete run
        print(f"FAILED: {len(manifests.failed)} run manifest(s) not written (reason above); exit code 1")
        return 1
    if changed:
        return 1
    if not any(present for _n, present in todo):
        print("NOT VERIFIED: no step ran (the configuration has none of the step sections), so nothing was checked")
        return 1
    return 1 if any(r in ("FAILED", "NOT VERIFIED", "NOT DECIDED") for _n, r in results) else 0


if __name__ == "__main__":
    sys.exit(main())
