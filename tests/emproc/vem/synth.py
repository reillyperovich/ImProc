# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/emproc/vem/synth.py -- generators of synthetic inputs for the vEmProc (emproc.vem) unit tests.

Purpose
    The repository holds no real data. Every test input is generated here, in a temporary
    folder, from a fixed random seed:
      (a) write_session()         a Dragonfly session container in the binary layout the reader
                                  expects (see emproc.vem.caifz): one image channel, ROIs (one with
                                  an undo buffer), multi-ROIs whose run tree includes FREED
                                  nodes with stale values, label names, an array object, an
                                  empty multi-ROI, a single-slice multi-ROI, and optional
                                  deliberate corruptions;
      (b) write_mrc_with_sidecar() an 8-bit MRC volume made by blending independent-noise
                                  "physical" slices, with its true-Z interpolation sidecar;
      (c) write_stl_box(), write_stl_octahedron()   closed binary STL solids of known volume
                                  and area (and an open box);
      (d) write_dataset(), write_config()   a small data folder and a complete configuration
                                  for the end-to-end run of the command line.
    The writers are independent of the readers: they share no code with emproc.vem, so a round
    trip is a real test of the reader.

What is and is not reproduced
    The session writer reproduces what the reader relies on (header, NUL-padded XML index,
    record / segment / Zstandard-frame layout, end-tag record order, run tables, the node pool
    of the run tree, the name slot). It does NOT reproduce everything a real session holds, and
    the XML carries only the elements the reader and the index step look at.
    The traced object is built the way a person works: discs are drawn on every n-th slice and
    the slices in between are filled by shape-based interpolation (linear blend of signed
    distance maps). That stands in for the interpolation of the segmentation software, whose
    algorithm is not known to this package.

All names are neutral ("image 1", "class_a", "object 1", "session.ORSSession").
Requires: numpy, scipy, zstandard, pyyaml.
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import hashlib
import shutil
import struct
from pathlib import Path

import numpy as np
import yaml
import zstandard
from scipy import ndimage as ndi

SEED = 7
# Grid of the synthetic session (nx != ny so that the swapped-layout controls can be computed).
NX, NY, NZ = 48, 40, 36
SPACING_NM = (5.0, 5.0, 6.0)
ORIGIN_NM = (-2.5, -2.5, 100.0)
GREY = {1: 70, 2: 150, 3: 200}          # mean grey level of the three classes in the image
NOISE_SD = 8.0
LABEL_NAMES = {1: "class_a", 2: "class_b", 3: "class_c"}
OBJECT_1_KEYS = (4, 9, 14, 19, 24)      # 0-based slices "traced" for object 1 (1-based: multiples of 5)
OBJECT_2_KEYS = (4, 10, 16, 22, 28)     # 0-based slices "traced" for object 2
SPARSE_SLICES = (3, 13, 23)             # whole-slice labels of the sparse multi-ROI
FRAME_SLICE = 7                         # slice of the single-slice multi-ROI in the full grid


# ============================================================================ small helpers
def guid_of(title: str) -> str:
    """Deterministic 32-digit upper-case hexadecimal identifier for an object title."""
    return hashlib.md5(title.encode("utf-8")).hexdigest().upper()


def disc(cy: float, cx: float, r: float) -> np.ndarray:
    """Boolean (NY, NX) disc."""
    y, x = np.mgrid[:NY, :NX]
    return (y - cy) ** 2 + (x - cx) ** 2 <= r * r


def signed_distance(mask: np.ndarray) -> np.ndarray:
    """Signed Euclidean distance to the outline: negative inside, positive outside."""
    return ndi.distance_transform_edt(~mask) - ndi.distance_transform_edt(mask)


def trace_and_interpolate(keys: dict[int, np.ndarray], nz: int = NZ) -> np.ndarray:
    """Volume from traced slices: key slices are kept, slices in between are interpolated.

    Interpolation: linear blend of the signed distance maps of the two neighbouring key slices,
    thresholded at zero (shape-based interpolation). Nothing is extrapolated beyond the first
    and last key slice.
    """
    vol = np.zeros((nz, NY, NX), dtype=bool)
    zs = sorted(keys)
    for z in zs:
        vol[z] = keys[z]
    for z0, z1 in zip(zs[:-1], zs[1:]):
        s0, s1 = signed_distance(keys[z0]), signed_distance(keys[z1])
        for z in range(z0 + 1, z1):
            t = (z - z0) / (z1 - z0)
            vol[z] = ((1 - t) * s0 + t * s1) < 0
    return vol


