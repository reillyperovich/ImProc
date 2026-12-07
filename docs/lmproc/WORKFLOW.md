# lmproc workflow

`lmproc` turns the vendor files of a light-microscopy archive (Evident cellSens `.vsi` with `.ets`, Leica LAS X `.lif`,
Olympus FluoView `.oif`/`.oib`, and other formats that Bio-Formats reads) into verified lossless OME-TIFFs, documented
PNG renders with calibrated scale bars, per-micrograph analysis figures and tables, and run reports. It is run as named
steps (without `--steps`, the five pipeline steps `catalog,convert,render,analyse,report` run in that order):

```
python -m lmproc --config <pipeline.yaml> --steps <comma-separated names>
python -m lmproc.tools.qa_full_run --config <pipeline.yaml>
python -m lmproc.tools.crosscheck_lif --catalog <work_dir>/catalog_series.csv --out <csv>
python -m lmproc.qc --list-steps
```

![lmproc workflow](figures/workflow.png)

(The figure is drawn by `make_workflow_figure.py` in this folder.) This document says what each step reads, does and
writes, and why. The code is authoritative; each module header lists its rules in full. Methods of the analysis
step: [ANALYSIS_METHODS.md](ANALYSIS_METHODS.md) and [FLIM_METHODS.md](FLIM_METHODS.md). Second-level quality
control: [qc/METHODS.md](qc/METHODS.md) and [qc/INPUT_SCHEMA.md](qc/INPUT_SCHEMA.md).

## 1. What it guarantees

| Guarantee | How it is enforced |
|---|---|
| Sources are never modified | Source folders are only read; `output_root` is always excluded from the scan; every output goes under `output_root`, `work_dir` or `config_dir`, which the command line refuses inside the repository |
| A converted image is proven lossless | Each plane is hashed (SHA-256) as Bio-Formats decodes it; the written OME-TIFF is read back by tifffile and by Bio-Formats, and every plane hash, the plane count, dimensions, dtype, channel names and pixel sizes must match |
| Vendor metadata are kept | The reader runs with original-metadata population on; every vendor key/value is an OME `OriginalMetadata` annotation and is also written to `<base>.original_metadata.json` |
| Metadata changes are explicit | OME fields are filled only where Bio-Formats left them empty; the one correction of a non-empty field (cellSens emission wavelengths, section 3.2) is applied only when the channel counts match; every change is listed in the sidecar (`enriched`) and in `metadata_corrections.csv` |
| The OME-XML is valid | The OME-XML is validated against the OME schema (Bio-Formats `OMEXMLService`) before the file is accepted |
| A failed file cannot pass as good | A file that fails any check is renamed `<base>.FAILED.ome.tif` and gets `status: FAILED_VERIFICATION`; a file that an earlier conversion left under the good name is moved to `_superseded/`. `render`, `analyse` and the combined PDF skip a series whose conversion record is not `ok` and list it with that status (`png_skipped.csv`, `analysis_skipped.csv`, `qa_combined_pdfs.csv`) |
| Two series never share an output file | Output names are made unique without regard to case before anything is converted; if they cannot be, `catalog` stops. A conversion record counts for a series only when it names that series' own source file and series number |
| Re-running is safe | A series whose verified OME-TIFF exists with the recorded size is skipped; `analyse` skips a series whose analysis records `ok` for the same OME-TIFF; `--force` redoes them. A file that would be replaced is moved to `_superseded/` first; tables of an earlier run are copied to `<work_dir>/_superseded/<UTC time>/` |
| The same pixels are converted once | Duplicates are found by content (SHA-256 of every pixel-bearing file, of the pixel files alone, of LIF memory blocks or of decoded planes), not by name; one canonical copy is converted and the others are listed |
| No date is invented | Acquisition dates come from the file metadata (UTC converted to the configured time zone); undated series inherit only from their parent acquisition or a single-date container, otherwise they are held (`hold:NODATE`) and listed |
| Every PNG says how large it is | Every PNG carries a calibrated scale bar, or is listed in `scale_bar_missing.csv` with the reason; a calibration is never assumed |
| Nothing is guessed silently | Unrecognised channels are `UNKNOWN` (grey, never merged); unreadable folders are listed in `access_denied.csv`; every series or figure not made is listed with its reason |
| Nothing data-specific is in the code | Paths, vocabularies, name patterns, annotation rules and analysis parameters come from the configuration file, kept outside the repository |

