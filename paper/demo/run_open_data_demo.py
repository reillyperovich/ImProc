# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""Run the ImProc command lines on public vendor files and record what happened, including what went wrong.

Purpose : the demonstration on openly available files that a reader can repeat. It runs the three pipeline
          commands of a clone on the trees laid out by fetch_open_data.py, twice, and records for every step the
          exit code and run time; for every converted item the result of the pipeline's own verification; three
          checks that do NOT use the pipeline's own readers (a second Leica decoder, reference planes kept by a
          third party, a second TIFF decoder and an MRC header parsed here by hand); whether any source file
          changed; whether every run manifest still matches; and whether the second run gave the same pixels.
          A file that the pipeline cannot use is a result and is recorded as such.
Inputs  : --repo  a clone of ImProc at the tag to be described (the commands are run from it)
          --data  the folder written by fetch_open_data.py (opened read-only)
Outputs : <out>/<arm>/run1, <out>/<arm>/run2   the pipelines' own outputs
          <out>/open_data_results_<arm>.json   the record that the figures and tables are drawn from
          <out>/figure_inputs/                 two rendered images of the CC BY 4.0 acquisition, for the figures
Fixed   : thread counts 2; time zone Etc/UTC; MRC truncation to 60 % of the file; everything else is the default
          of the configuration templates in config/.
Run     : conda activate lmproc ; python paper/demo/run_open_data_demo.py --repo <clone> --data <data> --out <new folder OUTSIDE the clone> --arm lm
          conda activate emproc ; python paper/demo/run_open_data_demo.py --repo <clone> --data <data> --out <same folder> --arm em
Credit  : Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import argparse
import csv
import hashlib
import json
import os
import platform
import re
import struct
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path


def sha256(path, chunk=1 << 24):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                return h.hexdigest()
            h.update(b)


def tree_state(root):
    """{relative path: (bytes, mtime_ns, sha256)} of every file under root: the evidence that sources stay untouched."""
    root = Path(root)
    return {str(p.relative_to(root)).replace(os.sep, "/"): (p.stat().st_size, p.stat().st_mtime_ns, sha256(p))
            for p in sorted(root.rglob("*")) if p.is_file()}


def read_csv(path):
    path = Path(path)
    if not path.is_file():
        return []
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def cli(repo, module, config, steps):
    """python -m <module> --config <config> --steps <steps>, run from the clone in a fresh interpreter."""
    env = dict(os.environ, PYTHONPATH=str(repo))
    t = time.perf_counter()
    p = subprocess.run([sys.executable, "-m", module, "--config", str(config), "--steps", steps], cwd=str(repo), env=env,
                       capture_output=True, text=True)
    lines = [ln for ln in (p.stdout + p.stderr).splitlines() if ln.strip() and "JAVA" not in ln]
    return {"command": f"python -m {module} --config <config> --steps {steps}", "exit_code": p.returncode,
            "seconds": round(time.perf_counter() - t, 2), "last_lines": lines[-3:]}


def manifests(folder, repo):
    """The current improc_manifest.json files under folder, re-checked with the package's own function.

    A run that is started again in the same folder moves the manifest of the earlier run to _superseded/; those are
    counted separately and re-checked here against the folder they were written for."""
    sys.path.insert(0, str(repo))
    from improc import provenance as pv
    found = [m for m in sorted(Path(folder).rglob("improc_manifest.json")) if "_superseded" not in m.parts]
    listed = sum(json.loads(m.read_text(encoding="utf-8"))["n_files"] for m in found)
    problems = [x for m in found for x in pv.verify_manifest(m)]
    older = [m for m in sorted(Path(folder).rglob("*improc_manifest.json")) if "_superseded" in m.parts]
    return {"manifests": len(found), "files_listed": listed, "files_missing_or_changed": len(problems),
            "superseded_manifests": len(older)}


def mrc_header_by_hand(path):
    """Voxel size from the first 1024 bytes of an MRC file, with no library: cell edge / grid intervals (MRC2014)."""
    with open(path, "rb") as f:
        h = f.read(1024)
    nx, ny, nz, mode = struct.unpack("<4i", h[0:16])
    mx, my, mz = struct.unpack("<3i", h[28:40])
    cx, cy, cz = struct.unpack("<3f", h[40:52])
    nsymbt = struct.unpack("<i", h[92:96])[0]
    return {"nx": nx, "ny": ny, "nz": nz, "mode": mode, "ext_header_bytes": nsymbt,
            "voxel_x_nm": cx / mx / 10 if mx else None, "voxel_y_nm": cy / my / 10 if my else None}


