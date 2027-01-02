# vEmProc (emproc.vem) workflow

vEmProc, the volume-EM arm of emproc (package `emproc.vem`), turns the files of a slice-and-view electron-microscopy run and of a Dragonfly segmentation session into open,
checked tables and arrays. It is run as named steps:

```
python -m emproc.vem --config <pipeline.yaml> --steps <comma-separated names | all>
python -m emproc.vem --list-steps
```

![vEmProc workflow](figures/workflow.png)

(The figure, `figures/workflow.png` and `figures/workflow.svg`, is drawn by `make_workflow_figure.py` in this folder.)

## 1. What it guarantees

| Guarantee | How it is enforced |
|---|---|
| Sources are never modified | Source files are opened read-only; every output is written under `work_dir`, which is refused inside the repository and inside a folder of `inventory.roots` or `versions.roots`. The folders of `session.path`, `truez.mrc` and `mesh.stl` are not compared with it |
| A truncated or half-copied volume is not analysed | `mrc` compares the size promised by the header with the size on disk; a truncated volume or an unreadable header makes `mrc` fail (exit code 1) |
| A volume is read in its own byte order and voxel mode, or refused | `mrc` takes the byte order from the machine stamp (bytes 212 to 215) and reads big-endian files as big-endian; a volume whose byte order cannot be found, or whose voxel mode is not read (modes read: 0, 1, 2, 6), makes `mrc` fail (exit code 1) with a line naming the reason. Since 1.2.0; 1.1.0 read every header as little-endian |
| A session is decoded completely or not at all | `session-read` walks every record to the last byte of the file and checks the run table of every label image against the total stored in the file and, since 1.5, the label of every run against a second record (for a region the file stores none, [SESSION_FORMAT.md](SESSION_FORMAT.md), section 6); any failure is reported and gives a non-zero exit code. The file holds no checksum: single changed bytes in a copy can pass (section 2 there), so compare the SHA-256 of a copy with the original |
| The voxel layout is tested, not assumed | Layout controls with swapped axes are run on every session and written to the validation table (see `SESSION_FORMAT.md`, section 4). Where a control cannot be made (an image with as many columns as rows, no image on the grid of the labels) the table says so in a row `not applicable`, and a session without any control gets a `WARNING` (since 1.4.1). With `session_read.controls: enforce` (the default since 1.2.0) a failed control ends `session-read` with exit code 1; with `report` it is written to that table and the exit code is not changed, as in 1.1.0: then read the `control` rows |
| Interpolated labels are not mistaken for annotation | `traced` separates slices drawn by hand from slices filled in by interpolation, and says for each object what kind of evidence it has |
| Unknowns are stated | Every table that reports a check lists what was not checked; unverified behaviour is labelled in code and documents |
| Nothing data-specific is in the code | Paths, titles, name patterns and thresholds come from the configuration file, kept outside the repository |

## 2. Configuration

Copy `config/emproc/vem/pipeline.example.yaml` out of the repository and fill it in. It has one section per step; every key is
explained by a comment in the template. `work_dir` receives one sub-folder per step.

| Situation | What happens |
|---|---|
| A step named in `--steps` has no section | Configuration error, reported before the first step starts; exit code 2 |
| With `--steps all`, a step's section is absent | The step is skipped with a message; this is not an error. If no step ran at all: `NOT VERIFIED`, exit code 1 |
| Unknown section or key, missing required key, wrong type, or a `<placeholder>` left from the template (types, keys that are missing and placeholders only in the sections of the steps in `--steps`) | Reported before the first step starts; exit code 2 |
| `work_dir` lies inside the repository | Refused; exit code 2 (results must not be committable) |
| `work_dir` lies inside (or is) a folder of `inventory.roots` or `versions.roots` | Refused; exit code 2, nothing written (outputs are never written into a source folder) |
| The folder of a step (`<work_dir>/mrc` and so on) is, or lies inside, such a folder | Refused; exit code 2, nothing written (since 1.4.1) |
| A step fails or reports a failed hard check | The failure is printed, the remaining steps still run; exit code 1 |
| A checking step had nothing to compare (`export-compare` without an export, or with files that `session-read` wrote itself) | Shown as `NOT VERIFIED` in the summary; exit code 1. A check that compared nothing is never reported as a success |
| `session-read` finds nothing that shows in which order x and y are stored (a square image, no image, or no decisive control) | Shown as `NOT DECIDED`; exit code 1 (since 1.5). The tables are written. With `session_read.controls: report` the step ends with `ok` and a `WARNING` |
| A run manifest (`improc_manifest.json`) cannot be written into a step folder | The reason is printed; exit code 1 (since 1.2.0) |
| Another run is writing the tables of one of the steps | Refused before the first step starts; exit code 2 (since 1.5) |
| The session file was changed while the run read it | `FAILED`, because the tables can describe two states of the session; exit code 1 (since 1.5) |
| Every step that ran succeeded (steps skipped under `--steps all` do not count) and at least one step ran | Exit code 0 |