## 2. Configuration

Copy `config/lmproc/pipeline.example.yaml` to a folder outside the repository and fill in every `<placeholder>`. Every
key is explained by a comment in the template; the values shown are the defaults of the code.

| Situation | What happens |
|---|---|
| A value still begins with a template placeholder (`<data-root>`, `<output-root>/_pipeline`, ...) | Refused before any step starts (`ConfigError`, listing every problem) |
| `work_dir`, `output_root` or `config_dir` missing | Refused |
| `work_dir`, `output_root`, `config_dir` or `analysis.output_root` inside the repository | Refused (results must not be committable) |
| `config_dir` is a relative path | Resolved against the folder of the configuration file |
| `analysis_config` is `null` | Analysis parameters come from `config/lmproc/blocks/analysis.yaml` of the repository; keys under `analysis:` in the run configuration override them (deep merge) |
| `analysis.flim` not set | FLIM parameters are `lmproc.flim.DEFAULTS`, identical to `config/lmproc/blocks/flim.yaml` |
| `naming` empty | Every organism proposal is `Xx`; the study supplies its own vocabulary (`naming.organisms`, `description_keep_tokens`, `organism_names`) |
| `constructs.windows` empty | No sample annotation; `constructs.primary_label_prefixes` is empty by default |

Before anything starts, the command line refuses (exit code 2, message naming the problem): a wrong command line, an
unknown name in `--steps` (valid: `catalog`, `convert`, `render`, `analyse` (alias `analyze`), `report`), a template
placeholder, a key that neither the template nor the analysis/FLIM blocks know (a misspelt key would otherwise leave
the default in force; the children of `exclude_reasons`, `code_commits`, `naming.organisms` and
`naming.organism_names` are data and are not checked), an output folder inside the repository, a configuration
file that is not valid YAML, an invalid `--match` / `--match-base` regular expression, a negative `--limit`
(`--limit 0`, like no `--limit`, means no limit), and a run that cannot start (`run.log` not writable, the JVM
does not start). A series that fails to convert, render or analyse does not stop the run; it is reported in
`run.log`, `conversion_log.csv` and `analysis_skipped.csv`, and the run then ends with exit code 1 (counts per step
in `run.log`). Exit code 1 is also given for: a vendor file that Bio-Formats cannot open or a source folder that
cannot be read (`catalog`; an empty LAS X project stub and a `.vsi` header without its pixel folder are documented
outcomes and do not count); an analysis whose spectral or FLIM part raised an error (`__analysis.json` then records
`status: partial`, and the series is analysed again on the next run); a combined PDF that could not be built;
failed series counted by `report`; and a selection that holds no series (`NOT VERIFIED`: nothing was checked). An
exception that stops the run also gives exit code 1 (traceback appended to `run.log`). Exit code 0 means that every
requested step ran and no item failed or was left unverified. Every run writes `<work_dir>/run_config.used.yaml` (configuration,
command line, software versions, `git_commit`, `git_tree_lmproc`) and appends everything it prints to
`<work_dir>/run.log`.

Environment variables: `LMPROC_BF_JAR` (path of `bioformats_package.jar`) and `LMPROC_JVM` (path of the JVM library)
override the search in the conda environment (`lmproc/bf.py`).

## 3. Steps

### 3.1 `catalog` (`lmproc/catalog.py`, `dedupe.py`, `naming.py`, `constructs.py`, `channels.py`)

