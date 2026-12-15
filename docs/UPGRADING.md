# Upgrading from 1.1.0

This page is for anyone who ran ImProc 1.1.0 and moves to the next release (planned as 1.2.0; until it is
released, the section "Unreleased" of [CHANGELOG.md](../CHANGELOG.md)). It lists every change after 1.1.0 that
alters the result, the exit code or an output name of a run that worked before, each with what you see and what
to do. Additions that leave an existing run as it was (new steps, new tools, new optional settings) are in the
changelog only. What is still open is in [KNOWN_ISSUES.md](../KNOWN_ISSUES.md).

No setting of 1.1.0 was removed or renamed, and every new setting has a default, so a configuration file of
1.1.0 is accepted as it is, unless it places an output folder inside a source folder (entry 5). The defaults are
stricter than 1.1.0 in three places (a pixel-size mismatch, the second decode of `.lif` and `.nd2` sources and the
`session-read` controls); each section below names the setting that restores the earlier behaviour where one
exists.

A safe way to upgrade: run the new version on a source you processed with 1.1.0, into a new output folder, and
compare the two folders with the entries below in hand.

## At a glance

| # | Arm | Change | Exit code | Output names | Result |
|---|---|---|---|---|---|
| 1 | all | [Run identifier and time in the embedded record; identical bytes on request](#1-the-embedded-record) | 2 for an unknown switch value | some columns and stamps removed | record keys reordered, new schema name |
| 2 | all | [A run manifest that cannot be written ends the run with exit code 1](#2-a-manifest-that-cannot-be-written) | 0 → 1 | | |
| 3 | all | [The run manifest: `run` block and file classes](#3-the-run-manifest) | | | manifest layout |
| 4 | LmProc | [Output folder names for files directly in a source folder](#4-files-directly-in-a-source-folder) | | changed | |
| 5 | LmProc, vEmProc | [Output folders inside a source folder refused](#5-output-folders-inside-a-source-folder) | 0 → 2 | | |
| 6 | LmProc | [A pixel-size mismatch refused by default](#6-a-pixel-size-mismatch-is-refused) | 0 → 1 | `.FAILED.ome.tif` | |
| 7 | LmProc | [Second decode of `.lif` and `.nd2` sources on by default](#7-the-second-decode-of-lif-and-nd2-sources) | 0 → 1 on a disagreement | | longer run (TODO) |
| 8 | LmProc | [The read-back covers the whole OME-XML](#8-the-read-back-covers-the-whole-ome-xml) | 0 → 1 on a difference | | |
| 9 | LmProc | [One pixel size for the scale bar and the OME-XML](#9-one-pixel-size-for-the-scale-bar-and-the-ome-xml) | | | two corner cases |
| 10 | LmProc | [Tile scans, image names, missing images](#10-tile-scans-image-names-and-missing-images) | | | channel metadata, analysis tracks |
| 11 | LmProc | [`lmproc.qc` and `lmproc.tools.crosscheck_lif`](#11-lmprocqc-and-lmproctoolscrosscheck_lif) | 0 → 1 in named cases | one column removed | |
| 12 | vEmProc | [`session-read` controls enforced](#12-session-read-controls-are-enforced) | 0 → 1 | | |
| 13 | vEmProc | [MRC byte order, voxel modes, `traced`, `.caifz` labels](#13-mrc-files-traced-and-caifz-labels) | 0 → 1 in named cases | | big-endian files read correctly |
| 14 | SEmProc | [SmartSEM pixel size scaled where `ap_image_pixel_size` is absent](#14-the-smartsem-pixel-size-is-scaled) | 1 → 0 for some runs | | pixel size and scale bar |
| 15 | SEmProc | [Unreadable source files named; records embedded](#15-unreadable-source-files-and-embedded-records) | | new kinds in the catalogue | |
| 16 | SEmProc | [The valid-region PNG keeps the stored grey levels](#16-the-valid-region-png-keeps-the-stored-grey-levels) | | one column added | PNG brightness, contrast and bit depth |

## All arms

### 1. The embedded record

**What changed.** The record that ImProc embeds in its PNG, OME-TIFF and PDF outputs carries the run identifier,
the install identifier, the start time of the run and the hash of the settings (`run_id`, `install_id`,
`created_utc`, `config_sha256`) by default, as in 1.1.0. Its schema name is now `improc-provenance/2`
(1.1.0: `improc-provenance/1`); these four keys now come at the end of the record instead of after `step`, and a
conversion adds `conversion_id` (SHA-256 of the source files' SHA-256, the series and the version) before them.
The OME `UUID` of an LmProc OME-TIFF is name-based (UUID version 5 of the `conversion_id`) instead of random.
A switch, off by default, leaves the four run keys out, so that two runs of one version on the same source with
the same settings write the same bytes into every data file: the option `--identical-bytes`, which every command
line of the toolkit takes (where a command embeds nothing, it changes nothing), or the environment variable
`IMPROC_IDENTICAL_BYTES=1`, which worker processes inherit. `0`, empty or unset leaves the switch off; any other
value ends the run with exit code 2 before anything starts. The manifest's `run` block says whether the switch was
on (`identical_bytes`).

Some columns and stamps that changed from run to run are no longer written, with or without the switch:

| Output | Removed |
|---|---|
| `lmproc.qc`: `per_image_mask.csv` | column `seconds` (run times per item are in `intensity_metrics_log.csv`) |
| `lmproc.qc`: `verification_summary.json` | `created_utc` and `seconds` |
| `lmproc.qc`: `flag_counts.json` | `created_utc` |
| `lmproc.qc`: `INTENSITY_METHODS.md`, CSV tables of `flim-flags` | the time (and, in the first, the run time) |
| LmProc OME-TIFF, annotation `lmproc/provenance` | `converted_utc` (still in `<name>.conversion.json`) |
| PDFs of every arm | the creation date, unless `SOURCE_DATE_EPOCH` is set |
| LmProc analysis and FLIM figure side files | `created_utc` |
| LmProc `combine` cover page | the time of combining |

The start time of the run is in the `run` block of `improc_manifest.json`.

**What you see.** A reader that looks up the record by key name finds every key it found in 1.1.0, and
`conversion_id` besides. The readers in `improc.provenance` read records of both schemas.
`python -m lmproc.qc references` still writes the time into five of its outputs (known issue 19).

**What to do.** A script that checks the schema text, or relies on the order of the keys, has to accept
`improc-provenance/2`. A script that reads one of the removed columns or stamps reads the start time from the
manifest's `run` block, and run times per item from `intensity_metrics_log.csv`. To compare two runs byte for byte, run both with `--identical-bytes`. Details:
[PROVENANCE.md](PROVENANCE.md).

### 2. A manifest that cannot be written

**What changed.** When `improc_manifest.json` cannot be written (a full disk, a folder without write
permission), the run ends with exit code 1 in every arm (LmProc, its step `verify` included, `lmproc.qc`,
vEmProc, SEmProc), also when every step succeeded. 1.1.0 printed the reason and ended with the exit code of the
steps (known issue 13).

**What you see.** Exit code 1 and a line on the error stream naming the folder whose manifest could not be
written, with the reason.

**What to do.** Make the output folder writable and run again. A scheduler or script that treated exit code 0 as
"outputs complete" now catches this case; nothing else changes.

### 3. The run manifest

**What changed.** `improc_manifest.json` has the schema `improc-manifest/2`: the run keys are in a new block
`run` (with whether the switch of entry 1 was on), and every file entry has a `class`, `data` or `run-record`
(a log, a file with a clock time or the command line). `improc.provenance.verify_manifest` no longer
reports a changed `run-record` file (such as `run.log`, which a later run in
the same folder appends to) as a problem; a missing file of any class still is. `python -m lmproc.qc <step>`
now writes a manifest into each folder it writes into (known issue 14).

**What you see.** New keys in the manifest; fewer problems reported for folders in which a later run appended
to a log; a manifest file in the folders of `lmproc.qc`.

**What to do.** A script that reads `run_id` or `created_utc` from the manifest's `record` reads them from `run`.
Nothing else.

## LmProc

### 4. Files directly in a source folder

**What changed.** A file that lies directly in a folder of `sources` (not in a session folder) is its own
session: its output folder is named after the file's stem, and column `name_session_rule` of the catalogue reads
`own-file`. In 1.1.0 every such file went to one output folder named `root` (known issue 3).

**What you see.** For these files, new output folder names, and one row per file in `sessions.csv` in place of
the row with an empty session. Files in session folders keep their names.

**What to do.** A run into an existing output folder converts these files again under the new names; the outputs
under `root` stay where they are. Move or archive the old `root` folder, and update any script or figure that
reads from it.

### 5. Output folders inside a source folder

**What changed.** LmProc refuses `work_dir`, `output_root`, `config_dir` or `analysis.output_root` inside (or
equal to) a folder of `sources`; vEmProc refuses a `work_dir` inside (or equal to) a folder of `inventory.roots`
or `versions.roots`. SEmProc already did (known issues 6 and 11). LmProc also refuses an
`analysis.combined_dir` that is not a plain folder name (a path separator, a drive, an absolute path, `.` or
`..`).

**What you see.** Exit code 2 and a line naming the setting, before anything is written. A layout that worked in
1.1.0 because `catalog` skipped the output folder is now refused.

**What to do.** Move the output folder out of the source folder and set the new path in the configuration. Give
`analysis.combined_dir` a plain name.

### 6. A pixel-size mismatch is refused

**What changed.** For every series of a Leica `.lif` or cellSens `.vsi` file, `convert` compares
the X and Y pixel size that Bio-Formats gives with the value the catalogue reads from the vendor metadata
(relative tolerance 1e-9 for both formats; [WORKFLOW.md](lmproc/WORKFLOW.md), section 3.2, step 3 (f)). With the
default `convert.on_pixel_size_mismatch: refuse`, a series whose two values differ is converted and its pixels
verified, but the result is not verified.

**What you see.** `<base>.FAILED.ome.tif`, exit code 1, and in `conversion.json` the block
`verification.pixel_size_check` with both values and their difference; new columns in `conversion_log.csv`.
FLIM-analysis images of class `lasx_derived` (phasor plot, pattern-matching scatter plot, phasor mask) differ by a
factor of 10 to 1,000 and are refused when `lasx_derived.convert: true`; they are not converted by default. A
catalogue written by 1.1.0 holds no vendor value, so its series read `not_checked` until `catalog` runs again.

**What to do.** Look at both values in `conversion.json`. If you know which one holds, set
`convert.on_pixel_size_mismatch: ome` (the Bio-Formats value stays in the OME-XML and the scale bar) or
`vendor` (the vendor value is written into the OME-XML and used for the scale bar); with either, a difference
no longer refuses the series. Run
`catalog` again for a work folder catalogued by 1.1.0.

### 7. The second decode of `.lif` and `.nd2` sources

**What changed.** For every `.lif` series, `convert` decodes each plane a second time with liffile, a decoder
written separately from Bio-Formats, and compares it with the Bio-Formats plane by SHA-256, data type and sizes.
Since 1.2.0 it does the same for every `.nd2` series with the nd2 package (a new dependency, pinned in
`environment-lmproc.yml`). The setting `second_decoder.enabled` is `true` by default.

**What you see.** A new block `verification.second_decoder` in `conversion.json` (`identical`, `MISMATCH` or
`not compared` with the reason). Where the two decoders disagree: `<base>.FAILED.ome.tif` and exit code 1. Images
liffile does not give as the same planes (FLIM histograms, a dimension such as M, the tiles of a tile scan) are
`not compared`, which neither passes nor fails; for `.nd2`, so are series that nd2 does not cut as Bio-Formats
does (other sizes, loops other than T, position and Z, several RGB channels in one file, another data type).
A `.nd2` file that 1.1.0 converted and verified can now fail where Bio-Formats 8.0.0 decodes it differently from
nd2 (known issue 25: 8-bit and 32-bit multichannel files, RGB included). Every `.lif` and `.nd2` series is read
once more from disk, so `convert` takes longer on those sources. TODO: the cost in time has not been measured; it
is to be stated here once it is.

**What to do.** Nothing, for a run that passes. A `MISMATCH` names the planes and both digests: keep the file and
report it. `second_decoder.enabled: false` switches the second decode off (each record says so), for example
when the time matters more than the check.

### 8. The read-back covers the whole OME-XML

**What changed.** After writing, `convert` reads the OME-XML block back from disk byte for byte
(`verification.ome_xml_write_check`); both read-backs compare the dimension order, the significant bits, the
time increment and the units of the physical sizes and of the time increment with the source
(`checks.pixel_facts`); the Bio-Formats read-back counts the image file directories (`checks.ifd_count`); the
tifffile read-back checks the number of channel names (`checks.channel_count`).

**What you see.** A conversion whose written file differs from its source in one of these facts fails
(`<base>.FAILED.ome.tif`, exit code 1); in 1.1.0 it passed. A fact a reader does not expose is recorded as not
compared. Conversions that passed in 1.1.0 and are written correctly pass unchanged.

**What to do.** Read the failed check in `conversion.json`; keep the file and report it.

### 9. One pixel size for the scale bar and the OME-XML

**What changed.** The scale bar takes its pixel size from the value written into the OME-XML (known issue 5).
Two cases change: (1) when Bio-Formats gives a Y and no X pixel size and the vendor metadata give both, the
anisotropy note of the bar uses the Bio-Formats Y; (2) when Bio-Formats gives a pixel size in a unit without a
length (for example `pixel`) and the vendor metadata give one, no scale bar is drawn from the vendor value (1.1.0
drew one), and the conversion no longer fails on that value (1.1.0 expected it on read-back although it was never
written).

**What you see.** In these two cases, another bar or none; everywhere, new records of where the value came from
(`physical_size_written` in `conversion.json`, `physical_size_x_source` in `scale_bars.csv`, PNG text
`PixelSize_source`). PNGs rendered from a projection written by 1.1.0 say `not recorded`.

**What to do.** Nothing, unless you used a bar from case (2): such an image now has no bar, and
`scale_bar_missing.csv` gives the reason. Running `convert` again records the source of each value.

### 10. Tile scans, image names and missing images

**What changed.** (a) Tiles 2 to N of a LAS X tile scan now take the channel descriptions of tile 1 where the
channel counts are equal (channel rule `lif-tile(...)`); `catalog_series.csv` gains `lif_entry` and `lif_tile`
(known issue 1; checked on synthetic tile scans only). (b) `catalog`, the spectral detection windows and the
lifetime track find an image with one rule that ignores leading and trailing spaces of each part of its LAS X
path; an image with a trailing space in its name is now found. (c) `analyse` no longer uses the last image of
the same name when the k-th one does not exist: the series gets a row in `analysis_skipped.csv` (kinds
`spectral_windows`, `emission_profile`, `flim`) and is analysed without that track (known issue 2). (d) A
sequential acquisition whose `SequentialSettingIndex` has no sequence definition gets `band_confidence`
`master_setting_only` and a missing-metadata row (1.1.0: the master setting, as `exact`).

**What you see.** Channel metadata on tiles 2 to N; spectral and lifetime tracks for images that were missed
before; rows in `analysis_skipped.csv` where 1.1.0 analysed another image. The exit code does not change.

**What to do.** Run `catalog` again before `convert` and `analyse`, so that the new columns exist. Check
`analysis_skipped.csv` for series whose track came from another image in 1.1.0.

### 11. `lmproc.qc` and `lmproc.tools.crosscheck_lif`

**What changed, and what you see.**
- `intensity-report` checks `thresholds_ratio.csv`, `per_image_channel_ratios.csv`, `sensitivity.csv` and
  `reference_leave_one_out.csv` (readable, required columns, row keys that match their source tables, not empty
  where rows are expected). A problem is a failed hard check: exit code 1, `input_table_problems` in
  `qa_checks.json`, one line per table on the error stream (known issue 9).
- `avg-summary` ends with exit code 1 when `avg_build_log.csv` holds a group with status `ERROR`, after writing
  its report; page 1 and the index page name every group not built.
- `flim-flags`: no longer stops with `KeyError` or `IndexError` on runs with few or no comparisons; new column
  `ph_px_note`, and rows for an expected channel that no FLIM detector recorded.
- `per_image_mask.csv` has no column `seconds` (entry 1).
- `crosscheck_lif` pairs an image without a UniqueID by its LAS X path and occurrence, as the catalogue does
  (1.1.0: by name among the series to convert), and a FLIM image or an image with a dimension such as M reads
  `not compared`, which ends with exit code 1, as every status other than `identical` does.

**What to do.** Fix the tables that `intensity-report` names, or rebuild them with the steps that write them.
Read the groups not built from the `avg-summary` report. Scripts that read `seconds` read
`intensity_metrics_log.csv`.

## vEmProc

### 12. `session-read` controls are enforced

**What changed.** A failed layout control (a check of kind `control` in the validation table) ends `session-read`
with exit code 1, after the tables are written. New setting `session_read.controls`: `enforce` (default) or
`report` (the behaviour of 1.1.0: written and counted, exit code unchanged); any other value is refused with exit
code 2 (known issue 10).

**What you see.** Runs whose layout controls failed, which ended with exit code 0 in 1.1.0, end with exit code 1.

**What to do.** Read the `control` rows of the validation table ([SESSION_FORMAT.md](emproc/vem/SESSION_FORMAT.md),
section 4). If the failure is understood and accepted, set `session_read.controls: report`.

### 13. MRC files, `traced` and `.caifz` labels

**What changed, and what you see.**
- `mrc` reads the byte order from the machine stamp of each file (bytes 212 to 215); 1.1.0 read every header as
  little-endian, so **big-endian MRC files give other (correct) sizes and voxel values**. A header plausible in
  neither byte order is unreadable (exit code 1). New columns of `mrc_headers.csv`: `byte_order`,
  `byte_order_source`, `machine_stamp`, `mode_supported`, `voxel_mode`.
- Volumes of modes 0, 1, 2 and 6 are read; any other mode ends `mrc` with exit code 1 and a line naming the
  file and its mode (1.1.0 reported such a file as incomplete).
- `traced` ends with exit code 1, after writing its tables, when an entry of `traced.object_roi_prefixes` matches
  no named ROI.
- Reading `.caifz` label names ends the step with exit code 1 for a label-name frame whose decoded length differs
  from the declared one, a frame shorter than its label number, or a label number that occurs twice.

**What to do.** Re-run `mrc` on big-endian files and replace results taken from them. Correct a prefix that
matches nothing. Report a `.caifz` file whose labels are refused.

## SEmProc

### 14. The SmartSEM pixel size is scaled

**What changed.** Where a SmartSEM micrograph has no "Image Pixel Size" (`ap_image_pixel_size`), its pixel size
is "Pixel Size" (`ap_pixel_size`) × 1024 / columns, because SmartSEM defines that value for a 1,024-pixel raster
(known issue 12). The new column `pixel_size_scaling` of `micrographs.csv` says so. 1.1.0 used the value as
stored. `ap_image_pixel_size` and the Hitachi `PixelSize` are unchanged.

**What you see.** On frames not 1,024 pixels wide, another pixel size in `micrographs.csv` and the OME-TIFF and
another scale bar (twice the 1.1.0 value on a 512-column frame). Micrographs that 1.1.0 refused as a
calibration mismatch (no pixel size, no scale bar, exit code 1) now pass when their field width agrees with
the scaled value. Where `catalog.on_calibration_mismatch` was `pixel_size` or `field_width`, such micrographs now
take the scaled header value instead of the stored value or the value from the field width. Where no field width
is stored, nothing checks the scaled value (known issue 12).

**What to do.** Re-run SEmProc on SmartSEM micrographs without `ap_image_pixel_size` on frames other than 1,024
pixels wide, and replace measurements and figures taken from them. Check one micrograph per instrument and frame
width against its data bar; `python -m emproc.sem.tools.calibration_agreement` shows, per micrograph, how far the
header and the field width differ with and without the scaling. This scaling rests on one public micrograph today (512 columns;
[paper/README.md](../paper/README.md)); the tolerance of 0.5 % is unchanged and its reason is not recorded
(TODO).

### 15. Unreadable source files and embedded records

**What changed, and what you see.** `catalog` lists a `.txt` file it cannot read as kind `text_unreadable`, and a
SmartSEM TIFF whose CZ_SEM tag cannot be read as kind `zeiss_tag_unreadable` (vendor `zeiss`), each with a
warning in `errors.csv`; 1.1.0 listed the image as `tiff_other` without a reason. These micrographs are not
processed, as before, and the exit code does not change. SEmProc now embeds the provenance record in its
OME-TIFF (a second `MapAnnotation`) and PNG outputs (known issue 17), so their bytes differ from 1.1.0.

**What to do.** Read the warnings in `errors.csv` and replace damaged files where you can.

### 16. The valid-region PNG keeps the stored grey levels

**What changed.** `render/png/<id>__valid.png` of an 8- or 16-bit micrograph holds the stored grey levels at the
stored bit depth. 1.1.0 stretched the valid rows linearly between their 0.1 and 99.9 percentiles to 8 bits.
`render/display_ranges.csv` gains the column `mapping`; for stored grey levels `display_low` and `display_high`
are 0 and the dtype maximum, and `p_low` and `p_high` are empty. A float micrograph is mapped as before.

**What you see.** Valid-region PNGs with the brightness and contrast that the instrument stored: darker or
flatter than in 1.1.0 where a micrograph uses only part of its grey range, without the stronger grain that the
stretch gave such micrographs. A 16-bit micrograph gives a 16-bit PNG. The scale bar, `__frame.png`, the
OME-TIFF and the measures of `analyse` are unchanged.

**What to do.** Nothing for measurements. Re-render figures taken from `__valid.png`, and set display
brightness and contrast in the program that shows or prints the PNG if a micrograph needs it.

---

Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
