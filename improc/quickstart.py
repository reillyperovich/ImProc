# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
improc.quickstart -- `python -m improc quickstart <folder>`: a first run on synthetic data, offline.

Purpose
    Show a new user, in one command and without any microscope data or download, that the installation converts
    and verifies. In a folder the user names (new or empty, outside the code folder) it:
      sem  builds the synthetic SEM source tree of the SEmProc unit tests (emproc.sem.synthetic.build_tree: Zeiss
           SmartSEM and Hitachi SU look-alikes, a duplicate, a stack, files that are not micrographs), runs
           `python -m emproc.sem --steps all` on it (catalog, convert, render, analyse, report) and checks the
           result folder with `python -m improc verify`;
      lm   writes a synthetic multi-dimensional OME-TIFF source like those of the LmProc unit tests (2 time points,
           3 z-slices, 2 channels, 64 x 80 pixels, numpy seed 7), converts it with the LmProc conversion (with both
           read-backs: tifffile and Bio-Formats), renders it, writes the run manifest and checks it with
           `python -m improc verify`.
    Each arm runs only where it can (LmProc: its packages, Java and the Bio-Formats jar, as in the lmproc
    environment; SEmProc: its packages, as in the emproc environment); `--arm` chooses. Every builder of the
    synthetic inputs is part of the package (emproc.sem.synthetic, synthetic_lm_source below; since
    1.2.0), so the quick start runs from a clone and from an installed package alike.
Outputs (all inside <folder>)
    sem/source/, sem/pipeline.yaml, sem/work/ (the SEmProc outputs and their run manifest), sem/console.txt;
    lm/source/synthetic_source.ome.tif, lm/out/ (OME-TIFF, PNGs, conversion record, run manifest).
Exit code
    0 every arm that ran converted its inputs and the verification found every file as written;
    1 a conversion, a read-back or the verification failed;
    2 wrong command line (including a value of IMPROC_IDENTICAL_BYTES other than 0 or 1); the folder exists
      and is not empty, or lies inside the code folder; no arm can run in this environment, or Java could not be
      started for LmProc.
Network: none. Nothing outside <folder> is written, except the install id of the provenance record
(docs/PROVENANCE.md).
Credit: Reilly J. Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

from improc import provenance as pv
from improc import resources as rs

ARMS = ("sem", "lm")


class Refused(Exception):
    """The quick start cannot run as asked (exit code 2)."""


def repo_root() -> Path:
    return Path(rs.REPO_ROOT)


def check_folder(folder: Path) -> Path:
    """The folder resolved; Refused if it lies inside the code folder or is a non-empty folder or a file."""
    folder = Path(folder).expanduser().resolve()
    if rs.inside_code(str(folder)):
        raise Refused(f"{folder} lies inside the code folder ({rs.REPO_ROOT}); name a folder outside it")
    if folder.exists() and (not folder.is_dir() or any(folder.iterdir())):
        raise Refused(f"{folder} exists and is not an empty folder; name a new or empty folder")
    return folder


def arm_problem(arm: str) -> str | None:
    """None if `arm` can run here, else the reason: its packages can be imported, and for LmProc the Bio-Formats
    jar and a Java runtime are found (a pip installation has JPype but neither of them; environment-lmproc.yml has
    Java, and `python -m lmproc.tools.get_bioformats` fetches the jar). Java itself is started only by the run."""
    mods = {"sem": ("emproc.sem.cli", "emproc.sem.synthetic", "tifffile", "yaml", "numpy"),
            "lm": ("lmproc.convert", "lmproc.render", "jpype", "tifffile", "yaml", "numpy")}[arm]
    for m in mods:
        try:
            if importlib.util.find_spec(m) is None:
                return f"module {m} not found"
        except (ImportError, ValueError) as err:
            return f"module {m} not importable ({err})"
    if arm == "lm":
        try:
            from lmproc.bf import find_bioformats_jar, find_jvm
            find_bioformats_jar()
            if not os.path.isfile(find_jvm()):
                return "no Java runtime found (environment-lmproc.yml installs one)"
        except Exception as err:                                   # FileNotFoundError, JPype's JVMNotFoundException
            return ("Java (environment-lmproc.yml) and Bio-Formats (python -m lmproc.tools.get_bioformats) are needed: "
                    f"{type(err).__name__}: {err}")
    return None


