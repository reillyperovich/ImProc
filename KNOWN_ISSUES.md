# Known issues in ImProc 1.1.0

This file lists what is known not to work as documented, or not to be checked yet, in this release. Each entry
states what happens, what the user sees, and what to do until it is fixed. Entries leave this file when a
release fixes them; the fix is then recorded in [CHANGELOG.md](CHANGELOG.md). The numbers of the other entries do
not change, so that a number quoted elsewhere keeps pointing at the same issue.

Report a problem that is not listed here at <https://github.com/reillyperovich/ImProc/issues>.

Fixed in 1.1.0 and no longer listed: entry 4 (two metadata checks of `convert` did not decide the result). Entry
12 is rewritten: a pixel size that disagrees with the stored field width is no longer passed on.

## LmProc (light microscopy)

### 1. Leica LAS X tile scans: tiles 2 to N have no channel metadata

- What happens: LAS X stores a tile scan as one image with a tile dimension. Bio-Formats lists it as N series
  that share one name. `catalog` matches the k-th series of a name to the k-th LAS X image of that name, so every
  tile after the first finds no match.
- What the user sees: for those series, channel role `UNKNOWN` with rule `no-name;lif-xml-mismatch(...)` in
  `channel_table.csv`; no detector, dye, display colour or LIF identifier; grey PNGs labelled `unnamed`. These
  series also take no part in the LIF duplicate detection, which needs the LIF identifier.
- Pixel data: not affected. Each tile is converted and verified plane by plane (SHA-256) like any other series.
- Until fixed: read channel identity for tiles 2 to N from the first tile of the same scan. Treat each tile as a
  separate image; ImProc does not stitch tiles.

### 2. Leica LAS X image names with leading or trailing spaces are not matched

- What happens: LAS X keeps a trailing space in an image name (for example `R1` followed by a space);
  Bio-Formats reports the name without it. The name comparisons in `catalog` (channel metadata) and in
  `analyse` (spectral detection windows, FLIM data) are exact.
- What the user sees: as in issue 1 for every series of such an image, including the first tile. For FLIM, the
  acquisition is treated as having no FLIM data: no lifetime output and no row in `analysis_skipped.csv`.
- Until fixed: rename the image in LAS X before export (no leading or trailing space), or check
  `channel_table.csv` for `UNKNOWN` roles after `catalog` and before `convert`.

### 3. Files directly in the source folder are filed under `root`

- What happens: a vendor file that lies directly in a configured source folder, not in a session subfolder, has
  an empty session name. The description part of the output folder name is then `root`.
- What the user sees: unrelated experiments acquired on one day share one output folder name. File names inside
  it stay distinct (output names that would collide get a distinguishing suffix; see the changelog).
- Until fixed: put each session's files in a subfolder of the source folder, named for the session.

### 5. The scale bar may use the vendor pixel size where the OME-XML holds another value

- What happens: the pixel size stored for rendering is the value parsed from the vendor metadata when there is
  one, otherwise the Bio-Formats value. The OME-XML keeps the Bio-Formats value whenever Bio-Formats gives one.
  The PNG footer names the value as the OME pixel size.
- What the user sees: nothing, unless the two readers disagree for a file. The two values are not compared by
  the pipeline, so a disagreement is not reported.
- Until fixed: `scale_bars.csv` lists the pixel size used for each bar; compare it with
  `checks.physical_size_x_um` in `conversion.json` where a scale bar is used for measurement.

### 6. `analysis.combined_dir` and output folders inside a source folder are not refused

- What happens: `analysis.combined_dir` is meant to be a folder name; an absolute path or a path with `..` is
  accepted and is not checked against the repository. An output folder inside a source folder is accepted;
  `catalog` skips the output folder when it walks the sources. (SEmProc refuses this layout.)
- Until fixed: give `combined_dir` a plain folder name, and keep output folders outside every source folder.

### 7. Display details of Leica LAS X channels

- Detection band limits are printed as LAS X stores them (for example `600.000001`-`649.999999` nm), not rounded.
- The dye shown for a channel is the LAS X dye preset of the detector setting, which is not necessarily the
  stain in the sample. Check the stain against the laboratory record before using the label in a figure.
- Every series of a `.lif` carries the file-level LAS X metadata in its OME-XML. For a tile scan of many small
  tiles this is most of each OME-TIFF's size and of the conversion time.

### 8. Author field of figures

- The PNG and PDF figures written by `analyse` (intensity, spectral, FLIM and the combined PDF) carry the name
  and ORCID of the tool's author in the metadata field `Author`, as `docs/lmproc/ANALYSIS_METHODS.md` describes.
  The field credits the software; it does not name the person who acquired or analysed the data. Set the author
  of a publication figure in the software used for the final layout.

### 9. `lmproc.qc intensity-report` reads four tables without checking their content

