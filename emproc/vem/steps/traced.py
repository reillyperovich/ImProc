# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
emproc.vem.steps.traced -- find which Z slices of each hand-segmented object were traced by a person
and which were filled in by Dragonfly's Z interpolation.

Why
    A common way to segment a volume by hand is to trace an object on every n-th slice and let
    the software interpolate in between. Only traced slices are human annotation; interpolated
    slices must not be used as ground truth for training or evaluation.

Evidence, strongest first
    1. DIRECT -- undo buffer. A session stores, for many ROIs, a hidden ROI titled
       "undoROI<GUID of the edited object>CxvVolume_ROI" holding the object's state before its
       LAST edit. When the object itself is filled along z but its undo buffer occupies only
       isolated slices (pieces of at most 2 slices on average, since 1.5: before, two thick pieces with a wide gap counted, too), the buffer is the state before interpolation and its slices are the
       traced ones. (The file does not name the last operation; "interpolation" is inferred
       from the sparse pattern. The validation table reports on how many of those slices the
       final object is still identical to the buffer's outline.) Both conditions are required:
       an object that is itself only partly filled has an undo buffer that is NOT a
       pre-interpolation state.
    2. DIRECT -- sparse whole-slice labels. Multi-ROIs that occupy only a few isolated slices (the same rule; since 1.5 also
       one slice alone, and slices of which no two touch, for example every second one)
       of the full grid (for example the training slices of a deep-learning model), and
       single-slice multi-ROIs (for example the label frames of the Segmentation Wizard), which
       are placed in the volume by their own z origin. They are listed as annotated slices; HOW
       they were produced (painted from scratch or corrected model output) is NOT KNOWN.
    3. INFERRED -- slice-shape analysis, for per-object ROIs without evidence 1:
         rim index  = (area(z) - mean(area(z-1), area(z+1))) / boundary pixels(z)
                      a traced slice is "fatter" than its interpolated neighbours;
         odd pixels = pixels where slice z differs from both neighbours while they agree
                      (zero on interpolated slices);
         a slice at the end of a labelled z-range is taken as traced (ASSUMED: interpolation
         does not extrapolate), and so is a slice between two empty ones. A slice inside the
         range that has an empty slice on one side only is uncertain (since 1.4.1; before, it was
         called traced): it can be interpolated and its neighbour erased afterwards.
       Call: yes if rim >= rim_yes or end slice; uncertain if rim >= rim_uncertain or odd > 0;
       else no. The two thresholds are dataset-dependent: read them off the distribution of
       the rim index in your own data (look for the valley between the two modes) and state
       that they were tuned on the same objects. Independent support comes from the validation
       table: the detector is scored against evidence 1 on every object that has both, and
       the share of flagged slices that fall on a round slice number (a multiple of
       round_multiple in Dragonfly's 1-based numbering) is compared with the base rate.
       Where no object has both, a WARNING says that the calls were not tested (since 1.5). The step looks at
       slices along z only: an object that was traced along x or y gets calls that mean nothing.
    Not covered: other saved versions of the session (see the step `versions`) and class-level
    objects, for which no evidence is derived here.

Inputs (configuration)
    session.path                  the session file (or --session)
    traced.object_roi_prefixes    per-object ROIs are those whose title starts with one of these
    traced.rim_yes                rim index at or above which a slice is called traced
    traced.rim_uncertain          rim index at or above which a slice is called uncertain
    traced.sparse_below           an object is "sparse along z" if it occupies less than this
                                  fraction of the slices in its z-range
    traced.filled_from            ... and "filled along z" if it occupies at least this fraction
    traced.round_multiple         slice-number multiple used for the round-number check
Outputs (<work_dir>/traced/)
    traced_slices.csv                      object, guid, slice (0-based), slice_dragonfly (1-based),
                                           labelled_voxels, traced (yes/no/uncertain), evidence_type,
                                           source_session, detector_call, rim_index, odd_pixels
    traced_slices_summary.csv              per object: evidence, z_first, z_last, labelled_slices,
                                           traced_yes, uncertain, median_spacing, fraction_traced, tag,
                                           source_session (the last two since 1.4.1)
    traced_slices_detector_validation.csv  detector call x direct evidence counts, sensitivity,
                                           precision, round-number rates, the thresholds used
    With --session or --tag on the command line the names end in _<tag> (since 1.4.1).
How to run
    python -m emproc.vem --config <yaml> --steps traced
Runtime: every ROI and multi-ROI is decoded; per-object ROIs are also painted into a dense
    volume as large as the box around the object (up to 1.4.2 as large as the grid). Memory: about 4 bytes per
    voxel of the box while one object is measured.
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from pathlib import Path

import numpy as np
import pandas as pd

from emproc.vem import caifz

ROW_COLUMNS = ["object", "guid", "slice", "slice_dragonfly", "labelled_voxels", "traced", "evidence_type",
               "source_session", "detector_call", "rim_index", "odd_pixels"]
ISOLATED = 2.0                                     # slices for each piece, on average (since 1.5; known issue 384)
SUMMARY_COLUMNS = ["object", "guid", "evidence", "z_first", "z_last", "labelled_slices", "traced_yes", "uncertain",
                   "median_spacing", "fraction_traced"]


def occupied_slices(begin, end, slice_voxels, nz):
    """Per-slice occupancy (bool, length nz) of inclusive runs; a run may cover several slices."""
    occ = np.zeros(nz + 1, dtype=np.int64)
    np.add.at(occ, begin // slice_voxels, 1)
    np.add.at(occ, end // slice_voxels + 1, -1)
    return np.cumsum(occ)[:nz] > 0


def voxels_per_slice(begin, end, slice_voxels, nz):
    """Exact number of run voxels in every slice; runs that cross a slice boundary are split."""
    zb, ze = begin // slice_voxels, end // slice_voxels
    one = zb == ze
    out = np.bincount(zb[one], weights=(end - begin + 1)[one], minlength=nz).astype(np.int64)
    for b, e, z0, z1 in zip(begin[~one], end[~one], zb[~one], ze[~one]):     # rare
        for z in range(int(z0), int(z1) + 1):
            out[z] += min(e, (z + 1) * slice_voxels - 1) - max(b, z * slice_voxels) + 1
    return out


def occupancy(zs):
    """Fraction of the slices between the first and last occupied slice that are occupied."""
    return len(zs) / (zs[-1] - zs[0] + 1) if len(zs) else 0.0


def isolated(zs) -> bool:
    """True if the occupied slices stand alone: pieces of at most ISOLATED slices on average. Two thick pieces with a gap between them, such as the
    two halves of a paired organ, fill few slices of their range as well, but nobody has shown that a person drew each of their slices."""
    return len(zs) > 0 and len(zs) <= ISOLATED * (1 + np.count_nonzero(np.diff(zs) > 1))


def runs_in_slice(begin, end, z, slice_voxels):
    """The parts of the runs that lie in slice z. A run goes on from the last voxel of a slice to the first of the next when both are labelled; up to
    1.4.2 it was taken whole, with the slice in which it begins (known issue 501)."""
    first, last = z * slice_voxels, (z + 1) * slice_voxels - 1
    keep = (begin <= last) & (end >= first)
    return np.maximum(begin[keep], first), np.minimum(end[keep], last)


def shape_measures(begin, end, grid, rim_yes: float, rim_uncertain: float):
    """Per labelled slice: area, rim index, odd pixels, interior flag and the detector call."""
    from scipy import ndimage as ndi

    cross = ndi.generate_binary_structure(2, 1)
    vol, corner = caifz.runs_in_box(begin, end, grid)
    box = np.pad(vol, 1)                           # one empty voxel on each side: a slice beside the grid is an empty one
    del vol
    area = box.sum(axis=(1, 2), dtype=np.int64)
    zs = np.flatnonzero(area)
    odd = np.zeros(len(box), dtype=np.int64)
    for z in range(1, len(box) - 1):
        odd[z] = np.count_nonzero((box[z - 1] == box[z + 1]) & (box[z] != box[z - 1]))
    out = {}
    for z in zs:
        per = int((box[z] & ~ndi.binary_erosion(box[z], cross)).sum())
        interior = bool(area[z - 1] > 0 and area[z + 1] > 0)
        rim = (area[z] - (area[z - 1] + area[z + 1]) / 2) / per if interior and per else np.nan
        gap = bool(zs[0] < z < zs[-1] and (area[z - 1] > 0) != (area[z + 1] > 0))      # beside an erased slice, or an end: not known
        if gap:
            call = "uncertain"
        elif not interior:
            call = "yes"
        elif rim >= rim_yes:
            call = "yes"
        elif rim >= rim_uncertain or odd[z] > 0:
            call = "uncertain"
        else:
            call = "no"
        out[int(z) - 1 + corner[0]] = dict(labelled_voxels=int(area[z]), rim_index=rim, odd_pixels=int(odd[z]) if interior else -1,
                           interior=interior, gap=gap, detector_call=call)
    return out


def same_slices(a: dict, b: dict) -> bool:
    """True if slice k of grid a is slice k of grid b: as many slices, the same z spacing, and z origins that differ by less
    than a tenth of a slice (Dragonfly stores positions with rounding errors). An origin that is not stored counts as equal."""
    if a["n"][2] != b["n"][2] or abs(a["spacing_nm"][2] / b["spacing_nm"][2] - 1) > 1e-6:
        return False
    if a["origin_nm"] is None or b["origin_nm"] is None:
        return True
    return abs(a["origin_nm"][2] - b["origin_nm"][2]) < 0.1 * b["spacing_nm"][2]


def run(cfg) -> int:
    """Write the three traced-slice tables. Returns 1 when an entry of traced.object_roi_prefixes
    matches no named ROI of the session (a mistyped prefix would otherwise give an empty result
    and exit code 0), else 0. Single-slice multi-ROIs that cannot be placed on the full grid are
    counted, named on the console and in the validation table (they do not change the exit code)."""
    session = cfg.session_path
    out_dir = cfg.out_dir("traced")
    from emproc.vem.steps.session_read import say_order_not_confirmed
    say_order_not_confirmed(cfg)
    session_name = Path(session).name
    prefixes = tuple(cfg.require("traced", "object_roi_prefixes"))
    rim_yes, rim_uncertain = cfg.require("traced", "rim_yes"), cfg.require("traced", "rim_uncertain")
    sparse, dense = cfg.require("traced", "sparse_below"), cfg.require("traced", "filled_from")
    multiple = cfg.require("traced", "round_multiple")

    _idx, records, objs = caifz.load_session(session)
    # Objects whose voxel grid cannot be used are left out and named; a named one makes the step fail (since 1.4.1).
    bad = [o for o in objs if caifz.geometry_error(o)]
    objs = [o for o in objs if not caifz.geometry_error(o)]
    for o in bad:
        print(f"{'WARNING' if caifz.is_undo_buffer(o) else 'FAILED'}: left out: {caifz.geometry_error(o)}")
    for line in caifz.large_grid_lines(objs):
        print(line)
    rois = [o for o in objs if o["cls"] == caifz.CLASS_ROI]
    named = {o["guid"]: o for o in rois if not caifz.is_undo_buffer(o)}
    undo_of = {}                                              # guid of edited object -> undo buffer
    cut = len(caifz.UNDO_TITLE_PREFIX)
    for o in rois:
        t = o["title"] or ""
        if caifz.is_undo_buffer(o) and t[cut:cut + 32] in named:
            undo_of[t[cut:cut + 32]] = o
    print(f"session {session_name}: {len(named)} named ROIs, {len(rois) - len(named)} undo buffers "
          f"({len(undo_of)} point to a named ROI of this session)")
    unmatched = [p for p in prefixes if not any((o["title"] or "").startswith(p) for o in named.values())]

    rows, summary, conf = [], [], {}
    same_outline = n_outline = 0
    thick_undo = []                                           # objects whose undo buffer has gaps along z, but thick pieces
    for guid, o in named.items():
        nx, ny, nz = o["geom"]["n"]
        sl = nx * ny
        b, e = caifz.read_caifz_roi_runs(session, records, o)
        if b.size == 0:
            if prefixes and (o["title"] or "").startswith(prefixes):
                print(f"WARNING: ROI {o['title']!r} holds no voxel: it is in no table")
            continue
        zs = np.nonzero(occupied_slices(b, e, sl, nz))[0]
        is_object = bool(prefixes) and (o["title"] or "").startswith(prefixes)
        traced_direct = None
        if guid in undo_of and undo_of[guid]["geom"]["n"] == o["geom"]["n"] and occupancy(zs) >= dense:
            ub, ue = caifz.read_caifz_roi_runs(session, records, undo_of[guid])
            uz = np.nonzero(occupied_slices(ub, ue, sl, nz))[0] if ub.size else np.array([], dtype=np.int64)
            candidate = len(uz) > 0 and occupancy(uz) < sparse and set(uz.tolist()) <= set(zs.tolist())
            if candidate and not isolated(uz):
                thick_undo.append(o["title"])
            elif candidate:
                traced_direct = set(uz.tolist())
                for z in uz:                                  # is the final object still the traced outline there?
                    fb, fe = runs_in_slice(b, e, z, sl)
                    qb, qe = runs_in_slice(ub, ue, z, sl)
                    n_outline += 1
                    same_outline += fb.size == qb.size and bool(np.array_equal(fb, qb)) and bool(np.array_equal(fe, qe))
        if not is_object and traced_direct is None:
            continue                                          # class-level objects, masks: no evidence derived here
        meas = shape_measures(b, e, (nx, ny, nz), rim_yes, rim_uncertain) if is_object else {}
        n_yes = n_unc = 0
        traced_z = []
        for z in zs.tolist():
            m = meas.get(z, {})
            if traced_direct is not None:
                traced = "yes" if z in traced_direct else "no"
                evidence = "direct: pre-interpolation state in the undo buffer"
                if m:
                    key = (traced, m["detector_call"])
                    conf[key] = conf.get(key, 0) + 1
            else:
                traced = m["detector_call"]
                evidence = ("not known: beside an empty slice" if m["gap"] else
                            "inferred: end of labelled z-range" if not m["interior"]
                            else "inferred: slice-shape analysis")
            n_yes += traced == "yes"
            n_unc += traced == "uncertain"
            if traced == "yes":
                traced_z.append(z)
            rows.append(dict(object=o["title"], guid=guid, slice=z, slice_dragonfly=z + 1,
                             labelled_voxels=m.get("labelled_voxels", ""), traced=traced, evidence_type=evidence,
                             source_session=session_name, detector_call=m.get("detector_call", ""),
                             rim_index=round(m["rim_index"], 4) if m and np.isfinite(m["rim_index"]) else "",
                             odd_pixels=m.get("odd_pixels", "")))
        gaps = np.diff(traced_z)
        summary.append(dict(object=o["title"], guid=guid, evidence="direct (undo buffer)" if traced_direct is not None else "inferred (shape)",
                            z_first=int(zs[0]), z_last=int(zs[-1]), labelled_slices=len(zs), traced_yes=n_yes, uncertain=n_unc,
                            median_spacing=float(np.median(gaps)) if gaps.size else np.nan,
                            fraction_traced=round(n_yes / len(zs), 4)))

    # sparse whole-slice labels (training slices): multi-ROIs occupying isolated slices
    thin = []                                                 # 2 or 3 slices: neither rule applies
    pairs = []                                                # labels on two neighbouring slices: drawn on two slices, or an object two slices thick
    filled = []                                               # most slices of the range are labelled, but not all: no choice of slices either
    pieces = []                                               # thick pieces with gaps between them: a shape, not a choice of slices
    for o in [o for o in objs if o["cls"] == caifz.CLASS_MULTIROI and not caifz.is_undo_buffer(o)]:
        nx, ny, nz = o["geom"]["n"]
        if nz < 4:
            if nz > 1:
                thin.append(o["title"])
            continue
        b, e, _lab = caifz.read_caifz_multiroi_runs(session, records, o)
        if b.size == 0:
            continue
        occ = occupied_slices(b, e, nx * ny, nz)
        zs = np.nonzero(occ)[0]
        single = len(zs) == 1 or not (np.diff(zs) == 1).any()  # no two labelled slices touch, however near they are (known issue 485)
        if occupancy(zs) >= sparse and not single:
            if len(zs) == 2:
                pairs.append(f"{o['title']!r} ({zs[0]} and {zs[1]})")
            if len(zs) < zs[-1] - zs[0] + 1:
                filled.append(o["title"])
            continue
        if not isolated(zs):
            pieces.append(o["title"])
            continue
        per_slice = voxels_per_slice(b, e, nx * ny, nz)
        for z in zs.tolist():
            rows.append(dict(object=o["title"], guid=o["guid"], slice=z, slice_dragonfly=z + 1,
                             labelled_voxels=int(per_slice[z]), traced="yes",
                             evidence_type="direct: sparse whole-slice labels (training slice; how produced NOT KNOWN)",
                             source_session=session_name, detector_call="", rim_index="", odd_pixels=""))
        summary.append(dict(object=o["title"], guid=o["guid"], evidence="direct (sparse training labels)", z_first=int(zs[0]),
                            z_last=int(zs[-1]), labelled_slices=len(zs), traced_yes=len(zs), uncertain=0,
                            median_spacing=float(np.median(np.diff(zs))) if len(zs) > 1 else np.nan, fraction_traced=1.0))

    # Single-slice multi-ROIs (label frames). Their slice in the full volume follows from their
    # own z origin: (origin_z - origin_z of the full grid) / z spacing. The full grid is taken
    # from the image channel with the most slices.
    full = max((o for o in objs if o["cls"] == caifz.CLASS_CHANNEL), key=lambda c: c["geom"]["n"][2], default=None)
    n_frames = 0
    not_placed = []                                           # (title, reason): never skipped without a word
    frames = [o for o in objs if o["cls"] == caifz.CLASS_MULTIROI and o["geom"]["n"][2] == 1
              and not caifz.is_undo_buffer(o)]
    if frames and (full is None or full["geom"]["origin_nm"] is None):
        not_placed = [(o["title"], "no image channel with a z origin gives the full grid") for o in frames]
        frames = []
    if frames:
        others = [c for c in objs if c["cls"] == caifz.CLASS_CHANNEL and not same_slices(c["geom"], full["geom"])]
        if others:
            print(f"WARNING: the session holds {len(others) + 1} images, not all with the same slices. The slice numbers are those of "
                  f"{full['title']!r}, the image with the most slices; the file does not say to which image a frame belongs")
        z_ref, dz = full["geom"]["origin_nm"][2], full["geom"]["spacing_nm"][2]
        for o in frames:
            b, e, _lab = caifz.read_caifz_multiroi_runs(session, records, o)
            if b.size == 0:
                not_placed.append((o["title"], "empty (no labelled voxel)"))
                continue
            if o["geom"]["origin_nm"] is None:
                not_placed.append((o["title"], "no z origin"))
                continue
            if not (o["geom"]["z_is_slice"] and full["geom"]["z_is_slice"]):
                not_placed.append((o["title"], "the slices of the frame or of the image are not at right angles to z (a tilted "
                                               "grid), so its z origin is no slice number"))
                continue
            pos = (o["geom"]["origin_nm"][2] - z_ref) / dz
            if abs(pos - round(pos)) > 0.01 or not 0 <= round(pos) < full["geom"]["n"][2]:
                not_placed.append((o["title"], f"z origin at slice position {pos:.3f}: not on the full grid "
                                               f"(0 to {full['geom']['n'][2] - 1})"))
                continue
            z = int(round(pos))
            n_frames += 1
            rows.append(dict(object=o["title"], guid=o["guid"], slice=z, slice_dragonfly=z + 1,
                             labelled_voxels=int((e - b + 1).sum()), traced="yes",
                             evidence_type="direct: single-slice multi-ROI placed by its z origin (how produced NOT KNOWN)",
                             source_session=session_name, detector_call="", rim_index="", odd_pixels=""))
            summary.append(dict(object=o["title"], guid=o["guid"], evidence="direct (single-slice multi-ROI)", z_first=z, z_last=z,
                                labelled_slices=1, traced_yes=1, uncertain=0, median_spacing=np.nan, fraction_traced=1.0))
    if pieces:
        print(f"{len(pieces)} multi-ROI(s) fill less than {sparse:g} of their slices, but in thick pieces and not in single slices, so they are not taken for "
              f"annotated slices and are in no table: {', '.join(map(repr, pieces[:10]))}" + (f" and {len(pieces) - 10} more" if len(pieces) > 10 else ""))
    if filled:
        print(f"{len(filled)} multi-ROI(s) with gaps along z fill {sparse:g} or more of their slices, and some of these touch, so they are not taken for annotated "
              f"slices and are in no table: {', '.join(map(repr, filled[:10]))}" + (f" and {len(filled) - 10} more" if len(filled) > 10 else ""))
    if pairs:
        print(f"{len(pairs)} multi-ROI(s) have labels on two neighbouring slices only. The file does not say whether two slices were annotated or an object is two "
              f"slices thick, so they are in no table (slices counted from 0): {', '.join(pairs[:10])}" + (f" and {len(pairs) - 10} more" if len(pairs) > 10 else ""))
    if thick_undo:
        print(f"the state before the last edit of {len(thick_undo)} ROI(s) has gaps along z, but thick pieces and not single slices, so it is not taken for "
              f"what was drawn: {', '.join(map(repr, thick_undo[:10]))}" + (f" and {len(thick_undo) - 10} more" if len(thick_undo) > 10 else "")
              + ". Those that object_roi_prefixes names are judged by their shape; the others are in no table")
    if thin:
        print(f"WARNING: {len(thin)} multi-ROI(s) with 2 or 3 slices are in no table of this step: {', '.join(map(repr, thin[:10]))}")
    # An object on a grid of its own (cropped in Dragonfly) keeps the slice numbers of that grid.
    if full is not None:
        by_guid = {o["guid"]: o for o in objs}
        own = [s["object"] for s in summary if by_guid[s["guid"]]["geom"]["n"][2] > 1
               and not same_slices(by_guid[s["guid"]]["geom"], full["geom"])]
        if own:
            print(f"WARNING: the slice numbers of {len(own)} object(s) count from the first slice of their own grid, not of the image "
                  f"{full['title']!r}: {', '.join(map(repr, own[:10]))}" + (f" and {len(own) - 10} more" if len(own) > 10 else ""))
    print(f"single-slice multi-ROIs placed on the full grid: {n_frames}; not placed: {len(not_placed)}")
    for title, why in not_placed:
        print(f"  not placed: {title!r}: {why}")

    tr = pd.DataFrame(rows, columns=ROW_COLUMNS)
    sm = pd.DataFrame(summary, columns=SUMMARY_COLUMNS)
    end = cfg.table_suffix                                    # up to 1.4.0 a second session replaced the tables of the first
    tr.assign(tag=cfg.session_tag).to_csv(out_dir / f"traced_slices{end}.csv", index=False)
    sm.assign(**cfg.session_columns).to_csv(out_dir / f"traced_slices_summary{end}.csv", index=False)

    # detector scored against the direct evidence, and the round-number check
    tp, unc_t, fn = conf.get(("yes", "yes"), 0), conf.get(("yes", "uncertain"), 0), conf.get(("yes", "no"), 0)
    fp, unc_n, tn = conf.get(("no", "yes"), 0), conf.get(("no", "uncertain"), 0), conf.get(("no", "no"), 0)
    org = tr[tr.detector_call != ""]
    inner = org[org.odd_pixels != -1]

    def rate(d):
        return round(float((d.slice_dragonfly % multiple == 0).mean()), 4) if len(d) else np.nan

    val = pd.DataFrame([
        dict(measure="objects with both direct evidence and detector call", value=int(org[org.evidence_type.astype(str).str.startswith("direct")].guid.nunique())),
        dict(measure="traced (direct) & detector yes", value=tp), dict(measure="traced (direct) & detector uncertain", value=unc_t),
        dict(measure="traced (direct) & detector no", value=fn), dict(measure="not traced (direct) & detector yes", value=fp),
        dict(measure="not traced (direct) & detector uncertain", value=unc_n), dict(measure="not traced (direct) & detector no", value=tn),
        dict(measure="detector 'yes' sensitivity", value=round(tp / (tp + unc_t + fn), 4) if tp + unc_t + fn else np.nan),
        dict(measure="detector 'yes' precision", value=round(tp / (tp + fp), 4) if tp + fp else np.nan),
        dict(measure="final object identical to undo-buffer outline on traced slices", value=f"{same_outline}/{n_outline}"),
        dict(measure=f"interior slices: fraction on a 1-based multiple of {multiple} (base rate)", value=rate(inner)),
        dict(measure=f"interior slices with rim >= RIM_YES: fraction on a multiple of {multiple}", value=rate(inner[inner.detector_call == "yes"])),
        dict(measure="RIM_YES", value=rim_yes), dict(measure="RIM_UNCERTAIN", value=rim_uncertain),
        dict(measure="single-slice multi-ROIs not placed on the full grid (no rows)", value=len(not_placed)),
        dict(measure="single-slice multi-ROIs not placed: titles and reasons",
             value="; ".join(f"{t}: {w}" for t, w in not_placed)),
        dict(measure="multi-ROIs of two or three slices, not judged (no rows)", value="; ".join(str(t) for t in thin)),
        dict(measure="multi-ROIs with gaps along z but in thick pieces, not judged (no rows)", value="; ".join(str(t) for t in pieces)),
        dict(measure="multi-ROIs with gaps along z that fill most slices, not judged (no rows)", value="; ".join(str(t) for t in filled)),
        dict(measure="ROIs whose undo buffer has gaps along z but thick pieces, not used as evidence", value="; ".join(str(t) for t in thick_undo)),
        dict(measure="object_roi_prefixes that match no named ROI", value="; ".join(repr(p) for p in unmatched)),
        *(dict(measure=k, value=v) for k, v in cfg.session_columns.items()),
    ])
    val.to_csv(out_dir / f"traced_slices_detector_validation{end}.csv", index=False)

    print(f"objects covered: {len(sm)} | by evidence: {sm.evidence.value_counts().to_dict()}")
    for ev, g in sm.groupby("evidence"):
        print(f"  {ev}: objects {len(g)}, labelled slices {int(g.labelled_slices.sum())}, traced {int(g.traced_yes.sum())}, "
              f"uncertain {int(g.uncertain.sum())}, fraction traced {g.traced_yes.sum() / g.labelled_slices.sum():.4f}, "
              f"median of per-object median spacing {g.median_spacing.median()}")
    print(val.to_string(index=False))
    print(f"wrote traced_slices{end}.csv ({len(tr)} rows), traced_slices_summary{end}.csv, traced_slices_detector_validation{end}.csv in {out_dir}")
    n_shape = int((sm.evidence == "inferred (shape)").sum())
    if n_shape and not conf:                                  # since 1.5: before, only the empty numbers of the validation table showed it
        print(f"WARNING: the calls for {n_shape} object(s) rest on the shape of the slices alone, and no object of this session has direct evidence to "
              "test them with. They hold only for objects that were traced on slices along z; the file does not say on which slices a person drew")
    if unmatched:
        print(f"FAILED: {len(unmatched)} entr{'y' if len(unmatched) == 1 else 'ies'} of traced.object_roi_prefixes "
              f"match no named ROI of {session_name}: {', '.join(repr(p) for p in unmatched)} (no per-object rows "
              "for them; check the prefix against the ROI titles in session_read)")
        return 1
    return 1 if any(not caifz.is_undo_buffer(o) for o in bad) else 0
