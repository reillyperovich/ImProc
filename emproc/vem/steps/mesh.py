# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
emproc.vem.steps.mesh -- compare a surface mesh exported from Dragonfly with the decoded label voxels.

Purpose
    A surface mesh of one class (binary STL) is a geometric product made by Dragonfly itself.
    This step measures the mesh (triangle count, whether the surface is closed, enclosed
    volume, area, bounding box; see emproc.vem.stl) and compares it with the same class decoded
    from the session by the open-source reader. Agreement in volume and bounding box is
    evidence from a Dragonfly product that the reader's voxel count, voxel size and grid origin
    are right, within the limits of the test: 5 % in volume, one voxel in the place of the lower
    corner, and two voxels (or 1 %) in each side of the box. It does NOT test orientation (a mirrored volume has the same volume and box),
    nor which voxels belong to the label: another label of nearly the same volume and box agrees too.

Inputs (configuration)
    session.path           the session file (or --session)
    mesh.multiroi_title    exact title of the multi-ROI that holds the class
    mesh.label_name        name of the class (label) the mesh was made from
    mesh.stl               the binary STL file
Outputs (<work_dir>/mesh/)
    mesh_vs_voxels.csv     measure, value, note. Measures: stl_triangles, stl_closed_surface,
                           stl_euler_characteristic, stl_unit, stl_volume_um3, stl_area_um2,
                           voxel_count, voxel_volume_um3, volume_ratio_stl_over_voxels,
                           stl_bbox_min_um, grid_origin_um, stl_extent_um, grid_box_um; since 1.4.1 also
                           stl_encloses_a_volume, volume_ratio_stl_over_marching_cubes, label_box_um, result, tag,
                           source_session
                           With --session or --tag on the command line the name ends in _<tag> (since 1.4.1).
                           The table of an earlier run is moved to _superseded/ at the start, so that it does not stay
                           beside a run that stops.
Result (since 1.4.1; before, the step ended ok whatever the numbers were)
    The step fails when the volumes differ by more than VOLUME_TOLERANCE (5 %), when a side of the box of the mesh differs
    by more than two voxels and more than 1 % from that of the voxels of the label, or when the lower corner of the mesh
    lies more than one voxel from the lower corner of these voxels. A surface through the middle of the voxel edges cuts the corners of
    each object off, which is more than 5 % for a class of many small objects: a surface is therefore also right
    when its volume is within 5 % of that of the marching-cubes surface of the same voxels (computed only then).
    A surface that was smoothed or thinned out in Dragonfly can lose more and fail.
    NOT VERIFIED (exit code 1) when the surface is open or has triangles that are turned against their
    neighbours (it then encloses no volume, and the table gives none), when the session stores no origin of the
    grid, and when a surface does not fit a grid that was turned or mirrored in Dragonfly: the step takes the
    coordinates of the STL for those of the room, and no surface of such a grid was at hand to test that.
Method
    Volume: sum of signed tetrahedron volumes (valid only for a closed surface, which is tested:
    every edge must be shared by exactly two triangles). Area: sum of triangle areas.
    STL files carry no unit. The unit is taken as millimetres if the box of the mesh is not more than about 30 times
    larger or smaller than the box of the voxels of the label in millimetres (along the axes of its grid; the geometric mean
    of the three sides; metres and micrometres are 1000 times away); otherwise the step stops with an error, which names the
    unit that would fit. Up to 1.4.0 the box
    of the whole grid was taken for this test, so that the step worked only for a label that reaches every border.
    The voxel-side surface area is not computed here (see the step `morpho`), so only the mesh
    area is reported.
How to run
    python -m emproc.vem --config <yaml> --steps mesh
Runtime and memory: scale with the triangle count of the mesh (see emproc.vem.stl) plus one decode
    of the multi-ROI run table.
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import numpy as np
import pandas as pd

from emproc.vem import caifz
from emproc.vem.steps import NOT_VERIFIED, move_aside
from emproc.vem.stl import measure_stl

VOLUME_TOLERANCE = 0.05    # largest relative difference between the volume of the surface and of the voxels that "agrees"
NOT_ANOTHER_UNIT = (1000 ** -0.5, 1000 ** 0.5)    # a surface this many times the label is in mm; the next units are 1000 times away
SLAB = 32                  # slices per piece of the marching-cubes surface (memory)


