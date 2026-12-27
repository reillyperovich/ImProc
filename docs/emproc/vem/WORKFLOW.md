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
| Sources are never modified | Source files are opened read-only; every output is written under `work_dir`, which is refused inside the repository and inside a source folder |
| A truncated or half-copied volume is not analysed | `mrc` compares the size promised by the header with the size on disk; a truncated volume or an unreadable header makes `mrc` fail (exit code 1) |
| A volume is read in its own byte order and voxel mode, or refused | `mrc` takes the byte order from the machine stamp (bytes 212 to 215) and reads big-endian files as big-endian; a volume whose byte order cannot be found, or whose voxel mode is not read (modes read: 0, 1, 2, 6), makes `mrc` fail (exit code 1) with a line naming the reason. Since 1.2.0; 1.1.0 read every header as little-endian |
| A session is decoded completely or not at all | `session-read` walks every record to the last byte of the file and checks every run table against the totals stored in the file; any failure is reported and gives a non-zero exit code |
| The voxel layout is tested, not assumed | Layout controls with swapped axes are run on every session and written to the validation table (see `SESSION_FORMAT.md`, section 4). With `session_read.controls: enforce` (the default since 1.2.0) a failed control ends `session-read` with exit code 1; with `report` it is written to that table and the exit code is not changed, as in 1.1.0: then read the `control` rows |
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
| Unknown section or key, missing required key, wrong type, or a `<placeholder>` left from the template | Reported before the first step starts; exit code 2 |
| `work_dir` lies inside the repository | Refused; exit code 2 (results must not be committable) |
| `work_dir` lies inside (or is) a folder of `inventory.roots` or `versions.roots` | Refused; exit code 2, nothing written (outputs are never written into a source folder) |
| A step fails or reports a failed hard check | The failure is printed, the remaining steps still run; exit code 1 |
| A checking step had nothing to compare (`export-compare` without an export) | Shown as `NOT VERIFIED` in the summary; exit code 1. A check that compared nothing is never reported as a success |
| A run manifest (`improc_manifest.json`) cannot be written into a step folder | The reason is printed; exit code 1 (since 1.2.0) |
| Every step that ran succeeded (steps skipped under `--steps all` do not count) and at least one step ran | Exit code 0 |

`--session <file>` and `--tag <name>` replace `session.path` and `session.tag` for one run, so the same configuration
can be used on several saved versions of a session. After each step the elapsed time and the peak memory of the process
are printed (measured values).

## 3. Steps

### Acquisition files

- **`inventory`**: walks the source folders; one row per readable file (folder, name, size, modification time), one row
  per folder or file that could not be read, and a flag for copies that share name and size. Unreadable folders are
  recorded, never silently skipped, and a root, folder or file that cannot be read makes the step fail (exit code 1):
  the inventory is then incomplete.
- **`mrc`**: reads the fixed header of every MRC volume listed by `inventory`: dimensions, mode, voxel size, and whether
  the file is complete. Files named `.mrc` are always read. Files named `.map` or `.mrcs` are read when their header
  carries the `MAP ` stamp of MRC2014 (since 1.1.0; earlier versions left them out); one without the stamp is another format
  that shares the extension, is listed in `mrc_skipped_not_mrc.csv` and is not a failure. Volumes written by the acquisition software hold unsigned 8-bit data under mode 0, have a blank
  map stamp, and carry placeholder minimum, maximum and mean values; statistics must be computed from the voxels.
  Since 1.2.0 the byte order comes from the machine stamp; where the stamp is blank or not recognised the
  header is tried in both orders, and `byte_order_source` says how the order was found. Volumes of modes 0, 1, 2 and 6
  are read; any other mode makes the step fail with a line naming the file and its mode. With `mrc.crosscheck: true`
  every complete volume of a mode that is read is opened again with the independent library `mrcfile` and the header
  fields and a SHA-256 of the voxel values are compared (`mrc_crosscheck.csv`); a difference fails the step. `mrcfile`
  is not in the environment files: where it is not installed the cross-check is recorded as `not run` and does not
  change the exit code. It reads the same header, so it shows that the header was read right, not that the voxel size in
  it is right.
  An MRC header holds its voxel size once: `mrc` lists what the file says and nothing in the file can confirm it. Since
  1.4.1 the column `voxel_size_note` and a `WARNING` name the headers whose size is no size: a cell or grid sampling of
  zero, below zero or not a number (the size is then empty, earlier 0.0), 1 Angstrom on every axis (written by programs
  that do not know the size), a size outside 0.01 nm to 0.1 mm, an image stack (its Z value is no distance), and axes
  stored in another order. The exit code does not change.