# ------------------------------------------------------------------------------------------------ light microscopy
def lm_config(repo, data, out):
    """The template of the repository with its five placeholders filled and the thread counts set to 2."""
    t = (repo / "config/lmproc/pipeline.example.yaml").read_text(encoding="utf-8")
    for a, b in (("- '<data-root>'", f"- '{data / 'lm'}'"), ("'<output-root>/_pipeline'", f"'{out / '_pipeline'}'"),
                 ("'<output-root>'", f"'{out}'"), ("'<folder for sessions.csv>'", f"'{out.parent / 'config'}'"),
                 ("'<iana-time-zone>'", "'Etc/UTC'"), ("threads: 8 ", "threads: 2 "), ("decode_threads: 8", "decode_threads: 2")):
        assert a in t, a
        t = t.replace(a, b)
    cfg = out.parent / "config" / "pipeline.yaml"
    cfg.parent.mkdir(parents=True, exist_ok=True)
    cfg.write_text(t, encoding="utf-8")
    return cfg


def lm_series(out):
    """One row per converted series, from the conversion records the pipeline wrote."""
    rows = []
    for f in sorted(out.glob("*/meta/*.conversion.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        i, v = d["series_info"], d["verification"]
        rows.append({"source_file": Path(d["source"]).name, "image": i["name"], "base": f.name[:-len(".conversion.json")],
                     "ome_tiff": d["output"], "status": d["status"],
                     "size_xyzct": [i["size_x"], i["size_y"], i["size_z"], i["size_c"], i["size_t"]],
                     "pixel_type": i["pixel_type"], "planes": i["image_count"],
                     "physical_size_x_um": i["physical_size_x_um"], "uncompressed_bytes": d["uncompressed_bytes"],
                     "output_bytes": d["output_bytes"],
                     "planes_identical_tifffile": v["checks"]["planes_identical"],
                     "planes_identical_bioformats": v["bioformats_readback"]["checks"]["planes_identical"],
                     "passed_tifffile": v["passed"], "passed_bioformats": v["bioformats_readback"]["passed"],
                     "ome_xml_schema_valid": v["ome_xml_schema_valid"], "seconds": d["seconds"],
                     "plane_sha256": d["plane_sha256"], "plane_zct": d["plane_zct"]})
    return rows


def lm_second_decoder(data, series):
    """Decode every top-level image of every .lif with liffile (no Java, no Bio-Formats) and compare plane hashes.

    The pipeline hashes planes as Bio-Formats decodes them. If Bio-Formats decoded a file wrongly, the pipeline's
    own read-back would agree with the wrong planes. liffile is an independent implementation of the container, so
    equal hashes say that the two decoders see the same pixels. Compared as a multiset: plane order is checked
    separately against the reference planes."""
    import numpy as np
    from liffile import LifFile
    out = []
    for lif_path in sorted((data / "lm").rglob("*.lif")):
        with LifFile(str(lif_path)) as lif:
            for im in lif.images:
                if "/" in str(im.path):                         # children are LAS X results, which the pipeline does not convert
                    continue
                a = np.ascontiguousarray(im.asarray())
                frames = a.reshape((-1,) + a.shape[-2:])
                got = Counter(hashlib.sha256(np.ascontiguousarray(fr).tobytes()).hexdigest() for fr in frames)
                rec = [s for s in series if s["source_file"] == lif_path.name and s["image"] == im.name]
                want = Counter(rec[0]["plane_sha256"]) if rec else Counter()
                out.append({"source_file": lif_path.name, "image": im.name, "dims": "".join(im.dims), "frames": len(frames),
                            "planes_in_pipeline": sum(want.values()),
                            "frames_with_equal_hash": sum((got & want).values()), "equal": bool(rec) and got == want})
    return out


def lm_reference_planes(data, series):
    """Planes that the readlif project keeps as expected outputs, compared with the same plane of the OME-TIFF."""
    import re
    import numpy as np
    import tifffile
    out = []
    for ref in sorted((data / "reference").rglob("*.tif")):
        want = dict(re.findall(r"([czt])(\d+)", ref.stem))
        z, c, t = (int(want.get(k, 0)) for k in "zct")
        cand = [s for s in series if s["source_file"] == ref.parent.name + ".lif"]
        cand = [s for s in cand if [z, c, t] in s["plane_zct"]] if len(cand) > 1 else cand
        r = tifffile.imread(ref)
        hit = None
        for s in cand:
            k = s["plane_zct"].index([z, c, t])
            with tifffile.TiffFile(s["ome_tiff"]) as tf:
                p = tf.pages[k].asarray()
            if p.shape == r.shape:
                hit = {"reference": f"{ref.parent.name}/{ref.name}", "image": s["image"], "plane_index": k, "zct": [z, c, t],
                       "shape": list(r.shape), "equal": bool(np.array_equal(p, r))}
                if hit["equal"]:
                    break
        out.append(hit or {"reference": f"{ref.parent.name}/{ref.name}", "equal": None, "note": "no plane of this shape"})
    return out


def run_lm(repo, data, out):
    import numpy as np
    from PIL import Image
    res = {"sources_before": tree_state(data / "lm")}
    runs = {}
    for name in ("run1", "run2"):
        o = out / "lm" / name / "out"
        cfg = lm_config(repo, data, o)
        # run 1: all five steps in ONE command, as a user would, so that one manifest lists every output;
        # run 2: the first three steps as separate commands, which gives a run time for each
        steps = ["catalog,convert,render,analyse,report"] if name == "run1" else ["catalog", "convert", "render"]
        runs[name] = {s: cli(repo, "lmproc", cfg, s) for s in steps}
    res["steps_run1"], res["steps_run2"] = runs["run1"], runs["run2"]
    o1, o2 = out / "lm/run1/out", out / "lm/run2/out"
    s1, s2 = lm_series(o1), lm_series(o2)
    res["sources_unchanged"] = tree_state(data / "lm") == res.pop("sources_before")
    res["summary"] = json.loads((o1 / "_pipeline/reports/summary.json").read_text(encoding="utf-8"))
    res["series"] = [{k: v for k, v in s.items() if k not in ("plane_sha256", "plane_zct")} for s in s1]
    bars = read_csv(o1 / "_pipeline/scale_bars.csv")
    px = {(b["out_folder"], b["base"]): float(b["physical_size_x_um"]) for b in bars}
    by_base = {Path(s["ome_tiff"]).parent.parent.name + "/" + s["base"]: s["physical_size_x_um"] for s in s1}
    res["scale_bars"] = {"pngs": len({b["png"] for b in bars}), "bars": len(bars),
                         "pngs_without_bar": len(read_csv(o1 / "_pipeline/scale_bar_missing.csv")),
                         "max_rel_diff_bar_vs_conversion_record": max(
                             abs(v - by_base[f"{k[0]}/{k[1]}"]) / by_base[f"{k[0]}/{k[1]}"] for k, v in px.items())}
    res["second_decoder_liffile"] = lm_second_decoder(data, s1)
    res["reference_planes"] = lm_reference_planes(data, s1)
    res["repeat"] = {"series": len(s2),
                     "series_with_equal_plane_hashes": sum(a["plane_sha256"] == b["plane_sha256"] for a, b in zip(s1, s2)),
                     "ome_tiff_files_byte_identical": sum(sha256(a["ome_tiff"]) == sha256(b["ome_tiff"]) for a, b in zip(s1, s2)),
                     "pngs_run1": len(list(o1.glob("*/png/*.png"))),
                     "pngs_byte_identical": sum(1 for p in o1.glob("*/png/*.png")
                                                if (o2 / p.relative_to(o1)).is_file() and sha256(p) == sha256(o2 / p.relative_to(o1))),
                     "pngs_pixel_identical": sum(1 for p in o1.glob("*/png/*.png") if (o2 / p.relative_to(o1)).is_file()
                                                 and np.array_equal(np.array(Image.open(p)), np.array(Image.open(o2 / p.relative_to(o1)))))}
    flim = sorted(o1.glob("*/analysis/*__flim_summary.json"))
    res["flim"] = []
    for f in flim:
        d = json.loads(f.read_text(encoding="utf-8"))
        fits = read_csv(f.with_name(f.name.replace("__flim_summary.json", "__flim_fits.csv")))
        fast = json.loads(f.with_name(f.name.replace("__flim_summary.json", "__flim_fastflim_ch1.json")).read_text(encoding="utf-8"))
        res["flim"].append({"image_path": d["image_path"], "raw_format": d["raw_format"], "frequency_hz": d["frequency_hz"],
                            "tcspc_resolution_s": d["tcspc_resolution_s"], "channels": d["channels"],
                            "fits_rows": fits, "fastflim_unit_check": fast["parameters"]["unit_check"]})
    res["analysis_index_rows"] = len(read_csv(o1 / "_pipeline/reports/analysis_index.csv"))
    res["manifests_run1"] = manifests(o1, repo)
    figs = out / "figure_inputs"                      # only renders of the CC BY 4.0 acquisition are taken for figures
    figs.mkdir(exist_ok=True)
    res["figure_inputs"] = []
    for p in sorted(o1.glob("*flim_testdata/png/*.png")) + sorted(o1.glob("*flim_testdata/analysis/*__flim_fit_ch1.png")) \
            + sorted(o1.glob("*flim_testdata/analysis/*__flim_fastflim_ch1.png")) + sorted(o1.glob("*flim_testdata/analysis/*__flim_phasor_ch1.png")):
        (figs / p.name).write_bytes(p.read_bytes())
        res["figure_inputs"].append(p.name)
    import liffile
    res["versions"] = dict(res["summary"].get("versions", {}), liffile=liffile.__version__)
    return res


# ---------------------------------------------------------------------------------------------- electron microscopy
def run_em(repo, data, out):
    import numpy as np
    import tifffile
    import yaml
    from PIL import Image
    res = {}
    # ---- SEmProc: every step, twice, on a tree with supported and unsupported vendor files
    before = tree_state(data / "sem")
    for name in ("run1", "run2"):
        w = out / "em" / name / "sem"
        w.parent.mkdir(parents=True, exist_ok=True)
        cfg = w.parent / "sem.yaml"
        cfg.write_text(yaml.safe_dump({"sources": [str(data / "sem")], "work_dir": str(w), "exclude_globs": []}), encoding="utf-8")
        res[f"sem_{name}"] = cli(repo, "emproc.sem", cfg, "all")
    w1, w2 = out / "em/run1/sem", out / "em/run2/sem"
    res["sem_sources_unchanged"] = tree_state(data / "sem") == before
    files = read_csv(w1 / "catalog/files.csv")
    res["sem_files"] = [{k: r[k] for k in ("relpath", "size_bytes", "kind", "vendor", "role", "note")} for r in files]
    meta = read_csv(w1 / "catalog/metadata_long.csv")
    conv = {r["id"]: r for r in read_csv(w1 / "convert/conversion.csv")}
    bars = {r["id"]: r for r in read_csv(w1 / "render/scale_bars.csv")}
    notes = read_csv(w1 / "catalog/reader_notes.csv")
    res["sem_errors"] = [r["message"] for r in read_csv(w1 / "catalog/errors.csv")] if (w1 / "catalog/errors.csv").is_file() else []
    num = lambda x: float(x) if x not in ("", None) else None           # an empty cell = no value (a refused calibration)
    res["sem_micrographs"] = []
    for m in read_csv(w1 / "catalog/micrographs.csv"):
        i = m["id"]
        width = [r for r in meta if r["id"] == i and r["key"] == "ap_width"]
        w_um = None
        if width:                                         # stored field width, e.g. '5.965 µm'
            val, unit = width[0]["value"].split()[:2]
            w_um = float(val) * {"nm": 1e-3, "µm": 1.0, "um": 1.0, "mm": 1e3}[unit]
        src = data / "sem" / next(r["relpath"] for r in files if r["id"] == i)
        pil = np.array(Image.open(src))                    # libtiff through Pillow: not the reader the pipeline uses
        ome = tifffile.imread(w1 / "convert/tif" / f"{i}.ome.tif")
        res["sem_micrographs"].append({
            "id": i, "file": Path(m["file"]).name, "instrument": m["instrument"], "rows": int(m["rows"]), "cols": int(m["cols"]),
            "dtype": m["dtype"], "pixel_size_used_nm": num(m["pixel_size_x_nm"]),
            # 1.0.0 has no column for the header value: there the value used IS the header value
            "pixel_size_header_nm": num(m.get("pixel_size_header_nm", m["pixel_size_x_nm"])),
            "pixel_size_from_field_width_nm": None if w_um is None else w_um * 1e3 / int(m["cols"]),
            "calibration_check": m.get("calibration_check"), "calibration_decision": m.get("calibration_decision"),
            "calibration_in_ome_tiff": conv[i].get("calibration"), "physical_size_x_um_in_ome_tiff": num(conv[i].get("physical_size_x_um")),
            "pixel_match": conv[i]["pixel_match"], "physical_match": conv[i]["physical_match"],
            "second_decoder_pillow_equal": bool(pil.shape == ome.shape and np.array_equal(pil, ome)),
            "scale_bar_drawn": bars[i].get("drawn"), "scale_bar_reason": bars[i].get("reason"),
            "scale_bar": bars[i]["bar_label"], "scale_bar_px": int(bars[i]["bar_px"]) if bars[i]["bar_px"] else None,
            "reader_notes": [n["note"] for n in notes if n["id"] == i]})
    c2 = {r["id"]: r for r in read_csv(w2 / "convert/conversion.csv")}
    res["sem_repeat"] = {"micrographs": len(conv),
                         "equal_pixel_hash": sum(conv[i]["pixel_sha256_readback"] == c2[i]["pixel_sha256_readback"] for i in conv),
                         "ome_tiff_files_byte_identical": sum(sha256(w1 / "convert/tif" / f"{i}.ome.tif") == sha256(w2 / "convert/tif" / f"{i}.ome.tif") for i in conv),
                         "pngs_byte_identical": [sum(1 for p in (w1 / "render/png").glob("*.png") if sha256(p) == sha256(w2 / "render/png" / p.name)),
                                                 len(list((w1 / "render/png").glob("*.png")))]}
    res["sem_manifests"] = manifests(w1, repo)
    # ---- SEmProc 1.1.0: the same tree with the user's stated choice for micrographs whose two calibration values
    #      disagree (catalog.on_calibration_mismatch). Skipped for a clone that has no such key (1.0.0).
    if "on_calibration_mismatch" in (repo / "emproc/sem/config.py").read_text(encoding="utf-8"):
        res["sem_stated_choice"] = {}
        for choice in ("field_width", "pixel_size"):
            w = out / "em" / f"choice_{choice}" / "sem"
            w.parent.mkdir(parents=True, exist_ok=True)
            cfg = w.parent / "sem.yaml"
            cfg.write_text(yaml.safe_dump({"sources": [str(data / "sem")], "work_dir": str(w), "exclude_globs": [],
                                           "catalog": {"on_calibration_mismatch": choice}}), encoding="utf-8")
            run = cli(repo, "emproc.sem", cfg, "all")
            cb = {r["id"]: r for r in read_csv(w / "render/scale_bars.csv")}
            cc = {r["id"]: r for r in read_csv(w / "convert/conversion.csv")}
            run["micrographs"] = [{"file": Path(m["file"]).name, "cols": int(m["cols"]), "pixel_size_used_nm": num(m["pixel_size_x_nm"]),
                                   "calibration_decision": m["calibration_decision"], "calibration_in_ome_tiff": cc[m["id"]]["calibration"],
                                   "physical_match": cc[m["id"]]["physical_match"], "scale_bar": cb[m["id"]]["bar_label"],
                                   "scale_bar_px": int(cb[m["id"]]["bar_px"]) if cb[m["id"]]["bar_px"] else None}
                                  for m in read_csv(w / "catalog/micrographs.csv")]
            res["sem_stated_choice"][choice] = run
        res["sem_sources_unchanged"] = res["sem_sources_unchanged"] and tree_state(data / "sem") == before
    # ---- vEmProc: the two steps that need no segmentation session, then the same on a file cut short
    v = out / "em/run1/vem"
    cfg = v.parent / "vem.yaml"
    cfg.write_text(yaml.safe_dump({"work_dir": str(v), "inventory": {"roots": [str(data / "vem")]}, "mrc": {}}), encoding="utf-8")
    vbefore = tree_state(data / "vem")
    res["vem_steps"] = {s: cli(repo, "emproc.vem", cfg, s) for s in ("inventory", "mrc")}
    res["vem_sources_unchanged"] = tree_state(data / "vem") == vbefore
    res["vem_inventory_files"] = len(read_csv(v / "inventory/inventory.csv"))
    res["vem_mrc"] = []
    for r in read_csv(v / "mrc/mrc_headers.csv"):
        hand = mrc_header_by_hand(r["path"])
        res["vem_mrc"].append({"file": Path(r["path"]).name, "nx": int(r["nx"]), "ny": int(r["ny"]), "nz": int(r["nz"]),
                               "voxel_x_nm": float(r["voxel_x_nm"]), "voxel_x_nm_by_hand": hand["voxel_x_nm"],
                               "ext_header_bytes": int(r["ext_header_bytes"]), "ext_header_bytes_by_hand": hand["ext_header_bytes"],
                               "complete": r["complete"]})
    res["vem_files_not_read"] = sorted(p.name for p in (data / "vem").rglob("*") if p.is_file()
                                       and p.name not in {x["file"] for x in res["vem_mrc"]})
    skipped = v / "mrc/mrc_skipped_not_mrc.csv"                          # written since 1.1.0
    res["vem_skipped_not_mrc"] = [Path(r["path"]).name for r in read_csv(skipped)] if skipped.is_file() else None
    cut = out / "em/cut/source"
    cut.mkdir(parents=True, exist_ok=True)
    whole = (data / "vem/mrc/fei-extended.mrc").read_bytes()
    (cut / "fei-extended_cut.mrc").write_bytes(whole[: int(len(whole) * 0.6)])     # a copy cut to 60 %: a half-copied file
    cfg2 = out / "em/cut/vem.yaml"
    cfg2.write_text(yaml.safe_dump({"work_dir": str(out / "em/cut/work"), "inventory": {"roots": [str(cut)]}, "mrc": {}}), encoding="utf-8")
    cli(repo, "emproc.vem", cfg2, "inventory")
    res["vem_cut_file"] = cli(repo, "emproc.vem", cfg2, "mrc")
    res["vem_cut_file"]["complete"] = [r["complete"] for r in read_csv(out / "em/cut/work/mrc/mrc_headers.csv")]
    res["vem_manifests"] = manifests(v, repo)
    return res


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--repo", required=True)
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--arm", choices=["lm", "em"], required=True)
    a = ap.parse_args(argv)
    repo, data, out = Path(a.repo).resolve(), Path(a.data).resolve(), Path(a.out).resolve()
    if out == repo or repo in out.parents:
        raise SystemExit("refused: --out must be outside the clone")
    if (out / a.arm).exists():
        raise SystemExit(f"refused: {out / a.arm} exists; give a new output folder so that old and new runs cannot mix")
    git = subprocess.run(["git", "describe", "--tags", "--always", "--dirty"], cwd=repo, capture_output=True, text=True).stdout.strip()
    t = time.perf_counter()
    tree = lambda d: subprocess.run(["git", "rev-parse", f"HEAD:{d}"], cwd=repo, capture_output=True, text=True).stdout.strip()
    version = re.search(r'__version__ = "([^"]+)"', (repo / "improc/__init__.py").read_text(encoding="utf-8")).group(1)
    res = {"arm": a.arm, "improc_git_describe": git, "improc_version": version,
           "code_git_tree": {d: tree(d) for d in ("lmproc", "emproc", "improc")},
           "platform": platform.platform(), "python": platform.python_version(),
           "cpu_count": os.cpu_count(), "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    res.update(run_lm(repo, data, out) if a.arm == "lm" else run_em(repo, data, out))
    res["seconds_total"] = round(time.perf_counter() - t, 1)
    (out / f"open_data_results_{a.arm}.json").write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {out / f'open_data_results_{a.arm}.json'} in {res['seconds_total']} s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