Reads the source folders (read-only) and the existing `<config_dir>/sessions.csv`.

1. **Walk and classify** every file. Classes: `raw` (vendor container with pixel data: `.vsi` with its `.ets` folder,
   `.lif`, `.oif` with its `<name>.oif.files` folder, `.oib`, `.oir`, `.czi`, `.nd2`), `deconvolved` (stem ends with one
   of `deconvolved_suffixes`), `cs_projection` (cellSens projection saved as its own `.vsi`, stem matching
   `cs_projection.suffix_regex`), `header_only` (`.vsi` whose `.ets` pixel folder is absent or holds only the
   thumbnail), `duplicate`, `derived_tif` (`.tif`/`.tiff` exported or edited by a person; classified by extension only),
   `unreadable` (Bio-Formats could not open it; message recorded), `sidecar` (`.ets`, `.lifext`, files of a
   `.oif.files` folder) and `other`.
   * Exclusions (`exclude_paths`, `exclude_dir_names`, `exclude_files`) match whole path components: `<x>/_temp` prunes
     `<x>/_temp/a` but not `<x>/_temp2`. `output_root` is always excluded. Folder names (`exclude_dir_names`) match
     case-insensitively on every platform; paths (`exclude_paths`, `exclude_files`) are case-insensitive on Windows only.
   * Folders that cannot be listed are recorded in `access_denied.csv` and `run.log`; they are not treated as absent.
   * A cellSens `.vsi` is a header and a thumbnail; the image is in the `.ets` files of the folder `_<stem>_`. A `.vsi`
     copied without that folder is `header_only` and listed in `missing_pixel_data.csv`, with the copy that was
     converted when a copy with pixels exists (`converted_copy`).
2. **Duplicates by content** (`dedupe.py`). Backup copies can sit under the same root as the originals, so names and
   relative paths cannot reveal them. Rules, in order: (a) content key = SHA-256 over the sorted list of (relative path,
   size, SHA-256) of every pixel-bearing file of a container (`.vsi` + every `.ets`; `.oif` + its companion folder;
   `.lif` + `.lifext` when `duplicates.lif_include_lifext`); only containers whose total size collides are hashed;
   (a2) same pixel files with a different header (`duplicates.by_pixels`); (b) same relative path below the session
   folder on several roots with different content: both kept and flagged (`same_rel_path: flag`); (c) series level:
   LAS X images present in another `.lif` (memory-block SHA-256, `lif_series`) and series with identical decoded
   planes in another container (`decoded_series`). Canonical copy: a `duplicates.prefer` path, then
   `rank_patterns`, then a name not matching `deprioritize_name_patterns`, then a path without a `backup_patterns`
   component, then the shortest path, then source-root order. Hashes are cached in `<work_dir>/content_hashes.csv`
   (key: path, bytes, mtime_ns); `hash_seed_manifest` can pre-fill the cache.
3. **Series.** Every candidate is opened with Bio-Formats (one series per pyramid) and each series is recorded:
   dimensions, dtype, RGB, pixel sizes, vendor channel names, timestamps. An 8-bit RGB series of at most 1024 px with
   Z = T = 1 in a file that also holds a series that is not of this kind is the cellSens overview and is classed
   `thumbnail` (skipped); a `.vsi` that holds only such series is `header_only`. LAS X analysis
   products inside a `.lif` (`lasx_derived`) are listed, not converted: an image element nested below another image
   element in the LIF XML (the FLIM-analysis children of an acquisition), or a top-level image whose name matches
   `lasx_derived.name_patterns` (default: name ending in ` separated` or ` separated <n>`). Each is listed in
   `derived_not_reprocessed.csv` with its parent acquisition.
