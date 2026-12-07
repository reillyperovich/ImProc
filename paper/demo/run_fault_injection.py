# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""Damage converted files on purpose and record which check notices: a fault-injection test of the verification.

Purpose : a check is only worth describing if it is known what it catches and what it lets through. This script
          takes the OME-TIFF files written by run_open_data_demo.py (light-microscopy arm), makes a damaged copy of
          each for every fault class below, and asks three questions of every copy:
            1. do two ordinary readers (tifffile, Bio-Formats) still open and decode it without an error?
               If yes, a workflow without verification would carry on with the damaged file.
            2. does the read-back verification of LmProc, run with the plane hashes recorded at conversion,
               reject it (tifffile reader; Bio-Formats reader)?
            3. does the SHA-256 of the file differ from the one in the run manifest?
          Two controls must NOT be rejected by the read-back: a byte-identical copy, and a copy with the same pixels
          and the same OME-XML stored without compression (other bytes, so the manifest must report it as changed).
Fault classes (pixels): bit_flip (one bit of one pixel), plus_one (one plane + 1), plane_swap (two planes exchanged),
          plane_drop (last plane removed), lsb_zeroed (lowest bit of every pixel cleared), jpeg_q90 (8-bit planes
          passed through JPEG quality 90 and stored again). (bytes): truncate (file cut to 50-99 %), byte_flip (one
          bit at a random offset; the part of the file that the offset lies in is recorded). (metadata only):
          pixel_size_x2 (PhysicalSizeX doubled), channel_renamed.
Inputs  : --repo  a clone of ImProc at the tag described;  --demo  the --out folder of run_open_data_demo.py
Outputs : <out>/fault_injection_results.json   one row per trial and the counts per fault class
Fixed   : seeds 0..N-1 per series for the faults that involve a random choice (bit_flip, plus_one, plane_swap,
          truncate, byte_flip; N = --seeds, default 10; 3 for series above 32 MB uncompressed); one copy per series
          for the faults that have no random choice and for the controls. The random choices of a trial come from
          numpy.random.default_rng seeded with SHA-256(series, fault, seed).
Run     : conda activate lmproc ; python paper/demo/run_fault_injection.py --repo <clone> --demo <demo out> --out <new folder OUTSIDE the clone>
Credit  : Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import argparse
import hashlib
import io
import json
import re
import shutil
import sys
import time
from pathlib import Path

import numpy as np

PIXEL_FAULTS = ["bit_flip", "plus_one", "plane_swap", "plane_drop", "lsb_zeroed", "jpeg_q90"]
BYTE_FAULTS = ["truncate", "byte_flip"]
META_FAULTS = ["pixel_size_x2", "channel_renamed"]
CONTROLS = ["control_copy", "control_recompressed"]
FAULTS = CONTROLS + PIXEL_FAULTS + BYTE_FAULTS + META_FAULTS
# Faults with no random choice give the same damaged copy for every seed, so they are made once per series:
# repeating them would count one observation many times.
ONCE_PER_SERIES = set(CONTROLS) | {"plane_drop", "lsb_zeroed", "jpeg_q90", "pixel_size_x2", "channel_renamed"}


def sha256_file(path, chunk=1 << 24):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                return h.hexdigest()
            h.update(b)


def rng_for(series, fault, seed):
    """A generator that depends only on the names, so a trial can be repeated on its own."""
    return np.random.default_rng(int.from_bytes(hashlib.sha256(f"{series}|{fault}|{seed}".encode()).digest()[:8], "little"))


def read_planes(path):
    import tifffile
    with tifffile.TiffFile(path) as tf:
        return [p.asarray() for p in tf.pages], tf.ome_metadata


def write_planes(path, planes, xml, compression="zlib"):
    """Planes and OME-XML written the way the conversion writes them: one IFD per plane, Deflate, XML in the first."""
    import tifffile
    with tifffile.TiffWriter(path, bigtiff=False, ome=False, byteorder="<") as tw:
        for k, a in enumerate(planes):                    # the XML goes in as UTF-8 bytes, as the conversion writes it
            tw.write(a, description=xml.encode("utf-8") if k == 0 else None, compression=compression, metadata=None,
                     contiguous=False, photometric="minisblack", software="lmproc")