def _verify(folder: Path) -> int:
    from improc import cli
    import argparse
    return cli.verify(argparse.Namespace(target=str(folder), include_superseded=False))


def run_sem(folder: Path) -> dict:
    """Synthetic SEM tree -> `python -m emproc.sem --steps all` -> verify. Returns {exit_code, verify, ...}."""
    from emproc.sem import synthetic
    root = repo_root()
    base = folder / "sem"
    src, work = base / "source", base / "work"
    src.mkdir(parents=True)
    synthetic.build_tree(src)
    cfg = synthetic.write_config(base / "pipeline.yaml", [src], work)
    env = dict(os.environ)
    env.pop("PYTHONSAFEPATH", None)
    # the folder that holds improc/ (a clone, or site-packages of an installation) first, so that the run uses the
    # same code as this command; started in the quick-start folder, so that nothing can land in the code folder
    env["PYTHONPATH"] = str(root) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    print(f"[sem] python -m emproc.sem --config {cfg.name} --steps all   (synthetic SEM tree in sem/source)", flush=True)
    p = subprocess.run([sys.executable, "-m", "emproc.sem", "--config", str(cfg), "--steps", "all"], cwd=str(base),
                       env=env, capture_output=True, text=True)
    (base / "console.txt").write_text(p.stdout + p.stderr, encoding="utf-8")
    for line in [x for x in (p.stdout + p.stderr).strip().splitlines() if x.strip()][-2:]:
        print(f"[sem]   {line}")
    print("[sem] python -m improc verify sem/work", flush=True)
    code = _verify(work) if work.is_dir() else 2
    return {"exit_code": p.returncode, "verify": code}


def synthetic_lm_source(path):
    """Write a TZCYX uint16 OME-TIFF (2 x 3 x 2 x 64 x 80, numpy seed 7, a brighter block in channel 0, 0.25 um
    pixels, 1 um steps, channels GFP and mCh) to `path`; returns the array. tests/lmproc/test_identical_bytes.py
    takes its source from here. The UUID is fixed: tifffile writes another one into every file (up to 1.4.0, two quick starts
    with --identical-bytes gave another OME-TIFF, because their sources differed)."""
    import numpy as np
    import tifffile
    rng = np.random.default_rng(7)
    data = rng.integers(0, 3000, size=(2, 3, 2, 64, 80), dtype=np.uint16)
    data[:, :, 0, 20:40, 20:50] += 900
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tifffile.imwrite(path, data, metadata={"axes": "TZCYX", "PhysicalSizeX": 0.25, "PhysicalSizeY": 0.25,
                                           "PhysicalSizeZ": 1.0, "Channel": {"Name": ["GFP", "mCh"]},
                                           "UUID": "6f1c0f0e-3b7a-5d52-9c1e-1f2a4b7c8d90"})
    return data