4. **Channel roles and colours** (`channels.py`), from vendor metadata only; pixel values are never looked at.
   Roles: `TL` (transmitted light, grey), `FL` (fluorescence, pseudocoloured, enters merges), `FLIM_AUX` (Leica
   lifetime-contrast gated intensity and mean-arrival-time maps; kept in the OME-TIFF, excluded from merges), `RGB`
   (colour camera, written as is) and `UNKNOWN` (not recognised: grey only, never merged, flagged for a person).
   * cellSens: vendor `Channel name #k` against the regular-expression table `NAME_RULES`.
   * FluoView `.oif`: the `[Channel k Parameters]` block; `LightType` `Transmitted Light` or a `TDn` detector gives TL;
     otherwise `DyeName` against the table; no usable dye gives UNKNOWN (never guessed from the laser line).
   * Leica `.lif`: the image's own `ChannelDescription` entries in the raw LIF XML (read with liffile, because
     Bio-Formats does not expose them; a recursive search would also return the entries of nested child images).
     `Trans PMT` gives TL; `ChannelType` `MeanArrivalTime` or `DigitalGatingMode` `Lifetime Contrast` gives FLIM_AUX;
     otherwise FL, coloured by the dye setting (`DyeName`) against the table, with the acquisition LUT only as a
     fallback when no dye is set (a grey or absent LUT then gives UNKNOWN). Reason: LUTs chosen at the microscope can
     differ between sessions, so colouring by LUT would make one colour mean different channels in different images.
   * cellSens projections store no channel names; their channels are UNKNOWN unless `csmip.py` proves that the
     channel count and order equal those of the projected parent (every channel's pixels equal the parent MIP in at
     least `cs_projection.inherit_min_equal_fraction` of the pixels, unique best match). Only names are inherited; the
     role stays UNKNOWN and the PNGs stay grey. Decisions: `reports/csmip_channel_names.csv`.
5. **Dates** (`naming.py`). cellSens `Creation time (UTC)` and the LAS X UTC acquisition time are converted to the
   configured `timezone` before the calendar day is taken (an evening acquisition in a time zone west of UTC is
   otherwise filed under the next day). FluoView `ImageCaputreDate` (vendor spelling) is local time and is used as is.
   Deconvolved files carry the time the deconvolution was run, so they inherit the date of their raw parent (same stem
   without the suffix); cellSens projections inherit the date of the image they project. Dates written in file or
   folder names are parsed only to cross-check (`name_date_agrees`, `folder_date_issues.csv` with status
   `FOLDER_DATE_MISMATCH`), never to correct. Undated series: (1) a LIF child takes its parent acquisition's date;
   (2) otherwise, if every dated series of the same container has one local date and
   `undated.inherit_container_date` is true, that date; (3) otherwise `action = hold:NODATE` (not converted), listed
   with status `NODATE`.
6. **Output folder names** `YYYY_MM_DD_<Org>_<description>`. The organism code is proposed from path tokens with the
   vocabulary of `naming.organisms` (`Mx` = tokens of more than one code, `Xx` = none) and confirmed by a person in
   `<config_dir>/sessions.csv` (columns `organism_confirmed`, `description_confirmed`). The description is the session
   folder's own name with date and organism tokens removed (the user's words); names shorter than four characters are
   extended with the words shared by the file names. If an image's own session folder is dated with a different date,
   the description comes from the one session folder whose name carries the acquisition date. Rows without
   `organism_confirmed` carry `status = TODO: organism not confirmed by owner` in `sessions.csv`,
   `sessions_status.csv`, `worked_up_images.csv` (`naming_status`) and `run.log`. Confirmed rows are kept on every
   re-run, also when their folder is absent from the current catalogue (`in_current_catalogue = False`).
7. **Sample annotation** (`constructs.py`, section `constructs`). A text label per series (`construct`,
   `construct_source`, `construct_window`, `construct_fp_channel`) from dated windows over the acquisition date (start
   inclusive, end exclusive, `null` = open) and path rules inside a window, most specific level first: image name in a
   multi-image container, file name, sub-folders (deepest first), session folder. Two different primary labels at one
   level give `AMBIGUOUS: <a> / <b>`. The annotation never changes pixels, roles or colours.
