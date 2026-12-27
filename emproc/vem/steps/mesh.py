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
    are right. It does NOT test orientation (a mirrored volume has the same volume and box).

Inputs (configuration)
    session.path           the session file (or --session)
    mesh.multiroi_title    exact title of the multi-ROI that holds the class
    mesh.label_name        name of the class (label) the mesh was made from
    mesh.stl               the binary STL file
Outputs (<work_dir>/mesh/)
    mesh_vs_voxels.csv     measure, value, note. Measures: stl_triangles, stl_closed_surface,
                           stl_euler_characteristic, stl_unit, stl_volume_um3, stl_area_um2,
                           voxel_count, voxel_volume_um3, volume_ratio_stl_over_voxels,
                           stl_bbox_min_um, grid_origin_um, stl_extent_um, grid_box_um
Method
    Volume: sum of signed tetrahedron volumes (valid only for a closed surface, which is tested:
    every edge must be shared by exactly two triangles). Area: sum of triangle areas.
    STL files carry no unit. The unit is taken as millimetres if the mesh bounding box equals
    the grid box (n x spacing of the multi-ROI) expressed in millimetres within 1 %; otherwise
    the step stops with an error, because the unit is then unknown. The mesh must therefore
    come from a class that reaches the borders of the grid in x, y and z.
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
from emproc.vem.stl import measure_stl


def run(cfg) -> int:
    """Write mesh_vs_voxels.csv. Returns 0; raises ValueError if the title, label or unit cannot be resolved."""
    session = cfg.session_path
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
    print("\n".join(caifz.voxel_size_lines([mr])))
    begin, end, label = caifz.read_caifz_multiroi_runs(session, recs, mr)
    names = caifz.read_caifz_label_names(session, recs, mr)
    ks = [i for i, nm in names.items() if nm == label_name]
    if not ks:
        raise ValueError(f"multi-ROI {title!r} has no label named {label_name!r}; names: {sorted(names.values())}")
    k = ks[0]
    voxels = int((end[label == k] - begin[label == k] + 1).sum())
    n = np.array(mr["geom"]["n"], float)
    sp_um = np.array(mr["geom"]["spacing_nm"], float) / 1000.0
    origin_um = np.array(mr["geom"]["origin_nm"], float) / 1000.0
    vol_vox = voxels * float(np.prod(sp_um))

    # ---- mesh side ----------------------------------------------------------------------------
    m = measure_stl(cfg.require("mesh", "stl"))
    extent = m["hi"] - m["lo"]
    unit_ratio = extent / (n * sp_um * 1e-3)               # 1.0 if the file is in millimetres
    if not np.allclose(unit_ratio, 1.0, atol=0.01):
        raise ValueError(f"mesh box does not match the grid box in mm (ratios {unit_ratio}); unit unknown")
    closed = m["edges_shared_by_1"] == 0 and m["edges_shared_by_more_than_2"] == 0
    vol_stl, area_stl = m["volume"] * 1e9, m["area"] * 1e6  # mm^3 -> um^3, mm^2 -> um^2

    rows = [
        ("stl_triangles", m["triangles"], ""),
        ("stl_closed_surface", closed, f"edges shared by 1 triangle: {m['edges_shared_by_1']}; by more than 2: {m['edges_shared_by_more_than_2']}"),
        ("stl_euler_characteristic", m["euler"], "V - E + F; 2 per closed component of genus 0"),
        ("stl_unit", "mm", f"mesh extent / grid box in mm = {np.round(unit_ratio, 6).tolist()}"),
        ("stl_volume_um3", round(vol_stl, 6), "signed tetrahedron sum"),
        ("stl_area_um2", round(area_stl, 3), "sum of triangle areas; voxel-side area not computed here"),
        ("voxel_count", voxels, f"label '{names[k]}' of '{title}'"),
        ("voxel_volume_um3", round(vol_vox, 6), f"voxel {np.round(sp_um * 1000, 5).tolist()} nm"),
        ("volume_ratio_stl_over_voxels", round(vol_stl / vol_vox, 6), ""),
        ("stl_bbox_min_um", np.round(m["lo"] * 1e3, 5).tolist(), ""),
        ("grid_origin_um", np.round(origin_um, 5).tolist(), "from the session XML"),
        ("stl_extent_um", np.round(extent * 1e3, 5).tolist(), ""),
        ("grid_box_um", np.round(n * sp_um, 5).tolist(), "n x spacing"),
    ]
    out = cfg.out_dir("mesh")
    df = pd.DataFrame(rows, columns=["measure", "value", "note"])
    df.to_csv(out / "mesh_vs_voxels.csv", index=False)
    print(df.to_string(index=False))
    print(f"wrote {out / 'mesh_vs_voxels.csv'}")
    return 0
