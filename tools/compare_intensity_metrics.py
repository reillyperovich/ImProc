# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
Compare `lmproc.qc intensity-metrics` of this clone with that of another version, on random made-up images.

Purpose
    Since 1.4.2 the step reads the planes one at a time (KNOWN_ISSUES 259). Every number has to stay the one of 1.4.1. This
    script makes random OME-TIFFs, runs `process_item` of both versions on each, and compares the two results: every value of the
    JSON (as text, so to the last digit; only the run time `seconds` is left out), every array of the .npz (values, data type and
    order), and, where a version refuses an image, the text of the error.
Images
    1 to 4 channels, 1 to 6 planes in Z, 1 to 4 time points, 1 x 1 to 60 x 60 pixels (now and then more pixels than one block of
    the new code); uint8, uint16, int8, int16, float32 with NaN; noise, constant and empty (all 0) channels, few grey values, whole
    range, saturated, sparse; transmitted channels, channels that the table of `analyse` lacks, photon-counting detectors,
    deconvolved data; RGB; compressed and not.
How to run (environment lmproc, from the repository root)
    git show v1.4.1:lmproc/qc/intensity_metrics.py > /tmp/old_intensity_metrics.py
    python -m tools.compare_intensity_metrics /tmp/old_intensity_metrics.py --images 1000 --seed 1
Exit code
    0 all equal; 1 at least one difference (each is named, with the seed that makes the image again).
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import argparse
import collections
import contextlib
import importlib.util
import io
import json
import os
import sys
import tempfile
import warnings

import numpy as np
import pandas as pd
import tifffile

from lmproc.qc import intensity_metrics as new

CLASSES = ("blue", "green", "yellow", "red")