def volume_to_runs(vol: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Dense (z, y, x) label volume -> inclusive runs (begin, end, label) of the non-zero labels.

    Linear index = x + nx * (y + ny * z), i.e. the C-order flattening of a (z, y, x) array.
    """
    flat = np.asarray(vol).ravel().astype(np.int64)
    change = np.flatnonzero(np.diff(flat) != 0) + 1
    begin = np.concatenate([[0], change])
    end = np.concatenate([change - 1, [flat.size - 1]])
    label = flat[begin]
    keep = label != 0
    return begin[keep], end[keep], label[keep]


# ============================================================================ (a) session container
class Node:
    """One XML element of the synthetic index, with the binary records it owns.

    records: list of records; each record is a list of byte strings, one per Zstandard frame
    (an empty list is a zero-length record).
    """

    def __init__(self, tag, attrib=None, text=None, children=(), records=()):
        self.tag, self.attrib, self.text = tag, dict(attrib or {}), text
        self.children, self.records = list(children), list(records)

    def to_xml(self, depth: int = 0) -> str:
        """The element as XML text; an element that owns records gets the _dataRecordCount attribute."""
        attrib = dict(self.attrib)
        if self.records:
            attrib["_dataRecordCount"] = str(len(self.records))
        head = "<" + self.tag + "".join(f' {k}="{v}"' for k, v in attrib.items())
        pad = "  " * depth
        if not self.children and self.text is None:
            return f"{pad}{head}/>\n"
        if not self.children:
            return f"{pad}{head}>{self.text}</{self.tag}>\n"
        inner = "".join(c.to_xml(depth + 1) for c in self.children)
        return f"{pad}{head}>\n{inner}{pad}</{self.tag}>\n"

    def records_in_file_order(self) -> list:
        """Records in the order of the END tags: children first, then the element's own."""
        out = []
        for child in self.children:
            out += child.records_in_file_order()
        return out + self.records


def container_bytes(root: Node, container: str = "CAIFZ", version: str = "1619", seg_size: int = 4096) -> bytes:
    """The whole file. container: CAIFZ (index first, records in segments, found by counting), ORSZ (index last, whole Zstandard
    frames) or ORSD (index last, records not compressed); in the last two the index gives the first byte of each record."""
    begin = '<?xml version="1.0" encoding="UTF-8"?>\n'
    if container == "CAIFZ":
        xml = (begin + root.to_xml()).encode("utf-8") + b"\0" * 64        # NUL-padded to the stored length
        body = b"".join(encode_record(frames, seg_size) for frames in root.records_in_file_order())
        return b"CAIFZ" + version.encode("ascii").rjust(7, b"\0") + struct.pack("<Q", len(xml)) + xml + body
    body, tree = b"", ("P", "L", "R", "N", "PR", "C", "FS")

    def place(node: Node) -> Node:
        nonlocal body
        children = [place(c) for c in node.children if c.tag != "RecordOffset"]           # _common writes "not set"
        attrib = dict(node.attrib)
        for k, frames in enumerate(node.records):
            name = "RecordOffset" + tree[k] if node.tag == "TreeData" else "RecordOffsetLL" if k else "DataOffset" \
                if node.tag == "CxvChannel" else "RecordOffset"
            if node.tag == "UserInfo":
                attrib[name] = 12 + len(body)
            else:
                children.append(Node(name, text=str(12 + len(body))))
            if container == "ORSD":
                raw = b"".join(frames)
                body += struct.pack("<Q", len(raw)) + raw
            else:
                if node.tag == "ScalarValues_2":                                          # number and text in two frames
                    frames = [part for f in frames for part in (f[:8], f[8:])]
                body += encode_record(frames, 2 ** 62)                                    # a segment is a whole frame
        return Node(node.tag, attrib, node.text, children)
    xml = (begin + place(root).to_xml()).encode("utf-8")
    return container.encode("ascii") + struct.pack("<Q", 12 + len(body)) + body + xml


def _u32(values) -> bytes:
    """Values as little-endian uint32 bytes."""
    return np.asarray(values, dtype="<u4").tobytes()


def _geometry(n, origin_nm=ORIGIN_NM) -> Node:
    """<orientationBox>: spacing and total size in metres, origin in metres."""
    attrib = {}
    for i in range(3):
        attrib[f"direction{i}Spacing"] = repr(SPACING_NM[i] * 1e-9)
        attrib[f"direction{i}Size"] = repr(SPACING_NM[i] * 1e-9 * n[i])
    origin = Node("origin", {a: repr(v * 1e-9) for a, v in zip("xyz", origin_nm)})
    return Node("orientationBox", attrib, children=[origin])


def _common(cls: str, title: str) -> list[Node]:
    """Children every object carries: identifier, title and an (unset) record offset."""
    return [Node("GUID", text=guid_of(title) + cls), Node("title", text=title),
            Node("RecordOffset", text=str(2 ** 64 - 1))]


def build_run_tree(begin, end, label, rng, n_free: int = 9) -> dict:
    """Node pool of a balanced search tree over sorted runs, with FREED nodes.

    Node 0 is a header. Live runs are placed on shuffled node numbers; `n_free` further nodes
    are freed slots that keep stale copies of live runs and stale child links, exactly the
    situation in which reading the flat tables double-counts. Returns the seven tree arrays,
    the three run tables and the root node number.
    """
    n_live = len(begin)
    pool = n_live + n_free + 1
    ids = rng.permutation(np.arange(1, pool))
    live, free = ids[:n_live], ids[n_live:]
    parent, left, right, nxt, prev = (np.zeros(pool, dtype=np.int64) for _ in range(5))
    b, e, lab = (np.zeros(pool, dtype=np.int64) for _ in range(3))
    b[live], e[live], lab[live] = begin, end, label

    def build(lo: int, hi: int, par: int) -> int:
        if lo > hi:
            return 0
        mid = (lo + hi) // 2
        node = int(live[mid])
        parent[node] = par
        left[node] = build(lo, mid - 1, node)
        right[node] = build(mid + 1, hi, node)
        return node

    root = build(0, n_live - 1, 0) if n_live else 0
    if n_live:
        nxt[live[:-1]] = live[1:]
        prev[live[1:]] = live[:-1]
        stale = rng.integers(0, n_live, size=len(free))          # freed slots keep old content
        b[free], e[free], lab[free] = begin[stale], end[stale], label[stale]
        parent[free] = live[rng.integers(0, n_live, size=len(free))]
        left[free] = live[rng.integers(0, n_live, size=len(free))]
        right[free] = live[rng.integers(0, n_live, size=len(free))]
    colour = rng.integers(0, 2, size=pool).astype(np.uint8)
    return dict(parent=parent, left=left, right=right, next=nxt, prev=prev, colour=colour,
                free_stack=free, begin=b, end=e, label=lab, root=root, n_live=n_live, n_free=len(free))


def label_lists(tree: dict, n_labels: int) -> tuple[np.ndarray, np.ndarray]:
    """The lists of runs of each label (LabelIntervalsStart, LabelIntervals): node and place of the next one, at odd places in mixed order."""
    pool = tree["n_live"] + tree["n_free"] + 1
    nodes = np.sort(_live_nodes(tree))
    place = 2 * np.random.default_rng(3).permutation(np.arange(0, pool - 1))[:len(nodes)] + 1
    starts, cells = np.zeros(max(n_labels, int(tree["label"].max())) + 1, np.int64), np.zeros(2 * pool, np.int64)
    cells[place] = nodes
    for k in np.unique(tree["label"][nodes]):
        own = place[tree["label"][nodes] == k]
        starts[k] = own[0]
        cells[own[:-1] + 1] = own[1:]
    return starts, cells


def _live_nodes(tree: dict) -> np.ndarray:
    """Nodes in the order of the runs, from the first one along `next`."""
    out, node = [], int(np.setdiff1d(np.setdiff1d(np.arange(1, len(tree["next"])), tree["free_stack"]), tree["next"])[0])
    while node:
        out.append(node)
        node = int(tree["next"][node])
    return np.array(out)


def _multiroi(title, vol, names, rng, origin_nm=ORIGIN_NM, total_delta: int = 0, extra=()) -> tuple[Node, dict]:
    """XML element + records of a multi-ROI built from a dense label volume (z, y, x)."""
    nz, ny, nx = vol.shape
    begin, end, label = volume_to_runs(vol)
    tree = build_run_tree(begin, end, label, rng)
    if tree["n_live"]:
        tree_records = [[_u32(tree[k])] for k in ("parent", "left", "right", "next", "prev")]
        tree_records += [[tree["colour"].tobytes()], [_u32(tree["free_stack"])]]
        run_records = {k: [[_u32(tree[k])]] for k in ("label", "begin", "end")}
        if label.max() < 10 ** 6:                   # LabelIntervalsStart has one entry for each number up to the largest label
            starts, cells = label_lists(tree, max(names, default=0))
            run_records.update(starts=[[_u32(starts)]], cells=[[_u32(cells)]])
    else:                                           # empty object: zero-length records
        tree_records = [[] for _ in range(7)]
        run_records = {k: [[]] for k in ("label", "begin", "end", "starts", "cells")}
    # name slot: ONE record made of one frame per label, <u64 LE number><UTF-16 BE text, NUL>
    name_frames = [struct.pack("<Q", k) + (v + "\x00").encode("utf-16-be") for k, v in sorted(names.items())]
    label_data = Node("LabelData", children=[
        Node("TreeData", {"Root": tree["root"], "IntervalCount": tree["n_live"]}, records=tree_records),
        Node("Labels", records=run_records["label"]),
        Node("BeginInt", records=run_records["begin"]),
        Node("EndInt", records=run_records["end"]),
        *([Node("LabelIntervalsStart", records=run_records["starts"]), Node("LabelIntervals", records=run_records["cells"])] if "cells" in run_records else []),
    ])
    scalars = Node("InternalScalars", children=[Node("ScalarValues_2", records=[name_frames] if name_frames else [])])
    node = Node("CxvLabeledMultiROI",
                {"GUID": guid_of(title) + "CxvLabeledMultiROI", "isRepresentable": "true",
                 "TotalLabelSize": int((end - begin + 1).sum()) + total_delta, "LabelCount": len(names)},
                children=_common("CxvLabeledMultiROI", title) + [_geometry((nx, ny, nz), origin_nm), label_data, scalars,
                                                                Node("LabelScalars", {"ScalarValuesSlotCount": "0"})]
                + list(extra))
    return node, tree


def _roi(title, mask, representable="true", overlap: bool = False) -> Node:
    """XML element + record of a ROI: flat little-endian uint32 pairs (begin, end), inclusive."""
    nz, ny, nx = mask.shape
    begin, end, _ = volume_to_runs(mask.astype(np.uint8))
    pairs = np.stack([begin, end], axis=1)
    if overlap:                                     # deliberate corruption: second run starts inside the first
        pairs[1, 0] = pairs[0, 1]
    return Node("CxvVolume_ROI", {"GUID": guid_of(title) + "CxvVolume_ROI", "isRepresentable": representable},
                children=_common("CxvVolume_ROI", title) + [Node("Label", text="1"), _geometry((nx, ny, nz))],
                records=[[_u32(pairs.ravel())]])


def synthetic_scene() -> dict:
    """The known content of the synthetic session (arrays are (z, y, x))."""
    rng = np.random.default_rng(SEED)
    keys1 = {z: disc(14, 14 + (5 if i % 2 else -5), 9) for i, z in enumerate(OBJECT_1_KEYS)}
    keys2 = {z: disc(28, 36 + (4 if i % 2 else -4), 7) for i, z in enumerate(OBJECT_2_KEYS)}
    object1, object2 = trace_and_interpolate(keys1), trace_and_interpolate(keys2)
    undo1 = np.zeros_like(object1)
    for z in OBJECT_1_KEYS:
        undo1[z] = keys1[z]
    labels = np.ones((NZ, NY, NX), dtype=np.uint8)
    labels[object1] = 2
    labels[2:8, 30:36, 2:8] = 3                     # class_c: two separate boxes = two objects
    labels[20:26, 2:6, 36:44] = 3
    base = np.zeros(256)
    for k, g in GREY.items():
        base[k] = g
    image = np.clip(np.rint(base[labels] + rng.normal(0.0, NOISE_SD, labels.shape)), 1, 255).astype(np.uint8)
    sparse = np.zeros((NZ, NY, NX), dtype=np.uint8)
    for z in SPARSE_SLICES:
        sparse[z, :20] = 1
        sparse[z, 20:] = 2
    frame = np.zeros((1, NY, NX), dtype=np.uint8)
    frame[0, :, :24] = 1
    return dict(image=image, labels=labels, object1=object1, object2=object2, undo1=undo1, sparse=sparse, frame=frame,
                class_b=labels == 2, class_c=labels == 3, array=np.arange(5, dtype="<f8") * 0.5,
                names=dict(LABEL_NAMES), grid=(NX, NY, NZ), spacing_nm=SPACING_NM, origin_nm=ORIGIN_NM)


def encode_record(frames: list[bytes], seg_size: int) -> bytes:
    """One record: <u64 total_raw_len>, then the Zstandard frames cut into length-prefixed segments.

    Every frame declares its content size and ends exactly at a segment end. A real writer
    flushes a large frame in pieces of 131,591 bytes; `seg_size` is small here so that a
    modest buffer already spans many segments.
    """
    out = struct.pack("<Q", sum(len(f) for f in frames))
    cctx = zstandard.ZstdCompressor(level=3, write_content_size=True)
    for frame in frames:
        comp = cctx.compress(frame)
        for i in range(0, len(comp), seg_size):
            piece = comp[i:i + seg_size]
            out += struct.pack("<Q", len(piece)) + piece
    return out


def write_session(path, corrupt: str | None = None, version: str = "1619", seg_size: int = 4096,
                  container: str = "CAIFZ") -> dict:
    """Write the synthetic session container and return its known content.

    corrupt   None            a valid file
              "truncate"      the last 37 bytes are cut off
              "array_length"  the array object declares 5 items but its record holds 4
              "channel_length" the image record is one byte short of nx*ny*nz
              "overlap"       two runs of the ROI "class_c ROI" overlap
              "total"         TotalLabelSize of the multi-ROI "labels 1" is one voxel too large
              "image_layout"  the image record holds the image with x and y swapped: every hard
                              check still passes, the layout controls must fail
    container CAIFZ, or one of the older ones ORSZ and ORSD (container_bytes)
    Returned dict: the scene (synthetic_scene) plus `trees` (node pools per multi-ROI title),
    `n_records` and `path`.
    """
    known = ("truncate", "array_length", "channel_length", "overlap", "total", "image_layout")
    if corrupt is not None and corrupt not in known:
        raise ValueError(f"unknown corruption {corrupt!r}; known: {known}")
    scene = synthetic_scene()
    rng = np.random.default_rng(SEED + 1)
    image_bytes = scene["image"].tobytes()
    if corrupt == "channel_length":
        image_bytes = image_bytes[:-1]
    if corrupt == "image_layout":
        image_bytes = np.ascontiguousarray(scene["image"].transpose(0, 2, 1)).tobytes()   # same length, x and y swapped
    array = scene["array"][:4] if corrupt == "array_length" else scene["array"]

    channel = Node("CxvChannel", {"GUID": guid_of("image 1") + "CxvChannel", "isRepresentable": "true"},
                   children=_common("CxvChannel", "image 1") + [
                       Node("DataType", text="0"), Node("TSize", text="1"),
                       Node("ValueSlope", text="1"), Node("ValueOffset", text="0"), _geometry(scene["grid"]),
                       # a child entry with its own record: it must come BEFORE the channel's record
                       Node("UserInfo", children=[Node("Entry", {"Key": "note"}, records=[[b"child record"]])])],
                   records=[[image_bytes]])
    array_node = Node("CxvArrayDouble", {"GUID": guid_of("array 1") + "CxvArrayDouble"},
                      children=_common("CxvArrayDouble", "array 1") + [Node("size", text="5")],
                      records=[[array.tobytes()]])
    trees = {}
    multi_nodes = []
    frame_origin = (ORIGIN_NM[0], ORIGIN_NM[1], ORIGIN_NM[2] + FRAME_SLICE * SPACING_NM[2])
    for title, vol, names, origin, extra in [
            ("labels 1", scene["labels"], scene["names"], ORIGIN_NM, ()),
            ("sparse labels", scene["sparse"], {1: "class_a", 2: "class_b"}, ORIGIN_NM, ()),
            # element name with ':' (not a declared namespace), as real indexes contain
            ("frame 1", scene["frame"], {1: "class_a"}, frame_origin, (Node("SegmentationFrame_MultiROI_frameID:0a1b2c"),)),
            ("empty labels", np.zeros((NZ, NY, NX), dtype=np.uint8), {}, ORIGIN_NM, ())]:
        node, tree = _multiroi(title, vol, names, rng, origin, total_delta=1 if corrupt == "total" and title == "labels 1" else 0,
                               extra=extra)
        if title == "frame 1":
            node.attrib["isRepresentable"] = "false"
        multi_nodes.append(node)
        trees[title] = tree
    undo_title = "undoROI" + guid_of("object 1") + "CxvVolume_ROI"
    rois = [_roi("class_b ROI", scene["class_b"]), _roi("class_c ROI", scene["class_c"], overlap=corrupt == "overlap"),
            _roi("object 1", scene["object1"]), _roi(undo_title, scene["undo1"], representable="false"),
            _roi("object 2", scene["object2"])]
    root = Node("XVision_Objects", {"Version": "synthetic", "SaveDate": "none"},
                children=[channel, array_node] + rois + multi_nodes)
    records = root.records_in_file_order()
    data = container_bytes(root, container, version, seg_size)
    if corrupt == "truncate":
        data = data[:-37]
    Path(path).write_bytes(data)
    scene.update(trees=trees, n_records=len(records), path=str(path), undo_title=undo_title)
    return scene


# ============================================================================ (b) MRC + true-Z sidecar
MRC_SHAPE = (40, 72, 96)                # (nz, ny, nx)
MRC_VOXEL_NM = (5.0, 5.0, 6.0)          # x, y, z (z = virtual slice spacing)
MRC_PAD = 6                             # zero padding around the valid field of view, pixels
PHYSICAL_DZ_NM = 7.5                    # spacing of the physical slices
PHYSICAL_MEAN, PHYSICAL_SD = 120.0, 12.0


def write_mrc_with_sidecar(folder, name: str = "volume_trueZ.mrc") -> dict:
    """Write an 8-bit MRC "true Z" volume and its interpolation sidecar; return the known content.

    Physical slices are independent Gaussian noise images (mean 120, sd 12) inside a field of
    view surrounded by zero padding. Virtual slice k sits at z = k * 6 nm and is the linear
    blend w * physical[p] + (1 - w) * physical[p + 1] of the two physical slices that bracket
    it (physical spacing 7.5 nm), so w cycles through 1, 0.2, 0.4, 0.6, 0.8.
    MRC header: mode 0 with unsigned bytes and a blank MAP stamp, as the acquisition software
    writes it; voxel size stored as cell size in Angstrom over the grid sampling.
    The sidecar holds only the elements the parser reads; its root element name is arbitrary.
    """
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(SEED + 2)
    nz, ny, nx = MRC_SHAPE
    dz = MRC_VOXEL_NM[2]
    p_index = np.floor(np.arange(nz) * dz / PHYSICAL_DZ_NM + 1e-9).astype(int)
    n_phys = int(p_index.max()) + 2
    phys_z_nm = np.arange(n_phys) * PHYSICAL_DZ_NM
    physical = rng.normal(PHYSICAL_MEAN, PHYSICAL_SD, size=(n_phys, ny - 2 * MRC_PAD, nx - 2 * MRC_PAD))
    w = (phys_z_nm[p_index + 1] - np.arange(nz) * dz) / PHYSICAL_DZ_NM
    vol = np.zeros((nz, ny, nx), dtype=np.uint8)
    for k in range(nz):
        blend = w[k] * physical[p_index[k]] + (1.0 - w[k]) * physical[p_index[k] + 1]
        vol[k, MRC_PAD:-MRC_PAD, MRC_PAD:-MRC_PAD] = np.clip(np.rint(blend), 1, 255)
    header = bytearray(1024)
    struct.pack_into("<4i", header, 0, nx, ny, nz, 0)                    # nx, ny, nz, mode 0
    struct.pack_into("<3i", header, 28, nx, ny, nz)                      # grid sampling
    struct.pack_into("<3f", header, 40, nx * MRC_VOXEL_NM[0] * 10, ny * MRC_VOXEL_NM[1] * 10, nz * dz * 10)
    struct.pack_into("<3i", header, 64, 1, 2, 3)                         # axis order
    mrc = folder / name
    mrc.write_bytes(bytes(header) + vol.tobytes())
    names = [f"slices/slice_{p + 1:05d}_z={phys_z_nm[p] / 1000:.4f}um.tif" for p in range(n_phys)]
    blocks = []
    for k in range(nz):
        blocks.append("  <VirtualSlice>\n"
                      f"    <Z>{k * dz / 1000:.6f}</Z>\n"
                      f"    <File1Fraction>{w[k]:.6f}</File1Fraction>\n"
                      f"    <SourceFile1>{names[p_index[k]]}</SourceFile1>\n"
                      f"    <SourceFile2>{names[p_index[k] + 1]}</SourceFile2>\n"
                      "  </VirtualSlice>\n")
    xml = folder / (name + "_interpolation.xml")
    xml.write_text('<?xml version="1.0" encoding="utf-8"?>\n<Interpolation>\n' + "".join(blocks) + "</Interpolation>\n",
                   encoding="utf-8")
    return dict(mrc=str(mrc), xml=str(xml), volume=vol, w=w, p_index=p_index, phys_z_um=phys_z_nm / 1000.0,
                n_physical_used=len(set(p_index) | set(p_index + 1)), shape=MRC_SHAPE, voxel_nm=MRC_VOXEL_NM)


# ============================================================================ (c) binary STL solids
def write_binary_stl(path, triangles) -> None:
    """Write triangles (n, 3, 3) as binary STL: 80-byte header, count, 50 bytes per triangle."""
    tri = np.asarray(triangles, dtype="<f4")
    rec = np.zeros(len(tri), dtype=np.dtype([("normal", "<f4", 3), ("v", "<f4", (3, 3)), ("attr", "<u2")]))
    normal = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    length = np.linalg.norm(normal, axis=1, keepdims=True)
    rec["normal"] = normal / np.where(length > 0, length, 1)
    rec["v"] = tri
    with open(path, "wb") as fh:
        fh.write(b"synthetic solid".ljust(80, b" "))
        fh.write(struct.pack("<I", len(tri)))
        fh.write(rec.tobytes())


def box_triangles(lo, hi) -> np.ndarray:
    """Twelve outward-facing triangles of the axis-aligned box lo..hi."""
    (x0, y0, z0), (x1, y1, z1) = lo, hi
    v = np.array([[x0, y0, z0], [x1, y0, z0], [x1, y1, z0], [x0, y1, z0],
                  [x0, y0, z1], [x1, y0, z1], [x1, y1, z1], [x0, y1, z1]], dtype=float)
    faces = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4),
             (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7)]
    return v[np.array(faces)]


