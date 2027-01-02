# lmproc workflow

`lmproc` turns the vendor files of a light-microscopy archive (Evident cellSens `.vsi` with `.ets`, Leica LAS X `.lif`,
Olympus FluoView `.oif`/`.oib` and `.oir`, Zeiss `.czi` and `.lsm`, Nikon `.nd2` and Imaris `.ims`) into verified lossless OME-TIFFs, documented
PNG renders with calibrated scale bars, per-micrograph analysis figures and tables, and run reports. It is run as named
steps (without `--steps`, the five pipeline steps `catalog,convert,render,analyse,report` run in that order):

```
python -m lmproc --config <pipeline.yaml> --steps <comma-separated names>
python -m lmproc verify --source <vendor file> --series <n> --ome-tiff <file> --out <folder>
python -m lmproc.tools.qa_full_run --config <pipeline.yaml> [--match "<regex>"] [--match-base "<regex>"] [--limit N]
python -m lmproc.tools.crosscheck_lif --catalog <work_dir>/catalog_series.csv --out <csv>
python -m lmproc.tools.check_sources <folder> [--out <table>.csv] [--counts]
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
| Sources are never modified | Source folders are only read; `output_root` is always excluded from the scan; every output goes under `output_root`, `work_dir` or `config_dir`, which the command line refuses inside the repository and inside a source folder |
| A converted image is proven lossless | Each plane is hashed (SHA-256) as Bio-Formats decodes it; the written OME-TIFF is read back by tifffile and by Bio-Formats, and every plane hash, the plane count, dimensions, dtype, channel names and pixel sizes must match; for a Leica `.lif`, a Nikon `.nd2`, an Imaris `.ims`, a Zeiss `.czi` or `.lsm` or an Olympus `.oib`, `.oif`, `.oir` or `.vsi` source, a second decoder (section 3.2, step 3 (e)) decodes every plane again and must give the same hash |
| Vendor metadata are kept | The reader runs with original-metadata population on; every vendor key/value that Bio-Formats returns is an OME `OriginalMetadata` annotation and is also written to `<base>.original_metadata.json`; Bio-Formats loses some entries of lists, for example the gain of all detectors but one and most laser lines (known issue 103) |
| Metadata changes are explicit | OME fields are filled only where Bio-Formats left them empty; a non-empty field is corrected in these cases only (section 3.2): cellSens emission wavelengths, when the channel counts match; since 1.4.0 the dye names and excitation wavelengths of confocal `.lif` images; since 1.4.1 the pixel size of some `.czi` images, which is corrected or taken out (step 3 (f)), the time between the time points of an `.lsm`, `.oif` or `.oib`, the date and time of an `.lsm`, the times of the planes of an `.oir` time series (and, since 1.5, of an `.ims` one), the exposure times of a `.czi` and of an `.nd2`, and times of the planes of a `.czi` that are no times (`lmproc.plane_times`); since 1.5 the time between the time points of a `.lif`, the date and times of the tiles of a `.lif` tile scan, the wavelengths of `.oir` channels, those of the lasers of an `.lsm`, the laser to which a channel of an `.oib` or `.oif` refers, and the objective of a `.vsi` (`lmproc.light_sources`); a pixel size is written over the Bio-Formats value only with `convert.on_pixel_size_mismatch: vendor`, after the two values differ (section 3.2, step 3 (f)); every change is listed in the sidecar (`enriched`) and in `metadata_corrections.csv` |
| The OME-XML is valid | The OME-XML is validated against the OME schema (Bio-Formats `OMEXMLService`) before the file is accepted |
| An incomplete source is not converted | Before `convert` lets Bio-Formats open a `.lif`, `.lsm`, `.czi`, `.nd2`, `.vsi`, `.ims` or (since 1.4.1) `.oir` or `.oif`, the positions and lengths that the file itself holds are compared with its size (section 3.2, "Incomplete source files"); a file that is shorter than it says is refused. A file that Bio-Formats cannot open is `unreadable` in `catalog` and is never converted. This does not find every damaged file ([KNOWN_ISSUES.md](../../KNOWN_ISSUES.md), entry 54) |
| A failed file cannot pass as good | A file that fails any check is put into `tif/_failed/` and gets `status: FAILED_VERIFICATION`; a file that an earlier conversion left under the good name is moved to `_superseded/`. `render`, `analyse` and the combined PDF skip a series whose conversion record is not `ok` and list it with that status (`png_skipped.csv`, `analysis_skipped.csv`, `qa_combined_pdfs.csv`) |
| Two series never share an output file | Output names are made unique without regard to case before anything is converted; if they cannot be, `catalog` stops. A conversion record counts for a series only when it names that series' own source file and series number, in every step (`RECORD_OF_ANOTHER_SOURCE` otherwise, section 3.2, "Whose files these are") |
| Re-running is safe | A series whose verified OME-TIFF exists with the recorded size and SHA-256, and whose source files were not replaced, is skipped; `analyse` skips a series whose analysis records `ok` for the same OME-TIFF and, since 1.4.0, the same `.lif`; `--force` redoes them. A file that would be replaced is moved to `_superseded/` first; tables of an earlier run are copied to `<work_dir>/_superseded/<UTC time>/` |
| The same pixels are converted once | Duplicates are found by content (SHA-256 of every pixel-bearing file, of the pixel files alone, of LIF memory blocks or of decoded planes), not by name; one canonical copy is converted and the others are listed. Images inside `.lif` files are compared only when name, identifier, time and size agree, and decoded planes only when name, time and size agree; every other pair is kept, so a copy under another image name is converted too, and a `WARNING` at the end of `convert` names images with the same pixels |
| No date is invented | Acquisition dates come from the file metadata (UTC converted to the configured time zone; for `.lsm`, `.oif` and `.oib` the clock of the microscope's computer as it is); undated series inherit only from their parent acquisition or a single-date container, otherwise they are held (`hold:NODATE`) and listed |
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
| `work_dir`, `output_root`, `config_dir` or `analysis.output_root` inside (or equal to) a folder of `sources` | Refused (outputs are never written into a source folder) |
| `analysis.combined_dir` not a plain folder name (path separator, drive, absolute path, `.` or `..`) | Refused |
| `config_dir` is a relative path | Resolved against the folder of the configuration file |
| `analysis_config` is `null` | Analysis parameters come from `config/lmproc/blocks/analysis.yaml` of the repository; keys under `analysis:` in the run configuration override them (deep merge) |
| `analysis.flim` not set | FLIM parameters are `lmproc.flim.DEFAULTS`, identical to `config/lmproc/blocks/flim.yaml` |
| `naming` empty | Every organism proposal is `Xx`; the study supplies its own vocabulary (`naming.organisms`, `description_keep_tokens`, `organism_names`) |
| `constructs.windows` empty | No sample annotation; `constructs.primary_label_prefixes` is empty by default |
| `convert.jobs` | `1` (default): `convert` runs in the one process, or, when a `.czi` of the run holds JPEG XR pixels, in one worker process, so that a crash of that library costs one file and not the run (known issue 257). A larger whole number: that many source files are converted at a time, each in its own worker process (section 3.2, "Worker processes"); `--jobs N` on the command line overrides it; a value below 1 or not a whole number is refused |
| `convert.on_pixel_size_mismatch` | `refuse` (default), `ome` or `vendor`: what `convert` does when the Bio-Formats pixel size and the vendor value differ by more than the tolerance of the format (section 3.2, step 3 (f)); any other value is refused. After a change, `convert` makes the images again whose size the setting decides; after a change to `refuse` they are not verified any more (since 1.5) |
| `convert.on_incomplete_source` | `refuse` (default) or `convert`: what `convert` does with a source file that is shorter than its own tables say, a `.vsi` that Bio-Formats would not give as it is (section 3.2, "Incomplete source files"), or an image with planes whose data are damaged |

Before anything starts, the command line refuses (exit code 2, message naming the problem): a wrong command line, an
unknown name in `--steps` (valid: `catalog`, `convert`, `render`, `analyse` (alias `analyze`), `report`), a template
placeholder, a key that neither the template nor the analysis/FLIM blocks know (a misspelt key would otherwise leave
the default in force; the children of `exclude_reasons`, `code_commits`, `naming.organisms` and
`naming.organism_names` are data and are not checked; the group names under `render.display_groups` are free and
each group is checked by its own rules, section 3.3), an output folder inside the repository or inside a source
folder, an `analysis.combined_dir` that is not a plain folder name, a configuration
file that is not valid YAML or not a text in UTF-8, an invalid `--match` / `--match-base` regular expression, a negative `--limit` (`--limit 0`, like no `--limit`, means no limit), a
`--jobs` or `convert.jobs` below 1, and, since 1.4.1 (`lmproc/config_values.py`): a misspelt key inside `constructs.windows`, its rules
or `duplicates.rank_patterns`; two windows of one name where one has a `no_match_label`; a value of another type than the template has (a text in place of a list, for example); a word that no step
knows (`undated.action: Hold`); a `timezone` that is not in the tz database; a file in `analysis_config` that is not there, has no
heading `analysis:` or has an unknown key; and FLIM settings that would have no effect (`phasor.harmonic` other than 1, or a `flim:` that is
not below `analysis:`); and a run that cannot start (`run.log` not writable, the JVM
does not start). After a change of the percentiles or of a display group under `render:`, `analyse` makes the finished figures again; after
any other change it names them in `run.log`, with the settings that differ, and `--force` makes them again. A series that fails to convert, render or analyse does not stop the run (one exception: a damaged `.czi` stored with JPEG XR can end Java itself while `catalog` reads it, and the run with it; `convert` reads such a file in a worker process; known issue 257); it is reported in
`run.log`, `conversion_log.csv` and `analysis_skipped.csv`, and the run then ends with exit code 1 (counts per step
in `run.log`). Exit code 1 is also given for: a vendor file that Bio-Formats cannot open or a source folder that
cannot be read (`catalog`; an empty LAS X project stub and a `.vsi` header without its pixel folder are documented
outcomes and do not count); an analysis whose spectral or FLIM part raised an error (`__analysis.json` then records
`status: partial`, and the series is analysed again on the next run); a combined PDF that could not be built;
failed series counted by `report`; a member of a display group that cannot be rendered on the group's range
(`render`, since 1.2.0; section 3.3); a selection that holds no series (`NOT VERIFIED`: nothing was checked); and, since 1.4.0,
`convert`, `render`, `analyse` or (since 1.4.1) `report` without `catalog` when the catalogue gives another place than `output_root` for the images,
as in a copy of an archive (nothing is done; `python -m lmproc.tools.qa_full_run` stops there too). An OME-TIFF that no longer has the number of bytes of its
record is counted as failed by `report`, with the status `OUTPUT_CHANGED` (since 1.4.1). An exception that stops the run also gives exit code 1 (traceback appended to `run.log`). Exit code 0 means that every
requested step ran and no item failed or was left unverified. Every run writes `<work_dir>/run_config.used.yaml` (configuration,
command line, software versions, `git_commit`, `git_tree_lmproc`) and appends everything it prints to
`<work_dir>/run.log`. `git_commit` is the commit of the checkout, with `-dirty` when `lmproc/` or `config/lmproc/`
differ from it (a file that git ignores does not count, nor does a difference of line endings alone), and `None`
without git or outside a checkout. The check for local changes takes no lock in the checkout and does not write
`.git/index`; its outcome is the top-level key `git_check` of `run_config.used.yaml` (`clean`, `local changes` or
`not checked: <reason>`). When the check fails or gives no answer in time, the commit is recorded as read, without
`-dirty`, and `run.log` says so in one line (known issue 44). At the end it writes `improc_manifest.json` into `work_dir`, `output_root` and
`analysis.output_root`, listing every file it created or changed there with its SHA-256 and class; a manifest that
cannot be written ends the run with exit code 1 (since 1.2.0), and `python -m improc verify <folder>` checks a folder
later ([PROVENANCE.md](../PROVENANCE.md)). Give it `output_root`: it checks every manifest below the folder, so with
`work_dir` inside `output_root`, as in the template (`<output-root>/_pipeline`), one command checks both (a file
is listed only in the manifest of the innermost of these folders that holds it). A file that the last run did not
write (a series "already done") is checked against the manifest of the run that wrote it, kept in `_superseded/`. A `work_dir` or
`analysis.output_root` outside `output_root` is checked by giving that folder too. By default the record embedded
in every OME-TIFF, PNG and PDF ends with the
run id, install id, start time and configuration hash of the run, as in 1.1.0, and `run.log` says
`identical bytes: off`. With `--identical-bytes` (or `IMPROC_IDENTICAL_BYTES=1`, which the worker processes of the FLIM
fits inherit) the record leaves these four out, and two runs of one version on the same sources with the same
settings and the same folders write the same bytes into every file of class `data`, whatever `tiff.threads` and
`--jobs` are; the
run records
(`run.log`, `run_config.used.yaml`, `source_hashes.csv`, `conversion_log.csv`, `<name>.conversion.json`, which holds
the conversion time) differ by design. The record still holds the software versions and `git_commit`, so the
same bytes need the same commit and the same answer of the check for local changes (`git_check` above); a check
that was not made records the commit without `-dirty`. The OME-TIFF's `UUID` is derived from the source's SHA-256, the series and the
version (since 1.2.0; random before).

Environment variables: `LMPROC_BF_JAR` (path of `bioformats_package.jar`) and `LMPROC_JVM` (path of the JVM library)
override the search, which looks only at fixed places in the environment whose Python runs (`lmproc/bf.py`; order in
`docs/INSTALL.md`, "Java and Bio-Formats for a pip installation"), then, for the JVM only, at JPype's default
(`JAVA_HOME`, then the system's Java) unless that Java lies inside another conda environment. A Java taken from
outside the environment in this way is named in one line on standard error and recorded as
`jvm_found_by: jpype default` under `versions` in `run_config.used.yaml`. A variable that names no file is an
error.

## 3. Steps

### 3.1 `catalog` (`lmproc/catalog.py`, `dedupe.py`, `naming.py`, `constructs.py`, `channels.py`)

Reads the source folders (read-only) and the existing `<config_dir>/sessions.csv`.

1. **Walk and classify** every file. Classes: `raw` (vendor container with pixel data: `.vsi` with its `.ets` folder,
   `.lif`, `.oif` with its `<name>.oif.files` folder, `.oib`, `.oir`, `.czi`, `.nd2`, `.lsm`, `.ims`), `deconvolved` (stem ends with one
   of `deconvolved_suffixes`), `cs_projection` (cellSens projection saved as its own `.vsi`, stem matching
   `cs_projection.suffix_regex`), `header_only` (`.vsi` whose `.ets` pixel folder is absent or holds only the
   thumbnail and is complete; `.oif` without its folder `.oif.files`), `duplicate`, `derived_tif` (`.tif`/`.tiff` exported or edited
   by a person; classified by extension only), `unreadable` (Bio-Formats could not open it, or reads
   another `.czi` with it or instead of it because of the names, or one tile only of a `.czi` mosaic, or would give black planes because
   the planes of the `.czi` are not numbered from 0, or gives black, cut, moved or exchanged images of a `.czi`, since 1.4.1; message recorded, behind
   `the source file is incomplete: ...` when the file itself shows that it was cut short, since 1.4.0), `sidecar`
   (`.ets`, `.lifext`, files of a
   `.oif.files` folder) and `other` (since 1.4.1 a file of a microscope format that LmProc does not read, for example `.lof`,
   `.xlef`, `.dv`, `.zvi`, `.stk` or `.svs`, says so in `reason`, and a `WARNING` in `run.log` counts them).
   * Exclusions (`exclude_paths`, `exclude_dir_names`, `exclude_files`) match whole path components: `<x>/_temp` prunes
     `<x>/_temp/a` but not `<x>/_temp2`. The scan never enters `output_root`; that is a second safeguard, not a
     way to place the output inside a source folder, which the command line refuses (exit code 2, "outputs must not
     be written into a source folder"). Folder names (`exclude_dir_names`) match case-insensitively on every
     platform; paths (`exclude_paths`, `exclude_files`) are case-insensitive on Windows only.
   * Folders that cannot be listed are recorded in `access_denied.csv` and `run.log`; they are not treated as absent.
     Since 1.4.1 the same holds for a link to a folder outside the sources, which is not followed: name its target under `sources`, or
     the link under `exclude_paths`. A link to something that is not there is named too (exclude it with `exclude_files`). Where `output_root` holds a source folder, the folders below that source are left out,
     `run.log` says so and the exit code is 1. A path in `exclude_paths` or `exclude_files` that does not exist gets a WARNING line, and so does a folder in `exclude_paths` that lies in none of the sources. Another spelling of the same folder, such as the name of a share for a drive letter, counts as this folder.
   * A cellSens `.vsi` is, as a rule, a header and a thumbnail; the image is in the `.ets` files of the folder `_<stem>_`. A `.vsi`
     copied without that folder is `header_only` and listed in `missing_pixel_data.csv`, with the copy that was
     converted when a copy with pixels exists (`converted_copy`: the canonical copy, the file at the same place of the same session folder, or a file of the
     same name and content; up to 1.4.2 any file of the same name, known issue 474). A `.vsi` with its folder that is incomplete and gives the thumbnail only is
     `unreadable`, with exit code 1 (since 1.4.1).
2. **Duplicates by content** (`dedupe.py`). Backup copies can sit under the same root as the originals, so names and
   relative paths cannot reveal them. Rules, in order: (a) content key = SHA-256 over the sorted list of (relative path,
   size, SHA-256) of every pixel-bearing file of a container (`.vsi` + every `.ets`; `.oif` + its companion folder;
   `.lif` + `.lifext` when `duplicates.lif_include_lifext`); only containers whose total size collides are hashed;
   (a2) same pixel files with a different header (`duplicates.by_pixels`); (b) same relative path below the session
   folder on several roots with different content: both kept and flagged (`same_rel_path: flag`); (c) series level:
   LAS X images present in another `.lif` (memory-block SHA-256, `lif_series`) and series with identical decoded
   planes in another container (`decoded_series`). A LAS X image that has a possible copy in another
   `.lif` and whose memory block, or that of the copy, cannot be hashed is not compared: it is kept, and
   `duplicate_check` in `catalog_series.csv` and a row `duplicate-check-not-done (kept)` in `<work_dir>/duplicates.csv`
   say why (since 1.4.0). Files with the same pixels and another pixel size are no copies: both are converted, and both sizes are in `duplicate_check` and in a `WARNING` (after 1.4.2, known issue 269; in 1.4.2 one of them was left out). So it is with tile 2 to N of a LAS X tile scan: only tile 1 is compared. Canonical copy: one that is
   complete before one that was cut short (since 1.4.1, known issue 209), then a `duplicates.prefer` path, then `rank_patterns`, then a name not matching `deprioritize_name_patterns`, then a path
   without a `backup_patterns` component, then the shortest path, then source-root order. Hashes are cached in
   `<work_dir>/content_hashes.csv` (key: path, bytes, mtime_ns); `hash_seed_manifest` can pre-fill the cache.
3. **Series.** Every candidate is opened with Bio-Formats (one series per pyramid; the smaller resolution levels of an
   `.ims` with fewer Z planes than the image are series of their own) and each series is recorded: dimensions, dtype, RGB,
   pixel sizes, vendor channel names, timestamps. An 8-bit RGB series of at most 1024 px with Z = T = 1 that has no pixels of its own (no `.ets` file; since 1.5.0, known issue 708) in a `.vsi` that
   also holds a series that is not of this kind is the cellSens overview and is classed `thumbnail` (skipped), and so is such a picture of
   the slide or its label in a `.czi`; a `.vsi` that holds only such series is `header_only`. In every other format, and for the images
   of a `.czi`, a small colour image is converted like any other (since 1.4.1, known issue 194). LAS X analysis products inside a `.lif` (`lasx_derived`) are listed, not
   converted: an image element nested below another image element in the LIF XML (the FLIM-analysis children of an
   acquisition), or a top-level image whose name matches `lasx_derived.name_patterns` (default: name ending in `
   separated` or ` separated <n>`). Each is listed in `derived_not_reprocessed.csv` with its parent acquisition. Since
   after 1.1.0 each series also records, for the check of the pixel size in `convert` (section 3.2, step 3 (f)), a vendor
   pixel size read without Bio-Formats' pixel-size code (`vendor_pixel_size` in the `enrich` column of
   `catalog_series.csv`, with its source, its convention and the axes not checked): for a `.lif`, X and Y from the image's
   own LAS X `DimensionDescription` (`Length` in `Unit` / (`NumberOfElements` − 1), read with liffile;
   `lmproc.catalog.lif_vendor_pixel_size`; X is DimID 1, and Y the first of DimID 2, 3 and 4 in the listed order, as
   Bio-Formats (8.0.0 and 9.0.0) assigns them, so the image Y of an XZ scan is its Z, checked on the three XZ scans of a public file),
   and since 1.4.1 Z from the dimension of the planes by the same rule; for a `.vsi` (since 1.4.1), X, Y and the step in Z of the image that belongs to the stack folder, with their units, from the list
   of images in the `.vsi` itself (`lmproc.vsi_pixel_size`; up to 1.4.0 the `Calibration` entry, which Bio-Formats reads itself); for an `.nd2` (since 1.4.1), the calibration, whether the image is calibrated
   at all, and the step of the Z loop, read with nd2 (`lmproc.nd2_pixel_size`), or the resolution and spacing in micrometres that ImageJ wrote, where the `.nd2` is a TIFF file (after 1.4.2); for a `.czi` (since 1.4.1), X, Y and Z from `Scaling/Items/Distance` in the metadata of the file, read without Bio-Formats (`lmproc.czi_pixel_size`), but
   none for the photos of the label and of the slide; and, since 1.4.1, for an `.lsm`, X, Y and Z from `VoxelSizeX`, `VoxelSizeY` and `VoxelSizeZ` of the TIFF tag 34412
   (`lmproc.lsm_pixel_size`); for an `.oif` or `.oib`, (`EndPosition` − `StartPosition`) / (`MaxSize` − 1) of the axis that is the X, Y or Z of the image, from the text of the file as Bio-Formats
   passes it on (`lmproc.oif_pixel_size`); for an `.oir`, `imageInfo/phase/group/channel/length` for X and Y and the step of the axis `ZSTACK`, from the last settings in the file, where
   Bio-Formats takes the first (`lmproc.oir_pixel_size`). An axis that is no length, such as the rows of a line scan, or for which the file states none, is named with the reason (`no_length`); rows that are no length have an empty `physical_size_y_um` in the catalogue too (since 1.5). This value fills no OME field; only the cellSens
   entry still fills an empty X and Y as before.
4. **Channel roles and colours** (`channels.py`), from vendor metadata only; pixel values are never looked at.
   Roles: `TL` (transmitted light, grey), `FL` (fluorescence, pseudocoloured, enters merges), `FLIM_AUX` (Leica
   lifetime-contrast gated intensity and mean-arrival-time maps; kept in the OME-TIFF, excluded from merges), `RGB`
   (colour camera, written as is; in an `.nd2` the three channels Blue, Green and Red of one picture, since 1.5) and `UNKNOWN` (not recognised: grey only, never merged, flagged for a person).
   * cellSens: the name that the `.vsi` states with the number of the channel (`lmproc.vsi_channels`, since 1.5.0; before, and where that list cannot be read, the k-th `Channel name #k` of
     Bio-Formats, known issue 707), against the regular-expression table `NAME_RULES`. When fewer names than channels are given and the file does not show whose they are, no channel gets one, with a `WARNING`.
     A name that holds a fluorophore and also `trans`, `TL`, `phase` or `PH`, such as `GFP trans-Golgi` or `PH-GFP`, can be
     fluorescence or the transmitted light beside it: since 1.4.1 it is UNKNOWN (up to 1.4.0 it was TL). The same table is used for the
     channel names of `.czi`, `.nd2`, `.ims` and other formats. When the name says nothing (`Ch1-T1`), the display colour that an `.ims`, `.lsm`,
     `.czi`, `.oir` or `.nd2` states for the channel gives FL in that colour since 1.5, and `rule` says `display colour of the file`. It proves no dye.
     `Ph`, `phase`, `trans`, `chl` and `uv` count as words of their own only, and pH, phosphohistone H3 and the phases of the cell cycle are no transmitted light (since 1.5, known issue 602).
     A weak word for transmitted light beside a colour that the file states gives UNKNOWN and a `WARNING`.
   * FluoView `.oif`: the `[Channel k Parameters]` block; `LightType` `Transmitted Light` or a `TDn` detector gives TL;
     otherwise `DyeName` against the table; no usable dye gives UNKNOWN (never guessed from the laser line).
   * Leica `.lif`: the image's own `ChannelDescription` entries in the raw LIF XML (read with liffile, because
     Bio-Formats does not expose them; a recursive search would also return the entries of nested child images).
     `Trans PMT` gives TL; `ChannelType` `MeanArrivalTime` or `DigitalGatingMode` `Lifetime Contrast` gives FLIM_AUX;
     otherwise FL, coloured by the dye setting (`DyeName`) against the table, with the acquisition LUT only as a
     fallback when no dye is set or the table does not know it (rule `no-dye` or `dye not in the table: <dye>`; a grey or absent LUT then gives UNKNOWN). The rule `no-dye` means that the
     `ChannelDescription` names no dye. A file of LAS X 3 and older can name one in its settings: `convert` writes it into the OME-TIFF as the
     name of the channel, and the picture still has the colour of the LUT, so a nuclear dye can be green. Compare the names in the OME-TIFF
     with the colours before you describe such a picture. Reason: LUTs chosen at the microscope can
     differ between sessions, so colouring by LUT would make one colour mean different channels in different images.
     The k-th Bio-Formats series of a name belongs to the k-th LAS X image of that name in file order; names are
     compared without leading and trailing spaces of each path component (`naming.resolve_image`, the one resolver
     also used by `analyse`). A tile scan is one LAS X image with a tile dimension that Bio-Formats lists as one
     series per tile: tiles 2 to N inherit the channel descriptions of tile 1 of the same scan when the channel
     counts are equal (channel rule `lif-tile(t of N; channel descriptions of tile 1)`); where they differ, the rule
     reads `lif-xml-mismatch(0 descriptions vs C channels)` and the channels are UNKNOWN. The tile counts are used
     only when they add up to the number of series of that name. Columns `lif_entry` (k-th image of the name) and
     `lif_tile` (0 for tile 1) record the match; the LIF identifiers and duplicate detection stay with tile 1.
     When several images of a `.lif` have the same path, each has its own channels, and the column `lif_images_of_name` says how
     many there are. That needs liffile 2026.10.3 or later; `environment-lmproc.yml` has 2026.12.12 since 1.5. An older liffile gives only one
     of them, and which one is not known: none is taken for any of them then (since 1.4.1), their channels are UNKNOWN, `lif_entry` is −1, and they are never a duplicate.
   * cellSens projections store no channel names; their channels are UNKNOWN unless `csmip.py` proves that the
     channel count and order equal those of the projected parent (every channel's pixels equal the parent MIP in at
     least `cs_projection.inherit_min_equal_fraction` of the pixels, unique best match). Only names are inherited; the
     role stays UNKNOWN and the PNGs stay grey. Decisions: `reports/csmip_channel_names.csv`.
