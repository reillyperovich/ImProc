# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
lmproc.csmip - channel names for cellSens projections (*_Maximum_Z.vsi -> __CSMIP).

cellSens projection files store no channel names (Bio-Formats returns none),
so the catalogue marks every channel UNKNOWN. Rule: inherit the channel NAMES of the projected parent image (the raw or
deconvolved stack the projection was made from; catalogue column
`raw_parent`) ONLY when the channel count and order are proven to match, and
record 'inherited from <parent>' in the OME annotations and in the reports.
PNGs stay grey: only names are inherited (role stays UNKNOWN, colour empty).

Proof of count and order (all must hold, else the names stay empty and the
reason is recorded):
  1. the catalogue names exactly one converted parent series for the CSMIP;
  2. that parent was converted and verified (conversion.json status 'ok');
  3. same channel count, same XY size, single-sample (non-RGB) pixels, and
     the projection itself has Z = T = 1;
  4. the parent's channel names are all known;
  5. pixel identity: for every CSMIP channel c, the fraction of pixels equal
     to the parent's maximum-intensity projection over Z (t = 0) of channel c
     is >= min_equal_fraction (default 0.999), and c is the unique best match
     in that row of the equal-fraction matrix (so a permutation is refused).
     The parent MIP is computed from the parent's verified lossless OME-TIFF
     (IFD i = plane_zct[i] of its conversion.json), i.e. from the same decoded
     pixels as the source.
A cellSens maximum projection of a stack is expected to equal the MIP over Z of
that stack pixel for pixel; the rule checks this for every projection and never
assumes it. Every decision, with its reason, is listed in
reports/csmip_channel_names.csv.