def write_stl_box(path, lo, hi, open_surface: bool = False) -> dict:
    """Closed box (or, with open_surface, the same box with one triangle left out)."""
    tri = box_triangles(lo, hi)
    write_binary_stl(path, tri[:-1] if open_surface else tri)
    size = np.asarray(hi, float) - np.asarray(lo, float)
    return dict(volume=float(np.prod(size)), area=float(2 * (size[0] * size[1] + size[1] * size[2] + size[0] * size[2])),
                triangles=len(tri) - int(open_surface))


def write_stl_octahedron(path, a: float, centre=(0.0, 0.0, 0.0)) -> dict:
    """Regular octahedron with vertices at distance a along the axes: volume 4/3 a^3, area 4 sqrt(3) a^2."""
    c = np.asarray(centre, float)
    px, nx_, py, ny_, pz, nz_ = (c + np.array(d) * a for d in
                                 [(1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)])
    tri = np.array([[px, py, pz], [py, nx_, pz], [nx_, ny_, pz], [ny_, px, pz],
                    [py, px, nz_], [nx_, py, nz_], [ny_, nx_, nz_], [px, ny_, nz_]])
    write_binary_stl(path, tri)
    return dict(volume=4.0 / 3.0 * a ** 3, area=4.0 * np.sqrt(3.0) * a ** 2, triangles=8)