`--session <file>` and `--tag <name>` replace `session.path` and `session.tag` for one run, so the same configuration
can be used on several saved versions of a session. Since 1.4.1 the tables of `session-index`, `export-compare`, `morpho`,
`traced` and `mesh` of such a run have `_<tag>` at the end of their names, as those of `session-read` have in every run, and all
of these tables say in `tag` and `source_session` which session they describe (in `mesh_vs_voxels.csv` and
`traced_slices_detector_validation.csv` as two rows; `source_session` of `traced_slices.csv` is the session that the evidence is
from). Up to 1.4.0 the second session replaced the tables of the first. Without `--tag` the tag is made from the file name. The
file `session_tags.csv` in each of these folders says which session a tag stands for (file name, size, SHA-256 of the first and
last 1 MiB and of the path, no folder name). A run with a tag that stands for another session there is refused before anything is
computed (exit code 2), and asks for a `--tag`; so two session files of one name keep their tables apart. A session that was
moved, or saved again at its place, is the same session. When `session.path` in the configuration is changed, the tables of the
new session replace those of the old one, as before, and a `NOTE` says so. A tag that no file name can hold, such as `5/12`, or
that is `summary`, `comparison` or `detector_validation`, or begins with one of them and `_`, with `--tag` (names of other
tables), is refused too. After each step the elapsed time and the peak memory of the process
are printed (measured values).

## 3. Steps

### Acquisition files

- **`inventory`**: walks the source folders; one row per readable file (folder, name, size, modification time), one row
  per folder or file that could not be read, and a flag for copies that share name and size. Unreadable folders are
  recorded, never silently skipped, and a root, folder or file that cannot be read makes the step fail (exit code 1):
  the inventory is then incomplete. A link to a folder is not followed; since 1.4.1 one that leads out of the roots is listed in
  `inventory_errors.csv` like an unreadable folder: name the folder itself in `inventory.roots`. So is a file whose name is
  not UTF-8 text. A file that you may not open is found out on Linux and macOS (since 1.5), not on Windows.