- **`truez`**: a stack resampled onto a regular depth grid is not the raw data: each resampled slice is a weighted blend
  of two physical slices, and the weights are stored in a sidecar file. The step reports physical and resampled slice
  spacing, then measures the noise of every resampled slice inside the region that is valid in all slices and tests the
  prediction that blending scales the noise by `sqrt(w^2 + (1-w)^2)` (w = weight of the first slice). Where the
  prediction holds, noise is slice-dependent and shared between neighbouring slices, which matters for denoising
  (see `DENOISING_EVALUATION.md`). The spacing table lists every sidecar found by `inventory` and the configured
  `truez.interpolation_xml`; identical copies are counted once, so the table is not empty when a sidecar is configured.
  A sidecar names only the physical slices that a virtual slice needs. Since 1.4.1 `physical_dz_nm_*` count a distance only
  where the two slices are neighbours (one virtual slice blends them, or their slice numbers follow each other), and
  `n_physical_dz_left_out` says how many do not. Before, median, `p95` and `max` could be several times too large when the
  virtual spacing was about twice the milled one or more. Wide steps are named more often than narrow ones, so with irregular
  milling and a coarse virtual spacing the median is still an upper estimate.
  Since 1.4.1 the step fails when the slice spacing of the MRC header and of the sidecar differ by more than 1 %.
  If more than 1 % of the pixels inside the valid region are zero in any slice (zero padding left in the crop), the
  noise values are biased and the step fails (exit code 1) after writing its tables.

### Segmentation session

An object of a session holds its voxel size twice, in its box and in the matrix from voxel to position. Since 1.4.1 every
step that decodes objects compares the two: `session-read`, `morpho` and `mesh` print how many are confirmed, an object
with one value only is named in a `WARNING`. An object whose two values differ, whose grid is sheared, or that holds
no size above zero is named too and cannot be used: `session-read` and `traced` leave it out and end with exit code 1,
the other steps stop when they need it. Agreement shows that the file is consistent; it cannot show that the
images were loaded into Dragonfly with the right voxel size.

A region (ROI) on a grid of more than 2^32 voxels (2048 x 2048 from 1025 slices on) can have a second record with the
runs above that limit. Versions up to 1.4.0 left it out, so voxel count, volume and slice range of such a region were
too small; 1.4.1 reads both, and names the regions on such grids that have one record. A label image (multi-ROI) on such
a grid is refused where it stores its run limits a second time, because the layout of these records is not known.

- **`session-index`**: reads only the XML index of a session: object classes, titles, grid size and spacing. Sessions in
  the older `ORSZ` container (written by Dragonfly versions before the `CAIFZ` container) are not read: the step stops
  with one line that names the format, and `versions` lists which saved sessions use which container.
  Titled objects without a usable voxel size or box are named in a `WARNING` and are not in the table.
- **`session-read`**: decodes image channels, regions and label images; writes an object catalogue (one row per object and
  label: voxels, runs, slice range) and a validation table (hard checks and layout controls). A failed record walk or
  hard check is written to the validation table and gives exit code 1. A failed layout control gives exit code 1 under
  `session_read.controls: enforce` (the default since 1.2.0) and is reported only under `report` (the
  behaviour of 1.1.0). With `session_read.export_titles` set, the
  named objects are also written as TIFF to `<work_dir>/session_read/export_<tag>/`, in the layout used by the
  Dragonfly export macro.
- **`export-compare`**: compares decoded objects with an export made inside Dragonfly by
  `macros/emproc/dragonfly_export_session.py`, object by object and voxel for voxel; where they differ it tests simple
  explanations (flips, intensity scaling) and names the one that fits. Every object that is not identical is printed
  with its diagnosis. Since 1.4.1 the order of the axes and the proportions of the voxel are compared too, and a
  voxel size that differs by one factor on every axis gets a `WARNING`. Dragonfly can return objects that it creates
  when it loads a session and that are not stored in the session file (seen with Dragonfly 2027.1: a channel titled `volume_roi_channel <multi-ROI title>`); an exported
  object with no match in the session that the export marks as not representable is listed as
  `runtime-only (not compared)` and does not fail the step. Any other unmatched object, and any voxel difference,
  fails it. An object the macro failed to export (manifest status `ERROR`) is listed as
  `export failed (not compared)` with the macro's error, and while any exist the step is `NOT VERIFIED` (exit code 1).
  Without an export (no `export_manifest.csv`) the step is `NOT VERIFIED`.
