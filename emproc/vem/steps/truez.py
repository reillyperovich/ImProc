# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
emproc.vem.steps.truez -- quantify "true Z" resampling and its effect on noise.

Purpose
    A "true Z" volume is NOT the raw data: every virtual slice is a linear blend of two
    physical slices that were milled at irregular Z spacing (see emproc.vem.fibics). This step
      (A) summarises physical vs virtual Z spacing for every interpolation sidecar listed in
          the inventory (files named "*_interpolation.xml") and for the sidecar configured as
          truez.interpolation_xml, even when its folder was not inventoried; identical copies
          are counted once, so the table is never empty;
      (B) for one volume that has both the MRC and its sidecar, measures per-slice noise and
          tests the prediction that blending scales the noise standard deviation by
          sqrt(w^2 + (1-w)^2), where w = File1Fraction (1.0 for a pure slice, 0.707 for a
          50/50 blend, assuming independent noise in the two source slices).
    Consequence for a pipeline: noise in a true-Z volume is slice-dependent and correlated
    along Z, so self-supervised denoisers that assume independent voxel noise should be
    trained on the physical slices, not on the true-Z volume.

Inputs (configuration section `truez`)
    mrc                 8-bit true-Z MRC volume for part B (bytes that IMOD made signed are read as value + 128, since 1.4.1)
    interpolation_xml   its interpolation sidecar
    margin_px           optional, default 40 (an error when it leaves nothing): pixels trimmed inside the region that is valid
                        (non-zero) in all slices
    regime_step         optional, default 0.15: relative step in the smoothed noise level that
                        starts a new noise regime
    inventory_csv       optional; default <work_dir>/inventory/inventory.csv (step `inventory`)
Outputs (<work_dir>/truez/)
    z_interpolation_summary.csv   one row per distinct sidecar: xml, n_virtual_slices,
                                  n_physical_files, virtual_dz_nm (without its sign since 1.4.1: Z can fall), physical_dz_nm_median / p05 /
                                  p95 / max, z_span_um, source_dir, n_physical_dz_left_out.
                                  n_physical_files counts the slices that the sidecar names: only some, where
                                  the virtual spacing is coarser than the milled one. physical_dz_nm_* are
                                  single milling steps (since 1.4.1). Before, distances across unnamed slices
                                  counted too: all four values, the median included, could be several times
                                  too large. Wide steps are named more often than narrow ones, so with
                                  irregular milling and a coarse virtual spacing the median is an upper estimate
    noise_vs_blend.csv            per virtual slice: virtual_slice, w, predicted_factor, sigma,
                                  src1, src2, fraction_at_254_255 (since 1.5: part of the pixels of the crop
                                  at 254 or 255; the noise of a slice with many of them is too low)
    noise_regimes.csv             per noise regime: first_slice, last_slice, n, sigma_median,
                                  spearman_rho, p_value, sigma_near_half_blend, n_half,
                                  sigma_near_pure, n_pure, ratio_half_to_pure, ratio_predicted (since 1.5: the same ratio of the
                                  predicted factors; compare with this one, not with 0.707, because the two groups
                                  hold more than exact halves and pure slices: about 0.75); a piece shorter
                                  than 15 slices has the first four only (since 1.5)
Method notes
    Valid crop: the acquisition field of view can change during a run and the software pads
    with zeros; zero padding would bias any noise estimate, so the largest window that is
    non-zero in every slice is used, shrunk by margin_px. The largest fraction of zero pixels
    inside that crop over all slices must not exceed ZERO_FRACTION_MAX (1 %); above it the
    crop still holds padding (or clipped pixels), the noise estimates are biased, and the
    step returns 1 (FAILED) after the tables are written. Pixels at 255, or at 254, where many microscopes clip white, are clipped, too: they lower the noise value of
    their slice. Slices with more than WHITE_FRACTION_MAX (1 %) of them get a WARNING (since 1.5); the exit code stays,
    because bright objects such as resin edges or metal can reach it in a good image.
    Regimes: acquisition settings can change during a run, giving step changes in noise level.
    The series is split where the 9-slice running median jumps by more than regime_step times
    the overall median; pieces shorter than 15 slices (transitions) are not analysed; they are named on the screen.
    "Near half blend" means predicted factor < 0.78, "near pure" > 0.95.
How to run
    python -m emproc.vem --config <yaml> --steps inventory,truez
Runtime: reads the volume once (memory-mapped, one slice at a time); scales with its size.
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import hashlib
import os

import numpy as np
import pandas as pd

