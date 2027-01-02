# Dragonfly session container (`.ORSSession`, `.ORSObject`): what is understood

This describes the binary container that Dragonfly writes when a session or an object is saved, as far as vEmProc (`emproc.vem`) reads it.
It was worked out from files, with open-source code only; no vendor documentation was used. Every statement is tagged:

- **VERIFIED**: confirmed by a check that the reader performs or by a stated experiment,
- **ASSUMED**: used by the reader but not independently confirmed,
- **UNKNOWN**: not understood.

Code: `emproc/vem/caifz.py`. Command-line check: `python -m emproc.vem --steps session-read`.
Scope of validation: sessions written by three application builds (format numbers `1619`, `1627`, `2063`) decode and pass
every hard check listed below. The details of that validation belong to the data they were made on and are not kept here.

**Compared with Dragonfly.** On one real session (container format 1619, Dragonfly 2027.1) every stored object
exported with `macros/emproc/dragonfly_export_session.py` was voxel-identical to this reader's decoding (step
`export-compare`, 119 of 119 objects), so the orientation conventions (direction of z, flips) agree for that version.
Exports of other Dragonfly versions, and of images whose intensity slope and offset differ from 1 and 0, have not been compared; public sessions
of other versions agree with other sources (sections 5 to 8).

## 1. File layout

| Bytes | Content | Status |
|---|---|---|
| 0-4 | ASCII `CAIFZ` | VERIFIED |
| 5-11 | zero bytes, then the build number of the writing application: four or five ASCII digits at the end of the field (up to 1.4.2 only the last four were read, known issue 498) | VERIFIED for `1601`, `1613`, `1619`, `1627`, `2063` and `12473` |
| 12-19 | little-endian uint64: length of the XML block | VERIFIED |
| 20 ... | XML object index, then NUL padding up to the stored length | VERIFIED |
| after the XML | binary records, back to back, to the last byte of the file | VERIFIED |

**Two older containers** (Dragonfly 2021 and 2022) begin with `ORSZ` or `ORSD`. They are read since 1.5:

| Bytes | Content | Status |
|---|---|---|
| 0-3 | ASCII `ORSZ` (records compressed) or `ORSD` (records not compressed) | VERIFIED |
| 4-11 | little-endian uint64: the byte at which the XML index begins | VERIFIED |
| 12 ... | binary records, back to back, up to the XML index | VERIFIED |
| after the records | XML object index, to the last byte of the file | VERIFIED |

An `ORSZ` record is built as in section 2, but its segments are not cut at 131,591 bytes: each holds one whole Zstandard frame. An `ORSD`
record is `<uint64 LE length> <bytes>`. The XML gives the first byte of each record (section 3), which `CAIFZ` files do not. Read and checked on
12 public files of Dragonfly 2021.1 to 2022.2: `session-read` passes all its checks on four `ORSZ` objects and one `ORSD` session with 40 images,
regions and label images (doi 10.5281/zenodo.14051920 and 10.5281/zenodo.8027406), and seven label images of a 5.9 GB `ORSD` session on a
grid of 4.97e9 voxels (doi 10.5281/zenodo.5553396) give exactly the stored `TotalLabelSize`. In the others the index alone was compared
with the first records. The strongest test is one scan that is public in both forms (doi 10.5281/zenodo.21475584): an `ORSD` session of
Dragonfly 2022.2, and the `CAIFZ` session that Dragonfly 2024.1 wrote after further work on it. The image (1445 x 1999 x 335, 16 bits) and the 14 label
images that both hold are identical, voxel for voxel, with the same names, voxel size and identifiers. Images were also compared with the pictures
that the authors loaded into Dragonfly, read with another library: the 16-bit image of the `ORSD` session equals its 59 PNG files in all 46,303,200
voxels, in the order x, y, z that is described here (doi 10.5281/zenodo.8027406), and an 8-bit image of an `ORSZ` object equals its TIFF in all 1,228,800
pixels (doi 10.5281/zenodo.14051920), where the voxel sizes of two other images are those of the text files of the microscope. No TIFF export made by
the older versions was compared.

