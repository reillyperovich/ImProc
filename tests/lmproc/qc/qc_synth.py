# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/lmproc/qc/qc_synth.py -- synthetic, neutral inputs for the lmproc.qc tests.

Purpose
    Build a small processed "archive" in a temporary folder: six two-channel OME-TIFFs (64 x 64, uint16, Poisson
    noise with a fixed seed), the lmproc per-item statistics stub that intensity-metrics reads, the three input
    tables of lmproc.qc.schema, empty FLIM tables (no FLIM acquisition) and blinded-review tables. The statistics stub
    holds the statistics lmproc writes (n_pixels, min, max, mean, median, sd, saturated_n, background, mip_p1 and the
    percentiles), computed here with numpy, so that intensity-metrics really compares every row. Nothing here
    describes a real sample: item ids IT-01 .. IT-06, organism 'orgA', treatment 'construct-A'.
Layout of the synthetic items (one session S1, camera family SpinSR_SD, channel 0 green = expected, channel 1 red)
    IT-01, IT-02, IT-03   negative controls (green tissue level 40, 45, 50 counts above background)
    IT-04                 treated, bright (green 400)       -> expected flag 'above control'
    IT-05                 treated, like the controls (42)   -> expected flag 'not above control'
    IT-06                 positive control, bright (380)    -> expected flag 'above control'
How to use
    from qc_synth import make_archive
    root, qc = make_archive(tempfile.mkdtemp())
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import json
import os

import numpy as np
import pandas as pd

REF_CLASS = "negative control"
POS_CLASS = "positive control (never used as background)"
GREEN = {"IT-01": 40, "IT-02": 45, "IT-03": 50, "IT-04": 400, "IT-05": 42, "IT-06": 380}
ROLE = {"IT-01": "ref", "IT-02": "ref", "IT-03": "ref", "IT-04": "treated", "IT-05": "treated", "IT-06": "pos"}
CONFIG_YAML = """
review:
  seed_round1: 11
  seed_round2: 12
flim:
  rng_seed: 13
averages:
  seed: 14
  organism_names: {orgA: "organism A"}
"""


def _image(level_green, rng, size=64, bg=100, red=60):
    """Two channels (C, Y, X): a disc of tissue on a flat background, Poisson noise."""
    yy, xx = np.mgrid[:size, :size]
    disc = (yy - size / 2) ** 2 + (xx - size / 2) ** 2 < (size / 3) ** 2
    g = bg + disc * level_green
    r = bg + disc * red
    return np.stack([rng.poisson(g), rng.poisson(r)]).astype(np.uint16)


PCTS = (0.1, 1, 5, 25, 50, 75, 95, 99, 99.9, 99.99)     # lmproc table percentiles


def lmproc_stats(a):
    """Statistics of one single-plane uint16 channel as lmproc writes them (inverted-CDF percentiles; camera
    background = 1st percentile of the MIP, which is the plane itself)."""
    v = a.ravel()
    p = {f"p{q:g}": float(np.percentile(v, q, method="inverted_cdf")) for q in PCTS}
    return dict(n_pixels=int(v.size), min=float(v.min()), max=float(v.max()), mean=float(v.mean()), median=p["p50"],
                sd=float(v.std()), saturated_n=int((v >= np.iinfo(v.dtype).max).sum()), background=p["p1"],
                mip_p1=p["p1"], **p)


def write_config(folder, flim=None):
    """The configuration of these tests; flim: further settings of that section."""
    p = os.path.join(folder, "qc_test.yaml")
    with open(p, "w", encoding="utf-8") as fh:
        fh.write(CONFIG_YAML.replace("  rng_seed: 13\n", "  rng_seed: 13\n" + "".join(f"  {k}: {json.dumps(v)}\n" for k, v in (flim or {}).items())))
    return p


