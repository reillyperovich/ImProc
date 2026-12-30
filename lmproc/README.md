# lmproc: light-microscopy arm

Version 1.5.0.dev0. Lossless, verified conversion of light-microscopy vendor files to OME-TIFF, documented PNG renders
with calibrated scale bars, per-micrograph intensity, spectral-metadata and FLIM analysis, run reports, and a
second-level quality-control subpackage (`lmproc.qc`). Written for Evident cellSens `.vsi`/`.ets` files from the
IXplore SpinSR and Leica LAS X `.lif` files from the Stellaris 8 DIVE. It also reads `.oif`/`.oib`, `.oir`, `.czi`, `.nd2`, `.lsm` and `.ims` through Bio-Formats;
files of other formats are not converted, and `catalog` names them. Tests run offline on synthetic data that they generate themselves.

Instrument and format notes: [../docs/INSTRUMENTS.md](../docs/INSTRUMENTS.md).

## What it does

`lmproc` catalogues every file under the source folders, converts each acquisition to an OME-TIFF whose planes are
proven identical to the vendor decode, renders PNGs for viewing, analyses each converted image, and writes tables that
document what was done and what was not. Each task is a named step.

![lmproc workflow](../docs/lmproc/figures/workflow.png)

| Step | What it does | Main output |
|---|---|---|
| `catalog` | Classifies every file; finds duplicates by content; reads dimensions, pixel sizes, channel roles and colours and acquisition dates from the vendor metadata; proposes output folder names for a person to confirm | `catalog_files.csv`, `catalog_series.csv`, `<config_dir>/sessions.csv`, duplicate, exclusion and date-issue tables |
| `convert` | Writes each series as a zlib-compressed OME-TIFF with the vendor metadata that Bio-Formats returns; verifies every plane by SHA-256 with tifffile and Bio-Formats and the OME-XML against the schema; for `.lif`, `.nd2`, `.ims` and, after 1.4.2, `.czi`, `.lsm`, `.oib`, `.oif`, `.oir` and `.vsi`, decodes every source plane a second time with another reader (liffile, nd2, h5py, czifile, tifffile, oiffile; `.oir` and `.vsi`: its own code), which must agree; for every format, compares the pixel size with a second reading of the file (since 1.4.1; `.lif`, `.vsi` and `.ims` before; `convert.on_pixel_size_mismatch`) | `tif/<base>.ome.tif`, `meta/<base>.conversion.json`, `meta/<base>.original_metadata.json`, `meta/<base>.proj.npz` |
| `render` | Linear-range PNGs of the projections: merges and single channels, with a calibrated scale bar on every PNG whose image states a pixel size and has room for the bar | `png/<base>__<variant>.png`, `display_ranges.csv`, `scale_bars.csv`, `scale_bar_missing.csv` |
| `analyse` | Intensity statistics and figures, detection windows and coarse emission profile, FLIM (LAS X maps, decay-curve fits, phasor); then `combine`: one PDF per micrograph | `analysis/<base>__<kind>.{pdf,png,csv,json}`, `analysis_ALL/<base>__analysis_ALL.pdf`, `reports/analysis_index.csv` |
| `report` | Tables of everything that was converted, skipped, corrected or duplicated, and a generated methods paragraph | `reports/conversion_log.csv`, `worked_up_images.csv`, `worked_up_images_not_ok.csv`, `channel_table.csv`, `metadata_corrections.csv`, `summary.json`, `METHODS_batch_conversion.md` |

| Tool | What it does | Output |
|---|---|---|
| `python -m lmproc.tools.qa_full_run --config <pipeline.yaml>` | After a run: every series converted and analysed, every PNG and image panel with a scale bar, FLIM fit summary; with the run's `--match`, `--match-base` or `--limit`, only the series it selected | `reports/qa_series_status.csv`, `qa_scale_bars.csv`, `flim_fit_summary.csv`, `qa_summary.json` |
| `python -m lmproc verify --source <vendor file> --series <n> --ome-tiff <file> --out <folder>` | Checks an OME-TIFF that already exists, written by any converter, against one series of its vendor source with the comparison of `convert`; the file is only read | `<name>.verify.json`, `<name>.verify.csv` in `--out` |
| `python -m lmproc.tools.crosscheck_lif --catalog <work_dir>/catalog_series.csv --out <csv>` | Decodes every plane of every `.lif` series to convert with Bio-Formats and with liffile and compares SHA-256 | the `--out` table |
| `python -m lmproc.tools.pixel_size_agreement --catalog <work_dir>/catalog_series.csv --out <folder>` | Measures, per series of a catalogue, the relative difference of the Bio-Formats and the vendor pixel size (no Java); the printed summary names no file and no value | `pixel_size_agreement.csv`, `pixel_size_agreement_summary.json` in `--out` |

