# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""Run ImProc 1.0.0 on the synthetic inputs of its own test suites and record what happened.

Purpose : a demonstration that any reader can repeat offline, with no microscope data. It builds the synthetic
          source trees that the unit tests use, runs the command lines on them, and records exit codes, counts,
          run times and the result of re-checking every run manifest. It also runs three cases that must NOT pass:
          a truncated MRC volume, a configuration with an unfilled placeholder, and a plane hash that does not match.
Inputs  : a clone of ImProc at tag v1.0.0 (argument --repo); nothing else. All inputs are generated here.
Outputs : <out>/<arm>/...   the runs' own outputs;   <out>/demo_results_<arm>.json   the record used by the figures.
Fixed   : the generators' own seeds (tests/emproc/sem/synth.py, tests/emproc/vem/synth.py); numpy seed 0 for the
          light-microscopy source (2 time points x 4 slices x 3 channels, 64 x 80 pixels, 0.325 um per pixel).
Run     : conda activate emproc ; python run_synthetic_demo.py --repo <clone> --out <new folder outside the clone> --arm em
          conda activate lmproc ; python run_synthetic_demo.py --repo <clone> --out <same folder> --arm lm
Credit  : Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import argparse
import importlib.util
import json
import os
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

ap = argparse.ArgumentParser()
ap.add_argument("--repo", required=True)
ap.add_argument("--out", required=True)
ap.add_argument("--arm", choices=["em", "lm"], required=True)
a = ap.parse_args()
REPO, OUT = Path(a.repo).resolve(), Path(a.out).resolve()
assert REPO not in OUT.parents and OUT != REPO, "the output folder must be outside the clone"
sys.path.insert(0, str(REPO))
import yaml  # noqa: E402


def load(name, path):
    """Import a test helper module from its file, under a name of its own."""
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def cli(module, *args):
    """python -m <module> <args> from the clone, in a fresh interpreter: exit code, seconds, last output lines."""
    env = dict(os.environ, PYTHONPATH=str(REPO))
    t = time.time()
    p = subprocess.run([sys.executable, "-m", module, *args], cwd=str(REPO), env=env, capture_output=True, text=True)
    return {"command": f"python -m {module} --steps {args[-1]}", "exit_code": p.returncode,
            "seconds": round(time.time() - t, 1), "tail": (p.stdout + p.stderr).strip().splitlines()[-4:]}


def census(folder):
    """What a run wrote: files by extension, and every manifest re-checked against the files on disk."""
    from improc import provenance as pv
    files = [p for p in Path(folder).rglob("*") if p.is_file()]
    manifests = [p for p in files if p.name == "improc_manifest.json"]
    listed = changed = 0
    for m in manifests:
        listed += json.loads(m.read_text(encoding="utf-8"))["n_files"]
        changed += len(pv.verify_manifest(m))
    ext = Counter(".ome.tif" if p.name.endswith(".ome.tif") else p.suffix for p in files)
    return {"files_by_extension": dict(ext.most_common()), "manifests": len(manifests),
            "files_listed_in_manifests": listed, "files_missing_or_changed": changed}


res = {"arm": a.arm}
if a.arm == "em":
    # ---------------- SEmProc: the standard synthetic tree of the tests (Zeiss SmartSEM and Hitachi SU look-alikes)
    H = load("sem_helpers", REPO / "tests/emproc/sem/_helpers.py")
    src, work = OUT / "sem/source", OUT / "sem/work"
    src.mkdir(parents=True, exist_ok=True)
    H.build_tree(src)
    before = H.census(src)
    cfg = H.write_config(OUT / "sem/pipeline.yaml", [src], work)
    res["sem_run"] = cli("emproc.sem", "--config", str(cfg), "--steps", "all")
    res["sem_sources_unchanged"] = H.census(src) == before
    res["sem_outputs"] = census(work)
    bad = OUT / "sem/placeholder.yaml"
    bad.write_text(yaml.safe_dump({"sources": ["<source folder>"], "work_dir": str(OUT / "sem/work2")}))
    res["sem_placeholder_config"] = cli("emproc.sem", "--config", str(bad), "--steps", "all")
    # ---------------- vEmProc: synthetic session, true-Z volume with sidecar, a truncated MRC, an STL box
    V = load("vem_synth", REPO / "tests/emproc/vem/synth.py")
    ds = V.write_dataset(OUT / "vem")
    work = OUT / "vem/work"
    cfgd = V.config_dict(ds, work, export=True)
    cfg = OUT / "vem/pipeline.yaml"
    cfg.write_text(yaml.safe_dump(json.loads(json.dumps(cfgd, default=str)), sort_keys=False))
    res["vem_steps"] = {}
    for step in ["inventory", "mrc", "truez", "session-index", "session-read", "export-compare", "morpho", "traced",
                 "versions", "mesh"]:
        res["vem_steps"][step] = cli("emproc.vem", "--config", str(cfg), "--steps", step)
    res["vem_outputs"] = census(work)