def make_archive(base):
    """Write the synthetic archive under `base`; returns (root, qc)."""
    import tifffile
    rng = np.random.default_rng(7)
    root = os.path.join(base, "archive"); qc = os.path.join(base, "qc")
    sess = os.path.join(root, "S1"); os.makedirs(os.path.join(sess, "tif"), exist_ok=True)
    adir = os.path.join(sess, "analysis"); os.makedirs(adir, exist_ok=True); os.makedirs(qc, exist_ok=True)
    r01, r03, r04 = [], [], []
    refs = [i for i, r in ROLE.items() if r == "ref"]
    for iid, level in GREEN.items():
        name = f"img_{iid}"
        tif = os.path.join(sess, "tif", name + ".ome.tif")
        img = _image(level, rng)
        tifffile.imwrite(tif, img, photometric="minisblack", metadata={"axes": "CYX", "PhysicalSizeX": 0.5, "PhysicalSizeXUnit": "\u00b5m", "PhysicalSizeY": 0.5, "PhysicalSizeYUnit": "\u00b5m"}, ome=True)
        rows = [dict(channel=c, population=pop, role="FL", detector_class="camera", name=nm, background_method="1.0th percentile of the MIP",
                     **lmproc_stats(img[c]))
                for c, nm in ((0, "GFP"), (1, "RFP")) for pop in ("all_voxels", "mip")]
        pd.DataFrame(rows).to_csv(os.path.join(adir, name + "__intensity_stats.csv"), index=False)
        r01.append(dict(item_id=iid, ome_tiff_relpath=os.path.relpath(tif, root), pixel_size_um_xyz="0.5;0.5;1", raw_rel=f"raw/{name}.vsi"))
        for c, nm, cls in ((0, "GFP", "green"), (1, "RFP", "red")):
            r03.append(dict(item_id=iid, acq_date="2000-01-01", session_folder="S1", channel=c, name=nm, em_class=cls, exposure_s=0.1,
                            sig_strict=f"sig-{cls}", sig_relaxed=f"rel-{cls}", excitation=json.dumps([{"nm": 488.0 if c == 0 else 561.0, "pct": 5.0}]),
                            detector="camera", band_begin_nm=500 if c == 0 else 580, band_end_nm=550 if c == 0 else 650, band_confidence="filter set",
                            gain=1, objective="obj 10x", Zoom=1, PixelDwellTime=np.nan, FrameAverage=1, Line_Accumulation=1))
        role = ROLE[iid]
        r04.append(dict(item_id=iid, acq_date="2000-01-01", session_folder="S1", image_name=name, organism="orgA", instrument="instr",
                        ch_family="SpinSR_SD", series_class="raw", parent_item=np.nan, unit_role="independent observation (raw acquisition)",
                        treatment={"ref": "untreated", "treated": "construct-A", "pos": "positive control: construct-P"}[role],
                        reference_class={"ref": REF_CLASS, "treated": np.nan, "pos": POS_CLASS}[role],
                        expected_colour=np.nan if role == "ref" else "green", expected_channels=np.nan if role == "ref" else "0",
                        secondary_channels=np.nan,
                        channel_map_status="reference (no expected fluorophore channel)" if role == "ref" else "resolved",
                        fl_classes="green;red", flim="n", flim_no_stored_decay=False, assessability="assessable", objective="obj 10x",
                        control_tier=np.nan if role == "ref" else "A same date, negative control, settings matched",
                        n_control=0 if role == "ref" else len(refs), control_items=np.nan if role == "ref" else ";".join(refs),
                        tif_path=tif, analysis_dir=adir))
    pd.DataFrame(r01).to_csv(os.path.join(qc, "01_sheet_catalogue_reconciliation.csv"), index=False)
    pd.DataFrame(r03).to_csv(os.path.join(qc, "03_acquisition_settings_per_channel.csv"), index=False)
    pd.DataFrame(r04).to_csv(os.path.join(qc, "04_control_assignment.csv"), index=False)
    # no FLIM acquisition: header-only lifetime tables with the '#' provenance line the lifetime step writes
    fd = os.path.join(qc, "flim"); os.makedirs(fd, exist_ok=True)
    for name, cols in (("flim_flags.csv", ["item_id", "flim_flag", "flag_reason", "part_a_class"]),
                       ("flim_flags_sensitivity.csv", ["item_id", "treatment", "flim_role", "flag_differs_between_settings"]),
                       ("flim_pulse_resolved_per_line.csv", ["item_id", "flim_channel", "is_baseline_reference", "acq_date", "excitation_config",
                                                             "band", "line_nm", "usable", "minor_pulse", "tau_int_ns", "g", "s"]),
                       ("flim_evidence_per_channel.csv", ["item_id", "flim_channel", "is_expected_channel", "excitation_config", "band"])):
        with open(os.path.join(fd, name), "w", encoding="utf-8") as fh:
            fh.write(f"# {name} - synthetic, no FLIM acquisition\n" + ",".join(cols) + "\n")
    # blinded review: round 1 scored every item, round 2 one blind repeat (dropped by consolidate)
    vr = os.path.join(qc, "visual_review"); os.makedirs(vr, exist_ok=True)
    score = {"IT-04": "S", "IT-06": "S", "IT-05": "A"}
    pd.DataFrame([dict(item_id=i, code=f"V{k + 1:03d}", visual_score=score.get(i, "N"), visual_note="synthetic")
                  for k, i in enumerate(GREEN)]).to_csv(os.path.join(vr, "visual_review_unblinded.csv"), index=False)
    pd.DataFrame([dict(item_id="IT-04", code="W001", visual_score="S", visual_note="synthetic", why="blind repeat of round 1 (V004, S)")]
                 ).to_csv(os.path.join(vr, "visual_review_round2_unblinded.csv"), index=False)
    dd = os.path.join(qc, "duplicates"); os.makedirs(dd, exist_ok=True)
    pd.DataFrame(columns=["dup_set", "item_id", "keep_item", "action", "basis"]).to_csv(os.path.join(dd, "duplicate_sets.csv"), index=False)
    return root, qc


def same_draw(qc):
    """Give the scores of round 1 the codes of the stored key, as when they are joined to it: review-select and consolidate compare the two."""
    vr = os.path.join(qc, "visual_review")
    p = os.path.join(vr, "visual_review_unblinded.csv")
    key, scores = (pd.read_csv(f, dtype={"item_id": str}) for f in (os.path.join(vr, "review_key_UNBLINDED.csv"), p))
    scores.assign(code=scores.item_id.map(dict(zip(key.item_id, key.code)))).to_csv(p, index=False)