The XML is not strictly well-formed: some element names contain `:`. The parser cuts the NUL padding and replaces `:`
by `__` in element names.

## 2. Records

```
record  = <uint64 LE total_raw_len>  segment*          (no segment if total_raw_len == 0)
segment = <uint64 LE seg_len>  <seg_len bytes>
```

- The concatenated segment bytes of a record are one or more complete Zstandard frames (magic `28 B5 2F FD`). Every frame
  declares its content size, and the content sizes of a record's frames sum to `total_raw_len`.
- **A segment is not a frame.** A large buffer is written as one frame flushed in pieces of 131,591 bytes (the
  output-buffer size of the streaming compressor); small buffers fit in one segment. Arrays of strings and some large
  tables are written as several frames.
- VERIFIED by the reader on every file it opens: walking the Zstandard block headers without decompressing must end
  exactly at the last byte of the file, every frame must end at a segment end, and the number of records must equal the
  sum of the `_dataRecordCount` attributes in the XML.
- **The file holds no checksum.** The Zstandard frames are written without their optional checksum (checked in the first 60 MB of
  19 public files), and no checksum was found in the uncompressed `ORSD` files. So a copy in which single bytes changed can pass every check: with one byte of a made-up session changed at random
  1,118 times, 326 runs ended with exit code 1, 389 changed nothing that is listed, and 403 changed a table without a failed check, nearly always the grey levels of the image. A region
  can change by some voxels. Compare the SHA-256 of a copy with that of the original before you delete the original.

Two simpler readings are **wrong** and are recorded so nobody repeats them: `record = raw length + compressed length +
one frame` (holds only for small leading records), and `each length-prefixed piece is a whole frame` (fails at the first
large buffer).

## 3. Which record belongs to which XML element

- `CAIFZ`: the `RecordOffset` values in the XML can all be unset (2^64 - 1). Records are therefore located by walking them;
  the reader never uses the stored offsets of these files.
- `ORSZ` and `ORSD`: the XML gives the first byte of each record, as the child or the attribute `RecordOffset` of the element that owns it
  (`DataOffset` in a `CxvChannel`; `RecordOffsetLL` for the second record of a region; `RecordOffsetP`, `L`, `R`, `N`, `PR`, `C`, `FS` in
  `TreeData`). Hard check: each record is named exactly once, and each named byte is the first of a record.
- `CAIFZ`: an element with `_dataRecordCount="n"` owns `n` consecutive records.
- Records follow the order of the elements' **end tags**: the records of an element's children come before the element's own.
  VERIFIED: for every array element the record length equals `size` x item size, and the content of the leading records
  of a channel (key/value strings, a pickled class-name list, a pickled colour map) matches the child elements in
  end-tag order, not start-tag order.
- Strings are UTF-16 **big-endian**, NUL terminated. An array of strings is one frame per string:
  `<uint64 LE index><UTF-16BE text>`.
- Some entries are Python pickles. The reader never unpickles them (unpickling executes code).

## 4. Voxel layout

`linear index = x + nx * (y + ny * z)` (x fastest, z slowest); arrays are returned as `(z, y, x)`. Grid size
`n = size / spacing`, spacing (in metres) and origin come from the element `orientationBox`.

The step `session-read` tests this layout on every file with controls in which x and y are swapped: the correlation
between neighbouring image rows, the grey-level contrast of a region against its surroundings, and the image variance
explained by a label image. Each is made for the assumed layout and for the swapped one, and fails when the swapped one fits
better (since 1.5: by more than chance gives); since 1.4.1 one that is not clearly higher for the assumed layout is a row
`not applicable` ("not decisive"). The three need an
image with more columns than rows, or fewer: on a square image x and y cannot be told apart by them. Since 1.4.1 a control that
could not be made is a row `not applicable` with the reason, and a file without a decisive control gets a `WARNING`.
Since 1.5 the controls of regions and label images look at the image a second time, without the median of each row and column, so that an edge, shading or scan lines do not decide. They also compare the
outlines of the regions, because a region that is read in the wrong order falls into thin strips. When only they decide, they are the row `outlines of the regions and labels`, and a `WARNING` says that the image was not tested. Not decided are images nearly as wide as high, layers across an image 2 or 3 times as wide as high, and very small regions without a grey value of their own (known issue 545). When none of them was decisive, a `WARNING` says so, also when the control of the image was.

