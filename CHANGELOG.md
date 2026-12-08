# Changelog

All notable changes to ImProc are recorded here, newest first.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## 1.1.1 - 2026-12-12

Packaging, documentation and continuous integration only: ImProc is installable from PyPI, and the unit tests
also run on Linux. No processing change: a run gives the same outputs as with 1.1.0, apart from the version that
it records. Version 1.1.0, published on PyPI from its tag,
remains the code evaluated in `paper/`.

### Added
- Linux: the unit-test workflow also runs both arms on Linux (x86-64), with the same environment files.
  [docs/INSTALL.md](docs/INSTALL.md) gains "Linux and Slurm clusters": building the environments where there is
  internet access, a batch-job example with placeholders, and notes on submit folders, memory and environments that
  keep pip packages outside `site-packages`. Checked by hand on a Rocky Linux 9 cluster (login and compute nodes):
  `tests/emproc` 232, `tests/improc` 49, `tests/tools` 31 and `tests/lmproc` 267 tests (Java 17, Bio-Formats 8.0.0)
  with the pins of the environment files. Nothing in the packages changes.
- "Linux and Slurm clusters" also covers clusters whose compute nodes mount home read-only: outputs and the
  bytecode cache (`PYTHONPYCACHEPREFIX`) elsewhere, and the environment's own programs instead of `micromamba run`.
  With that, all four suites passed in batch jobs on such a cluster with version 1.1.0 (lmproc 267, emproc 232,
  improc 49, tools 31).
- Test workflow: each test step now ends with a status test instead of the `exit` builtin. On Linux runners a
  login shell (`bash -el`) that runs `exit` reads `~/.bash_logout`, whose `clear_console` fails without a console
  and, under `set -e`, failed steps whose tests had passed.