8. **Names and paths.** Output base names are unique in a folder: clashes get the cleaned parent-folder name as a
   prefix, then a copy tag. A catalogue whose longest output path would exceed 250 characters (Windows `MAX_PATH` is
   260) stops with the list of affected series.

Writes to `<work_dir>`: `catalog_files.csv`, `catalog_series.csv`, `access_denied.csv`, `excluded_paths.csv`,
`duplicates.csv`, `derived_not_reprocessed.csv`, `folder_date_issues.csv`, `missing_pixel_data.csv`,
`content_hashes.csv`; to `<config_dir>`: `sessions.csv`. **Review `sessions.csv` and re-run `catalog` before
converting**: the folder names are fixed from it.

### 3.2 `convert` (`lmproc/convert.py`, `bf.py`, `csmip.py`)

For every series with `action == convert` (after `--match`, `--match-base`, `--limit`):

1. **Metadata.** The OME-XML that Bio-Formats builds from the vendor file (original-metadata population on) is reduced
   to this one image; `<MetadataOnly/>` is replaced by one `TiffData` per IFD (IFD i = Bio-Formats plane i) with UUIDs.
   Fields Bio-Formats left empty are filled from vendor keys the catalogue parsed: channel names, display colours,
   physical pixel size, acquisition date, and a meaningful image name in place of a generic one. Non-empty fields are
   never overwritten, with one exception: **cellSens emission wavelengths.** Bio-Formats 8.0.0 maps the vendor list
   `Channel Wavelength Value #1..k`, which cellSens writes for fluorescence channels only, onto channels 0..k−1; when a
   transmitted-light channel comes first, every wavelength is shifted by one channel. When the length of the vendor
   list equals the number of non-TL channels, the list is re-assigned to those channels in order and the TL channel's
   wavelength is cleared; each change is listed (`EmissionWavelength(corrected)`). A provenance record (source path,
   SHA-256 of every source file, versions, time, sample annotation, channel-name inheritance) is embedded as an OME
   `CommentAnnotation` (namespace `lmproc/provenance`).
2. **Pixels.** Bio-Formats decodes each plane; the bytes are hashed (SHA-256 in C order) and written by tifffile:
   zlib (Deflate) compression at `tiff.zlib_level` (lossless at every level), `tiff.tile`-px tiles when the longer side
   exceeds `tiff.tile_above`, BigTIFF when the uncompressed series exceeds `tiff.bigtiff_above_gb` GB, the UTF-8 OME-XML
   in the first IFD's ImageDescription. Tiled planes are read in full-width row bands, so memory use stays bounded on
   large overview scans; band-wise hashing gives the same digest as hashing the whole plane. Nothing is rescaled or
   cast: dtype, bit depth and every value are preserved.
3. **Verification.** The file is written to `tif/_staging/` under its final name (Bio-Formats treats a file as
   OME-TIFF only when the UUID FileName in its XML matches). Then (a) tifffile reads every IFD: count, dtype, Y/X size and
   SHA-256 per plane must match, and the OME-XML of the file is parsed: its channel names must be the names
   written and each pixel size (X, Y, Z) that the source has must be there with the same value (relative tolerance
   1e-9, after conversion to micrometres; XML that cannot be parsed fails); (b) Bio-Formats reads the file as OME-TIFF:
   series count, dimensions, channel names, pixel sizes with the same rule, SHA-256 per plane; (c) the OME-XML schema
   check of step 1 must have passed. Before 1.1.0 the pixel size was recorded but did not decide the result, and tifffile's
   read-back did not compare channel names. A pixel size in a unit that has no fixed length (`pixel`, `reference frame`)
   is recorded under `physical_size_units_not_compared` and not compared. Pass moves the
   file into `tif/`; any failure renames it `<base>.FAILED.ome.tif`.