- ASSUMED: objects have a single time point; time series are **not handled**.
- The box also holds the direction of each axis (`direction0..2` as unit vectors) and the element `VoxelIndexToRCSMatrix` the
  matrix from voxel index to position. Since 1.4.1 the steps read the voxel size from both and compare it. Direction and
  origin were compared once, not by the steps: in the 595 image, region and label objects of 41 public files they agree, as the sizes do. The voxels are decoded along the axes of the object's own
  grid, whatever its direction in space: the reader does not turn or resample anything. `traced`, `morpho` and `mesh` use the
  directions to notice an object that is turned or mirrored against another grid.
- A single-slice object carries its own z origin, from which its slice index in a larger grid follows.

## 5. `CxvChannel` (image)

- Own record = `nx*ny*nz` voxels of the type that `DataType` names, little-endian. VERIFIED by record length for the three types read:

  | `DataType` | Voxel | Evidence |
  |---|---|---|
  | 0 | unsigned 8-bit | sessions compared with Dragonfly's own export |
  | 2 | unsigned 16-bit (since 1.5) | an image of doi 10.5281/zenodo.8027406 equals the 59 PNG files that it was made from in every voxel; the most common type in public files; titles that name 16 bits; values above 32767 and pictures without jumps, as only this reading gives them |
  | 6 | 32-bit float (since 1.5) | an image of doi 10.5281/zenodo.16927937 equals, bit for bit, a slice of the MRC volume beside it (y turned round) |

- UNKNOWN: any other `DataType` (the reader refuses it); the meaning of `DataDescription`.
- The stored bytes are returned unchanged. The XML can carry an intensity slope and offset; whether Dragonfly applies
  them when exporting has not been tested with a slope and offset other than 1 and 0.
- The image stored in a session is whatever the user had loaded or derived (it can be a filtered or cropped copy), not
  necessarily the raw acquisition.

## 6. `CxvVolume_ROI` (single-label region)

- Own record = flat array of little-endian uint32 pairs `(begin, end)`: runs of linear voxel indices, **inclusive** at
  both ends, sorted, not overlapping.
- On a grid of more than 2^32 voxels the object can have a second own record (attribute `RecordOffsetLL`) of uint64 pairs, with
  the runs whose indices do not fit in 32 bits. Read since 1.4.1; up to 1.4.0 these runs were left out. Seen in the public file
  of DOI 10.5281/zenodo.13382997. The counterparts of a label image (`LLBeginInt`, `LLEndInt`) are described in section 7.
- In `ORSZ` and `ORSD` files an empty region has no record and no `RecordOffset` (seen in hidden `undoROI` objects).
- Hard checks: length divisible by 8 (16 for the second record), `begin <= end`, begins strictly increasing, no overlap, inside the object's grid.
- Runs may touch (`next begin == previous end + 1`), for example where a run was split at a slice boundary. Touching runs
  are valid and must not be rejected.
- The XML holds no voxel count for a region, so there is no stored number to compare with.

## 7. `CxvLabeledMultiROI` (label image)

Records in order: `UserInfo`; `TreeData` x 7; `Labels`; `BeginInt`; `EndInt`; `LabelIntervalsStart`; `LabelIntervals`;
`DataTypesScalarValues`; `ScalarValues_0..6`; then eight per-slot range arrays.