def mutate_pixels(fault, planes, rng):
    """The damaged list of planes for a pixel fault, or None when the fault cannot be applied to this series."""
    planes = [p.copy() for p in planes]
    n = len(planes)
    if fault == "bit_flip":
        k = int(rng.integers(n))
        y, x = (int(rng.integers(s)) for s in planes[k].shape[-2:])
        bit = int(rng.integers(planes[k].dtype.itemsize * 8))
        planes[k][..., y, x] ^= planes[k].dtype.type(1 << bit)
    elif fault == "plus_one":
        k = int(rng.integers(n))
        planes[k] = (planes[k] + planes[k].dtype.type(1)).astype(planes[k].dtype)
    elif fault == "plane_swap":
        pairs = [(i, j) for i in range(n) for j in range(i + 1, n) if not np.array_equal(planes[i], planes[j])]
        if not pairs:
            return None
        i, j = pairs[int(rng.integers(len(pairs)))]
        planes[i], planes[j] = planes[j], planes[i]
    elif fault == "plane_drop":
        if n < 2:
            return None
        planes = planes[:-1]
    elif fault == "lsb_zeroed":
        if not any((p & 1).any() for p in planes):
            return None
        planes = [(p & ~p.dtype.type(1)).astype(p.dtype) for p in planes]
    elif fault == "jpeg_q90":
        from PIL import Image
        if planes[0].dtype != np.uint8 or planes[0].ndim != 2:
            return None
        out = []
        for p in planes:
            buf = io.BytesIO()
            Image.fromarray(p).save(buf, format="JPEG", quality=90)
            out.append(np.array(Image.open(io.BytesIO(buf.getvalue()))))
        if all(np.array_equal(a, b) for a, b in zip(out, planes)):
            return None
        planes = out
    return planes


def mutate_xml(fault, xml):
    if fault == "pixel_size_x2":
        m = re.search(r'PhysicalSizeX="([0-9.eE+-]+)"', xml)
        return None if not m else xml[:m.start(1)] + repr(float(m.group(1)) * 2) + xml[m.end(1):]
    if fault == "channel_renamed":
        m = re.search(r'<Channel\b[^>]*?\bName="([^"]+)"', xml)
        return None if not m else xml[:m.start(1)] + "altered" + xml[m.end(1):]
    raise ValueError(fault)


def region_of(path, offset):
    """Which part of a TIFF file a byte offset lies in: compressed pixel data, the OME-XML text, or the rest
    (header, directories, other tag values, unused bytes)."""
    import tifffile
    with tifffile.TiffFile(path) as tf:
        for page in tf.pages:
            for start, count in zip(page.dataoffsets, page.databytecounts):
                if start <= offset < start + count:
                    return "pixel data"
        tag = tf.pages[0].tags.get("ImageDescription")
        if tag is not None and tag.valueoffset <= offset < tag.valueoffset + tag.count:
            return "OME-XML text"
    return "directories and other bytes"