# ============================================================================ (d) data folder + configuration
def write_objects(path, channels=(), rois=(), multis=()) -> str:
    """A session file with the given objects, on the voxel size of the synthetic session; several may share a title.

    channels: (title, uint8, uint16 or float32 array z, y, x); rois: (title, mask); multis: (title, label image, {number: name})."""
    rng = np.random.default_rng(1)
    kids = []
    for title, a in channels:
        nz, ny, nx = a.shape
        kids.append(Node("CxvChannel", {"GUID": guid_of(title) + "CxvChannel", "isRepresentable": "true"},
                         children=_common("CxvChannel", title) + [
                             Node("DataType", text={"u": "0", "H": "2", "f": "6"}.get(a.dtype.char, "0")), Node("TSize", text="1"),
                             Node("ValueSlope", text="1"), Node("ValueOffset", text="0"), _geometry((nx, ny, nz))],
                         records=[[np.ascontiguousarray(a).tobytes()]]))
    for title, mask in rois:
        kids.append(_roi(title, mask))
        if not mask.any():
            kids[-1].records = [[]]                                   # an empty ROI has a record of no length
    kids += [_multiroi(title, labels, names, rng)[0] for title, labels, names in multis]
    seen = set()
    for i, kid in enumerate(kids):                                    # objects of one title still have their own identifier
        if kid.attrib["GUID"] in seen:
            kid.attrib["GUID"] = kid.children[0].text = f"{i:08X}" + kid.attrib["GUID"][8:]
        seen.add(kid.attrib["GUID"])
    return write_nodes(path, kids)


