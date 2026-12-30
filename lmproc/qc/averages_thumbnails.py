# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
lmproc.qc.averages_thumbnails -- cache small per-channel projections of every independent image (step avg-thumbnails).

Purpose
    The averaged-analysis documents (avg-build, avg-summary) show many images; reading every OME-TIFF again for each
    document would be slow. This step stores one small projection per fluorescence channel and item.
Inputs
    <qc>/treatment_flags.csv (item list, independent_observation), <qc>/03_acquisition_settings_per_channel.csv
    (fluorescence channels and emission class), <qc>/04_control_assignment.csv (tif_path),
    <qc>/01_sheet_catalogue_reconciliation.csv (pixel size)
Outputs
    <qc>/averages/_thumbs/<item_id>.npz with
      chs      float32 (n_fluorescence_channels, about 256 px on the shorter side): maximum-intensity projection over Z and T
               of the RAW grey values, area-averaged with one integer factor (no scaling, no background subtraction);
      ch_keys  channel indices, classes emission classes, um_per_px (after down-sampling), shape_yx (original).
      made_from  JSON text of what it was made from: the planes of the image (SHA-256), channels, classes, pixel size.
    <qc>/averages/_thumbs/_log.csv. OME-TIFFs are only read. An existing thumbnail is kept while its made_from is that of the
    item now, or the OME-TIFF is not there; otherwise it is made again (one of 1.3.1 or earlier has no made_from: once). An
    OME-TIFF that is not the file that `convert` verified is an error of its item when a thumbnail has to be made of it; an
    earlier thumbnail then stays, and avg-build and avg-summary use it.
Parameters
    --qc DIR (required)
Exit code
    0 every thumbnail was written or was already cached; 1 a thumbnail could not be made (an 'ERROR ...' row of
    _log.csv; the items are listed), or intensity-report recorded failed hard checks for <qc>/intensity (nothing is
    done); 2 --qc lies inside the code repository. Without <qc>/intensity/qa_checks.json the step runs and says so.
How to run
    python -m lmproc.qc avg-thumbnails --qc <qc folder>
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import os, sys, json, time, argparse, hashlib, numpy as np, pandas as pd
from improc.provenance import file_sha256, note_kept, savez   # savez: numpy.savez_compressed with the same bytes on every platform
P = 256      # target size of the shorter image side, in pixels

def cyx_mip(path):
    """Maximum projection over every axis except C, Y, X of the first series of an OME-TIFF; returns (C, Y, X)."""
    import tifffile
    with tifffile.TiffFile(path) as f:
        s = f.series[0]; a = s.asarray(); ax = s.axes
    for i in reversed(range(len(ax))):
        if ax[i] not in "CYX": a = a.max(axis=i)
    ax = "".join(c for c in ax if c in "CYX")
    if "C" not in ax: a = a[None]; ax = "C" + ax
    return np.transpose(a, [ax.index(c) for c in "CYX"])