def load(path: str):
    spec = importlib.util.spec_from_file_location("other_intensity_metrics", path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def channel(rng, dtype, shape, kind):
    """One channel of random grey values, (planes, Y, X)."""
    if dtype.kind == "f":
        a = rng.normal(100, 30, shape)
        if kind == "nan":
            a[rng.random(shape) < 0.1] = np.nan
        return a.astype(dtype)
    top = np.iinfo(dtype).max
    if kind == "empty":
        a = np.zeros(shape)
    elif kind == "constant":
        a = np.full(shape, rng.integers(0, top + 1))
    elif kind == "few":
        a = rng.integers(0, 4, shape)
    elif kind == "range":
        a = rng.integers(0, top + 1, shape)
    elif kind == "sparse":
        a = np.where(rng.random(shape) < 0.02, top, rng.integers(0, 3, shape))
    elif kind == "negative":
        a = rng.integers(np.iinfo(dtype).min, top + 1, shape)
    else:                                                    # noise with a bright square, as tissue on background
        a = rng.poisson(min(top / 4, 100), shape).astype(float)
        y, x = rng.integers(1, shape[1] + 1), rng.integers(1, shape[2] + 1)
        a[:, :y, :x] += rng.uniform(0, 1.2) * top * rng.random((shape[0], 1, 1))
    return np.clip(a, np.iinfo(dtype).min, top).astype(dtype)


def make_image(folder: str, seed: int):
    """(row of table 04, rows of table 03, what the image is) for the random image of this seed."""
    rng = np.random.default_rng(seed)
    dtype = np.dtype(rng.choice(["uint8", "uint16", "uint16", "uint16", "int16", "int8", "float32"], p=[.2, .25, .25, .2, .06, .02, .02]))
    big = rng.random() < 0.02                                # more pixels in one plane than BLOCK
    c, z, t = int(rng.integers(1, 5)), int(rng.choice([1, 1, 2, 3, 6])), int(rng.choice([1, 1, 1, 2, 4]))
    y, x = (600, 700) if big else (int(n) for n in rng.integers(1, 61, 2))
    rgb = dtype.kind == "u" and rng.random() < 0.05
    tif, comp = os.path.join(folder, "x.ome.tif"), rng.choice(["", "zlib"])
    kinds = ["rgb"]
    if rgb:
        data = rng.integers(0, np.iinfo(dtype).max + 1, (z, y, x, 3)).astype(dtype)
        tifffile.imwrite(tif, data, ome=True, photometric="rgb", metadata={"axes": "ZYXS"}, compression=comp or None)
        keys = ["0:R", "0:G", "0:B"]
    else:
        names = ["tissue", "tissue", "tissue", "empty", "constant", "few", "range", "sparse"]
        kinds = [("nan" if dtype.kind == "f" else "negative" if dtype.kind == "i" and rng.random() < 0.3 else str(rng.choice(names))) for _ in range(c)]
        data = np.stack([channel(rng, dtype, (t * z, y, x), k).reshape(t, z, y, x) for k in kinds], axis=1)      # T C Z Y X
        tifffile.imwrite(tif, data, ome=True, photometric="minisblack", metadata={"axes": "TCZYX"}, compression=comp or None)
        keys = list(range(c))
    rows, acq = [], []
    for k in keys:
        if rng.random() < 0.05 and len(keys) > 1:            # not in the table of `analyse`
            continue
        det = rng.choice(["camera", "photon_counting", "integrating", "unknown"], p=[.5, .3, .1, .1])
        for pop in ("all_voxels", "mip"):
            rows.append(dict(channel=k, name=f"ch{k}", role="FL", detector_class=det, population=pop, mean=1.0, median=2.0, saturated_n=0,
                             background_method="1st percentile (deconvolved)" if rng.random() < 0.1 else "1st percentile",
                             **({"saturation_value": float(rng.integers(3, 5000))} if seed % 3 == 0 else {})))
    for k in [] if rgb else keys:
        if rng.random() < 0.9:                               # else a transmitted channel: not in the rows of table 03 that the step takes
            acq.append(dict(item_id="i1", channel=k, name=f"ch{k}", em_class=CLASSES[k], exposure_s=float(rng.choice([0, 0.05, 1.5, np.nan]))))
    if len({str(r.get("saturation_value")) for r in rows}) > 1:
        for r in rows:
            r["saturation_value"] = rows[0]["saturation_value"]
    pd.DataFrame(rows, columns=None if rows else ["channel", "population"]).to_csv(os.path.join(folder, "x__intensity_stats.csv"), index=False)
    row = dict(item_id="i1", tif_path=tif, analysis_dir=folder, image_name="x", assessability="assessable")
    acq = pd.DataFrame(acq, columns=["item_id", "channel", "name", "em_class", "exposure_s"])
    return row, acq, f"{dtype} C{len(keys)} Z{z} T{t} {y}x{x} {'+'.join(kinds)}"


def outcome(module, row, acq, cache):
    """(result as text without the run time, arrays) or (error as text, None)."""
    os.makedirs(cache, exist_ok=True)
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            res = module.process_item(row, acq, cache, True)
    except Exception as e:                                   # noqa: BLE001 - the error itself is compared
        return f"{type(e).__name__}: {e}", None
    res.pop("seconds")
    with open(os.path.join(cache, "i1.json"), encoding="utf8") as fh:
        stored = json.load(fh)
    stored.pop("seconds")
    with np.load(os.path.join(cache, "i1.npz")) as f:
        arrays = [(k, f[k].dtype.str, f[k].shape, f[k].tobytes()) for k in f.files]
    return json.dumps(res) + json.dumps(stored), arrays


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("other", help="intensity_metrics.py of the other version")
    ap.add_argument("--images", type=int, default=1000)
    ap.add_argument("--seed", type=int, default=1, help="seed of the first image; the others follow")
    a = ap.parse_args(argv)
    other, differ, count = load(a.other), 0, collections.Counter()
    warnings.simplefilter("ignore")
    for seed in range(a.seed, a.seed + a.images):
        with tempfile.TemporaryDirectory() as d:
            row, acq, what = make_image(d, seed)
            one, two = (outcome(m, row, acq, os.path.join(d, n)) for m, n in ((other, "a"), (new, "b")))
            res = None if one[1] is None else json.JSONDecoder().raw_decode(one[0])[0]
            count["images"] += 1
            count["refused by the other version: " + one[0].split(":")[0]] += res is None
            if res:
                count["metric rows"] += len(res["metrics"])
                count["ratio rows"] += len(res["ratios"])
                count["ratio rows with a median"] += sum(r["median_pixel_ratio"] is not None for r in res["ratios"])
                count["ratio rows with two backgrounds"] += sum(r["median_pixel_ratio"] != r["median_pixel_ratio_popbg"] for r in res["ratios"])
                count["images with an empty mask"] += bool(res["mask"]) and not res["mask"]["mask_n_pixels"]
                count["RGB images"] += res["is_rgb"]
            if one != two:
                differ += 1
                print(f"DIFFERENT seed {seed}: {what}\n   other {one[0][:300]}\n   this  {two[0][:300]}", flush=True)
    for k, n in sorted(count.items()):
        if n:
            print(f"{n:8d} {k}")
    print(f"{differ} of {a.images} images differ")
    return 1 if differ else 0


if __name__ == "__main__":
    sys.exit(main())
