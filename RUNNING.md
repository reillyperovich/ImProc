# Running ImProc

![ImProc overview: instruments and files, named steps of each arm, outputs](docs/figures/improc_overview.png)

*Figure: what each arm reads, the named steps it runs and what it writes. Regenerate with
`python docs/make_overview_figure.py` (needs matplotlib only; exits 1 if any two labels overlap).*

Three arms: **LmProc** (`lmproc`, light microscopy), and the two electron-microscopy sub-arms of `emproc`,
**vEmProc** (`emproc.vem`, volume EM) and **SEmProc** (`emproc.sem`, 2D SEM). LmProc has its own pinned conda
environment; the two EM sub-arms share one. Run every command from the repository root. Full detail:
[lmproc/README.md](lmproc/README.md), [emproc/vem/README.md](emproc/vem/README.md),
[docs/emproc/sem/README.md](docs/emproc/sem/README.md).

## Quick start (synthetic data, offline)

One command checks that an installation converts and verifies, with no microscope data and no download. Name a new
or empty folder outside the repository; everything is written there.

```bat
conda activate emproc
python -m improc quickstart %USERPROFILE%\improc_quickstart_em
conda activate lmproc
python -m improc quickstart %USERPROFILE%\improc_quickstart_lm
```

- In the emproc environment it builds the synthetic SEM micrographs of the SEmProc unit tests (Zeiss SmartSEM and
  Hitachi SU look-alikes, a duplicate, a stack and files that are not micrographs) in `sem/source/`, runs
  `python -m emproc.sem --steps all` on them into `sem/work/` (console output in `sem/console.txt`) and checks
  `sem/work/` with `python -m improc verify`.
- In the lmproc environment it does the same, then also writes a synthetic OME-TIFF (2 time points, 3 z-slices,
  2 channels) to `lm/source/`, converts it with the LmProc conversion (read back with tifffile and with
  Bio-Formats), renders it into `lm/out/`, writes the run manifest and verifies it. This arm needs Java and the
  Bio-Formats jar of the lmproc environment.
- `--arm sem` or `--arm lm` runs one arm only. vEmProc is not part of the quick start.
- The last line reads `quickstart: ... OK` when every arm that ran converted its inputs and every file verified.
  Exit codes: `0` converted and verified; `1` a conversion, a read-back or the verification failed; `2` the folder
  exists and is not empty or lies inside the code folder (the repository, or the folder of an installation), no
  arm can run in the active environment, or Java could not be started.
- The builders of the synthetic inputs are part of the package (`emproc.sem.synthetic`,
  `improc.quickstart.synthetic_lm_source`), so the quick start runs from a clone and from an installed package
  alike. An installation made with pip has no Java and no Bio-Formats jar: there the quick start runs SEmProc and
  reports that LmProc was not run (exit code `0` when SEmProc converted and verified).

## Is there a newer release? (network, only when you ask)

ImProc never checks for updates by itself. To ask, in any ImProc environment:

```bat
python -m improc check-update
```

- It sends one HTTPS request to the public release list of the project
  (`https://api.github.com/repos/reillyperovich/ImProc/releases/latest`) and nothing else: not the installed
  version, not the install id, nothing about your data. It prints the installed version, the latest release and
  the address of that release's changelog.
- Exit codes: `0` up to date (or this installation is newer than the latest release); `1` a newer release exists;
  `2` the check could not be made (no connection, a timeout, an HTTP error such as the hourly request limit, or an
  answer that is not a release), with the reason printed.
- `--timeout S` sets how long to wait for the answer (default 10 seconds). No run, step or other command calls it;
  see [docs/PROVENANCE.md](docs/PROVENANCE.md), "Nothing leaves the machine unless you ask for it".

## Common to all arms