else:
    # ---------------- LmProc: conversion and rendering of a synthetic multi-dimensional source, as in the unit test
    import numpy as np
    import tifffile
    from lmproc.bf import Source, start_jvm
    from lmproc import channels as ch, render as rd
    from lmproc.convert import convert_series, verify_with_tifffile
    start_jvm("512m")
    lm = OUT / "lm"
    lm.mkdir(parents=True, exist_ok=True)
    data = np.random.default_rng(0).integers(0, 4095, size=(2, 4, 3, 64, 80), dtype=np.uint16)       # T Z C Y X
    yy, xx = np.mgrid[0:64, 0:80]                                             # one blob per channel, so the PNG shows structure
    for c, (cy, cx) in enumerate(((20, 22), (32, 44), (44, 60))):
        data[:, :, c] = (data[:, :, c] // 8 + 3400 * np.exp(-((yy - cy) ** 2 + (xx - cx) ** 2) / 90.0)).astype(np.uint16)
    srcp = lm / "synthetic_source.ome.tif"
    tifffile.imwrite(srcp, data, metadata={"axes": "TZCYX", "PhysicalSizeX": 0.325, "PhysicalSizeY": 0.325,
                                           "PhysicalSizeZ": 0.5, "Channel": {"Name": ["DIC SD", "mCh SD", "GFP SD"]}})
    cfg = {"tiff": {"compression": "zlib", "zlib_level": 6, "threads": 2, "tile": 512, "tile_above": 2048,
                    "bigtiff_above_gb": 3.5},
           "render": {"max_png_px": 8192, "fl_percentiles": [1, 99.99], "tl_percentiles": [0.5, 99.5],
                      "merges": {"green_red": {"colours": ["green", "red"]}, "merge_all": {"colours": ["*", "TL"]}},
                      "single_channels": True}}
    t = time.time()
    with Source(str(srcp)) as s:
        info = s.series_info(0)
        base = lm / "out/2030_01_01_Ab_demo"
        row = dict(series=0, channels=json.dumps(ch.classify_generic(info)), enrich=json.dumps({}), path=str(srcp),
                   out_base="synthetic", out_tif=str(base / "tif/synthetic.ome.tif"), out_png_dir=str(base / "png"),
                   out_folder="2030_01_01_Ab_demo")
        rep = convert_series(s, row, cfg, {}, {"lmproc": "demo"})
    v = rep["verification"]
    bars, nobars = [], []
    pngs, _skipped = rd.render_series(row, cfg, {"lmproc": "demo"}, bars=bars, bars_missing=nobars)
    wrong = ["0" * 64] * info["image_count"]
    res["lm_convert"] = {"status": rep["status"], "seconds": round(time.time() - t, 1), "planes": info["image_count"],
                         "planes_identical_tifffile": v["checks"]["planes_identical"],
                         "planes_identical_bioformats": v["bioformats_readback"]["checks"]["planes_identical"],
                         "ome_xml_schema_valid": v["ome_xml_schema_valid"],
                         "array_equal_to_generator": bool(np.array_equal(tifffile.imread(rep["output"]).reshape(data.shape), data))}
    res["lm_render"] = {"pngs": len({x["png"] for x in pngs}), "scale_bars": len(bars), "pngs_without_bar": len(nobars),
                        "um_per_px_in_png": sorted({round(b["um_per_px_png"], 6) for b in bars}),
                        "example_png": next(x["png"] for x in pngs if "merge_all" in x["variant"])}
    res["lm_wrong_hash_is_refused"] = verify_with_tifffile(str(srcp), info, wrong, info["size_y"], [])["passed"] is False

(OUT / f"demo_results_{a.arm}.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
print(json.dumps(res, indent=1)[:7000])