- **`mrc`**: reads the fixed header of every MRC volume listed by `inventory`: dimensions, mode, voxel size, and whether
  the file is complete. Files named `.mrc` are always read. Files named `.map` or `.mrcs` are read when their header
  carries the `MAP ` stamp of MRC2014 (since 1.1.0; earlier versions left them out; since 1.5 the stamp of the program IMOD is enough), and since 1.5 also `.rec`, `.st`, `.ali` and `.preali` files with this stamp or that of the
  program IMOD; one without a stamp is another format
  that shares the extension, is listed in `mrc_skipped_not_mrc.csv` and is not a failure. Volumes written by the acquisition software hold unsigned 8-bit data under mode 0, have a blank
  map stamp, and carry placeholder minimum, maximum and mean values; statistics must be computed from the voxels.
  Since 1.2.0 the byte order comes from the machine stamp; where the stamp is blank or not recognised the
  header is tried in both orders, and `byte_order_source` says how the order was found. Volumes of modes 0, 1, 2 and 6
  are read; any other mode makes the step fail with a line naming the file and its mode. With `mrc.crosscheck: true`
  every complete volume of a mode that is read is opened again with the independent library `mrcfile` and the header
  fields and a SHA-256 of the voxel values are compared (`mrc_crosscheck.csv`); a difference fails the step. `mrcfile`
  is not in the environment files: where it is not installed the cross-check is recorded as `not run` and does not
  change the exit code. The voxels of 8-bit volumes are compared as bytes, because `mrcfile` reads mode 0 as signed and
  vEmProc as unsigned: the row says that the sign is not checked. Only when the header has the stamp of the program IMOD and
  its flag for signed bytes (since 1.4.1), or, without this stamp, gives a minimum from -128 to -1 (since 1.5), are they read as signed. In the second case the first, the middle and the last slice must lie within the minimum and maximum of the header; if not, the volume is read as unsigned and a `WARNING` names it. A run without `mrc.crosscheck: true` moves the
  `mrc_crosscheck.csv` of an earlier run to `mrc/_superseded/` (both since 1.4.1). It reads the same header, so it shows that the header was read right, not that the voxel size in
  it is right.
  An MRC header holds its voxel size once: `mrc` lists what the file says, and nothing in most files can confirm it. Only an
  extended header of the type FEI1 or FEI2 holds the pixel size in X and Y of the first image once more. Since 1.5 it is listed in
  `second_pixel_size_nm`, and a `WARNING` names a file in which the two differ by more than 1 %. Since
  1.4.1 the column `voxel_size_note` and a `WARNING` name the headers whose size is no size: a cell or grid sampling of
  zero, below zero or not a number (the size is then empty, earlier 0.0), 1 Angstrom on every axis (written by programs
  that do not know the size), a size outside 0.01 nm to 0.1 mm, an image stack (its Z value is no distance), and axes
  stored in another order. Since 1.5 also: X and Y that differ, and a grid sampling of 1 on every axis with several sections (some tilt series
  look like this, and then Z is no distance), tilt series by their endings (`.st`, `.ali`, `.preali`), and a size that is
  the number of voxels of the grid. Some image stacks with the ending `.mrcs` get a note, too: their sections are pictures, not slices. A header whose sampling is larger than its grid is that of a part cut out of a larger volume, and its size is
  right; a program that bins a volume and leaves the sampling as it was gives the same picture, and `mrc` cannot tell the two apart. The exit code does not change.
  Some programs reserve the full size of a file before they copy it. A copy that was stopped then has the right size and
  zeros at its end. Since 1.4.1 the column `zero_slices_at_end` and a `WARNING` name such a volume; an aligned volume can
  also end in empty slices, so the exit code does not change.
- **`truez`**: a stack resampled onto a regular depth grid is not the raw data: each resampled slice is a weighted blend
  of two physical slices, and the weights are stored in a sidecar file. The step reports physical and resampled slice
  spacing, then measures the noise of every resampled slice inside the region that is valid in all slices and tests the
  prediction that blending scales the noise by `sqrt(w^2 + (1-w)^2)` (w = weight of the first slice). Where the
  prediction holds (compare `ratio_half_to_pure` of `noise_regimes.csv` with `ratio_predicted` beside it, about 0.75; 0.707 is for exact halves
  only), noise is slice-dependent and shared between neighbouring slices, which matters for denoising
  (see `DENOISING_EVALUATION.md`). The spacing table lists every sidecar found by `inventory` and the configured
  `truez.interpolation_xml`; identical copies are counted once, so the table is not empty when a sidecar is configured.
  A sidecar names only the physical slices that a virtual slice needs. Since 1.4.1 `physical_dz_nm_*` count a distance only
  where the two slices are neighbours (one virtual slice blends them, or their slice numbers follow each other), and
  `n_physical_dz_left_out` says how many do not. Before, median, `p95` and `max` could be several times too large when the
  virtual spacing was about twice the milled one or more. Wide steps are named more often than narrow ones, so with irregular
  milling and a coarse virtual spacing the median is still an upper estimate.
  Since 1.4.1 the step fails when the slice spacing of the MRC header and of the sidecar differ by more than 1 % (the
  distance is compared without its sign, for a stack whose Z falls; a header that spreads nz - 1 distances over nz slices agrees,
  too, so with 20 slices a value 5 % below that of the sidecar passes), when a slice holds only zeros (a stopped copy; the
  slices are named), and when `truez.margin_px` leaves nothing of the region that is valid in all slices. Bytes that IMOD
  stored as signed are read as value + 128, as IMOD shows them.
  If more than 1 % of the pixels inside the valid region are zero in any slice (zero padding left in the crop), the
  noise values are biased and the step fails (exit code 1) after writing its tables. Pixels at 254 or 255 are clipped and make the noise
  value too low: slices with more than 1 % of them are named in a `WARNING`, and `noise_vs_blend.csv` gives the part (since 1.5).

### Segmentation session

