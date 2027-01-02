# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
emproc.vem.steps.morpho -- volumes, surface areas and object counts of a segmentation stored in a
Dragonfly session, computed with open-source code, and a record of what could be compared with
numbers that come from Dragonfly.

Purpose
    For the segmentation named in the configuration
      * every label of one multi-ROI (morpho.multiroi_title; none when the key is left out, since 1.5),
      * the class-level ROIs (morpho.class_roi_titles),
      * the per-object ROIs (titles starting with one of morpho.object_roi_prefixes)
    compute: voxel count; volume (um^3) = voxels x voxel volume; surface area (um^2) by marching
    cubes at level 0.5 with the true voxel spacing; number of connected objects; and, for
    multi-ROI labels and class-level ROIs with at most morpho.max_objects objects, the same per
    object. Per-object ROIs get the class total only.

Conventions (they change the numbers, so they are fixed here and written to the table)
    spacing       from the object's XML orientationBox
    surface       closed surface: the mask is padded with one layer of background, so faces on
                  the border of the imaged box count as surface. Whether Dragonfly does the same
                  is NOT KNOWN.
    objects       26-connectivity (voxels touching by face, edge or corner are one object)
    area method   skimage.measure.marching_cubes (Lewiner) + mesh_surface_area, in z slabs that
                  overlap by one slice so that every cell is counted exactly once (the unit
                  tests check that the slab size changes the result by less than 1e-6 relative).
    AREA BIAS     marching cubes on a binary mask overestimates smooth surfaces: the unit tests
                  measure +8 % on a digitised sphere of radius 20 voxels, while its voxel
                  volume is within 1 % of the analytic value. Where the voxels are not cubes the
                  bias is larger (+24 % for 4 x 7 x 31 and +21 % for 10 x 10 x 50 nm) and depends on
                  the tilt of the surface; the step prints a warning. It depends on the size, too: spheres of cubic
                  voxels get -22 % at a radius of 1 voxel, -5 % at 1.5, +1 % at 2, +5 % at 3, +8 % at 5
                  and +9 % from 10 on, however fine the voxels are; a box along the axes gets -71 % at
                  1 voxel, -12 % at 5 and -3 % at 20. In flat voxels a small object is off in both directions (1 x 1 x 5, radius 1:
                  -50 % to more than +100 %). So areas are comparable only between objects of
                  like size and shape that were measured the same way, not with areas from another
                  estimator; objects of fewer than 113 voxels get a warning (since 1.5). Measure the bias at your own voxel size before quoting an area.

Comparison table (morphometrics_comparison.csv)
    made      * decoded voxels of the multi-ROI vs the XML attribute TotalLabelSize (Dragonfly's
                own count)
              * number of multi-ROIs carrying stored per-label measurements (LabelScalars slots)
              * where the session stores the volume of each label of the measured multi-ROI (since 1.5): each
                against the decoded voxels times the voxel volume
              * if morpho.compare_session is given: each label named in
                morpho.compare_roi_to_label vs the ROI of that title stored in the other
                session (another file, another encoding): voxel-for-voxel identity
    NOT made  measurement tables exported from Dragonfly and mesh files are not read here (for
              a mesh see the step `mesh`); nothing is recomputed from stored derived ROIs.
    failures  the step returns 1 (FAILED), after both tables are written, when a row has
              agree == False: a voxel set differs from the ROI in compare_session, all stored label
              volumes differ by one factor (single labels that differ read CHANGED, with a WARNING:
              they can have been edited after the measurement), a title in
              morpho.class_roi_titles is not found exactly once in the session (that class is
              not measured; its row names the count), or decoded voxels differ from
              TotalLabelSize (the reader already refuses that case with a ValueError, so the step
              fails before the row is written);
              and when morpho.compare_session is given but nothing was compared (agree ==
              "NOT COMPARED"): the file does not exist, compare_roi_to_label is not given, or (both
              since 1.4.1) a ROI title or a label name of it is not found exactly once. Since 1.4.1
              also when an entry of object_roi_prefixes begins no title. Without
              compare_session the "NOT COMPARED" row is informational and does not fail.