5. **Dates** (`naming.py`). cellSens `Creation time (UTC)` and the LAS X UTC acquisition time are converted to the
   configured `timezone` before the calendar day is taken (an evening acquisition in a time zone west of UTC is
   otherwise filed under the next day). FluoView `ImageCaputreDate` (vendor spelling) is local time and is used as is.
   The time of a Zeiss `.lsm` is `Sample0Time` in its scan settings, which is the clock of the microscope's computer, so it is used as is, too
   (since 1.4.1; Bio-Formats 8.0.0 gives it 5 hours too late, and up to 1.4.0 it was taken as UTC; known issue 164).
   Deconvolved files carry the time the deconvolution was run, so they inherit the date of their raw parent (same stem
   without the suffix); cellSens projections inherit the date of the image they project. The parent is the file of that name in the
   same folder (for a duplicate, its copy in the catalogue). When none lies there, it is the only one of that name in the nearest folder
   of the same session folder, if X and Y are equal, or the only one in the other session folders, if X, Y, C, T and (for a deconvolved
   file) Z are equal and the name is not one that microscope programs give by themselves (`Image_01`, `Snap-12`). Of several in the
   nearest folder that are of one day, it is the one that lies in folders of the same names (`raw/slideA` for `decon/slideA`); when the file that
   lies there cannot be read, none is taken. Such a parent in another
   folder is stated in `date_source`, and a `WARNING` in `run.log` names both files. A parent that is more than a day younger, or more
   than one, is none: `date_source` is then `metadata(deconvolution-time;no-parent)`, the image is filed under the day on which it was made itself, with
   the names of that day, and a `WARNING` names it when the sources hold an image of the name of its parent. A projection of a deconvolved image for
   which no raw image was found inherits the date of the raw image that these rules give for the projection itself. (Since 1.4.1. Up to 1.4.0 the first image of
   that name in the session folder was taken, or the only one in all of them, so the date could be that of another image.) Dates written in file or
   folder names are parsed only to cross-check (`name_date_agrees`, `folder_date_issues.csv` with status
   `FOLDER_DATE_MISMATCH`), never to correct. Undated series: (1) a LIF child takes its parent acquisition's date;
   (2) otherwise, if every dated series of the same container has one local date and
   `undated.inherit_container_date` is true, that date; (3) otherwise `action = hold:NODATE` (not converted), listed
   with status `NODATE`. With `undated.action: convert` such a series is converted into a `NODATE_` folder instead
   and is still listed with status `NODATE`; only dated images take part in the `FOLDER_DATE_MISMATCH` check.
   Since 1.4.1 every run names the undated series that it does not convert in a `NOT CONVERTED` line of `run.log`; the exit code does not count them,
   because `undated.action: hold` asks for it.
   Bio-Formats gives no date for an `.ims` of Imaris 5.5 (HDF5) so a folder of
   such files needs this setting. It gives none for a Nikon `.nd2` either; since 1.5 LmProc reads the beginning of the recording from the file itself (`lmproc.nd2_facts`).
6. **Output folder names** `YYYY_MM_DD_<Org>_<description>`. The organism code is proposed from path tokens with the
   vocabulary of `naming.organisms` (`Mx` = tokens of more than one code, `Xx` = none) and confirmed by a person in
   `<config_dir>/sessions.csv` (columns `organism_confirmed`, `description_confirmed`). A confirmed code is two
   letters, the first a capital (a code of `naming.organisms`, `Xx` for none or an unknown organism, `Mx` for more
   than one); any text other than an empty cell confirms the row and is used in the folder name as written (the
   code, unlike the description, is not cleaned, so use letters only), and the cover page of the combined PDF
   names the organism only for a code of two letters. The description is the session
   folder's own name with date and organism tokens removed (the user's words); names shorter than four characters are
   extended with the words with which all file names begin. A folder whose name holds no word is `images`; when its name is a number
   that is not a date, or its images are undated, the number is the description (since 1.4.0), so that such folders do not
   share an output folder. A file directly in a source folder (no session folder) is its
   own session, named after the file's stem (`name_session_rule` `own-file`); two such files share an output folder
   only if their stems give the same description. If an image's own session folder is dated with a different date,
   the description comes from the one session folder whose name carries the acquisition date
   (`name_session_rule` `folder-named-for-date`; since 1.4.2 a `WARNING` names such images and both folders, and since 1.5 `folder_date_issues.csv` has a row `FILED_UNDER_OTHER_FOLDER`; known issue 473). Rows without
   `organism_confirmed` carry `status = TODO: organism not confirmed by owner` in `sessions.csv`,
   `sessions_status.csv`, `worked_up_images.csv` (`naming_status`) and `run.log`. Confirmed rows are kept on every
   re-run, also when their folder is absent from the current catalogue (`in_current_catalogue = False`).
   Since 1.4.1 the column `catalog_version` names the version that wrote a row. The names that were confirmed for
   Zeiss `.lsm` images up to 1.4.0 are put under the day that these images have now, when all images of the row had the same names. Where that is not
   certain, because they had different names or some had none or are new in the first run, for example, nothing is confirmed in the row any more and a WARNING
   names it. The column `confirmed_up_to_1.4.0` gives the day and the names of before, and `sessions_up_to_1.4.0.csv` is the table as it was. Images that are
   not there in the first run are compared when they come back, with the list `lsm_names_up_to_1.4.0.csv` ([UPGRADING.md](../UPGRADING.md), entry 100). Keep
   these columns and this list. An image that is added later gets the confirmed names of the row of its session and day, as before, unless 1.4.0 would have
   put it into a row with other names: then nothing is confirmed in the row any more and the WARNING names it. Run `catalog` once before you write names: a table
   that was written by hand before the first run counts as one of 1.4.0, and all its rows for sessions with `.lsm` images have to be confirmed once more.
   Since 1.4.1 a table that a spreadsheet program has saved is read too: with semicolons or tabs between the cells, and with
   dates in another form when they can be only one day (`run.log` lists them). A date that can be two days (`1/5/2030`) or none, two
   confirmed rows for one session and date that differ, and a table that is not UTF-8 stop the run with exit code 1 before any file
   is read; the message names the rows. Of two rows for one session and date the confirmed one counts, and what the other holds in columns of your own is added to it. A session folder that is itself
   named as a date (`2030-01-18`) and stands in the table as `1/18/2030` is found again; where the changed name has no `/`, or is a
   number (`7` for `007`), a WARNING names the row and the folder.
7. **Sample annotation** (`constructs.py`, section `constructs`). A text label per series (`construct`,
   `construct_source`, `construct_window`, `construct_fp_channel`) from dated windows over the acquisition date (start
   inclusive, end exclusive, `null` = open) and path rules inside a window, most specific level first: image name in a
   multi-image container, file name, sub-folders (deepest first), session folder. Two different primary labels at one
   level give `AMBIGUOUS: <a> / <b>`. The annotation never changes pixels, roles or colours.