An object of a session holds its voxel size twice, in its box and in the matrix from voxel to position. Since 1.4.1 every
step that decodes objects compares the two: `session-read`, `morpho` and `mesh` print how many are confirmed, an object
with one value only is named in a `WARNING`. An object whose two values differ, whose grid is sheared, or that holds
no size above zero is named too and cannot be used: `session-read` and `traced` leave it out and end with exit code 1,
the other steps stop when they need it. Agreement shows that the file is consistent; it cannot show that the
images were loaded into Dragonfly with the right voxel size.

A region (ROI) on a grid of more than 2^32 voxels (2048 x 2048 from 1025 slices on) can have a second record with the
runs above that limit. Versions up to 1.4.0 left it out, so voxel count, volume and slice range of such a region were
too small; 1.4.1 reads both, and names the regions on such grids that have one record. A label image (multi-ROI) stores the
runs from voxel 2^31 on (2048 x 2048 from 513 slices on) in records of their own, which are read since 1.5.

- **`session-index`**: reads only the XML index of a session: object classes, titles, grid size and spacing. The
  older containers `ORSZ` and `ORSD` of Dragonfly 2021 and 2022 are read since 1.5, by all steps; `versions` lists which saved
  sessions use which container.
  Titled objects without a usable voxel size or box are named in a `WARNING` and are not in the table. Since 1.4.1 the
  regions (`CxvVolume_ROI`) are in the class table, titles are written as Dragonfly shows them, and the column `objects`
  says how many objects have the same title and grid.
- **`session-read`**: decodes image channels, regions and label images; writes an object catalogue (one row per object and
  label: voxels, runs, slice range) and a validation table (hard checks and layout controls). A failed record walk or
  hard check is written to the validation table and gives exit code 1. A failed layout control gives exit code 1 under
  `session_read.controls: enforce` (the default since 1.2.0) and is reported only under `report` (the
  behaviour of 1.1.0). Since 1.4.1 a layout control fails only when the exchanged order of x and y fits better than the assumed
  one (since 1.5: by more than chance gives). Where the assumed order fits better, but by less than the control asks for,
  the row is `not applicable` with the note "not decisive": a bright region in the middle of a volume lies partly on itself after the exchange, and failed right sessions
  before. Since 1.5, where a single region does not decide, up to 100 regions on that grid are judged together as one, in a row that begins with
  their number (`57 ROIs together: ...`): one of many like cells stands out no more in the wrong order than any other place does. A wrong order of
  regions that have no grey level of their own is not found by this control. The image is looked at a second time without the median of each row and column (since 1.5), so an edge, shading or
  scan lines do not decide: the row is `not applicable` when the exchanged order fits better only because of them. The outlines of the regions are compared in both orders, too: read in the wrong one, a region
  falls into thin strips, so an exchange is also found for layers across the image. When only they decide, they are the row `outlines of the regions and labels`, and a `WARNING` says that the image was not tested. It is not found in an image nearly as wide as high, for a layer across an image 2 or 3 times as wide as high, or for very small regions without a grey value of their own (known issue 545). When no control of a region or label image was decisive or could be made, a `WARNING` says that the order of x and y was tested on the image only. With `session_read.export_titles` set, the
  named objects are also written as TIFF to `<work_dir>/session_read/export_<tag>/`, in the layout used by the
  Dragonfly export macro. Since 1.4.1 every file is read back with two readers (tifffile and Pillow) and compared with
  the decoded object voxel for voxel; a file that differs, or a title that no object has, fails the step. Where Pillow is not
  installed or does not know the pixel type, the validation table says that the file was not read with a second reader.
  TIFFs in this folder that the run did not write again, because another object was chosen or the session was changed, are moved to its
  `_superseded/` and named in a `WARNING` (since 1.5).
  Where the session stores a volume for each label of a label image, it is compared with the decoded voxels times the voxel volume
  (since 1.5). All volumes off by one factor mean another voxel size, and the control fails; single labels that differ are named in a
  `WARNING`, because they can have been edited after the measurement. `morpho` makes the same comparison for its label image.
