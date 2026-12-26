# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""Measure what verification costs: conversion time with its parts, and an unverified conversion of the same files.

Purpose : a reader deciding whether to use a verified conversion needs its price. Part 1 converts synthetic sources
          of growing size with the conversion function of LmProc and times (a) decode, hash and write, (b) the
          read-back with tifffile, (c) the read-back with Bio-Formats. Part 2 converts the public Leica files with
          the Bio-Formats command-line converter (bfconvert), which does no read-back, and compares its planes with
          the plane hashes that LmProc recorded for the same series.
Inputs  : --repo  a clone of ImProc at the tag described;  --data  the folder of fetch_open_data.py;
          --demo  the --out folder of run_open_data_demo.py (for the recorded plane hashes)
Outputs : <out>/timing_results.json
Fixed   : synthetic planes 2048 x 2048, 16-bit, Poisson counts on a smooth background, numpy seed 0; sizes 8, 32 and
          96 planes; Deflate level 6, 2 threads, as in the demonstration; every size converted --repeats times
          (default 3) and all times kept.
Run     : conda activate lmproc ; python paper/demo/run_timing.py --repo <clone> --data <data> --demo <demo out> --out <new folder OUTSIDE the clone>
Credit  : Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import argparse
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

CFG = {"tiff": {"compression": "zlib", "zlib_level": 6, "threads": 2, "tile": 512, "tile_above": 2048, "bigtiff_above_gb": 3.5},
       "render": {"max_png_px": 8192, "fl_percentiles": [1, 99.99], "tl_percentiles": [0.5, 99.5], "merges": {}, "single_channels": True}}


def synthetic_source(path, planes, rng):
    """A 16-bit Z stack that compresses like camera data: Poisson counts on a smooth background plus an offset."""
    import tifffile
    yy, xx = np.mgrid[0:2048, 0:2048].astype(np.float32)
    base = 40 + 400 * np.exp(-((yy - 1024) ** 2 + (xx - 1024) ** 2) / (2 * 500.0 ** 2))
    data = np.empty((planes, 2048, 2048), np.uint16)
    for z in range(planes):
        data[z] = rng.poisson(base * (0.6 + 0.4 * np.cos(z / 7.0) ** 2)).astype(np.uint16) + 100
    tifffile.imwrite(path, data, metadata={"axes": "ZYX", "PhysicalSizeX": 0.1, "PhysicalSizeY": 0.1, "PhysicalSizeZ": 0.3})
    return data.nbytes


def timed(fn, *args):
    t = time.perf_counter()
    r = fn(*args)
    return r, time.perf_counter() - t


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--repo", required=True)
    ap.add_argument("--data", required=True)
    ap.add_argument("--demo", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--planes", default="8,32,96")
    a = ap.parse_args(argv)
    repo, data, demo, out = (Path(x).resolve() for x in (a.repo, a.data, a.demo, a.out))
    if out == repo or repo in out.parents:
        raise SystemExit("refused: --out must be outside the clone")
    bfconvert = shutil.which("bfconvert")
    if not bfconvert:                                    # before part 1, whose times would be lost
        raise SystemExit("refused: no bfconvert on the PATH. Part 2 needs the command-line tools of Bio-Formats (conda package "
                         "bftools), which the environment of ImProc has up to 1.4.0")
    sys.path.insert(0, str(repo))
    import tifffile
    from lmproc import channels as ch
    from lmproc.bf import Source, start_jvm
    from lmproc.convert import convert_series, final_names, verify_with_bioformats, verify_with_tifffile  # noqa: F401
    start_jvm("1g")
    out.mkdir(parents=True, exist_ok=True)
    res = {"platform": platform.platform(), "cpu_count": os.cpu_count(), "scaling": [], "bfconvert": []}
    rng = np.random.default_rng(0)
    for planes in (int(x) for x in a.planes.split(",")):
        srcp = out / f"synthetic_{planes}.ome.tif"
        nbytes = synthetic_source(srcp, planes, rng)
        for rep_i in range(a.repeats):
            base = out / f"conv_{planes}_{rep_i}"
            with Source(str(srcp)) as s:
                info = s.series_info(0)
                row = dict(series=0, channels=json.dumps(ch.classify_generic(info)), enrich=json.dumps({}), path=str(srcp),
                           out_base="synthetic", out_tif=str(base / "tif/synthetic.ome.tif"), out_png_dir=str(base / "png"),
                           out_folder=base.name)
                rep, total = timed(convert_series, s, row, CFG, {}, {"lmproc": "timing"})
            names = rep["verification"]["bioformats_readback"]["checks"]["channel_names"]
            _, t_tif = timed(verify_with_tifffile, rep["output"], info, rep["plane_sha256"], info["size_y"], names)
            _, t_bf = timed(verify_with_bioformats, rep["output"], info, rep["plane_sha256"], info["size_y"], names)
            res["scaling"].append({"planes": planes, "uncompressed_MB": nbytes / 2 ** 20, "repeat": rep_i, "status": rep["status"],
                                   "output_MB": rep["output_bytes"] / 2 ** 20,
                                   "seconds_total": total, "seconds_decode_hash_write": rep["seconds"]["read_write"],
                                   "seconds_readback_tifffile": t_tif, "seconds_readback_bioformats": t_bf})
            shutil.rmtree(base)
        srcp.unlink()
    # ---- the public Leica series with bfconvert (no read-back), planes compared with the hashes LmProc recorded
    for cj in sorted((demo / "lm/run1/out").glob("*/meta/*.conversion.json")):
        d = json.loads(cj.read_text(encoding="utf-8"))
        dst = out / "bfconvert" / (cj.name[:-len(".conversion.json")] + ".ome.tif")
        dst.parent.mkdir(parents=True, exist_ok=True)
        t = time.perf_counter()
        p = subprocess.run([bfconvert, "-series", str(d["source_series"]), "-compression", "zlib", "-overwrite", "-no-upgrade",
                            d["source"], str(dst)], capture_output=True, text=True)
        sec = time.perf_counter() - t
        equal = None
        if p.returncode == 0 and dst.is_file():
            with tifffile.TiffFile(dst) as tf:
                got = [hashlib.sha256(np.ascontiguousarray(pg.asarray()).tobytes()).hexdigest() for pg in tf.pages]
            equal = got == d["plane_sha256"]
        res["bfconvert"].append({"series": f"{Path(d['source']).name}:{d['series_info']['name']}", "exit_code": p.returncode,
                                 "seconds_bfconvert_with_jvm_start": sec, "seconds_lmproc_convert": d["seconds"]["total"],
                                 "seconds_lmproc_decode_hash_write": d["seconds"]["read_write"],
                                 "uncompressed_MB": d["uncompressed_bytes"] / 2 ** 20, "planes": len(d["plane_sha256"]),
                                 "planes_equal_to_lmproc_hashes": equal})
    (out / "timing_results.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    for r in res["scaling"]:
        print({k: (round(v, 2) if isinstance(v, float) else v) for k, v in r.items()})
    for r in res["bfconvert"]:
        print({k: (round(v, 2) if isinstance(v, float) else v) for k, v in r.items()})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