- Zenodo DOI of version 1.1.0, [10.5281/zenodo.24957132](https://doi.org/10.5281/zenodo.24957132), listed under
  `identifiers` in `CITATION.cff`, in `README.md` "How to cite" and in `NOTICE`.
- Publishing workflow `.github/workflows/publish.yml`: builds the source archive and the wheel of a release tag,
  checks them (`twine check --strict`, the installation check of `tools/check_install.py`, every test suite with
  the dependencies that pip resolves) and uploads them to PyPI, or of any ref to TestPyPI, with Trusted
  Publishing (no stored token; signed attestations; an upload to PyPI waits for a maintainer's approval).
  [docs/PUBLISHING.md](docs/PUBLISHING.md) describes the one-time set-up and the release steps for PyPI and
  conda-forge. Nothing in the packages changes.
- `tests/tools/test_release_metadata.py` (3 tests): `README.md` has no relative link or image; every link of
  `README.md` and `pyproject.toml` into the repository at a fixed ref names the tag of the version in
  `pyproject.toml`; that version equals the version of `lmproc`, `lmproc.qc`, `emproc`, `improc` and
  `CITATION.cff`.

### Changed
- `README.md` "Installing" and `docs/INSTALL.md` "Route 2": install from PyPI
  (`python -m pip install "improc-microscopy[all]"`); the `git+` and archive forms of the tag remain. The
  sentence that ImProc is not on a package index is removed.
- `README.md` links into the repository, and its overview figure, with absolute addresses pinned to the tag of
  the release, because `README.md` is the project description on PyPI, where relative links do not work.
- `pyproject.toml`: the project link "Changelog" named the tag `v1.0.1`; it now names the release, like
  "Installation".
- Version 1.1.1 in `pyproject.toml`, `lmproc`, `lmproc.qc`, `emproc`, `improc` and `CITATION.cff`
  (`date-released: 2026-12-12`); README, NOTICE, KNOWN_ISSUES, the handovers, PROVENANCE and the environment file
  headers name 1.1.1. The pinned environments are unchanged.

## 1.1.0 - 2026-12-07

Four checks that earlier versions recorded now decide the result. They were found by running 1.0.0 on public
vendor files and on output files damaged on purpose (1.0.1 processes files exactly as 1.0.0 does). A run that
passed before gives the same outputs, except where noted under "Changed".

### Changed
- **SEmProc: a pixel size that contradicts the stored field width is no longer passed on** (known issue 12).
  New key `catalog.on_calibration_mismatch` with the values `refuse` (default), `field_width` and `pixel_size`.
  With `refuse`, a micrograph whose header pixel size and stored field width differ by more than 0.5 % is treated
  as uncalibrated: it is converted and its pixels verified, the OME-TIFF carries no physical pixel size, no scale
  bar is drawn (reason in `scale_bars.csv`), the reason is listed in `catalog/errors.csv`, and **the run ends
  with exit code 1** (before: flagged, scale bar from the header value, exit code 0). `field_width` and
  `pixel_size` name the value to use and end with exit code 0; `pixel_size` reproduces the earlier behaviour.
  `micrographs.csv` gains the columns `pixel_size_header_nm`, `pixel_size_field_width_nm` and
  `calibration_decision`; the column `calibration` of `conversion.csv` can also read `field_width`,
  `pixel_size_accepted` or `refused_mismatch`; the report counts each decision and names it in the methods
  paragraph. Micrographs whose two values agree are unaffected. Existing configuration files need no change.
- **LmProc `convert`: both read-backs now compare the pixel sizes, and the tifffile read-back compares the channel
  names** (known issue 4, now closed). A pixel size (X, Y, Z) that the source has must read back with the same
  value (relative tolerance 1e-9, in micrometres) through tifffile's copy of the OME-XML and through Bio-Formats;
  a missing or different value fails the conversion. The tifffile read-back parses the OME-XML (it searched the
  text before) and fails when a channel name differs or the XML cannot be parsed. `conversion.json` gains
  `checks.physical_size_um` (expected value, value read back and verdict per axis) in both read-backs,
  `checks.ome_xml_parsed`, and `checks.physical_size_units_not_compared` for sizes in a unit without a fixed
  length. A conversion that was accepted before with a wrong or missing pixel size in the file now fails; no
  other result changes.
- vEmProc `mrc`: files named `.map` or `.mrcs` are read when their header carries the `MAP ` stamp of MRC2014
  (before, only `.mrc` was read, so deposited maps were left out without a message). A `.map` or `.mrcs` file
  without the stamp is another format: it is listed in the new table `mrc/mrc_skipped_not_mrc.csv` and is not a
  failure. A truncated `.map` with the stamp makes the step fail, as a truncated `.mrc` does.

### Fixed
- Release date of 1.0.1 corrected to 2026-12-07, the day it was published, in `CITATION.cff` (`date-released`) and in
  this file. The files in the tag `v1.0.1`, and the Zenodo archive made from it, still say 2026-12-08.
- `improc.provenance.verify_manifest` on a manifest that a later run moved to `_superseded/` reported every
  listed file as missing, because paths were resolved against the folder the manifest had been moved to. The
  paths are now resolved against the folder the manifest was written for (new function `manifest_base`; both
  `_superseded/<UTC>_<random>__improc_manifest.json` and `_superseded/<UTC>/improc_manifest.json`), and tables
  that lmproc archived beside such a manifest are checked as archived. New optional argument `base`.
- SEmProc `render`: the reason given for a missing scale bar on a micrograph with a refused calibration names
  the disagreement instead of "no pixel size in the vendor metadata".

### Added
- Zenodo DOI of version 1.0.1, [10.5281/zenodo.24954176](https://doi.org/10.5281/zenodo.24954176), listed under
  `identifiers` in `CITATION.cff`, in `README.md` "How to cite" and in `NOTICE`.
- Tests: `tests/emproc/sem/test_sem_calibration_policy.py` (10), `tests/emproc/vem/test_mrc_extensions.py` (4),
  `tests/lmproc/test_readback_metadata.py` (13), and 5 tests of superseded manifests in
  `tests/improc/test_provenance.py`. Totals: `tests/lmproc` 267, `tests/emproc` 232 (vEmProc 143, SEmProc 79),
  `tests/improc` 49, `tests/tools` 31 (13 before, and the 18 tests of the evaluation scripts).
- `paper/`: the scripts behind the evaluation of ImProc on public vendor files and on output files damaged on
  purpose (demonstration, fault injection, run time, manifest re-check, figures), the table of public sources with
  the commit and SHA-256 of each file, and the results of both rounds (1.0.0 and 1.1.0) in `paper/README.md`.
  Nothing in `paper/` is imported by the packages, and no data file is kept in the repository.

## 1.0.1 - 2026-12-07

Citation and installation. Nothing in how a file is read, converted, rendered or measured changes, so results of
1.0.0 and 1.0.1 are the same; every pipeline can now be started from a pip installation.

### Added
- Zenodo DOIs: [10.5281/zenodo.24947971](https://doi.org/10.5281/zenodo.24947971) for all versions (the citation in `README.md` "How to cite", the
  first DOI badge, `NOTICE` and the `doi` of `CITATION.cff`) and [10.5281/zenodo.24947972](https://doi.org/10.5281/zenodo.24947972) for version 1.0.0 (named in
  the same places, listed under `identifiers` in `CITATION.cff`, and shown as a second DOI badge at the top of `README.md`).
- The configuration templates, the LmProc analysis and FLIM parameter blocks (`config/`) and the Dragonfly export macro
  with its README (`macros/emproc/`) are installed with the package, as `improc/_config/` and `improc/_macros/`
  (`pyproject.toml`, `package-dir`). The repository keeps them where they were; they are not duplicated in git.
  A pip installation can therefore start every pipeline without a clone (`KNOWN_ISSUES.md` 16 of 1.0.0 is closed);
  LmProc still needs a Java runtime and the Bio-Formats jar, as `docs/INSTALL.md` describes.
- `improc.resources`: finds a template or the macro, in the repository first (a clone or an editable installation
  always uses its own, possibly edited, files) and in the installed package otherwise.
- `python -m improc templates --list` lists the templates and where each is read from; `python -m improc templates
  <name> --out <file>` copies one to start a configuration. A copy never replaces an existing file and is refused
  inside the code folder (exit code 2, nothing written).
- `tools/check_install.py`: checks an installation from outside any clone (the commands of `docs/INSTALL.md`
  "Check the installation", every template found in the installed package and copied unchanged, an unfilled LmProc
  template refused for its placeholders, the analysis parameters read from the installed block). The test workflow
  has a new job that builds the wheel, installs it in a new virtual environment on Windows and runs this check.

### Changed
- `lmproc` reads its template (the keys a configuration may hold) from `config/lmproc/` of the repository when it
  exists, else from the installed package. The message for a template missing from both now says that the
  installation is incomplete; before, a plain pip installation always stopped there (exit code 2).
- LmProc analysis settings: when the repository has no `config/lmproc/blocks/analysis.yaml`, the default block file is
  the installed copy (recorded as `_block_file`, as before). The values are those of the repository file, which are
  equal to the built-in defaults, so results do not change. A block file named in `analysis_config` is never
  replaced by the installed one.
- vEmProc `session-read`: the default Dragonfly export macro is the repository file, else the installed copy;
  `session_read.macro_file` still takes precedence. The `export-compare` hint names the command that copies the macro
  out of an installation.
- `docs/INSTALL.md`: route 2 (pip) no longer needs a clone for a pipeline; new instructions to copy a template;
  "Known limits of a plain pip install" reduced to what still applies; `tools/check_install.py` described.

## 1.0.0 - 2026-12-07

First public release, under the Apache License, Version 2.0.

### Added
- **LmProc** (`python -m lmproc`), light microscopy: steps `catalog`, `convert` (lossless OME-TIFF; every plane
  verified by SHA-256 with tifffile and Bio-Formats), `render` (PNGs with calibrated scale bars), `analyse`
  (intensity, spectral, FLIM; combined PDF per micrograph) and `report` (tables and a generated methods paragraph);
  tools `qa_full_run` and `crosscheck_lif`; `lmproc.qc` with 14 quality-control steps (`python -m lmproc.qc`) and
  reference tables of published lifetimes and spectra, each value with its DOI.
- **vEmProc** (`python -m emproc.vem`), volume EM: readers for MRC volumes, the depth-resampling sidecar, Dragonfly
  `.ORSSession` sessions and binary STL; steps `inventory`, `mrc`, `truez`, `session-index`, `session-read`,
  `export-compare`, `morpho`, `traced`, `versions`, `mesh`; an export macro to run inside Dragonfly.
- **SEmProc** (`python -m emproc.sem`), 2D SEM micrographs: readers for Zeiss SmartSEM (TIFF tag 34118) and Hitachi
  SU `[SemImageFile]` sidecars; steps `catalog`, `convert`, `render`, `analyse`, `report`.
- Offline unit tests on synthetic data for every arm; pinned conda environment and exact lock file per arm.
- `docs/INSTRUMENTS.md`: instruments, vendor software and file formats the readers expect.
- `agents/README.md`: house rules for automated coding agents working in the repository.
- Licence and notices: Apache License 2.0 (`LICENSE`), `NOTICE` with the copyright and the requested citation,
  `THIRD_PARTY_NOTICES.md`, and an SPDX licence identifier in every Python file. `NOTICE`, `README.md` ("How to
  cite") and `CITATION.cff` also say that a manuscript describing ImProc is in preparation and should be cited once
  published, and invite users for whom ImProc is the only quantitative analysis of their microscopy research to
  consider inviting the author as a co-author on their paper or other output, in addition to citing ImProc. These
  are requests, not licence conditions.
- Packaging: `pyproject.toml` builds the distribution `improc-microscopy` with the commands `lmproc`, `vemproc` and
  `semproc`. It is not published on a package index. The configuration templates are not package data yet, so a
  pipeline is run from a clone of the repository.
- **Run manifest and provenance record** (`improc/`, `python -m improc provenance`): every run of lmproc,
  vEmProc and SEmProc writes `improc_manifest.json`, listing each file it produced with the file's SHA-256, the tool version, the arm and
  steps run, the time, a hash of the settings used, and the citation. The same record is written into the
  metadata of the PNG, OME-TIFF and PDF outputs of lmproc and lmproc.qc (vEmProc and SEmProc outputs are covered
  by the manifest only; lmproc.qc writes no manifest yet). Pixel data and table values are never modified, so the lossless
  guarantee and the per-plane SHA-256 checks are unaffected. A random identifier distinguishes one installation
  from another; it is derived from nothing about the machine or the person, can be shown or replaced with
  `python -m improc provenance --show` / `--reset`, and nothing is ever sent anywhere. Embedding can be switched
  off with `IMPROC_EMBED=0`; the manifest is written regardless. Documented in full in `docs/PROVENANCE.md`.

### Changed
- `config/lmproc/pipeline.example.yaml`: `timezone` is now a required placeholder (`<iana-time-zone>`) instead of a
  site default. Existing configuration copies that set `timezone` are unaffected; a new copy must fill it in.

### Fixed
- `lmproc` catalog: folder names in `exclude_dir_names` now match case-insensitively on every platform, as
  `config/lmproc/pipeline.example.yaml` documents. Before, `os.path.normcase` folded case on Windows only, so on Linux
  and macOS `_temp` did not exclude a folder named `_TEMP`, and a folder path written with `\` was not split. Behaviour
  on Windows is unchanged for ASCII folder names. New test `test_dir_name_case_insensitive_everywhere`; the
  `exclude_files` test now asserts each platform's documented rule (whole paths stay case-insensitive on Windows only).
- vEmProc `export-compare`: an exported object that Dragonfly creates at load time (marked not representable, not
  stored in the session file; seen with Dragonfly 2027.1 as `volume_roi_channel <title>`) is listed as
  `runtime-only (not compared)` and no longer fails a correct comparison. Every object that is not identical is now
  printed. A run with no export to compare is `NOT VERIFIED` (exit code 1) instead of `ok`; new column `result`.
- vEmProc `truez`: the spacing table also lists the configured `truez.interpolation_xml`, so it is no longer empty
  when `inventory` did not see the sidecar's folder.
- vEmProc `session-index`, `session-read`: a session in the older `ORSZ` container gives one line naming the format
  instead of a traceback. `versions` reports that container as `ORSZ` (its fifth byte was printed as a character).
- `python -m improc provenance --show` prints the install-id location relative to its folder variable
  (`%LOCALAPPDATA%`, `~`, ...), so the account name is no longer printed.
- Documentation corrected after pre-release testing on real vendor files: version text, test commands,
  the private-reference check described as a maintainer check, the SEmProc manifest, and a note on which run files
  hold local paths (`docs/PROVENANCE.md`, "Sharing outputs").

#### Failure reporting, corrected before release

A review of every command and step for failures that could end with exit code 0, and an independent test run on
Leica LAS X confocal tile scans, found the cases below. All are corrected; each has a unit test that fails on the
earlier code. The rule is now the same in every arm: `0` everything requested succeeded and was verified, `1`
at least one item failed or could not be verified, `2` command line or configuration refused, nothing started.
What is known not to follow the rule yet is listed in `KNOWN_ISSUES.md`.

LmProc
- `convert`: a channel without a name (empty or absent in the vendor metadata) no longer fails verification of a
  correct conversion. The name written and the name read back are compared after the same normalisation.
- `catalog`: two series that would be written to the same output file (same folder and base name, compared
  without regard to case) get distinct names (`__s<series>`, then a short hash of the source path). If names
  still clash, `catalog` stops before any conversion and names the rows. Before, the second series overwrote
  the first, or was taken as already converted.
- `convert`: a series counts as already converted only if the conversion record names the same source file
  (path relative to its source folder) and the same series. A source folder that moved as a whole is not
  converted again.
- `convert --force`: when a re-conversion fails verification, the earlier file under the good name is moved to
  `tif/_superseded/`; it is never deleted and no longer stands in for the failed result.
- `render`: no PNG is made from a conversion that failed verification or has no verified record; the series is
  listed in `png_skipped.csv` (variant `all (conversion not verified)`). A converted series whose projection file is missing
  is a render failure (exit code 1), not a silent skip.
- `analyse`: a series whose spectral or FLIM part raised an error has status `partial` in `__analysis.json`,
  is logged as failed (exit code 1) and is analysed again on the next run. Before, it was recorded as `ok`.
  `analysis_skipped.csv` gives the actual reason a series was skipped.
- `combine`: failures count towards the exit code; a series that is not verified gets no new combined PDF; the
  page count of a new combined PDF is checked before it replaces the earlier one.
- `catalog`: a vendor file that Bio-Formats cannot open, or a source folder that cannot be read, gives exit
  code 1 (empty LAS X stubs and `.vsi` headers without a pixel folder are excepted, as documented).
- `report`: `worked_up_images.csv` lists verified conversions only; every other series to convert is in the new
  `worked_up_images_not_ok.csv`, and the generated methods paragraph states the counts. `--steps report` exits 1
  while the catalogue holds a failed series.
- Command line: an invalid `--match` / `--match-base` expression, a negative `--limit`, a configuration that is
  not valid YAML, and a run that cannot start (log not writable, Java cannot start) are refused with exit code 2
  and one line. A selection that matches no series is `NOT VERIFIED` (exit code 1), not success. The
  configuration folder is created if it does not exist (before: `catalog` ended with a traceback).
- Bio-Formats lengths in pixel or reference-frame units are treated as uncalibrated (no pixel size, no scale
  bar, a row in `scale_bar_missing.csv`). Before, the raw number was taken as micrometres.
- Tools: `crosscheck_lif` exits 1 on a mismatch, a series without a match, an error, or nothing to check, and
  one unreadable file no longer ends the run; `qa_full_run` exits 1 when a series failed and finds the analysis
  record when `analysis.output_root` is set. Both refuse an output folder inside the repository (exit code 2).

lmproc.qc
- `intensity-metrics` exits 1 on any mismatch with the lmproc statistics, any row or item that could not be
  compared, and any item error. `intensity-report` adds the hard checks "no row left uncompared" and "every
  processed item compared". `consolidate`, `review-select`, `avg-thumbnails` and `avg-build` refuse to run on
  intensity tables whose check record lists a failed hard check.
- Item identifiers are read as text in every QC table, so an identifier such as `001` keeps its leading zeros.
  FLIM caches written earlier for such identifiers do not match; re-run `flim-flags` with `--refit
  --recompute-pixel-spread`.
- The per-item cache of `intensity-metrics` is reused only if the OME-TIFF and the lmproc statistics file are
  unchanged (path, size, modification time). The first run after an update recomputes every item once.
- `flim-flags`: an acquisition whose excitation line is not recorded is `not assessable` and is left out of the
  baselines. Before, its value was attributed to the fixed 1045-nm line. Flags can differ for such acquisitions
  and for treated acquisitions whose baseline contained one. Per-pixel phasor maps that cannot be read are
  recorded (`ph_px_error`) and give exit code 1.
- `dup-hash`, `avg-thumbnails`, `avg-build` and `review-sheets` exit 1 when they record a failure for an item
  or group (an OME-TIFF that cannot be hashed, an error row, a scale bar that cannot be drawn).
- Every QC step refuses an output folder inside the repository (exit code 2).
- `references --online`: BibTeX from Crossref is read as UTF-8; time stamps in the reference tables are UTC.

vEmProc
- `mrc` exits 1 for a truncated volume or an unreadable header; `inventory` and `versions` exit 1 for a root
  that is not a readable folder (`versions` records walk errors in the new `versions_errors.csv`).
- `truez` exits 1 when more than 1 % of the pixels inside the crop of any slice are zero, because the noise
  values are then biased by padding.
- `morpho` exits 1 when its voxel-set cross-check disagrees, a configured class ROI is missing or found more
  than once, or a configured comparison session does not exist.
- `export-compare`: objects that failed to export in Dragonfly are listed as `export failed (not compared)`
  and the result is `NOT VERIFIED` (exit code 1).
- `--steps a,b` naming a step for which the configuration has no section is refused (exit code 2). `--steps
  all` with no step section is `NOT VERIFIED` (exit code 1).

Repository
- `tools/check_private_refs.py`: a wrong `--root` or `--denylist`, or a scan of no files, is exit code 2 and no
  longer a pass.
- Documentation: the statement on network use now names the one command that contacts a network
  (`python -m lmproc.qc references --online`: to Crossref, and with `--refresh-open-sources` to Europe PMC; on
  request only); every guarantee
  stated in `README.md` and the workflow documents was checked against the code and reworded where it said more
  than the code enforces; new `KNOWN_ISSUES.md`.

### Before 1.0.0
- 2026-11-28 to 2026-11-30: developed privately as the light-microscopy package `lmproc` 0.1.0 and the
  electron-microscopy package `emproc` 0.1.0; the volume-EM code moved to `emproc.vem` and the 2D SEM arm
  `emproc.sem` was added. `python -m emproc` remains a deprecated alias of `python -m emproc.vem`.
