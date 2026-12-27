# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
emproc.vem.stl -- measurement of a binary STL surface mesh.

Purpose
    measure_stl() returns the triangle count, bounding box, enclosed volume, area and the
    edge-sharing statistics that tell whether the surface is closed.

Method
    Binary STL: 80-byte header, uint32 triangle count, then 50 bytes per triangle
    (normal 3 x float32, three vertices 3 x float32 each, uint16 attribute). The file size must
    equal 84 + 50 x triangle count, otherwise the file is not a binary STL.
    Volume: sum of signed tetrahedron volumes about the mesh centroid. It is meaningful only
    for a closed surface, which is tested: identical vertices are welded and every edge must be
    shared by exactly two triangles. Area: sum of triangle areas.
    STL files carry no unit; all values are returned in the unit of the file.
    Memory and runtime scale with the triangle count (several hundred bytes per triangle,
    because the vertices are held as float64 and welded with a sort).

Not a command-line script; import it:  from emproc.vem.stl import measure_stl
Requires: numpy.
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import os

import numpy as np


def measure_stl(path: str | os.PathLike, axes=None) -> dict:
    """Triangle count, bounding box, signed volume, area and edge-sharing statistics of a binary STL.

    Returns dict(triangles, vertices, edges, edges_shared_by_1, edges_shared_by_more_than_2,
    edges_unbalanced (0: the surface encloses a volume), euler, volume, area, lo, hi, lo_axes, hi_axes); lo / hi are the bounding-box corners (float64 arrays, x y z).
    lo_axes / hi_axes are the corners of the box along three other directions: `axes`, one unit vector (x, y, z) per direction,
    for example the axes of a voxel grid that was turned (since 1.4.1; without `axes` they are lo / hi).
    A surface is closed when edges_shared_by_1 == 0 and edges_shared_by_more_than_2 == 0.
    """
    size = os.path.getsize(path)
    with open(path, "rb") as fh:
        head = fh.read(84)
    n = int.from_bytes(head[80:84], "little")
    if len(head) < 84 or size != 84 + 50 * n:
        if head.lstrip()[:5].lower() == b"solid":
            raise ValueError(f"{os.path.basename(path)} is a text STL, not a binary STL: export the surface as a binary one")
        raise ValueError(f"{os.path.basename(path)} is not a binary STL (size does not equal 84 + 50 x triangle count)")
    if n == 0:
        raise ValueError(f"{os.path.basename(path)} holds no triangle: the surface is empty")
    rec = np.dtype([("normal", "<f4", 3), ("v", "<f4", (3, 3)), ("attr", "<u2")])
    tri = np.memmap(path, dtype=rec, mode="r", offset=84, shape=(n,))["v"].astype(np.float64)
    pts = tri.reshape(-1, 3)
    lo, hi = pts.min(0), pts.max(0)
    along_axes = pts if axes is None else pts @ np.asarray(axes, np.float64).T
    lo_axes, hi_axes = along_axes.min(0), along_axes.max(0)
    t = tri - pts.mean(0)                                   # centre the mesh to limit round-off
    volume = float(np.einsum("ij,ij->i", t[:, 0], np.cross(t[:, 1], t[:, 2])).sum() / 6.0)
    area = float(0.5 * np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1).sum())
    # Closed-surface test: weld identical vertices, then count how many triangles share each edge.
    v32 = np.ascontiguousarray(pts.astype(np.float32))
    _, inv = np.unique(v32.view([("", v32.dtype)] * 3).ravel(), return_inverse=True)
    nv = int(inv.max()) + 1
    f = inv.reshape(-1, 3).astype(np.int64)
    e = np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]])
    # Triangles that share an edge run along it as often in the one direction as in the other when the surface has no gap and
    # no triangle is turned round. Where that is not so, the sum of the tetrahedra is no volume (since 1.4.1).
    along = np.sign(e[:, 1] - e[:, 0])                      # 0: an edge of no length, whose two ends were welded
    e.sort(axis=1)
    _, which, cnt = np.unique(e[:, 0] * nv + e[:, 1], return_inverse=True, return_counts=True)
    unbalanced = int(np.count_nonzero(np.bincount(which.ravel(), weights=along)))
    return dict(triangles=n, vertices=nv, edges=len(cnt), edges_shared_by_1=int((cnt == 1).sum()),
                edges_shared_by_more_than_2=int((cnt > 2).sum()), edges_unbalanced=unbalanced, euler=nv - len(cnt) + n,
                volume=volume, area=area, lo=lo, hi=hi, lo_axes=lo_axes, hi_axes=hi_axes)