- **`export-compare`**: compares decoded objects with an export made inside Dragonfly by
  `macros/emproc/dragonfly_export_session.py`, object by object and voxel for voxel; where they differ it tests simple
  explanations (flips, intensity scaling) and names the one that fits. Every object that is not identical is printed
  with its diagnosis. The table is `reader_vs_export_<export_compare.tag>.csv` (`dragonfly_export` when no tag is given). Since 1.4.1 the files that a second run of the macro left as they were (manifest status
  `skipped (file exists)`) are compared too, and a TIFF that cannot be read is one row `different`. Since 1.5 the voxel size inside the TIFF is compared too. Since 1.4.1 the order of the axes and the proportions of the voxel are compared too, and a
  voxel size that differs by one factor on every axis gets a `WARNING`. Dragonfly can return objects that it creates
  when it loads a session and that are not stored in the session file (seen with Dragonfly 2027.1: a channel titled `volume_roi_channel <multi-ROI title>`); an exported
  object with no match in the session that the export marks as not representable is listed as
  `runtime-only (not compared)` and does not fail the step. Any other unmatched object, and any voxel difference,
  fails it. An object the macro failed to export (manifest status `ERROR`) is listed as
  `export failed (not compared)` with the macro's error, and while any exist the step is `NOT VERIFIED` (exit code 1).
  Without an export (no `export_manifest.csv`) the step is `NOT VERIFIED`. Files that `session-read` wrote
  (`session_read.export_titles`) are listed as `written by this reader (not compared)` since 1.4.1: comparing the reader with
  itself verifies nothing, and with no other file the step is `NOT VERIFIED`. Objects of the session without an exported file have the
  result `not in the export (not compared)` since 1.5; they do not change the exit code.
- **`morpho`**: voxel count, volume and number of connected components for every label of a chosen label image, for
  chosen regions, and per object where the number of objects is small. A surface area from marching cubes is included
  and is labelled as such: it is about 9 % too large for smooth surfaces and need not agree with other software (more so where the
  voxels are not cubes; the step then prints a `WARNING`). For small objects it is too small: see the table under "Limits". Areas
  can be compared only between objects of like size and shape. Since 1.4.1 the last five columns of `morphometrics.csv` are
  the voxel size that the volumes were computed with, the tag and the session file; since 1.5 `touches_border` stands before them (`True` for an object that reaches the first or last
  voxel of the image along an axis; it can go on outside, so leave it out of means or say how it was treated). A label without a stored name is measured with an
  empty `class_name`; regions that share a title are all measured, with the beginning of their identifier behind the
  title (up to 1.4.0 both were left out). The step fails
  (exit code 1) when a voxel set or (since 1.4.1) the grid (size, spacing, origin, directions) differs from the ROI in `compare_session`, a title in `class_roi_titles` is not
  found exactly once (listed in `morphometrics_comparison.csv`), or a configured `compare_session` does not exist. Since
  1.4.1 it also fails when an entry of `compare_roi_to_label` cannot be compared (`NOT COMPARED`), when only one of `compare_session` and
  `compare_roi_to_label` is given, and when no region begins with an entry of `object_roi_prefixes`.
- **`traced`**: for objects annotated on sparse slices and then interpolated. Direct evidence is the undo buffer of an
  object, which holds its state before the last edit; where none exists, a slice-shape detector is used and its calls
  are scored against the objects that do have direct evidence. Since 1.2.0 the step fails (exit code 1)
  when an entry of `traced.object_roi_prefixes` matches no named ROI of the session (1.1.0 wrote empty tables and
  exit code 0, so a mistyped prefix went unnoticed); single-slice multi-ROIs that cannot be placed on the full grid
  (empty, no z origin, or an origin off the grid) are counted and named on the console and in
  `traced_slices_detector_validation.csv` instead of being left out without a word. Since 1.4.1 this holds for a frame
  on a grid tilted against z too, and a session with images of different slices gets a `WARNING` that says which image the
  slice numbers belong to; so do objects whose slice numbers count from a cropped grid of their own, and label images of
  2 or 3 slices, which get no rows (since 1.5 the validation table names them). A slice inside an object that has an empty
  slice on one side only is now
  `uncertain` (earlier `yes`): it can be interpolated and its neighbour erased afterwards. Since 1.5 an undo buffer or a label image with gaps along z
  is direct evidence only when its slices stand alone (pieces of at most 2 slices on average), not when it consists of thick pieces.
