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
    <qc>/averages/_thumbs/_log.csv. OME-TIFFs are only read. An existing thumbnail is kept (delete it to rebuild it).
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
import os, sys, json, time, argparse, numpy as np, pandas as pd
from improc.provenance import note_finished, note_kept, savez   # savez: numpy.savez_compressed with the same bytes on every platform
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

def run(QC):
    """Write the thumbnails; returns the log (list of dicts, one per item, status 'ok', 'cached' or 'ERROR ...')."""
    from lmproc.qc.schema import ID_DTYPES                       # item ids are text
    OUT = os.path.join(QC, "averages", "_thumbs"); os.makedirs(OUT, exist_ok=True)
    tf = pd.read_csv(os.path.join(QC, "treatment_flags.csv"), low_memory=False, dtype=ID_DTYPES)
    ca = pd.read_csv(os.path.join(QC, "04_control_assignment.csv"), low_memory=False,
                     dtype=ID_DTYPES).set_index("item_id")
    st = pd.read_csv(os.path.join(QC, "03_acquisition_settings_per_channel.csv"), low_memory=False, dtype=ID_DTYPES)
    px = pd.read_csv(os.path.join(QC, "01_sheet_catalogue_reconciliation.csv"), low_memory=False, dtype=ID_DTYPES).set_index("item_id").pixel_size_um_xyz.astype(str).str.split(";").str[0]
    chs = {k: d.sort_values("channel")[["channel", "em_class"]].values.tolist() for k, d in st.groupby("item_id")}
    items = tf[tf.independent_observation.astype(str).str.lower().isin(["true", "1", "yes"]) & tf.item_id.isin(chs)].item_id.tolist()
    log = []
    for it in items:
        dst = os.path.join(OUT, it + ".npz"); rec = dict(item_id=it, status="ok"); t0 = time.time()
        if os.path.exists(dst): rec["status"] = "cached"; log.append(rec); note_kept(dst); continue      # delete a file to rebuild it
        try:
            a = cyx_mip(ca.loc[it, "tif_path"]); ks = [int(float(c)) for c, _ in chs[it]]; cl = [k for _, k in chs[it]]
            small = []; f = 1
            for c in ks:
                s_, f = area_mean(a[c], P); small.append(s_)
            try: um = float(px.get(it)) * f                                          # pixel size of the down-sampled image
            except Exception: um = np.nan
            savez(dst, compressed=True, chs=np.stack(small), ch_keys=np.array(ks), classes=np.array(cl), um_per_px=um, shape_yx=np.array(a.shape[1:]))   # same bytes on every platform
            note_finished([dst])
        except Exception as e:
            rec["status"] = "ERROR " + type(e).__name__ + ": " + str(e)[:100]
        rec["seconds"] = round(time.time() - t0, 1); log.append(rec)
        pd.DataFrame(log).to_csv(os.path.join(OUT, "_log.csv"), index=False)
    pd.DataFrame(log).to_csv(os.path.join(OUT, "_log.csv"), index=False)
    print(len(items), "items;", pd.Series([x["status"][:20] for x in log]).value_counts().to_dict())
    return log

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m lmproc.qc avg-thumbnails", description="Cache per-channel thumbnails for the averaged analyses.")
    ap.add_argument("--qc", required=True, help="QC folder (reads treatment_flags.csv and tables 01, 03, 04)")
    qc = ap.parse_args(argv).qc
    from lmproc.qc.guards import intensity_hard_checks, refuse_inside_repository
    refuse_inside_repository({"--qc (output <qc>/averages/_thumbs)": qc})
    refusal, note = intensity_hard_checks(os.path.join(qc, "intensity"))
    if refusal:
        print(refusal, file=sys.stderr); return 1
    print(note)
    bad = [x for x in run(qc) if str(x["status"]).startswith("ERROR")]
    if bad:
        print(f"FAILED: {len(bad)} thumbnail(s) not written (_log.csv): "
              + "; ".join(f"{x['item_id']}: {x['status']}" for x in bad), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