| Rule | What it means for you |
|---|---|
| Configuration lives outside the repository | Copy the arm's template to your own folder and fill in every `<placeholder>`. An unfilled placeholder, an unknown key or step name, or an output folder inside the repository stops the run before any step starts (exit code `2`). |
| Sources are read-only | Source folders are only read. Everything is written under the output folders you configure. |
| Sizes come from the data | Pixel and voxel sizes are read from each file's metadata, never assumed (SEmProc never infers pixel size from magnification). |
| Exit codes | `0` everything requested succeeded and was verified; `1` at least one item (series, step or micrograph) failed or could not be verified, the rest still ran (except after a `catalog` that could not finish), or a run manifest could not be written; `2` command line or configuration refused, nothing started. Exceptions known in this release: [KNOWN_ISSUES.md](KNOWN_ISSUES.md). |
| Run manifest | Every run, `lmproc.qc` steps included, writes `improc_manifest.json` into each output folder: every file it created or changed, with its SHA-256 and its class (`data` or `run-record`). Check a folder later, or after copying it, with `python -m improc verify <folder>` (exit code `0` all data files as written, `1` a file differs or is missing, or a step of vEmProc or SEmProc did not end well, `2` no readable manifest, or one that lists no file). See [docs/PROVENANCE.md](docs/PROVENANCE.md). |
| Same input, same bytes, on request | By default the record embedded in every PNG, OME-TIFF and PDF names its run (run identifier, start time), so a file found on its own says which run wrote it. Add `--identical-bytes` to the command line, or set `IMPROC_IDENTICAL_BYTES=1` (worker processes inherit it), and two runs of one version on the same source with the same settings write the same bytes into every file of class `data`, whatever the thread count; the run identifier and start time then stay in the manifest only. Every command line takes the option; a value of the variable other than `1`, `0` or empty is refused with exit code `2`. Run logs, conversion times and other run records differ by design and are named in the manifest. See [docs/PROVENANCE.md](docs/PROVENANCE.md), "Two runs, the same bytes". |
| Tests need no microscope data | The tests generate synthetic inputs and run offline. |
| Short paths on Windows | With Windows long paths disabled (the default), keep the conda installation and the clone on a short path such as `C:\ImProc`; `conda env create` fails when extracted package paths exceed 260 characters. |
| Safe-path Python | If `PYTHONSAFEPATH` is set (or Python runs with `-P`), `python -m lmproc` / `python -m emproc.vem` cannot find the package. Set `PYTHONPATH` to the repository root: `$env:PYTHONPATH = (Get-Location).Path` (PowerShell) or `set PYTHONPATH=%CD%` (cmd). |

## LmProc: light microscopy (`python -m lmproc`)

Reads Evident cellSens `.vsi`/`.ets`, Leica LAS X `.lif`, `.oif`/`.oib`, `.oir`, `.czi`, `.nd2`, `.lsm` and `.ims`; files of other formats are not converted.

```bat
:: 1. once per machine: environment and tests (the Bio-Formats tests use the Java of the environment)
::    (the third line fetches Bio-Formats once and checks it: docs/INSTALL.md, "Bio-Formats: one command")
conda env create -f environment-lmproc.yml
conda activate lmproc
python -m lmproc.tools.get_bioformats
python -m unittest discover -s tests/lmproc

:: 2. configure: copy config/lmproc/pipeline.example.yaml outside the repository; fill in
::    sources, output_root, work_dir, config_dir and timezone (an IANA time-zone name)

:: 3. catalogue, then confirm the proposed names in <config_dir>/sessions.csv and run catalog again
python -m lmproc --config <your pipeline.yaml> --steps catalog

:: 4. convert, render, analyse, report; then check the run
python -m lmproc --config <your pipeline.yaml> --steps convert,render,analyse,report
python -m lmproc.tools.qa_full_run --config <your pipeline.yaml>

:: 5. later, or after copying: check the outputs against the run's manifests
python -m improc verify <output_root>
```

- `organism_confirmed` in `sessions.csv`: the two-letter organism code of the output folder name, first letter a
  capital (a code of `naming.organisms`, `Xx` for none or unknown, `Mx` for more than one); see
  [lmproc/README.md](lmproc/README.md), "Run", step 2.
- `output_root`, `work_dir`, `config_dir` and `analysis.output_root` must lie outside the repository and outside
  every source folder; the command line refuses them otherwise (exit code 2) and nothing runs.
- Trial and partial runs: `--limit N`, `--match "<regex>"`, `--match-base "<regex>"`. Redo finished series with `--force`.
  `qa_full_run` takes the same three options: give it those of the run to check only the series the run selected.
  Without them it checks every series the catalogue has to convert, counts those the run did not select as not ok
  (named as not run: no conversion record) and ends with exit code 1.
- `python -m improc verify <output_root>` checks every manifest below `output_root`, so it also covers `work_dir`
  when `work_dir` lies inside it, as in the template (`<output-root>/_pipeline`). Give it a `work_dir` or an
  `analysis.output_root` that lies elsewhere as well.
- Results: `<work_dir>/run.log` and `<work_dir>/reports/`; failed series are listed in `conversion_log.csv` and
  `analysis_skipped.csv`.