- **`versions`**: lists the distinct saved versions of a session found under the source folders (same name and size, and
  since 1.5 the same index and end of the file = one version), where the copies are, and the container magic and format number in
  each header. A copy is a file, not a path: a file under two roots, or with a link to it, is one copy (since 1.5). The middle of the
  files is not read, so compare a checksum before you delete one.
  Since 1.4.1 a link to a folder outside the roots, which is not followed, and a session file that cannot be read are listed in
  `versions_errors.csv`, with a `WARNING`; the exit code does not change. Since 1.5 files that cannot be opened have a row each, with
  `UNREADABLE` in the column `magic`, and are never called copies of each other: their content was not compared. When no session file has `versions.name_contains` in
  its name, the step fails (exit code 1).
- **`mesh`**: measures a binary STL surface exported from Dragonfly (closed or not, enclosed volume, area, bounding box)
  and compares it with the decoded voxels of one label. Agreement confirms voxel count, voxel size and grid origin within
  the limits of the test: 5 % in volume, one voxel in the place of the lower corner, two voxels (or 1 %) in each side of the
  box. It does not test orientation (a mirrored volume has the same volume and box), nor which label the surface is from
  (another one of nearly the same volume and box agrees too). Since 1.4.1 the label may lie anywhere in the grid; before, the
  unit was tested against the box of the whole grid, so the step stopped unless the label reached every border. Since 1.4.1 a title that several multi-ROIs
  of the session have, and a name that several labels have, is refused (before, the first one was taken), and the
  comparison is judged: the step fails when the box or its place is outside these limits, or when the volume is neither
  within 5 % of that of the voxels nor within 5 % of that of their marching-cubes surface (a surface cuts the corners of each
  object off, which is more than 5 % for many small objects). A surface that was smoothed or thinned out can lose more, and
  fails. A surface with a gap, or with triangles turned against their neighbours, encloses no volume: the table then gives
  none and the step is `NOT VERIFIED` (exit code 1). So it is when the session stores no origin of the grid, and when a surface
  does not fit a grid that was turned or mirrored in Dragonfly: in which coordinates Dragonfly writes such a surface was not
  tested. The table of an earlier run is moved to `mesh/_superseded/` first.

## 4. Outputs

All outputs are CSV tables (and optional TIFF exports) under `<work_dir>/<step name with underscores>/`. Nothing is
written outside `work_dir`, and nothing into the repository. Give a `work_dir` of its own: a `work_dir` that is the folder of a session is accepted, and the
folders of the steps then lie beside that file. `<tag>` is `session.tag` or `--tag`, for `export-compare`
`export_compare.tag` (`dragonfly_export` when it is not given). With `--session` or
`--tag` the names of `session-index`, `export-compare`, `morpho`, `traced` and `mesh` end in `_<tag>` too (since 1.4.1).

| Step | Folder under `work_dir` | Files |
|---|---|---|
| `inventory` | `inventory/` | `inventory.csv`, `inventory_errors.csv`, `inventory_summary.csv` |
| `mrc` | `mrc/` | `mrc_headers.csv`, `mrc_skipped_not_mrc.csv`, with `crosscheck: true` also `mrc_crosscheck.csv` |
| `truez` | `truez/` | `z_interpolation_summary.csv`, `noise_vs_blend.csv`, `noise_regimes.csv` |
| `session-index` | `session_index/` | `session_index_classes.csv`, `session_index_objects.csv` |
| `session-read` | `session_read/` | `session_objects_<tag>.csv`, `reader_validation_<tag>.csv`, optional `export_<tag>/` (TIFF files and `export_manifest.csv`) |
| `export-compare` | `export_compare/` | `reader_vs_export_<tag>.csv` |
| `morpho` | `morpho/` | `morphometrics.csv`, `morphometrics_comparison.csv` |
| `traced` | `traced/` | `traced_slices.csv`, `traced_slices_summary.csv`, `traced_slices_detector_validation.csv` |
| `versions` | `versions/` | `session_history.csv`, `versions_errors.csv` |
| `mesh` | `mesh/` | `mesh_vs_voxels.csv` |

The folders of `session-index`, `session-read`, `export-compare`, `morpho`, `traced` and `mesh` also hold `session_tags.csv` (since
1.4.1, see section 2).

Every step folder also receives `improc_manifest.json`: each file the step wrote, with its size, SHA-256 and class
(`data` or `run-record`), the provenance record (tool, version, step, citation) and the run block (run id, start time,
a hash of the configuration); no paths outside the folder, no user or host name. A manifest that cannot be written
ends the run with exit code 1 (since 1.2.0); `python -m improc verify <work_dir>` checks the step folders later. No
vEmProc data output holds a time of the run or embeds the record, so two runs with the same configuration write the
same bytes into every file of class `data`, with or without `--identical-bytes` (the switch of every command line;
it changes only the run block of the manifest here); the `inventory` and `versions` tables list the modification
time of each source file, in local time. The
TIFF exports of `session-read` keep the export macro's description and do not carry the record (shown in the
manifest). See [`docs/PROVENANCE.md`](../../PROVENANCE.md).

