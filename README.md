# ImProc

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.24947971.svg)](https://doi.org/10.5281/zenodo.24947971)
[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.24947972.svg)](https://doi.org/10.5281/zenodo.24947972)

ImProc is a toolkit for checked, repeatable processing of light- and electron-microscopy files. It reads the
files that microscope vendors' software writes, converts them losslessly to open formats (OME-TIFF), renders
images with scale bars calibrated from the file's own metadata, measures what can be measured without
assumptions, and writes tables and a generated methods paragraph that record exactly what was done. Every
step is a named command; configuration lives outside the repository; sources are only ever read.

![ImProc overview: instruments and files, named steps of each arm, outputs](https://raw.githubusercontent.com/reillyperovich/ImProc/v1.1.1/docs/figures/improc_overview.png)

## The three arms

| Arm | Covers | State in this release |
|---|---|---|
| [`lmproc/`](https://github.com/reillyperovich/ImProc/blob/v1.1.1/lmproc/README.md) **LmProc** | light microscopy: vendor-format reading and verified conversion to OME-TIFF, channel handling, projections, calibrated scale bars, intensity, spectral and FLIM analysis, reports; `lmproc.qc`: treatment flags against reference images, lifetime flags, duplicate scan, blinded review sets, averaged analyses; `python -m lmproc` | five pipeline steps, two tools and 14 QC steps; 267 unit tests on synthetic data ([handover](https://github.com/reillyperovich/ImProc/blob/v1.1.1/docs/lmproc/HANDOVER.md)) |
| [`emproc/`](https://github.com/reillyperovich/ImProc/blob/v1.1.1/emproc/README.md) | electron microscopy, in two sub-arms (`python -m emproc --arms` lists them) | |
| &nbsp;&nbsp;[`emproc/vem/`](https://github.com/reillyperovich/ImProc/blob/v1.1.1/emproc/vem/README.md) **vEmProc** | volume electron microscopy (FIB-SEM): stack and MRC handling, Dragonfly session reading, morphometrics; `python -m emproc.vem` | readers and ten checked steps; 143 unit tests on synthetic data; reader voxel-identical to Dragonfly 2027.1 on a real session; registration, denoising, segmentation and evaluation steps are planned, not built ([handover](https://github.com/reillyperovich/ImProc/blob/v1.1.1/docs/emproc/vem/HANDOVER.md)) |
| &nbsp;&nbsp;[`emproc/sem/`](https://github.com/reillyperovich/ImProc/blob/v1.1.1/docs/emproc/sem/README.md) **SEmProc** | two-dimensional scanning electron microscopy: Zeiss SmartSEM and Hitachi SU micrographs to lossless OME-TIFF with pixel size and every vendor key, burned-in data-bar detection, PNGs with scale bars from metadata, image-quality measures, generated methods text; `python -m emproc.sem` | five checked steps; 79 unit tests on synthetic data; validated on real micrographs of both vendor families ([handover](https://github.com/reillyperovich/ImProc/blob/v1.1.1/docs/emproc/sem/HANDOVER.md)) |

Which instruments, software and file formats the readers expect: [docs/INSTRUMENTS.md](https://github.com/reillyperovich/ImProc/blob/v1.1.1/docs/INSTRUMENTS.md).

## What every arm guarantees

- Source folders are opened read-only; every output goes to folders you configure, and the pipeline commands, the
  quality-control steps and the lmproc tools refuse an output folder inside the repository.
- Pixel and voxel sizes come from each file's metadata and are never assumed.
- Conversions are lossless and checked by reading the written file back.
- A configuration with an unfilled `<placeholder>`, an unknown key or an unknown step name is refused before
  anything starts.
- Exit codes: `0` everything requested succeeded and was verified; `1` at least one item failed or could not be
  verified (the rest still ran); `2` command line or configuration refused, nothing started. The cases known not
  to follow this rule yet are listed in [KNOWN_ISSUES.md](https://github.com/reillyperovich/ImProc/blob/v1.1.1/KNOWN_ISSUES.md).
- The tests generate their own synthetic inputs and run offline; no microscope data are needed.
- Every run of `python -m lmproc`, `python -m emproc.vem` and `python -m emproc.sem` writes `improc_manifest.json`,
  listing each output file with its SHA-256 alongside the tool version and the settings used, so a figure or
  table can be traced back to the run that produced it (`python -m lmproc.qc` and the lmproc tools do not write
  one yet). Pixel data and
  table values are never altered: see [docs/PROVENANCE.md](https://github.com/reillyperovich/ImProc/blob/v1.1.1/docs/PROVENANCE.md) for every field recorded, and for
  how to inspect or switch it off. ImProc has no telemetry and no update check, and the provenance record is
  never sent anywhere. One command uses the network, and only when asked: `python -m lmproc.qc references --online`
  sends DOIs to Crossref (and, with `--refresh-open-sources`, article identifiers to Europe PMC) to re-verify the
  literature tables. Every other command makes no network connection.

## Installing

ImProc is on PyPI as **`improc-microscopy`** (`pip install improc` installs an unrelated project). With every
optional dependency:

```bat
python -m pip install "improc-microscopy[all]"
```

A pip installation gives the library, the commands `lmproc`, `vemproc` and `semproc`, and the configuration
templates (`python -m improc templates --list`); LmProc then still needs a Java runtime and the Bio-Formats jar,
which pip cannot install. The pinned conda environments of a clone (`environment-lmproc.yml`,
`environment-emproc.yml`) bring both, and are the route the release was tested with. Both routes, the extras,
and how to check an installation: [docs/INSTALL.md](https://github.com/reillyperovich/ImProc/blob/v1.1.1/docs/INSTALL.md).

## Running

Each arm has a configuration template under `config/`. Copy it to a folder outside the repository, fill in every
`<placeholder>`, then run the arm's named steps from the repository root:

```bat
python -m lmproc     --config <your pipeline.yaml> --steps catalog,convert,render,analyse,report
python -m lmproc.qc  --list-steps
python -m emproc.vem --config <your pipeline.yaml> --steps all
python -m emproc.sem --config <your pipeline.yaml> --steps all
```

Step-by-step instructions for each arm, the test commands and the output folders: [RUNNING.md](https://github.com/reillyperovich/ImProc/blob/v1.1.1/RUNNING.md).
Tests, from the repository root, each arm in its own environment: `python -m unittest discover -s tests/lmproc`
(lmproc environment), `python -m unittest discover -s tests/emproc -t .` (emproc environment), and in either
environment `python -m unittest discover -s tests/improc -t .` and `python -m unittest discover -s tests/tools -t .`.
A single `discover -s tests` does not collect `tests/lmproc`, which is not a package.

## Rules for contributions

This repository is **generic**. It holds no study-specific names, sample descriptions, data paths, raw file names,
results or references to any particular research project, and names no institution, facility, laboratory or
research group. Vendor and instrument names are used where the code depends on them. Examples and tests use
synthetic data or openly published data with a citation. Site-specific values (paths, time zone, accounts) are
configuration templates with placeholders. Changes arrive by pull request, with the tests passing.
House rules for automated coding agents working in this repository: [agents/README.md](https://github.com/reillyperovich/ImProc/blob/v1.1.1/agents/README.md).

## Layout

```
.
├── README.md, RUNNING.md, CHANGELOG.md, KNOWN_ISSUES.md, CITATION.cff, LICENSE
├── docs/INSTRUMENTS.md     instruments, vendor software and file formats the readers expect
├── docs/figures/           overview figure (drawn by docs/make_overview_figure.py)
├── docs/PROVENANCE.md      what every run records, and how to inspect or switch it off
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
├── tools/, tests/tools/    repository checks (term scan before a pull request) and their tests
├── paper/                  scripts and results of the evaluation on public vendor files (manuscript); not imported by the packages
├── agents/                 house rules for automated coding agents
├── environment-lmproc.yml, environment-lmproc.lock.txt   pinned environment of the lmproc arm
└── environment-emproc.yml, environment-emproc.lock.txt   pinned environment of emproc
```

## Licence

The code is licensed under the Apache License, Version 2.0; see [LICENSE](https://github.com/reillyperovich/ImProc/blob/v1.1.1/LICENSE). Material from other parties
keeps its own terms.

## How to cite

If you use ImProc in published work, please cite the release you used. Machine-readable citation metadata are in
[CITATION.cff](https://github.com/reillyperovich/ImProc/blob/v1.1.1/CITATION.cff) (GitHub shows them as "Cite this repository"). For version 1.1.1:

> Perovich, R. J. (2026). *ImProc: checked, repeatable processing of light- and electron-microscopy image data*
> (Version 1.1.1) [Computer software]. Zenodo. https://doi.org/10.5281/zenodo.24947971

This DOI covers all versions of ImProc and always resolves to the latest release. Each release also has its own DOI
on Zenodo, listed on the record of the DOI above: version 1.1.0 is
[10.5281/zenodo.24957132](https://doi.org/10.5281/zenodo.24957132), version 1.0.1 is
[10.5281/zenodo.24954176](https://doi.org/10.5281/zenodo.24954176) and version 1.0.0 is
[10.5281/zenodo.24947972](https://doi.org/10.5281/zenodo.24947972). To record exactly which software you used, cite
the DOI of that version.

A manuscript describing ImProc is in preparation. Once it is published, please cite it as well; its reference will be
added here and to [CITATION.cff](https://github.com/reillyperovich/ImProc/blob/v1.1.1/CITATION.cff).

If ImProc is the only quantitative analysis of your microscopy research, consider inviting Reilly Perovich as a
co-author on your paper or other output, in addition to citing ImProc.

These are requests, not conditions of the Apache License, Version 2.0 ([LICENSE](https://github.com/reillyperovich/ImProc/blob/v1.1.1/LICENSE), [NOTICE](https://github.com/reillyperovich/ImProc/blob/v1.1.1/NOTICE)).

Author: Reilly J. Perovich, ORCID [0009-0002-2767-9060](https://orcid.org/0009-0002-2767-9060),
GitHub [@reillyperovich](https://github.com/reillyperovich).