8. **Names and paths.** Output base names are unique in a folder: clashes get the cleaned parent-folder name as a prefix,
   then a copy tag. A series whose longest output path would exceed 250 characters (Windows `MAX_PATH` is 260) is held:
   `action` `hold:PATH_TOO_LONG`, a row in `path_too_long.csv` with the number of characters too many, a line
   `NOT CONVERTED` in `run.log` that says by how many characters to shorten `output_root`, `analysis.output_root` or both,
   and exit code 1 in every run that selects it. The other series are converted (since 1.4.0; before, one such series
   stopped the run). The length is that of the longest name of a PNG (with the names of the channels of the series), of an
   analysis file (below `analysis.output_root`, when it is set) or of a file in `meta/`. Temporary files and the copies in
   `_superseded/` can have longer names; they are written in the form that Windows accepts at any length (since 1.4.0).
   When every series to convert is too long, the run stops with the same advice, before anything is converted. Shorten the
   folder that the line names (or the descriptions in `sessions.csv`, which is already written) and run `catalog` again.
   With another description or a shorter `output_root` the folder of the session is a new one, so its series that are
   converted already are converted again and the earlier folder stays ([UPGRADING.md](../UPGRADING.md), entry 44, says how
   to keep them). A shorter `analysis.output_root` changes the place of the figures only.

Writes to `<work_dir>`: `catalog_files.csv`, `catalog_series.csv`, `access_denied.csv`, `excluded_paths.csv`,
`duplicates.csv`, `derived_not_reprocessed.csv`, `folder_date_issues.csv`, `missing_pixel_data.csv`, `path_too_long.csv`,
`content_hashes.csv`; to `<config_dir>`: `sessions.csv`. **Review `sessions.csv` and re-run `catalog` before
converting**: the folder names are fixed from it.

### 3.2 `convert` (`lmproc/convert.py`, `verify.py`, `bf.py`, `csmip.py`)

For every series with `action == convert` (after `--match`, `--match-base`, `--limit`):

1. **Metadata.** The OME-XML that Bio-Formats builds from the vendor file (original-metadata population on) is reduced
   to this one image; `<MetadataOnly/>` is replaced by one `TiffData` per IFD (IFD i = Bio-Formats plane i) with UUIDs.
   Fields Bio-Formats left empty are filled from vendor keys the catalogue parsed: channel names, display colours,
   physical pixel size, acquisition date, and a meaningful image name in place of a generic one. Non-empty fields are
   never overwritten, with these exceptions (and a pixel size replaced on a mismatch only where the configuration asks
   for it, step 3 (f)): since 1.4.1 **a pixel size that is no length** is taken out, in every format, and **the pixel size of some `.czi` images** is corrected or taken out (step 3 (f)); the image name that cellSens gives to every image of a kind (`macro image`) is
   replaced by a meaningful one. **cellSens emission wavelengths.** Since 1.5.0 they are read from the `.vsi` by the number of the channel, as the names and the exposure times are (known issue 707). What follows is done where the file does not state them so. Bio-Formats (8.0.0 to 9.0.0) maps the vendor list
   `Channel Wavelength Value #1..k`, which cellSens writes for fluorescence channels only, onto channels 0..k−1; when a
   transmitted-light channel comes first, every wavelength is shifted by one channel. When the length of the vendor
   list equals the number of non-TL channels, the list is re-assigned to those channels in order and the TL channel's
   wavelength is cleared; each change is listed (`EmissionWavelength(corrected)`). **Dyes and laser lines of confocal
   `.lif` images** (`lmproc/lif_channels.py`, since 1.4.0; known issue 101). Bio-Formats (8.0.0 and 9.0.0) collects the dyes of all settings
   that are stored with an image, first those of the setting that was open when it was saved, and gives them to the channels in
   that order; in a sequential scan they are then mostly one or more channels off. The excitation wavelengths go wrong in
   another way. LmProc reads both again from the setting of the sequence of each channel. The sequence is that which LAS X 4
   writes beside the channel (`SequentialSettingIndex`); where the file writes none, as most files of LAS X 3 and older, the k-th
   active detector of all sequences is channel k. This is accepted only when their number is that of the channels and, in a scan of
   more than one sequence, the colour table of every channel is that of its detector, where the setting names one. An excitation wavelength is written only when one laser line was on in that sequence, and the link to
   another laser (`LightSourceSettings`, with its attenuation) is taken out. Where the file
   does not show which channel is which, for example in an image that LAS X computed, the values of Bio-Formats are left out.
   Each change is listed (`Name(corrected)`, `ExcitationWavelength(corrected)`, `LightSourceSettings(removed)`), `lif_channel_check` in the
   conversion record says how the channels were read, and `run.log` has a line `note`. **Light of `.oir`, `.lsm`, `.oib` and `.oif` images, objective of a `.vsi`**
   (`lmproc/light_sources.py`, since 1.5; known issues 560, 561 and 571). Bio-Formats (8.0.0 and 9.0.0) gives the two edges of the detection band of an `.oir` channel as its
   excitation and emission wavelength. The excitation wavelength is that of the laser which the file names for the channel, and only when this laser was on; the emission wavelength is taken
   out, and both are when the channels of the file and of the image do not match. A laser of an `.lsm` has the wavelength in its name, and none when the name states none or
   several. In an `.oib` or `.oif` the link of a channel to a laser of another wavelength than its own is taken out. The objective of a `.vsi` is the first name that cellSens writes; the names after it are filters and mirrors.
   **Times** (`lmproc/plane_times.py`, since 1.4.1;
   known issues 93, 104, 105, 152, 164, 241, 451, 566 and 567). `DeltaT` of the planes of an `.oir` time series is the time in the first frame of the time point,
   counted from the first one, and only when it fits the date of that frame to 0.1 s. `ExposureTime` of a `.czi` is the one under
   `Information/Image/Dimensions/Channels` of the file (nanoseconds), and only when their number is that of the channels; that of an `.nd2` is the one in the setting that the file records for the channel. `DeltaT` of a `.czi`
   is left out for all planes of the image when one is more than two days before the start, more than ten years after it or not a finite number, or when a time series has the same times at all
   time points; the second does not hold for a file with several phases (axis H), which are time points for Bio-Formats. The time between two
   time points of an `.lsm`, `.oif`, `.oib` or (since 1.5) `.lif` is the mean of the times between the planes, and there is none when these differ clearly. Each tile of a `.lif` tile scan has its own date and
   times (since 1.5; Bio-Formats gives those of the first tile to all): they come from the time stamps of the frames, when those of the first tile are what Bio-Formats gives; otherwise the values stay and the record says that they are those of the first tile. What the file does not prove is left out, and
   each change is listed (`Plane.DeltaT(corrected)`, `Plane.ExposureTime[C0](removed)`). A provenance record (source path,
   SHA-256 of every source file, versions, time, sample annotation, channel-name inheritance) is embedded as an OME
   `CommentAnnotation` (namespace `lmproc/provenance`).
2. **Pixels.** Bio-Formats decodes each plane; the bytes are hashed (SHA-256 in C order) and written by tifffile:
   zlib (Deflate) compression at `tiff.zlib_level` (lossless at every level), `tiff.tile`-px tiles when the longer side
   exceeds `tiff.tile_above`, BigTIFF when the uncompressed series exceeds `tiff.bigtiff_above_gb` GB, the UTF-8 OME-XML
   in the first IFD's ImageDescription. Tiled planes are read in full-width row bands, so memory use stays bounded on
   large overview scans (at most 256 MB of a tiled plane are read at once); band-wise hashing gives the same digest as hashing the whole plane. Nothing is rescaled or
   cast: dtype, bit depth and every value are preserved.
3. **Verification.** The file is written to `tif/_staging/` under its final name (Bio-Formats treats a file as
   OME-TIFF only when the UUID FileName in its XML matches). Then (a) tifffile reads every IFD: count, dtype, Y/X size and
   SHA-256 per plane must match, and the OME-XML of the file is parsed: its channel names must be the names
   written and each pixel size (X, Y, Z) that the source has must be there with the same value (relative tolerance
   1e-9, after conversion to micrometres; XML that cannot be parsed fails); (b) Bio-Formats reads the file as OME-TIFF:
   series count, dimensions, channel names, pixel sizes with the same rule, SHA-256 per plane; (c) the OME-XML schema
   check of step 1 must have passed. Before 1.1.0 the pixel size was recorded but did not decide the result, and tifffile's
   read-back did not compare channel names. A pixel size in a unit that has no fixed length (`pixel`, `reference frame`)
   is recorded under `physical_size_units_not_compared` and not compared.
   Since after 1.1.0: (d) the **check of the write** (`ome_xml_write_check`): the OME-XML block (ImageDescription of
   the first IFD) is read back from disk as raw bytes and must equal, byte for byte, the text given to the writer,
   after removing the one trailing NUL byte that ends a TIFF ASCII field; the SHA-256 of both is recorded. It shows
   that the file holds the text the writer was given, not that the text agrees with the source. Both read-backs
   also compare with the source, under `pixel_facts`, the dimension order, significant bits, time increment (in
   seconds) and the unit of each physical size and of the time increment (a fact that a reader does not expose is
   recorded as not compared, never as passed); the Bio-Formats read-back counts the IFDs of the file with its TIFF
   parser (`ifd_count`), which the OME-XML does not show; the tifffile read-back fails when the number of channel
   names differs (`channel_count`).
   Since after 1.1.0: (e) the **second decode of the source** (`second_decoder`): for a Leica `.lif`, liffile (a
   Python library that shares no code with Bio-Formats and is by the author of tifffile; what the three readers
   share is listed at the end of this section) decodes every plane of the series again, one plane at a time, and
   each plane must give the SHA-256 that Bio-Formats gave, with the same data type and sizes. The liffile image is
   found by the LAS X UniqueID that the catalogue recorded, else by its LAS X path and occurrence, as the catalogue
   pairs them. A difference fails the conversion; the record lists each differing plane (index, Z, C, T) with both
   digests (`status` `MISMATCH`). Recorded as `not compared`, with the reason, and neither passed nor failed: every
   format without a second decoder; an image that liffile does not give as the same planes (a FLIM histogram); an image found only by its
   path whose sizes differ (the pairing may be wrong); images of the same name of which liffile gives another number than
   Bio-Formats; and a file or image that liffile cannot decode. Since 1.4.1 tile scans (tile k with the k-th Bio-Formats
   series of the scan), wavelength scans (Bio-Formats counts the wavelengths as time points) and line scans over time are
   compared too. Bio-Formats 8.0.0 and 9.0.0 give wrong pixels for a tile scan whose width is no multiple of 4 pixels and for colour
   tiles that are stored red first, and put the planes of a wavelength scan at several Z positions in a wrong place when the
   file stores them wavelength by wavelength: such images fail now (`FAILED_VERIFICATION`). For a Nikon `.nd2` (since 1.2.0), the nd2 package (Python, by Talley
   Lambert, BSD-3-Clause; see the end of this section) decodes the planes again in the same way. A file with this ending that is a TIFF file, as ImageJ
   saves it under the old name, is read with tifffile, directory k as plane k (after 1.4.2, known issue 440). Bio-Formats
   series k is nd2 position k (a file without positions has series 0 only). A frame of nd2 holds every channel of
   one T, position and Z; Bio-Formats channel c is nd2 channel c (an RGB channel as one plane of three interleaved
   samples), or, for one RGB channel that Bio-Formats gives as three channels of one sample, component c. nd2
   reads each frame where the file's chunk map places it and steps along the rows by the row length that the file
   records (`widthBytes`); Bio-Formats computes that padding instead, wrongly for some files up to 8.2.0 (known issue
   25). When the file holds other numbers of planes, time points, positions, pixels or values per pixel than Bio-Formats gives, the
   series fails (since 1.4.1, known issue 176). Of a recording that was stopped, the outermost loop states more steps than the file holds: it is left
   out here, and the loops inside it are compared. When Bio-Formats gives T time points of one position as T series, series k is compared with time
   point k, and the record says so. Recorded as `not compared`, with the reason: a recording that was stopped and has no such fault; a loop other than
   T, position and Z; several RGB channels in one file, whose order in Bio-Formats is not
   known; and a file that nd2 cannot open or decode. When nd2 or h5py finds another data type in the file than Bio-Formats gives, the
   values are compared (`data_types` names both types), and the series fails when a value is another one, as a negative number that
   comes out as a large one (since 1.4.1, known issue 196). The record names the pairing
   (`match` `position`, `channel_pairing`) and the sizes nd2 gives (`nd2_sizes`); a differing plane is listed with
   `nd2_sha256`. For an Imaris `.ims` (since 1.4.0), h5py (Python, on the HDF5 library; see the end of this section) reads
   the planes of resolution level 0 from the HDF5 datasets that the Imaris 5.5 layout names
   (`DataSet/ResolutionLevel 0/TimePoint t/Channel c/Data`). A dataset can be larger than the image, because Imaris stores
   whole chunks: the image sizes are taken from the attributes of each channel (`ImageSizeX`, `ImageSizeY`, `ImageSizeZ`), with which those of
   `DataSetInfo/Image` must agree, and only that part is compared.
   When the attributes and the data sets agree on a size and Bio-Formats gives another one, or fewer time points or
   channels, the check fails (`MISMATCH`): Bio-Formats can take the size of a second data set for the first (known
   issue 27), and the output is then a part of the image or has pixels that the file does not hold. When attributes and
   data sets do not agree with one another, nothing is compared, and the reason is recorded; when Bio-Formats does not
   have the size of the data sets either, a `WARNING` says that a part of the image can be missing. A time point or
   channel without a data set was never recorded (the acquisition was stopped, also inside a time point): its planes must
   be zeros, are counted in `planes_not_recorded` and named in a `WARNING`, and the other planes are compared. After
   1.4.0 the smaller resolution levels are compared too: Bio-Formats gives those with fewer Z planes as series of their own,
   and such a series is paired with the one level (`DataSet/ResolutionLevel k`) that has its sizes (`ims_resolution_level` in
   the record). Also recorded as `not compared`, with the reason: a series whose sizes no level or more than one level has,
   a layout that is not this one, a compression filter that is not installed,
   and a file that h5py cannot read. **Planes of zeros of an `.ims`** (after 1.4.2, known issue 90): Bio-Formats from 8.1.0 to
   9.0.0 can give zeros for planes that hold an image, because of a fault in the cache of its Imaris reader. `convert`
   switches that cache off (`lmproc.bf.imaris_cache_off`) and records it (`bioformats_imaris_cache`). When no second
   decoder compared the series, it fails its verification if whole planes are zeros (`zero_planes_not_confirmed`), or if
   the file is compressed with a filter that HDF5 does not have itself, such as LZ4, of which Bio-Formats can give a part as
   zeros (known issue 91), or if another release of Bio-Formats than the one that `get_bioformats` installs read it ([UPGRADING.md](../UPGRADING.md),
   entries 60 and 73); with `second_decoder.enabled: false` these three are only a `WARNING`, but a series that was not
   compared fails all the same if every plane is zeros, or if the cache could not be switched off. `lmproc verify` applies the same rules to its source. The record holds the sizes (`ims_sizes`), the filters, and how many chunks of the image the file
   holds (`chunks_in_planes`) and does not hold (`chunks_not_stored`). HDF5 gives the fill value, as a rule 0, for a chunk
   that was never written, and so does Bio-Formats: the two agree on such planes. When there is one, a `WARNING` in
   `run.log` and the column `second_decoder_reason` say so: look at the image. For a Zeiss `.czi` or `.lsm` and an Olympus
   `.oib`, `.oif`, `.oir` or `.vsi` (after 1.4.2), the readers, the pairing of the planes and what is not compared are described at the
   end of this section. The key `second_decoder.enabled: false`
   switches the second decode off; each record then says so. A series that no second decoder compared (any other format,
   the second decode switched off, or no pairing) is "not compared" and passes when every other check passes (an `.ims` with
   planes of zeros or with LZ4, or that another release of Bio-Formats than 9.0.0 read, does not, see above for the rules with the second
   decode switched on and off); `run.log`
   counts these apart ("convert: second decode of the N series ok or already done: compared and equal A, not compared B"),
   and so do `summary.json` (`second_decode_of_series_converted_ok`) and `conversion_log.csv` (column `second_decoder`).
   Since 1.4.1 each run of `convert` also names, in a `WARNING` for each reason, the images of every format with a second decoder that it
   did not compare, those of earlier runs included: their pixels rest on Bio-Formats alone. The exit code does
   not change, and no line comes for images converted with the second decode switched off.
   Before this, the decode of the source was checked only by the separate tool `crosscheck_lif`, and a decoding fault of
   Bio-Formats passed both read-backs, because Bio-Formats both decoded the source and was one of the two readers. Since
   after 1.1.0: (f) the **check of the pixel size against the vendor metadata** (`pixel_size_check`): the X and Y pixel
   size that Bio-Formats gives (for an `.ims` X, Y and Z) is compared with the vendor value that the catalogue read
   without Bio-Formats' pixel-size code (section 3.1, step 3; since 1.4.1 for every microscope format, and Z too): for a `.lif`, the LAS X dimension description (length / (N
   − 1)), from the LAS X XML as liffile reads it from the file and parsed with Python's `xml.etree` (Bio-Formats parses
   the same XML with the Java parser `javax.xml`); for a `.vsi`, the list of images in its bytes, by the number of the stack folder, because Bio-Formats 8.0.0 gives a folder the size of another
   image when one is missing (known issue 146; `lmproc.complete` refuses such a file before);
   and, since 1.4.0, for every series of an `.ims`, the length of the image that the file states (`DataSetInfo/Image`,
   `ExtMin`, `ExtMax` and `Unit`, read with h5py) / the number of pixels of the series, because Bio-Formats (8.0.0 and 9.0.0) can give
   a smaller resolution level the pixel size of the full image, can take the length of another image in the file, and
   takes a length in nanometres for micrometres (known issues 64 and 65). Where the file states no length,
   a smaller level is compared with the size of the image itself (series 0): one that does not fit is a mismatch, and one that fits is not
   confirmed, as the image itself is not. Where h5py is not installed, no size is newly confirmed, and for X the reason names the size that follows from the image itself when it is another one. A `WARNING` at the end of the step gives the number of `.ims` files that are `ok` without this check or the
   second decode, also of those that 1.3.1 or earlier converted. An `.ims` whose unit is no
   length, such as `Pixel`, was never calibrated: the number is taken out of the metadata, the OME-TIFF has no pixel size,
   and there is no scale bar (`Pixels.PhysicalSize(removed)` in the enriched fields gives the reason). Since 1.4.1 each image of a
   `.czi` is compared with the one pixel size that the file states, in X, Y and Z. Three faults of Bio-Formats are put right before, when the file is opened
   (`lmproc/czi_pixel_size.py`): the calculated image of a localization microscope (PALM) gets the size of the camera pixels (known issue 128;
   `Pixels.PhysicalSizeX(corrected)`: the size that the file states, times size / stored size of the block; taken out where the blocks do not tell it), the photos of the label
   and of the slide get that of the scan (known issue 127; it is taken out), and 9.0.0, which ImProc installs since 1.5, gives a wrong size to scenes of different sizes,
   mostly in a file with an image pyramid (known issue 126; corrected). For an `.ims` or `.nd2` some sizes are put right in the same way
   (`lmproc/pixel_size_corrections.py`): a smaller level of an `.ims` gets 2, 4, 8 and so on times the size of the full image (known issue 156), a stack of Andor Fusion the step in Z that its settings state (known issue 155), and an
   `.nd2` that also holds a former calibration the valid size in X (known issue 147); an `.ims` that Imaris made from a Zeiss `.lsm` gets the size with all its digits, where Bio-Formats takes three decimals. A level that does not have the pixels of the full image halved is "not compared", or refused when its size is more than
   5 % off. Since 1.4.1 an axis has the outcome `no_length`, and its number is taken out (`Pixels.PhysicalSize<X|Y|Z>(removed)`; not with `convert.on_pixel_size_mismatch: ome`), when it is no length or
   the file states none (the rows of a line scan, a Leica snapshot, an `.nd2` that is not calibrated, the preview in a `.vsi`, an `.ims` of 1 µm in X, Y and Z), when the file states two sizes that differ, and when X or Y is 25.4 mm / 72 or / 96, the resolution of a screen
   (known issue 133). An axis passes (`ok`) when the relative difference
   |a − b| / max(|a|, |b|) is at most the tolerance of the format (`lmproc.verify.pixel_size_tolerance`, recorded
   with its reason): `.lif` 1e-9 (Z: 1e-5, because Bio-Formats takes it from another entry, `dblStepSize`, with other digits), measured on the 9 series to convert of the 5 public `.lif` files of
   `paper/demo/open_data_sources.json` (largest difference 2.0e-16, rounding) and on the maintainer's own files,
   the tolerance of the read-back comparison; `.vsi` 1e-9, measured on the maintainer's own cellSens files (48
   series, all within 1e-12). Public `.vsi` files exist (OME sample archive, folder `CellSens/evident`): three were
   converted after 1.2.0, and on the 6 of their 11 series with a vendor value X and Y agreed with a relative
   difference of 0; their licence was not established, so they are in no fetch script and the measurement is not
   repeatable from this repository (TODO: repeat on a public file whose licence allows it); `.ims` 1e-6 (0.05 up to 1.4.0),
   measured on 19 public files (difference 0 for the image itself after the corrections above, but for a file of 22 images, which is refused; both readers take the size from the same text); `.czi` 1e-9, measured on 119 images of 80 public files (difference 0 on
   all 295 axes, because both readers multiply the same text by 10^6); `.nd2`, `.lsm`, `.oif`, `.oib` and `.oir` 1e-9, measured on public files (the record gives the numbers). For X and Y the measurement is repeatable with
   `lmproc.tools.pixel_size_agreement` (section 3.6). Not checked, with the reason, and neither passed nor failed: Z of a single plane, which gets no Z step since 1.5 (known issue 617), an axis for which an `.ims` states no
   length, an axis without a value from one of the readers (a vendor value that fills an empty field is the only value),
   a file that the second reader cannot read, and every other format. **Since 1.4.1 an image whose X was not compared is not passed over in silence**: `run.log` counts and names such images at the end of the step, with a
   `WARNING`, also those that an earlier version converted, and the columns `pixel_size_x_check` and `pixel_size_x_note` of `conversion_log.csv` and the text of every PNG say so. Images of exactly 1 µm per pixel in X and Y are named too, because
   programs also write this number when they know no size. An image of an earlier version whose size is not the one that the file states is not taken as done (but for one that 1.4.0 kept with `ome` below, which a `WARNING` names): it is converted again, or it gets
   the status `WRONG_PIXEL_SIZE` when its source file is not there or is refused, in its record too, and no later step uses it. On a
   mismatch, `convert.on_pixel_size_mismatch` decides: `refuse` (default) leaves the result not verified (the pixels are
   still verified), `ome` keeps the Bio-Formats value, `vendor` writes the vendor value into the OME-XML over the
   Bio-Formats value (listed as `Pixels.PhysicalSize<X|Y|Z>(replaced on mismatch)` with the enriched fields) and the
   read-backs and the scale bar then expect and use that value (source `vendor_on_mismatch`). For a `.lif` both readers
   apply the same rule to the same stored length: the check finds a fault in decoding or parsing the length, or the option
   `leicalif.old_physical_size` (length / N); it does not check the calibration of the instrument. Pass moves the file
   into `tif/`; any failure puts it into `tif/_failed/` under the same name (up to 1.3.0 it was
   `tif/<base>.FAILED.ome.tif`, which can be the output of another source file; such a file of an earlier version is moved
   to `_superseded/` only when the record of the series names it and the catalogue gives that name to no series). The
   comparison functions of (a), (b), (e) and (f) are in `lmproc/verify.py` (those of (a) and (b) moved from
   `lmproc/convert.py` after 1.1.0, without a change in what they compare).