def write_nodes(path, kids) -> str:
    """A session file that holds these top-level nodes and their records."""
    root = Node("XVision_Objects", {"Version": "synthetic", "SaveDate": "none"}, children=kids)
    Path(path).write_bytes(container_bytes(root))
    return str(path)


def write_dataset(folder) -> dict:
    """A small data folder with every kind of input, for the end-to-end run.

    <folder>/data/session.ORSSession             the synthetic session
    <folder>/data/backup_copies/session.ORSSession   an identical copy (same name and size)
    <folder>/data/session_other_format.ORSSession    a file with another magic and a non-numeric version
    <folder>/data/volume_trueZ.mrc (+ sidecar)   the true-Z volume
    <folder>/data/copy/volume_trueZ.mrc_interpolation.xml   an identical copy of the sidecar
    <folder>/data/truncated.mrc                  an MRC whose data are cut short
    <folder>/data/grid_box.stl                   closed box with the extents of the session grid, in millimetres, with a
                                                 hollow in it: together the volume of the voxels of label class_a
    """
    folder = Path(folder)
    data = folder / "data"
    (data / "backup_copies").mkdir(parents=True, exist_ok=True)
    (data / "copy").mkdir(exist_ok=True)
    session = write_session(data / "session.ORSSession")
    shutil.copyfile(data / "session.ORSSession", data / "backup_copies" / "session.ORSSession")
    (data / "session_other_format.ORSSession").write_bytes(b"ORSZ\x00\x00\x00\x00\x01\x02\x03\x04" + b"\x00" * 20)
    mrc = write_mrc_with_sidecar(data)
    shutil.copyfile(mrc["xml"], data / "copy" / Path(mrc["xml"]).name)
    (data / "truncated.mrc").write_bytes(Path(mrc["mrc"]).read_bytes()[:-1000])
    lo = np.array(ORIGIN_NM) * 1e-6                                   # nanometres -> millimetres
    hi = lo + np.array([NX, NY, NZ]) * np.array(SPACING_NM) * 1e-6
    # class_a is the grid without the other classes: the surface is the box with a hollow of their volume (triangles inwards)
    other = float((synthetic_scene()["labels"] != 1).sum()) * np.prod(np.array(SPACING_NM)) * 1e-18
    side = np.array([1e-4, 1e-4, other / 1e-8])
    middle = (np.asarray(lo) + np.asarray(hi)) / 2
    outer, hollow = box_triangles(lo, hi), box_triangles(middle - side / 2, middle + side / 2)[:, ::-1]
    write_binary_stl(data / "grid_box.stl", np.concatenate([outer, hollow]))
    size = np.asarray(hi) - np.asarray(lo)
    stl = dict(volume=float(np.prod(size)) - other, triangles=24,
               area=float(sum(2 * (s[0] * s[1] + s[1] * s[2] + s[0] * s[2]) for s in (size, side))))
    return dict(folder=folder, data=data, session=session, mrc=mrc, stl=stl, stl_path=str(data / "grid_box.stl"))