`lmproc.qc` (`python -m lmproc.qc <step>`; `python -m lmproc.qc --list-steps`) checks a processed archive against
reference images that the study names in three input tables ([INPUT_SCHEMA.md](../docs/lmproc/qc/INPUT_SCHEMA.md);
methods: [METHODS.md](../docs/lmproc/qc/METHODS.md); configuration template `config/lmproc/qc/qc.example.yaml`):

| QC step | What it does |
|---|---|
| `validate` | checks the input tables of a QC folder (files, columns, ids, vocabulary) |
| `intensity-metrics` | per-image, per-channel metrics, tissue mask, exact histograms |
| `dup-hash` | SHA-1 of the pixel array of every OME-TIFF; sets of identical images |
| `dup-apply` | applies the study's duplicate decisions to table 04 (repeatable) |
| `intensity-flags` | thresholds from the assigned references, flags, leave-one-out, alternative definitions |
| `intensity-report` | consistency checks and `INTENSITY_METHODS.md` |
| `flim-flags` | FLIM evidence, baseline, shift, consistency with published lifetimes, flags |
| `review-select` | draws the coded sets of the blinded visual review (round 1 or 2) |
| `review-sheets` | renders the blinded contact sheets (round 1 or 2) |
| `consolidate` | one row per item with every flag and the visual score |
| `avg-thumbnails` | caches small per-channel projections |
| `avg-build` | averaged-analysis PDF and CSV per sampling date × instrument family × treatment |
| `avg-summary` | cross-date summary report and workflow model |
| `references` | tables of published lifetimes and spectra (offline by default) |

Full description, outputs and limits: [docs/lmproc/WORKFLOW.md](../docs/lmproc/WORKFLOW.md).
Analysis methods: [docs/lmproc/ANALYSIS_METHODS.md](../docs/lmproc/ANALYSIS_METHODS.md),
[docs/lmproc/FLIM_METHODS.md](../docs/lmproc/FLIM_METHODS.md).
FLIM lifetimes fitted by `analyse` are screening estimates: the instrument response is modelled (fitted to the sample
decay), not measured, and no reference dye is used. Every fit carries a quality flag (`ok`, or `poor` with the
reasons); read each lifetime with it.
Current state and roadmap: [docs/lmproc/HANDOVER.md](../docs/lmproc/HANDOVER.md).

## What it guarantees

| Guarantee | How |
|---|---|
| Sources are read-only | source folders are only read; `output_root` is excluded from the scan; outputs go under `output_root`, `work_dir` and `config_dir` only |
| Lossless conversion, proven | the SHA-256 of every plane, taken as Bio-Formats decodes it, must equal the SHA-256 of the same plane read back from the OME-TIFF by tifffile and by Bio-Formats; dtype and values are never changed. Both read-backs also compare the channel names and the pixel sizes with what was written (since 1.1.0) |
| Vendor metadata kept | every vendor key/value that Bio-Formats returns is stored as OME `OriginalMetadata` and in `<base>.original_metadata.json`; some entries of lists are lost in Bio-Formats (known issue 103) |
| Metadata corrections are explicit | empty OME fields are filled from vendor keys, non-empty fields are not overwritten, with two corrections of what Bio-Formats gives to the wrong channel: the cellSens emission wavelengths (shifted by one channel when a transmitted-light channel comes first; applied only when the channel counts match) and, since 1.4.0, the dye names and excitation wavelengths of confocal `.lif` images; since 1.4.1 also pixel sizes, dates and times that are not those of the file; a pixel size in the unit "pixel", which is no length, is taken out, and the general image name `macro image` of cellSens is replaced; every change is listed in `metadata_corrections.csv` |
| Valid OME | the OME-XML is validated against the OME schema before a file is accepted |
| Failures cannot pass as good | a file that fails a check is put into `tif/_failed/`; a source file that is shorter than its own tables say is not converted (`.lif`, `.lsm`, `.czi`, `.nd2`, `.vsi`, `.ims`, `.oir`, `.oif`; not every damage is found, see `docs/lmproc/WORKFLOW.md`, "Incomplete source files"); an output, a PNG or a figure that belongs to another source file or series than its name now stands for is never used |
| Resumable | verified series and analysed series are skipped on a re-run unless `--force`; a converted series is skipped only while its OME-TIFF has the size and the SHA-256 that its `conversion.json` holds and its source files were not replaced, otherwise it is named in the log and converted again (a record of 1.2.0 or earlier, which holds no SHA-256, is accepted only against the run manifest of the run that converted it, see `docs/lmproc/WORKFLOW.md`, "Re-run"); files that would be replaced are moved to `_superseded/` |
| Duplicates by content | identical copies are found by SHA-256 of their pixel-bearing files or decoded planes, not by name; one canonical copy is converted |
| No invented dates | dates come from the file metadata (UTC converted to the configured time zone; `.lsm`, `.oif` and `.oib` state local time, which is used as it is); an undated series is held (`hold:NODATE`) unless it can inherit from its parent acquisition or a single-date container |
| Calibrated scale bar on every PNG that can have one | from the OME pixel size × the PNG binning factor; a PNG without a calibration, or too small for a bar and its label, has no bar and is listed with the reason |