4. **Projections** for `render` are accumulated in the same pass: per channel the maximum over Z at the first time
   point and, for time series, over Z and T. Planes whose longer side exceeds `render.max_png_px` are block-averaged by
   an integer factor (for the PNGs only). The factor is never larger than the shorter side, so
   the PNG of a line scan with very few rows can be longer than `max_png_px` (since 1.4.1; up to 1.4.0 it had no PNG).
   An image that is converted already keeps its factor when `max_png_px` is changed: `render`
   names it in a `WARNING` (since 1.4.1), and `--steps convert,render --force` gives it the new size.

Writes `<output_root>/<folder>/tif/<base>.ome.tif` and, in `<folder>/meta/`: `<base>.conversion.json` (status,
`output_bytes` and `output_sha256` of the OME-TIFF as it was left, verification, plane map `plane_zct`, `plane_sha256`, enriched fields, `physical_size_written` (per axis the pixel
size in the OME-XML in micrometres and its source: `bioformats`, `bioformats_corrected` for a `.czi`, `.ims` or `.nd2` whose value was put right when the file
was opened (the value of Bio-Formats is with the enriched fields), `none` for one that was taken out, `vendor` for a vendor value that filled an empty
field, `vendor_on_mismatch` for a vendor value written over the Bio-Formats value with
`convert.on_pixel_size_mismatch: vendor`, or `none`), `verification.pixel_size_check`, writer, timings, versions),
`<base>.original_metadata.json` and `<base>.proj.npz`. Source files (`.vsi` and every `.ets`, `.lif`, ...) are hashed
once per run and appended to `<work_dir>/source_hashes.csv`. Needs Java and the Bio-Formats jar.

**Incomplete source files** (`lmproc/complete.py`, since 1.3.1). Bio-Formats can return zeros for bytes
that a file does not hold, and every comparison with that reading passes. So `convert` first asks the source file
itself, without Java and by reading a few small parts of it:

* `.lif`: the chain of its blocks, and that every memory block with pixel data that the XML text names is there; `.lsm`:
  every image file directory and the place of every strip, and since 1.4.2 that the 48 bytes with which many files end begin
  where the pixels end; `.czi`: the subblock directory, the metadata, the last 32 subblocks and, since 1.4.2, the attachments; `.nd2`: the index (chunk map) that the last 40 bytes name, and without it the chain of all chunks (an
  `.nd2` that is a TIFF file inside is checked like an `.lsm`, since 1.4.1); `.ims`
  (since 1.4.0): the end of all data that the head of an HDF5 file gives; `.oir` (since 1.4.1): the length of the file and
  the place of its index, which its head gives (after 1.4.2 also for each further file of a recording in several files, `name_00001` and so on); `.vsi`:
  the tile table of every `.ets` file (below `_<stem>_` at any depth, also in a folder that is a link; names that
  begin with a dot are left out).
* A `.czi` can be one of several files of one recording: `Exp.czi`, `Exp (1).czi` and so on (since 1.4.1). Bio-Formats fills one image from all of them, so each file is checked, and the worst result holds for the image: a file that was cut short makes it
  *incomplete*, and one that ends in zeros gives a `WARNING` (known issue 251). A later file without the
  first one beside it, a file whose list of blocks names a part that is not there, and files between whose part numbers one is missing are
  *incomplete*, and the reason names the missing file, or its number when a file of that name is there; so are the files of a mosaic when a tile of a scene is in none of them and a later tile of
  this scene is (known issue 240). One file alone with such a gap is converted with a `WARNING`. A file that holds fewer channels, Z positions, time points, scenes or tiles than its
  metadata state is converted with a `WARNING` and `source_check_note` (an image that is already there keeps the note of the version that made it; the `WARNING` and `source_checks.csv` are new in each run): the others can be in a file that is missing, or the recording
  was stopped, or only a part of it was exported. So is a file without some of the planes that its channels, Z positions and time
  points make, or without some tiles of a plane, as when the recording was stopped within a stack: Bio-Formats gives black planes and
  black tiles for them. In every format, an image of which some planes hold nothing but zeros is named at the end of `convert` and in
  `source_check_note` (since 1.4.1): they were never recorded, as in a `.lif` that was stopped, or nothing was seen there. Not found is a missing file, the last one or, when each
  file has an identifier of its own, any other, that held only tiles at the end of a scene, when another scene has all its tiles: the metadata state only the highest number
  of tiles, and a scene can have fewer. Count the files of a divided recording after you copied them. An image that was made without a file of its recording is made again when that file lies beside the others.
  When the first file was the missing one, the images of the later files stay, and a `WARNING` names them: the image of the whole recording has the name of the first file. A later file that Bio-Formats reads alone because of its name, although the first one is beside it, is `unreadable` (`Exp (1) 63x.czi`, or `Exp (63x)(1).czi`
  beside `Exp (63x).czi`).
  An exact copy beside a file is no part of the recording, and each scene, acquisition, view and phase is looked at by itself. Tiles that are numbered on from scene to scene have no gap; when such files
  do not state their numbers, a `WARNING` asks to see that all are there, because what is left of a recording can look so; and when it also has several
  phases, views, illuminations, rotations or acquisitions, a recording of several files is refused, even if it is whole. Channels are not missed when the list of channels in the
  metadata has as many as the file holds: a processing such as Airyscan leaves channels out. By their heads alone, two tiles that were exported one by one as `tile (1).czi` and `tile (3).czi`
  look like a divided recording without its first file: they are refused, and the reason says what to do.
* A `.vsi` keeps each of its image stacks in a folder `stack<number>` below `_<stem>_`. Since 1.4.1 the list of images in the `.vsi` is read:
  the `.vsi` is *incomplete* when the folder or the `.ets` file of an image that it names is missing (known issue 146), and is refused in the same way when it has no `.ets` file and
  holds more than one picture behind its preview, because Bio-Formats would mix them or leave some out (known issue 258). A `.vsi` that names no such
  image and holds one picture or none behind its preview is *not checked*, and `python -m lmproc.tools.check_sources` names it with the reason. When some hold one
  and others do not, a `WARNING` and the column `source_check_note` say how many: images can be missing (since 1.4.0).
* A file that is shorter than these say, or that has no block where it names one, is *incomplete*. None of its series is
  converted: one `ERROR` line in `run.log` gives the reason, each series gets a `conversion.json` with the status
  `REFUSED_INCOMPLETE_SOURCE` and is counted as failed, and the exit code is 1. An output that an earlier run made from
  the same incomplete file (same SHA-256) is moved to `_superseded/`; one that was made from an earlier state of the file
  is left as it is.
* `convert` asks this only of files that `catalog` could open. A file that was cut short so that Bio-Formats cannot open
  it is `unreadable` in `catalog_files.csv`, with exit code 1; it has no series, no `conversion.json` and no row in
  `source_checks.csv`. Since 1.4.0 `catalog` makes the same check of such a file: the reason in the table and a line
  `INCOMPLETE` in `run.log` say that it was cut short, before the message of Bio-Formats. **Expect this for a `.vsi`
  with an `.ets` file that was cut short**, because the tile table was at the end of every `.ets` file looked
  at. Such a `.vsi` is refused by `convert` when Bio-Formats can still open it, or when it was cut short after the
  catalogue was made and `convert` runs alone.
* An `.oif` keeps each plane in a `.tif` file of its folder `<name>.oif.files`; the tables of each `.tif` are compared with its size (since 1.4.1).
* The message on an `.oif` or a `.vsi` begins with the name of the `.tif` or `.ets` file that it is about, and says how many others of its files have the same outcome (since 1.4.1).
* An `.oir` (since 1.4.1) is checked by the size of the file and the place of its block index, which its head gives. A long
  recording goes on in the files `<name>_00001`, `<name>_00002` ... beside it: after 1.4.2 each is checked, and a gap in their
  numbers is a `WARNING`. A file whose head was not completed, because the program stopped, is *not closed*.
* An `.lsm` of 4 GiB or more gives only 32 bits of each position. After 1.4.2 it is refused when its pixels, not
  compressed, are longer than the file, and *not checked* otherwise.
* An `.oib` is a compound file with a table of its sectors: it is *incomplete* when it ends before the last sector in use (since 1.5.0). The text of an `.oif` is *incomplete* when it ends
  inside a line, or before the section that names its planes (since 1.5.0). An empty file of any format is *incomplete*.
* A structure that the check does not know is *not checked*, never refused. So is every other format. The second
  decode of an `.oib`, `.oif` or `.oir` names planes and rows that the file does not hold.
* A file whose data end with 4096 or more zero bytes *ends in zeros*. That is the unfilled end of a copy that stopped,
  or just black pixels; nothing in the file tells the two apart. In an `.lsm` it can also be the small preview picture at the end of the file, whose empty colours are zeros: four whole public files (Zenodo 7151866) are named for this reason alone. An `.nd2` that has no index although every chunk is
  whole is *not closed*: the recording program did not finish it, and the file does not say how many images it should
  have. Both are converted and their series get the status `ok`, with exit code 0. **Look at the last planes of these
  series, or compare the file with the original.** (Of a `.czi` that ZEN divided into several files, the damage is in the file that the `WARNING` names, and its planes or tiles can lie anywhere in the image.) They are named by a `WARNING` line, by a line `convert: LOOK AT ...`
  at the end of the step (on every run, also when they are already done), by `ends in zeros` or `not closed` in the
  column `source_check` of `conversion_log.csv`, by a count in `summary.json` and by a TODO in the methods text.
* A `.czi` is refused, already by `catalog`, when Bio-Formats puts one of its blocks at another place than the file does, or leaves it out (since 1.4.1; known issues 110 and 174). The list of blocks is read without Bio-Formats and compared with the image, the plane
  and the corner that Bio-Formats holds for each block (`lmproc/czi_planes.py`); no pixel is read. This takes about 6 s for a file of 190,000 blocks. When a channel of a mosaic begins less than a tenth of a tile beside the others, the file is converted, and a
  `WARNING`, the column `source_check_note` of `conversion_log.csv`, the record and a TODO in the methods text say by how many pixels it lies beside them (known issue 207).
* A photo of the label or of the whole slide in a `.czi` is refused when Bio-Formats gives a part of it only (since 1.4.1; known issue 157): the size of the image is compared with the places of the tiles
  in the attachment of the file (`lmproc/czi_photos.py`). Its status is `REFUSED_CUT_PHOTO`, it is counted as failed, and the exit code is 1. The scans in the file are converted. What an earlier version made of
  it is moved to `_superseded/`. A photo of which Bio-Formats gives no image is named by `catalog`.