- The label image is a set of runs `(BeginInt, EndInt, Labels)`, uint32, inclusive linear voxel indices, kept in the
  **node pool of a balanced search tree**. The XML names the seven `TreeData` records P, L, R, N, PR, C, FS:

  | k | XML name | Meaning | Status |
  |---|---|---|---|
  | 0 | P | parent node | VERIFIED on live nodes of sample objects; not a hard check |
  | 1 | L | left child (run begins earlier) | VERIFIED on a sample object; used to walk the tree |
  | 2 | R | right child (run begins later) | VERIFIED on a sample object; used to walk the tree |
  | 3 | N | next run in order | VERIFIED: hard check on every object |
  | 4 | PR | previous run | VERIFIED on sample objects; not used |
  | 5 | C | one byte per node ("colour") | UNKNOWN in detail; not used |
  | 6 | FS | "free stack" of node slots | UNKNOWN in detail; not used |

- **The pool contains freed nodes with stale values.** Reading `Labels/BeginInt/EndInt` as a flat table is wrong: it
  double-counts voxels and does not reproduce the stored total.
- Live nodes = nodes reachable through L/R from the `Root` attribute of the `TreeData` element. Node 0 is a header and is
  never live. (`parent[0]` is **not** the root.)
- Hard checks on every label image: `parent[Root] == 0`; nodes reached == XML `IntervalCount`; begin-sorted live nodes
  follow N; live runs do not overlap; no live label is 0; runs inside the grid; **run lengths sum to the XML attribute
  `TotalLabelSize`**.
- A run that reaches voxel 2^31 or beyond (2048 x 2048 from slice 513 on) does not fit in the signed 32-bit numbers of `BeginInt` and
  `EndInt`. Its limits lie in two more records, `LLBeginInt` and `LLEndInt` (uint64 each), and both `BeginInt` and `EndInt` of its node
  hold minus its place there, as a signed 32-bit number: 4294967295 is place 1. Place 0 is never used, and the records have spare
  places at the end. Read since 1.5. VERIFIED on the label images of doi 10.5281/zenodo.13382997: three of them (two of
  3.00e9 labelled voxels, one of 4.46e9) give exactly the stored `TotalLabelSize`, and all 809,537,753 voxels of a region that was made from
  a label of the largest one (360,727,208 of them beyond 2^31) lie in that label.
- Label numbers are 1..`LabelCount` (0 = unlabelled).
- Label names: `ScalarValues_2`, one frame per label, `<uint64 LE label number><UTF-16BE name>`. ASSUMED that slot 2 is
  the name slot (the XML does not name the slots): it is the only string-typed slot.
  Its class in the XML is `CxvArrayString`. The element is in `InternalScalars`; `LabelScalars`, which holds the measures of the labels, can have
  elements of the same names. In `ORSZ` and `ORSD` files the entries follow one another, each closed by a NUL. Dragonfly 2021 wrote
  `InternalScalarValues_2` instead: the texts alone, for the labels 0, 1, 2 and so on, empty for a label without a name.
- Measures of the labels: `LabelScalars` holds `ScalarValuesSlotCount` arrays `ScalarValues_<k>` of doubles, position = label number (0
  unused). `DescriptionScalarValues` gives their names in this order, `ScalarValuesDimensionUnit_<k>` their units, `SlopeScalarValues` and
  `OffsetScalarValues` one number each (1 and 0 in all files seen). Since 1.5 the measure `volume` in cubic metres is compared with the decoded
  voxels. VERIFIED on doi 10.5281/zenodo.13490759 (Dragonfly 2022.2, `ORSZ`; the names are those of a pore-network plugin): all 9,297 labels of two label images have exactly the
  stored volume. The measure `surface_area` of the same labels is 0.57 to 0.71 times the area that marching cubes give (320 labels): it is
  another estimate, and the two must not be compared.