from emproc.vem.fibics import parse_interpolation_xml
from emproc.vem.mrc import open_mrc_uint8, read_mrc_header, zero_slices_at_end
from emproc.vem.noise import noise_sigma
from emproc.vem.steps.mrc import inventory_table

SUMMARY_COLUMNS = ["xml", "n_virtual_slices", "n_physical_files", "virtual_dz_nm", "physical_dz_nm_median",
                   "physical_dz_nm_p05", "physical_dz_nm_p95", "physical_dz_nm_max", "z_span_um", "source_dir",
                   "n_physical_dz_left_out"]
DZ_TOLERANCE = 0.01        # largest relative difference between the slice spacing of the MRC header and of the sidecar
ZERO_FRACTION_MAX = 0.01   # largest zero-pixel fraction inside the crop of any slice that counts as "no padding"
WHITE_FRACTION_MAX = 0.01  # largest fraction of pixels at 254 or 255 inside the crop of a slice that is not named
REGIME_COLUMNS = ["first_slice", "last_slice", "n", "sigma_median", "spearman_rho", "p_value",
                  "sigma_near_half_blend", "n_half", "sigma_near_pure", "n_pure", "ratio_predicted"]


def summarise_xmls(inv: pd.DataFrame, extra=()) -> pd.DataFrame:
    """Part A: one row per distinct interpolation sidecar (duplicates removed by MD5 of the content).

    `extra`: sidecar paths summarised in addition to those of the inventory (the configured one)."""
    rows, seen = [], set()
    paths = [os.path.join(r.root, r.reldir, r["name"])
             for _, r in inv[inv["name"].astype(str).str.endswith("_interpolation.xml")].iterrows()]
    for path in paths + [str(p) for p in extra]:
        with open(path, "rb") as fh:
            digest = hashlib.md5(fh.read()).hexdigest()
        if digest in seen:
            continue
        seen.add(digest)
        ip = parse_interpolation_xml(path)
        dv = np.abs(np.diff(ip["virtual_z_um"])) * 1000.0      # nm
        dv = dv if len(dv) else np.array([np.nan])     # one virtual slice
        dp = ip["physical_dz_um"] * 1000.0             # nm
        if ip["n_dz_left_out"]:
            print(f"{os.path.basename(path)}: {ip['n_dz_left_out']} of {len(ip['physical_z_um']) - 1} distances between the physical "
                  "slices that it names are left out of physical_dz_nm: other milled slices, which it does not name, may lie between")
        if not len(dp):
            print(f"{os.path.basename(path)}: no milled slice spacing, because its source files "
                  + ("name fewer than two positions (z=<number>um)" if len(ip["physical_z_um"]) < 2 else
                     "do not show which slices are neighbours"))
            dp = np.array([np.nan])
        rows.append(dict(xml=os.path.basename(path), n_virtual_slices=len(ip["w"]),
                         n_physical_files=ip["n_physical_files"],
                         virtual_dz_nm=round(float(np.median(dv)), 3),
                         physical_dz_nm_median=round(float(np.median(dp)), 2),
                         physical_dz_nm_p05=round(float(np.percentile(dp, 5)), 2),
                         physical_dz_nm_p95=round(float(np.percentile(dp, 95)), 2),
                         physical_dz_nm_max=round(float(dp.max()), 2),
                         z_span_um=round(float(np.ptp(ip["virtual_z_um"])), 3),
                         source_dir=ip["source_dir"], n_physical_dz_left_out=ip["n_dz_left_out"]))
    return pd.DataFrame(rows, columns=SUMMARY_COLUMNS)