* `source_check` in every `conversion.json` holds the outcome (`complete`, `ends in zeros`, `not closed`, `incomplete`
  or `not checked`), the reason, `missing_bytes` (at least so many) and `zero_bytes_at_end`;
  `<work_dir>/source_checks.csv` has one row per source file, also for files that were converted before this check
  existed. Of a `.czi` that ZEN divided into several files, 1.4.0 looked at one file only: for an image that it made of several files and called
  `complete`, `source_check` of `conversion_log.csv` is `not checked`, with the reason.
* For a file of which no complete copy exists, `convert.on_incomplete_source: convert` converts what is there, with a
  `WARNING`. Planes can then be black, scrambled or missing. It has no effect on a file that is `unreadable` in `catalog`: when one file of a divided `.czi`
  recording has lost its list of blocks, all its files are, until this file is moved out of the folder. When it is not the last file, that helps only
  for a mosaic divided by its tiles ([UPGRADING.md](../UPGRADING.md), entry 156).
* `convert.on_suspect_source: refuse` (since 1.4.0; default `convert`) does not convert a file that *ends in zeros* or is
  *not closed*: its series get the status `REFUSED_SUSPECT_SOURCE` and are counted as failed, and the exit code is 1. An
  output that an earlier run made and that is accepted as done stays, with status `ok`; an output that is not the file of
  its record is moved to `_superseded/`. A file that you compared with the original and found whole is converted once with
  `convert` (`--match` selects it), and later runs with `refuse` leave its outputs as they are.

The check finds a file that was cut short. It does not find changed bytes in the middle of a file or, in a `.lif` or `.lsm`, an
unfilled end (a warning only). Two more cases are not found: a `.lsm` with compressed pixel data (LZW or Deflate) that
is cut inside its last block of pixel data (status `ok`; after 1.4.2 the second decoder can find the damaged plane, and a
`WARNING` names it; a block that begins with 16 zero bytes is refused),
and an `.nd2` without index that is cut exactly between two chunks, or that has zeros after its last whole chunk which
end before the next multiple of 4096 bytes (status `ok`, marked `not closed`). Only a checksum of the original file
finds all of these.

Re-run: a series is skipped ("already done") only when its record is the record of this series, has status `ok`, and
the OME-TIFF still has the size and the SHA-256 that the record holds; every output is read once for this. An
output that differs from its record is not taken as done: the log names it ("NOT ACCEPTED AS DONE", with the
reason), the series is converted and verified again, and the present file and its sidecars are moved to
`_superseded/`. Since 1.3.1 the OME-TIFF and its record are moved before the new conversion begins, and a record with
the status `FAILED_NOT_CONVERTED` (with `reason` and `output_moved_to`) stands in until a conversion passes: when the
new conversion fails or the run is stopped, every table gives the series as failed. `python -m improc verify` on
the output folder then reports the OME-TIFF as MISSING, with exit code 1 and the place in `_superseded/` where it is,
because the manifest of the earlier run lists it; the cause is in the record and in `conversion_log.csv`. After a run
that converts the series it finds no difference. An output whose record holds no SHA-256 (next paragraphs) is moved only
when its source file can be opened; otherwise it stays with its record, the log says so, and the exit code is 1.
A series whose conversion ends with an error (a line `ERROR` in `run.log`) gets the same status, `FAILED_NOT_CONVERTED`
(`FAILED_JAVA_HEAP` when the Java heap ran out twice, below), with the step and the error in `reason`, and an OME-TIFF that had its name before the error is moved to `_superseded/` (since
1.4.0; before, such a series had no record and was `NOT_RUN` in the tables). The record of an earlier output that is good
stays with this output, unless the error came in the last step, in which the files are moved and the record is written (a
full disk, or a record that another program holds open): the earlier file and its record can then be in `_superseded/` too,
and the next run converts the series. When the record of the error cannot be written either, `run.log` says so and the
series is `NOT_RUN`, or has the error of an earlier run. No later step uses an OME-TIFF without a record.
A run that is stopped with Ctrl+C ends with exit code 130, and what it had not finished is not recorded as failed (since
1.4.0); only an output that was not accepted as done stays `FAILED_NOT_CONVERTED` until its new conversion passes. The run
ends 5 seconds after Ctrl+C at the latest, whatever Java does at that moment. The next run goes on.
`--force` converts every selected series again and reads its source files again for their SHA-256. Since 1.4.0 it makes
the same check of the present output first ("Whose files these are", below). With `convert.on_suspect_source: refuse`, an
accepted output of a file that ends in zeros or was not closed stays, also with `--force`.

Since 1.3.1, the source files are compared too, with the SHA-256 in the record
(`source_used_files_sha256`). A source file that was replaced, also one `.ets` file of a `.vsi`, gives the same line and
the series is converted again. A file is read for this only when `source_hashes.csv` holds no SHA-256 for its path, size
and time of change; so an archive that nobody touched, or that was moved with its times, is not read. When this table cannot
be written, for example because it is open in Excel, the files are read and compared all the same, and a `WARNING` says so (since 1.4.1). Three limits: a
file that was replaced by one with the same size and the same time of change is taken as the same (use `--force`); a
series whose source files are not there any more, or whose record holds no SHA-256 of them, stays done; and so does one whose
source file is there but cannot be read at that moment, for example because another program holds it open: run all steps again, with `catalog`, when it can be read. A recorded file
that is not there does not end the comparison: the others are still compared.

**A source file that changes between two steps** (since 1.4.1, `lmproc/source_change.py`). Names, channels, dates and output
names come from `catalog`, the pixels from the file as `convert` finds it. So `convert` compares the size and the time of
change of each file with those that `catalog` saw (column `source_stamp` of `catalog_series.csv`; 2 seconds, or one hour as
some disks give it in summer, are no change), and the name and the size (X, Y, Z, C, T) of each image with its row. If they
differ, the images of the file fail with `run catalog, then this step again` in the message (exit code 1). `render`, `analyse`,
`report` and `qa_full_run` compare the source files with the SHA-256 in the records, as `convert` does. An image that was made of another file
than the one that stands under the name now, for example after `sources` was set to another folder with the same file names, gets the
status `RECORD_OF_ANOTHER_SOURCE`, and one `WARNING` names these images. A source file that is not there, or that was cut short since,
changes no output and no status. `qa_full_run` names both (since 1.5.0): a file that is not there with a note, one that was cut short with a `WARNING` and exit code 1.

**Whose files these are.** An output whose record is the record of another source file or series (a new catalogue gave the
name to this one) is handled like a changed output: moved to `_superseded/` before the new conversion, with the
status `FAILED_NOT_CONVERTED` until it passes. Until `convert` has run, no later step uses it (since 1.4.0): `render`,
`analyse`, the combined PDF, `report`, `qa_full_run` and the channel names of a cellSens projection take a record only for the
source file and series that it names, and give the series the status `RECORD_OF_ANOTHER_SOURCE` otherwise. `--force`
asks the same questions of the present output as a run without it, and moves one that is not accepted before
the new conversion; one that is accepted is converted again and replaced when the new one passes.

**Images under an earlier name** (since 1.4.1). An image gets another output folder or name when its date, its place, a setting or the names in `sessions.csv` are others than before, when its source file or the folder of it was renamed or moved, and also when other files were put into its folder or taken out
of it, because the folder is named by what the names of the files have in common and the organism that they give. It is converted under the new name, and the earlier files stay. `catalog`, `convert` and `report` name such images of an earlier run in a `WARNING`, and
`<work_dir>/earlier_images.csv` lists them: `earlier_image`, `image_now` (folder and name), `image_now_status` and `earlier_folder_can_be_deleted`. An earlier image is in the table when the conversion records of the two hold the same
SHA-256 of the source files or of the planes, or when there is no new image yet; `image_now_status` is `ok` only in the first case. An image whose source file or folder was renamed or moved is in the table only once it has a new image, because only the SHA-256 shows that it is the same. An image of another recording whose source file has the same name counts as one whose source file is not in the catalogue. Not named and not in the table is an earlier image when
the source file was saved again since, and the image has another number in it, or the file was renamed or moved as well: an OME-TIFF in a folder `tif/` of `output_root` that is not in the column `out_tif` of `catalog_series.csv` is one of an earlier run. It can be the only image of its recording,
when the source file is gone or cannot be read now: look for the new image before you delete it.
The last column is `True` only when each image in the earlier folder has a new one with the status `ok`, the folder holds no other file, and the catalogue puts no image into it, so that nothing else is lost with the folder (a figure that you changed and saved under its own name is not noticed). `convert` moves the table to
`_superseded/` when it begins and writes it at its end; `report` makes it anew; after `catalog` alone nothing in it is `True`. Without such images there is no table.

PNGs and analysis files follow the image (since 1.4.0). `render` moves the PNGs of a series that this run did not make again
to `png/_superseded/`: those of a series that is not verified any more, of a channel or a variant that it no longer has,
and those on another range than its display group's. When `render` stops at a series with an error (a full disk, for example), the PNGs
that it had made of it go there too, and `png_skipped.csv` has a row with the reason (since 1.4.1). Since 1.4.1 `convert` itself moves the PNGs, the analysis files and the combined PDF of an image, when the image has another OME-TIFF or none after the conversion, and before the new conversion when the earlier image is known to be wrong. `analyse` moves `<base>__analysis.json` and then every file under the
name of the series that has a name of `analyse` to `analysis/_superseded/` before it analyses the series again or when the
series is not verified any more; a series whose analysis ends with an error gets the status `FAILED` in
`<base>__analysis.json`, and no combined PDF is made of it. A series that is analysed already for the same OME-TIFF, and
whose listed files are all there, is left as it is. Nothing is deleted, and the manifest of the run lists what was moved
(`moved_aside`). A run that is stopped writes no manifest: the next run writes it, from the notes that the
stopped one left in `_unfinished/` ([PROVENANCE.md](../PROVENANCE.md)).

Records written by 1.2.0 or earlier hold no `output_sha256`. The size alone is not accepted for them. Such a series
is taken as done only when a run manifest of `output_root` (`improc_manifest.json`, or one kept in
`<output_root>/_superseded/`) is the manifest of the run that converted it: it lists the `conversion.json` with the
SHA-256 that the record has now, its run started before the time of the conversion (in whole seconds; the same second is not
accepted), and it lists the OME-TIFF with the size and the SHA-256 that the file has now. The SHA-256 is then written into
the record (`output_sha256`, with `output_sha256_from` naming the manifest; the earlier record goes to `_superseded/`) and
the log says "ACCEPTED AS DONE" once for the series. The manifest of a later run is not evidence. Manifests of 1.0.0 to
1.1.0, which hold the start of the run in `record`, count as well (since 1.4.0). If no manifest qualifies (it was deleted,
the outputs were moved without it, or the record was edited), the series is converted again as above. Keep the manifests
of a folder converted with 1.2.0 or earlier until the first re-run with this version. Limit: the manifest was written at
the end of the run, so a change of the file between its checks and the end of that run is not seen.

**Worker processes** (`--jobs N` or `convert.jobs: N`; default 1). With N above 1, `convert` runs up to N source
files at a time, each in its own worker process; the number of processes is never larger than the number of source
files to convert (since 1.4.0 a note in `run.log` says so when more were asked for). A worker opens one source file,
converts and verifies its series one after another with the same code and every check of a run with one job (steps 1
to 4 above, the resume rule included), and closes it. Nothing is shared between workers: each starts its own Java
virtual machine with the heap of `jvm_heap`, and writes only the files of its own series (`<folder>/tif/`,
`<folder>/meta/`, `_superseded/`). `jvm_heap` (`1g` in the template) must
hold the metadata of the whole source file while one series is built from it: when the OME-XML of a file has more
characters than the heap has bytes / 100, `run.log` has a `WARNING` line for that file before its series, with a
suggested `jvm_heap` of at least 2 x characters x 100 bytes (a rule of thumb; on a `.lif` of about 1000
series with 21 million characters of OME-XML, for which it suggests `4g`, `1g` failed series and both `4g` and `8g`
converted all of them).

* *One writer.* Only the process that was started writes `run.log`, `source_hashes.csv` and the manifests. A worker
  sends it the log lines, the source hash rows and the counts of its file.
* *Same results.* These are applied in the order of the catalogue, whatever order the workers finish in, so the
  counts, the rows of `source_hashes.csv` and the order of the lines in `run.log` are those of a run with one job.
  Every `.ome.tif` and `proj.npz` has the same bytes as with one job (with `--identical-bytes`; without it the
  embedded run record differs between any two runs). The fields that differ are those that differ between any two
  runs: the times (`converted_utc`, `seconds` and the timings of a record, the time stamps of `run.log`), the run
  id and creation time of a manifest and its size and SHA-256 of the files that hold such times, and the command
  line in `run_config.used.yaml`.
* *Order where it matters.* A source file that reads the outputs of another source file (a projection made by the
  acquisition software, which takes channel names from its parent series, section 3.1) starts only when the other
  file is finished.
* *Log.* `run.log` first says how many worker processes run, then, per source file, one line
  `[file i/n] <path>: k series`. Every line of a file starts with its `[file i/n]` mark and is written whole; its
  time stamp is the time at which the worker made it. The lines of the first unfinished file of the catalogue
  appear as they are made; the lines of a later file are held and appear together when every file before it is
  finished, so a long first file delays the lines, not the work, of the others. With one job the log has no such
  marks and is as before. What Java or a library prints directly to the console of a worker is not in `run.log`
  (nor is it with one job).
* *A worker that stops.* A file that cannot be opened and a series that fails are reported as with one job. If a
  worker process ends without reporting (out of memory, ended by the operating system or by a person), the series of
  its file that it had not reported are counted as failed, `run.log` names the process, its exit code and the file
  ("ERROR worker process ..."), the other files go on (a new worker is started while files are left), and the run
  ends with exit code 1. The file is not tried again in the same run. The next run converts what is missing: a
  series whose record and OME-TIFF were complete is "already done" by the resume rule above, and an output that was
  left half written has no record with its SHA-256 and is converted again.
* *Memory and threads.* Each job costs about the memory of one whole run with one job (the Java heap up to
  `jvm_heap`, plus the planes and the projection in Python), and the process that was started stays in memory with
  its own idle Java virtual machine. Each job needs its own `jvm_heap`: when a file needs a larger value (the
  `WARNING` line above; in the test above `4g` added 2.2 GiB and `8g` 3.7 to 4.0 GiB of peak memory per process), N times that
  memory must fit the memory of the computer, or N is to be lowered. A series that runs out of Java heap
  (`java.lang.OutOfMemoryError`) is
  converted once more in the same run after its source file was closed and opened again (`RETRY ...` in
  `run.log`; the summary line then reads `ok K (k after a retry for Java heap)`), with one job as with several;
  this helps only when the heap is close to enough. If it fails again, its `ERROR` line and the `reason` in its
  `<name>.conversion.json` name the step, `jvm_heap`, the length of the OME-XML of the file and the value to
  raise `jvm_heap` to. `tiff.threads` is used by every worker as configured (the bytes do not depend
  on it); when jobs x `tiff.threads` is more than the logical processors, `run.log` says so, and a lower
  `tiff.threads` may then serve as well. Sources on one slow disk or a network share may gain little from more
  jobs. Other steps (`catalog`, `render`, `analyse`, `report`) do not use this setting.

Measured on 2026-12-20 on one computer (Windows, 6 cores / 12 logical processors, 16 GB of memory, sources and
outputs on one NVMe solid-state disk): 12 public sample files (`.lif`, `.czi`, `.nd2`, `.vsi`; 28 series),
`--steps catalog,convert --identical-bytes`, `jvm_heap: 1g`, `tiff.threads: 8`, two runs per setting. The time is
that of the whole command. The memory is the largest sum of the resident memory of all processes of the run, read
every 0.5 s; memory shared between processes is counted once per process, so the sum is an upper estimate.

| jobs | processes | time, run 1 (s) | time, run 2 (s) | peak memory, run 1 (MiB) | peak memory, run 2 (MiB) |
|---|---|---|---|---|---|
| 1 | 1 | 1430 | 1283 | 1405 | 1416 |
| 2 | 3 | 1042 | 906 | 2146 | 1937 |
| 4 | 5 | 522 | 541 | 2841 | 3422 |

All six runs ended with exit code 0 and 28 series converted, and all 56 `.ome.tif` and `proj.npz` files had the
same SHA-256 in every run. The peaks with 2 and 4 jobs were below 2 and 4 times that of one job, because the
files did not need their largest memory at the same time; do not plan on that. Two runs per setting do not give a spread: the two runs with one job differ by 10 %.
The files differ much in size, so the gain depends on the folder: with one file much larger than the others, the
run is as long as that file. Not measured: other computers, Linux and macOS, more than 4 jobs, larger files, a
slow disk or a network share, and 4 jobs with a lower `tiff.threads`.

**What the three readers share** (since 1.2.0). Checked on 2026-12-13 in the pinned LmProc environment on Linux
x86-64: the metadata of the installed packages, the bytecode of the Bio-Formats 8.0.0 jar (`javap`), and a trace of
liffile reading a synthetic `.lif` (every Python function and C function called while frames are read and hashed as
step 3 (e) does). Windows and macOS builds were not checked (TODO). The checks were made with a script that is not
yet part of this repository (TODO). The table gives the versions of that day. Since after 1.4.2 the environment has
Bio-Formats 9.0.0, tifffile 2026.12.12 and imagecodecs 2026.11.11 (libdeflate 1.26 in the Linux build); the package metadata
were read again and state the same authors, licences and requirements, and the trace was not repeated.