- **The runs of each label are stored a second time**, as linked lists. `LabelIntervalsStart[k]` (uint32) is the place in `LabelIntervals`
  (uint32) at which the list of label k begins, 0 for a label without runs. A place is always odd; it holds the node number of a run, and the entry
  after it the place of the next run of the same label, 0 at the end. Unused places hold node 0. The label image is not rebuilt from these lists, so
  they test the label number of every run, which `TotalLabelSize` cannot. Hard check since 1.5: as many runs as in the tree, the same begins, and the same label for
  each. VERIFIED on 53 label images in 11 public files, written by Dragonfly 2021.3 to 2024 (`CAIFZ`, `ORSZ`, `ORSD`; doi 10.5281/zenodo.8027406, 13382997,
  13490759, 14051920, 16927937, 19472886 and 21475584): all 27,357,489 runs have the same label in both. One of the images has voxels beyond 2^31; there
  the begins of the runs are not compared, only their number and labels.
- UNKNOWN / not decoded: the other scalar slots.

## 8. Other objects (not decoded)

- Standalone arrays of doubles, integers, strings and booleans appear to be label-property tables. What Dragonfly uses
  them for is UNKNOWN. The measures of the labels of a label image lie in its own `LabelScalars` (section 7).
- `CxvFaceVertexMesh`: a surface. `Vertices` holds 32-bit floats, x, y, z of each corner in metres, in the room of `orientationBox`; `Edges`
  holds three corner numbers (uint32) for each triangle. VERIFIED on 15 surfaces of two public sessions (`ORSD` of Dragonfly 2022.2 and `CAIFZ`
  of 2024.1, doi 10.5281/zenodo.21475584). No step reads them. They are a product of Dragonfly itself, made from label images of the
  same session, and so test the reader: each of their 2.74 million corners lies at the border of the decoded labels, when `origin` is the outer
  corner of the first voxel (45 to 54 % do when the labels are moved by two voxels along one axis, 0 to 12 % when they are mirrored). This
  confirms the voxel size, the origin, the half voxel, and the order and direction of the three axes. Two of the surfaces, written as STL files, pass
  the step `mesh` with volumes within 0.06 % of those of the voxels.
- An image against the raw file it was loaded from (doi 10.5281/zenodo.8262662, Dragonfly 2022.1, `ORSD`): 4,800,000 of 4,800,000 voxels at sixteen random places
  are equal, and the voxel size, 21.5327 µm, is that of the scanner's own reconstruction file (21.53266 µm).
- A table that a study published with its session (doi 10.5281/zenodo.13490759) agrees with the step `morpho`: all 7,162 pores that it lists have
  the same label, the same voxel count and, to the digits given, the same volume; so do its three total volumes, which are of regions. A region with runs beyond 2^31 (doi 10.5281/zenodo.13382997) has 809,537,753 voxels here, which
  is 21.86 mm3, the volume that this study gives.
  A session with seven scans on grids that were turned in space, each in another direction (doi 10.5281/zenodo.11658230), gives the published volumes of the
  object and of its pores at all seven time points, to the digits given (for example 1547.41 and 66.49 mm3 at the first one).
- Undo buffers: an object titled `undoROI<identifier of the edited object><class>` holds the state of that object before
  its last edit. The step `traced` uses this to recover slices drawn by hand before an interpolation.
- Objects can be flagged as not representable; they are still stored and are decoded like any other.

## 9. Independent checks available

| Check | Step | What it tests | What it does not test |
|---|---|---|---|
| Stored totals and tree structure | `session-read` | the run table of every label image against the XML | orientation |
| Layout controls with swapped axes | `session-read` | x fastest, z slowest | flips |
| Same content in two encodings | `morpho` with `compare_session` | label image against separately stored regions | anything outside the reader |
| Surfaces kept in a session (section 8) | none | voxel size, origin, half voxel, order and direction of the axes, the border of the label | labels without such a surface |
| Surface mesh exported from Dragonfly | `mesh` | voxel count, voxel size, grid origin (5 % in volume, one voxel in place) | orientation; which label the surface is from |
| Export made inside Dragonfly | `export-compare` | every voxel, the voxel size, the order of the axes and (since 1.5) the names of the labels | Dragonfly versions other than the one compared |

Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