- **`morpho`**: voxel count, volume and number of connected components for every label of a chosen label image, for
  chosen regions, and per object where the number of objects is small. A surface area from marching cubes is included
  and is labelled as such: it overestimates smooth surfaces and need not agree with other software (more so where the
  voxels are not cubes; the step then prints a `WARNING`). Since 1.4.1 the last three columns of `morphometrics.csv` are
  the voxel size that the volumes were computed with. The step fails
  (exit code 1) when a voxel set or (since 1.4.1) the grid (size, spacing, origin, directions) differs from the ROI in `compare_session`, a title in `class_roi_titles` is not
  found exactly once (listed in `morphometrics_comparison.csv`), or a configured `compare_session` does not exist.
- **`traced`**: for objects annotated on sparse slices and then interpolated. Direct evidence is the undo buffer of an
  object, which holds its state before the last edit; where none exists, a slice-shape detector is used and its calls
  are scored against the objects that do have direct evidence. Since 1.2.0 the step fails (exit code 1)
  when an entry of `traced.object_roi_prefixes` matches no named ROI of the session (1.1.0 wrote empty tables and
  exit code 0, so a mistyped prefix went unnoticed); single-slice multi-ROIs that cannot be placed on the full grid
  (empty, no z origin, or an origin off the grid) are counted and named on the console and in
  `traced_slices_detector_validation.csv` instead of being left out without a word. Since 1.4.1 this holds for a frame
  on a grid tilted against z too, and a session with images of different slices gets a `WARNING` that says which image the
  slice numbers belong to; so do objects whose slice numbers count from a cropped grid of their own, and label images of
  2 or 3 slices, which are in no table.
- **`versions`**: lists the distinct saved versions of a session found under the source folders (same name and size = one
  version), where the copies are, and the container magic and format number in each header.
- **`mesh`**: measures a binary STL surface exported from Dragonfly (closed or not, enclosed volume, area, bounding box)
  and compares it with the decoded voxels of one label. Agreement confirms voxel count, voxel size and grid origin. It
  does not test orientation: a mirrored volume has the same volume and box. Since 1.4.1 a title that several multi-ROIs
  of the session have is refused (before, the first one was taken).

## 4. Outputs

All outputs are CSV tables (and optional TIFF exports) under `<work_dir>/<step name with underscores>/`. Nothing is
written next to the sources and nothing is written into the repository. `<tag>` is `session.tag` or `--tag`.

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

`mrc` and `truez` read the table written by `inventory` (or the table named by their key `inventory_csv`). Empty inputs
give empty tables, not an error. The columns of every table are listed in the header of the step's
module (`emproc/vem/steps/<step>.py`).

## 5. Limits

- The session reader handles unsigned 8-bit image channels, axis-aligned objects and single time points, in the
  `CAIFZ` container only.
- Agreement with Dragonfly has been tested on real sessions with one Dragonfly version (2027.1.0.2243, see
  `HANDOVER.md`): every stored object of one session was voxel-identical to Dragonfly's own export, and the voxel
  counts of 57 of 57 labels and regions equalled the counts Dragonfly reports. Other versions are untested.
- Marching-cubes surface areas (Lewiner case table) are biased upwards on smooth surfaces and need not equal
  Dragonfly's: on eight labels of one real session they were 0.03 % below to 2.2 % above Dragonfly's printed values
  (the classic case table reproduces the two largest of these differences), and one label was 18 % above because
  Dragonfly's printed value was for the label minus an enclosed label. Volumes agree exactly.
- Memory: `session-read`, `morpho` and `traced` hold whole label images in memory. On a real session whose label
  images have about 0.66 billion voxels the process peaked at about 14.3 GiB; a workstation with 16 GB is at its limit.
- Denoising, registration, segmentation and evaluation steps are not part of this version (`HANDOVER.md`).

Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