Inputs (configuration)
    session.path, session.tag       the session file (or --session / --tag)
    morpho.multiroi_title           exact title of the multi-ROI to measure (must be unique); optional since 1.5
    morpho.class_roi_titles         list of exact ROI titles measured as classes (may be empty)
    morpho.object_roi_prefixes      list of title prefixes of per-object ROIs (may be empty)
    morpho.max_objects              per-object rows only for classes with at most this many objects
    morpho.compare_session          optional; another session holding one ROI per class
    morpho.compare_roi_to_label     optional mapping: ROI title in compare_session -> label
                                    name in the multi-ROI
Outputs (<work_dir>/morpho/)
    morphometrics.csv               source ("multi-ROI: <title>", "class ROI" or "object ROI"),
                                    class_name, label, object_id ("class total" or 1..n), voxels,
                                    volume_um3, surface_area_um2, n_objects, z_first, z_last,
                                    connectivity, surface_convention, touches_border, voxel_x_nm, voxel_y_nm,
                                    voxel_z_nm (the voxel size used), tag, source_session (the session that
                                    was measured); the last five since 1.4.1. touches_border (since 1.5): True when
                                    the object reaches the first or last voxel of the grid along an axis, so
                                    that it can go on outside; in a class total, when any object does. A label without a stored
                                    name has an empty class_name; ROIs that share a title have the first
                                    8 characters of their identifier behind it (guid in the table of session-read)
    morphometrics_comparison.csv    quantity, this_code, dragonfly, dragonfly_source, agree, note, tag, source_session
    With --session or --tag on the command line the names end in _<tag> (since 1.4.1).
How to run
    python -m emproc.vem --config <yaml> --steps morpho
Runtime: dominated by connected-component labelling and marching cubes; scales with the number
    of labelled voxels per class and the number of objects. Memory: the dense label volume
    (1 byte per voxel) plus about 3 bytes per voxel while it is painted, plus the label image of
    the largest class (4 bytes per voxel of its bounding box).
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import time
from pathlib import Path

import numpy as np
import pandas as pd

from emproc.vem import caifz

CONNECTIVITY_26 = np.ones((3, 3, 3), dtype=bool)
SLAB = 32
TABLE_COLUMNS = ["source", "class_name", "label", "object_id", "voxels", "volume_um3", "surface_area_um2",
                 "n_objects", "z_first", "z_last"]
SIZE_COLUMNS = ["voxel_x_nm", "voxel_y_nm", "voxel_z_nm"]       # the voxel size that the row was computed with
SMALL_OBJECT = 113       # voxels of a sphere with a radius of 3 voxels: areas of smaller objects have another bias (see AREA BIAS)
UNEQUAL_VOXELS = 1.5     # largest to smallest edge of a voxel above which a warning about the surface areas is printed


def bounding_box(mask: np.ndarray):
    """Slices of the smallest box containing the mask, or None if the mask is empty."""
    out = []
    for axes in ((1, 2), (0, 2), (0, 1)):
        hit = np.nonzero(mask.any(axis=axes))[0]
        if hit.size == 0:
            return None
        out.append(slice(int(hit[0]), int(hit[-1]) + 1))
    return tuple(out)


def surface_area_um2(mask: np.ndarray, spacing_um: tuple[float, float, float], slab: int = SLAB) -> float:
    """Closed-surface area of a boolean (z, y, x) mask by marching cubes at level 0.5."""
    from skimage.measure import marching_cubes, mesh_surface_area

    pad = np.pad(mask, 1)
    area = 0.0
    for z0 in range(0, pad.shape[0] - 1, slab):
        sub = pad[z0:z0 + slab + 1]                 # overlap of one slice: each cell belongs to one slab
        if sub.shape[0] < 2 or not sub.any() or sub.all():
            continue
        verts, faces, _n, _v = marching_cubes(sub.astype(np.float32), level=0.5, spacing=spacing_um)
        area += float(mesh_surface_area(verts, faces))
    return area