| | Bio-Formats 8.0.0 | tifffile 2026.3.3 | liffile 2026.2.16 |
|---|---|---|---|
| Used for | first decode of the source; read-back (b) | writing the file; read-back (a) | second decode of a `.lif` (e) |
| Author and licence | the Open Microscopy Environment; `LIFReader` GPL-2.0-or-later, its Deflate codec of TIFF BSD-2-Clause | Christoph Gohlke; BSD-3-Clause | Christoph Gohlke; BSD-3-Clause |
| Language | Java (OpenJDK 17), called through JPype | Python; its codecs come from imagecodecs 2026.3.6 (C; same author, BSD-3-Clause) | Python and NumPy; NumPy is its only required dependency |
| Parses the `.lif` XML with | `javax.xml` (the JDK's parser) | – | `xml.etree` (Python standard library) |
| Reads the pixels of a `.lif` | raw bytes at the offset of the plane (`LIFReader.openBytes`; no codec) | – | raw bytes at the offset of the frame; no tifffile or imagecodecs code runs |
| Deflate of the written OME-TIFF | `java.util.zip` (through `ome.codecs.ZlibCodec`), linked to zlib 1.3.2 | imagecodecs with libdeflate 1.25, for writing and for reading back | – |
| Code in common | none with the other two | adapted copies of some of its helpers are in liffile (right) | of its 27 top-level definitions, 9 have a namesake in tifffile, none identical |

**The second decoder of `.nd2`** (since 1.2.0): nd2 0.12.1, by Talley Lambert, BSD-3-Clause, Python. From its
installed sources (read on 2026-12-15, Linux): for the files that Nikon NIS-Elements writes today it parses the
chunk map and the metadata itself and reads each frame in place (uncompressed) or inflates it with `zlib` of the
Python standard library (lossless frames), stepping along the rows by the recorded `widthBytes`; it imports no
Bio-Formats, tifffile or liffile code to read pixels (tifffile only in its export to TIFF, which `convert` does
not use). Files of the older JPEG 2000 format are decoded with imagecodecs, the codec library of the tifffile
read-back, so for those files the second decoder and read-back (a) share a codec. It requires dask, ome-types
(pydantic, xsdata) and resource-backed-dask-array, none of which decodes pixels. For lossless frames, nd2
(Python's `zlib`) and Bio-Formats (`java.util.zip`) both inflate with the zlib library, so a fault of zlib would be
in both. A frame that the chunk map does not list is returned as zeros, so a plane that Bio-Formats decodes from
such a file differs and fails. Not traced function by function as liffile was (TODO).

**The second decoder of `.ims`** (since 1.4.0): h5py 3.16.0, BSD-3-Clause, a Python interface to the HDF5 library (C, by The
HDF Group), which its wheel holds (HDF5 2.0.0). Bio-Formats reads an `.ims` through the HDF5 reader of netCDF-Java,
which is written in Java, and inflates with `java.util.zip` (read in the bytecode of the jar with `javap`, 2026-12-23): the
two share no HDF5 code. Both inflate with a zlib library, so a fault of zlib would be in both. ImProc's own code names
the datasets and cuts the image out of the chunks. On 24 public `.ims` files 11,445 planes were equal. Some `.ims` are
compressed with LZ4: h5py needs the package hdf5plugin (7.1.0, MIT, by the European Synchrotron Radiation Facility) for them,
which the environment has after 1.4.2, and Bio-Formats reads them from 8.1.0 with a decoder in Java (`io.airlift`
aircompressor), so the two share no LZ4 code either.

**The second decoders of the Zeiss and Olympus formats** (after 1.4.2; `lmproc/second_decode.py`). Read in the sources of
Bio-Formats 8.0.0 and 9.0.0 and of the Python libraries, and in the installed files, on 2026-12-25 (Linux x86-64; Windows and
macOS: TODO). czifile, oiffile and tifffile are by Christoph Gohlke (BSD-3-Clause), as liffile is, and decode compressed data with
imagecodecs (C, same author). None holds code of Bio-Formats. An `.oir` is read by ImProc's own code.

| Source | Second reader | Pixels in the file | What it shares with Bio-Formats |
|---|---|---|---|
| `.oir` | `lmproc/second_decode.py` | not compressed | no code and no codec. There is no public description of the format: both rest on files that were examined. Which block belongs to which channel is taken from the channel identifiers in the metadata that Bio-Formats read |
| `.oib`, `.oif` | oiffile 2026.10.15 (container and settings), tifffile (planes) | TIFF, not compressed or LZW | no code and no codec. Bio-Formats: Apache POI, its own TIFF and LZW code, in Java; second reader: a compound file parser in Python and the LZW decoder of imagecodecs, in C |
| `.lsm` | tifffile 2026.12.12 | TIFF, not compressed (LZW and Deflate are read too) | no code. tifffile also writes the OME-TIFF and is read-back (a), so a fault in its reading of TIFF directories could touch both checks; read-back (b) does not use it |
| `.vsi` with its `.ets` files | `lmproc/second_decode.py` (tiles and axes), imagecodecs 2026.11.11 (compressed tiles), tifffile (pictures inside the `.vsi`) | tiles, not compressed, JPEG, JPEG 2000, lossless JPEG or PNG | no code. There is no public description of the format: both rest on files that were examined. The order of the `.ets` files is taken from Bio-Formats. **JPEG: the codec, as for a `.czi`.** JPEG 2000: JJ2000 in Java, OpenJPEG in C. With loss (wavelet 9-7) the two differ by one grey value in some pixels: such an image is `not compared`, and `MISMATCH` when they differ by more than 3 (8 bits) or 8 (16 bits) |
| `.czi`, not compressed, LZW, Zstandard | czifile 2026.12.12 | blocks (tiles) | no code and no codec (Zstandard: aircompressor in Java, zstd in C) |
| `.czi`, JPEG | czifile | blocks (tiles) | **the codec, in the environment of this repository:** imagecodecs uses libjpeg-turbo, and so does the Java of conda-forge. Another Java has the older libjpeg 6b |
| `.czi`, JPEG XR | czifile | blocks (tiles) | **the codec: both decode with jxrlib of Microsoft** |

Where the codec is shared, an error of that library is not found. What is compared then is the reading of the file and the place of
every tile, and the record says so (`codec_shared_with_bioformats`).

*Pairing.* The planes are paired by their place in the file, never by their content, because a search for an equal plane
would not notice planes in the wrong order. `.oir`: each block of pixels is named by its Z, T and lambda and the identifier of
its channel. `.oib`, `.oif`: the file name of each plane, compared with its settings file, along the axes that the main file
states. `.lsm`: the number of the TIFF directory, position by position. `.czi`: the coordinates of each block (scene, Z, C, T, X,
Y), time points counted from the first that occurs. `.vsi`: the column and row of each tile in the `.ets` file, and its place on each further axis, of which the `.vsi`
says whether it is Z, channel or time; a picture inside the `.vsi`, the only page of its size. Where this does not give the sizes that Bio-Formats gives, the series is
`not compared`, or `MISMATCH` when the file states the other size without doubt.

*Putting planes together.* ImProc puts each plane together from its blocks, strips or tiles, in bands of rows, and not with the
functions of the libraries for whole images: those put zeros where data are missing and say nothing, or paint
overlapping tiles in another order. Overlapping tiles of a `.czi` are painted in the order of the file, as Bio-Formats does;
neither reader blends them. Pixels that no tile covers are zeros (white for colour images), and the record counts them
(`pixels_in_no_block`).

*What fails* (`MISMATCH`, no output with status `ok`): a plane with another SHA-256; a plane that Bio-Formats gives pixels for
and that the file does not hold; a whole plane that the file holds and Bio-Formats leaves out; an image of another size than the
file states; an image that the file holds only as smaller copies, which Bio-Formats gives as an empty one; scenes that get the
name and the place of another scene; tiles and planes that Bio-Formats leaves empty or cuts wrongly because the file stores them
in another size than they have; a scene of a `.czi` that Bio-Formats leaves black, moves or cuts. A `.czi` that Bio-Formats confuses with
another file because of its name, or of which it keeps one tile, is refused before (`lmproc/czi_names.py` and `lmproc/czi_tiles.py`, known
issues 107 and 110); the second decoder looks at both too, as a second line. For a `.czi` the files that Bio-Formats put together are
compared as one image only when they can be one recording: the same time and size in their metadata, where these are given, and no
two tiles at one place with different pixels. Else the output must be the image of the file itself. The reason names the cause where it is known.

*What passes with a* `WARNING`: planes, rows and tiles that the file does not hold and that are zeros in the output, named by their Z,
C and T or their place; a recording that was stopped, or a file that the program did not finish; fewer planes than the settings
or the metadata of the file state; two tiles at the same place, of which the output has one; planes that were recorded at several places and that the
output lays on each other; time points whose numbers have gaps; parts of one image in several files, and a copy (`name (1).czi`)
that lies beside its original, also when Bio-Formats opened the original in its place; reference images that Bio-Formats leaves out; an `.oif` whose planes come from the folder of another one.

*What is* `not compared`: a file that the second reader cannot open; planes whose data are damaged (see below; also
512 or more zeros in a row inside them, 4,096 for JPEG XR and Zstandard, for which a decoder can give pixels without an error: known issue 365), a tile of an `.ets` file that shares bytes
with another one, or data that the reader does not know (the others are compared, and a difference among them fails); another data type; labels and previews of a
`.czi`; the raw images of a Zeiss ApoTome (compression number 121); a `.czi` whose directory and blocks contradict each other; an
`.lsm` of 4 GiB or more whose 32-bit positions cannot be completed without doubt; an installation without the library, which a
`WARNING` at the end of `convert` names. The reason is in `second_decoder_reason` and in `run.log`, as a `WARNING` when the output
can be wrong. An image with damaged planes
fails: `second_decoder` is `DAMAGED`, the status is `FAILED_VERIFICATION` and the exit code 1, because Bio-Formats can give wrong pixels for such planes without an error. With
`convert.on_incomplete_source: convert` it is converted with the status `ok`, `second_decoder` is `not compared`, and a `WARNING` for the image and at the end of `convert` names the planes.

*Tried on* 644 public files with Bio-Formats 8.0.0 and 9.0.0, which gave the same planes for all of them, and on 11 public `.vsi` with 9.0.0:

| Source | Files | Series compared | Planes compared | Planes equal | Differ, or not compared |
|---|---|---|---|---|---|
| `.oir` | 54 | 54 | 2,334 | 2,334 | none |
| `.oib` | 176 | 181 | 15,360 | 15,360 | none |
| `.oif` | 12 | 14 | 1,630 | 1,630 | none |
| `.lsm` | 325 | 332 | 3,781 | 3,781 | none |
| `.czi` | 77 | 114 | 14,280 | 12,359 | 1,921 planes of 2 files differ; 11 series of 8 files are not compared |
| `.vsi` | 11 | 29 | 378 | 363 | 15 planes of 5 images (JPEG 2000 with loss) differ by one grey value here and there: not compared |

The two `.czi` that differ are faults of Bio-Formats ([KNOWN_ISSUES.md](../../KNOWN_ISSUES.md), entry 95): a line scan over Z and
time, of which 1,920 of 2,000 planes are black, and a slide that is stored only as smaller copies. Not compared are nine pictures of
labels and previews, one image with a fourth sample (alpha), which czifile replaces, and one image of raw ApoTome data. In the
planes compared, 114 planes of `.czi` are not in the file (a channel that was not recorded at every time point, for example) and are zeros in
the output. Two more files could not be opened by Bio-Formats: an `.oir` without an image, and a file with the extension
`.oif` that is none.

Not in the table: 22 public `.czi` that lie beside a file of the same name without the brackets, 11 pairs. For 14 of them Bio-Formats does
not give the image of the file (entry 107); they are refused now, and without the check of the names each was `MISMATCH`. The 8 others, and
all 22 from a folder of their own, are `identical` (labels and overviews apart, which are not compared).

On 990 damaged or unusual files made for the test (cut short, blocks missing, zeroed or exchanged, planes left out, wrong
sizes, mixed data types) and on 1,600 `.czi` changed at random places (Bio-Formats opened 1,052 of them), no series in which Bio-Formats gave other pixels than the file
holds was `identical` without a `WARNING`. What cannot be found: changed bytes inside the pixels that can still be decoded. None of
these formats has a checksum of its pixels, so both readers then give the changed values.

What follows from this:

- liffile and Bio-Formats share no code and no codec. A `.lif` stores its pixels uncompressed, and each reads them
  at the offsets that its own reading of the memory blocks and of the LAS X XML gives. Both interpret the same
  format as LAS X writes it (liffile cites Leica's documents on the LIF format of 2016; `LIFReader` cites none), so
  a misreading of the format that both make is not found by step 3 (e).
- liffile and tifffile have the same author, and liffile carries adapted copies of tifffile helpers. Two of them run
  on every frame that step 3 (e) reads: `create_output`, which allocates the output array, and `product`. liffile
  imports imagecodecs when it is installed and uses it only for frames stored as separate TIFF, JPEG, PNG or BMP
  files (XLIF), and tifffile only for XLIF references to an OME-TIFF; neither runs for a `.lif`.
- The tifffile read-back (a) uses the library and the Deflate codec (libdeflate) that wrote the file: it shows that
  tifffile reads back what tifffile wrote. The Bio-Formats read-back (b) uses another TIFF parser and another Deflate
  implementation (zlib, through `java.util.zip`).
- Every comparison shares ImProc's own code: the digests (SHA-256 of Python's `hashlib`, from OpenSSL, over NumPy
  arrays in C order) and the pairing of planes by Z, C and T. Every reader reads the files through the operating
  system.

### 3.3 `render` (`lmproc/render.py`, `scalebar.py`)

Reads `meta/<base>.proj.npz` (the projections of the verified pixels). A file that does not have the SHA-256 of the
conversion record (`projection.sha256`, since 1.4.0) is an error of the series, and no PNG is made of it. So is a projection of
1.4.0 or earlier of a signed or floating image that can show negative values as 0 (known issue 137): `convert` makes it again.
Pixels without a finite number (NaN, infinite) do not count for the range; NaN is drawn black, the run says so, and
`display_ranges.csv` has their number (`not_finite_px`, a column that is there only when an image holds any). A projection in which (nearly) every pixel has the same value has no contrast and is
drawn black, also when it is saturated: when that value is not 0, the run says so, and it stands in the column `all_black_value` of
`display_ranges.csv` and in the text of the PNG. One linear display range per channel and
projection, shared by every PNG of that image so that a channel looks the same alone and in merges: lo, hi =
percentiles of the projection (`render.fl_percentiles` 1 / 99.99 for FL and UNKNOWN, `render.tl_percentiles`
0.5 / 99.5 for TL; since 1.4.1 each must be two numbers with 0 <= lo < hi <= 100, else the run is refused with exit code 2); v = clip((x − lo)/(hi − lo), 0, 1), no gamma. With 1 / 99.99 a camera offset maps near black, and
bright structures that cover more than 0.01 % of the image are not clipped; the brightest 0.01 % of the pixels (26 of 512 x 512) are
drawn at full brightness, and `display_ranges.csv` has their share (`saturated_fraction`). Merge = additive RGB of v × colour, clipped to [0, 1], × 255.

Variants (`render.merges`; a variant whose colours are absent is not made and is listed in `png_skipped.csv`):
`merge_all` (every FL channel + TL), `merge_noTL`, `green_red`, `green_magenta`, `green_magenta_red`, `red_magenta`;
every FL channel alone in its colour and in grey, TL and UNKNOWN channels in grey (`render.single_channels`); colour
camera images once (`rgb`; when the image has several colour channels, the further ones as `rgb_c1`, `rgb_c2`, since 1.4.1): 8-bit values as they are; for more bits per sample, 0 to 2^bits − 1 is drawn as 0 to 255, for red,
green and blue alike (up to 1.4.0 the values were cut at 255, known issue 138). The bits are those that the source file states; when it
states none, the fewest of 8, 10, 12, 14 and 16 that hold the image. Floating-point samples: 0 to the highest value. The first stored row is at the top; Imaris draws it at the bottom (known issue 112). FLIM_AUX channels are not rendered. Time series give a first-time-point (`__t0`)
and a maximum-over-time (`__Tmax`) version; with `render.time_mode: first` (since 1.4.1) only the first.

**Scale bar on every PNG** (`render.scale_bar`). Calibration: OME `PhysicalSizeX` as written into the OME-TIFF × the
PNG block-averaging factor (X because the bar is horizontal). A difference of X and Y above
`anisotropy_tolerance` (0.1 %) is recorded in `scale_bars.csv`. When they differ by more than 1 %, the bar holds along X only: its label then reads `5 µm (X)` where that fits, in PNGs and figures, `run.log` has a warning
with the names, and both sizes are in `scale_bars.csv`. The value comes from the one function that also sets the value the read-backs compare
(`lmproc.verify.pixel_sizes_written`, saved by `convert` in `proj.npz`); its source (`bioformats`, `bioformats_corrected` (a `.czi`, `.ims` or
`.nd2`, since 1.4.1), `vendor`, `vendor_on_mismatch` or `none`; `not recorded` for a projection converted by 1.1.0 or earlier) is in the PNG text (`PixelSize_source`, beside `PixelSize_um` for X and `PixelSize_y_um` for Y,
`ScaleBar_calibration`) and in the column `physical_size_x_source` of `scale_bars.csv` and `scale_bar_missing.csv`. Since 1.4.1 the PNG text `PixelSize_check` and the column `pixel_size_x_check` say whether a second reading of the source file
confirmed the value: `confirmed`, `NOT COMPARED`, `no pixel size`, `replaced`, `MISMATCH` or `not recorded`, in the PNG with the reason. Length: the value m × 10ⁿ µm (m in `allowed_mantissas`, default 1, 2, 5) closest to `target_fraction`
(0.15) of the image width, at most `max_fraction` (0.30) of the width and at least `min_px` (8) pixels. Thickness
max(`min_thickness_px`, `thickness_fraction` × height); margin max(`min_margin_px`, `margin_fraction` × width); white
bar with a dark outline and an optional `N µm` label, readable on dark fluorescence and bright transmitted light.
On a flat image the bar lies nearer to the lower edge, and on a tall, narrow one it has the thickness and label of a
square image of that width, so that bar and label are wholly in the picture. After drawing, the pixels of the bar are
counted.
With no calibrated pixel size (absent, not finite, ≤ 0 or outside `plausible_um_per_px`, such as LAS X plot images, or taken
out by the check of section 3.2, step 3 (f)), in an image too small for bar and label (about 20 pixels high or 40 wide), or when the count is not the intended one, no bar is
drawn and the PNG is listed in `scale_bar_missing.csv`. The column `reason` says which of these it is; a size that `convert` did not write is `no physical pixel size X` there, and `pixel_size_x_note` of `conversion_log.csv` says why. The bar is a whole number of pixels long, so it
can be up to half a pixel longer or shorter than its label (`scale_bar_px_drawn`). The bar exists only in the 8-bit display
copy.

**Display groups** (`render.display_groups`, since 1.2.0). By default each image is scaled on its own percentiles, so
a control that holds no signal is stretched to full brightness, and its noise or autofluorescence looks as bright as
the signal of a labelled sample. A display group renders a set of series on one range per channel. Each group names
its members as `<out_folder>/<out_base>`, the two columns of `catalog_series.csv` that also name the output files
(the folder of the session and the base name of the series); and per channel it takes the range either from a
`reference` member (the reference's own percentiles, as above, applied unchanged to every member; for a time series
the first time point and the maximum over time each take the range of the same projection of the reference) or from
`fixed` grey values `[lo, hi]` given by channel name. `fixed` may be combined with `reference` (the fixed channels then
take their grey values, the others the reference's range) or stand alone (every channel then needs fixed values).
Channels are matched by name and role; of two channels with the same name and role, the first takes the range of the
first and the second that of the second, in the order of the file (one range for both up to 1.3.1). A member is **not rendered** when it is a colour-camera image, has another
pixel type than the reference (or, without a reference, the first member; from `meta/<base>.conversion.json`), lacks a
channel of the group, has a channel for which the group states no range, or has a maximum-over-time projection that
the reference lacks; a member that the catalogue does not list as a series to convert is not rendered either. Each
such member gets one row in `png_skipped.csv` (variant `all (display group)`) with the reason, and the render step
ends with exit code 1: a member is never drawn on its own range instead. When only some of the members are rendered
again (`--match`, `--match-base`, `--limit`) after a setting or the reference was changed, the PNGs of the others are
still on the earlier range: since 1.4.1 `render` names them in a `WARNING` in `run.log` and ends with exit code 1;
render every member again before you compare them. The configuration check refuses with exit
code 2 a group that is not a mapping, has an unknown key, names fewer than two members or a member twice, names a
member that is also in another group, has a reference that is not a member, fixed values that are not `[lo, hi]` with
lo < hi, or neither a reference nor fixed values. A series in no group is rendered as before, and its PNG files are
the same bytes as without the option. The member names are stable between runs while the sources and the session
names (date, organism and description of `sessions.csv`) are unchanged. When a new source gives a series the same
output name, the catalogue renames every series of that clash, so the old name is no longer found: the member is
listed as not in the catalogue and the run ends with exit code 1 rather than drawing another series.

Every row of `display_ranges.csv` states how its range was set: `range_source` (`own percentiles`, `reference`,
`fixed`, or, for colour-camera images, `native values (colour camera)`, `full range of <n> bits (colour camera)` or `0 to the highest value (colour camera, floating-point values)`), `range_reference` (the reference member, empty
otherwise), `display_group` (empty for a series in no group) and the image's own range `own_lo`, `own_hi`,
`own_percentiles`, so that a reader sees what a member would have looked like on its own; `lo`, `hi` and `percentiles`
are the values used (`percentiles` is empty for fixed values). The PNG of a group member carries the same in the text
chunk `DisplayRange` (group, reference and, per channel, the range used and its own range), and its `Note` says that
it is not auto-scaled. With `render.label_display_range: true` (default `false`) a short label is burned into the top
left of every display copy, drawn like the scale-bar label: `own display range`, `display range of <reference>`,
`fixed display range (<group>)`, `display range of <reference> and fixed values` for a merge that has both, or the `range_source`
of a colour-camera image. Of a reference with more than 48 characters
it has the last 45, after `...`; the column `range_reference` has all of them. A label that is wider than the picture gets smaller
letters, and then `...` for its middle. Its text is stored, whole, in `DisplayRange_label`.

Writes `<folder>/png/<base>__<variant>[__t0|__Tmax].png` (text chunks: source, series, OME-TIFF path, projection,
per-channel range, pixel size, scale bar, software version; for a group member `DisplayRange`) and, in
`<work_dir>`, `display_ranges.csv` (with the fraction of pixels at or above hi, and how each range was set),
`png_skipped.csv`, `scale_bars.csv`, `scale_bar_missing.csv`. PNGs are for viewing and figures, not for
quantification: outside a display group, brightness is not comparable between images.

### 3.4 `analyse` (`lmproc/analysis.py`, `spectral.py`, `flim.py`, `combine.py`)

Reads the verified OME-TIFF, its `conversion.json` and `proj.npz`, the catalogue row and the vendor metadata. An OME-TIFF or
a `proj.npz` that is not the file of the conversion record (size, SHA-256) is an error of the series and is not analysed (since
1.4.0). For figures that this version made it is not compared again. Writes per series, into `<folder>/analysis/` (or under `analysis.output_root`): intensity figures and statistics, z- and
t-profiles, RGB histograms, detection windows and the coarse emission profile, and, for Leica acquisitions with a raw
FLIM image, the LAS X maps, own decay-curve fits, tail fits and phasors; then one combined PDF per micrograph in
`<folder>/analysis_ALL/`. The combined PDF holds the figures that the last analysis of the series lists, and is not made
while these are of an earlier conversion (other planes, another pixel size, other channel names, or for an image of a `.lif` another state of
that file; status `not-verified`, `ANALYSIS_OF_ANOTHER_CONVERSION`), can be those of an OME-TIFF that was changed (1.3.1 or earlier made them, and `convert` has made the image again since, or
`analyse` found the changed file; `ANALYSIS_OF_A_CHANGED_FILE`), are of a source file whose bits or laser lines 1.3.1 or earlier
did not read, or of a `.lif` whose decays it fitted (`ANALYSIS_OF_AN_EARLIER_READING`), are of an analysis that was stopped (`NOT_ANALYSED`) or not all there
(`ANALYSIS_FILES_MISSING`; all since 1.4.0), have an image panel in false colours (`ANALYSIS_PANEL_IN_FALSE_COLOURS`) or are drawn otherwise than
this version and the present settings of `render` draw them (`ANALYSIS_DRAWN_OTHERWISE`; both since 1.4.1). When the conversion or the analysis of the series failed, the combined PDF of an
earlier run is moved to `analysis_ALL/_superseded/`; in the other cases it stays, and `run.log` names it. Every figure: vector
PDF + 300-dpi PNG, a CSV of every plotted value and a JSON sidecar (the figures of the LAS X maps have no CSV of their own: the statistics
of the maps are in `<base>__flim_lasx_mapstats.csv`). Index tables in `<work_dir>/reports/`:
`analysis_index.csv`, `analysis_skipped.csv`, `spectral_missing.csv`, `qa_combined_pdfs.csv`. Resume rule and every
definition: [ANALYSIS_METHODS.md](ANALYSIS_METHODS.md), [FLIM_METHODS.md](FLIM_METHODS.md).

### 3.5 `report` (`lmproc/report.py`)

Reads the catalogue, the conversion sidecars and the tables of the other steps; writes to `<work_dir>/reports/`:

| File | Content |
|---|---|
| `conversion_log.csv` | one row per series: status, verification (with `second_decoder`: `identical`, `MISMATCH`, `DAMAGED`, `not compared` or `not recorded`, and `second_decoder_reason`), the check of the source file (`source_check`, `source_check_note`; for a record written before the check, what the last `convert` found for the file; also which planes hold nothing but zeros), size, time, and the check of the pixel size (`pixel_size_check`, `pixel_size_policy`, and for X, Y and, since 1.4.0, Z both values and their relative difference; `not recorded` for a record written before the check), since 1.4.1 `pixel_size_x_check` and `pixel_size_x_note` (whether a second reading confirmed the size that the scale bar uses, by what, or why not), and `status_reason`: why the series is not `ok`. Five statuses are of the table, not of a record: `NOT_RUN` (no record), `WRONG_PIXEL_SIZE` (an earlier version wrote another size than the file states; since 1.4.1), `RECORD_OF_ANOTHER_SOURCE` (the output under the name is that of another source file or series) `OUTPUT_MISSING` (the record says `ok` and the OME-TIFF is not there) and `OUTPUT_CHANGED` (it has another number of bytes than the record says; since 1.4.1); a record that cannot be read gives `UNREADABLE` (since 1.4.0, where no other version is given) |
| `worked_up_images.csv` | final list of processed images (series whose conversion status is `ok` only): folder, image, source, format of the source file (column `instrument`; the microscope is not determined), dimensions, channels, pixel size, date, files, `naming_status` |
| `worked_up_images_not_ok.csv` | the same columns for every other series to convert (`FAILED_VERIFICATION`, `FAILED_NOT_CONVERTED`, `NOT_RUN`, ...); these are not processed images. `NOT_RUN`: no record, because `convert` has not run for the series, was stopped before its end, or could not write the record of an error (`run.log` names it) |
| `channel_table.csv` | every channel: vendor name, role, colour, rule, detector, dye, gating, and `carries_fusion` (filled only for series whose label begins with a `constructs.primary_label_prefixes` entry: `yes (<first word of the label>)` for the FL channel of the rule's `fp_channel` colour, `no fusion` for the other FL channels) |
| `metadata_corrections.csv` | every OME field filled or corrected, per series |
| `csmip_channel_names.csv` | channel-name decision for every cellSens projection |
| `missing_pixel_data.csv` | `.vsi` and `.oif` headers without pixel data (`header_only` in the column `file_class`), and the copy used; also the files that could not be read (`unreadable`), which the table of the same name in `<work_dir>` does not have |
| `derived_not_reprocessed.csv` | exported or edited TIFFs and LAS X derived series, with the parent acquisition |
| `duplicates.csv` | duplicate copies with the canonical copy, the content key and the rule |
| `folder_date_issues.csv` | folder-name dates matching none of the folder's dated images (`FOLDER_DATE_MISMATCH`), undated series (`NODATE`) and images of a dated folder that are filed under the name of another one, in `filed_under` (`FILED_UNDER_OTHER_FOLDER`, since 1.5) |
| `sessions_status.csv` | the rows of `sessions.csv`; unconfirmed rows are TODO |
| `display_ranges.csv`, `png_skipped.csv`, `scale_bars.csv`, `scale_bar_missing.csv`, `access_denied.csv`, `excluded_paths.csv`, `path_too_long.csv` | copies of the tables of `catalog` and `render`; since 1.4.1 the first four only with the rows of images that the present catalogue converts: not of an earlier folder or name, and not of an image whose source file was not there in the last run of `catalog` |
| `summary.json` | counts (with `second_decode_of_series_converted_ok`: of the series converted ok, how many a second decoder compared and found identical, how many it did not compare, and `source_formats_of_series_converted_ok`: source files per format), bytes, series classes and actions, scale-bar counts, TODO session rows, sources, `versions` (of the run that wrote the report) and `versions_of_conversions` (from the records of the series converted ok: per program each version and its number of series); since 1.4.1 the bytes are those of the series converted ok, and `zlib_levels_of_conversions`, `analysis_of_series_converted_ok` (`ok`, `not_ok`, `made_again`: the next `analyse` draws their figures again, and `none`), `pixel_size_x_of_series_converted_ok` (how many pixel sizes a second reading of the file confirmed, and what became of the others), `display_ranges_of_pngs` (how many PNGs have the percentiles of the image itself, the range of a display group, fixed grey values, or are of a colour camera) and `pngs_without_scale_bar_switched_off` |
| `METHODS_batch_conversion.md` | methods paragraph generated from the run's own counts and from the versions that made the OME-TIFFs (`versions_of_conversions`; several versions each with its number of series). Since 1.4.1 the display ranges, the number of scale bars and the compression level are those that the tables and records hold and not those of the configuration; the rule for the length of the bars (`allowed_mantissas`, `target_fraction`) and `render.time_mode` are those of the configuration when `report` runs; a step that made nothing has no sentence, and series that were held without a date or have no complete analysis are named; it does not name the microscope and ends with a `TODO` line for it |

### 3.6 Tools (`lmproc/tools/`)

- **`qa_full_run`** (after `catalog,convert,render,analyse`; reads `work_dir` from the configuration; writes only
  into `<work_dir>/reports/`, and, since 1.4.0, the run manifest in `work_dir` that lists its tables): `qa_series_status.csv` (every series to convert: conversion and analysis status, reason
  for anything not ok), `qa_scale_bars.csv` (every PNG under each converted series' `png/` folder and every analysis
  figure: bar present or reason), `flim_fit_summary.csv` (one row per FLIM acquisition × channel × fit type; a run
  without FLIM gives the header only) and `qa_summary.json`. It checks every series that the catalogue has to
  convert, unless it is given `--match`, `--match-base` or `--limit`: these select series exactly as on
  `python -m lmproc` (the same function, on the same catalogue), so after a run limited with them, give
  `qa_full_run` the same options to check only the series that the run selected. Without them, a series that no run
  has converted counts as not ok, with conversion status `NOT_CONVERTED`, and the message names how many of the
  series not ok were not run. `qa_summary.json` records the options (`scope`), `series_in_catalogue_to_convert`,
  `series_to_convert` (in the scope) and `conversion_not_run`. A series is its output folder and its base name, also in
  these counts. Exit code 0 when every series in the scope is
  converted and analysed with status `ok`; 1 when at least one is not (listed in `qa_series_status.csv`; not ok are also a
  record of another source file or series, `RECORD_OF_ANOTHER_SOURCE`, an OME-TIFF that is gone, `OUTPUT_MISSING`,
  or has another number of bytes than recorded, `OUTPUT_CHANGED`,
  figures of an earlier conversion, `ANALYSIS_OF_ANOTHER_CONVERSION`, figures that 1.3.1 or earlier can have made of a changed
  OME-TIFF, because `convert` has made the image again since or `analyse` found the changed file, `ANALYSIS_OF_A_CHANGED_FILE`, figures of a source file whose bits or laser lines 1.3.1 or earlier did not read,
  or of a `.lif` whose decays it fitted,
  `ANALYSIS_OF_AN_EARLIER_READING`, figures that are gone, `ANALYSIS_FILES_MISSING`, or
  have no row in `analysis_index.csv`, `ANALYSIS_NOT_IN_INDEX`, both with their names in the column `reason`, and a record
  that cannot be read, `UNREADABLE`; since 1.4.0, but `OUTPUT_CHANGED` and these since 1.4.1: `ANALYSIS_PANEL_IN_FALSE_COLOURS` and
  `ANALYSIS_DRAWN_OTHERWISE` (section 3.4), and `ANALYSIS_REFUSED`, the last `analyse` refused the image and its figures are of an earlier one), or when
  the scope holds no series (nothing was checked), or when `catalog_series.csv`, `scale_bars.csv` or
  `reports/analysis_index.csv` is not there, or the catalogue holds no series (one line `qa_full_run: NOT VERIFIED: ...`
  names the table and the steps that have to run; no table is written), or when a PNG that `render` listed is gone (since 1.4.1) or empty, `render` could not make the PNGs of a series, a PNG in `png/` is in no table of `render`,
  a combined PDF or an `original_metadata.json` is gone or empty, a source file is incomplete now, or the catalogue names another place than `output_root`, or when the manifest cannot be written; 2 when `work_dir` is inside the repository, or for an invalid
  `--match` or `--match-base` or a negative `--limit`.
- **`check_sources`** (since 1.3.1): `python -m lmproc.tools.check_sources <folder> [...] [--out <table>.csv] [--counts]`.
  The check for incomplete source files that `convert` makes (section 3.2, "Incomplete source files"), for whole folders
  and without converting: for an archive, for a copy before the original is deleted, or for a file that `catalog` calls
  `unreadable`. Prints each file that is incomplete, cannot be read, or ends in a long run of zeros, then the numbers per
  format; `--counts` prints the numbers only. A file that is `not checked` is counted and is no failure; it is not
  named, except a `.vsi` whose stack folders hold no `.ets` file, and a file given by its name that is neither of a
  vendor format nor an `.ets` file (a line `NOT CHECKED <path>: ...`, since 1.4.0). Exit code 0 when no file is
  incomplete and all could be read; 1 otherwise, and when no vendor file was found (`NOT CHECKED`); 2 for a wrong
  command line. No Java. It does not find every damage: only a checksum of the original shows that a copy is whole.
- **`crosscheck_lif`**: for every `.lif` series to convert, decodes every plane with Bio-Formats and with liffile (no
  code in common with Bio-Formats; section 3.2, "What the three readers share") and compares SHA-256 per plane,
  with the function that `convert` runs (section 3.2,
  step 3 (e)); images are matched by LAS X UUID, else by LAS X path and occurrence among all series of the file
  (up to 1.1.0: by image name among the series to convert). Output columns: file, path, series, name, match,
  liffile_path, liffile_dims, planes, mismatched, status (`identical`, `MISMATCH`, `no liffile match`, `not
  compared`, `ERROR`), error (the exception text of an `ERROR` row, the reason of a `not compared` row (a FLIM image,
  for example; a tile scan is compared tile by tile) or what differs in a `MISMATCH` row; a `.lif`
  that cannot be opened gives one `ERROR` row per series, and the other files are still checked). Exit code 0 only when
  every series is identical; 1 otherwise, and when there is no `.lif` series to check (`NOT VERIFIED`); 2 for a wrong
  command line, an `--out` inside the repository, a catalogue that cannot be read, or when Java, the Bio-Formats jar or liffile is not there. Needs Java.
- **`pixel_size_agreement`** (since after 1.1.0): `python -m lmproc.tools.pixel_size_agreement --catalog
  <work_dir>/catalog_series.csv [--catalog ...] --out <folder> [--tolerances 1e-12,1e-9,1e-6,1e-4,1e-3]
  [--print-values]`. The measurement behind the tolerance of the pixel-size check (section 3.2, step 3 (f)): for every
  series of the catalogues, the X and Y pixel size of Bio-Formats against the vendor value that `catalog` recorded,
  with the comparison of `convert`. Reads the catalogue tables only (no image, no Java). Writes
  `pixel_size_agreement.csv` (per series, with paths and names: keep it with the data) and
  `pixel_size_agreement_summary.json` (per format and group, `to convert` or `not converted`: counts, outcomes, the
  largest relative difference and, per tolerance, the series above it; no path, name or pixel size). The printed
  lines carry no value unless `--print-values` is given, so a run on private data can be reported by them alone.
  Exit code 0 when no series to convert is a mismatch at its format's tolerance; 1 when one is, or when no series to
  convert has an axis compared (`NOT VERIFIED`); 2 for a wrong command line, a catalogue that cannot be read or lacks a
  column, or an `--out` inside the repository.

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
with lmproc), or a run manifest could not be written; 2 wrong command line or configuration, including an output folder
inside the repository. Since 1.2.0 every step writes `improc_manifest.json` into each folder given with `--qc`,
`--out`, `--out-dir` or `--work` that it wrote into, and `avg-build` into each `<root>/<session>/analysis_AVG/`
([PROVENANCE.md](../PROVENANCE.md)). Run times per item are in `intensity_metrics_log.csv` (before 1.2.0, a column of
`per_image_mask.csv`). Methods: [qc/METHODS.md](qc/METHODS.md).

### 3.8 `verify` (`lmproc/verify_cli.py`, `verify.py`)

```
python -m lmproc verify --source <vendor file> --series <n> --ome-tiff <file to check> --out <folder>
```

Added after 1.1.0. Runs the comparison of section 3.2, step 3, on an OME-TIFF that already exists, written by any
converter (or by `convert` earlier), against one series of its vendor source. It takes files, not a run
configuration. The file that is checked is opened read-only: it is never written to, renamed or moved, and its
SHA-256 before and after the run is recorded and must be equal.

1. **Source.** Since 1.4.1 the file is first checked as in section 3.2, "Incomplete source files": an incomplete one is refused
   (exit code 2), and a file that ends in zeros or was not closed gets a `WARNING` and a row in the `.csv`; the outcome is
   `source_check` in the record. Bio-Formats decodes every plane of the series; each plane is hashed (SHA-256 in C order, RGB samples
   interleaved) with its Z, C and T index. Since 1.4.1 the second decoder of section 3.2, step 3 (e) decodes the planes of a `.lif`, `.nd2` or `.ims` too, and since 1.5 those of all nine formats. When its
   planes differ from those of Bio-Formats, the source is refused (exit code 2), because an OME-TIFF with the planes of Bio-Formats would not hold the image; when it cannot
   compare them, a row in the `.csv` says so (`source_second_decoder` in the record). The expected values are those that Bio-Formats gives for the source:
   channel names, pixel sizes (X, Y, Z), dimension order, significant bits, time increment and units. For a confocal `.lif` the
   channel names are those of the setting in the file (section 3.2, step 1; since 1.4.0); where the setting does not confirm those of
   Bio-Formats, or Bio-Formats gives none, they are not compared, and a line below the result says so. Since 1.4.1 also the colour and the emission wavelength of each channel, the magnification of the
   objective and the acquisition date are compared, when both the source and the file state them; one that differs fails, and one that only the file or
   only the source states is listed as not compared. Up to 1.4.0 they were not looked at, although this section said that any other difference
   fails (known issue 184). Excitation wavelengths are never compared, nor emission wavelengths of a `.vsi`, because Bio-Formats can give them to
   other channels than the file does; one that differs is listed with both values, and a line below the result names it. The vendor
   values that `convert` fills in where Bio-Formats has none are not used by this step. Since 1.4.0 the pixel size of an
   `.ims` is compared with the length that the file states, as in section 3.2, step 3 (f), and where Bio-Formats gives
   another size, the stated one is expected (`expected.pixel_size_check` in the record; needs h5py); since 1.4.1 this holds for every format with a second reading. Where the source states no size, or where the axis is
   no length, a file that has the size of Bio-Formats all the same is `not verified`. Any other size there cannot be checked: a line `NOT CHECKED` gives it, and the outcome does not depend on it (Z of a single plane always).
   The rules for planes of zeros, for LZ4 and for another release of Bio-Formats than 9.0.0 (section 3.2, step 3 (e)) hold for an
   `.ims` here too: where they say that Bio-Formats alone cannot be trusted, the source is refused with exit code 2.
2. **Layout.** tifffile lists the storage layout of the file. Other converters write layouts that `convert` never
   writes; each is either handled or refused with exit code 2 and a message that names the layout:

   | Layout of the checked file | Outcome |
   |---|---|
   | reduced-resolution copies in SubIFDs (a pyramid) | handled: only the full resolution is compared, and the record says how many reduced copies were not |
   | BigTIFF | handled |
   | RGB samples interleaved, or planar (separate) | handled: planar samples are compared after reordering to interleaved, the order in which the source is decoded |
   | a data set spread over several OME-TIFF files (a `TiffData` that names another file, or the OME-XML in a companion file) | refused |
   | one file that was renamed: `TiffData` gives its earlier name with the UUID of the file itself | handled (since 1.4.0); refused when a file with the earlier name lies beside it, because Bio-Formats reads that one |
   | several series (`Image` elements) in one file | refused |
   | reduced-resolution copies in the main chain of image file directories | refused: the planes cannot be told from their copies |
   | an RGB source stored as single-sample planes | refused: the samples of one source plane are spread over several image file directories |

3. **Comparison.** Both read-backs of section 3.2, step 3 (a) and (b), run, with three differences. Each source
   plane is found in the file by its Z, C and T index (through the `TiffData` elements of the file's OME-XML for
   tifffile, through the plane index that Bio-Formats gives for that Z, C and T), not by its position. A value
   that the source does not state but the file does (a channel name, a pixel size and its unit, a time
   increment) is listed as not compared, with the value in the file: it neither passes nor fails; a line `NOT CHECKED` below the
   result names a time increment, too (since 1.4.1). Since 1.4.1 a pixel size fails
   where the source gives no size for that axis and the file has the one of Bio-Formats all the same: Y of a line scan (it is time), a photo of the slide in a `.czi` with the size of the scan
   (known issue 127), a file that was never calibrated, the resolution of a screen. Since 1.4.1 also `DeltaT` of an `.oir` time series and
   `ExposureTime` of a `.czi` are compared, with the times that the file itself records (section 3.2, step 1): another time fails, and so does one
   that Bio-Formats gives and the file does not prove, such as a `DeltaT` of a `.czi` that is more than two days before the start, more than ten years after it, or no number. For the other formats, a time of a plane that differs, and planes for which the checked file states no time, are listed as
   `not compared`, because another program can count or round these times otherwise; so is a time that Bio-Formats gives for a plane of an `.oif` or `.oib` and
   that is only the number of the plane. Not looked at: the positions of the stage, the aperture, the gain, the pinhole and
   every other setting of the microscope. The number of
   channels is still compared, and a value that the source states must be in the file, the same. The check of the
   write (3.2 (d)) does not apply, because the text given to the other writer is not known. The OME-XML of the file
   is validated against the OME schema (Bio-Formats `OMEXMLService`).
4. **Differences that do not change the image** are reported by class and never fail. Any other difference in the pixels, or in a fact that the source and the file both state and step 3 compares, fails.
   The classes (`lmproc.verify.HARMLESS_CLASSES`) and why none of them can change a pixel or a compared fact:

   | Class | Reason |
   |---|---|
   | `compression` | lossless compression of the stored planes: the planes are compared after decoding |
   | `tiling` | tiles or strips of another size: the planes are compared after decoding, as whole planes |
   | `strip_layout` | rows per strip: the planes are compared after decoding, as whole planes |
   | `plane_order_on_disk` | the order of the image file directories, and the `DimensionOrder` that describes it, when every plane is found by its Z, C and T index and is identical |
   | `creator` | the `Creator` attribute of the OME-XML and the TIFF `Software` tag name the writer, not the image |
   | `rgb_sample_layout` | RGB samples stored planar instead of interleaved: compared after reordering to interleaved |
   | `bigtiff` | 64-bit offsets instead of classic TIFF: a property of the container |
   | `significant_bits_unstated` | no `SignificantBits` attribute in the file while the source uses every bit of the pixel type: the attribute is optional in the OME schema (2016-06) and a value equal to the width of the type adds nothing to the pixel type; a smaller source value that the file leaves out still fails. Since 1.4.1 a file passes, too, when it holds the smaller number that the source states and Bio-Formats writes the width of the type (many `.czi` files; known issue 100) |
   | `image_name` | the name of the image is given by the program that writes the file (tifffile writes `Image0`): it changes no pixel and no other fact |
   | `sub_resolutions` | reduced-resolution copies in SubIFDs: only the full resolution is compared, and the record says so |

   The list began with five classes (compression, tiling, strip layout, plane order on disk,
   creator); the other five were added, each with the reason above, for the layouts of step 2 and for files that
   leave out an optional attribute.

Writes into `--out`, which must lie outside the repository and outside the folder of the source (else exit code 2,
nothing written): `<name>.verify.json` (inputs and the SHA-256 of every source file and of the checked file before
and after, versions, expected values, both read-back records, layout, outcome, exit code), `<name>.verify.csv` (one
row per check: `reader`, `fact`, `source_value`, `file_value`, `outcome` = `pass`, `FAIL`, `not compared: <why>` or
`harmless: <class>`) and `improc_manifest.json`; `<name>` is the file name without `.ome.tif`. An earlier output of the
same name is moved to `_superseded/`. Exit code 0 verified; 1 not verified (a check failed, the pixel data of the
file cannot be decoded, or the file changed during the run), or the run manifest could not be written; 2 wrong command
line, unreadable input, a refused layout or a refused output folder, or the Java heap or the memory ran out while the file
was read (a larger `--jvm-heap`), nothing verified. Needs Java and the Bio-Formats jar.

## 4. Outputs

Nothing is written next to the sources and nothing into the repository.

| Location | Files |
|---|---|
| `<work_dir>/` | `run.log`, `run_config.used.yaml`, `source_hashes.csv`, `source_checks.csv`, `content_hashes.csv`, the catalogue tables (section 3.1), `earlier_images.csv` (section 3.2, "Images under an earlier name"), `display_ranges.csv`, `png_skipped.csv`, `scale_bars.csv`, `scale_bar_missing.csv`, `improc_manifest.json`, `_superseded/<UTC time>/` and `_superseded/<UTC time>_<random>__improc_manifest.json` |
| `<work_dir>/reports/` | the tables of `report` (section 3.5), `analysis_index.csv`, `analysis_skipped.csv`, `spectral_missing.csv`, `qa_combined_pdfs.csv`, the `qa_full_run` tables (`crosscheck_lif` writes to the path given with `--out`) |
| `<config_dir>/` | `sessions.csv`; for a table of 1.4.0 or earlier with Zeiss `.lsm` images also `lsm_names_up_to_1.4.0.csv` and, when something that a person wrote went out of a row, `sessions_up_to_1.4.0.csv` |
| `<output_root>/`, and `analysis.output_root` where it is set | `improc_manifest.json`, `_superseded/` (earlier manifests) |
| `<output_root>/<YYYY_MM_DD_Org_description>/` | `tif/<base>.ome.tif`, `tif/_failed/<base>.ome.tif` (a file that failed a check), `tif/_staging/` (empty after a run), `meta/<base>.{conversion.json, original_metadata.json, proj.npz}`, `png/<base>__<variant>[__t0\|__Tmax].png`, `analysis/<base>__<kind>.{pdf,png,csv,json}`, `analysis/<base>__analysis.json` (the record of the analysis), `analysis_ALL/<base>__analysis_ALL.pdf`; in each of these folders `_superseded/` when something was replaced |
| `--out` of `verify` | `<name>.verify.json`, `<name>.verify.csv`, `improc_manifest.json`, `_superseded/` (section 3.8) |
| `--out` of `check_sources` | the table named there, and `_superseded/` beside it |
| `--out` of `pixel_size_agreement` | `pixel_size_agreement.csv`, `pixel_size_agreement_summary.json`, `_superseded/` |
| `<qc>/` (`lmproc.qc`) | step sub-folders and tables listed in [qc/METHODS.md](qc/METHODS.md); averaged documents in `<root>/<session folder>/analysis_AVG/` |

Every step after `catalog` reads `<work_dir>/catalog_series.csv`, so `catalog` must have run once. Its column `catalog_version` is the version of
ImProc that wrote it. Without that column it is of 1.4.0 or before, which did not compare every pixel size with the one that the source file states:
`render`, `analyse` and `report` then stop before they draw a scale bar (`STOPPED: ImProc 1.4.0 or an earlier version wrote the catalogue`, exit
code 1) until `catalog` and `convert` have run once with the source files. Spot check of any
image by hand: open the `.ome.tif` in Fiji with *File > Import > Bio-Formats*; channel names, pixel size and the
original metadata (*Image > Show Info*) are present. Fiji reads the file with Bio-Formats, the library of read-back
(b): this shows what a user sees, not a check by another reader.

## 5. Limits

- PNGs and MIP panels are auto-scaled per image and are not comparable in brightness between images; for
  side-by-side figures use fixed ranges or the OME-TIFFs. Maximum projections hide depth; the OME-TIFF has every plane.
- For `.lif`, `.nd2`, `.ims`, `.czi`, `.lsm`, `.oib`, `.oif`, `.oir` and `.vsi`, `convert` compares Bio-Formats with
  another reader plane by plane (section 3.2, step 3 (e)); each pair shares no code (but the codecs of JPEG in a `.czi` or `.vsi` and of JPEG XR in a `.czi`) and
  interprets the same format, so a misreading that both make is not found (section 3.2, "What the three readers share" and
  below it); every other format is recorded as `not compared`.
- `verify` compares a file with what Bio-Formats decodes from the source, but for the channel names of a confocal `.lif` and the
  pixel size, which a second reader takes from the source file (section 3.8, step 1; since 1.4.1 for every microscope format). Since 1.4.1 the planes of a `.lif`,
  `.nd2` or `.ims` are first compared with those of the second decoder, and since 1.5 those of all nine formats. What follows holds when the second decoder cannot compare them. When the file was written by a converter
  that decodes with Bio-Formats as well (for example `bfconvert`), an error of that decoder is in both and is not
  found; `verify` then shows that the file holds what the decoder gave, not that the decode is right.
- Where a `.vsi` does not state the number of the channel with a wavelength, the correction assumes that cellSens lists fluorescence channels in channel order; it is applied
  only when the counts match.
- Dye names and excitation wavelengths of a `.lif` are those of the acquisition setting in the file: which dye was
  chosen in LAS X for the detector, not what the sample held.
- Raw TCSPC photon streams in `.lif` are not decoded (FLIM_METHODS.md, section 1); FLIM fits use the whole-image decays
  stored by LAS X unless a PTU export is provided.
- State, validation and known gaps: [HANDOVER.md](HANDOVER.md).

Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