## Install (once per machine)

```bat
conda env create -f environment-lmproc.yml
conda activate lmproc
python -m lmproc.tools.get_bioformats
python -m unittest discover -s tests/lmproc
```

All commands are run from the repository root. The tests use
synthetic inputs that they generate themselves; no microscope data are needed. The Bio-Formats round-trip tests need
Java, which the environment file brings, and the Bio-Formats file, which the third line fetches; they are skipped
without them. `lmproc/bf.py` finds both at
fixed places in the conda environment whose Python runs (never in another environment); the environment variables
`LMPROC_BF_JAR` and `LMPROC_JVM` point it elsewhere (`docs/INSTALL.md`, "Java and Bio-Formats for a pip
installation").

If Python is started in safe-path mode (environment variable `PYTHONSAFEPATH` set, or option `-P`), the current folder
is not searched for packages and `python -m lmproc` reports "No module named lmproc". Set `PYTHONPATH` to the
repository root in that case (`set PYTHONPATH=%CD%` in `cmd`, `$env:PYTHONPATH = (Get-Location).Path` in PowerShell).

## Run

1. Copy `config/lmproc/pipeline.example.yaml` to a location **outside this repository** (from a pip installation:
   `python -m improc templates lmproc --out <file>`) and fill in every
   `<placeholder>` (`sources`, `output_root`, `work_dir`, `config_dir`, and `timezone`: the IANA time-zone name of
   the site where the instruments run, in which acquisition dates are taken).
2. Catalogue, then review the proposed folder names:
   ```bat
   python -m lmproc --config <your pipeline.yaml> --steps catalog
   ```
   Open `<config_dir>/sessions.csv`, fill in `organism_confirmed` (and `description_confirmed` where the proposal is
   wrong) and run `catalog` again; confirmed rows are kept on every re-run (after an update from 1.4.0 or earlier, some
   rows with Zeiss `.lsm` images have to be confirmed once more: [UPGRADING.md](../docs/UPGRADING.md), entry 100). A spreadsheet program changes the form of
   the dates when it saves the table: LmProc reads `11/18/2021` or `18.11.2021`, but `1/5/2030` can be two days, so
   the run stops, names the row and asks for `2030-01-05` (since 1.4.1).
   `organism_confirmed` takes the organism code of the session, which becomes the `<Org>` part of the output folder
   name `YYYY_MM_DD_<Org>_<description>`: two letters, the first a capital, such as a code of `naming.organisms`
   in your configuration (`Ab`, for example), `Xx` for no organism or an unknown one, or `Mx` for more than one.
   The column `organism_proposed` holds the proposal (`Xx` while `naming.organisms` is empty); copy it when it is
   right. Any text other than an empty cell confirms the row (status `CONFIRMED`) and is used as written: unlike
   the description, the code is not cleaned before it becomes part of a folder name, so use letters only (no
   space, `/`, `\` or `:`); the cover page of the combined PDF names the organism only for a code of two letters
   (its display text is taken from `naming.organism_names`). An empty cell keeps the proposal and leaves the row
   marked `TODO: organism not confirmed by owner` in the reports.
3. Convert, render, analyse and report:
   ```bat
   python -m lmproc --config <your pipeline.yaml> --steps convert,render,analyse,report
   python -m lmproc.tools.qa_full_run --config <your pipeline.yaml>
   ```
   Options: `--limit N` (first N series, for a trial run), `--match "<regex>"` (sources whose path matches),
   `--match-base "<regex>"` (series whose output base name matches, for single series of a multi-series `.lif`),
   `--force` (redo series already verified or analysed), `--combine` (with `--steps analyse`: only rebuild the
   combined PDFs), `--jobs N` (`convert` only: N source files at a time, each in its own worker process with its
   own Java virtual machine; default 1, no worker process; `convert.jobs` in the configuration is the same
   setting; section 3.2 of [WORKFLOW.md](../docs/lmproc/WORKFLOW.md) gives what stays the same, the memory per
   job and the measured times). Without `--steps` all five steps run.
   `qa_full_run` checks every series that the catalogue has to convert. After a run limited with `--match`,
   `--match-base` or `--limit`, give it the same options (for example
   `python -m lmproc.tools.qa_full_run --config <your pipeline.yaml> --match "<regex>"`) to check only the series
   that the run selected; without them, the series the run did not select are counted as not ok, named as not run
   (no conversion record), and the exit code is 1.
4. Read the exit code, `<work_dir>/run.log` and `<work_dir>/reports/`: 0 = every requested step ran and no series failed
   (a series that no second decoder compared passes, except an `.ims` with planes of zeros or with LZ4, or that another
   release of Bio-Formats than 9.0.0 read; with `second_decoder.enabled: false` these give a `WARNING`, but an `.ims` of which every
   plane is zeros is refused; `run.log` counts the series that were not compared apart); 1 = at least one series failed (counts
   per step in `run.log`; the series are listed in `conversion_log.csv` and `analysis_skipped.csv`) or an exception
   stopped the run; 130 = stopped with Ctrl+C, and `run.log` has no last line `run ended: ...` or `exit code 1: ...` then
   (unless it was stopped after the last step, while it wrote the run manifests); what was not finished is not recorded as
   failed. Run the same command again: without `--force` it goes on with what is not done, and it first writes the manifest
   of what the stopped run had finished, from the notes in `_unfinished/`. A stopped run with `--force`
   has to be repeated with `--force`, because the series that it did not reach keep their earlier output and count as done
   (`--match` selects them). A run ends 5 seconds after Ctrl+C at the latest; 2 = wrong command line or
   configuration (unknown step name, misspelt or unknown key, placeholder, output folder inside the repository or inside a
   source folder), nothing started.
5. Check the outputs, then or after copying them: `python -m improc verify <output_root>`. A run writes one
   `improc_manifest.json` into `work_dir`, `output_root` and `analysis.output_root`, and `verify` checks every
   manifest below the folder it is given, so with `work_dir` inside `output_root` (as in the template,
   `<output-root>/_pipeline`) this one command checks both. Give `verify` each of these folders that lies outside
   `output_root` as well; `config_dir` has no manifest of its own.

### Configuration notes

- `naming.organisms`, `naming.description_keep_tokens`, `naming.organism_names` and
  `constructs.primary_label_prefixes` are empty by default; with them empty, every organism proposal is `Xx` and no
  label counts as primary. The study supplies its own vocabulary in its copy of the configuration.
- The command line refuses a configuration that still holds a template placeholder (a value beginning with
  `<name>`), and a `work_dir`, `output_root`, `config_dir` or `analysis.output_root` inside the repository.
- A relative `config_dir` is resolved against the folder of the configuration file.
- Analysis parameters come from `config/lmproc/blocks/analysis.yaml` (`analysis_config: null`); keys under `analysis:`
  in the run configuration override them. FLIM parameters are `lmproc.flim.DEFAULTS`, identical to
  `config/lmproc/blocks/flim.yaml`; override them under `analysis.flim`.
- The configuration used, the command line and the software versions (with `git_tree_lmproc`, the git tree id of the
  `lmproc/` folder) are written to `<work_dir>/run_config.used.yaml` on every run.

## Before every pull request

```bat
python -m unittest discover -s tests/lmproc
python -m unittest discover -s tests/improc -t .
python -m unittest discover -s tests/tools -t .
```

Maintainers also run the private-reference check, `python tools/check_private_refs.py --denylist <file kept outside
this repository>`, before merging. Its term list is private, so contributors cannot run it and do not need to.

Credit: Reilly Perovich (https://orcid.org/0009-0002-2767-9060).