4. **Projections** for `render` are accumulated in the same pass: per channel the maximum over Z at the first time
   point and, for time series, over Z and T. Planes whose longer side exceeds `render.max_png_px` are block-averaged by
   an integer factor (for the PNGs only).

Writes `<output_root>/<folder>/tif/<base>.ome.tif` and, in `<folder>/meta/`: `<base>.conversion.json` (status,
verification, plane map `plane_zct`, `plane_sha256`, enriched fields, writer, timings, versions),
`<base>.original_metadata.json` and `<base>.proj.npz`. Source files (`.vsi` and every `.ets`, `.lif`, ...) are hashed
once per run and appended to `<work_dir>/source_hashes.csv`. Needs Java and the Bio-Formats jar.

### 3.3 `render` (`lmproc/render.py`, `scalebar.py`)

Reads `meta/<base>.proj.npz` (the projections of the verified pixels). One linear display range per channel and
projection, shared by every PNG of that image so that a channel looks the same alone and in merges: lo, hi =
percentiles of the projection (`render.fl_percentiles` 1 / 99.99 for FL and UNKNOWN, `render.tl_percentiles`
0.5 / 99.5 for TL); v = clip((x − lo)/(hi − lo), 0, 1), no gamma. With 1 / 99.99 a camera offset maps near black while
sparse bright structures are not clipped. Merge = additive RGB of v × colour, clipped to [0, 1], × 255.

Variants (`render.merges`; a variant whose colours are absent is not made and is listed in `png_skipped.csv`):
`merge_all` (every FL channel + TL), `merge_noTL`, `green_red`, `green_magenta`, `green_magenta_red`, `red_magenta`;
every FL channel alone in its colour and in grey, TL and UNKNOWN channels in grey (`render.single_channels`); colour
camera images once, unscaled (`rgb`). FLIM_AUX channels are not rendered. Time series give a first-time-point (`__t0`)
and a maximum-over-time (`__Tmax`) version.

**Scale bar on every PNG** (`render.scale_bar`). Calibration: OME `PhysicalSizeX` as written into the OME-TIFF × the
PNG block-averaging factor (X because the bar is horizontal; an X/Y difference above `anisotropy_tolerance` is
recorded). Length: the value m × 10ⁿ µm (m in `allowed_mantissas`, default 1, 2, 5) closest to `target_fraction`
(0.15) of the image width, at most `max_fraction` (0.30) of the width and at least `min_px` (8) pixels. Thickness
max(`min_thickness_px`, `thickness_fraction` × height); margin max(`min_margin_px`, `margin_fraction` × width); white
bar with a dark outline and an optional `N µm` label, readable on dark fluorescence and bright transmitted light.
With no calibrated pixel size (absent, not finite, ≤ 0 or outside `plausible_um_per_px`, such as LAS X plot images) no
bar is drawn and the PNG is listed in `scale_bar_missing.csv` with the reason. The bar exists only in the 8-bit display
copy.

Writes `<folder>/png/<base>__<variant>[__t0|__Tmax].png` (text chunks: source, series, OME-TIFF path, projection,
per-channel range, pixel size, scale bar, software version) and, in `<work_dir>`, `display_ranges.csv` (with the
fraction of pixels at or above hi), `png_skipped.csv`, `scale_bars.csv`, `scale_bar_missing.csv`. PNGs are for viewing
and figures, not for quantification: brightness is not comparable between images.

### 3.4 `analyse` (`lmproc/analysis.py`, `spectral.py`, `flim.py`, `combine.py`)

