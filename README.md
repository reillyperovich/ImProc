# ImProc

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.24947971.svg)](https://doi.org/10.5281/zenodo.24947971)

ImProc is a toolkit for checked, repeatable processing of light- and electron-microscopy files. It reads the
files that microscope vendors' software writes, converts them losslessly to open formats (OME-TIFF), renders
images with scale bars calibrated from the file's own metadata, measures what can be measured without
assumptions, and writes tables that record what was done and a draft of the methods paragraph, for you to check
and complete. Every step is a named command; configuration lives outside the repository; sources are only ever
read, never written over.

![ImProc overview: instruments and files, named steps of each arm, outputs](https://raw.githubusercontent.com/reillyperovich/ImProc/v1.5.0.dev0/docs/figures/improc_overview.png)

## The three arms

| Arm | Covers | State in this release |
|---|---|---|
| [`lmproc/`](https://github.com/reillyperovich/ImProc/blob/v1.5.0.dev0/lmproc/README.md) **LmProc** | light microscopy: vendor-format reading and verified conversion to OME-TIFF, channel handling, projections, calibrated scale bars, intensity, spectral and FLIM analysis, reports; `lmproc.qc`: treatment flags against reference images, lifetime flags, duplicate scan, blinded review sets, averaged analyses; `python -m lmproc` | five pipeline steps, five tools and 14 QC steps; 2,422 unit tests on synthetic data ([handover](https://github.com/reillyperovich/ImProc/blob/v1.5.0.dev0/docs/lmproc/HANDOVER.md)) |
| [`emproc/`](https://github.com/reillyperovich/ImProc/blob/v1.5.0.dev0/emproc/README.md) | electron microscopy, in two sub-arms (`python -m emproc --arms` lists them) | |
| &nbsp;&nbsp;[`emproc/vem/`](https://github.com/reillyperovich/ImProc/blob/v1.5.0.dev0/emproc/vem/README.md) **vEmProc** | volume electron microscopy (FIB-SEM): stack and MRC handling, Dragonfly session reading, morphometrics; `python -m emproc.vem` | readers and ten checked steps; 356 unit tests on synthetic data; reader voxel-identical to Dragonfly 2027.1 on a real session; registration, denoising, segmentation and evaluation steps are planned, not built ([handover](https://github.com/reillyperovich/ImProc/blob/v1.5.0.dev0/docs/emproc/vem/HANDOVER.md)) |
| &nbsp;&nbsp;[`emproc/sem/`](https://github.com/reillyperovich/ImProc/blob/v1.5.0.dev0/docs/emproc/sem/README.md) **SEmProc** | two-dimensional scanning electron microscopy: Zeiss SmartSEM and Hitachi SU micrographs to lossless OME-TIFF with pixel size and every vendor key, burned-in data-bar detection, PNGs with scale bars from metadata, image-quality measures, generated methods text; `python -m emproc.sem` | five checked steps; 315 unit tests on synthetic data; validated on real micrographs of both vendor families ([handover](https://github.com/reillyperovich/ImProc/blob/v1.5.0.dev0/docs/emproc/sem/HANDOVER.md)) |

Which instruments, software and file formats the readers expect: [docs/INSTRUMENTS.md](https://github.com/reillyperovich/ImProc/blob/v1.5.0.dev0/docs/INSTRUMENTS.md).

The FLIM lifetimes LmProc fits are screening estimates: the instrument response is modelled, not measured, and every
fit carries a quality flag ([docs/lmproc/FLIM_METHODS.md](https://github.com/reillyperovich/ImProc/blob/v1.5.0.dev0/docs/lmproc/FLIM_METHODS.md)).

## What every arm guarantees

- Source folders are opened read-only; every output goes to folders you configure, and the pipeline commands, the
  quality-control steps and the lmproc tools refuse an output folder inside the repository.
- Pixel and voxel sizes come from each file's metadata and are never assumed. LmProc compares the pixel
  size that Bio-Formats gives with a second reading of every `.lif`, `.czi`, `.nd2`, `.lsm`, `.oif`, `.oib`, `.oir`, `.ims` and `.vsi` image. By default a
  conversion whose two values differ is not verified, and an image for which the file gives no second value is named (`NOT COMPARED` in the tables and in its PNGs).
- Conversions are lossless and checked by reading the written file back with two readers; for Leica `.lif`,
  Nikon `.nd2`, Imaris `.ims`, Zeiss `.czi` and `.lsm` and Olympus `.oib`, `.oif`, `.oir` and `.vsi` sources, a second reader that
  shares no code with Bio-Formats must also give every source plane unchanged (for a `.czi` with JPEG or JPEG XR and a `.vsi` with JPEG
  both use the same codec library); an image that it cannot compare is converted, and a `WARNING` names it. For such an image the check
  compares with Bio-Formats' own decoding of the source only, and the record says so. Faults
  of Bio-Formats itself are outside ImProc's control; those known for the pinned version and still open are entries 27, 91, 92, 95 to 97, 103, 159, 160, 339 and 436 of
  [KNOWN_ISSUES.md](https://github.com/reillyperovich/ImProc/blob/v1.5.0.dev0/KNOWN_ISSUES.md), and `convert` refuses or reports
  entries 27, 91, 92, 95 and 96. At the names with `GST` of entry 97 `catalog` stops. No check finds the missing metadata of entry 103.
- A configuration with an unfilled `<placeholder>` in a section that the run uses, an unknown key or an unknown step name is refused before
  anything starts.
- Exit codes: `0` everything requested succeeded and was verified; `1` at least one item failed or could not be
  verified (the rest still ran, except after a `catalog` that could not finish); `2` command line or configuration refused, nothing started. Two cases end with `0` and a
  `WARNING`, because the file cannot tell whether it is whole: a file that ends in zeros (such as a `.lif` or `.lsm` whose copy was
  broken off; whole files can end so, too) and an `.nd2` that was never closed. Their last images can be black: look at the files that the
  last lines of `convert` name (`convert.on_suspect_source: refuse` leaves them out, with exit code `1`). Most damage in the middle of a file, and a
  few kinds of files that were cut short, are not found
  ([section 3.2 of the LmProc workflow](https://github.com/reillyperovich/ImProc/blob/v1.5.0.dev0/docs/lmproc/WORKFLOW.md#32-convert-lmprocconvertpy-verifypy-bfpy-csmippy)). The other exceptions known today are listed in [KNOWN_ISSUES.md](https://github.com/reillyperovich/ImProc/blob/v1.5.0.dev0/KNOWN_ISSUES.md).
- The tests generate their own synthetic inputs and run offline; no microscope data are needed.
- Every run of `python -m lmproc`, `python -m lmproc.qc`, `python -m emproc.vem` and `python -m emproc.sem` writes
  `improc_manifest.json`, listing each output file with its SHA-256 alongside the tool version and a hash of the
  settings used, so a figure or table can be traced back to the run that produced it as long as it is the file that ImProc
  wrote: a program that crops, saves or converts it drops the record, so keep the original beside an edited figure (of the
  lmproc tools, only `qa_full_run` writes a manifest); `python -m improc verify <folder>` checks a folder against it later. The record embedded in every PNG,
  OME-TIFF and PDF names the run that wrote it (run identifier and start time). With `--identical-bytes` (or
  `IMPROC_IDENTICAL_BYTES=1`), two runs of one version on the same input with the same settings write the same
  bytes into every data file instead. Pixel data and table values are never altered: see [docs/PROVENANCE.md](https://github.com/reillyperovich/ImProc/blob/v1.5.0.dev0/docs/PROVENANCE.md) for every field recorded, and for
  how to inspect or switch it off. ImProc has no telemetry and no automatic update check, and the provenance
  record is never sent anywhere. Three commands use the network, and only when asked:
  `python -m lmproc.tools.get_bioformats` fetches Bio-Formats from GitHub, once per environment (with `--from-file` or `--check` it
  makes no connection), `python -m lmproc.qc references --online` sends DOIs to Crossref (and, with `--refresh-open-sources`, article
  identifiers to Europe PMC) to re-verify the literature tables, and `python -m improc check-update` asks the
  project's public release list whether a newer release exists. Every other command makes no network connection.

## Systems and versions tested

Continuous integration runs the unit tests of every arm, of the provenance package and of the repository tools on
each pull request and on each change of `main` and `staging`, on runners hosted by GitHub, each arm in its pinned
environment with Python 3.12.16:

| System | Runner image when this was written (2026-12-27) | What runs there |
|---|---|---|
| Linux, x86-64 | Ubuntu 26.04.1 LTS (`ubuntu-latest`, image `ubuntu-26.04`, version 20261214.36.1) | the unit tests; the timed installation and quick start |
| Windows, x86-64 | Windows Server 2025 (`windows-latest`, image `windows-2025-vs2026`, version 20261213.340.1) | the unit tests; the timed installation and quick start; the installation of the wheel into a new virtual environment and its check |
| macOS, Apple silicon (since 1.4.1) | macOS 26 (`macos-latest`, image `macos-26-arm64`, version 20261215.0569.1) | the unit tests; the timed installation and quick start |

`ubuntu-latest`, `windows-latest` and `macos-latest` move to newer images over time; the log of each run names the image it used.
The lock files are for Windows (64-bit) and for Linux (x86-64, Ubuntu 24.04). On macOS only these tests have run, with
small files that the tests make: no real recording was converted there, there is no lock file for it, and Macs with an Intel processor
are not tested. On Apple silicon a `.czi` that is stored with JPEG XR is not converted (known issue 235). Only Python 3.12 is tested.

Readers and vendor software: vendor files are decoded by Bio-Formats 9.0.0 with Java 17.0.18 (LmProc; Leica `.lif`,
Nikon `.nd2`, Imaris `.ims`, Zeiss `.czi` and `.lsm`, and Olympus `.oib`, `.oif`, `.oir` and `.vsi` files are decoded a second time, by
`liffile`, `nd2`, `h5py`, `czifile`, `tifffile`, `oiffile`, `imagecodecs` and, for `.oir` and `.vsi`, by ImProc's own code); SEmProc reads Zeiss SmartSEM and Hitachi
SU micrographs itself, and vEmProc reads Dragonfly sessions itself. The instrument models and software versions
whose files were read are listed in
[docs/INSTRUMENTS.md](https://github.com/reillyperovich/ImProc/blob/v1.5.0.dev0/docs/INSTRUMENTS.md) and in each arm's handover. Besides the runners above, the release candidates of 1.3.0 were
run on public vendor files on 64-bit Windows workstations, on Linux (Ubuntu 26.04 under WSL 2) and on a Linux cluster
with Slurm, and those of 1.3.1 and 1.4.0 on a 64-bit Windows workstation and on Linux.

## Dependencies

Each arm has its own conda environment, which pins every package that the arm, its tests and its tools import, at
an exact version: [environment-lmproc.yml](https://github.com/reillyperovich/ImProc/blob/v1.5.0.dev0/environment-lmproc.yml) and
[environment-emproc.yml](https://github.com/reillyperovich/ImProc/blob/v1.5.0.dev0/environment-emproc.yml). The packages marked pip come from PyPI into the same conda
environment; all others come from conda-forge. Bio-Formats is not a package of the environment: no conda channel and no
Python package holds the release that LmProc uses, so one command, `python -m lmproc.tools.get_bioformats`, fetches the
file `bioformats_package.jar` of Bio-Formats 9.0.0 from its release page, checks its size and SHA-256 and puts it into the
environment.

| Package | lmproc environment | emproc environment |
|---|---|---|
| `python` | 3.12.16 | 3.12.16 |
| `openjdk` | 17.0.18 | — |
| `jpype1` | 1.7.1 | — |
| `numpy` | 2.4.6 | 2.4.6 |
| `pandas` | 3.1.0 | 3.1.1 |
| `tifffile` | 2026.12.12 | 2026.3.3 |
| `imagecodecs` | 2026.11.11 | — |
| `pillow` | 13.0.0 | 13.0.0 |
| `pyyaml` | 6.0.3 | 6.0.3 |
| `matplotlib` | 3.11.2 | — |
| `requests` | 2.34.2 | — |
| `liffile` | 2026.12.12 (pip) | — |
| `nd2` | 0.12.1 (pip) | — |
| `h5py` | 3.16.0 (pip) | — |
| `hdf5plugin` | 7.1.0 (pip) | — |
| `czifile` | 2026.12.12 (pip) | — |
| `oiffile` | 2026.10.15 (pip) | — |
| `oirfile` | 2026.12.16 (pip) | — |
| `zarr` | 3.1.6 (pip) | — |
| `tzdata` | 2026.6 (pip) | — |
| `scipy` | 1.17.1 (pip) | 1.17.1 |
| `phasorpy` | 0.7 (pip) | — |
| `scikit-image` | 0.26.0 (pip) | 0.25.2 |
| `xarray` | 2026.9.0 (pip) | — |
| `scikit-learn` | 1.9.1 (pip) | — |
| `pypdf` | 7.1.0 (pip) | — |
| `zstandard` | — | 0.25.0 |
| `matplotlib-base` | — | 3.11.2 |

Every package and build of each environment is recorded in its lock file, whose first lines say when it was made and what was run in it:
[environment-lmproc.lock.txt](https://github.com/reillyperovich/ImProc/blob/v1.5.0.dev0/environment-lmproc.lock.txt) and [environment-emproc.lock.txt](https://github.com/reillyperovich/ImProc/blob/v1.5.0.dev0/environment-emproc.lock.txt)
(Windows, 64-bit), [environment-lmproc.linux-64.lock.txt](https://github.com/reillyperovich/ImProc/blob/v1.5.0.dev0/environment-lmproc.linux-64.lock.txt) and
[environment-emproc.linux-64.lock.txt](https://github.com/reillyperovich/ImProc/blob/v1.5.0.dev0/environment-emproc.linux-64.lock.txt) (Linux, x86-64). The environment files
pin the direct dependencies only, so an environment created later can get newer indirect packages than a lock file
records; [docs/INSTALL.md](https://github.com/reillyperovich/ImProc/blob/v1.5.0.dev0/docs/INSTALL.md) says how to reproduce a locked environment exactly. A pip installation
declares lower bounds instead of exact versions, and a zarr below 3.5 (`pyproject.toml`); it is not the tested route. A test
(`tests/tools/test_readme_reviewer_sections.py`) keeps this table equal to the environment files and checks that
each lock file holds the pinned versions.

## Installing

On a package index the distribution is named **`improc-microscopy`**; `pip install improc` installs an unrelated
project. ImProc can be installed in three ways, which give the same packages and configuration templates
(`python -m improc templates --list`) and differ in what else they install:

| Route | Package versions | Java and Bio-Formats (LmProc needs them to read vendor files) | Available |
|---|---|---|---|
| pip, from PyPI | lower bounds, and zarr below 3.5 (`pyproject.toml`) | not included | yes, version 1.4.2 |
| conda, from a clone of this repository, with the pinned environment of each arm | exact, as tested | Java included; Bio-Formats by one command, checked | yes; the route this release was tested with |
| conda, from conda-forge | lower bounds, and zarr below 3.5 | not included | not yet: submitted, under review |

Every route and how to check an installation, in full: [docs/INSTALL.md](https://github.com/reillyperovich/ImProc/blob/v1.5.0.dev0/docs/INSTALL.md).

### From PyPI, with pip

Requires Python 3.12 or newer (only 3.12 is tested). In a new virtual environment or conda environment, this
installs the newest release with every optional dependency:

```bat
python -m pip install "improc-microscopy[all]"
```

To install exactly this release, name its version:

```bat
python -m pip install "improc-microscopy[all]==1.4.2"
```

Replace `[all]` with the extras you need (`bioformats`, `flim`, `qc`, `em`), or leave it out for the core only;
what each extra adds is listed in [docs/INSTALL.md](https://github.com/reillyperovich/ImProc/blob/v1.5.0.dev0/docs/INSTALL.md#extras). The installation also gives the commands
`lmproc`, `vemproc` and `semproc`, the same as `python -m lmproc`, `python -m emproc.vem` and
`python -m emproc.sem`.

A pip installation is enough for SEmProc, vEmProc and `python -m lmproc.qc`. Pip cannot install the Java runtime
and the Bio-Formats jar that LmProc needs to read vendor files; in a conda environment, these two lines add both:

```bat
conda install -c conda-forge openjdk=17
python -m lmproc.tools.get_bioformats
```

Other ways to provide them, and the limits of a pip installation:
[docs/INSTALL.md](https://github.com/reillyperovich/ImProc/blob/v1.5.0.dev0/docs/INSTALL.md#java-and-bio-formats-for-a-pip-installation).

### From a clone, with the pinned conda environments (tested)

Requires git and conda (Miniforge, Mambaforge or Anaconda). This is the route for converting vendor files with
LmProc and for reproducing a run exactly; each environment brings every package at the tested version, and the
lmproc environment also brings Java. The last line fetches Bio-Formats, once for each environment:

```bat
git clone --branch v1.4.2 --depth 1 https://github.com/reillyperovich/ImProc.git
cd ImProc
conda env create -f environment-lmproc.yml
conda env create -f environment-emproc.yml
conda activate lmproc
python -m lmproc.tools.get_bioformats
```

The commands then run from the repository root as `python -m ...` (see "Running on your own files" below). In the
activated environment, `python -m pip install --no-deps -e .` also registers the commands `lmproc`, `vemproc` and
`semproc` without changing any conda package. On Windows with long paths disabled (the default), keep conda and the
clone on a short path: package extraction under deep folders exceeds the 260-character path limit and
`conda env create` fails. How to reproduce a locked environment exactly:
[docs/INSTALL.md](https://github.com/reillyperovich/ImProc/blob/v1.5.0.dev0/docs/INSTALL.md).

How long an installation takes, measured on the continuous-integration runners (workflow
[install time](https://github.com/reillyperovich/ImProc/blob/v1.5.0.dev0/.github/workflows/install-time.yml): micromamba downloads and creates the environment from the
environment file, without any cache, as on a computer that installs ImProc for the first time, and for lmproc fetches
Bio-Formats; one run on 2026-12-25, so a sample and not a guarantee, since download speed varies):

| Environment | Linux (Ubuntu 26.04.1) | Windows (Windows Server 2025) |
|---|---|---|
| lmproc | 48 s | 107 s |
| emproc | 19 s | 62 s |

Not counted: downloading the code (`git clone`) and installing conda or micromamba itself.

### From conda-forge (not yet available)

A conda-forge package of `improc-microscopy` has been submitted and is under review. It is not available yet, and
this section will give the command once it is. As submitted, it installs the same core packages as
`pip install improc-microscopy`, without Java and Bio-Formats. Until then, use one of the two routes above.

### Checking an installation

The quick start below checks any installation without microscope data. After a pip installation without Java and
Bio-Formats, it runs the SEmProc part and says why the LmProc part was not run. A fuller check of a pip
installation, `tools/check_install.py`, is described in
[docs/INSTALL.md](https://github.com/reillyperovich/ImProc/blob/v1.5.0.dev0/docs/INSTALL.md#check-the-installation).

Upgrading from 1.4.0 or earlier: some runs that worked with the earlier version now give another result, another exit
code or other output names. Each such change, what you see and what to do, is listed in [docs/UPGRADING.md](https://github.com/reillyperovich/ImProc/blob/v1.5.0.dev0/docs/UPGRADING.md).

## A demonstration: the quick start

To see ImProc work, and to check an installation, without microscope data or a download, run the quick start in
the arm's environment, from a clone or an installed package, naming a new folder outside the code folder:

```bat
python -m improc quickstart <new folder>
```

It builds the synthetic inputs of the unit tests in that folder, converts them, and verifies the outputs against
their run manifest (SEmProc in the emproc environment; SEmProc and LmProc in the lmproc environment). In the
lmproc environment it prints these lines and ends with exit code 0 (the emproc environment prints only the lines of
SEmProc, after one line that says why the LmProc part was not run):

```text
[sem] python -m emproc.sem --config pipeline.yaml --steps all   (synthetic SEM tree in sem/source)
[sem]   --- step report: ok; elapsed 0.0 s
[sem]   summary: catalog ok, convert ok, render ok, analyse ok, report ok
[sem] python -m improc verify sem/work
manifest improc_manifest.json: 49 files (48 data, 1 run-record)
verify: 1 manifest(s), 49 files; 0 data file(s) changed, 0 missing; 0 run-record file(s) changed (not counted): OK
[lm] convert and render a synthetic OME-TIFF (2 time points, 3 z-slices, 2 channels)
[lm]   convert: ok; planes identical on read-back: tifffile 12/12, Bio-Formats 12/12
[lm]   render: 10 PNG files
[lm] python -m improc verify lm/out
manifest improc_manifest.json: 14 files (13 data, 1 run-record)
verify: 1 manifest(s), 14 files; 0 data file(s) changed, 0 missing; 0 run-record file(s) changed (not counted): OK
quickstart sem: run exit code 0, verify exit code 0
quickstart lm: run exit code 0, verify exit code 0
quickstart: sem, lm in <new folder>: OK
Next: copy a configuration template with `python -m improc templates --list`, and see RUNNING.md.
```

Time it took on the continuous-integration runners (the same run as the installation times above):

| Environment | Linux (Ubuntu 26.04.1) | Windows (Windows Server 2025) |
|---|---|---|
| lmproc (SEmProc and LmProc) | 1.6 s | 3.6 s |
| emproc (SEmProc) | 1.2 s | 1.7 s |

What it wrote and how to read it: [RUNNING.md](https://github.com/reillyperovich/ImProc/blob/v1.5.0.dev0/RUNNING.md), "Quick start".

## Running on your own files

Each arm has a configuration template, under `config/` in a clone and inside the installed package
(`python -m improc templates --list` lists them, and `python -m improc templates <name> --out <folder>` copies one).
Copy it to a folder outside the code folder, fill in every `<placeholder>` (the folders of your files, an output
folder, and for LmProc the time zone of the site), then run the arm's named steps, from the repository root in a
clone or from any folder after a pip installation (where `lmproc`, `vemproc` and `semproc` also work in place of
`python -m lmproc`, `python -m emproc.vem` and `python -m emproc.sem`):

```bat
python -m lmproc     --config <your pipeline.yaml> --steps catalog,convert,render,analyse,report
python -m lmproc.qc  --list-steps
python -m emproc.vem --config <your pipeline.yaml> --steps all
python -m emproc.sem --config <your pipeline.yaml> --steps all
```

LmProc converts one source file at a time. With `--jobs N` its step `convert` works on up to N source files at a time,
each in a process of its own with its own Java virtual machine, and writes the same outputs. Measured times, the memory
that each job needs and the limits are in section 3.2 of
[docs/lmproc/WORKFLOW.md](https://github.com/reillyperovich/ImProc/blob/v1.5.0.dev0/docs/lmproc/WORKFLOW.md). A later run
converts only what is missing or no longer has the SHA-256 that was recorded for it.

An OME-TIFF that already exists, written by any converter, can be checked against its vendor source with the
same comparison that `convert` runs on its own output: every plane by SHA-256, the plane count, data type and
sizes, channel names, pixel sizes and the other facts of the OME-XML, read back with two readers. Differences
that do not change the image (compression, tiling and the like) are reported by class; the file is only read.
The exit code is 0 when the file is verified, 1 when it is not, and 2 when nothing could be compared (an incomplete source file, for example):

```bat
python -m lmproc verify --source <vendor file> --series <n> --ome-tiff <file to check> --out <folder>
```

Step-by-step instructions for each arm, the test commands and the output folders: [RUNNING.md](https://github.com/reillyperovich/ImProc/blob/v1.5.0.dev0/RUNNING.md).
Tests, from the repository root of a clone (they are not installed with the package), each arm in its own
environment: `python -m unittest discover -s tests/lmproc` (lmproc environment),
`python -m unittest discover -s tests/emproc -t .` (emproc environment), and in either environment
`python -m unittest discover -s tests/improc -t .` and `python -m unittest discover -s tests/tools -t .`.
A single `discover -s tests` does not collect `tests/lmproc`, which is not a package.

## Rules for contributions

This repository is **generic**. It holds no study-specific names, sample descriptions, data paths, raw file names,
results or references to any particular research project, and names no institution, facility, laboratory or
research group. Vendor and instrument names are used where the code depends on them. Examples and tests use
synthetic data or openly published data with a citation. Site-specific values (paths, time zone, accounts) are
configuration templates with placeholders. Changes arrive by pull request, with the tests passing.
House rules for automated coding agents working in this repository: [agents/README.md](https://github.com/reillyperovich/ImProc/blob/v1.5.0.dev0/agents/README.md).

## Layout

```
.
├── README.md, RUNNING.md, CHANGELOG.md, KNOWN_ISSUES.md, CITATION.cff, LICENSE, NOTICE, THIRD_PARTY_NOTICES.md
├── pyproject.toml          the Python distribution `improc-microscopy` (the package on PyPI)
├── docs/INSTALL.md         every way to install, and how to check an installation
├── docs/INSTRUMENTS.md     instruments, vendor software and file formats the readers expect
├── docs/figures/           overview figure (drawn by docs/make_overview_figure.py)
├── docs/PROVENANCE.md      what every run records, and how to inspect or switch it off
├── docs/UPGRADING.md       changes since 1.1.0 that alter a run's result, exit code or output names, and what to do
├── improc/                 the run manifest and provenance record shared by all arms
├── lmproc/                 light-microscopy arm: the Python package (steps, command line), lmproc.qc, lmproc.tools
├── config/lmproc/          configuration templates and analysis/FLIM/QC parameter blocks (placeholders only)
├── docs/lmproc/            workflow, analysis and FLIM methods, QC input schema and methods, handover, workflow figure
├── tests/lmproc/           unit tests on synthetic inputs (core and qc)
├── emproc/                 electron-microscopy package: version, `python -m emproc --arms` and the old alias
│   ├── vem/                vEmProc, volume EM (readers, steps, command line `python -m emproc.vem`)
│   └── sem/                SEmProc, 2D SEM micrographs (readers, steps, command line `python -m emproc.sem`)
├── config/emproc/vem/      vEmProc configuration template (placeholders only)
├── config/emproc/sem/      SEmProc configuration template (placeholders only)
├── docs/emproc/vem/        vEmProc workflow, session file format, denoising protocol, handover, workflow figure
├── docs/emproc/sem/        SEmProc workflow, data-bar rules, handover, workflow figure
├── macros/emproc/          export macro to run inside Dragonfly (used by vEmProc)
├── tests/emproc/           tests of `python -m emproc`; tests/emproc/vem/ and tests/emproc/sem/: tests and synthetic inputs of each sub-arm
├── tests/improc/           tests of the provenance record and the run manifest
├── tools/, tests/tools/    repository checks (term scan before a pull request), the comparisons of two Bio-Formats releases and of an environment with its lock file, and their tests
├── paper/                  scripts and results of the evaluation on public vendor files (manuscript); not imported by the packages
├── agents/                 house rules for automated coding agents
├── .github/workflows/      continuous integration, the installation-time measurement and publishing to PyPI
├── environment-lmproc.yml  pinned environment of the lmproc arm; lock files environment-lmproc.lock.txt (Windows)
│                           and environment-lmproc.linux-64.lock.txt (Linux)
└── environment-emproc.yml  pinned environment of emproc; lock files environment-emproc.lock.txt (Windows)
                            and environment-emproc.linux-64.lock.txt (Linux)
```

## Licence

The code is licensed under the Apache License, Version 2.0; see [LICENSE](https://github.com/reillyperovich/ImProc/blob/v1.5.0.dev0/LICENSE). Material from other parties
keeps its own terms. Each release so far is archived on Zenodo under the identifier
[10.5281/zenodo.24947971](https://doi.org/10.5281/zenodo.24947971) (all versions; each version's own identifier is
listed under "How to cite").

## How to cite

If you use ImProc in published work, please cite the software, with the release you used. Machine-readable citation metadata are in
[CITATION.cff](https://github.com/reillyperovich/ImProc/blob/v1.5.0.dev0/CITATION.cff) (GitHub shows them as "Cite this repository"). For version 1.4.2:

> Perovich, R. J. (2026). *ImProc: checked, repeatable processing of light- and electron-microscopy image data*
> (Version 1.4.2) [Computer software]. Zenodo. https://doi.org/10.5281/zenodo.24947971

This DOI covers all versions of ImProc and always resolves to the latest release. Each release also has its own DOI
on Zenodo, listed on the record of the DOI above: version 1.4.1 is
[10.5281/zenodo.25694278](https://doi.org/10.5281/zenodo.25694278), version 1.4.0 is
[10.5281/zenodo.25667065](https://doi.org/10.5281/zenodo.25667065), version 1.3.1 is
[10.5281/zenodo.25583049](https://doi.org/10.5281/zenodo.25583049), version 1.3.0 is
[10.5281/zenodo.25541389](https://doi.org/10.5281/zenodo.25541389), version 1.2.0 is
[10.5281/zenodo.25260313](https://doi.org/10.5281/zenodo.25260313), version 1.1.0 is
[10.5281/zenodo.24957132](https://doi.org/10.5281/zenodo.24957132), version 1.0.1 is
[10.5281/zenodo.24954176](https://doi.org/10.5281/zenodo.24954176) and version 1.0.0 is
[10.5281/zenodo.24947972](https://doi.org/10.5281/zenodo.24947972). To record exactly which software you used, cite
the DOI of that version.

A preprint that describes ImProc is in preparation. Once it is public, please cite it as well as the software; its reference
will be added here and to [CITATION.cff](https://github.com/reillyperovich/ImProc/blob/v1.5.0.dev0/CITATION.cff).

If ImProc is the only analysis of your microscopy images, or the only way you made figures from them, please consider
inviting Reilly Perovich as a co-author on your paper or other output, in addition to citing ImProc.

These are requests, not conditions of the Apache License, Version 2.0 ([LICENSE](https://github.com/reillyperovich/ImProc/blob/v1.5.0.dev0/LICENSE), [NOTICE](https://github.com/reillyperovich/ImProc/blob/v1.5.0.dev0/NOTICE)).

Author: Reilly J. Perovich, ORCID [0009-0002-2767-9060](https://orcid.org/0009-0002-2767-9060),
GitHub [@reillyperovich](https://github.com/reillyperovich).