def label_boxes(volume: np.ndarray) -> dict:
    """label -> slices of the smallest box that holds it, for all labels of the image, from one pass over it. Searching the whole
    image once per label took about 1 s for each label of an image of 1e9 voxels (since 1.5)."""
    from scipy import ndimage as ndi

    return {k: box for k, box in enumerate(ndi.find_objects(volume), start=1) if box is not None}


def at_border(corner, shape, grid) -> bool:
    """True when a box (first voxel, size) reaches the first or the last voxel of the grid along an axis: the object can go on outside."""
    return any(c <= 0 or c + s >= n for c, s, n in zip(corner, shape, grid))


def measure(mask: np.ndarray, spacing_um, max_objects: int | None, base: dict, first_slice: int = 0, place=None) -> list[dict]:
    """Rows for one class: a 'class total' row and, if few enough, one row per connected object (max_objects None: the mask is one object, whatever its pieces). first_slice: the slice of the image at
    which the mask begins. place: (first voxel of the mask in the grid, size of the grid), both (z, y, x); with it each row says whether the
    border of the grid may cut the object (touches_border)."""
    from scipy import ndimage as ndi

    voxel_um3 = float(np.prod(spacing_um))
    box = bounding_box(mask)
    if box is None:
        return [dict(base, object_id="class total", voxels=0, volume_um3=0.0, surface_area_um2=0.0, n_objects=0)]
    crop, z0 = mask[box], first_slice + box[0].start
    touches = lambda sl: {} if place is None else dict(touches_border=at_border([p + s.start for p, s in zip(place[0], sl)], [s.stop - s.start for s in sl], place[1]))
    labels, n = ndi.label(crop, structure=CONNECTIVITY_26)
    voxels = int(crop.sum())
    rows = [dict(base, object_id="class total", voxels=voxels, volume_um3=voxels * voxel_um3,
                 surface_area_um2=surface_area_um2(crop, spacing_um), n_objects=int(n),
                 z_first=z0, z_last=first_slice + box[0].stop - 1, **touches(box))]
    sizes = np.bincount(labels.ravel())
    if max_objects is not None and n > max(max_objects, 1):                       # too many for rows of their own: counted here for the warnings (known issue 499)
        rows[0].update(_objects=int(n), _small=int(np.count_nonzero(sizes[1:] < SMALL_OBJECT)), _cut=sum(
            touches([slice(b.start + s.start, b.start + s.stop) for b, s in zip(box, sl)]).get("touches_border", False) for sl in ndi.find_objects(labels)))
    elif n > 1 and max_objects is not None:
        for k, sl in enumerate(ndi.find_objects(labels), start=1):
            obj = labels[sl] == k
            rows.append(dict(base, object_id=k, voxels=int(sizes[k]), volume_um3=int(sizes[k]) * voxel_um3,
                             surface_area_um2=surface_area_um2(obj, spacing_um), n_objects=1,
                             z_first=z0 + sl[0].start, z_last=z0 + sl[0].stop - 1,
                             **touches([slice(b.start + s.start, b.start + s.stop) for b, s in zip(box, sl)])))
    return rows


def size_cells(entry: dict) -> dict:
    """The voxel size of an object as cells of the table (since 1.4.1)."""
    return dict(zip(SIZE_COLUMNS, (round(float(v), 5) for v in entry["geom"]["spacing_nm"])))