def common_valid_crop(vol, margin: int) -> tuple[slice, slice]:
    """Largest x/y window that is non-zero in every slice, shrunk by `margin` (see Method notes)."""
    nz, ny, nx = vol.shape

    def first_last(line_of) -> np.ndarray:
        found = [np.flatnonzero(np.asarray(line_of(z)) > 0) for z in range(nz)]
        empty = [z for z, f in enumerate(found) if not len(f)]
        if empty:                                      # up to 1.4.0 an IndexError without a reason
            raise ValueError(f"nothing to measure: {len(empty)} of {nz} virtual slices hold only zeros along a line through their middle "
                             f"(slices {', '.join(map(str, empty[:10]))}{', ...' if len(empty) > 10 else ''}, counted from 0): no region is "
                             "valid in all slices")
        return np.array([f[[0, -1]] for f in found])

    xs = first_last(lambda z: vol[z, ny // 2, :])
    xc = int((xs[:, 0].max() + xs[:, 1].min()) // 2)   # a column inside the common x range
    ys = first_last(lambda z: vol[z, :, xc])
    x0, x1 = int(xs[:, 0].max()) + margin, int(xs[:, 1].min()) - margin
    y0, y1 = int(ys[:, 0].max()) + margin, int(ys[:, 1].min()) - margin
    if x1 - x0 < 3 or y1 - y0 < 1:                     # up to 1.4.0: no noise value in any slice, and the step ended ok
        raise ValueError(f"nothing to measure: the region that is valid in all slices has {x1 - x0 + 2 * margin + 1} x "
                         f"{y1 - y0 + 2 * margin + 1} pixels, and truez.margin_px takes {margin} off at each side; give a smaller margin_px")
    fov_changes = np.flatnonzero((np.abs(np.diff(np.hstack([xs, ys]), axis=0)) > 50).any(axis=1)) + 1        # all four edges (known issue 540)
    print(f"valid crop x {x0}:{x1}, y {y0}:{y1}; field of view changes at virtual slices {fov_changes.tolist()}")
    return slice(y0, y1), slice(x0, x1)


def run(cfg) -> int:
    """Write the three tables. Returns 1 if the crop holds more zero pixels than ZERO_FRACTION_MAX, or if the slice
    spacing of the MRC header and of the sidecar disagree by more than DZ_TOLERANCE (since 1.4.1), else 0."""
    from scipy.stats import spearmanr

    out = cfg.out_dir("truez")
    margin = cfg.get("truez", "margin_px", 40)
    step = cfg.get("truez", "regime_step", 0.15)
    inv = inventory_table(cfg, "truez")

    # ---- Part A ------------------------------------------------------------
    summ = summarise_xmls(inv, extra=[cfg.require("truez", "interpolation_xml")])
    summ.to_csv(out / "z_interpolation_summary.csv", index=False)
    print(summ.drop(columns=["source_dir"]).to_string(index=False))

    # ---- Part B ------------------------------------------------------------
    mrc_path, xml_path = cfg.require("truez", "mrc"), cfg.require("truez", "interpolation_xml")
    vol = open_mrc_uint8(mrc_path)
    ip = parse_interpolation_xml(xml_path)
    nz = vol.shape[0]
    if len(ip["w"]) != nz:
        raise ValueError(f"sidecar and MRC disagree on the number of virtual slices ({len(ip['w'])} vs {nz})")
    hdr_dz = read_mrc_header(mrc_path)["voxel_z_nm"]
    zs = ip["virtual_z_um"]                      # mean spacing over the volume: the sidecar rounds each Z value
    xml_dz = float(abs(zs[-1] - zs[0]) / (nz - 1) * 1000.0) if nz > 1 else float("nan")
    if nz > 1:
        print(f"virtual dz: MRC header {hdr_dz:.3f} nm vs sidecar {xml_dz:.3f} nm "
              f"(ratio {hdr_dz / xml_dz:.4f}; (nz-1)/nz = {(nz - 1) / nz:.4f})")
    else:
        print("virtual dz: the volume has one slice, so there is no spacing to compare")
    # The header stores nz or nz - 1 spacings over nz slices; any other ratio means that the two disagree (NaN too).
    if nz > 1 and abs(hdr_dz / xml_dz - 1) > DZ_TOLERANCE >= abs(hdr_dz / xml_dz / ((nz - 1) / nz) - 1):
        print(f"WARNING: the spacing of the MRC header is {1 - hdr_dz / xml_dz:.1%} smaller than that of the sidecar. This is taken for the length of {nz - 1} steps "
              f"divided by {nz} slices, as some programs write it; in a volume of so few slices a wrong size can look the same")
    dz_agree = nz == 1 or any(abs(hdr_dz / xml_dz / f - 1) <= DZ_TOLERANCE for f in (1.0, (nz - 1) / nz))

    ysl, xsl = common_valid_crop(vol, margin)
    empty = zero_slices_at_end(mrc_path)         # by the stored bytes: a signed byte 0 is read as 128 (known issue 215)
    if empty:
        raise ValueError(f"nothing to measure: the last {empty} of {nz} virtual slices hold only zeros (slices {nz - empty} to {nz - 1}, "
                         "counted from 0): the copy may have been stopped")
    pred = np.sqrt(ip["w"] ** 2 + (1.0 - ip["w"]) ** 2)
    sigma, white = np.empty(nz), np.empty(nz)
    zero_frac = 0.0
    for z in range(nz):
        crop = np.asarray(vol[z, ysl, xsl])
        zero_frac = max(zero_frac, float((crop == 0).mean()))
        white[z] = float((crop >= 254).mean())
        sigma[z] = noise_sigma(crop)
    print(f"largest zero fraction inside the crop: {zero_frac:.4f} (must be ~0)")
    clipped = np.flatnonzero(white > WHITE_FRACTION_MAX)
    if len(clipped):
        print(f"WARNING: more than {WHITE_FRACTION_MAX:.0%} of the pixels inside the crop are 254 or 255, the values at which white is clipped, in {len(clipped)} of {nz} slices "
              f"(up to {white.max():.1%}; slices {', '.join(map(str, clipped[:10]))}{', ...' if len(clipped) > 10 else ''}, counted from 0): their "
              "noise values are too low, and a step in the noise can be a step in the brightness")
    pd.DataFrame(dict(virtual_slice=np.arange(nz), w=ip["w"], predicted_factor=pred, sigma=sigma,
                      src1=ip["src1"], src2=ip["src2"], fraction_at_254_255=np.round(white, 6))).to_csv(out / "noise_vs_blend.csv", index=False)

    # Regimes: split where the 9-slice running median jumps by more than `step` (relative).
    med = pd.Series(sigma).rolling(9, center=True, min_periods=1).median().to_numpy()
    cuts = [0] + (np.flatnonzero(np.abs(np.diff(med)) > step * np.median(med)) + 1).tolist() + [nz]
    rows, short = [], []
    for a, b in zip(cuts[:-1], cuts[1:]):
        if b - a < 15:          # transition slices between regimes are not analysed; their row holds the number of slices only (since 1.5)
            short.append((a, b - 1))
            rows.append(dict(first_slice=a, last_slice=b - 1, n=b - a, sigma_median=round(float(np.median(sigma[a:b])), 2)))
            continue
        rho, p = spearmanr(pred[a:b], sigma[a:b])
        f = pred[a:b]
        half = sigma[a:b][pred[a:b] < 0.78]     # close to a 50/50 blend
        pure = sigma[a:b][pred[a:b] > 0.95]     # close to a single physical slice
        rows.append(dict(first_slice=a, last_slice=b - 1, n=b - a, sigma_median=round(float(np.median(sigma[a:b])), 2),
                         spearman_rho=round(float(rho), 2), p_value=float(p),
                         sigma_near_half_blend=round(float(np.median(half)), 2) if len(half) else np.nan,
                         n_half=len(half),
                         sigma_near_pure=round(float(np.median(pure)), 2) if len(pure) else np.nan,
                         n_pure=len(pure),
                         ratio_predicted=round(float(np.median(f[f < 0.78]) / np.median(f[f > 0.95])), 2) if len(half) and len(pure) else np.nan))
    reg = pd.DataFrame(rows, columns=REGIME_COLUMNS)
    reg.insert(len(REGIME_COLUMNS) - 1, "ratio_half_to_pure", (reg.sigma_near_half_blend / reg.sigma_near_pure).round(2))
    reg.to_csv(out / "noise_regimes.csv", index=False)
    print(reg.to_string(index=False))
    if short:
        print(f"not analysed, because the piece is shorter than 15 slices: {sum(b - a + 1 for a, b in short)} of {nz} slices ("
              + ", ".join(f"{a} to {b}" for a, b in short[:10]) + (f" and {len(short) - 10} more pieces" if len(short) > 10 else "") + ")")
    print(f"wrote z_interpolation_summary.csv, noise_vs_blend.csv and noise_regimes.csv in {out}")
    if zero_frac > ZERO_FRACTION_MAX:
        print(f"FAILED: largest zero fraction inside the crop {zero_frac:.4f} exceeds {ZERO_FRACTION_MAX}: the crop "
              f"holds zero padding, so the noise values in noise_vs_blend.csv and noise_regimes.csv are biased "
              f"(see the valid crop printed above; truez.margin_px trims it)")
        return 1
    if not dz_agree:
        if not hdr_dz > 0:
            print(f"FAILED: the MRC header holds no slice spacing, so the one of the sidecar ({xml_dz:.3f} nm) is not confirmed")
            return 1
        print(f"FAILED: the slice spacing of the MRC header ({hdr_dz:.3f} nm) and of the sidecar ({xml_dz:.3f} nm) disagree "
              f"by more than {DZ_TOLERANCE:.0%}: one of them is wrong, or the sidecar belongs to another volume")
        return 1
    return 0