def area_mean(a, p=P):
    """Area average with ONE integer factor for both axes (shorter side -> about p px), so pixels stay square and the
    scale bar is valid in both directions.  (A first version used separate factors per axis and distorted non-square
    camera frames, e.g. 1024 x 1360 -> 256 x 272.)  Returns (down-sampled array, factor)."""
    h, w = a.shape; f = max(min(h, w) // p, 1)
    a = a[: (h // f) * f, : (w // f) * f].astype(np.float32)
    return a.reshape(h // f, f, w // f, f).mean(axis=(1, 3)), f

def made_from(tif, channels, um):
    """What a thumbnail is made from, as text: an image with other planes, another channel table or another pixel size gives
    another text (KNOWN_ISSUES 88). The planes are those of the conversion record, so that the image is not read for a
    thumbnail that is kept, and two runs give the same text; without a record, or with one that has no SHA-256 to compare
    the image with (refuse_changed), the file itself. None when the OME-TIFF is not there: then nothing shows that a
    thumbnail is old."""
    if not (isinstance(tif, str) and os.path.exists(tif)): return None
    from lmproc.convert import recorded_sha256
    from lmproc.qc.earlier_sizes import SIZE_ASKED
    record = conversion(tif)[1]
    planes = record.get("plane_sha256") if recorded_sha256(record) else None
    sha = hashlib.sha256("".join(planes).encode()).hexdigest() if planes else file_sha256(tif)
    return json.dumps(dict(image_sha256=sha, channels=[[int(float(c)), str(k)] for c, k in channels], pixel_size_um=str(um), **{SIZE_ASKED: True}))

def conversion(tif):
    """(catalogue row, conversion record) of an OME-TIFF of LmProc; the record is {} for a file without one. ValueError for
    a record that cannot be read or is not "ok": nothing says then that the file is a verified one."""
    from lmproc.convert import recorded_conversion
    row = dict(out_tif=tif, out_base=os.path.basename(tif).removesuffix(".ome.tif"))
    status, record = recorded_conversion(row)
    if status not in (None, "ok"): raise ValueError(f"the conversion record of the OME-TIFF has the status {status}: run convert")
    return row, record

def refuse_changed(tif):
    """ValueError for an OME-TIFF that is not the file of its conversion record. Returns whether it could be compared: a
    record of 1.2.0 or earlier holds no SHA-256, and a file that LmProc did not write has no record."""
    from lmproc.convert import output_changed, recorded_sha256
    row, record = conversion(tif)
    why = output_changed(row, record, projection=False) if record else ""
    if why: raise ValueError(why + ": run convert")
    return bool(recorded_sha256(record))

def thumbnail_source(path):
    """The text made_from of an existing thumbnail; None for one of 1.3.1 or earlier, or one that cannot be read."""
    try:
        with np.load(path) as z: return str(z["made_from"])
    except Exception: return None

def _tables(QC):
    """(items that get a thumbnail, table 04, {item: [[channel, emission class], ...]}, {item: pixel size in table 01})."""
    from lmproc.qc.schema import FL_CLASSES, ID_DTYPES           # item ids are text
    tf = pd.read_csv(os.path.join(QC, "treatment_flags.csv"), low_memory=False, dtype=ID_DTYPES)
    ca = pd.read_csv(os.path.join(QC, "04_control_assignment.csv"), low_memory=False,
                     dtype=ID_DTYPES).set_index("item_id")
    st = pd.read_csv(os.path.join(QC, "03_acquisition_settings_per_channel.csv"), low_memory=False, dtype=ID_DTYPES)
    st = st[st.em_class.isin(FL_CLASSES)]                        # no transmitted light in a merge of fluorescence channels
    px = pd.read_csv(os.path.join(QC, "01_sheet_catalogue_reconciliation.csv"), low_memory=False, dtype=ID_DTYPES).set_index("item_id").pixel_size_um_xyz
    chs = {k: d.sort_values("channel")[["channel", "em_class"]].values.tolist() for k, d in st.groupby("item_id")}
    items = tf[tf.independent_observation.astype(str).str.lower().isin(["true", "1", "yes"]) & tf.item_id.isin(chs)].item_id.tolist()
    return items, ca, chs, px

def image_of(tif) -> str:
    """The SHA-256 of all planes of an OME-TIFF by its conversion record, as in made_from; "" when no record says it."""
    from lmproc.convert import recorded_conversion, recorded_sha256
    if not isinstance(tif, str): return ""
    status, record = recorded_conversion(dict(out_tif=tif, out_base=os.path.basename(tif).removesuffix(".ome.tif")))
    planes = record.get("plane_sha256") if status == "ok" and recorded_sha256(record) else None
    return hashlib.sha256("".join(planes).encode()).hexdigest() if planes else ""

def steps_left_out(QC) -> str:
    """Why the documents of avg-build and avg-summary would show pictures or numbers of another image than the one that is there now (known issue
    121), as a text that begins with "refused"; "" when nothing shows it. An image was converted again from another file, or got another pixel size or
    channel table, and one of the steps before them was left out. Compared is what both sides hold: a thumbnail of 1.3.1 or earlier, and an image
    without a conversion record, show nothing."""
    from lmproc.qc.guards import pixel_size_for_bar
    try: items, ca, chs, px = _tables(QC)
    except FileNotFoundError: return ""                         # the step itself says which table it needs
    old = {"avg-thumbnails": [], "intensity-metrics": []}
    for it in items:
        tif = ca.tif_path.get(it); image = image_of(tif)
        if not image or not os.path.exists(tif): continue
        try: was = json.loads(thumbnail_source(os.path.join(QC, "averages", "_thumbs", it + ".npz")) or "{}")
        except ValueError: was = {}
        if was:
            try: um = pixel_size_for_bar(tif, px.get(it))
            except ValueError: um = np.nan
            now = json.loads(made_from(tif, chs[it], um))
            if any(k in now and now[k] != v for k, v in was.items()): old["avg-thumbnails"].append(it)
        try:
            with open(os.path.join(QC, "intensity", "_cache", it + ".json"), encoding="utf8") as fh: measured = json.load(fh)
            size, sha = measured["source_identity"].get("tif_size"), measured.get(IMAGE_MEASURED)
        except (OSError, ValueError, KeyError, TypeError, AttributeError): continue
        if sha != image if sha else size not in (None, os.path.getsize(tif)): old["intensity-metrics"].append(it)
    said = [f"{step} has not run since these images were converted again or their tables 01, 03 or 04 changed: " + ", ".join(names[:20]) + (f", and {len(names) - 20} more" if len(names) > 20 else "")
            for step, names in old.items() if names]
    return "" if not said else ("refused: the document would hold pictures or numbers of an earlier image. " + ". ".join(said) + ". Run "
        "the step analyse of lmproc, then intensity-metrics, intensity-flags, intensity-report, consolidate and avg-thumbnails, then this step again")

IMAGE_MEASURED = "image_sha256"      # key of <qc>/intensity/_cache/<item>.json (since 1.5.0): image_of

def run(QC):
    """Write the thumbnails; returns the log (list of dicts, one per item, status 'ok', 'cached' or 'ERROR ...')."""
    from lmproc.qc.guards import pixel_size_for_bar
    OUT = os.path.join(QC, "averages", "_thumbs"); os.makedirs(OUT, exist_ok=True)
    items, ca, chs, px = _tables(QC)
    log = []; n_gone = n_blind = 0; no_bar = []
    for it in items:
        dst = os.path.join(OUT, it + ".npz"); rec = dict(item_id=it, status="ok"); t0 = time.time()
        try:
            tif = ca.tif_path.get(it); um, why = np.nan, ""
            if isinstance(tif, str) and os.path.exists(tif):
                try: um = pixel_size_for_bar(tif, px.get(it))
                except ValueError as e: why = str(e)
            if why: no_bar.append(f"{it}: {why}"); rec["no_scale_bar"] = why
            source = made_from(tif, chs[it], um)
            if os.path.exists(dst) and (source is None or source == thumbnail_source(dst)):
                rec["status"] = "cached"; log.append(rec); note_kept(dst); n_gone += source is None; continue
            n_blind += not refuse_changed(ca.loc[it, "tif_path"])
            a = cyx_mip(ca.loc[it, "tif_path"]); ks = [int(float(c)) for c, _ in chs[it]]; cl = [k for _, k in chs[it]]
            small = []; f = 1
            for c in ks:
                s_, f = area_mean(a[c], P); small.append(s_)
            um *= f                                                                  # pixel size of the down-sampled image
            savez(dst, compressed=True, finished=[], chs=np.stack(small), ch_keys=np.array(ks), classes=np.array(cl), um_per_px=um, shape_yx=np.array(a.shape[1:]), made_from=np.array(source or ""))
        except Exception as e:
            rec["status"] = "ERROR " + type(e).__name__ + ": " + str(e)[:300]
            if os.path.exists(dst): rec["status"] += ". An earlier thumbnail stays, and avg-build and avg-summary use it"
        rec["seconds"] = round(time.time() - t0, 1); log.append(rec)
        pd.DataFrame(log).to_csv(os.path.join(OUT, "_log.csv"), index=False)
    pd.DataFrame(log).to_csv(os.path.join(OUT, "_log.csv"), index=False)
    print(len(items), "items;", pd.Series([x["status"][:20] for x in log]).value_counts().to_dict())
    if no_bar:
        print(f"{len(no_bar)} image(s) get no scale bar: " + "; ".join(no_bar))
    if n_gone:
        print(f"{n_gone} thumbnail(s) kept without a comparison: the OME-TIFF that table 04 names is not there")
    if n_blind:
        print(f"{n_blind} OME-TIFF(s) could not be compared with what convert verified: they have no conversion record, or one "
              "without a SHA-256 (written by 1.2.0 or earlier)")
    return log

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m lmproc.qc avg-thumbnails", allow_abbrev=False, description="Cache per-channel thumbnails for the averaged analyses.")
    ap.add_argument("--qc", required=True, help="QC folder (reads treatment_flags.csv and tables 01, 03, 04)")
    ap.add_argument("--work-dir", action="append", default=[], help="work_dir of the lmproc run (catalog_series.csv), when it is not in output_root")
    a = ap.parse_args(argv)
    qc = a.qc
    from lmproc.qc import earlier_sizes
    earlier_sizes.WORK_DIRS[:] = a.work_dir
    from lmproc.qc.guards import intensity_hard_checks, refuse_inside_repository
    refuse_inside_repository({"--qc (output <qc>/averages/_thumbs)": qc})
    refusal, note = intensity_hard_checks(os.path.join(qc, "intensity"))
    if refusal:
        print(refusal, file=sys.stderr); return 1
    print(note)
    from lmproc.qc.guards import consolidate_left_out
    if why := consolidate_left_out(qc):
        print(why, file=sys.stderr); return 1
    bad = [x for x in run(qc) if str(x["status"]).startswith("ERROR")]
    if bad:
        print(f"FAILED: {len(bad)} thumbnail(s) not written (_log.csv): "
              + "; ".join(f"{x['item_id']}: {x['status']}" for x in bad), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