def voxel_box(begin, end, grid) -> tuple[np.ndarray, np.ndarray]:
    """The smallest and the largest x, y and z that inclusive runs of linear indices reach (a run can go on in the next row or
    slice)."""
    nx, ny, _nz = (int(v) for v in grid)
    row0, row1 = begin // nx, end // nx
    x0, x1 = np.where(row1 > row0, 0, begin % nx), np.where(row1 > row0, nx - 1, end % nx)
    y0, y1 = np.where(row1 // ny > row0 // ny, 0, row0 % ny), np.where(row1 // ny > row0 // ny, ny - 1, row1 % ny)
    return (np.array([x0.min(), y0.min(), (row0 // ny).min()], float), np.array([x1.max(), y1.max(), (row1 // ny).max()], float))


def other_unit(factor: float) -> str:
    """The unit of a surface whose box is `factor` times that of the voxels in mm, for the error text ('' when none fits)."""
    for unit, of_mm in (("micrometres", 1e3), ("nanometres", 1e6), ("metres", 1e-3)):
        if NOT_ANOTHER_UNIT[0] < factor / of_mm < NOT_ANOTHER_UNIT[1]:
            return f"; it fits a surface in {unit}: export it in millimetres"
    return ""


def marching_cubes_volume(begin, end, grid, slab: int = SLAB) -> float:
    """Volume, in voxels, inside the closed marching-cubes surface (level 0.5) of the voxels of inclusive runs of linear indices."""
    from skimage.measure import marching_cubes

    nx, ny, nz = (int(v) for v in grid)
    area, volume = nx * ny, 0.0
    for z0 in range(-1, nz, slab):                          # slices z0 .. z0 + slab: neighbours share one, each cell is in one piece
        lo, hi = max(z0, 0) * area, min(z0 + slab + 1, nz) * area
        some = (end >= lo) & (begin < hi)
        if not some.any():
            continue
        step = np.zeros(hi - lo + 1, np.int32)
        np.add.at(step, np.maximum(begin[some], lo) - lo, 1)
        np.add.at(step, np.minimum(end[some] + 1, hi) - lo, -1)
        mask = np.cumsum(step[:-1], dtype=np.int32).reshape(-1, ny, nx) > 0
        rows, cols = np.flatnonzero(mask.any((0, 2))), np.flatnonzero(mask.any((0, 1)))
        mask = np.pad(mask[:, rows[0]:rows[-1] + 1, cols[0]:cols[-1] + 1],
                      ((int(z0 < 0), int(z0 + slab + 1 > nz)), (1, 1), (1, 1)))
        if mask.shape[0] < 2 or not mask.any():
            continue
        verts, faces, _n, _v = marching_cubes(mask.astype(np.float32), level=0.5)
        t = verts[faces].astype(np.float64)                 # the cut faces of a piece have no x component: they add nothing
        across = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])[:, 2] / 2.0
        volume += float((t[:, :, 2].mean(1) * across).sum())
    return abs(volume)


def run(cfg) -> int:
    """Write mesh_vs_voxels.csv. Returns 0 when surface and voxels agree, 1 when they do not, NOT_VERIFIED when they cannot be
    compared (see Result); raises ValueError if the title, label or unit cannot be resolved, or the label or the surface is empty."""
    session = cfg.session_path
    out = cfg.out_dir("mesh")
    path = out / f"mesh_vs_voxels{cfg.table_suffix}.csv"
    move_aside(path)
    title, label_name = cfg.require("mesh", "multiroi_title"), cfg.require("mesh", "label_name")

    # ---- voxel side: count the voxels of the class straight from the decoded runs ----------------
    _idx, recs, objs = caifz.load_session(session)
    hits = [o for o in objs if o["cls"] == caifz.CLASS_MULTIROI and o["title"] == title]
    if not hits:
        raise ValueError(f"no multi-ROI titled {title!r} in the session")
    if len(hits) > 1:                                       # up to 1.4.0 the first one was taken without a word
        raise ValueError(f"{len(hits)} multi-ROIs of the session are titled {title!r}: rename them in Dragonfly, "
                         "the file does not say which one the surface was made from")
    mr = hits[0]
    print("\n".join(caifz.voxel_size_lines([mr]) + [f"WARNING: {note}" for note in caifz.unequal_sizes(objs)]))
    begin, end, label = caifz.read_caifz_multiroi_runs(session, recs, mr)
    names = caifz.read_caifz_label_names(session, recs, mr)
    ks = [i for i, nm in names.items() if nm == label_name]
    if not ks:
        raise ValueError(f"multi-ROI {title!r} has no label named {label_name!r}; names: {sorted(names.values())}")
    if len(ks) > 1:                                         # up to 1.4.0 the first one was taken without a word
        raise ValueError(f"{len(ks)} labels of {title!r} are named {label_name!r} (labels {ks}): rename them in Dragonfly, "
                         "the file does not say which one the surface was made from")
    k = ks[0]
    begin, end = begin[label == k], end[label == k]
    voxels = int((end - begin + 1).sum())
    if not voxels:
        raise ValueError(f"the label {names[k]!r} of {title!r} holds no voxel")
    n = np.array(mr["geom"]["n"], float)
    sp_um = np.array(mr["geom"]["spacing_nm"], float) / 1000.0
    origin_um = np.array(mr["geom"]["origin_nm"] or [np.nan] * 3, float) / 1000.0
    axes = np.array(mr["geom"]["axes"], float)              # direction of the columns, rows and slices of the grid in the room
    turned = not np.allclose(axes, np.eye(3), atol=1e-6)
    vol_vox = voxels * float(np.prod(sp_um))

    # ---- mesh side ----------------------------------------------------------------------------
    m = measure_stl(cfg.require("mesh", "stl"), axes)
    extent = m["hi_axes"] - m["lo_axes"]
    first, last = voxel_box(begin, end, mr["geom"]["n"])
    label_um = (last - first + 1) * sp_um                  # the box of the voxels of the label
    unit_ratio = extent / (label_um * 1e-3)                # about 1 on every axis if the file is in millimetres
    factor = float(np.prod(unit_ratio)) ** (1 / 3)
    if not NOT_ANOTHER_UNIT[0] < factor < NOT_ANOTHER_UNIT[1]:
        raise ValueError(f"the box of the surface is {np.round(unit_ratio, 6).tolist()} times that of the voxels of label {names[k]!r} in "
                         f"mm (x, y, z): unit unknown{other_unit(factor)}")
    closed = m["edges_shared_by_1"] == 0 and m["edges_shared_by_more_than_2"] == 0
    unbalanced = m["edges_unbalanced"]                      # > 0: a gap, or triangles turned against their neighbours
    vol_stl, area_stl = m["volume"] * 1e9, m["area"] * 1e6  # mm^3 -> um^3, mm^2 -> um^2
    # Since 1.4.1 the comparison is judged: before, the step ended ok whatever the table showed.
    usable = not unbalanced                                 # else the sum of the tetrahedra is no volume
    inward = usable and vol_stl < 0
    vol_stl = abs(vol_stl) if usable else float("nan")
    ratio = vol_stl / vol_vox
    # The surface runs through the middle of the voxel edges: of many small objects it holds more than 5 % less than the voxels.
    vol_mc = (marching_cubes_volume(begin, end, mr["geom"]["n"]) * float(np.prod(sp_um))
              if usable and not abs(ratio - 1) <= VOLUME_TOLERANCE else float("nan"))
    ratio_mc = vol_stl / vol_mc if vol_mc else float("nan")
    # Distance of the lower corners of surface and voxels, in voxels. A label need not begin in the first column, row or slice.
    placed = bool(np.all(np.isfinite(origin_um)))
    corner = (m["lo_axes"] * 1e3 - axes @ origin_um) / sp_um - first
    wrong = []
    if usable and not (abs(ratio - 1) <= VOLUME_TOLERANCE or abs(ratio_mc - 1) <= VOLUME_TOLERANCE):
        wrong.append(f"the volume of the surface is {ratio:.4g} times that of the voxels of label {names[k]!r} and {ratio_mc:.4g} times "
                     f"that of their marching-cubes surface (more than {VOLUME_TOLERANCE:.0%} apart; a surface that was smoothed or "
                     "thinned out can lose that much, too)")
    if placed and not np.all(np.abs(corner) <= 1):
        wrong.append(f"the corner of the surface lies {np.round(corner, 2).tolist()} voxels ({'along the axes of the grid' if turned else 'x, y, z'}) "
                     "from that of the voxels of the label")
    sides = extent * 1e3 / sp_um - (last - first + 1)       # in voxels
    if np.any((np.abs(sides) > 2) & (np.abs(unit_ratio - 1) > 0.01)):
        wrong.append(f"the box of the surface is {np.round(sides, 2).tolist()} voxels longer (x, y, z) than that of the voxels of the label")
    no_verdict = ""                                         # why there is none
    if wrong and turned:
        no_verdict = ("the grid of this multi-ROI was turned or mirrored in Dragonfly, and it was not tested in which coordinates "
                      "Dragonfly writes the surface of such a grid")
    elif not usable and not wrong:
        no_verdict = ("the surface " + ("has gaps" if m["edges_shared_by_1"] else "has triangles turned against their neighbours")
                      + f" ({unbalanced} edges), so it encloses no volume that can be compared")
    elif not placed and not wrong:
        no_verdict = "the session stores no origin of the grid, so the place of the surface was not compared"

    rows = [
        ("stl_triangles", m["triangles"], ""),
        ("stl_closed_surface", closed, f"edges shared by 1 triangle: {m['edges_shared_by_1']}; by more than 2: {m['edges_shared_by_more_than_2']}"),
        ("stl_encloses_a_volume", usable, f"edges at a gap or at a triangle turned against its neighbour: {unbalanced}"),
        ("stl_euler_characteristic", m["euler"], "V - E + F; 2 per closed component of genus 0"),
        ("stl_unit", "mm", f"mesh extent / box of the voxels of the label in mm = {np.round(unit_ratio, 6).tolist()}"),
        ("stl_volume_um3", round(vol_stl, 6), "signed tetrahedron sum" + (
            "; all triangles face inwards, the sign was dropped" if inward else "" if usable else
            ": not given, the surface is open or has turned triangles")),
        ("stl_area_um2", round(area_stl, 3), "sum of triangle areas; voxel-side area not computed here"),
        ("voxel_count", voxels, f"label '{names[k]}' of '{title}'"),
        ("voxel_volume_um3", round(vol_vox, 6), f"voxel {np.round(sp_um * 1000, 5).tolist()} nm"),
        ("volume_ratio_stl_over_voxels", round(ratio, 6), ""),
        ("stl_bbox_min_um", np.round(m["lo"] * 1e3, 5).tolist(), ""),
        ("grid_origin_um", np.round(origin_um, 5).tolist(), "from the session XML"),
        ("stl_extent_um", np.round(extent * 1e3, 5).tolist(), ""),
        ("grid_box_um", np.round(n * sp_um, 5).tolist(), "n x spacing"),
        ("label_box_um", np.round(label_um, 5).tolist(), "box of the voxels of the label"),
        ("volume_ratio_stl_over_marching_cubes", round(ratio_mc, 6), "marching-cubes surface of the same voxels at level 0.5; "
                                                                     "computed only where the ratio to the voxels is more than 5 % from 1"),
        ("result", ("volume not compared" if not usable else "not compared") if no_verdict else "does not agree" if wrong else "agrees",
         "; ".join(([no_verdict] if no_verdict else []) + wrong)),
        ("tag", cfg.session_tag, "the session that the voxels are from"),
        ("source_session", cfg.session_columns["source_session"], ""),
    ]
    df = pd.DataFrame(rows, columns=["measure", "value", "note"])
    df.to_csv(path, index=False)
    print(df.to_string(index=False))
    print(f"wrote {path}")
    if no_verdict:
        print("NOT VERIFIED: " + "; ".join([no_verdict] + wrong))
        return NOT_VERIFIED
    if wrong:
        print("FAILED: " + "; ".join(wrong))
        return 1
    if inward:
        print("NOTE: all triangles of the surface face inwards; its volume was taken without the sign")
    return 0