`mrc` and `truez` read the table written by `inventory` (or the table named by their key `inventory_csv`). An empty
inventory gives empty tables; `mrc` is then `NOT VERIFIED` (exit code 1, since 1.5). The columns of every table are listed
in the header of the step's module (`emproc/vem/steps/<step>.py`); the tables of `session-read` have `tag` and `source_session` besides.

## 5. Limits

- The session reader handles image channels of 8 or 16 bits (unsigned) and of 32-bit floats, and single time points, in the
  containers `CAIFZ`, `ORSZ` and `ORSD`. An intensity scale (slope and offset) that the session gives an image is named in a `WARNING` and not applied.
- Agreement with Dragonfly has been tested on real sessions with one Dragonfly version (2027.1.0.2243, see
  `HANDOVER.md`): every stored object of one session was voxel-identical to Dragonfly's own export, and the voxel
  counts of 57 of 57 labels and regions equalled the counts Dragonfly reports. No export of another version was compared.
  Public sessions of 2022.1 to 2024.1 agree with other sources: published volumes, surfaces made by Dragonfly, and the files that their images
  were loaded from ([`SESSION_FORMAT.md`](SESSION_FORMAT.md)).
- The bias of the marching-cubes surface areas depends on the size of the object in voxels, and does not go away with finer voxels.
  Spheres at random places, against the exact area (means of up to 4,000 places, only spheres that hold at least one voxel, because no other is in
  a table; ± is the standard deviation of a single sphere):

  | Radius (voxels across the slice) | 1 | 1.5 | 2 | 3 | 5 | 10 | 20 | 40 |
  |---|---|---|---|---|---|---|---|---|
  | voxels 1 x 1 x 1 | −22 ± 18 % | −5 ± 9 % | +1 ± 4 % | +5 ± 2 % | +8 ± 1 % | +8 % | +9 % | +9 % |
  | voxels 1 x 1 x 2 | −33 ± 30 % | −13 ± 12 % | −2 ± 9 % | +6 ± 4 % | +10 ± 3 % | +12 % | +12 % | +12 % |
  | voxels 1 x 1 x 5 | +45 ± 63 % | +25 ± 46 % | +8 ± 38 % | +1 ± 13 % | +14 ± 6 % | +20 % | +21 % | +21 % |

  With voxels of 1 x 1 x 5, 64 % of the spheres with a radius of 1, 41 % with 1.5 and 24 % with 2 hold no voxel at all: such objects are lost between
  the slices, and those that are left get areas that are mostly too large.

  Boxes along the axes: −71 % for one voxel, −21 % for a side of 3 voxels, −12 % for 5, −6 % for 10, −3 % for 20. So a difference in area,
  or in a ratio of area to volume, between small and large objects can come from this alone. The step warns of objects with fewer than 113 voxels
  (a sphere with a radius of 3), and since 1.5 it counts there, and among the objects that the border cuts, those of classes above `max_objects` too.
- `z_first` and `z_last` of a region or label image that was cropped in Dragonfly count from its own first slice. Since 1.5 `session-read` and
  `morpho` name such objects; do not compare these numbers with the slices of the image.
- Marching-cubes surface areas (Lewiner case table) are biased upwards on smooth surfaces and need not equal
  Dragonfly's: on eight labels of one real session they were 0.03 % below to 2.2 % above Dragonfly's printed values
  (the classic case table reproduces the two largest of these differences), and one label was 18 % above because
  Dragonfly's printed value was for the label minus an enclosed label. Volumes agree exactly.
- Memory: `session-read`, `morpho` and `traced` hold whole label images in memory. On a real session whose label
  images have about 0.66 billion voxels the process peaked at about 14.3 GiB; a workstation with 16 GB was at its limit.
  Since 1.5 the steps need less: `session-read` peaks at 8.5 GiB, not 12.0, on a public session with an image of 0.98 billion voxels of 16 bits.
- Denoising, registration, segmentation and evaluation steps are not part of this version (`HANDOVER.md`).

Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