- `thresholds_ratio.csv`, `per_image_channel_ratios.csv`, `sensitivity.csv` and `reference_leave_one_out.csv`
  are read by `intensity-report`, but no consistency check is made on them. The checks cover the flag,
  metrics and mask tables and the comparison with the lmproc statistics.

## vEmProc (volume EM)

### 10. `session-read`: layout controls are reported, not enforced

- What happens: a failed check of kind `hard` ends `session-read` with exit code 1. The layout controls (kind
  `control`: the comparisons with x and y swapped, described in `docs/emproc/vem/SESSION_FORMAT.md`, section 4)
  are written to `reader_validation_<tag>.csv` and counted in the printed summary; a failed control does not
  change the exit code.
- Until fixed: read the `control` rows of `reader_validation_<tag>.csv` for every session; `export-compare`
  against a Dragonfly export is the independent check of the array layout.

### 11. An output folder inside a source folder is not refused

- As LmProc issue 6. Keep `work_dir` outside `inventory.roots` and `versions.roots`.

## SEmProc (2D SEM)

### 12. A pixel size is cross-checked only where a field width is stored

- What happens: the pixel size of a micrograph is compared with its stored field width. Since 1.1.0 a
  disagreement above 0.5 % is no longer passed on: by default the micrograph is treated as uncalibrated, gets
  no scale bar, and the run ends with exit code 1 (`catalog.on_calibration_mismatch`, see
  [docs/emproc/sem/WORKFLOW.md](docs/emproc/sem/WORKFLOW.md)). A micrograph that stores no field width
  cannot be compared; its row reads `calibration_check = not_checked` and its pixel size is used as stored.
- Zeiss SmartSEM: when the key `ap_image_pixel_size` is absent, `ap_pixel_size` is used, which SmartSEM defines
  for a 1024-pixel raster; on other frame widths the value is wrong by columns/1024, and the cross-check then
  reports `mismatch`. The catalogue column `pixel_size_source_key` names the key used.
- Until fixed: for micrographs that read `not_checked`, check the pixel size against the data bar before
  measuring. The settings `field_width` and `pixel_size` apply to every mismatching micrograph of a run; check
  one micrograph per session against its data bar before choosing either.

## All arms

### 13. A manifest that cannot be written does not change the exit code

- If `improc_manifest.json` cannot be written (for example a read-only output folder), the reason is printed on
  the error stream and logged; the exit code of the run is that of the processing steps.

### 14. `lmproc.qc` writes no run manifest

- The QC steps embed the provenance record in their PNG and PDF outputs but do not write `improc_manifest.json`.

### 15. Lock files and environment files

- `environment-*.lock.txt` record the environments in which the suites were run during development. They are
  records, not inputs. `environment-lmproc.yml` pins `requests` as a conda package, while the lock file records
  it as installed by pip (same version); the release was tested in environments newly created from the `.yml`
  files.

### 17. vEmProc and SEmProc outputs carry no embedded provenance record

- The record is in `improc_manifest.json` only; it is embedded in the PNG, OME-TIFF and PDF outputs of LmProc
  and `lmproc.qc`. See [docs/PROVENANCE.md](docs/PROVENANCE.md).

### 18. Bio-Formats command-line tools on Windows

- The conda package `bftools` installs only the POSIX script `showinf` on Windows. The optional SEmProc
  cross-read needs the wrapper described in `docs/emproc/sem/WORKFLOW.md` ("EMPROC_SEM_SHOWINF").

## Limits of the checks done for this release

- What the two read-backs of `convert` compare: every plane (SHA-256), the plane count, shape, pixel type,
  channel names and pixel sizes. Other content of the OME-TIFF (the rest of the OME-XML text, bytes of the
  TIFF structure that no reader interprets) is not compared by the read-backs. A change there after the run is
  found by re-hashing the file against the run manifest (`improc.provenance.verify_manifest`), which covers
  every byte.
- A pixel size given in a unit without a fixed length (`pixel`, `reference frame`) is recorded and not compared.
- The unit tests use synthetic inputs. Validation on vendor files was done outside this repository, on the
  instruments and software versions listed in [docs/INSTRUMENTS.md](docs/INSTRUMENTS.md); other instrument
  models, software versions and acquisition modes are untested.
- The review of failure reporting before release read every command-line entry point and step for cases where a
  failure could end with exit code 0. These modules were read for that purpose but not line by line:
  `lmproc/flim.py`, `lmproc/spectral.py`, `lmproc/csmip.py`, `lmproc/dedupe.py`, `lmproc/constructs.py`,
  `lmproc/qc/references.py`, `lmproc/qc/averages_summary.py`, most of `lmproc/qc/lifetime.py`,
  `emproc/vem/caifz.py`, the vEmProc `traced` step and the SEmProc readers.