def run_lm(folder: Path) -> dict:
    """Synthetic OME-TIFF -> LmProc convert (both read-backs) and render -> run manifest -> verify."""
    import yaml
    base = folder / "lm"
    src = base / "source" / "synthetic_source.ome.tif"
    out = base / "out"
    synthetic_lm_source(src)
    from lmproc import channels as ch
    from lmproc import render as rd
    from lmproc.bf import GET_BIOFORMATS, Source, bf_version, not_the_tested_bioformats, start_jvm
    from lmproc.convert import convert_series
    try:
        start_jvm("512m")
    except Exception as err:                                       # no Java or no Bio-Formats jar
        raise Refused(f"LmProc needs Java (environment-lmproc.yml) and Bio-Formats ({GET_BIOFORMATS}): "
                      f"{type(err).__name__}: {err}")
    other_release = not_the_tested_bioformats(bf_version())
    if other_release:                                              # this command is the check of an installation
        print(f"[lm] WARNING: {other_release}", file=sys.stderr, flush=True)
    with open(rs.require("config/lmproc/pipeline.example.yaml"), encoding="utf-8") as fh:
        cfg = yaml.safe_load(fh)
    cfg["tiff"].update(threads=2)
    cfg["render"].update(merges={"green_red": {"colours": ["green", "red"]}}, single_channels=True)
    pv.start_run(None)
    before = pv.snapshot_roots([out])
    sess = out / "2030_01_01_Ab_quickstart"
    print("[lm] convert and render a synthetic OME-TIFF (2 time points, 3 z-slices, 2 channels)", flush=True)
    with Source(str(src)) as s:
        info = s.series_info(0)
        row = dict(series=0, channels=json.dumps(ch.classify_generic(info)), enrich=json.dumps({}), path=str(src),
                   out_base="synthetic", out_tif=str(sess / "tif" / "synthetic.ome.tif"),
                   out_png_dir=str(sess / "png"), out_folder=sess.name, name="synthetic", series_class="raw",
                   action="convert")
        rep = convert_series(s, row, cfg, {}, {"lmproc": "quickstart"})
    ok = rep.get("status") == "ok"
    v = rep.get("verification") or {}
    def planes(checks):                                            # [identical, total] in the verification record
        x = (checks or {}).get("planes_identical")
        return f"{x[0]}/{x[1]}" if isinstance(x, (list, tuple)) and len(x) == 2 else str(x)
    print(f"[lm]   convert: {rep.get('status')}; planes identical on read-back: tifffile {planes(v.get('checks'))}, "
          f"Bio-Formats {planes((v.get('bioformats_readback') or {}).get('checks'))}", flush=True)
    if ok:
        pngs, _skipped = rd.render_series(row, cfg, {"lmproc": "quickstart"})
        print(f"[lm]   render: {len({x['png'] for x in pngs})} PNG files", flush=True)
    written = pv.write_run_manifests([out], before, "lmproc", "quickstart.convert,render")
    if written.failed:
        return {"exit_code": 1, "verify": 2}
    print("[lm] python -m improc verify lm/out", flush=True)
    return {"exit_code": 0 if ok else 1, "verify": _verify(out)}


def main(folder: str, arm: str = "auto", identical_bytes: bool = False) -> int:
    """`python -m improc quickstart`; returns the exit code (module header). identical_bytes: --identical-bytes
    (sets IMPROC_IDENTICAL_BYTES=1, which the SEmProc run started here inherits)."""
    try:
        try:
            pv.identical_bytes_switch(identical_bytes)
        except ValueError as err:
            raise Refused(str(err)) from None
        target = check_folder(Path(folder))
        arms = list(ARMS) if arm == "auto" else [arm]
        problems = {a: arm_problem(a) for a in arms}
        runnable = [a for a in arms if problems[a] is None]
        for a in arms:
            if problems[a]:
                print(f"[{a}] not run in this environment: {problems[a]}")
        if not runnable:
            raise Refused("no arm can run in this environment: activate the lmproc or the emproc environment "
                          "(environment-lmproc.yml, environment-emproc.yml)")
        target.mkdir(parents=True, exist_ok=True)
        results = {}
        for a in runnable:
            results[a] = run_sem(target) if a == "sem" else run_lm(target)
    except Refused as err:
        print(f"python -m improc quickstart: refused: {err}", file=sys.stderr)
        return 2
    bad = [a for a, r in results.items() if r["exit_code"] != 0 or r["verify"] != 0]
    for a, r in results.items():
        print(f"quickstart {a}: run exit code {r['exit_code']}, verify exit code {r['verify']}")
    print(f"quickstart: {', '.join(results)} in {target}: " + ("OK" if not bad else f"FAILED ({', '.join(bad)})"))
    if not bad:
        print("Next: copy a configuration template with `python -m improc templates --list`, and see RUNNING.md.")
    return 1 if bad else 0