def run(cfg) -> int:
    """Write morphometrics.csv and morphometrics_comparison.csv. Returns 1 on a failed comparison (see the
    module header, "failures"), else 0."""
    session, tag = cfg.session_path, cfg.session_tag
    title = cfg.get("morpho", "multiroi_title", "")
    max_objects = cfg.require("morpho", "max_objects")
    out_dir = cfg.out_dir("morpho")
    from emproc.vem.steps.session_read import say_order_not_confirmed
    say_order_not_confirmed(cfg)

    _idx, records, objs = caifz.load_session(session)
    rows, comp = [], []

    # ------------------------------------------------------------------ the multi-ROI
    multis = [o for o in objs if o["cls"] == caifz.CLASS_MULTIROI]
    final = [o for o in multis if title and o["title"] == title]
    if title and len(final) != 1:
        raise ValueError(f"expected exactly one multi-ROI titled {title!r} in the session, found {len(final)}")
    prefixes = tuple(cfg.require("morpho", "object_roi_prefixes"))
    if not title and not cfg.require("morpho", "class_roi_titles") and not prefixes:
        raise ValueError("nothing to measure: morpho.multiroi_title is not given, and class_roi_titles and object_roi_prefixes are empty")
    if not title and (cfg.get("morpho", "compare_session", "") or cfg.get("morpho", "compare_roi_to_label", {})):
        raise ValueError("morpho.compare_session compares the labels of a multi-ROI: multiroi_title is missing")
    for o in final:
        print(f"multi-ROI {o['title']!r}: grid {'x'.join(map(str, o['geom']['n']))}, spacing (x,y,z) nm {[round(v, 5) for v in o['geom']['spacing_nm']]}")
    if not title:                                     # since 1.5; a session that holds regions only could not be measured
        print("no multi-ROI is measured (morpho.multiroi_title is not given)")
    print("\n".join(caifz.voxel_size_lines([q for q in objs if q["cls"] in (caifz.CLASS_MULTIROI, caifz.CLASS_ROI)
                                            and not caifz.is_undo_buffer(q)]) + caifz.large_grid_lines(objs)
                    + [f"WARNING: {note}" for note in caifz.unequal_sizes(objs)]))
    regions = [r for r in objs if r["cls"] == caifz.CLASS_ROI and not caifz.is_undo_buffer(r) and r["geom"]
               and (r["title"] in cfg.require("morpho", "class_roi_titles") or (prefixes and (r["title"] or "").startswith(prefixes)))]
    for line in caifz.own_grid_lines(final + regions, objs):
        print(line)
    if any(max(v) > UNEQUAL_VOXELS * min(v) for v in (o["geom"]["spacing_nm"] for o in final + regions)):
        print("WARNING: the voxels are not cubes, and the areas of curved or tilted surfaces are then too large: for spheres by "
              "about 10 % at 10 x 10 x 16 nm, 21 % at 10 x 10 x 50 nm and 24 % at 4 x 7 x 31 nm (cubic voxels: 8 to 9 %)")
    names, numbers = {}, []
    if title:
        o = final[0]
        nx, ny, nz = o["geom"]["n"]
        spacing_um = tuple(float(v) / 1000.0 for v in o["geom"]["spacing_nm"][::-1])    # (z, y, x) in micrometres
        b, e, lab = caifz.read_caifz_multiroi_runs(session, records, o)
        names = caifz.read_caifz_label_names(session, records, o)
        total_xml = int(o["obj"].attrib["TotalLabelSize"])
        comp.append(dict(quantity=f"labelled voxels of multi-ROI '{o['title']}'", this_code=int((e - b + 1).sum()), dragonfly=total_xml,
                         dragonfly_source=f"XML attribute TotalLabelSize ({tag} session)", agree=int((e - b + 1).sum()) == total_xml, note=""))
        stored = caifz.stored_label_volumes(session, records, o)
        if stored is not None:                            # an independent measurement of the same labels (since 1.5)
            verdict, equal, n, factor = caifz.compare_label_volumes(stored, caifz.voxels_per_label(lab, e - b + 1, stored), o["geom"]["spacing_nm"])
            comp.append(dict(quantity=f"labels of multi-ROI '{o['title']}' with the volume that the session stores", this_code=equal, dragonfly=n,
                             dragonfly_source=f"LabelScalars, volume ({tag} session)", agree={"equal": True, "scaled": False}.get(verdict, "CHANGED"),
                             note={"equal": "", "scaled": f"the stored volumes are {factor:.6g} times these: the voxel size was another one when "
                                                          "they were measured, or it is read wrongly"}.get(
                                 verdict, caifz.CHANGED_LABELS.partition(": ")[2] + (caifz.ONE_FACTOR.format(factor) if abs(factor - 1) > 1e-6 else ""))))
            if verdict != "equal":
                print(f"WARNING: {comp[-1]['quantity']}: {equal} of {n}; {comp[-1]['note']}")
        # The image holds the place 1, 2, 3 ... of each label among those that occur: a label number can be as large as 2147483647, and the
        # search for the boxes needs memory for every number up to the largest one.
        numbers, place = np.unique(lab, return_inverse=True)
        volume = caifz.runs_to_volume(b, e, place + 1, (nz, ny, nx))
        place_of = {int(v): i for i, v in enumerate(numbers, start=1)}
        # Every label that is in the image, also one without a stored name (up to 1.4.0 such a label was in no table).
        found = set(place_of)
        if found - set(names):
            nameless = sorted(found - set(names))
            print(f"WARNING: label(s) {nameless if len(nameless) <= 20 else f'{str(nameless[:20])[:-1]} and {len(nameless) - 20} more]'} have no name in the session: their class_name is empty")
        boxes = label_boxes(volume)
        for k in sorted(found | set(names)):
            t0 = time.time()
            box = boxes.get(place_of.get(k), (slice(0, 0),))      # a name without voxels: nothing to measure
            got = measure(volume[box] == place_of.get(k, -1), spacing_um, max_objects,
                          dict(source=f"multi-ROI: {o['title']}", class_name=names.get(k, ""), label=k, **size_cells(o)), first_slice=box[0].start,
                          place=([s.start for s in box], (nz, ny, nx)) if len(box) == 3 else None)
            rows += got
            print(f"  label {k} {names.get(k, '')!r}: {got[0]['voxels']} voxels, {got[0]['volume_um3']:.4f} um3, "
                  f"{got[0]['surface_area_um2']:.3f} um2, {got[0]['n_objects']} objects ({time.time() - t0:.0f} s)")
        del volume

    # ------------------------------------------------------------------ class-level and per-object ROIs
    rois = {}
    for r in objs:
        if r["cls"] == caifz.CLASS_ROI and not caifz.is_undo_buffer(r):
            rois.setdefault(r["title"], []).append(r)
    wanted = [(t, "class ROI") for t in cfg.require("morpho", "class_roi_titles")] + \
             [(t, "object ROI") for t in sorted(rois, key=lambda t: t or "") if prefixes and (t or "").startswith(prefixes)]
    for p in prefixes:                                # a mistyped prefix gave no row and no word up to 1.4.0
        if not any((t or "").startswith(p) for t in rois):
            print(f"  no ROI title begins with {p!r}")
            comp.append(dict(quantity=f"object_roi_prefixes: ROIs whose title begins with '{p}'", this_code=0, dragonfly="",
                             dragonfly_source=f"XML of the {tag} session", agree=False, note="no ROI of the session has this prefix"))
    todo = []
    for roi_title, kind in wanted:
        hits = rois.get(roi_title, [])
        if kind == "class ROI" and len(hits) != 1:    # a configured title: record it as a failed check, not only on the console
            print(f"  ROI {roi_title!r}: {len(hits)} objects with this title, skipped")
            comp.append(dict(quantity=f"class ROI '{roi_title}' found exactly once", this_code=len(hits),
                             dragonfly="", dragonfly_source=f"XML of the {tag} session", agree=False,
                             note=f"{len(hits)} ROIs with this title in the session; not measured"))
            continue
        # Dragonfly allows several objects of one title. Every one is measured (up to 1.4.0 none of them was); the
        # beginning of its identifier, as in the table of session-read, tells them apart.
        todo += [(roi_title if len(hits) == 1 else f"{roi_title} [{r['guid'][:8]}]", kind, r) for r in hits]
    for roi_title, kind, r in todo:
        rb, re_ = caifz.read_caifz_roi_runs(session, records, r)
        rx, ry, rz = r["geom"]["n"]
        sp = tuple(float(v) / 1000.0 for v in r["geom"]["spacing_nm"][::-1])
        mask, corner = caifz.runs_in_box(rb, re_, (rx, ry, rz))
        got = measure(mask, sp, max_objects if kind == "class ROI" else None,
                      dict(source=kind, class_name=roi_title, label=1, **size_cells(r)), first_slice=corner[0], place=(corner, (rz, ry, rx)))
        rows += got
        print(f"  {kind} {roi_title!r}: {got[0]['voxels']} voxels, {got[0]['volume_um3']:.4f} um3, "
              f"{got[0]['surface_area_um2']:.3f} um2, {got[0]['n_objects']} objects")

    # ------------------------------------------------------------------ comparisons
    with_scalars = sum(int((m["obj"].find("LabelScalars").attrib.get("ScalarValuesSlotCount", "0")
                            if m["obj"].find("LabelScalars") is not None else "0")) > 0 for m in multis)
    comp.append(dict(quantity="multi-ROIs with stored per-label measurements (LabelScalars slots > 0)", this_code="n/a",
                     dragonfly=f"{with_scalars} of {len(multis)}", dragonfly_source=f"XML of the {tag} session",
                     agree="n/a", note="0 means the session stores no Dragonfly measurement values to compare with; of the others only the volumes "
                                       "are compared, and only for the multi-ROI that is measured here"))
    other = cfg.get("morpho", "compare_session", "")
    if other and Path(other).is_file():
        _oidx, orec, oobjs = caifz.load_session(other)
        pairs = cfg.get("morpho", "compare_roi_to_label", {})
        if not pairs:                                 # up to 1.4.0 no row, and the step ended ok
            comp.append(dict(quantity="multi-ROI labels vs class ROIs of another session", this_code="", dragonfly="",
                             dragonfly_source=Path(other).name, agree="NOT COMPARED", note="compare_roi_to_label not given"))
        rest = [f"{k} {v!r}" for k, v in sorted({**dict.fromkeys(map(int, numbers), ""), **names}.items()) if v not in pairs.values()]
        if pairs and rest:
            comp.append(dict(quantity="labels that compare_roi_to_label does not name", this_code=len(rest), dragonfly="", dragonfly_source=Path(other).name,
                             agree="n/a", note="not compared: " + ", ".join(rest[:20]) + (f" and {len(rest) - 20} more" if len(rest) > 20 else "")))
        for roi_title, label_name in pairs.items():
            hit = [q for q in oobjs if q["cls"] == caifz.CLASS_ROI and q["title"] == roi_title]
            of_name = [k for k, v in names.items() if v == label_name]
            if len(hit) != 1 or len(of_name) != 1:    # nothing was compared: no success (up to 1.4.0 "n/a", and ok)
                comp.append(dict(quantity=f"class '{label_name}' vs ROI '{roi_title}'", this_code="", dragonfly="",
                                 dragonfly_source=Path(other).name, agree="NOT COMPARED",
                                 note=f"{len(hit)} ROI(s) with this title in the other session, {len(of_name)} label(s) with this "
                                      "name here; one of each is needed"))
                continue
            here, there = o["geom"], hit[0]["geom"]         # equal run numbers mean equal voxels on equal grids only
            apart = [abs(p - q) / s for p, q, s in zip(there["origin_nm"] or (), here["origin_nm"] or (), here["spacing_nm"])]
            turned = not np.allclose(there["axes"], here["axes"], rtol=0, atol=1e-6)
            if there["n"] != here["n"] or not np.allclose(there["spacing_nm"], here["spacing_nm"], rtol=1e-6, atol=0) or turned or (
                    apart and max(apart) >= 0.1):            # a tenth of a voxel: another place, not a rounding error
                comp.append(dict(quantity=f"voxel set of label '{label_name}' vs ROI '{roi_title}'", this_code=str(here["n"]),
                                 dragonfly=str(there["n"]), dragonfly_source=f"ROI stored in {Path(other).name}", agree=False,
                                 note=f"another grid: {here['n']} voxels of {tuple(round(v, 5) for v in here['spacing_nm'])} nm here, "
                                      f"{there['n']} of {tuple(round(v, 5) for v in there['spacing_nm'])} nm there"
                                      + (f"; origins up to {max(apart):.1f} voxels apart" if apart and max(apart) >= 0.1 else "")
                                      + ("; the axes of the two grids point in different directions" if turned else "")))
                continue
            qb, qe = caifz.merge_touching_runs(*caifz.read_caifz_roi_runs(other, orec, hit[0]))
            k = of_name[0]
            mb, me = caifz.merge_touching_runs(b[lab == k], e[lab == k])
            same = qb.size == mb.size and bool(np.array_equal(qb, mb)) and bool(np.array_equal(qe, me))
            comp.append(dict(quantity=f"voxel set of label '{label_name}' vs ROI '{roi_title}'", this_code=int((me - mb + 1).sum()),
                             dragonfly=int((qe - qb + 1).sum()), dragonfly_source=f"ROI stored in {Path(other).name}", agree=same,
                             note="voxel-for-voxel identity of the two run tables after merging touching runs"))
    else:
        comp.append(dict(quantity="multi-ROI labels vs class ROIs of another session", this_code="", dragonfly="",
                         dragonfly_source=str(other), agree="NOT COMPARED",
                         note="compare_session not given" if not other else "compare_session not found"))

    many = [r for r in rows if "_objects" in r]
    table = pd.DataFrame(rows, columns=TABLE_COLUMNS + SIZE_COLUMNS + ["touches_border"])
    table["connectivity"] = 26
    table["surface_convention"] = "closed (mask padded with background)"
    table = table[[c for c in table.columns if c not in SIZE_COLUMNS + ["touches_border"]] + ["touches_border"] + SIZE_COLUMNS].assign(**cfg.session_columns)
    one = [r["object_id"] != "class total" or r["n_objects"] == 1 or (r["source"] == "object ROI" and r["voxels"] > 0) for r in rows]
    single = table[np.array(one, dtype=bool)]
    cut, small = single[single.touches_border == True], single[single.voxels < SMALL_OBJECT]      # noqa: E712 (the column can hold empty cells)
    n_single, n_cut, n_small = (len(some) + sum(r[k] for r in many) for some, k in ((single, "_objects"), (cut, "_cut"), (small, "_small")))
    if many:
        print(f"{len(many)} class(es) hold more objects than morpho.max_objects ({max_objects}), so their objects have no rows of their own and are only counted: "
              + ", ".join(f"{r['class_name'] or 'label ' + str(r['label'])!r} ({r['_objects']})" for r in many[:10]) + (f" and {len(many) - 10} more" if len(many) > 10 else ""))
    if n_cut:
        print(f"WARNING: {n_cut} of {n_single} single objects touch the border of the image and can go on outside it: their volumes and areas "
              "are those of the part inside (column touches_border)")
    if n_small:
        print(f"WARNING: {n_small} of {n_single} single objects have fewer than {SMALL_OBJECT} voxels: their surface areas are not comparable with "
              "those of larger objects (in cubic voxels a sphere with a radius of 1 voxel gets about 22 % too little, one of 20 voxels 9 % too much; in flat "
              "voxels the area of a small object can be far too small or far too large)")
    end = cfg.table_suffix
    table.to_csv(out_dir / f"morphometrics{end}.csv", index=False)
    pd.DataFrame(comp).assign(**cfg.session_columns).to_csv(out_dir / f"morphometrics_comparison{end}.csv", index=False)
    print(pd.DataFrame(comp)[["quantity", "this_code", "dragonfly", "agree"]].to_string(index=False))
    print(f"wrote morphometrics{end}.csv ({len(table)} rows) and morphometrics_comparison{end}.csv in {out_dir}")
    failed = [c["quantity"] for c in comp
              if (isinstance(c["agree"], (bool, np.bool_)) and not c["agree"])
              or ((other or cfg.get("morpho", "compare_roi_to_label")) and isinstance(c["agree"], str) and c["agree"] == "NOT COMPARED")]
    if failed:
        print(f"FAILED: {len(failed)} comparison(s) in morphometrics_comparison{end}.csv did not pass: {failed}")
        return 1
    return 0