Reads the verified OME-TIFF, its `conversion.json` and `proj.npz`, the catalogue row and the vendor metadata. Writes
per series, into `<folder>/analysis/` (or under `analysis.output_root`): intensity figures and statistics, z- and
t-profiles, RGB histograms, detection windows and the coarse emission profile, and, for Leica acquisitions with a raw
FLIM image, the LAS X maps, own decay-curve fits, tail fits and phasors; then one combined PDF per micrograph in
`<folder>/analysis_ALL/`. Every figure: vector PDF + 300-dpi PNG, a CSV of every plotted value and a JSON sidecar.
Index tables in `<work_dir>/reports/`: `analysis_index.csv`, `analysis_skipped.csv`, `spectral_missing.csv`,
`qa_combined_pdfs.csv`. Resume rule and every definition: [ANALYSIS_METHODS.md](ANALYSIS_METHODS.md),
[FLIM_METHODS.md](FLIM_METHODS.md).

### 3.5 `report` (`lmproc/report.py`)

Reads the catalogue, the conversion sidecars and the tables of the other steps; writes to `<work_dir>/reports/`:

| File | Content |
|---|---|
| `conversion_log.csv` | one row per series: status, verification, size, time |
| `worked_up_images.csv` | final list of processed images (series whose conversion status is `ok` only): folder, image, source, instrument, dimensions, channels, pixel size, date, files, `naming_status` |
| `worked_up_images_not_ok.csv` | the same columns for every other series to convert (`FAILED_VERIFICATION`, `NOT_RUN`, ...); these are not processed images |
| `channel_table.csv` | every channel: vendor name, role, colour, rule, detector, dye, gating, and `carries_fusion` (filled only for series whose label begins with a `constructs.primary_label_prefixes` entry: `yes (<first word of the label>)` for the FL channel of the rule's `fp_channel` colour, `no fusion` for the other FL channels) |
| `metadata_corrections.csv` | every OME field filled or corrected, per series |
| `csmip_channel_names.csv` | channel-name decision for every cellSens projection |
| `missing_pixel_data.csv` | `.vsi` headers without pixel data, unreadable files, and the copy used |
| `derived_not_reprocessed.csv` | exported or edited TIFFs and LAS X derived series, with the parent acquisition |
| `duplicates.csv` | duplicate copies with the canonical copy, the content key and the rule |
| `folder_date_issues.csv` | folder-name dates matching no image (`FOLDER_DATE_MISMATCH`) and undated series (`NODATE`) |
| `sessions_status.csv` | the rows of `sessions.csv`; unconfirmed rows are TODO |
| `display_ranges.csv`, `png_skipped.csv`, `scale_bars.csv`, `scale_bar_missing.csv`, `access_denied.csv`, `excluded_paths.csv` | copies of the tables of `catalog` and `render` |
| `summary.json` | counts, bytes, series classes and actions, scale-bar counts, TODO session rows, sources, versions |
| `METHODS_batch_conversion.md` | methods paragraph generated from the run's own counts and versions |

### 3.6 Tools (`lmproc/tools/`)

- **`qa_full_run`** (after `catalog,convert,render,analyse`; reads `work_dir` from the configuration; writes only
  into `<work_dir>/reports/`): `qa_series_status.csv` (every series to convert: conversion and analysis status, reason
  for anything not ok), `qa_scale_bars.csv` (every PNG under each converted series' `png/` folder and every analysis
  figure: bar present or reason), `flim_fit_summary.csv` (one row per FLIM acquisition × channel × fit type; a run
  without FLIM gives the header only) and `qa_summary.json`. Exit code 0 when every series is converted and
  analysed with status `ok`; 1 when at least one is not (listed in `qa_series_status.csv`); 2 when `work_dir` is
  inside the repository.
- **`crosscheck_lif`**: for every `.lif` series to convert, decodes every plane with Bio-Formats and with liffile (an
  independent implementation) and compares SHA-256 per plane; images are matched by LAS X UUID, else by name and
  occurrence. Output columns: file, path, series, name, match, liffile_path, liffile_dims, planes, mismatched, status
  (`identical`, `MISMATCH`, `no liffile match`, `ERROR`), error (the exception text of an `ERROR` row; a `.lif` that
  cannot be opened gives one `ERROR` row per series, and the other files are still checked). Exit code 0 only when
  every series is identical; 1 otherwise, and when there is no `.lif` series to check (`NOT VERIFIED`); 2 for a wrong
  command line or an `--out` inside the repository. Needs Java.

### 3.7 Second-level quality control (`lmproc.qc`)

`python -m lmproc.qc <step> [options]` works on a QC folder (`--qc`) that holds three input tables built by the study
(`01_sheet_catalogue_reconciliation.csv`, `03_acquisition_settings_per_channel.csv`, `04_control_assignment.csv`;
[qc/INPUT_SCHEMA.md](qc/INPUT_SCHEMA.md)) and reads the OME-TIFFs and per-image `analysis/` tables written by lmproc.
Decision rules, seeds and report wording come from a configuration file shaped like
`config/lmproc/qc/qc.example.yaml` (`--config`). Typical order: `validate`; `intensity-metrics`; `dup-hash`; (the study
writes `duplicates/duplicate_sets.csv`); `dup-apply`; `intensity-flags`; `intensity-report`; `flim-flags`;
`review-select` and `review-sheets` (round 1, blinded scoring, round 2); `consolidate`; `avg-thumbnails`; `avg-build`;
`avg-summary`. `references` is independent of the image data. Exit code: 0 everything requested succeeded and was verified; 1 the step
reported a failure or something could not be verified (for example rows that intensity-metrics could not compare
with lmproc); 2 wrong command line or configuration, including an output folder inside the repository. Methods: [qc/METHODS.md](qc/METHODS.md).

## 4. Outputs

Nothing is written next to the sources and nothing into the repository.

| Location | Files |
|---|---|
| `<work_dir>/` | `run.log`, `run_config.used.yaml`, `source_hashes.csv`, `content_hashes.csv`, the catalogue tables (section 3.1), `display_ranges.csv`, `png_skipped.csv`, `scale_bars.csv`, `scale_bar_missing.csv`, `_superseded/<UTC time>/` |
| `<work_dir>/reports/` | the tables of `report` (section 3.5), `analysis_index.csv`, `analysis_skipped.csv`, `spectral_missing.csv`, `qa_combined_pdfs.csv`, the `qa_full_run` tables (`crosscheck_lif` writes to the path given with `--out`) |
| `<config_dir>/` | `sessions.csv` |
| `<output_root>/<YYYY_MM_DD_Org_description>/` | `tif/<base>.ome.tif`, `meta/<base>.{conversion.json, original_metadata.json, proj.npz}`, `png/<base>__<variant>.png`, `analysis/<base>__<kind>.{pdf,png,csv,json}`, `analysis_ALL/<base>__analysis_ALL.pdf` |
| `<qc>/` (`lmproc.qc`) | step sub-folders and tables listed in [qc/METHODS.md](qc/METHODS.md); averaged documents in `<root>/<session folder>/analysis_AVG/` |

Every step after `catalog` reads `<work_dir>/catalog_series.csv`, so `catalog` must have run once. Independent spot
check of any image: open the `.ome.tif` in Fiji with *File > Import > Bio-Formats*; channel names, pixel size and the
original metadata (*Image > Show Info*) are present.

## 5. Limits

- PNGs and MIP panels are auto-scaled per image and are not comparable in brightness between images; for
  side-by-side figures use fixed ranges or the OME-TIFFs. Maximum projections hide depth; the OME-TIFF has every plane.
- Bio-Formats is the only open decoder of cellSens `.vsi`/`.ets`; its decode of those files cannot be checked by a
  second independent reader. For `.lif`, `crosscheck_lif` compares Bio-Formats with liffile plane by plane.
- The cellSens wavelength correction assumes that cellSens lists fluorescence channels in channel order; it is applied
  only when the counts match.
- Raw TCSPC photon streams in `.lif` are not decoded (FLIM_METHODS.md, section 1); FLIM fits use the whole-image decays
  stored by LAS X unless a PTU export is provided.
- State, validation and known gaps: [HANDOVER.md](HANDOVER.md).

Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