def make_faulty(fault, src, dst, rng):
    """Write the damaged copy. Returns None when the fault does not apply to this file, else a dict of what was done."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    note = {}
    if fault == "control_copy":
        shutil.copyfile(src, dst)
    elif fault in BYTE_FAULTS:
        b = bytearray(Path(src).read_bytes())
        if fault == "truncate":
            b = b[: int(len(b) * rng.uniform(0.5, 0.99))]
        else:
            off = int(rng.integers(8, len(b)))
            b[off] ^= 1 << int(rng.integers(8))
            note["region"] = region_of(src, off)
        dst.write_bytes(bytes(b))
    else:
        planes, xml = read_planes(src)
        if fault == "plane_drop" and len(planes) > 1:
            note["removed_plane_all_zero"] = not bool(planes[-1].any())
        if fault in PIXEL_FAULTS:
            planes = mutate_pixels(fault, planes, rng)
        elif fault in META_FAULTS:
            xml = mutate_xml(fault, xml)
        if planes is None or xml is None:
            return None
        write_planes(dst, planes, xml, compression=None if fault == "control_recompressed" else "zlib")
    return note


def outcome(fn, *args):
    """'pass', 'reject' or 'error' for one verification call."""
    try:
        return "pass" if fn(*args)["passed"] else "reject"
    except Exception:                                    # a reader that cannot open the copy has also not accepted it
        return "error"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--repo", required=True)
    ap.add_argument("--demo", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--seeds", type=int, default=10)
    a = ap.parse_args(argv)
    repo, demo, out = Path(a.repo).resolve(), Path(a.demo).resolve(), Path(a.out).resolve()
    if out == repo or repo in out.parents:
        raise SystemExit("refused: --out must be outside the clone")
    sys.path.insert(0, str(repo))
    from lmproc.bf import start_jvm
    from lmproc.convert import verify_with_bioformats, verify_with_tifffile
    start_jvm("1g")
    run = demo / "lm/run1/out"
    recorded = {}                                          # SHA-256 of every output as the run manifests hold it
    for m in sorted(run.rglob("*improc_manifest.json")):
        base = m.parent.parent if m.parent.name == "_superseded" else m.parent     # a superseded manifest lists paths
        for e in json.loads(m.read_text(encoding="utf-8"))["files"]:                # relative to the folder it was written for
            recorded.setdefault(str((base / e["path"]).resolve()), e["sha256"])
    trials, t0 = [], time.perf_counter()
    for cj in sorted(run.glob("*/meta/*.conversion.json")):
        d = json.loads(cj.read_text(encoding="utf-8"))
        src, info, hashes = Path(d["output"]), d["series_info"], d["plane_sha256"]
        names = d["verification"]["bioformats_readback"]["checks"]["channel_names"]
        # the pixel sizes that the conversion expected (recorded since 1.1.0); a 1.0.0 clone takes no such argument
        want = {ax: x["expected_um"] for ax, x in d["verification"]["checks"].get("physical_size_um", {}).items()}
        extra = (want,) if want else ()
        series = f"{Path(d['source']).name}:{info['name']}"
        seeds = a.seeds if d["uncompressed_bytes"] <= 32 << 20 else min(3, a.seeds)
        for fault in FAULTS:
            for seed in range(1 if fault in ONCE_PER_SERIES else seeds):
                dst = out / "work" / src.name                 # the same file name: the OME-XML names its own file
                if dst.exists():
                    dst.unlink()
                note = make_faulty(fault, src, dst, rng_for(series, fault, seed))
                if note is None:
                    trials.append({"series": series, "fault": fault, "seed": seed, "applies": False})
                    break
                trials.append({"series": series, "fault": fault, "seed": seed, "applies": True, **note,
                               "tifffile": outcome(verify_with_tifffile, str(dst), info, hashes, info["size_y"], names, *extra),
                               "bioformats": outcome(verify_with_bioformats, str(dst), info, hashes, info["size_y"], names, *extra),
                               "file_hash_differs_from_manifest": sha256_file(dst) != recorded[str(src.resolve())]})
                dst.unlink()
    summary = {}
    for fault in FAULTS:
        t = [x for x in trials if x["fault"] == fault and x["applies"]]
        summary[fault] = {
            "trials": len(t), "series": len({x["series"] for x in t}),
            "opened_without_error_by_both_readers": sum(x["tifffile"] != "error" and x["bioformats"] != "error" for x in t),
            "rejected_by_tifffile_readback": sum(x["tifffile"] != "pass" for x in t),
            "rejected_by_bioformats_readback": sum(x["bioformats"] != "pass" for x in t),
            "rejected_by_either_readback": sum(x["tifffile"] != "pass" or x["bioformats"] != "pass" for x in t),
            "file_hash_differs_from_manifest": sum(x["file_hash_differs_from_manifest"] for x in t),
            "not_applicable_series": len({x["series"] for x in trials if x["fault"] == fault and not x["applies"]})}
    flips = [x for x in trials if x["fault"] == "byte_flip" and x["applies"]]
    summary["byte_flip"]["by_region"] = {
        reg: {"trials": sum(x["region"] == reg for x in flips),
              "rejected_by_either_readback": sum(x["region"] == reg and (x["tifffile"] != "pass" or x["bioformats"] != "pass") for x in flips)}
        for reg in sorted({x["region"] for x in flips})}
    out.mkdir(parents=True, exist_ok=True)
    (out / "fault_injection_results.json").write_text(json.dumps(
        {"seeds": a.seeds, "seconds": round(time.perf_counter() - t0, 1), "summary": summary, "trials": trials}, indent=1), encoding="utf-8")
    for k, v in summary.items():
        print(f"{k:26s} n={v['trials']:4d} open={v['opened_without_error_by_both_readers']:4d} "
              f"tif={v['rejected_by_tifffile_readback']:4d} bf={v['rejected_by_bioformats_readback']:4d} "
              f"either={v['rejected_by_either_readback']:4d} manifest={v['file_hash_differs_from_manifest']:4d}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