Credit: Reilly Perovich (ORCID 0009-0002-2767-9060).
"""
from __future__ import annotations

import json
import os

import numpy as np

DEFAULTS = {"inherit_channel_names": True, "inherit_min_equal_fraction": 0.999}


def settings(cfg: dict | None) -> dict:
    """cs_projection settings with defaults for keys missing from older configs."""
    c = dict(DEFAULTS)
    c.update({k: v for k, v in ((cfg or {}).get("cs_projection") or {}).items()})
    return c


def equal_fraction_matrix(cs_planes: np.ndarray, parent_mip: np.ndarray) -> np.ndarray:
    """M[i, j] = fraction of pixels where CSMIP channel i == parent MIP channel j.
    cs_planes [C, y, x], parent_mip [C', y, x] (same y, x)."""
    a = np.asarray(cs_planes)
    b = np.asarray(parent_mip)
    if a.shape[1:] != b.shape[1:]:
        raise ValueError(f"XY shapes differ: {a.shape[1:]} vs {b.shape[1:]}")
    m = np.zeros((a.shape[0], b.shape[0]))
    for i in range(a.shape[0]):
        for j in range(b.shape[0]):
            m[i, j] = float(np.mean(a[i] == b[j]))
    return m


def decide(cs_planes: np.ndarray, parent_mip: np.ndarray, parent_names: list,
           min_equal_fraction: float = 0.999) -> dict:
    """Pure decision (no I/O): may the CSMIP inherit parent_names in order?
    Returns {inherit: bool, reason: str, equal_fraction: [[...]]}."""
    a, b = np.asarray(cs_planes), np.asarray(parent_mip)
    out = {"inherit": False, "reason": "", "equal_fraction": None}
    if a.ndim != 3 or b.ndim != 3:
        out["reason"] = f"unsupported array shapes {a.shape} / {b.shape}"
        return out
    if a.shape[0] != b.shape[0]:
        out["reason"] = f"channel count differs: CSMIP {a.shape[0]} vs parent {b.shape[0]}"
        return out
    if a.shape[1:] != b.shape[1:]:
        out["reason"] = f"XY size differs: CSMIP {a.shape[2]}x{a.shape[1]} vs parent {b.shape[2]}x{b.shape[1]}"
        return out
    if len(parent_names) != a.shape[0] or any(not n or str(n) in ("None", "nan") for n in parent_names):
        out["reason"] = f"parent channel names incomplete: {parent_names}"
        return out
    m = equal_fraction_matrix(a, b)
    out["equal_fraction"] = np.round(m, 6).tolist()
    for i in range(m.shape[0]):
        row = m[i]
        if row[i] < min_equal_fraction:
            out["reason"] = (f"channel {i}: only {row[i]:.6f} of pixels equal the parent MIP of channel {i} "
                             f"(< {min_equal_fraction})")
            return out
        others = np.delete(row, i)
        if others.size and others.max() >= row[i]:
            out["reason"] = f"channel {i}: parent channel {int(np.argmax(row))} matches as well or better (order ambiguous)"
            return out
    out["inherit"] = True
    out["reason"] = (f"every channel pixel-identical to the parent MIP over Z of the same index "
                     f"(min equal fraction {float(np.min(np.diag(m))):.6f} >= {min_equal_fraction})")
    return out


def parent_mip_from_ome(path: str, plane_zct: list, size_c: int) -> np.ndarray:
    """Per-channel maximum over Z at t = 0 from a lossless lmproc OME-TIFF
    (IFD i holds plane_zct[i] = (z, c, t))."""
    import tifffile
    mip = None
    with tifffile.TiffFile(path) as tf:
        pages = tf.pages
        for i, (z, c, t) in enumerate(plane_zct):
            if int(t) != 0:
                continue
            a = pages[i].asarray()
            if mip is None:
                mip = np.zeros((size_c,) + a.shape, a.dtype)
                mip[:] = np.iinfo(a.dtype).min if np.issubdtype(a.dtype, np.integer) else -np.inf
            np.maximum(mip[int(c)], a, out=mip[int(c)])
    return mip


def inherit_names(row: dict, info: dict, read_csmip_plane, chans: list, cfg: dict) -> tuple[list, dict | None]:
    """Apply the rule to one catalogue row about to be converted.
    read_csmip_plane(c) -> 2-D array of CSMIP channel c (z = 0, t = 0).
    Returns (chans, record); record is None for non-CSMIP rows."""
    if row.get("file_class") != "cs_projection":
        return chans, None
    pc = settings(cfg)
    rec = {"rule": "lmproc.csmip: inherit parent channel names only if count and order "
                   "are proven by per-channel pixel identity with the parent MIP over Z",
           "status": "not-inherited", "reason": "", "parent": "", "parent_series": None, "parent_out_base": "",
           "names": [], "min_equal_fraction": pc["inherit_min_equal_fraction"], "equal_fraction": None}
    if not pc.get("inherit_channel_names", True):
        rec["reason"] = "disabled in config (cs_projection.inherit_channel_names: false)"
        return chans, rec
    if any(c.get("name") for c in chans):
        rec["status"], rec["reason"] = "not-needed", "projection already has channel names"
        return chans, rec
    rp = row.get("raw_parent")
    if not isinstance(rp, str) or not rp:
        rec["reason"] = "no projected parent image in the catalogue (raw_parent empty)"
        return chans, rec
    parents = row.get("_csmip_parents")          # JSON text from cli/attach_parents ('' = none)
    if isinstance(parents, str):
        parents = json.loads(parents) if parents.strip() else []
    elif not isinstance(parents, list):
        parents = []
    rec["parent"] = rp
    if len(parents) != 1:
        rec["reason"] = f"{len(parents)} converted parent series in {os.path.basename(rp)} (need exactly 1)"
        return chans, rec
    p = parents[0]
    rec["parent_series"], rec["parent_out_base"] = p.get("series"), p.get("out_base")
    from .convert import STATUS_RECORD_OF_ANOTHER, recorded_conversion
    status, pj = recorded_conversion(p)
    if status is None or not os.path.exists(p["out_tif"]):
        rec["reason"] = "parent not converted (no verified OME-TIFF / conversion.json)"
        return chans, rec
    if status == STATUS_RECORD_OF_ANOTHER:
        rec["reason"] = "the output under the name of the parent was made from another source file or series"
        return chans, rec
    if status != "ok":
        rec["reason"] = f"parent conversion status {status!r}"
        return chans, rec
    pinfo = pj["series_info"]
    if info["rgb_channel_count"] != 1 or pinfo.get("rgb_channel_count") != 1:
        rec["reason"] = "RGB (multi-sample) pixels: not supported by the rule"
        return chans, rec
    if info["size_z"] != 1 or info["size_t"] != 1:
        rec["reason"] = f"projection has Z={info['size_z']}, T={info['size_t']} (expected 1, 1)"
        return chans, rec
    if pinfo["size_c"] != info["size_c"]:
        rec["reason"] = f"channel count differs: CSMIP {info['size_c']} vs parent {pinfo['size_c']}"
        return chans, rec
    if (pinfo["size_x"], pinfo["size_y"]) != (info["size_x"], info["size_y"]):
        rec["reason"] = (f"XY size differs: CSMIP {info['size_x']}x{info['size_y']} vs parent "
                         f"{pinfo['size_x']}x{pinfo['size_y']}")
        return chans, rec
    pnames = [c.get("name") for c in pj.get("channels") or []]
    cs = np.stack([np.asarray(read_csmip_plane(c)) for c in range(info["size_c"])])
    mip = parent_mip_from_ome(pj["output"], pj["plane_zct"], pinfo["size_c"])
    d = decide(cs, mip, pnames, float(pc["inherit_min_equal_fraction"]))
    rec["equal_fraction"], rec["reason"] = d["equal_fraction"], d["reason"]
    if not d["inherit"]:
        return chans, rec
    src_txt = f"inherited from {p['out_base']} ({os.path.basename(rp)}, series {p.get('series')})"
    new = []
    for c in range(info["size_c"]):
        ch = dict(chans[c]) if c < len(chans) else {"index": c, "role": "UNKNOWN", "colour": None, "rule": ""}
        ch["name"] = pnames[c]
        ch["name_source"] = src_txt
        ch["rule"] = (ch.get("rule") or "") + ";name-inherited-from-parent(pixel-identical MIP)"
        new.append(ch)                      # role/colour unchanged -> grey PNGs only
    rec["status"], rec["names"] = "inherited", pnames
    return new, rec


def attach_parents(todo, series):
    """Return `todo` with column `_csmip_parents` (JSON list of the converted parent
    series of each cs_projection row: path, series, out_base, out_tif, rel) and the
    cs_projection rows moved to the end (stable), so that every parent is
    converted - and its MIP available - before its projection."""
    import pandas as pd
    todo = todo.copy()
    conv = series[series.action == "convert"]
    by_path = {p: g for p, g in conv.groupby("path")}
    vals = []
    for r in todo.itertuples():
        rp = getattr(r, "raw_parent", "")
        if getattr(r, "file_class", "") != "cs_projection" or not isinstance(rp, str) or not rp:
            vals.append("")
            continue
        g = by_path.get(rp)
        vals.append(json.dumps([] if g is None else [
            dict(path=x.path, series=int(x.series), out_base=x.out_base, out_tif=x.out_tif,
                 rel=x.rel if isinstance(getattr(x, "rel", None), str) else "")
            for x in g.itertuples()]))
    todo["_csmip_parents"] = vals
    last = (todo.get("file_class", pd.Series("", index=todo.index)) == "cs_projection").to_numpy()
    return pd.concat([todo[~last], todo[last]])