- Check an OME-TIFF that another converter wrote (or an earlier conversion) against one series of its vendor
  source; the file is only read, and the record and table go to `--out`, outside the repository and outside the
  folder of the source:
  ```bat
  python -m lmproc verify --source <vendor file> --series <n> --ome-tiff <file to check> --out <folder>
  ```
  Exit code 0 verified; 1 not verified (`<name>.verify.csv` lists every check, failures as `FAIL`); 2 wrong input,
  a refused layout or a refused output folder, nothing verified. Method and the list of differences that pass:
  [docs/lmproc/WORKFLOW.md](docs/lmproc/WORKFLOW.md), section 3.8.
- Quality control on a processed archive: `python -m lmproc.qc --list-steps`, then `python -m lmproc.qc <step> --help`
  (template `config/lmproc/qc/qc.example.yaml`; input tables in [docs/lmproc/qc/INPUT_SCHEMA.md](docs/lmproc/qc/INPUT_SCHEMA.md)).
  Each step writes a run manifest into the folders it writes into.

## EM environment (vEmProc and SEmProc)

```bat
conda env create -f environment-emproc.yml
conda activate emproc
python -m emproc --arms
python -m unittest discover -s tests/emproc -t .
```

## vEmProc: volume EM (`python -m emproc.vem`)

Reads MRC volumes with the depth-resampling sidecar, Dragonfly `.ORSSession` files, Dragonfly exports and STL meshes.

```bat
:: configure: copy config/emproc/vem/pipeline.example.yaml outside the repository; fill in your paths and work_dir
python -m emproc.vem --list-steps
python -m emproc.vem --config <your pipeline.yaml> --steps inventory,mrc,session-index
python -m emproc.vem --config <your pipeline.yaml> --steps all
```

- With `--steps all`, a step whose configuration section is absent is skipped with a message; a step named in
  `--steps` without its section is refused (exit code `2`).
- Results: `<work_dir>/<step name with underscores>/`; file names in [docs/emproc/vem/WORKFLOW.md](docs/emproc/vem/WORKFLOW.md), section 4.
- `python -m emproc` is a deprecated alias of `python -m emproc.vem`.
- Dragonfly export macro (runs inside Dragonfly only): [macros/emproc/README.md](macros/emproc/README.md).
- Exit code 1 also when a check compared nothing (`export-compare` without an export, or with objects the macro
  failed to export, prints `NOT VERIFIED`) and when no step ran.
- Memory: a session whose label images have about 0.66 billion voxels needed about 14.3 GiB up to 1.4.2, and needs less since 1.5; 16 GB of RAM is the
  practical minimum.

## SEmProc: 2D SEM micrographs (`python -m emproc.sem`)

Reads Zeiss SmartSEM TIFFs (tag 34118) and Hitachi SU images with their `[SemImageFile]` sidecars.

```bat
:: configure: copy config/emproc/sem/pipeline.example.yaml outside the repository; replace <data-root> and <work-dir>
python -m emproc.sem --list-steps
python -m emproc.sem --config <your pipeline.yaml> --steps all
python -m emproc.sem --config <your pipeline.yaml> --steps catalog,convert
```

- Steps always run in the order catalog -> convert -> render -> analyse -> report.
- Results: `<work_dir>/{catalog,convert,render,analyse,report}/`; an `errors.csv` for each step but `report`; `report/summary.md` and
  `report/METHODS_sem.md`. Details in [docs/emproc/sem/WORKFLOW.md](docs/emproc/sem/WORKFLOW.md).

## Before every pull request

```bat
python -m unittest discover -s tests/lmproc
python -m unittest discover -s tests/emproc -t .
python -m unittest discover -s tests/improc -t .
python -m unittest discover -s tests/tools -t .
```

The tests of LmProc take more than half an hour in this way. `python tools/run_tests.py tests/lmproc` runs the same tests with up to four
test files at a time, and ends with exit code 1 when a test failed or did not run.

The `tests` workflow (`.github/workflows/tests.yml`) runs these in each arm's pinned environment on Windows, Linux and macOS for every
pull request, those of the arms with `tools/run_tests.py`. It reports the number of tests run as an annotation and fails if none ran, whatever exit
code Python gives.

Maintainers also run the private-reference check, `python tools/check_private_refs.py --denylist <file kept outside
this repository>`, before merging. Its term list is private, so it is not part of the public workflow and contributors
cannot run it.

Credit: Reilly Perovich (https://orcid.org/0009-0002-2767-9060).