def config_dict(dataset: dict, work_dir, export: bool = False) -> dict:
    """A complete configuration (every step) for the synthetic data folder.

    export=True also lets `session_read` export four objects in the macro's file layout and
    points `export_compare` at that folder (a test of the plumbing, not of the reader; see as_dragonfly).
    """
    data = dataset["data"]
    cfg = {
        "work_dir": str(work_dir),
        "session": {"path": str(data / "session.ORSSession"), "tag": "synthetic"},
        "inventory": {"roots": [str(data)]},
        "mrc": {},
        "truez": {"mrc": dataset["mrc"]["mrc"], "interpolation_xml": dataset["mrc"]["xml"], "margin_px": 4},
        "session_index": {},
        # two controls: the two largest ROIs coincide with class_b, which the image shows; the ROI
        # "object 2" is not visible in the synthetic image, so a control on it would be meaningless
        "session_read": {"label_controls": 2},
        "export_compare": {"export_dir": str(Path(work_dir) / "session_read" / "export_synthetic") if export
                           else str(Path(work_dir) / "no_export")},
        "morpho": {"multiroi_title": "labels 1", "class_roi_titles": ["class_b ROI", "class_c ROI"],
                   "object_roi_prefixes": ["object "], "max_objects": 10,
                   "compare_session": str(data / "session.ORSSession"),
                   "compare_roi_to_label": {"class_b ROI": "class_b", "class_c ROI": "class_c"}},
        "traced": {"object_roi_prefixes": ["object "], "rim_yes": 0.5, "rim_uncertain": 0.2, "sparse_below": 0.5,
                   "filled_from": 0.9, "round_multiple": 5},
        "versions": {"roots": [str(data)], "name_contains": "session", "backup_marker": "backup_copies",
                     "damaged_marker": "damaged"},
        "mesh": {"multiroi_title": "labels 1", "label_name": "class_a", "stl": dataset["stl_path"]},
    }
    if export:
        cfg["session_read"]["export_titles"] = ["image 1", "class_b ROI", "labels 1", "frame 1"]
    return cfg


def as_dragonfly(folder) -> Path:
    """Give the files that `session_read` exported the array_route of the Dragonfly macro, so that `export_compare` compares them
    (it does not compare files of the reader with the reader). A test of the comparison, not of the reader."""
    path = Path(folder) / "export_manifest.csv"
    path.write_text(path.read_text(encoding="utf-8").replace("open-source reader (emproc session_read)", "getNDArray"), encoding="utf-8")
    return Path(folder)


def write_config(dataset: dict, work_dir, path, export: bool = False, drop=()) -> Path:
    """Write config_dict() as YAML, optionally without the sections named in `drop`."""
    cfg = config_dict(dataset, work_dir, export)
    for name in drop:
        cfg.pop(name)
    path = Path(path)
    path.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    return path
